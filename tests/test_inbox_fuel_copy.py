"""กล่องรับไฟล์ (AI): a COPY of the fuel list inside the same file is never booked a second time (owner, 27 Dec 2026: แก่งคอย's
end-of-month paper of ธ.ค. 69 held the handwritten เบิกค่าน้ำมัน pages AND the typed รายการค่าน้ำมัน printed from the น้ำมันเงินสด
page -- the same 49 lines, 102,500 baht; the typed pages were read as a second fuel list and would have been booked again, while
the rows added up to the cover total by chance). Fakes only: made-up page reads, never the live database."""
import json

import pytest

from app import inbox_ai, supabase
from tests.test_inbox_ai import VEH, line, page

P5, P31 = "1ฒถ 2085", "84-4607"                       # สระบุรี's trucks 5 and 31 in VEH (ids v5, v31)


def fuel(d, amount, plate=None, number=None):
    return line(d, "เติมน้ำมัน", amount, "6130", plate=plate, number=number)


COVER = page("cover", title="สรุปค่าใช้จ่าย 11 - 25 พ.ย. 69", date_from="2026-11-11", date_to="2026-11-25", written_total=9500,
             cover_parts={"expense": 500, "fuel": 9000, "advance": 0}, branch_hints=["สาขาเมืองสระบุรี"])
EXPENSE = page("expense", title="รายการเบิก", written_total=500, lines=[line("2026-11-12", "ถุงมือ", 500)])
# the handwritten list: one line without a truck, one plate misread into no truck at all
HAND = page("fuel", title="เบิกค่าน้ำมัน", written_total=9000,
            lines=[fuel("2026-11-11", 2000, P5, "5"), fuel("2026-11-11", 1000), fuel("2026-11-12", 2000, P31, "31"),
                   fuel("2026-11-13", 1500, "99-0000"), fuel("2026-11-14", 1500, P5, "5"), fuel("2026-11-15", 1000, P31, "31")])
# the typed list of the same fills, printed over two pages with its total on the last one
TYPED_1 = page("fuel", title="รายการค่าน้ำมัน (หน้า 1/2)",
               lines=[fuel("2026-11-11", 1000, P31, "31"), fuel("2026-11-11", 2000, P5, "5"), fuel("2026-11-12", 2000, P31, "31"),
                      fuel("2026-11-13", 1500, P5, "5")])
TYPED_2 = page("fuel", title="รายการค่าน้ำมัน (หน้า 2/2)", written_total=9000,
               lines=[fuel("2026-11-14", 1500, P5, "5"), fuel("2026-11-15", 1000, P31, "31")])
FILE = [COVER, EXPENSE, HAND, TYPED_1, TYPED_2]


@pytest.fixture(autouse=True)
def off_db(monkeypatch):
    monkeypatch.setattr(supabase, "configured", lambda: False)
    monkeypatch.setattr(inbox_ai, "_vehicles", lambda: VEH)
    monkeypatch.setattr(inbox_ai, "_cash_fuel_lines", lambda m, b, h: [])


def preview(pages, **kw):
    reads = [{**p, "n": i} for i, p in enumerate(json.loads(json.dumps(pages)), 1)]
    return inbox_ai.from_pages(reads, "x.pdf", {}, **kw)


def booked_fuel(pv):
    return [(e["doc_page"], e["entry_date"], e["lines"][0]["debit"]) for e in pv["batches"][0]["entries"] if e["lines"][0]["account"] == "6130"]


def rows_on(pv, n):
    return [r for r in pv["batches"][0]["rows"] if r.get("page") == n]


def test_typed_copy_of_the_fuel_list_is_booked_once():
    pv = preview(FILE)
    assert [p for p, _, _ in booked_fuel(pv)] == [3] * 6                # only the first list's lines are booked
    assert sum(a for _, _, a in booked_fuel(pv)) == 9000
    b = pv["batches"][0]
    assert (b["file_total"], b["rows_total"]) == (9500, 9500)


def test_copy_pages_are_kept_as_pages_that_are_not_booked_and_say_why():
    pv = preview(FILE)
    for n, count, total in ((4, 4, "6,500.00"), (5, 2, "2,500.00")):
        (row,) = rows_on(pv, n)
        assert row["dest_kind"] == "noted" and row["amount"] == 0.0
        assert "สำเนา" in row["text"] and f"{count} รายการ" in row["text"] and total in row["text"] and "หน้า 3" in row["text"]
        check = next(c for c in pv["page_checks"] if c["page"] == n)
        assert check["kind"] == "other"
    assert sum("สำเนา" in f and "ไม่ลงซ้ำ" in f for f in pv["flags"]) == 2
    assert not any(f.startswith("ปก ") for f in pv["flags"])            # the cover's fuel part is the one list, as written
    assert next(c for c in pv["page_checks"] if c["kind"] == "cover")["status"] == "ok"


