"""แก่งคอย's ผลิต time slips on the pay page (owner, 27 Dec 2026: "Pay from the time sheets"):

1. A แก่งคอย person who is not paid from a driver's trip sheet (ผลิต, ช่าง, ล้างกระสอบ, เสมียน) is paid the days and OT of his CHECKED
   slip (the ใบลงเวลา page, app/timeslip.py -- a slip counts only once a person has checked it); the summary (บันทึกการทำงาน) is the
   cross-check: a figure the two write differently is amber with both, the slip's paid -- as a driver's trip sheet works since 29 Nov.
2. The figure paid is the slip's own สรุป box (the checker's); the rows are counted beside it and a difference is amber, never explained.
3. The slip's rows give his dates (a day with both shifts filled is "2 แรง" = 2), so a rate that changes inside the period is split.
4. Someone with no checked slip is paid from the summary as before -- amber once the month has a แก่งคอย slip sheet (his slip is
   missing, or read and not checked yet).
5. ค่าเที่ยว and the เบี้ยขยัน word stay the summary's; a driver / เด็กรถ keeps his trip sheet.

Fakes only -- never the live database."""
from datetime import date, timedelta

from app import payroll as pw
from tests.test_payroll import END, MONTH, START, TODAY, file, one, rate, rule, src
from tests.test_payroll_kk_forfeit import kk, kk_file, kk_page, trip_page
from tests.test_payroll_page import run

SLIPS = {"to": "slips", "branch": "แก่งคอย", "say": "ใบลงเวลา"}
TABLE = {"to": "check", "file": "f340", "n": 7, "say": "บันทึกการทำงาน"}


def days_of(off=(), double=(), night=(), ot=None):
    """The slip's rows for every date of the period: a day shift 08:00-20:00 unless off (blank), night (กะที่ 2 only) or double (both)."""
    out, d = [], START
    while d <= END:
        iso = d.isoformat()
        work = iso not in off
        first = work and iso not in night
        second = work and (iso in night or iso in double)
        out.append({"date": iso, "day": d.day, "status": "written" if work else "blank",
                    "d_in": "08:00" if first else "", "d_out": "20:00" if first else "", "n_in": "20:00" if second else "", "n_out": "08:00" if second else "",
                    "ot": (ot or {}).get(iso, 0) if work else 0, "remark": "", "remark_class": "", "marked_off": False,
                    "sure": {}, "unsure": []})
        d += timedelta(days=1)
    return out


def slip(code, days, box_ot, page=3, pos=1, sid=11, ot_row=None, **rows):
    ot = box_ot
    r = days_of(**rows)
    return {"slip_id": sid, "employee_id": code, "code": code, "name": "อาซู", "page": page, "pos": pos, "state": "checked", "variant": "shift12",
            "uniform": False, "summary": {"total_days": days, "total_ot": ot, "total_ot_row": ot_row, "remark": ""}, "rows": r, "days": r}


def got(*slips, pending=()):
    return {"got": {"month": MONTH, "ready": True, "sheet_id": 5, "status": "draft", "checked_at": None, "acks": {}, "slips": list(slips),
                    "pending": [{"slip_id": 90 + i, "employee_id": c, "code": c, "name": "", "state": "read", "variant": "shift12"} for i, c in enumerate(pending)]}}


SUMMARY = kk_page([("SB-KK013", "นายอาซู", "30", "48", "", "", False), ("SB-KK060", "นางสรินทร์", "31", "", "", "", False),
                   ("SB-KK006", "นายจำเริญ", "24", "", "8800", "", False)])
OT48 = {"2026-10-27": 24, "2026-10-28": 24}
OFF1 = ("2026-11-10",)                                   # 31 days in the period: one off = 30


def month(slips=None, summary=SUMMARY, rates=None, pages=(), **kw):
    people = [kk("SB-KK013", "อาซู"), kk("SB-KK060", "สรินทร์", position="เสมียนออฟฟิศ"), kk("SB-KK006", "จำเริญ เพ็ชรมาลี", position="พนักงานขับรถหน้าโรง")]
    rules = [rule("SB-KK013", "KK-PROD", ot_rate=40), rule("SB-KK060", "DAY"), rule("SB-KK006", "KK-DRV", bonus=True)]
    more = {} if slips is None else {"kk_slips": slips}
    return pw.build(src(employees=people, rules=rules, rates=rates or [rate(p["id"], 325) for p in people],
                        advance_files=[kk_file(summary, *pages)], **more, **kw), MONTH, TODAY)


