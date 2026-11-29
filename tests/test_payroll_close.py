"""ส่งออกแล้ว (owner, 29 Nov 2026: "i think it should wait til everything is ready? ... I think an export button with status telling me to
clear undone items first would be more appropriate??"): no close, no reopen -- each form's download says first whether it may be
exported (payroll.export_status, one pure answer the page and the POST share), the POST records the figures exported
(app/payroll_close.py), next month's สะสมยกมา starts from them, and exporting again keeps the earlier record in the archive. A fake
database only: never the live one."""
from datetime import date, datetime, timezone

import pytest
from fastapi.testclient import TestClient

from app import loans, payroll as pw, payroll_close as pc, payroll_export as pe, payroll_money as pm, payroll_rules as pr, supabase, users
from tests.test_payroll import ADVANCE_IN, END, MONTH, START, drove, emp, prev, rate, route_src, rule
from tests.test_payroll_links import ME, FakeDb

AFTER = date(2026, 11, 29)                         # the period 26/10 - 25/11/2026 has ended
NOW = datetime(2026, 11, 29, 9, 30, tzinfo=timezone.utc)          # 16:30 Thai time
LATER = datetime(2026, 11, 30, 1, 5, tzinfo=timezone.utc)         # 08:05 Thai time
ACCOUNT = "999-9-99999-9"


def hq_tail(code, balance, month="2026-10"):
    return {"month": month, "code": code, "employee_id": code, "refund": 0, "flags": [], "savings_balance": balance, "bag": None, "other": None}


def ready_src(money=1000):
    """D1, a route driver every figure of whom is final in 11/2026 (10/2026 is HQ's: สะสม 21,300 + 500 this month)."""
    return route_src(drove("D1", START, END, money=money), docs=ADVANCE_IN, pay_prev=[prev("D1", {"savings": 500})], pay_tail=[hq_tail("D1", 21300)])


class Db:
    """pay_closings / pay_closing_lines / pay_closing_archive in memory, with PostgREST's filters as payroll_close uses them; every write
    recorded in order."""

    def __init__(self):
        self.heads, self.lines, self.archive, self.writes = {}, [], [], []

    @staticmethod
    def _match(row, params):
        for k, v in params.items():
            if k in ("month", "form", "status") and str(row.get(k)) != v.removeprefix("eq."):
                return False
            if k == "employee_id":
                assert v.startswith("not.in.(") and v.endswith(")")
                if str(row.get(k)) in v[len("not.in.("):-1].split(","):
                    return False
        return True

    def select(self, table, params=None):
        assert table == "pay_closings" and "bank" not in params["select"]
        return [dict(h) for h in self.heads.values() if self._match(h, params)]

    def select_all(self, table, params=None):
        assert table == "pay_closing_lines" and "bank" not in params["select"]
        return [dict(r) for r in self.lines if self._match(r, params)]

    def insert(self, table, rows, on_conflict=None, ignore_duplicates=False):
        self.writes.append(("insert", table, len(rows)))
        if table == "pay_closing_archive":
            self.archive += [dict(r) for r in rows]
        elif table == "pay_closings":
            assert on_conflict == "month"
            for r in rows:
                self.heads[r["month"]] = dict(r)
        else:
            assert table == "pay_closing_lines" and on_conflict == "month,employee_id"
            for r in rows:
                self.lines = [x for x in self.lines if (x["month"], x["employee_id"]) != (r["month"], r["employee_id"])] + [dict(r)]
        return rows

    def delete(self, table, match):
        assert table == "pay_closing_lines"
        self.writes.append(("delete", table, dict(match)))
        self.lines = [r for r in self.lines if not self._match(r, match)]

    def update(self, table, match, values):
        raise AssertionError("nothing is updated: a record is replaced whole")


