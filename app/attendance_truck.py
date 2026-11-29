"""
วันเด็กรถ on the timetable (เวลาทำงาน, #attendance) -- owner, 29 Nov 2026: "when i confirm timetable I should be able to see which days they
work as เด็กรถ too, if it isnt a full day you should suggest possible เด็กรถ days too so i can decide straight away".

A production worker with a second daily rate (employee_pay_rules.rate2, 390 / 344) is paid the second rate for a day he only rode a
route truck out and back. The pay page (app/payroll.py) splits his days two ways, and this page shows the very same split:
  driver  he rides with one route driver (rides_with): his truck-only days are worked out from the driver's own days (payroll.truck_dates),
          read-only here ("ตามวันที่คนขับออกรถ").
  owner   anyone else: the owner names the dates -- employee_pay_rules.truck_days {"YYYY-MM": ["YYYY-MM-DD", ...]}, the field the pay page's
          rule box "วันออกรถ (344) งวดนี้" writes. A month written there is settled (an empty list = settled with none).

For the owner kind this page suggests the days that look like a ride (candidates, pure): a counted day whose first scan is EARLY_MINUTES
or more before his usual start (the trucks leave at 04:00 - 06:00; 2 - 4/11/2026 ลามิน 05:36 against about 07:51 = 2:15, 25/11/2026 แทะมิน 04:29
against 07:50), or a complete day at least SHORT_MINUTES short of his shift (out and back is 8 - 9 hours of a 12-hour shift). His usual
start is the middle start of his own complete days in the WINDOW_DAYS before the day, and again in those after it: an early start must be
early against both (one side alone at the month's ends) -- not against the whole month: เชน (SB-FR080) moved to a 04:30 - 06:00 start
from 13/11/2026, so the days after the change are not early against the days that follow them, and the second half is not suggested.

The owner answers each suggestion: ใช่ adds the date to truck_days[month]; ไม่ใช่ records a plant day in employee_pay_rules.truck_plant
{"YYYY-MM": [dates] | "all"} (schema_v101.sql) so it is not asked again; "all" = he settled the month in the pay page's box, where
what he typed is the whole list. When no suggestion is left open the month is written as settled (truck_days[month], possibly []).
The pay page keeps the cell amber while a suggestion is open (payroll.truck_pending). Saving: the owner only, like the pay rule
(PUT /api/payroll/truck-day/<employee id>, app/main.py); a closed pay month is not changed.
"""
from __future__ import annotations

import logging
import uuid
from datetime import date, datetime, timedelta, timezone
from typing import Any, Optional

from app import attendance, payroll, supabase
from app.accounting import period_bounds

logger = logging.getLogger("attendance_truck")

EARLY_MINUTES = 120          # a first scan this much before his usual start is an early start (a truck leaving) ...
EARLY_LIMIT = 6 * 60         # ... but not more than this: a start half a day off is a night shift, not a ride
SHORT_MINUTES = 120          # a complete day at least this much short of his shift (12 h - 2 h = under 10 h)
WINDOW_DAYS = 10             # his usual start: the middle start of his complete days this many days before the day, and after it ...
MIN_SIDE = 3                 # ... a side with at least this many of them counts; with neither, the whole month's
NEED_V101 = "ฐานข้อมูลยังไม่มีช่องเก็บคำตอบ “ไม่ใช่วันเด็กรถ” — ต้องรัน schema_v101.sql ก่อน"
RULE_COLS = "employee_id,pay_group,rate2,rides_with,route_until,truck_days"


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


