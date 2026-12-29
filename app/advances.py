"""
เบิกกลางเดือน: the mid-month pay advance of สระบุรี (owner, 7 Dec 2026) and แก่งคอย (8 Dec 2026), recorded by the bookkeeper straight away.

สระบุรี's paper has two parts and so has the page: drivers (form drv, "รายการเบิกกลางเดือน : พนักงานขับรถ") and everyone else (form fac,
"รายการเบิกกลางเดือน : ช่าง / ออฟฟิศ / ฝ่ายผลิต") -- payroll_money.form_of() decides who is on which, the same rule the pay forms use.
The pay month runs 26th - 25th and is named by its 25th; the advance is paid on the 15th of it (advance_day). It is normally 3,000 baht,
but people write other amounts too (8,000 seen).

* Who may draw (owner, 7 Dec 2026: "1 salary + warn"): only someone who has already had one salary -- he started before the 26th that
  opens the pay month. Someone with no start date (most of the FOH rows) may draw when he has any pay record of an earlier pay month (HQ's
  sheets, employee_pay_months, or an exported month of ours, pay_closing_lines). HQ-paid staff with no start date may draw: they are
  long-standing and HQ pays them monthly, so no pay record of theirs is ever here. The owner can let anyone else draw (allowed); the
  bookkeeper cannot.
* A warning, never a block: what he has earned so far this pay month (days worked from the 26th up to the advance day x his daily rate)
  is under 3,000. The bookkeeper never sees a rate or a wage: she gets the yes / no and the words; only the owner gets the figure.
  Nothing is worked out for HQ-paid staff (สุกัญญา, อัฐพล: "dont calculate or mess with her pay") -- they are listed, with no warning.
* People leaving inside the pay month stay listed ("ลาออก DD/MM/YYYY"); those gone before it starts are not. Nobody else is left out.
* Drivers: every eligible driver starts at 3,000 (source auto) when the sheet is made; the bookkeeper unticks / changes. FOH: amounts
  start empty; the blank form is printed, staff write their amounts, the scan is uploaded, Claude reads each page twice, the bookkeeper
  checks the rows against the scan, and confirms.
* The drivers' sheet is never confirmed (owner, 7 Dec 2026: "they dont have to confirm") -- it counts for pay as it stands, and she fixes
  it through the month; a CONFIRMED FOH sheet counts. Such a sheet is the source of that form's เบิกล่วงหน้า on the pay page (app/payroll.py
  reads it itself: advance_sheets / counts_for_pay).
* People draw whole thousands, 1,000 2,000 3,000 (owner, 7 Dec 2026): a scanned amount that is not is marked to check.
* แก่งคอย (owner, 8 Dec 2026: "ใบเบิกกลางเดือน can you set one up for kaeng khoi where everyone is forced to เบิก unless theyre
  ineligible"): a third sheet, form kk, "รายการเบิกกลางเดือน : แก่งคอย" -- every แก่งคอย person on one list (payroll_money.form_of "kk",
  the one pay form of แก่งคอย). It works like the drivers' sheet: everyone eligible starts ticked at 3,000 (source auto), it is never
  confirmed and counts for pay as it stands; the bookkeeper may still untick someone or change an amount (things happen). The same
  eligibility rule -- almost no แก่งคอย row has a start date, so his pay records decide (HQ's แก่งคอย sheet is employee_pay_months grp kk,
  matched by code like the others). No scan to read: the paper is printed with its ticks, like the drivers'. Its warning: แก่งคอย has no
  fingerprint scans (เวลาทำงาน is สระบุรี only), so only a route driver of ยอดขายรายวัน can be warned -- nobody else is guessed at.
  advance_sheets.form takes 'kk' only after schema_v115.sql: until then the สระบุรี sheets work as before and the แก่งคอย tab says what to run.
* Nothing is projected from too little (owner, 8 Dec 2026: "why are there warnings still" -- no scan of the month was in yet, but a night
  shift's scan late on the 25th made the 26th a day of the month, and everyone was projected from that one empty day): how far the
  fingerprint scans reach is the last real scan, and no warning is worked out until the data covers MIN_COVER_DAYS days of the pay month
  -- the scans for สระบุรี's staff, his own ยอดขายรายวัน days for a route driver. Until then: no warning, and one line on the sheet says why.
  Someone leaving inside the first days is not left out by this: the 7 days are counted on how far the data goes, and once his days are
  in to his last day he is judged on what he has earned (warning).

Tables: advance_sheets / advance_rows (schema_v112.sql). The rules are pure functions (tested in tests/test_advances.py); the loaders
below them read and write through app/supabase.py.
"""
import hashlib
import json
import logging
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone
from typing import Optional

from app import employees as _emp
from app.accounting import period_bounds, period_of

logger = logging.getLogger("vehicle_tracker.advances")

NEEDS = "schema_v112.sql"
NEEDS_KK = "schema_v115.sql"                     # advance_sheets.form takes 'kk' (แก่งคอย's sheet, owner 8 Dec 2026)
BRANCH = "สระบุรี"
KK = "แก่งคอย"
FORMS = ("drv", "fac", "kk")
FORM_BRANCH = {"drv": BRANCH, "fac": BRANCH, "kk": KK}
AS_IS = ("drv", "kk")                            # never confirmed, counts for pay as it stands: everyone eligible starts ticked at 3,000
TITLES = {"drv": "รายการเบิกกลางเดือน : พนักงานขับรถ", "fac": "รายการเบิกกลางเดือน : ช่าง / ออฟฟิศ / ฝ่ายผลิต", "kk": "รายการเบิกกลางเดือน : แก่งคอย"}
TABS = {"drv": "พนักงานขับรถ", "fac": "ช่าง / ออฟฟิศ / ฝ่ายผลิต", "kk": "แก่งคอย"}
FILE_TABS = {"drv": "พนักงานขับรถ", "fac": "ช่าง ออฟฟิศ ฝ่ายผลิต", "kk": "แก่งคอย"}       # no "/" in a file name
ADVANCE_DAY = 15                                 # the advance is paid on the 15th of the pay month
DEFAULT_AMOUNT = 3000                            # the usual advance (drivers and แก่งคอย start at it)
WARN_BELOW = 3000                                # earned so far under this: the warning
MIN_COVER_DAYS = 7                               # no projection until the data covers this many days of the pay month (owner, 8 Dec 2026)
MAX_AMOUNT = 50000
FIRST_MONTH = "2026-12"                          # the page starts with this pay month (owner, 7 Dec 2026): no sheets are made for earlier ones
TH_MONTHS = ["", "มกราคม", "กุมภาพันธ์", "มีนาคม", "เมษายน", "พฤษภาคม", "มิถุนายน", "กรกฎาคม", "สิงหาคม", "กันยายน", "ตุลาคม", "พฤศจิกายน", "ธันวาคม"]

NOT_YET = "ยังไม่ได้รับเงินเดือนครั้งแรก · เริ่ม {start}"
NO_START = "ไม่มีวันเริ่มงาน และยังไม่เคยได้รับเงินเดือน"
GONE = "ไม่อยู่ในรายชื่อของใบนี้แล้ว"                  # not on this form's list any more (gone, or now on the other form)
WARN_TEXT = "ค่าแรงถึงวันนี้ยังไม่ถึง 3,000"
NO_SCANS = f"ยังไม่มีไฟล์สแกนลายนิ้วมือของงวดนี้ — คำเตือนค่าแรงจะขึ้นเมื่ออัปโหลดสแกนถึงอย่างน้อย {MIN_COVER_DAYS} วัน"
FEW_SCANS = "สแกนลายนิ้วมือมีถึง {upto} — คำเตือนค่าแรงจะขึ้นเมื่ออัปโหลดสแกนถึงอย่างน้อย " + f"{MIN_COVER_DAYS} วันของงวด"
KK_NOT_READY = f"ใบแก่งคอยยังใช้ไม่ได้ — ต้องรัน {NEEDS_KK} ใน Supabase ก่อน"
CHECK_FAILED = "23514"                           # PostgreSQL: a CHECK refused the row (advance_sheets.form 'kk' before schema_v115.sql)
READ_STALE_SECONDS = 20 * 60                     # a read still "reading" after this long died with the server: shown as an error
SYSTEM_WHO = ("ระบบ", "อ่านจากสแกน")               # updated_by of a row the page itself wrote (made by the list, set by a read)
NO_TABLE = ("PGRST205", "42P01", "HTTP 404")


class AdvanceError(ValueError):
    """Refused, with a message shown as it is (HTTP 400)."""


class AdvanceDenied(AdvanceError):
    """The owner only (HTTP 403)."""


class AdvanceNotReady(AdvanceError):
    """schema_v112.sql has not been run (HTTP 503). (schema_v115.sql not run only holds แก่งคอย's sheet back: month_view, not_ready.)"""


# --------------------------------------------------------------------------------------------- dates (pure)
def _d(v) -> Optional[date]:
    if isinstance(v, datetime):
        return v.date()
    if isinstance(v, date):
        return v
    try:
        return date.fromisoformat(str(v)[:10]) if v else None
    except ValueError:
        return None


def dmy(d: Optional[date]) -> str:
    return f"{d.day:02d}/{d.month:02d}/{d.year}" if d else ""


def valid_month(month) -> bool:
    return bool(re.fullmatch(r"20\d\d-(0[1-9]|1[0-2])", str(month or "")))


def add_month(month: str, n: int) -> str:
    t = int(month[:4]) * 12 + int(month[5:7]) - 1 + n
    return f"{t // 12:04d}-{t % 12 + 1:02d}"


def month_of(today: date) -> str:
    """The pay month containing a day (26th - 25th, named by the 25th)."""
    return period_of(today)["month"]


def advance_day(month: str) -> date:
    return date(int(month[:4]), int(month[5:7]), ADVANCE_DAY)


def label(month: str) -> str:
    """'2026-12' -> 'ธันวาคม 2569'."""
    return f"{TH_MONTHS[int(month[5:7])]} {int(month[:4]) + 543}"


def month_frame(month: str, today: date) -> dict:
    """The month's dates and its neighbours: nothing before FIRST_MONTH, nothing after the pay month that follows today's."""
    start, end = period_bounds(month)
    last = add_month(month_of(today), 1)
    prev, nxt = add_month(month, -1), add_month(month, 1)
    return {"month": month, "label": label(month), "period": [start.isoformat(), end.isoformat()], "advance_day": advance_day(month).isoformat(),
            "prev": prev if prev >= FIRST_MONTH else None, "next": nxt if nxt <= last else None}


