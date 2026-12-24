from datetime import date, timedelta

import pytest

from app import service_plan as sp

TODAY = date(2026, 10, 22)
VID = "11111111-1111-1111-1111-111111111111"
TRUCK = {"id": VID, "odometer_broken": True}            # the old time rule: the chart and counting tests below are about rounds, not km-first
KM_TRUCK = {"id": VID}
GROUPS = sp.merge_groups(None)
S2, S3, B5, B6, KK1 = (GROUPS[c] for c in ("S2", "S3", "B5", "B6", "KK1"))


def item(key="engine_oil", km=10_000, months=2.0):
    return {"key": key, "label": sp.item_label(key), "group": "x", "interval_km": km, "interval_months": months}


def rec(key, when, odo=None, source="manual"):
    return {"item_key": key, "done_date": when, "odometer_km": odo, "source": source}


# ------------------------------------------------------------ the plan
def test_the_dealership_km_for_small_and_big():
    small, big = sp.DEFAULT_KM[sp.SMALL], sp.DEFAULT_KM[sp.BIG]
    assert (small["engine_oil"], big["engine_oil"]) == (10_000, 20_000)
    assert (small["engine_filter"], big["engine_filter"]) == (10_000, 20_000)
    assert (small["fuel_filter"], big["fuel_filter"]) == (40_000, 20_000)
    assert (small["air_filter"], big["air_filter"]) == (40_000, 80_000)
    assert (small["wheel_grease"], big["wheel_grease"]) == (30_000, 20_000)
    assert big["wheel_hub_grease"] == 60_000 and "wheel_hub_grease" not in small        # big trucks only (owner, 24 Nov 2026)
    for key in ("gearbox_oil", "diff_oil", "power_steering", "coolant"):
        assert small[key] == 40_000 and big[key] == 40_000
    # brake and clutch: one job on the small trucks, two on the big ones (owner, 11 Dec 2026)
    assert small["brake_clutch_fluid"] == 40_000 and "brake_fluid" not in small and "clutch_fluid" not in small
    assert big["brake_fluid"] == 40_000 and big["clutch_fluid"] == 40_000 and big["brake_clutch_fluid"] == 40_000   # the last: the NLR only
    assert small["valve_adjust"] == 100_000 and big["valve_adjust"] == 80_000      # small: only the Isuzu 2.5 gets it (ONLY_FOR)
    assert small["injector_washers"] == 100_000 and "injector_washers" not in big
    assert "valve_cover_seal" not in big and "valve_cover_seal" not in small        # done with the valve adjustment (owner, 13 Nov 2026)


def test_every_default_item_exists():
    for table in sp.DEFAULT_KM.values():
        for key, km in table.items():
            assert key in sp.ITEMS and km > 0


def test_group_months_and_implied_km_per_day():
    assert sp.group_months(S2) == 2 and sp.group_months(B6) == 6
    assert sp.group_km_per_day(S2) == pytest.approx(164.5, abs=0.5)         # 10,000 km in 2 months
    assert sp.group_months(KK1) == 2.7                                       # 20,000 / (242.3 x 30.4)
    assert sp.group_km_per_day(KK1) == pytest.approx(243.7, abs=1)


def test_the_owners_conversion_table():
    """2 months = 10k  ->  20k = 4, 30k = 6, 40k = 8, 100k = 20 months; 5 months = 20k -> 40k = 10, 80k = 20."""
    s2 = {i["key"]: i["interval_months"] for i in sp.effective_plan(S2)}
    assert (s2["engine_oil"], s2["wheel_grease"], s2["coolant"], s2["injector_washers"]) == (2, 6, 8, 20)
    s3 = {i["key"]: i["interval_months"] for i in sp.effective_plan(S3)}
    assert (s3["engine_oil"], s3["wheel_grease"], s3["coolant"], s3["injector_washers"]) == (3, 9, 12, 30)
    b5 = {i["key"]: i["interval_months"] for i in sp.effective_plan(B5)}
    assert (b5["engine_oil"], b5["gearbox_oil"], b5["wheel_grease"], b5["air_filter"]) == (5, 10, 5, 20)
    b6 = {i["key"]: i["interval_months"] for i in sp.effective_plan(B6)}
    assert (b6["engine_oil"], b6["gearbox_oil"], b6["wheel_grease"], b6["air_filter"]) == (6, 12, 6, 24)


def test_effective_plan_uses_the_rule_set_of_the_group():
    assert "injector_washers" in {i["key"] for i in sp.effective_plan(S2)}
    assert "injector_washers" not in {i["key"] for i in sp.effective_plan(B5)}
    assert "valve_adjust" not in {i["key"] for i in sp.effective_plan(S2)} and "valve_adjust" in {i["key"] for i in sp.effective_plan(B5)}      # (S2: not without a truck)


def test_saved_km_changes_apply_to_that_rule_set_only():
    over = [{"vehicle_class": sp.BIG, "item_key": "engine_oil", "interval_km": 15_000, "interval_months": None}]
    big = {i["key"]: i for i in sp.effective_plan(B6, over)}
    small = {i["key"]: i for i in sp.effective_plan(S2, over)}
    assert big["engine_oil"]["interval_km"] == 15_000 and big["engine_oil"]["interval_months"] == 4.5 and big["engine_oil"]["customised"]
    assert small["engine_oil"]["interval_km"] == 10_000 and not small["engine_oil"]["customised"]


def test_no_group_means_no_plan():
    assert sp.effective_plan(None) == []


def test_saved_group_rows_win_over_the_defaults():
    merged = sp.merge_groups([{"code": "S2", "months_per_step": 3}])
    assert sp.group_months(merged["S2"]) == 3 and merged["S2"]["step_km"] == 10_000
    assert sp.group_months(merged["S3"]) == 3 and "KK1" in merged


# ------------------------------------------------------- reading bill lines
@pytest.mark.parametrize("text,key", [
    ("น้ำมันเครื่อง", "engine_oil"), ("ถ่ายน้ำมันเครื่อง", "engine_oil"), ("น้ำมันเครื่อง 15W-40", "engine_oil"),
    ("กรองเครื่อง", "engine_filter"), ("กรองน้ำมันเครื่อง", "engine_filter"), ("ไส้กรองเครื่อง", "engine_filter"),
    ("กรองโซล่า", "fuel_filter"), ("กรองดักน้ำ", "fuel_filter"), ("กรองอากาศ", "air_filter"),
    ("น้ำมันเกียร์", "gearbox_oil"), ("น้ำมันเฟืองท้าย", "diff_oil"),
    ("น้ำมันเบรคใหญ่", "brake_clutch_fluid"), ("น้ำมันเบรค + คลัช", "brake_clutch_fluid"), ("น้ำมันคลัช", "brake_clutch_fluid"),
    ("น้ำมันพาวเวอร์", "power_steering"), ("น้ำมันเพาเวอร์", "power_steering"),
    ("น้ำยาหล่อเย็นหม้อน้ำ", "coolant"), ("น้ำยาหม้อน้ำ", "coolant"), ("น้ำยาหล่อเย็น(สูตรผสมน้ำพร้อมใช้) 5 ลิตร(ตรีเพชร)(ใหม่)-BP", "coolant"),
    ("จาระบีล้อ", "wheel_grease"), ("ตั้งวาล์ว", "valve_adjust"), 
    ("แหวนรองหัวฉีด", "injector_washers"),
])
def test_bill_lines_that_are_a_service(text, key):
    assert sp.classify_line(text) == key


@pytest.mark.parametrize("text", [
    "น้ำมันเครื่อง (เติม)",                            # a top-up
    "สกรูแรงดันน้ำมันเครื่องข้างเสื้อสูบ", "เข็มขัดรัดท่อยางน้ำมันพาวเวอร์", "เหล็กยึดท่อกรองอากาศ",   # parts, not the service
    "น้ำมันล้าง", "หัวอัดจาระบี", "เปลี่ยนหม้อน้ำ", "ลูกยางหม้อน้ำ(อีซูซุ)(ใหม่)-BP", "ค่าแรงเปลี่ยนถ่าย", "", None,
])
def test_bill_lines_that_are_not(text):
    assert sp.classify_line(text) is None


def test_bill_hits_one_per_truck_item_and_day():
    events = [{"id": "e1", "vehicle_id": VID, "event_date": "2026-10-22", "mileage": 54000,
               "bill_line_items": [{"description": "กรองเครื่อง"}, {"description": "กรองเครื่อง"}, {"description": "น้ำมันเครื่อง"}, {"description": "ค่าแรง"}]}]
    hits = sp.bill_hits(events)
    assert sorted(h["item_key"] for h in hits) == ["engine_filter", "engine_oil"]
    assert all(h["source"] == "bill" and h["odometer_km"] == 54000 and h["done_date"] == "2026-10-22" for h in hits)


# ------------------------------------------------------------ the maths
def test_add_months_clamps_to_the_end_of_the_month():
    assert sp.add_months(date(2026, 8, 31), 6) == date(2027, 2, 28)
    assert sp.add_months(date(2026, 10, 22), 6) == date(2027, 4, 22)


def test_fractional_months_become_days():
    assert sp.add_months_f(date(2026, 10, 22), 2) == date(2026, 12, 22)
    assert sp.add_months_f(date(2026, 10, 1), 2.7) == date(2026, 12, 22)        # 2 months and 21 days


def test_km_per_day_falls_back_to_what_the_group_assumes():
    e = sp.estimate_km_per_day([], TODAY, 164.5)
    assert e["source"] == "default" and e["value"] == 164.5
    assert sp.estimate_km_per_day([], TODAY, None)["value"] is None


def test_km_per_day_from_gps_periods():
    readings = [{"kind": "gps", "start_date": "2026-10-01", "end_date": "2026-10-22", "km": 3949}]    # 22 days
    e = sp.estimate_km_per_day(readings, TODAY, 100)
    assert e["source"] == "gps" and e["value"] == pytest.approx(179.5, abs=0.1)


def test_old_gps_periods_are_ignored():
    readings = [{"kind": "gps", "start_date": "2025-01-01", "end_date": "2025-01-31", "km": 9000}]
    assert sp.estimate_km_per_day(readings, TODAY, 70)["source"] == "default"


def test_odometer_wins_when_the_readings_are_far_enough_apart():
    readings = [{"kind": "odometer", "end_date": "2026-08-22", "km": 50_000}, {"kind": "odometer", "end_date": "2026-10-22", "km": 56_100},
                {"kind": "gps", "start_date": "2026-10-01", "end_date": "2026-10-22", "km": 4400}]
    e = sp.estimate_km_per_day(readings, TODAY, 100)
    assert e["source"] == "odometer" and e["value"] == pytest.approx(100.0)


def test_close_odometer_readings_do_not_beat_gps():
    readings = [{"kind": "odometer", "end_date": "2026-10-15", "km": 50_000}, {"kind": "odometer", "end_date": "2026-10-22", "km": 50_700},
                {"kind": "gps", "start_date": "2026-10-01", "end_date": "2026-10-22", "km": 2200}]
    assert sp.estimate_km_per_day(readings, TODAY, 100)["source"] == "gps"


