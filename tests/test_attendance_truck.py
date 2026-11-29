"""วันเด็กรถ on the timetable (owner, 29 Nov 2026: "when i confirm timetable I should be able to see which days they work as เด็กรถ too, if it
isnt a full day you should suggest possible เด็กรถ days too so i can decide straight away"). app/attendance_truck.py: the suggested days
(pure), the owner's answer into employee_pay_rules.truck_days / truck_plant, the pay page reading it, and the timetable's JSON. Literal
rows and fakes only -- never the live database."""
import json
import uuid
from datetime import datetime, timedelta

import httpx
import pytest
from fastapi.testclient import TestClient

from app import attendance, attendance_truck as at
from app import payroll as pw
from app import payroll_rules as pr
from app import supabase, users
from tests.test_payroll import MONTH, N, TODAY, decided, emp, one, prev, rate, rule, scans_of, src
from tests.test_payroll_page import NODE, run

ME = str(uuid.UUID(int=7))
DAY = 0   # the month (2026-11) runs 26/10/2026 - 25/11/2026


def person(special=None, reviews=(), regular=("07:50", "20:00"), before=None, **e):
    """One worker's attendance month as the timetable builds it (attendance.build_month), from a month of scans; `before` = the start
    and end of the 12 days before the period (the earlier weeks the page also reads)."""
    rows = scans_of("W1", special, regular=regular)
    stamps = [datetime.fromisoformat(r["punched_at"]) for r in rows]
    if before:
        for i in range(1, 13):
            day = N(10, 26) - timedelta(days=i)
            stamps += [datetime.fromisoformat(f"{day}T{before[0]}:00"), datetime.fromisoformat(f"{day}T{before[1]}:00")]
    worker = {"id": "W1", "code": "W1", "prefix": None, "full_name": "ลามิน ทดสอบ", "position": "ผลิต", "branch": "สระบุรี", "status": "active", "pay_group": "company", **e}
    return attendance.build_month(MONTH, {"W1": worker}, {"W1": sorted(stamps)}, list(reviews))["people"][0]


LAMIN = {N(11, 2): ("05:36", "13:56"), N(11, 3): ("05:41", "14:53"), N(11, 4): ("05:32", "14:21"), N(10, 30): None, N(11, 5): None, N(11, 6): None}


APPROVED = [decided("W1", N(11, d), "approve") for d in (2, 3, 4)]          # the owner approved the three short days (live, 2026-11)


def lamin():
    return person(LAMIN, APPROVED)


def dates(cands):
    return [c["date"] for c in cands]


def plant(no=(), box=False):
    return {"no": list(no), **({"box": True} if box else {})}


# --------------------------------------------------------------------------------------------- the suggestions (pure)
def test_lamins_three_rides_and_thaemins_long_early_day_are_suggested():
    got = at.candidates(lamin())
    assert dates(got) == ["2026-11-02", "2026-11-03", "2026-11-04"]
    c = got[0]
    assert (c["in"], c["out"], c["minutes"], c["usual"], c["early"], c["short"], c["single"]) == ("05:36", "13:56", 500, "07:50", 134, 220, False)
    # แทะมิน, 25/11/2026: 04:29 - 17:56 is a full-length day (13:27), not short -- asked for its early start alone
    (c,) = at.candidates(person({N(11, 25): ("04:29", "17:56")}))
    assert (c["date"], c["early"], c["short"]) == ("2026-11-25", 201, 0)


def test_a_crew_that_moves_to_an_early_start_is_not_asked_every_day():
    """เชน (SB-FR080) starts 04:30 - 06:00 from 13/11/2026: his usual start follows him (the days either side), so only a start far from
    the days around it is asked -- 02/11 at 04:48 among 07:5x days."""
    special = {N(11, 2): ("04:48", "19:43"), **{N(11, d): ("04:40", "17:00") for d in range(13, 26)}}
    assert dates(at.candidates(person(special))) == ["2026-11-02"]


def test_what_is_not_a_ride():
    # a night shift (12 hours off his start), a start 1:30 early, 30 minutes short, a day not paid, a day added by hand
    special = {N(11, 2): ("19:50", "07:50"), N(11, 3): None, N(11, 5): ("06:20", "18:00"), N(11, 6): ("07:50", "19:30"), N(11, 9): ("05:00", "13:00")}
    reviews = [decided("W1", N(11, 9), "unpaid"), decided("W1", N(11, 12), "approve", manual=True)]
    assert at.candidates(person(special, reviews)) == []


def test_a_short_day_or_an_early_single_scan_is_asked():
    special = {N(11, 10): ("07:50", "15:00"), N(11, 15): ("04:50",), N(11, 16): None}      # 7:10 worked of 12; a lone scan at 04:50
    got = at.candidates(person(special))
    assert dates(got) == ["2026-11-10", "2026-11-15"]
    assert (got[0]["early"], got[0]["short"]) == (0, 290)
    assert (got[1]["single"], got[1]["out"], got[1]["minutes"], got[1]["early"]) == (True, None, None, 180)
    assert (at.EARLY_MINUTES, at.SHORT_MINUTES, at.WINDOW_DAYS, at.LATE_OK) == (120, 120, 10, 30)


