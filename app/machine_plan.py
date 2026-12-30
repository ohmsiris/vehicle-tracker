"""
The machine maintenance programme (แผนซ่อมบำรุงเครื่องจักร): for every machine, which planned jobs are overdue,
coming up, or have no record, counted from the maintenance reports (machine_events rows that carry a job_key).

Like the truck groups, every machine follows a PROGRAM: which jobs it gets, each job's interval (months, running
hours, or both -- whichever comes first) and its level (ทำเอง / ควรทำ / ผู้รับเหมา / ไม่ต้องทำ). Two programs are built in
(T = Tube for the หลอด machines, B = Block for the brine-pond machines: no freezer or screw jobs); the owner changes them, adds
his own, and picks each machine's program on the settings page (machine_programs, machines.program_code).

Running hours come from the hour-meter readings (machine_readings) when there are two a week apart, otherwise from an
assumed running pattern (hours a day x days a week on the machine).

Everything that decides a state is a pure function (job_status, build_chart, clean_program ...) so it is unit-tested;
the database calls at the bottom are thin. Needs schema_v33.sql and schema_v34.sql.
"""
import calendar
import math
import time
from datetime import date, timedelta
from typing import Optional

from app import machinery, supabase
from app.machinery import InvalidMachinery, NotFound

LEVELS = ["ทำเอง", "ควรทำ", "ผู้รับเหมา", "ไม่ต้องทำ"]
SOON_DAYS = 30                       # "coming up" = due within this many days
MIN_RATE_SPAN_DAYS = 7               # two meter readings closer than this say nothing about the running rate
RATE_WINDOW_DAYS = 180               # the running rate is measured over about the last half year of readings
DEFAULT_RUN = {"เครื่อง": (24.0, 7.0), "บ่อซอง": (24.0, 6.0)}
STATE_RANK = {"never": 0, "late": 1, "soon": 2, "none": 3, "ok": 4}
DAYS_PER_MONTH = 30.4375
CHART_ROUNDS = 8
ALONG_SLACK_DAYS = 7                 # a job due within a week of the NEXT oil change waits for that one (it was done with the last one)
NEEDS_V34 = "ต้องรัน schema_v34.sql ใน Supabase ก่อน จึงจะตั้งโปรแกรมของเครื่องจักรได้"

TUBE, SONG = "T", "B"
# Everything counts in running hours, so every machine is held to the same standard. The compressor oil change sets the date
# (with_oil = "oil"); the jobs marked with_oil=True ride along with it: at an oil change, each one that would come due before
# the NEXT oil change is done then too (so 4,000 = every time, 8,000 = every 2nd, 12,000 = every 3rd, 24,000 = every 6th).
# The jobs with with_oil=False keep their own date. Condenser: a year, counted from its first record (no record = not due yet).
# key, name, the built-in programs that include it, months, hours, level, event kind, other jobs that restart it, is it a guess, note
JOBS: list[dict] = [
    dict(key="oil", name="ถ่ายน้ำมันคอมเพรสเซอร์", programs=(TUBE, SONG), months=None, hours=4000, level="ทำเอง", event_kind="หล่อลื่น / จาระบี", reset_by=("overhaul",), guess=False,
         with_oil=False, note="ล้างอ่างน้ำมัน ล้างตะแกรงน้ำมัน และกรองทางดูดไปพร้อมกัน · เป็นตัวกำหนดวัน งานอื่นทำพร้อมรอบนี้"),
    dict(key="grease", name="จาระบีมอเตอร์คอมเพรสเซอร์", programs=(TUBE, SONG), months=None, hours=4000, level="ทำเอง", event_kind="หล่อลื่น / จาระบี", reset_by=(), guess=False,
         with_oil=True, note="ประมาณ 40 g ต่อตลับลูกปืน (2Sg315M4B: 6318 C3 ทั้งสองข้าง) — เครื่อง 3 / 4 และมอเตอร์ซองยังไม่ทราบเบอร์ลูกปืน"),
    dict(key="belts", name="เช็คและตั้งสายพานคอมเพรสเซอร์", programs=(TUBE, SONG), months=None, hours=4000, level="ทำเอง", event_kind="ตรวจเช็ค", reset_by=(), guess=False,
         with_oil=True, note="ตั้งความตึงใหม่ · เปลี่ยนเฉพาะเมื่อสึก/แตก (แจ้งซ่อม) — ถ้าเปลี่ยน เปลี่ยนทั้งชุดพร้อมกัน"),
    dict(key="cooling", name="ล้างคูลลิ่งทาวเวอร์", programs=(TUBE, SONG), months=None, hours=4000, level="ทำเอง", event_kind="ทำความสะอาด", reset_by=(), guess=False,
         with_oil=True, note=""),
    dict(key="freezer_wash", name="ล้างฟรีซเซอร์ (วนน้ำยา)", programs=(TUBE,), months=None, hours=4000, level="ทำเอง", event_kind="ทำความสะอาด", reset_by=(), guess=False,
         with_oil=True, note="เช็คตะกรันก่อน — ถ้าไม่มีตะกรัน เลื่อนได้"),
    dict(key="headwash", name="ล้างฝาสูบ", programs=(TUBE, SONG), months=None, hours=8000, level="ควรทำ", event_kind="ทำความสะอาด", reset_by=("overhaul",), guess=False,
         with_oil=True, note="ทุก 2 รอบถ่ายน้ำมัน · ทำพร้อมโอเวอร์ฮอลนับด้วย"),
    dict(key="check12k", name="เช็ควาล์ว/แหวน (กึ่งทาง)", programs=(TUBE, SONG), months=None, hours=12000, level="ควรทำ", event_kind="ตรวจเช็ค", reset_by=("overhaul",), guess=True,
         with_oil=True, note="ทุก 3 รอบถ่ายน้ำมัน · เปิดฝาดูแผ่นวาล์ว สปริง แหวน เปลี่ยนเฉพาะที่สึก"),
    dict(key="overhaul", name="โอเวอร์ฮอลคอมเพรสเซอร์", programs=(TUBE, SONG), months=None, hours=24000, level="ทำเอง", event_kind="เปลี่ยนอะไหล่", reset_by=(), guess=False,
         with_oil=True, note="ทุก 6 รอบถ่ายน้ำมัน · เปลี่ยนลิ้น สปริง แหวน ปะเก็น แบริ่งก้านสูบ · ตรวจลูกสูบ/แบริ่ง (Patkol)"),
    dict(key="condenser", name="ล้างคอนเดนเซอร์", programs=(TUBE, SONG), months=12, hours=None, level="ทำเอง", event_kind="ทำความสะอาด", reset_by=(), guess=False,
         with_oil=False, note="ปีละครั้ง นับจากครั้งแรกที่บันทึก"),
    dict(key="screw_overhaul", name="โอเวอร์ฮอลสกรูและเครื่องบด (จาระบี ลูกปืน ซีล เกียร์)", programs=(TUBE,), months=12, hours=None, level="ควรทำ", event_kind="เปลี่ยนอะไหล่", reset_by=(), guess=True,
         with_oil=False, note="ไม่มีมิเตอร์ จึงนับเป็นเดือน · อัดจาระบี เปลี่ยนลูกปืนและซีล ตรวจเกียร์/ใบมีด · ถ้าลูกปืนยังดี ค่อยยืดเป็น 18–24 เดือน"),
]
# Jobs with no due date (owner, 24 Nov 2026): done when needed, so they are in the tick list ("+ บันทึกว่าทำแล้ว") and the machine page says
# when they were last done, but they are never due, late or counted. kinds = the machines that have the part (a freezer: the tube machines).
ON_DEMAND: list[dict] = [
    dict(key="freezer_vac", name="แวคคั่มฟรีซเซอร์", kinds=("เครื่อง",), event_kind="ทำความสะอาด",
         note="ทำเมื่อจำเป็น — น้ำแข็งบาง ไม่หลุด หรือฟรีซเซอร์รั่ว"),
]
ON_DEMAND_BY_KEY = {j["key"]: j for j in ON_DEMAND}
# Jobs taken out of the plan; their past reports keep their name. The safety-switch test is off for now; the screw grease is part of the screw overhaul.
RETIRED = {"safety": "ทดสอบสวิตช์ความปลอดภัย (HP / LP / แรงดันน้ำมัน)", "screw_grease": "จาระบีมอเตอร์ / ลูกปืนสกรูและเครื่องบด"}
JOB_BY_KEY = {j["key"]: j for j in JOBS}


