import pytest
"""เส้นทางรถ (GPS), owner 7 Dec 2026: the stored trips and tracks, the stop rules, the usual route, the paging and the backfill."""
from datetime import date, datetime, timedelta

from fastapi.testclient import TestClient

from app import cartrack, users
from app import gps_routes as g

DAY = date(2026, 12, 6)
PLANT = (14.5300, 100.9100)


def trip(start, end, km, s=PLANT, e=PLANT, geofence=None, place="ที่ไหนสักแห่ง", tid=None):
    return {"trip_id": tid or f"t{start}", "vehicle_id": "v5", "day": DAY.isoformat(),
            "start_ts": f"2026-12-06T{start}:00+07:00", "end_ts": f"2026-12-06T{end}:00+07:00", "km": km,
            "start_lat": s[0], "start_lng": s[1], "end_lat": e[0], "end_lng": e[1], "start_place": None, "end_place": place,
            "start_geofence": None, "end_geofence": geofence, "idle_s": 0, "max_speed": 60}


# ------------------------------------------------------------------ polyline and slimming
def test_the_polyline_is_googles_and_comes_back_the_same():
    pts = [(38.5, -120.2), (40.7, -120.95), (43.252, -126.453)]
    assert g.encode_polyline(pts) == "_p~iF~ps|U_ulLnnqC_mqNvxq`@"
    assert g.decode_polyline("_p~iF~ps|U_ulLnnqC_mqNvxq`@") == pts
    th = [(14.53012, 100.91055), (14.6, 100.8), (14.59999, 100.80001)]
    assert g.decode_polyline(g.encode_polyline(th)) == th
    assert g.decode_polyline("_p~iF~ps|U_ulL") == [(38.5, -120.2)]          # a broken tail is dropped, not raised on
    assert g.decode_polyline("") == [] and g.encode_polyline([]) == ""


def test_slim_drops_no_position_and_points_too_close_but_keeps_the_last():
    pts = [(0, 0), (14.5, 100.9), None, (14.50001, 100.90001), (14.5005, 100.9), (14.50051, 100.9), (None, 100.9)]
    assert g.slim(pts, 25) == [(14.5, 100.9), (14.5005, 100.9), (14.50051, 100.9)]
    assert g.slim([(0, 0)], 25) == [] and g.slim([(14.5, 100.9)], 25) == [(14.5, 100.9)]
    assert 54 < g.haversine((14.5, 100.9), (14.5005, 100.9)) < 57


# ------------------------------------------------------------------ a Cartrack trip
RAW = {"trip_id": 991, "vehicle_id": 4471, "registration": "814648", "start_timestamp": "2026-12-06 00:04:10+07",
       "end_timestamp": "2026-12-06 00:30:00+07", "start_coordinates": {"latitude": 14.53, "longitude": 100.91},
       "end_coordinates": None, "start_location": "สระบุรี", "end_location": "แก่งคอย", "start_geofence_name": "โรงน้ำแข็งสระบุรีวารีเทพ (สาขาเมืองสระบุรี)",
       "end_geofence_name": None, "trip_distance": 12.4, "start_odometer": 1_000_000, "end_odometer": 1_012_300, "idle_time_seconds": 61.6,
       "max_speed": 72, "driver_name": "ก", "driver_surname": "ข"}


