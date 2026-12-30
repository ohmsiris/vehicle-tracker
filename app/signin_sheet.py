"""
ใบลงชื่อ สระบุรี: the sign-in sheets kept beside the finger scanner, for the day it does not work (owner, 30 Dec 2026: "the manual sheet I
use for every month, just in case the finger scan doesn't work ... remove all the people that don't work anymore, and then have it so that
I could download every month. This is for Saraburi only, but for both drivers and front of house, these are separate sheets").

The paper is his own (two Word files, ใบลงชื่อ พนักงานขับรถ and ใบลงชื่อ ช่าง + ออฟฟิศ + ฝ่ายผลิต), now made from IceBox for a pay month:
* One file a group (GROUPS): พนักงานขับรถ (the SB-PD codes and anyone whose position is a พนักงานขับรถ), and everyone else of สระบุรี.
* Who is on it: whoever is of สระบุรี in the pay month (advances.listed: not gone before the 26th that opens it, not starting after its
  25th), HQ-paid staff too, by employee number; then a few empty lines for someone new. No used-up code numbers as on the old paper.
* The days run as the pay month does, five to a sheet as on his paper: 26-31, 1-5, 6-10, 11-15, 16-20, 21-25, a tab each, so the halves
  (26-10, 11-25) end on a sheet. Every day has เข้า and ออก, each a box with his diagonal line: name above it, time below. A box is as
  wide as on his paper (2.1 cm; 1.85 cm on the six-day sheet), and taller, because the list is shorter.
* Every page is headed with the whole round, "รอบ 26 ธ.ค. 69 - 25 ม.ค. 70", never a calendar month, and a day is its number alone (owner,
  30 Dec 2026: "can we do 26-25 instead and day of the week isnt necessary"). Nothing is left to write by hand.
* Print rules: A4 landscape, Sarabun, margins 0.5 cm, no page numbers, white backgrounds, the headings on every page. All tabs are
  selected when the file opens, so one print gives the whole month. Burmese beside เข้า / ออก on the front of house sheet.
  Names and codes only: no pay. Who may download: whoever has the แบบฟอร์ม page (/api/forms).

The rules are pure (tests/test_signin_sheet.py); load() reads through app/supabase.py.
"""
from __future__ import annotations

import math
from datetime import date
from io import BytesIO

from openpyxl import Workbook
from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
from openpyxl.cell.rich_text import CellRichText, TextBlock
from openpyxl.cell.text import InlineFont
from openpyxl.styles import Alignment, Border, Font, Side
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.pagebreak import Break

from app import advances, employees, timeslip
from app.driver_list import TH_SHORT

TITLE = "ใบลงชื่อ"
BRANCH = "สระบุรี"
DRIVER = "พนักงานขับรถ"
DRIVER_CODE = "SB-PD"
GROUPS = {"drivers": "พนักงานขับรถ", "front": "ช่าง / ออฟฟิศ / ฝ่ายผลิต"}
FILE_GROUPS = {"drivers": "พนักงานขับรถ", "front": "ช่าง ออฟฟิศ ฝ่ายผลิต"}
BLOCKS = ((26, 31), (1, 5), (6, 10), (11, 15), (16, 20), (21, 25))
MY_IN, MY_OUT = "ဝင်", "ထွက်"

FONT, MYF = "Sarabun", "Myanmar Text"
MAX_ROWS = 28                                    # people on one sheet of paper at most (his paper had 31, at 0.6 cm a row)
BLANK_LINES = 3                                  # at least this many empty lines, for someone new
# Printed at 100% (a fitted page would ignore the page breaks), so the sizes are real: A4 landscape less the margins is 1084 pixels
# (1/96 inch) by 566 points; the table keeps under both, as a printer driver may round a column up.
CODE_PX, NAME_PX, BOX_PX = 64, 158, 82
CODE_PX_6, NAME_PX_6, BOX_PX_6 = 62, 142, 70     # the sheet with six days (his paper narrows it too)
DAY_H, HEAD_H, HEAD_H_MY, PAGE_H = 34.5, 32.25, 36.0, 560.0
MARGIN = 0.2


