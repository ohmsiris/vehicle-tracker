"""GPS Universe (owner, 22 Dec 2026): the trial trucks' positions collected by the app itself -- which reports are kept, a day made
from its points, the live rows, and that Cartrack's side is left alone."""
from datetime import date, datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from app import cartrack, supabase, users
from app import gps_routes as g
from app import service_plan as sp
from app import universe as u

TZ = cartrack.THAI_TZ
DAY = date(2026, 12, 22)
PLANT = (14.53788, 100.94736)
SHOP, FAR, ROAD = (14.60, 100.90), (14.70, 100.80), (14.65, 100.85)
GEOS = [{"end_geofence": "โรงน้ำแข็งสระบุรีวารีเทพ (สาขาเมืองสระบุรี)", "end_lat": PLANT[0], "end_lng": PLANT[1]}]
# Universe's own answers, 22 Dec 2026 12:48 (the live account)
DEVICES = [
    {"deviceId": 4665, "vehiclLicense": "84-3954 สระบุรี", "vehicleBrand": "", "province": "", "chassic": "", "gpsType": "T399L", "gpsBrand": "MEITRACK", "expiration_date": "2027-01-10"},
    {"deviceId": 4666, "vehiclLicense": "84-7169 สระบุรี", "vehicleBrand": "", "province": "", "chassic": "", "gpsType": "T399L", "gpsBrand": "MEITRACK", "expiration_date": "2027-01-10"},
    {"deviceId": 4667, "vehiclLicense": "1ฒฒ 2696 กรุงเทพมหานคร", "vehicleBrand": "", "province": "", "chassic": "", "gpsType": "T399L", "gpsBrand": "MEITRACK", "expiration_date": "2027-01-10"}]
SNAP = {"odometer": 12100.038887587185, "chassis": None, "license": None, "province": "สระบุรี", "lat": 14.536443, "lon": 100.94815, "ptoStatus": None,
        "gpsTime": 1797918457000, "ptoDuration": None, "gpsStatus": "online",
        "address": "( 59.71 m) บริษัท กระเบื้องกระดาษไทย จำกัด  ต.ตะกุด อ.เมืองสระบุรี  จ.สระบุรี 18000"}
VEHICLES = [{"id": "v30", "vehicle_number": "30", "plate_number": "84-3954", "branch": "สระบุรี", "active": True},
            {"id": "v38", "vehicle_number": "38", "plate_number": "84-7169", "branch": "สระบุรี", "active": True},
            {"id": "v3", "vehicle_number": "3", "plate_number": "1ฒฒ 2696", "branch": "สระบุรี", "active": True},
            {"id": "v5", "vehicle_number": "5", "plate_number": "1ฒถ 2085", "branch": "สระบุรี", "active": True}]
NOW = datetime(2026, 12, 22, 12, 49, tzinfo=TZ)


def at(hm):
    h, m = hm.split(":")[:2]
    s = int(hm.split(":")[2]) if hm.count(":") == 2 else 0
    return datetime(2026, 12, 22, int(h), int(m), s, tzinfo=TZ)


def smp(hm, ll=PLANT, odo=100.0, status="online"):
    return {"at": at(hm), "lat": ll[0], "lng": ll[1], "odometer_km": odo, "day_km": None, "address": None, "gps_status": status}


def row(hm, ll=PLANT, odo=100.0, address="( 12.00 m) ร้าน  ต.ปากเพรียว"):
    return {"gps_ts": at(hm).isoformat(), "lat": ll[0], "lng": ll[1], "odometer_km": odo, "address": address}


# ------------------------------------------------------------------ the boxes
def test_the_province_is_the_words_after_the_plate_and_the_boxes_are_matched_by_plate():
    assert [u.province_of(d) for d in DEVICES] == ["สระบุรี", "สระบุรี", "กรุงเทพมหานคร"]      # #3 is registered in Bangkok
    assert [u.plate_text(d) for d in DEVICES] == ["84-3954", "84-7169", "1ฒฒ 2696"]
    assert u.province_of({"province": "ภูเก็ต", "vehiclLicense": "84-3954 สระบุรี"}) == "ภูเก็ต"   # the list's own, once it sends one
    assert u.province_of({"vehiclLicense": "สระบุรี"}) == "" and u.province_of({}) == ""
    stranger = {"deviceId": 9, "vehiclLicense": "70-1234 ชลบุรี"}                              # not a truck here: never asked
    no_province = {"deviceId": 10, "vehiclLicense": "1ฒถ 2085"}                               # cannot be asked: left out
    got = u.match_devices(DEVICES + [stranger, no_province, {"vehiclLicense": "84-3954 สระบุรี"}], VEHICLES)
    assert [(d["device_id"], d["province"], d["vehicle"]["vehicle_number"]) for d in got] == [(4665, "สระบุรี", "30"), (4666, "สระบุรี", "38"), (4667, "กรุงเทพมหานคร", "3")]
    assert got[0]["plate"] == "84-3954 สระบุรี" and got[0]["gps_brand"] == "MEITRACK" and got[0]["expires"] == "2027-01-10"


# ------------------------------------------------------------------ a report
def test_a_snapshot_becomes_a_report_in_thai_time_or_nothing():
    s = u.sample_of(SNAP, NOW)
    assert s["at"].isoformat() == "2026-12-22T12:47:37+07:00" and (s["lat"], s["lng"]) == (14.536443, 100.94815)
    assert s["odometer_km"] == 12100.038887587185 and s["gps_status"] == "online"
    assert s["address"].startswith("( 59.71 m) บริษัท") and "  " not in s["address"]
    assert u.place_of(SNAP["address"]) == "บริษัท กระเบื้องกระดาษไทย จำกัด ต.ตะกุด อ.เมืองสระบุรี จ.สระบุรี 18000"
    assert u.place_of("( 1,375.68 m) วัดสันมะค่า") == "วัดสันมะค่า" and u.place_of("") is None and u.place_of(None) is None
    assert u.parse_time(1797918457) == u.parse_time(1797918457000)                             # seconds are read too
    assert u.sample_of({**SNAP, "gpsTime": None}, NOW) is None and u.sample_of({**SNAP, "lat": 0, "lon": 0}, NOW) is None
    assert u.sample_of({**SNAP, "lat": None}, NOW) is None
    assert u.sample_of({**SNAP, "gpsTime": 1797918457000 + 3600_000}, NOW) is None            # a box with its clock an hour ahead
    assert u.sample_of({**SNAP, "odometer": None}, NOW)["odometer_km"] is None


def test_a_report_is_kept_when_the_truck_moved_every_ten_minutes_while_it_stands_and_just_before_it_moves_off():
    a = smp("06:00")
    assert u.decide(None, None, a) == [a]                                                       # the first ever
    assert u.decide(a, a, smp("06:00")) == []                                                   # the box has not reported since
    b = smp("06:01")
    assert u.decide(a, a, b) == []                                                              # standing: not yet
    c = smp("06:09")
    assert u.decide(a, b, c) == []
    d = smp("06:10")
    assert u.decide(a, c, d) == [d]                                                             # ten minutes: one to say it still stands
    e, f = smp("06:14"), smp("06:15", ROAD, 100.4)
    assert u.decide(d, e, f) == [e, f]                                                          # it moved: the last minute it stood, then where it is
    gone = smp("06:16", FAR, 101.0)
    assert u.decide(f, f, gone) == [gone]                                                       # driving on: prev is already kept
    crept = smp("06:17", FAR, 101.06)
    assert u.decide(gone, gone, crept) == [crept]                                               # the odometer alone says it moved
    off = smp("06:18", FAR, 101.06, status="offline")
    assert u.decide(crept, crept, off) == [off]                                                 # the box's status changed
    assert u.decide(off, off, smp("06:17", ROAD)) == []                                         # an older report is never kept
    assert u.speed_between(e, f) > 100 and u.speed_between(None, f) is None and u.speed_between(a, f) is None   # 15 min apart: no speed
    assert u.speed_between(a, b) == 0.0


