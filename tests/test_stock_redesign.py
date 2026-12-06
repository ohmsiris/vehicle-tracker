"""The stock section redesign (owner, 3 Dec 2026; Ticketing/stock-redesign-spec.md): ต้องสั่ง, the usual shop, the one weekly paper form keyed
in one go, the price-only flag, the "ไม่ใช่ของในสต็อก" mark on a bill line, the เทียบราคา menu gone, and changing the past without moving a
later count (app/ledger.py)."""
import re
from datetime import date

import pytest

from app import ledger, purchasing as pu, stock as sk, users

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
def test_an_item_needs_ordering_below_its_minimum_or_when_it_has_run_out():
    item = {"active": True, "min_qty": 2}
    assert sk.needs_order(item, 1) and sk.needs_order(item, 0) and sk.needs_order(item, 1.5)
    assert not sk.needs_order(item, 2) and not sk.needs_order(item, 3)          # at the minimum is enough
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
        self.updated = []
        monkeypatch.setattr(sk.supabase, "update", lambda t, f, v: self.updated.append((t, f["id"][3:], v)) or self._patch(f["id"][3:], v))
        monkeypatch.setattr(sk, "has_v16", lambda: True)
        monkeypatch.setattr(sk, "today_th", lambda: TODAY)
        monkeypatch.setattr(sk, "items_with_aliases", lambda: list(ITEMS.values()))
        monkeypatch.setattr(sk, "_moves", lambda: list(self.moves))
        monkeypatch.setattr(sk, "_sheets", lambda: list(self.sheets))
        monkeypatch.setattr(sk, "overview", lambda: {"items": []})
        monkeypatch.setattr(sk.supabase, "insert", self.insert)
        monkeypatch.setattr(sk.supabase, "delete", lambda t, f: self.deleted.append((t, f)))

    def _patch(self, move_id, values):
        for m in self.moves:
            if m.get("id") == move_id:
                m.update(values)
        return []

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


def test_a_line_matched_later_goes_on_the_shelf_only_from_a_received_bill():
    line = {"id": "l1", "quantity": 3}
    bill = {"bill_date": "2026-11-20", "bill_no": "A1", "purpose": "stock"}
    assert sk_move(pu.late_receipt(line, bill, ITEMS[E], [])) == ("in", 3, "2026-11-20")
    assert pu.late_receipt(line, {**bill, "receive_stock": True}, ITEMS[E], []) is not None
    assert pu.late_receipt(line, {**bill, "receive_stock": False}, ITEMS[E], []) is None                       # saved without รับของเข้าสต็อก
    assert pu.late_receipt(line, bill, ITEMS[E], [{"kind": "count", "move_date": "2026-12-02"}]) is not None    # the later count takes the difference
    assert pu.late_receipt(line, bill, ITEMS[P], []) is None                                                    # price-only
    assert pu.late_receipt(line, bill, {**ITEMS[E], "active": False}, []) is None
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
def test_the_old_prices_menu_is_gone_and_never_widens_into_bills_and_stock():
    assert "prices" not in users.MENUS
    assert users.clean_menus(["prices"]) == []                               # not quietly the full บิลซื้อของ + สต็อก rights
    assert users.clean_menus(["prices", "stock"]) == ["stock"]
    for path in ("/api/purchases/unlinked", "/api/purchases/lines/x", "/api/purchases/options", "/api/prices"):
        assert users.allowed(["purchases"], path), path
    assert users.allowed(["stock"], "/api/stock/sheets")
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


# ------------------------------------------------------------------ changing the past: a later count keeps the number it counted
def shelf_at_counts(moves):
    """{(item, date): on hand that day} for every count -- what each count must keep showing."""
    return {(m["item_id"], m["move_date"]): sk.on_hand([x for x in moves if x["item_id"] == m["item_id"]], until=m["move_date"]).get(m["item_id"], 0)
            for m in moves if m.get("kind") == "count"}


