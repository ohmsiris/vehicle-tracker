import sys
from io import BytesIO
from pathlib import Path

from openpyxl import load_workbook

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import advances_xlsx as ax


def row(n, prefix="SB-FR", amount=3000, **kw):
    r = {"id": n, "employee_id": f"e{n}", "code": f"{prefix}{n:03d}", "name": f"นายทดสอบ คนที่{n}", "dept": "ผลิต", "amount": amount,
         "source": "manual", "eligible": True, "reason": None, "allowed": False, "warn": None, "leaving": None}
    r.update(kw)
    return r


def fac(rows, **kw):
    return {"id": 1, "form": "fac", "label": "ธันวาคม 2569", "month": "2026-12", "status": "draft", "rows": rows, **kw}


def drv(rows, **kw):
    return {"id": 2, "form": "drv", "label": "ธันวาคม 2569", "month": "2026-12", "status": "draft", "rows": rows, **kw}


def load(data):
    return load_workbook(BytesIO(data), rich_text=True).active


def values(ws):
    return [[c.value for c in r] for r in ws.iter_rows()]


def find(ws, text):
    for r in ws.iter_rows():
        for c in r:
            if c.value is not None and str(c.value) == text:
                return c
    return None


def total_cell(ws):
    c = find(ws, "รวม")
    return ws.cell(row=c.row, column=5)


def test_titles_and_month_underlined():
    ws = load(ax.to_xlsx(fac([row(1)]), filled=False))
    assert ws["A1"].value == "บริษัท สระบุรีวารีเทพ จำกัด"
    assert ws["A2"].value == "รายการเบิกกลางเดือน : ช่าง / ออฟฟิศ / ฝ่ายผลิต"
    assert str(ws["A3"].value) == "เดือน ธันวาคม 2569"
    blocks = list(ws["A3"].value)
    assert blocks[-1].text == "ธันวาคม 2569" and blocks[-1].font.u
    assert ws["A1"].alignment.horizontal == "center" and "A1:I1" in [str(m) for m in ws.merged_cells.ranges]
    ws = load(ax.to_xlsx(drv([row(1, "SB-PD")]), filled=False))
    assert ws["A2"].value == "รายการเบิกกลางเดือน : พนักงานขับรถ"


def test_month_label_from_month_when_no_label():
    assert ax.month_label({"month": "2026-12"}) == "ธันวาคม 2569"
    assert ax.month_label({"month": "2027-01", "label": ""}) == "มกราคม 2570"
    assert ax.month_label({}) == ""
    assert ax.filename(drv([])) == "เบิกกลางเดือน พนักงานขับรถ ธันวาคม 2569.xlsx"
    assert "/" not in ax.filename(fac([]))


def test_foh_headers():
    ws = load(ax.to_xlsx(fac([row(1)]), filled=False))
    head = [ws.cell(row=5, column=k).value for k in range(1, 10)]
    assert head == ["ลำดับ", "Scan No.", "รายชื่อ", "แผนก", "จำนวนเงิน", "ลงชื่อ", "ส่วนกลาง", "ความผิด", "อุปกรณ์/\nอื่น ๆ"]
    assert ws.max_column == 9


def test_driver_headers_have_the_merged_group():
    ws = load(ax.to_xlsx(drv([row(1, "SB-PD")]), filled=False))
    assert [ws.cell(row=5, column=k).value for k in range(1, 6)] == ["ลำดับ", "Scan No.", "รายชื่อ", "แผนก", "รายการเบิก + หัก"]
    assert [ws.cell(row=6, column=k).value for k in range(5, 11)] == ["เบิก\nล่วงหน้า", "ลงชื่อ", "ส่วนกลาง", "Passport", "ความผิด",
                                                                    "อุปกรณ์/\nอื่น ๆ"]
    merged = [str(m) for m in ws.merged_cells.ranges]
    assert "E5:J5" in merged and "A5:A6" in merged and "C5:C6" in merged
    assert ws.max_column == 10


def test_rows_names_bold_and_amount_format():
    ws = load(ax.to_xlsx(fac([row(1, amount=3000), row(2, amount=8000)]), filled=True))
    assert ws["A6"].value == 1 and ws["B6"].value == "SB-FR001" and ws["C6"].value == "นายทดสอบ คนที่1" and ws["C6"].font.b
    assert ws["E6"].value == 3000 and ws["E6"].number_format == "#,##0"
    assert ws["E7"].value == 8000
    assert ws.row_dimensions[6].height >= 20