@pytest.fixture
def db(monkeypatch):
    d = Db()
    for name in ("select", "select_all", "insert", "delete", "update"):
        monkeypatch.setattr(supabase, name, getattr(d, name))
    d.src = {"base": ready_src()}

    def read(month):
        s = {**d.src["base"], "failed": []}
        s["closings"] = [{"month": h["month"], "status": h["status"], "closed_at": h["closed_at"], "closed_by": h["closed_by"], "fingerprint": h["fingerprint"],
                          "exports": (h.get("answer") or {}).get("exports")} for h in d.heads.values()]
        s["closing_lines"] = [dict(r) for r in d.lines if r["month"] < month]
        return s
    monkeypatch.setattr(pw, "_read", read)
    monkeypatch.setattr(pw, "has_v93", lambda: True)
    monkeypatch.setattr(loans, "has_v23", lambda: False)
    monkeypatch.setattr(pe, "accounts", lambda: {"D1": ACCOUNT})
    pw._answers.clear()
    yield d
    pw._answers.clear()


def status(month=MONTH, today=AFTER, form="drv"):
    return pw.build(pw._read(month), month, today)["export"][form]


# --------------------------------------------------------------------------------------------- the readiness (pure)
def built(s=None, month=MONTH, today=AFTER):
    s = s or ready_src()
    return pw.build({**s, "closings": s.get("closings", []), "closing_lines": s.get("closing_lines", [])}, month, today)


def test_a_ready_form_and_what_its_button_says():
    out = built()
    st = out["export"]["drv"]
    assert (st["ok"], st["hq"], st["undone"], st["n"], st["people"]) == (True, False, [], 0, 1)
    assert st["button"] == "ดาวน์โหลด Excel พนักงานขับรถ สระบุรี" and st["say"] == "พร้อมแล้ว — ยังไม่ได้ส่งออก" and st["exported"] is None and not st["changed"]
    assert len(st["fingerprint"]) == 16 and st["fingerprint"] == pm.fingerprint([p for p in out["people"] if p["money"]["form"] == "drv"])
    # the same function, called on its own, gives the same answer (the page and the POST agree)
    assert pw.export_status(MONTH, AFTER, "drv", out["people"], [], 0, {"2026-10"}, []) == st


def test_the_months_own_blockers_come_first_then_the_people():
    rows = built()["people"]
    st = pw.export_status(MONTH, date(2026, 11, 25), "drv", rows, pw.ABSENT, 0, set(), ["เงินกู้", "สแกนนิ้ว"])
    assert [u["kind"] for u in st["undone"]] == ["schema", "period", "failed", "failed", "prev"] and st["need"] == "schema_v99.sql"
    assert [u["why"] for u in st["undone"]] == ["ต้องรันไฟล์ schema_v99.sql ใน Supabase ก่อน", "งวดยังไม่จบ (ถึง 25/11/2026)",
                                                "โหลดไม่สำเร็จ: เงินกู้ — กดโหลดใหม่", "โหลดไม่สำเร็จ: สแกนนิ้ว — กดโหลดใหม่",
                                                "ยังไม่ได้ส่งออก (พนักงานขับรถ สระบุรี) — สะสมยกมาของงวดนี้ยังเป็นค่าแทน"]      # the page names the month
    assert st["ok"] is False and st["button"] == "ยังส่งออกไม่ได้ — เคลียร์ 5 รายการก่อน" and st["say"] == "ยังไม่ได้ส่งออก · ยังส่งออกไม่ได้ — เคลียร์ 5 รายการก่อน"
    # the month before exported for the OTHER form only: still a stand-in for this one
    other = [{"month": "2026-10", "status": "closed", "exports": {"fac": {"at": NOW.isoformat(), "by": "เจ้าของ", "fingerprint": "x"}}}]
    assert [u["kind"] for u in pw.export_status(MONTH, AFTER, "drv", rows, other, 0, set(), [])["undone"]] == ["prev"]
    assert pw.export_status(MONTH, AFTER, "fac", [], other, 0, set(), [])["ok"] is True


