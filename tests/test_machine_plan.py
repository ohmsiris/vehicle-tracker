import sys
from datetime import date
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import machine_plan as mp
from app import machinery as mc

TODAY = date(2026, 10, 30)
M = {"id": "m1", "name": "เครื่อง 1", "kind": "เครื่อง", "number": 1}
SONG = {"id": "m6", "name": "ซอง", "kind": "บ่อซอง"}
PROGRAMS = mp.merge_programs([])


def ev(key, day, **kw):
    return {"id": f"e-{key}-{day}", "machine_id": "m1", "job_key": key, "event_date": day, "created_at": day, **kw}


def plan(machine=M, events=(), readings=(), programs=None, today=TODAY, chart=False):
    programs = programs or PROGRAMS
    return mp.plan_for_machine(machine, programs[mp.program_code_for(machine, programs)], list(events), list(readings), today, with_chart=chart)


def status(key, events, machine=M, readings=(), programs=None, today=TODAY):
    p = plan(machine, events, readings, programs, today)
    return next(j for j in p["jobs"] if j["key"] == key), p


# ----------------------------------------------------------------- dates and rates
def test_add_months_keeps_the_day_or_the_end_of_a_short_month():
    assert mp.add_months(date(2026, 3, 4), 3) == date(2026, 6, 4)
    assert mp.add_months(date(2026, 8, 31), 6) == date(2027, 2, 28)
    assert mp.add_months(date(2026, 11, 15), 3) == date(2027, 2, 15)


def test_running_rate_is_assumed_until_two_readings_a_week_apart_exist():
    assert mp.machine_rate(M, [])["per_day"] == 24
    assert mp.machine_rate(SONG, [])["per_day"] == pytest.approx(24 * 6 / 7)
    assert mp.machine_rate({**M, "hours_per_day": 20, "days_per_week": 6}, [])["per_day"] == pytest.approx(20 * 6 / 7)
    idle = mp.machine_rate({**SONG, "hours_per_day": 0}, [])                  # พักใช้งาน: 0 hours a day, never due by hours
    assert idle["per_day"] == 0 and idle["assumed"] == "พักใช้งาน (0 ชม./วัน)"
    assert mp.interval_days({"months": 12, "hours": 4000}, 0.0) == pytest.approx(12 * mp.DAYS_PER_MONTH)
    close = [{"read_on": "2026-10-01", "hours": 1000}, {"read_on": "2026-10-04", "hours": 1072}]
    assert mp.machine_rate(M, close)["source"] == "สมมติ"                      # only 3 days apart
    real = [{"read_on": "2026-10-01", "hours": 1000}, {"read_on": "2026-10-11", "hours": 1200}]
    r = mp.machine_rate(M, real)
    assert r["per_day"] == 20 and r["source"] == "มิเตอร์"


def test_hours_now_is_the_last_reading_plus_the_running_since():
    readings = [{"read_on": "2026-10-20", "hours": 5000}, {"read_on": "2026-10-10", "hours": 4800}]
    now = mp.hours_now(readings, 20, TODAY)
    assert now["hours"] == 5200 and now["estimated"] and now["read_on"] == "2026-10-20"
    assert mp.hours_now([], 20, TODAY) is None


# ------------------------------------------------------------------- job states
def test_a_month_job_is_ok_soon_or_late():
    assert status("condenser", [ev("condenser", "2026-09-30")])[0]["state"] == "ok"            # a year
    soon = status("condenser", [ev("condenser", "2025-11-05")])[0]
    assert soon["state"] == "soon" and soon["due_date"] == "2026-11-05" and soon["days_left"] == 6
    late = status("condenser", [ev("condenser", "2025-06-04")])[0]
    assert late["state"] == "late" and late["due_date"] == "2026-06-04" and late["days_left"] == -148


def test_no_report_is_none_and_a_job_never_done_is_never():
    assert status("cooling", [])[0]["state"] == "none"
    assert status("overhaul", [])[0]["state"] == "none"
    assert status("overhaul", [], machine={**M, "never_overhauled": True})[0]["state"] == "never"
    r = [{"read_on": "2026-10-30", "hours": 31000}]                         # never overhauled + a meter: the whole meter counts
    n = status("overhaul", [], machine={**M, "never_overhauled": True}, readings=r)[0]
    assert n["state"] == "never" and n["hours_since"] == 31000