def candidates(person: dict) -> list[dict]:
    """The days of one attendance person (app/attendance.py build_month) that look like a truck-only day. Pure.
    [{date, in, out, minutes, usual, early, short, single}] -- early / short in minutes (0 = not), usual = his usual start then."""
    days = person.get("days") or []
    base = [(date.fromisoformat(d["date"]), _tod(d["shifts"][0]["in"])) for d in days if _complete(d)]
    month_usual = _median([t for _d, t in base])
    expected = int(person.get("expected") or attendance.DEFAULT_SHIFT)
    out = []
    for d in days:
        if not _counted(d):
            continue
        day, first = date.fromisoformat(d["date"]), d["shifts"][0]
        before = [t for x, t in base if 0 < (day - x).days <= WINDOW_DAYS]
        after = [t for x, t in base if 0 < (x - day).days <= WINDOW_DAYS]
        sides = [_median(v) for v in (before, after) if len(v) >= MIN_SIDE] or ([month_usual] if month_usual is not None else [])
        gaps = [_early_by(_tod(first["in"]), u) for u in sides]
        usual = sides[gaps.index(min(gaps))] if gaps else None            # said against the nearer of the two
        early = min(gaps) if gaps and all(EARLY_MINUTES <= g <= EARLY_LIMIT for g in gaps) else 0
        minutes = int(d.get("minutes") or 0)
        short = expected - minutes if person.get("fixed") and _complete(d) and 0 < minutes and expected - minutes >= SHORT_MINUTES else 0
        if not (early or short):
            continue
        last = d["shifts"][-1]
        out.append({"date": d["date"], "in": first["in"], "out": last.get("out"), "minutes": minutes if _complete(d) else None,
                    "usual": attendance.clock_text(usual), "early": early, "short": short, "single": not _complete(d)})
    return out


def _plant_value(rule: Optional[dict], month: str) -> Any:
    raw = (rule or {}).get("truck_plant")
    v = raw.get(month) if isinstance(raw, dict) else None
    return "all" if v == "all" else sorted({str(x)[:10] for x in v}) if isinstance(v, list) else []


def answers(rule: Optional[dict], month: str, dates: list[str]) -> dict[str, Optional[str]]:
    """{date: "truck" | "plant" | None} for the suggested dates: the owner's dates in truck_days, his ไม่ใช่ in truck_plant; "all" (the
    pay page's box) makes every date he did not type a plant day. Pure."""
    marks = payroll.truck_marks(rule, month)
    yes = {d.isoformat() for d in marks or []}
    plant = _plant_value(rule, month)
    return {x: "truck" if x in yes else "plant" if (plant == "all" and marks is not None) or (plant != "all" and x in plant) else None for x in dates}


def open_dates(person: Optional[dict], rule: Optional[dict], month: str) -> list[date]:
    """The suggested days not answered yet (the pay page keeps the cell amber while there are any). Pure."""
    if not person:
        return []
    got = answers(rule, month, [c["date"] for c in candidates(person)])
    return sorted(date.fromisoformat(x) for x, a in got.items() if a is None)


def block(person: dict, rule: dict, month: str, driver: Optional[dict] = None) -> dict:
    """What the timetable shows of one second-rate person for the month (pure): {rate2, source driver|owner, driver, days [truck dates],
    not_counted [owner's dates that are no counted day], truck, plant, settled, whole, candidates [+ answer], open}."""
    start, end = attendance.month_range(month)
    att = payroll.count_attendance(person, start, end) or {"total": 0.0, "days": [], "open": []}
    rate2 = payroll._f(rule.get("rate2"))
    if driver and not driver.get("early"):
        dated = payroll.truck_dates(att, driver, start, end)
        truck = round(sum(w for _d, w in dated), 2)
        return {"rate2": rate2, "source": "driver", "driver": driver.get("who") or "", "days": [d.isoformat() for d, _w in dated], "not_counted": [],
                "truck": truck, "plant": round(att["total"] - truck, 2), "settled": True, "whole": False, "candidates": [], "open": 0,
                "waiting": len(att["open"])}
    marks = payroll.truck_marks(rule, month)
    good, bad, by_day = payroll.owner_truck_map(att, marks or [], start, end)
    truck = round(sum(by_day.values()), 2)
    cands = candidates(person)
    got = answers(rule, month, [c["date"] for c in cands])
    cands = [{**c, "answer": got[c["date"]]} for c in cands]
    left = sum(1 for c in cands if c["answer"] is None)
    return {"rate2": rate2, "source": "owner", "driver": "", "days": [d.isoformat() for d in marks or []], "not_counted": [d.isoformat() for d in bad],
            "truck": truck, "plant": round(att["total"] - truck, 2), "settled": marks is not None and not left, "whole": _plant_value(rule, month) == "all",
            "candidates": cands, "open": left, "waiting": len(att["open"])}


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


