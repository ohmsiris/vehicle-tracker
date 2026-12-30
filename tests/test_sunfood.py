import io
import sys
from datetime import date
from pathlib import Path

import openpyxl

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import sunfood as sf


def n(no, day, c=None, b=None, i=0, void=False):
    return {"id": i or no, "note_no": no, "day": day, "kg_crushed": c, "kg_block": b, "price_crushed": 0.6, "price_block": 0.55,
            "amount": sf.note_amount(c, b, 0.6, 0.55), "void": void, "created_at": f"2026-12-15T00:00:{i:02d}"}


def test_the_book_follows_from_the_number():
    # 50 notes a book, as the real books show: 156 = 7751-7800, 157 starts at 7801, 108 = 5351-5400
    assert sf.book_of(7751) == 156 and sf.book_of(7800) == 156 and sf.book_of(7801) == 157 and sf.book_of(7806) == 157
    assert sf.book_of(5364) == 108
    assert sf.label(7806) == "157-7806"
    assert sf.parse_no("157-7807") == 7807 and sf.parse_no(" 7807 ") == 7807 and sf.parse_no("abc") is None and sf.parse_no("0") is None


def test_the_period_runs_26th_to_25th_and_is_billed_on_the_26th():
    assert sf.period_of(date(2026, 11, 26)) == "2026-12" and sf.period_of(date(2026, 12, 25)) == "2026-12"
    assert sf.period_of(date(2026, 12, 26)) == "2027-01"
    assert sf.period_range("2026-12") == (date(2026, 11, 26), date(2026, 12, 25), date(2026, 12, 26))
    assert sf.period_range("2027-01")[0] == date(2026, 12, 26)
    assert sf.period_name("2026-12") == "ธ.ค. 69"
    assert sf.shift("2026-12", 1) == "2027-01" and sf.shift("2026-01", -1) == "2025-12"


def test_numbers_as_his_sheets_have_them():
    assert sf.iv_no(date(2026, 12, 26)) == "IV-2569-0212" and sf.iv_no(date(2026, 5, 26)) == "IV-2569-0205"
    assert sf.next_bill_no(["KK002-0060", "KK002-0061"]) == "KK002-0062"
    assert sf.next_bill_no([]) == "KK002-0001"


def test_money_matches_his_sheet():
    # 9/12/2569 note 156-7787: 3,000 บด + 860 ก้อน = 1,800 + 473 = 2,273 (the note itself says 2273)
    assert sf.note_amount(3000, 860, 0.6, 0.55) == 2273.0
    # the whole of ต.ค. 69 (KK002-0060): 275,910 บด + 50,670 ก้อน = 193,414.50 + VAT 13,539.02 = 206,953.52 (IV-2569-0210)
    t = sf.totals([n(1, "2026-10-01", 275910, 50670)])
    assert (t["amount"], t["vat"], t["total"]) == (193414.5, 13539.02, 206953.52)
    t = sf.totals([n(1, "2026-10-01", 100), n(2, "2026-10-01", void=True)])
    assert t["notes"] == 1 and t["void"] == 1


def test_gaps_inside_a_run_but_not_between_books_far_apart():
    notes = [n(7793, "2026-12-11"), n(7806, "2026-12-15"), n(5364, "2026-12-09"), n(5362, "2026-12-08"), n(7790, "2026-12-10")]
    g = sf.gaps(notes)
    assert [(x["from"], x["to"], x["count"]) for x in g] == [(5363, 5363, 1), (7791, 7792, 2), (7794, 7805, 12)]
    assert g[-1]["after_day"] == "2026-12-11" and g[-1]["before_day"] == "2026-12-15"
    # a number marked ยกเลิก closes its gap
    assert all(x["from"] != 5363 for x in sf.gaps(notes + [n(5363, "2026-12-08", void=True)]))


def test_a_number_on_two_rows_is_a_duplicate():
    d = sf.duplicates([n(7766, "2026-12-01", 100, i=1), n(7766, "2026-12-02", 100, i=2), n(7767, "2026-12-02", 1, i=3)])
    assert d == [{"note_no": 7766, "label": "156-7766", "days": ["2026-12-01", "2026-12-02"]}]


