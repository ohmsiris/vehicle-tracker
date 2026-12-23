"""
รอจับคู่ suggests (owner, 16 Dec 2026): "I don't like the way I have to fill in the boxes for each item, it gets confusing and there are lots
of naming structures to remember." So every waiting line of a stock bill (บิลซื้อของ › รอจับคู่) gets ONE suggestion, and the owner only presses ✓:

    match       the stock item it is                           -> linked to it (the line's text is learned, as by hand)
    new         a new item, already named the standard way    -> the item is made (ชนิด + ยี่ห้อ + รุ่น + สเปค, app/stock.compose_name), then linked
                ("แมกเนติก Schneider LC1D25M7 220V")
    not_stock   labour, a pipe fitting used up on the job ... -> "ไม่ใช่ของในสต็อก"

Nothing changes until he presses ✓ (an AI read stays pending until the owner confirms it). He can type over the whole name in one box
(parse_name splits it back into the parts), pick another item, or say it is not stock.

Where the brand comes from, in this order, and the page says which (BRAND_FROM):
  1. the bill says it ("ลูกปืน SKF 6309")                     bill
  2. the model code belongs to one maker (LC1-D, LRD = Schneider) code
  3. this shop's lines he already confirmed were that brand        shop
  4. otherwise it is NOT guessed: ไม่ทราบยี่ห้อ, a few brands to pick from, and no ✓ until one is picked.

One AI call per shop's waiting lines (the stock list, the shop's confirmed lines and the owner's earlier "not stock" lines go with it).
The suggestion is kept on the line (purchase_lines.suggestion, schema_v120.sql). Pure parts (finalize, decorate, parse_name) are unit-tested.
"""
import json
import logging
import re
import threading
from datetime import datetime, timezone
from typing import Optional

from app import purchasing, supabase
from app.config import settings
from app.purchasing import InvalidPurchase, NotFound, _uuid_or_none, detect_brand, items_with_aliases, line_text, match_item, unit_factor
from app.stock import clean_item, compose_name, is_brand_free

logger = logging.getLogger("vehicle_tracker.stock_suggest")

MODEL = "claude-opus-5-5"          # part numbers and makers' code systems: the most capable model (one call per shop, a few times a week)
MAX_LINES_PER_CALL = 25
MAX_ATTEMPTS = 2

BRAND_FROM = {"bill": "ยี่ห้อ: เขียนในบิล", "code": "ยี่ห้อ: ดูจากรหัสรุ่น", "shop": "ยี่ห้อ: ร้านนี้ขายยี่ห้อนี้ประจำ", "owner": "ยี่ห้อ: เลือกเอง", "none": ""}
NOT_STOCK = {"labour": "ค่าแรง / งานซ่อม", "fitting": "ข้อต่อท่อ วาล์ว ใช้หมดในงาน", "tool": "เครื่องมือ", "consumable": "ของใช้หมดในงาน",
             "service": "ค่าขนส่ง / บริการ", "other": "ไม่ใช่อะไหล่เก็บชั้น"}

_busy: set = set()                 # line ids being suggested right now (the page and the after-save thread must not both ask)
_busy_lock = threading.Lock()


def available() -> bool:
    return bool(settings.anthropic_api_key)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _t(value, limit: int = 120) -> str:
    return re.sub(r"\s+", " ", str(value if value is not None else "")).strip()[:limit]


