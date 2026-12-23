from datetime import date

import pytest

from app import purchasing as pu
from app import stock as sk

TODAY = date(2026, 10, 23)
ITEM = "11111111-1111-1111-1111-111111111111"
VENDOR = "22222222-2222-2222-2222-222222222222"
MACHINE = "33333333-3333-3333-3333-333333333333"


def bill(**kw):
    base = {"bill_date": "2026-10-20", "vat_mode": "none", "lines": [{"description": "ลูกปืน 6205", "quantity": 2, "unit_price": 100}]}
    return {**base, **kw}


def clean(data):
    return pu.clean_bill(data, today=TODAY, vendors={VENDOR}, items={ITEM}, machines={MACHINE})


# ------------------------------------------------------------- what one unit really cost
def test_a_line_without_an_amount_gets_quantity_times_price():
    out = clean(bill())
    assert out["lines"][0]["line_total"] == 200 and out["bill"]["total"] == 200
    assert out["lines"][0]["unit_cost"] == 100 and out["lines"][0]["unit_cost_ex_vat"] == 100


def test_vat_added_at_the_bottom_is_part_of_the_cost():
    out = clean(bill(vat_mode="excluded", total=214))
    assert out["lines"][0]["unit_cost"] == pytest.approx(107)
    assert out["lines"][0]["unit_cost_ex_vat"] == pytest.approx(100)


def test_vat_already_in_the_price_is_taken_out_for_the_ex_vat_cost():
    out = clean(bill(vat_mode="included", total=200))
    assert out["lines"][0]["unit_cost"] == pytest.approx(100)
    assert out["lines"][0]["unit_cost_ex_vat"] == pytest.approx(93.4579, rel=1e-4)


def test_a_bill_discount_is_spread_over_the_lines():
    lines = [{"description": "a", "quantity": 1, "line_total": 300}, {"description": "b", "quantity": 2, "line_total": 100}]
    out = clean(bill(lines=lines, total=360))                  # 10 % off the whole bill
    assert [ln["unit_cost"] for ln in out["lines"]] == [pytest.approx(270), pytest.approx(45)]


def test_a_total_far_from_the_lines_is_not_trusted():
    costs = pu.line_costs([{"quantity": 1, "line_total": 100}], "none", 1000)   # a misread total, or half the bill typed
    assert costs[0]["unit_cost"] == 100


def test_no_quantity_means_no_unit_cost():
    assert pu.line_costs([{"quantity": None, "line_total": 50}], "none", 50)[0]["unit_cost"] is None


# ------------------------------------------------------------- what is refused
@pytest.mark.parametrize("data,msg", [
    (bill(bill_date="2569-10-20"), "พ.ศ."),
    (bill(bill_date="2027-01-01"), "อนาคต"),
    (bill(bill_date=""), "วันที่"),
    (bill(lines=[]), "ยังไม่มีรายการ"),
    (bill(lines=[{"description": "", "quantity": 1}]), "ชื่อรายการ"),
    (bill(lines=[{"description": "x", "quantity": 0}]), "จำนวน"),
    (bill(vat_mode="maybe"), "VAT"),
    (bill(vendor_id="44444444-4444-4444-4444-444444444444"), "ไม่พบร้าน"),
    (bill(branch="ลพบุรี"), "สาขา"),
])
def test_what_a_bill_may_not_be(data, msg):
    with pytest.raises(pu.InvalidPurchase, match=msg):
        clean(data)


def test_a_known_vendor_wins_over_a_new_one_and_a_new_item_replaces_a_link():
    out = clean(bill(vendor_id=VENDOR, new_vendor="ร้านใหม่", lines=[{"description": "สายพาน B-82", "quantity": 1, "line_total": 150,
                                                                       "item_id": ITEM, "new_item": {"name": "สายพาน B-82"}, "machine_id": MACHINE}]))
    assert out["new_vendor"] is None and out["bill"]["vendor_id"] == VENDOR
    ln = out["lines"][0]
    assert ln["item_id"] is None and ln["new_item"]["name"] == "สายพาน B-82" and ln["machine_id"] == MACHINE


