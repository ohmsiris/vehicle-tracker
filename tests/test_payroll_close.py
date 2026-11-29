"""ปิดงวด (app/payroll_close.py, owner 29 Nov 2026): the owner closes a pay month -- its figures are stored and served from then on, the
next month's สะสมยกมา comes from it -- and may reopen it. A fake database only: never the live one."""
from datetime import date, datetime, timezone

import pytest
from fastapi.testclient import TestClient

from app import loans, payroll as pw, payroll_close as pc, payroll_rules as pr, supabase, users
from tests.test_payroll import END, MONTH, START, drove, route_src
from tests.test_payroll_links import ME, FakeDb

AFTER = date(2026, 11, 29)                         # the period 26/10 - 25/11/2026 has ended
NOW = datetime(2026, 11, 29, 9, 30, tzinfo=timezone.utc)


class Db:
    """pay_closings / pay_closing_lines in memory; every write recorded in order."""

    def __init__(self, heads=None, missing=False):
        self.heads = {h["month"]: dict(h) for h in heads or []}
        self.lines, self.writes, self.missing, self.archive = [], [], missing, []

    def select(self, table, params=None):
        if self.missing:
            raise supabase.SupabaseError('select pay_closings failed: HTTP 404 {"code":"PGRST205"}')
        assert table == "pay_closings" and "bank" not in params["select"]
        h = self.heads.get(params["month"].removeprefix("eq."))
        if h and params.get("status") and params["status"] != f"eq.{h['status']}":
            return []
        return [dict(h)] if h else []

    def select_all(self, table, params=None):
        assert table == "pay_closing_lines" and "bank" not in params["select"]
        return [dict(r) for r in self.lines if f"eq.{r['month']}" == params["month"]]

    def insert(self, table, rows, on_conflict=None, ignore_duplicates=False):
        self.writes.append(("insert", table, len(rows)))
        if table == "pay_closing_archive":
            self.archive += [dict(r) for r in rows]
        elif table == "pay_closings":
            assert on_conflict == "month"
            for r in rows:
                self.heads[r["month"]] = dict(r)
        else:
            self.lines += rows
        return rows

    def delete(self, table, match):
        self.writes.append(("delete", table, match))
        self.lines = [r for r in self.lines if f"eq.{r['month']}" != match["month"]]

    def update(self, table, match, values):
        self.writes.append(("update", table, values.get("status")))
        self.heads[match["month"].removeprefix("eq.")].update(values)
        return [values]


@pytest.fixture
def db(monkeypatch):
    d = Db()
    for name in ("select", "select_all", "insert", "delete", "update"):
        monkeypatch.setattr(supabase, name, getattr(d, name))
    s = route_src(drove("D1", START, END))
    monkeypatch.setattr(pw, "_read", lambda month: {**s, "closings": [{"month": m, "status": h["status"]} for m, h in d.heads.items()],
                                                    "closing_lines": []})
    monkeypatch.setattr(loans, "has_v23", lambda: False)
    forgot = []
    monkeypatch.setattr(pw, "forget", lambda: forgot.append(1))
    d.forgot = forgot
    return d


def fp(month=MONTH, today=AFTER):
    return pw.build(pw._read(month), month, today)["fingerprint"]


def test_closing_stores_the_lines_then_the_closed_row_and_serves_it(db):
    out = pc.close(MONTH, fp(), "เจ้าของ", AFTER, now=NOW)
    assert [w[:2] for w in db.writes] == [("delete", "pay_closing_lines"), ("insert", "pay_closing_lines"), ("insert", "pay_closings")]   # the row last
    head = db.heads[MONTH]
    assert head["status"] == "closed" and head["closed_by"] == "เจ้าของ" and head["fingerprint"] == out["fingerprint"] and db.forgot
    assert db.lines[0]["employee_id"] == "D1" and db.lines[0]["form"] == "drv" and db.lines[0]["month"] == MONTH
    assert set(head["totals"]) == {"drv", "fac"} and set(head["open_items"]) == {"miss", "carry", "negative"}
    assert out["closing"] == {"closed_on": "2026-11-29", "closed_at": NOW.isoformat(), "by": "เจ้าของ", "fingerprint": out["fingerprint"]}
    assert out["can_close"] == {"ok": False, "why": "ปิดงวดแล้ว"} and out["people"][0]["money"]["source"] == "closed"
    assert "bank_account" not in repr(head)


