"""
The mechanics' stock room -- a first draft (the room is being renovated): the things kept (stock_items, the same list
the purchase bills link their lines to), and every move in or out (stock_moves). What is on the shelf is the sum of the
moves; nothing is stored twice.

  in     + received (by hand, or from a purchase bill when "รับเข้าสต็อก" is ticked)
  out    - taken for a job (optionally which machine)
  count  a stock-take: the move that brings the shelf to what was counted (so the history explains every change)

How the room is run -- three doors (owner, 3 Dec 2026): IN = saving a purchase bill (a part not known yet is created there); OUT = the one weekly
paper form ใบเบิกอะไหล่ประจำสัปดาห์ (ticks for parts, a "เหลือ" box for consumables), keyed once a week on one screen (key_sheet); a correction = a count
by the owner (the เหลือ boxes, ปรับยอด on one item, or นับทั้งห้อง: the whole room in one go, count_room). An item marked price_only ("เทียบราคาเท่านั้น") keeps its prices but is never on the shelf. Every item has ONE standard name, built from its parts:
    ชนิด + ยี่ห้อ + รุ่น + สเปค     e.g. "แมกเนติก Fuji SC-N8 220V", "โอเวอร์โหลด Mitsubishi TH-T25 18-26A"
(compose_name). The model code is the word a bill is matched by (spaces, dashes and capitals do not matter: SC-N2 = SCN2 = sc n2); where one model comes
in several ratings the word is a pair "TR-N2/3+12-18A" (both must be on the bill line).

Pure rules (clean_item, clean_move, on_hand) are unit-tested; the database calls are thin. Needs schema_v16.sql.
"""
import re
import time
import uuid
from datetime import date, timedelta
from typing import Optional

from app import ledger, supabase
from app.purchasing import NEEDS_V16, _machines, has_v16, items_with_aliases, parse_unit_sizes, price_stats, to_stock_unit, today_th

MAX_QTY = 1_000_000
MOVE_KINDS = ("in", "out", "count")
# The one store room is สระบุรี's; แก่งคอย keeps no stock yet (owner, 23 Dec 2026). What is bought for แก่งคอย is received here like the
# rest and leaves the shelf with an 'out' that says where it went (stock_moves.to_branch, schema_v138) -- "ส่งแก่งคอย", told apart from
# what สระบุรี's own machines used. The cost stays where the bill booked it.
SEND_BRANCHES = ("แก่งคอย",)
NEEDS_V138 = "ต้องรัน schema_v138.sql ใน Supabase ก่อน จึงจะบันทึกส่งแก่งคอยได้"
_probe138 = {"at": 0.0, "ok": False}


def has_v138() -> bool:
    """schema_v138.sql: where an 'out' went (stock_moves.to_branch)."""
    now = time.time()
    if now - _probe138["at"] < 30:
        return _probe138["ok"]
    try:
        supabase.select("stock_moves", {"select": "to_branch", "limit": "1"})
        ok = True
    except supabase.SupabaseError:
        ok = False
    _probe138.update(at=now, ok=ok)
    return ok
CODE_PREFIX = {"ไฟฟ้า": "E", "เชื่อม-ตัด": "W", "โซ่": "C", "น้ำยา-กาว": "G", "ท่อ-ประปา": "P", "สายพาน": "V", "ลูกปืน": "R", "น้ำมัน-จาระบี": "O"}      # the letter of an item's code by category (E012); other categories: X


class InvalidStock(ValueError):
    """User-fixable problem; str() is a Thai message safe to show."""


class NotFound(Exception):
    pass


class RoomChanged(Exception):
    """นับทั้งห้อง: the shelf in the records moved while the room was being counted; str() is a Thai message naming the items."""


class SheetExists(Exception):
    """The week was keyed already; str() is a Thai message saying which."""

    def __init__(self, sheets: list[dict]):
        def th(d):
            d = date.fromisoformat(str(d))
            return f"{d.day:02d}/{d.month:02d}/{d.year + 543}"
        super().__init__("สัปดาห์นี้คีย์ไปแล้ว: " + ", ".join(f"{th(s['week_from'])} – {th(s['week_to'])}" for s in sheets))
        self.sheets = sheets


def _text(value, limit: int) -> str:
    return re.sub(r"\s+", " ", str(value if value is not None else "")).strip()[:limit]


def _qty(value, what: str, *, allow_zero: bool) -> Optional[float]:
    if value is None or (isinstance(value, str) and not value.strip()):
        return None
    try:
        n = float(str(value).replace(",", "").strip())
    except ValueError:
        raise InvalidStock(f"{what}ต้องเป็นตัวเลข")
    if n < 0 or (n == 0 and not allow_zero) or n > MAX_QTY:
        raise InvalidStock(f"{what}ไม่ถูกต้อง")
    return n