def test_stock_is_not_received_unless_asked():
    assert clean(bill())["receive_stock"] is False
    assert clean(bill(receive_stock=True))["receive_stock"] is True


# ------------------------------------------------------------- finding the item and comparing prices
def test_a_bill_line_finds_its_item_by_the_items_words():
    items = [{"id": "a", "name": "ลูกปืน 6205-2RS", "aliases": ["6205"]}, {"id": "b", "name": "ลูกปืน 6205-2RS NSK", "aliases": []}]
    assert pu.match_item("ลูกปืน 6205-2RS NSK ญี่ปุ่น", items)["id"] == "b"       # the longest word wins
    assert pu.match_item("BRG 6205 zz", items)["id"] == "a"
    assert pu.match_item("สายพาน B-82", items) is None


def test_prices_show_the_last_the_lowest_and_each_supplier():
    rows = [
        {"bill_date": "2026-09-01", "vendor": "ร้าน ก", "unit_cost": 120, "unit_cost_ex_vat": 112.15, "quantity": 2, "unit": "ตัว"},
        {"bill_date": "2026-10-01", "vendor": "ร้าน ข", "unit_cost": 95, "unit_cost_ex_vat": 95, "quantity": 4, "unit": "ตัว"},
        {"bill_date": "2026-10-15", "vendor": "ร้าน ก", "unit_cost": 110, "unit_cost_ex_vat": 102.8, "quantity": 1, "unit": "ตัว"},
        {"bill_date": "2026-10-16", "vendor": "ร้าน ก", "unit_cost": None, "quantity": None},
    ]
    s = pu.price_stats(rows)
    assert s["count"] == 4 and s["last"]["unit_cost"] == 110 and s["lowest"]["vendor"] == "ร้าน ข"
    assert [v["vendor"] for v in s["by_vendor"]] == ["ร้าน ข", "ร้าน ก"]          # cheapest latest price first
    assert s["by_vendor"][1]["last_cost"] == 110 and s["by_vendor"][1]["lowest_cost"] == 110 and s["by_vendor"][1]["times"] == 2


def test_no_prices_yet():
    assert pu.price_stats([])["last"] is None


# ------------------------------------------------------------- the stock (draft)
def test_on_hand_is_the_sum_of_the_moves():
    moves = [{"item_id": "a", "qty": 10}, {"item_id": "a", "qty": -3}, {"item_id": "b", "qty": 1}, {"item_id": "a", "qty": "-2"}]
    assert sk.on_hand(moves) == {"a": 5, "b": 1}


def test_a_stock_take_writes_the_difference():
    m = sk.clean_move({"kind": "count", "item_id": ITEM, "qty": 7}, today=TODAY, items={ITEM}, machines=set())
    assert m["counted"] == 7 and m["kind"] == "count"          # add_move turns it into the change as of the count's own date


def test_taking_out_is_negative_and_needs_a_quantity():
    m = sk.clean_move({"kind": "out", "item_id": ITEM, "qty": "2", "machine_id": MACHINE}, today=TODAY, items={ITEM}, machines={MACHINE})
    assert m["qty"] == -2 and m["machine_id"] == MACHINE
    with pytest.raises(sk.InvalidStock):
        sk.clean_move({"kind": "out", "item_id": ITEM, "qty": 0}, today=TODAY, items={ITEM}, machines=set())
    with pytest.raises(sk.InvalidStock):
        sk.clean_move({"kind": "steal", "item_id": ITEM, "qty": 1}, today=TODAY, items={ITEM}, machines=set())


def test_item_names_and_words_belong_to_one_item():
    others = [{"name": "ลูกปืน 6205", "aliases": ["6205"]}]
    with pytest.raises(sk.InvalidStock, match="มีรายการชื่อ"):
        sk.clean_item({"name": "ลูกปืน 6205"}, others=others)
    with pytest.raises(sk.InvalidStock, match="เป็นของ"):
        sk.clean_item({"name": "ลูกปืน 6206", "aliases": ["6205"]}, others=others)
    out = sk.clean_item({"name": " สายพาน  B-82 ", "unit": "เส้น", "min_qty": "2", "aliases": ["B-82", "b-82", ""]}, others=others)
    assert out["name"] == "สายพาน B-82" and out["min_qty"] == 2 and out["aliases"] == ["B-82"]


