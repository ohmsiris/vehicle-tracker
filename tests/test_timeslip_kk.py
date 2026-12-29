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
    assert s["sum"]["total_days"] == {"value": "30", "sure": True, "a": "30", "b": "30"} and s["sum"]["bonus"] == {"value": True, "sure": True}
    assert (s["marks"]["count"], s["marks"]["box"], s["marks"]["same"]) == (30, 30, True)
    assert ts.sum_view({"summary": {"a": {"total_days": "18"}, "b": {"total_days": "18"}}})["bonus"] == {"value": False, "sure": True}


# --------------------------------------------------------------------------------------------- the hours against the OT (แก่งคอย: 9 hours a day)
def kk_day(a, b=None, edits=None):
    """One day of a แก่งคอย slip as the page gets it (the slip carries its site's hours: timeslip._slips stamps them)."""
    slip = {"rows": [{"day": 1, "a": a, "b": a if b is None else b}], "summary": {}, "edits": edits or {}, "_day_minutes": 540}
    return next(d for d in ts.slip_days(slip, MONTH) if d["day"] == 1)


def test_a_rows_ot_is_checked_against_its_hours():
    """Owner, 29 Dec 2026: "the OT should be checked as well if it doesnt match show red". แก่งคอย: 9 hours are the day, the rest OT
    (08:00-20:00 = 3). A row whose cells are all clear and do not add up is a real mismatch on the paper: flagged, never corrected."""
    from tests.test_timeslip import row
    ok = kk_day(row("08:00", "20:00", ot="3"))
    assert ok["ot_check"] == {"ok": True, "expect": 3, "ot": 3, "words": ""} and ok["open"] == []
    bad = kk_day(row("08:00", "17:00", ot="3"))                                              # SB-KK0xx 13/12: 9 hours, OT 3 written
    assert bad["ot_check"] == {"ok": False, "expect": 0, "ot": 3, "words": "08:00–17:00 = 9 ชม. ควรได้ OT 0 แต่เขียน 3"}
    assert bad["open"] == [] and bad["cells"]["ot"]["value"] == "3"                          # the paper's figure stays; it is only said
    assert kk_day(row(n_in="20:00", n_out="08:00", ot="3"))["ot_check"]["ok"] is True         # a night crosses midnight
    assert kk_day(row("08:00", "20:00"))["ot_check"]["words"] == "08:00–20:00 = 12 ชม. ควรได้ OT 3 แต่ไม่ได้เขียน"
    assert kk_day(row("16:00", "01:00"))["ot_check"]["ok"] is True                           # 9 hours, no OT
    assert kk_day(row("08:00", "17:30", ot="1"))["ot_check"]["ok"] is True                   # half an hour over: 0 or 1 both pass
    # 2 แรง: both shifts on one date, no OT -- and a short second pair is the OT itself (08-17 then 21-23 = OT 2)
    assert kk_day(row("08:00", "17:00", "17:00", "08:00", remark="2 แรง", cls="double_shift"))["ot_check"]["ok"] is True
    assert kk_day(row("08:00", "17:00", "21:00", "23:00", ot="2"))["ot_check"]["ok"] is True
    assert kk_day(row("08:00", "17:00", "21:00", "23:00", ot="3"))["ot_check"]["ok"] is False
    # no verdict: a day off, one time alone, a cell still open, 2 แรง with OT written (no rule known), a site with no rule (สระบุรี)
    assert kk_day(row(off=True))["ot_check"] is None and kk_day(row("08:00", "", ot="3"))["ot_check"] is None
    assert kk_day(row("08:00", "17:00", "17:00", "08:00", ot="3"))["ot_check"] is None
    assert kk_day(row("08:00", "20:00", ot="3", crossed=["ot"]))["ot_check"] is None
    plain = {"rows": [{"day": 1, "a": row("08:00", "17:00", ot="3"), "b": row("08:00", "17:00", ot="3")}], "summary": {}, "edits": {}}
    assert next(d for d in ts.slip_days(plain, MONTH) if d["day"] == 1).get("ot_check") is None


