"""
พนักงาน -- the staff of both branches in one table (employees, schema_v21.sql).

An employee is never deleted once anything points at them (loans, warning letters, memos): "removing" one is ลาออก
(status 'resigned', with the date and the reason), and they can be brought back. A row added by mistake, with nothing
pointing at it, can be deleted. A พนักงานขับรถ is also a row of `drivers` (who drives which truck): that row is made and kept up to date from the employee (sync_driver), never edited on its own.

Pure rules (clean_employee, clean_resign, summarize) are unit-tested; the database calls are thin. The section can have a
second lock (settings.hr_pin / HR_PIN): check_pin() is called by every endpoint in this module's group.
"""
import hmac
import re
import time
import uuid
from datetime import date, datetime, timedelta, timezone
from typing import Optional

from app import fleet, supabase
from app.config import settings

BRANCHES = fleet.BRANCHES
STATUSES = ("active", "resigned")
END_AHEAD_DAYS = 800                               # how far ahead a leaving date may be typed in แก้ไข (a last day agreed a year or two ahead)
DRIVER_POSITION = "พนักงานขับรถ"                  # a position that starts with this is a driver: it gets a row in `drivers` (who drives which truck)
POSITION_PRESETS = ["ผลิต", "พนักงานขับรถสาย", "พนักงานขับรถหน้าโรง", "เด็กรถ", "ช่าง", "แพ็ค", "หัวหน้างาน", "ผู้ช่วยหัวหน้างาน", "เสมียนออฟฟิศ", "ล้างกระสอบ", "นับกระสอบ", "อีเวนต์"]
# ---- the กะ a role works, by branch (owner, 18 Dec 2026: "กะ / เวลาทำงาน should be a selection ... it should choose for me"): the form offers
# these by name. Saraburi ผลิต work day or night, or in the โรงซอง on its own two shifts, 00:00-12:00 and 08:00-20:00 (the same hours as the
# main day shift: the name tells them apart, so it is kept); the หน้าโรง หัวหน้างาน and their ผู้ช่วย work the three
# factory shifts (as app/line_shift.py SHIFTS). A role not listed keeps the times people of it already use, and ตั้งเวลาเอง.
FOH_SHIFTS = (("กะเช้า", "07:00", "16:00"), ("กะบ่าย", "15:00", "00:00"), ("กะดึก", "23:00", "08:00"))
NAMED_SHIFTS = {("สระบุรี", "ผลิต"): (("กะกลางวัน", "08:00", "20:00"), ("กะกลางคืน", "20:00", "08:00"),
                                     ("โรงซอง กะเที่ยงคืน", "00:00", "12:00"), ("โรงซอง กะกลางวัน", "08:00", "20:00")),
                ("สระบุรี", "หัวหน้างาน"): FOH_SHIFTS, ("สระบุรี", "ผู้ช่วยหัวหน้างาน"): FOH_SHIFTS}
# Kaeng Khoi ผลิต are two teams named after their leaders, swapping day and night on the 1st and the 16th of every month: the first team named
# works the day in the half-month starting at the date (owner, 18 Dec 2026: "every 16th 1st, อาเล rn is day 08:00-20:00, ขนม 20:00-08:00").
TEAM_SHIFTS = {("แก่งคอย", "ผลิต"): (("กะอาเล", "กะขนม"), date(2026, 12, 16))}
TEAM_DAY, TEAM_NIGHT = ("08:00", "20:00"), ("20:00", "08:00")
NEEDS_V21 = "ยังใช้ส่วนพนักงานไม่ได้ — ต้องรันไฟล์ schema_v21.sql และ schema_v22.sql ใน Supabase ก่อน"
PREFIXES = ("นาย", "นาง", "นางสาว")
GENDERS = ("ชาย", "หญิง")
GENDER_OF = {"นาย": "ชาย", "นาง": "หญิง", "นางสาว": "หญิง"}
BANGKOK = timezone(timedelta(hours=7))
CODE_RE = re.compile(r"^[A-Z0-9][A-Z0-9\-_/.]{1,23}$")

# (table, column) that point at employees.id -- a later feature adds its table here, so "delete" refuses while anything is attached
REFERENCED_BY: list[tuple[str, str]] = [
    # someone with a closed pay month can only be ลาออก, never deleted (schema_v99.sql). Named here, not by app/payroll_close.py: that
    # module is only imported when the owner exports a pay form, so a fresh process would not know the table (review, 29 Nov 2026)
    ("pay_closing_lines", "employee_id"),
]


class InvalidEmployee(ValueError):
    """User-fixable problem; str() is a Thai message safe to show."""


class NotFound(Exception):
    pass


class PinRequired(Exception):
    pass


def today_th() -> date:
    return datetime.now(BANGKOK).date()


# ------------------------------------------------------------------ the second lock
def pin_configured() -> bool:
    return bool(settings.hr_pin)


def check_pin(supplied: str) -> None:
    """Raises PinRequired when a PIN is set and `supplied` is not it. With no PIN configured the section is open (to the app token)."""
    if settings.hr_pin and not hmac.compare_digest((supplied or "").encode(), settings.hr_pin.encode()):
        raise PinRequired()


