"""
ใบลงเวลา: the paper time slips of ผลิต สระบุรี, read at month end and checked by the bookkeeper (owner, 7 Dec 2026). เด็กรถ of สระบุรี
get the same slip from the pay month of January 2027 (owner, 25 Dec 2026): POSITIONS.

The paper (ใบลงเวลา_ผลิต_สระบุรี): A4 with two slips side by side, which the workers CUT apart before filling them in. Each slip: รหัสพนักงาน
and ชื่อ (printed), รอบวันที่ 26 เดือน __ ถึงวันที่ 25 เดือน __ พ.ศ. __, 31 rows (26..31 then 1..25) of วันที่ | กลางวัน เข้า ออก |
กลางคืน เข้า ออก | OT (whole hours) | หมายเหตุ, a รวม row, and a สรุป box the bookkeeper fills (จำนวนวันทำงาน, รวมชั่วโมง OT, หมายเหตุ).
Older prints head the two pairs "กะที่ 1 / กะที่ 2 (ต่อกะ)", where the second pair is a continued second shift (ควบกะ), not a night:
the variant is read from the headers. Many workers are from Myanmar: remarks come in Thai, Burmese or English, digits may be Myanmar.

* SCANS ARE PRIMARY (owner, 7 Dec 2026): the slip never changes pay by itself. This module only reads and stores; what the slips mean
  for a day is app/timeslip_check.py's (pure), and a decision is still the owner's, written to attendance_reviews.
* Reading (the critic's fixes, 7 Dec 2026): slips come back cut apart, photographed or scanned loose, 1..N to an image. Pass 1 finds
  every slip on the image (a box and its printed code); each is cropped from the FULL-SIZE upload (never the 2000 px copy) and read
  twice, differently: read A in two overlapping parts (header + rows 26..9, rows 10..25 + the สรุป box) at the most pixels the model
  takes, read B the whole slip at once, column by column. When nothing is found the whole image is read (both ways).
* A cell is sure only when both reads give the same value, neither marks it unsure or crossed out, and it passes the checks here
  (a real time, 4-16 hours a shift, OT whole hours 0-12, a day that exists in the period). Anything else is for the bookkeeper to
  fix against the photo; her value wins over both reads and survives a re-read. A bad photo is "not read", never "did not work".
* Who is it: the printed code (FR024 -> SB-FR024), cross-checked with the printed name; a written code that differs from the printed
  one, a code and name of two people, an unknown code or someone gone: she picks. A name alone is a suggestion. SB-KK / SB-PD slips are
  held ("ใบนี้ไม่ใช่ ผลิต สระบุรี"). One person twice: the same slip is a twin (kept once), a new photo sent for a "ถ่ายใหม่" replaces
  the old (her fixes kept), two good slips that differ are a clash she settles.
* Until she presses ตรวจใบลงเวลาครบ (or checks a slip) nothing of a slip leaves this module: slips_for() gives the CHECKED slips only.

Tables: timeslip_sheets / timeslip_slips (schema_v113.sql). The rules are pure functions (tests/test_timeslip.py); the model call
(_ask) and the loaders below them go through app/extraction.py and app/supabase.py, and are replaced in the tests.
"""
import hashlib
import json
import logging
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timezone
from io import BytesIO
from typing import Optional

from app import employees as _emp
from app.accounting import period_bounds, period_of

logger = logging.getLogger("vehicle_tracker.timeslip")

NEEDS = "schema_v113.sql"
BRANCH = "สระบุรี"
FORM = "prod"
POSITION = "ผลิต"                                  # the slip is printed for the active ผลิต staff of สระบุรี (the roll call's base)
FIRST_MONTH = "2026-12"                            # slips were handed out 07/12/2026 (owner): no sheets for earlier pay months
# Who gets a slip, in the order they are printed, and the first pay month each position is on the list. เด็กรถ: owner, 25 Dec 2026
# ("เด็กรถ too") -- from the round that opens on 26/12/2026, never December 2026: its slips were printed for ผลิต only, and the roll call
# would call every helper's slip missing.
POSITIONS = {POSITION: FIRST_MONTH, "เด็กรถ": "2027-01"}
HANDED_OUT = date(2026, 12, 7)                     # rows dated before this are the pilot's, written from memory: information only
READ_STALE_SECONDS = 30 * 60                       # a read with no page done for this long died with the server: shown as an error
# Any number of files and pages (owner, 25 Dec 2026: photos are never limited). The page sends a big drop UPLOAD_PART files at a time:
# every part but the last is only stored (hold), the last one starts ONE read of them all (as app/advances.py).
UPLOAD_PART = 10
MAX_PAGES = 30                                     # pages of one อ่านใหม่
STORE_SIDE = 3600                                  # the page kept in the bucket: full size, up to this long edge (300 dpi A4 = 3508)
MAX_SIDE = 2576                                    # the most the model takes on the long edge (Opus 4.7+, claude-api docs) ...
MAX_PIXELS = 3_700_000                             # ... and in all (3.75 MP): anything bigger is shrunk by the API anyway
MARGIN = 0.04                                      # a found slip is cropped this much wider on every side (its box is approximate)
TOP_PART, BOTTOM_PART = (0.0, 0.62), (0.40, 1.0)   # read A's two parts of a slip, top to bottom, overlapping
DAY_ORDER = list(range(26, 32)) + list(range(1, 26))
TOP_DAYS = set(range(26, 32)) | set(range(1, 10))  # the rows read A takes from the top part; the rest from the bottom part
TIME_FIELDS = ("d_in", "d_out", "n_in", "n_out")
FIELDS = TIME_FIELDS + ("ot", "remark")
SUM_FIELDS = ("total_days", "total_ot_row", "total_ot_box")
VARIANTS = ("day_night", "shift12")
REMARK_CLASSES = ("none", "leave_sick", "leave_personal", "leave", "absent", "off", "forgot_scan", "machine_fault", "double_shift",
                  "swap_shift", "late", "left_early", "truck", "other")
# A shift that starts and ends at the same time (8 pm written as 08:00 beside an 08:00 start: SB-KK030, 17-19 Dec 2026; owner: "I
# thought we do 24 hr base ... just block it its a bad mistake for the bk to make"): cannot be saved or confirmed, holds the check.
SAME_TIME = "เข้าและออกเป็นเวลาเดียวกันไม่ได้ — เวลาเป็นแบบ 24 ชม. (2 ทุ่ม = 20:00)"
MIN_SHIFT, MAX_SHIFT = 4 * 60, 16 * 60             # a shift written outside 4-16 hours is read wrong, or written wrong: checked
MAX_OT = 12
RETAKE_SHARE = 0.25                                # the two reads disagree on more than this share of a slip's cells: ถ่ายใหม่
UNIFORM_ROWS = 6                                   # this many written rows all the same to the minute: the slip is flagged
SYSTEM_WHO = ("ระบบ", "อ่านจากรูป")
NO_TABLE = ("PGRST205", "42P01", "HTTP 404")
TH_MONTHS = ["", "มกราคม", "กุมภาพันธ์", "มีนาคม", "เมษายน", "พฤษภาคม", "มิถุนายน", "กรกฎาคม", "สิงหาคม", "กันยายน", "ตุลาคม", "พฤศจิกายน", "ธันวาคม"]
TH_ABBR = ["", "ม.ค.", "ก.พ.", "มี.ค.", "เม.ย.", "พ.ค.", "มิ.ย.", "ก.ค.", "ส.ค.", "ก.ย.", "ต.ค.", "พ.ย.", "ธ.ค."]
EN_MONTHS = ["", "jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"]
NOT_HERE = "ใบนี้ไม่ใช่ ผลิต สระบุรี"
# แก่งคอย (owner, 27 Dec 2026: "yes" -- IceBox reads แก่งคอย's ผลิต slips too, and pays its ผลิต from them): the same paper, the older
# print (กะที่ 1 / กะที่ 2 (ต่อกะ)), but its staff number and name are HANDWRITTEN ("060", "สรินทร์") and everyone of the branch who is not
# on a driver's trip sheet hands one in (ผลิต, ช่าง, ล้างกระสอบ, เสมียน). One sheet a month AND branch (timeslip_sheets.branch). SITES:
# prefix = the staff codes of the branch (SB-<prefix>nnn); bare = a number written alone is that branch's code; not_here = the hold
# of a slip of another branch.
KK = "แก่งคอย"
KK_NOT_HERE = "ใบนี้ไม่ใช่ของ แก่งคอย"
TRIP_SHEET_POSITIONS = ("พนักงานขับรถ", "เด็กรถ")       # แก่งคอย's drivers and helpers fill a trip sheet (app/payroll.py trip_records), no slip
SITES = {BRANCH: {"prefix": "FR", "bare": False, "not_here": NOT_HERE, "first": FIRST_MONTH},
         # day_minutes: แก่งคอย's slip rule -- 9 hours are the day, every hour past them OT (08:00-20:00 = OT 3); 680 of the 692 clear
         # one-shift rows of ธ.ค. 2569 follow it. สระบุรี's rule is not known: no check there.
         # box_pays: แก่งคอย is paid the slip's สรุป box (payroll.slip_records) -- a box figure not read clearly is asked before the check
         KK: {"prefix": "KK", "bare": True, "not_here": KK_NOT_HERE, "first": "2026-12", "day_minutes": 9 * 60, "box_pays": True}}
NOT_HERE_ALL = tuple(x["not_here"] for x in SITES.values())
NAMED_AT_MOST = 4                                  # "ชื่อ … ใกล้เคียงหลายคน: …": so many are named, the rest counted
NAME_CLOSE = 0.6                                   # a handwritten name read a letter or two off is still the code's person


def site(branch) -> dict:
    if branch not in SITES:
        raise TimeslipError("สาขานี้ยังไม่มีใบลงเวลา")
    return SITES[branch]
DROPPED = "ไม่ใช้ใบนี้"                              # set aside by the clerk (a stray copy): never a hold on the person's real slip


class TimeslipError(ValueError):
    """Refused, with a message shown as it is (HTTP 400)."""


class TimeslipNotReady(TimeslipError):
    """schema_v113.sql has not been run (HTTP 503)."""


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
    return period_of(today)["month"]


def label(month: str) -> str:
    """'2026-12' -> 'ธันวาคม 2569'."""
    return f"{TH_MONTHS[int(month[5:7])]} {int(month[:4]) + 543}"


def period_label(month: str) -> str:
    """'2026-12' -> 'รอบ 26 พฤศจิกายน ถึง 25 ธันวาคม พ.ศ. 2569' (the slip's header, as the forms page prints it)."""
    start, end = period_bounds(month)
    return f"รอบ 26 {TH_MONTHS[start.month]} ถึง 25 {TH_MONTHS[end.month]} พ.ศ. {end.year + 543}"


def check_month(month: str, today: date) -> str:
    month = str(month or "").strip() or month_of(today)
    if not valid_month(month):
        raise TimeslipError("เดือนไม่ถูกต้อง (ใช้ ค.ศ. เช่น 2026-12)")
    if month < FIRST_MONTH:
        raise TimeslipError(f"ใบลงเวลาเริ่มที่งวด {label(FIRST_MONTH)}")
    if month > add_month(month_of(today), 1):
        raise TimeslipError("ยังไม่ถึงงวดนี้")
    return month


def row_date(day, month: str) -> Optional[date]:
    """The printed day of a row and the pay month -> its date: 26-31 are in the calendar month before (2026-12: 26 -> 26/11/2026).
    A day the month does not have (30 in a February period) -> None."""
    try:
        day = int(day)
    except (TypeError, ValueError):
        return None
    if not 1 <= day <= 31:
        return None
    y, m = int(month[:4]), int(month[5:7])
    if day >= 26:
        y, m = (y, m - 1) if m > 1 else (y - 1, 12)
    try:
        return date(y, m, day)
    except ValueError:
        return None


# --------------------------------------------------------------------------------------------- the cells as written (pure)
_DIGITS = str.maketrans("၀၁၂၃၄၅၆၇၈၉๐๑๒๓๔๕๖๗๘๙", "01234567890123456789")
_DASH = re.compile(r"^[\-–—_~]+$")
_TICKED = re.compile(r"(?<=[^\s✓✔/\\])\s*[✓✔/\\]+$")   # a checker's tick or slash right after a value ("20:00/", "3 ✓"): not part of it


def unticked(raw: str) -> str:
    """A cell without the tick a checker put beside its value (แก่งคอย's checker ticks every cell, in red). A tick alone stays."""
    return _TICKED.sub("", raw).strip()


def digits(text) -> str:
    """Myanmar and Thai digits -> 0-9."""
    return str(text if text is not None else "").translate(_DIGITS)


def norm_time(text) -> tuple[str, bool]:
    """A time as written -> ("HH:MM" | "" blank | "–" marked off, clean). "8" "8.00" "08:00" "0800" "20.30" are clean; "24.00" is
    midnight. Anything else (a tick, two times, 25:00) is returned as written, not clean."""
    raw = digits(text).strip()
    if not raw:
        return "", True
    if _DASH.match(raw):
        return "–", True
    t = re.sub(r"\s+", "", unticked(raw)).replace(".", ":").replace(";", ":").replace(",", ":")
    t = re.sub(r"(?i)(น\.?|น:)$", "", t)                   # "8.00 น."
    if re.fullmatch(r"\d{1,2}", t):
        t += ":00"
    elif re.fullmatch(r"\d{3,4}", t):
        t = f"{t[:-2]}:{t[-2:]}"
    if t in ("24:00", "24:0"):
        t = "00:00"
    if not re.fullmatch(r"\d{1,2}:\d{2}", t):
        return raw, False
    from app import attendance
    try:
        return attendance.clock_text(attendance.parse_clock(t)), True
    except attendance.InvalidAttendance:
        return raw, False


def norm_ot(text) -> tuple[str, bool]:
    """OT as written -> ("n" whole hours 0-12 | "" none, clean). Owner, 7 Dec 2026: OT is whole hours."""
    raw = digits(text).strip()
    t = re.sub(r"\s*(ชม\.?|ชั่วโมง|h|hr|hrs)$", "", unticked(raw), flags=re.I).strip()
    if not t or _DASH.match(t):
        return "", True
    m = re.fullmatch(r"(\d{1,2})(?:[.:]0+)?", t)
    if m and int(m.group(1)) <= MAX_OT:
        return str(int(m.group(1))), True
    return raw, False


def norm_count(text) -> tuple[str, bool]:
    """A figure of the สรุป box ("26", "26 วัน", "40 ชม.") -> its whole number, clean; blank is clean."""
    raw = digits(text).strip()
    t = _BONUS_WORD.sub("", unticked(raw)).strip()         # "30 + เบี้ยขยัน.": the days, and a word beside them (bonus_word)
    t = re.sub(r"\s*(วัน|ชม\.?|ชั่วโมง)$", "", t).strip()
    if not t or _DASH.match(t):
        return "", True
    m = re.fullmatch(r"(\d{1,3})(?:[.:]0+)?", t)
    return (str(int(m.group(1))), True) if m else (raw, False)


_BONUS_WORD = re.compile(r"\s*\+?\s*เบี้ย\s*ขยัน\s*\.?\s*$")


def bonus_word(text) -> bool:
    """เบี้ยขยัน written in the สรุป box beside the days ("30 + เบี้ยขยัน."): shown on the slip as written. Information only -- the pay
    page decides เบี้ยขยัน by its own rule and compares the month-end summary's word."""
    return bool(re.search(r"เบี้ย\s*ขยัน", str(text or ""))) and not re.search(r"ไม่\s*ได้|ไม่มี|งด", str(text or ""))


def norm(field: str, text) -> tuple[str, bool]:
    if field in TIME_FIELDS:
        return norm_time(text)
    if field == "ot":
        return norm_ot(text)
    if field in SUM_FIELDS:
        return norm_count(text)
    return re.sub(r"\s+", " ", str(text or "")).strip()[:160], True


def shift_length(t_in: str, t_out: str) -> Optional[int]:
    """Minutes from in to out ("HH:MM"); out before in = the shift crossed midnight. None when either is not a time."""
    if not (re.fullmatch(r"\d\d:\d\d", t_in or "") and re.fullmatch(r"\d\d:\d\d", t_out or "")):
        return None
    a, b = int(t_in[:2]) * 60 + int(t_in[3:]), int(t_out[:2]) * 60 + int(t_out[3:])
    return (b - a) % 1440