def test_a_short_day_that_started_late_or_ran_past_midnight_is_not_a_ride():
    """Review, 29 Nov 2026 (live 2026-11): SB-FR091 22/11 14:21 - 20:07 (a late start), SB-FR042 02/11 23:14 - 08:16 (a short night)."""
    special = {N(11, 10): ("14:21", "20:07"), N(11, 12): ("08:15", "16:00"), N(11, 16): ("07:50", "15:00")}
    assert dates(at.candidates(person(special))) == ["2026-11-12", "2026-11-16"]       # 08:15 is 25 min late: still on time
    night = person({N(11, d): ("19:55", "07:55") for d in range(9, 20)} | {N(11, 2): ("23:14", "08:16")}, regular=("19:55", "07:55"))
    assert at.candidates(night) == []


def test_the_days_before_the_period_set_the_usual_start_at_the_months_start():
    """SB-FR074 (review, 29 Nov 2026): his crew moved from about 10:48 to 07:50 just before the period; with only the days after it 27/10
    and 28/10 looked early. The complete days before the period (build_month edge_starts) are the other side."""
    p = person({N(10, 26): ("10:48", "22:48")}, regular=("07:50", "20:00"), before=("10:48", "22:48"))
    assert p["edge_starts"][0] == ["2026-10-16", "10:48"] and len(p["edge_starts"]) == 10
    assert at.candidates(p) == []
    # the same days without the earlier weeks: one side only -- 27/10 at 07:50 is not early against 07:50 days either
    assert at.candidates(person({N(10, 26): ("10:48", "22:48")})) == []


def test_free_hours_people_are_never_short():
    p = person({N(11, 10): ("07:50", "15:00")}, position="เด็กรถ")
    assert not p["fixed"] and at.candidates(p) == []


def test_only_his_own_days_of_the_period_are_asked():
    """Review, 29 Nov 2026: someone who started on 10/11 (trial scans from 05/11) is counted and asked from 10/11, as the pay page."""
    p = person({N(11, 6): ("05:00", "17:00"), N(11, 12): ("05:00", "17:00")})
    span = at.span_of(MONTH, {"start_date": "2026-11-10", "status": "active"})
    assert span == (N(11, 10), N(11, 25)) and dates(at.candidates(p, span)) == ["2026-11-12"]
    t = at.block(p, {"rate2": 344}, MONTH, None, span)
    assert t["plant"] == 16 and dates(t["candidates"]) == ["2026-11-12"]
    assert at.span_of(MONTH, {"end_date": "2026-11-20", "status": "resigned"}) == (N(10, 26), N(11, 20))
    assert at.open_dates(p, {}, MONTH, span) == [N(11, 12)]


# --------------------------------------------------------------------------------------------- answers (pure)
def test_answers_follow_truck_days_and_truck_plant():
    r = {"truck_days": {MONTH: ["2026-11-02"]}, "truck_plant": {MONTH: plant(["2026-11-03"])}}
    assert at.answers(r, MONTH, ["2026-11-02", "2026-11-03", "2026-11-04"]) == {"2026-11-02": "truck", "2026-11-03": "plant", "2026-11-04": None}
    # the pay page's box settled the month: what is not typed there is a plant day
    r = {"truck_days": {MONTH: ["2026-11-02"]}, "truck_plant": {MONTH: plant(box=True)}}
    assert at.answers(r, MONTH, ["2026-11-02", "2026-11-04"]) == {"2026-11-02": "truck", "2026-11-04": "plant"}
    assert at.answers({"truck_plant": {MONTH: plant(box=True)}}, MONTH, ["2026-11-04"]) == {"2026-11-04": None}    # the box mark with no month
    assert at.open_dates(lamin(), {"truck_days": {MONTH: ["2026-11-02"]}}, MONTH) == [N(11, 3), N(11, 4)]
    assert at.open_dates(None, {}, MONTH) == []
    # the first shape (a list, or "all") still reads
    assert at.plant_of({"truck_plant": {MONTH: ["2026-11-03"]}}, MONTH) == ({"2026-11-03"}, False)
    assert at.plant_of({"truck_plant": {MONTH: "all"}}, MONTH) == (set(), True)
    assert at.plant_of({"truck_plant": None}, MONTH) == (set(), False)


def test_yes_and_no_and_the_month_settles_when_nothing_is_open():
    p = lamin()
    opened = lambda r: at.open_dates(p, r, MONTH)  # noqa: E731
    r = {"truck_days": {"2026-10": ["2026-10-02"]}, "truck_plant": None}
    r = at.apply(r, {"month": MONTH, "date": "2026-11-02", "truck": True}, opened)
    assert r["truck_days"] == {"2026-10": ["2026-10-02"], MONTH: ["2026-11-02"]} and r["truck_plant"] == {MONTH: plant()}
    r = at.apply(r, {"month": MONTH, "date": "2026-11-03", "truck": False}, opened)
    assert r["truck_days"][MONTH] == ["2026-11-02"] and r["truck_plant"] == {MONTH: plant(["2026-11-03"])}
    r = at.apply(r, {"month": MONTH, "date": "2026-11-04", "truck": True}, opened)
    assert r["truck_days"][MONTH] == ["2026-11-02", "2026-11-04"] and opened(r) == []
    # changed back: 03/11 was a ride after all; 02/11 was not
    r = at.apply(r, {"month": MONTH, "date": "2026-11-03", "truck": True}, opened)
    r = at.apply(r, {"month": MONTH, "date": "2026-11-02", "truck": False}, opened)
    assert r["truck_days"][MONTH] == ["2026-11-03", "2026-11-04"] and r["truck_plant"] == {MONTH: plant(["2026-11-02"])}


