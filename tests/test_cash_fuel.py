"""น้ำมันเงินสด (app/cash_fuel.py): the pure parts."""
from datetime import date
from io import BytesIO

from openpyxl import load_workbook

from app import cash_fuel as cf

ROSTER = [{"id": "a", "truck_number": "52", "plate": "2ฒค 3332", "branch": "สระบุรี", "driver": "มานัส ใจดี"},
          {"id": "b", "truck_number": "34", "plate": "84-4764", "branch": "สระบุรี", "driver": "ประเสริฐ ดี"},
          {"id": "c", "truck_number": "52", "plate": "70-1111", "branch": "แก่งคอย", "driver": "คนอื่น"},
          {"id": "d", "truck_number": "", "plate": "มพ 1093", "branch": "สระบุรี", "driver": None}]


def test_company_month_and_half():
    assert cf.month_of(date(2026, 10, 26)) == ("2026-11", 1)
    assert cf.month_of(date(2026, 11, 10)) == ("2026-11", 1)
    assert cf.month_of(date(2026, 11, 11)) == ("2026-11", 2)
    assert cf.month_of(date(2026, 12, 27)) == ("2027-01", 1)
    assert cf.period("2026-11") == (date(2026, 10, 26), date(2026, 11, 25))
    assert cf.period("2026-11", 2) == (date(2026, 11, 11), date(2026, 11, 25))


def test_which_truck():
    assert cf.match_vehicle("2ฒค3332", "52", ROSTER)["id"] == "a"
    assert cf.match_vehicle(None, "52", ROSTER)["id"] == "a"                  # no plate: the number, Saraburi's first
    assert cf.match_vehicle("84-4764", "52", ROSTER)["id"] == "b"             # the plate decides (owner, 14 Dec 2026)
    assert cf.match_vehicle("84-4764", None, ROSTER)["id"] == "b"
    assert cf.match_vehicle("มพ1093", None, ROSTER)["id"] == "d"
    assert cf.match_vehicle("6161", None, ROSTER) is None


def test_two_reads_that_disagree_are_flagged():
    a = [{"is_fuel": True, "date": "2026-10-26", "amount": 1000, "plate": "6161", "truck_number": None},
         {"is_fuel": False, "text": "OT"},
         {"is_fuel": True, "date": "2026-10-26", "amount": 1000, "plate": "2ฒค 3332", "truck_number": "52"}]
    b = [{"is_fuel": True, "date": "2026-10-26", "amount": 1000, "plate": "6161", "truck_number": None},
         {"is_fuel": True, "date": "2026-10-26", "amount": 1500, "plate": "2ฒค3332", "truck_number": "52"}]
    d = cf.disagreements(a, b)
    assert list(d) == [2] and "จำนวนเงิน 1500" in d[2]                    # spaces in a plate are not a disagreement


def test_who_took_the_money():
    ppl = {"route": [{"name": "มานัส ใจดี", "nickname": "นัส", "truck": "52"}], "foh": [{"name": "สมชาย ดี", "nickname": "", "truck": None}]}
    assert cf.who_took("มานัส", ppl) == "มานัส ใจดี" and cf.who_took("นัส", ppl) == "มานัส ใจดี"
    assert cf.who_took("ไม่รู้", ppl) is None and cf.who_took("", ppl) is None


