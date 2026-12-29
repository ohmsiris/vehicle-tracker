"""ไฟล์โอนธนาคาร (app/payroll_bank.py, schema_v151, owner 29 Dec 2026): the bank's transfer file from the pay page. Made-up people and
account numbers, fake databases only -- never the live one, never the bank's real file."""
import json
import re
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest
import xlrd
from fastapi.testclient import TestClient

from app import payroll as pw, payroll_bank as pb, payroll_export as px, supabase, users

ROOT = Path(__file__).resolve().parent.parent
TODAY = date(2026, 12, 30)
A1, A2, A3, PAYER = "9990000001", "0990000002", "9990000003", "9999999999"
HEADER = [[0, 10.0], [1, "H"], [2, "0001"], [6, "บริษัท ทดสอบ จำกัด"], [15, "006"], [17, "C"], [21, 0.0]]
LINE = [[0, 10.0], [1, "D"], [2, "0001"], [4, "DCR"], [5, "006"], [15, "N"], [16, PAYER], [19, "OUR"]]
SETUP = {"header": HEADER, "line": LINE, "file_start": "0010000test"}


def person(i, form, net, by="bank", **kw):
    return {"id": i, "code": kw.pop("code", f"SB-{i}"), "name": kw.pop("name", f"คน {i}"), "hold": kw.pop("hold", False),
            "money": {"form": form, "paid_by": by, "net": {"value": net}}}


def answer(people=None, ok=True, hq=False):
    people = people if people is not None else [
        person("k1", "kk", 5000), person("d1", "drv", 9000.5), person("f2", "fac", 3000), person("f1", "fac", 2000, code="SB-f1"),
        person("c", "fac", 700, "cash"), person("z", "drv", 0), person("h", "drv", 6000, hold=True)]
    forms = {f: {"totals": {"pay": {"bank": {"net": sum(p["money"]["net"]["value"] or 0 for p in people
                                                       if p["money"]["form"] == f and p["money"]["paid_by"] == "bank" and not p["hold"])}}}} for f in pb.FORM_ORDER}
    return {"ready": True, "month": "2026-12", "people": people, "forms": forms,
            "export": {f: {"ok": ok, "hq": hq, "n": 0 if ok else 2, "label": f, "fingerprint": f"fp-{f}"} for f in pb.FORM_ORDER}}


ACCOUNTS = {"f1": {"account": A1, "holder": "นางสาวหนึ่ง ทดสอบ"}, "f2": {"account": A2, "holder": ""}, "d1": {"account": A1, "holder": "นางสาวหนึ่ง ทดสอบ"},
            "k1": {"account": "999-000000-3", "holder": "MR. TEST"}}


def test_the_file_is_the_banks_cell_for_cell():
    rows = pb.file_rows(answer(), ACCOUNTS, {"f2": "นายคน f2"})
    assert [(r["account"], r["name"], r["baht"]) for r in rows] == [
        (A1, "นางสาวหนึ่ง ทดสอบ", 2000), (A2, "นายคน f2", 3000), (A1, "นางสาวหนึ่ง ทดสอบ", Decimal("9000.5")), (A3, "MR. TEST", 5000)]
    sh = xlrd.open_workbook(file_contents=pb.write(SETUP, rows, date(2027, 1, 1))).sheet_by_index(0)
    assert (sh.name, sh.nrows) == ("Sheet1", 5)
    cells = lambda r: {c: (sh.cell_type(r, c), sh.cell_value(r, c)) for c in range(sh.ncols) if sh.cell_type(r, c) not in (0, 6)}
    assert cells(0) == {**{c: (2 if isinstance(v, float) else 1, v) for c, v in HEADER}, 16: (1, "01012027"), 19: (1, "4"), 20: (1, "19000.50")}
    assert cells(2) == {**{c: (2 if isinstance(v, float) else 1, v) for c, v in LINE}, 3: (1, "2"), 8: (1, A2), 9: (1, "นายคน f2"), 17: (1, "01012027"), 26: (2, 3000.0)}
    assert pb.plain(Decimal("577297.0")) == "577297"


