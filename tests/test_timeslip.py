"""ใบลงเวลา (app/timeslip.py, owner 7 Dec 2026): the cells as written, the two reads per cell, who a slip is, one person twice, the period,
the roll call, the locate-then-crop read with a fake model, the bookkeeper's fixes and the checked slips the timetable gets -- the pure
rules with literal reads, the flows over a small in-memory database."""
import re
from datetime import date, datetime, timedelta, timezone
from io import BytesIO

import pytest

from app import supabase
from app import timeslip as ts

TODAY = date(2026, 12, 7)
MONTH = "2026-12"                                     # 26/11/2026 - 25/12/2026


def row(d_in="", d_out="", n_in="", n_out="", ot="", remark="", cls="none", off=False, unsure=(), crossed=()):
    return {"d_in": d_in, "d_out": d_out, "n_in": n_in, "n_out": n_out, "ot": ot, "remark": remark, "remark_class": cls, "off": off,
            "unsure": list(unsure), "crossed": list(crossed)}


def rd(rows=None, **kw):
    """One read of a slip as one_read / merge_parts keep it."""
    out = {"quality": "ok", "variant": "day_night", "code_printed": "FR024", "code_written": "", "name_printed": "โซอู ( Mr. TIN CHO OO )",
           "period_from": "พ.ย.", "period_to": "ธ.ค.", "period_year": "2569", "total_days": "", "total_ot_row": "", "total_ot_box": "",
           "remark_box": "", "rows": dict(rows or {}), "unread_days": []}
    out.update(kw)
    return out


def emp(code, name=None, **kw):
    return {"id": f"id-{code}", "code": code, "full_name": name or f"คน {code}", "prefix": "", "branch": "สระบุรี", "position": "ผลิต",
            "status": "active", "start_date": None, "end_date": None, "pay_group": "company", **kw}


EMPLOYEES = [emp("SB-FR024", "โซอู ( Mr. TIN CHO OO )"), emp("SB-FR025", "แทะจอ"), emp("SB-FR026", "ตะอู"),
             emp("SB-FR030", "สมชาย ลาออก", status="resigned", end_date="2026-11-20"),
             emp("SB-FR031", "สมหญิง ออกกลางเดือน", status="resigned", end_date="2026-12-10"),
             emp("SB-FR040", "ช่างใหญ่", position="ช่าง"), emp("SB-PD001", "ทวาย", position="พนักงานขับรถสาย"),
             emp("SB-KK010", "แก่งคอย", branch="แก่งคอย")]


# --------------------------------------------------------------------------------------------- the cells as written
def test_codes_on_the_slip_become_sb_codes():
    assert ts.slip_code("FR024") == "SB-FR024" and ts.slip_code("fr 24") == "SB-FR024" and ts.slip_code("FR-024") == "SB-FR024"
    assert ts.slip_code("SB-FR024") == "SB-FR024" and ts.slip_code("KK7") == "SB-KK007" and ts.slip_code("FR๐๒๔") == "SB-FR024"
    assert ts.slip_code("") is None and ts.slip_code("โซอู") is None


def test_times_as_written_myanmar_and_thai_digits():
    for written, want in (("7.00", "07:00"), ("07:00", "07:00"), ("7", "07:00"), ("0800", "08:00"), ("19.30", "19:30"), ("8.00 น.", "08:00"),
                          ("၀၇:၀၀", "07:00"), ("၁၉.၃၀", "19:30"), ("๒๐.๐๐", "20:00"), ("24.00", "00:00"), ("", ""), ("–", "–"), ("-", "–")):
        assert ts.norm_time(written) == (want, True), written
    for bad in ("7.3", "25:00", "✓", "7-19", "〃", "12:61"):
        assert ts.norm_time(bad)[1] is False, bad
    assert ts.norm_ot("2") == ("2", True) and ts.norm_ot("๓ ชม.") == ("3", True) and ts.norm_ot("") == ("", True) and ts.norm_ot("–") == ("", True)
    assert ts.norm_ot("1.5")[1] is False and ts.norm_ot("13")[1] is False                 # owner, 7 Dec 2026: whole hours, at most 12
    assert ts.norm_count("26 วัน") == ("26", True) and ts.norm_count("abc")[1] is False


def test_row_dates_of_a_february_period():
    assert ts.row_date(26, MONTH) == date(2026, 11, 26) and ts.row_date(25, MONTH) == date(2026, 12, 25) and ts.row_date(31, "2027-01") == date(2026, 12, 31)
    # 2027-03 runs 26/02/2027 - 25/03/2027: rows 29, 30, 31 have no date
    assert ts.row_date(28, "2027-03") == date(2027, 2, 28)
    assert [ts.row_date(d, "2027-03") for d in (29, 30, 31)] == [None, None, None]
    assert ts.row_date(0, MONTH) is None and ts.row_date("x", MONTH) is None
    days = ts.slip_days({"rows": [], "summary": {}, "edits": {}}, "2027-03")
    assert len(days) == 28 and days[0]["date"] == "2027-02-26" and days[-1]["date"] == "2027-03-25"
    # something written on 30 (no such day): never sure, and the bookkeeper can only clear it
    s = {"rows": [{"day": 30, "a": row("07:00", "19:00"), "b": row("07:00", "19:00")}], "summary": {}, "edits": {}}
    d30 = next(d for d in ts.slip_days(s, "2027-03") if d["day"] == 30)
    assert d30["date"] is None and d30["open"]
    with pytest.raises(ts.TimeslipError, match="ไม่มีในรอบ"):
        ts.slip_changes(s, {"day": 30, "field": "d_in", "value": "07:00"}, "2027-03", [])
    assert ts.slip_changes(s, {"day": 30, "blank": True}, "2027-03", [])["edits"] == {"30.blank": True}


def test_the_period_holds_only_a_month_that_clearly_differs():
    assert ts.period_problem("พ.ย.", "ธ.ค.", "2569", MONTH) is None
    assert ts.period_problem("พฤศจิกายน", "ธันวาคม", "69", MONTH) is None
    assert ts.period_problem("", "", "", MONTH) is None and ts.period_problem("??", "ธ ค", "", MONTH) is None
    assert ts.period_problem("11", "12", "2026", MONTH) is None
    assert "ต.ค." in ts.period_problem("ก.ย.", "ต.ค.", "2569", MONTH)
    assert "2569" in ts.period_problem("พ.ย.", "ธ.ค.", "2569", "2027-12")                 # last year's slip on this year's sheet: held
    # a year from before there were any slips (the first were handed out for ธ.ค. 2569) is a 9 read as a 7, or written wrong -- never
    # another period's slip (owner, 29 Dec 2026, on a slip held for "พ.ศ. 2567": "the number 7 and 9 are similar this is this year's")
    assert ts.period_problem("พ.ย.", "ธ.ค.", "2567", MONTH) is None and ts.period_problem("พ.ย.", "ธ.ค.", "2568", MONTH) is None
    assert ts.period_problem("พ.ย.", "ธ.ค.", "2519", MONTH) is None and "2570" in ts.period_problem("พ.ย.", "ธ.ค.", "2570", MONTH)
    assert ts.period_problem("ธ.ค.", "ม.ค.", "2570", "2027-01") is None and ts.period_problem("ธ.ค.", "ม.ค.", "2569", "2027-01") is None
    assert ts.month_num("Dec") == 12 and ts.month_num("ธค") == 12 and ts.year_num("2569") == 2026 and ts.year_num("๒๕๖๙") == 2026
    assert ts.period_label(MONTH) == "รอบ 26 พฤศจิกายน ถึง 25 ธันวาคม พ.ศ. 2569"


def test_first_month_and_months_ahead():
    assert ts.check_month("", TODAY) == MONTH and ts.check_month("2027-01", TODAY) == "2027-01"
    with pytest.raises(ts.TimeslipError, match="ธันวาคม 2569"):
        ts.check_month("2026-11", TODAY)
    for bad in ("2027-02", "2026-13", "x"):
        with pytest.raises(ts.TimeslipError):
            ts.check_month(bad, TODAY)


# --------------------------------------------------------------------------------------------- per-cell sure
def one(a, b, edits=None, unread=False):
    return ts.cell_view({"day": 1, "a": a, "b": b}, edits or {}, unread, MONTH)


