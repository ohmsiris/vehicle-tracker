"""คำนวณเงินเดือน, 29 Nov 2026 -- two of the owner's decisions:

* แก่งคอย counts again ("ready to do kk now but can we take the dates and OT from the summary not the timetable"): HOLD_BRANCHES is
  empty, and the branch's days, OT hours and ค่าเที่ยว come ONLY from the typed work table of the month-end scan (บันทึกการทำงาน), never
  from its scans, the drivers' trip sheets or the trip tables. The rules checked against HQ's own 10/2026 KK sheets are pinned here
  with HQ's numbers (เบี้ยขยัน from the table's own word, a % of sales, more days than the period, the leaver's month).
* ไม่คืน (SB-FR081, 4,000 baht of savings: "ไม่คืน โกงน้ำแข็งบริษัท"): a third answer on a leaver's savings, with its reason required
  (schema_v102.sql).

Literal rows and fake databases only -- never the live one."""
import json
import shutil
from datetime import date, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app import payroll as pw
from app import payroll_export as pe
from app import payroll_money as pm
from app import payroll_rules as pr
from app import supabase, users
from tests.test_payroll import ADVANCE_IN, END, MONTH, START, TODAY, emp, file, one, prev, rate, rule, src
from tests.test_payroll_export import answer, items, person
from tests.test_payroll_links import HIM, ME, FakeDb
from tests.test_payroll_owner_settings import tail
from tests.test_payroll_page import NODE, run

ROOT = Path(__file__).resolve().parent.parent
AFTER = date(2026, 11, 29)                       # the period is over: the export may be ready


def kk_page(rows, n=7, kind="advance"):
    return {"n": n, "page_kind": kind, "title": "บันทึกการทำงาน+เบิกกลางเดือน (แก่งคอย)", "lines": [], "employee_codes": [],
            "work_rows": [{"code": c, "name": nm, "days": d, "ot": o, "trip": t, "note": note, "unsure": u} for c, nm, d, o, t, note, u in rows]}


def trip_page(n, code, name, days, trip, bonus="", ot="", note="", unsure=False):
    """A driver's own trip sheet (ใบลงเวลา) as the reader reads it since 29 Nov 2026: page_kind trip_sheet, one row."""
    return {"n": n, "page_kind": "trip_sheet", "title": "ใบลงเวลา – พนักงานขับรถ", "lines": [], "employee_codes": [code] if code else [],
            "person": f"{name} ({code})" if code else name, "written_total": None,
            "work_rows": [{"code": code, "name": name, "days": days, "ot": ot, "trip": trip, "note": note, "bonus": bonus, "unsure": unsure}]}


def kk_file(*pages, status="read", name="เอกสาร 340.pdf"):
    return {"id": "f340", "file_name": name, "kind": "scan", "status": status, "month": MONTH, "branches": ["แก่งคอย"], "uploaded_at": "2026-11-29T08:57:00",
            "half": "end", "pages": list(pages)}


def kk(code, name="คน แก่งคอย", **kw):
    return emp(code, name, branch="แก่งคอย", **kw)


# --------------------------------------------------------------------------------------------- แก่งคอย: the hold is lifted
def test_no_branch_is_set_aside_any_more_and_kaeng_khoi_takes_its_work_table():
    assert pw.HOLD_BRANCHES == () and pw.WORK_BRANCHES == ("แก่งคอย",)
    assert "pct:details->commission_pct" in pw.SELECTS["pay_prev"]                  # the % HQ paid on sales (SB-KK004)


def kk_month():
    """SB-KK001 a driver (ค่าเที่ยว + เบี้ยขยัน), SB-KK013 production (OT), SB-KK047 named on the table with nothing written, SB-KK090 on
    no table; every one of them with a full month of scans -- which are never their days."""
    people = [kk("SB-KK001", "สายัณห์ พวนกิ่ง", position="พนักงานขับรถหน้าโรง"), kk("SB-KK013", "อาซู"), kk("SB-KK047", "อาธง"), kk("SB-KK090", "ใหม่"),
              emp("S1")]
    rules = [rule("SB-KK001", "KK-DRV", bonus=True), rule("SB-KK013", "KK-PROD", ot_rate=40), rule("SB-KK047", "KK-PROD", ot_rate=40),
             rule("SB-KK090", "KK-PROD", ot_rate=40), rule("S1")]
    rates = [rate("SB-KK001", 440), rate("SB-KK013", 325), rate("SB-KK047", 325), rate("SB-KK090", 325), rate("S1")]
    rows = [("SB-KK001", "นายสายัณต์ พวนกิ่ง", "31", "", "10900", "เบี้ยขยัน", False), ("SB-KK013", "นายอาซู", "30", "48", "", "", False),
            ("SB-KK047", "นายอาธง", "", "", "", "", False)]
    sheet = trip_page(9, "001", "สายัณห์", "31", "10900", bonus="yes")                 # his own trip sheet: the same numbers
    punches = [{"employee_id": c, "punched_at": f"{(START + timedelta(days=i)).isoformat()}T08:00:00"} for i in range(31)
               for c in ("SB-KK001", "SB-KK013", "SB-KK047", "SB-KK090")]
    return src(employees=people, rules=rules, rates=rates, punches=punches, advance_files=[kk_file(kk_page(rows), sheet)],
               pay_prev=[prev("S1"), prev("SB-KK001"), prev("SB-KK013", parts={"ot": 2760})])


