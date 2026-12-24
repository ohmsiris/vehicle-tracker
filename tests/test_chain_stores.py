"""ร้านสาขา: the chain-store register and the 7-11 เปิดใหม่ pool (app/chain_stores.py)."""
import io

import pytest

from app import chain_stores as cs


# ------------------------------------------------------------------ names on the sheet
def test_a_chain_is_read_from_the_start_of_the_sheet_name_only():
    assert cs.chain_of("7-11 ปตท. ตะกุด (รหัสสาขา 11815)") == "7-11"
    assert cs.chain_of("Big C Mini แก่งขนุน (รหัสสาขา 21598)") == "bigc"
    assert cs.chain_of("Lotus’s คลองระพีพัฒน์ (รหัสสาขา 2428)") == "lotus"
    assert cs.chain_of("CJx. / เหมราช-หนองปลาหมอ(รหัสสาขา 00160)") == "cj"
    assert cs.chain_of("อาหารตามสั่ง (ข้าง 7-11)") is None          # a shop beside a 7-11 is not a 7-11
    assert cs.chain_of("ร้านขายของชำ เซเว่น") is None
    assert cs.chain_of("") is None


def test_the_branch_code_is_read_from_the_name_as_text():
    assert cs.code_of("7-11 โรงพยาบาลสระบุรี (รหัสสาขา 00652)") == "00652"     # the zeros in front are part of the code
    assert cs.code_of("7-11 ปตท. ค่ายอดิศร / (สาขา 11697)") == "11697"
    assert cs.code_of("Lotus's ชุมชนวัดบ้านอ้อย ( / รหัสสาขา 1702)") == "1702"
    assert cs.code_of("CJx / ไผ่ต่ำ / (รหัสสาขา)") is None
    assert cs.code_of("CJx / ชุมชนไผ่ต่ำ") is None


def test_the_branch_name_is_the_sheet_name_without_the_chain_and_the_code():
    assert cs.bare_name("7-11 / ปตท. ถนนเลี่ยงเมืองสระบุรี / (รหัสสาขา 14787)") == "ปตท. ถนนเลี่ยงเมืองสระบุรี"
    assert cs.bare_name("Big C Mini แก่งขนุน (รหัสสาขา 21598)") == "Mini แก่งขนุน"
    assert cs.bare_name("CJx. / เหมราช-หนองปลาหมอ(รหัสสาขา 00160)") == "เหมราช-หนองปลาหมอ"


def test_the_sheet_name_is_written_one_way_for_every_chain():
    assert cs.sheet_name("7-11", "24501", "PTTOR เริงราง เสาไห้") == "7-11 ปตท. เริงราง เสาไห้ (รหัสสาขา 24501)"
    assert cs.sheet_name("7-11", "11815", "PTTOR ตะกุด (Compact)") == "7-11 ปตท. ตะกุด (Compact) (รหัสสาขา 11815)"
    assert cs.sheet_name("bigc", "22345", "Mini ตลาดเสาไห้") == "Big C Mini ตลาดเสาไห้ (รหัสสาขา 22345)"
    assert cs.sheet_name("bigc", "22345", "Big C Mini ตลาดเสาไห้") == "Big C Mini ตลาดเสาไห้ (รหัสสาขา 22345)"   # typed with the chain: not twice
    assert cs.sheet_name("lotus", "3765", " ชุมชนสวนดอกไม้ ") == "Lotus's ชุมชนสวนดอกไม้ (รหัสสาขา 3765)"
    assert cs.sheet_name("cj", "00099", "พุแค") == "CJx พุแค (รหัสสาขา 00099)"


def test_a_name_made_by_sheet_name_reads_back_as_the_same_chain_and_code():
    for chain, code, name in [("7-11", "24501", "PTTOR เริงราง เสาไห้"), ("bigc", "22345", "Mini ตลาดเสาไห้"), ("lotus", "3765", "สวนดอกไม้"), ("cj", "00099", "พุแค")]:
        made = cs.sheet_name(chain, code, name)
        assert (cs.chain_of(made), cs.code_of(made)) == (chain, code)


def test_a_branch_code_is_digits_only():
    assert cs.clean_code(" 24501 ") == "24501"
    assert cs.clean_code("00652") == "00652"
    for bad in ("", "24 501", "abc", "12", "1234567"):
        with pytest.raises(cs.ChainError):
            cs.clean_code(bad)


# ------------------------------------------------------------------ CP's report (รายงานข้อมูล_Supplier DD-MM-YYYY.xls)
PRE_HEAD = ["รหัสสาขา", "ชื่อสาขา", "วันที่เปิดร้าน", "ภาค", "เลขที่", "ซอย", "ตำบล/แขวง", "อำเภอ/เขต", "จังหวัด", "รหัสไปรษณีย์", "วันส่งสินค้าเข้าร้าน",
            "วันที่Gen First Order CP RAM FC57, FC58", "จำนวน Shelf Sup. (ฟาร์มเฮ้าส์)"]
POST_HEAD = ["รหัสสาขา", "ชื่อสาขา", "ภาค", "เลขที่", "ซอย", "ตำบล/แขวง", "อำเภอ/เขต", "จังหวัด", "รหัสไปรษณีย์", "วันที่เปิดร้านเดิม", "วันที่เปิดร้านใหม่", "วันที่รับของสดใหม่"]
RENO_HEAD = ["รหัสสาขา", "ชื่อสาขา", "ภาค", "เลขที่", "ซอย", "ตำบล/แขวง", "อำเภอ/เขต", "จังหวัด", "รหัสไปรษณีย์", "วันที่เริ่มต้น", "วันที่สิ้นสุด", "วันที่เปิดร้าน Renovate",
             "วันที่งดรับสินค้า", "วันที่เริ่มรับสินค้า"]
CLOSE_HEAD = ["รหัสสาขา", "ชื่อสาขา", "ภาค", "วันที่ปิดร้าน", "วันที่เปิดร้าน (กรณีปิดชั่วคราว)", "เลขที่", "ซอย", "ตำบล/แขวง", "อำเภอ/เขต", "จังหวัด", "รหัสไปรษณีย์",
              "สถานะของร้าน", "วันที่งดรับสินค้าของสด", "วันที่เริ่มรับสินค้าของสด"]
EDIT_HEAD = ["รหัสสาขา", "ชื่อสาขา", "ภาค", "เลขที่", "ซอย", "ตำบล/แขวง", "อำเภอ/เขต", "จังหวัด", "รหัสไปรษณีย์", "วันที่เปิดร้าน", "Subject"]


def sheets(**rows):
    """CP's five sheets: a title row, the header row, then the given rows."""
    heads = {"Pre-Opening": PRE_HEAD, "ร้านเลื่อนเปิด": POST_HEAD, "ร้านรีโนเวท": RENO_HEAD, "ร้านปิดดำเนินการ": CLOSE_HEAD, "แก้ไขข้อมูลร้าน": EDIT_HEAD}
    keys = {"pre": "Pre-Opening", "post": "ร้านเลื่อนเปิด", "reno": "ร้านรีโนเวท", "close": "ร้านปิดดำเนินการ", "edit": "แก้ไขข้อมูลร้าน"}
    out = {name: [["title"] + [""] * (len(h) - 1), h] for name, h in heads.items()}
    for k, rr in rows.items():
        out[keys[k]] += rr
    return out


PRE_24501 = ["24501", "PTTOR เริงราง เสาไห้", "20/11/2026", "RC", "โฉนดเลขที่", "", "เริงราง", "เสาไห้", "สระบุรี", "18160", "19/11/2026", "02/11/2026", "0"]
POST_11815 = ["11815", "PTTOR ตะกุด (Compact)", "RC", "เลขที่ 96/5 หมู่ 6", "", "ตะกุด", "เมืองสระบุรี", "สระบุรี", "18000", "11/12/2026", "18/12/2026", "17/12/2026"]
RENO_11815 = ["11815", "PTTOR ตะกุด (Compact)", "RC", "เลขที่ 96/5 หมู่ 6", "", "ตะกุด", "เมืองสระบุรี", "สระบุรี", "18000", "28/10/2026", "17/12/2026", "18/12/2026",
              "27/10/2026 8:00:00", "17/12/2026 8:00:00"]
CLOSE_TEMP = ["01118", "บขส.สระบุรี", "RC", "01/10/2026", "01/12/2026", "เลขที่ 57/5", "", "ปากเพรียว", "เมืองสระบุรี", "สระบุรี", "18000", "ปิดชั่วคราว", "26/09/2026", ""]
CLOSE_PERM = ["01118", "บขส.สระบุรี", "RC", "01/12/2026", "", "เลขที่ 57/5", "", "ปากเพรียว", "เมืองสระบุรี", "สระบุรี", "18000", "ปิดถาวร", "26/09/2026", ""]


def test_a_new_store_row_gives_code_name_dates_and_address():
    r = cs.read_report(sheets(pre=[PRE_24501]))
    assert r["problems"] == []
    assert r["notices"] == [{"kind": "preopen", "code": "24501", "name": "PTTOR เริงราง เสาไห้",
                             "data": {"open_date": "2026-11-20", "deliver_date": "2026-11-19", "tambon": "เริงราง", "amphoe": "เสาไห้", "province": "สระบุรี",
                                      "zip": "18160", "address": "โฉนดเลขที่", "region": "RC"}}]


def test_every_sheet_of_the_report_is_read():
    r = cs.read_report(sheets(pre=[PRE_24501], post=[POST_11815], reno=[RENO_11815], close=[CLOSE_TEMP, CLOSE_PERM]))
    kinds = [(n["kind"], n["code"]) for n in r["notices"]]
    assert kinds == [("preopen", "24501"), ("postpone", "11815"), ("renovate", "11815"), ("close", "01118"), ("close", "01118")]
    by = {(n["kind"], n["data"].get("status")): n["data"] for n in r["notices"]}
    assert by[("postpone", None)]["old_open_date"] == "2026-12-11" and by[("postpone", None)]["open_date"] == "2026-12-18"
    assert by[("postpone", None)]["deliver_date"] == "2026-12-17"
    assert by[("renovate", None)]["from"] == "2026-10-28" and by[("renovate", None)]["to"] == "2026-12-17" and by[("renovate", None)]["open_date"] == "2026-12-18"
    assert by[("renovate", None)]["stop_at"] == "2026-10-27 08:00" and by[("renovate", None)]["resume_at"] == "2026-12-17 08:00"
    assert by[("close", "ปิดชั่วคราว")]["close_date"] == "2026-10-01" and by[("close", "ปิดชั่วคราว")]["reopen_date"] == "2026-12-01"
    assert by[("close", "ปิดถาวร")]["close_date"] == "2026-12-01" and by[("close", "ปิดถาวร")]["reopen_date"] is None


