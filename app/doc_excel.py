"""
เอกสารเป็น Excel -- any paper of app/documents.py (บันทึกข้อความ, หนังสือเตือน, หนังสือออก, ประกาศ) as an .xlsx in the owner's template
("แม่แบบ บันทึกข้อความ (2 สาขา) v2.xlsx", owner 1-2 Dec 2026: "our memos and salary increase, position changing ... should be done with excel").

The look is copied from the template: columns A 5 / B 4 / C-H 14 (A:H is the paper), Angsana New everywhere (the letterhead name 18 bold, its
address and phone 15 bold with a medium rule under the phone row, the title 22 bold underlined and centred, the rest 16), "ที่ ..." left and
"วันที่ ..." right, เรื่อง, เรียน, a 22 pt gap row, the body, then ขอแสดงความนับถือ + three signature rows + (name) / title / company centred
in D:H. A4 portrait, fitted to one page, centred, no gridlines, print area A1:H<last>.

The body is laid out row by row: a paragraph in A:H merged with wrap (12 leading spaces, as the template), a numbered or "-" item with its
mark in B and its text in C:H (a hanging indent), a heading (รายชื่อพนักงาน / เหตุผลประกอบการพิจารณา ...) bold underlined, a blank line an
8 pt gap. Excel never sizes a merged row by itself, so each height is estimated from the text: Thai in Angsana New 16 fits about
LINE_CHARS characters on a full A:H line (tone marks and vowels above / below take no width).

PRINTING RULES learnt the hard way (owner's tests, Nov 2026): Excel's print / PDF dropped Thai tone marks with Sarabun in some cells, and a Thai
word in a narrow cell lost its last mark when the next cell had text -- so Angsana New only, and every text cell is merged wide enough for
its words (nothing is left to overflow into a neighbour).

Pure: to_xlsx(card, signature_png) takes the card of documents.get_document (an issued paper's frozen snapshot, a draft's live one).
"""
import io
import math
import re
import unicodedata
from datetime import date
from typing import Optional

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, Side

FONT = "Angsana New"
WIDTHS = {"A": 5, "B": 4, "C": 14, "D": 14, "E": 14, "F": 14, "G": 14, "H": 14}
# How many characters (marks above / below not counted) Excel puts on one wrapped line of Angsana New 16. Measured, not guessed: Excel's own
# AutoFit of 269 Thai paragraphs and list items at these exact widths (the owner's 3 memos, the approved examples and random mixes of their
# phrases, 2 Dec 2026) never fitted fewer than 84.1 on A:H, 74.5 on C:H and 61.3 on D:H -- Excel breaks Thai inside a word, so the count is
# what matters, but a line holds less than its width when it breaks early. The values below keep a margin under those: a row too tall only
# leaves a little white space, a row too short cuts the paragraph's last line off the printed paper (the first guess, 110, did).
LINE_CHARS = 82                        # a full A:H line (a paragraph)
LIST_CHARS = 72                        # C:H (a numbered / "-" item, a long เรื่อง after its label)
VALUE_CHARS = 59                       # D:H (a warning's ความผิด / การลงโทษ, a letter's สิ่งที่ส่งมาด้วย)
BOLD_SHARE = 0.9                       # bold Angsana is wider: a bold wrapped line holds about 90 per cent of the characters
LINE_PT = 23.4                         # one wrapped line, as Excel's AutoFit sizes it (2 lines 46.8, 3 lines 70.2)
INDENT = " " * 12                      # a paragraph's first-line indent, as the template
HEADINGS = ("รายชื่อพนักงาน", "เหตุผลประกอบการพิจารณา", "รายละเอียด", "เหตุผล", "หมายเหตุ", "เงื่อนไข", "ข้อเท็จจริง")
ITEM_RE = re.compile(r"^\s*(\d{1,2}[.)]|[-•])\s+(.*)$")
THAI_MONTHS = ["มกราคม", "กุมภาพันธ์", "มีนาคม", "เมษายน", "พฤษภาคม", "มิถุนายน", "กรกฎาคม", "สิงหาคม", "กันยายน", "ตุลาคม", "พฤศจิกายน", "ธันวาคม"]
COMPANY = "บริษัท สระบุรีวารีเทพ จำกัด"
ANNOUNCE_END = "จึงประกาศมาเพื่อทราบโดยทั่วกัน"
DOTS = "." * 60


