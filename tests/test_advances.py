"""เบิกกลางเดือน (app/advances.py, owner 7 Dec 2026): who may draw, the warning, the rows, the refusals, the scan read, and the confirmed
amounts the pay page takes -- the pure rules with literal rows, the flows over a small in-memory database."""
import re
import sys
import types
from datetime import date, datetime, timedelta, timezone

import pytest

from app import advances as adv
from app import supabase

TODAY = date(2026, 12, 7)
MONTH = "2026-12"                                    # 26/11/2026 - 25/12/2026, advance day 15/12/2026
START, END = date(2026, 11, 26), date(2026, 12, 25)


def emp(code, name=None, **kw):
    return {"id": f"id-{code}", "code": code, "full_name": name or f"คน {code}", "branch": "สระบุรี", "position": "ผลิต", "status": "active",
            "start_date": None, "end_date": None, "pay_group": "company", **kw}


# --------------------------------------------------------------------------------------------- dates
def test_pay_month_and_its_neighbours():
    assert adv.month_of(TODAY) == MONTH and adv.month_of(date(2026, 11, 26)) == MONTH and adv.month_of(date(2026, 12, 26)) == "2027-01"
    assert adv.advance_day(MONTH) == date(2026, 12, 15)
    assert adv.label(MONTH) == "ธันวาคม 2569" and adv.dmy(date(2026, 11, 27)) == "27/11/2026"
    f = adv.month_frame(MONTH, TODAY)
    assert f["period"] == ["2026-11-26", "2026-12-25"] and f["advance_day"] == "2026-12-15"
    assert f["prev"] is None and f["next"] == "2027-01"                     # nothing before the page's first month
    assert adv.month_frame("2027-01", TODAY)["next"] is None
    assert adv.check_month("", TODAY) == MONTH
    for bad in ("2026-13", "x", "2026-11", "2027-02"):
        with pytest.raises(adv.AdvanceError):
            adv.check_month(bad, TODAY)


# --------------------------------------------------------------------------------------------- who may draw
def test_the_two_new_drivers_of_december_may_not_draw():
    """สาคร SB-PD052 started 27/11/2026 and ประพันธ์ SB-PD053 03/12/2026: inside the pay month, no salary yet (owner, 7 Dec 2026)."""
    sakorn = emp("SB-PD052", "สาคร พรหมทอง", position="พนักงานขับรถหน้าโรง", start_date="2026-11-27")
    praphan = emp("SB-PD053", "ประพันธ์ เกิดมาก", position="พนักงานขับรถหน้าโรง", start_date="2026-12-03")
    assert adv.eligibility(sakorn, MONTH) == (False, "ยังไม่ได้รับเงินเดือนครั้งแรก · เริ่ม 27/11/2026")
    assert adv.eligibility(praphan, MONTH) == (False, "ยังไม่ได้รับเงินเดือนครั้งแรก · เริ่ม 03/12/2026")
    assert adv.eligibility(sakorn, "2027-01") == (True, None)               # by January he has had December's
    old = emp("SB-PD001", start_date="2015-03-26")
    assert adv.eligibility(old, MONTH) == (True, None)


def test_start_date_on_the_26th_is_not_a_salary_yet_and_the_day_before_is():
    assert not adv.had_salary(emp("A", start_date="2026-11-26"), MONTH)
    assert adv.had_salary(emp("A", start_date="2026-11-25"), MONTH)
    tu = emp("SB-FR112", start_date="2026-11-03")                           # ทู: paid for November -> may draw in December
    assert adv.had_salary(tu, MONTH) and not adv.had_salary(tu, "2026-11")


def test_hq_paid_staff_count_as_paid_unless_a_start_date_says_otherwise():
    """SB-FR005, SB-FR007: HQ pays them, so no pay record of theirs is ever here -- with no start date they may draw."""
    assert adv.eligibility(emp("SB-FR007", pay_group="hq"), MONTH, None) == (True, None)
    assert adv.eligibility(emp("SB-FR005", pay_group="hq"), MONTH, set()) == (True, None)
    new_hq = emp("SB-FR200", pay_group="hq", start_date="2026-12-01")      # a start date: the normal rule
    assert adv.eligibility(new_hq, MONTH) == (False, "ยังไม่ได้รับเงินเดือนครั้งแรก · เริ่ม 01/12/2026")
    assert adv.eligibility(new_hq, "2027-01") == (True, None)


def test_no_start_date_goes_by_an_earlier_pay_record():
    e = emp("SB-FR020")
    assert adv.eligibility(e, MONTH, {"2026-10"}) == (True, None)
    assert adv.eligibility(e, MONTH, set()) == (False, "ไม่มีวันเริ่มงาน และยังไม่เคยได้รับเงินเดือน")
    assert adv.eligibility(e, MONTH, None)[0] is False
    assert adv.eligibility(e, MONTH, {"2026-12"})[0] is False                # this month's own record is no earlier salary
    assert adv.eligibility(e, MONTH, {"2027-01"})[0] is False


def test_paid_months_by_id_by_code_and_not_a_branch_set_aside():
    emps = [emp("SB-FR001"), emp("SB-FR002"), emp("SB-FR003")]
    got = adv.paid_months([{"employee_id": "id-SB-FR001", "code": "SB-FR001", "month": "2026-10"},
                           {"employee_id": None, "code": "sb-fr002", "month": "2026-09"}],
                          [{"employee_id": "id-SB-FR003", "code": "SB-FR003", "month": "2026-11", "held": True}], emps)
    assert got == {"id-SB-FR001": {"2026-10"}, "id-SB-FR002": {"2026-09"}}


def test_who_is_listed_and_who_is_leaving():
    assert adv.listed(emp("A"), START, END)
    assert not adv.listed(emp("A", branch="แก่งคอย"), START, END)
    assert not adv.listed(emp("A", status="resigned", end_date="2026-11-25"), START, END)      # gone the day before the month opens
    assert not adv.listed(emp("A", status="resigned"), START, END)                              # resigned with no last day written
    assert not adv.listed(emp("A", start_date="2026-12-26"), START, END)
    leaver = emp("SB-FR028", status="resigned", end_date="2026-12-25")
    assert adv.listed(leaver, START, END) and adv.leaving(leaver, START, END) == date(2026, 12, 25)
    assert adv.leaving_text(adv.leaving(leaver, START, END)) == "ลาออก 25/12/2026"
    assert adv.listed(emp("A", status="resigned", end_date="2026-11-26"), START, END)
    assert adv.leaving(emp("A", end_date="2027-02-01"), START, END) is None
    assert adv.listed(emp("H", pay_group="hq"), START, END)                                    # HQ-paid staff are listed (owner)


def test_roster_by_form_in_scan_no_order():
    emps = [emp("SB-FR010"), emp("SB-FR002"), emp("SB-PD052", position="พนักงานขับรถหน้าโรง", start_date="2026-11-27"),
            emp("SB-PD001", position="พนักงานขับรถสาย", start_date="2015-03-26"), emp("SB-FR007", "สุกัญญา", pay_group="hq"),
            emp("SB-KK001", branch="แก่งคอย"), emp("SB-FR061", status="resigned", end_date="2026-11-25")]
    rules = {"id-SB-PD001": {"pay_group": "DRV-D"}}
    got = adv.roster(emps, rules, MONTH, {"id-SB-FR010": {"2026-10"}, "id-SB-FR002": {"2026-10"}})
    assert [p["code"] for p in got["drv"]] == ["SB-PD001", "SB-PD052"]
    assert [p["code"] for p in got["fac"]] == ["SB-FR002", "SB-FR007", "SB-FR010"]
    hq = next(p for p in got["fac"] if p["code"] == "SB-FR007")
    assert hq["hq"] and hq["eligible"] and hq["reason"] is None              # HQ-paid, no start date: long-standing, paid monthly by HQ
    assert [p["eligible"] for p in got["drv"]] == [True, False]
    assert adv.code_key("SB-FR9") < adv.code_key("SB-FR010")


# --------------------------------------------------------------------------------------------- the warning
def test_the_warning_is_judged_at_the_advance_day_on_his_own_days():
    # owner, 7 Dec 2026: every route driver was flagged because ยอดขายรายวัน was only typed to 30/11 -- his pace on the days that are in,
    # carried to the 15th, is what is judged
    first, pay = date(2026, 11, 26), date(2026, 12, 15)                        # 20 days
    assert adv.warning(1750, date(2026, 11, 30), date(2026, 12, 7), first, pay) == (False, None)   # 5 days in, 350 a day: 7,000 by the 15th
    assert adv.warning(2400, date(2026, 12, 7), date(2026, 12, 7), first, pay) == (False, None)    # on the 7th nobody has 3,000 yet: 4,000 by then
    assert adv.warning(500, date(2026, 11, 30), date(2026, 12, 7), first, pay) == (
        True, "คาดว่าค่าแรงถึงวันที่ 15/12/2026 ไม่ถึง 3,000 (จากข้อมูลถึง 30/11/2026)")              # he really stopped coming: 2,000 by then
    assert adv.warning(2000, date(2026, 12, 20), date(2026, 12, 15), first, pay) == (True, "ค่าแรงถึงวันที่ 15/12/2026 ไม่ถึง 3,000")
    assert adv.warning(0, None, date(2026, 12, 7), first, pay) == (None, None)  # nothing of his is in yet: nothing to judge
    late = date(2026, 12, 10)                                                 # started on the 10th: judged on his own days
    assert adv.warning(1200, date(2026, 12, 12), date(2026, 12, 12), late, pay) == (                # 3 days at 400: 6 days by the 15th = 2,400
        True, "คาดว่าค่าแรงถึงวันที่ 15/12/2026 ไม่ถึง 3,000 (จากข้อมูลถึง 12/12/2026)")
    assert adv.warning(1600, date(2026, 12, 12), date(2026, 12, 12), late, pay) == (False, None)    # 4 days' pay in 3: 3,200 by then
    assert adv.warning(None, date(2026, 12, 1), date(2026, 12, 7), first, pay) == (None, None)


def test_warning_only_below_3000_and_never_without_data():
    assert adv.warning(None) == (None, None)
    assert adv.warning(3000) == (False, None)
    assert adv.warning(2999.5) == (True, "ค่าแรงถึงวันนี้ยังไม่ถึง 3,000")
    assert adv.warning(0, date(2026, 12, 1), date(2026, 12, 7)) == (True, "ค่าแรงถึงวันนี้ยังไม่ถึง 3,000 (ข้อมูลถึง 01/12/2026)")
    assert adv.warning(0, date(2026, 12, 6), date(2026, 12, 7))[1] == "ค่าแรงถึงวันนี้ยังไม่ถึง 3,000"
    assert adv.warn_stop(MONTH, TODAY) == TODAY and adv.warn_stop(MONTH, date(2026, 12, 20)) == date(2026, 12, 15)


def test_earned_of_a_route_driver_days_rate_commission_and_bags():
    rates = [{"employee_id": "x", "daily_rate": 120, "effective_from": "2026-01-01"}]
    rows = [{"day": "2026-11-26", "money": 10000, "qty": {"zong": 10}}, {"day": "2026-11-27", "spare": True},
            {"day": "2026-11-28", "money": 0, "qty": {"zong": 5}}]
    # 2 own days x 120 + 5% of 10,000 + 15 ซอง x 10 (DRV-B's own numbers)
    assert adv.earned_route(rows, rates, {"pay_group": "DRV-B", "commission_pct": 5, "bag_rate": 10}, START, date(2026, 12, 7)) == 240 + 500 + 150
    assert adv.earned_route(rows, rates, {"pay_group": "DRV-A"}, START, date(2026, 12, 7)) == 240 + 500        # the group's 5%, no ซอง
    assert adv.earned_route(rows, [], {"pay_group": "DRV-A"}, START, date(2026, 12, 7)) is None


def test_earned_from_attendance_counts_waiting_days_as_come():
    rates = [{"employee_id": "x", "daily_rate": 400, "effective_from": "2026-01-01"}, {"employee_id": "x", "daily_rate": 450, "effective_from": "2026-12-01"}]
    person = {"expected": 720, "days": [
        {"date": "2026-11-26", "flag": "ok", "minutes": 720},
        {"date": "2026-11-27", "flag": "single", "minutes": 0},                                    # waiting for a decision: he came
        {"date": "2026-11-28", "flag": "single", "minutes": 0, "review": {"decision": "half"}},
        {"date": "2026-12-02", "flag": "ok", "minutes": 720},
        {"date": "2026-12-20", "flag": "ok", "minutes": 720}]}                                     # after the day looked at
    assert adv.earned_attendance(person, rates, START, date(2026, 12, 7)) == 400 + 400 + 200 + 450
    assert adv.earned_attendance(None, rates, START, date(2026, 12, 7)) == 0.0
    assert adv.earned_attendance(person, [], START, date(2026, 12, 7)) is None


