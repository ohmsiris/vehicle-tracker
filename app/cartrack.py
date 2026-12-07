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
# Boxes known to be off on purpose: still silent (no km), but not "check the box" (owner, 7 Dec 2026: KK #7 and #9 "are still in use
# there was a problem with the gps draining battery").
BOX_OFF = {("แก่งคอย", "7"): "ถอดกล่อง GPS — กินแบตเตอรี่", ("แก่งคอย", "9"): "ถอดกล่อง GPS — กินแบตเตอรี่"}


def box_off(v: dict) -> Optional[str]:
    return BOX_OFF.get((str(v.get("branch") or ""), str(v.get("vehicle_number") or "")))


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
                            "seen": r.get("event_ts") or None, "box_off": box_off(v)})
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
        h = (s["engine_s"] - p["engine_s"]) / 3600 if s.get("engine_s") is not None and p.get("engine_s") is not None else 0
        if km < 1 and h >= STUCK_ENGINE_H * days:
            # the engine ran but the count did not move (box_checks "stuck"): not a parked day -- left out, so the plan sees a
            # missing night and keeps estimating, instead of a measured 0 km that would never make the truck due
            odd.append({"vehicle_id": s["vehicle_id"], "from": d0.isoformat(), "to": d1.isoformat(), "km": round(km, 1), "stuck_h": round(h, 1)})
            continue
        rows.append({"vehicle_id": s["vehicle_id"], "kind": "gps", "start_date": (d0 + timedelta(days=1)).isoformat(),
                     "end_date": d1.isoformat(), "km": int(round(km)), "notes": KM_NOTE})
    return rows, odd


# ------------------------------------------------------------------ the box check (owner, 7 Dec 2026: "yes")
# Each night already stores the box's engine clock ("clock", seconds -- KK #1 38M s = 10,500 h) next to its km count, so a night can
# be checked against itself: the engine ran an hour or more but the km did not move = the box's count is stuck (or the truck stood
# with the engine running all that time) -- SRB #37 on 1-2 Dec 2026: 0 km, engine 1.3 h and 4.0 h; km moved but the engine clock
# did not = the clock is not wired. Over the week, few km per engine hour on a truck that runs many hours = a lot of standing with
# the engine on (SRB #5: 11 h a day at 13 km per engine hour) -- shown, not judged: the owner asks the driver.
CHECK_NIGHTS = 7
STUCK_ENGINE_H = 1.0          # engine hours in a night with under 1 km moved
NO_CLOCK_KM = 20              # km in a night with the engine clock (almost) still
IDLE_KMH = 15                 # km per engine hour below this ...
IDLE_MIN_H = 5                # ... on a truck whose engine runs this many hours a day on average
# A day much longer than the truck's usual (owner, 7 Dec 2026: "i've heard they drive it out to send ice somewhere else too"): it does
# not say where -- only the stops can (a later step) -- but a route that is usually 150 km run to 220 km is worth a question.
BASE_NIGHTS = 30              # the truck's usual day = the median of its driving days over this many nights
LONG_FACTOR = 1.4             # a day this many times the usual ...
LONG_MIN_KM = 50              # ... and at least this much more
LONG_MIN_BASE = 5             # driving days needed before "usual" means anything


