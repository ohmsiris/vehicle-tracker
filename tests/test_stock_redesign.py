"""The stock section redesign (owner, 3 Dec 2026; Ticketing/stock-redesign-spec.md): ต้องสั่ง, the usual shop, the one weekly paper form keyed
in one go, the price-only flag, the "ไม่ใช่ของในสต็อก" mark on a bill line, and the เทียบราคา menu folded into บิลซื้อของ + สต็อก."""
import re
from datetime import date

import pytest

from app import purchasing as pu, stock as sk, users

E = "11111111-1111-1111-1111-111111111111"
C = "22222222-2222-2222-2222-222222222222"
P = "33333333-3333-3333-3333-333333333333"
ITEMS = {
    E: {"id": E, "code": "E001", "name": "แมกเนติก Fuji SC-N1 220V", "active": True, "price_only": False, "track_out": True},
    C: {"id": C, "code": "W001", "name": "ลวดเชื่อม Kobe 2.6", "active": True, "price_only": False, "track_out": False},
    P: {"id": P, "code": "X010", "name": "มอเตอร์ 5HP", "active": True, "price_only": True, "track_out": False},
}
TODAY = date(2026, 12, 3)


# ------------------------------------------------------------------ ต้องสั่ง and the shop
def test_an_item_needs_ordering_at_or_below_its_minimum_or_when_it_has_run_out():
    item = {"active": True, "min_qty": 2}
    assert sk.needs_order(item, 2) and sk.needs_order(item, 0) and not sk.needs_order(item, 3)
    assert sk.needs_order({"active": True, "min_qty": None}, 0) and not sk.needs_order({"active": True, "min_qty": None}, 1)
    assert not sk.needs_order({"active": True, "min_qty": 0}, 0)                  # a minimum of 0: never ordered
    assert not sk.needs_order({"active": True, "price_only": True, "min_qty": None}, 0)
    assert not sk.needs_order({"active": False, "min_qty": 5}, 0)


def test_the_usual_shop_is_the_one_bought_at_most_a_tie_goes_to_the_latest():
    rows = [{"vendor": "ข"}, {"vendor": "ก"}, {"vendor": "ก"}, {"vendor": "ข"}, {"vendor": None}]
    assert sk.usual_vendor(rows) == "ข"                                          # 2 each: ข is the latest (rows are newest first)
    assert sk.usual_vendor([{"vendor": "ก"}, {"vendor": "ข"}, {"vendor": "ข"}]) == "ข"
    assert sk.usual_vendor([]) is None


def test_on_hand_until_a_day():
    moves = [{"item_id": E, "qty": 5, "move_date": "2026-11-20"}, {"item_id": E, "qty": -1, "move_date": "2026-11-30"}, {"item_id": E, "qty": 4, "move_date": "2026-12-02"}]
    assert sk.on_hand(moves) == {E: 8}
    assert sk.on_hand(moves, until="2026-11-30") == {E: 4}


# ------------------------------------------------------------------ the weekly paper form
def sheet(rows, **kw):
    return {"week_from": "2026-11-24", "week_to": "2026-11-30", "mechanic": "ช่างเอ๋", "rows": rows, **kw}


def test_a_keyed_sheet_writes_ticks_as_out_and_the_left_box_as_a_count_all_on_the_weeks_end():
    head, moves = sk.clean_sheet(sheet([{"item_id": E, "out": "3"}, {"item_id": C, "left": "0"}, {"item_id": E, "out": "", "left": None}][:2]), today=TODAY, items=ITEMS)
    assert head == {"week_from": "2026-11-24", "week_to": "2026-11-30", "mechanic": "ช่างเอ๋", "notes": None}
    assert moves[0] == {"item_id": E, "move_date": "2026-11-30", "kind": "out", "qty": -3, "notes": "ใบเบิก 24/11–30/11/2569"}
    assert moves[1]["kind"] == "count" and moves[1]["counted"] == 0 and moves[1]["move_date"] == "2026-11-30"