# ------------------------------------------------------------------ the AI's answer
OUTPUT_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "properties": {
        "lines": {
            "type": "array",
            "description": "Exactly one entry per input line.",
            "items": {
                "type": "object",
                "additionalProperties": False,
                "properties": {
                    "line": {"type": "integer", "description": "The line number from the input list."},
                    "is": {"type": "string", "description": "Plain English: what this physically is, with maker and part number if known. Decide this FIRST."},
                    "action": {"type": "string", "enum": ["match", "new", "not_stock"]},
                    "match": {"type": "integer", "description": "action=match: the number (#) of the stock item. 0 otherwise."},
                    "kind": {"type": "string", "description": "action=new: ชนิด, reusing an existing kind word exactly where one fits. \"\" otherwise."},
                    "brand": {"type": "string", "description": "action=new: the maker, spelled as in the stock list (Schneider, Fuji, SKF ...). \"\" when unknown."},
                    "model": {"type": "string", "description": "action=new: the maker's catalogue code, written the way the maker writes it (LC1D25M7, LRD21, 6309-2RS1). \"\" if none."},
                    "spec": {"type": "string", "description": "action=new: the rating that tells it apart (220V, 12-18A, 1NO+1NC). \"\" if not needed."},
                    "category": {"type": "string", "description": "action=new: one of the stock list's categories where one fits."},
                    "unit": {"type": "string", "description": "action=new: the counting word the stock uses for this kind (ตัว, ตลับ, เส้น, ม้วน ...)."},
                    "brand_from": {"type": "string", "enum": ["bill", "code", "shop", "none"]},
                    "not_stock_reason": {"type": "string", "enum": ["", *NOT_STOCK]},
                    "sure": {"type": "boolean", "description": "false when any part of this suggestion is a guess the owner should look at."},
                },
                "required": ["line", "is", "action", "match", "kind", "brand", "model", "spec", "category", "unit", "brand_from", "not_stock_reason", "sure"],
            },
        }
    },
    "required": ["lines"],
}

SYSTEM_PROMPT = """You help the owner of a Thai ice factory keep the parts store room (ห้องอะไหล่) of his machines. Lines from his
purchase bills wait to be filed. For each line decide ONE of:

  match      it is an item already in the stock list (same part: same model / size / rating; for a brand-named part also the same brand)
  new        a part kept on the shelf that is not in the list yet: give its standard name parts
  not_stock  not a shelf part: labour or a repair service (เปลี่ยน..., พัน..., ซ่อม, เชื่อม, ค่าแรง), a pipe fitting / valve / PVC
             used up on a job, a hand tool, transport or another service. The owner's earlier "not stock" lines show his taste.

Standard name of an item = ชนิด + ยี่ห้อ + รุ่น + สเปค (kind, brand, model, spec), e.g.
  "แมกเนติก Schneider LC1D25M7 220V", "โอเวอร์โหลด Schneider LRD21 12-18A", "เบรกเกอร์ Fuji BW50SAG 220V 40A".
Belts and bearings interchange by size, so their name is kind + size only ("ลูกปืนเม็ดกลม 6309-2RS1", "สายพาน B-54"), but still give
the brand in `brand` when known (prices are compared brand by brand).
- kind: reuse an existing kind from the list, spelled exactly the same (สวิตช์, not สวิทช์). Thai, the word a mechanic uses.
- model: the maker's catalogue code. You may complete a code only when the bill's own words fix it (Schneider LC1-D25 with a 220VAC
  coil is LC1D25M7; a Schneider front-mounted 1NO+1NC auxiliary block is LADN11; a Schneider 12-18A thermal overload is LRD21).
  If a code could be one of several, give the part you are sure of and set sure=false.
- spec: what tells two items of the same model apart (coil voltage, current range, contacts). No marketing words, no HP when A is given.

Brand, and say where it came from in brand_from:
  bill  the line names it (or its code column does)
  code  the model code belongs to one maker only (LC1-D / LRD / LADN / GV2 = Schneider; SC-N / TR-N = Fuji; S-T / TH-T = Mitsubishi;
        MKS / H3CR / 61F = Omron; 2RS1 / 2Z/C3 suffixes are SKF's way of writing)
  shop  this shop's confirmed lines of the same kind were all that brand
  none  none of these: leave brand "" -- never guess a brand. The owner picks it.
sure=false when the brand is unknown (and the part is not a belt or bearing), when you completed a code you are not certain of, or
when you are unsure it is a shelf part at all."""


