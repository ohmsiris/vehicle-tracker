"""
ความเร็ว · ติดเครื่อง on เส้นทางรถ (GPS) -- owner, 24 Dec 2026 (he saw a mockup with a month of real numbers and said "yes looks
good"): which trucks drive over the speed line, how often, and how long the engines run while the trucks stand still.

What the data is:
  * cartrack_trips.max_speed is the TOP speed of a trip, nothing more: Cartrack does not say where on the road or for how long. So
    the count is "trips whose top speed reached the line", per truck. A truck is over the line when max_speed >= the line of its
    class (รถเล็ก 100, รถใหญ่ 90 km/h -- settings). Speeds over MAX_REAL_KMH are GPS glitches (194 and 295 were seen) and are dropped.
  * cartrack_trips.idle_s is the time of a trip the engine ran while the truck stood. A route run is usually ONE trip from the plant
    back to the plant (the engine is not switched off at the shops), so this includes the time unloading at the shops: it is "engine
    on, not moving", not "wasted" -- the page says so. The share is idle_s over the trips' own time.
  * GPS Universe trucks are in the same table (trip_id starts with "u", app/universe.py), with a top speed and idling from the day
    Universe began sending speed and ignition; the days before have neither (max_speed / idle_s null) and are not judged.
  * The two suppliers cut a day differently, so their idling is NOT one measure. A Cartrack trip is ignition on to ignition off and
    its idle_s is Cartrack's own figure. A Universe trip is only the driving between two stops (universe.trips_of): the engine left
    running at a shop is on the stop (cartrack_tracks.stops[].engine_on_min), so the view adds the stops' engine time to a Universe
    day's idling and engine time (stop_idle_s) and stop_rows() lists a long one beside Cartrack's long-idling trips. IceBox counts
    every minute of a stop; Cartrack reports less for the same kind of day (Oct-Dec 2026: about 40% of what IceBox's own stops
    say for its route trucks). So a Universe truck's share is shown but never coloured or put in ต้องดู by the levels
    (idle_wide), and the page says why. Two hours of engine at one spot is the same fact for both and is flagged for both.
  * The driver is the truck's main driver (vehicles.main_driver_id): GPS does not know who drove.

Nothing is stored. The numbers come from gps_speed_days (schema_v141: one row a truck a day, the day's top speeds of 70+ as a list,
so the lines can be changed without touching the database) and, for the lists, the period's fast and long-idling trips. The year's
months are calendar months (driving has nothing to do with the pay month); the period on the page is any days up to MAX_DAYS.
The settings are in gps_speed_settings (schema_v141). The owner's alone (main.py), like the rest of เส้นทางรถ.
"""
from collections import defaultdict
from datetime import date, datetime, timedelta
from typing import Optional

from app import supabase
from app.cartrack import THAI_TZ
from app.gps_routes import HOME_WORD, parse_ts

MAX_REAL_KMH = 160        # a higher top speed is a GPS glitch (the view drops it too)
VIEW_MIN_KMH = 70         # the view keeps a day's top speeds from here up: a line cannot be lower
MAX_DAYS = 93
DEFAULT_DAYS = 30
MONTHS = 12               # the trend: this many calendar months, the newest one still running
DROVE_KM = 1.0            # a day with this many km is a day the truck drove
EVERY_DAY_MIN = 5         # "over the line every day" is said only of a truck that drove this many days
TREND_MIN_KM = 200        # a month with fewer km (or TREND_MIN_H engine hours) is a gap in the 12-month line
TREND_MIN_H = 20
TREND_UP, TREND_DOWN = 1.25, 0.75     # the last 3 months against the 3 before
TREND_FLOOR_RATE = 1.0    # ... judged only when either side reaches this many trips per 1,000 km
TREND_FLOOR_PCT = 8.0     # ... or this idling share
LIST_N = 8                # the fastest trips / the longest idling shown
LONG_IDLE_S = 3600        # the idling list is read from trips with this much
STILL_KM = 0.5            # a trip shorter than this did not move the truck
STILL_FLAG_S = 2 * 3600   # ต้องดู: the engine ran this long in a trip that did not move the truck
JUMP_FACTOR, JUMP_MIN = 2.0, 10       # ต้องดู: over-the-line trips this many times the truck's earlier months, and at least this many
OFTEN_SHARE = 0.8         # ต้องดู: over the line on this share of its driving days
OFTEN_BAD_RATE = 5.0      # ... red from this many trips per 1,000 km, amber under it
BETTER_RATE, BETTER_MONTHS = 3.0, 3   # ต้องดู (green): none in the period, and this many per 1,000 km in at least this many earlier months
BETTER_MIN_DAYS = 10
WATCH_N = 10
SMALL = "รถเล็ก"
SPEED_TAGS = ("เร็วเกินทุกวัน", "เร็วเกินเพิ่มขึ้น", "เร็วเกินบ่อย", "ดีขึ้น")

