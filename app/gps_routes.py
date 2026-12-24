"""
เส้นทางรถ (GPS) -- owner, 7 Dec 2026: "yes" to a live map of all trucks, each truck's day drawn over its usual route with numbered
stops and a Street View link per stop, and a home to-do for the long stops and the stops off the usual route. It answers the question
the nightly km (app/cartrack.py) cannot: "does he stop for long?", and the trucks said to take ice somewhere else.

What the live Cartrack account taught (7 Dec 2026, the probe this replaces):
  * GET /trips with plain start_timestamp / end_timestamp gives the trips ready-made -- of EVERY vehicle the HQ login sees (~90, ~16
    of them ours; the registration parameter is ignored), 1,207 on 06/12/2026, so two pages of 1,000. A trip is one ignition cycle:
    start/end time, place, the owner's own Fleetweb geofence, km, idle, top speed.
  * GET /vehicles/{registration}/events gives one truck's raw positions (~2,455 on a day, three pages) -- the track drawn on the map.
  * Both page Laravel-style (meta.current_page / last_page); limit=1000 works, nothing bigger. About one call a second is allowed, so
    every call here goes through _get(), which keeps them 1.1 s apart whoever makes them.
  * Times come back in Thai time (+07); a day is a Thai day, and a trip belongs to the day it started.

Every night after 02:00 yesterday is fetched and stored (cartrack_trips, a slimmed track in cartrack_tracks, the day marked in
cartrack_days); then, one day every two minutes, the past is filled in as far back as Cartrack keeps it (job(), from
app/mgr_jobs.tick). The driver details Cartrack sends with a vehicle or a trip (names, ID card, licence, phone) are never stored or
returned. The stop rules and the usual route are pure functions, unit-tested (tests/test_gps_routes.py).
"""
import logging
import math
import re
import threading
import time
from datetime import date, datetime, timedelta
from typing import Callable, Optional
from urllib.parse import quote

from app import cartrack
from app.cartrack import THAI_TZ, CartrackError

logger = logging.getLogger(__name__)

# the stop rules (owner, 7 Dec 2026)
MOVING_KM = 0.5               # a trip this long or longer moved the truck ...
MOVING_M = 300                # ... or one whose start and end are this far apart; the rest are ignition cycles while parked
MAX_TRIP_KM = 1000            # more in one trip is a box swapped or a reset, not driving
LONG_STOP_MIN = 45            # a stop this long, not at one of the owner's geofences, is "long"
# Stops come from the box's positions, not from Cartrack's trips (7 Dec 2026, #5 on 06/12: a trip is ignition on -> off, and a
# delivery truck keeps its engine running at the shops -- one "trip" 05:42-11:02 held every shop of the morning)
STILL_KMH = 3                 # this slow or slower is standing (GPS speed jitters around 0-2 when parked)
STILL_M = 60                  # ... and within this of where it stopped (GPS jitter)
STOP_MIN = 3                  # standing still shorter than this is traffic, not a stop
MERGE_MIN = 2                 # two stops this close in time ...
MERGE_M = 150                 # ... and place are one (the truck moved along the shop front)
GEOFENCE_M = 300              # a stop this near a trip end Cartrack named after a geofence is at that geofence
HOME_WORD = "โรงน้ำแข็ง"        # a geofence with this in its name is one of our plants
CELL_DEG = 0.003              # the usual-route grid: about 300 m
USUAL_DAYS = 30               # the usual route = the truck's stored tracks of this many days before
USUAL_MIN_DAYS = 7            # fewer days of history than this: "off the usual route" is not judged (null)
USUAL_MIN_VISITS = 3          # a cell is on the usual route when the truck went through it on this many different days
SLIM_M = 25                   # a stored track keeps a point only this far from the last one kept
USUAL_SLIM_M = 100            # ... and the usual route is drawn coarser still
MOVING_KMH = 5                # the live map: a truck this fast is moving
# Cartrack
PAGE_LIMIT = 1000
MAX_PAGES = 20                # a page parameter that does not work must not loop forever
CALL_GAP = 1.1                # seconds between two calls to Cartrack (about 60 a minute allowed)
LIVE_SECONDS = 15             # the live map's answer is kept this long: several open pages ask Cartrack once
TODAY_SECONDS = 120           # today's day view (asked from Cartrack, never stored) is kept this long per truck
# the nightly job and the backfill
NIGHT_HOUR = 2                # yesterday is fetched after 02:00 Thai time: the last truck is long back
BACKFILL_EVERY = 120          # one older day at most every two minutes
EMPTY_RUN = 21                # this many fetched days in a row with no trips of ours = Cartrack keeps nothing older
FLOOR = date(2024, 1, 1)      # and never further back than this
GIVE_UP = 5                   # a day Cartrack fails on this many times stops the backfill (the reason is shown)
DAYS_LISTED = 60              # the date strip of the day view
# The trucks with Universe's box (owner, 22 Dec 2026; app/universe.py): their days are made from the points the app collects itself
# and kept in the same tables, with a trip_id that starts with this -- Cartrack's own trip ids are numbers, so a Cartrack day
# written again never touches them.
UNIVERSE_TRIP = "u"


# ------------------------------------------------------------------ small pure helpers
def _num(x) -> Optional[float]:
    if isinstance(x, bool) or x is None:
        return None
    try:
        f = float(x)
    except (TypeError, ValueError):
        return None
    return f if math.isfinite(f) else None


def _valid(lat, lng) -> bool:
    lat, lng = _num(lat), _num(lng)
    return lat is not None and lng is not None and lat != 0 and lng != 0 and abs(lat) <= 90 and abs(lng) <= 180


def parse_ts(value) -> Optional[datetime]:
    """Cartrack's "2026-12-06 00:04:10+07" or the database's "2026-12-05T17:04:10+00:00" -> an aware datetime (no zone = Thai)."""
    if not value:
        return None
    s = str(value).strip().replace(" ", "T", 1).replace("Z", "+00:00")
    if re.search(r"[+-]\d\d$", s):
        s += ":00"
    try:
        dt = datetime.fromisoformat(s)
    except ValueError:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=THAI_TZ)


def th_iso(value) -> Optional[str]:
    """Any timestamp -> ISO 8601 in Thai time ("2026-12-06T00:04:10+07:00"): what the page shows and what is stored."""
    dt = parse_ts(value)
    return dt.astimezone(THAI_TZ).isoformat() if dt else None


