"""The checklist rows that are several papers in one (owner, 29 Dec 2026: "you should wait before green tick bangchak isnt in yet"):
น้ำมันบัตร showed a green tick for ธ.ค. 2569 with only PT's file booked. A row ticks when EVERY paper it stands for is in the books."""
from app import accounting as ac, inbox, inbox_r_fuel as fuel


def e(source, source_id, branch="สระบุรี"):
    return {"id": source_id, "source": source, "source_id": source_id, "branch": branch}


def row(key, counts, parts, month="2026-12", branch="", half=2, marks=None, dropped=None):
    return {f["key"]: f for f in ac.feed_status(half, counts, marks or {}, 0, {}, dropped or {}, branch, parts=parts, month=month)}[key]


def test_which_paper_an_entry_is():
    assert ac.entry_parts("fuel_card", e("card_fuel", "fuel:pt:2026-12:1ฒถ1234")) == ["pt"]
    assert ac.entry_parts("fuel_card", e("card_fuel", "fuel:bangchak:2026-12:NM:1ฒถ1234")) == ["NM"]
    assert ac.entry_parts("fuel_card", e("card_fuel", "fuel:bangchak:2026-12:ห้วยบง:1ฒถ1234:sub")) == ["ห้วยบง"]
    assert ac.entry_parts("fuel_card", e("card_fuel", "fuel:bangchak:2026-11:แก่งคอย:841234", "แก่งคอย")) == ["แก่งคอย"]
    # the scripts' old entries: both Saraburi stations in one per plate
    assert ac.entry_parts("fuel_card", e("card_fuel", "fuel:bangchak:2026-10:1ฒถ1234")) == ["NM", "ห้วยบง"]
    assert ac.entry_parts("fuel_card", e("fuel_card", None)) == []                      # typed by hand: nobody knows which bill
    assert ac.entry_parts("hq_salary", e("payroll", "payroll:2026-11:DRV")) == ["DRV"]
    # whose papers, not who carries the cost: a line of Saraburi's papers charged to Kaeng Khoi is still Saraburi's paper
    assert ac.entry_parts("endmonth", e("endmonth", "docs:2026-12:สระบุรี:end:p1:l2", "แก่งคอย")) == ["สระบุรี"]
    assert ac.entry_parts("midmonth", e("midmonth", "2026-10-kaengkhoi:p1:l1", "แก่งคอย")) == ["แก่งคอย"]
    assert ac.entry_parts("sales_program", e("sales_program", "sales:แก่งคอย:2026-10:สระบุรี:other", "สระบุรี")) == ["แก่งคอย"]
    assert ac.entry_parts("electricity", e("electricity", "pea:12", "แก่งคอย")) == ["แก่งคอย"]
    assert ac.entry_parts("water_city", e("water_city", "bill:2026-11:สระบุรี:x")) == []        # not a row of several papers


def test_the_stations_of_the_row_are_the_stations_the_reader_books():
    assert [k for k, _ in ac.feed_parts("fuel_card", "2026-12", "")] == ["pt", *fuel.BC_STATIONS]


def test_pt_alone_does_not_tick_the_fuel_card_row():
    # ธ.ค. 2569 as the owner saw it: PT's 29 entries 370,633.82 and no Bangchak file yet
    r = row("fuel_card", {"card_fuel": (29, 370_633.82)}, {"fuel_card": {"pt": (29, 370_633.82)}})
    assert r["state"] == "partial" and r["entries"] == 29 and r["total"] == 370_633.82
    assert [(p["key"], p["state"]) for p in r["parts"]] == [("pt", "done"), ("NM", "missing"), ("ห้วยบง", "missing"), ("แก่งคอย", "missing")]
    assert r["parts"][0]["total"] == 370_633.82 and r["parts"][1]["label"] == "บางจาก NM"


def test_a_station_missing_does_not_tick_it_either_and_all_four_do():
    got = {"pt": (29, 370_633.82), "NM": (12, 240_000.0), "แก่งคอย": (4, 100_000.0)}
    r = row("fuel_card", {"card_fuel": (45, 710_633.82)}, {"fuel_card": got})
    assert r["state"] == "partial" and [p["key"] for p in r["parts"] if p["state"] == "missing"] == ["ห้วยบง"]
    r = row("fuel_card", {"card_fuel": (52, 850_000.0)}, {"fuel_card": {**got, "ห้วยบง": (7, 140_000.0)}})
    assert r["state"] == "done"


def test_one_branch_waits_only_for_its_own_papers():
    kk = row("fuel_card", {"card_fuel": (4, 100_000.0)}, {"fuel_card": {"แก่งคอย": (4, 100_000.0)}}, branch="แก่งคอย")
    assert kk["state"] == "done" and [p["key"] for p in kk["parts"]] == ["แก่งคอย"]
    srb = row("fuel_card", {"card_fuel": (29, 1.0)}, {"fuel_card": {"pt": (29, 1.0)}}, branch="สระบุรี")
    assert srb["state"] == "partial" and [p["key"] for p in srb["parts"]] == ["pt", "NM", "ห้วยบง"]


def test_before_november_2026_kaeng_khoi_had_no_station_and_the_old_entries_are_both_saraburi_stations():
    old = {"pt": (29, 344_495.33), "NM": (19, 397_493.82), "ห้วยบง": (0, 0.0)}           # as report() counts a combined entry
    r = row("fuel_card", {"card_fuel": (48, 741_989.15)}, {"fuel_card": old}, month="2026-10")
    assert r["state"] == "done" and [p["key"] for p in r["parts"]] == ["pt", "NM", "ห้วยบง"]