def check_month(month: str, today: date) -> str:
    month = str(month or "").strip() or month_of(today)
    if not valid_month(month):
        raise AdvanceError("เดือนไม่ถูกต้อง (ใช้ ค.ศ. เช่น 2026-12)")
    if month < FIRST_MONTH:
        raise AdvanceError(f"ใบเบิกกลางเดือนเริ่มที่งวด {label(FIRST_MONTH)}")
    if month > add_month(month_of(today), 1):
        raise AdvanceError("ยังไม่ถึงงวดนี้")
    return month


# --------------------------------------------------------------------------------------------- who is on the list (pure)
def end_of(e: dict) -> Optional[date]:
    """His last day, when one is set (resigned, or an active person with a leaving date already written)."""
    return _d(e.get("end_date"))


def listed(e: dict, start: date, end: date, branches: tuple = (BRANCH,)) -> bool:
    """On this pay month's sheet: of a branch with a sheet (branches), not gone before the 26th that opens it, not starting after its 25th.
    Someone resigned with no last day written is gone (no date to keep him by). Nobody else is left out -- HQ-paid staff included (owner,
    7 Dec 2026)."""
    if e.get("branch") not in branches:
        return False
    ed, sd = end_of(e), _d(e.get("start_date"))
    if e.get("status") != "active" and not ed:
        return False
    if ed and ed < start:
        return False
    return not (sd and sd > end)


def leaving(e: dict, start: date, end: date) -> Optional[date]:
    """His last day when it falls inside the pay month: he stays on the list with "ลาออก DD/MM/YYYY" (owner, 7 Dec 2026: not excluded;
    the wages he has earned cover the advance, and the warning catches someone who stopped coming)."""
    ed = end_of(e)
    return ed if ed and start <= ed <= end else None


def leaving_text(d: Optional[date]) -> Optional[str]:
    return f"ลาออก {dmy(d)}" if d else None


def had_salary(e: dict, month: str, paid_months: Optional[set] = None) -> bool:
    """Has he had one salary before this pay month? Started before the 26th that opens it; with no start date written: any pay record of an
    earlier pay month (HQ's sheets or an exported month of ours) -- or HQ-paid (SB-FR005, SB-FR007): long-standing staff HQ pays monthly,
    who never have a pay record here. An HQ-paid person WITH a start date goes by the date like anyone else."""
    start, _end = period_bounds(month)
    sd = _d(e.get("start_date"))
    if sd:
        return sd < start
    if is_hq(e):
        return True
    return any(str(m) < month for m in paid_months or ())


def eligibility(e: dict, month: str, paid_months: Optional[set] = None) -> tuple[bool, Optional[str]]:
    """(eligible, why not). The main rule (owner, 7 Dec 2026): one salary already."""
    if had_salary(e, month, paid_months):
        return True, None
    sd = _d(e.get("start_date"))
    return False, NOT_YET.format(start=dmy(sd)) if sd else NO_START


def form_of(e: dict, rule: Optional[dict] = None) -> str:
    """drv | fac | kk -- the pay forms' own rule (app/payroll_money.py), so a person is on the same form here as on the pay page."""
    from app import payroll_money
    return payroll_money.form_of((rule or {}).get("pay_group") or "", e.get("code") or "", e.get("position") or "", e.get("branch") or "")


def is_hq(e: dict) -> bool:
    return (e.get("pay_group") or "company") == "hq"


def code_key(code) -> tuple:
    """Scan No. order, like the paper: SB-FR001, SB-FR002 ... (numbers as numbers)."""
    m = re.match(r"^\s*([A-Za-z\-]*?)(\d+)\s*$", str(code or ""))
    return (0, m.group(1).upper(), int(m.group(2)), "") if m else (1, "", 0, str(code or ""))


def roster(employees: list[dict], rules: dict, month: str, paid: dict) -> dict:
    """{drv: [person], fac: [person], kk: [person]} of a pay month, by code. paid = {employee id: the pay months he has a pay record of}.
    Each person: {employee_id, code, name, dept, eligible, reason, leaving, hq}. Every แก่งคอย person is on kk (owner, 8 Dec 2026); a
    person is on a form only when it is his branch's."""
    start, end = period_bounds(month)
    out: dict = {f: [] for f in FORMS}
    branches = tuple(dict.fromkeys(FORM_BRANCH.values()))
    for e in employees:
        if not listed(e, start, end, branches):
            continue
        f = form_of(e, rules.get(e["id"]))
        if f not in out or FORM_BRANCH[f] != e.get("branch"):
            continue
        ok, why = eligibility(e, month, paid.get(e["id"]))
        out[f].append({"employee_id": e["id"], "code": e.get("code") or "", "name": _emp.with_foreign_name(e.get("full_name"), e.get("nickname")), "dept": e.get("position") or "",
                       "eligible": ok, "reason": why, "leaving": leaving(e, start, end), "hq": is_hq(e)})
    for f in out:
        out[f].sort(key=lambda p: code_key(p["code"]))
    return out


def paid_months(pay_rows: list[dict], closing_lines: list[dict], employees: list[dict]) -> dict:
    """{employee id: the pay months he was paid in}: HQ's sheets (by id, else by code) and the exported lines of ours (not a branch set aside)."""
    by_code = {(e.get("code") or "").upper(): e["id"] for e in employees}
    out: dict = {}
    for r in list(pay_rows or []) + [x for x in closing_lines or [] if not x.get("held")]:
        pid = r.get("employee_id") or by_code.get(str(r.get("code") or "").upper())
        if pid and r.get("month"):
            out.setdefault(pid, set()).add(str(r["month"]))
    return out


# --------------------------------------------------------------------------------------------- earned so far: the warning (pure)
def warn_stop(month: str, today: date) -> date:
    """The last day the earned figure looks at: today, or the advance day once it has passed."""
    return min(today, advance_day(month))


def earned_route(rows: list[dict], rates: list[dict], rule: Optional[dict], first: date, stop: date) -> Optional[float]:
    """A route driver (ยอดขายรายวัน): his own days x the rate of each day, plus the commission on those days' sales and his ซอง at his
    rule's numbers (the group's when he has none). The truck's fuel is not taken off the sales here (it is on the pay page): this is only
    a warning, and a little high is safer than a false alarm. None = no rate."""
    from app import payroll
    from app.rates import rate_on
    calc = payroll.route_calc(rows, first, stop)
    wage = 0.0
    for d in calc["own"]:
        r = rate_on(rates or [], d)
        if not r:
            return None
        wage += float(r.get("daily_rate") or 0)
    group = (rule or {}).get("pay_group") or ""
    base = payroll.GROUP_DEFAULTS.get(group, {})
    pct = float((rule or {}).get("commission_pct") or base.get("pct") or 0)
    bag = float((rule or {}).get("bag_rate") or base.get("bag") or 0)
    return round(wage + calc["money"] * pct / 100 + calc["zong"] * bag, 2)


def earned_attendance(person: Optional[dict], rates: list[dict], first: date, stop: date) -> Optional[float]:
    """Anyone else at สระบุรี (เวลาทำงาน): his days as the pay page counts them (payroll.count_attendance: the owner's decisions, ควบกะ), plus
    every day still waiting for a decision as one day -- he came; the warning is for someone who stopped coming. Each day at that day's
    rate (the main rate: a second, truck-day rate is not split out here). No attendance days at all = 0 (the caller only asks when the
    scans reach his days). None = a day he worked has no rate."""
    from app import payroll
    from app.rates import rate_on
    att = payroll.count_attendance(person, first, stop) if person else None
    if att is None:
        return 0.0
    days = [(x["day"], x["worth"]) for x in att["days"]] + [(d, 1.0) for d in att["open"]]
    total = 0.0
    for d, worth in days:
        r = rate_on(rates or [], d)
        if not r:
            return None
        total += float(r.get("daily_rate") or 0) * worth
    return round(total, 2)


def covers(through: Optional[date], opens: date) -> bool:
    """Does data in to `through` cover enough of the pay month that opens on `opens` to judge on (MIN_COVER_DAYS)? A pace taken from a
    day or two is noise (owner, 8 Dec 2026: "why are there warnings still")."""
    return through is not None and (through - opens).days + 1 >= MIN_COVER_DAYS


def warning(earned: Optional[float], through: Optional[date] = None, stop: Optional[date] = None, first: Optional[date] = None,
            pay_day: Optional[date] = None, opens: Optional[date] = None, ends: Optional[date] = None,
            reach: Optional[date] = None) -> tuple[Optional[bool], Optional[str]]:
    """(warn, words). None, None when nothing could be worked out.
    With first and pay_day (the page): the question is whether he will have earned 3,000 by the advance day, judged on the days that are
    in for HIM -- his figure over first..through, carried on at the same pace to the advance day. ยอดขายรายวัน is typed days late (owner,
    7 Dec 2026: every route driver was flagged because their days were only in to 30/11), and on the 7th nobody has earned 3,000 yet:
    neither is a reason to warn. Someone who really stopped coming still is (his pace is low). Projected words say how far his data goes.
    opens (the 26th that opens the pay month; the page gives it): nothing is judged until his data covers MIN_COVER_DAYS days of the pay
    month (covers) -- None, None (owner, 8 Dec 2026). That is measured on how far the data reaches (through, or reach when the source goes
    further than his own days: his branch's ยอดขายรายวัน), never on a day cut at his own last day -- cut there, someone leaving in the
    first 6 days of the pay month was never judged, however far the scans went.
    ends (his own last day, when one is written): when it is before the advance day and his days are in to it, his figure is complete --
    judged as it stands (he earns nothing after it); before that, his pace is carried on to his last day, not to the advance day. A
    projection still needs MIN_COVER_DAYS of HIS days (a route driver's truck is typed days late). Without first and pay_day (older
    callers): the figure as it stands."""
    if earned is None:
        return None, None
    if first is None or pay_day is None:
        if earned >= WARN_BELOW:
            return False, None
        late = through and stop and through < stop - timedelta(days=1)
        return True, WARN_TEXT + (f" (ข้อมูลถึง {dmy(through)})" if late else "")
    if through is None:                                # nothing is in for him yet: nothing to judge
        return None, None
    if opens is not None and not covers(min(max(through, reach or through), pay_day), opens):
        return None, None
    if ends is not None and ends < pay_day and through >= ends:
        # he leaves before the advance day and his days are in to his last one: what he has earned is all he will have by then
        if earned >= WARN_BELOW:
            return False, None
        return True, f"ค่าแรงถึงวันที่ {dmy(ends)} (วันสุดท้าย) ไม่ถึง 3,000"
    upto = min(through, stop or pay_day, pay_day)
    if upto < first or (opens is not None and not covers(min(through, pay_day), opens)):
        return None, None
    covered = (upto - first).days + 1
    whole = (min(pay_day, ends or pay_day) - first).days + 1      # a leaver's pace is carried on to his last day, no further
    projected = earned * whole / covered
    if projected >= WARN_BELOW:
        return False, None
    if upto >= pay_day:
        return True, f"ค่าแรงถึงวันที่ {dmy(pay_day)} ไม่ถึง 3,000"
    return True, f"คาดว่าค่าแรงถึงวันที่ {dmy(pay_day)} ไม่ถึง 3,000 (จากข้อมูลถึง {dmy(upto)})"


