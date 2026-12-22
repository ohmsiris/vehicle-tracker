"""รอบเข้า CP (owner 17 Dec 2026): CP trips from the stored stops, the rounds, the queue slots, the invoice count, the settings."""
from datetime import date

import pytest
from fastapi.testclient import TestClient

from app import gps_cp as cp
from app import users

GATE = (14.5752, 100.9906)
DOCK = (14.5769, 100.9881)
SCALE = (14.5735, 100.9868)
PLANT = (14.6091, 101.0120)
TOWN = (14.6500, 101.1000)
KK_PLANT = "โรงน้ำแข็งสระบุรีวารีเทพ (สาขาแก่งคอย)"


def stop(day, a, b, at, geofence=None):
    return {"start_ts": f"{day}T{a}:00+07:00", "end_ts": f"{day}T{b}:00+07:00", "lat": at[0], "lng": at[1], "geofence": geofence}


def add(hm, n):
    m = max(0, min(1439, int(hm[:2]) * 60 + int(hm[3:]) + n))
    return f"{m // 60:02d}:{m % 60:02d}"


def visit(day, left, scale, gate_in, dock_a, dock_b, gate_out):
    """leave the plant at `left` (standing there the hour before), optional ตาชั่ง stop, gate check-in, unloading, gate check-out."""
    out = [stop(day, add(left, -60), left, PLANT, KK_PLANT)]
    if scale:
        out.append(stop(day, scale[0], scale[1], SCALE))
    out += [stop(day, gate_in, add(gate_in, 4), GATE), stop(day, dock_a, dock_b, DOCK), stop(day, gate_out, add(gate_out, 4), GATE)]
    return out


VEH = [{"id": "v5", "vehicle_number": "5", "plate_number": "86-8971", "branch": "แก่งคอย", "vehicle_class": "รถใหญ่", "active": True},
       {"id": "v3", "vehicle_number": "3", "plate_number": "87-2063", "branch": "แก่งคอย", "vehicle_class": "รถใหญ่", "active": True},
       {"id": "v2", "vehicle_number": "2", "plate_number": "86-3139", "branch": "แก่งคอย", "vehicle_class": "รถใหญ่", "active": True},
       {"id": "v4", "vehicle_number": "4", "plate_number": "87-4620", "branch": "แก่งคอย", "vehicle_class": "รถใหญ่", "active": True},
       {"id": "v1", "vehicle_number": "1", "plate_number": "85-7588", "branch": "แก่งคอย", "vehicle_class": "รถใหญ่", "active": True},
       {"id": "s2", "vehicle_number": "2", "plate_number": "1ฒถ 2087", "branch": "แก่งคอย", "vehicle_class": "รถเล็ก", "active": True}]


# ------------------------------------------------------------------ places and trips
def test_the_box_holds_the_gate_and_the_dock_but_not_the_weighing_stop():
    assert cp.in_box(*GATE, cp.CP_BOX) and cp.in_box(*DOCK, cp.CP_BOX) and cp.in_box(14.574811, 100.990074, cp.CP_BOX)
    assert not cp.in_box(*SCALE, cp.CP_BOX) and cp.in_box(*SCALE, cp.SCALE_BOX)
    assert not cp.in_box(None, 1, cp.CP_BOX) and not cp.in_box("x", "y", cp.CP_BOX)


def test_a_trip_is_gate_to_gate_with_the_plant_and_the_scale_before_it():
    d = "2026-12-15"
    stops = visit(d, "03:47", ("03:58", "04:01"), "04:03", "04:09", "06:13", "06:22") + [stop(d, "07:00", "07:10", TOWN)]
    [t] = cp.trips_of(stops)
    assert cp._iso(t["arrive"]) == "2026-12-15T04:03:00+07:00" and cp._iso(t["leave"]) == "2026-12-15T06:26:00+07:00"
    assert t["inside_min"] == 143 and t["dock_min"] == 124 and not t["open"]
    assert cp._iso(t["left_plant"]) == "2026-12-15T03:47:00+07:00"
    assert cp._iso(t["scale_at"]) == "2026-12-15T03:58:00+07:00" and t["scale_min"] == 3


