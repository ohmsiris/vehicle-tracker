"""ใบงานคนขับ export (app/route_sheet.py)."""
from openpyxl import load_workbook
from io import BytesIO

from app import route_sheet as rsh

ROUTE = {"truck_no": "35", "driver_name": "คนขับ", "name": "สายทดสอบ", "driver_phone": "081"}
CUST = [{"id": 1, "seq": 1, "name": "ร้านเอ", "bins": "V200-1, V200-2", "prices": {"lod": 40, "lek": 40, "mo": 40}},
        {"id": 2, "seq": 2, "name": "ร้านบี", "bins": None, "prices": {"lod": 40, "pack": 90}},
        {"id": 3, "seq": 3, "name": "Lotus", "bins": None, "prices": {"pack": 100}, "billing": "invoice"}]


def test_price_text():
    assert rsh.price_text({"lod": 40, "lek": 40}) == "40"
    assert rsh.price_text({"lod": 40, "pack": 90}) == "ญ40 พ90"
    assert rsh.price_text({}, True) == "ฟรี" and rsh.price_text({}) == ""


def test_blank_sheet_has_every_customer_and_no_numbers():
    s = rsh.build(ROUTE, CUST, None, None, [], {})
    assert [r["name"] for r in s["rows"]] == ["1. ร้านเอ", "2. ร้านบี", "3. Lotus"]
    assert s["summary"] is None and s["totals"]["amount"] is None
    wb = load_workbook(BytesIO(rsh.to_xlsx(s)))
    assert wb.active["A4"].value == "1. ร้านเอ"


def test_a_filled_day_carries_debts_and_walkins():
    day_row = {"status": "closed", "returns_foh": None, "doc": {"loads": [{"q": {"lod": 10}}], "cash": {"100": 2},
               "new_customers": [{"key": "new:1", "name": "ร้านใหม่", "prices": {"lod": 45}}]},
               "totals": {"amount": 205, "loaded": {"lod": 10}, "sold": {"lod": 5, "pack": 1}, "flags": ["เงินขาด 5 บาท"]}}
    lines = [{"customer_id": 1, "qty": {"lod": 2}, "amount": 80, "paid": 0, "old_paid": 30, "billing": "cash"},
             {"customer_id": 3, "qty": {"pack": 1}, "amount": 100, "paid": 0, "old_paid": 0, "billing": "invoice"},
             {"customer_id": None, "walkin": "ร้านใหม่", "qty": {"lod": 1}, "amount": 45, "paid": 45, "old_paid": 0, "billing": "cash"}]
    s = rsh.build(ROUTE, CUST, "2026-11-10", day_row, lines, {"1": 50})
    a, b, lotus, walk = s["rows"]
    assert a["owed_before"] == 50 and a["old_paid"] == 30 and a["owed_after"] == 100 and a["paid_all"] == 30
    assert not b["sold"] and b["amount"] is None
    assert lotus["invoice"] and lotus["owed_after"] is None                  # วางบิล is not ค้าง
    assert walk["name"] == "ร้านใหม่ (เพิ่มเอง)" and walk["paid"] == 45
    assert s["totals"]["q"]["lod"] == 3 and s["summary"]["notes"]["100"] == 2
    data = rsh.to_xlsx(s)
    ws = load_workbook(BytesIO(data)).active
    assert ws.print_title_rows == "$1:$3" and ws.page_setup.orientation == "portrait"


def test_a_shop_with_its_own_price_per_product_gets_the_diagonal_cells():
    assert rsh.split_prices({"zong": 150, "lod": 30, "lek": 30}) == {"zong": 150.0, "lod": 30.0, "lek": 30.0}
    assert rsh.split_prices({"lod": 40, "lek": 40}) == {}                       # one price: it goes in ราคา
    s = rsh.build(ROUTE, CUST, None, None, [], {})
    b = s["rows"][1]                                                            # ร้านบี: ใหญ่ 40, แพ็ค 90
    assert b["price"] == "" and b["split"] == {"lod": 40.0, "pack": 90.0}
    ws = load_workbook(BytesIO(rsh.to_xlsx(s))).active
    cell = ws.cell(row=5, column=rsh.grid()[1][5][0])                           # row 2 of the customers, column ใหญ่
    assert str(cell.value) == "40" and cell.border.diagonalUp


