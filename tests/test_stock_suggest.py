"""รอจับคู่ suggests (app/stock_suggest.py, owner 16 Dec 2026): one suggestion per waiting line, nothing changes until he confirms it."""
import json

import pytest

from app import purchase_extraction as px
from app import purchasing as pu
from app import stock_suggest as ss

LC1D32 = {"id": "i-lc1d32", "name": "แมกเนติก Schneider LC1D32M7 220V", "kind": "แมกเนติก", "brand": "Schneider", "model": "LC1D32M7", "spec": "220V",
          "category": "ไฟฟ้า", "unit": "ตัว", "code": "E029", "aliases": ["LC1D32M7"]}
SC_N2 = {"id": "i-scn2", "name": "แมกเนติก Fuji SC-N2 220V", "kind": "แมกเนติก", "brand": "Fuji", "model": "SC-N2", "spec": "220V",
         "category": "ไฟฟ้า", "unit": "ตัว", "code": "E020", "aliases": ["SC-N2"]}
BEARING = {"id": "i-6308", "name": "ลูกปืนเม็ดกลม 6308-2Z", "kind": "ลูกปืนเม็ดกลม", "brand": None, "model": "6308-2Z", "spec": None,
           "category": "ลูกปืน", "unit": "ตลับ", "code": "R019", "aliases": ["6308-2Z"]}
ITEMS = [LC1D32, SC_N2, BEARING]


def entry(**kw):
    base = {"line": 1, "is": "contactor", "action": "new", "match": 0, "kind": "แมกเนติก", "brand": "Schneider", "model": "LC1D25M7", "spec": "220V",
            "category": "ไฟฟ้า", "unit": "ตัว", "brand_from": "code", "not_stock_reason": "", "sure": True}
    return {**base, **kw}


LINE = {"id": "l1", "description": "แมกเนติก LC1-D25.. 40A 220VAC", "product_code": None}


# ------------------------------------------------------------------ the AI's answer -> the suggestion kept
def test_a_new_part_keeps_its_parts_and_where_the_brand_came_from():
    s = ss.finalize(entry(), LINE, ITEMS, [])
    assert s["action"] == "new" and s["item"]["model"] == "LC1D25M7" and s["brand_from"] == "code" and s["sure"]


def test_an_unknown_brand_is_never_sure_and_offers_brands_shop_first():
    s = ss.finalize(entry(brand="", brand_from="none"), LINE, ITEMS, ["Mitsubishi"])
    assert not s["sure"] and s["brand_from"] == "none"
    assert s["choices"][0] == "Mitsubishi" and {"Schneider", "Fuji"} <= set(s["choices"])


def test_a_bearing_needs_no_brand():
    s = ss.finalize(entry(kind="ลูกปืนเม็ดเรียว", brand="", model="30309", spec="", brand_from="none"), {"description": "ลูกปืน 30309"}, ITEMS, [])
    assert s["sure"]


def test_a_brand_said_to_be_on_the_bill_must_be_on_the_bill():
    assert not ss.finalize(entry(brand_from="bill"), LINE, ITEMS, [])["sure"]
    assert ss.finalize(entry(brand="SKF", kind="ลูกปืนเม็ดกลม", brand_from="bill"), {"description": "ลูกปืน SKF 6309-2RS1"}, ITEMS, [])["sure"]


def test_a_shop_brand_must_be_this_shops():
    assert not ss.finalize(entry(brand_from="shop"), LINE, ITEMS, ["Fuji"])["sure"]
    assert ss.finalize(entry(brand_from="shop"), LINE, ITEMS, ["Schneider"])["sure"]


def test_a_brand_is_spelled_as_the_stock_spells_it():
    assert ss.finalize(entry(brand="schneider"), LINE, ITEMS, [])["item"]["brand"] == "Schneider"


def test_a_match_points_at_an_item_and_a_wrong_number_becomes_a_new_item():
    assert ss.finalize(entry(action="match", match=2), LINE, ITEMS, [])["item_id"] == "i-scn2"
    assert ss.finalize(entry(action="match", match=9, sure=True), LINE, ITEMS, [])["action"] == "new"
    assert not ss.finalize(entry(action="match", match=9, sure=True), LINE, ITEMS, [])["sure"]


def test_not_stock_keeps_only_a_known_reason():
    assert ss.finalize(entry(action="not_stock", not_stock_reason="labour"), LINE, ITEMS, [])["reason"] == "labour"
    assert ss.finalize(entry(action="not_stock", not_stock_reason=""), LINE, ITEMS, [])["reason"] == "other"