def test_reading_it_back_gives_the_same_and_a_wrong_file_is_refused():
    rows = pb.file_rows(answer(), ACCOUNTS, {})
    got = pb.read(pb.write(SETUP, rows, TODAY), "0010000test30122026 (1).xls")
    assert (got["header"], got["line"], got["file_start"], got["date"]) == (HEADER, LINE, "0010000test", "30122026")
    assert [r["account"] for r in got["rows"]] == [A1, A2, A1, A3]
    assert pb.digits(990000002.0) == A2 and pb.digits(9990000001.0) == A1 and not pb.good(pb.digits(12345.0))
    for bad in (b"", b"PK\x03\x04", b"\xd0\xcf\x11\xe0 broken"):
        with pytest.raises(pb.BankError, match="ไม่ใช่ไฟล์โอน"):
            pb.read(bad)
    import xlwt, io
    wb = xlwt.Workbook(); sh = wb.add_sheet("x")
    for c, v in ((1, "H"), (19, "2"), (20, "100")):
        sh.write(0, c, v)
    for c, v in ((1, "D"), (8, A1), (26, 100.0)):
        sh.write(1, c, v)
    buf = io.BytesIO(); wb.save(buf)
    with pytest.raises(pb.BankError, match="ไม่ตรงกับรายการ"):
        pb.read(buf.getvalue())


def test_what_stops_the_file_is_said_by_name_and_never_a_number():
    st = pb.status(answer(), ACCOUNTS, SETUP, [], TODAY)
    assert (st["ok"], st["people"], st["total"], st["date"]) == (True, 4, 19000.5, "2027-01-01")
    assert st["shared"] == [{"who": ["SB-f1 คน f1", "SB-d1 คน d1"], "holder": "นางสาวหนึ่ง ทดสอบ"}] and st["unnamed"] == ["SB-f2 คน f2"]
    short = {**ACCOUNTS, "k1": {"account": "99900", "holder": ""}}
    del short["d1"]
    st = pb.status(answer(), short, SETUP, [], TODAY)
    assert not st["ok"] and [m["who"] for m in st["missing"]] == ["SB-d1 คน d1", "SB-k1 คน k1"]
    assert not re.search(r"\d{5,}", json.dumps({**st, "date": "", "total": 0}, ensure_ascii=False))
    assert not pb.status(answer(ok=False), ACCOUNTS, SETUP, [], TODAY)["ok"] and not pb.status(answer(), ACCOUNTS, None, [], TODAY)["ok"]
    assert pb.status(answer(hq=True), ACCOUNTS, SETUP, [], TODAY) == {"show": False}
    odd = answer([person("f1", "fac", 100), person("n", "fac", 50, None)])
    assert pb.status(odd, ACCOUNTS, SETUP, [], TODAY)["unknown"] == ["SB-n คน n"]


def test_a_note_is_only_for_what_is_new_since_the_last_file():
    sent = {str(p["id"]): {"account_mark": pb.mark(ACCOUNTS[p["id"]]["account"]), "name": p["name"]} for p in pb.bank_people(answer())}
    said = lambda accounts, before: [pb.status(answer(), accounts, SETUP, [], TODAY, before)[k] for k in ("shared", "unnamed", "moved")]
    assert said(ACCOUNTS, sent) == [[], [], []]                                       # the same as last time: nothing to say
    assert [len(x) for x in said(ACCOUNTS, {})] == [1, 1, 0]                          # nothing sent yet: both notes
    assert [len(x) for x in said(ACCOUNTS, {k: v for k, v in sent.items() if k != "d1"})] == [1, 0, 0]       # one of the two is new
    moved = {**ACCOUNTS, "k1": {"account": A2, "holder": "MR. TEST"}}                 # an account changed to one another person has
    shared, unnamed, changed = said(moved, sent)
    assert [x["who"] for x in shared] == [["SB-f2 คน f2", "SB-k1 คน k1"]] and unnamed == [] and changed == ["SB-k1 คน k1"]
    assert said(ACCOUNTS, {**sent, "f2": {**sent["f2"], "name": "ชื่อเดิม"}})[1] == ["SB-f2 คน f2"]
    assert A1 not in json.dumps(sent)


def test_a_total_that_is_not_the_pages_makes_no_file():
    a = answer()
    a["forms"]["kk"]["totals"]["pay"]["bank"]["net"] += 1
    with pytest.raises(pb.BankError, match="ยอดรวมของไฟล์ไม่ตรง"):
        pb.file_rows(a, ACCOUNTS, {})


