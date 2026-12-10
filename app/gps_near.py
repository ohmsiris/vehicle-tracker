"""
ค้นหาจุด on เส้นทางรถ (GPS) -- owner, 10 Dec 2026: "search for a specific location ... and IceBox projects who's the closest, just in
case there's a new customer, a temporary shop needs ice and so on". Route first, then road distance, then who is closest right now.

  * The point: coordinates, a Google Maps link (a maps.app.goo.gl short link is followed to the full one), a click on the map, or a
    place name (OpenStreetMap's search, kept to our area: it is weak on Thai names -- "แก่งคอย" came back as a Bangkok monorail
    station when the whole country was searched).
  * Whose route passes closest: every truck's stored days (cartrack_tracks, the last 30 / 60 / 90 days) against the point -- how close
    its route comes, on how many of the days it drove it came within the radius, and at about what time (the track has no times of
    its own: a pass is timed between the day's trip ends and stops that sit on the track, by distance driven -- so "ราว 09:10").
    Stops near the point (the truck already stands there) are counted apart.
  * Road distance: the free OSRM demo router (router.project-osrm.org; about one call a second, so one table call per search) -- the
    detour from the nearest point of each listed truck's route to the point and back; and, right now, from each truck to the point.
    When OSRM cannot be reached the straight-line answer stands alone.
Nothing is stored. The stored days are read once and kept until the next day is fetched (an hour at most). The owner's alone (main.py).
"""
import logging
import math
import re
import statistics
import threading
import time
from array import array
from datetime import date, timedelta
from typing import Optional
from urllib.parse import unquote, urlparse

import httpx

from app import gps_routes as gr
from app.cartrack import THAI_TZ

logger = logging.getLogger(__name__)

RADII = (300, 500, 1000, 2000)        # "passes" = the route comes within this of the point (metres); the page offers these
DEFAULT_RADIUS = 500
WINDOWS = (30, 60, 90)                # days of stored routes looked at
DEFAULT_WINDOW = 30
LIST_M = 5000                         # a truck whose route never comes this close is not listed at all
STOP_NEAR_M = 150                     # a stop this near the point: the truck already stands there
ANCHOR_M = 150                        # a trip end / stop is put on the track at the nearest point of the first run this near it
CLUSTER_MIN = 45                      # pass times this close together are one "usual time"
ROAD_TOP = 8                          # road distance for this many trucks (one OSRM table call)
ON_ROUTE_M = 60                       # the route passes this close: no detour (OSRM put a point 3 m off the route on the far lane: "761 m")
CACHE_SECONDS = 3600                  # the stored days are read again at least this often
UA = "IceBox-fleet/1.0"               # a generic client name (OSM and OSRM ask for one); nothing about the owner
OSRM = "https://router.project-osrm.org"
NOMINATIM = "https://nominatim.openstreetmap.org/search"
HOME_BOX = (99.9, 13.9, 101.9, 15.4)  # the place search's area first: lng/lat around Saraburi and Kaeng Khoi
TH_BOX = (5.5, 97.3, 20.5, 105.7)     # lat_min, lng_min, lat_max, lng_max: a point outside is refused (a swapped pair is put right)
TIMEOUT = 8.0
SHORT_HOSTS = ("maps.app.goo.gl", "goo.gl", "g.co")
GOOGLE_HOSTS = ("google.com", "google.co.th", "goo.gl", "g.co", "googleusercontent.com")


class NearError(Exception):
    """A message for the page (Thai)."""


# ------------------------------------------------------------------ the point (pure)
def _in_th(lat: float, lng: float) -> bool:
    return TH_BOX[0] <= lat <= TH_BOX[2] and TH_BOX[1] <= lng <= TH_BOX[3]


def _pair(a: str, b: str) -> Optional[tuple[float, float]]:
    try:
        x, y = float(a), float(b)
    except ValueError:
        return None
    if _in_th(x, y):
        return round(x, 6), round(y, 6)
    if _in_th(y, x):                                 # "100.91, 14.53": longitude first
        return round(y, 6), round(x, 6)
    return None