# ------------------------------------------------------------------ pure rules
# The title at the start of a name, longest first (นางสาว before นาง). English ones are turned into the Thai title.
_TITLES = [(re.compile(r"^\s*นางสาว\s*"), "นางสาว"), (re.compile(r"^\s*น\.ส\.\s*"), "นางสาว"), (re.compile(r"^\s*นาง\s*"), "นาง"),
           (re.compile(r"^\s*นาย\s*"), "นาย"), (re.compile(r"^\s*(?:miss|ms)\.?\s+", re.I), "นางสาว"), (re.compile(r"^\s*mrs\.?\s*", re.I), "นาง"),
           (re.compile(r"^\s*mr\.?\s*", re.I), "นาย")]
# a title or sex written inside the name: "ตุ๊กตา ( Mrs. THU ZAR WIN )", "ปิยวรรณ (หญิง) ถิ่นช่วง"
_HINTS = [(re.compile(r"\bmiss\b|\bms\.?\s", re.I), ("นางสาว", "หญิง")), (re.compile(r"\bmrs\.?\s", re.I), ("นาง", "หญิง")),
          (re.compile(r"\bmr\.?\s", re.I), ("นาย", "ชาย")), (re.compile(r"\(\s*หญิง\s*\)"), (None, "หญิง")), (re.compile(r"\(\s*ชาย\s*\)"), (None, "ชาย"))]


def split_prefix(name: str) -> tuple[Optional[str], str, Optional[str]]:
    """(prefix, the name without it, gender) read from a full name. The prefix is None when the name starts with none; the gender is then
    taken from a hint inside the name ("(หญิง)", "Mrs.") when there is one, else None -- for the owner to fill in."""
    text = re.sub(r"\s+", " ", str(name or "")).strip()
    for pattern, prefix in _TITLES:
        m = pattern.match(text)
        if m and text[m.end():].strip():
            return prefix, text[m.end():].strip(), GENDER_OF[prefix]
    for pattern, (prefix, gender) in _HINTS:
        if pattern.search(text):
            return prefix, text, gender
    return None, text, None


# a Burmese name in brackets after the Thai one: "ชมพู่(Mr.SU SU AUNG)", "ตุ๊กตา ( Mrs. THU ZAR WIN )", "อองกู-( Mr. AUNG KO KO )".
# Owner, 11 Dec 2026: "the burmese names have mr ms mrs ... weird and inconsistent" -- the Thai name stays the name, the Burmese one goes
# to ชื่อเล่น as "Su Su Aung" (as SB-FR113 / FR114 were already entered); the Thai prefix already says นาย / นาง / นางสาว.
_EN_BRACKET = re.compile(r"^(?P<th>.*?[^\s(\-])[\s\-]*\(\s*(?:(?:mrs|miss|ms|mr)(?:\.\s*|\s+))?(?P<en>[A-Za-z][A-Za-z .'\-]*?)[\s.]*\)?\s*$", re.I)
_THAI = re.compile(r"[\u0e00-\u0e7f]")
_LATIN_ONLY = re.compile(r"^[A-Za-z][A-Za-z .'\-]*$")


def name_case(text) -> str:
    """A name in Latin letters as a name is written: "SU SU AUNG" / "yin aung" / "Win KO KO" -> "Su Su Aung" / "Yin Aung" / "Win Ko Ko".
    Anything with a Thai letter is left as it is."""
    t = re.sub(r"\s+", " ", str(text or "")).strip()
    if not t or not _LATIN_ONLY.match(t):
        return t
    return " ".join("-".join(p[:1].upper() + p[1:].lower() for p in w.split("-")) for w in t.split(" "))


def split_english(name) -> tuple[str, Optional[str]]:
    """Pure. (the Thai name, the Burmese / English name in brackets after it, title off, name-cased) -- or (the name, None) when it has no
    such bracket, or nothing Thai before it."""
    text = re.sub(r"\s+", " ", str(name or "")).strip()
    m = _EN_BRACKET.match(text)
    if not m or not _THAI.search(m.group("th")):
        return text, None
    en = name_case(m.group("en"))
    return m.group("th").strip(" -"), en or None


_LATIN = re.compile(r"[A-Za-z]")


def with_foreign_name(name, nickname=None) -> str:
    """A name as a paper writes it: a Burmese worker's own name (ชื่อเล่น in Latin letters) after the Thai one, "ชมพู่ (Su Su Aung)" --
    the same as the staff list. A Thai nickname is not added, and nothing twice."""
    name = re.sub(r"\s+", " ", str(name or "")).strip()
    nick = re.sub(r"\s+", " ", str(nickname or "")).strip()
    if not nick or not _LATIN.search(nick) or nick.lower() in name.lower():
        return name
    return f"{name} ({nick})" if name else nick


def display_name(prefix: Optional[str], full_name: str, nickname: Optional[str] = None) -> str:
    """How the name is written on a document: the title joined to the name (นายสมชาย ใจดี), a Burmese name after it (นายชมพู่ (Su Su Aung))."""
    return with_foreign_name(f"{prefix or ''}{full_name or ''}", nickname)