def test_blank_boxes_write_nothing_and_a_bad_row_is_named_with_nothing_written():
    _, moves = sk.clean_sheet(sheet([{"item_id": E, "out": ""}, {"item_id": C, "left": "4"}, {"item_id": E, "out": "0"}]), today=TODAY, items=ITEMS)
    assert [m["kind"] for m in moves] == ["count"]
    with pytest.raises(sk.InvalidStock, match="E001 แมกเนติก Fuji SC-N1 220V: จำนวนที่เบิกต้องเป็นตัวเลข"):
        sk.clean_sheet(sheet([{"item_id": C, "left": "4"}, {"item_id": E, "out": "สาม"}]), today=TODAY, items=ITEMS)
    with pytest.raises(sk.InvalidStock, match="X010 .*ไม่ได้เก็บสต็อก"):
        sk.clean_sheet(sheet([{"item_id": P, "out": "1"}]), today=TODAY, items=ITEMS)
    with pytest.raises(sk.InvalidStock, match="ซ้ำ"):
        sk.clean_sheet(sheet([{"item_id": E, "out": "1"}, {"item_id": E, "out": "2"}]), today=TODAY, items=ITEMS)
    with pytest.raises(sk.InvalidStock, match="ยังไม่ได้ใส่"):
        sk.clean_sheet(sheet([{"item_id": E, "out": " "}]), today=TODAY, items=ITEMS)


def test_the_week_must_make_sense():
    for kw in ({"week_from": "2026-12-01", "week_to": "2026-11-30"}, {"week_to": "2026-12-20"}, {"week_from": "2026-10-01"}, {"week_from": ""}):
        with pytest.raises(sk.InvalidStock):
            sk.clean_sheet(sheet([{"item_id": E, "out": "1"}], **kw), today=TODAY, items=ITEMS)


def test_overlapping_weeks():
    sheets = [{"id": "a", "week_from": "2026-11-17", "week_to": "2026-11-23"}, {"id": "b", "week_from": "2026-11-24", "week_to": "2026-11-30"}]
    assert [s["id"] for s in sk.overlapping(sheets, "2026-11-30", "2026-12-06")] == ["b"]
    assert sk.overlapping(sheets, "2026-12-01", "2026-12-07") == []


class FakeDb:
    def __init__(self, moves, sheets=()):
        self.moves, self.sheets, self.inserted, self.deleted = list(moves), list(sheets), [], []

    def install(self, monkeypatch):
        monkeypatch.setattr(sk, "has_v16", lambda: True)
        monkeypatch.setattr(sk, "today_th", lambda: TODAY)
        monkeypatch.setattr(sk, "items_with_aliases", lambda: list(ITEMS.values()))
        monkeypatch.setattr(sk, "_moves", lambda: list(self.moves))
        monkeypatch.setattr(sk, "_sheets", lambda: list(self.sheets))
        monkeypatch.setattr(sk, "overview", lambda: {"items": []})
        monkeypatch.setattr(sk.supabase, "insert", self.insert)
        monkeypatch.setattr(sk.supabase, "delete", lambda t, f: self.deleted.append((t, f)))

    def insert(self, table, rows):
        self.inserted.append((table, rows))
        if table == "stock_sheets":
            return [{**rows[0], "id": "new"}]
        self.moves += rows
        return rows


def test_keying_counts_the_shelf_as_of_the_weeks_end(monkeypatch):
    db = FakeDb([{"item_id": C, "qty": 10, "move_date": "2026-11-20"}, {"item_id": C, "qty": 5, "move_date": "2026-12-02"},      # a bill after the week
                 {"item_id": E, "qty": 4, "move_date": "2026-11-01"}])
    db.install(monkeypatch)
    out = sk.key_sheet(sheet([{"item_id": C, "left": "6"}, {"item_id": E, "out": "5"}]))
    moves = dict(db.inserted)["stock_moves"]
    assert {(m["item_id"], m["kind"], m["qty"], m["sheet_id"]) for m in moves} == {(C, "count", -4, "new"), (E, "out", -5, "new")}   # 10 on 30/11 -> 6
    assert out["written"] == 2 and out["negative"] == ["แมกเนติก Fuji SC-N1 220V"]


def test_a_week_keyed_twice_is_refused_then_replaced(monkeypatch):
    old = {"id": "old", "week_from": "2026-11-24", "week_to": "2026-11-30"}
    db = FakeDb([{"item_id": C, "qty": 10, "move_date": "2026-11-20"}, {"item_id": C, "qty": -7, "move_date": "2026-11-30", "sheet_id": "old"}], [old])
    db.install(monkeypatch)
    with pytest.raises(sk.SheetExists, match="สัปดาห์นี้คีย์ไปแล้ว: 24/11/2569 – 30/11/2569"):
        sk.key_sheet(sheet([{"item_id": C, "left": "6"}]))
    assert db.inserted == []
    sk.key_sheet(sheet([{"item_id": C, "left": "6"}], replace=True))
    assert dict(db.inserted)["stock_moves"][0]["qty"] == -4               # counted against the shelf WITHOUT the old sheet's moves
    assert db.deleted == [("stock_sheets", {"id": "in.(old)"})]             # the old sheet (and its moves, on delete cascade) after the new one is in