def _items_block(items: list[dict]) -> str:
    rows = []
    for n, it in enumerate(items, start=1):
        words = ", ".join(a for a in (it.get("aliases") or [])[:4])
        parts = " | ".join(f"{k}={it[k]}" for k in ("kind", "brand", "model", "spec", "category", "unit") if it.get(k))
        rows.append(f"#{n} {it.get('code') or ''} {it['name']}  [{parts}]" + (f"  words: {words}" if words else "") + ("  (เลิกใช้)" if it.get("active") is False else ""))
    return "\n".join(rows)


def build_prompt(lines: list[dict], items: list[dict], shop: Optional[str], shop_lines: list[dict], not_stock_lines: list[str]) -> str:
    """The user message: the stock list, what this shop's lines turned out to be, the owner's earlier "not stock" lines, then the lines. Pure."""
    by_id = {i["id"]: i for i in items}
    hist = [f"- {_t(h.get('description'))}{' [' + _t(h['product_code'], 40) + ']' if h.get('product_code') else ''} -> {by_id[h['item_id']]['name']}"
            for h in shop_lines if h.get("item_id") in by_id][:60]
    out = ["STOCK LIST (# number, code, name, [parts]):", _items_block(items) or "(empty)", "",
           f"THIS SHOP: {shop or 'unknown'}. Its lines the owner already filed:", "\n".join(hist) or "(none yet)", "",
           "LINES THE OWNER MARKED NOT STOCK BEFORE:", "\n".join(f"- {_t(d)}" for d in not_stock_lines[:60]) or "(none yet)", "",
           "LINES TO FILE:"]
    for n, ln in enumerate(lines, start=1):
        bits = [f"{n}. {_t(ln.get('description'), 200)}"]
        if ln.get("product_code"):
            bits.append(f"[code column: {_t(ln['product_code'], 60)}]")
        if ln.get("quantity") is not None:
            bits.append(f"({_t(ln.get('quantity'), 12)} {_t(ln.get('unit'), 20)})")
        if ln.get("unit_cost") is not None:
            bits.append(f"{float(ln['unit_cost']):,.2f} baht each")
        out.append(" ".join(bits))
    return "\n".join(out)


def _brands_of(kind: str, items: list[dict], shop_brands: list[str]) -> list[str]:
    """The brands to offer when the brand is unknown: this shop's first, then the ones the stock has of this kind, most items first."""
    count: dict = {}
    for it in items:
        if it.get("brand") and (it.get("kind") or "") == kind:
            count[it["brand"]] = count.get(it["brand"], 0) + 1
    if not count:                                                   # a kind the stock has never had: the brands of all its parts
        for it in items:
            if it.get("brand"):
                count[it["brand"]] = count.get(it["brand"], 0) + 1
    ranked = sorted(count, key=lambda b: -count[b])
    out: list[str] = []
    for b in [*shop_brands, *ranked]:
        if b and b.lower() not in {x.lower() for x in out}:
            out.append(b)
    return out[:5]


def finalize(entry: dict, line: dict, items: list[dict], shop_brands: list[str]) -> dict:
    """One answer of the AI -> the suggestion kept on the line. Checks what can be checked: an item number that exists, a brand said to be
    on the bill that is on the bill, a shop brand that is this shop's; a name that already exists is that item. Pure."""
    base = {"at": _now(), "is": _t(entry.get("is"), 200)}
    action = entry.get("action")
    if action == "not_stock":
        return {**base, "action": "not_stock", "reason": entry.get("not_stock_reason") if entry.get("not_stock_reason") in NOT_STOCK else "other",
                "sure": bool(entry.get("sure"))}
    n = entry.get("match") or 0
    if action == "match" and isinstance(n, int) and 1 <= n <= len(items):
        return {**base, "action": "match", "item_id": items[n - 1]["id"], "why": "same", "sure": bool(entry.get("sure"))}
    item = {k: _t(entry.get(k), {"kind": 60, "brand": 40, "model": 60, "spec": 200, "category": 40, "unit": 20}[k]) for k in ("kind", "brand", "model", "spec", "category", "unit")}
    known = {b.lower(): b for b in [*(i.get("brand") for i in items), *purchasing.BRANDS] if b}
    if item["brand"].lower() in known:
        item["brand"] = known[item["brand"].lower()]                      # one spelling of a brand ("schneider" -> "Schneider")
    sure = bool(entry.get("sure")) and bool(item["kind"]) and action == "new"
    src = entry.get("brand_from") if entry.get("brand_from") in BRAND_FROM else "none"
    text = line_text(line)
    if item["brand"] and src == "bill" and item["brand"].lower() not in text.lower() and detect_brand(text) != item["brand"]:
        sure = False                                                       # said to be on the bill, but it is not
    if item["brand"] and src == "shop" and item["brand"].lower() not in {b.lower() for b in shop_brands}:
        sure = False
    if not item["brand"]:
        src = "none"
        if not is_brand_free(item["kind"]):
            sure = False
    return {**base, "action": "new", "item": item, "brand_from": src, "sure": sure, "choices": _brands_of(item["kind"], items, shop_brands)}