def test_last_done_takes_the_newest_and_prefers_a_typed_record_on_a_tie():
    rows = [rec("engine_oil", "2026-06-01"), rec("engine_oil", "2026-09-01", source="bill"), rec("engine_oil", "2026-09-01", odo=5, source="manual"),
            rec("gearbox_oil", "2026-10-01")]
    d = sp.last_done("engine_oil", rows)
    assert d["date"] == date(2026, 9, 1) and d["source"] == "manual" and d["odometer_km"] == 5
    assert sp.last_done("diff_oil", rows) is None


def test_last_done_borrows_the_odometer_of_a_bill_on_the_same_day():
    # truck 4: "บันทึกว่าทำแล้ว" ticked without km on 11 Aug, and the shop's bill of that day says 622,380
    rows = [rec("engine_oil", "2026-08-11", source="manual"), rec("engine_oil", "2026-08-11", odo=622_380, source="bill")]
    d = sp.last_done("engine_oil", rows)
    assert d["source"] == "manual" and d["odometer_km"] == 622_380


def test_bill_hits_keep_the_km_when_a_tick_and_a_bill_share_a_day():
    events = [{"id": "e1", "vehicle_id": "v", "event_date": "2026-08-11", "mileage": None, "source": "manual", "bill_line_items": [{"description": "ถ่ายน้ำมันเครื่อง"}]},
              {"id": "e2", "vehicle_id": "v", "event_date": "2026-08-11", "mileage": 622_380, "source": "bill", "bill_line_items": [{"description": "ถ่ายน้ำมันเครื่อง"}]}]
    hits = [h for h in sp.bill_hits(events) if h["item_key"] == "engine_oil"]
    assert len(hits) == 1 and hits[0]["odometer_km"] == 622_380


def test_injector_washers_in_the_dealers_note_count():
    line = "เปลี่ยน หรือ ถอด-ใส่หัวฉีดน้ำมันเชื้อเพลิง (ดีเซล)1 หัว; 4J** **เปลี่ยนแหวนรองหัวฉีดทั้งหมด**"
    assert sp.classify_line(line) == "injector_washers"
    assert sp.classify_line("เปลี่ยน หรือ ถอด-ติดตั้งแป๊ปหัวฉีดน้ำมันเชื้อเพลิง1 เส้น; 4J** **ทั้งหมด**") is None
    assert sp.classify_line("ปะเก็นแหวนทองแดงรองหัวฉีด RZ4E(อีซูซุ)(ใหม่)") == "injector_washers"      # the copper washer
    assert sp.classify_line("ปะเก็นเบ้ารองแป๊ปหัวฉีด 4JJ3(อีซูซุ)(ใหม่)-AC") is None                     # the pipe seat, not the washer
    assert sp.classify_line("ค่าแรงเปลี่ยนแหวนปลายหัวฉีด") == "injector_washers"                         # ช่างเก่ง's wording
    assert sp.classify_line("แหวนปลายหัวฉีด") == "injector_washers"
    for washer in ("แหวนรองน๊อตแคร้ง", "แหวนรองน๊อตถ่าย", "แหวนรองเพลากลาง", "แหวนรอง"):
        assert sp.classify_line(washer) is None, washer                                                  # any other washer is not the injectors'


def test_item_with_no_history_is_unknown():
    s = sp.item_status(item(), None, None, None, TODAY)
    assert s["state"] == "unknown" and s["due_date"] is None


def test_months_decide_when_no_distance_is_measured():
    s = sp.item_status(item(km=10_000, months=2), {"date": date(2026, 9, 1), "source": "manual"}, None, None, TODAY)
    assert s["due_by"] == "months" and s["due_date"] == "2026-11-01" and s["days_left"] == 10 and s["state"] == "soon"
    assert s["km_since"] is None


def test_measured_driving_can_bring_a_due_date_forward():
    # the owner's months say 2 per 10k, but this truck really does 250 km/day: 40 days x 250 = 10,000 km already
    s = sp.item_status(item(km=10_000, months=2), {"date": date(2026, 9, 12), "source": "manual"}, 250, None, TODAY)
    assert s["due_by"] == "km" and s["state"] in ("overdue", "soon")
    assert s["km_since"] == 10_000 and s["km_basis"] == "estimate"


def test_overdue_by_months():
    s = sp.item_status(item(km=10_000, months=2), {"date": date(2026, 8, 1), "source": "manual"}, None, None, TODAY)
    assert s["state"] == "overdue" and s["due_by"] == "months" and s["days_left"] < 0


def test_a_fresh_service_is_ok():
    s = sp.item_status(item(), {"date": TODAY, "source": "bill"}, None, None, TODAY)
    assert s["state"] == "ok" and s["days_left"] > 50


def test_real_odometer_gives_the_km_used_and_left():
    odo = {"date": TODAY, "km": 60_000}
    s = sp.item_status(item(km=10_000, months=6), {"date": date(2026, 9, 1), "odometer_km": 55_000, "source": "manual"}, None, odo, TODAY)
    assert s["km_basis"] == "odometer" and s["km_since"] == 5000 and s["km_left"] == 5000


def test_an_overdue_odometer_reading_is_overdue_even_without_a_daily_rate():
    odo = {"date": TODAY, "km": 70_000}
    s = sp.item_status(item(km=10_000, months=6), {"date": date(2026, 9, 1), "odometer_km": 55_000, "source": "manual"}, None, odo, TODAY)
    assert s["state"] in ("overdue", "soon") and s["due_by"] == "km"


# ------------------------------------------------------------ the whole plan and the chart
def test_vehicle_plan_counts_and_sorts_worst_first():
    records = [rec("engine_oil", "2026-06-01"), rec("engine_filter", "2026-10-20")]
    plan = sp.vehicle_plan(TRUCK, group=S2, records=records, readings=[], overrides=[], today=TODAY)
    assert plan["items"][0]["key"] == "engine_oil" and plan["items"][0]["state"] == "overdue"
    assert plan["counts"]["overdue"] == 1 and plan["counts"]["ok"] == 1 and plan["counts"]["unknown"] == len(plan["items"]) - 2
    assert plan["worst"] == "overdue" and plan["has_plan"] and plan["group"]["code"] == "S2" and plan["group"]["months"] == 2
    assert plan["km_per_day"]["source"] == "default"


def test_vehicle_without_a_group_has_no_plan():
    plan = sp.vehicle_plan(TRUCK, group=None, records=[], readings=[], overrides=[], today=TODAY, with_chart=True)
    assert plan["items"] == [] and not plan["has_plan"] and plan["chart"] is None and plan["group"] is None


def test_a_truck_with_no_history_still_has_a_chart_full_of_question_marks():
    plan = sp.vehicle_plan(TRUCK, group=S2, records=[], readings=[], overrides=[], today=TODAY, with_chart=True)
    chart = plan["chart"]
    assert plan["counts"]["unknown"] == len(plan["items"]) and chart["no_history"] is True
    assert chart["columns"][0]["date"] == TODAY.isoformat() and "ไม่ทราบ" in chart["columns"][0]["label"]
    assert all(r["cells"][0] == "unknown" and r["last_date"] is None for r in chart["rows"])
    assert [i for i, c in enumerate(_row(chart, "engine_oil")["cells"]) if c == "due"] == list(range(1, sp.CHART_ROUNDS[sp.SMALL] + 1))
    assert [i for i, c in enumerate(_row(chart, "coolant")["cells"]) if c == "due"] == [4, 8]          # what to do when, from today
    with_km = sp.vehicle_plan(TRUCK, group=S2, records=[], readings=[{"kind": "odometer", "end_date": TODAY.isoformat(), "km": 120000}],
                              overrides=[], today=TODAY, with_chart=True)["chart"]
    assert with_km["columns"][0]["km"] == 120000 and with_km["columns"][1]["km"] == 130000


def _chart(group, records, today=TODAY, readings=None):
    return sp.vehicle_plan(TRUCK, group=group, records=records, readings=readings or [], overrides=[], today=today, with_chart=True)["chart"]


def _row(chart, key):
    return next(r for r in chart["rows"] if r["key"] == key)


def test_the_chart_columns_are_the_latest_event_then_the_next_rounds():
    chart = _chart(S2, [rec("engine_oil", "2026-10-22")])
    labels = [c["label"] for c in chart["columns"]]
    assert labels[:4] == ["ครั้งล่าสุด", "ครั้งถัดไป", "2 ครั้งถัดไป", "3 ครั้งถัดไป"] and len(labels) == 1 + sp.CHART_ROUNDS[sp.SMALL]
    assert [c["date"] for c in chart["columns"][:4]] == ["2026-10-22", "2026-12-22", "2027-02-22", "2027-04-22"]
    assert all(c["km"] is None for c in chart["columns"])                  # no odometer anywhere: only the order of the rounds


def test_a_full_service_follows_the_isuzu_pattern():
    """Everything done on the same day on a small truck: oil + engine filter every round, the 40k group every 4th."""
    done = [rec(k, "2026-10-22", odo=300_000) for k in sp.DEFAULT_KM[sp.SMALL]]
    chart = _chart(S2, done)
    assert _row(chart, "engine_oil")["cells"][0] == "done"
    assert [c for c in _row(chart, "engine_oil")["cells"][1:]] == ["due"] * sp.CHART_ROUNDS[sp.SMALL]
    assert [i for i, c in enumerate(_row(chart, "coolant")["cells"]) if c == "due"] == [4, 8]            # 40,000 km = 4 rounds
    assert [i for i, c in enumerate(_row(chart, "wheel_grease")["cells"]) if c == "due"] == [3, 6, 9]    # 30,000 km
    assert [i for i, c in enumerate(_row(chart, "injector_washers")["cells"]) if c == "due"] == [10]     # 100,000 km
    assert [c["km"] for c in chart["columns"][:3]] == [300_000, 310_000, 320_000]                         # km appear once known


def test_big_truck_rounds_are_20000_km_apart():
    done = [rec(k, "2026-10-22") for k in sp.DEFAULT_KM[sp.BIG]]
    chart = _chart(B5, done)
    assert len(chart["columns"]) == 1 + sp.CHART_ROUNDS[sp.BIG]
    assert [i for i, c in enumerate(_row(chart, "gearbox_oil")["cells"]) if c == "due"] == [2, 4, 6, 8]
    assert [i for i, c in enumerate(_row(chart, "air_filter")["cells"]) if c == "due"] == [4, 8]


def test_items_never_done_are_marked_unknown_in_the_next_round():
    chart = _chart(S2, [rec("engine_oil", "2026-10-22")])
    assert _row(chart, "gearbox_oil")["cells"][1] == "unknown" and _row(chart, "gearbox_oil")["last_date"] is None
    assert _row(chart, "engine_oil")["cells"][0] == "done"


def test_an_item_done_before_the_latest_event_falls_due_in_the_right_round():
    # gearbox done 2 rounds (4 months) before the latest oil change: 8 months interval -> due 4 months after it = round 2
    chart = _chart(S2, [rec("engine_oil", "2026-10-22"), rec("gearbox_oil", "2026-06-22")])
    row = _row(chart, "gearbox_oil")
    assert row["cells"][0] is None and row["last_date"] == "2026-06-22"
    assert [i for i, c in enumerate(row["cells"]) if c == "due"] == [2, 6, 10]                          # every 8 months = every 4 rounds