def test_a_failed_write_takes_the_new_sheet_out_again(monkeypatch):
    db = FakeDb([])
    db.install(monkeypatch)

    def insert(table, rows):
        if table == "stock_moves":
            raise sk.supabase.SupabaseError("down")
        return [{**rows[0], "id": "new"}]
    monkeypatch.setattr(sk.supabase, "insert", insert)
    with pytest.raises(sk.supabase.SupabaseError):
        sk.key_sheet(sheet([{"item_id": E, "out": "1"}]))
    assert db.deleted == [("stock_sheets", {"id": "eq.new"})]


def test_a_price_only_item_has_no_shelf():
    assert sk.clean_item({"kind": "มอเตอร์", "price_only": True}, others=[])["price_only"] is True
    assert sk.clean_item({"kind": "มอเตอร์"}, others=[])["price_only"] is False
    assert "price_only" not in sk.clean_item({"min_qty": 2}, existing={"name": "x", "kind": None}, others=[])
    assert not sk.stocked({"active": True, "price_only": True}) and sk.stocked({"active": True})


# ------------------------------------------------------------------ the bill side
def test_a_bill_never_puts_a_price_only_item_on_the_shelf(monkeypatch):
    written = {}
    monkeypatch.setattr(pu, "has_v31", lambda: False)
    monkeypatch.setattr(pu.supabase, "insert", lambda t, rows: written.setdefault(t, rows) and [{**r, "id": f"l{n}"} for n, r in enumerate(rows)])
    lines = [{"description": d, "item_id": i, "new_item": None, "unlinked_by_hand": False, "learn": False, "quantity": 2, "unit": "ตัว", "unit_price": 1, "line_total": 2,
              "unit_cost": 1, "unit_cost_ex_vat": 1, "machine_id": None, "used_for": None, "low_confidence_fields": [], "not_stock": ns}
             for d, i, ns in (("SC-N1", E, False), ("มอเตอร์ 5HP", P, False), ("ข้อต่อ PVC", None, True))]
    pu._write_lines("b1", {"bill_date": "2026-12-01", "bill_no": "A1"}, {"lines": lines, "receive_stock": True, "purpose": "stock"},
                    [{**i, "aliases": []} for i in ITEMS.values()], [])
    assert [m["item_id"] for m in written["stock_moves"]] == [E]
    assert [r["not_stock"] for r in written["purchase_lines"]] == [False, False, True]


def test_the_not_stock_mark_survives_an_edit_only_while_the_line_has_no_item():
    base = {"description": "ข้อต่อ PVC", "quantity": 1}
    assert pu.clean_line({**base, "not_stock": True}, items={E}, machines=set())["not_stock"] is True
    assert pu.clean_line({**base, "not_stock": True, "item_id": E}, items={E}, machines=set())["not_stock"] is False


def test_a_line_matched_later_goes_on_the_shelf_unless_a_count_already_holds_it():
    line = {"id": "l1", "quantity": 3}
    bill = {"bill_date": "2026-11-20", "bill_no": "A1", "purpose": "stock"}
    assert sk_move(pu.late_receipt(line, bill, ITEMS[E], [])) == ("in", 3, "2026-11-20")
    assert pu.late_receipt(line, bill, ITEMS[E], [{"kind": "count", "move_date": "2026-12-02"}]) is None      # the 02/12 count holds it
    assert pu.late_receipt(line, bill, ITEMS[E], [{"kind": "count", "move_date": "2026-11-19"}]) is not None
    assert pu.late_receipt(line, bill, ITEMS[P], []) is None                                                    # price-only
    assert pu.late_receipt(line, {**bill, "purpose": "repair"}, ITEMS[E], []) is None
    assert pu.late_receipt(line, bill, ITEMS[E], [{"kind": "in", "purchase_line_id": "l1", "move_date": "2026-11-20"}]) is None
    assert pu.late_receipt({"id": "l1", "quantity": None}, bill, ITEMS[E], []) is None


def sk_move(m):
    return (m["kind"], m["qty"], m["move_date"])