def test_a_cell_is_sure_only_when_both_reads_agree_and_nothing_is_flagged():
    v = one(row("7.00", "19:00", ot="2"), row("07:00", "19.00", ot="2"))
    assert v["status"] == "written" and v["open"] == [] and v["cells"]["d_in"]["value"] == "07:00" and v["date"] == "2026-12-01"
    v = one(row("7.00", "19:00"), row("1.00", "19:00"))                                   # 7 or 1: the reads differ
    assert v["open"] == ["d_in"] and v["cells"]["d_in"]["why"] == "อ่านสองครั้งไม่ตรงกัน" and v["cells"]["d_in"]["b"] == "01:00"
    v = one(row("7.00", "19:00", unsure=["d_out"]), row("7.00", "19:00"))
    assert v["open"] == ["d_out"]
    v = one(row("7.00", "19:00", crossed=["d_in"]), row("7.00", "19:00"))
    assert v["open"] == ["d_in"]
    v = one(row("✓", "19:00"), row("✓", "19:00"))                                         # agree, but not a time
    assert v["open"] == ["d_in"] and v["cells"]["d_in"]["why"] == "อ่านค่าไม่ได้"
    v = one(row("7.00", "19:00"), None)                                                    # the second read did not see the row
    assert set(v["open"]) == {"d_in", "d_out"}


def test_a_night_crosses_midnight_but_an_odd_length_is_checked():
    assert one(row(n_in="19:00", n_out="07:00"), row(n_in="19:00", n_out="07:00"))["open"] == []
    assert one(row("00:00", "12:00"), row("00:00", "12:00"))["open"] == []                 # the midnight crew
    v = one(row("08:00", "07:00"), row("08:00", "07:00"))                                  # 23 hours: out before in on a day shift
    assert v["open"] == ["d_in", "d_out"] and "ผิดปกติ" in v["cells"]["d_in"]["why"]
    assert one(row("07:00", "09:00"), row("07:00", "09:00"))["open"] == ["d_in", "d_out"]  # 2 hours
    assert one(row("07:00", ""), row("07:00", ""))["open"] == []                           # one time written: nothing to measure


def test_remarks_in_any_language_and_a_marked_off_day():
    v = one(row(remark="ลาป่วย", cls="leave_sick"), row(remark="ลาป่วย", cls="leave_sick"))
    assert v["remark_class"] == "leave_sick" and v["status"] == "written" and v["open"] == []
    v = one(row(remark="ဖျားနာ", cls="leave_sick"), row(remark="ဖျား", cls="leave_sick"))   # Burmese, worded a little differently: same class
    assert v["open"] == [] and v["cells"]["remark"]["value"] == "ဖျားနာ"
    assert one(row(remark="ลา", cls="leave"), row(remark="ลา", cls="other"))["open"] == ["remark"]
    assert one(row(off=True), row(off=True))["status"] == "off"
    assert one(row("–", "–"), row("–", "–"))["status"] == "off"                            # a dash is marked off, not blank
    assert one(row(), row())["status"] == "blank"


def test_a_bad_photo_is_not_read_never_blank():
    v = one(None, None, unread=True)
    assert v["status"] == "unread" and set(v["open"]) == set(ts.FIELDS)
    slip = {"rows": [], "summary": {"unread_days": [1, 2]}, "edits": {}}
    days = {d["day"]: d for d in ts.slip_days(slip, MONTH)}
    assert days[1]["status"] == "unread" and days[2]["status"] == "unread" and days[3]["status"] == "blank"
    # she reads it herself from the photo: blank, or typed
    slip["edits"] = {"1.blank": True, "2.d_in": "07:00"}
    days = {d["day"]: d for d in ts.slip_days(slip, MONTH)}
    assert days[1]["status"] == "blank" and days[1]["open"] == []
    # one cell typed: the rest of a row nobody could read stays hers to fill, never a sure blank (an in-time alone is not a day)
    assert days[2]["status"] == "written" and days[2]["open"] == ["d_out", "n_in", "n_out", "ot", "remark"]
    slip["edits"]["2.d_out"] = "19:00"
    slip["edits"] = ts.slip_changes(slip, {"day": 2, "rest": True}, MONTH, EMPLOYEES)["edits"]          # ที่เหลือว่าง
    days = {d["day"]: d for d in ts.slip_days(slip, MONTH)}
    assert days[2]["status"] == "written" and days[2]["open"] == [] and days[2]["cells"]["d_in"]["value"] == "07:00"
    assert days[2]["cells"]["d_out"]["value"] == "19:00" and days[2]["cells"]["n_in"]["value"] == "" and days[2]["remark_class"] == "none"


def test_a_remark_whose_class_the_reads_differ_on_keeps_its_meaning_when_confirmed():
    sick = row(remark="နေမကောင်း", cls="leave_sick")
    v = one(sick, {**sick, "remark_class": "leave"})
    assert v["open"] == ["remark"]
    assert one(sick, {**sick, "remark_class": "leave"}, edits={"1.remark": "နေမကောင်း"})["remark_class"] == "leave"   # ✓: still leave
    assert one(sick, {**sick, "remark_class": "none"}, edits={"1.remark": "နေမကောင်း"})["remark_class"] == "leave_sick"
    assert one(sick, {**sick, "remark_class": "late"}, edits={"1.remark": "နေမကောင်း"})["remark_class"] == "other"
    picked = one(sick, {**sick, "remark_class": "late"}, edits={"1.remark_class": "leave_sick"})                    # she picks it
    assert picked["remark_class"] == "leave_sick" and picked["open"] == []


def test_her_value_wins_over_both_reads():
    v = one(row("7.00", "19:00"), row("1.00", "19:00"), edits={"1.d_in": "07:00"})
    assert v["open"] == [] and v["cells"]["d_in"] == {"value": "07:00", "sure": True, "why": None, "a": "07:00", "b": "01:00", "edited": True}


def test_combine_flags_a_retake_and_uniform_rows():
    good = {d: row("07:00", "19:00") for d in (1, 2, 3, 4, 5, 6)}
    slip = ts.combine(rd(good), rd(good), MONTH)
    assert slip["uniform"] is True and slip["summary"]["retake"] is False and slip["variant"] == "day_night"
    assert [r["day"] for r in slip["rows"]] == [1, 2, 3, 4, 5, 6] and slip["rows"][0]["date"] == "2026-12-01"
    assert slip["code_read"] == "FR024" and "ธ.ค." in slip["period_text"]
    other = {d: row("08:00", "20:00") for d in (1, 2, 3, 4, 5, 6)}                        # every cell differs: ถ่ายใหม่
    assert ts.combine(rd(good), rd(other), MONTH)["summary"]["retake"] is True
    varied = {**good, 6: row("07:30", "19:10")}
    assert ts.combine(rd(varied), rd(varied), MONTH)["uniform"] is False
    cut = ts.combine(rd(good, quality="cut_off", unread_days=[10, 11]), rd(good), MONTH)
    assert cut["summary"]["unread_days"] == [10, 11] and cut["summary"]["retake"] is True
    assert ts.combine(rd(good), None, MONTH)["summary"]["unread_days"] == ts.DAY_ORDER      # no second read: nothing can be sure
    assert ts.combine(rd(good, variant="shift12"), rd(good, variant="day_night"), MONTH)["variant"] == "unknown"
    assert ts.combine(rd(good, variant="unknown"), rd(good, variant="shift12"), MONTH)["variant"] == "shift12"


# --------------------------------------------------------------------------------------------- who is it
def test_identify_by_code_cross_checked_with_the_name():
    who = ts.identify(rd(), EMPLOYEES, MONTH)
    assert who == {"employee_id": "id-SB-FR024", "match": "code", "why": None, "held": None}
    assert ts.identify(rd(name_printed="โซอู"), EMPLOYEES, MONTH)["match"] == "code"
    # a code and a name of two people: never guessed
    who = ts.identify(rd(name_printed="แทะจอ"), EMPLOYEES, MONTH)
    assert who["match"] == "none" and who["employee_id"] is None and "SB-FR025" in who["why"]
    who = ts.identify(rd(code_written="FR025"), EMPLOYEES, MONTH)                          # written over the printed one
    assert who["match"] == "none" and "ไม่ตรงกับที่พิมพ์" in who["why"]
    assert ts.identify(rd(code_printed_b="FR021"), EMPLOYEES, MONTH)["why"] == "อ่านรหัสสองครั้งได้ไม่ตรงกัน"
    assert "ไม่พบรหัส SB-FR099" in ts.identify(rd(code_printed="FR099", name_printed=""), EMPLOYEES, MONTH)["why"]
    assert "ลาออกแล้ว" in ts.identify(rd(code_printed="FR030", name_printed="สมชาย"), EMPLOYEES, MONTH)["why"]
    assert ts.identify(rd(code_printed="FR031", name_printed="สมหญิง"), EMPLOYEES, MONTH)["match"] == "code"   # leaving inside the month
    held = ts.identify(rd(code_printed="KK010", name_printed=""), EMPLOYEES, MONTH)
    assert held["held"] == ts.NOT_HERE and held["employee_id"] == "id-SB-KK010"
    assert ts.identify(rd(code_printed="SB-PD001", name_printed="ทวาย"), EMPLOYEES, MONTH)["held"] == ts.NOT_HERE


