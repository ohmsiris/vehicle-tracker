"""
Machinery: the machines (the numbered ice machines and the brine-pond machines), an index of what is on
them (motors, pumps, belts, bearings, breakers, contactors ... with their specs), and a log of maintenance
reports (what was repaired / replaced / checked, when, by whom, what it cost).

Everything that decides whether a change is allowed is a pure function (clean_machine / clean_part /
clean_event) so it is unit-tested; the database calls are thin. Until schema_v9.sql has been run the
reads return empty lists and every write says what is missing (has_v9()).
"""
import re
import time
import uuid
from datetime import date
from typing import Optional

from app import supabase

KINDS = ["เครื่อง", "บ่อซอง"]
TUBE_TYPES = ["หลอดใหญ่", "หลอดเหลี่ยม", "หลอดเล็ก"]
EVENT_KINDS = ["ซ่อม", "เปลี่ยนอะไหล่", "ตรวจเช็ค", "ทำความสะอาด", "หล่อลื่น / จาระบี", "อื่นๆ"]
PART_STATUSES = ["Good", "New", "Adjust", "?"]
# How a machine sheds its heat. The system picture on a machine's page has a cooling tower, so it is drawn only where there is one
# (owner, 31 Dec 2026: "leave kk bc its evaporative condenser").
CONDENSERS = ["คูลลิ่งทาวเวอร์", "Evaporative"]
NEEDS_V9 = "ต้องรัน schema_v9.sql ใน Supabase ก่อน จึงจะใช้ระบบเครื่องจักรได้"
MAX_LIMIT = 500


class InvalidMachinery(ValueError):
    """User-fixable problem; str() is a Thai message safe to show."""


class NotFound(Exception):
    pass


_probe = {"at": 0.0, "ok": False}


def has_v9() -> bool:
    """True once schema_v9.sql has been run (probed, cached 30 s)."""
    now = time.time()
    if now - _probe["at"] < 30:
        return _probe["ok"]
    try:
        for table in ("machines", "machine_parts", "machine_events"):
            supabase.select(table, {"select": "id", "limit": "1"})
        ok = True
    except supabase.SupabaseError:
        ok = False
    _probe.update(at=now, ok=ok)
    return ok


_probe33 = {"at": 0.0, "ok": False}
NEEDS_V33 = "ต้องรัน schema_v33.sql ใน Supabase ก่อน จึงจะใช้แผนซ่อมบำรุงเครื่องจักรได้"


def has_v33() -> bool:
    """True once schema_v33.sql has been run (probed, cached 30 s)."""
    now = time.time()
    if now - _probe33["at"] < 30:
        return _probe33["ok"]
    try:
        supabase.select("machine_readings", {"select": "id", "limit": "1"})
        supabase.select("machine_events", {"select": "job_key", "limit": "1"})
        ok = True
    except supabase.SupabaseError:
        ok = False
    _probe33.update(at=now, ok=ok)
    return ok


_probe155 = {"at": 0.0, "ok": False}
NEEDS_V155 = "ต้องรัน schema_v155.sql ใน Supabase ก่อน จึงจะบันทึก kW / แรงดัน / รอบ / cos φ ของมอเตอร์ได้"
V155_COLUMNS = ("motor_kw", "motor_volts", "motor_rpm", "motor_pf")


def has_v155() -> bool:
    """True once schema_v155.sql has been run: the nameplate columns of a motor (probed, cached 30 s)."""
    now = time.time()
    if now - _probe155["at"] < 30:
        return _probe155["ok"]
    try:
        supabase.select("machine_parts", {"select": "motor_kw", "limit": "1"})
        ok = True
    except supabase.SupabaseError:
        ok = False
    _probe155.update(at=now, ok=ok)
    return ok


def without_v155(values: dict, *, ready: bool) -> dict:
    """Until schema_v155.sql has been run the form still sends the nameplate boxes: empty ones are dropped, a filled one says what is missing."""
    if ready:
        return values
    if any(values.get(k) not in (None, "") for k in V155_COLUMNS):
        raise InvalidMachinery(NEEDS_V155)
    return {k: v for k, v in values.items() if k not in V155_COLUMNS}


