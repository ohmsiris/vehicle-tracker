"""จุดที่ควรตรวจ (owner, 29 Dec 2026; app/inbox_points.py, schema_v146): what of a file still needs a look, cleared by hand with who and
when. The previews come from the real builders, so a change of a note's words there fails here. Nothing booked may change."""
import copy

import pytest

from app import inbox, inbox_ai, inbox_points as ip, supabase
from tests.test_inbox import _client, db, readers  # noqa: F401
from tests.test_inbox_ai import line, page
from tests.test_inbox_check import off_db, reads  # noqa: F401
from tests.test_inbox_fuel_copy import FILE as COPY_FILE

FID = "33333333-3333-3333-3333-333333333333"


def fuel(day, amount, v="1ฒถ 2085", unsure=False):
    return {**line(day, "เติมน้ำมัน", amount, "6130", v), "unsure": unsure}


def paper():
    """A cover, an expense page with one unsure line, two cash-fuel pages whose total is carried forward."""
    return [page("cover", title="สรุป", written_total=9000, cover_parts={"expense": 1003, "fuel": 5000, "advance": 0}),
            page("expense", title="รายการเบิก", written_total=1000, lines=[line("2026-11-01", "ถุงมือ", 400, "5510"), {**line("2026-11-02", "ข้าว", 600, "5500"), "unsure": True}]),
            page("fuel", title="เบิกค่าน้ำมัน เดือน พฤศจิกายน 2569", written_total=3000, lines=[fuel("2026-10-27", 1500), fuel("2026-10-28", 1500, unsure=True)]),
            page("fuel", title="เบิกค่าน้ำมัน (หน้า 2)", written_total=5000, lines=[fuel("2026-10-29", 1200), fuel("2026-10-30", 800, "มค 3585")])]


def preview(pages=None):
    return inbox_ai.from_pages(reads(pages or paper()), "กลางเดือนพฤศจิกา69 สระบุรี.pdf", {})


def texts(points, k="open"):
    return [p["text"] for p in points[k]]


def test_a_carried_total_is_no_point_and_the_rest_are_said_with_two_decimals(off_db):
    got = ip.build(preview())
    assert texts(got) == ["ปกเขียนรายการเบิก 1,003.00 แต่หน้าต่างๆ เขียนรวม 1,000.00 (ต่าง 3.00)", "หน้า 2: อ่านไม่ชัด 1 บรรทัด",
                          "หน้า 3: อ่านไม่ชัด 1 บรรทัด", "ไม่พบรถ มค 3585 ในทะเบียนรถ (หน้า 4 · 1 บรรทัด)"]
    assert [p["pages"] for p in got["open"]] == [[1], [2], [3], [4]]


def test_fuel_the_bookkeeper_has_is_information_and_a_line_only_on_the_paper_is_a_point(monkeypatch, off_db):
    hers = [{"day": "2026-10-27", "amount": 1500, "vehicle_id": "v5"}, {"day": "2026-10-28", "amount": 1500, "vehicle_id": "v5"},
            {"day": "2026-10-29", "amount": 1200, "vehicle_id": "v5"}]
    monkeypatch.setattr(inbox_ai, "_cash_fuel_lines", lambda m, b, h: hers)
    got = ip.build(preview())
    assert not any("หน้า 3" in t for t in texts(got))                     # its unsure line is hers already: nothing to check here
    assert any(t.startswith("น้ำมันเงินสด 1 รายการ 800.00 บาท") and "ไม่มีในหน้าน้ำมันเงินสด" in t for t in texts(got))
    assert len(got["info"]) == 1 and "3 รายการ 4,200.00" in got["info"][0] and "อ่านไม่ชัด 1 บรรทัด" in got["info"][0]


def test_a_copy_page_is_information(off_db):
    got = ip.build(preview(pages=COPY_FILE))
    assert not any("สำเนา" in t for t in texts(got)) and sum("สำเนา" in t for t in got["info"]) == 2


def test_every_note_of_the_reader_is_a_point_or_information(off_db):
    pv = preview()
    pv["flags"].append("หน้า 2: เรื่องใหม่ที่ไม่รู้จัก")                      # words this file does not know are always shown
    pv["flags"].append("เรื่องทั่วไป")
    got = ip.build(pv)
    assert "หน้า 2: เรื่องใหม่ที่ไม่รู้จัก" in texts(got) and "เรื่องทั่วไป" in texts(got)
    assert texts(ip.build({"flags": ["a", "a", "b"]})) == ["a", "b"]
    assert ip.build({}) == {"open": [], "cleared": [], "info": []} == ip.build(None)


def test_a_real_page_mismatch_is_a_point_and_comes_back_when_it_changes(off_db):
    pages = paper()
    pages[1]["written_total"] = 1100
    pv = preview(pages=pages)
    p = next(p for p in ip.build(pv)["open"] if p["keys"][0].startswith("page:2"))
    assert p["text"] == "หน้า 2: บรรทัดที่อ่านรวม 1,000.00 แต่บนกระดาษเขียน 1,100.00 (ต่าง 100.00)"
    cleared = {k: {"by": "โอม", "at": "2026-12-29T15:00:00Z"} for k in p["keys"]}
    got = ip.build(pv, cleared)
    assert p["text"] not in texts(got) and texts(got, "cleared") == [p["text"]] and got["cleared"][0]["by"] == "โอม"      # still readable
    pages[1]["lines"][0]["amount"] = 450                                   # read again: another figure, so another point
    assert any("1,050.00" in t for t in texts(ip.build(preview(pages=pages), cleared)))


