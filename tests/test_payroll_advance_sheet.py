"""เบิกกลางเดือน on the pay page (owner, 7 Dec 2026): the bookkeeper's page (app/advances.py, schema_v112.sql) is its สระบุรี form's
source of เบิกล่วงหน้า -- the drivers' sheet as it stands, the FOH sheet once CONFIRMED; the drop box's list is then only a cross-check.
No such sheet: exactly as before."""
import httpx
import pytest

from app import payroll as pw
from tests.test_payroll import (DRIVERS, MONTH, SAID, TODAY, advance_src, box, drew, emp, factory_pages, file, kind, one, page, prev, rate,
                                rule, src)

FAC = "ตามหน้าเบิกกลางเดือน (ช่าง / ออฟฟิศ / ฝ่ายผลิต)"
DRV = "ตามหน้าเบิกกลางเดือน (พนักงานขับรถ)"


def sheets(fac=None, drv=None, unsure=()):
    """The sheets as the loader gives them: {employee id: amount or None} per form (None = no sheet of that form the pay page uses: no
    drivers' sheet at all, or the FOH sheet not confirmed -- the loader's choice, tested in the loader's tests below)."""
    heads, rows = [], []
    for i, (form, amounts) in enumerate((("fac", fac), ("drv", drv)), start=1):
        if amounts is not None:
            confirmed = form == "fac"                    # as they come: the FOH sheet confirmed, the drivers' one never
            heads.append({"id": i, "form": form, "status": "confirmed" if confirmed else "draft", "confirmed_by": "บัญชี" if confirmed else None,
                          "confirmed_at": "2026-11-15T03:00:00+00:00" if confirmed else None})
            rows += [{"sheet_id": i, "employee_id": pid, "code": pid, "name": "x", "amount": a, "unsure": pid in unsure} for pid, a in amounts.items()]
    return pw.sheet_amounts(heads, rows)


def cells(out):
    return {p["code"]: p["cells"]["advance"] for p in out["people"]}


# --------------------------------------------------------------------------------------------- the rows, pure
def test_the_sheets_rows_become_amounts_per_person():
    heads = [{"id": 7, "form": "fac", "confirmed_by": "บัญชี", "confirmed_at": "2026-11-15T03:00:00+00:00"},
             {"id": 8, "form": "xx", "confirmed_by": "x", "confirmed_at": None}]                      # no such form on the page: nothing
    rows = [{"sheet_id": 7, "employee_id": "A", "amount": 3000}, {"sheet_id": 7, "employee_id": "B", "amount": None},
            {"sheet_id": 7, "employee_id": "C", "amount": "8000.00"}, {"sheet_id": 7, "employee_id": "D", "amount": 0},
            {"sheet_id": 7, "employee_id": None, "amount": 3000},                                     # the person was deleted: in the total only
            {"sheet_id": 8, "employee_id": "E", "amount": 3000}, {"sheet_id": 99, "employee_id": "F", "amount": 3000}]
    got = pw.sheet_amounts(heads, rows)
    assert list(got) == ["fac"]
    assert got["fac"]["amounts"] == {"A": 3000, "B": None, "C": 8000, "D": None}
    assert (got["fac"]["people"], got["fac"]["total"], got["fac"]["by"], got["fac"]["id"]) == (3, 14000, "บัญชี", 7)
    assert pw.sheet_amounts([], []) == {} and pw.sheet_amounts(None, None) == {}


# --------------------------------------------------------------------------------------------- no confirmed sheet: nothing changes
@pytest.mark.parametrize("given", [{}, pw.ABSENT, "missing"])
def test_without_a_confirmed_sheet_the_page_is_as_before(given):
    base = advance_src(factory_pages())
    before = pw.build(base, MONTH, TODAY)
    s = dict(base) if given == "missing" else {**base, "advance_sheets": given}
    after = pw.build(s, MONTH, TODAY)
    assert cells(after) == cells(before)
    assert after["files"] == before["files"] and after["kinds"] == before["kinds"] and after["decisions"] == before["decisions"]
    assert after["people"] == before["people"]