def on_demand_for(machine: dict, events: list[dict]) -> list[dict]:
    """The when-needed jobs this machine has, each with the date it was last done (None = no record)."""
    out = []
    for j in ON_DEMAND:
        if (machine.get("kind") or "เครื่อง") not in j["kinds"]:
            continue
        dates = [str(e["event_date"])[:10] for e in events if e.get("job_key") == j["key"] and e.get("event_date")]
        out.append({"key": j["key"], "name": j["name"], "note": j["note"], "last_date": max(dates) if dates else None})
    return out

DEFAULT_PROGRAMS = [
    {"code": TUBE, "label": "Tube — เครื่องน้ำแข็งหลอด", "step_months": 3, "sort_order": 1},
    {"code": SONG, "label": "Block — เครื่องบ่อซอง (คอมเพรสเซอร์ + ระบายความร้อน)", "step_months": 3, "sort_order": 2},
]
BUILTIN = {p["code"] for p in DEFAULT_PROGRAMS}
DEFAULT_FOR_KIND = {"เครื่อง": TUBE, "บ่อซอง": SONG}


# ------------------------------------------------------------------ programs
def default_job_settings(code: str) -> dict[str, dict]:
    """A built-in program's jobs as they come; a program the owner added starts with nothing switched on."""
    return {j["key"]: {"on": code in j["programs"], "months": j["months"], "hours": j["hours"], "level": j["level"]} for j in JOBS}


def merge_programs(rows: Optional[list[dict]]) -> dict[str, dict]:
    """code -> program, the saved row laid over the built-in defaults. Each program carries every job's settings."""
    out: dict[str, dict] = {}
    for p in DEFAULT_PROGRAMS:
        out[p["code"]] = {**p, "builtin": True, "customised": False, "jobs": default_job_settings(p["code"])}
    for r in rows or []:
        base = out.get(r["code"]) or {"code": r["code"], "builtin": False, "customised": True, "jobs": default_job_settings(r["code"]), "step_months": 3, "sort_order": 100}
        jobs = {k: dict(v) for k, v in base["jobs"].items()}
        for key, s in (r.get("jobs") or {}).items():
            if key in jobs and isinstance(s, dict):
                jobs[key].update({k: s[k] for k in ("on", "months", "hours", "level") if k in s})
        out[r["code"]] = {**base, "label": r.get("label") or base.get("label") or r["code"], "step_months": float(r["step_months"]) if r.get("step_months") else base["step_months"],
                          "sort_order": r.get("sort_order", base.get("sort_order", 100)), "customised": True, "jobs": jobs}
    return dict(sorted(out.items(), key=lambda kv: (kv[1].get("sort_order", 100), kv[0])))


def program_code_for(machine: dict, programs: dict[str, dict]) -> str:
    code = machine.get("program_code")
    if code and code in programs:
        return code
    return DEFAULT_FOR_KIND.get(machine.get("kind") or "เครื่อง", TUBE)


def jobs_for(program: dict) -> list[dict]:
    """The jobs a machine on this program gets (switched on, not ไม่ต้องทำ, with some interval), in the catalogue order."""
    out = []
    for job in JOBS:
        s = program["jobs"].get(job["key"]) or {}
        if not s.get("on") or s.get("level") == "ไม่ต้องทำ":
            continue
        months = float(s["months"]) if s.get("months") else None
        hours = float(s["hours"]) if s.get("hours") else None
        if not months and not hours:
            continue
        out.append({**job, "months": months, "hours": hours, "level": s.get("level") if s.get("level") in LEVELS else job["level"]})
    return out


# ------------------------------------------------------------------ pure rules
def add_months(d: date, months: float) -> date:
    n = int(round(months))
    total = d.year * 12 + (d.month - 1) + n
    year, month = divmod(total, 12)
    return date(year, month + 1, min(d.day, calendar.monthrange(year, month + 1)[1]))


def _as_date(value) -> Optional[date]:
    if not value:
        return None
    return value if isinstance(value, date) else date.fromisoformat(str(value)[:10])


