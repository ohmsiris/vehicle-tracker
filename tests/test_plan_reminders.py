from datetime import date

import pytest

from app import service_plan as sp

TODAY = date(2026, 10, 24)
VID = "11111111-1111-1111-1111-111111111111"
S2 = sp.merge_groups(None)["S2"]


def oil(months=2.0, km=10_000):
    return {"key": "engine_oil", "label": "น้ำมันเครื่อง", "group": "x", "interval_km": km, "interval_months": months}


def rec(key, when, odo=None):
    return {"item_key": key, "done_date": when, "odometer_km": odo, "source": "manual"}


# ------------------------------------------------------------ the calculator
def test_progress_is_how_much_of_the_interval_is_used():
    s = sp.item_status(oil(), {"date": date(2026, 9, 24), "source": "manual"}, None, None, TODAY)        # 30 of 60 days
    assert s["progress"] == pytest.approx(0.49, abs=0.02) and s["state"] == "ok"
    over = sp.item_status(oil(), {"date": date(2026, 8, 1), "source": "manual"}, None, None, TODAY)
    assert over["progress"] > 1 and over["state"] == "overdue"
    assert sp.item_status(oil(), None, None, None, TODAY)["progress"] is None


def test_real_km_can_use_up_more_of_the_interval_than_time_has():
    odo = {"date": TODAY, "km": 59_000}
    s = sp.item_status(oil(months=6), {"date": date(2026, 10, 1), "odometer_km": 50_000, "source": "manual"}, None, odo, TODAY)
    assert s["progress"] == 0.9 and s["km_left"] == 1000


def test_without_real_distance_km_left_is_an_estimate_from_the_group():
    s = sp.item_status(oil(), {"date": date(2026, 10, 4), "source": "manual"}, None, None, TODAY, est_kmpd=164.5)      # 20 days
    assert s["km_left"] is None and s["est_km_since"] == 3290 and s["est_km_left"] == 6710


def test_the_coming_close_window_is_adjustable():
    last = {"date": date(2026, 9, 1), "source": "manual"}                  # due 2026-11-01: 8 days away
    assert sp.item_status(oil(), last, None, None, TODAY, soon_days=10)["state"] == "soon"
    assert sp.item_status(oil(), last, None, None, TODAY, soon_days=5)["state"] == "ok"
    assert sp.SOON_DAYS == 10


# ----------------------------------------------------------------- snoozing
def plan(snoozes=None, today=TODAY, records=None):
    records = records if records is not None else [rec("engine_oil", "2026-09-01")]                 # due 2026-11-01
    return sp.vehicle_plan({"id": VID, "odometer_broken": True}, group=S2, records=records, readings=[], overrides=[], today=today, snoozes=snoozes)      # the time rule: these tests are about the reminders


def item(p, key="engine_oil"):
    return next(i for i in p["items"] if i["key"] == key)


def test_a_snooze_marks_the_item_until_its_date():
    p = plan({"engine_oil": {"until": "2026-10-30", "for_due": "2026-11-01"}})
    assert item(p)["snoozed_until"] == "2026-10-30" and item(p)["snooze_ended"] is None


def test_an_ended_snooze_is_remembered_for_the_reminder_key():
    p = plan({"engine_oil": {"until": "2026-10-20", "for_due": "2026-11-01"}})
    assert item(p)["snoozed_until"] is None and item(p)["snooze_ended"] == "2026-10-20"


def test_a_snooze_for_an_old_due_date_no_longer_applies():
    p = plan({"engine_oil": {"until": "2026-12-30", "for_due": "2026-09-01"}})              # the oil was changed since
    assert item(p)["snoozed_until"] is None and item(p)["snooze_ended"] is None


def test_clean_snooze():
    row = sp.clean_snooze({"vehicle_id": VID, "item_key": "engine_oil", "days": "7"}, today=TODAY)
    assert row == {"vehicle_id": VID, "item_key": "engine_oil", "until": "2026-10-31"}
    for bad in ({"days": 0}, {"days": 91}, {"days": "x"}, {"item_key": "nope"}, {"vehicle_id": "x"}):
        with pytest.raises(sp.InvalidPlan):
            sp.clean_snooze({"vehicle_id": VID, "item_key": "engine_oil", "days": 3, **bad}, today=TODAY)