# ------------------------------------------------------------------ a day from its points
def a_day():
    """The night at the plant, out at 05:40, a 10-minute shop, a red light, 65 minutes far away, back at 08:40 for the rest of the day."""
    near = (SHOP[0] + 0.0002, SHOP[1])
    return [row("00:05"), row("00:15"), row("05:38"), row("05:39"),                              # the night: a report every ten minutes
            row("05:40", ROAD, 101.0), row("05:41", (14.62, 100.88), 102.0),
            row("05:42", SHOP, 104.0), row("05:43", near, 104.0), row("05:51", SHOP, 104.0), row("05:52", ROAD, 105.0),   # 10 min at the shop
            row("05:53", (14.67, 100.83), 107.0), row("05:54", (14.6701, 100.83), 107.0), row("05:55", (14.69, 100.81), 109.0),   # a red light
            row("05:56", FAR, 110.0), row("06:06", FAR, 110.0), row("06:59", FAR, 110.0), row("07:00", FAR, 110.0), row("07:01", ROAD, 118.0),  # 65 min
            row("08:40", PLANT, 130.0), row("08:50", PLANT, 130.0), row("23:50", PLANT, 130.0)]


def test_a_point_is_standing_when_either_side_of_it_is_and_the_last_run_is_the_night():
    evs = u.events_of(u.clean_points(a_day()))
    by = {e["event_ts"][11:16]: e for e in evs}
    assert by["05:42"]["speed"] < 3 and by["05:51"]["speed"] < 3          # the report it arrived with, and the last before it left
    assert by["05:40"]["speed"] > 30 and by["05:52"]["speed"] > 30
    assert by["05:39"]["speed"] == 0 and all(e["ignition"] is False for e in evs)
    assert by["05:42"]["position_description"] == "ร้าน ต.ปากเพรียว"
    assert evs[u.trailing_start(evs)]["event_ts"][11:16] == "08:40"
    assert u.trailing_start(u.events_of(u.clean_points(a_day()[:6]))) is None   # the data ends driving
    assert u.clean_points(a_day() + a_day() + [{"gps_ts": None, "lat": 1, "lng": 1}, row("09:00", (0, 0))]) == u.clean_points(a_day())


def test_a_day_is_its_stops_and_the_driving_between_them():
    d = u.build_day("0b7f3c2e-aaaa-bbbb-cccc-000000000030", DAY, a_day(), GEOS)
    stops = [(s["start_ts"][11:16], s["end_ts"][11:16]) for s in d["stops"]]
    assert stops == [("00:05", "05:40"), ("05:42", "05:52"), ("05:56", "07:01")]                 # the night's wait is cut by stops_of
    assert d["stops"][0]["geofence"].startswith("โรงน้ำแข็ง") and d["stops"][1]["geofence"] is None
    assert d["stops"][1]["place"] == "ร้าน ต.ปากเพรียว" and all(s["engine_on_min"] is None for s in d["stops"])
    trips = d["trips"]
    assert [(t["start_ts"][11:16], t["end_ts"][11:16], t["km"]) for t in trips] == [("05:40", "05:42", 4.0), ("05:52", "05:56", 6.0), ("07:01", "08:40", 20.0)]
    assert sum(t["km"] for t in trips) == 30.0                                                   # every km of the day is some trip's
    assert all(t["trip_id"].startswith("u0b7f3c2e-") and t["day"] == "2026-12-22" and t["vehicle_id"].endswith("30") for t in trips)
    assert trips[0]["start_geofence"] is None and trips[2]["end_geofence"].startswith("โรงน้ำแข็ง")   # 05:40 is already on the road
    assert trips[2]["end_place"] == "ร้าน ต.ปากเพรียว" and trips[0]["idle_s"] is None and trips[0]["max_speed"] is None
    assert len({t["trip_id"] for t in trips}) == 3
    enc, n_raw, n = d["track"]
    assert n_raw == 21 and 5 < n < 15 and g.decode_polyline(enc)[0] == (round(PLANT[0], 5), round(PLANT[1], 5))
    view = g.day_view({"id": "v30", "vehicle_number": "30"}, DAY, trips, enc, [], [], "universe", True, d["stops"])
    assert view["summary"]["km"] == 30.0 and view["summary"]["trips"] == 3 and view["summary"]["stops"] == 2
    assert (view["summary"]["first_out"][11:16], view["summary"]["last_in"][11:16]) == ("05:40", "08:40")
    assert [(s["minutes"], s["long"], s["home"], s["engine_on_min"]) for s in view["stops"]] == [(10, False, False, 0), (65, True, False, 0)]


def test_a_truck_that_never_left_has_no_trips_and_jitter_in_the_yard_is_not_one():
    jitter = (PLANT[0] + 0.0008, PLANT[1])                                                       # 90 m: the run of standing breaks
    rows = [row("00:05"), row("06:00"), row("06:01", jitter), row("06:02"), row("12:00"), row("23:50")]
    d = u.build_day("v", DAY, rows, GEOS)
    assert d["trips"] == [] and d["n"] == 6
    assert u.build_day("v", DAY, [], GEOS) == {"trips": [], "track": ("", 0, 0), "stops": [], "n": 0, "km": None, "engine": False}
    assert u.build_day("v", DAY, [row("06:00")], GEOS)["trips"] == []


def test_a_trip_without_odometers_is_measured_along_its_points():
    rows = [row("06:00", PLANT, None), row("06:10", PLANT, None), row("06:11", ROAD, None), row("06:12", FAR, None), row("06:13", FAR, None), row("06:30", FAR, None)]
    t = u.build_day("v", DAY, rows, GEOS)["trips"]
    way = (g.haversine(PLANT, ROAD) + g.haversine(ROAD, FAR)) / 1000
    assert len(t) == 1 and abs(t[0]["km"] - way) < 0.01 and (t[0]["start_ts"][11:16], t[0]["end_ts"][11:16]) == ("06:11", "06:12")


def test_the_nights_km_is_the_odometer_since_the_last_point_before_the_day():
    before = {"gps_ts": "2026-12-21T16:50:00+00:00", "odometer_km": 100.0}                       # 23:50 Thai on the 21st
    last = {"gps_ts": "2026-12-22T16:50:00+00:00", "odometer_km": 229.6}
    assert u.km_row("v", DAY, before, last) == {"vehicle_id": "v", "kind": "gps", "start_date": "2026-12-22", "end_date": "2026-12-22", "km": 130,
                                                "notes": "Universe อัตโนมัติ"}
    gap = {"gps_ts": "2026-12-18T03:00:00+00:00", "odometer_km": 100.0}                          # the server was off three days: one row over them
    assert u.km_row("v", DAY, gap, last)["start_date"] == "2026-12-19"
    assert u.km_row("v", DAY, None, last) is None and u.km_row("v", DAY, before, None) is None   # the first day: nothing to take it from
    assert u.km_row("v", DAY, before, {**last, "odometer_km": 50.0}) is None                     # the count went back: a box swapped
    assert u.km_row("v", DAY, before, {**last, "odometer_km": 5000.0}) is None                   # not driving
    assert u.km_row("v", DAY, {**before, "odometer_km": None}, last) is None
    night = {"kind": "gps", "start_date": "2026-12-22", "end_date": "2026-12-22", "km": 130, "notes": u.KM_NOTE}
    assert sp._nightly_rows([night]) == [(DAY, DAY, 130.0)] and u.KM_NOTE in sp.GPS_NIGHTLY_NOTES   # the plan reads it as a measured night


