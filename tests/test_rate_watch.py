"""Never green on a missing rate, the panel ต้องตรวจก่อนสรุปเงินเดือน, and dated days for แก่งคอย (owner, 29 Nov 2026).

What happened: SB-KK073 ทศพร (แก่งคอย, KK-DRV) was on probation at 357 a day until 12/11/2026; the owner had agreed 400 after it in a
memo, the bookkeeper never entered it, and the pay page showed a green 357 for the whole 11/2026 period. Once the 400 from 13/11/2026
was entered the page could not split the wage: แก่งคอย's days come as a COUNT. His trip sheet's grid has him off on 11, 12 and 13/11
and working every other day of 26/10 - 25/11 (28 days): 16 x 357 + 12 x 400 = 10,512. The owner: "how can we prevent this in the
future when i check the end month sum, i think the window should show".

1. app/payroll.py probation_flag: the rate cell is amber (it holds his export) when a probation rate is still in force after the
   probation's end with no rate after it, or with no end date known after more than 4 months.
2. app/payroll.py month_watch (the pay page's "watch", the check page's "pay_watch" -- file_watch): per branch, probation ending,
   rates that change, who starts, who leaves, แก่งคอย days that need dates; static/payroll.js pwWatchModel / pwWatchEl draw it.
3. วันหยุด: the trip-sheet reader returns the days off (app/inbox_ai.py _WORK "off"), the check page's row takes them typed
   (inbox_ai.clean_off, static/inboxcheck.js ickOffText), and payroll's kk_days turns them into dates when the count agrees.

Literal rows and fakes only -- never the live database, never a paid read."""
import json
import re
from datetime import date

import pytest

from app import inbox, inbox_ai, supabase
from app import payroll as pw
from app import payroll_money as pm
from tests.test_inbox_check_page import NODE
from tests.test_payroll import MONTH, TODAY, emp, one, rate, rule, src
from tests.test_payroll_kk_forfeit import kk, kk_file, kk_page, trip_page
from tests.test_payroll_page import EMP, FILE, run as page_run

START, END = date(2026, 10, 26), date(2026, 11, 25)
AFTER = date(2026, 11, 29)
KK073 = "SB-KK073"


def probation_rate(code, baht=357, since="2026-08-26"):
    return rate(code, baht, since, kind="probation", id=f"p-{code}")


def kk073(**kw):
    return kk(KK073, "ทศพร ทดสอบ", **{"nickname": "ทศพร", "position": "พนักงานขับรถ", "start_date": "2026-08-26", "probation_end": "2026-11-12", **kw})


def sheet18(off=None, days="28", trip="9800", **kw):
    """His trip sheet (เอกสาร 340 หน้า 18) as the reader reads it since 29 Nov 2026: the grid's days off as day numbers."""
    pg = trip_page(18, "073", "ทศพร", days, trip, bonus="yes", **kw)
    if off is not None:
        pg["work_rows"][0]["off"] = off
    return pg


def month_src(rates, pages, edits=None, people=None, rules=None):
    f = {**kk_file(*pages), **({"work_edits": edits} if edits is not None else {})}
    return src(employees=people or [kk073()], rules=rules or [rule(KK073, "KK-DRV", bonus=True)], rates=rates, advance_files=[f])


BEFORE = [probation_rate(KK073)]                                         # what the bookkeeper had: 357 from 26/08, nothing after
FIXED = BEFORE + [rate(KK073, 400, "2026-11-13")]                         # the main session's fix: 400 from 13/11/2026


# --------------------------------------------------------------------------------------------- 1. never green on a missing rate
def test_a_probation_rate_left_after_the_probation_is_amber():
    p = kk073()
    flag = pw.probation_flag(p, BEFORE, END)
    assert flag == {"kind": "no_after", "text": "ทดลองงานถึง 12/11/2026 — ยังไม่มีอัตราหลังทดลองงาน: ใส่ในหน้าพนักงาน"}
    assert pw.probation_flag(p, FIXED, END) is None                                   # a rate after it: fine
    assert pw.probation_flag(p, BEFORE + [rate(KK073, 400, "2026-12-01")], END) is None     # set to start later: the owner's choice
    assert pw.probation_flag(p, [rate(KK073, 400, "2026-08-26")], END) is None         # a normal rate is never asked about
    assert pw.probation_flag(kk073(probation_end="2026-11-26"), BEFORE, END) is None   # still on probation after the period
    assert pw.probation_flag(kk073(probation_end="2026-11-25"), BEFORE, END)["kind"] == "no_after"     # ends on the last day: asked now
    assert pw.probation_flag(kk073(probation_end="2026-09-30"), BEFORE, END)["kind"] == "no_after"     # ended long ago: still asked
    # leaves on or before the probation's end: nothing after it to pay
    assert pw.probation_flag(kk073(status="resigned", end_date="2026-11-12"), BEFORE, END) is None
    assert pw.probation_flag(kk073(status="resigned", end_date="2026-11-20"), BEFORE, END)["kind"] == "no_after"


def test_a_probation_rate_with_no_end_date_is_amber_after_four_months():
    old = kk073(probation_end=None)
    got = pw.probation_flag(old, [probation_rate(KK073, since="2026-07-24")], END)        # 24/07 + 4 months = 24/11 < 25/11
    assert got["kind"] == "stale" and got["text"] == ("ใช้อัตราทดลองงานตั้งแต่ 24/07/2026 (เกิน 4 เดือน) แต่ไม่มีวันครบทดลองงาน"
                                                       " — ใส่วันครบทดลองงานและอัตราหลังทดลองงานในหน้าพนักงาน")
    assert pw.probation_flag(old, [probation_rate(KK073, since="2026-07-25")], END) is None     # exactly 4 months: not yet
    assert pw.probation_flag(old, [probation_rate(KK073, since="2026-08-26")], END) is None
    assert pw.plus_months(date(2026, 10, 31), 4) == date(2027, 2, 28) and pw.plus_months(date(2026, 11, 30), 3) == date(2027, 2, 28)


def test_the_rate_cell_is_amber_and_holds_his_export():
    out = pw.build(month_src(BEFORE, [sheet18()]), MONTH, AFTER)
    p = one(out, KK073)
    c = p["cells"]["rate"]
    assert (c["state"], c["value"]) == ("carry", 357) and "ทดลองงานถึง 12/11/2026 — ยังไม่มีอัตราหลังทดลองงาน: ใส่ในหน้าพนักงาน" in c["note"]
    assert p["go"]["rate"][0] == {"to": "employee", "emp": KK073, "part": "rates"}
    assert p["money"]["items"]["wage"]["state"] == "carry"                              # the green 357 x 28 is gone
    undone = pm.undone_people([p])
    assert [u["code"] for u in undone] == [KK073]
    assert out["export"]["kk"]["ok"] is False and any(u.get("code") == KK073 for u in out["export"]["kk"]["undone"])
    # once the 400 is in, the rate cell says both and is no longer amber for that reason
    fixed = one(pw.build(month_src(FIXED, [sheet18(off=[11, 12, 13])]), MONTH, AFTER), KK073)["cells"]["rate"]
    assert fixed["state"] == "ok" and fixed["text"] == "357 / 400"