def test_days_ot_and_trip_money_come_from_the_month_end_papers_only():
    out = pw.build(kk_month(), MONTH, TODAY)
    a, b = one(out, "SB-KK001"), one(out, "SB-KK013")
    # the driver: his trip sheet (page 9), the summary (page 7) agreeing with it -- green, both said
    assert (a["cells"]["days"]["state"], a["cells"]["days"]["value"]) == ("ok", 31)
    assert a["cells"]["days"]["note"].startswith("ตามใบลงเวลา (เอกสาร 340 หน้า 9) · ตรงกับบันทึกการทำงาน (เอกสาร 340 หน้า 7)")
    assert (a["cells"]["trip"]["value"], b["cells"]["ot"]["value"], b["cells"]["days"]["value"]) == (10900, 48, 30)
    assert "ตามบันทึกการทำงาน (เอกสาร 340 หน้า 7)" in b["cells"]["days"]["note"]            # not a driver: the summary
    # the summary reader never takes a trip sheet's row (and so never a "2 rows in one file" clash with it)
    assert set(pw.work_records([kk_file(kk_page([]), trip_page(9, "SB-KK001", "x", "20", "999"))])) == set()
    assert a["cells"]["days"]["note"].count("ไม่ตรง") == 0
    # the money, HQ's way: 31 x 440 + 10,900 + เบี้ยขยัน as the table writes it; OT 48 h x 40
    m = a["money"]["items"]
    assert (m["wage"]["value"], m["trip"]["value"], m["bonus"]["value"]) == (13640, 10900, 1000) and m["trip"]["src"] == "ใบลงเวลา"
    assert b["money"]["items"]["ot"]["value"] == 1920 and b["money"]["items"]["ot"]["how"] == "48 ชม. × 40"
    # not the attendance page: no link to it for its days
    assert all(r.get("to") != "attendance" for r in a["go"]["days"])
    assert a["go"]["days"] == [{"to": "check", "file": "f340", "n": 9, "say": "ใบลงเวลา"}, {"to": "check", "file": "f340", "n": 7, "say": "บันทึกการทำงาน"}]


def test_someone_the_table_does_not_give_is_red_with_why():
    out = pw.build(kk_month(), MONTH, TODAY)
    blank, gone = one(out, "SB-KK047")["cells"], one(out, "SB-KK090")["cells"]
    assert blank["days"] == {"state": "miss", "value": None, "text": "",
                             "note": "มีชื่อในบันทึกการทำงาน (เอกสาร 340 หน้า 7) แต่ไม่ได้เขียนวันทำงาน / OT / ค่าเที่ยว — ดูกระดาษ"}
    assert blank["ot"]["state"] == "miss" and blank["ot"]["note"] == blank["days"]["note"]
    assert gone["days"]["state"] == "miss" and gone["days"]["note"] == "ไม่มีใบลงเวลา และไม่มีชื่อในบันทึกการทำงาน (เอกสาร 340 หน้า 7) — วันทำงาน / OT / ค่าเที่ยว แก่งคอยมาจากใบลงเวลา"
    # the file line says the table, who is missing, and that the scans are no source
    f = file(out, "kk_work")
    assert f["state"] == "bad" and f["summary"].startswith("เอกสาร 340 หน้า 7 · ใบลงเวลา พขร. 1 ใบ (เอกสาร 340 หน้า 9): 2 จาก 4 คน") and "SB-KK047 อาธง" in f["summary"]
    assert file(out, "scan_kk")["state"] == "ok" and "ไม่ใช้คิดเงิน" in file(out, "scan_kk")["summary"]
    # an unsure row is amber, never red and never green
    s = kk_month()
    s["advance_files"] = [kk_file(kk_page([("SB-KK013", "อาซู", "30", "48", "", "", True)]))]
    c = one(pw.build(s, MONTH, TODAY), "SB-KK013")["cells"]
    assert (c["days"]["state"], c["ot"]["state"]) == ("carry", "carry") and "อ่านไม่ชัด ดูกระดาษ" in c["days"]["note"]
    # an empty row on one file never beats a filled one on another
    other = {**kk_file(kk_page([("SB-KK047", "อาธง", "7", "", "", "", False)]), status="booked"), "id": "f2", "file_name": "อีก.pdf"}
    wr = pw.work_records([kk_file(kk_page([("SB-KK047", "อาธง", "", "", "", "", False)])), other])
    assert (wr["SB-KK047"]["days"], wr["SB-KK047"]["blank"], wr["SB-KK047"]["clash"]) == (7, False, "")