def test_a_cell_the_two_reads_disagree_on_is_settled_by_the_rows_own_arithmetic():
    """Owner, 29 Dec 2026, on 08:00-18:00 with OT 1 shown for checking: "you should know better by subtracting the hour to cross check
    with ot?". When one cell of the row is unclear and only one of its readings fits the rest, that one is taken and not asked."""
    from tests.test_timeslip import row
    d = kk_day(row("08:00", "18:00", ot="1"), row("08:00", "16:00", ot="1"))                  # 18 or 16: only 18:00 gives OT 1
    assert d["open"] == [] and d["cells"]["d_out"]["value"] == "18:00" and d["cells"]["d_out"]["settled"] is True
    assert d["ot_check"]["ok"] is True
    d = kk_day(row("08:00", "20:00", ot="3"), row("08:00", "20:00", ot="8"))                  # the OT read 3 and 8
    assert d["open"] == [] and d["cells"]["ot"]["value"] == "3" and d["cells"]["ot"]["settled"] is True
    d = kk_day(row("08:00", "18:00", ot="1", unsure=["d_out"]))                               # both read 18:00, one was not sure: it fits
    assert d["open"] == [] and d["cells"]["d_out"]["settled"] is True
    d = kk_day(row("08:00", "20:00", ot="3"), row("08:00", "", ot="3"))                       # one read missed the cell
    assert d["open"] == [] and d["cells"]["d_out"]["value"] == "20:00"
    # not settled: neither reading fits, both fit, two cells with two ways that fit, a struck-through value (the red pen is not
    # overruled), no rule
    assert kk_day(row("08:00", "19:00", ot="1"), row("08:00", "16:00", ot="1"))["open"] == ["d_out"]
    assert kk_day(row("08:00", "17:30", ot="1"), row("08:00", "18:00", ot="1"))["open"] == ["d_out"]
    assert kk_day(row("08:00", "18:00", ot="1"), row("07:00", "17:00", ot="1"))["open"] == ["d_in", "d_out"]
    assert kk_day(row("08:00", "18:00", ot="1"), row("07:00", "16:00", ot="1"))["open"] == []      # two cells, one way: 08:00-18:00
    assert kk_day(row("08:00", "18:00", ot="1", crossed=["d_out"]), row("08:00", "16:00", ot="1"))["open"] == ["d_out"]
    plain = {"rows": [{"day": 1, "a": row("08:00", "18:00", ot="1"), "b": row("08:00", "16:00", ot="1")}], "summary": {}, "edits": {}}
    assert next(d for d in ts.slip_days(plain, MONTH) if d["day"] == 1)["open"] == ["d_out"]
    # his own value is never second-guessed
    assert kk_day(row("08:00", "18:00", ot="1"), row("08:00", "16:00", ot="1"), {"1.d_out": "16:00"})["cells"]["d_out"]["value"] == "16:00"


def test_the_rows_are_added_up_beside_the_box(db, monkeypatch):
    """Owner, 29 Dec 2026, on "จำนวนวันทำงาน 31 OT แถวรวม — OT ในสรุป 78": "this note should check if the total matches"."""
    from tests.test_timeslip import row
    sid = ts.month_view(MONTH, TODAY, KK)["id"]
    monkeypatch.setattr(ts, "_pages_of", lambda name, raw: [b"p1"])
    ts.add_scan(sid, [("x.pdf", b"%PDF-1")], "เจ้าของ", start_thread=False)
    rows = {26: row("08:00", "20:00", ot="3"), 27: row("08:00", "17:00", ot="3"), 1: row("08:00", "17:00", "17:00", "08:00"),
            2: row("08:00", "17:00", "21:00", "23:00", ot="2"), 3: row(n_in="20:00", n_out="08:00", ot="3")}
    a = hand("060", "สวรินทร์", total_days="6", total_ot_box="11")
    a["rows"] = rows
    b = {**a, "rows": {**rows, 3: row(n_in="19:00", n_out="07:00", ot="3")}}                    # two cells the reads disagree on
    monkeypatch.setattr(ts, "read_image", reads({b"p1": [(a, b)]}))
    ts.run_read(sid, [1])
    (s,) = ts.sheet_view(sid)["slips"]
    assert s["days"][1]["ot_check"]["ok"] is False                                           # the site's rule reached the stored slip
    t = s["totals"]
    assert (t["days"], t["box_days"], t["days_ok"]) == (6, 6, True)                          # 2 แรง = 2; the short second pair is OT, not a shift
    assert (t["ot"], t["box_ot"], t["ot_ok"], t["open"]) == (11, 11, True, 2)
    assert s["flags"] == ["วันที่ 27: 08:00–17:00 = 9 ชม. ควรได้ OT 0 แต่เขียน 3"]
    ts.update_slip(s["id"], {"day": 3, "field": "n_in", "value": "20:00"}, "เจ้าของ")
    ts.update_slip(s["id"], {"day": 3, "field": "n_out", "value": "08:00"}, "เจ้าของ")
    ts.update_slip(s["id"], {"sum": "total_ot_box", "value": "14"}, "เจ้าของ")
    again = ts.sheet_view(sid)["slips"][0]
    assert again["totals"]["ot_ok"] is False and again["totals"]["open"] == 0
    assert again["flags"] == ["วันที่ 27: 08:00–17:00 = 9 ชม. ควรได้ OT 0 แต่เขียน 3", "OT รวมจากตาราง 11 ชม. แต่ช่องสรุปเขียน 14"]
    assert again["checkable"]                                                                # red is said, it does not hold the slip
    ts.update_slip(s["id"], {"checked": True}, "เจ้าของ")
    from app import payroll
    w = payroll.slip_records({"got": ts.slips_for(MONTH, KK)})["by_code"]["SB-KK060"]
    assert w["counted"] == 6                                                                 # the pay page counts the same way