def _clean(text, limit: int) -> str:
    return re.sub(r"\s+", " ", str(text or "")).strip()[:limit]


def _date(value, what: str, *, today: date, allow_future_days: int = 0) -> Optional[str]:
    if value in (None, ""):
        return None
    try:
        d = date.fromisoformat(str(value)[:10])
    except ValueError:
        raise InvalidEmployee(f"{what}ไม่ถูกต้อง")
    if d.year < 1950 or d.year >= 2400:
        raise InvalidEmployee(f"{what}ไม่ถูกต้อง (ปีต้องเป็น ค.ศ. เช่น 2026)")
    if d > today + timedelta(days=allow_future_days):
        raise InvalidEmployee(f"{what}เป็นวันในอนาคต")
    return d.isoformat()


def _uuid_or_none(value) -> Optional[str]:
    if value in (None, ""):
        return None
    try:
        return str(uuid.UUID(str(value)))
    except ValueError:
        raise InvalidEmployee("รหัสไม่ถูกต้อง")


def _half_month(d: date) -> int:
    return (d.year * 12 + d.month - 1) * 2 + (1 if d.day >= 16 else 0)


def team_now(branch, position, name, on: Optional[date] = None) -> Optional[dict]:
    """Pure. A Kaeng Khoi ผลิต team's shift on `on` (default today): {"when": กลางวัน / กลางคืน, "start", "end", "until": the last day
    before the next swap}; None for a name that is not a team of this branch and position."""
    t = TEAM_SHIFTS.get((branch or "", position or ""))
    if not t or name not in t[0]:
        return None
    on = on or today_th()
    day_team = t[0][(_half_month(on) - _half_month(t[1])) % 2]
    until = date(on.year, on.month, 15) if on.day < 16 else (date(on.year + (on.month == 12), on.month % 12 + 1, 1) - timedelta(days=1))
    when, (start, end) = ("กลางวัน", TEAM_DAY) if name == day_team else ("กลางคืน", TEAM_NIGHT)
    return {"when": when, "start": start, "end": end, "until": until.isoformat()}


def shift_choices(branch, position, on: Optional[date] = None) -> dict:
    """Pure. The named shifts the form offers for this branch and position: {"named": [{name, start, end}], "teams": [{name, when, start,
    end, until}]} (both empty: the role has none -- the form offers the times in use)."""
    key = (branch or "", position or "")
    teams = TEAM_SHIFTS.get(key)
    return {"named": [{"name": n, "start": a, "end": b} for n, a, b in NAMED_SHIFTS.get(key, ())],
            "teams": [{"name": n, **team_now(branch, position, n, on)} for n in (teams[0] if teams else ())]}


def name_for_times(branch, position, start, end) -> Optional[str]:
    """Pure. The named shift these times are (08:00-20:00 of a Saraburi ผลิต = กะกลางวัน, the first one with them), else None."""
    st, en = str(start or "")[:5], str(end or "")[:5]
    return next((n for n, a, b in NAMED_SHIFTS.get((branch or "", position or ""), ()) if (a, b) == (st, en)), None)


def shift_name_of(row: dict) -> Optional[str]:
    """Pure. The name shown for someone's กะ: their team, or the named shift their times are."""
    name = row.get("shift_name")
    if name and team_now(row.get("branch"), row.get("position"), name):
        return name
    named = {n: (a, b) for n, a, b in NAMED_SHIFTS.get((row.get("branch") or "", row.get("position") or ""), ())}
    if name in named and named[name] == (str(row.get("shift_start") or "")[:5], str(row.get("shift_end") or "")[:5]):
        return name                                            # โรงซอง กะกลางวัน and กะกลางวัน share their hours
    return name_for_times(row.get("branch"), row.get("position"), row.get("shift_start"), row.get("shift_end"))


