"""
Cartrack GPS (owner, 29 Nov 2026: "game changing" -- real km for the maintenance plan, when each truck goes to the shop, which routes
can be merged). Step one: the connection and a look at what the account really sends.

The Cartrack Fleet API (developer.cartrack.com): HTTP Basic auth = the Fleetweb user name + an API key the admin of the account makes at
Fleetweb > Settings > API Settings; the base for Thailand is https://fleetapi-th.cartrack.com/rest; trucks are named by their
registration (the plate). GET /vehicles/status gives the latest position, odometer and more of every vehicle (60 calls a minute).

check() never returns the key, and nothing is stored yet: it only says whether the key works, how many of the vehicles Cartrack has
match a truck here (by plate, spaces and dashes ignored), and which fields a vehicle carries -- what the next steps are built on.

The owner's Cartrack user is an HQ one (owner, 29 Nov 2026): it sees every branch's vehicles, not only Saraburi's and Kaeng Khoi's.
So the plate decides: only a vehicle whose plate is a truck in IceBox is ever used; the others are counted and left alone (and a
new branch later needs only its trucks added here).
"""
import logging
import re
import time
from datetime import date, datetime, timedelta, timezone
from typing import Optional

import httpx

from app.config import settings

TIMEOUT = 30.0
logger = logging.getLogger(__name__)
THAI_TZ = timezone(timedelta(hours=7))
NIGHTLY_AT = (23, 30)          # the nightly reading, Thai time: after the last truck is back
KM_NOTE = "Cartrack อัตโนมัติ"   # the km_readings rows this module writes (and replaces on a re-run)
MAX_KM_PER_DAY = 1000          # as app/service_plan.py: more in a day is a box swapped or a reset, not driving
# A box that has sent nothing for this many days is not a truck parked: it is unplugged or dead (on 30 Nov 2026 KK #7 had last
# reported 25/11/2025 and KK #9 10/05/2025), so its unchanged count is not written as 0 km.
SILENT_DAYS = 3


class CartrackError(Exception):
    """str() is a Thai message safe to show."""


def configured() -> bool:
    return bool(settings.cartrack_user and settings.cartrack_api_key)


def _get(path: str, params: Optional[dict] = None) -> dict:
    if not configured():
        raise CartrackError("ยังไม่ได้ตั้งค่า Cartrack — ใส่ CARTRACK_USER และ CARTRACK_API_KEY ในการตั้งค่าของเซิร์ฟเวอร์ (Railway > Variables)")
    try:
        r = httpx.get(f"{settings.cartrack_base}{path}", params=params or {}, auth=(settings.cartrack_user, settings.cartrack_api_key),
                      timeout=TIMEOUT)
    except httpx.HTTPError as exc:
        raise CartrackError(f"ต่อ Cartrack ไม่ได้ ({type(exc).__name__})") from exc
    if r.status_code == 401:
        raise CartrackError("Cartrack ไม่รับชื่อผู้ใช้ / API key นี้ (หรือบัญชีไม่ได้อยู่ในโซนประเทศไทย) — ตรวจ CARTRACK_USER, CARTRACK_API_KEY")
    if r.status_code == 403:
        raise CartrackError("API key นี้ไม่มีสิทธิ์ดูข้อมูลรถ — ให้สิทธิ์ดูรถกับผู้ใช้ย่อยใน Fleetweb")
    if r.status_code == 429:
        raise CartrackError("เรียก Cartrack ถี่เกินไป — รอสักครู่แล้วลองใหม่")
    if r.status_code >= 400:
        raise CartrackError(f"Cartrack ตอบ {r.status_code}")
    try:
        return r.json()
    except ValueError as exc:
        raise CartrackError("Cartrack ตอบกลับมาไม่ใช่ข้อมูลที่อ่านได้") from exc


def rows_of(body) -> list[dict]:
    """The list of vehicles in a response, wherever the API puts it ({"data": [...]}, or a bare list)."""
    if isinstance(body, list):
        return [x for x in body if isinstance(x, dict)]
    if isinstance(body, dict):
        for key in ("data", "vehicles", "results", "items"):
            if isinstance(body.get(key), list):
                return [x for x in body[key] if isinstance(x, dict)]
    return []


def plate_of(row: dict) -> str:
    for key in ("registration", "registration_number", "vehicle_registration", "plate"):
        if row.get(key):
            return str(row[key]).strip()
    return ""