def test_people_not_final_are_listed_red_first_and_a_held_branch_never(monkeypatch):
    monkeypatch.setattr(pw, "HOLD_BRANCHES", ("แก่งคอย",))            # a branch set aside (แก่งคอย until 29 Nov 2026): the mechanism stays
    s = ready_src()
    s["employees"] += [emp("W1", "ช่าง ก"), emp("W2", "ช่าง ข"), emp("K1", "คน แก่งคอย", branch="แก่งคอย")]
    s["rules"] += [rule("W1"), rule("W2"), rule("K1")]
    s["rates"] += [rate("W1"), rate("W2"), rate("K1")]
    s["punches"] = []
    out = built(s)
    st = out["export"]["fac"]
    # HQ's 10/2026 sheet has the drivers only: the workers' month before is not HQ's (review, 29 Nov 2026: HQ is per form)
    assert st["undone"][0] == {"kind": "prev", "month": "2026-10", "why": "ยังไม่ได้ส่งออก (ช่าง+ออฟฟิศ+ฝ่ายผลิต สระบุรี) — สะสมยกมาของงวดนี้ยังเป็นค่าแทน"}
    assert [(u["kind"], u["id"], u["state"]) for u in st["undone"][1:]] == [("person", "W1", "miss"), ("person", "W2", "miss")]
    assert st["undone"][1]["who"] == "W1 ช่าง ก" and "ค่าแรง" in st["undone"][1]["why"] and st["people"] == 2          # K1 (แก่งคอย): in no list
    assert st["button"] == "ยังส่งออกไม่ได้ — เคลียร์ 3 รายการก่อน" and out["export"]["drv"]["ok"] is True
    # the order: below 0, then not final, then a stand-in
    ppl = [{"id": i, "code": c, "name": "", "hold": False, "money": {"state": s_, "net": {"why": w}, "missing": ["x"], "items": {k: {"state": "na", "why": ""} for k in pm.ITEMS}}}
           for i, c, s_, w in (("a", "C3", "carry", ""), ("b", "C2", "miss", ""), ("c", "C9", "miss", pm.NEGATIVE), ("d", "C1", "ok", ""))]
    assert [(r["id"], r["state"]) for r in pm.undone_people(ppl)] == [("c", "negative"), ("b", "miss"), ("a", "carry")]


def test_an_hq_month_is_a_copy_and_records_nothing():
    st = pw.export_status("2026-10", AFTER, "drv", [], [], 37, {"2026-10"}, ["เงินกู้"])
    assert (st["hq"], st["ok"], st["undone"], st["exported"]) == (True, True, [], None)
    assert st["say"] == "งวด 10/2026 HQ คิดเงินเดือนแล้ว — ไฟล์เป็นสำเนาตามใบ HQ (ไม่บันทึกการส่งออก)" and st["button"] == "ดาวน์โหลด Excel พนักงานขับรถ สระบุรี"


def test_exported_then_unchanged_changed_or_undone():
    rows = built()["people"]
    fp = built()["export"]["drv"]["fingerprint"]
    rec = lambda f: [{"month": MONTH, "status": "closed", "exports": {"drv": {"at": NOW.isoformat(), "by": "เจ้าของ", "fingerprint": f}}}]   # noqa: E731
    same = pw.export_status(MONTH, AFTER, "drv", rows, rec(fp), 0, {"2026-10"}, [])
    assert same["ok"] and not same["changed"] and same["say"] == "ส่งออกแล้ว 29/11/2026 16:30 โดย เจ้าของ"
    assert same["exported"] == {"at": NOW.isoformat(), "at_th": "29/11/2026 16:30", "by": "เจ้าของ", "fingerprint": fp}
    moved = pw.export_status(MONTH, AFTER, "drv", rows, rec("0" * 16), 0, {"2026-10"}, [])
    assert moved["ok"] and moved["changed"] and moved["say"] == "ส่งออกแล้ว 29/11/2026 16:30 — มีการแก้หลังส่งออก ดาวน์โหลดใหม่"
    assert moved["button"] == "ดาวน์โหลด Excel พนักงานขับรถ สระบุรี"                                   # all clear: enabled again
    undone = pw.export_status(MONTH, AFTER, "drv", rows, rec("0" * 16), 0, {"2026-10"}, ["เงินกู้"])
    # something undone since: no "ดาวน์โหลดใหม่" while the button is off (review, 29 Nov 2026)
    assert not undone["ok"] and undone["say"] == "ส่งออกแล้ว 29/11/2026 16:30 — มีการแก้หลังส่งออก · ยังส่งออกไม่ได้ — เคลียร์ 1 รายการก่อน"
    # a row from before the change (no exports) counts for both forms
    old = [{"month": MONTH, "status": "closed", "closed_at": NOW.isoformat(), "closed_by": "เจ้าของ", "fingerprint": "abc"}]
    assert set(pw.exported_forms(old)[MONTH]) == {"drv", "fac"} and pw.exported_forms(pw.ABSENT) == {} and pw.exported_forms(None) == {}
    assert pw.dmy_hm("2026-11-29T17:30:00Z") == "30/11/2026 00:30" and pw.dmy_hm("x") == ""


