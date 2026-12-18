"""
ตำแหน่งร้าน on เส้นทางรถ (GPS) -- owner, 17 Dec 2026: "if I were to have nongtick receive messages from drivers who already have gps on
their truck, and then I tell them to send line message of the shop name whenever you're at the shop, will you be able to get timestamp,
match it to the gps location, and give names to every shop on the sheet?" Settled with him 17-18 Dec 2026:

  * NongTick (app/line_log.py) records the drivers' 1:1 chats too, silently: it still never sends (owner, 17 Dec 2026).
  * The driver sends the shop's NUMBER on his own sheet (ใบงานคนขับ = sale_route_customers.seq of his route; owner 18 Dec 2026: the
    first driver sent "54", "46", "1" ... and "28"-"37" in one burst) or its name. "28-37" and several numbers in one message work too.
  * Several shops can be at one place (owner 18 Dec 2026: the แพปลา stalls) -- a burst of numbers while the truck stands in one spot all
    get that spot.
  * The place of a message = where the truck stood at that time (the raw Cartrack positions, not only the stored 3-minute stops: on
    16/12 #35 sold to 57 shops with 26 such stops). If it was already driving, the spot it last stood still at within BEFORE_MIN (the
    driver sent it as he pulled away); else none, and the check-in waits for the owner.
  * Nothing becomes a pin by itself: a shop sent from the same spot (AGREE_M) on READY_DAYS days is "พร้อมยืนยัน", and the owner
    confirms it (one or all). He can move or clear a pin. Spots far apart (CLASH_M) on different days are "จุดไม่ตรงกัน".
  * Matching runs after the night's GPS download (app/gps_routes.fetch_day hands each truck's positions here), and on the page's
    อ่าน GPS button (one Cartrack read of that truck's day, today included). No alerts.

Driver accounts are linked to their route on the page (shop_checkin_drivers). Check-ins are copied out of line_messages into
shop_checkins (schema_v124.sql), so they outlast the LINE log. The parsing, the placing and the pin rules are pure and unit-tested
(tests/test_shop_pins.py). The owner's alone (main.py), like the rest of เส้นทางรถ.
"""
import logging
import re
import statistics
import time
from datetime import date, datetime, timedelta
from difflib import SequenceMatcher
from typing import Optional

from app import supabase
from app.cartrack import THAI_TZ
from app.gps_routes import haversine, parse_ts

logger = logging.getLogger(__name__)

STILL_KMH = 3          # this slow or slower is standing (as app/gps_routes)
STILL_M = 60           # ... within this of where it stopped
SLACK_S = 30           # a message this close to a standstill's start / end is still "at" it (the box reports every ~10-60 s)
BEFORE_MIN = 5         # driving when the message came: the spot it last stood still at, this recently
SETTLED_S = 30         # ... preferring a standstill at least this long (a red light just before is not the shop)
AGREE_M = 80           # check-ins this close are the same spot
CLASH_M = 200          # spots this far apart on different days: the owner decides
READY_DAYS = 3         # a spot sent on this many different days is ready to confirm
MAX_RANGE = 40         # "28-37": a range longer than this is a typo, not shops
NAME_RATIO = 0.75      # a typed name this close to one shop's name (and clearly closer than the next) is that shop
DAYS_LISTED = 60
LINKED_SECONDS = 60

PLACES = ("pending", "stood", "before", "none", "nogps")
THAI_DIGITS = str.maketrans("๐๑๒๓๔๕๖๗๘๙", "0123456789")


class PinError(Exception):
    """A message for the page (Thai)."""


# ------------------------------------------------------------------ reading a message (pure)
def _norm(text: str) -> str:
    return re.sub(r"[\s.\-_/()\[\],:;'\"]+", "", str(text or "").lower())


