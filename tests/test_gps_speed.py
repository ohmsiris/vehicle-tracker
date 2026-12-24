"""ความเร็ว · ติดเครื่อง (owner 24 Dec 2026): trips over the speed line and the idling, a truck a row, from the stored trips."""
import re
from datetime import date
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app import gps_speed as sp
from app import users

ROOT = Path(__file__).resolve().parent.parent
S = dict(sp.DEFAULTS)
VEH = [{"id": "a", "vehicle_number": "46", "plate_number": "1ฒฬ 4856", "branch": "สระบุรี", "vehicle_class": "รถเล็ก", "usage": "รถสาย", "main_driver_id": "d1"},
       {"id": "b", "vehicle_number": "8", "plate_number": "83-5687", "branch": "แก่งคอย", "vehicle_class": "รถใหญ่", "usage": "รถหน้าโรง", "main_driver_id": None},
       {"id": "u", "vehicle_number": "3", "plate_number": "1ฒฒ 2696", "branch": "สระบุรี", "vehicle_class": "รถเล็ก", "usage": "รถสาย", "main_driver_id": "d2"},
       {"id": "z", "vehicle_number": "99", "plate_number": "00-0000", "branch": "สระบุรี", "vehicle_class": "รถใหญ่", "usage": None, "main_driver_id": None}]
DRV = [{"id": "d1", "name": "เกรียงไกร เกษลา", "nickname": "เก่ง"}, {"id": "d2", "name": "อภิเชษฐ์ พรมท่อน", "nickname": None}]


def dayrow(vid, day, km=100.0, speeds=(), top=None, idle_h=1.0, run_h=5.0, known=True, universe=False):
    """A gps_speed_days row. known=False: a day without speed or ignition (GPS Universe before it sent them)."""
    return {"vehicle_id": vid, "day": day, "trips": 5, "km": km, "km_speed": km if known else 0, "speed_trips": 5 if known else 0,
            "top": (top if top is not None else (max(speeds) if speeds else 60)) if known else None, "speeds": list(speeds),
            "idle_s": int(idle_h * 3600) if known else 0, "run_s": int(run_h * 3600) if known else 0, "universe": universe}


def trip(vid, day, hm, speed, idle_min=0, km=30.0, mins=40, frm=None, to=None, geo_from=None):
    h, m = int(hm[:2]), int(hm[3:])
    end = h * 60 + m + mins
    return {"trip_id": f"{vid}-{day}-{hm}", "vehicle_id": vid, "day": day, "start_ts": f"{day}T{hm}:00+07:00",
            "end_ts": f"{day}T{end // 60 % 24:02d}:{end % 60:02d}:00+07:00", "km": km, "idle_s": idle_min * 60, "max_speed": speed,
            "start_place": frm or "ถนน สุวรรณศร, หนองสรวง, วิหารแดง, 18150, สระบุรี, ประเทศไทย", "end_place": to or "ตะกุด, สระบุรี, 18000, สระบุรี, ประเทศไทย",
            "start_geofence": geo_from, "end_geofence": None}


# ------------------------------------------------------------------ the small parts
def test_the_line_is_by_class_and_a_truck_that_is_not_small_is_big():
    assert sp.line_of("รถเล็ก", S) == 100 and sp.line_of("รถใหญ่", S) == 90 and sp.line_of(None, S) == 90
    assert sp.lph_of("รถเล็ก", S) == 0.8 and sp.lph_of("รถใหญ่", S) == 1.5


def test_the_twelve_months_end_with_the_last_days_month():
    assert sp.month_keys(date(2026, 12, 23)) == [f"2026-{m:02d}" for m in range(1, 13)]
    assert sp.month_keys(date(2027, 2, 3))[0] == "2026-03" and sp.month_keys(date(2027, 2, 3))[-1] == "2027-02"


