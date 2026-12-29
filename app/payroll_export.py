"""
เงินเดือนเป็น Excel -- the pay month in the layout of the two workbooks drafted on 28 Nov 2026 ("ตัวอย่างเงินเดือน ... (เสนอ) v9.xlsx", owner
29 Nov 2026: "i want this page to have full details (both excels we drafted last night combined ...)"; his answer: an owner-only download
of the month in the v9 layout, one workbook per HQ form, two buttons, and the slips in HQ's exact layout with the bank accounts).

POST /api/payroll/export {month, form: drivers|workers|kk, fingerprint} (app/main.py, the owner only; export() below).

The forms are per BRANCH (owner, 29 Nov 2026: "dont forget to แยกสาขา but Kaeng khoi can you use one template for all" ... "one sheet
only required"): สระบุรี's two as before (drivers, workers -- only สระบุรี's people), and แก่งคอย's ONE (kk): everyone there in one
workbook with one คำนวณ sheet whose columns are the ones anyone at แก่งคอย needs (วันทำงาน / ค่าแรง, OT ชม. / OT, ยอดขาย / % / ค่าคอม,
ค่าเที่ยว, เบี้ยขยัน; a figure that is not his is "-"). Its layout follows HQ's own แก่งคอย file ("เงินเดือนแก่งคอย <month> 2569.xlsx",
sheet สรุป -- app/payroll_people_kk.py reads it: code, name, role, วัน / เงิน, OT. / เงิน, เบี้ยขยัน, รวมรับ, รวมจ่าย, คงเหลือ, then สะสม,
เบิกล่วงหน้า, คืนเงินกู้, ส่วนกลาง, passport, ความผิด, อุปกรณ์/อื่นๆ, ปกส., ค้างเงิน, จ่ายค้าง, ค้างย/ป, สะสมยกไป), people by code as HQ
lists them; its สรุป, วิธีคิด and slips (HQ's slip, 3 to an A4) as the other two.

ไม่คืน (owner, 29 Nov 2026): HQ's copy never carries the owner's reason for not paying savings back -- anywhere in the workbook it is
only "ไม่คืน" (for_hq); the reason stays on the pay page and the rule form. Only a form that
is ready is exported (payroll.export_status: nothing undone, owner 29 Nov 2026) and only the figures the owner saw (the fingerprint of
his page), and the export is recorded (app/payroll_close.py record: next month's สะสมยกมา starts from it); a month HQ worked out itself
is downloaded as a copy of HQ's figures and records nothing. The figures are the pay page's own answer, built afresh (payroll.load
fresh) -- nothing is worked out again here except what a formula of the
sheet shows, and each such formula is checked against the page's figure before it is written (a formula that would show another number
is replaced by the page's number, with a note): the workbook can never disagree with the page.

Tabs in v9's order:
  * สรุป -- one line a person (every figure a reference to คำนวณ) and the people who get no slip yet, with why;
  * วิธีคิด -- a few lines a person: how each figure was worked out and where it came from (the page's own words, money.lines);
  * คำนวณ -- yellow = what the system read (the owner may type over it), the rest formulas, so the sheet recalculates; a totals row and the
    payment summary of HQ's own summary sheet (โอนธนาคาร / เงินสด) at the bottom;
  * สลิป -- HQ's payslip exactly (AngsanaUPC bold, 16 rows of 15.75 pt, 3 to an A4 page, a page break after every 3rd), each figure a
    formula on the person's คำนวณ row; the bank account of a person paid by bank;
then HQ's own papers of its monthly email (owner, 29 Nov 2026: "can i get a page like these to export too bc i need the full package"),
printable as HQ prints them (A4 portrait, header repeated on each page), each amount a formula on the person's รับสุทธิ of คำนวณ:
  * รับสด (แก่งคอย: รับสด แก่งคอย) -- the cash pay list: the people paid in cash (ที่ = his number on the full list, so it has gaps),
    on the workers' and แก่งคอย's the petty cash paid back (คืนสำรอง of คำนวณ's payment summary) at the end, the total;
  * เซ็นรับสลิป -- the sign sheet for the slips of the people paid by bank (HQ sends it for the drivers; the other two as well here).
HQ's remarks (remarks(): ออกคืนสะสม 01/12/69, ลาออก, ไม่ให้เบี้ยขยัน in red) are in a หมายเหตุ column right after the name on those
papers and on คำนวณ, and on the slip's top line (owner, 29 Nov 2026: "theres nowhere that says ออกคืนสะสม"). No bank account is on any of them.
A figure that is not final (an input still missing) is never written as if it were: its cell is grey with the reason in a note and holds
only the part that is known; such a person gets no slip. Amber (to check) keeps its number, light orange with the reason.

Column widths are worked out here from the text each cell will show (fit.py of the drafts ran LibreOffice; the server has none).

bank_account: accounts() and bank_rows() are the ONLY readers of it in the app, called only by the owner's downloads (the slips here, the
bank's transfer file of app/payroll_bank.py); the pay page, its cache and the export record never carry it. Nothing here logs or returns it anywhere but the slip cell.
"""
from __future__ import annotations

import io
import math
import re
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from decimal import ROUND_HALF_UP, Decimal
from typing import Callable, Optional

from openpyxl import Workbook
from openpyxl.comments import Comment
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter as L
from openpyxl.worksheet.pagebreak import Break

from app import payroll as pw
from app.employees import with_foreign_name
from app import payroll_money as pm

F = "Sarabun"                                     # the drafts' font
SF = "AngsanaUPC"                                 # HQ's slip font, all bold (owner, 28 Nov 2026: the slip stays exactly HQ's)
XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
FORMS = {"drivers": "drv", "workers": "fac", "kk": "kk", "kaengkhoi": "kk", "แก่งคอย": "kk", "drv": "drv", "fac": "fac"}
BAD_FORM = "ฟอร์มไม่ถูกต้อง (drivers, workers หรือ kk)"
WITHHELD = "ไม่คืน"                               # what HQ's copy says of savings not paid back: never the owner's reason
PAY_TEXT = {"bank": "โอนธนาคาร", "cash": "เงินสด", None: "ยังไม่ระบุ"}
THAI_MONTHS = ["มกราคม", "กุมภาพันธ์", "มีนาคม", "เมษายน", "พฤษภาคม", "มิถุนายน", "กรกฎาคม", "สิงหาคม", "กันยายน", "ตุลาคม", "พฤศจิกายน", "ธันวาคม"]
FIRST = 4                                         # คำนวณ: header on row 3, the first person on row 4 (v9)
SLIP = 16                                         # rows a slip
SLIP_ROW_PT = 15.75                               # 16 x 15.75 = 252 pt a slip; 3 = 756 pt of the 770 pt between the margins
SLIP_WIDTHS = [11, 9, 4, 16, 9, 4, 15, 9, 4, 13]
MAX_WIDTH = 60

thin = Side(style="thin", color="000000")
BOX = Border(left=thin, right=thin, top=thin, bottom=thin)
HEAD = PatternFill("solid", fgColor="F2F2F2")
GREY = PatternFill("solid", fgColor="E7E7E7")     # not final
INPUT = PatternFill("solid", fgColor="FFF2CC")    # what the system read: the owner may type over it
AMBER = PatternFill("solid", fgColor="FCE4D6")    # to check (carry)
MONEY = '#,##0.00;(#,##0.00);"-"'
COUNT = '#,##0.##;-#,##0.##;"-"'
COUNT_WHOLE = '#,##0;-#,##0;"-"'                     # a whole count: Excel shows "31." under COUNT (owner, 29 Nov 2026)
COUNT_PART = '#,##0.0#;-#,##0.0#;"-"'                # a count with a half day in it


def count_fmt(v) -> str:
    """The number format of a count cell for the value it shows: whole numbers without Excel's trailing "." ("31." under #,##0.##)."""
    try:
        return COUNT_WHOLE if v is None or float(v).is_integer() else COUNT_PART
    except (TypeError, ValueError):
        return COUNT_WHOLE
PCT = "0.0%"
SLIP_MONEY = '#,##0;(#,##0);"-"'                  # v9's slip items
SLIP_TOTAL = '#,##0.00;-#,##0.00;"-"'
NOT_FINAL = "ยังไม่ครบ"
TO_CHECK = "รอตรวจ"
BY_PAGE = "ตัวเลขตามหน้าคิดเงิน"

# HQ's papers (รับสด, เซ็นรับสลิป): Thai text in AngsanaUPC bold (HQ's slip font, ships with Windows / Office), codes and figures in
# Arial bold as HQ's PDFs show them
LF = "AngsanaUPC"
NF = "Arial"
LIST_MONEY = '#,##0;-#,##0;""'                    # whole baht, as HQ's lists; a net of 0 blank, as HQ's (SB-PD011 in 10/2569)
LIST_TOTAL = '#,##0;-#,##0;"-"'
COMPANY = "บจ. สระบุรีวารีเทพ"
RED = "FF0000"                                    # HQ's remark colour (ไม่ให้เบี้ยขยัน)
BLUE = "0000FF"                                   # HQ's sign sheet title
CASH, SIGN = "cash", "sign"
LIST_WIDTHS = [5.5, 11, 30, 22, 16, 12.5, 26]     # ที่ | scan no. | รายชื่อ | หมายเหตุ | แผนก / ตำแหน่ง | จำนวนเงิน | ลงชื่อ
LIST_ROW_PT = 20.25                               # รับสด: about 37 rows an A4 page under the repeated title and header (HQ's ~18 pt printed)
SIGN_ROW_PT = 27                                  # เซ็นรับสลิป: room to sign, as HQ's (~23 pt printed after fit to width, 30 rows a page)
NOTE_WIDTH = 22                                   # คำนวณ's หมายเหตุ: at most this wide, wrapped (the one-page print is not shrunk for it)
med = Side(style="medium", color="000000")


# --------------------------------------------------------------------------------------------- small helpers
def be(d: date) -> str:
    """26/10/2569: dates on HQ's sheets and slips are Buddhist years."""
    return f"{d.day:02d}/{d.month:02d}/{d.year + 543}"


def _d(x) -> Decimal:
    return Decimal(str(x)) if x not in (None, "") and not isinstance(x, bool) else Decimal(0)


def _round0(x) -> float:
    """Excel's ROUND(x, 0): half away from zero."""
    q = _d(round(float(x), 6)).copy_abs().quantize(Decimal(1), rounding=ROUND_HALF_UP)
    return float(q if float(x) >= 0 else -q)


def _same(a, b) -> bool:
    return abs(float(a or 0) - float(b or 0)) < 0.005


THAI_MARKS = {0x0E31, *range(0x0E34, 0x0E3B), *range(0x0E47, 0x0E4F)}


def width_of(text: str) -> int:
    """How many places a text takes: a Thai vowel or tone mark above / below a letter takes none (a Thai name is not over-wide)."""
    return sum(1 for ch in str(text) if ord(ch) not in THAI_MARKS)


def shown(v, fmt: str = "") -> str:
    """The text a cell shows for a value under its number format (fit.py of the drafts)."""
    if isinstance(v, bool) or v is None:
        return ""
    if isinstance(v, (int, float)):
        if v == 0 and '"-"' in (fmt or ""):
            return "-"
        if "%" in (fmt or ""):
            return f"{v * 100:.1f}%"
        if ".00" in (fmt or ""):
            return f"({abs(v):,.2f})" if v < 0 and "(" in fmt else f"{v:,.2f}"
        return f"{v:,.0f}" if float(v).is_integer() or "#,##0" in (fmt or "") else f"{v:,}"
    return str(v)


class Fit:
    """Remembers what each cell of a table shows, then gives each column just the width it needs (fit.py, without LibreOffice): the
    widest text of the table rows x 1.15 (1.25 bold) + 1.5, at least 5; a header may wrap onto two lines, so it asks for half."""

    def __init__(self, head_row: int):
        self.head_row, self.need = head_row, {}

    def note(self, row: int, col: int, text: str, bold: bool = False) -> None:
        n = width_of(text)
        if row == self.head_row:
            n = math.ceil(n / 2) + 1
        self.need[col] = max(self.need.get(col, 0), n * (1.25 if bold else 1.15))

    def apply(self, ws) -> None:
        for col, n in self.need.items():
            d = ws.column_dimensions[L(col)]
            if not d.hidden:
                d.width = min(MAX_WIDTH, max(5.0, round(n + 1.5, 1)))