def test_summary_per_truck_and_the_file():
    lines = [{"vehicle_id": "a", "day": "2026-10-30", "amount": 1000, "counted": True, "batch": 1, "driver_name": "มานัส ใจดี"},
             {"vehicle_id": "a", "day": "2026-10-28", "amount": 1000, "counted": True, "batch": 1, "driver_name": "มานัส ใจดี"},
             {"vehicle_id": "b", "day": "2026-11-12", "amount": 1500, "counted": True, "batch": 2, "driver_name": None},
             {"vehicle_id": "b", "day": "2026-11-12", "amount": 1500, "counted": False, "batch": 2}]
    s = cf.summary(lines, ROSTER)
    assert [t["truck_no"] for t in s["trucks"]] == ["34", "52"] and s["total"] == 3500
    assert s["trucks"][1]["driver"] == "มานัส" and [f["day"] for f in s["trucks"][1]["fills"]] == ["2026-10-28", "2026-10-30"]
    assert cf.summary(lines, ROSTER, batch=2)["total"] == 1500
    assert [(x["day"], x["truck_no"], x["driver"]) for x in s["by_date"]] == [("2026-10-28", "52", "มานัส"), ("2026-10-30", "52", "มานัส"), ("2026-11-12", "34", "")]
    wb = load_workbook(BytesIO(cf.to_xlsx("2026-11", s)))
    assert wb.sheetnames == ["ตามวันที่", "ตามรถ"]
    ws = wb["ตามวันที่"]
    assert ws["A1"].value == "รายการค่าน้ำมัน" and "26 ตุลาคม 2569" in ws["A2"].value
    assert [ws.cell(row=5, column=k).value for k in range(1, 7)] == [1, "28/10/2569", "52", "2ฒค 3332", "มานัส", 1000]
    assert ws.cell(row=8, column=1).value == "รวม" and ws.cell(row=8, column=6).value == 3500
    assert wb["ตามรถ"].cell(row=5, column=1).value == "34"


def test_a_plate_and_number_that_point_at_different_trucks_are_flagged():
    read = {"lines": [{"is_fuel": True, "date": "2026-11-03", "text": "เติมน้ำมัน 84-4764 52", "plate": "84-4764", "truck_number": "52",
                       "amount": 1000, "requester": None, "position": None, "unsure": False}]}
    ln = cf.fuel_lines(read, ROSTER, "สระบุรี", {})[0]
    assert ln["vehicle_id"] == "b" and "เขียนเบอร์ 52" in ln["note"] and "เป็นของรถ 34" in ln["note"]   # the plate's truck, flagged


def test_only_confirmed_pages_and_typed_lines_count(monkeypatch):
    from app import supabase
    monkeypatch.setattr(supabase, "select_all", lambda table, params=None: [{"id": 7}])
    lines = [{"id": 1, "page_id": 7}, {"id": 2, "page_id": 8}, {"id": 3, "page_id": None}]
    assert [ln["id"] for ln in cf._confirmed_lines(lines)] == [1, 3]


def test_a_page_with_doubtful_lines_cannot_be_confirmed(monkeypatch):
    import pytest
    from app import supabase
    rows = [{"id": 1, "note": "ลายมือไม่ชัด", "checked": False, "counted": True, "vehicle_id": "a", "amount": 1000, "day": "2026-11-03", "driver_name": "มานัส ใจดี"},
            {"id": 2, "note": "x", "checked": False, "counted": False, "dup_of": 5, "vehicle_id": "a", "amount": 500, "day": "2026-11-03", "no_name": True}]
    writes = []
    monkeypatch.setattr(supabase, "select_all", lambda table, params=None: rows)
    monkeypatch.setattr(supabase, "update", lambda table, match, body: writes.append((table, body)))
    with pytest.raises(cf.CashFuelError):
        cf.confirm_page(3, "เจ้าของ")
    assert writes == []
    rows[0]["checked"] = True                                              # ticked "ถูกแล้ว"; a duplicate does not block
    cf.confirm_page(3, "เจ้าของ")
    assert writes[-1][0] == "cash_fuel_pages" and writes[-1][1]["confirmed"] is True and writes[-1][1]["confirmed_by"] == "เจ้าของ"


def test_no_plate_written_takes_the_truck_the_requester_drives():
    ppl = {"route": [{"name": "มานัส ใจดี", "nickname": "นัส", "truck": "52"}], "foh": []}
    read = {"lines": [{"is_fuel": True, "date": "2026-11-03", "text": "เติมน้ำมัน", "plate": None, "truck_number": None, "amount": 1000,
                       "requester": "มานัส", "position": "ขับรถ", "unsure": False},
                      {"is_fuel": True, "date": "2026-11-03", "text": "เติมน้ำมัน", "plate": None, "truck_number": None, "amount": 500,
                       "requester": "ใครไม่รู้", "position": None, "unsure": False}]}
    a, b = cf.fuel_lines(read, ROSTER, "สระบุรี", ppl)
    assert a["vehicle_id"] == "a" and a["driver_name"] == "มานัส ใจดี" and "ไม่ได้เขียนทะเบียน" in a["note"]
    assert b["vehicle_id"] is None and b["note"] == "ไม่พบรถ"