def test_a_days_trips_over_the_line_are_counted_and_a_glitch_is_not():
    rows = [dayrow("a", "2026-12-01", speeds=[131, 112, 104, 99, 80], idle_h=2, run_h=8),
            dayrow("a", "2026-12-02", speeds=[295, 98], top=98),                      # 295: a GPS glitch
            dayrow("a", "2026-12-03", km=0.4, speeds=[])]                             # ignition cycles in the yard: not a driving day
    t = sp.tally(rows, 100, 10)
    assert (t["over"], t["over_more"], t["days_over"], t["days"], t["top"]) == (3, 2, 1, 2, 131)
    assert t["km"] == pytest.approx(200.4) and (t["idle_s"], t["run_s"]) == (4 * 3600, 18 * 3600)
    assert sp.tally(rows, 90, 10)["over"] == 5                                         # the same days against รถใหญ่'s line
    # a day without speed or ignition gives km only
    t = sp.tally([dayrow("u", "2026-12-05", known=False), dayrow("u", "2026-12-11", speeds=[93])], 100, 10)
    assert (t["days"], t["days_speed"], t["km"], t["km_speed"], t["first_speed"], t["run_s"]) == (2, 1, 200, 100, "2026-12-11", 5 * 3600)


def test_rate_and_share_are_none_without_a_base():
    assert sp.rate(127, 5318) == 23.9 and sp.rate(0, 100) == 0 and sp.rate(3, 0) is None
    assert sp.share(75 * 3600, 140.2 * 3600) == 53.5 and sp.share(0, 0) is None


def test_the_trend_is_the_last_three_months_against_the_three_before():
    assert sp.trend([None] * 6 + [2, 2, 2, 5, 5, 6], 1.0) == "up"
    assert sp.trend([6, 6, 5, 6, 6, 5, 6, 6, 6, 0.1, 0.2, 0], 1.0) == "down"
    assert sp.trend([5, 5, 5, 5, 5, 5, 5, 5, 5, 5, 5.5, 5], 1.0) is None              # about the same
    assert sp.trend([0, 0, 0, 0, 0, 0, 0, 0, 0, 0.2, 0.4, 0.6], 1.0) is None          # too small to call
    assert sp.trend([None] * 8 + [1, 2, 3, 9], 1.0) is None                           # fewer than 6 months known


def test_a_place_is_the_geofence_or_the_address_without_its_tail():
    t = trip("a", "2026-12-21", "15:20", 131)
    assert sp.place_name(t, "start") == "ถนน สุวรรณศร, หนองสรวง, วิหารแดง" and sp.place_name(t, "end") == "ตะกุด, สระบุรี"
    assert sp.place_name({**t, "start_geofence": "โรงน้ำแข็งสระบุรีวารีเทพ (สาขาเมืองสระบุรี)"}, "start").startswith("โรงน้ำแข็ง")
    assert sp.place_name({}, "start") == "-"
    assert sp.hm_text(306 * 60) == "5 ชม. 6 นาที" and sp.hm_text(45 * 60) == "45 นาที"


