"""วันเด็กรถ on the timetable (owner, 29 Nov 2026: "when i confirm timetable I should be able to see which days they work as เด็กรถ too, if it
isnt a full day you should suggest possible เด็กรถ days too so i can decide straight away"). app/attendance_truck.py: the suggested days
(pure), the owner's answer into employee_pay_rules.truck_days / truck_plant, the pay page reading it, and the timetable's JSON. Literal
rows and fakes only -- never the live database."""
import json
import uuid
from datetime import datetime

import pytest
from fastapi.testclient import TestClient

from app import attendance, attendance_truck as at
from app import payroll as pw
from app import payroll_rules as pr
from app import supabase, users
from tests.test_payroll import MONTH, N, TODAY, decided, emp, one, prev, rate, rule, scans_of, src
from tests.test_payroll_page import NODE, run

ME = str(uuid.UUID(int=7))


def person(special=None, reviews=(), regular=("07:50", "20:00"), **e):
    """One worker's attendance month as the timetable builds it (attendance.build_month), from a month of scans."""
    rows = scans_of("W1", special, regular=regular)
    stamps = [datetime.fromisoformat(r["punched_at"]) for r in rows]
    worker = {"id": "W1", "code": "W1", "prefix": None, "full_name": "ลามิน ทดสอบ", "position": "ผลิต", "branch": "สระบุรี", "status": "active", "pay_group": "company", **e}
    return attendance.build_month(MONTH, {"W1": worker}, {"W1": stamps}, list(reviews))["people"][0]


LAMIN = {N(11, 2): ("05:36", "13:56"), N(11, 3): ("05:41", "14:53"), N(11, 4): ("05:32", "14:21"), N(10, 30): None, N(11, 5): None, N(11, 6): None}


APPROVED = [decided("W1", N(11, d), "approve") for d in (2, 3, 4)]          # the owner approved the three short days (live, 2026-11)


def lamin():
    return person(LAMIN, APPROVED)


def dates(cands):
    return [c["date"] for c in cands]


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
    assert at.EARLY_MINUTES == 120 and at.SHORT_MINUTES == 120 and at.WINDOW_DAYS == 10


def test_free_hours_people_are_never_short():
    p = person({N(11, 10): ("07:50", "15:00")}, position="เด็กรถ")
    assert not p["fixed"] and at.candidates(p) == []


# --------------------------------------------------------------------------------------------- answers (pure)
def test_answers_follow_truck_days_and_truck_plant():
    r = {"truck_days": {MONTH: ["2026-11-02"]}, "truck_plant": {MONTH: ["2026-11-03"]}}
    assert at.answers(r, MONTH, ["2026-11-02", "2026-11-03", "2026-11-04"]) == {"2026-11-02": "truck", "2026-11-03": "plant", "2026-11-04": None}
    # the pay page's box settled the month: what is not typed there is a plant day
    r = {"truck_days": {MONTH: ["2026-11-02"]}, "truck_plant": {MONTH: "all"}}
    assert at.answers(r, MONTH, ["2026-11-02", "2026-11-04"]) == {"2026-11-02": "truck", "2026-11-04": "plant"}
    assert at.answers({"truck_plant": {MONTH: "all"}}, MONTH, ["2026-11-04"]) == {"2026-11-04": None}       # "all" without a month in the box
    assert at.open_dates(lamin(), {"truck_days": {MONTH: ["2026-11-02"]}}, MONTH) == [N(11, 3), N(11, 4)]
    assert at.open_dates(None, {}, MONTH) == []


def test_yes_and_no_and_the_month_settles_when_nothing_is_open():
    p = lamin()
    opened = lambda r: at.open_dates(p, r, MONTH)  # noqa: E731
    r = {"truck_days": {"2026-10": ["2026-10-02"]}, "truck_plant": None}
    r = at.apply(r, {"month": MONTH, "date": "2026-11-02", "truck": True}, opened)
    assert r["truck_days"] == {"2026-10": ["2026-10-02"], MONTH: ["2026-11-02"]} and r["truck_plant"] is None
    r = at.apply(r, {"month": MONTH, "date": "2026-11-03", "truck": False}, opened)
    assert r["truck_days"][MONTH] == ["2026-11-02"] and r["truck_plant"] == {MONTH: ["2026-11-03"]}
    r = at.apply(r, {"month": MONTH, "date": "2026-11-04", "truck": True}, opened)
    assert r["truck_days"][MONTH] == ["2026-11-02", "2026-11-04"] and opened(r) == []
    # changed back: 03/11 was a ride after all; 02/11 was not
    r = at.apply(r, {"month": MONTH, "date": "2026-11-03", "truck": True}, opened)
    r = at.apply(r, {"month": MONTH, "date": "2026-11-02", "truck": False}, opened)
    assert r["truck_days"][MONTH] == ["2026-11-03", "2026-11-04"] and r["truck_plant"] == {MONTH: ["2026-11-02"]}


