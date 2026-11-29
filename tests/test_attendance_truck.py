"""วันเด็กรถ on the timetable (owner, 29 Nov 2026: "when i confirm timetable I should be able to see which days they work as เด็กรถ too", then
"you auto click 'เป็นเด็กรถ' for me when detecting. But the button should be an off switch for me in that case instead, so its one system").
app/attendance_truck.py: the detected days (pure), the month's เด็กรถ days from them and the owner's switches (pure), a switch written into
employee_pay_rules.truck_days / truck_plant, the pay page reading it, and the timetable's JSON and page. Literal rows and fakes only --
never the live database."""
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
    assert (t["plant"], t["truck"]) == (15, 1) and dates(t["candidates"]) == ["2026-11-12"]
    assert at.span_of(MONTH, {"end_date": "2026-11-20", "status": "resigned"}) == (N(10, 26), N(11, 20))
    assert at.effective_of(p, {}, MONTH, span)["days"] == ["2026-11-12"]


# --------------------------------------------------------------------------------------------- the month's เด็กรถ days (pure)
D2, D3, D4 = "2026-11-02", "2026-11-03", "2026-11-04"


def test_detected_days_count_by_themselves_and_the_switches_change_them():
    """Owner, 29 Nov 2026: "you auto click 'เป็นเด็กรถ' for me when detecting. But the button should be an off switch for me in that
    case instead, so its one system". effective = (detected - no) | yes, outside the pay page's box."""
    det = [D2, D3, D4]
    got = at.effective(det, None, MONTH)
    assert got == {"days": det, "auto": det, "unchecked": det, "off": [], "whole": False}
    r = {"truck_days": {MONTH: [D2, "2026-11-10"]}, "truck_plant": {MONTH: plant([D3])}}            # 02 checked, 03 off, 10 by hand
    assert at.effective(det, r, MONTH) == {"days": [D2, D4, "2026-11-10"], "auto": [D2, D4], "unchecked": [D4], "off": [D3], "whole": False}
    # nothing detected, nothing switched: no เด็กรถ day -- the month is never "unsettled" any more
    assert at.effective([], {}, MONTH) == {"days": [], "auto": [], "unchecked": [], "off": [], "whole": False}
    # the box settled the month: what is typed there is the whole list, as before
    boxed = {"truck_days": {MONTH: [D2]}, "truck_plant": {MONTH: plant(box=True)}}
    assert at.effective(det, boxed, MONTH) == {"days": [D2], "auto": [], "unchecked": [], "off": [D3, D4], "whole": True}
    assert at.effective(det, {"truck_days": {MONTH: []}, "truck_plant": {MONTH: plant(box=True)}}, MONTH)["days"] == []
    # the box mark with no month typed is no box; another month's switches are not this one's
    assert at.effective(det, {"truck_plant": {MONTH: plant(box=True)}, "truck_days": {"2026-10": [D2]}}, MONTH)["days"] == det
    assert at.effective_of(lamin(), {}, MONTH)["unchecked"] == det and at.effective_of(None, {}, MONTH)["days"] == []
    # the first shapes of truck_plant still read
    assert at.plant_of({"truck_plant": {MONTH: [D3]}}, MONTH) == ({D3}, False)
    assert at.plant_of({"truck_plant": {MONTH: "all"}}, MONTH) == (set(), True)
    assert at.plant_of({"truck_plant": None}, MONTH) == (set(), False)
    assert at.marks({"truck_days": {MONTH: [D2]}, "truck_plant": {MONTH: plant([D3], box=True)}}, MONTH) == ({D2}, {D3}, True)


def switch(rule, date=None, truck=True, confirm=False, det=(D2, D3, D4)):
    values = {"month": MONTH, "confirm": True} if confirm else {"month": MONTH, "date": date, "truck": truck}
    return at.apply(rule, values, set(det))


def test_what_a_switch_writes():
    """on = into yes, out of no; off = out of yes, into no only when detected; ถูกแล้ว = on; confirm = every automatic day still รอตรวจ."""
    r = {"truck_days": {"2026-10": ["2026-10-02"]}, "truck_plant": None}
    r = switch(r, D3, False)                                                    # a detected day off
    assert r["truck_days"] == {"2026-10": ["2026-10-02"]} and r["truck_plant"] == {MONTH: plant([D3])}
    assert at.effective([D2, D3, D4], r, MONTH)["days"] == [D2, D4]
    r = switch(r, D3, True)                                                     # back on: checked now, not รอตรวจ again
    assert r["truck_days"][MONTH] == [D3] and r["truck_plant"][MONTH] == plant()
    assert at.effective([D2, D3, D4], r, MONTH)["unchecked"] == [D2, D4]
    r = switch(r, D2, True)                                                     # ถูกแล้ว on an automatic day
    assert r["truck_days"][MONTH] == [D2, D3]
    r = switch(r, confirm=True)                                                 # the rest are right
    assert r["truck_days"][MONTH] == [D2, D3, D4] and at.effective([D2, D3, D4], r, MONTH)["unchecked"] == []
    assert switch(r, confirm=True) == r                                         # nothing left: nothing changes


def test_a_day_switched_on_by_hand_and_off_again_leaves_nothing():
    r = switch({"truck_days": None, "truck_plant": None}, "2026-11-10", True)
    assert r["truck_days"] == {MONTH: ["2026-11-10"]} and at.effective([], r, MONTH)["days"] == ["2026-11-10"]
    r = switch(r, "2026-11-10", False)
    assert r["truck_days"] is None and r["truck_plant"] == {MONTH: plant()}     # the pay page's box shows nothing typed
    assert at.effective([D2], r, MONTH)["days"] == [D2]                         # the automatic day is untouched


def test_a_switch_in_a_month_the_box_settled_keeps_the_box():
    boxed = {"truck_days": {MONTH: [D2]}, "truck_plant": {MONTH: plant(box=True)}}
    r = switch(boxed, D2, False)
    assert r["truck_days"] == {MONTH: []} and r["truck_plant"] == {MONTH: plant([D2], box=True)}  # [] = the box's whole list: none
    assert at.effective([D2, D3], r, MONTH)["days"] == []
    r = switch(r, D3, True)
    assert r["truck_days"] == {MONTH: [D3]} and at.effective([D2, D3], r, MONTH) == {"days": [D3], "auto": [], "unchecked": [], "off": [D2], "whole": True}


def test_the_box_and_the_timetable_never_undo_each_other():
    """Review, 29 Nov 2026: 02/11 switched off on the timetable, then 03/11 typed in the box, then the box cleared -- 02/11 is still off."""
    r = {"truck_plant": {MONTH: plant([D2]), "2026-10": plant(["2026-10-05"])}}
    r = {**r, "truck_plant": at.with_box(r, MONTH, True)}
    assert r["truck_plant"] == {MONTH: plant([D2], box=True), "2026-10": plant(["2026-10-05"])}
    r = {**r, "truck_plant": at.with_box(r, MONTH, False)}
    assert r["truck_plant"][MONTH] == plant([D2])
    assert at.effective([D2, D3], r, MONTH)["days"] == [D3]
    # without schema_v101.sql the box's months read as settled in the box (nothing could be switched off)
    assert at.box_only({"truck_days": {MONTH: []}})["truck_plant"] == {MONTH: plant(box=True)}
    assert at.box_only({"truck_days": None})["truck_plant"] is None