# --------------------------------------------------------------------------------------------- a confirmed sheet is the source
def test_a_confirmed_sheet_gives_the_advance(monkeypatch):
    people = [emp("SB-FR001"), emp("SB-FR002"), emp("SB-FR003"), emp("SB-FR004"), emp("SB-PD001", position="พนักงานขับรถ")]
    prevs = [prev(p["id"], {"advance": 3000}) for p in people]
    s = src(employees=people, rules=[rule(p["id"], "DRV-F" if "PD" in p["id"] else "DAY") for p in people], rates=[rate(p["id"]) for p in people],
            pay_prev=prevs, advance_sheets=sheets(fac={"SB-FR001": 3000, "SB-FR002": None, "SB-FR004": 8000}))
    out = pw.build(s, MONTH, TODAY)
    c = cells(out)
    assert c["SB-FR001"] == {"state": "ok", "value": 3000, "text": "3,000", "note": FAC}
    assert c["SB-FR002"] == {"state": "ok", "value": 0, "text": "0", "note": f"{FAC} — ไม่ได้เบิก · เดือนก่อน 3,000"}       # on it, nothing written
    assert c["SB-FR004"] == {"state": "ok", "value": 8000, "text": "8,000", "note": f"{FAC} · เดือนก่อน 3,000"}
    # on no sheet of his confirmed form (taken on after it was built): as before, and said
    assert c["SB-FR003"] == {"state": "carry", "value": 3000, "text": "3,000",
                             "note": "ตามใบ HQ 10/2026 · รอรายชื่อเบิกจากเจ้าของ · ไม่มีชื่อในหน้าเบิกกลางเดือน (ช่าง / ออฟฟิศ / ฝ่ายผลิต)"}
    # no drivers' sheet for the pay page: the drivers are as before, with nothing added
    assert c["SB-PD001"] == {"state": "carry", "value": 3000, "text": "3,000", "note": "ตามใบ HQ 10/2026 · รอรายชื่อเบิกจากเจ้าของ"}
    assert kind(out, "advance")["source"] == "หน้าเบิกกลางเดือน — สระบุรี: ช่าง / ออฟฟิศ / ฝ่ายผลิต (ยืนยันแล้ว) 2 คน 11,000"
    f = file(out, "advance_list")
    assert (f["state"], f["summary"]) == ("warn", "สระบุรี ใช้หน้าเบิกกลางเดือน: ช่าง / ออฟฟิศ / ฝ่ายผลิต (ยืนยันแล้ว) 2 คน 11,000 บาท"
                                          " · ยังไม่มีใบที่ใช้ได้ (ใบคนขับยังไม่เปิด / ใบช่างยังไม่ยืนยัน): พนักงานขับรถ · ยังไม่มี: แก่งคอย")
    # both forms confirmed: สระบุรี's part of the line is done, with no drop-box file at all (แก่งคอย set aside here, to see it alone)
    monkeypatch.setattr(pw, "HOLD_BRANCHES", ("แก่งคอย",))
    s["advance_sheets"] = sheets(fac={"SB-FR001": 3000, "SB-FR002": None, "SB-FR003": None, "SB-FR004": 8000}, drv={"SB-PD001": 3000})
    out = pw.build(s, MONTH, TODAY)
    assert cells(out)["SB-PD001"] == {"state": "ok", "value": 3000, "text": "3,000", "note": DRV}
    assert all(c["state"] == "ok" for c in cells(out).values())
    f = file(out, "advance_list")
    assert (f["state"], f["summary"]) == ("ok", "สระบุรี ใช้หน้าเบิกกลางเดือน: พนักงานขับรถ (ตามที่ติ๊กไว้) 1 คน 3,000 บาท, ช่าง / ออฟฟิศ / ฝ่ายผลิต (ยืนยันแล้ว)"
                                        " 2 คน 11,000 บาท · แก่งคอยพักไว้ก่อน")
    assert not any("เบิกล่วงหน้า" in d["title"] for d in out["decisions"])
    # the money takes the sheet's figure
    assert one(out, "SB-FR004")["money"]["items"]["advance"]["value"] == 8000


def test_a_person_on_the_other_forms_sheet_counts_only_when_that_sheet_is_confirmed():
    # on the CONFIRMED FOH sheet while the pay page thinks driver: his row is his row
    people = [emp("SB-PD001", position="พนักงานขับรถ")]
    s = src(employees=people, rules=[rule("SB-PD001", "DRV-F")], rates=[rate("SB-PD001")], advance_sheets=sheets(fac={"SB-PD001": 2000}))
    assert cells(pw.build(s, MONTH, TODAY))["SB-PD001"] == {"state": "ok", "value": 2000, "text": "2,000", "note": FAC}
    # ... but a row left on the drivers' DRAFT (the page's own 3,000, never checked: he was moved to the FOH list) is not his advance
    people = [emp("SB-FR001")]
    s = src(employees=people, rules=[rule("SB-FR001")], rates=[rate("SB-FR001")], advance_sheets=sheets(drv={"SB-FR001": 3000}))
    c = cells(pw.build(s, MONTH, TODAY))["SB-FR001"]
    assert c["value"] != 3000 or c["note"] != DRV
    assert "หน้าเบิกกลางเดือน" not in c["note"]