def test_kaeng_khoi_counts_in_the_forms_and_blocks_the_export_until_final():
    out = pw.build(kk_month(), MONTH, AFTER)
    assert out["summary"]["hold"] == 0 and not any(p["hold"] for p in out["people"])
    # แก่งคอย is one form for everyone there, drivers and the rest (owner, 29 Nov 2026: "one sheet only required"; payroll_money.form_of)
    assert one(out, "SB-KK001")["money"]["form"] == "kk" and one(out, "SB-KK013")["money"]["form"] == "kk"
    # สระบุรี's forms keep only สระบุรี's people (S1 here)
    assert {f: v["totals"]["people"] for f, v in out["forms"].items()} == {"drv": 0, "fac": 1, "kk": 4}
    assert out["forms"]["kk"]["label"] == "แก่งคอย" and out["forms"]["kk"]["branch"] == "แก่งคอย"
    assert not any(str(u.get("code") or "").startswith("SB-KK") for f in ("drv", "fac") for u in out["export"][f]["undone"])
    undone = {u.get("code"): u for u in out["export"]["kk"]["undone"] if u["kind"] == "person"}
    assert undone["SB-KK047"]["state"] == "miss" and "ไม่ได้เขียนวันทำงาน" in undone["SB-KK047"]["why"] and "SB-KK090" in undone


def test_more_days_than_the_period_is_how_hq_pays_a_day_off_worked():
    # HQ 10/2026: 31 days in the 30-day period to SB-KK043, KK051, KK052, KK054; 09/2026: 32 of 31 to KK028, KK065 -- paid as written
    s = kk_month()
    s["advance_files"] = [kk_file(kk_page([("SB-KK013", "อาซู", "32", "84", "", "", False)]))]
    c = one(pw.build(s, MONTH, TODAY), "SB-KK013")
    assert (c["cells"]["days"]["state"], c["cells"]["days"]["value"]) == ("ok", 32) and "มากกว่า 31 วันของงวด" in c["cells"]["days"]["note"]
    assert c["money"]["items"]["wage"]["value"] == 32 * 325
    s["advance_files"] = [kk_file(kk_page([("SB-KK013", "อาซู", "70", "", "", "", False)]))]          # cannot be right
    assert one(pw.build(s, MONTH, TODAY), "SB-KK013")["cells"]["days"]["state"] == "miss"


@pytest.mark.parametrize("days, state", [("31", "ok"), ("32", "ok"), ("33", "ok"), ("34", "carry"), ("62", "carry"), ("63", "miss")])
def test_days_far_over_the_period_are_to_check(days, state):
    # review, 29 Nov 2026: a misread "26" -> "62" in a 31-day period was paid green; HQ was seen to pay 1 day over, up to 2 stays final
    s = kk_month()
    s["advance_files"] = [kk_file(kk_page([("SB-KK013", "อาซู", days, "48", "", "", False)]))]
    out = pw.build(s, MONTH, AFTER)
    p = one(out, "SB-KK013")
    assert p["cells"]["days"]["state"] == state
    if state == "carry":
        assert f"มากกว่า 31 วันของงวด {int(days) - 31} วัน — ตรวจกระดาษ" in p["cells"]["days"]["note"]
        assert p["money"]["items"]["wage"]["state"] == "carry" and any(u.get("code") == "SB-KK013" for u in out["export"]["kk"]["undone"])
    if state != "miss":
        assert p["cells"]["ot"]["state"] == "ok"                          # only the days are in doubt


def test_a_new_starter_written_a_whole_month_is_to_check():
    s = kk_month()
    s["employees"] = [kk("SB-KK013", "อาซู", start_date="2026-11-20") if e["code"] == "SB-KK013" else e for e in s["employees"]]
    s["advance_files"] = [kk_file(kk_page([("SB-KK013", "อาซู", "9", "", "", "", False)]))]
    assert one(pw.build(s, MONTH, AFTER), "SB-KK013")["cells"]["days"]["state"] == "carry"      # 6 days of his own, 9 written
    s["advance_files"] = [kk_file(kk_page([("SB-KK013", "อาซู", "30", "", "", "", False)]))]
    assert one(pw.build(s, MONTH, AFTER), "SB-KK013")["cells"]["days"]["state"] == "miss"