def test_blank_foh_form_has_no_amounts_or_total():
    ws = load(ax.to_xlsx(fac([row(1), row(2)]), filled=False))
    assert ws["E6"].value is None and ws["E7"].value is None
    assert total_cell(ws).value is None


def test_filled_foh_total_is_the_printed_amounts():
    ws = load(ax.to_xlsx(fac([row(1, amount=3000), row(2, amount=None), row(3, amount=8000)]), filled=True))
    assert ws["E7"].value is None
    assert total_cell(ws).value == 11000 and total_cell(ws).font.b


def test_drivers_always_print_amounts_even_blank():
    ws = load(ax.to_xlsx(drv([row(1, "SB-PD"), row(2, "SB-PD", amount=None), row(3, "SB-PD")]), filled=False))
    assert ws["E7"].value == 3000 and ws["E8"].value is None and ws["E9"].value == 3000
    assert total_cell(ws).value == 6000


def test_ineligible_rows_say_so_and_never_count():
    rows = [row(1), row(2, amount=3000, eligible=False, reason="ยังไม่ได้รับเงินเดือนครั้งแรก · เริ่ม 27/11/2026"),
            row(3, amount=5000, eligible=False, allowed=True)]
    ws = load(ax.to_xlsx(fac(rows), filled=True))
    c = ws["E7"]
    assert c.value == "ยังเบิกไม่ได้" and c.font.sz <= 9 and c.font.color.rgb.endswith("808080")
    assert ws["E8"].value == 5000                                  # the owner allowed it
    assert total_cell(ws).value == 8000
    assert "ยังไม่ได้รับเงินเดือน" not in str(values(ws))           # the reason stays on the screen, not on the paper
    ws = load(ax.to_xlsx(fac(rows), filled=False))                 # the blank form marks them too
    assert ws["E7"].value == "ยังเบิกไม่ได้" and ws["E6"].value is None


def test_blank_numbered_rows_after_the_people():
    ws = load(ax.to_xlsx(fac([row(1), row(2), row(3)]), filled=False))
    nos = [ws.cell(row=r, column=1).value for r in range(6, 6 + 3 + ax.EXTRA_ROWS)]
    assert nos == list(range(1, 4 + ax.EXTRA_ROWS))
    assert all(ws.cell(row=r, column=3).value is None for r in range(9, 9 + ax.EXTRA_ROWS))
    assert find(ws, "รวม").row == 6 + 3 + ax.EXTRA_ROWS


def test_month_end_columns_stay_blank():
    ws = load(ax.to_xlsx(drv([row(k, "SB-PD") for k in range(1, 5)]), filled=True))
    for r in range(7, 11):
        assert all(ws.cell(row=r, column=k).value is None for k in range(6, 11))


def test_print_setup():
    ws = load(ax.to_xlsx(fac([row(k) for k in range(1, 72)]), filled=False))
    assert str(ws.page_setup.paperSize) == "9" and ws.page_setup.orientation == "portrait"
    assert ws.sheet_properties.pageSetUpPr.fitToPage and ws.page_setup.fitToWidth == 1 and ws.page_setup.fitToHeight == 0
    assert ws.print_title_rows.replace("$", "") == "1:5"
    assert ws.page_margins.left <= 0.5 and ws.page_margins.footer == 0
    assert not ws.oddFooter.center.text and not ws.oddFooter.right.text
    assert ws.print_area.endswith(f"$I${find(ws, 'รวม').row}")
    assert ws["C6"].font.name == "Sarabun"
    ws = load(ax.to_xlsx(drv([row(1, "SB-PD")]), filled=False))
    assert ws.print_title_rows.replace("$", "") == "1:6"


def test_formula_like_text_stays_text_and_bad_input_is_safe():
    ws = load(ax.to_xlsx(fac([row(1, name="=HYPERLINK(\"x\")", amount="abc"), "junk"]), filled=True))
    assert ws["C6"].data_type == "s" and ws["E6"].value is None
    ws = load(ax.to_xlsx({"form": "zzz", "rows": None}, filled=True))   # unknown form -> FOH layout, nobody listed
    assert ws["A2"].value.endswith("ฝ่ายผลิต") and total_cell(ws).value == 0