# --------------------------------------------------------------------------------------------- HQ's remarks (pure)
def pay_day(end: date) -> date:
    """วันที่จ่าย: the 1st of the month after the period's end (the slip's date; HQ's "ออกคืนสะสม01/12/69")."""
    return date(end.year + (end.month == 12), end.month % 12 + 1, 1)


def yy(d: date) -> str:
    """01/12/69: HQ's short date in its remarks (Buddhist year, two digits)."""
    return f"{d.day:02d}/{d.month:02d}/{(d.year + 543) % 100:02d}"


LAST_DAY = re.compile(r"วันสุดท้าย (\d{1,2})/(\d{1,2})/(\d{4})")


def last_day(p: dict) -> Optional[date]:
    """The last day of someone who left in the period, as his status says it (payroll.status_of: "วันสุดท้าย DD/MM/YYYY")."""
    m = LAST_DAY.search(str((p.get("status") or {}).get("detail") or ""))
    if not m:
        return None
    try:
        return date(int(m.group(3)), int(m.group(2)), int(m.group(1)))
    except ValueError:
        return None


def bonus_withheld(p: dict) -> bool:
    """The owner withheld this month's เบี้ยขยัน (payroll.bonus_off -> the nobonus mark "งด")."""
    c = (p.get("cells") or {}).get("nobonus") or {}
    return c.get("state") == "ok" and c.get("text") == "งด"


def remarks(p: dict, paid_on: date) -> list[tuple[str, bool]]:
    """HQ's remarks on a person, in HQ's words, [(text, red)] (owner, 29 Nov 2026: "theres nowhere that says ออกคืนสะสม"):
    ลาออก DD/MM/YY -- he left in the period (his last day); ออกคืนสะสม DD/MM/YY -- his savings are paid back in this pay (the refund
    item > 0, on the pay day: HQ's "ออกคืนสะสม01/12/69"); ไม่ให้เบี้ยขยัน -- the owner withheld his เบี้ยขยัน (red, as HQ's sign sheet).
    Savings not paid back (ไม่คืน) say nothing here: HQ's copy never carries it beyond ไม่คืน on คำนวณ."""
    out: list[tuple[str, bool]] = []
    if (p.get("status") or {}).get("key") == "resigned":
        d = last_day(p)
        out.append((f"ลาออก {yy(d)}" if d else "ลาออก", False))
    rf = (((p.get("money") or {}).get("items") or {}).get("refund") or {})
    if not rf.get("outside") and (_num(rf.get("value")) or 0) > 0.005:
        out.append((f"ออกคืนสะสม {yy(paid_on)}", False))
    if bonus_withheld(p):
        out.append(("ไม่ให้เบี้ยขยัน", True))
    return out


def remark_line(rs: list[tuple[str, bool]]) -> str:
    """ลาออก 20/11/69 · ออกคืนสะสม 01/12/69: HQ's remarks on their own (the หมายเหตุ of คำนวณ and of the papers, the slip's
    หมายเหตุ line; owner, 29 Nov 2026: in หมายเหตุ after the name, no longer appended to it)."""
    return " · ".join(t for t, _red in rs)


def remark_red(rs: list[tuple[str, bool]]) -> bool:
    """Is any of them in HQ's red (ไม่ให้เบี้ยขยัน)?"""
    return any(red for _t, red in rs)


def _font(c, bold=False, size=11, italic=False, color=None) -> None:
    c.font = Font(name=F, size=size, bold=bold, italic=italic, color=color)


def _note(c, text: str) -> None:
    if text:
        c.comment = Comment(text[:1500], "IceBox")
        c.comment.width, c.comment.height = 320, 120


# --------------------------------------------------------------------------------------------- what a cell holds
def one(m: dict, key: str) -> dict:
    """An item of the person's money as a cell: {value (the known part when not final), state, why}."""
    it = m["items"][key]
    return {"value": it["value"] if it["value"] is not None else it.get("partial"), "state": it["state"],
            "why": it.get("why") or "", "final": it["value"] is not None}


def several(m: dict, keys) -> dict:
    """Items HQ prints in one column (e.g. ความผิด / อื่นๆ = penalty + other): the sum of what is known, the worst state."""
    parts = [(k, m["items"][k]) for k in keys if m["items"][k]["state"] != "na"]
    if not parts:
        return {"value": 0.0, "state": "na", "why": "", "final": True}
    known = [it["value"] if it["value"] is not None else it.get("partial") for _k, it in parts]
    state = pm.worst(*[it["state"] for _k, it in parts])
    why = " · ".join(f"{pm.LABELS[k]}: {it['why']}" if it.get("why") else pm.LABELS[k] for k, it in parts if it["state"] not in ("ok", "na"))
    return {"value": float(sum(_d(v) for v in known if v is not None)) if any(v is not None for v in known) else None, "state": state, "why": why,
            "final": all(it["value"] is not None for _k, it in parts)}


def loan_part(m: dict, card: bool) -> dict:
    """เงินกู้ / ทำบัตร split into HQ's two columns: ทำบัตร = the card part, เงินยืม / เงินกู้ = the rest (never both: payroll.loan_cell)."""
    it = m["items"]["loan"]
    if it["state"] == "na":
        return {"value": 0.0, "state": "na", "why": "", "final": True}
    c = it.get("card")
    if it["value"] is None:
        return {"value": None, "state": "miss", "why": it.get("why") or "", "final": False}
    v = (c or 0.0) if card else float(_d(it["value"]) - _d(c))
    return {"value": v, "state": it["state"], "why": it.get("why") or "", "final": True}


def balance(m: dict, key: str) -> dict:
    b = m.get(key) or {}
    return {"value": b.get("value"), "state": b.get("state") or "ok", "why": b.get("why") or "", "final": b.get("value") is not None}


def plain(v, state="ok", why="") -> dict:
    return {"value": v, "state": state, "why": why, "final": True}


def cell_of(p: dict, key: str) -> dict:
    """An input of the checklist (days, sales, ซอง, ค่าน้ำมัน) with the state of its mark."""
    m = p["money"]
    c = (p.get("cells") or {}).get(key) or {}
    st = c.get("state") or "ok"
    v = (m.get("inputs") or {}).get(key)
    if st == "na":
        return plain(v)
    return {"value": v, "state": st, "why": c.get("note") or "", "final": st != "miss"}


# --------------------------------------------------------------------------------------------- the columns of each form
@dataclass
class Col:
    head: str
    key: str
    kind: str                                     # t = text, in = input (yellow), f = formula, h = hidden formula for the slip
    fmt: str = MONEY
    get: Optional[Callable] = None                # t / in: (person) -> {value, state, why, final}
    formula: str = ""                             # f / h: an Excel formula with {key} for that column's cell on the row
    calc: Optional[Callable] = None               # f / h: what the formula shows, from the row's values (to check it and size the column)
    expect: Optional[Callable] = None             # f: (money) -> the page's own figure {value, partial, state, why}
    total: bool = True                            # summed on the totals row
    letter: str = field(default="", init=False)


def _v(vals: dict, k: str) -> float:
    x = vals.get(k)
    return float(x) if isinstance(x, (int, float)) and not isinstance(x, bool) else 0.0


def _exp(key: str) -> Callable:
    def get(m: dict) -> dict:
        x = m["items"][key] if key in m["items"] else m[key]
        return {"value": x.get("value"), "partial": x.get("partial"), "state": x.get("state") or "ok", "why": x.get("why") or ""}
    return get


def _commission(vals: dict) -> float:
    base = max(0.0, _v(vals, "sales") - _v(vals, "fuel")) if vals.get("grp") in pw.NET_OF_FUEL_GROUPS else _v(vals, "sales")
    return _round0(base * _v(vals, "pct"))


def _bags(vals: dict) -> float:
    n = max(0, math.floor(round(_v(vals, "bags") - _v(vals, "fuel") / pw.BAG_PRICE, 9))) if vals.get("grp") == "DRV-D" else _v(vals, "bags")
    return float(_d(n) * _d(_v(vals, "bag_rate")))


def _text_cols(form: str) -> list[Col]:
    return [Col("ลำดับ", "n", "t", COUNT, total=False), Col("รหัส", "code", "t", total=False), Col("ชื่อ", "name", "t", total=False),
            Col("แผนก" if form == "fac" else "ตำแหน่ง", "pos", "t", total=False), Col("กลุ่ม", "grp", "t", total=False),
            Col("จ่ายโดย", "pay", "t", total=False)]


def _tail_cols(income: list[str], deduct: list[str], borrow="borrow", card="card") -> list[Col]:
    """รวมรับ ... ค้างยกไป: the same on both forms."""
    inc = "+".join("{%s}" % k for k in income)
    return [Col("รวมรับ", "income", "f", formula=f"=ROUND({inc},0)", calc=lambda v: _round0(sum(_v(v, k) for k in income)), expect=_exp("income")),
            Col("สะสม", "savings", "in", get=lambda p: one(p["money"], "savings")),
            Col("เบิกล่วงหน้า", "advance", "in", get=lambda p: one(p["money"], "advance")),
            Col("เงินยืม / เงินกู้", borrow, "in", get=lambda p: loan_part(p["money"], False)),
            Col("ส่วนกลาง", "common", "in", get=lambda p: one(p["money"], "common")),
            Col("ทำบัตร", card, "in", get=lambda p: loan_part(p["money"], True))] + DEDUCT_EXTRA[tuple(deduct)] + [
            Col("ปกส.", "sso", "in", get=lambda p: one(p["money"], "sso")),
            Col("รวมหัก", "deductions", "f", formula="=SUM({savings}:{sso})", expect=_exp("deductions"),
                calc=lambda v: float(sum(_d(_v(v, k)) for k in ("savings", "advance", borrow, "common", card, *deduct, "sso")))),
            Col("รับสุทธิ", "net", "f", formula="={income}-{deductions}", calc=lambda v: _v(v, "income") - _v(v, "deductions"), expect=_exp("net")),
            Col("สะสมยกมา", "save_bf", "in", get=lambda p: balance(p["money"], "save_bf")),
            Col("สะสมยกไป", "save_cf", "f", formula="={save_bf}+{savings}-{refund}", calc=lambda v: _v(v, "save_bf") + _v(v, "savings") - _v(v, "refund"),
                expect=_exp("save_cf")),
            Col("ค้างยกมา", "owe_bf", "in", get=lambda p: balance(p["money"], "owe_bf")),
            Col("ค้างยกไป", "owe_cf", "f", formula="={owe_bf}-{%s}-{%s}" % (borrow, card), calc=lambda v: _v(v, "owe_bf") - _v(v, borrow) - _v(v, card),
                expect=_exp("owe_cf"))]


DEDUCT_EXTRA = {
    # drivers: เงินขาด / กระสอบไม่ครบ has no source in IceBox yet (payroll KINDS: penalty later) -- written empty and yellow, to type in
    ("short", "fault"): [Col("เงินขาด / กระสอบไม่ครบ", "short", "in", get=lambda p: plain(None)),
                         Col("ความผิด / อื่นๆ", "fault", "in", get=lambda p: several(p["money"], ("penalty", "other")))],
    ("fault", "other"): [Col("เงินขาด / ความผิด", "fault", "in", get=lambda p: one(p["money"], "penalty")),
                         Col("อุปกรณ์ / อื่นๆ", "other", "in", get=lambda p: one(p["money"], "other"))],
}


