from datetime import date, datetime, timezone

import pytest

from app import licences as lc

TODAY = date(2026, 11, 12)


def test_status_by_warning_time_and_waiting_for_the_new_paper():
    assert lc.status({"kind": "driving", "expires_on": "2026-11-15"}, TODAY) == {"state": "soon", "days": 3, "warn": 60}
    assert lc.status({"kind": "driving", "expires_on": "2027-05-14"}, TODAY)["state"] == "ok"
    assert lc.status({"kind": "certificate", "expires_on": "2026-10-21"}, TODAY)["state"] == "expired"
    assert lc.status({"kind": "hazard", "expires_on": "2026-12-18", "submitted_on": "2026-11-12"}, TODAY)["state"] == "submitted"
    assert lc.status({"kind": "hazard", "expires_on": "2026-12-18", "warn_days": 10}, TODAY)["state"] == "ok"
    assert lc.status({"kind": "pp20"}, TODAY)["state"] == "never"                 # ภพ.20 does not expire
    assert lc.status({"kind": "sign_tax"}, TODAY)["state"] == "nodate"            # should have a due date, has none


def test_a_certificate_goes_by_its_age_green_to_three_months_yellow_to_six_then_red():
    # owner, 25 Dec 2026: "3 months is green, 3-6 months is yellow, post 6 is red"
    doc = {"kind": "certificate", "issued_on": "2026-11-13", "expires_on": "2027-05-13"}
    assert lc.status(doc, date(2026, 12, 25)) == {"state": "ok", "days": 139, "warn": 89}
    assert lc.status(doc, date(2027, 2, 12))["state"] == "ok"                      # the last green day
    assert lc.status(doc, date(2027, 2, 13))["state"] == "soon"                    # 3 months old: yellow
    assert lc.status(doc, date(2027, 5, 13))["state"] == "soon"
    assert lc.status(doc, date(2027, 5, 14)) == {"state": "expired", "days": -1, "warn": 89}   # past 6 months: red
    assert lc.yellow_on(doc) == date(2027, 2, 13) and lc.yellow_on({"kind": "o2", "issued_on": "2026-11-10"}) is None
    # no date of issue on the row: the kind's warning days; a warning typed on the row wins
    assert lc.status({"kind": "certificate", "expires_on": "2027-05-13"}, date(2027, 2, 10))["state"] == "ok"
    assert lc.status({"kind": "certificate", "expires_on": "2027-05-13"}, date(2027, 2, 12))["state"] == "soon"
    assert lc.status({**doc, "warn_days": 14}, date(2027, 4, 1))["state"] == "ok"
    v = lc.view([{"id": 1, "title": "หนังสือรับรองบริษัท", **doc}], [], {}, date(2026, 12, 25))
    assert v["grid"][0]["cells"][0]["docs"][0]["yellow_on"] == "2027-02-13"
    # the calendar reminds on the day it turns yellow
    cal = lc.ics([{"id": 1, "title": "หนังสือรับรองบริษัท", **doc}], {}, datetime(2026, 12, 25, tzinfo=timezone.utc))
    assert "DTSTART;VALUE=DATE:20270513" in cal and "DTSTART;VALUE=DATE:20270213" in cal


def test_suggested_dates_after_a_new_copy():
    # a หนังสือรับรอง turns red 6 months from its date (owner, 25 Dec 2026; it was 3 months from 12 Nov 2026)
    assert lc.suggest("certificate", {"issued_on": "2026-07-21"}, {})["expires_on"] == "2027-01-21"
    # what the paper says wins
    assert lc.suggest("o2", {"issued_on": "2026-12-20", "expires_on": "2029-12-31", "doc_no": " 19-2-00758 "}, {}) == \
        {"issued_on": "2026-12-20", "expires_on": "2029-12-31", "doc_no": "19-2-00758"}
    # a yearly tax receipt moves the due date on a year
    assert lc.suggest("land_tax", {"issued_on": "2027-05-20"}, {"expires_on": "2027-06-01"})["expires_on"] == "2028-06-01"
    assert lc.suggest("driving", {}, {"expires_on": "2026-11-15"})["expires_on"] is None
    assert lc.add_months(date(2026, 11, 30), 3) == date(2027, 2, 28)