def test_a_code_cp_wrote_as_a_number_keeps_its_five_digits():
    row = list(PRE_24501)
    row[0] = 1118.0                                   # Excel dropped the zero in front
    assert cs.read_report(sheets(pre=[row]))["notices"][0]["code"] == "01118"


def test_a_file_that_is_not_cps_report_is_refused():
    with pytest.raises(cs.ChainError):
        cs.read_report({"Sheet1": [["a", "b"], ["1", "2"]]})


def test_a_row_with_a_date_that_cannot_be_read_is_reported_not_guessed():
    row = list(PRE_24501)
    row[2] = "เร็วๆนี้"
    r = cs.read_report(sheets(pre=[row]))
    assert r["notices"][0]["data"]["open_date"] is None
    assert r["problems"] == ["Pre-Opening 24501: อ่านวันที่เปิดร้านไม่ได้ (เร็วๆนี้)"]


def test_a_buddhist_year_in_a_date_is_turned_into_the_christian_year():
    assert cs.cp_date("20/11/2569") == "2026-11-20"
    assert cs.cp_date("20/11/2026") == "2026-11-20"
    assert cs.cp_date("27/10/2026 8:00:00") == "2026-10-27"
    assert cs.cp_date("") is None and cs.cp_date("31/02/2026") is None


def test_the_reports_own_date_comes_from_its_file_name_then_the_subject():
    assert cs.report_date("รายงานข้อมูล_Supplier 29-10-2026.xls", "") == "2026-10-29"
    assert cs.report_date("report.xls", "ส่งต่อ: แจ้งข้อมูลร้านจากระบบ Pre-Opening Data ที่เกี่ยวของกับท่าน ฯ วันที่ 07/11/2026") == "2026-11-07"
    assert cs.report_date("report.xls", "hello") is None


def test_an_xlsx_workbook_is_read_into_rows_by_sheet():
    import openpyxl
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Pre-Opening"
    for row in sheets(pre=[PRE_24501])["Pre-Opening"]:
        ws.append(row)
    buf = io.BytesIO()
    wb.save(buf)
    got = cs.workbook_rows(buf.getvalue())
    assert got["Pre-Opening"][2][:3] == ["24501", "PTTOR เริงราง เสาไห้", "20/11/2026"]


def test_the_same_notice_in_two_reports_has_one_key_and_a_changed_one_another():
    a = cs.read_report(sheets(reno=[RENO_11815]))["notices"][0]
    b = cs.read_report(sheets(reno=[RENO_11815]))["notices"][0]
    earlier = list(RENO_11815)
    earlier[10], earlier[11] = "10/12/2026", "11/12/2026"
    c = cs.read_report(sheets(reno=[earlier]))["notices"][0]
    assert cs.notice_key(a) == cs.notice_key(b) != cs.notice_key(c)


# ------------------------------------------------------------------ the pool's dates come from CP's notices, in the order CP made them
def _n(kind, code, cp_date, name="ร้าน", **data):
    return {"kind": kind, "branch_code": code, "cp_date": cp_date, "name": name, "data": data, "id": hash((kind, cp_date)) % 1000}


def test_a_new_stores_dates_and_place_come_from_its_pre_opening_row():
    got = cs.replay([_n("preopen", "24501", "2026-10-29", name="PTTOR เริงราง เสาไห้", open_date="2026-11-20", deliver_date="2026-11-19", tambon="เริงราง",
                        amphoe="เสาไห้", province="สระบุรี", zip="18160", address="โฉนดเลขที่", region="RC")])
    assert got == {"name": "PTTOR เริงราง เสาไห้", "open_date": "2026-11-20", "prev_open_date": None, "deliver_date": "2026-11-19",
                   "place": {"tambon": "เริงราง", "amphoe": "เสาไห้", "province": "สระบุรี", "zip": "18160", "address": "โฉนดเลขที่", "region": "RC"}}


def test_a_postponement_moves_the_opening_day_and_keeps_the_old_one():
    pre = _n("preopen", "24501", "2026-10-29", open_date="2026-11-20", deliver_date="2026-11-19")
    post = _n("postpone", "24501", "2026-11-10", old_open_date="2026-11-20", open_date="2026-11-27", deliver_date="2026-11-26")
    got = cs.replay([pre, post])
    assert (got["open_date"], got["prev_open_date"], got["deliver_date"]) == ("2026-11-27", "2026-11-20", "2026-11-26")


def test_notices_are_replayed_by_cps_date_whatever_order_the_mails_arrived_in():
    pre = _n("preopen", "24501", "2026-10-29", open_date="2026-11-20", deliver_date="2026-11-19")
    post = _n("postpone", "24501", "2026-11-10", old_open_date="2026-11-20", open_date="2026-11-27", deliver_date="2026-11-26")
    assert cs.replay([post, pre]) == cs.replay([pre, post])          # the forwarded batch came newest first


def test_a_renovation_or_a_closure_does_not_touch_the_opening_day():
    pre = _n("preopen", "24501", "2026-10-29", open_date="2026-11-20", deliver_date="2026-11-19")
    reno = _n("renovate", "24501", "2026-12-01", open_date="2026-12-30")
    assert cs.replay([pre, reno])["open_date"] == "2026-11-20"


# ------------------------------------------------------------------ the register follows the sheets
ROUTES = [{"id": 1, "branch": "สระบุรี", "truck_no": "30", "name": "เมืองสระบุรี - ผึ้งรวง", "driver_name": "มาโนช มินฉิมพลี", "active": True},
          {"id": 2, "branch": "สระบุรี", "truck_no": "11", "name": "เสาไห้", "driver_name": "นันทวัฒน์ แสงเพ็ง", "active": True},
          {"id": 9, "branch": "ทดสอบ", "truck_no": "T", "name": "ทดสอบ", "driver_name": "ทดสอบ", "active": True}]


def cust(id, route_id, seq, name, pack=115, active=True):
    return {"id": id, "route_id": route_id, "seq": seq, "name": name, "prices": {"pack": pack} if pack else {}, "billing": "invoice", "active": active}


def store(id, chain, code, customer_id=None, name="ร้าน", **more):
    return {"id": id, "chain": chain, "branch_code": code, "name": name, "customer_id": customer_id, "source": "sheet", "seen": None, "open_date": None,
            "prev_open_date": None, "deliver_date": None, "place": {}, "map_path": None, "dismissed_at": None, "assigned_at": None, **more}


def test_a_chain_shop_on_a_sheet_gets_its_record():
    plan = cs.plan_sync([cust(476, 1, 47, "7-11 สุดบรรทัด (รหัสสาขา 02345)"), cust(5, 1, 1, "ร้านป้าแดง", pack=None)], [], ROUTES)
    assert [(o["op"], o["row"]["chain"], o["row"]["branch_code"], o["row"]["name"], o["row"]["customer_id"]) for o in plan["ops"]] == \
        [("insert", "7-11", "02345", "สุดบรรทัด", 476)]
    assert plan["clashes"] == []


def test_the_test_route_and_dropped_shops_get_no_record():
    plan = cs.plan_sync([cust(1, 9, 1, "7-11 ทดสอบ (รหัสสาขา 99999)"), cust(2, 1, 5, "7-11 เก่า (รหัสสาขา 11111)", active=False)], [], ROUTES)
    assert plan["ops"] == []


def test_a_waiting_store_typed_onto_a_sheet_by_hand_leaves_the_pool():
    waiting = store(7, "7-11", "24501", name="PTTOR เริงราง เสาไห้", source="cp")
    plan = cs.plan_sync([cust(900, 2, 42, "7-11 ปตท. เริงราง เสาไห้ (รหัสสาขา 24501)")], [waiting], ROUTES)
    op = plan["ops"][0]
    assert (op["op"], op["id"], op["values"]["customer_id"]) == ("update", 7, 900)
    assert op["events"][0]["kind"] == "added" and "รถ 11" in op["events"][0]["note"]


def test_a_shop_dropped_on_one_truck_and_added_on_another_is_one_store_that_moved():
    old = cust(100, 1, 50, "7-11 ผึ้งรวง (รหัสสาขา 13091)", active=False)
    new = cust(200, 2, 43, "7-11 ผึ้งรวง (รหัสสาขา 13091)")
    s = store(3, "7-11", "13091", customer_id=100, seen={"route_id": 1, "prices": {"pack": 115}, "active": False, "name": old["name"]})
    plan = cs.plan_sync([old, new], [s], ROUTES)
    assert len(plan["ops"]) == 1 and plan["ops"][0]["values"]["customer_id"] == 200
    assert plan["ops"][0]["events"][0]["kind"] == "moved" and "รถ 11" in plan["ops"][0]["events"][0]["note"]


def test_one_branch_code_on_two_sheets_is_a_clash_not_a_second_store():
    a, b = cust(100, 1, 50, "7-11 ผึ้งรวง (รหัสสาขา 13091)"), cust(200, 2, 43, "7-11 ผึ้งรวง (รหัสสาขา 13091)")
    s = store(3, "7-11", "13091", customer_id=100, seen={"route_id": 1, "prices": {"pack": 115}, "active": True, "name": a["name"]})
    plan = cs.plan_sync([a, b], [s], ROUTES)
    assert plan["ops"] == []
    assert plan["clashes"] == [{"chain": "7-11", "code": "13091", "customer_ids": [100, 200]}]


def test_two_new_rows_with_one_code_make_one_store_and_a_clash():
    a, b = cust(100, 1, 50, "Big C Mini แก่งขนุน (รหัสสาขา 21598)", pack=119), cust(200, 2, 43, "Big C Mini แก่งขนุน (รหัสสาขา 21598)", pack=119)
    plan = cs.plan_sync([a, b], [], ROUTES)
    assert [o["row"]["customer_id"] for o in plan["ops"]] == [100]
    assert plan["clashes"] == [{"chain": "bigc", "code": "21598", "customer_ids": [100, 200]}]


