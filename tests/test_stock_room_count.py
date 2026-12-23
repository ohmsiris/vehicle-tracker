"""นับทั้งห้อง (owner, 23 Dec 2026: "only write those that don't match, counting the whole room would be tedious" -- one button for the whole
room): only the items that differ are typed; one save writes them as counts and every other stocked item as checked and matching. An item
that was not typed keeps its quantity and is never zeroed; nothing "matches" a minus; a shelf that moved while the room was counted refuses
the save."""
import re
from datetime import date

import pytest

from app import stock as sk, users

E = "11111111-1111-1111-1111-111111111111"
C = "22222222-2222-2222-2222-222222222222"
P = "33333333-3333-3333-3333-333333333333"
W = "44444444-4444-4444-4444-444444444444"
ITEMS = {
    E: {"id": E, "code": "E001", "name": "แมกเนติก Fuji SC-N1 220V", "active": True, "price_only": False},
    C: {"id": C, "code": "W001", "name": "ลวดเชื่อม Kobe 2.6", "active": True, "price_only": False},
    P: {"id": P, "code": "X010", "name": "มอเตอร์ 5HP", "active": True, "price_only": True},
    W: {"id": W, "code": "W005", "name": "ใบตัด", "active": True, "price_only": False},
}
TODAY = date(2026, 12, 23)
HAVE = {E: 3, C: 16, W: 2}
SEEN = {E: 3, C: 16, W: 2}


def room(rows, **kw):
    return {"move_date": "2026-12-23", "rows": rows, "rest_match": True, "seen": dict(SEEN), **kw}


def clean(data, have=None):
    return sk.clean_room(data, today=TODAY, items=ITEMS, have=HAVE if have is None else have)


# ------------------------------------------------------------------ the rules
def test_only_what_differs_is_typed_and_the_rest_is_written_as_matching():
    moves, left = clean(room([{"item_id": C, "counted": "12"}], counter="สมชาย"))
    assert {(m["item_id"], m["counted"]) for m in moves} == {(C, 12), (E, 3), (W, 2)}          # the others at the number the records hold
    assert all(m["kind"] == "count" and m["move_date"] == "2026-12-23" and m["notes"] == "นับทั้งห้อง 23/12/2569 (สมชาย)" for m in moves)
    assert left == [] and P not in {m["item_id"] for m in moves}                                # a price-only item has no shelf


def test_an_untyped_item_keeps_its_quantity_and_is_never_zeroed():
    moves, _ = clean(room([]))                                                                   # nothing typed: the whole room matches
    assert {m["item_id"]: m["counted"] for m in moves} == {E: 3, C: 16, W: 2}
    moves, _ = clean(room([{"item_id": E, "counted": "0"}]))                                     # none there is said by typing 0
    assert {m["item_id"]: m["counted"] for m in moves}[E] == 0


def test_without_the_rest_only_the_typed_rows_are_written_and_the_others_stay_unchecked():
    moves, left = clean(room([{"item_id": C, "counted": "12"}], rest_match=False))
    assert [(m["item_id"], m["counted"]) for m in moves] == [(C, 12)]
    assert {i["id"] for i in left} == {E, W}
    with pytest.raises(sk.InvalidStock, match="ยังไม่ได้ใส่จำนวนเลยสักแถว"):
        clean(room([], rest_match=False))


def test_nothing_matches_a_minus_it_has_to_be_counted():
    have = {**HAVE, W: -1}
    moves, left = clean(room([], seen={**SEEN, W: -1}), have)
    assert W not in {m["item_id"] for m in moves} and [i["id"] for i in left] == [W]
    moves, left = clean(room([{"item_id": W, "counted": "5"}], seen={**SEEN, W: -1}), have)      # typed: counted like any other
    assert {m["item_id"]: m["counted"] for m in moves}[W] == 5 and left == []


def test_a_shelf_that_moved_while_the_room_was_counted_refuses_the_whole_save():
    with pytest.raises(sk.RoomChanged, match=r"E001 แมกเนติก Fuji SC-N1 220V \(3 → 5\)"):
        clean(room([{"item_id": C, "counted": "12"}]), {**HAVE, E: 5})                            # a bill came in for E meanwhile
    moves, _ = clean(room([{"item_id": E, "counted": "4"}]), {**HAVE, E: 5})                     # typed: the number counted is the word
    assert {m["item_id"]: m["counted"] for m in moves}[E] == 4