def machine_rate(machine: dict, readings: list[dict]) -> dict:
    """Running hours per calendar day: worked out from the hour-meter readings -- the latest one against the oldest one
    within the last RATE_WINDOW_DAYS, when they are at least a week apart (so one odd week does not move it much) --
    otherwise the assumed pattern (hours a day x days a week / 7)."""
    pts = sorted(((_as_date(r["read_on"]), float(r["hours"])) for r in readings if r.get("read_on") is not None and r.get("hours") is not None))
    if len(pts) >= 2:
        last_d, last_h = pts[-1]
        older = [(d, h) for d, h in pts[:-1] if MIN_RATE_SPAN_DAYS <= (last_d - d).days <= RATE_WINDOW_DAYS]
        if older:
            d, h = older[0]
            if last_h > h:
                return {"per_day": (last_h - h) / (last_d - d).days, "source": "มิเตอร์", "span_days": (last_d - d).days, "readings": len(older) + 1}
    hpd, dpw = DEFAULT_RUN.get(machine.get("kind") or "เครื่อง", (24.0, 7.0))
    if machine.get("hours_per_day") is not None:             # 0 = พักใช้งาน (a standby compressor, แก่งคอย บ่อ 1 เครื่อง 1): never due by hours
        hpd = float(machine["hours_per_day"])
    if machine.get("days_per_week"):
        dpw = float(machine["days_per_week"])
    if hpd <= 0:
        return {"per_day": 0.0, "source": "สมมติ", "assumed": "พักใช้งาน (0 ชม./วัน)"}
    return {"per_day": hpd * dpw / 7.0, "source": "สมมติ", "assumed": f"{hpd:g} ชม. × {dpw:g} วัน/สัปดาห์"}


def with_visit_hours(readings: list[dict], events: list[dict]) -> list[dict]:
    """The machine's meter figures, newest first: the readings typed on their own plus the figure written on a service visit
    (owner, 29 Dec 2026: "like trucks" -- a truck's bill km counts as an odometer reading). One per day and figure; a visit's figure
    that was also typed as a reading that day is listed once, as the reading."""
    seen = {(str(r.get("read_on"))[:10], float(r["hours"])) for r in readings if r.get("read_on") is not None and r.get("hours") is not None}
    extra = []
    for e in events:
        if e.get("hours_at") is None or not e.get("event_date"):
            continue
        key = (str(e["event_date"])[:10], float(e["hours_at"]))
        if key not in seen:
            seen.add(key)
            extra.append({"id": None, "machine_id": e.get("machine_id"), "read_on": key[0], "hours": key[1], "notes": None, "from_visit": True})
    return sorted([*readings, *extra], key=lambda r: (str(r.get("read_on"))[:10], float(r.get("hours") or 0)), reverse=True)


def hours_now(readings: list[dict], rate_per_day: float, today: date) -> Optional[dict]:
    """The hour meter today: the latest reading plus the running since."""
    pts = [(_as_date(r["read_on"]), float(r["hours"])) for r in readings if r.get("read_on") is not None and r.get("hours") is not None]
    if not pts:
        return None
    d, h = max(pts)
    days = max(0, (today - d).days)
    return {"hours": h + days * rate_per_day, "read_on": d.isoformat(), "reading": h, "estimated": days > 0}


def interval_days(job: dict, rate_per_day: float) -> Optional[float]:
    """How many calendar days one interval of the job lasts (months or hours, whichever is shorter)."""
    c = []
    if job.get("months"):
        c.append(job["months"] * DAYS_PER_MONTH)
    if job.get("hours") and rate_per_day > 0:
        c.append(job["hours"] / rate_per_day)
    return min(c) if c else None


def set_round_for(job: dict, machine: dict, last: Optional[dict]) -> Optional[dict]:
    """The overhaul round the owner set by hand on this machine (machines.overhaul_plan), while it stands. Owner, 30 Dec 2026: the
    MYCOM pond machine was overhauled "last year and noone recorded it", so there is no date to count from -- he says "in 3 oil changes
    then we overhaul". It stands until an overhaul is logged on or after the day it was set; then the plan counts from that report."""
    own = machine.get("overhaul_plan") if job["key"] == "overhaul" else None
    if not isinstance(own, dict) or not own.get("from") or not own.get("hours"):
        return None
    if last is not None and str(last["event_date"])[:10] >= str(own["from"])[:10]:
        return None
    return own


def overhaul_plan_from(rounds, oil_hours: Optional[float], last_oil: Optional[dict], today: date) -> Optional[dict]:
    """What "overhaul in N oil changes" is stored as: N oil-change intervals of running hours, counted from the last oil change (its
    date and meter figure) -- from today when the machine has no oil change on record. None = nothing set (blank or 0)."""
    n = machinery._number(rounds, "โอเวอร์ฮอลในอีกกี่รอบถ่ายน้ำมัน", maximum=24)
    if not n:
        return None
    if n != int(n):
        raise InvalidMachinery("โอเวอร์ฮอลในอีกกี่รอบถ่ายน้ำมัน: ใส่เป็นจำนวนเต็ม")
    if not oil_hours:
        raise InvalidMachinery("โปรแกรมของเครื่องนี้ไม่มีรอบถ่ายน้ำมันคอมเพรสเซอร์เป็นชั่วโมง จึงตั้งเป็นจำนวนรอบไม่ได้")
    start = _as_date(last_oil["event_date"]) if last_oil else today
    meter = float(last_oil["hours_at"]) if last_oil and last_oil.get("hours_at") is not None else None
    return {"rounds": int(n), "hours": int(n) * float(oil_hours), "from": start.isoformat(), "meter": meter}


def job_status(job: dict, machine: dict, events: list[dict], rate_per_day: float, now_hours: Optional[float], today: date) -> dict:
    """One job on one machine: when it was last done, when it is due and which state that makes.
    states: never (known never done) · late · soon (due within SOON_DAYS) · none (no record) · ok."""
    keys = {job["key"], *job.get("reset_by", ())}
    mine = [e for e in events if e.get("job_key") in keys and e.get("event_date")]
    last = max(mine, key=lambda e: (e["event_date"], e.get("created_at") or "")) if mine else None
    out = {"key": job["key"], "name": job["name"], "level": job["level"], "months": job["months"], "hours": job["hours"], "guess": job["guess"],
           "with_oil": job.get("with_oil", False), "note": job["note"], "event_kind": job["event_kind"], "last_date": None, "last_job": None, "due_date": None, "days_left": None,
           "hours_since": None, "hours_estimated": False, "hours_left": None, "hours_months": None, "state": "none"}
    if job["hours"] and rate_per_day > 0:
        out["hours_months"] = round(job["hours"] / (rate_per_day * DAYS_PER_MONTH), 1)          # what the hours interval is worth in months at this running rate
    own = set_round_for(job, machine, last)
    if own:                                                    # the owner said when: counted from the oil change it was set at, not from a report
        out["set_round"] = {"rounds": own.get("rounds"), "from": str(own["from"])[:10], "hours": float(own["hours"])}
        if last is not None:
            out.update(last_date=_as_date(last["event_date"]).isoformat(), last_note=last.get("summary"), last_job=last.get("job_key"))
        last, job = {"event_date": own["from"], "hours_at": own.get("meter")}, {**job, "months": None, "hours": float(own["hours"])}
        if rate_per_day <= 0:
            out["state"] = "ok"
            return out
    if last is None:
        if job["key"] == "overhaul" and machine.get("never_overhauled"):
            out["state"] = "never"
            if now_hours is not None and job["hours"]:
                out.update(hours_since=round(now_hours), hours_estimated=True)
        return out
    last_d = _as_date(last["event_date"])
    if not own:
        out.update(last_date=last_d.isoformat(), last_note=last.get("summary"), last_job=last.get("job_key"),
                   last_hours_at=float(last["hours_at"]) if last.get("hours_at") is not None else None)
    due: list[date] = []
    if job["months"]:
        due.append(add_months(last_d, job["months"]))
    if job["hours"] and rate_per_day > 0:
        if last.get("hours_at") is not None and now_hours is not None:
            since, estimated = now_hours - float(last["hours_at"]), False
        else:
            since, estimated = (today - last_d).days * rate_per_day, True
        due.append(today + timedelta(days=math.floor((job["hours"] - since) / rate_per_day)))
        out.update(hours_since=round(since), hours_estimated=estimated, hours_left=round(job["hours"] - since))
    if not due:
        out["state"] = "ok"
        return out
    d = min(due)
    left = (d - today).days
    out.update(due_date=d.isoformat(), days_left=left, state="late" if left < 0 else "soon" if left <= SOON_DAYS else "ok")
    return out