def test_all_no_settles_the_month_with_none():
    p = person({N(11, 25): ("04:29", "17:56")})
    r = at.apply({"truck_days": None}, {"month": MONTH, "date": "2026-11-25", "truck": False}, lambda r: at.open_dates(p, r, MONTH))
    assert r["truck_days"] == {MONTH: []} and r["truck_plant"] == {MONTH: plant(["2026-11-25"])}
    assert pw.truck_marks(r, MONTH) == []                                     # the pay page: settled, no truck day


def test_a_no_before_the_last_one_does_not_settle_and_settle_says_the_rest_are_plant():
    p = lamin()
    opened = lambda r: at.open_dates(p, r, MONTH)  # noqa: E731
    r = at.apply({}, {"month": MONTH, "date": "2026-11-02", "truck": False}, opened)
    assert r["truck_days"] is None and pw.truck_marks(r, MONTH) is None      # 03/11, 04/11 still open: not settled
    r = at.apply(r, {"month": MONTH, "settle": True}, opened)
    assert r["truck_days"] == {MONTH: []} and r["truck_plant"] == {MONTH: plant(["2026-11-02", "2026-11-03", "2026-11-04"])}
    # a month the box settled keeps its mark whatever is answered
    r = at.apply({"truck_days": {MONTH: ["2026-11-02"]}, "truck_plant": {MONTH: plant(box=True)}}, {"month": MONTH, "date": "2026-11-02", "truck": False}, opened)
    assert r["truck_days"] == {MONTH: []} and r["truck_plant"] == {MONTH: plant(["2026-11-02"], box=True)}


def test_the_box_and_the_timetable_never_undo_each_other():
    """Review, 29 Nov 2026: ไม่ใช่ 02/11 on the timetable, then 03/11 typed in the box, then the box cleared -- 02/11 is still answered."""
    r = {"truck_plant": {MONTH: plant(["2026-11-02"]), "2026-10": plant(["2026-10-05"])}}
    r = {**r, "truck_plant": at.with_box(r, MONTH, True)}
    assert r["truck_plant"] == {MONTH: plant(["2026-11-02"], box=True), "2026-10": plant(["2026-10-05"])}
    r = {**r, "truck_plant": at.with_box(r, MONTH, False)}
    assert r["truck_plant"][MONTH] == plant(["2026-11-02"])
    assert at.answers(r, MONTH, ["2026-11-02", "2026-11-03"]) == {"2026-11-02": "plant", "2026-11-03": None}
    # without schema_v101.sql the box's months read as settled in the box (nothing else could be answered)
    assert at.box_only({"truck_days": {MONTH: []}})["truck_plant"] == {MONTH: plant(box=True)}
    assert at.box_only({"truck_days": None})["truck_plant"] is None


def test_an_answer_is_checked():
    assert at.clean({"month": MONTH, "date": "2026-11-02", "truck": True}) == {"month": MONTH, "date": "2026-11-02", "truck": True}
    assert at.clean({"month": MONTH, "settle": True}) == {"month": MONTH, "settle": True}
    for bad, say in (({"month": "11/2026", "date": "2026-11-02", "truck": True}, "งวดไม่ถูกต้อง"), ({"month": MONTH, "date": "2026-11-02"}, "ใช่ เด็กรถ / ไม่ใช่"),
                     ({"month": MONTH, "date": "2026-11-26", "truck": True}, "ต้องอยู่ในงวด 26/10/2026 - 25/11/2026"),
                     ({"month": MONTH, "date": "2026-11-02", "truck": "yes"}, "ใช่ เด็กรถ / ไม่ใช่"), (["x"], "ไม่มีอะไรให้บันทึก")):
        with pytest.raises(at.TruckError, match=say):
            at.clean(bad)


# --------------------------------------------------------------------------------------------- the save path
STAMP = "2026-11-29T06:00:00+00:00"


@pytest.fixture
def fake(monkeypatch):
    from app import payroll_close
    state = {"rule": {"employee_id": ME, "pay_group": "DAY", "rate2": 344, "rides_with": None, "route_until": None, "truck_days": None, "truck_plant": None,
                      "updated_at": STAMP},
             "writes": [], "has_plant": True, "closed": set(), "forgot": 0, "driver": {}, "lost": 0, "reads": 0, "person": lamin,
             "emp": {"id": ME, "start_date": None, "status": "active"}}

    def update(table, match, values):
        assert table == "employee_pay_rules" and set(values) <= {"truck_days", "truck_plant", "updated_at"}
        assert match == {"employee_id": f"eq.{ME}", "updated_at": f"eq.{state['rule']['updated_at']}"}
        if state["lost"]:                                                       # someone else wrote first: no row matches
            state["lost"] -= 1
            state["rule"]["updated_at"] = f"other {state['lost']}"
            return []
        state["writes"].append(values)
        state["rule"].update(values)
        return [dict(state["rule"])]

    def rules(ids=None):
        state["reads"] += 1
        return ([dict(state["rule"])] if state["rule"] else [], state["has_plant"])

    monkeypatch.setattr(at, "_rules", rules)
    monkeypatch.setattr(at, "_person_month", lambda eid, month: ((state["person"](), state["emp"]) if eid == ME else (None, None)))
    monkeypatch.setattr(at, "_drivers", lambda rules, month, today: state["driver"])
    monkeypatch.setattr(supabase, "update", update)
    monkeypatch.setattr(pw, "forget", lambda: state.__setitem__("forgot", state["forgot"] + 1))
    return state