def test_a_price_changed_on_the_sheet_is_a_line_in_the_stores_history():
    c = cust(476, 1, 47, "7-11 สุดบรรทัด (รหัสสาขา 02345)", pack=120)
    s = store(3, "7-11", "02345", customer_id=476, seen={"route_id": 1, "prices": {"pack": 115}, "active": True, "name": c["name"]})
    op = cs.plan_sync([c], [s], ROUTES)["ops"][0]
    assert op["values"]["seen"]["prices"] == {"pack": 120}
    assert [(e["kind"], e["note"]) for e in op["events"]] == [("price", "เปลี่ยนราคา แพ็ค 115 เป็น 120")]


def test_a_shop_taken_off_its_sheet_is_a_line_in_the_stores_history():
    c = cust(476, 1, 47, "7-11 สุดบรรทัด (รหัสสาขา 02345)", active=False)
    s = store(3, "7-11", "02345", customer_id=476, seen={"route_id": 1, "prices": {"pack": 115}, "active": True, "name": c["name"]})
    op = cs.plan_sync([c], [s], ROUTES)["ops"][0]
    assert [(e["kind"], e["note"]) for e in op["events"]] == [("dropped", "เลิกส่ง ออกจากใบงาน รถ 30")]


def test_nothing_changed_on_the_sheets_means_nothing_is_written():
    c = cust(476, 1, 47, "7-11 สุดบรรทัด (รหัสสาขา 02345)")
    s = store(3, "7-11", "02345", customer_id=476, seen={"route_id": 1, "prices": {"pack": 115}, "active": True, "name": c["name"]})
    assert cs.plan_sync([c], [s], ROUTES) == {"ops": [], "clashes": []}


def test_a_chain_shop_with_no_code_in_its_name_still_gets_a_record():
    plan = cs.plan_sync([cust(70, 1, 70, "CJx / ชุมชนไผ่ต่ำ", pack=119)], [], ROUTES)
    assert [(o["row"]["chain"], o["row"]["branch_code"], o["row"]["name"]) for o in plan["ops"]] == [("cj", None, "ชุมชนไผ่ต่ำ")]


# ------------------------------------------------------------------ what a new chain row gets
def test_the_chains_price_is_what_most_of_its_shops_pay_today():
    rows = [cust(1, 1, 1, "Lotus's ก (รหัสสาขา 1000)", pack=100), cust(2, 1, 2, "Lotus's ข (รหัสสาขา 1001)", pack=100), cust(3, 1, 3, "Lotus's ค (รหัสสาขา 1002)", pack=None),
            cust(4, 1, 4, "Lotus's ง (รหัสสาขา 1003)", pack=105), cust(5, 1, 5, "7-11 จ (รหัสสาขา 10004)", pack=115)]
    assert cs.chain_price("lotus", rows) == {"pack": 100}
    assert cs.chain_price("7-11", rows) == {"pack": 115}
    assert cs.chain_price("bigc", rows) == {"pack": 119}               # no Big C on any sheet yet: the contract price


def test_a_new_chain_shop_goes_after_the_routes_other_shops_of_that_chain():
    rows = [cust(1, 2, 1, "ร้านป้า", pack=None), cust(2, 2, 2, "7-11 ก (รหัสสาขา 10001)"), cust(3, 2, 3, "7-11 ข (รหัสสาขา 10002)"),
            cust(4, 2, 4, "Lotus's ค (รหัสสาขา 1002)", pack=100), cust(5, 2, 5, "ร้านลุง", pack=None)]
    assert cs.next_seq(rows, "7-11") == 4
    assert cs.next_seq(rows, "lotus") == 5
    assert cs.next_seq(rows, "bigc") == 5                              # none of its own: after the last chain shop
    assert cs.next_seq(rows[:1], "7-11") == 2                          # no chain shop at all: the end of the route
    assert cs.next_seq([], "7-11") == 1


# ------------------------------------------------------------------ what the pages show
from datetime import date as _date

TODAY = _date(2026, 12, 22)


def notice(id, kind, code, cp_date, seen_at=None, name="ร้าน", **data):
    return {"id": id, "chain": "7-11", "branch_code": code, "kind": kind, "name": name, "data": data, "cp_date": cp_date, "seen_at": seen_at}


def show(stores, customers=(), notices=(), files=(), clashes=()):
    return cs.view(list(stores), list(customers), ROUTES, list(notices), list(files), TODAY, list(clashes))


def test_a_store_no_truck_has_yet_waits_with_the_days_since_it_opened():
    v = show([store(7, "7-11", "24501", name="PTTOR เริงราง เสาไห้", source="cp", open_date="2026-11-20", deliver_date="2026-11-19",
                    place={"tambon": "เริงราง", "amphoe": "เสาไห้"})])
    s = v["stores"][0]
    assert (s["status"], s["route"], s["days_open"], s["flags"]) == ("waiting", None, 32, ["waiting"])
    assert s["sheet_name"] == "7-11 ปตท. เริงราง เสาไห้ (รหัสสาขา 24501)"      # the name it will get on a sheet
    assert s["prices"] == {"pack": 115}                                       # and the price
    assert v["counts"]["waiting"] == 1 and v["counts"]["attention"] == 1


def test_a_store_that_opens_next_week_counts_the_days_to_go():
    s = show([store(7, "7-11", "24600", source="cp", open_date="2026-12-29")])["stores"][0]
    assert s["days_open"] == -7


def test_a_store_on_a_sheet_shows_its_truck_driver_place_in_line_and_price():
    c = cust(476, 1, 47, "7-11 สุดบรรทัด (รหัสสาขา 02345)")
    s = show([store(3, "7-11", "02345", customer_id=476, name="สุดบรรทัด")], [c])["stores"][0]
    assert s["status"] == "on_sheet" and s["flags"] == []
    assert s["route"] == {"id": 1, "truck_no": "30", "name": "เมืองสระบุรี - ผึ้งรวง", "driver": "มาโนช"}
    assert (s["seq"], s["prices"], s["sheet_name"]) == (47, {"pack": 115}, "7-11 สุดบรรทัด (รหัสสาขา 02345)")


def test_a_store_whose_sheet_row_was_dropped_is_not_counted_as_delivered():
    c = cust(476, 1, 47, "7-11 สุดบรรทัด (รหัสสาขา 02345)", active=False)
    v = show([store(3, "7-11", "02345", customer_id=476)], [c])
    assert v["stores"][0]["status"] == "dropped"
    assert v["counts"]["on_sheet"] == {"7-11": 0, "bigc": 0, "lotus": 0, "cj": 0} and v["counts"]["waiting"] == 0


def test_a_store_the_owner_said_we_do_not_deliver_leaves_the_pool_but_stays_in_the_register():
    v = show([store(7, "7-11", "24501", source="cp", dismissed_at="2026-12-20T03:00:00+00:00")])
    assert v["stores"][0]["status"] == "dismissed" and v["stores"][0]["flags"] == [] and v["counts"]["waiting"] == 0


def test_a_store_on_a_sheet_that_cp_closed_for_good_is_flagged():
    c = cust(1076, 1, 54, "7-11 บขส. สระบุรี (รหัสสาขา 01118)")
    temp = notice(1, "close", "01118", "2026-11-11", status="ปิดชั่วคราว", close_date="2026-10-01", reopen_date="2026-12-01", stop_date="2026-09-26")
    perm = notice(2, "close", "01118", "2026-11-11", status="ปิดถาวร", close_date="2026-12-01", reopen_date=None, stop_date="2026-09-26")
    v = show([store(3, "7-11", "01118", customer_id=1076)], [c], [temp, perm])
    assert v["stores"][0]["flags"] == ["cp_closed"]
    assert v["stores"][0]["cp_note"] == "ปิดถาวร 01/12/2026"
    ch = v["changes"]
    assert len(ch) == 1 and ch[0]["code"] == "01118" and ch[0]["store_id"] == 3 and ch[0]["can_drop"] is True and ch[0]["closed"] is True
    assert ch[0]["lines"] == ["ปิดถาวร 01/12/2026 · งดรับสินค้า 26/09/2026", "ปิดชั่วคราว 01/10/2026 เปิดอีกครั้ง 01/12/2026 · งดรับสินค้า 26/09/2026"]
    assert ch[0]["notice_ids"] == [2, 1]


def test_a_renovation_notice_reads_as_one_line_and_is_gone_once_seen():
    c = cust(558, 1, 62, "7-11 ปตท. ตะกุด (รหัสสาขา 11815)")
    reno = notice(5, "renovate", "11815", "2026-12-12", open_date="2026-12-18", to="2026-12-17", resume_at="2026-12-17 08:00", stop_at="2026-10-27 08:00", **{"from": "2026-10-28"})
    v = show([store(3, "7-11", "11815", customer_id=558)], [c], [reno])
    assert v["changes"][0]["lines"] == ["รีโนเวท ปิด 28/10/2026 - 17/12/2026 · เปิด 18/12/2026 · เริ่มรับสินค้า 17/12/2026 08:00"]
    assert v["changes"][0]["closed"] is False and v["stores"][0]["flags"] == []
    seen = dict(reno, seen_at="2026-12-22T01:00:00+00:00")
    v2 = show([store(3, "7-11", "11815", customer_id=558)], [c], [seen])
    assert v2["changes"] == [] and v2["stores"][0]["cp_note"].startswith("รีโนเวท")       # still the store's note


def test_a_postponed_opening_of_a_waiting_store_shows_on_its_row_not_as_a_change_to_tick():
    post = notice(9, "postpone", "24501", "2026-11-10", old_open_date="2026-11-20", open_date="2026-11-27")
    v = show([store(7, "7-11", "24501", source="cp", open_date="2026-11-27", prev_open_date="2026-11-20")], [], [post])
    assert v["changes"] == [] and v["stores"][0]["prev_open_date"] == "2026-11-20"


def test_a_notice_about_a_code_no_sheet_has_is_shown_with_no_store():
    v = show([], [], [notice(4, "close", "09999", "2026-12-01", name="ที่ไหนไม่รู้", status="ปิดถาวร", close_date="2026-12-05")])
    assert (v["changes"][0]["store_id"], v["changes"][0]["name"], v["changes"][0]["can_drop"]) == (None, "ที่ไหนไม่รู้", False)


