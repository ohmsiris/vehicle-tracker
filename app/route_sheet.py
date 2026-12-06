"""
ใบงานคนขับ: the driver's paper sheet (the Word files in `7 ใบขาย คนขับ`), made from IceBox -- owner, 10 Nov 2026.

The bookkeeper prints it straight away, as Excel (to_xlsx) or from the print view in the office page (static/salesheets.js, saved as
PDF from the browser). Same layout as the paper: the header (รถเบอร์ / พนักงานขับรถ / วันที่ / สาย / เบอร์โทรศัพท์), the customers in
route order with ถัง and ราคา, one column per product, รวมเงิน, เก่ายกมา, จ่ายเก่า, จ่ายสด, รวมจ่าย, ค้าง, then รวมถุง / รวมเงิน and the
box underneath: รับ by trip, คืน, ขายได้, the money, the notes counted, and the mileage. Black and white (official paper).

* With a day the phone sheet holds, every number is filled in. Without one it is the blank sheet for the driver to fill by hand.
* เก่ายกมา = what the customer owed before this day (all earlier days in IceBox); ค้าง = what they owe after it.
* Shops a driver added (เพิ่มลูกค้าเอง) come after the route's customers, marked "(เพิ่มเอง)".
"""
import re
from datetime import date
from io import BytesIO
from typing import Optional

from app.route_sales import KEYS, NOTES, PRODUCTS, SHORT, _num, clean_returns, clean_walkins

COLS = ["ลูกค้า", "ถัง", "ราคา", *[lab for _, lab in PRODUCTS], "รวมเงิน", "เก่ายกมา", "จ่ายเก่า", "จ่ายสด", "รวมจ่าย", "ค้าง"]


def split_prices(prices: dict, free: bool = False) -> dict:
    """A shop with different prices per product: {product: price}. The paper leaves ราคา empty, draws a diagonal line in each priced
    product's cell and writes that price under it (owner, 11 Nov 2026; the Word sheets do the same). One price for all: {}."""
    p = {k: _num(v) for k, v in (prices or {}).items() if k in KEYS and _num(v) > 0}
    return p if not free and len(set(p.values())) > 1 else {}


def price_text(prices: dict, free: bool = False) -> str:
    """ราคา as the paper writes it: one number when every product costs the same, else one letter per product (ญ40 พ90)."""
    if free:
        return "ฟรี"
    p = {k: _num(v) for k, v in (prices or {}).items() if k in KEYS and _num(v) > 0}
    if not p:
        return ""
    vals = set(p.values())
    if len(vals) == 1:
        return f"{next(iter(vals)):g}"
    return " ".join(f"{SHORT[k]}{p[k]:g}" for k in KEYS if k in p)