class SheetError(ValueError):
    """Refused, with a message shown as it is (HTTP 400)."""


# --------------------------------------------------------------------------------------------- the rules (pure)
def _text(v, n: int = 120) -> str:
    return ILLEGAL_CHARACTERS_RE.sub("", str(v or "")).strip()[:n]


def is_driver(e: dict) -> bool:
    return str(e.get("code") or "").upper().startswith(DRIVER_CODE) or str(e.get("position") or "").strip().startswith(DRIVER)


def people(rows: list[dict], group: str, month: str) -> list[dict]:
    """[{code, name}] of a group in a pay month, by employee number."""
    if group not in GROUPS:
        raise SheetError("ไม่รู้จักใบลงชื่อนี้")
    start, end = timeslip.period_bounds(month)
    got = [e for e in rows or [] if advances.listed(e, start, end, (BRANCH,)) and is_driver(e) == (group == "drivers")]
    got.sort(key=lambda e: timeslip.code_key(e.get("code")))
    return [{"code": _text(e.get("code")), "name": _text(employees.with_foreign_name(e.get("full_name"), e.get("nickname")))} for e in got]


def blocks(month: str) -> list[list[date]]:
    """The dates of each tab; a day the month does not have (31, or 29-31 in February) is left out."""
    return [[d for d in (timeslip.row_date(n, month) for n in range(a, b + 1)) if d] for a, b in BLOCKS]


def pages(rows: list[dict]) -> list[list[dict]]:
    """The people a sheet of paper at a time, the same number of lines on each; the lines left over are the empty ones at the end."""
    count = math.ceil((len(rows) + BLANK_LINES) / MAX_ROWS)
    per = math.ceil((len(rows) + BLANK_LINES) / count)
    lines = list(rows) + [{"code": "", "name": ""}] * (per * count - len(rows))
    return [lines[i:i + per] for i in range(0, len(lines), per)]


def round_text(month: str) -> str:
    """'2027-01' -> '26 ธ.ค. 69 - 25 ม.ค. 70'."""
    return " - ".join(f"{d.day} {TH_SHORT[d.month]} {(d.year + 543) % 100:02d}" for d in timeslip.period_bounds(month))


def file_name(group: str, month: str) -> str:
    return f"{TITLE} {BRANCH} ({FILE_GROUPS[group]}) {round_text(month)}.xlsx"


# --------------------------------------------------------------------------------------------- the paper (pure)
def _width(px: int) -> float:
    return round((px - 5) / 7, 2)                # Excel's column width for a number of pixels (Calibri 11, the workbook's own font)


def _head(word: str, burmese: str):
    if not burmese:
        return f"{word}\nชื่อ / เวลา"
    f = lambda name, size, bold=False: InlineFont(rFont=name, sz=size, b=bold)
    return CellRichText(TextBlock(f(FONT, 9.5, True), f"{word} "), TextBlock(f(MYF, 8), burmese), TextBlock(f(FONT, 9.5, True), "\nชื่อ / เวลา"))


