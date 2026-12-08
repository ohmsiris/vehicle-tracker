"""
รายการเบิกกลางเดือน (mid-month pay advance) as an Excel file to print -- owner, 7 Dec 2026: "keep the paper's format".

The same paper the office has always used (7_เบิกกลางเดือน[SRB].pdf): the company, the heading and the month centred at the top, then one
row a person in Scan No. order, a few blank numbered rows for someone missing, and a รวม row. Two forms:
* FOH ("fac"): ลำดับ | Scan No. | รายชื่อ | แผนก | จำนวนเงิน | ลงชื่อ | ส่วนกลาง | ความผิด | อุปกรณ์/อื่น ๆ
* Drivers ("drv"): ลำดับ | Scan No. | รายชื่อ | แผนก | "รายการเบิก + หัก" over เบิก ล่วงหน้า | ลงชื่อ | ส่วนกลาง | Passport | ความผิด | อุปกรณ์/อื่น ๆ
* แก่งคอย ("kk", owner 8 Dec 2026): the drivers' layout -- everyone there is ticked for him like the drivers, so its amounts always print.
ส่วนกลาง / Passport / ความผิด / อุปกรณ์ stay blank: they are written at month end on the signed copy.

filled=True prints the amounts and the total. filled=False is the blank FOH form the staff write their amounts on; the drivers' (and
แก่งคอย's) paper always carries the amounts (3,000 for each ticked row, as the paper always had). Someone who cannot draw yet (eligible false, not allowed
by the owner) gets "ยังเบิกไม่ได้" in small grey in the amount cell, so nobody writes there; the reason itself is not printed (the paper
goes round the staff). A4 portrait, one page wide, the heading and column titles repeated on every page, no page footer.

Pure: to_xlsx(sheet, filled) -> bytes. `sheet` = the SHEET of GET /api/advances (form, rows, ...) plus label ("ธันวาคม 2569") / month.
"""
from __future__ import annotations

import math
from io import BytesIO

from openpyxl import Workbook
from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
from openpyxl.cell.rich_text import CellRichText, TextBlock
from openpyxl.cell.text import InlineFont
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

COMPANY = "บริษัท สระบุรีวารีเทพ จำกัด"
TITLES = {"drv": "พนักงานขับรถ", "fac": "ช่าง / ออฟฟิศ / ฝ่ายผลิต", "kk": "แก่งคอย"}
TAB = {"drv": "พนักงานขับรถ", "fac": "ช่าง ออฟฟิศ ฝ่ายผลิต", "kk": "แก่งคอย"}          # a sheet tab cannot hold "/"
AS_IS = ("drv", "kk")                             # ticked for everyone, never confirmed: the amounts always print (app/advances.py AS_IS)
TH_MONTHS = ["มกราคม", "กุมภาพันธ์", "มีนาคม", "เมษายน", "พฤษภาคม", "มิถุนายน", "กรกฎาคม", "สิงหาคม", "กันยายน", "ตุลาคม", "พฤศจิกายน", "ธันวาคม"]
BLOCKED = "ยังเบิกไม่ได้"

# Sarabun, as the app's other printed forms (app/route_sheet.py). Excel draws a Sarabun line 1.853 em tall, so every row below is at least
# that for its font (a shorter row cuts the Thai marks): body 11pt -> 20.4pt in a 22pt row, room for a pen.
FONT = "Sarabun"
SZ, SZ_DEPT, SZ_HEAD, SZ_BLOCKED = 11, 9.5, 9.5, 8
ROW_H, TOTAL_H = 22.0, 24.0
HEAD2_H = 40.0                                    # a two-line column title (อุปกรณ์/ อื่น ๆ) at 9.5pt: 2 x 17.6pt + room
TITLE_H = [30.0, 26.0, 26.0, 6.0]                 # company 15pt, heading 13pt, month 13pt, a little gap before the table
EXTRA_ROWS = 6                                    # blank numbered rows after the people, for someone missing (the paper has 6-7)
MARGIN_LR, MARGIN_T, MARGIN_B = 0.3, 0.35, 0.3   # inches: small (no footer to make room for)

# (key, heading, width in Excel characters). Widths follow the paper's proportions (measured off the scan, 7 Dec 2026).
COLS = {
    "fac": [("no", "ลำดับ", 6.5), ("code", "Scan No.", 10.5), ("name", "รายชื่อ", 28.5), ("dept", "แผนก", 14.0),
            ("amount", "จำนวนเงิน", 11.0), ("sign", "ลงชื่อ", 10.0), ("central", "ส่วนกลาง", 9.0), ("fault", "ความผิด", 9.0),
            ("other", "อุปกรณ์/\nอื่น ๆ", 9.0)],
    "drv": [("no", "ลำดับ", 6.5), ("code", "Scan No.", 10.5), ("name", "รายชื่อ", 24.5), ("dept", "แผนก", 17.0),
            ("amount", "เบิก\nล่วงหน้า", 9.5), ("sign", "ลงชื่อ", 8.5), ("central", "ส่วนกลาง", 8.5), ("passport", "Passport", 8.5),
            ("fault", "ความผิด", 8.5), ("other", "อุปกรณ์/\nอื่น ๆ", 8.5)],
}
COLS["kk"] = COLS["drv"]                          # แก่งคอย's paper: the drivers' columns (Passport among them)
GROUP = "รายการเบิก + หัก"                          # the drivers' heading over เบิก ล่วงหน้า .. อุปกรณ์


