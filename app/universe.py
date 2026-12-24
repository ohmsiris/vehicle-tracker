"""
GPS Universe -- the trial trucks' boxes (owner, 22 Dec 2026: "do you keep track of location rn ... can we keep track ourselves and
keep backend data"; then "Collect and show on the map"). Cartrack's side (app/cartrack.py, the Cartrack half of app/gps_routes.py)
is as it was: this module only adds the trucks that carry Universe's box (#3, #30 and #38 of Saraburi on the day it was written).

What Universe's API (https://universe-api-service.attg.cc, HTTP Basic "account#username" + password) gives, tried on the live
account on 16, 21 and 22 Dec 2026:
  * POST /api/v1/deviceAcc -- the boxes of the login: deviceId, vehiclLicense ("84-3954 สระบุรี", "1ฒฒ 2696 กรุงเทพมหานคร"),
    gpsType, gpsBrand, expiration_date. Its "province" is empty, yet every other call must carry the province: it is the words after
    the plate.
  * POST /api/v1/events {"deviceId", "province", "typeId": 1} -- the box's latest report: odometer (km, the box's own count), lat,
    lon, gpsTime (Unix milliseconds), gpsStatus ("online"), address. No speed, no ignition, no heading. The box reports about once
    a minute, parked or not.
  * typeId 2 and 3 (history) answer {"result": true, "data": []} for every truck and every window. So there is nothing to fetch
    back: what the app does not ask for itself is gone.
  * A wrong province or device is HTTP 401 with {"result": false, "data": "<why>"}; a refused login is 401 too. A refusal is
    therefore never retried at once (AUTH_BACKOFF / DEVICE_BACKOFF): a locked account would end the trial.
Universe's other API (api-realtime-vehicle.attg.cc: speed, ignition, all trucks in one call) refuses this login, and is not used.

So: a thread asks every Universe truck's latest report once a minute (job(), started from app/mgr_jobs.tick) and keeps the points
in universe_points -- one when the truck has moved, one every ten minutes while it stands, and the last one before it moved off,
so a stop's end is known to the minute. Nothing is deleted. The latest report of each box is kept in universe_devices: the live
map reads that, not Universe. After midnight each truck's day is turned into the rows a Cartrack day makes -- cartrack_trips (trip
ids start with "u"; a trip is the driving between two stops, its km the odometer's), cartrack_tracks (the slimmed track and the
stops, found by app/gps_routes.event_stops, the same rules as Cartrack's) -- and its km goes to km_readings as a nightly GPS row
(notes KM_NOTE), so the day view, the usual route, the long-stop flags, the search and the maintenance plan read one place. Today
is built from the points on every ask and not stored. What Universe cannot say stays unsaid: no engine-on minutes, no idling.

Universe's own history (typeId 2) answered empty until 22 Dec 2026, when Universe said it was fixed. Since then it is asked too
(backfill(): when the server starts, and each night before the days are made) and what it has is added to universe_points by the
same keep rules -- the minutes lost to a restart, and the days before the collector existed. Its "odometer" is NOT the snapshot's:
the snapshot gives the box's total (12,871 km), the history gives the km driven since Thai midnight (0 at 00:01, 149 by night).
The two are kept apart (universe_points.odometer_km = the total, day_km = the day's count, schema_v137) and a day puts them on one
scale (day_scale()) before any km is worked out. It is a second source, never the
only one: a window that answers empty changes nothing, and what was asked and what came back is noted on the box's row
(universe_devices.history_info, schema_v136) so it can be checked without Universe. typeId 3 (the PTO history: speed, door, fuel)
is only counted there; its driver fields are never read.

From 24 Dec 2026 the history rows also say acc ("ON" / "OFF": the ignition), speed (km/h) and fuel. They are kept with the point
(universe_points.engine_on / speed_kmh / fuel, schema_v139) and a report where the ignition changed is always kept, so a day made
from history knows how long the engine ran at each stop, each trip's top speed and its idling. The snapshot still has none of
them: the live map goes on saying "จอด".

A truck Cartrack still reports (a fresh cartrack_odometer night) keeps its Cartrack days: its Universe points are collected, and
not turned into days, so nothing is counted twice. Only a box whose plate is a truck here is ever asked. Universe sends no driver
details with these calls, and none are kept. The rules are pure functions, unit-tested (tests/test_universe.py).
"""
import logging
import re
import threading
import time
from datetime import date, datetime, timedelta, timezone
from typing import Optional

import httpx

from app import cartrack
from app import gps_routes as gr
from app.cartrack import THAI_TZ
from app.config import settings

logger = logging.getLogger(__name__)

TIMEOUT = 20.0
POLL_SECONDS = 60             # the boxes report about once a minute: asking more often brings the same report again
CALL_GAP = 0.3                # seconds between two calls to Universe
DEVICES_EVERY = 6 * 3600      # the list of boxes is asked again this often (a truck added to the account, an expiry changed)
DEVICES_RETRY = 600           # ... and this soon when it came back empty or failed
AUTH_BACKOFF = 1800           # a refused login: nothing is asked for half an hour
DEVICE_BACKOFF = 1800         # one box refused (its province, a box taken off the account): that box rests half an hour
# which reports are kept
SAVE_M = 25                   # the truck is this far from the last report kept (as a stored track: gps_routes.SLIM_M) ...
SAVE_KM = 0.05                # ... or its odometer moved this much
HEARTBEAT_S = 600             # standing still: one report every ten minutes
MAX_AHEAD_S = 600             # a report dated further ahead than this is a box with a wrong clock: not kept
SPEED_MAX_GAP_S = 300         # two reports further apart than this do not make a speed
STALE_MIN = 10                # the live map: a report older than this is not "moving", whatever the last speed was
LIVE_SECONDS = 15             # the live map's rows are kept this long (as gps_routes.LIVE_SECONDS)
# the day
ROLL_AT = (0, 10)             # yesterday is turned into a day after 00:10 Thai time
ROLL_RETRY = 600              # a failed run is tried again this much later
CATCHUP_DAYS = 14             # a day missed (the server was off at midnight, or its points came later from Universe's history: as
                              # HISTORY_BACK_DAYS) is made up to this many days later
GEO_DAYS = 14                 # the owner's Fleetweb geofences are learned from Cartrack's trips of this many days
GEO_SECONDS = 24 * 3600
KM_NOTE = "Universe อัตโนมัติ"  # the km_readings rows this module writes (and replaces on a re-run); see service_plan.GPS_NIGHTLY_NOTES
TRIP_PREFIX = gr.UNIVERSE_TRIP  # cartrack_trips.trip_id of a trip made here starts with this (Cartrack's own are numbers)
MAX_KM_PER_DAY = cartrack.MAX_KM_PER_DAY
# Universe's own history (typeId 2): asked for what the collector did not see itself
HISTORY_CHUNK_S = 6 * 3600    # one call asks this much
HISTORY_PROBE_S = 2 * 3600    # the last two hours are asked first: empty while the box is reporting = history is not working, stop
HISTORY_BACK_DAYS = 14        # the first time, and after a long silence: this far back
HISTORY_OVERLAP_S = 300       # a run starts this much before where the last one got to
HISTORY_EVERY_S = 1800        # ... and one runs this often through the day: today's view has the ignition to within half an hour


class UniverseError(Exception):
    """str() is a Thai message safe to show."""


class UniverseRefused(UniverseError):
    """HTTP 401: the login, the province or the box was refused. Never retried at once."""


def configured() -> bool:
    return bool(settings.universe_user and settings.universe_password)


