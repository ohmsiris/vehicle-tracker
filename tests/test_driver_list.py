"""รายชื่อคนขับและรถ (app/driver_list.py, owner 22 Dec 2026): the sheets taped at the หน้าโรง window, filled from ทะเบียนรถ and รายชื่อพนักงาน
-- the หน้าโรง drivers with their phones (สแปร์ marked), รถสายสระบุรี, รถหน้าโรงสระบุรี with the parked trucks last, and แก่งคอย on one sheet."""
from datetime import date
from io import BytesIO
from pathlib import Path

import pytest
from openpyxl import load_workbook

from app import driver_list as dl

ROOT = Path(__file__).resolve().parent.parent
TODAY = date(2026, 12, 22)


def emp(code, name, position, nickname=None, phone=None, branch="สระบุรี", **kw):
    return {"id": f"e-{code}", "code": code, "full_name": name, "nickname": nickname, "position": position, "branch": branch, "phone": phone,
            "status": "active", "driver_id": f"d-{code}" if position.startswith("พนักงานขับรถ") or kw.get("drives") else None, **kw}


EMPLOYEES = [
    emp("SB-PD052", "สาคร พรหมทอง", "พนักงานขับรถหน้าโรง", "สาคร", "0827173358", spare=True),
    emp("SB-PD035", "ปริญญา นนทโพธิ์เดช", "พนักงานขับรถหน้าโรง", "แจ๊ค", "0610274976", spare=True),
    emp("SB-PD039", "ประดิษฐ์ วงศ์อนันต์", "พนักงานขับรถหน้าโรง", "โรจน์", "0927908022"),
    emp("SB-PD034", "แผน อักษรกิ่ง", "พนักงานขับรถหน้าโรง", "แผน", "0807968559"),
    emp("SB-PD051", "ชัชวาลย์ อักษรกิ่ง", "พนักงานขับรถหน้าโรง"),
    emp("SB-PD049", "สุทธิสาร หอยสังข์", "พนักงานขับรถหน้าโรง", "เต๋า", status="resigned"),
    emp("SB-FR013", "อรพรรณ สิทธิศร", "อีเวนต์", phone="0902820787"),
    emp("SB-PD018", "รวม ขอนบกกลาง", "พนักงานขับรถสาย", "รวม", "0959354443"),
    emp("SB-PD002", "สำเริง ทองพูล", "พนักงานขับรถสาย", "หม่ำ", "0947066452"),
    emp("SB-FR005", "อัฐพล เปรมชื่น", "ช่าง", "เอ๋", drives=True),
    emp("SB-FR040", "ช่างใหญ่ ใจดี", "ช่าง", spare=True),                                   # a mark left on a non-driver says nothing
    emp("SB-KK004", "หนึ่ง ชื่นชม", "พนักงานขับรถสาย", "หนึ่ง", "0926182995", "แก่งคอย"),
    emp("SB-KK073", "ทศพร สุขประเสริฐ", "พนักงานขับรถหน้าโรง", "บอล", "0657347844", "แก่งคอย"),
    emp("SB-KK003", "สมชาย เพชรจันทร์", "พนักงานขับรถหน้าโรง", "หมี", "0952309704", "แก่งคอย"),
]
DRIVERS = [{"id": e["driver_id"], "name": e["full_name"], "nickname": e["nickname"], "phone": e["phone"]} for e in EMPLOYEES if e["driver_id"]]


def truck(number, plate, usage, kind, driver=None, branch="สระบุรี", province="สระบุรี", **kw):
    return {"id": f"v-{branch}-{plate}", "vehicle_number": number, "plate_number": plate, "plate_province": province, "branch": branch, "usage": usage,
            "vehicle_class": kind, "nickname": None, "main_driver_id": f"d-{driver}" if driver else None, "active": True, **kw}