def test_the_latest_report_wins_and_an_overhaul_restarts_the_oil_clock():
    assert status("oil", [ev("oil", "2026-01-22"), ev("oil", "2026-06-18")])[0]["last_date"] == "2026-06-18"
    j = status("oil", [ev("oil", "2026-01-22"), ev("overhaul", "2026-06-11")])[0]
    assert j["last_date"] == "2026-06-11" and j["last_job"] == "overhaul"


def test_an_hours_job_runs_off_the_assumed_pattern_without_a_meter():
    # oil: 4000 h. Done 2026-06-17 at 24 h x 7 days: 4000 h last 166 days (2026-11-30)
    j = status("oil", [ev("oil", "2026-06-17")])[0]
    assert j["hours_estimated"] and j["hours_since"] == (TODAY - date(2026, 6, 17)).days * 24
    assert j["due_date"] == "2026-11-30" and j["state"] == "ok"


def test_an_exact_meter_reading_beats_the_estimate():
    events = [ev("grease", "2026-06-17", hours_at=10000)]                       # grease is hours only (4000 h)
    j = status("grease", events, readings=[{"read_on": "2026-10-30", "hours": 12000}])[0]
    assert j["hours_since"] == 2000 and not j["hours_estimated"]
    # the visit's own figure is a meter reading too (29 Dec 2026): 2,000 h in the 135 days between the two = the real rate, so 2,000 h left = 135 days
    assert j["days_left"] == 135


def test_the_brine_pond_machines_run_six_days_a_week():
    j = status("overhaul", [ev("overhaul", "2025-10-30")], machine=SONG)[0]
    assert j["hours_since"] == round(365 * 24 * 6 / 7) and j["state"] == "ok"


def test_the_compressor_jobs_count_in_hours_only():
    # 12 h a day: 4000 h is 333 days, so the oil change comes well after 6 months (there is no months limit any more)
    j = status("oil", [ev("oil", "2026-04-30")], machine={**M, "hours_per_day": 12})[0]
    assert j["state"] == "ok" and j["days_left"] == 150 and j["months"] is None
    assert all(not job["months"] for job in mp.JOBS if job["key"] not in ("condenser", "screw_overhaul"))


def test_worst_first_and_counted():
    p = plan({**M, "never_overhauled": True}, [ev("cooling", "2026-03-04"), ev("oil", "2026-10-01"), ev("condenser", "2025-03-31")])
    assert p["jobs"][0]["key"] == "overhaul" and p["jobs"][0]["state"] == "never"
    assert p["counts"]["late"] == 3 and p["next"]["key"] == "overhaul"
    assert [j["state"] for j in p["jobs"]] == sorted((j["state"] for j in p["jobs"]), key=lambda s: mp.STATE_RANK[s])


# --------------------------------------------------------------------- programs
def test_each_kind_of_machine_gets_its_built_in_program():
    assert mp.program_code_for(M, PROGRAMS) == "T" and mp.program_code_for(SONG, PROGRAMS) == "B"
    tube = {j["key"] for j in mp.jobs_for(PROGRAMS["T"])}
    song = {j["key"] for j in mp.jobs_for(PROGRAMS["B"])}
    assert {"freezer_wash", "screw_overhaul"} <= tube
    assert not ({"freezer_wash", "screw_overhaul"} & song)                         # no freezer on a brine pond
    assert not ({"freezer_vac", "safety", "screw_grease"} & (tube | song))            # taken out of the plan
    assert {"overhaul", "oil", "cooling", "condenser"} <= song
    assert mp.program_code_for({**SONG, "program_code": "P9"}, PROGRAMS) == "B"      # a program that is gone: back to the kind's


def test_a_saved_program_is_laid_over_the_defaults():
    rows = [{"code": "T", "label": "หลอด (ของเรา)", "step_months": 2,
             "jobs": {"cooling": {"months": 2}, "belts": {"on": False}, "headwash": {"level": "ไม่ต้องทำ"}}},
            {"code": "P1", "label": "แก่งคอย", "step_months": 3, "jobs": {"oil": {"on": True, "months": 6, "hours": 4000, "level": "ทำเอง"}}}]
    progs = mp.merge_programs(rows)
    tube = {j["key"]: j for j in mp.jobs_for(progs["T"])}
    assert progs["T"]["label"] == "หลอด (ของเรา)" and progs["T"]["step_months"] == 2 and progs["T"]["customised"]
    assert tube["cooling"]["months"] == 2 and tube["oil"]["months"] is None
    assert "belts" not in tube and "headwash" not in tube                    # switched off / ไม่ต้องทำ
    assert [j["key"] for j in mp.jobs_for(progs["P1"])] == ["oil"]               # an added program has only what was switched on
    assert not progs["P1"]["builtin"] and progs["B"]["builtin"] and not progs["B"]["customised"]
    assert [j["key"] for j in plan({**M, "program_code": "P1"}, programs=progs)["jobs"]] == ["oil"]


