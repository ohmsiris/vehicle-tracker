"""เงินเดือนเป็น Excel (app/payroll_export.py, owner 29 Nov 2026): the pay page's month in the v9 layout -- one workbook per HQ form, tabs
สรุป / วิธีคิด / คำนวณ / สลิป, formulas that show the page's own figures, the slips in HQ's exact layout with the bank accounts, the owner only.
Built from hand-made answers (the shape payroll.load gives); never the live database."""
import io
import subprocess

import pytest
from fastapi.testclient import TestClient
from openpyxl import load_workbook

from app import payroll as pw
from app import payroll_export as pe
from app import payroll_money as pm
from app import users

ACCOUNT = "999-9-99999-9"                            # a made-up account number: it must appear on the slip of a bank person only


def items(**given):
    its = {k: pm.item("na", None) for k in pm.ITEMS}
    its["loan"]["card"] = 0.0
    for k, v in given.items():
        its[k] = v if isinstance(v, dict) else pm.item("ok", pm.dec(v), how=f"{k} ตามระบบ", src="ทดสอบ")
    return its


def person(pid, code, group, form, its, inputs, name="คน ทดสอบ", position="ผลิต", paid_by="bank", bf=21300.0, owe=None, parts=None,
           status="working", hold=False, cells=None):
    bfd = {"value": bf, "state": "ok", "from": "hq", "month": "2026-10", "why": "ตามใบ HQ 10/2026"}
    m = pm._finish({}, form, its, bfd, owe or {"bf": 0.0, "cf": 0.0, "state": "ok", "why": ""}, paid_by, "icebox", inputs, parts or [])
    return {"id": pid, "code": code, "name": name, "position": position, "group": group, "group_label": pw.GROUP_LABELS.get(group, ""), "hold": hold,
            "status": {"key": status}, "cells": cells or {"days": {"state": "ok", "note": "ทุกวัน"}}, "money": m}


def part(days, rate, a, b, kind="day"):
    return {"kind": kind, "rate": float(rate), "days": float(days), "from": a, "to": b}


def drv_inputs(days, rate, sales=None, pct=None, bags=None, bag_rate=None, fuel=None):
    return {"days": days, "truck": None, "rate": rate, "rate2": None, "pct": pct, "bag_rate": bag_rate, "sales": sales, "bags": bags, "fuel": fuel}


def answer(people, export=None):
    return {"ready": True, "month": "2026-11", "start": "2026-10-26", "end": "2026-11-25", "people": people, **({"export": export} if export else {})}


def drivers():
    return [
        # ทวาย (SB-PD001, 11/2026): 27 x 368; 15,215 x 2% = 304; (1,001 - 34,000 / 140 = 758) x 3 = 2,274 -> 8,119
        person("d1", "SB-PD001", "DRV-D", "drv", items(wage=9936, commission=304, bag=2274, bonus=0, advance=3000, common=966, sso=429),
               drv_inputs(27, 368, 15215, 2, 1001, 3, 34000), name="ทวาย กำจันทร์", position="พนักงานขับรถสาย",
               parts=[part(27, 368, "2026-10-26", "2026-11-25")]),
        # two rates by date (SB-PD011): 9 x 350 to 17/11 + 8 x 400 from 18/11
        person("d2", "SB-PD011", "DRV-E", "drv", items(wage=6350, commission=511, bonus=0, advance=3000, common=371, sso=390),
               drv_inputs(17, 400, 25561, 2), position="พนักงานขับรถสาย",
               parts=[part(9, 350, "2026-11-08", "2026-11-17"), part(8, 400, "2026-11-18", "2026-11-25")]),
        # C on sales after fuel: (86,360 - 12,000) x 3.5% = 2,603; a loan with a card part
        person("d3", "SB-PD002", "DRV-C", "drv", {**items(wage=6293, commission=2603, bag=1482, bonus=1000, advance=3000, common=511),
                                                  "loan": pm.item("ok", pm.dec(2000), how="1,500 + 500 (ทำบัตร)", card=500.0)},
               drv_inputs(31, 203, 86360, 3.5, 494, 3, 12000), position="พนักงานขับรถสาย", owe={"bf": 6000.0, "cf": 4000.0, "state": "ok", "why": ""},
               parts=[part(31, 203, "2026-10-26", "2026-11-25")]),
        person("d4", "KK-001", "KK-DRV", "drv", items(wage=5000), drv_inputs(10, 500), hold=True),                       # แก่งคอย: set aside
        person("d5", "SB-PD050", "DRV-F", "drv", items(wage=pm.item("miss", None, why="ยังไม่มีวันทำงาน"), advance=3000),
               drv_inputs(None, 400), cells={"days": {"state": "miss", "note": "ยังไม่มีวันทำงาน"}}),
    ]