def test_earned_all_reads_route_and_attendance_and_skips_hq(monkeypatch):
    db = FakeDB({"route_driver_days": [{"id": 1, "employee_id": "id-SB-PD001", "day": "2026-11-26", "money": 1000, "qty": {}},
                                       {"id": 2, "employee_id": "id-SB-PD999", "day": "2026-12-05", "money": 1000, "qty": {}}],   # another truck typed further
                 "employee_rates": [{"id": 1, "employee_id": "id-SB-PD001", "daily_rate": 120, "effective_from": "2020-01-01"},
                                    {"id": 2, "employee_id": "id-SB-FR001", "daily_rate": 400, "effective_from": "2020-01-01"},
                                    {"id": 3, "employee_id": "id-SB-FR007", "daily_rate": 500, "effective_from": "2020-01-01"}],
                 "attendance_punches": [{"employee_id": "id-SB-FR001", "punched_at": "2026-12-06T20:01:00"}]})
    monkeypatch.setattr(adv, "_sb", lambda: db)
    att = {"people": [{"employee_id": "id-SB-FR001", "expected": 720, "days": [{"date": f"2026-12-0{i}", "flag": "ok", "minutes": 720} for i in range(1, 7)]}]}
    import app.attendance as attendance
    monkeypatch.setattr(attendance, "_load_month", lambda month: att)
    emps = [emp("SB-PD001", position="พนักงานขับรถสาย"), emp("SB-FR001"), emp("SB-FR002"), emp("SB-FR007", pay_group="hq")]
    rules = {"id-SB-PD001": {"pay_group": "DRV-A"}}
    people = [p for f in adv.FORMS for p in adv.roster(emps, rules, MONTH, {e["id"]: {"2026-10"} for e in emps})[f]]
    got = adv._earned_all(MONTH, TODAY, people, emps, rules)
    assert got["id-SB-PD001"][0] == 120 + 50                                 # 1 day + 5% of 1,000
    # judged on HIS days: in to the 26th, though another truck's are typed to 05/12 (owner, 7 Dec 2026 -- every driver was flagged)
    assert got["id-SB-PD001"][1] == date(2026, 11, 26) and got["id-SB-PD001"][3] == START
    assert got["id-SB-FR001"][0] == 2400 and got["id-SB-FR002"][0] == 0.0    # scans reach him, no day of his: 0
    assert "id-SB-FR007" not in got                                         # HQ-paid: never worked out
    assert adv._earned_all(MONTH, date(2026, 11, 20), people, emps, rules) == {}       # the month has not started
    monkeypatch.setattr(attendance, "_load_month", lambda month: (_ for _ in ()).throw(RuntimeError("down")))
    got = adv._earned_all(MONTH, TODAY, people, emps, rules)
    assert "id-SB-FR001" not in got and "id-SB-PD001" in got                # attendance not readable: no warning for its people


# --------------------------------------------------------------------------------------------- amounts
def test_amounts_whole_baht_in_range():
    assert adv.check_amount(3000) == 3000 and adv.check_amount("8,000") == 8000
    assert adv.check_amount(None) is None and adv.check_amount("") is None and adv.check_amount(0) is None
    for bad, words in ((-1, "ติดลบ"), (50001, "50,000"), (1500.5, "สตางค์"), ("abc", "ไม่ถูกต้อง"), (True, "ไม่ถูกต้อง")):
        with pytest.raises(adv.AdvanceError, match=words):
            adv.check_amount(bad)
    assert adv.check_amount(50000) == 50000


def test_written_amounts():
    assert adv.parse_written("3,000") == (3000, True) and adv.parse_written("8000.-") == (8000, True)
    assert adv.parse_written("2000 บาท") == (2000, True) and adv.parse_written("3000.00") == (3000, True)
    assert adv.parse_written("") == (None, True) and adv.parse_written("-") == (None, True)
    assert adv.parse_written("ยังเบิกไม่ได้") == (None, True)
    assert adv.parse_written("3000?") == (3000, False) and adv.parse_written("2000 / 3000") == (2000, False)
    # a full stop after the number (16 rows of the first ผลิต scan, 11 Dec 2026) is a clean 3,000; so are "3000=" "3000.–" "3000 -"
    for t in ("3000.", "3,000.", "3000=", "3000.=", "3000.–", "3000 -", "3000. "):
        assert adv.parse_written(t) == (3000, True), t
    assert adv.parse_written("3000.5") == (3000, False) and adv.parse_written("300.") == (300, False)
    assert adv.parse_written("abc") == (None, False) and adv.parse_written("90000") == (90000, False)


def test_written_amounts_are_whole_thousands():
    # people draw 1,000 2,000 3,000 (owner, 7 Dec 2026): any other plain number is more likely misread -- kept, but to be checked
    for clean in ("3000", "3,000.-", "1000", "2,000 บาท", "50000", "50,000"):
        assert adv.parse_written(clean)[1] is True, clean
    assert adv.parse_written("3000") == (3000, True) and adv.parse_written("3,000.-") == (3000, True)
    assert adv.parse_written("3500") == (3500, False) and adv.parse_written("300") == (300, False)
    assert adv.parse_written("2,500.-") == (2500, False) and adv.parse_written("999") == (999, False)
    assert adv.parse_written("") == (None, True)
    assert adv.parse_written("60000") == (60000, False) and adv.parse_written("60,000") == (60000, False)        # over 50,000
    assert adv.parse_written(60000) == (60000, False)


def test_typed_amounts_are_not_held_to_thousands():
    assert adv.check_amount(2500) == 2500 and adv.check_amount("1,500") == 1500 and adv.check_amount(300) == 300
    assert adv.row_changes(ROW, INFO, {"amount": 2500}, owner=False)["amount"] == 2500


# --------------------------------------------------------------------------------------------- rows as the page gets them
INFO = {"eligible": True, "reason": None, "leaving": date(2026, 12, 25), "warn": True, "warn_text": adv.WARN_TEXT, "earned": 1234.0}


def test_the_wage_figure_is_the_owners_only():
    row = {"id": 1, "employee_id": "e", "code": "SB-FR001", "name": "ก", "dept": "ผลิต", "amount": "3000.00", "source": "auto", "unsure": False, "allowed": False}
    clerk = adv.public_row(row, INFO, owner=False)
    assert "earned" not in clerk and clerk["warn"] is True and clerk["warn_text"] == adv.WARN_TEXT
    assert clerk["amount"] == 3000.0 and clerk["leaving"] == "2026-12-25" and clerk["leaving_text"] == "ลาออก 25/12/2026"
    assert not any(isinstance(v, float) and v == 1234.0 for v in clerk.values())
    assert adv.public_row(row, INFO, owner=True)["earned"] == 1234.0
    gone = adv.public_row(row, None, owner=False)
    assert gone["eligible"] is False and gone["reason"] == adv.GONE and gone["warn"] is None


def test_sheet_view_counts_and_orders():
    sheet = {"id": 5, "form": "drv", "month": MONTH, "status": "draft", "scans": [{"path": "p/a", "name": "a.pdf", "pages": 2}, {"path": "p/b", "name": "b.jpg", "pages": 1}],
             "read": {"state": "done", "at": "2026-12-07T01:00:00+00:00", "unmatched": [{"code": "", "name": "x", "amount_text": "1000"}], "pages": [{"secret": 1}]}}
    rows = [{"id": 2, "employee_id": "b", "code": "SB-PD010", "amount": 8000}, {"id": 1, "employee_id": "a", "code": "SB-PD002", "amount": 3000},
            {"id": 3, "employee_id": "c", "code": "SB-PD003", "amount": None}]
    got = adv.public_sheet(sheet, rows, {}, owner=False)
    assert (got["count"], got["total"]) == (2, 11000) and [r["code"] for r in got["rows"]] == ["SB-PD002", "SB-PD003", "SB-PD010"]
    assert got["title"] == "รายการเบิกกลางเดือน : พนักงานขับรถ" and got["label"] == "ธันวาคม 2569"
    assert [(s["n"], s["name"]) for s in got["scans"]] == [(1, "a.pdf หน้า 1"), (2, "a.pdf หน้า 2"), (3, "b.jpg")]
    assert set(got["read"]) == {"state", "error", "at", "unmatched", "retry"} and got["read"]["retry"] == [1, 2, 3]   # no page read yet
    assert adv.scan_pages(sheet["scans"])[1]["path"] == "p/a/2.jpg"


def test_a_read_that_died_with_the_server_shows_as_an_error():
    long_ago = (datetime.now(timezone.utc) - timedelta(hours=1)).isoformat()
    assert adv.read_state({"state": "reading", "at": long_ago})["state"] == "error"
    assert adv.read_state({"state": "reading", "at": datetime.now(timezone.utc).isoformat()})["state"] == "reading"
    assert adv.read_state(None) is None


def test_sync_plan_adds_with_3000_for_eligible_drivers_and_never_drops_an_amount():
    people = [{"employee_id": "a", "code": "SB-PD001", "name": "ทวาย", "dept": "พนักงานขับรถสาย", "eligible": True},
              {"employee_id": "b", "code": "SB-PD052", "name": "สาคร", "dept": "พนักงานขับรถหน้าโรง", "eligible": False},
              {"employee_id": "c", "code": "SB-PD002", "name": "สำเริง ใหม่", "dept": "พนักงานขับรถสาย", "eligible": True}]
    existing = [{"id": 1, "employee_id": "c", "code": "SB-PD002", "name": "สำเริง", "dept": "พนักงานขับรถสาย", "amount": 3000},
                {"id": 2, "employee_id": "gone1", "amount": 3000}, {"id": 3, "employee_id": "gone2", "amount": None}]
    add, drop, change = adv.sync_plan(existing, people, "drv", MONTH)
    assert [(r["employee_id"], r["amount"], r["source"]) for r in add] == [("a", 3000, "auto"), ("b", None, "manual")]
    assert drop == [3] and change == [(1, {"name": "สำเริง ใหม่"})]
    add, _d, _c = adv.sync_plan([], people[:1], "fac", MONTH)
    assert add[0]["amount"] is None and add[0]["source"] == "manual"           # FOH starts empty
    # someone gone (or moved to the other list) whose 3,000 the page put there itself and nobody touched: dropped -- it is not his
    # advance; one someone typed or a scan gave stays
    existing = [{"id": 4, "employee_id": "moved", "amount": 3000, "source": "auto"}, {"id": 5, "employee_id": "typed", "amount": 3000, "source": "manual"},
                {"id": 6, "employee_id": "read", "amount": 2000, "source": "scan"}]
    _a, drop, _c = adv.sync_plan(existing, [], "drv", MONTH)
    assert drop == [4]


def test_a_driver_leaving_before_the_advance_day_starts_empty_and_stays_listed():
    people = [{"employee_id": k, "code": k, "name": k, "dept": "พนักงานขับรถสาย", "eligible": True, "leaving": d}
              for k, d in (("early", date(2026, 12, 14)), ("payday", date(2026, 12, 15)), ("late", date(2026, 12, 25)), ("stays", None))]
    add, _d, _c = adv.sync_plan([], people, "drv", MONTH)
    assert [(r["employee_id"], r["amount"], r["source"]) for r in add] == [("early", None, "manual"), ("payday", 3000, "auto"),
                                                                          ("late", 3000, "auto"), ("stays", 3000, "auto")]


# --------------------------------------------------------------------------------------------- refusals
ROW = {"id": 1, "employee_id": "e", "amount": None, "allowed": False}
NOT_YET = {"eligible": False, "reason": "ยังไม่ได้รับเงินเดือนครั้งแรก · เริ่ม 27/11/2026"}


def test_row_changes_refusals():
    with pytest.raises(adv.AdvanceDenied):
        adv.row_changes(ROW, INFO, {"allowed": True}, owner=False)              # the bookkeeper cannot allow
    with pytest.raises(adv.AdvanceError, match="ยังเบิกไม่ได้: ยังไม่ได้รับเงินเดือนครั้งแรก"):
        adv.row_changes(ROW, NOT_YET, {"amount": 3000}, owner=False)
    with pytest.raises(adv.AdvanceError, match="ยังเบิกไม่ได้"):
        adv.row_changes(ROW, NOT_YET, {"amount": 3000}, owner=True)             # the owner too, until he allows it
    assert adv.row_changes(ROW, NOT_YET, {"allowed": True, "amount": 3000}, owner=True) == {"allowed": True, "amount": 3000, "source": "manual", "unsure": False}
    assert adv.row_changes({**ROW, "allowed": True}, NOT_YET, {"amount": 2000}, owner=False)["amount"] == 2000
    with pytest.raises(adv.AdvanceError, match="ลบยอดเบิก"):
        adv.row_changes({**ROW, "allowed": True, "amount": 3000}, NOT_YET, {"allowed": False}, owner=True)
    with pytest.raises(adv.AdvanceError):
        adv.row_changes(ROW, INFO, {"unsure": True}, owner=False)
    with pytest.raises(adv.AdvanceError, match="สตางค์"):
        adv.row_changes(ROW, INFO, {"amount": 10.5}, owner=False)
    with pytest.raises(adv.AdvanceError, match="50,000"):
        adv.row_changes(ROW, INFO, {"amount": 60000}, owner=False)
    with pytest.raises(adv.AdvanceError, match="ติดลบ"):
        adv.row_changes(ROW, INFO, {"amount": -5}, owner=False)
    with pytest.raises(adv.AdvanceError):
        adv.row_changes(ROW, INFO, {}, owner=False)
    assert adv.row_changes(ROW, INFO, {"unsure": False}, owner=False) == {"unsure": False}
    assert adv.row_changes({**ROW, "amount": "8000.00"}, INFO, {"unsure": False}, owner=False) == {"unsure": False}
    for read_as in (90000, "1500.50"):                                       # read off the paper: ถูกแล้ว cannot pass it
        with pytest.raises(adv.AdvanceError, match="แก้ยอดก่อน"):
            adv.row_changes({**ROW, "amount": read_as}, INFO, {"unsure": False}, owner=False)
    assert adv.row_changes({**ROW, "amount": 90000}, INFO, {"unsure": False, "amount": 9000}, owner=False)["amount"] == 9000
    assert adv.row_changes({**ROW, "amount": 3000}, None, {"note": " ดูอีกที "}, owner=False) == {"note": "ดูอีกที"}   # a gone row: a note is fine
    assert adv.row_changes(ROW, NOT_YET, {"amount": None}, owner=False)["amount"] is None