def oil_visit(statuses: list[dict], jobs: list[dict], rate_per_day: float) -> Optional[dict]:
    """The machine's next visit: the compressor oil change, and what to do in the same stop -- every with_oil job that is
    late or would come due before the NEXT oil change ("together"), and the ones with no record ("maybe": if there is time).
    None when the machine has no oil-change job; date None when its oil change has no record yet (it shows grey, undated)."""
    oil = next((s for s in statuses if s["key"] == "oil"), None)
    if oil is None:
        return None
    by_key = {j["key"]: j for j in jobs}
    every = interval_days(by_key["oil"], rate_per_day) if "oil" in by_key else None
    together, maybe = [], []
    for s in statuses:
        if s["key"] == "oil" or not s.get("with_oil"):
            continue
        if s["state"] in ("late", "never"):
            together.append(s["key"])
        elif s["state"] == "none":
            maybe.append(s["key"])
        elif oil["days_left"] is not None and every and s["days_left"] is not None and s["days_left"] < oil["days_left"] + every - ALONG_SLACK_DAYS:
            together.append(s["key"])
    return {"date": oil["due_date"], "days_left": oil["days_left"], "state": oil["state"], "together": together, "maybe": maybe}


def chart_start(statuses: list[dict], round_key: Optional[str]) -> Optional[date]:
    """Where the chart counts from: the last time the round's job (the compressor oil change) was done, else the latest thing done."""
    lead = next((s for s in statuses if s["key"] == round_key), None)
    if lead and lead.get("last_date") and lead.get("due_date"):
        return _as_date(lead["last_date"])
    dated = [_as_date(s["last_date"]) for s in statuses if s.get("last_date")]
    return max(dated) if dated else None


def round_job(jobs: list[dict], rate_per_day: float) -> Optional[dict]:
    """The job that sets the chart's rounds: the compressor oil change; in a program without one, the job done most often."""
    timed = [j for j in jobs if interval_days(j, rate_per_day)]
    oil = next((j for j in timed if j["key"] == "oil"), None)
    return oil or (min(timed, key=lambda j: interval_days(j, rate_per_day)) if timed else None)


def build_chart(statuses: list[dict], jobs: list[dict], rate_per_day: float, step_months: float, today: date, rounds: int = CHART_ROUNDS,
                *, now_hours: Optional[float] = None) -> dict:
    """The chart for one machine, laid out like a truck's (owner, 29 Dec 2026: "isnt it supposed to be like trucks where you get 10k km").
    EVERY ROUND IS AN OIL CHANGE: column 0 is the last one ("ครั้งล่าสุด": what was done then), and each column after it is the next
    compressor oil change, one interval of running hours apart at this machine's pace -- so no column is ever empty. The head of a
    column says when (a date) and at what hour-meter figure. An oil change already late, or with no record, is the next round: today.
    A job falls in the first round that reaches its due date (a quarter of a round's grace). One that came due before that round
    waits for it and is red there ("overdue": late, done with that oil change), and after a round it counts again from that round.
    A job with no record is "?" in the next round; a compressor never overhauled is "✕" there. A machine with no record at all
    counts from today: column 0 is "ตอนนี้ (ไม่ทราบประวัติ)", every job "?".
    A program with no oil change takes the job done most often as its round; one with no timed job at all, `step_months`."""
    by_key = {j["key"]: j for j in jobs}
    lead_job = round_job(jobs, rate_per_day)
    lead = next((s for s in statuses if lead_job and s["key"] == lead_job["key"]), None)
    every = interval_days(lead_job, rate_per_day) if lead_job else step_months * DAYS_PER_MONTH
    step = timedelta(days=every)
    grace = timedelta(days=max(ALONG_SLACK_DAYS, int(every / 4)))
    start = chart_start(statuses, lead_job["key"] if lead_job else None)
    no_history = start is None
    t0 = start or today
    lead_due = _as_date(lead["due_date"]) if lead and lead.get("last_date") and lead.get("due_date") else None
    on_time = lead_due is not None and lead_due >= today
    first = lead_due if on_time else (today + step if no_history else today)
    visits = [first + timedelta(days=round(n * every)) for n in range(rounds)]
    # the hour meter at each round: the last oil change's figure plus one interval a round; a late one counts from the meter today
    per_round = lead_job["hours"] if lead_job and lead_job.get("hours") and rate_per_day > 0 and interval_days(lead_job, rate_per_day) == lead_job["hours"] / rate_per_day else None
    anchor, estimated = None, True
    if lead and lead.get("last_hours_at") is not None:
        anchor, estimated = lead["last_hours_at"], False
    elif now_hours is not None and not no_history:
        anchor = max(0.0, now_hours - (today - t0).days * rate_per_day)
    columns = [{"n": 0, "label": "ตอนนี้ (ไม่ทราบประวัติ)" if no_history else "ครั้งล่าสุด", "date": t0.isoformat(),
                "hours": round(now_hours) if no_history and now_hours is not None else round(anchor) if anchor is not None else None, "hours_estimated": estimated, "plus_hours": None}]
    for n, v in enumerate(visits, 1):
        at = None
        if per_round:
            if on_time and anchor is not None:
                at = anchor + n * per_round
            elif not on_time and now_hours is not None:
                at = now_hours + (n if no_history else n - 1) * per_round
        columns.append({"n": n, "label": "รอบถัดไป" if n == 1 else f"อีก {n} รอบ", "date": v.isoformat(), "hours": round(at) if at is not None else None,
                        "hours_estimated": estimated or not on_time,
                        # no meter figure to show: the running hours from the last oil change (a late one: from today)
                        "plus_hours": (n if on_time or no_history else n - 1) * per_round if per_round else None})
    rows = []
    for s in statuses:
        own = interval_days(by_key[s["key"]], rate_per_day)
        cells: list[Optional[str]] = [None] * (rounds + 1)
        last = _as_date(s["last_date"])
        due: Optional[date] = None
        at = 0                                                    # the last round this job was put in
        if no_history:
            cells[0] = "never" if s["state"] == "never" else "unknown"
            due = t0 + timedelta(days=own) if own else None       # counting from today, as if it were all done now
        elif s["state"] in ("none", "never"):
            cells[1], at = ("never" if s["state"] == "never" else "unknown"), 1
            due = visits[0] + timedelta(days=own) if own else None
        else:
            if last and (t0 - last).days <= grace.days:
                cells[0] = "done"
            due = _as_date(s["due_date"]) if own else None
        while due is not None and at < rounds:
            n = next((i for i, v in enumerate(visits, 1) if i > at and v >= due - grace), None)
            if n is None:
                break
            cells[n] = "overdue" if due < today or due < visits[n - 1] - grace else "due"      # it waited for this oil change: late
            due, at = visits[n - 1] + timedelta(days=own), n                                  # done at that round: counts from it
        rows.append({"key": s["key"], "name": s["name"], "months": s["months"], "hours": s["hours"], "hours_months": s["hours_months"], "level": s["level"], "state": s["state"],
                     "last_date": s["last_date"], "last_job": s["last_job"], "due_date": s["due_date"], "days_left": s["days_left"], "set_round": s.get("set_round"),
                     "cells": cells})
    return {"columns": columns, "rows": rows, "step_months": step_months, "no_history": no_history,
            "round": {"key": lead_job["key"], "name": lead_job["name"], "hours": per_round, "months": round(every / DAYS_PER_MONTH, 1)} if lead_job else None}


