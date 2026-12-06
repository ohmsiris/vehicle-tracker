"""
ใบเบิกอะไหล่ประจำสัปดาห์ as an Excel file (owner, 6 Dec 2026: "formatting is bad if it's not printed from excel"). The same paper as the stock page's
print view (static/buy.js renderStockSheet): A4 portrait, exactly two pages, two columns of rows a page, every stocked part in the stock page's
order. A part: รหัส · รายการ · มี · six tick boxes (1 tick = 1 piece taken) · "เกิน 6". A consumable: "เหลือ ____ unit". Page 2 ends with the
"ของที่ไม่มีในรายการ" table and the signatures.

The page sends the items already in its order (the keying screen goes by the same order, so the paper and the screen agree); this module
only lays them out. With burmese=True every printed instruction, heading and category also carries its Burmese line (MY below) -- the
mechanics are Burmese. Pure: to_xlsx(items, printed, burmese) -> bytes.
"""
from __future__ import annotations

import math
from io import BytesIO

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.pagebreak import Break

TH = "Sarabun"                 # the office PC has Sarabun (not TH Sarabun New, whose letters are much smaller at the same size)
MYF = "Myanmar Text"           # Windows' Burmese font: Sarabun has no Burmese letters
BOXES = 6
MAX_ITEMS = 400

# The Burmese lines (proposed 6 Dec 2026 -- to be checked by a Burmese reader before they go on the paper).
MY = {
    "title": "အပတ်စဉ် အပိုပစ္စည်း ထုတ်ယူမှုစာရွက်",
    "meta": "ရက်စွဲ ____ မှ ____ ထိ   ·   စက်ပြင်ဆရာ   ·   ဌာနခွဲ",
    "how": ("၁ ခုယူရင် ၁ ကွက် အမှန်ခြစ်ပါ · ၆ ခုထက်ပိုရင် “၆ ထက်ပို” အကွက်မှာ အရေအတွက်ရေးပါ · ကုန်ပစ္စည်း (ဂဟေချောင်း၊ ဖြတ်ချပ် စသည်) - "
            "အပတ်ကုန်တိုင်း စင်ပေါ်မှာကျန်တာကို “ကျန်” မှာရေးပါ · စာရင်းမှာမပါတဲ့ပစ္စည်းကို စာမျက်နှာ ၂ အောက်ဆုံးမှာရေးပါ · ရက်စွဲ ရေးစရာမလို"),
    "code": "ကုဒ်", "name": "ပစ္စည်း", "have": "ရှိ", "ticks": "၁ ကွက် = ၁ ခု", "more": "၆ ထက်ပို", "left": "ကျန်",
    "extra": "စာရင်းမှာမပါတဲ့ပစ္စည်း (အမည် / မော်ဒယ်)", "qty": "အရေအတွက်", "used": "ဘယ်စက်မှာသုံးလဲ", "sign": "စက်ပြင်ဆရာ လက်မှတ်",
    "cont": "ဆက်ရန်",
}
MY_CATS = {
    "ไฟฟ้า": "လျှပ်စစ်", "ลูกปืน": "ဘယ်ရင်", "สายพาน": "ဘဲလ်ကြိုး", "เชื่อม-ตัด": "ဂဟေ - ဖြတ်", "น็อต-สกรู": "မူလီ - ဝက်အူ", "โซ่": "ချိန်းကြိုး",
    "ปั๊ม-ซีล": "ပန့် - ဆီးလ်", "ใบเลื่อย": "လွှသွား", "น้ำยา-กาว": "ဆေးရည် - ကော်", "ท่อ-ประปา": "ပိုက် - ရေပိုက်", "น้ำมัน-จาระบี": "ဆီ - ဂရိစ်",
    "ยอย-คัปปลิ้ง": "ကပ်ပလင်", "วัสดุสิ้นเปลือง": "ကုန်ပစ္စည်း", "รอก-สลิง": "ကရိန်း - ဝါယာကြိုး",
}