def test_a_bill_photographed_again_is_caught_by_supplier_and_bill_number_or_date_and_total():
    saved = [{"id": "b1", "vendor_id": "v1", "vendor_name": "บริษัท ก", "bill_date": "2026-10-21", "bill_no": "IV-0042", "total": 1134.2},
             {"id": "b2", "vendor_id": "v2", "vendor_name": "บริษัท ข", "bill_date": "2026-10-21", "bill_no": "IV-0042", "total": 500}]
    same = pu.same_bill_matches({"vendor_id": "v1", "vendor_name": "บริษัท ก", "bill_date": "2026-10-21", "bill_no": "iv 0042", "total": 99}, saved)
    assert [(m["bill_id"], m["reason"]) for m in same] == [("b1", "เลขที่บิลเดียวกัน")]                      # spacing and capitals in the number do not matter
    by_total = pu.same_bill_matches({"vendor_id": "v1", "vendor_name": "บริษัท ก", "bill_date": "2026-10-21", "bill_no": None, "total": 1134.2}, saved)
    assert [(m["bill_id"], m["reason"]) for m in by_total] == [("b1", "วันที่และยอดรวมเท่ากัน")]
    assert pu.same_bill_matches({"vendor_id": "v3", "vendor_name": "บริษัท ค", "bill_date": "2026-10-21", "bill_no": "IV-0042", "total": 1134.2}, saved) == []     # another supplier
    assert pu.same_bill_matches({"vendor_id": "v1", "bill_date": "2026-10-22", "bill_no": None, "total": 1134.2}, saved) == []                                          # another day
    by_name = pu.same_bill_matches({"vendor_id": None, "vendor_name": "บริษัท  ก", "bill_date": "2026-10-21", "bill_no": "IV-0042", "total": None},
                                           [{**saved[0], "vendor_id": None}])
    assert len(by_name) == 1                                                                                   # a supplier not in the list yet is found by its name


# ------------------------------------------------------------- what a bill is: stock / a machine's repair / a reference parts list
def test_a_bill_is_for_stock_by_default_a_reference_bill_needs_its_model_and_a_repair_names_its_machine_if_any():
    out = clean(bill(receive_stock=True))
    assert out["purpose"] == "stock" and out["machine_id"] is None and out["machine_model"] is None and out["receive_stock"] is True
    rep = clean(bill(purpose="repair", machine_id=MACHINE, receive_stock=True, machine_model="ignored"))
    assert rep["purpose"] == "repair" and rep["machine_id"] == MACHINE and rep["machine_model"] is None
    assert rep["receive_stock"] is False and rep["lines"][0]["machine_id"] == MACHINE          # a repair's parts go into the machine, not the store
    ref = clean(bill(purpose="reference", machine_model=" MYCOM 8WB-HE ", machine_id=MACHINE, receive_stock=True))
    assert ref["purpose"] == "reference" and ref["machine_model"] == "MYCOM 8WB-HE" and ref["machine_id"] is None and ref["receive_stock"] is False
    motor = clean(bill(purpose="repair", receive_stock=True))                                  # a motor / pump: no machine on the list
    assert motor["purpose"] == "repair" and motor["machine_id"] is None and motor["receive_stock"] is False and motor["lines"][0]["machine_id"] is None
    with pytest.raises(pu.InvalidPurchase):
        clean(bill(purpose="repair", machine_id="00000000-0000-0000-0000-000000000000"))       # a machine that is not one of ours
    tyres = clean(bill(purpose="tyres", machine_id=MACHINE, machine_model="x", receive_stock=True))    # spare truck tyres: no machine, never the store room
    assert tyres["purpose"] == "tyres" and tyres["machine_id"] is None and tyres["machine_model"] is None and tyres["receive_stock"] is False
    for data, frag in ((bill(purpose="reference"), "เลือกรุ่น"), (bill(purpose="gift"), "คืออะไร")):
        with pytest.raises(pu.InvalidPurchase, match=frag):
            clean(data)