# ------------------------------------------------------------------ what the page gets
def test_the_page_gets_the_standard_name_and_never_the_raw_answer():
    raw = ss.finalize(entry(), LINE, ITEMS, [])
    row = ss.decorate([{**LINE, "suggestion": raw}], ITEMS)[0]
    assert "suggestion" not in row and not row["pending"]
    v = row["suggest"]
    assert v["action"] == "new" and v["name"] == "แมกเนติก Schneider LC1D25M7 220V" and v["why"] == "ยี่ห้อ: ดูจากรหัสรุ่น" and v["sure"]
    assert "is" not in v                                                          # the AI's own words stay on the server


def test_a_new_name_that_exists_already_is_that_item():
    raw = ss.finalize(entry(model="LC1D32M7"), LINE, ITEMS, [])
    v = ss.decorate([{**LINE, "suggestion": raw}], ITEMS)[0]["suggest"]
    assert v["action"] == "match" and v["item_id"] == "i-lc1d32"


def test_a_line_whose_text_finds_an_item_shows_it_even_without_a_suggestion():
    v = ss.decorate([{"id": "l2", "description": "คอนแทคเตอร์ SC-N2 220V"}], ITEMS)[0]
    assert v["suggest"]["action"] == "match" and v["suggest"]["item_id"] == "i-scn2" and not v["pending"]


def test_the_code_column_finds_the_item_too():
    v = ss.decorate([{"id": "l3", "description": "แมกเนติก 50A 220VAC", "product_code": "LC1D32M7"}], ITEMS)[0]
    assert v["suggest"]["item_id"] == "i-lc1d32"


def test_a_line_without_a_suggestion_is_pending():
    assert ss.decorate([{"id": "l4", "description": "โอเวอร์โหลด 12-18A 10HP"}], ITEMS)[0]["pending"]


def test_a_missing_brand_shows_as_needing_one():
    raw = ss.finalize(entry(brand="", brand_from="none"), LINE, ITEMS, [])
    v = ss.decorate([{**LINE, "suggestion": raw}], ITEMS)[0]["suggest"]
    assert v["needs_brand"] and not v["sure"] and v["choices"]


def test_a_bearing_name_has_no_brand_but_the_brand_is_kept():
    raw = ss.finalize(entry(kind="ลูกปืนเม็ดกลม", brand="SKF", model="6309-2RS1", spec="", brand_from="bill"), {"description": "ลูกปืน SKF 6309-2RS1"}, ITEMS, [])
    v = ss.decorate([{"id": "l5", "description": "ลูกปืน SKF 6309-2RS1", "suggestion": raw}], ITEMS)[0]["suggest"]
    assert v["name"] == "ลูกปืนเม็ดกลม 6309-2RS1" and v["brand"] == "SKF"


# ------------------------------------------------------------------ one name typed -> its parts
KINDS = ["แมกเนติก", "โอเวอร์โหลด", "ลูกปืนเม็ดกลม", "เทปพันสายไฟ"]
BRANDS = ["Schneider", "Fuji", "SKF"]


@pytest.mark.parametrize("name, parts", [
    ("แมกเนติก Schneider LC1D25M7 220V", ("แมกเนติก", "Schneider", "LC1D25M7", "220V")),
    ("โอเวอร์โหลด schneider LRD21 12-18A", ("โอเวอร์โหลด", "Schneider", "LRD21", "12-18A")),
    ("เทปพันสายไฟ", ("เทปพันสายไฟ", "", "", "")),
    ("คอนแทคช่วย Schneider LADN11 1NO+1NC", ("คอนแทคช่วย", "Schneider", "LADN11", "1NO+1NC")),
])
def test_a_typed_name_splits_into_its_parts(name, parts):
    p = ss.parse_name(name, {}, KINDS, BRANDS)
    assert (p["kind"], p["brand"], p["model"], p["spec"]) == parts


def test_a_typed_bearing_keeps_the_suggested_brand():
    p = ss.parse_name("ลูกปืนเม็ดกลม 6309-2RS1", {"brand": "SKF", "category": "ลูกปืน", "unit": "ตลับ"}, KINDS, BRANDS)
    assert (p["kind"], p["model"], p["brand"], p["category"], p["unit"]) == ("ลูกปืนเม็ดกลม", "6309-2RS1", "SKF", "ลูกปืน", "ตลับ")


