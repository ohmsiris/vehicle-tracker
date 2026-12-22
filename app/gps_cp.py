"""
รอบเข้า CP on เส้นทางรถ (GPS) -- owner, 17 Dec 2026: "for kaengkhoi trucks ... I dont particularly want to see the points they made
but more like the time they went". A report of when the trucks reach CP (CPF สระบุรี, ตาลเดี่ยว, the CP ซิลเลอร์ customer), not
their numbered stops.

What the stored stops showed (26/11-16/12/2026, #1 #2 #4 #5 of แก่งคอย):
  * a trip = drive from the plant (~20 min) -> CP's gate (a 3-10 min check-in stop) -> the unloading area (1-4 h) -> the gate again.
    A truck that has just come in sometimes stops 20-40 min at a second building inside. All of it is inside CP_BOX.
  * ตาชั่ง: the weighing stop on the road before the gate (~10 min), outside the box (owner: "that the weighing spot").
  * two rounds (owner): morning -- leave the plant 03:30-03:50, the first truck at CP 04:30, then one truck an hour, each truck back
    every 4 hours; usually 7 trips. Evening -- leave 15:30-15:50, the first truck 16:30, one an hour; usually 4 trips (#1 after its
    เฮียเหลียว run, ~18:30). No evening round on Saturdays, no CP on Sundays. The order is "usually fixed" -> the queue table
    (ตารางคิว, editable on the page; the defaults below are the owner's rule fitted to the GPS medians).
  * #3 87-2063 has no GPS yet (the owner is fitting one). Its trips, and any truck's trips on a day Cartrack has no data for, are
    counted from the CP ซิลเลอร์ tax invoices of the day (one invoice per trip; tax_invoices, typed by the bookkeeper): invoices -
    trips GPS saw = trips not seen. More trips seen than invoices is flagged (a trip with no invoice).

Trips are read from the stops stored with each day's track (cartrack_tracks.stops, app/gps_routes.py): a trip starts at the first
stop inside the box and ends at the last one; stops inside the box less than JOIN_MIN apart are one trip. A truck that drove in and
out without ever standing still 3 minutes is not seen (never seen in the data: every trip has the gate stop). Nothing is stored:
everything is worked out on each request. The settings (queue, expected trips) are kept in gps_cp_settings (schema_v122).
The owner's alone (main.py), like the rest of เส้นทางรถ.
"""
import statistics
from collections import defaultdict
from datetime import date, datetime, timedelta
from typing import Optional

from app import supabase
from app.cartrack import THAI_TZ
from app.gps_routes import HOME_WORD, parse_ts

# the places (owner 17 Dec 2026: "around 14.574811, 100.990074 as entry point but the square is the part you see in the picture")
CP_BOX = {"lat_min": 14.5743, "lat_max": 14.5776, "lng_min": 100.9872, "lng_max": 100.9912}
PLANT_BOX = {"lat_min": 14.6076, "lat_max": 14.6106, "lng_min": 101.0105, "lng_max": 101.0135}   # the แก่งคอย plant (cartrack_trips start here)
SCALE_BOX = {"lat_min": 14.5726, "lat_max": 14.5742, "lng_min": 100.9858, "lng_max": 100.9878}   # ตาชั่ง, on the road before the gate
CP_NAME = "CP แก่งคอย (CPF สระบุรี)"
JOIN_MIN = 20          # stops inside the box this close are one trip
SCALE_BEFORE_MIN = 30  # a stop at ตาชั่ง this soon before the arrival belongs to the trip
PLANT_BEFORE_MIN = 120 # the plant stop this soon before is where the trip started
DAY_START = 3 * 60     # a trip arriving before 03:00 belongs to the evening round of the day before
EVENING_FROM = 15 * 60 # 03:00-14:59 = รอบเช้า, 15:00-02:59 = รอบเย็น
OPEN_TAIL_MIN = 5      # a trip still inside this close to the end of the stored data is "still there"
LONG_FACTOR = 1.5      # a trip this many times the truck's usual time inside is "long"
LONG_MIN_TRIPS = 6     # ... judged only with this many trips of the truck in the period
FULL_KG = 9000         # an invoice this heavy is a full load (the half loads are ~6 t)
PARKED_RAW = 50        # a stored day with fewer positions than this: the truck did not drive
MAX_DAYS = 93