def decorate(lines: list[dict], items: list[dict]) -> list[dict]:
    """The waiting lines as the page shows them: each with `suggest` (what to show, never the AI's own words) and without the raw suggestion.
    A line whose text now finds an item (a word learned since) shows that item; a new name that exists already is that item. Pure."""
    by_id = {i["id"]: i for i in items}
    names = {i["name"].lower(): i for i in items}
    out = []
    for ln in lines:
        raw = ln.get("suggestion") if isinstance(ln.get("suggestion"), dict) else None
        view = None
        hit = match_item(line_text(ln), items)
        if hit:
            it = by_id[hit["id"]]
            view = {"action": "match", "item_id": it["id"], "name": it["name"], "code": it.get("code"), "why": "เคยจับคู่ข้อความนี้แล้ว", "sure": True}
        elif raw and raw.get("action") == "match" and raw.get("item_id") in by_id:
            it = by_id[raw["item_id"]]
            view = {"action": "match", "item_id": it["id"], "name": it["name"], "code": it.get("code"), "why": "", "sure": bool(raw.get("sure"))}
        elif raw and raw.get("action") == "new" and isinstance(raw.get("item"), dict):
            p = raw["item"]
            name = compose_name(p.get("kind"), p.get("brand"), p.get("model"), p.get("spec")) if p.get("kind") else ""
            same = names.get(name.lower()) if name else None
            if same:
                view = {"action": "match", "item_id": same["id"], "name": same["name"], "code": same.get("code"), "why": "มีรายการนี้แล้ว", "sure": bool(raw.get("sure"))}
            else:
                # no_brand: the owner said the thing has none (กระดาษทราย, 23 Dec 2026) -- the name is ชนิด + รุ่น + สเปค, nothing more is asked
                needs_brand = not p.get("brand") and not is_brand_free(p.get("kind")) and not raw.get("no_brand")
                view = {"action": "new", "name": name, "kind": p.get("kind") or "", "brand": p.get("brand") or "", "model": p.get("model") or "",
                        "spec": p.get("spec") or "", "category": p.get("category") or "", "unit": p.get("unit") or "",
                        "needs_brand": needs_brand, "choices": raw.get("choices") or [], "why": BRAND_FROM.get(raw.get("brand_from") or "none", ""),
                        "sure": bool(raw.get("sure")) and bool(name) and not needs_brand}
        elif raw and raw.get("action") == "not_stock":
            view = {"action": "not_stock", "why": NOT_STOCK.get(raw.get("reason"), NOT_STOCK["other"]), "sure": bool(raw.get("sure"))}
        if view and view["action"] in ("match", "new") and ln.get("unit"):
            target = by_id.get(view.get("item_id")) if view["action"] == "match" else {"unit": view.get("unit")}
            if target and unit_factor(ln.get("unit"), target) is None:      # ลัง on the bill, แพ็ก on the shelf: the size is asked on confirm
                view = {**view, "sure": False, "unit_ask": f"บิลเป็น “{ln['unit']}” สต็อกนับเป็น “{target.get('unit')}” — ต้องบอกว่า 1 {ln['unit']} = กี่ {target.get('unit')}"}
        row = {k: v for k, v in ln.items() if k != "suggestion"}
        row["suggest"] = view
        row["pending"] = raw is None and view is None                    # not asked yet (or the last ask failed)
        out.append(row)
    return out