def clean_employee(data: dict, *, existing: Optional[dict] = None, others: list[dict], today: Optional[date] = None) -> dict:
    """The fields to write for an add (existing=None) or an edit (only the keys sent). `others` = every other employee (code must be unique).
    The status is not editable here -- ลาออก / กลับเข้าทำงาน have their own steps; the leaving date is (an edit only, never on an add)."""
    today = today or today_th()
    creating = existing is None
    values: dict = {}
    if creating or "code" in data:
        code = re.sub(r"\s+", "", str(data.get("code") or "")).upper()
        if not code:
            raise InvalidEmployee("ใส่รหัสพนักงานด้วย (เช่น SB-FR001)")
        if not CODE_RE.match(code):
            raise InvalidEmployee("รหัสพนักงานใช้ได้เฉพาะตัวอักษรอังกฤษ ตัวเลข และ - (เช่น SB-FR001)")
        if any(str(o.get("code") or "").upper() == code for o in others):
            raise InvalidEmployee(f"มีรหัส {code} อยู่แล้ว")
        values["code"] = code
    typed_prefix = _clean(data.get("prefix"), 10) if "prefix" in data else None
    if typed_prefix and typed_prefix not in PREFIXES:
        raise InvalidEmployee("คำนำหน้าต้องเป็น นาย / นาง / นางสาว")
    if "gender" in data and _clean(data.get("gender"), 10) not in ("", *GENDERS):
        raise InvalidEmployee("เพศต้องเป็น ชาย หรือ หญิง")
    if creating or "full_name" in data:
        name = _clean(data.get("full_name"), 120)
        if not name:
            raise InvalidEmployee("ใส่ชื่อ-สกุลด้วย")
        found, rest, hint = split_prefix(name)
        if found:                                           # a title typed into the name box moves to its own field, straight away
            name = rest
            typed_prefix = typed_prefix or found
        elif hint and not typed_prefix and not data.get("gender"):
            values["gender"] = hint
        values["full_name"] = name
    if typed_prefix:
        values["prefix"] = typed_prefix
        values["gender"] = GENDER_OF[typed_prefix]           # นาย = ชาย; นาง / นางสาว = หญิง
    elif "prefix" in data:
        values["prefix"] = None
    if not values.get("prefix") and "gender" in data:
        values["gender"] = _clean(data.get("gender"), 10) or None
    elif creating and "gender" not in values:
        values["gender"] = None
    if creating and "prefix" not in values:
        values["prefix"] = None
    if creating or "branch" in data:
        branch = _clean(data.get("branch"), 40)
        if branch not in BRANCHES:
            raise InvalidEmployee("เลือกสาขาให้ถูกต้อง")
        values["branch"] = branch
    for key, limit in (("nickname", 40), ("position", 60), ("phone", 30)):
        if creating or key in data:
            values[key] = _clean(data.get(key), limit) or None
    if values.get("nickname"):
        values["nickname"] = name_case(values["nickname"])
    if "full_name" in values:
        th, en = split_english(values["full_name"])
        nick = values["nickname"] if "nickname" in values else (existing or {}).get("nickname")
        if en and (not nick or name_case(nick).lower() == en.lower()):
            values["full_name"], values["nickname"] = th, en          # "ชมพู่(Mr.SU SU AUNG)" -> ชมพู่, ชื่อเล่น Su Su Aung
    if creating or "notes" in data:
        values["notes"] = _clean(data.get("notes"), 500) or None
    if creating or "start_date" in data:
        values["start_date"] = _date(data.get("start_date"), "วันเริ่มงาน", today=today)
    if not creating and "end_date" in data:             # วันที่ลาออก can be corrected in แก้ไข (owner, 25 Dec 2026: "there's no where for me to
        # edit that"). Only the date: the status keeps its own steps (ลาออก / กลับเข้าทำงาน). On someone still working it is the last day
        # already agreed (a year ahead is fine): the lists drop him once it has passed, and pay is untouched until ลาออก is pressed.
        values["end_date"] = _date(data.get("end_date"), "วันที่ลาออก", today=today, allow_future_days=END_AHEAD_DAYS)
    if "probation_end" in data:                         # the last day of the trial period (usually 3 months after the start); empty = not on probation
        values["probation_end"] = _date(data.get("probation_end"), "วันครบทดลองงาน", today=today, allow_future_days=800)
    if "pay_group" in data:
        group = _clean(data.get("pay_group"), 10) or "company"
        if group not in ("company", "hq"):
            raise InvalidEmployee("เลือกผู้จ่ายเงินเดือนให้ถูกต้อง")
        values["pay_group"] = group
    # สแปร์ (owner, 22 Dec 2026: "in the program as well from now use สแปร์ only no need to separate btw small vs big anymore"): a driver who
    # stands in for whoever is off. A mark beside the position -- the position itself stays (pay, the day's stand-in picker, the hours and
    # the fuel groups all go by it), so ticking it changes nobody's pay. Only a พนักงานขับรถ can carry it.
    if "spare" in data:
        values["spare"] = data.get("spare") is True
    if ("spare" in values or (existing or {}).get("spare")) and not is_driver_position(
            values["position"] if "position" in values else (existing or {}).get("position")):
        values["spare"] = False
    if values.get("spare") is False and not (existing or {}).get("spare"):
        values.pop("spare")                                 # nothing to change (and nothing to ask of a database without the column)
    if "shift_start" in data or "shift_end" in data:          # the worker's own shift time (the attendance page pairs the scans around it)
        from app import attendance                          # (attendance imports this module)
        try:
            a, b = attendance.parse_clock(data.get("shift_start")), attendance.parse_clock(data.get("shift_end"))
        except attendance.InvalidAttendance as exc:
            raise InvalidEmployee(str(exc))
        if (a is None) != (b is None):
            raise InvalidEmployee("ใส่เวลาเข้ากะและเวลาเลิกกะให้ครบทั้งสองช่อง หรือเลือก “ไม่กำหนด”")
        if a is not None and a == b:
            raise InvalidEmployee("เวลาเข้ากะและเวลาเลิกกะต้องไม่เป็นเวลาเดียวกัน")
        values["shift_start"], values["shift_end"] = attendance.clock_text(a), attendance.clock_text(b)
    if "shift_name" in data:                                   # a named กะ picked on the form ("" = ตั้งเวลาเอง / ไม่กำหนด)
        values["shift_name"] = _clean(data.get("shift_name"), 40) or None
    elif "shift_start" in values and (existing or {}).get("shift_name"):
        values["shift_name"] = None                            # times set on their own: the old name no longer holds
    final = {**(existing or {}), **values}
    if final.get("shift_name") and ({"shift_name", "position", "branch"} & values.keys()):
        br, pos, name = final.get("branch"), final.get("position"), final["shift_name"]
        named = {n: (a, b) for n, a, b in NAMED_SHIFTS.get((br or "", pos or ""), ())}
        if team_now(br, pos, name):                            # a Kaeng Khoi team: its times change every half-month, so none are kept
            values["shift_start"] = values["shift_end"] = None
        elif name in named:                                    # a named shift has its own times
            values["shift_start"], values["shift_end"] = named[name]
        elif "shift_name" in data:
            raise InvalidEmployee(f"ไม่มี “{name}” สำหรับ {pos or 'ตำแหน่งนี้'} สาขา{br or ''} — เลือกกะใหม่")
        else:                                                  # moved to a role / branch without that shift: the name goes, times stay
            values["shift_name"] = None
        final = {**final, **values}
    if ("shift_start" in values or "position" in values or "shift_name" in values) and (final.get("shift_start") or final.get("shift_name")):
        from app import attendance
        if attendance.is_free_hours(final.get("position")):   # เด็กรถ / drivers work free hours: no shift (a position change clears it)
            values["shift_start"] = values["shift_end"] = None
            if final.get("shift_name"):
                values["shift_name"] = None
            final = {**final, **values}
    if final.get("end_date") and final.get("start_date") and final["end_date"] < final["start_date"]:
        raise InvalidEmployee("วันเริ่มงานต้องไม่หลังวันที่ลาออก")
    if final.get("probation_end") and final.get("start_date") and final["probation_end"] < final["start_date"]:
        raise InvalidEmployee("วันครบทดลองงานต้องไม่ก่อนวันเริ่มงาน")
    return values