# --------------------------------------------------------------------------------------------- 3. วันหยุด -> dated days
def test_day_numbers_of_a_pay_period():
    assert pw.period_day(26, START, END) == date(2026, 10, 26) and pw.period_day(11, START, END) == date(2026, 11, 11)
    assert pw.period_day(31, START, END) == date(2026, 10, 31) and pw.period_day(25, START, END) == date(2026, 11, 25)
    feb = pw.period_bounds("2027-03")                                                 # 26/02/2027 - 25/03/2027: February has 28 days
    assert pw.period_day(28, *feb) == date(2027, 2, 28) and pw.period_day(29, *feb) is None and pw.period_day(31, *feb) is None
    assert pw.off_list([13, "11", 12, 12, 30, 0, 32, True, "x", 1.5]) == [30, 11, 12, 13]   # the period's order, each once
    assert pw.off_list([]) == [] and pw.off_list("") is None and pw.off_list(None) is None


def test_his_dates_are_his_days_less_the_days_off_when_the_count_agrees():
    w = {"days": 28, "off": [11, 12, 13]}
    kd = pw.kk_days(w, START, END, START, END)
    assert kd["state"] == "ok" and kd["count"] == 28 and len(kd["dated"]) == 28
    assert date(2026, 11, 11) not in {d for d, _w, _k in kd["dated"]} and kd["dated"][0] == (START, 1.0, "kk")
    assert pw.kk_days({"days": 27, "off": [11, 12, 13]}, START, END, START, END)["state"] == "mismatch"
    assert pw.kk_days({"days": 28, "off": None}, START, END, START, END)["state"] == "none"
    assert pw.kk_days({"days": 32, "off": []}, START, END, START, END)["state"] == "over"       # a day off worked: no dates to give
    assert pw.kk_days({"days": 31, "off": []}, START, END, START, END)["state"] == "ok"
    # someone who started on 01/11: his span only
    assert pw.kk_days({"days": 22, "off": [11, 12, 13]}, date(2026, 11, 1), END, START, END)["state"] == "ok"
    words = pw.kk_days_words(pw.kk_days({"days": 27, "off": [11, 12, 13], "off_typed": True}, START, END, START, END))
    assert words == "วันหยุดที่ใส่ (11, 12, 13) เหลือวันทำงาน 28 วัน แต่กระดาษเขียน 27 วัน — ตรวจวันหยุด / วันทำงานกับกระดาษ"
    read = pw.kk_days_words(pw.kk_days({"days": 27, "off": [11, 12, 13]}, START, END, START, END))      # off the grid, not typed
    assert read.startswith("วันหยุดที่อ่านจากใบลงเวลา (11, 12, 13) เหลือวันทำงาน 28 วัน")


def test_the_forms_blank_row_for_a_day_the_period_has_not_is_no_day_off():
    dec = pw.period_bounds("2026-12")                                                 # 26/11 - 25/12: November has no 31
    kd = pw.kk_days({"days": 24, "off": [29, 31, 5, 6, 8, 13, 20]}, *dec, *dec)       # SB-KK057 as read
    assert (kd["state"], kd["count"], kd["bad"], kd["said"]) == ("ok", 24, [], "29, 5, 6, 8, 13, 20")
    assert pw.kk_days({"days": 30, "off": [31]}, *dec, *dec)["state"] == "ok"
    # a real difference is still a doubt, and the words leave the 31 out (SB-KK006)
    odd = pw.kk_days({"days": 26, "off": [28, 29, 31, 5, 6, 13, 20]}, *dec, *dec)
    assert odd["state"] == "mismatch" and "(28, 29, 5, 6, 13, 20) เหลือวันทำงาน 24 วัน แต่กระดาษเขียน 26 วัน" in pw.kk_days_words(odd)
    feb = pw.period_bounds("2027-03")                                                 # 26/02 - 25/03: no 29, 30, 31
    assert pw.kk_days({"days": 28, "off": [29, 30, 31]}, *feb, *feb)["state"] == "ok"
    # a period that has the day: the 31 is a day off like any other
    assert pw.kk_days({"days": 30, "off": [31]}, START, END, START, END)["state"] == "ok"
    assert pw.kk_days({"days": 31, "off": [31]}, START, END, START, END)["state"] == "mismatch"


def test_kk073_is_split_by_his_days_off_16_x_357_and_12_x_400():
    out = pw.build(month_src(FIXED, [sheet18(off=[11, 12, 13])]), MONTH, AFTER)
    p = one(out, KK073)
    wage = p["money"]["items"]["wage"]
    assert (wage["state"], wage["value"]) == ("ok", 10512.0)
    # his last day at 357 worked is 10/11, his first at 400 is 14/11 (11, 12, 13 off)
    assert wage["how"] == "16 วัน × 357 (ถึง 10/11/2026) + 12 วัน × 400 (ตั้งแต่ 14/11/2026)"
    assert [(x["rate"], x["days"], x["from"], x["to"]) for x in wage["parts"]] == [(357.0, 16.0, "2026-10-26", "2026-11-10"), (400.0, 12.0, "2026-11-14", "2026-11-25")]
    assert "เอกสารสิ้นเดือน − วันหยุด" in wage["src"]
    d = p["cells"]["days"]
    assert (d["state"], d["value"]) == ("ok", 28) and "วันหยุด 11, 12, 13: ทำงาน 28 วัน ตรงกับกระดาษ — แยกค่าแรงตามวันที่" in d["note"]


def test_with_no_days_off_known_the_wage_says_to_type_them_on_his_trip_sheet():
    out = pw.build(month_src(FIXED, [sheet18()]), MONTH, AFTER)                      # an old read: no "off"
    p = one(out, KK073)
    wage = p["money"]["items"]["wage"]
    say = "อัตราเปลี่ยนกลางงวด แต่วันทำงานแก่งคอยเป็นจำนวนวัน (28 วัน) — ใส่ วันหยุด ในใบลงเวลา (เอกสาร 340 หน้า 18) ที่หน้าตรวจเอกสาร แล้วแยกค่าแรงตามวันที่ได้"
    assert (wage["state"], wage["why"]) == ("miss", say)
    assert p["cells"]["days"]["state"] == "carry" and say in p["cells"]["days"]["note"]
    assert {"to": "check", "file": "f340", "n": 18, "say": "ใบลงเวลา"} in p["go"]["days"]
    # a count that does not agree: amber with both counts, and still not split
    bad = one(pw.build(month_src(FIXED, [sheet18(off=[11, 12])]), MONTH, AFTER), KK073)
    assert bad["cells"]["days"]["state"] == "carry" and "เหลือวันทำงาน 29 วัน แต่กระดาษเขียน 28 วัน" in bad["cells"]["days"]["note"]
    assert bad["money"]["items"]["wage"]["state"] == "miss" and "แยกค่าแรงตามอัตราไม่ได้" in bad["money"]["items"]["wage"]["why"]
    # one rate all period: the days off change nothing (no split needed), a wrong count is still a doubt
    one_rate = one(pw.build(month_src([rate(KK073, 400, "2026-08-26")], [sheet18(off=[11, 12, 13])]), MONTH, AFTER), KK073)
    assert one_rate["money"]["items"]["wage"]["value"] == 11200.0 and one_rate["cells"]["days"]["state"] == "ok"