ROUNDS = ("morning", "evening")
ROUND_LABEL = {"morning": "เช้า", "evening": "เย็น"}
DEFAULTS = {
    # (plate, HH:MM) in queue order. Morning: each truck comes back every morning_every_h hours.
    "queue": {"morning": [["86-8971", "04:30"], ["87-2063", "05:30"], ["86-3139", "06:30"], ["87-4620", "07:30"]],
              "evening": [["86-8971", "16:30"], ["86-3139", "17:30"], ["85-7588", "18:30"], ["87-4620", "19:30"]]},
    "morning_every_h": 4,
    "expected": {"morning": 7, "evening": 4, "saturday_evening": 0},
    "leave_window": {"morning": ["03:30", "03:50"], "evening": ["15:30", "15:50"]},
    "late_min": 15,
}


class CpError(Exception):
    """A message for the page (Thai)."""


# ------------------------------------------------------------------ pure helpers
def in_box(lat, lng, box: dict) -> bool:
    try:
        lat, lng = float(lat), float(lng)
    except (TypeError, ValueError):
        return False
    return box["lat_min"] <= lat <= box["lat_max"] and box["lng_min"] <= lng <= box["lng_max"]


def hm_min(text: str) -> Optional[int]:
    """'04:30' -> 270; None when unreadable."""
    try:
        h, m = str(text).strip().split(":")
        h, m = int(h), int(m)
    except (ValueError, AttributeError):
        return None
    return h * 60 + m if 0 <= h < 24 and 0 <= m < 60 else None


def _thai(dt: datetime) -> datetime:
    return dt.astimezone(THAI_TZ)


def _iso(dt: Optional[datetime]) -> Optional[str]:
    return _thai(dt).isoformat() if dt else None


def work_day_round(arrive: datetime) -> tuple[date, str]:
    """The work day and round a trip belongs to: 03:00-14:59 morning of that day, 15:00-02:59 evening (after midnight: the day before)."""
    t = _thai(arrive)
    m = t.hour * 60 + t.minute
    if m < DAY_START:
        return t.date() - timedelta(days=1), "evening"
    return t.date(), "morning" if m < EVENING_FROM else "evening"


def trips_of(stops: list[dict], data_end: Optional[datetime] = None, drives: Optional[list[dict]] = None) -> list[dict]:
    """One truck's stops (any days, any order: {start_ts, end_ts, lat, lng, geofence}) -> its CP trips, oldest first:
    {left_plant, scale_at, scale_min, arrive, leave, inside_min, dock_min, open}. data_end = where the truck's stored data stops: a
    trip still inside within OPEN_TAIL_MIN of it is open (leave None). drives = the truck's Cartrack trips ({start_ts, start_lat,
    start_lng}): the night's park at the plant is no stop (the stops lie between a day's drives), so the first trip of the morning
    takes its ออกจากโรงงาน time from the drive that started at the plant."""
    rows = []
    for s in stops or []:
        a, b = parse_ts(s.get("start_ts")), parse_ts(s.get("end_ts"))
        if a and b and b >= a:
            rows.append((a, b, s))
    rows.sort(key=lambda r: r[0])
    starts = [t0 for d in drives or [] if in_box(d.get("start_lat"), d.get("start_lng"), PLANT_BOX)
              for t0 in [parse_ts(d.get("start_ts"))] if t0]
    trips, cur = [], None
    for a, b, s in rows:
        if not in_box(s.get("lat"), s.get("lng"), CP_BOX):
            continue
        if cur and (a - cur["_end"]) <= timedelta(minutes=JOIN_MIN):
            cur["_end"] = max(cur["_end"], b)
            cur["_dock"] = max(cur["_dock"], b - a)
            continue
        cur = {"_start": a, "_end": b, "_dock": b - a}
        trips.append(cur)
    out = []
    for t in trips:
        a, b = t["_start"], t["_end"]
        scale = [(x, y) for x, y, s in rows if in_box(s.get("lat"), s.get("lng"), SCALE_BOX)
                 and timedelta(0) <= a - y <= timedelta(minutes=SCALE_BEFORE_MIN)]
        first_out = scale[-1][0] if scale else a
        plant = [y for x, y, s in rows if HOME_WORD in str(s.get("geofence") or "")
                 and timedelta(0) <= first_out - y <= timedelta(minutes=PLANT_BEFORE_MIN)]
        if not plant:
            plant = sorted(t0 for t0 in starts if timedelta(0) <= first_out - t0 <= timedelta(minutes=PLANT_BEFORE_MIN))
        is_open = bool(data_end and (data_end - b) <= timedelta(minutes=OPEN_TAIL_MIN))
        out.append({"left_plant": plant[-1] if plant else None,
                    "scale_at": scale[-1][0] if scale else None,
                    "scale_min": round((scale[-1][1] - scale[-1][0]).total_seconds() / 60) if scale else None,
                    "arrive": a, "leave": None if is_open else b,
                    "inside_min": None if is_open else round((b - a).total_seconds() / 60),
                    "dock_min": round(t["_dock"].total_seconds() / 60), "open": is_open})
    return out