def test_confirm_problems():
    sheet = {"status": "draft", "read": None}
    ok = [{"employee_id": "e", "amount": 3000, "unsure": False}]
    assert adv.confirm_problems(sheet, ok, {"e": INFO}) is None
    assert "อ่านไม่ชัด" in adv.confirm_problems(sheet, [{**ok[0], "unsure": True}], {"e": INFO})
    # blank but unsure (the reads disagreed, or it was hard to read): it may be a drawn amount -- checked first
    assert "อ่านไม่ชัด" in adv.confirm_problems(sheet, [{"employee_id": "e", "amount": None, "unsure": True}], {"e": INFO})
    assert adv.confirm_problems(sheet, [{"employee_id": "e", "amount": None, "unsure": False}], {"e": INFO}) is None
    for bad in (90000, 1500.5, "60000.00", -1):                              # an amount that could never have been typed
        assert "ยอดใช้ไม่ได้" in adv.confirm_problems(sheet, [{**ok[0], "amount": bad}], {"e": INFO})
    # someone no longer on THIS sheet's list (gone, or now on the other form) with an amount; allowed or not
    assert "ไม่อยู่ในรายชื่อของใบนี้" in adv.confirm_problems(sheet, ok, {})
    assert "ไม่อยู่ในรายชื่อของใบนี้" in adv.confirm_problems(sheet, [{**ok[0], "allowed": True}], {})
    assert adv.confirm_problems(sheet, [{**ok[0], "amount": None}], {}) is None
    assert "กำลังอ่าน" in adv.confirm_problems({**sheet, "read": {"state": "reading", "at": datetime.now(timezone.utc).isoformat()}}, ok, {"e": INFO})
    assert "ยังเบิกไม่ได้" in adv.confirm_problems(sheet, ok, {"e": NOT_YET})
    assert adv.confirm_problems(sheet, [{**ok[0], "allowed": True}], {"e": NOT_YET}) is None
    assert adv.confirm_problems({"status": "confirmed"}, ok, {}) == "ใบนี้ยืนยันแล้ว"


# --------------------------------------------------------------------------------------------- the scan read
ROWS = [{"id": 1, "employee_id": "a", "code": "SB-FR001", "name": "จรูญ มินฉิมพลี", "amount": None, "source": "manual", "updated_at": "2026-12-07T01:00:00+00:00"},
        {"id": 2, "employee_id": "b", "code": "SB-FR002", "name": "สอาด เถื่อนผา", "amount": None, "source": "manual", "updated_at": "2026-12-07T01:00:00+00:00"},
        {"id": 3, "employee_id": "c", "code": "SB-FR003", "name": "แหยม พวนกิ่ง", "amount": None, "source": "manual", "updated_at": "2026-12-07T01:00:00+00:00"},
        {"id": 4, "employee_id": "d", "code": "SB-FR112", "name": "ทู (MR. ZAW LIN TUN)", "amount": None, "source": "manual", "updated_at": "2026-12-07T01:00:00+00:00"}]
INFOS = {"a": INFO, "b": INFO, "c": INFO, "d": NOT_YET}


def line(code, name, text, unsure=False):
    return {"code": code, "name": name, "amount_text": text, "unsure": unsure}


def test_a_read_fills_amounts_and_marks_what_to_check():
    first = [line("SB-FR001", "จรูญ", "3,000"), line("SB FR 2", "สอาด", "8000"), line("", "แหยม พวนกิ่ง", ""), line("SB-FR112", "ทู", "3000"),
             line("", "สมชาย ใหม่", "2000")]
    second = [line("SB-FR001", "จรูญ", "3000"), line("SB-FR002", "สอาด", "5000"), line("SB-FR003", "แหยม", ""), line("SB-FR112", "ทู", "3000")]
    changes, unmatched = adv.apply_read(ROWS, [{"rows": first, "second": second}], "2026-12-07T02:00:00+00:00", INFOS)
    got = dict(changes)
    assert got[1] == {"amount": 3000, "source": "scan", "read_text": "3,000", "unsure": False}
    assert got[2]["amount"] == 8000 and got[2]["unsure"] is True               # the second read saw 5000
    assert got[3] == {"amount": None, "source": "scan", "read_text": None, "unsure": False}       # matched by name, blank
    assert got[4]["amount"] == 3000 and got[4]["unsure"] is True               # may not draw, an amount is written
    assert unmatched == [{"code": "", "name": "สมชาย ใหม่", "amount_text": "2000"}]


def test_a_read_never_overwrites_what_she_typed_after_it_began():
    rows = [{**ROWS[0], "amount": 2000, "source": "manual", "updated_by": "เมย์", "updated_at": "2026-12-07T03:00:00+00:00"},
            {**ROWS[1], "amount": 3000, "source": "manual", "updated_by": "เมย์", "updated_at": "2026-12-07T03:00:00+00:00"},
            {**ROWS[2], "amount": None, "source": "manual", "updated_by": "ระบบ", "updated_at": "2026-12-07T03:00:00+00:00"}]   # made by the list
    first = [line("SB-FR001", "", "3000"), line("SB-FR002", "", "3000"), line("SB-FR003", "", "1000")]
    changes = dict(adv.apply_read(rows, [{"rows": first, "second": first}], "2026-12-07T02:00:00+00:00", INFOS)[0])
    assert changes[1] == {"read_text": "3000", "unsure": True}                  # hers kept, the paper says otherwise: to check
    assert changes[2] == {"read_text": "3000", "unsure": False}                 # hers agrees with the paper
    assert changes[3]["amount"] == 1000 and changes[3]["source"] == "scan"
    later = dict(adv.apply_read(rows, [{"rows": first, "second": first}], "2026-12-07T04:00:00+00:00", INFOS)[0])
    assert later[1]["amount"] == 3000                                           # typed before the read began: the read applies


def test_a_read_of_an_amount_that_is_not_whole_thousands_is_to_check():
    lines = [line("SB-FR001", "", "2500"), line("SB-FR002", "", "3000"), line("SB-FR003", "", "300")]
    changes = dict(adv.apply_read(ROWS, [{"rows": lines, "second": lines}], None, INFOS)[0])
    assert changes[1] == {"amount": 2500, "source": "scan", "read_text": "2500", "unsure": True}     # both reads agree: still to check
    assert changes[2] == {"amount": 3000, "source": "scan", "read_text": "3000", "unsure": False}
    assert changes[3] == {"amount": 300, "source": "scan", "read_text": "300", "unsure": True}
    # a row she typed after the read began keeps her amount; the paper's odd figure still marks it
    mine = [{**ROWS[0], "amount": 2500, "source": "manual", "updated_by": "เมย์", "updated_at": "2026-12-07T03:00:00+00:00"}] + ROWS[1:]
    got = dict(adv.apply_read(mine, [{"rows": lines, "second": lines}], "2026-12-07T02:00:00+00:00", INFOS)[0])
    assert got[1] == {"read_text": "2500", "unsure": True}


def test_unsure_from_the_ai_a_messy_amount_and_a_person_twice():
    first = [line("SB-FR001", "", "3000", unsure=True), line("SB-FR002", "", "3000?"), line("SB-FR003", "", "1000"), line("SB-FR003", "", "2000")]
    changes = dict(adv.apply_read(ROWS, [{"rows": first, "second": first}], None, INFOS)[0])
    assert changes[1]["unsure"] and changes[2]["unsure"] and changes[2]["amount"] == 3000
    assert changes[3]["amount"] == 1000 and changes[3]["unsure"] is True
    assert adv.disagree([line("SB-FR001", "", "3000")], []) == {0}
    assert adv.match_row(line("", "นาย จรูญ  มินฉิมพลี", ""), ROWS)["id"] == 1                 # title and spaces do not matter
    assert adv.match_row(line("", "ทู", ""), ROWS)["id"] == 4                                   # first name only one row has
    assert adv.match_row(line("SB-PD099", "", ""), ROWS) is None


# --------------------------------------------------------------------------------------------- the flows, over a small in-memory database
class FakeDB:
    SupabaseError = supabase.SupabaseError
    PRIVATE_BUCKET = "customer-files"

    def __init__(self, tables=None, missing=()):
        self.t = {k: [dict(r) for r in v] for k, v in (tables or {}).items()}
        self.files: dict = {}
        self.missing = set(missing)
        self.ids: dict = {}

    def _rows(self, table):
        if table in self.missing:
            raise supabase.SupabaseError(f"select {table} failed: HTTP 404 PGRST205")
        return self.t.setdefault(table, [])

    @staticmethod
    def _ok(row, key, cond):
        if key in ("select", "order", "limit", "offset"):
            return True
        if key == "and":
            col, op, val = re.fullmatch(r"\((\w+)\.(\w+)\.(.*)\)", cond).groups()
            return FakeDB._ok(row, col, f"{op}.{val}")
        op, val = cond.split(".", 1)
        v = row.get(key)
        sv = None if v is None else str(v)
        if op == "eq":
            return sv == val
        if op == "in":
            return sv in val.strip("()").split(",")
        if op == "is":
            return v is None
        if op == "lt":
            return sv is not None and sv < val
        if op == "lte":
            return sv is not None and sv <= val
        if op == "gte":
            return sv is not None and sv >= val
        raise AssertionError(cond)

    def select(self, table, params=None):
        params = params or {}
        out = [dict(r) for r in self._rows(table) if all(self._ok(r, k, c) for k, c in params.items())]
        return out[: int(params["limit"])] if "limit" in params and "offset" not in params else out

    def select_all(self, table, params):
        return self.select(table, {k: v for k, v in params.items() if k not in ("limit", "offset")})

    def parallel(self, *calls):
        return [c() for c in calls]

    def insert(self, table, rows, on_conflict=None, ignore_duplicates=False):
        out = []
        for r in rows:
            if on_conflict and any(all(str(x.get(k)) == str(r.get(k)) for k in on_conflict.split(",")) for x in self._rows(table)):
                continue
            self.ids[table] = self.ids.get(table, 100) + 1
            new = {"id": self.ids[table], "status": "draft", "scans": [], "read": None, "source": "manual", "unsure": False, "allowed": False,
                   "updated_at": datetime.now(timezone.utc).isoformat(), **r} if table.startswith("advance_") else {"id": self.ids[table], **r}
            self._rows(table).append(new)
            out.append(dict(new))
        return out

    def update(self, table, match, values):
        out = []
        for r in self._rows(table):
            if all(self._ok(r, k, c) for k, c in match.items()):
                r.update(values)
                out.append(dict(r))
        return out

    def delete(self, table, match):
        self.t[table] = [r for r in self._rows(table) if not all(self._ok(r, k, c) for k, c in match.items())]

    def storage_upload(self, path, data, content_type, upsert=False, bucket=None):
        self.files[(bucket, path)] = data

    def storage_download(self, path, bucket=None):
        return self.files[(bucket, path)]


EMPLOYEES = [emp("SB-PD001", "ทวาย กำจันทร์", position="พนักงานขับรถสาย", start_date="2015-03-26"),
             emp("SB-PD052", "สาคร พรหมทอง", position="พนักงานขับรถหน้าโรง", start_date="2026-11-27"),
             emp("SB-PD053", "ประพันธ์ เกิดมาก", position="พนักงานขับรถหน้าโรง", start_date="2026-12-03"),
             emp("SB-FR001", "จรูญ มินฉิมพลี", position="ช่าง"), emp("SB-FR020", "แตงโม", position="นับกระสอบ"),
             emp("SB-FR007", "สุกัญญา", position="เสมียนออฟฟิศ", pay_group="hq"),
             emp("SB-FR028", "ธงเม", position="เด็กรถ", status="resigned", end_date="2026-12-25"),
             emp("SB-FR061", "ดูเรง", status="resigned", end_date="2026-11-25"), emp("SB-KK001", branch="แก่งคอย")]


@pytest.fixture
def db(monkeypatch):
    d = FakeDB({"employees": EMPLOYEES, "employee_pay_rules": [{"employee_id": "id-SB-PD001", "pay_group": "DRV-D"}],
                "employee_pay_months": [{"id": 1, "employee_id": "id-SB-FR001", "code": "SB-FR001", "month": "2026-10"},
                                        {"id": 2, "employee_id": None, "code": "SB-FR028", "month": "2026-10"}],
                "pay_closing_lines": [], "advance_sheets": [], "advance_rows": []})
    monkeypatch.setattr(adv, "_sb", lambda: d)
    monkeypatch.setattr(adv, "_earned_all", lambda month, today, people, emps, rules, **k: {"id-SB-PD001": (12345.0, TODAY, TODAY),
                                                                                            "id-SB-FR001": (1200.0, TODAY, TODAY)})
    adv.forget()
    yield d
    adv.forget()


