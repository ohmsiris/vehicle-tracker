"""
วันเด็กรถ on the timetable (เวลาทำงาน, #attendance) -- owner, 29 Nov 2026: "when i confirm timetable I should be able to see which days they
work as เด็กรถ too, if it isnt a full day you should suggest possible เด็กรถ days too so i can decide straight away"; then, the same day,
ONE system instead of suggestions to tap: "you auto click 'เป็นเด็กรถ' for me when detecting. But the button should be an off switch for me
in that case instead"; and "when warning ที่ต้องตัดสิน can you mark วันเป็นเด็กรถ as ต้องตัดสิน too so im aware".

A production worker with a second daily rate (employee_pay_rules.rate2, 390 / 344) at สระบุรี (the branch whose days come from this page,
payroll.ATT_BRANCH) is paid the second rate for a day he only rode a route truck out and back. The pay page (app/payroll.py) splits his
days two ways, and this page shows the very same split, over his own days of the period (start_date / a leaver's end_date):
  driver  he rides with one route driver (rides_with): his truck-only days are worked out from the driver's own days (payroll.truck_dates),
          read-only here ("ตามวันที่คนขับออกรถ").
  owner   anyone else: the days the scans show as a ride (candidates, detected) are เด็กรถ days by themselves, and the owner switches any
          day on or off.

Detected (candidates, pure): a counted day whose first scan is EARLY_MINUTES or more before his usual start (the trucks leave at 04:00 -
06:00; 2 - 4/11/2026 ลามิน 05:36 against about 07:51 = 2:15, 25/11/2026 แทะมิน 04:29 against 07:50), or a complete day at least SHORT_MINUTES
short of his shift that started about on time (out and back is 8 - 9 hours of a 12-hour shift; a late start or a night shift is not a ride).
His usual start is the middle start of his own complete days in the WINDOW_DAYS before the day, and again in those after it -- the days
just outside the period count too (attendance.build_month edge_starts): an early start must be early against both (one side alone where
only one has enough days) -- not against the whole month: เชน (SB-FR080) moved to a 04:30 - 06:00 start from 13/11/2026, so the days after
the change are not early against the days that follow them.

The month's เด็กรถ days (effective, pure) = (detected - the owner's "no") | the owner's "yes", where
  yes  employee_pay_rules.truck_days {"YYYY-MM": ["YYYY-MM-DD", ...]} -- the days he switched on, or confirmed (ถูกแล้ว);
  no   employee_pay_rules.truck_plant {"YYYY-MM": {"no": ["YYYY-MM-DD", ...], "box": true}} (schema_v101.sql) -- the detected days he
       switched off;
unless the pay page's box "วันออกรถ (344) งวดนี้" settled the month (truck_plant[month].box with truck_days[month] typed there): then
what is typed is the whole list, as before. A month is never "unsettled" any more: no detection and no switch = no เด็กรถ day.
A detected day he has not looked at (on by itself, not in "yes") is "รอตรวจ": counted among the timetable's ค้างตัดสิน so he sees it, paid
at the second rate all the same, and never a blocker on the pay page (its note says ยังไม่ได้ตรวจ). Writing a switch (apply, pure):
  on   the date into "yes", out of "no" (a detected day switched back on is then checked, not รอตรวจ again);
  off  the date out of "yes"; into "no" only when it is detected (a day he only switched on goes back to nothing stored);
  ถูกแล้ว / confirm  the detected days still รอตรวจ into "yes" (one date, or all of his) -- never the attendance flag's own decision.
truck_days[month] is dropped when "yes" is empty outside the box (the pay page fills its box with the whole effective list, not
truck_days, while the month is automatic). A เด็กรถ date whose day was decided ไม่จ่าย is paid nothing at either rate: said, never a
date to check (review, 29 Nov 2026: a confirmed day later decided ไม่จ่าย blocked the export).
Saving: the owner only, like the pay rule (PUT /api/payroll/truck-day/<employee id>, app/main.py); any pay month can be changed (nothing locks); the
write is made only on the rule as it was read (its updated_at), so two quick taps never lose one.
"""
from __future__ import annotations