def clean_resign(data: dict, *, existing: dict, today: Optional[date] = None) -> dict:
    """ลาออก: the last day (default today; up to 60 days ahead for a notice already given) and the reason."""
    today = today or today_th()
    if existing.get("status") == "resigned":
        raise InvalidEmployee("คนนี้ลาออกไปแล้ว")
    end = _date(data.get("end_date"), "วันที่ลาออก", today=today, allow_future_days=60) or today.isoformat()
    if existing.get("start_date") and end < existing["start_date"]:
        raise InvalidEmployee("วันที่ลาออกต้องไม่ก่อนวันเริ่มงาน")
    return {"status": "resigned", "end_date": end, "end_reason": _clean(data.get("reason"), 300) or None}


def summarize(rows: list[dict]) -> dict:
    """Head count by position for the people still working (the line under the filters)."""
    live = [r for r in rows if r.get("status") != "resigned"]
    by: dict = {}
    for r in live:
        by[r.get("position") or "ยังไม่ระบุ"] = by.get(r.get("position") or "ยังไม่ระบุ", 0) + 1
    genders = {g: sum(1 for r in live if r.get("gender") == g) for g in GENDERS}
    genders["ยังไม่ระบุ"] = sum(1 for r in live if r.get("gender") not in GENDERS)
    return {"active": len(live), "resigned": len(rows) - len(live), "by_position": sorted(by.items(), key=lambda kv: (-kv[1], kv[0])), "by_gender": genders}


def present(row: dict, drivers: dict[str, dict]) -> dict:
    driver = drivers.get(row.get("driver_id") or "")
    return {"id": row["id"], "code": row["code"], "prefix": row.get("prefix") or "", "gender": row.get("gender") or "", "full_name": row["full_name"],
            "display_name": display_name(row.get("prefix"), row["full_name"]), "nickname": row.get("nickname") or "", "branch": row["branch"],
            "position": row.get("position") or "", "status": row.get("status") or "active", "start_date": row.get("start_date"),
            "end_date": row.get("end_date"), "end_reason": row.get("end_reason") or "", "phone": row.get("phone") or "",
            "driver_id": row.get("driver_id"), "driver_name": driver["name"] if driver else "", "notes": row.get("notes") or "",
            "pay_group": row.get("pay_group") or "company", "probation_end": row.get("probation_end"),
            "shift_start": str(row.get("shift_start") or "")[:5] or None, "shift_end": str(row.get("shift_end") or "")[:5] or None,
            "shift_name": shift_name_of(row), "shift_now": team_now(row.get("branch"), row.get("position"), row.get("shift_name")),
            "spare": is_spare(row)}


# ------------------------------------------------------------------ the database
_probe = {"at": 0.0, "ok": False}


def has_v21() -> bool:
    """True once schema_v21.sql has been run (probed; a yes is kept for good -- a schema file is never taken back, and the question is
    a read of the database before every answer --, a no is asked again after 30 s)."""
    now = time.time()
    if _probe["ok"] or now - _probe["at"] < 30:
        return _probe["ok"]
    try:
        supabase.select("employees", {"select": "id,prefix,gender", "limit": "1"})
        ok = True
    except supabase.SupabaseError:
        ok = False
    _probe.update(at=now, ok=ok)
    return ok