def test_an_item_already_past_due_shows_overdue_in_the_next_round():
    chart = _chart(S2, [rec("engine_oil", "2026-10-22"), rec("coolant", "2026-01-01")])
    row = _row(chart, "coolant")
    assert row["cells"][1] == "overdue" and row["state"] == "overdue"
    # done late with that oil change (owner, 13 Nov 2026: it waits for the oil change), it counts again from there: every 8 months = 4 rounds later
    assert [i for i, c in enumerate(row["cells"]) if c == "due"] == [5, 9]


def test_things_done_within_a_few_days_count_as_the_same_event():
    chart = _chart(S2, [rec("engine_oil", "2026-10-22"), rec("engine_filter", "2026-10-20")])
    assert _row(chart, "engine_filter")["cells"][0] == "done"


def test_recording_a_new_event_moves_the_chart_on():
    before = _chart(S2, [rec("engine_oil", "2026-08-22")], today=date(2026, 10, 22))
    after = _chart(S2, [rec("engine_oil", "2026-08-22"), rec("engine_oil", "2026-10-22"), rec("gearbox_oil", "2026-10-22")])
    assert before["columns"][0]["date"] == "2026-08-22" and after["columns"][0]["date"] == "2026-10-22"
    assert _row(after, "gearbox_oil")["cells"][0] == "done" and _row(before, "gearbox_oil")["cells"][0] is None


def test_kk1_uses_its_fractional_months():
    chart = _chart(KK1, [rec("engine_oil", "2026-10-01")])
    assert [c["date"] for c in chart["columns"][:3]] == ["2026-10-01", "2026-12-22", "2027-03-13"]


# ------------------------------------------------------------ validation
def test_clean_records_makes_one_row_per_item():
    rows = sp.clean_records({"vehicle_id": VID, "items": ["engine_oil", "engine_filter", "engine_oil"], "done_date": "2026-10-20", "odometer_km": "54,000", "notes": " ที่อู่ A "}, today=TODAY)
    assert [r["item_key"] for r in rows] == ["engine_oil", "engine_filter"]
    assert all(r["odometer_km"] == 54000 and r["notes"] == "ที่อู่ A" and r["source"] == "manual" for r in rows)


@pytest.mark.parametrize("patch,message", [
    ({"items": []}, "อย่างน้อย"), ({"items": ["nope"]}, "ไม่รู้จัก"), ({"vehicle_id": "x"}, "รถ"),
    ({"done_date": "2026-10-23"}, "ยังไม่ถึง"), ({"done_date": "2569-10-20"}, "พ.ศ."), ({"done_date": ""}, "ไม่ถูกต้อง"),
    ({"odometer_km": "abc"}, "ตัวเลข"), ({"odometer_km": "-5"}, "ไม่ถูกต้อง"),
])
def test_clean_records_rejects(patch, message):
    data = {"vehicle_id": VID, "items": ["engine_oil"], "done_date": "2026-10-20", **patch}
    with pytest.raises(sp.InvalidPlan, match=message):
        sp.clean_records(data, today=TODAY)


def test_clean_records_baseline_flag():
    rows = sp.clean_records({"vehicle_id": VID, "items": ["engine_oil"], "done_date": "2026-10-22", "source": "baseline"}, today=TODAY)
    assert rows[0]["source"] == "baseline"


def test_clean_reading_gps_and_odometer():
    g = sp.clean_reading({"vehicle_id": VID, "kind": "gps", "start_date": "2026-10-01", "end_date": "2026-10-22", "km": "3949"}, today=TODAY)
    assert g["start_date"] == "2026-10-01" and g["km"] == 3949
    o = sp.clean_reading({"vehicle_id": VID, "kind": "odometer", "end_date": "2026-10-22", "km": 56100}, today=TODAY)
    assert o["start_date"] is None and o["km"] == 56100


@pytest.mark.parametrize("patch", [
    {"kind": "x"}, {"km": ""}, {"km": "-1"}, {"start_date": "2026-10-23"}, {"start_date": "2024-01-01"}, {"end_date": "2026-10-23"},
])
def test_clean_reading_rejects(patch):
    data = {"vehicle_id": VID, "kind": "gps", "start_date": "2026-10-01", "end_date": "2026-10-22", "km": 3949, **patch}
    with pytest.raises(sp.InvalidPlan):
        sp.clean_reading(data, today=TODAY)


def test_clean_interval_changes_km_only():
    row = sp.clean_interval({"vehicle_class": sp.BIG, "item_key": "engine_oil", "interval_km": "15000"})
    assert row == {"vehicle_class": sp.BIG, "item_key": "engine_oil", "interval_km": 15000, "interval_months": None}
    for bad in ({"vehicle_class": sp.BIG, "item_key": "engine_oil", "interval_km": ""},
                {"vehicle_class": sp.BIG, "item_key": "injector_washers", "interval_km": 1000},       # big trucks have no such item
                {"vehicle_class": "รถบัส", "item_key": "engine_oil", "interval_km": 1000}):
        with pytest.raises(sp.InvalidPlan):
            sp.clean_interval(bad)


def test_clean_group():
    assert sp.clean_group({"code": "S2", "months_per_step": "2.5"}, known=GROUPS) == {"code": "S2", "months_per_step": 2.5, "km_per_day": None}
    assert sp.clean_group({"code": "KK1", "km_per_day": "250"}, known=GROUPS)["km_per_day"] == 250
    for bad in ({"code": "ZZ", "months_per_step": 2}, {"code": "S2"}, {"code": "S2", "months_per_step": "0"}, {"code": "S2", "months_per_step": "abc"},
                {"code": "S2", "months_per_step": "99"}):
        with pytest.raises(sp.InvalidPlan):
            sp.clean_group(bad, known=GROUPS)


def test_clean_vehicle_group():
    assert sp.clean_vehicle_group({"vehicle_id": VID, "group_code": "B5"}, known=GROUPS) == (VID, "B5")
    assert sp.clean_vehicle_group({"vehicle_id": VID, "group_code": ""}, known=GROUPS) == (VID, None)        # no schedule
    with pytest.raises(sp.InvalidPlan):
        sp.clean_vehicle_group({"vehicle_id": VID, "group_code": "ZZ"}, known=GROUPS)
    with pytest.raises(sp.InvalidPlan):
        sp.clean_vehicle_group({"vehicle_id": "nope", "group_code": "S2"}, known=GROUPS)


# ------------------------------------------------- the settings page: groups and which truck follows which
def test_a_group_is_customised_only_when_its_numbers_differ_from_the_built_in_ones():
    s2 = next(g for g in sp.DEFAULT_GROUPS if g["code"] == "S2")
    assert not sp.group_customised({**s2, "months_per_step": "2"})          # the database gives numbers as text
    assert sp.group_customised({**s2, "months_per_step": 3})
    assert all("เดือน ต่อ" not in g["label"] for g in sp.DEFAULT_GROUPS)    # the numbers are shown beside the name, not in it


def test_several_trucks_can_change_group_in_one_save():
    known = sp.merge_groups([])
    a, b = "11111111-1111-1111-1111-111111111111", "22222222-2222-2222-2222-222222222222"
    out = sp.clean_vehicle_groups({"changes": [{"vehicle_id": a, "group_code": "S3"}, {"vehicle_id": b, "group_code": ""}]}, known=known)
    assert out == [(a, "S3"), (b, None)]
    for bad in ({"changes": []}, {"changes": [{"vehicle_id": a, "group_code": "ZZ"}]}, {}):
        with pytest.raises(sp.InvalidPlan):
            sp.clean_vehicle_groups(bad, known=known)


def test_every_item_is_reminded_about_unless_changed():
    assert sp.DEFAULT_REMIND_ITEMS is None


def test_a_bill_that_says_only_inject_grease_counts_as_the_wheel_grease_service():
    for line in ("อัดจารบี", "อัดจาระบี", "ค่าอัดจารบี", "อัด จารบี ช่วงล่าง", "จาระบีลูกปืนล้อ", "อัดจารบีทุกจุด"):
        assert sp.classify_line(line) == "wheel_grease", line
    assert sp.classify_line("จารบี 1 กระป๋อง") is None                  # a part, not the service


def test_the_groups_say_what_their_oil_round_is(monkeypatch):
    monkeypatch.setattr(sp, "has_v10", lambda: True)
    monkeypatch.setattr(sp.supabase, "select_all", lambda table, params: [{"vehicle_class": sp.SMALL, "item_key": "engine_oil", "interval_km": 20_000, "interval_months": None}]
                        if table == "service_intervals" else [])
    monkeypatch.setattr(sp, "_vehicles", lambda *a, **k: [])
    groups = {g["code"]: g for g in sp.settings()["groups"]}
    assert groups["S2"]["oil_km"] == 20_000 and groups["S2"]["oil_months"] == pytest.approx(4)       # changed: 2 months per 10,000 km -> 4 months
    assert groups["B5"]["oil_km"] == 20_000 and groups["B5"]["oil_months"] == pytest.approx(5)       # untouched


# ------------------------------------------------- the calendar items and the other new default items
def test_the_flush_comes_round_about_once_a_year_and_the_chassis_check_with_every_oil_change():
    for rule_set, oil in ((sp.SMALL, 10_000), (sp.BIG, 20_000)):
        assert sp.DEFAULT_KM[rule_set]["engine_flush"] == 60_000 and sp.DEFAULT_KM[rule_set]["chassis_check"] == oil == sp.DEFAULT_KM[rule_set]["engine_oil"]
    B4 = GROUPS["B4"]
    for group, flush_months in ((S2, 12), (B4, 12)):              # 60,000 km = 6 steps of 2 months / 3 steps of 4 months
        plan = {i["key"]: i for i in sp.effective_plan(group)}
        assert plan["engine_flush"]["interval_months"] == pytest.approx(flush_months)
        assert plan["chassis_check"]["interval_months"] == plan["engine_oil"]["interval_months"]


def test_a_flush_falls_due_by_km_and_months_like_any_other_item():
    plan = sp.vehicle_plan(TRUCK, group=S2, records=[rec("engine_flush", "2025-10-24", odo=100_000)], readings=[], overrides=[], today=TODAY)
    item = {i["key"]: i for i in plan["items"]}["engine_flush"]
    assert item["interval_km"] == 60_000 and item["due_date"] == "2026-10-24" and item["due_by"] == "months"


ISUZU_25 = {"id": VID, "make": "ISUZU", "model": "D-Max 2.5"}


@pytest.mark.parametrize("make,model,gets_it", [
    ("ISUZU", "D-Max 2.5", True), ("Isuzu", "D-MAX 2.5 Hi-Lander", True),
    ("ISUZU", "D-Max 1.9", False), ("TOYOTA", "Hilux Revo 2.4", False), ("TOYOTA", "Revo", False),
    ("ISUZU", None, False), (None, None, False), ("TOYOTA", "2.5", False),
])
def test_the_valve_adjustment_is_only_for_the_isuzu_2_5(make, model, gets_it):
    keys = {i["key"] for i in sp.effective_plan(S2, None, {"id": VID, "make": make, "model": model})}
    assert ("valve_adjust" in keys) is gets_it
    assert "injector_washers" in keys                                       # that one is for every small truck


