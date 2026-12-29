"""คำนวณเงินเดือน, what the owner sets per person on the pay page (owner, 29 Nov 2026; schema_v98.sql): หักสะสม (how much a month, until
how much), the tick on a leaver's savings (คืนในงวดนี้ / คืนแล้ว) and the truck-only days (344) of a second-rate worker who rides with no
one driver. app/payroll.py reads them, app/payroll_rules.py writes them. Literal rows and a fake database only -- never the live one."""
from datetime import date

import pytest
from fastapi.testclient import TestClient

from app import payroll as pw
from app import payroll_rules as pr
from app import supabase, users
from tests.test_payroll import END, MONTH, N, START, TODAY, _work_file, decided, drove, emp, one, prev, rate, route_src, rule, scans_of, src
from tests.test_payroll_links import HIM, ME, FakeDb

RULES = {"to": "rules"}


def tail(code, balance, month="2026-10", refund=0):
    return {"month": month, "code": code, "employee_id": code, "refund": refund, "savings_balance": balance, "flags": []}


# --------------------------------------------------------------------------------------------- หักสะสม
def saver_src(code="S1", deductions=None, balance=None, **kw):
    """S1 on HQ's 10/2026 sheet (or, with deductions None, on no sheet: a new hire); A is on it, so the sheet itself is in."""
    rows = [prev("A", {"savings": 500})] + ([prev(code, deductions)] if deductions is not None else [])
    return src(employees=[emp("A"), emp(code)], rules=[rule("A"), rule(code, **kw)], rates=[rate("A"), rate(code)], pay_prev=rows,
               pay_tail=[tail(code, balance)] if balance is not None else [])


def savings(out, code="S1"):
    return one(out, code)["cells"]["savings"]


def test_a_new_hire_on_no_sheet_says_where_to_set_his_savings():
    c = savings(pw.build(saver_src(), MONTH, TODAY))
    assert c["state"] == "carry" and "ตั้งยอดได้ที่ แก้กติกาคิดเงินของคนนี้ (หักสะสม)" in c["note"]
    # SB-FR112's case: set 500 a month until 10,000 -- nothing saved yet, so all of it is taken, green
    c = savings(pw.build(saver_src(savings_amount=500, savings_cap=10000), MONTH, TODAY))
    assert c == {"state": "ok", "value": 500, "text": "500", "note": "ตั้งไว้ 500/เดือน จนครบ 10,000 (ยังไม่มียอดสะสมในใบ HQ: นับจาก 0)"}


def test_the_owners_amount_wins_over_hqs_sheet_until_the_cap():
    out = pw.build(saver_src(deductions={"savings": 300}, balance=3000, savings_amount=500, savings_cap=10000), MONTH, TODAY)
    assert savings(out) == {"state": "ok", "value": 500, "text": "500", "note": "ตั้งไว้ 500/เดือน จนครบ 10,000 (สะสมแล้ว 3,000 ตามใบ HQ 10/2026)"}
    # 200 short of the cap: only what makes it whole
    c = savings(pw.build(saver_src(deductions={"savings": 500}, balance=9800, savings_amount=500, savings_cap=10000), MONTH, TODAY))
    assert (c["state"], c["value"]) == ("ok", 200) and c["note"].endswith("· งวดนี้หัก 200 ให้ครบพอดี")
    # the cap reached (or passed): nothing more, never below 0
    for balance in (10000, 12000):
        c = savings(pw.build(saver_src(deductions={"savings": 500}, balance=balance, savings_amount=500, savings_cap=10000), MONTH, TODAY))
        assert (c["state"], c["value"], c["text"]) == ("ok", 0, "0") and c["note"].startswith("ครบ 10,000 แล้ว (สะสมแล้ว")
    # no cap: every month; 0 = set to take nothing (HQ's 300 is not taken)
    c = savings(pw.build(saver_src(deductions={"savings": 300}, balance=3000, savings_amount=700), MONTH, TODAY))
    assert c == {"state": "ok", "value": 700, "text": "700", "note": "ตั้งไว้ 700/เดือน (ไม่กำหนดยอดครบ)"}
    c = savings(pw.build(saver_src(deductions={"savings": 300}, balance=3000, savings_amount=0, savings_cap=10000), MONTH, TODAY))
    assert c == {"state": "ok", "value": 0, "text": "0", "note": "ไม่หักสะสม (ตั้งไว้ในกติกา)"}