def test_a_program_is_checked_before_it_is_saved():
    cur = PROGRAMS["T"]
    v = mp.clean_program({"label": " หลอด ", "step_months": "2", "jobs": {"cooling": {"on": True, "months": "2", "hours": "", "level": "ทำเอง"}}}, cur)
    assert v == {"label": "หลอด", "step_months": 2, "jobs": {"cooling": {"on": True, "months": 2, "hours": None, "level": "ทำเอง"}}}
    off = mp.clean_program({"jobs": {"cooling": {"on": False, "months": "", "hours": "", "level": "ทำเอง"}}}, cur)   # off needs no interval
    assert off["jobs"]["cooling"]["on"] is False
    for bad in ({"label": ""}, {"step_months": 0}, {"step_months": 13}, {"jobs": {"nope": {}}},
                {"jobs": {"cooling": {"on": True, "months": "", "hours": ""}}}, {"jobs": {"cooling": {"on": True, "months": 3, "level": "บางที"}}},
                {"jobs": {"cooling": {"on": True, "months": "x"}}}, {}):
        with pytest.raises(mc.InvalidMachinery):
            mp.clean_program(bad, cur)
    with pytest.raises(mc.InvalidMachinery):
        mp.clean_program({}, None)                                              # a new program needs a name


# ------------------------------------------------------------ the oil-change visit
def test_the_oil_change_sets_the_visit_and_the_rest_rides_along():
    # 24 h a day: the oil change (4000 h) lasts ~167 days. Oil done 2026-06-17 -> due 2026-11-30 (31 days).
    events = [ev("oil", "2026-06-17"), ev("grease", "2026-06-17"), ev("cooling", "2026-03-01"),
              ev("headwash", "2026-06-17"), ev("check12k", "2026-01-10"), ev("overhaul", "2025-01-10"), ev("condenser", "2025-01-10")]
    v = plan(events=events)["visit"]
    assert v["date"] == "2026-11-30" and v["state"] == "ok"
    assert set(v["together"]) == {"grease", "cooling"}                     # grease due with it; cooling late
    assert not ({"headwash", "check12k", "overhaul"} & set(v["together"]))     # done with the last oil change: 8,000 h = the NEXT one, not this one
    v2 = plan(events=[e for e in events if e["job_key"] != "headwash"] + [ev("headwash", "2025-12-01")])["visit"]
    assert "headwash" in v2["together"]                                    # would come due before the next oil change: do it now
    assert "condenser" not in v["together"] + v["maybe"]                   # keeps its own date
    assert set(v["maybe"]) == {"belts", "freezer_wash"}                    # no record: if there is time
    assert plan(events=[])["visit"]["date"] is None                          # no oil change on record: no date (grey)


# ------------------------------------------------------------------------ chart
def test_every_round_of_the_chart_is_an_oil_change():
    """Owner, 29 Dec 2026: the rounds were a fixed 3 months, so with a 4,000 h oil change every other column was empty --
    "isnt it supposed to be like trucks where you get 10k km"."""
    p = plan(events=[ev("cooling", "2026-09-30"), ev("condenser", "2025-03-31"), ev("oil", "2026-10-20", hours_at=50000)],
             readings=[{"read_on": "2026-10-20", "hours": 50000}], chart=True)
    c = p["chart"]
    assert len(c["columns"]) == mp.CHART_ROUNDS + 1 and c["columns"][0]["label"] == "ครั้งล่าสุด" and c["columns"][0]["date"] == "2026-10-20"
    assert c["round"]["key"] == "oil" and c["round"]["hours"] == 4000
    oil = next(j for j in p["jobs"] if j["key"] == "oil")
    assert c["columns"][1]["date"] == oil["due_date"]                           # the next round IS the next oil change
    assert [col["hours"] for col in c["columns"][:4]] == [50000, 54000, 58000, 62000]          # the meter figure of each round, like a truck's km
    rows = {r["key"]: r for r in c["rows"]}
    assert rows["oil"]["cells"] == ["done"] + ["due"] * mp.CHART_ROUNDS         # so no column is ever empty
    assert all(any(r["cells"][n] for r in c["rows"]) for n in range(1, mp.CHART_ROUNDS + 1))
    assert rows["cooling"]["cells"][:3] == ["done", "due", "due"]              # done 3 weeks before the oil change: the same round, then every round
    assert rows["headwash"]["cells"][:5] == [None, "unknown", None, "due", None]          # no record: "?" in the next round, then every 2nd
    assert rows["condenser"]["cells"][:4] == [None, "overdue", None, "due"]      # a year, long past: red in the next round, then about a year after it