# ------------------------------------------------------------------ the board
def board():
    days = []
    for d in range(1, 11):                                                            # 01/12 - 10/12: the period
        day = f"2026-12-{d:02d}"
        days.append(dayrow("a", day, km=200, speeds=[120, 104, 95] if d != 3 else [131, 111, 70], idle_h=1, run_h=8))
        days.append(dayrow("b", day, km=100, speeds=[92] if d in (2, 4) else [85], idle_h=4, run_h=8))
        days.append(dayrow("u", day, km=150, speeds=[93] if d >= 6 else [], idle_h=2, run_h=6, known=d >= 6, universe=True))
    for d in range(21, 31):                                                           # 21/11 - 30/11: the period before
        days.append(dayrow("a", f"2026-11-{d:02d}", km=200, speeds=[101], idle_h=2, run_h=8))
    for m in range(3, 11):                                                            # earlier months, for the 12-month lines
        days.append(dayrow("a", f"2026-{m:02d}-15", km=1000, speeds=[105] * (m - 2), idle_h=20, run_h=100))
        days.append(dayrow("b", f"2026-{m:02d}-15", km=1000, speeds=[95] * 6, idle_h=40, run_h=100))
    days.append(dayrow("z", "2026-06-01"))                                            # drove months ago, not in the period: not on the board
    days.append(dayrow("gone", "2026-12-01"))                                         # a truck IceBox no longer has
    trips = [trip("a", "2026-12-03", "15:20", 131), trip("a", "2026-12-03", "07:05", 111), trip("a", "2026-12-01", "07:10", 120),
             trip("a", "2026-12-09", "05:40", 120), trip("a", "2026-12-01", "14:00", 104), trip("b", "2026-12-02", "06:30", 92),
             trip("b", "2026-12-04", "06:45", 95, idle_min=70, mins=200, km=13.2),
             trip("b", "2026-12-05", "12:59", 0, idle_min=306, mins=306, km=0.0, geo_from="โรงน้ำแข็งสระบุรีวารีเทพ (สาขาแก่งคอย)"),
             trip("a", "2026-12-06", "09:00", 194),                                   # a glitch: never listed
             trip("a", "2026-11-30", "09:00", 125),                                   # outside the period
             trip("u", "2026-12-07", "10:00", 93, idle_min=61, mins=300, km=120)]
    return sp.build(date(2026, 12, 1), date(2026, 12, 10), VEH, DRV, days, trips, S)


def test_a_truck_a_row_the_worst_first():
    r = board()
    assert [t["number"] for t in r["trucks"]] == ["46", "8", "3"]
    a, b, u = r["trucks"]
    assert (a["over"], a["over_more"], a["days_over"], a["days"], a["top"], a["km"], a["per_1000"]) == (20, 11, 10, 10, 131, 2000, 10.0)
    assert (a["idle_h"], a["idle_pct"], a["idle_per_day"], a["driver"], a["source"], a["line"]) == (10.0, 12.5, 1.0, "เก่ง", "cartrack", 100)
    assert (b["over"], b["days_over"], b["top"], b["idle_pct"], b["line"], b["driver"]) == (2, 2, 92, 50.0, 90, None)
    # GPS Universe: its first days carry no speed -- judged from the day they do, and the per-1,000-km is over those km only
    assert (u["source"], u["since"], u["days"], u["days_speed"], u["over"], u["per_1000"], u["top"], u["driver"]) == ("universe", "2026-12-06", 10, 5, 0, 0.0, 93, "อภิเชษฐ์ พรมท่อน")
    assert (u["idle_h"], u["idle_pct"]) == (10.0, 33.3)
    # the period before, for เทียบช่วงก่อน
    assert a["prev"] == {"over": 10, "per_1000": 5.0, "idle_pct": 25.0, "days": 10} and r["prev"]["start"] == "2026-11-21" and r["prev"]["end"] == "2026-11-30"


def test_the_headline_numbers():
    t = board()["totals"]
    assert (t["trucks"], t["over"], t["over_small"], t["over_big"], t["km"]) == (3, 22, 20, 2, 4500)
    assert t["per_1000"] == round(1000 * 22 / (2000 + 1000 + 750), 1)                  # km that carry a speed
    assert t["every_day"] == ["a"] and t["top"] == {"speed": 131, "vehicle_id": "a", "at": "2026-12-03T15:20:00+07:00"}
    assert (t["idle_h"], t["run_h"], t["idle_pct"]) == (60.0, 190.0, 31.6)
    assert t["litres"] == round(10 * 0.8 + 40 * 1.5 + 10 * 0.8) and t["baht"] == t["litres"] * 32.0