def test_a_row_still_to_check_is_not_green():
    # a scanned driver amount the page marked unsure (e.g. "300" for 3,000), or one no one could have typed: amber, said where to fix
    people = [emp("SB-PD001", position="พนักงานขับรถ"), emp("SB-PD002", position="พนักงานขับรถ"), emp("SB-PD003", position="พนักงานขับรถ")]
    s = src(employees=people, rules=[rule(p["id"], "DRV-F") for p in people], rates=[rate(p["id"]) for p in people],
            advance_sheets=sheets(drv={"SB-PD001": 300, "SB-PD002": 3000, "SB-PD003": 90000}, unsure=("SB-PD001",)))
    c = cells(pw.build(s, MONTH, TODAY))
    assert c["SB-PD001"]["state"] == "carry" and c["SB-PD001"]["value"] == 300 and "ยังต้องตรวจ" in c["SB-PD001"]["note"]
    assert c["SB-PD002"] == {"state": "ok", "value": 3000, "text": "3,000", "note": DRV}
    assert c["SB-PD003"]["state"] == "carry" and "ยังต้องตรวจ" in c["SB-PD003"]["note"]


def test_his_own_forms_sheet_counts_when_he_is_on_both():
    # his form changed while the page's drafts were open: a row on each sheet -- the one of his own form is his เบิกล่วงหน้า
    people = [emp("SB-FR001"), emp("SB-PD001", position="พนักงานขับรถ")]
    s = src(employees=people, rules=[rule("SB-FR001", "DAY"), rule("SB-PD001", "DRV-F")], rates=[rate(p["id"]) for p in people],
            advance_sheets=sheets(fac={"SB-FR001": 2000, "SB-PD001": 5000}, drv={"SB-FR001": 3000, "SB-PD001": 3000}))
    c = cells(pw.build(s, MONTH, TODAY))
    assert c["SB-FR001"] == {"state": "ok", "value": 2000, "text": "2,000", "note": FAC}
    assert c["SB-PD001"] == {"state": "ok", "value": 3000, "text": "3,000", "note": DRV}


def test_a_cell_from_a_sheet_links_to_that_sheet_and_the_money_says_where_it_came_from():
    people = [emp("SB-FR001"), emp("SB-FR002")]
    s = src(employees=people, rules=[rule(p["id"], "DAY") for p in people], rates=[rate(p["id"]) for p in people],
            pay_prev=[prev(p["id"], {"advance": 3000}) for p in people], advance_sheets=sheets(fac={"SB-FR001": 3000}))
    out = pw.build(s, MONTH, TODAY)
    on, off = one(out, "SB-FR001"), one(out, "SB-FR002")
    assert on["go"]["advance"][0] == {"to": "advances", "form": "fac"}
    assert not any(r.get("to") == "advances" for r in off["go"]["advance"])          # not on the sheet: the drop box, as before
    assert on["money"]["items"]["advance"]["src"] == "หน้าเบิกกลางเดือน (ยืนยันแล้ว)"
    assert off["money"]["items"]["advance"]["src"] == pw.TITLES_SOURCE["advance"]
    assert pw.TITLES_SOURCE["advance"].startswith("หน้าเบิกกลางเดือน ของสระบุรี") and "ใช้ตรวจเทียบ" in pw.TITLES_SOURCE["advance"]
    # a driver's advance from the drivers' sheet (never confirmed) says so
    d = [emp("SB-PD001", position="พนักงานขับรถ")]
    out = pw.build(src(employees=d, rules=[rule("SB-PD001", "DRV-F")], rates=[rate("SB-PD001")], advance_sheets=sheets(drv={"SB-PD001": 3000})), MONTH, TODAY)
    assert one(out, "SB-PD001")["money"]["items"]["advance"]["src"] == "หน้าเบิกกลางเดือน (ใบคนขับ)"
    assert not any(k.startswith("_") for p in out["people"] for k in p)                # the private mark stays private