def test_a_name_alone_is_only_a_suggestion():
    who = ts.identify(rd(code_printed="", name_printed="นาย แทะจอ"), EMPLOYEES, MONTH)    # a blank slip, the name handwritten
    assert who["match"] == "name" and who["employee_id"] == "id-SB-FR025"
    assert ts.identify(rd(code_printed="", name_printed="ใครไม่รู้"), EMPLOYEES, MONTH)["match"] == "none"
    assert ts.identify(rd(code_printed="", name_printed=""), EMPLOYEES, MONTH)["why"] == "ไม่มีรหัสและชื่อ"
    s = {"id": 1, "state": "read", "match": "name", "summary": {}, "rows": [], "edits": {}}
    assert ts.problems(s, ts.slip_days(s, MONTH)) == ["จับคู่จากชื่อเท่านั้น — ยืนยันคน"]


def test_placed_holds_a_wrong_month_or_an_unknown_form():
    who = ts.identify(rd(), EMPLOYEES, MONTH)
    assert ts.placed(ts.combine(rd(), rd(), MONTH), who, MONTH)["state"] == "read"
    late = ts.placed(ts.combine(rd(period_from="ก.ย.", period_to="ต.ค."), rd(), MONTH), who, MONTH)
    assert late["state"] == "held" and "ต.ค." in late["summary"]["held"]
    odd = ts.placed(ts.combine(rd(variant="unknown"), rd(variant="unknown"), MONTH), who, MONTH)
    assert odd["state"] == "held" and "หัวตาราง" in odd["summary"]["held"]
    kk = ts.placed(ts.combine(rd(), rd(), MONTH), ts.identify(rd(code_printed="KK010", name_printed=""), EMPLOYEES, MONTH), MONTH)
    assert kk["state"] == "held" and kk["summary"]["held"] == ts.NOT_HERE


# --------------------------------------------------------------------------------------------- one person twice
def slip(i, rows, eid="id-SB-FR024", state="read", **summary):
    return {"id": i, "employee_id": eid, "match": "code", "state": state, "rows": [{"day": d, "a": r, "b": r} for d, r in rows.items()],
            "edits": {}, "summary": dict(summary)}


def test_twin_kept_once_clash_held_and_a_new_photo_replaces():
    a = {1: row("07:00", "19:00"), 2: row("07:00", "19:00")}
    b = {1: row("07:00", "19:00"), 2: row("07:00", "20:00")}
    got = dict(ts.resolve([slip(1, a), slip(2, a)], MONTH))
    assert got == {2: {"state": "twin", "summary": {"twin_of": 1}}}
    got = dict(ts.resolve([slip(1, a), slip(2, b)], MONTH))
    assert got[1]["state"] == "clash" and got[2]["state"] == "clash"
    # the photo sent for ถ่ายใหม่ takes the old one's place, her fixes kept -- not a clash
    old = {**slip(1, a, retake=True), "edits": {"1.d_in": "07:00"}}
    got = dict(ts.resolve([old, slip(2, b, replaces=1)], MONTH))
    assert got[1] == {"state": "replaced"} and got[2]["edits"] == {"1.d_in": "07:00"}
    # a bad photo and a good one of the same person, no link: the bad one is set aside
    got = dict(ts.resolve([slip(1, a, unread_days=[3]), slip(2, b)], MONTH))
    assert got == {1: {"state": "replaced"}, 2: {"edits": {}}}
    # a clash left alone again goes back to read; other people and held slips are not touched
    got = dict(ts.resolve([slip(1, a, state="clash"), slip(2, a, eid="id-SB-FR025"), slip(3, a, state="held")], MONTH))
    assert got == {1: {"state": "read"}}


# --------------------------------------------------------------------------------------------- the model's reads put together
def test_merge_parts_takes_each_row_from_its_own_part():
    top = {"quality": "ok", "visible": "top", "variant": "day_night", "code_printed": "FR024", "name_printed": "โซอู",
           "rows": [{"day": 26, **row("07:00", "19:00")}, {"day": 9, **row("07:00", "19:00")}, {"day": 10, **row("07:00", "18:00")}]}
    bottom = {"quality": "ok", "visible": "bottom", "variant": "unknown", "total_days": "26", "total_ot_box": "4",
              "rows": [{"day": 9, **row("08:00", "20:00")}, {"day": 10, **row("07:00", "19:00")}, {"day": 25, **row("07:00", "19:00")}]}
    a = ts.merge_parts(top, bottom)
    assert a["rows"][9]["d_in"] == "07:00" and a["rows"][10]["d_out"] == "19:00" and set(a["rows"]) == {26, 9, 10, 25}
    assert a["code_printed"] == "FR024" and a["total_days"] == "26" and a["variant"] == "day_night" and a["unread_days"] == []
    blurred = ts.merge_parts(top, {**bottom, "quality": "blurry"})
    assert blurred["unread_days"] == list(range(10, 26)) and blurred["quality"] == "blurry"
    assert ts.merge_parts(None, bottom)["unread_days"] == [26, 27, 28, 29, 30, 31] + list(range(1, 10))


def page_image(w=1200, h=1700, color=(255, 255, 255)):
    from PIL import Image
    buf = BytesIO()
    Image.new("RGB", (w, h), color).save(buf, "JPEG")
    return buf.getvalue()


def test_crop_and_fit_stay_inside_what_the_model_takes():
    from PIL import Image
    big = Image.new("RGB", (4000, 3000), (255, 255, 255))
    f = ts.fit(big)
    assert max(f.size) <= ts.MAX_SIDE and f.size[0] * f.size[1] <= ts.MAX_PIXELS
    assert ts.fit(Image.new("RGB", (800, 600))).size == (800, 600)                       # never enlarged
    slip_box = {"x0": 0, "y0": 0, "x1": 500, "y1": 1000, "rotation": "0"}
    c = ts.crop(big, slip_box)
    assert c.size[0] == int(520 * 4000 / 1000) and c.size[1] == 3000                      # 4% wider, clamped at the edges
    side = ts.crop(big, {**slip_box, "rotation": "90"})
    assert side.size == (c.size[1], c.size[0])                                            # turned upright
    top, bottom = ts.part(c, ts.TOP_PART), ts.part(c, ts.BOTTOM_PART)
    assert top.size[1] + bottom.size[1] > c.size[1]                                       # the two parts overlap


class FakeModel:
    """_ask replaced: answers by the prompt, counts the calls and the image sizes it was given."""

    def __init__(self, locate=None, part_top=None, part_bottom=None, columns=None, page=None, fail_locate=False):
        self.locate, self.part_top, self.part_bottom, self.columns, self.page = locate, part_top, part_bottom, columns, page
        self.fail_locate = fail_locate
        self.calls = []

    def __call__(self, jpeg, prompt, schema, ask):
        from PIL import Image
        size = Image.open(BytesIO(jpeg)).size
        assert max(size) <= ts.MAX_SIDE and size[0] * size[1] <= ts.MAX_PIXELS
        self.calls.append((prompt[-40:], ask, size))
        self.prompts = getattr(self, "prompts", []) + [prompt]
        usage = {"input_tokens": 1000, "output_tokens": 100, "calls": 1}
        if prompt == ts.PROMPT_LOCATE:
            if self.fail_locate:
                raise RuntimeError("down")
            return self.locate, usage
        if prompt == ts.PROMPT_PART:
            return {"slips": [self.part_top if "top part" in ask else self.part_bottom]}, usage
        if prompt == ts.PROMPT_COLUMNS:
            return {"slips": [self.columns]}, usage
        return self.page, usage


def model_slip(rows, **kw):
    out = {"quality": "ok", "visible": "whole", "variant": "day_night", "code_printed": "FR024", "code_written": "", "name_printed": "โซอู",
           "period_from": "พ.ย.", "period_to": "ธ.ค.", "period_year": "2569", "total_days": "", "total_ot_row": "", "total_ot_box": "",
           "remark_box": "", "rows": [{"day": d, **r} for d, r in rows.items()]}
    out.update(kw)
    return out