DEFAULTS = {
    "line_small": 100,    # km/h: a รถเล็ก trip whose top speed reaches this is over the line
    "line_big": 90,       # km/h: รถใหญ่
    "over_more": 10,      # km/h over the line that counts as "well over"
    "idle_red": 35,       # % of engine time standing: red from here
    "idle_amber": 25,     # ... amber from here
    "lph_small": 0.8,     # litres an hour a รถเล็ก burns standing with the engine on (an estimate, the owner's to set)
    "lph_big": 1.5,       # ... a รถใหญ่
    "fuel_price": 32.0,   # baht a litre, for the estimate
}
_LIMITS = {"line_small": (VIEW_MIN_KMH, 150), "line_big": (VIEW_MIN_KMH, 150), "over_more": (5, 50), "idle_red": (1, 100),
           "idle_amber": (1, 100), "lph_small": (0.1, 10), "lph_big": (0.1, 10), "fuel_price": (1, 200)}
_LABELS = {"line_small": "ความเร็วรถเล็ก", "line_big": "ความเร็วรถใหญ่", "over_more": "เกินไปอีกกี่ กม./ชม.", "idle_red": "จอดติดเครื่อง สีแดง",
           "idle_amber": "จอดติดเครื่อง สีเหลือง", "lph_small": "ลิตรต่อชั่วโมง รถเล็ก", "lph_big": "ลิตรต่อชั่วโมง รถใหญ่", "fuel_price": "ราคาน้ำมัน"}
_WHOLE = ("line_small", "line_big", "over_more", "idle_red", "idle_amber")


class SpeedError(Exception):
    """A message for the page (Thai)."""


# ------------------------------------------------------------------ pure helpers
def _f(x) -> float:
    try:
        return float(x or 0)
    except (TypeError, ValueError):
        return 0.0


def _day(x) -> Optional[date]:
    try:
        return x if isinstance(x, date) else date.fromisoformat(str(x)[:10])
    except ValueError:
        return None


def line_of(vehicle_class: Optional[str], settings: dict) -> int:
    """The speed line of a truck: รถเล็ก has its own, everything else is a รถใหญ่."""
    return int(settings["line_small"] if vehicle_class == SMALL else settings["line_big"])


def lph_of(vehicle_class: Optional[str], settings: dict) -> float:
    return float(settings["lph_small"] if vehicle_class == SMALL else settings["lph_big"])


def month_keys(last: date, n: int = MONTHS) -> list[str]:
    """The n calendar months ending with last's, oldest first: ["2026-01", ...]."""
    y, m, out = last.year, last.month, []
    for _ in range(n):
        out.append(f"{y:04d}-{m:02d}")
        y, m = (y, m - 1) if m > 1 else (y - 1, 12)
    return out[::-1]