def test_the_next_number_stays_on_the_main_book_after_a_spare_one():
    main = [n(7780 + k, "2026-12-07", 3000, i=k + 1) for k in range(8)]
    spare = [n(5362, "2026-12-08", 3000, i=20), n(5363, "2026-12-08", 3000, i=21)]
    assert sf.next_number(main + spare) == 7788
    assert sf.next_number(main) == 7788
    assert sf.next_number([]) is None


def test_the_bill_lines_are_his_two_lines_a_day():
    lines = sf.bill_lines([n(7787, "2026-12-09", 3000, 860), n(7786, "2026-12-09", 3130), n(5364, "2026-12-09", 3130), n(7788, "2026-12-09", void=True)])
    assert [(x["kind"], x["text"], x["kg"]) for x in lines] == [
        ("crushed", "น้ำแข็งบด: 108-5364, 156-7786, 156-7787", 9260.0), ("block", "น้ำแข็งก้อน: 156-7787", 860.0)]


def test_his_two_excel_files_are_made(monkeypatch):
    monkeypatch.setattr(sf, "_prices", lambda: [{"from_date": "2021-12-01", "crushed": 0.6, "block": 0.55}])
    from datetime import timedelta
    notes = [n(7700 + k, (date(2026, 11, 26) + timedelta(days=k % 30)).isoformat(), 3000, 500 if k % 3 == 0 else None, i=k + 1) for k in range(36)]
    t = sf.totals(notes)
    bill = {"bill_no": "KK002-0062", "iv_no": "IV-2569-0212", "bill_date": "2026-12-26", "kg_crushed": t["kg_crushed"], "kg_block": t["kg_block"],
            "amount": t["amount"], "vat": t["vat"], "total": t["total"]}
    wb = openpyxl.load_workbook(io.BytesIO(sf.bill_workbook(bill, notes)))
    ws = wb.worksheets[0]
    vals = [c.value for row in ws.iter_rows() for c in row if c.value is not None]
    assert "KK002-0062" in vals and "หน้าที่ : 1/2" in vals and "หน้าที่ : 2/2" in vals
    sums = [ws.cell(r, 4).value for r in range(1, ws.max_row + 1) if ws.cell(r, 3).value == "รวมเงินทั้งสิ้น"]
    assert sums == [t["total"]]
    assert any(isinstance(v, str) and v.startswith("น้ำแข็งบด: 154-7700") for v in vals)
    iv = openpyxl.load_workbook(io.BytesIO(sf.iv_workbook(bill))).worksheets[0]
    assert iv["F7"].value == "IV-2569-0212" and iv["C11"].value == t["kg_crushed"] and iv["F17"].value == t["total"]
    assert "KK002-0062" in iv["B20"].value


def test_the_page_opens_on_the_oldest_month_not_billed():
    notes = [{"day": "2026-12-10", "bill_id": None}, {"day": "2026-11-20", "bill_id": 5}]
    assert sf.default_period(notes, [{"period": "2026-11"}], date(2026, 12, 26)) == "2026-12"     # on the 26th: last month still to bill
    assert sf.default_period([], [], date(2026, 12, 26)) == "2027-01"


# ------------------------------------------------------------------ a number marked ยกเลิก can be typed again (owner, 30 Dec 2026)
class FakeDb:
    """The few calls add / update make, on rows held here: select with eq. / neq. matches, insert, update."""

    def __init__(self, notes=(), bills=()):
        self.t = {"sunfood_notes": [dict(r) for r in notes], "sunfood_bills": [dict(r) for r in bills], "sunfood_log": [],
                  "sunfood_prices": [{"from_date": "2021-12-01", "crushed": 0.6, "block": 0.55}]}

    def _match(self, row, params):
        for k, v in params.items():
            if k in ("select", "order"):
                continue
            op, val = str(v).split(".", 1)
            same = str(row.get(k)) == val
            if (op == "eq" and not same) or (op == "neq" and same):
                return False
        return True

    def select(self, table, params=None):
        return [dict(r) for r in self.t[table] if self._match(r, params or {})]

    def insert(self, table, rows, **kw):
        out = []
        for r in rows:
            r = {"id": 1000 + sum(len(v) for v in self.t.values()), **r}
            self.t[table].append(r)
            out.append(dict(r))
        return out

    def update(self, table, match, values):
        out = []
        for r in self.t[table]:
            if self._match(r, match):
                r.update(values)
                out.append(dict(r))
        return out


