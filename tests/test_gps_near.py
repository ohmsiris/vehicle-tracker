"""ค้นหาจุด (owner, 10 Dec 2026): the point from what is typed or pasted, whose stored route passes closest, about when, the road
detour, and who is closest now."""
from datetime import date

import pytest
from fastapi.testclient import TestClient

from app import gps_near as gn
from app import gps_routes as gr
from app import users

PLANT = (14.5300, 100.9100)
SHOP = (14.5400, 100.9100)            # ~1.1 km north of the plant


def line(a, b, n=20):
    return [(a[0] + (b[0] - a[0]) * i / n, a[1] + (b[1] - a[1]) * i / n) for i in range(n + 1)]


# ------------------------------------------------------------------ the point
@pytest.mark.parametrize("text, want", [
    ("14.5898, 101.0001", (14.5898, 101.0001)),
    ("14.5898 101.0001", (14.5898, 101.0001)),
    ("(14.5898,101.0001)", (14.5898, 101.0001)),
    ("101.0001, 14.5898", (14.5898, 101.0001)),                       # longitude first is put right
    ("https://www.google.com/maps/place/x/@14.60,101.10,17z/data=!3m1!4b1!4m6!3m5!1s0x0:0x0!8m2!3d14.5898!4d101.0001", (14.5898, 101.0001)),
    ("https://www.google.com/maps?q=14.5898,101.0001", (14.5898, 101.0001)),
    ("https://www.google.com/maps/search/14.5898,+101.0001?entry=tts", (14.5898, 101.0001)),
    ("https://www.google.com/maps/@14.5898,101.0001,15z", (14.5898, 101.0001)),
    ("https://maps.google.com/?ll=14.5898,101.0001&z=15", (14.5898, 101.0001)),
])
def test_coordinates_and_google_links_give_the_point(text, want):
    assert gn.parse_point(text) == want


@pytest.mark.parametrize("text", ["", "ตลาดแก่งคอย", "48.85, 2.35", "1, 2", "https://maps.app.goo.gl/abc123", "14.5898"])
def test_no_point_outside_thailand_or_in_words(text):
    assert gn.parse_point(text) is None


def test_a_link_with_a_name_but_no_coordinates_gives_the_name():
    assert gn.link_query("https://www.google.com/maps?q=%E0%B8%95%E0%B8%A5%E0%B8%B2%E0%B8%94+%E0%B9%81%E0%B8%81%E0%B9%88%E0%B8%87%E0%B8%84%E0%B8%AD%E0%B8%A2") == "ตลาด แก่งคอย"
    assert gn.link_query("https://www.google.com/maps/place/ร้านน้ำแข็ง/data=!4m2") == "ร้านน้ำแข็ง"
    assert gn.link_query("https://www.google.com/maps/@14.5,100.9,15z") is None


def test_resolve_takes_coordinates_without_asking_anyone(monkeypatch):
    monkeypatch.setattr(gn, "_nominatim", lambda q, b: pytest.fail("no search for coordinates"))
    assert gn.resolve("14.5898, 101.0001") == {"point": {"lat": 14.5898, "lng": 101.0001}, "candidates": [], "how": "coords"}
    with pytest.raises(gn.NearError):
        gn.resolve("   ")
    monkeypatch.setattr(gn.httpx, "get", lambda *a, **k: pytest.fail("only Google's links are opened"))
    with pytest.raises(gn.NearError):
        gn.resolve("https://evil.example.com/page")


def test_a_short_link_is_followed_on_googles_hosts_only(monkeypatch):
    calls = []

    class R:
        def __init__(self, loc):
            self.status_code, self.headers = 302, {"location": loc}

    def fake_get(url, **kw):
        calls.append(url)
        assert kw.get("follow_redirects") is False
        return R("https://www.google.com/maps/place/x/data=!3d14.5898!4d101.0001")
    monkeypatch.setattr(gn.httpx, "get", fake_get)
    assert gn.resolve("https://maps.app.goo.gl/abc123")["point"] == {"lat": 14.5898, "lng": 101.0001}
    assert calls == ["https://maps.app.goo.gl/abc123"]
    monkeypatch.setattr(gn.httpx, "get", lambda url, **kw: R("https://evil.example.com/next"))
    with pytest.raises(gn.NearError):
        gn.resolve("https://maps.app.goo.gl/other")