# --------------------------------------------------------------------------------------------- the export and its record
def test_the_export_records_the_lines_then_the_row_and_gives_the_final_file(db, monkeypatch):
    done = []
    monkeypatch.setattr(loans, "has_v23", lambda: True)
    monkeypatch.setattr(loans, "apply_month", lambda month, note="": done.append((month, note)) or {"recorded": 0})
    fp = status()["fingerprint"]
    body, name, st = pe.export(MONTH, "drivers", fp, "เจ้าของ", AFTER, now=NOW)
    assert name.startswith("เงินเดือน พนักงานขับรถ สระบุรี 11-2569 · สรุป · วิธีคิด · คำนวณ · สลิป") and "(" not in name and body[:2] == b"PK"                  # no "(ร่าง)": the final file
    assert done == [(MONTH, "หักเงินเดือน 2026-11 (บันทึกเมื่อส่งออก)")]
    # the new lines first, then this form's lines of people no longer on it, the row last (review, 29 Nov 2026: a failure halfway
    # never leaves the record before it short of lines)
    assert [w[:2] for w in db.writes] == [("insert", "pay_closing_lines"), ("delete", "pay_closing_lines"), ("insert", "pay_closings")]
    assert db.writes[1][2] == {"month": f"eq.{MONTH}", "form": "eq.drv", "employee_id": "not.in.(D1)"}      # only this form's, not the new
    head = db.heads[MONTH]
    assert head["status"] == "closed" and head["closed_by"] == "เจ้าของ" and head["fingerprint"] == fp
    assert head["answer"] == {"exports": {"drv": {"at": NOW.isoformat(), "by": "เจ้าของ", "fingerprint": fp, "people": 1}}}
    assert set(head["totals"]) == {"drv"} and head["open_items"] == {"drv": []} and head["history"] == []
    assert [(r["employee_id"], r["form"], r["save_cf"]) for r in db.lines] == [("D1", "drv", 21800.0)]
    assert ACCOUNT not in repr(db.heads) + repr(db.lines) and "bank_account" not in repr(head)
    assert st["exported"]["at_th"] == "29/11/2026 16:30" and st["say"] == "ส่งออกแล้ว 29/11/2026 16:30 โดย เจ้าของ"
    # the page now says so, and the other form is untouched
    after = pw.load(MONTH, AFTER, fresh=True)["export"]
    assert after["drv"]["exported"]["by"] == "เจ้าของ" and not after["drv"]["changed"] and after["fac"]["exported"] is None


def test_not_ready_or_stale_is_refused_and_nothing_is_written(db):
    with pytest.raises(pw.PayrollConflict, match="ตัวเลขเปลี่ยน") as got:
        pe.export(MONTH, "drivers", "0" * 16, "เจ้าของ", AFTER)
    assert got.value.status["ok"] is True                                       # ready, but not the figures he saw
    db.src["base"] = ready_src()
    db.src["base"]["docs"] = []                                                 # the mid-month advance list not in: D1's advance is a stand-in
    with pytest.raises(pw.PayrollConflict, match="ยังส่งออกไม่ได้ — เคลียร์ 1 รายการก่อน") as got:
        pe.export(MONTH, "drivers", status()["fingerprint"], "เจ้าของ", AFTER)
    assert [(u["id"], u["state"]) for u in got.value.status["undone"]] == [("D1", "carry")]
    with pytest.raises(pw.PayrollError, match="ฟอร์มไม่ถูกต้อง"):
        pe.export(MONTH, "everyone", "x", "เจ้าของ", AFTER)
    assert db.writes == []