# ------------------------------------------------------------------ the live map
def test_the_live_rows_say_parked_not_engine_off_and_an_old_report_is_not_moving():
    devs = [{"device_id": 4665, "vehicle_id": "v30", "gps_ts": "2026-12-22T05:48:25+00:00", "lat": 14.5, "lng": 100.9, "speed_kmh": 42.4, "address": "( 5.00 m) ถนนพหลโยธิน"},
            {"device_id": 4666, "vehicle_id": "v38", "gps_ts": "2026-12-22T05:20:00+00:00", "lat": 14.6, "lng": 100.8, "speed_kmh": 60.0, "address": None},
            {"device_id": 4667, "vehicle_id": "v3", "gps_ts": "2026-12-10T05:20:00+00:00", "lat": 14.6, "lng": 100.8, "speed_kmh": 0, "address": None},
            {"device_id": 1, "vehicle_id": "gone", "gps_ts": "2026-12-22T05:48:25+00:00", "lat": 14.6, "lng": 100.8},
            {"device_id": 2, "vehicle_id": "v5", "gps_ts": None, "lat": None, "lng": None}]
    out = {t["truck"]: t for t in u.live_rows(devs, VEHICLES, NOW)}
    assert set(out) == {"30", "38", "3"}
    t = out["30"]
    assert (t["moving"], t["speed"], t["ignition"], t["address"], t["silent"], t["gps"]) == (True, 42, None, "ถนนพหลโยธิน", False, "universe")
    assert t["event_ts"] == "2026-12-22T12:48:25+07:00" and t["plate"] == "84-3954" and t["box_off"] is None
    assert (out["38"]["moving"], out["38"]["speed"]) == (False, 0)                              # its last report is 29 minutes old
    assert out["3"]["silent"] and not out["3"]["moving"]


def test_one_row_a_truck_cartracks_unless_its_box_is_dead():
    ct = [{"vehicle_id": "v5", "truck": "5", "branch": "สระบุรี", "silent": False, "box_off": None},
          {"vehicle_id": "v30", "truck": "30", "branch": "สระบุรี", "silent": True, "box_off": None},
          {"vehicle_id": "v38", "truck": "38", "branch": "สระบุรี", "silent": False, "box_off": None}]
    un = [{"vehicle_id": "v30", "truck": "30", "branch": "สระบุรี", "gps": "universe"}, {"vehicle_id": "v38", "truck": "38", "branch": "สระบุรี", "gps": "universe"},
          {"vehicle_id": "v3", "truck": "3", "branch": "สระบุรี", "gps": "universe"}]
    out = u.merge_live(ct, un)
    assert [(t["truck"], t.get("gps")) for t in out] == [("3", "universe"), ("5", None), ("30", "universe"), ("38", None)]
    assert u.merge_live(ct, []) == ct and [t["truck"] for t in u.merge_live([], un)] == ["3", "30", "38"]


# ------------------------------------------------------------------ the collector
class Db:
    """A supabase that remembers what was written and answers from `tables`."""
    def __init__(self, **tables):
        self.tables, self.inserts, self.deletes, self.fail = {k: list(v) for k, v in tables.items()}, [], [], False

    def select(self, table, params=None):
        return list(self.tables.get(table, []))

    select_all = select

    def insert(self, table, rows, on_conflict=None, ignore_duplicates=False):
        if self.fail:
            raise supabase.SupabaseError("down")
        self.inserts.append((table, rows, on_conflict, ignore_duplicates))
        return rows

    def delete(self, table, match):
        self.deletes.append((table, match))


@pytest.fixture
def collector(monkeypatch):
    db = Db()
    for name in ("select", "select_all", "insert", "delete"):
        monkeypatch.setattr(supabase, name, getattr(db, name))
    monkeypatch.setattr(u, "_state", {**u._state, "devices": u.match_devices(DEVICES, VEHICLES), "devices_at": 1e18, "paused": {}, "auth_until": 0.0})
    monkeypatch.setattr(u, "_saved", {})
    monkeypatch.setattr(u, "_prev", {})
    monkeypatch.setattr(u.time, "sleep", lambda s: None)
    answers = {}
    asked = []

    def snapshot(device_id, province):
        asked.append((device_id, province))
        got = answers[device_id]
        if isinstance(got, Exception):
            raise got
        return got
    monkeypatch.setattr(u, "fetch_snapshot", snapshot)
    return db, answers, asked


def snap(ms_after=0, lat=14.536443, lon=100.94815, odo=12100.0):
    return {**SNAP, "gpsTime": SNAP["gpsTime"] + ms_after, "lat": lat, "lon": lon, "odometer": odo}


def test_a_round_asks_every_box_with_its_province_and_keeps_what_is_new(collector):
    db, answers, asked = collector
    answers.update({4665: snap(), 4666: snap(lat=14.447506, lon=100.848133, odo=2019.9), 4667: {**snap(), "lat": None}})
    assert u.poll(NOW) == {"asked": 3, "new": 2, "kept": 2}
    assert asked == [(4665, "สระบุรี"), (4666, "สระบุรี"), (4667, "กรุงเทพมหานคร")]
    (t1, points, c1, ign), (t2, boxes, c2, _) = db.inserts
    assert (t1, c1, ign) == ("universe_points", "vehicle_id,gps_ts", True) and (t2, c2) == ("universe_devices", "device_id")
    assert [(p["vehicle_id"], p["device_id"], p["gps_ts"], p["odometer_km"]) for p in points] == [("v30", 4665, "2026-12-22T12:47:37+07:00", 12100.0),
                                                                                                    ("v38", 4666, "2026-12-22T12:47:37+07:00", 2019.9)]
    assert boxes[0]["province"] == "สระบุรี" and boxes[0]["speed_kmh"] is None and boxes[0]["plate"] == "84-3954 สระบุรี" and boxes[0]["lat"] == 14.536443
    assert "driver" not in str(db.inserts).lower()
    db.inserts.clear()
    assert u.poll(NOW + timedelta(minutes=1)) == {"asked": 3, "new": 0, "kept": 0} and db.inserts == []   # the same reports again: nothing written
    answers[4665] = snap(70_000, lat=14.537771, lon=100.947208, odo=12100.2)                    # it drove on
    answers[4666] = snap(70_000, lat=14.447506, lon=100.848133, odo=2019.9)                     # it stands
    assert u.poll(NOW + timedelta(minutes=2)) == {"asked": 3, "new": 2, "kept": 1}
    (_, points, _, _), (_, boxes, _, _) = db.inserts
    assert [p["vehicle_id"] for p in points] == ["v30"] and [b["device_id"] for b in boxes] == [4665, 4666]
    assert 5 < boxes[0]["speed_kmh"] < 12 and boxes[1]["speed_kmh"] == 0.0                       # 180 m in 70 s; standing


