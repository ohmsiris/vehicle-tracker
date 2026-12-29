"""ใบลงเวลา of แก่งคอย (owner, 27 Dec 2026: "yes" -- IceBox reads แก่งคอย's ผลิต slips too, and pays from them): the same paper as
สระบุรี's older print (กะที่ 1 / กะที่ 2 (ต่อกะ)), but the staff number and the name are HANDWRITTEN ("060", "สรินทร์"), and everyone of
the branch who is not on a driver's trip sheet hands one in (ผลิต, ช่าง, ล้างกระสอบ, เสมียน). One sheet a month and branch; สระบุรี's
sheet, list and holds stay as they were. The pure rules with literal reads, the flow over the in-memory database of test_timeslip."""
import pytest

from app import timeslip as ts
from tests.test_timeslip import EMPLOYEES, GOOD, MONTH, TODAY, FakeDB, emp, rd, reads

KK = "แก่งคอย"


def kk(code, name, position="ผลิต", **kw):
    return emp(code, name, branch=KK, position=position, **kw)


STAFF = EMPLOYEES + [
    kk("SB-KK001", "สายัณห์ พวนกิ่ง", "พนักงานขับรถหน้าโรง", nickname="สายัณห์"), kk("SB-KK004", "หนึ่ง ชื่นชม", "พนักงานขับรถสาย"),
    kk("SB-KK011", "อ๋อง(คนเก่า)", "เด็กรถ"), kk("SB-KK034", "ชำนาญ เถื่อนผา", "ช่าง"), kk("SB-KK044", "เยซา", "ล้างกระสอบ"),
    kk("SB-KK052", "จอซู"), kk("SB-KK060", "สวรินทร์ วิตฟิลด์", "เสมียนออฟฟิศ"), kk("SB-KK063", "จอกู", nickname="Kyaw Ko Ko"),
    kk("SB-KK065", "มิน ตุน อ๋อง", status="resigned", end_date="2026-10-31"), kk("SB-KK099", "คนของ HQ", pay_group="hq")]


def hand(code, name, **kw):
    """A read of a แก่งคอย slip: nothing printed, the number and the name written by hand."""
    return rd(GOOD, code_printed="", code_written=code, name_printed=name, variant="shift12", **kw)


def who(code, name, **kw):
    return ts.identify(hand(code, name, **kw), STAFF, MONTH, KK)


# --------------------------------------------------------------------------------------------- who hands one in
def test_everyone_of_the_branch_who_has_no_trip_sheet_hands_in_a_slip():
    got = [p["code"] for p in ts.roster(STAFF, MONTH, KK)]
    assert got == ["SB-KK010", "SB-KK034", "SB-KK044", "SB-KK052", "SB-KK060", "SB-KK063"]     # no driver, no เด็กรถ, nobody gone, not HQ's
    assert [p["code"] for p in ts.roster(STAFF, MONTH)] == ["SB-FR024", "SB-FR025", "SB-FR026", "SB-FR031"]   # สระบุรี's list is its own


def test_a_branch_without_slips_is_refused():
    with pytest.raises(ts.TimeslipError, match="สาขา"):
        ts.roster(STAFF, MONTH, "ลพบุรี")


# --------------------------------------------------------------------------------------------- who a slip is
def test_a_handwritten_number_is_the_branchs_staff_code():
    assert who("060", "สวรินทร์") == {"employee_id": "id-SB-KK060", "match": "code", "why": None, "held": None}
    assert who("KK 60", "สวรินทร์")["employee_id"] == "id-SB-KK060" and who("SB-KK060", "")["match"] == "code"
    assert who("60", "สรินทร์")["match"] == "code"                       # the name read a letter short: still him
    assert who("063", "จอกู")["employee_id"] == "id-SB-KK063" and who("063", "Kyaw Ko Ko")["match"] == "code"    # his other name
    assert ts.slip_code("060") is None and ts.slip_code("060", "KK") == "SB-KK060"      # a bare number means nothing on สระบุรี's slips


def test_a_number_and_a_name_of_two_people_wait_for_her():
    got = who("052", "ชำนาญ")                                             # the number is จอซู's, the name is the mechanic's
    assert got["match"] == "name" and got["employee_id"] == "id-SB-KK052" and got["held"] is None
    assert "SB-KK052" in got["why"] and "จอซู" in got["why"] and "ชำนาญ" in got["why"] and "ยืนยันคน" in got["why"]
    s = {"id": 1, "state": "read", "match": "name", "summary": {"why": got["why"]}, "rows": [], "edits": {}}
    assert ts.problems(s, ts.slip_days(s, MONTH)) == [got["why"]]         # said as it is, not "matched from the name only"