_LINK_PATTERNS = (
    r"!3d(-?\d+\.\d+)!4d(-?\d+\.\d+)",                                       # the place's own pin in a /place/ link
    r"[?&](?:q|query|ll|destination|daddr|center|sll)=(-?\d+\.\d+)\s*,\s*\+?(-?\d+\.\d+)",
    r"/search/(-?\d+\.\d+),\s*\+?(-?\d+\.\d+)",
    r"@(-?\d+\.\d+),(-?\d+\.\d+)",                                            # where the map was looking (a /place/ link has !3d first)
)
_BARE = re.compile(r"\(?\s*(-?\d{1,3}(?:\.\d+)?)\s*[,\s]\s*(-?\d{1,3}(?:\.\d+)?)\s*\)?")


def parse_point(text: str) -> Optional[tuple[float, float]]:
    """Pure. "14.53, 100.91", "14.53 100.91", "(14.53,100.91)", "100.91,14.53", or a Google Maps link with the point in it -> (lat, lng)
    in Thailand; None otherwise."""
    s = unquote(str(text or "")).strip()
    if not s:
        return None
    for pat in _LINK_PATTERNS:
        m = re.search(pat, s)
        if m:
            p = _pair(m.group(1), m.group(2))
            if p:
                return p
    m = _BARE.fullmatch(s)
    return _pair(m.group(1), m.group(2)) if m else None


def link_query(url: str) -> Optional[str]:
    """Pure. The place a Google Maps link names in words when it carries no coordinates (q= / query= / /place/<name>/), else None."""
    s = unquote(str(url or "")).replace("+", " ")
    m = re.search(r"[?&](?:q|query)=([^&#]+)", s) or re.search(r"/place/([^/@?#]+)", s)
    if not m:
        return None
    q = m.group(1).strip()
    return q or None


def _is_url(text: str) -> bool:
    return bool(re.match(r"https?://", str(text or "").strip(), re.I))


def _host_ok(host: str, allowed) -> bool:
    host = (host or "").lower()
    return any(host == h or host.endswith("." + h) for h in allowed)


# ------------------------------------------------------------------ the point (I/O)
def _follow(url: str) -> str:
    """A short Google Maps link -> the full link it stands for (redirects followed by hand, Google's hosts only, at most five)."""
    for _ in range(5):
        u = urlparse(url)
        if u.scheme != "https" or not _host_ok(u.hostname, GOOGLE_HOSTS):
            raise NearError("ลิงก์นี้ไม่ใช่ลิงก์ Google Maps")
        try:
            r = httpx.get(url, follow_redirects=False, timeout=TIMEOUT, headers={"User-Agent": UA})
        except httpx.HTTPError as exc:
            raise NearError("เปิดลิงก์ Google Maps ไม่ได้ — ลองวางพิกัดแทน") from exc
        loc = r.headers.get("location")
        if r.status_code in (301, 302, 303, 307, 308) and loc:
            url = str(httpx.URL(url).join(loc))
            if parse_point(url):
                return url
            continue
        return url
    return url


_geo_lock = threading.Lock()
_geo_next = {"at": 0.0}
_geo_cache: dict = {}


def _nominatim(q: str, bounded: bool) -> list[dict]:
    with _geo_lock:                                  # OpenStreetMap's search: one call a second at most
        wait = _geo_next["at"] - time.monotonic()
        if wait > 0:
            time.sleep(wait)
        _geo_next["at"] = time.monotonic() + 1.1
    params = {"q": q, "format": "jsonv2", "limit": "6", "countrycodes": "th", "accept-language": "th"}
    if bounded:
        params.update(viewbox=",".join(str(x) for x in HOME_BOX), bounded="1")
    try:
        r = httpx.get(NOMINATIM, params=params, timeout=TIMEOUT, headers={"User-Agent": UA})
        r.raise_for_status()
        rows = r.json()
    except (httpx.HTTPError, ValueError) as exc:
        raise NearError("ค้นหาชื่อสถานที่ไม่ได้ตอนนี้ — วางพิกัดหรือลิงก์ Google Maps แทน หรือกดบนแผนที่") from exc
    out = []
    for x in rows if isinstance(rows, list) else []:
        p = _pair(str(x.get("lat")), str(x.get("lon")))
        if p:
            out.append({"lat": p[0], "lng": p[1], "label": x.get("display_name") or x.get("name") or ""})
    return out