def test_read_image_locates_each_slip_then_reads_it_twice_differently(monkeypatch):
    rows = {26: row("07:00", "19:00"), 12: row("07:00", "19:00")}
    fake = FakeModel(locate={"page": "slips", "slips": [
                         {"x0": 520, "y0": 0, "x1": 1000, "y1": 1000, "rotation": "0", "code": "FR025", "name": "", "whole": True},
                         {"x0": 0, "y0": 0, "x1": 480, "y1": 1000, "rotation": "0", "code": "FR024", "name": "", "whole": False}]},
                     part_top=model_slip({26: rows[26]}, visible="top"), part_bottom=model_slip({12: rows[12]}, visible="bottom"),
                     columns=model_slip(rows))
    monkeypatch.setattr(ts, "_ask", fake)
    got = ts.read_image(page_image(3000, 4200))
    assert got["located"] and len(got["slips"]) == 2 and got["usage"] == {"input_tokens": 7000, "output_tokens": 700, "calls": 7}
    first, second = got["slips"]
    assert first["box"]["x0"] == 0 and first["pos"] == 0                                 # left to right
    assert first["a"]["unread_days"] == ts.DAY_ORDER                                      # part of it outside the photo: not read
    assert second["a"]["rows"][26]["d_in"] == "07:00" and second["a"]["rows"][12]["d_out"] == "19:00" and second["a"]["unread_days"] == []
    assert set(second["b"]["rows"]) == {26, 12}
    parts = [c for c in fake.calls if "part" in c[1]]
    whole = [c for c in fake.calls if "column by column" in c[1]]
    assert len(parts) == 4 and len(whole) == 2 and parts[0][2] != whole[0][2]              # read B is another image, not the same call twice


def test_read_image_falls_back_to_the_whole_image(monkeypatch):
    slips = [model_slip({1: row("07:00", "19:00")}, code_printed="FR024"), model_slip({1: row("19:00", "07:00")}, code_printed="FR025")]
    fake = FakeModel(fail_locate=True, page={"slips": slips})
    monkeypatch.setattr(ts, "_ask", fake)
    got = ts.read_image(page_image())
    assert not got["located"] and [s["a"]["code_printed"] for s in got["slips"]] == ["FR024", "FR025"]
    assert got["slips"][1]["b"]["code_printed"] == "FR025"
    # the second read of a whole image is told to return every slip, column by column -- never "that one slip"
    assert sorted(fake.prompts[1:]) == sorted([ts.PROMPT_PAGE, ts.PROMPT_PAGE_COLUMNS])
    assert "one slip" not in ts.PROMPT_PAGE_COLUMNS.split(ts.RULES)[0] and "Return every slip" in ts.PROMPT_PAGE_COLUMNS
    monkeypatch.setattr(ts, "_ask", FakeModel(locate={"page": "no_slips", "slips": []}))
    assert ts.read_image(page_image())["slips"] == []
    assert ts.pair_reads([{"code_printed": "FR025"}, {"code_printed": "FR024"}], [{"code_printed": "FR024"}, {"code_printed": "FR025"}]) == [
        ({"code_printed": "FR025"}, {"code_printed": "FR025"}), ({"code_printed": "FR024"}, {"code_printed": "FR024"})]


def test_usage_of_a_call_and_the_sum():
    class U:
        input_tokens, output_tokens, cache_creation_input_tokens, cache_read_input_tokens = 100, 20, 5, 7

    class R:
        usage = U()
    assert ts._usage_of(R()) == {"input_tokens": 112, "output_tokens": 20}
    assert ts.add_usage({"input_tokens": 1, "calls": 1}, None, {"output_tokens": 2, "calls": 2}) == {"input_tokens": 1, "output_tokens": 2, "calls": 3}


# --------------------------------------------------------------------------------------------- the roll call and what the timetable gets
def test_truck_helpers_get_a_slip_from_the_round_of_26_december_after_the_production_staff():
    # owner, 25 Dec 2026: "เด็กรถ too" -- never December 2026, whose slips were printed for ผลิต only
    emps = EMPLOYEES + [emp("SB-FR021", "เอ้", position="เด็กรถ"), emp("SB-FR067", "ลี", position="เด็กรถ"),
                        emp("SB-FR022", "จ่ายจาก HQ", position="เด็กรถ", pay_group="hq"), emp("SB-FR011", "สมพร", position="แพ็ค"),
                        emp("SB-KK021", "เด็กรถแก่งคอย", position="เด็กรถ", branch="แก่งคอย")]
    assert [p["code"] for p in ts.roster(emps, MONTH)] == ["SB-FR024", "SB-FR025", "SB-FR026", "SB-FR031"]
    people = ts.roster(emps, "2027-01")
    assert [(p["code"], p["position"]) for p in people] == [("SB-FR024", "ผลิต"), ("SB-FR025", "ผลิต"), ("SB-FR026", "ผลิต"),
                                                            ("SB-FR021", "เด็กรถ"), ("SB-FR067", "เด็กรถ")]
    assert ts.roll_call_of(people, [])["expected"] == 5
    read = {"code_printed": "", "code_written": "", "name_printed": "ลี"}                   # a helper's slip with no code: a name suggestion
    assert ts.identify(read, emps, "2027-01")["employee_id"] == "id-SB-FR067" and ts.identify(read, emps, MONTH)["employee_id"] is None


def test_roll_call_counts_the_printed_list_only():
    people = ts.roster(EMPLOYEES, MONTH)
    assert [p["code"] for p in people] == ["SB-FR024", "SB-FR025", "SB-FR026", "SB-FR031"]  # ผลิต of สระบุรี only; FR030 gone before the month
    assert people[3]["leaving"] == date(2026, 12, 10)

    def pub(i, eid, match="code", state="read", **kw):
        return {"id": i, "page": 1, "pos": i, "employee_id": eid, "match": match, "state": state, "code": None, "name": None,
                "code_read": "", "name_read": "", "why": None, "held": None, "retake": False, "days": [], **kw}
    slips = [pub(1, "id-SB-FR024"), pub(2, "id-SB-FR024", state="twin"), pub(3, None, match="none", why="ไม่พบรหัส"),
             pub(4, "id-SB-FR040"), pub(5, "id-SB-KK010", state="held", held=ts.NOT_HERE), pub(6, "id-SB-FR026", match="name"),
             pub(7, "id-SB-FR025", retake=True)]
    r = ts.roll_call_of(people, slips)
    assert (r["expected"], r["got"], r["text"]) == (3, 2, "ได้ใบลงเวลา 2 จาก 3 คน")
    assert [p["code"] for p in r["missing"]] == ["SB-FR026"]                               # a name match is not confirmed yet
    assert r["leaving"][0]["leaving_text"] == "ลาออก 10/12/2026" and r["leaving"][0]["has_slip"] is False
    assert [x["slip_id"] for x in r["extra"]] == [4] and [x["slip_id"] for x in r["unmatched"]] == [3, 6]
    assert [x["slip_id"] for x in r["held"]] == [5] and r["retake"][0]["text"] == "หน้า 1 ใบที่ 8 รูปไม่ชัด — ถ่ายใหม่"


def test_plain_slip_never_gives_an_unsure_value():
    s = {"id": 9, "employee_id": "id-SB-FR024", "page": 2, "pos": 0, "variant": "shift12", "uniform": False, "state": "checked",
         "rows": [{"day": 1, "a": row("07:00", "19:00", ot="2"), "b": row("07:00", "19:00", ot="2")},
                  {"day": 2, "a": row("07:00", "19:00", remark="ลืมสแกน", cls="forgot_scan"), "b": row("01:00", "19:00", remark="ลืมสแกน", cls="forgot_scan")}],
         "edits": {}, "summary": {"a": {"total_days": "26", "total_ot_box": "4"}, "b": {"total_days": "26", "total_ot_box": "5"}}}
    p = ts.plain_slip(s, MONTH, {"id-SB-FR024": {"code": "SB-FR024", "name": "โซอู"}})
    assert p["code"] == "SB-FR024" and p["variant"] == "shift12" and len(p["rows"]) == 30 and p["rows"] is p["days"]
    by = {d["date"]: d for d in p["rows"]}
    assert by["2026-12-01"] == {"date": "2026-12-01", "day": 1, "status": "written", "d_in": "07:00", "d_out": "19:00", "n_in": "", "n_out": "",
                                "ot": 2, "remark": "", "remark_class": "none", "marked_off": False, "sure": {f: True for f in ts.FIELDS}, "unsure": [], "worth": 1.0}
    # not sure: kept as read and flagged -- never passed off as blank
    assert by["2026-12-02"]["d_in"] == "07:00" and by["2026-12-02"]["sure"]["d_in"] is False and by["2026-12-02"]["unsure"] == ["d_in"]
    assert by["2026-12-02"]["remark_class"] == "forgot_scan" and by["2026-12-02"]["remark"] == "ลืมสแกน"
    assert by["2026-11-26"]["status"] == "blank" and by["2026-11-26"]["ot"] == 0
    off = ts.plain_slip({**s, "rows": [{"day": 3, "a": row("–", "–"), "b": row("–", "–")}]}, MONTH, {})
    d3 = next(d for d in off["rows"] if d["day"] == 3)
    assert d3["marked_off"] and d3["d_in"] == "" and d3["status"] == "off"
    gone = ts.plain_slip({**s, "rows": [], "summary": {"unread_days": [4]}}, MONTH, {})
    d4 = next(d for d in gone["rows"] if d["day"] == 4)
    assert d4["status"] == "unread" and d4["d_in"] == "?" and d4["sure"]["d_in"] is False
    assert p["summary"] == {"total_days": 26, "total_ot": None, "total_ot_row": None, "remark": "", "remark_both": False}