# ------------------------------------------------------------------ pure helpers
def text_units(text: str) -> int:
    """How wide a line is, in characters that take room: Thai marks above / below a letter (tone marks, ิ ี ุ ู ั ็ ์ ...) take none."""
    return sum(1 for ch in str(text or "") if unicodedata.category(ch) not in ("Mn", "Me", "Cf"))


def line_count(text: str, per_line: int) -> int:
    return max(1, math.ceil(text_units(text) / per_line))


def row_height(text: str, per_line: int, single: float = 21.0) -> float:
    n = line_count(text, per_line)
    return single if n == 1 else round(n * LINE_PT, 1)


def thai_long(iso) -> str:
    try:
        d = date.fromisoformat(str(iso)[:10])
    except ValueError:
        return str(iso or "")
    return f"{d.day} {THAI_MONTHS[d.month - 1]} {d.year + 543}"


def money(n) -> str:
    """5500 -> 5,500 ; 1500.5 -> 1,500.5 (as the loans page prints it)."""
    s = f"{float(n or 0):,.2f}"
    return s.rstrip("0").rstrip(".") if "." in s else s


def fill(text: str, snap: dict) -> str:
    """{ชื่อ} {รหัส} {ตำแหน่ง} {สาขา} {ยอดเงิน} {เริ่มหัก} in a memo's words (the same as the printed paper, static/documents.js dcFill)."""
    e, loan = snap.get("employee") or {}, snap.get("loan")
    first = ""
    if loan and loan.get("first_month"):
        first = thai_long(f"{loan['first_month']}-01").split(" ", 1)[1]
    pairs = {"{ชื่อ}": e.get("display_name") or "", "{รหัส}": e.get("code") or "", "{ตำแหน่ง}": e.get("position") or "", "{สาขา}": e.get("branch") or "",
             "{ยอดเงิน}": money(loan["amount"]) if loan else "…", "{เริ่มหัก}": first or "…"}
    if not e:                              # a letter / announcement: nothing to put in
        pairs = {k: v for k, v in pairs.items() if k in ("{ยอดเงิน}", "{เริ่มหัก}")}
    for k, v in pairs.items():
        text = (text or "").replace(k, v)
    return text or ""


def _clean_line(s: str) -> str:
    return re.sub(r"\*\*(.+?)\*\*", r"\1", s).strip()


def body_rows(body: str) -> list[tuple]:
    """The body, one entry per row: ("gap",), ("heading", text), ("para", text), ("item", mark, text), ("table",). Pure.
    A blank line is a gap (several = one); "{ตารางหัก}" on its own line is the loan table; a short line with no space followed by a list,
    or one of HEADINGS, is a heading."""
    lines = [_clean_line(x) for x in str(body or "").replace("\r", "").split("\n")]
    out: list[tuple] = []
    for i, ln in enumerate(lines):
        if not ln:
            if out and out[-1] != ("gap",):
                out.append(("gap",))
            continue
        if "{ตารางหัก}" in ln:
            before, after = (x.strip() for x in ln.split("{ตารางหัก}", 1))
            if before:
                out.append(("para", before))
            out.append(("table",))
            if after:
                out.append(("para", after))
            continue
        m = ITEM_RE.match(ln)
        if m:
            out.append(("item", m.group(1), m.group(2).strip()))
            continue
        nxt = next((x for x in lines[i + 1:] if x), "")
        bare = ln.rstrip(":").strip()
        if bare in HEADINGS or (text_units(bare) <= 40 and " " not in bare and ITEM_RE.match(nxt) and not bare.startswith(("จึง", "ทั้งนี้"))
                                and not bare.endswith("ดังนี้")):
            out.append(("heading", bare))
            continue
        out.append(("para", ln))
    while out and out[-1] == ("gap",):
        out.pop()
    while out and out[0] == ("gap",):
        out.pop(0)
    return out