_probe156 = {"at": 0.0, "ok": False}
NEEDS_V156 = "ต้องรัน schema_v156.sql ใน Supabase ก่อน จึงจะบันทึกสเปคฟรีซเซอร์และชนิดคอนเดนเซอร์ได้"
# The freezer's spec, on the machine's own row (owner, 31 Dec 2026: "I need the freezer spec as well"). A tube machine has one freezer.
FREEZER_TEXT = {"freezer_make": 60, "freezer_tube_size": 40, "freezer_tube_length": 40, "freezer_tube_material": 40}
FREEZER_COLUMNS = (*FREEZER_TEXT, "freezer_year", "freezer_tubes", "freezer_plugged", "condenser")


def has_v156() -> bool:
    """True once schema_v156.sql has been run: the freezer spec columns of a machine (probed, cached 30 s)."""
    now = time.time()
    if now - _probe156["at"] < 30:
        return _probe156["ok"]
    try:
        supabase.select("machines", {"select": "freezer_tubes", "limit": "1"})
        ok = True
    except supabase.SupabaseError:
        ok = False
    _probe156.update(at=now, ok=ok)
    return ok


def without_v156(values: dict, *, ready: bool) -> dict:
    """Until schema_v156.sql has been run: empty freezer boxes are dropped, a filled one says what is missing."""
    if ready:
        return values
    if any(values.get(k) not in (None, "") for k in FREEZER_COLUMNS):
        raise InvalidMachinery(NEEDS_V156)
    return {k: v for k, v in values.items() if k not in FREEZER_COLUMNS}


# ------------------------------------------------------------------ helpers
def _clean(value, limit: int) -> str:
    return re.sub(r"\s+", " ", str(value if value is not None else "")).strip()[:limit]


def _clean_lines(value, limit: int) -> str:
    """Like _clean but keeps line breaks (a contactor cell may list three parts, one per line)."""
    lines = [re.sub(r"[ \t]+", " ", ln).strip() for ln in str(value if value is not None else "").splitlines()]
    return "\n".join(ln for ln in lines if ln)[:limit]


def _number(value, what: str, *, maximum: float = 1e9) -> Optional[float]:
    if value in (None, ""):
        return None
    try:
        n = float(str(value).replace(",", ""))
    except ValueError:
        raise InvalidMachinery(f"{what}ต้องเป็นตัวเลข")
    if n < 0 or n > maximum:
        raise InvalidMachinery(f"{what}ไม่ถูกต้อง")
    return int(n) if n == int(n) else n


def _uuid_or_none(value) -> Optional[str]:
    if value in (None, ""):
        return None
    try:
        return str(uuid.UUID(str(value)))
    except ValueError:
        raise InvalidMachinery("รหัสไม่ถูกต้อง")


def _squash(text) -> str:
    return re.sub(r"[\s\-_.]", "", str(text or "")).lower()


def machine_name(m: dict) -> str:
    """"เครื่อง 1", or for the brine-pond machines (which have no number) "เครื่องบ่อซอง Sabroe 30 ตัน"."""
    if m.get("kind") == "บ่อซอง":
        cap = m.get("capacity_tons")
        return " ".join(p for p in ("เครื่องบ่อซอง", m.get("make") or "", f"{cap:g} ตัน" if isinstance(cap, (int, float)) else "") if p)
    return f"เครื่อง {m['number']}" if m.get("number") else "เครื่อง"


# --------------------------------------------------------------- pure rules
def _whole(value, what: str, *, minimum: int, maximum: int) -> Optional[int]:
    n = _number(value, what, maximum=maximum)
    if n is None:
        return None
    if n != int(n) or n < minimum:
        raise InvalidMachinery(f"{what}ไม่ถูกต้อง")
    return int(n)


def _clean_freezer(data: dict, *, today: Optional[date] = None) -> dict:
    """The freezer boxes that were sent (an emptied box = not known). A year typed in the Buddhist era is kept as the common year."""
    out: dict = {}
    for key, limit in FREEZER_TEXT.items():
        if key in data:
            out[key] = _clean(data.get(key), limit) or None
    if "freezer_tubes" in data:
        out["freezer_tubes"] = _whole(data.get("freezer_tubes"), "จำนวนหลอดทั้งหมด", minimum=1, maximum=20000)
    if "freezer_plugged" in data:
        out["freezer_plugged"] = _whole(data.get("freezer_plugged"), "จำนวนหลอดที่อุดแล้ว", minimum=0, maximum=20000)
    if "freezer_year" in data:
        year = _whole(data.get("freezer_year"), "ปีที่ติดตั้ง", minimum=1, maximum=3000)
        if year is not None:
            year = year - 543 if year >= 2400 else year
            if not 1950 <= year <= (today or date.today()).year:
                raise InvalidMachinery("ปีที่ติดตั้งไม่ถูกต้อง")
        out["freezer_year"] = year
    return out