def test_a_failed_write_is_tried_again_and_a_restart_goes_on_from_the_table(collector):
    db, answers, _ = collector
    answers.update({4665: snap(), 4666: UniverseDown(), 4667: UniverseDown()})
    db.fail = True
    with pytest.raises(supabase.SupabaseError):
        u.poll(NOW)
    db.fail = False
    assert u.poll(NOW)["kept"] == 1                                                              # nothing was remembered as kept
    u._saved.clear(), u._prev.clear()                                                            # a restart
    db.tables["universe_points"] = [{"gps_ts": "2026-12-22T05:47:37+00:00", "lat": 14.536443, "lng": 100.94815, "odometer_km": 12100.0, "gps_status": "online"}]
    db.inserts.clear()
    assert u.poll(NOW) == {"asked": 3, "new": 1, "kept": 0}                                      # the point is in the table already
    assert [t for t, *_ in db.inserts] == ["universe_devices"]


class UniverseDown(u.UniverseError):
    pass


def test_a_refused_box_rests_and_a_refused_login_stops_the_round(collector):
    db, answers, asked = collector
    answers.update({4665: snap(), 4666: snap(), 4667: u.UniverseRefused("Province Not found")})
    assert u.poll(NOW)["asked"] == 3 and 4667 in u._state["paused"]
    asked.clear()
    u.poll(NOW + timedelta(minutes=1))
    assert [a[0] for a in asked] == [4665, 4666]                                                 # the refused box is not asked again at once
    u._state["paused"].clear()
    answers.update({4665: u.UniverseRefused("x"), 4666: u.UniverseRefused("x")})
    with pytest.raises(u.UniverseRefused):                                                       # every box refused: it is the login
        u.poll(NOW + timedelta(minutes=2))


def test_the_device_list_is_kept_and_a_refused_login_is_not_swallowed(monkeypatch):
    monkeypatch.setattr(g, "_vehicles", lambda: VEHICLES)
    calls = []
    monkeypatch.setattr(u, "fetch_devices", lambda: calls.append(1) or DEVICES)
    monkeypatch.setattr(u, "_state", {**u._state, "devices": None, "devices_at": 0.0})
    assert len(u.devices()) == 3 and len(u.devices()) == 3 and calls == [1]

    def down():
        raise u.UniverseError("ต่อ Universe ไม่ได้")
    monkeypatch.setattr(u, "fetch_devices", down)
    u._state["devices_at"] = -1e18
    assert len(u.devices()) == 3 and u._state["devices_wait"] == u.DEVICES_RETRY               # the last list goes on

    def refused():
        raise u.UniverseRefused("no")
    monkeypatch.setattr(u, "fetch_devices", refused)
    u._state["devices_at"] = -1e18
    with pytest.raises(u.UniverseRefused):
        u.devices()


def test_http_a_401_is_a_refusal_and_the_password_is_never_in_an_error(monkeypatch):
    object.__setattr__(u.settings, "universe_user", "acct#user")
    object.__setattr__(u.settings, "universe_password", "s3cret-pass")
    sent = []

    class R:
        def __init__(self, status, body):
            self.status_code, self._body = status, body

        def json(self):
            if self._body is None:
                raise ValueError
            return self._body
    replies = []

    def post(url, json=None, auth=None, timeout=None):
        sent.append((url, json, auth))
        return replies.pop(0)
    monkeypatch.setattr(u.httpx, "post", post)
    try:
        replies[:] = [R(200, DEVICES), R(401, []), R(500, None)]
        assert len(u.fetch_devices()) == 3 and sent[0] == ("https://universe-api-service.attg.cc/api/v1/deviceAcc", None, ("acct#user", "s3cret-pass"))
        with pytest.raises(u.UniverseRefused):
            u.fetch_devices()
        with pytest.raises(u.UniverseError) as e:
            u.fetch_devices()
        assert "500" in str(e.value) and "s3cret" not in str(e.value)
        replies[:] = [R(200, {"result": True, "data": SNAP}), R(401, {"result": False, "data": "Province Not found"}), R(200, {"result": True, "data": []})]
        assert u.fetch_snapshot(4665, "สระบุรี") == SNAP and sent[-1][1] == {"deviceId": 4665, "province": "สระบุรี", "typeId": 1}
        with pytest.raises(u.UniverseRefused) as e:
            u.fetch_snapshot(4665, "")
        assert "Province Not found" in str(e.value)
        with pytest.raises(u.UniverseError):
            u.fetch_snapshot(4665, "สระบุรี")
    finally:
        object.__setattr__(u.settings, "universe_user", "")
        object.__setattr__(u.settings, "universe_password", "")
    assert not u.configured()
    with pytest.raises(u.UniverseError):
        u._post("/api/v1/deviceAcc")


# ------------------------------------------------------------------ a day, stored
def test_a_stored_day_replaces_only_its_own_trips_and_its_own_km_row(monkeypatch):
    db = Db(universe_points=a_day())
    for name in ("select", "select_all", "insert", "delete"):
        monkeypatch.setattr(supabase, name, getattr(db, name))
    monkeypatch.setattr(u, "_point_before", lambda vid, day: {"gps_ts": "2026-12-21T16:50:00+00:00", "odometer_km": 99.0})
    got = u.roll_day("v30", DAY, GEOS)
    assert got == {"vehicle_id": "v30", "day": "2026-12-22", "points": 21, "trips": 3, "stops": 3, "km": 31}
    assert db.deletes == [("cartrack_trips", {"day": "eq.2026-12-22", "vehicle_id": "eq.v30", "trip_id": "like.u*"}),
                          ("km_readings", {"kind": "eq.gps", "notes": "eq.Universe อัตโนมัติ", "vehicle_id": "eq.v30", "end_date": "eq.2026-12-22"})]
    tables = [(t, c) for t, _, c, _ in db.inserts]
    assert tables == [("cartrack_trips", "trip_id"), ("cartrack_tracks", "vehicle_id,day"), ("km_readings", None)]
    track = db.inserts[1][1][0]
    assert track["n_raw"] == 21 and len(track["stops"]) == 3 and track["day"] == "2026-12-22" and track["points"]
    assert db.inserts[2][1] == [{"vehicle_id": "v30", "kind": "gps", "start_date": "2026-12-22", "end_date": "2026-12-22", "km": 31, "notes": "Universe อัตโนมัติ"}]
    db.tables["universe_points"] = []
    db.inserts.clear(), db.deletes.clear()
    assert u.roll_day("v30", DAY, GEOS) is None and db.inserts == [] and db.deletes == []        # no point that day: nothing is touched


def test_cartracks_own_day_written_again_leaves_the_universe_trips(monkeypatch):
    db = Db()
    for name in ("select", "select_all", "insert", "delete"):
        monkeypatch.setattr(supabase, name, getattr(db, name))
    g._store(DAY, {}, {})
    assert db.deletes == [("cartrack_trips", {"day": "eq.2026-12-22", "trip_id": "not.like.u*"})]
    assert u.TRIP_PREFIX == g.UNIVERSE_TRIP == "u"


def test_the_days_of_the_last_two_weeks_that_are_missing_are_made_oldest_first(monkeypatch):
    db = Db(cartrack_tracks=[{"vehicle_id": "v30", "day": "2026-12-21"}, {"vehicle_id": "v30", "day": "2026-12-19"}])
    for name in ("select", "select_all", "insert", "delete"):
        monkeypatch.setattr(supabase, name, getattr(db, name))
    monkeypatch.setattr(u, "owned", lambda fresh=False: {"v30"})
    monkeypatch.setattr(g, "has_v114", lambda: True)
    monkeypatch.setattr(u, "geofences", lambda strict=False: GEOS)
    made = []
    monkeypatch.setattr(u, "roll_day", lambda vid, day, geos: made.append(day.isoformat()) or ({"day": day.isoformat()} if day.day == 20 else None))
    assert u.roll(DAY) == [{"day": "2026-12-20"}]
    assert made == [f"2026-12-{n:02d}" for n in (8, 9, 10, 11, 12, 13, 14, 15, 16, 17, 18, 20)]   # not the 19th and 21st (stored), never today
    monkeypatch.setattr(u, "owned", lambda fresh=False: set())
    assert u.roll(DAY) == []