def test_the_owners_typed_days_off_split_the_wage():
    fix = inbox_ai.clean_work_edits({"month": MONTH, "ai_pages": [sheet18()]}, {"18": {"edits": {"0": {"off": "11-13"}}}})
    assert fix == {"18": {"edits": {"0": {"off": [11, 12, 13]}}, "added": []}}
    out = pw.build(month_src(FIXED, [sheet18()], edits=fix), MONTH, AFTER)
    assert one(out, KK073)["money"]["items"]["wage"]["value"] == 10512.0
    # a fix that blanks it: not known again (the reader's list is overridden)
    blank = inbox_ai.clean_work_edits({"month": MONTH, "ai_pages": [sheet18(off=[11, 12, 13])]}, {"18": {"edits": {"0": {"off": ""}}}})
    assert one(pw.build(month_src(FIXED, [sheet18(off=[11, 12, 13])], edits=blank), MONTH, AFTER), KK073)["money"]["items"]["wage"]["state"] == "miss"


def test_a_kk_non_driver_types_his_days_off_on_his_summary_row():
    """KK non-drivers are paid from the summary (no grid): the reader's off there is never taken; the owner's typed one is."""
    p = kk("SB-KK013", "อาซู", start_date="2026-01-05")
    rates = [rate("SB-KK013", 325, "2026-01-05"), rate("SB-KK013", 350, "2026-11-01")]
    table = kk_page([("SB-KK013", "นายอาซู", "30", "48", "", "", False)])
    table["work_rows"][0]["off"] = [5]                                                 # a summary row: ignored
    s = month_src(rates, [table], people=[p], rules=[rule("SB-KK013", "KK-PROD", ot_rate=40)])
    got = one(pw.build(s, MONTH, AFTER), "SB-KK013")
    assert got["money"]["items"]["wage"]["state"] == "miss"
    assert got["money"]["items"]["wage"]["why"].endswith("ใส่ วันหยุด ในบันทึกการทำงาน (เอกสาร 340 หน้า 7) ที่หน้าตรวจเอกสาร แล้วแยกค่าแรงตามวันที่ได้")
    fix = inbox_ai.clean_work_edits({"month": MONTH, "ai_pages": [table]}, {"7": {"edits": {"0": {"off": "5"}}}})
    s2 = month_src(rates, [table], edits=fix, people=[p], rules=[rule("SB-KK013", "KK-PROD", ot_rate=40)])
    wage = one(pw.build(s2, MONTH, AFTER), "SB-KK013")["money"]["items"]["wage"]
    # 26/10 - 31/10 = 6 days x 325, 01/11 - 25/11 less 05/11 = 24 days x 350
    assert (wage["state"], wage["value"], wage["how"]) == ("ok", 6 * 325 + 24 * 350, "6 วัน × 325 (ถึง 31/10/2026) + 24 วัน × 350 (ตั้งแต่ 01/11/2026)")


# --------------------------------------------------------------------------------------------- the reader and the typed field
def test_the_reader_returns_the_days_off_of_a_trip_sheet():
    w = inbox_ai._WORK
    assert w["properties"]["off"] == {"type": "array", "items": {"type": "integer"}, "description": w["properties"]["off"]["description"]}
    assert "off" in w["required"] and set(w["required"]) == set(w["properties"])     # structured outputs: every field required
    assert "หยุด" in w["properties"]["off"]["description"] and "always [] on the summary table" in w["properties"]["off"]["description"]
    assert "off = the DAYS OFF from the day-by-day grid" in inbox_ai.PROMPT and "bonus \"\", off []" in inbox_ai.PROMPT
    unions = json.dumps(inbox_ai.PAGE_SCHEMA).count('"anyOf"')
    assert unions <= inbox_ai.MAX_UNIONS


@pytest.mark.parametrize("typed, got", [("11, 12, 13", [11, 12, 13]), ("11-13", [11, 12, 13]), ("11 - 13, 20", [11, 12, 13, 20]),
                                        ("13,11 12", [11, 12, 13]), ("30-2", [30, 31, 1, 2]), ("0", []), ("ไม่มี", []), ("", ""), ("-", ""),
                                        ([13, 11], [11, 13]), ("11–13", [11, 12, 13])])
def test_days_off_typed_are_day_numbers_and_ranges(typed, got):
    assert inbox_ai.clean_off(typed, "x", (START, END)) == got


@pytest.mark.parametrize("typed, says, month", [("13-11", "ช่วงวันหยุด 13-11 ย้อนกลับ", MONTH), ("32", "วันหยุด 32 ไม่ใช่วันที่ (1-31)", MONTH),
                                               ("สิบเอ็ด", "อ่านไม่ได้: สิบเอ็ด", MONTH), ("1.5", "อ่านไม่ได้: 1.5", MONTH)])
def test_days_off_out_of_the_period_are_refused(typed, says, month):
    pv = {"month": month, "ai_pages": [sheet18()]}
    with pytest.raises(ValueError, match=re.escape(says)):
        inbox_ai.clean_work_edits(pv, {"18": {"edits": {"0": {"off": typed}}}})
    with pytest.raises(ValueError, match="วันหยุดต้องเป็นเลขวันที่"):
        inbox_ai.clean_off([True], "x", None)


def test_a_range_over_a_short_february_keeps_only_its_days():
    feb = pw.period_bounds("2027-03")
    assert inbox_ai.clean_off("27-2", "x", feb) == [27, 28, 1, 2]
    # the form's blank rows 29 - 31 are left out, never refused (a box read "31, 23" before 29 Dec 2026 still saves); a 31 the period has stays
    assert inbox_ai.clean_off("29", "x", feb) == [] and inbox_ai.clean_off("26-31", "x", feb) == [26, 27, 28]
    assert inbox_ai.clean_off("31, 23", "x", pw.period_bounds("2026-12")) == [23]
    assert inbox_ai.clean_off("31, 23", "x", pw.period_bounds("2027-01")) == [31, 23]
    assert inbox_ai.clean_off("29", "x", None) == [29]                               # no month known: the number only


# --------------------------------------------------------------------------------------------- 2. the panel
def watch_people():
    return [kk073(),
            kk("SB-KK090", "ใหม่ ทดสอบ", start_date="2026-11-10"),                        # new, no rate yet
            kk("SB-KK091", "เก่า ทดสอบ", start_date="2026-01-01", status="resigned", end_date="2026-11-05"),
            emp("S1", "สระบุรี ทดสอบ", start_date="2025-01-01"),                         # a raise inside the period
            emp("S2", "ทดลอง นาน", start_date="2026-05-01"),                              # probation rate, no end date, 6 months
            emp("S3", "ปกติ", start_date="2025-01-01")]                                  # nothing changes: not listed


def watch_rates(fixed=False):
    return {KK073: FIXED if fixed else BEFORE, "SB-KK091": [rate("SB-KK091", 330, "2026-01-01")],
            "S1": [rate("S1", 390, "2025-01-01"), rate("S1", 400, "2026-11-01")], "S2": [probation_rate("S2", 350, "2026-05-01")],
            "S3": [rate("S3", 390, "2025-01-01")]}