def numbers_in(text: str) -> list[int]:
    """Pure. The sheet numbers a message names, in the order written: "54" -> [54]; "28-37" -> 28..37; "9 10 11" / "9,10" -> each.
    A range longer than MAX_RANGE or written backwards is read as its two ends."""
    s = str(text or "").translate(THAI_DIGITS)
    out: list[int] = []
    for m in re.finditer(r"(\d{1,4})(?:\s*[-–~]\s*(\d{1,4}))?", s):
        a = int(m.group(1))
        b = int(m.group(2)) if m.group(2) else None
        if b is not None and a < b and b - a <= MAX_RANGE:
            out.extend(range(a, b + 1))
        else:
            out.append(a)
            if b is not None:
                out.append(b)
    seen, uniq = set(), []
    for n in out:
        if n not in seen:
            seen.add(n)
            uniq.append(n)
    return uniq


def match_name(text: str, customers: list[dict]) -> Optional[dict]:
    """Pure. A typed shop name -> the one customer of the route it means, else None. A name inside the shop's name (or the shop's inside
    it) counts when only one shop fits; otherwise the closest whole name, if close (NAME_RATIO) and clearly the best."""
    t = _norm(text)
    if len(t) < 2:
        return None
    named = [(c, _norm(c.get("name"))) for c in customers if _norm(c.get("name"))]
    words = lambda name: [w for w in (_norm(x) for x in re.split(r"[\s()\[\]\-/,]+", str(name or ""))) if len(w) >= 2]
    # the name inside the shop's (or the shop's inside it), or every word of the shop's name in it ("แพปลาอ้อย" = "อ้อย แพปลา")
    inside = [c for c, n in named if t in n or n in t or (len(words(c.get("name"))) > 1 and all(w in t for w in words(c.get("name"))))]
    if len(inside) == 1:
        return inside[0]
    pool = inside or [c for c, _ in named]
    scored = sorted(((SequenceMatcher(None, t, _norm(c.get("name"))).ratio(), c) for c in pool), key=lambda x: -x[0])
    if not scored or scored[0][0] < NAME_RATIO:
        return None
    if len(scored) > 1 and scored[0][0] - scored[1][0] < 0.08:
        return None
    return scored[0][1]


def read_message(text: str, customers: list[dict]) -> list[dict]:
    """Pure. One message -> the shops it names: [{"customer_id", "how"}]; a message naming no shop of the route -> one row with
    customer_id None (a number not on the sheet, a name not found, "ปิดร้าน" ...)."""
    by_seq = {int(c["seq"]): c for c in customers if c.get("seq") is not None}
    nums = numbers_in(text)
    if nums:
        rows = [{"customer_id": by_seq[n]["id"], "how": "number"} for n in nums if n in by_seq]
        return rows or [{"customer_id": None, "how": "number"}]
    c = match_name(text, customers)
    return [{"customer_id": c["id"], "how": "name"}] if c else [{"customer_id": None, "how": "none"}]


# ------------------------------------------------------------------ where the truck stood (pure)
def points_of(events: list[dict]) -> list[dict]:
    """Pure. Cartrack's raw events -> [{"at", "lat", "lng", "v"}] in time order (unreadable rows dropped)."""
    out = []
    for e in events or []:
        at = parse_ts(e.get("event_ts"))
        lat, lng = e.get("latitude"), e.get("longitude")
        try:
            lat, lng = float(lat), float(lng)
        except (TypeError, ValueError):
            continue
        if not at or not (-90 <= lat <= 90 and -180 <= lng <= 180) or (lat == 0 and lng == 0):
            continue
        try:
            v = float(e["speed"]) if e.get("speed") is not None else None
        except (TypeError, ValueError):
            v = None
        out.append({"at": at, "lat": lat, "lng": lng, "v": v})
    out.sort(key=lambda p: p["at"])
    return out


def standstills(points: list[dict]) -> list[dict]:
    """Pure. The times the truck stood still, however short: [{"start", "end", "lat", "lng"}]. end = when it moved off (the next
    position), or the last position."""
    still = lambda p: p["v"] is None or p["v"] <= STILL_KMH
    out, i = [], 0
    while i < len(points):
        a = points[i]
        if not still(a):
            i += 1
            continue
        j = i
        while j + 1 < len(points) and still(points[j + 1]) and haversine((a["lat"], a["lng"]), (points[j + 1]["lat"], points[j + 1]["lng"])) <= STILL_M:
            j += 1
        run = points[i:j + 1]
        end = points[j + 1]["at"] if j + 1 < len(points) else points[j]["at"]
        out.append({"start": a["at"], "end": end, "lat": statistics.median(p["lat"] for p in run),
                    "lng": statistics.median(p["lng"] for p in run)})
        i = j + 1
    return out