def driver_cols(extra: list[str]) -> list[Col]:
    """The drivers' form (v9's DCOLS) plus คืนสะสม before รวมรับ, and OT / ค่าเที่ยว / รายได้อื่น only when someone on it has them."""
    inp = lambda key: Col({"days": "วันทำงาน", "sales": "ยอดขาย", "bags": "จำนวนซอง", "fuel": "ค่าน้ำมัน"}[key], key, "in",
                          COUNT if key in ("days", "bags") else MONEY, get=lambda p: cell_of(p, key))
    more = [Col(pm.LABELS[k], k, "in", get=(lambda k: lambda p: one(p["money"], k))(k)) for k in extra]
    income = ["wage", "commission", "bag", "bonus", *extra, "refund"]
    return _text_cols("drv") + [
        inp("days"), inp("sales"), inp("bags"), inp("fuel"),
        Col("อัตรา/วัน", "rate", "in", get=lambda p: plain((p["money"].get("inputs") or {}).get("rate")), total=False),
        Col("% ค่าคอม", "pct", "in", PCT, get=lambda p: plain(None if (x := (p["money"].get("inputs") or {}).get("pct")) is None else round(x / 100, 6)), total=False),
        Col("บาท/ซอง", "bag_rate", "in", COUNT, get=lambda p: plain((p["money"].get("inputs") or {}).get("bag_rate")), total=False),
        Col("ค่าแรง", "wage", "f", formula="={days}*{rate}", calc=lambda v: _v(v, "days") * _v(v, "rate"), expect=_exp("wage")),
        Col("ค่าคอม", "commission", "f", expect=_exp("commission"), calc=_commission,
            formula='=ROUND(IF(OR({grp}="DRV-A",{grp}="DRV-B",{grp}="DRV-C"),MAX(0,{sales}-{fuel}),{sales})*{pct},0)'),
        Col("ค่าซอง", "bag", "f", expect=_exp("bag"), calc=_bags, formula='=IF({grp}="DRV-D",MAX(0,ROUNDDOWN({bags}-{fuel}/%d,0)),{bags})*{bag_rate}' % pw.BAG_PRICE),
        Col("เบี้ยขยัน", "bonus", "in", get=lambda p: one(p["money"], "bonus")), *more,
        Col("คืนสะสม", "refund", "in", get=lambda p: one(p["money"], "refund")),
    ] + _tail_cols(income, ["short", "fault"]) + [
        Col("เปอร์เซ็นต์รวม (สลิป)", "slip_pct", "h", formula="={commission}+{bag}", calc=lambda v: _v(v, "commission") + _v(v, "bag")),
        Col("รายได้อื่นๆ (สลิป)", "slip_other", "h", formula="=" + "+".join("{%s}" % k for k in ["bonus", *extra, "refund"]),
            calc=lambda v: sum(_v(v, k) for k in ["bonus", *extra, "refund"])),
        Col("หักเงินกู้รวม (สลิป)", "slip_loan", "h", formula="={borrow}+{card}", calc=lambda v: _v(v, "borrow") + _v(v, "card")),
    ]


def worker_cols() -> list[Col]:
    """The workers' form (v9's FCOLS) plus คืนสะสม before รวมรับ. OT / ค่าคอม = OT + ค่าคอม (+ ค่าซอง); เบี้ยขยัน / อื่นๆ = เบี้ยขยัน + ค่าเที่ยว +
    รายได้อื่น (v9's columns, HQ's sheet)."""
    def truck(p: dict) -> dict:
        m = p["money"]
        ins = m.get("inputs") or {}
        if ins.get("rate2") and ins.get("truck") is None and m["items"]["wage"]["value"] is None:
            return {"value": None, "state": "miss", "why": m["items"]["wage"].get("why") or "", "final": False}
        return plain(ins.get("truck"))
    return _text_cols("fac") + [
        Col("วันทำงาน", "days", "in", COUNT, get=lambda p: cell_of(p, "days")),
        Col("ไปกับรถ", "truck", "in", COUNT, get=truck),        # owner, 29 Nov 2026: "วันออกรถ change to ไปกับรถ"
        Col("อัตรา/วัน", "rate", "in", get=lambda p: plain((p["money"].get("inputs") or {}).get("rate")), total=False),
        Col("อัตราไปกับรถ", "rate2", "in", get=lambda p: plain((p["money"].get("inputs") or {}).get("rate2")), total=False),
        Col("ค่าแรง", "wage", "f", formula="=({days}-{truck})*{rate}+{truck}*{rate2}", expect=_exp("wage"),
            calc=lambda v: (_v(v, "days") - _v(v, "truck")) * _v(v, "rate") + _v(v, "truck") * _v(v, "rate2")),
        Col("OT / ค่าคอม", "otc", "in", get=lambda p: several(p["money"], ("ot", "commission", "bag"))),
        Col("เบี้ยขยัน / อื่นๆ", "bon", "in", get=lambda p: several(p["money"], ("bonus", "trip", "extra"))),
        Col("คืนสะสม", "refund", "in", get=lambda p: one(p["money"], "refund")),
    ] + _tail_cols(["wage", "otc", "bon", "refund"], ["fault", "other"]) + [
        Col("รายได้อื่นๆ (สลิป)", "slip_other", "h", formula="={bon}+{refund}", calc=lambda v: _v(v, "bon") + _v(v, "refund")),
        Col("รายหักอื่นๆ (สลิป)", "slip_fine", "h", formula="={fault}+{other}", calc=lambda v: _v(v, "fault") + _v(v, "other")),
        Col("หักเงินกู้รวม (สลิป)", "slip_loan", "h", formula="={borrow}+{card}", calc=lambda v: _v(v, "borrow") + _v(v, "card")),
    ]


def kk_cols(people: list[dict]) -> list[Col]:
    """แก่งคอย's one form (owner, 29 Nov 2026: "one sheet only required"): one template for drivers, production and office -- the columns
    anyone at แก่งคอย needs this month, a figure that is not his "-". In the order of HQ's own แก่งคอย sheet (app/payroll_people_kk.py):
    รหัส ชื่อ ตำแหน่ง · วัน / ค่าแรง · OT ชม. / OT and ยอดขาย / ค่าคอม (HQ's "OT./เงิน": hours or sales, then the money) · ค่าเที่ยว ·
    เบี้ยขยัน · รวมรับ, รวมหัก, รับสุทธิ (HQ's รวมรับ, รวมจ่าย, คงเหลือ stand before the deductions) · สะสม, เบิกล่วงหน้า, คืนเงินกู้,
    ส่วนกลาง, passport, ความผิด, อุปกรณ์/อื่นๆ, ปกส. · ค้างเงิน, จ่ายค้าง, ค้างย/ป · สะสมยกไป (with สะสมยกมา before it, as on the other
    forms). ค่าเที่ยว is its own column (HQ typed it into OT./เงิน; the slip puts it there: รายได้จากเปอร์เซ็นต์ = OT + ค่าคอม + ค่าเที่ยว)."""
    has = lambda k: any(p["money"]["items"][k]["state"] != "na" for p in people)
    inputs = lambda p: p["money"].get("inputs") or {}
    money_in = lambda k, head: Col(head, k, "in", get=(lambda k: lambda p: one(p["money"], k))(k))
    cols = _text_cols("kk") + [
        Col("วันทำงาน", "days", "in", COUNT, get=lambda p: cell_of(p, "days")),
        Col("อัตรา/วัน", "rate", "in", get=lambda p: plain(inputs(p).get("rate")), total=False),
        Col("ค่าแรง", "wage", "f", formula="={days}*{rate}", calc=lambda v: _v(v, "days") * _v(v, "rate"), expect=_exp("wage"))]
    income = ["wage"]
    if has("ot"):
        cols += [Col("OT ชม.", "ot_hours", "in", COUNT, get=lambda p: cell_of(p, "ot")),
                 Col("บาท/ชม. OT", "ot_rate", "in", COUNT, get=lambda p: plain(inputs(p).get("ot_rate")), total=False),
                 Col("OT", "ot", "f", formula="={ot_hours}*{ot_rate}", calc=lambda v: float(_d(_v(v, "ot_hours")) * _d(_v(v, "ot_rate"))),
                     expect=_exp("ot"))]
        income.append("ot")
    if has("commission"):
        cols += [Col("ยอดขาย", "sales", "in", get=lambda p: cell_of(p, "sales")),
                 Col("% ค่าคอม", "pct", "in", PCT, get=lambda p: plain(None if (x := inputs(p).get("pct")) is None else round(x / 100, 6)), total=False),
                 Col("ค่าคอม", "commission", "f", formula="=ROUND({sales}*{pct},0)", calc=lambda v: _round0(_v(v, "sales") * _v(v, "pct")),
                     expect=_exp("commission"))]
        income.append("commission")
    for k, head in (("bag", "ค่าซอง"), ("trip", "ค่าเที่ยว"), ("bonus", "เบี้ยขยัน"), ("extra", "รายได้อื่น")):
        if has(k):
            cols.append(money_in(k, head))
            income.append(k)
    cols.append(money_in("refund", "คืนสะสม"))
    income.append("refund")
    ded = ("savings", "advance", "borrow", "common", "card", "fault", "other", "sso")
    inc = "+".join("{%s}" % k for k in income)
    cols += [
        Col("รวมรับ", "income", "f", formula=f"=ROUND({inc},0)", calc=lambda v: _round0(sum(_v(v, k) for k in income)), expect=_exp("income")),
        Col("รวมหัก", "deductions", "f", formula="=SUM({savings}:{sso})", expect=_exp("deductions"),
            calc=lambda v: float(sum(_d(_v(v, k)) for k in ded))),
        Col("รับสุทธิ", "net", "f", formula="={income}-{deductions}", calc=lambda v: _v(v, "income") - _v(v, "deductions"), expect=_exp("net")),
        Col("สะสม", "savings", "in", get=lambda p: one(p["money"], "savings")),
        Col("เบิกล่วงหน้า", "advance", "in", get=lambda p: one(p["money"], "advance")),
        Col("คืนเงินกู้", "borrow", "in", get=lambda p: loan_part(p["money"], False)),
        Col("ส่วนกลาง", "common", "in", get=lambda p: one(p["money"], "common")),
        Col("passport / ทำบัตร", "card", "in", get=lambda p: loan_part(p["money"], True)),
        Col("ความผิด", "fault", "in", get=lambda p: one(p["money"], "penalty")),
        Col("อุปกรณ์ / อื่นๆ", "other", "in", get=lambda p: one(p["money"], "other")),
        Col("ปกส.", "sso", "in", get=lambda p: one(p["money"], "sso")),
        Col("ค้างยกมา", "owe_bf", "in", get=lambda p: balance(p["money"], "owe_bf")),
        Col("จ่ายค้าง", "slip_loan", "f", formula="={borrow}+{card}", calc=lambda v: _v(v, "borrow") + _v(v, "card")),
        Col("ค้างยกไป", "owe_cf", "f", formula="={owe_bf}-{borrow}-{card}", calc=lambda v: _v(v, "owe_bf") - _v(v, "borrow") - _v(v, "card"),
            expect=_exp("owe_cf")),
        Col("สะสมยกมา", "save_bf", "in", get=lambda p: balance(p["money"], "save_bf")),
        Col("สะสมยกไป", "save_cf", "f", formula="={save_bf}+{savings}-{refund}", calc=lambda v: _v(v, "save_bf") + _v(v, "savings") - _v(v, "refund"),
            expect=_exp("save_cf"))]
    pct = [k for k in ("ot", "commission", "bag", "trip") if k in income]
    other = [k for k in ("bonus", "extra", "refund") if k in income]
    return cols + [
        Col("รายได้จากเปอร์เซ็นต์ (สลิป)", "slip_pct", "h", formula="=" + ("+".join("{%s}" % k for k in pct) or "0"),
            calc=lambda v: sum(_v(v, k) for k in pct)),
        Col("รายได้อื่นๆ (สลิป)", "slip_other", "h", formula="=" + "+".join("{%s}" % k for k in other), calc=lambda v: sum(_v(v, k) for k in other)),
        Col("รายหักอื่นๆ (สลิป)", "slip_fine", "h", formula="={fault}+{other}", calc=lambda v: _v(v, "fault") + _v(v, "other")),
    ]


