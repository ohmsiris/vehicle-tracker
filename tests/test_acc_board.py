"""The month's papers as a board (owner, 29 Dec 2026: "But i prefer A build it"): one line per paper, a cell per branch."""
from app import acc_board, accounting as ac, inbox

ACCOUNTS = {"6120": {"kind": "expense"}, "7900": {"kind": "expense"}, "4100": {"kind": "income"}, "6100": {"kind": "expense"},
            "6130": {"kind": "expense"}, "1500": {"kind": "asset"}, "1100": {"kind": "asset"}, "5210": {"kind": "cogs"}}


def line(eid, source, sid, acc, debit=0.0, credit=0.0, branch="สระบุรี", ebranch=None):
    return {"account": acc, "debit": debit, "credit": credit, "branch": branch,
            "entry": {"id": eid, "source": source, "source_id": sid, "branch": ebranch or branch}}


# ธ.ค. 2569 in small: PT in, one end-of-month line of Saraburi's papers charged to Kaeng Khoi, three advance sheets of พ.ย.'s
# mid-month papers dated 30/11 (no cost), the bookkeeper's cash fuel, a repair bill each, typed waterworks
DEC = [line("f1", "card_fuel", "fuel:pt:2026-12:a", "6120", 300.0), line("f2", "card_fuel", "fuel:pt:2026-12:b", "6120", 70.0),
       line("e1", "endmonth", "docs:2026-12:สระบุรี:end:p1:l1", "7900", 100.0), line("e2", "endmonth", "docs:2026-12:สระบุรี:end:p1:l2", "7900", 18.5, branch="แก่งคอย"),
       line("e3", "endmonth", "docs:2026-12:แก่งคอย:end:p1:l1", "7900", 160.0, branch="แก่งคอย"),
       line("m1", "midmonth", "docs:2026-11:สระบุรี:mid:p9:l1", "1500", 840.0), line("m1", "midmonth", "docs:2026-11:สระบุรี:mid:p9:l1", "1100", 0.0, 840.0),
       line("c1", "endmonth", "cashfuel:2026-12:แก่งคอย:1", "6130", 50.0, branch="แก่งคอย"),
       line("t1", "truck_bill", "t1", "6100", 20.0), line("t2", "truck_bill", "t2", "6100", 30.0, branch="แก่งคอย"),
       line("w1", "water_city", None, "5210", 9.0), line("s1", "driver_sales", "dsales:2026-12", "4100", 0.0, 4000.0)]
FILES = [{"id": "pt", "file_name": "รายงานการเติมน้ำมัน (7).xlsx", "status": "booked", "batches": ["fuel:pt:2026-12"],
          "preview": {"batches": [{"key": "fuel:pt:2026-12", "feed": "fuel_card", "branch": "สระบุรี"}]}},
         {"id": "chq", "file_name": "12.ใบสรุปจ่ายเช็ค.xls", "status": "read", "batches": [],
          "preview": {"batches": [{"key": "cheque-2026-12-สระบุรี", "feed": "hq_cheques", "branch": "สระบุรี"}, {"key": "cheque-2026-12-แก่งคอย", "feed": "hq_cheques", "branch": "แก่งคอย"}]}}]


def board(rows=DEC, month="2026-12", half=None, files=FILES, marks=None, route=None):
    fig = ac.board_figures(rows, ACCOUNTS, month)
    return acc_board.build(month, half, fig["papers"], fig["strays"], fig["loose"], fig["prog"], inbox.file_batches(files), marks or {}, route)


def rows_of(b):
    return {(r["name"], r["sub"]): r for g in b["groups"] for r in g["rows"]}


def test_every_paper_is_its_own_line_and_its_own_tick():
    r = rows_of(board())
    pt = r[("น้ำมันบัตร", "PT")]["cells"]
    assert pt["สระบุรี"]["state"] == "ok" and pt["สระบุรี"]["total"] == 370.0 and pt["สระบุรี"]["files"][0]["file_name"].startswith("รายงาน") and pt["แก่งคอย"] is None
    assert r[("น้ำมันบัตร", "บางจาก NM")]["cells"]["สระบุรี"]["state"] == "bad"
    kk = r[("น้ำมันบัตร", "บางจาก แก่งคอย")]["cells"]
    assert kk["สระบุรี"] is None and kk["แก่งคอย"]["state"] == "bad" and kk["แก่งคอย"]["mark_feed"] == "fuel_card:แก่งคอย" and kk["แก่งคอย"]["mark_branch"] == "แก่งคอย"
    assert ("น้ำมันบัตร", "ใส่เอง") not in r                                   # only when somebody typed card fuel by hand