def haversine(a, b) -> float:
    """Metres between two (lat, lng)."""
    la1, lo1, la2, lo2 = map(math.radians, (a[0], a[1], b[0], b[1]))
    h = math.sin((la2 - la1) / 2) ** 2 + math.cos(la1) * math.cos(la2) * math.sin((lo2 - lo1) / 2) ** 2
    return 2 * 6_371_000 * math.asin(min(1.0, math.sqrt(h)))


# ------------------------------------------------------------------ Google's encoded polyline (precision 5)
# The track of a day is ~2,455 positions; stored as an encoded polyline it is a short text the map draws as it is.
def _round5(x: float) -> int:
    return int(math.floor(x * 1e5 + 0.5))          # as JavaScript's Math.round, which Google's own encoder uses


def _enc(v: int) -> str:
    v = ~(v << 1) if v < 0 else v << 1
    out = []
    while v >= 0x20:
        out.append(chr((0x20 | (v & 0x1F)) + 63))
        v >>= 5
    out.append(chr(v + 63))
    return "".join(out)


def encode_polyline(points) -> str:
    out, plat, plng = [], 0, 0
    for lat, lng in points:
        la, ln = _round5(lat), _round5(lng)
        out.append(_enc(la - plat) + _enc(ln - plng))
        plat, plng = la, ln
    return "".join(out)


def decode_polyline(text: str) -> list[tuple[float, float]]:
    """The points of an encoded polyline; a broken tail is dropped, never raised on."""
    pts, i, lat, lng, n = [], 0, 0, 0, len(text or "")
    while i < n:
        vals = []
        for _ in range(2):
            shift = result = 0
            while True:
                if i >= n:
                    return pts
                b = ord(text[i]) - 63
                i += 1
                result |= (b & 0x1F) << shift
                shift += 5
                if b < 0x20:
                    break
            vals.append(~(result >> 1) if result & 1 else result >> 1)
        lat += vals[0]
        lng += vals[1]
        pts.append((round(lat / 1e5, 5), round(lng / 1e5, 5)))
    return pts


def slim(points, min_m: float) -> list[tuple[float, float]]:
    """Points with no position (0 or missing) dropped, and a point kept only when it is min_m or more from the last one kept -- a
    parked truck's hundreds of reports become one point. The last point is always kept (where the day ended)."""
    good = [(float(p[0]), float(p[1])) for p in points if p and len(p) >= 2 and _valid(p[0], p[1])]
    if not good:
        return []
    out = [good[0]]
    for p in good[1:]:
        if haversine(out[-1], p) >= min_m:
            out.append(p)
    if out[-1] != good[-1]:
        out.append(good[-1])
    return out


# ------------------------------------------------------------------ a Cartrack trip -> our row
def _coords(c) -> tuple[Optional[float], Optional[float]]:
    if isinstance(c, dict) and _valid(c.get("latitude"), c.get("longitude")):
        return _num(c["latitude"]), _num(c["longitude"])
    return None, None


def _int(x) -> Optional[int]:
    f = _num(x)
    return int(round(f)) if f is not None else None


def trip_km(raw: dict) -> Optional[float]:
    """Cartrack's trip_distance, read as km -- checked against the box's odometer (metres): if the figure is nearer the odometer's
    difference when read as metres, it was metres."""
    # The box's own odometer (metres) first: it is what the nightly km adds up (#5 on 06/12: the trips' odometers made the day's 124
    # km, while trip_distance said "100" for each five-minute ignition cycle at the plant). trip_distance only without odometers.
    td = _num(raw.get("trip_distance"))
    o1, o2 = _num(raw.get("start_odometer")), _num(raw.get("end_odometer"))
    if o1 and o2 and o2 >= o1 and (o2 - o1) / 1000 <= MAX_TRIP_KM:
        return round((o2 - o1) / 1000, 2)
    if td is None:
        return None
    return round(min(max(td, 0.0), MAX_TRIP_KM), 2)


def trip_row(raw: dict, vehicle_id: str) -> Optional[dict]:
    """One /trips row as a cartrack_trips row (the driver's name is not kept). None without a trip id or a start time."""
    start = parse_ts(raw.get("start_timestamp"))
    if raw.get("trip_id") in (None, "") or not start:
        return None
    s_lat, s_lng = _coords(raw.get("start_coordinates"))
    e_lat, e_lng = _coords(raw.get("end_coordinates"))
    return {"trip_id": str(raw["trip_id"]), "vehicle_id": vehicle_id, "day": start.astimezone(THAI_TZ).date().isoformat(),
            "start_ts": th_iso(start), "end_ts": th_iso(raw.get("end_timestamp")), "km": trip_km(raw),
            "start_lat": s_lat, "start_lng": s_lng, "end_lat": e_lat, "end_lng": e_lng,
            "start_place": (raw.get("start_location") or None), "end_place": (raw.get("end_location") or None),
            "start_geofence": (raw.get("start_geofence_name") or None), "end_geofence": (raw.get("end_geofence_name") or None),
            "idle_s": _int(raw.get("idle_time_seconds")), "max_speed": _int(raw.get("max_speed"))}


def assign(raw_trips: list[dict], regs: dict, day: date) -> dict:
    """Pure. Cartrack's trips of every vehicle on the account -> {our vehicle id: [trip rows of `day`]}, by Cartrack's vehicle id,
    then the registration, then the plate's core (as cartrack.match). regs = reg_map(). A trip that started the day before is not
    this day's."""
    by_cid = {str(v.get("cartrack_id")): v for v in regs.values() if v.get("cartrack_id") is not None}
    # only the fullest core of each plate (as cartrack.match): "สบ 84-4607" also holds the province piece "สบ84", which another HQ
    # vehicle's plate can share
    by_core = {}
    for reg, v in regs.items():
        c = cartrack.core_plate(reg)
        if c:
            by_core.setdefault(c, v)
    out: dict = {}
    for r in raw_trips:
        if r.get("vehicle_id") not in (None, "") and by_cid:
            v = by_cid.get(str(r.get("vehicle_id")))      # Cartrack's own id says whose trip it is: not one of ours -> skipped
        else:
            v = regs.get(cartrack.plate_of(r)) or by_core.get(cartrack.core_plate(cartrack.plate_of(r)))
        if not v:
            continue
        row = trip_row(r, v["id"])
        if row and row["day"] == day.isoformat():
            out.setdefault(v["id"], []).append(row)
    for rows in out.values():
        rows.sort(key=lambda t: t["start_ts"])
    return out