def box_checks(rows: list[dict], vehicles: dict, today: date) -> list[dict]:
    """Pure. rows = cartrack_odometer rows (vehicle_id, day, odometer_m, engine_s, cartrack_ts) of the last CHECK_DAYS+1 days,
    vehicles = {id: vehicle}. One entry per truck, the trucks with something to look at first: its nights (two readings a day apart,
    the box reporting), km and engine hours a day, km per engine hour, and the nights that do not add up."""
    by: dict = {}
    for r in rows:
        by.setdefault(r["vehicle_id"], []).append(r)
    out = []
    for vid, rs in by.items():
        rs.sort(key=lambda r: str(r["day"]))
        last = rs[-1]
        try:
            seen = date.fromisoformat(str(last.get("cartrack_ts") or "")[:10])
        except ValueError:
            seen = None
        nights, base, stuck, no_clock = [], [], [], []
        for a, b in zip(rs, rs[1:]):
            d0, d1 = date.fromisoformat(str(a["day"])[:10]), date.fromisoformat(str(b["day"])[:10])
            if (d1 - d0).days != 1 or (today - d1).days > BASE_NIGHTS:
                continue
            try:
                seen_b = date.fromisoformat(str(b.get("cartrack_ts") or "")[:10])
            except ValueError:
                seen_b = None
            if seen_b and (d1 - seen_b).days > SILENT_DAYS:
                continue                                            # a dead box: the silent list says so already
            if a.get("odometer_m") is None or b.get("odometer_m") is None or a.get("engine_s") is None or b.get("engine_s") is None:
                continue
            km = (int(b["odometer_m"]) - int(a["odometer_m"])) / 1000
            h = (int(b["engine_s"]) - int(a["engine_s"])) / 3600
            if km < 0 or h < 0 or km > MAX_KM_PER_DAY or h > 24:
                continue                                            # a box swapped or reset: km_rows leaves it out too
            n = {"day": d1.isoformat(), "km": round(km, 1), "engine_h": round(h, 1)}
            if km >= 5:
                base.append(km)                                     # a driving day (not parked) counts toward "usual"
            if (today - d1).days > CHECK_NIGHTS:
                continue
            nights.append(n)
            if km < 1 and h >= STUCK_ENGINE_H:
                stuck.append(n)
            elif km >= NO_CLOCK_KM and h < 0.1:
                no_clock.append(n)
        usual = sorted(base)[len(base) // 2] if len(base) >= LONG_MIN_BASE else None
        long_days = [{**n, "usual": round(usual)} for n in nights
                     if usual and n["km"] > usual * LONG_FACTOR and n["km"] - usual >= LONG_MIN_KM]
        v = vehicles.get(vid) or {}
        km_t, h_t = sum(n["km"] for n in nights), sum(n["engine_h"] for n in nights)
        kmh = round(km_t / h_t, 1) if h_t >= 1 else None
        h_day = round(h_t / len(nights), 1) if nights else None
        idle = bool(kmh is not None and kmh < IDLE_KMH and h_day is not None and h_day >= IDLE_MIN_H)
        silent = seen.isoformat() if seen and (today - seen).days > SILENT_DAYS else None
        out.append({"vehicle_id": vid, "truck": v.get("vehicle_number"), "plate": v.get("plate_number"), "branch": v.get("branch"),
                    "nights": len(nights), "km_day": round(km_t / len(nights)) if nights else None, "engine_h_day": h_day, "km_per_h": kmh,
                    "stuck": stuck, "no_clock": no_clock, "idle": idle, "silent": silent, "box_off": box_off(v), "usual_km": round(usual) if usual else None,
                    "long": long_days})
    out.sort(key=lambda x: (not (x["stuck"] or x["no_clock"] or x["long"]), not x["idle"], x["silent"] is None, str(x["branch"] or ""),
                            int(x["truck"]) if str(x["truck"] or "").isdigit() else 999))
    return out


def load_box_checks(today: Optional[date] = None) -> dict:
    """box_checks() over what the nightly readings stored -- the database only, Cartrack is not asked."""
    from app import supabase
    if not has_v97():
        return {"ready": False, "trucks": []}
    today = today or thai_now().date()
    since = (today - timedelta(days=BASE_NIGHTS + 1)).isoformat()
    rows = supabase.select_all("cartrack_odometer", {"select": "vehicle_id,day,odometer_m,engine_s,cartrack_ts", "day": f"gte.{since}",
                                                     "order": "day.asc"})
    ids = sorted({r["vehicle_id"] for r in rows})
    vehicles = {v["id"]: v for v in supabase.select_all("vehicles", {"select": "id,vehicle_number,plate_number,branch",
                                                                      "id": f"in.({','.join(ids)})", "order": "id.asc"})} if ids else {}
    return {"ready": True, "nights": CHECK_NIGHTS, "trucks": box_checks(rows, vehicles, today),
            "limits": {"stuck_h": STUCK_ENGINE_H, "idle_kmh": IDLE_KMH, "idle_h": IDLE_MIN_H, "long_factor": LONG_FACTOR, "long_km": LONG_MIN_KM}}


def _silent_on(snap: dict) -> bool:
    """A saved night whose box had not reported for more than SILENT_DAYS: its count is a frozen one, not that night's."""
    try:
        seen = date.fromisoformat(str(snap.get("cartrack_ts") or "")[:10])
    except ValueError:
        return False
    return (date.fromisoformat(str(snap["day"])[:10]) - seen).days > SILENT_DAYS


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
    for p in supabase.select_all("cartrack_odometer", {"select": "vehicle_id,day,odometer_m,engine_s,cartrack_ts", "day": f"gte.{since}", "order": "day.desc"}):
        if p["day"] < day and p["vehicle_id"] not in prev and not _silent_on(p):
            prev[p["vehicle_id"]] = p       # the last night the box really reported: a box back from silence gets one row over the days it missed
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


# ------------------------------------------------------------------ step 3: where a truck stopped (probe first)
# Owner, 7 Dec 2026: "does he stop for long?", and trucks said to take ice somewhere else. The nightly reading has only totals; the
# stops need Cartrack's history of one truck's day. Which path the account answers is not known yet (the docs are behind a login),
# so probe_day() asks a handful of likely ones for one truck and one day and shows what each sends back -- nothing stored. The
# nightly stops list is built on whichever answers.
# Round 1 (7 Dec 2026, #5 on 06/12): /vehicles/{reg}/events with plain start_timestamp/end_timestamp answers -- 2,455 events that day
# (IGNITION_ON/OFF, MOTION_START/END, positions with an address), 10 a page; the filter[...] form and /vehicles/{reg}/trips do not.
# Round 2: how to get bigger pages, and whether /trips (it wants the plain timestamps too) gives the trips ready-made.
PROBE_PATHS = (
    ("/trips", {"registration": "{reg}"}),
    ("/vehicles/{reg}/trips", {}),
    ("/vehicles/{reg}/events", {"limit": "1000"}),
    ("/vehicles/{reg}/events", {"per_page": "1000"}),
    ("/vehicles/{reg}/events", {"page[size]": "1000"}),
)
PROBE_ROWS = 3


def _raw_get(path: str, params: dict) -> tuple[int, object]:
    try:
        r = httpx.get(f"{settings.cartrack_base}{path}", params=params, auth=(settings.cartrack_user, settings.cartrack_api_key),
                      timeout=TIMEOUT)
    except httpx.HTTPError as exc:
        return 0, type(exc).__name__
    try:
        return r.status_code, r.json()
    except ValueError:
        return r.status_code, (r.text or "")[:300]


def _shape(body) -> dict:
    """What a probe answer looks like, short: its keys, how many rows, the first and last few rows."""
    rows = rows_of(body)
    out: dict = {"top_keys": sorted(body)[:30] if isinstance(body, dict) else None, "rows": len(rows)}
    if rows:
        out["row_keys"] = sorted({k for r in rows[:50] for k in r})[:60]
        out["first"] = rows[:PROBE_ROWS]
        out["last"] = rows[-PROBE_ROWS:] if len(rows) > PROBE_ROWS else []
    elif isinstance(body, dict):
        out["body"] = {k: body[k] for k in list(body)[:12]}
    else:
        out["body"] = body
    if isinstance(body, dict) and isinstance(body.get("meta"), dict):
        out["meta"] = body["meta"]
    return out


def probe_day(vehicle_id: str, day: date) -> dict:
    """One truck's day from Cartrack, by each likely path: status code and the shape of the answer. The owner's, nothing stored."""
    from app import supabase
    if not configured():
        raise CartrackError("ยังไม่ได้ตั้งค่า Cartrack — ใส่ CARTRACK_USER และ CARTRACK_API_KEY ในการตั้งค่าของเซิร์ฟเวอร์ (Railway > Variables)")
    if not re.fullmatch(r"[0-9a-fA-F-]{36}", vehicle_id or ""):
        raise CartrackError("ไม่พบรถคันนี้")
    vehicles = supabase.select("vehicles", {"select": "id,vehicle_number,plate_number,branch,active", "id": f"eq.{vehicle_id}"})
    if not vehicles:
        raise CartrackError("ไม่พบรถคันนี้")
    pairs, _, _ = match(rows_of(_get("/vehicles/status")), vehicles)
    if not pairs:
        raise CartrackError("รถคันนี้ไม่มีใน Cartrack")
    row, v = pairs[0]
    reg = plate_of(row)
    start, end = f"{day.isoformat()} 00:00:00", f"{day.isoformat()} 23:59:59"
    tries = []
    for path, extra in PROBE_PATHS:
        p = path.replace("{reg}", reg)
        params = {"start_timestamp": start, "end_timestamp": end, **{k: v.replace("{reg}", reg) for k, v in extra.items()}}
        status, body = _raw_get(p, params)
        tries.append({"path": path, "params": sorted(params), "status": status, **_shape(body)})
        time.sleep(1.1)  # Cartrack allows about one call a second on these
    return {"truck": v.get("vehicle_number"), "branch": v.get("branch"), "registration": reg, "day": day.isoformat(), "tries": tries}