# ------------------------------------------------------------------ Universe (I/O)
def _post(path: str, body: Optional[dict] = None) -> tuple[int, object]:
    if not configured():
        raise UniverseError("ยังไม่ได้ตั้งค่า GPS Universe — ใส่ UNIVERSE_USER และ UNIVERSE_PASSWORD ในการตั้งค่าของเซิร์ฟเวอร์ (Railway > Variables)")
    try:
        r = httpx.post(f"{settings.universe_base}{path}", json=body, auth=(settings.universe_user, settings.universe_password), timeout=TIMEOUT)
    except httpx.HTTPError as exc:
        raise UniverseError(f"ต่อ Universe ไม่ได้ ({type(exc).__name__})") from exc
    try:
        data = r.json()
    except ValueError:
        data = None
    return r.status_code, data


def fetch_devices() -> list[dict]:
    """POST /deviceAcc. A 401 answers [] like an account with no boxes, so the status decides."""
    status, data = _post("/api/v1/deviceAcc")
    if status == 401:
        raise UniverseRefused("Universe ไม่รับชื่อผู้ใช้ / รหัสผ่านนี้ — ตรวจ UNIVERSE_USER, UNIVERSE_PASSWORD")
    if status >= 400 or not isinstance(data, list):
        raise UniverseError(f"Universe ตอบ {status}")
    return [d for d in data if isinstance(d, dict)]


def fetch_snapshot(device_id, province: str) -> dict:
    """POST /events typeId 1: the box's latest report (the "data" object)."""
    status, data = _post("/api/v1/events", {"deviceId": device_id, "province": province, "typeId": 1})
    body = data if isinstance(data, dict) else {}
    if status == 401 or body.get("result") is False:
        why = body.get("data") if isinstance(body.get("data"), str) else ""
        raise UniverseRefused(f"Universe ไม่รับ ({str(why)[:80] or status})")
    if status >= 400 or not isinstance(body.get("data"), dict):
        raise UniverseError(f"Universe ตอบ {status}")
    return body["data"]


def fetch_history(device_id, province: str, type_id: int, start_ms: int, end_ms: int) -> list[dict]:
    """POST /events typeId 2 (odometer + position history) or 3 (PTO history) of [start, end) in Unix ms: the "data" list."""
    status, data = _post("/api/v1/events", {"deviceId": device_id, "province": province, "typeId": type_id,
                                            "startTime": int(start_ms), "endTime": int(end_ms)})
    body = data if isinstance(data, dict) else {}
    if status == 401 or body.get("result") is False:
        why = body.get("data") if isinstance(body.get("data"), str) else ""
        raise UniverseRefused(f"Universe ไม่รับ ({str(why)[:80] or status})")
    if status >= 400 or not isinstance(body.get("data"), list):
        raise UniverseError(f"Universe ตอบ {status}")
    return [r for r in body["data"] if isinstance(r, dict)]


# ------------------------------------------------------------------ pure: the boxes
def _has_digit(word: str) -> bool:
    return any(c.isdigit() for c in word)


def plate_text(device: dict) -> str:
    """The plate inside vehiclLicense, without the province after it: "84-3954 สระบุรี" -> "84-3954"."""
    parts = str(device.get("vehiclLicense") or "").split()
    last = max((i for i, w in enumerate(parts) if _has_digit(w)), default=-1)
    return " ".join(parts[:last + 1])


def province_of(device: dict) -> str:
    """The province every call must carry: the list's own when it has one, else the words after the plate ("1ฒฒ 2696 กรุงเทพมหานคร"
    -> "กรุงเทพมหานคร": the truck is registered in Bangkok, wherever it drives)."""
    own = str(device.get("province") or "").strip()
    if own:
        return own
    parts = str(device.get("vehiclLicense") or "").split()
    last = max((i for i, w in enumerate(parts) if _has_digit(w)), default=-1)
    return " ".join(parts[last + 1:]) if last >= 0 else ""


def match_devices(devices: list[dict], vehicles: list[dict]) -> list[dict]:
    """Pure. Universe's boxes -> [{device_id, province, plate, gps_brand, gps_type, expires, vehicle}] for the ones whose plate is a
    truck here (by the plate's core, as cartrack.match); a box with no id or no province cannot be asked and is left out."""
    rows = [{"registration": plate_text(d), "device": d} for d in devices if d.get("deviceId") not in (None, "")]
    out = []
    for r, v in cartrack.match(rows, vehicles)[0]:
        d, prov = r["device"], province_of(r["device"])
        if not prov:
            continue
        out.append({"device_id": d["deviceId"], "province": prov, "plate": str(d.get("vehiclLicense") or "").strip(),
                    "gps_brand": d.get("gpsBrand") or None, "gps_type": d.get("gpsType") or None,
                    "expires": d.get("expiration_date") or None, "vehicle": v})
    return out


# ------------------------------------------------------------------ pure: a report
def _text(value) -> Optional[str]:
    s = re.sub(r"\s+", " ", str(value)).strip() if value is not None else ""
    return s or None


def place_of(address) -> Optional[str]:
    """Universe's address without the distance it puts in front: "( 59.71 m) บริษัท ..." -> "บริษัท ..."."""
    s = _text(address)
    return (re.sub(r"^\(\s*[\d.,]+\s*k?m\s*\)\s*", "", s) or None) if s else None


def parse_time(value) -> Optional[datetime]:
    """gpsTime -> Thai time. Unix milliseconds (1797918457000); seconds are read too."""
    n = gr._num(value)
    if n is None or n <= 0:
        return None
    if n > 1e11:
        n /= 1000
    try:
        return datetime.fromtimestamp(n, THAI_TZ)
    except (OverflowError, OSError, ValueError):
        return None


def _on_off(value) -> Optional[bool]:
    """Universe's acc: "ON" / "OFF" -> True / False; anything else is unknown."""
    if isinstance(value, bool):
        return value
    word = str(value or "").strip().upper()
    return True if word == "ON" else False if word == "OFF" else None


def _speed(value) -> Optional[float]:
    n = gr._num(value)
    return float(n) if n is not None and 0 <= n <= 250 else None


def sample_of(data: dict, now: datetime) -> Optional[dict]:
    """Pure. A snapshot's "data" -> {at, lat, lng, odometer_km (the box's total), day_km (None: only the history has it), address,
    gps_status, engine_on / speed_kmh / fuel (the history's acc, speed and fuel; None where Universe sends none)}; None without a
    time or a position, or with a time from the future."""
    at = parse_time(data.get("gpsTime"))
    lat, lng = data.get("lat"), data.get("lon")
    if not at or not gr._valid(lat, lng) or (at - now).total_seconds() > MAX_AHEAD_S:
        return None
    odo = gr._num(data.get("odometer"))
    return {"at": at, "lat": float(lat), "lng": float(lng), "odometer_km": odo if odo is not None and odo >= 0 else None,
            "day_km": None, "address": _text(data.get("address")), "gps_status": _text(data.get("gpsStatus")),
            "engine_on": _on_off(data.get("acc")), "speed_kmh": _speed(data.get("speed")), "fuel": gr._num(data.get("fuel"))}


def _moved(a: dict, b: dict) -> bool:
    if gr.haversine((a["lat"], a["lng"]), (b["lat"], b["lng"])) >= SAVE_M:
        return True
    return any(a.get(k) is not None and b.get(k) is not None and abs(b[k] - a[k]) >= SAVE_KM for k in ("odometer_km", "day_km"))