def test_a_name_searches_our_area_first_and_several_places_are_offered(monkeypatch):
    asked = []

    def fake(q, bounded):
        asked.append(bounded)
        return [] if bounded else [{"lat": 14.59, "lng": 101.0, "label": "a"}, {"lat": 14.6, "lng": 101.1, "label": "b"}]
    monkeypatch.setattr(gn, "_nominatim", fake)
    gn._geo_cache.clear()
    r = gn.resolve("ร้านทดสอบ")
    assert asked == [True, False] and r["point"] is None and len(r["candidates"]) == 2
    monkeypatch.setattr(gn, "_nominatim", lambda q, b: [])
    with pytest.raises(gn.NearError):
        gn.resolve("ไม่มีที่นี่")


# ------------------------------------------------------------------ geometry and times
def day_of(points, events=(), stops=(), vid="v1", day="2026-12-01"):
    return gn.Day(vid, day, list(points), list(events), list(stops))


def test_a_pass_is_found_and_another_only_after_going_far_away():
    out = line(PLANT, SHOP) + line(SHOP, (14.5600, 100.9100))[1:]           # north past the shop
    back = line((14.5600, 100.9100), PLANT)[1:]                               # and back south past it again
    d = day_of(out + back)
    r = gn.day_passes(d, SHOP[0], SHOP[1] + 0.0005, 500)                      # 54 m east of the road
    assert len(r["passes"]) == 2 and 50 < r["min_m"] < 60
    far = gn.day_passes(d, SHOP[0], SHOP[1] + 0.02, 500)                      # ~2.2 km east
    assert far["passes"] == [] and 2000 < far["min_m"] < 2300


def trip(a, b, a_ll, b_ll, km=None):
    return {"kind": "trip", "a": a, "b": b, "a_ll": a_ll, "b_ll": b_ll, "km": km}


def test_a_pass_is_timed_between_the_trip_ends_on_the_track():
    pts = line(PLANT, (14.5500, 100.9100))                                     # 2.2 km north, the shop half-way
    events = [trip(6 * 60, 6 * 60 + 20, PLANT, (14.5500, 100.9100), 2.2)]       # left 06:00, there 06:20
    d = day_of(pts, events)
    r = gn.day_passes(d, SHOP[0], SHOP[1], 300)
    m = gn.time_at(d.anchors, r["passes"][0]["s"])
    assert 6 * 60 + 9 < m < 6 * 60 + 11                                        # half-way: ~06:10
    assert gn.time_at([], 100.0) is None


def test_anchors_never_go_back_along_the_track():
    pts = line(PLANT, SHOP) + line(SHOP, PLANT)[1:]
    cum = gn.Day("v", "d", pts, [], []).cum
    anchors = gn.place_anchors(pts, cum, [trip(360, 380, PLANT, SHOP, 1.1), trip(385, 400, SHOP, PLANT, 1.1)])
    assert [round(a[0]) for a in anchors] == [0, round(cum[20]), round(cum[20]), round(cum[40])]
    assert gn.place_anchors(pts, cum, [trip(360, 380, (15.0, 101.5), (15.1, 101.5))]) == []   # nowhere near the track: left out


def test_a_loop_back_to_the_plant_is_not_its_own_start_again():
    # review, 10 Dec 2026: out 4 km past X and back to the plant with no stop between, then a second trip -- the 07:00 end used to be
    # put at the morning's start, and every pass at X came out up to an hour late
    far1, far2 = (14.5660, 100.9100), (14.5840, 100.9100)
    pts = line(PLANT, far1) + line(far1, PLANT)[1:] + line(PLANT, far2, 30)[1:]
    d = day_of(pts, [trip(360, 420, PLANT, PLANT, 8.0), trip(430, 460, PLANT, far2, 6.0)])
    X = (14.5480, 100.9100)                                                    # 2 km north
    r = gn.day_passes(d, X[0], X[1], 300)
    got = [gn.time_at(d.anchors, p["s"]) for p in r["passes"]]
    assert [round(m) for m in got] == [375, 405, 440]


