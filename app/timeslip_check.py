"""
ใบลงเวลา against the scans -- every rule of what a checked paper time slip (app/timeslip.py) says about the timetable (app/attendance.py
build_month), pure: no database, no clock. attach() is called on the timetable's month after it is built (attendance.get_month, and again
in apply_slip_items before anything is written); it only ADDS keys, so pay (payroll.attendance_month, count_attendance) cannot move except
through attendance_reviews rows the owner confirms.

The owner's rules (owner, 7 Dec 2026):
* SCANS ARE PRIMARY. The fingerprint scans decide; scanning is the worker's own job. The slip never upgrades a scanned day and never takes a
  penalty away: a forgotten scan keeps today's rule (FREE_SINGLES half days), the slip's times are shown beside it as context only.
* Slip time vs scan time: 30 minutes is the same ("slip their prolly gonna say 20:00 but 30 min is fine"); further apart is information,
  the scan wins.
* Day-rate staff: leave (ลาป่วย, ลากิจ, ลา, ขาด, หยุด) is UNPAID ("no we hire by day rate"). A day with no scans and a leave remark needs
  nothing written (an empty day already pays 0); it is only counted.
* A day with NO scans where the slip says he worked: suggested ("suggest") -- เพิ่ม เต็มวัน pre-selected, or เพิ่ม ครึ่งวัน when the slip
  shows about half a shift. In the one-click group (ยืนยันชัดเจน, strength "clear") only on a machine-gap day, when the scanner missed
  most people; otherwise pre-selected in ต้องดู ("look").
* Only the owner confirms ("me first"); open slip items never hold the pay export, a note only.
* December 2026 is a pilot: the slips were handed out on 07/12/2026, so a row dated before PILOT_FROM never recommends anything.

What attach() puts on the month (never d["suggest"] and never totals["suggested"]: the bulk "ใช้ตามข้อเสนอทั้งหมด" keeps applying only
FREE_SINGLES half days):
  d["slip"]          on a timetable day the slip speaks about: compare_day()'s result + the slip's facts
  p["slip"]          {slip_id, state, items, extra, fix, ot, summary, uniform}; extra = the slip's days with no timetable day -- NEVER put into
                     p["days"] (count_attendance would read any undecided non-ok day as open and hold pay)
  out["slip_people"] slips whose person has no timetable row (a new hire not enrolled, all scans failed) and slips matched to nobody
  out["slip"]        {items, fix, counts, fingerprint, bulk, exported, gap_days, loaded_to, note}
  totals             slip_mismatch, slip_open (additive)
"""
import hashlib
import json
import re
from datetime import date, timedelta
from typing import Optional

from app import attendance

FIRST_MONTH = "2026-12"                  # no slip sheets before this pay month (owner, 7 Dec 2026)
PILOT_FROM = date(2026, 12, 7)           # the slips were handed out on 07/12/2026: earlier rows are information only
TOLERANCE = 30                           # minutes: a slip time this close to the scan is the same time (owner, 7 Dec 2026)
HALF_UNDER = 0.75                        # a slip showing under this share of his shift is "about half a shift": เพิ่ม ครึ่งวัน
OT_GAP = 60                              # slip OT vs scan OT further apart than this (minutes, a day) is listed
GAP_SHARE = 0.5                          # a machine-gap day: fewer people scanned than this share of a usual day ...
GAP_MIN_CLAIMS = 3                       # ... and at least this many enrolled people's slips say worked with no scans
UNIFORM_ROWS = 8                         # the uniform-times flag: at least this many rows, all the same to the minute ...
UNIFORM_SPREAD = 20                      # ... while his scans' starts vary by this many minutes or more
NIGHT_FROM, MORNING_TO = 21 * 60, 3 * 60  # a shift card's IN this late may be the evening before (work_day), this early the morning after

VARIANTS = {"day_night": ("กลางวัน", "กลางคืน"),      # ใบลงเวลา_ผลิต_สระบุรี (current)
            "shift12": ("กะที่ 1", "กะที่ 2")}         # older templates: กะที่ 2 (ต่อกะ) is a continued second shift, ควบกะ -- never night
FIELDS = ("d_in", "d_out", "n_in", "n_out", "ot", "remark")
PAIRS = (("d_in", "d_out"), ("n_in", "n_out"))
SKIP_STATES = ("twin", "replaced")       # a twin is kept once, a replaced slip is the photo taken again
FIX_STATES = ("clash", "held")           # the clerk settles these first: no comparison at all

# a remark's class -> what it means here. away: says he did not work; partial: explains a short day; half: half a day off;
# scan_fault: says the scan failed; double: ควบกะ; truck: rode a truck (a second-rate worker's เด็กรถ day)
REMARKS = {
    "leave_sick": {"label": "ลาป่วย", "away": True, "partial": True},
    "leave_personal": {"label": "ลากิจ", "away": True, "partial": True},
    "leave_half": {"label": "ลาครึ่งวัน", "partial": True, "half": True},
    "leave": {"label": "ลา", "away": True, "partial": True},
    "absent": {"label": "ขาด", "away": True},
    "off": {"label": "หยุด", "away": True},
    "forgot_scan": {"label": "ลืมสแกน", "scan_fault": True},
    "machine_fault": {"label": "เครื่องสแกนเสีย", "scan_fault": True},
    "double_shift": {"label": "ควบกะ", "double": True},
    "swap_shift": {"label": "แลกกะ"},
    "late": {"label": "มาสาย"},
    "left_early": {"label": "กลับก่อน", "partial": True},
    "truck": {"label": "ขึ้นรถ", "truck": True},
    "other": {"label": "อื่นๆ"},
    "none": {"label": ""},
}
# Thai keywords first (the raw text is always shown beside its class); the model's remark_class covers Burmese / English text
KEYWORDS = [(re.compile(p), k) for p, k in (
    (r"ครึ่งวัน|ลาครึ่ง", "leave_half"), (r"ป่วย", "leave_sick"), (r"ลากิจ", "leave_personal"), (r"ขาด", "absent"),
    (r"ลืมสแกน|ลืมตอก|สแกนไม่ติด|สแกนไม่ได้|สแกนไม่เข้า", "forgot_scan"), (r"เครื่อง.*เสีย", "machine_fault"),
    (r"ควบกะ|ต่อกะ|ทำแทน|แทน", "double_shift"), (r"แลกกะ|สลับกะ", "swap_shift"), (r"สาย", "late"),
    (r"กลับก่อน|ออกก่อน", "left_early"), (r"ขึ้นรถ|ตามรถ|เด็กรถ", "truck"), (r"หยุด", "off"), (r"ลา", "leave"))]
