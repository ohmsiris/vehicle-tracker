"""HQ's papers in the pay workbook (owner, 29 Nov 2026, sending HQ's October 2569 files: "theres nowhere that says ออกคืนสะสม and can i
get a page like these to export too bc i need the full package"): รับสด (the cash pay list) and เซ็นรับสลิป (the slip sign sheet) as
tabs after สลิป, each amount a formula on the person's รับสุทธิ of คำนวณ, and HQ's remarks (remarks()) on them, on คำนวณ and on the
slip. Hand-made answers only (tests/test_payroll_export.py) -- never the live database."""
import io
from datetime import date

from openpyxl import load_workbook

from app import payroll_export as pe
from app import payroll_money as pm
from tests.test_payroll_export import ACCOUNT, answer, drivers, items, part, person, workers


def wb_and_sheet(people, form, accounts=None, petty=None):
    a = {**answer(people), **({"petty": petty} if petty else {})}
    wb, s = pe.build(a, form, accounts)
    buf = io.BytesIO()
    wb.save(buf)
    return load_workbook(io.BytesIO(buf.getvalue())), s


def table(ws):
    """The rows of a paper between its header (row 2) and its รวม row: [(ที่, code, name, หมายเหตุ, position, amount)]."""
    out = []
    for r in range(3, ws.max_row + 1):
        if ws.cell(r, 1).value == "รวม":
            break
        out.append(tuple(ws.cell(r, c).value for c in range(1, 7)))
    return out


def total_row(ws):
    return next(r for r in range(3, ws.max_row + 1) if ws.cell(r, 1).value == "รวม")


def no_bonus(p):
    p["cells"]["nobonus"] = {"state": "ok", "text": "งด", "note": "งดเบี้ยขยันงวดนี้ (เจ้าของ)"}
    return p


def resigned(p, last="20/11/2026"):
    p["status"] = {"key": "resigned", "label": "ลาออก", "detail": f"วันสุดท้าย {last}"}
    return p


# --------------------------------------------------------------------------------------------- remarks (pure)
def test_hqs_remarks_in_one_place():
    paid_on = date(2026, 12, 1)
    assert pe.pay_day(date(2026, 11, 25)) == paid_on and pe.pay_day(date(2026, 12, 25)) == date(2027, 1, 1)
    assert pe.yy(paid_on) == "01/12/69"
    f = {p["id"]: p for p in workers()}
    # a leaver whose savings are paid back this pay: HQ's "ออกคืนสะสม01/12/69"
    assert pe.remarks(f["f5"], paid_on) == [("ออกคืนสะสม 01/12/69", False)]
    assert pe.remark_line(pe.remarks(f["f5"], paid_on)) == "ออกคืนสะสม 01/12/69"
    # savings owed but not ticked yet (not final): nothing said
    assert pe.remarks(f["f4"], paid_on) == [] and pe.remarks(f["f1"], paid_on) == []
    # left in the period, with savings paid back, and the owner withheld เบี้ยขยัน (red, as HQ's sign sheet)
    p = no_bonus(resigned(person("x", "SB-PD099", "DRV-F", "drv", items(wage=1000, refund=2500), {"days": 3, "rate": 400})))
    assert pe.remarks(p, paid_on) == [("ลาออก 20/11/69", False), ("ออกคืนสะสม 01/12/69", False), ("ไม่ให้เบี้ยขยัน", True)]
    assert pe.remark_line(pe.remarks(p, paid_on)) == "ลาออก 20/11/69 · ออกคืนสะสม 01/12/69 · ไม่ให้เบี้ยขยัน"
    assert pe.last_day(p) == date(2026, 11, 20) and pe.last_day(f["f1"]) is None
    p["status"]["detail"] = ""                                                  # no last day said: the remark alone
    assert pe.remarks(p, paid_on)[0] == ("ลาออก", False)
    # paid back outside payroll (คืนแล้ว) or not paid back (ไม่คืน): no ออกคืนสะสม
    out = person("y", "SB-FR090", "", "fac", items(refund=pm.item("ok", pm.dec(0), how="คืนแล้ว", outside=True)), {}, status="left_before")
    assert pe.remarks(out, paid_on) == []
    # a nobonus mark that is not the owner's "งด" says nothing
    q = person("z", "SB-PD098", "DRV-F", "drv", items(wage=1000), {"days": 3, "rate": 400}, cells={"nobonus": {"state": "na"}})
    assert pe.remarks(q, paid_on) == []