def slot_for(queue: dict, every_h: int, vehicle_id: str, rnd: str, nth: int) -> Optional[int]:
    """Minutes after midnight the truck's nth trip (1-based) of the round is due, or None (not in the queue / no slot that far)."""
    base = None
    for item in queue.get(rnd) or []:
        if item.get("vehicle_id") == vehicle_id:
            base = hm_min(item.get("time"))
            break
    if base is None:
        return None
    if rnd == "evening":
        return base if nth == 1 else None
    slot = base + (nth - 1) * every_h * 60
    return slot if slot < EVENING_FROM else None


def nearest_slot(queue: dict, every_h: int, vehicle_id: str, rnd: str, arrive_min: int) -> Optional[int]:
    """The truck's queue time in the round nearest to its arrival (a tie goes to the earlier one). Not "the nth trip's slot": a trip
    GPS missed (a gap in Cartrack's data) would push every later trip of the day a whole cycle late (28/11 #5: 14:02 was judged
    against 04:30)."""
    slots = [s for n in range(1, 8) for s in [slot_for(queue, every_h, vehicle_id, rnd, n)] if s is not None]
    return min(slots, key=lambda s: (abs(arrive_min - s), s)) if slots else None


def minutes_of_day(dt: datetime, day: date) -> int:
    """Minutes after midnight of `day` (Thai): past midnight runs on (24:30 = 1470)."""
    t = _thai(dt)
    return (t.date() - day).days * 1440 + t.hour * 60 + t.minute


def expected_trips(day: date, rnd: str, expected: dict) -> int:
    wd = day.weekday()
    if wd == 6:
        return 0
    if rnd == "evening" and wd == 5:
        return int(expected.get("saturday_evening") or 0)
    return int(expected.get(rnd) or 0)