EXPORTED = "เดือนนี้ส่งออกแล้ว — ยืนยันแล้วต้องดาวน์โหลดใหม่"
NOTE_PREFIX = "ใบลงเวลา: "
ADD_LABELS = {"approve": "เพิ่ม เต็มวัน", "half": "เพิ่ม ครึ่งวัน"}
DIGITS = str.maketrans("๐๑๒๓๔๕๖๗๘๙၀၁၂၃၄၅၆၇၈၉", "01234567890123456789")
TIME_RE = re.compile(r"^(\d{1,2})(?:\s*[.:]\s*(\d{2}))?(?:\s*น\.?)?$")
NUM_RE = re.compile(r"\d+(?:\.\d+)?")


# --------------------------------------------------------------------------------------------- reading one row (pure)
def _dmy(iso: str) -> str:
    return f"{iso[8:10]}/{iso[5:7]}/{iso[:4]}"


def _clock(minutes: Optional[int]) -> str:
    return "" if minutes is None else attendance.clock_text(minutes % 1440)


def _d(v) -> Optional[date]:
    if isinstance(v, date):
        return v
    try:
        return date.fromisoformat(str(v)[:10]) if v else None
    except ValueError:
        return None


def parse_time(value) -> Optional[int]:
    """'07:00', '7.00', '7', '๗.๓๐' -> minutes after midnight; None for blank. Raises ValueError for anything else (a tick, a ditto)."""
    text = str(value if value is not None else "").translate(DIGITS).strip()
    if not text:
        return None
    m = TIME_RE.match(text)
    if not m:
        raise ValueError(text)
    try:
        return attendance.parse_clock(f"{int(m.group(1)):02d}:{m.group(2) or '00'}")
    except attendance.InvalidAttendance:
        raise ValueError(text)


def _num(value) -> Optional[float]:
    """The first number written ('26', '26 วัน', '๒๖'); None when there is none."""
    m = NUM_RE.search(str(value if value is not None else "").translate(DIGITS).replace(",", ""))
    return float(m.group()) if m else None


def classify(text, remark_class: str = "") -> str:
    """A remark's class: a Thai keyword, else the model's remark_class (any language), else 'other' (free text) or 'none' (blank)."""
    raw = str(text or "").strip()
    for pattern, kind in KEYWORDS:
        if pattern.search(raw):
            return kind
    cls = str(remark_class or "").strip()
    if cls in REMARKS and cls not in ("none", "other"):
        return cls
    return "other" if raw else "none"


def slip_day(row: dict, variant: str = "day_night") -> dict:
    """One slip row read for the checks: {date, bands [{band, in, out, minutes}] (minutes after midnight; out after in, a night crosses
    midnight), worked, minutes (None while a band has one end only), double, ot (hours), remark, kind, label, away, half, off, blank, sure,
    unsure [fields]}. A cell is unsure when the reading says so (sure[field] is False) or it is no time / number; unsure cells never reach
    a recommendation."""
    sure_map = row.get("sure") or {}
    labels = VARIANTS.get(variant) or VARIANTS["day_night"]
    unsure, bands = [], []
    for (a, b), label in zip(PAIRS, labels):
        ends = []
        for f in (a, b):
            raw = str(row.get(f) if row.get(f) is not None else "").strip()
            try:
                ends.append(parse_time(raw))
            except ValueError:
                ends.append(None)
                unsure.append(f)
                continue
            if raw and sure_map.get(f, True) is False:
                unsure.append(f)
        t_in, t_out = ends
        if t_in is None and t_out is None:
            continue
        minutes = (t_out - t_in) % 1440 if t_in is not None and t_out is not None else None
        bands.append({"band": label, "in": t_in, "out": t_out, "minutes": minutes or None})
    ot = None
    raw_ot = str(row.get("ot") if row.get("ot") is not None else "").strip()
    if raw_ot:
        ot = _num(raw_ot)
        if ot is None or not 0 <= ot <= 12 or sure_map.get("ot", True) is False:
            unsure.append("ot")
    remark = str(row.get("remark") or "").strip()
    if remark and sure_map.get("remark", True) is False:
        unsure.append("remark")
    kind = classify(remark, row.get("remark_class"))
    off = bool(row.get("marked_off"))
    if off and kind == "none":
        kind = "off"                                        # "–" or หยุด across the row: marked off, not a blank row
    policy = REMARKS.get(kind, {})
    worked = bool(bands)
    total = sum(b["minutes"] for b in bands) if bands and all(b["minutes"] for b in bands) else None
    return {"date": str(row.get("date") or "")[:10], "bands": bands, "worked": worked, "minutes": total,
            "double": len(bands) >= 2 or bool(policy.get("double")), "ot": ot, "remark": remark, "kind": kind, "label": policy.get("label", ""),
            "away": bool(policy.get("away")) or off, "half": bool(policy.get("half")), "off": off,
            "blank": not worked and not remark and not raw_ot and not off, "sure": not unsure, "unsure": sorted(set(unsure))}


def slip_words(sd: dict) -> str:
    """'กลางวัน 07:00–19:00 · OT 2 · หมายเหตุ ลืมสแกน' -- the slip row as the owner reads it."""
    parts = [f"{b['band']} {_clock(b['in']) or '?'}–{_clock(b['out']) or '?'}" for b in sd["bands"]]
    if sd.get("ot"):
        parts.append(f"OT {sd['ot']:g}")
    if sd.get("remark"):
        parts.append(f"หมายเหตุ {sd['remark']}")
    elif sd.get("off"):
        parts.append("ขีดหยุด")
    return " · ".join(parts)