def test_an_item_the_page_did_not_show_is_left_unchecked():
    moves, left = clean(room([], seen={E: 3, C: 16}))
    assert W not in {m["item_id"] for m in moves} and [i["id"] for i in left] == [W]


def test_a_bad_row_is_named_and_nothing_is_written():
    for rows, msg in (([{"item_id": C, "counted": "สิบ"}], "W001 ลวดเชื่อม Kobe 2.6: จำนวนที่นับได้ต้องเป็นตัวเลข"),
                      ([{"item_id": C, "counted": "-1"}], "W001 ลวดเชื่อม Kobe 2.6: จำนวนที่นับได้ไม่ถูกต้อง"),
                      ([{"item_id": P, "counted": "1"}], "X010 มอเตอร์ 5HP: รายการนี้ไม่ได้เก็บสต็อกแล้ว"),
                      ([{"item_id": C, "counted": "1"}, {"item_id": C, "counted": "2"}], "ใส่ซ้ำสองแถว"),
                      ([{"item_id": "nope", "counted": "1"}], "ไม่พบรายการนี้")):
        with pytest.raises(sk.InvalidStock, match=re.escape(msg)):
            clean(room(rows))
    with pytest.raises(sk.InvalidStock, match="วันที่นับยังมาไม่ถึง"):
        clean(room([], move_date="2026-12-24"))
    with pytest.raises(sk.InvalidStock, match="วันที่นับไม่ถูกต้อง"):
        clean(room([], move_date="23/12/2569"))


def test_the_last_room_count_is_read_from_its_moves():
    rows = [{"item_id": E, "qty": 0, "move_date": "2026-12-23"}, {"item_id": C, "qty": -4, "move_date": "2026-12-23"},
            {"item_id": W, "qty": 0, "move_date": "2026-12-23"}, {"item_id": E, "qty": -1, "move_date": "2026-11-30"}]
    assert sk.last_room_count(rows) == {"date": "2026-12-23", "checked": 3, "differ": 1}
    assert sk.last_room_count([]) is None


# ------------------------------------------------------------------ the save
class FakeDb:
    def __init__(self, moves):
        self.moves, self.inserted, self.updated = list(moves), [], []

    def install(self, monkeypatch):
        monkeypatch.setattr(sk, "has_v16", lambda: True)
        monkeypatch.setattr(sk, "today_th", lambda: TODAY)
        monkeypatch.setattr(sk, "items_with_aliases", lambda: list(ITEMS.values()))
        monkeypatch.setattr(sk, "_moves", lambda: [dict(m) for m in self.moves])
        monkeypatch.setattr(sk, "overview", lambda: {"items": []})
        monkeypatch.setattr(sk.supabase, "insert", self.insert)
        monkeypatch.setattr(sk.supabase, "update", self.update)

    def insert(self, table, rows):
        self.inserted.append((table, rows))
        self.moves += rows
        return rows

    def update(self, table, flt, values):
        self.updated.append((flt["id"][3:], values))
        for m in self.moves:
            if m.get("id") == flt["id"][3:]:
                m.update(values)
        return []


def shelf():
    return [{"id": "e0", "item_id": E, "kind": "in", "qty": 3, "move_date": "2026-12-01"},
            {"id": "c0", "item_id": C, "kind": "in", "qty": 16, "move_date": "2026-12-01"},
            {"id": "w0", "item_id": W, "kind": "in", "qty": 2, "move_date": "2026-12-01"}]


def test_one_save_writes_the_typed_counts_and_the_rest_as_matching(monkeypatch):
    db = FakeDb(shelf())
    db.install(monkeypatch)
    out = sk.count_room(room([{"item_id": C, "counted": "12"}]))
    written = dict(db.inserted)["stock_moves"]
    assert {(m["item_id"], m["kind"], m["qty"]) for m in written} == {(C, "count", -4), (E, "count", 0), (W, "count", 0)}
    assert all("counted" not in m for m in written)
    assert sk.on_hand(db.moves) == {E: 3, C: 12, W: 2}                                           # only the one typed moved
    assert out["written"] == 3 and out["differ"] == 1 and out["left"] == []