def test_without_the_setting_hqs_sheet_decides_as_before():
    out = pw.build(saver_src(deductions={"savings": 300}, balance=3000, savings_cap=10000), MONTH, TODAY)      # a cap alone changes nothing
    assert savings(out) == {"state": "ok", "value": 300, "text": "300", "note": "ตามใบ HQ 10/2026 (เจ้าของยืนยัน)"}


def test_a_month_hq_already_worked_out_keeps_hqs_figure():
    s = saver_src(deductions={"savings": 300}, balance=3000, savings_amount=500, savings_cap=10000)
    s["pay_prev"].append(prev("S1", {"savings": 300}, month=MONTH))
    assert savings(pw.build(s, MONTH, TODAY))["note"] == "ตามใบ HQ 11/2026 (HQ คิดงวดนี้แล้ว)"


def test_hqs_sheets_not_read_the_balance_is_not_known():
    s = saver_src(deductions={"savings": 300}, balance=3000, savings_amount=500, savings_cap=10000)
    s["pay_tail"] = None
    c = savings(pw.build(s, MONTH, TODAY))
    assert c["state"] == "miss" and "ไม่รู้ยอดสะสม" in c["note"]
    s["rules"][1]["savings_cap"] = None                                        # no cap: the balance does not matter
    assert savings(pw.build(s, MONTH, TODAY))["state"] == "ok"


def test_the_savings_cell_links_to_the_rule_form():
    out = pw.build(saver_src(), MONTH, TODAY)
    assert one(out, "S1")["go"]["savings"] == [RULES, {"to": "employee", "emp": "S1", "part": "pay"}]
    assert one(out, "S1")["rule"]["savings_amount"] is None and "savings_cap" in one(out, "S1")["rule"]


# --------------------------------------------------------------------------------------------- คืนสะสม
def leaver_src(code="SB-FR061", end="2026-11-25", balance=10000, **kw):
    return src(employees=[emp("A"), emp(code, "ดูเรง", status="resigned", end_date=end)], rules=[rule("A"), rule(code, **kw)],
               rates=[rate("A"), rate(code)], pay_tail=[tail(code, balance)])


def test_refund_decision_reads_the_tick_for_the_month():
    r = {"savings_refund": "pay", "savings_refund_month": "2026-11", "savings_refund_on": "2026-11-29"}
    assert pw.refund_decision(r, "2026-11") == {"kind": "pay", "month": "2026-11", "on": date(2026, 11, 29), "late": False}
    assert pw.refund_decision(r, "2026-12") == {"kind": "paid", "month": "2026-11", "on": date(2026, 11, 29), "late": True}     # paid in that payroll
    assert pw.refund_decision(r, "2026-10") is None                             # made for a later month: still owed then
    assert pw.refund_decision({**r, "savings_refund": "paid"}, "2027-01")["kind"] == "paid"
    assert pw.refund_decision({**r, "savings_refund": "x"}, "2026-11") is None and pw.refund_decision(None, "2026-11") is None