def test_the_mornings_first_trip_leaves_the_plant_when_its_first_drive_starts():
    """the night's park at the plant is no stored stop: the Cartrack trip that started at the plant gives ออกจากโรงงาน (16/12 #5)."""
    d = "2026-12-16"
    stops = [stop(d, "05:06", "05:09", GATE), stop(d, "05:11", "07:10", DOCK), stop(d, "07:13", "07:16", GATE)]
    drives = [{"start_ts": "2026-12-15T21:05:23+07:00", "start_lat": PLANT[0], "start_lng": PLANT[1]},
              {"start_ts": "2026-12-16T04:43:30+07:00", "start_lat": PLANT[0], "start_lng": PLANT[1]},
              {"start_ts": "2026-12-16T04:50:00+07:00", "start_lat": TOWN[0], "start_lng": TOWN[1]}]
    [t] = cp.trips_of(stops, drives=drives)
    assert cp._iso(t["left_plant"]) == "2026-12-16T04:43:30+07:00"
    [t] = cp.trips_of(stops)
    assert t["left_plant"] is None


def test_stops_inside_far_apart_are_two_trips_and_a_missing_gate_stop_starts_at_the_dock():
    d = "2026-12-15"
    stops = [stop(d, "06:58", "07:44", DOCK), stop(d, "07:48", "07:52", GATE),        # no check-in stop: the trip starts at the dock
             stop(d, "08:02", "11:17", PLANT, KK_PLANT),
             stop(d, "11:35", "11:41", GATE), stop(d, "11:44", "13:06", DOCK), stop(d, "13:09", "13:14", GATE)]
    a, b = cp.trips_of(list(reversed(stops)))                                         # any order
    assert cp._iso(a["arrive"]).endswith("06:58:00+07:00") and a["left_plant"] is None
    assert cp._iso(b["arrive"]).endswith("11:35:00+07:00") and cp._iso(b["left_plant"]).endswith("11:17:00+07:00")


def test_a_trip_running_past_the_end_of_the_data_is_still_open_and_across_midnight_is_one():
    from datetime import datetime
    end = datetime.fromisoformat("2026-12-17T00:00:00+07:00")
    [t] = cp.trips_of([stop("2026-12-16", "20:37", "21:05", GATE), stop("2026-12-16", "21:07", "23:58", DOCK)], end)
    assert t["open"] and t["leave"] is None and t["inside_min"] is None
    [t] = cp.trips_of([stop("2026-12-08", "20:10", "20:13", GATE), stop("2026-12-08", "20:15", "23:59", DOCK),
                       stop("2026-12-09", "00:00", "00:17", DOCK), stop("2026-12-09", "00:19", "00:26", GATE)])
    assert t["inside_min"] == 256 and cp._iso(t["leave"]).startswith("2026-12-09T00:26")


def test_rounds_and_work_days():
    from datetime import datetime
    f = lambda s: cp.work_day_round(datetime.fromisoformat(s))
    assert f("2026-12-15T04:03:00+07:00") == (date(2026, 12, 15), "morning")
    assert f("2026-12-15T14:59:00+07:00") == (date(2026, 12, 15), "morning")
    assert f("2026-12-15T15:00:00+07:00") == (date(2026, 12, 15), "evening")
    assert f("2026-12-16T00:14:00+07:00") == (date(2026, 12, 15), "evening")
    assert f("2026-12-15T21:00:00+00:00") == (date(2026, 12, 16), "morning")          # 21:00 UTC = 04:00 Thai of the 16th
    assert cp.hm_min("04:30") == 270 and cp.hm_min("24:00") is None and cp.hm_min("x") is None