def test_a_station_file_of_half_a_month_does_not_tick_the_row():
    got = {"pt": (29, 1.0), "NM": (12, 1.0), "ห้วยบง": (7, 1.0), "แก่งคอย": (4, 1.0)}
    d = {"fuel_card": [{"id": "1", "file_name": "เติมน้ำมัน.xlsx", "status": "booked", "booked": True,
                        "spans": {"fuel:bangchak:2026-12:NM": ["2026-11-26", "2026-12-25"], "fuel:bangchak:2026-12:ห้วยบง": ["2026-12-11", "2026-12-25"],
                                  "fuel:bangchak:2026-12:แก่งคอย": ["2026-11-30", "2026-12-24"]}}]}
    r = row("fuel_card", {"card_fuel": (52, 4.0)}, {"fuel_card": got}, dropped=d)
    hb = next(p for p in r["parts"] if p["key"] == "ห้วยบง")
    assert r["state"] == "partial" and hb["state"] == "half" and "11/12" in hb["note"] and "26–10" in hb["note"]
    assert all(p["state"] == "done" for p in r["parts"] if p["key"] != "ห้วยบง")
    assert ac.half_gap("2026-12", "2026-11-26", "2026-12-09") and "11–25" in ac.half_gap("2026-12", "2026-11-26", "2026-12-09")
    assert ac.half_gap("2026-12", "2026-11-30", "2026-12-24") is None


def test_the_owner_can_say_the_row_is_complete():
    r = row("fuel_card", {"card_fuel": (29, 1.0)}, {"fuel_card": {"pt": (29, 1.0)}}, marks={"fuel_card": "done"})
    assert r["state"] == "done" and r["mark"] == "done"


def test_the_two_branches_papers_and_the_three_pay_sheets_wait_for_each_other():
    # ธ.ค. 2569: Saraburi's mid-month papers in, Kaeng Khoi's not
    both = row("midmonth", {"midmonth": (3, 900.0)}, {"midmonth": {"สระบุรี": (3, 900.0)}}, half=1)
    assert both["state"] == "partial" and [(p["key"], p["state"]) for p in both["parts"]] == [("สระบุรี", "done"), ("แก่งคอย", "missing")]
    assert row("midmonth", {"midmonth": (3, 900.0)}, {"midmonth": {"สระบุรี": (3, 900.0)}}, half=1, branch="สระบุรี")["state"] == "done"
    # Kaeng Khoi's page: one line of Saraburi's papers charged to Kaeng Khoi is not Kaeng Khoi's papers
    assert row("endmonth", {"endmonth": (1, 50.0)}, {"endmonth": {"สระบุรี": (1, 50.0)}}, branch="แก่งคอย")["state"] == "partial"
    pay = row("hq_salary", {"payroll": (1, 300_000.0)}, {"hq_salary": {"DRV": (1, 300_000.0)}})
    assert pay["state"] == "partial" and [p["key"] for p in pay["parts"] if p["state"] == "missing"] == ["FAC", "KK"]
    full = {"FAC": (1, 1.0), "DRV": (1, 1.0), "KK": (1, 1.0)}
    assert row("hq_salary", {"payroll": (3, 3.0)}, {"hq_salary": full})["state"] == "done"
    # nothing at all is still "not in yet", and a row of one paper is as before
    assert row("electricity", {}, {})["state"] == "missing"
    assert row("water_city", {"water_city": (2, 500.0)}, {})["state"] == "done" and "parts" not in row("water_city", {"water_city": (2, 500.0)}, {})


def test_a_line_of_another_months_papers_is_not_this_months_papers():
    # ธ.ค. 2569: the mid-month row was ticked by three advance sheets of พ.ย.'s mid-month papers dated 30/11 (0.00 of cost)
    stray = e("midmonth", "docs:2026-11:สระบุรี:mid:p9:l1")
    assert ac.entry_parts("midmonth", stray, "2026-12") == [] and ac.entry_parts("midmonth", stray, "2026-11") == ["สระบุรี"]
    assert ac.entry_parts("endmonth", e("endmonth", "2026-10-saraburi:p1:l1"), "2026-10") == ["สระบุรี"]
    assert ac.part_counts([(stray, 0.0)] * 3, "2026-12") == {}
    r = row("midmonth", {"midmonth": (3, 0.0)}, {}, half=1)
    assert r["state"] == "partial" and [p["state"] for p in r["parts"]] == ["missing", "missing"]


def test_counting_the_papers_of_a_month():
    per = [(e("card_fuel", "fuel:pt:2026-10:a"), 100.0), (e("card_fuel", "fuel:pt:2026-10:b"), 50.0), (e("card_fuel", "fuel:bangchak:2026-10:a"), 70.0),
           (e("endmonth", ac.CASH_FUEL_PREFIX + "2026-10:สระบุรี:1"), 9.0), (e("payroll", "payroll:2026-10:KK", "แก่งคอย"), 5.0), (e("truck_bill", "x"), 1.0)]
    got = ac.part_counts(per)
    assert got["fuel_card"] == {"pt": (2, 150.0), "NM": (1, 70.0), "ห้วยบง": (0, 0.0)}
    assert got["hq_salary"] == {"KK": (1, 5.0)} and "endmonth" not in got and "truck_bill" not in got


def test_files_by_feed_carries_the_days_a_station_batch_covers():
    b = {"key": "fuel:bangchak:2026-12:ห้วยบง", "feed": "fuel_card", "branch": "สระบุรี", "lo": "2026-12-11", "hi": "2026-12-25"}
    rows = [{"id": "1", "file_name": "เติมน้ำมัน.xlsx", "status": "booked", "batches": [b["key"]], "preview": {"batches": [b]}}]
    assert inbox.files_by_feed(rows)["fuel_card"][0]["spans"] == {b["key"]: ["2026-12-11", "2026-12-25"]}