def test_reanchor_moves_the_change_into_the_first_count_on_or_after_it_only():
    led = [{"id": "c1", "item_id": C, "kind": "count", "qty": -5, "move_date": "2026-12-14"},
           {"id": "c2", "item_id": C, "kind": "count", "qty": 1, "move_date": "2026-12-21"},
           {"id": "c0", "item_id": C, "kind": "count", "qty": 2, "move_date": "2026-12-07"},           # the same day: a count is the last word on its day
           {"id": "e1", "item_id": E, "kind": "count", "qty": 0, "move_date": "2026-12-10"}]
    assert ledger.reanchor(led, [{"item_id": C, "move_date": "2026-12-07", "qty": -3}]) == {"c0": 5}
    assert ledger.reanchor(led, [{"item_id": C, "move_date": "2026-12-08", "qty": -3}]) == {"c1": -2}
    assert ledger.reanchor(led, [{"item_id": C, "move_date": "2026-12-22", "qty": 4}]) == {}           # nothing counted after it
    assert ledger.reanchor(led, [{"item_id": E, "move_date": "2026-12-09", "qty": -3}, {"item_id": E, "move_date": "2026-12-01", "qty": 2}]) == {"e1": 1}


def test_a_week_keyed_late_leaves_the_later_weeks_count_as_counted(monkeypatch):
    later = {"id": "B", "week_from": "2026-12-08", "week_to": "2026-12-14"}
    db = FakeDb([{"id": "m0", "item_id": C, "kind": "in", "qty": 10, "move_date": "2026-11-20"},
                 {"id": "m1", "item_id": C, "kind": "count", "qty": -5, "move_date": "2026-12-14", "sheet_id": "B"}], [later])   # B: เหลือ 5
    db.install(monkeypatch)
    monkeypatch.setattr(sk, "today_th", lambda: date(2026, 12, 15))
    sk.key_sheet({"week_from": "2026-12-01", "week_to": "2026-12-07", "rows": [{"item_id": C, "left": "7"}]})                  # A, missed, keyed on 15/12
    shelf = shelf_at_counts(db.moves)
    assert shelf[(C, "2026-12-07")] == 7 and shelf[(C, "2026-12-14")] == 5 and sk.on_hand(db.moves)[C] == 5


def test_an_earlier_weeks_ticks_do_not_come_off_a_later_hand_count(monkeypatch):
    db = FakeDb([{"id": "m0", "item_id": E, "kind": "in", "qty": 13, "move_date": "2026-11-01"},
                 {"id": "m1", "item_id": E, "kind": "count", "qty": -3, "move_date": "2026-12-10"}])                          # ปรับยอด นับได้ 10 on 10/12
    db.install(monkeypatch)
    monkeypatch.setattr(sk, "today_th", lambda: date(2026, 12, 11))
    sk.key_sheet({"week_from": "2026-12-03", "week_to": "2026-12-09", "rows": [{"item_id": E, "out": "3"}]})
    assert sk.on_hand(db.moves)[E] == 10 and shelf_at_counts(db.moves)[(E, "2026-12-10")] == 10


def test_replacing_an_older_sheet_keeps_the_newer_sheets_counts(monkeypatch):
    sheets = [{"id": "A", "week_from": "2026-12-01", "week_to": "2026-12-07"}, {"id": "B", "week_from": "2026-12-08", "week_to": "2026-12-14"}]
    db = FakeDb([{"id": "m0", "item_id": C, "kind": "in", "qty": 10, "move_date": "2026-11-20"},
                 {"id": "a1", "item_id": E, "kind": "out", "qty": -2, "move_date": "2026-12-07", "sheet_id": "A"},
                 {"id": "e0", "item_id": E, "kind": "in", "qty": 9, "move_date": "2026-11-20"},
                 {"id": "b1", "item_id": E, "kind": "count", "qty": -3, "move_date": "2026-12-14", "sheet_id": "B"}], sheets)     # B counted E: 4
    db.install(monkeypatch)
    monkeypatch.setattr(sk, "today_th", lambda: date(2026, 12, 15))
    sk.key_sheet({"week_from": "2026-12-01", "week_to": "2026-12-07", "rows": [{"item_id": E, "out": "3"}], "replace": True})     # 2 was wrong: 3
    db.moves = [m for m in db.moves if m.get("sheet_id") != "A"]                                                                # the cascade
    assert shelf_at_counts(db.moves)[(E, "2026-12-14")] == 4 and sk.on_hand(db.moves)[E] == 4


