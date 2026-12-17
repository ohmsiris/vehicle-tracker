"""
ใบตรวจก่อนรับเงินเบิก: the drivers' check before the mid-month advance is paid (owner, 16 / 17 Dec 2026: "the midmonth advance checker
sheet ... available for download in excel format in this forms page ... update according to who เบิก who didnt and to the month as well,
have it so that I can tick whether to have which fields to fill, น้ำกลั่น เลขไมล์ ใบขับขี่ are the selections, but default is the former
two only").

The paper is the one he approved on 16 Nov 2026 (Ticketing\\ใบตรวจก่อนรับเงินเบิก.xlsx), now made from IceBox for a pay month:
* One tab a branch: สระบุรี, แก่งคอย. A row a driver who draws the advance this pay month -- an amount over 0 on that month's
  เบิกกลางเดือน sheet (app/advances.py: the drivers' sheet of สระบุรี, the drivers among แก่งคอย's one sheet). Who does not draw is
  not on the paper (the page names them, so nobody is dropped unseen).
* "รถ <number> · <name>": the trucks he is the main driver of (the fleet list, matched by name within his branch, as the pay page does;
  several = "รถ 7, 9, 17, 24"), ordered by truck as the paper was, so the checker walks the yard in order. สระบุรี's หน้าโรง drivers
  swap trucks: they come last under "พขร.หน้าโรง (เขียนเลขรถที่ใช้)" with "รถ ......." to write in -- so does anyone with no truck.
* Columns: ล้างรถ always, then the ones ticked of น้ำกลั่น / เลขไมล์ / ใบขับขี่ (default the first two).
* Print rules: A4 portrait, Sarabun, small margins, no page numbers, the column titles on every page, white backgrounds (no grey), the
  month in the title. No pay figure is printed: only who draws.

The rules are pure (tests/test_advance_check.py); load() reads through app/supabase.py.
"""
from __future__ import annotations

import re
from datetime import date
from io import BytesIO
from typing import Optional

from openpyxl import Workbook
from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
from openpyxl.styles import Alignment, Border, Font, Side
from openpyxl.utils import get_column_letter

TITLE = "ใบตรวจก่อนรับเงินเบิก"
SRB, KK = "สระบุรี", "แก่งคอย"
BRANCHES = ((SRB, "drv"), (KK, "kk"))            # (branch, the เบิกกลางเดือน sheet its drivers are on)
FIELDS = (("wash", "ล้างรถ"), ("water", "น้ำกลั่น"), ("mileage", "เลขไมล์"), ("licence", "ใบขับขี่"))
ALWAYS = ("wash",)
CHOICES = ("water", "mileage", "licence")         # the ticks on the forms page
DEFAULT = ("water", "mileage")
DRIVER = "พนักงานขับรถ"
FRONT = "พนักงานขับรถหน้าโรง"
FLOAT_HEAD = "พขร.หน้าโรง (เขียนเลขรถที่ใช้)"
BLANK_TRUCK = "......."
TH_MONTHS = ["", "มกราคม", "กุมภาพันธ์", "มีนาคม", "เมษายน", "พฤษภาคม", "มิถุนายน", "กรกฎาคม", "สิงหาคม", "กันยายน", "ตุลาคม",
             "พฤศจิกายน", "ธันวาคม"]

FONT = "Sarabun"
SZ, SZ_HEAD, SZ_TITLE = 11, 11, 15
ROW_H, HEAD_H, TITLE_H = 20.5, 22.0, 30.0        # Excel draws a Sarabun line 1.853 em tall: 11pt needs 20.4pt
NAME_W, PAGE_W = 44.0, 96.0                      # the name column, and the table's whole width in Excel characters (A4 portrait)
WIDE = {"mileage": 1.6}                          # a mileage is written as a number: a wider box
ONE_PAGE = 48                                    # up to this many rows the tab is fitted to one sheet of paper


class CheckError(ValueError):
    """Refused, with a message shown as it is (HTTP 400)."""