def test_someone_not_on_the_table_links_to_its_pages_and_the_file_line_opens_the_table():
    # review, 29 Nov 2026: SB-KK090 is on no row -- his red cells had no link to the table; the files line opened the plain drop box
    s = kk_month()
    s["advance_files"] = [kk_file(kk_page([("SB-KK013", "อาซู", "30", "48", "", "", False)]),
                                  kk_page([("SB-KK001", "สายัณห์", "31", "", "10900", "เบี้ยขยัน", False)], n=8))]
    out = pw.build(s, MONTH, TODAY)
    go = one(out, "SB-KK090")["go"]
    pages = [{"to": "check", "file": "f340", "n": 7, "say": "บันทึกการทำงาน"}, {"to": "check", "file": "f340", "n": 8, "say": "บันทึกการทำงาน"}]
    assert go["days"] == pages and go["ot"] == pages
    assert all(r.get("to") != "attendance" for r in go["days"])                       # his scans are no source
    assert one(out, "SB-KK013")["go"]["days"] == pages[:1] and one(out, "SB-KK001")["go"]["trip"] == pages[1:]
    f = file(out, "kk_work")
    assert (f["link"], f["link_label"]) == ("#accounts-in/check=f340/page=7", "บันทึกการทำงาน หน้า 7")
    # no table yet: the drop box, to upload it
    s["advance_files"] = []
    out = pw.build(s, MONTH, TODAY)
    assert file(out, "kk_work")["link"] == "#accounts-in" and one(out, "SB-KK090")["go"]["ot"] == [{"to": "accounts-in"}]
    # a สระบุรี person never gets the KK table's pages
    assert all(r.get("to") != "check" for r in one(pw.build(kk_month(), MONTH, TODAY), "S1")["go"].get("days", []))


def test_a_drivers_blank_trip_cell_is_zero_to_check():
    s = kk_month()
    s["advance_files"] = [kk_file(kk_page([("SB-KK001", "สายัณห์", "31", "", "", "", False)]))]
    t = one(pw.build(s, MONTH, TODAY), "SB-KK001")["cells"]["trip"]
    assert (t["state"], t["value"]) == ("carry", 0) and "ช่องค่าเที่ยวว่าง" in t["note"]


@pytest.mark.parametrize("note, days, value", [
    ("เบี้ยขยัน", "27", 1000),                   # SB-KK057 11/2026: 27 days and the table says เบี้ยขยัน -- 31 - 4 = 27 is enough
    ("เบี้ยขยัน ไม่ได้", "31", 1000),             # the word says otherwise: only compared (said, amber)
    ("", "31", 1000),
    ("", "26", 0),                               # more than 4 days off (owner, 29 Nov 2026: "we allow for 4 rest days per month")
    ("-", "24", 0),
])
def test_with_no_trip_sheet_the_bonus_is_the_four_rest_days_rule(note, days, value):
    # owner, 29 Nov 2026: the tick on the driver's trip sheet decides (tests/test_kk_trip_sheets.py); with none, the 4-rest-days rule --
    # amber here because his days are (a KK-DRV driver with no ใบลงเวลา), the summary's word only compared
    s = kk_month()
    s["advance_files"] = [kk_file(kk_page([("SB-KK001", "สายัณห์", days, "", "10900", note, False)]))]
    b = one(pw.build(s, MONTH, TODAY), "SB-KK001")["money"]["items"]["bonus"]
    assert (b["value"], b["state"], b["src"]) == (value, "carry", "วันทำงาน") and "(แก่งคอยหยุดได้ 4 วัน) · ไม่มีใบลงเวลา" in b["how"]
    if note == "เบี้ยขยัน ไม่ได้":
        assert "บันทึกการทำงาน (เอกสาร 340 หน้า 7) เขียน “เบี้ยขยัน ไม่ได้” แต่ตามวันทำงาน ได้ — ตรวจกระดาษ" in b["why"]
    assert pw.work_bonus(None) is None and pw.work_bonus({"note": "เบี้ยขยัน", "unsure": True})["state"] == "carry"


def test_a_kaeng_khoi_route_driver_is_paid_his_percent_of_sales():
    # SB-KK004 (HQ 10/2026): 157,130 x 2% = 3,142.6 -> 3,143, half up; his rule has no % yet: HQ's sheet stands in, amber
    cells = {"sales": pw.cell("ok", 157130, "157,130")}
    got = pm.commission_item("KK-DRV", {"commission_pct": None}, cells, 2.0)
    assert (got["value"], got["state"], got["how"]) == (3143, "carry", "157,130 × 2%") and "ตั้ง % ในกติกาของคนนี้" in got["why"]
    assert (pm.commission_item("KK-DRV", {"commission_pct": 2}, cells)["value"], pm.commission_item("KK-DRV", {"commission_pct": 2}, cells)["state"]) == (3143, "ok")
    assert pm.commission_item("KK-DRV", {"commission_pct": None}, cells)["state"] == "miss"              # neither: not final
    assert pm.commission_item("KK-DRV", {}, {"sales": pw.NA}, 2.0)["state"] == "na"


def test_the_month_he_leaves_takes_no_savings():
    # HQ's sheets: every leaver who had สะสม the month before had none taken in the last month (FR081, FR095, FR111, KK065, KK066, PD046)
    s = src(employees=[emp("A"), emp("L1", status="resigned", end_date="2026-11-20")], rules=[rule("A"), rule("L1")], rates=[rate("A"), rate("L1")],
            pay_prev=[prev("A", {"savings": 500}), prev("L1", {"savings": 500})])
    out = pw.build(s, MONTH, TODAY)
    assert one(out, "L1")["cells"]["savings"] == {"state": "ok", "value": 0, "text": "0", "note": pw.LEAVER_SAVINGS}
    assert one(out, "A")["cells"]["savings"]["value"] == 500