# --------------------------------------------------------------------------------------------- the header (pure)
def slip_code(text, bare: Optional[str] = None) -> Optional[str]:
    """The code as printed or written -> SB-XXnnn: "FR024", "FR 24", "fr-024", "SB-FR024" -> "SB-FR024" (payroll.CODE_RE needs SB).
    bare = the prefix of a branch whose slips carry the number alone, by hand: "060" -> "SB-KK060" (แก่งคอย)."""
    from app import payroll
    t = digits(text).strip()
    if not t:
        return None
    if bare and re.fullmatch(r"\d{1,3}", t):
        return f"SB-{bare}{int(t):03d}"
    m = re.fullmatch(r"\s*([A-Za-z]{2})\s*[-–—_.]?\s*(\d{1,4})\s*", t)
    if m:
        t = f"SB-{m.group(1)}{m.group(2)}"
    code, _name, _odd = payroll.read_code(t)
    return code


def month_num(text) -> Optional[int]:
    """A month as written: "ธันวาคม", "ธ.ค.", "ธค", "12", "Dec" -> 12; None when it is not readable as one."""
    t = digits(text).strip()
    if not t:
        return None
    if re.fullmatch(r"\d{1,2}", t):
        return int(t) if 1 <= int(t) <= 12 else None
    key = re.sub(r"[\s.]", "", t)
    for i in range(1, 13):
        if key == TH_MONTHS[i] or key == TH_ABBR[i].replace(".", ""):
            return i
    low = key.lower()
    for i in range(1, 13):
        if low.startswith(EN_MONTHS[i]):
            return i
    return None


def year_num(text) -> Optional[int]:
    """A year as written -> the Christian year: "2569" (พ.ศ.) and "69" -> 2026; "2026" stays. None when not readable."""
    t = re.sub(r"\D", "", digits(text))
    if len(t) == 4:
        y = int(t)
        return y - 543 if y >= 2400 else (y if 2000 <= y < 2100 else None)
    if len(t) == 2 and int(t) >= 60:
        return 2500 + int(t) - 543
    return None


def period_problem(from_text, to_text, year_text, month: str) -> Optional[str]:
    """Why a slip's written period is not the sheet's pay month, or None. The month comes from the sheet the bookkeeper chose; the
    handwriting only HOLDS a slip when a readable month clearly differs ("ใบนี้เขียนเดือน ต.ค."). Blank or unreadable: fine."""
    start, end = period_bounds(month)
    fm, tm, y = month_num(from_text), month_num(to_text), year_num(year_text)
    if tm is not None and tm != end.month:
        return f"ใบนี้เขียนเดือน {TH_ABBR[tm]} (ถึงวันที่ 25) — ไม่ใช่งวด {label(month)}"
    if fm is not None and fm not in (start.month, end.month):
        return f"ใบนี้เขียนเดือน {TH_ABBR[fm]} (วันที่ 26) — ไม่ใช่งวด {label(month)}"
    # a year from before any slip existed is a digit read or written wrong (a 9 like a 7), never another period's slip: not held
    # (owner, 29 Dec 2026, on "พ.ศ. 2567": "the number 7 and 9 are similar this is this year's")
    if y is not None and y not in (start.year, end.year) and y >= int(FIRST_MONTH[:4]):
        return f"ใบนี้เขียนปี พ.ศ. {y + 543} — ไม่ใช่งวด {label(month)}"
    return None


def name_same(a, b) -> Optional[bool]:
    """Do two names name one person? Titles and brackets do not count ("โซอู ( Mr. TIN CHO OO )" = "โซอู"); the same first name, or one
    name inside the other, is the same. None when either is blank."""
    from app import payroll
    ka, kb = payroll.name_key(a), payroll.name_key(b)
    if not ka or not kb:
        return None
    if ka == kb or ka in kb or kb in ka:
        return True
    fa, fb = ka.split(" ")[0], kb.split(" ")[0]
    return len(fa) >= 2 and fa == fb


# --------------------------------------------------------------------------------------------- who is on the slips (pure)
def code_key(code) -> tuple:
    m = re.match(r"^\s*([A-Za-z\-]*?)(\d+)\s*$", str(code or ""))
    return (0, m.group(1).upper(), int(m.group(2)), "") if m else (1, "", 0, str(code or ""))


def on_list(e: dict, start: date, end: date, branch: str = BRANCH) -> bool:
    """On this pay month's slips: active ผลิต of สระบุรี -- and เด็กรถ from the month POSITIONS says -- (paid by us), not gone before the
    26th that opens it, not starting after its 25th. The same list the forms page prints the slips for. แก่งคอย: everyone of the branch
    we pay who is not on a driver's trip sheet (TRIP_SHEET_POSITIONS), from its first month."""
    from app import advances
    position = (e.get("position") or "").strip()
    if (e.get("pay_group") or "company") == "hq":
        return False
    if branch == BRANCH:
        since = POSITIONS.get(position)
    else:
        since = None if position.startswith(TRIP_SHEET_POSITIONS) else site(branch)["first"]
    if not since or month_of(end) < since:
        return False
    return advances.listed(e, start, end, (branch,))


def roster(employees: list[dict], month: str, branch: str = BRANCH) -> list[dict]:
    """[{employee_id, code, name, position, leaving, start}] of a pay month: who should hand in a slip (and who gets one printed). ผลิต
    first, then เด็กรถ (POSITIONS' order: the slips are handed out a group at a time), each by code. แก่งคอย: by code alone."""
    from app import advances
    site(branch)
    start, end = period_bounds(month)
    order = list(POSITIONS) if branch == BRANCH else []
    out = []
    for e in employees:
        if on_list(e, start, end, branch):
            out.append({"employee_id": e["id"], "code": e.get("code") or "", "name": _emp.with_foreign_name(e.get("full_name"), e.get("nickname")),
                        "position": (e.get("position") or "").strip(),
                        "leaving": advances.leaving(e, start, end), "start": _d(e.get("start_date"))})
    out.sort(key=lambda p: (order.index(p["position"]) if order else 0, code_key(p["code"])))
    return out


def name_close(name, e: dict) -> bool:
    """Is a HANDWRITTEN name, as read, this person's? His name or his other name (nickname): the same (name_same), or its first word
    nearly so -- "สรินทร์" for สวรินทร์ (a letter lost in the reading). Only ever a cross-check of a code that was read, never a match
    by itself."""
    from difflib import SequenceMatcher

    from app import payroll
    mine = payroll.name_key(name).split(" ")[0]
    for other in (e.get("full_name"), e.get("nickname")):
        if name_same(name, other):
            return True
        theirs = payroll.name_key(other).split(" ")[0]
        if mine and theirs and SequenceMatcher(None, mine, theirs).ratio() >= NAME_CLOSE:
            return True
    return False


def identify(read: dict, employees: list[dict], month: str, branch: str = BRANCH) -> dict:
    """Who a slip is: {employee_id, match code|name|none, why, held}. Never guessed (the critic, 7 Dec 2026): a written code that
    differs from the printed one, two reads of the code that differ, a code and a name of two people, an unknown code, someone gone
    before the month -> none, for the bookkeeper to pick. A name alone (no code) -> match name: a suggestion she confirms. A code of
    another branch -> held (not this sheet's: SITES' not_here). แก่งคอย (handwritten numbers, no print to check them against): every
    read of the number must agree, and a name that is not the number's person makes him a suggestion she confirms (match name)."""
    st = site(branch)
    start, end = period_bounds(month)
    by_code = {(e.get("code") or "").upper(): e for e in employees}
    bare = st["prefix"] if st["bare"] else None
    name = read.get("name_printed") or read.get("name_written") or ""
    none = {"employee_id": None, "match": "none", "held": None}
    by_hand = False
    if st["bare"]:
        codes = {c for c in (slip_code(read.get(k), bare) for k in ("code_printed", "code_printed_b", "code_written", "code_written_b")) if c}
        if len(codes) > 1:
            return {**none, "why": "อ่านรหัสสองครั้งได้ไม่ตรงกัน"}
        code = next(iter(codes), None)
        by_hand = True
    else:
        printed = [slip_code(x) for x in (read.get("code_printed"), read.get("code_printed_b")) if str(x or "").strip()]
        written = slip_code(read.get("code_written"))
        if len(set(c for c in printed if c)) > 1:
            return {**none, "why": "อ่านรหัสสองครั้งได้ไม่ตรงกัน"}
        code = next((c for c in printed if c), None)
        if code and written and written != code:
            return {**none, "why": f"รหัสที่เขียน {written} ไม่ตรงกับที่พิมพ์ {code}"}
        code = code or written
    if code:
        if code[3:5] != st["prefix"]:
            e = by_code.get(code)
            return {"employee_id": e["id"] if e else None, "match": "code" if e else "none", "why": st["not_here"], "held": st["not_here"]}
        e = by_code.get(code)
        if not e:
            return {**none, "why": f"ไม่พบรหัส {code} ในรายชื่อพนักงาน"}
        ed = _d(e.get("end_date"))
        gone = (e.get("status") != "active" and not ed) or (ed and ed < start)
        if by_hand:
            if gone:
                return {**none, "why": f"{code} ลาออกแล้ว" + (f" ({dmy(ed)})" if ed else "")}
            if name.strip() and not name_close(name, e):
                return {"employee_id": e["id"], "match": "name", "held": None,
                        "why": f"รหัสที่เขียน {code} คือ {e.get('full_name')} แต่ชื่อในใบอ่านได้ {name} — ยืนยันคน"}
            return {"employee_id": e["id"], "match": "code", "why": None, "held": None}
        if name_same(name, e.get("full_name")) is False:
            other = next((x for x in employees if name_same(name, x.get("full_name")) and x["id"] != e["id"]), None)
            who = f" ({other.get('code')})" if other else ""
            return {**none, "why": f"รหัส {code} เป็นของ {e.get('full_name')} แต่ชื่อในใบคือ {name}{who}"}
        if gone:
            return {**none, "why": f"{code} ลาออกแล้ว" + (f" ({dmy(ed)})" if ed else "")}
        return {"employee_id": e["id"], "match": "code", "why": None, "held": None}
    if not name.strip():
        return {**none, "why": "ไม่มีรหัสและชื่อ"}
    # a name alone: the people it could be, the surest reading first -- the very same name, then one name inside the other, then (by
    # hand) a letter or two off. The first reading anybody fits decides (owner, 29 Dec 2026, on จอกู "ตรงหลายคน" beside จอซู: "i thought
    # theres only one จอกู"); one person = a suggestion to confirm, several = named, for him to pick.
    from app import payroll
    listed = [e for e in employees if on_list(e, start, end, branch)]
    key = payroll.name_key(name)
    names = (lambda e: (e.get("full_name"), e.get("nickname"))) if by_hand else (lambda e: (e.get("full_name"),))
    readings = [("ตรง", lambda e: any(key and payroll.name_key(n) == key for n in names(e))),
                ("ตรง", lambda e: any(name_same(name, n) for n in names(e)))]
    if by_hand:
        readings.append(("ใกล้เคียง", lambda e: name_close(name, e)))
    for word, fits in readings:
        hits = [e for e in listed if fits(e)]
        if len(hits) == 1:
            return {"employee_id": hits[0]["id"], "match": "name", "why": "จับคู่จากชื่อเท่านั้น — ยืนยันคน", "held": None}
        if hits:
            hits.sort(key=lambda e: code_key(e.get("code") or ""))
            who = ", ".join(f"{e.get('code')} {e.get('full_name')}" for e in hits[:NAMED_AT_MOST])
            more = f" และอีก {len(hits) - NAMED_AT_MOST} คน" if len(hits) > NAMED_AT_MOST else ""
            return {**none, "why": f"ไม่มีรหัส และชื่อ {name} {word}หลายคน: {who}{more} — เลือกคน"}
    return {**none, "why": f"ไม่มีรหัส และหาชื่อ {name} ไม่พบ"}


# --------------------------------------------------------------------------------------------- one slip from its two reads (pure)
SHORT_SLACK = 30                                    # minutes under the day's hours that still pass as a day