def _db(monkeypatch, notes, bills=()):
    db = FakeDb(notes, bills)
    for name in ("select", "insert", "update"):
        monkeypatch.setattr(sf.supabase, name, getattr(db, name))
    monkeypatch.setattr(sf, "_today", lambda: date(2026, 12, 30))
    return db


DEC_BILL = {"id": 12, "period": "2026-12", "bill_no": "KK002-0062"}


def test_a_number_cancelled_in_a_billed_month_can_be_typed_in_the_next(monkeypatch):
    # his father marked 157-7838 ยกเลิก (ข้ามบิล) on 25/12/2569, the month was billed (KK002-0062), and the note was used after the 26th
    old = {**n(7838, "2026-12-25", void=True, i=92), "bill_id": 12, "remark": "ข้ามบิล"}
    db = _db(monkeypatch, [old], [DEC_BILL])
    out = sf.add({"day": "2026-12-29", "note_no": "7838", "kg_crushed": "3000", "kg_block": ""}, "พ่อ")
    assert out["note_no"] == 7838 and out["void"] is False and out["amount"] == 1800.0 and out["day"] == "2026-12-29"
    kept = next(r for r in db.t["sunfood_notes"] if r["id"] == 92)                  # the billed month's row is as it was
    assert kept["void"] is True and kept["bill_id"] == 12 and kept["day"] == "2026-12-25" and kept["amount"] == 0
    log = db.t["sunfood_log"][-1]
    assert log["action"] == "add" and log["detail"]["cancelled_before"] == "2026-12-25"   # the log says the number had been ยกเลิก
    rows = db.t["sunfood_notes"]
    assert sf.duplicates(rows) == []                                                 # ยกเลิก + the real note is not "a number twice"
    assert sf.totals([r for r in rows if r["day"] <= "2026-12-25"])["amount"] == 0   # nothing added to the month already billed


def test_a_number_on_a_real_note_is_still_refused(monkeypatch):
    live = {**n(7837, "2026-12-25", 3190, 950, i=89), "bill_id": 12}
    gone = {**n(7838, "2026-12-25", void=True, i=92), "bill_id": 12}
    db = _db(monkeypatch, [live, gone], [DEC_BILL])
    import pytest
    with pytest.raises(sf.SunfoodError, match="157-7837 กรอกแล้ว"):                  # billed last month: not billed twice
        sf.add({"day": "2026-12-29", "note_no": "7837", "kg_crushed": "3000"}, "พ่อ")
    sf.add({"day": "2026-12-29", "note_no": "7838", "kg_crushed": "3000"}, "พ่อ")
    with pytest.raises(sf.SunfoodError, match="157-7838 กรอกแล้ว"):                  # typed once: the second time is refused again
        sf.add({"day": "2026-12-30", "note_no": "7838", "kg_crushed": "2000"}, "พ่อ")
    with pytest.raises(sf.SunfoodError, match="157-7838"):                           # and it is not marked ยกเลิก a second time either
        sf.add({"day": "2026-12-30", "note_no": "7838", "void": True}, "พ่อ")
    assert len(db.t["sunfood_notes"]) == 3


def test_an_edit_cannot_make_a_second_real_note_of_a_number(monkeypatch):
    gone = n(7850, "2026-12-27", void=True, i=1)                                     # ยกเลิก in the month still open
    live = n(7850, "2026-12-29", 3000, i=2)                                          # then typed as a real note
    other = n(7851, "2026-12-29", 2000, i=3)
    _db(monkeypatch, [gone, live, other])
    import pytest
    with pytest.raises(sf.SunfoodError, match="157-7850 กรอกแล้ว"):                  # the ยกเลิก row given kg: would be the number twice
        sf.update(1, {"kg_crushed": "100", "void": False}, "พ่อ")
    with pytest.raises(sf.SunfoodError, match="157-7850 กรอกแล้ว"):                  # another note renumbered onto it
        sf.update(3, {"note_no": "7850"}, "พ่อ")
    assert sf.update(2, {"kg_crushed": "3100"}, "พ่อ")["amount"] == 1860.0           # the real note itself is still edited freely


def test_two_real_notes_of_a_number_are_still_a_duplicate():
    rows = [n(7766, "2026-12-01", 100, i=1), n(7766, "2026-12-02", 100, i=2), n(7766, "2026-12-03", void=True, i=3)]
    assert sf.duplicates(rows) == [{"note_no": 7766, "label": "156-7766", "days": ["2026-12-01", "2026-12-02"]}]