def test_a_stored_day_without_the_ignition_is_made_again_once_its_points_have_it(monkeypatch):
    blind, knows = [{"name": "ร้าน ก", "engine_on_min": None}], [{"name": "ร้าน ก", "engine_on_min": 4}]
    db = Db(cartrack_tracks=[{"vehicle_id": "v30", "day": f"2026-12-{n:02d}", "stops": blind} for n in range(8, 20)]
            + [{"vehicle_id": "v30", "day": "2026-12-20", "stops": knows}, {"vehicle_id": "v30", "day": "2026-12-21", "stops": []}])
    asked = []

    def select(table, params=None):                    # the 18th and 19th have points with the ignition now; the days before have none
        if table == "universe_points":
            asked.append((params["gps_ts"][0], params["engine_on"], params["limit"]))
            return [{"gps_ts": "x"}] if params["gps_ts"][0] >= "gte.2026-12-17T17:00:00Z" else []
        return db.select(table, params)
    monkeypatch.setattr(supabase, "select", select)
    monkeypatch.setattr(supabase, "select_all", db.select_all)
    monkeypatch.setattr(u, "owned", lambda fresh=False: {"v30"})
    monkeypatch.setattr(g, "has_v114", lambda: True)
    monkeypatch.setattr(u, "geofences", lambda strict=False: GEOS)
    made = []
    monkeypatch.setattr(u, "roll_day", lambda vid, day, geos: made.append(day.isoformat()) or {"day": day.isoformat()})
    assert u.roll(DAY) == [{"day": "2026-12-18"}, {"day": "2026-12-19"}] and made == ["2026-12-18", "2026-12-19"]
    assert len(asked) == 12 and asked[0] == ("gte.2026-12-07T17:00:00Z", "not.is.null", "1")     # the 20th (knows) and 21st (no stop) are not asked about


def test_a_truck_cartrack_still_reports_keeps_its_cartrack_days(monkeypatch):
    db = Db(universe_devices=[{"vehicle_id": "v30"}, {"vehicle_id": "v5"}, {"vehicle_id": "v38"}],
            cartrack_odometer=[{"vehicle_id": "v5", "day": "2026-12-21", "cartrack_ts": "2026-12-21T15:00:00+00:00"},      # reporting: Cartrack's
                               {"vehicle_id": "v38", "day": "2026-12-21", "cartrack_ts": "2026-11-01T15:00:00+00:00"}])    # a dead Cartrack box
    for name in ("select", "select_all"):
        monkeypatch.setattr(supabase, name, getattr(db, name))
    monkeypatch.setattr(u, "has_v133", lambda: True)
    monkeypatch.setattr(cartrack, "has_v97", lambda: True)
    monkeypatch.setattr(u, "_own", {"at": 0.0, "ids": set()})
    assert u.owned() == {"v30", "v38"} and u.owns("v30") and not u.owns("v5")


def test_the_job_does_nothing_without_a_login_and_starts_one_collector(monkeypatch):
    started = []

    class T:
        def __init__(self, target=None, args=(), name=None, daemon=None):
            self.name = name

        def start(self):
            started.append(self.name)
    monkeypatch.setattr(u.threading, "Thread", T)
    monkeypatch.setattr(u, "_state", {**u._state, "thread": None})
    monkeypatch.setattr(u, "_roll", {"day": None, "tried": 0.0})
    monkeypatch.setattr(u, "has_v133", lambda: True)
    monkeypatch.setattr(u, "configured", lambda: False)
    assert u.job(datetime(2026, 12, 22, 3, 0, tzinfo=TZ)) is False and started == []
    monkeypatch.setattr(u, "configured", lambda: True)
    assert u.job(datetime(2026, 12, 22, 0, 5, tzinfo=TZ)) is False and started == ["universe-gps"]     # before 00:10: the collector only
    assert u.job(datetime(2026, 12, 22, 0, 10, tzinfo=TZ)) is True and started == ["universe-gps", "universe-days"]
    assert u.job(datetime(2026, 12, 22, 0, 11, tzinfo=TZ)) is False                                      # just tried: not again for ten minutes
    u._roll.update(day="2026-12-22", tried=0.0)
    assert u.job(datetime(2026, 12, 22, 9, 0, tzinfo=TZ)) is False and started == ["universe-gps", "universe-days"]   # done for today


# ------------------------------------------------------------------ the pages
def test_the_day_of_a_universe_truck_is_built_from_its_points_and_cartrack_is_not_asked(monkeypatch):
    vid = "0b7f3c2e-aaaa-bbbb-cccc-000000000030"
    db = Db(vehicles=[{"id": vid, "vehicle_number": "30", "plate_number": "84-3954", "branch": "สระบุรี", "active": True}], universe_points=a_day())
    for name in ("select", "select_all", "insert", "delete"):
        monkeypatch.setattr(supabase, name, getattr(db, name))
    monkeypatch.setattr(u, "owns", lambda v: v == vid)
    monkeypatch.setattr(u, "geofences", lambda strict=False: GEOS)
    monkeypatch.setattr(g, "has_v114", lambda: True)
    monkeypatch.setattr(g, "_usual", lambda v, d: [])
    monkeypatch.setattr(g, "_days", lambda v, d: [])
    monkeypatch.setattr(cartrack, "thai_now", lambda: datetime(2026, 12, 22, 13, 0, tzinfo=TZ))

    def never(*a, **k):
        raise AssertionError("Cartrack must not be asked for a Universe truck")
    monkeypatch.setattr(g, "_fetch_one", never)
    out = g.day(vid, DAY)
    assert (out["gps"], out["source"], out["truck"]) == ("universe", "universe", "30") and db.inserts == []     # today is never stored
    assert out["engine"] is False                                                                               # these points came without the ignition
    assert out["summary"]["km"] == 30.0 and out["summary"]["stops"] == 2 and out["summary"]["long_stops"] == 1 and out["track"]


def test_the_universe_status_is_the_owners_alone(monkeypatch):
    from app import main
    object.__setattr__(main.settings, "app_token", "secret")
    monkeypatch.setattr(main.supabase, "configured", lambda: True)
    monkeypatch.setattr(u, "status", lambda: {"configured": True, "ready": True, "trucks": []})
    everything = list(users.MENUS)
    monkeypatch.setattr(users, "session_user", lambda t: {"id": 1, "name": "บัญชี", "username": "acc1", "menus": everything} if t == "u_all" else None)
    c = TestClient(main.app)
    assert c.get("/api/universe/status", headers={"X-App-Token": "u_all"}).status_code == 403
    assert c.get("/api/universe/status").status_code == 403
    assert c.get("/api/universe/status", headers={"X-App-Token": "secret"}).json()["ready"] is True


# ------------------------------------------------------------------ Universe's own history (22 Dec 2026: "fixed, please test again")
def hist(ms_after, lat=14.536443, lon=100.94815, odo=12100.0):
    """A typeId 2 row as the guide gives it."""
    return {"odometer": odo, "chassis": None, "license": None, "province": "สระบุรี", "lat": lat, "lon": lon, "gpsTime": SNAP["gpsTime"] + ms_after,
            "gpsStatus": "online", "gpsTimeStr": "x", "address": "( 5.00 m) ถนน"}