def test_last_months_file_fills_only_what_is_empty():
    rows = [{"account": A1, "name": "นางสาวหนึ่ง ทดสอบ"}, {"account": A2, "name": "นายสอง  ลองดู"}, {"account": A3, "name": "นายสาม แล้ว"}, {"account": "9990000009", "name": "นายเก่า ไปแล้ว"}]
    s = lambda i, name, account="", holder="": {"id": i, "code": i, "name": name, "account": account, "holder": holder}
    got = pb.compare(rows, [s("a", "คู่ ของหนึ่ง", A1), s("b", "สอง ลองดู"), s("c", "สาม แล้ว", "9990000008"), s("d", "ใหม่ มาก"), s("e", "หนึ่ง ทดสอบ", A1, "นางสาวหนึ่ง ทดสอบ")])
    assert got["fill"] == [{"id": "b", "who": "b สอง ลองดู", "holder": "นายสอง  ลองดู", "account": A2}]
    assert [n["id"] for n in got["names"]] == ["a"] and [x["id"] for x in got["differs"]] == ["c"] and [x["id"] for x in got["none"]] == ["d"]
    assert got["unknown"] == ["นายเก่า ไปแล้ว"]
    twins = pb.compare(rows, [s("b", "สอง ลองดู"), s("b2", "สอง ลองดู")])               # two of one name: never guessed
    assert not twins["fill"] and len(twins["none"]) == 2


@pytest.fixture
def live(monkeypatch):
    writes = []
    emps = [{"id": i, "code": f"SB-{i}", "prefix": "นาย", "full_name": f"คน {i}"} for i in ("f1", "f2", "d1", "k1")]
    db = {i: {**v, "paid_by": "bank"} for i, v in ACCOUNTS.items()}
    monkeypatch.setattr(pw, "load", lambda month, today, fresh=False: answer())
    monkeypatch.setattr(px, "bank_rows", lambda: db)
    monkeypatch.setattr(pb, "_setup", lambda: SETUP)
    monkeypatch.setattr(pb, "_files", lambda month: [])
    monkeypatch.setattr(supabase, "select_all", lambda table, params=None: emps)
    monkeypatch.setattr(supabase, "insert", lambda table, rows, **kw: writes.append((table, rows)) or rows)
    monkeypatch.setattr(supabase, "update", lambda table, match, values: writes.append((table, match, values)) or [1])
    return writes


FP = "fp-fac-fp-drv-fp-kk"


def test_the_export_checks_the_date_and_the_figures_he_saw(live):
    data, name = pb.export("2026-12", "2026-12-30", FP, "เจ้าของ", TODAY)
    assert name == "0010000test30122026.xls" and len(pb.read(data)["rows"]) == 4
    assert live[0] == ("pay_bank_files", [{"month": "2026-12", "pay_date": "2026-12-30", "people": 4, "total": 19000.5, "fingerprint": FP, "made_by": "เจ้าของ"}])
    assert live[1][0] == "pay_bank_sent" and {r["employee_id"]: r["account_mark"] for r in live[1][1]} == {i: pb.mark(ACCOUNTS[i]["account"]) for i in ACCOUNTS}
    assert len(live) == 2 and A1 not in json.dumps(live, default=str)
    with pytest.raises(pw.PayrollConflict):
        pb.export("2026-12", "2026-12-30", "old", "", TODAY)
    for bad in ("2026-12-29", "2027-06-01", "", None):
        with pytest.raises(pb.BankError, match="วันที่โอน"):
            pb.export("2026-12", bad, FP, "", TODAY)


def test_the_file_never_waits_for_the_notes(live, monkeypatch):
    first = pb.export("2026-12", "2026-12-30", FP, "", TODAY)[0]
    def broken(table, *a, **kw):
        if table == "pay_bank_sent":
            raise supabase.SupabaseError("down")
        return []
    monkeypatch.setattr(supabase, "insert", broken)
    assert pb.read(pb.export("2026-12", "2026-12-30", FP, "", TODAY)[0]) == pb.read(first)
    monkeypatch.setattr(supabase, "select_all", broken)
    assert pb._sent() == {} and pb.look("2026-12", TODAY)["shared"]