# --------------------------------------------------------------------------------------------- the bookkeeper's fixes (pure)
def test_slip_changes_refusals_and_fixes():
    s = {"id": 1, "state": "read", "match": "code", "employee_id": "id-SB-FR024", "summary": {},
         "rows": [{"day": 1, "a": row("7.00", "19:00"), "b": row("1.00", "19:00")}], "edits": {}}
    with pytest.raises(ts.TimeslipError, match="เวลาไม่ถูกต้อง"):
        ts.slip_changes(s, {"day": 1, "field": "d_in", "value": "7.3"}, MONTH, EMPLOYEES)
    with pytest.raises(ts.TimeslipError, match="OT"):
        ts.slip_changes(s, {"day": 1, "field": "ot", "value": "1.5"}, MONTH, EMPLOYEES)
    with pytest.raises(ts.TimeslipError, match="ช่องไม่ถูกต้อง"):
        ts.slip_changes(s, {"day": 1, "field": "pay", "value": "1"}, MONTH, EMPLOYEES)
    with pytest.raises(ts.TimeslipError, match="ยังมีที่ต้องแก้"):
        ts.slip_changes(s, {"checked": True}, MONTH, EMPLOYEES)
    assert ts.slip_changes(s, {"day": 1, "field": "d_in", "value": "7"}, MONTH, EMPLOYEES) == {"edits": {"1.d_in": "07:00"}}
    assert ts.slip_changes(s, {"day": 1, "field": "d_in", "ok": True}, MONTH, EMPLOYEES) == {"edits": {"1.d_in": "07:00"}}   # ตรงกับรูป
    assert ts.slip_changes(s, {"day": 1, "field": "remark_class", "value": "leave"}, MONTH, EMPLOYEES)["edits"] == {"1.remark_class": "leave"}
    assert ts.slip_changes(s, {"sum": "total_days", "value": "26 วัน"}, MONTH, EMPLOYEES) == {"edits": {"sum.total_days": "26"}}
    assert ts.slip_changes(s, {"employee_id": "id-SB-FR025"}, MONTH, EMPLOYEES) == {"employee_id": "id-SB-FR025", "match": "picked"}
    with pytest.raises(ts.TimeslipError, match="ไม่พบพนักงาน"):
        ts.slip_changes(s, {"employee_id": "nobody"}, MONTH, EMPLOYEES)
    fixed = {**s, "edits": {"1.d_in": "07:00"}}
    assert ts.slip_changes(fixed, {"checked": True}, MONTH, EMPLOYEES) == {"state": "checked"}
    held = {**s, "state": "held", "summary": {"held": "ใบนี้เขียนเดือน ต.ค."}}
    assert ts.slip_changes(held, {"release": True}, MONTH, EMPLOYEES)["state"] == "read"
    with pytest.raises(ts.TimeslipError, match="ปล่อยใบนี้ไม่ได้"):
        ts.slip_changes({**s, "state": "held", "summary": {"held": ts.NOT_HERE}}, {"release": True}, MONTH, EMPLOYEES)
    form = ts.slip_changes({**s, "state": "held", "variant": "unknown", "summary": {"held": "อ่านหัวตารางไม่ออก"}}, {"variant": "shift12"}, MONTH, EMPLOYEES)
    assert form["variant"] == "shift12" and form["state"] == "read"
    assert ts.slip_changes(s, {"drop": True}, MONTH, EMPLOYEES)["state"] == "held"
    with pytest.raises(ts.TimeslipError):
        ts.slip_changes(s, {}, MONTH, EMPLOYEES)


# --------------------------------------------------------------------------------------------- the flows, over a small in-memory database
class FakeDB:
    SupabaseError = supabase.SupabaseError
    PRIVATE_BUCKET = "customer-files"

    def __init__(self, tables=None, missing=()):
        self.t = {k: [dict(r) for r in v] for k, v in (tables or {}).items()}
        self.files: dict = {}
        self.missing = set(missing)
        self.ids: dict = {}

    def _rows(self, table):
        if table in self.missing:
            raise supabase.SupabaseError(f"select {table} failed: HTTP 404 PGRST205")
        return self.t.setdefault(table, [])

    @staticmethod
    def _ok(row, key, cond):
        if key in ("select", "order", "limit", "offset"):
            return True
        op, val = cond.split(".", 1)
        v = row.get(key)
        sv = None if v is None else str(v)
        if op == "eq":
            return sv == val
        if op == "in":
            return sv in val.strip("()").split(",")
        if op == "is":
            return v is None
        raise AssertionError(cond)

    def select(self, table, params=None):
        params = params or {}
        out = [dict(r) for r in self._rows(table) if all(self._ok(r, k, c) for k, c in params.items())]
        return out[: int(params["limit"])] if "limit" in params else out

    def select_all(self, table, params):
        return self.select(table, {k: v for k, v in params.items() if k not in ("limit", "offset")})

    def insert(self, table, rows, on_conflict=None, ignore_duplicates=False):
        out = []
        for r in rows:
            if on_conflict and any(all(str(x.get(k)) == str(r.get(k)) for k in on_conflict.split(",")) for x in self._rows(table)):
                continue
            self.ids[table] = self.ids.get(table, 100) + 1
            base = {"timeslip_sheets": {"status": "draft", "scans": [], "read": None, "acks": {}},
                    "timeslip_slips": {"state": "read", "edits": {}, "summary": {}, "rows": [], "match": "none"}}.get(table, {})
            new = {"id": self.ids[table], **base, "updated_at": datetime.now(timezone.utc).isoformat(), **r}
            self._rows(table).append(new)
            out.append(dict(new))
        return out

    def update(self, table, match, values):
        out = []
        for r in self._rows(table):
            if all(self._ok(r, k, c) for k, c in match.items()):
                r.update(values)
                out.append(dict(r))
        return out

    def storage_upload(self, path, data, content_type, upsert=False, bucket=None):
        self.files[(bucket, path)] = data

    def storage_download(self, path, bucket=None):
        return self.files[(bucket, path)]


@pytest.fixture
def db(monkeypatch):
    d = FakeDB({"employees": EMPLOYEES, "timeslip_sheets": [], "timeslip_slips": []})
    monkeypatch.setattr(ts, "_sb", lambda: d)
    return d


GOOD = {d: row("07:00", "19:00") for d in (26, 27, 1, 2)}


def reads(pages):
    """read_image replaced: {page bytes: [(a, b)]}."""
    def fake(data):
        return {"slips": [{"pos": i, "box": {"x0": 0, "y0": 0, "x1": 1000, "y1": 1000, "rotation": "0"}, "a": a, "b": b}
                          for i, (a, b) in enumerate(pages[data])], "usage": {"input_tokens": 10, "output_tokens": 1, "calls": 3},
                "located": True, "page": "slips"}
    return fake


def test_a_missing_table_is_said_plainly(monkeypatch):
    d = FakeDB({"employees": EMPLOYEES}, missing={"timeslip_sheets", "timeslip_slips"})
    monkeypatch.setattr(ts, "_sb", lambda: d)
    with pytest.raises(ts.TimeslipNotReady, match="ต้องรัน schema_v113.sql ใน Supabase ก่อน"):
        ts.month_view(MONTH, TODAY)
    assert ts.slips_for(MONTH)["ready"] is False and ts.roll_call(MONTH) == {}             # the timetable never breaks on it
    assert ts.slips_for("2026-11")["status"] == "none"