def clean_machine(data: dict, *, existing: Optional[dict] = None, others: list[dict], today: Optional[date] = None) -> dict:
    creating = existing is None
    values: dict = {}

    def given(k):
        return k in data

    if creating or given("branch"):
        branch = _clean(data.get("branch"), 40)
        if not branch:
            raise InvalidMachinery("เลือกสาขาด้วย")
        values["branch"] = branch
    if creating or given("kind"):
        kind = _clean(data.get("kind"), 20) or "เครื่อง"
        if kind not in KINDS:
            raise InvalidMachinery(f"ประเภทเครื่องต้องเป็น {' หรือ '.join(KINDS)}")
        values["kind"] = kind
    if creating or given("number"):
        number = _number(data.get("number"), "เลขเครื่อง", maximum=999)
        values["number"] = int(number) if number else None
    for key in ("tube_type", "make", "model"):
        if creating or given(key):
            values[key] = _clean(data.get(key), 40) or None
    if creating or given("capacity_tons"):
        values["capacity_tons"] = _number(data.get("capacity_tons"), "ขนาด (ตัน)", maximum=10000)
    if creating or given("notes"):
        values["notes"] = _clean(data.get("notes"), 300) or None
    if given("active"):
        values["active"] = bool(data["active"])
    if given("hours_per_day"):
        values["hours_per_day"] = _number(data.get("hours_per_day"), "ชั่วโมงเดินเครื่องต่อวัน", maximum=24)
    if given("days_per_week"):
        days = _number(data.get("days_per_week"), "วันเดินเครื่องต่อสัปดาห์", maximum=7)
        if days is not None and days < 1:
            raise InvalidMachinery("วันเดินเครื่องต่อสัปดาห์ต้องอย่างน้อย 1 วัน")
        values["days_per_week"] = days
    if given("never_overhauled"):
        values["never_overhauled"] = bool(data["never_overhauled"])
        if values["never_overhauled"] and existing and existing.get("overhaul_plan"):
            values["overhaul_plan"] = None            # "never overhauled" and "overhauled, date unknown: in N oil changes" cannot both stand
    values.update(_clean_freezer(data, today=today))
    if given("condenser"):
        condenser = _clean(data.get("condenser"), 40) or None
        if condenser and condenser not in CONDENSERS:
            raise InvalidMachinery(f"คอนเดนเซอร์ต้องเป็น {' หรือ '.join(CONDENSERS)}")
        values["condenser"] = condenser

    final = {**(existing or {}), **values}
    if final.get("freezer_tubes") and (final.get("freezer_plugged") or 0) > final["freezer_tubes"]:
        raise InvalidMachinery("หลอดที่อุดแล้วมากกว่าจำนวนหลอดทั้งหมดไม่ได้")
    if final.get("kind", "เครื่อง") == "เครื่อง" and not final.get("number"):
        raise InvalidMachinery("เครื่องที่มีเลขต้องใส่เลขเครื่อง (เครื่องบ่อซองไม่ต้องมีเลข)")
    if final.get("number") and final.get("active", True):
        for o in others:
            if o.get("active", True) and o.get("branch") == final.get("branch") and o.get("kind") == final.get("kind") and o.get("number") == final["number"]:
                raise InvalidMachinery(f"{machine_name(final)} ของสาขา{final.get('branch')} มีอยู่แล้ว")
    # the name follows the details unless somebody gave it a name of their own
    if given("name") and _clean(data.get("name"), 80):
        values["name"] = _clean(data["name"], 80)
    elif creating or (existing and existing.get("name") == machine_name(existing)):
        if creating or machine_name(final) != existing.get("name"):
            values["name"] = machine_name(final)
    return values


PART_TEXT = {"equipment": 80, "part": 60, "spec": 200, "unit": 20, "bearing_bore": 20, "delta_a": 30, "star_a": 30, "link": 400,
             "desired_a": 30, "notes": 300, "motor_volts": 30}