def next_code(category, others: list[dict]) -> str:
    """The next free code of the category's letter: E001, E002 ... (the code is printed on the shelf label and the weekly sheet)."""
    prefix = CODE_PREFIX.get(category or "", "X")
    nums = [int(m.group(1)) for o in others for m in [re.fullmatch(prefix + r"(\d+)", (o.get("code") or "").upper())] if m]
    return f"{prefix}{max(nums, default=0) + 1:03d}"


BRAND_FREE_KINDS = ("สายพาน", "ลูกปืน", "ตลับลูกปืน")       # parts that interchange by size: belts and bearings are named by kind + size only (app/catalog.py)


def is_brand_free(kind) -> bool:
    return any(str(kind or "").strip().startswith(k) for k in BRAND_FREE_KINDS)


def compose_name(kind, brand, model, spec) -> str:
    """The standard name: ชนิด + ยี่ห้อ + รุ่น + สเปค, whichever are given, single-spaced. For a belt or a bearing it is ชนิด + รุ่น only: the brand and the spec
    (a B-29 is a B-29 from any maker) are kept as fields, not in the name."""
    if is_brand_free(kind):
        return _text(" ".join(p for p in (_text(kind, 60), _text(model, 60)) if p), 120)
    return _text(" ".join(p for p in (_text(kind, 60), _text(brand, 40), _text(model, 60), _text(spec, 200)) if p), 120)


def clean_item(data: dict, *, existing: Optional[dict] = None, others: list[dict]) -> dict:
    """A new item (existing=None) or the fields present in `data`. Names and words are unique across items.
    An item with a ชนิด gets its standard name from the parts (unless a name is typed); changing a part renames it."""
    creating = existing is None
    out: dict = {}
    for key, limit in (("kind", 60), ("brand", 40), ("model", 60), ("category", 40), ("unit", 20), ("spec", 200), ("location", 60), ("notes", 500), ("remark", 200)):
        if creating or key in data:
            out[key] = _text(data.get(key), limit) or None
    if creating or "code" in data:                                              # the short code on the shelf label and the weekly sheet
        code = _text(data.get("code"), 12).upper()
        if code and any((o.get("code") or "").upper() == code for o in others):
            raise InvalidStock(f"รหัส {code} มีรายการอื่นใช้อยู่แล้ว")
        out["code"] = code or (next_code(out.get("category"), others) if creating else None)
    if creating or "track_out" in data:                                          # False = a consumable: a "เหลือ" box on the weekly form, not ticks
        out["track_out"] = bool(data.get("track_out", True))
    if creating or "price_only" in data:                                         # True = เทียบราคาเท่านั้น: prices only, never on the shelf
        out["price_only"] = bool(data.get("price_only", False))
    final = {**(existing or {}), **out}
    composed = compose_name(final.get("kind"), final.get("brand"), final.get("model"), final.get("spec")) if final.get("kind") else ""
    typed = _text(data.get("name"), 120) if "name" in data else ""
    parts_changed = any(k in data for k in ("kind", "brand", "model", "spec"))
    if creating or "name" in data or (composed and parts_changed):
        name = typed or composed
        if not name:
            raise InvalidStock("ใส่ชื่อรายการด้วย")
        if any(o["name"].lower() == name.lower() for o in others):
            raise InvalidStock(f"มีรายการชื่อ “{name}” อยู่แล้ว")
        out["name"] = name
    if "unit_sizes" in data:                                                     # "ลัง=20": the bill's bigger units (app/purchasing.unit_factor)
        try:
            out["unit_sizes"] = parse_unit_sizes(data.get("unit_sizes"))
        except ValueError as exc:
            raise InvalidStock(str(exc))
    if creating or "min_qty" in data:
        out["min_qty"] = _qty(data.get("min_qty"), "จำนวนขั้นต่ำ", allow_zero=True)
    if "active" in data:
        out["active"] = bool(data["active"])
    if creating and "aliases" not in data and out.get("model"):                 # the model code is what a bill names it by
        if out["model"].lower() not in {a.lower() for o in others for a in o.get("aliases", [])}:
            out["aliases"] = [out["model"]]
    if "aliases" in data or "aliases" in out:
        raw = data.get("aliases", out.get("aliases"))
        if not isinstance(raw, list):
            raise InvalidStock("คำที่ใช้เรียกไม่ถูกต้อง")
        taken = {a.lower(): o["name"] for o in others for a in o.get("aliases", [])}
        words, seen = [], set()
        for w in raw:
            word = _text(w, 120)
            if not word or word.lower() in seen:
                continue
            if word.lower() in taken:
                raise InvalidStock(f"คำว่า “{word}” เป็นของ “{taken[word.lower()]}” อยู่แล้ว")
            seen.add(word.lower())
            words.append(word)
        out["aliases"] = words[:50]
    return out