def tally(rows: list[dict], line: int, more: int) -> dict:
    """One truck's day rows (gps_speed_days) added up: the trips over its line, the days, the km, the engine and idling time."""
    out = {"days": 0, "km": 0.0, "km_speed": 0.0, "over": 0, "over_more": 0, "days_over": 0, "days_speed": 0, "top": None,
           "idle_s": 0, "run_s": 0, "stop_idle_s": 0, "first_speed": None, "first_idle": None}
    for r in rows:
        km = _f(r.get("km"))
        if km >= DROVE_KM:
            out["days"] += 1
        out["km"] += km
        speeds = [int(s) for s in r.get("speeds") or [] if s is not None and s <= MAX_REAL_KMH]
        n = sum(1 for s in speeds if s >= line)
        out["over"] += n
        out["over_more"] += sum(1 for s in speeds if s >= line + more)
        out["days_over"] += 1 if n else 0
        if int(r.get("speed_trips") or 0):
            out["km_speed"] += _f(r.get("km_speed"))
            out["days_speed"] += 1 if km >= DROVE_KM else 0
            if out["first_speed"] is None or str(r.get("day")) < out["first_speed"]:
                out["first_speed"] = str(r.get("day"))[:10]
        top = r.get("top")
        if top is not None and (out["top"] is None or int(top) > out["top"]):
            out["top"] = int(top)
        run = int(r.get("run_s") or 0)
        if run:
            out["idle_s"] += int(r.get("idle_s") or 0)
            out["run_s"] += run
            out["stop_idle_s"] += int(r.get("stop_idle_s") or 0)
            if out["first_idle"] is None or str(r.get("day")) < out["first_idle"]:
                out["first_idle"] = str(r.get("day"))[:10]
    return out


def stop_rows(tracks: list[dict]) -> list[dict]:
    """Pure. GPS Universe days' stored stops (cartrack_tracks: vehicle_id, day, stops) -> the long ones with the engine left on, shaped
    as trips so they sit in the same list as Cartrack's: a Universe trip is only the driving between two stops, so an hour of engine
    at one spot is on the stop, never in a trip (schema_v141.sql). km 0: the truck stood."""
    out = []
    for k in tracks:
        for s in k.get("stops") or []:
            on = s.get("engine_on_min") if isinstance(s, dict) else None
            if on is None or float(on) * 60 < LONG_IDLE_S or not parse_ts(s.get("start_ts")):
                continue
            place = s.get("geofence") or s.get("place")
            out.append({"trip_id": f"stop-{k.get('vehicle_id')}-{s.get('start_ts')}", "vehicle_id": k.get("vehicle_id"), "day": k.get("day"),
                        "start_ts": s.get("start_ts"), "end_ts": s.get("end_ts"), "km": 0, "idle_s": int(round(float(on) * 60)),
                        "max_speed": None, "start_place": s.get("place"), "end_place": s.get("place"),
                        "start_geofence": s.get("geofence"), "end_geofence": s.get("geofence")})
    return out


def rate(over: int, km: float) -> Optional[float]:
    """Trips over the line per 1,000 km; None without km."""
    return round(1000 * over / km, 1) if km > 0 else None


def share(idle_s: float, run_s: float) -> Optional[float]:
    """Idling as a % of the engine's time; None when the engine time is not known."""
    return round(100 * idle_s / run_s, 1) if run_s > 0 else None


def trend(values: list[Optional[float]], floor: float) -> Optional[str]:
    """Where a 12-month line is heading: the mean of its last 3 known months against the 3 before. "up" = worse (more speeding, more
    idling), "down" = better, None = about the same, too small to say (both sides under `floor`), or fewer than 6 known months."""
    known = [v for v in values if v is not None]
    if len(known) < 6:
        return None
    a, b = sum(known[-3:]) / 3, sum(known[-6:-3]) / 3
    if max(a, b) < floor:
        return None
    if a > b * TREND_UP:
        return "up"
    if a < b * TREND_DOWN:
        return "down"
    return None


def place_name(t: dict, end: str) -> str:
    """Where a trip started or ended, short: the owner's geofence, or the address without the postcode, province and country."""
    geo = (t.get(f"{end}_geofence") or "").strip()
    if geo:
        return geo
    parts = [p.strip() for p in str(t.get(f"{end}_place") or "").split(",") if p.strip()]
    parts = [p for p in parts if not (p.isdigit() and len(p) == 5) and p != "ประเทศไทย"]
    if len(parts) > 2 and parts[-1] == "สระบุรี":           # the province: every trip is in it, the district before it says more
        parts = parts[:-1]
    return ", ".join(parts[:3]) or "-"