# a motor's nameplate numbers (schema_v155): key -> (what it is called in a message, the most it can be)
PART_NUMBERS = {"motor_kw": ("กำลัง (kW)", 10000), "motor_rpm": ("รอบ (rpm)", 100000), "motor_pf": ("cos φ", 1)}
PART_LINES = {"breaker": 300, "contactor": 300, "overload": 300, "current_contactor": 300, "current_overload": 300}


def clean_part(data: dict, *, existing: Optional[dict] = None, machine_ids: set) -> dict:
    creating = existing is None
    values: dict = {}
    if creating or "location" in data:
        location = _clean(data.get("location"), 60)
        if not location:
            raise InvalidMachinery("ใส่สถานที่ / เครื่องด้วย")
        values["location"] = location
    for key, limit in PART_TEXT.items():
        if creating or key in data:
            values[key] = _clean(data.get(key), limit) or None
    for key, limit in PART_LINES.items():
        if creating or key in data:
            values[key] = _clean_lines(data.get(key), limit) or None
    if creating or "qty" in data:
        values["qty"] = _number(data.get("qty"), "จำนวน", maximum=100000)
    if creating or "motor_hp" in data:
        values["motor_hp"] = _number(data.get("motor_hp"), "แรงม้า", maximum=10000)
    for key, (what, most) in PART_NUMBERS.items():
        if creating or key in data:
            values[key] = _number(data.get(key), what, maximum=most)
    if "status" in data:
        status = _clean(data.get("status"), 20)
        if status and status not in PART_STATUSES:
            raise InvalidMachinery(f"สถานะต้องเป็น {', '.join(PART_STATUSES)}")
        values["status"] = status or None
    if "machine_id" in data:
        mid = _uuid_or_none(data.get("machine_id"))
        if mid is not None and mid not in machine_ids:
            raise InvalidMachinery("ไม่พบเครื่องที่เลือก")
        values["machine_id"] = mid
    if "sort_order" in data:
        values["sort_order"] = int(_number(data.get("sort_order"), "ลำดับ", maximum=100000) or 0)
    if "shared_machine_ids" in data:
        shared = []
        for raw in data.get("shared_machine_ids") or []:
            sid = _uuid_or_none(raw)
            if sid is None or sid in shared:
                continue
            if sid not in machine_ids:
                raise InvalidMachinery("ไม่พบเครื่องที่เลือกใช้ร่วม")
            shared.append(sid)
        values["shared_machine_ids"] = shared
    final = {**(existing or {}), **values}
    if "shared_machine_ids" in values and final.get("machine_id"):
        values["shared_machine_ids"] = [s for s in shared if s != final["machine_id"]]       # a part is never "shared with" its own machine
    if not any(final.get(k) for k in ("equipment", "part", "spec")):
        raise InvalidMachinery("ใส่อย่างน้อยอุปกรณ์ ชิ้นส่วน หรือสเปค")
    return values


EVENT_TEXT = {"area": 80, "equipment": 120, "reason": 500, "brand": 100, "model": 100, "serial_number": 100, "vendor": 100,
              "vendor_contact": 200, "performed_by": 100, "notes": 500}