def test_the_drivers_returns_print_when_the_plant_has_not_counted():
    from app import route_sales as rs
    doc = {"loads": [{"q": {"lod": 10, "lek": 4}}], "sales": {"1": {"q": {"lod": 6, "lek": 4}}}, "returns": {"lod": 3}}
    t = rs._public(rs.compute(doc, {"1": {"prices": {"lod": 40, "lek": 40}}}))
    s = rsh.build(ROUTE, CUST, "2026-11-10", {"status": "closed", "returns_foh": None, "doc": doc, "totals": t}, [], {})
    sm = s["summary"]
    assert sm["returned"]["lod"] == 3 and sm["returned_by"] == "driver" and sm["returned_label"] == "คืน (คนขับ)"
    assert sm["diff"]["lod"] == -1 and sm["diff"]["lek"] is None                 # ขาด 1 ใหญ่; nothing made up for เล็ก
    ws = load_workbook(BytesIO(rsh.to_xlsx(s))).active
    assert "คืน (คนขับ)" in [c.value for c in ws["A"]]
    # totals saved before compute() knew the driver's count: the raw numbers still print
    old = rsh.build(ROUTE, CUST, "2026-11-10", {"status": "closed", "returns_foh": None, "doc": doc, "totals": {"loaded": {"lod": 10}}}, [], {})
    assert old["summary"]["returned"]["lod"] == 3 and old["summary"]["returned_label"] == "คืน (คนขับ)"
    # หน้าโรง counted: its count, plain คืน
    t = rs._public(rs.compute(doc, {"1": {"prices": {"lod": 40, "lek": 40}}}, returns={"lod": 4, "lek": 0}))
    s = rsh.build(ROUTE, CUST, "2026-11-10", {"status": "closed", "returns_foh": {"lod": 4, "lek": 0}, "doc": doc, "totals": t}, [], {})
    assert s["summary"]["returned"]["lod"] == 4 and s["summary"]["returned_label"] == "คืน" and s["summary"]["diff"]["lod"] is None


# ---------------------------------------------------------------- the Excel layout (owner, 6 Dec 2026)
def _many(n, name="ร้าน"):
    return [{"id": i, "seq": i, "name": f"{name}{i}", "bins": "V200-1, V200-2", "prices": {"lod": 40}} for i in range(1, n + 1)]


def test_a_long_name_gets_a_smaller_font_before_it_wraps():
    w = rsh._col_pt(rsh.WIDTHS[0]) - 6
    assert rsh.fit_name("1. ร้านเอ", w, True) == (14, 1)
    size, lines = rsh.fit_name("15. อาหารตามสั่ง - ปลาสด", w, True)
    assert size < 14 and lines == 1
    size, lines = rsh.fit_name("67. Lotus's ตลาดหนองปลาหมอ (รหัสสาขา 1734) สาขาใหม่ ถนนใหญ่", w, False)
    assert lines >= 2 and size <= 12


def test_bins_keep_every_number_and_stay_on_few_lines():
    text, size = rsh.fit_bins("V200-1805, V200-1806, V850-241, V850-249", rsh._col_pt(rsh.WIDTHS[1]) - 6)
    assert all(b in text for b in ("V200-1805", "V200-1806", "V850-241", "V850-249")) and size >= 8


def test_page_breaks_never_leave_the_totals_alone():
    assert rsh.page_breaks([30] * 10, 56, 400) == []                       # 300 + 56 fits on one page
    starts = rsh.page_breaks([30] * 30, 56, 400)
    assert starts[0] == 13                                                  # 13 rows (390) a page
    assert 30 - starts[-1] >= 2                                             # the last page carries rows, not just the totals
    assert rsh.first_page([30] * 4, 56, 200, 400) == 4                      # everything fits on page 1 with the box
    assert rsh.first_page([30] * 5, 56, 200, 400) == 3                      # the box fits, the totals don't: 2 rows go over with them
    assert rsh.first_page([30] * 30, 56, 200, 400) == 6                     # else as many as fit above the box


def test_excel_is_sarabun_thin_margins_no_page_number_and_the_box_on_page_one():
    from app import route_sales as rs
    cust = _many(80)
    doc = {"loads": [{"q": {"lod": 100}}], "sales": {"1": {"q": {"lod": 2}}}, "cash": {"100": 1}}
    t = rs._public(rs.compute(doc, {"1": {"prices": {"lod": 40}}}))
    lines = [{"customer_id": 1, "qty": {"lod": 2}, "amount": 80, "paid": 80, "old_paid": 0, "billing": "cash"}]
    s = rsh.build(ROUTE, cust, "2026-12-05", {"status": "closed", "returns_foh": None, "doc": doc, "totals": t}, lines, {})
    ws = load_workbook(BytesIO(rsh.to_xlsx(s))).active
    assert ws["A4"].font.name == "Sarabun" and ws["A3"].value == "ลูกค้า"
    assert ws.page_margins.top == ws.page_margins.bottom == 0.15 and ws.page_margins.header == 0
    assert not (ws.oddFooter.center.text or "") and ws.print_title_rows == "$1:$3"
    assert ws.page_setup.fitToWidth == 1 and ws.page_setup.fitToHeight == 0
    col_a = [c.value for c in ws["A"]]
    box, first_after = col_a.index("รับ"), next(i for i, v in enumerate(col_a) if isinstance(v, str) and v.startswith("80."))
    assert box < first_after                                                # the box comes before the last customers (page 1)
    assert col_a.index("รวมถุง") > first_after                              # the totals come after them
    breaks = [b.id for b in ws.row_breaks.brk]
    assert breaks and breaks[0] >= box                                      # page 1 ends after the box
    assert ws.cell(row=4, column=rsh.grid()[1][9][0]).number_format.startswith("#,##0;")   # whole baht, no stray dot, 0 prints as nothing


