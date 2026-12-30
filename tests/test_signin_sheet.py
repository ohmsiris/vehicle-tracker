"""ใบลงชื่อ สระบุรี (app/signin_sheet.py, owner 30 Dec 2026): who is on each file, the days of the pay month, how the people are shared over
the sheets of paper, the Excel itself and its route."""
from datetime import date
from io import BytesIO
from pathlib import Path

import pytest
from openpyxl import load_workbook

from app import signin_sheet as ss

ROOT = Path(__file__).resolve().parent.parent
MONTH = "2027-01"                                     # 26/12/2026 - 25/01/2027


def emp(code, name=None, **kw):
    return {"id": code, "code": code, "full_name": name or f"คน {code}", "nickname": None, "branch": "สระบุรี", "position": "ผลิต",
            "status": "active", "start_date": None, "end_date": None, "pay_group": "company", **kw}


DRV = "พนักงานขับรถสาย"
EMPLOYEES = [emp("SB-FR100"), emp("SB-FR017", "ตุ๊กตา", nickname="Thu Zar Win"), emp("SB-FR006", "ปิยวรรณ", nickname="หญิง"),
             emp("SB-FR007", "จ่ายจาก HQ", pay_group="hq"), emp("SB-FR029", "ออกแล้ว", status="resigned", end_date="2026-12-25"),
             emp("SB-FR030", "ออกกลางงวด", status="resigned", end_date="2027-01-10"), emp("SB-FR031", "ออก ไม่มีวันที่", status="resigned"),
             emp("SB-FR200", "มาเดือนหน้า", start_date="2027-01-26"), emp("SB-KK001", branch="แก่งคอย"),
             emp("SB-PD002", position=DRV), emp("SB-PD001", position=DRV), emp("SB-PD049", position=DRV, status="resigned", end_date="2026-12-12")]


def codes(group, month=MONTH):
    return [p["code"] for p in ss.people(EMPLOYEES, group, month)]


def book(group="front", month=MONTH, rows=None):
    return load_workbook(BytesIO(ss.to_xlsx(group, month, rows or ss.people(EMPLOYEES, group, month))), rich_text=True)


def test_only_the_people_of_the_pay_month_by_number_and_never_on_both_files():
    assert codes("drivers") == ["SB-PD001", "SB-PD002"]
    assert codes("front") == ["SB-FR006", "SB-FR007", "SB-FR017", "SB-FR030", "SB-FR100"]
    assert "SB-FR029" in codes("front", "2026-12") and "SB-PD049" in codes("drivers", "2026-12")     # an earlier month printed again
    assert [p["name"] for p in ss.people(EMPLOYEES, "front", MONTH)][:3] == ["ปิยวรรณ", "จ่ายจาก HQ", "ตุ๊กตา (Thu Zar Win)"]
    with pytest.raises(ss.SheetError):
        ss.people(EMPLOYEES, "kk", MONTH)


@pytest.mark.parametrize("month,first,count", [("2027-01", 6, 31), ("2026-12", 5, 30), ("2027-03", 3, 28), ("2028-03", 4, 29)])
def test_every_day_of_the_pay_month_once(month, first, count):
    days = ss.blocks(month)
    flat = [d for b in days for d in b]
    assert len(days) == 6 and len(days[0]) == first and all(len(b) == 5 for b in days[1:])
    assert len(flat) == count and flat == sorted(set(flat)) and flat[0].day == 26 and flat[-1].day == 25


@pytest.mark.parametrize("n", [1, 24, 25, 26, 39, 53, 54, 70, 120])
def test_the_people_are_shared_evenly_with_empty_lines_at_the_end(n):
    rows = [{"code": f"C{i}", "name": "x"} for i in range(n)]
    got = ss.pages(rows)
    lines = [p for page in got for p in page]
    assert len({len(p) for p in got}) == 1 and len(got[0]) <= ss.MAX_ROWS
    assert lines[:n] == rows and len(lines) - n >= ss.BLANK_LINES and all(p["code"] == "" for p in lines[n:])