def test_next_months_savings_start_from_the_exported_figures(db):
    pe.export(MONTH, "drivers", status()["fingerprint"], "เจ้าของ", AFTER, now=NOW)
    dec = pw.build(pw._read("2026-12"), "2026-12", date(2026, 12, 29))
    bf = next(p for p in dec["people"] if p["code"] == "D1")["money"]["save_bf"]
    assert (bf["value"], bf["state"], bf["from"], bf["month"], bf["why"]) == (21800.0, "ok", "closed", MONTH, "ตามงวด 11/2026 ที่ส่งออกแล้ว")
    assert not [u for u in dec["export"]["drv"]["undone"] if u["kind"] == "prev"]                # 11/2026 exported: no stand-in
    assert [u["kind"] for u in dec["export"]["fac"]["undone"]][-1] == "prev"                     # ... for the drivers' form only
    # lines of a form whose record is not there are never read (a line is written before its record)
    db.heads[MONTH]["answer"] = {"exports": {"fac": {"at": NOW.isoformat(), "by": "เจ้าของ", "fingerprint": "x"}}}
    bf = next(p for p in pw.build(pw._read("2026-12"), "2026-12", date(2026, 12, 29))["people"] if p["code"] == "D1")["money"]["save_bf"]
    assert (bf["value"], bf["from"], bf["state"]) == (21300.0, "hq", "carry")


def test_exporting_again_archives_the_record_before_it(db):
    first = status()["fingerprint"]
    pe.export(MONTH, "drivers", first, "เจ้าของ", AFTER, now=NOW)
    old_lines = [dict(r) for r in db.lines]
    db.src["base"] = ready_src(money=1200)                                     # a fix after the export: the figures changed
    st = status()
    assert st["changed"] and st["ok"] and st["say"] == "ส่งออกแล้ว 29/11/2026 16:30 — มีการแก้หลังส่งออก ดาวน์โหลดใหม่"
    db.writes.clear()
    pe.export(MONTH, "drivers", st["fingerprint"], "สมชาย", AFTER, now=LATER)
    assert [w[:2] for w in db.writes] == [("insert", "pay_closing_archive"), ("insert", "pay_closing_lines"), ("delete", "pay_closing_lines"),
                                          ("insert", "pay_closings")]
    a = db.archive[0]
    assert (a["month"], a["closed_at"], a["closed_by"], a["fingerprint"], a["reopened_by"]) == (MONTH, NOW.isoformat(), "เจ้าของ", first, "สมชาย")
    assert a["reopen_note"] == "ส่งออกใหม่ (พนักงานขับรถ สระบุรี)" and a["lines"] == old_lines and a["answer"]["export"]["fingerprint"] == first
    head = db.heads[MONTH]
    assert head["answer"]["exports"]["drv"]["at"] == LATER.isoformat() and head["answer"]["exports"]["drv"]["by"] == "สมชาย"
    assert head["history"] == [{"form": "drv", "at": NOW.isoformat(), "by": "เจ้าของ", "fingerprint": first, "people": 1,
                                "replaced_at": LATER.isoformat(), "replaced_by": "สมชาย"}]
    assert len(db.lines) == 1 and db.lines[0]["income"] != old_lines[0]["income"]
    assert status()["say"] == "ส่งออกแล้ว 30/11/2026 08:05 โดย สมชาย" and not status()["changed"]


def test_a_second_form_keeps_the_first_ones_record(db):
    db.src["base"]["employees"] = db.src["base"]["employees"] + [emp("W1", "ช่าง ก")]
    db.src["base"]["rules"] = db.src["base"]["rules"] + [rule("W1")]
    db.src["base"]["rates"] = db.src["base"]["rates"] + [rate("W1")]
    pe.export(MONTH, "drivers", status()["fingerprint"], "เจ้าของ", AFTER, now=NOW)
    fac = status(form="fac")
    assert not fac["ok"] and [u.get("id") for u in fac["undone"]] == [None, "W1"]  # 10/2026 not HQ's for him, W1 has no days: it waits ...
    with pytest.raises(pw.PayrollConflict):
        pe.export(MONTH, "workers", fac["fingerprint"], "เจ้าของ", AFTER)
    assert set(db.heads[MONTH]["answer"]["exports"]) == {"drv"}                  # ... and the drivers' record is kept as it was
    # once he is final, the workers' form is recorded beside the drivers' (one row a month, the lines of each form)
    out = pw.build(pw._read(MONTH), MONTH, AFTER)
    out["export"]["fac"] = {**out["export"]["fac"], "ok": True, "undone": [], "n": 0}
    pc.record(MONTH, "fac", out, "เจ้าของ", now=LATER)
    head = db.heads[MONTH]
    assert set(head["answer"]["exports"]) == {"drv", "fac"} and set(head["totals"]) == {"drv", "fac"} and db.archive == []
    assert {(r["employee_id"], r["form"]) for r in db.lines} == {("D1", "drv"), ("W1", "fac")}
    with pytest.raises(pw.PayrollError):                                       # never a form that is not ready
        pc.record(MONTH, "fac", pw.build(pw._read(MONTH), MONTH, AFTER), "เจ้าของ")


