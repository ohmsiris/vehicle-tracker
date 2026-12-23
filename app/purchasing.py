"""
Buying for the factory: purchase bills from suppliers, read like the repair bills (app/purchase_extraction.py), and
what every thing bought really cost -- so later we know where to buy it cheapest (the price page), and one day print
purchase orders from here.

* A bill has a supplier (a shop of kind "supplier", kept on the settings page with the words that find it on a bill),
  a date, a number, a VAT mode and a total. Its lines keep the text as written, plus which stock item it is.
* **unit_cost** = what one unit really cost: the bill's total (VAT, a bill discount) is spread over the lines in
  proportion to their amounts, then divided by the quantity. **unit_cost_ex_vat** takes the 7 % back out when the
  bill had VAT. Prices are compared on these, never on the printed unit price.
* A line is matched to a stock item by the item's words (the same longest-word rule as the shops, app/shops.py).
  A line linked by hand teaches the item its text, so the same line on the next bill is found by itself.
* Saving can also put the lines into the stock (app/stock.py) -- off by default while the room is being renovated.

Everything that decides whether a bill is acceptable is a pure function (clean_bill, line_costs, price_stats) and
unit-tested; the database calls are thin. Until schema_v16.sql has been run everything says what is missing.
"""
import hashlib
import logging
import re
import time
import uuid
from datetime import date, timedelta
from typing import Optional

from app import ledger, shops, supabase
from app.files import UnsupportedFile, prepare_file

logger = logging.getLogger("vehicle_tracker.purchasing")

VAT_RATE = 0.07
VAT_MODES = ("included", "excluded", "none")
BRANCHES = ["สระบุรี", "แก่งคอย"]
MAX_LINES = 200
MAX_MONEY = 10_000_000
MAX_QTY = 1_000_000
BUDDHIST_YEAR_FLOOR = 2400
EXTENSIONS = {"image/jpeg": "jpg", "image/png": "png", "image/webp": "webp", "application/pdf": "pdf"}
NEEDS_V16 = "ต้องรัน schema_v16.sql ใน Supabase ก่อน จึงจะใช้ระบบซื้อของได้"
NEEDS_V30 = "ต้องรัน schema_v30.sql ใน Supabase ก่อน จึงจะบันทึกบิลซ่อมเครื่อง / บิลอ้างอิงได้"
# What a bill is (schema_v30): bought for the store room; a machine's repair (money counts, a repair entry of that machine is made); a parts list kept only to
# know the parts of a machine model -- no money counts anywhere (not in spending, not in the store, not on a machine).
# Truck tyres with no truck (schema_v111, owner 6 Dec 2026): spare tyres bought, not on any truck yet -- owed to the shop, booked to tyres (6110).
# Truck parts with no truck (schema_v130, owner 21 Dec 2026): a parts shop's invoice (หจก. ปัญจบวรอะไหล่) names no truck -- the in-house mechanic fits
# the parts. Owed to the shop, booked to truck repairs (6100), never to factory parts and never into the store room.
PURPOSES = {"stock": "ซื้อเข้าสต็อก", "repair": "ซ่อมเครื่องจักร", "reference": "รายการอะไหล่อ้างอิง (ไม่นับเงิน)", "tyres": "ยางสำรอง / ยางรถ (ไม่ระบุคัน)",
            "truck_parts": "อะไหล่รถ (ไม่ระบุคัน)"}
TRUCK_PURPOSES = ("tyres", "truck_parts")      # for the trucks, not the factory: no store-room item, no machine; the shop can be a repair shop
NEEDS_V130 = "ต้องรัน schema_v130.sql ใน Supabase ก่อน จึงจะบันทึกบิลอะไหล่รถได้"
MAX_DISCOUNT_PCT = 100


class InvalidPurchase(ValueError):
    """User-fixable problem; str() is a Thai message safe to show."""


class DuplicateBill(Exception):
    """The bill looks already saved: the same file, or the same supplier with the same bill number / the same date and total.
    `message` is Thai and shown to the user before they choose to save it anyway."""
    def __init__(self, found: list[dict], message: str = "ไฟล์บิลนี้เคยบันทึกไว้แล้ว"):
        super().__init__("duplicate bill")
        self.found = found
        self.message = message


class NotFound(Exception):
    pass


# ------------------------------------------------------------------ helpers
def _text(value, limit: int) -> str:
    return re.sub(r"\s+", " ", str(value if value is not None else "")).strip()[:limit]


def _num(value, what: str, *, maximum: float, allow_zero: bool = True) -> Optional[float]:
    if value is None or (isinstance(value, str) and not value.strip()):
        return None
    try:
        n = float(str(value).replace(",", "").strip())
    except ValueError:
        raise InvalidPurchase(f"{what}ต้องเป็นตัวเลข")
    if n < 0 or (n == 0 and not allow_zero) or n > maximum:
        raise InvalidPurchase(f"{what}ไม่ถูกต้อง")
    return n


def _date(value, *, today: date) -> date:
    try:
        d = date.fromisoformat(str(value or "").strip())
    except ValueError:
        raise InvalidPurchase("ใส่วันที่ในบิลด้วย")
    if d.year >= BUDDHIST_YEAR_FLOOR:
        raise InvalidPurchase("ปีเป็น พ.ศ. — ใส่เป็น ค.ศ. (ปีที่แสดงใต้ช่องจะเป็น พ.ศ. ให้เอง)")
    if d > today + timedelta(days=1):
        raise InvalidPurchase("วันที่ในบิลเป็นวันในอนาคต")
    if d.year < 2000:
        raise InvalidPurchase("วันที่ในบิลเก่าเกินไป")
    return d


def _due_date(value) -> Optional[str]:
    """ครบกำหนดจ่าย as printed on a credit bill (optional): a real date in ค.ศ., else nothing -- a due date is never guessed."""
    text = str(value or "").strip()[:10]
    if not text:
        return None
    try:
        d = date.fromisoformat(text)
    except ValueError:
        raise InvalidPurchase("วันครบกำหนดจ่ายไม่ถูกต้อง")
    if d.year >= BUDDHIST_YEAR_FLOOR:
        raise InvalidPurchase(f"วันครบกำหนดจ่าย: ปี {d.year} ดูเหมือนเป็น พ.ศ. — ใส่ปี ค.ศ. ({d.year - 543})")
    return d.isoformat()


def _uuid_or_none(value, what: str, known: Optional[set] = None) -> Optional[str]:
    if value in (None, ""):
        return None
    try:
        out = str(uuid.UUID(str(value)))
    except ValueError:
        raise InvalidPurchase(f"{what}ไม่ถูกต้อง")
    if known is not None and out not in known:
        raise InvalidPurchase(f"ไม่พบ{what}นี้ (อาจถูกลบไปแล้ว) — โหลดหน้าใหม่แล้วลองอีกครั้ง")
    return out


# ------------------------------------------------------------------ the pure rules
def line_costs(lines: list[dict], vat_mode: str, total: Optional[float]) -> list[dict]:
    """unit_cost / unit_cost_ex_vat for each line (None when the quantity or the amount is missing).

    The bill's total -- what was really paid -- is spread over the lines by their amounts, so VAT added at the bottom
    and a discount on the whole bill are both counted. A total that is far from the lines (a misread, a bill entered
    only in part) is not trusted: then only the VAT is added."""
    amounts = [ln.get("line_total") for ln in lines]
    lines_sum = sum(a for a in amounts if a)
    expected = 1 + VAT_RATE if vat_mode == "excluded" else 1.0
    factor = expected
    if total and lines_sum > 0:
        f = total / lines_sum
        if abs(f - expected) <= 0.25 * expected:
            factor = f
    out = []
    for ln in lines:
        qty, amount = ln.get("quantity"), ln.get("line_total")
        if not qty or amount is None:
            out.append({"unit_cost": None, "unit_cost_ex_vat": None})
            continue
        paid = amount * factor / qty
        ex = paid / (1 + VAT_RATE) if vat_mode in ("included", "excluded") else paid
        out.append({"unit_cost": round(paid, 4), "unit_cost_ex_vat": round(ex, 4)})
    return out