def test_first_look_makes_both_sheets_with_the_right_people(db):
    got = adv.month_view(MONTH, TODAY, owner=False)
    assert got["label"] == "ธันวาคม 2569" and got["owner"] is False and set(got["forms"]) == {"drv", "fac", "kk"}
    drv, fac = got["forms"]["drv"], got["forms"]["fac"]
    assert [r["code"] for r in drv["rows"]] == ["SB-PD001", "SB-PD052", "SB-PD053"]
    assert [(r["eligible"], r["amount"], r["source"]) for r in drv["rows"]] == [(True, 3000, "auto"), (False, None, "manual"), (False, None, "manual")]
    assert drv["rows"][1]["reason"] == "ยังไม่ได้รับเงินเดือนครั้งแรก · เริ่ม 27/11/2026"
    assert drv["rows"][2]["reason"] == "ยังไม่ได้รับเงินเดือนครั้งแรก · เริ่ม 03/12/2026"
    assert (drv["count"], drv["total"], drv["status"]) == (1, 3000, "draft")
    assert [r["code"] for r in fac["rows"]] == ["SB-FR001", "SB-FR007", "SB-FR020", "SB-FR028"]          # HQ-paid listed, the leaver too
    by = {r["code"]: r for r in fac["rows"]}
    assert all(r["amount"] is None for r in fac["rows"])
    assert by["SB-FR028"]["leaving"] == "2026-12-25" and by["SB-FR028"]["eligible"]                       # paid in 10/2026 (by code)
    assert by["SB-FR020"]["reason"] == "ไม่มีวันเริ่มงาน และยังไม่เคยได้รับเงินเดือน"
    assert by["SB-FR001"]["warn"] is True and by["SB-FR007"]["warn"] is None
    assert not any("earned" in r for f in got["forms"].values() for r in f["rows"])
    owner = adv.month_view(MONTH, TODAY, owner=True)
    assert {r["code"]: r["earned"] for r in owner["forms"]["fac"]["rows"]}["SB-FR001"] == 1200.0
    # แก่งคอย's sheet (owner, 8 Dec 2026): SB-KK001 has no start date and no pay record -- listed, not ticked
    kk = got["forms"]["kk"]
    assert (kk["title"], kk["tab"], kk["branch"], kk["as_is"]) == ("รายการเบิกกลางเดือน : แก่งคอย", "แก่งคอย", "แก่งคอย", True)
    assert [(r["code"], r["eligible"], r["amount"], r["reason"]) for r in kk["rows"]] == [("SB-KK001", False, None, adv.NO_START)]
    assert next(s for s in db.t["advance_sheets"] if s["form"] == "kk")["branch"] == "แก่งคอย"
    assert len(db.t["advance_sheets"]) == 3 and len(db.t["advance_rows"]) == 8                           # the second look made nothing new


def pay_sheets(db, monkeypatch):
    """What the pay page reads from this little database (app/payroll.py advance_sheets): {form: {employee id: amount or None}}."""
    from app import payroll
    monkeypatch.setattr(supabase, "select_all", db.select_all)
    return {f: s["amounts"] for f, s in payroll.advance_sheets(MONTH).items()}


def test_the_drivers_sheet_is_never_confirmed_and_counts_as_it_stands(db, monkeypatch):
    drv = adv.month_view(MONTH, TODAY, owner=False)["forms"]["drv"]
    tawai, sakorn = drv["rows"][0], drv["rows"][1]
    with pytest.raises(adv.AdvanceError, match="ยังเบิกไม่ได้"):
        adv.update_row(sakorn["id"], {"amount": 3000}, "เมย์", TODAY, owner=False)
    with pytest.raises(adv.AdvanceDenied):
        adv.update_row(sakorn["id"], {"allowed": True}, "เมย์", TODAY, owner=False)
    got = adv.update_row(sakorn["id"], {"allowed": True, "amount": 2000}, "เจ้าของ", TODAY, owner=True)
    assert got["allowed"] and got["amount"] == 2000 and got["source"] == "manual"
    got = adv.update_row(tawai["id"], {"amount": 8000}, "เมย์", TODAY, owner=False)
    assert got["amount"] == 8000 and "earned" not in got
    # a draft, and it is what the pay page takes for the drivers (owner, 7 Dec 2026: "they dont have to confirm")
    assert pay_sheets(db, monkeypatch) == {"drv": {"id-SB-PD001": 8000, "id-SB-PD052": 2000, "id-SB-PD053": None}, "kk": {"id-SB-KK001": None}}
    from app import payroll
    forgot = []
    monkeypatch.setattr(payroll, "forget", lambda: forgot.append(1))
    with pytest.raises(adv.AdvanceError, match="ใบคนขับไม่ต้องยืนยัน"):
        adv.confirm(drv["id"], "เมย์", TODAY, owner=False)
    with pytest.raises(adv.AdvanceError, match="ใบคนขับไม่ต้องยืนยัน"):
        adv.confirm(drv["id"], "เจ้าของ", TODAY, owner=True, unread_ok=True)       # the owner neither
    sheet = next(s for s in db.t["advance_sheets"] if s["id"] == drv["id"])
    assert (sheet["status"], sheet.get("confirmed_by"), sheet.get("confirmed_at")) == ("draft", None, None) and forgot == []
    # she fixes it through the month: still open, and the pay page follows at once
    assert adv.update_row(tawai["id"], {"amount": None}, "เมย์", TODAY, owner=False)["amount"] is None
    assert pay_sheets(db, monkeypatch) == {"drv": {"id-SB-PD001": None, "id-SB-PD052": 2000, "id-SB-PD053": None}, "kk": {"id-SB-KK001": None}}


def test_edit_confirm_reopen_and_what_the_pay_page_gets(db, monkeypatch):
    fac = adv.month_view(MONTH, TODAY, owner=False)["forms"]["fac"]
    by = {r["code"]: r for r in fac["rows"]}
    with pytest.raises(adv.AdvanceError, match="ยังเบิกไม่ได้"):
        adv.update_row(by["SB-FR020"]["id"], {"amount": 3000}, "เมย์", TODAY, owner=False)
    adv.update_row(by["SB-FR001"]["id"], {"amount": 8000}, "เมย์", TODAY, owner=False)
    adv.update_row(by["SB-FR028"]["id"], {"amount": 2000}, "เมย์", TODAY, owner=False)
    assert adv.confirmed_amounts(MONTH, "สระบุรี", "fac") is None                                        # draft: the pay page goes on as before
    assert "fac" not in pay_sheets(db, monkeypatch)                                                       # (the drivers' sheet is there: it counts)
    sheet = adv.confirm(fac["id"], "เมย์", TODAY, owner=False)
    assert sheet["status"] == "confirmed" and sheet["confirmed_by"] == "เมย์" and sheet["total"] == 10000
    with pytest.raises(adv.AdvanceError, match="ยืนยันแล้ว"):
        adv.update_row(by["SB-FR001"]["id"], {"amount": 3000}, "เมย์", TODAY, owner=False)
    want = {"id-SB-FR001": 8000.0, "id-SB-FR007": None, "id-SB-FR020": None, "id-SB-FR028": 2000.0}
    assert adv.confirmed_amounts(MONTH, "สระบุรี", "fac") == want
    assert adv.confirmed_amounts(MONTH, "สระบุรี", "drv") is None                                        # the drivers' sheet is never confirmed
    got = pay_sheets(db, monkeypatch)
    assert got["fac"] == want and set(got) == {"fac", "drv", "kk"}
    with pytest.raises(adv.AdvanceDenied):
        adv.reopen(fac["id"], TODAY, owner=False)
    assert adv.reopen(fac["id"], TODAY, owner=True)["status"] == "draft"
    assert adv.confirmed_amounts(MONTH, "สระบุรี", "fac") is None
    assert set(pay_sheets(db, monkeypatch)) == {"drv", "kk"}                                              # reopened: no source again


def test_a_confirmed_sheet_keeps_its_rows_when_people_change(db):
    fac = adv.month_view(MONTH, TODAY, owner=False)["forms"]["fac"]
    adv.confirm(fac["id"], "เมย์", TODAY, owner=False)
    db.t["employees"] = [e for e in db.t["employees"] if e["code"] != "SB-FR020"]
    adv.forget()
    again = adv.month_view(MONTH, TODAY, owner=False)["forms"]["fac"]
    assert [r["code"] for r in again["rows"]] == ["SB-FR001", "SB-FR007", "SB-FR020", "SB-FR028"]       # no amount, yet kept: confirmed
    assert again["rows"][2]["reason"] == adv.GONE
    # the same on a draft drops him (test_a_draft_drops_a_gone_person_without_an_amount_only): the drivers' sheet, never confirmed
    assert [r["code"] for r in adv.month_view(MONTH, TODAY, owner=False)["forms"]["drv"]["rows"]] == ["SB-PD001", "SB-PD052", "SB-PD053"]


def test_a_draft_drops_a_gone_person_without_an_amount_only(db):
    drv = adv.month_view(MONTH, TODAY, owner=False)["forms"]["drv"]
    db.t["employees"] = [e for e in db.t["employees"] if e["code"] not in ("SB-PD001", "SB-PD053")]
    adv.forget()
    again = adv.month_view(MONTH, TODAY, owner=False)["forms"]["drv"]
    assert [r["code"] for r in again["rows"]] == ["SB-PD001", "SB-PD052"]                               # 3,000 on it: kept
    assert again["rows"][0]["eligible"] is False and again["id"] == drv["id"]


def test_upload_read_and_apply(db, monkeypatch):
    fac = adv.month_view(MONTH, TODAY, owner=False)["forms"]["fac"]
    monkeypatch.setattr(adv, "_pages_of", lambda name, raw: [b"page1", b"page2"] if name.endswith(".pdf") else [b"img"])
    got = adv.add_scan(fac["id"], [("scan.pdf", b"%PDF-1"), ("photo.jpg", b"jpg")], "เมย์", start_thread=False)
    assert got == {"read": {"state": "reading"}, "pages": 3}
    sheet = db.t["advance_sheets"][1] if db.t["advance_sheets"][1]["form"] == "fac" else db.t["advance_sheets"][0]
    assert [s["pages"] for s in sheet["scans"]] == [2, 1] and sheet["read"]["state"] == "reading"
    assert adv.scan_image(fac["id"], 2) == b"page2" and adv.scan_image(fac["id"], 3) == b"img"
    with pytest.raises(adv.AdvanceError, match="กำลังอ่าน"):
        adv.add_scan(fac["id"], [("other.jpg", b"x")], "เมย์", start_thread=False)
    with pytest.raises(adv.AdvanceError, match="กำลังอ่าน"):
        adv.confirm(fac["id"], "เมย์", TODAY, owner=False)
    pages = {b"page1": [line("SB-FR001", "จรูญ", "3,000"), line("SB-FR020", "แตงโม", "2000")],
             b"page2": [line("SB-FR028", "ธงเม", "8000"), line("SB-FR099", "ใครไม่รู้", "1000")], b"img": []}
    monkeypatch.setattr(adv, "read_twice", lambda data, mime: {"rows": pages[data], "second": pages[data]})
    adv.run_read(fac["id"], [1, 2, 3], TODAY)
    view = adv.sheet_view(fac["id"], TODAY, owner=False)
    by = {r["code"]: r for r in view["rows"]}
    assert view["read"]["state"] == "done" and view["read"]["unmatched"] == [{"code": "SB-FR099", "name": "ใครไม่รู้", "amount_text": "1000"}]
    assert (by["SB-FR001"]["amount"], by["SB-FR001"]["source"], by["SB-FR001"]["unsure"]) == (3000, "scan", False)
    assert by["SB-FR020"]["amount"] == 2000 and by["SB-FR020"]["unsure"]                                  # may not draw: to check
    assert by["SB-FR028"]["amount"] == 8000 and by["SB-FR028"]["read_text"] == "8000"
    with pytest.raises(adv.AdvanceError, match="อ่านไม่ชัด"):
        adv.confirm(fac["id"], "เมย์", TODAY, owner=False)
    adv.update_row(by["SB-FR020"]["id"], {"amount": None}, "เมย์", TODAY, owner=False)
    assert adv.confirm(fac["id"], "เมย์", TODAY, owner=False)["status"] == "confirmed"
    with pytest.raises(adv.AdvanceError, match="ยืนยันแล้ว"):
        adv.add_scan(fac["id"], [("again.jpg", b"y")], "เมย์", start_thread=False)


def fac_sheet(db):
    return next(s for s in db.t["advance_sheets"] if s["form"] == "fac")


def test_a_failed_read_is_said_and_the_same_file_may_come_again_until_it_is_read(db, monkeypatch):
    fac = adv.month_view(MONTH, TODAY, owner=False)["forms"]["fac"]
    monkeypatch.setattr(adv, "_pages_of", lambda name, raw: [b"img"])
    adv.add_scan(fac["id"], [("a.jpg", b"same")], "เมย์", start_thread=False)
    monkeypatch.setattr(adv, "read_twice", lambda data, mime: (_ for _ in ()).throw(RuntimeError("อ่านหน้านี้ไม่สำเร็จ")))
    adv.run_read(fac["id"], [1], TODAY)
    view = adv.sheet_view(fac["id"], TODAY, owner=False)
    assert view["read"]["state"] == "error" and "อ่านหน้านี้ไม่สำเร็จ" in view["read"]["error"] and view["read"]["retry"] == [1]
    # no page of it was read: the same file is taken again, in its own place (page 1 still), not added beside it
    assert adv.add_scan(fac["id"], [("b.jpg", b"same")], "เมย์", start_thread=False) == {"read": {"state": "reading"}, "pages": 1}
    assert [s["name"] for s in fac_sheet(db)["scans"]] == ["b.jpg"]
    monkeypatch.setattr(adv, "read_twice", lambda data, mime: {"rows": [line("SB-FR001", "", "3000")], "second": [line("SB-FR001", "", "3000")]})
    adv.run_read(fac["id"], [1], TODAY)
    view = adv.sheet_view(fac["id"], TODAY, owner=False)
    assert view["read"]["state"] == "done" and view["read"]["retry"] == [] and view["rows"][0]["amount"] == 3000
    with pytest.raises(adv.AdvanceError, match="อัปโหลดไฟล์นี้ไปแล้ว"):                       # read now: never again
        adv.add_scan(fac["id"], [("c.jpg", b"same")], "เมย์", start_thread=False)
    with pytest.raises(adv.AdvanceError, match="ไม่มีหน้าที่ต้องอ่านใหม่"):
        adv.reread(fac["id"], "เมย์", start_thread=False)


