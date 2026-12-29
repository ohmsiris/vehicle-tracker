"""คำนวณเงินเดือน: the owner fixes one person's pay rule from the pay page (owner, 29 Nov 2026: "right now when I want to edit ... I have
to find the page, find the person, find the field"). employee_pay_rules (schema_v93 / v94) had no page that edits it -- it was filled
from the workbook by scripts/seed_pay_rules.py -- so its fields that the owner decides person by person are edited here, on the pay
page's unfolded person: the pay group, commission %, baht per ซอง, เบี้ยขยัน, the second daily rate (a truck-only day), the route driver a
เด็กรถ rides with, and the ปกส. deducted each month. PATCH /api/payroll/rules/<employee id>, the owner only (app/main.py).

Owner, 29 Nov 2026 (schema_v98.sql): หักสะสม per person (savings_amount baht a pay month until the savings reach savings_cap), his tick
on a leaver's savings (savings_refund pay = paid back in the payroll of savings_refund_month, paid = paid back outside payroll; the day
he ticked it is savings_refund_on), and the truck-only dates of someone with a second rate who rides with no one driver (truck_days
{"YYYY-MM": ["YYYY-MM-DD", ...]}: he types day numbers of the pay period, "2, 3, 4" or "2-4"; the month written = settled, even empty).
Owner, 29 Nov 2026 (schema_v102.sql): a third answer on a leaver's savings, savings_refund withheld = ไม่คืน (SB-FR081: "ไม่คืน
โกงน้ำแข็งบริษัท"), with its reason required (savings_refund_note); pay / paid / emptied clear the reason.

app/payroll.py only reads; this module is the one place that writes the table. Nothing else of the person is touched: the daily rate
stays in employee_rates (the employee page), who pays (company / HQ) on the employee's own form, and no private column is ever read.
"""
from __future__ import annotations

import math
import re
import uuid
from datetime import date, datetime, timedelta, timezone
from typing import Any, Optional

from app import payroll
from app.accounting import period_bounds

# what the pay page may change, and nothing else
EDITABLE = ("pay_group", "commission_pct", "bag_rate", "bonus", "rate2", "rides_with", "sso",
            "savings_amount", "savings_cap", "savings_refund", "savings_refund_month", "savings_refund_note", "truck_days", "bonus_off",
            "no_work", "pay_hold")
# (lowest, highest) a number may be; None = the field may be emptied
LIMITS = {"commission_pct": (0, 100), "bag_rate": (0, 100), "rate2": (1, 2000), "sso": (0, 1000), "savings_amount": (0, 50000), "savings_cap": (0, 10000000)}
SAY = {"pay_group": "กลุ่มคิดเงิน", "commission_pct": "ค่าคอม %", "bag_rate": "บาทต่อซอง", "bonus": "เบี้ยขยัน", "rate2": "อัตราที่สอง",
       "rides_with": "ตามคนขับ", "sso": "ปกส.", "savings_amount": "หักสะสม", "savings_cap": "หักสะสมจนครบ"}