def test_the_isuzu_2_5_valve_adjustment_is_with_the_injector_washers_at_100000_km():
    plan = {i["key"]: i for i in sp.effective_plan(S2, None, ISUZU_25)}
    assert plan["valve_adjust"]["interval_km"] == plan["injector_washers"]["interval_km"] == 100_000
    assert plan["valve_adjust"]["interval_months"] == plan["injector_washers"]["interval_months"]
    vp = sp.vehicle_plan({**ISUZU_25}, group=S2, records=[], readings=[], overrides=[], today=TODAY)
    assert "valve_adjust" in {i["key"] for i in vp["items"]}
    other = sp.vehicle_plan({"id": VID, "make": "ISUZU", "model": "D-Max 1.9"}, group=S2, records=[], readings=[], overrides=[], today=TODAY)
    assert "valve_adjust" not in {i["key"] for i in other["items"]}


def test_the_big_trucks_valve_adjustment_is_for_every_big_truck():
    assert "valve_adjust" in {i["key"] for i in sp.effective_plan(B5, None, {"id": VID, "make": "HINO", "model": "Mega 500"})}


def test_the_settings_say_which_trucks_an_item_is_only_for():
    items = {i["key"]: i for i in sp.rule_set_items(sp.SMALL)}
    assert items["valve_adjust"]["only_for"] == "Isuzu 2.5 เท่านั้น" and items["injector_washers"]["only_for"] is None


def test_the_intake_manifold_is_for_the_small_trucks_at_100000_km():
    assert sp.DEFAULT_KM[sp.SMALL]["intake_manifold"] == 100_000 and "intake_manifold" not in sp.DEFAULT_KM[sp.BIG]
    assert sp.effective_plan(S2)[[i["key"] for i in sp.effective_plan(S2)].index("intake_manifold")]["interval_months"] == pytest.approx(20)


@pytest.mark.parametrize("line,key", [
    ("ฟลัชชิ่งน้ำมันเครื่อง", "engine_flush"), ("flushing เครื่อง", "engine_flush"), ("ล้างภายในเครื่อง", "engine_flush"),
    ("ตรวจเช็ก 8 ระบบสำคัญ", "chassis_check"), ("ตรวจเช็กรถฟรี 8 ระบบสำคัญ", "chassis_check"), ("ตรวจเช็ก 8 ระบบสำคัญ (ครอบคลุม 30 รายการ)", "chassis_check"),    # Isuzu's free check includes the suspension
    ("ตรวจสอบช่วงล่างทั้งหมด (ปกติ)", "chassis_check"), ("ตรวจเช็คช่วงล่าง", "chassis_check"), ("ตรวจสอบสภาพช่วงล่าง", "chassis_check"),    # the dealership's wording
    ("เช็คช่วงล่าง", "chassis_check"), ("เปลี่ยนโช้คอัพหน้า", "chassis_check"), ("เสริมแหนบ", "chassis_check"), ("สลักคอม้า", "chassis_check"),
    ("ล้างท่อร่วมไอดี", "intake_manifold"), ("ค่าล้างท่อไอดี", "intake_manifold"), ("ทำความสะอาดท่อร่วมไอดี", "intake_manifold"),
    ("ล้างทำความสะอาดท่อไอดี", "intake_manifold"), ("ท่อร่วมไอดี", "intake_manifold"), ("เปลี่ยนท่อร่วมไอดี", "intake_manifold"),
    ("น้ำมันเครื่อง", "engine_oil"),                           # the older rules still win where they match
])
def test_bill_lines_for_the_new_items(line, key):
    assert sp.classify_line(line) == key


def test_the_parts_are_not_the_services():
    assert sp.classify_line("ประเก็นท่อร่วมไอดี") is None                         # a gasket, not the manifold
    assert sp.classify_line("ท่อไอดี") is None and sp.classify_line("เปลี่ยนท่อไอดี") is None   # the intake hose is another part


# ------------------------------------------------- "mileage of the next time" on a bill: mileage + the truck's oil-change distance
def _fake_plan_tables(monkeypatch, plans, overrides=()):
    monkeypatch.setattr(sp, "has_v10", lambda: True)
    monkeypatch.setattr(sp, "_oil_cache", {"at": 0.0, "value": {}})
    monkeypatch.setattr(sp, "_vehicle_groups", lambda: plans)
    monkeypatch.setattr(sp, "_groups", lambda: GROUPS)
    monkeypatch.setattr(sp.supabase, "select_all", lambda table, params: list(overrides))


def test_the_next_mileage_distance_follows_the_trucks_group_then_its_class(monkeypatch):
    _fake_plan_tables(monkeypatch, {"a": "S2", "b": "B4", "c": "B5"})
    trucks = [{"id": "a", "vehicle_class": "รถเล็ก"}, {"id": "b", "vehicle_class": "รถเล็ก"},    # an NLR: class small, plan group B4 (big rules)
              {"id": "c", "vehicle_class": "รถใหญ่"}, {"id": "d", "vehicle_class": "รถเล็ก"},    # d: no group yet -> its class
              {"id": "e", "vehicle_class": "รถใหญ่"}, {"id": "f", "vehicle_class": ""}, {"vehicle_class": "รถเล็ก"}]
    assert sp.oil_km_by_vehicle(trucks) == {"a": 10_000, "b": 20_000, "c": 20_000, "d": 10_000, "e": 20_000}


def test_the_next_mileage_distance_follows_a_change_saved_on_the_settings_page(monkeypatch):
    _fake_plan_tables(monkeypatch, {"a": "S2"}, [{"vehicle_class": sp.SMALL, "item_key": "engine_oil", "interval_km": 15_000, "interval_months": None}])
    assert sp.oil_km_by_vehicle([{"id": "a", "vehicle_class": "รถเล็ก"}]) == {"a": 15_000}


def test_no_suggestion_when_the_plan_tables_cannot_be_read(monkeypatch):
    monkeypatch.setattr(sp, "_oil_cache", {"at": 0.0, "value": {}})
    monkeypatch.setattr(sp, "has_v10", lambda: (_ for _ in ()).throw(RuntimeError("db down")))
    assert sp.oil_km_by_vehicle([{"id": "a", "vehicle_class": "รถเล็ก"}]) == {}


# ------------------------------------------------- km per day from the mileage written on bills
def bill(date_, km):
    return {"item_key": "engine_oil", "done_date": date_, "odometer_km": km, "source": "bill"}


def test_the_mileage_on_bills_gives_the_km_per_day():
    hits = [bill("2025-06-29", 156_774), bill("2025-12-14", 178_284), bill("2026-05-28", 199_694), bill("2026-05-28", 199_694)]     # (one bill, two items)
    e = sp.estimate_km_per_day([], TODAY, 132, hits)
    assert e["source"] == "odometer" and e["value"] == pytest.approx((199_694 - 156_774) / 333, abs=0.1) and "3 ครั้ง" in e["note"]


def test_old_mileages_beyond_the_window_do_not_set_todays_rate():
    hits = [bill("2024-02-07", 92_272), bill("2025-06-29", 156_774), bill("2026-05-28", 199_694)]
    e = sp.estimate_km_per_day([], TODAY, 132, hits)
    assert e["value"] == pytest.approx((199_694 - 156_774) / 333, abs=0.1)              # not the 2-year average: the 2024 bill is outside 400 days


def test_a_single_mileage_or_a_mistyped_one_gives_no_rate():
    assert sp.estimate_km_per_day([], TODAY, 132, [bill("2026-05-28", 199_694)])["source"] == "default"
    assert sp.estimate_km_per_day([], TODAY, 132, [bill("2026-01-01", 199_694), bill("2026-05-28", 19_969)])["source"] == "default"       # went backwards
    assert sp.estimate_km_per_day([], TODAY, 132, [bill("2026-01-01", 100_000), bill("2026-05-28", 900_000)])["source"] == "default"      # 5,000 km a day
    assert sp.estimate_km_per_day([], TODAY, 132, [bill("2026-01-01", 100_000), bill("2026-05-28", 100_000)])["source"] == "default"      # standing still


def test_readings_and_bills_are_both_used():
    readings = [{"kind": "odometer", "end_date": "2026-06-28", "km": 202_000}]
    e = sp.estimate_km_per_day(readings, TODAY, 132, [bill("2026-05-28", 199_694)])
    assert e["source"] == "odometer" and e["value"] == pytest.approx((202_000 - 199_694) / 31, abs=0.1)


def test_every_bill_mileage_counts_as_an_odometer_reading_even_if_no_line_is_a_plan_item():
    events = [{"id": "e1", "vehicle_id": VID, "event_date": "2026-05-28", "mileage": 199_694, "source": "bill", "bill_line_items": [{"description": "ค่าแรง"}]},
              {"id": "e2", "vehicle_id": VID, "event_date": "2026-06-01", "mileage": None, "source": "bill", "bill_line_items": []}]
    assert sp.bill_hits(events) == []
    assert sp.bill_odometers(events) == [{"vehicle_id": VID, "kind": "odometer", "end_date": "2026-05-28", "km": 199_694}]


def test_bill_mileage_is_listed_in_the_trucks_readings_once_and_opens_the_bill():
    events = [{"id": 1, "vehicle_id": VID, "event_date": "2026-12-10", "mileage": 515_476, "source": "bill"},
              {"id": 2, "vehicle_id": VID, "event_date": "2026-12-10", "mileage": 515_476, "source": "bill"},     # two bills, same visit
              {"id": 3, "vehicle_id": VID, "event_date": "2026-11-01", "mileage": 512_000, "source": "manual"},
              {"id": 4, "vehicle_id": VID, "event_date": "2026-11-16", "mileage": 513_919, "source": "bill"},     # already typed that day
              {"id": 5, "vehicle_id": VID, "event_date": "2026-10-01", "mileage": None, "source": "bill"}]
    typed = [{"kind": "odometer", "end_date": "2026-11-16", "km": 513_919}]
    rows = sp.bill_reading_rows(events, typed)
    assert [(r["end_date"], r["km"], r["event_id"], r["notes"]) for r in rows] == [
        ("2026-12-10", 515_476, 1, "จากบิล"), ("2026-11-01", 512_000, 3, "จากสมุดงานซ่อม")]


# ------------------------------------------------------------------ the small trucks' wheel-bearing grease
@pytest.mark.parametrize("line,hit", [
    ("เปลี่ยนซีลล้อหน้า", True), ("เปลี่ยนลูกปืนล้อหลัง", True), ("ซีลล้อ", True), ("ลูกปืนล้อ SKF", True),
    ("เปลี่ยนซีลลูกปืน และ/หรือ จาระบีลูกปืนล้อหน้า", True), ("ซีลลูกปืนล้อหน้า", True),
    ("ตรวจเช็คลูกปืนล้อ", False), ("ตรวจสอบลูกปืนล้อหน้า", False), ("ตรวจเช็คลูกปืนล้อ อัดจาระบี", True), ("ตรวจ/เติมลมยางล้อหน้า", False), ("ลูกปืนคลัตช์", False), ("ซีลเพลาข้อเหวี่ยงหน้า", False), ("ตรวจเช็คลูกปืนล้อ และเปลี่ยนซีลล้อ", True),
])
def test_for_a_small_truck_checking_the_wheel_bearings_or_changing_the_seals_is_the_wheel_job(line, hit):
    assert (sp.classify_line(line, sp.SMALL) == "wheel_grease") is hit
    if "จาระบี" not in line:
        assert sp.classify_line(line, sp.BIG) != "wheel_grease" and sp.classify_line(line) != "wheel_grease"          # a big truck / no truck: not the grease job