def truck_label(v: dict) -> str:
    return f"รถ {v.get('vehicle_number') or '?'} {v.get('branch') or ''}".strip()


def hm_text(seconds: float) -> str:
    m = int(round(seconds / 60))
    return f"{m // 60} ชม. {m % 60} นาที" if m >= 60 else f"{m} นาที"


def _dm(day: str) -> str:
    return f"{day[8:10]}/{day[5:7]}"


# ------------------------------------------------------------------ the board
def build(start: date, end: date, vehicles: list[dict], drivers: list[dict], days: list[dict], trips: list[dict], settings: dict) -> dict:
    """Pure. start..end = the period (end = the last day with stored data). days = gps_speed_days rows from the first of the 12
    months (and from the period before, for เทียบช่วงก่อน) to end; trips = the period's trips that were fast or idled long."""
    more = int(settings["over_more"])
    n_days = (end - start).days + 1
    prev_start, prev_end = start - timedelta(days=n_days), start - timedelta(days=1)
    months = month_keys(end)
    by_vid = {v["id"]: v for v in vehicles}
    nick = {d["id"]: (d.get("nickname") or d.get("name") or "").strip() for d in drivers}
    rows_by = defaultdict(list)
    for r in days:
        d = _day(r.get("day"))
        if d and r.get("vehicle_id") in by_vid:
            rows_by[r["vehicle_id"]].append((d, r))

    trucks, fleet_month = [], {m: {"over": 0, "km": 0.0, "idle_s": 0, "run_s": 0} for m in months}
    tot = {"over": 0, "over_small": 0, "over_big": 0, "km": 0.0, "km_speed": 0.0, "idle_s": 0, "run_s": 0, "litres": 0.0}
    prev_tot = {"over": 0, "km_speed": 0.0, "idle_s": 0, "run_s": 0, "top": None}
    for vid, rows in rows_by.items():
        v = by_vid[vid]
        line = line_of(v.get("vehicle_class"), settings)
        cur = tally([r for d, r in rows if start <= d <= end], line, more)
        if not cur["days"] and not cur["km"]:
            continue                                                      # no driving in the period: not on the board
        prev = tally([r for d, r in rows if prev_start <= d <= prev_end], line, more)
        m_over, m_idle = [], []
        for m in months:
            t = tally([r for d, r in rows if d.isoformat()[:7] == m and d <= end], line, more)
            m_over.append(rate(t["over"], t["km_speed"]) if t["km_speed"] >= TREND_MIN_KM else None)
            m_idle.append(share(t["idle_s"], t["run_s"]) if t["run_s"] >= TREND_MIN_H * 3600 else None)
            fm = fleet_month[m]
            fm["over"] += t["over"]; fm["km"] += t["km_speed"]; fm["idle_s"] += t["idle_s"]; fm["run_s"] += t["run_s"]
        speed_known, idle_known = cur["days_speed"] > 0, cur["run_s"] > 0
        first_drive = min((d.isoformat() for d, r in rows if start <= d <= end and _f(r.get("km")) >= DROVE_KM), default=None)
        since = cur["first_speed"] if speed_known and first_drive and cur["first_speed"] > first_drive else None
        small = v.get("vehicle_class") == SMALL
        litres = cur["idle_s"] / 3600 * lph_of(v.get("vehicle_class"), settings)
        trucks.append({
            "vehicle_id": vid, "number": v.get("vehicle_number"), "plate": v.get("plate_number"), "branch": v.get("branch"),
            "class": v.get("vehicle_class"), "usage": v.get("usage"), "driver": nick.get(v.get("main_driver_id")) or None,
            "source": "universe" if any(r.get("universe") for d, r in rows if start <= d <= end) else "cartrack",
            "line": line, "since": since, "speed_known": speed_known, "idle_known": idle_known,
            "idle_wide": cur["stop_idle_s"] > 0,       # its idling counts every stop (Universe): not Cartrack's measure, never coloured
            "days": cur["days"], "km": round(cur["km"]), "days_speed": cur["days_speed"],
            "over": cur["over"], "per_1000": rate(cur["over"], cur["km_speed"]) if speed_known else None, "over_more": cur["over_more"],
            "days_over": cur["days_over"], "top": cur["top"],
            "idle_h": round(cur["idle_s"] / 3600, 1) if idle_known else None, "idle_pct": share(cur["idle_s"], cur["run_s"]),
            "idle_per_day": round(cur["idle_s"] / 3600 / cur["days"], 1) if idle_known and cur["days"] else None,
            "months_over": m_over, "months_idle": m_idle,
            "trend_over": trend(m_over, TREND_FLOOR_RATE), "trend_idle": trend(m_idle, TREND_FLOOR_PCT),
            "prev": {"over": prev["over"], "per_1000": rate(prev["over"], prev["km_speed"]), "idle_pct": share(prev["idle_s"], prev["run_s"]),
                     "days": prev["days"]},
        })
        tot["over"] += cur["over"]; tot["over_small" if small else "over_big"] += cur["over"]
        tot["km"] += cur["km"]; tot["km_speed"] += cur["km_speed"]; tot["idle_s"] += cur["idle_s"]; tot["run_s"] += cur["run_s"]
        tot["litres"] += litres
        prev_tot["over"] += prev["over"]; prev_tot["km_speed"] += prev["km_speed"]; prev_tot["idle_s"] += prev["idle_s"]; prev_tot["run_s"] += prev["run_s"]
        if prev["top"] is not None and (prev_tot["top"] is None or prev["top"] > prev_tot["top"]):
            prev_tot["top"] = prev["top"]
    trucks.sort(key=lambda t: (-t["over"], -(t["idle_pct"] or 0), str(t["branch"] or ""), str(t["number"] or "")))
    on_board = {t["vehicle_id"]: t for t in trucks}

    # the period's trips: the hours the fast ones set off, the fastest, the longest idling
    hours, fast, idlers = [0] * 24, [], []
    for t in trips:
        v = by_vid.get(t.get("vehicle_id"))
        a, b = parse_ts(t.get("start_ts")), parse_ts(t.get("end_ts"))
        d = _day(t.get("day"))
        if not v or not a or not d or not (start <= d <= end) or t.get("vehicle_id") not in on_board:
            continue
        at = a.astimezone(THAI_TZ)
        sp, idle = t.get("max_speed"), int(t.get("idle_s") or 0)
        km = _f(t.get("km"))
        row = {"vehicle_id": t["vehicle_id"], "day": d.isoformat(), "at": at.isoformat(), "km": round(km, 1),
               "from": place_name(t, "start"), "to": place_name(t, "end"),
               "trip_min": int(round((b - a).total_seconds() / 60)) if b and b >= a else None}
        if sp is not None and line_of(v.get("vehicle_class"), settings) <= int(sp) <= MAX_REAL_KMH:
            hours[at.hour] += 1
            fast.append({**row, "speed": int(sp), "well_over": int(sp) >= line_of(v.get("vehicle_class"), settings) + more})
        if idle >= LONG_IDLE_S:
            idlers.append({**row, "idle_min": int(round(idle / 60)), "still": km < STILL_KM})
    fast.sort(key=lambda r: r["at"], reverse=True)          # the fastest first, the newest first among equals
    fast.sort(key=lambda r: -r["speed"])
    idlers.sort(key=lambda r: r["at"], reverse=True)
    idlers.sort(key=lambda r: -r["idle_min"])

    every = [t for t in trucks if t["over"] and t["days_speed"] >= EVERY_DAY_MIN and t["days_over"] == t["days_speed"]]
    top_truck = max((t for t in trucks if t["top"] is not None), key=lambda t: t["top"], default=None)
    top_trip = next((r for r in fast if top_truck and r["vehicle_id"] == top_truck["vehicle_id"] and r["speed"] == top_truck["top"]), None)
    totals = {
        "trucks": len(trucks), "over": tot["over"], "over_small": tot["over_small"], "over_big": tot["over_big"], "km": round(tot["km"]),
        "per_1000": rate(tot["over"], tot["km_speed"]), "every_day": [t["vehicle_id"] for t in every],
        "top": {"speed": top_truck["top"], "vehicle_id": top_truck["vehicle_id"], "at": top_trip["at"] if top_trip else None} if top_truck else None,
        "idle_h": round(tot["idle_s"] / 3600, 1), "run_h": round(tot["run_s"] / 3600, 1), "idle_pct": share(tot["idle_s"], tot["run_s"]),
        "litres": round(tot["litres"]), "baht": round(round(tot["litres"]) * float(settings["fuel_price"]), 2),
    }
    prev_totals = {"start": prev_start.isoformat(), "end": prev_end.isoformat(), "over": prev_tot["over"],
                   "per_1000": rate(prev_tot["over"], prev_tot["km_speed"]), "top": prev_tot["top"],
                   "idle_h": round(prev_tot["idle_s"] / 3600, 1), "idle_pct": share(prev_tot["idle_s"], prev_tot["run_s"])}
    month_rows = [{"month": m, "over": fm["over"], "km": round(fm["km"]), "per_1000": rate(fm["over"], fm["km"]),
                   "idle_pct": share(fm["idle_s"], fm["run_s"]), "partial": m == months[-1] and (end + timedelta(days=1)).month == end.month}
                  for m, fm in fleet_month.items()]
    return {"start": start.isoformat(), "end": end.isoformat(), "days": n_days, "settings": settings, "totals": totals, "prev": prev_totals,
            "trucks": trucks, "months": month_rows, "hours": hours, "fastest": fast[:LIST_N], "idlers": idlers[:LIST_N],
            "watch": watch(trucks, idlers, by_vid, settings)}


