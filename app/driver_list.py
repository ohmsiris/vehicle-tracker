"""
รายชื่อคนขับและรถ: the three sheets taped at the หน้าโรง window of สระบุรี, and one of แก่งคอย (owner, 22 Dec 2026: "need to be able to download this from the
แบบฟอร์ม tab. so it auto updates and I dont have to manual everything") -- who drives which truck and the number to ring.

The paper is his own (three A4 sheets side by side), now filled from IceBox each time it is downloaded -- ทะเบียนรถ and รายชื่อพนักงาน are
the truth, so a new driver, a truck that changed hands or a new phone number is on the next copy:
* พนักงานขับรถหน้าโรง: the active พนักงานขับรถหน้าโรง of สระบุรี, then the สแปร์ drivers, then อีเวนต์ (on his paper too), each by
  employee number -- name, nickname, position, phone -- and a few empty lines to write a new person in by hand. A driver ticked สแปร์
  on the staff form is printed "สแปร์" (owner, 22 Dec 2026: "from now use สแปร์ only no need to separate btw small vs big anymore").
* รถสายสระบุรี: a row an active รถสาย truck, by truck number: its main driver (name, nickname, phone), plate and province. A truck whose
  main driver is not a พนักงานขับรถ (the mechanic's รถ 54) is not listed (owner, 22 Dec 2026: "54 dont add not needed"); a truck with no
  main driver yet is, with the name empty.
* รถหน้าโรงสระบุรี: every other active truck of สระบุรี, by number. The name box is always empty, to write in by hand: these trucks
  are shared, so no "หน้าโรง" (owner, 25 Dec 2026: "cancel the word หน้าโรง" -- the sheet's title already says so) and no main driver
  either, even where ทะเบียนรถ has one (รถ 16; he asked for โรจน์ to go and the name left standing alone was wrong: "WHYYYY"). ทะเบียนรถ
  itself is not changed. Then รถเล็ก / รถใหญ่, plate, province, and หมายเหตุ at the end: the
  truck's own nickname (สต๊อคน้ำแข็ง, หัวขาว), never the driver's ("move ชื่อเล่น change to remarks and note it at the back instead ...
  remove โรจน์ not needed"). The parked ones (retired but still in the yard: a retired truck that has a nickname -- จอดใส่กระสอบ,
  จอดเป็นอะไหล่) come last, as on his paper; a retired truck with no nickname is gone and is not listed.
* รถแก่งคอย (owner, 22 Dec 2026: "yes kk too"): แก่งคอย's trucks on ONE sheet, by number -- there most หน้าโรง trucks have their own
  driver, so the sheet has both the size (two trucks share a number there: one รถเล็ก, one รถใหญ่) and the driver's phone.
* Print rules: A4 portrait, Sarabun, small margins, no page numbers, the column titles on every page, white backgrounds (the paper's grey
  heads are dropped), a sheet a tab fitted to one page, and the day it was made in the title (พ.ศ.) so an old copy on the wall is seen.
  Names and phone numbers only: no pay, no ID or bank number. Who may download: whoever has the แบบฟอร์ม page (/api/forms).
  A phone number IceBox does not have is an empty box (written in by hand, then typed into รายชื่อพนักงาน so the next copy has it).

The rules are pure (tests/test_driver_list.py); load() reads through app/supabase.py.
"""
from __future__ import annotations

import re
from datetime import date
from io import BytesIO

from openpyxl import Workbook
from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
from openpyxl.styles import Alignment, Border, Font, Side
from openpyxl.utils import get_column_letter

TITLE = "รายชื่อคนขับและรถ"
BRANCH, KK = "สระบุรี", "แก่งคอย"
SPARE = "สแปร์"
ROUTE = "รถสาย"
DRIVER = "พนักงานขับรถ"
FRONT = "พนักงานขับรถหน้าโรง"
ALSO = ("อีเวนต์",)                               # on the people sheet after the drivers, as on his paper
BLANK_LINES = 8                                   # empty lines under the people, to write a new person in
TH_SHORT = ["", "ม.ค.", "ก.พ.", "มี.ค.", "เม.ย.", "พ.ค.", "มิ.ย.", "ก.ค.", "ส.ค.", "ก.ย.", "ต.ค.", "พ.ย.", "ธ.ค."]

FONT = "Sarabun"
SZ, SZ_TITLE = 14, 18
ROW_H, HEAD_H, TITLE_H = 26.5, 28.0, 36.0        # Excel draws a Sarabun line 1.853 em tall: 14pt needs 26pt
ONE_PAGE = 34                                    # up to this many rows the tab is fitted to one sheet of paper

# a tab: (tab name, title, [(column title, width, how: L left / C centre / B centre bold)])
PEOPLE_TAB = ("หน้าโรง", f"{FRONT} {BRANCH}",
              [("ลำดับ", 8, "C"), ("ชื่อ - นามสกุล", 30, "L"), ("ชื่อเล่น", 12, "L"), ("ตำแหน่ง", 26, "L"), ("เบอร์โทรศัพท์", 20, "B")])