def test_with_no_box_figure_the_ot_is_held_against_the_papers_total_row():
    """The pay page takes the สรุป box's OT, else the รวม row's (payroll.slip_records): the page compares with the one pay will use."""
    from tests.test_timeslip import row
    r = row("08:00", "20:00", ot="3")
    box = {"total_days": "1", "total_ot_row": "4", "total_ot_box": ""}
    slip = {"rows": [{"day": 1, "a": r, "b": r}], "summary": {"a": box, "b": box}, "edits": {}, "_day_minutes": 540}
    t = ts.totals_view(slip, ts.slip_days(slip, MONTH))
    assert (t["ot"], t["box_ot"], t["ot_from"], t["ot_ok"]) == (3, 4, "row", False)
    assert ts.flags_of(slip, ts.slip_days(slip, MONTH)) == ["OT รวมจากตาราง 3 ชม. แต่แถวรวมเขียน 4"]
    slip["edits"] = {"sum.total_ot_box": "3"}
    t = ts.totals_view(slip, ts.slip_days(slip, MONTH))
    assert (t["box_ot"], t["ot_from"], t["ot_ok"]) == (3, "box", True)


def test_a_day_under_nine_hours_is_flagged_and_never_settled_by_the_arithmetic():
    """SB-KK058, 06/12/2026: 08:00-14:00 counted as a day. Six hours "fit" OT 0 like any short day would: no proof of the time."""
    from tests.test_timeslip import row
    d = kk_day(row("08:00", "14:00"))
    assert d["ot_check"]["ok"] is False and d["ot_check"]["words"] == "08:00–14:00 = 6 ชม. ไม่ถึง 9 ชม. ของหนึ่งวัน"
    assert kk_day(row("08:00", "16:45"))["ot_check"]["ok"] is True                       # a quarter of an hour is not a short day
    assert kk_day(row("08:00", "14:00", unsure=("d_out",)))["open"] == ["d_out"]


def test_two_unclear_cells_are_settled_only_when_one_reading_of_the_row_fits():
    from tests.test_timeslip import row
    d = kk_day(row(n_in="16:00", n_out="01:00", unsure=("n_in", "n_out")))               # SB-KK050 16/12: both reads the same, not sure
    assert d["open"] == [] and d["cells"]["n_in"]["settled"] and d["cells"]["n_out"]["settled"]
    # SB-KK037 14/12: 08:04 and 08:00 both give OT 3 -- two readings fit, he looks
    assert kk_day(row(n_in="20:00", n_out="08:04", ot="3"), row(n_in="20:00", n_out="08:00", ot="3"))["open"] == ["n_out"]
    assert kk_day(row("08:00", "20:00", ot="3", unsure=("d_in", "d_out", "ot")))["open"] == ["d_in", "d_out", "ot"]   # three: not guessed