def watch(trucks: list[dict], idlers: list[dict], by_vid: dict, settings: dict) -> list[dict]:
    """ต้องดู: what the owner should look at, the worst first; the improvements (green) last. {level: bad|warn|ok, tag, vehicle_id,
    title, text}. Every line is a fact from the numbers -- none of them explains a gap."""
    out = []
    def add(rank, level, tag, t, text):
        v = by_vid.get(t["vehicle_id"]) or {}
        title = truck_label(v) + (" (รถใหญ่)" if v.get("vehicle_class") != SMALL and tag in SPEED_TAGS else "")   # its line is the lower one
        out.append((rank, {"level": level, "tag": tag, "vehicle_id": t["vehicle_id"], "title": title, "text": text}))

    for t in trucks:
        if not t["over"]:
            continue
        line = t["line"]
        if t["days_speed"] >= EVERY_DAY_MIN and t["days_over"] == t["days_speed"]:
            bits = [f"เร็วเกิน {line} ครบ {t['days_over']} จาก {t['days_speed']} วัน", f"รวม {t['over']} เที่ยว", f"เร็วสุด {t['top']}"]
            if t["trend_over"] == "up":
                bits.append("3 เดือนล่าสุดเพิ่มขึ้น")
            add((0, -t["over"]), "bad", "เร็วเกินทุกวัน", t, " ".join(bits[:3]) + (" · " + bits[3] if len(bits) > 3 else ""))
            continue
        # a jump: the period against the same number of days at the truck's earlier pace (months 4-9 back of the 12)
        earlier = [m for m in t["months_over"][:-3] if m is not None][-6:]
        per = t["per_1000"] or 0
        if len(earlier) >= 3 and t["over"] >= JUMP_MIN and per >= JUMP_FACTOR * max(sum(earlier) / len(earlier), 0.1):
            add((1, -t["over"]), "bad", "เร็วเกินเพิ่มขึ้น", t,
                f"เกิน {line} ไป {t['over']} เที่ยว ใน {t['days_over']} วัน · {per:g} ต่อ 1,000 กม. จากเดิมราว {sum(earlier) / len(earlier):.1f}")
        elif t["days_speed"] >= EVERY_DAY_MIN and t["days_over"] >= OFTEN_SHARE * t["days_speed"]:
            add((2, -t["over"]), "bad" if per >= OFTEN_BAD_RATE else "warn", "เร็วเกินบ่อย", t,
                f"เร็วเกิน {line} ใน {t['days_over']} จาก {t['days_speed']} วัน รวม {t['over']} เที่ยว เร็วสุด {t['top']}")
    red = float(settings["idle_red"])
    for t in trucks:
        p = t["idle_pct"]
        if p is None or t["days"] < EVERY_DAY_MIN or t.get("idle_wide"):       # the levels are for Cartrack's measure
            continue
        if p >= red:
            add((4, -p), "bad", "จอดติดเครื่องนาน", t, f"{p:.0f}% ของเวลาเครื่องติด · {t['idle_h']:g} ชม. ใน {t['days']} วัน วันละ {t['idle_per_day']:g} ชม.")
    seen = set()
    for r in idlers:
        if r["still"] and r["idle_min"] * 60 >= STILL_FLAG_S and r["vehicle_id"] not in seen:
            seen.add(r["vehicle_id"])
            t = next(x for x in trucks if x["vehicle_id"] == r["vehicle_id"])
            add((3, -r["idle_min"]), "bad", "ติดเครื่อง รถไม่ขยับ", t,
                f"{_dm(r['day'])} เวลา {r['at'][11:16]} ติดเครื่อง {hm_text(r['idle_min'] * 60)} ที่ {r['from']} รถไม่ขยับ")
    for t in trucks:
        was = [m for m in t["months_over"][:-3] if m is not None]
        if t["speed_known"] and not t["over"] and t["days_speed"] >= BETTER_MIN_DAYS and sum(1 for m in was if m >= BETTER_RATE) >= BETTER_MONTHS:
            add((9, 0), "ok", "ดีขึ้น", t, f"ไม่เร็วเกิน {t['line']} เลยใน {t['days_speed']} วัน · เคยถึง {max(was):g} เที่ยวต่อ 1,000 กม.")
    out.sort(key=lambda x: x[0])
    bad = [w for _, w in out if w["level"] != "ok"][:WATCH_N]
    return bad + [w for _, w in out if w["level"] == "ok"][:2]