def test_the_panel_lists_what_changes_in_the_period_per_branch():
    rules = {KK073: rule(KK073, "KK-DRV"), "SB-KK091": rule("SB-KK091", "KK-PROD"), "S1": rule("S1"), "S2": rule("S2"), "S3": rule("S3")}
    w = pw.month_watch(watch_people(), watch_rates(), rules, START, END)
    assert [b["branch"] for b in w["branches"]] == ["สระบุรี", "แก่งคอย"] and w["failed"] is False
    sb, kkb = w["branches"]
    assert [(x["kind"], x["state"], x["code"], x["text"]) for x in sb["lines"]] == [
        ("probation", "carry", "S2", "ใช้อัตราทดลองงานตั้งแต่ 01/05/2026 (เกิน 4 เดือน) แต่ไม่มีวันครบทดลองงาน — ใส่วันครบทดลองงานและอัตราหลังทดลองงานในหน้าพนักงาน"),
        ("rate", "info", "S1", "390 → 400 ตั้งแต่ 01/11/2026")]                       # a notice, never a green "checked"
    assert [(x["kind"], x["state"], x["code"], x["text"]) for x in kkb["lines"]] == [
        ("probation", "carry", KK073, "ทดลองงานถึง 12/11/2026 — ยังไม่มีอัตราหลังทดลองงาน: ใส่ในหน้าพนักงาน"),
        ("new", "carry", "SB-KK090", "เริ่มงาน 10/11/2026 · ยังไม่มีอัตราค่าแรง · ยังไม่ได้ตั้งกลุ่มคิดเงิน"),
        ("left", "info", "SB-KK091", "ลาออก วันสุดท้าย 05/11/2026")]
    assert kkb["counts"] == {"paper": 0, "probation": 1, "rate": 0, "new": 1, "left": 1, "undated": 0} and (kkb["amber"], sb["amber"], w["amber"]) == (2, 1, 3)
    assert kkb["lines"][0]["go"] == [{"to": "employee", "emp": KK073, "part": "rates"}, {"to": "pay-row", "emp": KK073}]
    assert kkb["lines"][1]["go"] == [{"to": "employee", "emp": "SB-KK090"}, {"to": "employee", "emp": "SB-KK090", "part": "rates"},
                                     {"to": "pay-row", "emp": "SB-KK090"}]
    assert kkb["lines"][0]["who"] == "SB-KK073 ทศพร ทดสอบ"
    assert not any(x["look"] for b in w["branches"] for x in b["lines"]) and w["look"] == 0
    assert pw.month_watch(watch_people(), None, rules, START, END) == {"start": "2026-10-26", "end": "2026-11-25", "failed": True, "amber": 0,
                                                                       "look": 0, "branches": []}


def test_once_the_rate_is_in_the_panel_asks_for_his_dates_and_then_shows_the_split():
    rules = {KK073: rule(KK073, "KK-DRV")}
    people, rates = [kk073()], {KK073: FIXED}
    trips = lambda *pages: pw.kk_match(pw.trip_records([kk_file(*pages)]), people)["by_code"]       # noqa: E731
    w = pw.month_watch(people, rates, rules, START, END, {}, trips(sheet18()))
    lines = [(x["kind"], x["state"], x["text"]) for x in w["branches"][0]["lines"]]
    assert lines == [("probation", "ok", "ทดลองงานถึง 12/11/2026 → 400 ตั้งแต่ 13/11/2026 (เดิม 357)"),
                     ("undated", "carry", "วันทำงานเป็นจำนวน (28 วัน) — ใส่ วันหยุด ในใบลงเวลา (เอกสาร 340 หน้า 18)")]
    assert w["branches"][0]["lines"][1]["go"] == [{"to": "check", "file": "f340", "n": 18, "say": "ใบลงเวลา"}, {"to": "pay-row", "emp": KK073}]
    ok = pw.month_watch(people, rates, rules, START, END, {}, trips(sheet18(off=[11, 12, 13])))
    assert ok["branches"][0]["lines"][1]["state"] == "ok" and ok["amber"] == 0
    assert ok["branches"][0]["lines"][1]["text"] == "วันหยุด 11, 12, 13 → ทำงาน 28 วัน ตรงกับกระดาษ · 16 วัน × 357 + 12 วัน × 400"
    off = pw.month_watch(people, rates, rules, START, END, {}, trips(sheet18(off=[11])))
    assert off["branches"][0]["lines"][1]["text"].startswith("วันหยุดที่อ่านจากใบลงเวลา (11) เหลือวันทำงาน 30 วัน แต่กระดาษเขียน 28 วัน")
    # the 400 entered from the period's first day (as it is live on 29 Nov 2026): said with its date, to be looked at
    early = pw.month_watch(people, {KK073: BEFORE + [rate(KK073, 400, "2026-10-26")]}, rules, START, END, {}, {})
    assert [(x["kind"], x["state"], x["look"], x["text"]) for x in early["branches"][0]["lines"]] == [
        ("probation", "info", True, "ทดลองงานถึง 12/11/2026 · 400 ตั้งแต่ 26/10/2026 (เริ่มก่อนครบทดลองงาน — ตรวจวันที่เริ่มอัตรา)")]
    assert (early["amber"], early["look"], early["branches"][0]["look"]) == (0, 1, 1)      # not to fix, but it opens the panel
    plain = pw.month_watch(people, {KK073: [rate(KK073, 400, "2026-08-26")]}, rules, START, END, {}, {})
    assert plain["branches"][0]["lines"][0]["text"] == "ทดลองงานถึง 12/11/2026 · 400 ตั้งแต่ 26/08/2026 (ไม่ใช่อัตราทดลองงาน)"
    assert (plain["branches"][0]["lines"][0]["state"], plain["look"]) == ("info", 0)
    none = pw.month_watch(people, rates, rules, START, END, {}, {})
    assert none["branches"][0]["lines"][1]["text"] == "อัตราเปลี่ยนกลางงวด แต่ยังไม่มีวันทำงานจากเอกสารสิ้นเดือน"


def test_the_pay_page_answer_carries_the_panel():
    out = pw.build(month_src(FIXED, [sheet18(off=[11, 12, 13])]), MONTH, AFTER)
    assert out["watch"]["amber"] == 0 and [x["kind"] for x in out["watch"]["branches"][0]["lines"]] == ["probation", "undated"]
    before = pw.build(month_src(BEFORE, [sheet18()]), MONTH, AFTER)
    assert before["watch"]["amber"] == 1 and before["watch"]["branches"][0]["lines"][0]["state"] == "carry"


# --------------------------------------------------------------------------------------------- the check page's panel (file_watch)
def file_row(**kw):
    pages = [sheet18()]
    return {"id": FILE, "file_name": "เอกสาร 340.pdf", "status": "read", "month": MONTH, "half": "end", "branches": ["แก่งคอย"],
            "uploaded_at": "2026-11-29T08:57:00", **kw}, {"month": MONTH, "half": "end", "ai_pages": pages}