def test_a_late_job_waits_for_the_next_oil_change_and_is_red_there():
    """Owner, 29 Dec 2026: "if its later then put it to the next round of oil change to reset and put the overdue in that round in red just like trucks"."""
    today = date(2026, 12, 29)
    c = plan(SONG, [ev("oil", "2026-01-16"), ev("cooling", "2026-12-28"), ev("grease", "2026-12-28"), ev("headwash", "2026-04-24")], today=today, chart=True)["chart"]
    rows = {r["key"]: r for r in c["rows"]}
    assert c["columns"][1]["date"] == today.isoformat()                         # the oil change is late: the next round is now
    assert rows["oil"]["cells"][:3] == ["done", "overdue", "due"]
    assert rows["cooling"]["cells"][:3] == ["done", None, "due"]               # done yesterday: not again now, with the oil change after
    assert rows["headwash"]["cells"][:4] == ["done", None, "overdue", None]     # due between two oil changes: waits for the later one, red
    assert rows["belts"]["cells"][:3] == [None, "unknown", "due"]
    assert c["columns"][1]["hours"] is None and c["columns"][2]["plus_hours"] == 4000          # no meter figure yet: the hours from now


def test_a_machine_with_no_record_counts_from_today():
    c = plan({**M, "never_overhauled": True}, chart=True)["chart"]
    assert c["no_history"] and c["columns"][0]["label"] == "ตอนนี้ (ไม่ทราบประวัติ)"
    rows = {r["key"]: r for r in c["rows"]}
    assert rows["overhaul"]["cells"][0] == "never" and rows["oil"]["cells"] == ["unknown"] + ["due"] * mp.CHART_ROUNDS
    assert rows["overhaul"]["cells"][1:7] == [None] * 5 + ["due"]               # every 6th oil change


def test_the_hours_written_on_a_visit_count_as_a_meter_reading():
    """Owner, 29 Dec 2026: every machine has an hour meter now, and the figure is typed with the service -- like a truck bill's km."""
    events = [ev(k, "2026-10-01", hours_at=1200) for k in ("oil", "grease")]
    p = plan(SONG, events, today=date(2026, 10, 11))
    assert p["hours_now"]["reading"] == 1200 and p["hours_now"]["read_on"] == "2026-10-01"
    merged = mp.with_visit_hours([{"id": "r1", "read_on": "2026-10-01", "hours": 1200}, {"id": "r0", "read_on": "2026-09-01", "hours": 600}], events)
    assert [(r["read_on"], r["hours"], r.get("from_visit", False)) for r in merged] == [("2026-10-01", 1200, False), ("2026-09-01", 600, False)]
    assert [r["from_visit"] for r in mp.with_visit_hours([], events)] == [True]                    # two jobs of one visit: one figure
    # two figures a week apart give the real running rate
    later = plan(SONG, events + [ev("cooling", "2026-10-11", hours_at=1400)], today=date(2026, 10, 11))
    assert later["rate"]["source"] == "มิเตอร์" and later["rate"]["per_day"] == 20


# -------------------------------------------------------------- "ทำแล้ว" form
def test_jobs_done_form_is_checked():
    jobs = mp.jobs_for(PROGRAMS["T"])
    v = mp.clean_jobs_done({"done_date": "2026-10-29", "job_keys": ["oil", "grease", "oil"], "cost": "1,500", "hours_at": "", "performed_by": " ช่างเอ๋ "}, jobs, today=TODAY)
    assert v["job_keys"] == ["oil", "grease"] and v["cost"] == 1500 and v["hours_at"] is None and v["performed_by"] == "ช่างเอ๋"
    for bad in ({"done_date": "", "job_keys": ["oil"]}, {"done_date": "2026-11-30", "job_keys": ["oil"]}, {"done_date": "2569-10-01", "job_keys": ["oil"]},
                {"done_date": "2026-10-01", "job_keys": []}, {"done_date": "2026-10-01", "job_keys": ["nope"]}):
        with pytest.raises(mc.InvalidMachinery):
            mp.clean_jobs_done(bad, jobs, today=TODAY)