def test_a_shop_with_no_price_no_code_or_a_code_on_two_sheets_is_flagged():
    rows = [cust(1, 1, 102, "Lotus's หินกอง 2 (รหัสสาขา 2395)", pack=None), cust(2, 1, 70, "CJx / ชุมชนไผ่ต่ำ", pack=119), cust(3, 1, 50, "7-11 ผึ้งรวง (รหัสสาขา 13091)"),
            cust(4, 2, 43, "7-11 ผึ้งรวง (รหัสสาขา 13091)")]
    v = show([store(1, "lotus", "2395", customer_id=1), store(2, "cj", None, customer_id=2), store(3, "7-11", "13091", customer_id=3)], rows,
             clashes=[{"chain": "7-11", "code": "13091", "customer_ids": [3, 4]}])
    flags = {s["id"]: s["flags"] for s in v["stores"]}
    assert flags == {1: ["no_price"], 2: ["no_code"], 3: ["dup"]}
    dup = next(s for s in v["stores"] if s["id"] == 3)
    assert dup["dup_on"] == ["รถ 11 ลำดับ 43"]


def test_the_stores_that_need_a_look_come_first_then_by_truck_and_place_in_line():
    rows = [cust(1, 1, 60, "Big C Mini แก่งขนุน (รหัสสาขา 21598)", pack=119), cust(2, 2, 35, "7-11 โรงพยาบาลสระบุรี (รหัสสาขา 00652)"),
            cust(3, 1, 47, "7-11 สุดบรรทัด (รหัสสาขา 02345)")]
    v = show([store(1, "bigc", "21598", customer_id=1), store(2, "7-11", "00652", customer_id=2), store(3, "7-11", "02345", customer_id=3),
              store(4, "7-11", "24180", source="cp", open_date="2026-12-21"), store(5, "7-11", "24501", source="cp", open_date="2026-11-20")], rows)
    assert [s["id"] for s in v["stores"]] == [5, 4, 2, 3, 1]          # waiting longest first; then truck 11, then truck 30 by place in line


def test_each_route_carries_its_count_of_chain_shops_for_the_chart():
    rows = [cust(1, 1, 60, "Big C Mini แก่งขนุน (รหัสสาขา 21598)", pack=119), cust(3, 1, 47, "7-11 สุดบรรทัด (รหัสสาขา 02345)"), cust(9, 1, 1, "ร้านป้า", pack=None)]
    v = show([store(1, "bigc", "21598", customer_id=1), store(3, "7-11", "02345", customer_id=3)], rows)
    r30 = next(r for r in v["routes"] if r["truck_no"] == "30")
    assert r30["chains"] == {"7-11": 1, "bigc": 1, "lotus": 0, "cj": 0} and r30["driver"] == "มาโนช"
    assert [r["truck_no"] for r in v["routes"]] == ["11", "30"]        # the dropdown: by truck number, the test route never


def test_the_files_read_are_listed_newest_report_first_with_what_each_said():
    files = [{"id": 1, "kind": "report", "cp_date": "2026-10-29", "filename": "a.xls", "source": "mail", "received_at": "2026-12-14T08:56:00+00:00",
              "summary": {"notices": [{"kind": "preopen", "code": "24501", "name": "PTTOR เริงราง เสาไห้"}]}},
             {"id": 2, "kind": "report", "cp_date": "2026-11-11", "filename": "b.xls", "source": "mail", "received_at": "2026-11-23T08:30:00+00:00",
              "summary": {"notices": [{"kind": "renovate", "code": "11815", "name": "x"}, {"kind": "close", "code": "01118", "name": "y", "status": "ปิดถาวร"}]}},
             {"id": 3, "kind": "map", "cp_date": None, "filename": "24501rc_m.xlsx", "source": "mail", "received_at": "2026-12-14T08:56:00+00:00", "summary": {"code": "24501"}}]
    v = show([], files=files)
    assert [(f["cp_date"], f["text"]) for f in v["files"]] == [("2026-11-11", "รีโนเวท 11815 · ปิดถาวร 01118"), ("2026-10-29", "เปิดใหม่ 24501 PTTOR เริงราง เสาไห้")]
    assert v["last_cp_date"] == "2026-11-11"


# ================================================================== with the tables (an in-memory stand-in for Supabase)
import base64
import copy
import hashlib


class FakeDb:
    """Tables as lists of dicts, with the PostgREST filters the app uses (eq / neq / gt / gte / in / is.null), ids and one unique rule."""
    UNIQUE = {"chain_store_notices": ["key"], "chain_mail_files": ["sha256"]}
    DEFAULTS = {"sale_route_customers": {"active": True}}             # what the real columns default to

    def __init__(self, **tables):
        self.t = {k: [dict(r) for r in v] for k, v in tables.items()}
        self.files = {}

    def _match(self, row, params):
        for k, cond in params.items():
            if k in ("select", "order", "limit", "offset"):
                continue
            v = row.get(k)
            op, _, arg = str(cond).partition(".")
            if op == "eq" and str(v).lower() != arg.lower():
                return False
            if op == "neq" and str(v).lower() == arg.lower():
                return False
            if op == "gte" and not (v is not None and float(v) >= float(arg)):
                return False
            if op == "gt" and not (v is not None and float(v) > float(arg)):
                return False
            if op == "in" and str(v) not in arg.strip("()").split(","):
                return False
            if cond == "is.null" and v is not None:
                return False
            if cond == "not.is.null" and v is None:
                return False
        return True

    def select(self, table, params=None):
        rows = [copy.deepcopy(r) for r in self.t.setdefault(table, []) if self._match(r, params or {})]
        for part in reversed(((params or {}).get("order") or "").split(",")):
            if part:
                col, _, way = part.partition(".")
                rows.sort(key=lambda r: (r.get(col) is None, r.get(col)), reverse=way == "desc")
        lim = (params or {}).get("limit")
        return rows[:int(lim)] if lim else rows

    select_all = select

    def insert(self, table, rows, on_conflict=None, ignore_duplicates=False):
        out = []
        for r in rows:
            have = self.t.setdefault(table, [])
            cols = self.UNIQUE.get(table)
            if cols and any(all(h.get(c) == r.get(c) for c in cols) for h in have):
                if ignore_duplicates:
                    continue
                raise AssertionError(f"duplicate in {table}")
            row = {"id": max([h.get("id") or 0 for h in have] or [0]) + 1, **self.DEFAULTS.get(table, {}), **copy.deepcopy(r)}
            have.append(row)
            out.append(copy.deepcopy(row))
        return out

    def update(self, table, match, values):
        hit = [r for r in self.t.setdefault(table, []) if self._match(r, match)]
        for r in hit:
            r.update(copy.deepcopy(values))
        return [copy.deepcopy(r) for r in hit]

    def storage_upload(self, path, data, content_type, upsert=False, bucket="b"):
        self.files[path] = data

    def storage_download(self, path, bucket="b"):
        return self.files[path]


@pytest.fixture
def db(monkeypatch):
    from app import supabase
    d = FakeDb(sale_routes=ROUTES, sale_route_customers=[
        cust(1, 2, 1, "ร้านป้าแดง", pack=None), cust(2, 2, 2, "7-11 เสาไห้ (รหัสสาขา 14661)"), cust(3, 2, 3, "Lotus's ชุมชนสวนดอกไม้ (รหัสสาขา 3765)", pack=100),
        cust(10, 1, 1, "7-11 บขส. สระบุรี (รหัสสาขา 01118)"), cust(11, 1, 2, "Big C Mini แก่งขนุน (รหัสสาขา 21598)", pack=119)])
    for name in ("select", "select_all", "insert", "update", "storage_upload", "storage_download"):
        monkeypatch.setattr(supabase, name, getattr(d, name))
    monkeypatch.setattr(supabase, "configured", lambda: True)
    monkeypatch.setattr(cs, "today", lambda: TODAY)
    return d


def xlsx(rows_by_sheet) -> bytes:
    import openpyxl
    wb = openpyxl.Workbook()
    wb.remove(wb.active)
    for name, rows in rows_by_sheet.items():
        ws = wb.create_sheet(name)
        for row in rows:
            ws.append(row)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def report_file(day="29-10-2026", **rows):
    return (f"รายงานข้อมูล_Supplier {day}.xls", xlsx(sheets(**rows)))


def stores_of(db):
    return {s["branch_code"]: s for s in db.t.get("chain_stores", [])}


def test_reading_the_sheets_makes_a_record_for_every_chain_shop(db):
    v = cs.overview()
    assert sorted((s["chain"], s["code"], s["status"]) for s in v["stores"]) == \
        [("7-11", "01118", "on_sheet"), ("7-11", "14661", "on_sheet"), ("bigc", "21598", "on_sheet"), ("lotus", "3765", "on_sheet")]
    assert len(db.t["chain_store_events"]) == 4
    cs.overview()
    assert len(db.t["chain_stores"]) == 4 and len(db.t["chain_store_events"]) == 4        # a second look writes nothing


def test_a_new_store_in_cps_report_waits_in_the_pool(db):
    out = cs.ingest([report_file(pre=[PRE_24501])], source="upload", who="เจ้าของ")
    assert out["files"] == [{"name": "รายงานข้อมูล_Supplier 29-10-2026.xls", "result": "read", "text": "เปิดใหม่ 24501 PTTOR เริงราง เสาไห้", "problems": []}]
    v = cs.overview()
    pool = [s for s in v["stores"] if s["status"] == "waiting"]
    assert [(s["code"], s["name"], s["open_date"], s["deliver_date"], s["place"]["amphoe"], s["days_open"]) for s in pool] == \
        [("24501", "PTTOR เริงราง เสาไห้", "2026-11-20", "2026-11-19", "เสาไห้", 32)]
    assert v["last_cp_date"] == "2026-10-29" and v["files"][0]["text"] == "เปิดใหม่ 24501 PTTOR เริงราง เสาไห้"


def test_the_same_file_twice_is_read_once(db):
    f = report_file(pre=[PRE_24501])
    cs.ingest([f], source="mail", who="อีเมล", message_id="m1")
    again = cs.ingest([f], source="mail", who="อีเมล", message_id="m2")          # the same mail, forwarded again
    assert again["files"][0]["result"] == "seen"
    assert len(db.t["chain_mail_files"]) == 1 and len(db.t["chain_store_notices"]) == 1 and len(stores_of(db)) == 1 + 4