# (ชื่อเล่น and ตำแหน่ง start at the left like the names: centred, the short ones -- สแปร์, อีเวนต์ -- floated mid-column; owner 25 Dec 2026)
ROUTE_TAB = (f"{ROUTE}{BRANCH}", f"{ROUTE}{BRANCH}",
             [("ชื่อจริง พขร", 28, "L"), ("ชื่อเล่น", 12, "L"), ("รถเบอร์", 11, "C"), ("เบอร์โทร", 18, "B"), ("ทะเบียนรถ", 14, "L"), ("จังหวัด", 19, "L")])
FRONT_TAB = (f"รถหน้าโรง{BRANCH}", f"รถหน้าโรง{BRANCH}",
             [("ชื่อจริง พขร", 26, "L"), ("รถเบอร์", 11, "C"), ("ประเภทรถ", 12, "C"), ("ทะเบียนรถ", 14, "L"), ("จังหวัด", 19, "L"), ("หมายเหตุ", 20, "L")])
KK_TAB = (f"รถ{KK}", f"รถ{KK}",
          [("ชื่อจริง พขร", 24, "L"), ("ชื่อเล่น", 11, "L"), ("รถเบอร์", 9, "C"), ("ประเภทรถ", 11, "C"), ("เบอร์โทร", 17, "B"), ("ทะเบียนรถ", 14, "L"),
           ("จังหวัด", 22, "L")])


class ListError(ValueError):
    """Refused, with a message shown as it is (HTTP 400)."""


# --------------------------------------------------------------------------------------------- the rules (pure)
def _norm(v) -> str:
    return re.sub(r"\s+", " ", str(v or "")).strip()


def _cell_text(v, n: int = 120) -> str:
    return ILLEGAL_CHARACTERS_RE.sub("", str(v or "")).strip()[:n]


def phone_text(v) -> str:
    """'0959354443' -> '095-935-4443' (a nine-digit land line 036-220-675); anything else as it was typed."""
    raw = _norm(v)
    digits = re.sub(r"\D", "", raw)
    if len(digits) == 10 and digits.startswith("0"):
        return f"{digits[:3]}-{digits[3:6]}-{digits[6:]}"
    if len(digits) == 9 and digits.startswith("0"):
        return f"{digits[:3]}-{digits[3:6]}-{digits[6:]}"
    return raw


def day_text(day: date) -> str:
    """22/12/2026 -> '22 ธ.ค. 2569' (printed dates carry the พ.ศ. year)."""
    return f"{day.day} {TH_SHORT[day.month]} {day.year + 543}"


def truck_key(number) -> tuple:
    n = _norm(number)
    return (0, int(n), "") if n.isdigit() else (1, 0, n)


def is_driver(position) -> bool:
    return _norm(position).startswith(DRIVER)


def people_rows(employees: list[dict]) -> list[dict]:
    """The people sheet: [{name, nickname, position, phone}] -- สระบุรี's active พนักงานขับรถหน้าโรง, then the สแปร์ drivers (whatever
    kind of driver: a spare has no truck of his own to be found by), then อีเวนต์; each by employee number."""
    out = []
    for e in employees or []:
        position = _norm(e.get("position"))
        spare = bool(e.get("spare")) and is_driver(position)
        front = position.startswith(FRONT)
        if _norm(e.get("branch")) != BRANCH or e.get("status") == "resigned" or not (front or spare or position in ALSO):
            continue
        out.append((1 if spare else 0 if front else 2, _norm(e.get("code")),
                    {"name": _norm(e.get("full_name")), "nickname": _norm(e.get("nickname")), "position": SPARE if spare else position,
                     "phone": phone_text(e.get("phone"))}))
    return [row for _, _, row in sorted(out, key=lambda x: x[:2])]


def truck_rows(vehicles: list[dict], drivers: list[dict], employees: list[dict], branch: str = BRANCH) -> tuple[list[dict], list[dict]]:
    """(the รถสาย sheet, the รถหน้าโรง sheet) of a branch: [{name, nickname, truck, phone, kind, plate, province, remark}] -- name,
    nickname and phone are the main driver's (empty when the truck has none), remark the truck's own nickname.
    A รถสาย truck led by somebody who is not a พนักงานขับรถ is on neither; parked trucks (retired, with a nickname) end the รถหน้าโรง sheet."""
    by_id = {d["id"]: d for d in drivers or []}
    position_of = {e["driver_id"]: _norm(e.get("position")) for e in employees or [] if e.get("driver_id") and e.get("status") != "resigned"}
    route, front, parked = [], [], []
    for v in vehicles or []:
        if _norm(v.get("branch")) != branch:
            continue
        active, nick = v.get("active") is not False, _norm(v.get("nickname"))
        if not active and not nick:
            continue                                                        # retired and gone
        d = by_id.get(v.get("main_driver_id")) if active else None
        on_route = _norm(v.get("usage")) == ROUTE and active
        if on_route and d and d["id"] in position_of and not is_driver(position_of[d["id"]]):
            continue                                                        # the mechanic's truck: not a driver's (owner, 22 Dec 2026)
        number = _norm(v.get("vehicle_number")) or _norm(v.get("plate_number"))
        row = {"truck": number, "plate": _norm(v.get("plate_number")), "province": _norm(v.get("plate_province")),
               "kind": _norm(v.get("vehicle_class")), "name": _norm(d.get("name")) if d else "",
               "nickname": _norm(d.get("nickname")) if d else "", "phone": phone_text(d.get("phone")) if d else "", "remark": nick}
        if not active:
            row["parked"] = True
        (route if on_route else front if active else parked).append(row)
    return sorted(route, key=_order), sorted(front, key=_order) + sorted(parked, key=_order)