_probe129 = {"at": 0.0, "ok": False}
NEEDS_V129 = "ยังเลือกกะอาเล / กะขนมไม่ได้ — ต้องรันไฟล์ schema_v129.sql ใน Supabase ก่อน"


def has_v129() -> bool:
    """True once schema_v129.sql (employees.shift_name) has been run (probed, cached 30 s)."""
    now = time.time()
    if now - _probe129["at"] < 30:
        return _probe129["ok"]
    try:
        supabase.select("employees", {"select": "shift_name", "limit": "1"})
        ok = True
    except supabase.SupabaseError:
        ok = False
    _probe129.update(at=now, ok=ok)
    return ok


def _fit_v129(values: dict) -> dict:
    """Before schema_v129 the name of a กะ cannot be kept: a named shift is still saved by its times, a team cannot be saved."""
    if "shift_name" in values and not has_v129():
        if values["shift_name"] and values.get("shift_start") is None:
            raise InvalidEmployee(NEEDS_V129)
        values = {k: v for k, v in values.items() if k != "shift_name"}
    return values


_probe134 = {"at": 0.0, "ok": False}
NEEDS_V134 = "ยังตั้งสแปร์ไม่ได้ — ต้องรันไฟล์ schema_v134.sql ใน Supabase ก่อน"


def has_v134() -> bool:
    """True once schema_v134.sql (employees.spare) has been run (probed, cached 30 s)."""
    now = time.time()
    if now - _probe134["at"] < 30:
        return _probe134["ok"]
    try:
        supabase.select("employees", {"select": "spare", "limit": "1"})
        ok = True
    except supabase.SupabaseError:
        ok = False
    _probe134.update(at=now, ok=ok)
    return ok


def _fit_v134(values: dict) -> dict:
    """Before schema_v134 nobody can be marked สแปร์ (taking a mark off has nothing to take off)."""
    if "spare" in values and not has_v134():
        if values["spare"]:
            raise InvalidEmployee(NEEDS_V134)
        values = {k: v for k, v in values.items() if k != "spare"}
    return values


def _require() -> None:
    if not has_v21():
        raise InvalidEmployee(NEEDS_V21)


def _all() -> list[dict]:
    return supabase.select_all("employees", {"select": "*", "order": "code.asc,id.asc"})


def _drivers() -> dict[str, dict]:
    try:
        return {d["id"]: d for d in supabase.select_all("drivers", {"select": "id,name", "order": "id.asc"})}
    except supabase.SupabaseError:
        return {}


def options() -> dict:
    return {"ready": has_v21(), "branches": BRANCHES, "positions": POSITION_PRESETS, "prefixes": list(PREFIXES), "pin": pin_configured()}


def _mode(counts: dict):
    """The most common value (on a tie, the higher one)."""
    return max(counts.items(), key=lambda kv: (kv[1], kv[0]))[0] if counts else None


def form_hints_of(people: list[dict], current: dict) -> dict:
    """Pure. For the add / edit form (owner, 11 Dec 2026: "choose which shift they are ... suggest the daily rate from the position just in
    case I forget"): the shift times the people still working use, by branch and position (and by branch for a position nobody holds
    yet), and the usual daily rate by branch, position and kind (normal / probation). current = {employee id: rates.current_summary row}."""
    shifts: dict = {}
    rates_: dict = {}
    for e in people:
        if e.get("status") == "resigned":
            continue
        br, pos = e.get("branch") or "", e.get("position") or ""
        st, en = str(e.get("shift_start") or "")[:5], str(e.get("shift_end") or "")[:5]
        if st and en and st != en:
            for p in (pos, "*"):
                k = (st, en)
                shifts.setdefault(br, {}).setdefault(p, {})
                shifts[br][p][k] = shifts[br][p].get(k, 0) + 1
        c = current.get(e.get("id"))
        if c and c.get("daily_rate") and (e.get("pay_group") or "company") != "hq":
            kind = "probation" if c.get("rate_kind") == "probation" else "normal"
            box = rates_.setdefault(br, {}).setdefault(pos, {"normal": {}, "probation": {}})
            r = float(c["daily_rate"])
            box[kind][r] = box[kind].get(r, 0) + 1
    out_shifts = {br: {pos: [{"start": k[0], "end": k[1], "count": n} for k, n in sorted(cnt.items(), key=lambda kv: (-kv[1], kv[0]))[:6]]
                       for pos, cnt in by.items()} for br, by in shifts.items()}
    out_rates = {br: {pos: {"normal": _mode(b["normal"]), "probation": _mode(b["probation"]),
                            "n": sum(b["normal"].values()) + sum(b["probation"].values())} for pos, b in by.items()} for br, by in rates_.items()}
    return {"shifts": out_shifts, "rates": out_rates}


def form_hints() -> dict:
    """GET /api/employees/form-hints (behind the HR PIN, like the list: it holds pay)."""
    _require()
    from app import attendance, rates
    current = rates.current_summary(rates.all_rates(), today_th()) if rates.has_v25() else {}
    return {**form_hints_of(_all(), current), "free_positions": list(attendance.FREE_HOURS), "named": named_hints()}