def test_upload_read_fix_check_and_what_the_timetable_gets(db, monkeypatch):
    view = ts.month_view(MONTH, TODAY)
    assert view["status"] == "draft" and view["slips"] == [] and view["roll"]["text"] == "ได้ใบลงเวลา 0 จาก 3 คน"
    assert view["period_text"] == "รอบ 26 พฤศจิกายน ถึง 25 ธันวาคม พ.ศ. 2569" and view["prev"] is None
    sid = view["id"]
    monkeypatch.setattr(ts, "_pages_of", lambda name, raw: [b"p1", b"p2"] if name.endswith(".pdf") else [b"p3"])
    assert ts.add_scan(sid, [("scan.pdf", b"%PDF-1"), ("photo.jpg", b"jpg")], "เมย์", start_thread=False) == {"read": {"state": "reading"}, "pages": 3}
    with pytest.raises(ts.TimeslipError, match="กำลังอ่าน"):
        ts.add_scan(sid, [("other.jpg", b"x")], "เมย์", start_thread=False)
    assert ts.scan_image(sid, 2) == b"p2"
    odd = {**GOOD, 2: row("07:00", "19:00", unsure=["d_in"])}
    pages = {b"p1": [(rd(GOOD), rd(GOOD)), (rd(odd, code_printed="FR025", name_printed="แทะจอ"), rd(GOOD, code_printed="FR025"))],
             b"p2": [(rd(GOOD, code_printed="", name_printed="ใครไม่รู้"), rd(GOOD, code_printed=""))],
             b"p3": [(rd(GOOD), rd(GOOD))]}                                                # the same slip of SB-FR024 again: a twin
    monkeypatch.setattr(ts, "read_image", reads(pages))
    ts.run_read(sid, [1, 2, 3])
    view = ts.sheet_view(sid)
    assert view["read"]["state"] == "done" and view["read"]["usage"] == {"input_tokens": 30, "output_tokens": 3, "calls": 9}
    by = {(s["page"], s["pos"]): s for s in view["slips"]}
    soe, tae, who, twin = by[(1, 0)], by[(1, 1)], by[(2, 0)], by[(3, 0)]
    assert soe["checkable"] and soe["code"] == "SB-FR024" and soe["match"] == "code"
    assert tae["problems"] == ["ช่องที่ต้องตรวจ 1 ช่อง"] and not tae["checkable"]
    assert who["match"] == "none" and who["problems"][0].startswith("ไม่รู้ว่าเป็นใคร")
    assert twin["state"] == "twin" and twin["twin_of"] == soe["id"]
    assert view["roll"]["got"] == 2 and [p["code"] for p in view["roll"]["missing"]] == ["SB-FR026"]
    assert ts.slips_for(MONTH)["slips"] == [] and len(ts.slips_for(MONTH)["pending"]) == 3   # nothing reaches the timetable unchecked
    # ตรวจครบ: what is clean is checked, the sheet stays open while anything is left
    got = ts.mark_checked(sid, "เมย์")
    assert got["checked"] == 1 and got["why"] == "ยังมี 2 ใบที่ต้องแก้ก่อน" and got["sheet"]["status"] == "draft"
    out = ts.slips_for(MONTH)
    assert [s["employee_id"] for s in out["slips"]] == ["id-SB-FR024"] and out["status"] == "draft"
    assert out["acks"] == {}                                                             # the owner's ดูแล้ว ticks ride along (attendance)
    assert {d["date"]: d for d in out["slips"][0]["rows"]}["2026-11-26"]["d_in"] == "07:00" and out["slips"][0]["state"] == "checked"
    # her fixes: ตรงกับรูป, the person picked; then everything is checked
    fixed = ts.update_slip(tae["id"], {"day": 2, "field": "d_in", "ok": True}, "เมย์")
    assert fixed["problems"] == [] and fixed["checkable"]
    picked = ts.update_slip(who["id"], {"employee_id": "id-SB-FR026"}, "เมย์")
    assert picked["match"] == "picked" and picked["code"] == "SB-FR026"
    got = ts.mark_checked(sid, "เมย์")
    assert got["checked"] == 2 and got["why"] is None and got["sheet"]["status"] == "checked" and got["sheet"]["checked_by"] == "เมย์"
    assert sorted(s["employee_id"] for s in ts.slips_for(MONTH)["slips"]) == ["id-SB-FR024", "id-SB-FR025", "id-SB-FR026"]
    assert ts.roll_call(MONTH)["text"] == "ได้ใบลงเวลา 3 จาก 3 คน"
    # a change to a checked slip puts it back to be checked again, and the sheet with it
    again = ts.update_slip(soe["id"], {"day": 26, "field": "d_out", "value": "20:00"}, "เมย์")
    assert again["state"] == "read" and ts.sheet_view(sid)["status"] == "draft"
    assert "id-SB-FR024" not in [s["employee_id"] for s in ts.slips_for(MONTH)["slips"]]


def test_her_fixes_survive_a_reread_and_a_retake_replaces_the_slip(db, monkeypatch):
    sid = ts.month_view(MONTH, TODAY)["id"]
    monkeypatch.setattr(ts, "_pages_of", lambda name, raw: [raw])
    ts.add_scan(sid, [("blurred.jpg", b"blur")], "เมย์", start_thread=False)
    bad = rd({d: GOOD[d] for d in (26, 27)}, quality="blurry", unread_days=[1, 2])    # the blurred part: its rows were not seen
    monkeypatch.setattr(ts, "read_image", reads({b"blur": [(bad, rd(GOOD))]}))
    ts.run_read(sid, [1])
    old = ts.sheet_view(sid)["slips"][0]
    assert old["retake"] and "รูปไม่ชัด — ถ่ายใหม่" in old["problems"] and ts.sheet_view(sid)["roll"]["retake"][0]["slip_id"] == old["id"]
    ts.update_slip(old["id"], {"day": 27, "field": "d_out", "value": "19:30"}, "เมย์")
    # the same page read again (as อ่านใหม่ would): her fix stays
    ts.run_read(sid, [1])
    assert ts.sheet_view(sid)["slips"][0]["days"][1]["cells"]["d_out"]["value"] == "19:30"
    # the new photo sent for ถ่ายใหม่: takes its place, keeps her fix, no clash
    ts.add_scan(sid, [("again.jpg", b"good")], "เมย์", replace=old["id"], start_thread=False)
    monkeypatch.setattr(ts, "read_image", reads({b"good": [(rd(GOOD), rd(GOOD))], b"blur": [(bad, rd(GOOD))]}))
    ts.run_read(sid, [2])
    view = ts.sheet_view(sid)
    by = {s["id"]: s for s in view["slips"]}
    assert by[old["id"]]["state"] == "replaced"
    new = next(s for s in view["slips"] if s["id"] != old["id"])
    assert new["state"] == "read" and new["days"][1]["cells"]["d_out"]["value"] == "19:30" and new["checkable"]
    assert view["roll"]["retake"] == [] and view["roll"]["twice"] == []
    with pytest.raises(ts.TimeslipError, match="อัปโหลดไฟล์นี้ไปแล้ว"):
        ts.add_scan(sid, [("again2.jpg", b"good")], "เมย์", start_thread=False)


def test_a_retake_photo_holding_a_neighbour_slip_replaces_only_its_own_slip(db, monkeypatch):
    sid = ts.month_view(MONTH, TODAY)["id"]
    monkeypatch.setattr(ts, "_pages_of", lambda name, raw: [raw])
    ts.add_scan(sid, [("blurred.jpg", b"blur")], "เมย์", start_thread=False)
    monkeypatch.setattr(ts, "read_image", reads({b"blur": [(rd(GOOD, quality="blurry", unread_days=[1, 2]), rd(GOOD))]}))
    ts.run_read(sid, [1])
    old = ts.sheet_view(sid)["slips"][0]
    ts.update_slip(old["id"], {"day": 27, "field": "d_out", "value": "19:30"}, "เมย์")
    # ถ่ายใหม่ on SB-FR024's slip: it lies beside another slip whose code cannot be read, and that one comes first (left to right)
    ts.add_scan(sid, [("again.jpg", b"two")], "เมย์", replace=old["id"], start_thread=False)
    unknown = rd(GOOD, code_printed="", name_printed="")
    monkeypatch.setattr(ts, "read_image", reads({b"two": [(unknown, rd(GOOD, code_printed="")), (rd(GOOD), rd(GOOD))]}))
    ts.run_read(sid, [2])
    by = {(s["page"], s["pos"]): s for s in ts.sheet_view(sid)["slips"]}
    assert by[(1, 0)]["state"] == "replaced"
    stranger, mine = by[(2, 0)], by[(2, 1)]
    assert stranger["match"] == "none" and not stranger["employee_id"] and stranger["state"] == "read"
    assert stranger["days"][1]["cells"]["d_out"]["value"] == "19:00"                       # her fix never lands on a stranger
    assert mine["code"] == "SB-FR024" and mine["state"] == "read" and mine["days"][1]["cells"]["d_out"]["value"] == "19:30"
    assert db.t["timeslip_slips"][1]["summary"].get("replaces") is None