def _safe_name(s: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r'[\\/:*?"<>|\r\n\t]', "-", s)).strip(" .-")


def file_name(card: dict) -> str:
    """บันทึกข้อความ SB001-2569 นายธนวัฒน์ บุตรดี.xlsx -- a draft says ร่าง (in the file name only, never on the paper)."""
    number = card.get("number") or ""
    if card.get("doc_type") == "announcement" and number:
        number = f"ที่ {number}"
    who = card.get("employee") or ""
    if card.get("doc_type") == "announcement":
        who = card.get("subject") or ""
    parts = [card.get("type_label") or "เอกสาร", number if card.get("status") != "draft" and number else "ร่าง", who[:60]]
    return _safe_name(" ".join(p for p in parts if p))[:120] + ".xlsx"


# ------------------------------------------------------------------ the sheet
class _Paper:
    def __init__(self, ws):
        self.ws = ws
        self.r = 0

    def font(self, size=16, bold=False, underline=False) -> Font:
        return Font(name=FONT, size=size, bold=bold, underline="single" if underline else None)

    def put(self, first: str, last: str, text, *, row: Optional[int] = None, size=16, bold=False, underline=False, h="left", wrap=False):
        r = row or self.r
        if first != last:
            self.ws.merge_cells(f"{first}{r}:{last}{r}")
        c = self.ws[f"{first}{r}"]
        c.value = text
        if isinstance(text, str) and text.startswith("="):     # openpyxl would store "=..." as a formula: Excel then drops the line
            c.data_type = "s"
        c.font = self.font(size, bold, underline)
        c.alignment = Alignment(horizontal=h, vertical="top", wrap_text=wrap)
        return c

    def row(self, height: float) -> int:
        self.r += 1
        self.ws.row_dimensions[self.r].height = height
        return self.r

    def gap(self, height: float = 8.0) -> None:
        self.row(height)

    def line(self, text: str, *, first="A", last="H", per_line: Optional[int] = None, h="left", bold=False, underline=False, size=16, single=21.0) -> int:
        """One text row in a merged span wide enough for it, wrapped, its height estimated (per_line: LINE_CHARS, read when called)."""
        per_line = per_line or LINE_CHARS
        if bold:
            per_line = int(per_line * BOLD_SHARE)
        r = self.row(row_height(text, per_line, single) if h == "left" else single)
        self.put(first, last, text, size=size, bold=bold, underline=underline, h=h, wrap=h == "left")
        return r


def _letterhead(p: _Paper, head: dict) -> None:
    p.row(26.1)
    p.put("A", "H", head.get("name") or "", size=18, bold=True)
    p.row(21.0)
    p.put("A", "H", head.get("address") or "", size=15, bold=True)
    r = p.row(21.0)
    p.put("A", "H", head.get("phone") or "", size=15, bold=True)
    rule = Side(style="medium")
    for col in WIDTHS:
        p.ws[f"{col}{r}"].border = Border(bottom=rule)
    p.gap(10.0)


def _labelled(p: _Paper, label: str, text: str, *, gap: str = "     ") -> None:
    """เรื่อง / เรียน as the template writes them ("เรื่อง     ...", one cell A:H); a line too long for one row is laid out with the label in
    A:B and the text wrapped in C:H, so its second line starts under the text and not under the label."""
    if line_count(f"{label}{gap}{text}", LINE_CHARS) == 1:
        p.line(f"{label}{gap}{text}")
        return
    p.row(row_height(text, LIST_CHARS))
    p.put("A", "B", label)
    p.put("C", "H", text, wrap=True)


def _attachments(p: _Paper, text: str) -> None:
    """สิ่งที่ส่งมาด้วย: one item stays on the template's one line; several (or a long one) get one row each, the label in A:C and every
    item's text in D:H under the first."""
    items = [x.strip() for x in str(text or "").splitlines() if x.strip()]
    if not items:
        return
    label = "สิ่งที่ส่งมาด้วย"
    if len(items) == 1 and line_count(f"{label}     {items[0]}", LINE_CHARS) == 1:
        p.line(f"{label}     {items[0]}")
        return
    for i, item in enumerate(items):
        p.row(row_height(item, VALUE_CHARS))
        if i == 0:
            p.put("A", "C", label)
        p.put("D", "H", item, wrap=True)