def test_the_drop_box_list_only_cross_checks():
    # the drop box's list: 001 3,000 · 002 5,000 · 004 unsure 3,000 · 005 2,000 · 006 3,000 · 008 3,000 (complete, 19,000)
    fac = {f"SB-FR00{i}": 3000 for i in (1, 4, 6, 8)} | {"SB-FR002": None, "SB-FR003": 3000, "SB-FR005": 2000, "SB-FR007": None, "SB-FR009": None}
    out = pw.build(advance_src(factory_pages(), advance_sheets=sheets(fac=fac)), MONTH, TODAY)
    c = cells(out)
    assert c["SB-FR001"] == {"state": "ok", "value": 3000, "text": "3,000", "note": FAC}                       # the same on both
    assert c["SB-FR004"] == {"state": "ok", "value": 3000, "text": "3,000", "note": FAC}                       # its unsure line does not matter
    # the paper in the drop box says 5,000; the sheet says nothing drawn: the sheet's 0, amber, never 5,000 nor both
    assert c["SB-FR002"] == {"state": "carry", "value": 0, "text": "0",
                             "note": f"{FAC} — ไม่ได้เบิก · ใบเบิกในกล่องรับไฟล์ ({SAID[len('ตามใบเบิกกลางเดือน '):]}) เขียน 5,000 ไม่ตรงกัน — ต้องตรวจ · เดือนก่อน 3,000"}
    # on no line of a complete list, yet 3,000 on the sheet
    assert c["SB-FR003"]["state"] == "carry" and c["SB-FR003"]["value"] == 3000 and "เขียน ไม่ได้เบิก ไม่ตรงกัน — ต้องตรวจ" in c["SB-FR003"]["note"]
    assert c["SB-FR007"] == {"state": "ok", "value": 0, "text": "0", "note": f"{FAC} — ไม่ได้เบิก"}
    k = kind(out, "advance")
    assert (k["carry"], k["state"]) == (2, "warn")
    assert k["source"].startswith("หน้าเบิกกลางเดือน — สระบุรี: ช่าง / ออฟฟิศ / ฝ่ายผลิต (ยืนยันแล้ว) 6 คน 17,000 · ใบเบิกกลางเดือนที่อ่านจากกล่องรับไฟล์")
    d = next(d for d in out["decisions"] if d["wait"])
    assert d["title"] == "เบิกล่วงหน้า: รอเจ้าของตรวจกับใบเบิก" and "SB-FR002" in d["detail"] and "SB-FR003" in d["detail"]
    f = file(out, "advance_list")                                    # only one form confirmed: the drop box's words stay beside it
    assert f["summary"].startswith("สระบุรี ใช้หน้าเบิกกลางเดือน: ช่าง / ออฟฟิศ / ฝ่ายผลิต (ยืนยันแล้ว) 6 คน 17,000 บาท"
                                   " · ยังไม่มีใบที่ใช้ได้ (ใบคนขับยังไม่เปิด / ใบช่างยังไม่ยืนยัน): พนักงานขับรถ · อ่านแล้ว 6 คน 19,000 บาท")
    # a drop-box list that cannot be confirmed complete says nothing about someone on no line of it: no cross-check for him
    out = pw.build(advance_src(factory_pages(last_total=22000), advance_sheets=sheets(fac=fac)), MONTH, TODAY)
    assert cells(out)["SB-FR003"] == {"state": "ok", "value": 3000, "text": "3,000", "note": FAC}
    # the drivers' list says nothing about the factory's people either
    drivers_only = [page(7, [drew("นาย ก SB-PD001")], DRIVERS, total=3000)]
    out = pw.build(advance_src(drivers_only, advance_sheets=sheets(fac=fac)), MONTH, TODAY)
    assert cells(out)["SB-FR003"] == {"state": "ok", "value": 3000, "text": "3,000", "note": FAC}


def test_a_month_hq_worked_out_and_another_branch_are_untouched():
    people = [emp("SB-FR001"), emp("SB-KK001", branch="แก่งคอย")]
    kk = box([page(6, [drew("SB-KK001 นายสายัณต์ พวนกิ่ง", 2000)], "บันทึกการทำงาน+เบิกกลางเดือน (แก่งคอย)", total=2000)], fid="k1", branch="แก่งคอย")
    # an id of แก่งคอย on a สระบุรี sheet (it cannot be, but if it were) changes nothing for him
    s = advance_src(None, people, [prev("SB-FR001", {"advance": 1500}, month=MONTH)], advance_files=[kk],
                    advance_sheets=sheets(fac={"SB-FR001": 3000, "SB-KK001": 9000}))
    out = pw.build(s, MONTH, TODAY)
    assert cells(out)["SB-FR001"]["note"] == "ตามใบ HQ 11/2026 (HQ คิดงวดนี้แล้ว)"                                 # HQ's own figure stands
    assert cells(out)["SB-KK001"]["value"] == 2000 and cells(out)["SB-KK001"]["note"].startswith("ตามใบเบิกกลางเดือน [KK]")