def test_history_rows_are_read_like_reports_and_kept_by_the_same_rules():
    late = NOW + timedelta(hours=6)
    rows = [hist(120_000), hist(0), hist(0), hist(60_000), {"gpsTime": None}, hist(600_000), hist(660_000, lat=14.55, odo=12102.0), hist(720_000, lat=14.56, odo=12103.5)]
    smp = u.history_samples(rows, late)
    assert [int((x["at"] - smp[0]["at"]).total_seconds()) for x in smp] == [0, 60, 120, 600, 660, 720]      # oldest first, one per time
    keep, last, prev = u.thin(smp)
    assert [int((x["at"] - smp[0]["at"]).total_seconds()) for x in keep] == [0, 600, 660, 720]              # first, ten minutes on, then it drove
    assert last is keep[-1] and prev is smp[-1]
    more, last2, _ = u.thin(u.history_samples([hist(720_000, lat=14.56, odo=12103.5), hist(780_000, lat=14.56, odo=12103.5)], late), last, prev)
    assert more == [] and last2 is last                                                                    # the next window goes on where this one ended
    assert u.thin([]) == ([], None, None)
    a, b = at("00:00"), at("13:30")
    assert [(x.strftime("%H:%M"), y.strftime("%H:%M")) for x, y in u.history_windows(a, b)] == [("00:00", "06:00"), ("06:00", "12:00"), ("12:00", "13:30")]
    assert u.history_windows(b, a) == []


def test_the_note_of_a_history_answer_never_holds_a_drivers_details():
    late = NOW + timedelta(hours=6)
    pto = [{"deviceId": 4665, "timeStamp": SNAP["gpsTime"] + i * 60_000, "address": "ถนน", "doorStatus": 0, "lat": 14.5, "lon": 100.9, "driverId": "1234567890123",
            "driverMessage": "นาย ก", "speed": [0, 42.5, 60][i], "lastStatus_time": 1, "lastStatusTimeSting": "x", "eventTime": "x", "last_status": ["จอด", "วิ่ง", "วิ่ง"][i],
            "fuel": 50 + i} for i in range(3)]
    note = u.history_note([hist(0), hist(60_000), hist(180_000)], pto, late)
    assert note["t2"]["rows"] == 3 and note["t2"]["read"] == 3 and note["t2"]["gap_s"] == 120 and "gpsTimeStr" in note["t2"]["keys"]
    assert note["t2"]["first"] == "2026-12-22T12:47:37+07:00" and note["t2"]["sample"]["odometer"] == 12100.0
    t3 = note["t3"]
    assert (t3["rows"], t3["speed_max"], t3["speed_moving"], t3["status"], t3["door"], t3["fuel"], t3["driver_filled"]) == (3, 60, 2, {"วิ่ง": 2, "จอด": 1}, {"0": 3}, [50, 52], 3)
    assert "driverId" in t3["keys"] and "1234567890123" not in str(note) and "นาย ก" not in str(note) and "driverId" not in t3["sample"]
    empty = u.history_note([], [], late)
    assert empty["t2"]["rows"] == 0 and empty["t3"]["rows"] == 0 and empty["t2"]["sample"] is None


@pytest.fixture
def history(monkeypatch):
    db = Db()
    updates = []
    for name in ("select", "select_all", "insert", "delete"):
        monkeypatch.setattr(supabase, name, getattr(db, name))
    monkeypatch.setattr(supabase, "update", lambda table, match, values: updates.append((table, match, values)) or [])
    monkeypatch.setattr(u.time, "sleep", lambda s: None)
    asked = []
    answers = {}

    def fetch(device_id, province, type_id, start_ms, end_ms):
        asked.append((device_id, type_id, u.parse_time(start_ms).strftime("%d %H:%M"), u.parse_time(end_ms).strftime("%d %H:%M")))
        got = answers.get((device_id, type_id), [])
        if isinstance(got, Exception):
            raise got
        return [r for r in got if start_ms <= r.get("gpsTime", r.get("timeStamp", 0)) < end_ms]
    monkeypatch.setattr(u, "fetch_history", fetch)
    return db, updates, asked, answers


def test_an_empty_history_asks_two_calls_a_box_and_changes_nothing(history):
    db, updates, asked, answers = history
    box = u.match_devices(DEVICES, VEHICLES)[0]
    got = u.backfill_box(box, {"device_id": 4665, "gps_ts": NOW.isoformat()}, NOW)
    assert got == {"device_id": 4665, "rows": 0, "kept": 0, "to": None, "error": None}
    assert asked == [(4665, 2, "22 10:49", "22 12:49"), (4665, 3, "22 10:49", "22 12:49")] and db.inserts == []    # the box reports, its history is empty: stop
    (table, match, values), = updates
    assert (table, match) == ("universe_devices", {"device_id": "eq.4665"}) and values["history_to"] is None and values["history_at"] == NOW.isoformat()
    assert values["history_info"]["t2"]["rows"] == 0 and values["history_info"]["rows"] == 0 and values["history_info"]["asked_from"] == "2026-12-08T12:49:00+07:00"


def test_a_working_history_is_asked_two_weeks_back_the_first_time_and_from_where_it_got_to_after(history):
    db, updates, asked, answers = history
    box = u.match_devices(DEVICES, VEHICLES)[0]
    answers[(4665, 2)] = [hist(-3600_000 * 30, lat=14.40), hist(-3600_000 * 30 + 60_000, lat=14.40), hist(-60_000), hist(0, lat=14.55, odo=12101.0)]
    got = u.backfill_box(box, {"device_id": 4665, "gps_ts": NOW.isoformat()}, NOW)
    assert got["rows"] == 4 and got["kept"] == 4 and got["to"] == "2026-12-22T12:47:37+07:00" and got["error"] is None
    twos = [a for a in asked if a[1] == 2]
    assert twos[0] == (4665, 2, "22 10:49", "22 12:49") and twos[1][2] == "08 12:49" and twos[-1][3] == "22 10:49" and len(twos) == 1 + 56   # the last 2 h first, then 14 days in 6-h calls
    assert len([a for a in asked if a[1] == 3]) == 1                                                     # the PTO history is only looked at once
    assert all(t == "universe_points" and c == "vehicle_id,gps_ts" and not ign for t, _, c, ign in db.inserts)   # merged: a point already there gains the history's fields
    assert all("odometer_km" not in p and "engine_on" in p for _, rows, _, _ in db.inserts for p in rows)        # ... and keeps its own total
    points = [p for _, rows, _, _ in db.inserts for p in rows]
    assert [p["gps_ts"][:16] for p in points] == ["2026-12-21T06:47", "2026-12-21T06:48", "2026-12-22T12:46", "2026-12-22T12:47"]   # the 06:48 one: the last before it moved off
    assert points[0]["vehicle_id"] == "v30" and updates[-1][2]["history_to"] == "2026-12-22T12:47:37+07:00" and updates[-1][2]["history_info"]["kept"] == 4
    asked.clear()
    later = NOW + timedelta(minutes=30)
    u.backfill_box(box, {"device_id": 4665, "gps_ts": later.isoformat(), "history_to": "2026-12-22T12:47:37+07:00"}, later)
    assert asked == [(4665, 2, "22 12:42", "22 13:19"), (4665, 3, "22 12:42", "22 13:19")]                 # five minutes before where it got to