def parse_name(name: str, hint: dict, kinds: list[str], brands: list[str]) -> dict:
    """A whole name typed by the owner -> its parts: the longest known kind it starts with (else the first word), then a known brand, then the
    model (the next word with a digit or a Latin capital), the rest is the spec. A belt / bearing keeps the suggested brand (not in its name). Pure."""
    name = _t(name)
    known_kinds = sorted({k for k in [*kinds, hint.get("kind")] if k}, key=len, reverse=True)
    kind = next((k for k in known_kinds if name == k or name.startswith(k + " ")), "") or (name.split(" ")[0] if name else "")
    rest = name[len(kind):].split()
    brand_map = {b.lower(): b for b in brands if b}
    brand = ""
    if rest and rest[0].lower() in brand_map:
        brand, rest = brand_map[rest[0].lower()], rest[1:]
    elif is_brand_free(kind):
        brand = hint.get("brand") or ""
    model = ""
    if rest and re.search(r"[0-9A-Z]", rest[0]):
        model, rest = rest[0], rest[1:]
    return {"kind": kind, "brand": brand, "model": model, "spec": " ".join(rest), "category": hint.get("category") or "", "unit": hint.get("unit") or ""}


# ------------------------------------------------------------------ asking
def ask(lines: list[dict], items: list[dict], shop: Optional[str], shop_lines: list[dict], not_stock_lines: list[str]) -> list[dict]:
    """One call for up to MAX_LINES_PER_CALL lines of one shop -> the raw answers in line order. Raises after MAX_ATTEMPTS."""
    from app.extraction import FALLBACK, get_client
    prompt = build_prompt(lines, items, shop, shop_lines, not_stock_lines)
    last: Optional[Exception] = None
    for attempt in range(1, MAX_ATTEMPTS + 1):
        try:
            # the same call shape as the other Opus readers (app/acc_suggest.py, app/doc_ai.py): Opus takes an effort, not thinking=disabled
            response = get_client().beta.messages.create(
                model=MODEL, max_tokens=16000, **FALLBACK,
                system=SYSTEM_PROMPT, messages=[{"role": "user", "content": prompt}],
                output_config={"effort": "medium", "format": {"type": "json_schema", "schema": OUTPUT_SCHEMA}},
            )
            text = next(b.text for b in response.content if b.type == "text")
            by_line = {e["line"]: e for e in json.loads(text)["lines"]}
            if sorted(by_line) != list(range(1, len(lines) + 1)):
                raise ValueError(f"expected lines 1..{len(lines)}, got {sorted(by_line)}")
            return [by_line[i] for i in range(1, len(lines) + 1)]
        except Exception as exc:
            last = exc
            logger.warning("stock suggest attempt %d/%d failed: %r", attempt, MAX_ATTEMPTS, exc)
    raise RuntimeError(f"stock suggest failed after {MAX_ATTEMPTS} attempts: {last!r}")


def _shop_lines(vendor_id: Optional[str]) -> list[dict]:
    if not vendor_id:
        return []
    return supabase.select("purchase_lines", {"select": "description,product_code,item_id,brand,purchase_bills!inner(vendor_id)", "item_id": "not.is.null",
                                              "purchase_bills.vendor_id": f"eq.{vendor_id}", "order": "created_at.desc", "limit": "120"})


def _not_stock_lines() -> list[str]:
    rows = supabase.select("purchase_lines", {"select": "description", "not_stock": "is.true", "order": "created_at.desc", "limit": "150"})
    seen: dict = {}
    for r in rows:
        seen.setdefault(_t(r.get("description")).lower(), _t(r.get("description")))
    return list(seen.values())