def test_a_count_that_matched_is_kept(monkeypatch):
    db = FakeDb([{"id": "m0", "item_id": C, "kind": "in", "qty": 6, "move_date": "2026-11-20"}])
    db.install(monkeypatch)
    sk.key_sheet(sheet([{"item_id": C, "left": "6"}]))
    assert [(m["kind"], m["qty"]) for m in dict(db.inserted)["stock_moves"]] == [("count", 0)]


def test_a_hand_count_is_against_the_shelf_on_its_own_date_and_a_back_dated_move_keeps_later_counts(monkeypatch):
    moves = [{"id": "m0", "item_id": E, "kind": "in", "qty": 5, "move_date": "2026-11-01"},
             {"id": "m1", "item_id": E, "kind": "in", "qty": 4, "move_date": "2026-12-02"},
             {"id": "c1", "item_id": E, "kind": "count", "qty": 1, "move_date": "2026-12-03"}]                                  # 10 on 03/12
    db = FakeDb(moves)
    db.install(monkeypatch)
    monkeypatch.setattr(sk.supabase, "select_all", lambda t, p: [dict(m) for m in db.moves])
    monkeypatch.setattr(sk.supabase, "select", lambda t, p: [{"id": E, "price_only": False}])
    monkeypatch.setattr(sk.supabase, "select_all", lambda t, p: [{"id": E, "price_only": False}] if t == "stock_items" else [dict(m) for m in db.moves])
    monkeypatch.setattr(sk, "_machines", lambda: [])
    sk.add_move({"kind": "count", "item_id": E, "qty": 3, "move_date": "2026-11-15"})                                       # 3 on 15/11 (5 then)
    assert db.moves[-1]["qty"] == -2
    assert shelf_at_counts(db.moves)[(E, "2026-12-03")] == 10 and sk.on_hand(db.moves)[E] == 10
    sk.add_move({"kind": "out", "item_id": E, "qty": 1, "move_date": "2026-11-20"})
    assert shelf_at_counts(db.moves)[(E, "2026-12-03")] == 10


def test_deleting_a_move_keeps_the_next_count(monkeypatch):
    moves = [{"id": "m0", "item_id": E, "kind": "in", "qty": 5, "move_date": "2026-11-01"},
             {"id": "m1", "item_id": E, "kind": "out", "qty": -2, "move_date": "2026-11-10"},
             {"id": "c1", "item_id": E, "kind": "count", "qty": 1, "move_date": "2026-12-03"}]                                  # 4 on 03/12
    db = FakeDb(moves)
    db.install(monkeypatch)
    mid = "55555555-5555-5555-5555-555555555555"
    db.moves[1]["id"] = mid
    monkeypatch.setattr(sk.supabase, "select", lambda t, p: [dict(m) for m in db.moves if m["id"] == p["id"][3:]])
    monkeypatch.setattr(sk.supabase, "select_all", lambda t, p: [dict(m) for m in db.moves])
    monkeypatch.setattr(sk.supabase, "delete", lambda t, f: db.moves.remove(next(m for m in db.moves if m["id"] == f["id"][3:])))
    sk.delete_move(mid)
    assert sk.on_hand(db.moves)[E] == 4 and shelf_at_counts(db.moves)[(E, "2026-12-03")] == 4