def test_read_again_reads_only_the_pages_that_failed_or_never_finished(db, monkeypatch):
    fac = adv.month_view(MONTH, TODAY, owner=False)["forms"]["fac"]
    monkeypatch.setattr(adv, "_pages_of", lambda name, raw: [raw + b"1", raw + b"2", raw + b"3"])
    adv.add_scan(fac["id"], [("a.pdf", b"a")], "เมย์", start_thread=False)
    with pytest.raises(adv.AdvanceError, match="กำลังอ่าน"):
        adv.reread(fac["id"], "เมย์", start_thread=False)
    asked = []

    def read(data, mime):
        asked.append(data)
        if data == b"a2":
            raise RuntimeError("หน้าเบลอ")
        return {"rows": [line("SB-FR001", "", "3000")] if data == b"a1" else [], "second": [line("SB-FR001", "", "3000")] if data == b"a1" else []}
    monkeypatch.setattr(adv, "read_twice", read)
    adv.run_read(fac["id"], [1, 2], TODAY)                                   # page 3 never finished (the server went down)
    view = adv.sheet_view(fac["id"], TODAY, owner=False)
    assert view["read"]["state"] == "done" and "หน้า 2: หน้าเบลอ" in view["read"]["error"] and view["read"]["retry"] == [2, 3]
    # pages no read got through block the confirm (their people would count as "not drawn"), unless she typed them herself
    assert "หน้า 2, 3" in adv.confirm_problems(fac_sheet(db), [], {})
    assert adv.confirm_problems(fac_sheet(db), [], {}, unread_ok=True) is None
    started = []
    monkeypatch.setattr(adv, "threading", types.SimpleNamespace(Thread=lambda target, args, name, daemon: types.SimpleNamespace(start=lambda: started.append(args))))
    assert adv.reread(fac["id"], "เมย์") == {"read": {"state": "reading"}, "pages": 2}
    [(sid, ns, today, token)] = started
    assert (sid, ns) == (fac["id"], [2, 3]) and token == fac_sheet(db)["read"]["at"]
    asked.clear()
    monkeypatch.setattr(adv, "read_twice", lambda data, mime: asked.append(data) or {"rows": [], "second": []})
    adv.run_read(sid, ns, TODAY, token)
    assert asked == [b"a2", b"a3"]
    view = adv.sheet_view(fac["id"], TODAY, owner=False)
    assert view["read"]["state"] == "done" and view["read"]["error"] is None and view["read"]["retry"] == []
    assert view["rows"][0]["amount"] == 3000                                 # page 1's reading stands


def test_a_read_that_is_no_longer_the_sheets_writes_nothing(db, monkeypatch):
    fac = adv.month_view(MONTH, TODAY, owner=False)["forms"]["fac"]
    monkeypatch.setattr(adv, "_pages_of", lambda name, raw: [b"img"])
    adv.add_scan(fac["id"], [("a.jpg", b"a")], "เมย์", start_thread=False)
    token = fac_sheet(db)["read"]["at"]
    monkeypatch.setattr(adv, "read_twice", lambda data, mime: {"rows": [line("SB-FR001", "", "3000")], "second": [line("SB-FR001", "", "3000")]})
    before = [dict(r) for r in db.t["advance_rows"]]
    adv.run_read(fac["id"], [1], TODAY, "2026-12-07T00:00:00+00:00")         # a newer read (อ่านใหม่) has begun since
    assert db.t["advance_rows"] == before and fac_sheet(db)["read"]["state"] == "reading"
    fac_sheet(db)["status"] = "confirmed"                                    # confirmed meanwhile (the read was taken for dead)
    adv.run_read(fac["id"], [1], TODAY, token)
    assert db.t["advance_rows"] == before and fac_sheet(db)["read"]["state"] == "reading"
    fac_sheet(db)["status"] = "draft"
    adv.run_read(fac["id"], [1], TODAY, token)                               # its own read: written
    assert fac_sheet(db)["read"]["state"] == "done" and adv.sheet_view(fac["id"], TODAY, owner=False)["rows"][0]["amount"] == 3000


def test_two_uploads_at_the_same_moment_start_one_read(db, monkeypatch):
    fac = adv.month_view(MONTH, TODAY, owner=False)["forms"]["fac"]
    monkeypatch.setattr(adv, "_pages_of", lambda name, raw: [b"img"])
    stale = {**fac_sheet(db), "updated_at": "2026-12-07T00:00:00+00:00"}      # loaded before the other upload marked the sheet
    real = adv._sheet
    calls = []
    monkeypatch.setattr(adv, "_sheet", lambda sid: calls.append(sid) or (dict(stale) if len(calls) == 1 else real(sid)))
    with pytest.raises(adv.AdvanceError, match="ใบนี้เพิ่งเปลี่ยน"):          # nothing is reading: "try again", not "a read is running"
        adv.add_scan(fac["id"], [("a.jpg", b"a")], "เมย์", start_thread=False)
    assert db.files == {} and fac_sheet(db)["scans"] == [] and fac_sheet(db)["read"] is None     # nothing stored, nothing marked


def test_an_upload_of_any_number_of_files_and_pages_is_taken_and_a_long_read_is_given_its_time(db, monkeypatch):
    """Owner, 25 Dec 2026: photos are never limited (there was a cap of 10 files and 30 pages an upload)."""
    fac = adv.month_view(MONTH, TODAY, owner=False)["forms"]["fac"]
    monkeypatch.setattr(adv, "_pages_of", lambda name, raw: [raw + b"1", raw + b"2"])
    files = [(f"p{i}.pdf", b"f%d" % i) for i in range(35)]
    assert adv.add_scan(fac["id"], files, "เมย์", start_thread=False) == {"read": {"state": "reading"}, "pages": 70}
    read = fac_sheet(db)["read"]
    assert read["todo"] == 70 and len(fac_sheet(db)["scans"]) == 35
    began = adv._ts(read["at"]).timestamp()
    # 70 pages = 3 reads of MAX_PAGES: not taken for dead before 3 x READ_STALE_SECONDS (a read of up to 30 pages: after one, as before)
    assert adv.read_state(read, began + 2.9 * adv.READ_STALE_SECONDS)["state"] == "reading"
    assert adv.read_state(read, began + 3.1 * adv.READ_STALE_SECONDS)["state"] == "error"
    assert adv.read_state({**read, "todo": 30}, began + 1.1 * adv.READ_STALE_SECONDS)["state"] == "error"
    assert adv.read_state({k: v for k, v in read.items() if k != "todo"}, began + 1.1 * adv.READ_STALE_SECONDS)["state"] == "error"


def test_a_big_drop_comes_in_parts_and_is_read_once_when_the_last_part_is_in(db, monkeypatch):
    fac = adv.month_view(MONTH, TODAY, owner=False)["forms"]["fac"]
    monkeypatch.setattr(adv, "_pages_of", lambda name, raw: [raw])
    assert adv.add_scan(fac["id"], [("a.jpg", b"a"), ("b.jpg", b"b")], "เมย์", start_thread=False, hold=True) == {"held": 2}
    sheet = fac_sheet(db)
    assert sheet["read"] is None and [s.get("held") for s in sheet["scans"]] == [True, True]       # stored, nothing is reading
    assert adv.scan_image(fac["id"], 2) == b"b"
    assert adv.add_scan(fac["id"], [("c.jpg", b"c")], "เมย์", start_thread=False, hold=True) == {"held": 1}
    # the last part: its own page and the three stored before, in ONE read
    assert adv.add_scan(fac["id"], [("d.jpg", b"d")], "เมย์", start_thread=False) == {"read": {"state": "reading"}, "pages": 4}
    sheet = fac_sheet(db)
    assert [s["name"] for s in sheet["scans"]] == ["a.jpg", "b.jpg", "c.jpg", "d.jpg"] and not any("held" in s for s in sheet["scans"])
    assert sheet["read"]["state"] == "reading" and sheet["read"]["todo"] == 4
    with pytest.raises(adv.AdvanceError, match="กำลังอ่าน"):                                      # no part is taken while a read runs
        adv.add_scan(fac["id"], [("e.jpg", b"e")], "เมย์", start_thread=False, hold=True)


def test_a_stored_part_read_by_read_again_is_not_read_twice_by_the_next_upload(db, monkeypatch):
    """The drop stopped part-way: the page presses อ่านใหม่ for what is stored; the rest comes later as an upload of its own."""
    fac = adv.month_view(MONTH, TODAY, owner=False)["forms"]["fac"]
    monkeypatch.setattr(adv, "_pages_of", lambda name, raw: [raw])
    adv.add_scan(fac["id"], [("a.jpg", b"a"), ("b.jpg", b"b")], "เมย์", start_thread=False, hold=True)
    assert adv.reread(fac["id"], "เมย์", start_thread=False) == {"read": {"state": "reading"}, "pages": 2}
    monkeypatch.setattr(adv, "read_twice", lambda data, mime: (_ for _ in ()).throw(RuntimeError("พัง")) if data == b"b" else {"rows": [], "second": []})
    adv.run_read(fac["id"], [1, 2], TODAY)
    assert adv.sheet_view(fac["id"], TODAY, owner=False)["read"]["retry"] == [2]
    # the rest of the drop: its own page, and of the stored part only the page no read got through
    assert adv.add_scan(fac["id"], [("c.jpg", b"c")], "เมย์", start_thread=False) == {"read": {"state": "reading"}, "pages": 2}
    assert fac_sheet(db)["read"]["todo"] == 2 and not any("held" in s for s in fac_sheet(db)["scans"])
    with pytest.raises(adv.AdvanceError, match="กำลังอ่าน"):
        adv.add_scan(fac["id"], [("a.jpg", b"a")], "เมย์", start_thread=False)


def test_a_stored_part_is_refused_when_the_sheet_changed_meanwhile_and_a_file_sent_again_keeps_its_place(db, monkeypatch):
    fac = adv.month_view(MONTH, TODAY, owner=False)["forms"]["fac"]
    monkeypatch.setattr(adv, "_pages_of", lambda name, raw: [raw])
    adv.add_scan(fac["id"], [("a.jpg", b"a"), ("b.jpg", b"b")], "เมย์", start_thread=False, hold=True)
    # the same part sent again (its answer was lost): each file in its own place, not beside itself
    adv.add_scan(fac["id"], [("a2.jpg", b"a"), ("b2.jpg", b"b")], "เมย์", start_thread=False, hold=True)
    assert [s["name"] for s in fac_sheet(db)["scans"]] == ["a2.jpg", "b2.jpg"]
    stale = {**fac_sheet(db), "updated_at": "2026-12-07T00:00:00+00:00"}      # loaded before something else changed the sheet
    real = adv._sheet
    calls = []
    monkeypatch.setattr(adv, "_sheet", lambda sid: calls.append(sid) or (dict(stale) if len(calls) == 1 else real(sid)))
    with pytest.raises(adv.AdvanceError, match="ใบนี้เพิ่งเปลี่ยน"):
        adv.add_scan(fac["id"], [("c.jpg", b"c")], "เมย์", start_thread=False, hold=True)
    assert [s["name"] for s in fac_sheet(db)["scans"]] == ["a2.jpg", "b2.jpg"]
    # a file of the stored part sent again with the last part: read once, in its place
    monkeypatch.setattr(adv, "_sheet", real)
    assert adv.add_scan(fac["id"], [("b3.jpg", b"b"), ("d.jpg", b"d")], "เมย์", start_thread=False)["pages"] == 3
    assert [s["name"] for s in fac_sheet(db)["scans"]] == ["a2.jpg", "b3.jpg", "d.jpg"]


def test_her_hand_edit_stays_hers_through_every_later_read(db, monkeypatch):
    """Typed by hand after the first read began: the first read keeps it, and so does the next -- the read writes only read_text and
    unsure on her row, never its amount, source, updated_by or updated_at."""
    fac = adv.month_view(MONTH, TODAY, owner=False)["forms"]["fac"]
    jarun = next(r for r in fac["rows"] if r["code"] == "SB-FR001")
    monkeypatch.setattr(adv, "_pages_of", lambda name, raw: [raw])
    adv.add_scan(fac["id"], [("a.jpg", b"page-a")], "เมย์", start_thread=False)
    fac_sheet(db)["read"]["first_at"] = "2026-12-07T00:00:00+00:00"          # the first read began before her edit
    adv.update_row(jarun["id"], {"amount": 2000}, "เมย์", TODAY, owner=False)
    mine = dict(next(r for r in db.t["advance_rows"] if r["id"] == jarun["id"]))
    pages = {b"page-a": [line("SB-FR001", "", "3000")], b"page-b": [line("SB-FR001", "", "5000"), line("SB-FR020", "", "")]}
    monkeypatch.setattr(adv, "read_twice", lambda data, mime: {"rows": pages[data], "second": pages[data]})
    adv.run_read(fac["id"], [1], TODAY)
    row = next(r for r in db.t["advance_rows"] if r["id"] == jarun["id"])
    assert (float(row["amount"]), row["source"], row["updated_by"], row["updated_at"]) == (2000, "manual", "เมย์", mine["updated_at"])
    assert (row["read_text"], row["unsure"]) == ("3000", True)               # the paper says otherwise: to check
    adv.add_scan(fac["id"], [("b.jpg", b"page-b")], "เมย์", start_thread=False)
    adv.run_read(fac["id"], [2], TODAY)
    row = next(r for r in db.t["advance_rows"] if r["id"] == jarun["id"])
    assert (float(row["amount"]), row["source"], row["updated_by"], row["updated_at"]) == (2000, "manual", "เมย์", mine["updated_at"])
    assert (row["read_text"], row["unsure"]) == ("5000", True)
    tangmo = next(r for r in db.t["advance_rows"] if r["code"] == "SB-FR020")
    assert tangmo["source"] == "scan" and tangmo["updated_by"] == "อ่านจากสแกน"                    # the read's own row: stamped