def test_the_twelve_month_lines_and_the_fleets_months():
    r = board()
    a = r["trucks"][0]
    assert a["months_over"][:2] == [None, None] and a["months_over"][2:10] == [float(n) for n in range(1, 9)]      # trips per 1,000 km
    assert a["months_over"][-1] == 10.0 and a["months_idle"][2] == 20.0 and a["months_idle"][-1] == 12.5
    assert a["trend_over"] == "up" and r["trucks"][1]["trend_over"] is None
    m = {x["month"]: x for x in r["months"]}
    assert list(m) == sp.month_keys(date(2026, 12, 10)) and m["2026-12"]["partial"] is True and m["2026-11"]["partial"] is False
    assert (m["2026-06"]["over"], m["2026-06"]["per_1000"], m["2026-06"]["idle_pct"]) == (10, 5.0, 30.0)
    assert m["2026-01"]["per_1000"] is None and m["2026-01"]["idle_pct"] is None


def test_the_fast_trips_by_hour_and_the_lists():
    r = board()
    assert r["hours"][15] == 1 and r["hours"][7] == 2 and r["hours"][5] == 1 and r["hours"][6] == 2 and sum(r["hours"]) == 7
    assert [(x["speed"], x["at"][:16]) for x in r["fastest"]][:4] == [(131, "2026-12-03T15:20"), (120, "2026-12-09T05:40"), (120, "2026-12-01T07:10"), (111, "2026-12-03T07:05")]
    assert r["fastest"][0]["from"] == "ถนน สุวรรณศร, หนองสรวง, วิหารแดง" and r["fastest"][0]["well_over"] is True
    assert all(x["speed"] <= 160 and x["day"] >= "2026-12-01" for x in r["fastest"])
    assert [(x["vehicle_id"], x["idle_min"], x["still"], x["trip_min"]) for x in r["idlers"]] == [("b", 306, True, 306), ("b", 70, False, 200), ("u", 61, False, 300)]


def test_what_to_look_at_is_facts_only_and_the_worst_first():
    w = board()["watch"]
    assert [(x["tag"], x["vehicle_id"], x["level"]) for x in w] == [("เร็วเกินทุกวัน", "a", "bad"), ("ติดเครื่อง รถไม่ขยับ", "b", "bad"), ("จอดติดเครื่องนาน", "b", "bad")]
    assert w[0]["title"] == "รถ 46 สระบุรี" and "ครบ 10 จาก 10 วัน" in w[0]["text"] and "เร็วสุด 131" in w[0]["text"] and "เพิ่มขึ้น" in w[0]["text"]
    assert "5 ชม. 6 นาที" in w[1]["text"] and "รถไม่ขยับ" in w[1]["text"] and "05/12" in w[1]["text"]
    assert w[2]["text"].startswith("50% ของเวลาเครื่องติด")


def test_a_truck_that_stopped_speeding_is_said_in_green_and_a_jump_in_red():
    days = []
    for m in range(1, 10):
        days.append(dayrow("b", f"2026-{m:02d}-15", km=1000, speeds=[95] * 6))        # 6 per 1,000 km for months
        days.append(dayrow("a", f"2026-{m:02d}-15", km=1000, speeds=[101]))           # 1 per 1,000 km
    for d in range(1, 13):
        days.append(dayrow("b", f"2026-12-{d:02d}", km=100, speeds=[80]))             # none in the period
        days.append(dayrow("a", f"2026-12-{d:02d}", km=100, speeds=[105] if d <= 10 else [90]))      # 10 of 12 days
    r = sp.build(date(2026, 12, 1), date(2026, 12, 12), VEH, DRV, days, [], S)
    w = {x["vehicle_id"]: x for x in r["watch"]}
    assert (w["b"]["level"], w["b"]["tag"]) == ("ok", "ดีขึ้น") and w["b"]["title"] == "รถ 8 แก่งคอย (รถใหญ่)" and "ไม่เร็วเกิน 90" in w["b"]["text"]
    a = next(t for t in r["trucks"] if t["vehicle_id"] == "a")
    assert (a["over"], a["days_over"], a["per_1000"]) == (10, 10, 8.3)
    assert (w["a"]["tag"], w["a"]["level"]) == ("เร็วเกินเพิ่มขึ้น", "bad") and "จากเดิมราว 1.0" in w["a"]["text"]     # 8.3 per 1,000 km against 1.0
    # the same days from a truck that always drove like that: often, not a jump
    steady = [dict(x, speeds=[101] * 9) if x["vehicle_id"] == "a" and x["day"] < "2026-12" else x for x in days]
    w2 = {x["vehicle_id"]: x for x in sp.build(date(2026, 12, 1), date(2026, 12, 12), VEH, DRV, steady, [], S)["watch"]}
    assert (w2["a"]["tag"], w2["a"]["level"]) == ("เร็วเกินบ่อย", "bad") and "ใน 10 จาก 12 วัน" in w2["a"]["text"]
    assert r["watch"][-1]["level"] == "ok"                                              # the good news last