def _text(v, n: int = 120) -> str:
    """Trimmed, cut to n, without the control characters an Excel cell cannot hold."""
    return ILLEGAL_CHARACTERS_RE.sub("", str(v if v is not None else "")).strip()[:n]


def _form(sheet: dict) -> str:
    f = (sheet or {}).get("form")
    return f if f in COLS else "fac"


def month_label(sheet: dict) -> str:
    """"ธันวาคม 2569": the sheet's label, else made from its month (YYYY-MM)."""
    lab = _text((sheet or {}).get("label"), 40)
    if lab:
        return lab
    m = _text((sheet or {}).get("month"), 7)
    try:
        y, mm = int(m[:4]), int(m[5:7])
        return f"{TH_MONTHS[mm - 1]} {y + 543}"
    except (ValueError, IndexError):
        return ""


def heading(form: str) -> str:
    return f"รายการเบิกกลางเดือน : {TITLES.get(form, TITLES['fac'])}"


def filename(sheet: dict) -> str:
    """The download's name, e.g. "เบิกกลางเดือน พนักงานขับรถ ธันวาคม 2569.xlsx" (no "/" in a file name)."""
    return f"เบิกกลางเดือน {TAB[_form(sheet)]} {month_label(sheet)}".strip() + ".xlsx"


def _amount(v):
    try:
        x = float(v)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(x) or x == 0:            # NaN / inf, or 0 (nothing drawn) -> nothing printed
        return None
    return int(x) if x.is_integer() else round(x, 2)


def blocked(row: dict) -> bool:
    """Cannot draw this month: not eligible and the owner has not allowed it."""
    return row.get("eligible", True) is False and not row.get("allowed")


def lines(sheet: dict, filled: bool) -> tuple[list[dict], float | None]:
    """What the paper prints: one {no, code, name, dept, amount, blocked} a person, and the total (None = left blank). The drivers' paper
    always shows its amounts; the FOH one only when filled. A blocked row never prints an amount, and the total is the sum of what is
    printed (so the paper adds up)."""
    form = _form(sheet)
    show = filled or form in AS_IS
    out, total = [], 0.0
    for i, r in enumerate([r for r in (sheet or {}).get("rows") or [] if isinstance(r, dict)], start=1):
        b = blocked(r)
        amt = None if b or not show else _amount(r.get("amount"))
        total += amt or 0
        out.append({"no": i, "code": _text(r.get("code"), 20), "name": _text(r.get("name")), "dept": _text(r.get("dept"), 60),
                    "amount": amt, "blocked": b})
    t = round(total, 2)
    return out, ((int(t) if float(t).is_integer() else t) if show else None)