def place_at(at: datetime, stills: list[dict]) -> dict:
    """Pure. Where the truck was for a message sent at `at`: {"place", "lat", "lng", "still_start", "still_end"}.
    stood = it stood there then (SLACK_S either side); before = it was driving, so the spot it last stood still at within BEFORE_MIN
    (a standstill of SETTLED_S or more first: a red light just before is not the shop); none = neither."""
    slack = timedelta(seconds=SLACK_S)
    hit = None
    for s in stills:
        if s["start"] - slack <= at <= s["end"] + slack:
            if hit is None or abs((at - s["start"]).total_seconds()) < abs((at - hit["start"]).total_seconds()) \
                    or (s["start"] <= at <= s["end"] and not hit["start"] <= at <= hit["end"]):
                hit = s
    how = "stood"
    if hit is None:
        recent = [s for s in stills if s["end"] <= at and at - s["end"] <= timedelta(minutes=BEFORE_MIN)]
        settled = [s for s in recent if (s["end"] - s["start"]).total_seconds() >= SETTLED_S]
        pick = settled or recent
        hit = max(pick, key=lambda s: s["end"]) if pick else None
        how = "before"
    if hit is None:
        return {"place": "none", "lat": None, "lng": None, "still_start": None, "still_end": None}
    return {"place": how, "lat": round(hit["lat"], 6), "lng": round(hit["lng"], 6), "still_start": hit["start"].isoformat(),
            "still_end": hit["end"].isoformat()}


# ------------------------------------------------------------------ a shop's spot over the days (pure)
def _median_ll(pts: list[tuple]) -> tuple[float, float]:
    return statistics.median(p[0] for p in pts), statistics.median(p[1] for p in pts)


def spots(checks: list[dict]) -> list[dict]:
    """Pure. One shop's placed check-ins [{"day", "lat", "lng"}] -> the spots they fall in (each within AGREE_M of its middle), most
    days first: [{"lat", "lng", "days", "n", "spread_m"}]."""
    groups: list[dict] = []
    for c in sorted(checks, key=lambda c: (str(c["day"]), c["lat"], c["lng"])):
        p = (float(c["lat"]), float(c["lng"]))
        best = None
        for g in groups:
            d = haversine(g["mid"], p)
            if d <= AGREE_M and (best is None or d < best[0]):
                best = (d, g)
        if best:
            g = best[1]
            g["pts"].append(p)
            g["days"].add(str(c["day"]))
            g["mid"] = _median_ll(g["pts"])
        else:
            groups.append({"pts": [p], "days": {str(c["day"])}, "mid": p})
    out = []
    for g in groups:
        lat, lng = g["mid"]
        out.append({"lat": round(lat, 6), "lng": round(lng, 6), "days": len(g["days"]), "n": len(g["pts"]),
                    "spread_m": int(round(max(haversine(g["mid"], p) for p in g["pts"])))})
    out.sort(key=lambda s: (-s["days"], -s["n"]))
    return out


def shop_state(checks: list[dict], pin: Optional[tuple]) -> dict:
    """Pure. One shop -> {"status", "days", "spots", "cand", "spread_m", "far_m"}.
    pin = confirmed by the owner (far_m: how far the newest check-in is from it); ready = READY_DAYS days at one spot and no other spot
    with as many (cand = that spot); clash = spots CLASH_M or more apart on different days and none ready; few = sent, not yet enough;
    none = never sent."""
    placed = [c for c in checks if c.get("lat") is not None and c.get("lng") is not None]
    days = len({str(c["day"]) for c in checks})
    sp = spots(placed)
    out = {"status": "none", "days": days, "spots": sp, "cand": None, "spread_m": sp[0]["spread_m"] if sp else None, "far_m": None}
    if pin and pin[0] is not None and pin[1] is not None:
        out["status"] = "pin"
        if placed:
            newest = max(placed, key=lambda c: str(c.get("sent_at") or c["day"]))
            out["far_m"] = int(round(haversine((float(pin[0]), float(pin[1])), (float(newest["lat"]), float(newest["lng"])))))
        return out
    if not checks:
        return out
    if sp and sp[0]["days"] >= READY_DAYS and (len(sp) == 1 or sp[1]["days"] < sp[0]["days"]):
        out.update(status="ready", cand={"lat": sp[0]["lat"], "lng": sp[0]["lng"]})
        return out
    far = any(haversine((a["lat"], a["lng"]), (b["lat"], b["lng"])) >= CLASH_M for i, a in enumerate(sp) for b in sp[i + 1:])
    out["status"] = "clash" if far and len({str(c["day"]) for c in placed}) >= 2 else "few"
    return out