def test_a_late_match_before_a_count_keeps_that_count(monkeypatch):
    moves = [{"id": "c1", "item_id": E, "kind": "count", "qty": 3, "move_date": "2026-11-27"}]                                  # 3 counted 27/11
    store = {"moves": [dict(m) for m in moves]}
    monkeypatch.setattr(pu, "has_v30", lambda: True)
    monkeypatch.setattr(pu.supabase, "select", lambda t, p: [{"bill_date": "2026-11-20", "bill_no": "A1", "purpose": "stock", "receive_stock": True}])
    monkeypatch.setattr(pu.supabase, "select_all", lambda t, p: [dict(m) for m in store["moves"]])
    monkeypatch.setattr(pu.supabase, "update", lambda t, f, v: [m.update(v) for m in store["moves"] if m["id"] == f["id"][3:]])
    monkeypatch.setattr(pu.supabase, "insert", lambda t, rows: store["moves"].extend(rows) or rows)
    pu._receive_late({"id": "l1", "bill_id": "b1", "quantity": 2}, ITEMS[E])
    assert sk.on_hand(store["moves"])[E] == 3 and shelf_at_counts(store["moves"])[(E, "2026-11-27")] == 3
    assert [m["kind"] for m in store["moves"]] == ["count", "in"]                                                           # the receipt is still on record


def test_bill_detail_reports_the_saved_receive_choice(monkeypatch):
    monkeypatch.setattr(pu, "has_v16", lambda: True)
    monkeypatch.setattr(pu, "_machines", lambda: [])
    monkeypatch.setattr(pu, "_vendor_names", lambda: {})
    for saved, moves, want in ((False, [{"id": "x"}], False), (True, [], True), (None, [], True), (None, [{"id": "x"}], True)):     # null = received when matched
        monkeypatch.setattr(pu.supabase, "select", lambda t, p, s=saved, m=moves: [{"id": "b", "receive_stock": s}] if t == "purchase_bills" else m)
        monkeypatch.setattr(pu.supabase, "select_all", lambda t, p: [{"id": "l1", "item_id": None}] if t == "purchase_lines" else [])
        assert pu.bill_detail("66666666-6666-6666-6666-666666666666")["received_stock"] is want


def test_a_same_day_change_is_taken_by_that_days_count():
    # deleting a delivery dated the day of the count: in 10 (01/11), in 5 (07/12), sheet counted 12 on 07/12 -> stored -3
    led = [{"id": "m0", "item_id": E, "kind": "in", "qty": 10, "move_date": "2026-11-01"},
           {"id": "c1", "item_id": E, "kind": "count", "qty": -3, "move_date": "2026-12-07", "created_at": "2026-12-08T10:00"}]
    after = ledger.applied(led, ledger.reanchor(led, [{"item_id": E, "kind": "in", "move_date": "2026-12-07", "qty": -5}]))
    assert sk.on_hand(after)[E] == 12
    # a bill moved from 29/11 onto the count's day 30/11 (count saw 50 with the bill in): -10 and +10 both land on that count
    led = [{"id": "m0", "item_id": E, "kind": "in", "qty": 35, "move_date": "2026-11-01"}, {"id": "b", "item_id": E, "kind": "in", "qty": 10, "move_date": "2026-11-29"},
           {"id": "c1", "item_id": E, "kind": "count", "qty": 5, "move_date": "2026-11-30"}]
    rest = [m for m in led if m["id"] != "b"]
    after = ledger.applied(rest, ledger.reanchor(rest, [{**led[1], "qty": -10}, {"item_id": E, "kind": "in", "move_date": "2026-11-30", "qty": 10}]))
    assert sk.on_hand(after + [{"item_id": E, "qty": 10, "move_date": "2026-11-30"}], until="2026-11-30")[E] == 50


def test_a_same_day_recount_is_the_latest_word():
    led = [{"id": "m0", "item_id": E, "kind": "in", "qty": 10, "move_date": "2026-11-01"},
           {"id": "c1", "item_id": E, "kind": "count", "qty": -2, "move_date": "2026-12-03", "created_at": "2026-12-03T09:00"}]       # 8 in the morning
    assert ledger.reanchor(led, [{"item_id": E, "kind": "count", "move_date": "2026-12-03", "qty": 1}]) == {}                    # 9 later: stands
    # the morning count taken out: the afternoon one (saved after it) takes it
    led2 = led + [{"id": "c2", "item_id": E, "kind": "count", "qty": 1, "move_date": "2026-12-03", "created_at": "2026-12-03T15:00"}]
    assert ledger.reanchor([m for m in led2 if m["id"] != "c1"], [{**led[1], "qty": 2}]) == {"c2": -1}