def search_name(q: str) -> list[dict]:
    """Places called q: our area first (HOME_BOX), the whole country only when nothing is found there. Kept a day."""
    key = q.strip().lower()
    hit = _geo_cache.get(key)
    if hit and time.monotonic() - hit[0] < 86400:
        return hit[1]
    found = _nominatim(q, True) or _nominatim(q, False)
    _geo_cache[key] = (time.monotonic(), found)
    return found


def resolve(text: str) -> dict:
    """GET /api/gps/place: what the owner typed or pasted -> {"point": {lat, lng} | None, "candidates": [...], "how"}."""
    text = str(text or "").strip()[:2000]
    if not text:
        raise NearError("ใส่พิกัด ลิงก์ Google Maps หรือชื่อสถานที่")
    p = parse_point(text)
    if p:
        return {"point": {"lat": p[0], "lng": p[1]}, "candidates": [], "how": "link" if _is_url(text) else "coords"}
    if _is_url(text):
        u = urlparse(text)
        if not _host_ok(u.hostname, GOOGLE_HOSTS):
            raise NearError("อ่านได้เฉพาะลิงก์ Google Maps")
        full = _follow(text) if _host_ok(u.hostname, SHORT_HOSTS) else text
        p = parse_point(full)
        if p:
            return {"point": {"lat": p[0], "lng": p[1]}, "candidates": [], "how": "link"}
        q = link_query(full)
        if not q:
            raise NearError("ลิงก์นี้ไม่มีพิกัด — ใน Google Maps กดค้างที่จุดนั้นแล้วคัดลอกพิกัดมาวางแทน")
        text = q
    found = search_name(text)
    if not found:
        raise NearError(f"ไม่พบ “{text[:60]}” — วางพิกัดหรือลิงก์ Google Maps แทน หรือกดบนแผนที่")
    if len(found) == 1:
        return {"point": {"lat": found[0]["lat"], "lng": found[0]["lng"]}, "candidates": found, "how": "search"}
    return {"point": None, "candidates": found, "how": "search"}


# ------------------------------------------------------------------ geometry (pure)
KY = 110_574.0                       # metres in a degree of latitude
KX0 = 111_320.0                      # ... of longitude at the equator


def _seg_dist(ax: float, ay: float, bx: float, by: float) -> tuple[float, float]:
    """Distance from (0, 0) to the segment a-b, and where on it (0..1)."""
    dx, dy = bx - ax, by - ay
    L = dx * dx + dy * dy
    t = 0.0 if L == 0 else max(0.0, min(1.0, -(ax * dx + ay * dy) / L))
    x, y = ax + t * dx, ay + t * dy
    return math.hypot(x, y), t


class Day:
    """One truck's stored day, ready to be searched: the track's points (flat lat, lng), the metres driven up to each point, its box,
    the timed places on it (anchors: (metres along, minutes of the day)), and its stops."""
    __slots__ = ("vid", "day", "pts", "cum", "box", "anchors", "stops")

    def __init__(self, vid: str, day: str, points: list, events: list, stops: list):
        self.vid, self.day = vid, day
        self.pts = array("d")
        for la, ln in points:
            self.pts.append(la)
            self.pts.append(ln)
        n = len(points)
        self.cum = array("d", [0.0] * max(n, 1))
        for i in range(1, n):
            la0, ln0, la1, ln1 = points[i - 1][0], points[i - 1][1], points[i][0], points[i][1]
            kx = KX0 * math.cos(math.radians((la0 + la1) / 2))
            self.cum[i] = self.cum[i - 1] + math.hypot((ln1 - ln0) * kx, (la1 - la0) * KY)
        lats, lngs = [p[0] for p in points], [p[1] for p in points]
        self.box = (min(lats), min(lngs), max(lats), max(lngs)) if points else None
        self.anchors = place_anchors(points, self.cum, events)
        self.stops = stops


def _run_near(points: list, cum, la: float, ln: float, j0: int, min_s: float = 0.0) -> Optional[int]:
    """The nearest point of the first run of points within ANCHOR_M of (la, ln), at index j0 or later and min_s metres along or more."""
    kx = KX0 * math.cos(math.radians(la))
    best, j, n = None, j0, len(points)
    while j < n and cum[j] < min_s:
        j += 1
    while j < n:
        d = math.hypot((points[j][1] - ln) * kx, (points[j][0] - la) * KY)
        if d <= ANCHOR_M:
            if best is None or d < best[0]:
                best = (d, j)
        elif best is not None:
            break                                     # the run near the event is over
        j += 1
    return best[1] if best else None