def clean_line(ln: dict, *, items: set, machines: set) -> dict:
    description = _text(ln.get("description"), 300)
    if not description:
        raise InvalidPurchase("ทุกบรรทัดต้องมีชื่อรายการ")
    qty = _num(ln.get("quantity"), "จำนวน", maximum=MAX_QTY, allow_zero=False)
    unit_price = _num(ln.get("unit_price"), "ราคาต่อหน่วย", maximum=MAX_MONEY)
    total = _num(ln.get("line_total"), "ราคารวมของบรรทัด", maximum=MAX_MONEY)
    discount_pct = _num(ln.get("discount_pct"), "ส่วนลด %", maximum=MAX_DISCOUNT_PCT) or None
    if total is None and qty and unit_price is not None:
        total = round(qty * unit_price * (1 - (discount_pct or 0) / 100), 2)      # the line's own discount (ส่วนลด 20%) is off its amount
    new_item = None
    if isinstance(ln.get("new_item"), dict):
        name = _text(ln["new_item"].get("name"), 120)
        if not name:
            raise InvalidPurchase("ใส่ชื่อรายการใหม่ด้วย")
        new_item = {"name": name, "unit": _text(ln["new_item"].get("unit") or ln.get("unit"), 20) or None,
                    "category": _text(ln["new_item"].get("category"), 40) or None}
    return {
        "description": description, "product_code": _text(ln.get("product_code"), 60) or None, "quantity": qty, "unit": _text(ln.get("unit"), 20) or None,
        "unit_price": unit_price, "line_total": total,
        # the shop's own discount on this line in % (ปัญจบวร prints ราคาต่อหน่วย, ส่วนลด 20%, ราคาสุทธิ): kept as printed; line_total is already after it
        "discount_pct": discount_pct,
        "item_id": None if new_item else _uuid_or_none(ln.get("item_id"), "รายการของ", items),
        "new_item": new_item, "learn": bool(ln.get("learn")), "unlinked_by_hand": bool(ln.get("unlinked_by_hand")),
        # "ไม่ใช่ของในสต็อก" (บิลซื้อของ › รอจับคู่): kept through an edit of the bill while the line still has no item
        "not_stock": bool(ln.get("not_stock")) and not new_item and not ln.get("item_id"),
        "machine_id": _uuid_or_none(ln.get("machine_id"), "เครื่อง", machines),
        "used_for": _text(ln.get("used_for"), 120) or None,
        "low_confidence_fields": [f for f in (ln.get("low_confidence_fields") or []) if isinstance(f, str)][:10],
    }


def clean_bill(data: dict, *, today: date, vendors: set, items: set, machines: set) -> dict:
    """What the review page sent -> the values to write, or InvalidPurchase."""
    vat_mode = data.get("vat_mode") or "none"
    if vat_mode not in VAT_MODES:
        raise InvalidPurchase("เลือกว่าบิลนี้มี VAT แบบไหน")
    vendor_id = _uuid_or_none(data.get("vendor_id"), "ร้าน", vendors)
    new_vendor = _text(data.get("new_vendor"), 60) or None
    if vendor_id:
        new_vendor = None
    branch = _text(data.get("branch"), 40) or None
    if branch and branch not in BRANCHES:
        raise InvalidPurchase("สาขาไม่ถูกต้อง")
    raw_lines = data.get("lines")
    if not isinstance(raw_lines, list) or not raw_lines:
        raise InvalidPurchase("ยังไม่มีรายการของในบิล")
    if len(raw_lines) > MAX_LINES:
        raise InvalidPurchase(f"รายการได้ไม่เกิน {MAX_LINES} บรรทัด")
    lines = [clean_line(ln if isinstance(ln, dict) else {}, items=items, machines=machines) for ln in raw_lines]
    total = _num(data.get("total"), "ยอดรวม", maximum=MAX_MONEY)
    if total is None:
        s = sum(ln["line_total"] or 0 for ln in lines)
        total = round(s * (1 + VAT_RATE), 2) if vat_mode == "excluded" else round(s, 2)
    for ln, cost in zip(lines, line_costs(lines, vat_mode, total)):
        ln.update(cost)
    source = "manual" if data.get("source") == "manual" else "bill"
    purpose = data.get("purpose") or "stock"
    if purpose not in PURPOSES:
        raise InvalidPurchase("เลือกว่าบิลนี้คืออะไร (ซื้อเข้าสต็อก / ซ่อมเครื่อง / อ้างอิง / ยางสำรอง / อะไหล่รถ)")
    # a repair bill names its machine when it is one of the machines; a motor or pump rewound at a shop (หจก. สระบุรีวิบูลย์เจริญการไฟฟ้า,
    # owner 6 Dec 2026: "but it's a motor/pump?") is no machine on the list: still a repair (5500), only in no machine's history
    machine_id = _uuid_or_none(data.get("machine_id"), "เครื่อง", machines) if purpose == "repair" else None
    machine_model = (_text(data.get("machine_model"), 80) or None) if purpose == "reference" else None
    if purpose == "reference" and not machine_model:
        raise InvalidPurchase("บิลอ้างอิง: เลือกรุ่นเครื่องที่รายการนี้เป็นของ")
    if machine_id:
        for ln in lines:                                       # every line of a repair bill is for that machine
            ln["machine_id"] = ln["machine_id"] or machine_id
    if purpose in TRUCK_PURPOSES:                              # spare truck tyres / truck parts are not store-room items: never linked, never made one
        for ln in lines:
            ln.update(item_id=None, new_item=None, learn=False, not_stock=True, unlinked_by_hand=True)   # unlinked_by_hand: no auto-match on save
    return {
        "purpose": purpose, "machine_id": machine_id, "machine_model": machine_model,
        "bill": {
            "vendor_id": vendor_id, "vendor_name": _text(data.get("vendor_name"), 200) or new_vendor, "bill_date": _date(data.get("bill_date"), today=today).isoformat(),
            "bill_no": _text(data.get("bill_no"), 60) or None, "branch": branch, "vat_mode": vat_mode,
            "subtotal": _num(data.get("subtotal"), "ยอดก่อน VAT", maximum=MAX_MONEY), "vat_amount": _num(data.get("vat_amount"), "VAT", maximum=MAX_MONEY),
            "discount": _num(data.get("discount"), "ส่วนลด", maximum=MAX_MONEY), "total": total,
            "notes": _text(data.get("notes"), 500) or None, "source": source,
            "due_date": _due_date(data.get("due_date")),
        },
        "new_vendor": new_vendor, "lines": lines, "receive_stock": bool(data.get("receive_stock")) and purpose == "stock",
    }


_SEP = r"[\s\-_.\"']*"


def word_regex(word: str):
    """How one word of an item is found in a bill line: spaces, dashes, dots and quotes between its characters do not matter (SC-N2 = SCN2 = sc n2), but a code is
    a WHOLE code: 'B-1' is not in 'B-105', 'UCF207' is not in 'UCF207-20', 'F207' is not in 'UCF207'. Words that start / end in Thai letters match anywhere, as before."""
    chars = [c for c in str(word or "") if not re.match(r"[\s\-_.\"']", c)]
    if not chars:
        return None
    body = _SEP.join(re.escape(c) for c in chars)
    pre = r"(?<![A-Za-z0-9])" if chars[0].isascii() and chars[0].isalnum() else ""
    post = r"(?![A-Za-z0-9]|[-/]\d+(?![A-Za-z]))" if chars[-1].isascii() and chars[-1].isalnum() else ""
    if re.fullmatch(r"\d{2,3}[Vv]", "".join(chars)):
        body += "(?:AC|DC)?"                                     # a voltage is the same word however the bill ends it: 24V = 24VAC
    return re.compile(pre + body + post, re.I)


# The coil / supply voltage a bill line or an item's name states ("24VAC", "220 V", "AC220V"). Only the voltages parts are sold in: a belt's "5V" is not one.
_VOLT = re.compile(r"(?<![0-9.])(\d{2,3})\s*V(?:AC|DC)?(?![A-Za-z0-9])", re.I)
_VOLT_AS = {100: 110, 230: 220, 240: 220, 400: 380, 415: 380}
_VOLTS = {12, 24, 48, 110, 200, 220, 380}


def voltages(text: Optional[str]) -> set[int]:
    """The voltages a text states (230V and 240V are 220V, 400V and 415V are 380V). Pure."""
    found = {_VOLT_AS.get(int(m.group(1)), int(m.group(1))) for m in _VOLT.finditer(str(text or ""))}
    return found & _VOLTS


def line_text(ln: dict) -> str:
    """What a line is matched by: its name and the bill's code column ("แมกเนติก LC1-D25 220VAC" + "LC1D25M7"). Pure."""
    return " ".join(str(x) for x in (ln.get("description"), ln.get("product_code")) if x and str(x).strip())