# ------------------------------------------------------------------ settings
def _stored() -> dict:
    try:
        rows = supabase.select_all("gps_speed_settings", {"select": "key,value", "order": "key.asc"})
    except supabase.SupabaseError:
        return {}
    return {r["key"]: r["value"] for r in rows}


def get_settings() -> dict:
    out = dict(DEFAULTS)
    for k, v in _stored().items():
        if k in DEFAULTS and isinstance(v, (int, float)) and not isinstance(v, bool):
            out[k] = v
    return out


def clean_settings(data: dict, current: Optional[dict] = None) -> dict:
    """What the page sends -> what is kept (only the keys sent). Raises SpeedError (Thai) on anything wrong."""
    out = {}
    for k in DEFAULTS:
        if k not in (data or {}):
            continue
        raw = data[k]
        try:
            n = float(str(raw).replace(",", "").strip())
        except (TypeError, ValueError):
            raise SpeedError(f"{_LABELS[k]}: ต้องเป็นตัวเลข")
        lo, hi = _LIMITS[k]
        if isinstance(raw, bool) or n != n or not (lo <= n <= hi):
            raise SpeedError(f"{_LABELS[k]}: ใส่ได้ {lo:g} ถึง {hi:g}")
        out[k] = int(round(n)) if k in _WHOLE else round(n, 2)
    merged = {**(current or DEFAULTS), **out}
    if merged["idle_amber"] > merged["idle_red"]:
        raise SpeedError("จอดติดเครื่อง: สีเหลืองต้องไม่มากกว่าสีแดง")
    return out


