"""A compressor that WAS overhauled, but nobody wrote the date (owner, 30 Dec 2026: the MYCOM pond machine, "it was done last year and
noone recorded it ... I'd like it so that in 3 oil changes then we overhaul"). The owner sets "overhaul in N oil changes" on the machine;
it is counted in running hours from the oil change it was set at, and stands until an overhaul is logged."""
import sys
from datetime import date
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import machine_plan as mp
from app import machinery as mc
from app.machinery import InvalidMachinery
from tests.test_machine_visits import M1, FakeDb, supabase

TODAY = date(2026, 12, 30)
MYCOM = {"id": M1, "name": "เครื่องบ่อซอง MYCOM 30 ตัน", "kind": "บ่อซอง", "branch": "สระบุรี", "hours_per_day": 24, "days_per_week": 6, "never_overhauled": False}
PLAN3 = {"rounds": 3, "hours": 12000.0, "from": "2026-12-30", "meter": 0.0}
SONG = mp.merge_programs([])[mp.SONG]


def ev(key, day, hours_at=None, n=1):
    return {"id": f"e{n}", "machine_id": M1, "job_key": key, "event_date": day, "hours_at": hours_at, "summary": mp.JOB_BY_KEY[key]["name"], "created_at": f"2026-12-30T06:30:{n:02d}"}


TODAYS_VISIT = [ev("oil", "2026-12-30", 0, 1), ev("check12k", "2026-12-30", 0, 2), ev("headwash", "2026-12-30", 0, 3)]


def chart(machine, events, today=TODAY):
    return mp.plan_for_machine(machine, SONG, events, [], today, with_chart=True)


def row(plan, key):
    return next(r for r in plan["chart"]["rows"] if r["key"] == key)


# ------------------------------------------------------------------------------------------------------------- the rule
def test_overhaul_in_3_oil_changes_lands_on_the_third_round_and_is_not_red():
    plan = chart({**MYCOM, "overhaul_plan": PLAN3}, TODAYS_VISIT)
    r = row(plan, "overhaul")
    assert r["state"] == "ok" and r["last_date"] is None                                   # no date is made up for last year's overhaul
    assert r["set_round"] == {"rounds": 3, "from": "2026-12-30", "hours": 12000.0}
    assert r["cells"][:5] == [None, None, None, "due", None]                               # not the next oil change, not the 2nd: the 3rd
    assert r["due_date"] == plan["chart"]["columns"][3]["date"] == "2028-08-04" and plan["chart"]["columns"][3]["hours"] == 12000
    assert plan["counts"]["late"] == 0
    job = next(j for j in plan["jobs"] if j["key"] == "overhaul")
    assert job["hours"] == 24000 and job["hours_left"] == 12000                            # the program's own interval is untouched


def test_without_it_the_same_machine_is_red_as_never_overhauled():
    plan = chart({**MYCOM, "never_overhauled": True}, TODAYS_VISIT)
    assert row(plan, "overhaul")["cells"][1] == "never" and plan["counts"]["late"] == 1


def test_it_counts_down_with_the_hour_meter_and_goes_late_when_passed():
    m = {**MYCOM, "overhaul_plan": PLAN3}
    later = chart(m, [*TODAYS_VISIT, ev("oil", "2027-07-12", 4000, 9)], date(2027, 7, 12))
    r = row(later, "overhaul")
    assert r["cells"][:4] == [None, None, "due", None]                                     # one oil change done: two to go
    job = next(j for j in later["jobs"] if j["key"] == "overhaul")
    assert job["hours_left"] == 8000 and not job["hours_estimated"]
    passed = chart(m, [*TODAYS_VISIT, ev("oil", "2028-08-04", 12000, 9)], date(2028, 11, 1))
    assert row(passed, "overhaul")["state"] == "late"


def test_an_overhaul_logged_afterwards_takes_over_and_the_next_one_is_a_full_interval_away():
    m = {**MYCOM, "overhaul_plan": PLAN3}
    plan = chart(m, [*TODAYS_VISIT, ev("overhaul", "2028-08-04", 12000, 9), ev("oil", "2028-08-04", 12000, 10)], date(2028, 8, 5))
    r = row(plan, "overhaul")
    assert r["set_round"] is None and r["last_date"] == "2028-08-04" and r["cells"][0] == "done"
    assert next(j for j in plan["jobs"] if j["key"] == "overhaul")["hours_left"] > 23900
    # an OLD overhaul report (dated before the day the round was set) does not undo what the owner set
    old = chart(m, [*TODAYS_VISIT, ev("overhaul", "2025-06-01", None, 9)])
    assert row(old, "overhaul")["set_round"] and row(old, "overhaul")["last_date"] == "2025-06-01" and row(old, "overhaul")["cells"][3] == "due"


def test_only_the_overhaul_reads_it():
    plan = chart({**MYCOM, "overhaul_plan": PLAN3}, TODAYS_VISIT)
    assert all(r["set_round"] is None for r in plan["chart"]["rows"] if r["key"] != "overhaul")
    assert row(plan, "check12k")["cells"][0] == "done"                                     # the ลิ้น / สปริง check of today stays what it was