def test_yes_writes_the_pay_rules_truck_days_and_the_last_answer_settles(fake):
    got = at.answer(ME, {"month": MONTH, "date": "2026-11-02", "truck": True}, TODAY)["truck"]
    assert fake["rule"]["truck_days"] == {MONTH: ["2026-11-02"]} and fake["forgot"] == 1
    assert (got["days"], got["truck"], got["open"], got["settled"]) == (["2026-11-02"], 1, 2, False)
    at.answer(ME, {"month": MONTH, "date": "2026-11-03", "truck": True}, TODAY)
    got = at.answer(ME, {"month": MONTH, "date": "2026-11-04", "truck": False}, TODAY)["truck"]
    assert fake["rule"]["truck_days"] == {MONTH: ["2026-11-02", "2026-11-03"]} and fake["rule"]["truck_plant"] == {MONTH: plant(["2026-11-04"])}
    assert (got["open"], got["settled"], [c["answer"] for c in got["candidates"]]) == (0, True, ["truck", "truck", "plant"])
    n = len(fake["writes"])
    at.answer(ME, {"month": MONTH, "date": "2026-11-04", "truck": False}, TODAY)          # the same answer again: nothing written
    assert len(fake["writes"]) == n


def test_two_quick_answers_never_lose_one(fake):
    """Review, 29 Nov 2026: the write is made only on the rule as it was read (updated_at); changed since, it is read again."""
    fake["rule"]["truck_days"] = {MONTH: ["2026-11-02"]}                    # what the other answer wrote just before
    fake["lost"] = 1
    at.answer(ME, {"month": MONTH, "date": "2026-11-03", "truck": True}, TODAY)
    assert fake["rule"]["truck_days"] == {MONTH: ["2026-11-02", "2026-11-03"]} and fake["reads"] == 2 and len(fake["writes"]) == 1
    fake["lost"] = at.TRIES
    with pytest.raises(at.TruckConflict, match="โหลดหน้าใหม่"):
        at.answer(ME, {"month": MONTH, "date": "2026-11-04", "truck": True}, TODAY)
    assert issubclass(at.TruckConflict, pw.PayrollConflict)                     # 409 (main._pw_call)


def test_what_is_refused(fake):
    fake["has_plant"] = False
    with pytest.raises(at.TruckError, match="schema_v101.sql"):
        at.answer(ME, {"month": MONTH, "date": "2026-11-02", "truck": True}, TODAY)
    fake["has_plant"] = True
    fake["driver"] = {"D1": {"own": [N(11, 2)], "who": "D1 คนขับ", "early": False, "missing": []}}
    fake["rule"]["rides_with"] = "D1"
    with pytest.raises(at.TruckError, match="ตามวันที่คนขับออกรถ"):
        at.answer(ME, {"month": MONTH, "date": "2026-11-02", "truck": True}, TODAY)
    fake["rule"]["rides_with"] = None
    fake["person"] = lambda: {**lamin(), "branch": "แก่งคอย"}                 # his days are his work record, not this page's
    with pytest.raises(at.TruckError, match="ไม่ได้มาจากหน้าเวลาทำงาน"):
        at.answer(ME, {"month": MONTH, "date": "2026-11-02", "truck": True}, TODAY)
    fake["person"] = lamin
    fake["rule"].update(rate2=None)
    with pytest.raises(at.TruckError, match="ไม่มีอัตราที่สอง"):
        at.answer(ME, {"month": MONTH, "date": "2026-11-02", "truck": True}, TODAY)
    with pytest.raises(at.TruckError, match="รหัสพนักงานไม่ถูกต้อง"):
        at.answer("nope", {"month": MONTH, "date": "2026-11-02", "truck": True}, TODAY)
    assert fake["writes"] == []


def test_one_persons_block_is_read_again_after_a_decision(fake):
    """GET /api/attendance/truck/<id>: the timetable's refresh of one card after a flag is decided (not the whole month)."""
    got = at.person_block(ME, MONTH, TODAY)
    assert got["employee_id"] == ME and got["truck"]["open"] == 3 and got["truck"]["source"] == "owner"
    fake["has_plant"] = False
    fake["rule"]["truck_days"] = {MONTH: []}                                    # settled in the box before schema_v101.sql
    assert at.person_block(ME, MONTH, TODAY)["truck"]["open"] == 0
    fake["rule"]["rate2"] = None
    assert at.person_block(ME, MONTH, TODAY)["truck"] is None
    with pytest.raises(at.TruckError, match="งวดไม่ถูกต้อง"):
        at.person_block(ME, "x", TODAY)


