"""
บันทึกการทำความสะอาดหน้าโรง: the month's A4 sheet for สาธารณสุข / อย. (owner, 14 Dec 2026; design section 7 and 12.4), laid out like the
paper form. Downloaded as Excel so the owner can check it before printing.

Owner's print rules: black and white, font Angsana New, A4 landscape (the grid fits the width; the problem table starts on page 2), the
title in พ.ศ. ("ประจำเดือน ธันวาคม พ.ศ. 2569") and dates DD/MM/<พ.ศ.> on the sheet. The paper counts only what the owner confirmed:
  /  confirmed, or ticked by the owner;  X  rejected or missed (from เริ่มนับ on) -- a weekly point only on its first overdue day, and on
  day 1 when it is still overdue from the month before;  blank  still waiting for the owner, not due, or before เริ่มนับ.
While anything of the month still waits, the sheet says "ฉบับร่าง — ยังมี N รายการรอตรวจ" above the title. Every X has a line in the
problem table (consecutive days of the same thing grouped). ผู้ปฏิบัติงาน is a number per day with the names underneath; ผู้ตรวจสอบ and
"ทวนสอบโดย ... วันที่ ..." are left blank to sign by hand.

Only machine_reports' font, cell and to-bytes helpers are reused: its _setup writes its own "<title> พ.ศ." row and fits one page.
"""
from datetime import date, datetime
from typing import Optional

from openpyxl import Workbook
from openpyxl.styles import Alignment
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.pagebreak import Break

from app import foh_clean as fc
from app.machine_reports import COMPANY, _cell, _font, _to_bytes

TITLE = "บันทึกการทำความสะอาดหน้าโรง"
NOTE = "หมายเหตุ : ถ้าผ่านให้ใส่เครื่องหมาย /  ถ้าไม่ผ่านให้ใส่เครื่องหมาย X"
SIGN = "ทวนสอบโดย ......................................................  วันที่ ............................"
DAY_COLS = 31
FIRST_DAY_COL = 3                       # A = item, B = frequency, C.. = days 1..31
LAST_COL = FIRST_DAY_COL + DAY_COLS - 1
BLANK_PROBLEM_ROWS = 3


def title_text(first: date) -> str:
    return f"{TITLE} ประจำเดือน {fc.TH_MONTHS[first.month - 1]} พ.ศ. {first.year + 543}"


def workers(records: list[dict], employees: dict) -> tuple[dict, dict]:
    """({employee id: number}, {day iso: [numbers]}) from the month's CONFIRMED records that name a worker (ผู้ทำ: the poster unless the
    owner changed it; posters whose posts never count -- the owner's accounts, the office clerk -- are nobody's worker). Numbered in the
    order they first appear."""
    good = sorted([r for r in records if r.get("status") == "confirmed" and r.get("worker_id") and r.get("task_key")],
                  key=lambda r: (str(r.get("day")), str(r.get("done_at") or ""), r.get("id") or 0))
    num: dict = {}
    per_day: dict = {}
    for r in good:
        if r["worker_id"] not in employees:
            continue
        n = num.setdefault(r["worker_id"], len(num) + 1)
        day = str(r.get("day"))[:10]
        if n not in per_day.setdefault(day, []):
            per_day[day].append(n)
    return num, {d: sorted(v) for d, v in per_day.items()}


def _merge(ws, r: int, c1: int, c2: int, value, *, bold: bool = False, left: bool = True, size: int = 16, box: bool = False):
    if box:
        for c in range(c1, c2 + 1):
            _cell(ws, r, c, None)
    x = ws.cell(row=r, column=c1, value=value)
    x.font = _font(bold=bold, size=size)
    x.alignment = Alignment(horizontal="left" if left else "center", vertical="center", wrap_text=True)
    if c2 > c1:
        ws.merge_cells(start_row=r, start_column=c1, end_row=r, end_column=c2)
    return x