def track_of(events: list[dict]) -> tuple[str, int, int]:
    """Pure. One truck's events of a day -> (encoded slimmed track, positions sent, points kept)."""
    pts = []
    for e in events:
        loc = e.get("location") if isinstance(e.get("location"), dict) else {}
        lat, lng = e.get("latitude", loc.get("latitude")), e.get("longitude", loc.get("longitude"))
        at = parse_ts(e.get("event_ts"))
        if at and _valid(lat, lng):
            pts.append((at, float(lat), float(lng)))
    pts.sort(key=lambda p: p[0])
    kept = slim([(la, ln) for _, la, ln in pts], SLIM_M)
    return encode_polyline(kept), len(pts), len(kept)


def _geofence_near(lat, lng, trips: list[dict]) -> Optional[str]:
    """The name of the owner's geofence a trip started or ended in, nearest to (lat, lng) within GEOFENCE_M."""
    best = None
    for t in trips:
        for end in ("start", "end"):
            g, la, ln = t.get(f"{end}_geofence"), _num(t.get(f"{end}_lat")), _num(t.get(f"{end}_lng"))
            if g and _valid(la, ln):
                m = haversine((lat, lng), (la, ln))
                if m <= GEOFENCE_M and (best is None or m < best[0]):
                    best = (m, g)
    return best[1] if best else None


def event_stops(events: list[dict], trips: list[dict]) -> Optional[list[dict]]:
    """Pure. One truck's events of a day -> its stops as stored (cartrack_tracks.stops): the truck standing within STILL_M of one
    spot, at STILL_KMH or slower, for STOP_MIN or longer -- from its positions, not from the box's MOTION_END events (#5 on 06/12 sent
    those only around the ignition: a morning of shops came out as no stop at all). Two stops MERGE_MIN / MERGE_M apart are one;
    engine_on_min = the part of it the ignition was on. Standing still to the end of the data is the night, not a stop (the day's
    first and last trips cut the rest, in stops_of). None with fewer than two positions."""
    pts = []
    for e in events:
        at, lat, lng = parse_ts(e.get("event_ts")), e.get("latitude"), e.get("longitude")
        if at and _valid(lat, lng):
            pts.append({"at": at, "ll": (float(lat), float(lng)), "v": _num(e.get("speed")), "ign": bool(e.get("ignition")),
                        "place": e.get("position_description") or None})
    pts.sort(key=lambda p: p["at"])
    if len(pts) < 2:
        return None
    still = lambda p: p["v"] is None or p["v"] <= STILL_KMH
    raw, i = [], 0
    while i < len(pts):
        a = pts[i]
        if not still(a):
            i += 1
            continue
        j = i
        while j + 1 < len(pts) and still(pts[j + 1]) and haversine(a["ll"], pts[j + 1]["ll"]) <= STILL_M:
            j += 1
        if j + 1 >= len(pts):
            break                                             # still standing when the data ends: the night
        on = sum((pts[k + 1]["at"] - pts[k]["at"]).total_seconds() for k in range(i, j + 1) if pts[k]["ign"])
        raw.append({"start": a["at"], "end": pts[j + 1]["at"], "on": on, "lat": a["ll"][0], "lng": a["ll"][1],
                    "place": next((pts[k]["place"] for k in range(i, j + 1) if pts[k]["place"]), None)})
        i = j + 1
    merged: list[dict] = []
    for r in raw:
        p = merged[-1] if merged else None
        if p and (r["start"] - p["end"]).total_seconds() <= MERGE_MIN * 60 and haversine((p["lat"], p["lng"]), (r["lat"], r["lng"])) <= MERGE_M:
            p["on"] += r["on"] + (r["start"] - p["end"]).total_seconds()   # it rolled along the shop front: the engine was on
            p["end"] = r["end"]
            continue
        merged.append(dict(r))
    return [{"start_ts": th_iso(r["start"]), "end_ts": th_iso(r["end"]), "lat": r["lat"], "lng": r["lng"], "place": r["place"],
             "geofence": _geofence_near(r["lat"], r["lng"], trips), "engine_on_min": int(round(r["on"] / 60))}
            for r in merged if (r["end"] - r["start"]).total_seconds() >= STOP_MIN * 60]


def finish_stops(raw: list[dict], cells: Optional[set]) -> list[dict]:
    """Pure. Stored stops -> the day view's: numbered, minutes, long, home, off the usual route."""
    out = []
    for r in raw:
        a, b = parse_ts(r.get("start_ts")), parse_ts(r.get("end_ts"))
        if not a or not b:
            continue
        minutes = max(0, int(round((b - a).total_seconds() / 60)))
        g = r.get("geofence") or None
        s = {"n": len(out) + 1, "start_ts": th_iso(a), "end_ts": th_iso(b), "minutes": minutes, "lat": _num(r.get("lat")),
             "lng": _num(r.get("lng")), "place": r.get("place") or None, "geofence": g, "engine_on_min": _int(r.get("engine_on_min")) or 0,
             "long": minutes >= LONG_STOP_MIN and not g, "home": bool(g and HOME_WORD in g)}
        s["off_route"] = off_route(s, cells)
        out.append(s)
    return out


# ------------------------------------------------------------------ the stop rules (pure)
def is_moving(t: dict) -> bool:
    km = _num(t.get("km")) or 0.0
    if km >= MOVING_KM:
        return True
    a, b = (t.get("start_lat"), t.get("start_lng")), (t.get("end_lat"), t.get("end_lng"))
    return _valid(*a) and _valid(*b) and haversine((float(a[0]), float(a[1])), (float(b[0]), float(b[1]))) > MOVING_M


def _secs(t: dict) -> float:
    a, b = parse_ts(t.get("start_ts")), parse_ts(t.get("end_ts"))
    return max(0.0, (b - a).total_seconds()) if a and b else 0.0


def cell(lat: float, lng: float) -> tuple[int, int]:
    return int(math.floor(lat / CELL_DEG + 0.5)), int(math.floor(lng / CELL_DEG + 0.5))