def test_the_waiting_list_holds_only_a_stock_bills_unmatched_lines(monkeypatch):
    seen = {}

    def select_all(table, params):
        seen.update(params)
        b = lambda p, d: {"bill_date": d, "vendor_id": None, "vendor_name": "ร้าน", "bill_no": "1", "purpose": p}
        return [{"id": "a", "description": "ข้อต่อ", "created_at": "1", "purchase_bills": b("stock", "2026-11-02")},
                {"id": "b", "description": "พันมอเตอร์", "created_at": "2", "purchase_bills": b("repair", "2026-11-05")},
                {"id": "c", "description": "สลิง 1/4", "created_at": "3", "purchase_bills": b(None, "2026-11-09")}]
    monkeypatch.setattr(pu.supabase, "configured", lambda: True)
    monkeypatch.setattr(pu, "has_v16", lambda: True)
    monkeypatch.setattr(pu, "has_v30", lambda: True)
    monkeypatch.setattr(pu, "_vendor_names", lambda: {})
    monkeypatch.setattr(pu.supabase, "select_all", select_all)
    out = pu.waiting_lines()
    assert [r["id"] for r in out["lines"]] == ["c", "a"]                     # newest bill first; the repair's line never waits
    assert seen["item_id"] == "is.null" and seen["not_stock"] == "is.false"


def test_marking_a_line_not_stock(monkeypatch):
    updates = []
    monkeypatch.setattr(pu, "has_v16", lambda: True)
    monkeypatch.setattr(pu.supabase, "select", lambda t, p: [{"id": p["id"][3:], "bill_id": "b", "description": "ข้อต่อ", "unit": None, "quantity": 1, "item_id": None}])
    monkeypatch.setattr(pu.supabase, "update", lambda t, f, v: updates.append((t, v)))
    monkeypatch.setattr(pu, "waiting_lines", lambda: {"lines": []})
    lid = "44444444-4444-4444-4444-444444444444"
    assert pu.link_line(lid, {"not_stock": True}) == {"lines": []}
    pu.link_line(lid, {"not_stock": False})
    assert updates == [("purchase_lines", {"not_stock": True}), ("purchase_lines", {"not_stock": False})]


# ------------------------------------------------------------------ menus and pages
def test_the_old_prices_menu_counts_as_bills_and_stock():
    assert "prices" not in users.MENUS
    assert users.clean_menus(["prices"]) == ["purchases", "stock"]
    menus = users.clean_menus(["prices"])
    for path in ("/api/purchases/unlinked", "/api/purchases/lines/x", "/api/purchases/options", "/api/stock/sheets", "/api/prices"):
        assert users.allowed(menus, path), path
    assert {"#stock-key", "#prices", "#price="} <= set(users.MENUS["stock"]["also"])


def test_the_pages_follow_the_agreed_layout():
    html = open("static/index.html", encoding="utf-8").read()
    js = open("static/buy.js", encoding="utf-8").read()
    for gone in ("navPrices", "pricesView", "priceItemView", 'id="buNew"', 'id="skWeekly"', 'id="skIn"', 'id="skMulti"', 'id="shKind"', 'id="skCat"'):
        assert gone not in html, gone
    stock = html[html.index('<section id="stockView"'):html.index('<section id="sheetView"')]
    assert len(re.findall(r"<button", stock)) == 1                           # + เพิ่มรายการ (คีย์ใบเบิก / พิมพ์ใบ are drawn in the week line)
    assert "skSteppers" not in js and "stepbtn" not in js                     # no −/+ steppers
    assert not re.search(r"[\U0001F300-\U0001FAFF☀-➿]", js.replace("✕", "")), "no emojis"
    assert "ของต้องสั่ง ห้องอะไหล่ช่าง สระบุรี" in js and "ร้านอื่น / ยังไม่เคยซื้อ" in js
    assert "ไม่ใช่ของในสต็อก" in js and "/api/purchases/unlinked" in js and "/api/stock/sheets" in js
    css = open("static/app.css", encoding="utf-8").read()
    assert "#buDialog .dialog-actions { position: sticky" in css and "white-space: nowrap" in css


def test_the_new_table_is_backed_up_and_has_row_level_security():
    from app import backup
    assert "stock_sheets" in backup.TABLES if hasattr(backup, "TABLES") else "stock_sheets" in open("app/backup.py", encoding="utf-8").read()
    sql = open("schema_v109.sql", encoding="utf-8").read()
    assert "alter table stock_sheets enable row level security" in sql and "on delete cascade" in sql