VEHICLES = [
    truck("83-2919", "83-2919", "รถสาย", "รถใหญ่", "SB-PD002", province="นนทบุรี"),
    truck("10", "1ฒบ 6252", "รถสาย", "รถเล็ก", province="กรุงเทพมหานคร"),                   # a รถสาย with no main driver yet: listed, name empty
    truck("1", "1ฒถ 8966", "รถสาย", "รถเล็ก", "SB-PD018", province="กรุงเทพมหานคร"),
    truck("54", "บพ 1025", "รถสาย", "รถเล็ก", "SB-FR005", province="นนทบุรี"),              # the mechanic's: on neither sheet
    truck("บฉ 6161", "บฉ 6161", "รถหน้าโรง", "รถเล็ก", province="ยโสธร", nickname="หัวขาว"),
    truck("41", "บต 4622", "รถหน้าโรง", "รถใหญ่", province="นนทบุรี", nickname="สต๊อคน้ำแข็ง"),
    truck("16", "1ฒถ 2091", "รถหน้าโรง", "รถเล็ก", "SB-PD039", province="กรุงเทพมหานคร"),
    truck("9", "1ฒถ 8975", "รถหน้าโรง", "รถเล็ก", province="กรุงเทพมหานคร"),
    truck("84-1048", "84-1048", "รถหน้าโรง", "รถใหญ่", nickname="จอดใส่กระสอบ", active=False),
    truck("วารีเทพ", "84-7544", "รถหน้าโรง", "รถใหญ่", nickname="จอดสต๊อคน้ำแข็ง", active=False),
    truck("33", "84-0000", "รถหน้าโรง", "รถใหญ่", active=False),                            # retired, no nickname: gone
    truck("6", "82-6356", "รถสาย", "รถใหญ่", "SB-KK004", "แก่งคอย", "ปราจีนบุรี"),
    truck("2", "86-3139", "รถหน้าโรง", "รถใหญ่", "SB-KK003", "แก่งคอย"),
    truck("2", "1ฒถ 2087", "รถหน้าโรง", "รถเล็ก", None, "แก่งคอย", "กรุงเทพมหานคร"),
    truck("24", "86-0974", "รถหน้าโรง", "รถใหญ่", "SB-KK073", "แก่งคอย"),
    truck("42", "บฉ 6159", None, "รถเล็ก", None, "แก่งคอย", "ยโสธร"),                       # the mechanics' truck: not called หน้าโรง
    truck("12", "1ฒบ 6257", "รถหน้าโรง", "รถเล็ก", None, "แก่งคอย", ""),
]


# --------------------------------------------------------------------------------------------- the small rules
def test_a_phone_number_is_printed_in_threes_and_the_day_in_the_buddhist_year():
    assert dl.phone_text("0959354443") == "095-935-4443" and dl.phone_text(" 095 935 4443 ") == "095-935-4443"
    assert dl.phone_text("036220675") == "036-220-675" and dl.phone_text("081-2345") == "081-2345" and dl.phone_text(None) == ""
    assert dl.day_text(TODAY) == "22 ธ.ค. 2569" and dl.day_text(date(2027, 11, 3)) == "3 พ.ย. 2570"
    assert dl.file_name(TODAY) == "รายชื่อคนขับและรถ 22-12-2569.xlsx"
    assert sorted(["10", "9", "วารีเทพ", "83-2919", "1"], key=dl.truck_key) == ["1", "9", "10", "83-2919", "วารีเทพ"]