# ------------------------------------------------------------------ what is asked
def test_the_prompt_has_the_stock_the_shop_the_owners_not_stock_lines_and_the_code_column():
    p = ss.build_prompt([{"description": "แมกเนติก LC1-D25 220VAC", "product_code": "LC1D25M7", "quantity": 2, "unit": "EA", "unit_cost": 1369.6}], ITEMS,
                        "สุขอนันต์การไฟฟ้า", [{"description": "แมกเนติก LC1-D32", "item_id": "i-lc1d32"}], ["ข้องอเชื่อมหนา 4\""])
    assert "#1 E029 แมกเนติก Schneider LC1D32M7 220V" in p and "สุขอนันต์การไฟฟ้า" in p and "-> แมกเนติก Schneider LC1D32M7 220V" in p
    assert "ข้องอเชื่อมหนา" in p and "[code column: LC1D25M7]" in p and "1,369.60 baht each" in p


def test_the_answer_schema_has_no_unions_and_every_field_required():
    s = ss.OUTPUT_SCHEMA["properties"]["lines"]["items"]
    assert "anyOf" not in json.dumps(ss.OUTPUT_SCHEMA)
    assert set(s["required"]) == set(s["properties"])


def test_the_bill_reader_keeps_the_code_column_within_the_union_limit():
    line = px.SCHEMA["properties"]["line_items"]["items"]
    assert "product_code" in line["required"] and line["properties"]["product_code"]["type"] == "string"
    assert json.dumps(px.SCHEMA).count('"anyOf"') <= 16
    assert "product_code" in px.SYSTEM_PROMPT


def test_a_saved_line_keeps_its_code_column():
    out = pu.clean_bill({"bill_date": "2026-12-16", "vat_mode": "none", "lines": [{"description": "แมกเนติก", "product_code": " LC1D25M7 ", "quantity": 1, "unit_price": 1}]},
                        today=__import__("datetime").date(2026, 12, 16), vendors=set(), items=set(), machines=set())
    assert out["lines"][0]["product_code"] == "LC1D25M7"


def test_the_migration_adds_the_two_columns():
    sql = open("schema_v120.sql", encoding="utf-8").read()
    assert "add column if not exists product_code text" in sql and "add column if not exists suggestion jsonb" in sql


# ------------------------------------------------------------------ the owner's confirm, against a fake database
class Fake:
    def __init__(self, line, items):
        self.line = dict(line)
        self.items = [dict(i) for i in items]
        self.inserted, self.updated, self.linked = [], [], []

    def install(self, monkeypatch):
        monkeypatch.setattr(pu, "has_v16", lambda: True)
        monkeypatch.setattr(ss, "items_with_aliases", lambda: [dict(i) for i in self.items])
        monkeypatch.setattr(ss.supabase, "select", lambda t, p: [dict(self.line)])
        monkeypatch.setattr(ss.supabase, "update", lambda t, f, v: self.updated.append((t, v)) or [])
        monkeypatch.setattr(ss.supabase, "insert", self.insert)
        monkeypatch.setattr(pu, "link_line", lambda line_id, data: self.linked.append(data) or {"lines": []})
        monkeypatch.setattr(pu, "_learn", lambda item_id, word, taken: self.inserted.append(("alias", item_id, word)))
        monkeypatch.setattr(pu, "waiting_lines", lambda: {"lines": []})

    def insert(self, table, rows):
        self.inserted.append((table, rows))
        if table == "stock_items":
            row = {**rows[0], "id": "new-id"}
            self.items.append({**row, "aliases": []})
            return [row]
        return rows


def test_confirming_a_new_item_makes_it_the_standard_way_and_links_the_line(monkeypatch):
    raw = ss.finalize(entry(), LINE, ITEMS, [])
    f = Fake({**LINE, "item_id": None, "unit": "EA", "brand": None, "suggestion": raw, "product_code": "LC1D25M7"}, ITEMS)
    f.install(monkeypatch)
    ss.act("00000000-0000-0000-0000-000000000001", {"accept": True})
    made = next(r for t, r in f.inserted if t == "stock_items")[0]
    assert made["name"] == "แมกเนติก Schneider LC1D25M7 220V" and made["code"] == "E030" and made["unit"] == "ตัว" and made["category"] == "ไฟฟ้า"
    assert f.linked == [{"item_id": "new-id"}]
    assert ("alias", "new-id", "LC1D25M7") in f.inserted                         # the code column is learned
    assert ("purchase_lines", {"brand": "Schneider"}) in f.updated