def workers():
    return [
        person("f1", "SB-FR001", "DAY", "fac", items(wage=24000, advance=3000, common=350, sso=875), {"days": 30.0, "truck": None, "rate": 800.0, "rate2": None},
               position="ช่าง", parts=[part(30, 800, "2026-10-26", "2026-11-25")]),
        # a เด็กรถ with a truck rate: 21 x 390 + 5 x 344 = 9,910
        person("f2", "SB-FR034", "DAY", "fac", items(wage=9910, advance=3000), {"days": 26.0, "truck": 5.0, "rate": 390.0, "rate2": 344.0},
               position="เด็กรถ", paid_by="cash", parts=[part(21, 390, None, None), part(5, 344, None, None, "truck")]),
        person("f3", "SB-FR076", "DAY", "fac", items(wage=pm.item("miss", None, why="ยังไม่ได้แยกวันออกรถ (344)"), advance=3000, penalty=1000),
               {"days": 23.0, "truck": None, "rate": 390.0, "rate2": 344.0}, position="เด็กรถ", paid_by="cash"),
        person("f4", "SB-FR081", "", "fac", items(refund=pm.item("miss", pm.dec(4000), why="รอเจ้าของกด คืนในงวดนี้ / คืนแล้ว")), {}, status="left_before",
               bf=4000.0, paid_by=None),
        person("f5", "SB-FR095", "", "fac", items(refund=4000), {}, status="left_before", bf=4000.0, paid_by="cash"),
    ]


def wb_of(people, form, accounts=None, issued=None):
    raw = pe.workbook(answer(people), form, accounts, issued)
    return load_workbook(io.BytesIO(raw))


def heads(ws):
    return [c.value for c in ws[3]]


def at(ws, row, head):
    return ws.cell(row, heads(ws).index(head) + 1)


def row_of(ws, code):
    return next(r for r in range(4, ws.max_row + 1) if ws.cell(r, 2).value == code)


# --------------------------------------------------------------------------------------------- the workbook
def test_the_tabs_and_columns_of_each_form():
    for form, people, want in (("drivers", drivers(), ["ยอดขาย", "ค่าน้ำมัน", "จำนวนซอง", "% ค่าคอม", "ค่าแรง", "ค่าคอม", "ค่าซอง", "เบี้ยขยัน"]),
                               ("workers", workers(), ["ไปกับรถ", "อัตราไปกับรถ", "ค่าแรง", "OT / ค่าคอม", "เบี้ยขยัน / อื่นๆ"])):
        wb = wb_of(people, form)
        assert wb.sheetnames[:4] == ["สรุป", "วิธีคิด", "คำนวณ", "สลิป"]
        K = wb["คำนวณ"]
        h = heads(K)
        assert all(x in h for x in want)
        assert h.index("คืนสะสม") == h.index("รวมรับ") - 1                            # คืนสะสม is in รวมรับ (owner, 29 Nov 2026)
        assert h[:4] == ["ลำดับ", "รหัส", "ชื่อ", "หมายเหตุ"]                             # HQ's remarks right after the name
        for x in ("สะสมยกมา", "สะสมยกไป", "ค้างยกมา", "ค้างยกไป", "รับสุทธิ"):
            assert x in h
        hidden = [c for c in h if c and "(สลิป)" in c]
        assert hidden and all(K.column_dimensions[K.cell(3, h.index(c) + 1).column_letter].hidden for c in hidden)
        assert K.freeze_panes == "D4" and K["A1"].font.name == "Sarabun" and "ร่าง" in K["A1"].value
        assert wb.calculation.fullCalcOnLoad
    assert "เบี้ยขยัน / อื่นๆ" not in heads(wb_of(drivers(), "drivers")["คำนวณ"])