# ------------------------------------------------------------------ the database (I/O)
_linked = {"at": 0.0, "rows": None}


def _known(fresh: bool = False) -> list[dict]:
    """Every row of shop_checkin_drivers: linked drivers and accounts marked ไม่ใช่คนขับ (kept LINKED_SECONDS: the LINE webhook asks
    on every message)."""
    if fresh or _linked["rows"] is None or time.monotonic() - _linked["at"] > LINKED_SECONDS:
        _linked.update(rows=supabase.select("shop_checkin_drivers", {"select": "*", "order": "created_at.asc"}), at=time.monotonic())
    return _linked["rows"]


def linked(fresh: bool = False) -> list[dict]:
    """The drivers linked to a route (not the accounts marked ไม่ใช่คนขับ)."""
    return [d for d in _known(fresh) if d.get("route_id") is not None and not d.get("not_driver")]


def _route(route_id: int) -> dict:
    rows = supabase.select("sale_routes", {"select": "id,branch,truck_no,vehicle_id,name,driver_name,active", "id": f"eq.{int(route_id)}"})
    if not rows:
        raise PinError("ไม่พบรถสายนี้")
    return rows[0]


def _customers(route_id: int) -> list[dict]:
    return supabase.select_all("sale_route_customers", {"select": "id,seq,name,active,pin_lat,pin_lng,pin_at,pin_by",
                                                        "route_id": f"eq.{int(route_id)}", "active": "eq.true", "order": "seq.asc"})


def _thai_day(iso: str) -> Optional[str]:
    at = parse_ts(iso)
    return at.astimezone(THAI_TZ).date().isoformat() if at else None


def collect(user_id: Optional[str] = None) -> int:
    """Copies the linked drivers' new text messages out of line_messages into shop_checkins (each read against the route's sheet as it is
    now), and sets aside the check-ins of a message the driver unsent. Only messages newer than the last one copied for that driver.
    Returns the rows added."""
    added = 0
    for d in linked(fresh=True):
        if user_id and d["user_id"] != user_id:
            continue
        last = supabase.select("shop_checkins", {"select": "line_id", "user_id": f"eq.{d['user_id']}", "order": "line_id.desc", "limit": "1"})
        after = last[0]["line_id"] if last else 0
        msgs = supabase.select_all("line_messages", {"select": "id,event_at,event_type,message_type,message_id,text,raw",
                                                     "user_id": f"eq.{d['user_id']}", "source_type": "eq.user", "id": f"gt.{after}",
                                                     "order": "id.asc"})
        if not msgs:
            continue
        route = _route(d["route_id"])
        customers = _customers(d["route_id"])
        rows = []
        for m in msgs:
            if m.get("event_type") == "unsend":
                mid = ((m.get("raw") or {}).get("unsend") or {}).get("messageId")
                if mid:
                    supabase.update("shop_checkins", {"message_id": f"eq.{mid}"}, {"ignored": True, "note": "คนขับยกเลิกข้อความ"})
                continue
            if m.get("event_type") != "message" or m.get("message_type") != "text" or not (m.get("text") or "").strip():
                continue
            day = _thai_day(m.get("event_at"))
            if not day:
                continue
            for part, r in enumerate(read_message(m["text"], customers)):
                rows.append({"line_id": m["id"], "message_id": m.get("message_id"), "part": part, "user_id": d["user_id"],
                             "route_id": d["route_id"], "vehicle_id": route.get("vehicle_id"), "day": day, "sent_at": m["event_at"],
                             "text": str(m["text"])[:200], "customer_id": r["customer_id"], "how": r["how"], "place": "pending"})
        if rows:
            supabase.insert("shop_checkins", rows, on_conflict="line_id,part", ignore_duplicates=True)
            added += len(rows)
    return added