def test_all_no_settles_the_month_with_none():
    p = person({N(11, 25): ("04:29", "17:56")})
    r = at.apply({"truck_days": None}, {"month": MONTH, "date": "2026-11-25", "truck": False}, lambda r: at.open_dates(p, r, MONTH))
    assert r["truck_days"] == {MONTH: []} and r["truck_plant"] == {MONTH: ["2026-11-25"]}
    assert pw.truck_marks(r, MONTH) == []                                     # the pay page: settled, no truck day


def test_a_no_before_the_last_one_does_not_settle_and_settle_says_the_rest_are_plant():
    p = lamin()
    opened = lambda r: at.open_dates(p, r, MONTH)  # noqa: E731
    r = at.apply({}, {"month": MONTH, "date": "2026-11-02", "truck": False}, opened)
    assert r["truck_days"] is None and pw.truck_marks(r, MONTH) is None      # 03/11, 04/11 still open: not settled
    r = at.apply(r, {"month": MONTH, "settle": True}, opened)
    assert r["truck_days"] == {MONTH: []} and r["truck_plant"] == {MONTH: ["2026-11-02", "2026-11-03", "2026-11-04"]}
    # a month the box settled ("all") keeps it whatever is answered
    r = at.apply({"truck_days": {MONTH: ["2026-11-02"]}, "truck_plant": {MONTH: "all"}}, {"month": MONTH, "date": "2026-11-02", "truck": False}, opened)
    assert r["truck_days"] == {MONTH: []} and r["truck_plant"] == {MONTH: "all"}


def test_an_answer_is_checked():
    assert at.clean({"month": MONTH, "date": "2026-11-02", "truck": True}) == {"month": MONTH, "date": "2026-11-02", "truck": True}
    assert at.clean({"month": MONTH, "settle": True}) == {"month": MONTH, "settle": True}
    for bad, say in (({"month": "11/2026", "date": "2026-11-02", "truck": True}, "งวดไม่ถูกต้อง"), ({"month": MONTH, "date": "2026-11-02"}, "ใช่ เด็กรถ / ไม่ใช่"),
                     ({"month": MONTH, "date": "2026-11-26", "truck": True}, "ต้องอยู่ในงวด 26/10/2026 - 25/11/2026"),
                     ({"month": MONTH, "date": "2026-11-02", "truck": "yes"}, "ใช่ เด็กรถ / ไม่ใช่"), (["x"], "ไม่มีอะไรให้บันทึก")):
        with pytest.raises(at.TruckError, match=say):
            at.clean(bad)


# --------------------------------------------------------------------------------------------- the save path
@pytest.fixture
def fake(monkeypatch):
    from app import payroll_close
    state = {"rule": {"employee_id": ME, "pay_group": "DAY", "rate2": 344, "rides_with": None, "route_until": None, "truck_days": None, "truck_plant": None},
             "writes": [], "has_plant": True, "closed": set(), "forgot": 0, "driver": {}}

    def update(table, match, values):
        assert table == "employee_pay_rules" and match == {"employee_id": f"eq.{ME}"} and set(values) <= {"truck_days", "truck_plant", "updated_at"}
        state["writes"].append(values)
        state["rule"].update({k: v for k, v in values.items() if k != "updated_at"})
        return [dict(state["rule"])]

    monkeypatch.setattr(at, "_rules", lambda ids=None: ([dict(state["rule"])] if state["rule"] else [], state["has_plant"]))
    monkeypatch.setattr(at, "_person_month", lambda eid, month: lamin() if eid == ME else None)
    monkeypatch.setattr(at, "_drivers", lambda rules, month, today: state["driver"])
    monkeypatch.setattr(payroll_close, "is_closed", lambda m: m in state["closed"])
    monkeypatch.setattr(supabase, "update", update)
    monkeypatch.setattr(pw, "forget", lambda: state.__setitem__("forgot", state["forgot"] + 1))
    return state