def test_the_formulas_show_the_pages_own_figures():
    wb, s = pe.build(answer(drivers()), "drv")
    assert s.fixed == []                                                                 # every formula gives the page's number
    K = wb["คำนวณ"]
    r = s.rows["d1"]
    # หมายเหตุ is D, right after the name (owner, 29 Nov 2026): the figures start at H
    assert at(K, r, "ค่าคอม").value == f'=ROUND(IF(OR(F{r}="DRV-A",F{r}="DRV-B",F{r}="DRV-C"),MAX(0,I{r}-K{r}),I{r})*M{r},0)'
    assert at(K, r, "ค่าซอง").value == f'=IF(F{r}="DRV-D",MAX(0,ROUNDDOWN(J{r}-K{r}/140,0)),J{r})*N{r}'
    assert at(K, r, "% ค่าคอม").value == 0.02 and at(K, r, "% ค่าคอม").number_format == "0.0%"
    assert at(K, r, "ค่าแรง").value == f"=H{r}*L{r}"
    assert s.values["d1"]["net"] == 8119 and s.values["d3"]["commission"] == 2603 and s.values["d3"]["bag"] == 1482
    two = s.rows["d2"]
    assert at(K, two, "ค่าแรง").value == "=9*350+8*400" and s.values["d2"]["wage"] == 6350
    assert "ถึง 17/11/2569" in at(K, two, "ค่าแรง").comment.text and "ตั้งแต่ 18/11/2569" in at(K, two, "ค่าแรง").comment.text
    d3 = s.rows["d3"]                                                                    # the loan split into HQ's two columns
    assert at(K, d3, "เงินยืม / เงินกู้").value == 1500 and at(K, d3, "ทำบัตร").value == 500
    assert s.values["d3"]["owe_cf"] == 4000 and at(K, d3, "ค้างยกไป").value.startswith("=")
    assert at(K, d3, "รวมรับ").value.startswith("=ROUND(") and at(K, d3, "รับสุทธิ").value.startswith("=")
    t = max(s.rows.values()) + 1                                                         # the totals row
    assert K.cell(t, 1).value.startswith("รวม") and at(K, t, "รับสุทธิ").value.startswith("=SUM(")
    assert f"A{t}:G{t}" in {str(m) for m in K.merged_cells.ranges}                       # รวม across the 7 text columns
    assert at(K, t, "วันทำงาน").value.startswith("=SUM(")                                 # the first figure is summed
    # the payment summary of HQ's summary sheet: labels in A, counts in E, amounts in G
    texts = [K.cell(x, 1).value for x in range(t + 1, K.max_row + 1)]
    assert "โอนธนาคาร" in texts and "รับเงินสด" in texts and "รวมทั้งหมด" in texts
    net, pay = s.col("net").letter, s.col("pay").letter
    bank = t + 1 + texts.index("โอนธนาคาร")
    assert K.cell(bank, 7).value == f'=SUMIF({pay}4:{pay}{t - 1},"โอนธนาคาร",{net}4:{net}{t - 1})'
    assert K.cell(bank, 5).value.startswith("=COUNTIF(")
    assert pay == "G"                                                                     # จ่ายโดย moved from F with หมายเหตุ at D

    wb, s = pe.build(answer(workers()), "fac")
    K = wb["คำนวณ"]
    r = s.rows["f2"]
    assert at(K, r, "ค่าแรง").value == f"=(H{r}-I{r})*J{r}+I{r}*K{r}" and s.values["f2"]["wage"] == 9910
    texts = [str(K.cell(x, 1).value or "") for x in range(1, K.max_row + 1)]
    assert any(x.startswith("คืนสำรองค่าใช้จ่าย 11–25/11/2569") for x in texts) and "เงินสดที่ต้องเบิก (รับเงินสด + คืนสำรอง)" in texts


def test_a_formula_that_would_show_another_number_is_replaced_by_the_pages_figure():
    people = drivers()
    people[0]["money"]["items"]["wage"]["value"] = 9999.0                               # the page says otherwise than days x rate
    wb, s = pe.build(answer(people), "drv")
    c = at(wb["คำนวณ"], s.rows["d1"], "ค่าแรง")
    assert c.value == 9999.0 and pe.BY_PAGE in c.comment.text and s.fixed[0] == ("SB-PD001", "ค่าแรง")          # (and รวมรับ, not changed with it)