def named_hints(on: Optional[date] = None) -> dict:
    """The named shifts of every branch and position that has them, for the form: {branch: {position: shift_choices}}."""
    out: dict = {}
    for br, pos in [*NAMED_SHIFTS, *TEAM_SHIFTS]:
        out.setdefault(br, {})[pos] = shift_choices(br, pos, on)
    return out


def list_employees() -> dict:
    """Everyone (resigned too -- the page filters), with the head count by position."""
    if not has_v21():
        return {"ready": False, "employees": [], "summary": summarize([]), "positions": POSITION_PRESETS, "branches": BRANCHES}
    rows = _all()
    drivers = _drivers()
    seen = list(POSITION_PRESETS)
    for r in rows:
        if r.get("position") and r["position"] not in seen:
            seen.append(r["position"])
    cards = [present(r, drivers) for r in rows]
    from app import rates                                # (rates imports this module: imported here to avoid a loop)
    today = today_th()
    current: dict = {}
    if rates.has_v25():
        current = rates.current_summary(rates.all_rates(), today)
    for c in cards:
        c.update(current.get(c["id"], {}))
        c["probation"] = rates.probation_state(c.get("probation_end"), today) if c["status"] != "resigned" else {"on": False, "days_left": None, "soon": False}
    return {"ready": True, "employees": cards, "summary": summarize(rows), "positions": seen, "branches": BRANCHES}


def _get(employee_id: str) -> dict:
    try:
        eid = str(uuid.UUID(str(employee_id)))
    except ValueError:
        raise NotFound()
    rows = supabase.select("employees", {"select": "*", "id": f"eq.{eid}", "limit": "1"})
    if not rows:
        raise NotFound()
    return rows[0]


def get_employee(employee_id: str) -> dict:
    _require()
    row = _get(employee_id)
    return {**present(row, _drivers()), "role_changes": role_changes(row["id"])}


# ---- เปลี่ยนตำแหน่ง (owner, 24 Nov 2026): promote / demote / move someone so the old position stays on record. One row of employee_role_changes per
# change (old and new position and branch, the day, why), then the employee's position / branch follow. "แก้ไข" stays for typos and keeps no history.
ROLE_KINDS = {"change": "เปลี่ยนตำแหน่ง", "promote": "เลื่อนตำแหน่ง", "demote": "ลดตำแหน่ง", "move": "ย้ายงาน"}    # new ones are all "change" (schema_v91)


def clean_role_change(data: dict, *, existing: dict, today: Optional[date] = None) -> dict:
    today = today or today_th()
    if existing.get("status") == "resigned":
        raise InvalidEmployee("คนนี้ลาออกไปแล้ว — กด “กลับเข้าทำงาน” ก่อน")
    kind = "change"                                    # no promote / demote to pick (owner: often it is neither)
    position = _clean(data.get("position"), 60) or None
    branch = _clean(data.get("branch"), 40) or existing.get("branch")
    if branch not in BRANCHES:
        raise InvalidEmployee("เลือกสาขาให้ถูกต้อง")
    if not position:
        raise InvalidEmployee("ใส่ตำแหน่งใหม่ด้วย")
    if position == (existing.get("position") or None) and branch == existing.get("branch"):
        raise InvalidEmployee("ตำแหน่งและสาขาเหมือนเดิม — ไม่มีอะไรเปลี่ยน")
    when = _date(data.get("change_date"), "วันที่มีผล", today=today, allow_future_days=60) or today.isoformat()
    if existing.get("start_date") and when < existing["start_date"]:
        raise InvalidEmployee("วันที่มีผลต้องไม่ก่อนวันเริ่มงาน")
    return {"employee_id": existing["id"], "change_date": when, "kind": kind, "from_position": existing.get("position") or None, "to_position": position,
            "from_branch": existing.get("branch"), "to_branch": branch, "reason": _clean(data.get("reason"), 300) or None}


def role_changes(employee_id: str) -> list[dict]:
    try:
        rows = supabase.select_all("employee_role_changes", {"select": "*", "employee_id": f"eq.{employee_id}", "order": "change_date.desc,id.desc"})
    except supabase.SupabaseError:
        return []                                               # schema_v90 not run yet: the page still opens
    return [{**r, "kind_text": ROLE_KINDS.get(r.get("kind"), r.get("kind") or "")} for r in rows]


def change_role(employee_id: str, data: dict) -> dict:
    _require()
    existing = _get(employee_id)
    change = clean_role_change(data, existing=existing)
    supabase.insert("employee_role_changes", [change])
    supabase.update("employees", {"id": f"eq.{existing['id']}"}, {"position": change["to_position"], "branch": change["to_branch"]})
    sync_driver(_get(existing["id"]))
    return get_employee(existing["id"])


