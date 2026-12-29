"""
ทำความสะอาดหน้าโรง: the FOH cleaning record (owner, 14 Dec 2026; design: Ticketing/FOH-design-2026-12-14.md, section 12 "For building").

Reads the TEXT of LINE shift-leader group captions and attaches their photos for the owner to see, to record FOH cleaning; in phase 2 an
AI model also reads the photos (staff told separately). Owner approved 14 Dec 2026; staff are told by the owner's own notice in the group.
Never sends to LINE (no reply, no push: there is no LINE address in this module). Never changes pay. No CCTV. Only the group in
foh_clean_settings.group_id (one-to-one chats and any other group the bot is added to are ignored).

This is a NEW use of the recording (app/line_log.py). app/line_shift.py keeps its own promise for shifts and pay ("only WHEN someone
posts, never what they wrote, no AI") -- nothing here feeds the timetable or the pay forms.

How a post becomes a record (pure functions, unit-tested in tests/test_foh_clean.py):
  * a text with a job word (JOB_WORDS) and no SKIP_WORDS is a candidate; match() names the item(s) from WORDS, longest keyword first, and
    the area(s) named right after the item word (areas_in). No area named = every point of the item (owner rule 14 Dec: "ไม่ระบุจุด").
    A candidate that names no item is kept as match_key '?' (ไม่รู้ว่างานอะไร) for the owner to pick or dismiss.
  * attach(): the same poster's photos / videos just before the caption (gaps <= 10 min, at most 30 min back, stopping at their previous
    text), else within 5 min after it. One photo, one caption; an album (LINE imageSet) is never split; at most 12 loose photos.
  * the working day changes at 04:00 (ทำก่อนตี 4 นับเป็นวันก่อน); a day is judged at 08:00 the next morning (end of the ดึก shift).
  * month_grid(): the owner's month grid (and, for_print, the A4 sheet's marks: only confirmed records and owner ticks count there).

Statuses of a record: pending (รอตรวจ; no_photo = แจ้งไม่มีรูป) -> confirmed / rejected by the owner only; void (caption unsent while
pending); dismissed (not a cleaning post). Nothing is ever confirmed automatically. The matching and the attaching use no AI; since
29 Dec 2026 app/foh_clean_ai.py looks at the attached photos of a waiting record and unticks the ice / loading-sheet ones (one off
switch, the owner still confirms every record).

Tables: schema_v117.sql, and schema_v144.sql for the sorter's columns on foh_clean_photos (foh_clean_tasks, foh_clean_task_rules, foh_clean, foh_clean_photos, foh_clean_misses, foh_clean_settings, view
foh_clean_last). The parked foh_* tables of schema_v88 (the November phone page) are not used.
"""
import logging
import re
import threading
import time
import unicodedata
from calendar import monthrange
from datetime import date, datetime, timedelta, timezone
from io import BytesIO
from typing import Iterable, Optional
from zoneinfo import ZoneInfo

logger = logging.getLogger("icebox.foh_clean")

BANGKOK = ZoneInfo("Asia/Bangkok")
LINE_SINCE = date(2026, 12, 1)              # the group has been recorded from 01/12/2026 11:51
D0 = LINE_SINCE                             # the day every point and rule of phase 1 starts
DAY_CUT_HOUR = 4                            # ทำก่อนตี 4 นับเป็นวันก่อน
JUDGED_HOUR = 8                             # a day is judged at 08:00 the next morning (the ดึก shift, line_shift.SHIFTS, ends then)
BACK_GAP = timedelta(minutes=10)            # photos before a caption: gaps of at most this ...
BACK_MAX = timedelta(minutes=30)            # ... and no further back than this
FORWARD_MAX = timedelta(minutes=5)          # photos after a caption (only when none came before it)
LOOSE_CAP = 12                              # loose photos per caption (an album is never split)
SCAN_HOURS = 48                             # the background scan looks this far back
LOAD_MARGIN = timedelta(hours=2)            # rows read before `since` (the photos and texts before the first caption)
REATTACH_MARGIN = timedelta(hours=1)        # waiting records with a caption this long before `since` get their late photos too
JOB_EVERY = 300.0                           # the background scan runs at most every 5 minutes
RECORD_WINDOW_DAYS = 120                    # the grid reads records this far before the month (a weekly point's last done day)
HOME_DAYS = 31
THUMB_PX = 360
THUMB_DIR = "foh-clean/thumbs"
NEEDS_V117 = "ต้องรัน schema_v117.sql ใน Supabase ก่อน จึงจะใช้บันทึกทำความสะอาดหน้าโรงได้"
NO_FILE = "ไฟล์ยังไม่มา"
GONE_FILE = "ลบไฟล์แล้ว (เก็บ 7 วัน)"           # removed by the 7-day clean-up (app/line_media.py); never a waiting record's
OWNER = "เจ้าของ"

STATUSES = {"now": "บันทึก", "later": "ภายหลัง", "not_tracked": "ไม่บันทึก", "mechanic": "ช่าง", "elsewhere": "ที่อื่น"}
RECORD_STATUS = {"pending": "รอตรวจ", "confirmed": "ยืนยันแล้ว", "rejected": "ไม่ผ่าน", "void": "ข้อความถูกยกเลิก", "dismissed": "ไม่ใช่งานทำความสะอาด"}
TH_MONTHS = ["มกราคม", "กุมภาพันธ์", "มีนาคม", "เมษายน", "พฤษภาคม", "มิถุนายน", "กรกฎาคม", "สิงหาคม", "กันยายน", "ตุลาคม", "พฤศจิกายน", "ธันวาคม"]

# All 40 items of FOH-cleaning-items-2026-12-14.xlsx plus ฝาบ่อ (#41); nothing is removed (owner 14 Dec 2026). (no, key, name, frequency
# as on the paper sheet, status from 01/12/2026, days of the rule). schema_v117.sql seeds the same rows (a test compares them).
TASKS = (
    (6, "toilet", "ห้องน้ำพนักงาน", "ทุกวัน", "now", 1),
    (8, "footbath", "อ่างล้างเท้า (เปลี่ยนน้ำ + คลอรีน)", "ทุกวัน", "now", 1),
    (9, "sackbath", "อ่างล้างกระสอบ", "ทุกวัน", "now", 1),
    (1, "yard", "พื้นลานด้านหน้า", "ทุกวัน", "now", 1),
    (4, "mroom_floor", "พื้นห้องเครื่อง", "ทุกวัน", "now", 1),
    (37, "filter", "ล้างกรอง (backwash)", "-", "now", 1),
    (38, "water_test", "ตรวจน้ำ (pH / TDS)", "-", "now", 1),
    (18, "curtain", "ม่าน", "สัปดาห์ละครั้ง", "now", 7),
    (22, "dip_tank", "บ่อจุ่มซอง", "สัปดาห์ละครั้ง", "now", 7),
    (41, "tank_lid", "ฝาบ่อ", "สัปดาห์ละครั้ง", "now", 7),
    (26, "cold_top", "ห้องเย็นตู้บน", "สัปดาห์ละครั้ง", "now", 7),
    (27, "cold_bottom", "ห้องเย็นตู้ล่าง", "สัปดาห์ละครั้ง", "now", 7),
    (28, "cold_pack", "ห้องเย็นเก็บน้ำแข็งแพ็ค", "สัปดาห์ละครั้ง", "now", 7),
    (2, "line_floor", "พื้นไลน์ผลิต", "ทุกวัน", "later", 1),
    (3, "settling_floor", "พื้น บ่อตกตะกอน", "ทุกวัน", "later", 1),
    (10, "chlorine_ppm", "วัดคลอรีน ppm (อ่างเท้า 100, อ่างกระสอบ 800)", "ทุกวัน", "later", 1),
    (19, "walls", "ผนัง", "สัปดาห์ละครั้ง", "later", 7),
    (20, "lights", "หลอดไฟ", "สัปดาห์ละครั้ง", "later", 7),
    (21, "ceiling", "เพดาน", "สัปดาห์ละครั้ง", "later", 7),
    (23, "crane", "เครน", "สัปดาห์ละครั้ง", "later", 7),
    (24, "sack_rack", "ราว / ชั้นวางกระสอบ", "สัปดาห์ละครั้ง", "later", 7),
    (31, "bug_lamp", "หลอดไฟดักแมลง", "เดือนละครั้ง", "later", 30),
    (35, "extinguisher", "ถังดับเพลิง (7 ถัง)", "เดือนละครั้ง", "later", 30),
    (5, "trash_bins", "ถังขยะ", "ทุกวัน", "not_tracked", 1),
    (7, "hand_basin", "อ่างล้างมือ", "ทุกวัน", "not_tracked", 1),
    (11, "chlorine_tank", "ถังน้ำคลอรีน", "ทุกวัน", "not_tracked", 1),
    (12, "crusher", "เครื่องโม่น้ำแข็ง", "ทุกวัน", "not_tracked", 1),
    (13, "block_cutter", "เครื่องตัดก้อน", "ทุกวัน", "not_tracked", 1),
    (14, "splitter", "เครื่องผ่ากั๊ก", "ทุกวัน", "not_tracked", 1),
    (15, "hand_saw", "เครื่องซอยมือ", "ทุกวัน", "not_tracked", 1),
    (16, "grinder", "เครื่องบดน้ำแข็ง", "ทุกวัน", "not_tracked", 1),
    (17, "screw", "สกรูเหยียบน้ำแข็ง", "ทุกวัน", "not_tracked", 1),
    (25, "locker_room", "ห้องแต่งตัว", "สัปดาห์ละครั้ง", "not_tracked", 7),
    (30, "water_tub", "อ่างน้ำ", "สัปดาห์ละครั้ง", "not_tracked", 7),
    (32, "ice_stand", "แท่นรองน้ำแข็งซอง", "เดือนละครั้ง", "not_tracked", 30),
    (33, "tarp", "ผ้าใบคลุมบ่อ", "เดือนละครั้ง", "not_tracked", 30),
    (40, "rental_bins", "ล้างถังน้ำแข็งเช่า", "-", "not_tracked", 1),
    (29, "oil_tub", "อ่างน้ำมัน", "สัปดาห์ละครั้ง", "mechanic", 7),
    (34, "elec_cabinet", "ตู้ไฟ", "เดือนละครั้ง", "mechanic", 30),
    (36, "freeze_cooling", "ล้างฟรีซ / คูลลิ่ง", "เดือนละครั้ง", "mechanic", 30),
    (39, "truck", "ล้างรถ", "-", "elsewhere", 1),
)
TASK_KEYS = tuple(t[1] for t in TASKS)
SORT = {t[1]: i * 10 + 10 for i, t in enumerate(TASKS)}         # the grid's row order: the NOW items first, as on the paper
NAME = {t[1]: t[2] for t in TASKS}
SHORT = {"footbath": "อ่างล้างเท้า", "filter": "ล้างกรอง", "water_test": "ตรวจน้ำ pH/TDS", "chlorine_ppm": "วัดคลอรีน ppm",
         "extinguisher": "ถังดับเพลิง"}

# The points of an item (one grid row each), each from the day it exists. An item not listed has one point, area ''.
POINTS = {
    "footbath": (("ซอง", D0), ("1-2", D0), ("3-4", D0)),            # no foot bath at machine 5 (owner 14 Dec 2026)
    "mroom_floor": (("1-2", D0), ("3-4-5", D0), ("ซอง", D0)),
    "filter": (("บ่อ 1", D0), ("ถังน้ำดี", D0)),                      # two daily points, no rounds (owner 14 Dec 2026)
    "curtain": (("1-2", D0), ("3-4", D0), ("5", D0), ("ซอง", D0)),
}
# What a word or digit after the item word names. A digit with no point of that item (ล้างเท้า 5) = "ไม่รู้ว่าจุดไหน".
AREA_WORDS = {
    "footbath": {"ซอง": "ซอง", "1": "1-2", "2": "1-2", "3": "3-4", "4": "3-4"},
    "mroom_floor": {"ซอง": "ซอง", "1": "1-2", "2": "1-2", "3": "3-4-5", "4": "3-4-5", "5": "3-4-5"},
    "curtain": {"ซอง": "ซอง", "1": "1-2", "2": "1-2", "3": "3-4", "4": "3-4", "5": "5"},
    "filter": {"บ่อ1": "บ่อ 1", "ถังน้ำดี": "ถังน้ำดี"},
}