def test_a_figure_not_final_is_never_written_as_final():
    wb, s = pe.build(answer(workers()), "fac")
    K = wb["คำนวณ"]
    r = s.rows["f3"]
    wage, net = at(K, r, "ค่าแรง"), at(K, r, "รับสุทธิ")
    assert wage.value is None and wage.fill.fgColor.rgb.endswith("E7E7E7") and "ยังไม่ได้แยกวันออกรถ" in wage.comment.text
    assert net.value is None and net.fill.fgColor.rgb.endswith("E7E7E7") and "ยังไม่ครบ" in net.comment.text
    assert at(K, r, "รวมรับ").value is None                                            # no made-up 0 either
    f4 = s.rows["f4"]                                                                    # a leaver's savings not ticked yet: the known part, grey
    assert at(K, f4, "คืนสะสม").value == 4000 and at(K, f4, "คืนสะสม").fill.fgColor.rgb.endswith("E7E7E7")
    assert at(K, f4, "รับสุทธิ").value.startswith("=") and at(K, f4, "รับสุทธิ").fill.fgColor.rgb.endswith("E7E7E7")
    assert s.values["f5"]["save_cf"] == 0                                                # paid back: nothing carried
    # the slips: only a final (or amber) รับสุทธิ; the others are listed on สรุป with why
    assert [p["code"] for p in pe.slip_people(s)] == ["SB-FR001", "SB-FR034", "SB-FR095"]
    S = wb["สรุป"]
    text = [str(S.cell(x, y).value or "") for x in range(1, S.max_row + 1) for y in (1, 2)]
    assert "ยังไม่ออกสลิป 2 คน (รับสุทธิยังไม่ครบ)" in text and "SB-FR076" in text and any("ยังไม่ได้แยกวันออกรถ" in x for x in text)
    # a figure not final stays empty on สรุป too, never a "-" that reads as 0 (review, 29 Nov 2026)
    r76 = 4 + [p["code"] for p in s.people].index("SB-FR076")
    ref = f"'คำนวณ'!{s.col('net').letter}{s.rows[next(p['id'] for p in s.people if p['code'] == 'SB-FR076')]}"
    assert S.cell(r76, 8).value == f'=IF({ref}="","",{ref})' and S.cell(r76, 1).value.startswith("='คำนวณ'!")


def test_a_held_branch_is_not_on_the_form():
    wb, s = pe.build(answer(drivers()), "drv")
    assert "d4" not in s.rows and [p["code"] for p in s.people] == ["SB-PD001", "SB-PD002", "SB-PD011", "SB-PD050"]      # by code alone (owner, 30 Nov 2026)


def test_widths_are_worked_out_without_libreoffice(monkeypatch):
    def no(*a, **k):
        raise AssertionError("no subprocess on the server")
    monkeypatch.setattr(subprocess, "run", no)
    monkeypatch.setattr(subprocess, "Popen", no)
    wb = wb_of(drivers(), "drivers")
    K = wb["คำนวณ"]
    widths = {c: K.column_dimensions[c].width for c in ("B", "C", "H")}
    assert all(5 <= w <= pe.MAX_WIDTH for w in widths.values())
    assert pe.width_of("สำเริง") == 5 and pe.width_of("ทวาย กำจันทร์") < len("ทวาย กำจันทร์")              # marks above / below take no place
    assert pe.shown(0, pe.MONEY) == "-" and pe.shown(1234.5, pe.MONEY) == "1,234.50" and pe.shown(0.035, pe.PCT) == "3.5%"


def test_slips_three_to_a_page_in_hqs_layout():
    many = [person(f"p{i}", f"SB-FR{i:03d}", "DAY", "fac", items(wage=1000 + i), {"days": 1.0, "truck": None, "rate": 1000.0 + i, "rate2": None},
                   parts=[part(1, 1000 + i, "2026-10-26", "2026-10-26")]) for i in range(7)]
    wb = wb_of(many, "workers")
    X = wb["สลิป"]
    assert [b.id for b in X.row_breaks.brk] == [48, 96]                                  # after the 3rd and the 6th slip
    assert all(X.row_dimensions[r].height == 15.75 for r in range(1, 7 * 16 + 1))
    assert X.print_area == "'สลิป'!$A$1:$J$112" and X.page_setup.orientation == "portrait" and X.page_setup.scale == 100
    assert X["B1"].value == "บริษัท สระบุรีวารีเทพ จำกัด" and X["B1"].font.name == "AngsanaUPC" and X["B1"].font.b
    assert X["B2"].value == "พฤศจิกายน 2569" and X["J4"].value == "01/12/2569"
    assert X["B3"].value == "='คำนวณ'!B4" and X["E14"].value == "=_xlfn.BAHTTEXT('คำนวณ'!Z4)"
    assert [X.column_dimensions[c].width for c in "ABCDEFGHIJ"] == pe.SLIP_WIDTHS