def test_two_reads_of_the_handwritten_number_that_differ_are_nobody():
    got = who("052", "จอซู", code_written_b="063")
    assert got["match"] == "none" and got["employee_id"] is None and got["why"] == "อ่านรหัสสองครั้งได้ไม่ตรงกัน"
    assert who("052", "จอซู", code_written_b="052")["match"] == "code"
    assert who("052", "จอซู", code_printed_b="52")["match"] == "code"      # the second read took the number for print


def test_unknown_gone_and_other_branch_numbers():
    assert "ไม่พบรหัส SB-KK098" in who("098", "ใคร")["why"]
    assert "ลาออกแล้ว" in who("065", "มิน ตุน อ๋อง")["why"]
    held = who("FR024", "โซอู")
    assert held["held"] == ts.SITES[KK]["not_here"] and held["held"] != ts.NOT_HERE
    assert ts.identify(hand("KK060", "สวรินทร์"), STAFF, MONTH)["held"] == ts.NOT_HERE  # on สระบุรี's sheet a แก่งคอย code is still held
    assert ts.identify(hand("060", "สวรินทร์"), STAFF, MONTH)["match"] == "none"        # ... and a bare number is nobody there
    assert who("", "ชำนาญ")["match"] == "name" and who("", "ชำนาญ")["employee_id"] == "id-SB-KK034"    # no number: the name suggests
    assert who("", "โซอู")["match"] == "none"                              # a สระบุรี name is nobody here


# --------------------------------------------------------------------------------------------- the flow
@pytest.fixture
def db(monkeypatch):
    d = FakeDB({"employees": STAFF, "timeslip_sheets": [], "timeslip_slips": []})
    monkeypatch.setattr(ts, "_sb", lambda: d)
    return d


def test_each_branch_has_its_own_sheet_roll_call_and_checked_slips(db, monkeypatch):
    srb = ts.month_view(MONTH, TODAY)
    view = ts.month_view(MONTH, TODAY, KK)
    assert view["id"] != srb["id"] and (srb["branch"], view["branch"]) == ("สระบุรี", KK)
    assert view["roll"]["text"] == "ได้ใบลงเวลา 0 จาก 6 คน" and srb["roll"]["text"] == "ได้ใบลงเวลา 0 จาก 3 คน"
    assert view["branches"] == ["สระบุรี", KK]
    sid = view["id"]
    monkeypatch.setattr(ts, "_pages_of", lambda name, raw: [b"p1"])
    ts.add_scan(sid, [("เอกสาร 1464.pdf", b"%PDF-1")], "เจ้าของ", start_thread=False)
    a, b = hand("060", "สรินทร์", total_days="30", total_ot_box="71"), hand("060", "สวรินทร์", total_days="30", total_ot_box="71")
    pages = {b"p1": [(a, {**b, "code_written": "60"}), (hand("052", "ชำนาญ"), hand("052", "ชำนาญ"))]}
    monkeypatch.setattr(ts, "read_image", reads(pages))
    ts.run_read(sid, [1])
    one, two = sorted(ts.sheet_view(sid)["slips"], key=lambda s: s["pos"])
    assert (one["code"], one["match"], one["checkable"]) == ("SB-KK060", "code", True)
    assert two["match"] == "name" and two["code"] == "SB-KK052" and not two["checkable"]
    assert ts.mark_checked(sid, "เจ้าของ")["checked"] == 1
    got = ts.slips_for(MONTH, KK)
    assert [(s["code"], s["summary"]["total_days"], s["summary"]["total_ot"]) for s in got["slips"]] == [("SB-KK060", 30, 71)]
    assert [p["code"] for p in got["pending"]] == ["SB-KK052"]
    assert ts.slips_for(MONTH)["slips"] == [] and ts.slips_for(MONTH)["sheet_id"] == srb["id"]     # สระบุรี's timetable sees none of it
    assert ts.roll_call(MONTH, KK)["text"] == "ได้ใบลงเวลา 1 จาก 6 คน" and ts.roll_call(MONTH)["text"] == "ได้ใบลงเวลา 0 จาก 3 คน"
    # she confirms the person; a slip of another branch on this sheet can never be picked free
    assert ts.update_slip(two["id"], {"employee_id": "id-SB-KK052"}, "เจ้าของ")["match"] == "picked"
    assert ts.mark_checked(sid, "เจ้าของ")["sheet"]["status"] == "checked"