def test_a_notice_repeated_in_a_later_report_is_kept_once(db):
    cs.ingest([report_file("11-11-2026", close=[CLOSE_PERM])], source="upload", who="เจ้าของ")
    cs.ingest([report_file("18-11-2026", close=[CLOSE_PERM], pre=[PRE_24501])], source="upload", who="เจ้าของ")
    assert sorted(n["kind"] for n in db.t["chain_store_notices"]) == ["close", "preopen"]


def test_a_new_store_notice_for_a_branch_already_on_a_sheet_makes_no_second_store(db):
    row = list(PRE_24501)
    row[0], row[1] = "14661", "PTTOR เสาไห้"
    cs.ingest([report_file(pre=[row])], source="upload", who="เจ้าของ")
    v = cs.overview()
    assert [s["status"] for s in v["stores"] if s["code"] == "14661"] == ["on_sheet"] and v["counts"]["waiting"] == 0


def test_a_postponement_that_arrives_before_the_first_notice_still_ends_on_the_new_day(db):
    post = ["24501", "PTTOR เริงราง เสาไห้", "RC", "โฉนดเลขที่", "", "เริงราง", "เสาไห้", "สระบุรี", "18160", "20/11/2026", "27/11/2026", "26/11/2026"]
    cs.ingest([report_file("10-11-2026", post=[post])], source="mail", who="อีเมล")
    assert "24501" not in stores_of(db)                                           # a postponement alone is not a new store
    cs.ingest([report_file("29-10-2026", pre=[PRE_24501])], source="mail", who="อีเมล")
    s = stores_of(db)["24501"]
    assert (s["open_date"], s["prev_open_date"], s["deliver_date"]) == ("2026-11-27", "2026-11-20", "2026-11-26")


def test_a_file_that_is_not_cps_is_refused_and_nothing_is_kept(db):
    out = cs.ingest([("ใบแจ้งหนี้.xlsx", xlsx({"Sheet1": [["a"], ["b"]]}))], source="upload", who="เจ้าของ")
    assert out["files"][0]["result"] == "refused" and db.t.get("chain_mail_files", []) == []


def test_picking_a_truck_puts_the_store_on_that_drivers_sheet(db):
    cs.ingest([report_file(pre=[PRE_24501])], source="upload", who="เจ้าของ")
    sid = stores_of(db)["24501"]["id"]
    out = cs.assign(sid, route_id=2, who="ญิง")
    row = next(c for c in db.t["sale_route_customers"] if c["id"] == out["customer_id"])
    assert (row["name"], row["billing"], row["prices"], row["seq"], row["route_id"], row["active"]) == \
        ("7-11 ปตท. เริงราง เสาไห้ (รหัสสาขา 24501)", "invoice", {"pack": 115.0}, 3, 2, True)
    assert [(c["seq"], c["name"][:5]) for c in sorted(db.t["sale_route_customers"], key=lambda c: c["seq"]) if c["route_id"] == 2 and c["seq"] >= 2] == \
        [(2, "7-11 "), (3, "7-11 "), (4, "Lotus")]                                # after the route's 7-11s; Lotus's moved down one
    s = stores_of(db)["24501"]
    assert s["customer_id"] == row["id"] and s["assigned_by"] == "ญิง"
    assert db.t["chain_store_events"][-1]["note"] == "เข้าใบงาน รถ 11 ลำดับ 3" and db.t["chain_store_events"][-1]["who"] == "ญิง"
    v = cs.overview()
    assert v["counts"]["waiting"] == 0 and v["counts"]["added_30d"] == 1


def test_a_store_already_on_a_sheet_cannot_be_put_on_a_second_one(db):
    cs.ingest([report_file(pre=[PRE_24501])], source="upload", who="เจ้าของ")
    sid = stores_of(db)["24501"]["id"]
    cs.assign(sid, route_id=2, who="ญิง")
    with pytest.raises(cs.ChainError, match="รถ 11"):
        cs.assign(sid, route_id=1, who="ญิง")
    assert sum(1 for c in db.t["sale_route_customers"] if "24501" in c["name"]) == 1


def test_a_store_typed_onto_a_sheet_by_hand_cannot_then_be_added_from_the_pool(db):
    cs.ingest([report_file(pre=[PRE_24501])], source="upload", who="เจ้าของ")
    sid = stores_of(db)["24501"]["id"]
    db.t["sale_route_customers"].append(cust(50, 1, 3, "7-11 เริงราง (รหัสสาขา 24501)"))       # typed in the ordinary window meanwhile
    with pytest.raises(cs.ChainError, match="รถ 30"):
        cs.assign(sid, route_id=2, who="ญิง")


def test_the_office_may_change_the_name_and_the_place_in_line_but_not_the_code(db):
    cs.ingest([report_file(pre=[PRE_24501])], source="upload", who="เจ้าของ")
    sid = stores_of(db)["24501"]["id"]
    with pytest.raises(cs.ChainError):
        cs.assign(sid, route_id=2, who="ญิง", name="7-11 เริงราง (รหัสสาขา 99999)")
    with pytest.raises(cs.ChainError):
        cs.assign(sid, route_id=2, who="ญิง", name="ร้านเริงราง")
    out = cs.assign(sid, route_id=2, who="ญิง", name="7-11 ปตท. เริงราง (รหัสสาขา 24501)", seq=1)
    row = next(c for c in db.t["sale_route_customers"] if c["id"] == out["customer_id"])
    assert (row["name"], row["seq"]) == ("7-11 ปตท. เริงราง (รหัสสาขา 24501)", 1)


def test_a_big_c_branch_is_typed_by_code_and_name_and_goes_straight_onto_the_sheet(db):
    out = cs.add_store("bigc", "22345", "Mini ตลาดเสาไห้", who="ญิง", route_id=2)
    row = next(c for c in db.t["sale_route_customers"] if c["id"] == out["customer_id"])
    assert (row["name"], row["billing"], row["prices"], row["seq"]) == ("Big C Mini ตลาดเสาไห้ (รหัสสาขา 22345)", "invoice", {"pack": 119.0}, 4)
    assert stores_of(db)["22345"]["source"] == "manual" and stores_of(db)["22345"]["customer_id"] == row["id"]


def test_a_branch_code_that_is_on_a_sheet_is_refused_with_the_truck_that_has_it(db):
    with pytest.raises(cs.ChainError, match="รหัสสาขา 21598 อยู่ในใบงาน รถ 30 แล้ว"):
        cs.add_store("bigc", "21598", "Mini แก่งขนุน", who="ญิง", route_id=2)
    assert cs.check_code("bigc", "21598") == {"ok": False, "text": "รหัสสาขา 21598 อยู่ในใบงาน รถ 30 แล้ว (Big C Mini แก่งขนุน (รหัสสาขา 21598))"}
    assert cs.check_code("bigc", "22345") == {"ok": True, "text": "รหัสสาขา 22345 ยังไม่อยู่ในใบงานของรถสายใด"}
    assert cs.check_code("lotus", "21598")["ok"] is True                          # another chain's code is another branch


def test_a_coming_branch_of_any_chain_can_be_put_in_the_pool_by_hand(db):
    cs.add_store("lotus", "4001", "ตลาดใหม่", who="เจ้าของ", open_date="2027-01-05")
    v = cs.overview()
    assert [(s["chain"], s["code"], s["status"], s["open_date"], s["prices"]) for s in v["stores"] if s["status"] == "waiting"] == \
        [("lotus", "4001", "waiting", "2027-01-05", {"pack": 100.0})]
    assert cs.check_code("lotus", "4001")["ok"] is True                            # waiting is not "on a sheet": it can still be added
    with pytest.raises(cs.ChainError, match="รออยู่ในรายการ"):
        cs.add_store("lotus", "4001", "ตลาดใหม่", who="เจ้าของ")                     # but not put in the pool twice


def test_a_branch_typed_in_the_window_that_already_waits_in_the_pool_is_that_store(db):
    cs.ingest([report_file(pre=[PRE_24501])], source="upload", who="เจ้าของ")
    out = cs.add_store("7-11", "24501", "เริงราง", who="ญิง", route_id=2)
    assert len([s for s in db.t["chain_stores"] if s["branch_code"] == "24501"]) == 1
    assert stores_of(db)["24501"]["customer_id"] == out["customer_id"]


def test_cps_closure_notice_never_drops_the_shop_the_button_does(db):
    cs.ingest([report_file("11-11-2026", close=[CLOSE_TEMP, CLOSE_PERM])], source="upload", who="เจ้าของ")
    v = cs.overview()
    assert next(c for c in db.t["sale_route_customers"] if c["id"] == 10)["active"] is True
    ch = v["changes"][0]
    assert (ch["code"], ch["closed"], ch["can_drop"]) == ("01118", True, True)
    cs.drop(ch["store_id"], who="เจ้าของ")
    assert next(c for c in db.t["sale_route_customers"] if c["id"] == 10)["active"] is False
    v2 = cs.overview()
    assert v2["changes"] == [] and next(s for s in v2["stores"] if s["code"] == "01118")["status"] == "dropped"
    assert all(n["seen_by"] == "เจ้าของ" for n in db.t["chain_store_notices"])
    assert [e["note"] for e in db.t["chain_store_events"] if e["kind"] == "dropped"] == ["เลิกส่ง ออกจากใบงาน รถ 30"]


def test_a_notice_ticked_as_seen_leaves_the_list_and_stays_in_the_stores_history(db):
    cs.ingest([report_file("12-12-2026", reno=[RENO_11815])], source="upload", who="เจ้าของ")
    db.t["sale_route_customers"].append(cust(558, 1, 62, "7-11 ปตท. ตะกุด (รหัสสาขา 11815)"))
    ch = cs.overview()["changes"][0]
    cs.ack(ch["notice_ids"], who="ญิง")
    assert cs.overview()["changes"] == []
    h = cs.history(ch["store_id"])
    assert h["store"]["code"] == "11815"
    assert [x["text"] for x in h["lines"] if x["kind"] == "renovate"] == ["รีโนเวท ปิด 28/10/2026 - 17/12/2026 · เปิด 18/12/2026 · เริ่มรับสินค้า 17/12/2026 08:00"]