def test_the_account_number_is_on_the_slip_of_a_bank_person_only():
    wb = wb_of(workers(), "workers", accounts={"f1": ACCOUNT, "f2": "111-1-11111-1"})
    found = [(ws.title, c.coordinate) for ws in wb for row in ws.iter_rows() for c in row if c.value == ACCOUNT]
    assert found == [("สลิป", "H4")]                                                    # f1 is paid by bank: the 1st slip
    assert not any(c.value == "111-1-11111-1" for ws in wb for row in ws.iter_rows() for c in row)          # f2 is paid in cash
    plain = wb_of(workers(), "workers")
    assert plain["สลิป"]["H4"].value is None


def test_the_file_name_says_the_form_month_and_what_it_is():
    assert pe.filename(answer([]), "drivers") == "เงินเดือน พนักงานขับรถ สระบุรี 11-2569 · สรุป · วิธีคิด · คำนวณ · สลิป (ร่าง).xlsx"
    issued = {"at": "2026-11-30T03:05:00+00:00", "by": "เจ้าของ"}                     # 10:05 Thai time
    # the final file, and the papers in it (owner, 29 Nov 2026: "i need the full package")
    assert pe.filename(answer([]), "workers", issued) == "เงินเดือน ช่าง+ออฟฟิศ+ฝ่ายผลิต สระบุรี 11-2569 · สรุป · วิธีคิด · คำนวณ · สลิป · รับสด.xlsx"
    assert pe.filename(answer([]), "workers", {"hq": True}) == "เงินเดือน ช่าง+ออฟฟิศ+ฝ่ายผลิต สระบุรี 11-2569 · สรุป · วิธีคิด · คำนวณ · สลิป · รับสด (ตามใบ HQ).xlsx"
    assert pe.filename(answer(drivers()), "drivers", issued) == "เงินเดือน พนักงานขับรถ สระบุรี 11-2569 · สรุป · วิธีคิด · คำนวณ · สลิป · เซ็นรับสลิป.xlsx"
    assert pe.filename(answer(workers()), "workers", issued).endswith(" · สลิป · รับสด · เซ็นรับสลิป.xlsx")
    wb = wb_of(workers(), "workers", issued=issued)
    assert "ส่งออก 30/11/2569 10:05 โดย เจ้าของ" in wb["สรุป"]["A1"].value and "ร่าง" not in wb["สรุป"]["A1"].value
    assert "สำเนาตามใบ HQ" in wb_of(workers(), "workers", issued={"hq": True})["คำนวณ"]["A1"].value
    assert not any("ปิดงวด" in str(ws["A1"].value) for ws in (wb_of(workers(), "workers"), wb) for ws in ws)
    with pytest.raises(pw.PayrollError, match="ฟอร์มไม่ถูกต้อง"):
        pe.build(answer([]), "everyone")


def test_an_empty_form_still_opens():
    wb = wb_of([], "drivers")
    assert wb.sheetnames == ["สรุป", "วิธีคิด", "คำนวณ", "สลิป"]


def test_accounts_reads_only_the_two_columns(monkeypatch):
    from app import supabase
    seen = []

    def sel(table, params, page=1000):
        seen.append((table, params["select"]))
        return [{"employee_id": "f1", "bank_account": f" {ACCOUNT} "}, {"employee_id": "f2", "bank_account": ""}]
    monkeypatch.setattr(supabase, "select_all", sel)
    assert pe.accounts() == {"f1": ACCOUNT} and seen == [("employee_pay_rules", "employee_id,bank_account")]

    def missing(table, params, page=1000):
        raise supabase.SupabaseError('select employee_pay_rules failed: HTTP 400 {"code":"42703"}')
    monkeypatch.setattr(supabase, "select_all", missing)
    assert pe.accounts() == {}