# --------------------------------------------------------------------------------------------- the slip's own figures (pure)
def test_a_checked_slip_gives_the_box_figures_the_counted_rows_and_the_dates():
    r = pw.slip_records(got(slip("SB-KK013", 30, 48, off=OFF1, ot=OT48)))
    w = r["by_code"]["SB-KK013"]
    assert (w["days"], w["ot"], w["counted"], w["ot_rows"], w["page"], w["src"]) == (30, 48, 30, 48, 3, "slip")
    assert len(w["dates"]) == 30 and (date(2026, 11, 10), 1.0) not in w["dates"] and w["dates"][0] == (START, 1.0)
    assert (r["sheet"], r["failed"], r["pending"]) == (True, False, set())
    # nobody asked / the month has no sheet: nothing, and that is not a failure
    assert pw.slip_records({}) == {"by_code": {}, "pending": set(), "sheet": False, "failed": False}
    assert pw.slip_records(None)["failed"] is True                     # the read failed: said on the rows, and the export waits
    assert pw.slip_records({"got": {"sheet_id": None, "slips": [], "pending": []}})["sheet"] is False


def test_two_shifts_on_one_day_count_two_and_a_night_shift_one():
    w = pw.slip_records(got(slip("SB-KK013", 32, 0, double=("2026-11-01", "2026-11-16"), night=("2026-11-02",), off=OFF1)))["by_code"]["SB-KK013"]
    assert w["counted"] == 32 and (date(2026, 11, 1), 2.0) in w["dates"] and (date(2026, 11, 2), 1.0) in w["dates"]


def test_the_ot_paid_is_the_box_then_the_total_row_then_the_rows():
    def ot(box, row):
        return pw.slip_records(got(slip("SB-KK013", 30, box, ot_row=row, off=OFF1, ot=OT48)))["by_code"]["SB-KK013"]["ot"]
    assert (ot(50, 48), ot(None, 49), ot(None, None)) == (50, 49, 48)


# --------------------------------------------------------------------------------------------- the pay row
def test_a_non_driver_is_paid_from_his_checked_slip_and_the_summary_is_the_cross_check():
    out = month(got(slip("SB-KK013", 29, 50, off=(*OFF1, "2026-11-11"), ot={"2026-10-27": 25, "2026-10-28": 25}), slip("SB-KK060", 31, 0, sid=12, pos=2)))
    p = one(out, "SB-KK013")
    d, o = p["cells"]["days"], p["cells"]["ot"]
    assert (d["state"], d["value"], o["state"], o["value"]) == ("carry", 29, "carry", 50)
    assert d["note"].startswith("ตามใบลงเวลา ผลิต ที่ตรวจแล้ว (หน้า 3)")
    assert "ไม่ตรงกัน: ใบลงเวลา หน้า 3: 29 วัน · บันทึกการทำงาน หน้า 7: 30 วัน (ใช้ใบลงเวลา)" in d["note"]
    assert "ไม่ตรงกัน: ใบลงเวลา หน้า 3: 50 ชม. · บันทึกการทำงาน หน้า 7: 48 ชม. (ใช้ใบลงเวลา)" in o["note"]
    assert p["go"]["days"][:2] == [SLIPS, TABLE] and p["go"]["ot"][:2] == [SLIPS, TABLE]
    assert p["money"]["items"]["wage"]["value"] == 29 * 325 and p["money"]["items"]["ot"]["value"] == 50 * 40
    # the two papers agree: green, said
    q = one(out, "SB-KK060")["cells"]["days"]
    assert (q["state"], q["value"]) == ("ok", 31) and "ตรงกับบันทึกการทำงาน (เอกสาร 340 หน้า 7)" in q["note"]
    f = file(out, "kk_work")
    assert "ใบลงเวลา ผลิต ที่ตรวจแล้ว 2 ใบ" in f["summary"]
    assert "ใบลงเวลาไม่ตรงกับบันทึกการทำงาน 1 คน (ใช้ใบลงเวลา): SB-KK013" in f["summary"] and f["state"] != "ok"


def test_one_hour_of_ot_apart_is_a_difference():
    out = month(got(slip("SB-KK013", 30, 49, off=OFF1, ot={"2026-10-27": 25, "2026-10-28": 24})))
    o = one(out, "SB-KK013")["cells"]["ot"]
    assert (o["state"], o["value"]) == ("carry", 49) and "ใบลงเวลา หน้า 3: 49 ชม. · บันทึกการทำงาน หน้า 7: 48 ชม." in o["note"]