# --------------------------------------------------------------------------------------------- the rules (pure)
def _norm(v) -> str:
    return re.sub(r"\s+", " ", str(v or "")).strip()


def _cell_text(v, n: int = 120) -> str:
    return ILLEGAL_CHARACTERS_RE.sub("", str(v or "")).strip()[:n]


def label(month: str) -> str:
    """'2026-12' -> 'ธันวาคม 2569'."""
    return f"{TH_MONTHS[int(month[5:7])]} {int(month[:4]) + 543}"


def fields_of(text) -> list[str]:
    """The columns of the paper: ล้างรถ, then the ticked ones in the paper's order. None = the default; '' or 'none' = ล้างรถ only."""
    if text is None:
        picked = set(DEFAULT)
    else:
        picked = {x.strip() for x in (text.split(",") if isinstance(text, str) else text) if str(x).strip()}
        bad = picked - set(CHOICES) - {"none"}
        if bad:
            raise CheckError("ช่องที่เลือกไม่ถูกต้อง")
    return [k for k, _ in FIELDS if k in ALWAYS or k in picked]


def is_driver(position) -> bool:
    return _norm(position).startswith(DRIVER)


def person_name(e: dict) -> str:
    """"ภาคิไนย อาศัยนา (มอส)": the nickname only when it says more than the name (not his first name again, not in it already)."""
    name, nick = _norm(e.get("full_name") or e.get("name")), _norm(e.get("nickname"))
    if nick and name and nick != name.split(" ")[0] and nick.lower() not in name.lower():
        return f"{name} ({nick})"
    return name or nick


def truck_key(number) -> tuple:
    n = _norm(number)
    return (0, int(n), "") if n.isdigit() else (1, 0, n)


def trucks_by_driver(drivers: list[dict], vehicles: list[dict]) -> dict:
    """(branch, driver's name) -> his trucks' numbers, in order: the fleet's main driver, matched by full name within the truck's branch
    (as the pay page does: both branches have a #6). Retired trucks are left out."""
    names = {d["id"]: _norm(d.get("name")) for d in drivers or []}
    out: dict = {}
    for v in vehicles or []:
        name = names.get(v.get("main_driver_id"))
        number = _norm(v.get("vehicle_number")) or _norm(v.get("plate_number"))
        if name and number and v.get("active") is not False:
            got = out.setdefault((v.get("branch"), name), [])
            if number not in got:
                got.append(number)
    for k in out:
        out[k].sort(key=truck_key)
    return out


def drew(row: dict) -> bool:
    try:
        return float(row.get("amount") or 0) > 0
    except (TypeError, ValueError):
        return False


def branch_lines(branch: str, form: str, rows: list[dict], employees: dict, trucks: dict) -> dict:
    """One branch's paper: {branch, fixed: [{trucks, name, code}], floating: [...], left_out: [name]}.
    rows = that month's sheet rows (employee_id, code, name, amount); employees = {id: employee}. The drivers' sheet of สระบุรี is all
    drivers; on แก่งคอย's sheet only those whose position is a driver's. Who draws nothing is left out (and named in left_out)."""
    fixed, floating, left_out = [], [], []
    for r in rows or []:
        e = employees.get(r.get("employee_id")) or {}
        if form != "drv" and not is_driver(e.get("position")):
            continue
        name = person_name(e) if e else _norm(r.get("name"))
        code = _norm(e.get("code") or r.get("code"))
        if not drew(r):
            left_out.append({"code": code, "name": name})
            continue
        own = trucks.get((branch, _norm(e.get("full_name") or r.get("name")))) or []
        swaps = branch == SRB and _norm(e.get("position")).startswith(FRONT)
        line = {"code": code, "name": name, "trucks": [] if swaps else own}
        (floating if swaps or not own else fixed).append(line)
    fixed.sort(key=lambda x: (truck_key(x["trucks"][0]), x["code"]))
    floating.sort(key=lambda x: x["code"])
    left_out.sort(key=lambda x: x["code"])
    return {"branch": branch, "fixed": fixed, "floating": floating, "left_out": left_out}