def clean_move(data: dict, *, today: date, items: set, machines: set) -> dict:
    kind = data.get("kind")
    if kind not in MOVE_KINDS:
        raise InvalidStock("เลือกว่ารับเข้า เบิกออก หรือนับสต็อก")
    try:
        item_id = str(uuid.UUID(str(data.get("item_id"))))
    except ValueError:
        raise InvalidStock("ไม่พบรายการนี้")
    if item_id not in items:
        raise InvalidStock("ไม่พบรายการนี้")
    try:
        d = date.fromisoformat(str(data.get("move_date") or today.isoformat()))
    except ValueError:
        raise InvalidStock("วันที่ไม่ถูกต้อง")
    if d > today + timedelta(days=1) or d.year >= 2400:
        raise InvalidStock("วันที่ไม่ถูกต้อง")
    if kind == "count":
        counted = _qty(data.get("qty"), "จำนวนที่นับได้", allow_zero=True)
        if counted is None:
            raise InvalidStock("ใส่จำนวนที่นับได้")
        qty = None
    else:
        n = _qty(data.get("qty"), "จำนวน", allow_zero=False)
        if n is None:
            raise InvalidStock("ใส่จำนวนด้วย")
        qty = n if kind == "in" else -n
    machine_id = data.get("machine_id") or None
    if machine_id and machine_id not in machines:
        raise InvalidStock("ไม่พบเครื่องนี้")
    row = {"item_id": item_id, "move_date": d.isoformat(), "kind": kind, "qty": qty, "machine_id": machine_id, "notes": _text(data.get("notes"), 300) or None}
    to_branch = _text(data.get("to_branch"), 40) or None
    if to_branch:                                             # ส่งแก่งคอย: an 'out' that left for the other branch (the key is only written then)
        if kind != "out" or to_branch not in SEND_BRANCHES:
            raise InvalidStock("ส่งไปสาขาอื่นได้เฉพาะการเบิกออก ไปสาขาที่ยังไม่มีห้องอะไหล่")
        row["to_branch"] = to_branch
    if kind == "count":
        row["counted"] = counted                              # the caller turns it into the change as of the count's date
    return row


def clean_batch(data: dict, *, today: date, items: set, machines: set) -> list[dict]:
    """The weekly list: {kind: out|in, move_date, notes, rows: [{item_id, qty, machine_id, notes}]} -> the moves to write (blank rows skipped).
    All or nothing: the first bad row is named by its number and nothing is written."""
    kind = data.get("kind") or "out"
    if kind not in ("in", "out"):
        raise InvalidStock("เลือกว่ารับเข้าหรือเบิกออก")
    raw = data.get("rows")
    if not isinstance(raw, list):
        raise InvalidStock("ไม่มีรายการให้บันทึก")
    moves = []
    for n, r in enumerate(raw, 1):
        r = r if isinstance(r, dict) else {}
        if not r.get("item_id") and str(r.get("qty") if r.get("qty") is not None else "").strip() == "":
            continue
        try:
            moves.append(clean_move({"kind": kind, "move_date": data.get("move_date"), "item_id": r.get("item_id"), "qty": r.get("qty"), "machine_id": r.get("machine_id"),
                                     "notes": r.get("notes") or data.get("notes"), "to_branch": data.get("to_branch")}, today=today, items=items, machines=machines))
        except InvalidStock as exc:
            raise InvalidStock(f"แถวที่ {n}: {exc}")
    if not moves:
        raise InvalidStock("ไม่มีรายการให้บันทึก")
    return moves


def on_hand(moves: list[dict], *, until: Optional[str] = None) -> dict:
    """item id -> what is on the shelf (until = an ISO date: only the moves dated on or before it)."""
    out: dict = {}
    for m in moves:
        if until and str(m.get("move_date") or "") > until:
            continue
        out[m["item_id"]] = round(out.get(m["item_id"], 0) + float(m["qty"]), 4)
    return out


def stocked(item: dict) -> bool:
    """On the shelf, the paper form and ต้องสั่ง: an active item that is not price-only."""
    return item.get("active") is not False and not item.get("price_only")


def needs_order(item: dict, qty: float) -> bool:
    """ต้องสั่ง: below its minimum (owner, 6 Dec 2026: "should be when it's below, not when it's equal" -- 12 of a minimum of 12 is enough);
    an item with no minimum when it has run out. A minimum of 0 = never ordered."""
    if not stocked(item):
        return False
    m = item.get("min_qty")
    if m is None:
        return qty <= 0
    return float(m) > 0 and qty < float(m)