def test_the_owner_ticks_a_refund_in_this_payroll():
    """SB-FR061 left on 25/11/2026 with 10,000 saved: red until the owner ticks คืนในงวดนี้ -- then green, with the amount paid out."""
    assert one(pw.build(leaver_src(), MONTH, TODAY), "SB-FR061")["cells"]["refund"]["state"] == "miss"
    out = pw.build(leaver_src(savings_refund="pay", savings_refund_month=MONTH, savings_refund_on="2026-11-29"), MONTH, TODAY)
    p = one(out, "SB-FR061")
    assert p["cells"]["refund"] == {"state": "ok", "value": 10000, "text": "10,000",
                                    "note": "คืนในงวดนี้ 10,000 บาท (เจ้าของ 29/11/2026) · ยอดตามใบ HQ 10/2026"}
    assert p["refund_by"] == {"kind": "pay", "month": MONTH, "on": "2026-11-29", "late": False} and "คืนเงินสะสม" not in p["missing"]
    # already paid back outside payroll: settled, 0
    out = pw.build(leaver_src(savings_refund="paid", savings_refund_month=MONTH, savings_refund_on="2026-11-29"), MONTH, TODAY)
    assert one(out, "SB-FR061")["cells"]["refund"] == {"state": "ok", "value": 0, "text": "0", "note": "คืนแล้ว (เจ้าของ 29/11/2026)"}


def test_someone_who_left_before_and_was_paid_back_is_no_longer_listed():
    gone = dict(code="SB-FR095", end="2026-10-25", balance=2500)
    out = pw.build(leaver_src(**gone), MONTH, TODAY)
    assert one(out, "SB-FR095")["status"]["key"] == "left_before" and out["summary"]["left_before"] == 1
    # paid back outside payroll, or in an earlier payroll: owed nothing -- off the list, out of the count
    for tick in ({"savings_refund": "paid", "savings_refund_month": MONTH}, {"savings_refund": "pay", "savings_refund_month": "2026-10"}):
        out = pw.build(leaver_src(**gone, **tick), MONTH, TODAY)
        assert [p["code"] for p in out["people"]] == ["A"] and out["summary"]["left_before"] == 0
    # paid back in this payroll: still listed (it is money paid out this month), green
    out = pw.build(leaver_src(**gone, savings_refund="pay", savings_refund_month=MONTH), MONTH, TODAY)
    p = one(out, "SB-FR095")
    assert out["summary"]["left_before"] == 1 and p["state"] == "ok" and p["cells"]["refund"]["value"] == 2500
    assert p["cells"]["refund"]["note"].startswith("คืนในงวดนี้ 2,500 บาท (เจ้าของ) ")
    # an earlier month seen again: the tick for 11/2026 says nothing of 10/2026
    old = pw.build(leaver_src(code="SB-FR095", end="2026-09-01", balance=2500, savings_refund="paid", savings_refund_month=MONTH), "2026-10", TODAY)
    assert one(old, "SB-FR095")["cells"]["refund"]["state"] == "miss" and one(old, "SB-FR095")["refund_by"] is None


def test_a_refund_hqs_sheet_shows_stays_found_whatever_the_tick():
    rows = [tail("SB-FR016", 0, refund=10000), tail("SB-FR016", 10000, month="2026-09")]
    s = src(employees=[emp("SB-FR016", status="resigned", end_date="2026-10-02")], rules=[rule("SB-FR016", savings_refund="pay", savings_refund_month=MONTH)],
            pay_tail=rows)
    assert pw.build(s, MONTH, TODAY)["people"] == []                            # HQ paid it back: never owed, ticked or not


# --------------------------------------------------------------------------------------------- วันออกรถ (344)
def rider_src(special=None, reviews=(), **kw):
    """W1 (390 / 344) rides with no one driver: SB-FR034 ลามิน, SB-FR076 แทะมิน, SB-FR080 เชน."""
    return src(employees=[emp("W1", "ลามิน ทดสอบ")], rules=[rule("W1", rate2=344, **kw)], rates=[rate("W1")], pay_prev=[prev("W1")],
               punches=scans_of("W1", special), attendance_reviews=list(reviews))


def days(out):
    return one(out, "W1")["cells"]["days"]