def decide(last: Optional[dict], prev: Optional[dict], s: dict) -> list[dict]:
    """Pure. Which reports to keep now. last = the last one kept, prev = the last one read (kept or not), s = the one just read.
    Nothing when the box has not reported since; s when the truck moved (and prev before it, when prev was not kept: the last
    minute it stood there), s every HEARTBEAT_S while it stands, and s when the box's status or the ignition changed (so the
    minute an engine was switched on or off is never thinned away)."""
    if (prev and s["at"] <= prev["at"]) or (last and s["at"] <= last["at"]):
        return []
    if last is None:
        return [s]
    if _moved(last, s):
        return ([prev] if prev and prev["at"] > last["at"] else []) + [s]
    if (s["at"] - last["at"]).total_seconds() >= HEARTBEAT_S or s.get("gps_status") != last.get("gps_status"):
        return [s]
    if s.get("engine_on") is not None and last.get("engine_on") is not None and s["engine_on"] != last["engine_on"]:
        return [s]
    return []


def speed_between(a: Optional[dict], b: dict) -> Optional[float]:
    """km/h between two reports (Universe sends no speed); None when they are too far apart in time to say."""
    if not a:
        return None
    dt = (b["at"] - a["at"]).total_seconds()
    if dt <= 0 or dt > SPEED_MAX_GAP_S:
        return None
    return round(gr.haversine((a["lat"], a["lng"]), (b["lat"], b["lng"])) / dt * 3.6, 1)


# ------------------------------------------------------------------ pure: Universe's own history
def history_samples(rows: list[dict], now: datetime) -> list[dict]:
    """Pure. typeId 2 rows (the snapshot's fields, one per report) -> reports, oldest first, one per time. The history's
    "odometer" is the km since Thai midnight, not the box's total: it goes to day_km, and odometer_km is left empty."""
    by = {}
    for r in rows:
        smp = sample_of(r, now)
        if smp:
            smp["day_km"], smp["odometer_km"] = smp["odometer_km"], None
            by.setdefault(smp["at"], smp)
    return [by[k] for k in sorted(by)]


def thin(samples: list[dict], last: Optional[dict] = None, prev: Optional[dict] = None) -> tuple[list[dict], Optional[dict], Optional[dict]]:
    """Pure. A run of reports through decide(), as if the collector had read them one by one: (the ones to keep, the last kept,
    the last read) -- the last two are handed to the next run so the rules carry over a window's edge."""
    out = []
    for smp in samples:
        keep = decide(last, prev, smp)
        out += keep
        if keep:
            last = keep[-1]
        if not prev or smp["at"] > prev["at"]:
            prev = smp
    return out, last, prev


def _no_driver(row: dict) -> dict:
    """A row without what it says about the driver: those values are never kept, noted or logged."""
    return {k: (v if not isinstance(v, str) else v[:120]) for k, v in row.items() if "driver" not in str(k).lower()}


def _count(values) -> dict:
    out: dict = {}
    for v in values:
        k = str(v)[:30]
        out[k] = out.get(k, 0) + 1
    return dict(sorted(out.items(), key=lambda kv: -kv[1])[:8])