# ------------------------------------------------- machinery.py additions (v33)
MACHINES = {"11111111-1111-1111-1111-111111111111": {"id": "11111111-1111-1111-1111-111111111111", "branch": "สระบุรี", "name": "เครื่อง 1", "kind": "เครื่อง", "number": 1},
            "22222222-2222-2222-2222-222222222222": {"id": "22222222-2222-2222-2222-222222222222", "branch": "สระบุรี", "name": "เครื่อง 2", "kind": "เครื่อง", "number": 2}}
A, B = list(MACHINES)


def test_a_report_can_carry_its_job_and_meter_reading():
    v = mc.clean_event({"event_date": "2026-10-01", "summary": "ถ่ายน้ำมัน", "machine_id": A, "job_key": "oil", "hours_at": "12,000"}, machines=MACHINES, today=TODAY)
    assert v["job_key"] == "oil" and v["hours_at"] == 12000
    with pytest.raises(mc.InvalidMachinery):
        mc.clean_event({"event_date": "2026-10-01", "summary": "x", "machine_id": A, "hours_at": "abc"}, machines=MACHINES, today=TODAY)


def test_a_part_can_be_shared_with_other_machines_but_not_with_its_own():
    v = mc.clean_part({"location": "เครื่อง 1", "equipment": "บดเครื่อง 1/2", "machine_id": A, "shared_machine_ids": [A, B, B]}, machine_ids=set(MACHINES))
    assert v["shared_machine_ids"] == [B]
    with pytest.raises(mc.InvalidMachinery):
        mc.clean_part({"location": "x", "equipment": "บด", "shared_machine_ids": ["33333333-3333-3333-3333-333333333333"]}, machine_ids=set(MACHINES))


def test_a_shared_part_shows_up_on_each_machine_it_serves():
    grinder = {"id": "p", "location": "เครื่อง 1", "equipment": "บดเครื่อง 1/2", "machine_id": A, "shared_machine_ids": [B]}
    other = {"id": "q", "location": "เครื่อง 1", "equipment": "ปั๊ม", "machine_id": A, "shared_machine_ids": []}
    assert mc.filter_parts([grinder, other], MACHINES, machine_id=B) == [grinder]
    assert mc.filter_parts([grinder, other], MACHINES, machine_id=A) == [grinder, other]


def test_machine_running_pattern_and_never_overhauled_are_validated():
    base = {"id": "x", "branch": "ส", "kind": "เครื่อง", "number": 1, "name": "เครื่อง 1"}
    v = mc.clean_machine({"hours_per_day": "20", "days_per_week": "6", "never_overhauled": True}, existing=base, others=[])
    assert v["hours_per_day"] == 20 and v["days_per_week"] == 6 and v["never_overhauled"] is True
    for bad in ({"hours_per_day": 30}, {"days_per_week": 0}, {"days_per_week": 9}):
        with pytest.raises(mc.InvalidMachinery):
            mc.clean_machine(bad, existing=base, others=[])


def test_the_rate_uses_the_last_half_year_of_meter_readings_and_hours_become_months():
    readings = [{"read_on": "2026-04-01", "hours": 0}, {"read_on": "2026-08-01", "hours": 2000}, {"read_on": "2026-10-30", "hours": 3500}]
    r = mp.machine_rate(M, readings)                                                    # 2026-04-01 is 212 days back: outside the window
    assert r["source"] == "มิเตอร์" and r["span_days"] == 90 and r["per_day"] == pytest.approx(1500 / 90) and r["readings"] == 2
    j = status("oil", [ev("oil", "2026-10-01", hours_at=3000)], readings=readings)[0]
    assert j["hours_months"] == round(4000 / (1500 / 90 * mp.DAYS_PER_MONTH), 1) and j["hours_left"] == 3500
    # 3500 h left at 16.7 h a day = about 210 days (hours only: no 6-month limit)
    assert 209 <= j["days_left"] <= 210
    # a one-reading machine has no measured rate
    assert mp.machine_rate(M, readings[:1])["source"] == "สมมติ"