# The plate itself inside whatever Cartrack wrote: "1ฒถ-8966 สระบุรี", "สบ 84-4607", "2 ฒข 3727" -> 1ฒถ8966, 844607, 2ฒข3727. A Thai
# plate is (a digit +) one to three letters + up to four digits, or two/three digits + four digits (a truck's green plate).
_LETTERS = re.compile(r"(?<!\d)(\d{0,2}\s*[\u0e01-\u0e2e]{1,3})[\s.\-]*(\d{1,4})(?!\d)")
_NUMBERS = re.compile(r"(?<!\d)(\d{2,3})[\s.\-]*(\d{4})(?!\d)")
_NAME_KEYS = ("vehicle_name", "name", "description", "vehicle_description", "alias", "display_name")


def cores(text) -> list[str]:
    """Every plate-shaped piece of a text, the green-plate form (84-4607) first: in "สบ 84-4607" the province's "สบ 84" is one too,
    so a match tries them all."""
    s = str(text or "")
    # Cartrack pads a green plate with a 0 and drops the dash: "0857588" is 85-7588 (Kaeng Khoi's 10-wheelers, owner 29 Nov 2026)
    out = [m.group(1).lstrip("0") + m.group(2) for m in _NUMBERS.finditer(s)] + [m.group(1) + m.group(2) for m in _LETTERS.finditer(s)]
    return list(dict.fromkeys(re.sub(r"[\s.\-]", "", c) for c in out))


def core_plate(text) -> str:
    got = cores(text)
    return max(got, key=lambda c: len(_digits(c))) if got else ""


def name_of(row: dict) -> str:
    """The vehicle's own name in Cartrack (often a number or the driver), to help the owner tell which truck it is."""
    for key in _NAME_KEYS:
        if row.get(key) and isinstance(row[key], (str, int)):
            return str(row[key]).strip()[:60]
    return ""


def _digits(s) -> str:
    return re.sub(r"\D", "", s or "")


def match(rows: list[dict], vehicles: list[dict]) -> tuple[list[tuple[dict, dict]], dict, set]:
    """(Cartrack row, our truck) for every Cartrack vehicle whose plate is a truck's plate here -- in the registration, or in the
    vehicle's name fields (not in any text: a chassis number has plate-shaped digits too). Each truck at most once."""
    mine: dict = {}
    for v in vehicles:
        k = core_plate(v.get("plate_number"))  # the fullest plate-shaped piece
        if k:
            mine.setdefault(k, v)
    pairs, seen = [], set()
    for r in rows:
        texts = [plate_of(r)] + [str(r[k]) for k in _NAME_KEYS if isinstance(r.get(k), str)]
        k = next((c for t in texts for c in cores(t) if c in mine and c not in seen), None)
        if k:
            seen.add(k)
            pairs.append((r, mine[k]))
    return pairs, mine, seen


def summarize(body, vehicles: list[dict]) -> dict:
    """What check() shows. Pure: body = the answer to /vehicles/status, vehicles = the trucks here.

    A vehicle is ours only when its plate is a truck's plate here (the owner's login sees every HQ branch). The plate is looked for in
    the registration first, then in the vehicle's name and other text -- by its core (letters + digits), so a province or spacing
    does not matter. Never by the number alone: a Cartrack plate whose last four digits are those of exactly one of our trucks
    without GPS is only a guess for the owner to look at ("อาจเป็น")."""
    rows = rows_of(body)
    pairs, mine, seen = match(rows, vehicles)
    by_row = {id(r): v for r, v in pairs}
    matched, unknown, sample = [], [], {}
    for r in rows:
        plate, name, v = plate_of(r), name_of(r), by_row.get(id(r))
        if v:
            matched.append({"plate": plate or name, "name": name, "truck": v.get("vehicle_number"), "branch": v.get("branch"),
                            "seen": r.get("event_ts") or None})
            if not sample:
                sample = r
        else:
            unknown.append({"plate": plate, "name": name, "core": core_plate(plate) or core_plate(name)})
    missing = [{"plate": v.get("plate_number"), "truck": v.get("vehicle_number"), "branch": v.get("branch")}
               for k, v in mine.items() if k not in seen and v.get("active") is not False]
    last4: dict = {}
    for m in missing:
        last4.setdefault(_digits(m["plate"])[-4:], []).append(m)
    for u in unknown:
        d = _digits(u["core"])
        hits = last4.get(d[-4:]) if len(d) >= 4 else None
        if hits and len(hits) == 1:
            u["guess"] = hits[0]
    unknown.sort(key=lambda u: (not u.get("guess"), u["plate"] or u["name"]))
    fields = sorted({k for r in rows for k in r})
    by_branch: dict = {}
    for m in matched:
        by_branch[m["branch"] or "-"] = by_branch.get(m["branch"] or "-", 0) + 1
    return {"ok": True, "vehicles": len(rows), "matched": len(matched), "matched_by_branch": by_branch, "trucks": matched[:200],
            "not_here_count": len(unknown), "not_here": unknown[:150], "no_gps_count": len(missing), "no_gps": missing[:80],
            "fields": fields, "sample": {k: sample[k] for k in list(sample)[:40]},
            "meta": body.get("meta") if isinstance(body, dict) else None}