def test_the_plan_of_a_small_truck_calls_it_wheel_grease_and_a_big_one_keeps_the_old_name():
    small = {"code": "S3", "rule_set": sp.SMALL, "step_km": 10_000, "months_per_step": 3}
    big = {"code": "B6", "rule_set": sp.BIG, "step_km": 20_000, "months_per_step": 6}
    label = lambda group: next(i["label"] for i in sp.effective_plan(group) if i["key"] == "wheel_grease")
    assert label(small) == "ตรวจเช็คลูกปืนล้อ" and label(big) == "อัดจารบีทุกจุด"
    assert next(i["label"] for i in sp.rule_set_items(sp.SMALL) if i["key"] == "wheel_grease") == "ตรวจเช็คลูกปืนล้อ"
    assert sp.item_label("wheel_grease", sp.SMALL) == "ตรวจเช็คลูกปืนล้อ" and sp.item_label("wheel_grease", sp.BIG) == "อัดจารบีทุกจุด" and sp.item_label("wheel_grease") == "อัดจารบีทุกจุด"


def test_a_bill_with_new_wheel_seals_counts_as_the_grease_for_the_small_truck_only():
    events = [{"id": "e1", "vehicle_id": "small", "event_date": "2026-04-17", "mileage": 423733, "source": "bill", "bill_line_items": [{"description": "เปลี่ยนซีลล้อหน้า"}]},
              {"id": "e2", "vehicle_id": "big", "event_date": "2026-04-17", "mileage": 100000, "source": "bill", "bill_line_items": [{"description": "เปลี่ยนซีลล้อหน้า"}]}]
    hits = sp.bill_hits(events, {"small": sp.SMALL, "big": sp.BIG})
    assert [(h["vehicle_id"], h["item_key"]) for h in hits] == [("small", "wheel_grease")]
    assert sp.bill_hits(events) == []                                                                       # without the trucks' rule sets nothing special counts


@pytest.mark.parametrize("text,key", [
    ("เปลี่ยนน้ำหล่อเย็นเครื่องยนต์", "coolant"),
    ("เปลี่ยนถ่ายน้ำหม้อน้ำ/เติมน้ำยา", "coolant"),
    ("น้ำยาหล่อเย็นหม้อน้ำ", "coolant"),
    ("น้ำยาหล่อเย็น LLC-545 3 ลิตร", "coolant"),
    ("ปลั๊กถ่ายน้ำหม้อน้ำ", None),            # the drain plug is a part
    ("เปลี่ยนหม้อน้ำ", None),                  # the radiator itself
    ("น้ำยาเติมหม้อน้ำ3L", None),              # a top-up
    ("ตรวจสอบระบบหล่อเย็น", None),
])
def test_coolant_change_lines(text, key):
    assert sp.classify_line(text) == key


def test_never_done_is_sure_only_for_trucks_with_the_green_tick():
    rows = [{"id": "a", "has_plan": True, "history_current_on": "2026-11-01", "items": [{"key": "gearbox_oil", "label": "น้ำมันเกียร์", "state": "unknown"},
                                                                                       {"key": "engine_oil", "label": "น้ำมันเครื่อง", "state": "overdue"}]},
            {"id": "b", "has_plan": True, "history_current_on": None, "items": [{"key": "gearbox_oil", "label": "น้ำมันเกียร์", "state": "unknown"}]},
            {"id": "c", "has_plan": False, "history_current_on": None, "items": [{"key": "gearbox_oil", "label": "น้ำมันเกียร์", "state": "unknown"}]}]
    assert sp.never_done(rows, ["gearbox_oil", "engine_oil"]) == [
        {"vehicle_id": "a", "item_key": "gearbox_oil", "label": "น้ำมันเกียร์", "sure": True, "no_oil": False, "truck": "รถ", "branch": None},
        {"vehicle_id": "b", "item_key": "gearbox_oil", "label": "น้ำมันเกียร์", "sure": False, "no_oil": True, "truck": "รถ", "branch": None}]
    assert sp.never_done(rows, ["engine_oil"]) == []


# --------------------------------------------------------------- km first (5 Nov 2026)
S3 = sp.merge_groups(None)["S3"]


def km_item(key="engine_oil"):
    return next(i for i in sp.effective_plan(S3, None, KM_TRUCK) if i["key"] == key)


def test_every_item_gets_the_s6_time_limit():
    caps = {i["key"]: i["cap_months"] for i in sp.effective_plan(S3, None, KM_TRUCK)}
    assert caps["engine_oil"] == 6 and caps["gearbox_oil"] == 24 and caps["wheel_grease"] == 18 and caps["engine_flush"] == 36
    big = {i["key"]: i["cap_months"] for i in sp.effective_plan(sp.merge_groups(None)["B6"], None, KM_TRUCK)}
    assert big["engine_oil"] == 6 and big["gearbox_oil"] == 12


def test_truck_13_is_not_overdue_on_time_alone():
    # oil done 31 May at 406,825; read 413,044 on 5 Nov; 44 km a day. S3's 3 months have passed -> only "check", not overdue.
    last = {"date": date(2026, 5, 31), "odometer_km": 406_825, "source": "manual"}
    stale = sp.item_status(km_item(), last, 44.0, {"date": date(2026, 6, 20), "km": 407_700}, date(2026, 11, 5))
    assert stale["state"] == "check" and stale["check_reason"] == "months"   # 3 months gone, no reading since: read the odometer
    s = sp.item_status(km_item(), last, 44.0, {"date": date(2026, 11, 5), "km": 413_044}, date(2026, 11, 5))
    assert s["state"] == "ok" and s["km_left"] == 3781 and s["read_km_left"] == 3781        # read on 5 Nov: the km are known, nothing to check
    assert s["due_date"] == "2026-11-30" and s["due_by"] == "months"          # the 6-month limit comes before ~86 days of driving


def test_red_needs_a_real_reading_or_the_time_limit():
    last = {"date": date(2026, 9, 1), "odometer_km": 100_000, "source": "manual"}
    est = sp.item_status(km_item(), last, 200.0, {"date": date(2026, 9, 1), "km": 100_000}, date(2026, 10, 24))    # ~10,600 km by estimate
    assert est["state"] == "check" and est["check_reason"] == "estimate" and est["days_left"] == 0
    real = sp.item_status(km_item(), last, 200.0, {"date": date(2026, 10, 20), "km": 110_200}, date(2026, 10, 24))
    assert real["state"] == "overdue" and real["due_by"] == "km" and real["days_left"] < 0      # 200 km over at 200 km a day: a day before the reading
    old = sp.item_status(km_item(), {"date": date(2026, 3, 1), "odometer_km": 100_000, "source": "manual"}, 10.0,
                         {"date": date(2026, 10, 20), "km": 102_000}, date(2026, 10, 24))
    assert old["state"] == "overdue" and old["due_by"] == "months"            # past 6 months: the oil has aged


def test_a_broken_odometer_keeps_the_time_rule():
    recs = [{"item_key": "engine_oil", "done_date": "2026-05-31", "odometer_km": 406_825, "source": "manual"}]
    reads = [{"kind": "odometer", "end_date": "2026-11-05", "km": 413_044}]
    on = sp.vehicle_plan(KM_TRUCK, group=S3, records=recs, readings=reads, overrides=[], today=date(2026, 11, 5))
    off = sp.vehicle_plan({**KM_TRUCK, "odometer_broken": True}, group=S3, records=recs, readings=reads, overrides=[], today=date(2026, 11, 5))
    oil = lambda p: next(i for i in p["items"] if i["key"] == "engine_oil")      # noqa: E731
    assert oil(on)["state"] == "ok" and on["km_first"] and oil(off)["state"] == "overdue" and not off["km_first"]


def test_odometer_anomalies():
    pts = [{"end_date": "2026-01-01", "km": 100_000}, {"end_date": "2026-05-01", "km": 105_000}, {"end_date": "2026-06-01", "km": 112_000}]
    assert sp.odometer_anomaly(pts, 40)["kind"] == "jump"                      # ~41 km a day, then 7,000 km in a month
    assert sp.odometer_anomaly(pts[:2] + [{"end_date": "2026-06-01", "km": 106_300}], 40) is None
    assert sp.odometer_anomaly(pts[:2] + [{"end_date": "2026-06-01", "km": 104_000}], 40)["kind"] == "lower"


def test_an_impossible_reading_is_flagged_and_does_not_turn_red():
    pts = [{"end_date": "2026-08-19", "km": 473_386}, {"end_date": "2026-10-30", "km": 622_043}]          # truck #36: ~2,000 km a day
    assert sp.odometer_anomaly(pts, None)["kind"] == "impossible"
    recs = [{"item_key": "engine_oil", "done_date": "2026-08-19", "odometer_km": 473_386, "source": "bill"}]
    p = sp.vehicle_plan(KM_TRUCK, group=sp.merge_groups(None)["B6"], records=recs, readings=[{"kind": "odometer", "end_date": "2026-10-30", "km": 622_043}],
                        overrides=[], today=date(2026, 11, 5))
    oil = next(i for i in p["items"] if i["key"] == "engine_oil")
    assert p["odometer_anomaly"]["kind"] == "impossible" and oil["state"] == "check" and oil["check_reason"] == "anomaly"



def test_a_jump_the_gps_agrees_with_is_a_change_of_use_not_bad_data():
    # truck #20: 75 km a day for months, then 158 a day -- and the GPS (Oct) says ~180 a day: it simply drives more now
    pts = [{"end_date": "2025-12-08", "km": 567_541}, {"end_date": "2026-09-09", "km": 588_276}, {"end_date": "2026-11-05", "km": 597_274}]
    assert sp.odometer_anomaly(pts, 90)["kind"] == "jump"
    assert sp.odometer_anomaly(pts, 90, gps=179.5) is None



def test_bulk_readings_refuse_a_figure_lower_than_the_last_one():
    last = {"v1": {"date": date(2026, 11, 5), "km": 413_044, "label": "#13"}, "v2": {"date": date(2026, 10, 1), "km": 100_000, "label": "#2"}}
    rows = [{"vehicle_id": "v1", "km": 414_000}, {"vehicle_id": "v2", "km": 99_000}, {"vehicle_id": "v3", "km": 5}]
    errs = sp.check_bulk_readings(rows, last, date(2026, 11, 16))
    assert len(errs) == 1 and errs[0].startswith("#2:")