# --------------------------------------------------------------------------------------------- amounts (pure)
def check_amount(value) -> Optional[float]:
    """A typed amount -> whole baht, or None (not drawing; 0 is not drawing too). Refused: below 0, above 50,000, satang."""
    if value is None or (isinstance(value, str) and not value.strip()):
        return None
    if isinstance(value, bool):
        raise AdvanceError("จำนวนเงินไม่ถูกต้อง")
    try:
        v = float(str(value).replace(",", "").strip())
    except ValueError:
        raise AdvanceError("จำนวนเงินไม่ถูกต้อง")
    if v != v or v < 0:
        raise AdvanceError("จำนวนเงินต้องไม่ติดลบ")
    if v > MAX_AMOUNT:
        raise AdvanceError(f"เบิกได้ไม่เกิน {MAX_AMOUNT:,} บาท")
    if v != int(v):
        raise AdvanceError("ใส่เป็นบาทเต็ม ไม่มีสตางค์")
    return float(int(v)) or None


_DASH = re.compile(r"^[\-–—_./\s]*$")


def parse_written(text) -> tuple[Optional[float], bool]:
    """The amount as written on the paper -> (baht or None, clean). Clean = blank, a dash, or one plain number ("3,000", "3000.-", "3000.",
    "8000 บาท"); anything else (two numbers, a letter, a question mark) is not clean: its first number is kept, to be checked."""
    t = str(text or "").strip()
    if _DASH.match(t) or "เบิกไม่ได้" in t:              # the printed "ยังเบิกไม่ได้" of someone who may not draw: nothing written
        return None, True
    plain = re.sub(r"\s*(?:บาท|฿)\s*$", "", t)
    plain = re.sub(r"(?:\.?\s*[-\u2013\u2014=]+|\.)$", "", plain).strip()   # "3000.-" "3000=" "3000-" and a full stop alone, "3000." (11 Dec 2026)
    m = re.fullmatch(r"(\d{1,3}(?:,\d{3})+|\d+)(?:\.(00?))?", plain)
    if m:
        v = float(m.group(1).replace(",", ""))
        # people draw whole thousands -- 1,000 2,000 3,000 (owner, 7 Dec 2026): anything else is more likely misread ("300", "3500"), checked
        return (v or None), v <= MAX_AMOUNT and v % 1000 == 0
    nums = re.findall(r"\d{1,3}(?:,\d{3})+|\d+", t)
    return (float(nums[0].replace(",", "")) or None if nums else None), False


# --------------------------------------------------------------------------------------------- the rows as the page gets them (pure)
def public_row(row: dict, info: Optional[dict], owner: bool) -> dict:
    """ROW of the API. info = the person's live facts (eligible, reason, leaving, warn, warn_text, earned); a row whose person is no
    longer on this sheet's list is gone: not eligible. earned goes to the owner only -- the bookkeeper never sees a wage (owner, 7 Dec 2026)."""
    gone = info is None
    info = info or {"eligible": False, "reason": GONE, "leaving": None, "warn": None, "warn_text": None, "earned": None}
    amount = row.get("amount")
    out = {"id": row["id"], "employee_id": row.get("employee_id"), "code": row.get("code"), "name": row.get("name"), "dept": row.get("dept"),
           "amount": float(amount) if amount is not None else None, "source": row.get("source") or "manual", "read_text": row.get("read_text"),
           "unsure": bool(row.get("unsure")), "eligible": bool(info["eligible"]), "reason": info.get("reason"), "allowed": bool(row.get("allowed")),
           "warn": info.get("warn"), "warn_text": info.get("warn_text"), "note": row.get("note"),
           "leaving": info["leaving"].isoformat() if info.get("leaving") else None, "leaving_text": leaving_text(info.get("leaving")),
           "gone": gone}
    if owner:
        out["earned"] = info.get("earned")
    return out


def may_draw(row: dict, info: Optional[dict]) -> bool:
    return bool((info or {}).get("eligible")) or bool(row.get("allowed"))


def form_infos(ctx: dict, form: str) -> dict:
    """{employee id: info} of the people on THIS form's list only. A row whose person is not among them is gone from the sheet -- also
    someone whose form changed while the draft was open (now on the other sheet): his old row must not be paid as well."""
    return {p["employee_id"]: ctx["infos"][p["employee_id"]] for p in ctx["lists"].get(form) or [] if p["employee_id"] in ctx["infos"]}


def sheet_totals(rows: list[dict]) -> tuple[int, float]:
    drawn = [float(r["amount"]) for r in rows if r.get("amount") is not None and float(r["amount"]) > 0]
    return len(drawn), round(sum(drawn), 2)


def scan_pages(scans: list[dict]) -> list[dict]:
    """The sheet's scan as viewable pages, numbered from 1 across its files: [{n, name, pages, path}] (pages = how many the file has)."""
    out = []
    for s in scans or []:
        k = int(s.get("pages") or 1)
        for i in range(k):
            out.append({"n": len(out) + 1, "name": f"{s.get('name') or 'scan'}" + (f" หน้า {i + 1}" if k > 1 else ""), "pages": k,
                        "path": f"{s['path']}/{i + 1}.jpg"})
    return out