def line_text(line: dict) -> str:
    """"รถ 1  ·  รวม ขอนบกกลาง", "รถ 7, 9, 17, 24  ·  ...", "รถ .......  ·  ..." (the paper's spacing)."""
    trucks = ", ".join(line.get("trucks") or []) or BLANK_TRUCK
    return f"รถ {trucks}  ·  {line['name']}"


def summary(month: str, papers: list[dict], missing: list[str]) -> dict:
    """GET /api/advances/check-sheet: per branch how many are on the paper and who is left out (did not draw). missing = branches whose
    เบิกกลางเดือน sheet of the month is not made yet."""
    return {"month": month, "label": label(month), "choices": [{"key": k, "label": t, "on": k in DEFAULT} for k, t in FIELDS if k in CHOICES],
            "always": [t for k, t in FIELDS if k in ALWAYS],
            "branches": [{"branch": p["branch"], "count": len(p["fixed"]) + len(p["floating"]),
                          "left_out": [x["name"] for x in p["left_out"]]} for p in papers],
            "missing": missing}


def file_name(month: str) -> str:
    return f"{TITLE} {label(month)}.xlsx"


# --------------------------------------------------------------------------------------------- the paper (pure)
def widths(fields: list[str]) -> list[float]:
    """The name column, then the boxes sharing the rest of an A4 width (a mileage box wider)."""
    weights = [WIDE.get(k, 1.0) for k in fields]
    rest = PAGE_W - NAME_W
    return [NAME_W] + [round(rest * w / sum(weights), 1) for w in weights]


def to_xlsx(month: str, papers: list[dict], fields: list[str]) -> bytes:
    heads = dict(FIELDS)
    ncol = 1 + len(fields)
    last = get_column_letter(ncol)
    thin = Side(style="thin", color="000000")
    box = Border(left=thin, right=thin, top=thin, bottom=thin)
    font = lambda size=SZ, bold=False: Font(name=FONT, size=size, bold=bold, color="000000")
    left = Alignment(horizontal="left", vertical="center", shrink_to_fit=True, indent=1)
    center = Alignment(horizontal="center", vertical="center", shrink_to_fit=True)

    wb = Workbook()
    wb.remove(wb.active)
    for p in papers:
        lines = p["fixed"] + p["floating"]
        if not lines:
            continue
        ws = wb.create_sheet(p["branch"])
        for i, w in enumerate(widths(fields), start=1):
            ws.column_dimensions[get_column_letter(i)].width = w
        ws.merge_cells(f"A1:{last}1")
        c = ws.cell(row=1, column=1, value=f"{TITLE} · สาขา{p['branch']} · {label(month)}")
        c.font, c.alignment = font(SZ_TITLE, True), Alignment(horizontal="center", vertical="center")
        ws.row_dimensions[1].height = TITLE_H
        for i, t in enumerate(["รถ · ชื่อ"] + [heads[k] for k in fields], start=1):
            c = ws.cell(row=2, column=i, value=t)
            c.font, c.border = font(SZ_HEAD, True), box
            c.alignment = left if i == 1 else center
        ws.row_dimensions[2].height = HEAD_H
        r = 3

        def row(text, bold=False):
            nonlocal r
            ws.cell(row=r, column=1, value=_cell_text(text)).font = font(SZ, bold)
            for i in range(1, ncol + 1):
                ws.cell(row=r, column=i).border = box
                ws.cell(row=r, column=i).alignment = left if i == 1 else center
            ws.row_dimensions[r].height = ROW_H
            r += 1

        for ln in p["fixed"]:
            row(line_text(ln))
        if p["floating"]:
            if p["branch"] == SRB:
                row(FLOAT_HEAD, bold=True)
            for ln in p["floating"]:
                row(line_text(ln))

        ws.print_title_rows = "1:2"
        ws.print_area = f"A1:{last}{r - 1}"
        ws.page_setup.paperSize = ws.PAPERSIZE_A4
        ws.page_setup.orientation = "portrait"
        ws.page_setup.fitToWidth = 1
        ws.page_setup.fitToHeight = 1 if r - 3 <= ONE_PAGE else 0
        ws.sheet_properties.pageSetUpPr.fitToPage = True
        ws.print_options.horizontalCentered = True
        ws.page_margins.left = ws.page_margins.right = 0.25
        ws.page_margins.top, ws.page_margins.bottom = 0.3, 0.25
        ws.page_margins.header = ws.page_margins.footer = 0
        ws.sheet_view.showGridLines = False
        for rw in ws.iter_rows():                    # a name typed as "=..." is text, never a formula
            for cc in rw:
                if cc.data_type == "f":
                    cc.data_type = "s"
    if not wb.sheetnames:
        raise CheckError("ยังไม่มีพนักงานขับรถที่เบิกในงวดนี้")
    out = BytesIO()
    wb.save(out)
    return out.getvalue()