def test_an_empty_period_is_an_empty_board():
    r = sp.build(date(2026, 12, 1), date(2026, 12, 10), VEH, DRV, [], [], S)
    assert r["trucks"] == [] and r["watch"] == [] and r["fastest"] == [] and sum(r["hours"]) == 0
    assert r["totals"]["over"] == 0 and r["totals"]["per_1000"] is None and r["totals"]["top"] is None and r["totals"]["idle_pct"] is None


# ------------------------------------------------------------------ settings
def test_settings_are_numbers_within_their_limits():
    assert sp.clean_settings({"line_small": "110", "line_big": 95.4, "fuel_price": "33.456", "nonsense": 1}) == {"line_small": 110, "line_big": 95, "fuel_price": 33.46}
    assert sp.clean_settings({}) == {}
    for bad in ({"line_small": 60}, {"line_big": 151}, {"line_small": "เร็ว"}, {"idle_red": 0}, {"lph_small": 0}, {"fuel_price": True},
                {"idle_amber": 40}, {"idle_red": 20}):                                 # the last two: amber above red
        with pytest.raises(sp.SpeedError):
            sp.clean_settings(bad)
    assert sp.clean_settings({"idle_amber": 40, "idle_red": 50}) == {"idle_amber": 40, "idle_red": 50}
    assert sp.clean_settings({"idle_amber": 40}, {**S, "idle_red": 60}) == {"idle_amber": 40}        # judged against what is saved


def test_saved_settings_lie_over_the_defaults(monkeypatch):
    monkeypatch.setattr(sp, "_stored", lambda: {"line_small": 110, "old_key": 5, "idle_red": "x"})
    got = sp.settings_view()
    assert got["settings"] == {**sp.DEFAULTS, "line_small": 110} and got["defaults"] == sp.DEFAULTS
    saved = []
    monkeypatch.setattr(sp.supabase, "insert", lambda table, rows, on_conflict=None: saved.append((table, rows, on_conflict)))
    sp.save_settings({"line_big": "85"}, "เจ้าของ")
    assert saved == [("gps_speed_settings", [{"key": "line_big", "value": 85, "updated_by": "เจ้าของ"}], "key")]
    sp.save_settings({}, "เจ้าของ")
    assert len(saved) == 1