# --------------------------------------------------------------------------------------------- รับสด
def test_the_workers_cash_list_is_hqs():
    petty = {"สระบุรี": {"expense": 108772.0, "fuel": 43800.0, "file": "เอกสาร 341.pdf", "page": 2}}
    wb, s = wb_and_sheet(workers(), "fac", petty=petty)
    assert wb.sheetnames == ["สรุป", "วิธีคิด", "คำนวณ", "สลิป", "รับสด", "เซ็นรับสลิป"]
    X, K = wb["รับสด"], wb["คำนวณ"]
    assert X["A1"].value == "บจ. สระบุรีวารีเทพ  รับเงินสด ฝ่ายผลิต เดือน พฤศจิกายน 2569" and X["A1"].font.b
    assert [X.cell(2, c).value for c in range(1, 8)] == ["ที่", "scan no.", "รายชื่อ", "หมายเหตุ", "แผนก", "จำนวนเงิน", "ลงชื่อพนักงาน"]
    rows = table(X)
    net = s.col("net").letter
    # only the people paid in cash; ที่ is his number on the whole form (FR001 is paid by bank: no 1; FR081 is not said: no 4)
    # numbered 1, 2, 3 on the list itself, in code order (owner, 29 Nov 2026: not HQ's gaps); the pay-back rows follow on
    assert [(r[0], r[1]) for r in rows] == [(1, "SB-FR034"), (2, "SB-FR076"), (3, "SB-FR095"), (4, None), (5, None)]
    assert rows[0][5] == f"='คำนวณ'!{net}{s.rows['f2']}" and rows[2][5] == f"='คำนวณ'!{net}{s.rows['f5']}"
    assert rows[1][5] is None                                                    # not final: empty, on สรุป's ยังไม่ออกสลิป
    # HQ's remark in หมายเหตุ right after the name (owner, 29 Nov 2026), the name plain
    assert rows[2][2] == "คน ทดสอบ" and rows[2][3] == "ออกคืนสะสม 01/12/69" and rows[0][3] is None and rows[0][4] == "เด็กรถ"
    # the petty cash paid back: the payment summary's own cells, with their labels (11-25 of the pay month)
    for (_n, _c, label, note, _pos, amount), (want, row) in zip(rows[3:], s.back):
        assert label == want and note is None and amount == f"='คำนวณ'!G{row}" and K.cell(row, 1).value == want
    assert [x[0] for x in s.back] == ["คืนสำรองค่าใช้จ่าย 11–25/11/2569", "คืนสำรองค่าน้ำมัน 11–25/11/2569"]
    assert [K.cell(r, 7).value for _l, r in s.back] == [108772.0, 43800.0]
    t = total_row(X)
    assert X.cell(t, 6).value == f"=SUM(F3:F{t - 1})" and t - 1 == 2 + len(rows)          # people + the two pay-back rows
    # under the table (not printed): who is not on it and why
    below = [str(X.cell(r, 1).value or "") for r in range(t + 1, X.max_row + 1)]
    assert any("SB-FR076" in x and "ยังไม่ครบ" in x for x in below) and any("SB-FR081" in x and "ยังไม่ระบุ" in x for x in below)
    assert X.print_area == f"'รับสด'!$A$1:$G${t}"
    assert f"A{t}:E{t}" in {str(m) for m in X.merged_cells.ranges}                 # รวม across ที่ .. แผนก
    # the money format: whole baht with thousands, as HQ's
    assert X.cell(3, 6).number_format == pe.LIST_MONEY and X.cell(t, 6).number_format == pe.LIST_TOTAL


def test_the_papers_print_like_hqs():
    wb, _s = wb_and_sheet(workers(), "fac")
    for tab in ("รับสด", "เซ็นรับสลิป"):
        X = wb[tab]
        assert int(X.page_setup.paperSize) == 9 and X.page_setup.orientation == "portrait"
        assert X.sheet_properties.pageSetUpPr.fitToPage and X.page_setup.fitToWidth == 1 and X.page_setup.fitToHeight == 0
        assert X.print_title_rows == "$1:$2" and not X.sheet_view.showGridLines and not X.print_options.gridLines
        assert X["C3"].font.name == "AngsanaUPC" and X["C3"].font.b and X["C3"].font.sz == 16 and X["C3"].alignment.shrink_to_fit
        assert X["D3"].font.name == "AngsanaUPC" and X["D3"].alignment.shrink_to_fit          # หมายเหตุ
        assert X["F3"].font.name == "Arial" and X["F3"].font.b and X["F3"].alignment.horizontal == "right"
        b = X["C3"].border
        assert b.left.style == "thin" and b.top.style == "medium"                 # the header's line
        assert X["A2"].border.left.style == "medium" and X["G2"].border.right.style == "medium" and X["F2"].border.right.style == "thin"
        assert [X.column_dimensions[c].width for c in "ABCDEFG"] == pe.LIST_WIDTHS
        assert "หน้า &P / &N" in X.oddFooter.right.text and "ร่าง" in X.oddFooter.left.text