def test_a_line_matched_the_day_it_was_counted_is_not_counted_twice(monkeypatch):
    store = {"moves": [{"id": "c1", "item_id": E, "kind": "count", "qty": 4, "move_date": "2026-12-03", "created_at": "t"}]}     # มีตอนนี้ 4 (the delivery)
    monkeypatch.setattr(pu, "has_v30", lambda: True)
    monkeypatch.setattr(pu.supabase, "select", lambda t, p: [{"bill_date": "2026-12-03", "bill_no": "A1", "purpose": "stock", "receive_stock": True}])
    monkeypatch.setattr(pu.supabase, "select_all", lambda t, p: [dict(m) for m in store["moves"]])
    monkeypatch.setattr(pu.supabase, "update", lambda t, f, v: [m.update(v) for m in store["moves"] if m["id"] == f["id"][3:]])
    monkeypatch.setattr(pu.supabase, "insert", lambda t, rows: store["moves"].extend(rows) or rows)
    pu._receive_late({"id": "l1", "bill_id": "b1", "quantity": 4}, ITEMS[E])
    assert sk.on_hand(store["moves"])[E] == 4


def test_adding_items_is_all_or_nothing(monkeypatch):
    deleted = []
    monkeypatch.setattr(sk, "has_v16", lambda: True)
    monkeypatch.setattr(sk, "today_th", lambda: TODAY)
    monkeypatch.setattr(sk, "items_with_aliases", lambda: [])

    def insert(table, rows):
        if table == "stock_moves":
            raise sk.supabase.SupabaseError("down")
        return [{**rows[0], "id": "new1"}]
    monkeypatch.setattr(sk.supabase, "insert", insert)
    monkeypatch.setattr(sk.supabase, "delete", lambda t, f: deleted.append((t, f)))
    with pytest.raises(sk.supabase.SupabaseError):
        sk.create_items_batch({"category": "สายพาน", "rows": [{"kind": "สายพาน", "model": "B-50", "qty": "2"}]})
    assert deleted == [("stock_items", {"id": "in.(new1)"})]                 # a retry starts clean


def test_a_hand_adjustment_reads_the_item_whatever_way_its_id_is_written(monkeypatch):
    db = FakeDb([{"id": "m0", "item_id": E, "kind": "in", "qty": 10, "move_date": "2026-11-01"}])
    db.install(monkeypatch)
    monkeypatch.setattr(sk.supabase, "select_all", lambda t, p: [{"id": E, "price_only": False}] if t == "stock_items" else [dict(m) for m in db.moves])
    monkeypatch.setattr(sk, "_machines", lambda: [])
    sk.add_move({"kind": "count", "item_id": E.upper(), "qty": 8, "move_date": "2026-12-01"})
    assert db.moves[-1]["qty"] == -2 and sk.on_hand(db.moves)[E] == 8


# ------------------------------------------------------------------ third review: the sheet's own count is the last word on the week's end
def test_a_sheet_keyed_over_a_same_day_hand_count_leaves_the_left_box(monkeypatch):
    db = FakeDb([{"id": "m0", "item_id": E, "kind": "in", "qty": 10, "move_date": "2026-11-20", "created_at": "2026-11-20T01:00:00"},
                 {"id": "h1", "item_id": E, "kind": "count", "qty": -2, "move_date": "2026-11-30", "created_at": "2026-11-30T09:00:00"}])   # นับได้ 8 on 30/11
    db.install(monkeypatch)
    sk.key_sheet(sheet([{"item_id": E, "out": "3", "left": "6"}]))
    assert sk.on_hand(db.moves)[E] == 6                                   # the paper's left box