def build(route: dict, customers: list[dict], day: Optional[str], day_row: Optional[dict], lines: list[dict], before: dict) -> dict:
    """Everything one printed sheet shows. customers = the route list (seq order); day_row = sale_days (None: a blank sheet);
    lines = that day's sale_lines; before = {customer id (str): owed before this day}."""
    by_cust = {str(ln["customer_id"]): ln for ln in lines if ln.get("customer_id")}
    by_walk = {ln["walkin"]: ln for ln in lines if ln.get("walkin")}
    rows = []

    def row(name, bins, prices, free, ln, owed):
        q = (ln or {}).get("qty") or {}
        amount = _num((ln or {}).get("amount"))
        paid, old = _num((ln or {}).get("paid")), _num((ln or {}).get("old_paid"))
        invoice = (ln or {}).get("billing") == "invoice"
        after = owed if invoice else owed + amount - paid - old
        split = split_prices(prices, free)
        return {"name": name, "bins": bins or "", "price": "" if split else price_text(prices, free), "split": split,
                "q": {k: _num(q.get(k)) or None for k in KEYS},
                "amount": amount or None, "owed_before": owed or None, "old_paid": old or None, "paid": paid or None,
                "paid_all": (paid + old) or None, "owed_after": round(after, 2) or None, "invoice": invoice, "sold": bool(ln)}

    for c in customers:
        rows.append({"seq": c["seq"], **row(f"{c['seq']}. {c['name']}", c.get("bins"), c.get("prices"), c.get("free"),
                                             by_cust.get(str(c["id"])), _num(before.get(str(c["id"]))))})
    doc = (day_row or {}).get("doc") or {}
    for w in clean_walkins(doc.get("new_customers")):
        rows.append({"seq": None, **row(f"{w['name']} (เพิ่มเอง)", "", w["prices"], False, by_walk.get(w["name"]), 0.0)})

    t = (day_row or {}).get("totals") or {}
    loads = [{k: _num((ld.get("q") or {}).get(k)) or None for k in KEYS} for ld in doc.get("loads") or []]
    cash = doc.get("cash") or {}
    totals = {
        "q": {k: sum(r["q"][k] or 0 for r in rows) or None for k in KEYS},
        "amount": sum(r["amount"] or 0 for r in rows) or None, "owed_before": sum(r["owed_before"] or 0 for r in rows) or None,
        "old_paid": sum(r["old_paid"] or 0 for r in rows) or None, "paid": sum(r["paid"] or 0 for r in rows) or None,
        "paid_all": sum(r["paid_all"] or 0 for r in rows) or None, "owed_after": sum(r["owed_after"] or 0 for r in rows) or None,
    }
    # คืน: what compute() used -- หน้าโรง's count, else the driver's (doc.returns); totals saved before that fall back to the raw counts
    foh, drv = clean_returns((day_row or {}).get("returns_foh")), clean_returns(doc.get("returns"))
    returned = t.get("returned") or foh or drv or None
    returned_by = t.get("returned_by") or ("office" if foh else "driver" if drv else None)
    summary = None
    if day_row:
        km_start, km = t.get("km_start"), t.get("km")
        summary = {
            "loads": loads,
            "loaded": {k: _num((t.get("loaded") or {}).get(k)) or None for k in KEYS},
            "returned": {k: _num((returned or {}).get(k)) or None for k in KEYS} if returned else None,
            "sold": {k: _num((t.get("sold") or {}).get(k)) or None for k in KEYS},
            "diff": {k: _num((t.get("diff") or {}).get(k)) or None for k in KEYS} if returned else None,
            "returned_by": returned_by if returned else None,
            "returned_label": "คืน (คนขับ)" if returned and returned_by == "driver" else "คืน",
            "amount": t.get("amount"), "invoiced": t.get("invoiced"), "credit": t.get("credit"), "cash_sales": t.get("cash_sales"),
            "old_paid": t.get("old_paid"), "expected_cash": t.get("expected_cash"), "counted": t.get("counted"),
            "owed_before": totals["owed_before"], "owed_after": totals["owed_after"],
            "notes": {str(n): _num(cash.get(str(n))) or None for n in NOTES}, "coins": _num(cash.get("coins")) or None,
            "km_end": _num(doc.get("km_end")) or None, "km_start": km_start, "km": km, "flags": t.get("flags") or [],
            "status": day_row.get("status"),
        }
    return {"truck_no": route["truck_no"], "driver": route.get("driver_name") or "", "route": route.get("name") or "",
            "phone": route.get("driver_phone") or "", "day": day, "products": [{"key": k, "label": lab} for k, lab in PRODUCTS],
            "rows": rows, "totals": totals, "summary": summary}


def load(route_id: int, day: Optional[date]) -> dict:
    from app import supabase
    from app.route_sales import RouteSalesError, _customers, _day
    r = supabase.select("sale_routes", {"select": "id,truck_no,name,driver_name,driver_phone", "id": f"eq.{int(route_id)}", "limit": "1"})
    if not r:
        raise RouteSalesError("ไม่พบสายนี้")
    d = _day(r[0]["id"], day) if day else None
    lines, before = [], {}
    if d:
        lines = supabase.select_all("sale_lines", {"select": "customer_id,walkin,qty,amount,paid,old_paid,billing", "day_id": f"eq.{d['id']}",
                                                   "order": "id.asc"})
        for ln in supabase.select_all("sale_lines", {"select": "customer_id,amount,paid,old_paid,billing", "route_id": f"eq.{r[0]['id']}",
                                                     "day": f"lt.{day.isoformat()}", "order": "id.asc"}):
            if ln["customer_id"] and ln["billing"] != "invoice":          # as route_sales._balances: วางบิล is not ค้าง
                k = str(ln["customer_id"])
                before[k] = before.get(k, 0.0) + _num(ln["amount"]) - _num(ln["paid"]) - _num(ln["old_paid"])
    return build(r[0], _customers(r[0]["id"]), day.isoformat() if day else None, d, lines, before)


def be_date(iso: Optional[str]) -> str:
    if not iso:
        return ""
    y, m, d = iso.split("-")
    return f"{d}/{m}/{y}"


