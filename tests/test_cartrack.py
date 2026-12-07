"""Cartrack GPS, step one: the connection check (owner, 29 Nov 2026)."""
import pytest

from app import cartrack


def test_vehicles_match_trucks_by_plate_whatever_the_spacing():
    body = {"data": [{"registration": "1ฒถ-8966", "odometer": 251000, "location": {"latitude": 14.5}},
                     {"registration": "84 4607", "odometer": 9},
                     {"registration": "ZZ 1", "odometer": 1}], "meta": {"total": 3}}
    vehicles = [{"plate_number": "1ฒถ 8966", "vehicle_number": "1", "branch": "สระบุรี", "active": True},
                {"plate_number": "84-4607", "vehicle_number": "31", "branch": "สระบุรี", "active": True},
                {"plate_number": "86-8971", "vehicle_number": "5", "branch": "แก่งคอย", "active": True}]
    got = cartrack.summarize(body, vehicles)
    assert (got["vehicles"], got["matched"], got["not_here_count"]) == (3, 2, 1) and got["matched_by_branch"] == {"สระบุรี": 2}
    assert [x["plate"] for x in got["not_here"]] == ["ZZ 1"] and [x["plate"] for x in got["no_gps"]] == ["86-8971"]
    assert "odometer" in got["fields"] and got["sample"]["registration"] == "1ฒถ-8966"
    assert cartrack.rows_of([{"registration": "a"}]) == [{"registration": "a"}]


def test_province_spacing_and_the_name_field_do_not_hide_a_truck_and_last_digits_are_only_a_guess():
    body = [{"registration": "1ฒถ-8966 สระบุรี"}, {"registration": "", "vehicle_name": "#31 สบ 84 - 4607"},
            {"registration": "2 ฒข 3727"}, {"registration": "1กข 8971"}, {"registration": "70-1234 กรุงเทพมหานคร"}]
    vehicles = [{"plate_number": "1ฒถ 8966", "vehicle_number": "1", "branch": "สระบุรี"},
                {"plate_number": "84-4607", "vehicle_number": "31", "branch": "สระบุรี"},
                {"plate_number": "2ฒข 3727", "vehicle_number": "49", "branch": "สระบุรี"},
                {"plate_number": "86-8971", "vehicle_number": "5", "branch": "แก่งคอย"}]
    got = cartrack.summarize(body, vehicles)
    assert sorted(m["truck"] for m in got["trucks"]) == ["1", "31", "49"]
    assert [x["truck"] for x in got["no_gps"]] == ["5"]
    first = got["not_here"][0]
    assert first["plate"] == "1กข 8971" and first["guess"]["truck"] == "5"
    assert "guess" not in got["not_here"][1]
    assert cartrack.core_plate("สบ 84-4607") == "844607" and cartrack.core_plate("2 ฒข 3727") == "2ฒข3727"


def test_a_green_plate_padded_with_a_zero_is_the_same_truck():
    got = cartrack.summarize([{"registration": "0857588"}, {"registration": "826356"}],
                             [{"plate_number": "85-7588", "vehicle_number": "1", "branch": "แก่งคอย"},
                              {"plate_number": "82-6356", "vehicle_number": "6", "branch": "แก่งคอย"}])
    assert (got["matched"], got["not_here_count"], got["no_gps_count"]) == (2, 0, 0)


def test_without_a_key_it_says_where_to_put_it(monkeypatch):
    monkeypatch.setattr(cartrack, "configured", lambda: False)
    with pytest.raises(cartrack.CartrackError) as e:
        cartrack._get("/vehicles/status")
    assert "CARTRACK_API_KEY" in str(e.value)


