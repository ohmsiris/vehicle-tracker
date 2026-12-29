"""ควบกะ (2 days) takes the owner's press; the scans alone never give it. Owner, 29 Dec 2026 (SB-FR013's long event days, whose OT was already paid in cash):
"no other person other than หัวหน้างาน or kk prod on midmonth and end month should be allowed that unless i tick" -- and then "everyone needs my press"."""
from datetime import date, datetime

from app import attendance as at
from app import payroll as pw

E1 = "11111111-1111-1111-1111-111111111111"
START, END = date(2026, 11, 26), date(2026, 12, 25)


def _read(position, day, branch="สระบุรี", decision=None, month="2026-12", hours=("08:00", "22:30"), code="SB-FR013", shift=("08:00", "17:00")):
    emp = {"id": E1, "code": code, "prefix": "", "full_name": "อรพรรณ", "nickname": "", "position": position, "branch": branch, "status": "active",
           "pay_group": "company", "shift_start": shift[0], "shift_end": shift[1]}
    scans = [datetime.fromisoformat(f"{day}T{h}") for h in hours]
    reviews = [{"employee_id": E1, "work_date": day, "decision": decision, "deduct_amount": 0, "note": "", "manual": False}] if decision else []
    p = at.build_month(month, {E1: emp}, {E1: scans}, reviews)["people"][0]
    start, end = at.month_range(month)
    return p["days"][0], pw.count_attendance(p, start, end)


def test_a_long_day_of_someone_outside_the_rule_is_one_day_and_says_so():
    d, pay = _read("อีเวนต์", "2026-12-02")
    assert d["flag"] == "ok" and d["double"] and d["ask_two"] is True            # still flagged as maybe two shifts
    assert pay["total"] == 1 and pay["double"] == 0 and pay["open"] == []        # and it holds nothing up
    assert pay["ask_two"] == [date(2026, 12, 2)]
    assert "สแกนยาวเหมือน 2 กะ 1 วัน (02/12) นับวันละ 1 จนกว่าจะกด ควบกะ" in pw.attendance_words(pay)


def test_nobody_doubles_by_the_scans_alone():
    """The same evening: "ok tbf everyone needs my press" -- a หัวหน้างาน and แก่งคอย's swap days too."""
    for position, branch, day in (("หัวหน้างาน", "สระบุรี", "2026-12-02"), ("ผู้ช่วยหัวหน้างาน", "สระบุรี", "2026-12-02"),
                                  ("ผลิต", "แก่งคอย", "2026-12-01"), ("ผลิต", "แก่งคอย", "2026-12-16"), ("เสมียนออฟฟิศ", "แก่งคอย", "2026-12-01")):
        d, pay = _read(position, day, branch=branch)
        assert d["ask_two"] is True and pay["total"] == 1 and pay["double"] == 0 and len(pay["ask_two"]) == 1, (position, day)


def test_the_owners_decision_wins_for_everyone_on_any_day():
    for decision, days in (("double", 2), ("approve", 1), ("half", 0.5), ("unpaid", 0)):
        d, pay = _read("อีเวนต์", "2026-12-02", decision=decision)
        assert pay["total"] == days and pay["ask_two"] == [], decision            # decided: nothing left to ask
    assert _read("หัวหน้างาน", "2026-12-02", decision="double")[1]["total"] == 2


def test_months_before_december_2569_keep_their_figures():
    d, pay = _read("อีเวนต์", "2026-11-03", month="2026-11")
    assert "ask_two" not in d and pay["total"] == 2


def test_a_normal_day_asks_nothing():
    d, pay = _read("อีเวนต์", "2026-12-02", hours=("08:00", "17:05"))
    assert "ask_two" not in d and pay["ask_two"] == [] and "2 กะ" not in pw.attendance_words(pay)