def test_a_silent_box_is_still_asked_for_its_older_days_and_a_failed_call_keeps_what_it_got(history):
    db, updates, asked, answers = history
    box = u.match_devices(DEVICES, VEHICLES)[0]
    answers[(4665, 2)] = [hist(-3600_000 * 30, lat=14.40)]
    got = u.backfill_box(box, {"device_id": 4665, "gps_ts": "2026-12-21T06:47:37+07:00"}, NOW)           # its last report is a day old
    assert got["kept"] == 1 and got["to"] == "2026-12-21T06:47:37+07:00" and len([a for a in asked if a[1] == 2]) == 57
    answers[(4665, 3)] = u.UniverseError("Universe ตอบ 500")                                              # the PTO call alone failing costs nothing
    got = u.backfill_box(box, {"device_id": 4665, "gps_ts": NOW.isoformat()}, NOW)
    assert got["error"] is None and updates[-1][2]["history_info"]["t3_error"] == "Universe ตอบ 500"
    answers[(4665, 2)] = u.UniverseError("Universe ตอบ 500")
    got = u.backfill_box(box, {"device_id": 4665, "gps_ts": NOW.isoformat(), "history_to": "2026-12-21T06:47:37+07:00"}, NOW)
    assert got["error"] == "Universe ตอบ 500" and got["to"] == "2026-12-21T06:47:37+07:00"               # where it got to is not lost


def test_a_refused_history_call_ends_the_run_for_every_box(history, monkeypatch):
    db, updates, asked, answers = history
    db.tables["universe_devices"] = [{"device_id": 4665, "gps_ts": NOW.isoformat()}, {"device_id": 4666, "gps_ts": NOW.isoformat()}]
    monkeypatch.setattr(u, "_state", {**u._state, "devices": u.match_devices(DEVICES, VEHICLES)})
    answers[(4665, 2)] = u.UniverseRefused("no")
    assert u.backfill(NOW) == [] and [a[0] for a in asked] == [4665]                                      # 4666 is not asked after a refusal
    assert updates[-1][2]["history_info"]["error"] == "no"
    answers.clear(), asked.clear()
    assert [r["device_id"] for r in u.backfill(NOW)] == [4665, 4666] and {a[0] for a in asked} == {4665, 4666}   # 4667 has no row yet: next time


def test_http_a_history_call_carries_the_window_and_an_empty_list_is_an_answer(monkeypatch):
    object.__setattr__(u.settings, "universe_user", "acct#user")
    object.__setattr__(u.settings, "universe_password", "pw")
    sent = []

    class R:
        def __init__(self, status, body):
            self.status_code, self._body = status, body

        def json(self):
            return self._body
    replies = [R(200, {"result": True, "data": []}), R(200, {"result": True, "data": [hist(0), "x"]}), R(401, {"result": False, "data": "ไม่พบอุปกรณ์"}), R(200, {"result": True, "data": {}})]
    monkeypatch.setattr(u.httpx, "post", lambda url, json=None, auth=None, timeout=None: sent.append(json) or replies.pop(0))
    try:
        assert u.fetch_history(4665, "สระบุรี", 2, 1797897600000, 1797933604000) == []
        assert sent[0] == {"deviceId": 4665, "province": "สระบุรี", "typeId": 2, "startTime": 1797897600000, "endTime": 1797933604000}   # Universe's own test request
        assert u.fetch_history(4665, "สระบุรี", 3, 1, 2) == [hist(0)]
        with pytest.raises(u.UniverseRefused):
            u.fetch_history(4665, "สระบุรี", 2, 1, 2)
        with pytest.raises(u.UniverseError):
            u.fetch_history(4665, "สระบุรี", 2, 1, 2)
    finally:
        object.__setattr__(u.settings, "universe_user", "")
        object.__setattr__(u.settings, "universe_password", "")


# ------------------------------------------------------------------ the history's "odometer" is the km since midnight
def hrow(hm, ll=PLANT, day_km=0.0):
    """A stored point that came from Universe's history."""
    return {"gps_ts": at(hm).isoformat(), "lat": ll[0], "lng": ll[1], "odometer_km": None, "day_km": day_km, "address": None}


def test_a_history_report_keeps_its_day_count_apart_from_the_total():
    late = NOW + timedelta(hours=6)
    smp = u.history_samples([hist(0, odo=116.88), hist(60_000, odo=116.97)], late)
    assert [(x["odometer_km"], x["day_km"]) for x in smp] == [(None, 116.88), (None, 116.97)]
    assert u.sample_of(SNAP, NOW)["day_km"] is None and u.sample_of(SNAP, NOW)["odometer_km"] > 12000
    box = u.match_devices(DEVICES, VEHICLES)[0]
    assert u._point_row(box, smp[0], "x")["day_km"] == 116.88 and u._point_row(box, smp[0], "x")["odometer_km"] is None
    a, b = {**smp[0]}, {**smp[1]}
    assert u._moved(a, b) and not u._moved(a, {**a, "day_km": 116.9})                                  # the count moving 90 m is movement
    assert not u._moved({**a, "odometer_km": 12871.4, "day_km": None}, a)                              # a total against a count says nothing


def test_a_day_of_both_kinds_is_put_on_one_scale():
    pts = u.clean_points([hrow("00:00:56", day_km=148.43),                                             # yesterday's count, a minute before it resets
                          hrow("00:01:56"), hrow("05:39"), hrow("05:41", ROAD, 3.0), row("05:41:30", ROAD, 12757.6), hrow("05:43", SHOP, 9.0),
                          row("05:44", SHOP, 12763.6), hrow("05:54", SHOP, 9.0), row("06:10", FAR, 12784.6)])
    u.day_scale(pts)
    assert [p["km"] for p in pts] == [None, 0.0, 0.0, 3.0, 3.0, 9.0, 9.0, 9.0, 30.0]                  # 12754.6 is the usual difference
    assert u.day_km_of(pts) == 30.0
    only_totals = u.day_scale(u.clean_points([row("06:00", PLANT, 100.0), row("06:10", ROAD, 104.0)]))
    assert [p["km"] for p in only_totals] == [100.0, 104.0] and u.day_km_of(only_totals) is None       # no history: the totals as they are
    evening = u.day_scale(u.clean_points([hrow("17:45", day_km=148.43), hrow("23:50", day_km=148.43)]))
    assert u.day_km_of(evening) == 148.43                                                              # the count starts at midnight, not at our first point
    apart = u.day_scale(u.clean_points([hrow("06:00", day_km=5.0), row("12:00", FAR, 12800.0)]))
    assert [p["km"] for p in apart] == [5.0, None]                                                     # nothing beside the total to scale it by
    assert u.day_km_of(u.day_scale(u.clean_points([hrow("06:00", day_km=5000.0)]))) is None and u.day_scale([]) == []


def test_a_day_from_history_alone_has_its_trips_km_and_its_nights_km(monkeypatch):
    rows = [hrow("00:00:56", day_km=143.3), hrow("00:01:56"), hrow("05:39"), hrow("05:40", ROAD, 1.0), hrow("05:42", SHOP, 4.0), hrow("05:51", SHOP, 4.0),
            hrow("05:52", ROAD, 5.0), hrow("05:56", FAR, 10.0), hrow("07:00", FAR, 10.0), hrow("07:01", ROAD, 18.0), hrow("08:40", PLANT, 30.0), hrow("23:50", PLANT, 30.0)]
    d = u.build_day("0b7f3c2e-aaaa-bbbb-cccc-000000000030", DAY, rows, GEOS)
    assert [t["km"] for t in d["trips"]] == [4.0, 6.0, 20.0] and d["km"] == 30.0
    assert u.day_km_row("v", DAY, 30.4) == {"vehicle_id": "v", "kind": "gps", "start_date": "2026-12-22", "end_date": "2026-12-22", "km": 30, "notes": "Universe อัตโนมัติ"}
    assert u.day_km_row("v", DAY, None) is None
    db = Db(universe_points=rows)
    for name in ("select", "select_all", "insert", "delete"):
        monkeypatch.setattr(supabase, name, getattr(db, name))
    monkeypatch.setattr(u, "_point_before", lambda vid, day: None)                                     # no total before the day: the day's own count
    assert u.roll_day("v30", DAY, GEOS)["km"] == 30
    assert db.inserts[-1][0] == "km_readings" and db.inserts[-1][1][0]["km"] == 30 and db.inserts[-1][1][0]["start_date"] == "2026-12-22"