def _order(row: dict) -> tuple:
    return truck_key(row["truck"]), row["plate"]


def one_sheet(route: list[dict], front: list[dict]) -> list[dict]:
    """แก่งคอย's single sheet: every truck by number, the parked ones (they end `front`, with no size left out) still last."""
    live = [r for r in front if not r.get("parked")]
    return sorted(route + live, key=_order) + [r for r in front if r.get("parked")]


def file_name(day: date) -> str:
    return f"{TITLE} {day.day:02d}-{day.month:02d}-{day.year + 543}.xlsx"


# --------------------------------------------------------------------------------------------- the paper (pure)
def _tab(wb: Workbook, tab: tuple, day: date, rows: list[list], blank: int = 0) -> None:
    name, title, cols = tab
    thin = Side(style="thin", color="000000")
    box = Border(left=thin, right=thin, top=thin, bottom=thin)
    font = lambda size=SZ, bold=False: Font(name=FONT, size=size, bold=bold, color="000000")
    left = Alignment(horizontal="left", vertical="center", shrink_to_fit=True, indent=1)
    center = Alignment(horizontal="center", vertical="center", shrink_to_fit=True)
    ncol = len(cols)
    last = get_column_letter(ncol)

    ws = wb.create_sheet(name)
    for i, (_, width, _) in enumerate(cols, start=1):
        ws.column_dimensions[get_column_letter(i)].width = width
    ws.merge_cells(f"A1:{last}1")
    c = ws.cell(row=1, column=1, value=f"{title}  ·  {day_text(day)}")
    c.font, c.alignment = font(SZ_TITLE, True), Alignment(horizontal="center", vertical="center")
    ws.row_dimensions[1].height = TITLE_H
    for i, (head, _, _) in enumerate(cols, start=1):
        c = ws.cell(row=2, column=i, value=head)
        c.font, c.border, c.alignment = font(SZ, True), box, center
    ws.row_dimensions[2].height = HEAD_H
    r = 3
    for row in list(rows) + [[""] * ncol] * blank:
        for i, v in enumerate(row, start=1):
            how = cols[i - 1][2]
            c = ws.cell(row=r, column=i, value=v if isinstance(v, int) else (_cell_text(v) or None))
            c.font, c.border, c.alignment = font(SZ, how == "B"), box, (left if how == "L" else center)
            if c.data_type == "f":                                          # a name typed as "=..." is text, never a formula
                c.data_type = "s"
        ws.row_dimensions[r].height = ROW_H
        r += 1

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


def to_xlsx(day: date, people: list[dict], route: list[dict], front: list[dict], kk: list[dict] | None = None) -> bytes:
    if not (people or route or front or kk):
        raise ListError("ยังไม่มีคนขับหรือรถในระบบ")
    wb = Workbook()
    wb.remove(wb.active)
    _tab(wb, PEOPLE_TAB, day, [[i, p["name"], p["nickname"], p["position"], p["phone"]] for i, p in enumerate(people, start=1)], blank=BLANK_LINES)
    _tab(wb, ROUTE_TAB, day, [[t["name"], t["nickname"], t["truck"], t["phone"], t["plate"], t["province"]] for t in route])
    _tab(wb, FRONT_TAB, day, [["", t["truck"], t["kind"], t["plate"], t["province"], t["remark"]] for t in front])   # shared trucks: no name
    if kk:
        _tab(wb, KK_TAB, day, [[t["name"], t["nickname"], t["truck"], t["kind"], t["phone"], t["plate"], t["province"]] for t in kk])
    out = BytesIO()
    wb.save(out)
    return out.getvalue()


# --------------------------------------------------------------------------------------------- with the database
def load() -> tuple[list[dict], list[dict], list[dict], list[dict]]:
    """(the people sheet, the รถสาย sheet, the รถหน้าโรง sheet, แก่งคอย's sheet) as IceBox has them now."""
    from app import supabase
    employees = supabase.select_all("employees", {"select": "*", "order": "id.asc"})     # * : `spare` arrives with schema_v134
    drivers = supabase.select_all("drivers", {"select": "id,name,nickname,phone", "order": "id.asc"})
    vehicles = supabase.select_all("vehicles", {"select": "id,vehicle_number,plate_number,plate_province,branch,usage,vehicle_class,nickname,"
                                                          "main_driver_id,active", "order": "id.asc"})
    route, front = truck_rows(vehicles, drivers, employees)
    return people_rows(employees), route, front, one_sheet(*truck_rows(vehicles, drivers, employees, KK))


def file(today: date) -> tuple[bytes, str]:
    people, route, front, kk = load()
    return to_xlsx(today, people, route, front, kk), file_name(today)