def build(start: date, end: date, vehicles: list[dict], tracks: list[dict], invoices: list[dict], settings: dict,
          drives: Optional[list[dict]] = None) -> dict:
    """The report, from the stored day rows ({vehicle_id, day, n_raw, stops}) of start-1 .. end+1, the CP ซิลเลอร์ invoices of
    start .. end ({doc_date, kg}), the settings (queue items carry vehicle_id) and the Cartrack trips that started at the plant
    ({vehicle_id, start_ts, start_lat, start_lng}, for the morning's ออกจากโรงงาน). Pure."""
    by_vid = {v["id"]: v for v in vehicles}
    stops_by: dict = defaultdict(list)
    raw_by: dict = {}
    last_day: dict = {}
    for r in tracks:
        vid, d = r["vehicle_id"], date.fromisoformat(str(r["day"])[:10])
        raw_by[(vid, d)] = int(r.get("n_raw") or 0)
        last_day[vid] = max(last_day.get(vid, d), d)
        stops_by[vid].extend(r.get("stops") or [])
    drives_by: dict = defaultdict(list)
    for r in drives or []:
        drives_by[r.get("vehicle_id")].append(r)
    queue, every_h = settings["queue"], int(settings.get("morning_every_h") or 4)
    late_min, expected = int(settings.get("late_min") or 15), settings.get("expected") or {}

    trips = []
    for vid, stops in stops_by.items():
        data_end = datetime.combine(last_day[vid] + timedelta(days=1), datetime.min.time(), THAI_TZ)
        for t in trips_of(stops, data_end, drives_by.get(vid)):
            d, rnd = work_day_round(t["arrive"])
            if start <= d <= end:
                trips.append({**t, "vehicle_id": vid, "day": d, "round": rnd})
    trips.sort(key=lambda t: t["arrive"])

    # the truck's usual time inside, over the period: a trip much longer is "long"
    inside_by: dict = defaultdict(list)
    for t in trips:
        if t["inside_min"] is not None:
            inside_by[t["vehicle_id"]].append(t["inside_min"])
    usual = {vid: statistics.median(xs) for vid, xs in inside_by.items() if len(xs) >= LONG_MIN_TRIPS}

    inv_by: dict = defaultdict(list)
    for i in invoices:
        if i.get("doc_date"):
            inv_by[str(i["doc_date"])[:10]].append(float(i.get("kg") or 0))

    queue_vids = [it["vehicle_id"] for rnd in ROUNDS for it in queue.get(rnd) or [] if it.get("vehicle_id")]
    truck_ids = list(dict.fromkeys(queue_vids + [t["vehicle_id"] for t in trips]))

    days = []
    d = end
    while d >= start:
        day_trips = [t for t in trips if t["day"] == d]
        rounds = {}
        for rnd in ROUNDS:
            rt = [t for t in day_trips if t["round"] == rnd]
            seen_n: dict = defaultdict(int)
            items = []
            for order, t in enumerate(rt, 1):
                seen_n[t["vehicle_id"]] += 1
                nth = seen_n[t["vehicle_id"]]
                arr = minutes_of_day(t["arrive"], d)
                slot = nearest_slot(queue, every_h, t["vehicle_id"], rnd, arr)
                late = arr - slot if slot is not None else None
                u = usual.get(t["vehicle_id"])
                items.append({
                    "vehicle_id": t["vehicle_id"], "order": order, "nth": nth,
                    "left_plant": _iso(t["left_plant"]), "scale_at": _iso(t["scale_at"]), "scale_min": t["scale_min"],
                    "arrive": _iso(t["arrive"]), "leave": _iso(t["leave"]),
                    "inside_min": t["inside_min"], "dock_min": t["dock_min"], "open": t["open"],
                    "slot": slot, "late_min": late, "is_late": late is not None and late > late_min,
                    "long": bool(u and t["inside_min"] is not None and t["inside_min"] > LONG_FACTOR * u)})
            first = items[0] if items else None
            win = (settings.get("leave_window") or {}).get(rnd) or [None, None]
            first_slot = min((hm_min(it.get("time")) for it in queue.get(rnd) or [] if hm_min(it.get("time")) is not None), default=None)
            first_view = None
            if first:
                lp = first["left_plant"]
                lp_min = minutes_of_day(datetime.fromisoformat(lp), d) if lp else None
                win_end = hm_min(win[1]) if win[1] else None
                first_view = {"vehicle_id": first["vehicle_id"], "left_plant": lp, "arrive": first["arrive"],
                              "left_ok": None if lp_min is None or win_end is None else lp_min <= win_end,
                              "arrive_ok": None if first_slot is None else minutes_of_day(datetime.fromisoformat(first["arrive"]), d) <= first_slot + late_min,
                              "window": win, "target": first_slot}
            rounds[rnd] = {"trips": items, "expected": expected_trips(d, rnd, expected), "first": first_view}
        inv = inv_by.get(d.isoformat())
        n_seen = len(day_trips)
        state = {}
        for vid in truck_ids:
            n = raw_by.get((vid, d))
            state[vid] = "nodata" if n is None else ("parked" if n < PARKED_RAW else "drove")
        days.append({
            "day": d.isoformat(), "weekday": d.weekday(), "rounds": rounds, "seen": n_seen, "truck_state": state,
            "invoices": None if inv is None else {"n": len(inv), "full": sum(1 for k in inv if k >= FULL_KG),
                                                  "half": sum(1 for k in inv if k < FULL_KG), "kg": round(sum(inv))},
            "unseen": None if inv is None else len(inv) - n_seen,
            "sunday_trip": d.weekday() == 6 and n_seen > 0})
        d -= timedelta(days=1)

    work = [x for x in days if x["weekday"] != 6]
    insides = [t["inside_min"] for t in trips if t["inside_min"] is not None]

    def firsts(rnd):
        got = [x["rounds"][rnd]["first"]["arrive_ok"] for x in work
               if x["rounds"][rnd]["first"] and x["rounds"][rnd]["expected"] and x["rounds"][rnd]["first"]["arrive_ok"] is not None]
        return {"ok": sum(1 for g in got if g), "n": len(got)}

    all_items = [it for x in days for rnd in ROUNDS for it in x["rounds"][rnd]["trips"]]
    with_inv = [x for x in days if x["invoices"] is not None]
    summary = {
        "trips": len(trips), "days_with_trips": sum(1 for x in days if x["seen"]),
        "inside_median": statistics.median(insides) if insides else None,
        "first": {rnd: firsts(rnd) for rnd in ROUNDS},
        "late": sum(1 for it in all_items if it["is_late"]), "long": sum(1 for it in all_items if it["long"]),
        "invoices": sum(x["invoices"]["n"] for x in with_inv), "seen_on_invoice_days": sum(x["seen"] for x in with_inv),
        "invoice_days": len(with_inv), "over": sum(1 for x in with_inv if x["unseen"] < 0),
        "per_truck": {vid: sum(1 for t in trips if t["vehicle_id"] == vid) for vid in truck_ids},
        "usual_inside": usual,
    }
    trucks = []
    for vid in truck_ids:
        v = by_vid.get(vid) or {}
        trucks.append({"vehicle_id": vid, "number": v.get("vehicle_number"), "plate": v.get("plate_number"), "branch": v.get("branch"),
                       "class": v.get("vehicle_class"), "has_gps": any(k[0] == vid for k in raw_by)})
    return {"start": start.isoformat(), "end": end.isoformat(), "place": CP_NAME, "box": CP_BOX, "scale_box": SCALE_BOX,
            "trucks": trucks, "days": days, "summary": summary}