# --------------------------------------------------------------------------------------------- the loader
def test_which_sheets_count_for_pay():
    # owner, 7 Dec 2026: the drivers' sheet counts as it stands (never confirmed); the FOH sheet only once confirmed
    assert pw.counts_for_pay({"form": "drv", "status": "draft"}) and pw.counts_for_pay({"form": "drv", "status": "confirmed"})
    assert pw.counts_for_pay({"form": "drv"})
    assert pw.counts_for_pay({"form": "fac", "status": "confirmed"})
    assert not pw.counts_for_pay({"form": "fac", "status": "draft"}) and not pw.counts_for_pay({"form": "fac"})


def loader(monkeypatch, heads, rows):
    """pw._read over a fake database that answers every advance_sheets read with heads (as the table has them, any status) and
    advance_rows with the rows of the sheets asked for. Returns what was asked."""
    from app import supabase
    seen = []

    def fake(table, params=None, page=1000):
        seen.append((table, params))
        if table == "advance_rows":
            ids = params["sheet_id"][len("in.("):-1].split(",")
            return [r for r in rows if str(r["sheet_id"]) in ids]
        return {"employees": [emp("SB-FR001"), emp("SB-PD001", position="พนักงานขับรถ")], "advance_sheets": heads}.get(table, [])
    monkeypatch.setattr(supabase, "select_all", fake)
    return seen


def head(i, form, status):
    confirmed = status == "confirmed"
    return {"id": i, "branch": pw.SHEET_BRANCHES.get(form, "สระบุรี"), "form": form, "status": status, "confirmed_by": "บัญชี" if confirmed else None,
            "confirmed_at": "2026-11-15T03:00:00+00:00" if confirmed else None}


ROWS = [{"sheet_id": 4, "employee_id": "SB-FR001", "code": "SB-FR001", "name": "x", "amount": 3000},
        {"sheet_id": 5, "employee_id": "SB-PD001", "code": "SB-PD001", "name": "y", "amount": 2000}]


def test_the_loader_reads_the_branchs_sheets_and_keeps_those_that_count(monkeypatch):
    heads = [head(4, "fac", "confirmed"), head(5, "drv", "draft")]
    seen = loader(monkeypatch, heads, ROWS)
    s = pw._read(MONTH)
    assert s["failed"] == [] and set(s["advance_sheets"]) == {"fac", "drv"}
    assert s["advance_sheets"]["fac"]["amounts"] == {"SB-FR001": 3000} and s["advance_sheets"]["drv"]["amounts"] == {"SB-PD001": 2000}
    asked = {t: p for t, p in seen if t.startswith("advance_")}
    # every sheet of the month and branch, whatever its status: which count is decided here (counts_for_pay), not by the database
    assert asked["advance_sheets"] == {"select": "id,branch,form,status,confirmed_by,confirmed_at", "month": "eq.2026-11",
                                       "branch": "in.(สระบุรี,แก่งคอย)", "order": "id.asc"}
    assert asked["advance_rows"] == {"select": "id,sheet_id,employee_id,code,name,amount,unsure,paper_ok", "sheet_id": "in.(4,5)", "order": "sheet_id.asc,id.asc"}
    c = {p["code"]: p["cells"]["advance"] for p in pw.build(s, MONTH, TODAY)["people"]}
    assert (c["SB-FR001"]["value"], c["SB-FR001"]["note"]) == (3000, FAC)
    assert (c["SB-PD001"]["value"], c["SB-PD001"]["note"]) == (2000, DRV)              # a draft drivers' sheet: used as it stands


def test_the_loader_uses_a_drivers_draft_and_never_a_foh_draft(monkeypatch):
    heads = [head(4, "fac", "draft"), head(5, "drv", "draft")]
    seen = loader(monkeypatch, heads, ROWS)
    s = pw._read(MONTH)
    assert list(s["advance_sheets"]) == ["drv"] and s["advance_sheets"]["drv"]["amounts"] == {"SB-PD001": 2000}
    assert next(p for t, p in seen if t == "advance_rows")["sheet_id"] == "in.(5)"       # the FOH draft's rows are not even read
    c = {p["code"]: p["cells"]["advance"] for p in pw.build(s, MONTH, TODAY)["people"]}
    assert c["SB-PD001"]["note"] == DRV and c["SB-PD001"]["value"] == 2000
    # the FOH draft says nothing for him: as with no sheet at all (no drop box, no HQ sheet here)
    assert c["SB-FR001"] == {"state": "miss", "value": None, "text": "", "note": "ไม่มีใบ HQ ของ 5 เดือนล่าสุดให้ใช้เป็นค่าแทน"}
    # the FOH sheet confirmed: now it is his source
    heads[0] = head(4, "fac", "confirmed")
    loader(monkeypatch, heads, ROWS)
    s = pw._read(MONTH)
    assert set(s["advance_sheets"]) == {"fac", "drv"}
    assert one(pw.build(s, MONTH, TODAY), "SB-FR001")["cells"]["advance"] == {"state": "ok", "value": 3000, "text": "3,000", "note": FAC}
    # a FOH sheet the owner reopened (draft again) is no source again
    heads[0] = head(4, "fac", "draft")
    loader(monkeypatch, heads, ROWS)
    assert list(pw._read(MONTH)["advance_sheets"]) == ["drv"]