def test_one_bill_line_can_be_several_jobs_and_the_shops_own_words():
    """Owner, 12 Nov 2026: truck 16's "(พร้อม Fushing Oil)" is the flush; truck 4's "เช็ควาล์ว" is the valve job."""
    assert sp.classify_items("เปลี่ยนน้ำมันเครื่อง, กรองเครื่อง (พร้อม Fushing Oil)") == ["engine_oil", "engine_filter", "engine_flush"]
    assert sp.classify_items("น้ำมันเครื่อง+กรองเครื่อง") == ["engine_oil", "engine_filter"]
    assert sp.classify_items("น้ำมันเครื่อง+ไส้กรอง") == ["engine_oil", "engine_filter"]                # a bare filter next to the oil is the oil filter
    assert sp.classify_items("ฟลัชชิ่งออยล์ +กรอง") == ["engine_filter", "engine_flush"]
    assert sp.classify_items("ไส้กรอง") == [] and sp.classify_items("น้ำมันเกียร์+ไส้กรอง") == ["gearbox_oil"]   # alone / next to something else: not known
    assert sp.classify_items("ค่าแรงเช็คเบรค +จารบีล้อ") == ["wheel_grease"]
    assert sp.classify_items("เช็ควาล์ว") == ["valve_adjust"] and sp.classify_items("ตรวจเช็คระยะวาล์ว") == ["valve_adjust"]
    for part in ("เช็ควาล์วน้ำมันโซล่า", "เช็ควาล์วหม้อลมเบรค", "ตรวจสอบวาล์ว EGR", "เช็ควาล์วลม"):
        assert "valve_adjust" not in sp.classify_items(part), part                     # a valve that is a part
    assert sp.classify_items("เติมน้ำมันเครื่อง, กรองเครื่อง") == []                     # a top-up line stays nothing
    assert sp.classify_items("เปลี่ยนซีลลูกปืน และ/หรือ จาระบีลูกปืนล้อหน้า", sp.SMALL) == ["wheel_grease"]
    events = [{"vehicle_id": "t16", "event_date": "2026-11-10", "mileage": 396357, "source": "bill",
               "bill_line_items": [{"description": "เปลี่ยนน้ำมันเครื่อง, กรองเครื่อง (พร้อม Fushing Oil)"}, {"description": "ไส้กรองน้ำมันเครื่อง"}]}]
    assert sorted(h["item_key"] for h in sp.bill_hits(events)) == ["engine_filter", "engine_flush", "engine_oil"]



def test_km_first_truck_rounds_follow_its_km_per_day_so_the_next_round_has_the_oil():
    """#44 (owner, 13 Nov 2026): oil every 10,000 km, done 2 Oct, the truck runs ~118 km a day -> due about 26-27 Dec. The rounds used to be every 2
    months (2 Dec, 2 Feb ...) so the next column was empty and the oil sat in February. Now the rounds are 10,000 km at the truck's pace."""
    truck = {"id": VID, "odometer_broken": False}
    readings = [{"kind": "odometer", "end_date": "2026-06-01", "km": 400_000}, {"kind": "odometer", "end_date": "2026-09-09", "km": 411_800}]   # 118 km/day
    plan = sp.vehicle_plan(truck, group=S2, records=[rec("engine_oil", "2026-10-02"), rec("engine_filter", "2026-10-02"), rec("gearbox_oil", "2026-10-02")],
                           readings=readings, overrides=[], today=date(2026, 11, 13), with_chart=True)
    chart = plan["chart"]
    first = date.fromisoformat(chart["columns"][1]["date"])
    assert date(2026, 12, 20) <= first <= date(2026, 12, 30)                                  # ~85 days after 2 Oct, not 2 Dec
    oil, filt, gear = _row(chart, "engine_oil"), _row(chart, "engine_filter"), _row(chart, "gearbox_oil")
    assert oil["cells"][1] == "due" and filt["cells"][1] == "due" and oil["cells"][2] == "due"   # every round, starting with the next one
    assert [i for i, c in enumerate(gear["cells"]) if c == "due"][:1] == [4]                     # 40,000 km = the 4th round


def test_every_round_is_an_oil_change_and_a_lone_late_item_waits_for_it():
    """Owner, 13 Nov 2026 (option B): keep the oil date; an item due between oil changes goes with the next one, a red dot if that is late,
    so the message to the shop is never one item."""
    recs = [rec("engine_oil", "2026-10-22"), rec("engine_filter", "2026-10-22"), rec("fuel_filter", "2026-03-01")]
    plan = sp.vehicle_plan(TRUCK, group=S2, records=recs, readings=[], overrides=[], today=TODAY, with_chart=True)
    chart = plan["chart"]
    oil = _row(chart, "engine_oil")
    assert chart["columns"][1]["date"] == next(i["due_date"] for i in plan["items"] if i["key"] == "engine_oil")   # round 1 = the oil change
    assert oil["cells"][1] == "due"
    fuel = _row(chart, "fuel_filter")
    assert fuel["cells"][1] == "overdue"                               # late: it waits for the oil change, red
    assert {"engine_oil", "engine_filter", "fuel_filter"} <= set(plan["next_visit"]) and plan["next_visit_date"] == chart["columns"][1]["date"]


def test_the_valve_cover_gasket_is_not_an_item_of_its_own():
    """Owner, 13 Nov 2026: it goes with the valve adjustment -- keep it simple."""
    assert "valve_cover_seal" not in sp.ITEMS
    assert sp.classify_items("ปะเก็นฝาครอบวาล์ว 4JJ3(อีซูซุ)(ใหม่)-AC") == []          # a part, not a job
    assert sp.classify_items("ปรับตั้งวาล์ว4J**") == ["valve_adjust"]


def test_engine_oil_decides_the_order_most_overdue_first():
    from app import service_plan as sp
    it = lambda key, state, days, **kw: {"key": key, "state": state, "days_left": days, **kw}          # noqa: E731
    counts = {"overdue": 0, "check": 0, "soon": 0, "ok": 1}
    many_others = {"items": [it("fuel_filter", "overdue", -8), it("air_filter", "overdue", -387), it("engine_oil", "soon", 5)], "counts": counts}
    oil_late = {"items": [it("engine_oil", "overdue", -181), it("brake_clutch_fluid", "overdue", -512)], "counts": counts}
    oil_later = {"items": [it("engine_filter", "overdue", -15)], "counts": counts}
    oil_read = {"items": [it("engine_oil", "check", -2)], "counts": counts}
    others_only = {"items": [it("power_steering", "overdue", -4200)], "counts": counts}
    snoozed_oil = {"items": [it("engine_oil", "overdue", -900, snoozed_until="2026-12-01")], "counts": counts}
    fine = {"items": [it("engine_oil", "ok", 90)], "counts": counts}
    rows = [fine, others_only, many_others, oil_later, snoozed_oil, oil_read, oil_late]
    # a late oil filter on its own (#13) is not an oil change: it ranks with the other items (owner, 19 Nov 2026)
    assert sorted(rows, key=sp.priority) == [oil_late, oil_read, many_others, others_only, oil_later, fine, snoozed_oil]
    assert sp.priority(oil_later) == (4, -15)
    assert sp.priority(oil_late) == (0, -181) and sp.priority(many_others) == (3, 5) and sp.priority(others_only) == (4, -4200)
    assert sp.priority(snoozed_oil) == (8, 0)                     # a snoozed item does not count


def test_a_reading_of_the_last_30_days_is_current_no_new_reading_is_asked():
    # truck #20 (owner, 19 Nov 2026): read 3 days ago 29 km short of its oil change; at ~90 km a day it has passed it since.
    # Drivers read the odometer once a month: the plan says the oil change is due now ("ครบระยะ (ประมาณ)"), not "read it again".
    recs = [{"item_key": "engine_oil", "done_date": "2026-09-20", "odometer_km": 588_276, "source": "bill"}]
    reads = [{"kind": "odometer", "end_date": "2026-09-20", "km": 588_276}, {"kind": "odometer", "end_date": "2026-11-16", "km": 598_247}]
    oil = lambda p: next(i for i in p["items"] if i["key"] == "engine_oil")          # noqa: E731
    p = sp.vehicle_plan(KM_TRUCK, group=sp.merge_groups(None)["S2"], records=recs, readings=reads, overrides=[], today=date(2026, 11, 19))
    o = oil(p)
    assert o["state"] == "soon" and o.get("est_due") and o["days_left"] == 0 and o["km_left"] < 0 and o["check_reason"] is None
    # the same truck read 45 days ago: the estimate alone is past the km -> read the odometer first (yellow), as before
    old = [{"kind": "odometer", "end_date": "2026-08-01", "km": 580_000}, {"kind": "odometer", "end_date": "2026-10-05", "km": 596_000}]
    p = sp.vehicle_plan(KM_TRUCK, group=sp.merge_groups(None)["S2"], records=recs, readings=old, overrides=[], today=date(2026, 11, 19))
    assert oil(p)["state"] == "check" and oil(p)["check_reason"] == "estimate"


def test_one_reading_lower_than_the_trucks_last_is_refused(monkeypatch):
    import pytest
    monkeypatch.setattr(sp, "_require", lambda: None)
    monkeypatch.setattr(sp, "_vehicles", lambda **kw: [{"id": VID, "vehicle_number": "9", "plate_number": "1ฒถ 8975"}])
    monkeypatch.setattr(sp.supabase, "select", lambda table, params: [{"km": 608_485, "end_date": "2026-11-19"}])
    saved = []
    monkeypatch.setattr(sp.supabase, "insert", lambda table, rows: saved.extend(rows) or rows)
    monkeypatch.setattr(sp, "today_th", lambda: date(2026, 11, 19))
    with pytest.raises(sp.InvalidPlan, match="น้อยกว่าเลขไมล์ล่าสุด"):
        sp.add_reading({"vehicle_id": VID, "kind": "odometer", "end_date": "2026-11-19", "km": "366876"})      # #52's figure, on #9
    assert saved == []
    sp.add_reading({"vehicle_id": VID, "kind": "odometer", "end_date": "2026-11-19", "km": "608600"})
    assert saved and saved[0]["km"] == 608_600


def test_oil_due_now_by_a_fresh_estimate_comes_before_a_truck_that_only_needs_reading():
    from app import service_plan as sp
    counts = {"overdue": 0, "check": 1, "soon": 1, "ok": 1}
    due_now = {"items": [{"key": "engine_oil", "state": "soon", "days_left": 0, "est_due": True}], "counts": counts}
    read_it = {"items": [{"key": "engine_oil", "state": "check", "days_left": 0}], "counts": counts}
    assert sorted([read_it, due_now], key=sp.priority) == [due_now, read_it]


def test_in_queue_lists_waiting_trucks_once(monkeypatch):
    from app import supabase
    seen = {}

    def fake(table, params):
        seen.update(table=table, status=params.get("status"))
        return [{"vehicle_id": "v1", "problem": "ถึงรอบบำรุง: น้ำมันเครื่อง", "request_date": "2026-11-24"},
                {"vehicle_id": "v1", "problem": "เบรกดัง", "request_date": "2026-11-25"}, {"vehicle_id": None, "problem": "x"}]
    monkeypatch.setattr(supabase, "select_all", fake)
    assert sp._in_queue() == {"v1": {"problem": "ถึงรอบบำรุง: น้ำมันเครื่อง", "since": "2026-11-24"}}
    assert seen == {"table": "repair_requests", "status": "eq.open"}