# ------------------------------------------------------------------ queue and expected trips
def test_the_queue_gives_each_trip_its_slot():
    q = cp.resolve_defaults(VEH)["queue"]
    assert [i["vehicle_id"] for i in q["morning"]] == ["v5", "v3", "v2", "v4"]                # the big #2 (86-3139), not the pickup
    assert [i["vehicle_id"] for i in q["evening"]] == ["v5", "v2", "v1", "v4"]
    assert cp.slot_for(q, 4, "v5", "morning", 1) == 270 and cp.slot_for(q, 4, "v5", "morning", 2) == 510
    assert cp.slot_for(q, 4, "v4", "morning", 2) == 690 and cp.slot_for(q, 4, "v4", "morning", 3) is None   # 15:30 is the evening
    assert cp.slot_for(q, 4, "v1", "evening", 1) == 1110 and cp.slot_for(q, 4, "v1", "evening", 2) is None
    assert cp.slot_for(q, 4, "v1", "morning", 1) is None and cp.slot_for(q, 4, "zz", "evening", 1) is None
    # a trip is judged against the truck's nearest queue time: a missed trip does not push the rest a cycle late
    assert cp.nearest_slot(q, 4, "v5", "morning", 842) == 750 and cp.nearest_slot(q, 4, "v5", "morning", 390) == 270
    assert cp.nearest_slot(q, 4, "v1", "evening", 1337) == 1110 and cp.nearest_slot(q, 4, "zz", "morning", 300) is None


def test_no_cp_on_sundays_and_no_evening_round_on_saturdays():
    e = cp.DEFAULTS["expected"]
    assert cp.expected_trips(date(2026, 12, 15), "morning", e) == 7 and cp.expected_trips(date(2026, 12, 15), "evening", e) == 4
    assert cp.expected_trips(date(2026, 12, 12), "evening", e) == 0 and cp.expected_trips(date(2026, 12, 12), "morning", e) == 7
    assert cp.expected_trips(date(2026, 12, 13), "morning", e) == 0


# ------------------------------------------------------------------ the report
def _report(tracks, invoices, start=date(2026, 12, 15), end=date(2026, 12, 15)):
    return cp.build(start, end, VEH, tracks, invoices, cp.resolve_defaults(VEH))


def test_the_report_orders_the_round_judges_the_slots_and_counts_the_invoices():
    d = "2026-12-15"
    v5 = visit(d, "03:47", None, "04:03", "04:09", "06:13", "06:22") + visit(d, "08:10", None, "08:41", "08:43", "11:54", "11:57")
    v2 = visit(d, "06:36", None, "06:58", "07:00", "07:44", "07:48") + visit(d, "17:14", None, "17:37", "17:42", "19:48", "19:49")
    tracks = [{"vehicle_id": "v5", "day": d, "n_raw": 600, "stops": v5}, {"vehicle_id": "v2", "day": d, "n_raw": 440, "stops": v2},
              {"vehicle_id": "v4", "day": d, "n_raw": 20, "stops": []}]
    invoices = [{"doc_date": d, "kg": k} for k in (12600, 12900, 13100, 6200, 12500)]
    r = _report(tracks, invoices)
    [day] = r["days"]
    m, e = day["rounds"]["morning"], day["rounds"]["evening"]
    assert [(t["vehicle_id"], t["order"], t["nth"]) for t in m["trips"]] == [("v5", 1, 1), ("v2", 2, 1), ("v5", 3, 2)]
    t1, t2, t3 = m["trips"]
    assert t1["slot"] == 270 and t1["late_min"] == -27 and not t1["is_late"]
    assert t2["slot"] == 390 and t2["late_min"] == 28 and t2["is_late"]
    assert t3["slot"] == 510 and t3["late_min"] == 11 and not t3["is_late"]
    assert m["first"]["vehicle_id"] == "v5" and m["first"]["left_ok"] and m["first"]["arrive_ok"]
    assert e["trips"][0]["slot"] == 1050 and e["first"]["arrive_ok"] is False   # #2 at 17:37: the round started an hour late
    assert m["expected"] == 7 and e["expected"] == 4
    assert day["seen"] == 4 and day["invoices"] == {"n": 5, "full": 4, "half": 1, "kg": 57300} and day["unseen"] == 1
    assert day["truck_state"] == {"v5": "drove", "v3": "nodata", "v2": "drove", "v4": "parked", "v1": "nodata"}
    assert r["summary"]["trips"] == 4 and r["summary"]["late"] == 1 and r["summary"]["first"]["morning"] == {"ok": 1, "n": 1}
    assert [t["vehicle_id"] for t in r["trucks"]][:4] == ["v5", "v3", "v2", "v4"]
    assert not [t for t in r["trucks"] if t["vehicle_id"] == "v3"][0]["has_gps"]