def test_copy_is_not_booked_when_the_cash_fuel_page_already_has_the_fuel(monkeypatch):
    done = [{"day": f"2026-11-{d}", "amount": a, "vehicle_id": v} for d, a, v in
            ((11, 2000, "v5"), (11, 1000, "v31"), (12, 2000, "v31"), (13, 1500, "v5"), (14, 1500, "v5"), (15, 1000, "v31"))]
    monkeypatch.setattr(inbox_ai, "_cash_fuel_lines", lambda m, b, h: done)
    pv = preview(FILE)
    assert booked_fuel(pv) == []
    assert [r["dest_kind"] for r in rows_on(pv, 3)] == ["cashfuel"] * 6     # the first list is matched to her page, line by line
    assert pv["batches"][0]["rows_total"] == 500
    flag = next(f for f in pv["flags"] if f.startswith("น้ำมันเงินสด"))
    assert "6 รายการ" in flag and "ลงจากเอกสารนี้" not in flag              # nothing of the fuel is left to book from the paper


def test_next_page_of_the_same_list_is_not_a_copy():
    more = page("fuel", title="เบิกค่าน้ำมัน (ต่อ)", written_total=4500,
                lines=[fuel("2026-11-16", 2000, P5, "5"), fuel("2026-11-17", 1000), fuel("2026-11-18", 1500, P31, "31")])
    cover = {**COVER, "written_total": 14000, "cover_parts": {"expense": 500, "fuel": 13500, "advance": 0}}
    pv = preview([cover, EXPENSE, HAND, more])
    assert len(booked_fuel(pv)) == 9 and pv["batches"][0]["rows_total"] == 14000
    assert not any("สำเนา" in f for f in pv["flags"])


def test_same_days_and_amounts_for_other_trucks_are_not_a_copy():
    a = page("fuel", title="เบิกค่าน้ำมัน รถ 5", written_total=4500,
             lines=[fuel("2026-11-11", 1500, P5, "5"), fuel("2026-11-12", 1500, P5, "5"), fuel("2026-11-13", 1500, P5, "5")])
    b = page("fuel", title="เบิกค่าน้ำมัน รถ 31", written_total=4500,
             lines=[fuel("2026-11-11", 1500, P31, "31"), fuel("2026-11-12", 1500, P31, "31"), fuel("2026-11-13", 1500, P31, "31")])
    pv = preview([a, b])
    assert len(booked_fuel(pv)) == 6
    assert not any("สำเนา" in f for f in pv["flags"])


def test_cover_that_counts_both_lists_keeps_both():
    # no truck written on either page, the same days and amounts -- but the cover's fuel part is both pages together: two real lists
    a = page("fuel", title="เบิกค่าน้ำมัน", written_total=4500,
             lines=[fuel("2026-11-11", 1500), fuel("2026-11-12", 1500), fuel("2026-11-13", 1500)])
    cover = {**COVER, "written_total": 9500, "cover_parts": {"expense": 500, "fuel": 9000, "advance": 0}}
    pv = preview([cover, EXPENSE, a, json.loads(json.dumps(a))])
    assert len(booked_fuel(pv)) == 6 and pv["batches"][0]["rows_total"] == 9500
    assert not any("สำเนา" in f for f in pv["flags"])


def test_line_of_the_copy_that_the_first_list_does_not_have_stays_booked_and_is_flagged():
    typed = json.loads(json.dumps(TYPED_1))
    typed["lines"].append(fuel("2026-11-13", 700, P31, "31"))            # on the typed list only
    pv = preview([COVER, EXPENSE, HAND, typed])
    assert booked_fuel(pv) == [(3, f"2026-11-{d}", a) for d, a in ((11, 2000.0), (11, 1000.0), (12, 2000.0), (13, 1500.0), (14, 1500.0), (15, 1000.0))] \
        + [(4, "2026-11-13", 700.0)]
    kinds = [(r["key"], r["dest_kind"], r["amount"], r.get("read_amount")) for r in rows_on(pv, 4)]
    assert sorted(kinds) == [("p4:l1", "copy", 0.0, 1000.0), ("p4:l2", "copy", 0.0, 2000.0), ("p4:l3", "copy", 0.0, 2000.0),
                             ("p4:l4", "copy", 0.0, 1500.0), ("p4:l5", "book", 700.0, None)]
    assert all("หน้า 3" in r["dest"] and "ไม่ลงซ้ำ" in r["dest"] for r in rows_on(pv, 4) if r["dest_kind"] == "copy")
    flag = next(f for f in pv["flags"] if "สำเนา" in f)
    assert "4 รายการ" in flag and "อีก 1 รายการ (700.00 บาท)" in flag and "ตรวจ" in flag