def test_which_files_show_the_panel():
    row, pv = file_row()
    assert pw.watch_file(row, pv) == (MONTH, ["แก่งคอย"])
    assert pw.watch_file({**row, "status": "booked"}, pv) == (MONTH, ["แก่งคอย"])
    assert pw.watch_file({**row, "status": "needs_choice"}, pv) is None
    assert pw.watch_file({**row, "branches": []}, {**pv, "branch": None}) is None
    assert pw.watch_file({**row, "month": None}, {**pv, "month": None}) is None
    mid = {**row, "half": "mid"}
    assert pw.watch_file(mid, {**pv, "half": "mid", "ai_pages": [{"n": 1, "page_kind": "expense"}]}) is None
    assert pw.watch_file(mid, {**pv, "half": "mid", "ai_pages": [{"n": 5, "page_kind": "advance", "advance_rows": [{"code": "SB-FR001"}]}]}) == (MONTH, ["แก่งคอย"])
    assert pw.watch_file(mid, {**pv, "half": "mid", "ai_pages": []}, {"7": {"kind": "table"}}) == (MONTH, ["แก่งคอย"])


@pytest.fixture
def people_db(monkeypatch):
    tables = {"employees": [kk073(), emp("S1", "สระบุรี", start_date="2025-01-01")],
              "employee_rates": FIXED + [rate("S1", 390, "2025-01-01"), rate("S1", 400, "2026-11-01")],
              "employee_pay_rules": [{"employee_id": KK073, "pay_group": "KK-DRV"}, {"employee_id": "S1", "pay_group": "DAY"}]}
    seen = []

    def select_all(table, params, page=1000):
        seen.append((table, params["select"]))
        if table not in tables:
            raise supabase.SupabaseError("no such table")
        return [dict(r) for r in tables[table]]
    monkeypatch.setattr(supabase, "select_all", select_all)
    return seen


def test_the_check_page_panel_is_the_files_branches_only_and_reads_only(people_db):
    row, pv = file_row()
    got = pw.file_watch(row, pv)
    assert got["month"] == MONTH and [b["branch"] for b in got["branches"]] == ["แก่งคอย"]      # สระบุรี's S1 is not this file's
    assert [x["kind"] for x in got["branches"][0]["lines"]] == ["probation", "undated"] and got["amber"] == 1
    assert {t for t, _s in people_db} == {"employees", "employee_rates", "employee_pay_rules", "inbox_files"}
    assert all("*" not in s for _t, s in people_db)
    # the owner's saved วันหยุด on this file: the split is shown
    fixed = {**pv, "line_edits": {"work": {"18": {"edits": {"0": {"off": [11, 12, 13]}}, "added": []}}}}
    assert pw.file_watch(row, fixed)["amber"] == 0
    # a branch of the file with nothing to say is still listed, empty
    sb = pw.file_watch({**row, "branches": ["สระบุรี", "แก่งคอย"]}, pv)
    assert [(b["branch"], len(b["lines"])) for b in sb["branches"]] == [("สระบุรี", 1), ("แก่งคอย", 2)]
    assert pw.file_watch({**row, "status": "stored"}, pv) is None


def test_the_check_page_panel_never_fails_the_page(monkeypatch):
    def broken(table, params, page=1000):
        raise supabase.SupabaseError("down")
    monkeypatch.setattr(supabase, "select_all", broken)
    row, pv = file_row()
    assert pw.file_watch(row, pv) is None


def test_inbox_get_gives_the_panel_to_who_may_see_pay_only(monkeypatch):
    row, pv = file_row()
    stored = {**row, "kind": "scan", "preview": {**pv, "acc_docs_batch": {"pages": []}}, "batches": [], "choices": {}}
    monkeypatch.setattr(inbox, "_get", lambda fid: stored)
    monkeypatch.setattr(inbox, "_running_ids", lambda: set())
    monkeypatch.setattr(inbox_ai, "_vehicles", lambda: [])
    calls = []
    monkeypatch.setattr(pw, "file_watch", lambda r, p, wp: calls.append(r["id"]) or {"month": MONTH, "branches": [], "amber": 0})
    got = inbox.get(FILE)
    assert got["pay_watch"] == {"month": MONTH, "branches": [], "amber": 0} and calls == [FILE]
    assert "pay_watch" not in inbox.get(FILE, see_pay=False)
    monkeypatch.setattr(pw, "file_watch", lambda r, p, wp: 1 / 0)
    assert inbox.get(FILE)["pay_watch"] is None                                        # a panel that fails: the page still opens


# --------------------------------------------------------------------------------------------- the pages, in Node
@pytest.mark.skipif(NODE is None, reason="Node is not installed")
def test_the_panel_as_the_pages_draw_it(tmp_path):
    w = {"start": "2026-10-26", "end": "2026-11-25", "failed": False, "amber": 1, "branches": [{"branch": "แก่งคอย", "amber": 1, "lines": [
        {"kind": "probation", "state": "ok", "id": EMP, "code": KK073, "who": "SB-KK073 ทศพร", "text": "ทดลองงานถึง 12/11/2026 → 400 ตั้งแต่ 13/11/2026",
         "go": [{"to": "employee", "emp": EMP, "part": "rates"}, {"to": "pay-row", "emp": EMP}]},
        {"kind": "undated", "state": "carry", "id": EMP, "code": KK073, "who": "SB-KK073 ทศพร", "text": "ใส่ วันหยุด",
         "go": [{"to": "check", "file": FILE, "n": 18, "say": "ใบลงเวลา"}, {"to": "pay-row", "emp": "x"}]}]}]}
    got = page_run("[pwWatchModel(DATA.w, '2026-11', null), pwWatchModel(DATA.w, '2026-11', false).open, pwWatchModel({...DATA.w, amber: 0, "
                   "branches: [{branch: 'สระบุรี', lines: []}]}, '2026-11', null), pwWatchModel(null, '2026-11'), "
                   "pwWatchModel({failed: true, branches: []}, '2026-11', null).say, pwGoHref({to: 'employee', emp: DATA.e}, '2026-11')]",
                   {"w": w, "e": EMP}, tmp_path)
    m, folded, quiet, none, failed, emp_link = got
    assert (m["amber"], m["open"], m["say"], m["lines"]) == (1, True, "ต้องแก้ 1 รายการ", 2)
    assert m["chips"] == [{"kind": "probation", "label": "ครบทดลองงาน", "n": 1}, {"kind": "undated", "label": "แยกค่าแรงตามวันที่", "n": 1}]
    rows = m["branches"][0]["rows"]
    assert rows[0]["links"] == [{"href": f"#employee={EMP}/rates", "label": "ค่าแรง หน้าพนักงาน"}, {"href": f"#payroll/2026-11/emp={EMP}", "label": "แถวในหน้าเงินเดือน"}]
    assert rows[1]["links"] == [{"href": f"#accounts-in/check={FILE}/page=18", "label": "ใบลงเวลา หน้า 18"}]     # a bad id: no link
    assert rows[1]["state"] == "carry" and rows[1]["label"] == "แยกค่าแรงตามวันที่"
    assert folded is False and (quiet["open"], quiet["say"]) == (False, "งวดนี้ไม่มีอะไรเปลี่ยน") and none is None
    assert failed == "โหลดอัตราค่าแรงไม่สำเร็จ — ยังตรวจไม่ได้" and emp_link == {"href": f"#employee={EMP}", "label": "หน้าพนักงาน"}