def usual_cells(days: list) -> Optional[set]:
    """Pure. days = one list of (lat, lng) per earlier day (its track). The cells the truck went through on USUAL_MIN_VISITS or more
    different days; None when fewer than USUAL_MIN_DAYS days have a track (not enough to say what is usual)."""
    days = [d for d in days if d]
    if len(days) < USUAL_MIN_DAYS:
        return None
    count: dict = {}
    for pts in days:
        for c in {cell(la, ln) for la, ln in pts if _valid(la, ln)}:
            count[c] = count.get(c, 0) + 1
    return {c for c, n in count.items() if n >= USUAL_MIN_VISITS}


def off_route(stop: dict, cells: Optional[set]) -> Optional[bool]:
    """True when neither the stop's cell nor any of its 8 neighbours is on the usual route. Never at a geofence (the owner named those
    places himself); None when the history is too short or the stop has no position."""
    if stop.get("geofence"):
        return False
    if cells is None:
        return None
    if not _valid(stop.get("lat"), stop.get("lng")):
        return None
    c0, c1 = cell(float(stop["lat"]), float(stop["lng"]))
    return not any((c0 + dx, c1 + dy) in cells for dx in (-1, 0, 1) for dy in (-1, 0, 1))


def stops_of(trips: list[dict], cells: Optional[set] = None, stored: Optional[list] = None) -> dict:
    """Pure. One truck's trips of a day (our rows) -> {"stops", "first_out", "last_in"}.

    A stop is the time between two moving trips: from where the one ended to when the next started, at the first one's end place.
    The ignition cycles in between (the engine started and stopped without going anywhere -- the AC on in the heat, ice handed out)
    add up to engine_on_min. Before the first moving trip and after the last is the night at the plant, not a stop."""
    ts = sorted((t for t in trips if parse_ts(t.get("start_ts"))), key=lambda t: parse_ts(t["start_ts"]))
    moving_idx = [i for i, t in enumerate(ts) if is_moving(t)]
    first = ts[moving_idx[0]] if moving_idx else None
    last = ts[moving_idx[-1]] if moving_idx else None
    edges = {"first_out": th_iso(first["start_ts"]) if first else None, "last_in": th_iso(last.get("end_ts") or last["start_ts"]) if last else None}
    if stored is not None:                                   # the stops from the box's positions (event_stops)
        lo = parse_ts(edges["first_out"]) - timedelta(minutes=1) if first else None
        hi = parse_ts(edges["last_in"]) + timedelta(minutes=1) if last else None
        kept = [r for r in stored if lo is None or (parse_ts(r.get("start_ts")) and parse_ts(r["start_ts"]) >= lo
                                                    and parse_ts(r.get("end_ts")) and parse_ts(r["end_ts"]) <= hi)]
        return {"stops": finish_stops(kept, cells), **edges}
    stops = []
    for a, b in zip(moving_idx, moving_idx[1:]):
        prev, nxt = ts[a], ts[b]
        start, end = parse_ts(prev.get("end_ts")) or parse_ts(prev["start_ts"]), parse_ts(nxt["start_ts"])
        engine = sum(_secs(t) for t in ts[a + 1:b])
        geofence = prev.get("end_geofence") or None
        minutes = max(0, int(round((end - start).total_seconds() / 60)))
        s = {"n": len(stops) + 1, "start_ts": th_iso(start), "end_ts": th_iso(end), "minutes": minutes,
             "lat": _num(prev.get("end_lat")), "lng": _num(prev.get("end_lng")), "place": prev.get("end_place") or None, "geofence": geofence,
             "engine_on_min": int(round(engine / 60)), "long": minutes >= LONG_STOP_MIN and not geofence,
             "home": bool(geofence and HOME_WORD in geofence)}
        s["off_route"] = off_route(s, cells)
        stops.append(s)
    first = ts[moving_idx[0]] if moving_idx else None
    last = ts[moving_idx[-1]] if moving_idx else None
    return {"stops": stops, "first_out": th_iso(first["start_ts"]) if first else None,
            "last_in": th_iso(last.get("end_ts") or last["start_ts"]) if last else None}


def _place(t: dict, end: str) -> dict:
    return {"lat": _num(t.get(f"{end}_lat")), "lng": _num(t.get(f"{end}_lng")), "place": t.get(f"{end}_place") or None,
            "geofence": t.get(f"{end}_geofence") or None}


def day_view(vehicle: dict, day: date, trips: list[dict], track: str, usual: list[str], days: list[dict], source: str,
             ready: bool = True, stops: Optional[list] = None) -> dict:
    """Pure. The /api/gps/day answer. usual = the encoded tracks of up to USUAL_DAYS earlier days (as stored, 25 m): read for the
    usual cells, then sent coarser (100 m) -- the page draws them as a faint band."""
    usual_pts = [decode_polyline(u) for u in usual if u]
    usual_pts = [p for p in usual_pts if p]
    cells = usual_cells(usual_pts)
    st = stops_of(trips, cells, stops)
    ts = sorted((t for t in trips if parse_ts(t.get("start_ts"))), key=lambda t: parse_ts(t["start_ts"]))
    moving = [t for t in ts if is_moving(t)]
    stops = st["stops"]
    return {"ready": ready, "vehicle_id": vehicle.get("id"), "truck": vehicle.get("vehicle_number"), "branch": vehicle.get("branch"),
            "plate": vehicle.get("plate_number"), "day": day.isoformat(), "source": source,
            "summary": {"km": round(sum(_num(t.get("km")) or 0.0 for t in ts), 1), "trips": len(moving),
                        "moving_min": int(round(sum(_secs(t) for t in moving) / 60)), "stops": len(stops),
                        "long_stops": sum(1 for s in stops if s["long"]), "off_route": sum(1 for s in stops if s["off_route"]),
                        "first_out": st["first_out"], "last_in": st["last_in"]},
            "trips": [{"start_ts": th_iso(t.get("start_ts")), "end_ts": th_iso(t.get("end_ts")), "km": _num(t.get("km")),
                       "idle_s": _int(t.get("idle_s")), "max_speed": _int(t.get("max_speed")), "moving": is_moving(t),
                       "from": _place(t, "start"), "to": _place(t, "end")} for t in ts],
            "stops": stops, "track": track or "",
            "usual": [encode_polyline(slim(p, USUAL_SLIM_M)) for p in usual_pts], "usual_days": len(usual_pts),
            "days": days}