def test_the_answer_is_the_owners_only_like_the_pay_rule(fake, monkeypatch):
    from app import main
    object.__setattr__(main.settings, "app_token", "secret")
    monkeypatch.setattr(main.supabase, "configured", lambda: True)
    monkeypatch.setattr(users, "session_user", lambda t: {"id": 1, "name": "ก", "username": "a1", "menus": ["payroll", "attendance"]} if t == "u_hr" else None)
    monkeypatch.setattr(users, "is_owner_user", lambda u: False)
    c = TestClient(main.app)
    url, body = f"/api/payroll/truck-day/{ME}", {"month": MONTH, "date": "2026-11-02", "truck": True}
    assert c.put(url, json=body, headers={"X-App-Token": "u_hr"}).status_code == 403
    assert c.put(url, json=body).status_code == 403 and fake["writes"] == []
    bad = c.put(url, json={**body, "truck": "x"}, headers={"X-App-Token": "secret"})
    assert bad.status_code == 400 and "ใช่ เด็กรถ / ไม่ใช่" in bad.json()["detail"]
    ok = c.put(url, json=body, headers={"X-App-Token": "secret"})
    assert ok.status_code == 200 and ok.json()["truck"]["days"] == ["2026-11-02"] and len(fake["writes"]) == 1
    fake["lost"] = at.TRIES
    assert c.put(url, json={**body, "date": "2026-11-03"}, headers={"X-App-Token": "secret"}).status_code == 409
    # the timetable tells the page who may answer: the same test as the endpoint above
    monkeypatch.setattr(at, "get_month", lambda month, today, owner: {"ready": True, "owner": owner})
    monkeypatch.setattr(main.employees, "check_pin", lambda pin: None)
    assert c.get("/api/attendance", headers={"X-App-Token": "secret"}).json() == {"ready": True, "owner": True}
    assert c.get("/api/attendance", headers={"X-App-Token": "u_hr"}).json() == {"ready": True, "owner": False}
    # one card read again: whoever sees the timetable (its own lock)
    r = c.get(f"/api/attendance/truck/{ME}?month={MONTH}", headers={"X-App-Token": "u_hr"})
    assert r.status_code == 200 and r.json()["truck"]["days"] == ["2026-11-02"]
    assert c.get(f"/api/attendance/truck/{ME}?month={MONTH}").status_code in (401, 403)
    assert c.get(f"/api/attendance/truck/{ME}?month=bad", headers={"X-App-Token": "secret"}).status_code == 400


def test_the_pay_pages_box_settles_the_timetables_suggestions(monkeypatch):
    from tests.test_payroll_links import FakeDb
    db = FakeDb(rules=[{"employee_id": ME, "pay_group": "DAY", "rate2": 344, "rides_with": None, "truck_days": None,
                        "truck_plant": {"2026-10": plant(["2026-10-02"]), MONTH: plant(["2026-11-04"])}}], people=(ME,))
    for name in ("select", "update", "insert"):
        monkeypatch.setattr(supabase, name, getattr(db, name))
    monkeypatch.setattr(pw, "forget", lambda: None)
    pr.save(ME, {"truck_days": {"month": MONTH, "days": "2, 3"}}, TODAY)
    assert db.rules[ME]["truck_plant"] == {"2026-10": plant(["2026-10-02"]), MONTH: plant(["2026-11-04"], box=True)}
    pr.save(ME, {"truck_days": {"month": MONTH, "clear": True}}, TODAY)      # forgotten: the box mark goes, the timetable's ไม่ใช่ stays
    assert db.rules[ME]["truck_plant"] == {"2026-10": plant(["2026-10-02"]), MONTH: plant(["2026-11-04"])} and db.rules[ME]["truck_days"] is None
    n = len(db.writes)
    pr.save(ME, {"truck_days": {"month": "2026-09", "clear": True}}, TODAY)  # a month never answered: nothing to take back
    assert all("truck_plant" not in w[3] for w in db.writes[n:])


# --------------------------------------------------------------------------------------------- the pay page reads it
def rider(truck_plant, reviews=None, **kw):
    s = src(employees=[emp("W1", "ลามิน ทดสอบ")], rules=[rule("W1", rate2=344, **kw)], rates=[rate("W1")], pay_prev=[prev("W1")],
            punches=scans_of("W1", {N(11, 2): ("05:00", "13:30"), N(11, 3): ("05:05", "14:00")}),
            attendance_reviews=[decided("W1", N(11, 2), "approve"), decided("W1", N(11, 3), "approve")] if reviews is None else reviews)
    s["truck_plant"] = truck_plant
    return s


def days(out):
    return one(out, "W1")["cells"]["days"]


def test_the_pay_page_waits_for_the_suggested_days_and_says_where():
    c = days(pw.build(rider([]), MONTH, TODAY))
    assert c["state"] == "carry" and c["note"].endswith("ต้องแยกวันออกรถ (344) — ใส่วันออกรถได้ที่ แก้กติกาคิดเงินของคนนี้ หรือเลือกในหน้าเวลาทำงาน · "
                                                       "น่าจะเป็นวันเด็กรถ 02/11, 03/11 ยังไม่ได้เลือก")
    assert {"to": "attendance", "emp": "W1"} in one(pw.build(rider([]), MONTH, TODAY), "W1")["go"]["days"]
    # one answered on the timetable (ใช่ 02/11): split, but amber while 03/11 waits
    c = days(pw.build(rider([], truck_days={MONTH: ["2026-11-02"]}), MONTH, TODAY))
    assert c["state"] == "carry" and c["split"] == {"plant": 30, "truck": 1} and c["note"].endswith("น่าจะเป็นวันเด็กรถ 03/11 ยังไม่ได้เลือก — เลือกในหน้าเวลาทำงาน")
    # both answered: green
    answered = [{"employee_id": "W1", "truck_plant": {MONTH: plant(["2026-11-03"])}}]
    c = days(pw.build(rider(answered, truck_days={MONTH: ["2026-11-02"]}), MONTH, TODAY))
    assert (c["state"], c["split"]) == ("ok", {"plant": 30, "truck": 1}) and "ยังไม่ได้เลือก" not in c["note"]
    # settled in the box: green too
    answered = [{"employee_id": "W1", "truck_plant": {MONTH: plant(box=True)}}]
    assert days(pw.build(rider(answered, truck_days={MONTH: []}), MONTH, TODAY))["state"] == "ok"