def test_the_box_and_the_rows_are_compared_and_never_explained():
    # the checker's box says 30, the rows give 29: the box is paid, amber with both
    out = month(got(slip("SB-KK013", 30, 48, off=(*OFF1, "2026-11-11"), ot=OT48)))
    d = one(out, "SB-KK013")["cells"]["days"]
    assert (d["state"], d["value"]) == ("carry", 30)
    assert "ช่องสรุปในใบเขียน 30 วัน แต่นับจากช่องเวลาได้ 29 วัน — ตรวจใบลงเวลา" in d["note"]
    # the OT box and the OT cells
    out = month(got(slip("SB-KK013", 30, 48, off=OFF1, ot={"2026-10-27": 24, "2026-10-28": 20})))
    o = one(out, "SB-KK013")["cells"]["ot"]
    assert (o["state"], o["value"]) == ("carry", 48) and "ช่องสรุปในใบเขียน OT 48 ชม. แต่รวมจากช่อง OT ได้ 44 ชม. — ตรวจใบลงเวลา" in o["note"]
    # no box figure: the rows are counted, amber
    out = month(got(slip("SB-KK013", None, None, off=OFF1, ot=OT48)))
    c = one(out, "SB-KK013")["cells"]
    assert (c["days"]["state"], c["days"]["value"], c["ot"]["value"]) == ("carry", 30, 48)
    assert "ช่องสรุปวันทำงานในใบว่างหรืออ่านไม่ได้ — นับจากช่องเวลาได้ 30 วัน" in c["days"]["note"]


def test_no_checked_slip_is_paid_from_the_summary_and_said():
    # the month's sheet has other people's slips and none of his: the summary, amber
    out = month(got(slip("SB-KK060", 31, 0, sid=12)))
    d = one(out, "SB-KK013")["cells"]["days"]
    assert (d["state"], d["value"]) == ("carry", 30) and d["note"].startswith("ตามบันทึกการทำงาน (เอกสาร 340 หน้า 7)")
    assert "ไม่มีใบลงเวลา ผลิต ของคนนี้ — ใช้บันทึกการทำงาน" in d["note"]
    assert one(out, "SB-KK013")["go"]["days"][:2] == [TABLE, SLIPS]
    # his slip is read and not checked yet: the summary, amber -- an unchecked read never pays
    out = month(got(slip("SB-KK060", 31, 0, sid=12), pending=("SB-KK013",)))
    d = one(out, "SB-KK013")["cells"]["days"]
    assert (d["state"], d["value"]) == ("carry", 30) and "ใบลงเวลา ผลิต ของคนนี้ยังไม่ได้ตรวจ — ใช้บันทึกการทำงานไปก่อน" in d["note"]
    assert "ใบลงเวลา ผลิต ที่ยังไม่ได้ตรวจ 1 ใบ" in file(out, "kk_work")["summary"]
    # no slip sheet for the month at all (or a caller that never asked): the summary as before, green
    for slips in (None, {"got": {"month": MONTH, "ready": True, "sheet_id": None, "status": "none", "slips": [], "pending": []}}):
        d = one(month(slips), "SB-KK013")["cells"]["days"]
        assert (d["state"], d["value"]) == ("ok", 30) and "ใบลงเวลา" not in d["note"]


def test_a_slip_and_no_summary_row_is_paid_and_said():
    out = month(got(slip("SB-KK013", 30, 48, off=OFF1, ot=OT48)), summary=kk_page([("SB-KK060", "นางสรินทร์", "31", "", "", "", False)]))
    d = one(out, "SB-KK013")["cells"]["days"]
    assert (d["state"], d["value"]) == ("ok", 30) and "ไม่มีในบันทึกการทำงาน" in d["note"]


def test_the_slips_could_not_be_read_so_the_summary_is_amber_and_the_export_waits():
    out = month(None, kk_slips=None, failed=["ใบลงเวลา แก่งคอย"])
    d = one(out, "SB-KK013")["cells"]["days"]
    assert (d["state"], d["value"]) == ("carry", 30) and "โหลดใบลงเวลา ผลิต ไม่สำเร็จ — ใช้บันทึกการทำงานไปก่อน" in d["note"]


def test_a_driver_keeps_his_trip_sheet_and_a_helper_too():
    out = month(got(slip("SB-KK006", 30, 0, off=OFF1), slip("SB-KK060", 31, 0, sid=12)), pages=[trip_page(12, "006", "จำเริญ", "24", "8800", bonus="no")])
    d = one(out, "SB-KK006")["cells"]["days"]
    assert d["value"] == 24 and d["note"].startswith("ตามใบลงเวลา (เอกสาร 340 หน้า 12)") and "ผลิต" not in d["note"]