# the slip's cells -> the คำนวณ column keys they show (slip.py's SLIPCOL, per form)
SLIPCOL = {
    "drv": dict(code="code", name="name", pos="pos", days="days", wage="wage", pct="slip_pct", other="slip_other", inc="income", adv="advance",
                common="common", fine="fault", short="short", loan="slip_loan", save="savings", sso="sso", ded="deductions", net="net",
                loanbal="owe_cf", savebal="save_cf"),
    "fac": dict(code="code", name="name", pos="pos", days="days", wage="wage", pct="otc", other="slip_other", inc="income", adv="advance",
                common="common", fine="slip_fine", loan="slip_loan", save="savings", sso="sso", ded="deductions", net="net",
                loanbal="owe_cf", savebal="save_cf"),
    # แก่งคอย: the same slip; its OT hours on the slip's OT line (a column only when someone there has OT)
    "kk": dict(code="code", name="name", pos="pos", days="days", wage="wage", pct="slip_pct", other="slip_other", inc="income", adv="advance",
               common="common", fine="slip_fine", loan="slip_loan", save="savings", sso="sso", ded="deductions", net="net",
               loanbal="owe_cf", savebal="save_cf", ot="ot_hours"),
}


# --------------------------------------------------------------------------------------------- who is on a form
def people_of(answer: dict, form: str) -> list[dict]:
    """The people of one form (a branch set aside is out), as HQ's copy of them (for_hq), by employee code alone -- every form, the
    drivers too (owner, 30 Nov 2026: "order the names by employee number instead not by group, particularly drivers") --; someone who
    left before the period (only his savings to pay back) last."""
    mine = [for_hq(p) for p in answer.get("people") or [] if p.get("money") and p["money"]["form"] == form and not p.get("hold")]
    return sorted(mine, key=lambda p: ((p.get("status") or {}).get("key") == "left_before", p.get("code") or ""))


def held_of(answer: dict, form: str) -> list[dict]:
    """The people of the form whose pay the owner held this month (payroll.hold_on, owner 29 Dec 2026): on no tab's rows, no total and no
    slip -- only named under สรุป, so nobody reads the file as having forgotten them. The reason stays on the pay page (as ไม่คืน's)."""
    return sorted((p for p in answer.get("people") or [] if p.get("money") and p["money"]["form"] == form and p.get("pay_hold")),
                  key=lambda p: p.get("code") or "")


def for_hq(p: dict) -> dict:
    """The person as HQ's copy may show him (owner, 29 Nov 2026: "the ไม่คืน reason must not be printed on HQ's copy"): savings not paid
    back say only ไม่คืน -- "ไม่คืน — <the owner's reason>" anywhere in his figures and notes becomes "ไม่คืน", and the reason is in no
    text of the workbook: the reason's own field (refund_by.note) is emptied, and "ไม่คืน — <reason>" / " — <reason>" in any text is cut
    to "ไม่คืน" -- no other words of his are touched. Everything else as it is (a copy: the page's answer is not touched)."""
    m = p.get("money") or {}
    said = str(((m.get("items") or {}).get("refund") or {}).get("withheld") or "")
    note = str((p.get("refund_by") or {}).get("note") or "").strip()
    if not note and said.startswith(WITHHELD + " — "):
        note = said[len(WITHHELD) + 3:].strip()
    if not note:
        return p

    def clean(x):
        if isinstance(x, str):
            # only the reason's own forms (review, 29 Nov 2026): a bare replace would cut the same words out of any other text of his
            return x.replace(f"{WITHHELD} — {note}", WITHHELD).replace(f" — {note}", "")
        if isinstance(x, dict):
            return {k: clean(v) for k, v in x.items()}
        if isinstance(x, list):
            return [clean(v) for v in x]
        return x
    out = clean(p)
    if isinstance(out.get("refund_by"), dict) and "note" in out["refund_by"]:
        out["refund_by"] = {**out["refund_by"], "note": ""}
    return out


def extra_income(people: list[dict]) -> list[str]:
    """The drivers' income items beyond v9's that someone on the form has (OT, ค่าเที่ยว of แก่งคอย, HQ's รายได้อื่น of an HQ month)."""
    return [k for k in ("ot", "trip", "extra") if any(p["money"]["items"][k]["state"] != "na" for p in people)]


# --------------------------------------------------------------------------------------------- the workbook
@dataclass
class Sheet:
    form: str
    month: str
    start: date
    end: date
    issued: Optional[dict]                        # {at, by}: the exported file; {hq: True}: a copy of HQ's month; None = a draft
    cols: list
    people: list
    rows: dict = field(default_factory=dict)      # person id -> its คำนวณ row
    values: dict = field(default_factory=dict)    # person id -> {key: what the cell shows}
    fixed: list = field(default_factory=list)     # (code, column) where the page's figure replaced a formula
    petty: dict = field(default_factory=dict)     # {branch: {expense, fuel, file, page}} the month-end papers' cover (petty_of)
    held: list = field(default_factory=list)      # the people whose pay the owner held this month (held_of)
    back: list = field(default_factory=list)      # [(label, คำนวณ row)] the petty cash paid back (คืนสำรอง) of the payment summary

    def col(self, key: str) -> Col:
        return next(c for c in self.cols if c.key == key)

    @property
    def paid_on(self) -> date:
        return pay_day(self.end)

    @property
    def month_name(self) -> str:
        return f"{THAI_MONTHS[self.end.month - 1]} {self.end.year + 543}"


def _status_line(s: Sheet) -> str:
    x = s.issued or {}
    if x.get("hq"):
        n = int(x.get("notes") or 0)
        return "สำเนาตามใบ HQ ของงวดนี้" + (f" · {n:,} คนไม่อยู่ในใบ HQ ตัวเลขยังไม่ครบ" if n else "")
    if x.get("at"):
        at = datetime.fromisoformat(str(x["at"]).replace("Z", "+00:00"))
        at = (at if at.tzinfo else at.replace(tzinfo=timezone.utc)).astimezone(pw.TH)
        return f"ส่งออก {be(at.date())} {at.hour:02d}:{at.minute:02d}" + (f" โดย {x['by']}" if x.get("by") else "")
    return "ร่าง — ยังไม่ส่งออก (ตัวเลขอาจเปลี่ยน)"


def _period(s: Sheet) -> str:
    return f"งวด {be(s.start)} – {be(s.end)}"


def _paint(c, info: dict, is_input: bool) -> None:
    """A cell's colour and note by its state: not final grey (with the reason), to check light orange, an input yellow."""
    if not info.get("final", True) or info.get("state") == "miss":
        c.fill = GREY
        _note(c, f"{NOT_FINAL}: {info.get('why') or 'ยังไม่มีตัวเลข'}")
    elif info.get("state") == "carry":
        c.fill = AMBER
        _note(c, f"{TO_CHECK}: {info.get('why')}" if info.get("why") else TO_CHECK)
    elif is_input:
        c.fill = INPUT
        c.font = Font(name=F, size=11, color="1F3FBF")


def _person_texts(p: dict, n: int, form: str, paid_on: Optional[date] = None) -> dict:
    return {"n": n, "code": p.get("code") or "", "name": with_foreign_name(p.get("name"), p.get("nickname")), "pos": p.get("position") or "", "grp": p.get("group") or "",
            "pay": PAY_TEXT.get(p["money"].get("paid_by"), PAY_TEXT[None]),
            "note": remark_line(remarks(p, paid_on)) if paid_on else ""}


def _write_calc(wb: Workbook, s: Sheet) -> None:
    K = wb.create_sheet("คำนวณ")
    fit = Fit(3)
    K["A1"] = f"ตารางคำนวณเงินเดือน {pm.FORMS[s.form]} · {_period(s)} · {_status_line(s)}"
    _font(K["A1"], True, 13)
    K["A2"] = ("ช่องสีเหลือง = ข้อมูลที่ระบบดึงมา (แก้ได้) · ช่องอื่นเป็นสูตร · สีเทา = ยังไม่ครบ (ดูหมายเหตุในช่อง) · สีส้ม = รอตรวจ"
               + {"drv": " · ค่าคอม A, B, C = (ยอดขาย − ค่าน้ำมัน) × % · ทวาย ค่าซอง = (ซอง − ค่าน้ำมัน ÷ 140) × บาท/ซอง",
                  "fac": " · ค่าแรง = (วันทำงาน − ไปกับรถ) × อัตรา + ไปกับรถ × อัตราไปกับรถ",
                  "kk": " · ทุกคนของแก่งคอยในแบบเดียว (ตามใบเงินเดือนแก่งคอยของ HQ) · ช่องที่ไม่ใช่ของคนนั้นว่างไว้ (ช่องเงินเป็น -) · ค่าแรง = วันทำงาน × อัตรา"
                        " · OT = ชม. × บาท/ชม. · ค่าคอม = ยอดขาย × %"}[s.form])
    _font(K["A2"], size=10, italic=True)
    for i, c in enumerate(s.cols, 1):
        c.letter = L(i)
        h = K.cell(3, i, c.head)
        _font(h, True, 10)
        h.fill, h.border = HEAD, BOX
        h.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        if c.kind == "h":
            K.column_dimensions[c.letter].hidden = True
        fit.note(3, i, c.head, True)
    K.row_dimensions[3].height = 36
    for n, p in enumerate(s.people):
        r = FIRST + n
        s.rows[p["id"]] = r
        m = p["money"]
        texts = _person_texts(p, n + 1, s.form, s.paid_on)
        refs = {c.key: f"{c.letter}{r}" for c in s.cols}
        vals: dict = {}
        why_net = " · ".join(m.get("missing") or []) or (m["net"].get("why") or "")
        infos = {c.key: c.get(p) for c in s.cols if c.kind == "in"}
        # every input's value first: a formula may stand before the inputs it sums (แก่งคอย's รวมหัก, as on HQ's own sheet)
        vals.update({k: x["value"] for k, x in infos.items()})
        vals.update({c.key: texts[c.key] for c in s.cols if c.kind == "t"})
        for i, c in enumerate(s.cols, 1):
            bold = c.key in ("income", "net")
            if c.kind == "t":
                v = texts[c.key]
                cell = K.cell(r, i, v)
                vals[c.key] = v
                _font(cell, bold, color=RED if c.key == "note" and remark_red(remarks(p, s.paid_on)) else None)
                if c.key == "note":
                    cell.alignment = Alignment(vertical="center", wrap_text=True)
            elif c.kind == "in":
                info = infos[c.key]
                v = info["value"]
                cell = K.cell(r, i, v)
                vals[c.key] = v
                _font(cell, bold)
                _paint(cell, info, True)
            else:
                v, text, note = _formula(s, c, p, m, r, refs, vals, why_net)
                cell = K.cell(r, i, text)
                vals[c.key] = v
                _font(cell, bold)
                if c.expect is not None:
                    e = c.expect(m)
                    _paint(cell, {"final": e["value"] is not None, "state": e["state"],
                                  "why": why_net if c.key in ("income", "net", "deductions") and e["value"] is None else e["why"]}, False)
                if note and cell.comment is None:
                    _note(cell, note)
            cell.border = BOX
            cell.number_format = (count_fmt(vals[c.key]) if c.fmt == COUNT else c.fmt) if c.kind != "t" or c.key == "n" else "General"
            if c.kind != "h":
                fit.note(r, i, shown(vals[c.key], cell.number_format), bold)
        s.values[p["id"]] = vals
    last = FIRST + len(s.people) - 1
    t = last + 1
    K.cell(t, 1, f"รวม {len(s.people)} คน")
    ntext = sum(1 for c in s.cols if c.kind == "t")             # the text columns before the figures (ลำดับ, รหัส, ชื่อ, หมายเหตุ ... จ่ายโดย)
    K.merge_cells(start_row=t, start_column=1, end_row=t, end_column=ntext)
    for i, c in enumerate(s.cols, 1):
        cell = K.cell(t, i)
        if i > ntext and c.total and s.people:
            cell.value = f"=SUM({c.letter}{FIRST}:{c.letter}{last})"
            total = sum(_v(s.values[p["id"]], c.key) for p in s.people)
            cell.number_format = count_fmt(total) if c.fmt == COUNT else MONEY
            if c.kind != "h":
                fit.note(t, i, shown(total, cell.number_format), True)
        _font(cell, True)
        cell.border = BOX
    _pay_summary(K, s, t + 2, last, fit)
    K.freeze_panes = "D4"
    fit.apply(K)
    note = K.column_dimensions[s.col("note").letter]          # review, 29 Nov 2026: a long remark wraps, the page is not shrunk
    note.width = min(note.width or NOTE_WIDTH, NOTE_WIDTH)
    K.sheet_view.zoomScale = 90