def test_closing_is_refused_when_it_may_not_be(db, monkeypatch):
    with pytest.raises(pw.PayrollError, match="งวดยังไม่จบ"):
        pc.close(MONTH, "x", "เจ้าของ", date(2026, 11, 25))
    with pytest.raises(pw.PayrollConflict, match="ตัวเลขเปลี่ยน"):              # the figures changed since his page was read: 409
        pc.close(MONTH, "0000000000000000", "เจ้าของ", AFTER)
    assert db.writes == []
    with pytest.raises(pw.PayrollError, match="ต้องปิดงวด 11/2026 ก่อน"):      # the month before is neither closed nor HQ's
        pc.close("2026-12", "x", "เจ้าของ", date(2026, 12, 29))
    pc.close(MONTH, fp(), "เจ้าของ", AFTER)
    with pytest.raises(pw.PayrollError, match="ปิดแล้ว"):
        pc.close(MONTH, fp(), "เจ้าของ", AFTER)


def test_the_months_instalments_are_recorded_and_the_figures_checked_again(db, monkeypatch):
    done = []
    monkeypatch.setattr(loans, "has_v23", lambda: True)
    monkeypatch.setattr(loans, "apply_month", lambda month, note="": done.append((month, note)) or {"recorded": 0})
    pc.close(MONTH, fp(), "เจ้าของ", AFTER)
    assert done == [(MONTH, "หักเงินเดือน 2026-11 (บันทึกเมื่อปิดงวด)")]


def test_a_missing_schema_says_which_file_to_run(monkeypatch):
    d = Db(missing=True)
    monkeypatch.setattr(supabase, "select", d.select)
    with pytest.raises(pw.PayrollError, match="schema_v99.sql"):
        pc.close(MONTH, "x", "เจ้าของ", AFTER)
    assert pc.is_closed(MONTH) is False


def test_reopen_only_from_the_newest_end(db):
    pc.close(MONTH, fp(), "เจ้าของ", AFTER)
    db.heads["2026-12"] = {"month": "2026-12", "status": "closed", "history": []}
    with pytest.raises(pw.PayrollError, match="ต้องเปิดงวด 12/2026 ก่อน"):
        pc.reopen(MONTH, "", "เจ้าของ", AFTER)
    del db.heads["2026-12"]
    first = {**db.heads[MONTH]}
    first_lines = [dict(r) for r in db.lines]
    db.writes.clear()
    got = pc.reopen(MONTH, "  แก้เบิกของ SB-PD001 ", "เจ้าของ", AFTER, now=NOW)
    # the closed figures are kept whole before the row changes (review, 29 Nov 2026: closing again replaces the row and its lines)
    assert [w[:2] for w in db.writes] == [("insert", "pay_closing_archive"), ("update", "pay_closings")]
    a = db.archive[0]
    assert a["month"] == MONTH and a["closed_by"] == "เจ้าของ" and a["fingerprint"] == first["fingerprint"] and a["reopen_note"] == "แก้เบิกของ SB-PD001"
    assert a["answer"] == first["answer"] and a["totals"] == first["totals"] and a["lines"] == first_lines and "bank_account" not in repr(a)
    h = db.heads[MONTH]
    assert got["status"] == "reopened" and h["status"] == "reopened" and h["reopen_note"] == "แก้เบิกของ SB-PD001" and h["reopened_by"] == "เจ้าของ"
    assert h["history"][-1]["reopened_at"] == NOW.isoformat() and db.lines                     # the lines stay (ignored from now on)
    with pytest.raises(pw.PayrollError, match="ยังไม่ได้ปิด"):
        pc.reopen(MONTH, "", "เจ้าของ", AFTER)
    # closed again: the old lines go, the history keeps the pair
    pc.close(MONTH, fp(), "เจ้าของ", AFTER)
    assert db.heads[MONTH]["status"] == "closed" and len(db.heads[MONTH]["history"]) == 1 and db.heads[MONTH]["reopened_at"] is None
    assert len(db.lines) == 1


def test_a_closed_month_is_served_from_what_was_stored(db, monkeypatch):
    pc.close(MONTH, fp(), "เจ้าของ", AFTER, now=NOW)
    monkeypatch.setattr(pw, "has_v93", lambda: True)
    built = []
    real = pw.build
    monkeypatch.setattr(pw, "build", lambda *a: built.append(1) or real(*a))
    monkeypatch.setattr(supabase, "select", lambda table, params=None: [{**db.heads[MONTH]}] if table == "pay_closings" else [])
    pw._answers.clear()
    out = pw.load(MONTH, date(2026, 12, 3), fresh=True)
    assert built == [] and out["closing"]["by"] == "เจ้าของ" and out["can_close"]["ok"] is False and out["months"][0] == "2026-12"
    assert out["people"][0]["money"]["source"] == "closed" and out["failed"] == []
    pw._answers.clear()