# --------------------------------------------------------------------------------------------- Excel
# Owner, 6 Dec 2026: "I believe you can do better" -- Sarabun, no page number, thin margins (top and bottom most of all), the driver's
# details at the top of EVERY page, the summary box on the FIRST page only, nothing overflowing, long names made to fit.
# So: rows 1-3 (driver details + column titles) repeat on each printed page; A4 portrait at a fixed scale worked out from the column
# widths (not "fit to page", so the page breaks we set are where Excel breaks); page 1 = the first customers + the box (รับ / คืน /
# ขายได้, the money, the notes counted); the other pages = the rest of the customers, then รวมถุง / รวมเงิน. Every text is measured with
# the Sarabun font file: a long name gets a smaller font to stay on one line, and only wraps when even that is too small; rows are as
# tall as Excel draws Sarabun (its line is 1.853 em: usWinAscent 1286 + usWinDescent 567), so nothing is cut.
XL_FONT = "Sarabun"
#         ลูกค้า ถัง  ราคา ซอง  กั๊ก ใหญ่ เล็ก แพ็ค บด  รวมเงิน เก่ายกมา จ่ายเก่า จ่ายสด รวมจ่าย ค้าง
WIDTHS = [24.5, 15, 5.5, 5.2, 5.2, 5.2, 5.2, 5.2, 5.2, 9.5, 8.5, 9, 8, 8, 8]    # J, L wide enough for the box labels (ค้างยกมา, รวมรับเงิน)
MARGIN_LR, MARGIN_TB = 0.15, 0.15                 # inches: almost none (owner, 6 Dec 2026)
HARD_EDGE = 14.2                                  # points a printer can't reach on each side anyway (the office HP: measured)
PAPERS = [(595.3, 841.9)]                         # A4 only (owner, 6 Dec 2026: "i only use A4")
LINE = 1.853                                      # Excel's line height for Sarabun, in em
PAD = 5.0                                         # points of room above + below the text in a row
ROW_MIN = 28.0                                    # never smaller than a hand can write in
TITLE_H = [34.0, 31.0, 25.0]                      # the three rows repeated on every page
BOX_H = 27.0                                      # a row of the summary box
SAFETY = 0.98                                     # Excel's own rounding: leave a little room
SZ, SZ_TITLE, SZ_BINS = 14, 11, 10
NAME_SIZES = [14, 13.5, 13, 12.5, 12, 11.5, 11]    # one line at the largest that fits ...
NAME_WRAP_SIZES = [12, 11.5, 11, 10.5, 10, 9.5, 9]  # ... else two lines (then three at 9)
BIN_SIZES = [10, 9.5, 9, 8.5, 8]
SPLIT_Q, SPLIT_P = 12, 9                          # a priced-per-product cell: the quantity over the price
EXTRA_BLANK_ROWS = 6                              # a blank sheet gets room for shops the driver adds by hand


def _col_pt(w: float) -> float:
    return (w * 7 + 5) * 0.75                     # Excel width (characters of the default font) -> pixels -> points


def _room() -> float:
    """What one printed page holds under the three repeated rows, in row-height points. The sheet prints one page wide (Excel picks the
    scale), so everything is shrunk by (paper width - edges) / (the columns' width); a page then holds (paper height - edges) / that."""
    total = sum(_col_pt(w) for w in WIDTHS)
    return min((h - 2 * HARD_EDGE) * total / (w - 2 * HARD_EDGE) for w, h in PAPERS) * SAFETY - sum(TITLE_H)


def _lines_h(lines: int, size: float) -> float:
    return lines * size * LINE + PAD


_FONTS: dict = {}


def text_pt(text: str, size: float, bold: bool = False) -> float:
    """How wide `text` prints in Sarabun at `size` pt (static/fonts/sarabun-*.ttf), plus 4% for Excel's own rounding; a rough guess if
    the font file can't be read."""
    if bold not in _FONTS:
        try:
            from pathlib import Path

            from PIL import ImageFont
            f = Path(__file__).resolve().parent.parent / "static" / "fonts" / ("sarabun-bold.ttf" if bold else "sarabun-regular.ttf")
            _FONTS[bold] = ImageFont.truetype(str(f), size=100)
        except Exception:
            _FONTS[bold] = None
    f = _FONTS[bold]
    return (f.getlength(text) * size / 100 if f else len(text) * size * 0.6) * 1.04


def wrap_lines(text: str, width_pt: float, size: float, bold: bool = False) -> int:
    """How many lines `text` takes in a cell `width_pt` wide (Excel breaks at spaces; a word longer than the cell breaks inside)."""
    lines = 0
    for para in (text or "").split("\n"):
        n, cur = 1, ""
        for word in para.split(" "):
            nxt = f"{cur} {word}" if cur else word
            if text_pt(nxt, size, bold) <= width_pt or not cur:
                cur = nxt
            else:
                n, cur = n + 1, word
            while text_pt(cur, size, bold) > width_pt and len(cur) > 1:          # one word wider than the cell
                n, cur = n + 1, cur[max(1, int(len(cur) * width_pt / text_pt(cur, size, bold))):]
        lines += n
    return max(1, lines)


def fit_name(text: str, width_pt: float, bold: bool) -> tuple[float, int]:
    """(font size, lines) for a customer's name: one line at the largest size that fits, else two (then three) smaller lines."""
    for size in NAME_SIZES:
        if text_pt(text, size, bold) <= width_pt:
            return size, 1
    for size in NAME_WRAP_SIZES:
        if wrap_lines(text, width_pt, size, bold) <= 2:
            return size, 2
    return NAME_WRAP_SIZES[-1], max(3, wrap_lines(text, width_pt, NAME_WRAP_SIZES[-1], bold))