def _formula(s: Sheet, c: Col, p: dict, m: dict, r: int, refs: dict, vals: dict, why_net: str) -> tuple:
    """(what the cell shows, what is written) for a formula column. The formula is written only when it shows the page's figure; a
    figure not final holds just its known part (grey); a figure the formula cannot give (two rates by date, an HQ month's own figure)
    is the page's number, said so in a note."""
    text, note = c.formula.format(**refs), ""
    v = c.calc(vals)
    if c.key == "wage":                                       # two rates by date (SB-PD011): the split says itself, =9*350+8*400
        parts = [x for x in m.get("wage_parts") or [] if x.get("days")]
        day = [x for x in parts if x.get("kind") != "truck"]
        if len(day) > 1 or (day and _num(day[0]["rate"]) != _num((m.get("inputs") or {}).get("rate"))):
            text = "=" + "+".join(f"{pw.num(x['days']).replace(',', '')}*{pw.num(x['rate']).replace(',', '')}" for x in parts)
            v = float(sum(_d(x["days"]) * _d(x["rate"]) for x in parts))
            note = " · ".join(_part_words(x, day) for x in parts)
    if c.expect is None:
        return v, text, note
    e = c.expect(m)
    want = e["value"] if e["value"] is not None else e["partial"]
    if want is None:                                          # nothing of it is known yet: an empty grey cell, never a made-up 0
        return None, None, ""
    if _same(v, want):
        return v, text, note
    how = (m["items"].get(c.key) or {}).get("how") or (save_why(m) if c.key == "save_cf" else "")
    if m.get("source") == "hq":
        return want, want, ""
    if e["value"] is not None:
        s.fixed.append((p.get("code"), c.head))
    return want, want, BY_PAGE + (f": {how}" if how else "")


def save_why(m: dict) -> str:
    """Why สะสมยกไป is not ยกมา + หัก − คืน: ไม่คืน with its reason, or คืนแล้ว outside payroll (review, 29 Nov 2026: HQ's sheet showed
    ยกมา 4,000 -> ยกไป 0 with no word of why)."""
    rf = (m.get("items") or {}).get("refund") or {}
    return (m.get("save_cf") or {}).get("note") or (rf.get("how") if rf.get("outside") else "") or ""


def _part_words(x: dict, day: list) -> str:
    """350 ถึง 17/11/2569 · 400 ตั้งแต่ 18/11/2569 (the cell note of a wage at two rates)."""
    w = f"{pw.num(x['days'])} วัน × {pw.num(x['rate'])}"
    if x.get("kind") == "truck":
        return w + " (ไปกับรถ)"
    if len(day) > 1 and x.get("from") and x.get("to"):
        a, b = date.fromisoformat(x["from"]), date.fromisoformat(x["to"])
        return w + (f" ถึง {be(b)}" if x is day[0] else f" ตั้งแต่ {be(a)}")
    return w


def _num(x) -> Optional[float]:
    try:
        return None if x is None else round(float(x), 2)
    except (TypeError, ValueError):
        return None


def _pay_summary(K, s: Sheet, row: int, last: int, fit=None) -> None:
    """สรุปการจ่าย (HQ's summary sheet): โอนธนาคาร / เงินสด by จ่ายโดย; the workers' file also has HQ's คืนสำรอง lines -- empty yellow,
    IceBox has no source for them yet -- and the cash to draw."""
    pay = s.col("pay").letter
    net = s.col("net").letter
    first = FIRST
    K.cell(row, 1, "สรุปการจ่าย")
    _font(K.cell(row, 1), True, 12)
    row += 1
    rows = {}
    kinds = [("โอนธนาคาร", PAY_TEXT["bank"]), ("รับเงินสด", PAY_TEXT["cash"])]
    if any(p["money"].get("paid_by") not in PAY_TEXT or p["money"].get("paid_by") is None for p in s.people):
        kinds.append(("ยังไม่ระบุว่าจ่ายทางไหน", PAY_TEXT[None]))
    for label, said in kinds:
        K.cell(row, 1, label)
        K.cell(row, 5, f'=COUNTIF({pay}{first}:{pay}{last},"{said}")')
        K.cell(row, 7, f'=SUMIF({pay}{first}:{pay}{last},"{said}",{net}{first}:{net}{last})')
        K.cell(row, 7).number_format = MONEY
        for c in (1, 5, 7):
            _font(K.cell(row, c))
        if fit is not None:                                  # the amount sits in a narrow column: make it wide enough (no "####")
            amt = sum(float(p["money"]["net"]["value"] or 0) for p in s.people if PAY_TEXT.get(p["money"].get("paid_by"), PAY_TEXT[None]) == said)
            fit.note(row, 7, shown(amt, MONEY), True)
        rows[said] = row
        row += 1
    if s.form in ("fac", "kk"):
        span = f"11–25/{s.end.month:02d}/{s.end.year + 543}"     # the month's own second half (HQ's 10/2569 sheet: "11-25/10/2569")
        got = s.petty.get(FORM_BRANCH.get(s.form, ""))
        back = []
        # HQ's own lines: the workers' summary sheet's, and the two rows under the people of HQ's แก่งคอย sheet
        names = (f"คืนสำรองค่าใช้จ่าย {span}", f"คืนสำรองค่าน้ำมัน {span}") if s.form == "fac" else (f"ค่าใช้จ่าย {span}", f"ค่าน้ำมัน จ่ายสด {span}")
        for label, part in zip(names, ("expense", "fuel")):
            K.cell(row, 1, label)
            K.cell(row, 7).fill = INPUT
            K.cell(row, 7).number_format = MONEY
            if got:
                K.cell(row, 7, got[part])
                _note(K.cell(row, 7), f"จากใบปกเอกสารสิ้นเดือน ({got['file']} หน้า {got['page']}) — แก้ได้ถ้าใบสรุปของ HQ ต่างไป")
                if fit is not None:
                    fit.note(row, 7, shown(got[part], MONEY))
            else:
                _note(K.cell(row, 7), "พิมพ์ยอดจากใบสรุปของ HQ (ยังไม่มีเอกสารสิ้นเดือนของสาขานี้ในกล่องรับไฟล์)")
            _font(K.cell(row, 1))
            back.append(row)
            s.back.append((label, row))                      # the cash list's last rows refer to these cells (_write_paper)
            row += 1
        K.cell(row, 1, "เงินสดที่ต้องเบิก (รับเงินสด + คืนสำรอง)" if s.form == "fac" else "เงินสดที่ต้องเบิก (รับเงินสด + ค่าใช้จ่าย + ค่าน้ำมันจ่ายสด)")
        K.cell(row, 7, f"=G{rows[PAY_TEXT['cash']]}+G{back[0]}+G{back[1]}")
        K.cell(row, 7).number_format = MONEY
        _font(K.cell(row, 1), True)
        _font(K.cell(row, 7), True)
        cash = row
        row += 1
        parts = [f"G{rows[PAY_TEXT['bank']]}", f"G{cash}"] + ([f"G{rows[PAY_TEXT[None]]}"] if PAY_TEXT[None] in rows else [])
    else:
        parts = [f"G{r}" for r in rows.values()]
    K.cell(row, 1, "รวมทั้งหมด")
    if fit is not None:
        fit.note(row, 7, shown(sum(float(p["money"]["net"]["value"] or 0) for p in s.people), MONEY), True)
    K.cell(row, 7, "=" + "+".join(parts))
    K.cell(row, 7).number_format = MONEY
    _font(K.cell(row, 1), True)
    _font(K.cell(row, 7), True)
    waiting = [p for p in s.people if p["money"]["net"]["value"] is None]
    if waiting:
        row += 1
        K.cell(row, 1, f"รับสุทธิยังไม่ครบ {len(waiting)} คน (ช่องสีเทา): รวมไว้เฉพาะส่วนที่รู้แล้ว")
        _font(K.cell(row, 1), size=10, italic=True)


def _write_summary(wb: Workbook, s: Sheet) -> None:
    S = wb.active
    S.title = "สรุป"
    fit = Fit(3)
    S["A1"] = f"สรุปเงินเดือน {pm.FORMS[s.form]} · {_period(s)} · {_status_line(s)}"
    _font(S["A1"], True, 13)
    heads = ["รหัส", "ชื่อ", "กลุ่ม", "จ่ายโดย", "วันทำงาน", "รวมรับ", "รวมหัก", "รับสุทธิ", "สถานะ"]
    keys = ["code", "name", "grp", "pay", "days", "income", "deductions", "net"]
    for i, h in enumerate(heads, 1):
        c = S.cell(3, i, h)
        _font(c, True)
        c.fill, c.border = HEAD, BOX
        c.alignment = Alignment(horizontal="center")
        fit.note(3, i, h, True)
    for n, p in enumerate(s.people):
        r, k, m = 4 + n, s.rows[p["id"]], p["money"]
        vals = s.values[p["id"]]
        for i, key in enumerate(keys, 1):
            ref = f"'คำนวณ'!{s.col(key).letter}{k}"
            # a figure not final is an empty cell on คำนวณ: a plain reference would read it as 0 ("-"), so it stays empty here too
            # (review, 29 Nov 2026); SUM leaves the "" out
            c = S.cell(r, i, f'=IF({ref}="","",{ref})' if key in ("days", "income", "deductions", "net") else f"={ref}")
            _font(c)
            c.border = BOX
            if key in ("income", "deductions", "net"):
                c.number_format = MONEY
                e = m[key]
                if e["value"] is None:
                    c.fill = GREY
            elif key == "days":
                c.number_format = count_fmt(vals.get(key))
            fit.note(r, i, shown(vals.get(key), c.number_format))
        st = m["state"]
        said = "ครบ" if st == "ok" else f"{TO_CHECK}: {pm._reasons(m, 'carry')}" if st == "carry" else f"{NOT_FINAL}: {' · '.join(m.get('missing') or [])}"
        c = S.cell(r, 9, said)
        _font(c, size=10)
        c.border = BOX
        c.alignment = Alignment(wrap_text=True, vertical="top")
        if st != "ok":
            c.fill = GREY if st == "miss" else AMBER
        fit.note(r, 9, said)
    rr = 4 + len(s.people)
    S.cell(rr, 1, "รวม")
    for i in range(5, 9):
        S.cell(rr, i, f"=SUM({L(i)}4:{L(i)}{rr - 1})" if s.people else 0)
        S.cell(rr, i).number_format = MONEY if i > 5 else count_fmt(sum(_v(s.values[p["id"]], keys[i - 1]) for p in s.people))
        fit.note(rr, i, shown(sum(_v(s.values[p["id"]], keys[i - 1]) for p in s.people), MONEY), True)
    for i in range(1, 10):
        _font(S.cell(rr, i), True)
        S.cell(rr, i).border = BOX
    no_slip = [p for p in s.people if p["money"]["net"]["value"] is None]
    r = rr + 2
    S.cell(r, 1, f"ยังไม่ออกสลิป {len(no_slip)} คน (รับสุทธิยังไม่ครบ)" if no_slip else "ออกสลิปครบทุกคน")
    _font(S.cell(r, 1), True, 12)
    for p in no_slip:
        r += 1
        S.cell(r, 1, p.get("code") or "")
        S.cell(r, 2, f"{p.get('name') or ''}: {' · '.join(p['money'].get('missing') or [])}")
        _font(S.cell(r, 1), size=10)
        _font(S.cell(r, 2), size=10)
    zero = [p for p in s.people if p["money"]["net"]["value"] is not None and zero_line(p)]
    if zero:                                       # ไม่คืนสะสม (owner, 29 Nov 2026): on the sheet, no slip of 0
        r += 2
        S.cell(r, 1, f"ไม่ออกสลิป {len(zero)} คน (ยอด 0)")
        _font(S.cell(r, 1), True, 12)
        for p in zero:
            r += 1
            m = p["money"]
            why = save_why(m) or m["items"]["refund"].get("how") or "ไม่มียอดจ่าย / หัก"
            S.cell(r, 1, p.get("code") or "")
            S.cell(r, 2, f"{p.get('name') or ''}: {why}")
            _font(S.cell(r, 1), size=10)
            _font(S.cell(r, 2), size=10)
    if s.held:
        r += 2
        S.cell(r, 1, f"{pw.HOLD_PAY} {len(s.held)} คน (ไม่นับในยอดรวม ไม่ออกสลิป)")
        _font(S.cell(r, 1), True, 12)
        for p in s.held:
            r += 1
            m = p["money"]
            net = m["net"]["value"]
            S.cell(r, 1, p.get("code") or "")
            S.cell(r, 2, f"{p.get('name') or ''}: รับสุทธิ {f'{net:,.2f}' if net is not None else NOT_FINAL} — ยังไม่จ่าย")
            _font(S.cell(r, 1), size=10)
            _font(S.cell(r, 2), size=10)
    S.freeze_panes = "A4"
    fit.apply(S)
    S.column_dimensions["I"].width = min(MAX_WIDTH, S.column_dimensions["I"].width or MAX_WIDTH)