def match_item(description: Optional[str], items: list[dict]) -> Optional[dict]:
    """The stock item a bill line means, by the item's words and name (the longest word wins; "a+b" needs both parts), or None.
    The same part in two voltages is two items (S-T25 220V and S-T25 24V, owner 23 Dec 2026): a line that says 24V is never the 220V one, and a
    line that says no voltage is not decided by a word both of them carry (the bare model) -- it waits to be matched by hand, which teaches the line."""
    text = str(description or "")
    if not text.strip():
        return None
    said = voltages(text)
    volts = {it["id"]: voltages(it["name"]) for it in items}
    best = None
    for it in items:
        own = volts[it["id"]]
        if said and own and not said & own:
            continue
        for w in [*it.get("aliases", []), it["name"]]:
            parts = [p.strip() for p in str(w).split("+") if p.strip()]
            regexes = [word_regex(p) for p in parts]
            if not regexes or any(r is None for r in regexes):
                continue
            size = sum(len(re.sub(r"[\s\-_.\"']", "", p)) for p in parts)
            if (best is None or size > best[0]) and all(r.search(text) for r in regexes):
                if own and not said and any(o["id"] != it["id"] and volts[o["id"]] and not volts[o["id"]] & own
                                            and all(r.search(o["name"]) for r in regexes) for o in items):
                    continue
                best = (size, it, w)
    return {"id": best[1]["id"], "name": best[1]["name"], "word": best[2]} if best else None


# the brands read from a line's text, to price one item brand by brand (a belt or a bearing is one item whoever made it)
BRANDS = {
    "Mitsuboshi": ["มิตซูโบชิ", "มิตสุโบชิ", "mitsuboshi"], "Bando": ["bando", "บันโด"], "Gates": ["gates", "เกตส์"], "Optibelt": ["optibelt"], "Fenner": ["fenner"], "Goodyear": ["goodyear", "กู๊ดเยียร์"],
    "SKF": ["skf"], "NSK": ["nsk"], "NTN": ["ntn"], "KOYO": ["koyo", "โคโย"], "FAG": ["fag"], "NACHI": ["nachi", "นาชิ"], "TIMKEN": ["timken"], "ASAHI": ["asahi", "อาซาฮี"], "FYH": ["fyh"], "IKO": ["iko"],
}


def detect_brand(text: Optional[str]) -> Optional[str]:
    """The brand named in a bill line ('สายพานมิตซูโบชิ B29' -> Mitsuboshi, 'ลูกปืน SKF 6204' -> SKF), or None. On a belt line "Mitsubishi" is the belt maker Mitsuboshi."""
    t = str(text or "")
    for brand, words in BRANDS.items():
        for w in words:
            if re.search((r"(?<![A-Za-z])" + re.escape(w) + r"(?![A-Za-z])") if w.isascii() else re.escape(w), t, re.I):
                return brand
    if re.search(r"สายพาน|belt", t, re.I) and re.search(r"(?<![A-Za-z])mitsubishi(?![A-Za-z])", t, re.I):
        return "Mitsuboshi"
    return None


# ------------------------------------------------------------------ a bill's unit vs the shelf's (owner, 16 Dec 2026)
# The shop bills ลวดเชื่อม by the ลัง, the shelf counts แพ็ก: an item keeps "1 ลัง = 20" in unit_sizes (schema_v121.sql). A line in its own unit, or in
# any "one piece" word (EA = ตัว = อัน ...), is 1 for 1; a unit the item does not know yet is asked when the line is linked, never guessed.
ONE_PIECE = {"ea", "pcs", "pc", "each", "ตัว", "อัน", "ชิ้น", "ลูก", "ตลับ", "เส้น", "หน่วย"}


def unit_key(unit) -> str:
    return re.sub(r"[\s.]", "", str(unit or "")).lower()


def unit_factor(line_unit, item: dict) -> Optional[float]:
    """How many of the item's own units one unit of the bill is: 1 for the same unit (or both one-piece words, or a unit not written), the
    item's unit_sizes entry, else None (not known: ask). Pure."""
    a, b = unit_key(line_unit), unit_key(item.get("unit"))
    if not a or not b or a == b:
        return 1.0
    sizes = {unit_key(k): v for k, v in (item.get("unit_sizes") or {}).items()}
    if a in sizes:
        try:
            return float(sizes[a])
        except (TypeError, ValueError):
            return None
    if a in ONE_PIECE and b in ONE_PIECE:
        return 1.0
    return None


def parse_unit_sizes(value) -> dict:
    """"ลัง=20, กล่อง=10" (or a dict) -> {"ลัง": 20, "กล่อง": 10}; ValueError (Thai) on a bad part. Pure."""
    if isinstance(value, dict):
        pairs = list(value.items())
    else:
        pairs = []
        for part in re.split(r"[,\n]", str(value or "")):
            if not part.strip():
                continue
            if "=" not in part:
                raise ValueError(f"หน่วยอื่น “{part.strip()}”: เขียนแบบ ลัง=20")
            k, v = part.split("=", 1)
            pairs.append((k, v))
    out: dict = {}
    for k, v in pairs:
        name = _text(k, 20)
        try:
            n = float(str(v).replace(",", "").strip())
        except ValueError:
            raise ValueError(f"หน่วยอื่น “{name}”: จำนวนต้องเป็นตัวเลข")
        if not name or n <= 0 or n > MAX_QTY:
            raise ValueError(f"หน่วยอื่น “{name or '?'}”: จำนวนไม่ถูกต้อง")
        out[name] = int(n) if n == int(n) else n
    return out


def to_stock_unit(row: dict, item: dict) -> dict:
    """A purchase line in the shelf's unit, for comparing prices: 1 ลัง at 6,800 = 20 แพ็ก at 340. A unit not known stays as it is. Pure."""
    f = unit_factor(row.get("unit"), item)
    if not f or f == 1:
        return row
    div = lambda v: None if v is None else round(float(v) / f, 4)  # noqa: E731
    return {**row, "quantity": None if row.get("quantity") is None else float(row["quantity"]) * f, "unit": item.get("unit"), "bill_unit": row.get("unit"),
            "unit_cost": div(row.get("unit_cost")), "unit_cost_ex_vat": div(row.get("unit_cost_ex_vat"))}


def unit_question(line_unit, item: dict) -> str:
    return f"หน่วยไม่ตรง: บิลเป็น “{line_unit}” แต่สต็อกนับ “{item.get('name')}” เป็น “{item.get('unit')}” — 1 {line_unit} = กี่ {item.get('unit')}?"


def price_stats(rows: list[dict]) -> dict:
    """rows = the purchase lines of ONE item, each with bill_date, vendor, unit_cost, unit_cost_ex_vat, quantity, unit.
    -> last / lowest / per-supplier latest, the newest first."""
    priced = sorted([r for r in rows if r.get("unit_cost") is not None], key=lambda r: (r["bill_date"], r.get("created_at") or ""), reverse=True)
    if not priced:
        return {"count": len(rows), "last": None, "lowest": None, "by_vendor": [], "by_brand": []}
    lowest = min(priced, key=lambda r: r["unit_cost"])
    by_vendor: dict = {}
    for r in priced:
        v = r.get("vendor") or "ไม่ระบุร้าน"
        if v not in by_vendor:
            by_vendor[v] = {"vendor": v, "last_cost": r["unit_cost"], "last_cost_ex_vat": r.get("unit_cost_ex_vat"), "last_date": r["bill_date"],
                            "lowest_cost": r["unit_cost"], "times": 0}
        by_vendor[v]["times"] += 1
        by_vendor[v]["lowest_cost"] = min(by_vendor[v]["lowest_cost"], r["unit_cost"])
    by_brand: dict = {}                                            # the same, brand by brand: which make is cheapest for this size, and where it was bought
    for r in priced:
        b = r.get("brand") or "ไม่ระบุยี่ห้อ"
        if b not in by_brand:
            by_brand[b] = {"brand": b, "last_cost": r["unit_cost"], "last_cost_ex_vat": r.get("unit_cost_ex_vat"), "last_date": r["bill_date"], "last_vendor": r.get("vendor"),
                           "lowest_cost": r["unit_cost"], "lowest_vendor": r.get("vendor"), "times": 0}
        by_brand[b]["times"] += 1
        if r["unit_cost"] < by_brand[b]["lowest_cost"]:
            by_brand[b]["lowest_cost"], by_brand[b]["lowest_vendor"] = r["unit_cost"], r.get("vendor")
    pick = lambda r: {k: r.get(k) for k in ("unit_cost", "unit_cost_ex_vat", "bill_date", "vendor", "quantity", "unit", "bill_id", "brand")}
    return {"count": len(rows), "last": pick(priced[0]), "lowest": pick(lowest),
            "by_vendor": sorted(by_vendor.values(), key=lambda v: v["last_cost"]), "by_brand": sorted(by_brand.values(), key=lambda v: v["last_cost"])}


# ------------------------------------------------------------------ database
_probe = {"at": 0.0, "ok": False}