def test_a_trip_row_is_ours_in_thai_time_without_the_driver():
    r = g.trip_row(RAW, "v5")
    assert r["trip_id"] == "991" and r["day"] == "2026-12-06" and r["start_ts"] == "2026-12-06T00:04:10+07:00"
    assert (r["start_lat"], r["start_lng"], r["end_lat"], r["end_lng"]) == (14.53, 100.91, None, None)
    assert r["km"] == 12.3 and r["idle_s"] == 62 and r["start_geofence"].startswith("โรงน้ำแข็ง") and r["end_geofence"] is None
    assert not any("driver" in k for k in r)
    assert g.trip_row({**RAW, "trip_distance": 12300}, "v5")["km"] == 12.3            # sent in metres: the odometer says so
    assert g.trip_row({**RAW, "trip_distance": None}, "v5")["km"] == 12.3
    assert g.trip_row({**RAW, "start_coordinates": {"latitude": 0, "longitude": 0}}, "v5")["start_lat"] is None
    assert g.trip_row({**RAW, "trip_id": None}, "v5") is None and g.trip_row({**RAW, "start_timestamp": None}, "v5") is None
    # 23:50 UTC is already the next Thai day
    assert g.trip_row({**RAW, "start_timestamp": "2026-12-05T17:30:00Z"}, "v5")["day"] == "2026-12-06"


def test_trips_are_assigned_to_our_trucks_and_to_the_day_they_started():
    regs = {"814648": {"id": "v5", "cartrack_id": 4471}, "1ฒถ8966": {"id": "v1", "cartrack_id": 12}}
    raw = [RAW, {**RAW, "trip_id": 2, "vehicle_id": None, "registration": "1ฒถ-8966 สระบุรี"},           # no Cartrack id: by plate
           {**RAW, "trip_id": 3, "vehicle_id": 888, "registration": "70-1234"},                    # not ours
           {**RAW, "trip_id": 4, "start_timestamp": "2026-12-05 23:50:00+07"}]                     # yesterday's
    out = g.assign(raw, regs, DAY)
    assert {k: [t["trip_id"] for t in v] for k, v in out.items()} == {"v5": ["991"], "v1": ["2"]}


def test_a_track_is_sorted_slimmed_and_counted():
    ev = [{"event_ts": "2026-12-06 08:00:05+07", "latitude": 14.5005, "longitude": 100.9},
          {"event_ts": "2026-12-06 08:00:00+07", "latitude": 14.5, "longitude": 100.9},
          {"event_ts": "2026-12-06 08:00:09+07", "latitude": 0, "longitude": 0}]
    text, n_raw, n = g.track_of(ev)
    assert g.decode_polyline(text) == [(14.5, 100.9), (14.5005, 100.9)] and (n_raw, n) == (2, 2)


# ------------------------------------------------------------------ the stop rules
FAR = (14.6000, 100.8000)
SHOP = (14.6500, 100.8500)


def test_stops_are_the_gaps_between_moving_trips():
    trips = [trip("06:00", "06:40", 18.0, PLANT, FAR),
             trip("07:00", "07:10", 0.0, FAR, FAR),                     # the engine on while parked
             trip("07:30", "07:35", 0.05, FAR, FAR),
             trip("08:00", "08:20", 0.05, FAR, SHOP),                   # 0.05 km but 7 km apart: it moved
             trip("09:30", "10:00", 9.0, SHOP, PLANT, geofence="โรงน้ำแข็งสระบุรีวารีเทพ (สาขาเมืองสระบุรี)"),
             trip("11:00", "11:20", 6.0, PLANT, SHOP, geofence=None)]
    out = g.stops_of(trips)
    st = out["stops"]
    assert [(s["n"], s["minutes"], s["engine_on_min"], s["long"]) for s in st] == [(1, 80, 15, True), (2, 70, 0, True), (3, 60, 0, False)]
    assert (st[0]["lat"], st[0]["lng"], st[0]["place"]) == (FAR[0], FAR[1], "ที่ไหนสักแห่ง") and st[0]["start_ts"] == "2026-12-06T06:40:00+07:00"
    assert st[2]["home"] and not st[2]["long"] and st[2]["off_route"] is False                  # at the plant: never long, never off route
    assert st[0]["off_route"] is None                                                          # no history given
    assert out["first_out"] == "2026-12-06T06:00:00+07:00" and out["last_in"] == "2026-12-06T11:20:00+07:00"
    assert g.stops_of([trip("06:00", "09:00", 50.0, PLANT, FAR)])["stops"] == []               # one trip: no stop
    assert g.stops_of([trip("06:00", "06:05", 0.0)]) == {"stops": [], "first_out": None, "last_in": None}