def place_anchors(points: list, cum, events: list) -> list[tuple[float, float]]:
    """Pure. events = the day's trips {"kind": "trip", "a", "b" (minutes from the day's midnight), "a_ll", "b_ll", "km"} and stops
    {"kind": "stop", "a", "b", "ll"} -> [(metres along the track, minutes)], in time order and never going back along the track.
    Every start and end is put at the nearest point of the first run of points within ANCHOR_M after the one before it; a trip's end at
    least 70% of its km after its start (a loop from the plant and back is not its own start again -- review, 10 Dec 2026); a stop's end
    where its start is. One with no point that near is left out."""
    marks = []                                        # (minute, order, lat, lng, key of the start it belongs to, km)
    for i, e in enumerate(events):
        if e.get("a") is None or e.get("b") is None:
            continue
        if e["kind"] == "stop":
            marks.append((e["a"], 0, *e["ll"], ("s", i), None, "start"))
            marks.append((e["b"], 1, *e["ll"], ("s", i), None, "end"))
        else:
            marks.append((e["a"], 0, *e["a_ll"], ("t", i), None, "start"))
            marks.append((e["b"], 1, *e["b_ll"], ("t", i), e.get("km"), "end"))
    out, j0, placed = [], 0, {}
    for minute, _, la, ln, key, km, which in sorted(marks, key=lambda m: (m[0], m[1])):
        if which == "end" and key[0] == "s":
            j = placed.get(key)                       # a stop ends where it started
            if j is None or j < j0:
                continue
        else:
            min_s = 0.0
            if which == "end" and key in placed and km:
                min_s = cum[placed[key]] + 0.7 * float(km) * 1000
            j = _run_near(points, cum, la, ln, j0, min_s)
            if j is None:
                continue
        placed[key] = j
        j0 = j
        out.append((cum[j], minute))
    return out


def time_at(anchors: list, s: float) -> Optional[float]:
    """Pure. The minute of the day the truck was s metres along its track: between the two anchors around it, by distance (it was
    driving between them); at a stop, when it got there. None when s is not between two anchors."""
    for (p0, m0), (p1, m1) in zip(anchors, anchors[1:]):
        if p0 <= s <= p1 and m1 >= m0:
            if p1 - p0 < 1:
                return m0
            return m0 + (m1 - m0) * (s - p0) / (p1 - p0)
    return None


def day_passes(d: Day, lat: float, lng: float, radius: float) -> Optional[dict]:
    """Pure. How one day's track goes by the point: {"min_m", "at": (lat, lng) of the nearest point, "s", "passes": [{"m", "s", "lat",
    "lng"}]} -- a pass is a time the track came within radius; another pass starts only after the truck had gone more than
    max(2 x radius, 1 km) away. None for a day with no points."""
    n = len(d.pts) // 2
    if n == 0:
        return None
    kx = KX0 * math.cos(math.radians(lat))
    xs = [(d.pts[2 * i + 1] - lng) * kx for i in range(n)]
    ys = [(d.pts[2 * i] - lat) * KY for i in range(n)]
    gap = max(2 * radius, 1000.0)
    best, passes, far = None, [], True

    def point(k: int, t: float) -> tuple[float, float, float]:
        if k + 1 >= n:
            return d.pts[2 * k], d.pts[2 * k + 1], d.cum[k]
        la = d.pts[2 * k] + t * (d.pts[2 * k + 2] - d.pts[2 * k])
        ln = d.pts[2 * k + 1] + t * (d.pts[2 * k + 3] - d.pts[2 * k + 1])
        return la, ln, d.cum[k] + t * (d.cum[k + 1] - d.cum[k])

    segs = range(n - 1) if n > 1 else range(1)
    for k in segs:
        if n > 1:
            m, t = _seg_dist(xs[k], ys[k], xs[k + 1], ys[k + 1])
        else:
            m, t = math.hypot(xs[0], ys[0]), 0.0
        if best is None or m < best[0]:
            best = (m, k, t)
        if m <= radius:
            if far or not passes:
                passes.append([m, k, t])
                far = False
            elif m < passes[-1][0]:
                passes[-1] = [m, k, t]
        elif m > gap:
            far = True
    la, ln, s = point(best[1], best[2])
    out = []
    for m, k, t in passes:
        pla, pln, ps = point(k, t)
        out.append({"m": m, "s": ps, "lat": pla, "lng": pln})
    return {"min_m": best[0], "at": (la, ln), "s": s, "passes": out}