def test_the_loader_asks_no_rows_when_no_sheet_counts(monkeypatch):
    for heads in ([], [head(4, "fac", "draft")], [head(4, "fac", "draft"), head(6, "xx", "confirmed")],
                  [{**head(5, "drv", "draft"), "branch": "แก่งคอย"}]):                  # a sheet of a form not of its branch: never
        seen = loader(monkeypatch, heads, ROWS)
        assert pw._read(MONTH)["advance_sheets"] == {} and not any(t == "advance_rows" for t, _ in seen)


def test_the_loader_before_the_schema_and_when_it_fails(monkeypatch):
    from app import supabase

    def no_table(table, params=None, page=1000):
        if table == "advance_sheets":
            raise supabase.SupabaseError('select advance_sheets failed: HTTP 404 {"code":"PGRST205"}')
        return [emp("SB-FR001")] if table == "employees" else []
    monkeypatch.setattr(supabase, "select_all", no_table)
    s = pw._read(MONTH)
    assert s["failed"] == [] and s["advance_sheets"] == pw.ABSENT                # schema_v112.sql not run: not a failure, as before
    assert one(pw.build(s, MONTH, TODAY), "SB-FR001")["cells"]["advance"]["note"] == "ไม่มีใบ HQ ของ 5 เดือนล่าสุดให้ใช้เป็นค่าแทน"

    for boom in (supabase.SupabaseError("select failed: HTTP 503 upstream"), httpx.ReadTimeout("slow")):
        def down(table, params=None, page=1000, boom=boom):
            if table == "advance_rows":
                raise boom
            if table == "advance_sheets":
                return [{"id": 1, "branch": "สระบุรี", "form": "drv", "confirmed_by": "", "confirmed_at": None}]
            return [emp("SB-FR001")] if table == "employees" else []
        monkeypatch.setattr(supabase, "select_all", down)
        s = pw._read(MONTH)
        assert s["failed"] == ["หน้าเบิกกลางเดือน"] and s["advance_sheets"] is None        # named: it holds the export, like any source
        out = pw.build(s, MONTH, TODAY)
        assert out["failed"] == ["หน้าเบิกกลางเดือน"] and one(out, "SB-FR001")["cells"]["advance"]["state"] == "miss"


# --------------------------------------------------------------------------------------------- แก่งคอย's sheet (owner, 8 Dec 2026)
KK = "ตามหน้าเบิกกลางเดือน (แก่งคอย)"
KK_TITLE = "บันทึกการทำงาน+เบิกกลางเดือน (แก่งคอย)"


def kk_sheets(kk, fac=None, drv=None):
    """sheets(), with แก่งคอย's sheet: like the drivers', never confirmed and counting as it stands."""
    out = sheets(fac=fac, drv=drv)
    out.update(pw.sheet_amounts([{"id": 9, "form": "kk", "status": "draft", "confirmed_by": None, "confirmed_at": None}],
                                [{"sheet_id": 9, "employee_id": pid, "amount": a, "unsure": False} for pid, a in kk.items()]))
    return out


