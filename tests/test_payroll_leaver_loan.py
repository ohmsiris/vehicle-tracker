"""A leaver who will still owe on a loan after this pay is said on the pay page (owner, 29 Dec 2026, on SB-FR053 -- 11,000 savings paid
back while 1,500 of his loan stayed owed: "should warn"). A notice only: no figure, no state and no export changes with it.

Literal rows only -- never the live database."""
import copy
from datetime import date

import pytest

from app import loans as loan_rules
from app import payroll as pw
from app import payroll_money as pm
from tests.test_payroll import emp, loan, one, paid, rate, rule, src
from tests.test_payroll_page import NODE, run

MONTH, AFTER = "2026-12", date(2026, 12, 29)
PAID = [paid("A", "2026-10"), paid("A", "2026-11")]
SCANS = [{"employee_id": c, "punched_at": f"{d.isoformat()}T{h}:00:00+00:00"} for c in "AB" for h in ("01", "10")
         for d in (date.fromordinal(date(2026, 11, 26).toordinal() + i) for i in range(30))]


def hq(code, balance, month="2026-11"):
    return {"month": month, "code": code, "employee_id": code, "grp": "DAY", "parts": {}, "deductions": {"savings": 500}, "sales": None, "refund": 0,
            "flags": [], "savings_balance": balance}


def make(loans=None, entries=PAID, status="resigned", end="2026-12-25", month=MONTH, today=AFTER, balance=11000, **r):
    r = {"savings_refund": "pay", "savings_refund_month": month, **r}
    s = src(employees=[emp("A", status=status, end_date=end), emp("B")], rules=[rule("A", **r), rule("B")], rates=[rate("A"), rate("B")],
            pay_prev=[hq("A", balance), hq("B", 500)], pay_tail=[hq("A", balance), hq("B", 500)], punches=SCANS,
            loans=[loan("A")] if loans is None else loans, loan_entries=list(entries))
    return pw.build(s, month, today)


def left_lines(out):
    return [x for b in out["watch"]["branches"] for x in b["lines"] if x["kind"] == "left"]


def test_the_leaver_still_owing_is_said_with_the_amount_left():
    out = make()
    a = one(out, "A")
    net = a["money"]["net"]["value"]
    assert a["money"]["items"]["loan"]["value"] == 1500 and a["money"]["items"]["refund"]["value"] == 11000
    o = a["owes"]
    assert (o["amount"], o["loans"]) == (1500.0, [{"id": "L-A", "amount": 1500.0}])
    assert o["text"] == f"หลังจ่ายงวดนี้ยังค้างเงินกู้ 1,500.00 บาท · งวดนี้คืนสะสม 11,000.00 บาท · รับสุทธิ {net:,.2f} บาท"
    assert o["how"] == f"ถ้าจะหักให้หมดงวดนี้: แก้เงินกู้ วิธีคืน กำหนดเองทีละเดือน ใส่ 1500, 1500, 3000 (รับสุทธิจะเหลือ {net - 1500:,.2f} บาท)"
    [line] = left_lines(out)
    assert line["code"] == "A" and line["state"] == "info" and line["look"] is True and out["watch"]["look"] == 1 and out["watch"]["amber"] == 0
    assert line["text"].startswith("ลาออก วันสุดท้าย 25/12/2026 · หลังจ่ายงวดนี้ยังค้างเงินกู้ 1,500.00 บาท") and {"to": "loan", "id": "L-A"} in line["go"]
    assert [(x["id"], x["why"]) for x in out["export"]["fac"]["owes"]] == [("A", o["text"])] and out["export"]["drv"]["owes"] == []


def test_the_plan_it_names_takes_all_of_it_and_the_warning_goes():
    before = one(make(), "A")
    terms = loan_rules.clean_terms({"repay_mode": "custom", "amounts": "1500, 1500, 3000", "first_month": "2026-10"}, amount=6000, loan_month="2026-10")
    out = make([loan("A", **terms)])
    a = one(out, "A")
    assert a["owes"] is None and out["export"]["fac"]["owes"] == [] and left_lines(out)[0]["look"] is False
    assert a["money"]["net"]["value"] == before["money"]["net"]["value"] - 1500 and a["money"]["owe_cf"]["value"] == 0