def test_a_note_both_reads_saw_in_the_box_is_marked_as_one():
    box = {"total_days": "28", "total_ot_row": "", "total_ot_box": "61", "remark_box": "ไปเป็นเด็กรถ CP 4 เที่ยว 200 บาท"}
    slip = {"id": 1, "rows": [], "summary": {"a": box, "b": {**box, "remark_box": "ไปเป็นเด็กรถ CP 4 เที่ยว 200 บาท."}}, "edits": {}}
    assert ts.sum_view(slip)["remark"] == {"value": "ไปเป็นเด็กรถ CP 4 เที่ยว 200 บาท", "sure": True, "both": True}
    slip["summary"]["a"] = {**box, "remark_box": ""}
    assert ts.sum_view(slip)["remark"]["both"] is False                                       # a signature one read took for a note
    assert ts.plain_slip({**slip, "summary": {"a": box, "b": box}}, MONTH, {})["summary"]["remark_both"] is True


def test_a_box_figure_the_two_reads_disagree_on_is_asked_where_pay_takes_the_box():
    """SB-KK055, Dec 2026: the days box says 28 with a struck-out 27 beside it; one read took each. แก่งคอย is paid the box, so the
    slip is not checked until he types the figure (สระบุรี's box is information only: not asked there)."""
    from tests.test_timeslip import row
    r = row("08:00", "17:00")
    a = {"total_days": "28", "total_ot_row": "", "total_ot_box": "61"}
    slip = {"id": 1, "state": "read", "employee_id": "e1", "match": "code", "variant": "shift12", "rows": [{"day": 1, "a": r, "b": r}],
            "summary": {"a": a, "b": {**a, "total_days": "27"}}, "edits": {}, "_day_minutes": 540, "_box_pays": True}
    days = ts.slip_days(slip, MONTH)
    assert ts.BOX_TODO in ts.problems(slip, days)
    assert ts.BOX_TODO not in ts.problems({**slip, "_box_pays": False}, days)
    assert ts.BOX_TODO not in ts.problems({**slip, "edits": {"sum.total_days": "28"}}, days)
    assert ts.site(KK).get("box_pays") is True and not ts.site(ts.BRANCH).get("box_pays")


def test_the_box_gives_what_each_read_saw():
    """SB-KK055: 27 and 28 read for the days box -- the page offers both as one press."""
    a = {"total_days": "27", "total_ot_row": "", "total_ot_box": "61"}
    v = ts.sum_view({"summary": {"a": a, "b": {**a, "total_days": "28"}}, "edits": {}})
    assert v["total_days"] == {"value": "27", "sure": False, "a": "27", "b": "28"} and v["total_ot_box"]["sure"] is True
    assert ts.sum_view({"summary": {"a": a, "b": a}, "edits": {"sum.total_days": "28"}})["total_days"] == {"value": "28", "sure": True, "a": "27", "b": "27"}


def test_a_day_he_types_times_into_counts_though_the_paper_marks_it_off():
    """SB-KK055, 07/12/2026: the row holds dashes (he was out as เด็กรถ CP that day, the box's note says so) and the owner typed
    08:00-17:00 into it: "i added a manual day on the 7th bc of the note. so total 28 days" -- the rows' sum must count it."""
    from tests.test_timeslip import row
    dash = row("–", "–", ot="–", off=True)
    d = kk_day(dash, edits={"1.d_in": "08:00", "1.d_out": "17:00"})
    assert d["status"] == "written" and d["remark_class"] == "none" and d["open"] == [] and d["ot_check"]["ok"] is True
    slip = {"rows": [{"day": 1, "a": dash, "b": dash}], "summary": {}, "edits": {"1.d_in": "08:00", "1.d_out": "17:00"}, "_day_minutes": 540}
    assert ts.totals_view(slip, ts.slip_days(slip, MONTH))["days"] == 1
    assert kk_day(dash)["status"] == "off"                                                # untouched: still a day off