def has_v16() -> bool:
    now = time.time()
    if now - _probe["at"] < 30:
        return _probe["ok"]
    try:
        for table in ("purchase_bills", "purchase_lines", "purchase_attachments", "stock_items", "stock_item_aliases", "stock_moves"):
            supabase.select(table, {"select": "id", "limit": "1"})
        supabase.select("shops", {"select": "kind", "limit": "1"})
        ok = True
    except supabase.SupabaseError:
        ok = False
    _probe.update(at=now, ok=ok)
    return ok


def _require() -> None:
    if not has_v16():
        raise InvalidPurchase(NEEDS_V16)


def today_th() -> date:
    from datetime import datetime, timezone
    return (datetime.now(timezone.utc) + timedelta(hours=7)).date()


def items_with_aliases() -> list[dict]:
    rows = supabase.select_all("stock_items", {"select": "*", "order": "name.asc"})
    aliases = supabase.select_all("stock_item_aliases", {"select": "item_id,alias", "order": "alias.asc"})
    by: dict = {}
    for a in aliases:
        by.setdefault(a["item_id"], []).append(a["alias"])
    return [{**r, "aliases": by.get(r["id"], [])} for r in rows]


def _machines() -> list[dict]:
    try:
        return supabase.select_all("machines", {"select": "id,name,branch,active,make,model", "order": "name.asc"})
    except supabase.SupabaseError:
        return []


def machine_models(machines: list[dict]) -> list[str]:
    """The machine models to choose from for a reference bill: "MYCOM 8WB-HE" (make + model), each once."""
    out: dict = {}
    for m in machines:
        if m.get("model"):
            name = " ".join(x for x in (m.get("make"), m.get("model")) if x).strip()
            out.setdefault(name.lower(), name)
    return sorted(out.values())


def model_matches(machine: dict, model_text: Optional[str]) -> bool:
    """A reference bill's model is this machine's: its model code is in the text (spaces, dashes and capitals do not matter)."""
    code = re.sub(r"[\s\-_.]", "", str(machine.get("model") or "")).lower()
    return bool(code) and code in re.sub(r"[\s\-_.]", "", str(model_text or "")).lower()


_probe31 = {"at": 0.0, "ok": False}


def has_v31() -> bool:
    now = time.time()
    if now - _probe31["at"] < 30:
        return _probe31["ok"]
    try:
        supabase.select("purchase_lines", {"select": "brand", "limit": "1"})
        supabase.select("stock_items", {"select": "remark", "limit": "1"})
        ok = True
    except supabase.SupabaseError:
        ok = False
    _probe31.update(at=now, ok=ok)
    return ok


_probe30 = {"at": 0.0, "ok": False}


def has_v30() -> bool:
    now = time.time()
    if now - _probe30["at"] < 30:
        return _probe30["ok"]
    try:
        supabase.select("purchase_bills", {"select": "purpose,machine_id,machine_model", "limit": "1"})
        ok = True
    except supabase.SupabaseError:
        ok = False
    _probe30.update(at=now, ok=ok)
    return ok


_probe120 = {"at": 0.0, "ok": False}


def has_v120() -> bool:
    """schema_v120.sql: a line's code column (product_code) and รอจับคู่'s suggestion (app/stock_suggest.py)."""
    now = time.time()
    if now - _probe120["at"] < 30:
        return _probe120["ok"]
    try:
        supabase.select("purchase_lines", {"select": "product_code,suggestion", "limit": "1"})
        ok = True
    except supabase.SupabaseError:
        ok = False
    _probe120.update(at=now, ok=ok)
    return ok


_probe130 = {"at": 0.0, "ok": False}


def has_v130() -> bool:
    """schema_v130.sql: the อะไหล่รถ bill type, a bill's due date and a line's discount %."""
    now = time.time()
    if now - _probe130["at"] < 30:
        return _probe130["ok"]
    try:
        supabase.select("purchase_bills", {"select": "due_date", "limit": "1"})
        supabase.select("purchase_lines", {"select": "discount_pct", "limit": "1"})
        ok = True
    except supabase.SupabaseError:
        ok = False
    _probe130.update(at=now, ok=ok)
    return ok


def _fit_v130(bill: dict, clean: dict) -> None:
    """Before schema_v130.sql: an อะไหล่รถ bill is refused with the reason, the new columns are left out of the write."""
    if has_v130():
        return
    if clean["purpose"] == "truck_parts":
        raise InvalidPurchase(NEEDS_V130)
    bill.pop("due_date", None)


def options() -> dict:
    ready = supabase.configured() and has_v16()
    if not ready:
        return {"ready": False, "suppliers": [], "items": [], "machines": [], "branches": BRANCHES}
    all_shops = shops._load()
    pick = lambda kind: [{"id": s["id"], "name": s["name"], "active": s.get("active", True)} for s in shops.of_kind(kind, all_shops)]  # noqa: E731
    machines = _machines()
    return {"ready": True, "suppliers": pick("supplier"), "tyre_shops": pick("repair"), "items": items_with_aliases(), "machines": machines, "branches": BRANCHES,
            "purposes": PURPOSES, "machine_models": machine_models(machines), "purpose_ready": has_v30()}


def usual_purpose(purposes: list) -> Optional[str]:
    """What a supplier's bills always are, from the purposes of his earlier bills: "repair" / "reference" when every one of them was
    that (at least one bill), else None. Pure. (Owner, 2 Dec 2026: หจก. สระบุรีวิบูลย์เจริญการไฟฟ้า's bills are motor repairs, never
    parts for the shelf -- three were filed as stock purchases and their lines sat on the price page waiting to be matched.)"""
    kinds = {p or "stock" for p in purposes}
    return next(iter(kinds)) if len(kinds) == 1 and kinds != {"stock"} else None


def _vendor_usual(vendor_id: Optional[str]) -> Optional[str]:
    if not vendor_id or not has_v30():
        return None
    try:
        rows = supabase.select("purchase_bills", {"select": "purpose", "vendor_id": f"eq.{vendor_id}", "limit": "50"})
    except supabase.SupabaseError:
        return None
    return usual_purpose([r.get("purpose") for r in rows])


def usual_vat(modes: list) -> Optional[str]:
    """How a supplier's bills always were for VAT (none / excluded / included), from his latest bills: the mode when every one of
    them (at least two) agrees, else None. Pure. (Owner, 7 Dec 2026: วิบูลย์'s bills read as "VAT added" but the shop charges none --
    the payment never matched.)"""
    kinds = {m or "none" for m in modes}
    return next(iter(kinds)) if len(modes) >= 2 and len(kinds) == 1 else None


def _vendor_vat(vendor_id: Optional[str]) -> Optional[str]:
    if not vendor_id:
        return None
    try:
        rows = supabase.select("purchase_bills", {"select": "vat_mode", "vendor_id": f"eq.{vendor_id}", "order": "bill_date.desc", "limit": "10"})
    except supabase.SupabaseError:
        return None
    return usual_vat([r.get("vat_mode") for r in rows])


def draft_from_extraction(ex: dict, items: list[dict]) -> dict:
    """The reader's output -> what the review page shows: the supplier and every line already matched where we can, and what this
    supplier's bills usually are (vendor_usual: the page suggests that kind of bill when the owner picked another)."""
    supplier = shops.find_supplier(ex.get("vendor_name"))
    lines = []
    for ln in ex.get("line_items") or []:
        m = match_item(line_text(ln), items)
        lines.append({**ln, "item_id": m["id"] if m else None, "item_match": m})
    return {**ex, "vendor_id": supplier["id"] if supplier else None, "vendor_match": supplier["name"] if supplier else None, "line_items": lines,
            "vendor_usual": _vendor_usual(supplier["id"] if supplier else None), "vendor_vat": _vendor_vat(supplier["id"] if supplier else None)}


def _vendor_pool(purpose: Optional[str], all_shops: list[dict]) -> list[dict]:
    """The shops a bill can be from: the suppliers; a spare-tyre bill also the tyre / repair shops (โชคพัฒนา is a repair shop, owner 6 Dec 2026),
    so its debt joins the shop's truck-tyre bills on the payables page instead of a look-alike supplier."""
    return shops.of_kind("supplier", all_shops) + (shops.of_kind("repair", all_shops) if purpose in TRUCK_PURPOSES else [])


def _new_vendor_id(name: str, purpose: Optional[str], all_shops: list[dict]) -> str:
    """A shop typed (or read off the photo) that is not picked from the list: on a spare-tyre bill, a name that IS a known tyre / repair
    shop ("บจก. โชคพัฒนาสระบุรี เซอร์วิส" -> โชคพัฒนา, by its words) is that shop; otherwise a new supplier."""
    if purpose in TRUCK_PURPOSES:
        hit = shops.explain(name, all_shops)
        found = next((s for s in all_shops if hit["matched"] and s["name"] == hit["shop"]), None)
        if found:
            return found["id"]
    return _create_supplier(name)