# --------------------------------------------------------------------------------------------- เซ็นรับสลิป
def test_the_drivers_sign_sheet_is_hqs():
    people = drivers()
    no_bonus(people[0])                                                          # SB-PD001: the owner withheld his เบี้ยขยัน
    wb, s = wb_and_sheet(people, "drv")
    assert wb.sheetnames == ["สรุป", "วิธีคิด", "คำนวณ", "สลิป", "เซ็นรับสลิป"]                # nobody paid in cash: no รับสด
    X = wb["เซ็นรับสลิป"]
    assert X["A1"].value == "ใบเซ็นต์รับสลิปจัดส่ง บจ. สระบุรีวารีเทพ" and X["A1"].font.color.rgb.endswith("0000FF") and X["A1"].font.b
    assert [X.cell(2, c).value for c in range(1, 8)] == ["ที่", "scan no.", "รายชื่อ", "หมายเหตุ", None, "จำนวนเงิน", "ลงชื่อ"]
    rows = table(X)
    net = s.col("net").letter
    assert [r[1] for r in rows] == ["SB-PD001", "SB-PD002", "SB-PD011", "SB-PD050"] and [r[0] for r in rows] == [1, 2, 3, 4]
    # the remark in หมายเหตุ, red as HQ's; the name plain
    assert rows[0][2] == "ทวาย กำจันทร์" and rows[0][3] == "ไม่ให้เบี้ยขยัน" and X["D3"].font.color.rgb.endswith(pe.RED)
    assert X["C3"].font.color is None or not str(X["C3"].font.color.rgb).endswith(pe.RED)
    assert rows[1][3] is None and (X["D4"].font.color is None or not str(X["D4"].font.color.rgb).endswith(pe.RED))
    assert rows[0][5] == f"='คำนวณ'!{net}{s.rows['d1']}" and rows[1][5] == f"='คำนวณ'!{net}{s.rows['d3']}"
    assert rows[3][5] is None                                                    # SB-PD050 not final: a row with an empty amount
    assert rows[1][4] == "พนักงานขับรถสาย"
    t = total_row(X)
    assert X.cell(t, 6).value == "=SUM(F3:F6)"
    # the same remark on คำนวณ's หมายเหตุ (red) and on the slip's top line
    K = wb["คำนวณ"]
    h = [c.value for c in K[3]]
    note = K.cell(s.rows["d1"], h.index("หมายเหตุ") + 1)
    assert note.value == "ไม่ให้เบี้ยขยัน" and note.font.color.rgb.endswith(pe.RED)
    assert h.index("หมายเหตุ") == h.index("ชื่อ") + 1                                  # right after the name (owner, 29 Nov 2026)
    S = wb["สลิป"]
    tops = [S.cell(r, 7).value for r in range(1, S.max_row + 1, pe.SLIP)]
    assert tops.count("หมายเหตุ: ไม่ให้เบี้ยขยัน") == 1
    second = 1                                                                   # SB-PD001 is the 1st slip (by code, owner 30 Nov 2026)
    assert S.cell(second, 7).value == "หมายเหตุ: ไม่ให้เบี้ยขยัน" and S.cell(second, 7).font.color.rgb.endswith(pe.RED)
    assert S.cell(1 + pe.SLIP, 7).value is None                                  # SB-PD002, no remark


def test_a_driver_paid_in_cash_brings_the_drivers_cash_list():
    people = drivers()
    people[1]["money"]["paid_by"] = "cash"                                       # SB-PD011
    wb, s = wb_and_sheet(people, "drv")
    assert wb.sheetnames[4:] == ["เซ็นรับสลิป", "รับสด"]
    assert [r[1] for r in table(wb["รับสด"])] == ["SB-PD011"] and [r[0] for r in table(wb["รับสด"])] == [1]
    assert wb["รับสด"]["A1"].value == "บจ. สระบุรีวารีเทพ  รับเงินสด พนักงานขับรถ เดือน พฤศจิกายน 2569"
    assert [r[1] for r in table(wb["เซ็นรับสลิป"])] == ["SB-PD001", "SB-PD002", "SB-PD050"]          # 1, 2, 3 in code order
    assert s.back == []                                                          # no pay-back rows on the drivers' form