def test_a_store_we_will_not_deliver_leaves_the_pool_and_can_come_back(db):
    cs.ingest([report_file(pre=[PRE_24501])], source="upload", who="เจ้าของ")
    sid = stores_of(db)["24501"]["id"]
    cs.dismiss(sid, True, who="เจ้าของ", note="ไกลเกิน")
    assert cs.overview()["counts"]["waiting"] == 0
    with pytest.raises(cs.ChainError):
        cs.dismiss(next(s["id"] for s in db.t["chain_stores"] if s["branch_code"] == "14661"), True, who="เจ้าของ")   # one on a sheet: เลิกส่ง is the way
    cs.dismiss(sid, False, who="เจ้าของ")
    assert cs.overview()["counts"]["waiting"] == 1


# ------------------------------------------------------------------ the mailbox
def test_a_mail_with_the_right_key_is_read_and_a_wrong_key_is_refused(db):
    key = cs.new_mail_key("เจ้าของ")["key"]
    assert not any(key in str(r) for r in db.t["chain_mail_keys"])                 # only its hash is kept
    name, data = report_file(pre=[PRE_24501])
    body = {"key": key, "message_id": "m1", "subject": "ส่งต่อ: แจ้งข้อมูลร้านจากระบบ Pre-Opening Data", "files": [{"name": name, "data": base64.b64encode(data).decode()}]}
    out = cs.mail_in(body)
    assert out["files"][0]["result"] == "read" and "24501" in stores_of(db)
    assert db.t["chain_mail_files"][0]["source"] == "mail" and db.t["chain_mail_files"][0]["message_id"] == "m1"
    with pytest.raises(cs.BadKey):
        cs.mail_in({**body, "key": "x" * 43})
    with pytest.raises(cs.BadKey):
        cs.mail_in({**body, "key": ""})


def test_a_new_key_ends_the_old_one(db):
    old = cs.new_mail_key("เจ้าของ")["key"]
    new = cs.new_mail_key("เจ้าของ")["key"]
    with pytest.raises(cs.BadKey):
        cs.mail_in({"key": old, "files": []})
    assert cs.mail_in({"key": new, "files": []}) == {"files": []}
    st = cs.mail_status()
    assert st["key_set"] is True and st["last_used_at"]


def test_the_script_for_gmail_carries_the_address_and_the_key():
    js = cs.apps_script("https://icebox.example", "KEY123")
    assert "https://icebox.example/api/chain-mail/in" in js and "'KEY123'" in js and "Pre-Opening Data" in js
    assert "everyHours(1)" in js


# ------------------------------------------------------------------ the map CP sends with a new store
def map_file(code="24501"):
    from PIL import Image
    import openpyxl
    from openpyxl.drawing.image import Image as XlImage
    wb = openpyxl.Workbook()
    ws = wb.active
    for cell, v in {"A46": "แผนที่สาขา", "C46": "PTTOR เริงราง เสาไห้", "A47": "รหัสร้าน", "C47": int(code), "D47": "Zone", "E47": "RC", "F47": "Type",
                    "G47": "PTTOR Dealer", "D57": "ร้านเปิด 24 ชั่วโมง"}.items():
        ws[cell] = v
    for size, at in (((4, 4), "A1"), ((300, 200), "A3")):                          # a little logo and the map itself
        buf = io.BytesIO()
        Image.new("RGB", size, (200, 30, 30)).save(buf, "PNG")
        buf.seek(0)
        ws.add_image(XlImage(buf), at)
    out = io.BytesIO()
    wb.save(out)
    return (f"{code}rc_m.xlsx", out.getvalue())


def test_the_map_workbook_gives_the_branch_its_type_and_the_biggest_picture():
    m = cs.read_map(map_file()[1])
    assert (m["code"], m["type"], m["open24"]) == ("24501", "PTTOR Dealer", True)
    from PIL import Image
    assert Image.open(io.BytesIO(m["image"])).size == (300, 200)


def test_the_map_is_kept_with_its_store_whichever_file_is_read_first(db):
    out = cs.ingest([map_file(), report_file(pre=[PRE_24501])], source="mail", who="อีเมล")
    assert sorted(f["result"] for f in out["files"]) == ["read", "read"]
    s = stores_of(db)["24501"]
    assert s["map_path"] == "chain-stores/maps/7-11-24501.png" and s["place"]["type"] == "PTTOR Dealer" and s["place"]["open24"] is True
    data, mime = cs.map_image(s["id"])
    assert mime == "image/png" and data[:4] == b"\x89PNG"
    v = cs.overview()
    assert next(x for x in v["stores"] if x["code"] == "24501")["has_map"] is True


def test_a_map_that_comes_days_before_its_report_waits_for_the_store(db):
    cs.ingest([map_file()], source="mail", who="อีเมล")
    assert "24501" not in stores_of(db)
    cs.ingest([report_file(pre=[PRE_24501])], source="mail", who="อีเมล")
    assert stores_of(db)["24501"]["map_path"] == "chain-stores/maps/7-11-24501.png"


# ============================================================================================ the server's doors
@pytest.fixture
def web(db, monkeypatch):
    from fastapi.testclient import TestClient
    from app import main
    object.__setattr__(main.settings, "app_token", "secret")
    monkeypatch.setattr(main.supabase, "configured", lambda: True)
    return TestClient(main.app)


OWNER = {"x-app-token": "secret"}


def test_the_page_asks_under_the_sales_sheets_menu_so_the_bookkeeper_who_has_it_may_use_it(web):
    from app import users
    assert web.get("/api/sales-routes/chain-stores").status_code == 403           # nobody
    r = web.get("/api/sales-routes/chain-stores", headers=OWNER)                   # and it is not taken for /api/sales-routes/{route_id}
    assert r.status_code == 200 and len(r.json()["stores"]) == 4
    for path in ("", "/upload", "/assign", "/add", "/check", "/drop", "/ack", "/dismiss", "/7/history", "/7/map"):
        assert users.allowed(["sales_sheets"], "/api/sales-routes/chain-stores" + path)
    assert not users.allowed(["orders"], "/api/sales-routes/chain-stores")


def test_a_file_dropped_on_the_page_is_read_and_the_store_is_added_to_a_sheet(web, db):
    name, data = report_file(pre=[PRE_24501])
    r = web.post("/api/sales-routes/chain-stores/upload", files=[("files", (name, data, "application/vnd.ms-excel"))], headers=OWNER)
    assert r.status_code == 200 and r.json()["files"][0]["result"] == "read"
    sid = stores_of(db)["24501"]["id"]
    r = web.post("/api/sales-routes/chain-stores/assign", json={"store_id": sid, "route_id": 2}, headers=OWNER)
    assert r.status_code == 200 and r.json()["truck_no"] == "11"
    assert db.t["chain_store_events"][-1]["who"] == "เจ้าของ"
    again = web.post("/api/sales-routes/chain-stores/assign", json={"store_id": sid, "route_id": 1}, headers=OWNER)
    assert again.status_code == 422 and "รถ 11" in again.json()["detail"]
    assert web.get(f"/api/sales-routes/chain-stores/{sid}/history", headers=OWNER).json()["store"]["code"] == "24501"


def test_the_window_checks_a_code_and_adds_a_branch_of_another_chain(web, db):
    r = web.get("/api/sales-routes/chain-stores/check", params={"chain": "bigc", "code": "21598"}, headers=OWNER)
    assert r.json()["ok"] is False and "รถ 30" in r.json()["text"]
    r = web.post("/api/sales-routes/chain-stores/add", json={"chain": "lotus", "code": "4410", "name": "go fresh หน้าพระลาน", "route_id": 2}, headers=OWNER)
    assert r.status_code == 200
    assert db.t["sale_route_customers"][-1]["name"] == "Lotus's go fresh หน้าพระลาน (รหัสสาขา 4410)"
    assert web.post("/api/sales-routes/chain-stores/add", json={"chain": "lotus", "code": "x", "name": "a"}, headers=OWNER).status_code == 422


def test_only_the_owner_makes_the_mail_key_and_the_script(web, monkeypatch):
    from app import main
    monkeypatch.setattr(main.users, "session_user", lambda t: {"id": 5, "name": "ญิง", "menus": ["sales_sheets"]} if t == "u_ying" else None)
    assert web.post("/api/sales-routes/chain-stores/mail-key", headers={"x-app-token": "u_ying"}).status_code == 403
    r = web.post("/api/sales-routes/chain-stores/mail-key", headers=OWNER)
    assert r.status_code == 200 and len(r.json()["key"]) > 30
    assert "/api/chain-mail/in" in r.json()["script"] and r.json()["key"] in r.json()["script"]


def test_the_mail_door_needs_no_sign_in_only_the_key(web, db):
    key = web.post("/api/sales-routes/chain-stores/mail-key", headers=OWNER).json()["key"]
    name, data = report_file(pre=[PRE_24501])
    body = {"message_id": "m1", "subject": "ส่งต่อ: Pre-Opening Data", "files": [{"name": name, "data": base64.b64encode(data).decode()}]}
    assert web.post("/api/chain-mail/in", json={**body, "key": "x" * 40}).status_code == 403
    assert "24501" not in stores_of(db)
    r = web.post("/api/chain-mail/in", json={**body, "key": key})
    assert r.status_code == 200 and r.json() == {"ok": True, "read": 1}            # the script is told nothing about our stores
    assert stores_of(db)["24501"]["source"] == "cp"
    assert web.post("/api/chain-mail/in", content=b"x" * (30 * 1024 * 1024), headers={"content-type": "application/json"}).status_code == 413


def test_a_cj_branch_takes_the_price_typed_for_it_the_other_chains_keep_their_own(db):
    cs.add_store("cj", "5521", "หน้าพระลาน", who="ญิง", route_id=2, pack="125")
    assert db.t["sale_route_customers"][-1]["prices"] == {"pack": 125.0}
    cs.add_store("lotus", "4410", "go fresh หน้าพระลาน", who="ญิง", route_id=2, pack="90")
    assert db.t["sale_route_customers"][-1]["prices"] == {"pack": 100.0}


# ============================================================================================ Big C's new-store mails
def _bigc_glyphs(text: str) -> str:
    """Thai as Big C's PO report prints it (its font has no Unicode table): each Thai letter comes out of the PDF as a Latin one."""
    out = []
    for ch in text:
        o = ord(ch)
        out.append(chr(o - 0xD06) if 0xE01 <= o <= 0xE3A else chr(o - 0xD0A) if 0xE3F <= o <= 0xE5B else "\x03" if ch == " " and out and ord(out[-1]) > 0xFA else ch)
    return "".join(out)