def test_a_reference_parts_list_belongs_to_every_machine_of_that_model():
    m = {"id": "m1", "model": "8WB-HE", "make": "MYCOM"}
    assert pu.model_matches(m, "MYCOM 8WB-HE") and pu.model_matches(m, "mycom 8wbhe") and not pu.model_matches(m, "SMC108L")
    assert not pu.model_matches({"id": "m2", "model": None}, "MYCOM 8WB-HE")
    assert pu.machine_models([m, {"model": "8WB-HE", "make": "MYCOM"}, {"model": "SMC108L", "make": None}, {"model": None}]) == ["MYCOM 8WB-HE", "SMC108L"]


def test_a_supplier_whose_bills_were_all_repairs_is_suggested_as_repair():
    """Owner, 2 Dec 2026: หจก. สระบุรีวิบูลย์เจริญการไฟฟ้า's bills are motor repairs (services), never shelf parts."""
    assert pu.usual_purpose(["repair", "repair"]) == "repair"
    assert pu.usual_purpose(["reference"]) == "reference"
    assert pu.usual_purpose(["repair", "stock"]) is None and pu.usual_purpose([]) is None and pu.usual_purpose([None, "stock"]) is None
    js = open("static/buy.js", encoding="utf-8").read()
    assert "vendor_usual" in js and "ทุกใบ" in js


def test_only_a_stock_purchase_waits_to_be_matched_on_the_price_page(monkeypatch):
    def line(lid, desc, purpose):
        b = {"bill_date": "2026-11-03", "vendor_id": None, "vendor_name": "ร้าน", "bill_no": lid}
        if purpose:
            b["purpose"] = purpose
        return {"id": lid, "bill_id": "b" + lid, "description": desc, "item_id": None, "quantity": 1, "unit": "ตลับ", "unit_cost": 100,
                "unit_cost_ex_vat": 100, "created_at": "2026-11-12", "purchase_bills": b}
    lines = [line("l1", "เปลี่ยนแบริ่ง 6207-2Z-C3-SKF", "repair"), line("l2", "ลูกปืน 6205", "stock"), line("l3", "ลูกปืน 6206", None),
             line("l4", "คู่มือ", "reference")]
    monkeypatch.setattr(pu.supabase, "configured", lambda: True)
    monkeypatch.setattr(pu, "has_v16", lambda: True)
    monkeypatch.setattr(pu, "has_v30", lambda: True)
    monkeypatch.setattr(pu, "has_v31", lambda: False)
    monkeypatch.setattr(pu, "_vendor_names", lambda: {})
    monkeypatch.setattr(pu.supabase, "select_all", lambda t, p=None: [dict(x, purchase_bills=dict(x["purchase_bills"])) for x in lines] if t == "purchase_lines" else [])
    out = pu.prices()
    assert [r["id"] for r in out["unlinked"]] == ["l2", "l3"]      # repair / reference lines are not asked about; an old bill with no purpose is stock


def test_a_repair_with_no_machine_logs_what_was_repaired(monkeypatch):
    # a motor rewound at a shop (no machine on the list): the repair log row names the work, a machine's row does not need to
    written = {}
    monkeypatch.setattr(pu.supabase, "insert", lambda table, rows, **kw: written.setdefault(table, []).extend(rows) or
                        [{**r, "id": f"l{k}"} for k, r in enumerate(rows)])
    monkeypatch.setattr(pu, "_machines", lambda: [{"id": MACHINE, "name": "เครื่อง 1", "branch": "สระบุรี"}])
    monkeypatch.setattr(pu, "has_v31", lambda: False)
    bill_row = {"vendor_name": "หจก. สระบุรีวิบูลย์เจริญการไฟฟ้า", "bill_date": "2026-11-03", "bill_no": "0019", "branch": "สระบุรี", "total": 2824.8}
    line = {"description": "REWINDING COIL STATOR MOTOR 1.5 KW", "item_id": None, "new_item": None, "unlinked_by_hand": True, "learn": False, "quantity": 1,
            "unit": "งาน", "unit_price": 2000, "line_total": 2000, "unit_cost": 2000, "unit_cost_ex_vat": 2000, "machine_id": None, "used_for": None,
            "low_confidence_fields": []}
    pu._write_lines("b1", bill_row, {"purpose": "repair", "machine_id": None, "receive_stock": False, "lines": [line]}, [], [])
    ev = written["machine_events"][0]
    assert ev["machine_id"] is None and ev["equipment"] == "REWINDING COIL STATOR MOTOR 1.5 KW" and ev["cost"] == 2824.8
    written.clear()
    pu._write_lines("b2", bill_row, {"purpose": "repair", "machine_id": MACHINE, "receive_stock": False, "lines": [{**line, "machine_id": MACHINE}]}, [], [])
    ev = written["machine_events"][0]
    assert ev["machine_id"] == MACHINE and "equipment" not in ev