def test_what_n_oil_changes_is_stored_as():
    assert mp.overhaul_plan_from("3", 4000, ev("oil", "2026-12-30", 0), TODAY) == PLAN3
    assert mp.overhaul_plan_from(2, 4000, ev("oil", "2026-12-28"), TODAY) == {"rounds": 2, "hours": 8000.0, "from": "2026-12-28", "meter": None}
    assert mp.overhaul_plan_from(1, 4000, None, TODAY)["from"] == "2026-12-30"             # no oil change on record: from today
    assert mp.overhaul_plan_from("", 4000, None, TODAY) is None and mp.overhaul_plan_from(0, 4000, None, TODAY) is None
    for bad, oil in ((2.5, 4000), (3, None), (99, 4000), ("x", 4000)):
        with pytest.raises(InvalidMachinery):
            mp.overhaul_plan_from(bad, oil, None, TODAY)


# ------------------------------------------------------------------------------------------------------------- saving
@pytest.fixture
def db(monkeypatch):
    fake = FakeDb()
    fake.t["machines"] = [{**MYCOM, "never_overhauled": True, "active": True, "overhaul_plan": None}]
    for name in ("select", "select_all", "insert", "update", "delete"):
        monkeypatch.setattr(supabase, name, getattr(fake, name))
    monkeypatch.setattr(mc, "has_v9", lambda: True)
    monkeypatch.setattr(mc, "has_v33", lambda: True)
    monkeypatch.setattr(mp, "has_v34", lambda: True)
    return fake


def test_setting_it_counts_from_the_last_oil_change_and_unticks_never_overhauled(db):
    day1, day2 = date(2026, 1, 10), date(2026, 7, 23)                                      # past days: a report may not be dated in the future
    mp.jobs_done(M1, {"done_date": "2026-01-10", "job_keys": ["oil", "check12k"], "hours_at": 0}, day1)
    first = {"rounds": 3, "hours": 12000.0, "from": "2026-01-10", "meter": 0.0}
    assert mp.set_overhaul_round(M1, {"rounds": "3"}, day1)["overhaul_plan"] == first
    m = db.t["machines"][0]
    assert m["overhaul_plan"] == first and m["never_overhauled"] is False
    assert row(mp.machine_plan(M1, day1)["plan"], "overhaul")["cells"][:4] == [None, None, None, "due"]
    # saving the machine's form again with the same number, months later, does not move the count
    mp.jobs_done(M1, {"done_date": "2026-07-23", "job_keys": ["oil"], "hours_at": 4000}, day2)
    assert mp.set_overhaul_round(M1, {"rounds": 3}, day2)["overhaul_plan"] == first
    assert row(mp.machine_plan(M1, day2)["plan"], "overhaul")["cells"][:4] == [None, None, "due", None]
    # a new number is counted from the latest oil change
    assert mp.set_overhaul_round(M1, {"rounds": 1}, day2)["overhaul_plan"] == {"rounds": 1, "hours": 4000.0, "from": "2026-07-23", "meter": 4000.0}
    # blank takes it off
    assert mp.set_overhaul_round(M1, {"rounds": ""}, day2)["overhaul_plan"] is None and db.t["machines"][0]["overhaul_plan"] is None


def test_logging_the_overhaul_uses_it_up_and_ticking_never_overhauled_takes_it_off(db):
    day1, day2 = date(2026, 1, 10), date(2026, 7, 23)
    mp.jobs_done(M1, {"done_date": "2026-01-10", "job_keys": ["oil"], "hours_at": 0}, day1)
    mp.set_overhaul_round(M1, {"rounds": 3}, day1)
    mp.jobs_done(M1, {"done_date": "2025-06-01", "job_keys": ["overhaul"]}, day1)             # an old overhaul typed in later: the set round stays
    assert db.t["machines"][0]["overhaul_plan"]["rounds"] == 3
    mp.jobs_done(M1, {"done_date": "2026-07-23", "job_keys": ["overhaul", "oil"], "hours_at": 4000}, day2)
    assert db.t["machines"][0]["overhaul_plan"] is None                                    # done: the plan counts from this report again
    db.t["machines"][0]["overhaul_plan"] = {"rounds": 3, "hours": 12000.0, "from": "2026-07-24", "meter": None}
    mc.edit_machine(M1, {"never_overhauled": True})
    assert db.t["machines"][0]["overhaul_plan"] is None and db.t["machines"][0]["never_overhauled"] is True


def test_before_the_column_exists_it_says_which_file_to_run(db):
    del db.t["machines"][0]["overhaul_plan"]
    with pytest.raises(InvalidMachinery, match="schema_v154"):
        mp.set_overhaul_round(M1, {"rounds": 3}, TODAY)
    assert mp.machine_plan(M1, TODAY)["plan"]["counts"]["late"] == 1                       # and the page still opens as before