BIGC_PO_LINES = ["Page 1/ 1", "ใบสั่งซื้อ", "แผนก", "วันที่สั่งสินค้า", "วันที่ส่งสินค้า", "เลขที่ใบสั่งซื้อ", "57010 ICE", "18/08/26 15:29", "24/08/26 00:00",
                 "โอน Bank : 60", "95 EDI BIGC", "47187021", "1", "ส่งสินค้าที่", "31139 FCMDSS บจก. บีซีเอ็ม แมเนจเม้นท์ (BCM FC BCP ดุสิตา, สระบุรี)",
                 "88/11 ม.1 ต.หนองยาว อ.เมืองสระบุรี จ.สระบุรี 18000", "โทร", "เลขประจําตัวผู้เสียภาษี", "0105565019841", "ร้านค้า",
                 "6900030 สระบุรีวารีเทพ บจก. 72/9  หมู่ที่ 8", "2000003779574", "20", "4.000", "80.000", "5.950", "119.000", "476.000",
                 "Comment", "NEWSTORE_BCM  FC บางจาก ดุสิตา สระบุรี", "รวม", "476.000",
                 "19/08/2026http://bgcgoldv5.bigc.co.th/eretail/reports/x"]
BIGC_PO_TEXT = "\n".join(_bigc_glyphs(x) for x in BIGC_PO_LINES)
BIGC_SUBJECT = "ส่งต่อ: นำส่ง PO New Store 31139_ICE"
BIGC_BODY = ("จาก: SCL <x@bigc.co.th>\nชื่อเรื่อง: RE: นำส่ง PO New Store 31139_ICE\n\nเรียน คู่ค้า\n\n     ขอแจ้งพิกัด และแผนที่ร้านค้า ตามไฟล์แนบค่ะ\n\n"
             "รหัสสาขา\n\nชื่อสาขา\n\nพิกัด\n\n31139\n\nบิ๊กซี มินิ FC บางจาก ดุสิตา, สระบุรี\n\n14.469933983407005, 100.90807107849494\n\n Best regards,\n")


def bigc_pdf(lines=None) -> bytes:
    """A PDF with a text layer, as Big C's PO has (plain letters only: the stand-in font cannot print the report's own glyphs)."""
    import pymupdf
    doc = pymupdf.open()
    page = doc.new_page()
    for i, line in enumerate(lines or ["57010 ICE", "18/08/26 15:29", "24/08/26 00:00", "95 EDI BIGC", "47187021", "31139 FCMDSS BCM (BCM FC BCP DUSITA, SARABURI)",
                                       "88/11 M.1 SARABURI 18000", "Comment", "NEWSTORE_BCM  FC DUSITA SARABURI", "bigc.co.th/eretail"]):
        page.insert_text((40, 40 + 14 * i), line)
    return doc.tobytes()


def test_the_thai_of_big_cs_po_is_read_back_from_its_own_letters():
    assert cs.bigc_thai("ĤĝĪĔĲĝį") == "สระบุรี" and cs.bigc_thai("ĔĂû.") == "บจก."
    assert cs.bigc_thai("ĤľāĤĮēþ ĿĬđįŕ\x03") == "ส่งสินค้าที่ "              # the mark's own letters, and the gap the PDF leaves before a mark
    assert cs.bigc_thai("PO 47187021 FCMDSS") == "PO 47187021 FCMDSS"


def test_big_cs_new_store_po_gives_the_branch_its_name_the_delivery_day_and_the_address():
    assert cs.bigc_po_from_text(BIGC_PO_TEXT) == {
        "code": "31139", "name": "Mini FC บางจาก ดุสิตา สระบุรี", "po": "47187021", "po_date": "2026-08-18", "deliver_date": "2026-08-24",
        "address": "88/11 ม.1 ต.หนองยาว อ.เมืองสระบุรี จ.สระบุรี 18000"}


def test_an_ordinary_big_c_po_is_not_a_new_store():
    with pytest.raises(cs.ChainError, match="ร้านเปิดใหม่"):
        cs.bigc_po_from_text(BIGC_PO_TEXT.replace("NEWSTORE_", ""))
    with pytest.raises(cs.ChainError):
        cs.bigc_po_from_text("some other paper 12345 ABCDEF")


def test_big_cs_names_are_written_the_way_the_sheets_write_them():
    assert cs.bigc_name("บิ๊กซี มินิ FC บางจาก ดุสิตา, สระบุรี") == "Mini FC บางจาก ดุสิตา, สระบุรี"
    assert cs.bigc_name("BCM  FC บางจาก ดุสิตา สระบุรี") == "Mini FC บางจาก ดุสิตา สระบุรี"
    assert cs.sheet_name("bigc", "31139", "Mini FC บางจาก ดุสิตา, สระบุรี") == "Big C Mini FC บางจาก ดุสิตา, สระบุรี (รหัสสาขา 31139)"


def test_big_cs_mail_with_the_place_gives_the_code_the_name_and_the_coordinates():
    assert cs.read_bigc_mail(BIGC_SUBJECT, BIGC_BODY) == [{"code": "31139", "name": "Mini FC บางจาก ดุสิตา, สระบุรี", "lat": 14.469933983407005, "lng": 100.90807107849494}]
    assert cs.read_bigc_mail(BIGC_SUBJECT, "Dear All\n นำส่ง PO 1 สาขา") == [{"code": "31139", "name": None, "lat": None, "lng": None}]
    assert cs.read_bigc_mail("ส่งต่อ: แจ้งข้อมูลร้านจากระบบ Pre-Opening Data", BIGC_BODY) == []


def test_two_notices_about_one_new_store_add_up():
    got = cs.replay([notice(1, "preopen", "31139", "2026-08-18", name="Mini FC บางจาก ดุสิตา สระบุรี", deliver_date="2026-08-24", address="88/11 ม.1"),
                     notice(2, "preopen", "31139", "2026-08-22", name="Mini FC บางจาก ดุสิตา, สระบุรี", lat=14.4699, lng=100.9080)])
    assert got["name"] == "Mini FC บางจาก ดุสิตา, สระบุรี" and got["deliver_date"] == "2026-08-24"
    assert got["place"] == {"address": "88/11 ม.1", "lat": 14.4699, "lng": 100.9080}


def _bigc_mail(db, **more):
    key = cs.new_mail_key("เจ้าของ")["key"] if not db.t.get("chain_mail_keys") else db.bigc_key
    db.bigc_key = key
    return cs.mail_in({"key": key, "message_id": "b1", "subject": BIGC_SUBJECT, "date": "2026-08-20T02:29:18Z", **more})


def test_big_cs_po_mail_puts_the_new_branch_in_the_pool_and_the_second_mail_adds_the_place(db):
    out = _bigc_mail(db, body="Dear All\n นำส่ง PO 1 สาขา", files=[{"name": "47187021.pdf", "data": base64.b64encode(bigc_pdf()).decode()}])
    assert [(f["name"], f["result"], f["text"]) for f in out["files"]] == [("47187021.pdf", "read", "Big C เปิดใหม่ 31139 Mini FC DUSITA SARABURI")]
    s = stores_of(db)["31139"]
    assert (s["chain"], s["source"], s.get("customer_id"), s["deliver_date"], s["open_date"]) == ("bigc", "cp", None, "2026-08-24", None)
    out = _bigc_mail(db, body=BIGC_BODY, files=[])
    assert [(f["result"], f["text"]) for f in out["files"]] == [("read", "Big C เปิดใหม่ 31139 Mini FC บางจาก ดุสิตา, สระบุรี")]
    s = stores_of(db)["31139"]
    assert s["name"] == "Mini FC บางจาก ดุสิตา, สระบุรี" and s["deliver_date"] == "2026-08-24"
    assert (s["place"]["lat"], s["place"]["lng"], s["place"]["po"]) == (14.469933983407005, 100.90807107849494, "47187021")
    assert _bigc_mail(db, body=BIGC_BODY, files=[])["files"][0]["result"] == "seen"            # the same mail again
    assert len([x for x in db.t["chain_stores"] if x["chain"] == "bigc"]) == 2                 # 21598 of the sheets and this one
    v = cs.overview()
    w = next(x for x in v["stores"] if x["code"] == "31139")
    assert (w["status"], w["sheet_name"], w["prices"]) == ("waiting", "Big C Mini FC บางจาก ดุสิตา, สระบุรี (รหัสสาขา 31139)", {"pack": 119.0})
    assert v["last_cp_date"] is None                                                            # that card is about CP's mails only


def test_a_po_mail_alone_without_a_readable_po_still_names_the_branch_from_the_subject(db):
    out = _bigc_mail(db, body="Dear All\n นำส่ง PO 1 สาขา", files=[])
    assert out["files"][0]["result"] == "read" and stores_of(db)["31139"]["name"] == "31139"


def test_big_cs_new_store_notice_for_a_branch_on_a_sheet_makes_no_second_store(db):
    pdf = bigc_pdf(["18/08/26 15:29", "24/08/26 00:00", "95 EDI BIGC", "47187022", "21598 FCMDSS BCM (X)", "ADDR", "Comment", "NEWSTORE_BCM X"])
    cs.ingest([("47187022.pdf", pdf)], source="upload", who="เจ้าของ")
    assert [s["status"] for s in cs.overview()["stores"] if s["code"] == "21598"] == ["on_sheet"]


def test_a_pdf_that_is_not_a_new_store_po_is_refused_and_nothing_is_kept(db):
    out = cs.ingest([("x.pdf", bigc_pdf(["hello", "95 EDI BIGC", "47187021", "31139 FCMDSS X"]))], source="upload", who="เจ้าของ")
    assert out["files"][0]["result"] == "refused" and not db.t.get("chain_mail_files") and "31139" not in stores_of(db)


def test_the_new_big_c_branch_goes_onto_a_sheet_at_big_cs_price(db):
    _bigc_mail(db, body=BIGC_BODY, files=[{"name": "47187021.pdf", "data": base64.b64encode(bigc_pdf()).decode()}])
    cs.assign(stores_of(db)["31139"]["id"], route_id=2, who="ญิง")
    row = db.t["sale_route_customers"][-1]
    assert (row["name"], row["prices"], row["billing"]) == ("Big C Mini FC บางจาก ดุสิตา, สระบุรี (รหัสสาขา 31139)", {"pack": 119.0}, "invoice")