import logging
import uuid
from datetime import date, datetime, timedelta, timezone
from typing import Any, Optional

import httpx

from app import attendance, payroll, supabase
from app.accounting import period_bounds
from app.rates import rate_on

logger = logging.getLogger("attendance_truck")

EARLY_MINUTES = 120          # a first scan this much before his usual start is an early start (a truck leaving) ...
EARLY_LIMIT = 6 * 60         # ... but not more than this: a start half a day off is a night shift, not a ride
SHORT_MINUTES = 120          # a complete day at least this much short of his shift (12 h - 2 h = under 10 h) ...
LATE_OK = 30                 # ... that started no later than this after his usual start, and did not run past midnight
WINDOW_DAYS = 10             # his usual start: the middle start of his complete days this many days before the day, and after it ...
MIN_SIDE = 3                 # ... a side with at least this many of them counts; with neither, the whole month's
TRIES = 3                    # a rule changed between the read and the write is read again this many times (answer)
NEED_V101 = "ฐานข้อมูลยังไม่มีช่องเก็บวันที่ปิดเด็กรถ — ต้องรัน schema_v101.sql ก่อน"
RULE_COLS = "employee_id,pay_group,rate2,rides_with,route_until,truck_days,updated_at"


def _tod(hhmm: str) -> int:
    return int(hhmm[:2]) * 60 + int(hhmm[3:5])


def _early_by(start: int, usual: int) -> int:
    """How many minutes `start` is before `usual` (negative = after), the short way round the clock."""
    return ((usual - start + 720) % 1440) - 720