def test_clean_refuses_bad_input():
    with pytest.raises(lc.LicenceError):
        lc.clean({"kind": "nope"}, new=True)
    with pytest.raises(lc.LicenceError):
        lc.clean({"kind": "pp20", "expires_on": "31/12/2026"}, new=True)
    v = lc.clean({"kind": "pp20", "place": " สาขา 1 ", "warn_days": "45"}, new=True)          # an old name maps to its address
    assert v["title"] == "ภพ.20" and v["place"] == "72" and v["warn_days"] == 45 and v["company"] == lc.COMPANY
    assert lc.clean({"kind": "o2", "place": "150"}, new=True)["place"] == "150"
    assert lc.clean({"kind": "other", "place": "company"}, new=True)["place"] is None             # ทั้งบริษัท
    assert lc.clean({"kind": "hazard", "place": "150", "not_needed": True}, new=True)["not_needed"] is True
    with pytest.raises(lc.LicenceError):
        lc.clean({"kind": "o2", "place": "สาขา 9"}, new=True)


def test_the_page_lists_what_to_do_first_then_the_grid_and_the_drivers():
    docs = [{"id": 1, "kind": "driving", "title": "ใบขับขี่", "employee_id": "e1", "expires_on": "2026-11-15"},
            {"id": 2, "kind": "driving", "title": "ใบขับขี่", "employee_id": "e2", "expires_on": "2027-05-14"},
            {"id": 3, "kind": "pp20", "title": "ภพ.20", "place": "สาขา 2"},
            {"id": 4, "kind": "o2", "title": "อ.2 ใบอนุญาตผลิตอาหาร", "place": "สาขา 2", "expires_on": "2026-12-31"}]
    files = [{"id": 10, "doc_id": 3, "current": False, "uploaded_at": "2025-01-01"}, {"id": 11, "doc_id": 3, "current": True, "uploaded_at": "2026-11-12"}]
    people = {"e1": {"name": "ศราวุธ โสภา", "nickname": "อ๊อฟ", "truck": "10"}, "e2": {"name": "รวม ขอนบกกลาง", "nickname": "รวม", "truck": "1"}}
    v = lc.view(docs, files, people, TODAY)
    assert [r["id"] for r in v["act"]] == [1, 4]                                   # soonest first
    (driving,) = v["sections"]
    assert [r["id"] for r in driving["rows"]] == [2] and driving["rows"][0]["person"] == "รวม ขอนบกกลาง"
    pp20 = next(g for g in v["grid"] if g["kind"] == "pp20")
    cells = {c["col"]: c for c in pp20["cells"]}
    assert cells["company"]["state"] == "na" and cells["72/9"]["state"] == "missing" and cells["72"]["state"] == "missing"
    row3 = cells["150"]["docs"][0]
    assert row3["file"]["id"] == 11 and [f["id"] for f in row3["old_files"]] == [10] and row3["place"] == "150"
    assert row3["place_label"] == "150 สาขา 00002 (แก่งคอย)"
    # every kind's empty must-have cell counts: หนังสือรับรอง 1, ภพ.20 2, รง.4 2, อันตราย 2, อ.2 1, ผู้ควบคุม 2, GMP 1, ภาษี 2 + 2
    assert v["tiles"] == {"expired": 0, "soon": 2, "missing": 15, "nofile": 3, "ok": 2}


def test_the_grid_by_address():
    rows = [{"id": 1, "kind": "certificate", "title": "หนังสือรับรองบริษัท", "place": "72/9", "not_needed": False},
            {"id": 2, "kind": "hazard", "title": "ใบอนุญาตกิจการที่เป็นอันตรายต่อสุขภาพ", "place": "150", "not_needed": True},
            {"id": 3, "kind": "land_tax", "title": "ภาษีที่ดิน", "place": None, "not_needed": False},
            {"id": 4, "kind": "gmp", "title": "GMP", "place": "72/9", "not_needed": False},
            {"id": 5, "kind": "other", "title": "ประกันอัคคีภัย", "place": None, "not_needed": False}]
    g = lc.grid_of(rows)
    by = {r["key"]: {c["col"]: c["state"] for c in r["cells"]} for r in g["rows"]}
    assert by["certificate"] == {"company": "docs", "72/9": "na", "72": "na", "150": "na"}   # a whole-company paper sits in ทั้งบริษัท
    assert by["hazard"] == {"company": "na", "72/9": "missing", "72": "open", "150": "docs"}  # ไม่ต้องมี fills its cell
    assert by["gmp"] == {"company": "na", "72/9": "docs", "72": "open", "150": "missing"}     # can be added where it is not a must
    assert by["other-5"] == {"company": "docs", "72/9": "open", "72": "open", "150": "open"}
    assert [r["id"] for r in g["unplaced"]] == [3] and by["land_tax"]["72/9"] == "missing"