def test_more_trips_seen_than_invoiced_shows_as_a_negative_unseen_and_a_sunday_trip_is_flagged():
    d = "2026-12-13"
    tracks = [{"vehicle_id": "v5", "day": d, "n_raw": 300, "stops": visit(d, "17:44", None, "18:05", "18:07", "18:40", "18:44")}]
    r = _report(tracks, [], date(2026, 12, 13), date(2026, 12, 13))
    [day] = r["days"]
    assert day["sunday_trip"] and day["rounds"]["evening"]["expected"] == 0 and day["invoices"] is None and day["unseen"] is None
    d = "2026-12-15"
    tracks = [{"vehicle_id": "v5", "day": d, "n_raw": 600, "stops": visit(d, "03:47", None, "04:03", "04:09", "06:13", "06:22")}]
    r = _report(tracks, [])
    assert r["days"][0]["invoices"] is None
    r = _report(tracks, [{"doc_date": "2026-12-14", "kg": 13000}])
    assert r["days"][0]["unseen"] is None                          # an invoice of another day is not this day's


def test_a_long_stay_is_judged_against_the_trucks_own_usual():
    tracks = []
    for i, day in enumerate(range(1, 9)):
        d = f"2026-12-{day:02d}"
        dock_b = "08:00" if i < 7 else "10:30"                    # the 8th day: 2.5 hours longer
        tracks.append({"vehicle_id": "v5", "day": d, "n_raw": 500, "stops": visit(d, "03:47", None, "04:03", "04:09", dock_b, dock_b[:3] + "10")})
    r = _report(tracks, [], date(2026, 12, 1), date(2026, 12, 8))
    longs = [(x["day"], t["long"]) for x in r["days"] for t in x["rounds"]["morning"]["trips"]]
    assert ("2026-12-08", True) in longs and sum(1 for _, l in longs if l) == 1
    assert [x["day"] for x in r["days"]][0] == "2026-12-08"         # newest first


# ------------------------------------------------------------------ settings and months
def test_settings_are_checked():
    ok = cp.clean_settings({"queue": {"morning": [{"vehicle_id": "v5", "time": "4:30"}], "evening": []}, "morning_every_h": "4",
                            "expected": {"morning": 7, "evening": 4, "saturday_evening": 0}, "late_min": 20,
                            "leave_window": {"morning": ["03:30", "03:50"], "evening": ["15:30", "15:50"]}}, VEH)
    assert ok["queue"]["morning"] == [{"vehicle_id": "v5", "time": "04:30"}] and ok["morning_every_h"] == 4 and ok["late_min"] == 20
    for bad in ({"queue": {"morning": [{"vehicle_id": "nope", "time": "04:30"}]}}, {"queue": {"morning": [{"vehicle_id": "v5", "time": "25:00"}]}},
                {"morning_every_h": 0}, {"expected": {"morning": -1}}, {"late_min": "x"},
                {"leave_window": {"morning": ["03:50", "03:30"], "evening": ["15:30", "15:50"]}}):
        with pytest.raises(cp.CpError):
            cp.clean_settings(bad, VEH)


def test_the_company_month_runs_26th_to_25th():
    assert cp.company_month(date(2026, 12, 17)) == (date(2026, 11, 26), date(2026, 12, 25))
    assert cp.company_month(date(2026, 12, 26)) == (date(2026, 12, 26), date(2027, 1, 25))
    assert cp.company_month(date(2027, 1, 3)) == (date(2026, 12, 26), date(2027, 1, 25))