def _median(values: list[int]) -> Optional[int]:
    if not values:
        return None
    ref = values[0]
    rel = sorted(((v - ref + 720) % 1440) - 720 for v in values)         # unwrapped around one of them (a start at 23:50 and 00:10)
    return int((ref + rel[len(rel) // 2]) % 1440)


def _counted(d: dict) -> bool:
    """A day that is paid something (or may be, once decided): not ไม่จ่าย, not a day added by hand without scans."""
    return bool(d.get("shifts")) and (d.get("review") or {}).get("decision") != "unpaid"


def _complete(d: dict) -> bool:
    return bool(d.get("shifts")) and all(s.get("out") for s in d["shifts"])


def _in_span(iso: str, span: Optional[tuple[date, date]]) -> bool:
    return span is None or span[0] <= date.fromisoformat(iso) <= span[1]


def candidates(person: dict, span: Optional[tuple[date, date]] = None) -> list[dict]:
    """The days of one attendance person (app/attendance.py build_month) that look like a truck-only day, within his own days of the
    period (span = (first, last), None = the whole period). Pure.
    [{date, in, out, minutes, usual, early, short, single}] -- early / short in minutes (0 = not), usual = his usual start then."""
    days = person.get("days") or []
    own = [(date.fromisoformat(d["date"]), _tod(d["shifts"][0]["in"])) for d in days if _complete(d)]
    edge = [(date.fromisoformat(x), _tod(t)) for x, t in person.get("edge_starts") or []]
    base = own + edge
    month_usual = _median([t for _d, t in own])
    expected = int(person.get("expected") or attendance.DEFAULT_SHIFT)
    out = []
    for d in days:
        if not _counted(d) or not _in_span(d["date"], span):
            continue
        day, first = date.fromisoformat(d["date"]), d["shifts"][0]
        start = _tod(first["in"])
        before = [t for x, t in base if 0 < (day - x).days <= WINDOW_DAYS]
        after = [t for x, t in base if 0 < (x - day).days <= WINDOW_DAYS]
        sides = [_median(v) for v in (before, after) if len(v) >= MIN_SIDE] or ([month_usual] if month_usual is not None else [])
        gaps = [_early_by(start, u) for u in sides]
        usual = sides[gaps.index(min(gaps))] if gaps else None            # said against the nearer of the two
        early = min(gaps) if gaps and all(EARLY_MINUTES <= g <= EARLY_LIMIT for g in gaps) else 0
        minutes = int(d.get("minutes") or 0)
        on_time = all(g >= -LATE_OK for g in gaps) and not any(s.get("next_day") for s in d["shifts"])
        short = (expected - minutes if person.get("fixed") and _complete(d) and on_time and 0 < minutes and expected - minutes >= SHORT_MINUTES
                 else 0)
        if not (early or short):
            continue
        last = d["shifts"][-1]
        out.append({"date": d["date"], "in": first["in"], "out": last.get("out"), "minutes": minutes if _complete(d) else None,
                    "usual": attendance.clock_text(usual), "early": early, "short": short, "single": not _complete(d)})
    return out


# --------------------------------------------------------------------------------------------- the owner's switches (pure)
def plant_of(rule: Optional[dict], month: str) -> tuple[set[str], bool]:
    """(the detected dates the owner switched off, whether the pay page's box marked the month) from employee_pay_rules.truck_plant.
    Reads {"no": [...], "box": true}; an older list (only "no") or "all" (only "box") too."""
    raw = (rule or {}).get("truck_plant")
    v = raw.get(month) if isinstance(raw, dict) else None
    if v == "all":
        return set(), True
    if isinstance(v, list):
        return {str(x)[:10] for x in v}, False
    if isinstance(v, dict):
        no = v.get("no")
        return ({str(x)[:10] for x in no} if isinstance(no, list) else set()), bool(v.get("box"))
    return set(), False


def plant_value(no: set[str], box: bool) -> dict:
    """What truck_plant[month] holds: kept even when empty -- the month was written on this page or in the box (schema_v101.sql's fill
    of the months typed before it was run looks for rows never written)."""
    return {"no": sorted(no), **({"box": True} if box else {})}


def with_box(rule: dict, month: str, on: bool) -> dict:
    """truck_plant after the pay page's box set (on) or forgot a month: only the box mark changes, the switches made here stay."""
    raw = rule.get("truck_plant")
    months = dict(raw) if isinstance(raw, dict) else {}
    no, _box = plant_of(rule, month)
    months[month] = plant_value(no, on)
    return months


def box_only(rule: dict) -> dict:
    """A database without schema_v101.sql: every month the box set reads as settled in the box (nothing can be switched off then)."""
    td = rule.get("truck_days")
    return {**rule, "truck_plant": {m: {"no": [], "box": True} for m in td} if isinstance(td, dict) else None}


def marks(rule: Optional[dict], month: str) -> tuple[set[str], set[str], bool]:
    """(yes: the dates in truck_days[month], no: the dates switched off, box: the month settled in the pay page's box -- its mark AND
    the month typed there). Pure."""
    td = (rule or {}).get("truck_days")
    has = isinstance(td, dict) and month in td
    yes = {str(x)[:10] for x in td[month]} if has and isinstance(td[month], list) else set()
    no, box = plant_of(rule, month)
    return yes, no, box and has


def effective(detected, rule: Optional[dict], month: str) -> dict:
    """The month's เด็กรถ days of an owner-kind person from the dates the scans show as rides (detected) and his switches (pure):
    {days: every เด็กรถ date, auto: those that are detected (outside the box), unchecked: the auto ones he has not looked at yet (not
    in yes: รอตรวจ), off: the detected dates that are not เด็กรถ days, whole: the box settled the month}. Sorted ISO dates."""
    det = sorted(set(detected))
    yes, no, box = marks(rule, month)
    days = set(yes) if box else (set(det) - no) | yes
    return {"days": sorted(days), "auto": [] if box else [d for d in det if d in days],
            "unchecked": [] if box else [d for d in det if d in days and d not in yes], "off": [d for d in det if d not in days], "whole": box}


def effective_of(person: Optional[dict], rule: Optional[dict], month: str, span: Optional[tuple[date, date]] = None) -> dict:
    """effective() over one attendance person's detected days (candidates). Pure."""
    return effective([c["date"] for c in candidates(person, span)] if person else [], rule, month)


def span_of(month: str, emp: Optional[dict]) -> tuple[date, date]:
    """His own days of the period, as the pay page counts them (payroll.roster): from start_date, to a leaver's end_date."""
    start, end = attendance.month_range(month)
    e = emp or {}
    sd = payroll._d(e.get("start_date"))
    ed = payroll._d(e.get("end_date")) if e.get("status") == "resigned" else None
    return (max(start, sd) if sd else start), (min(end, ed) if ed else end)


def block(person: dict, rule: dict, month: str, driver: Optional[dict] = None, span: Optional[tuple[date, date]] = None) -> dict:
    """What the timetable shows of one second-rate person for the month (pure): {rate2, source driver|owner, driver, days [เด็กรถ dates],
    auto [detected, on], unchecked [auto, รอตรวจ], off [detected, off], not_counted [his dates that are no counted day], undecided [his
    dates whose flag is not decided yet: they count once it is], unpaid [his dates decided ไม่จ่าย: nothing to check], truck, plant,
    whole, candidates [+ state auto|checked|box|off], open (= unchecked), waiting}."""
    first, last = span or attendance.month_range(month)
    att = payroll.count_attendance(person, first, last) or {"total": 0.0, "days": [], "open": []}
    rate2 = payroll._f(rule.get("rate2"))
    if driver and not driver.get("early"):
        dated = payroll.truck_dates(att, driver, first, last)
        truck = round(sum(w for _d, w in dated), 2)
        return {"rate2": rate2, "source": "driver", "driver": driver.get("who") or "", "days": [d.isoformat() for d, _w in dated], "auto": [],
                "unchecked": [], "off": [], "not_counted": [], "undecided": [], "unpaid": [], "truck": truck, "plant": round(att["total"] - truck, 2), "whole": False,
                "candidates": [], "open": 0, "waiting": len(att["open"])}
    cands = candidates(person, (first, last))
    eff = effective([c["date"] for c in cands], rule, month)
    on, todo = set(eff["days"]), set(eff["unchecked"])
    good, bad, by_day = payroll.owner_truck_map(att, [date.fromisoformat(x) for x in eff["days"]], first, last)
    waits, nopay = set(att["open"]), payroll.unpaid_days(att)
    truck = round(sum(by_day.values()), 2)
    # state: off (not a เด็กรถ day), box (on because the pay page's box lists it: the box is the whole list), auto (on by itself, รอตรวจ),
    # checked (ถูกแล้ว, or switched back on)
    cands = [{**c, "state": "off" if c["date"] not in on else "box" if eff["whole"] else "auto" if c["date"] in todo else "checked"} for c in cands]
    return {"rate2": rate2, "source": "owner", "driver": "", "days": eff["days"], "auto": eff["auto"], "unchecked": eff["unchecked"], "off": eff["off"],
            "not_counted": [d.isoformat() for d in bad if d not in waits and d not in nopay], "undecided": [d.isoformat() for d in bad if d in waits],
            "unpaid": [d.isoformat() for d in bad if d in nopay],
            "truck": truck, "plant": round(att["total"] - truck, 2), "whole": eff["whole"], "candidates": cands, "open": len(eff["unchecked"]),
            "waiting": len(att["open"])}


def held_dates(t: dict) -> set[str]:
    """The days of a block that must not take the timetable's bulk "half a day" suggestion: its เด็กรถ days (a whole day at the second
    rate) -- a detected day switched off is a plant day like any other."""
    return set(t["days"])


def suggestions(person: dict, t: Optional[dict]) -> dict:
    """{date: the day's "half a day" suggestion or None} of one person after his เด็กรถ days took theirs away (as annotate does): sent
    with a switch's answer, so the page's "ใช้ตามข้อเสนอทั้งหมด (N)" counts what the server would apply (review, 29 Nov 2026: a day
    switched on kept its suggestion on the page, a detected one switched off got one the page never showed)."""
    held = held_dates(t) if t else set()
    return {d["date"]: (None if d["date"] in held else d.get("suggest")) for d in person.get("days") or []}


# --------------------------------------------------------------------------------------------- reading
def _rules(ids: Optional[list[str]] = None) -> tuple[list[dict], bool]:
    """(the rules of everyone with a second rate (or of `ids`), whether truck_plant is there -- schema_v101.sql)."""
    params = {"order": "employee_id.asc", **({"employee_id": f"in.({','.join(ids)})"} if ids else {"rate2": "not.is.null"})}
    try:
        return supabase.select_all("employee_pay_rules", {"select": RULE_COLS + ",truck_plant", **params}), True
    except supabase.SupabaseError as exc:
        if not any(x in str(exc) for x in payroll.NO_COLUMN):
            raise
        return supabase.select_all("employee_pay_rules", {"select": RULE_COLS, **params}), False


def _spans() -> dict[str, dict]:
    return {e["id"]: e for e in supabase.select_all("employees", {"select": "id,status,start_date,end_date", "order": "id.asc"})}


def _day_rates() -> Optional[dict[str, list[dict]]]:
    """{employee id: his daily rates} (employee_rates), for the "390/344" by a second-rate name on the timetable's grid (owner, 29 Nov
    2026). Read beside the rules, so no extra wait; None when it cannot be read -- the grid then shows the second rate alone."""
    try:
        rows = supabase.select_all("employee_rates", {"select": "employee_id,daily_rate,effective_from", "order": "effective_from.desc,id.asc"})
    except Exception:                      # only a label: never the reason the truck days fail
        logger.exception("attendance: daily rates")
        return None
    out: dict[str, list[dict]] = {}
    for r in rows:
        out.setdefault(r["employee_id"], []).append(r)
    return out


def _drivers(rules: list[dict], month: str, today: date) -> dict[str, dict]:
    """{driver id: his own days of the month} for the drivers the second-rate people ride with, as the pay page works them out
    (payroll.route_calc, only while he is on a route)."""
    want = sorted({r["rides_with"] for r in rules if r.get("rides_with")})
    if not want:
        return {}
    start, end = period_bounds(month)
    upto = min(end, today - timedelta(days=1))
    ids = f"in.({','.join(want)})"
    emps, drules, rows = supabase.parallel(
        lambda: supabase.select_all("employees", {"select": "id,code,full_name,nickname,branch,position,status,start_date,end_date", "id": ids, "order": "id.asc"}),
        lambda: supabase.select_all("employee_pay_rules", {"select": "employee_id,pay_group,route_until", "employee_id": ids, "order": "employee_id.asc"}),
        lambda: supabase.select_all("route_driver_days", {"select": payroll.SELECTS["route_driver_days"], "employee_id": ids, "day": f"gte.{start}",
                                                          "and": f"(day.lte.{end})", "order": "day.asc,id.asc"}))
    by_rule = {r["employee_id"]: r for r in drules}
    out = {}
    for e in emps:
        rule = by_rule.get(e["id"]) or {}
        sd, ed = payroll._d(e.get("start_date")), (payroll._d(e.get("end_date")) if e.get("status") == "resigned" else None)
        first, last = max(start, sd) if sd else start, min(end, ed) if ed else end
        p = {**e, "first": first}
        if first > last or not payroll.on_route(p, rule):
            continue
        stop = min(x for x in (last, upto, payroll._d(rule.get("route_until"))) if x)
        mine = [r for r in rows if r["employee_id"] == e["id"]]
        out[e["id"]] = {**payroll.route_calc(mine, first, stop), "who": payroll.who(e), "early": stop < first}
    return out


def _mine(p: dict, rule: Optional[dict]) -> bool:
    """A person the truck days are shown for: a second rate, at the branch whose days come from this page (as the pay page)."""
    return bool(rule) and payroll._f(rule.get("rate2")) > 0 and p.get("branch") == payroll.ATT_BRANCH


def annotate(out: dict, today: date, can_decide: bool) -> dict:
    """The timetable's month (attendance.get_month) with p["truck"] on everyone with a second rate, the automatic เด็กรถ days not
    checked yet counted (totals.truck_open, shown among ค้างตัดสิน: only where this viewer can switch them) and whether he may. His เด็กรถ
    days lose the bulk "half a day" suggestion (a เด็กรถ day is a whole day at the second rate). A failure here never blanks the timetable:
    it is said instead. edge_starts (build_month's days around the period) is used here and not sent."""
    out["truck_can_decide"] = bool(can_decide)
    try:
        if not out.get("ready") or not out.get("people"):
            return out
        try:
            (rules, has_plant), emps, rates = supabase.parallel(_rules, _spans, _day_rates)
            by_id = {r["employee_id"]: (r if has_plant else box_only(r)) for r in rules}
            mine = [p for p in out["people"] if _mine(p, by_id.get(p["employee_id"]))]
            drivers = _drivers([by_id[p["employee_id"]] for p in mine], out["month"], today) if mine else {}
        except (supabase.SupabaseError, httpx.HTTPError):
            logger.exception("attendance: truck days")
            out["truck_error"] = "โหลดวันเด็กรถไม่สำเร็จ — ลองใหม่อีกครั้ง"
            return out
        closed = False                     # nothing is ever locked: ปิดงวด was dropped for the export button (owner, 29 Nov 2026)
        for p in mine:
            rule = by_id[p["employee_id"]]
            p["truck"] = block(p, rule, out["month"], drivers.get(rule.get("rides_with")), span_of(out["month"], emps.get(p["employee_id"])))
            day_rate = rate_on((rates or {}).get(p["employee_id"], []), attendance.month_range(out["month"])[1])
            if day_rate:
                p["rate1"] = payroll._f(day_rate["daily_rate"])        # his plant-day rate, beside rate2 on the grid ("390/344")
            held = held_dates(p["truck"])
            for d in p["days"]:
                if d.get("suggest") and d["date"] in held:
                    d["suggest"] = None
        answerable = bool(can_decide) and has_plant and not closed
        out["truck_ready"] = has_plant
        out["truck_closed"] = closed
        totals = out.setdefault("totals", {})
        totals.update(truck_open=sum(p["truck"]["open"] for p in mine) if answerable else 0, truck_people=len(mine))
        if "suggested" in totals:
            totals["suggested"] = sum(1 for p in out["people"] for d in p["days"] if d.get("suggest") and not d.get("review"))
        return out
    finally:
        for p in out.get("people") or []:
            p.pop("edge_starts", None)


def get_month(month: str, today: date, can_decide: bool) -> dict:
    """GET /api/attendance: the timetable with the truck days (annotate). The ใบลงเวลา laid on it by attendance.get_month are left as they
    are (annotate only takes suggestions away); who may confirm a slip's suggestion is the same owner (slip.can_decide)."""
    out = annotate(attendance.get_month(month), today, can_decide)
    if isinstance(out.get("slip"), dict):
        out["slip"]["can_decide"] = bool(can_decide)
    return out


def _person_month(eid: str, month: str) -> tuple[Optional[dict], Optional[dict]]:
    """(one person's attendance month, read for him alone -- the same build_month as the timetable --, his employee row)."""
    start, end = attendance.month_range(month)
    window = {"and": f"(punched_at.gte.{start - timedelta(days=attendance.USUAL_DAYS)}T00:00:00,punched_at.lt.{end + timedelta(days=3)}T00:00:00)"}
    cols = attendance._EMP_COLS + ",start_date,end_date" + (",shift_start,shift_end" if attendance.has_v27() else "")
    from app import line_shift
    rows, reviews, emps, line = supabase.parallel(
        lambda: supabase.select_all("attendance_punches", {"select": "employee_id,punched_at", "employee_id": f"eq.{eid}", **window, "order": "punched_at.asc"}),
        lambda: supabase.select_all("attendance_reviews", {"select": "*", "employee_id": f"eq.{eid}", "work_date": f"gte.{start}", "and": f"(work_date.lte.{end})",
                                                           "order": "work_date.asc"}),
        lambda: supabase.select("employees", {"select": cols, "id": f"eq.{eid}", "limit": "1"}),
        lambda: line_shift.load(start, end))                 # read around his LINE sessions, exactly as the timetable does
    if not emps:
        return None, None
    stamps = [datetime.fromisoformat(str(r["punched_at"])[:19]) for r in rows]
    got = attendance.build_month(month, {eid: emps[0]}, {eid: stamps}, reviews, {k: v for k, v in line.items() if k == eid})["people"]
    return (got[0] if got else None), emps[0]


def _uuid(employee_id: Any) -> str:
    try:
        return str(uuid.UUID(str(employee_id)))
    except (ValueError, TypeError):
        raise TruckError("รหัสพนักงานไม่ถูกต้อง")


def person_block(employee_id: str, month: str, today: date) -> dict:
    """GET /api/attendance/truck/<employee id>?month=: one person's truck block as it is now -- the timetable asks for it after a flag of
    his is decided (his เด็กรถ / plant split follows the decision), instead of reading the whole month again. {employee_id, truck | None, suggest}."""
    eid = _uuid(employee_id)
    try:
        month = payroll.parse_month(month)
    except payroll.PayrollError:
        raise TruckError("งวดไม่ถูกต้อง")
    rules, has_plant = _rules([eid])
    rule = rules[0] if rules else None
    person, emp = _person_month(eid, month)
    if not person or not _mine(person, rule):
        return {"employee_id": eid, "truck": None}
    rule = rule if has_plant else box_only(rule)
    driver = _drivers([rule], month, today).get(rule.get("rides_with")) if rule.get("rides_with") else None
    t = block(person, rule, month, driver, span_of(month, emp))
    return {"employee_id": eid, "truck": t, "suggest": suggestions(person, t)}


# --------------------------------------------------------------------------------------------- the owner's switch
class TruckError(payroll.PayrollError):
    """Refused, with a message shown as it is (400)."""


class TruckConflict(payroll.PayrollConflict):
    """The rule kept changing while the switch was written (409)."""


def clean(data: Any) -> dict:
    """{month, date, truck: true|false} (the switch on / off; ถูกแล้ว is truck true on an automatic day) or {month, confirm: true} (every
    automatic day of his still รอตรวจ is right). Pure."""
    if not isinstance(data, dict):
        raise TruckError("ไม่มีอะไรให้บันทึก")
    try:
        month = payroll.parse_month(data.get("month"))
    except payroll.PayrollError:
        raise TruckError("งวดไม่ถูกต้อง")
    if data.get("confirm") is True:
        return {"month": month, "confirm": True}
    if not isinstance(data.get("truck"), bool):
        raise TruckError("เลือก เปิด / ปิด เด็กรถ")
    day = payroll._d(data.get("date"))
    start, end = period_bounds(month)
    if not day or not start <= day <= end or len(str(data.get("date"))) != 10:
        raise TruckError(f"วันที่ต้องอยู่ในงวด {payroll.dmy(start)} - {payroll.dmy(end)}")
    return {"month": month, "date": day.isoformat(), "truck": data["truck"]}


def apply(rule: dict, values: dict, detected) -> dict:
    """The new {truck_days, truck_plant} of a rule after one switch (pure); detected = the dates the scans show as rides this month.
      on       into yes, out of no;
      off      out of yes, into no only if detected (a day only switched on by hand goes back to nothing stored);
      confirm  the automatic days still รอตรวจ into yes.
    Outside the pay page's box, truck_days[month] is dropped once yes is empty; in the box it stays (possibly []: the whole list).
    truck_plant[month] is always written (schema_v101.sql's fill looks for rows never written)."""
    month = values["month"]
    det = set(detected)
    td = dict(rule["truck_days"]) if isinstance(rule.get("truck_days"), dict) else {}
    tp = dict(rule["truck_plant"]) if isinstance(rule.get("truck_plant"), dict) else {}
    yes, no, box = marks(rule, month)
    mark = plant_of(rule, month)[1]                           # the box's own mark, kept as it is
    if values.get("confirm"):
        yes |= set(effective(det, rule, month)["unchecked"])
    elif values["truck"]:
        yes.add(values["date"])
        no.discard(values["date"])
    else:
        yes.discard(values["date"])
        if values["date"] in det:
            no.add(values["date"])
    if yes or box:
        td[month] = sorted(yes)
    else:
        td.pop(month, None)
    tp[month] = plant_value(no, mark)
    return {**rule, "truck_days": td or None, "truck_plant": tp}


def answer(employee_id: str, data: Any, today: date) -> dict:
    """PUT /api/payroll/truck-day/<employee id>: the owner's switch on one day (on / off / ถูกแล้ว), or "confirm": all his automatic days
    are right -> {employee_id, truck: the person's block as it is now, suggest: his days' "half a day" suggestions now (suggestions)}.
    The attendance flag of the day is never decided here."""
    eid = _uuid(employee_id)
    values = clean(data)
    month = values["month"]
    person, emp, detected = None, None, set()
    for _try in range(TRIES):
        rules, has_plant = _rules([eid])
        if not has_plant:
            raise TruckError(NEED_V101)
        rule = rules[0] if rules else None
        if not rule or payroll._f(rule.get("rate2")) <= 0:
            raise TruckError("คนนี้ไม่มีอัตราที่สอง (วันออกรถ) — ตั้งได้ที่ แก้กติกาคิดเงินของคนนี้ ในหน้าคำนวณเงินเดือน")
        if person is None:
            person, emp = _person_month(eid, month)
            if not person:
                raise TruckError("คนนี้ไม่มีเวลาทำงานในงวดนี้")
            if person.get("branch") != payroll.ATT_BRANCH:
                raise TruckError(f"วันทำงานของคนนี้ไม่ได้มาจากหน้าเวลาทำงาน (เฉพาะ{payroll.ATT_BRANCH}) — ใส่วันออกรถได้ที่ {payroll.RULE_FORM}")
            driver = _drivers([rule], month, today).get(rule.get("rides_with")) if rule.get("rides_with") else None
            if driver and not driver.get("early"):
                raise TruckError(f"วันเด็กรถของคนนี้คิดตามวันที่คนขับออกรถ ({driver['who']}) — แก้ที่นี่ไม่ได้")
            detected = {c["date"] for c in candidates(person, span_of(month, emp))}
        new = apply(rule, values, detected)
        change = {k: new.get(k) for k in ("truck_days", "truck_plant") if new.get(k) != rule.get(k)}
        if not change:
            break
        change["updated_at"] = datetime.now(timezone.utc).isoformat()
        match = {"employee_id": f"eq.{eid}", "updated_at": f"eq.{rule['updated_at']}" if rule.get("updated_at") else "is.null"}
        if supabase.update("employee_pay_rules", match, change):  # nothing back = changed since it was read: read it again
            payroll.forget()                                 # the pay page reads the change at once
            break
    else:
        raise TruckConflict("วันเด็กรถของคนนี้ถูกแก้พร้อมกันจากที่อื่น — โหลดหน้าใหม่แล้วลองอีกครั้ง")
    t = block(person, new, month, None, span_of(month, emp))
    return {"employee_id": eid, "truck": t, "suggest": suggestions(person, t)}