def test_a_cleared_unsure_line_stays_cleared_and_only_a_new_one_is_asked(off_db):
    keys = {k: {"by": "โอม", "at": "x"} for p in ip.build(preview())["open"] for k in p["keys"]}
    assert ip.build(preview(), keys)["open"] == []                         # read again, the same: nothing comes back
    pages = paper()
    pages[1]["lines"][0]["unsure"] = True
    assert texts(ip.build(preview(pages=pages), keys)) == ["หน้า 2: อ่านไม่ชัด 1 บรรทัด"]


def test_marked_right_and_saved_drops_off(off_db):
    pv = preview()
    key = next(r["key"] for r in pv["batches"][0]["rows"] if r.get("page") == 2 and r.get("flag"))
    fixed = inbox_ai.from_pages(reads(paper()), "กลางเดือนพฤศจิกา69 สระบุรี.pdf", {}, line_edits={"edits": {key: {"ok": True}}, "added": []})
    assert "หน้า 2: อ่านไม่ชัด 1 บรรทัด" not in texts(ip.build(fixed))


def put(db, pv, **kw):
    db.rows[FID] = {"id": FID, "kind": "scan", "file_name": "x.pdf", "status": "booked", "month": "2026-11", "branches": ["สระบุรี"], "batches": ["b"],
                    "preview": pv, "choices": {}, "uploaded_at": "2026-12-29T10:00:00+00:00", "sha256": "s", "_t": 1, **kw}


def test_clearing_keeps_who_and_when_and_touches_nothing_else(db, off_db):
    put(db, preview())
    before = copy.deepcopy(db.rows)
    n = inbox.list_files("2026-11")["files"][0]["flags"]
    first = inbox.get(FID)["points"]["open"][0]
    assert "keys" not in first
    r = inbox.clear_points(FID, [first["id"]], True, "โอม")
    assert r["flags"] == n - 1 and (r["points"]["cleared"][0]["by"], r["points"]["cleared"][0]["at"]) == ("โอม", "2026-12-29T15:00:00+00:00")
    inbox.clear_points(FID, [first["id"]], True, "คนอื่น")                  # pressed again on an old tab: the first name stays
    assert {c["cleared_by"] for c in db.clears} == {"โอม"}
    r = inbox.clear_points(FID, [p["id"] for p in r["points"]["open"]], True, "โอม")
    assert r["flags"] == 0 and inbox.list_files("2026-11")["files"][0]["flags"] == 0
    r = inbox.clear_points(FID, [first["id"]], False, "โอม")
    assert r["flags"] == 1 and r["points"]["open"][0]["text"] == first["text"]
    assert db.rows == before                                               # the preview, the status, the booking: as they were
    for bad in (None, [], "x"):
        with pytest.raises(inbox.InboxError):
            inbox.clear_points(FID, bad, True, "โอม")


def test_the_list_still_works_before_the_table_is_there(db, off_db, monkeypatch):
    put(db, preview())
    real = supabase.select_all
    monkeypatch.setattr(supabase, "select_all", lambda t, p, **k: (_ for _ in ()).throw(supabase.SupabaseError("no table")) if t == ip.TABLE else real(t, p, **k))
    assert inbox.list_files("2026-11")["files"][0]["flags"] == 4


def test_the_page_marks_follow_the_carried_totals(off_db):
    pv = preview()
    for c in pv["page_checks"]:
        c["status"] = "mismatch"                                           # as an older read stored them
    assert [c["status"] for c in ip.with_checks(pv)["page_checks"]] == ["mismatch", "ok", "ok", "ok"]      # the cover really is 3.00 off
    assert pv["page_checks"][1]["status"] == "mismatch"                    # only what is shown


def test_a_blank_person_is_checked_against_the_advance_page(db, off_db):
    pages = [page("advance", title="เบิกกลางเดือน", written_total=3000, lines=[line("2026-11-08", "นาย ก", 3000, "1500")])]
    put(db, preview(pages=pages))
    db.sheets = [{"id": 7, "month": "2026-11", "branch": "สระบุรี"}, {"id": 8, "month": "2026-10", "branch": "สระบุรี"}]
    db.sheet_rows = [{"sheet_id": 7, "code": "sb-pd053", "amount": 1500}, {"sheet_id": 8, "code": "SB-PD001", "amount": 9}]
    assert inbox.get(FID)["sheet_advances"] == {"SB-PD053": 1500.0}
    assert inbox.get(FID, see_pay=False)["sheet_advances"] == {}


def test_a_payroll_files_points_are_only_counted_for_who_may_not_see_pay():
    row = {"id": FID, "kind": "payroll", "status": "read", "preview": {"kind": "payroll", "flags": ["นาย ก 9,000.00 ไม่ตรง"]}}
    if not inbox._is_payroll(row):
        pytest.fail("not a payroll row any more: fix the example")
    v = inbox.row_view(row, set(), None, see_pay=False)
    assert v["flags"] == 1 and v["points"] is None
    assert inbox.row_view(row, set())["points"]["open"][0]["text"] == "นาย ก 9,000.00 ไม่ตรง"
