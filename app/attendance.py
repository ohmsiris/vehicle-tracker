"""
เวลาทำงาน -- the fingerprint machine's report turned into shifts, and the owner's decision on every day that needs one
(attendance_punches / attendance_reviews / attendance_uploads, schema_v26.sql).

The machine exports an .xls whose sheet "รายงานบันทึกเวลา" holds, per person, the scans of each day of a pay period (the 26th to the 25th). Only the
scans are read from it. Which scans belong together is worked out here, from the scans alone, because people move between day and night shifts:
a night shift is a scan one evening and one next morning, so the scans of a person are laid in a row and paired up (pair_shifts) whatever the date.
A shift belongs to the day it STARTED. A scan that finds no partner is a single scan (สแกนขาเดียว); the owner decides what each one is worth.

What is flagged for the owner (review_flag):
  single  a scan with no partner                         -- every role
  short   worked less than the shift minus 10 minutes    -- ผลิต only (the one role with a fixed shift); never an automatic pay cut
  twice   two complete shifts on one day, 1.5 shifts long -- free hours only (drivers, เด็กรถ): ควบกะ (2 days) or one day, the owner says
The shift is 12 hours at Saraburi and 9 at Kaeng Khoi (where 3 hours of OT follow). Everyone else (ช่าง, drivers, clerks ...) has free hours: their hours are shown, and only single scans are flagged.
The owner's choices (DECISIONS): อนุมัติ / ค่าแรงครึ่งวัน / ค่าแรงเต็ม + ใบเตือน + หักเงิน / ไม่จ่าย. The first FREE_SINGLES single scans of a month come with a
suggestion of ค่าแรงครึ่งวัน; from the next one on there is no suggestion -- the owner decides. Nothing is ever decided automatically: a suggestion
becomes a decision only when it is accepted (one at a time, or with "ใช้ตามข้อเสนอทั้งหมด").

Pure rules (parse_report, pair_shifts, build_month ...) are unit-tested; the database calls are thin. Same HR_PIN lock as พนักงาน.
"""
import logging
import contextvars
import re
import time
import uuid
from datetime import date, datetime, timedelta
from typing import Optional

from app import employees, supabase

logger = logging.getLogger("attendance")

DECISIONS = {"approve": "อนุมัติ", "half": "ค่าแรงครึ่งวัน", "full_penalty": "ค่าแรงเต็ม + ใบเตือน + หักเงิน", "unpaid": "ไม่จ่าย",
             "double": "ควบกะ (จ่าย 2 วัน)"}     # owner, 29 Nov 2026 (SB-FR008 14/11): a ควบกะ the scans do not show -- twice the pay
FRACTION = {"approve": 1.0, "half": 0.5, "full_penalty": 1.0, "unpaid": 0.0, "double": 2.0}      # how much of a day's wage each decision pays
# Who gets ควบกะ (2 days) by the scans alone, from the pay month DOUBLE_SINCE on (owner, 29 Dec 2026, SB-FR013's long event days whose
# OT was already paid in cash): "no other person other than หัวหน้างาน or kk prod on midmonth and end month should be allowed that unless
# i tick". แก่งคอย's ผลิต teams swap day and night on the 1st and the 16th. Anyone else's long day is one day, marked d["ask_two"]
# ("2 กะ?") for him to press ควบกะ on; his decision wins for everyone, on any day.
DOUBLE_SINCE = "2026-12"
DOUBLE_POSITION = "หัวหน้างาน"
SWAP_TEAM = ("แก่งคอย", "ผลิต")
SWAP_DAYS = (1, 16)
FREE_HOURS = ("เด็กรถ", "พนักงานขับรถ")       # irregular hours: no shift time can be set, nothing is checked for length, no overtime
FLAGS = ("single", "short", "twice")              # the flags the owner decides (review_flag); a day with one waits for the decision
FIXED_POSITIONS = {"ผลิต"}                         # the roles with a fixed shift: their short days are flagged
OT_BRANCH = "แก่งคอย"                                  # the branch whose ผลิต are paid overtime for what they work past the shift
SHIFT_MINUTES = {"สระบุรี": 12 * 60, "แก่งคอย": 9 * 60}   # a ผลิต shift by branch: Kaeng Khoi's 9 hours are followed by 3 hours of OT (paid apart), Saraburi works 12 with none
DEFAULT_SHIFT = 12 * 60
LATE_GRACE = 10                                    # minutes of the shift that may be missing before a day is "short"
MINOR_SHORT = 20                                   # a short day missing at most this many minutes is still asked about, but shown quieter
                                                   # (owner, 27 Nov 2026: people scanning out about 19:50 -- flag it, less strongly than a single scan)
FREE_SINGLES = 3                                   # single scans a month that come with the "half a day" suggestion
DUP_GAP = timedelta(minutes=30)                    # a second scan this soon after the first is the same scan pressed twice
MAX_SHIFT = timedelta(hours=19)                    # two scans further apart than this are not one shift (a long day, e.g. 03:45 to 20:45, is possible)
MAX_UPLOAD = 8 * 1024 * 1024
SHEET = "รายงานบันทึกเวลา"
NEEDS_V27 = "ยังตั้งเวลาทำงานรายคนไม่ได้ — ต้องรันไฟล์ schema_v27.sql ใน Supabase ก่อน"
CLOCK_RE = re.compile(r"^(\d{1,2}):(\d{2})(?::\d{2})?$")
NEEDS_V26 = "ยังใช้เวลาทำงานไม่ได้ — ต้องรันไฟล์ schema_v26.sql ใน Supabase ก่อน"
MONTH_RE = re.compile(r"^(\d{4})-(\d{2})$")
PERIOD_RE = re.compile(r"(\d{4}-\d{2}-\d{2})\s*~\s*(\d{4}-\d{2}-\d{2})")
TIME_RE = re.compile(r"(\d{2}):(\d{2})")

employees.REFERENCED_BY.append(("attendance_punches", "employee_id"))       # an employee with scans or decisions can only be "ลาออก", never deleted
employees.REFERENCED_BY.append(("attendance_reviews", "employee_id"))


class InvalidAttendance(employees.InvalidEmployee):
    """User-fixable problem; str() is a Thai message safe to show."""


# ------------------------------------------------------------------ pay months
def pay_month_of(day: date) -> str:
    """The pay month a date falls in, named by the month of its 25th: 26 Aug .. 25 Sep is "2026-09"."""
    y, m = (day.year + (day.month == 12), day.month % 12 + 1) if day.day >= 26 else (day.year, day.month)
    return f"{y:04d}-{m:02d}"


def parse_month(value) -> str:
    m = MONTH_RE.match(str(value or "").strip())
    if not m or not 1 <= int(m.group(2)) <= 12 or not 1950 <= int(m.group(1)) < 2400:
        raise InvalidAttendance("เดือนไม่ถูกต้อง (ใช้ ค.ศ. เช่น 2026-09)")
    return f"{m.group(1)}-{m.group(2)}"


def month_range(month: str) -> tuple[date, date]:
    """'2026-09' -> (2026-08-26, 2026-09-25)."""
    y, m = int(month[:4]), int(month[5:7])
    py, pm = (y, m - 1) if m > 1 else (y - 1, 12)
    return date(py, pm, 26), date(y, m, 25)


# ------------------------------------------------------------------ reading the machine's report
def parse_report(data: bytes) -> dict:
    """{start, end, people: [{code, name, punches: [datetime]}]} from the machine's .xls. Raises InvalidAttendance in Thai."""
    try:
        import xlrd
    except ImportError:                                                  # pragma: no cover
        raise InvalidAttendance("เซิร์ฟเวอร์ยังไม่มีตัวอ่านไฟล์ .xls (xlrd)")
    try:
        book = xlrd.open_workbook(file_contents=data)
    except Exception:
        raise InvalidAttendance("อ่านไฟล์ไม่ได้ — ต้องเป็นไฟล์ .xls ที่ export จากเครื่องสแกนนิ้ว")
    if SHEET not in book.sheet_names():
        raise InvalidAttendance(f"ไม่พบแผ่นงาน “{SHEET}” — เลือกไฟล์รายงานจากเครื่องสแกนนิ้วให้ถูกต้อง")
    sheet = book.sheet_by_name(SHEET)
    period = None
    for r in range(min(6, sheet.nrows)):
        for c in range(min(sheet.ncols, 16)):
            m = PERIOD_RE.search(str(sheet.cell_value(r, c)))
            if m:
                period = (date.fromisoformat(m.group(1)), date.fromisoformat(m.group(2)))
                break
        if period:
            break
    if not period or period[1] < period[0] or (period[1] - period[0]).days > 40:
        raise InvalidAttendance("ไม่พบช่วงวันที่ของรายงาน")
    start, end = period
    days = (end - start).days + 1
    people, code, name = [], None, ""
    for r in range(sheet.nrows):
        row = [str(sheet.cell_value(r, c)).strip() for c in range(sheet.ncols)]
        if row[0] == "ID:":
            code, name = row[2].upper(), (row[10] if len(row) > 10 else "")
            continue
        if code:
            punches = []
            for i, cell in enumerate(row[:days]):
                day = start + timedelta(days=i)
                for hh, mm in TIME_RE.findall(cell):
                    if int(hh) < 24 and int(mm) < 60:
                        punches.append(datetime(day.year, day.month, day.day, int(hh), int(mm)))
            people.append({"code": code, "name": name, "punches": punches})
            code = None
    if not people:
        raise InvalidAttendance("ไม่พบข้อมูลการสแกนในไฟล์")
    return {"start": start, "end": end, "people": people}