def on_line_message(row: dict) -> None:
    """app/line_log.record's hook: a linked driver's 1:1 message is read against the sheet at once (a sheet renumbered later does not
    move it). Never raises."""
    try:
        if row.get("source_type") != "user" or not row.get("user_id"):
            return
        if not supabase.configured() or not has_v124():
            return
        if any(d["user_id"] == row["user_id"] for d in linked()):
            collect(row["user_id"])
    except Exception:  # noqa: BLE001
        logger.exception("shop_pins: could not read a driver's message")


def place_rows(rows: list[dict], events: Optional[list]) -> list[dict]:
    """Pure. A day's check-ins of one truck + its raw events -> the fields to write on each: place, lat, lng, still_start/end."""
    pts = points_of(events or [])
    stills = standstills(pts)
    out = []
    for r in rows:
        if not pts:
            f = {"place": "nogps", "lat": None, "lng": None, "still_start": None, "still_end": None}
        else:
            at = parse_ts(r["sent_at"])
            f = place_at(at, stills) if at else {"place": "none", "lat": None, "lng": None, "still_start": None, "still_end": None}
        out.append({"id": r["id"], **f})
    return out


def place_day(vehicle_id: str, day: date, events: Optional[list]) -> int:
    """Places every check-in of that truck's day (a re-read replaces the last). Returns how many."""
    rows = supabase.select_all("shop_checkins", {"select": "id,sent_at", "vehicle_id": f"eq.{vehicle_id}", "day": f"eq.{day.isoformat()}",
                                                 "order": "id.asc"})
    now = datetime.now(THAI_TZ).isoformat()
    for f in place_rows(rows, events):
        rid = f.pop("id")
        supabase.update("shop_checkins", {"id": f"eq.{rid}"}, {**f, "placed_at": now})
    return len(rows)


def after_gps_day(day: date, events_by_vehicle: dict) -> None:
    """app/gps_routes.fetch_day's hook, with each truck's raw events of the day it just stored: the linked routes' check-ins of that
    day are placed. Never raises."""
    try:
        if not has_v124() or not linked(fresh=True):
            return
        collect()
        vids = {r.get("vehicle_id") for r in supabase.select("shop_checkins", {"select": "vehicle_id", "day": f"eq.{day.isoformat()}"})}
        for vid in vids:
            if vid and vid in events_by_vehicle:
                place_day(vid, day, events_by_vehicle[vid])
    except Exception:  # noqa: BLE001
        logger.exception("shop_pins: placing %s failed", day)


def regps(route_id: int, day: date) -> dict:
    """The page's อ่าน GPS: that truck's day read from Cartrack now (today too) and its check-ins placed again."""
    from app import cartrack
    from app import gps_routes as gr
    from urllib.parse import quote
    route = _route(route_id)
    vid = route.get("vehicle_id")
    if not vid:
        raise PinError("รถสายนี้ยังไม่ได้ผูกกับรถคันไหน")
    if day > datetime.now(THAI_TZ).date():
        raise PinError("วันที่ยังมาไม่ถึง")
    collect()
    try:
        reg = gr._reg_of(gr.reg_map(), vid)
        if not reg:
            raise PinError("รถคันนี้ไม่มีใน Cartrack")
        events = gr._paged(f"/vehicles/{quote(reg, safe='')}/events", gr._window(day), key=gr._event_key)
    except cartrack.CartrackError as exc:
        raise PinError(f"อ่าน GPS ไม่สำเร็จ: {exc}")
    n = place_day(vid, day, events)
    return {"placed": n, "positions": len(events)}


_v124 = {"at": 0.0, "ok": False}