def test_the_drivers_by_how_soon_and_by_site():
    docs = [{"id": i, "kind": "driving", "title": "ใบขับขี่", "employee_id": f"e{i}", "expires_on": e} for i, e in
            enumerate(["2026-11-01", "2026-12-20", "2027-02-01", "2028-01-01", None, "2029-01-01"])]
    people = {"e0": {"name": "ก", "nickname": "อ๊อฟ", "site": "สระบุรี"}, "e1": {"name": "ข", "nickname": "วินัย", "site": "สระบุรี"},
              "e2": {"name": "ค", "nickname": "มอส", "site": "แก่งคอย"}, "e3": {"name": "ง", "nickname": "อ๊อฟ", "site": "สระบุรี"},
              "e4": {"name": "จ", "nickname": "ดี้", "site": ""}, "e5": {"name": "ฉ", "nickname": "แมน", "site": "สระบุรี"}}
    dv = lc.view(docs, [], people, TODAY)["drivers"]
    got = {b["key"]: {c: [r["id"] for r in rs] for c, rs in b["cols"].items() if rs} for b in dv["bands"]}
    assert got == {"expired": {"สระบุรี": [0]}, "soon": {"สระบุรี": [1]}, "half": {"แก่งคอย": [2]}, "ok": {"สระบุรี": [3, 5]},
                   "nodate": {"company": [4]}}                       # no branch on record: the ทั้งบริษัท column
    assert dv["count"] == 6 and dv["sites"] == ["สระบุรี", "แก่งคอย"]
    ok = next(b for b in dv["bands"] if b["key"] == "ok")["cols"]["สระบุรี"]
    assert ok[0]["same_nick"] is True and ok[1]["same_nick"] is False    # two อ๊อฟ: the truck tells them apart


def test_the_address_on_the_paper():
    assert lc.match_place("สถานที่ผลิต บริษัท สระบุรีวารีเทพ จำกัด เลขที่ 150 หมู่ที่ 8 ตำบลบ้านป่า อำเภอแก่งคอย จังหวัดสระบุรี 18110") == "150"
    assert lc.match_place("เลขที่ 72/9 หมู่ที่ 8 ตำบล/แขวง ตลิ่งชัน อำเภอ/เขต เมืองสระบุรี จังหวัด สระบุรี รหัสไปรษณีย์ 18000") == "72/9"
    assert lc.match_place("สาขาที่ 00001 เลขที่ 72 หมู่ที่ 8 ตำบลตลิ่งชัน อำเภอเมืองสระบุรี 18000") == "72"
    assert lc.match_place("เลขที่ 72 / 9 ม.8") == "72/9" and lc.match_place(None) is None and lc.match_place("ไม่มีที่อยู่ 1720") is None
    ck = lc.place_check({"kind": "o2", "place": "72/9"}, {"place": "เลขที่ 150 หมู่ที่ 8 ตำบลบ้านป่า"})
    assert ck["ok"] is False and ck["file"] == "150" and ck["row_label"] == "72/9 สำนักงานใหญ่ (สระบุรี)"
    assert lc.place_check({"kind": "o2", "place": "สำนักงานใหญ่"}, {"place": "เลขที่ 72/9 หมู่ที่ 8"})["ok"] is True
    assert lc.place_check({"kind": "driving"}, {"place": "150"}) is None
    assert lc.place_check({"kind": "certificate", "place": "72/9"}, {"place": "150"}) is None
    assert lc.place_check({"kind": "o2", "place": "150"}, {}) is None


def test_the_calendar_feed():
    docs = [{"id": 4, "kind": "o2", "title": "อ.2 ใบอนุญาตผลิตอาหาร", "place": "150", "expires_on": "2026-12-31", "doc_no": "19-2-00658"},
            {"id": 5, "kind": "land_tax", "title": "ภาษีที่ดินและสิ่งปลูกสร้าง", "expires_on": "2027-06-01"},
            {"id": 3, "kind": "pp20", "title": "ภพ.20"}]
    out = lc.ics(docs, {}, datetime(2026, 11, 12, 3, 0, tzinfo=timezone.utc))
    assert out.startswith("BEGIN:VCALENDAR\r\n") and out.endswith("END:VCALENDAR\r\n")
    assert "DTSTART;VALUE=DATE:20261231" in out and "DTSTART;VALUE=DATE:20261101" in out          # the reminder 60 days before
    assert "ครบกำหนดจ่าย" in out.replace("\r\n ", "") and out.count("BEGIN:VEVENT") == 4
    assert all(len(line.encode()) <= 75 for line in out.split("\r\n"))
    assert lc.feed_key("a") != lc.feed_key("b") and len(lc.feed_key("a")) == 32


def test_file_types():
    assert lc.mime_of("x.PDF", b"") == "application/pdf" and lc.mime_of("scan", b"\xff\xd8\xff\xe0") == "image/jpeg"
    with pytest.raises(lc.LicenceError):
        lc.mime_of("x.docx", b"PK")