def test_without_the_owners_days_the_reminder_says_where_to_set_them():
    out = pw.build(rider_src(), MONTH, TODAY)
    c = days(out)
    assert c["state"] == "carry" and "split" not in c and c["note"].endswith("ต้องแยกวันออกรถ (344) — ใส่วันออกรถได้ที่ แก้กติกาคิดเงินของคนนี้ หรือเลือกในหน้าเวลาทำงาน")
    assert any(d["title"].startswith("พนักงานผลิตที่ออกรถด้วย") and "แก้กติกาคิดเงินของคนนี้" in d["detail"] for d in out["decisions"])
    # another month settled is not this one
    assert "split" not in days(pw.build(rider_src(truck_days={"2026-10": ["2026-10-02"]}), MONTH, TODAY))


def test_the_owners_truck_days_split_his_days():
    out = pw.build(rider_src(truck_days={MONTH: ["2026-11-02", "2026-11-03", "2026-11-04"]}), MONTH, TODAY)
    c = days(out)
    assert (c["state"], c["value"], c["split"]) == ("ok", 31, {"plant": 28, "truck": 3})
    assert c["note"] == "โรงงาน 28 วัน · ออกรถ 3 วัน (344) · ตามเวลาทำงาน: ครบกะ 31 · ออกรถ 02/11, 03/11, 04/11 (344) ตามที่เจ้าของใส่"
    assert not any(d["title"].startswith("พนักงานผลิตที่ออกรถด้วย") for d in out["decisions"])        # settled for him
    assert one(out, "W1")["formula"].startswith("ค่าแรง = วันทำงานในโรงงาน × 390 + วันออกรถอย่างเดียว × 344")
    # settled with none: every day a plant day
    c = days(pw.build(rider_src(truck_days={MONTH: []}), MONTH, TODAY))
    assert (c["state"], c["split"]) == ("ok", {"plant": 31, "truck": 0}) and c["note"].endswith("ไม่มีวันออกรถ (เจ้าของยืนยัน)")


def test_a_truck_day_that_is_no_counted_day_is_said_and_not_counted():
    # 07/11 he did not come (no scans); 10/11 the owner paid half a day
    special = {N(11, 7): None, N(11, 10): ("07:00", "12:00")}
    out = pw.build(rider_src(special, reviews=[decided("W1", N(11, 10), "half")], truck_days={MONTH: ["2026-11-07", "2026-11-10", "2026-11-11"]}), MONTH, TODAY)
    c = days(out)
    assert c["state"] == "carry" and c["split"] == {"plant": 28, "truck": 1.5} and c["value"] == 29.5
    assert "ออกรถ 10/11, 11/11 (344) ตามที่เจ้าของใส่" in c["note"] and c["note"].endswith("07/11 ไม่ใช่วันทำงานที่นับ — ไม่นับเป็นวันออกรถ ต้องตรวจ")


def test_truck_days_cannot_be_checked_without_his_attendance():
    s = rider_src(truck_days={MONTH: ["2026-11-02"]})
    s["punches"] = []
    c = days(pw.build(s, MONTH, TODAY))
    assert c["state"] == "miss" and "split" not in c and "เจ้าของใส่วันออกรถ 02/11 แต่วันทำงานของคนนี้ไม่ได้มาจากหน้า เวลาทำงาน" in c["note"]


def test_a_driver_to_ride_with_still_splits_by_his_days():
    s = route_src(drove("D1", START, END), punches=scans_of("W1", {N(11, 2): ("06:00", "14:00")}), attendance_reviews=[decided("W1", N(11, 2), "approve")])
    s["employees"].append(emp("W1", "เชน ทดสอบ"))
    s["rules"].append(rule("W1", rate2=344, rides_with="D1", truck_days={MONTH: ["2026-11-05", "2026-11-06"]}))
    s["rates"].append(rate("W1"))
    c = one(pw.build(s, MONTH, TODAY), "W1")["cells"]["days"]
    assert c["split"] == {"plant": 30, "truck": 1} and "ตามที่เจ้าของใส่" not in c["note"]                   # the driver's days decide, as before
    assert "split_by" not in c                                                  # ... and the rule form needs no box for him