def test_a_saraburi_slip_on_the_kaeng_khoi_sheet_is_held_until_a_kaeng_khoi_person_is_picked(db, monkeypatch):
    sid = ts.month_view(MONTH, TODAY, KK)["id"]
    monkeypatch.setattr(ts, "_pages_of", lambda name, raw: [b"p1"])
    ts.add_scan(sid, [("x.pdf", b"%PDF-1")], "เจ้าของ", start_thread=False)
    monkeypatch.setattr(ts, "read_image", reads({b"p1": [(rd(GOOD), rd(GOOD))]}))           # SB-FR024's printed slip
    ts.run_read(sid, [1])
    (s,) = ts.sheet_view(sid)["slips"]
    assert s["state"] == "held" and s["held"] == ts.SITES[KK]["not_here"]
    with pytest.raises(ts.TimeslipError, match="ปล่อยใบนี้ไม่ได้"):
        ts.update_slip(s["id"], {"release": True}, "เจ้าของ")
    assert ts.update_slip(s["id"], {"employee_id": "id-SB-FR025"}, "เจ้าของ")["state"] == "held"   # still not this branch's
    assert ts.update_slip(s["id"], {"employee_id": "id-SB-KK052"}, "เจ้าของ")["state"] == "read"   # the number was misread: it is his


def test_the_sheet_gives_the_branchs_people_to_pick_from(db):
    codes = [p["code"] for p in ts.month_view(MONTH, TODAY, KK)["people"]]
    assert codes == sorted(codes) and {"SB-KK001", "SB-KK011", "SB-KK060"} <= set(codes)     # a driver can be picked too (a stray slip)
    assert not {"SB-FR024", "SB-KK065"} & set(codes)                                         # nobody of another branch, nobody gone
    assert [p["code"] for p in ts.month_view(MONTH, TODAY)["people"]][0] == "SB-FR024"


def test_the_page_asks_for_a_branchs_sheet(monkeypatch):
    from tests.test_upload_any_number import _client
    main, client = _client(monkeypatch)
    seen = []
    monkeypatch.setattr(ts, "month_view", lambda month, today, branch=ts.BRANCH: seen.append((month, branch)) or {})
    monkeypatch.setattr(main.employees, "check_pin", lambda pin: None)
    assert client.get("/api/attendance/slips", params={"token": "secret", "month": MONTH, "branch": KK}).status_code == 200
    assert client.get("/api/attendance/slips", params={"token": "secret", "month": MONTH}).status_code == 200
    assert seen == [(MONTH, KK), (MONTH, "สระบุรี")]


# --------------------------------------------------------------------------------------------- the checker's red ticks
def test_a_checkers_tick_beside_a_value_is_not_part_of_it():
    """แก่งคอย's checker ticks every cell she has checked, in red, right beside the writing ("20:00/", "3 ✓", "30 ✓")."""
    for written, want in (("20:00 ✓", "20:00"), ("20:00/", "20:00"), ("08.00✓", "08:00"), ("8 /", "08:00")):
        assert ts.norm_time(written) == (want, True), written
    for written, want in (("3✓", "3"), ("3 /", "3"), ("3/", "3"), ("2 ชม. ✓", "2")):
        assert ts.norm_ot(written) == (want, True), written
    for written, want in (("30 ✓", "30"), ("30/", "30"), ("71 ✓✓", "71"), ("22 วัน /", "22")):
        assert ts.norm_count(written) == (want, True), written
    # a tick alone, or a slash between two values, is still not a value
    assert ts.norm_time("✓")[1] is False and ts.norm_time("7/19")[1] is False and ts.norm_ot("/")[1] is False
    assert "tick" in ts.RULES and "corrected" in ts.RULES


def test_the_reader_is_told_a_drivers_trip_sheet_is_not_a_slip():
    """The bookkeeper's one PDF holds the ผลิต slips and then the drivers' trip sheets (ใบลงเวลา – พนักงานขับรถ, one a page, read by
    กล่องรับไฟล์): on the ใบลงเวลา card those pages hold no slip."""
    assert "ใบลงเวลา – พนักงานขับรถ" in ts.PROMPT_LOCATE and "is NOT this slip" in ts.PROMPT_LOCATE