def days_list(rows: list[dict], limit: int = DAYS_LISTED, stored: Optional[dict] = None) -> list[dict]:
    """Pure. A truck's stored trips of many days -> [{"day", "km", "stops"}], newest first (the day view's date strip). stored = {day:
    the stops kept from the motion events}, used where there."""
    by: dict = {}
    for r in rows:
        by.setdefault(str(r["day"])[:10], []).append(r)
    stored = stored or {}
    out = [{"day": d, "km": round(sum(_num(t.get("km")) or 0.0 for t in ts), 1),
            "stops": len(stored[d]) if isinstance(stored.get(d), list) else len(stops_of(ts)["stops"])} for d, ts in by.items()]
    out.sort(key=lambda x: x["day"], reverse=True)
    return out[:limit]


# ------------------------------------------------------------------ the live map (pure part)
def live_rows(body, vehicles: list[dict], today: date) -> list[dict]:
    """Pure. /vehicles/status -> where each of our trucks is. Cartrack's "driver" object (ID card, licence, phone) is never passed on;
    a truck with no position is left out."""
    out = []
    for r, v in cartrack.match(cartrack.rows_of(body), vehicles)[0]:
        loc = r.get("location") if isinstance(r.get("location"), dict) else {}
        lat, lng = loc.get("latitude", r.get("latitude")), loc.get("longitude", r.get("longitude"))
        if not _valid(lat, lng):
            continue
        speed = _num(r.get("speed")) or 0.0
        seen = parse_ts(r.get("event_ts"))
        out.append({"vehicle_id": v.get("id"), "truck": v.get("vehicle_number"), "branch": v.get("branch"), "plate": v.get("plate_number"),
                    "lat": float(lat), "lng": float(lng), "speed": round(speed), "ignition": bool(r.get("ignition")),
                    "moving": speed >= MOVING_KMH, "event_ts": r.get("event_ts") or None,
                    "address": loc.get("position_description") or None,
                    "silent": bool(seen and (today - seen.astimezone(THAI_TZ).date()).days > cartrack.SILENT_DAYS),
                    "box_off": cartrack.box_off(v)})
    out.sort(key=lambda x: (str(x["branch"] or ""), int(x["truck"]) if str(x["truck"] or "").isdigit() else 999, str(x["truck"] or "")))
    return out


# ------------------------------------------------------------------ the backfill rule (pure)
def backfill_next(days: list[dict], yesterday: date) -> tuple[Optional[date], Optional[str]]:
    """Pure. days = the cartrack_days rows ({day, trips}). The next day to fetch, or (None, why not). A day missing between the oldest
    and yesterday (the server was off that night) comes first, newest first; then the day before the oldest. It stops when the
    EMPTY_RUN oldest days had no trips of ours (Cartrack keeps nothing older) or at FLOOR."""
    got = {}
    for r in days:
        try:
            got[date.fromisoformat(str(r["day"])[:10])] = int(r.get("trips") or 0)
        except (ValueError, KeyError):
            continue
    if not got:
        return yesterday, None
    oldest = min(got)
    d = yesterday
    while d > oldest:
        if d not in got:
            return d, None
        d -= timedelta(days=1)
    run, d = 0, oldest
    while d in got and got[d] == 0:
        run += 1
        d += timedelta(days=1)
    if run >= EMPTY_RUN:
        return None, f"Cartrack ไม่มีข้อมูลก่อน {(oldest + timedelta(days=run)).strftime('%d/%m/%Y')} (ว่าง {run} วันติดกัน)"
    nxt = oldest - timedelta(days=1)
    if nxt < FLOOR:
        return None, f"ย้อนถึง {FLOOR.strftime('%d/%m/%Y')} แล้ว"
    return nxt, None


# ------------------------------------------------------------------ Cartrack (I/O)
_rate_lock = threading.Lock()
_rate = {"next": 0.0}


def _get(path: str, params: Optional[dict] = None) -> dict:
    """cartrack._get, kept CALL_GAP apart across every caller (the job, the day view, the live map): each call takes the next free
    slot before it goes."""
    with _rate_lock:
        now = time.monotonic()
        wait = _rate["next"] - now
        _rate["next"] = max(_rate["next"], now) + CALL_GAP
    if wait > 0:
        time.sleep(wait)
    return cartrack._get(path, params)


def _event_key(e: dict):
    return (e.get("event_ts"), e.get("event_description"), e.get("latitude"), e.get("longitude"), e.get("odometer"))


def _paged(path: str, params: dict, key: Callable[[dict], object], get: Optional[Callable] = None) -> list[dict]:
    """Every row of a paged Cartrack list. The page parameter's name ("page") is a guess the account has not confirmed (7 Dec 2026),
    so the loop stops when the page number does not move on, when a page is empty or brings nothing new, at the last page, or after
    MAX_PAGES -- and a row seen twice is kept once. Cartrack itself sometimes sends the same event twice in one page (17 Dec 2026,
    KK #4: 296 rows, one repeated) and its total counts both, so a repeat inside a page counts toward the total; a row a later page
    repeats from an earlier one (pages that moved) does not, so a cut day still fails."""
    get = get or _get
    out, seen, last_no, last_meta, received = [], set(), None, {}, 0
    for page in range(1, MAX_PAGES + 1):
        body = get(path, {**params, "limit": str(PAGE_LIMIT), "page": str(page)})
        rows = cartrack.rows_of(body)
        meta = body.get("meta") if isinstance(body, dict) and isinstance(body.get("meta"), dict) else {}
        cur = _int(meta.get("current_page"))
        if meta:
            last_meta = meta
        if not rows or (cur is not None and last_no is not None and cur <= last_no):
            break
        new = 0
        earlier = set(seen)
        for r in rows:
            k = key(r)
            if k not in earlier:
                received += 1
            if k in seen:
                continue
            seen.add(k)
            out.append(r)
            new += 1
        last_no = cur
        last = _int(meta.get("last_page"))
        if not new:
            break
        if cur is not None and last is not None:
            if cur >= last:
                break
        elif len(rows) < PAGE_LIMIT:            # no page numbers to go by: a short page is the last one
            break
    # stopped before the end Cartrack itself announced (a page number it ignores, MAX_PAGES): a cut day must not be saved as whole
    cur, last = _int(last_meta.get("current_page")), _int(last_meta.get("last_page"))
    if cur is not None and last is not None and cur < last:
        raise cartrack.CartrackError(f"Cartrack ส่งมาไม่ครบ (หน้า {cur} จาก {last}) — ยังไม่บันทึกวันนี้")
    if last_meta.get("total") is not None and _int(last_meta.get("total")) is not None and received < _int(last_meta["total"]):
        raise cartrack.CartrackError(f"Cartrack ส่งมาไม่ครบ ({received} จาก {_int(last_meta['total'])} รายการ) — ยังไม่บันทึกวันนี้")
    return out