def test_a_helper_whose_driver_gives_no_split_is_split_by_the_owners_days():
    # "เด็กรถ too" (owner, 29 Nov 2026): a เด็กรถ with a second rate whose driver is in no route group this month gives no split of
    # his own -- the owner's dates do, and the cell says they are the owner's (split_by), so the rule form keeps its box (review)
    c = days(pw.build(rider_src(rides_with="GONE"), MONTH, TODAY))
    assert c["state"] == "carry" and "split" not in c and c["note"].endswith("ต้องแยกวันออกรถ (344) — ใส่วันออกรถได้ที่ แก้กติกาคิดเงินของคนนี้ หรือเลือกในหน้าเวลาทำงาน")
    c = days(pw.build(rider_src(rides_with="GONE", truck_days={MONTH: ["2026-11-02", "2026-11-03"]}), MONTH, TODAY))
    assert (c["state"], c["split"], c["split_by"]) == ("ok", {"plant": 29, "truck": 2}, "owner")
    assert days(pw.build(rider_src(truck_days={MONTH: []}), MONTH, TODAY))["split_by"] == "owner"


def kk_rider_src(**kw):
    """K7 of แก่งคอย, 390 / 344: his days come from the branch's work record (no attendance page there)."""
    return src(employees=[emp("SB-KK007", branch="แก่งคอย")], rules=[rule("SB-KK007", "KK-PROD", rate2=344, **kw)], rates=[rate("SB-KK007")],
               advance_files=[_work_file([("SB-KK007", "28", "", "", "", False)])])


def test_a_kaeng_khoi_second_rate_keeps_the_reminder_after_the_work_record():
    # review, 29 Nov 2026: the work record rebuilt the days cell after the truck-day note was made, so the owner's dates were lost and
    # the cell turned green with no split. Now the reminder / the dates are said on the work record's cell, and it stays amber.
    c = one(pw.build(kk_rider_src(), MONTH, TODAY), "SB-KK007")["cells"]["days"]
    assert (c["state"], c["value"]) == ("carry", 28) and "split" not in c
    assert c["note"].startswith("ตามบันทึกการทำงาน") and c["note"].endswith("ต้องแยกวันออกรถ (344) — ใส่วันออกรถได้ที่ แก้กติกาคิดเงินของคนนี้")
    c = one(pw.build(kk_rider_src(truck_days={MONTH: ["2026-11-02"]}), MONTH, TODAY), "SB-KK007")["cells"]["days"]
    assert (c["state"], c["value"]) == ("carry", 28) and "split" not in c and c["note"].startswith("ตามบันทึกการทำงาน")
    assert "เจ้าของใส่วันออกรถ 02/11 แต่วันทำงานของคนนี้ไม่ได้มาจากหน้า เวลาทำงาน — ยังแยกไม่ได้" in c["note"]
    # a work record the reader was unsure of stays as it was decided, the reminder added
    s = kk_rider_src()
    s["advance_files"] = [_work_file([("SB-KK007", "70", "", "", "", False)])]          # more than twice the period: cannot be right
    c = one(pw.build(s, MONTH, TODAY), "SB-KK007")["cells"]["days"]
    assert c["state"] == "miss" and "เกิน 31 วันของงวด" in c["note"] and "ต้องแยกวันออกรถ (344)" in c["note"]