# Caption words per item, normalised (see normalise: lowercase, no spaces). Longer keywords are looked for first, and a keyword found
# hides the text under it: ตรวจหลังล้างกรอง before ล้างกรอง, อ่างน้ำมัน before อ่างน้ำ, หลอดไฟดักแมลง before หลอดไฟ.
WORDS = {
    "toilet": ("ห้องน้ำ",),
    "footbath": ("ล้างเท้า", "อ่างเท้า"),
    "sackbath": ("ล้างกระสอบ", "อ่างกระสอบ"),
    "yard": ("ลาน",),
    "mroom_floor": ("ห้องเครื่อง",),
    "filter": ("ล้างกรอง",),
    "water_test": ("ตรวจหลังล้างกรอง", "ตรวจน้ำ", "ph", "tds"),
    "curtain": ("ม่าน",),
    "dip_tank": ("บ่อจุ่ม", "จุ่มซอง"),
    "tank_lid": ("ฝาบ่อ",),
    "cold_top": ("ตู้บน",),
    "cold_bottom": ("ตู้ล่าง",),
    "cold_pack": ("ตู้แพ็ค", "ห้องแพ็ค", "ห้องเย็นแพ็ค", "เก็บน้ำแข็งแพ็ค"),
    "line_floor": ("ไลน์ผลิต",),
    "settling_floor": ("ตกตะกอน",),
    "chlorine_ppm": ("ppm", "วัดคลอรีน"),
    "walls": ("ผนัง",),
    "lights": ("หลอดไฟ",),
    "ceiling": ("เพดาน",),
    "crane": ("เครน",),
    "sack_rack": ("ชั้นวางกระสอบ", "ราววางกระสอบ", "ราวกระสอบ", "ชั้นวาง"),
    "bug_lamp": ("หลอดไฟดักแมลง", "ไฟดักแมลง"),
    "extinguisher": ("ถังดับเพลิง", "ดับเพลิง"),
    "trash_bins": ("ถังขยะ",),
    "hand_basin": ("อ่างล้างมือ", "ล้างมือ"),
    "chlorine_tank": ("ถังน้ำคลอรีน", "ถังคลอรีน"),
    "crusher": ("โม่",),
    "block_cutter": ("ตัดก้อน",),
    "splitter": ("ผ่ากั๊ก",),
    "hand_saw": ("ซอยมือ",),
    "grinder": ("เครื่องบด", "บดน้ำแข็ง"),
    "screw": ("สกรู",),
    "locker_room": ("ห้องแต่งตัว",),
    "water_tub": ("อ่างน้ำ",),
    "ice_stand": ("แท่นรอง",),
    "tarp": ("ผ้าใบ",),
    "oil_tub": ("อ่างน้ำมัน",),
    "elec_cabinet": ("ตู้ไฟ",),
    "freeze_cooling": ("ฟรีซ", "คูลลิ่ง"),
    "truck": ("รถ",),
}
# Hidden before the item words are looked for: ล้างห้องน้ำแข็ง is not the toilet; ไม่สามารถ ("could not") is not รถ (review 14 Dec 2026:
# "กวาดลานแล้วค่ะ ไม่สามารถล้างได้" was a truck wash and lost the yard).
MASKS = ("ห้องน้ำแข็ง", "สามารถ")
JOB_WORDS = ("ล้าง", "ทำความสะอาด", "เปลี่ยนน้ำ", "เติมคลอรีน", "ขัด", "กวาด", "เช็ด", "ตรวจ")
NOT_JOB = ("ขัดข้อง",)                      # "broken down", not ขัด (scrub): "ห้องเย็นตู้บนขัดข้องค่ะ" is a breakdown report
CHECK = "ตรวจ"                             # a job word only with a water-test word ("ช่างตรวจตู้บน" is the mechanic looking, not cleaning)
# checking words that count only for the items whose job IS a check (owner 15 Dec 2026, the staff caption list): ตรวจ / เช็ค ถังดับเพลิง,
# วัดคลอรีน / ppm. Measuring the chlorine of a bath is not changing its water: with no other job word it ticks only chlorine_ppm.
CHECK_ONLY = {"extinguisher": ("ตรวจ", "เช็ค", "เช็ก"), "chlorine_ppm": ("วัด", "ppm")}
SKIP_WORDS = ("อุณหภูมิ", "น้ำเกลือ")        # temperatures and brine readings are never cleaning
CHLORINE = "เติมคลอรีน"                    # counts as the foot / sack bath job (owner 14 Dec 2026); alone = the 3 foot baths + the sack tub
BIN_WORDS = ("โรบินสัน", "ถัง450", "ถัง200")
UNMATCHED = "?"

_KEYWORDS = sorted([(w, k) for k, ws in WORDS.items() for w in ws] + [(w, None) for w in MASKS], key=lambda x: (-len(x[0]), x[0]))
_THAI_DIGITS = str.maketrans("๐๑๒๓๔๕๖๗๘๙", "0123456789")
_TIME = re.compile(r"(?<![\d.:/])\d{1,2}[:.]\d{2}(?![\d])")
_DATE = re.compile(r"(?<![\d/])\d{1,2}/\d{1,2}(?:/\d{2,4})?(?![\d/])")
_ENDINGS = re.compile(r"(?:ค่ะ|คะ|ครับ|นะ)+(?=[\s,.!/]|$)")
_REPLACE = (("ล้างกอง", "ล้างกรอง"), ("แลกเปลี่ยน", "และเปลี่ยน"), ("แพ๊ค", "แพ็ค"), ("แพค", "แพ็ค"))
# หนึ่ง is 1 only right after an item word or บ่อ ("บ่อหนึ่ง", "ม่าน หนึ่ง"), never a name ("ล้างม่านพี่หนึ่งทำ")
_ONE = re.compile("(" + "|".join(re.escape(w) for w in sorted({"บ่อ", *(w for ws in WORDS.values() for w in ws)}, key=len, reverse=True))
                  + r")(\s*)หนึ่ง")
# Clock times said in words (2 ทุ่ม, ตี 4, 8 โมง, 8 น) and counts (3 อ่าง, 4 ผืน, 4 จุด, 100 ppm) are never points: the number becomes '#'
_CLOCK = re.compile(r"(?<![\d/-])\d{1,2}\s*(?:โมง|ทุ่ม|นาฬิกา)|ตี\s*\d{1,2}(?!\d)|(?<![\d/-])\d{1,2}\s*น(?=\.|\s|$)")
_COUNT = re.compile(r"(?<![\d/-])\d+(?=\s*(?:อ่าง|ผืน|จุด|ห้อง|รอบ|ppm))")


class FohCleanError(ValueError):
    """User-fixable problem; str() is a Thai message safe to show."""


class NotFound(Exception):
    pass


# ------------------------------------------------------------------ small helpers (pure)
def now_bkk() -> datetime:
    return datetime.now(BANGKOK).replace(tzinfo=None)


def to_bkk(value) -> Optional[datetime]:
    """A timestamp (ISO with a zone, as the database gives it) -> Bangkok time without a zone. A naive value is taken as Bangkok."""
    if value is None or value == "":
        return None
    if isinstance(value, datetime):
        t = value
    else:
        try:
            t = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        except ValueError:
            return None
    return t.astimezone(BANGKOK).replace(tzinfo=None) if t.tzinfo else t


def iso_bkk(t: Optional[datetime]) -> Optional[str]:
    """Bangkok time without a zone -> ISO with +07:00 for the database."""
    return t.replace(tzinfo=BANGKOK).isoformat() if t else None


def as_day(value) -> Optional[date]:
    if value is None or value == "":
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    try:
        return date.fromisoformat(str(value)[:10])
    except ValueError:
        return None


def dmy(d) -> str:
    d = as_day(d)
    return f"{d.day:02d}/{d.month:02d}/{d.year}" if d else ""


def dmy_be(d) -> str:
    """DD/MM/<พ.ศ.> for the printed sheet (owner: the print is in พ.ศ.)."""
    d = as_day(d)
    return f"{d.day:02d}/{d.month:02d}/{d.year + 543}" if d else ""


def month_of(value) -> tuple[date, date]:
    """'2026-12' (or a date in it) -> (first day, last day). Raises FohCleanError."""
    if isinstance(value, date):
        first = value.replace(day=1)
    else:
        m = re.fullmatch(r"(\d{4})-(\d{1,2})", str(value or "").strip())
        if not m or not 1 <= int(m.group(2)) <= 12 or not 2000 <= int(m.group(1)) <= 2100:
            raise FohCleanError("เดือนไม่ถูกต้อง (ใช้ YYYY-MM)")
        first = date(int(m.group(1)), int(m.group(2)), 1)
    return first, first.replace(day=monthrange(first.year, first.month)[1])


def clean_name(text) -> str:
    """A name without emoji and other symbols (a LINE name with a smiley after it -> the name alone): letters, marks, digits, spaces and . - ( ) only."""
    out = "".join(ch for ch in str(text or "") if unicodedata.category(ch)[0] in "LMN" or ch in " .-()")
    return " ".join(out.split())


def worker_name(employee: Optional[dict]) -> str:
    """The name the sheet's legend shows: the employee's nickname, else the full name, emoji and other symbols stripped."""
    if not employee:
        return ""
    return clean_name(employee.get("nickname")) or clean_name(employee.get("full_name"))


def task_label(task: str, area: str = "") -> str:
    name = SHORT.get(task) or NAME.get(task) or task
    return f"{name} {area}".strip()


def points_of(task: Optional[str], day: Optional[date] = None) -> list[str]:
    """The points of an item in force on `day` (every point when no day); [''] for an item with one point."""
    pts = POINTS.get(task or "")
    if not pts:
        return [""]
    return [a for a, since in pts if day is None or since <= day]


def point_from(task: str, area: str) -> Optional[date]:
    pts = POINTS.get(task)
    if not pts:
        return D0 if area == "" else None
    return next((since for a, since in pts if a == area), None)


def multi_point(task: Optional[str]) -> bool:
    return bool(POINTS.get(task or ""))


# ------------------------------------------------------------------ captions (pure)
def normalise(text) -> str:
    """Lowercase, Thai digits as 0-9, no spaces, no ค่ะ / คะ / ครับ / นะ at a word's end; ล้างกอง -> ล้างกรอง, แลกเปลี่ยน -> และเปลี่ยน,
    แพค / แพ๊ค -> แพ็ค, หนึ่ง -> 1 right after an item word or บ่อ. Times (8:00, 08.00, 2 ทุ่ม, ตี 4, 8 โมง, 8 น) and dates (14/12,
    14/12/69; not 1/2 or 3/4, which are points) become '#', so does the number of a count (3 อ่าง, 4 ผืน, 4 จุด, 100 ppm) and a space
    between two numbers, so no number is ever glued to another."""
    t = unicodedata.normalize("NFC", str(text or "")).lower().translate(_THAI_DIGITS).replace("เเ", "แ")
    t = _ONE.sub(r"\g<1>\g<2>1", t)
    t = _TIME.sub("#", t)
    t = _DATE.sub(lambda m: m.group(0) if m.group(0) in ("1/2", "3/4") else "#", t)
    t = _CLOCK.sub("#", t)
    t = _COUNT.sub("#", t)
    t = re.sub(r"(?<=\d)\s+(?=\d)", "#", t)
    t = _ENDINGS.sub("", t)
    t = re.sub(r"\s+", "", t)
    for a, b in _REPLACE:
        t = t.replace(a, b)
    return t


def _candidate(n: str) -> bool:
    if not n or any(w in n for w in SKIP_WORDS):
        return False
    for w in NOT_JOB:
        n = n.replace(w, "\0")
    if any(w in n for w in JOB_WORDS if w != CHECK):
        return True
    if CHECK in n and any(w in n for w in WORDS["water_test"]):
        return True
    return any(any(c in n for c in checks) and any(w in n for w in WORDS[task]) for task, checks in CHECK_ONLY.items())


def _job_outside_items(n: str) -> bool:
    """A job word (not ตรวจ) left once every item keyword is hidden: "วัดคลอรีนอ่างล้างเท้า" has none (its ล้าง is the bath's name),
    "เปลี่ยนน้ำอ่างล้างเท้า 100 ppm" has เปลี่ยนน้ำ."""
    masked = n
    for s, e, _ in _hits(n):
        masked = masked[:s] + "\0" * (e - s) + masked[e:]
    return any(w in masked for w in JOB_WORDS if w != CHECK)


def is_candidate(text) -> bool:
    """A text worth recording: it has a job word and is not a temperature / brine reading."""
    return _candidate(normalise(text))


def _hits(n: str) -> list[tuple[int, int, Optional[str]]]:
    """(start, end, task) of every keyword in the normalised text, longest first; a keyword found hides the text under it."""
    masked, hits = n, []
    for kw, task in _KEYWORDS:
        start = 0
        while True:
            i = masked.find(kw, start)
            if i < 0:
                break
            hits.append((i, i + len(kw), task))
            masked = masked[:i] + "\0" * len(kw) + masked[i + len(kw):]
            start = i + len(kw)
    return sorted(hits)


def _stops(n: str) -> list[int]:
    """Where an area list can end: every keyword (or mask) and every job word."""
    out = {s for s, _, _ in _hits(n)}
    for w in JOB_WORDS:
        i = n.find(w)
        while i >= 0:
            out.add(i)
            i = n.find(w, i + 1)
    return sorted(out)


def areas_in(text_after_item: str, task: str, day: Optional[date] = None) -> tuple[list[str], bool, bool]:
    """(areas, area_named, area_unknown) from the normalised text right after the item word. Only the text up to the next item keyword
    or job word is read ("ล้างม่าน ล้างกรองบ่อ 1": the 1 is the filter's). Times and dates are already '#' (normalise). 1/2 -> 1-2,
    3/4 -> 3-4 (3-4-5 for ห้องเครื่อง), 5 -> 5 (3-4-5 for ห้องเครื่อง), ซอง -> ซอง; for the filter บ่อ 1 / ถังน้ำดี (บ่อ N names no point
    of any other item). A number that is not a point of the item = area_unknown (it ticks nothing until the owner picks). Nothing named =
    every point, area_named False."""
    pts = points_of(task, day)
    if not multi_point(task):
        return [], False, False
    seg = text_after_item or ""
    stops = [p for p in _stops(seg) if p > 0]
    if stops:
        seg = seg[:stops[0]]
    if seg.startswith(tuple(w for w in JOB_WORDS)) or any(seg.startswith(kw) for kw, _ in _KEYWORDS):
        seg = ""
    words = AREA_WORDS.get(task, {})
    found, unknown = [], False
    for tok in re.findall(r"ซอง|บ่อ\d+|ถังน้ำดี|\d+", seg):
        if tok in words:
            found.append(words[tok])
        elif task == "filter":
            unknown = True
        elif tok.startswith("บ่อ"):
            continue                                # a tank (โรงซองบ่อ 1) is not a point of another item
        else:
            digits = re.sub(r"\D", "", tok)
            if not digits or len(digits) > 3:
                unknown = True
                continue
            for ch in digits:
                if ch in words:
                    found.append(words[ch])
                else:
                    unknown = True
    found = [a for a in pts if a in set(found)] if not unknown else []
    if unknown:
        return [], True, True
    if not found:
        return list(pts), False, False
    return found, True, False