def _meta_row(p: _Paper, left: str, right: str) -> None:
    p.row(21.0)
    p.put("A", "D", left)
    p.put("E", "H", right, h="right")


def _body(p: _Paper, body: str, snap: dict) -> None:
    table_done = False
    for item in body_rows(body):
        kind = item[0]
        if kind == "gap":
            p.gap()
        elif kind == "heading":
            p.line(item[1], bold=True, underline=True)
        elif kind == "para":
            p.line(INDENT + item[1])
        elif kind == "item":
            r = p.row(row_height(item[2], LIST_CHARS, 23.0))
            p.put("B", "B", item[1], h="left")
            p.put("C", "H", item[2], wrap=True)
        elif kind == "table":
            table_done = True
            _loan_table(p, snap.get("loan"))
    if not table_done and snap.get("loan") and "{ตารางหัก}" not in (body or ""):
        _loan_table(p, snap.get("loan"))


def _loan_table(p: _Paper, loan: Optional[dict]) -> None:
    if not loan or not loan.get("schedule"):
        return
    thin = Side(style="thin")
    box = Border(left=thin, right=thin, top=thin, bottom=thin)
    spans = (("C", "D"), ("E", "F"), ("G", "H"))

    def table_row(values, bold=False):
        r = p.row(21.0)
        for (a, z), v, h in zip(spans, values, ("center", "right", "right")):
            p.put(a, z, v, bold=bold, h=h)
            for col in "CDEFGH"[("CDEFGH".index(a)):("CDEFGH".index(z) + 1)]:
                p.ws[f"{col}{r}"].border = box

    p.gap(6.0)
    table_row(("เดือนที่หัก", "ยอดหัก (บาท)", "คงเหลือ"), bold=True)
    left = float(loan.get("amount") or 0)
    for s in loan["schedule"]:
        left = round(left - float(s["amount"]), 2)
        y, m = int(s["month"][:4]), int(s["month"][5:7])
        table_row((f"{THAI_MONTHS[m - 1]} {y + 543}", money(s["amount"]), money(max(left, 0))))
    p.gap(6.0)


def _sign_off(p: _Paper, snap: dict, lead: str) -> list[int]:
    """ขอแสดงความนับถือ (or ประกาศ ณ วันที่ ...), three rows to sign in, (name), title, company -- centred in D:H. Returns the signing rows."""
    signer = snap.get("signer") or {}
    p.gap(21.0)
    p.gap(14.0)
    p.line(lead, first="D", h="center")
    rows = [p.row(21.0) for _ in range(3)]
    p.line(f"({signer.get('name') or ''})", first="D", h="center")
    p.line(signer.get("title") or "", first="D", h="center")
    p.line(snap.get("company") or COMPANY, first="D", h="center")
    return rows


def _sign_line(p: _Paper, lines: list[str], name: str, title: str, *, first="D", last="H", blank=2) -> list[int]:
    for t in lines:
        p.line(t, first=first, last=last, h="center")
    rows = [p.row(21.0) for _ in range(blank)]
    p.line(f"ลงชื่อ {DOTS[:40]}", first=first, last=last, h="center")
    p.line(f"({name})" if name else f"({' ' * 40})", first=first, last=last, h="center")
    p.line(title, first=first, last=last, h="center")
    return rows