def _window(day: date) -> dict:
    return {"start_timestamp": f"{day.isoformat()} 00:00:00", "end_timestamp": f"{day.isoformat()} 23:59:59"}


def _vehicles() -> list[dict]:
    from app import supabase
    return supabase.select_all("vehicles", {"select": "id,vehicle_number,plate_number,branch,active", "order": "id.asc"})


_status = {"at": 0.0, "body": None}
_status_lock = threading.Lock()


def _status_body() -> dict:
    """/vehicles/status, kept LIVE_SECONDS: the live map and the trip matching share one call."""
    with _status_lock:
        if _status["body"] is not None and time.monotonic() - _status["at"] < LIVE_SECONDS:
            return _status["body"]
        body = _get("/vehicles/status")
        _status.update(at=time.monotonic(), body=body)
        return body


def reg_map() -> dict:
    """{Cartrack registration: our truck (+ "cartrack_id", Cartrack's own vehicle id)} for every Cartrack vehicle that is a truck here."""
    pairs, _, _ = cartrack.match(cartrack.rows_of(_status_body()), _vehicles())
    return {cartrack.plate_of(r): {**v, "cartrack_id": r.get("vehicle_id")} for r, v in pairs if cartrack.plate_of(r)}


def _trips(day: date, regs: dict) -> dict:
    return assign(_paged("/trips", _window(day), key=lambda r: r.get("trip_id")), regs, day)


def _track(reg: str, day: date, trips: list[dict], sink: Optional[list] = None) -> tuple[str, int, int, Optional[list]]:
    """(encoded track, positions sent, points kept, stops from the motion events). sink: the raw events are also put in it (ตำแหน่งร้าน
    places the drivers' shop check-ins on them, app/shop_pins.py; they are not stored)."""
    events = _paged(f"/vehicles/{quote(reg, safe='')}/events", _window(day), key=_event_key)
    if sink is not None:
        sink.extend(events)
    return (*track_of(events), event_stops(events, trips))


def _reg_of(regs: dict, vehicle_id: str) -> Optional[str]:
    return next((reg for reg, v in regs.items() if v["id"] == vehicle_id), None)


def _store(day: date, trips: dict, tracks: dict, *, vehicle_ids: Optional[list] = None) -> None:
    """Writes a day: the trips of each truck replace what was stored for it that day; the tracks are upserted."""
    from app import supabase
    d = day.isoformat()
    if vehicle_ids is None:
        supabase.delete("cartrack_trips", {"day": f"eq.{d}", "trip_id": f"not.like.{UNIVERSE_TRIP}*"})   # Cartrack's own; the Universe trucks' stay
    else:
        for vid in vehicle_ids:
            supabase.delete("cartrack_trips", {"day": f"eq.{d}", "vehicle_id": f"eq.{vid}"})
    rows = [r for rs in trips.values() for r in rs]
    if rows:
        supabase.insert("cartrack_trips", rows, on_conflict="trip_id")
    if tracks:
        now = datetime.now(THAI_TZ).isoformat()
        supabase.insert("cartrack_tracks", [{"vehicle_id": vid, "day": d, "points": t[0], "n_raw": t[1], "n": t[2],
                                             "stops": t[3] if len(t) > 3 else None, "read_at": now}
                                            for vid, t in tracks.items()], on_conflict="vehicle_id,day")


def fetch_day(day: date, *, partial_ok: bool = False) -> dict:
    """Every one of our trucks' day from Cartrack, stored: the trips (one paged /trips call for the whole account), each truck that
    drove's track, and the day marked in cartrack_days (also when nobody drove). A track Cartrack fails on leaves the day unmarked, to
    be tried again -- unless partial_ok (it failed before): then the rest is kept and the day marked."""
    from app import supabase
    regs = reg_map()
    trips = _trips(day, regs)
    tracks, failed, events = {}, [], {}
    for vid in trips:
        reg = _reg_of(regs, vid)
        if not reg:
            continue
        try:
            events[vid] = []
            tracks[vid] = _track(reg, day, trips[vid], events[vid])
        except CartrackError as exc:
            logger.warning("gps: track of %s on %s failed: %s", reg, day, exc)
            failed.append(reg)
    if failed and not partial_ok:
        raise CartrackError(f"อ่านเส้นทางของ {len(failed)} คันไม่ได้")
    _store(day, trips, tracks)
    n = sum(len(v) for v in trips.values())
    supabase.insert("cartrack_days", [{"day": day.isoformat(), "trips": n, "trucks": len(trips), "fetched_at": datetime.now(THAI_TZ).isoformat()}],
                    on_conflict="day")
    from app import shop_pins
    shop_pins.after_gps_day(day, events)                    # ตำแหน่งร้าน: the drivers' shop check-ins of the day (never raises)
    return {"day": day.isoformat(), "trips": n, "trucks": len(trips), "tracks": len(tracks), "failed": failed}


def _fetch_one(vehicle: dict, day: date) -> tuple[list[dict], str]:
    """One truck's day straight from Cartrack: its trips and its track (nothing stored here)."""
    regs = reg_map()
    reg = _reg_of(regs, vehicle["id"])
    if not reg:
        raise CartrackError("รถคันนี้ไม่มีใน Cartrack")
    trips = _trips(day, regs).get(vehicle["id"], [])
    track = _track(reg, day, trips) if trips else ("", 0, 0, [])
    return trips, track


# ------------------------------------------------------------------ the database (I/O)
_v114 = {"at": 0.0, "ok": False}


def has_v114() -> bool:
    """True once schema_v114.sql has run (probed, cached 30 s)."""
    from app import supabase
    now = time.time()
    if now - _v114["at"] < 30:
        return _v114["ok"]
    try:
        supabase.select("cartrack_days", {"select": "day", "limit": "1"})
        ok = True
    except supabase.SupabaseError:
        ok = False
    _v114.update(at=now, ok=ok)
    return ok