def test_the_usual_route_needs_a_week_of_history_and_three_visits_a_cell():
    road = [(14.53 + i * 0.001, 100.91) for i in range(50)]                                  # the truck's daily road north
    assert g.usual_cells([road] * 6) is None                                                 # six days: not enough
    cells = g.usual_cells([road] * 5 + [[(15.5, 101.5)]] * 2 + [[]] * 3)
    assert g.cell(14.55, 100.91) in cells and g.cell(15.5, 101.5) not in cells              # two days somewhere is not usual
    on = {"lat": 14.551, "lng": 100.912, "geofence": None}
    off = {"lat": 14.7, "lng": 101.2, "geofence": None}
    assert g.off_route(on, cells) is False and g.off_route(off, cells) is True
    assert g.off_route({**off, "geofence": "ร้านลูกค้า"}, cells) is False
    assert g.off_route(off, None) is None and g.off_route({"lat": None, "lng": None}, cells) is None
    near = {"lat": 14.55, "lng": 100.91 + 0.0035, "geofence": None}                         # the next cell over still counts
    assert g.off_route(near, cells) is False


def test_the_day_view_adds_up():
    trips = [trip("06:00", "06:40", 18.0, PLANT, FAR), trip("07:00", "07:10", 0.0, FAR, FAR),
             trip("08:00", "08:20", 7.0, FAR, SHOP), trip("09:30", "10:00", 9.04, SHOP, PLANT, geofence="โรงน้ำแข็ง")]
    road = [PLANT, FAR]
    usual = [g.encode_polyline(g.slim(road, 25))] * 7
    v = {"id": "v5", "vehicle_number": "5", "branch": "สระบุรี", "plate_number": "1ฒถ 2085"}
    out = g.day_view(v, DAY, trips, g.encode_polyline([PLANT, FAR, SHOP, PLANT]), usual, [{"day": "2026-12-05", "km": 30.0, "stops": 2}], "stored")
    assert out["summary"] == {"km": 34.0, "trips": 3, "moving_min": 90, "stops": 2, "long_stops": 2, "off_route": 1,
                              "first_out": "2026-12-06T06:00:00+07:00", "last_in": "2026-12-06T10:00:00+07:00"}
    assert [s["off_route"] for s in out["stops"]] == [False, True]                           # FAR is on the usual road, SHOP is not
    assert (out["truck"], out["plate"], out["source"], out["usual_days"], out["ready"]) == ("5", "1ฒถ 2085", "stored", 7, True)
    assert len(out["trips"]) == 4 and out["trips"][1]["moving"] is False and out["trips"][0]["from"]["lat"] == PLANT[0]
    assert g.decode_polyline(out["usual"][0]) == [PLANT, FAR] and out["days"][0]["day"] == "2026-12-05"


def test_the_date_strip_counts_km_and_stops_a_day_newest_first():
    rows = [trip("06:00", "06:40", 18.0, PLANT, FAR), trip("08:00", "08:20", 7.0, FAR, SHOP),
            {**trip("06:00", "07:00", 5.0, PLANT, FAR), "day": "2026-12-05"}]
    assert g.days_list(rows) == [{"day": "2026-12-06", "km": 25.0, "stops": 1}, {"day": "2026-12-05", "km": 5.0, "stops": 0}]


def test_yesterdays_flagged_trucks_are_only_the_ones_with_a_long_or_off_route_stop():
    trips = {"v5": [trip("06:00", "06:40", 18.0, PLANT, FAR), trip("08:00", "08:20", 7.0, FAR, PLANT)],          # 80 min at FAR
             "v6": [trip("06:00", "06:40", 18.0, PLANT, FAR), trip("06:50", "07:20", 7.0, FAR, PLANT)]}         # 10 min: fine
    out = g.flagged_trucks(trips, {}, {"v5": {"vehicle_number": "5", "branch": "สระบุรี"}})
    assert [(t["truck"], [(s["minutes"], s["long"], s["off_route"]) for s in t["stops"]]) for t in out] == [("5", [(80, True, None)])]