# --------------------------------------------------------------------------------------------- the route: the owner only
def test_the_download_is_the_owners_only(monkeypatch):
    """POST /api/payroll/export: the owner only; a ready form downloads the final file and is recorded (tests/test_payroll_close.py
    covers the record itself)."""
    from app import main, mgr, payroll_close
    from datetime import date
    old = main.settings.app_token
    object.__setattr__(main.settings, "app_token", "secret")
    try:
        monkeypatch.setattr(main.supabase, "configured", lambda: True)
        monkeypatch.setattr(users, "session_user", lambda t: {"id": 1, "name": "ก", "username": "a1", "menus": ["payroll"]} if t == "u_pay" else None)
        monkeypatch.setattr(users, "is_owner_user", lambda u: False)
        monkeypatch.setattr(mgr, "today_th", lambda: date(2026, 11, 29))
        from app import loans
        monkeypatch.setattr(loans, "has_v23", lambda: False)
        asked = []
        ready = {"fac": {"form": "fac", "label": "ช่าง+ออฟฟิศ+ฝ่ายผลิต", "hq": False, "ok": True, "undone": [], "n": 0, "fingerprint": "f" * 16, "people": 2,
                         "button": "ดาวน์โหลด Excel ช่าง+ออฟฟิศ+ฝ่ายผลิต", "say": "ยังไม่ได้ส่งออก", "exported": None, "changed": False}}
        monkeypatch.setattr(pw, "load", lambda month, today, fresh=False: asked.append((month, fresh)) or answer(workers(), ready))
        monkeypatch.setattr(pe, "accounts", lambda: asked.append("accounts") or {"f1": ACCOUNT})
        monkeypatch.setattr(payroll_close, "record", lambda month, form, out, by, now=None: asked.append(("record", month, form, by)) or
                            {"at": "2026-11-29T02:00:00+00:00", "by": by, "fingerprint": "f" * 16, "people": 2})
        c = TestClient(main.app)
        body = {"month": "2026-11", "form": "workers", "fingerprint": "f" * 16}
        r = c.post("/api/payroll/export", json=body, headers={"X-App-Token": "u_pay"})
        assert r.status_code == 403 and ACCOUNT not in r.text
        assert c.post("/api/payroll/export", json=body).status_code in (401, 403)
        assert asked == []                                                               # nothing read, no account touched, nothing recorded
        for path in ("/api/payroll/export", "/api/payroll/export.xlsx"):               # no GET: a download that records is a POST
            assert c.get(path, params={"month": "2026-11", "form": "workers"}, headers={"X-App-Token": "secret"}).status_code in (404, 405)
        r = c.post("/api/payroll/export", json=body, headers={"X-App-Token": "secret"})
        assert r.status_code == 200 and r.headers["content-type"].startswith(pe.XLSX)
        assert "filename*=UTF-8''" in r.headers["content-disposition"] and "%E0%B8" in r.headers["content-disposition"]
        assert "%28%E0%B8%A3%E0%B9%88%E0%B8%B2%E0%B8%87%29" not in r.headers["content-disposition"]          # no "(ร่าง)": the final file
        assert asked == [("2026-11", True), ("record", "2026-11", "fac", "เจ้าของ"), "accounts"]      # one build: no loans recorded at the export
        wb = load_workbook(io.BytesIO(r.content))
        assert wb["สลิป"]["H4"].value == ACCOUNT and "ส่งออก 29/11/2569 09:00 โดย เจ้าของ" in wb["สรุป"]["A1"].value
        bad = c.post("/api/payroll/export", json={**body, "form": "x"}, headers={"X-App-Token": "secret"})
        assert bad.status_code == 400 and "ฟอร์มไม่ถูกต้อง" in bad.json()["detail"]
    finally:
        object.__setattr__(main.settings, "app_token", old)


def test_the_month_end_petty_cash_comes_from_the_cover_page():
    """Owner, 29 Nov 2026: "these two cells i think you can get from the month summaries" -- the end-of-month cover's expense / fuel."""
    files = [{"status": "booked", "half": "end", "branches": ["สระบุรี"], "file_name": "เอกสาร 341.pdf", "uploaded_at": "2026-11-27",
              "pages": [{"n": 1, "page_kind": "other"}, {"n": 2, "page_kind": "cover", "cover_parts": {"fuel": 32999, "advance": 0, "expense": 136337}}]},
             {"status": "booked", "half": "mid", "branches": ["สระบุรี"], "file_name": "mid.pdf", "uploaded_at": "2026-11-28",
              "pages": [{"n": 1, "page_kind": "cover", "cover_parts": {"fuel": 1, "expense": 1}}]},
             {"status": "read", "half": "end", "branches": ["แก่งคอย"], "file_name": "เอกสาร 340.pdf", "uploaded_at": "2026-11-29",
              "pages": [{"n": 2, "page_kind": "cover", "cover_parts": {"fuel": 113900, "expense": 13414}}]}]
    got = pe.petty_of(files)
    assert got["สระบุรี"] == {"expense": 136337.0, "fuel": 32999.0, "file": "เอกสาร 341.pdf", "page": 2}
    assert got["แก่งคอย"]["fuel"] == 113900.0 and pe.petty_of([]) == {}