def test_the_paper():
    rows = [{"code": f"SB-FR{i:03d}", "name": f"คน {i}"} for i in range(1, 71)]
    wb = book(rows=rows)
    assert wb.sheetnames == ["26-31", "1-5", "6-10", "11-15", "16-20", "21-25"]
    ws = wb["26-31"]
    assert {str(w["A1"].value).split("\n")[0] for w in wb} == {"ใบลงชื่อ รอบ 26 ธ.ค. 69 - 25 ม.ค. 70"}      # the round, on every page
    days = [w.cell(row=1, column=c).value for w in wb for c in range(3, w.max_column + 1, 2)]
    assert days == list(range(26, 32)) + list(range(1, 26))                           # numbers alone, no weekday
    assert "เข้า" in str(ws["C2"].value) and ss.MY_IN in str(ws["C2"].value) and "ออก" in str(ws["D2"].value)
    for ws in wb:
        assert (ws.page_setup.paperSize, ws.page_setup.orientation, ws.page_setup.scale) == ("9", "landscape", 100) or \
               (str(ws.page_setup.paperSize), ws.page_setup.orientation, ws.page_setup.scale) == ("9", "landscape", 100)
        assert ws.print_title_rows in ("1:2", "$1:$2") and ws.sheet_view.tabSelected and not ws.oddFooter.center.text
        assert [b.id for b in ws.row_breaks.brk] == [27, 52]                          # 25 people a sheet
        assert ws["C3"].border.diagonalUp and ws["C3"].border.diagonal.style == "thin" and not ws["B3"].border.diagonalUp
        assert all(c.fill.fill_type is None for row in ws.iter_rows() for c in row)
        wide = sum(d.width * 7 + 5 for d in ws.column_dimensions.values())            # pixels: under A4 landscape less the margins
        high = ws.row_dimensions[1].height + ws.row_dimensions[2].height + 25 * ws.row_dimensions[3].height
        assert wide <= 1055 and high <= 562 and ws.row_dimensions[3].height >= 17


def test_a_name_that_looks_like_a_formula_stays_text_and_an_empty_list_is_refused():
    ws = book("drivers", rows=[{"code": "SB-PD001", "name": "=1+1"}])["1-5"]
    assert ws["B3"].data_type == "s" and ws["C2"].value == "เข้า\nชื่อ / เวลา"         # no Burmese on the drivers' sheet
    with pytest.raises(ss.SheetError):
        ss.to_xlsx("drivers", MONTH, [])


def test_the_file_and_its_route(monkeypatch):
    from app import forms, supabase, users
    asked = {}
    monkeypatch.setattr(supabase, "select_all", lambda table, params: asked.update({table: params}) or list(EMPLOYEES))
    data, name = ss.file("drivers", MONTH)
    assert name == "ใบลงชื่อ สระบุรี (พนักงานขับรถ) 26 ธ.ค. 69 - 25 ม.ค. 70.xlsx" and data[:2] == b"PK"
    assert "daily_rate" not in asked["employees"]["select"] and "id_card" not in asked["employees"]["select"]
    f = next(x for x in forms.FORMS if x["key"] == "signin")
    assert [g["key"] for g in f["groups"]] == list(ss.GROUPS) and [g["label"] for g in f["groups"]] == list(ss.GROUPS.values())
    assert users.allowed(["forms"], f["url"]) and not users.allowed(["stock"], f["url"])
    assert forms.default_month(date(2026, 12, 30)) == MONTH
    main = (ROOT / "app" / "main.py").read_text(encoding="utf-8")
    js = (ROOT / "static" / "forms.js").read_text(encoding="utf-8")
    assert f'@app.get("{f["url"]}")' in main and "fmRenderSignin" in js and "group=${g.key}&month=" in js