def test_a_leaver_paid_back_in_the_period_and_the_kk_lists():
    from tests.test_payroll_branch_forms import kk_people
    people = kk_people()
    resigned(people[1], "15/11/2026")                                            # SB-KK001 left on 15/11
    people[1]["money"]["items"]["refund"] = pm.item("ok", pm.dec(3000))
    petty = {"แก่งคอย": {"expense": 13414.0, "fuel": 113900.0, "file": "เอกสาร 340.pdf", "page": 2}}
    wb, s = wb_and_sheet(people, "kk", petty=petty)
    assert wb.sheetnames[4:] == ["รับสด แก่งคอย", "เซ็นรับสลิป"]
    X = wb["รับสด แก่งคอย"]
    assert X["A1"].value == "บจ. สระบุรีวารีเทพ  รับสดแก่งคอย เดือน พฤศจิกายน 2569"
    rows = table(X)
    assert [r[1] for r in rows] == ["SB-KK013", None, None]
    assert [r[2] for r in rows[1:]] == ["ค่าใช้จ่าย 11–25/11/2569", "ค่าน้ำมัน จ่ายสด 11–25/11/2569"]
    assert [wb["คำนวณ"].cell(r, 7).value for _l, r in s.back] == [13414.0, 113900.0]
    assert rows[1][0] == 2                                                       # the pay-back rows follow the list's own numbers
    sign = table(wb["เซ็นรับสลิป"])
    # the leaver whose savings are not paid back (ไม่คืน, all 0) is on no list; the one who left in the period says so
    assert [r[1] for r in sign] == ["SB-KK001", "SB-KK004", "SB-KK060"]
    assert sign[0][2] == "สายัณห์" and sign[0][3] == "ลาออก 15/11/69 · ออกคืนสะสม 01/12/69"
    assert wb["เซ็นรับสลิป"]["A1"].value == "ใบเซ็นต์รับสลิป บจ. สระบุรีวารีเทพ แก่งคอย เดือน พฤศจิกายน 2569"
    K = wb["คำนวณ"]
    h = [c.value for c in K[3]]
    assert K.cell(s.rows["k1"], h.index("หมายเหตุ") + 1).value == "ลาออก 15/11/69 · ออกคืนสะสม 01/12/69"


def test_no_account_number_on_hqs_papers():
    accounts = {"f1": ACCOUNT, "f2": "111-1-11111-1", "d1": "222-2-22222-2", "d2": "333-3-33333-3", "d3": "444-4-44444-4"}
    for people, form in ((workers(), "fac"), (drivers(), "drv")):
        wb, _s = wb_and_sheet(people, form, accounts)
        for tab in wb.sheetnames[4:]:
            seen = [str(c.value) for row in wb[tab].iter_rows() for c in row if c.value is not None]
            assert not any(a in x for a in accounts.values() for x in seen), tab
            assert not any("บัญชี" in x for x in seen), tab


def test_an_empty_form_has_only_the_lists_it_needs():
    assert pe.papers("drv", []) == [] and pe.papers("fac", []) == [("รับสด", "cash")] and pe.papers("kk", []) == [("รับสด แก่งคอย", "cash")]
    wb, s = wb_and_sheet([], "fac")
    X = wb["รับสด"]
    assert [r[2] for r in table(X)] == [x[0] for x in s.back] and X.cell(total_row(X), 6).value == "=SUM(F3:F4)"
    # the pay-back rows alone (nobody paid in cash this month) still total
    one = [person("b1", "SB-FR001", "DAY", "fac", items(wage=1000), {"days": 1.0, "truck": None, "rate": 1000.0, "rate2": None},
                  parts=[part(1, 1000, "2026-10-26", "2026-10-26")])]
    assert pe.papers("fac", one) == [("รับสด", "cash"), ("เซ็นรับสลิป", "sign")]