@pytest.mark.parametrize("line,big,small", [
    ("เปลี่ยนจารบีล้อ", "wheel_hub_grease", "wheel_grease"),
    ("จาระบีลูกปืนล้อ", "wheel_hub_grease", "wheel_grease"),
    ("ล้างจารบีล้อหน้า-หลัง", "wheel_hub_grease", "wheel_grease"),
    ("อัดจารบีล้อ", "wheel_grease", "wheel_grease"),           # pumped in at the nipples: the greasing of every point
    ("อัดจารบีทุกจุด", "wheel_grease", "wheel_grease"),
    ("ค่าอัดจาระบี", "wheel_grease", "wheel_grease"),
])
def test_a_big_trucks_wheel_grease_change_is_its_own_item(line, big, small):
    assert sp.classify_line(line, sp.BIG) == big
    assert sp.classify_line(line, sp.SMALL) == small


def test_wheel_hub_grease_comes_every_third_oil_change_on_big_trucks_only():
    b6 = {i["key"]: i for i in sp.effective_plan(sp.merge_groups(None)["B6"])}
    assert b6["wheel_hub_grease"]["interval_km"] == 60_000 and b6["wheel_hub_grease"]["interval_months"] == 18
    assert b6["wheel_hub_grease"]["label"] == "เปลี่ยนจารบีล้อ" and "wheel_grease" in b6
    assert "wheel_hub_grease" not in {i["key"] for i in sp.effective_plan(sp.merge_groups(None)["S2"])}


# ------------------------------------------------------------ measured km: the GPS box's nightly rows (owner, 7 Dec 2026)
def _night(day, km):
    return {"kind": "gps", "start_date": day.isoformat(), "end_date": day.isoformat(), "km": km, "notes": sp.GPS_NIGHTLY_NOTE}


def _kmfirst(km=10_000):
    return {**item(km=km, months=2.0), "cap_months": 6}


def test_gps_km_after_a_reading_counts_every_night_and_says_which_are_missing():
    read = date(2026, 10, 10)
    rows = [_night(read + timedelta(days=i), 150) for i in range(1, 11)]                      # 11/10 .. 20/10
    g = sp.gps_km_after(rows, read, date(2026, 10, 21))
    assert g == {"km": 1500, "through": date(2026, 10, 20), "missing": 0}
    assert sp.gps_km_after([_night(read, 200)] + rows, read, date(2026, 10, 21))["km"] == 1600    # the reading day: about half after it
    g = sp.gps_km_after([r for r in rows if r["end_date"] != "2026-10-15"], read, date(2026, 10, 21))
    assert g["km"] == 1350 and g["missing"] == 1
    across = {"kind": "gps", "start_date": "2026-10-09", "end_date": "2026-10-11", "km": 300, "notes": sp.GPS_NIGHTLY_NOTE}   # 3 days over the reading
    assert sp.gps_km_after([across], read, date(2026, 10, 12))["km"] == 150                  # 11/10 + half of the reading day
    hand = {"kind": "gps", "start_date": "2026-10-11", "end_date": "2026-10-20", "km": 999, "notes": "จากแอป GPS"}           # typed by hand: not nightly
    assert sp.gps_km_after([hand], read, date(2026, 10, 21)) is None
    assert sp.gps_km_after(rows, read - timedelta(days=400), date(2026, 10, 21)) is None                    # a reading too old to build on


def test_measured_km_can_turn_red_without_a_new_reading_but_a_missing_night_keeps_it_an_estimate():
    read = date(2026, 10, 1)
    odo = {"date": read, "km": 58_000}
    last = {"date": date(2026, 9, 1), "odometer_km": 50_000, "source": "manual"}
    full = sp.gps_km_after([_night(read + timedelta(days=i), 150) for i in range(1, 21)], read, TODAY)         # 2/10 .. 21/10: 3,000 km
    s = sp.item_status(_kmfirst(), last, 150.0, odo, TODAY, gps_after=full)
    assert s["km_basis"] == "gps" and s["km_since"] == 11_000 and s["state"] == "overdue" and s["due_by"] == "km"
    holes = sp.gps_km_after([_night(read + timedelta(days=i), 150) for i in range(1, 21) if i != 5], read, TODAY)
    s = sp.item_status(_kmfirst(), last, 150.0, odo, TODAY, gps_after=holes)
    assert s["km_basis"] == "estimate" and s["km_since"] == 11_000 and s["state"] in ("soon", "check")      # due, but not red
    s = sp.item_status(_kmfirst(), last, 150.0, odo, TODAY, km_trusted=False, gps_after=full)
    assert s["state"] != "overdue"                                                             # odd km data: check first, as before


def test_a_measured_truck_is_not_asked_to_read_its_odometer_when_the_groups_months_pass():
    read = date(2026, 8, 1)                                                                    # read 82 days ago: not fresh
    odo = {"date": read, "km": 50_500}
    last = {"date": date(2026, 7, 25), "odometer_km": 50_000, "source": "manual"}
    nights = sp.gps_km_after([_night(read + timedelta(days=i), 20) for i in range(1, 82)], read, TODAY)
    s = sp.item_status(_kmfirst(), last, 20.0, odo, TODAY, gps_after=nights)
    assert s["km_basis"] == "gps" and s["state"] != "check"
    s = sp.item_status(_kmfirst(), last, 20.0, odo, TODAY)
    assert s["state"] == "check" and s["check_reason"] == "months"                             # without the GPS: read the odometer


def test_two_weeks_of_nightly_gps_set_the_km_per_day_over_old_readings():
    odos = [{"kind": "odometer", "end_date": "2026-01-01", "km": 10_000}, {"kind": "odometer", "end_date": "2026-09-01", "km": 30_000}]
    nights = [_night(TODAY - timedelta(days=i), 150) for i in range(1, 15)]
    e = sp.estimate_km_per_day(odos + nights, TODAY)
    assert e["source"] == "gps" and e["value"] == 150 and "วัดจริง 14 คืน" in e["note"]
    assert sp.estimate_km_per_day(odos + nights[:13], TODAY)["source"] == "odometer"            # 13 nights: not yet


def test_a_zero_gps_rate_does_not_replace_the_odometer_rate():
    odos = [{"kind": "odometer", "end_date": "2026-01-01", "km": 10_000}, {"kind": "odometer", "end_date": "2026-09-01", "km": 30_000}]
    zeros = [_night(TODAY - timedelta(days=i), 0) for i in range(1, 20)]
    assert sp.estimate_km_per_day(odos + zeros, TODAY)["source"] == "odometer"



# ------------------------------------------------------- brake / clutch: two jobs on the big trucks (owner, 11 Dec 2026)
@pytest.mark.parametrize("text,big", [
    ("น้ำมันเบรคใหญ่", ["brake_fluid"]),                                         # a can of brake fluid
    ("น้ำมันเบรก ซูพรีม DOT-3 1L(ตรีเพชร)(ใหม่)-ZC", ["brake_fluid"]),
    ("เปลี่ยนถ่ายน้ำมันคลัตช์", ["clutch_fluid"]), ("น้ำมันคลัช", ["clutch_fluid"]), ("น้ำมันครัช", ["clutch_fluid"]),
    ("เปลี่ยนน้ำมันเบรกและน้ำมันคลัตช์", ["brake_fluid", "clutch_fluid"]),          # the Isuzu dealer
    ("น้ำมันเบรค+ครัช", ["brake_fluid", "clutch_fluid"]),                          # a shop's spelling
    ("น้ำมันเบรก / คลัตช์", ["brake_fluid", "clutch_fluid"]),                      # the old one job, recorded here before the split
    ("น้ำมันเบรก-คลัทช์", ["brake_fluid", "clutch_fluid"]),
    ("แม่ปั๊มคลัทช์ + น้ำมันเบรก", ["brake_fluid"]),                               # a clutch PART next to brake fluid: not the clutch fluid
    ("น้ำมันเบรก", ["brake_fluid"]), ("น้ำมันคลัตช์", ["clutch_fluid"]),            # the items' own names (a job recorded here)
    ("ค่าแรงซ่อม ไล่ลม", []),
])
def test_a_big_trucks_brake_and_clutch_fluid_are_two_items(text, big):
    assert sp.classify_items(text, sp.BIG) == big
    assert sp.classify_items(text, sp.SMALL) == (["brake_clutch_fluid"] if big else [])     # still one job on a D-Max / Revo


def test_a_full_air_brake_truck_has_no_brake_fluid():
    g = {"code": "B6", "rule_set": sp.BIG, "step_km": 20_000, "months_per_step": 6}
    keys = lambda v: [i["key"] for i in sp.effective_plan(g, [], v) if i["key"].endswith("_fluid")]
    assert keys({"make": "ISUZU", "model": "FVM 300"}) == ["clutch_fluid"]                 # #5 แก่งคอย: air brakes, a hydraulic clutch
    assert keys({"make": "HINO", "model": "Mega 500"}) == ["brake_fluid", "clutch_fluid"]
    assert keys({"make": "Hino", "model": None}) == ["brake_fluid", "clutch_fluid"]        # no model written: it has both
    assert keys({"make": "HINO", "model": "FM เบรกลม"}) == ["clutch_fluid"]
    assert keys({"make": "ISUZU", "model": "NLR"}) == ["brake_clutch_fluid"]            # the NLR: one job, the same bottle (owner, 11 Dec 2026)


def test_an_nlrs_brake_and_clutch_bills_count_for_its_one_item():
    g = {"code": "B4", "rule_set": sp.BIG, "step_km": 20_000, "months_per_step": 4}
    ev = {"id": "e", "vehicle_id": "v", "event_date": "2026-07-25", "mileage": 451_690, "source": "bill",
          "bill_line_items": [{"description": "เปลี่ยนน้ำมันเบรกและน้ำมันคลัตช์"}, {"description": "น้ำมันเบรก ซูพรีม DOT-3 1L", "quantity": 1}]}
    hits = sp.bill_hits([ev], {"v": sp.BIG})
    p = sp.vehicle_plan({"id": "v", "make": "ISUZU", "model": "NLR"}, group=g, records=hits, readings=[], overrides=[], today=date(2026, 12, 11))
    item = next(i for i in p["items"] if i["key"] == "brake_clutch_fluid")
    assert item["last_date"] == "2026-07-25" and not [i for i in p["items"] if i["key"] in ("brake_fluid", "clutch_fluid")]


def test_one_brake_and_clutch_line_is_still_one_fluid_in_the_fluid_job_count():
    # review, 11 Dec 2026: a small top-up visit (gear oil + "เบรค+ครัช") must stay เติม on a big truck, as on a small one
    lines = [{"description": "น้ำมันเกียร์", "quantity": 1, "unit": "ลิตร"}, {"description": "น้ำมันเบรค+ครัช", "quantity": 1}]
    for rule in (sp.SMALL, sp.BIG):
        assert [r["action"] for r in sp.bill_fluids(lines, "bill", rule)] == ["topup", "topup"], rule
    hits, tops = sp.bill_reads([{"id": "e", "vehicle_id": "v", "event_date": "2026-12-01", "source": "bill", "bill_line_items": lines}], {"v": sp.BIG})
    assert hits == [] and sorted(t["item_key"] for t in tops) == ["brake_fluid", "clutch_fluid", "gearbox_oil"]