def match(text, day: Optional[date] = None) -> list[tuple[str, list[str], bool, bool]]:
    """[(task_key, areas, area_named, area_unknown)] for a caption: one per item it names, in the order named ([] when it is not a
    candidate, or a candidate that names no item -- the scan keeps that one as '?').

    Rules (owner 14 Dec 2026): ห้องน้ำแข็ง is not the toilet; ล้างรถ hides ลาน; เติมคลอรีน is the foot / sack bath job, and with no bath
    named it ticks the 3 foot baths + the sack tub; ห้องเย็น with no ตู้ and พื้น with no ลาน / ห้องเครื่อง name no item (the owner picks);
    the rental-bin rule (ถัง + โรบินสัน / ถัง 450 / ถัง 200) applies only when no other item but ล้างรถ was named, and then the truck is the
    one carrying the bins (not a truck wash)."""
    n = normalise(text)
    if not _candidate(n):
        return []
    hits = [h for h in _hits(n) if h[2]]
    order: list[str] = []
    ends: dict[str, list[int]] = {}
    for s, e, task in hits:
        if task not in order:
            order.append(task)
        ends.setdefault(task, []).append(e)
    if "truck" in order and "yard" in order:
        order.remove("yard")
    if "ถัง" in n and any(w in n for w in BIN_WORDS) and not [t for t in order if t != "truck"]:
        order = ["rental_bins"]
        ends = {"rental_bins": [len(n)]}
    if "chlorine_ppm" in order and not _job_outside_items(n):
        order = [t for t in order if t not in ("footbath", "sackbath")]
    if CHLORINE in n and not {"footbath", "sackbath"} & set(order):
        at = n.find(CHLORINE) + len(CHLORINE)
        order += ["footbath", "sackbath"]
        ends.update(footbath=[at], sackbath=[at])
    out = []
    for task in order:
        named, unknown, picked = False, False, set()
        for e in ends.get(task, []):
            a, nm, unk = areas_in(n[e:], task, day)
            if unk:
                unknown = True
            elif nm:
                named = True
                picked |= set(a)
        pts = points_of(task, day)
        if not multi_point(task):
            out.append((task, [], False, False))
        elif unknown and not named:
            out.append((task, [], True, True))
        elif named:
            out.append((task, [a for a in pts if a in picked], True, False))
        else:
            out.append((task, list(pts), False, False))
    return out


# ------------------------------------------------------------------ days (pure)
def working_day(dt_bkk: datetime) -> date:
    """The working day of a moment (Bangkok): it changes at 04:00 -- a job done at 00:02 on 07/12 counts for 06/12."""
    return (dt_bkk - timedelta(hours=DAY_CUT_HOUR)).date()


def judged(day: date, now_bkk_: datetime) -> bool:
    """A day is judged from 08:00 the next morning (when the night shift has finished posting): nothing nags during the day."""
    return now_bkk_ >= datetime.combine(day + timedelta(days=1), datetime.min.time()) + timedelta(hours=JUDGED_HOUR)


def last_judged(now_bkk_: datetime) -> date:
    return (now_bkk_ - timedelta(hours=JUDGED_HOUR)).date() - timedelta(days=1)


# ------------------------------------------------------------------ photos (pure)
def _key(x: dict) -> tuple:
    return (x["at"], x["id"])


def attach(captions: list[dict], media: list[dict], texts: Iterable[dict] = (), taken: Iterable[int] = (),
           held: Optional[dict] = None) -> dict[int, list[int]]:
    """{caption row id: [media row ids]} -- which photos / videos go with which caption.

    captions: [{id, at, poster}] the captions to attach to; media: [{id, at, poster, album?, unsent?}]; texts: every text row of the
    group ({id, at, poster}, the captions included) -- a poster's text ends the run of photos before / after it; taken: media rows that
    are never attached automatically; held: {media row id: the caption row ids it may still go to} -- a photo kept by a record (decided,
    or attached by the owner) goes to no other caption than that record's own, so a record of the same caption keeps it (review 14 Dec
    2026: confirming the foot bath of "เปลี่ยนน้ำล้างเท้าเปลี่ยนน้ำล้างกระสอบ" took the photos off the sack bath still waiting).
    Same poster only. Before the caption: the run back while the gaps are <= 10 min, at most 30 min before the caption, stopping at the
    poster's previous text. Only when that finds nothing: the photos within 5 min after the caption, up to the poster's next text. One
    photo, one caption (a photo after caption A and before text B goes to B: the runs before EVERY text are taken first, so the crew
    photo posted just before "พนักงานกะเช้า ..." never lands on the foot-bath text before it -- 12/12 08:02). An album (LINE imageSet)
    goes whole, never split, even past LOOSE_CAP loose photos. Unsent photos are never attached."""
    taken = set(taken)
    held = held or {}
    caps = sorted(captions, key=_key)

    def blocked(m, c) -> bool:
        return m["id"] in held and c["id"] not in held[m["id"]]
    by_poster: dict[str, list[dict]] = {}
    albums: dict[tuple, list[dict]] = {}
    for m in sorted(media, key=_key):
        if m.get("unsent") or m["id"] in taken:
            continue
        by_poster.setdefault(m.get("poster") or "", []).append(m)
        if m.get("album"):
            albums.setdefault((m.get("poster") or "", m["album"]), []).append(m)
    said: dict[str, list[tuple]] = {}
    every: dict[int, dict] = {}
    for t in list(texts) + [{"id": c["id"], "at": c["at"], "poster": c.get("poster")} for c in caps]:
        if t["id"] not in every:
            every[t["id"]] = {"id": t["id"], "at": t["at"], "poster": t.get("poster")}
            said.setdefault(t.get("poster") or "", []).append(_key(t))
    for v in said.values():
        v.sort()
    out: dict[int, list[dict]] = {t: [] for t in every}
    claimed: set = set()

    def take(c, m, loose):
        if m.get("album"):
            members = [x for x in albums.get((m.get("poster") or "", m["album"]), []) if x["id"] not in claimed and not blocked(x, c)]
            out[c["id"]].extend(members)
            claimed.update(x["id"] for x in members)
            return loose, min((x["at"] for x in members), default=m["at"])
        out[c["id"]].append(m)
        claimed.add(m["id"])
        return loose + 1, m["at"]

    for c in sorted(every.values(), key=_key):                   # the runs before each text (a caption or not)
        p = c.get("poster") or ""
        ck = _key(c)
        prev = max((k for k in said.get(p, []) if k < ck), default=None)
        ref, loose = c["at"], 0
        for m in reversed([x for x in by_poster.get(p, []) if _key(x) < ck and (prev is None or _key(x) > prev)]):
            if m["id"] in claimed or blocked(m, c):
                continue
            if c["at"] - m["at"] > BACK_MAX or ref - m["at"] > BACK_GAP:
                break
            if not m.get("album") and loose >= LOOSE_CAP:
                break
            loose, ref = take(c, m, loose)
    for c in caps:                                               # after the caption, only when nothing came before it
        if out[c["id"]]:
            continue
        p = c.get("poster") or ""
        ck = _key(c)
        nxt = min((k for k in said.get(p, []) if k > ck), default=None)
        loose = 0
        for m in [x for x in by_poster.get(p, []) if _key(x) > ck]:
            if (nxt is not None and _key(m) >= nxt) or m["at"] - c["at"] > FORWARD_MAX:
                break
            if m["id"] in claimed or blocked(m, c):
                continue
            if not m.get("album") and loose >= LOOSE_CAP:
                break
            loose, _ = take(c, m, loose)
    return {c["id"]: [m["id"] for m in sorted(out[c["id"]], key=_key)] for c in caps}


def day_photos(day: date, rows: list[dict], poster: str = "") -> list[dict]:
    """Every photo / video of a working day for the manual picker, the given poster's first, then by time."""
    mine = [r for r in rows if working_day(r["at"]) == day]
    return sorted(mine, key=lambda r: (not poster or (r.get("poster") or "") != poster and (r.get("name") or "") != poster, r["at"], r["id"]))


# ------------------------------------------------------------------ rules and cells (pure)
def rules_index(rules: list[dict]) -> dict[str, list[dict]]:
    """{task: its rule rows oldest first}, from_day as a date and the rule's days as `every`."""
    out: dict[str, list[dict]] = {}
    for r in rules or []:
        row = dict(r)
        row["from_day"] = as_day(r.get("from_day"))
        rule = r.get("rule") or {}
        row["every"] = max(1, int((rule or {}).get("every") or 1)) if isinstance(rule, dict) else 1
        out.setdefault(r["task_key"], []).append(row)
    for v in out.values():
        v.sort(key=lambda x: x["from_day"])
    return out


def rule_on(idx: dict, task: Optional[str], day: date) -> Optional[dict]:
    """The rule row in force on `day`: the latest from_day <= day. Every change starts on a date and never reaches back."""
    best = None
    for r in idx.get(task or "", []):
        if r["from_day"] <= day:
            best = r
        else:
            break
    return best


def count_start(idx: dict, task: str, area: str, day: date, count_from: Optional[date]) -> Optional[date]:
    """The day misses count from for this point as of `day`: max(เริ่มนับ, the start of the NOW status in force, the point's own start).
    None = nothing counts that day (the item is not NOW, the point does not exist yet, or no เริ่มนับ is set)."""
    rows = idx.get(task, [])
    i = next((n for n in range(len(rows) - 1, -1, -1) if rows[n]["from_day"] <= day), None)
    pf = point_from(task, area)
    if i is None or rows[i].get("status") != "now" or count_from is None or pf is None or pf > day:
        return None
    while i > 0 and rows[i - 1].get("status") == "now":
        i -= 1
    return max(count_from, rows[i]["from_day"], pf)


def counts_done(r: dict, for_print: bool = False) -> bool:
    """On screen any record that counts as done: confirmed (the owner's own ticks too), or waiting from a caption. On paper: confirmed only.
    An AI-only record (phase 2) never counts until confirmed; rejected, void and dismissed never."""
    if r.get("status") == "confirmed":
        return True
    return not for_print and r.get("status") == "pending" and r.get("source") != "photo_ai"


def cell_index(records: list[dict]) -> dict[tuple, list[dict]]:
    """{(task, area, day): records} -- the records that tick each cell (waiting, confirmed, rejected; one with an unknown area ticks
    nothing until the owner picks)."""
    out: dict[tuple, list[dict]] = {}
    for r in records or []:
        task, d = r.get("task_key"), as_day(r.get("day"))
        if not task or not d or r.get("status") not in ("pending", "confirmed", "rejected") or r.get("area_unknown"):
            continue
        for a in (r.get("areas") or [] if multi_point(task) else [""]):
            out.setdefault((task, a, d), []).append(r)
    return out


def cell_state(records: list[dict], miss: Optional[dict] = None, *, judged_: bool = False, counting: bool = False, weekly: bool = False,
               overdue: bool = False, future: bool = False, for_print: bool = False) -> dict:
    """One cell: {"s": mark, "ids", "done", "missed", "excused", "cause", "fix"}.

    Screen marks: '/' confirmed, 'M' the owner's own tick, 'o' waiting, 't' แจ้งไม่มีรูป, 'X' rejected, 'a' AI เห็น (phase 2; counts for
    nothing), '-' missed (a judged daily point from เริ่มนับ on), '!' a weekly point past its days, '.' before counting / not due, ''
    not judged yet. The best record wins: confirmed / owner tick, then waiting, then แจ้งไม่มีรูป, then rejected, then missed -- one
    rejected post never hides a good one. Print marks: '/' confirmed / owner tick, 'X' rejected or missed, '' anything still waiting,
    not due or before เริ่มนับ (the weekly X goes on the first overdue day only: month_grid decides)."""
    ids = [r["id"] for r in records if r.get("id") is not None]
    good = [r for r in records if r.get("status") == "confirmed"]
    line = [r for r in records if r.get("status") == "pending" and r.get("source") != "photo_ai"]
    ai = [r for r in records if r.get("status") == "pending" and r.get("source") == "photo_ai"]
    bad = [r for r in records if r.get("status") == "rejected"]
    done = bool(good) or (not for_print and bool(line))
    missed = not done and counting and (overdue if weekly else judged_)
    out = {"s": "", "ids": ids, "done": done, "missed": missed, "excused": bool(miss and miss.get("excused")),
           "cause": (miss or {}).get("cause") or "", "fix": (miss or {}).get("fix") or ""}
    if for_print:
        if good:
            out["s"] = "/"
        elif line or ai:
            out["s"] = ""
        elif bad or missed:
            out["s"] = "X"
        return out
    if good:
        out["s"] = "/" if any(r.get("source") != "owner" for r in good) else "M"
    elif line:
        out["s"] = "o" if any(not r.get("no_photo") for r in line) else "t"
    elif bad:
        out["s"] = "X"
    elif ai:
        out["s"] = "a"
    elif future:
        out["s"] = ""
    elif weekly:
        out["s"] = "!" if missed else "."
    elif not counting:
        out["s"] = "."
    else:
        out["s"] = "-" if judged_ else ""
    return out


def weekly_status(last_done: Optional[date], today: date, every: int, count_from: Optional[date]) -> dict:
    """A weekly point today: {"base", "days" (since last done, None = never), "overdue", "never"}. Done on day D = due by D + every;
    from D + every + 1 with nothing it is overdue. A point never done counts from เริ่มนับ. `last_done` must already leave out
    rejected, void, dismissed and AI-only records (counts_done)."""
    if count_from is None:
        return {"base": None, "days": (today - last_done).days if last_done else None, "overdue": False, "never": last_done is None}
    base = max(last_done, count_from) if last_done else count_from
    return {"base": base, "days": (today - last_done).days if last_done else None, "overdue": (today - base).days > every,
            "never": last_done is None}