def facts(sd: dict, slip_id=None) -> dict:
    """What a day panel shows of the slip row."""
    return {"row": sd["date"], "bands": [{"band": b["band"], "in": _clock(b["in"]), "out": _clock(b["out"])} for b in sd["bands"]],
            "ot": sd["ot"], "remark": sd["remark"], "remark_kind": sd["kind"], "remark_label": sd["label"], "words": slip_words(sd), "slip_id": slip_id}


def slip_value(sd: dict, expected: int) -> Optional[float]:
    """How many days the slip row says (FRACTION's scale): 0 away, 0.5 half, 1, 2 ควบกะ; None when it says nothing countable."""
    if sd["away"] and not sd["worked"]:
        return 0.0
    if sd["half"]:
        return 0.5
    if not sd["worked"]:
        return None
    if sd["double"]:
        return 2.0
    if sd["minutes"] is not None and sd["minutes"] < expected * HALF_UNDER:
        return 0.5
    return 1.0


def _value_words(value: float, sd: dict) -> str:
    if value == 0:
        return sd["label"] or "ไม่ได้ทำงาน"
    return {0.5: "ครึ่งวัน", 1.0: "ทำงานเต็มวัน", 2.0: "ควบกะ"}.get(value, f"{value:g} วัน")


# --------------------------------------------------------------------------------------------- slip row vs timetable day (pure)
def _scan_spans(d: dict, near: Optional[int]) -> list[tuple[int, Optional[int]]]:
    """The day's shifts as (start, end) minutes from the day's midnight. A card holds HH:MM only and the shift may have started the
    evening before (the midnight crew's 23:55 counts for the next day, attendance.work_day) or just after midnight: the IN is placed on
    the day, the day before or the day after, whichever is nearest `near` (the slip's start); a card's in_date, when there is one, wins."""
    spans = []
    for s in d.get("shifts") or []:
        tod = parse_time(s["in"])
        offsets = [0] + ([-1440] if tod >= NIGHT_FROM else []) + ([1440] if tod < MORNING_TO else [])
        if s.get("in_date"):
            offsets = [(_d(s["in_date"]) - _d(d["date"])).days * 1440]
        start = min((tod + o for o in offsets), key=lambda x: (abs(x - near) if near is not None else abs(x - tod), x != tod))
        spans.append((start, start + int(s["minutes"]) if s.get("out") else None))
    return spans


def _slip_spans(sd: dict) -> list[tuple[int, int]]:
    return [(b["in"], b["in"] + b["minutes"]) for b in sd["bands"] if b["in"] is not None and b["minutes"]]


def overlap(sd: dict, d: dict) -> int:
    """Minutes the slip row (placed on the day's date) and the day's scans have in common; a lone scan inside (or within TOLERANCE of)
    a slip band counts 1."""
    mine = _slip_spans(sd)
    if not mine:
        return 0
    got = 0
    for s, e in _scan_spans(d, mine[0][0]):
        for a, b in mine:
            if e is None:
                got += 1 if a - TOLERANCE <= s <= b + TOLERANCE else 0
            else:
                got += max(0, min(b, e) - max(a, s))
    return got


def _night(sd: dict) -> bool:
    """A row whose date is open to doubt: a band across midnight, or starting late in the evening or just after midnight. A day row
    (07:00-19:00) is never moved to the next day: that would hide a day the scans do not have."""
    return any(b["in"] + b["minutes"] > 1440 or b["in"] >= NIGHT_FROM or b["in"] < MORNING_TO
               for b in sd["bands"] if b["in"] is not None and b["minutes"])


def match_rows(sdays: list[dict], days: list[dict]) -> dict[str, Optional[str]]:
    """{slip row date: timetable day date or None} -- by time overlap, the row's own date first, then the day before or after (a night or
    midnight crew written on the other row: _night), then the row's own date with the times apart; each day is taken once. None = a slip-only day."""
    by_date = {d["date"]: d for d in days}
    taken: dict[str, str] = {}
    got: dict[str, Optional[str]] = {}
    rows = [sd for sd in sdays if not sd["blank"]]

    def near(iso: str, k: int) -> str:
        return (date.fromisoformat(iso) + timedelta(days=k)).isoformat()
    for sd in rows:                                            # 1. the row's own date, the times overlapping (or no times to place)
        d = by_date.get(sd["date"])
        if d and (overlap(sd, d) > 0 or not _slip_spans(sd)):
            got[sd["date"]], taken[d["date"]] = d["date"], sd["date"]
    for sd in rows:                                            # 2. the day before or after, the times overlapping -- a night or midnight row only
        if sd["date"] in got or not _night(sd):
            continue
        best = max(((overlap(sd, by_date[x]), x) for x in (near(sd["date"], -1), near(sd["date"], 1)) if x in by_date and x not in taken), default=(0, None))
        if best[0] > 0:
            got[sd["date"]], taken[best[1]] = best[1], sd["date"]
    for sd in rows:                                            # 3. the row's own date, the times apart
        if sd["date"] not in got:
            x = sd["date"] if sd["date"] in by_date and sd["date"] not in taken else None
            got[sd["date"]] = x
            if x:
                taken[x] = sd["date"]
    return got