def test_the_bill_page_reads_a_big_trucks_lines_as_the_plan_does():
    lines = [{"id": "l1", "description": "น้ำมันคลัช", "quantity": 2, "unit": "ลิตร"}]
    assert sp.event_fluids(lines, "bill", ready=True, rule_set=sp.BIG)["lines"]["l1"]["keys"] == ["clutch_fluid"]
    assert sp.event_fluids(lines, "bill", ready=True, rule_set=sp.SMALL)["lines"]["l1"]["keys"] == ["brake_clutch_fluid"]


# ------------------------------------------------------------ a job that is back and waits for its bill (owner, 22 Dec 2026)
def _due(key, state="overdue", days=-185, rule_set=None):
    return {"key": key, "label": sp.item_label(key, rule_set), "state": state, "days_left": days, "due_date": "2026-04-20", "snoozed_until": None,
            "km_left": None, "est_km_left": None}


def test_the_items_a_job_names_are_read_from_its_text():
    items = [_due("engine_oil"), _due("engine_filter"), _due("engine_flush", "unknown", None), _due("air_filter")]
    assert sp.job_item_keys(["ถึงรอบบำรุง: น้ำมันเครื่อง, กรองน้ำมันเครื่อง"], items) == {"engine_oil", "engine_filter"}
    # "กรองน้ำมันเครื่อง" holds the words "น้ำมันเครื่อง": the filter alone is not an oil change
    assert sp.job_item_keys(["ถึงรอบบำรุง: กรองน้ำมันเครื่อง"], items) == {"engine_filter"}
    assert sp.job_item_keys(["ฝากระโปรงปิดไม่สนิท"], items) == set()
    assert sp.job_item_keys(["เบรกไม่อยู่, กรองอากาศ", "ถึงรอบบำรุง: น้ำมันเครื่อง"], items) == {"engine_oil", "air_filter"}      # two jobs of one truck, an item added to a repair
    # free text is never guessed at: a leak is not an oil change
    assert sp.job_item_keys(["น้ำมันเครื่องรั่ว", "เปลี่ยนถ่ายน้ำมันเครื่อง"], items) == set()
    assert sp.job_item_keys([None, ""], items) == set()


def test_a_job_names_an_item_by_the_trucks_own_label():
    small = [_due("wheel_grease", rule_set=sp.SMALL)]              # "ตรวจเช็คลูกปืนล้อ" on the small trucks
    assert sp.job_item_keys(["ถึงรอบบำรุง: ตรวจเช็คลูกปืนล้อ"], small) == {"wheel_grease"}
    assert sp.job_item_keys(["ถึงรอบบำรุง: อัดจารบีทุกจุด"], small) == set()          # the big trucks' name for it: not this truck's item
    nlr = [_due("brake_clutch_fluid"), _due("fuel_filter")]        # labels with a slash stay whole
    assert sp.job_item_keys(["ถึงรอบบำรุง: น้ำมันเบรก / คลัตช์, กรองโซล่า / กรองดักน้ำ"], nlr) == {"brake_clutch_fluid", "fuel_filter"}


def test_a_job_back_and_waiting_for_its_bill_marks_what_it_did_and_nothing_else():
    plan = {"items": [_due("engine_oil"), _due("engine_filter"), _due("air_filter", "overdue", -30), _due("coolant", "ok", 200)]}
    job = {"since": "2026-12-21", "by": None, "problems": ["ถึงรอบบำรุง: น้ำมันเครื่อง, กรองน้ำมันเครื่อง"]}
    out = sp.mark_waiting_bill(plan, job)
    assert out == {"since": "2026-12-21", "by": None, "items": ["engine_oil", "engine_filter"]}
    assert [i["key"] for i in plan["items"] if i["waiting_bill"]] == ["engine_oil", "engine_filter"]
    assert [i["state"] for i in plan["items"]] == ["overdue", "overdue", "overdue", "ok"]      # nothing is recorded as done: the bill does that
    # no such job: nothing is marked
    plain = {"items": [_due("engine_oil")]}
    assert sp.mark_waiting_bill(plain, None) is None and plain["items"][0]["waiting_bill"] is False
    # an item that is not due is not marked, even if the job names it
    fine = {"items": [_due("engine_oil", "ok", 50)]}
    assert sp.mark_waiting_bill(fine, job)["items"] == [] and fine["items"][0]["waiting_bill"] is False


def test_what_waits_for_its_bill_is_not_urgent_and_not_reminded():
    row = {"id": VID, "has_plan": True, "vehicle_number": "48", "plate_number": "1ฒฬ 4880", "counts": {"overdue": 2, "check": 0, "soon": 0, "ok": 0},
           "items": [_due("engine_oil"), _due("engine_filter")]}
    assert sp.priority(row)[0] == 0                                   # engine oil overdue: on top
    sp.mark_waiting_bill(row, {"since": "2026-12-21", "by": None, "problems": ["ถึงรอบบำรุง: น้ำมันเครื่อง, กรองน้ำมันเครื่อง"]})
    assert sp.priority(row)[0] == 8                                   # done, bill to come: with the trucks that need nothing
    found = sp.collect_reminders([row], date(2026, 12, 22), 14, ["engine_oil", "engine_filter"])
    assert [x["waiting_bill"] for x in found] == [True, True]         # still listed for the job card on the repair board ...
    assert "น้ำมันเครื่อง" not in sp.reminder_text(found, date(2026, 12, 22), 14)      # ... but nobody is reminded
    # one item of the two in the job: the other stays red and is reminded
    row["items"][1]["waiting_bill"] = False
    assert sp.priority(row)[0] == 4
    assert "กรองน้ำมันเครื่อง" in sp.reminder_text(sp.collect_reminders([row], date(2026, 12, 22), 14, ["engine_oil", "engine_filter"]), date(2026, 12, 22), 14)


def test_the_trucks_with_a_job_waiting_for_its_bill(monkeypatch):
    rows = [{"vehicle_id": VID, "problem": "ถึงรอบบำรุง: น้ำมันเครื่อง", "fixed_by": "อู่ช่างเก่ง", "fixed_date": "2026-12-21"},
            {"vehicle_id": VID, "problem": "เบรกไม่อยู่", "fixed_by": "ซ่อมในโรงงาน", "fixed_date": "2026-12-19"},
            {"vehicle_id": None, "problem": "รถที่ยังไม่ได้เลือก", "fixed_by": None, "fixed_date": "2026-12-20"}]
    asked = {}

    def select_all(table, params):
        asked.update(table=table, **params)
        return rows

    monkeypatch.setattr(sp.supabase, "select_all", select_all)
    assert sp._awaiting_bill() == {VID: {"since": "2026-12-21", "by": "อู่ช่างเก่ง", "problems": ["ถึงรอบบำรุง: น้ำมันเครื่อง", "เบรกไม่อยู่"]}}
    assert (asked["table"], asked["status"]) == ("repair_requests", "eq.awaiting_bill") and "vehicle_id" not in asked
    sp._awaiting_bill(VID)
    assert asked["vehicle_id"] == f"eq.{VID}"


# ------------------------------------------------ the air dryer of the full-air brake truck (owner, 24 Dec 2026)
def test_the_air_dryer_is_every_100000_km_on_the_full_air_brake_truck_only():
    g = {"code": "B6", "rule_set": sp.BIG, "step_km": 20_000, "months_per_step": 6}
    plan = lambda v: {i["key"]: i for i in sp.effective_plan(g, [], v)}
    fvm = plan({"make": "ISUZU", "model": "FVM 300"})                                      # #5 แก่งคอย, the 10-wheeler
    assert fvm["air_dryer"]["interval_km"] == 100_000 and fvm["air_dryer"]["label"] == "แอร์ดรายเยอร์"
    assert [k for k in fvm if k.endswith("_fluid") or k == "air_dryer"] == ["clutch_fluid", "air_dryer"]      # where its brake fluid would be
    assert "air_dryer" in plan({"make": "HINO", "model": "FM เบรกลม"})
    for other in ({"make": "HINO", "model": "Mega 500"}, {"make": "ISUZU", "model": "NLR"}, {"make": "Hino", "model": None}, None):
        assert "air_dryer" not in plan(other)
    assert "air_dryer" not in sp.DEFAULT_KM[sp.SMALL]
    assert "air_dryer" not in {i["key"] for i in sp.effective_plan(S2, [], {"make": "ISUZU", "model": "D-Max 2.5"})}
    assert next(i for i in sp.rule_set_items(sp.BIG) if i["key"] == "air_dryer")["only_for"] == "รถเบรกลมล้วน (FVM) เท่านั้น"


@pytest.mark.parametrize("text, hit", [
    ("แอร์ดรายเยอร์", True),                                           # the owner's word = the item's own name
    ("ชุดซ่อมแอร์ดรายเออร์ (ชุดใหญ่)(ตรีเพชร)(ใหม่)-ZC", True),          # the Isuzu dealer's part line (#5, 22 Dec 2026)
    ("เปลี่ยน หรือ ถอด-ติดตั้งกรองดักความชื้น", True),                  # ... and its labour line
    ("ไส้กรองแอร์ดรายเออร์", True), ("เปลี่ยนดรายเออร์ลม", True), ("Air Dryer cartridge", True),
    ("ดรายเออร์แอร์", False),                                          # the air conditioner's drier: another part
    ("สายน้ำมันตูดไดร์", False), ("ไดร์สตาร์ท", False), ("กรองดักน้ำ", False), ("กรองแอร์", False),
])
def test_air_dryer_lines_on_a_bill(text, hit):
    assert ("air_dryer" in sp.classify_items(text, sp.BIG)) is hit
    assert "air_dryer" not in sp.classify_items(text, sp.SMALL)          # a small truck has no brake air


def test_the_air_dryer_on_the_dealers_bill_counts_from_that_bill():
    vid = "t5"
    events = [{"id": "e1", "vehicle_id": vid, "event_date": "2026-12-22", "mileage": 520_135, "source": "bill", "bill_line_items": [
        {"description": "เปลี่ยน หรือ ถอด-ติดตั้งกรองดักความชื้น"}, {"description": "ชุดซ่อมแอร์ดรายเออร์ (ชุดใหญ่)(ตรีเพชร)(ใหม่)-ZC"},
        {"description": "ลูกสูบดรายเออร์(อีซูซุ)(ใหม่)-ZC"}]}]
    hits, _tops = sp.bill_reads(events, {vid: sp.BIG})
    assert [(h["item_key"], h["done_date"], h["odometer_km"]) for h in hits] == [("air_dryer", "2026-12-22", 520_135)]     # once, not per line
    g = sp.merge_groups(None)["B6"]
    p = sp.vehicle_plan({"id": vid, "make": "ISUZU", "model": "FVM 300"}, group=g, records=hits, readings=[], overrides=[], today=date(2026, 12, 24))
    item = next(i for i in p["items"] if i["key"] == "air_dryer")
    assert item["state"] == "ok" and item["last_date"] == "2026-12-22" and item["due_km"] == 620_135