# ------------------------------------------------------------- spare truck tyres with no truck (owner, 6 Dec 2026)
SHOPS = [{"id": "s1", "name": "วิศวภัณฑ์", "kind": "supplier", "aliases": []},
         {"id": "r1", "name": "โชคพัฒนา", "kind": "repair", "aliases": ["โชค", "สระบุรีเซอร์วิส"]}]


def test_a_spare_tyre_bill_can_be_from_the_tyre_shop_and_its_lines_are_never_store_items():
    assert [s["id"] for s in pu._vendor_pool("stock", SHOPS)] == ["s1"]
    assert [s["id"] for s in pu._vendor_pool("tyres", SHOPS)] == ["s1", "r1"]         # โชคพัฒนา is a repair shop: offered for tyres
    out = clean(bill(purpose="tyres", lines=[{"description": "ยาง 11R22.5", "quantity": 4, "unit_price": 2400, "item_id": ITEM, "learn": True,
                                              "new_item": {"name": "ยาง 11R22.5"}}]))
    ln = out["lines"][0]
    assert ln["item_id"] is None and ln["new_item"] is None and ln["learn"] is False and ln["not_stock"] is True and out["receive_stock"] is False
    assert ln["unlinked_by_hand"] is True                                               # _write_lines does not match it to an item either


def test_a_tyre_shop_typed_or_read_off_the_photo_is_the_known_shop_not_a_new_supplier(monkeypatch):
    made = []
    monkeypatch.setattr(pu, "_create_supplier", lambda name: made.append(name) or "new")
    assert pu._new_vendor_id("บจก. โชคพัฒนาสระบุรี เซอร์วิส", "tyres", SHOPS) == "r1" and not made
    assert pu._new_vendor_id("ร้านยางอื่น", "tyres", SHOPS) == "new" and made == ["ร้านยางอื่น"]
    assert pu._new_vendor_id("โชคพัฒนา", "stock", SHOPS) == "new"                      # a factory bill keeps making suppliers as before


# ------------------------------------------------------------- truck parts with no truck: a car-parts shop's invoice (owner, 21 Dec 2026)
PANJA_SHOPS = SHOPS + [{"id": "s2", "name": "หจก. ปัญจบวรอะไหล่", "kind": "supplier", "aliases": ["ปัญจบวร", "PANJABOWORN"]}]


def test_a_truck_parts_bill_is_for_the_trucks_never_the_store_room_and_keeps_its_due_date_and_line_discounts():
    assert "truck_parts" in pu.PURPOSES and len(pu.PURPOSES["truck_parts"]) <= 24                 # the tab's name fits one line
    assert [s["id"] for s in pu._vendor_pool("truck_parts", PANJA_SHOPS)] == ["s1", "s2", "r1"]  # a parts shop, or an อู่ that sells parts
    out = clean(bill(purpose="truck_parts", vat_mode="excluded", total=1590.88, due_date="2027-01-16", machine_id=MACHINE, receive_stock=True, lines=[
        {"description": "กรองเครื่อง TO VIGO REVO", "product_code": "TO90915-YZZD2", "quantity": 2, "unit": "EA", "unit_price": 230, "discount_pct": 16,
         "line_total": 386.40, "item_id": ITEM, "learn": True},
        {"description": "กรองโซล่า TO REVO 10/1ลัง", "product_code": "TO23390-0L070", "quantity": 2, "unit": "EA", "unit_price": 655, "discount_pct": "16"}]))
    assert out["purpose"] == "truck_parts" and out["machine_id"] is None and out["receive_stock"] is False
    assert out["bill"]["due_date"] == "2027-01-16" and out["bill"]["total"] == 1590.88
    a, b = out["lines"]
    assert a["item_id"] is None and a["not_stock"] is True and a["learn"] is False and a["unlinked_by_hand"] is True     # no factory store item
    assert a["discount_pct"] == 16 and a["unit_price"] == 230 and a["line_total"] == 386.40 and a["product_code"] == "TO90915-YZZD2"
    assert b["discount_pct"] == 16 and b["line_total"] == 1100.40                                 # no amount typed: quantity x price less the discount
    assert a["unit_cost"] == pytest.approx(386.40 * 1.07 / 2, abs=0.01) and a["unit_cost_ex_vat"] == pytest.approx(193.20, abs=0.01)