def test_km_driven_is_the_difference_between_two_nights_and_odd_jumps_are_left_out():
    prev = {"a": {"day": "2026-11-29", "odometer_m": 54_053_700}, "b": {"day": "2026-11-27", "odometer_m": 1_000_000},
            "c": {"day": "2026-11-29", "odometer_m": 9_000_000}, "d": {"day": "2026-11-29", "odometer_m": 100},
            "f": {"day": "2026-11-29", "odometer_m": 7}, "a2": {"day": "2026-11-29", "odometer_m": 9}}
    snaps = [{"vehicle_id": "a", "day": "2026-11-30", "odometer_m": 54_163_200},   # 109.5 km
             {"vehicle_id": "b", "day": "2026-11-30", "odometer_m": 1_300_000},    # 300 km over three days
             {"vehicle_id": "c", "day": "2026-11-30", "odometer_m": 100},          # went back: a box swapped
             {"vehicle_id": "d", "day": "2026-11-30", "odometer_m": 2_000_100},    # 2,000 km in a day: not driving
             {"vehicle_id": "e", "day": "2026-11-30", "odometer_m": 5},            # first night: nothing yet
             {"vehicle_id": "f", "day": "2026-11-30", "odometer_m": 7, "cartrack_ts": "2025-11-25 15:13:39+07"},  # dead box
             {"vehicle_id": "a2", "day": "2026-11-30", "odometer_m": 9, "cartrack_ts": "2026-11-28 17:17:01+07"}]  # parked Sunday
    rows, odd = cartrack.km_rows(prev, snaps)
    assert [(r["vehicle_id"], r["start_date"], r["end_date"], r["km"]) for r in rows] == [
        ("a", "2026-11-30", "2026-11-30", 110), ("b", "2026-11-28", "2026-11-30", 300), ("a2", "2026-11-30", "2026-11-30", 0)]
    assert all(r["kind"] == "gps" and r["notes"] == cartrack.KM_NOTE for r in rows)
    assert sorted(o["vehicle_id"] for o in odd) == ["c", "d", "f"]
    assert next(o for o in odd if o["vehicle_id"] == "f")["silent"] == "2025-11-25"


def test_the_nightly_reading_waits_for_half_past_eleven_and_runs_once_a_day():
    from datetime import datetime
    t = lambda h, m: datetime(2026, 11, 30, h, m, tzinfo=cartrack.THAI_TZ)
    assert not cartrack.nightly_due(t(23, 29), None)
    assert cartrack.nightly_due(t(23, 30), "2026-11-29")
    assert not cartrack.nightly_due(t(23, 45), "2026-11-30")


def test_a_chassis_number_is_never_read_as_a_plate():
    rows = [{"registration": "", "chassis_number": "MP1NMR85HHT103745", "vehicle_name": "x"}]
    pairs, _, _ = cartrack.match(rows, [{"id": 1, "plate_number": "10-3745", "vehicle_number": "9"}])
    assert pairs == []
    assert cartrack.odometer_m({"odometer": 54053700}) == 54053700 and cartrack.odometer_m({"odometer": None}) is None


def _snap(vid, day, km, h, seen=None):
    return {"vehicle_id": vid, "day": day, "odometer_m": int(km * 1000), "engine_s": int(h * 3600), "cartrack_ts": (seen or day) + "T15:00:00+00:00"}


def test_the_box_check_finds_a_stuck_count_a_still_clock_and_a_truck_standing_with_the_engine_on():
    from datetime import date
    days = ["2026-11-30", "2026-12-01", "2026-12-02", "2026-12-03"]
    rows = ([_snap("s37", d, 1000 + k, 100 + h) for d, k, h in zip(days, (0, 0, 0, 53.5), (0, 1.3, 5.3, 6.8))]         # 1-2 Dec: engine on, 0 km
            + [_snap("s5", d, 5000 + 150 * i, 50 + 11.5 * i) for i, d in enumerate(days)]                             # 13 km an engine hour, 11.5 h a day
            + [_snap("k1", d, 9000 + 250 * i, 20 + (7 * i if i < 3 else 14)) for i, d in enumerate(days)]               # 3 Dec: 250 km, clock still
            + [_snap("k7", d, 700, 30, seen="2025-11-25") for d in days])                                              # a dead box: not judged
    vehicles = {"s37": {"vehicle_number": "37", "branch": "สระบุรี"}, "s5": {"vehicle_number": "5", "branch": "สระบุรี"},
                "k1": {"vehicle_number": "1", "branch": "แก่งคอย"}, "k7": {"vehicle_number": "7", "branch": "แก่งคอย"}}
    out = {t["truck"]: t for t in cartrack.box_checks(rows, vehicles, date(2026, 12, 4))}
    assert [n["day"] for n in out["37"]["stuck"]] == ["2026-12-01", "2026-12-02"] and out["37"]["stuck"][1] == {"day": "2026-12-02", "km": 0.0, "engine_h": 4.0}
    assert out["5"]["idle"] and out["5"]["km_per_h"] == 13.0 and out["5"]["engine_h_day"] == 11.5 and not out["5"]["stuck"]
    assert [n["day"] for n in out["1"]["no_clock"]] == ["2026-12-03"] and not out["1"]["idle"]
    assert out["7"]["nights"] == 0 and out["7"]["silent"] == "2025-11-25" and not out["7"]["stuck"]
    assert {t["truck"] for t in cartrack.box_checks(rows, vehicles, date(2026, 12, 4))[:2]} == {"1", "37"}    # the ones to look at first