def test_every_machine_plan_function_the_routes_call_exists():
    """A rewrite of machine_plan.py once dropped add_reading / delete_reading and nothing noticed: the routes in main.py name these."""
    import re
    src = (Path(__file__).resolve().parent.parent / "app" / "main.py").read_text(encoding="utf-8")
    names = set(re.findall(r"machine_plan\.(\w+)", src))
    assert names and all(callable(getattr(mp, n, None)) for n in names), sorted(n for n in names if not callable(getattr(mp, n, None)))


# ------------------------------------------------------- machine mechanics (schema_v35)
def test_a_machine_mechanic_is_checked():
    from app import machine_mechanics as mm
    v = mm.clean_mechanic({"name": " ช่างยุทธ ", "phone": "094-249-3423", "kind": "external"}, others=[{"name": "ช่างจรูญ"}])
    assert v["name"] == "ช่างยุทธ" and v["kind"] == "external" and v["phone"] == "094-249-3423" and v["full_name"] is None and v["branch"] is None
    for bad in ({"name": ""}, {"name": "ช่างจรูญ"}, {"name": "x", "kind": "boss"}):
        with pytest.raises(mc.InvalidMachinery):
            mm.clean_mechanic(bad, others=[{"name": "ช่างจรูญ"}])
    edit = mm.clean_mechanic({"phone": "081"}, existing={"id": "a", "name": "ช่างจรูญ"}, others=[])
    assert edit == {"phone": "081"}                                         # an edit changes only what it was given


def test_freezer_vacuum_is_a_when_needed_job_on_tube_machines_only():
    ev = [{"job_key": "freezer_vac", "event_date": "2026-03-02"}, {"job_key": "freezer_vac", "event_date": "2026-09-10"}]
    tube = mp.on_demand_for({"kind": "เครื่อง"}, ev)
    assert tube == [{"key": "freezer_vac", "name": "แวคคั่มฟรีซเซอร์", "note": mp.ON_DEMAND[0]["note"], "last_date": "2026-09-10"}]
    assert mp.on_demand_for({"kind": "บ่อซอง"}, ev) == []
    assert mp.on_demand_for({"kind": "เครื่อง"}, [])[0]["last_date"] is None


def test_a_when_needed_job_can_be_ticked():
    c = mp.clean_jobs_done({"done_date": "2026-11-20", "job_keys": ["freezer_vac"]}, [], today=date(2026, 11, 24))
    assert c["job_keys"] == ["freezer_vac"]


# ------------------------------------------------- the เครื่องจักร list: which machine comes first (owner, 25 Dec 2026)
def test_a_machine_is_placed_by_its_most_overdue_dated_job():
    # oil done 17/06 (its next round is still ahead), the condenser washed in June last year (its 12 months have passed)
    p = plan(events=[ev("oil", "2026-06-17"), ev("condenser", "2025-06-01")])
    assert p["due"]["key"] == "condenser" and p["due"]["days_left"] < 0
    by_key = {j["key"]: j for j in p["jobs"]}
    assert all(j["days_left"] >= p["due"]["days_left"] for j in p["jobs"] if j["days_left"] is not None)
    assert by_key["oil"]["days_left"] > 0
    # nothing recorded at all: no date to place it by -- the never-overhauled tag alone does not put it on top
    bare = plan(machine={**M, "never_overhauled": True})
    assert bare["due"] is None and any(j["state"] == "never" for j in bare["jobs"])
    assert mp.most_due([]) is None


def test_the_page_counts_machines_by_their_most_due_job():
    late = plan(events=[ev("oil", "2026-06-17"), ev("condenser", "2025-06-01")])
    fine = plan(events=[ev("oil", "2026-10-01")])
    bare = plan(machine={**M, "never_overhauled": True})
    soon = plan(events=[ev("oil", "2026-06-17")], today=date(2026, 11, 20))          # the June oil change falls due within 30 days of 20 Nov
    assert soon["due"]["key"] == "oil" and 0 <= soon["due"]["days_left"] <= mp.SOON_DAYS
    a = mp.attention([{"plan": late}, {"plan": fine}, {"plan": bare}, {"plan": soon}, {"name": "no plan drawn"}])
    assert (a["machines"], a["late"], a["soon"], a["ok"], a["none"]) == (4, 1, 1, 1, 1)
    assert a["late_jobs"] == 1 and a["longest"] == -late["due"]["days_left"] and a["soon_jobs"] == 1 and a["never"] == 1
    assert a["none_jobs"] == sum(1 for p in (late, fine, bare, soon) for j in p["jobs"] if j["state"] == "none")