def test_the_remark_column_is_one_of_three_states_taken_from_the_times():
    """Owner, 29 Dec 2026, on SB-KK037 01/12 showing "ต่อกะ" where the paper says 2 แรง: "you trying to read it makes it so that the
    field is almost never correct ... could you write so i know you know its 2 shifts" / "its either they didnt come they came or
    they worked two shifts". At แก่งคอย the day says its own state (off | came | two) from the times; the handwriting in หมายเหตุ is
    never asked. Another note a read saw (เริ่มวันแรก) is only a quiet hint to look at the photo."""
    from tests.test_timeslip import row
    two = ("08:00", "17:00", "17:00", "08:00")
    d = kk_day(row(*two, remark="ต่อกะ", cls="double_shift"), row(*two, remark="2กะ", cls="other"))
    assert (d["state"], d["double"], d["open"], d["hint"]) == ("two", True, [], "")
    assert kk_day(row(*two, remark="2 แถว", cls="other", unsure=("remark",)))["open"] == []
    assert [kk_day(row(*two, remark=t, cls=c))["hint"] for t, c in (("ควบ", "double_shift"), ("ควบกะ", "other"), ("2 เที่ยว", "truck"))] == ["", "", ""]
    d = kk_day(row("08:00", "20:00", ot="3", remark="(เริ่มวันแรก)", cls="other", unsure=("remark",)))
    assert (d["state"], d["open"], d["hint"]) == ("came", [], "(เริ่มวันแรก)")
    assert (kk_day(row("08:00", "17:00", "21:00", "23:00", ot="2"))["state"], kk_day(row("08:00", "17:00", "21:00", "23:00", ot="2"))["double"]) == ("came", False)
    d = kk_day(row(remark="หยุด", cls="off"), row(remark="หยุด หยุด", cls="other", off=True))
    assert (d["state"], d["status"], d["open"], d["hint"]) == ("off", "off", [], "")
    assert kk_day(row("08:00", "17:00", remark="2 แรง", cls="double_shift"))["hint"] == "2 แรง"        # says two shifts, the times show one
    assert kk_day(row())["state"] == ""
    # a row with times that one read calls a day off: the day's count hangs on it -- still asked
    assert kk_day(row("08:00", "17:00", off=True), row("08:00", "17:00"))["open"] == ["remark"]
    plain = {"rows": [{"day": 1, "a": row(*two, remark="ลา", cls="leave"), "b": row(*two, remark="2 แรง", cls="double_shift")}], "summary": {}, "edits": {}}
    d = next(x for x in ts.slip_days(plain, MONTH) if x["day"] == 1)
    assert d.get("state") is None and d["open"] == ["remark"]                                    # สระบุรี: the remark is used, asked as before


def test_a_shift_cannot_start_and_end_at_the_same_time(db, monkeypatch):
    """SB-KK030, 17-19/12/2026: written 08:00 to 08:00 with OT 3 (8 pm written as 08:00). The owner confirmed the cells and the row
    showed nothing: "I thought we do 24 hr base" / "dont have a button its fine just block it its a bad mistake for the bk to make".
    Such a pair stays to be corrected even after it was confirmed, cannot be saved or confirmed, and holds the slip's check."""
    from tests.test_timeslip import row
    same = row("08:00", "08:00", ot="3")
    d = kk_day(same, edits={"1.d_in": "08:00", "1.d_out": "08:00"})                       # what he had saved
    assert d["open"] == ["d_in", "d_out"] and d["cells"]["d_out"]["why"] == ts.SAME_TIME
    assert kk_day(same, edits={"1.d_out": "20:00"})["open"] == []
    sid = ts.month_view(MONTH, TODAY, KK)["id"]
    monkeypatch.setattr(ts, "_pages_of", lambda name, raw: [b"p1"])
    ts.add_scan(sid, [("x.pdf", b"%PDF-1")], "เจ้าของ", start_thread=False)
    a = hand("060", "สวรินทร์", total_days="1", total_ot_box="3")
    a["rows"] = {26: row("08:00", "20:00", ot="3")}
    monkeypatch.setattr(ts, "read_image", reads({b"p1": [(a, a)]}))
    ts.run_read(sid, [1])
    (s,) = ts.sheet_view(sid)["slips"]
    with pytest.raises(ts.TimeslipError, match="เวลาเดียวกัน"):
        ts.update_slip(s["id"], {"day": 26, "field": "d_out", "value": "08:00"}, "เจ้าของ")
    ts.update_slip(s["id"], {"day": 26, "field": "d_out", "value": "19:00"}, "เจ้าของ")     # any other time is his to give
    with pytest.raises(ts.TimeslipError, match="เวลาเดียวกัน"):
        ts.update_slip(s["id"], {"day": 26, "field": "d_in", "value": "19:00"}, "เจ้าของ")