def usual_vendor(rows: list[dict]) -> Optional[str]:
    """The shop an item is usually bought at: the most purchases, a tie goes to the latest. rows = its purchase lines, newest first."""
    count: dict = {}
    for r in rows:
        if r.get("vendor"):
            count[r["vendor"]] = count.get(r["vendor"], 0) + 1
    if not count:
        return None
    best = max(count.values())
    return next(r["vendor"] for r in rows if r.get("vendor") and count[r["vendor"]] == best)


SHEET_MAX_DAYS = 31


def clean_sheet(data: dict, *, today: date, items: dict) -> tuple[dict, list[dict]]:
    """One keyed weekly paper form: {week_from, week_to, mechanic, rows: [{item_id, out, left}]} -> (the sheet row, its moves).
    `out` = the ticks counted (a part taken out, blank = none), `left` = the "เหลือ" box (a count; blank = not counted, nothing written).
    Every move is dated the week's end. A count's qty is filled in later (it depends on the shelf on that day: key_sheet). All or nothing:
    the first bad row is named by its code and name and nothing is written."""
    try:
        d_from = date.fromisoformat(str(data.get("week_from") or ""))
        d_to = date.fromisoformat(str(data.get("week_to") or ""))
    except ValueError:
        raise InvalidStock("ใส่สัปดาห์ (วันแรก – วันสุดท้าย) ให้ครบ")
    if d_from > d_to:
        raise InvalidStock("วันแรกของสัปดาห์ต้องไม่หลังวันสุดท้าย")
    if d_to > today + timedelta(days=1) or d_to.year >= 2400:
        raise InvalidStock("วันสุดท้ายของสัปดาห์ยังมาไม่ถึง")
    if (d_to - d_from).days >= SHEET_MAX_DAYS:
        raise InvalidStock(f"ใบหนึ่งได้ไม่เกิน {SHEET_MAX_DAYS} วัน")
    raw = data.get("rows")
    if not isinstance(raw, list):
        raise InvalidStock("ไม่มีรายการให้บันทึก")
    note = f"ใบเบิก {d_from.strftime('%d/%m')}–{d_to.strftime('%d/%m')}/{d_to.year + 543}"
    moves, seen = [], set()
    for r in raw:
        r = r if isinstance(r, dict) else {}
        blank = lambda v: v is None or str(v).strip() == ""
        if blank(r.get("out")) and blank(r.get("left")):
            continue
        item = items.get(str(r.get("item_id") or ""))
        label = f"{item.get('code') or ''} {item['name']}".strip() if item else "แถวหนึ่ง"
        try:
            if item is None:
                raise InvalidStock("ไม่พบรายการนี้")
            if not stocked(item):
                raise InvalidStock("รายการนี้ไม่ได้เก็บสต็อกแล้ว")
            if item["id"] in seen:
                raise InvalidStock("ใส่ซ้ำสองแถว")
            seen.add(item["id"])
            out_qty = _qty(r.get("out"), "จำนวนที่เบิก", allow_zero=True)
            left = _qty(r.get("left"), "จำนวนที่เหลือ", allow_zero=True)
        except InvalidStock as exc:
            raise InvalidStock(f"{label}: {exc}")
        if out_qty:
            moves.append({"item_id": item["id"], "move_date": d_to.isoformat(), "kind": "out", "qty": -out_qty, "notes": note})
        if left is not None:
            moves.append({"item_id": item["id"], "move_date": d_to.isoformat(), "kind": "count", "qty": None, "counted": left, "notes": note + " (เหลือ)"})
    if not moves:
        raise InvalidStock("ยังไม่ได้ใส่จำนวนเลยสักแถว")
    sheet = {"week_from": d_from.isoformat(), "week_to": d_to.isoformat(), "mechanic": _text(data.get("mechanic"), 60) or None,
             "notes": _text(data.get("notes"), 300) or None}
    return sheet, moves


# ------------------------------------------------------------------ นับทั้งห้อง: the whole room counted in one go
ROOM_NOTE = "นับทั้งห้อง"                                     # every move of a room count starts its note with this (overview finds the last one by it)