def _last_before(records: list[dict], task: str, area: str, before: date, for_print: bool, last_rows: list[dict],
                 window_start: Optional[date]) -> Optional[date]:
    """The last day this point was done before `before`: from the records read (they reach back to window_start), else from the
    foh_clean_last view when its day is older than the window."""
    best = None
    for r in records:
        if r.get("task_key") != task or not counts_done(r, for_print) or r.get("area_unknown"):
            continue
        d = as_day(r.get("day"))
        if d and d < before and (not multi_point(task) or area in (r.get("areas") or [])):
            best = d if best is None or d > best else best
    if best is not None:
        return best
    for v in last_rows or []:
        if v.get("task_key") == task and (v.get("area") or "") == area:
            d = as_day(v.get("last_confirmed_day") if for_print else v.get("last_day"))
            if d and d < before and (window_start is None or d < window_start):
                return d
    return None


def month_grid(tasks: list[dict], rules: list[dict], records: list[dict], misses: list[dict], last: list[dict], month,
               now: datetime, count_from: Optional[date], for_print: bool = False, window_start: Optional[date] = None) -> dict:
    """The month grid ({"rows", "others", "problems", "pending", ...}) laid out like the paper หน้าโรง sheet.

    Rows: every point of every item that is NOW on some day of the month, daily ones first, in the paper's order. Each day is judged by
    the rule row in force that day, so a status changed later never changes a month already printed. Misses and X start at
    count_start() (เริ่มนับ). A weekly point's clock starts at its last done day, which may be in an earlier month.
    for_print=True counts only confirmed records and the owner's ticks (the weekly clock too), puts X on missed and rejected cells and on
    the FIRST overdue day of a weekly point (and on day 1 when it is still overdue from the month before), and lists every X in
    "problems" (consecutive days of the same thing grouped)."""
    first, end = month_of(month)
    ndays = (end - first).days + 1
    days = [first + timedelta(days=i) for i in range(ndays)]
    today = working_day(now)
    idx = rules_index(rules)
    cells = cell_index(records)
    miss_by = {(m.get("task_key"), m.get("area") or "", as_day(m.get("day"))): m for m in misses or []}
    names = {t["key"]: t for t in tasks or []}
    order = sorted(names, key=lambda k: (names[k].get("sort", SORT.get(k, 999)), names[k].get("no", 0)))
    rows, problems = [], []
    for task in order:
        now_days = [d for d in days if (rule_on(idx, task, d) or {}).get("status") == "now"]
        if not now_days:
            continue
        every = rule_on(idx, task, now_days[-1])["every"]
        for area in points_of(task, end):
            label = task_label(task, area)
            last_done = _last_before(records, task, area, first, for_print, last, window_start) if every > 1 else None
            out_cells, marked = [], False
            for d in days:
                rule = rule_on(idx, task, d) or {}
                start = count_start(idx, task, area, d, count_from)
                counting = start is not None and d >= start
                recs = cells.get((task, area, d), [])
                is_weekly = rule.get("every", every) > 1
                future = d > today
                overdue = False
                if is_weekly and counting and not future:
                    base = max(last_done, start) if last_done else start
                    overdue = (d - base).days > rule["every"] and not any(counts_done(r, for_print) for r in recs)
                c = cell_state(recs, miss_by.get((task, area, d)), judged_=judged(d, now), counting=counting and not future, weekly=is_weekly,
                               overdue=overdue, future=future, for_print=for_print)
                if for_print and is_weekly:
                    if c["s"] == "X" and not recs:                       # overdue: X on the first day of the run only
                        c["s"] = "X" if not marked else ""
                        if not marked:
                            problems.append(_problem(task, area, d, "overdue", miss_by.get((task, area, d)), last=last_done, every=rule["every"]))
                        marked = True
                    elif not overdue:
                        marked = False
                    elif recs and c["s"] == "X":
                        marked = True
                if for_print and c["s"] == "X":
                    if any(r.get("status") == "rejected" for r in recs) and not any(r.get("status") == "confirmed" for r in recs):
                        problems.append(_problem(task, area, d, "rejected", None, rejected=[r for r in recs if r.get("status") == "rejected"]))
                    elif not is_weekly:
                        problems.append(_problem(task, area, d, "missed", miss_by.get((task, area, d))))
                if any(counts_done(r, for_print) for r in recs):
                    last_done = d
                c["d"] = d.isoformat()
                out_cells.append(c)
            ref = min(today, end)
            since = (ref - last_done).days if last_done and last_done <= ref else None
            rows.append({"task": task, "no": names[task].get("no"), "name": names[task].get("name") or NAME.get(task, task), "area": area,
                         "label": label, "group": "weekly" if every > 1 else "daily", "every": every,
                         "freq": "ทุกวัน" if every == 1 else f"ภายใน {every} วัน", "cells": out_cells,
                         "last_day": last_done.isoformat() if last_done and last_done <= ref else None, "since_days": since})
    rows.sort(key=lambda r: (r["group"] != "daily", order.index(r["task"]), points_of(r["task"]).index(r["area"]) if r["area"] in points_of(r["task"]) else 0))
    others = []
    for r in records or []:
        d, task = as_day(r.get("day")), r.get("task_key")
        if not task or not d or not first <= d <= end or r.get("status") not in ("pending", "confirmed", "rejected"):
            continue
        if (rule_on(idx, task, d) or {}).get("status") == "now":
            continue
        st = (rule_on(idx, task, d) or {}).get("status") or ""
        others.append({"id": r.get("id"), "day": d.isoformat(), "done_at": r.get("done_at"), "task": task, "name": task_label(task),
                       "task_status": st, "task_status_label": STATUSES.get(st, ""), "status": r.get("status"),
                       "status_label": RECORD_STATUS.get(r.get("status"), ""), "poster": r.get("poster") or "", "source": r.get("source")})
    others.sort(key=lambda o: (o["day"], str(o["done_at"] or "")), reverse=True)
    pending = [r for r in records or [] if r.get("status") == "pending" and as_day(r.get("day")) and first <= as_day(r.get("day")) <= end]
    return {"month": first.strftime("%Y-%m"), "first": first.isoformat(), "days": ndays, "today": today.isoformat(),
            "count_from": count_from.isoformat() if count_from else None, "judged_through": last_judged(now).isoformat(), "rows": rows,
            "others": others, "pending": len(pending), "pending_no_photo": sum(1 for r in pending if r.get("no_photo")),
            "problems": group_problems(problems, rows) if for_print else []}


def _problem(task, area, d, kind, miss, *, last=None, every=7, rejected=None) -> dict:
    if kind == "rejected":
        rs = rejected or []
        cause = "; ".join(x for x in dict.fromkeys((r.get("reason") or "").strip() for r in rs) if x)
        fix = "; ".join(x for x in dict.fromkeys((r.get("fix") or "").strip() for r in rs) if x)
        by = next((r.get("decided_by") for r in rs if r.get("decided_by")), "") or ""
        return {"task": task, "area": area, "day": d, "kind": kind, "what": "ไม่ผ่าน", "cause": cause, "fix": fix, "by": by}
    what = "ไม่มีบันทึก" if kind == "missed" else f"เกิน {every} วัน ({'ล่าสุด ' + dmy_be(last) if last else 'ยังไม่เคยมีบันทึก'})"
    m = miss or {}
    return {"task": task, "area": area, "day": d, "kind": kind, "what": what, "cause": m.get("cause") or "", "fix": m.get("fix") or "",
            "by": (m.get("noted_by") or "") if (m.get("cause") or m.get("fix")) else ""}


def group_problems(problems: list[dict], rows: list[dict]) -> list[dict]:
    """The problem table: every X one line, consecutive days of the same thing (same point, same words) grouped into one line, and the
    points of one item with the same days and words into one line ("พื้นห้องเครื่อง (3 จุด) ไม่มีบันทึก")."""
    runs: list[dict] = []
    for p in sorted(problems, key=lambda p: (p["task"], p["area"], p["kind"], p["day"])):
        r = runs[-1] if runs else None
        if (r and (r["task"], r["area"], r["kind"], r["what"], r["cause"], r["fix"], r["by"]) == (p["task"], p["area"], p["kind"], p["what"], p["cause"], p["fix"], p["by"])
                and (p["day"] - r["to"]).days == 1 and p["kind"] != "overdue"):
            r["to"] = p["day"]
            continue
        runs.append({**p, "from": p["day"], "to": p["day"]})
    merged: dict[tuple, dict] = {}
    for r in runs:
        k = (r["task"], r["kind"], r["what"], r["cause"], r["fix"], r["by"], r["from"], r["to"])
        merged.setdefault(k, {**r, "areas": []})["areas"].append(r["area"])
    row_order = {(x["task"], x["area"]): i for i, x in enumerate(rows)}
    out = []
    for r in merged.values():
        areas = [a for a in points_of(r["task"]) if a in r["areas"]]
        if not multi_point(r["task"]):
            label = task_label(r["task"])
        elif len(areas) == len(points_of(r["task"])) and len(areas) > 1:
            label = f"{task_label(r['task'])} ({len(areas)} จุด)"
        else:
            label = f"{task_label(r['task'])} {', '.join(areas)}"
        days = dmy_be(r["from"]) if r["from"] == r["to"] else f"{dmy_be(r['from'])}-{dmy_be(r['to'])}"
        what = f"{label} {r['what']}"
        out.append({"days": days, "from": r["from"].isoformat(), "to": r["to"].isoformat(), "task": r["task"], "areas": areas, "kind": r["kind"],
                    "what": what, "cause": r["cause"], "fix": r["fix"], "by": r["by"],
                    "_o": (r["from"], min(row_order.get((r["task"], a), 999) for a in (areas or [""])))})
    out.sort(key=lambda x: x.pop("_o"))
    return out


def point_warnings(rules: list[dict], records: list[dict], misses: list[dict], last: list[dict], now: datetime,
                   count_from: Optional[date]) -> list[dict]:
    """For the home page (owner only): [{"kind": "daily", "level", "label", "day", "streak"} | {"kind": "weekly", "level", "label",
    "days", "never"}]. Daily: a NOW point with nothing on the last judged day (from 08:00); 3+ days running = bad. Weekly: past its
    days since last done (any record that counts as done on screen) = warn, 2x its days or never done = bad. Nothing before เริ่มนับ;
    a cell marked "ไม่ต้องทำวันนี้" never warns; items that are not NOW never warn."""
    idx = rules_index(rules)
    cells = cell_index(records)
    excused = {(m.get("task_key"), m.get("area") or "", as_day(m.get("day"))) for m in misses or [] if m.get("excused")}
    j = last_judged(now)
    today = working_day(now)
    out = []
    for task in sorted(idx, key=lambda k: SORT.get(k, 999)):
        rule = rule_on(idx, task, today) or {}
        if rule.get("status") != "now":
            continue
        for area in points_of(task, today):
            label = task_label(task, area)
            if rule["every"] == 1:
                n, d = 0, j
                while True:
                    start = count_start(idx, task, area, d, count_from)
                    if start is None or d < start or (task, area, d) in excused or (today - d).days > HOME_DAYS:
                        break
                    if any(counts_done(r) for r in cells.get((task, area, d), [])):
                        break
                    n += 1
                    d -= timedelta(days=1)
                if n:
                    out.append({"kind": "daily", "level": "bad" if n >= 3 else "warn", "task": task, "area": area, "label": label, "day": j.isoformat(),
                                "streak": n})
                continue
            start = count_start(idx, task, area, today, count_from)
            if start is None or (task, area, today) in excused:
                continue
            done_days = [d for (t, a, d), rs in cells.items() if t == task and a == area and d <= today and any(counts_done(r) for r in rs)]
            view = next((as_day(v.get("last_day")) for v in last or [] if v.get("task_key") == task and (v.get("area") or "") == area), None)
            lastd = max([d for d in done_days + ([view] if view and view <= today else [])], default=None)
            st = weekly_status(lastd, today, rule["every"], start)
            if not st["overdue"]:
                continue
            bad = st["never"] or st["days"] >= 2 * rule["every"]
            out.append({"kind": "weekly", "level": "bad" if bad else "warn", "task": task, "area": area, "label": label, "days": st["days"],
                        "never": st["never"], "every": rule["every"]})
    return out


# ------------------------------------------------------------------ the database
def _sb():
    from app import supabase
    return supabase


_probe = {"at": 0.0, "ok": False}
V117_TABLES = (("foh_clean_tasks", "key"), ("foh_clean_task_rules", "id"), ("foh_clean", "id"), ("foh_clean_photos", "id"),
               ("foh_clean_misses", "id"), ("foh_clean_settings", "key"))


def has_v117() -> bool:
    """True once schema_v117.sql has been run (probed, cached 30 s)."""
    now = time.time()
    if now - _probe["at"] < 30:
        return _probe["ok"]
    sb = _sb()
    try:
        for table, col in V117_TABLES:
            sb.select(table, {"select": col, "limit": "1"})
        ok = True
    except sb.SupabaseError:
        ok = False
    _probe.update(at=now, ok=ok)
    return ok


def _require() -> None:
    if not has_v117():
        raise FohCleanError(NEEDS_V117)


def _chunks(xs: list, n: int = 150):
    xs = list(xs)
    for i in range(0, len(xs), n):
        yield xs[i:i + n]


def _in(values) -> str:
    return f"in.({','.join(str(v) for v in values)})"