# the วิธีคิด line of an item -> the คำนวณ column that holds exactly that figure (else the figure itself is written)
SAME_COLUMN = {"kk": {"wage": "wage", "ot": "ot", "commission": "commission", "bag": "bag", "trip": "trip", "bonus": "bonus", "extra": "extra",
                      "refund": "refund", "savings": "savings", "advance": "advance", "common": "common", "penalty": "fault", "other": "other",
                      "sso": "sso"},
               "drv": {"wage": "wage", "commission": "commission", "bag": "bag", "bonus": "bonus", "ot": "ot", "trip": "trip", "extra": "extra",
                       "refund": "refund", "savings": "savings", "advance": "advance", "common": "common", "sso": "sso"},
               "fac": {"wage": "wage", "refund": "refund", "savings": "savings", "advance": "advance", "common": "common", "penalty": "fault",
                       "other": "other", "sso": "sso"}}


def _write_how(wb: Workbook, s: Sheet) -> None:
    W = wb.create_sheet("วิธีคิด")
    W["A1"] = f"วิธีคิดเงินเดือน {pm.FORMS[s.form]} · {_period(s)} (ตัวเลขดึงจากแท็บ คำนวณ)"
    _font(W["A1"], True, 13)
    q = lambda key, k: f"'คำนวณ'!{s.col(key).letter}{k}"
    t = lambda key, k: f'TEXT({q(key, k)},"#,##0")'
    r = 3
    for p in s.people:
        k, m = s.rows[p["id"]], p["money"]
        pay = PAY_TEXT.get(m.get("paid_by"), PAY_TEXT[None])
        W.cell(r, 1, f"{p.get('code') or ''}  {p.get('name') or ''} · กลุ่ม {p.get('group') or '-'}"
                     + (f" ({p['group_label']})" if p.get("group_label") else "") + f" · จ่ายโดย {pay}")
        W.merge_cells(start_row=r, start_column=1, end_row=r, end_column=4)
        _font(W.cell(r, 1), True, 10)
        W.cell(r, 1).fill = GREY
        r += 1
        lines = []
        days = (p.get("cells") or {}).get("days") or {}
        if (m.get("inputs") or {}).get("days") is not None or days.get("state") == "miss":
            lines.append(("วันทำงาน", days.get("note") or days.get("text") or "", f"={q('days', k)}", "วันทำงาน", days.get("state") == "miss",
                          '#,##0.## "วัน"'))
        for ln in m.get("lines") or []:
            how = ln.get("how") or ""
            if ln.get("state") == "miss":
                how = (how + " · " if how else "") + f"{NOT_FINAL}: {ln.get('why') or ''}"
            elif ln.get("state") == "carry":
                how = (how + " · " if how else "") + f"{TO_CHECK}: {ln.get('why') or ''}"
            col = SAME_COLUMN[s.form].get(ln["key"])
            if col and any(c.key == col for c in s.cols):
                val = f"={q(col, k)}"
            else:
                val = ln["value"] if ln["value"] is not None else ln.get("partial")
            lines.append(((f"หัก: {ln['label']}" if ln["key"] in pm.DEDUCT else ln["label"]), how, val, ln.get("src") or "", ln["value"] is None, MONEY))
        lines.append(("รวมรับ", " + ".join(ln["label"] for ln in m.get("lines") or [] if ln["key"] in pm.INCOME) or "-", f"={q('income', k)}", "",
                      m["income"]["value"] is None, MONEY))
        lines.append(("รวมหัก", "รวมทุกรายการหักข้างบน", f"={q('deductions', k)}", "", m["deductions"]["value"] is None, MONEY))
        lines.append(("รับสุทธิ", "รวมรับ − รวมหัก" + (f" · {NOT_FINAL}: {' · '.join(m.get('missing') or [])}" if m["net"]["value"] is None else ""),
                      f"={q('net', k)}", "", m["net"]["value"] is None, MONEY))
        lines.append(("สะสม", f'="ยกมา "&{t("save_bf", k)}&" + หักเดือนนี้ "&{t("savings", k)}&" − คืน "&{t("refund", k)}&" = ยกไป "&{t("save_cf", k)}',
                      f"={q('save_cf', k)}", save_why(m) or m["save_bf"].get("why") or "", m["save_cf"]["value"] is None, MONEY))
        lines.append(("ค้างเงินกู้", f'="ค้างยกมา "&{t("owe_bf", k)}&" − หักเดือนนี้ "&TEXT({q("borrow", k)}+{q("card", k)},"#,##0")&" = ค้างยกไป "&{t("owe_cf", k)}',
                      f"={q('owe_cf', k)}", "ตารางผ่อนเงินกู้", m["owe_cf"]["value"] is None, MONEY))
        for lab, how, val, src, grey, fmt in lines:
            for i, x in enumerate([lab, how, val, src], 1):
                c = W.cell(r, i, x)
                _font(c, lab in ("รับสุทธิ", "รวมรับ", "รวมหัก"), 9)          # small: more people on a screen (owner, 29 Nov 2026)
                c.border = BOX
                c.alignment = Alignment(vertical="top", wrap_text=True)
                if i == 3:
                    c.number_format = fmt
                    if grey:
                        c.fill = GREY
            r += 1
        r += 1
    for col, w in zip("ABCD", (21, 82, 11, 40)):
        W.column_dimensions[col].width = w
    W.sheet_view.zoomScale = 90


# --------------------------------------------------------------------------------------------- สลิป (slip.py of the drafts)
def _slip_put(X, r, c, v, sz=11, h="left", fmt=None, underline=None):
    cell = X.cell(r, c, v)
    cell.font = Font(name=SF, size=sz, bold=True, underline=underline)
    cell.alignment = Alignment(horizontal=h, vertical="center")
    if fmt:
        cell.number_format = fmt
    return cell


def _frame(X, r1, r2, c1=1, c2=10):
    for rr in range(r1, r2 + 1):
        for cc in range(c1, c2 + 1):
            X.cell(rr, cc).border = Border(left=thin if cc == c1 else None, right=thin if cc == c2 else None,
                                           top=thin if rr == r1 else None, bottom=thin if rr == r2 else None)


def _hline(X, r, c1, c2):
    for cc in range(c1, c2 + 1):
        b = X.cell(r, cc).border
        X.cell(r, cc).border = Border(left=b.left, right=b.right, top=thin, bottom=b.bottom)


def _vline(X, r1, r2, c):
    for rr in range(r1, r2 + 1):
        b = X.cell(rr, c).border
        X.cell(rr, c).border = Border(left=thin, right=b.right, top=b.top, bottom=b.bottom)


def zero_line(p: dict) -> bool:
    """Nothing paid and nothing taken (รวมรับ, รวมหัก and รับสุทธิ all 0): a leaver whose savings are not paid back (ไม่คืน, owner 29 Nov
    2026) -- on the sheet for the record, but no slip."""
    m = p.get("money") or {}
    return all(((m.get(k) or {}).get("value") is not None and abs(m[k]["value"]) < 0.005) for k in ("income", "deductions", "net"))


def slip_people(s: Sheet) -> list[dict]:
    """Who gets a slip: a รับสุทธิ that is final or to check (amber keeps its number), and not a line of all 0. Not final: listed on
    สรุป instead (a 0 line too, with why)."""
    return [p for p in s.people if p["money"]["net"]["value"] is not None and not zero_line(p)]