def _create_supplier(name: str) -> str:
    existing = next((s for s in shops.of_kind("supplier", shops._load()) if shops._norm(s["name"]) == shops._norm(name)), None)
    if existing:
        return existing["id"]
    try:
        shops.create({"name": name, "kind": "supplier"})
    except shops.InvalidShop as exc:
        raise InvalidPurchase(f"เพิ่มร้านใหม่ไม่ได้: {exc}")
    found = next(s for s in shops._load() if shops._norm(s["name"]) == shops._norm(name))
    return found["id"]


def _create_item(new: dict, by_name: dict) -> str:
    key = new["name"].lower()
    if key in by_name:
        return by_name[key]
    row = supabase.insert("stock_items", [{"name": new["name"], "unit": new.get("unit"), "category": new.get("category")}])[0]
    by_name[key] = row["id"]
    return row["id"]


def _learn(item_id: str, description: str, taken: set) -> None:
    """A line linked by hand: its text becomes one of the item's words (unless another item has it already)."""
    word = _text(description, 120)
    if not word or word.lower() in taken:
        return
    supabase.insert("stock_item_aliases", [{"item_id": item_id, "alias": word}])
    taken.add(word.lower())


def _bill_key(text) -> str:
    return re.sub(r"[\s\-_./]", "", str(text or "")).lower()


def same_bill_matches(bill: dict, existing: list[dict]) -> list[dict]:
    """The saved bills this one probably is: the same supplier (id, or the name when there is no id) AND either the same bill number
    or the same date with the same total. Pure."""
    def same_vendor(b):
        if bill.get("vendor_id") and b.get("vendor_id"):
            return bill["vendor_id"] == b["vendor_id"]
        return bool(bill.get("vendor_name")) and _bill_key(bill["vendor_name"]) == _bill_key(b.get("vendor_name"))
    out = []
    for b in existing:
        if not same_vendor(b):
            continue
        if _bill_key(bill.get("bill_no")) and _bill_key(bill.get("bill_no")) == _bill_key(b.get("bill_no")):
            reason = "เลขที่บิลเดียวกัน"
        elif bill.get("total") is not None and b.get("total") is not None and str(b.get("bill_date"))[:10] == str(bill.get("bill_date"))[:10] and abs(float(b["total"]) - float(bill["total"])) < 0.005:
            reason = "วันที่และยอดรวมเท่ากัน"
        else:
            continue
        out.append({"bill_id": b["id"], "bill_date": b.get("bill_date"), "bill_no": b.get("bill_no"), "total": b.get("total"), "reason": reason})
    return out


def _find_same_bill(bill: dict) -> list[dict]:
    rows: dict = {}
    queries = [{"bill_date": f"eq.{bill['bill_date']}"}]
    if _bill_key(bill.get("bill_no")):
        queries.append({"bill_no": f"eq.{bill['bill_no']}"})
    for q in queries:
        for r in supabase.select("purchase_bills", {"select": "id,vendor_id,vendor_name,bill_date,bill_no,total", **q}):
            rows[r["id"]] = r
    return same_bill_matches(bill, list(rows.values()))


def save_bill(payload: dict, files: list[tuple[str, bytes]], *, allow_duplicates: bool = False, extraction_model: Optional[str] = None) -> dict:
    _require()
    items = items_with_aliases()
    all_shops = shops._load()
    clean = clean_bill(payload, today=today_th(), vendors={s["id"] for s in _vendor_pool(payload.get("purpose"), all_shops)}, items={i["id"] for i in items},
                       machines={m["id"] for m in _machines()})
    prepared = []
    for i, (name, raw) in enumerate(files):
        try:
            data, mime = prepare_file(raw)
        except UnsupportedFile as exc:
            raise InvalidPurchase(f"{name}: {exc}")
        prepared.append({"filename": name, "data": data, "mime": mime, "sha256": hashlib.sha256(data).hexdigest(), "sort_order": i})
    if prepared and not allow_duplicates:
        hashes = ",".join(p["sha256"] for p in prepared)
        found = supabase.select("purchase_attachments", {"select": "bill_id,sha256,created_at", "sha256": f"in.({hashes})"})
        if found:
            raise DuplicateBill(found)
    if not allow_duplicates:
        same = _find_same_bill(clean["bill"])
        if same:
            first = same[0]
            raise DuplicateBill(same, f"บิลนี้น่าจะเคยบันทึกไว้แล้ว ({first['reason']}"
                                      f"{' · ' + str(first['bill_no']) if first.get('bill_no') else ''} · {first['bill_date']})")

    bill = dict(clean["bill"])
    if clean["purpose"] != "stock" and not has_v30():
        raise InvalidPurchase(NEEDS_V30)
    _fit_v130(bill, clean)
    if has_v30():
        bill.update(purpose=clean["purpose"], machine_id=clean["machine_id"], machine_model=clean["machine_model"])
    if clean["new_vendor"]:
        bill["vendor_id"] = _new_vendor_id(clean["new_vendor"], clean["purpose"], all_shops)
    bill["receive_stock"] = clean["receive_stock"]                    # kept, so a line matched later goes on the shelf only if the bill was received
    if payload.get("extraction") and isinstance(payload["extraction"], dict):
        bill["extraction"] = payload["extraction"]
        bill["extraction_model"] = extraction_model
    row = supabase.insert("purchase_bills", [bill])[0]
    bill_id = row["id"]
    uploaded: list[str] = []
    try:
        for p in prepared:
            path = f"purchases/{bill_id}/{p['sort_order'] + 1}.{EXTENSIONS.get(p['mime'], 'bin')}"
            supabase.storage_upload(path, p["data"], p["mime"])
            uploaded.append(path)
            supabase.insert("purchase_attachments", [{"bill_id": bill_id, "storage_path": path, "mime_type": p["mime"], "byte_size": len(p["data"]),
                                                      "sha256": p["sha256"] if not allow_duplicates else f"{p['sha256']}:{bill_id}", "sort_order": p["sort_order"]}])
        saved, moves = _write_lines(bill_id, bill, clean, items, all_shops)
        mine = {s["id"] for s in saved}
        ledger.settle([m for m in ledger.moves_of(m["item_id"] for m in moves) if m.get("purchase_line_id") not in mine], moves)   # a bill dated before a count
    except Exception:
        lines = supabase.select_all("purchase_lines", {"select": "id", "bill_id": f"eq.{bill_id}", "order": "id.asc"})
        if lines:                                                       # a line's move would outlive it (on delete set null)
            supabase.delete("stock_moves", {"purchase_line_id": f"in.({','.join(l['id'] for l in lines)})"})
        supabase.delete("purchase_bills", {"id": f"eq.{bill_id}"})          # the lines and attachments go with it
        supabase.storage_delete(uploaded)
        raise
    return {"bill_id": bill_id}