def test_the_gmail_script_also_looks_for_big_cs_new_store_mails_and_sends_their_text():
    js = cs.apps_script("https://icebox.example", "KEY")
    assert "PO New Store" in js and "Pre-Opening Data" in js and "getPlainBody" in js and "pdf" in js


# ============================================================================================ where a branch is: a real map, not CP's picture
def _waiting_24501(db, monkeypatch, read=(14.575894, 100.79227)):
    calls = []
    monkeypatch.setattr(cs, "read_map_ll", lambda image: (calls.append(len(image)), read)[1])
    cs.ingest([map_file(), report_file(pre=[PRE_24501])], source="mail", who="อีเมล")
    return stores_of(db)["24501"]["id"], calls


def test_coordinates_are_written_one_way_to_six_places():
    assert cs.ll_text(14.469933983407005, 100.90807107849494) == "14.469934, 100.908071"
    assert cs.ll_text(14.575894, 100.79227) == "14.575894, 100.792270"
    assert cs.ll_text(None, 100.1) == ""


def test_the_answer_about_cps_picture_is_read_as_a_point_in_thailand():
    assert cs.ll_from_answer("14.575894, 100.792270") == (14.575894, 100.79227)
    assert cs.ll_from_answer("Latitude 14.575894 Longitude 100.792270") == (14.575894, 100.79227)
    assert cs.ll_from_answer("ไม่พบพิกัด") is None and cs.ll_from_answer("51.5, -0.12") is None


def test_a_big_c_branch_has_the_coordinates_of_its_mail_and_a_google_maps_link(db):
    _bigc_mail(db, body=BIGC_BODY, files=[])
    p = cs.place(stores_of(db)["31139"]["id"])
    assert (p["lat"], p["lng"], p["text"], p["from"], p["confirmed"]) == (14.469934, 100.908071, "14.469934, 100.908071", "mail", True)
    assert p["maps_url"] == "https://www.google.com/maps/search/?api=1&query=14.469934,100.908071"
    assert next(s for s in cs.overview()["stores"] if s["code"] == "31139")["has_ll"] is True


def test_cps_picture_is_read_once_and_the_point_waits_for_the_owner(db, monkeypatch):
    sid, calls = _waiting_24501(db, monkeypatch)
    p = cs.place(sid)
    assert (p["lat"], p["lng"], p["from"], p["confirmed"], p["has_map"]) == (14.575894, 100.79227, "cp_map", False, True)
    cs.place(sid)
    assert len(calls) == 1                                                        # read when the map came, never again
    p = cs.set_place(sid, {"confirm": True}, "เจ้าของ")
    assert p["confirmed"] is True and p["lat"] == 14.575894
    assert [e["note"] for e in db.t["chain_store_events"] if e["kind"] == "place"] == ["ยืนยันพิกัดที่อ่านจากรูปแผนที่ของ CP 14.575894, 100.792270"]


def test_a_picture_that_cannot_be_read_is_not_asked_about_again(db, monkeypatch):
    sid, calls = _waiting_24501(db, monkeypatch, read=None)
    assert cs.place(sid)["lat"] is None and cs.place(sid)["lat"] is None and len(calls) == 1
    with pytest.raises(cs.ChainError, match="ยังไม่มีพิกัด"):
        cs.set_place(sid, {"confirm": True}, "เจ้าของ")


def test_a_map_that_came_before_the_reader_existed_is_read_when_the_popup_opens(db, monkeypatch):
    monkeypatch.setattr(cs, "read_map_ll", lambda image: None)
    cs.ingest([map_file(), report_file(pre=[PRE_24501])], source="mail", who="อีเมล")
    s = next(x for x in db.t["chain_stores"] if x["branch_code"] == "24501")
    s["place"] = {k: v for k, v in s["place"].items() if not k.startswith("ll_")}  # as the three stores read before this existed
    monkeypatch.setattr(cs, "read_map_ll", lambda image: (14.575894, 100.79227))
    assert cs.place(s["id"])["lat"] == 14.575894


def test_the_owner_pastes_coordinates_or_a_google_maps_link(db, monkeypatch):
    sid, _ = _waiting_24501(db, monkeypatch, read=None)
    p = cs.set_place(sid, {"point": "https://www.google.com/maps/search/?api=1&query=14.5761,100.7925"}, "เจ้าของ")
    assert (p["lat"], p["lng"], p["from"], p["confirmed"]) == (14.5761, 100.7925, "typed", True)
    assert cs.set_place(sid, {"point": "100.7925 14.5761"}, "เจ้าของ")["lat"] == 14.5761           # longitude first is put right
    with pytest.raises(cs.ChainError, match="พิกัด"):
        cs.set_place(sid, {"point": "ตลาดเสาไห้"}, "เจ้าของ")
    cs.ingest([report_file(day="07-11-2026", pre=[PRE_24501[:2] + ["27/11/2026"] + PRE_24501[3:]])], source="mail", who="อีเมล")
    assert cs.place(sid)["lat"] == 14.5761                                         # a later report does not move the owner's point


def test_the_trucks_that_pass_closest_are_named_by_their_sheets(db, monkeypatch):
    from app import gps_near
    sid, _ = _waiting_24501(db, monkeypatch)
    db.t["sale_routes"][1]["vehicle_id"] = "v11"
    asked = []

    def near(lat, lng, window=30, radius=500, road=True):
        asked.append((lat, lng, window, radius))
        return {"point": {"lat": lat, "lng": lng}, "window": 30, "radius": 500, "since": "2026-11-22", "until": "2026-12-21", "gps_trucks": 20, "road": True,
                "off_road_m": 12, "trucks": [{"vehicle_id": "v99", "truck": "7", "branch": "แก่งคอย", "pass_days": 25, "closest_m": 40},
                                             {"vehicle_id": "v11", "truck": "11", "branch": "สระบุรี", "pass_days": 22, "closest_m": 60}]}
    monkeypatch.setattr(gps_near, "near", near)
    out = cs.near(sid)
    assert asked == [(14.575894, 100.79227, 30, 500)]
    assert [(t["truck"], t["route"] and t["route"]["id"]) for t in out["trucks"]] == [("11", 2), ("7", None)]      # a truck with a sheet first
    assert out["trucks"][0]["route"] == {"id": 2, "truck_no": "11", "name": "เสาไห้", "driver": "นันทวัฒน์"}
    monkeypatch.setattr(cs, "read_map_ll", lambda image: None)
    with pytest.raises(cs.ChainError, match="ยังไม่มีพิกัด"):
        cs.near(stores_of(db)["14661"]["id"])


def test_the_place_is_for_everyone_on_the_page_and_the_trucks_and_the_pin_for_the_owner(web, db, monkeypatch):
    from app import gps_near, users
    sid, _ = _waiting_24501(db, monkeypatch)
    monkeypatch.setattr(gps_near, "near", lambda *a, **k: {"trucks": [], "window": 30, "radius": 500})
    from app import main
    monkeypatch.setattr(main.users, "session_user", lambda t: {"id": 5, "name": "ญิง", "menus": ["sales_sheets"]} if t == "u_ying" else None)
    r = web.get(f"/api/sales-routes/chain-stores/{sid}/place", headers=OWNER)
    assert r.status_code == 200 and r.json()["text"] == "14.575894, 100.792270" and r.json()["owner"] is True
    assert web.get(f"/api/sales-routes/chain-stores/{sid}/near", headers=OWNER).status_code == 200
    assert web.post(f"/api/sales-routes/chain-stores/{sid}/place", json={"confirm": True}, headers=OWNER).json()["confirmed"] is True
    assert web.post(f"/api/sales-routes/chain-stores/{sid}/place", json={"point": "x"}, headers=OWNER).status_code == 422
    for path in (f"/{sid}/place", f"/{sid}/near"):
        assert users.allowed(["sales_sheets"], "/api/sales-routes/chain-stores" + path)
    assert web.get(f"/api/sales-routes/chain-stores/{sid}/near", headers={"x-app-token": "u_ying"}).status_code == 403
    assert web.post(f"/api/sales-routes/chain-stores/{sid}/place", json={"confirm": True}, headers={"x-app-token": "u_ying"}).status_code == 403


def test_a_big_c_branchs_history_says_what_big_c_told_us_in_big_cs_name(db):
    _bigc_mail(db, body="x", files=[{"name": "47187021.pdf", "data": base64.b64encode(bigc_pdf()).decode()}])
    _bigc_mail(db, body=BIGC_BODY, files=[])
    lines = [(x["text"], x["who"]) for x in cs.history(stores_of(db)["31139"]["id"])["lines"] if x["kind"] == "preopen"]
    assert lines == [("Big C แจ้ง: พิกัด 14.469934, 100.908071", "Big C"), ("Big C แจ้ง: ส่งสินค้าครั้งแรก 24/08/2026 · PO 47187021", "Big C")]


def test_the_picture_goes_to_the_reader_as_a_picture_and_its_answer_comes_back_as_a_point(monkeypatch):
    from types import SimpleNamespace
    from app import extraction
    from app.config import settings
    sent = {}

    class Client:
        messages = SimpleNamespace(create=lambda **kw: (sent.update(kw), SimpleNamespace(content=[SimpleNamespace(type="text", text="14.575894, 100.792270")]))[1])

        def with_options(self, **kw):
            return self
    monkeypatch.setattr(extraction, "get_client", lambda: Client())
    object.__setattr__(settings, "anthropic_api_key", "k")
    try:
        assert cs.read_map_ll(b"\x89PNG...") == (14.575894, 100.79227)
        blocks = sent["messages"][0]["content"]
        assert blocks[0]["type"] == "image" and blocks[0]["source"]["media_type"] == "image/png" and blocks[0]["source"]["data"] == base64.b64encode(b"\x89PNG...").decode()
        object.__setattr__(settings, "anthropic_api_key", "")
        with pytest.raises(RuntimeError):
            cs.read_map_ll(b"x")                                                   # "cannot ask" is not "the picture has none"
    finally:
        object.__setattr__(settings, "anthropic_api_key", "")