def to_xlsx(sheet: dict, filled: bool = False) -> bytes:
    form = _form(sheet)
    cols = COLS[form]
    keys = [k for k, _, _ in cols]
    ncol = len(cols)
    last = get_column_letter(ncol)
    at = {k: i + 1 for i, k in enumerate(keys)}
    rows, total = lines(sheet, filled)

    thin = Side(style="thin", color="000000")
    box = Border(left=thin, right=thin, top=thin, bottom=thin)
    f = lambda size=SZ, bold=False, color="000000": Font(name=FONT, size=size, bold=bold, color=color)
    center = Alignment(horizontal="center", vertical="center", shrink_to_fit=True)
    center_wrap = Alignment(horizontal="center", vertical="center", wrap_text=True)
    left = Alignment(horizontal="left", vertical="center", shrink_to_fit=True, indent=1)
    right = Alignment(horizontal="right", vertical="center", shrink_to_fit=True, indent=1)
    grey = PatternFill("solid", fgColor="F2F2F2")
    money = "#,##0"

    wb = Workbook()
    ws = wb.active
    ws.title = TAB[form]
    for k, _, w in cols:
        ws.column_dimensions[get_column_letter(at[k])].width = w

    # the titles, centred across the table (on every page, as the paper)
    r = 1
    label = month_label(sheet)
    for text, size, h in ((COMPANY, 15, TITLE_H[0]), (heading(form), 13, TITLE_H[1]), (None, 13, TITLE_H[2])):
        ws.merge_cells(f"A{r}:{last}{r}")
        c = ws.cell(row=r, column=1)
        if text is None:                                     # เดือน <month>, the month underlined (written in by hand on the old paper)
            bold = InlineFont(rFont=FONT, sz=size, b=True)
            under = InlineFont(rFont=FONT, sz=size, b=True, u="singleAccounting")     # drawn under the text (a plain underline crosses Sarabun's digits)
            c.value = CellRichText(TextBlock(bold, "เดือน "), TextBlock(under, label or " " * 24))
        else:
            c.value = text
        c.font = f(size, True)
        c.alignment = Alignment(horizontal="center", vertical="center")
        ws.row_dimensions[r].height = h
        r += 1
    ws.row_dimensions[r].height = TITLE_H[3]
    r += 1

    # the column titles
    head_top = r
    if form in AS_IS:                                       # the drivers' two-row heading (แก่งคอย's too)
        a = at["amount"]
        for k, th, _ in cols:
            if k in ("no", "code", "name", "dept"):
                ws.merge_cells(start_row=r, start_column=at[k], end_row=r + 1, end_column=at[k])
                c = ws.cell(row=r, column=at[k], value=th)
                c.font, c.alignment = f(SZ_HEAD + 1, True), center_wrap
            else:
                c = ws.cell(row=r + 1, column=at[k], value=th)
                c.font, c.alignment = f(SZ_HEAD, True), center_wrap
        ws.merge_cells(start_row=r, start_column=a, end_row=r, end_column=ncol)
        c = ws.cell(row=r, column=a, value=GROUP)
        c.font, c.alignment = f(SZ_HEAD + 1, True), center
        ws.row_dimensions[r].height = 20
        ws.row_dimensions[r + 1].height = HEAD2_H
        r += 2
    else:
        for k, th, _ in cols:
            c = ws.cell(row=r, column=at[k], value=th)
            c.font, c.alignment = f(SZ_HEAD + (1 if k in ("no", "code", "name", "dept", "amount") else 0), True), center_wrap
        ws.row_dimensions[r].height = HEAD2_H
        r += 1
    for rr in range(head_top, r):
        for k in range(1, ncol + 1):
            ws.cell(row=rr, column=k).border = box
    head_end = r - 1

    # one row a person, then blank numbered rows
    for p in rows:
        ws.cell(row=r, column=at["no"], value=p["no"]).font = f()
        ws.cell(row=r, column=at["code"], value=p["code"] or None).font = f()
        ws.cell(row=r, column=at["name"], value=p["name"] or None).font = f(SZ, True)
        ws.cell(row=r, column=at["dept"], value=p["dept"] or None).font = f(SZ_DEPT)
        a = ws.cell(row=r, column=at["amount"])
        if p["blocked"]:
            a.value, a.font, a.fill = BLOCKED, f(SZ_BLOCKED, color="808080"), grey
        elif p["amount"] is not None:
            a.value, a.font = p["amount"], f()
            a.number_format = money if isinstance(p["amount"], int) else "#,##0.00"
        for k in keys:
            c = ws.cell(row=r, column=at[k])
            c.border = box
            c.alignment = {"no": center, "code": center, "name": left, "dept": center}.get(k, right if k == "amount" and not p["blocked"] else center)
        ws.row_dimensions[r].height = ROW_H
        r += 1
    for n in range(len(rows) + 1, len(rows) + EXTRA_ROWS + 1):
        ws.cell(row=r, column=at["no"], value=n).font = f()
        for k in keys:
            ws.cell(row=r, column=at[k]).border = box
            ws.cell(row=r, column=at[k]).alignment = center
        ws.row_dimensions[r].height = ROW_H
        r += 1

    # รวม
    ws.merge_cells(start_row=r, start_column=1, end_row=r, end_column=at["dept"])
    c = ws.cell(row=r, column=1, value="รวม")
    c.font, c.alignment = f(SZ, True), center
    t = ws.cell(row=r, column=at["amount"], value=total)
    t.font, t.alignment = f(SZ, True), right
    t.number_format = money if total is None or isinstance(total, int) else "#,##0.00"
    for k in range(1, ncol + 1):
        ws.cell(row=r, column=k).border = box
    ws.row_dimensions[r].height = TOTAL_H

    # print: A4 portrait, one page wide (Excel picks the scale), the titles on every page, small margins, no header / footer
    ws.print_title_rows = f"1:{head_end}"
    ws.print_area = f"A1:{last}{r}"
    ws.page_setup.paperSize = ws.PAPERSIZE_A4
    ws.page_setup.orientation = "portrait"
    ws.page_setup.fitToWidth, ws.page_setup.fitToHeight = 1, 0
    ws.sheet_properties.pageSetUpPr.fitToPage = True
    ws.print_options.horizontalCentered = True
    ws.page_margins.left = ws.page_margins.right = MARGIN_LR
    ws.page_margins.top, ws.page_margins.bottom = MARGIN_T, MARGIN_B
    ws.page_margins.header = ws.page_margins.footer = 0
    ws.sheet_view.showGridLines = False
    ws.freeze_panes = f"A{head_end + 1}"
    for row in ws.iter_rows():                                  # a name typed as "=..." is text, never a formula
        for c in row:
            if c.data_type == "f":
                c.data_type = "s"
    out = BytesIO()
    wb.save(out)
    return out.getvalue()