def settings() -> dict:
    """{"count_from": date or None, "group_id": str or None} from foh_clean_settings."""
    vals = {r["key"]: r.get("value") for r in _sb().select("foh_clean_settings", {"select": "key,value"})}
    return {"count_from": as_day(vals.get("count_from")), "group_id": (str(vals["group_id"]) if vals.get("group_id") else None)}


def settings_view() -> dict:
    """GET /api/foh-clean/settings: เริ่มนับ (the owner sets it), the group (read-only on screen), and the background scan."""
    if not has_v117():
        return {"ready": False, "message": NEEDS_V117}
    s = settings()
    from app import foh_clean_ai
    return {"ready": True, "count_from": s["count_from"].isoformat() if s["count_from"] else None, "group_id": s["group_id"],
            "scan": scan_state(), "photo_sort": foh_clean_ai.view()}


def set_settings(data: dict, who: str = OWNER) -> dict:
    """PUT /api/foh-clean/settings {"count_from": "YYYY-MM-DD"} or {"photo_sort": true / false}: เริ่มนับ, or the photo sorter's one
    off switch (app/foh_clean_ai.py). group_id is seeded by schema_v117 and never changed here."""
    _require()
    if "photo_sort" in (data or {}) and "count_from" not in data:
        if not isinstance(data["photo_sort"], bool):
            raise FohCleanError("ค่าไม่ถูกต้อง")
        from app import foh_clean_ai
        foh_clean_ai.set_switch(data["photo_sort"])
        return settings_view()
    d = as_day((data or {}).get("count_from"))
    if not d or d < LINE_SINCE:
        raise FohCleanError(f"วันเริ่มนับไม่ถูกต้อง (ตั้งแต่ {dmy(LINE_SINCE)})")
    _sb().insert("foh_clean_settings", [{"key": "count_from", "value": d.isoformat(), "updated_at": datetime.now(timezone.utc).isoformat()}],
                 on_conflict="key")
    return settings_view()


def _tasks() -> list[dict]:
    rows = _sb().select("foh_clean_tasks", {"select": "key,no,name,sheet_freq,sort", "order": "sort.asc,no.asc"})
    return rows or [{"key": k, "no": no, "name": name, "sheet_freq": f, "sort": SORT[k]} for no, k, name, f, _, _ in TASKS]


def _rules() -> list[dict]:
    return _sb().select_all("foh_clean_task_rules", {"select": "id,task_key,from_day,status,rule,need_area,set_by,set_at", "order": "id.asc"})


REC_COLS = ("id,line_row_id,match_key,task_key,areas,area_named,area_unknown,day,done_at,done_at_from,ai_done_at,source,status,no_photo,"
            "line_user_id,poster,worker_id,caption,note,reason,fix,flags,decided_at,decided_by,created_at,updated_at")
MSG_COLS = ("id,event_at,event_type,source_type,group_id,user_id,display_name,message_type,message_id,text,media_path,media_cleanup,"
            "album:raw->message->imageSet->>id,unsend_id:raw->unsend->>messageId")


def _employees() -> dict[str, dict]:
    return {e["id"]: e for e in _sb().select_all("employees", {"select": "id,code,full_name,nickname,status", "order": "code.asc,id.asc"})}


def _people() -> tuple[dict[str, str], set]:
    """({LINE user_id: employee id} for the posters whose posts count, {the user_ids whose posts never count}) from line_people. counts
    false = the owner's own accounts and the office clerk: their texts are never cleaning records (14/12 the owner wrote "ตรวจน้ำไม่มี
    ใครส่งมาหลายวันแล้วนะครับ" in the group -- a complaint, not a water test) and they never become a worker."""
    sb = _sb()
    try:
        rows = sb.select_all("line_people", {"select": "user_id,employee_id,counts", "order": "user_id.asc"})
    except sb.SupabaseError:
        return {}, set()
    return ({r["user_id"]: r["employee_id"] for r in rows if r.get("employee_id") and r.get("counts")},
            {r["user_id"] for r in rows if r.get("counts") is False})


def _msg(m: dict) -> dict:
    """A line_messages row as the pure functions want it."""
    return {"id": m["id"], "at": to_bkk(m.get("event_at")), "poster": m.get("user_id") or m.get("display_name") or "", "user_id": m.get("user_id"),
            "name": clean_name(m.get("display_name")), "type": m.get("message_type"), "event": m.get("event_type"), "text": m.get("text") or "",
            "album": m.get("album") or None, "arrived": bool(m.get("media_path")), "message_id": m.get("message_id"),
            "gone": m.get("media_cleanup") == "gone",
            "unsend_id": m.get("unsend_id")}


def _messages(group_id: str, lo: datetime) -> list[dict]:
    rows = _sb().select_all("line_messages", {"select": MSG_COLS, "group_id": f"eq.{group_id}", "source_type": "eq.group",
                                              "event_at": f"gte.{iso_bkk(lo)}", "or": "(message_type.in.(text,image,video),event_type.eq.unsend)",
                                              "order": "id.asc"})
    return [x for x in (_msg(m) for m in rows) if x["at"] is not None]


# ------------------------------------------------------------------ the scan
def _since(since) -> datetime:
    if since is None:
        return now_bkk() - timedelta(hours=SCAN_HOURS)
    if isinstance(since, datetime):
        return to_bkk(since)
    d = as_day(since)
    if not d:
        raise FohCleanError("วันที่ไม่ถูกต้อง")
    return datetime.combine(max(d, LINE_SINCE), datetime.min.time())


def scan(since=None) -> dict:
    """Read the group from `since` (default the last 48 h, by event_at) and bring the records up to date. Never changes a decided record
    (status, item, areas, time done, worker) nor what the owner changed on a waiting one: the records of a caption are made once, when
    it has none yet (one per item matched), and the insert of one that exists does nothing.
      * new captions -> new records (pending; '?' when no item is named); the texts of posters whose posts never count
        (line_people.counts false: the owner's own accounts, the office clerk) are not read;
      * every WAITING caption record in the window: its photos again (late files are added, the owner's unticks and photos are kept),
        แจ้งไม่มีรูป again, and -- unless the owner set it -- the time done and the working day again;
      * a caption unsent in LINE: waiting -> void; decided -> flagged caption_unsent (once: รับทราบ keeps it as caption_unsent_seen);
      * a photo unsent: on a waiting record it is unticked (detached + unsent); on a decided one it stays and the record is flagged
        photo_unsent.
    Makes no thumbnails and downloads nothing. Returns what it did."""
    if not has_v117():
        return {"ready": False}
    sb = _sb()
    st = settings()
    gid = st["group_id"]
    if not gid:
        return {"ready": True, "skipped": "no group"}
    since_dt = _since(since)
    rows = _messages(gid, since_dt - LOAD_MARGIN)
    done = {"ready": True, "since": since_dt.isoformat(), "rows": len(rows), "new": 0, "voided": 0, "flagged": 0, "photos_added": 0,
            "photos_removed": 0, "updated": 0}
    if not rows:
        return done
    by_mid = {r["message_id"]: r for r in rows if r.get("message_id") and r["event"] == "message"}
    unsent_mids = {r["unsend_id"] for r in rows if r["event"] == "unsend" and r.get("unsend_id")}
    unsent = {by_mid[m]["id"] for m in unsent_mids if m in by_mid}
    for part in _chunks(sorted(m for m in unsent_mids if m not in by_mid)):
        unsent |= {x["id"] for x in sb.select("line_messages", {"select": "id", "message_id": _in(part)})}
    texts = [r for r in rows if r["event"] == "message" and r["type"] == "text" and r["id"] not in unsent]
    media = [{**r, "unsent": r["id"] in unsent} for r in rows if r["event"] == "message" and r["type"] in ("image", "video")]
    media_by = {m["id"]: m for m in media}
    min_id = min(r["id"] for r in rows)
    recs = sb.select_all("foh_clean", {"select": REC_COLS, "line_row_id": f"gte.{min_id}", "order": "id.asc"})
    known = {r["line_row_id"] for r in recs}
    people, silent = _people()
    batches: list[list[dict]] = []
    for t in texts:
        # a caption that has any record already is never matched again here (review 14 Dec 2026: after a change of WORDS a rescan
        # would put a second waiting record beside the one the owner already moved, decided or dismissed)
        if t["at"] < since_dt or t["id"] in known or t.get("user_id") in silent or not is_candidate(t["text"]):
            continue
        day = working_day(t["at"])
        one, seen = [], set()
        for task, areas, named, unknown in (match(t["text"], day) or [(UNMATCHED, [], False, False)]):
            if task in seen:
                continue
            seen.add(task)
            one.append({"line_row_id": t["id"], "match_key": task, "task_key": None if task == UNMATCHED else task, "areas": areas,
                        "area_named": named, "area_unknown": unknown, "day": day.isoformat(), "done_at": iso_bkk(t["at"]), "done_at_from": "post",
                        "source": "line", "status": "pending", "no_photo": True, "line_user_id": t["user_id"],
                        "poster": t["name"], "worker_id": people.get(t["poster"]), "caption": t["text"][:500]})
        batches.append(one)
    part: list[dict] = []
    for i, one in enumerate(batches):                              # a caption's records go in one insert: never half made
        part += one
        if part and (len(part) >= 200 or i == len(batches) - 1):
            made = sb.insert("foh_clean", part, on_conflict="line_row_id,match_key", ignore_duplicates=True)
            recs += made
            done["new"] += len(made)
            part = []
    by_id = {r["id"]: r for r in recs}
    stamp = datetime.now(timezone.utc).isoformat()
    # Every write below is conditional on what was read (review 14 Dec 2026): the owner may decide, tick or untick while the scan runs,
    # and the owner's change always wins -- the next scan looks again.
    for r in recs:                                                 # captions unsent in LINE
        if r.get("line_row_id") not in unsent:
            continue
        if r["status"] == "pending":
            if sb.update("foh_clean", {"id": f"eq.{r['id']}", "status": "eq.pending"}, {"status": "void", "updated_at": stamp}):
                r["status"] = "void"
                done["voided"] += 1
        elif r["status"] in ("confirmed", "rejected") and not {"caption_unsent", "caption_unsent_seen"} & set(r.get("flags") or []):
            done["flagged"] += _flag(sb, r, "caption_unsent", stamp)
    photos = [p for part in _chunks([r["id"] for r in recs]) for p in
              sb.select_all("foh_clean_photos", {"select": "id,clean_id,line_row_id,kind,thumb_path,attached_by,detached,unsent", "clean_id": _in(part),
                                                 "order": "id.asc"})]
    for p in photos:                                               # photos unsent in LINE
        r = by_id.get(p["clean_id"])
        if p["line_row_id"] not in unsent or p.get("unsent") or not r:
            continue
        if r["status"] == "pending":
            sb.update("foh_clean_photos", {"id": f"eq.{p['id']}"}, {"detached": True, "unsent": True})
            p.update(detached=True, unsent=True)
            continue
        if r["status"] in ("confirmed", "rejected") and "photo_unsent" not in (r.get("flags") or []):
            if not _flag(sb, r, "photo_unsent", stamp):
                continue                                           # the owner changed the record meanwhile: the next scan looks again
            done["flagged"] += 1
        sb.update("foh_clean_photos", {"id": f"eq.{p['id']}"}, {"unsent": True})
        p["unsent"] = True
    texts_by = {t["id"]: t for t in texts}
    redo = [r for r in recs if r["status"] == "pending" and r.get("source") == "line" and r.get("line_row_id") in texts_by
            and texts_by[r["line_row_id"]]["at"] >= since_dt - REATTACH_MARGIN]
    redo_ids = {r["id"] for r in redo}
    # The photos kept by a record go to no other caption (held): those of a decided record and those the owner attached. Not the scan's
    # own picks on a waiting record (picked again now), not an owner's untick (it binds only its own record, which never takes that photo
    # back: have_ids below), and nothing of a void or dismissed record -- so a caption posted again after an unsend gets its photos, and
    # the other record of a two-item caption keeps the photos when one of them is decided (review 14 Dec 2026).
    held: dict[int, set] = {}
    for p in photos:
        r = by_id.get(p["clean_id"])
        if not r or p.get("detached") or r["status"] in ("void", "dismissed"):
            continue
        if r["id"] in redo_ids and p.get("attached_by") != "owner":
            continue
        held.setdefault(p["line_row_id"], set()).add(r.get("line_row_id"))
    caps = {r["line_row_id"]: texts_by[r["line_row_id"]] for r in redo}
    auto = attach(list(caps.values()), media, texts, held=held)
    mine: dict[int, list[dict]] = {}
    for p in photos:
        mine.setdefault(p["clean_id"], []).append(p)
    add_rows, remove, plans = [], [], []
    for r in redo:
        want = auto.get(r["line_row_id"], [])
        cur = mine.get(r["id"], [])
        have_ids = {p["line_row_id"] for p in cur}
        add = [m for m in want if m not in have_ids]
        add_rows += [{"clean_id": r["id"], "line_row_id": m, "kind": media_by[m]["type"], "attached_by": "auto"} for m in add]
        drop = [p for p in cur if p.get("attached_by") == "auto" and not p.get("detached") and p["line_row_id"] not in want]
        remove += [p["id"] for p in drop]
        plans.append((r, ({p["line_row_id"] for p in cur if not p.get("detached")} - {p["line_row_id"] for p in drop}) | set(add)))
    # a live photo older than the rows read (an owner's pick from earlier that day): its time from line_messages, as _sync_photos does
    times = dict(media_by)
    for part in _chunks(sorted({m for _, live in plans for m in live if m not in times})):
        for x in sb.select("line_messages", {"select": "id,event_at", "id": _in(part)}):
            if to_bkk(x.get("event_at")):
                times[x["id"]] = {"at": to_bkk(x["event_at"])}
    for r, live in plans:
        changes = _post_times(r, live, times, texts_by[r["line_row_id"]]["at"])
        done["updated"] += _write_post_times(sb, r, changes, stamp)
    for part in _chunks(add_rows, 300):
        sb.insert("foh_clean_photos", part, on_conflict="clean_id,line_row_id", ignore_duplicates=True)
    done["photos_added"] = len(add_rows)
    for part in _chunks(remove):
        sb.delete("foh_clean_photos", {"id": _in(part), "attached_by": "eq.auto", "detached": "eq.false"})   # not one the owner just kept
    done["photos_removed"] = len(remove)
    return done