# --------------------------------------------------------------------------------------------- a name alone (owner, 29 Dec 2026)
def test_a_name_that_is_exactly_one_person_is_not_lost_to_a_lookalike():
    """Owner, 29 Dec 2026, on "ไม่มีรหัส และชื่อ จอกู ตรงหลายคน": "i thought theres only one จอกู". There is: SB-KK063. SB-KK052 จอซู is
    one letter away and was counted as a second match. The exact name wins; it stays a suggestion he confirms (no number was read)."""
    got = who("", "จอกู")
    assert got == {"employee_id": "id-SB-KK063", "match": "name", "why": "จับคู่จากชื่อเท่านั้น — ยืนยันคน", "held": None}
    assert who("", "Kyaw Ko Ko")["employee_id"] == "id-SB-KK063"          # his other name, exactly
    assert who("", "จอซู")["employee_id"] == "id-SB-KK052"                # and the lookalike's own slip is his
    assert who("", "สรินทร์")["employee_id"] == "id-SB-KK060"             # a letter lost in the reading, one person near: still suggested


def test_a_name_that_really_is_unclear_names_the_people_it_cannot_choose_between():
    got = who("", "จอขู")                                                  # one letter from both จอกู and จอซู, exactly neither
    assert got["employee_id"] is None and got["match"] == "none"
    assert got["why"] == "ไม่มีรหัส และชื่อ จอขู ใกล้เคียงหลายคน: SB-KK052 จอซู, SB-KK063 จอกู — เลือกคน"
    twins = STAFF + [kk("SB-KK080", "จอกู")]                               # two people of the very same name: named too, never guessed
    two = ts.identify(hand("", "จอกู"), twins, MONTH, KK)
    assert two["employee_id"] is None and two["why"] == "ไม่มีรหัส และชื่อ จอกู ตรงหลายคน: SB-KK063 จอกู, SB-KK080 จอกู — เลือกคน"
    assert who("", "ไม่มีใครชื่อนี้")["why"] == "ไม่มีรหัส และหาชื่อ ไม่มีใครชื่อนี้ ไม่พบ"


# --------------------------------------------------------------------------------------------- a slip marked on the date numbers
def blank_row(off=False):
    return {"d_in": "", "d_out": "", "n_in": "", "n_out": "", "ot": "", "remark": "", "remark_class": "none", "off": off, "unsure": [], "crossed": []}


OFF_034 = (29, 30, 1, 2, 3, 4, 5, 6, 13, 14, 20, 21)                       # the dates circled on ช่างชำนาญ's slip of ธ.ค. 2569


def marks_slip(db, monkeypatch, code="034", name="ชำนาญ", off=OFF_034, box="18"):
    """A slip with no times: the worker strikes each date he worked and circles each day off (the mechanic's, the route driver's). As
    the two reads really gave SB-KK034's: the whole-slip read saw every row, the circled ones as off; the part read only a few."""
    sid = ts.month_view(MONTH, TODAY, KK)["id"]
    monkeypatch.setattr(ts, "_pages_of", lambda name, raw: [b"p1"])
    ts.add_scan(sid, [("เอกสาร 1464.pdf", b"%PDF-1")], "เจ้าของ", start_thread=False)
    b = hand(code, name, total_days=box)
    b["rows"] = {d: blank_row(off=d in off) for d in ts.DAY_ORDER}
    a = hand(code, name, total_days=box)
    a["rows"] = {d: {**blank_row(off=True), "remark_class": "off"} for d in off[-4:]}
    monkeypatch.setattr(ts, "read_image", reads({b"p1": [(a, b)]}))
    ts.run_read(sid, [1])
    return sid, ts.sheet_view(sid)["slips"][0]


def test_a_slip_marked_on_the_dates_proposes_each_day_and_waits_for_him(db, monkeypatch):
    """Owner, 29 Dec 2026, on SB-KK034's slip (no times; a slash on each date worked, a circle on each day off): "they mark it there.
    on the date ... is there a tick or smth that will make my life easier". The slip is shown as a มา / หยุด mark per date, proposed
    from what was read (a circled date = หยุด, the rest = มา), counted beside the สรุป box -- and nothing counts until he confirms."""
    sid, s = marks_slip(db, monkeypatch)
    m = s["marks"]
    assert m["on"] is True and m["confirmed"] is False and len(m["days"]) == 30                # 26/11 .. 25/12: no 31st in the period
    assert [d["day"] for d in m["days"] if d["proposed"] == "off"] == list(OFF_034)
    assert (m["count"], m["off"], m["box"], m["same"]) == (18, 12, 18, True)
    assert "ใบนี้ขีดที่ตัวเลขวันที่ — ยืนยันวันมา / หยุด" in s["problems"] and not s["checkable"]
    with pytest.raises(ts.TimeslipError, match="ยังมีที่ต้องแก้"):
        ts.update_slip(s["id"], {"checked": True}, "เจ้าของ")
    assert ts.slips_for(MONTH, KK)["slips"] == []                                              # not paid from: not checked