def test_a_due_date_is_optional_a_real_date_and_never_a_buddhist_year():
    assert clean(bill())["bill"]["due_date"] is None and clean(bill(due_date=""))["bill"]["due_date"] is None
    assert clean(bill())["lines"][0]["discount_pct"] is None
    for bad, frag in (("2570-01-17", "พ.ศ."), ("17/01/2027", "ครบกำหนด")):
        with pytest.raises(pu.InvalidPurchase, match=frag):
            clean(bill(due_date=bad))
    with pytest.raises(pu.InvalidPurchase):
        clean(bill(lines=[{"description": "กรอง", "quantity": 1, "unit_price": 100, "discount_pct": 120}]))


def test_before_schema_v130_a_truck_parts_bill_says_so_and_other_bills_leave_the_new_column_out(monkeypatch):
    monkeypatch.setattr(pu, "has_v130", lambda: False)
    row = {"due_date": "2027-01-16", "total": 10}
    pu._fit_v130(row, {"purpose": "stock"})
    assert row == {"total": 10}
    with pytest.raises(pu.InvalidPurchase, match="schema_v130"):
        pu._fit_v130({}, {"purpose": "truck_parts"})
    monkeypatch.setattr(pu, "has_v130", lambda: True)
    row = {"due_date": "2027-01-16"}
    pu._fit_v130(row, {"purpose": "truck_parts"})
    assert row == {"due_date": "2027-01-16"}


def test_the_bill_total_is_the_big_strip_of_the_truck_bill_not_a_small_line():
    """Owner, 22 Dec 2026: "the total is too small ... like ซ่อมรถ" -- big figures on the tinted totals card, the bill's own total green or red."""
    html = open("static/index.html", encoding="utf-8").read()
    js = open("static/buy.js", encoding="utf-8").read()
    assert '<div class="card totals" id="bnSum"></div>' in html and '<p class="small" id="bnSum">' not in html
    render = js[js.index("function buRenderSum"):js.index("async function buSave")]
    assert "totals-main" in render and "รวมทั้งสิ้น" in render and "fmtMoney(n)" in render
    assert 'class: "bad"' in render and 'class: "good"' in render



# ------------------------------------------------------------- ส่งแก่งคอย (owner, 23 Dec 2026: วิศวภัณฑ์ A001/408 -- receive at สระบุรี, then send out)
def test_an_out_can_say_it_went_to_the_branch_with_no_store_room_and_nothing_else_can():
    move = lambda **kw: sk.clean_move({"item_id": ITEM, "qty": 3, "move_date": "2026-10-22", **kw}, today=TODAY, items={ITEM}, machines=set())
    sent = move(kind="out", to_branch="แก่งคอย")
    assert sent["qty"] == -3 and sent["to_branch"] == "แก่งคอย" and sent["kind"] == "out"          # an เบิกออก like any other, plus where it went
    assert "to_branch" not in move(kind="out") and "to_branch" not in move(kind="out", to_branch="")   # an ordinary out writes no such key
    for bad in ({"kind": "in", "to_branch": "แก่งคอย"}, {"kind": "count", "to_branch": "แก่งคอย"}, {"kind": "out", "to_branch": "สระบุรี"}, {"kind": "out", "to_branch": "ลพบุรี"}):
        with pytest.raises(sk.InvalidStock):
            move(**bad)
    batch = sk.clean_batch({"kind": "out", "to_branch": "แก่งคอย", "move_date": "2026-10-22", "notes": "จากบิล A001/408",
                            "rows": [{"item_id": ITEM, "qty": 2}, {"item_id": "", "qty": ""}]}, today=TODAY, items={ITEM}, machines=set())
    assert [(m["qty"], m["to_branch"], m["notes"]) for m in batch] == [(-2, "แก่งคอย", "จากบิล A001/408")]