def _write_lines(bill_id: str, bill: dict, clean: dict, items: list[dict], suppliers: list[dict]) -> tuple[list[dict], list[dict]]:
    """The lines of a bill (new items made, words learned), what they put on the shelf and, for a repair bill, the machine's repair entry. Used by a new bill and an edit.
    Returns (the saved lines, the stock moves written)."""
    by_name = {i["name"].lower(): i["id"] for i in items}
    taken = {a.lower() for i in items for a in i["aliases"]}
    rows = []
    for n, ln in enumerate(clean["lines"]):
        item_id = _create_item(ln["new_item"], by_name) if ln["new_item"] else ln["item_id"]
        if not item_id and not ln["new_item"] and not ln["unlinked_by_hand"]:
            hit = match_item(line_text(ln), items)               # a line typed in by hand finds its item like a read one
            item_id = hit["id"] if hit else None
        known = next((i for i in items if i["id"] == item_id), None)
        if item_id and known and clean["receive_stock"] and clean["purpose"] == "stock" and unit_factor(ln["unit"], known) is None:
            item_id = None                                      # a unit the item does not know (ลัง vs แพ็ก): it waits in รอจับคู่, where the size is asked
        if item_id and (ln["learn"] or ln["new_item"]):
            _learn(item_id, ln["description"], taken)
        rows.append({"bill_id": bill_id, "line_number": n + 1, "description": ln["description"], "item_id": item_id, "quantity": ln["quantity"],
                     "not_stock": bool(ln.get("not_stock")) and not item_id,
                     "unit": ln["unit"], "unit_price": ln["unit_price"], "line_total": ln["line_total"], "unit_cost": ln["unit_cost"],
                     "unit_cost_ex_vat": ln["unit_cost_ex_vat"], "machine_id": ln["machine_id"], "used_for": ln["used_for"],
                     "low_confidence_fields": ln["low_confidence_fields"], **({"brand": detect_brand(ln["description"])} if has_v31() else {}),
                     **({"product_code": ln.get("product_code")} if has_v120() else {}),
                     **({"discount_pct": ln.get("discount_pct")} if has_v130() else {})})
    saved = supabase.insert("purchase_lines", rows)
    moves: list[dict] = []
    if clean["receive_stock"]:
        price_only = {i["id"] for i in items if i.get("price_only")}          # เทียบราคาเท่านั้น: its prices are kept, it never goes on the shelf
        by_id = {i["id"]: i for i in items}
        moves = [{"item_id": s["item_id"], "move_date": bill["bill_date"], "kind": "in", "qty": float(s["quantity"]) * (unit_factor(s.get("unit"), by_id.get(s["item_id"], {})) or 1),
                  "purchase_line_id": s["id"],
                  "notes": f"จากบิล {bill.get('bill_no') or ''}".strip()} for s in saved if s.get("item_id") and s.get("quantity") and s["item_id"] not in price_only]
        if moves:
            supabase.insert("stock_moves", moves)
    if clean["purpose"] == "repair":                          # the machine's history gets the repair (deleted with the bill)
        machine = next((m for m in _machines() if m["id"] == clean["machine_id"]), {})
        vendor = bill.get("vendor_name") or next((s["name"] for s in suppliers if s["id"] == bill.get("vendor_id")), "") or "ไม่ระบุร้าน"
        supabase.insert("machine_events", [{
            "branch": bill.get("branch") or machine.get("branch") or BRANCHES[0], "machine_id": clean["machine_id"], "event_date": bill["bill_date"], "kind": "ซ่อม",
            "summary": f"ซ่อม / อะไหล่จาก {vendor} ({len(saved)} รายการ)"[:300], "vendor": vendor[:200], "cost": bill.get("total"),
            "notes": f"จากบิลซื้อของ{' เลขที่ ' + bill['bill_no'] if bill.get('bill_no') else ''}", "purchase_bill_id": bill_id,
            # no machine (a motor / pump): the log says what was repaired -- the bill's first line -- instead of a bare "ทั่วไป"
            **({} if clean["machine_id"] else {"equipment": ((saved[0].get("description") if saved else "") or "มอเตอร์ / ปั๊ม")[:120]})}])
    return saved, moves


def update_bill(bill_id: str, payload: dict) -> dict:
    """Edit a saved bill: the same fields and lines as the check page. The photos stay. The new lines are written first and the old ones removed after, so a
    failure half way never leaves the bill empty; what the bill put on the shelf (and a repair bill's machine entry) is taken off and made again from the new lines."""
    _require()
    _uuid_or_none(bill_id, "บิล")
    rows = supabase.select("purchase_bills", {"select": "id,source", "id": f"eq.{bill_id}"})
    if not rows:
        raise NotFound()
    items = items_with_aliases()
    all_shops = shops._load()
    clean = clean_bill(payload, today=today_th(), vendors={s["id"] for s in _vendor_pool(payload.get("purpose"), all_shops)}, items={i["id"] for i in items},
                       machines={m["id"] for m in _machines()})
    if clean["purpose"] != "stock" and not has_v30():
        raise InvalidPurchase(NEEDS_V30)
    bill = dict(clean["bill"])
    bill.pop("source", None)                                          # a bill stays what it was (read from a photo, or typed)
    _fit_v130(bill, clean)
    if has_v30():
        bill.update(purpose=clean["purpose"], machine_id=clean["machine_id"], machine_model=clean["machine_model"])
    if clean["new_vendor"]:
        bill["vendor_id"] = _new_vendor_id(clean["new_vendor"], clean["purpose"], all_shops)
    bill["receive_stock"] = clean["receive_stock"]
    old = [l["id"] for l in supabase.select_all("purchase_lines", {"select": "id", "bill_id": f"eq.{bill_id}", "order": "id.asc"})]
    old_moves = supabase.select_all("stock_moves", {"select": "id,item_id,kind,qty,move_date,purchase_line_id,created_at", "purchase_line_id": f"in.({','.join(old)})",
                                                    "order": "id.asc"}) if old else []
    old_events = [e["id"] for e in supabase.select_all("machine_events", {"select": "id", "purchase_bill_id": f"eq.{bill_id}", "order": "id.asc"})] if has_v30() else []
    prev = supabase.select("purchase_bills", {"select": ",".join(bill), "id": f"eq.{bill_id}"})[0]          # the header as it was, to put back on a failure
    done: list = []
    old_gone = False
    try:
        supabase.update("purchase_bills", {"id": f"eq.{bill_id}"}, bill)
        saved, moves = _write_lines(bill_id, bill, clean, items, all_shops)
        mine = set(old) | {s["id"] for s in saved}
        kept = [m for m in ledger.moves_of([m["item_id"] for m in moves] + [m["item_id"] for m in old_moves]) if m.get("purchase_line_id") not in mine]
        done = ledger.settle(kept, [{**m, "qty": -float(m["qty"])} for m in old_moves] + moves)    # old receipt out, new one in: later counts keep their numbers
        if old:
            supabase.delete("stock_moves", {"purchase_line_id": f"in.({','.join(old)})"})
            old_gone = True
            supabase.delete("purchase_lines", {"id": f"in.({','.join(old)})"})
    except Exception:
        if not old_gone:                                  # nothing of the old version touched yet: back to it exactly
            def _fresh_out():                             # whatever the new version managed to write (lines, their moves)
                fresh = [l["id"] for l in supabase.select_all("purchase_lines", {"select": "id", "bill_id": f"eq.{bill_id}", "order": "id.asc"}) if l["id"] not in set(old)]
                if fresh:
                    supabase.delete("stock_moves", {"purchase_line_id": f"in.({','.join(fresh)})"})
                    supabase.delete("purchase_lines", {"id": f"in.({','.join(fresh)})"})
            steps = [lambda: supabase.update("purchase_bills", {"id": f"eq.{bill_id}"}, prev), lambda: ledger.undo(done), _fresh_out]
            if has_v30():
                steps.append(lambda: supabase.delete("machine_events", {"purchase_bill_id": f"eq.{bill_id}", **({"id": f"not.in.({','.join(old_events)})"} if old_events else {})}))
            for step in steps:                            # each step on its own: one failing (the database down) does not skip the rest
                try:
                    step()
                except Exception:
                    pass
        else:                                             # the old receipt is already off the shelf and the counts match the new one: finish taking the old lines out
            supabase.delete("purchase_lines", {"id": f"in.({','.join(old)})"})
        raise
    if old_events:
        supabase.delete("machine_events", {"id": f"in.({','.join(old_events)})"})            # the entry made by the old version of the bill
    return {"bill_id": bill_id, "lines": len(saved)}


def send_tag(bill: dict) -> str:
    """The note of what a bill put on the shelf, and of what was sent on to another branch from it."""
    return f"จากบิล {bill.get('bill_no') or ''}".strip()


def send_rows(bill: dict, lines: list[dict], items: list[dict], moves: list[dict]) -> list[dict]:
    """ส่งแก่งคอย from a saved bill: one row per shelf item the bill bought -- what the bill brought (in the shelf's unit; None when the
    bill's unit is not known to the item), what is on the shelf now, and what was already sent on from this bill (the 'out' moves with a
    to_branch and this bill's note), so the same things are not sent twice. A line with no item, or a price-only item, has no shelf and
    no row. A CLOSED item has one: the bill put its things on the shelf all the same (owner, 23 Dec 2026: "no 208" -- ลูกปืน UCF208, closed
    because สระบุรี does not use it, bought for แก่งคอย). Pure."""
    by_id = {i["id"]: i for i in items}
    tag = send_tag(bill)
    rows: dict = {}
    for ln in lines:
        item = by_id.get(ln.get("item_id"))
        if not item or item.get("price_only"):
            continue
        factor = unit_factor(ln.get("unit"), item)
        r = rows.setdefault(item["id"], {"item_id": item["id"], "item_name": item["name"], "unit": item.get("unit"), "lines": [], "bill_qty": 0.0, "on_hand": 0.0, "sent": 0.0})
        r["lines"].append(ln.get("description"))
        r["bill_qty"] = None if factor is None or r["bill_qty"] is None else round(r["bill_qty"] + float(ln.get("quantity") or 0) * factor, 4)
    for m in moves:
        r = rows.get(m.get("item_id"))
        if not r:
            continue
        r["on_hand"] = round(r["on_hand"] + float(m.get("qty") or 0), 4)
        if m.get("to_branch") and bill.get("bill_no") and (m.get("notes") or "") == tag:
            r["sent"] = round(r["sent"] - float(m.get("qty") or 0), 4)
    return list(rows.values())