def test_replacing_a_sheet_under_a_later_typed_hand_count_leaves_the_new_left_box(monkeypatch):
    old = {"id": "A", "week_from": "2026-11-24", "week_to": "2026-11-30"}
    db = FakeDb([{"id": "m0", "item_id": E, "kind": "in", "qty": 10, "move_date": "2026-11-20", "created_at": "2026-11-20T01:00:00"},
                 {"id": "a1", "item_id": E, "kind": "out", "qty": -3, "move_date": "2026-11-30", "sheet_id": "A", "created_at": "2026-12-01T01:00:00"},
                 {"id": "a2", "item_id": E, "kind": "count", "qty": -1, "move_date": "2026-11-30", "sheet_id": "A", "created_at": "2026-12-01T01:00:00"},
                 {"id": "h1", "item_id": E, "kind": "count", "qty": 1, "move_date": "2026-11-30", "created_at": "2026-12-02T08:00:00"}], [old])  # นับได้ 7, typed later
    db.install(monkeypatch)
    sk.key_sheet(sheet([{"item_id": E, "out": "3", "left": "6"}], replace=True))
    db.moves = [m for m in db.moves if m.get("sheet_id") != "A"]           # the cascade
    assert sk.on_hand(db.moves)[E] == 6


# ------------------------------------------------------------------ third review: a failed bill edit puts the bill back as it was
def test_a_bill_edit_that_fails_writing_its_lines_leaves_the_old_bill(monkeypatch):
    B = "44444444-4444-4444-4444-444444444444"
    lines = [{"id": "old1", "bill_id": B}]
    moves = [{"id": "s1", "item_id": E, "kind": "in", "qty": 2, "move_date": "2026-11-20", "purchase_line_id": "old1", "created_at": "2026-11-20T01:00:00"}]
    header = {"id": B, "source": "manual", "bill_date": "2026-11-20", "vendor_id": None, "receive_stock": True}
    calls = []

    def select(table, q):
        if table == "purchase_bills":
            return [dict(header)]
        return []

    def select_all(table, q):
        if table == "purchase_lines":
            return [dict(l) for l in lines]
        if table == "stock_moves":
            ids = q["purchase_line_id"][4:-1].split(",")
            return [dict(m) for m in moves if m["purchase_line_id"] in ids]
        return []

    def delete(table, f):
        calls.append(("delete", table, f))
        key, val = next(iter(f.items()))
        ids = val[4:-1].split(",") if val.startswith("in.") else [val[3:]]
        rows = lines if table == "purchase_lines" else moves
        rows[:] = [r for r in rows if r.get(key) not in ids]

    def update(table, f, v):
        calls.append(("update", table, v))
        if table == "purchase_bills":
            header.update(v)
        return []

    def write_lines(bill_id, bill, clean, items, suppliers):
        lines.append({"id": "new1", "bill_id": B})
        moves.append({"id": "s2", "item_id": E, "kind": "in", "qty": 5, "move_date": "2026-11-21", "purchase_line_id": "new1"})
        raise pu.supabase.SupabaseError("down")

    monkeypatch.setattr(pu, "_require", lambda: None)
    monkeypatch.setattr(pu, "has_v30", lambda: False)
    monkeypatch.setattr(pu, "items_with_aliases", lambda: list(ITEMS.values()))
    monkeypatch.setattr(pu.shops, "_load", lambda: [])
    monkeypatch.setattr(pu.shops, "of_kind", lambda k, s: [])
    monkeypatch.setattr(pu, "_machines", lambda: [])
    monkeypatch.setattr(pu, "clean_bill", lambda *a, **k: {"purpose": "stock", "new_vendor": None, "receive_stock": False,
                                                            "bill": {"bill_date": "2026-11-21", "vendor_id": None}})
    monkeypatch.setattr(pu, "_write_lines", write_lines)
    monkeypatch.setattr(pu.supabase, "select", select)
    monkeypatch.setattr(pu.supabase, "select_all", select_all)
    monkeypatch.setattr(pu.supabase, "delete", delete)
    monkeypatch.setattr(pu.supabase, "update", update)
    with pytest.raises(pu.supabase.SupabaseError):
        pu.update_bill(B, {})
    assert [l["id"] for l in lines] == ["old1"] and [m["id"] for m in moves] == ["s1"]
    assert header["bill_date"] == "2026-11-20" and header["receive_stock"] is True