def test_before_schema_v138_sending_says_what_is_missing(monkeypatch):
    monkeypatch.setattr(sk, "_require", lambda: None)
    monkeypatch.setattr(sk, "has_v138", lambda: False)
    monkeypatch.setattr(sk, "_machines", lambda: [])
    monkeypatch.setattr(sk, "items_with_aliases", lambda: [{"id": ITEM, "name": "ลูกปืน 6205", "aliases": []}])
    monkeypatch.setattr(sk.supabase, "select_all", lambda table, params: [{"id": ITEM, "price_only": False}] if table == "stock_items" else [])
    with pytest.raises(sk.InvalidStock, match="schema_v138"):
        sk.add_moves_batch({"kind": "out", "to_branch": "แก่งคอย", "rows": [{"item_id": ITEM, "qty": 1}]})
    with pytest.raises(sk.InvalidStock, match="schema_v138"):
        sk.add_move({"kind": "out", "to_branch": "แก่งคอย", "item_id": ITEM, "qty": 1})


def test_a_bills_send_list_has_one_row_per_shelf_item_with_what_came_what_went_and_what_is_left():
    other = "44444444-4444-4444-4444-444444444444"
    items = [{"id": ITEM, "name": "ใบตัด", "unit": "กล่อง", "unit_sizes": {}}, {"id": other, "name": "ลวดเชื่อม FT-51", "unit": "กล่อง", "unit_sizes": {}},
             {"id": "p", "name": "ข้อต่อโซ่ #80", "unit": "ตัว", "price_only": True}, {"id": "x", "name": "ปิดแล้ว", "unit": "ตัว", "active": False}]
    b = {"bill_no": "A001/408", "purpose": "stock"}
    lines = [{"description": "แผ่นตัดSTL คลีนิค 4 นิ้ว", "item_id": ITEM, "quantity": 3, "unit": "กล่อง"}, {"description": "แผ่นตัดเหล็ก คลีนิค 4 นิ้ว", "item_id": ITEM, "quantity": 3, "unit": "กล่อง"},
             {"description": "ลวดเชื่อม YAWATA FT-51", "item_id": other, "quantity": 5, "unit": "ห่อ"},          # ห่อ on the bill, กล่อง on the shelf: not known
             {"description": "ข้อต่อโซ่", "item_id": "p", "quantity": 5, "unit": "ตัว"}, {"description": "ของปิด", "item_id": "x", "quantity": 1, "unit": "ตัว"},
             {"description": "กระดาษทราย #80", "item_id": None, "quantity": 7, "unit": "แผ่น"}]
    moves = [{"item_id": ITEM, "qty": 4, "notes": "ยอดเริ่มต้น"}, {"item_id": ITEM, "qty": 6, "notes": "จากบิล A001/408"},
             {"item_id": ITEM, "qty": -3, "notes": "จากบิล A001/408", "to_branch": "แก่งคอย"},                     # sent on from this bill
             {"item_id": ITEM, "qty": -1, "notes": "จากบิล A001/380", "to_branch": "แก่งคอย"},                     # sent on from another bill
             {"item_id": ITEM, "qty": -2, "notes": "จากบิล A001/408"}, {"item_id": "p", "qty": 9}]               # an ordinary out with the same words: not a send
    rows = pu.send_rows(b, lines, items, moves)
    assert [(r["item_name"], r["bill_qty"], r["sent"], r["on_hand"], len(r["lines"])) for r in rows] == [
        ("ใบตัด", 6.0, 3.0, 4.0, 2), ("ลวดเชื่อม FT-51", None, 0.0, 0.0, 1), ("ปิดแล้ว", 1.0, 0.0, 0.0, 1)]   # a closed item's things are on the shelf too
    assert pu.send_rows({"purpose": "stock"}, lines[:1], items, moves)[0]["sent"] == 0              # a bill with no number cannot tell its own sends
    assert pu.send_tag(b) == "จากบิล A001/408"