def test_a_trip_ending_after_midnight_stays_at_the_end_of_the_day():
    assert gn._minutes("2026-12-02T00:20:00+07:00", "2026-12-01") == 1460
    assert gn._minutes("2026-12-01T06:00:00+07:00", "2026-12-01") == 360
    far = (14.5660, 100.9100)
    pts = line(PLANT, far) + line(far, PLANT)[1:]
    mid = (14.5480, 100.9100)
    d = day_of(pts, [trip(360, 390, PLANT, far, 4.0), trip(400, 430, far, PLANT, 4.0), trip(1430, 1460, mid, mid, 0.1)])
    r = gn.day_passes(d, mid[0], mid[1], 300)
    assert [round(gn.time_at(d.anchors, p["s"])) for p in r["passes"]] == [375, 415]


def test_usual_times_are_grouped_and_rare_ones_dropped():
    passes = [(f"2026-11-{d:02d}", 9 * 60 + d) for d in range(1, 11)] + [(f"2026-11-{d:02d}", 15 * 60 + 30) for d in range(1, 5)] \
        + [("2026-11-20", 21 * 60)]
    got = gn.usual_times(passes, 10)
    assert [g["at"] for g in got] == ["09:05", "15:30"] and [g["days"] for g in got] == [10, 4]
    assert gn.usual_times([("2026-11-01", 600)], 1) == [{"at": "10:00", "from": "10:00", "to": "10:00", "days": 1}]
    assert gn.usual_times([], 0) == []
    # a busy road: a pass every ~30 minutes all day must not become one "usual time" from 06:00 to 18:00
    busy = [(f"2026-11-{d:02d}", 6 * 60 + 30 * k + d) for d in range(1, 11) for k in range(25)]
    spans = gn.usual_times(busy, 10)
    assert all(int(g["to"][:2]) * 60 + int(g["to"][3:]) - (int(g["from"][:2]) * 60 + int(g["from"][3:])) <= 90 for g in spans)


def test_near_routes_counts_days_passed_and_sorts_the_regulars_first():
    route = line(PLANT, (14.5500, 100.9100))
    elsewhere = line(PLANT, (14.5300, 100.9500))
    ev = [trip(6 * 60, 6 * 60 + 20, PLANT, (14.5500, 100.9100), 2.2)]
    stop = {"start_ts": "2026-12-01T06:10:00+07:00", "end_ts": "2026-12-01T06:25:00+07:00", "lat": SHOP[0], "lng": SHOP[1]}
    days = [day_of(route, ev, [stop] if i == 0 else [], "a", f"2026-12-0{i + 1}") for i in range(3)] \
        + [day_of(route, ev, [], "b", "2026-12-01")] + [day_of(elsewhere, [], [], "b", f"2026-12-0{i + 2}") for i in range(2)] \
        + [day_of(line((15.5, 101.8), (15.6, 101.8)), [], [], "c", "2026-12-01")]
    vehicles = {"a": {"vehicle_number": "5", "branch": "สระบุรี"}, "b": {"vehicle_number": "7", "branch": "สระบุรี"}}
    got = gn.near_routes(days, vehicles, SHOP[0], SHOP[1], 500)
    assert [t["vehicle_id"] for t in got] == ["a", "b"]                         # c never comes within LIST_M: not listed
    a, b = got
    assert (a["pass_days"], a["days_driven"], a["closest_m"]) == (3, 3, 0) and a["times"][0]["at"] == "06:10"
    assert a["stops_near"] == {"days": 1, "at": "06:10", "minutes": 15}
    assert (b["pass_days"], b["days_driven"]) == (1, 3) and b["last_pass"] == "2026-12-01"
    assert a["weekdays"] == [0, 1, 1, 1, 0, 0, 0]                              # 1-3 Dec 2026: Tue, Wed, Thu


def test_near_marks_a_route_that_passes_by_as_no_detour_and_asks_the_router_for_the_rest(monkeypatch):
    route = line(PLANT, (14.5500, 100.9100))
    side = line((14.5300, 100.9150), (14.5500, 100.9150))                       # a road ~540 m east
    days = [day_of(route, [], [], "a", "2026-12-08"), day_of(side, [], [], "b", "2026-12-08")]
    monkeypatch.setattr(gn, "_load", lambda today: (days, {"a": {"vehicle_number": "5"}, "b": {"vehicle_number": "7"}}))
    asked = []

    def fake_road(lat, lng, points):
        asked.append(points)
        return [{"to_m": 700, "back_m": 800, "detour_m": 1500, "detour_min": 3} for _ in points], 4
    monkeypatch.setattr(gn, "road_detours", fake_road)
    r = gn.near(SHOP[0], SHOP[1], 30, 1000, True, today=date(2026, 12, 10))
    by = {t["vehicle_id"]: t for t in r["trucks"]}
    assert by["a"]["road"]["on_route"] is True and by["b"]["road"]["detour_m"] == 1500
    assert len(asked) == 1 and len(asked[0]) == 1 and r["road"] is True and r["gps_trucks"] == 2
    with pytest.raises(gn.NearError):
        gn.near(48.85, 2.35)                                                    # not in Thailand