@pytest.mark.skipif(NODE is None, reason="Node is not installed")
def test_the_check_page_reads_days_off_as_typed(tmp_path):
    from tests.test_inbox_check_page import run as ick_run
    got = ick_run("['11, 12, 13', '11-13', '13 11 12', '30-2', '0', 'ไม่มี', '', '-', 'x1', '13-11', '32'].map(ickOffText)"
                  ".concat([ickOffText([13, 11, 12]), ickOffText([]), ickWorkNorm('off', [11, 12, 13]) === ickWorkNorm('off', '11-13'),"
                  " ickWorkEq('off', [11, 12, 13], '11, 12'), ICK_WORK_FIELDS.includes('off'), ICK_WORK_GRID.trip.map((c) => c[0]).join(' ')])", {}, tmp_path)
    assert got == ["11, 12, 13", "11, 12, 13", "11, 12, 13", "30, 31, 1, 2", "0", "0", "", "", "x1", "13-11", "32",
                   "11, 12, 13", "0", True, False, True, "code name days trip ot bonus act"]


# --------------------------------------------------------------------------------------------- review fixes (29 Nov 2026)
# 1. the rate dialog saves a raise typed on the probation's last day (its default date) as kind "probation", from that very day
RAISE_ON_END = BEFORE + [rate(KK073, 400, "2026-11-12", kind="probation", id="p2-KK073")]


def test_a_raise_from_the_probations_last_day_is_the_rate_after_it():
    p = kk073()
    assert pw.probation_flag(p, RAISE_ON_END, END) is None                                     # 11/2026
    assert pw.probation_flag(p, RAISE_ON_END, date(2026, 12, 25)) is None                      # and every month after
    assert pw.rates_after_probation(RAISE_ON_END, date(2026, 11, 12)) == [RAISE_ON_END[1]]
    # his only rate is never "after" his probation, whatever its date
    assert pw.rates_after_probation([probation_rate(KK073, since="2026-11-12")], date(2026, 11, 12)) == []
    assert pw.probation_flag(p, BEFORE + [rate(KK073, 400, "2026-11-11", kind="probation", id="p3")], END)["kind"] == "no_after"
    w = pw.month_watch([p], {KK073: RAISE_ON_END}, {KK073: rule(KK073, "KK-DRV")}, START, END)
    line = w["branches"][0]["lines"][0]
    assert (line["kind"], line["state"], line["text"]) == ("probation", "ok", "ทดลองงานถึง 12/11/2026 → 400 ตั้งแต่ 12/11/2026 (เดิม 357)")
    assert [x["kind"] for x in w["branches"][0]["lines"] if x["state"] == "carry"] == ["undated"]      # only his dates, no papers given
    cell = one(pw.build(month_src(RAISE_ON_END, [sheet18()]), MONTH, AFTER), KK073)["cells"]["rate"]
    assert "ยังไม่มีอัตราหลังทดลองงาน" not in (cell["note"] or "")


# 2. the check page's panel reads the month's papers, not only the file opened
def test_the_check_page_panel_uses_the_months_papers_as_the_pay_page_does(people_db, monkeypatch):
    saved = {**kk_file(sheet18()), "work_edits": {"18": {"edits": {"0": {"off": [11, 12, 13]}}, "added": []}}}   # เอกสาร 340, fixed
    real = supabase.select_all

    def with_scans(table, params, page=1000):
        if table == "inbox_files":
            people_db.append((table, params["select"]))
            assert params["month"] == f"eq.{MONTH}" and params["kind"] == "eq.scan" and "*" not in params["select"]
            return [dict(saved)]
        return real(table, params, page)
    monkeypatch.setattr(supabase, "select_all", with_scans)
    # the KK mid-month advance list opened: none of his papers in it, yet his line is the pay page's -- split, green
    mid = {"id": "fmid", "file_name": "[KK] รายการเบิกกลางเดือน.pdf", "status": "read", "month": MONTH, "half": "mid", "branches": ["แก่งคอย"],
           "uploaded_at": "2026-11-16T08:00:00"}
    mid_pv = {"month": MONTH, "half": "mid", "ai_pages": [{"n": 1, "page_kind": "advance", "advance_rows": [{"code": KK073}]}]}
    got = pw.file_watch(mid, mid_pv)
    lines = got["branches"][0]["lines"]
    assert got["amber"] == 0 and [(x["kind"], x["state"]) for x in lines] == [("probation", "ok"), ("undated", "ok")]
    assert lines[1]["text"] == "วันหยุด 11, 12, 13 → ทำงาน 28 วัน ตรงกับกระดาษ · 16 วัน × 357 + 12 วัน × 400" and got["file"] == "fmid"
    # the file opened is read from its own preview (the saved one), the DB's copy of it set aside: here 340 without the fix
    row, pv = file_row(id="f340")
    assert pw.file_watch(row, pv)["amber"] == 1


def test_the_check_page_panel_falls_back_to_the_file_when_the_scans_cannot_be_read(people_db):
    row, pv = file_row()                                       # people_db has no inbox_files: that read fails, the panel still shows
    fixed = {**pv, "line_edits": {"work": {"18": {"edits": {"0": {"off": [11, 12, 13]}}, "added": []}}}}
    assert pw.file_watch(row, pv)["amber"] == 1 and pw.file_watch(row, fixed)["amber"] == 0


# 3. "0" typed where the paper writes more days than the period has: its own words, never "type วันหยุด"
def test_more_days_than_the_period_and_no_day_off_says_why_it_cannot_split():
    fix = inbox_ai.clean_work_edits({"month": MONTH, "ai_pages": [sheet18(days="32")]}, {"18": {"edits": {"0": {"off": "0"}}}})
    p = one(pw.build(month_src(FIXED, [sheet18(days="32")], edits=fix), MONTH, AFTER), KK073)
    wage = p["money"]["items"]["wage"]
    want = ("กระดาษเขียน 32 วัน มากกว่าวันในงวดของเขา (31 วัน) และไม่มีวันหยุด — วันหยุดที่มาทำงาน ไม่มีวันที่ จึงแยกค่าแรงตามอัตราไม่ได้:"
            " ตรวจจำนวนวันกับกระดาษ หรือถาม HQ ว่าวันที่เกินคิดอัตราไหน")
    assert wage["state"] == "miss" and wage["why"] == want and "ใส่ วันหยุด" not in wage["why"]
    assert want in p["cells"]["days"]["note"] and p["cells"]["days"]["state"] != "ok"
    trips = pw.kk_match(pw.trip_records([{**kk_file(sheet18(days="32")), "work_edits": fix}]), [kk073()])["by_code"]
    w = pw.month_watch([kk073()], {KK073: FIXED}, {KK073: rule(KK073, "KK-DRV")}, START, END, {}, trips)
    assert [(x["kind"], x["state"], x["text"]) for x in w["branches"][0]["lines"]][1] == ("undated", "carry", want)
    # no rate change: the count is paid as before, nothing said
    plain = one(pw.build(month_src([rate(KK073, 400, "2026-08-26")], [sheet18(days="32")], edits=fix), MONTH, AFTER), KK073)
    assert plain["money"]["items"]["wage"]["state"] != "miss" and "มากกว่าวันในงวด" not in (plain["cells"]["days"]["note"] or "")