def annotate(out: dict, today: date, can_decide: bool) -> dict:
    """The timetable's month (attendance.get_month) with p["truck"] on everyone with a second rate, the open suggestions counted
    (totals.truck_open) and whether this viewer may answer them. A failure here never blanks the timetable: it is said instead."""
    out["truck_can_decide"] = bool(can_decide)
    if not out.get("ready") or not out.get("people"):
        return out
    try:
        rules, has_plant = _rules()
        by_id = {r["employee_id"]: r for r in rules if payroll._f(r.get("rate2")) > 0}
        mine = [p for p in out["people"] if p["employee_id"] in by_id]
        drivers = _drivers([by_id[p["employee_id"]] for p in mine], out["month"], today) if mine else {}
    except supabase.SupabaseError:
        logger.exception("attendance: truck days")
        out["truck_error"] = "โหลดวันเด็กรถไม่สำเร็จ — ลองใหม่อีกครั้ง"
        return out
    closed = False
    if mine and can_decide:
        from app import payroll_close
        try:
            closed = payroll_close.is_closed(out["month"])
        except supabase.SupabaseError:                       # the answer refuses a closed month anyway (answer)
            logger.exception("attendance: is the pay month closed")
    for p in mine:
        rule = by_id[p["employee_id"]]
        p["truck"] = block(p, rule, out["month"], drivers.get(rule.get("rides_with")))
    out["truck_ready"] = has_plant
    out["truck_closed"] = closed
    out.setdefault("totals", {}).update(truck_open=sum(p["truck"]["open"] for p in mine), truck_people=len(mine))
    return out


def get_month(month: str, today: date, can_decide: bool) -> dict:
    """GET /api/attendance: the timetable with the truck days (annotate)."""
    return annotate(attendance.get_month(month), today, can_decide)


def _person_month(eid: str, month: str) -> Optional[dict]:
    """One person's attendance month, read for him alone (the same build_month as the timetable)."""
    start, end = attendance.month_range(month)
    window = {"and": f"(punched_at.gte.{start - timedelta(days=attendance.USUAL_DAYS)}T00:00:00,punched_at.lt.{end + timedelta(days=3)}T00:00:00)"}
    cols = attendance._EMP_COLS + (",shift_start,shift_end" if attendance.has_v27() else "")
    rows, reviews, emps = supabase.parallel(
        lambda: supabase.select_all("attendance_punches", {"select": "employee_id,punched_at", "employee_id": f"eq.{eid}", **window, "order": "punched_at.asc"}),
        lambda: supabase.select_all("attendance_reviews", {"select": "*", "employee_id": f"eq.{eid}", "work_date": f"gte.{start}", "and": f"(work_date.lte.{end})",
                                                           "order": "work_date.asc"}),
        lambda: supabase.select("employees", {"select": cols, "id": f"eq.{eid}", "limit": "1"}))
    if not emps:
        return None
    stamps = [datetime.fromisoformat(str(r["punched_at"])[:19]) for r in rows]
    got = attendance.build_month(month, {eid: emps[0]}, {eid: stamps}, reviews)["people"]
    return got[0] if got else None


# --------------------------------------------------------------------------------------------- the owner's answer
class TruckError(payroll.PayrollError):
    """Refused, with a message shown as it is (400)."""


def clean(data: Any) -> dict:
    """{month, date, truck: true|false} or {month, settle: true}. Pure."""
    if not isinstance(data, dict):
        raise TruckError("ไม่มีอะไรให้บันทึก")
    try:
        month = payroll.parse_month(data.get("month"))
    except payroll.PayrollError:
        raise TruckError("งวดไม่ถูกต้อง")
    if data.get("settle") is True:
        return {"month": month, "settle": True}
    if not isinstance(data.get("truck"), bool):
        raise TruckError("เลือก ใช่ เด็กรถ / ไม่ใช่")
    day = payroll._d(data.get("date"))
    start, end = period_bounds(month)
    if not day or not start <= day <= end or len(str(data.get("date"))) != 10:
        raise TruckError(f"วันที่ต้องอยู่ในงวด {payroll.dmy(start)} - {payroll.dmy(end)}")
    return {"month": month, "date": day.isoformat(), "truck": data["truck"]}