def test_a_typed_name_that_exists_links_to_that_item(monkeypatch):
    f = Fake({**LINE, "item_id": None, "suggestion": None}, ITEMS)
    f.install(monkeypatch)
    ss.act("00000000-0000-0000-0000-000000000001", {"accept": True, "name": "แมกเนติก fuji SC-N2 220V"})
    assert f.linked == [{"item_id": "i-scn2"}] and not [t for t, _ in f.inserted if t == "stock_items"]


def test_no_brand_no_confirm_until_one_is_picked(monkeypatch):
    raw = ss.finalize(entry(brand="", brand_from="none"), LINE, ITEMS, [])
    f = Fake({**LINE, "item_id": None, "suggestion": raw}, ITEMS)
    f.install(monkeypatch)
    with pytest.raises(pu.InvalidPurchase):
        ss.act("00000000-0000-0000-0000-000000000001", {"accept": True})
    ss.act("00000000-0000-0000-0000-000000000001", {"brand": "Fuji"})
    saved = f.updated[-1][1]["suggestion"]
    assert saved["item"]["brand"] == "Fuji" and saved["brand_from"] == "owner" and saved["sure"]
    assert not f.linked and not f.inserted                                       # picking a brand changes nothing in the stock


def test_a_thing_with_no_brand_is_named_by_the_rest_once_the_owner_says_so(monkeypatch):
    # owner, 23 Dec 2026: กระดาษทราย #120 -- "ไม่ทราบยี่ห้อ" with five brands to pick from, and no way to say it has none
    raw = ss.finalize(entry(brand="", brand_from="none"), LINE, ITEMS, [])
    f = Fake({**LINE, "item_id": None, "suggestion": raw}, ITEMS)
    f.install(monkeypatch)
    ss.act("00000000-0000-0000-0000-000000000001", {"no_brand": True})
    saved = f.updated[-1][1]["suggestion"]
    assert saved["no_brand"] and saved["item"]["brand"] == "" and saved["sure"] and not f.linked and not f.inserted   # nothing in the stock yet
    v = ss.decorate([{**LINE, "suggestion": saved}], ITEMS)[0]["suggest"]
    assert not v["needs_brand"] and v["sure"] and v["name"] == ss.compose_name(raw["item"]["kind"], "", raw["item"]["model"], raw["item"]["spec"])
    assert "ไม่ทราบยี่ห้อ" not in v["name"]
    ss.act("00000000-0000-0000-0000-000000000001", {"brand": "Fuji"})                # a brand picked after all wins
    again = f.updated[-1][1]["suggestion"]
    assert again["item"]["brand"] == "Fuji" and not again["no_brand"] and again["brand_from"] == "owner"
    js = open("static/buy.js", encoding="utf-8").read()
    assert 'text: "ไม่มียี่ห้อ"' in js and "no_brand: true" in js


def test_a_linked_line_cannot_be_confirmed_again(monkeypatch):
    f = Fake({**LINE, "item_id": "i-scn2", "suggestion": None}, ITEMS)
    f.install(monkeypatch)
    with pytest.raises(pu.InvalidPurchase):
        ss.act("00000000-0000-0000-0000-000000000001", {"accept": True})


def test_confirm_all_takes_only_the_sure_ones(monkeypatch):
    calls = []
    monkeypatch.setattr(pu, "has_v16", lambda: True)
    monkeypatch.setattr(pu, "waiting_lines", lambda: {"lines": [{"id": "a", "suggest": {"sure": True}}, {"id": "b", "suggest": {"sure": False}}, {"id": "c", "suggest": None}]})
    monkeypatch.setattr(ss, "act", lambda line_id, data: calls.append(line_id))
    out = ss.accept_all(["a", "b", "c"])
    assert calls == ["a"] and out["accepted"] == 1 and out["failed"] == []


def test_the_call_uses_the_opus_shape(monkeypatch):
    sent = {}

    class Client:
        class beta:
            class messages:
                @staticmethod
                def create(**kw):
                    sent.update(kw)
                    block = type("B", (), {"type": "text", "text": json.dumps({"lines": [entry()]})})()
                    return type("R", (), {"content": [block]})()
    monkeypatch.setattr("app.extraction.get_client", lambda: Client)
    out = ss.ask([LINE], ITEMS, "ร้าน", [], [])
    assert out[0]["model"] == "LC1D25M7"
    assert "thinking" not in sent and sent["output_config"]["effort"] and sent["output_config"]["format"]["schema"] is ss.OUTPUT_SCHEMA