# ------------------------------------------------------------------ shifts
def pair_shifts(punches: list[datetime], target_minutes: int = DEFAULT_SHIFT, usual_start: Optional[int] = None, crew: bool = False) -> list[dict]:
    """Lay a person's scans in a row and pair them into shifts: [{in, out}] with out None for a single scan.

    A second scan within DUP_GAP of the one before is the same scan twice and is dropped. Then the pairing leaves the FEWEST scans alone
    (two scans more than MAX_SHIFT apart are never a pair); among equal ones it prefers shifts closest to `target_minutes` -- so one stray scan
    in the evening does not drag every shift after it out of step.

    usual_start (minute of the day the person usually starts, learned from earlier months by usual_start_of): scans alone cannot tell an IN
    from an OUT -- 04:40 / 17:20 every day reads as days (04:40 -> 17:20) or as nights (17:20 -> 04:40 the next morning). One missed morning
    scan used to flip the rest of the month to nights, because that left one scan fewer alone (owner, 27 Nov 2026: ประดิษฐ์ and สุทธิสาร,
    หน้าโรง drivers who start at about 04:30 / 05:00). With a usual start, a shift is also charged for how far its start is from it, and a
    scan left alone costs SINGLE_COST, so the shifts keep their real start and the missed scans are the ones left alone.

    crew: usual_start is the worker's SET 12-hour shift (the roster), not a learned one -- read by _pair_with_start's crew rules."""
    kept: list[datetime] = []
    for p in sorted(set(punches)):
        if not kept or p - kept[-1] >= DUP_GAP:
            kept.append(p)
    n = len(kept)
    if usual_start is not None:
        return _pair_with_start(kept, target_minutes, usual_start, crew)
    best: list[Optional[tuple]] = [None] * (n + 2)        # best[i] = (singles, deviation, pairs_here) for the scans from i on
    best[n] = best[n + 1] = (0, 0, False)
    for i in range(n - 1, -1, -1):
        single = (best[i + 1][0] + 1, best[i + 1][1], False)
        choice = single
        if i + 1 < n and kept[i + 1] - kept[i] <= MAX_SHIFT:
            gap = (kept[i + 1] - kept[i]).total_seconds() / 60
            paired = (best[i + 2][0], best[i + 2][1] + abs(gap - target_minutes), True)
            if paired[:2] < single[:2]:
                choice = paired
        best[i] = choice
    out, i = [], 0
    while i < n:
        if best[i][2]:
            out.append({"in": kept[i], "out": kept[i + 1]})
            i += 2
        else:
            out.append({"in": kept[i], "out": None})
            i += 1
    return out


SINGLE_COST = 480            # minutes of "badness" a scan left alone costs when the usual start decides (see pair_shifts)
USUAL_MIN_SHIFTS = 8         # a usual start needs at least this many shifts in the earlier weeks ...
USUAL_SHARE = 0.75           # ... and this share of them starting within USUAL_SPREAD minutes of each other
USUAL_SPREAD = 90
USUAL_DAYS = 45              # how far back the usual start is learned
EDGE_DAYS = 10               # the complete days this far before the period kept with a person (edge_starts: app/attendance_truck.py)
# when there are no earlier weeks to learn from: the start the role is known to have (owner, 27 Nov 2026: Saraburi's หน้าโรง drivers start in the
# early morning, about 04:00 - 05:30, and leave in the afternoon or evening)
ROLE_START = {("สระบุรี", "พนักงานขับรถหน้าโรง"): 5 * 60,     # Kaeng Khoi's หน้าโรง hours are not known yet: they keep the old rule
              ("สระบุรี", "พนักงานขับรถสาย"): 6 * 60,         # route drivers leave in the morning, back in the afternoon / evening (นาวิน, 27 Nov 2026)
              ("สระบุรี", "เด็กรถ"): 5 * 60}                  # helpers ride the trucks out in the early morning (ชาย: 04:45 - 21:00, read as 21:00 -> 04:45)


# roles that always come in in the morning and leave whenever the work is done: their scans are read that way even when it leaves a scan or two
# more alone (owner, 27 Nov 2026: Saraburi's ช่าง, "morning 08/09/10am in then whatever is out" -- จรูญ's 22:00 - 10:00 days were read as nights)
MORNING_IN = {("สระบุรี", "ช่าง"): 9 * 60}


OFFICE_START = 8 * 60       # office clerks (เสมียน...) of both branches work days from about 08:00 (owner, 27 Nov 2026: ปิยวรรณ, 08:15 - 21:00)


def role_start(branch, position) -> Optional[int]:
    pos = (position or "").strip()
    if pos.startswith("เสมียน"):
        return OFFICE_START
    return ROLE_START.get((branch or "", pos))


def _clock_gap(a: int, b: int) -> int:
    d = abs(a - b) % 1440
    return min(d, 1440 - d)


def _tod(dt: datetime) -> int:
    return dt.hour * 60 + dt.minute


SWITCH_COST = 240           # a change ONTO the usual start from the one 12 hours away (day <-> night crew): cheaper than one missed scan
SWITCH_AWAY = 1100          # a change OFF the usual start: dearer than two missed scans (each up to SINGLE_COST + 180). The usual start is the crew the worker is on now
                            # (the roster); earlier in the month they may have been on the other one, but a week away and back is two missed
                            # scans, not a night week (owner, 27 Nov 2026: โซอู is day shift -- 19:59 only on 9 Nov, 07:51 only on 15 Nov)


EXTRA_COST = 200            # a scan in the middle of a shift (in 23:26, 09:05, out 12:13): cheaper than a crew change or a scan alone
EXTRA_LONGER = 240          # ... for a shift at most this many minutes longer than usual (15:00 - 00:31, then 06:51 is a new day, not one shift)


NEAR_OFF = 20

# A worker with a SET 12-hour shift, from the pay month CREW_SINCE on (owner, 29 Dec 2026, SB-FR086 on กะกลางคืน 20:00 - 08:00 whose whole
# month read as days 08:04 -> 19:45, each "short": "why is it inverted ... isnt it supposed to be based on the shift?? day or night"). The
# months before it keep the reading their decisions were made on.
CREW_SINCE = "2026-12"
CREW_BACK = EDGE_DAYS + 1   # the scans are read from this many days before the period: two missed scans in its first days (SB-FR086, 25 - 26 Nov)
                            # no longer decide the crew of the whole month
CREW_FIRST = SINGLE_COST    # reading the first days on the OTHER crew costs as much as one missed scan: the set shift is the reading unless
                            # the scans plainly say otherwise (SB-FR093, set to nights, scans 07:52 -> 20:05 with clean rest days: days)


def work_day(scan_in: datetime, usual: Optional[int]) -> date:
    """The day a shift counts for: the day of the usual start it is nearest to. The midnight crew scanning in at 23:55 starts the NEXT
    day's 00:00 shift (owner, 27 Nov 2026: it read as a second shift -- "2 กะ" -- on the day before)."""
    if usual is None:
        return scan_in.date()
    rel = ((_tod(scan_in) - usual + 720) % 1440) - 720
    return (scan_in - timedelta(minutes=rel)).date() if abs(rel) <= 180 else scan_in.date()      # only a start near the usual one moves


def exit_day(scan: datetime, usual: int, target_minutes: int) -> date:
    """The work day of the shift a lone exit closes: the day of the usual start nearest to one shift before the scan (a night crew's 08:25
    on the 16th closes the 15th's night; the midnight crew's 11:59 on the 26th closes the 26th's 00:00 shift)."""
    base = scan - timedelta(minutes=target_minutes)
    rel = ((_tod(base) - usual + 720) % 1440) - 720
    return work_day(base - timedelta(minutes=rel), usual)


def is_exit(scan: datetime, usual: int, target_minutes: int) -> bool:
    """A lone scan nearer the end of the worker's shift than its start: an OUT (owner, 27 Nov 2026: สำเนา's 00:05 on 26 Oct is the
    25 Oct shift's exit -- 15:00 - 00:00 -- not a day of its own)."""
    return _clock_gap(_tod(scan), (usual + target_minutes) % 1440) < _clock_gap(_tod(scan), usual)