def check() -> dict:
    """Does the key work, and what does the account send? One call to Cartrack; also says where the nightly km stands."""
    from app import supabase
    body = _get("/vehicles/status")
    vehicles = supabase.select_all("vehicles", {"select": "id,vehicle_number,plate_number,branch,active", "order": "id.asc"})
    return {**summarize(body, vehicles), "nightly": nightly_status()}


# ------------------------------------------------------------------ step 1: km per truck, every night
# Cartrack's "odometer" is the GPS box's own count in metres, not the dashboard (KK #6: 54,053,700 m in Cartrack, 220,189 km on its
# last monthly reading). So the reading itself is never used as the truck's mileage: the difference between two nights is the km the
# truck drove, written as a 'gps' km_readings row (start = the day after the earlier reading, end = the day of the later one) -- the
# kind app/service_plan.py estimate_km_per_day already averages over its GPS window. A truck whose dashboard odometer is broken
# (vehicles.odometer_broken) gets real km this way too.

def thai_now() -> datetime:
    return datetime.now(THAI_TZ)


def odometer_m(row: dict) -> Optional[int]:
    o = row.get("odometer")
    return int(o) if isinstance(o, (int, float)) and not isinstance(o, bool) and o > 0 else None


def engine_s(row: dict) -> Optional[int]:
    c = row.get("clock")
    return int(c) if isinstance(c, (int, float)) and not isinstance(c, bool) and c >= 0 else None


def km_rows(prev: dict, snaps: list[dict]) -> tuple[list[dict], list[dict]]:
    """Pure. prev = {vehicle_id: {"day": iso, "odometer_m": n}} (each truck's latest reading before), snaps = tonight's
    [{vehicle_id, day, odometer_m}]. Returns (km_readings rows, odd ones skipped): a count that went back (a box swapped or reset)
    or more than MAX_KM_PER_DAY a day is not driving, and is left out rather than spoil the average."""
    rows, odd = [], []
    for s in snaps:
        p = prev.get(s["vehicle_id"])
        if not p:
            continue
        d0, d1 = date.fromisoformat(str(p["day"])[:10]), date.fromisoformat(str(s["day"])[:10])
        days = (d1 - d0).days
        if days <= 0:
            continue
        try:
            seen = date.fromisoformat(str(s.get("cartrack_ts") or "")[:10])
        except ValueError:
            seen = None
        if seen and (d1 - seen).days > SILENT_DAYS:
            odd.append({"vehicle_id": s["vehicle_id"], "from": d0.isoformat(), "to": d1.isoformat(), "silent": seen.isoformat()})
            continue
        km = (s["odometer_m"] - p["odometer_m"]) / 1000
        if km < 0 or km > MAX_KM_PER_DAY * days:
            odd.append({"vehicle_id": s["vehicle_id"], "from": d0.isoformat(), "to": d1.isoformat(), "km": round(km, 1)})
            continue
        rows.append({"vehicle_id": s["vehicle_id"], "kind": "gps", "start_date": (d0 + timedelta(days=1)).isoformat(),
                     "end_date": d1.isoformat(), "km": int(round(km)), "notes": KM_NOTE})
    return rows, odd


_probe = {"at": 0.0, "ok": False}


def has_v97() -> bool:
    """True once schema_v97.sql has run (probed, cached 30 s)."""
    from app import supabase
    now = time.time()
    if now - _probe["at"] < 30:
        return _probe["ok"]
    try:
        supabase.select("cartrack_odometer", {"select": "day", "limit": "1"})
        ok = True
    except supabase.SupabaseError:
        ok = False
    _probe.update(at=now, ok=ok)
    return ok