def _flag(sb, r: dict, flag: str, stamp: str) -> int:
    """Adds a flag to a decided record -- only if the record is as the scan read it (the owner's รับทราบ / เปิดใหม่ meanwhile wins).
    1 when written."""
    match = {"id": f"eq.{r['id']}", "status": f"eq.{r['status']}"}
    if r.get("updated_at"):
        match["updated_at"] = f"eq.{r['updated_at']}"
    flags = list(r.get("flags") or []) + [flag]
    if not sb.update("foh_clean", match, {"flags": flags, "updated_at": stamp}):
        return 0
    r.update(flags=flags, updated_at=stamp)
    return 1


def _write_post_times(sb, r: dict, changes: dict, stamp: str) -> int:
    """Writes _post_times' changes on a record still waiting; the time done and the day only while the owner has not set them. 1 when
    anything was written."""
    wrote = False
    base = {"id": f"eq.{r['id']}", "status": "eq.pending"}
    if "no_photo" in changes:
        wrote |= bool(sb.update("foh_clean", base, {"no_photo": changes["no_photo"], "updated_at": stamp}))
    times = {k: changes[k] for k in ("done_at", "day") if k in changes}
    if times:
        wrote |= bool(sb.update("foh_clean", {**base, "done_at_from": "eq.post"}, {**times, "updated_at": stamp}))
    return int(wrote)


def _post_times(r: dict, live: Iterable[int], media_by: dict, caption_at: datetime) -> dict:
    """What changes on a waiting record from its live photos: แจ้งไม่มีรูป, and -- unless the owner set it -- the time done (the earliest
    photo, else the caption) and the working day. Nothing when the time of a live photo is not known (never a wrong แจ้งไม่มีรูป)."""
    live = list(live)
    if any(m not in media_by for m in live):
        return {}
    out = {}
    no_photo = not live
    if bool(r.get("no_photo")) != no_photo:
        out["no_photo"] = no_photo
    if (r.get("done_at_from") or "post") == "post":
        at = min([media_by[m]["at"] for m in live] + [caption_at]) if live else caption_at
        if to_bkk(r.get("done_at")) != at:
            out["done_at"] = iso_bkk(at)
        if as_day(r.get("day")) != working_day(at):
            out["day"] = working_day(at).isoformat()
    return out


# ------------------------------------------------------------------ the background job and the backfill
_job_lock = threading.Lock()
_job_state = {"last": 0.0, "since": None, "result": None, "error": None, "finished_at": None, "started_at": None}


def scan_state() -> dict:
    return {"running": _job_lock.locked(), "since": _job_state["since"], "started_at": _job_state["started_at"],
            "finished_at": _job_state["finished_at"], "result": _job_state["result"], "error": _job_state["error"]}


def _run(since) -> None:
    """The scan in its thread. The caller has taken _job_lock already (so a run that was answered "started" always runs); this releases it."""
    try:
        _job_state.update(since=str(since) if since else None, started_at=now_bkk().isoformat(timespec="seconds"), error=None)
        _job_state["result"] = scan(since)
        if _job_state["result"].get("ready") and not _job_state["result"].get("skipped"):
            from app import foh_clean_ai
            _job_state["result"].update(foh_clean_ai.after_scan())  # the photo sorter (and a trial when one is asked for); never raises
    except Exception as exc:                                        # noqa: BLE001 -- the next run tries again
        logger.exception("foh_clean scan failed")
        _job_state["error"] = str(exc)[:300]
    finally:
        _job_state["finished_at"] = now_bkk().isoformat(timespec="seconds")
        _job_lock.release()


def _start(since, name: str) -> bool:
    """Takes the lock HERE, then starts _run in its own thread (review 14 Dec 2026: checking the lock and taking it in the thread let the
    5-minute job slip in between, and a backfill answered "started" never ran). False when a run is going."""
    if not _job_lock.acquire(blocking=False):
        return False
    try:
        threading.Thread(target=_run, args=(since,), name=name, daemon=True).start()
    except BaseException:
        _job_lock.release()
        raise
    return True


def job() -> bool:
    """The scheduler's hook (app/mgr_jobs.tick, every minute): at most every JOB_EVERY seconds, scan() of the last 48 h in its own
    thread, so tick is never held up; a run still going is not started twice. Off until schema_v117 has run. Never raises. True when a run
    was started."""
    try:
        if _job_lock.locked() or (_job_state["last"] and time.monotonic() - _job_state["last"] < JOB_EVERY):
            return False
        if not has_v117():
            return False
        if not _start(None, "foh-clean"):
            return False
        _job_state["last"] = time.monotonic()
        return True
    except Exception:
        logger.exception("foh_clean job failed to start")
        return False


def rescan(since=None) -> dict:
    """POST /api/foh-clean/rescan: scan() from `since` (the backfill is rescan(2026-12-01)) in the same thread and lock as the job.
    Returns at once."""
    _require()
    d = _since(since or LINE_SINCE)
    if not _start(d, "foh-clean-rescan"):
        return {"started": False, "message": "กำลังทำอยู่"}
    return {"started": True, "since": d.date().isoformat()}


# ------------------------------------------------------------------ what the owner's page reads
def _month_records(first: date, end: date) -> tuple[list[dict], list[dict], list[dict], date]:
    sb = _sb()
    window = first - timedelta(days=RECORD_WINDOW_DAYS)
    records = sb.select_all("foh_clean", {"select": REC_COLS, "day": f"gte.{window.isoformat()}", "and": f"(day.lte.{end.isoformat()})",
                                          "status": "in.(pending,confirmed,rejected)", "order": "id.asc"})
    misses = sb.select_all("foh_clean_misses", {"select": "*", "day": f"gte.{first.isoformat()}", "and": f"(day.lte.{end.isoformat()})",
                                                "order": "id.asc"})
    last = sb.select_all("foh_clean_last", {"select": "*", "order": "task_key.asc,area.asc"})
    return records, misses, last, window


def month_data(month, now: Optional[datetime] = None, for_print: bool = False) -> dict:
    """The grid of a month (month_grid) from the database, with the tasks, the records and the settings it was built from."""
    first, end = month_of(month)
    now = now or now_bkk()
    st = settings()
    tasks, rules = _tasks(), _rules()
    records, misses, last, window = _month_records(first, end)
    grid = month_grid(tasks, rules, records, misses, last, first, now, st["count_from"], for_print=for_print, window_start=window)
    return {"grid": grid, "tasks": tasks, "rules": rules, "settings": st,
            "records": [r for r in records if as_day(r.get("day")) and first <= as_day(r.get("day")) <= end]}


def month_view(month, now: Optional[datetime] = None) -> dict:
    """GET /api/foh-clean/month?m=YYYY-MM."""
    if not has_v117():
        return {"ready": False, "message": NEEDS_V117}
    return {"ready": True, **month_data(month, now)["grid"]}


SEEN = "_seen"                              # a flag the owner has looked at (รับทราบ)


def active_flags(r: dict) -> list[str]:
    """The flags not looked at yet (caption_unsent, photo_unsent): a looked-at one is kept as "<flag>_seen" and shown no more."""
    return [f for f in (r.get("flags") or []) if not f.endswith(SEEN)]


def _record_out(r: dict, photos: list[dict], media: dict, emps: dict, idx: dict) -> dict:
    task, d = r.get("task_key"), as_day(r.get("day"))
    rule = (rule_on(idx, task, d or now_bkk().date()) or {}) if task else {}
    shown = []
    for p in sorted(photos, key=lambda p: (str(media.get(p["line_row_id"], {}).get("event_at") or ""), p["line_row_id"])):
        m = media.get(p["line_row_id"], {})
        shown.append({"line_row_id": p["line_row_id"], "kind": p.get("kind") or m.get("message_type") or "image", "arrived": bool(m.get("media_path")),
                      "gone": m.get("media_cleanup") == "gone", "at": iso_bkk(to_bkk(m.get("event_at"))) if m.get("event_at") else None, "attached_by": p.get("attached_by") or "auto",
                      "detached": bool(p.get("detached")), "unsent": bool(p.get("unsent")),
                      # unticked by the photo sorter (app/foh_clean_ai.py): 'ice' / 'sheet'; '' once the owner ticks it back
                      "sorted_out": p.get("ai_kind") if p.get("detached") and not p.get("unsent") and (p.get("attached_by") or "auto") == "auto"
                      and p.get("ai_kind") in ("ice", "sheet") else ""})
    live = [p for p in shown if not p["detached"]]
    waiting_file = any(not p["arrived"] for p in live)
    tick = (r.get("status") == "pending" and bool(task) and not r.get("no_photo") and not r.get("area_unknown") and not waiting_file
            and r.get("source") == "line" and bool(live))
    return {"id": r["id"], "line_row_id": r.get("line_row_id"), "match_key": r.get("match_key"), "task_key": task,
            "task_name": task_label(task) if task else "", "task_status": rule.get("status") or "",
            "task_status_label": STATUSES.get(rule.get("status") or "", ""),
            "areas": list(r.get("areas") or []), "points": [a for a in points_of(task, d) if a] if task else [],
            "area_named": bool(r.get("area_named")), "area_unknown": bool(r.get("area_unknown")), "day": d.isoformat() if d else None,
            "done_at": iso_bkk(to_bkk(r.get("done_at"))) if r.get("done_at") else None, "done_at_from": r.get("done_at_from") or "post",
            "source": r.get("source"), "status": r.get("status"), "status_label": RECORD_STATUS.get(r.get("status"), ""),
            "no_photo": bool(r.get("no_photo")), "poster": r.get("poster") or "", "line_user_id": r.get("line_user_id"),
            "worker_id": r.get("worker_id"), "worker_name": worker_name(emps.get(r.get("worker_id"))) if r.get("worker_id") else "",
            "caption": r.get("caption") or "", "note": r.get("note") or "", "reason": r.get("reason") or "", "fix": r.get("fix") or "",
            "flags": active_flags(r), "decided_at": r.get("decided_at"), "decided_by": r.get("decided_by") or "",
            "created_at": r.get("created_at"), "photos": shown, "waiting_file": waiting_file, "tick": tick}


def records_out(rows: list[dict], rules: Optional[list[dict]] = None) -> list[dict]:
    """Records as the page shows them, with their photos (and whether each file has reached IceBox yet) and the worker's name."""
    sb = _sb()
    ids = [r["id"] for r in rows]
    photos = [p for part in _chunks(ids) for p in sb.select_all("foh_clean_photos", {"select": "*", "clean_id": _in(part), "order": "id.asc"})]
    lids = sorted({p["line_row_id"] for p in photos})
    media = {m["id"]: m for part in _chunks(lids) for m in sb.select("line_messages", {"select": "id,message_type,media_path,media_cleanup,event_at", "id": _in(part)})}
    emps = _employees() if any(r.get("worker_id") for r in rows) else {}
    idx = rules_index(rules if rules is not None else _rules())
    by: dict[int, list[dict]] = {}
    for p in photos:
        by.setdefault(p["clean_id"], []).append(p)
    return [_record_out(r, by.get(r["id"], []), media, emps, idx) for r in rows]


def _sort_newest(recs: list[dict]) -> list[dict]:
    return sorted(recs, key=lambda r: (r.get("day") or "", r.get("done_at") or "", r["id"]), reverse=True)


def queue() -> dict:
    """GET /api/foh-clean/queue: every waiting record (newest first; the page groups them by working day), the decided ones flagged
    because their caption / a photo was unsent in LINE, the counts, and the lists the page picks from."""
    if not has_v117():
        return {"ready": False, "message": NEEDS_V117}
    sb = _sb()
    rules = _rules()
    pending = sb.select_all("foh_clean", {"select": REC_COLS, "status": "eq.pending", "order": "id.asc"})
    flagged = [r for r in sb.select_all("foh_clean", {"select": REC_COLS, "status": "in.(confirmed,rejected)", "flags": "neq.{}", "order": "id.asc"})
               if active_flags(r)]
    out = records_out(pending + flagged, rules)
    waiting = _sort_newest([r for r in out if r["status"] == "pending"])
    flag = _sort_newest([r for r in out if r["status"] != "pending"])
    emps = _employees()
    idx = rules_index(rules)
    today = working_day(now_bkk())
    return {"ready": True, "records": waiting, "flagged": flag,
            "counts": {"pending": len(waiting), "no_photo": sum(1 for r in waiting if r["no_photo"] and r["task_key"]),
                       "unmatched": sum(1 for r in waiting if not r["task_key"]), "ai": sum(1 for r in waiting if r["source"] == "photo_ai"),
                       "waiting_file": sum(1 for r in waiting if r["waiting_file"]), "ticked": sum(1 for r in waiting if r["tick"]),
                       "flagged": len(flag)},
            "tasks": [{"key": k, "no": no, "name": task_label(k), "status": (rule_on(idx, k, today) or {}).get("status") or s,
                       "points": [a for a in points_of(k, today) if a]} for no, k, _, _, s, _ in sorted(TASKS, key=lambda t: SORT[t[1]])],
            "employees": [{"id": e["id"], "code": e.get("code") or "", "name": worker_name(e)} for e in emps.values()
                          if (e.get("status") or "active") == "active"]}