def clean_event(data: dict, *, existing: Optional[dict] = None, machines: dict[str, dict], today: Optional[date] = None) -> dict:
    """`machines` = id -> machine row. The branch follows the machine when one is chosen."""
    creating = existing is None
    today = today or date.today()
    values: dict = {}
    if "machine_id" in data:
        mid = _uuid_or_none(data.get("machine_id"))
        if mid is not None and mid not in machines:
            raise InvalidMachinery("ไม่พบเครื่องที่เลือก")
        values["machine_id"] = mid
    if creating or "event_date" in data:
        raw = _clean(data.get("event_date"), 20)
        if not raw:
            raise InvalidMachinery("ใส่วันที่ทำด้วย")
        try:
            d = date.fromisoformat(raw)
        except ValueError:
            raise InvalidMachinery("วันที่ไม่ถูกต้อง")
        if d.year >= 2400:
            raise InvalidMachinery(f"วันที่: ปี {d.year} ดูเหมือนเป็น พ.ศ. แต่ช่องนี้ต้องเป็น ค.ศ. (ปี {d.year - 543})")
        if d > today:
            raise InvalidMachinery("วันที่เป็นวันในอนาคต")
        values["event_date"] = d.isoformat()
    if creating or "kind" in data:
        kind = _clean(data.get("kind"), 30) or EVENT_KINDS[0]
        if kind not in EVENT_KINDS:
            raise InvalidMachinery(f"ประเภทงานต้องเป็น {', '.join(EVENT_KINDS)}")
        values["kind"] = kind
    if creating or "summary" in data:
        summary = _clean(data.get("summary"), 500)
        if not summary:
            raise InvalidMachinery("ใส่ว่าทำอะไรด้วย")
        values["summary"] = summary
    for key, limit in EVENT_TEXT.items():
        if creating or key in data:
            values[key] = _clean(data.get(key), limit) or None
    if creating or "cost" in data:
        cost = _number(data.get("cost"), "ค่าใช้จ่าย", maximum=1e8)
        values["cost"] = cost
    if "part_id" in data:
        values["part_id"] = _uuid_or_none(data.get("part_id"))
    if "job_key" in data:
        values["job_key"] = _clean(data.get("job_key"), 40) or None
    if "hours_at" in data:
        values["hours_at"] = _number(data.get("hours_at"), "ชั่วโมงที่มิเตอร์", maximum=1e7)
    # branch: the machine's when there is one, else what was sent
    final = {**(existing or {}), **values}
    machine = machines.get(final.get("machine_id") or "")
    if machine:
        values["branch"] = machine["branch"]
    elif creating or "branch" in data:
        branch = _clean(data.get("branch"), 40)
        if not branch:
            raise InvalidMachinery("เลือกเครื่อง หรือเลือกสาขา")
        values["branch"] = branch
    return values


def _hay(row: dict, keys) -> str:
    return _squash("|".join(str(row.get(k) or "") for k in keys))


def filter_parts(parts: list[dict], machines: dict[str, dict], *, q: str = "", machine_id: str = "", location: str = "", part: str = "") -> list[dict]:
    """The parts index filtered the way the page asks. Words in `q` must ALL appear somewhere in a row
    (including its machine's name), spaces and dashes ignored."""
    tokens = [t for t in (_squash(w) for w in str(q or "").split()) if t]
    out = []
    for p in parts:
        if machine_id and p.get("machine_id") != machine_id and machine_id not in (p.get("shared_machine_ids") or []):
            continue
        if location and p.get("location") != location:
            continue
        if part and p.get("part") != part:
            continue
        if tokens:
            hay = _hay(p, ("location", "equipment", "part", "spec", "unit", "breaker", "contactor", "overload", "status", "notes", "link")) \
                + _squash((machines.get(p.get("machine_id") or "") or {}).get("name"))
            if not all(t in hay for t in tokens):
                continue
        out.append(p)
    return out


def filter_events(events: list[dict], machines: dict[str, dict], *, q: str = "", machine_id: str = "", area: str = "", kind: str = "", branch: str = "",
                  date_from: str = "", date_to: str = "") -> list[dict]:
    tokens = [t for t in (_squash(w) for w in str(q or "").split()) if t]
    out = []
    for e in events:
        if machine_id and e.get("machine_id") != machine_id:
            continue
        if area and (e.get("area") or "") != area:
            continue
        if kind and e.get("kind") != kind:
            continue
        if branch and e.get("branch") != branch:
            continue
        if date_from and e["event_date"] < date_from:
            continue
        if date_to and e["event_date"] > date_to:
            continue
        if tokens:
            hay = _hay(e, ("area", "equipment", "kind", "summary", "reason", "brand", "model", "serial_number", "vendor", "performed_by", "notes")) \
                + _squash((machines.get(e.get("machine_id") or "") or {}).get("name"))
            if not all(t in hay for t in tokens):
                continue
        out.append(e)
    return out


# ---- a service visit: the planned jobs done on one machine on one day, read as ONE event (owner, 29 Dec 2026: "prefer an event over
# line item ... Make it more like car maintenance"). Each job stays its own row (the plan counts from them), so nothing recorded before
# is changed: rows of the same machine and day simply read, and are edited, together. A repair with a bill keeps its own entry.
_LEGACY_COST_NOTE = re.compile(r"\s*(?:·\s*)?ค่าใช้จ่ายรวมทุกงานที่ทำวันนี้ \(\d+ งาน\)")


def is_planned(e: dict) -> bool:
    return bool(e.get("job_key") and e.get("machine_id") and not e.get("purchase_bill_id"))