def load_day(vehicle_id: str, day: date) -> Optional[tuple[list[dict], str, Optional[list]]]:
    """A stored day of a truck (trips, encoded track, stops from the motion events or None), or None when that day was never fetched
    for it."""
    from app import supabase
    d = day.isoformat()
    tracks = supabase.select("cartrack_tracks", {"select": "points,stops", "vehicle_id": f"eq.{vehicle_id}", "day": f"eq.{d}"})
    if not tracks and not supabase.select("cartrack_days", {"select": "day", "day": f"eq.{d}"}):
        return None
    trips = supabase.select_all("cartrack_trips", {"select": "*", "vehicle_id": f"eq.{vehicle_id}", "day": f"eq.{d}", "order": "start_ts.asc,trip_id.asc"})
    if not tracks:
        return trips, "", ([] if not trips else None)
    return trips, tracks[0].get("points") or "", tracks[0].get("stops")


def _usual(vehicle_id: str, day: date) -> list[str]:
    from app import supabase
    rows = supabase.select_all("cartrack_tracks", {"select": "day,points", "vehicle_id": f"eq.{vehicle_id}", "n": "gt.1",
                                                   "day": f"gte.{(day - timedelta(days=USUAL_DAYS)).isoformat()}",
                                                   "and": f"(day.lt.{day.isoformat()})", "order": "day.asc"})
    return [r["points"] for r in rows if r.get("points")]


def _days(vehicle_id: str, day: date) -> list[dict]:
    """The truck's stored days around the one shown: the DAYS_LISTED newest up to a month after it."""
    from app import supabase
    top = day + timedelta(days=30)
    rows = supabase.select_all("cartrack_trips", {"select": "day,km,start_ts,end_ts,start_lat,start_lng,end_lat,end_lng,end_place,end_geofence",
                                                  "vehicle_id": f"eq.{vehicle_id}", "day": f"lte.{top.isoformat()}",
                                                  "and": f"(day.gte.{(top - timedelta(days=DAYS_LISTED * 2)).isoformat()})",
                                                  "order": "day.desc,trip_id.asc"})
    kept = supabase.select_all("cartrack_tracks", {"select": "day,stops", "vehicle_id": f"eq.{vehicle_id}", "day": f"lte.{top.isoformat()}",
                                                   "and": f"(day.gte.{(top - timedelta(days=DAYS_LISTED * 2)).isoformat()})", "order": "day.desc"})
    return days_list(rows, stored={str(r["day"])[:10]: r.get("stops") for r in kept})


_today: dict = {}
_today_lock = threading.Lock()


def day(vehicle_id: str, d: Optional[date] = None) -> dict:
    """GET /api/gps/day. A past day from the stored tables -- fetched from Cartrack and stored first if it is not there yet; today from
    Cartrack, never stored (the day is not over), kept TODAY_SECONDS."""
    from app import supabase
    if not re.fullmatch(r"[0-9a-fA-F-]{36}", vehicle_id or ""):
        raise CartrackError("ไม่พบรถคันนี้")
    today = cartrack.thai_now().date()
    d = d or today
    if d > today:
        raise CartrackError("วันนี้ยังมาไม่ถึง")
    found = supabase.select("vehicles", {"select": "id,vehicle_number,plate_number,branch,active", "id": f"eq.{vehicle_id}"})
    if not found:
        raise CartrackError("ไม่พบรถคันนี้")
    v = found[0]
    ready = has_v114()
    source = "cartrack"
    from app import universe
    uni = universe.owns(vehicle_id)             # a truck with Universe's box: its day comes from the points kept here
    if uni:
        trips, track, stops, source = universe.day_parts(vehicle_id, d, today, ready)
    elif d == today:
        with _today_lock:
            hit = _today.get(vehicle_id)
            if hit and hit[0] == d and time.monotonic() - hit[1] < TODAY_SECONDS:
                trips, track, stops = hit[2], hit[3], hit[4]
            else:
                trips, t = _fetch_one(v, d)
                track, stops = t[0], t[3]
                _today[vehicle_id] = (d, time.monotonic(), trips, track, stops)
    elif ready:
        got = load_day(vehicle_id, d)
        if got is None:
            trips, t = _fetch_one(v, d)
            try:
                _store(d, {vehicle_id: trips}, {vehicle_id: t}, vehicle_ids=[vehicle_id])
            except supabase.SupabaseError:
                # the day was read from Cartrack: show it anyway; the nightly job stores it later
                logger.exception("gps: storing %s of %s failed", d, vehicle_id)
            track, stops = t[0], t[3]
        else:
            (trips, track, stops), source = got, "stored"
    else:
        trips, t = _fetch_one(v, d)
        track, stops = t[0], t[3]
    usual = _usual(vehicle_id, d) if ready else []
    days = _days(vehicle_id, d) if ready else []
    # "engine": do the stops know the ignition? Cartrack's always do; a Universe day only when its points came with it (from 24 Dec 2026)
    return {**day_view(v, d, trips, track, usual, days, source, ready, stops), "gps": "universe" if uni else "cartrack",
            "engine": universe.knows_engine(stops) if uni else True}


def live() -> dict:
    """GET /api/gps/live: every truck's position now (the status call is kept LIVE_SECONDS). The trucks with Universe's box come
    from what the app collected itself in the last minute (app/universe.py); with no Cartrack key they are the whole map."""
    from app import universe
    now = cartrack.thai_now()
    vehicles = _vehicles()
    mine = universe.live(vehicles, now)
    if not cartrack.configured() and mine:
        return {"at": now.isoformat(), "trucks": universe.merge_live([], mine)}
    return {"at": now.isoformat(), "trucks": universe.merge_live(live_rows(_status_body(), vehicles, now.date()), mine)}


# ------------------------------------------------------------------ the nightly job and the backfill
_job_lock = threading.Lock()
_state = {"last": 0.0, "yesterday": None, "oldest_tried": None, "done": False, "reason": None, "fails": {}}


def job(now: Optional[datetime] = None) -> bool:
    """The scheduler's hook (app/mgr_jobs.tick, every minute). After NIGHT_HOUR: yesterday first, then one older day every
    BACKFILL_EVERY seconds. The work runs in its own thread (a day is ~50 Cartrack calls a second apart: about a minute), so tick is
    never held up; a run still going is not started twice. Never raises. True when a run was started."""
    try:
        if not cartrack.configured() or _job_lock.locked():
            return False
        now = now or cartrack.thai_now()
        if now.hour < NIGHT_HOUR or (_state["last"] and time.monotonic() - _state["last"] < BACKFILL_EVERY):
            return False
        yesterday = now.date() - timedelta(days=1)
        if _state["done"] and _state["yesterday"] == yesterday.isoformat():
            return False                    # all fetched: nothing until tomorrow (a restart looks again, cheaply)
        _state["last"] = time.monotonic()
        threading.Thread(target=_run, args=(yesterday,), name="gps-days", daemon=True).start()
        return True
    except Exception:
        logger.exception("gps job failed to start")
        return False