def bins_text(bins: str, width_pt: float, size: float = SZ_BINS) -> str:
    """The bin numbers, as many to a line as fit (the paper lists every bin, so they all stay)."""
    out, cur = [], ""
    for b in [x.strip() for x in (bins or "").split(",") if x.strip()]:
        nxt = f"{cur}, {b}" if cur else b
        if cur and text_pt(nxt + ",", size) > width_pt:
            out.append(cur + ",")
            cur = b
        else:
            cur = nxt
    return "\n".join(out + ([cur] if cur else []))


def fit_bins(bins: str, width_pt: float) -> tuple[str, float]:
    """(text, font size): the largest size that keeps the bins to two lines, else the smallest size."""
    for size in BIN_SIZES:
        t = bins_text(bins, width_pt, size)
        if t.count("\n") < 2:
            return t, size
    return bins_text(bins, width_pt, BIN_SIZES[-1]), BIN_SIZES[-1]


def _fmt(v) -> str:
    """Whole baht with commas; satang only when there are some; 0 prints as nothing."""
    whole = v is None or float(v) == int(float(v))
    return "#,##0;-#,##0;" if whole else "#,##0.00;-#,##0.00;"


def page_breaks(heights: list[float], tail: float, room: float, carry: int = 2) -> list[int]:
    """Where the pages break in a run of rows: heights = each row's height; tail = what must follow the last row on the same page
    (รวมถุง / รวมเงิน); room = what a page holds. Returns the indexes of the rows a new page starts with. If the tail does not fit under
    the last rows, the last `carry` rows move over with it (so it never stands alone on a page)."""
    starts, used = [], 0.0
    for i, h in enumerate(heights):
        if used + h > room and used > 0:
            starts.append(i)
            used = 0.0
        used += h
    if heights and used + tail > room:
        first = starts[-1] if starts else 0
        k = len(heights) - min(carry, len(heights) - first)
        while k < len(heights) and sum(heights[k:]) + tail > room:                # carry fewer if even those don't fit
            k += 1
        if k > first:                             # (k == len: not even one row fits beside it -- it goes alone)
            starts.append(k)
    return starts


def first_page(heights: list[float], totals_h: float, box_h: float, room: float) -> int:
    """How many customers page 1 takes: all of them when they fit with the totals and the box, else as many as fit above the box."""
    if sum(heights) + totals_h + box_h <= room:
        return len(heights)
    k, used = 0, box_h
    while k < len(heights) and used + heights[k] <= room:
        used += heights[k]
        k += 1
    if k == len(heights):                         # they all fit with the box but not the totals: the last two go over with the totals
        k = max(0, k - 2)                         # (else Excel breaks the page inside the box)
    return k


# The box under the customers has its own column widths, in screen pixels (one Excel width unit = 7 px), not the customer table's
# (owner, 6 Dec 2026: "make รับ smaller and have even spaces for the ice types / รวมขาย รวมรับ cash columns should be bigger"):
#         label  6 ice types, even   label value label value note   (the money counted: the rest of the width)
BOX_PX = [68] + [52] * 6 + [74, 105, 77, 105, 60]


def grid() -> tuple[list[float], list[tuple[int, int]], list[tuple[int, int]], list[int], list[int]]:
    """Excel gives a column one width in every row, so the customer table and the box sit on one finer grid: every edge of either
    table is a grid edge, and each cell is merged across the grid columns under it. Returns (the grid's widths, each customer column
    as its (first, last) grid column, each box column the same way, the customer edges in px, the box edges in px)."""
    cust = [0.0]
    for w in WIDTHS:
        cust.append(cust[-1] + w * 7)
    cust = [round(x) for x in cust]
    box = [0]
    for d in BOX_PX:
        box.append(box[-1] + d)
    assert box[-1] < cust[-1], "the box is wider than the sheet"
    box.append(cust[-1])
    box = [next((c for c in cust if abs(c - b) <= 1), b) for b in box]   # 1 px off a customer edge: the same edge, no sliver
    edges = sorted(set(cust) | set(box))
    at = {e: i for i, e in enumerate(edges)}
    widths = [(b - a) / 7 for a, b in zip(edges, edges[1:])]

    def spans(pts):
        return [(at[a] + 1, at[b]) for a, b in zip(pts, pts[1:])]
    return widths, spans(cust), spans(box), cust, box