# --------------------------------------------------------------------------------------------- the people
def test_the_people_sheet_is_the_front_yard_drivers_then_the_spares_then_events_by_employee_number():
    got = dl.people_rows(EMPLOYEES)
    assert [(p["name"], p["position"]) for p in got] == [
        ("แผน อักษรกิ่ง", "พนักงานขับรถหน้าโรง"), ("ประดิษฐ์ วงศ์อนันต์", "พนักงานขับรถหน้าโรง"), ("ชัชวาลย์ อักษรกิ่ง", "พนักงานขับรถหน้าโรง"),
        ("ปริญญา นนทโพธิ์เดช", "สแปร์"), ("สาคร พรหมทอง", "สแปร์"), ("อรพรรณ สิทธิศร", "อีเวนต์")]
    assert got[0] == {"name": "แผน อักษรกิ่ง", "nickname": "แผน", "position": "พนักงานขับรถหน้าโรง", "phone": "080-796-8559"}
    assert got[2]["phone"] == "" and got[2]["nickname"] == ""                                # no number in IceBox: an empty box, never a guess
    names = " ".join(p["name"] for p in got)                                                 # not the resigned, the รถสาย drivers, the mechanics, แก่งคอย
    assert not any(x in names for x in ("สุทธิสาร", "รวม", "อัฐพล", "ช่างใหญ่", "ทศพร"))
    # a รถสาย driver marked สแปร์ has no truck row to be found by: he is on the people sheet
    assert dl.people_rows([emp("SB-PD060", "สำรอง สายหนึ่ง", "พนักงานขับรถสาย", spare=True)])[0]["position"] == "สแปร์"


# --------------------------------------------------------------------------------------------- the trucks
def test_route_trucks_by_number_with_their_driver_and_not_the_mechanics_truck():
    route, front = dl.truck_rows(VEHICLES, DRIVERS, EMPLOYEES)
    assert [t["truck"] for t in route] == ["1", "10", "83-2919"]                              # 54 (led by a ช่าง) is on neither sheet
    assert route[0] == {"truck": "1", "plate": "1ฒถ 8966", "province": "กรุงเทพมหานคร", "kind": "รถเล็ก", "name": "รวม ขอนบกกลาง", "nickname": "รวม",
                        "phone": "095-935-4443", "remark": ""}
    assert (route[1]["name"], route[1]["nickname"], route[1]["phone"]) == ("", "", "")       # nobody yet: empty
    assert "54" not in [t["truck"] for t in front]


def test_front_yard_trucks_have_no_name_unless_led_and_the_trucks_nickname_is_the_remark_with_the_parked_ones_last():
    _route, front = dl.truck_rows(VEHICLES, DRIVERS, EMPLOYEES)
    assert [(t["truck"], t["name"], t["remark"]) for t in front] == [                          # no "หน้าโรง" written in (owner 25 Dec 2026)
        ("9", "", ""), ("16", "ประดิษฐ์ วงศ์อนันต์", ""), ("41", "", "สต๊อคน้ำแข็ง"), ("บฉ 6161", "", "หัวขาว"),
        ("84-1048", "", "จอดใส่กระสอบ"), ("วารีเทพ", "", "จอดสต๊อคน้ำแข็ง")]                              # parked last; the retired #33 is gone
    assert "โรจน์" not in [t["remark"] for t in front]                                         # a remark is the truck's, never the driver's nickname
    assert front[-1]["plate"] == "84-7544" and front[-1]["parked"] is True and "parked" not in front[0]


def test_kaeng_khoi_is_one_sheet_by_number_with_size_and_phone():
    kk = dl.one_sheet(*dl.truck_rows(VEHICLES, DRIVERS, EMPLOYEES, "แก่งคอย"))
    assert [(t["truck"], t["kind"], t["name"], t["phone"]) for t in kk] == [
        ("2", "รถเล็ก", "", ""), ("2", "รถใหญ่", "สมชาย เพชรจันทร์", "095-230-9704"), ("6", "รถใหญ่", "หนึ่ง ชื่นชม", "092-618-2995"),
        ("12", "รถเล็ก", "", ""), ("24", "รถใหญ่", "ทศพร สุขประเสริฐ", "065-734-7844"), ("42", "รถเล็ก", "", "")]
    assert not any(t["plate"] == "1ฒถ 8966" for t in kk)                                      # สระบุรี's #1 is not แก่งคอย's