# ------------------------------------------------------------------ the live map
def test_the_live_map_never_passes_the_driver_on_and_leaves_out_a_truck_with_no_position():
    body = {"data": [
        {"vehicle_id": 1, "registration": "813195", "event_ts": "2026-12-07 10:01:02+07", "speed": 42, "ignition": True,
         "location": {"latitude": 14.5, "longitude": 100.9, "position_description": "ถนนพหลโยธิน"},
         "driver": {"first_name": "ก", "id_number": "1234567890123", "phone_number": "0812345678", "license_number": "x"}},
        {"vehicle_id": 2, "registration": "857588", "event_ts": "2025-11-25 15:13:39+07", "speed": 0, "ignition": False,
         "location": {"latitude": 14.6, "longitude": 101.0}},
        {"vehicle_id": 3, "registration": "826356", "location": {"latitude": 0, "longitude": 0}}]}
    vehicles = [{"id": "a", "plate_number": "81-3195", "vehicle_number": "5", "branch": "สระบุรี"},
                {"id": "b", "plate_number": "85-7588", "vehicle_number": "7", "branch": "แก่งคอย"},
                {"id": "c", "plate_number": "82-6356", "vehicle_number": "6", "branch": "แก่งคอย"}]
    out = g.live_rows(body, vehicles, date(2026, 12, 7))
    assert [t["truck"] for t in out] == ["5", "7"]                                            # by branch, then number; #6 has no position
    five = out[0]
    assert (five["moving"], five["speed"], five["silent"], five["address"], five["box_off"]) == (True, 42, False, "ถนนพหลโยธิน", None)
    assert out[1]["silent"] and out[1]["box_off"] and not out[1]["moving"]
    assert "1234567890123" not in str(out) and "0812345678" not in str(out) and all("driver" not in t for t in out)


# ------------------------------------------------------------------ paging
def test_paging_stops_when_the_page_number_does_not_move_on_and_keeps_a_row_once():
    asked = []

    def stuck(path, params):                       # the "page" parameter ignored: always page 1
        asked.append(params["page"])
        return {"data": [{"trip_id": i} for i in range(1000)], "meta": {"current_page": 1, "last_page": 2}}
    with pytest.raises(cartrack.CartrackError):    # a cut day is an error, never saved as the whole day
        g._paged("/trips", {}, key=lambda r: r["trip_id"], get=stuck)
    assert asked == ["1", "2"]
    with pytest.raises(cartrack.CartrackError):    # fewer rows than the total Cartrack announced
        g._paged("/trips", {}, key=lambda r: r["trip_id"], get=lambda p, q: {"data": [{"trip_id": 1}], "meta": {"current_page": 1, "last_page": 1, "total": 5}})

    def two(path, params):
        p = int(params["page"])
        assert params["limit"] == "1000"
        rows = [{"trip_id": i} for i in range((p - 1) * 1000 - 5, p * 1000 if p == 1 else 1207)]  # page 2 repeats 5 rows of page 1
        return {"data": [r for r in rows if r["trip_id"] >= 0], "meta": {"current_page": p, "last_page": 2, "total": 1207}}
    got = g._paged("/trips", {}, key=lambda r: r["trip_id"], get=two)
    assert len(got) == 1207 and len({r["trip_id"] for r in got}) == 1207

    # Cartrack repeats an event inside one page and counts it in the total (17 Dec 2026, KK #4: 295 distinct of 296): kept once, no error
    rep = [{"trip_id": i} for i in range(295)] + [{"trip_id": 7}]
    got = g._paged("/trips", {}, key=lambda r: r["trip_id"], get=lambda p, q: {"data": rep, "meta": {"current_page": 1, "last_page": 1, "total": 296}})
    assert len(got) == 295

    def moved(path, params):                      # page 2 repeats 5 rows of page 1 and so misses 5: still a cut day
        p = int(params["page"])
        rows = list(range(1000)) if p == 1 else list(range(995, 1202))
        return {"data": [{"trip_id": i} for i in rows], "meta": {"current_page": p, "last_page": 2, "total": 1207}}
    with pytest.raises(cartrack.CartrackError):
        g._paged("/trips", {}, key=lambda r: r["trip_id"], get=moved)

    calls = []

    def no_meta(path, params):                    # no page numbers, the same rows again and again
        calls.append(1)
        return [{"trip_id": i} for i in range(1000)]
    assert len(g._paged("/trips", {}, key=lambda r: r["trip_id"], get=no_meta)) == 1000 and len(calls) == 2

    def endless(path, params):
        return {"data": [{"trip_id": f"{params['page']}-{i}"} for i in range(1000)], "meta": {"current_page": int(params["page"])}}
    assert len(g._paged("/trips", {}, key=lambda r: r["trip_id"], get=endless)) == g.MAX_PAGES * 1000
    assert g._paged("/trips", {}, key=lambda r: r["trip_id"], get=lambda p, q: {"data": []}) == []