def test_reads_that_disagree_keep_the_amount_one_of_them_saw_and_block_confirm(db, monkeypatch):
    fac = adv.month_view(MONTH, TODAY, owner=False)["forms"]["fac"]
    monkeypatch.setattr(adv, "_pages_of", lambda name, raw: [b"img"])
    adv.add_scan(fac["id"], [("a.jpg", b"a")], "เมย์", start_thread=False)
    monkeypatch.setattr(adv, "read_twice", lambda data, mime: {"rows": [line("SB-FR001", "", ""), line("SB-FR007", "", "")],
                                                               "second": [line("SB-FR001", "", "3,000"), line("SB-FR007", "", "")]})
    adv.run_read(fac["id"], [1], TODAY)
    by = {r["code"]: r for r in adv.sheet_view(fac["id"], TODAY, owner=False)["rows"]}
    assert (by["SB-FR001"]["amount"], by["SB-FR001"]["read_text"], by["SB-FR001"]["unsure"]) == (3000, "3,000", True)
    assert (by["SB-FR007"]["amount"], by["SB-FR007"]["unsure"]) == (None, False)          # both blank: agreed
    # one read saw an amount the other did not: never confirmable as "not drawn" until she has looked
    monkeypatch.setattr(adv, "read_twice", lambda data, mime: {"rows": [line("SB-FR001", "", "")], "second": []})
    adv.add_scan(fac["id"], [("b.jpg", b"b")], "เมย์", start_thread=False)
    adv.run_read(fac["id"], [2], TODAY)
    row = next(r for r in adv.sheet_view(fac["id"], TODAY, owner=False)["rows"] if r["code"] == "SB-FR001")
    assert (row["amount"], row["unsure"]) == (None, True)
    with pytest.raises(adv.AdvanceError, match="อ่านไม่ชัด"):
        adv.confirm(fac["id"], "เมย์", TODAY, owner=False)
    adv.update_row(row["id"], {"unsure": False}, "เมย์", TODAY, owner=False)                 # ถูกแล้ว: not drawn
    assert adv.confirm(fac["id"], "เมย์", TODAY, owner=False)["status"] == "confirmed"


def test_a_person_whose_form_changed_is_gone_from_the_old_sheet(db):
    drv = adv.month_view(MONTH, TODAY, owner=False)["forms"]["drv"]
    tawai = drv["rows"][0]
    assert (tawai["code"], tawai["amount"], tawai["gone"]) == ("SB-PD001", 3000, False)
    db.t["employee_pay_rules"] = [{"employee_id": "id-SB-PD001", "pay_group": "DAY"}]        # now on the workers' form
    adv.forget()
    got = adv.month_view(MONTH, TODAY, owner=True)["forms"]
    old = next(r for r in got["drv"]["rows"] if r["code"] == "SB-PD001")
    assert old["gone"] and not old["eligible"] and old["reason"] == adv.GONE and old["amount"] == 3000       # kept, never silently
    assert next(r for r in got["fac"]["rows"] if r["code"] == "SB-PD001")["eligible"]                       # his row on his own form


def test_a_foh_sheet_with_an_amount_for_someone_now_on_the_other_form_cannot_be_confirmed(db):
    fac = adv.month_view(MONTH, TODAY, owner=False)["forms"]["fac"]
    jaroon = next(r for r in fac["rows"] if r["code"] == "SB-FR001")
    adv.update_row(jaroon["id"], {"amount": 3000}, "เมย์", TODAY, owner=False)
    db.t["employee_pay_rules"] = [{"employee_id": "id-SB-PD001", "pay_group": "DRV-D"},
                                  {"employee_id": "id-SB-FR001", "pay_group": "DRV-D"}]       # now a driver
    adv.forget()
    got = adv.month_view(MONTH, TODAY, owner=True)["forms"]
    old = next(r for r in got["fac"]["rows"] if r["code"] == "SB-FR001")
    assert old["gone"] and not old["eligible"] and old["reason"] == adv.GONE and old["amount"] == 3000       # kept, never silently
    assert next(r for r in got["drv"]["rows"] if r["code"] == "SB-FR001")["eligible"]                       # his row on his own form
    adv.update_row(old["id"], {"allowed": True}, "เจ้าของ", TODAY, owner=True)
    with pytest.raises(adv.AdvanceError, match="ไม่อยู่ในรายชื่อของใบนี้"):                     # allowed or not: not paid twice
        adv.confirm(fac["id"], "เมย์", TODAY, owner=False)
    adv.update_row(old["id"], {"amount": None}, "เมย์", TODAY, owner=False)
    assert adv.confirm(fac["id"], "เมย์", TODAY, owner=False)["status"] == "confirmed"


def test_confirm_and_reopen_forget_the_pay_pages_answers(db, monkeypatch):
    from app import payroll
    forgot = []
    monkeypatch.setattr(payroll, "forget", lambda: forgot.append(1))
    got = adv.month_view(MONTH, TODAY, owner=False)["forms"]
    adv.confirm(got["fac"]["id"], "เมย์", TODAY, owner=False)
    assert forgot == [1]
    adv.reopen(got["fac"]["id"], TODAY, owner=True)
    assert forgot == [1, 1]
    with pytest.raises(adv.AdvanceError):
        adv.confirm(got["fac"]["id"] + 999, "เมย์", TODAY, owner=False)
    with pytest.raises(adv.AdvanceError):
        adv.confirm(got["drv"]["id"], "เมย์", TODAY, owner=False)                    # refused: nothing changed, nothing forgotten
    assert forgot == [1, 1]


def test_a_change_that_lands_after_the_sheet_was_confirmed_is_put_back(db, monkeypatch):
    drv = adv.month_view(MONTH, TODAY, owner=False)["forms"]["drv"]
    tawai = drv["rows"][0]
    real = db.update

    def update(table, match, values):
        out = real(table, match, values)
        if table == "advance_rows" and values.get("amount") == 8000:         # confirm got in between: it read the rows a moment before
            real("advance_sheets", {"id": f"eq.{drv['id']}"}, {"status": "confirmed"})
        return out
    monkeypatch.setattr(db, "update", update)
    with pytest.raises(adv.AdvanceError, match="ยืนยันแล้ว"):
        adv.update_row(tawai["id"], {"amount": 8000}, "เมย์", TODAY, owner=False)
    row = next(r for r in db.t["advance_rows"] if r["id"] == tawai["id"])
    assert (row["amount"], row["source"], row["updated_by"]) == (3000, "auto", "ระบบ")


def test_a_file_that_is_not_a_picture_or_pdf_is_refused():
    with pytest.raises(adv.AdvanceError, match="รับเฉพาะรูป"):
        adv._pages_of("list.xlsx", b"PK..")
    with pytest.raises(adv.AdvanceError, match="รับเฉพาะรูป"):
        adv._pages_of("photo.jpg", b"not a picture at all")


def test_a_picture_is_known_by_its_bytes_not_its_name(monkeypatch):
    from io import BytesIO

    from PIL import Image
    buf = BytesIO()
    Image.new("RGB", (3000, 1000), "white").save(buf, "PNG")
    for name in ("IMG_0001", "scan.dat", "photo.JPG"):                       # no extension, an odd one: it opens, it is taken
        [jpg] = adv._pages_of(name, buf.getvalue())
        im = Image.open(BytesIO(jpg))
        assert im.format == "JPEG" and max(im.size) == 2000
    from app import cash_fuel
    monkeypatch.setattr(cash_fuel, "pdf_pages", lambda raw: [b"p1", b"p2"])
    assert adv._pages_of("scan", b"%PDF-1.7 ...") == [b"p1", b"p2"]          # a PDF by its bytes, whatever its name


def test_form_file_has_no_wage_and_a_thai_name(db, monkeypatch):
    seen = {}
    fake = types.ModuleType("app.advances_xlsx")
    fake.to_xlsx = lambda sheet, filled: (seen.update(sheet=sheet, filled=filled), b"xlsx")[1]
    monkeypatch.setitem(sys.modules, "app.advances_xlsx", fake)
    import app
    monkeypatch.setattr(app, "advances_xlsx", fake, raising=False)
    fac = adv.month_view(MONTH, TODAY, owner=True)["forms"]["fac"]
    data, name = adv.form_file(fac["id"], True, TODAY)
    assert data == b"xlsx" and name == "เบิกกลางเดือน ช่าง ออฟฟิศ ฝ่ายผลิต ธันวาคม 2569.xlsx" and seen["filled"] is True
    assert seen["sheet"]["title"] == "รายการเบิกกลางเดือน : ช่าง / ออฟฟิศ / ฝ่ายผลิต" and seen["sheet"]["label"] == "ธันวาคม 2569"
    assert not any("earned" in r for r in seen["sheet"]["rows"])


def test_without_schema_v112_the_page_says_what_to_run(monkeypatch):
    d = FakeDB({"employees": [], "employee_pay_rules": [], "employee_pay_months": []}, missing=("advance_sheets", "advance_rows", "pay_closing_lines"))
    monkeypatch.setattr(adv, "_sb", lambda: d)
    monkeypatch.setattr(adv, "_earned_all", lambda *a, **k: {})
    adv.forget()
    with pytest.raises(adv.AdvanceNotReady, match="schema_v112.sql"):
        adv.month_view(MONTH, TODAY, owner=False)
    assert adv.confirmed_amounts(MONTH, "สระบุรี", "drv") is None
    adv.forget()


# --------------------------------------------------------------------------------------------- the menu and the endpoints
def test_the_menu():
    from app import users
    m = users.MENUS["advances"]
    assert (m["label"], m["group"], m["nav"], m["hash"], m["api"]) == ("เบิกกลางเดือน", "พนักงาน", ["navAdvances"], "#advances", ["/api/advances"])
    assert users.allowed(["advances"], "/api/advances/3/scan") and not users.allowed(["payroll"], "/api/advances")


def test_endpoints_owner_flag_and_owner_only_reopen(monkeypatch):
    from fastapi.testclient import TestClient

    from app import main
    from app.config import settings
    object.__setattr__(settings, "app_token", "owner-code")
    object.__setattr__(settings, "supabase_url", "http://x")
    object.__setattr__(settings, "supabase_service_key", "k")
    seen = {}
    monkeypatch.setattr(adv, "month_view", lambda month, today, owner: seen.update(owner=owner, month=month) or {"ok": True})
    monkeypatch.setattr(adv, "update_row", lambda *a: (_ for _ in ()).throw(adv.AdvanceError("ยังเบิกไม่ได้: x")))
    monkeypatch.setattr(main.users, "session_user", lambda tok: {"name": "เมย์", "role": "staff", "menus": ["advances"]} if tok == "u_clerk" else None)
    c = TestClient(main.app)
    assert c.get("/api/advances?month=2026-12", headers={"X-App-Token": "owner-code"}).json() == {"ok": True} and seen["owner"] is True
    assert c.get("/api/advances", headers={"X-App-Token": "u_clerk"}).status_code == 200 and seen["owner"] is False
    r = c.patch("/api/advances/rows/1", json={"amount": 3000}, headers={"X-App-Token": "u_clerk"})
    assert r.status_code == 400 and r.json()["detail"] == "ยังเบิกไม่ได้: x"
    assert c.post("/api/advances/1/reopen", headers={"X-App-Token": "u_clerk"}).status_code == 403
    assert c.get("/api/advances", headers={"X-App-Token": "wrong"}).status_code == 403


# --------------------------------------------------------------------------------------------- แก่งคอย's sheet (owner, 8 Dec 2026)
def kk(code, name=None, **kw):
    return emp(code, name, branch="แก่งคอย", **kw)


KK_EMPLOYEES = [kk("SB-KK001", "สายัณต์", position="ผลิต"),                       # no start date, on HQ's แก่งคอย sheet of 10/2026: may draw
                kk("SB-KK002", "สอง", position="ล้างกระสอบ"),                     # no start date, no pay record anywhere: not yet
                kk("SB-KK003", "สาม", position="ผลิต", start_date="2026-11-30"),  # started inside the pay month: not yet
                kk("SB-KK004", "สี่", position="พนักงานขับรถสาย", start_date="2019-05-01"),
                kk("SB-KK005", "ห้า", status="resigned", end_date="2026-12-10"),  # leaving inside it: listed, not ticked (before the 15th)
                kk("SB-KK006", "หก", status="resigned", end_date="2026-11-20")]   # gone before it: not listed