def test_a_switch_is_checked():
    assert at.clean({"month": MONTH, "date": D2, "truck": True}) == {"month": MONTH, "date": D2, "truck": True}
    assert at.clean({"month": MONTH, "confirm": True}) == {"month": MONTH, "confirm": True}
    for bad, say in (({"month": "11/2026", "date": D2, "truck": True}, "งวดไม่ถูกต้อง"), ({"month": MONTH, "date": D2}, "เลือก เปิด / ปิด เด็กรถ"),
                     ({"month": MONTH, "date": "2026-11-26", "truck": True}, "ต้องอยู่ในงวด 26/10/2026 - 25/11/2026"),
                     ({"month": MONTH, "date": D2, "truck": "yes"}, "เลือก เปิด / ปิด เด็กรถ"), ({"month": MONTH, "settle": True}, "เลือก เปิด / ปิด เด็กรถ"),
                     (["x"], "ไม่มีอะไรให้บันทึก")):
        with pytest.raises(at.TruckError, match=say):
            at.clean(bad)


# --------------------------------------------------------------------------------------------- the save path
STAMP = "2026-11-29T06:00:00+00:00"


@pytest.fixture
def fake(monkeypatch):
    state = {"rule": {"employee_id": ME, "pay_group": "DAY", "rate2": 344, "rides_with": None, "route_until": None, "truck_days": None, "truck_plant": None,
                      "updated_at": STAMP},
             "writes": [], "has_plant": True, "forgot": 0, "driver": {}, "lost": 0, "reads": 0, "person": lamin,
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

    def never(*a, **k):
        raise AssertionError("only the pay rule is written")

    monkeypatch.setattr(at, "_rules", rules)
    monkeypatch.setattr(at, "_person_month", lambda eid, month: ((state["person"](), state["emp"]) if eid == ME else (None, None)))
    monkeypatch.setattr(at, "_drivers", lambda rules, month, today: state["driver"])
    monkeypatch.setattr(supabase, "update", update)
    for name in ("insert", "upsert", "delete"):
        if hasattr(supabase, name):
            monkeypatch.setattr(supabase, name, never)
    monkeypatch.setattr(pw, "forget", lambda: state.__setitem__("forgot", state["forgot"] + 1))
    return state


def states(t):
    return [c["state"] for c in t["candidates"]]


def test_switching_off_on_and_checking_on_the_save_path(fake):
    got = at.person_block(ME, MONTH, TODAY)["truck"]
    assert (got["days"], got["truck"], got["open"], states(got)) == ([D2, D3, D4], 3, 3, ["auto", "auto", "auto"])
    got = at.answer(ME, {"month": MONTH, "date": D3, "truck": False}, TODAY)["truck"]
    assert fake["rule"]["truck_plant"] == {MONTH: plant([D3])} and fake["rule"]["truck_days"] is None and fake["forgot"] == 1
    assert (got["days"], got["truck"], got["open"], got["off"], states(got)) == ([D2, D4], 2, 2, [D3], ["auto", "off", "auto"])
    got = at.answer(ME, {"month": MONTH, "date": D2, "truck": True}, TODAY)["truck"]          # ถูกแล้ว
    assert fake["rule"]["truck_days"] == {MONTH: [D2]} and (got["open"], states(got)) == (1, ["checked", "off", "auto"])
    got = at.answer(ME, {"month": MONTH, "date": D3, "truck": True}, TODAY)["truck"]          # back on
    assert fake["rule"]["truck_days"] == {MONTH: [D2, D3]} and fake["rule"]["truck_plant"] == {MONTH: plant()}
    got = at.answer(ME, {"month": MONTH, "confirm": True}, TODAY)["truck"]                    # เด็กรถอัตโนมัติถูกทั้งหมด
    assert fake["rule"]["truck_days"] == {MONTH: [D2, D3, D4]} and (got["open"], got["unchecked"], got["auto"]) == (0, [], [D2, D3, D4])
    n = len(fake["writes"])
    at.answer(ME, {"month": MONTH, "confirm": True}, TODAY)                                   # nothing left: nothing written
    at.answer(ME, {"month": MONTH, "date": D4, "truck": True}, TODAY)
    assert len(fake["writes"]) == n


def test_checking_a_flagged_day_never_decides_its_flag(fake):
    """ถูกแล้ว on a day that is also a flagged day nobody decided: only the pay rule is written (the fixture refuses any other write);
    the day stays undecided and is not counted until อนุมัติ / ครึ่งวัน ... is chosen (a separate decision)."""
    fake["person"] = lambda: person(LAMIN)                                      # the three short days not decided
    got = at.answer(ME, {"month": MONTH, "date": D2, "truck": True}, TODAY)["truck"]
    assert fake["rule"]["truck_days"] == {MONTH: [D2]} and len(fake["writes"]) == 1
    assert (got["days"], got["undecided"], got["truck"], got["waiting"]) == ([D2, D3, D4], [D2, D3, D4], 0, 3)


def test_two_quick_switches_never_lose_one(fake):
    """Review, 29 Nov 2026: the write is made only on the rule as it was read (updated_at); changed since, it is read again."""
    fake["rule"]["truck_days"] = {MONTH: [D2]}                                  # what the other switch wrote just before
    fake["lost"] = 1
    at.answer(ME, {"month": MONTH, "date": D3, "truck": True}, TODAY)
    assert fake["rule"]["truck_days"] == {MONTH: [D2, D3]} and fake["reads"] == 2 and len(fake["writes"]) == 1
    fake["lost"] = at.TRIES
    with pytest.raises(at.TruckConflict, match="โหลดหน้าใหม่"):
        at.answer(ME, {"month": MONTH, "date": D4, "truck": False}, TODAY)
    assert issubclass(at.TruckConflict, pw.PayrollConflict)                     # 409 (main._pw_call)


def test_what_is_refused(fake):
    fake["has_plant"] = False
    with pytest.raises(at.TruckError, match="schema_v101.sql"):
        at.answer(ME, {"month": MONTH, "date": D2, "truck": False}, TODAY)
    fake["has_plant"] = True
    fake["driver"] = {"D1": {"own": [N(11, 2)], "who": "D1 คนขับ", "early": False, "missing": []}}
    fake["rule"]["rides_with"] = "D1"
    with pytest.raises(at.TruckError, match="ตามวันที่คนขับออกรถ"):
        at.answer(ME, {"month": MONTH, "date": D2, "truck": False}, TODAY)
    fake["rule"]["rides_with"] = None
    fake["person"] = lambda: {**lamin(), "branch": "แก่งคอย"}                 # his days are his work record, not this page's
    with pytest.raises(at.TruckError, match="ไม่ได้มาจากหน้าเวลาทำงาน"):
        at.answer(ME, {"month": MONTH, "date": D2, "truck": False}, TODAY)
    fake["person"] = lamin
    fake["rule"].update(rate2=None)
    with pytest.raises(at.TruckError, match="ไม่มีอัตราที่สอง"):
        at.answer(ME, {"month": MONTH, "date": D2, "truck": False}, TODAY)
    with pytest.raises(at.TruckError, match="รหัสพนักงานไม่ถูกต้อง"):
        at.answer("nope", {"month": MONTH, "date": D2, "truck": False}, TODAY)
    assert fake["writes"] == []


def test_one_persons_block_is_read_again_after_a_decision(fake):
    """GET /api/attendance/truck/<id>: the timetable's refresh of one card after a flag is decided (not the whole month)."""
    got = at.person_block(ME, MONTH, TODAY)
    assert got["employee_id"] == ME and got["truck"]["open"] == 3 and got["truck"]["source"] == "owner"
    fake["has_plant"] = False
    fake["rule"]["truck_days"] = {MONTH: []}                                    # settled in the box before schema_v101.sql
    t = at.person_block(ME, MONTH, TODAY)["truck"]
    assert (t["open"], t["days"], t["whole"]) == (0, [], True)
    fake["rule"]["rate2"] = None
    assert at.person_block(ME, MONTH, TODAY)["truck"] is None
    with pytest.raises(at.TruckError, match="งวดไม่ถูกต้อง"):
        at.person_block(ME, "x", TODAY)


def test_the_switch_is_the_owners_only_like_the_pay_rule(fake, monkeypatch):
    from app import main
    object.__setattr__(main.settings, "app_token", "secret")
    monkeypatch.setattr(main.supabase, "configured", lambda: True)
    monkeypatch.setattr(users, "session_user", lambda t: {"id": 1, "name": "ก", "username": "a1", "menus": ["payroll", "attendance"]} if t == "u_hr" else None)
    monkeypatch.setattr(users, "is_owner_user", lambda u: False)
    c = TestClient(main.app)
    url, body = f"/api/payroll/truck-day/{ME}", {"month": MONTH, "date": D2, "truck": False}
    assert c.put(url, json=body, headers={"X-App-Token": "u_hr"}).status_code == 403
    assert c.put(url, json=body).status_code == 403 and fake["writes"] == []
    bad = c.put(url, json={**body, "truck": "x"}, headers={"X-App-Token": "secret"})
    assert bad.status_code == 400 and "เลือก เปิด / ปิด เด็กรถ" in bad.json()["detail"]
    ok = c.put(url, json=body, headers={"X-App-Token": "secret"})
    assert ok.status_code == 200 and ok.json()["truck"]["days"] == [D3, D4] and len(fake["writes"]) == 1
    fake["lost"] = at.TRIES
    assert c.put(url, json={**body, "date": D3}, headers={"X-App-Token": "secret"}).status_code == 409
    # the timetable tells the page who may switch: the same test as the endpoint above
    monkeypatch.setattr(at, "get_month", lambda month, today, owner: {"ready": True, "owner": owner})
    monkeypatch.setattr(main.employees, "check_pin", lambda pin: None)
    assert c.get("/api/attendance", headers={"X-App-Token": "secret"}).json() == {"ready": True, "owner": True}
    assert c.get("/api/attendance", headers={"X-App-Token": "u_hr"}).json() == {"ready": True, "owner": False}
    # one card read again: whoever sees the timetable (its own lock)
    r = c.get(f"/api/attendance/truck/{ME}?month={MONTH}", headers={"X-App-Token": "u_hr"})
    assert r.status_code == 200 and r.json()["truck"]["days"] == [D3, D4]
    assert c.get(f"/api/attendance/truck/{ME}?month={MONTH}").status_code in (401, 403)
    assert c.get(f"/api/attendance/truck/{ME}?month=bad", headers={"X-App-Token": "secret"}).status_code == 400


def test_the_pay_pages_box_marks_the_month_and_clearing_it_goes_back_to_automatic(monkeypatch):
    from tests.test_payroll_links import FakeDb
    db = FakeDb(rules=[{"employee_id": ME, "pay_group": "DAY", "rate2": 344, "rides_with": None, "truck_days": None,
                        "truck_plant": {"2026-10": plant(["2026-10-02"]), MONTH: plant(["2026-11-04"])}}], people=(ME,))
    for name in ("select", "update", "insert"):
        monkeypatch.setattr(supabase, name, getattr(db, name))
    monkeypatch.setattr(pw, "forget", lambda: None)
    pr.save(ME, {"truck_days": {"month": MONTH, "days": "2, 3"}}, TODAY)
    assert db.rules[ME]["truck_plant"] == {"2026-10": plant(["2026-10-02"]), MONTH: plant(["2026-11-04"], box=True)}
    assert at.effective([D2, D4, "2026-11-25"], db.rules[ME], MONTH)["days"] == [D2, D3]          # the typed list is the whole list
    pr.save(ME, {"truck_days": {"month": MONTH, "clear": True}}, TODAY)      # forgotten: the box mark goes, the switches stay
    assert db.rules[ME]["truck_plant"] == {"2026-10": plant(["2026-10-02"]), MONTH: plant(["2026-11-04"])} and db.rules[ME]["truck_days"] is None
    assert at.effective([D2, D4, "2026-11-25"], db.rules[ME], MONTH)["days"] == [D2, "2026-11-25"]  # automatic again, 04/11 still off
    n = len(db.writes)
    pr.save(ME, {"truck_days": {"month": "2026-09", "clear": True}}, TODAY)  # a month never written: nothing to take back
    assert all("truck_plant" not in w[3] for w in db.writes[n:])


# --------------------------------------------------------------------------------------------- the pay page reads it
RIDES = {N(11, 2): ("05:00", "13:30"), N(11, 3): ("05:05", "14:00")}


def rider(truck_plant, reviews=None, special=RIDES, **kw):
    s = src(employees=[emp("W1", "ลามิน ทดสอบ")], rules=[rule("W1", rate2=344, **kw)], rates=[rate("W1")], pay_prev=[prev("W1")],
            punches=scans_of("W1", special),
            attendance_reviews=[decided("W1", N(11, 2), "approve"), decided("W1", N(11, 3), "approve")] if reviews is None else reviews)
    s["truck_plant"] = truck_plant
    return s


def days(out):
    return one(out, "W1")["cells"]["days"]


def test_the_pay_page_counts_the_detected_days_by_themselves():
    """No tap needed: 02/11 and 03/11 (05:00 starts, out and back) are paid at 344 and the cell is final; the note says they were found
    by themselves, not checked yet, and where to change them."""
    out = pw.build(rider([]), MONTH, TODAY)
    c = days(out)
    assert (c["state"], c["split"]) == ("ok", {"plant": 29, "truck": 2})
    assert "ออกรถ 02/11, 03/11 (344) — ตรวจพบอัตโนมัติ 2 วัน (ยังไม่ได้ตรวจ) แก้ได้ที่หน้าเวลาทำงาน" in c["note"]
    assert c["truck_auto"] == {"days": [D2, D3], "auto": [D2, D3], "unchecked": [D2, D3], "listed": [D2, D3], "whole": False}
    assert {"to": "attendance", "emp": "W1"} in one(out, "W1")["go"]["days"]
    assert "ต้องแยกวันออกรถ" not in c["note"] and "ยังไม่ได้เลือก" not in c["note"]
    # one checked on the timetable (ถูกแล้ว 02/11), 03/11 still automatic
    c = days(pw.build(rider([], truck_days={MONTH: [D2]}), MONTH, TODAY))
    assert c["state"] == "ok" and c["split"]["truck"] == 2 and "ตรวจพบอัตโนมัติ 2 วัน (ยังไม่ได้ตรวจ 1 วัน)" in c["note"]
    # both checked: said without the reminder
    c = days(pw.build(rider([], truck_days={MONTH: [D2, D3]}), MONTH, TODAY))
    assert c["state"] == "ok" and c["note"].endswith("ออกรถ 02/11, 03/11 (344) — ตรวจพบอัตโนมัติ 2 วัน แก้ได้ที่หน้าเวลาทำงาน")
    # 03/11 switched off: one day, and the hand-picked 10/11 beside it
    off = [{"employee_id": "W1", "truck_plant": {MONTH: plant([D3])}}]
    c = days(pw.build(rider(off, truck_days={MONTH: ["2026-11-10"]}), MONTH, TODAY))
    assert c["split"] == {"plant": 29, "truck": 2} and "ออกรถ 02/11, 10/11 (344) — ตรวจพบอัตโนมัติ 1 วัน (02/11) (ยังไม่ได้ตรวจ)" in c["note"]
    assert c["note"].endswith("ตรวจพบ 03/11 แต่เจ้าของปิดไว้ (ไม่ใช่วันเด็กรถ) — แก้ได้ที่หน้าเวลาทำงาน")
    # เชน, live 2026-11: his one detected day (02/11, 15 hours) switched off -- no truck day, and the day found is still named
    off = [{"employee_id": "W1", "truck_plant": {MONTH: plant([D2, D3])}}]
    c = days(pw.build(rider(off), MONTH, TODAY))
    assert (c["state"], c["split"]["truck"]) == ("ok", 0)
    assert c["note"].endswith("ไม่มีวันออกรถ · ตรวจพบ 02/11, 03/11 แต่เจ้าของปิดไว้ (ไม่ใช่วันเด็กรถ) — แก้ได้ที่หน้าเวลาทำงาน")


def test_the_unchecked_days_never_block_the_export_nor_change_the_money():
    from app import payroll_money as pm
    unchecked = one(pw.build(rider([]), MONTH, TODAY), "W1")
    checked = one(pw.build(rider([], truck_days={MONTH: [D2, D3]}), MONTH, TODAY), "W1")
    assert unchecked["cells"]["days"]["state"] == "ok" and unchecked["money"] == checked["money"]
    wage = unchecked["money"]["items"]["wage"]
    assert (wage["value"], wage["state"], wage["how"]) == (29 * 390 + 2 * 344, "ok", "29 วัน × 390 + 2 วัน × 344 (ออกรถ)")
    assert pm.undone_people([unchecked]) == pm.undone_people([checked])


def test_no_ride_detected_and_nothing_switched_is_no_truck_day():
    c = days(pw.build(rider([], special={}, reviews=[]), MONTH, TODAY))
    assert (c["state"], c["split"]) == ("ok", {"plant": 31, "truck": 0})
    assert c["note"].endswith("ไม่มีวันออกรถ (ไม่พบวันที่น่าจะเป็นวันเด็กรถ — แก้ได้ที่หน้าเวลาทำงาน)")
    # settled in the box with none: the typed list (empty) is the whole list
    boxed = [{"employee_id": "W1", "truck_plant": {MONTH: plant(box=True)}}]
    c = days(pw.build(rider(boxed, truck_days={MONTH: []}), MONTH, TODAY))
    assert (c["state"], c["split"]) == ("ok", {"plant": 31, "truck": 0}) and c["note"].endswith("ไม่มีวันออกรถ (เจ้าของยืนยัน)")
    assert c["truck_auto"]["whole"] is True


def test_a_truck_day_not_decided_yet_says_so_on_the_pay_page():
    """Review, 29 Nov 2026: a เด็กรถ day whose flag nobody decided -- not "ไม่ใช่วันทำงานที่นับ ... ต้องตรวจ"; it is only waiting."""
    answered = [{"employee_id": "W1", "truck_plant": {MONTH: plant(box=True)}}]
    c = days(pw.build(rider(answered, reviews=[decided("W1", N(11, 3), "approve")], truck_days={MONTH: [D2]}), MONTH, TODAY))
    assert c["state"] != "ok" and "02/11 ยังไม่ได้ตัดสินวันนี้ในหน้าเวลาทำงาน — ตัดสินแล้วจึงนับเป็นวันออกรถ" in c["note"]
    assert "ไม่ใช่วันทำงานที่นับ" not in c["note"]
    # the same with nothing typed: 02/11 is detected, still waits for its own decision (the flagged-day rule, as before)
    c = days(pw.build(rider([], reviews=[decided("W1", N(11, 3), "approve")]), MONTH, TODAY))
    assert c["state"] == "carry" and c["split"]["truck"] == 1 and "02/11 ยังไม่ได้ตัดสินวันนี้ในหน้าเวลาทำงาน" in c["note"]


def test_without_schema_v101_the_box_still_settles_and_the_rest_is_automatic():
    c = days(pw.build(rider(pw.ABSENT, truck_days={MONTH: []}), MONTH, TODAY))
    assert (c["state"], c["split"]) == ("ok", {"plant": 31, "truck": 0}) and "ยังไม่ได้ตรวจ" not in c["note"]
    c = days(pw.build(rider(pw.ABSENT), MONTH, TODAY))
    assert (c["state"], c["split"]) == ("ok", {"plant": 29, "truck": 2})
    # the switches not read at all (a failed read): the box alone, as before -- amber until typed
    c = days(pw.build(rider(None), MONTH, TODAY))
    assert c["state"] == "carry" and "ต้องแยกวันออกรถ (344)" in c["note"]


# --------------------------------------------------------------------------------------------- the timetable's JSON
@pytest.fixture
def reads(monkeypatch):
    state = {"rules": [{"employee_id": "W1", "rate2": 344, "rides_with": None, "truck_days": {MONTH: [D2]}, "truck_plant": None}],
             "has_plant": True, "emps": {"W1": {"id": "W1", "status": "active", "start_date": None}}}
    monkeypatch.setattr(at, "_rules", lambda ids=None: (state["rules"], state["has_plant"]))
    monkeypatch.setattr(at, "_spans", lambda: state["emps"])
    monkeypatch.setattr(at, "_drivers", lambda rules, month, today: {})
    monkeypatch.setattr(at, "_day_rates", lambda: state.get("rates"))
    return state


def test_the_timetable_carries_each_second_rate_persons_truck_days(reads):
    first, other = lamin(), {**person(), "employee_id": "W2", "code": "W2"}
    out = {"ready": True, "month": MONTH, "people": [first, other], "totals": {"people": 2}}
    got = at.annotate(out, TODAY, True)
    t = got["people"][0]["truck"]
    assert set(t) == {"rate2", "source", "driver", "days", "auto", "unchecked", "off", "not_counted", "undecided", "unpaid", "truck", "plant",
                      "whole", "candidates", "open", "waiting"}
    assert (t["source"], t["days"], t["truck"], t["open"], t["unchecked"], t["rate2"]) == ("owner", [D2, D3, D4], 3, 2, [D3, D4], 344)
    assert set(t["candidates"][0]) == {"date", "in", "out", "minutes", "usual", "early", "short", "single", "state"}
    assert states(t) == ["checked", "auto", "auto"]
    assert "truck" not in got["people"][1] and got["totals"]["truck_open"] == 2 and got["totals"]["truck_people"] == 1
    assert (got["truck_can_decide"], got["truck_ready"], got["truck_closed"]) == (True, True, False)
    assert all("edge_starts" not in p for p in got["people"])                 # used here, not sent
    json.dumps(got)                                                            # plain JSON


def test_who_cannot_switch_is_not_counted_open_and_the_box_settles_before_v101(reads):
    got = at.annotate({"ready": True, "month": MONTH, "people": [lamin()], "totals": {}}, TODAY, False)
    assert got["people"][0]["truck"]["open"] == 2 and got["totals"]["truck_open"] == 0          # HR sees them, cannot clear them
    reads["has_plant"] = False                                                 # the box settled 2026-11 before schema_v101.sql
    got = at.annotate({"ready": True, "month": MONTH, "people": [lamin()], "totals": {}}, TODAY, True)
    t = got["people"][0]["truck"]
    assert (t["open"], t["days"], t["whole"], states(t), got["truck_ready"], got["totals"]["truck_open"]) == (0, [D2], True, ["box", "off", "off"], False, 0)


def test_only_saraburi_and_only_his_own_days(reads):
    """Review, 29 Nov 2026: แก่งคอย's days are its work record on the pay page, so no truck block here; a start date limits the count."""
    kk = {**lamin(), "branch": "แก่งคอย"}
    assert "truck" not in at.annotate({"ready": True, "month": MONTH, "people": [kk], "totals": {}}, TODAY, True)["people"][0]
    reads["emps"]["W1"]["start_date"] = "2026-11-03"
    t = at.annotate({"ready": True, "month": MONTH, "people": [lamin()], "totals": {}}, TODAY, True)["people"][0]["truck"]
    assert dates(t["candidates"]) == [D3, D4] and t["truck"] == 2 and t["not_counted"] == [D2]   # 02/11 is before he started


def test_a_truck_day_keeps_no_half_day_suggestion(reads):
    """Review, 29 Nov 2026: "ใช้ตามข้อเสนอทั้งหมด" made an early single-scan ride half a day (0.5 x 344)."""
    p = person({N(11, 2): ("05:10",), N(11, 9): ("07:50",), N(11, 16): None, N(11, 8): None, N(11, 10): None, N(11, 3): None})
    assert [d["date"] for d in p["days"] if d["suggest"]] == [D2, "2026-11-09"]
    reads["rules"][0]["truck_days"] = None
    got = at.annotate({"ready": True, "month": MONTH, "people": [p], "totals": {"suggested": 2}}, TODAY, True)
    assert [d["date"] for d in got["people"][0]["days"] if d["suggest"]] == ["2026-11-09"] and got["totals"]["suggested"] == 1
    assert dates(got["people"][0]["truck"]["candidates"]) == [D2]
    # switched off, 02/11 is a plant day like any other: it takes the suggestion again
    reads["rules"][0]["truck_plant"] = {MONTH: plant([D2])}
    p = person({N(11, 2): ("05:10",), N(11, 9): ("07:50",), N(11, 16): None, N(11, 8): None, N(11, 10): None, N(11, 3): None})
    got = at.annotate({"ready": True, "month": MONTH, "people": [p], "totals": {"suggested": 2}}, TODAY, True)
    assert [d["date"] for d in got["people"][0]["days"] if d["suggest"]] == [D2, "2026-11-09"]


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
    assert (t["source"], t["driver"], t["days"], t["truck"], t["candidates"], t["open"], t["auto"]) == ("driver", "D1 คนขับ", [D2, D3], 2, [], 0, [])


def test_the_owners_dates_that_do_not_count_are_named_apart():
    p = person({N(11, 10): ("07:50", "15:00"), N(11, 12): None})               # 10/11 short (detected), not decided; 12/11 no day at all
    t = at.block(p, {"rate2": 344, "truck_days": {MONTH: ["2026-11-12"]}}, MONTH)
    assert (t["days"], t["undecided"], t["not_counted"], t["truck"]) == (["2026-11-10", "2026-11-12"], ["2026-11-10"], ["2026-11-12"], 0)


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
CAND = {"date": D2, "in": "05:36", "out": "13:56", "minutes": 500, "usual": "07:51", "early": 127, "short": 220, "single": False, "state": "auto"}
BLOCK = {"rate2": 344, "source": "owner", "days": [D2, D3, "2026-11-10"], "auto": [D2, D3], "unchecked": [D2], "off": [D4],
         "candidates": [CAND, {**CAND, "date": D3, "state": "checked"}, {**CAND, "date": D4, "state": "off"}], "open": 1,
         "whole": False, "plant": 25, "truck": 3, "not_counted": [], "undecided": []}


@pytest.mark.skipif(NODE is None, reason="Node is not installed")
def test_the_page_says_why_and_what_is_waiting(tmp_path):
    got = run("""({ why: atTruckWhy(DATA.c), single: atTruckWhy({ ...DATA.c, out: null, minutes: null, short: 0 }),
                    line: atTruckLine(DATA.t), other: atTruckLine(DATA.t, false), done: atTruckLine({ ...DATA.t, unchecked: [], open: 0 }),
                    none: atTruckLine({ ...DATA.t, days: [], auto: [], unchecked: [], candidates: [], open: 0 }),
                    box: atTruckLine({ ...DATA.t, days: ["2026-11-03"], auto: [], unchecked: [], whole: true }),
                    gone: atTruckLine({ ...DATA.t, not_counted: ["2026-11-12"], undecided: ["2026-11-10"] }),
                    drv: atTruckLine({ ...DATA.t, source: "driver", driver: "SB-DR001 คนขับ", waiting: 0 }),
                    split: atTruckSplit(DATA.t), plain: atTruckSplit({ ...DATA.t, auto: [] }),
                    days: ["2026-11-02", "2026-11-03", "2026-11-04", "2026-11-10", "2026-11-11"].map((x) => atTruckDay({ truck: DATA.t }, x).state),
                    on: atTruckDay({ truck: DATA.t }, "2026-11-10").on, nothing: atTruckDay({}, "2026-11-02") })""", {"c": CAND, "t": BLOCK}, tmp_path)
    assert got == {"why": "เข้า 05:36 ออก 13:56 · เข้าเร็วกว่าปกติ 2:07 ชม. · ขาดกะ 3:40 ชม.", "single": "เข้า 05:36 (สแกนขาเดียว) · เข้าเร็วกว่าปกติ 2:07 ชม.",
                   "line": "วันเด็กรถ (344): 02/11, 03/11, 10/11 · เด็กรถอัตโนมัติ 1 วัน รอตรวจ (นับแล้ว)",
                   "other": "วันเด็กรถ (344): 02/11, 03/11, 10/11 · เด็กรถอัตโนมัติ 1 วัน รอเจ้าของตรวจ (นับแล้ว)",
                   "done": "วันเด็กรถ (344): 02/11, 03/11, 10/11", "none": "วันเด็กรถ (344): ไม่มี",
                   "box": "วันเด็กรถ (344): 03/11 · ตามช่องวันออกรถในหน้าคำนวณเงินเดือน (ที่ใส่ไว้คือทั้งหมด)",
                   "gone": "วันเด็กรถ (344): 02/11, 03/11, 10/11 · เด็กรถอัตโนมัติ 1 วัน รอตรวจ (นับแล้ว) · 10/11 ยังไม่ได้ตัดสินวันนี้ (อนุมัติ = นับเต็มวันที่ 344)"
                           " · 12/11 ไม่ใช่วันทำงานที่นับ ต้องตรวจ",
                   "drv": "วันเด็กรถ (344): ตามวันที่คนขับออกรถ — SB-DR001 คนขับ · 02/11, 03/11, 10/11", "split": "โรงงาน 25 · เด็กรถ 3 (อัตโนมัติ 2)",
                   "plain": "โรงงาน 25 · เด็กรถ 3", "days": ["auto", "checked", "off", "hand", ""], "on": True,
                   "nothing": {"on": False, "cand": None, "state": ""}}


@pytest.mark.skipif(NODE is None, reason="Node is not installed")
def test_every_day_has_one_switch_and_only_the_owner_gets_it(tmp_path):
    got = run("""
      var el = (tag, attrs, ...kids) => ({ tag, text: (attrs || {}).text || "", disabled: (attrs || {}).disabled || null, role: (attrs || {}).role || null,
                                          checked: (attrs || {})["aria-checked"] || null, title: (attrs || {}).title || null, cls: (attrs || {}).class || "",
                                          busy: (attrs || {})["aria-disabled"] || null, tk: (attrs || {})["data-tk"] || null,
                                          kids: kids.flat().filter((k) => (k && typeof k === "object") || (typeof k === "string" && k.trim())) });
      const words = (n) => (typeof n === "string" ? [n] : n ? [n.text, ...n.kids.flatMap(words)].filter(Boolean) : []);
      const sw = (n) => { const s = n.kids.find((k) => k.role === "switch"); return s ? [s.checked, s.title, s.cls] : null; };
      const p = { employee_id: "W1", name: "ลามิน", truck: { ...DATA.t, not_counted: ["2026-11-12"] } };
      const day = (date, flag, review) => ({ date, flag: flag || "ok", shifts: [{ in: "05:36", out: "13:56" }], review: review || null });
      at.data = { truck_can_decide: true, truck_ready: true, truck_closed: false };
      const row = (date, flag, review) => { const c = atTruckControls(p, day(date, flag, review)); return c ? { sw: sw(c), words: words(c) } : null; };
      const owner = { auto: row("2026-11-02"), checked: row("2026-11-03"), off: row("2026-11-04"), hand: row("2026-11-10"), plain: row("2026-11-11"),
                      flagged: row("2026-11-02", "short"), unpaid: row("2026-11-11", "short", { decision: "unpaid" }),
                      added: atTruckControls(p, { date: "2026-11-11", flag: "manual", shifts: [], review: { decision: "approve" } }),
                      count: atTruckOpen(p), head: words(atTruckHead(p)),
                      tags: ["2026-11-02", "2026-11-03", "2026-11-04", "2026-11-10", "2026-11-11"].map((x) => words(atTruckChip(p, day(x)))) };
      const keys = atTruckControls(p, day("2026-11-02")).kids.map((b) => [b.tk, b.busy, b.disabled]);
      at.truckBusy = true;
      const busy = atTruckControls(p, day("2026-11-02")).kids.map((b) => [b.tk, b.busy, b.disabled]);
      at.truckBusy = false;
      const waits = words(atTruckChip({ ...p, truck: { ...p.truck, undecided: ["2026-11-03"] } }, day("2026-11-03", "short")));
      const boxed = words(atTruckChip({ ...p, truck: { ...p.truck, whole: true } }, day("2026-11-04")));
      // a month the pay page's box settled: a detected day it lists is "ตามช่องวันออกรถ", not "อัตโนมัติ · ถูกแล้ว" (review, 29 Nov 2026)
      const pBox = { ...p, truck: { ...p.truck, whole: true, auto: [], unchecked: [], open: 0,
                                    candidates: p.truck.candidates.map((c) => ({ ...c, state: c.state === "off" ? "off" : "box" })) } };
      const boxOn = { tag: words(atTruckChip(pBox, day("2026-11-02"))), sw: sw(atTruckControls(pBox, day("2026-11-02"))), state: atTruckDay(pBox, "2026-11-02").state };
      at.data = { truck_can_decide: false, truck_ready: true };
      const other = { buttons: atTruckControls(p, day("2026-11-02")), chip: words(atTruckChip(p, day("2026-11-10"))), auto: words(atTruckChip(p, day("2026-11-02"))),
                      count: atTruckOpen(p), head: words(atTruckHead(p)) };
      at.data = { truck_can_decide: true, truck_ready: false };
      ({ owner, keys, busy, waits, boxed, boxOn, other, before: atTruckOpen(p) })""", {"t": BLOCK}, tmp_path)
    o = got["owner"]
    assert o["auto"] == {"sw": ["true", "ตรวจพบอัตโนมัติ — เปิดอยู่ กดเพื่อปิด", "atswitch on"], "words": ["เด็กรถ", "ถูกแล้ว"]}
    assert o["checked"] == {"sw": ["true", "ตรวจพบอัตโนมัติ (ถูกแล้ว) — กดเพื่อปิด", "atswitch on"], "words": ["เด็กรถ"]}
    assert o["off"] == {"sw": ["false", "ตรวจพบอัตโนมัติ แต่ปิดอยู่ — กดเพื่อเปิด", "atswitch"], "words": ["เด็กรถ"]}
    assert o["hand"]["sw"] == ["true", "เลือกเอง — กดเพื่อปิด", "atswitch on"]
    assert o["plain"]["sw"] == ["false", "กดเพื่อนับวันนี้เป็นวันเด็กรถ", "atswitch"]
    assert o["flagged"]["words"] == ["เด็กรถ", "ถูกแล้ว"]                     # no "อนุมัติเต็มวัน" folded in: the flag is its own decision
    assert o["unpaid"] is None and o["added"] is None and o["count"] == 1
    assert o["tags"] == [["อัตโนมัติ", "เข้า 05:36 ออก 13:56 · เข้าเร็วกว่าปกติ 2:07 ชม. · ขาดกะ 3:40 ชม."],
                         ["อัตโนมัติ · ถูกแล้ว", "เข้า 05:36 ออก 13:56 · เข้าเร็วกว่าปกติ 2:07 ชม. · ขาดกะ 3:40 ชม."],
                         ["ปิดเอง", "เข้า 05:36 ออก 13:56 · เข้าเร็วกว่าปกติ 2:07 ชม. · ขาดกะ 3:40 ชม."], [], []]
    assert o["head"][-2:] == ["เด็กรถอัตโนมัติถูกทั้งหมด (1)", "เอา 12/11 ออกจากวันเด็กรถ"]
    assert got["keys"] == [[f"sw|W1|{D2}", None, None], [f"ok|W1|{D2}", None, None]]
    # while a switch is on its way: aria-disabled, not disabled -- the control keeps the keyboard focus (review, 29 Nov 2026)
    assert got["busy"] == [[f"sw|W1|{D2}", "true", None], [f"ok|W1|{D2}", "true", None]]
    assert got["boxOn"] == {"tag": ["ตามช่องวันออกรถ", "เข้า 05:36 ออก 13:56 · เข้าเร็วกว่าปกติ 2:07 ชม. · ขาดกะ 3:40 ชม."],
                            "sw": ["true", "ตามช่องวันออกรถในหน้าคำนวณเงินเดือน — กดเพื่อปิด", "atswitch on"], "state": "box"}
    assert got["waits"][-1] == "ยังไม่ได้ตัดสินวันนี้ — ยังไม่นับ (อนุมัติ = นับเต็มวันที่ 344)"
    assert got["boxed"][0] == "ปิด · ตามช่องวันออกรถ"
    x = got["other"]
    assert x["buttons"] is None and x["chip"] == ["เด็กรถ 344"] and x["auto"][:2] == ["เด็กรถ 344", "อัตโนมัติ"] and x["count"] == 0
    assert x["head"] == ["วันเด็กรถ (344): 02/11, 03/11, 10/11 · เด็กรถอัตโนมัติ 1 วัน รอเจ้าของตรวจ (นับแล้ว) · 12/11 ไม่ใช่วันทำงานที่นับ ต้องตรวจ"]
    assert got["before"] == 0                                                   # before schema_v101.sql: nothing to switch


@pytest.mark.skipif(NODE is None, reason="Node is not installed")
def test_the_pay_pages_box_says_what_the_timetable_counts(tmp_path):
    got = run("""
      var el = (tag, attrs, ...kids) => ({ tag, text: (attrs || {}).text || "", kids: kids.flat().filter((k) => (k && typeof k === "object") || (typeof k === "string" && k.trim())) });
      const words = (n) => (typeof n === "string" ? [n] : n ? [n.text, ...n.kids.flatMap(words)].filter(Boolean) : []);
      const p = (a) => ({ id: "0b6f7c1e-3c3a-4d1e-9b1a-2f4c5d6e7f80", branch: "สระบุรี", cells: { days: a ? { truck_auto: a } : {} } });
      ({ auto: words(pwTruckPick(p({ days: ["2026-11-02", "2026-11-03"], auto: ["2026-11-02"], unchecked: [], whole: false }), "2026-11")),
         none: words(pwTruckPick(p({ days: [], auto: [], unchecked: [], whole: false }), "2026-11")),
         box: words(pwTruckPick(p({ days: ["2026-11-02"], auto: [], unchecked: [], whole: true }), "2026-11")),
         old: words(pwTruckPick(p(null), "2026-11")), kk: pwTruckPick({ ...p(null), branch: "แก่งคอย" }, "2026-11") })""", {}, tmp_path)
    link = "หรือเปิด/ปิดในหน้าเวลาทำงาน →"
    hint = " · แก้ในช่องนี้ = ใช้ตามที่ใส่ทั้งหมด · ลบให้ว่าง = กลับไปนับอัตโนมัติ"
    assert got == {"auto": [f"หน้าเวลาทำงานนับวันเด็กรถให้: 2, 3 (อัตโนมัติ 1){hint}", link],
                   "none": [f"หน้าเวลาทำงานนับวันเด็กรถให้: ไม่มี{hint}", link], "box": [link], "old": [link], "kk": None}


# --------------------------------------------------------------------------------------------- review fixes (29 Nov 2026)
def test_a_confirmed_day_later_decided_unpaid_is_said_and_never_blocks():
    """Review, 29 Nov 2026: เด็กรถอัตโนมัติถูกทั้งหมด, then one of those days decided ไม่จ่าย -- the day is paid nothing at either rate,
    so the cell stays final (it was "ไม่ใช่วันทำงานที่นับ ... ต้องตรวจ", amber, and the export blocked)."""
    from app import payroll_money as pm
    reviews = [decided("W1", N(11, 2), "unpaid"), decided("W1", N(11, 3), "approve")]
    person_ = one(pw.build(rider([], reviews=reviews, truck_days={MONTH: [D2, D3]}), MONTH, TODAY), "W1")
    c = person_["cells"]["days"]
    assert (c["state"], c["split"]["truck"]) == ("ok", 1)
    assert "02/11 ตัดสินไม่จ่าย — ไม่นับเป็นวันออกรถ" in c["note"] and "ต้องตรวจ" not in c["note"]
    base = one(pw.build(rider([], truck_days={MONTH: [D2, D3]}), MONTH, TODAY), "W1")         # the same man, both days approved
    assert pm.undone_people([person_]) == pm.undone_people([base])                               # nothing more is waiting
    assert "ออกรถ" not in pm.undone_people([person_])[0]["why"]
    # a typed date that is no day of his at all is still a date to check
    c = days(pw.build(rider([], reviews=reviews, special={**RIDES, N(11, 12): None}, truck_days={MONTH: [D3, "2026-11-12"]}), MONTH, TODAY))
    assert c["state"] == "carry" and "12/11 ไม่ใช่วันทำงานที่นับ — ไม่นับเป็นวันออกรถ ต้องตรวจ" in c["note"]
    # the timetable says the same: unpaid, not "not counted" (no drop button for it)
    p = person(LAMIN, [decided("W1", N(11, 2), "unpaid"), decided("W1", N(11, 3), "approve"), decided("W1", N(11, 4), "approve")])
    t = at.block(p, {"rate2": 344, "truck_days": {MONTH: [D2, D3, D4]}}, MONTH)
    assert (t["unpaid"], t["not_counted"], t["undecided"], t["truck"]) == ([D2], [], [], 2)


def test_the_box_is_filled_with_every_day_the_timetable_counts():
    """Review, 29 Nov 2026: the box showed truck_days only (checked and hand days) while saving it replaces the whole list -- 02/11
    still waiting for its flag is in the list the box is filled with, though it is not counted yet."""
    c = days(pw.build(rider([], reviews=[decided("W1", N(11, 3), "approve")]), MONTH, TODAY))
    assert (c["truck_auto"]["days"], c["truck_auto"]["listed"]) == ([D3], [D2, D3])


def test_a_switch_answers_with_the_days_half_day_suggestions(fake):
    """Review, 29 Nov 2026: a เด็กรถ day takes no "half a day" suggestion; a detected single scan switched off takes it again -- the
    page learns it from the answer, so "ใช้ตามข้อเสนอทั้งหมด (N)" counts what the server applies."""
    fake["person"] = lambda: person({N(11, 2): ("05:10",), N(11, 9): ("07:50",), N(11, 16): None, N(11, 8): None, N(11, 10): None, N(11, 3): None})
    got = at.person_block(ME, MONTH, TODAY)
    assert (got["suggest"][D2], got["suggest"]["2026-11-09"]) == (None, "half")
    got = at.answer(ME, {"month": MONTH, "date": D2, "truck": False}, TODAY)
    assert got["suggest"][D2] == "half" and got["truck"]["days"] == []
    got = at.answer(ME, {"month": MONTH, "date": D2, "truck": True}, TODAY)
    assert got["suggest"][D2] is None and got["suggest"]["2026-11-09"] == "half"
    assert at.suggestions({"days": [{"date": D2, "suggest": "half"}]}, None) == {D2: "half"}


@pytest.mark.skipif(NODE is None, reason="Node is not installed")
def test_the_page_counts_a_day_once_and_takes_the_servers_answer(tmp_path):
    got = run("""
      at.data = { truck_can_decide: true, truck_ready: true, truck_closed: false };
      const t = { source: "owner", open: 2, unchecked: ["2026-11-02", "2026-11-03"] };
      const p = (review) => ({ truck: t, days: [{ date: "2026-11-02", flag: "short", review }, { date: "2026-11-03", flag: "ok", review: null }] });
      const extra = [atTruckExtra(p(null)), atTruckExtra(p({ decision: "approve" })), atTruckOpen(p(null))];
      const q = { truck: t, days: [{ date: "2026-11-02", suggest: "half" }, { date: "2026-11-09", suggest: "half" }, { date: "2026-11-03", suggest: null }] };
      atTruckTake(q, { truck: { days: ["2026-11-02"] }, suggest: { "2026-11-02": null, "2026-11-03": "half" } });
      const took = [q.truck.days, q.days.map((d) => d.suggest)];
      atTruckTake(q, { truck: null });
      const gone = "truck" in q;
      at.data = { truck_can_decide: false, truck_ready: true };
      const other = atTruckExtra(p(null));
      ({ extra, took, gone, other,
         long: atTruckWhy({ in: "04:29", out: "17:56", minutes: 807, early: 202, short: 0 }, 720),
         plain: atTruckWhy({ in: "04:29", out: "17:56", minutes: 807, early: 202, short: 0 }),
         unpaid: atTruckLine({ ...DATA.t, unchecked: [], unpaid: ["2026-11-05"] }) })""", {"t": BLOCK}, tmp_path)
    assert got["extra"] == [1, 2, 2]               # 02/11 is ค้าง as a flagged day already: counted once
    assert got["took"] == [[D2], [None, "half", "half"]] and got["gone"] is False and got["other"] == 0
    assert got["long"] == "เข้า 04:29 ออก 17:56 · เข้าเร็วกว่าปกติ 3:22 ชม. · ทำ 13:27 ชม. ไม่ขาดกะ (อาจไม่ใช่วันเด็กรถ)"
    assert got["plain"] == "เข้า 04:29 ออก 17:56 · เข้าเร็วกว่าปกติ 3:22 ชม."
    assert got["unpaid"] == "วันเด็กรถ (344): 02/11, 03/11, 10/11 · 05/11 ตัดสินไม่จ่าย (ไม่นับเป็นวันเด็กรถ)"


@pytest.mark.skipif(NODE is None, reason="Node is not installed")
def test_the_pay_pages_box_sends_only_what_was_changed_in_it(tmp_path):
    got = run("""
      const r = { truck_days: { "2026-11": ["2026-11-02"] } }, none = {}, old = { truck_days: { "2026-11": [] } };
      const ch = (rule, text, nn, shown) => pwRuleChanges(rule, { truck_days: { month: "2026-11", text, none: nn, shown } });
      const p = (rule, a) => ({ rule, cells: { days: a ? { truck_auto: a } : {} } });
      ({ same: ch(r, "2, 3, 4", false, "2, 3, 4"), added: ch(r, "2, 3, 4, 5", false, "2, 3, 4"), emptied: ch(r, "", false, "2, 3, 4"),
         noneTicked: ch(none, "", true, ""), legacy: ch(old, "", false, ""), notStored: ch(none, "", false, "2, 3"),
         typedMonth: ch(r, "2", false, null),
         fillAuto: pwTruckFill(p(old, { days: ["2026-11-03"], listed: ["2026-11-02", "2026-11-03"], auto: ["2026-11-03"], unchecked: [], whole: false }), "2026-11"),
         fillBox: pwTruckFill(p(old, { days: [], listed: [], auto: [], unchecked: [], whole: true }), "2026-11"),
         fillTyped: pwTruckFill(p({ truck_days: { "2026-11": ["2026-11-05"] } }, null), "2026-11") })""", {}, tmp_path)
    assert got == {"same": {}, "added": {"truck_days": {"month": MONTH, "days": "2, 3, 4, 5"}}, "emptied": {"truck_days": {"month": MONTH, "clear": True}},
                   "noneTicked": {"truck_days": {"month": MONTH, "days": ""}}, "legacy": {}, "notStored": {}, "typedMonth": {},
                   "fillAuto": {"text": "2, 3", "none": False, "shown": "2, 3"}, "fillBox": {"text": "", "none": True, "shown": None},
                   "fillTyped": {"text": "5", "none": False, "shown": None}}