SELECT = "employee_id," + ",".join(payroll.RULE_FIELDS)
OLD_FIELDS = payroll.RULE_FIELDS[:payroll.RULE_FIELDS.index("savings_amount")]          # the columns before schema_v98.sql
V98_FIELDS = payroll.RULE_FIELDS[:payroll.RULE_FIELDS.index("bonus_off")]               # ... and before schema_v99.sql (งดเบี้ยขยัน)
V99_FIELDS = payroll.RULE_FIELDS[:payroll.RULE_FIELDS.index("savings_refund_note")]     # ... and before schema_v102.sql (ไม่คืน)
V102_FIELDS = payroll.RULE_FIELDS[:payroll.RULE_FIELDS.index("no_work")]                # ... and before schema_v147.sql (ไม่ได้ทำงานเลยงวดนี้)
V147_FIELDS = payroll.RULE_FIELDS[:payroll.RULE_FIELDS.index("pay_hold")]               # ... and before schema_v150.sql (ระงับการจ่าย)
NEED_V150 = "ฐานข้อมูลยังไม่มีช่อง ระงับการจ่าย — ต้องรัน schema_v150.sql ก่อน"
NEED_V147 = "ฐานข้อมูลยังไม่มีช่อง ไม่ได้ทำงานเลยงวดนี้ — ต้องรัน schema_v147.sql ก่อน"
NEED_V99 = "ฐานข้อมูลยังไม่มีช่องงดเบี้ยขยัน — ต้องรัน schema_v99.sql ก่อน"
NEED_V102 = "ฐานข้อมูลยังไม่มีช่อง ไม่คืนสะสม — ต้องรัน schema_v102.sql ก่อน"
WHY_MAX = 200
REFUND = ("savings_refund", "savings_refund_month", "savings_refund_note")
REFUNDS = payroll.REFUND_KINDS                   # คืนในงวดนี้ / คืนแล้ว / ไม่คืน
WITHHELD = "withheld"
NO_CHECK = ("23514",)                            # a CHECK constraint refused the value (savings_refund 'withheld' before schema_v102.sql)
NEED_V98 = "ฐานข้อมูลยังไม่มีช่องนี้ — ต้องรัน schema_v98.sql ก่อน"
DAY_RE = re.compile(r"(\d{1,2})(?:-(\d{1,2}))?")


class RuleError(payroll.PayrollError):
    """Refused, with a message shown as it is (400)."""


def _uuid(value: Any, what: str) -> str:
    try:
        return str(uuid.UUID(str(value)))
    except (ValueError, TypeError, AttributeError):
        raise RuleError(f"{what}ไม่ถูกต้อง")


def _number(key: str, value: Any) -> Optional[float]:
    """A number of the field, or None for an empty box. Never a bool, NaN or infinity; inside the field's limits."""
    if value is None or (isinstance(value, str) and not value.strip()):
        return None
    if isinstance(value, bool):
        raise RuleError(f"{SAY[key]}: ต้องเป็นตัวเลข")
    try:
        n = float(str(value).replace(",", "").strip()) if isinstance(value, str) else float(value)
    except (TypeError, ValueError):
        raise RuleError(f"{SAY[key]}: ต้องเป็นตัวเลข")
    lo, hi = LIMITS[key]
    if not math.isfinite(n) or n < lo or n > hi:
        raise RuleError(f"{SAY[key]}: ต้องอยู่ระหว่าง {lo:g} ถึง {hi:g}")
    return round(n, 2)


def _day_in(n: int, start: date, end: date) -> date:
    """A day number of the pay period (26th of the month before - 25th): 26-31 are of the first month, 1-25 of the second."""
    if not 1 <= n <= 31:
        raise RuleError(f"วันออกรถ: ไม่มีวันที่ {n}")
    try:
        return date(start.year, start.month, n) if n >= start.day else date(end.year, end.month, n)
    except ValueError:
        raise RuleError(f"วันออกรถ: งวดนี้ไม่มีวันที่ {n}")


def truck_dates(value: Any, month: str) -> list[str]:
    """The owner's truck-only days, typed as day numbers of the pay period ("2, 3, 4", "2-4", "25" or a list of numbers) -> the full
    dates, sorted (ISO). Empty = none. Pure."""
    start, end = period_bounds(month)
    if isinstance(value, list) and all(isinstance(x, (int, str)) and not isinstance(x, bool) for x in value):
        tokens = [str(x).strip() for x in value]
    elif value is None or isinstance(value, str):
        tokens = re.split(r"[,\s]+", re.sub(r"\s*-\s*", "-", value or "").strip())
    else:
        raise RuleError("วันออกรถ: ใส่เป็นวันที่ เช่น 2, 3, 4")
    out: set = set()
    for t in tokens:
        if not t:
            continue
        m = DAY_RE.fullmatch(t)
        if not m:
            raise RuleError(f"วันออกรถ: อ่าน “{t[:12]}” ไม่ได้ — ใส่เป็นวันที่ เช่น 2, 3, 4 หรือ 2-4")
        a = _day_in(int(m[1]), start, end)
        b = _day_in(int(m[2]), start, end) if m[2] else a
        if b < a:
            raise RuleError(f"วันออกรถ: {t} ย้อนกลับ — ใส่วันแรกก่อน")
        while a <= b:
            out.add(a)
            a += timedelta(days=1)
    return [d.isoformat() for d in sorted(out)]