def test_a_branchs_cell_is_its_own_paper_with_every_line_booked_under_it():
    r = rows_of(board())
    end = r[("เอกสารเบิกสิ้นเดือน", None)]["cells"]
    assert end["สระบุรี"]["state"] == "ok" and end["สระบุรี"]["total"] == 118.5 and end["สระบุรี"]["entries"] == 2      # with the line charged to Kaeng Khoi
    assert end["แก่งคอย"]["total"] == 160.0
    mid = r[("เอกสารเบิกกลางเดือน", None)]["cells"]
    assert mid["สระบุรี"]["state"] == "bad" and mid["สระบุรี"]["stray"] == 1 and mid["แก่งคอย"]["state"] == "bad" and mid["แก่งคอย"]["stray"] == 0


def test_a_file_read_but_not_booked_is_waiting_and_the_counts_add_up():
    b = board()
    r = rows_of(b)
    chq = r[("เช็คจาก HQ", None)]["cells"]
    assert chq["สระบุรี"]["state"] == "wait" and chq["แก่งคอย"]["state"] == "wait" and chq["สระบุรี"]["files"] == [{"id": "chq", "file_name": "12.ใบสรุปจ่ายเช็ค.xls", "booked": False}]
    cells = [c for row in r.values() for c in (list(row["cells"].values()) if "cells" in row else [row["both"]]) if c]
    assert b["counts"] == {k: sum(1 for c in cells if {"half": "bad", "partial": "bad"}.get(c["state"], c["state"]) == k) for k in ("ok", "wait", "bad")}
    assert b["counts"]["ok"] == 8 and b["counts"]["wait"] == 2          # PT, end-month x2, repair x2, cash fuel, waterworks, route sales


def test_the_rows_the_app_books_itself_are_by_the_branch_that_carries_the_cost():
    r = rows_of(board())
    assert r[("บิลซ่อมรถ", None)]["cells"]["สระบุรี"]["total"] == 20.0 and r[("บิลซ่อมรถ", None)]["cells"]["แก่งคอย"]["total"] == 30.0
    assert r[("บิลซื้อของโรงงาน", None)]["cells"] == {"สระบุรี": None, "แก่งคอย": None}
    assert r[("น้ำมันเงินสด", None)]["cells"]["แก่งคอย"]["total"] == 50.0 and r[("น้ำมันเงินสด", None)]["cells"]["สระบุรี"] is None
    route = r[("ยอดขายรถสาย", None)]["cells"]
    assert route["สระบุรี"]["state"] == "ok" and route["สระบุรี"]["total"] == 4000.0 and route["แก่งคอย"] is None
    wait = rows_of(board(rows=[x for x in DEC if x["entry"]["source"] != "driver_sales"], route={"note": "ยังไม่ลง 2 วัน"}))[("ยอดขายรถสาย", None)]["cells"]["สระบุรี"]
    assert wait["state"] == "wait" and wait["pending"] and wait["note"] == "ยังไม่ลง 2 วัน"


def test_the_water_rows_are_one_cell_across_and_waterworks_is_only_if_used():
    r = rows_of(board())
    assert r[("ค่าน้ำประปา", None)]["both"]["state"] == "ok" and r[("ค่าน้ำประปา", None)]["both"]["total"] == 9.0
    assert r[("ค่าน้ำชลประทาน", None)]["both"]["state"] == "bad"
    none = rows_of(board(rows=[x for x in DEC if x["entry"]["source"] != "water_city"]))[("ค่าน้ำประปา", None)]["both"]
    assert none["state"] == "opt"
    said = rows_of(board(marks={("water_irrigation", "all"): "none", ("fuel_card:NM", "สระบุรี"): "none"}))
    assert said[("ค่าน้ำชลประทาน", None)]["both"]["state"] == "none" and said[("น้ำมันบัตร", "บางจาก NM")]["cells"]["สระบุรี"]["state"] == "none"
    assert board(marks={("water_irrigation", "all"): "none"})["counts"]["bad"] == board()["counts"]["bad"] - 1