# ------------------------------------------------------------------ a bill's unit vs the shelf's (ลัง vs แพ็ก)
ROD = {"id": "i-rod", "name": "ลวดเชื่อม Yawata 308L-16 2.6 มม. (แพ็ก 1 กก.)", "unit": "แพ็ก", "unit_sizes": {"ลัง": 20}, "aliases": []}


@pytest.mark.parametrize("line_unit, item, factor", [
    ("ลัง", ROD, 20.0), ("แพ็ก", ROD, 1.0), (None, ROD, 1.0), ("กล่อง", ROD, None),
    ("EA", {"unit": "ตัว"}, 1.0), ("PCS", {"unit": "อัน"}, 1.0), ("เมตร", {"unit": "ม้วน"}, None), ("ม้วน", {"unit": None}, 1.0),
])
def test_how_many_shelf_units_one_bill_unit_is(line_unit, item, factor):
    assert pu.unit_factor(line_unit, item) == factor


def test_unit_sizes_are_typed_as_text():
    assert pu.parse_unit_sizes("ลัง=20, กล่อง = 10") == {"ลัง": 20, "กล่อง": 10}
    assert pu.parse_unit_sizes("") == {}
    for bad in ("ลัง20", "ลัง=x", "ลัง=0"):
        with pytest.raises(ValueError):
            pu.parse_unit_sizes(bad)


def test_prices_are_compared_per_shelf_unit():
    r = pu.to_stock_unit({"unit": "ลัง", "quantity": 1, "unit_cost": 6800, "unit_cost_ex_vat": 6355.14}, ROD)
    assert r["unit"] == "แพ็ก" and r["quantity"] == 20 and r["unit_cost"] == 340 and r["bill_unit"] == "ลัง"


def test_a_late_link_puts_twenty_packs_on_the_shelf():
    m = pu.late_receipt({"id": "l", "quantity": 1, "unit": "ลัง"}, {"bill_date": "2026-12-16", "purpose": "stock"}, ROD, [])
    assert m["qty"] == 20


def test_a_unit_the_item_does_not_know_is_asked_then_kept(monkeypatch):
    updated = []
    monkeypatch.setattr(pu, "_require", lambda: None)
    monkeypatch.setattr(pu, "items_with_aliases", lambda: [dict(ROD, unit_sizes={})])
    monkeypatch.setattr(pu.supabase, "select", lambda t, p: [{"id": "00000000-0000-0000-0000-000000000009", "bill_id": "b", "description": "ลวดเชื่อม 308-16 2.6",
                                                             "unit": "ลัง", "quantity": 1, "item_id": None}])
    monkeypatch.setattr(pu.supabase, "update", lambda t, f, v: updated.append((t, v)))
    monkeypatch.setattr(pu, "_learn", lambda *a: None)
    monkeypatch.setattr(pu, "_receive_late", lambda line, item: updated.append(("late", item["unit_sizes"])))
    monkeypatch.setattr(pu, "waiting_lines", lambda: {"lines": []})
    monkeypatch.setattr(pu, "_uuid_or_none", lambda v, what, known=None: v)
    with pytest.raises(pu.InvalidPurchase, match="หน่วยไม่ตรง"):
        pu.link_line("00000000-0000-0000-0000-000000000009", {"item_id": "i-rod"})
    assert not updated
    pu.link_line("00000000-0000-0000-0000-000000000009", {"item_id": "i-rod", "per_unit": 20})
    assert ("stock_items", {"unit_sizes": {"ลัง": 20}}) in updated and ("late", {"ลัง": 20}) in updated


def test_a_suggested_match_in_another_unit_is_not_sure():
    v = ss.decorate([{"id": "l", "description": "ลวดเชื่อม 308-16", "unit": "ลัง", "suggestion": {"action": "match", "item_id": "i-rod", "sure": True}}],
                    [dict(ROD, unit_sizes={})])[0]["suggest"]
    assert not v["sure"] and "1 ลัง = กี่ แพ็ก" in v["unit_ask"]
    v = ss.decorate([{"id": "l", "description": "ลวดเชื่อม 308-16", "unit": "ลัง", "suggestion": {"action": "match", "item_id": "i-rod", "sure": True}}], [ROD])[0]["suggest"]
    assert v["sure"] and "unit_ask" not in v


def test_the_migration_adds_unit_sizes():
    assert "add column if not exists unit_sizes jsonb" in open("schema_v121.sql", encoding="utf-8").read()