def apply(rule: dict, values: dict, open_after) -> dict:
    """The new {truck_days, truck_plant} of a rule after one answer (pure). open_after(rule) -> the suggestions still open with the new
    answers: none left = the month is settled (truck_days[month] written, possibly [])."""
    month = values["month"]
    td = dict(rule["truck_days"]) if isinstance(rule.get("truck_days"), dict) else {}
    tp = dict(rule["truck_plant"]) if isinstance(rule.get("truck_plant"), dict) else {}
    yes = set(td.get(month) or []) if isinstance(td.get(month), list) else set()
    plant = tp.get(month)
    plant = "all" if plant == "all" else set(plant) if isinstance(plant, list) else set()
    if values.get("settle"):
        new = {**rule, "truck_days": {**td, month: sorted(yes)}}
        for x in open_after(new):                            # what is still open is a plant day
            if plant != "all":
                plant.add(x.isoformat())
    else:
        day = values["date"]
        if values["truck"]:
            yes.add(day)
            if plant != "all":
                plant.discard(day)
        else:
            yes.discard(day)
            if plant != "all":
                plant.add(day)
        if values["truck"] or month in td:
            td[month] = sorted(yes)
    if values.get("settle"):
        td[month] = sorted(yes)
    if plant == "all":
        tp[month] = "all"
    elif plant:
        tp[month] = sorted(plant)
    else:
        tp.pop(month, None)
    new = {**rule, "truck_days": td or None, "truck_plant": tp or None}
    if month not in td and not open_after(new):              # every suggestion answered: settled
        td[month] = sorted(yes)
        new["truck_days"] = td
    return new


def answer(employee_id: str, data: Any, today: date) -> dict:
    """PUT /api/payroll/truck-day/<employee id>: the owner's ใช่ / ไม่ใช่ on one day (or "settle": the rest are plant days) -> the
    person's truck block as it is now."""
    try:
        eid = str(uuid.UUID(str(employee_id)))
    except (ValueError, TypeError):
        raise TruckError("รหัสพนักงานไม่ถูกต้อง")
    values = clean(data)
    month = values["month"]
    from app import payroll_close
    if payroll_close.is_closed(month):
        raise TruckError(f"งวด {payroll.my(month)} ปิดแล้ว — เปิดงวดใหม่ก่อน")
    rules, has_plant = _rules([eid])
    if not has_plant:
        raise TruckError(NEED_V101)
    rule = rules[0] if rules else None
    if not rule or payroll._f(rule.get("rate2")) <= 0:
        raise TruckError("คนนี้ไม่มีอัตราที่สอง (วันออกรถ) — ตั้งได้ที่ แก้กติกาคิดเงินของคนนี้ ในหน้าคำนวณเงินเดือน")
    person = _person_month(eid, month)
    if not person:
        raise TruckError("คนนี้ไม่มีเวลาทำงานในงวดนี้")
    driver = _drivers([rule], month, today).get(rule.get("rides_with"))
    if driver and not driver.get("early"):
        raise TruckError(f"วันเด็กรถของคนนี้คิดตามวันที่คนขับออกรถ ({driver['who']}) — แก้ที่นี่ไม่ได้")
    new = apply(rule, values, lambda r: open_dates(person, r, month))
    change = {k: new.get(k) for k in ("truck_days", "truck_plant") if new.get(k) != rule.get(k)}
    if change:
        change["updated_at"] = datetime.now(timezone.utc).isoformat()
        supabase.update("employee_pay_rules", {"employee_id": f"eq.{eid}"}, change)
        payroll.forget()                                     # the pay page reads the change at once
    return {"employee_id": eid, "truck": block(person, new, month)}