def test_an_hq_month_downloads_a_copy_and_records_nothing(db):
    db.src["base"]["pay_prev"] = [prev("D1", {"savings": 500}, month=MONTH)]  # HQ's own sheet of this month is in
    body, name, st = pe.export(MONTH, "drivers", "", "เจ้าของ", AFTER)
    assert st["hq"] and name.startswith("เงินเดือน พนักงานขับรถ สระบุรี 11-2569 · สรุป") and name.endswith(" (ตามใบ HQ).xlsx") and body[:2] == b"PK" and db.writes == []


def test_the_endpoint_is_the_owners_only_and_says_what_is_undone(db, monkeypatch):
    from app import main, mgr
    old = main.settings.app_token
    object.__setattr__(main.settings, "app_token", "secret")
    try:
        monkeypatch.setattr(main.supabase, "configured", lambda: True)
        monkeypatch.setattr(users, "session_user", lambda t: {"id": 1, "name": "ก", "username": "a1", "menus": ["payroll"]} if t == "u_pay" else None)
        monkeypatch.setattr(users, "is_owner_user", lambda u: False)
        monkeypatch.setattr(mgr, "today_th", lambda: AFTER)
        c = TestClient(main.app)
        body = {"month": MONTH, "form": "drivers", "fingerprint": status()["fingerprint"]}
        r = c.post("/api/payroll/export", json=body, headers={"X-App-Token": "u_pay"})
        assert r.status_code == 403 and ACCOUNT not in r.text
        for path in ("/api/payroll/close", "/api/payroll/reopen"):                # the old close / reopen are gone
            assert c.post(path, json={"month": MONTH}, headers={"X-App-Token": "secret"}).status_code in (404, 405)
        stale = c.post("/api/payroll/export", json={**body, "fingerprint": "nope"}, headers={"X-App-Token": "secret"})
        assert stale.status_code == 409 and "ตัวเลขเปลี่ยน" in stale.json()["detail"] and stale.json()["export"]["form"] == "drv"
        assert db.writes == [] and ACCOUNT not in stale.text
        ok = c.post("/api/payroll/export", json=body, headers={"X-App-Token": "secret"})
        assert ok.status_code == 200 and ok.headers["content-type"].startswith(pe.XLSX) and ok.headers["cache-control"] == "no-store"
        assert db.heads[MONTH]["answer"]["exports"]["drv"]["by"] == "เจ้าของ"
        # the period not ended yet: 409 with the undone list
        monkeypatch.setattr(mgr, "today_th", lambda: date(2026, 11, 20))
        early = c.post("/api/payroll/export", json=body, headers={"X-App-Token": "secret"})
        assert early.status_code == 409 and early.json()["detail"].startswith("ยังส่งออกไม่ได้ — เคลียร์")
        assert early.json()["export"]["undone"][0] == {"kind": "period", "why": "งวดยังไม่จบ (ถึง 25/11/2026)"}
    finally:
        object.__setattr__(main.settings, "app_token", old)


# --------------------------------------------------------------------------------------------- nothing is locked: the rule form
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
def test_an_exported_month_can_still_be_fixed(rules_db, body):
    rules_db.closed.add(MONTH)                                                 # its forms were exported
    pr.save(ME, body, AFTER)
    assert rules_db.writes                                                     # saved: the page then says the figures changed since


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


def test_a_missing_schema_says_which_file_to_run(monkeypatch):
    def gone(table, params=None):
        raise supabase.SupabaseError('select pay_closings failed: HTTP 404 {"code":"PGRST205"}')
    monkeypatch.setattr(supabase, "select", gone)
    with pytest.raises(pw.PayrollError, match="schema_v99.sql"):
        pc.header(MONTH)