def test_the_trip_money_and_the_note_stay_the_summarys():
    s = kk_page([("SB-KK013", "นายอาซู", "30", "48", "600", "เบี้ยขยัน", False)])
    w = pw.kk_slip_row(pw.work_records([kk_file(s)])["SB-KK013"], pw.slip_records(got(slip("SB-KK013", 30, 48, off=OFF1, ot=OT48)))["by_code"]["SB-KK013"])
    assert (w["days"], w["ot"], w["trip"], w["note"], w["cross"], w["use"]) == (30, 48, 600, "เบี้ยขยัน", {}, "ใบลงเวลา")
    assert w["sheet"] is None and w["table"]["page"] == 7            # kk_bonus reads the summary's word, there is no trip-sheet tick


def test_a_rate_that_changes_inside_the_period_is_split_by_the_slips_dates():
    """SB-KK075 12/2026 is why: the slip has the dates the summary's count has not."""
    rates = [rate("SB-KK013", 325), rate("SB-KK013", 350, since="2026-11-11", id="r2"), rate("SB-KK060", 325), rate("SB-KK006", 325)]
    out = month(got(slip("SB-KK013", 31, 48, double=("2026-11-01",), off=OFF1, ot=OT48)), rates=rates,
                summary=kk_page([("SB-KK013", "นายอาซู", "31", "48", "", "", False)]))
    p = one(out, "SB-KK013")
    assert p["cells"]["days"]["state"] == "ok" and "แยกค่าแรงตามวันที่ในใบลงเวลา" in p["cells"]["days"]["note"]
    wage = p["money"]["items"]["wage"]
    # 26/10-10/11: 15 dates worked (10/11 off) + the second shift of 01/11 = 16 x 325; 11-25/11: 15 x 350
    assert [(x["days"], x["rate"]) for x in wage["parts"]] == [(16.0, 325.0), (15.0, 350.0)] and wage["value"] == 16 * 325 + 15 * 350
    watch = [x for b in out["watch"]["branches"] for x in b["lines"] if x["kind"] == "undated"]
    assert [(x["code"], x["state"]) for x in watch] == [("SB-KK013", "ok")] and "ตามวันที่ในใบลงเวลา" in watch[0]["text"]
    # the box and the rows differ: no dates to trust, the wage waits and says why
    out = month(got(slip("SB-KK013", 31, 48, off=OFF1, ot=OT48)), rates=rates, summary=kk_page([("SB-KK013", "นายอาซู", "31", "48", "", "", False)]))
    p = one(out, "SB-KK013")
    assert p["money"]["items"]["wage"]["state"] == "miss" and "แยกค่าแรงตามอัตราไม่ได้" in p["money"]["items"]["wage"]["why"]


# --------------------------------------------------------------------------------------------- reading, and the way to the card
def test_the_pay_month_reads_kaeng_khois_checked_slips(monkeypatch):
    from app import supabase, timeslip
    asked = []
    monkeypatch.setattr(supabase, "select_all", lambda *a, **k: [])
    monkeypatch.setattr(supabase, "select", lambda *a, **k: [], raising=False)
    monkeypatch.setattr(supabase, "parallel", lambda *fns: [fn() for fn in fns])
    monkeypatch.setattr(timeslip, "slips_for", lambda m, branch=timeslip.BRANCH: asked.append((m, branch)) or {"sheet_id": 1, "slips": [], "pending": []})
    monkeypatch.setattr(pw, "advance_sheets", lambda m: {})
    read = pw._read("2026-12")
    assert ("2026-12", "แก่งคอย") in asked and read["kk_slips"] == {"got": {"sheet_id": 1, "slips": [], "pending": []}}

    def boom(m, branch=timeslip.BRANCH):
        if branch == "แก่งคอย":
            raise supabase.SupabaseError("down")
        return {}
    monkeypatch.setattr(timeslip, "slips_for", boom)
    read = pw._read("2026-12")
    assert read["kk_slips"] is None and "ใบลงเวลา แก่งคอย" in read["failed"]      # pay comes from it: a failed read holds the export