# ------------------------------------------------------------------ the report
def test_the_report_reads_a_year_of_days_and_the_periods_fast_and_idling_trips(monkeypatch):
    asked = []

    def select_all(table, params, page=1000):
        asked.append((table, params))
        return []
    monkeypatch.setattr(sp.supabase, "select_all", select_all)
    monkeypatch.setattr(sp, "_stored", lambda: {})
    r = sp.report(today=date(2026, 12, 24))
    assert (r["start"], r["end"], r["data_to"], r["days"]) == ("2026-11-24", "2026-12-23", "2026-12-23", 30)
    q = dict(asked)
    assert q["gps_speed_days"]["day"] == "gte.2026-01-01" and q["gps_speed_days"]["and"] == "(day.lte.2026-12-23)"
    assert q["cartrack_trips"]["day"] == "gte.2026-11-24" and q["cartrack_trips"]["or"] == "(max_speed.gte.90,idle_s.gte.3600)"
    # a period that ends today or later: the data ends yesterday, the period as asked
    r = sp.report(date(2026, 12, 20), date(2026, 12, 31), today=date(2026, 12, 24))
    assert (r["start"], r["end"], r["data_to"], r["days"]) == ("2026-12-20", "2026-12-31", "2026-12-23", 4)
    # the days before the 12 months when the period before reaches further back
    asked.clear()
    sp.report(date(2026, 1, 10), date(2026, 3, 10), today=date(2026, 12, 24))
    assert dict(asked)["gps_speed_days"]["day"] == "gte.2025-04-01"
    # one branch alone: its trucks, and the branches there are to choose from
    rows = {"vehicles": VEH, "drivers": DRV, "cartrack_trips": [],
            "gps_speed_days": [dayrow("a", "2026-12-20", speeds=[120]), dayrow("b", "2026-12-20", speeds=[95])]}
    monkeypatch.setattr(sp.supabase, "select_all", lambda table, params, page=1000: rows[table])
    r = sp.report(today=date(2026, 12, 24), branch="แก่งคอย")
    assert [t["number"] for t in r["trucks"]] == ["8"] and r["branches"] == ["สระบุรี", "แก่งคอย"] and r["branch"] == "แก่งคอย" and r["totals"]["over"] == 1
    assert [t["number"] for t in sp.report(today=date(2026, 12, 24))["trucks"]] == ["46", "8"]
    monkeypatch.setattr(sp.supabase, "select_all", select_all)
    asked.clear()
    r = sp.report(date(2026, 12, 25), date(2026, 12, 30), today=date(2026, 12, 24))    # nothing stored yet
    assert r["trucks"] == [] and r["data_to"] is None and asked == []
    with pytest.raises(sp.SpeedError):
        sp.report(date(2026, 1, 1), date(2026, 12, 1), today=date(2026, 12, 24))


# ------------------------------------------------------------------ the two suppliers cut a day differently
def test_a_universe_stop_with_the_engine_left_on_is_listed_like_a_cartrack_trip():
    tracks = [{"vehicle_id": "u", "day": "2026-12-07", "stops": [
        {"start_ts": "2026-12-07T09:00:00+07:00", "end_ts": "2026-12-07T11:30:00+07:00", "place": "ตลาด, แก่งคอย, สระบุรี", "geofence": None, "engine_on_min": 130},
        {"start_ts": "2026-12-07T12:00:00+07:00", "end_ts": "2026-12-07T12:20:00+07:00", "place": "ร้าน", "geofence": None, "engine_on_min": 20},
        {"start_ts": "2026-12-07T13:00:00+07:00", "end_ts": "2026-12-07T15:00:00+07:00", "place": "ร้าน", "geofence": "โรงน้ำแข็ง", "engine_on_min": None},
        {"start_ts": None, "end_ts": None, "engine_on_min": 500}]},
        {"vehicle_id": "u", "day": "2026-12-08", "stops": None}]
    rows = sp.stop_rows(tracks)
    assert [(r["vehicle_id"], r["day"], r["km"], r["idle_s"], r["max_speed"], r["start_place"]) for r in rows] == [
        ("u", "2026-12-07", 0, 7800, None, "ตลาด, แก่งคอย, สระบุรี")]