def test_a_day_much_longer_than_the_trucks_usual_is_flagged():
    from datetime import date, timedelta
    d0 = date(2026, 11, 20)
    kms = [150] * 14 + [0, 230, 160]                                       # a parked day is not part of "usual"; 230 vs 150 is long
    rows, odo = [], 1000.0
    for i, km in enumerate([0] + kms):
        odo += km
        rows.append(_snap("s5", (d0 + timedelta(days=i)).isoformat(), odo, 10 + i * 8))
    out = cartrack.box_checks(rows, {"s5": {"vehicle_number": "5", "branch": "สระบุรี"}}, date(2026, 12, 7))[0]
    assert out["usual_km"] == 150 and [(n["day"], n["km"], n["usual"]) for n in out["long"]] == [("2026-12-06", 230.0, 150)]


def test_usual_ignores_parked_days_and_uses_30_nights():
    from datetime import date, timedelta
    today = date(2026, 12, 7)

    def run(kms):
        rows, odo, d0 = [], 1000.0, today - timedelta(days=len(kms))
        for i, km in enumerate([0] + kms):
            odo += km
            rows.append(_snap("s5", (d0 + timedelta(days=i)).isoformat(), odo, 10 + i * 8))
        return cartrack.box_checks(rows, {"s5": {"vehicle_number": "5", "branch": "สระบุรี"}}, today)[0]
    out = run([0, 150] * 10 + [0, 0, 0, 0, 150, 230])         # more parked days than driving days: zeros would drag "usual" to 0
    assert out["usual_km"] == 150 and [n["km"] for n in out["long"]] == [230.0]
    out = run([150] * 20 + [200] * 6 + [230])                 # the last week alone would make 200 "usual"
    assert out["usual_km"] == 150 and [n["km"] for n in out["long"]] == [230.0]


def test_a_stuck_count_with_the_engine_running_is_not_written_as_0_km_and_a_silent_night_is_not_a_start():
    prev = {"v": {"day": "2026-12-01", "odometer_m": 5_000_000, "engine_s": 1_000_000}}
    snaps = [{"vehicle_id": "v", "day": "2026-12-02", "odometer_m": 5_000_000, "engine_s": 1_014_400, "cartrack_ts": "2026-12-02T10:00:00+00:00"}]
    rows, odd = cartrack.km_rows(prev, snaps)
    assert rows == [] and odd[0]["stuck_h"] == 4.0
    parked = [{**snaps[0], "engine_s": 1_000_300}]                                            # 5 minutes of engine: parked, a real 0
    assert cartrack.km_rows(prev, parked)[0][0]["km"] == 0
    assert cartrack._silent_on({"day": "2026-12-06", "cartrack_ts": "2026-11-16T22:39:38+00:00"})
    assert not cartrack._silent_on({"day": "2026-12-06", "cartrack_ts": "2026-12-05T22:39:38+00:00"})


def test_check_never_passes_on_driver_details():
    from app.cartrack import summarize
    row = {"registration": "814648", "event_ts": "2026-12-06 10:00:00+07", "speed": 0,
           "driver": {"first_name": "ก", "id_number": "1100700000001", "phone_number": "0810000000", "license_number": "L-99"}}
    out = str(summarize({"data": [row]}, [{"id": "v1", "vehicle_number": "37", "plate_number": "81-4648", "branch": "สระบุรี"}]))
    assert "1100700000001" not in out and "0810000000" not in out and "L-99" not in out and "registration" in out