def test_kk_sheet_gives_the_advance_of_kaeng_khoi_as_it_stands():
    people = [emp("SB-KK001", branch="แก่งคอย"), emp("SB-KK002", branch="แก่งคอย"), emp("SB-KK003", branch="แก่งคอย"), emp("SB-FR001")]
    s = src(employees=people, rules=[rule(p["id"], "KK-PROD" if "KK" in p["id"] else "DAY") for p in people], rates=[rate(p["id"]) for p in people],
            pay_prev=[prev(p["id"], {"advance": 3000}) for p in people],
            advance_sheets=kk_sheets({"SB-KK001": 3000, "SB-KK002": None, "SB-FR001": 9000}))
    out = pw.build(s, MONTH, TODAY)
    c = cells(out)
    assert c["SB-KK001"] == {"state": "ok", "value": 3000, "text": "3,000", "note": KK}
    assert c["SB-KK002"] == {"state": "ok", "value": 0, "text": "0", "note": f"{KK} — ไม่ได้เบิก · เดือนก่อน 3,000"}          # unticked: 0
    # on no row of it (taken on after it was built): as before, and said
    assert c["SB-KK003"]["value"] == 3000 and c["SB-KK003"]["note"].endswith("ไม่มีชื่อในหน้าเบิกกลางเดือน (แก่งคอย)")
    # a สระบุรี person is never paid from แก่งคอย's sheet (even with a row there): as before
    assert "หน้าเบิกกลางเดือน" not in c["SB-FR001"]["note"] and c["SB-FR001"]["value"] == 3000
    assert one(out, "SB-KK001")["go"]["advance"][0] == {"to": "advances", "form": "kk"}
    assert one(out, "SB-KK001")["money"]["items"]["advance"]["src"] == "หน้าเบิกกลางเดือน (ใบแก่งคอย)"
    assert kind(out, "advance")["source"] == "หน้าเบิกกลางเดือน — แก่งคอย (ตามที่ติ๊กไว้) 2 คน 12,000"          # the sheet's own count and total
    f = file(out, "advance_list")
    # แก่งคอย's part is done by its one sheet; สระบุรี (no sheet, no drop-box file here) as before
    assert (f["state"], f["summary"]) == ("warn", "แก่งคอย ใช้หน้าเบิกกลางเดือน: แก่งคอย (ตามที่ติ๊กไว้) 2 คน 12,000 บาท · ยังไม่มี: สระบุรี")


def test_kk_sheet_beside_saraburis_sheets_changes_nothing_for_saraburi():
    people = [emp("SB-FR001"), emp("SB-PD001", position="พนักงานขับรถ"), emp("SB-KK001", branch="แก่งคอย")]
    base = src(employees=people, rules=[rule("SB-FR001"), rule("SB-PD001", "DRV-F"), rule("SB-KK001", "KK-PROD")], rates=[rate(p["id"]) for p in people],
               pay_prev=[prev(p["id"], {"advance": 3000}) for p in people], advance_sheets=sheets(fac={"SB-FR001": 2000}, drv={"SB-PD001": 3000}))
    before = cells(pw.build(base, MONTH, TODAY))
    after_out = pw.build({**base, "advance_sheets": kk_sheets({"SB-KK001": 3000}, fac={"SB-FR001": 2000}, drv={"SB-PD001": 3000})}, MONTH, TODAY)
    after = cells(after_out)
    assert after["SB-FR001"] == before["SB-FR001"] == {"state": "ok", "value": 2000, "text": "2,000", "note": f"{FAC} · เดือนก่อน 3,000"}
    assert after["SB-PD001"] == before["SB-PD001"] == {"state": "ok", "value": 3000, "text": "3,000", "note": DRV}
    assert after["SB-KK001"] == {"state": "ok", "value": 3000, "text": "3,000", "note": KK} != before["SB-KK001"]
    assert kind(after_out, "advance")["source"] == ("หน้าเบิกกลางเดือน — สระบุรี: พนักงานขับรถ (ตามที่ติ๊กไว้) 1 คน 3,000, ช่าง / ออฟฟิศ / ฝ่ายผลิต"
                                                   " (ยืนยันแล้ว) 1 คน 2,000 · แก่งคอย (ตามที่ติ๊กไว้) 1 คน 3,000")
    f = file(after_out, "advance_list")
    assert f["state"] == "ok" and f["summary"] == ("สระบุรี ใช้หน้าเบิกกลางเดือน: พนักงานขับรถ (ตามที่ติ๊กไว้) 1 คน 3,000 บาท, ช่าง / ออฟฟิศ / ฝ่ายผลิต (ยืนยันแล้ว)"
                                                   " 1 คน 2,000 บาท · แก่งคอย ใช้หน้าเบิกกลางเดือน: แก่งคอย (ตามที่ติ๊กไว้) 1 คน 3,000 บาท")


def test_kk_sheet_is_cross_checked_by_kaeng_khois_own_paper_in_the_drop_box():
    people = [emp("SB-KK001", branch="แก่งคอย"), emp("SB-KK002", branch="แก่งคอย")]
    paper = box([page(6, [drew("SB-KK001 นายสายัณต์ พวนกิ่ง", 2000), drew("SB-KK002 นายสอง", 3000)], KK_TITLE, total=5000)], fid="k1", branch="แก่งคอย")
    s = advance_src(None, people, [], advance_files=[paper], advance_sheets=kk_sheets({"SB-KK001": 3000, "SB-KK002": 3000}))
    c = cells(pw.build(s, MONTH, TODAY))
    assert c["SB-KK002"] == {"state": "ok", "value": 3000, "text": "3,000", "note": KK}                       # the same on both
    assert c["SB-KK001"]["state"] == "carry" and c["SB-KK001"]["value"] == 3000                              # the sheet's, never both
    assert "เขียน 2,000 ไม่ตรงกัน — ต้องตรวจ" in c["SB-KK001"]["note"]