def delete_role_change(employee_id: str, change_id: int) -> dict:
    """Takes a change off the history (recorded by mistake). The person's position is NOT put back -- fix it with แก้ไข if needed."""
    _require()
    existing = _get(employee_id)
    supabase.delete("employee_role_changes", {"id": f"eq.{int(change_id)}", "employee_id": f"eq.{existing['id']}"})
    return get_employee(existing["id"])


# ---- the driver record: ONE place to edit. A พนักงานขับรถ is also a row of `drivers` (who drives which truck, who to call); that row is made and
# kept up to date from the employee here, never edited on its own (the drivers tab only reads it), so the two cannot drift apart.
def is_driver_position(position) -> bool:
    return str(position or "").startswith(DRIVER_POSITION)


def is_spare(row: dict) -> bool:
    """สแปร์: marked so, and still a พนักงานขับรถ (a mark left on someone moved to another job says nothing)."""
    return bool(row.get("spare")) and is_driver_position(row.get("position"))


def driver_fields(row: dict) -> dict:
    fields = {"name": row["full_name"], "phone": row.get("phone"), "branch": row.get("branch"), "notes": row.get("notes"), "active": row.get("status") != "resigned"}
    if fleet.has_v7():                                          # the nickname column of `drivers` comes with schema_v7
        fields["nickname"] = row.get("nickname")
    return fields


def sync_driver(row: dict) -> Optional[str]:
    """Make / update the driver record of this employee (a driver position, or already linked). Returns its id. A resigned employee's driver
    record is switched off and their trucks lose their main driver, as when a driver stops driving."""
    if not fleet.has_v6() or not (is_driver_position(row.get("position")) or row.get("driver_id")):
        return row.get("driver_id")
    fields = driver_fields(row)
    did = row.get("driver_id")
    if did:
        supabase.update("drivers", {"id": f"eq.{did}"}, fields)
        if not fields["active"]:
            supabase.update("vehicles", {"main_driver_id": f"eq.{did}"}, {"main_driver_id": None})
    else:
        did = supabase.insert("drivers", [fields])[0]["id"]
        supabase.update("employees", {"id": f"eq.{row['id']}"}, {"driver_id": did})
    fleet._changed()
    return did


def create_employee(data: dict) -> dict:
    _require()
    values = _fit_v134(_fit_v129(clean_employee(data, others=_all())))
    row = supabase.insert("employees", [values])[0]
    sync_driver(row)
    return present(_get(row["id"]), _drivers())


def edit_employee(employee_id: str, data: dict) -> dict:
    _require()
    existing = _get(employee_id)
    values = _fit_v134(_fit_v129(clean_employee(data, existing=existing, others=[o for o in _all() if o["id"] != existing["id"]])))
    if values:
        supabase.update("employees", {"id": f"eq.{existing['id']}"}, values)
    row = _get(existing["id"])
    sync_driver(row)
    return present(_get(existing["id"]), _drivers())


def resign(employee_id: str, data: dict) -> dict:
    _require()
    existing = _get(employee_id)
    supabase.update("employees", {"id": f"eq.{existing['id']}"}, clean_resign(data, existing=existing))
    sync_driver(_get(existing["id"]))
    return present(_get(existing["id"]), _drivers())


def reinstate(employee_id: str) -> dict:
    """Back to work: active again, the leaving date and reason cleared (the history stays with the person)."""
    _require()
    existing = _get(employee_id)
    if existing.get("status") != "resigned":
        raise InvalidEmployee("คนนี้ยังทำงานอยู่")
    supabase.update("employees", {"id": f"eq.{existing['id']}"}, {"status": "active", "end_date": None, "end_reason": None})
    sync_driver(_get(existing["id"]))
    return present(_get(existing["id"]), _drivers())


def attached(employee_id: str) -> int:
    """How many loans / letters / ... point at this employee."""
    total = 0
    for table, column in REFERENCED_BY:
        try:
            # the column itself, not "id": a table keyed otherwise (pay_closing_lines: month + employee_id) has no id to select
            total += len(supabase.select(table, {"select": column, column: f"eq.{employee_id}", "limit": "1"}))
        except supabase.SupabaseError:                  # that feature's table is not in this database yet
            continue
    return total


def delete_employee(employee_id: str) -> None:
    """Only for a row added by mistake: refuses once anything is attached (use ลาออก then)."""
    _require()
    existing = _get(employee_id)
    if attached(existing["id"]):
        raise InvalidEmployee("ลบไม่ได้ — มีเงินกู้หรือเอกสารของคนนี้อยู่ ให้กด “ลาออก” แทน (ประวัติยังอยู่ครบ)")
    did = existing.get("driver_id")
    if did:
        trucks = supabase.select("vehicles", {"select": "vehicle_number", "main_driver_id": f"eq.{did}"})
        if trucks:
            raise InvalidEmployee("ลบไม่ได้ — เป็นคนขับหลักของรถ #" + ", #".join(str(t.get("vehicle_number") or "?") for t in trucks) + " (เปลี่ยนคนขับหลักก่อน หรือกด “ลาออก”)")
    supabase.delete("employees", {"id": f"eq.{existing['id']}"})
    if did:
        supabase.delete("drivers", {"id": f"eq.{did}"})                 # the driver record made for this employee goes with them
        fleet._changed()