# --------------------------------------------------------------------------------------------- the paper
def _book():
    route, front = dl.truck_rows(VEHICLES, DRIVERS, EMPLOYEES)
    kk = dl.one_sheet(*dl.truck_rows(VEHICLES, DRIVERS, EMPLOYEES, "แก่งคอย"))
    return load_workbook(BytesIO(dl.to_xlsx(TODAY, dl.people_rows(EMPLOYEES), route, front, kk)))


def test_the_paper_has_a_tab_a_sheet_in_his_columns():
    wb = _book()
    assert wb.sheetnames == ["หน้าโรง", "รถสายสระบุรี", "รถหน้าโรงสระบุรี", "รถแก่งคอย"]
    heads = {ws.title: [c.value for c in ws[2]] for ws in wb}
    assert heads["หน้าโรง"] == ["ลำดับ", "ชื่อ - นามสกุล", "ชื่อเล่น", "ตำแหน่ง", "เบอร์โทรศัพท์"]
    assert heads["รถสายสระบุรี"] == ["ชื่อจริง พขร", "ชื่อเล่น", "รถเบอร์", "เบอร์โทร", "ทะเบียนรถ", "จังหวัด"]
    assert heads["รถหน้าโรงสระบุรี"] == ["ชื่อจริง พขร", "รถเบอร์", "ประเภทรถ", "ทะเบียนรถ", "จังหวัด", "หมายเหตุ"]
    assert heads["รถแก่งคอย"] == ["ชื่อจริง พขร", "ชื่อเล่น", "รถเบอร์", "ประเภทรถ", "เบอร์โทร", "ทะเบียนรถ", "จังหวัด"]
    assert wb["หน้าโรง"]["A1"].value == "พนักงานขับรถหน้าโรง สระบุรี  ·  22 ธ.ค. 2569" and wb["รถแก่งคอย"]["A1"].value == "รถแก่งคอย  ·  22 ธ.ค. 2569"
    ws = wb["หน้าโรง"]
    assert [c.value for c in ws[3]] == [1, "แผน อักษรกิ่ง", "แผน", "พนักงานขับรถหน้าโรง", "080-796-8559"]
    assert [c.value for c in ws[6]] == [4, "ปริญญา นนทโพธิ์เดช", "แจ๊ค", "สแปร์", "061-027-4976"]
    assert ws.max_row == 2 + 6 + dl.BLANK_LINES and ws.cell(ws.max_row, 1).value is None and ws.cell(ws.max_row, 1).border.left.style == "thin"
    assert [c.value for c in wb["รถสายสระบุรี"][3]] == ["รวม ขอนบกกลาง", "รวม", "1", "095-935-4443", "1ฒถ 8966", "กรุงเทพมหานคร"]
    front = wb["รถหน้าโรงสระบุรี"]
    assert [c.value for c in front[3]] == [None, "9", "รถเล็ก", "1ฒถ 8975", "กรุงเทพมหานคร", None]
    assert [c.value for c in front[4]] == [None, "16", "รถเล็ก", "1ฒถ 2091", "กรุงเทพมหานคร", None]       # shared trucks: no name, even รถ 16's
    assert not any(row[0].value for row in front.iter_rows(min_row=3)) and front["A2"].value == "ชื่อจริง พขร"
    assert [c.value for c in front[5]] == [None, "41", "รถใหญ่", "บต 4622", "นนทบุรี", "สต๊อคน้ำแข็ง"]
    assert "หน้าโรง" not in [c.value for row in front.iter_rows(min_row=3) for c in row]
    # every cell sits in the middle of its row; on the people sheet the nickname and the position start at the left like the name
    assert all(c.alignment.vertical == "center" for s in wb for row in s.iter_rows() for c in row if type(c).__name__ != "MergedCell")
    assert [ws.cell(3, i).alignment.horizontal for i in range(1, 6)] == ["center", "left", "left", "left", "center"]
    assert wb["รถสายสระบุรี"]["C3"].data_type == "s"                                           # a truck number is text ("83-2919" is not a sum)