def test_a_truck_day_not_decided_yet_says_so_on_the_pay_page():
    """Review, 29 Nov 2026: ใช่ on a flagged day nobody decided -- the pay page said "ไม่ใช่วันทำงานที่นับ ... ต้องตรวจ"; it is only waiting."""
    answered = [{"employee_id": "W1", "truck_plant": {MONTH: plant(box=True)}}]
    c = days(pw.build(rider(answered, reviews=[decided("W1", N(11, 3), "approve")], truck_days={MONTH: ["2026-11-02"]}), MONTH, TODAY))
    assert c["state"] != "ok" and "02/11 ยังไม่ได้ตัดสินวันนี้ในหน้าเวลาทำงาน — ตัดสินแล้วจึงนับเป็นวันออกรถ" in c["note"]
    assert "ไม่ใช่วันทำงานที่นับ" not in c["note"]


def test_without_schema_v101_the_pay_page_reads_as_before():
    c = days(pw.build(rider(pw.ABSENT, truck_days={MONTH: []}), MONTH, TODAY))
    assert (c["state"], c["split"]) == ("ok", {"plant": 31, "truck": 0}) and "ยังไม่ได้เลือก" not in c["note"]


# --------------------------------------------------------------------------------------------- the timetable's JSON
@pytest.fixture
def reads(monkeypatch):
    from app import payroll_close
    state = {"rules": [{"employee_id": "W1", "rate2": 344, "rides_with": None, "truck_days": {MONTH: ["2026-11-02"]}, "truck_plant": None}],
             "has_plant": True, "emps": {"W1": {"id": "W1", "status": "active", "start_date": None}}}
    monkeypatch.setattr(at, "_rules", lambda ids=None: (state["rules"], state["has_plant"]))
    monkeypatch.setattr(at, "_spans", lambda: state["emps"])
    monkeypatch.setattr(at, "_drivers", lambda rules, month, today: {})
    return state


def test_the_timetable_carries_each_second_rate_persons_truck_days(reads):
    first, other = lamin(), {**person(), "employee_id": "W2", "code": "W2"}
    out = {"ready": True, "month": MONTH, "people": [first, other], "totals": {"people": 2}}
    got = at.annotate(out, TODAY, True)
    t = got["people"][0]["truck"]
    assert set(t) == {"rate2", "source", "driver", "days", "not_counted", "undecided", "truck", "plant", "settled", "whole", "candidates", "open", "waiting"}
    assert (t["source"], t["days"], t["truck"], t["open"], t["settled"], t["rate2"]) == ("owner", ["2026-11-02"], 1, 2, False, 344)
    assert set(t["candidates"][0]) == {"date", "in", "out", "minutes", "usual", "early", "short", "single", "answer"}
    assert [c["answer"] for c in t["candidates"]] == ["truck", None, None]
    assert "truck" not in got["people"][1] and got["totals"]["truck_open"] == 2 and got["totals"]["truck_people"] == 1
    assert (got["truck_can_decide"], got["truck_ready"], got["truck_closed"]) == (True, True, False)
    assert all("edge_starts" not in p for p in got["people"])                 # used here, not sent
    json.dumps(got)                                                            # plain JSON


def test_who_cannot_answer_is_not_counted_open_and_the_box_settles_before_v101(reads):
    got = at.annotate({"ready": True, "month": MONTH, "people": [lamin()], "totals": {}}, TODAY, False)
    assert got["people"][0]["truck"]["open"] == 2 and got["totals"]["truck_open"] == 0          # HR sees them, cannot clear them
    reads["has_plant"] = False                                                 # the box settled 2026-11 before schema_v101.sql
    reads["rules"][0].update(truck_days={MONTH: ["2026-11-02"]})
    got = at.annotate({"ready": True, "month": MONTH, "people": [lamin()], "totals": {}}, TODAY, True)
    t = got["people"][0]["truck"]
    assert (t["open"], t["settled"], t["whole"], got["truck_ready"], got["totals"]["truck_open"]) == (0, True, True, False, 0)


def test_only_saraburi_and_only_his_own_days(reads):
    """Review, 29 Nov 2026: แก่งคอย's days are its work record on the pay page, so no truck block here; a start date limits the count."""
    kk = {**lamin(), "branch": "แก่งคอย"}
    assert "truck" not in at.annotate({"ready": True, "month": MONTH, "people": [kk], "totals": {}}, TODAY, True)["people"][0]
    reads["emps"]["W1"]["start_date"] = "2026-11-03"
    t = at.annotate({"ready": True, "month": MONTH, "people": [lamin()], "totals": {}}, TODAY, True)["people"][0]["truck"]
    assert dates(t["candidates"]) == ["2026-11-03", "2026-11-04"] and t["truck"] == 0           # 02/11 is before he started


def test_a_truck_day_keeps_no_half_day_suggestion(reads):
    """Review, 29 Nov 2026: "ใช้ตามข้อเสนอทั้งหมด" made an early single-scan ride half a day (0.5 x 344)."""
    p = person({N(11, 2): ("05:10",), N(11, 9): ("07:50",), N(11, 16): None, N(11, 8): None, N(11, 10): None, N(11, 3): None})
    assert [d["date"] for d in p["days"] if d["suggest"]] == ["2026-11-02", "2026-11-09"]
    reads["rules"][0]["truck_days"] = None
    got = at.annotate({"ready": True, "month": MONTH, "people": [p], "totals": {"suggested": 2}}, TODAY, True)
    assert [d["date"] for d in got["people"][0]["days"] if d["suggest"]] == ["2026-11-09"] and got["totals"]["suggested"] == 1
    assert dates(got["people"][0]["truck"]["candidates"]) == ["2026-11-02"]