# ------------------------------------------------------------------ the backfill
def _days(start: date, n: int, trips=lambda i: 50):
    return [{"day": (start + timedelta(days=i)).isoformat(), "trips": trips(i)} for i in range(n)]


def test_the_backfill_goes_back_a_day_at_a_time_and_fills_a_missed_night_first():
    y = date(2026, 12, 6)
    assert g.backfill_next([], y) == (y, None)
    rows = _days(date(2026, 11, 1), 36)                                                        # 01/11 .. 06/12
    assert g.backfill_next(rows, y) == (date(2026, 10, 31), None)
    gap = [r for r in rows if r["day"] not in ("2026-12-02", "2026-12-03")]
    assert g.backfill_next(gap, y) == (date(2026, 12, 3), None)


def test_the_backfill_stops_after_21_empty_days_or_at_the_floor():
    y = date(2026, 12, 6)
    start = y - timedelta(days=40)
    rows = _days(start, 41, trips=lambda i: 0 if i < 21 else 30)
    nxt, why = g.backfill_next(rows, y)
    assert nxt is None and "21" in why
    rows = _days(start, 41, trips=lambda i: 0 if i < 20 else 30)                                # 20 empty days: keep going
    assert g.backfill_next(rows, y) == (start - timedelta(days=1), None)
    floor = _days(g.FLOOR, (y - g.FLOOR).days + 1)
    nxt, why = g.backfill_next(floor, y)
    assert nxt is None and "01/01/2024" in why


def test_the_job_does_nothing_without_a_key_before_two_or_while_a_run_is_going(monkeypatch):
    started = []
    monkeypatch.setattr(g, "_run", lambda y: started.append(y))
    monkeypatch.setattr(g, "_state", {**g._state, "last": 0.0, "done": False})
    monkeypatch.setattr(cartrack, "configured", lambda: False)
    at = lambda h: datetime(2026, 12, 7, h, 5, tzinfo=g.THAI_TZ)
    assert g.job(at(3)) is False
    monkeypatch.setattr(cartrack, "configured", lambda: True)
    assert g.job(at(1)) is False
    assert g.job(at(3)) is True
    import time as _t
    _t.sleep(0.05)
    assert started == [date(2026, 12, 6)]
    assert g.job(at(3)) is False                                                               # within two minutes of the last
    g._state["last"] = 0.0
    with g._job_lock:
        assert g.job(at(3)) is False                                                           # a run still going
    g._state.update(last=0.0, done=True, yesterday="2026-12-06")
    assert g.job(at(3)) is False                                                               # all fetched: nothing until tomorrow