def clean_room(data: dict, *, today: date, items: dict, have: dict) -> tuple[list[dict], list[dict]]:
    """นับทั้งห้อง (owner, 23 Dec 2026: "only write those that don't match, counting the whole room would be tedious" -- one button for the
    whole room): {move_date, counter, rows: [{item_id, counted}], rest_match, seen: {item id: the quantity the page showed}} ->
    (the count moves, the stocked items left unchecked).

    A row typed = that item counted at that number (0 = none there; blank rows are skipped). With rest_match every other stocked item is
    written as a count that MATCHED (the change is 0: the quantity is kept, never zeroed, and the history shows the shelf was checked that
    day). Without it only the typed rows are written and the rest stay unchecked. Never written as matching:
      - an item the records show below nothing (nothing can match a minus: it must be counted, and is named until it is);
      - an item the page did not show (added while the room was being counted).
    `have` = the shelf on the count's date. An untyped item whose shelf is no longer what the page showed refuses the whole save
    (RoomChanged): "it matches" was said about another number. All or nothing: a bad row is named by its code and name."""
    try:
        d = date.fromisoformat(str(data.get("move_date") or today.isoformat()))
    except ValueError:
        raise InvalidStock("วันที่นับไม่ถูกต้อง")
    if d > today or d.year >= 2400:
        raise InvalidStock("วันที่นับยังมาไม่ถึง")
    raw = data.get("rows")
    if not isinstance(raw, list):
        raise InvalidStock("ไม่มีรายการให้บันทึก")
    seen = data.get("seen") if isinstance(data.get("seen"), dict) else {}
    counter = _text(data.get("counter"), 60)
    note = f"{ROOM_NOTE} {d.day:02d}/{d.month:02d}/{d.year + 543}" + (f" ({counter})" if counter else "")
    move = lambda item_id, counted: {"item_id": item_id, "move_date": d.isoformat(), "kind": "count", "qty": None, "counted": counted, "notes": note}
    moves, typed = [], set()
    for r in raw:
        r = r if isinstance(r, dict) else {}
        if r.get("counted") is None or str(r.get("counted")).strip() == "":
            continue
        item = items.get(str(r.get("item_id") or ""))
        label = f"{item.get('code') or ''} {item['name']}".strip() if item else "แถวหนึ่ง"
        try:
            if item is None:
                raise InvalidStock("ไม่พบรายการนี้")
            if not stocked(item):
                raise InvalidStock("รายการนี้ไม่ได้เก็บสต็อกแล้ว")
            if item["id"] in typed:
                raise InvalidStock("ใส่ซ้ำสองแถว")
            counted = _qty(r.get("counted"), "จำนวนที่นับได้", allow_zero=True)
        except InvalidStock as exc:
            raise InvalidStock(f"{label}: {exc}")
        typed.add(item["id"])
        moves.append(move(item["id"], counted))
    rest = [i for i in items.values() if stocked(i) and i["id"] not in typed]
    if not data.get("rest_match"):
        if not moves:
            raise InvalidStock("ยังไม่ได้ใส่จำนวนเลยสักแถว")
        return moves, rest
    moved, left = [], []
    for i in rest:
        qty = round(float(have.get(i["id"], 0)), 4)
        if i["id"] not in seen or qty < 0:
            left.append(i)
            continue
        try:
            shown = round(float(seen[i["id"]]), 4)
        except (TypeError, ValueError):
            left.append(i)
            continue
        if shown != qty:
            moved.append(f"{(i.get('code') or '')} {i['name']}".strip() + f" ({shown:g} → {qty:g})")
            continue
        moves.append(move(i["id"], qty))
    if moved:
        raise RoomChanged("ยอดในระบบเปลี่ยนระหว่างที่นับ: " + ", ".join(sorted(moved)[:12]) + (f" และอีก {len(moved) - 12} รายการ" if len(moved) > 12 else "")
                          + " — หน้าจอโหลดยอดใหม่แล้ว ดูรายการเหล่านี้อีกครั้ง")
    if not moves:
        raise InvalidStock("ไม่มีรายการให้บันทึก")
    return moves, left


def last_room_count(rows: list[dict]) -> Optional[dict]:
    """The latest นับทั้งห้อง from its moves (newest first): {date, checked, differ}."""
    if not rows:
        return None
    day = max(str(r.get("move_date") or "")[:10] for r in rows)
    mine = [r for r in rows if str(r.get("move_date") or "")[:10] == day]
    return {"date": day, "checked": len({r["item_id"] for r in mine}), "differ": len({r["item_id"] for r in mine if float(r.get("qty") or 0)})}


def overlapping(sheets: list[dict], week_from: str, week_to: str) -> list[dict]:
    """The keyed sheets whose week shares a day with this one."""
    return [s for s in sheets if str(s["week_from"]) <= week_to and str(s["week_to"]) >= week_from]


# ------------------------------------------------------------------ database
def _require() -> None:
    if not has_v16():
        raise InvalidStock(NEEDS_V16)


def _moves() -> list[dict]:
    return supabase.select_all("stock_moves", {"select": "id,item_id,kind,qty,move_date,sheet_id,purchase_line_id,created_at", "order": "id.asc"})


def _sheets() -> list[dict]:
    return supabase.select_all("stock_sheets", {"select": "id,week_from,week_to,mechanic,created_at", "order": "week_to.desc,created_at.desc"})