def test_the_bulk_half_day_skips_truck_days(monkeypatch):
    from tests.test_attendance import Fake
    from app import employees as em
    db = Fake()
    stamps = [datetime.fromisoformat(r["punched_at"]) for r in scans_of("W1", {N(11, 2): ("05:10",), N(11, 9): ("07:50",), N(11, 8): None, N(11, 10): None,
                                                                               N(11, 3): None}, regular=("07:50", "20:00"))]
    worker = {"id": "W1", "code": "W1", "prefix": None, "full_name": "ก", "position": "ผลิต", "branch": "สระบุรี", "status": "active", "pay_group": "company"}
    monkeypatch.setattr(attendance, "_load_month", lambda m: attendance.build_month(m, {"W1": worker}, {"W1": stamps}, []))
    for name in ("select", "select_all", "insert", "delete"):
        monkeypatch.setattr(supabase, name, getattr(db, name))
    monkeypatch.setattr(attendance, "has_v26", lambda: True)
    monkeypatch.setattr(em, "has_v21", lambda: True)
    monkeypatch.setattr(em, "today_th", lambda: TODAY)
    db.t["employee_pay_rules"] = [{"employee_id": "W1", "rate2": 344, "rides_with": None, "truck_days": None, "truck_plant": None}]
    db.t["employees"] = [{"id": "W1", "status": "active", "start_date": None, "end_date": None}]
    assert attendance.apply_suggestions(MONTH) == {"applied": 1}
    assert [r["work_date"] for r in db.t["attendance_reviews"]] == ["2026-11-09"]

    def boom(*a, **k):
        raise supabase.SupabaseError("HTTP 500")
    monkeypatch.setattr(at, "_rules", boom)
    with pytest.raises(attendance.InvalidAttendance, match="ข้อเสนอครึ่งวันต้องเว้นวันเด็กรถ"):
        attendance.apply_suggestions(MONTH)


def test_a_rider_with_a_driver_shows_the_drivers_split_read_only(monkeypatch):
    p = lamin()
    driver = {"own": [N(11, 2), N(11, 3), N(11, 9)], "who": "D1 คนขับ", "early": False, "missing": []}
    t = at.block(p, {"rate2": 344, "rides_with": "D1"}, MONTH, driver)
    assert (t["source"], t["driver"], t["days"], t["truck"], t["candidates"], t["open"]) == ("driver", "D1 คนขับ", ["2026-11-02", "2026-11-03"], 2, [], 0)


def test_the_owners_dates_that_do_not_count_are_named_apart():
    p = person({N(11, 10): ("07:50", "15:00"), N(11, 12): None})               # 10/11 short, not decided; 12/11 no day at all
    t = at.block(p, {"rate2": 344, "truck_days": {MONTH: ["2026-11-10", "2026-11-12"]}}, MONTH)
    assert (t["undecided"], t["not_counted"], t["truck"]) == (["2026-11-10"], ["2026-11-12"], 0)


@pytest.mark.parametrize("err", [supabase.SupabaseError("HTTP 500"), httpx.ReadTimeout("slow")])
def test_a_failed_read_never_blanks_the_timetable(monkeypatch, err):
    def boom(ids=None):
        raise err
    monkeypatch.setattr(at, "_rules", boom)
    monkeypatch.setattr(at, "_spans", lambda: {})
    out = at.annotate({"ready": True, "month": MONTH, "people": [person()], "totals": {}}, TODAY, False)
    assert out["truck_error"].startswith("โหลดวันเด็กรถไม่สำเร็จ") and "truck" not in out["people"][0] and out["truck_can_decide"] is False
    assert "edge_starts" not in out["people"][0]


# --------------------------------------------------------------------------------------------- the page's own helpers (Node)
CAND = {"date": "2026-11-02", "in": "05:36", "out": "13:56", "minutes": 500, "usual": "07:51", "early": 135, "short": 220, "single": False, "answer": None}
BLOCK = {"rate2": 344, "source": "owner", "days": ["2026-11-03"], "candidates": [CAND, {**CAND, "date": "2026-11-03", "answer": "truck"}], "open": 1,
         "settled": False, "plant": 25, "truck": 3, "not_counted": [], "undecided": []}


@pytest.mark.skipif(NODE is None, reason="Node is not installed")
def test_the_page_says_the_suggestion_and_what_is_open(tmp_path):
    got = run("""({ ask: atTruckAsk(DATA.c), why: atTruckWhy(DATA.c), single: atTruckAsk({ ...DATA.c, out: null, minutes: null }),
                    line: atTruckLine(DATA.t), other: atTruckLine(DATA.t, false), done: atTruckLine({ ...DATA.t, candidates: [], open: 0, settled: true }),
                    none: atTruckLine({ ...DATA.t, days: [], candidates: [], open: 0, settled: false }),
                    gone: atTruckLine({ ...DATA.t, not_counted: ["2026-11-12"], undecided: ["2026-11-10"] }),
                    drv: atTruckLine({ ...DATA.t, source: "driver", driver: "SB-DR001 คนขับ", waiting: 0 }),
                    split: atTruckSplit(DATA.t), day: atTruckDay({ truck: DATA.t }, "2026-11-03").truck, cand: atTruckDay({ truck: DATA.t }, "2026-11-02").cand.date,
                    plain: atTruckDay({}, "2026-11-02") })""", {"c": CAND, "t": BLOCK}, tmp_path)
    assert got == {"ask": "น่าจะเป็นวันเด็กรถ? เข้า 05:36 ออก 13:56 (8:20 ชม.)", "why": "เข้าเร็วกว่าปกติ 2:15 ชม. (ปกติ 07:51) · ขาดกะ 3:40 ชม.",
                   "single": "น่าจะเป็นวันเด็กรถ? เข้า 05:36 (สแกนขาเดียว ไม่มีเวลาออก)", "line": "วันเด็กรถ (344): รอเลือก 1 วัน — 02/11 · เลือกแล้ว 03/11",
                   "other": "วันเด็กรถ (344): รอเจ้าของเลือก 1 วัน — 02/11 · เลือกแล้ว 03/11",
                   "done": "วันเด็กรถ (344): ยืนยันแล้ว — 03/11", "none": "วันเด็กรถ (344): ยังไม่ได้ยืนยันของงวดนี้ — ไม่มีวันที่น่าสงสัย",
                   "gone": "วันเด็กรถ (344): รอเลือก 1 วัน — 02/11 · เลือกแล้ว 03/11 · 10/11 ยังไม่ได้ตัดสินวันนี้ (อนุมัติ = นับเต็มวันที่ 344)"
                           " · 12/11 ไม่ใช่วันทำงานที่นับ ต้องตรวจ",
                   "drv": "วันเด็กรถ (344): ตามวันที่คนขับออกรถ — SB-DR001 คนขับ · 03/11", "split": "โรงงาน 25 · เด็กรถ 3", "day": True, "cand": "2026-11-02",
                   "plain": {"truck": False, "cand": None}}