def most_due(statuses: list[dict]) -> Optional[dict]:
    """The job with a due date that has the fewest days left (the most overdue one first): what places a machine in the เครื่องจักร
    list. None when no job of the machine has a date yet. A never-overhauled compressor has no date, so it does not decide the place."""
    dated = [j for j in statuses if j.get("days_left") is not None]
    return min(dated, key=lambda j: (j["days_left"], j["name"])) if dated else None


def attention(machines: list[dict]) -> dict:
    """The page's counts (owner, 25 Dec 2026): machines by their most-due job -- late (overdue), soon (within SOON_DAYS), ok, none (no
    dated job at all) -- plus how many jobs are late / soon / without a record, the longest overdue, and the never-overhauled machines."""
    out = {"machines": 0, "late": 0, "soon": 0, "ok": 0, "none": 0, "late_jobs": 0, "soon_jobs": 0, "none_jobs": 0, "never": 0, "longest": 0}
    for m in machines:
        plan = m.get("plan")
        if not plan:
            continue
        out["machines"] += 1
        due = plan.get("due")
        out["none" if due is None else "late" if due["days_left"] < 0 else "soon" if due["days_left"] <= SOON_DAYS else "ok"] += 1
        for j in plan["jobs"]:
            if j["state"] == "late":
                out["late_jobs"] += 1
                out["longest"] = max(out["longest"], -j["days_left"])
            elif j["state"] == "soon":
                out["soon_jobs"] += 1
            elif j["state"] == "none":
                out["none_jobs"] += 1
            elif j["state"] == "never":
                out["never"] += 1
    return out


def plan_for_machine(machine: dict, program: dict, events: list[dict], readings: list[dict], today: date, *, with_chart: bool = False) -> dict:
    readings = with_visit_hours(readings, events)
    rate = machine_rate(machine, readings)
    now = hours_now(readings, rate["per_day"], today)
    jobs = jobs_for(program)
    statuses = [job_status(j, machine, events, rate["per_day"], now["hours"] if now else None, today) for j in jobs]
    ordered = sorted(statuses, key=lambda j: (STATE_RANK[j["state"]], j["days_left"] if j["days_left"] is not None else 10**6, j["name"]))
    late = sum(1 for j in statuses if j["state"] in ("late", "never"))
    out = {"jobs": ordered, "counts": {"late": late, "soon": sum(1 for j in statuses if j["state"] == "soon"),
                                       "none": sum(1 for j in statuses if j["state"] == "none"), "ok": sum(1 for j in statuses if j["state"] == "ok")},
           "next": next((j for j in ordered if j["state"] in ("never", "late", "soon")), None), "rate": rate, "hours_now": now,
           "program": {"code": program["code"], "label": program["label"], "step_months": program["step_months"]},
           "visit": oil_visit(statuses, jobs, rate["per_day"]), "on_demand": on_demand_for(machine, events), "due": most_due(statuses)}
    if with_chart:
        out["chart"] = build_chart(statuses, jobs, rate["per_day"], program["step_months"], today, now_hours=now["hours"] if now else None)
    return out


def clean_program(data: dict, current: Optional[dict]) -> dict:
    """A program saved from the settings page: its name, round length and each job's on/off, months, hours and level."""
    values: dict = {}
    if "label" in data or current is None:
        label = machinery._clean(data.get("label"), 60)
        if not label:
            raise InvalidMachinery("ตั้งชื่อโปรแกรมด้วย")
        values["label"] = label
    if "step_months" in data:
        step = machinery._number(data.get("step_months"), "ความยาวรอบในตาราง (เดือน)", maximum=12)
        if not step or step < 1:
            raise InvalidMachinery("ความยาวรอบในตารางต้อง 1–12 เดือน")
        values["step_months"] = step
    if "jobs" in data:
        if not isinstance(data["jobs"], dict):
            raise InvalidMachinery("ข้อมูลงานไม่ถูกต้อง")
        jobs = {}
        for key, s in data["jobs"].items():
            if key not in JOB_BY_KEY or not isinstance(s, dict):
                raise InvalidMachinery("ไม่รู้จักงานนี้")
            name = JOB_BY_KEY[key]["name"]
            months = machinery._number(s.get("months"), f"{name}: เดือน", maximum=240)
            hours = machinery._number(s.get("hours"), f"{name}: ชั่วโมง", maximum=200000)
            level = machinery._clean(s.get("level"), 20) or JOB_BY_KEY[key]["level"]
            if level not in LEVELS:
                raise InvalidMachinery(f"{name}: ระดับต้องเป็น {', '.join(LEVELS)}")
            on = bool(s.get("on"))
            if on and level != "ไม่ต้องทำ" and not months and not hours:
                raise InvalidMachinery(f"{name}: ใส่รอบเป็นเดือนหรือชั่วโมงอย่างน้อยหนึ่งอย่าง (หรือเอาติ๊กออก)")
            jobs[key] = {"on": on, "months": months or None, "hours": hours or None, "level": level}
        values["jobs"] = jobs
    if not values:
        raise InvalidMachinery("ไม่มีอะไรให้บันทึก")
    return values