# --------------------------------------------------------------------------------------------- the rule form, checked
@pytest.mark.parametrize("body, words", [
    ({"savings_amount": -1}, "หักสะสม: ต้องอยู่ระหว่าง"), ({"savings_amount": "x"}, "หักสะสม: ต้องเป็นตัวเลข"), ({"savings_cap": -5}, "หักสะสมจนครบ"),
    ({"savings_refund": "maybe", "savings_refund_month": MONTH}, "คืนในงวดนี้ / คืนแล้ว"), ({"savings_refund": "pay"}, "งวดไม่ถูกต้อง"),
    ({"savings_refund_month": MONTH}, "คืนในงวดนี้ / คืนแล้ว"), ({"truck_days": "2, 3"}, "วันออกรถ: ไม่ถูกต้อง"), ({"truck_days": {"month": MONTH}}, "วันออกรถ: ไม่ถูกต้อง"),
    ({"truck_days": {"month": "11/2026", "days": "2"}}, "งวดไม่ถูกต้อง"), ({"truck_days": {"month": MONTH, "days": "2, x"}}, "อ่าน “x” ไม่ได้"),
    ({"truck_days": {"month": MONTH, "days": "32"}}, "ไม่มีวันที่ 32"), ({"truck_days": {"month": MONTH, "days": "4-2"}}, "ย้อนกลับ"),
    ({"truck_days": {"month": "2026-03", "days": "30"}}, "งวดนี้ไม่มีวันที่ 30"), ({"truck_days": {"month": MONTH, "days": 5}}, "ใส่เป็นวันที่"),
])
def test_a_wrong_setting_is_refused_with_words(body, words):
    with pytest.raises(pr.RuleError, match=words):
        pr.clean(body, ME)


def test_good_settings_are_normalised():
    assert pr.clean({"savings_amount": "500", "savings_cap": "10,000"}, ME) == {"savings_amount": 500.0, "savings_cap": 10000.0}
    assert pr.clean({"savings_amount": "", "savings_cap": None}, ME) == {"savings_amount": None, "savings_cap": None}
    assert pr.clean({"savings_refund": "paid", "savings_refund_month": MONTH}, ME) == {"savings_refund": "paid", "savings_refund_month": MONTH,
                                                                                       "savings_refund_note": None}
    assert pr.clean({"savings_refund": None}, ME) == {"savings_refund": None, "savings_refund_month": None, "savings_refund_note": None}
    assert pr.clean({"truck_days": {"month": MONTH, "clear": True}}, ME) == {"truck_days": {"month": MONTH, "days": None}}
    # day numbers of the pay period (26/10 - 25/11): 26-31 are October's, 1-25 November's; a range runs across the month
    assert pr.truck_dates("2, 3,4", MONTH) == ["2026-11-02", "2026-11-03", "2026-11-04"]
    assert pr.truck_dates("30 - 2", MONTH) == ["2026-10-30", "2026-10-31", "2026-11-01", "2026-11-02"]
    assert pr.truck_dates("25 26", MONTH) == ["2026-10-26", "2026-11-25"] and pr.truck_dates("", MONTH) == [] and pr.truck_dates(None, MONTH) == []
    assert pr.truck_dates([3, "3", "4"], MONTH) == ["2026-11-03", "2026-11-04"]


@pytest.fixture
def db(monkeypatch):
    fake = FakeDb(rules=[{"employee_id": ME, "pay_group": "DAY", "sso": 750, "sso_source": "สปส.1-10 ก.ย. 2569", "bonus": False, "rate2": 344, "rides_with": None,
                          "truck_days": {"2026-10": ["2026-10-02"]}}])
    for name in ("select", "update", "insert"):
        monkeypatch.setattr(supabase, name, getattr(fake, name))
    monkeypatch.setattr(pw, "forget", lambda: None)
    return fake