def test_a_pdf_of_several_pages_is_split_into_one_picture_per_page(monkeypatch):
    import pymupdf
    from app import supabase
    doc = pymupdf.open()
    for i in range(3):
        doc.new_page(width=595, height=842).insert_text((72, 72), f"page {i + 1}")
    raw = doc.tobytes()
    pages = cf.pdf_pages(raw)
    assert len(pages) == 3 and all(p[:2] == b"\xff\xd8" for p in pages)          # JPEGs
    seen, inserted = [], []
    monkeypatch.setattr(cf, "_roster", lambda: [])
    monkeypatch.setattr(cf, "people", lambda branch, roster: {})
    monkeypatch.setattr(cf, "read_twice", lambda data, mime: (seen.append(mime), {"lines": [], "second": []})[1])
    monkeypatch.setattr(supabase, "select", lambda table, params=None: [])
    monkeypatch.setattr(supabase, "storage_upload", lambda *a, **k: None)
    monkeypatch.setattr(supabase, "insert", lambda table, rows: (inserted.extend(rows), [{"id": len(inserted)}])[1])
    out = cf.add_pages([("scan.pdf", raw)], "สระบุรี", "test")
    assert [a["name"] for a in out["added"]] == ["scan.pdf หน้า 1", "scan.pdf หน้า 2", "scan.pdf หน้า 3"]
    assert seen == ["image/jpeg"] * 3 and len({r["image_hash"] for r in inserted}) == 3


def test_a_front_of_house_requester_is_kept_but_not_sent_to_hq():
    ppl = {"route": [{"name": "มานัส ใจดี", "nickname": "", "truck": "52"}], "foh": [{"name": "สมชาย ดี", "nickname": "ชาย", "truck": None}]}
    read = {"lines": [{"is_fuel": True, "date": "2026-11-03", "text": "เติมน้ำมัน 84-4764", "plate": "84-4764", "truck_number": None, "amount": 500,
                       "requester": "สมชาย", "position": None, "unsure": False},
                      {"is_fuel": True, "date": "2026-11-03", "text": "เติมน้ำมัน 52", "plate": None, "truck_number": "52", "amount": 1000,
                       "requester": "มานัส", "position": None, "unsure": False}]}
    foh, route = cf.fuel_lines(read, ROSTER, "สระบุรี", ppl)
    assert foh["driver_name"] == "สมชาย ดี" and foh["counted"] is False
    assert route["counted"] is True


def test_confirm_needs_every_field_on_every_row(monkeypatch):
    import pytest
    from app import supabase
    rows = [{"id": 1, "note": None, "checked": True, "counted": True, "vehicle_id": None, "amount": 0, "day": "2026-11-03", "driver_name": "ก"},
            {"id": 2, "note": None, "checked": True, "counted": False, "vehicle_id": "a", "amount": 500, "day": "2026-11-03", "driver_name": None}]
    monkeypatch.setattr(supabase, "select_all", lambda table, params=None: rows)
    monkeypatch.setattr(supabase, "update", lambda *a: None)
    with pytest.raises(cf.CashFuelError):
        cf.confirm_page(1, "x")
    rows[0].update({"vehicle_id": "a", "amount": 500})
    with pytest.raises(cf.CashFuelError):                               # a หน้าโรง row needs its name too
        cf.confirm_page(1, "x")
    rows[1]["no_name"] = True                                            # ไม่มีชื่อผู้เบิก
    assert cf.confirm_page(1, "x") == {"ok": True}


def test_no_truck_written_can_be_confirmed_as_such(monkeypatch):
    import pytest
    from app import supabase
    rows = [{"id": 1, "note": "ไม่พบรถ", "checked": False, "counted": True, "vehicle_id": None, "no_truck": False, "amount": 1000,
             "day": "2026-11-02", "driver_name": "มานัส ใจดี"}]
    monkeypatch.setattr(supabase, "select_all", lambda table, params=None: rows)
    monkeypatch.setattr(supabase, "update", lambda *a: None)
    with pytest.raises(cf.CashFuelError):
        cf.confirm_page(1, "x")
    rows[0]["no_truck"] = True                                           # ไม่มีทะเบียนรถ
    assert cf.confirm_page(1, "x") == {"ok": True}
    s = cf.summary([{"vehicle_id": None, "day": "2026-11-02", "amount": 1000, "counted": True, "batch": 1, "driver_name": None}], ROSTER)
    assert s["trucks"][0]["plate"] == "ไม่มีทะเบียนรถ" and s["by_date"][0]["plate"] == "ไม่มีทะเบียนรถ"