def visit_of(rows: list[dict]) -> dict:
    """One visit from its job rows. The meter figure is the one typed last; the cost is the rows' sum; who and the notes are each said once."""
    rows = sorted(rows, key=lambda e: (e.get("created_at") or "", str(e.get("id"))))
    first = rows[0]

    def once(key, clean=lambda v: v):
        out = []
        for r in rows:
            v = clean(str(r.get(key) or "")).strip()
            if v and v not in out:
                out.append(v)
        return out
    hours = [float(r["hours_at"]) for r in rows if r.get("hours_at") is not None]
    costs = [float(r["cost"]) for r in rows if r.get("cost") is not None]
    who = once("performed_by")
    return {**first, "visit": True, "ids": [r["id"] for r in rows], "job_keys": [r["job_key"] for r in rows],
            "jobs": [{"id": r["id"], "job_key": r["job_key"], "summary": r.get("summary"), "kind": r.get("kind")} for r in rows],
            "summary": " · ".join(once("summary")), "hours_at": hours[-1] if hours else None, "hours_mixed": len(set(hours)) > 1 or 0 < len(hours) < len(rows),
            "performed_by": who[0] if who else None, "performed_by_all": who, "cost": round(sum(costs), 2) if costs else None,
            "notes": " · ".join(once("notes", lambda v: _LEGACY_COST_NOTE.sub("", v))) or None}


def group_visits(events: list[dict]) -> list[dict]:
    """The list as it is shown: every machine-and-day's planned jobs as one visit, where its first row stood; everything else as it is."""
    groups: dict[tuple, list[dict]] = {}
    for e in events:
        if is_planned(e):
            groups.setdefault((e["machine_id"], str(e["event_date"])[:10]), []).append(e)
    out, done = [], set()
    for e in events:
        if not is_planned(e):
            out.append(e)
            continue
        key = (e["machine_id"], str(e["event_date"])[:10])
        if key not in done:
            done.add(key)
            out.append(visit_of(groups[key]))
    return out


# The sizes motors are sold in (kW, IEC). Owner, 31 Dec 2026: a motor's power is shown in kW straight away, horsepower taken to the nearest size.
STANDARD_KW = (0.37, 0.55, 0.75, 1.1, 1.5, 2.2, 3, 4, 5.5, 7.5, 11, 15, 18.5, 22, 30, 37, 45, 55, 75, 90, 110, 132, 160, 200, 250, 315, 355, 400, 450, 500)


def kw_from_hp(hp) -> Optional[float]:
    """220 hp -> 160 (kW): the horsepower in kW, taken to the nearest size motors are sold in. None when there is no horsepower."""
    try:
        kw = float(hp) * 0.7457
    except (TypeError, ValueError):
        return None
    if kw <= 0:
        return None
    return min(STANDARD_KW, key=lambda size: abs(size - kw))


def is_compressor_motor(part: dict) -> bool:
    """The motor that drives a machine's compressor: the row typed as คอมม์ (or คอมเพรสเซอร์) · มอเตอร์."""
    return _squash(part.get("part")) == _squash("มอเตอร์") and _squash(part.get("equipment")).startswith(_squash("คอม"))


def compressor_motors(machines: list[dict], parts: list[dict]) -> list[dict]:
    """The nameplates of the big motors (owner, 31 Dec 2026; shown as a card on each machine's page): a row for every machine in use, in the machines' order -- its
    compressor motor, or nothing yet (part None) -- then the compressor motors tied to no machine. kw = the nameplate's, else from the hp."""
    motors = [p for p in parts if is_compressor_motor(p)]
    live = [m for m in machines if m.get("active", True)]
    known = {m["id"] for m in machines}

    def row(machine: Optional[dict], part: Optional[dict]) -> dict:
        kw = (part or {}).get("motor_kw")
        return {"machine_id": machine["id"] if machine else None, "branch": machine.get("branch") if machine else None, "part": part,
                "kw": float(kw) if kw not in (None, "") else kw_from_hp((part or {}).get("motor_hp"))}
    out = []
    for m in live:
        own = [p for p in motors if p.get("machine_id") == m["id"]]
        out.extend(row(m, p) for p in own or [None])
    out.extend(row(None, p) for p in motors if p.get("machine_id") not in known)
    return out