def _image(ws, png: bytes, rows: list[int], *, first_col: int = 3, span_cols: int = 5) -> None:
    """The owner's signature PNG over the signing rows, centred across D:H (first_col 3 = D, 0-based), never taller than those rows."""
    from openpyxl.drawing.image import Image as XLImage
    from openpyxl.drawing.spreadsheet_drawing import AnchorMarker, OneCellAnchor
    from openpyxl.drawing.xdr import XDRPositiveSize2D
    from openpyxl.utils.units import pixels_to_EMU

    if not rows or not png.startswith(b"\x89PNG"):
        return
    w0 = int.from_bytes(png[16:20], "big") or 1
    h0 = int.from_bytes(png[20:24], "big") or 1
    room_h = sum(ws.row_dimensions[r].height or 21.0 for r in rows) * 96 / 72 - 6
    room_w = sum(WIDTHS[c] * 7 + 5 for c in "ABCDEFGH"[first_col:first_col + span_cols])
    scale = min(room_h / h0, 260 / w0, 1.5)
    w, h = max(1, int(w0 * scale)), max(1, int(h0 * scale))
    img = XLImage(io.BytesIO(png))
    img.width, img.height = w, h
    # Excel keeps an offset inside its own column: walk to the column where the centred picture starts
    col, x = first_col, max(0, (room_w - w) // 2)
    while col < len(WIDTHS) - 1 and x >= WIDTHS["ABCDEFGH"[col]] * 7 + 5:
        x -= WIDTHS["ABCDEFGH"[col]] * 7 + 5
        col += 1
    marker = AnchorMarker(col=col, colOff=pixels_to_EMU(x), row=rows[0] - 1, rowOff=pixels_to_EMU(3))
    img.anchor = OneCellAnchor(_from=marker, ext=XDRPositiveSize2D(pixels_to_EMU(w), pixels_to_EMU(h)))
    ws.add_image(img)


def _page(ws, last_row: int) -> None:
    ws.sheet_view.showGridLines = False
    ws.page_setup.paperSize = ws.PAPERSIZE_A4
    ws.page_setup.orientation = "portrait"
    ws.sheet_properties.pageSetUpPr.fitToPage = True
    ws.page_setup.fitToWidth = 1
    ws.page_setup.fitToHeight = 1
    ws.page_margins.left = ws.page_margins.right = 0.8
    ws.page_margins.top = ws.page_margins.bottom = 0.6
    ws.page_margins.header = ws.page_margins.footer = 0.5
    ws.print_options.horizontalCentered = True
    ws.print_area = f"A1:H{last_row}"


def to_xlsx(card: dict, signature_png: Optional[bytes] = None) -> bytes:
    """The paper as an .xlsx. signature_png: the owner's signature, put in only when the paper says ใส่ลายเซ็น (with_signature)."""
    snap = card.get("render") or {}
    kind = card.get("doc_type")
    co = card.get("content") or {}
    wb = Workbook()
    ws = wb.active
    ws.title = (card.get("type_label") or "เอกสาร")[:31]
    for col, w in WIDTHS.items():
        ws.column_dimensions[col].width = w
    p = _Paper(ws)
    _letterhead(p, snap.get("letterhead") or {})
    number = card.get("number") or ""
    when = thai_long(card.get("doc_date"))
    year = when[-4:] if when[-4:].isdigit() else ""
    emp = snap.get("employee") or {}
    sign_rows: list[int] = []

    if kind == "memo":
        p.line("บันทึกข้อความ", h="center", size=22, bold=True, underline=True, single=31.9)
        prefix = "KK" if card.get("branch") == "แก่งคอย" else "SB"
        _meta_row(p, f"ที่  {number or f'{prefix}......../{year}'}", f"วันที่  {when}")
        p.gap()
        _labelled(p, "เรื่อง", fill(card.get("subject") or "", snap))
        _labelled(p, "เรียน", co.get("to") or "")
        p.gap(22.0)
        _body(p, fill(co.get("body") or "", snap), snap)
        sign_rows = _sign_off(p, snap, "ขอแสดงความนับถือ")
        if co.get("show_ack"):
            p.gap(21.0)
            _sign_line(p, ["ข้าพเจ้ารับทราบและยินยอมให้หักเงินตามรายการข้างต้น"], emp.get("display_name") or "", "พนักงาน")
    elif kind == "letter":
        p.gap()
        _meta_row(p, f"ที่  {number or f'สบ. ......../{year}'}", f"วันที่  {when}")
        p.gap()
        _labelled(p, "เรื่อง", card.get("subject") or "")
        _labelled(p, "เรียน", co.get("to") or "")
        _attachments(p, co.get("attachments") or "")
        p.gap(22.0)
        _body(p, co.get("body") or "", snap)
        sign_rows = _sign_off(p, snap, "ขอแสดงความนับถือ")
    elif kind == "announcement":
        p.line(f"ประกาศ {snap.get('company') or COMPANY}", h="center", size=22, bold=True, single=31.9)
        p.line(f"ที่  {number or f'......../{year}'}", h="center")
        r = p.row(row_height(f"เรื่อง  {card.get('subject') or ''}", int(LINE_CHARS * BOLD_SHARE)))
        p.put("A", "H", f"เรื่อง  {card.get('subject') or ''}", bold=True, h="center", wrap=True)
        r = p.row(8.0)
        for col in "DEF":                                     # a short rule under เรื่อง, about the middle of the paper
            ws[f"{col}{r}"].border = Border(bottom=Side(style="thin"))
        p.gap(22.0)
        body = co.get("body") or ""
        _body(p, body, snap)
        if ANNOUNCE_END not in body:
            p.gap()
            p.line(INDENT + ANNOUNCE_END)
        sign_rows = _sign_off(p, snap, f"ประกาศ ณ วันที่ {when}")
    else:                                                       # warning
        level = card.get("warning_level")
        p.line("บันทึกการตักเตือนด้วยวาจา" if level == 0 else "หนังสือเตือน", h="center", size=22, bold=True, single=31.9)
        if level:
            p.line("(เตือนครั้งสุดท้าย)" if level == 3 else f"(เตือนเป็นลายลักษณ์อักษร ครั้งที่ {level})", h="center")
        d = None
        try:
            d = date.fromisoformat(str(card.get("doc_date"))[:10])
        except ValueError:
            pass
        _meta_row(p, f"ที่  {number}" if number else "", f"วันที่ {d.day} เดือน {THAI_MONTHS[d.month - 1]} พ.ศ. {d.year + 543}" if d else "วันที่ ......")
        p.gap()
        _labelled(p, "เรื่อง", card.get("subject") or "")
        p.line(f"เรียน     {emp.get('display_name') or ''}")
        p.line(f"{' ' * 14}รหัสพนักงาน {emp.get('code') or ''}     ตำแหน่ง {emp.get('position') or ''}")
        p.gap(22.0)
        for label, value in (("วันที่กระทำผิด", co.get("offence_date")), ("ความผิด", co.get("offence")), ("การลงโทษ", co.get("punishment"))):
            text = " / ".join(x.strip() for x in str(value or "").splitlines() if x.strip())
            p.row(row_height(text, VALUE_CHARS))
            p.put("A", "C", label)
            p.put("D", "H", text, wrap=True)
        p.gap()
        p.line(INDENT + "จึงแจ้งมาเพื่อทราบ")
        p.gap(21.0)
        signer = snap.get("signer") or {}
        sign_rows = _sign_line(p, ["ในนามบริษัท สระบุรีวารีเทพ จำกัด"], signer.get("name") or "", signer.get("title") or "")
        p.gap(21.0)
        _sign_line(p, ["รับทราบความผิดและการลงโทษ", "โดยยอมรับว่ากระทำผิดจริง"], emp.get("display_name") or "", "พนักงาน")
        if co.get("show_witnesses"):
            p.gap(21.0)
            r = p.row(21.0)
            ws[f"A{r}"].border = Border(top=Side(style="thin"))
            p.put("A", "H", "กรณีพนักงานไม่ลงชื่อรับทราบ")
            for col in WIDTHS:
                ws[f"{col}{r}"].border = Border(top=Side(style="thin"))
            p.gap(21.0)
            p.gap(21.0)
            r = p.row(21.0)
            p.put("A", "D", f"ลงชื่อ {DOTS[:34]}", h="center")
            p.put("E", "H", f"ลงชื่อ {DOTS[:34]}", h="center")
            r = p.row(21.0)
            p.put("A", "D", f"({' ' * 36})", h="center")
            p.put("E", "H", f"({' ' * 36})", h="center")
            r = p.row(21.0)
            p.put("A", "D", "พยาน", h="center")
            p.put("E", "H", "พยาน", h="center")

    if signature_png and card.get("with_signature"):
        _image(ws, signature_png, sign_rows)
    _page(ws, p.r)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()