# --------------------------------------------------------------------------------------------- review fixes, 29 Nov 2026
def test_a_balance_still_a_stand_in_keeps_the_form_waiting():
    """รับสุทธิ final but สะสมยกมา a stand-in (HQ's latest sheet printed no balance for him): not ready -- exported, the stand-in would
    be next month's final สะสมยกมา with no amber anywhere."""
    s = ready_src()
    s["pay_tail"] = [hq_tail("D1", 21000, "2026-09"), hq_tail("D1", None, "2026-10")]
    out = built(s)
    m = next(p for p in out["people"] if p["code"] == "D1")["money"]
    assert m["state"] == "ok" and m["save_bf"]["state"] == m["save_cf"]["state"] == "carry"
    st = out["export"]["drv"]
    assert not st["ok"] and [(u["id"], u["state"]) for u in st["undone"]] == [("D1", "carry")]
    assert st["undone"][0]["why"].startswith("สะสมยกมา (งวด 10/2026 ยังไม่มียอดสะสมของคนนี้") and st["undone"][0]["why"].count("งวด 10/2026") == 1
    # a stand-in balance is never stored as a final one (closed_balance would read it as ok)
    line = pm.closing_lines(MONTH, [p for p in out["people"] if p["code"] == "D1"])[0]
    assert line["save_bf"] is None and line["save_cf"] is None and line["net"] is not None


def test_a_balance_not_known_is_red_and_its_reason_said_once():
    na = {k: {"state": "na", "why": ""} for k in pm.ITEMS}
    bal = lambda st, why="": {"value": None if st == "miss" else 1.0, "state": st, "why": why}           # noqa: E731
    base = {"state": "ok", "net": {"why": ""}, "missing": [], "items": na, "save_bf": bal("ok"), "save_cf": bal("ok"), "owe_bf": bal("ok"), "owe_cf": bal("ok")}
    ppl = [{"id": "a", "code": "A", "name": "", "hold": False, "money": {**base, "save_bf": bal("miss", "ไม่รู้ยอด"), "save_cf": bal("miss", "ไม่รู้ยอด")}},
           {"id": "b", "code": "B", "name": "", "hold": False, "money": {**base, "owe_cf": bal("carry", "มีงวดค้างจากเดือนก่อน")}},
           {"id": "c", "code": "C", "name": "", "hold": False, "money": base},
           {"id": "d", "code": "D", "name": "", "hold": True, "money": {**base, "save_cf": bal("miss", "x")}}]
    got = pm.undone_people(ppl)
    assert [(r["id"], r["state"], r["why"]) for r in got] == [("a", "miss", "สะสมยกมา (ไม่รู้ยอด)"), ("b", "carry", "ค้างยกไป (มีงวดค้างจากเดือนก่อน)")]


def test_hq_is_per_form():
    """HQ's drivers' sheet of the month in, its workers' not: the workers' form is IceBox's, gated as usual (review, 29 Nov 2026)."""
    s = ready_src()
    s["pay_prev"] = [prev("D1", {"savings": 500}, month=MONTH)]
    s["employees"] += [emp("W1", "ช่าง ก")]
    s["rules"] += [rule("W1")]
    s["rates"] += [rate("W1")]
    s["punches"] = []
    out = built(s)
    drv, fac = out["export"]["drv"], out["export"]["fac"]
    assert (drv["hq"], drv["ok"]) == (True, True)
    assert (fac["hq"], fac["ok"]) == (False, False) and [u.get("id") for u in fac["undone"]] == [None, "W1"] and fac["undone"][0]["kind"] == "prev"
    # an HQ form: anyone of it HQ's sheet does not have, not final, is said (notes), never blocking -- the month is HQ's
    s["employees"] += [emp("D2", "คนขับ ใหม่", position="พนักงานขับรถสาย")]
    s["rules"] += [rule("D2", "DRV-E", commission_pct=2)]
    s["rates"] += [rate("D2", 350)]
    drv = built(s)["export"]["drv"]
    assert (drv["hq"], drv["ok"], drv["undone"]) == (True, True, []) and [u["id"] for u in drv["notes"]] == ["D2"]
    assert drv["say"].endswith(" · 1 คนไม่อยู่ในใบ HQ ตัวเลขยังไม่ครบ")
    sheet = pe.sheet(built(s), "drv", {"hq": True, "notes": 1})
    assert pe._status_line(sheet) == "สำเนาตามใบ HQ ของงวดนี้ · 1 คนไม่อยู่ในใบ HQ ตัวเลขยังไม่ครบ"
    # per form, the month before: HQ's drivers' sheet of 10/2026 is not the workers' 10/2026
    assert pw.hq_months({"pay_prev": [prev("D1")], "pay_tail": []}, built(s)["people"]) == {"drv": {"2026-10"}, "fac": set(), "kk": set()}