def test_the_bill_window_and_the_item_panel_can_send_to_the_other_branch():
    js = open("static/buy.js", encoding="utf-8").read()
    assert "function buSendDialog" in js and 'to_branch: branch' in js and "send:${b}" in js and "skMoveBody(item, d)" in js
    assert "ส่งเกินจำนวนที่บิลนี้ซื้อมา" in js                    # from a bill's window: never more than the bill brought


# ------------------------------------------------------------- the same part in two voltages (owner, 23 Dec 2026: an S-T25 24VAC line was matched to the 220V one)
COILS = [{"id": "t12-24", "name": "แมกเนติก Mitsubishi S-T12 24V", "aliases": ["S-T12"]},
         {"id": "t12-220", "name": "แมกเนติก Mitsubishi S-T12 220V", "aliases": ["แมกเนติก S T12 20A 1NO+1NC 220V", "S-T12+220V", "แมกเนติก S-T12 20A 1NO+1NC"]},
         {"id": "t25-220", "name": "แมกเนติก Mitsubishi S-T25 220V", "aliases": ["S-T25", "แมกเนติก S-T25 32A 2NO+2NC"]},
         {"id": "t25-24", "name": "แมกเนติก Mitsubishi S-T25 24V", "aliases": ["S-T25+24V"]},
         {"id": "t35", "name": "แมกเนติก Mitsubishi S-T35 220V", "aliases": ["S-T35"]},
         {"id": "belt", "name": "สายพาน 5V-1000", "aliases": ["5V-1000"]}]


def test_a_voltage_is_read_off_a_line_and_a_belts_5v_is_not_one():
    assert pu.voltages("แมกเนติก S-T25 24VAC MITSU MIS-T25 24VAC") == {24}
    assert pu.voltages("คอยล์ AC220V") == {220} and pu.voltages("มอเตอร์ 380 V 3 เฟส") == {380} and pu.voltages("หลอด 230V") == {220}
    assert pu.voltages("สายพาน 5V-1000") == set() and pu.voltages("แมกเนติก S-T12 20A 1NO+1NC") == set() and pu.voltages(None) == set()


def test_a_line_that_says_24v_is_never_matched_to_the_220v_item():
    assert pu.match_item("แมกเนติก S-T25 24VAC MITSU MIS-T25 24VAC", COILS)["id"] == "t25-24"       # "24V" is found in "24VAC"
    assert pu.match_item("แมกเนติก S-T12 24VAC MITSU MIS-T12 24VAV", COILS)["id"] == "t12-24"
    assert pu.match_item("แมกเนติก S-T12 20A 1NO+1NC 220V", COILS)["id"] == "t12-220"
    assert pu.match_item("แมกเนติก S-T25 380V", COILS) is None                                         # a voltage neither item is
    assert pu.match_item("สายพาน 5V-1000", COILS)["id"] == "belt"


def test_a_line_with_no_voltage_is_not_decided_by_the_model_two_voltages_share():
    assert pu.match_item("แมกเนติก S-T25 40A", COILS) is None                                          # S-T25 alone: 220V or 24V? it waits
    assert pu.match_item("แมกเนติก S-T12 MIS-T12", COILS) is None
    assert pu.match_item("แมกเนติก S-T25 32A 2NO+2NC MIS-T25", COILS)["id"] == "t25-220"               # a whole line matched by hand before decides
    assert pu.match_item("แมกเนติก S-T12 20A 1NO+1NC MIS-T12", COILS)["id"] == "t12-220"
    assert pu.match_item("แมกเนติก S-T35 40A", COILS)["id"] == "t35"                                   # one voltage only: the model is enough


def test_the_bill_form_matches_by_voltage_the_same_way():
    js = open("static/buy.js", encoding="utf-8").read()
    assert "function buVoltages(" in js and "buVoltClash(said, own)" in js and '"(?:AC|DC)?"' in js
    assert "[x.value, ln.product_code].filter(Boolean)" in js