def _minutes(ts, day: Optional[str] = None) -> Optional[float]:
    """Minutes from the midnight (Thai time) of `day` (default: the timestamp's own day): a trip of day D that ends at 00:20 on D+1 is
    1460, not 20 (review, 10 Dec 2026: sorted as 20 it went first and threw the day's times off)."""
    dt = gr.parse_ts(ts)
    if not dt:
        return None
    t = dt.astimezone(THAI_TZ)
    m = t.hour * 60 + t.minute + t.second / 60
    if day:
        try:
            m += (t.date() - date.fromisoformat(str(day)[:10])).days * 1440
        except ValueError:
            pass
    return m


def _hm(minute: float) -> str:
    m = int(round(minute / 5.0) * 5) % 1440                 # to the nearest five minutes: it is an estimate
    return f"{m // 60:02d}:{m % 60:02d}"


def _q(xs: list, f: float) -> float:
    xs = sorted(xs)
    if len(xs) == 1:
        return xs[0]
    i = f * (len(xs) - 1)
    lo = int(math.floor(i))
    hi = min(lo + 1, len(xs) - 1)
    return xs[lo] + (xs[hi] - xs[lo]) * (i - lo)


def usual_times(passes: list[tuple[str, float]], pass_days: int) -> list[dict]:
    """Pure. passes = [(day, minute)] -> the usual times: minutes within CLUSTER_MIN of the one before (and 2 x CLUSTER_MIN of the
    first) are one time -- a busy road's passes must not chain into one all-day "time" (review, 10 Dec 2026); a time is kept when
    it came on 2 or more days and at least a fifth of the pass days (else only the commonest); at most three, earliest first."""
    if not passes:
        return []
    ps = sorted(passes, key=lambda p: p[1])
    groups, cur = [], [ps[0]]
    for p in ps[1:]:
        if p[1] - cur[-1][1] <= CLUSTER_MIN and p[1] - cur[0][1] <= 2 * CLUSTER_MIN:   # no time stretched over 90 minutes
            cur.append(p)
        else:
            groups.append(cur)
            cur = [p]
    groups.append(cur)
    rows = []
    for g in groups:
        mins = [m for _, m in g]
        rows.append({"at": _hm(statistics.median(mins)), "from": _hm(_q(mins, 0.25)), "to": _hm(_q(mins, 0.75)),
                     "days": len({day for day, _ in g}), "_m": statistics.median(mins)})
    keep = [r for r in rows if r["days"] >= max(2, math.ceil(0.2 * pass_days))]
    if not keep:
        keep = [max(rows, key=lambda r: r["days"])]
    keep = sorted(sorted(keep, key=lambda r: -r["days"])[:3], key=lambda r: r["_m"])
    for r in keep:
        r.pop("_m")
    return keep


def _far_from_box(box, lat: float, lng: float, m: float) -> bool:
    if not box:
        return True
    dlat = m / KY
    dlng = m / (KX0 * math.cos(math.radians(lat)))
    return lat < box[0] - dlat or lat > box[2] + dlat or lng < box[1] - dlng or lng > box[3] + dlng