def _send_view(bill: dict, lines: list[dict], items: list[dict]) -> Optional[dict]:
    """What the bill's window needs for ส่งแก่งคอย, or None: not a stock bill, saved without รับของเข้าสต็อก, or before schema_v138."""
    from app import stock                                  # imports this module
    if (bill.get("purpose") or "stock") != "stock" or bill.get("receive_stock") is False or not stock.has_v138():
        return None
    ids = sorted({ln["item_id"] for ln in lines if ln.get("item_id")})
    moves = supabase.select_all("stock_moves", {"select": "item_id,qty,notes,to_branch", "item_id": f"in.({','.join(ids)})", "order": "id.asc"}) if ids else []
    return {"branches": list(stock.SEND_BRANCHES), "tag": send_tag(bill), "rows": send_rows(bill, lines, items, moves)}


def _vendor_names() -> dict:
    return {s["id"]: s["name"] for s in shops.snapshot()}


def list_bills(limit: int = 100) -> dict:
    if not (supabase.configured() and has_v16()):
        return {"ready": False, "bills": []}
    bills = supabase.select("purchase_bills", {"select": "id,vendor_id,vendor_name,bill_date,bill_no,branch,total,vat_mode,source,created_at,purchase_lines(count)"
                                               + (",purpose,machine_id,machine_model" if has_v30() else ""),
                                               "order": "bill_date.desc,created_at.desc", "limit": str(max(1, min(500, limit)))})
    names = _vendor_names()
    machines = {m["id"]: m["name"] for m in _machines()}
    return {"ready": True, "bills": [{**b, "vendor": names.get(b.get("vendor_id")) or b.get("vendor_name"), "purpose": b.get("purpose") or "stock",
                                      "machine_name": machines.get(b.get("machine_id")),
                                      "lines": (b.pop("purchase_lines", None) or [{"count": 0}])[0]["count"]} for b in bills], "purposes": PURPOSES}


def bill_detail(bill_id: str) -> dict:
    _require()
    _uuid_or_none(bill_id, "บิล")
    rows = supabase.select("purchase_bills", {"select": "*", "id": f"eq.{bill_id}"})
    if not rows:
        raise NotFound()
    b = rows[0]
    lines = supabase.select_all("purchase_lines", {"select": "*", "bill_id": f"eq.{bill_id}", "order": "line_number.asc"})
    atts = supabase.select_all("purchase_attachments", {"select": "*", "bill_id": f"eq.{bill_id}", "order": "sort_order.asc"})
    stock_items = supabase.select_all("stock_items", {"select": "id,name,unit,unit_sizes,price_only,active", "order": "name.asc"})
    items = {i["id"]: i["name"] for i in stock_items}
    machines = {m["id"]: m["name"] for m in _machines()}
    b.pop("extraction", None)
    got = supabase.select("stock_moves", {"select": "id", "purchase_line_id": f"in.({','.join(l['id'] for l in lines)})", "limit": "1"}) if lines else []
    return {**b, "vendor": _vendor_names().get(b.get("vendor_id")) or b.get("vendor_name"), "purpose": b.get("purpose") or "stock", "machine_name": machines.get(b.get("machine_id")),
            "received_stock": (b["receive_stock"] is not False) if "receive_stock" in b else bool(got),       # null (a bill from before): received when matched
            "lines": [{**ln, "item_name": items.get(ln.get("item_id")), "machine_name": machines.get(ln.get("machine_id"))} for ln in lines],
            "send": _send_view(b, lines, stock_items),
            "attachments": [{"id": a["id"], "mime_type": a["mime_type"], "url": supabase.public_url(a["storage_path"])} for a in atts]}


def item_prices(item_id: str) -> dict:
    """One item's prices: the latest and lowest, brand by brand and shop by shop, with the purchase history (for the stock item's page)."""
    _require()
    _uuid_or_none(item_id, "รายการ")
    rows = supabase.select_all("purchase_lines", {"select": "id,bill_id,description,quantity,unit,unit_cost,unit_cost_ex_vat,created_at," + ("brand," if has_v31() else "")
                                                  + "purchase_bills(bill_date,vendor_id,vendor_name,bill_no)", "item_id": f"eq.{item_id}", "order": "created_at.desc"})
    names = _vendor_names()
    flat = []
    for ln in rows:
        b = ln.pop("purchase_bills", None) or {}
        flat.append({**ln, "bill_date": b.get("bill_date"), "bill_no": b.get("bill_no"), "vendor": names.get(b.get("vendor_id")) or b.get("vendor_name"),
                     "purpose": b.get("purpose") or "stock"})
    flat.sort(key=lambda r: (str(r["bill_date"]), r.get("created_at") or ""), reverse=True)
    item = (supabase.select("stock_items", {"select": "*", "id": f"eq.{item_id}"}) or [{}])[0]
    flat = [to_stock_unit(r, item) for r in flat]                        # prices compared per shelf unit (1 ลัง = 20 แพ็ก)
    return {**price_stats(flat), "history": flat[:50]}


def machine_prices(machine_id: str) -> dict:
    """Every price and part known for one machine: its repair bills, the lines of other bills marked for it, and the reference parts lists of its model
    (those cost nothing: they are prices seen, not money spent). Newest first."""
    _require()
    _uuid_or_none(machine_id, "เครื่อง")
    machine = next((m for m in _machines() if m["id"] == machine_id), None)
    if not machine:
        raise NotFound()
    v30 = has_v30()
    cols = "id,vendor_id,vendor_name,bill_date,bill_no,total" + (",purpose,machine_id,machine_model" if v30 else "")
    bills = {b["id"]: b for b in supabase.select_all("purchase_bills", {"select": cols, "order": "bill_date.desc,id.asc"})}
    mine = {bid for bid, b in bills.items() if (b.get("purpose") == "repair" and b.get("machine_id") == machine_id)
            or (b.get("purpose") == "reference" and model_matches(machine, b.get("machine_model")))}
    lines = supabase.select_all("purchase_lines", {"select": "id,bill_id,line_number,description,quantity,unit,unit_cost,line_total,machine_id", "order": "line_number.asc"})
    names = _vendor_names()
    rows = []
    for ln in lines:
        b = bills.get(ln["bill_id"])
        if not b or not (ln["bill_id"] in mine or ln.get("machine_id") == machine_id):
            continue
        purpose = b.get("purpose") or "stock"
        rows.append({"bill_id": b["id"], "bill_date": b["bill_date"], "bill_no": b.get("bill_no"), "vendor": names.get(b.get("vendor_id")) or b.get("vendor_name"),
                     "purpose": purpose, "purpose_label": PURPOSES[purpose], "description": ln["description"], "quantity": ln.get("quantity"), "unit": ln.get("unit"),
                     "unit_cost": ln.get("unit_cost"), "line_total": ln.get("line_total"), "counts": purpose != "reference"})
    rows.sort(key=lambda r: (str(r["bill_date"]), r["description"]), reverse=True)
    spent = round(sum(float(r["line_total"] or 0) for r in rows if r["counts"]), 2)
    return {"machine": {"id": machine["id"], "name": machine["name"], "make": machine.get("make"), "model": machine.get("model")}, "rows": rows,
            "spent": spent, "bills": len({r["bill_id"] for r in rows}), "reference_lines": sum(1 for r in rows if not r["counts"]), "ready": v30}


def delete_bill(bill_id: str) -> None:
    _require()
    _uuid_or_none(bill_id, "บิล")
    from app import payables
    if payables.paid_by("purchase", bill_id):            # a paid bill: cancel the payment first, so nothing is paid twice
        raise InvalidPurchase("บิลนี้จ่ายแล้วในหน้าเจ้าหนี้ร้านค้า — ยกเลิกการจ่ายนั้นก่อน แล้วค่อยลบบิล")
    atts = supabase.select_all("purchase_attachments", {"select": "storage_path", "bill_id": f"eq.{bill_id}", "order": "sort_order.asc"})
    lines = supabase.select_all("purchase_lines", {"select": "id", "bill_id": f"eq.{bill_id}", "order": "line_number.asc"})
    if lines:                                                       # what this bill put on the shelf comes off again
        ids = {l["id"] for l in lines}
        gone = supabase.select_all("stock_moves", {"select": "id,item_id,kind,qty,move_date,purchase_line_id,created_at", "purchase_line_id": f"in.({','.join(ids)})", "order": "id.asc"})
        if gone:
            kept = [m for m in ledger.moves_of(m["item_id"] for m in gone) if m.get("purchase_line_id") not in ids]
            done = ledger.settle(kept, [{**m, "qty": -float(m["qty"])} for m in gone])       # later counts keep their numbers
            try:
                supabase.delete("stock_moves", {"purchase_line_id": f"in.({','.join(ids)})"})
            except Exception:
                ledger.undo(done)
                raise
    supabase.delete("purchase_bills", {"id": f"eq.{bill_id}"})
    supabase.storage_delete([a["storage_path"] for a in atts])