# --------------------------------------------------------------------------------------------- ไม่คืน
WITHHELD = {"savings_refund": "withheld", "savings_refund_month": MONTH, "savings_refund_on": "2026-11-29", "savings_refund_note": "โกงน้ำแข็งบริษัท"}


def forfeit_src(**tick):
    """SB-FR081 left on 09/09/2026 with 4,000 saved (HQ 09/2026)."""
    return src(employees=[emp("A"), emp("SB-FR081", "พลอยวรินทร์ ทดสอบ", status="resigned", end_date="2026-09-09")],
               rules=[rule("A"), rule("SB-FR081", **tick)], rates=[rate("A")], pay_prev=[prev("A")], pay_tail=[tail("SB-FR081", 4000, month="2026-09")])


def test_refund_decision_knows_withheld():
    d = pw.refund_decision(WITHHELD, MONTH)
    assert d == {"kind": "withheld", "month": MONTH, "on": date(2026, 11, 29), "late": False, "note": "โกงน้ำแข็งบริษัท"} and pw.settled(d)
    later = pw.refund_decision(WITHHELD, "2026-12")
    assert later["kind"] == "withheld" and later["late"] and pw.settled(later)
    assert pw.refund_decision(WITHHELD, "2026-10") is None
    assert pw.withheld_words(d) == "ไม่คืน — โกงน้ำแข็งบริษัท" and pw.REFUND_KINDS == ("pay", "paid", "withheld")


def test_withheld_savings_settle_the_leaver_and_the_reason_is_said():
    before = pw.build(forfeit_src(), MONTH, AFTER)
    assert one(before, "SB-FR081")["money"]["state"] == "miss" and any(u.get("code") == "SB-FR081" for u in before["export"]["fac"]["undone"])
    # ไม่คืน: off the page and every form at once (owner, 29 Nov 2026: "remove พลอยวรินทร์ from the sheet completely")
    out = pw.build(forfeit_src(**WITHHELD), MONTH, AFTER)
    assert not any(x["code"] == "SB-FR081" for x in out["people"])
    assert not any(u.get("code") == "SB-FR081" for u in out["export"]["fac"]["undone"])
    # the next month: settled like someone paid back -- not listed
    nxt = pw.build(forfeit_src(**WITHHELD), "2026-12", date(2026, 12, 29))
    assert [x["code"] for x in nxt["people"]] == ["A"]


def test_withheld_in_the_month_he_leaves_takes_no_savings_either():
    s = src(employees=[emp("A"), emp("L1", status="resigned", end_date="2026-11-20")], rules=[rule("A"), rule("L1", **WITHHELD)],
            rates=[rate("A"), rate("L1")], pay_prev=[prev("A"), prev("L1", {"savings": 500})], pay_tail=[tail("L1", 3000)])
    m = one(pw.build(s, MONTH, TODAY), "L1")["money"]
    assert (m["items"]["refund"]["value"], m["items"]["savings"]["value"], m["save_cf"]["value"]) == (0, 0, 0)


LATER = {"savings_refund": "pay", "savings_refund_month": "2026-12", "savings_refund_on": "2026-11-28"}


def test_a_later_refund_month_is_a_choice_made_not_one_to_make():
    # 29 Dec 2026, SB-FR029: "i already ticked return 1/2/70" -- the month he left in still waited for the owner and held the whole form
    s = lambda **t: src(employees=[emp("A"), emp("L1", status="resigned", end_date="2026-11-25")], rules=[rule("A"), rule("L1", **t)],
                        rates=[rate("A"), rate("L1")], pay_prev=[prev("A"), prev("L1", {"savings": 500})], pay_tail=[tail("L1", 3000)])
    undecided, chosen = (one(pw.build(s(**t), MONTH, AFTER), "L1") for t in ({}, LATER))
    assert undecided["money"]["items"]["refund"]["state"] == "miss" and undecided["money"]["save_cf"]["value"] is None
    c, m = chosen["cells"]["refund"], chosen["money"]
    assert (c["state"], c["value"], c["later"]) == ("ok", 0, "2026-12") and "งวด 12/2026 (เงินเดือนออก 01/01/2027)" in c["note"]
    assert (m["items"]["refund"]["state"], m["items"]["refund"]["value"]) == ("ok", 0)
    assert (m["save_cf"]["state"], m["save_cf"]["value"]) == ("ok", 3000)                  # carried on, not lost
    assert m["items"]["savings"] == undecided["money"]["items"]["savings"] and chosen["refund_by"] is None
    assert not any("คืนสะสม" in x for x in m["missing"])
    # the month he chose: still listed, and paid then
    nxt = one(pw.build(s(**LATER), "2026-12", date(2026, 12, 29)), "L1")["money"]
    assert (nxt["items"]["refund"]["value"], nxt["save_cf"]["value"]) == (3000, 0)