KK_PAY = [{"id": 11, "employee_id": None, "code": "SB-KK001", "month": "2026-10", "grp": "kk"},     # HQ's kk sheet, matched by code
          {"id": 12, "employee_id": "id-SB-KK005", "code": "SB-KK005", "month": "2026-10", "grp": "kk"}]


def test_kaeng_khoi_people_are_all_on_the_kk_list_by_the_same_rule():
    rules = {"id-SB-KK004": {"pay_group": "KK-DRV"}}
    got = adv.roster(EMPLOYEES[:-1] + KK_EMPLOYEES, rules, MONTH, adv.paid_months(KK_PAY, [], KK_EMPLOYEES))
    assert [p["code"] for p in got["kk"]] == ["SB-KK001", "SB-KK002", "SB-KK003", "SB-KK004", "SB-KK005"]
    by = {p["code"]: p for p in got["kk"]}
    assert by["SB-KK001"]["eligible"] and by["SB-KK001"]["reason"] is None                  # no start date: HQ's kk sheet says he was paid
    assert (by["SB-KK002"]["eligible"], by["SB-KK002"]["reason"]) == (False, adv.NO_START)
    assert (by["SB-KK003"]["eligible"], by["SB-KK003"]["reason"]) == (False, "ยังไม่ได้รับเงินเดือนครั้งแรก · เริ่ม 30/11/2026")
    assert by["SB-KK004"]["eligible"] and by["SB-KK005"]["leaving"] == date(2026, 12, 10)
    # สระบุรี's lists as before: nobody of แก่งคอย on them
    assert [p["code"] for p in got["drv"]] == ["SB-PD001", "SB-PD052", "SB-PD053"]
    assert [p["code"] for p in got["fac"]] == ["SB-FR001", "SB-FR007", "SB-FR020", "SB-FR028"]
    assert adv.listed(kk("A"), START, END) is False and adv.listed(kk("A"), START, END, (adv.BRANCH, adv.KK))
    assert adv.FORM_BRANCH["kk"] == "แก่งคอย" and "kk" in adv.AS_IS


def test_kk_new_eligible_people_start_ticked_at_3000():
    people = adv.roster(KK_EMPLOYEES, {}, MONTH, adv.paid_months(KK_PAY, [], KK_EMPLOYEES))["kk"]
    add, drop, change = adv.sync_plan([], people, "kk", MONTH)
    got = {r["code"]: (r["amount"], r["source"]) for r in add}
    assert got == {"SB-KK001": (3000, "auto"), "SB-KK002": (None, "manual"), "SB-KK003": (None, "manual"),
                   "SB-KK004": (3000, "auto"), "SB-KK005": (None, "manual")}                   # SB-KK005 leaves on 10/12, before the advance day
    assert drop == [] and change == []


@pytest.fixture
def kkdb(db):
    db.t["employees"] = EMPLOYEES + KK_EMPLOYEES
    db.t["employee_pay_months"] += KK_PAY
    adv.forget()
    return db


def test_the_kk_sheet_is_made_ticked_never_confirmed_and_counts_as_it_stands(kkdb, monkeypatch):
    got = adv.month_view(MONTH, TODAY, owner=False)
    sheet = got["forms"]["kk"]
    assert (sheet["title"], sheet["status"], sheet["as_is"], sheet["warn_note"]) == ("รายการเบิกกลางเดือน : แก่งคอย", "draft", True, None)
    by = {r["code"]: r for r in sheet["rows"]}
    assert [(c, by[c]["amount"], by[c]["source"], by[c]["eligible"]) for c in by] == [
        ("SB-KK001", 3000, "auto", True), ("SB-KK002", None, "manual", False), ("SB-KK003", None, "manual", False),
        ("SB-KK004", 3000, "auto", True), ("SB-KK005", None, "manual", True)]
    assert by["SB-KK002"]["reason"] == adv.NO_START and (sheet["count"], sheet["total"]) == (2, 6000)
    with pytest.raises(adv.AdvanceError, match="ใบแก่งคอยไม่ต้องยืนยัน"):
        adv.confirm(sheet["id"], "เจ้าของ", TODAY, owner=True)
    # she unticks someone who did not draw, and gives another more; an ineligible one only with the owner's allowed
    adv.update_row(by["SB-KK004"]["id"], {"amount": None}, "เมย์", TODAY, owner=False)
    adv.update_row(by["SB-KK005"]["id"], {"amount": 2000}, "เมย์", TODAY, owner=False)
    with pytest.raises(adv.AdvanceError, match="ยังเบิกไม่ได้"):
        adv.update_row(by["SB-KK002"]["id"], {"amount": 3000}, "เมย์", TODAY, owner=False)
    with pytest.raises(adv.AdvanceDenied):
        adv.update_row(by["SB-KK002"]["id"], {"allowed": True}, "เมย์", TODAY, owner=False)
    adv.update_row(by["SB-KK002"]["id"], {"allowed": True, "amount": 1000}, "เจ้าของ", TODAY, owner=True)
    assert pay_sheets(kkdb, monkeypatch)["kk"] == {"id-SB-KK001": 3000, "id-SB-KK002": 1000, "id-SB-KK003": None, "id-SB-KK004": None,
                                                   "id-SB-KK005": 2000}
    # สระบุรี's sheets as before
    assert [r["code"] for r in got["forms"]["drv"]["rows"]] == ["SB-PD001", "SB-PD052", "SB-PD053"]
    assert [r["code"] for r in got["forms"]["fac"]["rows"]] == ["SB-FR001", "SB-FR007", "SB-FR020", "SB-FR028"]


def test_the_kk_paper_prints_with_its_ticks(kkdb, monkeypatch):
    from app import advances_xlsx as real
    seen = {}
    fake = types.ModuleType("app.advances_xlsx")
    fake.to_xlsx = lambda sheet, filled: (seen.update(sheet=sheet, filled=filled), b"xlsx")[1]
    monkeypatch.setitem(sys.modules, "app.advances_xlsx", fake)
    import app
    monkeypatch.setattr(app, "advances_xlsx", fake, raising=False)
    sheet = adv.month_view(MONTH, TODAY, owner=True)["forms"]["kk"]
    data, name = adv.form_file(sheet["id"], False, TODAY)
    assert name == "เบิกกลางเดือน แก่งคอย ธันวาคม 2569.xlsx" and seen["sheet"]["form"] == "kk"
    rows, total = real.lines(seen["sheet"], False)                    # like the drivers': the ticks print even on the "blank" paper
    assert [r["amount"] for r in rows] == [3000, None, None, 3000, None] and total == 6000
    assert real.heading("kk") == "รายการเบิกกลางเดือน : แก่งคอย" and real.COLS["kk"] == real.COLS["drv"]


def test_before_schema_v115_the_kk_tab_says_what_to_run_and_saraburi_works(kkdb):
    plain = kkdb.insert

    def insert(table, rows, on_conflict=None, ignore_duplicates=False):
        if table == "advance_sheets" and any(r.get("form") == "kk" for r in rows):
            raise supabase.SupabaseError('insert advance_sheets failed: HTTP 400 {"code":"23514","message":"new row for relation '
                                         '\\"advance_sheets\\" violates check constraint \\"advance_sheets_form_check\\""}')
        return plain(table, rows, on_conflict, ignore_duplicates)
    kkdb.insert = insert
    got = adv.month_view(MONTH, TODAY, owner=False)
    assert got["forms"]["kk"]["missing"] == "ใบแก่งคอยยังใช้ไม่ได้ — ต้องรัน schema_v115.sql ใน Supabase ก่อน" and got["forms"]["kk"]["rows"] == []
    assert [r["amount"] for r in got["forms"]["drv"]["rows"]] == [3000, None, None]
    assert {s["form"] for s in kkdb.t["advance_sheets"]} == {"drv", "fac"}
    # any other failure is not hidden
    kkdb.insert = lambda *a, **k: (_ for _ in ()).throw(supabase.SupabaseError("insert advance_sheets failed: HTTP 503"))
    kkdb.t["advance_sheets"] = []
    adv.forget()
    with pytest.raises(supabase.SupabaseError):
        adv.month_view(MONTH, TODAY, owner=False)


def test_kaeng_khoi_gets_no_warning_from_a_guess_only_route_drivers_from_their_days(monkeypatch):
    rates = [{"id": i, "employee_id": f"id-{c}", "daily_rate": 400, "effective_from": "2020-01-01"}
             for i, c in enumerate(["SB-KK001", "SB-KK004", "SB-FR001"], start=1)]
    route = [{"id": i, "employee_id": "id-SB-KK004", "day": f"2026-12-0{d}", "money": 0, "qty": {"zong": 1}} for i, d in enumerate(range(1, 8), start=1)]
    route += [{"id": 50, "employee_id": "id-SB-PD001", "day": "2026-12-07", "money": 1000, "qty": {}}]
    db = FakeDB({"route_driver_days": route, "employee_rates": rates, "attendance_punches": [{"employee_id": "x", "punched_at": "2026-12-07T08:00:00"}]})
    monkeypatch.setattr(adv, "_sb", lambda: db)
    import app.attendance as attendance
    # even if a แก่งคอย person were in the attendance month (he is not: เวลาทำงาน is สระบุรี only), he is never judged from it
    days = [{"date": f"2026-12-0{i}", "flag": "ok", "minutes": 720} for i in range(1, 8)]
    monkeypatch.setattr(attendance, "_load_month", lambda month: {"people": [{"employee_id": "id-SB-KK001", "expected": 720, "days": days},
                                                                             {"employee_id": "id-SB-FR001", "expected": 720, "days": days}]})
    emps = KK_EMPLOYEES + [emp("SB-FR001"), emp("SB-PD001", position="พนักงานขับรถสาย")]
    paid = {e["id"]: {"2026-10"} for e in emps}
    people = [p for f in adv.FORMS for p in adv.roster(emps, {}, MONTH, paid)[f]]
    notes: dict = {}
    got = adv._earned_all(MONTH, TODAY, people, emps, {}, notes=notes)
    assert "id-SB-KK001" not in got and "id-SB-KK002" not in got                 # no fingerprint data at แก่งคอย: no figure, no warning
    assert got["id-SB-KK004"][0] == 7 * 400 and got["id-SB-KK004"][1] == date(2026, 12, 7)   # a route driver of แก่งคอย: his own days
    assert got["id-SB-FR001"][0] == 7 * 400
    assert notes["att"] == {"id-SB-FR001"} and notes["att_through"] == date(2026, 12, 7)
    # a แก่งคอย route driver with no day typed yet is judged against แก่งคอย's trucks only -- none typed: nothing to judge
    db.t["route_driver_days"] = [r for r in route if r["employee_id"] != "id-SB-KK004"]
    got = adv._earned_all(MONTH, TODAY, people, emps, {})
    assert got["id-SB-KK004"][1] is None
    assert adv.warning(got["id-SB-KK004"][0], None, TODAY, START, date(2026, 12, 15), opens=START) == (None, None)


# --------------------------------------------------------------------------------------------- the warnings wait for the scans (owner, 8 Dec 2026)
def test_the_7_day_rule():
    first, pay = START, date(2026, 12, 15)
    assert not adv.covers(None, START) and not adv.covers(date(2026, 11, 25), START)
    assert not adv.covers(date(2026, 12, 1), START) and adv.covers(date(2026, 12, 2), START)      # 26/11 .. 02/12 = 7 days
    assert adv.warning(0, date(2026, 11, 26), TODAY, first, pay, opens=START) == (None, None)      # one (empty) day: no projection
    assert adv.warning(500, date(2026, 12, 1), TODAY, first, pay, opens=START) == (None, None)     # 6 days: still noise
    assert adv.warning(500, date(2026, 12, 2), TODAY, first, pay, opens=START)[0] is True          # 7 days: judged
    assert adv.warning(2000, date(2026, 12, 2), TODAY, first, pay, opens=START) == (False, None)
    # someone who started late is judged on his own days once the month's data covers 7 days
    late = date(2026, 12, 10)
    assert adv.warning(1200, date(2026, 12, 12), date(2026, 12, 12), late, pay, opens=START)[0] is True
    assert adv.held_note(None, START) == adv.NO_SCANS and adv.held_note(date(2026, 11, 25), START) == adv.NO_SCANS
    assert adv.held_note(date(2026, 11, 30), START) == "สแกนลายนิ้วมือมีถึง 30/11/2026 — คำเตือนค่าแรงจะขึ้นเมื่ออัปโหลดสแกนถึงอย่างน้อย 7 วันของงวด"
    assert adv.held_note(date(2026, 12, 2), START) is None


def scan_db(monkeypatch, punches, route=()):
    """The page over a little database: สระบุรี's people of EMPLOYEES at 300 a day, the attendance month as _load_month gives it -- with
    the 26th made a day of the month by a night shift's scan late on the 25th (the real file of 25/11/2026), as the builder does."""
    d = FakeDB({"employees": EMPLOYEES, "employee_pay_rules": [{"employee_id": "id-SB-PD001", "pay_group": "DRV-D"}],
                "employee_pay_months": [{"id": 1, "employee_id": "id-SB-FR001", "code": "SB-FR001", "month": "2026-10"},
                                        {"id": 2, "employee_id": "id-SB-FR020", "code": "SB-FR020", "month": "2026-10"}],
                "pay_closing_lines": [], "advance_sheets": [], "advance_rows": [], "route_driver_days": list(route),
                "employee_rates": [{"id": i, "employee_id": e["id"], "daily_rate": 300, "effective_from": "2020-01-01"} for i, e in enumerate(EMPLOYEES, 1)],
                "attendance_punches": [{"employee_id": "id-SB-FR001", "punched_at": p} for p in punches]})
    monkeypatch.setattr(adv, "_sb", lambda: d)
    import app.attendance as attendance
    last = max([adv._d(p) for p in punches] + [date(2026, 11, 26)])
    upto = [START + timedelta(days=i) for i in range((last - START).days + 1)]
    month = {"people": [{"employee_id": "id-SB-FR001", "expected": 720, "days": [{"date": x.isoformat(), "flag": "single", "minutes": 0} for x in upto[:1]]
                         + [{"date": x.isoformat(), "flag": "ok", "minutes": 720} for x in upto[1:]]}]}
    monkeypatch.setattr(attendance, "_load_month", lambda m: month)
    adv.forget()
    return d