def link_line(line_id: str, data: dict) -> dict:
    """บิลซื้อของ › รอจับคู่: say which item a line is (or make a new item from it; it teaches the item the text), or that it is not a shelf
    part at all ({"not_stock": true}; false puts it back in the list). A line of a stock bill saved with รับของเข้าสต็อก, linked here, goes on the
    shelf too, from the bill's date (not a price-only or closed item); a count after that date keeps its number (app/ledger.py). Returns the
    lines still waiting."""
    _require()
    _uuid_or_none(line_id, "บรรทัด")
    rows = supabase.select("purchase_lines", {"select": "id,bill_id,description,unit,quantity,item_id", "id": f"eq.{line_id}"})
    if not rows:
        raise NotFound()
    ln = rows[0]
    if "not_stock" in data and "item_id" not in data and "new_item" not in data:
        flag = bool(data["not_stock"])
        if flag and ln.get("item_id"):
            raise InvalidPurchase("บรรทัดนี้จับคู่กับรายการในสต็อกแล้ว — แก้ที่บิลก่อน")
        supabase.update("purchase_lines", {"id": f"eq.{line_id}"}, {"not_stock": flag})
        return waiting_lines()
    items = items_with_aliases()
    if isinstance(data.get("new_item"), dict):
        name = _text(data["new_item"].get("name"), 120)
        if not name:
            raise InvalidPurchase("ใส่ชื่อรายการใหม่ด้วย")
        item_id = _create_item({"name": name, "unit": ln.get("unit"), "category": _text(data["new_item"].get("category"), 40) or None},
                               {i["name"].lower(): i["id"] for i in items})
    else:
        item_id = _uuid_or_none(data.get("item_id"), "รายการของ", {i["id"] for i in items})
    item = next((i for i in items if i["id"] == item_id), None)
    if item and unit_factor(ln.get("unit"), item) is None:                # ลัง on the bill, แพ็ก on the shelf: how many?
        per = _num(data.get("per_unit"), "จำนวนต่อหน่วย", maximum=MAX_QTY, allow_zero=False)
        if not per:
            raise InvalidPurchase(unit_question(ln.get("unit"), item))
        sizes = {**(item.get("unit_sizes") or {}), _text(ln.get("unit"), 20): int(per) if per == int(per) else per}
        supabase.update("stock_items", {"id": f"eq.{item_id}"}, {"unit_sizes": sizes})
        item = {**item, "unit_sizes": sizes}
        items = [item if i["id"] == item_id else i for i in items]
    supabase.update("purchase_lines", {"id": f"eq.{line_id}"}, {"item_id": item_id, "not_stock": False})
    if item_id:
        _learn(item_id, ln["description"], {a.lower() for i in items for a in i["aliases"]})
        if not ln.get("item_id"):
            _receive_late(ln, next((i for i in items if i["id"] == item_id), {"id": item_id}))
    return waiting_lines()


def late_receipt(line: dict, bill: dict, item: dict, moves: list[dict]) -> Optional[dict]:
    """The 'in' move a stock bill's line gets when it is matched to an item after the bill was saved, or None: not a stock bill, a bill saved
    without รับของเข้าสต็อก, no quantity, a price-only / inactive item, or the line already on the shelf. A count dated after the bill does
    not stop it: the caller has that count take the difference (app/ledger.py), so the count still shows what was counted. Pure."""
    if (bill.get("purpose") or "stock") != "stock" or bill.get("receive_stock") is False:
        return None
    if not line.get("quantity") or item.get("price_only") or item.get("active") is False:
        return None
    if any(m.get("purchase_line_id") == line["id"] for m in moves):
        return None
    return {"item_id": item["id"], "move_date": str(bill["bill_date"])[:10], "kind": "in", "qty": float(line["quantity"]) * (unit_factor(line.get("unit"), item) or 1),
            "purchase_line_id": line["id"],
            "notes": f"จากบิล {bill.get('bill_no') or ''}".strip()}


def _receive_late(line: dict, item: dict) -> None:
    bills = supabase.select("purchase_bills", {"select": "bill_date,bill_no,receive_stock" + (",purpose" if has_v30() else ""), "id": f"eq.{line['bill_id']}"})
    if not bills:
        return
    moves = ledger.moves_of([item["id"]])
    move = late_receipt(line, bills[0], item, moves)
    if move:
        done = ledger.settle(moves, [move])                   # a count after the bill's date keeps its number
        try:
            supabase.insert("stock_moves", [move])
        except Exception:
            ledger.undo(done)
            raise


def waiting_lines() -> dict:
    """รอจับคู่: the lines of stock bills not matched to a stock item and not marked "ไม่ใช่ของในสต็อก", newest first. A repair bill's and a
    reference list's lines never wait (owner, 2 Dec 2026)."""
    if not (supabase.configured() and has_v16()):
        return {"ready": False, "lines": []}
    rows = supabase.select_all("purchase_lines", {"select": "id,bill_id,description,quantity,unit,unit_cost,unit_cost_ex_vat,line_total,created_at,"
                                                  + ("product_code,suggestion," if has_v120() else "")
                                                  + "purchase_bills(bill_date,vendor_id,vendor_name,bill_no" + (",purpose" if has_v30() else "") + ")",
                                                  "item_id": "is.null", "not_stock": "is.false", "order": "created_at.desc"})
    names = _vendor_names()
    out = []
    for ln in rows:
        b = ln.pop("purchase_bills", None) or {}
        if (b.get("purpose") or "stock") != "stock":
            continue
        out.append({**ln, "bill_date": b.get("bill_date"), "bill_no": b.get("bill_no"), "vendor_id": b.get("vendor_id"),
                    "vendor": names.get(b.get("vendor_id")) or b.get("vendor_name")})
    out.sort(key=lambda r: (str(r["bill_date"]), r.get("created_at") or ""), reverse=True)
    if not has_v120():
        return {"ready": True, "lines": out, "suggest": False}
    from app import stock_suggest                          # imports app.stock, which imports this module
    return {"ready": True, "lines": stock_suggest.decorate(out, items_with_aliases()), "suggest": stock_suggest.available()}


def prices(q: str = "") -> dict:
    """Every item with what it cost where, and the lines not linked to an item yet."""
    if not (supabase.configured() and has_v16()):
        return {"ready": False, "items": [], "unlinked": []}
    lines = supabase.select_all("purchase_lines", {"select": "id,bill_id,description,item_id,not_stock,quantity,unit,unit_cost,unit_cost_ex_vat,created_at," + ("brand," if has_v31() else "")
                                                             + "purchase_bills(bill_date,vendor_id,vendor_name,bill_no" + (",purpose" if has_v30() else "") + ")",
                                                   "order": "created_at.desc"})
    names = _vendor_names()
    flat = []
    for ln in lines:
        b = ln.pop("purchase_bills", None) or {}
        flat.append({**ln, "bill_date": b.get("bill_date"), "bill_no": b.get("bill_no"), "vendor": names.get(b.get("vendor_id")) or b.get("vendor_name"),
                     "purpose": b.get("purpose") or "stock"})
    items = supabase.select_all("stock_items", {"select": "*", "order": "name.asc"})
    needle = _text(q, 80).lower()
    out = []
    for it in items:
        rows = [to_stock_unit(r, it) for r in flat if r["item_id"] == it["id"]]
        if needle and needle not in " ".join([it["name"], it.get("category") or "", it.get("spec") or ""] + [r["description"] for r in rows] + [r["vendor"] or "" for r in rows]).lower():
            continue
        out.append({**it, **price_stats(rows), "history": rows[:30]})
    # only a stock purchase's lines wait to be matched to a shelf item: a machine repair's (a motor rewound, a bearing changed by the
    # shop -- services) and a reference parts list's never go on the shelf (owner, 2 Dec 2026)
    unlinked = [r for r in flat if not r["item_id"] and not r.get("not_stock") and r["purpose"] == "stock" and (not needle or needle in f"{r['description']} {r['vendor'] or ''}".lower())]
    return {"ready": True, "items": out, "unlinked": unlinked[:200]}