def test_a_big_drop_comes_in_parts_and_is_read_once_when_the_last_part_is_in(db, monkeypatch):
    """Owner, 25 Dec 2026: photos are never limited (there was a cap of 10 files and 30 pages an upload)."""
    sid = ts.month_view(MONTH, TODAY)["id"]
    monkeypatch.setattr(ts, "_pages_of", lambda name, raw: [raw])
    sheet = db.t["timeslip_sheets"][0]
    part = [(f"p{i}.jpg", b"p%d" % i) for i in range(10)]
    assert ts.add_scan(sid, part, "เมย์", start_thread=False, hold=True) == {"held": 10}
    assert sheet["read"] is None and all(s.get("held") for s in sheet["scans"]) and ts.scan_image(sid, 10) == b"p9"
    with pytest.raises(ts.TimeslipError, match="ส่งครั้งเดียว"):
        ts.add_scan(sid, [("x.jpg", b"x")], "เมย์", replace=1, start_thread=False, hold=True)
    # the same part again (its answer was lost): each file keeps its place
    assert ts.add_scan(sid, part, "เมย์", start_thread=False, hold=True) == {"held": 10} and len(sheet["scans"]) == 10
    more = [(f"q{i}.jpg", b"q%d" % i) for i in range(25)]                                  # 35 files, 35 pages in all: no cap
    assert ts.add_scan(sid, more, "เมย์", start_thread=False) == {"read": {"state": "reading"}, "pages": 35}
    assert len(sheet["scans"]) == 35 and not any("held" in s for s in sheet["scans"])
    assert sheet["read"]["state"] == "reading" and sheet["read"]["todo"] == list(range(1, 36))
    with pytest.raises(ts.TimeslipError, match="กำลังอ่าน"):
        ts.add_scan(sid, [("z.jpg", b"z")], "เมย์", start_thread=False, hold=True)


def test_a_stored_part_read_by_read_again_is_not_read_twice_by_the_next_upload(db, monkeypatch):
    sid = ts.month_view(MONTH, TODAY)["id"]
    monkeypatch.setattr(ts, "_pages_of", lambda name, raw: [raw])
    ts.add_scan(sid, [("a.jpg", b"a"), ("b.jpg", b"b")], "เมย์", start_thread=False, hold=True)
    assert ts.reread(sid, "เมย์", start_thread=False) == {"read": {"state": "reading"}, "pages": 2}
    monkeypatch.setattr(ts, "read_image", reads({b"a": [(rd(GOOD), rd(GOOD))], b"b": [(rd(GOOD), rd(GOOD))]}))
    ts.run_read(sid, [1, 2])
    assert ts.sheet_view(sid)["read"]["retry"] == []
    assert ts.add_scan(sid, [("c.jpg", b"c")], "เมย์", start_thread=False) == {"read": {"state": "reading"}, "pages": 1}
    assert not any("held" in s for s in db.t["timeslip_sheets"][0]["scans"])


def test_two_good_slips_that_differ_are_a_clash_she_settles(db, monkeypatch):
    sid = ts.month_view(MONTH, TODAY)["id"]
    monkeypatch.setattr(ts, "_pages_of", lambda name, raw: [raw])
    other = {**GOOD, 1: row("08:00", "20:00")}
    ts.add_scan(sid, [("a.jpg", b"a"), ("b.jpg", b"b")], "เมย์", start_thread=False)
    monkeypatch.setattr(ts, "read_image", reads({b"a": [(rd(GOOD), rd(GOOD))], b"b": [(rd(other), rd(other))]}))
    ts.run_read(sid, [1, 2])
    view = ts.sheet_view(sid)
    assert [s["state"] for s in view["slips"]] == ["clash", "clash"] and len(view["roll"]["twice"]) == 1
    with pytest.raises(ts.TimeslipError, match="ยังมี 2 ใบ"):
        raise ts.TimeslipError(ts.check_problems(db.t["timeslip_sheets"][0], db.t["timeslip_slips"]))
    kept = ts.update_slip(view["slips"][1]["id"], {"keep": True}, "เมย์")
    assert kept["state"] == "read" and ts.sheet_view(sid)["slips"][0]["state"] == "replaced"


def test_a_slip_she_does_not_use_never_holds_the_persons_checked_slip(db, monkeypatch):
    from app import timeslip_check as tc
    sid = ts.month_view(MONTH, TODAY)["id"]
    monkeypatch.setattr(ts, "_pages_of", lambda name, raw: [raw])
    other = {**GOOD, 1: row("08:00", "20:00")}
    ts.add_scan(sid, [("a.jpg", b"a"), ("b.jpg", b"b")], "เมย์", start_thread=False)
    monkeypatch.setattr(ts, "read_image", reads({b"a": [(rd(GOOD), rd(GOOD))], b"b": [(rd(other), rd(other))]}))
    ts.run_read(sid, [1, 2])
    good, stray = ts.sheet_view(sid)["slips"]
    dropped = ts.update_slip(stray["id"], {"drop": True}, "เมย์")
    assert dropped["state"] == "held" and dropped["held"] == "ไม่ใช้ใบนี้"
    ts.update_slip(good["id"], {"keep": True}, "เมย์")
    assert ts.mark_checked(sid, "เมย์")["sheet"]["status"] == "checked"
    got = ts.slips_for(MONTH)
    assert [s["employee_id"] for s in got["slips"]] == ["id-SB-FR024"] and got["pending"] == []
    assert [s["state"] for s in tc.from_store(got)] == ["checked"]                       # attach compares his slip, nothing held
    # used after all: back to be checked, and then it is his again (a clash the clerk settles)
    assert ts.update_slip(stray["id"], {"release": True}, "เมย์")["state"] == "read"
    assert [p["state"] for p in ts.slips_for(MONTH)["pending"]] == ["read"]


def test_a_page_that_fails_is_said_and_read_again(db, monkeypatch):
    sid = ts.month_view(MONTH, TODAY)["id"]
    monkeypatch.setattr(ts, "_pages_of", lambda name, raw: [raw])
    ts.add_scan(sid, [("a.jpg", b"a")], "เมย์", start_thread=False)
    monkeypatch.setattr(ts, "read_image", lambda data: (_ for _ in ()).throw(RuntimeError("อ่านรูปนี้ไม่สำเร็จ")))
    ts.run_read(sid, [1])
    view = ts.sheet_view(sid)
    assert view["read"]["state"] == "error" and "อ่านรูปนี้ไม่สำเร็จ" in view["read"]["error"] and view["read"]["retry"] == [1]
    with pytest.raises(ts.TimeslipError, match="หน้าที่อ่านไม่ได้"):
        raise ts.TimeslipError(ts.check_problems(db.t["timeslip_sheets"][0], []))
    assert ts.reread(sid, "เมย์", start_thread=False) == {"read": {"state": "reading"}, "pages": 1}
    monkeypatch.setattr(ts, "read_image", reads({b"a": [(rd(GOOD), rd(GOOD))]}))
    ts.run_read(sid, [1])
    assert ts.sheet_view(sid)["read"]["retry"] == [] and len(ts.sheet_view(sid)["slips"]) == 1
    with pytest.raises(ts.TimeslipError, match="ไม่มีหน้าที่ต้องอ่านใหม่"):
        ts.reread(sid, "เมย์", start_thread=False)


def test_a_newer_read_drops_an_old_thread_and_a_dead_read_shows_as_an_error(db, monkeypatch):
    sid = ts.month_view(MONTH, TODAY)["id"]
    monkeypatch.setattr(ts, "_pages_of", lambda name, raw: [raw])
    ts.add_scan(sid, [("a.jpg", b"a")], "เมย์", start_thread=False)
    monkeypatch.setattr(ts, "read_image", reads({b"a": [(rd(GOOD), rd(GOOD))]}))
    ts.run_read(sid, [1], token="an older read")
    assert ts.sheet_view(sid)["slips"] == [] and ts.sheet_view(sid)["read"]["state"] == "reading"
    long_ago = (datetime.now(timezone.utc) - timedelta(hours=1)).isoformat()
    assert ts.read_state({"state": "reading", "at": long_ago})["state"] == "error"


def test_a_long_read_whose_pages_come_in_is_never_shown_as_dead(db, monkeypatch):
    sid = ts.month_view(MONTH, TODAY)["id"]
    monkeypatch.setattr(ts, "_pages_of", lambda name, raw: [raw])
    ts.add_scan(sid, [("a.jpg", b"a"), ("b.jpg", b"b")], "เมย์", start_thread=False)
    long_ago = (datetime.now(timezone.utc) - timedelta(hours=1)).isoformat()
    sheet = db.t["timeslip_sheets"][0]
    sheet["read"] = {**sheet["read"], "at": long_ago}                                  # began an hour ago: 30 pages of loose slips
    seen = []

    def slow(data):                                                                       # each page done is a sign of life
        seen.append(ts.read_state(db.t["timeslip_sheets"][0]["read"])["state"])
        return reads({b"a": [(rd(GOOD), rd(GOOD))], b"b": [(rd(GOOD, code_printed="FR025"), rd(GOOD, code_printed="FR025"))]})(data)
    monkeypatch.setattr(ts, "read_image", slow)
    monkeypatch.setattr(ts, "ThreadPoolExecutor", lambda max_workers: _Serial())
    ts.run_read(sid, [1, 2], token=long_ago)
    assert seen == ["error", "reading"]                     # dead-looking before the first page; alive once a page came in
    assert ts.sheet_view(sid)["read"]["state"] == "done" and len(ts.sheet_view(sid)["slips"]) == 2
    with pytest.raises(ts.TimeslipError, match="กำลังอ่าน"):                            # and no second read is let in meanwhile
        ts._readable({"read": {"state": "reading", "at": long_ago, "beat": datetime.now(timezone.utc).isoformat()}})