# one column block: รหัส · รายการ · มี · 6 ticks · เกิน 6 ; a narrow gap ; the second block
BLOCK = ["code", "name", "have"] + [f"t{k}" for k in range(BOXES)] + ["more"]
WIDTHS = {"code": 5.6, "name": 30.0, "have": 3.6, "more": 4.6, **{f"t{k}": 2.55 for k in range(BOXES)}}
GAP = 1.4
NCOL = 2 * len(BLOCK) + 1
MARGIN_IN = 0.25
# the page is A4, but a printer (or Excel's PDF) set to US Letter still gets two pages: A4's width (the narrower) and Letter's height (the shorter)
PRINT_W_MM, PRINT_H_PT = 210 - 2 * 25.4 * MARGIN_IN, (279.4 - 2 * 25.4 * MARGIN_IN) / 25.4 * 72
ROW_MAX, ROW_MIN = 17.0, 15.0     # a 12pt Sarabun name needs about 15pt of row (its tone marks and lower vowels); below that, refuse


def scale() -> int:
    """About the print scale (%) Excel will pick to fit the columns across the page, for working out how many rows a page holds. The file itself
    asks Excel for one page wide (it measures with the printer, a few % off any estimate) and keeps our page break (fit to 1 wide, any tall).
    Excel makes a column w characters wide about 5.4 points wide (asked of Excel itself for this sheet, 6 Dec 2026: 30 -> 162pt, 2.55 -> 13.8pt);
    5.45 is used, to spare."""
    widths = [WIDTHS[k] for k in BLOCK] * 2 + [GAP]
    pt = sum(widths) * 5.45
    return min(100, math.floor(PRINT_W_MM / 25.4 * 72 / pt * 100))


def page_pt() -> float:
    """The height of a page in the sheet's own points (before the print scale), less 2% to spare."""
    return PRINT_H_PT * 100 / scale() * 0.98


def _col(block: int, key: str) -> int:
    return 1 + block * (len(BLOCK) + 1) + BLOCK.index(key)


def _text(v, n: int) -> str:
    """Trimmed, cut to n, without the control characters an Excel cell cannot hold (text pasted from a bill can carry them)."""
    return ILLEGAL_CHARACTERS_RE.sub("", str(v if v is not None else "")).strip()[:n]


def clean(items) -> list[dict]:
    """The items the page sent, cut to what the paper prints. Raises ValueError (Thai) when there is nothing usable."""
    if not isinstance(items, list) or not items:
        raise ValueError("ไม่มีรายการให้พิมพ์")
    if len(items) > MAX_ITEMS:
        raise ValueError(f"รายการเยอะเกินไป ({len(items)})")
    out = []
    for i in items:
        if not isinstance(i, dict) or not _text(i.get("name"), 120):
            continue
        out.append({"code": _text(i.get("code"), 12), "name": _text(i.get("name"), 120), "have": _text(i.get("have"), 12),
                    "unit": _text(i.get("unit"), 20), "left": bool(i.get("left")), "category": _text(i.get("category"), 40) or "ไม่มีหมวด"})
    if not out:
        raise ValueError("ไม่มีรายการให้พิมพ์")
    return out


def entries(items: list[dict]) -> list[dict]:
    """The rows in order: a category band before the first item of each category, then its items."""
    out, cat = [], None
    for i in items:
        if i["category"] != cat:
            cat = i["category"]
            out.append({"band": cat})
        out.append({"item": i})
    return out


def columns(rows: list[dict], caps: list[int]) -> list[list[dict]] | None:
    """Pour the rows into columns of caps[k] rows each, or None when they do not fit. A band never stands alone at a column's foot; a category
    that runs on into the next column is named again there ("(ต่อ)")."""
    cols: list[list[dict]] = [[] for _ in caps]
    c, used, band = 0, 0, None
    for e in rows:
        if "band" in e:
            band = e["band"]
        need = 2 if "band" in e else 1
        if used + need > caps[c]:
            c += 1
            if c >= len(caps):
                return None
            used = 0
            if "band" not in e:
                cols[c].append({"band": band, "cont": True})
                used = 1
        cols[c].append(e)
        used += 1
    return cols