def test_the_loader_takes_kaeng_khois_sheet_as_it_stands(monkeypatch):
    heads = [head(4, "fac", "draft"), head(5, "drv", "draft"), head(6, "kk", "draft")]
    rows = ROWS + [{"sheet_id": 6, "employee_id": "SB-KK001", "code": "SB-KK001", "name": "z", "amount": 3000}]
    assert pw.counts_for_pay({"form": "kk", "status": "draft"}) and pw.counts_for_pay({"form": "kk"})
    seen = loader(monkeypatch, heads, rows)
    s = pw._read(MONTH)
    assert set(s["advance_sheets"]) == {"drv", "kk"} and s["advance_sheets"]["kk"]["amounts"] == {"SB-KK001": 3000}
    assert next(p for t, p in seen if t == "advance_rows")["sheet_id"] == "in.(5,6)"


def test_the_owners_word_settles_an_advance_that_the_paper_does_not_have():
    """Owner, 29 Dec 2026 (SB-PD053): he did get the 1,500 although the signed paper does not have it, and nothing on the page could say so.
    One press settles these two figures (advance_rows.paper_ok); either one changing asks again."""
    fac = {f"SB-FR00{i}": 3000 for i in (1, 4, 6, 8)} | {"SB-FR002": None, "SB-FR003": 1500, "SB-FR005": 2000, "SB-FR007": None, "SB-FR009": None}

    def cell(who, ok):
        rows = [{"id": 90 + i, "sheet_id": 1, "employee_id": pid, "code": pid, "name": "x", "amount": a, "unsure": False, "paper_ok": ok if pid == who else None}
                for i, (pid, a) in enumerate(fac.items())]
        got = pw.sheet_amounts([{"id": 1, "form": "fac", "status": "confirmed", "confirmed_by": "บัญชี", "confirmed_at": None}], rows)
        return cells(pw.build(advance_src(factory_pages(), advance_sheets=got), MONTH, TODAY))[who]
    said = {"amount": 1500, "paper": 0, "by": "เจ้าของ", "on": "2026-11-20"}
    asked = cell("SB-FR003", None)
    assert asked["state"] == "carry" and asked["paper"] == {"row": 95, "amount": 1500, "paper": 0.0, "ok": False}
    done = cell("SB-FR003", said)
    assert (done["state"], done["value"], done["paper"]["ok"]) == ("ok", 1500, True)                          # still deducted
    assert "เขียน ไม่ได้เบิก · เจ้าของยืนยันว่ายอดนี้ถูก 20/11/2026" in done["note"] and "ต้องตรวจ" not in done["note"]
    for old in ({**said, "amount": 3000}, {**said, "paper": 1000}, {"amount": 1500}, "x", {**said, "on": None}):
        assert cell("SB-FR003", old)["state"] == "carry"
    # nothing drawn on the sheet, 5,000 on the paper: settled the same way; no difference: nothing to press
    assert cell("SB-FR002", {"amount": 0, "paper": 5000, "on": "2026-11-20"})["state"] == "ok" and "paper" not in cell("SB-FR001", said)


def test_the_loader_reads_the_sheets_before_schema_v148(monkeypatch):
    from app import supabase

    def select_all(table, params):
        if table == "advance_sheets":
            return [head(5, "drv", "draft")]
        if "paper_ok" in params["select"]:
            raise supabase.SupabaseError('HTTP 400 {"code":"42703","message":"column advance_rows.paper_ok does not exist"}')
        return [{"id": 1, "sheet_id": 5, "employee_id": "A", "amount": 1500, "unsure": False}]
    monkeypatch.setattr(supabase, "select_all", select_all)
    assert pw.advance_sheets(MONTH)["drv"]["amounts"] == {"A": 1500}


def test_what_the_paper_says_about_one_person_is_the_pay_pages_own_cross_check(monkeypatch):
    from app import supabase
    s = advance_src(factory_pages())
    monkeypatch.setattr(supabase, "select_all", lambda table, params: s["employees"] if table == "employees" else s["advance_files"])
    assert [pw.paper_says(MONTH, f"SB-FR00{i}") for i in (1, 2, 3)] == [3000, 5000, 0] and pw.paper_says(MONTH, "nobody") is None