# ------------------------------------------------------------------ the ignition, the speed and the fuel (24 Dec 2026)
def erow(hm, ll=PLANT, day_km=0.0, on=False, speed=0.0):
    """A stored point from Universe's history as it comes since 24 Dec 2026."""
    return {**hrow(hm, ll, day_km), "engine_on": on, "speed_kmh": speed}


def test_a_history_report_says_whether_the_engine_runs_how_fast_and_the_fuel():
    late = NOW + timedelta(hours=6)
    row24 = {**hist(0, odo=6.4), "gpsStatus": "realtime", "acc": "ON", "speed": 43.0, "fuel": 99.57}        # Universe's own example, 24 Dec 2026
    smp, = u.history_samples([row24], late)
    assert (smp["engine_on"], smp["speed_kmh"], smp["fuel"], smp["day_km"], smp["odometer_km"]) == (True, 43.0, 99.57, 6.4, None)
    assert [u._on_off(x) for x in ("ON", "off", " On ", True, False, None, "", "1", 0)] == [True, False, True, True, False, None, None, None, None]
    assert u._speed(-1) is None and u._speed(999) is None and u._speed("60") == 60.0 and u._speed(None) is None
    plain = u.sample_of(SNAP, NOW)                                                                         # the snapshot has none of them
    assert (plain["engine_on"], plain["speed_kmh"], plain["fuel"]) == (None, None, None)
    box = u.match_devices(DEVICES, VEHICLES)[0]
    row = u._history_row(box, smp, "x")
    assert (row["engine_on"], row["speed_kmh"], row["fuel"], row["day_km"]) == (True, 43.0, 99.57, 6.4) and "odometer_km" not in row
    assert u._point_row(box, plain, "x")["engine_on"] is None and u._point_row(box, plain, "x")["odometer_km"] > 12000
    assert set(u._point_row(box, plain, "x")) == set(row) | {"odometer_km"}
    note = u.history_note([row24, {**hist(60_000, odo=6.5), "acc": "OFF", "speed": 0, "fuel": 99.5}], [], late)
    assert note["t2"]["acc"] == {"ON": 1, "OFF": 1} and note["t2"]["speed_max"] == 43.0 and note["t2"]["fuel"] == [99.5, 99.57]


def test_the_report_where_the_engine_was_switched_is_always_kept():
    a = {**smp("06:00"), "engine_on": True}
    off = {**smp("06:01"), "engine_on": False}
    assert u.decide(a, a, {**smp("06:01"), "engine_on": True}) == []                                   # standing, engine as before: thinned
    assert u.decide(a, a, off) == [off]                                                                # switched off: kept, to the minute
    assert u.decide(a, a, {**smp("06:01"), "engine_on": None}) == []                                   # a report that does not say is not a change
    assert u.decide({**a, "engine_on": None}, a, off) == []
    keep, _, _ = u.thin([a, {**smp("06:01"), "engine_on": True}, {**smp("06:02"), "engine_on": False}, {**smp("06:03"), "engine_on": False}, {**smp("06:04"), "engine_on": True}])
    assert [k["at"].strftime("%H:%M") for k in keep] == ["06:00", "06:02", "06:04"]


def a_day_with_the_engine():
    """Out at 05:40; ten minutes at a shop with the engine left running for the first four; a red light on the way (engine on,
    standing a minute); 65 minutes far away, engine off; back at 08:40."""
    return [erow("00:01"), erow("05:39"), erow("05:39:30", on=True),
            erow("05:40", ROAD, 1.0, True, 62.0), erow("05:41", (14.62, 100.88), 2.0, True, 48.0),
            erow("05:42", SHOP, 4.0, True, 0.0), erow("05:46", SHOP, 4.0, False, 0.0), erow("05:51", SHOP, 4.0, False, 0.0), erow("05:51:30", SHOP, 4.0, True, 0.0),
            erow("05:52", ROAD, 5.0, True, 55.0), erow("05:53", (14.67, 100.83), 7.0, True, 0.0), erow("05:54", (14.6701, 100.83), 7.0, True, 0.0),
            erow("05:55", (14.69, 100.81), 9.0, True, 71.4),
            erow("05:56", FAR, 10.0, True, 0.0), erow("05:57", FAR, 10.0, False, 0.0), erow("06:59", FAR, 10.0, False, 0.0), erow("07:00", FAR, 10.0, True, 0.0),
            erow("07:01", ROAD, 18.0, True, 80.0), erow("08:40", PLANT, 30.0, True, 0.0), erow("08:41", PLANT, 30.0, False, 0.0), erow("23:50", PLANT, 30.0, False, 0.0)]


def test_a_day_with_the_ignition_knows_the_engine_at_each_stop_the_top_speed_and_the_idling():
    d = u.build_day("0b7f3c2e-aaaa-bbbb-cccc-000000000030", DAY, a_day_with_the_engine(), GEOS)
    assert d["engine"] is True and d["km"] == 30.0
    stops = [(s["start_ts"][11:16], s["end_ts"][11:16], s["engine_on_min"]) for s in d["stops"]]
    assert stops == [("00:01", "05:40", 0), ("05:42", "05:52", 4), ("05:56", "07:01", 2)]            # 05:42-05:46 running, and the last half minute; a minute each end
    trips = [(t["start_ts"][11:16], t["km"], t["max_speed"], t["idle_s"]) for t in d["trips"]]
    assert trips == [("05:40", 4.0, 62, 0), ("05:52", 6.0, 71, 120), ("07:01", 20.0, 80, 0)]          # the red light: two minutes standing, engine on
    view = g.day_view({"id": "v30", "vehicle_number": "30"}, DAY, d["trips"], d["track"][0], [], [], "universe", True, d["stops"])
    assert [(s["minutes"], s["engine_on_min"]) for s in view["stops"]] == [(10, 4), (65, 2)]
    assert u.knows_engine(d["stops"]) is True
    plain = u.build_day("v", DAY, a_day(), GEOS)                                                       # the collector's own points: nothing known
    assert plain["engine"] is False and all(s["engine_on_min"] is None for s in plain["stops"]) and u.knows_engine(plain["stops"]) is False
    assert all(t["max_speed"] is None and t["idle_s"] is None for t in plain["trips"]) and u.knows_engine([]) is None and u.knows_engine(None) is None


def test_a_point_without_an_ignition_takes_the_last_one_known_but_not_an_old_one():
    pts = u.clean_points([erow("06:00", on=True), row("06:05"), row("06:20"), erow("06:21", on=False), row("06:22")])
    assert [e["ignition"] for e in u.events_of(pts)] == [True, True, False, False, False]              # 06:20 is twenty minutes on: not assumed
    assert u.events_of(pts)[0]["speed"] == 0.0 and u.has_engine(pts) and not u.has_engine(u.clean_points([row("06:00")]))