def _write_slips(wb: Workbook, s: Sheet, accounts: Optional[dict]) -> None:
    X = wb.create_sheet("สลิป")
    for i, w in enumerate(SLIP_WIDTHS, 1):
        X.column_dimensions[L(i)].width = w
    have = {c.key for c in s.cols}
    C = {k: s.col(v).letter for k, v in SLIPCOL[s.form].items() if v in have}
    month_name = s.month_name
    nxt = s.paid_on                                                                  # วันที่จ่าย: the 1st after the period's end
    who = slip_people(s)
    for n, p in enumerate(who):
        k = s.rows[p["id"]]
        r = 1 + n * SLIP
        q = lambda key: f"='คำนวณ'!{C[key]}{k}"
        _slip_put(X, r, 2, "บริษัท สระบุรีวารีเทพ จำกัด")
        rs = remarks(p, nxt)
        if rs:                                       # HQ's remark on the slip's top line, right (ไม่ให้เบี้ยขยัน red, as HQ's)
            X.merge_cells(start_row=r, start_column=7, end_row=r, end_column=10)
            c = _slip_put(X, r, 7, "หมายเหตุ: " + remark_line(rs), h="right")
            if remark_red(rs):
                c.font = Font(name=SF, size=11, bold=True, color=RED)
        _slip_put(X, r + 1, 1, "ประจำเดือน :", 12)
        _slip_put(X, r + 1, 2, month_name, 12)
        X.merge_cells(start_row=r + 1, start_column=7, end_row=r + 1, end_column=10)
        _slip_put(X, r + 1, 7, "สลิปเงินเดือน", 16, "center")
        for cc in range(7, 11):
            X.cell(r + 1, cc).fill = GREY
        top = r + 2
        _slip_put(X, top, 1, "รหัส :", h="right"); _slip_put(X, top, 2, q("code"))
        _slip_put(X, top, 4, "ชื่อ-สกุล :", h="right"); _slip_put(X, top, 5, q("name"))
        _slip_put(X, top, 7, "ตำแหน่ง :", h="right"); _slip_put(X, top, 8, q("pos"))            # left: a long position spills into the empty I, not over its label
        _slip_put(X, top, 10, "วันที่จ่าย", h="center")
        _slip_put(X, top + 1, 1, "แผนก :", h="right")
        _slip_put(X, top + 1, 2, "พนักงานขับรถ" if s.form == "drv" else (p.get("position") or ""), h="center")
        _slip_put(X, top + 1, 7, "เลขที่บัญชี :", h="right")
        if p["money"].get("paid_by") == "bank" and accounts and accounts.get(p["id"]):
            _slip_put(X, top + 1, 8, str(accounts[p["id"]]), fmt="@")                 # the owner's download only
        _slip_put(X, top + 1, 10, be(nxt), h="center")
        _slip_put(X, top + 2, 1, "ข้อมูลการทำงาน :", underline="single")
        _slip_put(X, top + 2, 4, "รายได้ :", underline="single")
        _slip_put(X, top + 2, 10, "รวมรับ", h="center")
        work = [("วันทำงานจริง", q("days"), "วัน"), ("ลางาน", "-", "วัน"), ("ขาดงาน", "-", "วัน"), ("มาสาย", "-", "นาที"), ("ออกก่อน", "-", "นาที"),
                # OT hours (แก่งคอย) only for someone who has OT: anyone else "-", as the other forms' slips (review, 29 Nov 2026: not "0")
                ("OT", q("ot") if "ot" in C and p["money"]["items"]["ot"]["state"] != "na" else "-", "ชม.")]
        for i, (lab, v, u) in enumerate(work):
            rr = top + 3 + i
            _slip_put(X, rr, 1, lab); _slip_put(X, rr, 2, v, h="right", fmt="General"); _slip_put(X, rr, 3, u)
        _slip_put(X, top + 3, 4, "รายได้จากการทำงาน"); _slip_put(X, top + 3, 5, q("wage"), h="right", fmt=SLIP_MONEY); _slip_put(X, top + 3, 6, "บาท")
        _slip_put(X, top + 4, 4, "รายได้จากเปอร์เซ็นต์"); _slip_put(X, top + 4, 5, q("pct"), h="right", fmt=SLIP_MONEY); _slip_put(X, top + 4, 6, "บาท")
        _slip_put(X, top + 3, 7, "รายได้อื่นๆ"); _slip_put(X, top + 3, 8, q("other"), h="right", fmt=SLIP_MONEY); _slip_put(X, top + 3, 9, "บาท")
        X.merge_cells(start_row=top + 3, start_column=10, end_row=top + 4, end_column=10)
        _slip_put(X, top + 3, 10, q("inc"), 10, h="right", fmt=SLIP_TOTAL)
        _slip_put(X, top + 5, 4, "ค่าใช้จ่าย :", underline="single")
        _slip_put(X, top + 5, 10, "รวมหัก", h="center")
        left = [("หักประกันสังคม", q("sso")), ("หักสะสม", q("save")), ("หักขาดงาน", "-"), ("เบิกล่วงหน้า", q("adv")), ("หักเงินกู้ยืม", q("loan"))]
        right = [("ค่าส่วนกลาง", q("common")), ("รายหักอื่นๆ1", q("fine")), ("รายหักสินค้าสูญหาย", q("short") if "short" in C else "-"),
                 ("กู้ยืมค้างสุทธิ", q("loanbal")), ("เงินสะสมสุทธิ", q("savebal"))]
        for i in range(5):
            rr = top + 6 + i
            _slip_put(X, rr, 4, left[i][0]); _slip_put(X, rr, 5, left[i][1], h="right", fmt=SLIP_MONEY); _slip_put(X, rr, 6, "บาท")
            _slip_put(X, rr, 7, right[i][0]); _slip_put(X, rr, 8, right[i][1], h="right", fmt=SLIP_MONEY); _slip_put(X, rr, 9, "บาท")
        X.merge_cells(start_row=top + 6, start_column=10, end_row=top + 10, end_column=10)
        _slip_put(X, top + 6, 10, q("ded"), h="right", fmt=SLIP_TOTAL)
        net = top + 11
        _slip_put(X, net, 4, "รับสุทธิ", h="center")
        X.merge_cells(start_row=net, start_column=5, end_row=net, end_column=9)
        # BAHTTEXT is one of Excel's "future" functions: the file must spell it _xlfn.BAHTTEXT (Excel writes it so), else LibreOffice -- and
        # Excel itself until the cell is typed again -- shows #NAME? (checked with LibreOffice, 29 Nov 2026)
        _slip_put(X, net, 5, f"=_xlfn.BAHTTEXT('คำนวณ'!{C['net']}{k})", h="center")
        _slip_put(X, net, 10, q("net"), h="right", fmt=SLIP_TOTAL)
        for cc in range(4, 10):
            X.cell(net, cc).fill = GREY
        _slip_put(X, net + 1, 1, "ลงชื่อผู้รับเงิน", 10)
        _slip_put(X, net + 1, 7, "วันที่รับเงิน", 10)
        _frame(X, top, net + 1)                                   # the lines HQ draws
        _hline(X, top + 2, 1, 10); _hline(X, top + 5, 4, 10); _hline(X, net, 4, 10); _hline(X, net + 1, 1, 10); _hline(X, top + 1, 10, 10)
        _hline(X, top + 3, 10, 10)
        _vline(X, top, net + 1, 10)
        _vline(X, top + 2, net, 4)
        if (n + 1) % 3 == 0 and n + 1 < len(who):
            X.row_breaks.append(Break(id=r + SLIP - 1))
    # printing: 3 slips per A4 page at 100 %, every slip the same height, a page break after each 3rd -- a slip never runs onto the next page
    for rr in range(1, len(who) * SLIP + 1):
        X.row_dimensions[rr].height = SLIP_ROW_PT
    X.sheet_view.showGridLines = False
    X.page_setup.paperSize = X.PAPERSIZE_A4
    X.page_setup.orientation = "portrait"
    X.page_setup.scale = 100
    X.sheet_properties.pageSetUpPr.fitToPage = False
    X.page_margins.top = X.page_margins.bottom = 0.45
    X.page_margins.left = X.page_margins.right = 0.4
    X.page_margins.header = X.page_margins.footer = 0.2
    X.print_options.horizontalCentered = True
    if who:
        X.print_area = f"A1:J{len(who) * SLIP}"


# --------------------------------------------------------------------------------------------- HQ's papers: รับสด, เซ็นรับสลิป
def paid_people(s_people: list[dict], how: str) -> list[tuple[int, dict]]:
    """[(ที่, person)] of the people of a form paid by `how` (bank / cash), in staff-code order and numbered 1, 2, 3 ... on the list itself
    (owner, 29 Nov 2026: "why is ที่ like that? ... dont" -- not HQ's gaps); someone with nothing paid nor taken (ไม่คืน, zero_line) is on no
    list."""
    who = sorted((p for p in s_people if (p.get("money") or {}).get("paid_by") == how and not zero_line(p)), key=lambda p: str(p.get("code") or ""))
    return list(enumerate(who, 1))


def papers(form: str, people: list[dict]) -> list[tuple[str, str]]:
    """HQ's papers of a form after สลิป, [(tab, kind)] in HQ's order: the drivers' sign sheet, and their cash list only when someone
    is paid in cash; the workers' and แก่งคอย's cash list always (the petty cash paid back is on it), their sign sheet when someone is
    paid by bank (HQ sends none for them; the owner wants the full package)."""
    bank, cash = bool(paid_people(people, "bank")), bool(paid_people(people, "cash"))
    cash_tab = "รับสด แก่งคอย" if form == "kk" else "รับสด"
    if form == "drv":
        return ([("เซ็นรับสลิป", SIGN)] if bank else []) + ([(cash_tab, CASH)] if cash else [])
    return [(cash_tab, CASH)] + ([("เซ็นรับสลิป", SIGN)] if bank else [])


BOOK_TABS = ["สรุป", "วิธีคิด", "คำนวณ", "สลิป"]


def tabs(form: str, people: list[dict]) -> list[str]:
    """Every tab of a form's workbook, in order: v9's four, then HQ's papers (papers) -- what the file name and the pay page's export
    card say it holds (review, 29 Nov 2026: the drivers' card said รับสด while no driver is paid in cash)."""
    return BOOK_TABS + [tab for tab, _k in papers(form, people)]


def _paper_title(s: Sheet, kind: str) -> str:
    if kind == CASH:
        return {"drv": f"{COMPANY}  รับเงินสด พนักงานขับรถ เดือน {s.month_name}", "fac": f"{COMPANY}  รับเงินสด ฝ่ายผลิต เดือน {s.month_name}",
                "kk": f"{COMPANY}  รับสดแก่งคอย เดือน {s.month_name}"}[s.form]
    return {"drv": "ใบเซ็นต์รับสลิปจัดส่ง บจ. สระบุรีวารีเทพ", "fac": f"ใบเซ็นต์รับสลิป {COMPANY} ฝ่ายผลิต เดือน {s.month_name}",
            "kk": f"ใบเซ็นต์รับสลิป {COMPANY} แก่งคอย เดือน {s.month_name}"}[s.form]


def _paper_cell(X, r: int, c: int, v, font: Font, h: str = "left", fmt: Optional[str] = None, shrink: bool = False):
    cell = X.cell(r, c, v)
    cell.font = font
    # a space off the lines, as HQ's (a centred header needs none)
    cell.alignment = Alignment(horizontal=h, vertical="center", shrink_to_fit=shrink, wrap_text=False, indent=0 if h == "center" else 1)
    if fmt:
        cell.number_format = fmt
    return cell


def _write_paper(wb: Workbook, s: Sheet, tab: str, kind: str) -> None:
    """One of HQ's papers (รับสด / เซ็นรับสลิป) as HQ's PDFs show it: a bold title, a bordered table ที่ | scan no. | รายชื่อ | หมายเหตุ
    | แผนก (ตำแหน่ง) | จำนวนเงิน | ลงชื่อ, HQ's remarks in หมายเหตุ, the name plain (red: ไม่ให้เบี้ยขยัน), the amount a formula on his รับสุทธิ of คำนวณ (empty
    while not final: he is on สรุป's ยังไม่ออกสลิป), on the cash list the petty cash paid back, a SUM total. A4 portrait, fit to width,
    the title and header repeated on each page, no gridlines."""
    X = wb.create_sheet(tab)
    who = paid_people(s.people, "cash" if kind == CASH else "bank")
    net = s.col("net").letter
    for i, w in enumerate(LIST_WIDTHS, 1):
        X.column_dimensions[L(i)].width = w
    _paper_cell(X, 1, 1, _paper_title(s, kind),
                        Font(name=LF, size=22, bold=True, color=BLUE) if kind == SIGN else Font(name="Tahoma", size=11, bold=True))
    X.row_dimensions[1].height = 30
    heads = ["ที่", "scan no.", "รายชื่อ", "หมายเหตุ", "แผนก" if kind == CASH else "", "จำนวนเงิน", "ลงชื่อพนักงาน" if kind == CASH else "ลงชื่อ"]
    for i, h in enumerate(heads, 1):
        _paper_cell(X, 2, i, h, Font(name=NF, size=10) if i == 2 else Font(name=LF, size=18, bold=True), "center")
    X.row_dimensions[2].height = 42
    rows = []                                                 # (ที่, code, name, remark, red, position, amount)
    for n, p in who:
        rs = remarks(p, s.paid_on)
        amount = f"='คำนวณ'!{net}{s.rows[p['id']]}" if p["money"]["net"]["value"] is not None else None
        rows.append((n, p.get("code") or "", with_foreign_name(p.get("name"), p.get("nickname")), remark_line(rs), remark_red(rs), p.get("position") or "", amount))
    if kind == CASH:                                          # the petty cash paid back: the payment summary's own cells
        for i, (label, row) in enumerate(s.back, 1):
            rows.append((len(who) + i, "", label, "", False, "", f"='คำนวณ'!G{row}"))
    r = 2
    tall = SIGN_ROW_PT if kind == SIGN else LIST_ROW_PT
    for n, code, name, note, red, pos, amount in rows:
        r += 1
        _paper_cell(X, r, 1, n, Font(name=NF, size=10, bold=True), "right")
        _paper_cell(X, r, 2, code, Font(name=NF, size=10))
        _paper_cell(X, r, 3, name, Font(name=LF, size=16, bold=True), shrink=True)
        _paper_cell(X, r, 4, note or None, Font(name=LF, size=14, bold=True, color=RED if red else None), shrink=True)
        _paper_cell(X, r, 5, pos, Font(name=LF, size=14, bold=True), shrink=True)
        _paper_cell(X, r, 6, amount, Font(name=NF, size=10, bold=True), "right", LIST_MONEY)
        _paper_cell(X, r, 7, None, Font(name=LF, size=16))
        X.row_dimensions[r].height = tall
    last = r
    r += 1
    _paper_cell(X, r, 1, "รวม", Font(name=LF, size=16, bold=True), "center")
    X.merge_cells(start_row=r, start_column=1, end_row=r, end_column=5)
    _paper_cell(X, r, 6, f"=SUM(F3:F{last})" if last >= 3 else 0, Font(name=NF, size=10, bold=True), "right", LIST_TOTAL)
    X.row_dimensions[r].height = 26
    # HQ's lines: thin inside, medium round the table and under the header
    for rr in range(2, r + 1):
        for cc in range(1, 8):
            X.cell(rr, cc).border = Border(left=med if cc == 1 else thin, right=med if cc == 7 else thin,
                                           top=med if rr in (2, 3, r) else thin, bottom=med if rr in (2, r) else thin)
    # under the table (not printed with the header): who is not on it yet, and why
    waiting = [p for _n, p in who if p["money"]["net"]["value"] is None]
    unknown = [p for p in s.people if p["money"].get("paid_by") not in ("bank", "cash") and not zero_line(p)]
    notes = []
    if waiting:
        notes.append(f"รับสุทธิยังไม่ครบ {len(waiting)} คน (จำนวนเงินว่างไว้ ไม่อยู่ในยอดรวมใบนี้ ดูแท็บ สรุป): " + ", ".join(p.get("code") or "" for p in waiting))
    if unknown:
        notes.append(f"ยังไม่ระบุว่าจ่ายทางไหน {len(unknown)} คน (ไม่อยู่ในใบนี้): " + ", ".join(p.get("code") or "" for p in unknown))
    for t in notes:
        r += 1
        _paper_cell(X, r, 1, t, Font(name=F, size=9, italic=True))
    X.sheet_view.showGridLines = False
    X.print_options.gridLines = False
    X.page_setup.paperSize = X.PAPERSIZE_A4
    X.page_setup.orientation = "portrait"
    X.page_setup.fitToWidth = 1
    X.page_setup.fitToHeight = 0
    X.sheet_properties.pageSetUpPr.fitToPage = True
    X.page_margins.top = X.page_margins.bottom = 0.5
    X.page_margins.left = X.page_margins.right = 0.4
    X.page_margins.header = X.page_margins.footer = 0.2
    X.print_title_rows = "1:2"
    X.print_area = f"A1:G{last + 1}"
    X.oddFooter.left.text = f"{pm.FORMS[s.form]} · {_period(s)} · {_status_line(s)}".replace("&", "&&")
    X.oddFooter.left.size = 8
    X.oddFooter.right.text = "หน้า &P / &N"
    X.oddFooter.right.size = 8
    X.freeze_panes = "A3"