def has_v124() -> bool:
    """True once schema_v124.sql has run (probed, cached 30 s)."""
    if _v124["ok"] or time.monotonic() - _v124["at"] < 30:
        return _v124["ok"]
    _v124["at"] = time.monotonic()
    try:
        supabase.select("shop_checkins", {"select": "id", "limit": "1"})
        _v124["ok"] = True
    except Exception:  # noqa: BLE001
        _v124["ok"] = False
    return _v124["ok"]


def _require() -> None:
    if not has_v124():
        raise PinError("ยังไม่ได้รัน schema_v124.sql")


# ------------------------------------------------------------------ the page
def _first_name(name: Optional[str]) -> str:
    return re.sub(r"^(นาย|นางสาว|นาง)\s*", "", str(name or "").strip()).split(" ")[0] if name else ""


def senders(routes: list[dict]) -> list[dict]:
    """People who wrote to NongTick 1:1 in the last 30 days and are not linked yet, with the route whose driver has that first name
    (a suggestion only: the owner links them)."""
    since = (datetime.now(THAI_TZ) - timedelta(days=30)).isoformat()
    rows = supabase.select_all("line_messages", {"select": "user_id,display_name,event_at", "source_type": "eq.user",
                                                 "event_at": f"gte.{since}", "order": "id.desc"})
    done = {d["user_id"] for d in _known()}                 # linked, or marked ไม่ใช่คนขับ
    out, seen = [], set()
    for r in rows:
        uid = r.get("user_id")
        if not uid or uid in done or uid in seen:
            continue
        seen.add(uid)
        name = (r.get("display_name") or "").strip()
        first = lambda x: _first_name(x.get("driver_name"))
        # the driver's first name in the LINE name, or a LINE name of 3+ letters inside the first name ("วิทย์" for วิทย์ธวัฒน์)
        fits = [x["id"] for x in routes if name and first(x) and (first(x) in name or (len(name) >= 3 and name in first(x)))]
        out.append({"user_id": uid, "display_name": name or "ไม่ทราบชื่อ", "last_at": r.get("event_at"),
                    "suggest_route_id": fits[0] if len(fits) == 1 else None})
    return out


def _route_label(r: dict) -> str:
    return f"#{r.get('truck_no') or '?'} {r.get('name') or ''}".strip()


