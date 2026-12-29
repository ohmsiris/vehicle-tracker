"""ไม่ได้ทำงานเลยงวดนี้ (owner, 29 Dec 2026, SB-FR003: "if someone didnt work a single day all month just have a button for me to click saying
they didnt work"): the person no source gives a day of work, his press, its undo, and work that turns up after the press.

Literal rows and fake databases only -- never the live one."""
from datetime import date
from pathlib import Path

import pytest

from app import payroll as pw
from app import payroll_rules as pr
from app import supabase
from tests.test_payroll import MONTH, emp, one, prev, rate, rule, src
from tests.test_payroll_links import ME, FakeDb

ROOT = Path(__file__).resolve().parent.parent
AFTER = date(2026, 11, 29)                       # the period is over
MARK = {"no_work": {MONTH: "2026-11-29"}}


def make(group="DAY", scans=(), today=AFTER, month=MONTH, **extra):
    s = src(employees=[emp("A"), emp("B")], rules=[rule("A", group, **extra), rule("B")], rates=[rate("A"), rate("B")],
            pay_prev=[prev("A"), prev("B")], punches=[{"employee_id": "A", "punched_at": x} for x in scans])
    return pw.build(s, month, today)


def test_nobody_is_zero_by_himself_but_the_press_is_offered():
    a = one(make(), "A")
    assert a["cells"]["days"]["state"] == "miss" and a["money"]["state"] == "miss" and a["no_work"] == {"can": True, "on": None}


def test_the_press_makes_the_month_zero_and_frees_the_form():
    out = make(**MARK)
    a = one(out, "A")
    d = a["cells"]["days"]
    assert (d["state"], d["value"]) == ("ok", 0) and "ไม่ได้ทำงานเลยงวดนี้" in d["note"] and "29/11/2026" in d["note"]
    assert (a["money"]["items"]["wage"]["state"], a["money"]["items"]["wage"]["value"]) == ("ok", 0)
    assert a["no_work"] == {"can": False, "on": "2026-11-29"}
    waits = lambda o, c: [u["why"] for u in o["export"]["fac"]["undone"] if u.get("code") == c and "วันทำงาน" in u["why"]]
    assert waits(make(), "A") and not waits(out, "A") and waits(out, "B")           # his only: the other one still waits


def test_the_press_is_for_its_own_month_only():
    a = one(make(no_work={"2026-10": "2026-10-29"}), "A")
    assert a["cells"]["days"]["state"] == "miss" and a["no_work"] == {"can": True, "on": None}


def test_not_offered_before_the_period_is_over_nor_with_a_scan():
    assert one(make(today=date(2026, 11, 20)), "A")["no_work"]["can"] is False
    assert one(make(scans=["2026-11-03T01:00:00+00:00"]), "A")["no_work"]["can"] is False


def test_work_that_turns_up_wins_over_the_press_and_holds_the_form():
    scans = ["2026-11-03T01:00:00+00:00"]
    a, plain = one(make(scans=scans, **MARK), "A"), one(make(scans=scans), "A")
    d = a["cells"]["days"]
    assert d["value"] == plain["cells"]["days"]["value"] != 0 and d["state"] != "ok" and "แต่มีวันทำงาน" in d["note"]
    assert a["no_work"] == {"can": False, "on": "2026-11-29"}                         # still there to take back


def test_the_owner_presses_and_takes_it_back(monkeypatch):
    db = FakeDb(rules=[{"employee_id": ME, "pay_group": "DAY", "no_work": {"2026-10": "2026-10-29"}}])
    for name in ("select", "update", "insert"):
        monkeypatch.setattr(supabase, name, getattr(db, name))
    monkeypatch.setattr(pw, "forget", lambda: None)
    assert pr.save(ME, {"no_work": {"month": MONTH, "on": True}}, AFTER)["no_work"] == {"2026-10": "2026-10-29", MONTH: "2026-11-29"}
    n = len(db.writes)
    pr.save(ME, {"no_work": {"month": MONTH, "on": True}}, date(2026, 11, 30))        # again: nothing new to write
    assert len(db.writes) == n
    assert pr.save(ME, {"no_work": {"month": MONTH, "on": False}}, AFTER)["no_work"] == {"2026-10": "2026-10-29"}
    assert pr.save(ME, {"no_work": {"month": "2026-10", "on": False}}, AFTER)["no_work"] is None
    with pytest.raises(pr.RuleError, match="ยังไม่จบ"):
        pr.save(ME, {"no_work": {"month": MONTH, "on": True}}, date(2026, 11, 25))
    for bad in ({"month": MONTH}, {"month": "2026-13", "on": True}, {"month": MONTH, "on": 1}, "x"):
        with pytest.raises(pr.RuleError, match="ไม่ได้ทำงานเลยงวดนี้"):
            pr.save(ME, {"no_work": bad}, AFTER)


def test_before_schema_v147_the_press_waits_and_the_older_fields_still_save(monkeypatch):
    class Old(FakeDb):
        def select(self, table, params=None):
            if table == "employee_pay_rules" and "no_work" in params["select"]:
                raise supabase.SupabaseError('select failed: HTTP 400 {"code":"42703"}')
            return super().select(table, params)
    db = Old(rules=[{"employee_id": ME, "pay_group": "DAY"}])
    for name in ("select", "update", "insert"):
        monkeypatch.setattr(supabase, name, getattr(db, name))
    monkeypatch.setattr(pw, "forget", lambda: None)
    with pytest.raises(pr.RuleError, match="schema_v147"):
        pr.save(ME, {"no_work": {"month": MONTH, "on": True}}, AFTER)
    pr.save(ME, {"savings_refund": "withheld", "savings_refund_month": MONTH, "savings_refund_note": "โกง"}, AFTER)
    assert db.writes


def test_the_schema_file_and_the_page():
    sql = (ROOT / "schema_v147.sql").read_text(encoding="utf-8")
    assert "add column if not exists no_work jsonb" in sql
    js = (ROOT / "static" / "payroll.js").read_text(encoding="utf-8")
    assert "no_work: { month, on: !w.on }" in js and "w.can || w.on" in js