def test_only_a_later_pay_choice_waits_quietly():
    assert pw.refund_later(LATER, MONTH) == "2026-12" and pw.refund_later(LATER, "2026-12") is None
    assert pw.refund_later({**LATER, "savings_refund": "withheld"}, MONTH) is None
    assert pw.refund_later({**LATER, "savings_refund": None}, MONTH) is None and pw.refund_later(None, MONTH) is None


def test_a_zero_line_gets_no_slip_and_is_said_on_the_summary():
    gone = person("g1", "SB-FR081", "DAY", "fac", items(refund=pm.refund_item({"refund": pw.cell("ok", 0, "0")}, pw.refund_decision(WITHHELD, MONTH),
                                                                                {"value": 4000.0})),
                  {"days": None}, bf=4000.0, status="left_before")
    paid = person("w1", "SB-FR001", "DAY", "fac", items(wage=9000), {"days": 30, "rate": 300})
    assert gone["money"]["save_cf"]["note"] == "ไม่คืน — โกงน้ำแข็งบริษัท" and pe.zero_line(gone) and not pe.zero_line(paid)
    wb, s = pe.build(answer([paid, gone]), "fac")
    assert [p["code"] for p in pe.slip_people(s)] == ["SB-FR001"]
    S = wb["สรุป"]
    text = [str(S.cell(x, y).value or "") for x in range(1, S.max_row + 1) for y in (1, 2)]
    # HQ's copy says ไม่คืน, never the owner's reason (owner, 29 Nov 2026)
    assert "ไม่ออกสลิป 1 คน (ยอด 0)" in text and "SB-FR081" in text and any(x.endswith(": ไม่คืน") for x in text)
    assert not any("โกง" in x for x in text)


def test_the_exported_form_says_why_the_savings_went_to_zero_but_never_the_owners_reason():
    # review, 29 Nov 2026: the คำนวณ cell of สะสมยกไป read "ตัวเลขตามหน้าคิดเงิน" only, and the วิธีคิด สะสม line gave save_bf's why
    rf = pm.refund_item({"refund": pw.cell("ok", 0, "0")}, pw.refund_decision(WITHHELD, MONTH), {"value": 4000.0})
    gone = person("g1", "SB-FR081", "DAY", "fac", items(refund=rf), {"days": None}, bf=4000.0, status="left_before")
    back = pw.refund_decision({"savings_refund": "paid", "savings_refund_month": MONTH, "savings_refund_on": "2026-11-29"}, MONTH)
    paid_out = person("g2", "SB-FR095", "DAY", "fac", items(refund=pm.refund_item({"refund": pw.cell("ok", 0, "0")}, back, {"value": 1500.0})),
                      {"days": None}, bf=1500.0, status="left_before")
    assert pe.save_why(gone["money"]) == "ไม่คืน — โกงน้ำแข็งบริษัท" and pe.save_why(paid_out["money"]) == "คืนแล้ว (ไม่ได้จ่ายในเงินเดือน)"
    assert pe.save_why({"items": {}, "save_cf": {}}) == ""
    wb, s = pe.build(answer([gone, paid_out]), "fac")
    C = wb["คำนวณ"]
    col = s.col("save_cf").letter
    # the page keeps the reason (above); HQ's copy says only ไม่คืน (owner, 29 Nov 2026: "the ไม่คืน reason must NOT be printed")
    for p, why in ((gone, "ไม่คืน"), (paid_out, "คืนแล้ว (ไม่ได้จ่ายในเงินเดือน)")):
        c = C[f"{col}{s.rows[p['id']]}"]
        assert c.value == 0 and c.comment is not None and c.comment.text.endswith(why)
    W = wb["วิธีคิด"]
    lines = [[W.cell(r, i).value for i in range(1, 5)] for r in range(1, W.max_row + 1) if W.cell(r, 1).value == "สะสม"]
    assert [r[3] for r in lines] == ["ไม่คืน", "คืนแล้ว (ไม่ได้จ่ายในเงินเดือน)"]
    texts = [str(c.value) for ws in wb for row in ws.iter_rows() for c in row if c.value is not None]
    texts += [c.comment.text for ws in wb for row in ws.iter_rows() for c in row if c.comment]
    assert not any("โกง" in t for t in texts) and any("ไม่คืน" in t for t in texts)
    assert gone["money"]["save_cf"]["note"] == "ไม่คืน — โกงน้ำแข็งบริษัท"                      # the page's own answer is not touched