def test_it_goes_by_who_took_the_money_not_the_truck():
    """Only คนขับรถสาย on the by-date and by-truck sheets, even in a รถหน้าโรง; everyone else on a third (owner, 12 Nov 2026)."""
    route = {"มานัส ใจดี"}
    lines = [{"vehicle_id": "a", "day": "2026-11-01", "amount": 1000, "counted": True, "batch": 1, "driver_name": "มานัส ใจดี"},
             {"vehicle_id": "b", "day": "2026-11-02", "amount": 1500, "counted": True, "batch": 1, "driver_name": "มานัส ใจดี"},   # his truck broke
             {"vehicle_id": "b", "day": "2026-11-02", "amount": 800, "counted": False, "batch": 1, "driver_name": "สมชาย ดี"},      # หน้าโรง
             {"vehicle_id": None, "day": "2026-11-03", "amount": 700, "counted": True, "batch": 1, "driver_name": None, "no_name": True},
             {"vehicle_id": "a", "day": "2026-11-01", "amount": 1000, "counted": False, "batch": 1, "driver_name": "มานัส ใจดี", "dup_of": 9}]
    s = cf.summary(lines, ROSTER, route_names=route)
    assert [t["truck_no"] for t in s["trucks"]] == ["34", "52"] and s["total"] == 2500
    assert [t["truck_no"] for t in s["other"]] == ["34", ""] and s["other_total"] == 1500
    wb = load_workbook(BytesIO(cf.to_xlsx("2026-11", s)))
    assert wb.sheetnames == ["ตามวันที่", "ตามรถ", "ไม่ใช่คนขับรถสาย"]
    ws = wb["ไม่ใช่คนขับรถสาย"]
    assert ws.cell(row=5, column=1).value == "34" and ws.cell(row=7, column=1).value == "รวม" and ws.cell(row=7, column=6).value == 1500
    assert wb["ตามรถ"].cell(row=7, column=6).value == 2500
    assert load_workbook(BytesIO(cf.to_xlsx("2026-11", cf.summary(lines[:2], ROSTER, route_names=route)))).sheetnames == ["ตามวันที่", "ตามรถ"]


def test_a_route_driver_filling_another_truck_must_be_checked():
    # owner, 7 Dec 2026: a route driver's cash fill in another truck -- "how do we prevent that from happening again": the line says so,
    # and the page cannot be confirmed until it is ticked ถูกแล้ว or the truck is corrected
    ppl = {"route": [{"name": "มานัส ใจดี", "nickname": "นัส", "truck": "52"}], "foh": []}
    read = {"lines": [{"is_fuel": True, "date": "2026-11-03", "text": "เติมน้ำมัน 34", "plate": None, "truck_number": "34", "amount": 700,
                       "requester": "มานัส", "position": None, "unsure": False},
                      {"is_fuel": True, "date": "2026-11-03", "text": "เติมน้ำมัน 52", "plate": None, "truck_number": "52", "amount": 900,
                       "requester": "มานัส", "position": None, "unsure": False}]}
    other, own = cf.fuel_lines(read, ROSTER, "สระบุรี", ppl)
    assert other["vehicle_id"] == "b" and "ขับรถสาย #52 แต่เติมรถ #34" in other["note"]
    assert own["note"] is None


# ------------------------------------------------------------------ แก่งคอย (owner, 14 Dec 2026): every fill counts, by truck
KK = [{"id": "k1", "truck_number": "1", "plate": "85-7588", "branch": "แก่งคอย", "driver": None},
      {"id": "k2", "truck_number": "2", "plate": "86-3139", "branch": "แก่งคอย", "driver": None},
      {"id": "k2s", "truck_number": "2", "plate": "1ฒถ 2087", "branch": "แก่งคอย", "driver": None},
      {"id": "k56", "truck_number": "56", "plate": "3 ฒฆ 8578", "branch": "แก่งคอย", "driver": None}] + ROSTER