def test_the_warning_changes_no_figure_and_blocks_no_export(monkeypatch):
    with_it = make()
    monkeypatch.setattr(pm, "leaver_owes", lambda *a, **k: None)
    without = make()
    assert one(with_it, "A")["owes"] and not one(without, "A")["owes"]
    for f in ("fac", "drv"):
        x, y = copy.deepcopy(with_it["export"][f]), copy.deepcopy(without["export"][f])
        x.pop("owes"), y.pop("owes")
        assert x == y                                                       # ok, undone, n, button and the figures' fingerprint
    assert not any("เงินกู้" in u["why"] for u in with_it["export"]["fac"]["undone"])
    strip = lambda o: [{k: v for k, v in p.items() if k != "owes"} for p in o["people"]]
    assert strip(with_it) == strip(without) and with_it["forms"] == without["forms"] and with_it["summary"] == without["summary"]


def test_raising_the_monthly_amount_of_a_part_paid_loan_takes_nothing_and_the_warning_says_so():
    """The trap: 1,500 a month paid twice, then 3,000 a month from the same first month -- the plan now wants 3,000 in October and 3,000 in
    November, the 3,000 paid fills October, so nothing falls on December and the rest reads as behind."""
    a = one(make([loan("A", repay_amount=3000)]), "A")
    assert a["money"]["items"]["loan"]["value"] == 0 and a["money"]["state"] == "carry" and a["cells"]["loan"]["note"].startswith("งวดนี้ไม่มีตามตาราง · ค้างจากเดือนก่อน 3,000")
    assert a["owes"]["amount"] == 3000.0 and "ใส่ 1500, 1500, 3000 " in a["owes"]["how"]


def test_nobody_else_is_warned():
    assert one(make(status="active", end=None), "A")["owes"] is None                      # still working: the plan goes on
    assert one(make([]), "A")["owes"] is None and one(make(), "B")["owes"] is None
    assert one(make(entries=[*PAID, paid("A", "2026-12", 3000)]), "A")["owes"] is None      # settled


def test_a_leaver_without_savings_back_is_warned_too():
    o = one(make(balance=0), "A")["owes"]
    assert o["amount"] == 1500.0 and "คืนสะสม" not in o["text"]


def test_a_net_too_small_for_the_rest_says_so():
    o = one(make([loan("A", amount=90000)]), "A")["owes"]
    assert o["amount"] == 85500.0 and o["how"] == "รับสุทธิไม่พอหักทั้งหมด"


def test_someone_paid_back_after_the_month_he_left_owes_the_whole_rest():
    """Only his savings are paid that month: no instalment is taken from them, so none is counted as taken."""
    out = make(end="2026-11-20", balance=11000)
    a = one(out, "A")
    assert a["status"]["key"] == "left_before" and a["money"]["items"]["loan"]["state"] == "na"
    assert a["owes"]["amount"] == 3000.0 and a["owes"]["how"] == "ลาออกก่อนงวดนี้ ระบบไม่หักเงินกู้จากเงินที่คืน"
    [line] = left_lines(out)
    assert line["look"] is True and "3,000.00" in line["text"]


@pytest.mark.parametrize("kw, entries, want", [
    ({}, PAID, {"amounts": [1500, 1500, 3000], "first": None}),
    ({"first_month": "2027-01-01"}, [], {"amounts": [6000], "first": "2026-12"}),              # not started yet: it has to start now
    ({}, [paid("A", "2026-10")], None),                                                        # a month with nothing paid cannot be typed
    ({}, [{**paid("A", "2026-10", 3000), "pay_month": None}], None),                           # paid in cash, of no pay month
    ({"amount": 6000.5}, PAID, {"amounts": [1500, 1500, 3000.5], "first": None}),
])
def test_the_plan_that_takes_the_rest_now(kw, entries, want):
    assert pm.payoff_plan(loan("A", **kw), entries, MONTH) == want


def test_a_loan_with_more_borrowed_later_has_no_such_plan():
    assert pm.payoff_plan(loan("A"), [*PAID, {**paid("A", "2026-11", 2000), "id": "x", "kind": "add", "pay_month": None}], MONTH) is None


@pytest.mark.skipif(NODE is None, reason="Node is not installed")
def test_the_export_part_lists_him_and_stays_enabled(tmp_path):
    st = {**make()["export"]["fac"], "undone": [], "ok": True}
    got = run("(() => { const v = pwExportView(DATA); return [v.enabled, v.tone, v.owes.map((r) => [r.id, r.tone, r.why])]; })()", st, tmp_path)
    assert got[0] is True and got[1] == "ok" and got[2][0][:2] == ["A", "carry"] and "1,500.00" in got[2][0][2]
