"""ระงับการจ่าย (schema_v150, owner 29 Dec 2026, SB-PD049: "cant pay him at all he wrecked the truck"): one person's pay of one month held --
worked out and shown in full, in no total, no slip and no transfer, kept on the export record as held, given back with one press.

Literal rows and fake databases only -- never the live one."""
from datetime import date
from pathlib import Path

import pytest

from app import payroll as pw
from app import payroll_export as pe
from app import payroll_money as pm
from app import payroll_rules as pr
from app import supabase
from tests.test_payroll import MONTH, emp, one, prev, rate, rule, src
from tests.test_payroll_links import ME, FakeDb

ROOT = Path(__file__).resolve().parent.parent
AFTER = date(2026, 11, 29)
HOLD = {MONTH: {"on": "2026-11-29", "why": "ทำรถเสียหาย"}}
SCANS = ("2026-11-03T01:00:00+00:00", "2026-11-03T10:00:00+00:00")


def make(hold=None, month=MONTH):
    s = src(employees=[emp("A"), emp("B")], rules=[rule("A", "DAY", pay_hold=hold), rule("B", "DAY")], rates=[rate("A"), rate("B")],
            pay_prev=[prev("A"), prev("B")], punches=[{"employee_id": p, "punched_at": x} for p in "AB" for x in SCANS])
    return pw.build(s, month, AFTER)


def test_he_is_worked_out_the_same_but_in_no_total_and_nobody_else_moves():
    was, now = make(), make(HOLD)
    a = one(now, "A")
    assert a["money"] == one(was, "A")["money"] and a["cells"] == one(was, "A")["cells"]
    assert a["hold"] is True and a["pay_hold"] == {"on": "2026-11-29", "why": "ทำรถเสียหาย"}
    assert one(now, "B")["money"] == one(was, "B")["money"] and one(now, "B")["pay_hold"] is None and one(now, "B")["hold"] is False
    f, g = was["forms"]["fac"], now["forms"]["fac"]
    assert (g["totals"]["people"], g["hold"]["people"]) == (f["totals"]["people"] - 1, 1)
    assert g["totals"]["sums"]["net"] + g["hold"]["sums"]["net"] == pytest.approx(f["totals"]["sums"]["net"])
    assert not [u for u in now["export"]["fac"]["undone"] if u.get("code") == "A"]
    assert was["export"]["fac"]["fingerprint"] != now["export"]["fac"]["fingerprint"]           # an exported file says it changed


def test_only_for_its_own_month():
    assert one(make({"2026-10": {"on": "2026-10-29", "why": "x"}}), "A")["hold"] is False


def test_the_record_keeps_his_line_as_held_and_his_balance_carries_over():
    a = one(make(HOLD), "A")
    line = pm.closing_lines(MONTH, [a])[0]
    assert line["held"] is True and line["net"] == a["money"]["net"]["value"] and line["days"] == a["money"]["inputs"]["days"]

    def next_month(hold):
        s = src(employees=[emp("A")], rules=[rule("A", "DAY", pay_hold=hold)], rates=[rate("A")], pay_prev=[],
                closings=[{"month": MONTH, "status": "closed", "exports": {"fac": {"at": "2026-11-29T00:00:00+00:00"}}}],
                closing_lines=[{"month": MONTH, "employee_id": "A", "code": "A", "form": "fac", "held": True, "savings": 0, "refund": 0,
                                "save_bf": 500.0, "save_cf": 700.0}])
        return one(pw.build(s, "2026-12", date(2026, 12, 1)), "A")["money"]["save_bf"]["value"]
    assert next_month(HOLD) == 700.0 and next_month(None) != 700.0        # a branch set aside is still never read back


def test_the_file_names_him_without_the_reason_and_pays_him_nothing():
    out = make(HOLD)
    wb, s = pe.build(out, "fac", accounts={"A": "999-9-99999-9"})
    assert [p["code"] for p in s.people] == [one(out, "B")["code"]] and [p["id"] for p in s.held] == ["A"]
    cells = {ws.title: " ".join(str(c.value) for row in ws.iter_rows() for c in row if c.value is not None) for ws in wb}
    assert "ระงับการจ่าย 1 คน" in cells["สรุป"] and all("ทำรถเสียหาย" not in t and "999-9-99999-9" not in t for t in cells.values())
    assert "ระงับการจ่าย" not in " ".join(t for k, t in cells.items() if k != "สรุป")


def test_the_owner_holds_and_gives_back(monkeypatch):
    db = FakeDb(rules=[{"employee_id": ME, "pay_group": "DAY"}])
    for name in ("select", "update", "insert"):
        monkeypatch.setattr(supabase, name, getattr(db, name))
    monkeypatch.setattr(pw, "forget", lambda: None)
    save = lambda v, day=AFTER: pr.save(ME, {"pay_hold": {"month": MONTH, **v}}, day)["pay_hold"]
    assert save({"on": True, "why": " ทำรถเสียหาย "}) == HOLD
    assert save({"on": True, "why": "ใหม่"}, date(2026, 12, 1)) == {MONTH: {"on": "2026-11-29", "why": "ใหม่"}}
    assert save({"on": False}) is None
    for bad in ({"on": True}, {"on": True, "why": " "}, {"on": 1}, {"month": "2026-13", "on": False}):
        with pytest.raises(pr.RuleError, match="ระงับการจ่าย"):
            pr.save(ME, {"pay_hold": {"month": MONTH, **bad}}, AFTER)


def test_before_schema_v150_the_hold_waits_and_the_older_fields_still_save(monkeypatch):
    class Old(FakeDb):
        def select(self, table, params=None):
            if table == "employee_pay_rules" and "pay_hold" in params["select"]:
                raise supabase.SupabaseError('select failed: HTTP 400 {"code":"42703"}')
            return super().select(table, params)
    db = Old(rules=[{"employee_id": ME, "pay_group": "DAY"}])
    for name in ("select", "update", "insert"):
        monkeypatch.setattr(supabase, name, getattr(db, name))
    monkeypatch.setattr(pw, "forget", lambda: None)
    with pytest.raises(pr.RuleError, match="schema_v150"):
        pr.save(ME, {"pay_hold": {"month": MONTH, "on": True, "why": "x"}}, AFTER)
    pr.save(ME, {"no_work": {"month": MONTH, "on": True}}, AFTER)
    assert db.writes


def test_the_schema_file():
    assert "add column if not exists pay_hold jsonb" in (ROOT / "schema_v150.sql").read_text(encoding="utf-8")