def _refund(data: dict, value: Any) -> dict:
    """คืนในงวดนี้ / คืนแล้ว / ไม่คืน for the pay month the page shows, or emptied (every column). ไม่คืน needs its reason
    (savings_refund_note, at most WHY_MAX letters); the other answers clear it."""
    if value is None or (isinstance(value, str) and not value.strip()):
        return {"savings_refund": None, "savings_refund_month": None, "savings_refund_note": None}
    if value not in REFUNDS:
        raise RuleError("คืนสะสม: ต้องเลือก คืนในงวดนี้ / คืนแล้ว / ไม่คืน")
    try:
        month = payroll.parse_month(data.get("savings_refund_month"))
    except payroll.PayrollError:
        raise RuleError("คืนสะสม: งวดไม่ถูกต้อง")
    note = None
    if value == WITHHELD:
        raw = data.get("savings_refund_note")
        if raw is not None and not isinstance(raw, str):
            raise RuleError("ไม่คืนสะสม: เหตุผลต้องเป็นข้อความ")
        note = payroll._norm(raw)[:WHY_MAX]
        if not note:
            raise RuleError("ไม่คืนสะสม: ต้องใส่เหตุผล")
    return {"savings_refund": value, "savings_refund_month": month, "savings_refund_note": note}


def _trucks(value: Any) -> dict:
    """{"month": "YYYY-MM", "days": "2, 3, 4"} sets the month (days "" = no truck day, settled); {"month", "clear": true} forgets it."""
    if not isinstance(value, dict):
        raise RuleError("วันออกรถ: ไม่ถูกต้อง")
    try:
        month = payroll.parse_month(value.get("month"))
    except payroll.PayrollError:
        raise RuleError("วันออกรถ: งวดไม่ถูกต้อง")
    if value.get("clear") is True:
        return {"month": month, "days": None}
    if "days" not in value:                           # settled with none is days "", said; a month alone settles nothing (review, 29 Nov 2026)
        raise RuleError("วันออกรถ: ไม่ถูกต้อง")
    return {"month": month, "days": truck_dates(value.get("days"), month)}


def _bonus_off(value: Any) -> dict:
    """งดเบี้ยขยัน for one pay month (schema_v99, owner 29 Nov 2026: HQ withheld SB-PD028 and SB-PD049 in 10/2026): {"month": "YYYY-MM",
    "off": true, "why": "..."} withholds it, {"month", "off": false} gives it back."""
    if not isinstance(value, dict) or not isinstance(value.get("off"), bool):
        raise RuleError("งดเบี้ยขยัน: ไม่ถูกต้อง")
    try:
        month = payroll.parse_month(value.get("month"))
    except payroll.PayrollError:
        raise RuleError("งดเบี้ยขยัน: งวดไม่ถูกต้อง")
    why = value.get("why")
    if why is not None and not isinstance(why, str):
        raise RuleError("งดเบี้ยขยัน: เหตุผลต้องเป็นข้อความ")
    return {"month": month, "why": payroll._norm(why)[:WHY_MAX] if value["off"] else None}


def _no_work(value: Any) -> dict:
    """ไม่ได้ทำงานเลยงวดนี้ for one pay month (schema_v147, owner 29 Dec 2026): {"month": "YYYY-MM", "on": true} says it, false takes it back."""
    if not isinstance(value, dict) or not isinstance(value.get("on"), bool):
        raise RuleError(f"{payroll.NO_WORK}: ไม่ถูกต้อง")
    try:
        return {"month": payroll.parse_month(value.get("month")), "on": value["on"]}
    except payroll.PayrollError:
        raise RuleError(f"{payroll.NO_WORK}: งวดไม่ถูกต้อง")