def take_reading(now: Optional[datetime] = None) -> dict:
    """Reads every matched truck's odometer now and saves it as today's (a second reading the same day replaces the first), then
    writes the km since each truck's previous day. Run by nightly() at NIGHTLY_AT, or from the ตั้งค่า page."""
    from app import supabase
    if not configured():
        raise CartrackError("ยังไม่ได้ตั้งค่า Cartrack")
    if not has_v97():
        raise CartrackError("ยังไม่ได้รัน schema_v97.sql")
    now = now or thai_now()
    day = now.date().isoformat()
    body = _get("/vehicles/status")
    vehicles = supabase.select_all("vehicles", {"select": "id,vehicle_number,plate_number,branch,active", "order": "id.asc"})
    pairs, _, _ = match(rows_of(body), vehicles)
    snaps = [{"vehicle_id": v["id"], "day": day, "odometer_m": odometer_m(r), "engine_s": engine_s(r), "cartrack_ts": r.get("event_ts") or None,
              "read_at": now.isoformat()}
             for r, v in pairs if odometer_m(r)]
    since = (date.fromisoformat(day) - timedelta(days=31)).isoformat()
    prev: dict = {}
    for p in supabase.select_all("cartrack_odometer", {"select": "vehicle_id,day,odometer_m", "day": f"gte.{since}", "order": "day.desc"}):
        if p["day"] < day and p["vehicle_id"] not in prev:
            prev[p["vehicle_id"]] = p
    if snaps:
        supabase.insert("cartrack_odometer", snaps, on_conflict="vehicle_id,day")
    rows, odd = km_rows(prev, snaps)
    supabase.delete("km_readings", {"kind": "eq.gps", "notes": f"eq.{KM_NOTE}", "end_date": f"eq.{day}"})
    if rows:
        supabase.insert("km_readings", rows)
    if odd:
        logger.warning("cartrack: %d odd odometer jumps skipped: %s", len(odd), odd[:5])
    return {"day": day, "trucks": len(snaps), "km_rows": len(rows), "odd": odd, "km": sum(r["km"] for r in rows)}


def nightly_due(now: datetime, last_day: Optional[str]) -> bool:
    """Pure: past NIGHTLY_AT Thai time and today's reading not taken yet."""
    return (now.hour, now.minute) >= NIGHTLY_AT and last_day != now.date().isoformat()


_nightly = {"day": None, "checked": 0.0}


def nightly() -> int:
    """The scheduler's hook (app/mgr_jobs.tick, every minute): takes the night's reading once a day after NIGHTLY_AT. Never raises."""
    now = thai_now()
    if not configured() or not nightly_due(now, _nightly["day"]) or time.monotonic() - _nightly["checked"] < 600:
        return 0
    _nightly["checked"] = time.monotonic()
    try:
        if not has_v97():
            return 0
        from app import supabase
        day = now.date().isoformat()
        done = supabase.select("cartrack_odometer", {"select": "day", "day": f"eq.{day}", "read_at": f"gte.{day}T{NIGHTLY_AT[0]:02d}:{NIGHTLY_AT[1]:02d}:00+07:00", "limit": "1"})
        if not done:
            take_reading(now)
        _nightly["day"] = day
        return 1
    except Exception:
        logger.exception("cartrack nightly reading failed")
        return 0


def nightly_status() -> dict:
    """For the ตั้งค่า card: the last night saved and how many trucks, and the km written in the last 7 days."""
    from app import supabase
    if not has_v97():
        return {"ready": False}
    last = supabase.select("cartrack_odometer", {"select": "day", "order": "day.desc", "limit": "1"})
    if not last:
        return {"ready": True, "last_day": None, "trucks": 0, "km_rows_7d": 0}
    day = last[0]["day"]
    trucks = len(supabase.select("cartrack_odometer", {"select": "vehicle_id", "day": f"eq.{day}"}))
    week = (date.fromisoformat(day) - timedelta(days=6)).isoformat()
    kms = supabase.select("km_readings", {"select": "km", "kind": "eq.gps", "notes": f"eq.{KM_NOTE}", "end_date": f"gte.{week}"})
    return {"ready": True, "last_day": day, "trucks": trucks, "km_rows_7d": len(kms), "at": f"{NIGHTLY_AT[0]:02d}:{NIGHTLY_AT[1]:02d}"}