def test_the_tick_keeps_the_day_it_was_made_and_can_be_taken_back(db):
    got = pr.save(ME, {"savings_refund": "pay", "savings_refund_month": MONTH}, TODAY)
    (_k, _t, _m, values), = db.writes
    assert (values["savings_refund"], values["savings_refund_month"], values["savings_refund_on"]) == ("pay", MONTH, "2026-11-26")
    assert got["savings_refund_on"] == "2026-11-26"
    pr.save(ME, {"savings_refund": "pay", "savings_refund_month": MONTH}, date(2026, 11, 30))      # ticked again: nothing written
    assert len(db.writes) == 1
    pr.save(ME, {"savings_refund": "paid", "savings_refund_month": MONTH}, date(2026, 11, 30))
    assert db.writes[-1][3]["savings_refund"] == "paid" and db.writes[-1][3]["savings_refund_on"] == "2026-11-30"
    pr.save(ME, {"savings_refund": None}, TODAY)
    assert {k: db.writes[-1][3][k] for k in ("savings_refund", "savings_refund_month", "savings_refund_on")} == dict.fromkeys(
        ("savings_refund", "savings_refund_month", "savings_refund_on"))


def test_the_truck_days_of_one_month_leave_the_others(db):
    pr.save(ME, {"truck_days": {"month": MONTH, "days": "2, 3"}}, TODAY)
    assert db.rules[ME]["truck_days"] == {"2026-10": ["2026-10-02"], MONTH: ["2026-11-02", "2026-11-03"]}
    pr.save(ME, {"truck_days": {"month": MONTH, "days": "3,2"}}, TODAY)                          # the same days: nothing written
    assert len(db.writes) == 1
    pr.save(ME, {"truck_days": {"month": MONTH, "days": ""}}, TODAY)                             # settled: none
    assert db.rules[ME]["truck_days"][MONTH] == []
    pr.save(ME, {"truck_days": {"month": MONTH, "clear": True}}, TODAY)
    pr.save(ME, {"truck_days": {"month": "2026-10", "clear": True}}, TODAY)
    assert db.rules[ME]["truck_days"] is None


def test_savings_unchanged_write_nothing(db):
    pr.save(ME, {"savings_amount": 500, "savings_cap": 10000}, TODAY)
    pr.save(ME, {"savings_amount": "500", "savings_cap": "10,000"}, TODAY)
    assert len(db.writes) == 1 and db.rules[ME]["savings_amount"] == 500


def test_a_leaver_with_no_rule_can_still_be_ticked(db):
    db.staff[HIM] = {"status": "resigned", "end_date": "2026-10-20"}             # left before the period (26/10 - 25/11)
    with pytest.raises(pr.RuleError, match="เลือกกลุ่มคิดเงินก่อน"):                    # anything else still needs his group first
        pr.save(HIM, {"savings_amount": 500, "savings_refund": "paid", "savings_refund_month": MONTH}, TODAY)
    assert db.writes == []
    pr.save(HIM, {"savings_refund": "paid", "savings_refund_month": MONTH}, TODAY)
    (kind_, _t, rows), = db.writes
    assert kind_ == "insert" and rows[0]["pay_group"] == "DAY" and rows[0]["savings_refund"] == "paid" and "คืนสะสม" in rows[0]["note"]
    assert rows[0]["savings_refund_on"] == "2026-11-26"


@pytest.mark.parametrize("staff", [{"status": "resigned", "end_date": "2026-10-26"}, {"status": "resigned", "end_date": "2026-11-20"},
                                   {"status": "active"}])
def test_someone_paid_this_period_with_no_rule_gets_no_made_up_group(db, staff):
    # review, 29 Nov 2026: a tick on someone who left inside the period gave him DAY, a group the owner never chose, and his month's
    # pay was then worked out under it. His group first; the page says so in place of the buttons (pwRefundNeedsGroup).
    db.staff[HIM] = staff
    with pytest.raises(pr.RuleError, match="เลือกกลุ่มคิดเงินก่อน"):
        pr.save(HIM, {"savings_refund": "pay", "savings_refund_month": MONTH}, TODAY)
    assert db.writes == [] and HIM not in db.rules


def test_taking_back_a_tick_that_was_never_written_writes_nothing(db):
    db.staff[HIM] = {"status": "resigned", "end_date": "2026-10-20"}
    got = pr.save(HIM, {"savings_refund": None}, TODAY)
    assert db.writes == [] and got["employee_id"] == HIM and got["pay_group"] is None and got["savings_refund"] is None