def test_yes_writes_the_pay_rules_truck_days_and_the_last_answer_settles(fake):
    got = at.answer(ME, {"month": MONTH, "date": "2026-11-02", "truck": True}, TODAY)["truck"]
    assert fake["rule"]["truck_days"] == {MONTH: ["2026-11-02"]} and fake["forgot"] == 1
    assert (got["days"], got["truck"], got["open"], got["settled"]) == (["2026-11-02"], 1, 2, False)
    at.answer(ME, {"month": MONTH, "date": "2026-11-03", "truck": True}, TODAY)
    got = at.answer(ME, {"month": MONTH, "date": "2026-11-04", "truck": False}, TODAY)["truck"]
    assert fake["rule"]["truck_days"] == {MONTH: ["2026-11-02", "2026-11-03"]} and fake["rule"]["truck_plant"] == {MONTH: ["2026-11-04"]}
    assert (got["open"], got["settled"], [c["answer"] for c in got["candidates"]]) == (0, True, ["truck", "truck", "plant"])
    n = len(fake["writes"])
    at.answer(ME, {"month": MONTH, "date": "2026-11-04", "truck": False}, TODAY)          # the same answer again: nothing written
    assert len(fake["writes"]) == n


def test_what_is_refused(fake):
    fake["closed"].add(MONTH)
    with pytest.raises(at.TruckError, match="ปิดแล้ว"):
        at.answer(ME, {"month": MONTH, "date": "2026-11-02", "truck": True}, TODAY)
    fake["closed"].clear()
    fake["has_plant"] = False
    with pytest.raises(at.TruckError, match="schema_v101.sql"):
        at.answer(ME, {"month": MONTH, "date": "2026-11-02", "truck": True}, TODAY)
    fake["has_plant"] = True
    fake["driver"] = {"D1": {"own": [N(11, 2)], "who": "D1 คนขับ", "early": False, "missing": []}}
    fake["rule"]["rides_with"] = "D1"
    with pytest.raises(at.TruckError, match="ตามวันที่คนขับออกรถ"):
        at.answer(ME, {"month": MONTH, "date": "2026-11-02", "truck": True}, TODAY)
    fake["rule"].update(rides_with=None, rate2=None)
    with pytest.raises(at.TruckError, match="ไม่มีอัตราที่สอง"):
        at.answer(ME, {"month": MONTH, "date": "2026-11-02", "truck": True}, TODAY)
    with pytest.raises(at.TruckError, match="รหัสพนักงานไม่ถูกต้อง"):
        at.answer("nope", {"month": MONTH, "date": "2026-11-02", "truck": True}, TODAY)
    assert fake["writes"] == []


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
    # the timetable tells the page who may answer: the same test as the endpoint above
    monkeypatch.setattr(at, "get_month", lambda month, today, owner: {"ready": True, "owner": owner})
    monkeypatch.setattr(main.employees, "check_pin", lambda pin: None)
    assert c.get("/api/attendance", headers={"X-App-Token": "secret"}).json() == {"ready": True, "owner": True}
    assert c.get("/api/attendance", headers={"X-App-Token": "u_hr"}).json() == {"ready": True, "owner": False}


def test_the_pay_pages_box_settles_the_timetables_suggestions(monkeypatch):
    from tests.test_payroll_links import FakeDb
    db = FakeDb(rules=[{"employee_id": ME, "pay_group": "DAY", "rate2": 344, "rides_with": None, "truck_days": None, "truck_plant": {"2026-10": ["2026-10-02"]}}], people=(ME,))
    for name in ("select", "update", "insert"):
        monkeypatch.setattr(supabase, name, getattr(db, name))
    monkeypatch.setattr(pw, "forget", lambda: None)
    pr.save(ME, {"truck_days": {"month": MONTH, "days": "2, 3, 4"}}, TODAY)
    assert db.rules[ME]["truck_plant"] == {"2026-10": ["2026-10-02"], MONTH: "all"}
    pr.save(ME, {"truck_days": {"month": MONTH, "clear": True}}, TODAY)      # forgotten: the timetable asks again
    assert db.rules[ME]["truck_plant"] == {"2026-10": ["2026-10-02"]} and db.rules[ME]["truck_days"] is None