def cell_view(task: str, area: str, day) -> dict:
    """GET /api/foh-clean/cell?task=&area=&day=: everything on one cell of the grid -- its records with photos, the owner's note on a
    missed cell, and for a weekly point the last 5 days it was done."""
    _require()
    d = as_day(day)
    if task not in TASK_KEYS or not d:
        raise FohCleanError("ไม่พบช่องนี้")
    area = area or ""
    if area not in points_of(task):
        raise FohCleanError("ไม่พบจุดนี้")
    sb = _sb()
    rules = _rules()
    rows = sb.select_all("foh_clean", {"select": REC_COLS, "task_key": f"eq.{task}", "day": f"eq.{d.isoformat()}", "order": "id.asc"})
    rows = [r for r in rows if r.get("status") in ("pending", "confirmed", "rejected")
            and (not multi_point(task) or area in (r.get("areas") or []))]
    miss = sb.select("foh_clean_misses", {"select": "*", "task_key": f"eq.{task}", "area": f"eq.{area}", "day": f"eq.{d.isoformat()}"})
    idx = rules_index(rules)
    rule = rule_on(idx, task, d) or {}
    recent: list[str] = []
    if rule.get("every", 1) > 1:
        done = sb.select("foh_clean", {"select": "day,areas,status,source,area_unknown", "task_key": f"eq.{task}", "status": "in.(pending,confirmed)",
                                       "order": "day.desc", "limit": "60"})
        for r in done:
            if counts_done(r) and not r.get("area_unknown") and (not multi_point(task) or area in (r.get("areas") or [])):
                x = str(r["day"])[:10]
                if x not in recent:
                    recent.append(x)
    return {"task": task, "area": area, "label": task_label(task, area), "day": d.isoformat(), "status": rule.get("status") or "",
            "every": rule.get("every", 1), "records": records_out(rows, rules), "miss": miss[0] if miss else None, "recent": recent[:5]}


def day_photos_view(day, poster: str = "") -> dict:
    """GET /api/foh-clean/day-photos?day=&poster=: every photo / video of a working day (04:00 to 04:00) in the group, the poster's
    first -- the manual picker for แจ้งไม่มีรูป (02/12: khin took the water-test photos, อุ๊ posted the caption)."""
    _require()
    d = as_day(day)
    if not d:
        raise FohCleanError("วันที่ไม่ถูกต้อง")
    gid = settings()["group_id"]
    if not gid:
        return {"day": d.isoformat(), "photos": []}
    lo = datetime.combine(d, datetime.min.time()) + timedelta(hours=DAY_CUT_HOUR)
    rows = _sb().select_all("line_messages", {"select": MSG_COLS, "group_id": f"eq.{gid}", "source_type": "eq.group", "event_type": "eq.message",
                                              "message_type": "in.(image,video)", "event_at": f"gte.{iso_bkk(lo)}",
                                              "and": f"(event_at.lt.{iso_bkk(lo + timedelta(days=1))})", "order": "id.asc"})
    msgs = [x for x in (_msg(m) for m in rows) if x["at"]]
    out = day_photos(d, msgs, poster)
    return {"day": d.isoformat(), "photos": [{"line_row_id": m["id"], "kind": m["type"], "at": iso_bkk(m["at"]), "poster": m["name"],
                                              "same_poster": bool(poster) and poster in (m["poster"], m["name"]), "arrived": m["arrived"],
                                              "gone": m["gone"]} for m in out]}


# ------------------------------------------------------------------ the owner's decisions
def _get(rec_id: int) -> dict:
    rows = _sb().select("foh_clean", {"select": REC_COLS, "id": f"eq.{int(rec_id)}"})
    if not rows:
        raise NotFound("ไม่พบรายการนี้")
    return rows[0]


def _parse_done_at(value) -> datetime:
    t = to_bkk(value)
    if not t:
        raise FohCleanError("เวลาทำไม่ถูกต้อง")
    if t > now_bkk() + timedelta(minutes=5):
        raise FohCleanError("เวลาทำต้องไม่อยู่ในอนาคต")
    if t.date() < LINE_SINCE - timedelta(days=1):
        raise FohCleanError("เวลาทำไม่ถูกต้อง")
    return t


def _check_worker(worker_id) -> Optional[str]:
    if worker_id in (None, ""):
        return None
    import uuid
    try:
        wid = str(uuid.UUID(str(worker_id)))
    except ValueError:
        raise FohCleanError("ไม่พบพนักงาน")
    if not _sb().select("employees", {"select": "id", "id": f"eq.{wid}", "limit": "1"}):
        raise FohCleanError("ไม่พบพนักงาน")
    return wid


def _clean_areas(task: str, areas, day: Optional[date]) -> list[str]:
    if not multi_point(task):
        return []
    pts = points_of(task, day)
    got = [str(a) for a in (areas or [])]
    bad = [a for a in got if a not in pts]
    if bad:
        raise FohCleanError(f"จุดไม่ถูกต้อง: {', '.join(bad)}")
    if not got:
        raise FohCleanError("เลือกอย่างน้อย 1 จุด")
    return [a for a in pts if a in got]


def _edits(r: dict, data: dict) -> dict:
    """The owner's changes before confirming: item, areas, time done (moves the working day), worker, note."""
    out: dict = {}
    day = as_day(r.get("day"))
    if data.get("done_at") not in (None, ""):
        t = _parse_done_at(data["done_at"])
        day = working_day(t)
        out.update(done_at=iso_bkk(t), day=day.isoformat(), done_at_from="owner")
    task = r.get("task_key")
    if "task_key" in data:
        new = str(data.get("task_key") or "")
        if new not in TASK_KEYS:
            raise FohCleanError("เลือกงานจากรายการ")
        if new != task:
            task = new
            if data.get("areas"):
                out.update(task_key=task, areas=_clean_areas(task, data["areas"], day), area_named=True, area_unknown=False)
            else:
                out.update(task_key=task, areas=[a for a in points_of(task, day) if a], area_named=False, area_unknown=False)
    if "areas" in data and task and "areas" not in out and multi_point(task):
        out.update(areas=_clean_areas(task, data["areas"], day), area_named=True, area_unknown=False)
    if "worker_id" in data:
        out["worker_id"] = _check_worker(data.get("worker_id"))
    if "note" in data:
        out["note"] = " ".join(str(data.get("note") or "").split())[:500]
    return out


def _sync_photos(r: dict) -> dict:
    """After the owner ticks / unticks a photo of a waiting record: แจ้งไม่มีรูป and (unless the owner set it) the time done again."""
    sb = _sb()
    photos = sb.select("foh_clean_photos", {"select": "line_row_id,detached", "clean_id": f"eq.{r['id']}"})
    live = [p["line_row_id"] for p in photos if not p.get("detached")]
    media = {m["id"]: {"at": to_bkk(m["event_at"])} for part in _chunks(live)
             for m in sb.select("line_messages", {"select": "id,event_at", "id": _in(part)})}
    cap = to_bkk(r.get("done_at"))
    if r.get("line_row_id"):
        c = sb.select("line_messages", {"select": "id,event_at", "id": f"eq.{r['line_row_id']}"})
        cap = to_bkk(c[0]["event_at"]) if c else cap
    return _post_times(r, live, media, cap) if cap else {}


def decide(rec_id: int, action: str, data: Optional[dict] = None, who: str = OWNER) -> dict:
    """POST /api/foh-clean/records/{id} {"action": ...}. The owner alone decides:
      confirm (optional edits with it), reject {reason (required), fix}, reopen (a confirmed / rejected / dismissed one waits again),
      dismiss (ไม่ใช่งานทำความสะอาด), edit {task_key, areas, done_at, worker_id, note}, attach / detach {line_row_id} (a photo of the
      group), note {note}, ack (the unsent flags looked at), void (an owner tick made by mistake).
    Changing done_at moves the working day and is kept (done_at_from = owner). Confirming an AI record (phase 2) takes the AI's time done
    unless the owner set one. Returns the record as the page shows it."""
    _require()
    data = dict(data or {})
    sb = _sb()
    r = _get(rec_id)
    st = r.get("status")
    now_iso = datetime.now(timezone.utc).isoformat()
    ch: dict = {}
    if action in ("confirm", "edit", "attach", "detach", "dismiss", "reject") and st != "pending":
        raise FohCleanError("รายการนี้ตัดสินแล้ว — เปิดใหม่ก่อนแก้")
    if action in ("confirm", "edit"):
        ch = _edits(r, data)
        if action == "confirm":
            m = {**r, **ch}
            if not m.get("task_key"):
                raise FohCleanError("เลือกงานก่อนยืนยัน")
            if multi_point(m["task_key"]) and (m.get("area_unknown") or not m.get("areas")):
                raise FohCleanError("เลือกจุดก่อนยืนยัน")
            if m.get("source") == "photo_ai" and m.get("done_at_from") != "owner" and m.get("ai_done_at"):
                t = to_bkk(m["ai_done_at"])
                ch.update(done_at=iso_bkk(t), day=working_day(t).isoformat(), done_at_from="ai")
            ch.update(status="confirmed", decided_at=now_iso, decided_by=who)
    elif action == "reject":
        reason = " ".join(str(data.get("reason") or "").split())[:300]
        if not reason:
            raise FohCleanError("ใส่เหตุผลที่ไม่ผ่าน")
        ch = {"status": "rejected", "reason": reason, "fix": " ".join(str(data.get("fix") or "").split())[:300], "decided_at": now_iso,
              "decided_by": who}
    elif action == "reopen":
        if st not in ("confirmed", "rejected", "dismissed") or r.get("source") == "owner":
            raise FohCleanError("เปิดรายการนี้ใหม่ไม่ได้")
        ch = {"status": "pending", "decided_at": None, "decided_by": None}
        if st == "dismissed":
            mk = r.get("match_key")
            ch["task_key"] = mk if mk in TASK_KEYS else None
    elif action == "dismiss":
        ch = {"status": "dismissed", "task_key": None, "decided_at": now_iso, "decided_by": who}
    elif action == "void":
        if r.get("source") != "owner" or st != "confirmed":
            raise FohCleanError("ยกเลิกได้เฉพาะรายการที่เจ้าของติ๊กเอง")
        ch = {"status": "void", "decided_at": now_iso, "decided_by": who}
    elif action == "note":
        ch = {"note": " ".join(str(data.get("note") or "").split())[:500]}
    elif action == "ack":
        # looked at: the flag stays as "<flag>_seen", so the next scan (the unsend is read again for 2 days) never raises it again
        ch = {"flags": sorted({f if f.endswith(SEEN) else f + SEEN for f in (r.get("flags") or [])})}
    elif action in ("attach", "detach"):
        try:
            lid = int(data.get("line_row_id") or 0)
        except (TypeError, ValueError):
            raise FohCleanError("ไม่พบรูปนี้ในกลุ่ม")
        cur = sb.select("foh_clean_photos", {"select": "id,detached,attached_by", "clean_id": f"eq.{r['id']}", "line_row_id": f"eq.{lid}"})
        if action == "attach":
            gid = settings()["group_id"]
            m = sb.select("line_messages", {"select": "id,group_id,source_type,message_type", "id": f"eq.{lid}"})
            if not m or not gid or m[0].get("group_id") != gid or m[0].get("source_type") != "group" or m[0].get("message_type") not in ("image", "video"):
                raise FohCleanError("ไม่พบรูปนี้ในกลุ่ม")
            if cur:
                sb.update("foh_clean_photos", {"id": f"eq.{cur[0]['id']}"}, {"detached": False, "attached_by": "owner"})
            else:
                sb.insert("foh_clean_photos", [{"clean_id": r["id"], "line_row_id": lid, "kind": m[0]["message_type"], "attached_by": "owner"}])
        else:
            if not cur:
                raise FohCleanError("รูปนี้ไม่ได้อยู่ในรายการ")
            sb.update("foh_clean_photos", {"id": f"eq.{cur[0]['id']}"}, {"detached": True})
        ch = _sync_photos(r)
    else:
        raise FohCleanError("คำสั่งไม่ถูกต้อง")
    if ch:
        ch["updated_at"] = now_iso
        sb.update("foh_clean", {"id": f"eq.{r['id']}"}, ch)
    return records_out([{**r, **ch}])[0]


def bulk_confirm(ids: list, who: str = OWNER) -> dict:
    """POST /api/foh-clean/records/bulk {"ids": [...]}: ยืนยันที่เลือก -- every ticked record in one go. One that cannot be confirmed as it
    stands (no item, no point, already decided) is left waiting and named in "skipped"."""
    _require()
    try:
        want = sorted({int(x) for x in ids or []})
    except (TypeError, ValueError):
        raise FohCleanError("รายการไม่ถูกต้อง")
    if not want:
        return {"confirmed": 0, "skipped": []}
    sb = _sb()
    rows = [r for part in _chunks(want) for r in sb.select("foh_clean", {"select": REC_COLS, "id": _in(part)})]
    found = {r["id"]: r for r in rows}
    ok, skipped, ai = [], [], []
    for i in want:
        r = found.get(i)
        why = ("ไม่พบรายการ" if not r else "ตัดสินแล้ว" if r["status"] != "pending" else "ยังไม่ได้เลือกงาน" if not r.get("task_key")
               else "ยังไม่ได้เลือกจุด" if multi_point(r["task_key"]) and (r.get("area_unknown") or not r.get("areas")) else "")
        if why:
            skipped.append({"id": i, "why": why})
        elif r.get("source") == "photo_ai" and r.get("done_at_from") != "owner" and r.get("ai_done_at"):
            ai.append(r)
        else:
            ok.append(i)
    now_iso = datetime.now(timezone.utc).isoformat()
    for part in _chunks(ok):
        sb.update("foh_clean", {"id": _in(part), "status": "eq.pending"},
                  {"status": "confirmed", "decided_at": now_iso, "decided_by": who, "updated_at": now_iso})
    for r in ai:
        t = to_bkk(r["ai_done_at"])
        sb.update("foh_clean", {"id": f"eq.{r['id']}"}, {"status": "confirmed", "done_at": iso_bkk(t), "day": working_day(t).isoformat(),
                                                       "done_at_from": "ai", "decided_at": now_iso, "decided_by": who, "updated_at": now_iso})
    return {"confirmed": len(ok) + len(ai), "skipped": skipped}