# 4. days off typed vs read off the grid
def test_a_typed_day_off_is_said_as_typed():
    rows = [{"code": "073", "name": "ทศพร", "days": "28", "off": [11]}]
    assert pw.edit_work_rows(rows, {"edits": {"0": {"off": [11, 12]}}})[0]["off_typed"] is True
    assert "off_typed" not in pw.edit_work_rows(rows, {"edits": {"0": {"days": "27"}}})[0]
    assert pw.edit_work_rows([], {"added": [{"code": "073", "off": [1]}]})[0]["off_typed"] is True
    fix = inbox_ai.clean_work_edits({"month": MONTH, "ai_pages": [sheet18(off=[11, 12, 13])]}, {"18": {"edits": {"0": {"off": "11"}}}})
    typed = one(pw.build(month_src(FIXED, [sheet18(off=[11, 12, 13])], edits=fix), MONTH, AFTER), KK073)["cells"]["days"]
    assert "วันหยุดที่ใส่ (11) เหลือวันทำงาน 30 วัน แต่กระดาษเขียน 28 วัน" in typed["note"] and typed["state"] == "carry"
    read = one(pw.build(month_src(FIXED, [sheet18(off=[11])]), MONTH, AFTER), KK073)["cells"]["days"]
    assert "วันหยุดที่อ่านจากใบลงเวลา (11) เหลือวันทำงาน 30 วัน" in read["note"]


# the pages, in Node: notices are no green tick, links to the same file turn the page, วันหยุด is a line
@pytest.mark.skipif(NODE is None, reason="Node is not installed")
def test_notices_and_lines_to_look_at_are_drawn_as_such(tmp_path):
    def line(kind, state, look=False):
        return {"kind": kind, "state": state, "look": look, "id": EMP, "code": KK073, "who": "SB-KK073", "text": "x", "go": []}
    w = {"failed": False, "branches": [{"branch": "แก่งคอย", "lines": [line("probation", "info", True), line("rate", "info"), line("left", "info")]}]}
    ok = {"failed": False, "branches": [{"branch": "แก่งคอย", "lines": [line("probation", "ok"), line("left", "info")]}]}
    amber = {"failed": False, "branches": [{"branch": "แก่งคอย", "lines": [line("new", "carry"), line("probation", "info", True)]}]}
    got = page_run("[DATA.w, DATA.ok, DATA.amber].map((x) => { const m = pwWatchModel(x, '2026-11', null);"
                   " return [m.say, m.open, m.amber, m.look, m.info, m.branches[0].rows.map((r) => r.state)]; }).concat([PW_WATCH_MARK])",
                   {"w": w, "ok": ok, "amber": amber}, tmp_path)
    look, quiet, fix, marks = got
    assert look == ["ไม่มีอะไรต้องแก้ · ควรตรวจ 1 · แจ้งให้ทราบ 2 รายการ", True, 0, 1, 2, ["look", "info", "info"]]
    assert quiet == ["ไม่มีอะไรต้องแก้ · แจ้งให้ทราบ 1 รายการ", False, 0, 0, 1, ["ok", "info"]]
    assert fix == ["ต้องแก้ 1 รายการ · ควรตรวจ 1", True, 1, 1, 0, ["carry", "look"]]
    assert marks == {"carry": ["carry", "ต้องแก้"], "look": ["warn", "ควรตรวจ"], "info": ["info", "แจ้งให้ทราบ"], "ok": ["ok", "เรียบร้อย"]}
    assert "ตรวจแล้ว" not in json.dumps(got, ensure_ascii=False)


@pytest.mark.skipif(NODE is None, reason="Node is not installed")
def test_the_check_page_keeps_its_fixes_on_a_link_to_its_own_page_and_knows_when_to_draw_days_off(tmp_path):
    from tests.test_inbox_check_page import run as ick_run
    other = "11111111-2222-3333-4444-555555555555"
    calls = [f"ickSameFilePage('#accounts-in/check={FILE}/page=18', '{FILE}')", f"ickSameFilePage('#accounts-in/check={FILE}', '{FILE}')",
             f"ickSameFilePage('#accounts-in/check={other}/page=18', '{FILE}')", f"ickSameFilePage('#payroll/2026-11/emp=x', '{FILE}')",
             f"ickSameFilePage('#accounts-in/check={FILE.upper()}/page=7', '{FILE}')",
             "ickWorkOffShown('trip', {v: {off: ''}, chg: new Set()}, false)", "ickWorkOffShown('table', {v: {off: ''}, chg: new Set()}, false)",
             "ickWorkOffShown('table', {v: {off: ''}, chg: new Set()}, true)", "ickWorkOffShown('table', {v: {off: [5]}, chg: new Set()}, false)",
             "ickWorkOffShown('table', {v: {off: '0'}, chg: new Set()}, false)", "ickWorkOffShown('table', {v: {off: ''}, chg: new Set(['off'])}, false)"]
    got = ick_run("[" + ", ".join(calls) + "]", {}, tmp_path)
    assert got == [18, "first", None, None, 7, True, False, True, True, True, True]


# --------------------------------------------------------------------------------------------- a slip pay still waits for (29 Dec 2026)
# owner: "if I havent pressed ถูกแล้ว since its required for the salary to work then warn me with the yellow dot"
def paper_lines(people, pages, rules, slips=None, table=None):
    trips = pw.kk_match(pw.trip_records([kk_file(*pages)]), people)["by_code"]
    rates = {p["id"]: [rate(p["id"], 400, "2025-01-01")] for p in people}
    w = pw.month_watch(people, rates, rules, START, END, table or {}, trips, slips)
    return [x for b in w["branches"] for x in b["lines"] if x["kind"] == "paper"], w


def test_a_slip_waiting_for_its_press_is_on_the_panel_exactly_when_the_pay_page_is_amber():
    p = kk("SB-KK022", "เตี้ย(วิน)", position="พนักงานขับรถ", start_date="2025-01-01")
    rules = {p["id"]: rule(p["id"], "KK-DRV")}
    named = trip_page(22, "022", "วิน เตีย", "31", "5375", bonus="yes")
    lines, w = paper_lines([p], [named], rules)
    assert [(x["state"], x["press"], x["at"]) for x in lines] == [("carry", True, {"file": "f340", "n": 22})] and w["amber"] == 1
    assert "กด ถูกแล้ว" in lines[0]["text"] and lines[0]["go"][0] == {"to": "check", "file": "f340", "n": 22, "say": "ใบลงเวลา"}
    unsure = trip_page(22, "022", "เตี้ย", "31", "5375", bonus="yes", unsure=True)
    assert paper_lines([{**p, "nickname": "เตี้ย"}], [unsure], rules)[0][0]["text"] == "อ่านไม่ชัด ดูกระดาษ · กด ถูกแล้ว ถ้าตรงกับรูป"
    # pressed: nothing waits, on either page
    w22 = pw.trip_records([{**kk_file(named), "work_edits": {"22": {"edits": {"0": {"ok": True}}, "added": []}}}])["by_code"]
    assert pw.paper_waits(pw.kk_row(None, w22["SB-KK022"]), p, rules[p["id"]], START, END, START, END, False) is None
    # read clearly, his own name: no line and no dot
    assert paper_lines([{**p, "nickname": "เตี้ย"}], [trip_page(22, "022", "เตี้ย", "31", "5375", bonus="yes")], rules)[0] == []