def _kk_line(plate, number, amount, requester="Moe"):
    return {"is_fuel": True, "date": "2026-11-27", "text": f"{plate} {number or ''}", "plate": plate, "truck_number": number, "amount": amount,
            "requester": requester, "position": None, "unsure": False}


def test_kaeng_khoi_counts_every_fill_and_finds_its_trucks():
    ppl = {"route": [], "foh": [{"name": "หน้าโรง คนหนึ่ง", "nickname": "Moe", "truck": None}], "mech": []}
    read = {"lines": [_kk_line("85-7588", "1", 4000), _kk_line("8578", "56", 1000), _kk_line("2087", "2", 1000)]}
    got = cf.fuel_lines(read, KK, "แก่งคอย", ppl)
    assert [g["vehicle_id"] for g in got] == ["k1", "k56", "k2s"]          # "2087 NO 2": two #2 at แก่งคอย -- the plate decides
    assert all(g["counted"] for g in got)                                   # a หน้าโรง driver's fill counts there (not at สระบุรี)
    assert cf.fuel_lines(read, KK, "สระบุรี", ppl)[0]["counted"] is False


def test_kaeng_khoi_rows_need_no_requester(monkeypatch):
    from app import supabase
    rows = [{"id": 1, "branch": "แก่งคอย", "note": None, "checked": True, "counted": True, "vehicle_id": "k1", "amount": 4000,
             "day": "2026-11-26", "driver_name": None}]
    monkeypatch.setattr(supabase, "select_all", lambda table, params=None: rows)
    monkeypatch.setattr(supabase, "update", lambda *a: None)
    assert cf.confirm_page(1, "x") == {"ok": True}
    assert cf.row_complete(rows[0]) and not cf.row_complete({**rows[0], "branch": "สระบุรี"})


def test_kaeng_khoi_summary_is_one_list_by_truck():
    lines = [{"vehicle_id": "k1", "day": "2026-11-26", "amount": 4000, "counted": True, "batch": 1, "driver_name": None},
             {"vehicle_id": "k56", "day": "2026-11-27", "amount": 1000, "counted": True, "batch": 1, "driver_name": "หน้าโรง คนหนึ่ง"}]
    s = cf.summary(lines, KK, None, None)                                    # by_driver off: no route / other split
    assert s["total"] == 5000 and s["other"] == [] and len(s["trucks"]) == 2


def test_a_page_mostly_of_the_other_branchs_trucks_is_flagged():
    lines = [{"vehicle_id": "k1"}, {"vehicle_id": "k56"}, {"vehicle_id": "a"}, {"vehicle_id": None}]
    assert cf.elsewhere(lines, KK, "สระบุรี") == {"branch": "แก่งคอย", "n": 2, "of": 3}
    assert cf.elsewhere(lines, KK, "แก่งคอย") is None
    assert cf.elsewhere([{"vehicle_id": "k1"}, {"vehicle_id": "a"}], KK, "สระบุรี") is None     # one is not "most"
    assert cf.elsewhere([{"vehicle_id": "k1"}], KK, "สระบุรี") is None                          # nor is a single line


def test_a_kaeng_khoi_page_under_the_saraburi_tab_is_flagged_by_its_plates():
    # review, 14 Dec 2026: under the wrong tab "(1)" matches สระบุรี's own #1 -- the written plate is what tells
    roster = KK + [{"id": "s1", "truck_number": "1", "plate": "70-0001", "branch": "สระบุรี", "driver": None}]
    lines = [{"vehicle_id": "s1", "plate_read": "85-7588"}, {"vehicle_id": "s1", "plate_read": "85 7588"}, {"vehicle_id": "k56", "plate_read": "8578"}]
    assert cf.plate_branch("8578", roster) == "แก่งคอย" and cf.plate_branch("85-7588", roster) == "แก่งคอย"
    assert cf.elsewhere(lines, roster, "สระบุรี") == {"branch": "แก่งคอย", "n": 3, "of": 3}