def _pay_hold(value: Any) -> dict:
    """ระงับการจ่าย for one pay month (schema_v150, owner 29 Dec 2026): {"month": "YYYY-MM", "on": true, "why": "..."} holds his pay, the
    reason required; {"month", "on": false} gives it back."""
    say = payroll.HOLD_PAY
    if not isinstance(value, dict) or not isinstance(value.get("on"), bool):
        raise RuleError(f"{say}: ไม่ถูกต้อง")
    try:
        month = payroll.parse_month(value.get("month"))
    except payroll.PayrollError:
        raise RuleError(f"{say}: งวดไม่ถูกต้อง")
    why = payroll._norm(value.get("why")) if isinstance(value.get("why"), str) else ""
    if value["on"] and not why:
        raise RuleError(f"{say}: ต้องใส่เหตุผล")
    return {"month": month, "why": why[:WHY_MAX] if value["on"] else None}


def clean(data: Any, employee_id: str) -> dict:
    """The fields to write, checked. Pure. Raises RuleError for an unknown field, a wrong value, or nothing to change."""
    if not isinstance(data, dict) or not data:
        raise RuleError("ไม่มีอะไรให้บันทึก")
    unknown = [k for k in data if k not in EDITABLE]
    if unknown:
        raise RuleError("แก้ช่องนี้ในหน้านี้ไม่ได้: " + ", ".join(str(k)[:40] for k in unknown))
    out: dict = {}
    for key, value in data.items():
        if key == "pay_group":
            if value not in payroll.GROUP_ORDER:
                raise RuleError("กลุ่มคิดเงินไม่ถูกต้อง")
            out[key] = value
        elif key == "bonus":
            if not isinstance(value, bool):
                raise RuleError("เบี้ยขยัน: ต้องเลือกได้ / ไม่ได้")
            out[key] = value
        elif key == "savings_refund":
            out.update(_refund(data, value))
        elif key in ("savings_refund_month", "savings_refund_note"):
            if "savings_refund" not in data:
                raise RuleError("คืนสะสม: ต้องเลือก คืนในงวดนี้ / คืนแล้ว / ไม่คืน")
        elif key == "truck_days":
            out[key] = _trucks(value)
        elif key == "bonus_off":
            out[key] = _bonus_off(value)
        elif key == "no_work":
            out[key] = _no_work(value)
        elif key == "pay_hold":
            out[key] = _pay_hold(value)
        elif key == "rides_with":
            if value is None or (isinstance(value, str) and not value.strip()):
                out[key] = None
            else:
                rid = _uuid(value, "คนขับที่ตาม ")
                if rid == employee_id:
                    raise RuleError("ตามคนขับ: เลือกตัวเองไม่ได้")
                out[key] = rid
        else:
            out[key] = _number(key, value)
    return out


def _same(a: Any, b: Any) -> bool:
    if a is None or b is None:
        return a is None and b is None
    try:
        return abs(float(a) - float(b)) < 0.005
    except (TypeError, ValueError):
        return False


def _missing_column(exc: Exception) -> bool:
    return any(x in str(exc) for x in payroll.NO_COLUMN)


def box_plant(eid: str, t: dict) -> Optional[dict]:
    """The timetable's switches (employee_pay_rules.truck_plant, schema_v101.sql, app/attendance_truck.py) after the box set or forgot a
    month: the dates typed in the box are the whole month's (its "box" mark: every other day is a plant day, the days the timetable
    detects included); forgotten, only the mark goes -- the detected days switched off there stay off (review, 29 Nov 2026).
    None = nothing to write, or no column yet."""
    from app import attendance_truck, supabase
    try:
        rows = supabase.select("employee_pay_rules", {"select": "employee_id,truck_plant", "employee_id": f"eq.{eid}", "limit": "1"})
    except supabase.SupabaseError as exc:
        if _missing_column(exc):
            return None
        raise
    had = (rows or [{}])[0].get("truck_plant") if rows else None
    if t["days"] is None and not (isinstance(had, dict) and t["month"] in had):
        return None                                           # forgotten, and never answered: nothing to take back
    months = attendance_truck.with_box({"truck_plant": had}, t["month"], t["days"] is not None)
    return months if months != (had or {}) else None


NEED_GROUP_FIRST = "คนนี้ยังไม่มีกติกาคิดเงิน — เลือกกลุ่มคิดเงินก่อน (แก้กติกาคิดเงินของคนนี้) แล้วค่อยกดคืนสะสม"