# ------------------------------------------------------------------ the endpoints
def test_the_gps_endpoints_are_the_owners_alone(monkeypatch):
    from app import main
    object.__setattr__(main.settings, "app_token", "secret")
    monkeypatch.setattr(main.supabase, "configured", lambda: True)
    monkeypatch.setattr(g, "live", lambda: {"at": "x", "trucks": []})
    monkeypatch.setattr(g, "status", lambda: {"ready": False})
    asked = []
    monkeypatch.setattr(g, "day", lambda vid, d=None: asked.append((vid, d)) or {"ready": True})
    everything = list(users.MENUS)
    monkeypatch.setattr(users, "session_user", lambda t: {"id": 1, "name": "บัญชี", "username": "acc1", "menus": everything} if t == "u_all" else None)
    c = TestClient(main.app)
    for path in ("/api/gps/live", "/api/gps/status", "/api/gps/day?vehicle_id=x"):
        assert c.get(path, headers={"X-App-Token": "u_all"}).status_code == 403
        assert c.get(path).status_code == 403
        assert c.get(path, headers={"X-App-Token": "secret"}).status_code == 200
    assert c.get("/api/gps/day?vehicle_id=x&day=2026-12-06", headers={"X-App-Token": "secret"}).status_code == 200
    assert asked == [("x", None), ("x", date(2026, 12, 6))]
    assert c.get("/api/gps/day?vehicle_id=x&day=06/12/2026", headers={"X-App-Token": "secret"}).status_code == 422

    def boom(vid, d=None):
        raise cartrack.CartrackError("เรียก Cartrack ถี่เกินไป")
    monkeypatch.setattr(g, "day", boom)
    r = c.get("/api/gps/day?vehicle_id=x", headers={"X-App-Token": "secret"})
    assert r.status_code == 422 and "Cartrack" in r.json()["detail"]
    assert c.get("/api/cartrack/probe-day?vehicle_id=x", headers={"X-App-Token": "secret"}).status_code in (404, 405)


def test_the_map_config_hands_the_google_key_to_the_owner_alone(monkeypatch):
    from app import main
    object.__setattr__(main.settings, "app_token", "secret")
    saved = main.settings.google_maps_key
    everything = list(users.MENUS)
    monkeypatch.setattr(users, "session_user", lambda t: {"id": 1, "name": "บัญชี", "username": "acc1", "menus": everything} if t == "u_all" else None)
    c = TestClient(main.app)
    try:
        object.__setattr__(main.settings, "google_maps_key", "AIza-test-key")
        assert c.get("/api/gps/map-config", headers={"X-App-Token": "u_all"}).status_code == 403
        assert c.get("/api/gps/map-config").status_code == 403
        assert c.get("/api/gps/map-config?token=wrong").status_code == 403
        assert c.get("/api/gps/map-config", headers={"X-App-Token": "secret"}).json() == {"google_key": "AIza-test-key"}
        object.__setattr__(main.settings, "google_maps_key", "")
        assert c.get("/api/gps/map-config", headers={"X-App-Token": "secret"}).json() == {"google_key": ""}
    finally:
        object.__setattr__(main.settings, "google_maps_key", saved)


def test_another_hq_vehicle_sharing_the_province_piece_of_our_plate_is_not_ours():
    regs = {"สบ 84-4607": {"id": "v9", "cartrack_id": 50}}
    other = {**RAW, "trip_id": 7, "vehicle_id": 51, "registration": "สบ 84-1234"}
    other_no_id = {**RAW, "trip_id": 8, "vehicle_id": None, "registration": "สบ 84-1234"}
    ours = {**RAW, "trip_id": 9, "vehicle_id": 50, "registration": "สบ 84-4607"}
    assert {k: [t["trip_id"] for t in v] for k, v in g.assign([other, other_no_id, ours], regs, DAY).items()} == {"v9": ["9"]}