def test_every_route_in_one_excel_file():
    a = rsh.build(ROUTE, CUST, None, None, [], {})
    b = rsh.build({**ROUTE, "truck_no": "35"}, CUST, None, None, [], {})
    wb = load_workbook(BytesIO(rsh.to_xlsx_many([a, b])))
    assert wb.sheetnames == ["รถ 35", "รถ 35 (2)"]


def test_the_box_matches_the_paper():
    from app import route_sales as rs
    doc = {"loads": [{"q": {"lod": 10}}, {"q": {"lod": 5}}, {"q": {"lod": 2}}, {"q": {"lod": 1}}], "sales": {"1": {"q": {"lod": 6}}},
           "cash": {"100": 2, "20": 1}, "returns": {"lod": 10}}
    t = rs._public(rs.compute(doc, {"1": {"prices": {"lod": 40}}}))
    s = rsh.build(ROUTE, CUST, "2026-12-05", {"status": "closed", "returns_foh": None, "doc": doc, "totals": t}, [], {})
    ws = load_workbook(BytesIO(rsh.to_xlsx(s))).active
    vals = {c.value: c for row in ws.iter_rows() for c in row if isinstance(c.value, str)}
    for label in ("รับ", "รวม", "ขายได้", "รวมขาย", "คืนถุง", "ขาด", "เกิน", "ค้างยกมา", "ค้างยกไป", "ผู้นับถุง", "รวมรับ", "รวมจ่าย",
                  "คงเหลือ", "จ่ายเก่า", "รวมรับเงิน", "ส่งเงิน", "1000 =", "20 =", "เหรียญ =", "เขียนแจ้ง", "ถุง"):
        assert label in vals, label
    r3 = vals["3"].row                                                       # trip 3 = trips 3 and 4 added up
    widths, cc, bc, cust_px, box_px = rsh.grid()
    assert ws.cell(row=r3, column=bc[1 + rsh.KEYS.index("lod")][0]).value == 3
    assert len(ws._images) == 1                                              # the ส่งเงิน oval, inside its box
    assert ws._images[0].anchor._from.col == bc[9][0] - 1 and ws._images[0].anchor._from.row == vals["ส่งเงิน"].row - 1
    assert vals["ส่งเงิน"].column == bc[9][0] and vals["1000 ="].column == bc[11][0]


def test_the_box_has_its_own_columns_on_one_grid_with_the_customers():
    # owner, 6 Dec 2026: "make รับ smaller and have even spaces for the ice types / รวมขาย รวมรับ cash columns should be bigger"
    widths, cc, bc, cust_px, box_px = rsh.grid()
    assert abs(sum(widths) - sum(rsh.WIDTHS)) < 0.2                          # the sheet is as wide as before (the pages plan the same)
    edges = [0]
    for w in widths:
        edges.append(edges[-1] + w * 7)
    assert {round(e) for e in edges} == set(cust_px) | set(box_px)          # every edge of both tables, nothing else
    ice = [box_px[i + 1] - box_px[i] for i in range(1, 7)]
    assert max(ice) - min(ice) <= 2                                          # the six ice types even
    assert box_px[1] < cust_px[1] / 2                                        # รับ: far narrower than the ลูกค้า column
    assert box_px[9] - box_px[8] > rsh.WIDTHS[10] * 7 and box_px[11] - box_px[10] > rsh.WIDTHS[12] * 7   # the money: wider
    assert min(b - a for a, b in zip(sorted(edges), sorted(edges)[1:])) >= 1
    s = rsh.build(ROUTE, CUST, None, None, [], {})
    ws = load_workbook(BytesIO(rsh.to_xlsx(s))).active
    merged = {str(m) for m in ws.merged_cells.ranges}
    from openpyxl.utils import get_column_letter as L
    assert f"{L(cc[0][0])}3:{L(cc[0][1])}3" in merged or cc[0][0] == cc[0][1]
    assert f":${L(len(widths))}$" in ws.print_area                           # prints every grid column