# ------------------------------------------------------------------ settings
def _vehicles() -> list[dict]:
    return supabase.select_all("vehicles", {"select": "id,vehicle_number,plate_number,branch,vehicle_class,active", "order": "id.asc"})


def _plate_key(p: str) -> str:
    return "".join(str(p or "").split())


def resolve_defaults(vehicles: list[dict]) -> dict:
    """DEFAULTS with each queue plate turned into its vehicle (a plate IceBox does not know is left out)."""
    by_plate = {_plate_key(v.get("plate_number")): v["id"] for v in vehicles if v.get("active", True)}
    out = {k: v for k, v in DEFAULTS.items() if k != "queue"}
    out["queue"] = {rnd: [{"vehicle_id": by_plate[_plate_key(p)], "time": t} for p, t in DEFAULTS["queue"][rnd] if _plate_key(p) in by_plate]
                    for rnd in ROUNDS}
    return out


def _stored() -> dict:
    try:
        rows = supabase.select_all("gps_cp_settings", {"select": "key,value", "order": "key.asc"})
    except supabase.SupabaseError:
        return {}
    return {r["key"]: r["value"] for r in rows}


def get_settings(vehicles: Optional[list[dict]] = None) -> dict:
    base = resolve_defaults(vehicles if vehicles is not None else _vehicles())
    return {**base, **{k: v for k, v in _stored().items() if k in DEFAULTS}}


def clean_settings(data: dict, vehicles: list[dict]) -> dict:
    """What the page sends -> what is kept. Raises CpError (Thai) on anything wrong."""
    ids = {v["id"] for v in vehicles}
    out = {}
    if "queue" in data:
        q = {}
        for rnd in ROUNDS:
            items = []
            for it in (data["queue"] or {}).get(rnd) or []:
                vid, t = (it or {}).get("vehicle_id"), (it or {}).get("time")
                if not vid:
                    continue
                if vid not in ids:
                    raise CpError("ไม่พบรถในตารางคิว")
                if hm_min(t) is None:
                    raise CpError(f"เวลาในตารางคิว{ROUND_LABEL[rnd]}ไม่ถูกต้อง: {t}")
                m = hm_min(t)
                items.append({"vehicle_id": vid, "time": f"{m // 60:02d}:{m % 60:02d}"})
            q[rnd] = items
        out["queue"] = q
    if "morning_every_h" in data:
        try:
            h = int(data["morning_every_h"])
        except (TypeError, ValueError):
            raise CpError("รอบเช้า: กลับมาทุกกี่ชั่วโมง ต้องเป็นตัวเลข")
        if not 1 <= h <= 12:
            raise CpError("รอบเช้า: กลับมาทุก 1-12 ชั่วโมง")
        out["morning_every_h"] = h
    if "expected" in data:
        e = {}
        for k in ("morning", "evening", "saturday_evening"):
            try:
                n = int((data["expected"] or {}).get(k, DEFAULTS["expected"][k]))
            except (TypeError, ValueError):
                raise CpError("จำนวนเที่ยวต้องเป็นตัวเลข")
            if not 0 <= n <= 40:
                raise CpError("จำนวนเที่ยวต้องอยู่ระหว่าง 0-40")
            e[k] = n
        out["expected"] = e
    if "late_min" in data:
        try:
            n = int(data["late_min"])
        except (TypeError, ValueError):
            raise CpError("นาทีที่ถือว่าช้าต้องเป็นตัวเลข")
        if not 0 <= n <= 180:
            raise CpError("นาทีที่ถือว่าช้า 0-180")
        out["late_min"] = n
    if "leave_window" in data:
        w = {}
        for rnd in ROUNDS:
            a, b = ((data["leave_window"] or {}).get(rnd) or [None, None])[:2]
            if hm_min(a) is None or hm_min(b) is None or hm_min(a) > hm_min(b):
                raise CpError(f"ช่วงออกจากโรงงานรอบ{ROUND_LABEL[rnd]}ไม่ถูกต้อง")
            w[rnd] = [a, b]
        out["leave_window"] = w
    return out