# --------------------------------------------------------------------------------------------- review fixes (29 Nov 2026)
def test_a_driver_with_a_net_of_0_keeps_his_row_with_a_blank_amount():
    """HQ's sign sheet keeps SB-PD011 (10/2569: income 6,026, deductions 6,026) with an empty amount: his row stays, the formula stays
    (an edit on คำนวณ flows), 0 shows blank -- the total's 0 still says "-"."""
    zero = person("z1", "SB-PD077", "DRV-F", "drv", items(wage=6026, advance=6026), {"days": 15, "rate": 400}, position="พนักงานขับรถสาย")
    assert not pe.zero_line(zero) and zero["money"]["net"]["value"] == 0
    wb, s = wb_and_sheet([zero], "drv")
    X = wb["เซ็นรับสลิป"]
    rows = table(X)
    assert [(r[0], r[1]) for r in rows] == [(1, "SB-PD077")] and rows[0][5] == f"='คำนวณ'!{s.col('net').letter}{s.rows['z1']}"
    assert X["F3"].number_format.split(";")[2] == '""' and pe.LIST_TOTAL.split(";")[2] == '"-"'
    assert X.cell(total_row(X), 6).number_format == pe.LIST_TOTAL


def test_the_sign_sheet_has_room_to_sign():
    wb, _s = wb_and_sheet(workers(), "fac")
    sign, cash = wb["เซ็นรับสลิป"], wb["รับสด"]
    assert sign.row_dimensions[3].height == pe.SIGN_ROW_PT == 27 and cash.row_dimensions[3].height == pe.LIST_ROW_PT
    assert pe.SIGN_ROW_PT > pe.LIST_ROW_PT


def test_a_long_remark_wraps_instead_of_shrinking_the_calc_print():
    from tests.test_payroll_branch_forms import kk_people
    people = kk_people()
    resigned(people[1], "15/11/2026")
    people[1]["money"]["items"]["refund"] = pm.item("ok", pm.dec(3000))
    wb, s = wb_and_sheet(people, "kk")
    K = wb["คำนวณ"]
    note = s.col("note").letter
    assert K.column_dimensions[note].width <= pe.NOTE_WIDTH
    c = K[f"{note}{s.rows['k1']}"]
    assert c.value == "ลาออก 15/11/69 · ออกคืนสะสม 01/12/69" and c.alignment.wrap_text


def test_one_remark_line_on_calc_and_slip():
    rs = [("ลาออก 20/11/69", False), ("ออกคืนสะสม 01/12/69", False), ("ไม่ให้เบี้ยขยัน", True)]
    assert pe.remark_line(rs) == "ลาออก 20/11/69 · ออกคืนสะสม 01/12/69 · ไม่ให้เบี้ยขยัน" and pe.remark_red(rs)
    assert pe.remark_line([]) == "" and not pe.remark_red(rs[:2])
    people = drivers()
    no_bonus(resigned(people[0]))
    people[0]["money"]["items"]["refund"] = pm.item("ok", pm.dec(2500))
    wb, s = wb_and_sheet(people, "drv")
    S, K = wb["สลิป"], wb["คำนวณ"]
    want = pe.remark_line(pe.remarks(s.people[0], s.paid_on))                 # SB-PD001 is first (by code)
    assert S.cell(1, 7).value == f"หมายเหตุ: {want}"
    assert K[f"{s.col('note').letter}{s.rows['d1']}"].value == want


def test_the_file_name_and_the_export_card_say_the_real_tabs():
    from app import payroll as pw
    assert pe.tabs("drv", drivers()) == ["สรุป", "วิธีคิด", "คำนวณ", "สลิป", "เซ็นรับสลิป"]          # no driver paid in cash: no รับสด
    assert pe.tabs("fac", workers()) == ["สรุป", "วิธีคิด", "คำนวณ", "สลิป", "รับสด", "เซ็นรับสลิป"]
    assert pe.tabs("kk", []) == ["สรุป", "วิธีคิด", "คำนวณ", "สลิป", "รับสด แก่งคอย"]
    for people, form in ((drivers(), "drv"), (workers(), "fac"), ([], "kk")):
        wb, _s = wb_and_sheet(people, form)
        assert wb.sheetnames == pe.tabs(form, people)
        assert pe.filename(answer(people), form).endswith(" · ".join(t.split()[0] for t in pe.tabs(form, people)) + " (ร่าง).xlsx")
    # the pay page's export status carries them (the card prints them; payroll.js pwExportTabs)
    st = pw.export_status("2026-11", date(2026, 11, 29), "drv", drivers(), [], 0, set(), [])
    assert st["tabs"] == pe.tabs("drv", [p for p in drivers() if not p.get("hold")])
    hq = pw.export_status("2026-10", date(2026, 11, 29), "drv", [], [], 37, {"2026-10"}, [])
    assert hq["hq"] and hq["tabs"] == ["สรุป", "วิธีคิด", "คำนวณ", "สลิป"]
    js = open("static/payroll.js", encoding="utf-8").read()
    assert "pwExportTabs(d.export[f])" in js and "`ในไฟล์: ${inside}`" in js