@pytest.mark.parametrize("staff, gone", [({"status": "resigned", "end_date": "2026-10-25"}, True), ({"status": "resigned", "end_date": "2026-10-26"}, False),
                                         ({"status": "active"}, False), ({"status": "resigned", "end_date": None}, True)])
def test_left_before_is_the_rosters_left_before(db, staff, gone):
    db.staff[HIM] = staff
    assert pr.left_before(HIM, MONTH) is gone
    row = {"id": HIM, "start_date": None, "end_date": None, **staff}
    listed, _hq = pw.roster([row], START, END, {HIM: {"balance": 1, "refunded": False}})
    assert listed[0]["left_before"] is gone


def test_before_schema_v98_the_old_fields_still_save(monkeypatch):
    class Old(FakeDb):
        def select(self, table, params=None):
            if table == "employee_pay_rules" and "savings_amount" in params["select"]:
                raise supabase.SupabaseError('select failed: HTTP 400 {"code":"42703","message":"column employee_pay_rules.savings_amount does not exist"}')
            return super().select(table, params)
    fake = Old(rules=[{"employee_id": ME, "pay_group": "DAY", "sso": 750}])
    for name in ("select", "update", "insert"):
        monkeypatch.setattr(supabase, name, getattr(fake, name))
    monkeypatch.setattr(pw, "forget", lambda: None)
    assert pr.save(ME, {"sso": 0}, TODAY)["sso"] == 0
    with pytest.raises(pr.RuleError, match="schema_v98.sql"):
        pr.save(ME, {"savings_amount": 500}, TODAY)
    assert len(fake.writes) == 1


def test_the_loader_reads_the_older_columns_before_schema_v98(monkeypatch):
    seen = []

    def select_all(table, params=None, page=1000):
        seen.append(params["select"])
        if table == "employee_pay_rules" and "savings_amount" in params["select"]:          # no schema_v98 (nor v99) columns yet
            raise supabase.SupabaseError('select failed: HTTP 400 {"code":"42703"}')
        return [{"employee_id": "A", "pay_group": "DAY"}] if table == "employee_pay_rules" else []
    monkeypatch.setattr(supabase, "select_all", select_all)
    got = pw._read(MONTH)
    assert got["rules"] == [{"employee_id": "A", "pay_group": "DAY"}] and "กลุ่มคิดเงิน" not in got["failed"]
    # the newest columns first, then each older set in turn (schema_v99, v96's paid_by, v98) down to the ones that are there
    tried = [x for x in seen if x.startswith("employee_id,pay_group")]
    assert tried == [pw.SELECTS[k] for k in ("employee_pay_rules", "employee_pay_rules_v147", "employee_pay_rules_v102", "employee_pay_rules_v99", "employee_pay_rules_v96", "employee_pay_rules_v98", "employee_pay_rules_v94")]


def test_the_endpoint_takes_the_tick_from_the_owner_only(db, monkeypatch):
    from app import main
    object.__setattr__(main.settings, "app_token", "secret")
    monkeypatch.setattr(main.supabase, "configured", lambda: True)
    monkeypatch.setattr(users, "session_user", lambda t: {"id": 1, "name": "ก", "username": "a1", "menus": ["payroll"]} if t == "u_pay" else None)
    monkeypatch.setattr(users, "is_owner_user", lambda u: False)
    c = TestClient(main.app)
    body = {"savings_refund": "paid", "savings_refund_month": MONTH}
    assert c.patch(f"/api/payroll/rules/{ME}", json=body, headers={"X-App-Token": "u_pay"}).status_code == 403 and db.writes == []
    ok = c.patch(f"/api/payroll/rules/{ME}", json=body, headers={"X-App-Token": "secret"})
    assert ok.status_code == 200 and ok.json()["savings_refund"] == "paid" and len(db.writes) == 1
