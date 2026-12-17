"""ใบตรวจก่อนรับเงินเบิก (app/advance_check.py, owner 17 Dec 2026): only the drivers who draw that pay month, by truck, หน้าโรง drivers of
สระบุรี last with the truck to write in, ล้างรถ always plus the ticked columns (default น้ำกลั่น + เลขไมล์), a tab a branch."""
from datetime import date
from io import BytesIO

import pytest
from openpyxl import load_workbook

from app import advance_check as ac

TODAY = date(2026, 12, 17)
MONTH = "2026-12"


def emp(i, code, name, position, branch="สระบุรี", nickname=None):
    return {"id": i, "code": code, "full_name": name, "nickname": nickname, "position": position, "branch": branch}


EMPLOYEES = {e["id"]: e for e in [
    emp("a", "SB-PD018", "รวม ขอนบกกลาง", "พนักงานขับรถสาย", nickname="รวม"),
    emp("b", "SB-PD020", "ภาคิไนย อาศัยนา", "พนักงานขับรถสาย", nickname="มอส"),
    emp("c", "SB-PD002", "สำเริง ทองพูล", "พนักงานขับรถสาย", nickname="หม่ำ"),
    emp("d", "SB-PD035", "ปริญญา นนทโพธิ์เดช", "พนักงานขับรถหน้าโรง", nickname="แจ๊ค"),
    emp("e", "SB-PD039", "ประดิษฐ์ วงศ์อนันต์", "พนักงานขับรถหน้าโรง", nickname="โรจน์"),
    emp("f", "SB-PD052", "สาคร พรหมทอง", "พนักงานขับรถหน้าโรง"),
    emp("g", "SB-PD060", "ไม่มีรถ ประจำ", "พนักงานขับรถสาย"),
    emp("k1", "SB-KK073", "ทศพร สุขประเสริฐ", "พนักงานขับรถหน้าโรง", "แก่งคอย", "บอล"),
    emp("k2", "SB-KK001", "สายัณห์ พวนกิ่ง", "พนักงานขับรถหน้าโรง", "แก่งคอย", "สายัณห์"),
    emp("k3", "SB-KK012", "อ้อย", "ผลิต", "แก่งคอย"),
]}
DRIVERS = [{"id": 1, "name": "รวม  ขอนบกกลาง"}, {"id": 2, "name": "ภาคิไนย อาศัยนา"}, {"id": 3, "name": "สำเริง ทองพูล"},
           {"id": 4, "name": "ประดิษฐ์ วงศ์อนันต์"}, {"id": 5, "name": "ทศพร สุขประเสริฐ"}, {"id": 6, "name": "สายัณห์ พวนกิ่ง"}]
VEHICLES = [
    {"vehicle_number": "1", "plate_number": "1ฒถ 8966", "branch": "สระบุรี", "main_driver_id": 1},
    {"vehicle_number": "5", "plate_number": "1ฒถ 2085", "branch": "สระบุรี", "main_driver_id": 2},
    {"vehicle_number": "83-2919", "plate_number": "83-2919", "branch": "สระบุรี", "main_driver_id": 3},
    {"vehicle_number": "16", "plate_number": "1ฒถ 2091", "branch": "สระบุรี", "main_driver_id": 4},
    {"vehicle_number": "9", "plate_number": "81-3196", "branch": "แก่งคอย", "main_driver_id": 5},
    {"vehicle_number": "24", "plate_number": "86-0974", "branch": "แก่งคอย", "main_driver_id": 5},
    {"vehicle_number": "7", "plate_number": "81-3195", "branch": "แก่งคอย", "main_driver_id": 5},
    {"vehicle_number": "1", "plate_number": "85-7588", "branch": "แก่งคอย", "main_driver_id": 6},
    {"vehicle_number": "99", "plate_number": "x", "branch": "แก่งคอย", "main_driver_id": 6, "active": False},
]


def row(i, amount, sheet=1):
    return {"sheet_id": sheet, "employee_id": i, "code": EMPLOYEES[i]["code"], "name": EMPLOYEES[i]["full_name"], "amount": amount}


SRB_ROWS = [row("c", "3000.00"), row("a", "3000.00"), row("b", 1500), row("d", "3000.00"), row("e", 3000), row("f", None), row("g", 3000)]
KK_ROWS = [row(i, 3000, 2) for i in ("k1", "k2", "k3")]


def papers():
    trucks = ac.trucks_by_driver(DRIVERS, VEHICLES)
    return [ac.branch_lines("สระบุรี", "drv", SRB_ROWS, EMPLOYEES, trucks), ac.branch_lines("แก่งคอย", "kk", KK_ROWS, EMPLOYEES, trucks)]


def test_only_who_draws_by_truck_with_the_front_yard_drivers_last():
    srb, kk = papers()
    assert [ac.line_text(x) for x in srb["fixed"]] == ["รถ 1  ·  รวม ขอนบกกลาง", "รถ 5  ·  ภาคิไนย อาศัยนา (มอส)", "รถ 83-2919  ·  สำเริง ทองพูล (หม่ำ)"]
    # หน้าโรง drivers swap trucks (even one with a truck of his own), and a driver with no truck: the number is written in
    assert [ac.line_text(x) for x in srb["floating"]] == ["รถ .......  ·  ปริญญา นนทโพธิ์เดช (แจ๊ค)", "รถ .......  ·  ประดิษฐ์ วงศ์อนันต์ (โรจน์)",
                                                         "รถ .......  ·  ไม่มีรถ ประจำ"]
    assert srb["left_out"] == [{"code": "SB-PD052", "name": "สาคร พรหมทอง"}]                      # no amount: not on the paper
    # แก่งคอย: drivers only (not the workers on the same sheet), their own trucks in number order, retired trucks left out
    assert [ac.line_text(x) for x in kk["fixed"]] == ["รถ 1  ·  สายัณห์ พวนกิ่ง", "รถ 7, 9, 24  ·  ทศพร สุขประเสริฐ (บอล)"]
    assert kk["floating"] == [] and kk["left_out"] == []