def report(route_id: Optional[int] = None, day: Optional[date] = None) -> dict:
    """GET /api/gps/shops: the linked routes, the chosen route's shops with their pin state, the chosen day's check-ins, stops and track."""
    _require()
    collect()
    routes = supabase.select_all("sale_routes", {"select": "id,branch,truck_no,vehicle_id,name,driver_name,active", "order": "id.asc"})
    routes = [r for r in routes if r.get("active") and r.get("branch") != "ทดสอบ"]
    links = linked()
    linked_ids = {d["route_id"] for d in links}
    base = {"routes": [{"id": r["id"], "label": _route_label(r), "driver": r.get("driver_name"), "linked": r["id"] in linked_ids,
                        "vehicle_id": r.get("vehicle_id")} for r in routes],
            "drivers": [{**d, "route_label": next((_route_label(r) for r in routes if r["id"] == d["route_id"]), "")} for d in links],
            "senders": senders(routes)}
    if route_id is None:
        route_id = links[0]["route_id"] if links else None
    if route_id is None:
        return {**base, "route": None}
    route = next((r for r in routes if r["id"] == int(route_id)), None) or _route(route_id)
    customers = _customers(route["id"])
    checks = supabase.select_all("shop_checkins", {"select": "id,day,sent_at,text,customer_id,how,place,lat,lng,still_start,still_end,"
                                                             "ignored,note,user_id", "route_id": f"eq.{route['id']}", "order": "sent_at.asc"})
    days = sorted({str(c["day"]) for c in checks}, reverse=True)[:DAYS_LISTED]
    if day is None:
        day = date.fromisoformat(days[0]) if days else datetime.now(THAI_TZ).date()
    d = day.isoformat()
    use = [c for c in checks if not c["ignored"] and c.get("customer_id")]
    by_c: dict = {}
    for c in use:
        by_c.setdefault(c["customer_id"], []).append(c)
    shops, counts = [], {"pin": 0, "ready": 0, "few": 0, "clash": 0, "none": 0}
    for c in customers:
        st = shop_state(by_c.get(c["id"], []), (c.get("pin_lat"), c.get("pin_lng")))
        counts[st["status"]] += 1
        today = [x for x in by_c.get(c["id"], []) if str(x["day"]) == d]
        shops.append({"id": c["id"], "seq": c.get("seq"), "name": c.get("name"),
                      "pin": {"lat": c["pin_lat"], "lng": c["pin_lng"], "at": c.get("pin_at"), "by": c.get("pin_by")}
                      if c.get("pin_lat") is not None else None, "sent_today": len(today), **st})
    names = {c["id"]: c for c in customers}
    pins = {c["id"]: (c.get("pin_lat"), c.get("pin_lng")) for c in customers if c.get("pin_lat") is not None}
    day_rows = []
    for c in reversed([c for c in checks if str(c["day"]) == d]):
        cust = names.get(c.get("customer_id"))
        gap = None
        if cust and c["id"] and c.get("lat") is not None and c["customer_id"] in pins:
            gap = int(round(haversine(pins[c["customer_id"]], (c["lat"], c["lng"]))))
        day_rows.append({**c, "seq": cust.get("seq") if cust else None, "name": cust.get("name") if cust else None, "gap_m": gap})
    track = supabase.select("cartrack_tracks", {"select": "points,stops,n_raw", "vehicle_id": f"eq.{route.get('vehicle_id')}", "day": f"eq.{d}"}) \
        if route.get("vehicle_id") else []
    stops = []
    if track and track[0].get("stops"):
        placed = [c for c in checks if str(c["day"]) == d and c.get("still_start") and not c["ignored"]]
        for s in track[0]["stops"]:
            if s.get("geofence"):
                continue
            a, b = parse_ts(s.get("start_ts")), parse_ts(s.get("end_ts"))
            named = any(a and b and parse_ts(c["still_start"]) <= b and parse_ts(c["still_end"]) >= a for c in placed) if a and b else False
            stops.append({"lat": s.get("lat"), "lng": s.get("lng"), "start_ts": s.get("start_ts"), "end_ts": s.get("end_ts"), "named": named})
    unmatched = sum(1 for c in checks if str(c["day"]) == d and not c["ignored"] and not c.get("customer_id"))
    unplaced = sum(1 for c in checks if str(c["day"]) == d and not c["ignored"] and c.get("customer_id") and c["place"] in ("none", "nogps"))
    pending = sum(1 for c in checks if str(c["day"]) == d and not c["ignored"] and c["place"] == "pending")
    return {**base, "route": {"id": route["id"], "label": _route_label(route), "driver": route.get("driver_name"),
                              "vehicle_id": route.get("vehicle_id"), "linked": route["id"] in linked_ids},
            "day": d, "days": days, "shops": shops, "counts": {**counts, "total": len(customers), "unmatched": unmatched,
                                                              "unplaced": unplaced, "pending": pending},
            "checkins": day_rows, "stops": stops, "track": track[0]["points"] if track else "",
            "rules": {"ready_days": READY_DAYS, "agree_m": AGREE_M, "clash_m": CLASH_M, "before_min": BEFORE_MIN}}


def confirm(customer_ids: list, who: str) -> dict:
    """ยืนยัน: each shop's ready spot becomes its pin (worked out again here: the page never sends a position for this)."""
    _require()
    ids = [int(x) for x in customer_ids or [] if str(x).isdigit()]
    if not ids:
        raise PinError("ไม่ได้เลือกร้าน")
    done, skipped = 0, 0
    now = datetime.now(THAI_TZ).isoformat()
    for cid in ids:
        cust = supabase.select("sale_route_customers", {"select": "id,pin_lat,pin_lng", "id": f"eq.{cid}"})
        if not cust:
            skipped += 1
            continue
        checks = supabase.select_all("shop_checkins", {"select": "day,sent_at,lat,lng", "customer_id": f"eq.{cid}", "ignored": "eq.false",
                                                       "order": "id.asc"})
        st = shop_state(checks, None)
        if st["status"] != "ready":
            skipped += 1
            continue
        supabase.update("sale_route_customers", {"id": f"eq.{cid}"}, {"pin_lat": st["cand"]["lat"], "pin_lng": st["cand"]["lng"],
                                                                     "pin_at": now, "pin_by": who})
        done += 1
    return {"confirmed": done, "skipped": skipped}