# --------------------------------------------------------------------------------------------- the pay page reads it
def rider(truck_plant, **kw):
    s = src(employees=[emp("W1", "ลามิน ทดสอบ")], rules=[rule("W1", rate2=344, **kw)], rates=[rate("W1")], pay_prev=[prev("W1")],
            punches=scans_of("W1", {N(11, 2): ("05:00", "13:30"), N(11, 3): ("05:05", "14:00")}), attendance_reviews=[decided("W1", N(11, 2), "approve"),
                                                                                                                    decided("W1", N(11, 3), "approve")])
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
    plant = [{"employee_id": "W1", "truck_plant": {MONTH: ["2026-11-03"]}}]
    c = days(pw.build(rider(plant, truck_days={MONTH: ["2026-11-02"]}), MONTH, TODAY))
    assert (c["state"], c["split"]) == ("ok", {"plant": 30, "truck": 1}) and "ยังไม่ได้เลือก" not in c["note"]
    # settled in the box ("all"): green too
    plant = [{"employee_id": "W1", "truck_plant": {MONTH: "all"}}]
    assert days(pw.build(rider(plant, truck_days={MONTH: []}), MONTH, TODAY))["state"] == "ok"


def test_without_schema_v101_the_pay_page_reads_as_before():
    c = days(pw.build(rider(pw.ABSENT, truck_days={MONTH: []}), MONTH, TODAY))
    assert (c["state"], c["split"]) == ("ok", {"plant": 31, "truck": 0}) and "ยังไม่ได้เลือก" not in c["note"]


# --------------------------------------------------------------------------------------------- the timetable's JSON
def test_the_timetable_carries_each_second_rate_persons_truck_days(monkeypatch):
    first, other = lamin(), {**person(), "employee_id": "W2", "code": "W2"}
    out = {"ready": True, "month": MONTH, "people": [first, other], "totals": {"people": 2}}
    monkeypatch.setattr(at, "_rules", lambda ids=None: ([{"employee_id": "W1", "rate2": 344, "rides_with": None, "truck_days": {MONTH: ["2026-11-02"]},
                                                          "truck_plant": None}], True))
    monkeypatch.setattr(at, "_drivers", lambda rules, month, today: {})
    from app import payroll_close
    monkeypatch.setattr(payroll_close, "is_closed", lambda m: False)
    got = at.annotate(out, TODAY, True)
    t = got["people"][0]["truck"]
    assert set(t) == {"rate2", "source", "driver", "days", "not_counted", "truck", "plant", "settled", "whole", "candidates", "open", "waiting"}
    assert (t["source"], t["days"], t["truck"], t["open"], t["settled"], t["rate2"]) == ("owner", ["2026-11-02"], 1, 2, False, 344)
    assert set(t["candidates"][0]) == {"date", "in", "out", "minutes", "usual", "early", "short", "single", "answer"}
    assert [c["answer"] for c in t["candidates"]] == ["truck", None, None]
    assert "truck" not in got["people"][1] and got["totals"]["truck_open"] == 2 and got["totals"]["truck_people"] == 1
    assert (got["truck_can_decide"], got["truck_ready"], got["truck_closed"]) == (True, True, False)
    json.dumps(got)                                                            # plain JSON


def test_a_rider_with_a_driver_shows_the_drivers_split_read_only(monkeypatch):
    p = lamin()
    driver = {"own": [N(11, 2), N(11, 3), N(11, 9)], "who": "D1 คนขับ", "early": False, "missing": []}
    t = at.block(p, {"rate2": 344, "rides_with": "D1"}, MONTH, driver)
    assert (t["source"], t["driver"], t["days"], t["truck"], t["candidates"], t["open"]) == ("driver", "D1 คนขับ", ["2026-11-02", "2026-11-03"], 2, [], 0)


def test_a_failed_read_never_blanks_the_timetable(monkeypatch):
    def boom(ids=None):
        raise supabase.SupabaseError("HTTP 500")
    monkeypatch.setattr(at, "_rules", boom)
    out = at.annotate({"ready": True, "month": MONTH, "people": [person()], "totals": {}}, TODAY, False)
    assert out["truck_error"].startswith("โหลดวันเด็กรถไม่สำเร็จ") and "truck" not in out["people"][0] and out["truck_can_decide"] is False