def _vehicle_choices(vehicles: list[dict]) -> list[dict]:
    """The trucks the queue table can name (the active ones), as the page lists them."""
    return [{"vehicle_id": v["id"], "number": v.get("vehicle_number"), "plate": v.get("plate_number"),
             "branch": v.get("branch"), "class": v.get("vehicle_class")} for v in vehicles if v.get("active", True)]


def settings_view() -> dict:
    """The queue table on its own, for ตั้งค่า > คิว CP แก่งคอย (owner, 22 Dec 2026): the settings and the trucks to choose from,
    without working out the report."""
    vehicles = _vehicles()
    return {"settings": get_settings(vehicles), "vehicles": _vehicle_choices(vehicles)}


def save_settings(data: dict, who: str) -> dict:
    vehicles = _vehicles()
    values = clean_settings(data or {}, vehicles)
    if values:
        supabase.insert("gps_cp_settings", [{"key": k, "value": v, "updated_by": who} for k, v in values.items()], on_conflict="key")
    return get_settings(vehicles)


# ------------------------------------------------------------------ the report
def company_month(today: date) -> tuple[date, date]:
    """The pay month (26th to 25th) that today is in."""
    if today.day >= 26:
        s = today.replace(day=26)
    else:
        s = (today.replace(day=1) - timedelta(days=1)).replace(day=26)
    e = (s.replace(day=1) + timedelta(days=32)).replace(day=25)
    return s, e


def report(start: Optional[date] = None, end: Optional[date] = None, today: Optional[date] = None) -> dict:
    today = today or datetime.now(THAI_TZ).date()
    if not start or not end:
        start, end = company_month(today)
    if end < start:
        start, end = end, start
    if (end - start).days > MAX_DAYS:
        raise CpError(f"เลือกได้ไม่เกิน {MAX_DAYS} วัน")
    data_to = min(end, today - timedelta(days=1))          # days are stored the night after; today is not in yet
    vehicles = _vehicles()
    settings = get_settings(vehicles)
    lo, hi = (start - timedelta(days=1)).isoformat(), (data_to + timedelta(days=1)).isoformat()
    p = PLANT_BOX
    tracks, invoices, drives = supabase.parallel(
        lambda: supabase.select_all("cartrack_tracks", {"select": "vehicle_id,day,n_raw,stops", "day": f"gte.{lo}", "and": f"(day.lte.{hi})",
                                                        "order": "vehicle_id.asc,day.asc"}),
        lambda: supabase.select_all("tax_invoices", {"select": "doc_date,kg", "branch": "eq.แก่งคอย", "customer_code": "eq.P",
                                                     "kind": "eq.invoice", "doc_date": f"gte.{start.isoformat()}",
                                                     "and": f"(doc_date.lte.{end.isoformat()})", "order": "doc_date.asc,id.asc"}),
        lambda: supabase.select_all("cartrack_trips", {"select": "vehicle_id,start_ts,start_lat,start_lng", "start_ts": f"gte.{lo}",
                                                       "start_lat": f"gte.{p['lat_min']}",
                                                       "and": f"(start_ts.lt.{hi},start_lat.lte.{p['lat_max']})",
                                                       "order": "start_ts.asc,trip_id.asc"}))
    if data_to < start:
        out = build(start, start, vehicles, [], [], settings)
        out["days"] = []
    else:
        out = build(start, data_to, vehicles, tracks, invoices, settings, drives)
    out.update({"start": start.isoformat(), "end": end.isoformat(), "data_to": data_to.isoformat(), "settings": settings,
                "vehicles": _vehicle_choices(vehicles)})
    return out