def overview() -> dict:
    if not (supabase.configured() and has_v16()):
        return {"ready": False, "items": [], "machines": [], "sheets": []}
    items, moves, lines, machines, sheets, room = supabase.parallel(
        items_with_aliases, _moves,
        lambda: supabase.select_all("purchase_lines", {"select": "item_id,unit_cost,unit_cost_ex_vat,quantity,unit,bill_id,created_at,purchase_bills(bill_date,vendor_name,vendor_id)",
                                                      "item_id": "not.is.null", "order": "created_at.desc"}),
        _machines, _sheets, _room_moves)
    have = on_hand(moves)
    from app import shops
    names = {s["id"]: s["name"] for s in shops._load()}
    by: dict = {}
    for ln in lines:
        b = ln.pop("purchase_bills", None) or {}
        by.setdefault(ln["item_id"], []).append({**ln, "bill_date": b.get("bill_date"), "vendor": names.get(b.get("vendor_id")) or b.get("vendor_name")})
    out = []
    for it in items:
        rows = [to_stock_unit(r, it) for r in by.get(it["id"], [])]       # per shelf unit (1 ลัง = 20 แพ็ก)
        stats = price_stats(rows)
        qty = have.get(it["id"], 0)
        out.append({**it, "on_hand": qty, "low": needs_order(it, qty), "stocked": stocked(it), "last": stats["last"], "lowest": stats["lowest"],
                    "usual_vendor": usual_vendor(rows)})
    counts: dict = {}
    for m in moves:
        if m.get("sheet_id"):
            counts[m["sheet_id"]] = counts.get(m["sheet_id"], 0) + 1
    return {"ready": True, "items": out, "machines": machines, "today": today_th().isoformat(), "send_branches": list(SEND_BRANCHES) if has_v138() else [],
            "sheets": [{**s, "moves": counts.get(s["id"], 0)} for s in sheets[:8]], "room_count": last_room_count(room)}


def create_item(data: dict) -> dict:
    _require()
    items = items_with_aliases()
    values = clean_item(data, others=items)
    aliases = values.pop("aliases", [])
    row = supabase.insert("stock_items", [values])[0]
    if aliases:
        supabase.insert("stock_item_aliases", [{"item_id": row["id"], "alias": a} for a in aliases])
    return overview()


def create_items_batch(data: dict) -> dict:
    """Several new items at once: {category, rows: [{kind, brand, model, spec, unit, qty}]}. Blank rows are skipped; every row is checked first (names and
    bill words must be unique across the list too) and the first bad one is named by its number, with nothing written. `qty` is the count to start from."""
    _require()
    raw = data.get("rows")
    if not isinstance(raw, list):
        raise InvalidStock("ไม่มีรายการให้บันทึก")
    category = _text(data.get("category"), 40)
    others = items_with_aliases()
    cleaned = []
    for n, r in enumerate(raw, 1):
        r = r if isinstance(r, dict) else {}
        if not any(_text(r.get(k), 200) for k in ("kind", "brand", "model", "spec", "name")):
            continue
        try:
            v = clean_item({**r, **({"category": category} if category and not _text(r.get("category"), 40) else {})}, others=others)
            qty = _qty(r.get("qty"), "จำนวน", allow_zero=True)
        except InvalidStock as exc:
            raise InvalidStock(f"แถวที่ {n}: {exc}")
        aliases = v.pop("aliases", [])
        others = others + [{**v, "aliases": aliases}]
        cleaned.append((v, aliases, qty))
    if not cleaned:
        raise InvalidStock("ไม่มีรายการให้บันทึก")
    today = today_th().isoformat()
    created_ids = []
    try:
        for v, aliases, qty in cleaned:
            row = supabase.insert("stock_items", [v])[0]
            created_ids.append(row["id"])
            if aliases:
                supabase.insert("stock_item_aliases", [{"item_id": row["id"], "alias": a} for a in aliases])
            if qty and not v.get("price_only"):
                supabase.insert("stock_moves", [{"item_id": row["id"], "move_date": today, "kind": "count", "qty": qty, "notes": "ยอดเริ่มต้น"}])
    except Exception:                                         # all or nothing: a retry starts clean (aliases and the opening count go with the item)
        if created_ids:
            supabase.delete("stock_items", {"id": f"in.({','.join(created_ids)})"})
        raise
    out = overview()
    out["created"] = len(cleaned)
    out["created_ids"] = created_ids
    return out