def left_before(eid: str, month: str) -> bool:
    """He left before the pay period of month -- on its list for the savings refund only, as payroll.roster decides it (not active,
    and no last day inside or after the period)."""
    from app import supabase
    rows = supabase.select("employees", {"select": "id,status,end_date", "id": f"eq.{eid}", "limit": "1"})
    if not rows or rows[0].get("status") == "active":
        return False
    e, start = rows[0], period_bounds(month)[0]
    ed = payroll._d(e.get("end_date")) if e.get("status") == "resigned" else None
    return not (ed is not None and ed >= start)


def save(employee_id: str, data: Any, today: date) -> dict:
    """PATCH /api/payroll/rules/<employee id>: write the checked fields; a person with no rule yet gets one (a pay group is then
    needed -- except for the tick on a leaver's savings: someone who left before the pay period and before the rules were filled has
    none, and his gets the group DAY, said in its note; someone who left inside the period is paid for it, so he needs his group
    first). A changed ปกส. says it was the owner's (sso_source), so the สปส.1-10 list is never named for it; emptied = HQ's sheet
    again. The tick keeps the day it was made (savings_refund_on); the truck-only dates of one month leave the other months as they
    are. The pay page's answers are forgotten, so the next read shows the change. -> the rule as saved (its whitelisted columns)."""
    from app import supabase
    eid = _uuid(employee_id, "รหัสพนักงาน")
    values = clean(data, eid)
    # nothing is ever locked (owner, 29 Nov 2026: "ปิดงวด sounds like i wont be able to fix anything"): a month already exported can
    # still be fixed -- the pay page then says its figures changed since the export, and the file is downloaded again
    if not supabase.select("employees", {"select": "id", "id": f"eq.{eid}", "limit": "1"}):
        raise RuleError("ไม่พบพนักงานคนนี้")
    if values.get("rides_with") and not supabase.select("employees", {"select": "id", "id": f"eq.{values['rides_with']}", "limit": "1"}):
        raise RuleError("ไม่พบคนขับที่เลือก")
    if values.get("no_work", {}).get("on") and period_bounds(values["no_work"]["month"])[1] >= today:
        raise RuleError(f"{payroll.NO_WORK}: งวดนี้ยังไม่จบ")
    had = None
    for fields, need in ((payroll.RULE_FIELDS, ""), (V147_FIELDS, NEED_V150), (V102_FIELDS, NEED_V147), (V99_FIELDS, NEED_V102), (V98_FIELDS, NEED_V99), (OLD_FIELDS, NEED_V98)):
        if "savings_refund_note" not in fields and values.get("savings_refund_note") is None and values.get("savings_refund") != WITHHELD:
            values.pop("savings_refund_note", None)           # before schema_v102.sql: no reason to clear (คืนในงวดนี้ / คืนแล้ว still save)
        if need and (any(k not in fields for k in values) or (values.get("savings_refund") == WITHHELD and "savings_refund_note" not in fields)):
            raise RuleError(need)                             # a schema file not run yet: its fields wait, the older ones still save
        try:
            had = supabase.select("employee_pay_rules", {"select": "employee_id," + ",".join(fields), "employee_id": f"eq.{eid}", "limit": "1"})
            break
        except supabase.SupabaseError as exc:
            if not _missing_column(exc) or fields is OLD_FIELDS:
                raise
    old = had[0] if had else {}
    if "sso" in values:
        if had and _same(old.get("sso"), values["sso"]):
            values.pop("sso")                                 # unchanged: the list it came from stays named
        else:
            values["sso_source"] = f"{payroll.SSO_BY_OWNER} {payroll.dmy(today)}" if values["sso"] is not None else None
    for key in ("savings_amount", "savings_cap"):
        if had and key in values and _same(old.get(key), values[key]):
            values.pop(key)
    if "savings_refund" in values:
        if had and old.get("savings_refund") == values["savings_refund"] and old.get("savings_refund_month") == values["savings_refund_month"]:
            values.pop("savings_refund"), values.pop("savings_refund_month")           # ticked again: the day it was first ticked stays
            if "savings_refund_note" in values and (old.get("savings_refund_note") or None) == values["savings_refund_note"]:
                values.pop("savings_refund_note")                                    # ... and a reason written again the same is no change
        else:
            values["savings_refund_on"] = today.isoformat() if values["savings_refund"] else None
    if "truck_days" in values:
        t = values.pop("truck_days")
        months = dict(old["truck_days"]) if isinstance(old.get("truck_days"), dict) else {}
        if t["days"] is None:
            months.pop(t["month"], None)
        else:
            months[t["month"]] = t["days"]
        if months != (old.get("truck_days") or {}):
            values["truck_days"] = months or None
        plant = box_plant(eid, t)
        if plant is not None:
            values["truck_plant"] = plant or None
    if "bonus_off" in values:
        b = values.pop("bonus_off")
        months = dict(old["bonus_off"]) if isinstance(old.get("bonus_off"), dict) else {}
        if b["why"] is None:
            months.pop(b["month"], None)
        else:
            months[b["month"]] = b["why"]
        if months != (old.get("bonus_off") or {}):
            values["bonus_off"] = months or None
    if "no_work" in values:
        n = values.pop("no_work")
        months = dict(old["no_work"]) if isinstance(old.get("no_work"), dict) else {}
        if not n["on"]:
            months.pop(n["month"], None)
        else:
            months.setdefault(n["month"], today.isoformat())  # pressed again: the day it was first pressed stays
        if months != (old.get("no_work") or {}):
            values["no_work"] = months or None
    if "pay_hold" in values:
        h = values.pop("pay_hold")
        months = dict(old["pay_hold"]) if isinstance(old.get("pay_hold"), dict) else {}
        if h["why"] is None:
            months.pop(h["month"], None)
        else:                                                 # a reason written again: the day it was first held stays
            months[h["month"]] = {"on": (months.get(h["month"]) or {}).get("on") or today.isoformat(), "why": h["why"]}
        if months != (old.get("pay_hold") or {}):
            values["pay_hold"] = months or None
    if had and not values:
        return {k: old.get(k) for k in ("employee_id",) + payroll.RULE_FIELDS}
    values["updated_at"] = datetime.now(timezone.utc).isoformat()
    try:
        if had:
            rows = supabase.update("employee_pay_rules", {"employee_id": f"eq.{eid}"}, values)
        else:
            if not values.get("pay_group"):
                if set(values) - {*REFUND, "savings_refund_on", "updated_at"}:
                    raise RuleError("คนนี้ยังไม่มีกติกาคิดเงิน — เลือกกลุ่มคิดเงินก่อน")
                if not values.get("savings_refund"):           # the tick taken back with none written: nothing to write
                    return {"employee_id": eid, **dict.fromkeys(payroll.RULE_FIELDS)}
                if not left_before(eid, values["savings_refund_month"]):
                    # someone paid in this period needs the group his pay is worked out under: a DAY made up here would decide it
                    # for him (review, 29 Nov 2026)
                    raise RuleError(NEED_GROUP_FIRST)
                values.update(pay_group="DAY", note=f"เพิ่มตอนเจ้าของกดคืนสะสม {payroll.dmy(today)} (ลาออกก่อนมีกติกา)")
            rows = supabase.insert("employee_pay_rules", [{"employee_id": eid, **values}])
    except supabase.SupabaseError as exc:
        if values.get("savings_refund") == WITHHELD and (_missing_column(exc) or any(x in str(exc) for x in NO_CHECK)):
            raise RuleError(NEED_V102)                        # the column, or the CHECK that allows 'withheld', is not there yet
        if _missing_column(exc):
            raise RuleError(NEED_V98)
        raise
    payroll.forget()
    row = (rows or [{}])[0] if isinstance(rows, list) else {}
    merged = {**old, "employee_id": eid, **{k: v for k, v in values.items() if k != "updated_at"}, **{k: row[k] for k in row if k in payroll.RULE_FIELDS}}
    return {k: merged.get(k) for k in ("employee_id",) + payroll.RULE_FIELDS}