def _run(yesterday: date) -> None:
    if not _job_lock.acquire(blocking=False):
        return
    target = None
    try:
        if not has_v114():
            return
        from app import supabase
        rows = supabase.select_all("cartrack_days", {"select": "day,trips", "order": "day.asc"})
        if yesterday.isoformat() not in {str(r["day"])[:10] for r in rows}:
            target = yesterday
        else:
            _state["yesterday"] = yesterday.isoformat()
            if _state["done"]:
                return
            target, why = backfill_next(rows, yesterday)
            if target is None:
                _state.update(done=True, reason=why)
                logger.info("gps backfill done: %s", why)
                return
        tries = _state["fails"].get(target.isoformat(), 0)
        got = fetch_day(target, partial_ok=tries >= 2)
        _state["fails"].pop(target.isoformat(), None)
        if target == yesterday:
            _state["yesterday"] = yesterday.isoformat()
        else:
            _state["oldest_tried"] = target.isoformat()
        _state["reason"] = None
        logger.info("gps day fetched: %s", got)
    except Exception as exc:
        logger.exception("gps day fetch failed (%s)", target)
        if target is not None:
            k = target.isoformat()
            _state["fails"][k] = _state["fails"].get(k, 0) + 1
            _state["reason"] = f"{target.strftime('%d/%m/%Y')}: {exc}" if isinstance(exc, CartrackError) else f"{target.strftime('%d/%m/%Y')}: อ่านไม่สำเร็จ"
            if _state["fails"][k] >= GIVE_UP and target != yesterday:
                _state["done"] = True       # an old day Cartrack keeps failing on: stop going back, say why
    finally:
        _job_lock.release()


def status() -> dict:
    """GET /api/gps/status: how far the stored days reach and where the backfill is (the database only)."""
    from app import supabase
    bf = {"running": _job_lock.locked(), "oldest_tried": _state["oldest_tried"], "done": bool(_state["done"]), "reason": _state["reason"]}
    if not has_v114():
        return {"ready": False, "days_stored": 0, "first_day": None, "last_day": None, "backfill": bf}
    rows = supabase.select_all("cartrack_days", {"select": "day", "order": "day.asc"})
    return {"ready": True, "days_stored": len(rows), "first_day": str(rows[0]["day"])[:10] if rows else None,
            "last_day": str(rows[-1]["day"])[:10] if rows else None, "backfill": bf}


# ------------------------------------------------------------------ the home to-do: yesterday's stops worth a question
def flagged_trucks(trips_by: dict, usual_by: dict, vehicles: dict, stored_by: Optional[dict] = None) -> list[dict]:
    """Pure. trips_by = {vehicle id: that day's trips}, usual_by = {vehicle id: [encoded tracks of the USUAL_DAYS before]}. The trucks
    with a long stop or a stop off the usual route, and those stops."""
    out = []
    for vid, trips in trips_by.items():
        cells = usual_cells([p for p in (decode_polyline(u) for u in usual_by.get(vid) or []) if p])
        stops = [s for s in stops_of(trips, cells, (stored_by or {}).get(vid))["stops"] if s["long"] or s["off_route"]]
        if stops:
            v = vehicles.get(vid) or {}
            out.append({"vehicle_id": vid, "truck": v.get("vehicle_number"), "branch": v.get("branch"),
                        "stops": [{k: s[k] for k in ("start_ts", "minutes", "place", "long", "off_route")} for s in stops]})
    out.sort(key=lambda x: (str(x["branch"] or ""), int(x["truck"]) if str(x["truck"] or "").isdigit() else 999))
    return out


_flags = {"key": None, "value": None}


def yesterday_stops(today: Optional[date] = None) -> dict:
    """For app/home.py: yesterday's flagged stops from the stored tables (Cartrack is not asked). Worked out once per fetch of the
    day -- it reads a month of tracks -- and kept until the day is fetched again."""
    from app import supabase
    if not has_v114():
        return {"ready": False, "trucks": []}
    today = today or cartrack.thai_now().date()
    y = (today - timedelta(days=1)).isoformat()
    marked = supabase.select("cartrack_days", {"select": "day,fetched_at", "day": f"eq.{y}"})
    if not marked:
        return {"ready": True, "day": y, "fetched": False, "trucks": []}
    key = (y, marked[0].get("fetched_at"))
    if _flags["key"] == key:
        return _flags["value"]
    trips = supabase.select_all("cartrack_trips", {"select": "*", "day": f"eq.{y}", "order": "start_ts.asc,trip_id.asc"})
    trips_by: dict = {}
    for t in trips:
        trips_by.setdefault(t["vehicle_id"], []).append(t)
    ids = sorted(trips_by)
    usual_by: dict = {}
    vehicles: dict = {}
    if ids:
        since = (date.fromisoformat(y) - timedelta(days=USUAL_DAYS)).isoformat()
        for r in supabase.select_all("cartrack_tracks", {"select": "vehicle_id,day,points", "vehicle_id": f"in.({','.join(ids)})", "n": "gt.1",
                                                         "day": f"gte.{since}", "and": f"(day.lt.{y})", "order": "vehicle_id.asc,day.asc"}):
            usual_by.setdefault(r["vehicle_id"], []).append(r.get("points") or "")
        vehicles = {v["id"]: v for v in supabase.select_all("vehicles", {"select": "id,vehicle_number,branch", "id": f"in.({','.join(ids)})",
                                                                          "order": "id.asc"})}
    stored_by = {r["vehicle_id"]: r.get("stops") for r in supabase.select_all("cartrack_tracks", {"select": "vehicle_id,stops", "day": f"eq.{y}",
                                                                                                   "order": "vehicle_id.asc"})}
    value = {"ready": True, "day": y, "fetched": True, "trucks": flagged_trucks(trips_by, usual_by, vehicles, stored_by)}
    _flags.update(key=key, value=value)
    return value