def test_the_item_below_nothing_is_named_after_the_save(monkeypatch):
    db = FakeDb(shelf() + [{"id": "w1", "item_id": W, "kind": "out", "qty": -3, "move_date": "2026-12-22"}])
    db.install(monkeypatch)
    out = sk.count_room(room([], seen={**SEEN, W: -1}))
    assert out["left"] == ["W005 ใบตัด"] and W not in {m["item_id"] for m in dict(db.inserted)["stock_moves"]}
    assert sk.on_hand(db.moves)[W] == -1                                                         # flagged, not explained away


def test_a_count_dated_earlier_compares_with_that_days_shelf_and_keeps_a_later_count(monkeypatch):
    db = FakeDb(shelf() + [{"id": "c1", "item_id": C, "kind": "in", "qty": 4, "move_date": "2026-12-22"},                    # a bill the day after the count
                           {"id": "c2", "item_id": C, "kind": "count", "qty": -2, "move_date": "2026-12-22", "created_at": "2026-12-22T10:00:00"}])   # 18 on 22/12
    db.install(monkeypatch)
    sk.count_room(room([{"item_id": C, "counted": "15"}], move_date="2026-12-21", seen={E: 3, C: 16, W: 2}))               # 16 that day: 1 short
    assert dict(db.inserted)["stock_moves"][0]["qty"] == -1
    assert sk.on_hand(db.moves, until="2026-12-22")[C] == 18                                     # the later count still shows what it counted
    assert db.updated == [("c2", {"qty": -1})]


def test_a_refused_save_writes_nothing(monkeypatch):
    db = FakeDb(shelf())
    db.install(monkeypatch)
    with pytest.raises(sk.RoomChanged):
        sk.count_room(room([], seen={**SEEN, E: 2}))
    assert db.inserted == [] and db.updated == []


def test_a_failed_write_puts_the_later_count_back(monkeypatch):
    db = FakeDb(shelf() + [{"id": "c2", "item_id": C, "kind": "count", "qty": -2, "move_date": "2026-12-23", "created_at": "2026-12-23T10:00:00"}])
    db.install(monkeypatch)

    def insert(table, rows):
        raise sk.supabase.SupabaseError("down")
    monkeypatch.setattr(sk.supabase, "insert", insert)
    with pytest.raises(sk.supabase.SupabaseError):
        sk.count_room(room([{"item_id": C, "counted": "10"}], move_date="2026-12-20"))
    assert sk.on_hand(db.moves)[C] == 14                                                         # as before


# ------------------------------------------------------------------ the page
def test_the_page_is_part_of_the_stock_menu():
    assert "#stock-count" in users.MENUS["stock"]["also"]
    assert users.allowed(["stock"], "/api/stock/room") and not users.allowed(["purchases"], "/api/stock/room")


def test_the_page_follows_the_agreed_design():
    html = open("static/index.html", encoding="utf-8").read()
    js = open("static/buy.js", encoding="utf-8").read()
    view = html[html.index('<section id="stockCountView"'):html.index('<section id="settingsView"')]
    assert len(re.findall(r"<button", view)) == 2                                               # ← สต็อก and ONE save for the whole room
    assert "ที่ไม่ได้ใส่ = ตรง คงยอดเดิม ไม่ถูกปรับเป็น 0" in view and "ของหมดจริงใส่ 0" in view
    part = js[js.index("// ================================================================== นับทั้งห้อง"):js.index("// ================================================================== what a bill is")]
    assert 'inputmode: "decimal"' in part and '"ArrowDown"' in part and "localStorage" in part  # numpad, keys, kept on the device
    assert "buMoney(" in part and "rest_match" in part and "/api/stock/room" in part            # money with 2 decimals; one save
    assert not re.search(r"[\U0001F300-\U0001FAFF☀-➿]", part), "no emojis"
    assert 'h === "stock-count"' in open("static/fleet.js", encoding="utf-8").read()
    assert '"stockCount"' in open("static/app.js", encoding="utf-8").read()
    css = open("static/app.css", encoding="utf-8").read()
    assert "main:has(#stockCountView:not([hidden])) { max-width: 1840px; }" in css and ".rccols { columns: 3 400px;" in css