def update_item(item_id: str, data: dict) -> dict:
    _require()
    items = items_with_aliases()
    existing = next((i for i in items if i["id"] == item_id), None)
    if existing is None:
        raise NotFound()
    values = clean_item(data, existing=existing, others=[i for i in items if i["id"] != item_id])
    aliases = values.pop("aliases", None)
    if values:
        supabase.update("stock_items", {"id": f"eq.{item_id}"}, values)
    if aliases is not None:
        supabase.delete("stock_item_aliases", {"item_id": f"eq.{item_id}"})
        if aliases:
            supabase.insert("stock_item_aliases", [{"item_id": item_id, "alias": a} for a in aliases])
    return overview()


def add_move(data: dict) -> dict:
    """ปรับยอด on one item: นับได้จริง (count) / รับเข้า (in) / เบิกออก (out). A price-only item has no shelf."""
    _require()
    rows = supabase.select_all("stock_items", {"select": "id,price_only", "order": "id.asc"})
    items = {i["id"] for i in rows}
    try:                                                      # one spelling of the id for every lookup below (clean_move normalises it too)
        item_id = str(uuid.UUID(str(data.get("item_id"))))
    except ValueError:
        raise InvalidStock("ไม่พบรายการนี้")
    data = {**data, "item_id": item_id}
    if any(i["id"] == item_id and i.get("price_only") for i in rows):
        raise InvalidStock("รายการนี้ตั้งเป็น “เทียบราคาเท่านั้น” — ไม่มียอดในสต็อก")
    mine = ledger.moves_of([item_id]) if item_id in items else []
    row = clean_move(data, today=today_th(), items=items, machines={m["id"] for m in _machines()})
    if row.get("to_branch") and not has_v138():
        raise InvalidStock(NEEDS_V138)
    if row["kind"] == "count":                                # the shelf as of the count's own date, not today's total
        row["qty"] = round(row.pop("counted") - on_hand(mine, until=row["move_date"]).get(item_id, 0), 4)
    done = ledger.settle(mine, [row])                         # a back-dated move: the next count after it keeps its number
    try:
        supabase.insert("stock_moves", [row])                 # a count that matched is kept too (qty 0): it shows the shelf was checked
    except Exception:
        ledger.undo(done)
        raise
    return overview()


def add_moves_batch(data: dict) -> dict:
    """Write the weekly out-list (or an in-list) in one go. `negative` names the items that now show less than nothing on the shelf, so a missing
    opening count or a wrong quantity is noticed -- the moves are still written (the paper is the truth, the records catch up)."""
    _require()
    items = {i["id"]: i for i in items_with_aliases()}
    moves = clean_batch(data, today=today_th(), items=set(items), machines={m["id"] for m in _machines()})
    if any(m.get("to_branch") for m in moves) and not has_v138():
        raise InvalidStock(NEEDS_V138)
    done = ledger.settle(_moves(), moves)                     # back-dated: the next count after each keeps its number
    try:
        supabase.insert("stock_moves", moves)
    except Exception:
        ledger.undo(done)
        raise
    have = on_hand(_moves())
    out = overview()
    out["negative"] = sorted(items[i]["name"] for i in {m["item_id"] for m in moves} if have.get(i, 0) < 0)
    out["written"] = len(moves)
    return out


def key_sheet(data: dict) -> dict:
    """คีย์ใบเบิก: write one weekly paper form -- 'out' for the ticks, 'count' for the เหลือ boxes, all dated the week's end, in one go.
    A count brings the shelf to the number written as of the week's end. A week keyed late (after a later week or a ปรับยอด was saved) or a
    sheet replaced: the first count after the week takes the difference, so it still shows what was counted then (app/ledger.py). A week that
    shares a day with a sheet keyed before is refused (409, the page asks first); with replace=true those sheets' moves are taken out and this
    one put in instead -- the new sheet is written first and the old ones deleted after, so a failure never leaves the week empty."""
    _require()
    items = {i["id"]: i for i in items_with_aliases()}
    sheet, moves = clean_sheet(data, today=today_th(), items=items)
    old = overlapping(_sheets(), sheet["week_from"], sheet["week_to"])
    if old and not data.get("replace"):
        raise SheetExists(old)
    old_ids = {s["id"] for s in old}
    every = _moves()
    removed = [m for m in every if m.get("sheet_id") in old_ids]
    kept = [m for m in every if m.get("sheet_id") not in old_ids]
    adjust = ledger.reanchor(kept, [{**m, "qty": -float(m["qty"])} for m in removed])          # 1. the replaced sheet's moves come out
    kept = ledger.applied(kept, adjust)
    ticks = [m for m in moves if m["kind"] != "count"]
    step = ledger.reanchor(kept, ticks)                       # 2. the ticks go in (a count already on week_to takes them: it is that day's word)
    adjust.update(step)
    kept = ledger.applied(kept, step)
    have = on_hand(kept + ticks, until=sheet["week_to"])      # the shelf at the week's end with this sheet's ticks in
    rows = []
    for m in moves:
        if m["kind"] == "count":                              # a count that matched is kept (qty 0): the shelf was checked that day
            m["qty"] = round(m.pop("counted") - have.get(m["item_id"], 0), 4)
        rows.append(m)
    adjust.update(ledger.reanchor(kept, [m for m in rows if m["kind"] == "count"]))        # 3. its counts are the latest word (a later day's count takes them)
    new = supabase.insert("stock_sheets", [sheet])[0]
    done: list = []
    try:
        if rows:
            supabase.insert("stock_moves", [{**m, "sheet_id": new["id"]} for m in rows])
        done = ledger.write(every, adjust)
    except Exception:
        supabase.delete("stock_sheets", {"id": f"eq.{new['id']}"})                            # its moves go with it
        raise
    if old_ids:
        try:
            supabase.delete("stock_sheets", {"id": f"in.({','.join(old_ids)})"})          # their moves go with them (on delete cascade)
        except Exception:
            ledger.undo(done)
            supabase.delete("stock_sheets", {"id": f"eq.{new['id']}"})
            raise
    have = on_hand(_moves())
    out = overview()
    out["written"] = len(rows)
    out["negative"] = sorted(items[i]["name"] for i in {m["item_id"] for m in rows} if have.get(i, 0) < 0)
    return out