def facet_counts(values) -> list[dict]:
    c: dict[str, int] = {}
    for v in values:
        if v:
            c[v] = c.get(v, 0) + 1
    return [{"value": k, "count": n} for k, n in sorted(c.items(), key=lambda kv: (-kv[1], kv[0]))]


# ---------------------------------------------------------------- database
def _require() -> None:
    if not has_v9():
        raise InvalidMachinery(NEEDS_V9)


V33_COLUMNS = ("hours_per_day", "days_per_week", "never_overhauled", "shared_machine_ids", "job_key", "hours_at")


def _require_v33_for(values: dict) -> None:
    """The columns added by schema_v33.sql may only be written once it has been run."""
    if any(k in values for k in V33_COLUMNS) and not has_v33():
        raise InvalidMachinery(NEEDS_V33)


def _machines(include_inactive: bool = True) -> list[dict]:
    params = {"select": "*", "order": "branch.asc,kind.asc,number.asc,id.asc"}
    if not include_inactive:
        params["active"] = "eq.true"
    return supabase.select_all("machines", params)


def options() -> dict:
    return {"kinds": KINDS, "tube_types": TUBE_TYPES, "event_kinds": EVENT_KINDS, "part_statuses": PART_STATUSES, "condensers": CONDENSERS}


def list_machines(include_inactive: bool = False) -> list[dict]:
    if not has_v9():
        return []
    rows = _machines(include_inactive)
    parts = supabase.select_all("machine_parts", {"select": "machine_id", "order": "id.asc"})
    events = supabase.select_all("machine_events", {"select": "machine_id,event_date", "order": "id.asc"})
    n_parts: dict[str, int] = {}
    for p in parts:
        if p.get("machine_id"):
            n_parts[p["machine_id"]] = n_parts.get(p["machine_id"], 0) + 1
    n_events: dict[str, int] = {}
    last: dict[str, str] = {}
    for e in events:
        mid = e.get("machine_id")
        if mid:
            n_events[mid] = n_events.get(mid, 0) + 1
            last[mid] = max(last.get(mid, ""), e["event_date"])
    return [{**m, "part_count": n_parts.get(m["id"], 0), "event_count": n_events.get(m["id"], 0), "last_event_date": last.get(m["id"])} for m in rows]


def get_machine(machine_id: str) -> dict:
    mid = _uuid_or_none(machine_id)
    rows = supabase.select("machines", {"select": "*", "id": f"eq.{mid}", "limit": "1"}) if has_v9() else []
    if not rows:
        raise NotFound()
    return rows[0]


def create_machine(data: dict) -> dict:
    _require()
    values = without_v156(clean_machine(data, others=_machines()), ready=has_v156())
    _require_v33_for(values)
    return {"machine_id": supabase.insert("machines", [values])[0]["id"]}


def edit_machine(machine_id: str, data: dict) -> dict:
    _require()
    mid = _uuid_or_none(machine_id)
    all_ = _machines()
    existing = next((m for m in all_ if m["id"] == mid), None)
    if existing is None:
        raise NotFound()
    values = without_v156(clean_machine(data, existing=existing, others=[m for m in all_ if m["id"] != mid]), ready=has_v156())
    _require_v33_for(values)
    if values:
        supabase.update("machines", {"id": f"eq.{mid}"}, values)
    return {"ok": True}


def list_parts(*, q: str = "", machine_id: str = "", location: str = "", part: str = "", limit: int = 200, offset: int = 0) -> dict:
    if not has_v9():
        return {"total": 0, "rows": [], "facets": {"locations": [], "parts": []}}
    machines = {m["id"]: m for m in _machines()}
    parts = supabase.select_all("machine_parts", {"select": "*", "order": "sort_order.asc,location.asc,equipment.asc,id.asc"})
    hits = filter_parts(parts, machines, q=q, machine_id=machine_id, location=location, part=part)
    limit = max(1, min(int(limit), MAX_LIMIT))
    return {"total": len(hits), "rows": hits[max(0, int(offset)):max(0, int(offset)) + limit],
            "facets": {"locations": facet_counts(p["location"] for p in parts), "parts": facet_counts(p.get("part") for p in parts)}}


def list_compressor_motors() -> dict:
    """Every machine's compressor motor nameplate; a machine's page shows its own as a card."""
    if not has_v9():
        return {"rows": []}
    parts = supabase.select_all("machine_parts", {"select": "*", "order": "sort_order.asc,location.asc,equipment.asc,id.asc"})
    return {"rows": compressor_motors(_machines(), parts)}