def _tab(wb: Workbook, group: str, month: str, days: list[date], sheets: list[list[dict]]) -> None:
    six = len(days) > 5
    code_px, name_px, box_px = (CODE_PX_6, NAME_PX_6, BOX_PX_6) if six else (CODE_PX, NAME_PX, BOX_PX)
    burmese = group == "front"
    ncol = 2 + 2 * len(days)
    thin, thick = Side(style="thin", color="000000"), Side(style="medium", color="000000")
    center = Alignment(horizontal="center", vertical="center", wrap_text=True)
    fit = Alignment(horizontal="center", vertical="center", shrink_to_fit=True)
    left = Alignment(horizontal="left", vertical="center", shrink_to_fit=True, indent=1)

    def border(col: int, diagonal: bool = False) -> Border:              # a thicker line where a day begins and ends
        starts, ends = col >= 3 and col % 2 == 1, col == ncol
        extra = {"diagonal": thin, "diagonalUp": True} if diagonal else {}
        return Border(left=thick if starts else thin, right=thick if ends else thin, top=thin, bottom=thin, **extra)

    first, last = days[0].day, days[-1].day
    ws = wb.create_sheet(f"{first}-{last}")
    for col, px in enumerate([code_px, name_px] + [box_px] * (ncol - 2), start=1):
        ws.column_dimensions[get_column_letter(col)].width = _width(px)

    ws.merge_cells("A1:B1")
    ws["A1"] = f"{TITLE} รอบ {round_text(month)}\n{GROUPS[group]} - {BRANCH}"
    for i, d in enumerate(days):
        col = 3 + 2 * i
        ws.merge_cells(start_row=1, start_column=col, end_row=1, end_column=col + 1)
        ws.cell(row=1, column=col, value=d.day)
        ws.cell(row=2, column=col, value=_head("เข้า", MY_IN if burmese else ""))
        ws.cell(row=2, column=col + 1, value=_head("ออก", MY_OUT if burmese else ""))
    ws["A2"], ws["B2"] = "รหัส", "ชื่อ"
    for r in (1, 2):
        for col in range(1, ncol + 1):
            c = ws.cell(row=r, column=col)
            c.border, c.alignment = border(col), center
            c.font = Font(name=FONT, size=(9 if col < 3 else 16) if r == 1 else 9.5, bold=True, color="000000")
    head_h = HEAD_H_MY if burmese else HEAD_H
    ws.row_dimensions[1].height, ws.row_dimensions[2].height = DAY_H, head_h

    row_h = math.floor((PAGE_H - DAY_H - head_h) / len(sheets[0]) / 0.75) * 0.75      # whole pixels: Excel rounds to them
    r = 3
    for n, page in enumerate(sheets):
        for p in page:
            for col in range(1, ncol + 1):
                c = ws.cell(row=r, column=col)
                c.border = border(col, diagonal=col >= 3)
                if col < 3:
                    c.value = (p["code"] if col == 1 else p["name"]) or None
                    c.alignment, c.font = fit if col == 1 else left, Font(name=FONT, size=9 if col == 1 else 10, color="000000")
                    if c.data_type == "f":                                  # a name typed as "=..." is text, never a formula
                        c.data_type = "s"
            ws.row_dimensions[r].height = row_h
            r += 1
        if n < len(sheets) - 1:
            ws.row_breaks.append(Break(id=r - 1))

    ws.print_title_rows = "1:2"
    ws.print_area = f"A1:{get_column_letter(ncol)}{r - 1}"
    ws.page_setup.paperSize = ws.PAPERSIZE_A4
    ws.page_setup.orientation = "landscape"
    ws.page_setup.scale = 100
    ws.print_options.horizontalCentered = True
    ws.page_margins.left = ws.page_margins.right = ws.page_margins.top = ws.page_margins.bottom = MARGIN
    ws.page_margins.header = ws.page_margins.footer = 0
    ws.sheet_view.showGridLines = False
    ws.sheet_view.tabSelected = True                                       # every tab: one print is the whole month
    ws.freeze_panes = "C3"


def to_xlsx(group: str, month: str, rows: list[dict]) -> bytes:
    if not rows:
        raise SheetError(f"ไม่มีพนักงาน {BRANCH} ในงวดนี้")
    wb = Workbook()
    wb.remove(wb.active)
    sheets = pages(rows)
    for days in blocks(month):
        _tab(wb, group, month, days, sheets)
    out = BytesIO()
    wb.save(out)
    return out.getvalue()


# --------------------------------------------------------------------------------------------- with the database
def load(group: str, month: str) -> list[dict]:
    from app import supabase
    return people(supabase.select_all("employees", {"select": timeslip.EMP_COLS, "order": "code.asc,id.asc"}), group, month)


def file(group: str, month: str) -> tuple[bytes, str]:
    if group not in GROUPS:
        raise SheetError("ไม่รู้จักใบลงชื่อนี้")
    return to_xlsx(group, month, load(group, month)), file_name(group, month)