def test_the_fields():
    assert ac.fields_of(None) == ["wash", "water", "mileage"]                 # the default: น้ำกลั่น + เลขไมล์
    assert ac.fields_of("licence,water") == ["wash", "water", "licence"]
    assert ac.fields_of("none") == ["wash"] and ac.fields_of("") == ["wash"]
    with pytest.raises(ac.CheckError):
        ac.fields_of("wage")
    assert [c["key"] for c in ac.summary(MONTH, papers(), [])["choices"]] == ["water", "mileage", "licence"]


def test_the_summary_names_who_is_left_out():
    got = ac.summary(MONTH, papers(), ["แก่งคอย"])
    assert got["label"] == "ธันวาคม 2569" and got["missing"] == ["แก่งคอย"]
    assert got["branches"][0] == {"branch": "สระบุรี", "count": 6, "left_out": ["สาคร พรหมทอง"]}
    assert "amount" not in str(got)


def test_the_paper():
    data = ac.to_xlsx(MONTH, papers(), ac.fields_of("water,licence"))
    wb = load_workbook(BytesIO(data))
    assert wb.sheetnames == ["สระบุรี", "แก่งคอย"]
    ws = wb["สระบุรี"]
    assert ws["A1"].value == "ใบตรวจก่อนรับเงินเบิก · สาขาสระบุรี · ธันวาคม 2569"
    assert [c.value for c in ws[2]] == ["รถ · ชื่อ", "ล้างรถ", "น้ำกลั่น", "ใบขับขี่"]
    assert ws["A3"].value == "รถ 1  ·  รวม ขอนบกกลาง" and ws["A6"].value == ac.FLOAT_HEAD and ws["A7"].value.startswith("รถ .......")
    assert ws.max_row == 9 and ws.print_title_rows == "$1:$2"
    assert str(ws.page_setup.paperSize) == ws.PAPERSIZE_A4 and ws.page_setup.orientation == "portrait"
    assert all(c.font.name == "Sarabun" for r in ws.iter_rows() for c in r if c.value)
    assert all(c.fill.fill_type in (None, "none") for r in ws.iter_rows() for c in r)       # white: no grey
    assert sum(ws.column_dimensions[x].width for x in "ABCD") == pytest.approx(ac.PAGE_W, abs=0.3)
    kk = wb["แก่งคอย"]
    assert kk.max_row == 4 and ac.FLOAT_HEAD not in [c.value for c in kk["A"]]


def test_a_branch_with_nobody_drawing_has_no_tab_and_none_at_all_is_refused():
    srb, kk = papers()
    empty = {**kk, "fixed": [], "floating": []}
    assert load_workbook(BytesIO(ac.to_xlsx(MONTH, [srb, empty], ["wash"]))).sheetnames == ["สระบุรี"]
    with pytest.raises(ac.CheckError):
        ac.to_xlsx(MONTH, [{**srb, "fixed": [], "floating": []}, empty], ["wash"])


def test_the_month():
    assert ac.check_month("", TODAY) == MONTH and ac.check_month("2027-01", TODAY) == "2027-01"
    for bad in ("2026-11", "2027-02", "12/2026"):
        with pytest.raises(ac.CheckError):
            ac.check_month(bad, TODAY)
    assert ac.months(TODAY) == [{"month": "2026-12", "label": "ธันวาคม 2569"}]


def test_load_reads_each_branch_from_its_own_sheet(monkeypatch):
    from app import supabase
    sheets = [{"id": 1, "branch": "สระบุรี", "form": "drv"}, {"id": 3, "branch": "สระบุรี", "form": "fac"}, {"id": 2, "branch": "แก่งคอย", "form": "kk"}]
    asked = {}

    def select(table, params=None):
        assert table == "advance_sheets" and params["month"] == f"eq.{MONTH}"
        return sheets

    def select_all(table, params, page=1000):
        asked[table] = params
        return {"advance_rows": SRB_ROWS + KK_ROWS + [{"sheet_id": 3, "employee_id": "x", "amount": 3000}],
                "employees": list(EMPLOYEES.values()), "drivers": DRIVERS, "vehicles": VEHICLES}[table]

    monkeypatch.setattr(supabase, "select", select)
    monkeypatch.setattr(supabase, "select_all", select_all)
    got, missing = ac.load(MONTH)
    assert missing == [] and asked["advance_rows"]["sheet_id"] == "in.(1,2)"
    assert [len(p["fixed"]) + len(p["floating"]) for p in got] == [6, 2]
    # no sheet made yet for แก่งคอย: named, and nothing of it printed
    sheets[:] = sheets[:2]
    got, missing = ac.load(MONTH)
    assert missing == ["แก่งคอย"] and got[1]["fixed"] == [] and asked["advance_rows"]["sheet_id"] == "in.(1)"


def test_the_routes_and_the_page():
    from pathlib import Path
    root = Path(__file__).resolve().parent.parent
    main = (root / "app" / "main.py").read_text(encoding="utf-8")
    assert '@app.get("/api/advances/check-sheet")' in main and '@app.get("/api/advances/check-sheet.xlsx")' in main
    assert main.index('"/api/advances/check-sheet.xlsx"') < main.index('"/api/advances/{sheet_id}/form.xlsx"')
    js = (root / "static" / "forms.js").read_text(encoding="utf-8")
    assert "/api/advances/check-sheet" in js and "fmRenderCheck" in js