# --------------------------------------------------------------- reminders
def row(**kw):
    p = plan(**kw)
    return {"id": VID, "plate_number": "1ฒถ 8966", "vehicle_number": "1", "branch": "สระบุรี", **p}


def collect(rows, today=TODAY, soon=10, items=("engine_oil",)):
    return sp.collect_reminders(rows, today, soon, list(items))


def test_the_stages_are_soon_then_due_then_overdue():
    assert collect([row(today=date(2026, 10, 20))], today=date(2026, 10, 20)) == []      # due 2026-11-01: 12 days away, not yet
    soon = collect([row(today=date(2026, 10, 24))])[0]
    assert soon["stage"] == "soon" and soon["days_left"] == 8 and soon["truck"] == "#1 1ฒถ 8966"
    due = collect([row(today=date(2026, 11, 1))], today=date(2026, 11, 1))[0]
    assert due["stage"] == "due" and due["days_left"] == 0
    over = collect([row(today=date(2026, 11, 4))], today=date(2026, 11, 4))[0]
    assert over["stage"] == "overdue" and over["days_left"] == -3


def test_the_window_edges_are_ten_days_then_zero():
    assert collect([row(today=date(2026, 10, 22))], today=date(2026, 10, 22))[0]["days_left"] == 10          # exactly 10: in
    assert collect([row(today=date(2026, 10, 21))], today=date(2026, 10, 21)) == []                          # 11: out


def test_each_stage_has_its_own_key_and_overdue_repeats_every_three_days():
    keys = {}
    for d in (date(2026, 10, 24), date(2026, 11, 1), date(2026, 11, 2), date(2026, 11, 3), date(2026, 11, 4), date(2026, 11, 5), date(2026, 11, 6), date(2026, 11, 7)):
        keys[d] = collect([row(today=d)], today=d)[0]["key"]
    assert keys[date(2026, 10, 24)].endswith(":2026-11-01:soon") and keys[date(2026, 11, 1)].endswith(":due")
    assert keys[date(2026, 11, 2)] == keys[date(2026, 11, 3)] != keys[date(2026, 11, 4)]                   # one nudge per three days
    assert keys[date(2026, 11, 4)] == keys[date(2026, 11, 5)] == keys[date(2026, 11, 6)] != keys[date(2026, 11, 7)]


def test_snoozed_items_are_left_out_and_come_back_with_a_new_key():
    during = row(snoozes={"engine_oil": {"until": "2026-10-30", "for_due": "2026-11-01"}})
    assert collect([during]) == []
    after = row(snoozes={"engine_oil": {"until": "2026-10-20", "for_due": "2026-11-01"}})
    got = collect([after])[0]
    assert got["key"].endswith(":soon:s2026-10-20")                                                       # so a "soon" already sent is sent again


def test_only_the_chosen_items_and_known_items_are_reminded():
    r = row(records=[rec("engine_oil", "2026-09-01"), rec("gearbox_oil", "2026-02-01")])
    assert [x["item_key"] for x in collect([r], items=("engine_oil", "gearbox_oil"))] == ["gearbox_oil", "engine_oil"]       # overdue first
    assert [x["item_key"] for x in collect([r])] == ["engine_oil"]
    never = row(records=[])
    assert collect([never]) == []                                                                         # nothing is known about it


def test_the_message():
    rows = [row(today=date(2026, 11, 1)), {**row(today=date(2026, 11, 1)), "id": "2", "plate_number": "84-2682", "vehicle_number": "27"}]
    rows[1]["items"] = [{**rows[1]["items"][0], "days_left": -3, "state": "overdue", "due_date": "2026-10-29", "est_km_left": -480, "km_left": None}]
    rows[0]["items"] = [{**rows[0]["items"][0], "est_km_left": 0}]
    found = collect(rows, today=date(2026, 11, 1))
    text = sp.reminder_text(found, date(2026, 11, 1), 10)
    assert text.splitlines()[0] == "เตือนรอบซ่อมบำรุงรถ · 1 พ.ย. 2569"
    assert "ครบกำหนดวันนี้ (1)" in text and "• #1 1ฒถ 8966 — น้ำมันเครื่อง · เหลือ ≈ 0 กม." in text
    assert "เลยกำหนดแล้ว (1)" in text and "• #27 84-2682 — น้ำมันเครื่อง · เลย 3 วัน · เกิน ≈ 480 กม." in text