def plan(rows: list[dict], head1_pt: float, head2_pt: float, foot2_pt: float) -> tuple[list[list[dict]], float]:
    """The largest row height (pt) at which the rows fit two pages of two columns, and the four columns."""
    h, page = ROW_MAX, page_pt()
    while h >= ROW_MIN:
        caps = [math.floor((page - head1_pt) / h)] * 2 + [math.floor((page - head2_pt - foot2_pt) / h)] * 2
        cols = columns(rows, caps)
        if cols is not None:
            return cols, h
        h = round(h - 0.25, 2)
    raise ValueError(f"รายการเยอะเกินกว่าจะลงกระดาษ 2 หน้า ({sum(1 for r in rows if 'item' in r)} รายการ)")


def to_xlsx(items, printed: str = "", burmese: bool = False) -> bytes:
    items = clean(items)
    thin, hair = Side(style="thin", color="000000"), Side(style="thin", color="A6A6A6")
    box = Border(left=thin, right=thin, top=thin, bottom=thin)
    under = Border(bottom=hair)
    grey = PatternFill("solid", fgColor="E6E6E6")
    center = Alignment(horizontal="center", vertical="center")
    left = Alignment(horizontal="left", vertical="center", shrink_to_fit=True)
    wrap = Alignment(horizontal="left", vertical="center", wrap_text=True)
    f = lambda size=12, bold=False, color="000000": Font(name=TH, size=size, bold=bold, color=color)
    fm = lambda size=9, bold=False: Font(name=MYF, size=size, bold=bold, color="404040")

    wb = Workbook()
    ws = wb.active
    ws.title = "ใบเบิกอะไหล่"
    for b in (0, 1):
        for key in BLOCK:
            ws.column_dimensions[get_column_letter(_col(b, key))].width = WIDTHS[key]
    ws.column_dimensions[get_column_letter(len(BLOCK) + 1)].width = GAP
    last = get_column_letter(NCOL)

    r = 1

    def line(text, font, height, align=wrap):
        nonlocal r
        ws.merge_cells(f"A{r}:{last}{r}")
        ws.cell(row=r, column=1, value=text).font = font
        ws.cell(row=r, column=1).alignment = align
        ws.row_dimensions[r].height = height
        r += 1
        return height

    blank = "_" * 14
    meta1 = f"สัปดาห์ที่ {blank} ถึง {blank}     ช่าง {'_' * 22}     สาขา {'_' * 12}     หน้า 1/2"
    how = ("ติ๊ก 1 ช่อง = 1 ชิ้นที่หยิบ · เกิน 6 ชิ้น เขียนจำนวนในช่อง “เกิน 6” · ของสิ้นเปลือง: เขียนที่เหลือบนชั้นในช่อง “เหลือ” ทุกสิ้นสัปดาห์ · "
           "ของที่ไม่มีในรายการ เขียนท้ายหน้า 2 · ไม่ต้องเขียนวัน")

    def colheads(height_th, height_my):
        nonlocal r
        for b in (0, 1):
            for key, th, my in (("code", "รหัส", MY["code"]), ("name", "รายการ", MY["name"]), ("have", "มี", MY["have"]), ("more", "เกิน 6", MY["more"])):
                c = ws.cell(row=r, column=_col(b, key), value=th)
                c.font = f(9 if key == "more" else 11, True)
                c.alignment = Alignment(horizontal="center", vertical="center", shrink_to_fit=True)
                if burmese:
                    m = ws.cell(row=r + 1, column=_col(b, key), value=my)
                    m.font, m.alignment = fm(7), Alignment(horizontal="center", vertical="center", shrink_to_fit=True)
            t0, t5 = _col(b, "t0"), _col(b, f"t{BOXES - 1}")
            ws.merge_cells(start_row=r, start_column=t0, end_row=r, end_column=t5)
            c = ws.cell(row=r, column=t0, value="1 ช่อง = 1 ชิ้น")
            c.font, c.alignment = f(10, True), center
            if burmese:
                ws.merge_cells(start_row=r + 1, start_column=t0, end_row=r + 1, end_column=t5)
                m = ws.cell(row=r + 1, column=t0, value=MY["ticks"])
                m.font, m.alignment = fm(7), center
            for key in BLOCK:
                ws.cell(row=r + (1 if burmese else 0), column=_col(b, key)).border = Border(bottom=thin)
        ws.row_dimensions[r].height = height_th
        h = height_th
        if burmese:
            ws.row_dimensions[r + 1].height = height_my
            h += height_my
            r += 1
        r += 1
        return h

    # how tall the heads and the foot are, before anything is placed (the row height depends on them)
    head1 = 34 + 24 + 54 + 17 + ((16 + 34 + 12) if burmese else 0)     # Excel spaces Sarabun lines wide (win metrics): rows sized to fit
    head2 = 24 + 17 + (12 if burmese else 0)
    foot2 = 22 + 3 * 20 + 26 + 16 + ((14 + 14) if burmese else 0)
    cols, rh = plan(entries(items), head1, head2, foot2)

    def body(pair):
        nonlocal r
        start = r
        for b, col in enumerate(pair):
            rr = start
            for e in col:
                if "band" in e:
                    a, z = _col(b, "code"), _col(b, "name")
                    ws.merge_cells(start_row=rr, start_column=a, end_row=rr, end_column=z)
                    c = ws.cell(row=rr, column=a, value=f"{e['band']} (ต่อ)" if e.get("cont") else e["band"])
                    c.font, c.alignment = f(11, True), Alignment(horizontal="left", vertical="center")
                    a2, z2 = _col(b, "have"), _col(b, "more")
                    ws.merge_cells(start_row=rr, start_column=a2, end_row=rr, end_column=z2)
                    if burmese:
                        my = MY_CATS.get(e["band"], "")
                        m = ws.cell(row=rr, column=a2, value=f"{my} ({MY['cont']})" if my and e.get("cont") else my)
                        m.font, m.alignment = fm(8, True), Alignment(horizontal="left", vertical="center", shrink_to_fit=True)
                    for key in BLOCK:
                        ws.cell(row=rr, column=_col(b, key)).fill = grey
                else:
                    i = e["item"]
                    for key, val, font, al in (("code", i["code"], f(10, color="404040"), Alignment(horizontal="left", vertical="center")),
                                               ("name", i["name"], f(11), left), ("have", i["have"], f(11), center)):
                        c = ws.cell(row=rr, column=_col(b, key), value=val)
                        c.font, c.alignment, c.border = font, al, under
                    if i["left"]:                                    # a consumable: เหลือ ____ unit
                        ws.merge_cells(start_row=rr, start_column=_col(b, "t0"), end_row=rr, end_column=_col(b, "t1"))
                        c = ws.cell(row=rr, column=_col(b, "t0"), value="เหลือ")
                        c.font, c.alignment = f(11), Alignment(horizontal="right", vertical="center")
                        a, z = _col(b, "t2"), _col(b, "t4")
                        ws.merge_cells(start_row=rr, start_column=a, end_row=rr, end_column=z)
                        for k in range(a, z + 1):
                            ws.cell(row=rr, column=k).border = Border(bottom=thin)
                        a = _col(b, "t5")
                        ws.merge_cells(start_row=rr, start_column=a, end_row=rr, end_column=_col(b, "more"))
                        u = ws.cell(row=rr, column=a, value=i["unit"])
                        u.font, u.alignment = f(11), Alignment(horizontal="left", vertical="center", shrink_to_fit=True)
                    else:
                        for k in range(BOXES):
                            ws.cell(row=rr, column=_col(b, f"t{k}")).border = box
                        ws.cell(row=rr, column=_col(b, "more")).border = box
                rr += 1
        n = max(len(c) for c in pair)
        for k in range(n):
            ws.row_dimensions[start + k].height = rh
        r = start + n

    # ---- page 1
    line("ใบเบิกอะไหล่ประจำสัปดาห์", f(20, True), 34, Alignment(horizontal="center", vertical="center"))
    if burmese:
        line(MY["title"], fm(11, True), 16, Alignment(horizontal="center", vertical="center"))
    line(meta1, f(14), 24, Alignment(horizontal="left", vertical="center"))
    line(how, f(12), 54)
    if burmese:
        line(MY["how"], fm(8), 34)
    colheads(17, 12)
    body(cols[0:2])
    ws.row_breaks.append(Break(id=r - 1))

    # ---- page 2
    line(f"ใบเบิกอะไหล่ประจำสัปดาห์ (ต่อ)     สัปดาห์ที่ {blank} ถึง {blank}     หน้า 2/2", f(14, True), 24, Alignment(horizontal="left", vertical="center"))
    colheads(17, 12)
    body(cols[2:4])

    # the foot: things not on the list, the signatures
    spans = ((1, 13, "ของที่ไม่มีในรายการ (เขียนชื่อ/รุ่น)", "extra"), (14, 16, "จำนวน", "qty"), (17, NCOL, "ใช้กับ", "used"))
    ws.row_dimensions[r].height = 22
    for a, z, th, key in spans:
        ws.merge_cells(start_row=r, start_column=a, end_row=r, end_column=z)
        c = ws.cell(row=r, column=a, value=th)
        c.font, c.alignment = f(12, True), center
        for k in range(a, z + 1):
            ws.cell(row=r, column=k).border = box
            ws.cell(row=r, column=k).fill = grey
    r += 1
    if burmese:
        ws.row_dimensions[r].height = 14
        for a, z, th, key in spans:
            ws.merge_cells(start_row=r, start_column=a, end_row=r, end_column=z)
            c = ws.cell(row=r, column=a, value=MY[key])
            c.font, c.alignment = fm(8), center
            for k in range(a, z + 1):
                ws.cell(row=r, column=k).border = box
        r += 1
    for _ in range(3):
        ws.row_dimensions[r].height = 20
        for a, z, _th, _k in spans:
            ws.merge_cells(start_row=r, start_column=a, end_row=r, end_column=z)
            for k in range(a, z + 1):
                ws.cell(row=r, column=k).border = box
        r += 1
    ws.merge_cells(start_row=r, start_column=1, end_row=r, end_column=11)
    c = ws.cell(row=r, column=1, value=f"ลายเซ็นช่าง {'_' * 26}")
    c.font, c.alignment = f(13), Alignment(horizontal="left", vertical="bottom")
    ws.merge_cells(start_row=r, start_column=12, end_row=r, end_column=NCOL)
    c = ws.cell(row=r, column=12, value=f"คีย์ลงระบบแล้ว ☐   วันที่ {'_' * 10}   ผู้คีย์ {'_' * 12}")
    c.font, c.alignment = f(13), Alignment(horizontal="right", vertical="bottom", shrink_to_fit=True)
    ws.row_dimensions[r].height = 26
    r += 1
    if burmese:
        ws.merge_cells(start_row=r, start_column=1, end_row=r, end_column=11)
        c = ws.cell(row=r, column=1, value=MY["sign"])
        c.font, c.alignment = fm(8), Alignment(horizontal="left", vertical="top")
        ws.row_dimensions[r].height = 14
    stamp = f"พิมพ์ {printed} · “มี” = จำนวนในระบบตอนพิมพ์" if printed else "“มี” = จำนวนในระบบตอนพิมพ์"
    if burmese:
        r += 1
    line(stamp, f(10, color="595959"), 16, Alignment(horizontal="right", vertical="center"))

    # A4 portrait, two pages, everything on them
    ws.print_area = f"A1:{last}{r - 1}"
    ws.page_setup.paperSize, ws.page_setup.orientation = ws.PAPERSIZE_A4, "portrait"
    ws.page_setup.scale = scale()
    ws.page_setup.fitToWidth, ws.page_setup.fitToHeight = 1, 0      # one page wide (Excel measures with the printer); tall: our break, never squeezed
    ws.sheet_properties.pageSetUpPr.fitToPage = True
    ws.page_margins.left = ws.page_margins.right = MARGIN_IN
    ws.page_margins.top = ws.page_margins.bottom = MARGIN_IN
    ws.page_margins.header = ws.page_margins.footer = 0
    ws.print_options.horizontalCentered = True
    ws.sheet_view.showGridLines = False
    ws.sheet_view.view = "pageBreakPreview"
    for row in ws.iter_rows():                                  # a name typed as "=..." is text, never a formula
        for c in row:
            if c.data_type == "f":
                c.data_type = "s"
    out = BytesIO()
    wb.save(out)
    return out.getvalue()