def near_routes(days: list[Day], vehicles: dict, lat: float, lng: float, radius: float) -> list[dict]:
    """Pure. Every truck whose stored route came within LIST_M of the point: how often, how close, about when. Sorted by the days it
    passed within the radius, then by how close it came."""
    by: dict = {}
    for d in days:
        t = by.setdefault(d.vid, {"driven": set(), "pass_days": set(), "best": None, "mins": [], "times": [], "stops": [], "weekdays": [0] * 7,
                                   "last": None, "example": None})
        t["driven"].add(d.day)
        if _far_from_box(d.box, lat, lng, LIST_M):
            continue
        r = day_passes(d, lat, lng, radius)
        if not r:
            continue
        if t["best"] is None or r["min_m"] < t["best"][0]:
            t["best"] = (r["min_m"], d.day, r["at"])
        for s in d.stops:
            if gr._valid(s.get("lat"), s.get("lng")) and gr.haversine((lat, lng), (float(s["lat"]), float(s["lng"]))) <= STOP_NEAR_M:
                a, b = _minutes(s.get("start_ts"), d.day), _minutes(s.get("end_ts"), d.day)
                if a is not None and b is not None:
                    t["stops"].append((d.day, a, max(0.0, b - a)))
        if not r["passes"]:
            continue
        t["pass_days"].add(d.day)
        t["mins"].append(min(p["m"] for p in r["passes"]))
        wd = date.fromisoformat(d.day).weekday()
        t["weekdays"][wd] += 1
        for p in r["passes"]:
            m = time_at(d.anchors, p["s"])
            if m is not None:
                t["times"].append((d.day, m))
        if t["last"] is None or d.day > t["last"][0]:
            near = min(r["passes"], key=lambda p: p["m"])
            t["last"] = (d.day, (near["lat"], near["lng"]), near["m"])
    out = []
    for vid, t in by.items():
        if t["best"] is None or t["best"][0] > LIST_M:
            continue
        v = vehicles.get(vid) or {}
        pass_days = len(t["pass_days"])
        example = t["last"] or (t["best"][1], t["best"][2], t["best"][0])
        stop_days = len({s[0] for s in t["stops"]})
        out.append({
            "vehicle_id": vid, "truck": v.get("vehicle_number"), "branch": v.get("branch"), "plate": v.get("plate_number"),
            "days_driven": len(t["driven"]), "pass_days": pass_days,
            "closest_m": round(t["best"][0]), "typical_m": round(statistics.median(t["mins"])) if t["mins"] else None,
            "times": usual_times(t["times"], pass_days), "timed_passes": len(t["times"]),
            "stops_near": {"days": stop_days, "at": _hm(statistics.median([s[1] for s in t["stops"]])),
                           "minutes": int(round(statistics.median([s[2] for s in t["stops"]])))} if t["stops"] else None,
            "weekdays": t["weekdays"], "last_pass": t["last"][0] if t["last"] else None,
            "example_day": example[0], "point": [round(example[1][0], 6), round(example[1][1], 6)], "point_m": round(example[2]), "road": None,
        })
    out.sort(key=lambda x: (-x["pass_days"], x["closest_m"], str(x["truck"] or "")))
    return out


# ------------------------------------------------------------------ road distance (OSRM)
_osrm_lock = threading.Lock()
_osrm_next = {"at": 0.0}
_osrm_cache: dict = {}


def _osrm_table(coords: list[tuple[float, float]], extra: str = "") -> dict:
    """One OSRM table call (kept 1.1 s from the last, answers kept an hour)."""
    key = (tuple((round(a, 5), round(b, 5)) for a, b in coords), extra)
    hit = _osrm_cache.get(key)
    if hit and time.monotonic() - hit[0] < 3600:
        return hit[1]
    with _osrm_lock:
        wait = _osrm_next["at"] - time.monotonic()
        if wait > 0:
            time.sleep(wait)
        _osrm_next["at"] = time.monotonic() + 1.1
    path = ";".join(f"{ln:.6f},{la:.6f}" for la, ln in coords)
    r = httpx.get(f"{OSRM}/table/v1/driving/{path}?annotations=distance,duration{extra}", timeout=TIMEOUT, headers={"User-Agent": UA})
    r.raise_for_status()
    body = r.json()
    if body.get("code") != "Ok":
        raise ValueError(body.get("code"))
    if len(_osrm_cache) > 500:
        _osrm_cache.clear()
    _osrm_cache[key] = (time.monotonic(), body)
    return body