# --------------------------------------------------------------------------------------------- the page's own helpers (Node)
@pytest.mark.skipif(NODE is None, reason="Node is not installed")
def test_the_page_says_the_suggestion_and_what_is_open(tmp_path):
    c = {"date": "2026-11-02", "in": "05:36", "out": "13:56", "minutes": 500, "usual": "07:51", "early": 135, "short": 220, "single": False, "answer": None}
    t = {"rate2": 344, "source": "owner", "days": ["2026-11-03"], "candidates": [c, {**c, "date": "2026-11-03", "answer": "truck"}], "open": 1, "settled": False,
         "plant": 25, "truck": 3, "not_counted": []}
    got = run("""({ ask: atTruckAsk(DATA.c), why: atTruckWhy(DATA.c), single: atTruckAsk({ ...DATA.c, out: null, minutes: null }),
                    line: atTruckLine(DATA.t), done: atTruckLine({ ...DATA.t, candidates: [], open: 0, settled: true }),
                    none: atTruckLine({ ...DATA.t, days: [], candidates: [], open: 0, settled: false }),
                    drv: atTruckLine({ ...DATA.t, source: "driver", driver: "SB-DR001 คนขับ", waiting: 0 }),
                    split: atTruckSplit(DATA.t), day: atTruckDay({ truck: DATA.t }, "2026-11-03").truck, cand: atTruckDay({ truck: DATA.t }, "2026-11-02").cand.date,
                    plain: atTruckDay({}, "2026-11-02") })""", {"c": c, "t": t}, tmp_path)
    assert got == {"ask": "น่าจะเป็นวันเด็กรถ? เข้า 05:36 ออก 13:56 (8:20 ชม.)", "why": "เข้าเร็วกว่าปกติ 2:15 ชม. (ปกติ 07:51) · ขาดกะ 3:40 ชม.",
                   "single": "น่าจะเป็นวันเด็กรถ? เข้า 05:36 (สแกนขาเดียว ไม่มีเวลาออก)", "line": "วันเด็กรถ (344): รอเลือก 1 วัน — 02/11",
                   "done": "วันเด็กรถ (344): ยืนยันแล้ว — 03/11", "none": "วันเด็กรถ (344): ยังไม่ได้ยืนยันของงวดนี้ — ไม่มีวันที่น่าสงสัย",
                   "drv": "วันเด็กรถ (344): ตามวันที่คนขับออกรถ — SB-DR001 คนขับ · 03/11", "split": "โรงงาน 25 · เด็กรถ 3", "day": True, "cand": "2026-11-02",
                   "plain": {"truck": False, "cand": None}}


@pytest.mark.skipif(NODE is None, reason="Node is not installed")
def test_the_day_row_offers_the_two_buttons_only_to_who_may_answer(tmp_path):
    c = {"date": "2026-11-02", "in": "05:36", "out": "13:56", "minutes": 500, "usual": "07:51", "early": 135, "short": 220, "single": False, "answer": None}
    t = {"rate2": 344, "source": "owner", "days": ["2026-11-03"], "candidates": [c, {**c, "date": "2026-11-03", "answer": "truck"}], "open": 1, "settled": False,
         "plant": 25, "truck": 3, "not_counted": []}
    got = run("""
      var el = (tag, attrs, ...kids) => ({ tag, text: (attrs || {}).text || "", kids: kids.flat().filter((k) => k && typeof k === "object") });
      const words = (n) => (n ? [n.text, ...n.kids.flatMap(words)].filter(Boolean) : []);
      const p = { employee_id: "W1", truck: DATA.t }, day = (date) => ({ date, shifts: [{ in: "05:36", out: "13:56" }], review: null });
      at.data = { truck_can_decide: true, truck_ready: true, truck_closed: false };
      const owner = { open: words(atTruckControls(p, day("2026-11-02"))), done: words(atTruckControls(p, day("2026-11-03"))),
                      chip: words(atTruckChip(p, day("2026-11-02"))), truck: words(atTruckChip(p, day("2026-11-03"))), head: words(atTruckHead(p)) };
      at.data = { truck_can_decide: false, truck_ready: true };
      ({ owner, other: atTruckControls(p, day("2026-11-02")), otherChip: words(atTruckChip(p, day("2026-11-03"))) })""", {"t": t}, tmp_path)
    assert got["owner"]["open"] == ["ใช่ เด็กรถ", "ไม่ใช่"] and got["owner"]["done"] == ["ไม่ใช่เด็กรถ"]
    assert got["owner"]["chip"] == ["น่าจะเป็นวันเด็กรถ? เข้า 05:36 ออก 13:56 (8:20 ชม.)", "เข้าเร็วกว่าปกติ 2:15 ชม. (ปกติ 07:51) · ขาดกะ 3:40 ชม."]
    assert got["owner"]["truck"] == ["เด็กรถ 344"] and got["owner"]["head"][-1] == "ที่เหลือ 1 วันไม่ใช่วันเด็กรถ — ยืนยันงวดนี้"
    assert got["other"] is None and got["otherChip"] == ["เด็กรถ 344"]                 # read-only: the chips, no buttons