def test_line_the_owner_added_on_a_copy_page_is_still_booked():
    edits = {"edits": {}, "added": [{"id": "x1", "page": 5, "date": "2026-11-15", "text": "เติมน้ำมัน", "amount": 1000, "account": "6130"}]}
    pv = preview(FILE, line_edits=edits)
    assert (5, "2026-11-15", 1000.0) in booked_fuel(pv)
    assert next(r for r in rows_on(pv, 5) if r["key"] == "p5:x1")["dest_kind"] == "book"


def test_the_real_december_paper_books_no_fuel_twice(monkeypatch):
    """แก่งคอย 11-25 ธ.ค. 69 as the reader gave it (day, amount, plate, truck number): pages 3-4 handwritten (plates misread, some
    lines without a truck number), pages 5-6 the typed list in another order."""
    kk = [{"id": f"k{n}", "vehicle_number": str(n), "plate_number": p, "branch": "แก่งคอย"} for n, p in
          ((1, "85-7588"), (2, "1ฒถ 2087"), (6, "82-6356"), (7, "81-3195"), (8, "83-5687"), (17, "1ฒถ 2092"), (24, "86-0974"), (56, "3ฒฆ 8578"))]
    monkeypatch.setattr(inbox_ai, "_vehicles", lambda: kk)
    hand_1 = [(11, 4000, "65-2588", "1"), (11, 2000, "86-0974", "24"), (11, 2500, "82-6356", "6"), (11, 2000, "81-3175", "7"),
              (11, 2000, "43-5687", "8"), (11, 1000, "8578", "56"), (11, 1000, "1ฒก 2092", "17"), (12, 2000, "86-0974", "24"),
              (12, 4000, "65-2588", "1"), (12, 1000, "86-0974", None), (13, 2000, "43-5687", None), (13, 2000, "86-0974", "24"),
              (13, 1000, "8578", "56"), (14, 2000, "86-0974", None), (14, 2500, "82-6356", "6"), (14, 1000, "8578", "56"),
              (15, 2000, "86-0974", "24"), (15, 2000, "43-5687", "8"), (15, 4000, "65-2588", "1"), (16, 2000, "86-0974", None),
              (16, 1000, "2087", "2"), (16, 1000, "8578", "56"), (16, 2000, "86-0974", "24"), (17, 4000, "65-2588", "1"),
              (17, 2500, "82-6356", "6")]
    hand_2 = [(18, 2000, "86-0974", None), (18, 1000, "8578", "56"), (18, 1000, "86-0974", None), (19, 4000, "85-7588", "1"),
              (19, 2000, "86-0974", None), (19, 2000, "43-5687", "8"), (19, 1000, "8578", "56"), (20, 4000, "85-7588", "1"),
              (20, 2500, "82-6356", "6"), (20, 1000, "8578", "56"), (21, 1000, "86-0974", "24"), (21, 2000, "43-5687", "8"),
              (21, 1000, "8578", "56"), (22, 2000, "86-0974", None), (22, 4000, "85-7588", "1"), (23, 2000, "83-5687", "8"),
              (23, 1000, "8578", "56"), (23, 4000, "85-7588", "1"), (24, 1000, "86-0974", "24"), (24, 2500, "82-6356", "6"),
              (24, 2000, "43-5687", "8"), (25, 2000, "86-0974", None), (25, 1000, "8578", "56"), (25, 4000, "85-7588", "1")]
    typed_1 = [(11, 4000, "85-7588", "1"), (11, 2500, "82-6356", "6"), (11, 2000, "81-3195", "7"), (11, 2000, "83-5687", "8"),
               (11, 1000, "1ฒถ 2092", "17"), (11, 2000, "86-0974", "24"), (11, 1000, "3 ฒฆ 8578", "56"), (12, 4000, "85-7588", "1"),
               (12, 1000, "86-0974", "24"), (12, 2000, "86-0974", "24"), (13, 2000, "83-5687", "8"), (13, 2000, "86-0974", "24"),
               (13, 1000, "3 ฒฆ 8578", "56"), (14, 2500, "82-6356", "6"), (14, 2000, "86-0974", "24"), (14, 1000, "3 ฒฆ 8578", "56"),
               (15, 4000, "85-7588", "1"), (15, 2000, "83-5687", "8"), (15, 2000, "86-0974", "24"), (16, 1000, "1ฒถ 2087", "2"),
               (16, 2000, "86-0974", "24"), (16, 2000, "86-0974", "24"), (16, 1000, "3 ฒฆ 8578", "56"), (17, 4000, "85-7588", "1"),
               (17, 2500, "82-6356", "6"), (18, 1000, "86-0974", "24"), (18, 2000, "86-0974", "24"), (18, 1000, "3 ฒฆ 8578", "56"),
               (19, 4000, "85-7588", "1")]
    typed_2 = [(19, 2000, "83-5687", "8"), (19, 2000, "86-0974", "24"), (19, 1000, "3 ฒฆ 8578", "56"), (20, 4000, "85-7588", "1"),
               (20, 2500, "82-6356", "6"), (20, 1000, "3 ฒฆ 8578", "56"), (21, 2000, "83-5687", "8"), (21, 1000, "86-0974", "24"),
               (21, 1000, "3 ฒฆ 8578", "56"), (22, 4000, "85-7588", "1"), (22, 2000, "86-0974", "24"), (23, 4000, "85-7588", "1"),
               (23, 2000, "83-5687", "8"), (23, 1000, "3 ฒฆ 8578", "56"), (24, 2500, "82-6356", "6"), (24, 2000, "83-5687", "8"),
               (24, 1000, "86-0974", "24"), (25, 4000, "85-7588", "1"), (25, 2000, "86-0974", "24"), (25, 1000, "3 ฒฆ 8578", "56")]

    def pg(title, rows, total=None):
        return page("fuel", title=title, written_total=total, lines=[fuel(f"2026-12-{d}", a, p, n) for d, a, p, n in rows])
    cover = page("cover", title="รายการสรุปค่าใช้จ่าย แก่งคอย", date_from="2026-12-11", date_to="2026-12-25", written_total=118656,
                 cover_parts={"expense": 16156, "fuel": 102500, "advance": 0}, branch_hints=["แก่งคอย"])
    expense = page("expense", title="รายการเบิก", written_total=16156, lines=[line("2026-12-20", "ของใช้", 16156)])
    pages = [cover, expense, pg("รายการเบิกค่าน้ำมัน (หน้า 1/2)", hand_1, 52500), pg("รายการเบิกค่าน้ำมัน (หน้า 2/2)", hand_2, 50000),
             pg("รายการค่าน้ำมัน", typed_1), pg("รายการเบิกค่าน้ำมัน (หน้า 2/2)", typed_2, 102500)]
    pv = preview(pages)
    assert pv["branch"] == "แก่งคอย" and pv["month"] == "2026-12" and pv["half"] == "end"
    assert {p for p, _, _ in booked_fuel(pv)} == {3, 4} and sum(a for _, _, a in booked_fuel(pv)) == 102500
    assert pv["batches"][0]["rows_total"] == 118656
    assert not any(f.startswith("ปก ") or "เขียนไว้" in f for f in pv["flags"])