def clean_jobs_done(data: dict, program_jobs: list[dict], *, today: date) -> dict:
    """"บันทึกว่าทำแล้ว" for one or more jobs at once."""
    raw = machinery._clean(data.get("done_date"), 20)
    try:
        d = date.fromisoformat(raw) if raw else None
    except ValueError:
        d = None
    if not d:
        raise InvalidMachinery("ใส่วันที่ทำด้วย")
    if d.year >= 2400:
        raise InvalidMachinery(f"วันที่: ปี {d.year} ดูเหมือนเป็น พ.ศ. แต่ช่องนี้ต้องเป็น ค.ศ. (ปี {d.year - 543})")
    if d > today:
        raise InvalidMachinery("วันที่เป็นวันในอนาคต")
    known = {j["key"] for j in program_jobs} | set(JOB_BY_KEY) | set(ON_DEMAND_BY_KEY) | set(RETIRED)
    keys = []
    for k in data.get("job_keys") or []:
        if k not in known:
            raise InvalidMachinery("ไม่รู้จักงานนี้")
        if k not in keys:
            keys.append(k)
    if not keys:
        raise InvalidMachinery("เลือกงานที่ทำอย่างน้อยหนึ่งงาน")
    return {"done_date": d.isoformat(), "job_keys": keys, "performed_by": machinery._clean(data.get("performed_by"), 100) or None,
            "cost": machinery._number(data.get("cost"), "ค่าใช้จ่าย", maximum=1e8), "hours_at": machinery._number(data.get("hours_at"), "ชั่วโมงที่มิเตอร์", maximum=1e7),
            "notes": machinery._clean(data.get("notes"), 500) or None}


# ---------------------------------------------------------------- database
_probe34 = {"at": 0.0, "ok": False}


def has_v34() -> bool:
    now = time.time()
    if now - _probe34["at"] < 30:
        return _probe34["ok"]
    try:
        supabase.select("machine_programs", {"select": "code", "limit": "1"})
        ok = True
    except supabase.SupabaseError:
        ok = False
    _probe34.update(at=now, ok=ok)
    return ok


def _programs() -> dict[str, dict]:
    rows = supabase.select_all("machine_programs", {"select": "*", "order": "sort_order.asc,code.asc"}) if has_v34() else []
    return merge_programs(rows)


def _events(machine_id: Optional[str] = None) -> list[dict]:
    params = {"select": "id,machine_id,job_key,event_date,hours_at,summary,created_at", "job_key": "not.is.null", "order": "id.asc"}
    if machine_id:
        params["machine_id"] = f"eq.{machine_id}"
    return supabase.select_all("machine_events", params)


def _readings(machine_id: Optional[str] = None) -> list[dict]:
    params = {"select": "*", "order": "read_on.desc,created_at.desc,id.asc"}
    if machine_id:
        params["machine_id"] = f"eq.{machine_id}"
    return supabase.select_all("machine_readings", params)


def overview(today: Optional[date] = None) -> dict:
    today = today or date.today()
    if not machinery.has_v9():
        return {"ready": False, "machines": [], "jobs": [], "today": today.isoformat()}
    if not machinery.has_v33():
        return {"ready": False, "machines": [{**m, "plan": None} for m in machinery.list_machines(False)], "jobs": [], "today": today.isoformat()}
    programs = _programs()
    events, readings = _events(), _readings()
    rows = []
    for m in machinery.list_machines(False):
        program = programs[program_code_for(m, programs)]
        plan = plan_for_machine(m, program, [e for e in events if e.get("machine_id") == m["id"]], [r for r in readings if r["machine_id"] == m["id"]], today)
        rows.append({**m, "plan": plan})
    return {"ready": True, "machines": rows, "jobs": [{"key": j["key"], "name": j["name"]} for j in JOBS] + [{"key": j["key"], "name": j["name"], "on_demand": True} for j in ON_DEMAND]
            + [{"key": k, "name": n, "retired": True} for k, n in RETIRED.items()],
            "today": today.isoformat(), "soon_days": SOON_DAYS}


def attention_now(today: Optional[date] = None) -> dict:
    return attention(overview(today)["machines"])


def machine_plan(machine_id: str, today: Optional[date] = None) -> dict:
    today = today or date.today()
    machine = machinery.get_machine(machine_id)
    if not machinery.has_v33():
        return {"ready": False, "machine": machine, "plan": None, "readings": []}
    programs = _programs()
    program = programs[program_code_for(machine, programs)]
    readings, events = _readings(machine["id"]), _events(machine["id"])
    plan = plan_for_machine(machine, program, events, readings, today, with_chart=True)
    return {"ready": True, "machine": machine, "plan": plan, "readings": with_visit_hours(readings, events)[:8]}


def programs_view() -> dict:
    """The settings page: every program with every job's settings and its defaults, and which machine follows which."""
    programs = _programs()
    machines = machinery.list_machines(False)
    used: dict[str, int] = {}
    rows = []
    for m in machines:
        code = program_code_for(m, programs)
        used[code] = used.get(code, 0) + 1
        rows.append({"id": m["id"], "name": m["name"], "kind": m["kind"], "branch": m["branch"], "program_code": code})
    out = []
    for p in programs.values():
        defaults = default_job_settings(p["code"]) if p["builtin"] else None
        out.append({"code": p["code"], "label": p["label"], "step_months": p["step_months"], "builtin": p["builtin"], "customised": p["customised"],
                    "machines": used.get(p["code"], 0),
                    "jobs": [{"key": j["key"], "name": j["name"], "note": j["note"], "guess": j["guess"], **p["jobs"][j["key"]],
                              "default": defaults[j["key"]] if defaults else None} for j in JOBS]})
    return {"ready": has_v34(), "programs": out, "machines": rows, "levels": LEVELS}


def _require_v34() -> None:
    if not machinery.has_v33() or not has_v34():
        raise InvalidMachinery(NEEDS_V34)