def settings_view() -> dict:
    return {"settings": get_settings(), "defaults": dict(DEFAULTS)}


def save_settings(data: dict, who: str) -> dict:
    values = clean_settings(data or {}, get_settings())
    if values:
        try:
            supabase.insert("gps_speed_settings", [{"key": k, "value": v, "updated_by": who} for k, v in values.items()], on_conflict="key")
        except supabase.SupabaseError as exc:
            raise SpeedError(f"บันทึกไม่สำเร็จ: {exc}")
    return settings_view()


# ------------------------------------------------------------------ the report
def default_period(today: date) -> tuple[date, date]:
    """The last DEFAULT_DAYS days that are stored: up to yesterday (a day is stored the night after)."""
    end = today - timedelta(days=1)
    return end - timedelta(days=DEFAULT_DAYS - 1), end


def report(start: Optional[date] = None, end: Optional[date] = None, today: Optional[date] = None, branch: str = "") -> dict:
    """The board for start..end (default: the last 30 stored days). branch = one branch's trucks alone ("" = every branch)."""
    today = today or datetime.now(THAI_TZ).date()
    if not start or not end:
        start, end = default_period(today)
    if end < start:
        start, end = end, start
    if (end - start).days + 1 > MAX_DAYS:
        raise SpeedError(f"เลือกได้ไม่เกิน {MAX_DAYS} วัน")
    data_to = min(end, today - timedelta(days=1))          # days are stored the night after; today is not in yet
    settings = get_settings()
    if data_to < start:
        out = build(start, start, [], [], [], [], settings)
        out.update({"end": end.isoformat(), "data_to": None, "branch": branch or "", "branches": []})
        return out
    n_days = (data_to - start).days + 1
    first = min(date.fromisoformat(month_keys(data_to)[0] + "-01"), start - timedelta(days=n_days))
    low = min(int(settings["line_small"]), int(settings["line_big"]))
    try:
        vehicles, drivers, days, trips = supabase.parallel(
            lambda: supabase.select_all("vehicles", {"select": "id,vehicle_number,plate_number,branch,vehicle_class,usage,main_driver_id",
                                                     "order": "id.asc"}),
            lambda: supabase.select_all("drivers", {"select": "id,name,nickname", "order": "id.asc"}),
            lambda: supabase.select_all("gps_speed_days", {"select": "*", "day": f"gte.{first.isoformat()}",
                                                           "and": f"(day.lte.{data_to.isoformat()})", "order": "day.asc,vehicle_id.asc"}),
            lambda: supabase.select_all("cartrack_trips", {
                "select": "trip_id,vehicle_id,day,start_ts,end_ts,km,idle_s,max_speed,start_place,end_place,start_geofence,end_geofence",
                "day": f"gte.{start.isoformat()}", "and": f"(day.lte.{data_to.isoformat()})",
                "or": f"(max_speed.gte.{low},idle_s.gte.{LONG_IDLE_S})", "order": "start_ts.asc,trip_id.asc"}))
    except supabase.SupabaseError as exc:
        if "gps_speed_days" in str(exc):
            raise SpeedError("ยังไม่ได้เพิ่มตาราง gps_speed_days ในฐานข้อมูล (schema_v141.sql)")
        raise SpeedError(f"อ่านข้อมูล GPS ไม่สำเร็จ: {exc}")
    wide = sorted({r["vehicle_id"] for r in days if int(r.get("stop_idle_s") or 0) and str(r.get("day"))[:10] >= start.isoformat()})
    if wide:                                               # GPS Universe trucks: their long idling is on the stops, not in the trips
        try:
            tracks = supabase.select_all("cartrack_tracks", {
                "select": "vehicle_id,day,stops", "vehicle_id": f"in.({','.join(wide)})", "day": f"gte.{start.isoformat()}",
                "and": f"(day.lte.{data_to.isoformat()})", "order": "day.asc,vehicle_id.asc"})
        except supabase.SupabaseError as exc:
            raise SpeedError(f"อ่านข้อมูล GPS ไม่สำเร็จ: {exc}")
        trips = trips + stop_rows(tracks)
    with_gps = {r.get("vehicle_id") for r in days}
    branches = sorted({v["branch"] for v in vehicles if v.get("branch") and v["id"] in with_gps})
    if branch:
        vehicles = [v for v in vehicles if v.get("branch") == branch]
    out = build(start, data_to, vehicles, drivers, days, trips, settings)
    out.update({"end": end.isoformat(), "data_to": data_to.isoformat(), "branch": branch or "", "branches": branches})
    return out