# --------------------------------------------------------------------------------------------- the rule form
def test_withheld_needs_its_reason():
    assert pr.clean({"savings_refund": "withheld", "savings_refund_month": MONTH, "savings_refund_note": "  โกง   น้ำแข็ง "}, ME) == {
        "savings_refund": "withheld", "savings_refund_month": MONTH, "savings_refund_note": "โกง น้ำแข็ง"}
    for bad in (None, "", "   "):
        with pytest.raises(pr.RuleError, match="ต้องใส่เหตุผล"):
            pr.clean({"savings_refund": "withheld", "savings_refund_month": MONTH, "savings_refund_note": bad}, ME)
    with pytest.raises(pr.RuleError, match="เหตุผลต้องเป็นข้อความ"):
        pr.clean({"savings_refund": "withheld", "savings_refund_month": MONTH, "savings_refund_note": 5}, ME)
    with pytest.raises(pr.RuleError, match="ไม่คืน"):
        pr.clean({"savings_refund_note": "x"}, ME)                              # a reason alone is no decision
    assert len(pr.clean({"savings_refund": "withheld", "savings_refund_month": MONTH, "savings_refund_note": "ก" * 500}, ME)["savings_refund_note"]) == 200
    # the other answers clear it
    assert pr.clean({"savings_refund": "pay", "savings_refund_month": MONTH, "savings_refund_note": "x"}, ME)["savings_refund_note"] is None


@pytest.fixture
def db(monkeypatch):
    fake = FakeDb(rules=[{"employee_id": ME, "pay_group": "DAY", "sso": 750, "bonus": False}])
    for name in ("select", "update", "insert"):
        monkeypatch.setattr(supabase, name, getattr(fake, name))
    monkeypatch.setattr(pw, "forget", lambda: None)
    return fake


def test_withheld_saves_with_its_reason_and_can_be_changed_back(db):
    got = pr.save(ME, {"savings_refund": "withheld", "savings_refund_month": MONTH, "savings_refund_note": "โกงน้ำแข็งบริษัท"}, TODAY)
    values = db.writes[-1][3]
    assert (values["savings_refund"], values["savings_refund_note"], values["savings_refund_on"]) == ("withheld", "โกงน้ำแข็งบริษัท", "2026-11-26")
    assert got["savings_refund_note"] == "โกงน้ำแข็งบริษัท"
    pr.save(ME, {"savings_refund": "withheld", "savings_refund_month": MONTH, "savings_refund_note": "โกงน้ำแข็งบริษัท"}, TODAY)
    assert len(db.writes) == 1                                                  # the same again: nothing written
    pr.save(ME, {"savings_refund": "withheld", "savings_refund_month": MONTH, "savings_refund_note": "โกงน้ำแข็ง 2 ครั้ง"}, date(2026, 11, 30))
    assert db.writes[-1][3]["savings_refund_note"] == "โกงน้ำแข็ง 2 ครั้ง" and "savings_refund_on" not in db.writes[-1][3]        # the day stays
    pr.save(ME, {"savings_refund": None}, TODAY)                                # changed back: owed again, the reason gone
    assert {k: db.rules[ME][k] for k in ("savings_refund", "savings_refund_month", "savings_refund_note")} == dict.fromkeys(
        ("savings_refund", "savings_refund_month", "savings_refund_note"))


def test_a_leaver_with_no_rule_can_be_withheld(db):
    db.staff[HIM] = {"status": "resigned", "end_date": "2026-09-09"}
    pr.save(HIM, {"savings_refund": "withheld", "savings_refund_month": MONTH, "savings_refund_note": "โกงน้ำแข็งบริษัท"}, TODAY)
    (kind_, _t, rows), = db.writes
    assert kind_ == "insert" and rows[0]["pay_group"] == "DAY" and rows[0]["savings_refund_note"] == "โกงน้ำแข็งบริษัท"


def test_before_schema_v102_withheld_waits_and_the_others_still_save(monkeypatch):
    class Old(FakeDb):
        def select(self, table, params=None):
            if table == "employee_pay_rules" and "savings_refund_note" in params["select"]:
                raise supabase.SupabaseError('select failed: HTTP 400 {"code":"42703"}')
            return super().select(table, params)
    fake = Old(rules=[{"employee_id": ME, "pay_group": "DAY"}])
    for name in ("select", "update", "insert"):
        monkeypatch.setattr(supabase, name, getattr(fake, name))
    monkeypatch.setattr(pw, "forget", lambda: None)
    with pytest.raises(pr.RuleError, match="schema_v102.sql"):
        pr.save(ME, {"savings_refund": "withheld", "savings_refund_month": MONTH, "savings_refund_note": "x"}, TODAY)
    assert fake.writes == []
    pr.save(ME, {"savings_refund": "paid", "savings_refund_month": MONTH}, TODAY)
    assert fake.writes[-1][3]["savings_refund"] == "paid" and "savings_refund_note" not in fake.writes[-1][3]
    pr.save(ME, {"savings_refund": None}, TODAY)
    assert "savings_refund_note" not in fake.writes[-1][3]


def test_a_check_that_refuses_withheld_says_to_run_v102(monkeypatch):
    class Checked(FakeDb):
        def update(self, table, match, values):
            if values.get("savings_refund") == "withheld":
                raise supabase.SupabaseError('update failed: HTTP 400 {"code":"23514","message":"violates check constraint"}')
            return super().update(table, match, values)
    fake = Checked(rules=[{"employee_id": ME, "pay_group": "DAY"}])
    for name in ("select", "update", "insert"):
        monkeypatch.setattr(supabase, name, getattr(fake, name))
    monkeypatch.setattr(pw, "forget", lambda: None)
    with pytest.raises(pr.RuleError, match="schema_v102.sql"):
        pr.save(ME, {"savings_refund": "withheld", "savings_refund_month": MONTH, "savings_refund_note": "x"}, TODAY)