def save_program(code: str, data: dict) -> dict:
    _require_v34()
    programs = _programs()
    if code not in programs:
        raise NotFound()
    current = programs[code]
    values = clean_program(data, current)
    row = {"code": code, "label": values.get("label", current["label"]), "step_months": values.get("step_months", current["step_months"]),
           "jobs": values.get("jobs", current["jobs"]), "sort_order": current.get("sort_order", 100)}
    supabase.insert("machine_programs", [row], on_conflict="code")
    return programs_view()


def add_program(data: dict) -> dict:
    _require_v34()
    programs = _programs()
    label = machinery._clean(data.get("label"), 60)
    if not label:
        raise InvalidMachinery("ตั้งชื่อโปรแกรมด้วย")
    source = programs.get(machinery._clean(data.get("copy_from"), 20)) or programs[TUBE]
    n = 1
    while f"P{n}" in programs:
        n += 1
    supabase.insert("machine_programs", [{"code": f"P{n}", "label": label, "step_months": source["step_months"], "jobs": source["jobs"],
                                          "sort_order": 10 + n}])
    return programs_view()


def delete_program(code: str) -> dict:
    """A program the owner added goes away (when no machine follows it); a built-in one goes back to its defaults."""
    _require_v34()
    programs = _programs()
    if code not in programs:
        raise NotFound()
    if not programs[code]["builtin"]:
        users = [m["name"] for m in machinery.list_machines(True) if m.get("program_code") == code]
        if users:
            raise InvalidMachinery(f"ยังมีเครื่องที่ใช้โปรแกรมนี้: {', '.join(users)} — เปลี่ยนโปรแกรมของเครื่องเหล่านั้นก่อน")
    supabase.delete("machine_programs", {"code": f"eq.{code}"})
    return programs_view()


def assign_programs(data: dict) -> dict:
    _require_v34()
    programs = _programs()
    machines = {m["id"]: m for m in machinery.list_machines(True)}
    changes = []
    for c in data.get("changes") or []:
        mid = machinery._uuid_or_none(c.get("machine_id"))
        code = machinery._clean(c.get("program_code"), 20)
        if mid not in machines:
            raise InvalidMachinery("ไม่พบเครื่องที่เลือก")
        if code not in programs:
            raise InvalidMachinery("ไม่พบโปรแกรมที่เลือก")
        changes.append((mid, code))
    if not changes:
        raise InvalidMachinery("ไม่มีอะไรให้บันทึก")
    for mid, code in changes:
        supabase.update("machines", {"id": f"eq.{mid}"}, {"program_code": code})
    return programs_view()


def _job_event(key: str) -> dict:
    """What a job's report says: its name and kind (a retired job keeps its name)."""
    job = JOB_BY_KEY.get(key) or ON_DEMAND_BY_KEY.get(key)
    return {"summary": job["name"], "kind": job["event_kind"]} if job else {"summary": RETIRED.get(key, key), "kind": "ตรวจเช็ค"}


def _day_rows(machine_id: str, day: str) -> list[dict]:
    """The planned-job reports of one machine on one day = one service visit (machinery.visit_of)."""
    rows = supabase.select_all("machine_events", {"select": "*", "machine_id": f"eq.{machine_id}", "event_date": f"eq.{day}", "job_key": "not.is.null",
                                                  "order": "created_at.asc,id.asc"})
    return [r for r in rows if machinery.is_planned(r)]


def _day(value) -> str:
    try:
        return date.fromisoformat(str(value or "")[:10]).isoformat()
    except ValueError:
        raise NotFound()


def check_meter(points: list[tuple[str, float]], day: str, hours: float) -> None:
    """A meter figure never runs backwards: not below a figure of an earlier day, not above one of a later day."""
    for d, h in points:
        if d < day and h > hours:
            raise InvalidMachinery(f"มิเตอร์ต้องไม่น้อยกว่าครั้งก่อน ({h:g} ชม. เมื่อ {d})")
        if d > day and h < hours:
            raise InvalidMachinery(f"มิเตอร์มากกว่าครั้งหลัง ({h:g} ชม. เมื่อ {d})")


def _meter_points(machine_id: str, skip_events: tuple = ()) -> list[tuple[str, float]]:
    """Every meter figure of a machine: the readings and the figures written on its visits (not the visit being saved)."""
    pts = [(str(r["read_on"])[:10], float(r["hours"])) for r in supabase.select_all("machine_readings", {"select": "read_on,hours", "machine_id": f"eq.{machine_id}", "order": "read_on.asc"})]
    for e in supabase.select_all("machine_events", {"select": "id,event_date,hours_at", "machine_id": f"eq.{machine_id}", "hours_at": "not.is.null", "order": "id.asc"}):
        if e["id"] not in skip_events:
            pts.append((str(e["event_date"])[:10], float(e["hours_at"])))
    return pts


def get_visit(machine_id: str, day: str) -> dict:
    machine = machinery.get_machine(machine_id)
    rows = _day_rows(machine["id"], _day(day)) if machinery.has_v33() else []
    if not rows:
        raise NotFound()
    return {**machinery.visit_of(rows), "machine_name": machine["name"]}


def visit_changes(rows: list[dict], clean: dict) -> dict:
    """What saving a visit does to its job rows: every job kept gets the visit's date, meter figure and who; the cost and the notes are
    written once, on the first row; a job newly ticked is added; a job unticked goes."""
    rows = sorted(rows, key=lambda e: (e.get("created_at") or "", str(e.get("id"))))
    keep = [r for r in rows if r["job_key"] in clean["job_keys"]]
    have = {r["job_key"] for r in keep}
    shared = {"event_date": clean["done_date"], "hours_at": clean["hours_at"], "performed_by": clean["performed_by"]}
    once = {"cost": clean["cost"], "notes": clean["notes"]}
    update = [(r["id"], {**shared, **(once if i == 0 else {"cost": None, "notes": None})}) for i, r in enumerate(keep)]
    add = [{"job_key": k, **_job_event(k), **shared, **(once if not keep and i == 0 else {"cost": None, "notes": None})}
           for i, k in enumerate(k for k in clean["job_keys"] if k not in have)]
    return {"update": update, "add": add, "remove": [r["id"] for r in rows if r["job_key"] not in clean["job_keys"]]}