def road_detours(lat: float, lng: float, points: list[tuple[float, float]]) -> tuple[list[Optional[dict]], Optional[float]]:
    """For each point (the nearest point of a truck's route): the road distance and time from there to (lat, lng) and back -- the
    detour off the route. Also how far the point is from the nearest road. ([None ...], None) when OSRM cannot be reached."""
    if not points:
        return [], None
    try:
        body = _osrm_table([(lat, lng)] + list(points))
    except (httpx.HTTPError, ValueError) as exc:
        logger.warning("gps near: OSRM failed: %r", exc)
        return [None] * len(points), None
    D, T = body.get("distances") or [], body.get("durations") or []
    out = []
    for i in range(1, len(points) + 1):
        try:
            go, back = D[i][0], D[0][i]
            tg, tb = T[i][0], T[0][i]
        except (IndexError, TypeError):
            go = back = tg = tb = None
        if None in (go, back, tg, tb):
            out.append(None)
        else:
            out.append({"to_m": round(go), "back_m": round(back), "detour_m": round(go + back), "detour_min": round((tg + tb) / 60)})
    snap = ((body.get("sources") or [{}])[0] or {}).get("distance")
    return out, (round(snap) if isinstance(snap, (int, float)) else None)


def road_from(lat: float, lng: float, points: list[tuple[float, float]]) -> list[Optional[dict]]:
    """Road distance and driving time from each point (a truck now) to (lat, lng); None each when OSRM cannot be reached."""
    if not points:
        return []
    n = len(points)
    try:
        body = _osrm_table([(lat, lng)] + list(points), "&sources=" + ";".join(str(i) for i in range(1, n + 1)) + "&destinations=0")
    except (httpx.HTTPError, ValueError) as exc:
        logger.warning("gps near now: OSRM failed: %r", exc)
        return [None] * n
    D, T = body.get("distances") or [], body.get("durations") or []
    out = []
    for i in range(n):
        try:
            m, s = D[i][0], T[i][0]
        except (IndexError, TypeError):
            m = s = None
        out.append(None if m is None or s is None else {"m": round(m), "min": round(s / 60)})
    return out


# ------------------------------------------------------------------ the stored days (I/O, kept)
_days = {"key": None, "at": 0.0, "days": [], "vehicles": {}}
_days_lock = threading.Lock()
LOAD_DAYS = max(WINDOWS)


def _load(today: date) -> tuple[list[Day], dict]:
    """The last LOAD_DAYS stored days of every truck, decoded and timed; read again when a newer day has been fetched, or after an hour."""
    from app import supabase
    if not gr.has_v114():
        raise NearError("ยังไม่ได้เปิดที่เก็บประวัติเส้นทาง (ตารางในฐานข้อมูลยังไม่มี)")
    marked = supabase.select("cartrack_days", {"select": "day,fetched_at", "order": "fetched_at.desc.nullslast", "limit": "1"})
    key = (today.isoformat(), str(marked[0].get("fetched_at")) if marked else None)
    with _days_lock:
        if _days["key"] == key and time.monotonic() - _days["at"] < CACHE_SECONDS:
            return _days["days"], _days["vehicles"]
        since = (today - timedelta(days=LOAD_DAYS)).isoformat()
        win = {"day": f"gte.{since}", "and": f"(day.lt.{today.isoformat()})"}
        tracks = supabase.select_all_parallel("cartrack_tracks", {"select": "vehicle_id,day,points,stops", "n": "gt.1", **win,
                                                                   "order": "vehicle_id.asc,day.asc"})
        trips = supabase.select_all_parallel("cartrack_trips", {"select": "vehicle_id,day,start_ts,end_ts,start_lat,start_lng,end_lat,end_lng,km",
                                                                 **win, "order": "vehicle_id.asc,day.asc,trip_id.asc"})
        vehicles = {v["id"]: v for v in supabase.select_all("vehicles", {"select": "id,vehicle_number,plate_number,branch", "order": "id.asc"})}
        events: dict = {}
        for t in trips:
            k = (t["vehicle_id"], str(t["day"])[:10])
            a, b = _minutes(t.get("start_ts"), k[1]), _minutes(t.get("end_ts"), k[1])
            if a is None or b is None or not gr._valid(t.get("start_lat"), t.get("start_lng")) or not gr._valid(t.get("end_lat"), t.get("end_lng")):
                continue
            events.setdefault(k, []).append({"kind": "trip", "a": a, "b": b, "a_ll": (float(t["start_lat"]), float(t["start_lng"])),
                                             "b_ll": (float(t["end_lat"]), float(t["end_lng"])), "km": gr._num(t.get("km"))})
        days = []
        for r in tracks:
            pts = gr.decode_polyline(r.get("points") or "")
            if not pts:
                continue
            k = (r["vehicle_id"], str(r["day"])[:10])
            stops = r.get("stops") if isinstance(r.get("stops"), list) else []
            ev = list(events.get(k, []))
            for st in stops:
                a, b = _minutes(st.get("start_ts"), k[1]), _minutes(st.get("end_ts"), k[1])
                if a is not None and b is not None and gr._valid(st.get("lat"), st.get("lng")):
                    ev.append({"kind": "stop", "a": a, "b": b, "ll": (float(st["lat"]), float(st["lng"]))})
            days.append(Day(k[0], k[1], pts, ev, stops))
        _days.update(key=key, at=time.monotonic(), days=days, vehicles=vehicles)
        return days, vehicles