def test_no_scan_of_the_month_yet_means_no_warning_for_anyone(monkeypatch):
    # owner, 8 Dec 2026 "why are there warnings still": the last scan was 25/11 23:59; the month looked one day in (the 26th of the night
    # shift), so every row was projected from that one day -- "คาดว่าค่าแรงถึงวันที่ 15/12/2026 ไม่ถึง 3,000 (จากข้อมูลถึง 26/11/2026)"
    scan_db(monkeypatch, ["2026-11-25T23:59:00"])
    got = adv.month_view(MONTH, date(2026, 12, 8), owner=True)
    rows = [r for f in ("drv", "fac") for r in got["forms"][f]["rows"]]
    assert not any(r["warn"] for r in rows) and not any(r["warn_text"] for r in rows)
    assert got["forms"]["fac"]["warn_note"] == got["forms"]["drv"]["warn_note"] == adv.NO_SCANS          # หน้าโรง drivers are judged by scans too
    assert got["forms"]["kk"]["warn_note"] is None
    adv.forget()


def test_the_warnings_come_once_the_scans_cover_7_days(monkeypatch):
    # 26/11 .. 30/11 in: 5 days -- still held, said with how far they go
    scan_db(monkeypatch, ["2026-11-25T23:59:00", "2026-11-30T17:00:00"])
    got = adv.month_view(MONTH, date(2026, 12, 8), owner=True)
    assert not any(r["warn"] for f in got["forms"].values() for r in f["rows"])
    assert got["forms"]["fac"]["warn_note"] == "สแกนลายนิ้วมือมีถึง 30/11/2026 — คำเตือนค่าแรงจะขึ้นเมื่ออัปโหลดสแกนถึงอย่างน้อย 7 วันของงวด"
    # to 03/12: 8 days -- judged. จรูญ came (8 days x 300 = 2,400 -- the 26th's single scan waits for a decision: he came -- 6,000 by
    # the 15th), แตงโม never came (0), no line any more
    scan_db(monkeypatch, ["2026-12-03T17:00:00"])
    got = adv.month_view(MONTH, date(2026, 12, 8), owner=True)
    by = {r["code"]: r for r in got["forms"]["fac"]["rows"]}
    assert by["SB-FR001"]["warn"] is False and by["SB-FR001"]["earned"] == 2400
    assert by["SB-FR020"]["warn"] is True and by["SB-FR020"]["warn_text"] == "คาดว่าค่าแรงถึงวันที่ 15/12/2026 ไม่ถึง 3,000 (จากข้อมูลถึง 03/12/2026)"
    assert by["SB-FR007"]["warn"] is None                                                               # HQ-paid: never worked out
    assert got["forms"]["fac"]["warn_note"] is None
    adv.forget()


def test_a_route_driver_is_not_judged_on_fewer_than_7_of_his_days(monkeypatch):
    # ทวาย's days typed to 28/11 only (3 days, nothing sold): no warning yet -- typed to 02/12 (7 days, still nothing sold): judged now,
    # 7 x 300 = 2,100, on pace for 6,000 by the 15th: no warning. At 100 a day the same 7 days are on pace for 2,000: warned
    few = [{"id": i, "employee_id": "id-SB-PD001", "day": f"2026-11-{d}", "money": 0, "qty": {}} for i, d in enumerate((26, 27, 28), start=1)]
    scan_db(monkeypatch, ["2026-12-05T17:00:00"], route=few)
    got = adv.month_view(MONTH, date(2026, 12, 8), owner=True)
    assert got["forms"]["drv"]["rows"][0]["code"] == "SB-PD001" and got["forms"]["drv"]["rows"][0]["warn"] is None
    more = few + [{"id": 9 + i, "employee_id": "id-SB-PD001", "day": d, "money": 0, "qty": {}} for i, d in
                  enumerate(("2026-11-29", "2026-11-30", "2026-12-01", "2026-12-02"))]
    d = scan_db(monkeypatch, ["2026-12-05T17:00:00"], route=more)
    got = adv.month_view(MONTH, date(2026, 12, 8), owner=True)
    assert got["forms"]["drv"]["rows"][0]["warn"] is False                     # judged, 7 days x 300 = 2,100: 6,000 by the 15th
    for r in d.t["employee_rates"]:
        if r["employee_id"] == "id-SB-PD001":
            r["daily_rate"] = 100
    adv.forget()
    row = adv.month_view(MONTH, date(2026, 12, 8), owner=True)["forms"]["drv"]["rows"][0]
    assert row["warn"] is True and row["warn_text"] == "คาดว่าค่าแรงถึงวันที่ 15/12/2026 ไม่ถึง 3,000 (จากข้อมูลถึง 02/12/2026)"
    adv.forget()


def test_someone_leaving_in_the_first_days_of_the_month_is_still_judged():
    # his last day is 30/11 (5 days in); the 7 days are counted on how far the data goes, not on his own cut-off day -- before, he was
    # never judged however far the scans went. His days are in to his last one: judged on what he has, not carried on to the 15th
    first, pay, out = START, date(2026, 12, 15), date(2026, 11, 30)
    assert adv.warning(0.0, date(2026, 12, 7), out, first, pay, opens=START, ends=out) == (
        True, "ค่าแรงถึงวันที่ 30/11/2026 (วันสุดท้าย) ไม่ถึง 3,000")                                    # came 0 days
    assert adv.warning(3000, date(2026, 12, 7), out, first, pay, opens=START, ends=out) == (False, None)
    assert adv.warning(1500, date(2026, 12, 7), out, first, pay, opens=START, ends=out)[0] is True        # not 1,500 x 20/5 = 6,000
    assert adv.warning(0.0, date(2026, 12, 1), out, first, pay, opens=START, ends=out) == (None, None)  # the scans: 6 days, still held
    # a route driver whose own days stop at his last day (28/11): judged once his branch's trucks are typed 7 days in
    route_out = date(2026, 11, 28)
    assert adv.warning(900, route_out, route_out, first, pay, opens=START, ends=route_out) == (None, None)
    assert adv.warning(900, route_out, route_out, first, pay, opens=START, ends=route_out, reach=date(2026, 12, 4)) == (
        True, "ค่าแรงถึงวันที่ 28/11/2026 (วันสุดท้าย) ไม่ถึง 3,000")
    # leaving on 10/12, scans in to 05/12 (10 days, 1,500): his pace is carried to his last day (15 days: 2,250), not to the 15th (3,000)
    assert adv.warning(1500, date(2026, 12, 5), date(2026, 12, 8), first, pay, opens=START, ends=date(2026, 12, 10)) == (
        True, "คาดว่าค่าแรงถึงวันที่ 15/12/2026 ไม่ถึง 3,000 (จากข้อมูลถึง 05/12/2026)")
    assert adv.warning(1500, date(2026, 12, 5), date(2026, 12, 8), first, pay, opens=START) == (False, None)
    # a last day after the advance day changes nothing
    assert adv.warning(500, date(2026, 12, 2), TODAY, first, pay, opens=START, ends=date(2026, 12, 20))[0] is True


def test_a_leaver_of_the_first_days_warns_on_the_page(monkeypatch):
    # the reviewed case: แตงโม leaves 30/11 and came 0 days, the scans are in to 07/12, today 08/12
    d = scan_db(monkeypatch, ["2026-12-07T17:00:00"])
    d.t["employees"] = [{**e, "end_date": "2026-11-30"} if e["code"] == "SB-FR020" else e for e in d.t["employees"]]
    adv.forget()
    got = adv.month_view(MONTH, date(2026, 12, 8), owner=True)
    row = next(r for r in got["forms"]["fac"]["rows"] if r["code"] == "SB-FR020")
    assert row["leaving_text"] == "ลาออก 30/11/2026"
    assert row["warn"] is True and row["warn_text"] == "ค่าแรงถึงวันที่ 30/11/2026 (วันสุดท้าย) ไม่ถึง 3,000"
    adv.forget()


def test_only_the_owner_says_an_advance_off_the_paper_was_really_paid(db, monkeypatch):
    """Owner, 29 Dec 2026 (SB-PD053): ได้รับจริง on the pay page. It changes no figure, so a confirmed sheet takes it too."""
    fac = adv.month_view(MONTH, TODAY, owner=False)["forms"]["fac"]
    row = next(r for r in fac["rows"] if r["code"] == "SB-FR001")
    adv.update_row(row["id"], {"amount": 1500}, "เมย์", TODAY, owner=False)
    word = {"paper_ok": {"amount": 1500, "paper": 0}}
    with pytest.raises(adv.AdvanceDenied):
        adv.update_row(row["id"], word, "เมย์", TODAY, owner=False)
    for bad in ({"amount": 3000, "paper": 0}, {"amount": 1500}, "x", {"amount": 1500, "paper": -1}, {"amount": True, "paper": 0}):
        with pytest.raises(adv.AdvanceError):
            adv.update_row(row["id"], {"paper_ok": bad}, "เจ้าของ", TODAY, owner=True)
    adv.confirm(fac["id"], "เมย์", TODAY, owner=False)
    adv.update_row(row["id"], word, "เจ้าของ", TODAY, owner=True)
    saved = next(r for r in db.t["advance_rows"] if r["id"] == row["id"])
    assert saved["paper_ok"] == {"amount": 1500, "paper": 0, "by": "เจ้าของ", "on": TODAY.isoformat()} and saved["amount"] == 1500
    adv.update_row(row["id"], {"paper_ok": None}, "เจ้าของ", TODAY, owner=True)
    assert next(r for r in db.t["advance_rows"] if r["id"] == row["id"])["paper_ok"] is None
    with pytest.raises(adv.AdvanceError, match="ยืนยันแล้ว"):
        adv.update_row(row["id"], {**word, "note": "x"}, "เจ้าของ", TODAY, owner=True)


def test_the_owners_tick_on_a_typed_amount_settles_the_paper_too(db, monkeypatch):
    """Owner, 29 Dec 2026: "why dont you have it so that when I tick เจ้าของอนุญาตให้เบิก you clear it for me"."""
    from app import payroll
    asked, paper = [], {"v": 0.0}

    def says(month, pid):
        asked.append((month, pid))
        if paper["v"] == "down":
            raise supabase.SupabaseError("HTTP 500")
        return paper["v"]
    monkeypatch.setattr(payroll, "paper_says", says)
    rows = {r["code"]: r for r in adv.month_view(MONTH, TODAY, owner=False)["forms"]["drv"]["rows"]}
    rid = rows["SB-PD053"]["id"]
    saved = lambda i=rid: next(r for r in db.t["advance_rows"] if r["id"] == i)                              # noqa: E731
    word = {"amount": 1500.0, "paper": 0.0, "by": "เจ้าของ", "on": TODAY.isoformat()}
    adv.update_row(rid, {"allowed": True}, "เจ้าของ", TODAY, owner=True)                       # no amount yet: nothing to say
    adv.update_row(rid, {"amount": 1500}, "เมย์", TODAY, owner=False)                          # she types it: not his word
    assert asked == [] and saved().get("paper_ok") is None
    adv.update_row(rid, {"allowed": True}, "เจ้าของ", TODAY, owner=True)                       # his tick on the amount
    assert saved()["paper_ok"] == word and asked == [(MONTH, "id-SB-PD053")]
    adv.update_row(rid, {"allowed": False, "amount": None}, "เจ้าของ", TODAY, owner=True)      # taken back: so is the word
    assert saved()["paper_ok"] is None and saved()["amount"] is None
    adv.update_row(rid, {"allowed": True}, "เจ้าของ", TODAY, owner=True)
    adv.update_row(rid, {"amount": 1500}, "เจ้าของ", TODAY, owner=True)                        # or the amount he types on a ticked row
    assert saved()["paper_ok"] == word
    # the pay page: settled on these two figures, asked again when she changes the amount
    assert payroll.paper_ok_on(saved()["paper_ok"], 1500, 0) == TODAY
    adv.update_row(rid, {"amount": 2000}, "เมย์", TODAY, owner=False)
    assert payroll.paper_ok_on(saved()["paper_ok"], 2000, 0) is None
    # nothing on the paper to differ from, the same figure, a failed read: the change is saved, no word
    other = rows["SB-PD052"]["id"]
    for v in (None, 3000.0, "down"):
        paper["v"] = v
        assert adv.update_row(other, {"allowed": True, "amount": 3000}, "เจ้าของ", TODAY, owner=True)["amount"] == 3000
        assert saved(other).get("paper_ok") is None
    n = len(asked)
    adv.update_row(rows["SB-PD001"]["id"], {"amount": 8000}, "เจ้าของ", TODAY, owner=True)     # someone who may draw: ได้รับจริง is for him
    assert len(asked) == n