def test_the_loader_falls_back_before_schema_v102(monkeypatch):
    seen = []

    def select_all(table, params=None, page=1000):
        seen.append(params["select"])
        if table == "employee_pay_rules" and "savings_refund_note" in params["select"]:
            raise supabase.SupabaseError('select failed: HTTP 400 {"code":"42703"}')
        return [{"employee_id": "A", "pay_group": "DAY"}] if table == "employee_pay_rules" else []
    monkeypatch.setattr(supabase, "select_all", select_all)
    got = pw._read(MONTH)
    assert got["rules"] == [{"employee_id": "A", "pay_group": "DAY"}] and "กลุ่มคิดเงิน" not in got["failed"]
    assert pw.SELECTS["employee_pay_rules_v99"] in seen and "bank" not in pw.SELECTS["employee_pay_rules"]


def test_the_endpoint_takes_withheld_from_the_owner_only(db, monkeypatch):
    from app import main
    object.__setattr__(main.settings, "app_token", "secret")
    monkeypatch.setattr(main.supabase, "configured", lambda: True)
    monkeypatch.setattr(users, "session_user", lambda t: {"id": 1, "name": "ก", "username": "a1", "menus": ["payroll"]} if t == "u_pay" else None)
    monkeypatch.setattr(users, "is_owner_user", lambda u: False)
    c = TestClient(main.app)
    body = {"savings_refund": "withheld", "savings_refund_month": MONTH, "savings_refund_note": "โกงน้ำแข็งบริษัท"}
    assert c.patch(f"/api/payroll/rules/{ME}", json=body, headers={"X-App-Token": "u_pay"}).status_code == 403 and db.writes == []
    no_why = c.patch(f"/api/payroll/rules/{ME}", json={**body, "savings_refund_note": ""}, headers={"X-App-Token": "secret"})
    assert no_why.status_code == 400 and "ต้องใส่เหตุผล" in no_why.text and db.writes == []
    ok = c.patch(f"/api/payroll/rules/{ME}", json=body, headers={"X-App-Token": "secret"})
    assert ok.status_code == 200 and ok.json()["savings_refund"] == "withheld" and ok.json()["savings_refund_note"] == "โกงน้ำแข็งบริษัท"


def test_schema_v102_is_idempotent_and_keeps_rls():
    sql = (ROOT / "schema_v102.sql").read_text(encoding="utf-8")
    assert "add column if not exists savings_refund_note text" in sql
    assert "check (savings_refund in ('pay', 'paid', 'withheld'))" in sql
    assert sql.count("drop constraint if exists") == 3 and "pg_constraint" in sql
    assert "enable row level security" in sql and "revoke all on public.employee_pay_rules from anon, authenticated" in sql


# --------------------------------------------------------------------------------------------- the page (Node)
@pytest.mark.skipif(NODE is None, reason="Node is not installed")
def test_the_page_sends_withheld_with_its_reason_and_says_it(tmp_path):
    got = run("""[
      pwRefundBody("withheld", "2026-11", "  โกง  น้ำแข็ง "), pwRefundBody("withheld", "2026-11", " "), pwRefundBody("withheld", "2026-11", null),
      pwRefundBody("pay", "2026-11", "x"), pwRefundBody(null, "2026-11"),
      pwRefundSaid({ kind: "withheld", note: "โกงน้ำแข็งบริษัท" }), pwRefundSaid({ kind: "pay" }), pwRefundSaid({ kind: "paid", late: true, month: "2026-10" }),
      pwRefundSaid(null), pwRefundSaid({ kind: "x" }),
      pwSaveSay({ items: { refund: { state: "ok", value: 0 } }, save_bf: { value: 4000 }, save_cf: { value: 0, state: "ok", note: "ไม่คืน — โกง" } }),
    ]""", {}, tmp_path)
    assert got[:5] == [{"savings_refund": "withheld", "savings_refund_month": "2026-11", "savings_refund_note": "โกง น้ำแข็ง"}, None, None,
                       {"savings_refund": "pay", "savings_refund_month": "2026-11"}, {"savings_refund": None}]
    assert got[5:10] == ["ไม่คืน — โกงน้ำแข็งบริษัท", "คืนในงวดนี้", "คืนแล้ว (งวด ต.ค. 2026)", "", ""]
    assert got[10].startswith("ยกมา 4,000") and got[10].endswith("ไม่คืน — โกง (เงินสะสมอยู่กับบริษัท)")
    js = (ROOT / "static" / "payroll.js").read_text(encoding="utf-8")
    for needle in ('btn("ไม่คืน", "withheld")', 'name: "savings_refund_note"', "PW_REFUND_WHY", "คืนสะสม: ${pwRefundSaid("):
        assert needle in js, needle