def _room_moves() -> list[dict]:
    """The moves of the room counts, newest first (enough for the latest count: a room is a few hundred items)."""
    return supabase.select("stock_moves", {"select": "item_id,qty,move_date", "notes": f"like.{ROOM_NOTE}*", "order": "move_date.desc,created_at.desc", "limit": "1000"})


def room_shelf(day) -> dict:
    """นับทั้งห้อง: what the records say is on the shelf on the count's date -- {date, have: {item id: qty}} (today when no date is given)."""
    _require()
    today = today_th()
    try:
        d = date.fromisoformat(str(day or today.isoformat()))
    except ValueError:
        raise InvalidStock("วันที่นับไม่ถูกต้อง")
    if d > today:
        raise InvalidStock("วันที่นับยังมาไม่ถึง")
    return {"date": d.isoformat(), "have": on_hand(_moves(), until=d.isoformat())}


def count_room(data: dict) -> dict:
    """นับทั้งห้อง: write the whole room's count in one go (clean_room) -- a count per typed item, and with rest_match a count that matched
    for every other one. Each is against the shelf on the count's own date, like ปรับยอด › นับได้จริง; a count dated before a later one
    leaves that later count showing what was counted then (app/ledger.py)."""
    _require()
    items = {i["id"]: i for i in items_with_aliases()}
    every = _moves()
    today = today_th()
    try:
        day = date.fromisoformat(str(data.get("move_date") or today.isoformat())).isoformat()
    except ValueError:
        raise InvalidStock("วันที่นับไม่ถูกต้อง")
    have = on_hand(every, until=day)
    rows, left = clean_room(data, today=today, items=items, have=have)
    for m in rows:                                             # a count that matched is kept too (qty 0): it shows the shelf was checked
        m["qty"] = round(m.pop("counted") - have.get(m["item_id"], 0), 4)
    done = ledger.settle(every, rows)                         # back-dated: a count saved for a later day keeps its number
    try:
        supabase.insert("stock_moves", rows)
    except Exception:
        ledger.undo(done)
        raise
    out = overview()
    out["written"] = len(rows)
    out["differ"] = sum(1 for m in rows if m["qty"])
    out["left"] = sorted(f"{(i.get('code') or '')} {i['name']}".strip() for i in left) if data.get("rest_match") else []
    return out


def item_moves(item_id: str) -> list[dict]:
    _require()
    try:
        uuid.UUID(item_id)
    except ValueError:
        raise NotFound()
    rows = supabase.select_all("stock_moves", {"select": "*", "item_id": f"eq.{item_id}", "order": "move_date.desc,created_at.desc"})
    machines = {m["id"]: m["name"] for m in _machines()}
    return [{**r, "machine_name": machines.get(r.get("machine_id"))} for r in rows]


def delete_move(move_id: str) -> None:
    _require()
    try:
        uuid.UUID(move_id)
    except ValueError:
        raise NotFound()
    rows = supabase.select("stock_moves", {"select": "id,item_id,kind,qty,move_date,created_at", "id": f"eq.{move_id}"})
    if not rows:
        raise NotFound()
    gone = rows[0]
    rest = [m for m in ledger.moves_of([gone["item_id"]]) if m["id"] != move_id]
    done = ledger.settle(rest, [{**gone, "qty": -float(gone["qty"])}])          # the next count after it keeps its number
    try:
        supabase.delete("stock_moves", {"id": f"eq.{move_id}"})
    except Exception:
        ledger.undo(done)
        raise