def test_days_off_that_do_not_give_the_days_wait_until_one_press_confirms_them():
    p = kk("SB-KK006", "จำเริญ เพ็ชรมาลี", position="พนักงานขับรถ", start_date="2025-01-01")
    pg = trip_page(20, "006", "จำเริญ", "26", "5000", bonus="no")
    pg["work_rows"][0]["off"] = [28, 29, 5, 6, 13, 20]
    lines, _w = paper_lines([p], [pg], {p["id"]: rule(p["id"], "KK-DRV")})
    assert [(x["press"], x["at"]["n"]) for x in lines] == [(True, 20)] and "เหลือวันทำงาน 25 วัน แต่กระดาษเขียน 26 วัน" in lines[0]["text"]
    # ถูกแล้ว pressed before the page showed it does not count; pressed on these two figures it does; either one edited later asks again
    def state(**e):
        fix = inbox_ai.clean_work_edits({"month": MONTH, "ai_pages": [pg]}, {"20": {"edits": {"0": {"ok": True, **e}}}})
        row = pw.trip_records([{**kk_file(pg), "work_edits": fix}])["by_code"]["SB-KK006"]
        kd = pw.kk_days(row, START, END, START, END)
        return kd["state"], kd["confirmed"], pw.paper_waits(pw.kk_row(None, row), p, None, START, END, START, END, False) is None
    sure = "26|28, 29, 5, 6, 13, 20"
    assert state() == ("mismatch", False, False) and state(days_ok=sure) == ("mismatch", True, True)
    assert state(days_ok=sure, days=27) == ("mismatch", False, False) and state(days_ok=sure, off="28, 29") == ("mismatch", False, False)
    out = pw.build(month_src(FIXED, [sheet18(off=[11])]), MONTH, AFTER)                        # his rate changes inside: the dates are needed
    assert one(out, KK073)["cells"]["days"]["state"] == "carry"
    with pytest.raises(ValueError):
        state(days_ok="<b>")


def test_the_days_off_box_has_no_31_when_the_period_has_none():
    pv = {"month": "2026-12", "half": "end", "ai_pages": [sheet18(off=[31, 23]), {**sheet18(off=[31]), "n": 19}]}
    v = pw.work_pages_view(pv, ["แก่งคอย"])
    assert v["18"]["rows"][0]["off"] == [23] and v["19"]["rows"][0]["off"] == []
    assert pv["ai_pages"][0]["work_rows"][0]["off"] == [31, 23]                          # what was read is kept as read
    jan = pw.work_pages_view({**pv, "month": "2027-01"}, ["แก่งคอย"])                     # 26/12 - 25/01 has a 31
    assert jan["18"]["rows"][0]["off"] == [31, 23]


@pytest.mark.skipif(NODE is None, reason="Node is not installed")
def test_the_yellow_dot_leaves_with_the_press(tmp_path):
    from tests.test_inbox_check_page import run as ick_run
    line = {"kind": "paper", "state": "carry", "code": "SB-KK022", "text": "กด ถูกแล้ว", "press": True, "at": {"file": FILE, "n": 22}}
    f = {"id": FILE, "preview": {"page_kinds": [{"page": 20}, {"page": 22}, {"page": 23}]},
         "work_pages": {str(n): {"kind": "trip", "rows": [{"code": c[-3:]}], "codes": [c]} for n, c in ((20, "SB-KK006"), (22, "SB-KK022"), (23, "SB-KK033"))},
         "pay_watch": {"amber": 2, "branches": [{"branch": "แก่งคอย", "amber": 2, "lines": [
             line, {**line, "code": "SB-KK006", "press": False, "at": {"file": FILE, "n": 20}},
             {**line, "code": "SB-KK001", "at": {"file": "other", "n": 23}}]}]}}
    got = ick_run("""(() => {
      const dots = () => ickPages(DATA).filter((p) => p.wait).map((p) => p.n), amber = () => ickWatchNow(DATA).branches[0].amber;
      ick.saved = ickEmpty(); ick.draft = ickEmpty();
      const out = [[dots(), amber()]];
      ick.draft.work = { 22: { edits: { 0: { ok: true } }, added: [] }, 20: { edits: { 0: { ok: true } }, added: [] } };
      out.push([dots(), amber(), ickWatchNow(DATA).branches[0].lines[0].state]);
      ick.draft.work = {};
      return [...out, [dots(), amber()]];
    })()""", f, tmp_path)
    assert got == [[[20, 22], 2], [[20], 1, "info"], [[20, 22], 2]]


@pytest.mark.skipif(NODE is None, reason="Node is not installed")
def test_the_check_page_shows_the_days_that_do_not_add_up_and_the_slip_beside_a_row(tmp_path):
    from tests.test_inbox_check_page import run as ick_run
    who = {"src": "trip", "press": False, "first": "2026-11-26", "last": "2026-12-25", "split": False}
    got = ick_run("""(() => {
      const v = (days, off) => ({ days, off }), g = (...a) => { const x = ickDaysGap(...a); return x && [x.sig, x.ok, x.text]; };
      const row = (days, ot, trip = "") => ({ state: "row", v: { days, ot, trip } }), slip = { state: "checked", page: 6, days: 29, ot: 73, only: [] };
      const s = (r, x) => { const y = ickSlipBeside(r, x); return y && [y.cls, y.text]; };
      return { gap: g(v("30", [29, 5, 6, 13, 20]), DATA), sure: g(v("30", [29, 5, 6, 13, 20]), DATA, "30|29, 5, 6, 13, 20")[1],
        later: g(v("29", [29, 5, 6, 13, 20]), DATA, "30|29, 5, 6, 13, 20")[1], fits: g(v("25", "29, 5, 6, 13, 20"), DATA), zero: g(v("30", "0"), DATA),
        blank: g(v("30", ""), DATA), split: g(v("30", "5"), { ...DATA, split: true }, "30|5")[1],
        same: s(row("29", "73"), slip), differ: s(row("29", "76"), slip), none: s(row("28", "0"), { ...slip, days: 28, ot: 0 }), wait: s(row("29", "73"), { state: "pending" }) };
    })()""", who, tmp_path)
    assert got["gap"] == [pw.days_asked(30, [29, 5, 6, 13, 20]), False, "เขียน 30 วัน แต่หักวันหยุด (29, 5, 6, 13, 20) เหลือ 25 วัน — ถ้า 30 วันถูก กด ถูกแล้ว · ถ้าไม่ใช่ แก้ วัน หรือ วันหยุด"]
    assert (got["sure"], got["later"], got["fits"], got["zero"], got["blank"], got["split"]) == (True, False, None, None, None, False)
    assert got["same"] == ["ok-text", "ใบลงเวลา ผลิต หน้า 6: 29 วัน · OT 73 ชม. · ตรงกัน"] and got["none"][0] == "ok-text"
    assert got["differ"] == ["muted", "จ่ายตาม ใบลงเวลา ผลิต หน้า 6: 29 วัน · OT 73 ชม. · แถวนี้คัดลอกไม่ตรง: OT 76 ชม."]
    assert got["wait"] == ["warn-text", "ใบลงเวลา ผลิต ของคนนี้ยังไม่ได้ตรวจ"]