# --------------------------------------------------------------------------------------------- with the database
def check_month(month, today: date) -> str:
    from app import advances
    month = _norm(month) or advances.month_of(today)
    if not advances.valid_month(month):
        raise CheckError("เดือนไม่ถูกต้อง (ใช้ ค.ศ. เช่น 2026-12)")
    if month < advances.FIRST_MONTH:
        raise CheckError(f"ใบเบิกกลางเดือนเริ่มที่งวด {label(advances.FIRST_MONTH)}")
    if month > advances.add_month(advances.month_of(today), 1):
        raise CheckError("ยังไม่ถึงงวดนี้")
    return month


def months(today: date) -> list[dict]:
    """The pay months the picker offers: from the first เบิกกลางเดือน month to today's, newest first."""
    from app import advances
    out, m = [], advances.month_of(today)
    while m >= advances.FIRST_MONTH and len(out) < 12:
        out.append({"month": m, "label": label(m)})
        m = advances.add_month(m, -1)
    return out


def load(month: str) -> tuple[list[dict], list[str]]:
    """(the two branches' papers, the branches whose เบิกกลางเดือน sheet of the month is not made yet)."""
    from app import supabase
    sheets = {(s.get("branch"), s.get("form")): s for s in supabase.select("advance_sheets", {"select": "id,branch,form", "month": f"eq.{month}"}) or []}
    ids = [str(sheets[k]["id"]) for k in BRANCHES if k in sheets]
    rows = supabase.select_all("advance_rows", {"select": "sheet_id,employee_id,code,name,amount", "sheet_id": f"in.({','.join(ids)})",
                                                "order": "id.asc"}) if ids else []
    employees = {e["id"]: e for e in supabase.select_all("employees", {"select": "id,code,full_name,nickname,position,branch", "order": "id.asc"})}
    trucks = trucks_by_driver(supabase.select_all("drivers", {"select": "id,name", "order": "id.asc"}),
                              supabase.select_all("vehicles", {"select": "id,vehicle_number,plate_number,branch,main_driver_id,active", "order": "id.asc"}))
    papers, missing = [], []
    for branch, form in BRANCHES:
        sheet = sheets.get((branch, form))
        if not sheet:
            missing.append(branch)
        mine = [r for r in rows if sheet and r.get("sheet_id") == sheet["id"]]
        papers.append(branch_lines(branch, form, mine, employees, trucks))
    return papers, missing


def view(month, today: date) -> dict:
    month = check_month(month, today)
    papers, missing = load(month)
    return {**summary(month, papers, missing), "months": months(today)}


def file(month, today: date, fields=None) -> tuple[bytes, str]:
    month = check_month(month, today)
    picked = fields_of(fields)
    papers, _missing = load(month)
    return to_xlsx(month, papers, picked), file_name(month)