def suggest_waiting(max_shops: int = 1) -> dict:
    """Suggest the waiting lines that have none yet, one shop at a time (one call each), at most max_shops shops. Returns how many lines got a
    suggestion and how many are still without one. Lines already being suggested elsewhere are left to that call."""
    if not (available() and purchasing.has_v120()):
        return {"done": 0, "left": 0}
    waiting = purchasing.waiting_lines()["lines"]
    with _busy_lock:
        todo = [ln for ln in waiting if ln.get("pending") and ln["id"] not in _busy]
        groups: dict = {}
        for ln in todo:
            groups.setdefault(ln.get("vendor_id") or ln.get("vendor") or "", []).append(ln)
        picked = [g[:MAX_LINES_PER_CALL] for g in list(groups.values())[:max_shops]]
        for g in picked:
            _busy.update(ln["id"] for ln in g)
    done = 0
    try:
        if picked:
            items = items_with_aliases()
            not_stock = _not_stock_lines()
        for group in picked:
            vendor_id = group[0].get("vendor_id")
            history = _shop_lines(vendor_id)
            by_id = {i["id"]: i for i in items}
            shop_brands = []
            for h in history:
                b = h.get("brand") or (by_id.get(h.get("item_id")) or {}).get("brand")
                if b and b not in shop_brands:
                    shop_brands.append(b)
            answers = ask(group, items, group[0].get("vendor"), history, not_stock)
            for ln, entry in zip(group, answers):
                supabase.update("purchase_lines", {"id": f"eq.{ln['id']}"}, {"suggestion": finalize(entry, ln, items, shop_brands)})
                done += 1
    finally:
        with _busy_lock:
            for g in picked:
                _busy.difference_update(ln["id"] for ln in g)
    left = sum(1 for ln in waiting if ln.get("pending")) - done
    return {"done": done, "left": max(0, left)}


def suggest_soon() -> None:
    """After a bill is saved: suggest its waiting lines in the background, so they are ready when รอจับคู่ is opened."""
    if not (available() and purchasing.has_v120()):
        return

    def run():
        try:
            suggest_waiting(max_shops=3)
        except Exception:
            logger.exception("stock suggest after save failed")
    threading.Thread(target=run, name="stock-suggest", daemon=True).start()


# ------------------------------------------------------------------ the owner's ✓
def _line(line_id: str) -> dict:
    _uuid_or_none(line_id, "บรรทัด")
    rows = supabase.select("purchase_lines", {"select": "id,bill_id,description,product_code,quantity,unit,item_id,brand,suggestion", "id": f"eq.{line_id}"})
    if not rows:
        raise NotFound()
    return rows[0]


def _view(ln: dict, items: list[dict]) -> Optional[dict]:
    return decorate([ln], items)[0]["suggest"]