def _time_gap(sd: dict, d: dict) -> Optional[tuple[int, str]]:
    """(the larger of start / end differences in minutes, 'ใบ 07:00–19:00 · สแกน 06:10–19:02') for a complete-scan day; None when the
    slip has no time to compare."""
    mine = [b for b in sd["bands"] if b["in"] is not None or b["out"] is not None]
    spans = [x for x in _scan_spans(d, next((b["in"] for b in mine if b["in"] is not None), None)) if x[1] is not None]
    if not mine or not spans:
        return None
    s_in, s_out = min(x[0] for x in spans), max(x[1] for x in spans)
    gaps = []
    first = mine[0]
    if first["in"] is not None:
        gaps.append(min(abs(first["in"] + k - s_in) for k in (-1440, 0, 1440)))
    last = mine[-1]
    if last["out"] is not None:
        end = last["out"] if last["in"] is None else last["in"] + (last["minutes"] or 0)
        gaps.append(min(abs(end + k - s_out) for k in (-1440, 0, 1440)))
    if not gaps:
        return None
    slip_text = f"{_clock(first['in']) or '?'}–{_clock(last['out']) or '?'}"
    return max(gaps), f"ใบ {slip_text} · สแกน {_clock(s_in)}–{_clock(s_out)}"


def _res(kind: str, status: str, text: str = "", why: str = "", rec: Optional[dict] = None, strength: Optional[str] = None,
         ack: bool = False, link: Optional[str] = None) -> dict:
    """compare_day's answer. status match|differ|info|unsure; rec {decision, manual, label} pre-selected (None = the owner chooses);
    strength clear (ยืนยันชัดเจน) | look (ต้องดู) | None; ack = an information item he ticks ดูแล้ว."""
    return {"kind": kind, "status": status, "text": text, "why": why, "rec": rec, "strength": strength, "ack": ack, "link": link}


def _rec(decision: str, manual: bool = False) -> dict:
    return {"decision": decision, "manual": manual, "label": ADD_LABELS[decision] if manual else attendance.DECISIONS[decision]}


def two_shifts(d: dict, expected: int) -> bool:
    """payroll.two_shifts: a day pay counts as 2 (imported here, not at the top: payroll may come to read slips itself)."""
    from app import payroll
    return payroll.two_shifts(d, expected)


def compare_day(sd: Optional[dict], d: Optional[dict], p: dict, ctx: Optional[dict] = None) -> Optional[dict]:
    """One slip row (slip_day) against one timetable day (None = no day: the slip claims a day the scans do not have) of person p.
    ctx: gap (a machine-gap date), pilot (the row is before PILOT_FROM), span (his first, last day employed), uniform (the slip's times
    are all the same), truck (a second-rate worker, or a เด็กรถ day of his). None = nothing to show."""
    ctx = ctx or {}
    scanned = bool(d and d.get("shifts"))
    if sd is None or sd["blank"]:
        return _res("blank", "match") if scanned else None       # a blank row on a scanned day: never "did not work"
    if not sd["sure"]:
        return _res("unsure", "unsure", "อ่านไม่ชัด", f"ใบลงเวลาอ่านไม่ชัด ({', '.join(sd['unsure'])}) — ให้เสมียนแก้ก่อน")
    res = _compare(sd, d, p, ctx, int(p.get("expected") or attendance.DEFAULT_SHIFT))
    if res and ctx.get("pilot") and (res["rec"] or res["ack"] or res["strength"]):
        # the pilot month (owner, 7 Dec 2026): a row before the slips were handed out is information, never a recommendation
        res = {**res, "rec": None, "strength": None, "ack": False, "status": "info",
               "why": f"{res['why']} (ก่อนเริ่มใช้ใบลงเวลา {PILOT_FROM:%d/%m/%Y})".strip()}
    return res


def _compare(sd: dict, d: Optional[dict], p: dict, ctx: dict, expected: int) -> Optional[dict]:
    review = (d or {}).get("review")
    if review:
        return _decided(sd, d, review, expected)
    if sd["kind"] == "truck" and ctx.get("truck"):
        # a second-rate worker's ride: the truck-day question answers it, never a half / unpaid suggestion (attendance_truck.annotate)
        return _res("truck", "info", "ขึ้นรถ", f"ใบลงเวลาเขียน {sd['remark']}: ตอบวันเด็กรถ", ack=True, link="truck")
    if not (d and d.get("shifts")):
        return _no_scans(sd, p, ctx, expected)
    words = slip_words(sd)
    flag = d.get("flag")
    if flag == "single":                                           # the forgotten scan keeps today's rule; the slip is context
        return _res("single", "info", f"ใบ {words}", "สแกนขาเดียว: ใช้กฎเดิม · เวลาในใบดูประกอบเท่านั้น")
    if flag == "short" and d.get("minor"):                         # MINOR_SHORT: as today
        return _res("minor", "match", "", "")
    policy = REMARKS.get(sd["kind"], {})
    if flag == "short" and policy.get("partial"):
        # a declared partial day: paid by the time actually scanned (owner, 7 Dec 2026: day rate, leave unpaid)
        minutes = int(d.get("minutes") or 0)
        decision = "half" if minutes >= expected / 2 else "unpaid"
        why = f"สแกนทำงาน {minutes // 60}:{minutes % 60:02d} ชม. · ใบลงเวลาเขียน {sd['remark']}"
        if ctx.get("truck"):                                       # may be a เด็กรถ day: the owner judges
            return _res("short_remark", "differ", sd["remark"], why + " · อาจเป็นวันเด็กรถ", None, "look")
        return _res("short_remark", "differ", sd["remark"], why, _rec(decision), "look")
    if sd["away"] or policy.get("partial"):
        return _res("away_scanned", "info", f"ใบเขียน {sd['label'] or sd['remark']}",
                    f"สแกนครบแต่ใบลงเวลาเขียนว่า {sd['label'] or sd['remark']}: อาจเขียนผิดแถว หรือสแกนแทนกัน", ack=True)
    if flag == "ok":
        pay_two = two_shifts(d, expected)
        if sd["double"] and d.get("ask_two"):                      # both say two shifts, but his is not a role that doubles by itself
            return _res("double_ask", "info", "ใบเขียนควบกะ", "ใบเขียนควบกะ และสแกนยาว 2 กะ: นับ 1 วันจนกว่าคุณจะกด ควบกะ", ack=True)
        if sd["double"] and not pay_two:
            return _res("double_slip", "info", "ใบเขียนควบกะ", "ใบเขียนควบกะ สแกนกะเดียว: นับ 1 วันตามสแกน", ack=True)
        if pay_two and not sd["double"] and sd["worked"]:
            return _res("double_scan", "info", "ใบเขียนกะเดียว", "สแกน 2 กะ (นับ 2 วัน) แต่ใบลงเวลาเขียนกะเดียว", ack=True)
    gap = _time_gap(sd, d)
    if gap and gap[0] > TOLERANCE:
        return _res("time", "info", "เวลาไม่ตรง", f"{gap[1]} (ห่าง {gap[0]} นาที) · นับตามสแกน", ack=True)
    if sd["kind"] == "late":
        return _res("late", "match", "มาสาย", f"ใบลงเวลาเขียน {sd['remark']}")
    if sd["kind"] in ("other", "truck"):
        return _res("other", "info", sd["remark"], f"หมายเหตุ: {sd['remark']}")
    return _res("ok", "match")