def test_an_upload_writes_only_on_save_and_never_over_an_account(live):
    data = pb.write(SETUP, pb.file_rows(answer(), ACCOUNTS, {"f2": "นายคน f2"}), TODAY)
    got = pb.upload(data, "0010000test01122026.xls", False, "")
    assert live == [] and [n["who"] for n in got["names"]] == ["SB-f2 คน f2"] and A2 not in json.dumps(got)
    pb.upload(data, "0010000test01122026.xls", True, "เจ้าของ")
    assert live[0] == ("employee_pay_rules", {"employee_id": "eq.f2"}, {"bank_account_name": "นายคน f2"})
    assert live[1][0] == "pay_bank_setup" and live[1][1][0]["file_start"] == "0010000test"
    live.clear()
    px.fill_bank("x", A1, "ชื่อ")
    assert "bank_account.is.null" in live[0][1]["or"]


def test_only_the_owner(monkeypatch):
    from app import main
    old = main.settings.app_token
    object.__setattr__(main.settings, "app_token", "own-code")
    monkeypatch.setattr(users, "session_user", lambda t: {"name": "ออฟฟิศ", "menus": ["payroll"]})
    monkeypatch.setattr(users, "is_owner_user", lambda u: False)
    try:
        c = TestClient(main.app)
        h = {"X-App-Token": "u_staff"}
        assert c.get("/api/payroll/bank?month=2026-12", headers=h).status_code == 403
        assert c.post("/api/payroll/bank/export", json={}, headers=h).status_code == 403
        assert c.post("/api/payroll/bank/template", files={"file": ("a.xls", b"x")}, headers=h).status_code == 403
    finally:
        object.__setattr__(main.settings, "app_token", old)


def test_the_schema_file():
    sql = "".join((ROOT / f"schema_v{n}.sql").read_text(encoding="utf-8") for n in (151, 153))
    for t in ("pay_bank_setup", "pay_bank_files", "pay_bank_sent"):
        assert f"alter table {t} enable row level security" in sql


def test_the_cards_words(tmp_path):
    from tests import test_payroll_page as page
    if page.NODE is None:
        pytest.skip("Node is not installed")
    js = (ROOT / "static" / "paytransfer.js").read_text(encoding="utf-8")
    see = lambda st: page.run(js.split("function pwTransferBox")[0] + "\npwBankView(DATA)", st, tmp_path)
    made = [{"pay_date": "2026-12-30", "people": 4, "total": "19000.50", "fingerprint": "x", "made_by": "", "made_at": "2026-12-30T01:00:00+00:00"}]
    short = {**ACCOUNTS, "k1": {}}
    got = see(pb.status(answer(ok=False), short, SETUP, made, TODAY))
    assert not got["ok"] and got["tone"] == "miss" and got["changed"] and "19,000.50" in got["sum"] and "30/12/2026" in got["say"]
    assert [x["text"] for x in got["stops"]][3:] == ["ยังไม่มีเลขบัญชี"]
    first = see(pb.status(answer(ok=False), short, None, [], TODAY))          # before the bank's file is in: one step, nothing red
    assert (first["stops"], first["tone"], first["unnamed"], first["first"], first["ok"]) == ([], "", [], ["SB-k1 คน k1"], False)
    ready = see(pb.status(answer(), ACCOUNTS, SETUP, [], TODAY))
    assert ready["ok"] and ready["unnamed"] == ["SB-f2 คน f2"] and len(ready["notes"]) == len(first["notes"]) == 1
    sent = {i: {"account_mark": pb.mark(a["account"]), "name": f"คน {i}"} for i, a in ACCOUNTS.items()}
    quiet = see(pb.status(answer(), ACCOUNTS, SETUP, made, TODAY, sent))
    assert quiet["ok"] and quiet["notes"] == quiet["unnamed"] == []
    sent["k1"]["account_mark"] = "x"
    assert see(pb.status(answer(), ACCOUNTS, SETUP, made, TODAY, sent))["notes"] == ["SB-k1 คน k1 — เลขบัญชีเปลี่ยนจากไฟล์ครั้งก่อน"]