def test_the_endpoints_are_the_owners_only(db, monkeypatch):
    from app import main
    object.__setattr__(main.settings, "app_token", "secret")
    monkeypatch.setattr(main.supabase, "configured", lambda: True)
    monkeypatch.setattr(users, "session_user", lambda t: {"id": 1, "name": "ก", "username": "a1", "menus": ["payroll"]} if t == "u_pay" else None)
    monkeypatch.setattr(users, "is_owner_user", lambda u: False)
    from app import mgr
    monkeypatch.setattr(mgr, "today_th", lambda: AFTER)
    c = TestClient(main.app)
    body = {"month": MONTH, "fingerprint": fp()}
    for path in ("/api/payroll/close", "/api/payroll/reopen"):
        assert c.post(path, json=body, headers={"X-App-Token": "u_pay"}).status_code == 403
    assert db.writes == []
    assert c.post("/api/payroll/close", json={**body, "fingerprint": "nope"}, headers={"X-App-Token": "secret"}).status_code == 409
    ok = c.post("/api/payroll/close", json=body, headers={"X-App-Token": "secret"})
    assert ok.status_code == 200 and ok.json()["closing"]["by"] == "เจ้าของ"
    again = c.post("/api/payroll/close", json=body, headers={"X-App-Token": "secret"})
    assert again.status_code == 400 and "ปิดแล้ว" in again.json()["detail"]
    assert c.post("/api/payroll/reopen", json={"month": MONTH, "note": "x"}, headers={"X-App-Token": "secret"}).status_code == 200


# --------------------------------------------------------------------------------------------- the rule form and a closed month
@pytest.fixture
def rules_db(monkeypatch):
    fake = FakeDb(rules=[{"employee_id": ME, "pay_group": "DRV-E", "bonus": True}])
    for name in ("select", "update", "insert"):
        monkeypatch.setattr(supabase, name, getattr(fake, name))
    monkeypatch.setattr(pw, "forget", lambda: None)
    return fake


@pytest.mark.parametrize("body", [
    {"truck_days": {"month": MONTH, "days": "2"}},
    {"savings_refund": "pay", "savings_refund_month": MONTH},
    {"bonus_off": {"month": MONTH, "off": True, "why": "ขาดส่งเงิน"}},
])
def test_a_closed_month_keeps_its_own_ticks_and_dates(rules_db, body):
    rules_db.closed.add(MONTH)
    with pytest.raises(pr.RuleError, match="งวด 11/2026 ปิดแล้ว — เปิดงวดใหม่ก่อน"):
        pr.save(ME, body, AFTER)
    assert rules_db.writes == []
    assert pr.save(ME, {"commission_pct": 2}, AFTER)["commission_pct"] == 2          # the general rule still changes (open months only)


def test_the_owner_withholds_the_bonus_for_one_month(rules_db):
    got = pr.save(ME, {"bonus_off": {"month": MONTH, "off": True, "why": "  ขาดส่งเงิน "}}, AFTER)
    assert got["bonus_off"] == {MONTH: "ขาดส่งเงิน"}
    got = pr.save(ME, {"bonus_off": {"month": "2026-12", "off": True}}, AFTER)
    assert got["bonus_off"] == {MONTH: "ขาดส่งเงิน", "2026-12": ""}
    got = pr.save(ME, {"bonus_off": {"month": MONTH, "off": False}}, AFTER)
    assert got["bonus_off"] == {"2026-12": ""}
    for bad in ({"month": MONTH}, {"month": "2026-13", "off": True}, {"month": MONTH, "off": True, "why": 5}, "x"):
        with pytest.raises(pr.RuleError, match="งดเบี้ยขยัน"):
            pr.save(ME, {"bonus_off": bad}, AFTER)


def test_before_schema_v99_the_bonus_tick_waits(monkeypatch):
    class Old(FakeDb):
        def select(self, table, params=None):
            if table == "employee_pay_rules" and "bonus_off" in params["select"]:
                raise supabase.SupabaseError('select failed: HTTP 400 {"code":"42703"}')
            return super().select(table, params)
    fake = Old(rules=[{"employee_id": ME, "pay_group": "DAY", "savings_amount": 100}])
    for name in ("select", "update", "insert"):
        monkeypatch.setattr(supabase, name, getattr(fake, name))
    monkeypatch.setattr(pw, "forget", lambda: None)
    with pytest.raises(pr.RuleError, match="schema_v99.sql"):
        pr.save(ME, {"bonus_off": {"month": MONTH, "off": True}}, AFTER)
    assert pr.save(ME, {"savings_amount": 200}, AFTER)["savings_amount"] == 200          # the v98 fields still save