def test_a_file_whose_read_ends_while_it_is_sent_again_is_not_read_twice(db, monkeypatch):
    sid = ts.month_view(MONTH, TODAY)["id"]
    monkeypatch.setattr(ts, "_pages_of", lambda name, raw: [raw])
    ts.add_scan(sid, [("x.jpg", b"x")], "เมย์", start_thread=False)
    sheet = db.t["timeslip_sheets"][0]
    sheet["read"] = {**sheet["read"], "state": "error", "error": "ค้าง"}                  # the first try looked failed: sent again
    upload = db.storage_upload

    def slow(path, data, content_type, upsert=False, bucket=None):                       # ... and the first read ends meanwhile
        sheet["read"] = {**sheet["read"], "state": "done", "error": None, "pages": [{"n": 1, "error": None, "slips": 1}]}
        upload(path, data, content_type, upsert=upsert, bucket=bucket)
    monkeypatch.setattr(db, "storage_upload", slow)
    with pytest.raises(ts.TimeslipError, match="อัปโหลดไฟล์นี้ไปแล้ว"):
        ts.add_scan(sid, [("x.jpg", b"x")], "เมย์", start_thread=False)
    assert sheet["read"]["state"] == "done" and len(sheet["scans"]) == 1


class _Serial:
    """ThreadPoolExecutor's map, one page after another (the order of the beats is known)."""
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    @staticmethod
    def map(fn, items):
        return [fn(x) for x in items]


def test_pages_of_keeps_photos_full_size_and_refuses_what_is_not_a_picture():
    pages = ts._pages_of("slip.jpg", page_image(3000, 4000))
    from PIL import Image
    assert Image.open(BytesIO(pages[0])).size == (2700, 3600)                             # STORE_SIDE, not the 2000 px copy
    with pytest.raises(ts.TimeslipError, match="HEIC"):
        ts._pages_of("IMG_0001.HEIC", b"not an image")


def test_slip_image_is_cut_out_and_upright(db, monkeypatch):
    from PIL import Image
    db.t["timeslip_sheets"] = [{"id": 1, "month": MONTH, "scans": [{"path": "timeslip/1/x", "name": "a.jpg", "pages": 1}]}]
    db.t["timeslip_slips"] = [{"id": 5, "sheet_id": 1, "page": 1, "pos": 0, "box": {"x0": 0, "y0": 0, "x1": 500, "y1": 1000, "rotation": "90"}}]
    db.files[(db.PRIVATE_BUCKET, "timeslip/1/x/1.jpg")] = page_image(1000, 2000)
    w, h = Image.open(BytesIO(ts.slip_image(5))).size
    assert w > h                                                                           # a sideways strip turned


def test_a_running_read_says_how_many_pages_it_has_got_through(db, monkeypatch):
    """Owner, 28 Dec 2026, sent from the drop box to a card that said "0 จาก 29 คน" and nothing else while 15 pages were being read:
    the read counts its pages as they come in, so the card can say "กำลังอ่าน 1 จาก 2 หน้า"."""
    sid = ts.month_view(MONTH, TODAY)["id"]
    monkeypatch.setattr(ts, "_pages_of", lambda name, raw: [raw])
    ts.add_scan(sid, [("a.jpg", b"a"), ("b.jpg", b"b")], "เมย์", start_thread=False)
    token = db.t["timeslip_sheets"][0]["read"]["at"]
    seen = []

    def slow(data):
        st = ts.read_state(db.t["timeslip_sheets"][0]["read"])
        seen.append((st["done"], st["total"]))
        return reads({b"a": [(rd(GOOD), rd(GOOD))], b"b": [(rd(GOOD, code_printed="FR025"), rd(GOOD, code_printed="FR025"))]})(data)
    monkeypatch.setattr(ts, "read_image", slow)
    monkeypatch.setattr(ts, "ThreadPoolExecutor", lambda max_workers: _Serial())
    ts.run_read(sid, [1, 2], token=token)
    assert seen == [(0, 2), (1, 2)]
    done = ts.sheet_view(sid)["read"]
    assert done["state"] == "done" and (done["done"], done["total"]) == (0, 0)          # nothing is running any more
    ts.add_scan(sid, [("c.jpg", b"c")], "เมย์", start_thread=False)                     # a second read counts its own pages only
    again = ts.read_state(db.t["timeslip_sheets"][0]["read"])
    assert (again["state"], again["done"], again["total"]) == ("reading", 0, 1)


# --------------------------------------------------------------------------------------------- a part called unreadable that was read
def test_rows_both_reads_saw_the_same_are_not_unread_though_the_part_was_called_cut_off(db, monkeypatch):
    """Owner, 29 Dec 2026, on SB-KK013's slip: 14 rows stood grey as "อ่านไม่ได้" with the right values already in them, and the slip
    said "รูปไมชัด — ถ่ายใหม่" for good ("now i cant clear the yellows"). The top part's read had called itself cut off, yet it and the
    whole-slip read gave those rows the same: two reads that agree are sure, as everywhere else. Only a row a read did not give is
    unread, and ถ่ายใหม่ goes once nothing is."""
    sid = ts.month_view(MONTH, TODAY)["id"]
    monkeypatch.setattr(ts, "_pages_of", lambda name, raw: [raw])
    ts.add_scan(sid, [("a.jpg", b"a")], "เมย์", start_thread=False)
    cut = rd(GOOD, quality="cut_off", unread_days=[26, 27, 1, 2])                       # called cut off, but every row is there
    monkeypatch.setattr(ts, "read_image", reads({b"a": [(cut, rd(GOOD))]}))
    ts.run_read(sid, [1])
    got = ts.sheet_view(sid)["slips"][0]
    assert [d["status"] for d in got["days"] if d["day"] in (26, 27, 1, 2)] == ["written"] * 4
    assert got["problems"] == [] and got["retake"] is False and got["checkable"] and ts.sheet_view(sid)["roll"]["retake"] == []
    ts.update_slip(got["id"], {"checked": True}, "เจ้าของ")
    assert ts.sheet_view(sid)["slips"][0]["state"] == "checked"


def test_a_row_one_read_did_not_give_stays_unread_until_it_is_typed_and_then_the_slip_can_be_checked(db, monkeypatch):
    sid = ts.month_view(MONTH, TODAY)["id"]
    monkeypatch.setattr(ts, "_pages_of", lambda name, raw: [raw])
    ts.add_scan(sid, [("a.jpg", b"a")], "เมย์", start_thread=False)
    cut = rd({d: GOOD[d] for d in (26, 27, 1)}, quality="cut_off", unread_days=[1, 2])  # row 2 was not seen by this read
    monkeypatch.setattr(ts, "read_image", reads({b"a": [(cut, rd(GOOD))]}))
    ts.run_read(sid, [1])
    got = ts.sheet_view(sid)["slips"][0]
    by = {d["day"]: d["status"] for d in got["days"]}
    assert by[1] == "written" and by[2] == "unread"
    assert got["retake"] is True and got["problems"] == ["รูปไม่ชัด — ถ่ายใหม่", "อ่านไม่ได้ 1 วัน"]
    for field, value in (("d_in", "07:00"), ("d_out", "19:00"), ("n_in", ""), ("n_out", ""), ("ot", ""), ("remark", "")):
        ts.update_slip(got["id"], {"day": 2, "field": field, "value": value}, "เจ้าของ")
    done = ts.sheet_view(sid)["slips"][0]
    assert done["problems"] == [] and done["retake"] is False and done["checkable"]     # typed from the photo: nothing left to retake


def test_the_2_raeng_mark_is_a_double_shift_however_a_read_classed_it():
    """Owner, 29 Dec 2026: "2 แรง mark will it know?" -- the plant's word for both shifts on one date. The word decides its class, so
    two reads that both saw "2 แรง" agree and the cell is not asked."""
    v = one(row("08:00", "17:00", "17:00", "08:00", remark="2 แรง", cls="other"), row("08:00", "17:00", "17:00", "08:00", remark="2แรง", cls="double_shift"))
    assert v["remark_class"] == "double_shift" and v["open"] == [] and v["cells"]["remark"]["value"] == "2 แรง"
    assert one(row(remark="๒ แรง", cls="none"), row(remark="สองแรง", cls="other"))["remark_class"] == "double_shift"
    assert "2 แรง" in ts.RULES