def _no_scans(sd: dict, p: dict, ctx: dict, expected: int) -> Optional[dict]:
    """A slip row with no timetable day: a claim. Never one click unless the scanner missed most people that day (owner, 7 Dec 2026)."""
    words = slip_words(sd)
    if not sd["worked"]:
        if sd["away"]:
            return _res("leave", "match", sd["label"], f"ไม่มีสแกน · {sd['label']}: ไม่ต้องบันทึก (ไม่จ่าย)")
        if sd["kind"] == "none":
            return None
        return _res("note", "info", sd["remark"], f"ไม่มีสแกน · หมายเหตุ: {sd['remark']}")
    span = ctx.get("span")
    day = _d(sd["date"])
    if span and day and not span[0] <= day <= span[1]:
        why = f"ก่อนวันเริ่มงาน {span[0]:%d/%m/%Y}" if day < span[0] else f"หลังวันออก {span[1]:%d/%m/%Y}"
        return _res("span", "info", why, f"{why} · ใบลงเวลาเขียน {words}", ack=True)
    if sd["away"]:
        return _res("add", "differ", words, f"ไม่มีสแกน · ใบเขียนทั้งเวลาและ {sd['label']}", None, "look")
    if sd["half"] or (sd["minutes"] is not None and sd["minutes"] < expected * HALF_UNDER):
        rec = _rec("half", True)
    elif sd["minutes"] is not None:
        rec = _rec("approve", True)
    else:
        return _res("add", "differ", words, f"ไม่มีสแกน · ใบลงเวลาเขียนเวลาไม่ครบ ({words})", None, "look")
    if sd["double"]:
        words += " (ควบกะต้องมีสแกน: เสนอ 1 วัน)"
    if ctx.get("gap"):
        why = f"วันนั้นเครื่องสแกนไม่มีสแกนของคนส่วนใหญ่ · ใบลงเวลาเขียน {words}"
        strength = "look" if ctx.get("uniform") else "clear"
    else:
        why, strength = f"ไม่มีสแกน · ใบลงเวลาบอกว่าทำงาน {words}", "look"
    if ctx.get("uniform"):
        why += " · เวลาในใบเหมือนกันทุกวัน"
    return _res("add", "differ", rec["label"], why, rec, strength)


def _decided(sd: dict, d: dict, review: dict, expected: int) -> dict:
    """A day the owner has decided: never suggested again, never overwritten; a slip that says otherwise is said once."""
    implied = slip_value(sd, expected)
    decision = review.get("decision")
    paid = attendance.FRACTION.get(decision)
    if implied is None or paid is None or paid == implied:
        return _res("decided", "match")
    if d.get("flag") == "single" and decision in ("half", "full_penalty") and implied == 1.0:
        return _res("decided", "match")                            # the forgotten-scan rule: the slip never takes it away
    label = review.get("label") or attendance.DECISIONS.get(decision, decision)
    return _res("decided", "info", "ตัดสินแล้ว", f"คุณตัดสินแล้ว: {label} · ใบลงเวลาบอก: {_value_words(implied, sd)}", ack=True)