def _hours(minutes: int) -> str:
    return str(minutes // 60) if minutes % 60 == 0 else f"{minutes // 60}:{minutes % 60:02d}"


def ot_verdict(v: dict, day_minutes: int) -> Optional[dict]:
    """A row's OT against its own hours, where the site has the rule (SITES day_minutes; owner, 29 Dec 2026: "you should know better by
    subtracting the hour to cross check with ot" / "the OT should be checked as well if it doesnt match show red"). v = {field: value
    as normalised}. -> {"ok", "expect", "ot", "words"} or None when there is nothing to judge: no shift, a time alone, an OT that is
    not a number, 2 แรง with OT written (no rule known). One shift: OT = the hours past the day's (half an hour over passes as 0 or
    1); under the day's hours (SHORT_SLACK) it is not a day: flagged, "short". Both pairs a full shift each = 2 แรง: no OT. A short second pair beside a shift is the OT itself (08-17 then 21-23 = OT 2)."""
    t = {f: ("" if v.get(f) in (None, "–") else str(v.get(f))) for f in TIME_FIELDS}
    if bool(t["d_in"]) != bool(t["d_out"]) or bool(t["n_in"]) != bool(t["n_out"]):
        return None
    d, n = shift_length(t["d_in"], t["d_out"]), shift_length(t["n_in"], t["n_out"])
    if (t["d_in"] and d is None) or (t["n_in"] and n is None) or (d is None and n is None):
        return None
    raw = "" if v.get("ot") in (None, "–") else str(v.get("ot")).strip()
    if raw and not raw.isdigit():
        return None
    ot = int(raw) if raw else 0
    if d is not None and n is not None and d >= day_minutes and n >= day_minutes:
        return {"ok": True, "expect": 0, "ot": 0, "words": ""} if ot == 0 else None
    total = (d or 0) + (n or 0)
    if total == 0:
        return None
    over = max(0, total - day_minutes)
    lo, hi = over // 60, -(-over // 60)
    spans = " + ".join(f"{t[i]}–{t[o]}" for i, o in (("d_in", "d_out"), ("n_in", "n_out")) if t[i])
    if total < day_minutes - SHORT_SLACK:              # counted as a day, and not a day's hours: his to ask about (never "fits OT 0")
        return {"ok": False, "expect": 0, "ot": ot, "short": True,
                "words": f"{spans} = {_hours(total)} ชม. ไม่ถึง {_hours(day_minutes)} ชม. ของหนึ่งวัน" + (f" และเขียน OT {ot}" if ot else "")}
    if lo <= ot <= hi:
        return {"ok": True, "expect": ot, "ot": ot, "words": ""}
    return {"ok": False, "expect": lo, "ot": ot,
            "words": f"{spans} = {_hours(total)} ชม. ควรได้ OT {lo} แต่" + (f"เขียน {ot}" if ot else "ไม่ได้เขียน")}


def row_worth(v: dict, status: str = "written") -> float:
    """The shifts a slip's day is worth: a day confirmed มา on a slip of marks = 1; else a shift pair with a time in it is a shift, both
    pairs = "2 แรง" = 2 -- but a second pair shorter than MIN_SHIFT beside a shift is OT time written there (08-17 then 21-23), not
    a second shift. The ใบลงเวลา page's totals and the pay page (payroll.slip_records) count the same way."""
    if status == "marked":
        return 1.0
    t = {f: ("" if v.get(f) in (None, "–") else str(v.get(f))) for f in TIME_FIELDS}
    pairs = [(t["d_in"], t["d_out"]), (t["n_in"], t["n_out"])]
    filled = [p for p in pairs if p[0] or p[1]]
    if len(filled) == 2:
        short = [p for p in filled if (shift_length(*p) or MIN_SHIFT) < MIN_SHIFT]
        if len(short) == 1:
            return 1.0
    return float(len(filled))


_SOFT = ("อ่านสองครั้งไม่ตรงกัน", "ไม่ชัด หรือมีขีดฆ่า")


def _settle_cell(cells: dict, a: Optional[dict], b: Optional[dict], day_minutes: int) -> None:
    """One or two cells of the row unclear (the two reads differ, or a read was not sure) and exactly ONE way of reading them makes the
    hours and the OT agree: that reading is taken, and the cells are not asked. Never a struck-through value (the checker's red pen is
    not overruled), never when no reading or more than one fits, never a day under its hours, never a value he typed."""
    if a is None or b is None:
        return
    fields = TIME_FIELDS + ("ot",)
    todo = [f for f in fields if not cells[f]["sure"]]
    if not 1 <= len(todo) <= 2:
        return
    if any(cells[f]["why"] not in _SOFT or any(f in ((r or {}).get("crossed") or []) for r in (a, b)) for f in todo):
        return
    values = {x: cells[x]["value"] for x in fields}
    ways = [{}]
    for f in todo:
        ways = [{**w, f: x} for w in ways for x in dict.fromkeys([cells[f]["a"], cells[f]["b"]])]
    fits = [w for w in ways if (ot_verdict({**values, **w}, day_minutes) or {}).get("ok")]
    if len(fits) == 1:
        for f in todo:
            cells[f].update(value=fits[0][f], sure=True, why=None, settled=True)


def _flagged(read: Optional[dict], field: str) -> bool:
    return bool(read) and (field in (read.get("unsure") or []) or field in (read.get("crossed") or []))


_TWO_SHIFTS = re.compile(r"(2|สอง)\s*แรง")
_TWO_LIKE = re.compile(r"(2|สอง)\s*\S{1,6}|ควบ\s*(กะ)?|ต่อ\s*กะ")


def _two_word(cls: str, text: str) -> bool:
    """A remark that says no more than "two shifts": nothing written, or the two-shift word however a read spelled it ("2 แรง" came
    back as "2 แกร", "2 เวร", "2 แถว", "2กะ", "ต่อกะ"). Leave, absence, a note about other work are NOT: they stay and are asked."""
    if text:                                         # the word decides ("2 เที่ยว" was classed truck for a written 2 แรง)
        return bool(_TWO_LIKE.fullmatch(digits(text).strip()))
    return cls in ("none", "other", "double_shift", "swap_shift")


def _remark_of(read: Optional[dict]) -> tuple[str, str]:
    """(class, text) of a row's remark as one read saw it; a row marked หยุด across, or "–" alone in the time cells, is class off."""
    if not read:
        return "none", ""
    cls = read.get("remark_class") if read.get("remark_class") in REMARK_CLASSES else "other"
    text = re.sub(r"\s+", " ", str(read.get("remark") or "")).strip()
    if _TWO_SHIFTS.search(digits(text)):             # "2 แรง": the plant's word for both shifts on one date, whatever a read made of it
        cls = "double_shift"
    if read.get("off") and cls in ("none", "other") and not text:
        cls = "off"
    if cls == "none" and text:
        cls = "other"
    return cls, text


LEAVE_CLASSES = ("leave_sick", "leave_personal", "leave")


def _one_class(ca: str, cb: str) -> str:
    """The remark's class when she confirmed or typed its text but the two reads classed it differently: what one read saw when the
    other saw nothing, "leave" when both saw some leave (a Burmese word for sick leave has no Thai keyword to catch it), else "other"
    (she may pick the class herself: {day, field: "remark_class"})."""
    if ca == cb:
        return ca
    if cb in ("none", "other"):
        return ca if ca != "none" else cb
    if ca in ("none", "other"):
        return cb
    if ca in LEAVE_CLASSES and cb in LEAVE_CLASSES:
        return "leave"
    return "other"


def cell_view(row: dict, edits: dict, unread: bool, month: str, day_minutes: Optional[int] = None) -> dict:
    """One day of a slip as it now stands: {day, date, status written | blank | off | unread, cells {field: {value, sure, why, a, b,
    edited}}, remark_class, open = the fields not sure}. Per cell (advances.disagree, per cell instead of per line): sure only when both
    reads give the same clean value and neither marks it unsure or crossed, a shift is 4-16 hours, the day exists. The bookkeeper's
    value wins (edits "<day>.<field>"). A day of a part that was not read (a bad photo) is unread until she types it: never blank."""
    day = int(row["day"])
    a, b = row.get("a"), row.get("b")
    # a day of a part called unreadable that BOTH reads gave all the same is read, like any other row (owner, 29 Dec 2026: 14 such rows
    # of SB-KK013 stood grey with the right values in them); only a row a read did not give is unread
    unread = unread and (a is None or b is None)
    when = row_date(day, month)
    mine = {k.split(".", 1)[1]: v for k, v in (edits or {}).items() if k.split(".", 1)[0] == str(day)}
    if mine.get("blank"):
        cells = {f: {"value": "", "sure": True, "why": None, "a": None, "b": None, "edited": True} for f in FIELDS}
        return {"day": day, "date": when.isoformat() if when else None, "status": "blank", "cells": cells, "remark_class": "none",
                "open": [], "edited": True}
    if mine.get("mark") in MARKS:                    # a slip marked on the date numbers, the day confirmed by him: มา (marked) / หยุด
        cells = {f: {"value": "", "sure": True, "why": None, "a": None, "b": None, "edited": True} for f in FIELDS}
        off = mine["mark"] == "off"
        return {"day": day, "date": when.isoformat() if when else None, "status": "off" if off else "marked", "cells": cells,
                "remark_class": "off" if off else "none", "open": [], "edited": True, "mark": mine["mark"]}
    cells = {}
    for f in TIME_FIELDS + ("ot",):
        na, oka = norm(f, (a or {}).get(f))
        nb, okb = norm(f, (b or {}).get(f))
        if f in mine:
            cells[f] = {"value": mine[f], "sure": True, "why": None, "a": na, "b": nb, "edited": True}
            continue
        why = None
        if not (oka and okb):
            why = "อ่านค่าไม่ได้"
        elif na != nb:
            why = "อ่านสองครั้งไม่ตรงกัน"
        elif _flagged(a, f) or _flagged(b, f):
            why = "ไม่ชัด หรือมีขีดฆ่า"
        cells[f] = {"value": na if (a is not None or nb == "") else nb, "sure": why is None, "why": why, "a": na, "b": nb, "edited": False}
    if day_minutes and not unread:
        _settle_cell(cells, a, b, day_minutes)
    # where the site has the hours rule, a short pair beside a shift is OT time written there (08-17 then 21-23, OT 2): not an odd
    # shift -- its hours are judged with the OT (ot_verdict)
    lens = [shift_length(cells[i]["value"], cells[o]["value"]) for i, o in (("d_in", "d_out"), ("n_in", "n_out"))]
    ot_pair = bool(day_minutes) and None not in lens and min(lens) < MIN_SHIFT <= max(lens)
    for i, o in (("d_in", "d_out"), ("n_in", "n_out")):
        x, y = cells[i], cells[o]
        if x["sure"] and y["sure"]:
            n = shift_length(x["value"], y["value"])
            if n is not None and ot_pair and n < MIN_SHIFT:
                continue
            if n == 0:                               # in = out: never a shift, whoever gave the two times -- it stays to be corrected
                for c in (x, y):
                    c.update(sure=False, why=SAME_TIME)
                continue
            if n is not None and not MIN_SHIFT <= n <= MAX_SHIFT:
                for c in (x, y):
                    if not c["edited"]:
                        c.update(sure=False, why=f"กะยาว {n // 60}:{n % 60:02d} ชม. — ผิดปกติ")
    ca, ta = _remark_of(a)
    cb, tb = _remark_of(b)
    if "remark" in mine or "remark_class" in mine:
        rc = mine.get("remark_class") if mine.get("remark_class") in REMARK_CLASSES else _one_class(ca, cb)
        cells["remark"] = {"value": mine.get("remark", ta or tb), "sure": True, "why": None, "a": ta, "b": tb, "edited": True}
    else:
        rc = ca
        why = None if ca == cb and not _flagged(a, "remark") and not _flagged(b, "remark") else "อ่านหมายเหตุสองครั้งไม่ตรงกัน"
        cells["remark"] = {"value": ta or tb, "sure": why is None, "why": why, "a": ta, "b": tb, "edited": False}
    if when is None:
        for c in cells.values():
            if not c["edited"]:
                c.update(sure=False, why="วันที่นี้ไม่มีในรอบ")
    if unread and not mine:
        for c in cells.values():
            c.update(sure=False, why="รูปไม่ชัด — อ่านไม่ได้")
        return {"day": day, "date": when.isoformat() if when else None, "status": "unread", "cells": cells, "remark_class": rc,
                "open": list(FIELDS), "edited": False}
    if unread:                                       # she typed some of it: the rest stays hers to fill (or "ที่เหลือว่าง") -- a cell
        for c in cells.values():                     # of a bad photo that neither read saw is not known to be blank
            if not c["edited"]:
                c.update(sure=False, why="รูปไม่ชัด — อ่านไม่ได้")
    values = [cells[f]["value"] for f in TIME_FIELDS + ("ot",)]
    times = [cells[f]["value"] for f in TIME_FIELDS]
    # a time HE typed into a row the paper marks off (dashes, หยุด across) makes it a day worked: the read's "off" no longer stands
    # (owner, 29 Dec 2026, SB-KK055 07/12: "i added a manual day on the 7th bc of the note. so total 28 days")
    if rc == "off" and "remark_class" not in mine and any(re.fullmatch(r"\d{1,2}:\d{2}", str(mine.get(f) or "")) for f in TIME_FIELDS):
        rc = "none"
        if cells["ot"]["value"] == "–" and not cells["ot"]["edited"]:
            cells["ot"]["value"] = ""                # the dash of the day off is no OT
    values = [cells[f]["value"] for f in TIME_FIELDS + ("ot",)]
    if rc == "off" or (any(v == "–" for v in times) and all(v in ("", "–") for v in times)):
        status = "off"
    elif not any(values) and rc == "none" and not cells["remark"]["value"]:
        status = "blank"
    else:
        status = "written"
    out = {"day": day, "date": when.isoformat() if when else None, "status": status, "cells": cells, "remark_class": rc,
           "open": [f for f in FIELDS if not cells[f]["sure"]], "edited": bool(mine)}
    if day_minutes:
        # At a site with the hours rule the หมายเหตุ column is the day's STATE, taken from the times (owner, 29 Dec 2026: "you trying
        # to read it makes it so that the field is almost never correct ... could you write so i know you know its 2 shifts" / "its
        # either they didnt come they came or they worked two shifts"): off | came | two ("2 แรง": two full shifts, every time
        # clear) | "". The handwriting there is not asked -- except on a row with times that only one read calls a day off (the
        # day's count hangs on it). hint: another note a read saw, or one that says more than the times do: look at the photo.
        real = [v for v in times if v not in ("", "–")]
        if status == "written" and not real and not cells["ot"]["value"] and (ca == "off" or cb == "off" or "หยุด" in f"{ta}{tb}"):
            status, rc = "off", "off"
            out.update(status=status, remark_class=rc)
        double = bool(status == "written" and None not in lens and min(lens) >= day_minutes and all(cells[f]["sure"] for f in TIME_FIELDS))
        rem = cells["remark"]
        clash = bool(real) and (ca == "off") != (cb == "off")
        if not rem["sure"] and not rem["edited"] and rem["why"] == "อ่านหมายเหตุสองครั้งไม่ตรงกัน" and not clash:
            rem.update(sure=True, why=None)
            out["open"] = [f for f in FIELDS if not cells[f]["sure"]]
        state = "off" if status == "off" else "two" if double else "came" if status == "written" and real else ""
        said = [str(rem["value"] or "")] if rem["edited"] else [ta, tb]
        odd = [t for t, c in zip(said, (rc, rc) if rem["edited"] else (ca, cb))
               if t and not (state == "two" and _two_word(c, t)) and not (state == "off" and "หยุด" in t)]
        out.update(double=double, state=state, hint=odd[0] if odd else "")
        # the OT against the hours: judged only once every cell of it is clear
        clear = status == "written" and all(cells[f]["sure"] for f in TIME_FIELDS + ("ot",))
        out["ot_check"] = ot_verdict({f: cells[f]["value"] for f in TIME_FIELDS + ("ot",)}, day_minutes) if clear else None
    return out


def slip_days(slip: dict, month: str) -> list[dict]:
    """All 31 days of a slip in paper order (26..31, 1..25): written rows, blank ones, and the unread ones of a bad photo."""
    rows = {int(r["day"]): r for r in slip.get("rows") or [] if str(r.get("day", "")).isdigit()}
    unread = set((slip.get("summary") or {}).get("unread_days") or [])
    edits = slip.get("edits") or {}
    edited_days = {int(k.split(".", 1)[0]) for k in edits if k.split(".", 1)[0].isdigit()}
    out = []
    for day in DAY_ORDER:
        row = rows.get(day)
        when = row_date(day, month)
        if row is None and when is None:
            continue                                  # 29-31 of a short month: no such row
        if row is None and day not in unread and day not in edited_days:
            out.append({"day": day, "date": when.isoformat(), "status": "blank", "cells": {}, "remark_class": "none", "open": [], "edited": False})
            continue
        v = cell_view(row or {"day": day}, edits, day in unread, month, slip.get("_day_minutes"))
        if v["date"] is None and v["status"] in ("blank",) and not v["edited"]:
            continue
        out.append(v)
    return out


def sum_view(slip: dict) -> dict:
    """The สรุป box (filled by the bookkeeper, owner 7 Dec 2026) and the รวม row's OT: {field: {value, sure}} -- information only."""
    s = slip.get("summary") or {}
    edits = slip.get("edits") or {}
    out = {}
    for f in SUM_FIELDS:                             # a, b: what each read saw -- the page offers them as one press
        na, oka = norm_count((s.get("a") or {}).get(f))
        nb, okb = norm_count((s.get("b") or {}).get(f))
        if f"sum.{f}" in edits:
            out[f] = {"value": edits[f"sum.{f}"], "sure": True, "a": na, "b": nb}
            continue
        out[f] = {"value": na or nb, "sure": oka and okb and na == nb, "a": na, "b": nb}
    ra, rb = ((s.get(r) or {}).get("remark_box") or "" for r in ("a", "b"))
    # both: the two reads each saw a note there -- a real one (a checker's signature beside the box is taken for a note by one read)
    out["remark"] = {"value": ra or rb, "sure": True, "both": bool(str(ra).strip() and str(rb).strip())}
    out["bonus"] = {"value": any(bonus_word((s.get(r) or {}).get(k)) for r in ("a", "b") for k in ("total_days", "remark_box")), "sure": True}
    return out


BOX_TODO = "ช่องสรุปอ่านไม่ตรงกัน — พิมพ์ตัวเลขตามรูป"
MARKS = ("work", "off")
MARKS_TODO = "ใบนี้ขีดที่ตัวเลขวันที่ — ยืนยันวันมา / หยุด"


def marks_view(slip: dict, days: list[dict]) -> dict:
    """A slip filled by MARKS ON THE DATE NUMBERS and no times (owner, 29 Dec 2026, on the mechanic's and the route driver's slips:
    "they mark it there. on the date ... is there a tick or smth that will make my life easier") -> {on, confirmed, days [{day, date,
    mark (his: work | off | None), proposed, why}], count (มา), off, box (the สรุป box's days, None when not read), same}. on: no time
    or OT anywhere on it, and something says it was filled (a days figure, a row marked off, a mark of his). proposed: หยุด for a date
    a read saw marked off (circled / crossed out), มา for the rest -- only a proposal: until he confirms every date the slip is not
    ready (problems) and counts nothing."""
    edits = slip.get("edits") or {}
    raw = {int(r["day"]): r for r in slip.get("rows") or [] if str(r.get("day", "")).isdigit()}

    def timed(d):
        cells = d.get("cells") or {}
        return any(str((cells.get(f) or {}).get(k) or "").strip() not in ("", "–") for f in TIME_FIELDS + ("ot",) for k in ("value", "a", "b"))

    def read_off(day):
        r = raw.get(day) or {}
        return any(bool((r.get(k) or {}).get("off")) or (r.get(k) or {}).get("remark_class") == "off" for k in ("a", "b"))
    dated = [d for d in days if d.get("date")]
    box = sum_view(slip)["total_days"]
    box_n = int(box["value"]) if box["sure"] and str(box["value"]).isdigit() else None
    mine = {d["day"]: d.get("mark") for d in dated}
    on = bool(dated) and not any(timed(d) for d in dated) and (bool(box_n) or any(mine.values()) or any(read_off(d["day"]) for d in dated))
    if not on:
        return {"on": False, "confirmed": False, "days": [], "count": 0, "off": 0, "box": box_n, "same": None}
    out = []
    for d in dated:
        off = read_off(d["day"])
        out.append({"day": d["day"], "date": d["date"], "mark": mine[d["day"]], "proposed": "off" if off else "work",
                    "why": "ในรูปวงหรือขีดหยุดไว้" if off else ""})
    now = [x["mark"] or x["proposed"] for x in out]
    count = now.count("work")
    return {"on": True, "confirmed": all(x["mark"] or f"{x['day']}.blank" in edits for x in out), "days": out, "count": count,
            "off": now.count("off"), "box": box_n, "same": None if box_n is None else box_n == count}


def retake_needed(rows: list[dict], unread: set, month: str) -> bool:
    """The two reads disagree on more than RETAKE_SHARE of the written cells (at least 4): รูปไม่ชัด — ถ่ายใหม่, as a whole, so the
    bookkeeper re-photographs it rather than fixing cell after cell."""
    total = bad = 0
    for r in rows:
        v = cell_view(r, {}, int(r["day"]) in unread, month)
        for f in TIME_FIELDS + ("ot",):
            c = v["cells"][f]
            if c["a"] or c["b"]:
                total += 1
                bad += c["a"] != c["b"]
    return total >= 4 and bad / total > RETAKE_SHARE


def uniform_rows(days: list[dict]) -> bool:
    """Every written row the same to the minute (at least UNIFORM_ROWS): the slip may be written after the fact. Only a flag: whether it
    means anything is decided against the scans (timeslip_check), and nobody is accused."""
    seen = []
    for d in days:
        if d["status"] != "written":
            continue
        cells = d["cells"]
        if not all(cells[f]["sure"] for f in TIME_FIELDS):
            continue
        times = tuple(cells[f]["value"] for f in TIME_FIELDS)
        if any(times):
            seen.append(times)
    return len(seen) >= UNIFORM_ROWS and len(set(seen)) == 1


def combine(a: dict, b: Optional[dict], month: str) -> dict:
    """Read A and read B of one slip -> the columns of its timeslip_slips row (not who it is: identify)."""
    b = b or {}
    days = sorted({int(x) for x in list((a.get("rows") or {}).keys()) + list((b.get("rows") or {}).keys())}, key=DAY_ORDER.index)
    rows = []
    for day in days:
        when = row_date(day, month)
        rows.append({"day": day, "date": when.isoformat() if when else None, "a": (a.get("rows") or {}).get(day), "b": (b.get("rows") or {}).get(day)})
    unread = set(a.get("unread_days") or []) | set(b.get("unread_days") or [])
    if not b:
        unread = set(DAY_ORDER)                       # no second read at all: nothing can be sure
    va, vb = a.get("variant"), b.get("variant")
    variant = va if va == vb or vb not in VARIANTS else (vb if va not in VARIANTS else "unknown")
    variant = variant if variant in VARIANTS else "unknown"
    period = " ".join(x for x in (f"26 {a.get('period_from') or '__'}", f"ถึง 25 {a.get('period_to') or '__'}", f"พ.ศ. {a.get('period_year') or '__'}"))
    quality = a.get("quality") if a.get("quality") != "ok" else (b.get("quality") or "ok")
    summary = {"quality": quality or "ok", "unread_days": sorted(unread, key=DAY_ORDER.index),
               "a": {k: a.get(k) or "" for k in SUM_FIELDS + ("remark_box",)}, "b": {k: b.get(k) or "" for k in SUM_FIELDS + ("remark_box",)},
               "period": {"from": a.get("period_from") or b.get("period_from") or "", "to": a.get("period_to") or b.get("period_to") or "",
                          "year": a.get("period_year") or b.get("period_year") or ""},
               "retake": retake_needed(rows, unread, month) or bool(unread)}
    slip = {"code_read": (a.get("code_printed") or a.get("code_written") or b.get("code_printed") or "")[:40],
            "name_read": (a.get("name_printed") or b.get("name_printed") or "")[:120], "period_text": period[:120], "variant": variant,
            "summary": summary, "rows": rows}
    slip["uniform"] = uniform_rows(slip_days({**slip, "edits": {}}, month))
    return slip


def placed(slip: dict, who: dict, month: str) -> dict:
    """The state of a slip just read: held (another form, another month, a header that is not read) or read; its person."""
    s = dict(slip.get("summary") or {})
    held = who.get("held")
    p = s.get("period") or {}
    if not held:
        held = period_problem(p.get("from"), p.get("to"), p.get("year"), month)
    if not held and slip.get("variant") not in VARIANTS:
        held = "อ่านหัวตารางไม่ออก (กลางวัน / กลางคืน หรือ กะที่ 1 / 2) — เลือกแบบใบ"
    s.update({"why": who.get("why"), "held": held})
    return {**slip, "summary": s, "employee_id": who.get("employee_id"), "match": who.get("match") or "none", "state": "held" if held else "read"}


# --------------------------------------------------------------------------------------------- one person twice (pure)
LIVE = ("read", "checked", "clash")


def _bad(slip: dict) -> bool:
    s = slip.get("summary") or {}
    return bool(s.get("retake") or s.get("unread_days"))


def _same(x: dict, y: dict, month: str) -> bool:
    def key(s):
        return [(d["day"], d["status"], tuple((f, d["cells"].get(f, {}).get("value")) for f in FIELDS)) for d in slip_days(s, month)]
    return key(x) == key(y)


def resolve(slips: list[dict], month: str) -> list[tuple[int, dict]]:
    """[(slip id, changes)] that settle one person found more than once. A new photo sent for a slip (summary.replaces) takes its
    place, and so does a good read of a slip whose earlier photo was bad (her fixes carried over); the same slip twice is a twin, kept
    once; two good slips that differ are a clash she settles (critic, 7 Dec 2026: a re-photo must not become a clash)."""
    slips = [dict(s) for s in sorted(slips, key=lambda s: s["id"])]
    by_id = {s["id"]: s for s in slips}
    changes: dict = {}

    def put(s, **kw):
        changes.setdefault(s["id"], {}).update(kw)
        s.update(kw)

    def take_over(old, new):
        put(old, state="replaced")
        put(new, edits={**(old.get("edits") or {}), **(new.get("edits") or {})})
        if not new.get("employee_id") and old.get("employee_id") and old.get("match") in ("code", "picked"):
            put(new, employee_id=old["employee_id"], match=old["match"])
    def alone(s):                                     # the only slip on its page (a page is known on stored slips)
        return s.get("page") is None or sum(1 for o in slips if o.get("page") == s.get("page")) == 1
    for s in slips:
        old = by_id.get((s.get("summary") or {}).get("replaces"))
        if s["state"] in LIVE and old and old["id"] != s["id"] and old["state"] != "replaced" and (
                not old.get("employee_id") or old["employee_id"] == s.get("employee_id") or (not s.get("employee_id") and alone(s))):
            take_over(old, s)
    groups: dict = {}
    for s in slips:
        if s["state"] in LIVE and s.get("employee_id"):
            groups.setdefault(s["employee_id"], []).append(s)
    for group in groups.values():
        if len(group) < 2:
            if group[0]["state"] == "clash":
                put(group[0], state="read")
            continue
        good = [s for s in group if not _bad(s)]
        if good:                                      # a bad photo of a slip that also came good: set aside, her fixes kept
            for s in group:
                if _bad(s):
                    take_over(s, good[-1])
        left = [s for s in group if s["state"] in LIVE]
        base, rest = left[0], []
        for s in left[1:]:
            if _same(base, s, month):
                put(s, state="twin", summary={**(s.get("summary") or {}), "twin_of": base["id"]})
            else:
                rest.append(s)
        if rest:
            for s in [base] + rest:
                if s["state"] != "clash":
                    put(s, state="clash")
        elif base["state"] == "clash":
            put(base, state="read")
    return [(i, c) for i, c in changes.items()]


# --------------------------------------------------------------------------------------------- the slips as the page and the checks get them (pure)
def retake_now(slip: dict, days: list[dict]) -> bool:
    """รูปไม่ชัด — ถ่ายใหม่, as the slip stands now: the read asked for it (summary.retake) AND a day is still unread, or the two reads
    still differ on many cells (retake_needed's share) with some of them open. Once every unread row is typed and every open cell
    settled there is nothing a new photo would add, and the slip can be checked (owner, 29 Dec 2026: "now i cant clear the yellows")."""
    if not (slip.get("summary") or {}).get("retake"):
        return False
    if any(d["status"] == "unread" for d in days):
        return True
    total = bad = 0
    for d in days:
        for f in TIME_FIELDS + ("ot",):
            c = (d.get("cells") or {}).get(f) or {}
            if c.get("a") or c.get("b"):
                total += 1
                bad += c.get("a") != c.get("b")
    return total >= 4 and bad / total > RETAKE_SHARE and any(d["open"] for d in days)


def totals_view(slip: dict, days: list[dict]) -> dict:
    """The rows added up beside the สรุป box (owner, 29 Dec 2026: "this note should check if the total matches"): {days (shifts, 2 แรง
    = 2; a slip of marks: the dates มา), ot (the OT cells), open (cells and unread rows not settled yet -- the totals may still move),
    box_days, box_ot (None: blank or not read; the box's OT, else the paper's รวม row: ot_from box | row), days_ok, ot_ok (None: no
    figure to hold against)}."""
    marks = marks_view(slip, days)
    dated = [d for d in days if d.get("date")]

    def val(d, f):
        return ((d.get("cells") or {}).get(f) or {}).get("value")
    worth = marks["count"] if marks["on"] else sum(row_worth({f: val(d, f) for f in TIME_FIELDS}, d["status"])
                                                   for d in dated if d["status"] in ("written", "marked"))
    ot = sum(int(val(d, "ot")) for d in dated if d["status"] == "written" and str(val(d, "ot") or "").isdigit())
    sums = sum_view(slip)

    def box(f):
        x = sums[f]
        return int(x["value"]) if x["sure"] and str(x["value"]).isdigit() else None
    box_days, box_ot, ot_from = box("total_days"), box("total_ot_box"), "box"
    if box_ot is None and box("total_ot_row") is not None:          # as the pay page takes it: the box, else the paper's รวม row
        box_ot, ot_from = box("total_ot_row"), "row"
    worth = int(worth) if worth == int(worth) else worth
    return {"days": worth, "ot": ot, "open": sum(len(d["open"]) for d in dated), "box_days": box_days, "box_ot": box_ot, "ot_from": ot_from,
            "days_ok": None if box_days is None else box_days == worth,
            "ot_ok": None if box_ot is None else box_ot == ot, "marks": marks["on"], "marks_confirmed": marks["confirmed"]}


def flags_of(slip: dict, days: list[dict]) -> list[str]:
    """What is RED on a slip: a row whose OT does not follow from its hours, and -- once no cell is open -- a total of the rows that is
    not the สรุป box's. A flag for the owner to ask about; the paper's figures stay, the slip can still be checked, pay is not touched."""
    out = [f"วันที่ {d['day']}: {d['ot_check']['words']}" for d in days if (d.get("ot_check") or {}).get("ok") is False]
    t = totals_view(slip, days)
    if t["open"] or (t["marks"] and not t["marks_confirmed"]):
        return out
    if t["days_ok"] is False:
        out.append(f"วันทำงานนับจากตาราง {t['days']:g} วัน แต่ช่องสรุปเขียน {t['box_days']}")
    if t["ot_ok"] is False:
        out.append(f"OT รวมจากตาราง {t['ot']} ชม. แต่{'แถวรวม' if t['ot_from'] == 'row' else 'ช่องสรุป'}เขียน {t['box_ot']}")
    return out


def problems(slip: dict, days: list[dict]) -> list[str]:
    """What the bookkeeper still has to do on a slip (Thai, short); [] = ready to be checked."""
    out = []
    s = slip.get("summary") or {}
    if slip.get("state") == "held":
        return [s.get("held") or "พักไว้"]
    if slip.get("state") in ("twin", "replaced"):
        return []
    if slip.get("match") == "none":
        out.append("ไม่รู้ว่าเป็นใคร: " + (s.get("why") or "เลือกคน"))
    elif slip.get("match") == "name":
        out.append(s.get("why") or "จับคู่จากชื่อเท่านั้น — ยืนยันคน")
    if slip.get("state") == "clash":
        out.append("มีใบของคนนี้สองใบที่ไม่ตรงกัน — เลือกใบที่ถูก")
    if retake_now(slip, days):
        out.append("รูปไม่ชัด — ถ่ายใหม่")
    unread = sum(1 for d in days if d["status"] == "unread")
    if unread:
        out.append(f"อ่านไม่ได้ {unread} วัน")
    if slip.get("_box_pays"):                         # where pay takes the box: a figure the two reads give differently is his to type
        sums = sum_view(slip)
        if not (sums["total_days"]["sure"] and sums["total_ot_box"]["sure"]):
            out.append(BOX_TODO)
    marks = marks_view(slip, days)
    if marks["on"] and not marks["confirmed"]:
        out.append(MARKS_TODO)                        # its odd cells (a circle read as a remark) go with the marks: not asked one by one
        return out
    cells = sum(len(d["open"]) for d in days if d["status"] != "unread")
    if cells:
        out.append(f"ช่องที่ต้องตรวจ {cells} ช่อง")
    return out


def public_slip(slip: dict, month: str, people: dict) -> dict:
    """SLIP of the API (the clerk's view): its place, its person, its 31 days with every cell's value / sure / both reads, what is left."""
    days = slip_days(slip, month)
    p = people.get(slip.get("employee_id")) or {}
    todo = problems(slip, days)
    s = slip.get("summary") or {}
    return {"id": slip["id"], "page": slip.get("page"), "pos": slip.get("pos"), "box": slip.get("box"), "state": slip.get("state"),
            "match": slip.get("match"), "employee_id": slip.get("employee_id"), "code": p.get("code"), "name": p.get("name"),
            "code_read": slip.get("code_read"), "name_read": slip.get("name_read"), "period_text": slip.get("period_text"),
            "variant": slip.get("variant"), "why": s.get("why"), "held": s.get("held"), "retake": retake_now(slip, days),
            "twin_of": s.get("twin_of"), "uniform": bool(slip.get("uniform")), "problems": todo,
            "checkable": slip.get("state") == "read" and not todo, "sum": sum_view(slip), "days": days, "marks": marks_view(slip, days),
            "totals": totals_view(slip, days), "flags": flags_of(slip, days),
            "updated_by": slip.get("updated_by"), "updated_at": slip.get("updated_at")}


def plain_slip(slip: dict, month: str, people: dict) -> dict:
    """One slip for app/timeslip_check.py (see slips_for). A cell that is not sure keeps its text ("?" when that is blank) with
    sure[field] False -- never passed off as blank; a "–" (marked off) comes as "" with marked_off."""
    p = people.get(slip.get("employee_id")) or {}
    days = []
    for d in slip_days(slip, month):
        if d["date"] is None:
            continue
        c = d["cells"]
        sure = {f: (c[f]["sure"] if f in c else True) for f in FIELDS}

        def val(f):
            if f not in c:
                return ""
            v = c[f]["value"]
            if not sure[f]:
                return v or "?"
            return "" if v == "–" else v
        ot = val("ot")
        days.append({"date": d["date"], "day": d["day"], "status": d["status"],
                     "d_in": val("d_in"), "d_out": val("d_out"), "n_in": val("n_in"), "n_out": val("n_out"),
                     "ot": (int(ot) if ot.isdigit() else ot) if ot else 0,
                     "remark": val("remark"), "remark_class": d["remark_class"],
                     "marked_off": d["status"] == "off", "sure": sure, "unsure": list(d["open"]),
                     "worth": row_worth({f: val(f) for f in TIME_FIELDS}, d["status"]) if d["status"] in ("written", "marked") else 0.0})
    sums = sum_view(slip)

    def num(f):
        x = sums[f]
        return int(x["value"]) if x["sure"] and str(x["value"]).isdigit() else None
    marks = marks_view(slip, slip_days(slip, month))
    return {"slip_id": slip["id"], "employee_id": slip.get("employee_id"), "code": p.get("code") or slip.get("code_read"),
            "name": p.get("name") or slip.get("name_read"), "page": slip.get("page"), "pos": slip.get("pos"),
            "state": slip.get("state"), "variant": slip.get("variant"), "uniform": bool(slip.get("uniform")),
            # a slip marked on the date numbers whose dates nobody confirmed yet: it says nothing about any day (app/slip_table.py)
            "marks_open": bool(marks.get("on") and not marks.get("confirmed")),
            "summary": {"total_days": num("total_days"), "total_ot": num("total_ot_box"), "total_ot_row": num("total_ot_row"),
                        "remark": sums["remark"]["value"], "remark_both": sums["remark"]["both"]},
            "rows": days, "days": days}


def roll_call_of(people: list[dict], slips: list[dict]) -> dict:
    """The card's roll call: who handed in a slip, who did not (a missing slip is never a penalty: the scans decide), who is leaving this
    month (listed apart, never "missing"), slips of people not on the list, slips of nobody known, one person twice, photos to retake,
    slips held. slips = public_slip()s."""
    here = {p["employee_id"]: p for p in people}
    live = [s for s in slips if s["state"] not in ("twin", "replaced")]
    mine = {s["employee_id"] for s in live if s.get("employee_id") and s["match"] in ("code", "picked") and s["state"] != "held"}
    expected = [p for p in people if not p.get("leaving")]
    got = [p for p in expected if p["employee_id"] in mine]

    def who(p):
        return {"employee_id": p["employee_id"], "code": p["code"], "name": p["name"]}

    def where(s):
        return {"slip_id": s["id"], "page": s["page"], "pos": s["pos"], "code": s.get("code") or s.get("code_read"),
                "name": s.get("name") or s.get("name_read"), "why": s.get("held") or s.get("why")}
    clashes: dict = {}
    for s in live:
        if s["state"] == "clash":
            clashes.setdefault(s["employee_id"], []).append(s["id"])
    return {"expected": len(expected), "got": len(got),
            "text": f"ได้ใบลงเวลา {len(got)} จาก {len(expected)} คน",
            "missing": [who(p) for p in expected if p["employee_id"] not in mine],
            "leaving": [{**who(p), "leaving": p["leaving"].isoformat(), "leaving_text": f"ลาออก {dmy(p['leaving'])}",
                         "has_slip": p["employee_id"] in mine} for p in people if p.get("leaving")],
            "extra": [where(s) for s in live if s["employee_id"] in mine and s["employee_id"] not in here and s["state"] != "held"],
            "unmatched": [where(s) for s in live if s["match"] in ("none", "name") and s["state"] != "held"],
            "twice": [{"employee_id": e, "slips": ids} for e, ids in clashes.items()],
            "retake": [{**where(s), "text": f"หน้า {s['page']} ใบที่ {s['pos'] + 1} รูปไม่ชัด — ถ่ายใหม่"} for s in live
                       if s["state"] != "held" and (s["retake"] or any(d["status"] == "unread" for d in s["days"]))],
            "held": [where(s) for s in live if s["state"] == "held"]}


# --------------------------------------------------------------------------------------------- reading the photos (Claude)
_CELL = {"type": "string"}
_FIELD_ENUM = {"type": "string", "enum": list(FIELDS)}
ROW_SCHEMA = {
    "type": "object", "additionalProperties": False,
    "properties": {
        "day": {"type": "integer", "description": "the printed day number of the row (26..31 or 1..25)"},
        "d_in": _CELL, "d_out": _CELL, "n_in": _CELL, "n_out": _CELL,
        "ot": {"type": "string", "description": "the OT (ชม.) cell as written"},
        "remark": {"type": "string", "description": "หมายเหตุ verbatim in its own language, \"\" if none"},
        "remark_class": {"type": "string", "enum": list(REMARK_CLASSES)},
        "off": {"type": "boolean", "description": "the row is marked as a day off (หยุด across the row, or a dash through it)"},
        "unsure": {"type": "array", "items": _FIELD_ENUM},
        "crossed": {"type": "array", "items": _FIELD_ENUM},
    },
    "required": ["day", "d_in", "d_out", "n_in", "n_out", "ot", "remark", "remark_class", "off", "unsure", "crossed"],
}
SLIP_SCHEMA = {
    "type": "object", "additionalProperties": False,
    "properties": {"slips": {"type": "array", "items": {
        "type": "object", "additionalProperties": False,
        "properties": {
            "quality": {"type": "string", "enum": ["ok", "blurry", "cut_off", "glare", "not_a_slip"]},
            "visible": {"type": "string", "enum": ["whole", "top", "bottom", "partly"]},
            "variant": {"type": "string", "enum": ["day_night", "shift12", "unknown"]},
            "code_printed": {"type": "string", "description": "รหัสพนักงาน as printed, \"\" if none"},
            "code_written": {"type": "string", "description": "a code handwritten on the slip (blank slips, or a correction), \"\" if none"},
            "name_printed": {"type": "string", "description": "ชื่อ – สกุล as printed, or handwritten on a blank slip"},
            "period_from": {"type": "string", "description": "the month written after รอบวันที่ 26 เดือน"},
            "period_to": {"type": "string", "description": "the month written after ถึงวันที่ 25 เดือน"},
            "period_year": {"type": "string", "description": "the year after พ.ศ."},
            "rows": {"type": "array", "items": ROW_SCHEMA},
            "total_days": {"type": "string", "description": "สรุป: จำนวนวันทำงาน as written"},
            "total_ot_row": {"type": "string", "description": "the OT cell of the รวม row as written"},
            "total_ot_box": {"type": "string", "description": "สรุป: รวมชั่วโมง OT as written"},
            "remark_box": {"type": "string", "description": "สรุป: หมายเหตุ verbatim"},
        },
        "required": ["quality", "visible", "variant", "code_printed", "code_written", "name_printed", "period_from", "period_to",
                     "period_year", "rows", "total_days", "total_ot_row", "total_ot_box", "remark_box"]}}},
    "required": ["slips"],
}
LOCATE_SCHEMA = {
    "type": "object", "additionalProperties": False,
    "properties": {
        "page": {"type": "string", "enum": ["slips", "no_slips", "unreadable"]},
        "slips": {"type": "array", "items": {
            "type": "object", "additionalProperties": False,
            "properties": {"x0": {"type": "integer"}, "y0": {"type": "integer"}, "x1": {"type": "integer"}, "y1": {"type": "integer"},
                           "rotation": {"type": "string", "enum": ["0", "90", "180", "270"]},
                           "code": _CELL, "name": _CELL, "whole": {"type": "boolean"}},
            "required": ["x0", "y0", "x1", "y1", "rotation", "code", "name", "whole"]}},
    },
    "required": ["page", "slips"],
}

PAPER = """The paper: a Thai ice factory's time slip (ใบลงเวลา – พนักงานฝ่ายผลิต, or ใบลงเวลา – เด็กรถ: the same slip), a tall strip about 105 x 297 mm, cut from an A4 sheet that
held two. Top: รหัสพนักงาน (staff code, printed, e.g. FR024 or SB-FR024; on a blank slip it is handwritten) and ชื่อ – สกุล (printed name),
then "รอบวันที่ 26 เดือน ___ ถึงวันที่ 25 เดือน ___ พ.ศ. ___". A table of 31 rows, the วันที่ column printed 26, 27 ... 31, 1, 2 ... 25.
Columns: วันที่ | กลางวัน เข้า, ออก | กลางคืน เข้า, ออก | OT (ชม.) | หมายเหตุ. (Older prints head the two pairs กะที่ 1 / กะที่ 2 (ต่อกะ)
instead: still d_in/d_out = the first pair, n_in/n_out = the second pair.) Then a รวม row, and a สรุป box: จำนวนวันทำงาน __ วัน,
รวมชั่วโมง OT __ ชั่วโมง, หมายเหตุ. Many workers are from Myanmar: writing may be Thai, Burmese or English, digits may be Myanmar."""

RULES = """Rules:
- Read exactly what is written; never add anything up and never fill a cell from the rows around it.
- Times as written ("7.00", "07:00", "7", "19.30"); Myanmar ၀-၉ and Thai ๐-๙ digits -> 0-9. A tick or "/" -> "✓"; a ditto mark -> "〃".
- A checker's tick or slash beside a value (often in red, after every cell she checked) is not part of the value: give the value alone.
  A figure of the สรุป box that was corrected: one figure is struck through and another stands beside it (either may be in red).
  Give the figure left standing, never the struck-through one.
- A blank cell is "". A dash "–" in a cell is "–" (marked off), not blank. หยุด written across a row: off = true, the cells "".
- Text running across the time cells (ลา, ป่วย, ขาด ...) is the row's remark, not a time: put it in remark, leave the cells "".
- A night shift stays on the row it is written on (in 19:00 on one row, out 07:00 on the same row).
- remark: verbatim in its own language. remark_class from its meaning in any language: leave_sick (ลาป่วย / sick), leave_personal
  (ลากิจ), leave (ลา, ลาครึ่งวัน), absent (ขาด), off (หยุด / day off), forgot_scan (ลืมสแกน / สแกนไม่ติด), machine_fault (เครื่องเสีย),
  double_shift (ควบกะ / ต่อกะ / แทน / 2 แรง), swap_shift (แลกกะ / สลับกะ), late (มาสาย), left_early (กลับก่อน / ออกก่อน), truck (ขึ้นรถ / ตามรถ),
  other (anything else), none (no remark).
- unsure: the fields of the row you cannot read with confidence -- any digit that could be 1/7, 4/9, 3/8, 0/6, or is written over.
- crossed: the fields with a value struck through; give what remains (a new value beside it, or "").
- Return only rows with any writing on them, by their printed day number.
- variant: day_night when the column groups say กลางวัน / กลางคืน, shift12 when they say กะที่ 1 / กะที่ 2, unknown when you cannot see.
- quality: ok, or blurry / cut_off / glare when part of the table cannot be read; not_a_slip when it is something else.
- Fields not on the image you are given are ""."""

PROMPT_PART = PAPER + "\n\nYou get ONE slip, or the top or bottom part of one (visible = top / bottom / whole). Return that one slip.\n" + RULES
PROMPT_COLUMNS = (PAPER + "\n\nYou get ONE whole slip. Work column by column, not row by row: first find the printed day numbers of every row "
                  "with writing; then read the กลางวัน เข้า column for those rows top to bottom, then กลางวัน ออก, กลางคืน เข้า, กลางคืน ออก, OT, "
                  "หมายเหตุ; check each value against its printed day before you give it. Return that one slip.\n" + RULES)
PROMPT_PAGE = PAPER + "\n\nYou get a photo or scan that may hold several slips (0, 1, 2 or more). Return every slip on it, left to right.\n" + RULES
PROMPT_PAGE_COLUMNS = (PAPER + "\n\nYou get a photo or scan that may hold several slips (0, 1, 2 or more). Return every slip on it, left to "
                       "right. Read each slip on its own, column by column, not row by row: first find that slip's code and the printed day "
                       "numbers of every row with writing; then read its กลางวัน เข้า column for those rows top to bottom, then กลางวัน ออก, "
                       "กลางคืน เข้า, กลางคืน ออก, OT, หมายเหตุ; check each value against its printed day before you give it. Never mix the "
                       "rows of two slips.\n" + RULES)
PROMPT_LOCATE = PAPER + """

You get a photo or scan that may hold several slips, upright, sideways or upside down, cut apart or still two on one A4. Do not read
the table. Return every slip on the image, left to right then top to bottom:
- x0, y0, x1, y1: the box around the whole slip, as thousandths of the image's width and height (0..1000), top-left to bottom-right,
  rather a little too big than too small.
- rotation: how far the slip must be turned clockwise to stand upright ("0" when it already does).
- code: the staff code as printed (or handwritten); name: the printed name; whole: false when part of the slip is outside the image.
A driver's trip sheet (ใบลงเวลา – พนักงานขับรถ: one to an A4 page, a column of trips (เที่ยว) and ค่าเที่ยว for every day, a เบี้ยขยัน
tick box) is NOT this slip: never return it (a page of them is no_slips).
page: slips; no_slips when there is none; unreadable when the image is too blurred or dark to tell."""


def _usage_of(r) -> dict:
    """Tokens of one call (app/inbox_ai.py _usage_of): what the reads of a month cost, shown on the card."""
    u = getattr(r, "usage", None)
    if u is None:
        return {"input_tokens": 0, "output_tokens": 0}
    total_in = (getattr(u, "input_tokens", 0) or 0) + (getattr(u, "cache_creation_input_tokens", 0) or 0) + (getattr(u, "cache_read_input_tokens", 0) or 0)
    return {"input_tokens": int(total_in), "output_tokens": int(getattr(u, "output_tokens", 0) or 0)}


def add_usage(*parts) -> dict:
    out = {"input_tokens": 0, "output_tokens": 0, "calls": 0}
    for u in parts:
        for k in out:
            out[k] += int((u or {}).get(k) or 0)
    return out


def _ask(jpeg: bytes, prompt: str, schema: dict, ask: str) -> tuple[dict, dict]:
    """One image to the model (structured output, high effort, a declined image retried on another model): (the answer, usage). Raises
    after two failed tries. Replaced in the tests."""
    from app.extraction import FALLBACK, MODEL, _client_lazy, _content_block
    last, used = None, []
    for attempt in (1, 2):
        try:
            r = _client_lazy().beta.messages.create(
                model=MODEL, max_tokens=16000, **FALLBACK,
                system=[{"type": "text", "text": prompt, "cache_control": {"type": "ephemeral"}}],
                messages=[{"role": "user", "content": [_content_block(jpeg, "image/jpeg"), {"type": "text", "text": ask}]}],
                output_config={"effort": "high", "format": {"type": "json_schema", "schema": schema}})
            used.append({**_usage_of(r), "calls": 1})
            if r.stop_reason == "refusal":
                raise RuntimeError("the model declined this image")
            if r.stop_reason == "max_tokens":
                raise RuntimeError("the answer was cut off")
            return json.loads(next(b.text for b in r.content if b.type == "text")), add_usage(*used)
        except Exception as exc:                       # noqa: BLE001 -- retried once, then reported on the sheet
            last = exc
            logger.warning("timeslip read attempt %d failed: %r", attempt, exc)
    raise RuntimeError(f"อ่านรูปนี้ไม่สำเร็จ ({last})")


def _open(data: bytes):
    from PIL import Image, ImageOps
    im = ImageOps.exif_transpose(Image.open(BytesIO(data)))
    return im.convert("RGB") if im.mode != "RGB" else im


def fit(im):
    """At most MAX_SIDE on the long edge and MAX_PIXELS in all -- what the model reads without shrinking it itself. Never enlarged."""
    from PIL import Image
    w, h = im.size
    s = min(1.0, MAX_SIDE / max(w, h, 1), (MAX_PIXELS / max(w * h, 1)) ** 0.5)
    return im if s >= 1.0 else im.resize((max(1, int(w * s)), max(1, int(h * s))), Image.LANCZOS)


def _jpeg(im, quality: int = 88) -> bytes:
    buf = BytesIO()
    im.save(buf, "JPEG", quality=quality, optimize=True)
    return buf.getvalue()


def crop(im, box: dict):
    """A found slip out of the full-size page: its box (thousandths) MARGIN wider on every side, then turned upright."""
    w, h = im.size
    x0, x1 = sorted((max(0, min(1000, int(box.get("x0") or 0))), max(0, min(1000, int(box.get("x1") or 1000)))))
    y0, y1 = sorted((max(0, min(1000, int(box.get("y0") or 0))), max(0, min(1000, int(box.get("y1") or 1000)))))
    mx, my = max((x1 - x0) * MARGIN, 15), max((y1 - y0) * MARGIN, 15)
    left, top = int(max(0, x0 - mx) * w / 1000), int(max(0, y0 - my) * h / 1000)
    right, bottom = int(min(1000, x1 + mx) * w / 1000), int(min(1000, y1 + my) * h / 1000)
    out = im.crop((left, top, max(right, left + 1), max(bottom, top + 1)))
    turn = int(str(box.get("rotation") or "0")) % 360
    return out.rotate(-turn, expand=True) if turn else out


def part(im, span: tuple[float, float]):
    w, h = im.size
    return im.crop((0, int(h * span[0]), w, max(int(h * span[1]), int(h * span[0]) + 1)))


def _first(answer: dict) -> Optional[dict]:
    got = [s for s in (answer or {}).get("slips") or [] if isinstance(s, dict)]
    return got[0] if got else None


def _rows_by_day(slip: Optional[dict]) -> dict:
    out = {}
    for r in (slip or {}).get("rows") or []:
        try:
            day = int(r.get("day"))
        except (TypeError, ValueError):
            continue
        if 1 <= day <= 31 and day not in out:
            out[day] = {k: r.get(k) for k in ("d_in", "d_out", "n_in", "n_out", "ot", "remark", "remark_class", "off", "unsure", "crossed")}
    return out


def _good(slip: Optional[dict]) -> bool:
    return bool(slip) and slip.get("quality") == "ok" and slip.get("visible") != "partly"


def one_read(slip: Optional[dict], days: Optional[set] = None) -> dict:
    """A model's slip -> the read kept: header, rows {day: row}, the สรุป box, and the days it could not read (a bad image: all of
    `days`, else none)."""
    s = slip or {}
    days = set(DAY_ORDER) if days is None else days
    return {"quality": s.get("quality") or ("ok" if slip else "cut_off"), "variant": s.get("variant") or "unknown",
            **{k: str(s.get(k) or "") for k in ("code_printed", "code_written", "name_printed", "period_from", "period_to", "period_year",
                                                   "total_days", "total_ot_row", "total_ot_box", "remark_box")},
            "rows": _rows_by_day(s), "unread_days": [] if _good(slip) else sorted(days, key=DAY_ORDER.index)}


def merge_parts(top: Optional[dict], bottom: Optional[dict]) -> dict:
    """Read A of a slip from its two parts: the header from the top part, the สรุป box from the bottom one, rows 26..9 from the top
    and 10..25 from the bottom (the other part when its own did not see the row). A part that is not readable leaves its rows unread."""
    head, tail = one_read(top, TOP_DAYS), one_read(bottom, set(DAY_ORDER) - TOP_DAYS)
    rows = {}
    for day in DAY_ORDER:
        own, other = (head, tail) if day in TOP_DAYS else (tail, head)
        if day in own["rows"]:
            rows[day] = own["rows"][day]
        elif day in other["rows"]:
            rows[day] = other["rows"][day]
    out = {k: head[k] or tail[k] for k in ("code_printed", "code_written", "name_printed", "period_from", "period_to", "period_year")}
    out.update({k: tail[k] or head[k] for k in ("total_days", "total_ot_row", "total_ot_box", "remark_box")})
    variant = head["variant"] if head["variant"] != "unknown" else tail["variant"]
    quality = head["quality"] if head["quality"] != "ok" else tail["quality"]
    return {**out, "variant": variant, "quality": quality, "rows": rows,
            "unread_days": sorted(set(head["unread_days"]) | set(tail["unread_days"]), key=DAY_ORDER.index)}


def read_slip(im) -> tuple[dict, dict, dict]:
    """One upright slip crop -> (read A, read B, usage). A: the two parts at the most pixels the model takes; B: the whole slip at
    once, column by column -- a different image and a different way of reading, so a misread is not simply repeated (critic, 7 Dec 2026)."""
    jobs = [(fit(part(im, TOP_PART)), PROMPT_PART, "The top part of one slip: header and the first rows."),
            (fit(part(im, BOTTOM_PART)), PROMPT_PART, "The bottom part of one slip: the last rows and the สรุป box."),
            (fit(im), PROMPT_COLUMNS, "One whole slip. Read it column by column.")]
    with ThreadPoolExecutor(max_workers=3) as pool:
        got = list(pool.map(lambda j: _ask(_jpeg(j[0]), j[1], SLIP_SCHEMA, j[2]), jobs))
    a = merge_parts(_first(got[0][0]), _first(got[1][0]))
    b = one_read(_first(got[2][0]))
    return a, b, add_usage(*(g[1] for g in got))


def pair_reads(first: list[dict], second: list[dict]) -> list[tuple[dict, Optional[dict]]]:
    """The slips of two whole-image reads paired: by code, else in order."""
    def code(x):
        return slip_code(x.get("code_printed") or x.get("code_written"))
    left = list(second)
    out = []
    for s in first:
        mine = code(s)
        hit = next((x for x in left if mine and code(x) == mine), None)
        if hit is None and left and not (mine and code(left[0])):
            hit = left[0]
        if hit is not None:
            left.remove(hit)
        out.append((s, hit))
    return out


def read_image(data: bytes) -> dict:
    """One stored page (full size) -> {slips: [{pos, box, a, b}], usage, located, page}. Pass 1 finds the slips; each is cropped and
    read (read_slip). Nothing found on an image that is not plainly something else: the whole image is read both ways."""
    im = _open(data)
    usage = []
    try:
        where, u = _ask(_jpeg(fit(im)), PROMPT_LOCATE, LOCATE_SCHEMA, "Find every time slip on this image.")
        usage.append(u)
        boxes = [b for b in where.get("slips") or [] if isinstance(b, dict)]
        kind = where.get("page") or "slips"
    except Exception as exc:                          # noqa: BLE001 -- the whole image is read instead
        logger.warning("timeslip: locating slips failed: %r", exc)
        boxes, kind = [], "slips"
    if kind == "no_slips" and not boxes:
        return {"slips": [], "usage": add_usage(*usage), "located": True, "page": "no_slips"}
    out = []
    if boxes:
        boxes.sort(key=lambda b: (int(b.get("x0") or 0) // 250, int(b.get("y0") or 0)))
        for pos, box in enumerate(boxes):
            a, b, u = read_slip(crop(im, box))
            usage.append(u)
            if not box.get("whole"):                   # part of it is outside the photo: not read, never blank
                a["quality"] = "cut_off" if a["quality"] == "ok" else a["quality"]
                a["unread_days"] = list(DAY_ORDER)
            out.append({"pos": pos, "box": {k: box.get(k) for k in ("x0", "y0", "x1", "y1", "rotation")}, "a": a, "b": b})
        return {"slips": out, "usage": add_usage(*usage), "located": True, "page": "slips"}
    whole = _jpeg(fit(im))
    with ThreadPoolExecutor(max_workers=2) as pool:
        (ra, ua), (rb, ub) = pool.map(lambda p: _ask(whole, p[0], SLIP_SCHEMA, p[1]),
                                      ((PROMPT_PAGE, "Read every slip on this image."), (PROMPT_PAGE_COLUMNS,
                                                                                       "Read every slip on this image, column by column.")))
    usage += [ua, ub]
    first = [s for s in ra.get("slips") or [] if isinstance(s, dict)]
    second = [s for s in rb.get("slips") or [] if isinstance(s, dict)]
    for pos, (sa, sb) in enumerate(pair_reads(first, second)):
        out.append({"pos": pos, "box": None, "a": one_read(sa), "b": one_read(sb) if sb else None})
    return {"slips": out, "usage": add_usage(*usage), "located": False, "page": "slips" if out else "no_slips"}


# --------------------------------------------------------------------------------------------- the database
def _sb():
    from app import supabase
    return supabase


def _guard(fn):
    """A missing table (schema_v113.sql not run) is said plainly."""
    def run(*a, **k):
        try:
            return fn(*a, **k)
        except _sb().SupabaseError as exc:
            if any(x in str(exc) for x in NO_TABLE) and "timeslip_" in str(exc):
                raise TimeslipNotReady(f"ต้องรัน {NEEDS} ใน Supabase ก่อน")
            raise
    run.__name__ = fn.__name__
    run.__doc__ = fn.__doc__
    return run


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _ts(v) -> Optional[datetime]:
    if not v:
        return None
    try:
        t = datetime.fromisoformat(str(v).replace("Z", "+00:00"))
    except ValueError:
        return None
    return t if t.tzinfo else t.replace(tzinfo=timezone.utc)


EMP_COLS = "id,code,prefix,full_name,nickname,branch,position,status,start_date,end_date,pay_group"


def _employees() -> list[dict]:
    return _sb().select_all("employees", {"select": EMP_COLS, "order": "code.asc,id.asc"})


def roster_for(month: str, branch: str = BRANCH) -> list[dict]:
    """The people a pay month's ผลิต slips are for (roster), read from the database: also what the forms page prints."""
    return roster(_employees(), month, branch)


def _sheet(sheet_id: int) -> dict:
    got = _sb().select("timeslip_sheets", {"select": "*", "id": f"eq.{int(sheet_id)}", "limit": "1"})
    if not got:
        raise TimeslipError("ไม่พบชุดใบลงเวลานี้")
    return got[0]


def _ruled(slips: list[dict], sheet_id) -> list[dict]:
    """The slips as loaded, each carrying its site's hours rule (SITES day_minutes) for slip_days: "_day_minutes" and "_box_pays" are never columns
    and never written (every write names its columns)."""
    try:
        mine = site(branch_of(_sheet(sheet_id)))
    except Exception:                                   # noqa: BLE001 -- no rule: the slips are shown without the hours check
        mine = {}
    return [{**s, "_day_minutes": mine.get("day_minutes"), "_box_pays": bool(mine.get("box_pays"))} for s in slips]


def _slips(sheet_id: int) -> list[dict]:
    return _ruled(_sb().select_all("timeslip_slips", {"select": "*", "sheet_id": f"eq.{int(sheet_id)}", "order": "id.asc"}), sheet_id)


def _slip(slip_id: int) -> dict:
    got = _sb().select("timeslip_slips", {"select": "*", "id": f"eq.{int(slip_id)}", "limit": "1"})
    if not got:
        raise TimeslipError("ไม่พบใบนี้")
    return _ruled(got[:1], got[0].get("sheet_id"))[0]


def _find_sheet(month: str, branch: str = BRANCH) -> Optional[dict]:
    got = _sb().select("timeslip_sheets", {"select": "*", "month": f"eq.{month}", "branch": f"eq.{branch}", "form": f"eq.{FORM}", "limit": "1"})
    return got[0] if got else None


def _ensure_sheet(month: str, branch: str = BRANCH) -> dict:
    """The month's sheet of a branch, made the first time it is opened (a second page opening it at the same moment is harmless)."""
    have = _find_sheet(month, branch)
    if have:
        return have
    _sb().insert("timeslip_sheets", [{"month": month, "branch": branch, "form": FORM}], on_conflict="month,branch,form", ignore_duplicates=True)
    return _find_sheet(month, branch)


def branch_of(sheet: dict) -> str:
    """The branch a sheet is of (a sheet made before the column was used is สระบุรี's)."""
    return sheet.get("branch") if sheet.get("branch") in SITES else BRANCH


def scan_pages(scans: list[dict]) -> list[dict]:
    """The sheet's uploads as pages numbered from 1 across its files: [{n, name, pages, path, replace}]."""
    out = []
    for s in scans or []:
        k = int(s.get("pages") or 1)
        for i in range(k):
            out.append({"n": len(out) + 1, "name": f"{s.get('name') or 'scan'}" + (f" หน้า {i + 1}" if k > 1 else ""), "pages": k,
                        "path": f"{s['path']}/{i + 1}.jpg", "replace": s.get("replace")})
    return out


def file_pages(scans: list[dict]) -> list[list[int]]:
    out, n = [], 0
    for s in scans or []:
        k = int(s.get("pages") or 1)
        out.append(list(range(n + 1, n + k + 1)))
        n += k
    return out


def read_state(read: Optional[dict], now: Optional[float] = None) -> Optional[dict]:
    """The read as the page gets it: {state, error, at, usage, done, total}. A read still "reading" long after its last sign of life (its
    start, or the last page it got through: beat) died with the server. A long read of MAX_PAGES pages of loose slips (a locate call and
    three reads a slip, one after another) can take far longer than READ_STALE_SECONDS, and is never shown as dead while pages come in."""
    if not read:
        return None
    state, error = read.get("state") or "idle", read.get("error")
    if state == "reading":
        began = _ts(read.get("beat") or read.get("at"))
        if began and (now or time.time()) - began.timestamp() > READ_STALE_SECONDS:
            state, error = "error", "การอ่านค้าง — กด “อ่านใหม่”"
    running = state == "reading"                        # done / total: the pages of the read that runs now (28 Dec 2026), else 0
    return {"state": state, "error": error, "at": read.get("at"), "usage": read.get("usage") or add_usage(),
            "done": min(int(read.get("done") or 0), len(read.get("todo") or [])) if running else 0,
            "total": len(read.get("todo") or []) if running else 0,
            "todo": read.get("todo") or [], "pages": [{"n": p.get("n"), "error": p.get("error"), "slips": p.get("slips"), "page": p.get("page")}
                                                      for p in read.get("pages") or []]}


def read_ok(read: Optional[dict]) -> set:
    return {p.get("n") for p in (read or {}).get("pages") or [] if not p.get("error")}


def retry_pages(sheet: dict) -> list[int]:
    done = read_ok(sheet.get("read"))
    return [p["n"] for p in scan_pages(sheet.get("scans") or []) if p["n"] not in done]


def _people_by_id(employees: list[dict]) -> dict:
    return {e["id"]: {"code": e.get("code") or "", "name": _emp.with_foreign_name(e.get("full_name"), e.get("nickname"))} for e in employees}


def public_sheet(sheet: dict, slips: list[dict], employees: list[dict]) -> dict:
    """SHEET of the API: the month's sheet, its uploads and read, every slip (clerk view) and the roll call."""
    month = sheet["month"]
    people = _people_by_id(employees)
    pubs = [public_slip(s, month, people) for s in sorted(slips, key=lambda s: (s.get("page") or 0, s.get("pos") or 0, s["id"]))]
    read = read_state(sheet.get("read"))
    if read is not None:
        read["retry"] = [] if read["state"] == "reading" else retry_pages(sheet)
    start, end = period_bounds(month)
    left = [p for p in pubs if p["state"] in ("read", "clash")]
    from app import advances
    branch = branch_of(sheet)
    # who a slip can be picked for: everyone of the branch still there in the month (a driver too: a stray slip), by code
    pick = sorted(({"employee_id": e["id"], **people[e["id"]]} for e in employees if advances.listed(e, start, end, (branch,))),
                  key=lambda x: code_key(x["code"]))
    return {"id": sheet["id"], "month": month, "branch": branch, "branches": list(SITES), "label": label(month),
            "period": [start.isoformat(), end.isoformat()],
            "period_text": period_label(month), "status": sheet.get("status") or "draft", "checked_by": sheet.get("checked_by"),
            "checked_at": sheet.get("checked_at"),
            "scans": [{"n": p["n"], "name": p["name"], "pages": p["pages"]} for p in scan_pages(sheet.get("scans") or [])],
            "read": read, "slips": pubs, "roll": roll_call_of(roster(employees, month, branch), pubs), "people": pick,
            "counts": {"slips": len(pubs), "checked": sum(p["state"] == "checked" for p in pubs), "left": len(left),
                       "ready": sum(p["checkable"] for p in pubs)}}


@_guard
def month_view(month: str, today: date, branch: str = BRANCH) -> dict:
    """GET /api/attendance/slips: the month's sheet of a branch (made on first look) with its slips and roll call."""
    site(branch)
    month = check_month(month, today)
    sheet = _ensure_sheet(month, branch)
    prev, nxt = add_month(month, -1), add_month(month, 1)
    return {**public_sheet(sheet, _slips(sheet["id"]), _employees()), "prev": prev if prev >= FIRST_MONTH else None,
            "next": nxt if nxt <= add_month(month_of(today), 1) else None}


@_guard
def sheet_view(sheet_id: int) -> dict:
    sheet = _sheet(sheet_id)
    return public_sheet(sheet, _slips(sheet_id), _employees())


# --------------------------------------------------------------------------------------------- the upload and the read
def _pages_of(name: str, raw: bytes) -> list[bytes]:
    """A file -> its pages as FULL-SIZE JPEGs (up to STORE_SIDE): the slips are cropped from these, never from a 2000 px copy (critic,
    7 Dec 2026). A PDF is known by its bytes; anything else is opened as a picture. HEIC without a decoder, a spreadsheet: refused."""
    from app import cash_fuel
    if b"%PDF-" in raw[:1024]:
        try:
            import pymupdf
            doc = pymupdf.open(stream=raw, filetype="pdf")
            if doc.page_count > cash_fuel.MAX_PDF_PAGES:
                raise TimeslipError(f"{name}: PDF มี {doc.page_count} หน้า — ได้ไม่เกิน {cash_fuel.MAX_PDF_PAGES} หน้าต่อไฟล์")
            out = []
            for page in doc:
                zoom = min(STORE_SIDE / max(page.rect.width, page.rect.height, 1), 300 / 72)
                out.append(page.get_pixmap(matrix=pymupdf.Matrix(zoom, zoom), colorspace=pymupdf.csRGB).tobytes("jpeg", jpg_quality=90))
            return out
        except TimeslipError:
            raise
        except Exception:                               # noqa: BLE001
            raise TimeslipError(f"{name}: เปิด PDF นี้ไม่ได้")
    try:
        im = _open(raw)
        im.thumbnail((STORE_SIDE, STORE_SIDE))
        return [_jpeg(im, 90)]
    except Exception:                                   # noqa: BLE001 -- not a picture PIL can open (HEIC: no decoder here)
        raise TimeslipError(f"{name}: เปิดไฟล์นี้ไม่ได้ — รับเฉพาะรูป (JPG, PNG, WEBP) หรือ PDF (ไม่รับ HEIC ของ iPhone)")


def _readable(sheet: dict) -> None:
    if (read_state(sheet.get("read")) or {}).get("state") == "reading":
        raise TimeslipError("กำลังอ่านใบลงเวลาชุดก่อนอยู่ — รอให้เสร็จก่อน")


def _lock_read(sheet: dict, who: str, todo: Optional[list] = None) -> dict:
    """Marks the sheet "reading" in ONE conditional write (only if nothing changed it since it was loaded here), so two uploads, or an
    upload and อ่านใหม่, cannot both start a read (advances._lock_read). Its "at" is the token of this read."""
    now = _now()
    prev = sheet.get("read") or {}
    read = {"state": "reading", "error": None, "at": now, "pages": prev.get("pages") or [], "usage": prev.get("usage") or add_usage(),
            "todo": todo or [], "by": who}
    match = {"id": f"eq.{int(sheet['id'])}", "updated_at": f"eq.{sheet['updated_at']}" if sheet.get("updated_at") else "is.null"}
    if not _sb().update("timeslip_sheets", match, {"read": read, "updated_at": now}):
        _readable(_sheet(sheet["id"]))
        raise TimeslipError("ชุดนี้เพิ่งเปลี่ยน — ลองอีกครั้ง")
    return read


def _start_read(sheet_id: int, ns: list[int], token: str, start_thread: bool) -> None:
    if start_thread:
        threading.Thread(target=run_read, args=(int(sheet_id), ns, token), name=f"timeslip-read-{sheet_id}", daemon=True).start()


def _not_read_yet(scans: list[dict], done: set, files: list[tuple[str, str]]) -> None:
    """Refuses a file (name, sha256) already on the sheet that a read got through: never read (and paid for) twice."""
    spans = file_pages(scans)
    at = {s.get("sha256"): i for i, s in enumerate(scans)}
    for name, h in files:
        i = at.get(h)
        if i is not None and any(n in done for n in spans[i]):
            raise TimeslipError(f"{name}: อัปโหลดไฟล์นี้ไปแล้ว — ไม่อ่านซ้ำ")


@_guard
def add_scan(sheet_id: int, files: list[tuple[str, bytes]], who: str, replace: Optional[int] = None, start_thread: bool = True,
             hold: bool = False) -> dict:
    """POST /api/attendance/slips/{id}/scan: photos / PDFs stored full size (private bucket), read in the background. Any number of
    files and pages. replace = the slip a "ถ่ายใหม่" photo is for: the new read takes its place. Refused: a read still running, a file
    already on the sheet (sha256) that a read got through. A late upload puts a checked sheet back to draft.
    hold = a part of a big drop that is not its last: stored and put on the sheet marked "held", no read starts and the sheet's status
    stays. The next upload without hold reads its own files AND every held page no read got through, in one read."""
    sb = _sb()
    sheet = _sheet(sheet_id)
    _readable(sheet)
    if not files:
        raise TimeslipError("ยังไม่ได้เลือกไฟล์")
    if hold and replace is not None:
        raise TimeslipError("รูปถ่ายใหม่ของใบเดียว ส่งครั้งเดียว")
    if replace is not None:
        old = _slip(replace)
        if old["sheet_id"] != int(sheet_id):
            raise TimeslipError("ใบที่จะแทนไม่ได้อยู่ในชุดนี้")
    scans = list(sheet.get("scans") or [])
    spans = file_pages(scans)
    done = read_ok(sheet.get("read"))
    at = {s.get("sha256"): i for i, s in enumerate(scans)}
    seen: set = set()
    new = []
    for name, raw in files:
        h = hashlib.sha256(raw).hexdigest()
        if h in seen:
            raise TimeslipError(f"{name}: เลือกไฟล์เดียวกันมาสองครั้ง")
        seen.add(h)
        old = at.get(h)
        _not_read_yet(scans, done, [(name, h)])
        pages = _pages_of(name, raw)
        if old is not None and len(pages) != len(spans[old]):
            raise TimeslipError(f"{name}: จำนวนหน้าไม่เท่าเดิม — กด “อ่านใหม่” แทน")
        new.append((old, name, h, pages))
    touched = []
    for old, name, h, pages in new:                    # the full-size pages are stored before the lock: a slow upload holds nothing
        path = f"timeslip/{int(sheet_id)}/{h[:24]}"
        for i, data in enumerate(pages, start=1):
            sb.storage_upload(f"{path}/{i}.jpg", data, "image/jpeg", upsert=True, bucket=sb.PRIVATE_BUCKET)
    sheet = _sheet(sheet_id)
    _readable(sheet)
    scans = list(sheet.get("scans") or [])
    at = {s.get("sha256"): i for i, s in enumerate(scans)}
    _not_read_yet(scans, read_ok(sheet.get("read")), [(name, h) for _, name, h, _ in new])   # a read of it may have ended meanwhile
    for _, name, h, pages in new:
        if h in at and int(scans[at[h]].get("pages") or 1) != len(pages):
            raise TimeslipError(f"{name}: จำนวนหน้าไม่เท่าเดิม — กด “อ่านใหม่” แทน")
    # the parts of this drop stored before (held): their pages no read got through join this read, and they are held no more
    done = read_ok(sheet.get("read"))
    again = {at[h] for _, _n, h, _p in new if h in at}
    waiting = [] if hold else [n for i, sc in enumerate(scans) if sc.get("held") and i not in again for n in file_pages(scans)[i] if n not in done]
    if not hold:
        scans = [{k: v for k, v in sc.items() if k != "held"} for sc in scans]
    for old, name, h, pages in new:
        entry = {"path": f"timeslip/{int(sheet_id)}/{h[:24]}", "name": (name or "scan")[:120], "sha256": h, "pages": len(pages), "by": who,
                 "at": _now(), **({"replace": int(replace)} if replace is not None else {}), **({"held": True} if hold else {})}
        i = at.get(h)
        if i is None:
            scans.append(entry)
            touched.append(len(scans) - 1)
        else:
            scans[i] = entry
            touched.append(i)
    if hold:                                            # stored only: written if nothing changed the sheet meanwhile (as _lock_read)
        match = {"id": f"eq.{int(sheet_id)}", "updated_at": f"eq.{sheet['updated_at']}" if sheet.get("updated_at") else "is.null"}
        if not sb.update("timeslip_sheets", match, {"scans": scans, "updated_at": _now()}):
            _readable(_sheet(sheet_id))
            raise TimeslipError("ชุดนี้เพิ่งเปลี่ยน — ลองอีกครั้ง")
        return {"held": sum(len(x[3]) for x in new)}
    spans = file_pages(scans)
    ns = sorted({n for i in touched for n in spans[i]} | set(waiting))
    read = _lock_read(sheet, who, ns)
    try:
        sb.update("timeslip_sheets", {"id": f"eq.{int(sheet_id)}"}, {"scans": scans, "status": "draft", "updated_at": read["at"]})
    except Exception:
        try:                                            # the read never began: the sheet goes back to its last read
            sb.update("timeslip_sheets", {"id": f"eq.{int(sheet_id)}", "updated_at": f"eq.{read['at']}"}, {"read": sheet.get("read"), "updated_at": _now()})
        except Exception:                               # noqa: BLE001 -- shown as a read that died, after READ_STALE_SECONDS
            logger.exception("timeslip: putting back the read of sheet %s", sheet_id)
        raise
    _start_read(sheet_id, ns, read["at"], start_thread)
    return {"read": {"state": "reading"}, "pages": len(ns)}


@_guard
def reread(sheet_id: int, who: str, start_thread: bool = True) -> dict:
    """POST /api/attendance/slips/{id}/reread (อ่านใหม่): the pages no read got through, read again. Nothing is uploaded."""
    sheet = _sheet(sheet_id)
    _readable(sheet)
    ns = retry_pages(sheet)[:MAX_PAGES]
    if not ns:
        raise TimeslipError("ไม่มีหน้าที่ต้องอ่านใหม่")
    read = _lock_read(sheet, who, ns)
    _start_read(sheet_id, ns, read["at"], start_thread)
    return {"read": {"state": "reading"}, "pages": len(ns)}


def _store_page(sheet: dict, n: int, got: dict, replace: Optional[int], employees: list[dict], existing: list[dict]) -> int:
    """The slips found on one page written (one row each, by page and place); a slip read before at the same place keeps her fixes and
    the person she picked. Returns how many."""
    sb = _sb()
    month = sheet["month"]
    have = {(s["page"], s["pos"]): s for s in existing}
    target = next((s for s in existing if replace is not None and s["id"] == int(replace)), None)
    found = got.get("slips") or []
    for x in found:
        slip = combine(x["a"], x.get("b"), month)
        who = identify({**x["a"], "code_printed_b": (x.get("b") or {}).get("code_printed"),
                        "code_written_b": (x.get("b") or {}).get("code_written")}, employees, month, branch_of(sheet))
        old = have.get((n, x["pos"]))
        if old and old.get("match") == "picked":
            who = {**who, "employee_id": old["employee_id"], "match": "picked", "why": None}
        row = placed(slip, who, month)
        if replace is not None and (len(found) == 1 or (who.get("employee_id") and who["employee_id"] == (target or {}).get("employee_id"))):
            # a ถ่ายใหม่ photo replaces its one slip: the only slip on the page, or the one read as that slip's person -- never a
            # neighbour lying beside it (it would take over the old slip's person and her fixes)
            row["summary"]["replaces"] = int(replace)
        values = {**row, "box": x.get("box"), "updated_by": SYSTEM_WHO[1], "updated_at": _now()}
        if old:
            sb.update("timeslip_slips", {"id": f"eq.{old['id']}"}, values)
        else:
            sb.insert("timeslip_slips", [{**values, "sheet_id": sheet["id"], "page": n, "pos": x["pos"], "edits": {}}],
                      on_conflict="sheet_id,page,pos", ignore_duplicates=True)
    return len(got.get("slips") or [])


def _settle(sheet: dict) -> None:
    """One person found more than once (resolve), written."""
    for sid, values in resolve(_slips(sheet["id"]), sheet["month"]):
        _sb().update("timeslip_slips", {"id": f"eq.{sid}"}, {**values, "updated_at": _now()})


_BEAT_LOCK = threading.Lock()                          # two pages are read at a time: each one's beat is counted


def _beat(sheet_id: int, token: Optional[str]) -> None:
    """One page of a read done: the read is alive (read_state counts READ_STALE_SECONDS from here). Only this read's own, still
    "reading"; never fails the read."""
    try:
        with _BEAT_LOCK:
            read = dict(_sheet(sheet_id).get("read") or {})
            if read.get("state") != "reading" or (token is not None and read.get("at") != token):
                return
            read["beat"] = _now()
            read["done"] = int(read.get("done") or 0) + 1   # the card says "กำลังอ่าน 3 จาก 15 หน้า" (owner, 28 Dec 2026)
            _sb().update("timeslip_sheets", {"id": f"eq.{int(sheet_id)}"}, {"read": read})
    except Exception:                                   # noqa: BLE001 -- a missed beat only shortens the time before "ค้าง"
        logger.exception("timeslip: the beat of the read of sheet %s", sheet_id)


def run_read(sheet_id: int, ns: list[int], token: Optional[str] = None) -> None:
    """The background read of some pages: each page's slips found and read (read_image), stored, then one person twice settled. Any
    failure is written on the sheet. token = the "at" of the read this thread belongs to: a newer read began -> nothing is written."""
    sb = _sb()

    def mine(sheet: dict) -> bool:
        return token is None or (sheet.get("read") or {}).get("at") == token
    try:
        sheet = _sheet(sheet_id)
        pages = {p["n"]: p for p in scan_pages(sheet.get("scans") or [])}

        def one(n):
            try:
                return {"n": n, **read_image(sb.storage_download(pages[n]["path"], bucket=sb.PRIVATE_BUCKET))}
            except Exception as exc:                    # noqa: BLE001 -- one page that fails does not sink the others
                return {"n": n, "slips": [], "usage": add_usage(), "error": str(exc)[:300]}
            finally:
                _beat(sheet_id, token)

        with ThreadPoolExecutor(max_workers=2) as pool:
            got = list(pool.map(one, ns))
        sheet = _sheet(sheet_id)
        if not mine(sheet):
            logger.warning("timeslip: the read of sheet %s is dropped (a newer read began)", sheet_id)
            return
        employees = _employees()
        existing = _slips(sheet_id)
        summary = []
        for g in got:
            found = 0
            if not g.get("error"):
                found = _store_page(sheet, g["n"], g, pages[g["n"]].get("replace"), employees, existing)
            summary.append({"n": g["n"], "error": g.get("error"), "slips": found, "page": g.get("page"), "located": g.get("located"),
                            "usage": g.get("usage")})
        _settle(sheet)
        read = dict(sheet.get("read") or {})
        all_pages = [p for p in read.get("pages") or [] if p.get("n") not in ns] + summary
        errors = [f"หน้า {p['n']}: {p['error']}" for p in summary if p.get("error")]
        read.update({"state": "error" if errors and len(errors) == len(summary) else "done", "error": " · ".join(errors) or None,
                     "pages": sorted(all_pages, key=lambda p: p["n"]), "todo": [],
                     "usage": add_usage(read.get("usage"), *(p.get("usage") for p in summary)), "done_at": _now()})
        sb.update("timeslip_sheets", {"id": f"eq.{int(sheet_id)}"}, {"read": read, "status": "draft", "updated_at": _now()})
    except Exception as exc:                            # noqa: BLE001 -- said on the sheet, never lost in a thread
        logger.exception("timeslip: reading sheet %s", sheet_id)
        try:
            sheet = _sheet(sheet_id)
            if mine(sheet):
                cur = dict(sheet.get("read") or {})
                cur.update({"state": "error", "error": f"อ่านใบลงเวลาไม่สำเร็จ ({str(exc)[:200]})", "done_at": _now()})
                sb.update("timeslip_sheets", {"id": f"eq.{int(sheet_id)}"}, {"read": cur, "updated_at": _now()})
        except Exception:                               # noqa: BLE001
            logger.exception("timeslip: could not record the read error of sheet %s", sheet_id)


@_guard
def scan_image(sheet_id: int, n: int) -> bytes:
    sb = _sb()
    pages = {p["n"]: p for p in scan_pages(_sheet(sheet_id).get("scans") or [])}
    if int(n) not in pages:
        raise TimeslipError("ไม่พบหน้านี้")
    return sb.storage_download(pages[int(n)]["path"], bucket=sb.PRIVATE_BUCKET)


@_guard
def slip_image(slip_id: int) -> bytes:
    """One slip cut out of its page and turned upright (the clerk checks its rows beside it); the whole page when it was not located."""
    slip = _slip(slip_id)
    data = scan_image(slip["sheet_id"], slip["page"])
    if not slip.get("box"):
        return data
    im = crop(_open(data), slip["box"])
    im.thumbnail((1800, 1800))
    return _jpeg(im, 85)


# --------------------------------------------------------------------------------------------- the bookkeeper's fixes
def slip_changes(slip: dict, body: dict, month: str, employees: list[dict], branch: str = BRANCH) -> dict:
    """PATCH body -> the columns to write (pure). One change at a time:
      {day, field, value}   her value for a cell (checked like the paper's: a time, whole OT hours, a remark class)
      {day, field, ok:true} ตรงกับรูป: the value shown is right (refused when it is not a clean value)
      {marks: {day: work|off}} a slip marked on the date numbers: มา / หยุด of each date given (marks_view), all at once
      {day, blank:true}     nothing is written on that day (a bad photo's row she read herself)
      {day, rest:true}      the cells of that day she has not typed are blank (a bad photo's row: what she typed is all there is)
      {sum, value}          a figure of the สรุป box
      {employee_id}         she picks the person (match picked); null takes it back
      {variant}             the slip's form (day_night | shift12), for a header that was not read
      {release:true}        a slip held for its written month or header is this month's after all
      {keep:true}           of two different slips of one person, this one is right
      {drop:true}           not used (a stray page, someone else's slip)
      {checked:true}        this slip is checked (only when nothing is left on it)"""
    body = body or {}
    edits = dict(slip.get("edits") or {})
    s = dict(slip.get("summary") or {})
    if "marks" in body:                               # {marks: {day: work | off}}: his มา / หยุด of a slip marked on the date numbers
        marks = body["marks"]
        if not isinstance(marks, dict) or not marks:
            raise TimeslipError("ไม่มีวันที่ให้บันทึก")
        if not marks_view(slip, slip_days(slip, month))["on"]:
            raise TimeslipError("ใบนี้มีเวลาในตาราง — แก้ที่ช่องเวลา")
        for k, v in marks.items():
            try:
                day = int(k)
            except (TypeError, ValueError):
                raise TimeslipError("วันที่ไม่ถูกต้อง")
            if day not in DAY_ORDER or row_date(day, month) is None:
                raise TimeslipError("วันที่นี้ไม่มีในรอบ")
            if v not in MARKS:
                raise TimeslipError("แต่ละวันเป็น มา หรือ หยุด")
            for old_key in [x for x in edits if x.split(".", 1)[0] == str(day)]:
                edits.pop(old_key)
            edits[f"{day}.mark"] = v
        return {"edits": edits}
    if "day" in body:
        try:
            day = int(body["day"])
        except (TypeError, ValueError):
            raise TimeslipError("วันที่ไม่ถูกต้อง")
        if day not in DAY_ORDER:
            raise TimeslipError("วันที่ไม่ถูกต้อง")
        if row_date(day, month) is None and not body.get("blank"):      # a row written on a day the period has not: only cleared
            raise TimeslipError("วันที่นี้ไม่มีในรอบ")
        if body.get("blank"):
            for k in [k for k in edits if k.split(".", 1)[0] == str(day)]:
                edits.pop(k)
            edits[f"{day}.blank"] = True
            return {"edits": edits}
        if body.get("rest"):                                          # ที่เหลือว่าง: the cells she has not typed are blank on the paper
            edits.pop(f"{day}.blank", None)
            if f"{day}.remark" not in edits:
                edits.setdefault(f"{day}.remark_class", "none")
            for f in FIELDS:
                edits.setdefault(f"{day}.{f}", "")
            return {"edits": edits}
        field = body.get("field")
        if field not in FIELDS + ("remark_class",):
            raise TimeslipError("ช่องไม่ถูกต้อง")
        edits.pop(f"{day}.blank", None)
        if body.get("ok"):
            view = next((d for d in slip_days(slip, month) if d["day"] == day), None)
            cell = (view or {}).get("cells", {}).get(field) if field != "remark_class" else None
            if field == "remark_class":
                value = (view or {}).get("remark_class") or "none"
            elif cell is None:
                value = ""
            else:
                value, clean = norm(field, cell["value"])
                if not clean:
                    raise TimeslipError("ค่าที่อ่านได้ใช้ไม่ได้ — พิมพ์ค่าเอง")
        else:
            value = body.get("value")
            if field == "remark_class":
                if value not in REMARK_CLASSES:
                    raise TimeslipError("ประเภทหมายเหตุไม่ถูกต้อง")
            else:
                value, clean = norm(field, value)
                if not clean:
                    raise TimeslipError("เวลาไม่ถูกต้อง (เช่น 07:00)" if field in TIME_FIELDS else "OT เป็นชั่วโมงเต็ม 0-12")
        if field in TIME_FIELDS and re.fullmatch(r"\d\d:\d\d", str(value or "")):
            # the other end of this shift as it now stands (his value, else what was read): the same time is refused
            other = {"d_in": "d_out", "d_out": "d_in", "n_in": "n_out", "n_out": "n_in"}[field]
            view = next((d for d in slip_days(slip, month) if d["day"] == day), None)
            if ((view or {}).get("cells", {}).get(other) or {}).get("value") == value:
                raise TimeslipError(f"วันที่ {day}: {SAME_TIME}")
        edits[f"{day}.{field}"] = value
        return {"edits": edits}
    if "sum" in body:
        if body["sum"] not in SUM_FIELDS:
            raise TimeslipError("ช่องไม่ถูกต้อง")
        value, clean = norm_count(body.get("value"))
        if not clean:
            raise TimeslipError("ใส่เป็นตัวเลข")
        edits[f"sum.{body['sum']}"] = value
        return {"edits": edits}
    if "employee_id" in body:
        eid = body["employee_id"]
        if not eid:
            return {"employee_id": None, "match": "none"}
        e = next((x for x in employees if x["id"] == eid), None)
        if not e:
            raise TimeslipError("ไม่พบพนักงานคนนี้")
        out = {"employee_id": eid, "match": "picked"}
        if slip.get("state") == "held" and s.get("held") in NOT_HERE_ALL and (e.get("code") or "").upper().startswith(f"SB-{site(branch)['prefix']}"):
            s.pop("held", None)
            out.update(state="read", summary=s)
        return out
    if "variant" in body:
        if body["variant"] not in VARIANTS:
            raise TimeslipError("แบบใบไม่ถูกต้อง")
        out = {"variant": body["variant"]}
        if slip.get("state") == "held" and (s.get("held") or "").startswith("อ่านหัวตาราง"):
            s.pop("held", None)
            out.update(state="read", summary=s)
        return out
    if body.get("release"):
        if slip.get("state") != "held" or s.get("held") in NOT_HERE_ALL or (s.get("held") or "").startswith("อ่านหัวตาราง"):
            raise TimeslipError("ปล่อยใบนี้ไม่ได้")
        s.pop("held", None)
        s.pop("dropped", None)
        s["released"] = True
        return {"state": "read", "summary": s}
    if body.get("drop"):
        s.update(held=DROPPED, dropped=True)
        return {"state": "held", "summary": s}
    if body.get("checked"):
        if slip.get("state") != "read":
            raise TimeslipError("ใบนี้ตรวจไม่ได้ในตอนนี้")
        todo = problems(slip, slip_days(slip, month))
        if todo:
            raise TimeslipError("ยังมีที่ต้องแก้: " + " · ".join(todo))
        return {"state": "checked"}
    raise TimeslipError("ไม่มีอะไรเปลี่ยน")


@_guard
def update_slip(slip_id: int, body: dict, who: str) -> dict:
    """PATCH /api/attendance/slips/{slip_id}: one fix, saved at once (slip_changes). A change to a checked slip's cells puts it back to
    read: it is checked again. {keep:true} settles a clash: the other slips of that person are set aside."""
    sb = _sb()
    slip = _slip(slip_id)
    sheet = _sheet(slip["sheet_id"])
    employees = _employees()
    body = body or {}
    if body.get("keep"):
        if slip.get("state") != "clash":
            raise TimeslipError("ใบนี้ไม่ได้ซ้ำกับใบอื่น")
        for other in _slips(sheet["id"]):
            if other["id"] != slip["id"] and other.get("employee_id") == slip.get("employee_id") and other["state"] in LIVE:
                sb.update("timeslip_slips", {"id": f"eq.{other['id']}"}, {"state": "replaced", "updated_by": who, "updated_at": _now()})
        values = {"state": "read"}
    else:
        values = slip_changes(slip, body, sheet["month"], employees, branch_of(sheet))
        if slip.get("state") == "checked" and "state" not in values:
            values["state"] = "read"
    values.update({"updated_by": who, "updated_at": _now()})
    got = sb.update("timeslip_slips", {"id": f"eq.{int(slip_id)}"}, values)
    if not got:
        raise TimeslipError("ไม่พบใบนี้")
    if "employee_id" in values:
        _settle(sheet)
    if got[0].get("state") != "checked" and sheet.get("status") == "checked":
        sb.update("timeslip_sheets", {"id": f"eq.{sheet['id']}"}, {"status": "draft", "updated_at": _now()})
    return public_slip(_slip(slip_id), sheet["month"], _people_by_id(employees))


def check_problems(sheet: dict, slips: list[dict]) -> Optional[str]:
    """Why ตรวจใบลงเวลาครบ cannot close the month's sheet yet (pure), or None: a read still running, pages no read got through (their
    slips would be missing), a slip with something left on it (unsure cells, nobody known, a clash, a bad photo)."""
    if (read_state(sheet.get("read")) or {}).get("state") == "reading":
        return "กำลังอ่านใบลงเวลาอยู่ — รอให้อ่านเสร็จก่อน"
    unread = retry_pages(sheet)
    if unread:
        return f"ยังมี {len(unread)} หน้าที่อ่านไม่ได้ (หน้า {', '.join(str(n) for n in unread)}) — กด “อ่านใหม่”"
    left = [s for s in slips if s["state"] in ("read", "clash") and problems(s, slip_days(s, sheet["month"]))]
    if left:
        return f"ยังมี {len(left)} ใบที่ต้องแก้ก่อน"
    return None


@_guard
def mark_checked(sheet_id: int, who: str) -> dict:
    """POST /api/attendance/slips/{id}/checked (ตรวจใบลงเวลาครบ): every slip with nothing left on it becomes checked -- from now on
    its rows reach the timetable (slips_for) -- and, when no slip is left to fix, the sheet is checked. Slips still to fix stay as they
    are; the answer says how many."""
    sb = _sb()
    sheet = _sheet(sheet_id)
    if (read_state(sheet.get("read")) or {}).get("state") == "reading":
        raise TimeslipError("กำลังอ่านใบลงเวลาอยู่ — รอให้อ่านเสร็จก่อน")
    slips = _slips(sheet_id)
    month = sheet["month"]
    done = 0
    for s in slips:
        if s["state"] == "read" and not problems(s, slip_days(s, month)):
            sb.update("timeslip_slips", {"id": f"eq.{s['id']}", "state": "eq.read"}, {"state": "checked", "updated_by": who, "updated_at": _now()})
            s["state"] = "checked"
            done += 1
    why = check_problems(sheet, slips)
    if why is None:
        sb.update("timeslip_sheets", {"id": f"eq.{int(sheet_id)}"}, {"status": "checked", "checked_by": who, "checked_at": _now(), "updated_at": _now()})
    return {"checked": done, "why": why, "sheet": sheet_view(sheet_id)}


# --------------------------------------------------------------------------------------------- for the timetable (app/timeslip_check.py)
def slips_for(month: str, branch: str = BRANCH) -> dict:
    """The CHECKED slips of a pay month, in a plain shape for app/timeslip_check.attach (it never reads the tables itself):

      {"month": "2026-12", "ready": bool (False: schema_v113 not run -- no error), "sheet_id": int | None,
       "status": "none" | "draft" | "checked", "checked_at": iso | None, "acks": the owner's ดูแล้ว ticks {item key: {by, at}},
       "slips": [{"slip_id", "employee_id", "code", "name", "page", "pos", "state": "checked",
                  "variant": "day_night" (d_* = กลางวัน, n_* = กลางคืน) | "shift12" (d_* = กะที่ 1, n_* = กะที่ 2 ต่อกะ = ควบกะ),
                  "uniform": bool (every written row the same to the minute),
                  "summary": {"total_days": int | None, "total_ot": int | None (สรุป box), "total_ot_row": int | None (รวม row), "remark": str},
                  "rows": [{"date": "YYYY-MM-DD", "day": int (as printed), "status": "written" | "blank" | "off" | "unread",
                            "d_in", "d_out", "n_in", "n_out": "HH:MM" | "" (blank or marked off) | the text read when not sure ("?" if blank),
                            "ot": int | str (not sure), "remark": str (verbatim), "remark_class": one of REMARK_CLASSES,
                            "marked_off": bool ("–" / หยุด), "sure": {field: bool}, "unsure": [field]}, ... every date of the period,
                           paper order], "days": the same list}],
       "pending": [{"slip_id", "employee_id", "code", "name", "state", "variant"}]}   -- read, not checked yet: "ใบ: ยังไม่ตรวจ", no
                                                                                        recommendation (state read | clash | held)

    A slip counts once the bookkeeper has checked it (state checked); twins, replaced and held slips never come. Months before
    FIRST_MONTH have no sheet."""
    empty = {"month": month, "ready": True, "sheet_id": None, "status": "none", "checked_at": None, "acks": {}, "slips": [], "pending": []}
    if not valid_month(month) or month < site(branch)["first"]:
        return empty
    sb = _sb()
    try:
        sheet = _find_sheet(month, branch)
        if not sheet:
            return empty
        slips = _slips(sheet["id"])
        employees = _employees() if slips else []
    except sb.SupabaseError as exc:
        if any(x in str(exc) for x in NO_TABLE):
            return {**empty, "ready": False}
        raise
    people = _people_by_id(employees)
    return {**empty, "sheet_id": sheet["id"], "status": sheet.get("status") or "draft", "checked_at": sheet.get("checked_at"),
            "acks": sheet.get("acks") if isinstance(sheet.get("acks"), dict) else {},
            "slips": [plain_slip(s, month, people) for s in slips if s["state"] == "checked" and s.get("employee_id")],
            "pending": [{"slip_id": s["id"], "employee_id": s.get("employee_id"), "code": (people.get(s.get("employee_id")) or {}).get("code") or s.get("code_read"),
                         "name": (people.get(s.get("employee_id")) or {}).get("name") or s.get("name_read"), "state": s["state"],
                         "variant": s.get("variant"), "hold": (s.get("summary") or {}).get("held")}
                        for s in slips if s["state"] in ("read", "clash") or (s["state"] == "held" and s.get("employee_id") and not _set_aside(s))]}


def _set_aside(slip: dict) -> bool:
    """A held slip that holds nobody's timetable: another branch's / form's (NOT_HERE), or one the clerk does not use (DROPPED) -- a stray
    copy must never grey out the person's real, checked slip."""
    s = slip.get("summary") or {}
    return s.get("held") in NOT_HERE_ALL + (DROPPED,) or bool(s.get("dropped"))


def roll_call(month: str, branch: str = BRANCH) -> dict:
    """The roll call of a pay month (roll_call_of) on its own, for the pay page or the timetable card. Fails soft: {} when the
    tables are not there yet or the month has no sheet."""
    if not valid_month(month) or month < site(branch)["first"]:
        return {}
    sb = _sb()
    try:
        sheet = _find_sheet(month, branch)
        if not sheet:
            return {}
        employees = _employees()
        people = _people_by_id(employees)
        pubs = [public_slip(s, month, people) for s in _slips(sheet["id"])]
    except sb.SupabaseError as exc:
        if any(x in str(exc) for x in NO_TABLE):
            return {}
        raise
    return {**roll_call_of(roster(employees, month, branch), pubs), "status": sheet.get("status") or "draft", "sheet_id": sheet["id"]}