def _check_point(lat, lng) -> tuple[float, float]:
    try:
        la, ln = float(lat), float(lng)
    except (TypeError, ValueError):
        raise NearError("พิกัดไม่ถูกต้อง")
    if not _in_th(la, ln):
        raise NearError("จุดนี้ไม่อยู่ในประเทศไทย")
    return la, ln


def near(lat, lng, window: int = DEFAULT_WINDOW, radius: int = DEFAULT_RADIUS, road: bool = True, today: Optional[date] = None) -> dict:
    """GET /api/gps/near: whose route passes closest to the point, over the last `window` stored days, with the road detour for the
    first ROAD_TOP trucks listed."""
    la, ln = _check_point(lat, lng)
    window = window if window in WINDOWS else DEFAULT_WINDOW
    radius = radius if radius in RADII else DEFAULT_RADIUS
    from app import cartrack
    today = today or cartrack.thai_now().date()
    all_days, vehicles = _load(today)
    since = (today - timedelta(days=window)).isoformat()
    days = [d for d in all_days if d.day >= since]
    trucks = near_routes(days, vehicles, la, ln, radius)
    off_road = None
    road_ok = None
    if road and trucks:
        top = trucks[:ROAD_TOP]
        for t in top:
            if t["point_m"] <= ON_ROUTE_M:
                t["road"] = {"to_m": 0, "back_m": 0, "detour_m": 0, "detour_min": 0, "on_route": True}
        ask = [t for t in top if t["road"] is None]
        got, off_road = road_detours(la, ln, [tuple(t["point"]) for t in ask])
        for t, g in zip(ask, got):
            t["road"] = g
        road_ok = any(g is not None for g in got) if ask else True
    gps_trucks = len({d.vid for d in days})
    return {"point": {"lat": la, "lng": ln}, "window": window, "radius": radius, "since": since, "until": (today - timedelta(days=1)).isoformat(),
            "trucks": trucks, "gps_trucks": gps_trucks, "road": road_ok, "off_road_m": off_road}


def near_now(lat, lng) -> dict:
    """GET /api/gps/near-now: every truck reporting now, nearest first -- by road (OSRM) when it can be had, else in a straight line.
    A truck whose box has gone silent is listed last, apart."""
    la, ln = _check_point(lat, lng)
    live = gr.live()
    rows = []
    for t in live.get("trucks") or []:
        if not gr._valid(t.get("lat"), t.get("lng")):
            continue
        rows.append({k: t.get(k) for k in ("vehicle_id", "truck", "branch", "plate", "lat", "lng", "speed", "ignition", "moving", "event_ts",
                                            "address", "silent", "box_off")}
                    | {"straight_m": round(gr.haversine((la, ln), (float(t["lat"]), float(t["lng"])))), "road": None})
    live_rows = [r for r in rows if not r["silent"] and not r["box_off"]]
    got = road_from(la, ln, [(float(r["lat"]), float(r["lng"])) for r in live_rows])
    for r, g in zip(live_rows, got):
        r["road"] = g
    key = lambda r: (bool(r["silent"] or r["box_off"]), r["road"]["min"] if r["road"] else math.inf, r["straight_m"])
    rows.sort(key=key)
    return {"point": {"lat": la, "lng": ln}, "at": live.get("at"), "trucks": rows, "road": any(g is not None for g in got) if got else None}