def test_trip_km_stays_km_when_the_box_sends_no_odometer():
    assert g.trip_km({"trip_distance": 30, "start_odometer": 0, "end_odometer": 0}) == 30
    assert g.trip_km({"trip_distance": 30, "start_odometer": 1000, "end_odometer": 31000}) == 30
    assert g.trip_km({"trip_distance": 30000, "start_odometer": 1000, "end_odometer": 31000}) == 30


def _ev(hm, v, ign=True, at=(14.6, 100.9), place="ร้าน"):
    return {"event_ts": f"2026-12-06 {hm}+07" if hm.count(":") == 2 else f"2026-12-06 {hm}:00+07", "speed": v, "ignition": ign,
            "latitude": at[0], "longitude": at[1], "position_description": place}


def test_stops_come_from_the_positions_engine_running_or_not():
    plant = (14.5376, 100.9469)
    shop, far, road = (14.60, 100.90), (14.70, 100.80), (14.65, 100.85)
    trips = [{"start_ts": "2026-12-06T05:00:00+07:00", "end_ts": "2026-12-06T11:00:00+07:00", "km": 80,
              "start_lat": plant[0], "start_lng": plant[1], "start_geofence": "โรงน้ำแข็งสระบุรีวารีเทพ",
              "end_lat": plant[0], "end_lng": plant[1], "end_geofence": "โรงน้ำแข็งสระบุรีวารีเทพ"}]
    ev = [_ev("04:50", 0, at=plant), _ev("05:00", 30, at=plant), _ev("05:30", 40, at=road),
          _ev("06:00", 0, at=shop), _ev("06:05", 1, at=(shop[0] + 0.0002, shop[1])), _ev("06:10", 25, at=road),   # 10 min, engine on
          _ev("06:30", 0, at=road), _ev("06:31", 30, at=far),                                                     # a red light
          _ev("07:00", 0, at=far), _ev("07:20", 0, False, at=far), _ev("08:00", 0, at=far), _ev("08:05", 20, at=road),  # 65 min, on 25
          _ev("08:30", 0, at=shop), _ev("08:31", 8, at=(shop[0] + 0.0008, shop[1])),
          _ev("08:32", 0, at=(shop[0] + 0.0008, shop[1])), _ev("08:40", 30, at=road),                           # along the shop front: one
          _ev("11:00", 0, at=plant), _ev("12:00", 0, at=plant)]                                                   # back for the night
    st = g.event_stops(ev, trips)
    assert (st[0]["start_ts"][11:16], st[0]["end_ts"][11:16]) == ("04:50", "05:00")          # waiting at the plant: cut by stops_of
    assert g.finish_stops(st[:1], None)[0]["home"]
    st = st[1:]
    assert [(s["start_ts"][11:16], s["end_ts"][11:16], s["engine_on_min"]) for s in st] == [("06:00", "06:10", 10), ("07:00", "08:05", 25), ("08:30", "08:40", 10)]
    assert st[0]["place"] == "ร้าน" and st[0]["geofence"] is None
    fin = g.finish_stops(st, None)
    assert [s["n"] for s in fin] == [1, 2, 3] and fin[1]["minutes"] == 65 and fin[1]["long"] and not fin[0]["long"]
    at_plant = g.event_stops([_ev("06:00", 0, at=plant), _ev("07:00", 20, at=road)], trips)
    assert at_plant[0]["geofence"].startswith("โรงน้ำแข็ง") and g.finish_stops(at_plant, None)[0]["home"]
    assert g.event_stops([_ev("06:00", 0)], trips) is None
    night = g.event_stops(ev, trips) + [{"start_ts": "2026-12-06T11:05:00+07:00", "end_ts": "2026-12-06T23:00:00+07:00", "lat": plant[0], "lng": plant[1]}]
    out = g.stops_of(trips, None, night)                    # the time at the plant after the last trip back is not a stop
    assert len(out["stops"]) == 3 and out["first_out"] == "2026-12-06T05:00:00+07:00"