def test_the_link_opens_kaeng_khois_slips_on_the_timetable_page(tmp_path):
    g = run("""({ go: pwGoHref(DATA.ref, '2026-12'), bad: pwGoHref({ to: 'slips', branch: 'x' }, '2026-12'),
                  sub: [atSlipsBranch('2026-12/slips=kk'), atSlipsBranch('2026-12'), atSlipsBranch('2026-12/slips=x')] })""", {"ref": SLIPS}, tmp_path)
    assert g["go"] == {"href": "#attendance/2026-12/slips=kk", "label": "ใบลงเวลา แก่งคอย"} and g["bad"] is None
    assert g["sub"] == ["แก่งคอย", None, None]


def test_someone_who_fills_a_trip_sheet_is_never_missing_a_production_slip():
    """A driver whose pay group is not KK-DRV (yet) is not on the ใบลงเวลา card's list (timeslip.TRIP_SHEET_POSITIONS): his summary row
    is not amber for a slip he never fills."""
    from app import timeslip
    assert pw.SLIP_NOT_FOR == timeslip.TRIP_SHEET_POSITIONS
    people = [kk("SB-KK013", "อาซู"), kk("SB-KK006", "จำเริญ เพ็ชรมาลี", position="พนักงานขับรถหน้าโรง")]
    out = pw.build(src(employees=people, rules=[rule("SB-KK013", "KK-PROD", ot_rate=40), rule("SB-KK006", "DAY")], rates=[rate(p["id"], 325) for p in people],
                       advance_files=[kk_file(SUMMARY)], kk_slips=got(slip("SB-KK060", 31, 0, sid=12))), MONTH, TODAY)
    assert "ใบลงเวลา ผลิต" not in one(out, "SB-KK006")["cells"]["days"]["note"]
    assert "ไม่มีใบลงเวลา ผลิต ของคนนี้" in one(out, "SB-KK013")["cells"]["days"]["note"]


def test_a_note_written_in_the_slips_box_is_said_beside_the_summarys_trip_money():
    """SB-KK055, Dec 2026: the สรุป box's หมายเหตุ says he went as เด็กรถ for CP, 4 trips, 200 baht. The slip pays days and OT, the
    ค่าเที่ยว stays the summary's (paid once): the note is said with whether the summary carries that money -- amber when it does not."""
    note = "วันที่ 16 ธ.ค. 69 → ไปเป็นเด็กรถ CP ค่าเที่ยว 50 บาท 4 เที่ยว 200 บาท."

    def row_of(trip, text=note, both=True):
        s = slip("SB-KK013", 30, 48, off=OFF1, ot=OT48)
        s["summary"].update(remark=text, remark_both=both)
        table = pw.work_records([kk_file(kk_page([("SB-KK013", "นายอาซู", "30", "48", trip, "", False)]))])["SB-KK013"]
        return pw.kk_slip_row(table, pw.slip_records(got(s))["by_code"]["SB-KK013"])
    w = row_of("200")
    assert w["trip"] == 200 and (f"หมายเหตุในใบลงเวลา: {note} — บันทึกการทำงานมีค่าเที่ยว 200.00 ตรงกับในหมายเหตุ (จ่ายครั้งเดียว ตามบันทึกการทำงาน)", False) in w["extra"]
    assert (f"หมายเหตุในใบลงเวลา: {note} — บันทึกการทำงานมีค่าเที่ยว 150.00 ไม่ตรงกับในหมายเหตุ — ตรวจกระดาษ", True) in row_of("150")["extra"]
    assert (f"หมายเหตุในใบลงเวลา: {note} — บันทึกการทำงานไม่มีค่าเที่ยว — ตรวจกระดาษ", True) in row_of("")["extra"]
    assert ("หมายเหตุในใบลงเวลา: ลากิจ 2 วัน", False) in row_of("", "ลากิจ 2 วัน")["extra"]             # no money in it: only said
    assert not [t for t, _ in row_of("200", "ying", both=False)["extra"] if t.startswith("หมายเหตุ")]  # one read's scribble: nothing


# --------------------------------------------------------------------------------------------- his ตรวจสแกน decisions on the slip's days
# Owner, 29 Dec 2026: he checks the slip first, then the scan table, and his decision there is the final one -- "a ครึ่งวัน or ไม่จ่าย on
# the timetable comes off the slip's days, on its own line on the pay page. If you press nothing, pay follows the slip."
from tests.test_payroll import N, decided  # noqa: E402


def cut_month(reviews, slips=None, **kw):
    slips = slips or got(slip("SB-KK013", 30, 48, off=OFF1, ot=OT48))
    return month(slips, attendance_reviews=reviews, **kw)