# --------------------------------------------------------------------------------------------- month-level checks (pure)
def machine_gap_days(people: list[dict], missing: dict[str, int], first: date, last: date) -> set[str]:
    """Dates the scanner missed most people: fewer people scanned than GAP_SHARE of a usual day (the middle count over first..last) AND
    at least GAP_MIN_CLAIMS enrolled people's slips say worked with no scans. The scanner's side decides: slips alone (a few friends, or
    new hires not enrolled yet, who never scan) can never make a day one click (owner, 7 Dec 2026: "clear" only when the machine missed
    most people)."""
    if last < first:
        return set()
    scanned: dict[str, int] = {}
    for p in people:
        for d in p.get("days") or []:
            if d.get("shifts"):
                scanned[d["date"]] = scanned.get(d["date"], 0) + 1
    dates = [(first + timedelta(days=i)).isoformat() for i in range((last - first).days + 1)]
    counts = sorted(scanned.get(x, 0) for x in dates)
    usual = counts[len(counts) // 2]
    return {x for x in dates if missing.get(x, 0) >= GAP_MIN_CLAIMS and scanned.get(x, 0) < usual * GAP_SHARE}


def uniform_flag(sdays: list[dict], days: list[dict]) -> bool:
    """Every written row the same to the minute while his scans' starts vary by UNIFORM_SPREAD or more: 'เวลาในใบเหมือนกันทุกวัน'.
    Information only; nobody is accused (round times are expected -- owner, 7 Dec 2026)."""
    times = [(b["in"], b["out"]) for sd in sdays for b in sd["bands"][:1] if sd["worked"] and b["in"] is not None and b["out"] is not None]
    if len(times) < UNIFORM_ROWS or len(set(times)) != 1:
        return False
    starts = [parse_time(d["shifts"][0]["in"]) for d in days if d.get("shifts") and all(s.get("out") for s in d["shifts"])]
    spread = max((attendance._clock_gap(a, b) for a in starts for b in starts), default=0)
    return spread >= UNIFORM_SPREAD


def scan_ot(d: dict, expected: int) -> int:
    """Minutes past his shift by the scans, Saraburi's cash OT measure: max(0, minutes - shift - LATE_GRACE), never d.ot_minutes (always
    0 at Saraburi). A day pay counts as 2 is measured against two shifts."""
    if not d.get("shifts") or not all(s.get("out") for s in d["shifts"]):
        return 0
    shift = expected * (2 if two_shifts(d, expected) else 1)
    return max(0, int(d.get("minutes") or 0) - shift - attendance.LATE_GRACE)


def fingerprint(items: list[dict]) -> str:
    """A stable hash of what the owner is asked: the open items (key, kind, recommendation, words). apply_slip_items refuses a stale tab."""
    open_ = sorted(([i["key"], i["kind"], (i.get("rec") or {}).get("decision"), bool((i.get("rec") or {}).get("manual")), i.get("why", "")]
                    for i in items if i.get("open")), key=lambda x: x[0])
    return hashlib.sha256(json.dumps(open_, ensure_ascii=False).encode("utf-8")).hexdigest()[:20]


def note_words(note: dict) -> str:
    """The pay page's note: 'ใบลงเวลา: ตรวจแล้ว · ไม่ตรง 3 · รอตัดสิน 2' (never holds the export -- owner, 7 Dec 2026)."""
    if not note.get("slips"):
        return ""
    state = "ตรวจแล้ว" if note.get("checked") else "ยังตรวจไม่ครบ"
    return f"ใบลงเวลา: {state} · ไม่ตรง {note.get('mismatch', 0)} · รอตัดสิน {note.get('open', 0)}"


# --------------------------------------------------------------------------------------------- from the store (pure)
def _ot_cell(value) -> str:
    """timeslip's OT (0 for a blank cell, a whole number, or the text read when not sure) -> this module's ('' blank)."""
    if value is None or value == "" or value == 0:
        return ""
    return str(value)


def from_store(got: Optional[dict]) -> list[dict]:
    """app/timeslip.slips_for(month) -> the slips attach() reads: its checked slips (each row's OT 0 = blank, the รวม row's OT as
    ot_row) and its pending ones (read, a clash, held: grey, the clerk's) as they are. Nothing else changes: a cell that is not sure
    keeps its text with sure[field] False, a "–" comes as "" with marked_off."""
    if not got:
        return []
    out = []
    for s in got.get("slips") or []:
        rows = [{**r, "ot": _ot_cell(r.get("ot"))} for r in s.get("rows") or []]
        summary = s.get("summary") or {}
        out.append({**{k: v for k, v in s.items() if k not in ("rows", "days", "summary")}, "rows": rows,
                    "summary": {"total_days": summary.get("total_days"), "total_ot": summary.get("total_ot"),
                                "ot_row": summary.get("total_ot_row"), "remark": summary.get("remark") or ""}})
    out.extend(dict(s) for s in got.get("pending") or [])
    return out


# --------------------------------------------------------------------------------------------- attach
def _span(month: str, emp: Optional[dict]) -> Optional[tuple[date, date]]:
    """His own days of the pay month (as attendance_truck.span_of): from start_date, to a leaver's end_date."""
    if not emp:
        return None
    start, end = attendance.month_range(month)
    sd, ed = _d(emp.get("start_date")), _d(emp.get("end_date"))
    if emp.get("status") != "resigned":
        ed = None
    return (max(start, sd) if sd else start), (min(end, ed) if ed else end)


def _loaded_to(out: dict, meta: dict) -> Optional[date]:
    """The last day the scans are in for: meta / out "loaded_to", else the latest upload's period_end, else the day before the latest
    scanned day (its night OUT may be in the next file)."""
    for v in (meta.get("loaded_to"), out.get("loaded_to")):
        if _d(v):
            return _d(v)
    ends = [_d(u.get("period_end")) for u in out.get("uploads") or [] if _d(u.get("period_end"))]
    if ends:
        return max(ends)
    scanned = [d["date"] for p in out.get("people") or [] for d in p.get("days") or [] if d.get("shifts")]
    return date.fromisoformat(max(scanned)) - timedelta(days=1) if scanned else None


def _fix(slip: dict, kind: str, text: str, row: str = "") -> dict:
    return {"slip_id": slip.get("slip_id"), "employee_id": slip.get("employee_id"), "code": slip.get("code") or "", "name": slip.get("name") or "",
            "kind": kind, "date": row, "text": text}


def _item(eid: str, code: str, name: str, iso: str, res: dict, slip_id, acks: dict, reviewed: bool, extra: bool) -> dict:
    key = f"{eid}:{iso}:{res['kind']}"
    acked = res["ack"] and key in acks
    owner = res["strength"] is not None or res["ack"]
    return {"key": key, "employee_id": eid, "code": code, "name": name, "date": iso, "kind": res["kind"], "status": res["status"],
            "text": res["text"], "why": res["why"], "rec": res["rec"], "strength": res["strength"], "ack": res["ack"], "acked": acked,
            "link": res["link"], "extra": extra, "slip_id": slip_id,
            "group": "clear" if res["strength"] == "clear" else "look" if res["strength"] == "look" else "info",
            "open": owner and not acked and not reviewed, "note": (NOTE_PREFIX + res["why"])[:300]}


def attach(out: dict, slips: list[dict], meta: Optional[dict] = None) -> dict:
    """Lay the month's slips (see the module doc; the shape is timeslip.slips_for) over the timetable `out` (attendance.build_month).
    meta: {loaded_to, employees {id: {code, name, start_date, end_date, status, position, branch}}, second_rate [ids], acks {key: ...},
    exported {at} | None}. Only adds keys; returns out."""
    meta = meta or {}
    month = out.get("month") or FIRST_MONTH
    first, last = attendance.month_range(month)
    loaded_to = _loaded_to(out, meta)
    upto = min(last, loaded_to) if loaded_to else None
    emps = meta.get("employees") or {}
    acks = meta.get("acks") or {}
    second = set(meta.get("second_rate") or [])
    people = {p["employee_id"]: p for p in out.get("people") or []}
    fix: list[dict] = []
    slip_people: list[dict] = []
    by_eid: dict[str, list[dict]] = {}
    for s in slips or []:
        state = s.get("state") or "checked"
        if state in SKIP_STATES:
            continue
        if not s.get("employee_id"):
            slip_people.append({"kind": "unmatched", "slip_id": s.get("slip_id"), "code": s.get("code") or "", "name": s.get("name") or "",
                                "employee_id": None, "extra": [], "text": "ไม่รู้ว่าเป็นใคร"})
            fix.append(_fix(s, "unmatched", "ไม่รู้ว่าเป็นใคร — เลือกพนักงาน"))
            continue
        by_eid.setdefault(s["employee_id"], []).append(s)

    # 1. each person's one checked slip, read; the rest settled by the clerk first
    work: dict[str, dict] = {}
    waiting = 0                                                    # slips read but not checked by the clerk yet
    for eid, mine in by_eid.items():
        p = people.get(eid)
        live = [s for s in mine if (s.get("state") or "checked") not in FIX_STATES]
        held = [s for s in mine if (s.get("state") or "checked") in FIX_STATES or s.get("hold")]
        for s in held:
            fix.append(_fix(s, s.get("state") if s.get("state") in FIX_STATES else "held", s.get("hold") or "ใบซ้ำ ไม่ตรงกัน — เลือกใบเดียว"))
        if held or len(live) != 1:
            if len(live) > 1 and not held:
                for s in live:
                    fix.append(_fix(s, "clash", "พบใบลงเวลา 2 ใบ — เลือกใบเดียว"))
            _hold(p, mine[0], "held", "ใบ: รอเสมียน", slip_people)
            continue
        s = live[0]
        if s.get("variant") not in VARIANTS:
            fix.append(_fix(s, "variant", "ไม่รู้แบบฟอร์ม (หัวคอลัมน์) — ตรวจใบนี้"))
            _hold(p, s, "held", "ใบ: รอเสมียน", slip_people)
            continue
        if (s.get("state") or "checked") != "checked":           # not checked by the clerk: shown grey, no recommendation
            waiting += 1
            _hold(p, s, "pending", "ใบ: ยังไม่ตรวจ", slip_people)
            continue
        sdays = [slip_day(r, s["variant"]) for r in s.get("rows") or [] if first.isoformat() <= str(r.get("date") or "")[:10] <= last.isoformat()]
        for sd in sdays:
            if not sd["sure"]:
                fix.append(_fix(s, "unsure", f"{_dmy(sd['date'])} อ่านไม่ชัด ({', '.join(sd['unsure'])})", sd["date"]))
        days = (p or {}).get("days") or []
        work[eid] = {"slip": s, "p": p, "sdays": sdays, "match": match_rows(sdays, days)}

    # 2. the machine-gap days: who scanned against what the enrolled people's slips claim (a person with no timetable row is all
    #    missing by definition, and a row on a date he has scans was matched elsewhere: neither says the machine failed)
    missing: dict[str, int] = {}
    for w in work.values():
        if w["p"] is None:
            continue
        own = {d["date"] for d in w["p"].get("days") or [] if d.get("shifts")}
        for sd in w["sdays"]:
            if sd["worked"] and sd["sure"] and w["match"].get(sd["date"]) is None and sd["date"] not in own:
                missing[sd["date"]] = missing.get(sd["date"], 0) + 1
    gaps = machine_gap_days(out.get("people") or [], missing, first, upto) if upto else set()

    # 3. every person's days
    items: list[dict] = []
    matched = 0
    for eid, w in work.items():
        s, p, sdays = w["slip"], w["p"], w["sdays"]
        emp = emps.get(eid) or {}
        code = (p or {}).get("code") or emp.get("code") or s.get("code") or ""
        name = (p or {}).get("name") or emp.get("name") or s.get("name") or ""
        person = p or {"employee_id": eid, "expected": emp.get("expected") or attendance.expected_minutes(emp.get("branch") or "สระบุรี"), "days": []}
        expected = int(person.get("expected") or attendance.DEFAULT_SHIFT)
        truck = eid in second or bool((p or {}).get("truck"))
        truck_days = set(((p or {}).get("truck") or {}).get("days") or [])      # set once attendance_truck.annotate ran (apply_slip_items)
        by_row = {sd["date"]: sd for sd in sdays}
        day_dates = {d["date"] for d in person.get("days") or []}
        row_of = {v: k for k, v in w["match"].items() if v}
        uniform = bool(s.get("uniform")) or uniform_flag(sdays, person.get("days") or [])
        span = _span(month, emp) if emp else None
        block = {"slip_id": s.get("slip_id"), "state": "checked", "items": [], "extra": [], "fix": [f for f in fix if f["slip_id"] == s.get("slip_id") and s.get("slip_id") is not None],
                 "uniform": uniform, "summary": {"match": 0, "leave": {}, "late": 0}}
        ot_days = []

        def ctx_for(iso: str) -> dict:
            return {"gap": iso in gaps, "pilot": iso < PILOT_FROM.isoformat(), "span": span, "uniform": uniform, "truck": truck or iso in truck_days}
        for d in person.get("days") or []:
            sd = by_row.get(row_of.get(d["date"], ""))
            res = compare_day(sd, d, person, ctx_for(d["date"]))
            if sd and sd["sure"] and (sd["ot"] or scan_ot(d, expected)):
                slip_min, scan_min = int(round((sd["ot"] or 0) * 60)), scan_ot(d, expected)
                ot_days.append({"date": d["date"], "slip": sd["ot"] or 0, "scan_minutes": scan_min, "differ": abs(slip_min - scan_min) > OT_GAP})
            if res is None:
                continue
            d["slip"] = {**res, **({"facts": facts(sd, s.get("slip_id"))} if sd else {})}
            _count(block["summary"], res, sd)
            if res["status"] == "match":
                matched += 1
            if res["strength"] or res["ack"]:
                it = _item(eid, code, name, d["date"], res, s.get("slip_id"), acks, bool(d.get("review")), False)
                block["items"].append(it)
                d["slip"]["key"] = it["key"]
        for sd in sdays:                                            # the slip's days with no timetable day: extra, never p["days"]
            if w["match"].get(sd["date"]) is not None or sd["blank"]:
                continue
            if upto is None or sd["date"] > upto.isoformat():
                continue                                            # the scan file is not in for that day yet
            if sd["date"] in day_dates:
                # his own date is a timetable day another row (a night / midnight one) was matched to: the slip never upgrades a scanned
                # day (owner, 7 Dec 2026), so this row is shown, never suggested
                res = _res("moved", "info", "แถวนี้จับคู่กับวันอื่น",
                           f"วันนี้มีในตารางเวลาแล้ว (จับคู่กับแถวอื่นของใบ) · ใบลงเวลาเขียน {slip_words(sd)} · นับตามสแกน")
            else:
                res = compare_day(sd, None, person, ctx_for(sd["date"]))
            if res is None:
                continue
            _count(block["summary"], res, sd)
            entry = {"date": sd["date"], **res, "facts": facts(sd, s.get("slip_id"))}
            if res["strength"] or res["ack"]:
                it = _item(eid, code, name, sd["date"], res, s.get("slip_id"), acks, False, True)
                block["items"].append(it)
                entry["key"] = it["key"]
            block["extra"].append(entry)
        block["ot"] = _ot_block(ot_days, sdays, s.get("summary") or {})
        written = _num((s.get("summary") or {}).get("total_days"))
        block["summary"].update(written_days=written, written_ot=_num((s.get("summary") or {}).get("total_ot")))
        if p is not None and written is not None:
            res = _sum_check(p, written, first, last)
            if res:
                block["items"].append(_item(eid, code, name, "summary", res, s.get("slip_id"), acks, False, False))
            block["summary"]["counted_days"] = _counted(p, first, last)
        if p is not None:
            p["slip"] = block
        else:
            slip_people.append({"kind": "no_timetable", "slip_id": s.get("slip_id"), "employee_id": eid, "code": code, "name": name,
                                "extra": block["extra"], "items": block["items"], "summary": block["summary"], "text": "ไม่มีในตารางเวลา (ไม่มีสแกน)"})
        items.extend(block["items"])

    open_ = [i for i in items if i["open"]]
    exported = meta.get("exported")
    note = {"slips": len(work) + waiting + sum(1 for x in slip_people if x["kind"] == "unmatched"),
            "checked": bool(work) and not fix and not waiting,
            "mismatch": sum(1 for i in items if i["status"] != "match"), "open": len(open_)}
    out["slip"] = {"items": items, "fix": fix, "fingerprint": fingerprint(items), "gap_days": sorted(gaps),
                   "loaded_to": loaded_to.isoformat() if loaded_to else None, "pilot_from": PILOT_FROM.isoformat(), "match": matched,
                   "counts": {"clear": sum(1 for i in open_ if i["group"] == "clear"), "look": sum(1 for i in open_ if i["group"] == "look"),
                              "info": sum(1 for i in open_ if i["group"] == "info"), "fix": len(fix)},
                   "exported": ({"at": exported.get("at") if isinstance(exported, dict) else None, "text": EXPORTED} if exported else None),
                   "bulk": not exported, "note": note, "note_words": note_words(note)}
    out["slip_people"] = slip_people
    totals = out.setdefault("totals", {})
    totals["slip_mismatch"] = note["mismatch"]
    totals["slip_open"] = note["open"]
    return out


def _hold(p: Optional[dict], s: dict, state: str, text: str, slip_people: list[dict]) -> None:
    """A slip that recommends nothing yet (the clerk's check, a clash, an unknown form): its days say so, grey."""
    if p is None:
        slip_people.append({"kind": "no_timetable", "slip_id": s.get("slip_id"), "employee_id": s.get("employee_id"), "code": s.get("code") or "",
                            "name": s.get("name") or "", "state": state, "extra": [], "items": [], "text": text})
        return
    for d in p.get("days") or []:
        d["slip"] = _res(state, state, text)
    p["slip"] = {"slip_id": s.get("slip_id"), "state": state, "items": [], "extra": [], "fix": []}


def _count(summary: dict, res: dict, sd: Optional[dict]) -> None:
    if res["status"] == "match" and res["kind"] != "leave":
        summary["match"] += 1
    if res["kind"] == "leave" and sd:
        summary["leave"][sd["label"]] = summary["leave"].get(sd["label"], 0) + 1
    if sd and sd["kind"] == "late":
        summary["late"] += 1


def _ot_block(ot_days: list[dict], sdays: list[dict], summary: dict) -> dict:
    """Slip OT vs scan OT -- information only, a separate list: Saraburi OT is paid in cash outside payroll."""
    return {"days": ot_days, "slip_hours": sum(sd["ot"] or 0 for sd in sdays if sd["sure"]), "written": _num(summary.get("total_ot")),
            "written_row": _num(summary.get("ot_row")), "scan_minutes": sum(x["scan_minutes"] for x in ot_days),
            "differ": sum(1 for x in ot_days if x["differ"])}


def _counted(p: dict, first: date, last: date) -> float:
    from app import payroll
    att = payroll.count_attendance(p, first, last)
    return float(att["total"]) if att else 0.0


def _sum_check(p: dict, written: float, first: date, last: date) -> Optional[dict]:
    """The bookkeeper's สรุป จำนวนวันทำงาน vs what IceBox counts after the decisions: one person-level ดูแล้ว item."""
    from app import payroll
    att = payroll.count_attendance(p, first, last) or {"total": 0.0, "open": []}
    counted = float(att["total"])
    if abs(counted - written) < 0.01:
        return None
    waiting = f" (รอตัดสิน {len(att['open'])} วัน)" if att["open"] else ""
    return _res("sum_days", "info", "สรุปวันไม่ตรง", f"ใบสรุป {written:g} วัน · IceBox นับ {counted:g} วัน{waiting}: ใช้ตามรายวัน", ack=True)