def test_universe_idling_counts_every_stop_so_it_is_marked_and_never_coloured():
    days = []
    for d in range(1, 11):
        day = f"2026-12-{d:02d}"
        days.append({**dayrow("u", day, km=150, idle_h=4, run_h=8, universe=True), "stop_idle_s": 3 * 3600})   # 50% of engine time
        days.append(dayrow("b", day, km=100, idle_h=4, run_h=8))                                               # the same share, Cartrack
    trips = sp.stop_rows([{"vehicle_id": "u", "day": "2026-12-07", "stops": [
        {"start_ts": "2026-12-07T09:00:00+07:00", "end_ts": "2026-12-07T11:30:00+07:00", "place": "ตลาด", "geofence": None, "engine_on_min": 130}]}])
    r = sp.build(date(2026, 12, 1), date(2026, 12, 10), VEH, DRV, days, trips, S)
    by = {t["number"]: t for t in r["trucks"]}
    assert by["3"]["idle_wide"] is True and by["8"]["idle_wide"] is False and by["3"]["idle_pct"] == by["8"]["idle_pct"] == 50.0
    tags = [(w["tag"], w["vehicle_id"]) for w in r["watch"]]
    assert ("จอดติดเครื่องนาน", "b") in tags and ("จอดติดเครื่องนาน", "u") not in tags      # the levels are for Cartrack's measure
    assert ("ติดเครื่อง รถไม่ขยับ", "u") in tags                                            # two hours at one spot is the same fact for both
    assert [(i["vehicle_id"], i["idle_min"], i["still"], i["from"]) for i in r["idlers"]] == [("u", 130, True, "ตลาด")]


def test_the_report_reads_the_stops_of_universe_trucks_only(monkeypatch):
    asked = []
    rows = {"vehicles": VEH, "drivers": DRV, "cartrack_trips": [],
            "gps_speed_days": [{**dayrow("u", "2026-12-20", universe=True), "stop_idle_s": 7200}, dayrow("a", "2026-12-20"),
                               {**dayrow("z", "2026-06-01", universe=True), "stop_idle_s": 60}],          # before the period: not asked
            "cartrack_tracks": [{"vehicle_id": "u", "day": "2026-12-20", "stops": [
                {"start_ts": "2026-12-20T09:00:00+07:00", "end_ts": "2026-12-20T10:10:00+07:00", "place": "ตลาด", "geofence": None, "engine_on_min": 65}]}]}

    def select_all(table, params, page=1000):
        asked.append((table, params))
        return rows[table]
    monkeypatch.setattr(sp.supabase, "select_all", select_all)
    monkeypatch.setattr(sp, "_stored", lambda: {})
    r = sp.report(today=date(2026, 12, 24))
    q = dict(asked)["cartrack_tracks"]
    assert q["vehicle_id"] == "in.(u)" and q["day"] == "gte.2026-11-24" and q["and"] == "(day.lte.2026-12-23)"
    assert [(i["vehicle_id"], i["idle_min"]) for i in r["idlers"]] == [("u", 65)]
    asked.clear()
    rows["gps_speed_days"] = [dayrow("a", "2026-12-20")]
    sp.report(today=date(2026, 12, 24))
    assert "cartrack_tracks" not in dict(asked)                                              # a Cartrack fleet: the stops are not read


def test_a_database_without_the_view_says_so(monkeypatch):
    def boom(table, params, page=1000):
        if table == "gps_speed_days":
            raise sp.supabase.SupabaseError("select gps_speed_days failed: 404 relation does not exist")
        return []
    monkeypatch.setattr(sp.supabase, "select_all", boom)
    monkeypatch.setattr(sp, "_stored", lambda: {})
    with pytest.raises(sp.SpeedError, match="schema_v141"):
        sp.report(today=date(2026, 12, 24))