def test_a_half_day_and_an_unpaid_day_on_the_scan_table_come_off_the_slips_days():
    out = cut_month([decided("SB-KK013", N(10, 27), "half"), decided("SB-KK013", N(10, 28), "unpaid"), decided("SB-KK013", N(10, 29), "approve")])
    p = one(out, "SB-KK013")
    d = p["cells"]["days"]
    assert (d["state"], d["value"], d["text"]) == ("ok", 28.5, "28.5 วัน")
    assert d["cut"] == {"slip": 30, "off": 1.5, "paid": 28.5, "items": [
        {"date": "2026-10-27", "decision": "half", "off": 0.5}, {"date": "2026-10-28", "decision": "unpaid", "off": 1.0}],
        "text": "ใบลงเวลา 30 วัน − ตรวจสแกน 1.5 วัน = จ่าย 28.5 วัน · ครึ่งวัน 27/10 (หัก 0.5) · ไม่จ่าย 28/10 (หัก 1)"}
    assert d["cut"]["text"] in d["note"]
    assert p["money"]["items"]["wage"]["value"] == 28.5 * 325
    assert p["cells"]["ot"]["value"] == 48                    # OT is the slip's: he changes it on the slip


def test_pressing_nothing_or_approving_leaves_the_slips_days_as_they_are():
    for reviews in ([], [decided("SB-KK013", N(10, 27), "approve"), decided("SB-KK013", N(10, 28), "full_penalty", 100), decided("SB-KK013", N(10, 29), "double")]):
        d = one(cut_month(reviews), "SB-KK013")["cells"]["days"]
        assert (d["state"], d["value"]) == ("ok", 30) and "cut" not in d and "ตรวจสแกน" not in d["note"]


def test_a_decision_on_a_day_the_slip_does_not_claim_changes_nothing():
    d = one(cut_month([decided("SB-KK013", date.fromisoformat(OFF1[0]), "unpaid"), decided("SB-KK013", date.fromisoformat(OFF1[0]), "half", manual=True)]), "SB-KK013")["cells"]["days"]
    assert d["value"] == 30 and "cut" not in d


def test_an_unpaid_two_shift_day_takes_both_shifts_off_and_a_half_day_takes_half_a_day():
    slips = got(slip("SB-KK013", 32, 48, double=("2026-11-01", "2026-11-02"), off=OFF1, ot=OT48))
    summary = kk_page([("SB-KK013", "นายอาซู", "32", "48", "", "", False)])
    d = one(cut_month([decided("SB-KK013", N(11, 1), "unpaid"), decided("SB-KK013", N(11, 2), "half")], slips, summary=summary), "SB-KK013")["cells"]["days"]
    assert (d["value"], d["cut"]["off"]) == (29.5, 2.5)
    assert "ไม่จ่าย 01/11 (หัก 2)" in d["cut"]["text"] and "ครึ่งวัน 02/11 (หัก 0.5)" in d["cut"]["text"]


def test_the_cut_comes_off_the_rate_of_its_own_date():
    rates = [rate("SB-KK013", 325), rate("SB-KK013", 350, since="2026-11-11", id="r2"), rate("SB-KK060", 325), rate("SB-KK006", 325)]
    out = cut_month([decided("SB-KK013", N(11, 20), "unpaid"), decided("SB-KK013", N(10, 27), "half")], rates=rates)
    wage = one(out, "SB-KK013")["money"]["items"]["wage"]
    # 26/10-10/11: 15 dates (10/11 off) less half of 27/10 = 14.5 x 325; 11-25/11: 15 less 20/11 = 14 x 350
    assert [(x["days"], x["rate"]) for x in wage["parts"]] == [(14.5, 325.0), (14.0, 350.0)] and wage["value"] == 14.5 * 325 + 14 * 350


def test_someone_paid_from_the_summary_is_not_cut_by_the_scan_table():
    # no checked slip: his days are the summary's, as before
    d = one(month(got(), attendance_reviews=[decided("SB-KK013", N(10, 27), "unpaid")]), "SB-KK013")["cells"]["days"]
    assert d["value"] == 30 and "cut" not in d


def test_decisions_that_could_not_be_read_are_said_in_amber_on_the_days():
    d = one(cut_month(None), "SB-KK013")["cells"]["days"]
    assert (d["state"], d["value"]) == ("carry", 30) and "โหลดการตัดสินหน้าเวลาทำงานไม่สำเร็จ — ยังไม่ได้หักวันตามตรวจสแกน" in d["note"]