# --------------------------------------------------------------------------------------------- the whole workbook
FORM_BRANCH = {"fac": "สระบุรี", "kk": "แก่งคอย"}         # whose month-end petty cash a form's summary pays back


def petty_of(files: Optional[list]) -> dict:
    """The month-end papers' petty cash per branch (owner, 29 Nov 2026: "these two cells i think you can get from the month summaries"):
    the cover page (page_kind cover, cover_parts {expense, fuel}) of the branch's end-of-month file (half "end", read or booked), the
    newest file of a branch first -> {branch: {expense, fuel, file, page}}. Pure."""
    out: dict = {}
    for f in sorted(files or [], key=lambda x: str(x.get("uploaded_at") or ""), reverse=True):
        if f.get("status") not in ("read", "booked") or f.get("half") != "end":
            continue
        branches = [b for b in (f.get("branches") or []) if b]
        if len(branches) != 1 or branches[0] in out:
            continue
        for pg in f.get("pages") or []:
            parts = pg.get("cover_parts") if isinstance(pg, dict) and pg.get("page_kind") == "cover" else None
            if isinstance(parts, dict):
                out[branches[0]] = {"expense": float(parts.get("expense") or 0), "fuel": float(parts.get("fuel") or 0),
                                    "file": str(f.get("file_name") or ""), "page": pg.get("n")}
                break
    return out


def petty(month: str) -> dict:
    """petty_of over the month's drop-box files (a read; {} when it cannot be read -- the cells stay to be typed)."""
    from app import supabase
    try:
        files = supabase.select_all("inbox_files", {"select": "id,file_name,status,branches,uploaded_at,half:preview->half,pages:preview->ai_pages",
                                                    "month": f"eq.{month}", "order": "id.asc"})
    except Exception:
        return {}
    return petty_of(files)


def sheet(answer: dict, form: str, issued: Optional[dict] = None) -> Sheet:
    form = FORMS.get(str(form or "").strip().lower())
    if not form:
        raise pw.PayrollError(BAD_FORM)
    if not answer.get("ready"):
        raise pw.PayrollError("หน้าคิดเงินยังไม่พร้อม")
    people = people_of(answer, form)
    cols = driver_cols(extra_income(people)) if form == "drv" else kk_cols(people) if form == "kk" else worker_cols()
    # หมายเหตุ (HQ's remarks, remarks()) right after the name (owner, 29 Nov 2026: "these should go into remarks maybe after the name")
    at = next(i for i, c in enumerate(cols) if c.key == "name") + 1
    cols = cols[:at] + [Col("หมายเหตุ", "note", "t", total=False)] + cols[at:]
    start, end = date.fromisoformat(answer["start"]), date.fromisoformat(answer["end"])
    return Sheet(form, answer["month"], start, end, issued, cols, people, petty=answer.get("petty") or {}, held=held_of(answer, form))


def build(answer: dict, form: str, accounts: Optional[dict] = None, issued: Optional[dict] = None) -> tuple[Workbook, Sheet]:
    """The workbook of one form of a pay month from the pay page's answer. accounts = {employee id: bank account}, the owner's download
    only (None: the slips leave เลขที่บัญชี blank). issued: what the file is (Sheet.issued), said on its first rows."""
    s = sheet(answer, form, issued)
    wb = Workbook()
    _write_calc(wb, s)                                        # first: the other tabs refer to its rows
    _write_summary(wb, s)
    _write_how(wb, s)
    _write_slips(wb, s, accounts)
    wb.move_sheet("วิธีคิด", offset=-1)                       # v9's order: สรุป, วิธีคิด, คำนวณ, สลิป
    for tab, kind in papers(s.form, s.people):                # then HQ's papers (never an account number on them)
        _write_paper(wb, s, tab, kind)
    wb.active = 0
    for ws in (wb["สรุป"], wb["วิธีคิด"], wb["คำนวณ"]):
        ws.page_setup.paperSize = ws.PAPERSIZE_A4
        ws.page_setup.orientation = "landscape"
        ws.page_setup.fitToWidth = 1
        ws.page_setup.fitToHeight = 0
        ws.sheet_properties.pageSetUpPr.fitToPage = True
    wb.calculation.fullCalcOnLoad = True                      # openpyxl writes no cached values: Excel works every formula out on open
    return wb, s


def filename(answer: dict, form: str, issued: Optional[dict] = None) -> str:
    """เงินเดือน พนักงานขับรถ สระบุรี 11-2569 · สรุป · วิธีคิด · คำนวณ · สลิป · เซ็นรับสลิป.xlsx: the exported file and every tab in it
    (tabs; owner, 29 Nov 2026: "i need the full package"); a copy of HQ's month says (ตามใบ HQ), a draft (ร่าง)."""
    f = FORMS[str(form).strip().lower()]
    end = date.fromisoformat(answer["end"])
    x = issued or {}
    tail = " (ตามใบ HQ)" if x.get("hq") else "" if x.get("at") else " (ร่าง)"
    inside = " · ".join(tab.split()[0] for tab in tabs(f, people_of(answer, f)))
    return f"เงินเดือน {pm.FORMS[f]} {end.month:02d}-{end.year + 543} · {inside}{tail}.xlsx"


def workbook(answer: dict, form: str, accounts: Optional[dict] = None, issued: Optional[dict] = None) -> bytes:
    wb, _s = build(answer, form, accounts, issued)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def accounts() -> dict:
    """{employee id: bank account} of everyone who has one -- the ONLY reader of the account numbers in the app (owner, 28 Nov 2026:
    bank accounts in employee_pay_rules, owner only). Called by the owner's download alone; a column not there yet reads as none."""
    from app import supabase
    try:
        rows = supabase.select_all("employee_pay_rules", {"select": "employee_id,bank_account", "bank_account": "not.is.null",
                                                          "order": "employee_id.asc"})
    except supabase.SupabaseError as exc:
        if any(x in str(exc) for x in pw.NO_TABLE + pw.NO_COLUMN):
            return {}
        raise
    return {str(r["employee_id"]): str(r["bank_account"]).strip() for r in rows if str(r.get("bank_account") or "").strip()}


def bank_rows() -> dict:
    """{employee id: {account, holder, paid_by}} for the bank's transfer file (app/payroll_bank.py): the owner's file and its upload check
    only, never an answer of the pay page. holder = the name the account is in (schema_v151)."""
    from app import supabase
    rows = supabase.select_all("employee_pay_rules", {"select": "employee_id,paid_by,bank_account,bank_account_name", "order": "employee_id.asc"})
    return {str(r["employee_id"]): {"account": str(r.get("bank_account") or "").strip(), "holder": str(r.get("bank_account_name") or "").strip(),
                                    "paid_by": r.get("paid_by")} for r in rows}


def fill_bank(employee_id: str, account: Optional[str], holder: str) -> bool:
    """What the owner's uploaded bank file says of one person: the account only where none is on file (the filter says so to the database
    too, so one typed meanwhile is never written over), the account's name. Never logged, never echoed."""
    from app import supabase
    if account is None:
        return bool(supabase.update("employee_pay_rules", {"employee_id": f"eq.{employee_id}"}, {"bank_account_name": holder}))
    return bool(supabase.update("employee_pay_rules", {"employee_id": f"eq.{employee_id}", "or": "(bank_account.is.null,bank_account.eq.)"},
                                {"bank_account": account, "bank_account_name": holder}))


def set_account(employee_id: str, account: str) -> bool:
    """The account number of someone who has a pay rule, written -- the ONLY writer in the app, beside the only reader (owner, 27 Dec
    2026: typed by him on a new person's ใบสมัครงาน card). False = no pay rule row to keep it on. Never logged, never echoed."""
    from app import supabase
    return bool(supabase.update("employee_pay_rules", {"employee_id": f"eq.{employee_id}"}, {"bank_account": str(account).strip()}))


CHANGED = "ตัวเลขเปลี่ยนตั้งแต่เปิดหน้า — ดูหน้าที่โหลดใหม่แล้วกดดาวน์โหลดอีกครั้ง"


def export(month, form, fingerprint, by: str, today: date, now: Optional[datetime] = None) -> tuple[bytes, str, dict]:
    """POST /api/payroll/export (the owner only, app/main.py): (the workbook, its file name, the form's export status as it now is).
    The month is built afresh. A month HQ worked out: a copy of HQ's figures, nothing recorded. Otherwise the form must be ready
    (payroll.export_status) and its figures the ones the owner saw (fingerprint) -- else PayrollConflict (409) with the status, so the
    page shows what is undone. Loan instalments are NOT recorded here: they become คืนแล้ว on the 1st, once the salary is paid
    (loans.close_month, owner 29 Nov 2026), so a plan changed after an export still reaches the pay page. The export is recorded (app/payroll_close.py record) and the
    workbook written from those very figures."""
    from app import payroll_close
    f = FORMS.get(str(form or "").strip().lower())
    if not f:
        raise pw.PayrollError(BAD_FORM)
    month = pw.parse_month(month)

    def ready() -> tuple[dict, dict]:
        answer = pw.load(month, today, fresh=True)
        if not answer.get("ready"):
            raise pw.PayrollError("หน้าคิดเงินยังไม่พร้อม")
        st = answer["export"][f]
        if st["hq"]:
            return answer, st
        if not st["ok"]:
            raise pw.PayrollConflict(st["button"], st)
        if not fingerprint or str(fingerprint) != st["fingerprint"]:
            raise pw.PayrollConflict(CHANGED, st)
        return answer, st

    with payroll_close.LOCK:                                  # one export at a time: the two forms pressed together keep both records
        answer, st = ready()
        answer = {**answer, "petty": petty(month)}
        if st["hq"]:
            issued = {"hq": True, "notes": len(st.get("notes") or [])}
            return workbook(answer, f, accounts(), issued), filename(answer, f, issued), st
        entry = payroll_close.record(month, f, answer, by, now)      # the same figures as recorded already: that record, unchanged
    from app import acc_app_payroll
    acc_app_payroll.after_export(month, f)                    # the exported figures into the books (never raises: the download goes ahead)
    issued = {"at": entry["at"], "by": entry["by"]}
    done = {**st, "exported": {"at": entry["at"], "at_th": pw.dmy_hm(entry["at"]), "by": entry["by"], "fingerprint": entry["fingerprint"]},
            "changed": False, "say": f"ส่งออกแล้ว {pw.dmy_hm(entry['at'])}" + (f" โดย {entry['by']}" if entry["by"] else "")}
    return workbook(answer, f, accounts(), issued), filename(answer, f, issued), done