def test_downloading_again_unchanged_writes_nothing(db):
    fp = status()["fingerprint"]
    pe.export(MONTH, "drivers", fp, "เจ้าของ", AFTER, now=NOW)
    db.writes.clear()
    body, name, st = pe.export(MONTH, "drivers", fp, "สมชาย", AFTER, now=LATER)
    assert db.writes == [] and db.archive == [] and body[:2] == b"PK" and "(ร่าง)" not in name
    assert db.heads[MONTH]["answer"]["exports"]["drv"]["at"] == NOW.isoformat()                 # still the first hand-out's
    assert st["say"] == "ส่งออกแล้ว 29/11/2026 16:30 โดย เจ้าของ" and status()["say"] == st["say"]


def test_a_failed_write_never_leaves_the_record_before_short_of_lines(db, monkeypatch):
    pe.export(MONTH, "drivers", status()["fingerprint"], "เจ้าของ", AFTER, now=NOW)
    first = ([dict(r) for r in db.lines], dict(db.heads[MONTH]))
    db.src["base"] = ready_src(money=1200)
    insert = db.insert

    def broken(table, rows, **kw):
        if table == "pay_closing_lines":
            raise supabase.SupabaseError("insert pay_closing_lines failed: HTTP 500")
        return insert(table, rows, **kw)
    monkeypatch.setattr(supabase, "insert", broken)
    with pytest.raises(supabase.SupabaseError):
        pe.export(MONTH, "drivers", status()["fingerprint"], "สมชาย", AFTER, now=LATER)
    assert (db.lines, db.heads[MONTH]) == first and not [w for w in db.writes if w[0] == "delete" and w[2].get("employee_id") != "not.in.(D1)"]


def test_the_two_forms_exported_together_keep_both_records(db, monkeypatch):
    """Review, 29 Nov 2026: both downloads pressed together each read the month's row and wrote it back with its own form only."""
    import threading
    import time
    s = ready_src()
    s["employees"] += [emp("W1", "ช่าง ก")]
    s["rules"] += [rule("W1")]
    s["rates"] += [rate("W1")]
    out = built(s)
    for f in ("drv", "fac"):
        out["export"][f] = {**out["export"][f], "ok": True, "undone": [], "n": 0}
    select = db.select

    def slow(table, params=None):
        rows = select(table, params)
        time.sleep(0.05)                                  # the other request reads the row meanwhile
        return rows
    monkeypatch.setattr(supabase, "select", slow)
    errs = []

    def run(f):
        try:
            pc.record(MONTH, f, out, "เจ้าของ", now=NOW)
        except Exception as exc:                          # noqa: BLE001 -- said by the assert below
            errs.append(exc)
    ts = [threading.Thread(target=run, args=(f,)) for f in ("drv", "fac")]
    for t in ts:
        t.start()
    for t in ts:
        t.join()
    assert errs == [] and set(db.heads[MONTH]["answer"]["exports"]) == {"drv", "fac"} and set(db.heads[MONTH]["totals"]) == {"drv", "fac"}


def test_the_export_holds_the_lock_from_its_check_to_the_record(db, monkeypatch):
    import threading
    seen = []

    def apply(month, note=""):
        t = threading.Thread(target=lambda: seen.append(pc.LOCK.acquire(blocking=False)))
        t.start()
        t.join()
        return {"recorded": 0}
    monkeypatch.setattr(loans, "has_v23", lambda: True)
    monkeypatch.setattr(loans, "apply_month", apply)
    pe.export(MONTH, "drivers", status()["fingerprint"], "เจ้าของ", AFTER, now=NOW)
    assert seen == [False]                                # another export waits
    assert pc.LOCK.acquire(blocking=False)                # ... and the lock is free again after
    pc.LOCK.release()