def set_pin(customer_id: int, lat, lng, who: str) -> dict:
    """ย้ายหมุด (a point the owner clicked on the map) or ล้างหมุด (lat / lng None)."""
    _require()
    if lat is None or lng is None:
        vals = {"pin_lat": None, "pin_lng": None, "pin_at": None, "pin_by": who}
    else:
        try:
            lat, lng = float(lat), float(lng)
        except (TypeError, ValueError):
            raise PinError("ตำแหน่งไม่ถูกต้อง")
        if not (5.5 <= lat <= 20.5 and 97.3 <= lng <= 105.7):
            raise PinError("ตำแหน่งอยู่นอกประเทศไทย")
        vals = {"pin_lat": round(lat, 6), "pin_lng": round(lng, 6), "pin_at": datetime.now(THAI_TZ).isoformat(), "pin_by": who}
    rows = supabase.update("sale_route_customers", {"id": f"eq.{int(customer_id)}"}, vals)
    if not rows:
        raise PinError("ไม่พบร้านนี้")
    return {"ok": True}


def edit_checkin(checkin_id: int, data: dict, who: str) -> dict:
    """เลือกร้าน for a message that named no shop of the route (or the wrong one), or set it aside (ไม่ใช่ร้านในสาย) / back."""
    _require()
    rows = supabase.select("shop_checkins", {"select": "id,route_id", "id": f"eq.{int(checkin_id)}"})
    if not rows:
        raise PinError("ไม่พบข้อความนี้")
    vals: dict = {"edited_by": who, "edited_at": datetime.now(THAI_TZ).isoformat()}
    if "ignored" in data:
        vals["ignored"] = bool(data["ignored"])
        vals["note"] = "ไม่ใช่ร้านในสาย" if vals["ignored"] else None
    if "customer_id" in data:
        cid = data["customer_id"]
        if cid in (None, ""):
            vals.update(customer_id=None, how="none")
        else:
            ok = supabase.select("sale_route_customers", {"select": "id", "id": f"eq.{int(cid)}", "route_id": f"eq.{rows[0]['route_id']}"})
            if not ok:
                raise PinError("ร้านนี้ไม่อยู่ในสายนี้")
            vals.update(customer_id=int(cid), how="manual", ignored=False, note=None)
    supabase.update("shop_checkins", {"id": f"eq.{int(checkin_id)}"}, vals)
    return {"ok": True}


def link_driver(user_id: str, route_id, display_name: Optional[str], who: str, not_driver: bool = False) -> dict:
    """A driver's LINE account -> their route (route_id None = unlinked; check-ins already copied stay). not_driver: the account is
    not a route driver (the owner's own, office staff): hidden from the link box for good."""
    _require()
    uid = str(user_id or "").strip()
    if not re.fullmatch(r"U[0-9a-f]{32}", uid):
        raise PinError("บัญชีไลน์ไม่ถูกต้อง")
    if not_driver:
        supabase.insert("shop_checkin_drivers", [{"user_id": uid, "route_id": None, "not_driver": True,
                                                  "display_name": (display_name or "")[:80] or None, "created_by": who}], on_conflict="user_id")
        _known(fresh=True)
        return {"ok": True}
    if route_id in (None, ""):
        supabase.delete("shop_checkin_drivers", {"user_id": f"eq.{uid}"})
    else:
        _route(int(route_id))
        supabase.insert("shop_checkin_drivers", [{"user_id": uid, "route_id": int(route_id), "not_driver": False,
                                                  "display_name": (display_name or "")[:80] or None, "created_by": who}], on_conflict="user_id")
    _known(fresh=True)
    if route_id not in (None, ""):
        collect(uid)
    return {"ok": True}