def test_as_of_is_today_or_a_bounded_future_day():
    assert sp.parse_as_of("", today=TODAY) is None and sp.parse_as_of("2026-10-24", today=TODAY) is None
    assert sp.parse_as_of("2026-12-31", today=TODAY) == date(2026, 12, 31)
    for bad in ("2026-10-23", "2028-12-31", "junk"):
        with pytest.raises(sp.InvalidPlan):
            sp.parse_as_of(bad, today=TODAY)


def test_reminder_settings_are_validated():
    assert sp.clean_reminder_settings({"soon_days": "14", "enabled": False, "items": ["engine_oil", "engine_oil", "coolant"]}) == {
        "plan_soon_days": 14, "plan_reminders": False, "plan_remind_items": ["engine_oil", "coolant"]}
    for bad in ({"soon_days": 0}, {"soon_days": 99}, {"soon_days": "x"}, {"items": ["nope"]}, {"items": "engine_oil"}):
        with pytest.raises(sp.InvalidPlan):
            sp.clean_reminder_settings(bad)


# ----------------------------------------- scheduled items get done WITH the oil change
def bundle_row(oil_done, flush_done, flush_months=12, today=TODAY):
    r = row(records=[rec("engine_oil", oil_done), rec("engine_flush", flush_done)], today=today)
    return r


def test_an_item_that_would_fall_due_before_the_next_oil_change_is_added_to_the_oil_reminder():
    # oil done 2026-09-01 -> due 2026-11-01 (8 days away on 10-24); the flush is due 2026-11-25 = 32 days away: before the NEXT oil change (11-01 + 2 months)
    r = bundle_row("2026-09-01", "2025-11-25")
    got = {x["item_key"]: x for x in collect([r], items=("engine_oil", "engine_flush"))}
    assert set(got) == {"engine_oil", "engine_flush"}
    assert got["engine_flush"]["together"] is True and got["engine_flush"]["stage"] == "soon" and got["engine_flush"]["days_left"] == 32
    assert "together" not in got["engine_oil"]
    text = sp.reminder_text(list(got.values()), TODAY, 10)
    assert "ฟลัชชิ่งน้ำมันเครื่อง" in text and "ทำพร้อมน้ำมันเครื่อง" in text


def test_an_item_further_away_than_the_next_oil_change_waits_for_a_later_one():
    r = bundle_row("2026-09-01", "2026-03-01")                  # flush due 2027-03-01: months away
    assert [x["item_key"] for x in collect([r], items=("engine_oil", "engine_flush"))] == ["engine_oil"]


def test_nothing_is_added_when_the_oil_change_is_not_coming_up_yet():
    r = bundle_row("2026-10-15", "2025-11-25", today=date(2026, 10, 24))          # oil due 12-15: 52 days away, outside the 10-day window
    assert collect([r], items=("engine_oil", "engine_flush")) == []


def test_it_only_travels_with_the_oil_change_if_the_oil_change_is_reminded_about():
    r = bundle_row("2026-09-01", "2025-11-25")
    assert collect([r], items=("engine_flush",)) == []


def test_a_snoozed_or_unstarted_item_is_not_added():
    r = row(records=[rec("engine_oil", "2026-09-01")])                             # the flush has no starting date
    assert [x["item_key"] for x in collect([r], items=("engine_oil", "engine_flush"))] == ["engine_oil"]


def test_old_reading_without_measured_rate_counts_group_km_per_day():
    """#26, 18/12/2026: one bill reading at the oil change 6 months back, no GPS, no other reading. It showed
    "เหลือ ≈ 20,000 กม." (nothing driven since). The days after the reading go by the group's km per day, as "about"."""
    from datetime import date
    from app.service_plan import item_status
    item = {"key": "engine_oil", "label": "น้ำมันเครื่อง", "group": "engine", "interval_km": 20000, "interval_months": 6, "cap_months": 6}
    last = {"date": date(2026, 6, 18), "odometer_km": 503368, "source": "bill"}
    odo = {"date": date(2026, 6, 18), "km": 503368}
    s = item_status(item, last, None, odo, date(2026, 12, 18), est_kmpd=100.0)
    assert s["km_left"] is None and s["km_basis"] is None
    assert s["est_km_left"] == 20000 - 100 * 183 and s["read_km_left"] == 20000
    same_day = item_status(item, last, None, odo, date(2026, 6, 18), est_kmpd=100.0)      # read today: the real figure stays
    assert same_day["km_left"] == 20000