def test_the_speed_endpoints_are_the_owners_alone(monkeypatch):
    from app import main
    object.__setattr__(main.settings, "app_token", "secret")
    monkeypatch.setattr(main.supabase, "configured", lambda: True)
    asked = []
    monkeypatch.setattr(sp, "report", lambda start=None, end=None, branch="": asked.append((start, end, branch)) or {"trucks": []})
    monkeypatch.setattr(sp, "save_settings", lambda body, who: {"saved": body, "who": who})
    monkeypatch.setattr(sp, "settings_view", lambda: {"settings": dict(sp.DEFAULTS)})
    everything = list(users.MENUS)
    monkeypatch.setattr(users, "session_user", lambda t: {"id": 1, "name": "บัญชี", "username": "acc1", "menus": everything} if t == "u_all" else None)
    c = TestClient(main.app)
    for path in ("/api/gps/speed", "/api/gps/speed/settings"):
        assert c.get(path, headers={"X-App-Token": "u_all"}).status_code == 403 and c.get(path).status_code == 403
        assert not users.allowed(everything, path)
    assert c.put("/api/gps/speed/settings", json={}, headers={"X-App-Token": "u_all"}).status_code == 403
    assert c.get("/api/gps/speed", headers={"X-App-Token": "secret"}).status_code == 200
    assert c.get("/api/gps/speed?start=2026-11-24&end=2026-12-23&branch=แก่งคอย", headers={"X-App-Token": "secret"}).status_code == 200
    assert asked == [(None, None, ""), (date(2026, 11, 24), date(2026, 12, 23), "แก่งคอย")]
    assert c.get("/api/gps/speed?start=24/11/2026", headers={"X-App-Token": "secret"}).status_code == 422
    assert c.put("/api/gps/speed/settings", json={"line_small": 110}, headers={"X-App-Token": "secret"}).json()["saved"] == {"line_small": 110}

    def boom(start=None, end=None, branch=""):
        raise sp.SpeedError("เลือกได้ไม่เกิน 93 วัน")
    monkeypatch.setattr(sp, "report", boom)
    r = c.get("/api/gps/speed", headers={"X-App-Token": "secret"})
    assert r.status_code == 422 and "93" in r.json()["detail"]


# ------------------------------------------------------------------ the database and the page
def test_the_view_reads_as_the_caller_and_the_settings_table_is_locked():
    sql = (ROOT / "schema_v141.sql").read_text(encoding="utf-8")
    assert "create or replace view gps_speed_days with (security_invoker = true)" in sql
    assert "revoke all on gps_speed_days from anon, authenticated" in sql
    assert "engine_on_min" in sql and "stop_idle_s" in sql and "where d.universe" in sql       # Universe: the stops' engine time is idling too
    assert "alter table gps_speed_settings enable row level security" in sql
    assert f"max_speed between {sp.VIEW_MIN_KMH} and {sp.MAX_REAL_KMH}" in sql and f"max_speed <= {sp.MAX_REAL_KMH}" in sql
    assert sp._LIMITS["line_small"][0] == sp._LIMITS["line_big"][0] == sp.VIEW_MIN_KMH    # a line under what the view keeps would miss trips


def test_the_tab_is_on_the_gps_page_and_its_settings_in_the_settings_page():
    html = (ROOT / "static" / "index.html").read_text(encoding="utf-8")
    gps = (ROOT / "static" / "gps.js").read_text(encoding="utf-8")
    js = (ROOT / "static" / "gpspeed.js").read_text(encoding="utf-8")
    view = html[html.index('<section id="gpsView"'):html.index("</section>", html.index('<section id="gpsView"'))]
    assert 'id="gpTabSpeed"' in view and ">ความเร็ว · ติดเครื่อง<" in view
    assert html.index('src="/static/gps.js') < html.index('src="/static/gpspeed.js')
    assert '["gpTabSpeed", "speed"]' in gps and 'm[1] === "speed"' in gps and "gvOpen(" in gps
    assert "/api/gps/speed?start=" in js and 'href: "#settings/speed"' in js
    assert 'id="stSec_speed"' in html and 'key: "speed", group: "รถ"' in (ROOT / "static" / "settings.js").read_text(encoding="utf-8")
    assert not re.search(r"[\U0001F300-\U0001FAFF\u2600-\u27BF]", js)                   # no emojis on the page