def manual_tick(data: dict, who: str = OWNER) -> dict:
    """POST /api/foh-clean/manual {task, areas, day, note, worker_id?}: เจ้าของติ๊กเอง -- a job done with no post (05/12: ตู้บน was written
    on the photo only). A note is required. Counts as confirmed (M on screen, / on paper)."""
    _require()
    data = dict(data or {})
    task = str(data.get("task") or data.get("task_key") or "")
    if task not in TASK_KEYS:
        raise FohCleanError("เลือกงานจากรายการ")
    d = as_day(data.get("day"))
    if not d or d < LINE_SINCE or d > working_day(now_bkk()):
        raise FohCleanError("วันที่ไม่ถูกต้อง")
    note = " ".join(str(data.get("note") or "").split())[:500]
    if not note:
        raise FohCleanError("ใส่หมายเหตุว่าทำแล้วอย่างไร")
    areas = _clean_areas(task, data.get("areas") or [a for a in points_of(task, d) if a], d) if multi_point(task) else []
    now_iso = datetime.now(timezone.utc).isoformat()
    row = {"line_row_id": None, "match_key": task, "task_key": task, "areas": areas, "area_named": bool(data.get("areas")), "area_unknown": False,
           "day": d.isoformat(), "done_at": None, "done_at_from": "owner", "source": "owner", "status": "confirmed", "no_photo": False,
           "poster": who, "worker_id": _check_worker(data.get("worker_id")), "caption": "", "note": note, "decided_at": now_iso, "decided_by": who}
    made = _sb().insert("foh_clean", [row])
    return records_out(made)[0]


def set_miss(data: dict, who: str = OWNER) -> dict:
    """PUT /api/foh-clean/miss {task, area, day, cause, fix, excused}: the owner's note on a missed cell (สาเหตุ / การแก้ไข ป้องกัน, printed
    in the problem table) and "ไม่ต้องทำวันนี้" (no home warning; it still prints X, because the job was not done). All empty = removed."""
    _require()
    data = dict(data or {})
    task, area, d = str(data.get("task") or data.get("task_key") or ""), str(data.get("area") or ""), as_day(data.get("day"))
    if task not in TASK_KEYS or area not in points_of(task) or not d:
        raise FohCleanError("ไม่พบช่องนี้")
    cause = " ".join(str(data.get("cause") or "").split())[:300]
    fix = " ".join(str(data.get("fix") or "").split())[:300]
    excused = bool(data.get("excused"))
    sb = _sb()
    if not cause and not fix and not excused:
        sb.delete("foh_clean_misses", {"task_key": f"eq.{task}", "area": f"eq.{area}", "day": f"eq.{d.isoformat()}"})
        return {"task_key": task, "area": area, "day": d.isoformat(), "cause": "", "fix": "", "excused": False, "deleted": True}
    row = {"task_key": task, "area": area, "day": d.isoformat(), "cause": cause, "fix": fix, "excused": excused, "noted_by": who,
           "noted_at": datetime.now(timezone.utc).isoformat()}
    saved = sb.insert("foh_clean_misses", [row], on_conflict="task_key,area,day")
    return {**row, **(saved[0] if saved else {}), "deleted": False}


def tasks_view() -> dict:
    """GET /api/foh-clean/tasks: รายการงาน -- every item with its status today, rule, points and the dated history of its rule rows."""
    if not has_v117():
        return {"ready": False, "message": NEEDS_V117}
    tasks, rules = _tasks(), _rules()
    idx = rules_index(rules)
    today = working_day(now_bkk())
    out = []
    for t in tasks:
        k = t["key"]
        cur = rule_on(idx, k, today) or {}
        hist = [{"from_day": r["from_day"].isoformat(), "status": r.get("status"), "status_label": STATUSES.get(r.get("status"), ""),
                 "every": r["every"], "need_area": bool(r.get("need_area")), "set_by": r.get("set_by") or "", "set_at": r.get("set_at")}
                for r in idx.get(k, [])]
        every = cur.get("every", 1)
        out.append({"key": k, "no": t.get("no"), "name": t.get("name") or NAME.get(k, k), "short": task_label(k), "sheet_freq": t.get("sheet_freq") or "",
                    "status": cur.get("status") or "", "status_label": STATUSES.get(cur.get("status") or "", ""),
                    "since": cur["from_day"].isoformat() if cur else None, "every": every,
                    "freq": "ทุกวัน" if every == 1 else f"ภายใน {every} วัน", "need_area": bool(cur.get("need_area")),
                    "points": [{"area": a, "from_day": s.isoformat()} for a, s in POINTS.get(k, ())], "words": list(WORDS.get(k, ())),
                    "history": hist})
    return {"ready": True, "today": today.isoformat(), "statuses": STATUSES, "tasks": out}


def set_status(data: dict, who: str = OWNER) -> dict:
    """PUT /api/foh-clean/tasks {task, status, from_day}: the owner changes an item's status from a date (today or later: a change never
    reaches back, so a month already printed prints the same way again). The rule and need_area in force that day are kept."""
    _require()
    data = dict(data or {})
    task, status, d = str(data.get("task") or data.get("key") or ""), str(data.get("status") or ""), as_day(data.get("from_day"))
    if task not in TASK_KEYS:
        raise FohCleanError("เลือกงานจากรายการ")
    if status not in STATUSES:
        raise FohCleanError("สถานะไม่ถูกต้อง")
    if not d or d < working_day(now_bkk()):
        raise FohCleanError("วันที่เริ่มต้องเป็นวันนี้หรือหลังจากนี้ (เปลี่ยนย้อนหลังไม่ได้)")
    cur = rule_on(rules_index(_rules()), task, d) or {}
    row = {"task_key": task, "from_day": d.isoformat(), "status": status, "rule": cur.get("rule") or {"every": 1, "unit": "day"},
           "need_area": bool(cur.get("need_area")), "set_by": who, "set_at": datetime.now(timezone.utc).isoformat()}
    _sb().insert("foh_clean_task_rules", [row], on_conflict="task_key,from_day")
    return next(t for t in tasks_view()["tasks"] if t["key"] == task)


# ------------------------------------------------------------------ photos
def _thumb(data: bytes) -> bytes:
    """A photo -> a THUMB_PX JPEG, turned the right way up (EXIF), as the parked phone page made them (stash 350367b prepare_photo)."""
    from PIL import Image, ImageOps
    im = ImageOps.exif_transpose(Image.open(BytesIO(data)))
    if im.mode not in ("RGB", "L"):
        im = im.convert("RGB")
    im.thumbnail((THUMB_PX, THUMB_PX))
    buf = BytesIO()
    im.save(buf, "JPEG", quality=72, optimize=True)
    return buf.getvalue()


_placeholder: dict = {}


def video_placeholder() -> bytes:
    """The small grey picture shown for a video (a play triangle; no frame is read in phase 1)."""
    if "v" not in _placeholder:
        from PIL import Image, ImageDraw
        im = Image.new("RGB", (THUMB_PX, 270), (90, 90, 90))
        ImageDraw.Draw(im).polygon([(150, 95), (150, 175), (215, 135)], fill=(235, 235, 235))
        buf = BytesIO()
        im.save(buf, "JPEG", quality=80)
        _placeholder["v"] = buf.getvalue()
    return _placeholder["v"]


def photo(line_row_id: int, thumb: bool = False) -> tuple[bytes, str]:
    """GET /api/foh-clean/photo/{line_row_id}: a photo / video of the group, only when it is attached to a cleaning record (or lies on a
    working day with a waiting record: the manual picker). Rows of another group or a one-to-one chat are never served. NotFound("ไฟล์
    ยังไม่มา") while LINE's file has not reached IceBox. thumb=True: the stored thumbnail, made now from the photo the first time (a video
    gets a placeholder). Returns (bytes, mime)."""
    _require()
    sb = _sb()
    gid = settings()["group_id"]
    rows = sb.select("line_messages", {"select": "id,event_at,group_id,source_type,event_type,message_type,message_id,media_path,media_cleanup",
                                       "id": f"eq.{int(line_row_id)}"})
    m = rows[0] if rows else None
    if not m or not gid or m.get("group_id") != gid or m.get("source_type") != "group" or m.get("message_type") not in ("image", "video"):
        raise NotFound("ไม่พบรูปนี้")
    att = sb.select("foh_clean_photos", {"select": "id,thumb_path", "line_row_id": f"eq.{m['id']}"})
    if not att:
        at = to_bkk(m.get("event_at"))
        if not at or not sb.select("foh_clean", {"select": "id", "status": "eq.pending", "day": f"eq.{working_day(at).isoformat()}", "limit": "1"}):
            raise NotFound("ไม่พบรูปนี้")
    if not m.get("media_path"):
        raise NotFound(NO_FILE)
    if m.get("media_cleanup") == "gone":
        stored = next((p["thumb_path"] for p in att if p.get("thumb_path")), None) if thumb else None
        if stored:
            try:
                return sb.storage_download(stored, bucket=sb.PRIVATE_BUCKET), "image/jpeg"
            except sb.SupabaseError:
                pass
        raise NotFound(GONE_FILE)
    video = m.get("message_type") == "video"
    if thumb and video:
        return video_placeholder(), "image/jpeg"
    if thumb:
        stored = next((p["thumb_path"] for p in att if p.get("thumb_path")), None)
        if stored:
            try:
                return sb.storage_download(stored, bucket=sb.PRIVATE_BUCKET), "image/jpeg"
            except sb.SupabaseError:
                logger.warning("foh_clean: thumbnail %s missing, made again", stored)
        data = sb.storage_download(m["media_path"], bucket=sb.PRIVATE_BUCKET)
        try:
            small = _thumb(data)
        except Exception:                                           # noqa: BLE001 -- a file Pillow cannot open is served as it is
            return data, "image/jpeg"
        if att:
            path = f"{THUMB_DIR}/{m.get('message_id') or m['id']}.jpg"
            try:
                sb.storage_upload(path, small, "image/jpeg", upsert=True, bucket=sb.PRIVATE_BUCKET)
                sb.update("foh_clean_photos", {"line_row_id": f"eq.{m['id']}"}, {"thumb_path": path})
            except sb.SupabaseError:
                logger.exception("foh_clean: storing a thumbnail failed")
        return small, "image/jpeg"
    if video:
        return _video_bytes(sb, m["media_path"]), "video/mp4"
    return sb.storage_download(m["media_path"], bucket=sb.PRIVATE_BUCKET), "image/jpeg"


# A browser plays a video by byte ranges (Safari asks 0-1 first, then the rest; a seek asks again): the last few videos are kept a short
# while so each range is not a new download from Storage. Only after photo()'s checks.
VIDEO_CACHE_N = 3
VIDEO_CACHE_SECONDS = 600
_video_cache: dict[str, tuple[float, bytes]] = {}
_video_lock = threading.Lock()


def _video_bytes(sb, path: str) -> bytes:
    now = time.monotonic()
    with _video_lock:
        hit = _video_cache.get(path)
        if hit and now - hit[0] < VIDEO_CACHE_SECONDS:
            return hit[1]
    data = sb.storage_download(path, bucket=sb.PRIVATE_BUCKET)
    with _video_lock:
        _video_cache[path] = (now, data)
        for old in sorted(_video_cache, key=lambda k: _video_cache[k][0])[:-VIDEO_CACHE_N]:
            del _video_cache[old]
    return data


# ------------------------------------------------------------------ the home page (owner only)
def home_data(now: Optional[datetime] = None) -> dict:
    """What app/home.py needs: the rule rows, เริ่มนับ, the last done day of every point with no date window (foh_clean_last), the
    records and misses of the last HOME_DAYS days, and the waiting records. {"ready": False} before schema_v117."""
    if not has_v117():
        return {"ready": False}
    sb = _sb()
    now = now or now_bkk()
    since = (working_day(now) - timedelta(days=HOME_DAYS + 1)).isoformat()
    st = settings()
    records = sb.select_all("foh_clean", {"select": "id,task_key,areas,area_unknown,day,status,source,no_photo", "day": f"gte.{since}",
                                          "status": "in.(pending,confirmed,rejected)", "order": "id.asc"})
    misses = sb.select_all("foh_clean_misses", {"select": "task_key,area,day,excused", "day": f"gte.{since}", "order": "id.asc"})
    pending = sb.select_all("foh_clean", {"select": "id,day,no_photo,task_key,source", "status": "eq.pending", "order": "id.asc"})
    return {"ready": True, "rules": _rules(), "count_from": st["count_from"],
            "last": sb.select_all("foh_clean_last", {"select": "*", "order": "task_key.asc,area.asc"}), "records": records, "misses": misses,
            "pending": {"count": len(pending), "no_photo": sum(1 for p in pending if p.get("no_photo") and p.get("task_key")),
                        "oldest_day": min((str(p["day"])[:10] for p in pending if p.get("day")), default=None)}}