def near_start(punches: list[datetime], start: int) -> int:
    """The worker's real start near a stored one: the middle of their scans within USUAL_SPREAD of it (ทู's 00:00 - 12:00 is 23:30 - 12:00 on
    the machine; half an hour off on every shift tipped the month to the 12:00 crew)."""
    rel = sorted(((_tod(p) - start + 720) % 1440) - 720 for p in punches if _clock_gap(_tod(p), start) <= USUAL_SPREAD)
    off = rel[len(rel) // 2] if len(rel) >= 3 else 0
    return int((start + off) % 1440) if abs(off) >= NEAR_OFF else start      # a few minutes off is noise: the stored start stays




def _pair_with_start(kept: list[datetime], target_minutes: int, usual: int, crew: bool = False) -> list[dict]:
    """Pair around the usual start. For 12-hour shifts the reading may also change over to the start 12 hours away and back (a worker moved
    between the day and night crews part way through the month -- owner's roster, 27 Nov 2026: ขาล 25 days then 5 nights, กุน 18 then 10).
    A change costs SWITCH_COST, less than a scan left alone, so a clean change-over reads as one, but a single missed scan never turns
    the rest of the month around (that still leaves a scan alone AND pays for the change).
    A third scan inside one shift (in, extra, out, all within MAX_SHIFT) is read as part of that shift and shown as "extra": ทู, 5 Nov 2026,
    scanned 09:05 between 23:26 and 12:13, and the rest of his month read backwards (in 12:00, out 23:30).

    crew (the usual start is the worker's SET shift; 12-hour shifts only): 08:0x / 19:5x every day reads as days or as nights, and three
    things used to tip a night worker's month to days. Each is charged the way the factory works instead:
      - coming in early and leaving late is normal, coming in late or leaving early is not: in 19:45, out 08:04 is a good night, and the
        same scans as a day (in 08:04, out 19:45) are a late start and an early leave;
      - a scan alone at the END of the shift (a missed IN) costs what one at its start does, and the first scan read, when it is an
        exit, is cheap: its IN is in the days before;
      - the first days are read on the set crew unless the other one saves more than a missed scan (CREW_FIRST).
    Each shift then says which start it was read on ("start")."""
    n = len(kept)
    starts = [usual] + ([(usual + 720) % 1440] if target_minutes == 12 * 60 else [])
    k_n = len(starts)
    crew = crew and k_n == 2
    best = [[0.0] * k_n for _ in range(n + 3)]
    step: list[list[tuple]] = [[(k, 1)] * k_n for k in range(n + 3)]      # step[i][k] = (start used from scan i on, scans this shift takes)
    for i in range(n - 1, -1, -1):
        local = []
        for k, st in enumerate(starts):
            alone = SINGLE_COST // 4 if i == n - 1 else SINGLE_COST     # the last scan loaded: its OUT may simply not be in the file yet
            start_cost = off = _clock_gap(_tod(kept[i]), st)
            end_gap = _clock_gap(_tod(kept[i]), (st + target_minutes) % 1440)
            if crew and end_gap < start_cost:
                off = end_gap
                if i == 0:
                    alone = SINGLE_COST // 4
            cost, take = best[i + 1][k] + alone + off * 0.25, 1            # a lone scan near the start is a missed OUT, cheaper
            for span, extra in ((2, 0), (3, EXTRA_COST)):
                j = i + span - 1
                if j < n and kept[j] - kept[i] <= MAX_SHIFT:
                    gap = (kept[j] - kept[i]).total_seconds() / 60
                    if span == 3 and gap > target_minutes + EXTRA_LONGER:
                        continue
                    if crew:
                        early_in = ((st - _tod(kept[i]) + 720) % 1440) - 720                       # minutes before the start (negative: late)
                        late_out = ((_tod(kept[j]) - st - target_minutes + 720) % 1440) - 720      # minutes after the end (negative: early)
                        c = best[j + 1][k] + extra + sum(x * 0.25 if x >= 0 else -x for x in (early_in, late_out))
                    else:
                        c = best[j + 1][k] + extra + abs(gap - target_minutes) * 0.25 + start_cost
                    if c < cost:
                        cost, take = c, span
            local.append((cost, take))
        for k in range(k_n):
            change = lambda k2: 0 if k2 == k else SWITCH_COST if k2 == 0 else SWITCH_AWAY      # noqa: E731   starts[0] is the usual one
            pick = min(range(k_n), key=lambda k2: (local[k2][0] + change(k2), k2 != k))
            best[i][k] = local[pick][0] + change(pick)
            step[i][k] = (pick, local[pick][1])
    out, i = [], 0
    k = min(range(k_n), key=lambda x: ((best[0][x] + (CREW_FIRST if crew and x else 0)) if n else 0, x))
    while i < n:
        k, take = step[i][k]
        read_on = {"start": starts[k]} if crew else {}
        if take == 1:
            out.append({"in": kept[i], "out": None, **read_on})
        else:
            out.append({"in": kept[i], "out": kept[i + take - 1], **({"extra": kept[i + 1]} if take == 3 else {}), **read_on})
        i += take
    return out


def usual_start_of(punches: list[datetime], target_minutes: int = DEFAULT_SHIFT) -> Optional[int]:
    """The minute of the day this person usually starts, from earlier weeks' scans -- or None when there is no steady start (fewer than
    USUAL_MIN_SHIFTS shifts, or under USUAL_SHARE of them within USUAL_SPREAD minutes of one another: mixed days and nights keep the old rule)."""
    starts = [_tod(s["in"]) for s in pair_shifts(punches, target_minutes) if s["out"]]
    if len(starts) < USUAL_MIN_SHIFTS:
        return None
    best_c, near = None, []
    for c in starts:
        close = [x for x in starts if _clock_gap(x, c) <= USUAL_SPREAD]
        if len(close) > len(near):
            best_c, near = c, close
    if len(near) < USUAL_SHARE * len(starts):
        return None
    rel = sorted(((x - best_c + 720) % 1440) - 720 for x in near)            # unwrapped around the centre (a start at 23:50 and 00:10)
    return int((best_c + rel[len(rel) // 2]) % 1440)


def pair_month(punches: list[datetime], target_minutes: int, usual: Optional[int]) -> list[dict]:
    """The month's shifts: read around the usual start when there is one -- but only when that leaves no MORE scans alone than the plain
    reading. A route driver's extra scan (out at 15:00, a second scan at 15:40) is absorbed by the plain reading; the usual start would leave it
    alone and ask the owner about a day that was fine (27 Nov 2026: สำเริง, อภิเชษฐ์ ...). A one-missed-scan flip (นาวิน, ประดิษฐ์) leaves the
    same number alone either way, so the usual start wins there."""
    plain = pair_shifts(punches, target_minutes)
    if usual is None:
        return plain
    timed = pair_shifts(punches, target_minutes, usual_start=usual)
    alone = lambda shifts: sum(1 for x in shifts if not x["out"])  # noqa: E731
    # the timed reading's last scan alone is no question (its OUT is in the next file: ทู in at 23:35 on the 25th). The plain reading's is
    # kept: a flip pushes the missed scan to the end of the month that way (บุญนำ: 20:06 alone on the 20th, then nights to the 25th)
    timed_alone = alone(timed) - (1 if timed and not timed[-1]["out"] else 0)
    return timed if timed_alone <= alone(plain) else plain


def is_free_hours(position) -> bool:
    return any(str(position or "").startswith(p) for p in FREE_HOURS)


def minutes_of(shift: dict) -> int:
    return int((shift["out"] - shift["in"]).total_seconds() // 60) if shift["out"] else 0


def expected_minutes(branch: Optional[str]) -> int:
    return SHIFT_MINUTES.get(branch or "", DEFAULT_SHIFT)


def parse_clock(value) -> Optional[int]:
    """'08:00' (or '08:00:00') -> minutes after midnight; None for blank. Raises InvalidAttendance in Thai."""
    text = str(value or "").strip()
    if not text:
        return None
    m = CLOCK_RE.match(text)
    if not m or int(m.group(1)) > 23 or int(m.group(2)) > 59:
        raise InvalidAttendance("เวลาไม่ถูกต้อง (เช่น 08:00)")
    return int(m.group(1)) * 60 + int(m.group(2))


def clock_text(minutes: Optional[int]) -> Optional[str]:
    return None if minutes is None else f"{minutes // 60:02d}:{minutes % 60:02d}"


def schedule_minutes(start, end) -> Optional[int]:
    """The length of a worker's own shift (the end may be past midnight); None when either time is not set."""
    a, b = parse_clock(start), parse_clock(end)
    if a is None or b is None or a == b:
        return None
    return (b - a) % 1440


def review_flag(shifts: list[dict], fixed: bool, expected: int = DEFAULT_SHIFT, free: bool = False) -> str:
    """'single' / 'short' / 'twice' / 'ok' for the shifts that started on one day. 'twice': a free-hours worker (driver, เด็กรถ) with two
    complete shifts on one day -- a ควบกะ, or the next day's start read into this one; the owner decides (owner, 30 Nov 2026, SB-PD051
    06/11: 03:46 - 15:16 and 18:19 - 04:05 were one day counted once, and his 07/11 vanished). Only when the day is at least one and a
    half of his shifts long, payroll.two_shifts' measure: a break re-scan (04:30 - 11:00 / 12:00 - 17:00) is one day, never a question
    (owner, 28 Nov 2026)."""
    if any(s["out"] is None for s in shifts):
        return "single"
    if fixed and sum(minutes_of(s) for s in shifts) < expected - LATE_GRACE:
        return "short"
    if free and sum(1 for s in shifts if s["out"]) >= 2 and sum(minutes_of(s) for s in shifts) >= expected * 3 // 2:
        return "twice"
    return "ok"


def doubles_alone(month: str, branch: Optional[str], position: Optional[str], day: date) -> bool:
    """Does a day of two shifts by this person's scans count 2 without the owner pressing ควบกะ? (DOUBLE_SINCE and the lines under it)"""
    role = (position or "").strip()
    return month < DOUBLE_SINCE or role == DOUBLE_POSITION or ((branch or "").strip(), role) == SWAP_TEAM and day.day in SWAP_DAYS


def _hhmm(dt: datetime) -> str:
    return dt.strftime("%H:%M")


def _shift_card(s: dict) -> dict:
    return {"in": _hhmm(s["in"]), "out": _hhmm(s["out"]) if s["out"] else None, "next_day": bool(s["out"] and s["out"].date() != s["in"].date()), "minutes": minutes_of(s),
            **({"extra": _hhmm(s["extra"])} if s.get("extra") else {}),
            # a scan alone that is the EXIT of its day's shift (no IN scanned); exit_next: made on the morning after the work day
            **({"exit": True, "exit_next": s["in"].date() > s["day"]} if s.get("exit") and not s["out"] and s.get("day") else {})}


OUT_NEAR = 180             # a scan alone this close to the person's usual time out ...
OUT_CLEAR = 60             # ... and at least this much nearer it than his usual time in, is shown as his exit


def mark_lone_exits(by_day: dict[date, list[dict]]) -> None:
    """A worker with NO set shift (เด็กรถ, a driver, ช่าง): a scan alone on its day near his own usual time OUT is his exit, with the scan in
    forgotten -- shown "— / 21:06", not "21:06 / —" (owner, 29 Dec 2026, SB-FR055: in 04:32 - 04:59 and out 20:52 - 21:27 every day,
    and a lone 21:06, 22:16, 21:02, 21:38 stood on the IN line). His usual in and out are those of the complete days of this month (one
    shift a day; the time the others sit closest to), at least USUAL_MIN_SHIFTS of them and half within OUT_NEAR of it -- without a
    steady day nothing is said. Only the mark: the scan keeps its day, its ขาเดียว flag and its decision."""
    whole = [got[0] for got in by_day.values() if len(got) == 1 and got[0]["out"]]
    if len(whole) < USUAL_MIN_SHIFTS:
        return

    def middle(times: list[int]) -> int:
        return min(times, key=lambda t: sum(_clock_gap(t, x) for x in times))
    ins, outs = [_tod(s["in"]) for s in whole], [_tod(s["out"]) for s in whole]
    usual_in, usual_out = middle(ins), middle(outs)
    if sum(1 for t in outs if _clock_gap(t, usual_out) <= OUT_NEAR) * 2 < len(outs):
        return
    for got in by_day.values():
        if len(got) == 1 and not got[0]["out"] and not got[0].get("exit"):
            gap = _clock_gap(_tod(got[0]["in"]), usual_out)
            if gap <= OUT_NEAR and gap + OUT_CLEAR <= _clock_gap(_tod(got[0]["in"]), usual_in):     # plainly the out: a 24-hour post's in and out are one time
                got[0]["exit"] = True


def review_card(r: dict) -> dict:
    return {"decision": r["decision"], "label": DECISIONS.get(r["decision"], ""), "deduct_amount": float(r.get("deduct_amount") or 0), "note": r.get("note") or "",
            "manual": bool(r.get("manual"))}


LAST_START_NEAR = 180      # the file's last scan this close to the usual start is the start of a shift whose OUT is in the next file


def split_last_start(shifts: list[dict], usual: Optional[int], target_minutes: int) -> list[dict]:
    """The last scan loaded is the start of a shift whose OUT is in the next file -- not the OUT of the scan before it (owner, 29 Nov 2026,
    SB-FR009 on nights 23:00 - 08:00: 08:05 on the 25th, the exit of the 24th's night, then 23:01 on the 25th, the start of the 25th's
    night, were read as one 15-hour shift, a ควบกะ). When the last pair starts near the usual END, ends near the usual START and is far longer
    than a shift, it is two scans alone: the exit (marked "exit": it counts for the day its shift began) and the start."""
    if usual is None or not shifts:
        return shifts
    last = shifts[-1]
    if not last.get("out") or "extra" in last:
        return shifts
    long_ = (last["out"] - last["in"]).total_seconds() / 60 > target_minutes + LAST_START_NEAR
    if long_ and _clock_gap(_tod(last["out"]), usual) <= LAST_START_NEAR and is_exit(last["in"], usual, target_minutes):
        return shifts[:-1] + [{"in": last["in"], "out": None, "exit": True}, {"in": last["out"], "out": None}]
    return shifts


def split_gaps(shifts: list[dict], usual: int, target_minutes: int) -> list[dict]:
    """A worker with a set shift that is not 12 hours: a "shift" that starts at the END of his shift and ends at its START is the time
    he was at home between two shifts -- two scans alone, the exit of the shift before (marked "exit") and the start of the next. Owner,
    29 Dec 2026, SB-FR017 on 15:00 - 00:00: her 00:08 exit and the same day's 14:48 IN read as one 14:40 day, a false ควบกะ, on each of
    13 - 17 Dec ("this is wrong"). split_last_start does this for the file's last pair only; this is every pair the scans alone made."""
    out: list[dict] = []
    for s in shifts:
        gap_like = (s.get("out") and "extra" not in s and (s["out"] - s["in"]).total_seconds() / 60 > target_minutes + LAST_START_NEAR
                    and _clock_gap(_tod(s["out"]), usual) <= LAST_START_NEAR
                    and _clock_gap(_tod(s["in"]), (usual + target_minutes) % 1440) <= LAST_START_NEAR)
        out += [{"in": s["in"], "out": None, "exit": True}, {"in": s["out"], "out": None}] if gap_like else [s]
    return out


def join_lone(shifts: list[dict]) -> list[dict]:
    """One work day's shifts: a scan alone followed by another scan alone are that day's IN and OUT, one shift. They end up apart when a
    LINE session's window took one and missed the other by minutes (SB-FR075, 17/12/2026: in 23:43, two minutes before the window of
    posts that began at 01:45; SB-FR017, 13/12: in 14:46, first post 17:05) -- the day then waited as a single scan, twice."""
    out: list[dict] = []
    for s in sorted(shifts, key=lambda x: x["in"]):
        a = out[-1] if out else None
        if a and not a["out"] and not a.get("exit") and not s["out"] and timedelta(0) < s["in"] - a["in"] <= MAX_SHIFT:
            out[-1] = {**{k: v for k, v in s.items() if k.startswith("line_")}, **{k: v for k, v in a.items() if k != "exit"}, "out": s["in"]}
        else:
            out.append(s)
    return out


def build_month(month: str, emps: dict[str, dict], punches: dict[str, list[datetime]], reviews: list[dict],
                line: Optional[dict[str, list[dict]]] = None, loaded_to: Optional[datetime] = None) -> dict:
    """The review screen's data: per person the days of the pay month, each with its shifts, flag, suggestion and the decision so far.

    line ({employee id: LINE sessions}, app/line_shift.py load; a key per mapped person): a mapped person's scans inside a real session
    are one shift (line_shift.read_scans), and every day from LINE_SINCE gets d["line"] {status, shift} and the person p["line"] {counts,
    days, mismatch}. Nobody in it, or a month before LINE_SINCE = exactly the result without it (owner, 3 Dec 2026).
    loaded_to: the last scan loaded of EVERYONE, given when `punches` is one person's alone (load_person) -- his own last scan is not
    where the file ends."""
    from app import line_shift
    start, end = month_range(month)
    line = line or {}
    # the LINE check stops at the last scan loaded: a later day has no scans because the file is not in yet, not because nobody scanned
    loaded_to = (loaded_to or max((max(v) for v in punches.values() if v), default=None)) if line else None
    by_key = {(r["employee_id"], str(r["work_date"])[:10]): r for r in reviews}
    people, skipped_hq = [], 0
    for eid in sorted(set(punches) | {r["employee_id"] for r in reviews}):
        e = emps.get(eid)
        if not e:
            continue
        if (e.get("pay_group") or "company") == "hq":
            skipped_hq += 1
            continue
        free = is_free_hours(e.get("position"))
        custom = None if free else schedule_minutes(e.get("shift_start"), e.get("shift_end"))      # the worker's own shift time, an exception to the default
        fixed = (e.get("position") or "") in FIXED_POSITIONS or custom is not None
        expected = custom or expected_minutes(e.get("branch"))
        ot_applies = e.get("branch") == OT_BRANCH and (e.get("position") or "") in FIXED_POSITIONS      # Kaeng Khoi ผลิต: what is worked past the shift is OT
        by_day: dict[date, list[dict]] = {}
        target = expected if fixed else 9 * 60
        mine = punches.get(eid, [])
        before = [p for p in mine if p.date() < start - timedelta(days=1)]
        morning = MORNING_IN.get((e.get("branch") or "", (e.get("position") or "").strip()))
        if custom is not None:      # the worker's own shift time says when they start: 07:50 / 20:05 every day is days, not nights (owner, 27 Nov 2026: ปิ๊ปาย)
            usual = near_start([p for p in mine if start - timedelta(days=1) <= p.date() <= end], parse_clock(e.get("shift_start")))
        else:
            usual = usual_start_of(before, target) if before else None
        if usual is None:
            usual = role_start(e.get("branch"), e.get("position"))
        since = month >= CREW_SINCE
        roster = custom is not None and target == 12 * 60    # a 12-hour worker's crew is known (the roster): no plain reading overrules it
        crew = roster and since
        month_punches = sorted(p for p in mine if p.date() >= start - timedelta(days=CREW_BACK if crew else 1))

        def pair(stamps: list[datetime]) -> list[dict]:
            if morning is not None and custom is None:
                return pair_shifts(stamps, target, usual_start=morning)
            if roster:
                return pair_shifts(stamps, target, usual_start=usual, crew=crew)
            got = pair_month(stamps, target, usual)
            return split_gaps(got, usual, target) if since and custom is not None else got
        mine_line = line.get(eid) or []
        if any(s.get("real") for s in mine_line):
            # LINE first: each real session's scans are its shift; the stretches between are paired as before, the last one as the
            # file's end always was (split_last_start)
            taken, stretches = line_shift.read_scans(month_punches, mine_line, pair, lambda t: work_day(t, usual), DUP_GAP)
            shifts = sorted(taken + [s for x in stretches for s in x], key=lambda s: s["in"])
            if shifts and not shifts[-1].get("line_day"):       # the file's last shift, when no session read it
                shifts = split_last_start(shifts, usual, target)
        else:
            shifts = split_last_start(pair(month_punches), usual, target)
        # the complete days just outside the period (EDGE_DAYS before it, the scans loaded after it): the start of the days around a day
        # at the month's ends (app/attendance_truck.py candidates, review 29 Nov 2026) -- [[date, first scan], ...]
        edge: dict[date, list[dict]] = {}
        early = sorted(p for p in mine if start - timedelta(days=EDGE_DAYS + 1) <= p.date() < start)
        for s in (pair(early) if early else []):
            day = work_day(s["in"], usual)
            if start - timedelta(days=EDGE_DAYS) <= day < start:
                edge.setdefault(day, []).append(s)
        for s in shifts:
            day = s.get("line_day") or work_day(s["in"], usual)
            if day > end:
                edge.setdefault(day, []).append(s)
        edge_starts = [[day.isoformat(), _hhmm(min(s["in"] for s in got))] for day, got in sorted(edge.items()) if all(s["out"] for s in got)]
        for s in shifts:
            # a lone exit at the month's start (or one split_last_start marked): it counts for the work day of the shift it closes -- by
            # work_day, so the midnight crew's 11:59 on the 26th closes the 26th's 00:00 shift (in at 23:5x on the 25th, in the earlier file),
            # a day of this month to approve (owner, 30 Nov 2026, SB-FR037); a night crew's 08:01 on the 26th closes the 25th's night (SB-FR054)
            first_exit = not s["out"] and usual is not None and s["in"].date() <= start and is_exit(s["in"], usual, target)
            read_on = s.get("start", usual)      # the start this shift was read on: the other crew's for a stretch off the set shift
            if s.get("line_day"):
                day = s["line_day"]          # a LINE session's shift: the day of the session, a lone scan in it included
            elif since and custom is not None and (s.get("exit") or (not s["out"] and is_exit(s["in"], read_on, target))):
                # a worker with a set shift: ANY scan alone at the end of the shift is the exit of the shift whose IN was not scanned,
                # and counts for the day that shift began (owner, 29 Dec 2026, SB-FR068 on nights: no scan at 20:00 on the 15th, and the
                # 08:25 that ended that night "jumps to the next day" -- it sat in the 16th's box beside the 16th's own night, and the
                # 15th had to be added by hand). Without a set shift (drivers, ช่าง) the end of the day is not known: as before.
                day, s["exit"] = exit_day(s["in"], read_on, target), True
            elif s.get("exit") or first_exit:
                day = work_day(s["in"] - timedelta(minutes=target), usual)
                if first_exit and day < start:
                    continue    # the exit of the last shift before this pay month (its IN is in the earlier file): not a day of this month
            else:
                day = work_day(s["in"], read_on)
            s["day"] = day
            if start <= day <= end:
                by_day.setdefault(day, []).append(s)
        if since and custom is not None:
            by_day = {day: join_lone(got) for day, got in by_day.items()}
        elif since:
            mark_lone_exits(by_day)      # no set shift: a lone scan near his usual time out is shown as the exit (the mark alone)
        for key, r in by_key.items():
            if key[0] == eid and r.get("manual") and start <= date.fromisoformat(key[1]) <= end:
                by_day.setdefault(date.fromisoformat(key[1]), [])
        days, singles = [], 0
        for day in sorted(by_day):
            shifts = by_day[day]
            flag = review_flag(shifts, fixed, expected, free) if shifts else "manual"
            if flag == "single":
                singles += 1
            r = by_key.get((eid, day.isoformat()))
            ot = sum(minutes_of(s) - expected for s in shifts if s["out"] and minutes_of(s) - expected > LATE_GRACE) if ot_applies else 0
            worked = sum(minutes_of(s) for s in shifts)
            days.append({"date": day.isoformat(), "shifts": [_shift_card(s) for s in shifts], "flag": flag, "minutes": worked, "ot_minutes": ot,
                         "minor": flag == "short" and expected - worked <= MINOR_SHORT,
                         # a driver's two shifts are ควบกะ until the owner says otherwise: his อนุมัติ (one day) takes the mark away
                         "double": (r is None or r["decision"] == "double") if flag == "twice"
                         else not free and (sum(1 for x in shifts if x["out"]) >= 2 or worked >= expected * 3 // 2),
                         "single_no": singles if flag == "single" else None, "suggest": "half" if flag == "single" and singles <= FREE_SINGLES else None,
                         "review": review_card(r) if r else None})
            if days[-1]["double"] and flag == "ok" and worked >= expected * 3 // 2 and not doubles_alone(month, e.get("branch"), e.get("position"), day):
                days[-1]["ask_two"] = True       # one day in pay until the owner presses ควบกะ (app/payroll.py two_shifts)
        if not days:
            continue
        line_block = None
        if eid in line and loaded_to is not None and min(end, loaded_to.date()) >= line_shift.LINE_SINCE:
            # the LINE check (information only): one status per day, shown as the shift alone ("LINE: ดึก", no times -- owner 3 Dec 2026)
            got = line_shift.day_status(by_day, [x for x in mine_line if x["start"] <= loaded_to], lambda t: work_day(t, usual), start, min(end, loaded_to.date()))
            status = {x["date"].isoformat(): x for x in got}
            # a second shift only his posts show (line_shift.second_shift): a day of a SET shift that the scans do not read as ควบกะ
            more = line_shift.second_shift(by_day, [x for x in mine_line if x["start"] <= loaded_to], lambda t: work_day(t, usual), expected) \
                if custom is not None and not free else {}
            for d in days:
                x = status.get(d["date"])
                if x:
                    d["line"] = {"status": x["status"], "shift": x["shift"], "text": x["text"]}
                    last = more.get(date.fromisoformat(d["date"]))
                    if last and not d["double"]:
                        d["line"]["second"] = {"until": last.strftime("%H:%M"), "next_day": last.date() > date.fromisoformat(d["date"])}
            line_block = {"counts": line_shift.counts_of(got), "words": line_shift.summary_words(line_shift.counts_of(got)),
                          "days": [{"date": x["date"].isoformat(), "status": x["status"], "shift": x["shift"], "text": x["text"], "scans": x["scans"]} for x in got],
                          "mismatch": [{"date": x["date"].isoformat(), "shift": x["shift"], "text": x["text"], "scans": x["scans"]} for x in got if x["status"] == "mismatch"]}
        flagged = [d for d in days if d["flag"] in FLAGS]
        people.append({"employee_id": eid, "code": e["code"], "name": employees.display_name(e.get("prefix"), e["full_name"], e.get("nickname")), "position": e.get("position") or "",
                       "branch": e.get("branch") or "", "status": e.get("status") or "active", "fixed": fixed, "free": free, "expected": expected, "ot_applies": ot_applies,
                       "schedule": {"start": clock_text(parse_clock(e.get("shift_start"))), "end": clock_text(parse_clock(e.get("shift_end")))} if custom is not None else None,
                       "counts": {"days": len(days), "single": sum(d["flag"] == "single" for d in days), "short": sum(d["flag"] == "short" for d in days),
                                  "twice": sum(d["flag"] == "twice" for d in days),
                                  "minor": sum(1 for d in days if d["minor"]), "double": sum(1 for d in days if d["double"] and not d.get("ask_two")),
                                  "open": sum(d["review"] is None for d in flagged), "decided": sum(d["review"] is not None for d in flagged),
                                  "minutes": sum(d["minutes"] for d in days), "ot_minutes": sum(d["ot_minutes"] for d in days)},
                       "deduct": round(sum(d["review"]["deduct_amount"] for d in days if d["review"]), 2), "days": days, "edge_starts": edge_starts,
                       **({"line": line_block} if line_block is not None else {})})
    people.sort(key=lambda p: (p["branch"], p["position"], p["code"]))
    totals = {"people": len(people), "days": sum(p["counts"]["days"] for p in people), "single": sum(p["counts"]["single"] for p in people),
              "short": sum(p["counts"]["short"] for p in people), "twice": sum(p["counts"]["twice"] for p in people), "open": sum(p["counts"]["open"] for p in people),
              "decided": sum(p["counts"]["decided"] for p in people), "ot_minutes": sum(p["counts"]["ot_minutes"] for p in people), "suggested": sum(1 for p in people for d in p["days"] if d["suggest"] and not d["review"])}
    if any("line" in p for p in people):
        totals["line_mismatch"] = sum(p["line"]["counts"]["mismatch"] for p in people if "line" in p)
    return {"month": month, "start": start.isoformat(), "end": end.isoformat(), "people": people, "totals": totals, "hq_skipped": skipped_hq}


# ------------------------------------------------------------------ a decision
def clean_review(data: dict, *, today: date) -> dict:
    """{employee_id, work_date, decision, deduct_amount, note, manual}; an empty decision means "take the decision back". Raises InvalidAttendance."""
    try:
        eid = str(uuid.UUID(str(data.get("employee_id") or "")))
    except ValueError:
        raise InvalidAttendance("ไม่พบพนักงาน")
    try:
        day = date.fromisoformat(str(data.get("work_date") or "")[:10])
    except ValueError:
        raise InvalidAttendance("วันที่ไม่ถูกต้อง")
    if day.year < 2000 or day.year >= 2400 or day > today + timedelta(days=2):
        raise InvalidAttendance("วันที่ไม่ถูกต้อง (ปีต้องเป็น ค.ศ. และไม่เกินวันนี้)")
    decision = str(data.get("decision") or "").strip()
    if decision and decision not in DECISIONS:
        raise InvalidAttendance("เลือกการตัดสินให้ถูกต้อง")
    amount = 0.0
    if decision == "full_penalty":
        try:
            amount = round(float(str(data.get("deduct_amount") or 0).replace(",", "").strip()), 2)
        except ValueError:
            raise InvalidAttendance("จำนวนเงินที่หักไม่ถูกต้อง")
        if not 0 <= amount <= 100000:
            raise InvalidAttendance("จำนวนเงินที่หักต้องไม่ติดลบและไม่เกิน 100,000")
    note = " ".join(str(data.get("note") or "").split())[:300]
    return {"employee_id": eid, "work_date": day.isoformat(), "decision": decision, "deduct_amount": amount, "note": note or None, "manual": bool(data.get("manual"))}


# ------------------------------------------------------------------ the database
_probe = {"at": 0.0, "ok": False}


def has_v26() -> bool:
    """A yes is kept for good (a schema file is never taken back; asking is three reads of the database before a decision is saved --
    owner, 29 Dec 2026: the buttons were slow), a no is asked again after 30 s. has_v27 the same."""
    now = time.time()
    if _probe["ok"] or now - _probe["at"] < 30:
        return _probe["ok"]
    try:
        for table in ("attendance_punches", "attendance_reviews", "attendance_uploads"):
            supabase.select(table, {"select": "id", "limit": "1"})
        ok = True
    except supabase.SupabaseError:
        ok = False
    _probe.update(at=now, ok=ok)
    return ok


_EMP_COLS = "id,code,prefix,full_name,nickname,position,branch,status,pay_group"
_probe27 = {"at": 0.0, "ok": False}


def has_v27() -> bool:
    now = time.time()
    if _probe27["ok"] or now - _probe27["at"] < 30:
        return _probe27["ok"]
    try:
        supabase.select("employees", {"select": "shift_start,shift_end", "limit": "1"})
        ok = True
    except supabase.SupabaseError:
        ok = False
    _probe27.update(at=now, ok=ok)
    return ok


def _require() -> None:
    if not (employees.has_v21() and has_v26()):
        raise InvalidAttendance(NEEDS_V26)


def _stamp(dt: datetime) -> str:
    return dt.strftime("%Y-%m-%dT%H:%M:%S")


def import_report(data: bytes, filename: str) -> dict:
    """Read an uploaded report and add its scans (scans already stored are skipped, so the same file can be uploaded twice)."""
    _require()
    if len(data) > MAX_UPLOAD:
        raise InvalidAttendance("ไฟล์ใหญ่เกินไป")
    report = parse_report(data)
    by_code = {e["code"].upper(): e for e in supabase.select_all("employees", {"select": "id,code,full_name", "order": "code.asc"})}
    rows, people, unknown = [], 0, []
    for p in report["people"]:
        if not p["punches"]:                                             # the machine lists everyone ever enrolled: most have no scans
            continue
        e = by_code.get(p["code"])
        if not e:
            unknown.append(f"{p['code']} {p['name']}".strip())
            continue
        people += 1
        rows.extend({"employee_id": e["id"], "punched_at": _stamp(t), "source": (filename or "")[:200] or None} for t in p["punches"])
    added = 0
    for i in range(0, len(rows), 500):
        added += len(supabase.insert("attendance_punches", rows[i:i + 500], on_conflict="employee_id,punched_at", ignore_duplicates=True))
    supabase.insert("attendance_uploads", [{"filename": (filename or "")[:200] or None, "period_start": report["start"].isoformat(), "period_end": report["end"].isoformat(),
                                            "people": people, "punches_read": len(rows), "punches_added": added, "unknown_codes": ", ".join(unknown)[:1000] or None}])
    return {"period_start": report["start"].isoformat(), "period_end": report["end"].isoformat(), "month": pay_month_of(report["end"]), "people": people,
            "punches_read": len(rows), "punches_added": added, "unknown": unknown}


def _load_month(month: str) -> dict:
    start, end = month_range(month)
    window = {"and": f"(punched_at.gte.{start - timedelta(days=USUAL_DAYS)}T00:00:00,punched_at.lt.{end + timedelta(days=3)}T00:00:00)"}   # earlier weeks: the usual start
    cols = _EMP_COLS + (",shift_start,shift_end" if has_v27() else "")
    from app import line_shift
    rows, reviews, emp_rows, line = supabase.parallel(
        lambda: supabase.select_all_parallel("attendance_punches", {"select": "employee_id,punched_at", **window, "order": "employee_id.asc,punched_at.asc"}),
        lambda: supabase.select_all("attendance_reviews", {"select": "*", "work_date": f"gte.{start}", "and": f"(work_date.lte.{end})", "order": "id.asc"}),
        lambda: supabase.select_all("employees", {"select": cols, "order": "code.asc"}),
        lambda: line_shift.load(start, end))                 # the LINE group's sessions: how a mapped person's scans are read (app/line_shift.py)
    punches: dict[str, list[datetime]] = {}
    for r in rows:
        punches.setdefault(r["employee_id"], []).append(datetime.fromisoformat(str(r["punched_at"])[:19]))
    emps = {e["id"]: e for e in emp_rows}
    _RAW.set((month, punches, reviews))                      # for lay_slip_reads, in this same request
    return build_month(month, emps, punches, reviews, line)


# ------------------------------------------------------------------ a checked ใบลงเวลา on the scan table (owner, 29 Dec 2026)
# แก่งคอย (a site with timeslip SITES day_minutes): once a person's slip is checked his scans are read ALONG it (app/slip_scans.py,
# app/slip_table.py) -- 9 hours, 12 with OT 3, 2 แรง, came or not -- in place of the guessed pairing. Laid on the page's month only
# (get_month, apply_suggestions, the one person read again); build_month itself, which pay reads, never moves.
# The scans and decisions _load_month read, kept for that step of the same request (a stubbed _load_month leaves none: nothing laid).
_RAW: contextvars.ContextVar = contextvars.ContextVar("attendance_raw", default=None)


def slip_sites(month: str) -> dict:
    """{branch: {day_minutes, slips, pending, open_marks}} of the sites that read scans along the slip and have a sheet this month."""
    from app import timeslip
    out = {}
    for branch, rule in timeslip.SITES.items():
        if not rule.get("day_minutes") or month < rule["first"]:
            continue
        got = timeslip.slips_for(month, branch)
        if got.get("sheet_id"):
            out[branch] = {"day_minutes": rule["day_minutes"], "slips": got["slips"], "pending": got["pending"],
                           "open_marks": [x["employee_id"] for x in got["slips"] if x.get("marks_open")]}
    return out


def lay_slip_reads(out: dict, punches: Optional[dict] = None, reviews: Optional[list] = None, loaded_to: Optional[datetime] = None) -> dict:
    """The month with the checked slips laid on their people. With no scans given: the ones _load_month just read for this month.
    A failure never blanks the timetable: it stays as the scans alone read, and says so (out["slip_error"])."""
    if punches is None:
        raw = _RAW.get()
        _RAW.set(None)
        if not raw or raw[0] != out.get("month"):
            return out
        _, punches, reviews = raw
    try:
        sites = slip_sites(out["month"])
        if sites:
            from app import slip_table
            slip_table.lay(out, punches, reviews or [], sites, loaded_to)
    except Exception:                                      # noqa: BLE001 -- the slips are a help beside the scans, never the reason the page fails
        logger.exception("attendance: scans along the slips")
        out["slip_error"] = SLIP_ERROR
    return out


def load_person(eid: str, month: str, more_cols: str = "") -> tuple[Optional[dict], Optional[dict]]:
    """(one person's month exactly as _load_month's build gives him, his employee row), read for him alone: his scans, his decisions,
    his own LINE posts and the time of the last scan of anyone (where the LINE check stops) -- five or six small reads in place of the
    whole month's forty. For the answer to a day added by hand (set_review) and the truck days of one person (app/attendance_truck.py).
    (None, row or None) when he has no day in the month."""
    start, end = month_range(month)
    window = {"and": f"(punched_at.gte.{start - timedelta(days=USUAL_DAYS)}T00:00:00,punched_at.lt.{end + timedelta(days=3)}T00:00:00)"}   # as _load_month
    cols = _EMP_COLS + more_cols + (",shift_start,shift_end" if has_v27() else "")
    from app import line_shift
    rows, last, reviews, emps, line = supabase.parallel(
        lambda: supabase.select_all("attendance_punches", {"select": "employee_id,punched_at", "employee_id": f"eq.{eid}", **window, "order": "punched_at.asc"}),
        lambda: supabase.select("attendance_punches", {"select": "punched_at", **window, "order": "punched_at.desc", "limit": "1"}),
        lambda: supabase.select_all("attendance_reviews", {"select": "*", "employee_id": f"eq.{eid}", "work_date": f"gte.{start}", "and": f"(work_date.lte.{end})",
                                                           "order": "work_date.asc"}),
        lambda: supabase.select("employees", {"select": cols, "id": f"eq.{eid}", "limit": "1"}),
        lambda: line_shift.load(start, end, only=eid))       # read around his LINE sessions, exactly as the timetable does
    if not emps:
        return None, None
    stamps = [datetime.fromisoformat(str(r["punched_at"])[:19]) for r in rows]
    loaded_to = max((datetime.fromisoformat(str(r["punched_at"])[:19]) for r in last), default=None)
    out = build_month(month, {eid: emps[0]}, {eid: stamps}, reviews, line, loaded_to)
    if out["people"]:
        lay_slip_reads(out, {eid: stamps}, reviews, loaded_to)      # his checked ใบลงเวลา, exactly as the whole month lays it
    got = out["people"]
    return (got[0] if got else None), emps[0]


def default_month() -> str:
    latest = supabase.select("attendance_punches", {"select": "punched_at", "order": "punched_at.desc", "limit": "1"})
    if latest:
        # the latest punches' month -- but never past this calendar month: from the 26th to the month's end the month just finished is still
        # being closed (owner, 26 Nov 2026), so it stays the default and the new one is one pick away
        return min(pay_month_of(datetime.fromisoformat(str(latest[0]["punched_at"])[:19]).date()), f"{employees.today_th():%Y-%m}")
    current = pay_month_of(employees.today_th())                       # nothing uploaded yet: the pay month that has just ended
    y, m = int(current[:4]), int(current[5:7])
    return f"{y - (m == 1):04d}-{(m - 2) % 12 + 1:02d}"


def get_month(month: str = "") -> dict:
    if not (employees.has_v21() and has_v26()):
        return {"ready": False}
    month = parse_month(month) if month else default_month()
    uploads = supabase.select("attendance_uploads", {"select": "*", "order": "created_at.desc", "limit": "12"})
    out = lay_slip_reads(_load_month(month))
    out["uploads"] = [{"filename": u.get("filename") or "", "period_start": u["period_start"], "period_end": u["period_end"], "people": u["people"],
                       "punches_added": u["punches_added"], "unknown": u.get("unknown_codes") or "", "at": u["created_at"]} for u in uploads]
    out["decisions"] = DECISIONS
    out["free_singles"] = FREE_SINGLES
    out["ready"] = True
    return attach_slips(out)


def set_review(data: dict) -> dict:
    """Save (or, with an empty decision, take back) the decision for one person's work day."""
    _require()
    values = clean_review(data, today=employees.today_th())
    emp = employees._get(values["employee_id"])
    match = {"employee_id": f"eq.{emp['id']}", "work_date": f"eq.{values['work_date']}"}
    if not values["decision"]:
        supabase.delete("attendance_reviews", match)
        return {"review": None}
    row = {**values, "decided_at": datetime.now(employees.BANGKOK).isoformat()}
    supabase.insert("attendance_reviews", [row], on_conflict="employee_id,work_date")
    out = {"review": review_card(row)}
    if values.get("manual") and data.get("with_person"):
        # a day added by hand (the page asks: with_person): the answer carries him, read again alone, and the page takes that in place
        # of reading the whole month (owner, 29 Dec 2026: "why เพิ่ม เต็มวัน button is so slow" -- about 40 reads, 3 to 4 seconds a
        # press). The decision is saved whatever happens here: with no person in the answer the page reads the month itself, as before.
        try:
            person, _ = load_person(emp["id"], pay_month_of(date.fromisoformat(values["work_date"])))
            if person:
                person.pop("edge_starts", None)                 # the truck days' own (app/attendance_truck.py): never sent
                out["person"] = person
        except Exception:                                       # noqa: BLE001 -- the page's own read is the fallback
            logger.exception("attendance: the person after a day added by hand")
    return out


def apply_suggestions(month: str, branch: str = "") -> dict:
    """Turn every open suggestion of the month into a decision (ค่าแรงครึ่งวัน for the first single scans). branch: only that branch's
    people (owner, 29 Dec 2026: the page shows one branch at a time and its button says that branch's count; "—" = no branch written);
    empty = everyone, as before."""
    _require()
    month = parse_month(month)
    data = lay_slip_reads(_load_month(month))        # as the page shows it: a day read along a checked slip is never proposed half a day
    # a second-rate worker's truck day, or a day that may be one, keeps no "half a day" suggestion: it is a whole day at the second
    # rate (app/attendance_truck.py annotate, review 29 Nov 2026). Not known = nothing applied, rather than half a day on a ride.
    from app import attendance_truck
    data["ready"] = True
    attendance_truck.annotate(data, employees.today_th(), False)
    if data.get("truck_error"):
        raise InvalidAttendance(f"{data['truck_error']} (ข้อเสนอครึ่งวันต้องเว้นวันเด็กรถ)")
    now = datetime.now(employees.BANGKOK).isoformat()
    rows = [{"employee_id": p["employee_id"], "work_date": d["date"], "decision": d["suggest"], "deduct_amount": 0, "note": f"สแกนขาเดียวครั้งที่ {d['single_no']} ของเดือน",
             "manual": False, "decided_at": now} for p in data["people"] if not branch or (p.get("branch") or "—") == branch
            for d in p["days"] if d["suggest"] and not d["review"]]
    for i in range(0, len(rows), 200):
        supabase.insert("attendance_reviews", rows[i:i + 200], on_conflict="employee_id,work_date")
    return {"applied": len(rows)}


# ------------------------------------------------------------------ ใบลงเวลา on the timetable (owner, 7 Dec 2026)
# The paper time slips the bookkeeper checked (app/timeslip.py) laid over the month by app/timeslip_check.py: additive keys only (d["slip"],
# p["slip"], out["slip"], out["slip_people"], totals slip_*), so what build_month gives payroll never moves. SCANS ARE PRIMARY: a slip only
# ever becomes pay through a decision the owner confirms here ("me first": only the owner, the gate of the truck-day switch), written with
# ignore-duplicates (never over a decision made meanwhile) and only when the list he saw is still the list (its fingerprint).
SLIP_ERROR = "โหลดใบลงเวลาไม่สำเร็จ — ตารางเวลายังใช้ได้ตามสแกน"
SLIP_STALE = "รายการใบลงเวลาเปลี่ยนไปแล้ว — โหลดหน้าใหม่แล้วดูอีกครั้ง"
SLIP_GONE = "รายการนี้ไม่มีแล้ว — โหลดหน้าใหม่"
SLIP_NONE = "ยังไม่มีใบลงเวลาของงวดนี้"
SLIP_FORM = "fac"                     # the pay form สระบุรี's ผลิต are exported on (payroll_export FORMS: workers): its export makes the month "exported"
# what the owner may choose on an item: a day the slip says he worked with no scans (เพิ่ม เต็มวัน / ครึ่งวัน / ไม่เพิ่ม = ไม่จ่าย), a short
# day with a leave remark (ครึ่งวัน / ไม่จ่าย / อนุมัติ). The rest are information (ดูแล้ว) or the clerk's.
SLIP_PICKS = {"add": ("approve", "half", "unpaid"), "short_remark": ("half", "unpaid", "approve")}
SLIP_EMP_COLS = "id,code,prefix,full_name,nickname,branch,position,status,start_date,end_date"
MAX_PICKS = 500


class SlipsStale(Exception):
    """The slip items the owner saw are not the ones there now (a decision made meanwhile, a slip checked again): 409, read again."""


def slip_meta(month: str, emps: list[dict], rules: list[dict], closings, loaded_to: Optional[str], acks: Optional[dict]) -> dict:
    """timeslip_check.attach's meta (pure): everyone's employment span, the second-rate workers (their ขึ้นรถ remark is a truck-day
    question), the owner's ดูแล้ว ticks and whether the month's ผลิต form was exported (payroll.exported_forms)."""
    from app import payroll
    done = (payroll.exported_forms(closings).get(month) or {}).get(SLIP_FORM)
    return {"loaded_to": loaded_to,
            "employees": {e["id"]: {"code": e.get("code") or "", "name": employees.display_name(e.get("prefix"), e.get("full_name") or "", e.get("nickname")),
                                    "start_date": e.get("start_date"), "end_date": e.get("end_date"), "status": e.get("status") or "active",
                                    "branch": e.get("branch") or "", "position": e.get("position") or ""} for e in emps},
            "second_rate": sorted(r["employee_id"] for r in rules if payroll._f(r.get("rate2")) > 0),
            "acks": dict(acks or {}), "exported": {"at": done.get("at")} if done else None}


def slip_loaded_to(out: dict, period_end: Optional[str]) -> Optional[str]:
    """The last day the scans are in for (pure): the latest file's period_end -- but never past the last day a สระบุรี worker has a
    scan on (a later file of the other branch is not this branch's scans), so a slip day after it is never read as "no scans"."""
    from app import timeslip
    scanned = max((d["date"] for p in out.get("people") or [] if p.get("branch") == timeslip.BRANCH for d in p.get("days") or [] if d.get("shifts")),
                  default=None)
    ends = [x for x in (str(period_end)[:10] if period_end else None, scanned) if x]
    return min(ends) if ends else None


def _slip_inputs(month: str) -> Optional[tuple[list[dict], dict, dict]]:
    """(the slips for attach, meta, the sheet {id, status, checked_at}) of a pay month; None when it has no slip sheet (before
    timeslip.FIRST_MONTH, nothing uploaded, schema_v113.sql not run)."""
    from app import payroll, timeslip, timeslip_check
    if month < timeslip_check.FIRST_MONTH:
        return None
    got = timeslip.slips_for(month)
    if not got.get("ready") or not got.get("sheet_id"):
        return None

    def closings():
        try:
            return supabase.select_all("pay_closings", {"select": payroll.SELECTS["pay_closings"], "month": f"eq.{month}", "order": "month.asc"})
        except supabase.SupabaseError as exc:
            if any(x in str(exc) for x in payroll.NO_TABLE):        # schema_v99.sql not run: nothing exported
                return []
            raise
    emps, rules, closed, last = supabase.parallel(
        lambda: supabase.select_all("employees", {"select": SLIP_EMP_COLS, "order": "code.asc"}),
        lambda: supabase.select_all("employee_pay_rules", {"select": "employee_id,rate2", "rate2": "not.is.null", "order": "employee_id.asc"}),
        closings,
        lambda: supabase.select("attendance_uploads", {"select": "period_end", "order": "period_end.desc", "limit": "1"}))
    meta = slip_meta(month, emps, rules, closed, str(last[0]["period_end"])[:10] if last else None, got.get("acks"))
    return timeslip_check.from_store(got), meta, {"id": got["sheet_id"], "status": got.get("status"), "checked_at": got.get("checked_at")}


def _lay_slips(out: dict, got: tuple[list[dict], dict, dict]) -> dict:
    from app import timeslip_check
    slips, meta, sheet = got
    timeslip_check.attach(out, slips, {**meta, "loaded_to": slip_loaded_to(out, meta.get("loaded_to"))})
    out["slip"]["sheet"] = sheet
    return out


def _drop_slips(out: dict) -> None:
    """What a failed attach may have left half done."""
    for p in out.get("people") or []:
        p.pop("slip", None)
        for d in p.get("days") or []:
            d.pop("slip", None)
    for k in ("slip", "slip_people"):
        out.pop(k, None)
    for k in ("slip_mismatch", "slip_open"):
        (out.get("totals") or {}).pop(k, None)


def attach_slips(out: dict) -> dict:
    """get_month's ใบลงเวลา: the month's checked slips over the timetable. A failure never blanks the timetable: out["slip_error"]."""
    try:
        got = _slip_inputs(out["month"])
        if got is not None:
            _lay_slips(out, got)
    except Exception:                                  # noqa: BLE001 -- information beside the scans: never the reason the page fails
        logger.exception("attendance: time slips")
        _drop_slips(out)
        out["slip_error"] = SLIP_ERROR
    return out


def _slip_month(month: str) -> tuple[dict, tuple]:
    """The month as the owner saw it (get_month's attach on _load_month), for a write: no sheet or a failed read is said, not hidden."""
    out = _load_month(month)
    got = _slip_inputs(month)
    if got is None:
        raise InvalidAttendance(SLIP_NONE)
    return _lay_slips(out, got), got


def _save_acks(sheet_id: int, add: dict, drop: tuple = ()) -> dict:
    got = supabase.select("timeslip_sheets", {"select": "acks", "id": f"eq.{int(sheet_id)}", "limit": "1"})
    acks = dict((got[0].get("acks") if got else None) or {})
    for k in drop:
        acks.pop(k, None)
    acks.update(add)
    supabase.update("timeslip_sheets", {"id": f"eq.{int(sheet_id)}"}, {"acks": acks, "updated_at": datetime.now(employees.BANGKOK).isoformat()})
    return acks


def _picks(value) -> list[dict]:
    if not isinstance(value, list) or not value:
        raise InvalidAttendance("ยังไม่ได้เลือกรายการ")
    if len(value) > MAX_PICKS:
        raise InvalidAttendance(f"เลือกได้ไม่เกิน {MAX_PICKS} รายการต่อครั้ง")
    seen: dict[str, dict] = {}
    for x in value:
        if not isinstance(x, dict) or not str(x.get("key") or "").strip():
            raise InvalidAttendance(SLIP_GONE)
        seen[str(x["key"]).strip()] = x                 # the same item twice: the last choice
    return [{**x, "key": k} for k, x in seen.items()]


def apply_slip_items(month: str, picks, seen: str, bulk: bool = False, who: str = "") -> dict:
    """POST /api/attendance/slips/apply (the owner only): his choices on the month's slip items. The month is worked out again and the
    list must be the one he saw (timeslip_check.fingerprint), else SlipsStale. A pick is {key, decision} on an item with a recommendation
    group (ยืนยันชัดเจน / ต้องดู) -- written to attendance_reviews with the item's note ("ใบลงเวลา: ..."), manual for a day the scans
    do not have; a decision made meanwhile is never overwritten (ignore-duplicates: said as skipped) -- or {key, ack: true} on an
    information item (ดูแล้ว, kept on the slip sheet). bulk (ยืนยันชัดเจนทั้งหมด) is refused once the month's ผลิต form was exported:
    one by one, knowing the file must be downloaded again."""
    from app import timeslip_check
    _require()
    month = parse_month(month)
    chosen = _picks(picks)
    out, _got = _slip_month(month)
    block = out["slip"]
    if timeslip_check.fingerprint(block["items"]) != str(seen or ""):
        raise SlipsStale(SLIP_STALE)
    if bulk and block["exported"]:
        raise InvalidAttendance(f"{block['exported']['text']} — ยืนยันทีละรายการ")
    items = {i["key"]: i for i in block["items"]}
    today, now = employees.today_th(), datetime.now(employees.BANGKOK).isoformat()
    rows, acks = [], {}
    for x in chosen:
        it = items.get(x["key"])
        if not it or not it["open"]:
            raise InvalidAttendance(SLIP_GONE)
        if x.get("ack"):
            if not it["ack"]:
                raise InvalidAttendance("รายการนี้ต้องเลือกการตัดสิน ไม่ใช่ ดูแล้ว")
            acks[it["key"]] = {"by": who or "", "at": now}
            continue
        decision = str(x.get("decision") or "")
        if not it["strength"] or decision not in SLIP_PICKS.get(it["kind"], ()):
            raise InvalidAttendance("เลือกการตัดสินให้ถูกต้อง")
        row = clean_review({"employee_id": it["employee_id"], "work_date": it["date"], "decision": decision, "note": it["note"],
                            "manual": bool(it["extra"] or it["kind"] == "add")}, today=today)
        rows.append({**row, "decided_at": now})
    written: list[dict] = []
    for i in range(0, len(rows), 200):
        written += supabase.insert("attendance_reviews", rows[i:i + 200], on_conflict="employee_id,work_date", ignore_duplicates=True) or []
    done = {(r.get("employee_id"), str(r.get("work_date"))[:10]) for r in written}
    skipped = [{"employee_id": r["employee_id"], "work_date": r["work_date"]} for r in rows if (r["employee_id"], r["work_date"]) not in done]
    if acks:
        _save_acks(block["sheet"]["id"], acks)
    return {"written": len(rows) - len(skipped), "skipped": skipped, "acked": len(acks),
            "exported": block["exported"]["text"] if block["exported"] and rows else None}


def ack_slip_items(month: str, keys, on: bool = True, who: str = "") -> dict:
    """POST /api/attendance/slips/ack (the owner only): ดูแล้ว on information items (or taken back), with the list's new fingerprint
    (a tick closes an item, so the list he holds changes with it)."""
    from app import timeslip_check
    _require()
    month = parse_month(month)
    keys = [str(k).strip() for k in (keys if isinstance(keys, list) else [keys]) if str(k or "").strip()]
    if not keys or len(keys) > MAX_PICKS:
        raise InvalidAttendance("ยังไม่ได้เลือกรายการ")
    out, (slips, meta, _sheet) = _slip_month(month)
    ackable = {i["key"] for i in out["slip"]["items"] if i["ack"]}
    if any(k not in ackable for k in keys):
        raise InvalidAttendance(SLIP_GONE)
    now = datetime.now(employees.BANGKOK).isoformat()
    acks = _save_acks(out["slip"]["sheet"]["id"], {k: {"by": who or "", "at": now} for k in keys} if on else {}, () if on else tuple(keys))
    timeslip_check.attach(out, slips, {**meta, "loaded_to": slip_loaded_to(out, meta.get("loaded_to")), "acks": acks})
    return {"acked": len(keys) if on else 0, "fingerprint": out["slip"]["fingerprint"], "counts": out["slip"]["counts"]}


# ------------------------------------------------------------------ each worker's own shift time (settings)
def list_schedules() -> dict:
    """Everyone paid by us (not resigned, not paid by HQ) with the default shift of his branch and position and his own times, if set."""
    _require()
    ready = has_v27()
    rows = supabase.select_all("employees", {"select": _EMP_COLS + (",shift_start,shift_end" if ready else ""), "status": "eq.active", "order": "code.asc"})
    people = []
    for e in rows:
        if (e.get("pay_group") or "company") == "hq" or is_free_hours(e.get("position")):
            continue
        fixed = (e.get("position") or "") in FIXED_POSITIONS
        own = schedule_minutes(e.get("shift_start"), e.get("shift_end"))
        people.append({"employee_id": e["id"], "code": e["code"], "name": employees.display_name(e.get("prefix"), e["full_name"], e.get("nickname")), "position": e.get("position") or "",
                       "branch": e.get("branch") or "", "default_minutes": expected_minutes(e.get("branch")) if fixed else None,
                       "start": clock_text(parse_clock(e.get("shift_start"))) if own is not None else None, "end": clock_text(parse_clock(e.get("shift_end"))) if own is not None else None,
                       "minutes": own})
    return {"ready": ready, "people": people}


def set_schedule(data: dict) -> dict:
    """Set one worker's own shift time (both times), or clear it (both empty) to go back to the default."""
    _require()
    if not has_v27():
        raise InvalidAttendance(NEEDS_V27)
    try:
        eid = str(uuid.UUID(str(data.get("employee_id") or "")))
    except ValueError:
        raise InvalidAttendance("ไม่พบพนักงาน")
    start, end = parse_clock(data.get("start")), parse_clock(data.get("end"))
    if (start is None) != (end is None):
        raise InvalidAttendance("ใส่เวลาเริ่มและเวลาเลิกให้ครบทั้งสองช่อง หรือเว้นว่างทั้งคู่")
    if start is not None and start == end:
        raise InvalidAttendance("เวลาเริ่มและเวลาเลิกต้องไม่เป็นเวลาเดียวกัน")
    emp = employees._get(eid)
    if start is not None and is_free_hours(emp.get("position")):
        raise InvalidAttendance("เด็กรถและพนักงานขับรถทำงานเวลาไม่แน่นอน — ตั้งเวลากะไม่ได้ (ไม่เช็คทำงานไม่ครบเวลา และไม่มี OT)")
    values = {"shift_start": clock_text(start), "shift_end": clock_text(end)}
    if employees.has_v129():                                  # the name follows the times (08:00-20:00 of a Saraburi ผลิต = กะกลางวัน)
        same = employees.shift_name_of({**emp, **values})       # the same hours again keep their name (โรงซอง กะกลางวัน stays itself)
        values["shift_name"] = same if same and same == emp.get("shift_name") else \
            employees.name_for_times(emp.get("branch"), emp.get("position"), values["shift_start"], values["shift_end"])
    supabase.update("employees", {"id": f"eq.{emp['id']}"}, values)
    return {"employee_id": emp["id"], "start": clock_text(start), "end": clock_text(end), "minutes": schedule_minutes(clock_text(start), clock_text(end))}