def build(grid: dict, records: list[dict], employees: dict, pending: int) -> bytes:
    """The .xlsx from month_grid(..., for_print=True), the month's records and {employee id: employee}. Pure (no database)."""
    first = date.fromisoformat(grid["first"])
    wb = Workbook()
    ws = wb.active
    ws.title = f"{first.month:02d}-{first.year + 543}"
    ws.page_setup.orientation = "landscape"
    ws.page_setup.paperSize = ws.PAPERSIZE_A4
    ws.page_setup.fitToWidth = 1
    ws.page_setup.fitToHeight = 0
    ws.sheet_properties.pageSetUpPr.fitToPage = True
    ws.print_options.horizontalCentered = True
    ws.page_margins.left = ws.page_margins.right = 0.4
    ws.page_margins.top = ws.page_margins.bottom = 0.5
    ws.column_dimensions["A"].width = 30
    ws.column_dimensions["B"].width = 11
    for c in range(FIRST_DAY_COL, LAST_COL + 1):
        ws.column_dimensions[get_column_letter(c)].width = 3.9

    r = 1
    if pending:
        _merge(ws, r, 1, LAST_COL, f"ฉบับร่าง — ยังมี {pending} รายการรอตรวจ", bold=True, left=False, size=18)
        r += 1
    _merge(ws, r, 1, LAST_COL, title_text(first), bold=True, left=False, size=20)
    _merge(ws, r + 1, 1, LAST_COL, COMPANY, left=False)
    r += 3
    _cell(ws, r, 1, "เครื่องจักร/อุปกรณ์", bold=True)
    _cell(ws, r, 2, "ความถี่", bold=True)
    for i in range(DAY_COLS):
        _cell(ws, r, FIRST_DAY_COL + i, i + 1, bold=True)
    r += 1
    ndays = grid["days"]

    def day_cells(row: int, marks: list[str]):
        for i in range(DAY_COLS):
            x = _cell(ws, row, FIRST_DAY_COL + i, (marks[i] or None) if i < len(marks) else None)
            x.font = _font(bold=True, size=16)

    for row in grid["rows"]:
        _cell(ws, r, 1, row["label"], left=True)
        _cell(ws, r, 2, row["freq"])
        day_cells(r, [c["s"] for c in row["cells"]])
        r += 1
    others: dict = {}
    for rec in records:                                      # other items with a confirmed record this month: / only
        task = rec.get("task_key")
        if rec.get("status") != "confirmed" or not task or task in {x["task"] for x in grid["rows"]}:
            continue
        d = fc.as_day(rec.get("day"))
        if d and d.month == first.month and d.year == first.year:
            others.setdefault(task, set()).add(d.day)
    for task in sorted(others, key=lambda k: fc.SORT.get(k, 999)):
        _cell(ws, r, 1, fc.task_label(task), left=True)
        _cell(ws, r, 2, "-")
        day_cells(r, ["/" if (i + 1) in others[task] else "" for i in range(ndays)])
        r += 1
    num, per_day = workers(records, employees)
    _cell(ws, r, 1, "ผู้ปฏิบัติงาน", left=True)
    _cell(ws, r, 2, None)
    for i in range(DAY_COLS):
        d = first.replace(day=i + 1).isoformat() if i < ndays else ""
        x = _cell(ws, r, FIRST_DAY_COL + i, ",".join(str(n) for n in per_day.get(d, [])) or None)
        x.font = _font(size=12)
    r += 1
    _cell(ws, r, 1, "ผู้ตรวจสอบ", left=True)
    for c in range(2, LAST_COL + 1):
        _cell(ws, r, c, None)
    r += 1
    ws.row_dimensions[r - 1].height = 30
    _merge(ws, r, 1, LAST_COL, NOTE)
    r += 1
    names = {n: fc.worker_name(employees.get(eid)) for eid, n in num.items()}
    legend = "   ".join(f"{n} = {names[n]}" for n in sorted(names)) or "-"
    _merge(ws, r, 1, LAST_COL, f"ผู้ปฏิบัติงาน : {legend}")

    ws.row_breaks.append(Break(id=r))                       # the problem table starts on page 2
    r += 2
    _merge(ws, r, 1, LAST_COL, f"บันทึกปัญหาและการแก้ไข ประจำเดือน {fc.TH_MONTHS[first.month - 1]} พ.ศ. {first.year + 543}", bold=True, size=18)
    r += 1
    cols = ((1, 1, "วันที่"), (2, 16, "สาเหตุ"), (17, 28, "การแก้ไข ป้องกัน"), (29, LAST_COL, "ผู้บันทึก"))
    for c1, c2, text in cols:
        _merge(ws, r, c1, c2, text, bold=True, left=False, box=True)
    r += 1
    for p in grid.get("problems") or []:
        cause = f"{p['what']}: {p['cause']}" if p["cause"] else p["what"]
        for (c1, c2, _), value in zip(cols, (p["days"], cause, p["fix"], p["by"])):
            _merge(ws, r, c1, c2, value or None, box=True, left=c1 != 1)
        ws.row_dimensions[r].height = 24 if len(cause) < 70 else 44
        r += 1
    for _ in range(BLANK_PROBLEM_ROWS):
        for c1, c2, _ in cols:
            _merge(ws, r, c1, c2, None, box=True)
        r += 1
    r += 1
    ws.cell(row=r, column=1, value=SIGN).font = _font()
    return _to_bytes(wb)


def print_month(month, now: Optional[datetime] = None) -> tuple[bytes, str]:
    """GET /api/foh-clean/print.xlsx?m=YYYY-MM -> (the file, its name)."""
    fc._require()
    data = fc.month_data(month, now, for_print=True)
    grid = data["grid"]
    emps = fc._employees()
    first = date.fromisoformat(grid["first"])
    return build(grid, data["records"], emps, grid["pending"]), f"foh-cleaning-{first.year + 543}-{first.month:02d}.xlsx"