# ------------------------------------------------------------------ the endpoints
def test_the_cp_endpoints_are_the_owners_alone(monkeypatch):
    from app import main
    object.__setattr__(main.settings, "app_token", "secret")
    monkeypatch.setattr(main.supabase, "configured", lambda: True)
    asked = []
    monkeypatch.setattr(cp, "report", lambda start=None, end=None: asked.append((start, end)) or {"days": []})
    monkeypatch.setattr(cp, "save_settings", lambda body, who: {"saved": body})
    monkeypatch.setattr(cp, "settings_view", lambda: {"settings": {"late_min": 15}, "vehicles": []})
    everything = list(users.MENUS)
    monkeypatch.setattr(users, "session_user", lambda t: {"id": 1, "name": "บัญชี", "username": "acc1", "menus": everything} if t == "u_all" else None)
    c = TestClient(main.app)
    assert c.get("/api/gps/cp", headers={"X-App-Token": "u_all"}).status_code == 403
    assert c.get("/api/gps/cp").status_code == 403
    assert c.put("/api/gps/cp/settings", json={}, headers={"X-App-Token": "u_all"}).status_code == 403
    # ตั้งค่า > คิว CP แก่งคอย reads the queue table alone (22 Dec 2026): the owner's too
    assert c.get("/api/gps/cp/settings", headers={"X-App-Token": "u_all"}).status_code == 403
    assert c.get("/api/gps/cp/settings").status_code == 403
    assert c.get("/api/gps/cp/settings", headers={"X-App-Token": "secret"}).json() == {"settings": {"late_min": 15}, "vehicles": []}
    assert c.get("/api/gps/cp", headers={"X-App-Token": "secret"}).status_code == 200
    assert c.get("/api/gps/cp?start=2026-11-26&end=2026-12-10", headers={"X-App-Token": "secret"}).status_code == 200
    assert asked == [(None, None), (date(2026, 11, 26), date(2026, 12, 10))]
    assert c.get("/api/gps/cp?start=26/11/2026", headers={"X-App-Token": "secret"}).status_code == 422
    assert c.put("/api/gps/cp/settings", json={"late_min": 15}, headers={"X-App-Token": "secret"}).json() == {"saved": {"late_min": 15}}

    def boom(start=None, end=None):
        raise cp.CpError("เลือกได้ไม่เกิน 93 วัน")
    monkeypatch.setattr(cp, "report", boom)
    r = c.get("/api/gps/cp", headers={"X-App-Token": "secret"})
    assert r.status_code == 422 and "93" in r.json()["detail"]


def test_the_queue_table_alone_has_what_the_settings_page_needs(monkeypatch):
    """ตั้งค่า > คิว CP แก่งคอย (22 Dec 2026): the table and the trucks to choose from, as the report gives them, without the report."""
    vehicles = [{"id": "a", "vehicle_number": "7", "plate_number": "86-8971", "branch": "แก่งคอย", "vehicle_class": "รถใหญ่", "active": True},
                {"id": "b", "vehicle_number": "9", "plate_number": "70-0009", "branch": "แก่งคอย", "vehicle_class": "รถใหญ่", "active": False}]
    monkeypatch.setattr(cp, "_vehicles", lambda: vehicles)
    monkeypatch.setattr(cp, "_stored", lambda: {"late_min": 20})
    got = cp.settings_view()
    assert got["vehicles"] == [{"vehicle_id": "a", "number": "7", "plate": "86-8971", "branch": "แก่งคอย", "class": "รถใหญ่"}]      # the active ones
    assert got["settings"]["late_min"] == 20 and set(got["settings"]) == set(cp.DEFAULTS)
    assert got["settings"]["queue"]["morning"][0] == {"vehicle_id": "a", "time": "04:30"}                                   # the default queue, by plate