def test_the_paper_follows_the_print_rules():
    for ws in _book():
        assert str(ws.page_setup.paperSize) == str(ws.PAPERSIZE_A4) and ws.page_setup.orientation == "portrait"
        assert ws.sheet_properties.pageSetUpPr.fitToPage and ws.page_setup.fitToWidth == 1 and ws.page_setup.fitToHeight == 1
        assert ws.print_title_rows == "$1:$2" and ws.page_margins.left <= 0.25 and ws.page_margins.top <= 0.3
        assert not ws.oddFooter.center.text and not ws.oddHeader.center.text                  # no page numbers
        for row in ws.iter_rows():
            for c in row:
                if type(c).__name__ == "MergedCell":                                        # the rest of the merged title
                    continue
                assert c.font.name == "Sarabun" and c.fill.fill_type is None, (ws.title, c.coordinate)   # Sarabun, white (no grey heads)
    text = " ".join(str(c.value or "") for ws in _book() for row in ws.iter_rows() for c in row)
    assert "SB-PD" not in text and "บาท" not in text                                          # names and numbers to ring: no code, no pay


def test_a_name_typed_as_a_formula_is_text_and_nothing_at_all_is_refused():
    people = [{"name": "=1+1", "nickname": "", "position": "พนักงานขับรถหน้าโรง", "phone": ""}]
    ws = load_workbook(BytesIO(dl.to_xlsx(TODAY, people, [], [])))["หน้าโรง"]
    assert ws["B3"].value == "=1+1" and ws["B3"].data_type == "s"
    assert load_workbook(BytesIO(dl.to_xlsx(TODAY, people, [], []))).sheetnames == ["หน้าโรง", "รถสายสระบุรี", "รถหน้าโรงสระบุรี"]   # no แก่งคอย trucks: no tab
    with pytest.raises(dl.ListError, match="ยังไม่มี"):
        dl.to_xlsx(TODAY, [], [], [], [])


# --------------------------------------------------------------------------------------------- with the database, the route and the page
def test_load_reads_the_staff_list_and_the_truck_register(monkeypatch):
    from app import supabase
    tables = {"employees": EMPLOYEES, "drivers": DRIVERS, "vehicles": VEHICLES}
    asked = {}

    def select_all(table, params):
        asked[table] = params
        return list(tables[table])

    monkeypatch.setattr(supabase, "select_all", select_all)
    people, route, front, kk = dl.load()
    assert len(people) == 6 and [t["truck"] for t in route] == ["1", "10", "83-2919"] and len(front) == 6 and len(kk) == 6
    assert "daily_rate" not in asked["employees"]["select"] and "id_card" not in asked["employees"]["select"]
    data, name = dl.file(TODAY)
    assert name == "รายชื่อคนขับและรถ 22-12-2569.xlsx" and load_workbook(BytesIO(data)).sheetnames[-1] == "รถแก่งคอย"


def test_the_route_and_the_forms_page():
    from app import forms, users
    main = (ROOT / "app" / "main.py").read_text(encoding="utf-8")
    assert '@app.get("/api/forms/driver-list.xlsx")' in main and "driver_list.file(mgr.today_th())" in main
    f = next(x for x in forms.FORMS if x["key"] == "driver_list")
    assert (f["kind"], f["menu"], f["url"]) == ("xlsx", "forms", "/api/forms/driver-list.xlsx")
    assert users.allowed(["forms"], f["url"]) and not users.allowed(["stock"], f["url"])     # whoever has the แบบฟอร์ม page
    got = {x["key"]: x for x in forms.catalogue(["forms"], TODAY)["forms"]}
    assert got["driver_list"]["can"] is True and got["route_sheet"]["can"] is False
    assert [x["key"] for x in forms.FORMS].index("driver_list") < [x["key"] for x in forms.FORMS].index("route_sheet")   # first of the plain downloads