def test_salaries_come_from_the_pay_page_from_december_2026():
    # owner, 29 Dec 2026: "เงินเดือน from hq not needed anymore looks like im the one doing from now on"
    dec = board()
    you = next(g for g in dec["groups"] if g["key"] == "you")
    pay = [x for x in you["rows"] if x["name"] == "เงินเดือน"]
    assert [x["sub"] for x in pay] == ["ช่าง / ออฟฟิศ / ฝ่ายผลิต สระบุรี", "พนักงานขับรถ สระบุรี", "พนักงานแก่งคอย"]
    assert pay[0]["cells"]["สระบุรี"]["pay_page"] and pay[0]["cells"]["สระบุรี"]["add"] is None and pay[2]["cells"]["สระบุรี"] is None
    assert all(x["name"] != "เงินเดือน" for g in dec["groups"] if g["key"] == "hq" for x in g["rows"])
    nov = board(rows=[line("p", "payroll", "payroll:2026-11:KK", "7900", 5.0, branch="แก่งคอย")], month="2026-11", files=[])
    hq = next(g for g in nov["groups"] if g["key"] == "hq")
    assert [x["sub"] for x in hq["rows"] if x["name"] == "เงินเดือน"] == [p[1] for p in ac.FEED_PARTS["hq_salary"]]      # earlier months as they were
    assert rows_of(nov)[("เงินเดือน", "พนักงานแก่งคอย")]["cells"]["แก่งคอย"]["state"] == "ok"
    # the old list's row too: his own, not HQ's, and still all three sheets
    row = {f["key"]: f for f in ac.feed_status(2, {"payroll": (1, 5.0)}, {}, parts={"hq_salary": {"KK": (1, 5.0)}}, month="2026-12")}["hq_salary"]
    assert row["from"] == "you" and row["state"] == "partial"
    old = {f["key"]: f for f in ac.feed_status(2, {}, {}, parts={}, month="2026-11")}["hq_salary"]
    assert old["from"] == "hq"


def test_a_half_month_shows_only_its_rows_and_a_station_file_of_half_a_month_is_not_a_tick():
    first = rows_of(board(half=1))
    assert ("เอกสารเบิกกลางเดือน", None) in first and ("เอกสารเบิกสิ้นเดือน", None) not in first and ("น้ำมันบัตร", "PT") not in first
    assert ("บิลซ่อมรถ", None) in first
    rows = DEC + [line("h", "card_fuel", "fuel:bangchak:2026-12:ห้วยบง:x", "6120", 70.0)]
    files = FILES + [{"id": "bc", "file_name": "เติมน้ำมัน_ห้วยบง.xlsx", "status": "booked", "batches": ["fuel:bangchak:2026-12:ห้วยบง"],
                      "preview": {"batches": [{"key": "fuel:bangchak:2026-12:ห้วยบง", "feed": "fuel_card", "branch": "สระบุรี", "lo": "2026-12-11", "hi": "2026-12-25"}]}}]
    hb = rows_of(board(rows=rows, files=files))[("น้ำมันบัตร", "บางจาก ห้วยบง")]["cells"]["สระบุรี"]
    assert hb["state"] == "half" and "26–10" in hb["note"] and hb["total"] == 70.0


def test_card_fuel_typed_by_hand_gets_a_line_of_its_own_and_a_paper_can_be_marked():
    typed = DEC + [line("x", "fuel_card", None, "6120", 55.0)]
    assert rows_of(board(rows=typed))[("น้ำมันบัตร", "ใส่เอง")]["both"]["total"] == 55.0
    assert acc_board.batch_part("fuel_card", "fuel:bangchak:2026-12:NM", "สระบุรี") == "NM" and acc_board.batch_part("hq_salary", "payroll:2026-12:KK", "แก่งคอย") == "KK"
    assert acc_board.batch_part("hq_cheques", "cheque-2026-12-แก่งคอย", "แก่งคอย") == "แก่งคอย"