def test_moving_a_page_remakes_its_lines_for_the_other_branch(monkeypatch):
    import pytest
    from app import supabase
    raw = {"lines": [_kk_line("85-7588", "1", 4000)]}
    page = {"id": 7, "branch": "สระบุรี", "confirmed": False, "raw": raw}
    calls = []
    monkeypatch.setattr(supabase, "select", lambda table, params=None: [page] if table == "cash_fuel_pages" else [])
    monkeypatch.setattr(supabase, "select_all", lambda table, params=None: [{"id": 70}] if "page_id" in (params or {}) else [])
    monkeypatch.setattr(supabase, "delete", lambda table, params: calls.append(("delete", table, params)))
    monkeypatch.setattr(supabase, "update", lambda table, match, values: calls.append(("update", table, values)))
    monkeypatch.setattr(supabase, "insert", lambda table, rows: calls.append(("insert", table, rows)) or rows)
    monkeypatch.setattr(cf, "_roster", lambda: KK)
    monkeypatch.setattr(cf, "people", lambda branch, roster: {"route": [], "foh": [], "mech": []})
    assert cf.move_page(7, "แก่งคอย") == {"ok": True, "lines": 1}
    kinds = [c[0] for c in calls]
    ins = next(c for c in calls if c[0] == "insert")
    assert ins[2][0]["branch"] == "แก่งคอย" and ins[2][0]["vehicle_id"] == "k1" and ins[2][0]["page_id"] == 7
    # the new lines go in before the old ones (id 70) go, and the page changes branch last: a failure part-way can be retried
    assert kinds.index("insert") < calls.index(("delete", "cash_fuel_lines", {"id": "in.(70)"})) < calls.index(("update", "cash_fuel_pages", {"branch": "แก่งคอย"}))
    page["confirmed"] = True
    with pytest.raises(cf.CashFuelError):
        cf.move_page(7, "แก่งคอย")
    with pytest.raises(cf.CashFuelError):
        cf.move_page(7, "ที่อื่น")


def test_a_fill_held_back_as_a_duplicate_counts_again_when_its_twin_goes(monkeypatch):
    from app import supabase
    held = [{"id": 5, "branch": "สระบุรี", "driver_name": "มานัส ใจดี", "note": f"อ่านไม่ชัด — ตรวจกับรูป · {cf.DUP_NOTE}"},
            {"id": 6, "branch": "สระบุรี", "driver_name": "สมชาย ดี", "note": cf.DUP_NOTE}]
    ups = []
    monkeypatch.setattr(supabase, "select_all", lambda table, params=None: held)
    monkeypatch.setattr(supabase, "update", lambda table, match, values: ups.append((match["id"], values)))
    monkeypatch.setattr(cf, "_roster", lambda: ROSTER)
    monkeypatch.setattr(cf, "people", lambda branch, roster: {"route": [], "foh": [{"name": "สมชาย ดี", "nickname": "", "truck": None}], "mech": []})
    cf._release_dups([70])
    assert ups == [("eq.5", {"dup_of": None, "counted": True, "note": "อ่านไม่ชัด — ตรวจกับรูป"}),
                   ("eq.6", {"dup_of": None, "counted": False, "note": None})]          # a หน้าโรง driver's at สระบุรี still does not count


def test_a_page_uploaded_again_under_the_other_tab_moves_there(monkeypatch):
    from app import customers, supabase
    pages = {"h1": {"id": 13, "branch": "สระบุรี", "confirmed": False}, "h2": {"id": 9, "branch": "สระบุรี", "confirmed": True}}
    moves = []
    monkeypatch.setattr(cf, "_roster", lambda: KK)
    monkeypatch.setattr(cf, "people", lambda branch, roster: {"route": [], "foh": [], "mech": []})
    monkeypatch.setattr(cf, "move_page", lambda pid, branch: moves.append((pid, branch)))
    monkeypatch.setattr(cf.hashlib, "sha256", lambda b: type("H", (), {"hexdigest": lambda self: b.decode()})())
    monkeypatch.setattr(supabase, "select", lambda table, params=None: [pages[params["image_hash"][3:]]] if params["image_hash"][3:] in pages else [])
    out = cf.add_pages([("a.jpg", b"h1"), ("b.jpg", b"h2")], "แก่งคอย", "x")
    assert moves == [(13, "แก่งคอย")] and out["moved"] == [{"page_id": 13, "name": "a.jpg", "from": "สระบุรี"}]
    assert out["refused"] == ["b.jpg: อัปโหลดรูปนี้ไปแล้ว (สระบุรี) — ยืนยันแล้ว ไม่อ่านซ้ำ"] and out["added"] == []