@pytest.mark.skipif(NODE is None, reason="Node is not installed")
def test_the_day_row_offers_the_two_buttons_only_to_who_may_answer(tmp_path):
    got = run("""
      var el = (tag, attrs, ...kids) => ({ tag, text: (attrs || {}).text || "", disabled: (attrs || {}).disabled || null,
                                          kids: kids.flat().filter((k) => (k && typeof k === "object") || (typeof k === "string" && k.trim())) });
      const words = (n) => (typeof n === "string" ? [n] : n ? [n.text, ...n.kids.flatMap(words)].filter(Boolean) : []);
      const p = { employee_id: "W1", truck: { ...DATA.t, not_counted: ["2026-11-12"] } };
      const day = (date, flag) => ({ date, flag: flag || "ok", shifts: [{ in: "05:36", out: "13:56" }], review: null });
      at.data = { truck_can_decide: true, truck_ready: true, truck_closed: false };
      const owner = { open: words(atTruckControls(p, day("2026-11-02"))), flagged: words(atTruckControls(p, day("2026-11-02", "short"))),
                      done: words(atTruckControls(p, day("2026-11-03"))), count: atTruckOpen(p),
                      chip: words(atTruckChip(p, day("2026-11-02"))), truck: words(atTruckChip(p, day("2026-11-03"))), head: words(atTruckHead(p)) };
      at.allDays.add("W1");
      const plainAll = atTruckControls(p, day("2026-11-10"));
      at.truckPick.add("W1");
      const plainPick = words(atTruckControls(p, day("2026-11-10")));
      at.truckPick.delete("W1"); at.allDays.delete("W1");
      at.truckBusy = true;
      const busy = atTruckControls(p, day("2026-11-02")).kids.every((b) => b.disabled === true);
      at.truckBusy = false;
      const waits = words(atTruckChip({ ...p, truck: { ...p.truck, undecided: ["2026-11-03"] } }, day("2026-11-03", "short")));
      at.data = { truck_can_decide: false, truck_ready: true };
      const other = { buttons: atTruckControls(p, day("2026-11-02")), chip: words(atTruckChip(p, day("2026-11-03"))), count: atTruckOpen(p),
                      head: words(atTruckHead(p)) };
      at.data = { truck_can_decide: true, truck_ready: false };
      ({ owner, busy, waits, other, before: atTruckOpen(p), plainAll, plainPick })""", {"t": BLOCK}, tmp_path)
    o = got["owner"]
    assert o["open"] == ["ใช่ เด็กรถ", "ไม่ใช่"] and o["flagged"] == ["ใช่ เด็กรถ (อนุมัติเต็มวัน)", "ไม่ใช่"] and o["done"] == ["ไม่ใช่เด็กรถ"]
    assert o["chip"] == ["น่าจะเป็นวันเด็กรถ? เข้า 05:36 ออก 13:56 (8:20 ชม.)", "เข้าเร็วกว่าปกติ 2:15 ชม. (ปกติ 07:51) · ขาดกะ 3:40 ชม."]
    assert o["truck"] == ["เด็กรถ 344"] and o["count"] == 1
    assert o["head"][-2:] == ["ที่เหลือ 1 วันไม่ใช่วันเด็กรถ — ยืนยันงวดนี้", "เอา 12/11 ออกจากวันเด็กรถ"]
    assert got["busy"] is True
    assert got["waits"] == ["เด็กรถ 344", "ยังไม่ได้ตัดสินวันนี้ — อนุมัติ = นับเต็มวันที่ 344"]
    other = got["other"]                                                       # read-only: the chips, no buttons, nothing counted as open
    assert other["buttons"] is None and other["chip"] == ["เด็กรถ 344"] and other["count"] == 0
    assert other["head"][0].startswith("วันเด็กรถ (344): รอเจ้าของเลือก 1 วัน") and len(other["head"]) == 1
    assert got["before"] == 0                                                  # before schema_v101.sql: nothing can be answered
    # an ordinary day gets no เป็นวันเด็กรถ button, even with every day shown -- only after เลือกวันเด็กรถเอง (owner, 29 Nov 2026: เชน)
    assert got["plainAll"] is None and got["plainPick"] == ["เป็นวันเด็กรถ"]