def save_visit(machine_id: str, day: str, data: dict, today: Optional[date] = None) -> dict:
    """Edit a service visit as one event: its date, hour-meter figure, who, cost, notes and which jobs were done."""
    today = today or date.today()
    if not machinery.has_v33():
        raise InvalidMachinery(machinery.NEEDS_V33)
    machine = machinery.get_machine(machine_id)
    day = _day(day)
    rows = _day_rows(machine["id"], day)
    if not rows:
        raise NotFound()
    programs = _programs()
    clean = clean_jobs_done(data, jobs_for(programs[program_code_for(machine, programs)]), today=today)
    if clean["done_date"] != day and _day_rows(machine["id"], clean["done_date"]):
        d = date.fromisoformat(clean["done_date"])
        raise InvalidMachinery(f"วันที่ {d.day:02d}/{d.month:02d}/{d.year} มีงานของเครื่องนี้บันทึกไว้แล้ว — เปิดรายการของวันนั้นแล้วติ๊กงานเพิ่มแทน")
    if clean["hours_at"] is not None:
        check_meter(_meter_points(machine["id"], tuple(r["id"] for r in rows)), clean["done_date"], clean["hours_at"])
    ch = visit_changes(rows, clean)
    for eid, values in ch["update"]:
        supabase.update("machine_events", {"id": f"eq.{eid}"}, values)
    ids = [eid for eid, _ in ch["update"]]
    for values in ch["add"]:
        ids.append(machinery.create_event({"machine_id": machine["id"], **values})["event_id"])
    if ch["remove"]:
        supabase.delete("machine_events", {"id": f"in.({','.join(str(i) for i in ch['remove'])})"})
    return {"event_ids": ids, "removed": len(ch["remove"])}


def jobs_done(machine_id: str, data: dict, today: Optional[date] = None) -> dict:
    """"บันทึกว่าทำแล้ว": the jobs ticked are one service visit -- a report per job (the plan counts from each), with one date, one
    meter figure and one person; the cost and the notes are written once. A day that already has a visit of this machine gets the
    jobs added to it."""
    today = today or date.today()
    if not machinery.has_v33():
        raise InvalidMachinery(machinery.NEEDS_V33)
    machine = machinery.get_machine(machine_id)
    programs = _programs()
    clean = clean_jobs_done(data, jobs_for(programs[program_code_for(machine, programs)]), today=today)
    rows = _day_rows(machine["id"], clean["done_date"])
    if rows:
        was = machinery.visit_of(rows)
        return save_visit(machine["id"], clean["done_date"], {
            "done_date": clean["done_date"], "job_keys": [*was["job_keys"], *clean["job_keys"]], "performed_by": clean["performed_by"] or was["performed_by"],
            "hours_at": clean["hours_at"] if clean["hours_at"] is not None else was["hours_at"],
            "cost": round((was["cost"] or 0) + (clean["cost"] or 0), 2) if was["cost"] is not None or clean["cost"] is not None else None,
            "notes": " · ".join(filter(None, [was["notes"], clean["notes"]]))[:500] or None}, today)
    if clean["hours_at"] is not None:
        check_meter(_meter_points(machine["id"]), clean["done_date"], clean["hours_at"])
    ids = []
    for i, key in enumerate(clean["job_keys"]):
        res = machinery.create_event({"machine_id": machine["id"], "event_date": clean["done_date"], **_job_event(key), "job_key": key, "hours_at": clean["hours_at"],
                                      "performed_by": clean["performed_by"], "cost": clean["cost"] if i == 0 else None, "notes": clean["notes"] if i == 0 else None})
        ids.append(res["event_id"])
    return {"event_ids": ids}


NEEDS_V154 = "ต้องรัน schema_v154.sql ใน Supabase ก่อน จึงจะตั้งรอบโอเวอร์ฮอลเองได้"


def set_overhaul_round(machine_id: str, data: dict, today: Optional[date] = None) -> dict:
    """"โอเวอร์ฮอลในอีก N รอบถ่ายน้ำมัน" on a machine whose last overhaul has no date (blank or 0 = take it off). Counted from the
    machine's last oil change; the same N again changes nothing, so saving the machine's form does not move the count."""
    today = today or date.today()
    if not machinery.has_v33():
        raise InvalidMachinery(machinery.NEEDS_V33)
    machine = machinery.get_machine(machine_id)
    if "overhaul_plan" not in machine:
        raise InvalidMachinery(NEEDS_V154)
    current = machine.get("overhaul_plan") or None
    programs = _programs()
    oil = next((j for j in jobs_for(programs[program_code_for(machine, programs)]) if j["key"] == "oil"), None)
    oils = [e for e in _events(machine["id"]) if e.get("job_key") in ("oil", "overhaul") and e.get("event_date")]
    last_oil = max(oils, key=lambda e: (e["event_date"], e.get("created_at") or "")) if oils else None
    new = overhaul_plan_from(data.get("rounds"), oil["hours"] if oil else None, last_oil, today)
    if new and current and current.get("rounds") == new["rounds"]:
        return {"ok": True, "overhaul_plan": current}
    if new is None and current is None:
        return {"ok": True, "overhaul_plan": None}
    values: dict = {"overhaul_plan": new}
    if new:
        values["never_overhauled"] = False                     # it has been overhauled: only the date is not known
    supabase.update("machines", {"id": f"eq.{machine['id']}"}, values)
    return {"ok": True, "overhaul_plan": new}


def add_reading(machine_id: str, data: dict, today: Optional[date] = None) -> dict:
    """An hour-meter reading. Refuses a figure that runs backwards against the readings on either side of its date."""
    today = today or date.today()
    if not machinery.has_v33():
        raise InvalidMachinery(machinery.NEEDS_V33)
    machine = machinery.get_machine(machine_id)
    raw = str(data.get("read_on") or "").strip()
    try:
        d = date.fromisoformat(raw) if raw else today
    except ValueError:
        raise InvalidMachinery("วันที่ไม่ถูกต้อง")
    if d.year >= 2400:
        raise InvalidMachinery(f"วันที่: ปี {d.year} ดูเหมือนเป็น พ.ศ. แต่ช่องนี้ต้องเป็น ค.ศ. (ปี {d.year - 543})")
    if d > today:
        raise InvalidMachinery("วันที่เป็นวันในอนาคต")
    hours = machinery._number(data.get("hours"), "ชั่วโมงที่มิเตอร์", maximum=1e7)
    if hours is None:
        raise InvalidMachinery("ใส่ชั่วโมงที่อ่านได้จากมิเตอร์ด้วย")
    check_meter(_meter_points(machine["id"]), d.isoformat(), hours)
    notes = machinery._clean(data.get("notes"), 200) or None
    return {"reading_id": supabase.insert("machine_readings", [{"machine_id": machine["id"], "read_on": d.isoformat(), "hours": hours, "notes": notes}])[0]["id"]}


def delete_reading(reading_id: str) -> dict:
    rid = machinery._uuid_or_none(reading_id)
    if not machinery.has_v33() or not rid:
        raise NotFound()
    supabase.delete("machine_readings", {"id": f"eq.{rid}"})
    return {"ok": True}