def act(line_id: str, data: dict) -> dict:
    """{"brand": "Fuji"}: the brand picked for a suggestion that had none (nothing is saved to the stock yet).
    {"no_brand": true}: the thing has no brand (sandpaper): the suggestion stops asking for one, its name is the rest (nothing saved yet either).
    {"accept": true}: do what the suggestion says. {"accept": true, "name": "..."}: a new item by the name typed (or the item of that name).
    Returns the waiting lines."""
    purchasing._require()
    ln = _line(line_id)
    if ln.get("item_id"):
        raise InvalidPurchase("บรรทัดนี้จับคู่กับรายการในสต็อกแล้ว")
    items = items_with_aliases()
    if not data.get("accept"):
        brand = _t(data.get("brand"), 40)
        none = bool(data.get("no_brand")) and not brand
        raw = ln.get("suggestion") if isinstance(ln.get("suggestion"), dict) else None
        if not (brand or none) or not raw or raw.get("action") != "new":
            raise InvalidPurchase("เลือกยี่ห้อไม่ได้สำหรับบรรทัดนี้")
        raw = {**raw, "item": {**raw.get("item", {}), "brand": brand}, "brand_from": "none" if none else "owner", "no_brand": none,
               "sure": bool((raw.get("item") or {}).get("kind"))}
        supabase.update("purchase_lines", {"id": f"eq.{line_id}"}, {"suggestion": raw})
        return purchasing.waiting_lines()
    if "name" in data:
        typed = _t(data.get("name"), 120)
        if not typed:
            raise InvalidPurchase("ใส่ชื่อรายการด้วย")
        same = next((i for i in items if i["name"].lower() == typed.lower()), None)
        if same:
            return _link(ln, same["id"], items, data.get("per_unit"))
        view = _view(ln, items) or {}
        kinds = sorted({i["kind"] for i in items if i.get("kind")})
        brands = [*(i.get("brand") for i in items if i.get("brand")), *purchasing.BRANDS]
        parts = parse_name(typed, view, kinds, brands)
        return _new_item(ln, {**parts, "name": typed}, items, data.get("per_unit"))
    view = _view(ln, items)
    if not view:
        raise InvalidPurchase("ยังไม่มีคำแนะนำสำหรับบรรทัดนี้ — เลือกเองได้ที่ “อื่นๆ”")
    if view["action"] == "match":
        return _link(ln, view["item_id"], items, data.get("per_unit"))
    if view["action"] == "not_stock":
        return purchasing.link_line(line_id, {"not_stock": True})
    if view["needs_brand"]:
        raise InvalidPurchase("เลือกยี่ห้อก่อน")
    return _new_item(ln, {k: view[k] for k in ("kind", "brand", "model", "spec", "category", "unit")}, items, data.get("per_unit"))


def _link(ln: dict, item_id: str, items: list[dict], per_unit=None) -> dict:
    out = purchasing.link_line(ln["id"], {"item_id": item_id, **({"per_unit": per_unit} if per_unit else {})})
    if ln.get("product_code"):                                          # the code column is a word of the item too
        purchasing._learn(item_id, ln["product_code"], {a.lower() for i in items for a in i["aliases"]})
    item = next((i for i in items if i["id"] == item_id), {})
    if item.get("brand") and not ln.get("brand"):                       # prices brand by brand
        supabase.update("purchase_lines", {"id": f"eq.{ln['id']}"}, {"brand": item["brand"]})
    return out


def _new_item(ln: dict, parts: dict, items: list[dict], per_unit=None) -> dict:
    if not per_unit and parts.get("unit") and unit_factor(ln.get("unit"), {"unit": parts["unit"]}) is None:
        raise InvalidPurchase(purchasing.unit_question(ln.get("unit"), {"name": compose_name(parts.get("kind"), parts.get("brand"), parts.get("model"), parts.get("spec"))
                                                                         or parts.get("name"), "unit": parts["unit"]}))
    values = clean_item({**{k: v for k, v in parts.items() if k != "name" or v}, "unit": parts.get("unit") or ln.get("unit")}, others=items)
    aliases = values.pop("aliases", [])
    row = supabase.insert("stock_items", [values])[0]
    if aliases:
        supabase.insert("stock_item_aliases", [{"item_id": row["id"], "alias": a} for a in aliases])
    return _link(ln, row["id"], items + [{**row, "aliases": aliases}], per_unit)


def accept_all(ids: list) -> dict:
    """✓ ยืนยันทั้งหมดที่แน่ใจ: every listed line whose suggestion is sure, one by one; a line that fails is named and the rest go on."""
    purchasing._require()
    if not isinstance(ids, list):
        raise InvalidPurchase("ไม่มีรายการให้ยืนยัน")
    views = {ln["id"]: ln for ln in purchasing.waiting_lines()["lines"]}
    done, failed = 0, []
    for line_id in [str(i) for i in ids][:200]:
        ln = views.get(line_id)
        if not ln or not ln.get("suggest") or not ln["suggest"].get("sure"):
            continue
        try:
            act(line_id, {"accept": True})
            done += 1
        except (InvalidPurchase, NotFound, ValueError) as exc:
            failed.append({"id": line_id, "description": ln.get("description"), "error": str(exc)})
    return {**purchasing.waiting_lines(), "accepted": done, "failed": failed}