def history_note(rows2: list[dict], rows3: list[dict], now: datetime) -> dict:
    """Pure. What a history answer looked like, small enough to keep on the box's row: for typeId 2 how many rows, their keys, the
    first and last time and the usual gap; for typeId 3 the same and what its speed / status / door / fuel fields hold. No driver
    value is in it: only whether the field came filled."""
    out: dict = {}
    smp = history_samples(rows2, now)
    gaps = sorted((b["at"] - a["at"]).total_seconds() for a, b in zip(smp, smp[1:]))
    f2 = [x["fuel"] for x in smp if x["fuel"] is not None]
    out["t2"] = {"rows": len(rows2), "read": len(smp), "keys": sorted({str(k) for r in rows2[:50] for k in r}),
                 "first": gr.th_iso(smp[0]["at"]) if smp else None, "last": gr.th_iso(smp[-1]["at"]) if smp else None,
                 "gap_s": gaps[len(gaps) // 2] if gaps else None, "sample": _no_driver(rows2[0]) if rows2 else None,
                 "acc": _count(r.get("acc") for r in rows2), "speed_max": max((x["speed_kmh"] for x in smp if x["speed_kmh"] is not None), default=None),
                 "fuel": [min(f2), max(f2)] if f2 else None}
    times = sorted(t for t in (parse_time(r.get("timeStamp")) for r in rows3) if t)
    speeds = [v for v in (gr._num(r.get("speed")) for r in rows3) if v is not None]
    fuel = [v for v in (gr._num(r.get("fuel")) for r in rows3) if v is not None]
    out["t3"] = {"rows": len(rows3), "keys": sorted({str(k) for r in rows3[:50] for k in r}),
                 "first": gr.th_iso(times[0]) if times else None, "last": gr.th_iso(times[-1]) if times else None,
                 "speed_max": max(speeds) if speeds else None, "speed_moving": sum(1 for v in speeds if v > 0),
                 "status": _count(r.get("last_status") for r in rows3), "door": _count(r.get("doorStatus") for r in rows3),
                 "fuel": [min(fuel), max(fuel)] if fuel else None,
                 "driver_filled": sum(1 for r in rows3 if any(v not in (None, "") for k, v in r.items() if "driver" in str(k).lower())),
                 "sample": _no_driver(rows3[len(rows3) // 2]) if rows3 else None}
    return out


def history_windows(start: datetime, end: datetime) -> list[tuple[datetime, datetime]]:
    """Pure. [start, end) cut into calls of HISTORY_CHUNK_S, oldest first."""
    out, a = [], start
    while a < end:
        b = min(end, a + timedelta(seconds=HISTORY_CHUNK_S))
        out.append((a, b))
        a = b
    return out


# ------------------------------------------------------------------ pure: a day from its points
def _at(p: dict) -> Optional[datetime]:
    return p["at"] if isinstance(p.get("at"), datetime) else gr.parse_ts(p.get("gps_ts"))


def clean_points(rows: list[dict]) -> list[dict]:
    """universe_points rows (or samples) -> [{at, lat, lng, odometer_km, day_km, place, engine_on, speed_kmh}], oldest first, one per time."""
    out, seen = [], set()
    for r in rows:
        at = _at(r)
        if not at or at in seen or not gr._valid(r.get("lat"), r.get("lng")):
            continue
        seen.add(at)
        out.append({"at": at, "lat": float(r["lat"]), "lng": float(r["lng"]), "odometer_km": gr._num(r.get("odometer_km")),
                    "day_km": gr._num(r.get("day_km")), "place": place_of(r.get("address")),
                    "engine_on": r.get("engine_on") if isinstance(r.get("engine_on"), bool) else None, "speed_kmh": gr._num(r.get("speed_kmh"))})
    out.sort(key=lambda p: p["at"])
    return out


IGNITION_HOLD_S = 900          # a point with no ignition of its own takes the last one known, if that is no older than this


def has_engine(pts: list[dict]) -> bool:
    """Pure. Does the day say anything about the ignition (any point from Universe's history since 24 Dec 2026)?"""
    return any(p.get("engine_on") is not None for p in pts)


def events_of(pts: list[dict]) -> list[dict]:
    """Pure. Points -> events shaped like Cartrack's, for gps_routes.event_stops and track_of. A point from Universe's history
    has the box's own speed and ignition. A point the collector read itself has neither: its speed is the slower of the stretch
    before it and the stretch after it, so the report a truck arrives with and the last report before it leaves both count as
    standing -- a stop runs from the first report at the spot to the first report away from it, as with Cartrack's own speeds --
    and its ignition is the last one known within IGNITION_HOLD_S (the two kinds of report alternate through a day), else off."""
    def kmh(a, b):
        dt = (b["at"] - a["at"]).total_seconds()
        return gr.haversine((a["lat"], a["lng"]), (b["lat"], b["lng"])) / dt * 3.6 if dt > 0 else None

    out, known = [], None
    for i, p in enumerate(pts):
        if p.get("engine_on") is not None:
            known = p
        on = known["engine_on"] if known and (p["at"] - known["at"]).total_seconds() <= IGNITION_HOLD_S else False
        speed = p.get("speed_kmh")
        if speed is None:
            around = [v for v in (kmh(pts[i - 1], p) if i else None, kmh(p, pts[i + 1]) if i + 1 < len(pts) else None) if v is not None]
            speed = min(around) if around else None
        out.append({"event_ts": p["at"].isoformat(), "latitude": p["lat"], "longitude": p["lng"], "speed": speed,
                    "ignition": bool(on), "position_description": p.get("place")})
    return out


def _still(e: dict) -> bool:
    return e["speed"] is None or e["speed"] <= gr.STILL_KMH


def trailing_start(evs: list[dict]) -> Optional[int]:
    """Pure. The index where the run of standing still that reaches the end of the data begins (the night, or the stop the truck is
    in right now) -- gps_routes.event_stops leaves that run out; a trip ends where it begins. None when the data ends moving."""
    i, n = 0, len(evs)
    while i < n:
        if not _still(evs[i]):
            i += 1
            continue
        a, j = (evs[i]["latitude"], evs[i]["longitude"]), i
        while j + 1 < n and _still(evs[j + 1]) and gr.haversine(a, (evs[j + 1]["latitude"], evs[j + 1]["longitude"])) <= gr.STILL_M:
            j += 1
        if j + 1 >= n:
            return i
        i = j + 1
    return None


RESET_KM = 0.5                # the day's count falling by more than this is its midnight reset, not noise
SCALE_GAP_S = 120             # a total and a day count this close in time are the same moment, near enough


def day_scale(pts: list[dict]) -> list[dict]:
    """Pure. Puts a day's points on one km scale ("km" on every point that can have one; the points are changed in place).
    A point has the box's total (a report the collector read) or the km since midnight (a report from Universe's history), never
    both, and a day has them mixed. With any history in the day the scale is the day's count: a total becomes total minus the
    usual difference between a total and the count beside it (the median over the pairs within SCALE_GAP_S). The first minute
    after midnight still carries yesterday's count: everything before the count's last fall has no km. A day with totals only
    keeps the totals. Returns pts."""
    drop = None
    seen = [i for i, p in enumerate(pts) if p.get("day_km") is not None]
    for a, b in zip(seen, seen[1:]):
        if pts[b]["day_km"] < pts[a]["day_km"] - RESET_KM:
            drop = b
    for i, p in enumerate(pts):
        p["km"] = None if (drop is not None and i < drop) else p.get("day_km")
    counted = [i for i, p in enumerate(pts) if p["km"] is not None]
    if not counted:
        if drop is None:
            for p in pts:
                p["km"] = p.get("odometer_km")
        return pts
    diffs = []
    for i, j in zip(range(len(pts)), range(1, len(pts))):
        a, b = pts[i], pts[j]
        if (b["at"] - a["at"]).total_seconds() > SCALE_GAP_S:
            continue
        for tot, cnt in ((a, b), (b, a)):
            if tot.get("odometer_km") is not None and tot["km"] is None and cnt["km"] is not None and (drop is None or min(i, j) >= drop):
                diffs.append(tot["odometer_km"] - cnt["km"])
    if diffs:
        off = sorted(diffs)[len(diffs) // 2]
        for i, p in enumerate(pts):
            if p["km"] is None and p.get("odometer_km") is not None and (drop is None or i >= drop):
                p["km"] = max(0.0, p["odometer_km"] - off)
    return pts


def day_km_of(pts: list[dict]) -> Optional[float]:
    """Pure. The km of a whole day from its scaled points (day_scale): where the day's count stood at the last report -- it starts
    at midnight whenever our own points begin. None for a day with no history in it (totals alone say nothing of the hours before
    the first one), or a figure no truck drives."""
    if not any(p.get("day_km") is not None for p in pts):
        return None
    last = [p["km"] for p in pts if p.get("km") is not None][-1:]
    return last[0] if last and 0 <= last[0] <= MAX_KM_PER_DAY else None


def _odo_km(a: dict, b: dict) -> Optional[float]:
    if a.get("km") is None or b.get("km") is None:
        return None
    km = b["km"] - a["km"]
    return km if 0 <= km <= gr.MAX_TRIP_KM else None


def _top_speed(leg: list[dict]) -> Optional[int]:
    speeds = [p["speed_kmh"] for p in leg if p.get("speed_kmh") is not None]
    return int(round(max(speeds))) if speeds else None


def _idle_s(leg: list[dict]) -> Optional[int]:
    """Seconds of a trip the engine ran while the truck stood (a red light, a gate): from each such report to the next one."""
    if not has_engine(leg):
        return None
    return int(sum((b["at"] - a["at"]).total_seconds() for a, b in zip(leg, leg[1:])
                   if a.get("engine_on") and a.get("speed_kmh") is not None and a["speed_kmh"] <= gr.STILL_KMH))


def trips_of(pts: list[dict], stops: list[dict], vehicle_id: str, day: date, geos: list[dict]) -> list[dict]:
    """Pure. The driving between the stops, as cartrack_trips rows: from the day's first point (or the end of a stop) to the start
    of the next stop, the last one to where the truck came to rest. A stop ends at the first report away from it, so the trip
    after it is timed from that report -- but its km is counted from the last report at the stop, or the first few hundred metres
    of every trip would be nobody's. km is the odometer's (the points' "km", see day_scale), or the way along the points without it. A stretch that did
    not move the truck (GPS jitter in the yard) is not a trip. The top speed and the idling (engine on, standing) are from the
    history's own speed and ignition; None for a trip none of whose points has them."""
    if len(pts) < 2:
        return []
    evs = events_of(pts)
    tail = trailing_start(evs)
    end = pts[tail]["at"] if tail is not None else pts[-1]["at"]
    spans, cur, after_stop = [], pts[0]["at"], False
    for s in stops:
        a, b = gr.parse_ts(s.get("start_ts")), gr.parse_ts(s.get("end_ts"))
        if not a or not b:
            continue
        if a > cur:
            spans.append((cur, a, after_stop))
        cur, after_stop = max(cur, b), True
    if end > cur:
        spans.append((cur, end, after_stop))
    out = []
    for t0, t1, after in spans:
        leg = [p for p in pts if t0 <= p["at"] <= t1]
        if len(leg) < 2:
            continue
        a, b = leg[0], leg[-1]
        stood = [p for p in pts if p["at"] < t0][-1:] if after else []      # the last report at the stop it left
        km = _odo_km((stood or [a])[0], b)
        if km is None:
            way = stood + leg
            km = sum(gr.haversine((x["lat"], x["lng"]), (y["lat"], y["lng"])) for x, y in zip(way, way[1:])) / 1000
        row = {"trip_id": f"{TRIP_PREFIX}{str(vehicle_id)[:8]}-{int(a['at'].timestamp())}", "vehicle_id": vehicle_id, "day": day.isoformat(),
               "start_ts": gr.th_iso(a["at"]), "end_ts": gr.th_iso(b["at"]), "km": round(km, 2),
               "start_lat": a["lat"], "start_lng": a["lng"], "end_lat": b["lat"], "end_lng": b["lng"],
               "start_place": a.get("place"), "end_place": b.get("place"),
               "start_geofence": gr._geofence_near(a["lat"], a["lng"], geos), "end_geofence": gr._geofence_near(b["lat"], b["lng"], geos),
               "idle_s": _idle_s(leg), "max_speed": _top_speed(leg)}
        if gr.is_moving(row):
            out.append(row)
    return out


def build_day(vehicle_id: str, day: date, rows: list[dict], geos: list[dict]) -> dict:
    """Pure. One truck's points of a Thai day -> {"trips": cartrack_trips rows, "track": (encoded, points read, points kept),
    "stops": as cartrack_tracks.stops, "n": points, "km": the day's km when Universe's history says it (day_km_of), "engine": does
    the day know the ignition (then a stop's engine_on_min is real; else it is None)}. geos = the known geofences as trip-shaped
    rows (geofences())."""
    pts = day_scale(clean_points(rows))
    evs = events_of(pts)
    stops = gr.event_stops(evs, geos) or []
    engine = has_engine(pts)
    if not engine:
        for s in stops:
            s["engine_on_min"] = None                  # unknown, not zero: a day with no ignition in it
    return {"trips": trips_of(pts, stops, vehicle_id, day, geos), "track": gr.track_of(evs), "stops": stops, "n": len(pts), "km": day_km_of(pts),
            "engine": engine}


def km_row(vehicle_id: str, day: date, before: Optional[dict], last: Optional[dict]) -> Optional[dict]:
    """Pure. The night's km_readings row: the odometer of the day's last point minus that of the last point before the day (as
    cartrack.km_rows: start = the day after the earlier one, so a box back from silence gets one row over the days it missed).
    None without both, when the count went back (a box swapped) or jumped more than MAX_KM_PER_DAY a day."""
    if not before or not last or before.get("odometer_km") is None or last.get("odometer_km") is None:
        return None
    d0 = _at(before).astimezone(THAI_TZ).date()
    days = (day - d0).days
    if days <= 0:
        return None
    km = float(last["odometer_km"]) - float(before["odometer_km"])
    if km < 0 or km > MAX_KM_PER_DAY * days:
        return None
    return {"vehicle_id": vehicle_id, "kind": "gps", "start_date": (d0 + timedelta(days=1)).isoformat(), "end_date": day.isoformat(),
            "km": int(round(km)), "notes": KM_NOTE}


def day_km_row(vehicle_id: str, day: date, km: Optional[float]) -> Optional[dict]:
    """Pure. The night's km_readings row from the day's own count (build_day's "km"), for a day km_row cannot do: no total before
    it (the days before the collector existed, and its first day)."""
    if km is None:
        return None
    return {"vehicle_id": vehicle_id, "kind": "gps", "start_date": day.isoformat(), "end_date": day.isoformat(), "km": int(round(km)), "notes": KM_NOTE}


def live_rows(devices: list[dict], vehicles: list[dict], now: datetime) -> list[dict]:
    """Pure. universe_devices rows -> the live map's rows (as gps_routes.live_rows, + "gps": "universe"). ignition is None: the
    page says "จอด", not "ดับเครื่อง". A report older than STALE_MIN is not moving."""
    by = {v.get("id"): v for v in vehicles}
    out = []
    for r in devices:
        v = by.get(r.get("vehicle_id"))
        seen = gr.parse_ts(r.get("gps_ts"))
        if not v or not seen or not gr._valid(r.get("lat"), r.get("lng")):
            continue
        fresh = 0 <= (now - seen).total_seconds() <= STALE_MIN * 60 or seen > now
        speed = (gr._num(r.get("speed_kmh")) or 0.0) if fresh else 0.0
        out.append({"vehicle_id": v.get("id"), "truck": v.get("vehicle_number"), "branch": v.get("branch"), "plate": v.get("plate_number"),
                    "lat": float(r["lat"]), "lng": float(r["lng"]), "speed": round(speed), "ignition": None,
                    "moving": speed >= gr.MOVING_KMH, "event_ts": gr.th_iso(seen), "address": place_of(r.get("address")),
                    "silent": (now.astimezone(THAI_TZ).date() - seen.astimezone(THAI_TZ).date()).days > cartrack.SILENT_DAYS,
                    "box_off": None, "gps": "universe"})
    return out


def merge_live(cartrack_rows: list[dict], universe_rows: list[dict]) -> list[dict]:
    """Pure. One row a truck: Cartrack's unless its box is silent or switched off and Universe has the truck."""
    uni = {r["vehicle_id"]: r for r in universe_rows}
    out = []
    for r in cartrack_rows:
        if r["vehicle_id"] in uni and not (r.get("silent") or r.get("box_off")):
            uni.pop(r["vehicle_id"])
        if r["vehicle_id"] not in uni:
            out.append(r)
    out += list(uni.values())
    out.sort(key=lambda x: (str(x["branch"] or ""), int(x["truck"]) if str(x["truck"] or "").isdigit() else 999, str(x["truck"] or "")))
    return out


# ------------------------------------------------------------------ the database (I/O)
_probe = {"at": 0.0, "ok": False}


def has_v133() -> bool:
    """True once schema_v133.sql has run (probed; a yes is kept, a no is asked again after 30 s)."""
    from app import supabase
    if _probe["ok"]:
        return True
    now = time.time()
    if now - _probe["at"] < 30:
        return False
    try:
        supabase.select("universe_devices", {"select": "device_id", "limit": "1"})
        ok = True
    except supabase.SupabaseError:
        ok = False
    _probe.update(at=now, ok=ok)
    return ok


def _day_window(day: date) -> tuple[str, str]:
    """The Thai day as two UTC instants ("2026-12-21T17:00:00Z"): no "+" or space for a query string to trip on."""
    a = datetime(day.year, day.month, day.day, tzinfo=THAI_TZ).astimezone(timezone.utc)
    return a.strftime("%Y-%m-%dT%H:%M:%SZ"), (a + timedelta(days=1)).strftime("%Y-%m-%dT%H:%M:%SZ")


def load_points(vehicle_id: str, day: date) -> list[dict]:
    from app import supabase
    lo, hi = _day_window(day)
    return supabase.select_all("universe_points", {"select": "gps_ts,lat,lng,odometer_km,day_km,address,engine_on,speed_kmh", "vehicle_id": f"eq.{vehicle_id}",
                                                   "gps_ts": [f"gte.{lo}", f"lt.{hi}"], "order": "gps_ts.asc"})   # the key twice: both must hold


def _device_rows() -> list[dict]:
    from app import supabase
    return supabase.select("universe_devices", {"select": "*", "order": "device_id.asc"})


_geo = {"at": 0.0, "rows": None}


def geofences(strict: bool = False) -> list[dict]:
    """The owner's Fleetweb geofences (the two plants, a few shops) as trip-shaped rows for gps_routes._geofence_near: each name at
    the middle of where Cartrack's trips of the last GEO_DAYS ended in it. Universe has no geofences, and without them every hour
    a truck stands at its own plant would be a "long stop". Kept a day. strict: an unreadable database raises (a day must not be
    stored without them); otherwise the last list, or none."""
    from app import supabase
    if _geo["rows"] is not None and time.time() - _geo["at"] < GEO_SECONDS:
        return _geo["rows"]
    try:
        since = (cartrack.thai_now().date() - timedelta(days=GEO_DAYS)).isoformat()
        rows = supabase.select_all("cartrack_trips", {"select": "end_geofence,end_lat,end_lng", "day": f"gte.{since}",
                                                      "end_geofence": "not.is.null", "end_lat": "not.is.null", "order": "trip_id.asc"})
    except supabase.SupabaseError:
        if strict:
            raise
        logger.exception("universe: the geofences could not be read")
        return _geo["rows"] or []
    by: dict = {}
    for r in rows:
        if gr._valid(r.get("end_lat"), r.get("end_lng")):
            by.setdefault(r["end_geofence"], []).append((float(r["end_lat"]), float(r["end_lng"])))
    out = [{"end_geofence": name, "end_lat": sorted(p[0] for p in pts)[len(pts) // 2], "end_lng": sorted(p[1] for p in pts)[len(pts) // 2]}
           for name, pts in by.items()]
    if out or _geo["rows"] is None:
        _geo.update(at=time.time(), rows=out)
    return _geo["rows"]


_own = {"at": 0.0, "ids": set()}
OWN_SECONDS = 300             # ... and 30 s while there are none yet (the first round has not written the boxes)


def owned(fresh: bool = False) -> set:
    """The trucks whose days come from here: those with a Universe box, less the ones Cartrack still reports (a cartrack_odometer
    night in the last SILENT_DAYS whose box had reported) -- those keep their Cartrack days. Kept five minutes."""
    from app import supabase
    if not fresh and time.time() - _own["at"] < (OWN_SECONDS if _own["ids"] else 30):
        return _own["ids"]
    if not has_v133():
        return set()
    try:
        ids = {r["vehicle_id"] for r in supabase.select("universe_devices", {"select": "vehicle_id", "order": "device_id.asc"})}
        if ids and cartrack.has_v97():
            since = (cartrack.thai_now().date() - timedelta(days=cartrack.SILENT_DAYS)).isoformat()
            nights = supabase.select_all("cartrack_odometer", {"select": "vehicle_id,day,cartrack_ts", "day": f"gte.{since}",
                                                               "vehicle_id": f"in.({','.join(sorted(ids))})", "order": "day.asc,vehicle_id.asc"})
            ids -= {n["vehicle_id"] for n in nights if not cartrack._silent_on(n)}
    except supabase.SupabaseError:
        logger.exception("universe: the list of trucks could not be read")
        return _own["ids"]
    _own.update(at=time.time(), ids=ids)
    return ids


def owns(vehicle_id: str) -> bool:
    return vehicle_id in owned()


# ------------------------------------------------------------------ the collector (I/O)
_round_lock = threading.Lock()
_state = {"thread": None, "devices": None, "devices_at": 0.0, "devices_wait": DEVICES_EVERY, "auth_until": 0.0, "paused": {},
          "last_round": None, "last_saved": None, "error": None}
_saved: dict = {}             # vehicle id -> the last report kept (loaded from the table on the first round)
_prev: dict = {}              # vehicle id -> the last report read


def _stored_devices(vehicles: list[dict]) -> list[dict]:
    """The boxes as the table last had them: used when Universe's list cannot be asked (the points go on)."""
    by = {v["id"]: v for v in vehicles}
    return [{"device_id": r["device_id"], "province": r.get("province") or "", "plate": r.get("plate") or "", "gps_brand": r.get("gps_brand"),
             "gps_type": r.get("gps_type"), "expires": r.get("expires"), "vehicle": by[r["vehicle_id"]]}
            for r in _device_rows() if r.get("vehicle_id") in by and r.get("province")]


def devices() -> list[dict]:
    """The Universe boxes that are trucks here. Asked from Universe every DEVICES_EVERY; a failed ask keeps the last list (or
    the table's) and is tried again after DEVICES_RETRY. A refused login raises: the round must stop."""
    now = time.monotonic()
    if _state["devices"] is not None and now - _state["devices_at"] < _state["devices_wait"]:
        return _state["devices"]
    vehicles = gr._vehicles()
    try:
        got = match_devices(fetch_devices(), vehicles)
        wait = DEVICES_EVERY if got else DEVICES_RETRY
    except UniverseRefused:
        raise
    except UniverseError as exc:
        logger.warning("universe: the device list failed: %s", exc)
        got = _state["devices"] if _state["devices"] is not None else _stored_devices(vehicles)
        wait = DEVICES_RETRY
    _state.update(devices=got, devices_at=now, devices_wait=wait)
    return got


def _point_row(d: dict, s: dict, read_at: str) -> dict:
    return {"vehicle_id": d["vehicle"]["id"], "device_id": d["device_id"], "gps_ts": gr.th_iso(s["at"]), "lat": s["lat"], "lng": s["lng"],
            "odometer_km": s["odometer_km"], "day_km": s.get("day_km"), "address": s["address"], "gps_status": s["gps_status"], "read_at": read_at,
            "engine_on": s.get("engine_on"), "speed_kmh": s.get("speed_kmh"), "fuel": s.get("fuel")}


def _history_row(d: dict, s: dict, read_at: str) -> dict:
    """A report from Universe's history as a row to MERGE into universe_points: without odometer_km, so a point the collector
    read itself at that very second keeps its total and only gains the day's count, the ignition, the speed and the fuel."""
    row = _point_row(d, s, read_at)
    row.pop("odometer_km")
    return row


def _device_row(d: dict, s: Optional[dict], speed: Optional[float], read_at: str) -> dict:
    row = {"device_id": d["device_id"], "vehicle_id": d["vehicle"]["id"], "plate": d["plate"], "province": d["province"],
           "gps_brand": d["gps_brand"], "gps_type": d["gps_type"], "expires": d["expires"], "read_at": read_at, "updated_at": read_at}
    if s:
        row.update(gps_ts=gr.th_iso(s["at"]), lat=s["lat"], lng=s["lng"], odometer_km=s["odometer_km"], address=s["address"],
                   gps_status=s["gps_status"], speed_kmh=speed)
    return row


def _last_kept(vehicle_id: str) -> Optional[dict]:
    from app import supabase
    got = supabase.select("universe_points", {"select": "gps_ts,lat,lng,odometer_km,gps_status", "vehicle_id": f"eq.{vehicle_id}",
                                              "order": "gps_ts.desc", "limit": "1"})
    if not got or not gr.parse_ts(got[0].get("gps_ts")):
        return None
    r = got[0]
    return {"at": gr.parse_ts(r["gps_ts"]), "lat": float(r["lat"]), "lng": float(r["lng"]), "odometer_km": gr._num(r.get("odometer_km")),
            "address": None, "gps_status": r.get("gps_status")}


def poll(now: Optional[datetime] = None) -> dict:
    """One round: every Universe truck's latest report, the ones worth keeping written to universe_points and each box's latest
    to universe_devices. Returns {"asked", "new", "kept"}. Raises UniverseRefused when the login is refused (the caller rests)."""
    from app import supabase
    now = now or cartrack.thai_now()
    read_at = now.isoformat()
    devs = devices()
    asked = new = refused = 0
    points, states, memo, err = [], [], [], None
    for d in devs:
        vid = d["vehicle"]["id"]
        if _state["paused"].get(d["device_id"], 0.0) > time.monotonic():
            continue
        if asked:
            time.sleep(CALL_GAP)
        asked += 1
        try:
            data = fetch_snapshot(d["device_id"], d["province"])
        except UniverseRefused as exc:
            refused += 1
            _state["paused"][d["device_id"]] = time.monotonic() + DEVICE_BACKOFF
            logger.warning("universe: box %s of #%s refused, resting: %s", d["device_id"], d["vehicle"].get("vehicle_number"), exc)
            err = str(exc)
            continue
        except UniverseError as exc:
            err = str(exc)
            continue
        s = sample_of(data, now)
        if not s:
            continue
        if vid not in _saved:
            _saved[vid] = _last_kept(vid)
        prev = _prev.get(vid)
        keep = decide(_saved[vid], prev, s)
        if prev and s["at"] <= prev["at"]:
            continue                                          # the same report as last minute: nothing to write
        new += 1
        points += [_point_row(d, k, read_at) for k in keep]
        states.append(_device_row(d, s, speed_between(prev, s), read_at))
        memo.append((vid, s, keep))
    if asked and refused == asked:
        raise UniverseRefused(err or "Universe ไม่รับ")        # every box refused: it is the login, not a province
    if points:
        supabase.insert("universe_points", points, on_conflict="vehicle_id,gps_ts", ignore_duplicates=True)
    if states:
        supabase.insert("universe_devices", states, on_conflict="device_id")
    for vid, s, keep in memo:                                 # only once the rows are in: a failed write is tried again next minute
        _prev[vid] = s
        if keep:
            _saved[vid] = keep[-1]
    _state.update(last_round=read_at, error=err)
    if points:
        _state["last_saved"] = read_at
    return {"asked": asked, "new": new, "kept": len(points)}


def _loop() -> None:
    while True:
        t0 = time.monotonic()
        try:
            if configured() and time.monotonic() >= _state["auth_until"] and has_v133() and _round_lock.acquire(blocking=False):
                try:
                    poll()
                finally:
                    _round_lock.release()
                if time.monotonic() >= _state.get("history_next", 0.0):    # at the start (what Universe kept of the time this server
                    _state["history_next"] = time.monotonic() + HISTORY_EVERY_S   # was off), then every HISTORY_EVERY_S
                    threading.Thread(target=_history_run, name="universe-history", daemon=True).start()
        except UniverseRefused as exc:
            _state.update(auth_until=time.monotonic() + AUTH_BACKOFF, error=str(exc))
            logger.warning("universe: refused, nothing asked for %d min: %s", AUTH_BACKOFF // 60, exc)
        except Exception as exc:
            _state["error"] = str(exc) if isinstance(exc, UniverseError) else "บันทึกไม่สำเร็จ"
            logger.exception("universe: the round failed")
        time.sleep(max(5.0, POLL_SECONDS - (time.monotonic() - t0)))


# ------------------------------------------------------------------ Universe's own history (I/O)
_hist_lock = threading.Lock()


def _ms(t: datetime) -> int:
    return int(t.timestamp() * 1000)


def backfill_box(d: dict, stored: dict, now: datetime) -> dict:
    """One box: asks Universe's history from where the last run got to (HISTORY_BACK_DAYS at most) to now, adds what the keep
    rules keep to universe_points (a point already there gains what the history knows of it), and notes the answer on the box's
    row. The last
    HISTORY_PROBE_S are asked first: nothing there while the box is reporting means history is not working for it, and nothing
    more is asked.
    Returns {"rows", "kept", "to", "error"}. A refusal (401) is raised after the note is written: the caller stops the run."""
    from app import supabase
    read_at = now.isoformat()
    floor = now - timedelta(days=HISTORY_BACK_DAYS)
    got_to = gr.parse_ts(stored.get("history_to"))
    start = max(floor, got_to - timedelta(seconds=HISTORY_OVERLAP_S)) if got_to else floor
    probe_from = max(start, now - timedelta(seconds=HISTORY_PROBE_S))
    rows = kept = 0
    newest, err, refused, note = got_to, None, None, {}
    try:
        probe = fetch_history(d["device_id"], d["province"], 2, _ms(probe_from), _ms(now))
        time.sleep(CALL_GAP)
        try:
            pto = fetch_history(d["device_id"], d["province"], 3, _ms(probe_from), _ms(now))
        except UniverseRefused:
            raise
        except UniverseError as exc:
            pto, note["t3_error"] = [], str(exc)
        note.update(history_note(probe, pto, now))
        last = prev = None
        seen = gr.parse_ts(stored.get("gps_ts"))
        quiet = not probe and (seen is None or seen < probe_from)      # the box itself has been silent: older windows may still answer
        todo = [(a, b, None) for a, b in history_windows(start, probe_from)] + [(probe_from, now, probe)] if probe or quiet else []
        for a, b, got in todo:
            if got is None:
                time.sleep(CALL_GAP)
                got = fetch_history(d["device_id"], d["province"], 2, _ms(a), _ms(b))
            smp = history_samples(got, now)
            keep, last, prev = thin(smp, last, prev)
            rows += len(got)
            if keep:
                supabase.insert("universe_points", [_history_row(d, k, read_at) for k in keep], on_conflict="vehicle_id,gps_ts")
                kept += len(keep)
            if smp and (newest is None or smp[-1]["at"] > newest):
                newest = smp[-1]["at"]
    except UniverseRefused as exc:
        err, refused = str(exc), exc
    except UniverseError as exc:
        err = str(exc)
    note.update(asked_from=gr.th_iso(start), rows=rows, kept=kept, error=err)
    supabase.update("universe_devices", {"device_id": f"eq.{d['device_id']}"},
                    {"history_at": read_at, "history_to": gr.th_iso(newest) if newest else None, "history_info": note})
    if refused:
        raise refused
    return {"device_id": d["device_id"], "rows": rows, "kept": kept, "to": gr.th_iso(newest) if newest else None, "error": err}


def backfill(now: Optional[datetime] = None) -> list[dict]:
    """Every Universe truck's history added to the points (see backfill_box). One run at a time. A refused call ends the run:
    the next one is at the next start or the next night, never at once."""
    now = now or cartrack.thai_now()
    out = []
    with _hist_lock:
        devs = _state["devices"] or []
        stored = {r["device_id"]: r for r in _device_rows()}
        for i, d in enumerate(devs):
            if d["device_id"] not in stored:
                continue                                       # its row is written by the first round
            if i:
                time.sleep(CALL_GAP)
            try:
                out.append(backfill_box(d, stored[d["device_id"]], now))
            except UniverseRefused as exc:
                logger.warning("universe: history refused for box %s, run ended: %s", d["device_id"], exc)
                break
    _state["history"] = {"at": now.isoformat(), "boxes": out}
    return out


def _history_run() -> None:
    try:
        got = backfill()
        logger.info("universe history: %s", got)
    except Exception:
        logger.exception("universe: the history run failed")


# ------------------------------------------------------------------ a day, stored (I/O)
def _point_before(vehicle_id: str, day: date) -> Optional[dict]:
    from app import supabase
    got = supabase.select("universe_points", {"select": "gps_ts,odometer_km", "vehicle_id": f"eq.{vehicle_id}", "gps_ts": f"lt.{_day_window(day)[0]}",
                                              "odometer_km": "not.is.null", "order": "gps_ts.desc", "limit": "1"})
    return got[0] if got else None


def roll_day(vehicle_id: str, day: date, geos: Optional[list] = None) -> Optional[dict]:
    """Turns one truck's points of a finished day into its stored day: the trips made here replace the ones stored for it that day,
    the track and stops are upserted, and the day's km goes to km_readings (this module's own row for that night is replaced).
    None when the truck has no point that day."""
    from app import supabase
    rows = load_points(vehicle_id, day)
    if not rows:
        return None
    built = build_day(vehicle_id, day, rows, geofences(strict=True) if geos is None else geos)
    d = day.isoformat()
    supabase.delete("cartrack_trips", {"day": f"eq.{d}", "vehicle_id": f"eq.{vehicle_id}", "trip_id": f"like.{TRIP_PREFIX}*"})
    if built["trips"]:
        supabase.insert("cartrack_trips", built["trips"], on_conflict="trip_id")
    enc, n_raw, n = built["track"]
    supabase.insert("cartrack_tracks", [{"vehicle_id": vehicle_id, "day": d, "points": enc, "n_raw": n_raw, "n": n, "stops": built["stops"],
                                         "read_at": datetime.now(THAI_TZ).isoformat()}], on_conflict="vehicle_id,day")
    with_odo = [r for r in rows if r.get("odometer_km") is not None]
    km = km_row(vehicle_id, day, _point_before(vehicle_id, day), with_odo[-1] if with_odo else None) or day_km_row(vehicle_id, day, built["km"])
    supabase.delete("km_readings", {"kind": "eq.gps", "notes": f"eq.{KM_NOTE}", "vehicle_id": f"eq.{vehicle_id}", "end_date": f"eq.{d}"})
    if km:
        supabase.insert("km_readings", [km])
    return {"vehicle_id": vehicle_id, "day": d, "points": built["n"], "trips": len(built["trips"]), "stops": len(built["stops"]),
            "km": km["km"] if km else None}


def _engine_came_later(vehicle_id: str, day: date) -> bool:
    """Has a point of that day the ignition now? Asked only for a stored day whose stops do not say it."""
    from app import supabase
    lo, hi = _day_window(day)
    return bool(supabase.select("universe_points", {"select": "gps_ts", "vehicle_id": f"eq.{vehicle_id}", "gps_ts": [f"gte.{lo}", f"lt.{hi}"],
                                                    "engine_on": "not.is.null", "limit": "1"}))


def roll(today: Optional[date] = None) -> list[dict]:
    """Every owned truck's finished days of the last CATCHUP_DAYS that are not stored yet (yesterday, most nights) -- and a stored
    day whose stops do not say the ignition although its points now do (Universe's history came after the day was made): made again."""
    from app import supabase
    today = today or cartrack.thai_now().date()
    ids = sorted(owned(fresh=True))
    if not ids or not gr.has_v114():
        return []
    since = today - timedelta(days=CATCHUP_DAYS)
    have = {(r["vehicle_id"], str(r["day"])[:10]): knows_engine(r.get("stops")) for r in supabase.select_all(
        "cartrack_tracks", {"select": "vehicle_id,day,stops", "vehicle_id": f"in.({','.join(ids)})", "day": f"gte.{since.isoformat()}",
                            "order": "vehicle_id.asc,day.asc"})}
    geos = geofences(strict=True)
    out = []
    for vid in ids:
        for back in range(CATCHUP_DAYS, 0, -1):
            day = today - timedelta(days=back)
            key = (vid, day.isoformat())
            if key not in have or (have[key] is False and _engine_came_later(vid, day)):
                got = roll_day(vid, day, geos)
                if got:
                    out.append(got)
    return out


_roll = {"day": None, "tried": 0.0}
_roll_lock = threading.Lock()


def _roll_run(today: date) -> None:
    if not _roll_lock.acquire(blocking=False):
        return
    try:
        try:
            backfill()                                         # yesterday's gaps first, so the day is made from all there is
        except Exception:
            logger.exception("universe: the history before the night's run failed")
        got = roll(today)
        _roll["day"] = today.isoformat()
        if got:
            logger.info("universe days stored: %s", got)
    except Exception:
        logger.exception("universe: storing the days failed")
    finally:
        _roll_lock.release()


def job(now: Optional[datetime] = None) -> bool:
    """The scheduler's hook (app/mgr_jobs.tick, every minute): starts the once-a-minute collector (once), and after ROLL_AT turns
    yesterday into a stored day, in its own thread. Never raises. True when the day run was started."""
    try:
        if not configured():
            return False
        if _state["thread"] is None:
            _state["thread"] = threading.Thread(target=_loop, name="universe-gps", daemon=True)
            _state["thread"].start()
            logger.info("universe gps: collector started")
        now = now or cartrack.thai_now()
        if (now.hour, now.minute) < ROLL_AT or _roll["day"] == now.date().isoformat() or _roll_lock.locked():
            return False
        if _roll["tried"] and time.monotonic() - _roll["tried"] < ROLL_RETRY:
            return False
        if not has_v133():
            return False
        _roll["tried"] = time.monotonic()
        threading.Thread(target=_roll_run, args=(now.date(),), name="universe-days", daemon=True).start()
        return True
    except Exception:
        logger.exception("universe job failed to start")
        return False


# ------------------------------------------------------------------ for the pages (I/O)
_live = {"at": 0.0, "rows": []}
_live_lock = threading.Lock()


def live(vehicles: list[dict], now: datetime) -> list[dict]:
    """The live map's rows of the owned trucks, from universe_devices (Universe is not asked; kept LIVE_SECONDS). Never raises:
    trouble here must not take Cartrack's trucks off the map."""
    try:
        if not configured() or not has_v133():
            return []
        with _live_lock:
            if time.monotonic() - _live["at"] >= LIVE_SECONDS:
                _live.update(at=time.monotonic(), rows=_device_rows())
            rows = _live["rows"]
        mine = owned()
        return live_rows([r for r in rows if r.get("vehicle_id") in mine], vehicles, now)
    except Exception:
        logger.exception("universe: the live rows failed")
        return []


def knows_engine(stops: Optional[list]) -> Optional[bool]:
    """Pure. Do a day's stored stops carry the ignition (engine_on_min a number, not None)? None for a day with no stop to say."""
    return any(s.get("engine_on_min") is not None for s in stops) if stops else None


def day_parts(vehicle_id: str, day: date, today: date, ready: bool) -> tuple[list[dict], str, Optional[list], str]:
    """(trips, encoded track, stops, source) of an owned truck's day for gps_routes.day: a finished day from the stored tables
    ("stored"; made and stored now if the night's run has not got to it), today from the points every time ("universe")."""
    from app import supabase
    if day < today and ready:
        if not supabase.select("cartrack_tracks", {"select": "day", "vehicle_id": f"eq.{vehicle_id}", "day": f"eq.{day.isoformat()}"}):
            try:
                roll_day(vehicle_id, day)
            except supabase.SupabaseError:
                logger.exception("universe: storing %s of %s failed", day, vehicle_id)
        got = gr.load_day(vehicle_id, day)
        if got is not None and (got[0] or got[1]):
            return got[0], got[1], got[2] or [], "stored"
    built = build_day(vehicle_id, day, load_points(vehicle_id, day), geofences())
    return built["trips"], built["track"][0], built["stops"], "universe"


def status() -> dict:
    """GET /api/universe/status (the ตั้งค่า card): is it set up, which trucks, each one's latest report, since when points are
    kept, when the collector last ran and what it last tripped on. The database and this process only -- Universe is not asked."""
    from app import supabase
    out = {"configured": configured(), "ready": False, "trucks": [], "first_point": None, "last_round": _state["last_round"],
           "error": _state["error"], "resting": _state["auth_until"] > time.monotonic(), "every_s": POLL_SECONDS}
    if not has_v133():
        return out
    by = {v["id"]: v for v in gr._vehicles()}
    mine = owned()
    for r in _device_rows():
        v = by.get(r.get("vehicle_id")) or {}
        out["trucks"].append({"vehicle_id": r.get("vehicle_id"), "truck": v.get("vehicle_number"), "branch": v.get("branch"),
                              "plate": v.get("plate_number"), "gps_ts": gr.th_iso(r.get("gps_ts")), "odometer_km": gr._num(r.get("odometer_km")),
                              "expires": r.get("expires"), "days_here": r.get("vehicle_id") in mine,
                              "history_at": gr.th_iso(r.get("history_at")), "history_to": gr.th_iso(r.get("history_to")),
                              "history_rows": (r.get("history_info") or {}).get("rows"), "history_error": (r.get("history_info") or {}).get("error")})
    out["trucks"].sort(key=lambda t: (str(t["branch"] or ""), int(t["truck"]) if str(t["truck"] or "").isdigit() else 999))
    first = supabase.select("universe_points", {"select": "gps_ts", "order": "gps_ts.asc", "limit": "1"})
    out.update(ready=True, first_point=gr.th_iso(first[0]["gps_ts"]) if first else None)
    return out