def _machine_ids() -> set:
    return {m["id"] for m in _machines()}


def create_part(data: dict) -> dict:
    _require()
    values = without_v155(clean_part(data, machine_ids=_machine_ids()), ready=has_v155())
    _require_v33_for(values)
    return {"part_id": supabase.insert("machine_parts", [values])[0]["id"]}


def _get_part(part_id: str) -> dict:
    pid = _uuid_or_none(part_id)
    rows = supabase.select("machine_parts", {"select": "*", "id": f"eq.{pid}", "limit": "1"})
    if not rows:
        raise NotFound()
    return rows[0]


def edit_part(part_id: str, data: dict) -> dict:
    _require()
    existing = _get_part(part_id)
    values = without_v155(clean_part(data, existing=existing, machine_ids=_machine_ids()), ready=has_v155())
    _require_v33_for(values)
    if values:
        supabase.update("machine_parts", {"id": f"eq.{existing['id']}"}, values)
    return {"ok": True}


def delete_part(part_id: str) -> dict:
    _require()
    existing = _get_part(part_id)
    supabase.delete("machine_parts", {"id": f"eq.{existing['id']}"})
    return {"ok": True}


def list_events(*, q: str = "", machine_id: str = "", area: str = "", kind: str = "", branch: str = "", date_from: str = "", date_to: str = "",
                limit: int = 50, offset: int = 0) -> dict:
    if not has_v9():
        return {"total": 0, "rows": [], "stats": {"total_cost": 0, "count": 0}}
    machines = {m["id"]: m for m in _machines()}
    events = supabase.select_all("machine_events", {"select": "*", "order": "event_date.desc,created_at.desc,id.asc"})
    hits = filter_events(events, machines, q=q, machine_id=machine_id, area=area, kind=kind, branch=branch, date_from=date_from, date_to=date_to)
    limit = max(1, min(int(limit), MAX_LIMIT))
    hit_ids = {e["id"] for e in hits}
    shown = [r for r in group_visits(events) if hit_ids.intersection(r["ids"] if r.get("visit") else [r["id"]])]      # a visit is listed whole when one of its jobs fits
    page = [{**e, "machine_name": (machines.get(e.get("machine_id") or "") or {}).get("name")} for e in shown[max(0, int(offset)):max(0, int(offset)) + limit]]
    return {"total": len(shown), "rows": page, "stats": {"count": len(shown), "total_cost": round(sum(float(e.get("cost") or 0) for e in hits), 2)},
            "facets": {"areas": facet_counts(e.get("area") for e in events), "kinds": facet_counts(e.get("kind") for e in events)}}


def create_event(data: dict) -> dict:
    _require()
    values = clean_event(data, machines={m["id"]: m for m in _machines()})
    _require_v33_for(values)
    _clear_never_overhauled(values)
    return {"event_id": supabase.insert("machine_events", [values])[0]["id"]}


def edit_event(event_id: str, data: dict) -> dict:
    _require()
    eid = _uuid_or_none(event_id)
    rows = supabase.select("machine_events", {"select": "*", "id": f"eq.{eid}", "limit": "1"})
    if not rows:
        raise NotFound()
    values = clean_event(data, existing=rows[0], machines={m["id"]: m for m in _machines()})
    _require_v33_for(values)
    _clear_never_overhauled({**rows[0], **values})
    if values:
        supabase.update("machine_events", {"id": f"eq.{eid}"}, values)
    return {"ok": True}


def _clear_never_overhauled(event: dict) -> None:
    """Logging an overhaul means the compressor is no longer "never overhauled" -- and a round set by hand ("overhaul in N oil changes",
    machines.overhaul_plan) is used up once the overhaul is logged on or after the day it was set."""
    if event.get("job_key") == "overhaul" and event.get("machine_id") and has_v33():
        values: dict = {"never_overhauled": False}
        rows = supabase.select("machines", {"select": "*", "id": f"eq.{event['machine_id']}", "limit": "1"})
        own = (rows[0].get("overhaul_plan") if rows else None) or None
        if own and str(event.get("event_date") or "")[:10] >= str(own.get("from") or "")[:10]:
            values["overhaul_plan"] = None
        supabase.update("machines", {"id": f"eq.{event['machine_id']}"}, values)