# ------------------------------------------------------------------ ตรวจเอกสารก่อนลงบัญชี (static/inboxcheck.js, in Node)
def test_check_page_shows_copied_lines_last_and_says_they_are_a_copy(tmp_path):
    from tests import test_inbox_check_page as page_js
    if page_js.NODE is None:
        pytest.skip("Node is not installed")
    typed = json.loads(json.dumps(TYPED_1))
    typed["lines"].insert(0, fuel("2026-11-13", 700, P31, "31"))          # on the typed list only: booked, shown first
    pv = preview([COVER, EXPENSE, HAND, typed])
    data = {"preview": json.loads(json.dumps(pv)), "accounts": inbox_ai.chart_list(), "vehicles": VEH}
    got = page_js.run("""(() => {
      const d = ickCopy(DATA.preview.line_edits);
      const lines = ickLinesOf(ickPages(DATA).find((p) => p.n === 4), d);
      return { lines: lines.map((l) => [l.key, l.state, l.v.amount]), dest: ickDest(lines[1], DATA.accounts, DATA.vehicles),
               sum: ickPageSum(lines), off: lines.filter(ickOff).map((l) => l.key) };
    })()""", data, tmp_path)
    assert got["lines"] == [["p4:l1", "book", 700], ["p4:l2", "copy", 1000], ["p4:l3", "copy", 2000], ["p4:l4", "copy", 2000], ["p4:l5", "copy", 1500]]
    assert got["dest"] == ["copy", "สำเนาของหน้า 3 · ไม่ลงซ้ำ"]
    assert got["sum"] == 7200                                              # the page's own total still counts what it lists
    assert got["off"] == ["p4:l2", "p4:l3", "p4:l4", "p4:l5"]