def _write(ws, s: dict) -> None:
    from openpyxl.cell.rich_text import CellRichText, TextBlock
    from openpyxl.cell.text import InlineFont
    from openpyxl.styles import Alignment, Border, Font, Side
    from openpyxl.utils import get_column_letter
    from openpyxl.worksheet.pagebreak import Break

    F = XL_FONT
    thin = Side(style="thin", color="000000")
    dot = Side(style="dotted", color="000000")
    BOXED, NONE = (thin, thin, thin, thin), (None, None, None, None)
    f_n, f_b = Font(name=F, size=SZ), Font(name=F, size=SZ, bold=True)
    f_t = Font(name=F, size=SZ_TITLE, bold=True)
    fit = dict(vertical="center", shrink_to_fit=True)               # one line; Excel shrinks it if it would still overflow
    center, right, left1 = Alignment(horizontal="center", **fit), Alignment(horizontal="right", **fit), Alignment(horizontal="left", **fit)
    widths, CC, BC, cust_px, box_px = grid()
    for i, w in enumerate(widths, start=1):
        ws.column_dimensions[get_column_letter(i)].width = w
    ncol, ng = len(COLS), len(widths)
    inner = [(b - a + 5) * 0.75 - 6 for a, b in zip(cust_px, cust_px[1:])]    # room for text in a customer cell, in points

    def area(r1, g1, r2, g2, v=None, font=f_n, align=left1, fmt=None, sides=BOXED, diagonal=False):
        """One cell over rows r1..r2 and grid columns g1..g2 (merged when it is more than one), outlined with sides =
        (left, right, top, bottom), None = no line."""
        if (r1, g1) != (r2, g2):
            ws.merge_cells(start_row=r1, start_column=g1, end_row=r2, end_column=g2)
        L, R, T, B = sides
        for rr in range(r1, r2 + 1):
            for cc in range(g1, g2 + 1):
                ws.cell(row=rr, column=cc).border = Border(left=L if cc == g1 else None, right=R if cc == g2 else None,
                                                           top=T if rr == r1 else None, bottom=B if rr == r2 else None)
        cell = ws.cell(row=r1, column=g1)
        cell.value = v
        cell.font, cell.alignment = font, align
        if diagonal:
            cell.border = Border(left=L, right=R, top=T, bottom=B, diagonal=thin, diagonalUp=True)
        if fmt:
            cell.number_format = fmt
        return cell

    def cust(r, c1, c2, v=None, font=f_n, align=left1, fmt=None, sides=BOXED, diagonal=False):
        """A cell over customer columns c1..c2 (1 = ลูกค้า)."""
        return area(r, CC[c1 - 1][0], r, CC[c2 - 1][1], v, font, align, fmt, sides, diagonal)

    def bx(r1, c1, r2, c2, v=None, font=f_n, align=center, fmt=None, sides=BOXED):
        """A cell over box columns c1..c2 (0 = the รับ labels, 1-6 the ice types, 7-12 the money and the notes)."""
        return area(r1, BC[c1][0], r2, BC[c2][1], v, font, align, fmt, sides)

    # rows 1-2: the driver's details; row 3: the column titles. All three repeat on every printed page.
    def label_value(label, value, big=16):
        return CellRichText(TextBlock(InlineFont(rFont=F, sz=12), f"{label}  "), TextBlock(InlineFont(rFont=F, sz=big, b=True), value or " "))

    one = Alignment(horizontal="left", vertical="center")
    one_r = Alignment(horizontal="right", vertical="center")
    cust(1, 1, 2, label_value("รถเบอร์", str(s["truck_no"] or ""), 18), align=one, sides=NONE)
    cust(1, 3, 9, label_value("พนักงานขับรถ", s["driver"]), align=one, sides=NONE)
    cust(1, 10, ncol, label_value("วันที่", be_date(s["day"]) or "...................."), align=one_r, sides=NONE)
    cust(2, 1, 9, label_value("สาย", s["route"]), align=one, sides=NONE)
    cust(2, 10, ncol, label_value("เบอร์โทรศัพท์", s["phone"]), align=one_r, sides=NONE)
    for c, title in enumerate(COLS, start=1):
        cust(3, c, c, title, f_t, center)
    for r, h in enumerate(TITLE_H, start=1):
        ws.row_dimensions[r].height = h

    # every customer row, measured first (the page breaks need the heights)
    specs = []
    rows = list(s["rows"]) + ([None] * EXTRA_BLANK_ROWS if not s["day"] else [])
    for row in rows:
        if row is None:
            specs.append({"row": None, "h": ROW_MIN})
            continue
        bold = row["sold"]
        size, lines = fit_name(row["name"], inner[0], bold)
        bins, bsize = fit_bins(row["bins"], inner[1])
        h = max(ROW_MIN, _lines_h(lines, size), _lines_h(bins.count("\n") + 1, bsize) if bins else 0,
                SPLIT_Q * LINE + SPLIT_P * LINE + 2 if row["split"] else 0)
        specs.append({"row": row, "h": h, "size": size, "lines": lines, "bins": bins, "bsize": bsize})

    def write_customer(r, sp):
        ws.row_dimensions[r].height = sp["h"]
        row = sp["row"]
        if row is None:                                   # an empty row for a shop the driver adds by hand
            for c in range(1, ncol + 1):
                cust(r, c, c)
            return
        grey = "595959" if s["day"] and not row["sold"] else None       # a shop that bought nothing that day: grey
        nf = Font(name=F, size=sp["size"], bold=row["sold"], color=grey)
        # no shrink_to_fit on names: Excel's own shrink misjudges Thai and makes names tiny that fit already -- fit_name sized them
        cust(r, 1, 1, row["name"], nf, Alignment(horizontal="left", vertical="center", wrap_text=sp["lines"] > 1))
        cust(r, 2, 2, sp["bins"] or None, Font(name=F, size=sp["bsize"]),
             Alignment(horizontal="center", vertical="center", wrap_text=True) if "\n" in sp["bins"] else center)
        cust(r, 3, 3, row["price"] or None, f_n, center)
        for i, k in enumerate(KEYS):
            q = row["q"][k]
            if k in row["split"]:                         # this product has its own price: diagonal line, the price under it
                p = f"{row['split'][k]:g}"
                v = CellRichText(TextBlock(InlineFont(rFont=F, sz=SPLIT_Q, b=True), f"{q:g}\n"),
                                 TextBlock(InlineFont(rFont=F, sz=SPLIT_P), p)) if q else p
                cust(r, 4 + i, 4 + i, v, Font(name=F, size=SPLIT_P), Alignment(horizontal="right", vertical="bottom", wrap_text=True),
                     diagonal=True)
            else:
                cust(r, 4 + i, 4 + i, q, f_n, center, _fmt(q))
        cust(r, 10, 10, row["amount"], f_n, right, _fmt(row["amount"]))
        for c, key in ((11, "owed_before"), (12, "old_paid"), (13, "paid"), (14, "paid_all")):
            cust(r, c, c, row[key], f_n, right, _fmt(row[key]))
        if row["invoice"] and row["amount"]:
            cust(r, 15, 15, "วางบิล", Font(name=F, size=12), center)
        else:
            cust(r, 15, 15, row["owed_after"], f_n, right, _fmt(row["owed_after"]))

    tt = s["totals"]

    def write_totals(r):
        for label, money in (("รวมถุง", False), ("รวมเงิน", True)):
            cust(r, 1, 3, label, f_b, center)
            for i, k in enumerate(KEYS):
                q = None if money else tt["q"][k]
                cust(r, 4 + i, 4 + i, q, f_b, center, _fmt(q))
            for c, key in ((10, "amount"), (11, "owed_before"), (12, "old_paid"), (13, "paid"), (14, "paid_all"), (15, "owed_after")):
                v = tt[key] if money else None
                cust(r, c, c, v, f_b, right, _fmt(v))
            ws.row_dimensions[r].height = ROW_MIN
            r += 1
        return r

    # the box underneath, as the paper draws it (owner, 6 Dec 2026: "the table below doesn't match the original"; the cells and what
    # goes in them as route_docx._summary fills the Word template), on its own columns (BOX_PX): 9 rows --
    #   label | 6 products | label + value | label + value | note + count
    #   รับ   | titles     | รวมขาย       | รวมรับ        | 1000 =
    #   1     | trip 1     | คืนถุง        | รวมจ่าย       | 500 =
    #   2     | trip 2     | ขาด          | คงเหลือ       | 100 =
    #   3     | trip 3+    | เกิน          | จ่ายเก่า       | 50 =
    #   รวม   | loaded     | ค้างยกมา      | รวมรับเงิน     | 20 =
    #   คืน   | returned   | ค้างยกไป      | ส่งเงิน (4 rows, the oval inside) | เหรียญ =
    #   ขายได้ | sold       | ผู้นับถุง       |               | รวมเงิน (3 rows)
    #   รวมขาย | .......... n ถุง | (blank)  |
    #   เขียนแจ้ง | จ่ายเก่า ..........  | รวมจ่าย  |
    sm = s["summary"] or {}
    loads = sm.get("loads") or []
    trips = [loads[0] if loads else {}, loads[1] if len(loads) > 1 else {},
             {k: sum((ld or {}).get(k) or 0 for ld in loads[2:]) or None for k in KEYS} if len(loads) > 2 else {}]
    stock = [("1", trips[0]), ("2", trips[1]), ("3", trips[2]), ("รวม", sm.get("loaded") or {}),
             (sm.get("returned_label") or "คืน", sm.get("returned") or {}), ("ขายได้", sm.get("sold") or {})]
    diff = sm.get("diff") or {}
    short = sum(-v for v in diff.values() if v and v < 0) or None
    over = sum(v for v in diff.values() if v and v > 0) or None
    col_g = [("รวมขาย", sm.get("amount")), ("คืนถุง", None), ("ขาด", short), ("เกิน", over), ("ค้างยกมา", sm.get("owed_before")),
             ("ค้างยกไป", sm.get("owed_after")), ("ผู้นับถุง", None)]
    col_i = [("รวมรับ", None), ("รวมจ่าย", None), ("คงเหลือ", None), ("จ่ายเก่า", sm.get("old_paid")), ("รวมรับเงิน", sm.get("expected_cash"))]
    notes = sm.get("notes") or {}
    note_rows = [(f"{n} =", notes.get(str(n))) for n in NOTES] + [("เหรียญ =", sm.get("coins"))]
    sold_bags = sum((sm.get("sold") or {}).get(k) or 0 for k in KEYS) or None
    box_rows = 9
    flags = " · ".join(sm.get("flags") or [])
    flags_h = _lines_h(wrap_lines("ที่ไม่ตรง: " + flags, sum(inner) - 10, 12), 12) if flags else 0
    GAP = 10.0
    box_h = GAP + box_rows * BOX_H + (GAP + flags_h if flags else 0)

    def fitted(text, c1, c2, bold=False, top=SZ, low=9):
        """A label's font: the largest size (<= top) that keeps it on one line across box columns c1..c2."""
        w = (box_px[c2 + 1] - box_px[c1] + 5) * 0.75 - 6
        size = top
        while size > low and text_pt(text, size, bold) > w:
            size -= 0.5
        return Font(name=F, size=size, bold=bold)

    def oval(top_row, r_off_pt, gcol, height_pt, width_px):
        """The ส่งเงิน oval: a picture (openpyxl draws no shapes), anchored inside its box at grid column gcol."""
        from openpyxl.drawing.image import Image as XLImage
        from openpyxl.drawing.spreadsheet_drawing import AnchorMarker, OneCellAnchor
        from openpyxl.drawing.xdr import XDRPositiveSize2D
        from PIL import Image, ImageDraw
        px_w, px_h = width_px, height_pt * 4 / 3                         # points -> screen pixels
        k = 4                                                             # drawn at 4x, for a clean line
        im = Image.new("RGBA", (int(px_w * k), int(px_h * k)), (255, 255, 255, 0))
        ImageDraw.Draw(im).ellipse((k, k, int(px_w * k) - k - 1, int(px_h * k) - k - 1), outline=(0, 0, 0, 255), width=int(1.6 * k))
        buf = BytesIO()
        im.save(buf, format="PNG")
        buf.seek(0)
        pic = XLImage(buf)
        pic.anchor = OneCellAnchor(_from=AnchorMarker(col=gcol - 1, colOff=int(6 * 9525), row=top_row - 1, rowOff=int(r_off_pt * 12700)),
                                   ext=XDRPositiveSize2D(int(px_w * 9525), int(px_h * 9525)))
        ws.add_image(pic)

    def write_box(r):
        ws.row_dimensions[r].height = GAP
        t = r + 1                                          # the box's first row
        for j in range(box_rows):
            ws.row_dimensions[t + j].height = BOX_H
        bx(t, 0, t, 0, "รับ", fitted("รับ", 0, 0, True))
        for i, (_, lab) in enumerate(PRODUCTS):
            bx(t, 1 + i, t, 1 + i, lab, f_t)
        for j, (lab, q) in enumerate(stock, start=1):
            bx(t + j, 0, t + j, 0, lab, fitted(lab, 0, 0, lab == "ขายได้"))
            for i, k in enumerate(KEYS):
                v = (q or {}).get(k)
                bx(t + j, 1 + i, t + j, 1 + i, v, f_n, center, _fmt(v))
        for j, (lab, v) in enumerate(col_g):               # label, value (the money: wide)
            bx(t + j, 7, t + j, 7, lab, fitted(lab, 7, 7, False, 13))   # labels plain, as on the paper
            bx(t + j, 8, t + j, 8, v, f_b if lab == "รวมขาย" else f_n, right, _fmt(v))
        for j, (lab, v) in enumerate(col_i):               # label, value
            bx(t + j, 9, t + j, 9, lab, fitted(lab, 9, 9, False, 13))
            bx(t + j, 10, t + j, 10, v, f_b if lab == "รวมรับเงิน" else f_n, right, _fmt(v))
        for j, (lab, v) in enumerate(note_rows):           # note, count
            bx(t + j, 11, t + j, 11, lab, fitted(lab, 11, 11, False, 13), right)
            bx(t + j, 12, t + j, 12, v, f_n, right, _fmt(v))
        # ส่งเงิน: over rows 6-9 of the 2nd money column, the label at the top and the oval inside the box
        bx(t + 5, 9, t + 8, 10, "ส่งเงิน", Font(name=F, size=13, bold=True), Alignment(horizontal="left", vertical="top"))
        oval(t + 5, 21, BC[9][0], 4 * BOX_H - 21 - 5, box_px[11] - box_px[9] - 12)
        # รวมเงิน: note + count over rows 7-9 -- the money counted
        counted = sm.get("counted")
        v = CellRichText(TextBlock(InlineFont(rFont=F, sz=13, b=True), "รวมเงิน\n"),
                         TextBlock(InlineFont(rFont=F, sz=16, b=True), f"{counted:,.0f}" if counted == int(counted) else f"{counted:,.2f}")) \
            if counted else "รวมเงิน"
        bx(t + 6, 11, t + 8, 12, v, Font(name=F, size=13, bold=True), Alignment(horizontal="left", vertical="top", wrap_text=True))
        # the two rows the driver writes on: รวมขาย .... n ถุง / เขียนแจ้ง จ่ายเก่า .... รวมจ่าย
        a, b = t + 7, t + 8
        bx(a, 0, a, 0, "รวมขาย", fitted("รวมขาย", 0, 0))
        bx(a, 1, a, 5, sold_bags, f_n, right, _fmt(sold_bags), sides=(thin, dot, thin, thin))   # the paper's dotted line
        bx(a, 6, a, 6, "ถุง", f_n, right, sides=(dot, thin, thin, thin))
        bx(a, 7, a, 7)
        bx(a, 8, a, 8)
        bx(b, 0, b, 0, "เขียนแจ้ง", fitted("เขียนแจ้ง", 0, 0))
        bx(b, 1, b, 6, "จ่ายเก่า", f_n, left1)
        bx(b, 7, b, 7, "รวมจ่าย", fitted("รวมจ่าย", 7, 7, False, 13))
        bx(b, 8, b, 8)
        r = t + box_rows
        if flags:                                         # (no mileage / ตรวจ row: owner, 11 Nov 2026)
            ws.row_dimensions[r].height = GAP
            area(r + 1, 1, r + 1, ng, "ที่ไม่ตรง: " + flags, Font(name=F, size=12),
                 Alignment(horizontal="left", vertical="center", wrap_text=True), sides=NONE)
            ws.row_dimensions[r + 1].height = flags_h
            r += 2
        return r                                          # the next free row

    # lay it out: page 1 = customers + the box; then the rest + the totals
    room = _room()
    heights = [sp["h"] for sp in specs]
    totals_h = 2 * ROW_MIN
    k = first_page(heights, totals_h, box_h, room)
    r = 4
    for sp in specs[:k]:
        write_customer(r, sp)
        r += 1
    if k == len(specs):                                   # everything on page 1
        r = write_totals(r)
        r = write_box(r)
    else:
        r = write_box(r)
        ws.row_breaks.append(Break(id=r - 1))             # Excel breaks AFTER the row given
        rest = specs[k:]
        starts = set(page_breaks([sp["h"] for sp in rest], totals_h, room))
        for i, sp in enumerate(rest):
            if i in starts:
                ws.row_breaks.append(Break(id=r - 1))
            write_customer(r, sp)
            r += 1
        if len(rest) in starts:
            ws.row_breaks.append(Break(id=r - 1))
        r = write_totals(r)
    last = r - 1

    # print: A4 portrait, one page wide, thin margins, no page number
    ws.print_title_rows = "1:3"
    ws.print_area = f"A1:{get_column_letter(ng)}{last}"
    ws.page_setup.paperSize = ws.PAPERSIZE_A4
    ws.page_setup.orientation = "portrait"
    # one page wide: Excel picks the scale itself (_room plans the pages for A4 at that scale)
    ws.page_setup.fitToWidth, ws.page_setup.fitToHeight = 1, 0
    ws.sheet_properties.pageSetUpPr.fitToPage = True
    ws.print_options.horizontalCentered = True
    ws.page_margins.left = ws.page_margins.right = MARGIN_LR
    ws.page_margins.top = ws.page_margins.bottom = MARGIN_TB
    ws.page_margins.header = ws.page_margins.footer = 0
    ws.freeze_panes = "A4"
    ws.sheet_view.zoomScale = 90


def _title(s: dict, taken: set) -> str:
    base = re.sub(r"[\[\]:*?/\\]", "-", f"รถ {s['truck_no']}")[:28]
    t, n = base, 2
    while t in taken:
        t, n = f"{base} ({n})", n + 1
    taken.add(t)
    return t


def to_xlsx_many(sheets: list[dict]) -> bytes:
    """Several routes in one file: one tab per route, each printing on its own pages."""
    from openpyxl import Workbook
    wb = Workbook()
    wb.remove(wb.active)
    taken: set = set()
    for s in sheets:
        _write(wb.create_sheet(_title(s, taken)), s)
    if not sheets:
        wb.create_sheet("ว่าง")
    out = BytesIO()
    wb.save(out)
    return out.getvalue()


def to_xlsx(s: dict) -> bytes:
    return to_xlsx_many([s])