def test_he_confirms_the_marks_in_one_press_and_the_days_reach_pay(db, monkeypatch):
    sid, s = marks_slip(db, monkeypatch)
    marks = {str(d["day"]): d["proposed"] for d in s["marks"]["days"]}
    marks["7"] = "off"                                                                      # he corrects one against the paper
    got = ts.update_slip(s["id"], {"marks": marks}, "เจ้าของ")
    m = got["marks"]
    assert m["confirmed"] is True and (m["count"], m["off"], m["box"], m["same"]) == (17, 13, 18, False)
    assert got["problems"] == [] and got["checkable"]                                        # the reads' odd remark cells are settled too
    by = {d["day"]: d["status"] for d in got["days"]}
    assert by[26] == "marked" and by[29] == "off" and by[7] == "off"
    ts.update_slip(s["id"], {"marks": {"7": "work"}}, "เจ้าของ")                             # one date changed back
    ts.update_slip(s["id"], {"checked": True}, "เจ้าของ")
    (paid,) = ts.slips_for(MONTH, KK)["slips"]
    assert paid["code"] == "SB-KK034" and paid["summary"]["total_days"] == 18
    assert sum(1 for r in paid["rows"] if r["status"] == "marked") == 18
    from app import payroll
    w = payroll.slip_records({"got": ts.slips_for(MONTH, KK)})["by_code"]["SB-KK034"]
    assert (w["days"], w["counted"], len(w["dates"])) == (18, 18, 18)                         # the box paid, the marks counted beside it
    with pytest.raises(ts.TimeslipError, match="มา หรือ หยุด"):
        ts.update_slip(s["id"], {"marks": {"7": "maybe"}}, "เจ้าของ")
    with pytest.raises(ts.TimeslipError, match="วันที่"):
        ts.update_slip(s["id"], {"marks": {"31": "work"}}, "เจ้าของ")


def test_a_slip_with_times_is_not_a_marks_slip(db, monkeypatch):
    sid = ts.month_view(MONTH, TODAY, KK)["id"]
    monkeypatch.setattr(ts, "_pages_of", lambda name, raw: [b"p1"])
    ts.add_scan(sid, [("x.pdf", b"%PDF-1")], "เจ้าของ", start_thread=False)
    monkeypatch.setattr(ts, "read_image", reads({b"p1": [(hand("060", "สวรินทร์", total_days="4"), hand("060", "สวรินทร์", total_days="4"))]}))
    ts.run_read(sid, [1])
    (s,) = ts.sheet_view(sid)["slips"]
    assert s["marks"]["on"] is False and s["checkable"]
    with pytest.raises(ts.TimeslipError, match="ใบนี้มีเวลา"):
        ts.update_slip(s["id"], {"marks": {"1": "work"}}, "เจ้าของ")


def test_the_days_box_with_the_bonus_word_is_the_days_plus_the_word(db, monkeypatch):
    """SB-KK004's box reads "30 + เบี้ยขยัน.": 30 days, and the word shown as written -- not a figure that cannot be read."""
    assert ts.norm_count("30 + เบี้ยขยัน.") == ("30", True) and ts.norm_count("30 วัน+เบี้ยขยัน") == ("30", True)
    assert ts.norm_count("30 + 2") == ("30 + 2", False)                                      # anything else added: still not a figure
    sid, s = marks_slip(db, monkeypatch, code="044", name="เยซา", off=(), box="30 + เบี้ยขยัน.")
    assert s["sum"]["total_days"] == {"value": "30", "sure": True} and s["sum"]["bonus"] == {"value": True, "sure": True}
    assert (s["marks"]["count"], s["marks"]["box"], s["marks"]["same"]) == (30, 30, True)
    assert ts.sum_view({"summary": {"a": {"total_days": "18"}, "b": {"total_days": "18"}}})["bonus"] == {"value": False, "sure": True}