def read_state(read: Optional[dict], now: Optional[float] = None) -> Optional[dict]:
    """The read as the page gets it: {state, error, at, unmatched}. A read still "reading" long after it began died with the server."""
    if not read:
        return None
    state, error = read.get("state") or "idle", read.get("error")
    if state == "reading":
        began = _ts(read.get("at"))
        # a long read (a big drop, all read at once) is given the time of as many reads of MAX_PAGES pages as it is
        allowed = READ_STALE_SECONDS * max(1, -(-int(read.get("todo") or 0) // MAX_PAGES))
        if began and (now or time.time()) - began.timestamp() > allowed:
            state, error = "error", "การอ่านค้าง — กด “อ่านใหม่”"
    return {"state": state, "error": error, "at": read.get("at"), "unmatched": read.get("unmatched") or []}


def read_ok(read: Optional[dict]) -> set:
    """The page numbers the reads so far got through (no error)."""
    return {p.get("n") for p in (read or {}).get("pages") or [] if not p.get("error")}


def file_pages(scans: list[dict]) -> list[list[int]]:
    """The page numbers of each uploaded file, in upload order (scan_pages numbers them across the files)."""
    out, n = [], 0
    for s in scans or []:
        k = int(s.get("pages") or 1)
        out.append(list(range(n + 1, n + k + 1)))
        n += k
    return out


def retry_pages(sheet: dict) -> list[int]:
    """The pages อ่านใหม่ reads: every page of the scan no read got through -- it failed, or its read died with the server."""
    done = read_ok(sheet.get("read"))
    return [p["n"] for p in scan_pages(sheet.get("scans") or []) if p["n"] not in done]


def public_sheet(sheet: dict, rows: list[dict], infos: dict, owner: bool, note: Optional[str] = None) -> dict:
    """SHEET of the API. infos = the people of THIS sheet's form (form_infos): a row of anyone else is gone. note = one line for the
    whole sheet (why no wage warning can be worked out yet: form_note), or None."""
    count, total = sheet_totals(rows)
    read = read_state(sheet.get("read"))
    if read is not None:                             # what อ่านใหม่ would read (nothing while a read runs)
        read["retry"] = [] if read["state"] == "reading" else retry_pages(sheet)
    ordered = sorted(rows, key=lambda r: (code_key(r.get("code")), r.get("name") or "", r["id"]))
    return {"id": sheet["id"], "form": sheet["form"], "month": sheet.get("month"), "label": label(sheet["month"]) if sheet.get("month") else None,
            "title": TITLES[sheet["form"]], "tab": TABS[sheet["form"]], "branch": FORM_BRANCH[sheet["form"]], "as_is": sheet["form"] in AS_IS,
            "status": sheet.get("status") or "draft", "warn_note": note,
            "confirmed_by": sheet.get("confirmed_by"), "confirmed_at": sheet.get("confirmed_at"), "count": count, "total": total,
            "scans": [{"n": p["n"], "name": p["name"], "pages": p["pages"]} for p in scan_pages(sheet.get("scans") or [])],
            "read": read,
            "rows": [public_row(r, infos.get(r.get("employee_id")), owner) for r in ordered]}


def sync_plan(existing: list[dict], people: list[dict], form: str, month: str) -> tuple[list[dict], list[int], list[tuple[int, dict]]]:
    """A draft sheet against today's list: (rows to add, row ids to drop, (row id, changes) for a code / name / แผนก that changed).
    On the drivers' and แก่งคอย's sheets (AS_IS) a new eligible person starts at 3,000 (source auto) -- not one whose last day is before
    the advance day: he is listed (ลาออก) but starts empty. Everyone else starts empty. A row whose person is gone is dropped only when it has no amount, or only the 3,000 the
    page put there itself (source auto: nobody ever touched it -- a driver moved to the FOH list must not keep it, owner 7 Dec 2026); a
    row with an amount someone gave is never removed silently."""
    have = {r.get("employee_id"): r for r in existing if r.get("employee_id")}
    here = {p["employee_id"] for p in people}
    pay_day = advance_day(month)
    add, drop, change = [], [], []
    for p in people:
        r = have.get(p["employee_id"])
        if r is None:
            auto = form in AS_IS and p["eligible"] and (p.get("leaving") is None or p["leaving"] >= pay_day)
            add.append({"employee_id": p["employee_id"], "code": p["code"], "name": p["name"], "dept": p["dept"],
                        "amount": DEFAULT_AMOUNT if auto else None, "source": "auto" if auto else "manual", "updated_by": SYSTEM_WHO[0]})
            continue
        diff = {k: p[k] for k in ("code", "name", "dept") if (r.get(k) or "") != (p[k] or "")}
        if diff:
            change.append((r["id"], diff))
    for r in existing:
        if r.get("employee_id") not in here and (r.get("amount") is None or r.get("source") == "auto"):
            drop.append(r["id"])
    return add, drop, change


# --------------------------------------------------------------------------------------------- reading the scan (Claude)
SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "properties": {
        "rows": {"type": "array", "items": {
            "type": "object", "additionalProperties": False,
            "properties": {
                "code": {"type": "string", "description": "the Scan No. as printed, e.g. SB-FR012; \"\" if none"},
                "name": {"type": "string"},
                "amount_text": {"type": "string", "description": "the amount cell exactly as written; \"\" if blank"},
                "unsure": {"type": "boolean"},
            },
            "required": ["code", "name", "amount_text", "unsure"]}},
    },
    "required": ["rows"],
}

PROMPT = """You read a scanned page of a Thai ice factory's mid-month pay advance list (รายการเบิกกลางเดือน). It is a printed table:
ลำดับ (row number) | Scan No. (staff code, e.g. SB-FR012 or SB-PD034) | รายชื่อ (name, printed) | แผนก (department) | the amount column
(จำนวนเงิน, or on the drivers' form เบิก ล่วงหน้า) | ลงชื่อ (signature) | then ส่วนกลาง, Passport, ความผิด, อุปกรณ์ (ignore those columns).
Staff write the amount they draw by hand in the amount column; on the drivers' form 3,000 may be printed already.

Return EVERY person row of the table, top to bottom:
- code: the Scan No. exactly as printed (or handwritten), "" if there is none.
- name: the name as printed (or handwritten for a row added by hand at the bottom).
- amount_text: what is in the amount column of that row, exactly as written ("3000", "3,000", "8000.-"); "" when it is blank or says
  ยังเบิกไม่ได้. If a printed or written amount is crossed out, return what remains (a new amount written beside it), or "" if nothing
  remains, and set unsure.
- unsure: true when you cannot read the amount (or tell which row it belongs to) with confidence.
Amounts are almost always whole thousands (1000, 2000, 3000, sometimes more). A reading that is not a whole thousand is probably
misread: look again; if it really is not a whole thousand, return it as written and set unsure.
Skip the รวม (total) row and empty numbered rows with no name. Do not invent rows; do not add anything up."""

def read_page(data: bytes, mime: str) -> dict:
    """One page read once (structured output, high effort; a declined page is retried on another model). Raises after two failed tries."""
    from app.extraction import FALLBACK, MODEL, _client_lazy, _content_block
    last = None
    for attempt in (1, 2):
        try:
            r = _client_lazy().beta.messages.create(
                model=MODEL, max_tokens=16000, **FALLBACK, system=[{"type": "text", "text": PROMPT}],
                messages=[{"role": "user", "content": [_content_block(data, mime), {"type": "text", "text": "Read every person row of this page."}]}],
                output_config={"effort": "high", "format": {"type": "json_schema", "schema": SCHEMA}})
            if r.stop_reason == "refusal":
                raise RuntimeError("the model declined this page")
            out = json.loads(next(b.text for b in r.content if b.type == "text"))
            if not isinstance(out.get("rows"), list):
                raise ValueError("no rows")
            return out
        except Exception as exc:                       # noqa: BLE001 -- retried once, then reported on the sheet
            last = exc
            logger.warning("advance read attempt %d failed: %r", attempt, exc)
    raise RuntimeError(f"อ่านหน้านี้ไม่สำเร็จ ({last})")


def read_twice(data: bytes, mime: str) -> dict:
    """The page read twice, independently (the cash_fuel pattern: handwriting is hard): the first read is used, the second compared."""
    with ThreadPoolExecutor(max_workers=2) as pool:
        a, b = pool.map(lambda _: read_page(data, mime), (1, 2))
    return {"rows": a.get("rows") or [], "second": b.get("rows") or []}


def line_code(code) -> Optional[str]:
    from app import payroll
    c, _name, _odd = payroll.read_code(code)
    return c


def line_key(line: dict) -> str:
    from app import payroll
    return line_code(line.get("code")) or "n:" + payroll.name_key(line.get("name"))


def pair_lines(first: list[dict], second: list[dict], rows: Optional[list[dict]] = None) -> dict:
    """{index of `first`: the line of `second` read for the same person, or None}. Lines are paired by the sheet row they match (one read
    may see the code, the other only the name), else by their code / name."""
    def key(ln):
        r = match_row(ln, rows) if rows else None
        return f"row:{r['id']}" if r else line_key(ln)
    other: dict = {}
    for ln in second or []:
        other.setdefault(key(ln), ln)
    return {i: other.get(key(ln)) for i, ln in enumerate(first or [])}


def disagree(first: list[dict], second: list[dict], rows: Optional[list[dict]] = None) -> set:
    """Indexes of `first` whose amount the second read saw differently, or did not see at all."""
    pairs = pair_lines(first, second, rows)
    return {i for i, ln in enumerate(first or [])
            if pairs[i] is None or parse_written(pairs[i].get("amount_text"))[0] != parse_written(ln.get("amount_text"))[0]}


def match_row(line: dict, rows: list[dict]) -> Optional[dict]:
    """The sheet row of a read line: by its code, else by its name (the whole name, else a first name only one row has)."""
    from app import payroll
    code = line_code(line.get("code"))
    if code:
        hit = next((r for r in rows if (r.get("code") or "").upper() == code), None)
        if hit:
            return hit
    key = payroll.name_key(line.get("name"))
    if not key:
        return None
    same = [r for r in rows if payroll.name_key(r.get("name")) == key]
    if len(same) == 1:
        return same[0]
    first = key.split(" ")[0]
    same = [r for r in rows if payroll.name_key(r.get("name")).split(" ")[0] == first]
    return same[0] if len(same) == 1 and len(first) >= 2 else None


def _ts(v) -> Optional[datetime]:
    if not v:
        return None
    try:
        t = datetime.fromisoformat(str(v).replace("Z", "+00:00"))
    except ValueError:
        return None
    return t if t.tzinfo else t.replace(tzinfo=timezone.utc)


def apply_read(rows: list[dict], pages: list[dict], protect_since, infos: dict) -> tuple[list[tuple[int, dict]], list[dict]]:
    """What a read does to the sheet: ([(row id, changes)], unmatched lines). A matched line sets the amount (blank -> none), source scan,
    read_text = as written; unsure when the two reads disagree, the AI was unsure, the text is not a clean number, the person may not draw
    but an amount is written, or a second line on the paper names the same person. When the reads disagree and the first saw nothing,
    the other reading's amount is kept (still unsure): a blank would otherwise slip through as "not drawing". A row the bookkeeper
    changed by hand since the sheet's first read began (source manual, by her, updated after protect_since) keeps her amount: only
    read_text and unsure are given for it (unsure when the paper says otherwise) -- the caller writes nothing else on it, so it stays
    hers for every later read too."""
    since = _ts(protect_since)
    changes: dict = {}
    seen: set = set()
    unmatched = []
    for page in pages or []:
        lines = page.get("rows") or []
        pairs = pair_lines(lines, page["second"], rows) if page.get("second") is not None else {}
        odd = disagree(lines, page["second"], rows) if page.get("second") is not None else set()
        for i, ln in enumerate(lines):
            text = str(ln.get("amount_text") or "").strip()
            row = match_row(ln, rows)
            if row is None:
                if text or (ln.get("name") or "").strip() or (ln.get("code") or "").strip():
                    unmatched.append({"code": (ln.get("code") or "").strip(), "name": (ln.get("name") or "").strip(), "amount_text": text})
                continue
            if row["id"] in seen:                       # the same person twice on the paper: the first amount stays, to be checked
                changes.setdefault(row["id"], {})["unsure"] = True
                continue
            seen.add(row["id"])
            amount, clean = parse_written(text)
            if amount is None and i in odd and pairs.get(i):
                other = str(pairs[i].get("amount_text") or "").strip()
                if parse_written(other)[0] is not None:
                    text = other
                    amount, clean = parse_written(other)
            unsure = bool(ln.get("unsure")) or i in odd or not clean or (amount is not None and not may_draw(row, infos.get(row.get("employee_id"))))
            mine = (row.get("source") == "manual" and row.get("updated_by") not in SYSTEM_WHO and since is not None
                    and (_ts(row.get("updated_at")) or since) > since)
            if mine:
                have = float(row["amount"]) if row.get("amount") is not None else None
                changes[row["id"]] = {"read_text": text or None, "unsure": unsure or have != amount}
            else:
                changes[row["id"]] = {"amount": amount, "source": "scan", "read_text": text or None, "unsure": unsure}
    return list(changes.items()), unmatched


# --------------------------------------------------------------------------------------------- the database
def _sb():
    from app import supabase
    return supabase


def _guard(fn):
    """A missing table (schema_v112.sql not run) is said plainly."""
    def run(*a, **k):
        try:
            return fn(*a, **k)
        except _sb().SupabaseError as exc:
            if any(x in str(exc) for x in NO_TABLE) and ("advance_" in str(exc)):
                raise AdvanceNotReady(f"ต้องรัน {NEEDS} ใน Supabase ก่อน")
            raise
    run.__name__ = fn.__name__
    run.__doc__ = fn.__doc__
    return run


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


_ctx_cache: dict = {}
_ctx_lock = threading.Lock()
CTX_SECONDS = 60
FAILED = object()                                # a read that failed (told apart from "nothing there")


def forget() -> None:
    with _ctx_lock:
        _ctx_cache.clear()


def _load_people(month: str) -> dict:
    """The list of a month: employees, their pay rules (which form), their pay records (had a salary)."""
    sb = _sb()
    employees, rules, pays, closed = sb.parallel(
        lambda: sb.select_all("employees", {"select": "id,code,full_name,nickname,branch,position,status,start_date,end_date,pay_group", "order": "code.asc,id.asc"}),
        lambda: sb.select_all("employee_pay_rules", {"select": "employee_id,pay_group,commission_pct,bag_rate,route_until", "order": "employee_id.asc"}),
        lambda: sb.select_all("employee_pay_months", {"select": "employee_id,code,month", "month": f"lt.{month}", "order": "month.asc,id.asc"}),
        lambda: _closing_lines(month))
    rules_by = {r["employee_id"]: r for r in rules or []}
    return {"employees": employees, "rules": rules_by, "paid": paid_months(pays, closed, employees)}


def _closing_lines(month: str) -> list:
    sb = _sb()
    try:
        return sb.select_all("pay_closing_lines", {"select": "employee_id,code,month,held", "month": f"lt.{month}", "order": "month.asc,employee_id.asc"})
    except sb.SupabaseError as exc:                   # schema_v99 not run: nothing exported yet
        if any(x in str(exc) for x in NO_TABLE):
            return []
        raise


def _earned_all(month: str, today: date, people: list[dict], employees: list[dict], rules: dict, notes: Optional[dict] = None) -> dict:
    """{employee id: (earned, through, stop, first, reach, ends)} for everyone listed who is paid by us -- through: how far his days are
    in (never cut at his last day); stop: the last day looked at; reach: how far the source itself goes (the scans; his branch's
    ยอดขายรายวัน for a route driver); ends: his own last day when one is written (warning). Route drivers (either branch) from ยอดขายรายวัน,
    สระบุรี's other staff from เวลาทำงาน; แก่งคอย's other staff have no day data mid-month (no fingerprint scans there): no figure, no
    warning -- never a guess (owner, 8 Dec 2026). A source that cannot be read leaves its people without a figure (no warning). Before
    the pay month has started there is nothing to look at.
    notes (filled in when given): att = the ids judged by เวลาทำงาน, att_through = the date of the last real fingerprint scan of the pay
    month (None: no scan of it yet), att_known = that could be read -- what the page says when the warnings wait for the scans
    (form_note)."""
    from app import payroll
    start, _end = period_bounds(month)
    stop = warn_stop(month, today)
    if notes is not None:
        notes.update(att=set(), att_through=None, att_known=False)
    if stop < start:
        return {}
    sb = _sb()
    by_id = {e["id"]: e for e in employees}
    mine = [p for p in people if not p["hq"]]
    if not mine:
        return {}

    def route_rows():
        return sb.select_all("route_driver_days", {"select": "employee_id,day,qty,money,spare,money_parts", "day": f"gte.{start.isoformat()}",
                                                   "and": f"(day.lte.{stop.isoformat()})", "order": "day.asc,id.asc"})

    def att_month():
        from app import attendance
        return attendance._load_month(month)              # the attendance page's own month: the owner's decisions, the LINE reading

    def last_scan():
        # how far the uploaded scans really reach: the last punch of the pay month itself. Not the last day of _load_month -- a night
        # shift's scan late on the 25th (the last file) is a day of the 26th there, and the month looked one day in when no scan of it
        # was (owner, 8 Dec 2026: every row warned)
        got = sb.select("attendance_punches", {"select": "punched_at", "punched_at": f"gte.{start.isoformat()}T00:00:00",
                                               "order": "punched_at.desc", "limit": "1"})
        return _d(got[0]["punched_at"]) if got else None

    def rate_rows():
        return sb.select_all("employee_rates", {"select": "employee_id,daily_rate,effective_from", "order": "effective_from.asc,id.asc"})

    def safe(fn):
        def run():
            try:
                return fn()
            except Exception:                           # noqa: BLE001 -- a warning that cannot be worked out is simply not shown
                logger.exception("advances: earned so far (%s)", getattr(fn, "__name__", "?"))
                return None
        return run

    def scan_end():
        try:
            return last_scan()
        except Exception:                               # noqa: BLE001 -- not known how far they go: nobody judged by them, nothing said
            logger.exception("advances: how far the scans go")
            return FAILED

    route, att, scanned, rates = sb.parallel(safe(route_rows), safe(att_month), scan_end, safe(rate_rows))
    if att is None or scanned is FAILED:
        att = scanned = None                            # nothing to count from: nobody judged by เวลาทำงาน, and no line about the scans
    elif notes is not None:
        notes.update(att_through=scanned, att_known=True)
    if rates is None:
        return {}
    rate_by: dict = {}
    for r in rates:
        rate_by.setdefault(r["employee_id"], []).append(r)
    route_by: dict = {}
    through_of: dict = {}                               # {branch: the last day typed in ยอดขายรายวัน for any route driver of it}
    for r in route or []:
        route_by.setdefault(r["employee_id"], []).append(r)
        day = _d(r.get("day"))
        if day:
            b = (by_id.get(r["employee_id"]) or {}).get("branch")
            through_of[b] = max(day, through_of.get(b) or day)
    route_through = max(through_of.values(), default=None)
    att_by = {p["employee_id"]: p for p in (att or {}).get("people") or []}
    out = {}
    for p in mine:
        e = by_id.get(p["employee_id"]) or {}
        rule = rules.get(p["employee_id"])
        first = max(start, _d(e.get("start_date")) or start)
        last = min(stop, end_of(e) or stop)
        if first > last:
            continue
        if payroll.on_route({**e, "first": first}, rule):
            if route is None:
                continue
            mine_rows = route_by.get(p["employee_id"], [])
            # how far HIS days are typed in (ยอดขายรายวัน is typed truck by truck, days late): his last row; none of his yet = as far as
            # his branch's go (he has not driven since the others' days were typed) -- สระบุรี's and แก่งคอย's trucks are typed apart
            # (8 Dec 2026), so one branch's days say nothing of the other's; an unknown branch = anyone's, as before
            through = (max((_d(r["day"]) for r in mine_rows if _d(r.get("day"))), default=None)
                       or (through_of.get(e.get("branch")) if e.get("branch") else route_through))
            reach = max(filter(None, (through, through_of.get(e.get("branch")) if e.get("branch") else route_through)), default=None)
            got = earned_route(mine_rows, rate_by.get(p["employee_id"], []), rule, first, last)
        elif e.get("branch") != payroll.ATT_BRANCH:
            continue                                    # แก่งคอย: no fingerprint scans -- no warning, never a guess (owner, 8 Dec 2026)
        else:
            # เวลาทำงาน is the only day data of สระบุรี's other staff mid-month: when the scans uploaded do not reach his first day (no
            # file of this month yet) there is nothing to go on -- no warning. When they do and he has no day there, he has not come (0).
            if notes is not None:
                notes["att"].add(p["employee_id"])
            if att is None or not scanned or scanned < first:
                continue
            got, through = earned_attendance(att_by.get(p["employee_id"]), rate_by.get(p["employee_id"], []), first, last), scanned
            reach = scanned
        if got is not None:
            out[p["employee_id"]] = (got, through, last, first, reach, end_of(e))
    return out


def held_note(att_through: Optional[date], opens: date) -> Optional[str]:
    """The sheet's one line when the wage warnings of the people judged by เวลาทำงาน wait for the scans (owner, 8 Dec 2026): none of the
    pay month in yet, or fewer than MIN_COVER_DAYS days of it. None once they cover enough."""
    if att_through is None or att_through < opens:
        return NO_SCANS
    if not covers(att_through, opens):
        return FEW_SCANS.format(upto=dmy(att_through))
    return None


def form_note(ctx: dict, form: str) -> Optional[str]:
    """The held line (held_note) on a sheet that has someone judged by เวลาทำงาน; None on the others (แก่งคอย: no scans to wait for)."""
    held = ctx.get("held") or {}
    if not held.get("text"):
        return None
    return held["text"] if any(p["employee_id"] in held["ids"] for p in ctx["lists"].get(form) or []) else None


def context(month: str, today: date) -> dict:
    """{form: [person]} of the month with each person's live facts, {employee id: info}, and held (the warnings that wait for the scans:
    {text, ids}). Kept CTX_SECONDS (the page PATCHes often)."""
    key = (month, today.isoformat())
    with _ctx_lock:
        hit = _ctx_cache.get(key)
    if hit and time.time() < hit[0]:
        return hit[1]
    base = _load_people(month)
    lists = roster(base["employees"], base["rules"], month, base["paid"])
    everyone = [p for f in FORMS for p in lists[f]]
    notes: dict = {}
    earned = _earned_all(month, today, everyone, base["employees"], base["rules"], notes=notes)
    opens, _end = period_bounds(month)
    infos = {}
    for p in everyone:
        got = earned.get(p["employee_id"])
        # (earned, how far his days are in, the last day looked at, his first day, how far the source goes, his own last day): judged at
        # the advance day once the data covers MIN_COVER_DAYS days of the pay month; a leaver whose days are in to his last one on what
        # he has (warning). through goes in uncut: cut at his last day, a leaver of the first 6 days was never judged
        earned_, through, stop, first, reach, ends = (tuple(got) + (None,) * 6)[:6] if got else (None,) * 6
        warn, text = (warning(earned_, through, stop, first, advance_day(month) if first else None, opens=opens, ends=ends, reach=reach)
                      if got and not p["hq"] else (None, None))
        infos[p["employee_id"]] = {"eligible": p["eligible"], "reason": p["reason"], "leaving": p["leaving"], "warn": warn, "warn_text": text,
                                   "earned": got[0] if got and not p["hq"] else None}
    # the line about the scans: only when someone here is judged by them, and it is known how far they go (before the pay month opens
    # nobody is)
    held = {"text": held_note(notes.get("att_through"), opens) if notes.get("att") and notes.get("att_known") else None,
            "ids": notes.get("att") or set()}
    out = {"lists": lists, "infos": infos, "held": held}
    with _ctx_lock:
        if len(_ctx_cache) > 20:
            _ctx_cache.clear()
        _ctx_cache[key] = (time.time() + CTX_SECONDS, out)
    return out


def _sheet(sheet_id: int) -> dict:
    got = _sb().select("advance_sheets", {"select": "*", "id": f"eq.{int(sheet_id)}", "limit": "1"})
    if not got:
        raise AdvanceError("ไม่พบใบเบิกนี้")
    return got[0]


def _rows(sheet_id: int) -> list[dict]:
    return _sb().select_all("advance_rows", {"select": "*", "sheet_id": f"eq.{int(sheet_id)}", "order": "id.asc"})


def _month_sheets(month: str) -> dict:
    """{form: sheet} of a month, each of its own form's branch (FORM_BRANCH)."""
    got = _sb().select("advance_sheets", {"select": "*", "month": f"eq.{month}"})
    return {s["form"]: s for s in got or [] if FORM_BRANCH.get(s.get("form")) == s.get("branch")}


def _ensure_sheets(month: str) -> dict:
    """{form: sheet} of a month, made the first time it is opened (a second page opening it at the same moment is harmless). สระบุรี's
    two together; แก่งคอย's on its own, because advance_sheets.form refuses 'kk' until schema_v115.sql is run: then it is simply not
    there (month_view says what to run) and สระบุรี's sheets work as before."""
    sb = _sb()
    have = _month_sheets(month)
    missing = [f for f in FORMS if f not in have]
    if not missing:
        return have
    for branch in dict.fromkeys(FORM_BRANCH[f] for f in missing):
        mine = [f for f in missing if FORM_BRANCH[f] == branch]
        try:
            sb.insert("advance_sheets", [{"month": month, "branch": branch, "form": f} for f in mine], on_conflict="month,branch,form",
                      ignore_duplicates=True)
        except sb.SupabaseError as exc:
            if branch == BRANCH or CHECK_FAILED not in str(exc):
                raise
            logger.warning("advances: แก่งคอย's sheet waits for %s (%s)", NEEDS_KK, str(exc)[:200])
    return _month_sheets(month)


def not_ready(form: str, month: str) -> dict:
    """The SHEET of a form whose sheet could not be made (แก่งคอย before schema_v115.sql): no rows, and what to run."""
    return {"id": None, "form": form, "month": month, "label": label(month), "title": TITLES[form], "tab": TABS[form], "branch": FORM_BRANCH[form],
            "as_is": form in AS_IS, "status": "draft", "warn_note": None, "confirmed_by": None, "confirmed_at": None, "count": 0, "total": 0.0,
            "scans": [], "read": None, "rows": [], "missing": KK_NOT_READY}


def _public(sheet: dict, rows: list[dict], ctx: dict, owner: bool) -> dict:
    return public_sheet(sheet, rows, form_infos(ctx, sheet["form"]), owner, form_note(ctx, sheet["form"]))


def _sync(sheet: dict, people: list[dict]) -> list[dict]:
    """A draft sheet follows the list: new people added, gone people without an amount dropped, names kept up to date."""
    sb = _sb()
    rows = _rows(sheet["id"])
    if sheet.get("status") != "draft":
        return rows
    add, drop, change = sync_plan(rows, people, sheet["form"], sheet["month"])
    if not (add or drop or change):
        return rows
    if add:
        sb.insert("advance_rows", [{**r, "sheet_id": sheet["id"]} for r in add], on_conflict="sheet_id,employee_id", ignore_duplicates=True)
    if drop:
        sb.delete("advance_rows", {"id": f"in.({','.join(str(i) for i in drop)})", "amount": "is.null"})
    for rid, diff in change:
        sb.update("advance_rows", {"id": f"eq.{rid}"}, diff)
    return _rows(sheet["id"])


@_guard
def month_view(month: str, today: date, owner: bool) -> dict:
    """GET /api/advances: the month's sheets -- สระบุรี's two, แก่งคอย's one -- made on first look, each with its rows and their live
    facts. A sheet that cannot be made yet (แก่งคอย before schema_v115.sql) comes as not_ready."""
    month = check_month(month, today)
    ctx = context(month, today)
    sheets = _ensure_sheets(month)
    forms = {}
    for f in FORMS:
        if f not in sheets:
            if f == "kk":
                forms[f] = not_ready(f, month)
                continue
            raise AdvanceError("สร้างใบเบิกไม่สำเร็จ — ลองใหม่")
        rows = _sync(sheets[f], ctx["lists"][f])
        forms[f] = _public(sheets[f], rows, ctx, owner)
    return {**month_frame(month, today), "owner": owner, "forms": forms}


@_guard
def sheet_view(sheet_id: int, today: date, owner: bool) -> dict:
    sheet = _sheet(sheet_id)
    return _public(sheet, _rows(sheet_id), context(sheet["month"], today), owner)


def _row(row_id: int) -> dict:
    got = _sb().select("advance_rows", {"select": "*", "id": f"eq.{int(row_id)}", "limit": "1"})
    if not got:
        raise AdvanceError("ไม่พบแถวนี้")
    return got[0]


CONFIRMED = "ใบนี้ยืนยันแล้ว — แก้ไม่ได้ (เจ้าของกด “แก้ไขอีกครั้ง” ได้)"


def row_changes(row: dict, info: Optional[dict], body: dict, owner: bool) -> dict:
    """PATCH body -> the columns to write (pure). Refused: allowed from anyone but the owner, an amount for someone who may not draw (and
    is not allowed), an amount out of range, unsure set back to true, taking the permission away while an amount is on the row."""
    values: dict = {}
    if "allowed" in body:
        if not owner:
            raise AdvanceDenied("อนุญาตให้เบิกได้เฉพาะเจ้าของ")
        values["allowed"] = bool(body["allowed"])
    if "amount" in body:
        values["amount"] = check_amount(body["amount"])
        values["source"] = "manual"
        values["unsure"] = False                    # she typed it while looking at the scan: that is her check
    if "unsure" in body:
        if body["unsure"] not in (False, None, 0, "false"):
            raise AdvanceError("ทำเครื่องหมายอ่านไม่ชัดเองไม่ได้")
        if "amount" not in values:                  # ถูกแล้ว on the amount as read: it must be one that could have been typed
            try:
                check_amount(row.get("amount"))
            except AdvanceError as exc:
                raise AdvanceError(f"ยอดนี้ใช้ไม่ได้ ({exc}) — แก้ยอดก่อน")
        values["unsure"] = False
    if "paper_ok" in body:                          # ได้รับจริง: this amount stands although the drop box's paper says another (schema_v148)
        if not owner:
            raise AdvanceDenied("ยืนยันยอดที่ไม่ตรงกับใบเบิกได้เฉพาะเจ้าของ")
        ok = body["paper_ok"]
        if ok is None:
            values["paper_ok"] = None
        else:
            seen = [ok.get(k) if isinstance(ok, dict) else None for k in ("amount", "paper")]
            if any(isinstance(x, bool) or not isinstance(x, (int, float)) or not 0 <= x <= 1_000_000 for x in seen):
                raise AdvanceError("ยอดที่ยืนยันไม่ถูกต้อง")
            if abs(seen[0] - float(row.get("amount") or 0)) > 0.005:
                raise AdvanceError("ยอดเบิกเปลี่ยนไปแล้ว — โหลดหน้าใหม่ก่อนยืนยัน")
            values["paper_ok"] = {"amount": seen[0], "paper": seen[1]}
    if "note" in body:
        values["note"] = (str(body["note"] or "").strip()[:200]) or None
    if not values:
        raise AdvanceError("ไม่มีอะไรเปลี่ยน")
    allowed = values.get("allowed", bool(row.get("allowed")))
    amount = values["amount"] if "amount" in values else (float(row["amount"]) if row.get("amount") is not None else None)
    eligible = bool((info or {}).get("eligible"))
    if amount is not None and not eligible and not allowed and ("amount" in values or "allowed" in values):
        if "amount" in values:
            raise AdvanceError(f"ยังเบิกไม่ได้: {(info or {}).get('reason') or GONE}")
        raise AdvanceError("ลบยอดเบิกของคนนี้ก่อน แล้วค่อยยกเลิกการอนุญาต")
    return values


def tick_word(sheet: dict, row: dict, info: Optional[dict], values: dict, owner: bool) -> Optional[dict]:
    """The owner's อนุญาต on someone who may not draw yet is also his word that the typed amount was paid (owner, 29 Dec 2026: "when I tick
    เจ้าของอนุญาตให้เบิก you clear it for me"): the tick on an amount, or the amount he types on a ticked row, settles a difference with the
    drop box's paper like ได้รับจริง (paper_ok). {} = take an earlier word back (the tick is gone); None = nothing to say: not him, someone who
    may draw anyway (ได้รับจริง on the pay page is for those), no amount, no paper, the same figure on it. Only on his own change now -- a
    tick made before says nothing."""
    if not owner or "paper_ok" in values or not ({"allowed", "amount"} & set(values)):
        return None
    if not values.get("allowed", bool(row.get("allowed"))):
        return {} if row.get("paper_ok") else None
    amount = values["amount"] if "amount" in values else row.get("amount")
    if (info or {}).get("eligible") or not amount:
        return None
    try:
        from app import payroll
        paper = payroll.paper_says(sheet["month"], row["employee_id"])
    except Exception:                                   # noqa: BLE001 -- the change itself is saved; the pay page then still asks
        logger.exception("advances: the paper's figure for row %s", row.get("id"))
        return None
    return {"amount": float(amount), "paper": paper} if paper is not None and abs(paper - float(amount)) > 0.005 else None


@_guard
def update_row(row_id: int, body: dict, who: str, today: date, owner: bool) -> dict:
    """PATCH /api/advances/rows/{id}: one change, saved at once. A sheet confirmed while the change was on its way gets the row back as
    it was (best effort: confirm read the rows a moment before -- what it confirmed is what stays)."""
    sb = _sb()
    row = _row(row_id)
    sheet = _sheet(row["sheet_id"])
    word = set(body or {}) == {"paper_ok"}              # his word about the paper changes no figure: a confirmed sheet takes it too
    if sheet.get("status") == "confirmed" and not word:
        raise AdvanceError(CONFIRMED)
    info = form_infos(context(sheet["month"], today), sheet["form"]).get(row.get("employee_id"))
    values = row_changes(row, info, body or {}, owner)
    tick = tick_word(sheet, row, info, values, owner)
    if tick is not None:
        values["paper_ok"] = tick or None
    if values.get("paper_ok"):
        values["paper_ok"].update({"by": who, "on": today.isoformat()})
    values.update({"updated_by": who, "updated_at": _now()})
    try:
        got = sb.update("advance_rows", {"id": f"eq.{int(row_id)}"}, values)
    except sb.SupabaseError as exc:
        if "paper_ok" in values and "paper_ok" in str(exc):
            if word is False:                           # only the tick's extra word: her change itself is saved without it
                values.pop("paper_ok")
                got = sb.update("advance_rows", {"id": f"eq.{int(row_id)}"}, values)
            else:
                raise AdvanceError("ฐานข้อมูลยังไม่มีช่อง ได้รับจริง — ต้องรัน schema_v148.sql ก่อน")
        else:
            raise
    if not got:
        raise AdvanceError("ไม่พบแถวนี้")
    if not word and _sheet(row["sheet_id"]).get("status") == "confirmed":
        try:
            sb.update("advance_rows", {"id": f"eq.{int(row_id)}"}, {k: row.get(k) for k in values})
        except Exception:                               # noqa: BLE001 -- the refusal below is said either way
            logger.exception("advances: putting row %s back after the sheet was confirmed", row_id)
        raise AdvanceError(CONFIRMED)
    _pay_page_forget()                                  # the drivers' and แก่งคอย's sheets count as they stand: the pay page follows her at once
    return public_row(got[0], info, owner)


def _amount_ok(v) -> bool:
    try:
        check_amount(v)
        return True
    except AdvanceError:
        return False


def confirm_problems(sheet: dict, rows: list[dict], infos: dict, unread_ok: bool = False) -> Optional[str]:
    """Why the sheet cannot be confirmed yet (pure), or None. infos = the people of THIS sheet's form (form_infos). Every unsure row
    blocks -- a blank one too (the reads may have disagreed on it) -- until ถูกแล้ว or an amount is typed; an amount that could not
    have been typed (over 50,000, satang) blocks; so does an amount on the row of someone no longer on this sheet's list.
    Scan pages no read got through block too: the people on them would be confirmed as "not drawn" and nothing taken from their pay
    (7 Dec 2026). unread_ok = she said she typed those pages' amounts herself (a page that will never read, e.g. a bad photo)."""
    if sheet.get("status") == "confirmed":
        return "ใบนี้ยืนยันแล้ว"
    if (read_state(sheet.get("read")) or {}).get("state") == "reading":
        return "กำลังอ่านสแกนอยู่ — รอให้อ่านเสร็จก่อนยืนยัน"
    unread = retry_pages(sheet)
    if unread and not unread_ok:
        return (f"ยังมีสแกน {len(unread)} หน้าที่อ่านไม่ได้ (หน้า {', '.join(str(n) for n in unread)}) — กด “อ่านใหม่” "
                "หรือพิมพ์ยอดของหน้านั้นเองแล้วยืนยันอีกครั้ง")
    open_ = [r for r in rows if r.get("unsure")]
    if open_:
        return f"ยังมี {len(open_)} แถวที่อ่านไม่ชัด — ตรวจกับสแกนแล้วกด “ถูกแล้ว” หรือแก้ยอด ก่อนยืนยัน"
    wrong = [r for r in rows if r.get("amount") is not None and not _amount_ok(r["amount"])]
    if wrong:
        return f"ยังมี {len(wrong)} แถวที่ยอดใช้ไม่ได้ (เกิน {MAX_AMOUNT:,} บาท หรือมีสตางค์) — แก้ยอดก่อนยืนยัน"
    gone = [r for r in rows if r.get("amount") is not None and r.get("employee_id") not in infos]
    if gone:
        return f"ยังมี {len(gone)} คนที่ไม่อยู่ในรายชื่อของใบนี้แล้วแต่มียอด — ล้างยอดก่อนยืนยัน"
    barred = [r for r in rows if r.get("amount") is not None and not may_draw(r, infos.get(r.get("employee_id")))]
    if barred:
        return f"ยังมี {len(barred)} คนที่ยังเบิกไม่ได้แต่มียอด — ลบยอด หรือให้เจ้าของอนุญาต ก่อนยืนยัน"
    return None


@_guard
def confirm(sheet_id: int, who: str, today: date, owner: bool, unread_ok: bool = False) -> dict:
    sheet = _sheet(sheet_id)
    if sheet.get("form") == "drv":                      # the drivers' sheet counts as it stands (owner, 7 Dec 2026: "they dont have to confirm")
        raise AdvanceError("ใบคนขับไม่ต้องยืนยัน — ใช้คิดเงินเดือนตามที่ติ๊กไว้ แก้ได้จนถึงสิ้นเดือน")
    if sheet.get("form") == "kk":                       # so does แก่งคอย's (owner, 8 Dec 2026: like the drivers')
        raise AdvanceError("ใบแก่งคอยไม่ต้องยืนยัน — ใช้คิดเงินเดือนตามที่ติ๊กไว้ แก้ได้จนถึงสิ้นเดือน")
    rows = _rows(sheet_id)
    ctx = context(sheet["month"], today)
    infos = form_infos(ctx, sheet["form"])
    why = confirm_problems(sheet, rows, infos, unread_ok)
    if why:
        raise AdvanceError(why)
    got = _sb().update("advance_sheets", {"id": f"eq.{int(sheet_id)}", "status": "eq.draft"},
                       {"status": "confirmed", "confirmed_by": who, "confirmed_at": _now(), "updated_at": _now()})
    if got:
        _pay_page_forget()
    return public_sheet(got[0] if got else _sheet(sheet_id), rows, infos, owner, form_note(ctx, sheet["form"]))


def _pay_page_forget() -> None:
    """The pay page keeps its answers a while (payroll.forget): a sheet confirmed or reopened changes its เบิกล่วงหน้า at once."""
    from app import payroll                             # (late: payroll is big, and reads this module's tables itself)
    payroll.forget()


@_guard
def reopen(sheet_id: int, today: date, owner: bool) -> dict:
    """แก้ไขอีกครั้ง: the owner only (checked by the endpoint). The pay page goes back to the drop box's lists until it is confirmed again."""
    if not owner:
        raise AdvanceDenied("เฉพาะเจ้าของ")
    sheet = _sheet(sheet_id)
    got = _sb().update("advance_sheets", {"id": f"eq.{int(sheet_id)}"}, {"status": "draft", "confirmed_by": None, "confirmed_at": None, "updated_at": _now()})
    if got:
        _pay_page_forget()
    return _public(got[0] if got else sheet, _rows(sheet_id), context(sheet["month"], today), owner)


@_guard
def form_file(sheet_id: int, filled: bool, today: date) -> tuple[bytes, str]:
    """The printable paper (app/advances_xlsx.py) and its file name. Never with a wage figure in it (owner=False)."""
    from app import advances_xlsx
    sheet = sheet_view(sheet_id, today, owner=False)
    return advances_xlsx.to_xlsx(sheet, filled), f"เบิกกลางเดือน {FILE_TABS[sheet['form']]} {sheet['label']}.xlsx"


# --------------------------------------------------------------------------------------------- the scan
# Any number of files and pages (owner, 25 Dec 2026: photos are never limited). The page sends a big drop UPLOAD_PART files at a time:
# every part but the last is only stored (hold) and the last one starts ONE read of them all, so no upload is huge and no part waits
# for the read of the one before.
UPLOAD_PART = 10
MAX_PAGES = 30                                   # pages of one อ่านใหม่ (each page is read twice); also what READ_STALE_SECONDS allows for


def _pages_of(name: str, raw: bytes) -> list[bytes]:
    """A file -> its page images (JPEG). A PDF is known by its bytes, whatever its name, and split page by page (cash_fuel.pdf_pages);
    anything else is opened as a picture (customers.shrink: at most 2000 px) -- a photo with no or an odd extension is fine when it
    opens. What cannot be opened (a spreadsheet, HEIC without a decoder) is refused."""
    from app import cash_fuel, customers
    if b"%PDF-" in raw[:1024]:
        try:
            return cash_fuel.pdf_pages(raw)
        except cash_fuel.CashFuelError as exc:
            raise AdvanceError(f"{name}: {exc}")
        except Exception:                               # noqa: BLE001
            raise AdvanceError(f"{name}: เปิด PDF นี้ไม่ได้")
    try:
        data, _m, _e = customers.shrink(raw, "image")
    except Exception:                                   # noqa: BLE001 -- not a picture PIL can open
        raise AdvanceError(f"{name}: เปิดไฟล์นี้ไม่ได้ — รับเฉพาะรูป (JPG, PNG, WEBP) หรือ PDF")
    return [data]


def _lock_read(sheet: dict, who: str, todo: int = 0) -> dict:
    """Marks the sheet "reading" in ONE conditional write -- only if nothing changed the sheet since it was loaded here (its updated_at) --
    so two uploads, or an upload and อ่านใหม่, pressed at the same moment cannot both start a read. Done before any file is stored. The
    read written is returned: its "at" is the token of this read (run_read writes nothing once a newer read has begun). todo = how
    many pages this read has (read_state: how long it may take before it is taken for dead)."""
    now = _now()
    prev = sheet.get("read") or {}
    read = {"state": "reading", "error": None, "at": now, "first_at": prev.get("first_at") or now, "pages": prev.get("pages") or [],
            "unmatched": prev.get("unmatched") or [], "by": who, "todo": int(todo)}
    match = {"id": f"eq.{int(sheet['id'])}", "updated_at": f"eq.{sheet['updated_at']}" if sheet.get("updated_at") else "is.null"}
    if not _sb().update("advance_sheets", match, {"read": read, "updated_at": now}):
        _readable(_sheet(sheet["id"]))                 # confirmed, or a read started, meanwhile: said as such
        raise AdvanceError("ใบนี้เพิ่งเปลี่ยน — ลองอีกครั้ง")
    return read


def _start_read(sheet_id: int, ns: list[int], token: str, start_thread: bool) -> None:
    if start_thread:
        threading.Thread(target=run_read, args=(int(sheet_id), ns, None, token), name=f"advance-read-{sheet_id}", daemon=True).start()


def _readable(sheet: dict) -> None:
    if sheet.get("status") == "confirmed":
        raise AdvanceError(CONFIRMED)
    if (read_state(sheet.get("read")) or {}).get("state") == "reading":
        raise AdvanceError("กำลังอ่านสแกนชุดก่อนอยู่ — รอให้เสร็จก่อน")


def _hold(sheet: dict, scans: list[dict], new: list) -> dict:
    """One part of a big drop that is not the last (add_scan hold): its pages stored and its files put on the sheet marked "held" --
    no read starts, the sheet is not marked reading. Written only if nothing changed the sheet since it was loaded (as _lock_read)."""
    sb = _sb()
    for old, name, h, pages in new:
        path = f"advances/{int(sheet['id'])}/{h[:24]}"
        for i, data in enumerate(pages, start=1):
            sb.storage_upload(f"{path}/{i}.jpg", data, "image/jpeg", upsert=True, bucket=sb.PRIVATE_BUCKET)
        entry = {"path": path, "name": (name or "scan")[:120], "sha256": h, "pages": len(pages), "held": True}
        if old is None:
            scans.append(entry)
        else:
            scans[old] = entry
    match = {"id": f"eq.{int(sheet['id'])}", "updated_at": f"eq.{sheet['updated_at']}" if sheet.get("updated_at") else "is.null"}
    if not sb.update("advance_sheets", match, {"scans": scans, "updated_at": _now()}):
        _readable(_sheet(sheet["id"]))
        raise AdvanceError("ใบนี้เพิ่งเปลี่ยน — ลองอีกครั้ง")
    return {"held": sum(len(x[3]) for x in new)}


@_guard
def add_scan(sheet_id: int, files: list[tuple[str, bytes]], who: str, start_thread: bool = True, hold: bool = False) -> dict:
    """POST /api/advances/{id}/scan: the scan's files stored (private bucket), their pages read in the background. Any number of files
    and pages. Refused: a confirmed sheet, a read still running, a file already on the sheet (by its sha256) that a read got through --
    the same file whose read failed on every page is taken again, in its own place (same page numbers).
    hold = a part of a big drop that is not its last: stored only (_hold). The next upload without hold reads its own files AND every
    held page no read got through, in one read."""
    sb = _sb()
    sheet = _sheet(sheet_id)
    _readable(sheet)
    if not files:
        raise AdvanceError("ยังไม่ได้เลือกไฟล์")
    scans = list(sheet.get("scans") or [])
    spans = file_pages(scans)
    done = read_ok(sheet.get("read"))
    at = {s.get("sha256"): i for i, s in enumerate(scans)}
    seen: set = set()
    new = []                                            # (index of the entry it replaces or None, name, sha256, pages)
    for name, raw in files:
        h = hashlib.sha256(raw).hexdigest()
        if h in seen:
            raise AdvanceError(f"{name}: เลือกไฟล์เดียวกันมาสองครั้ง")
        seen.add(h)
        old = at.get(h)
        if old is not None and any(n in done for n in spans[old]):
            raise AdvanceError(f"{name}: อัปโหลดไฟล์นี้ไปแล้ว — ไม่อ่านซ้ำ")
        pages = _pages_of(name, raw)
        if old is not None and len(pages) != len(spans[old]):
            raise AdvanceError(f"{name}: จำนวนหน้าไม่เท่าเดิม — กด “อ่านใหม่” แทน")
        new.append((old, name, h, pages))
    if hold:
        return _hold(sheet, scans, new)
    # the parts of this drop stored before (held): their pages no read got through join this read, and they are held no more
    again = {i for i, _n, _h, _p in new if i is not None}
    waiting = [n for i, sc in enumerate(scans) if sc.get("held") and i not in again for n in spans[i] if n not in done]
    scans = [{k: v for k, v in sc.items() if k != "held"} for sc in scans]
    read = _lock_read(sheet, who, sum(len(x[3]) for x in new) + len(waiting))
    touched = []
    try:
        for old, name, h, pages in new:
            path = f"advances/{int(sheet_id)}/{h[:24]}"
            for i, data in enumerate(pages, start=1):
                sb.storage_upload(f"{path}/{i}.jpg", data, "image/jpeg", upsert=True, bucket=sb.PRIVATE_BUCKET)
            entry = {"path": path, "name": (name or "scan")[:120], "sha256": h, "pages": len(pages)}
            if old is None:
                scans.append(entry)
                touched.append(len(scans) - 1)
            else:
                scans[old] = entry
                touched.append(old)
        sb.update("advance_sheets", {"id": f"eq.{int(sheet_id)}"}, {"scans": scans, "read": read, "updated_at": read["at"]})
    except Exception:
        try:                                            # the read never began: the sheet goes back to its last read
            sb.update("advance_sheets", {"id": f"eq.{int(sheet_id)}", "updated_at": f"eq.{read['at']}"}, {"read": sheet.get("read"), "updated_at": _now()})
        except Exception:                               # noqa: BLE001 -- shown as a read that died, after READ_STALE_SECONDS
            logger.exception("advances: putting back the read of sheet %s", sheet_id)
        raise
    spans = file_pages(scans)
    ns = sorted({n for i in touched for n in spans[i]} | set(waiting))      # a file taken again keeps its place: the numbers hold
    _start_read(sheet_id, ns, read["at"], start_thread)
    return {"read": {"state": "reading"}, "pages": len(ns)}


@_guard
def reread(sheet_id: int, who: str, start_thread: bool = True) -> dict:
    """POST /api/advances/{id}/reread (อ่านใหม่): the pages of the scan no read got through -- failed, or the read died with the server --
    read again. The files are already stored; nothing is uploaded."""
    sheet = _sheet(sheet_id)
    _readable(sheet)
    ns = retry_pages(sheet)[:MAX_PAGES]                # MAX_PAGES at a time; any further pages: the next อ่านใหม่
    if not ns:
        raise AdvanceError("ไม่มีหน้าที่ต้องอ่านใหม่")
    read = _lock_read(sheet, who, len(ns))
    _start_read(sheet_id, ns, read["at"], start_thread)
    return {"read": {"state": "reading"}, "pages": len(ns)}


def run_read(sheet_id: int, ns: list[int], today: Optional[date] = None, token: Optional[str] = None) -> None:
    """The background read of some pages: each read twice, then applied to the rows (apply_read). Any failure is written on the sheet.
    token = the "at" of the read this thread belongs to: when the sheet is no draft any more, or a newer read has begun (อ่านใหม่ after
    this one was taken for dead), nothing is written. None (tests): not checked."""
    sb = _sb()

    def mine(sheet: dict) -> bool:
        return sheet.get("status") == "draft" and (token is None or (sheet.get("read") or {}).get("at") == token)
    try:
        sheet = _sheet(sheet_id)
        pages = {p["n"]: p for p in scan_pages(sheet.get("scans") or [])}

        def one(n):
            try:
                data = sb.storage_download(pages[n]["path"], bucket=sb.PRIVATE_BUCKET)
                return {"n": n, **read_twice(data, "image/jpeg")}
            except Exception as exc:                    # noqa: BLE001 -- one page that fails does not sink the others
                return {"n": n, "rows": [], "second": [], "error": str(exc)[:300]}

        with ThreadPoolExecutor(max_workers=4) as pool:
            got = list(pool.map(one, ns))
        sheet = _sheet(sheet_id)                        # as it is now, just before anything is written
        if not mine(sheet):
            logger.warning("advances: the read of sheet %s is dropped (confirmed, or a newer read began)", sheet_id)
            return
        read = dict(sheet.get("read") or {})
        rows = _rows(sheet_id)
        from app import mgr
        infos = form_infos(context(sheet["month"], today or mgr.today_th()), sheet["form"])
        changes, _unmatched = apply_read(rows, [p for p in got if not p.get("error")], read.get("first_at") or read.get("at"), infos)
        was = {r["id"]: r.get("updated_at") for r in rows}
        for rid, values in changes:
            match = {"id": f"eq.{rid}"}
            if "amount" in values:
                # the read's own row: stamped as the read's, and only if she has not changed it since it was loaded above
                values = {**values, "updated_by": SYSTEM_WHO[1], "updated_at": _now()}
                if was.get(rid):
                    match["updated_at"] = f"eq.{was[rid]}"
            # else her row (apply_read): read_text and unsure only -- never her amount, source, updated_by / updated_at, so the next
            # read still sees it as hers
            sb.update("advance_rows", match, values)
        all_pages = [p for p in read.get("pages") or [] if p.get("n") not in ns] + got
        _c, unmatched = apply_read(_rows(sheet_id), [p for p in all_pages if not p.get("error")], None, infos)
        errors = [f"หน้า {p['n']}: {p['error']}" for p in got if p.get("error")]
        read.update({"state": "error" if errors and len(errors) == len(got) else "done", "error": " · ".join(errors) or None,
                     "pages": sorted(all_pages, key=lambda p: p["n"]), "unmatched": unmatched, "done_at": _now()})
        sb.update("advance_sheets", {"id": f"eq.{int(sheet_id)}"}, {"read": read, "updated_at": _now()})
    except Exception as exc:                            # noqa: BLE001 -- said on the sheet, never lost in a thread
        logger.exception("advances: reading sheet %s", sheet_id)
        try:
            sheet = _sheet(sheet_id)
            if mine(sheet):
                cur = dict(sheet.get("read") or {})
                cur.update({"state": "error", "error": f"อ่านสแกนไม่สำเร็จ ({str(exc)[:200]})", "done_at": _now()})
                sb.update("advance_sheets", {"id": f"eq.{int(sheet_id)}"}, {"read": cur, "updated_at": _now()})
        except Exception:                               # noqa: BLE001
            logger.exception("advances: could not record the read error of sheet %s", sheet_id)


@_guard
def scan_image(sheet_id: int, n: int) -> bytes:
    sb = _sb()
    pages = {p["n"]: p for p in scan_pages(_sheet(sheet_id).get("scans") or [])}
    if int(n) not in pages:
        raise AdvanceError("ไม่พบหน้านี้")
    return sb.storage_download(pages[int(n)]["path"], bucket=sb.PRIVATE_BUCKET)


# --------------------------------------------------------------------------------------------- for the pay page
def confirmed_amounts(month: str, branch: str, form: str) -> Optional[dict]:
    """{str(employee id): amount or None (on the sheet, not drawing)} of the CONFIRMED sheet of (month, branch, form). None when there is
    no confirmed sheet (or schema_v112.sql has not been run). Not what the pay page reads (app/payroll.py advance_sheets reads the
    tables itself, and also counts the drivers' sheet unconfirmed): kept for a confirmed FOH sheet's figures elsewhere. Other database
    errors are raised."""
    sb = _sb()
    try:
        got = sb.select("advance_sheets", {"select": "id", "month": f"eq.{month}", "branch": f"eq.{branch}", "form": f"eq.{form}",
                                           "status": "eq.confirmed", "limit": "1"})
        if not got:
            return None
        rows = sb.select_all("advance_rows", {"select": "employee_id,amount", "sheet_id": f"eq.{got[0]['id']}", "order": "id.asc"})
    except sb.SupabaseError as exc:
        if any(x in str(exc) for x in NO_TABLE):
            return None
        raise
    return {str(r["employee_id"]): (float(r["amount"]) if r.get("amount") is not None else None) for r in rows if r.get("employee_id")}