def test_road_detours_reads_the_table_both_ways(monkeypatch):
    body = {"code": "Ok", "distances": [[0, 900], [1200, 0]], "durations": [[0, 120], [180, 0]], "sources": [{"distance": 35.4}]}
    monkeypatch.setattr(gn, "_osrm_table", lambda coords, extra="": body)
    got, snap = gn.road_detours(14.54, 100.91, [(14.55, 100.92)])
    assert got == [{"to_m": 1200, "back_m": 900, "detour_m": 2100, "detour_min": 5}] and snap == 35

    def down(coords, extra=""):
        raise gn.httpx.ConnectError("no")
    monkeypatch.setattr(gn, "_osrm_table", down)
    assert gn.road_detours(14.54, 100.91, [(14.55, 100.92)]) == ([None], None)
    assert gn.road_from(14.54, 100.91, [(14.55, 100.92)]) == [None]


def test_near_now_puts_trucks_by_road_time_and_the_silent_ones_last(monkeypatch):
    trucks = [{"vehicle_id": "a", "truck": "5", "lat": 14.60, "lng": 100.91, "silent": False, "box_off": None},
              {"vehicle_id": "b", "truck": "7", "lat": 14.55, "lng": 100.91, "silent": False, "box_off": None},
              {"vehicle_id": "c", "truck": "9", "lat": 14.541, "lng": 100.91, "silent": True, "box_off": None}]
    monkeypatch.setattr(gr, "live", lambda: {"at": "x", "trucks": trucks})
    monkeypatch.setattr(gn, "road_from", lambda lat, lng, pts: [{"m": 9000, "min": 9}, {"m": 12000, "min": 15}])
    r = gn.near_now(SHOP[0], SHOP[1])
    assert [t["vehicle_id"] for t in r["trucks"]] == ["a", "b", "c"] and r["trucks"][2]["road"] is None


# ------------------------------------------------------------------ the endpoints
def test_the_near_endpoints_are_the_owners_alone(monkeypatch):
    from app import main
    object.__setattr__(main.settings, "app_token", "secret")
    monkeypatch.setattr(main.supabase, "configured", lambda: True)
    monkeypatch.setattr(gn, "resolve", lambda q: {"point": None, "candidates": [], "how": "search"})
    monkeypatch.setattr(gn, "near", lambda lat, lng, days, radius, road: {"trucks": [], "days": days, "radius": radius})
    monkeypatch.setattr(gn, "near_now", lambda lat, lng: {"trucks": []})
    everything = list(users.MENUS)
    monkeypatch.setattr(users, "session_user", lambda t: {"id": 1, "name": "บัญชี", "username": "acc1", "menus": everything} if t == "u_all" else None)
    c = TestClient(main.app)
    for path in ("/api/gps/place?q=x", "/api/gps/near?lat=14.5&lng=100.9", "/api/gps/near-now?lat=14.5&lng=100.9"):
        assert c.get(path, headers={"X-App-Token": "u_all"}).status_code == 403
        assert c.get(path).status_code == 403
        assert c.get(path, headers={"X-App-Token": "secret"}).status_code == 200
    assert c.get("/api/gps/near?lat=14.5&lng=100.9&days=60&radius=1000", headers={"X-App-Token": "secret"}).json() == {"trucks": [], "days": 60, "radius": 1000}

    def boom(*a, **k):
        raise gn.NearError("จุดนี้ไม่อยู่ในประเทศไทย")
    monkeypatch.setattr(gn, "near", boom)
    r = c.get("/api/gps/near?lat=1&lng=2", headers={"X-App-Token": "secret"})
    assert r.status_code == 422 and "ประเทศไทย" in r.json()["detail"]
