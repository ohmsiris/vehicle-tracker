"""แก่งคอย's drivers' trip sheets (ใบลงเวลา – พนักงานขับรถ), the owner's decisions of 29 Nov 2026:

1. "data on the smaller pages are usually the correct one": for a KK driver the trip sheet is the MAIN source of his days and ค่าเที่ยว
   (and OT when written there); the summary (บันทึกการทำงาน) is a copy of it -- where they disagree the sheet is paid and the note says
   both figures, holding nothing (owner, 29 Dec 2026: "the copying is the problem not the card"; app/payroll.py kk_row, apply_work).
2. "kk is different bc we allow for 4 rest days per month": the ได้ / ไม่ได้ tick decides เบี้ยขยัน; with no tick, days >= period - 4
   (kk_bonus); the summary's word only compared. The งดเบี้ยขยัน line words it (no_bonus_words).
3. "there's no place for me to edit what if it's wrong?": the work rows of both kinds of page are fixed on the check page
   (line_edits["work"], app/inbox_ai.clean_work_edits, app/payroll.py edit_work_rows, static/inboxcheck.js ickWork*).
4. The reader returns page_kind trip_sheet with one row (bonus yes / no / ""); a page read before that gets a row derived from its
   person and written total (derive_trip_row), so no paid re-read is needed.
5. "016" / "(057)" on a แก่งคอย page is SB-KK016 / SB-KK057; a name-only sheet is matched by name only when one person fits.

The page reads below copy the shapes of the real 11/2026 file (เอกสาร 340.pdf, pages 7-23). Fakes only -- never the live database,
never a paid read."""
import json
import re
from datetime import timedelta

import pytest

from app import inbox, inbox_ai
from app import payroll as pw
from tests.test_advance_row_edits import FID, reads as adv_reads
from tests.test_inbox import _client, db, fake_reader, readers  # noqa: F401 -- db / readers: the engine's in-memory inbox_files
from tests.test_inbox_ai import VEH, FakeClient, ai_on, use_client  # noqa: F401 -- ai_on: a fixture
from tests.test_inbox_check_page import NODE, run
from tests.test_payroll import MONTH, START, TODAY, file, one, rate, rule, src
from tests.test_payroll_kk_forfeit import kk, kk_file, kk_page, trip_page


# --------------------------------------------------------------------------------------------- old reads (as the 11/2026 file has them)
def old_sheet(n, person, summary, written, codes=None, rows=None):
    """A trip sheet read before the reader had page_kind trip_sheet: a memo titled ใบลงเวลา."""
    return {"n": n, "page_kind": "memo", "title": "ใบลงเวลา – พนักงานขับรถ", "person": person, "summary": summary, "written_total": written,
            "employee_codes": codes if codes is not None else [], "lines": [], "work_rows": rows or []}


P13 = old_sheet(13, "ธนวัฒน์ (062)", "ใบลงเวลาพนักงานขับรถ 26 ต.ค.–25 พ.ย. 69 — ธนวัฒน์ (062) ค่าเที่ยว 7,980 บาท ทำงาน 30 วัน ได้เบี้ยขยัน", 7980, ["062"])
P15 = old_sheet(15, "วิน เตีย (022)", "ใบลงเวลาพนักงานขับรถ 26 ต.ค. - 25 พ.ย. 69 — วิน เตีย (022) 27 วัน ค่าเที่ยว 9,175 บาท", 9175, ["022"])
P17 = old_sheet(17, "อาม๊ว (027)", "ใบลงเวลาพนักงานขับรถ รหัส 027 อาม๊ว รอบ 26 ต.ค.–25 พ.ย. 69: 62 เที่ยว x 50 = 3,100 + OT 120, ทำงาน 31 วัน", None, ["027"])
P19 = old_sheet(19, "อินสิทธิ์ (057)", "ใบลงเวลาพนักงานขับรถ 26 ต.ค.–25 พ.ย. 69 — อินสิทธิ์ (057) ค่าเที่ยว 11,400 บาท 27 วัน เบี้ยขยันได้", 11400)
P9 = old_sheet(9, "สุบรรณ (002)", "ใบลงเวลาพนักงานขับรถ 26 ต.ค.–25 พ.ย. 69 — สุบรรณ (002) ค่าเที่ยว 11,150 บาท 26 วัน ไม่ได้เบี้ยขยัน", 11150, ["002"],
               rows=[{"ot": "", "code": "002", "days": "26", "name": "สุบรรณ", "note": "", "trip": "11150", "unsure": False}])
P12 = old_sheet(12, "ไม (016)", "ใบลงเวลาพนักงานขับรถ รหัส 016 (ไม) — ค่าเที่ยวรวม 7,458 บาท ทำงาน 31 วัน ได้เบี้ยขยัน", 7458, ["016"],
                rows=[{"ot": "", "code": "016", "days": "31", "name": "ไม", "note": "เบี้ยขยัน ได้", "trip": "7458", "unsure": True}])
P14 = old_sheet(14, "เต่าโกอู", "ใบลงเวลาพนักงานขับรถ 26 ต.ค.–25 พ.ย. 69 — เต่าโกอู ค่าเที่ยว 400 บาท (16 พ.ย.: 2 เที่ยว×25, 7 เที่ยว×50)", 400,
                rows=[{"ot": "", "code": "", "days": "", "name": "เต่าโกอู", "note": "", "trip": "400", "unsure": True}])


def test_a_trip_sheet_is_known_by_its_kind_or_by_an_old_reads_title():
    assert pw.is_trip_sheet(trip_page(9, "016", "ไม", "31", "7458")) and pw.is_trip_sheet(P15)
    assert not pw.is_trip_sheet(kk_page([("SB-KK001", "x", "31", "", "1", "", False)]))
    assert not pw.is_trip_sheet({"n": 3, "page_kind": "memo", "title": "หนังสือเตือน", "summary": "ตีห้า"})
    assert pw.is_work_page(kk_page([("SB-KK001", "x", "31", "", "1", "", False)])) and pw.is_work_page(P13)
    assert not pw.is_work_page(kk_page([])) and not pw.is_work_page({"n": 4, "page_kind": "expense", "work_rows": [{"code": "x"}]})


@pytest.mark.parametrize("text, tick", [("เบี้ยขยัน ได้", "yes"), ("เบี้ยขยัน ไม่ได้", "no"), ("ไม่ได้เบี้ยขยัน", "no"), ("เบี้ยขยันได้", "yes"),
                                        ("... ทำงาน 30 วัน ได้เบี้ยขยัน", "yes"), ("งดเบี้ยขยัน", "no"), ("ทำงาน 27 วัน", ""), ("", "")])
def test_the_bonus_box_in_words(text, tick):
    assert pw.bonus_tick(text) == tick


def test_an_old_read_gives_its_row_without_a_paid_re_read():
    rows = {p["n"]: pw.work_rows_of(p) for p in (P13, P15, P17, P19, P9, P12, P14)}
    assert rows[15] == [{"code": "022", "name": "วิน เตีย", "days": "27", "ot": "", "trip": "9175", "note": "", "bonus": "", "unsure": True, "derived": True}]
    assert (rows[13][0]["code"], rows[13][0]["days"], rows[13][0]["trip"], rows[13][0]["bonus"]) == ("062", "30", "7980", "yes")
    # no written total: the one "= x" of its description; "OT 120" is baht, never taken as hours
    assert (rows[17][0]["code"], rows[17][0]["trip"], rows[17][0]["days"], rows[17][0]["ot"]) == ("027", "3100", "31", "")
    # employee_codes [] although the person says "(057)" (the reader missed it)
    assert (rows[19][0]["code"], rows[19][0]["bonus"]) == ("057", "yes")
    # a row read before the box: from its note, else from the page's description (then unsure)
    assert (rows[12][0]["bonus"], rows[12][0].get("bonus_unsure")) == ("yes", None)
    assert (rows[9][0]["bonus"], rows[9][0]["bonus_unsure"]) == ("no", True)
    assert rows[14][0]["name"] == "เต่าโกอู" and rows[14][0]["code"] == ""
    # nothing found at all: still one row, blank, for the owner to fill in
    empty = pw.work_rows_of(old_sheet(30, "", "ใบลงเวลาพนักงานขับรถ", None))
    assert len(empty) == 1 and empty[0]["derived"] and (empty[0]["code"], empty[0]["trip"], empty[0]["days"]) == ("", "", "")
    # two figures of days in the description: not guessed
    assert pw.derive_trip_row(old_sheet(31, "x (001)", "ทำงาน 27 วัน หยุด 4 วัน", 100))["days"] == ""


@pytest.mark.parametrize("raw, branches, code", [("016", ["แก่งคอย"], "SB-KK016"), ("(057)", ["แก่งคอย"], "SB-KK057"), ("16", ["แก่งคอย"], "SB-KK016"),
                                                 ("SB-KK016", [], "SB-KK016"), ("sb kk 16", ["สระบุรี"], "SB-KK016"), ("016", ["สระบุรี"], None),
                                                 ("016", [], None), ("016", ["แก่งคอย", "สระบุรี"], None), ("000", ["แก่งคอย"], None), ("", ["แก่งคอย"], None)])
def test_a_bare_number_is_the_files_branchs_code(raw, branches, code):
    assert pw.trip_code(raw, branches) == code


def test_a_name_only_sheet_is_matched_only_when_one_person_fits():
    staff = [kk("SB-KK055", "เต่งโกอู"), kk("SB-KK057", "ธนสิทธิ์ บุตรดี", nickname="ต้อม"), kk("SB-KK062", "ธนวัฒน์ บุตรดี", nickname="เต๋า")]
    trips = pw.trip_records([kk_file(P14)])
    assert trips["by_code"] == {} and [r["name"] for r in trips["loose"]] == ["เต่าโกอู"]
    got = pw.kk_match(trips, staff)
    assert list(got["by_code"]) == ["SB-KK055"] and got["by_code"]["SB-KK055"]["by_name"] and got["unmatched"] == []
    # two people it could be: nobody's, listed
    two = pw.kk_match(trips, staff + [kk("SB-KK090", "เต่าโกอ")])
    assert two["by_code"] == {} and [r["page"] for r in two["unmatched"]] == [14]
    # a number that is nobody on the staff list: unmatched too
    odd = pw.kk_match(pw.trip_records([kk_file(trip_page(20, "099", "ใหม่", "27", "7600"))]), staff)
    assert odd["by_code"] == {} and odd["unmatched"][0]["code"] == "SB-KK099"


# --------------------------------------------------------------------------------------------- the pay page
def kk_src(*pages, files=None, **kw):
    """SB-KK016 and SB-KK006 drivers (KK-DRV, เบี้ยขยัน), SB-KK057 a driver, SB-KK013 production; the pages in one file (or `files`)."""
    people = [kk("SB-KK016", "โม เด", nickname="ไม"), kk("SB-KK006", "จำเริญ เพ็ชรมาลี", nickname="จำเริญ"), kk("SB-KK057", "อินสิทธิ์ บุตรดี", nickname="ต้อม"),
              kk("SB-KK013", "อาซู")]
    rules = [rule("SB-KK016", "KK-DRV", bonus=True), rule("SB-KK006", "KK-DRV", bonus=True), rule("SB-KK057", "KK-DRV", bonus=True),
             rule("SB-KK013", "KK-PROD", ot_rate=40)]
    return src(employees=people, rules=rules, rates=[rate(p["id"], 440) for p in people], advance_files=files or [kk_file(*pages)], **kw)


SUMMARY = kk_page([("SB-KK016", "นายโม เด", "31", "", "4458", "เบี้ยขยัน", False), ("SB-KK006", "นายจำเริญ", "24", "", "8800", "", False),
                   ("SB-KK013", "นายอาซู", "30", "48", "", "", False)])


def test_the_drivers_trip_sheet_is_paid_and_the_summary_is_the_cross_check():
    out = pw.build(kk_src(SUMMARY, trip_page(12, "016", "ไม", "31", "7458", bonus="yes")), MONTH, TODAY)
    p = one(out, "SB-KK016")
    t, d = p["cells"]["trip"], p["cells"]["days"]
    assert (t["state"], t["value"]) == ("ok", 7458)
    assert "บันทึกการทำงานคัดลอกไม่ตรง: ใบลงเวลา หน้า 12: 7,458 · บันทึกการทำงาน หน้า 7: 4,458 — จ่ายตามใบลงเวลา" in t["note"] and t["note"].startswith("ตามใบลงเวลา (เอกสาร 340 หน้า 12)")
    assert (d["state"], d["value"]) == ("ok", 31)                                    # the days agree
    assert p["go"]["trip"] == [{"to": "check", "file": "f340", "n": 12, "say": "ใบลงเวลา"}, {"to": "check", "file": "f340", "n": 7, "say": "บันทึกการทำงาน"}]
    assert p["money"]["items"]["trip"]["value"] == 7458
    f = file(out, "kk_work")
    assert f["state"] == "bad" and "ใบลงเวลา พขร. 1 ใบ (เอกสาร 340 หน้า 12)" in f["summary"]          # bad: SB-KK057 is on no paper
    assert "บันทึกการทำงานคัดลอกไม่ตรง 1 คน (จ่ายตามใบลงเวลา): SB-KK016" in f["summary"]


def test_a_sheet_without_a_summary_row_is_fine_and_a_summary_row_without_a_sheet_is_amber():
    out = pw.build(kk_src(SUMMARY, trip_page(12, "016", "ไม", "31", "4458", bonus="yes"), trip_page(19, "057", "อินสิทธิ์", "27", "11400", bonus="yes")),
                   MONTH, TODAY)
    a, b, c, d = (one(out, x)["cells"] for x in ("SB-KK057", "SB-KK006", "SB-KK013", "SB-KK016"))
    assert (a["days"]["state"], a["days"]["value"], a["trip"]["value"]) == ("ok", 27, 11400) and "ไม่มีในบันทึกการทำงาน" in a["trip"]["note"]
    assert (b["days"]["state"], b["trip"]["state"], b["trip"]["value"]) == ("carry", "carry", 8800) and "ไม่มีใบลงเวลา" in b["days"]["note"]
    assert b["days"]["note"].startswith("ตามบันทึกการทำงาน (เอกสาร 340 หน้า 7)")
    assert (c["days"]["state"], c["ot"]["value"]) == ("ok", 48) and "ใบลงเวลา" not in c["days"]["note"]      # not a driver: the summary
    assert (d["trip"]["state"], d["days"]["state"]) == ("ok", "ok") and "ตรงกับบันทึกการทำงาน (เอกสาร 340 หน้า 7)" in d["trip"]["note"]
    assert file(out, "kk_work")["state"] == "warn"
    # a % driver (no ค่าเที่ยว cell) never needs a sheet: kk_row says nothing about one
    row = pw.work_records([kk_file(SUMMARY)])["SB-KK006"]
    assert pw.kk_row(row, None, need_sheet=False) is row and pw.kk_row(None, None) is None


def test_a_sheets_blank_figure_takes_the_summarys_and_ot_hours_come_from_the_sheet_when_written():
    s = kk_page([("SB-KK016", "นายโม เด", "30", "48", "400", "", False)])
    out = pw.build(kk_src(s, trip_page(12, "016", "ไม", "", "400", ot="50")), MONTH, TODAY)
    c = one(out, "SB-KK016")["cells"]
    assert (c["days"]["value"], c["trip"]["value"]) == (30, 400)
    assert "วันทำงานตามบันทึกการทำงาน (เอกสาร 340 หน้า 7) — ใบลงเวลาไม่ได้เขียน" in c["days"]["note"]
    w = pw.kk_row(pw.work_records([kk_file(s)])["SB-KK016"], pw.trip_records([kk_file(trip_page(12, "016", "ไม", "", "400", ot="50"))])["by_code"]["SB-KK016"])
    assert (w["ot"], w["cross"]["ot"]) == (50, "ใบลงเวลา หน้า 12: 50 ชม. · บันทึกการทำงาน หน้า 7: 48 ชม.")


def test_a_non_driver_with_a_trip_sheet_is_paid_from_the_sheet_too():
    """Owner, 29 Dec 2026: "you should refer to the time cards instead of the summary" (until then "KK non-drivers: summary only"): SB-KK013
    (KK-PROD) with a driver's sheet that says other figures is paid the sheet's; the note says to set his group to KK-DRV if he drives."""
    s = kk_page([("SB-KK013", "นายอาซู", "24", "48", "4600", "", False)])
    p = one(pw.build(kk_src(s, trip_page(14, "013", "อาซู", "27", "7600", ot="50")), MONTH, TODAY), "SB-KK013")
    c = p["cells"]
    assert (c["days"]["value"], c["ot"]["value"], c["trip"]["value"], c["days"]["state"], c["ot"]["state"]) == (27, 50, 7600, "ok", "ok")
    assert "คัดลอกไม่ตรง: ใบลงเวลา หน้า 14: 27 วัน · บันทึกการทำงาน หน้า 7: 24 วัน — จ่ายตามใบลงเวลา" in c["days"]["note"]
    assert "กลุ่มนี้ไม่ใช่ พขร. (KK-DRV) — ถ้าเป็นคนขับ ตั้งกลุ่มเป็น KK-DRV" in c["days"]["note"]
    w = pw.kk_row(None, pw.trip_records([kk_file(trip_page(14, "013", "อาซู", "27", "7600"))])["by_code"]["SB-KK013"], driver=False)
    assert (w["days"], w["trip"], w["use"]) == (27, 7600, "ใบลงเวลา") and not [t for t, amber in w["extra"] if amber]


def test_a_card_the_summary_repeats_asks_nothing_and_a_pale_one_it_does_not_repeat_still_asks():
    """Owner, 29 Dec 2026: "i shouldnt have had to click ถูกแล้ว when you have all the data"."""
    def cells(trip, name="วิน เตีย", **kw):
        return one(pw.build(kk_src(kk_page([("SB-KK016", "โม", "31", "", "4458", "", False)]), trip_page(12, "016", name, "31", trip, **kw)), MONTH, TODAY), "SB-KK016")["cells"]
    assert [cells("4458", unsure=True)[k]["state"] for k in ("days", "trip")] == ["ok", "ok"]          # misread name, unsure: same figures
    odd = cells("4450", unsure=True)
    assert odd["days"]["state"] == "carry" and "อ่านไม่ชัด" in odd["days"]["note"] and "ชื่อในกระดาษ" in odd["days"]["note"]
    assert cells("4450", name="โม")["trip"]["state"] == "ok"                                           # read clearly: the copy is off


def test_an_old_read_and_two_sheets_read_alike_are_amber():
    p20 = old_sheet(20, "อาแท๊บ (028)", "ใบลงเวลาพนักงานขับรถ — อาแท๊บ (028) ค่าเที่ยว 22×25 + 141×50 = 7,600 บาท, ทำงาน 27 วัน", 7600)
    p22 = old_sheet(22, "นายเมี่ยววิน (029)", "ใบลงเวลาพนักงานขับรถ — นายเมี่ยววิน (029): 22 เที่ยว×25 + 141 เที่ยว×50 = ค่าเที่ยว 7,600 บาท, ทำงาน 27 วัน", 7600, ["029"])
    trips = pw.trip_records([kk_file(p20, p22)])["by_code"]
    assert set(trips) == {"SB-KK028", "SB-KK029"} and all(r["derived"] for r in trips.values())
    assert "ใบลงเวลาหน้า 22 อ่านได้ 27 วัน ค่าเที่ยว 7,600 เท่ากันทุกช่อง — ตรวจกระดาษ แล้วกด ถูกแล้ว ถ้าตรงกับรูป" == trips["SB-KK028"]["twin"]
    w = pw.kk_row(None, trips["SB-KK029"], need_sheet=True)
    assert [t for t, amber in w["extra"] if amber] == ["อ่านจากคำอธิบายหน้า (หน้านี้อ่านก่อนมีตารางใบลงเวลา) — ตรวจกับรูป หรืออ่านหน้านี้ใหม่",
                                                       "ใบลงเวลาหน้า 20 อ่านได้ 27 วัน ค่าเที่ยว 7,600 เท่ากันทุกช่อง — ตรวจกระดาษ แล้วกด ถูกแล้ว ถ้าตรงกับรูป"]
    # the same code on two sheets of one file: not trusted
    twice = pw.trip_records([kk_file(trip_page(12, "016", "ไม", "31", "7458"), trip_page(13, "016", "ไม", "30", "7000"))])["by_code"]["SB-KK016"]
    assert "ใบลงเวลาของรหัสนี้มี 2 ใบในไฟล์เดียวกัน (หน้า 12 และ 13)" == twice["clash"]


@pytest.mark.parametrize("tick, days, word, value, state, short", [
    ("yes", "24", "", 1000, "ok", ""),                             # the tick decides, whatever the days (HQ 10/2026: KK006 at 25)
    ("no", "31", "", 0, "ok", "ใบลงเวลาติ๊ก ไม่ได้"),
    ("", "27", "", 1000, "ok", ""),                               # no tick: 31 - 4 = 27 days is enough
    ("", "26", "", 0, "ok", "หยุดเกิน 4 วัน (หยุด 5 วัน)"),
    ("no", "31", "เบี้ยขยัน", 0, "ok", "ใบลงเวลาติ๊ก ไม่ได้"),         # the summary says otherwise: the card's tick stands
    ("yes", "31", "เบี้ยขยัน", 1000, "ok", ""),
    ("", "26", "เบี้ยขยัน", 0, "carry", "หยุดเกิน 4 วัน (หยุด 5 วัน)"),
])
def test_kk_bonus_follows_the_tick_else_four_rest_days(tick, days, word, value, state, short):
    s = kk_page([("SB-KK016", "โม", days, "", "7458", word, False)])
    b = one(pw.build(kk_src(s, trip_page(12, "016", "ไม", days, "7458", bonus=tick)), MONTH, TODAY), "SB-KK016")["money"]["items"]["bonus"]
    assert (b["value"], b["state"], b["short"], b["kk"]) == (value, state, short, True)
    if tick:
        assert b["how"] == f"ใบลงเวลา (เอกสาร 340 หน้า 12) ติ๊ก {'ได้' if tick == 'yes' else 'ไม่ได้'}" and b["src"] == "ใบลงเวลา"
    else:
        assert b["how"] == f"ทำงาน {days} จาก 31 วัน (แก่งคอยหยุดได้ 4 วัน) · ใบลงเวลาไม่ได้ติ๊กได้ / ไม่ได้" and b["src"] == "วันทำงาน"
    if word and state == "carry":
        assert "บันทึกการทำงาน (เอกสาร 340 หน้า 7) เขียน “เบี้ยขยัน”" in b["why"]


def test_kk_bonus_with_no_sheet_and_the_pure_rule():
    # no sheet: the 4-rest-days rule, amber with the days (they are: no ใบลงเวลา)
    b = one(pw.build(kk_src(SUMMARY), MONTH, TODAY), "SB-KK006")["money"]["items"]["bonus"]
    assert (b["value"], b["state"]) == (0, "carry") and b["how"] == "ทำงาน 24 จาก 31 วัน (แก่งคอยหยุดได้ 4 วัน) · ไม่มีใบลงเวลา"
    assert b["short"] == "หยุดเกิน 4 วัน (หยุด 7 วัน)"
    assert pw.kk_bonus(None, None, 31)["state"] == "miss" and pw.kk_bonus(None, 27, 31)["give"] is True
    assert pw.kk_bonus(None, 26, 30)["give"] is True and pw.kk_bonus(None, 25, 30)["give"] is False
    # an old read's tick (from its description): amber
    w = pw.kk_row(None, pw.trip_records([kk_file(P13)])["by_code"]["SB-KK062"], need_sheet=True)
    got = pw.kk_bonus(w, 30, 31)
    assert (got["give"], got["state"], got["why"]) == (True, "carry", "ติ๊กเบี้ยขยันอ่านจากคำอธิบายหน้า — ตรวจกับรูป")


def test_the_no_bonus_line_words_kaeng_khois_reasons():
    def row(code, group, value, kk_=False, short="", how=""):
        return {"code": code, "name": f"คน {code}", "group": group, "hold": False, "status": {"key": "active"}, "cells": {"nobonus": pw.NA},
                "money": {"items": {"bonus": {"state": "ok", "value": value, "how": how, "kk": kk_, "short": short}}}}
    rows = [row("D2", "DRV-A", 0, how="ไม่ครบ: 07/11"), row("SB-KK006", "KK-DRV", 0, True, "ใบลงเวลาติ๊ก ไม่ได้"),
            row("SB-KK062", "KK-DRV", 0, True, "หยุดเกิน 4 วัน (หยุด 6 วัน)"), row("SB-KK001", "KK-DRV", 1000, True)]
    assert pw.no_bonus_words(rows) == ("งวดนี้คนขับที่ไม่ได้เบี้ยขยัน — มาไม่ครบ 1 คน: D2 คน D2 (ขาด 07/11) · แก่งคอย 2 คน: "
                                       "SB-KK006 คน SB-KK006 (ใบลงเวลาติ๊ก ไม่ได้), SB-KK062 คน SB-KK062 (หยุดเกิน 4 วัน (หยุด 6 วัน))")
    out = pw.build(kk_src(SUMMARY, trip_page(12, "016", "ไม", "31", "4458", bonus="no")), MONTH, TODAY)
    line = next(k for k in out["kinds"] if k["key"] == "nobonus")["source"]
    assert "แก่งคอย 2 คน: " in line and "SB-KK016 โม เด (ไม) (ใบลงเวลาติ๊ก ไม่ได้)" in line and "SB-KK006 จำเริญ เพ็ชรมาลี (หยุดเกิน 4 วัน (หยุด 7 วัน))" in line
    assert "มาไม่ครบ" not in line and "SB-KK057" not in line                  # his days are not known yet: not "no bonus"


# --------------------------------------------------------------------------------------------- the owner's fixes, read by the pay page
def test_the_owners_fixes_are_what_the_pay_page_reads():
    sheet = trip_page(12, "016", "ไม", "31", "7458", bonus="yes", unsure=True)
    f = kk_file(SUMMARY, sheet, P15)
    f["preview"] = {"line_edits": {"edits": {}, "added": [], "work": {
        "12": {"edits": {"0": {"trip": 4458}}},                                   # the sheet was misread: it says 4,458
        "15": {"edits": {"0": {"ok": True}}},                                     # the derived row checked against the scan
        "7": {"edits": {"2": {"delete": True}}, "added": [{"id": "w1", "code": "SB-KK090", "name": "ใหม่", "days": 20, "ot": "", "trip": "",
                                                          "note": "", "bonus": ""}]}}}}
    trips = pw.trip_records([f])["by_code"]
    assert (trips["SB-KK016"]["trip"], trips["SB-KK016"]["unsure"], trips["SB-KK016"]["edited"]) == (4458, False, True)
    assert (trips["SB-KK022"]["derived"], trips["SB-KK022"]["unsure"]) == (False, False)
    table = pw.work_records([f])
    assert "SB-KK013" not in table and table["SB-KK090"]["days"] == 20
    out = pw.build(kk_src(files=[f]), MONTH, TODAY)
    t = one(out, "SB-KK016")["cells"]["trip"]
    assert (t["state"], t["value"]) == ("ok", 4458) and "ไม่ตรง" not in t["note"]
    assert one(out, "SB-KK013")["cells"]["days"]["state"] == "miss"                  # his row was taken off the summary
    # the loader's own column (work_edits) wins over the preview
    g = {**f, "work_edits": {}}
    assert pw.trip_records([g])["by_code"]["SB-KK016"]["trip"] == 7458
    assert pw.edit_work_rows([{"code": "1"}], {"edits": {"5": {"days": 1}}}) == [{"code": "1"}]          # a row it does not have


def test_the_check_pages_view_of_the_work_pages():
    pv = {"ai_pages": [SUMMARY, trip_page(12, "016", "ไม", "31", "7458", bonus="yes"), P15, P14,
                       {"n": 3, "page_kind": "memo", "title": "หนังสือเตือน"}], "branch": "แก่งคอย"}
    v = pw.work_pages_view(pv, ["แก่งคอย"])
    assert set(v) == {"7", "12", "15", "14"} and v["7"]["kind"] == "table" and v["12"]["kind"] == "trip"
    assert v["12"]["codes"] == ["SB-KK016"] and v["12"]["compare"] == {"0": "บันทึกการทำงาน หน้า 7: 31 วัน · ค่าเที่ยว 4,458"} and v["12"]["differ"] == {"0": True}
    assert v["7"]["compare"]["0"] == "ใบลงเวลา หน้า 12: 31 วัน · ค่าเที่ยว 7,458" and v["7"]["differ"]["0"] is True
    assert v["15"]["rows"][0]["derived"] and v["15"]["compare"] == {"0": "ไม่มีในบันทึกการทำงาน"} and v["14"]["codes"] == [""]
    # with the owner's saved fix the two agree
    pv["line_edits"] = {"work": {"12": {"edits": {"0": {"trip": 4458}}}}}
    assert pw.work_pages_view(pv, ["แก่งคอย"])["12"]["differ"] == {"0": False}


# --------------------------------------------------------------------------------------------- the reader
def test_the_reader_has_a_trip_sheet_kind_with_one_row_and_its_bonus_box():
    assert "trip_sheet" in inbox_ai.PAGE_KINDS and inbox_ai.KIND_TH["trip_sheet"] == "ใบลงเวลา พขร."
    w = inbox_ai._WORK
    assert w["properties"]["bonus"]["enum"] == ["yes", "no", ""] and "bonus" in w["required"] and set(w["required"]) == set(w["properties"])
    assert "exactly ONE row" in inbox_ai.PAGE_SCHEMA["properties"]["work_rows"]["description"]
    p = inbox_ai.PROMPT
    assert "trip_sheet: ONE driver's own time sheet \"ใบลงเวลา – พนักงานขับรถ\"" in p and "Never a memo." in p
    assert "On a trip_sheet ALWAYS exactly one row" in p and "3-digit staff number" in p and "OT HOURS only" in p
    assert "never copy a figure from another page" in p


def test_a_trip_sheet_page_is_noted_never_booked_and_never_an_hr_paper(monkeypatch):
    from app import inbox_hr, supabase
    monkeypatch.setattr(supabase, "configured", lambda: False)
    monkeypatch.setattr(inbox_ai, "_vehicles", lambda: VEH)
    rs = adv_reads() + [{**trip_page(7, "SB-KK016", "ไม", "31", "7458", bonus="yes"), "date_from": None, "date_to": None, "branch_hints": [],
                         "cover_parts": {"expense": 0, "fuel": 0, "advance": 0}, "summary": "ใบลงเวลา ไม (016)",
                         "bill": {"party": "", "doc_no": "", "date": "", "period_month": "", "total": None, "what": "", "account": "7900"}}]
    pv = inbox_ai.from_pages(rs, "สิ้นเดือน.pdf", {})
    assert any(m["page"] == 7 and m["kind"] == "memo" for m in pv["acc_docs_batch"]["memos"])
    assert next(c for c in pv["page_checks"] if c["page"] == 7)["kind_th"]
    assert not any(r.get("page") == 7 and r.get("amount") for r in pv["batches"][0]["rows"])
    assert "ใบลงเวลา พขร. 1 ใบ (วัน / ค่าเที่ยว / เบี้ยขยัน) ใช้ในหน้าคำนวณเงินเดือน" in pv["note"]
    assert "trip_sheet" not in inbox_hr.HR_PAGE_KINDS


# --------------------------------------------------------------------------------------------- the fixes: checked, saved, kept
def work_reads():
    return adv_reads() + [{**trip_page(7, "016", "ไม", "31", "7458", bonus="yes"), "summary": "ใบลงเวลา"}, {**P15, "n": 8}]


@pytest.fixture
def off_db(monkeypatch):
    from app import supabase
    monkeypatch.setattr(supabase, "configured", lambda: False)
    monkeypatch.setattr(inbox_ai, "_vehicles", lambda: VEH)


@pytest.mark.parametrize("work, says", [
    ({"4": {"edits": {"0": {"days": 1}}}}, "เฉพาะหน้าบันทึกการทำงานหรือใบลงเวลา (หน้า 4)"),
    ({"5": {"edits": {"0": {"days": 1}}}}, "เฉพาะหน้าบันทึกการทำงานหรือใบลงเวลา (หน้า 5)"),          # an advance list without work rows
    ({"7": {"edits": {"1": {"days": 1}}}}, "ไม่พบแถวที่ 1"),
    ({"8": {"edits": {"0": {"days": 63}}}}, "วันทำงานต้องไม่ติดลบและไม่เกิน 62"),
    ({"8": {"edits": {"0": {"trip": -1}}}}, "ค่าเที่ยวต้องไม่ติดลบ"),
    ({"8": {"edits": {"0": {"ot": "สิบ"}}}}, "OTต้องเป็นตัวเลข"),
    ({"8": {"edits": {"0": {"days": True}}}}, "วันทำงานต้องเป็นตัวเลข"),
    ({"8": {"edits": {"0": {"bonus": "ได้"}}}}, "เบี้ยขยันต้องเป็น ได้ / ไม่ได้ / ไม่ได้เขียน"),
    ({"8": {"edits": {"0": {"code": "KK16"}}}}, "รหัสพนักงานต้องเป็นแบบ SB-XX000 หรือเลข 3 หลัก"),
    ({"8": {"edits": {"0": {"amount": 1}}}}, "แก้ช่อง amount ไม่ได้"),
    ({"8": {"added": [{"id": "w1", "days": 3}]}}, "ใส่รหัสพนักงานหรือชื่อ"),
    ({"8": {"added": [{"id": "r1", "code": "016"}]}}, "รหัสแถวไม่ถูกต้อง"),
    ({"8": {"drop": [0]}}, "ข้อมูลที่แก้ในตารางวันทำงานไม่ถูกต้อง"),
    (["8"], "ข้อมูลที่แก้ในตารางวันทำงานไม่ถูกต้อง"),
])
def test_what_the_work_table_sends_is_checked_strictly(off_db, work, says):
    pv = inbox_ai.from_pages(work_reads(), "x.pdf", {})
    with pytest.raises(ValueError, match=re.escape(says)):
        inbox_ai.clean_work_edits(pv, work)


def test_clean_work_rows_are_numbers_or_blank_and_a_short_number_is_padded(off_db):
    pv = inbox_ai.from_pages(work_reads(), "x.pdf", {})
    got = inbox_ai.clean_work_edits(pv, {"8": {"edits": {"0": {"code": "22", "days": "27", "trip": "9,195", "ot": "-", "bonus": "no", "ok": True}}},
                                         "7": {"edits": {"0": {"ok": False}}, "added": [{"id": "w1", "code": "sb-kk090", "days": "20"}]}})
    assert got == {"8": {"edits": {"0": {"code": "022", "days": 27.0, "trip": 9195.0, "ot": "", "bonus": "no", "ok": True}}, "added": []},
                   "7": {"edits": {}, "added": [{"id": "w1", "code": "SB-KK090", "name": "", "days": 20.0, "ot": "", "trip": "", "note": "", "bonus": "",
                                                    "off": ""}]}}
    assert inbox_ai.clean_work_edits(pv, None) == {} and inbox_ai.clean_work_edits(pv, {}) == {}
    assert inbox_ai.has_edits({"work": got}) and not inbox_ai.has_edits({"work": {}})


def work_row(db, edits=None, **extra):
    pv = inbox_ai.from_pages(work_reads(), "สิ้นเดือน.pdf", {}, line_edits=edits)
    pv = {**pv, "half": "end", "ai_images": {str(i): f"accdocs/inbox/{FID}/p{i}.jpg" for i in range(1, 9)}}   # the end-of-month copy
    db.rows[FID] = {"id": FID, "file_name": "สิ้นเดือน.pdf", "kind": "scan", "status": "read", "storage_path": f"inbox/{FID}.pdf",
                    "mime_type": "application/pdf", "batches": [], "choices": {}, "branches": ["แก่งคอย"], "_t": 0, "sha256": "s",
                    "ai_usage": {"model": "m", "calls": 8, "input_tokens": 8000, "output_tokens": 1600}, "month": "2026-11",
                    "preview": json.loads(json.dumps(pv)), **extra}
    return db.rows[FID]


@pytest.fixture
def engine(monkeypatch, db, readers):
    monkeypatch.setattr(inbox_ai, "_vehicles", lambda: VEH)
    monkeypatch.setattr(inbox_ai, "_cash_fuel_lines", lambda m, b, h: [])
    monkeypatch.setattr(inbox_ai, "_earlier_docs", lambda *a: [])
    log: list = []
    readers.append(fake_reader("scan", 0, log=log))
    return log


FIXW = {"8": {"edits": {"0": {"days": 24.0, "trip": 9195.0}}, "added": []}}


def test_saving_the_work_rows_keeps_them_and_the_page_shows_them(db, engine):
    work_row(db)
    got = inbox.get(FID)
    assert set(got["work_pages"]) == {"7", "8"} and got["work_pages"]["7"]["codes"] == ["SB-KK016"]
    v0 = got["edits_version"]
    out = inbox.save_edits(FID, {"edits": {}, "added": [], "work": {"8": {"edits": {"0": {"days": "24", "trip": "9,195"}}}}}, version=v0)
    assert db.rows[FID]["preview"]["line_edits"] == {"edits": {}, "added": [], "work": FIXW}
    assert out["edits_version"] != v0                                                   # a work fix changes the version too
    with pytest.raises(inbox.InboxError, match="จากที่อื่น"):
        inbox.save_edits(FID, {"edits": {}, "added": []}, version=v0)
    with pytest.raises(inbox.InboxError, match="ค่าเที่ยวต้องไม่ติดลบ"):
        inbox.save_edits(FID, {"work": {"8": {"edits": {"0": {"trip": -5}}}}}, version=out["edits_version"])
    # the loader's columns, as the pay page reads them (the made-up file waits for a choice: read as read)
    f = {**db.rows[FID], "pages": db.rows[FID]["preview"]["ai_pages"], "half": "end", "branches": ["แก่งคอย"], "status": "read",
         "work_edits": db.rows[FID]["preview"]["line_edits"]["work"]}
    assert (pw.trip_records([f])["by_code"]["SB-KK022"]["days"], pw.trip_records([f])["by_code"]["SB-KK022"]["edited"]) == (24, True)
    inbox.save_edits(FID, {"edits": {}, "added": [], "work": {}}, version=out["edits_version"])            # all taken back
    assert "line_edits" not in db.rows[FID]["preview"]


def test_who_may_not_see_pay_cannot_change_the_work_rows(db, engine):
    work_row(db, edits={"edits": {}, "added": [], "work": FIXW})
    got = inbox.get(FID, see_pay=False)
    assert got["can_edit_rows"] is False
    v0 = got["edits_version"]
    with pytest.raises(inbox.Forbidden, match="ตารางวันทำงาน / ค่าเที่ยว"):
        inbox.save_edits(FID, {"edits": {}, "added": [], "work": {"8": {"edits": {"0": {"days": 1}}}}}, see_pay=False, version=v0)
    with pytest.raises(inbox.Forbidden):
        inbox.save_edits(FID, {"edits": {}, "added": [], "work": {}}, see_pay=False, version=v0)
    inbox.save_edits(FID, {"edits": {"p2:l1": {"amount": 450}}, "added": []}, see_pay=False, version=v0)       # not sent: kept
    assert db.rows[FID]["preview"]["line_edits"]["work"] == FIXW


def test_the_work_rows_over_the_route(db, engine, monkeypatch):
    work_row(db)
    c = _client(monkeypatch)
    h = {"X-App-Token": "secret"}
    ver = c.get(f"/api/accounts/inbox/{FID}", headers=h).json()["edits_version"]
    r = c.post(f"/api/accounts/inbox/{FID}/edits", headers=h, json={"line_edits": {"edits": {}, "added": [], "work": {"7": {"edits": {"0": {"bonus": "no"}}}}},
                                                                     "version": ver})
    assert r.status_code == 200, r.text
    assert r.json()["preview"]["line_edits"]["work"] == {"7": {"edits": {"0": {"bonus": "no"}}, "added": []}} and "work_pages" in r.json()
    bad = c.post(f"/api/accounts/inbox/{FID}/edits", headers=h, json={"line_edits": {"work": {"7": {"edits": {"0": {"bonus": "maybe"}}}}},
                                                                       "version": r.json()["edits_version"]})
    assert bad.status_code == 422 and "เบี้ยขยัน" in bad.json()["detail"]


def test_a_page_read_again_starts_its_work_rows_afresh(db, engine, monkeypatch, ai_on):
    edits = {"edits": {}, "added": [], "work": {**FIXW, "7": {"edits": {"0": {"ok": True}}, "added": []}}}
    work_row(db, edits=edits)
    inbox.reread(FID)                                                                    # อ่านใหม่ (no AI): kept
    assert db.rows[FID]["preview"]["line_edits"]["work"] == edits["work"]
    new8 = {**trip_page(8, "022", "วิน เตีย", "24", "9195", bonus="no"), "date_from": None, "date_to": None, "branch_hints": [], "summary": "",
            "cover_parts": {"expense": 0, "fuel": 0, "advance": 0}, "advance_rows": [],
            "bill": {"party": "", "doc_no": "", "date": "", "period_month": "", "total": None, "what": "", "account": "7900"}}
    use_client(monkeypatch, FakeClient([{}] * 7 + [new8]))
    out = inbox_ai.reread_pages(db.rows[FID]["preview"], [8], {}, fetch=lambda path: b"\xff\xd8 jpeg")
    assert out["line_edits"]["work"] == {"7": {"edits": {"0": {"ok": True}}, "added": []}}
    assert any("การแก้วัน / ค่าเที่ยวของหน้านี้ที่บันทึกไว้ 1 แถวถูกเอาออก" in f for f in out["flags"])
    assert pw.work_rows_of(next(p for p in out["ai_pages"] if p["n"] == 8))[0]["bonus"] == "no"


# --------------------------------------------------------------------------------------------- the check page (static/inboxcheck.js, in Node)
@pytest.fixture
def node_work(off_db):
    if NODE is None:
        pytest.skip("Node is not installed")
    pv = inbox_ai.from_pages(work_reads(), "x.pdf", {}, line_edits={"edits": {}, "added": [], "work": {"8": {"edits": {"0": {"days": 24}}, "added": []}}})
    pv = {**json.loads(json.dumps(pv)), "half": "end"}                                # the end-of-month copy (a mid-month one shows none)
    return {"preview": pv, "accounts": inbox_ai.chart_list(), "vehicles": VEH, "work_pages": json.loads(json.dumps(pw.work_pages_view(pv, ["แก่งคอย"])))}


def test_the_work_rows_payload_and_the_count(node_work, tmp_path):
    got = run("""(() => {
      const saved = ickCopy(DATA.preview.line_edits);
      ick.f = DATA; ick.saved = saved; ick.draft = ickCopy(saved);
      const view = (n) => ickWorkView(n, ickWorkOf(DATA, n), ick.draft);
      const out = { start: ickCount(saved, ick.draft), copied: saved.work, norm: [ickWorkNorm("code", " 16 "), ickWorkNorm("days", "27.0"), ickWorkNorm("trip", "9,195")] };
      out.before = view(8).map((v) => [v.key, v.v.days, v.v.trip, v.edited, v.unsure, v.derived, v.code, v.compare]);
      ickWorkSet(7, view(7)[0], "trip", "4,458");
      ickWorkSet(7, view(7)[0], "bonus", "no");
      ickWorkSet(8, view(8)[0], "days", "24");                     // typed back to what is saved: no change
      ickWorkFlag(8, view(8)[0], "ok", true);
      out.n = ickCount(saved, ick.draft);
      out.payload = ickPayload(ick.draft);
      out.after = view(7).map((v) => [v.key, v.v.trip, v.v.bonus, [...v.chg].sort(), v.state]);
      ickWorkToggle(7, view(7)[0]);
      out.deleted = view(7)[0].state;
      ickWorkToggle(7, view(7)[0]);
      const id = ickWorkAdd(7);
      ickWorkSet(7, view(7).find((v) => v.key === `+${id}`), "code", "SB-KK090");
      out.added = view(7).map((v) => [v.key.startsWith("+") ? "+" : v.key, v.state]);
      out.n2 = ickCount(saved, ick.draft);
      return out;
    })()""", node_work, tmp_path)
    assert got["start"] == 0 and got["copied"] == {"8": {"edits": {"0": {"days": 24}}, "added": []}} and got["norm"] == ["016", 27, 9195]
    assert got["before"] == [["0", 24, "9175", True, False, True, "SB-KK022", "ไม่มีในบันทึกการทำงาน"]]
    assert got["n"] == 2
    assert got["payload"] == {"edits": {}, "added": [], "work": {"7": {"edits": {"0": {"trip": "4,458", "bonus": "no"}}, "added": []},
                                                                 "8": {"edits": {"0": {"days": 24, "ok": True}}, "added": []}}}
    assert got["after"] == [["0", "4,458", "no", ["bonus", "trip"], "row"]] and got["deleted"] == "deleted"
    assert got["added"] == [["0", "row"], ["+", "new"]] and got["n2"] == 3


def test_the_work_card_is_on_its_page_and_read_only_without_pay(node_work, tmp_path):
    test = """(() => {
      const made = [];
      globalThis.el = (tag, attrs, ...kids) => { const n = { tag, attrs: attrs || {}, kids: kids.flat().filter((k) => k != null && k !== false),
        classList: { toggle() {} }, addEventListener() {}, set textContent(t) { this._t = t; }, get textContent() { return this._t; } };
        made.push(n); return n; };
      globalThis.document = { querySelector: () => null };
      globalThis.ickRepaint = () => {};
      const words = (n) => typeof n === "string" ? n : [n.attrs.text || "", n._t || "", ...(n.kids || []).map(words)].join(" ");
      ick.f = DATA; ick.saved = ickCopy(DATA.preview.line_edits); ick.draft = ickCopy(ick.saved); ick.editable = true;
      const card = (n) => ickWorkEl({ n, image: true });
      const trip = card(8), none = ickWorkEl({ n: 2, image: true });
      const inputs = () => made.filter((x) => x.tag === "input" || x.tag === "select");
      const free = inputs().every((x) => !x.disabled);
      ick.f = { ...DATA, can_edit_rows: false };
      made.length = 0;
      const ro = words(card(8));
      return { trip: words(trip), none, free, locked: inputs().every((x) => x.disabled), ro };
    })()"""
    got = run(test, node_work, tmp_path)
    assert got["none"] is None and got["free"] and got["locked"]
    assert "ใบลงเวลา พขร.: วัน / ค่าเที่ยว / OT / เบี้ยขยัน" in got["trip"] and "อ่านหน้านี้ใหม่ (เอาตารางใบลงเวลา)" in got["trip"]
    assert "หน้านี้อ่านก่อนมีตารางใบลงเวลา" not in got["trip"]          # its one row was fixed and saved: no warning, the re-read stays
    assert "แก้ตารางนี้ได้เฉพาะผู้มีเมนูรายชื่อพนักงาน (รวมค่าจ้าง)" in got["ro"]


# --------------------------------------------------------------------------------------------- the reviews of 29 Nov 2026
def test_two_sheets_read_alike_stop_being_amber_once_the_owner_confirms_each():
    """Review 1: SB-KK028 (p20) and SB-KK029 (p22) really write the same figures -- the twin amber was never cleared, so the form
    could never go out. ถูกแล้ว (or a fix) on a sheet ends ITS twin warning; the other stays until it is checked too."""
    p20 = old_sheet(20, "อาแท๊บ (028)", "ใบลงเวลาพนักงานขับรถ — อาแท๊บ (028) ค่าเที่ยว 7,600 บาท, ทำงาน 27 วัน", 7600)
    p22 = old_sheet(22, "นายเมี่ยววิน (029)", "ใบลงเวลาพนักงานขับรถ — นายเมี่ยววิน (029) ค่าเที่ยว 7,600 บาท, ทำงาน 27 วัน", 7600, ["029"])
    one_ok = {**kk_file(p20, p22), "work_edits": {"20": {"edits": {"0": {"ok": True}}, "added": []}}}
    t = pw.trip_records([one_ok])["by_code"]
    assert t["SB-KK028"]["twin"] == "" and t["SB-KK028"]["edited"] and t["SB-KK029"]["twin"].startswith("ใบลงเวลาหน้า 20 อ่านได้")
    both = {**one_ok, "work_edits": {"20": {"edits": {"0": {"ok": True}}, "added": []}, "22": {"edits": {"0": {"ok": True}}, "added": []}}}
    t = pw.trip_records([both])["by_code"]
    assert t["SB-KK028"]["twin"] == t["SB-KK029"]["twin"] == ""
    # on the pay page: both confirmed, with the summary saying the same -> green
    s = kk_page([("SB-KK028", "อาแท๊บ", "27", "", "7600", "", False), ("SB-KK029", "เมี่ยววิน", "27", "", "7600", "", False)])
    people = [kk("SB-KK028", "อาแท๊บ"), kk("SB-KK029", "เมี่ยววิน")]
    rules = [rule("SB-KK028", "KK-DRV", bonus=True), rule("SB-KK029", "KK-DRV", bonus=True)]
    f = {**kk_file(s, p20, p22), "work_edits": both["work_edits"]}
    out = pw.build(src(employees=people, rules=rules, rates=[rate(p["id"], 440) for p in people], advance_files=[f]), MONTH, TODAY)
    for code in ("SB-KK028", "SB-KK029"):
        c = one(out, code)["cells"]
        assert (c["days"]["state"], c["trip"]["state"]) == ("ok", "ok"), (code, c["days"]["note"])


def test_a_bare_number_or_a_name_on_the_summary_is_never_dropped_silently(off_db):
    """Reviews 1 and 2: "16" typed on the summary was saved as "016" and then dropped by the pay page (read_code only); an added row with
    a name only did nothing. The summary now reads "016" as SB-KK016 (the file's branch), and an added row needs a code."""
    s = kk_page([("SB-KK016", "นายโม เด", "31", "", "4458", "", False)])
    f = {**kk_file(s), "work_edits": {"7": {"edits": {"0": {"code": "047"}}, "added": [{"id": "w1", "code": "016", "days": 30.0}]}}}
    got = pw.work_records([f])
    assert set(got) == {"SB-KK047", "SB-KK016"} and got["SB-KK016"]["days"] == 30 and got["SB-KK047"]["days"] == 31
    # a bare number on a file of no single branch is nobody's (never another branch's code)
    assert pw.work_records([{**f, "branches": []}]) == {}
    pv = inbox_ai.from_pages(work_reads(), "x.pdf", {})
    pv["ai_pages"].append({**kk_page([("SB-KK001", "x", "31", "", "1", "", False)], n=9)})
    with pytest.raises(ValueError, match="บันทึกการทำงานจับคู่ด้วยรหัสเท่านั้น"):
        inbox_ai.clean_work_edits(pv, {"9": {"added": [{"id": "w1", "name": "อาธง", "days": 3}]}})
    assert inbox_ai.clean_work_edits(pv, {"9": {"added": [{"id": "w1", "code": "47", "days": 3}]}})["9"]["added"][0]["code"] == "047"
    # a trip sheet may still be added by name (matched by name on the pay page)
    assert inbox_ai.clean_work_edits(pv, {"8": {"added": [{"id": "w1", "name": "อาธง"}]}})["8"]["added"][0]["name"] == "อาธง"


def test_only_kaeng_khois_own_files_give_trip_sheets_and_names_merge_across_files():
    """Review 1: a newer สระบุรี month-end file's name-only sheet replaced แก่งคอย's own (page 14 เต่าโกอู -> SB-KK055 lost); a bare number
    on a สระบุรี file could be name-matched to a แก่งคอย person."""
    srb = {**kk_file(trip_page(3, "", "สมชาย", "30", "900"), name="เอกสาร 341.pdf"), "id": "f341", "branches": ["สระบุรี"], "uploaded_at": "2026-11-30T08:00:00"}
    got = pw.trip_records([srb, kk_file(P14)])
    assert got["by_code"] == {} and [(r["name"], r["page"]) for r in got["loose"]] == [("เต่าโกอู", 14)]
    assert pw.trip_records([{**kk_file(P15), "branches": []}]) == {"by_code": {}, "loose": []}           # no branch yet: not used
    # two แก่งคอย files: every name, the first file's (booked, newest) per name
    newer = {**kk_file(trip_page(5, "", "เต่าโกอู", "", "500"), trip_page(6, "", "อาธง", "", "300")), "id": "f2", "uploaded_at": "2026-11-30T08:00:00"}
    got = pw.trip_records([kk_file(P14), newer])
    assert sorted((r["name"], r["trip"]) for r in got["loose"]) == [("อาธง", 300), ("เต่าโกอู", 500)]


@pytest.mark.parametrize("text, tick", [("มีช่องเบี้ยขยัน ได้ / ไม่ได้ ไม่ได้ติ๊ก", ""), ("เบี้ยขยัน: ได้ ☐ ไม่ได้ ☑", ""),
                                        ("ไม่ได้รับเบี้ยขยัน", "no"), ("ได้รับเบี้ยขยัน", "yes"), ("เบี้ยขยัน ได้ · ไม่ได้เบี้ยขยัน", ""),
                                        ("ใบลงเวลาพนักงานขับรถ — สุบรรณ (002) ค่าเที่ยว 11,150 บาท 26 วัน ไม่ได้เบี้ยขยัน", "no"),
                                        ("ค่าเที่ยวรวม 7,458 บาท ทำงาน 31 วัน ได้เบี้ยขยัน", "yes"), ("ค่าเที่ยว 11,400 บาท 27 วัน เบี้ยขยันได้", "yes")])
def test_the_bonus_box_named_is_not_a_tick(text, tick):
    assert pw.bonus_tick(text) == tick


def test_an_old_read_is_a_trip_sheet_by_its_title_and_only_a_drivers():
    letter = {"n": 3, "page_kind": "memo", "title": "หนังสือเตือน", "person": "ไม (016)", "written_total": 1000,
              "summary": "ไม่ส่งใบลงเวลา ตามกำหนด (016) หัก 1,000 บาท"}
    assert not pw.is_trip_sheet(letter) and not pw.is_work_page(letter)
    assert not pw.is_trip_sheet({**letter, "title": "ใบลงเวลา พนักงานผลิต"})               # a factory attendance sheet
    assert pw.is_trip_sheet({**letter, "title": "ใบลงเวลา พขร."}) and pw.is_trip_sheet(P15)
    assert pw.trip_records([kk_file(letter)])["by_code"] == {}


def test_the_check_page_compares_the_row_as_fixed_and_says_when_a_row_is_nobodys():
    """Review 2: page 22 read as 028 and fixed to 029 still showed "= SB-KK028" and KK028's mismatch. The codes and comparisons are of
    the rows as saved; an added row gets its code and comparison; a row with no code says the pay page does not use it."""
    s = kk_page([("SB-KK028", "อาแท๊บ", "24", "", "4600", "", False), ("SB-KK029", "เมี่ยววิน", "27", "", "7600", "", False),
                 ("", "ไม่มีรหัส", "3", "", "", "", False)])
    p20 = old_sheet(20, "อาแท๊บ (028)", "ใบลงเวลาพนักงานขับรถ — อาแท๊บ (028) ค่าเที่ยว 7,600 บาท, ทำงาน 27 วัน", 7600)
    p22 = old_sheet(22, "นายเมี่ยววิน (028)", "ใบลงเวลาพนักงานขับรถ — นายเมี่ยววิน (028) ค่าเที่ยว 7,600 บาท, ทำงาน 27 วัน", 7600)
    pv = {"half": "end", "ai_pages": [s, p20, p22],
          "line_edits": {"work": {"22": {"edits": {"0": {"code": "029"}}, "added": []},
                                  "7": {"edits": {}, "added": [{"id": "w1", "code": "016", "name": "", "days": 31.0, "ot": "", "trip": 7458.0, "note": "", "bonus": ""}]}}}}
    v = pw.work_pages_view(pv, ["แก่งคอย"])
    assert v["22"]["codes"] == ["SB-KK029"] and v["22"]["compare"]["0"] == "บันทึกการทำงาน หน้า 7: 27 วัน · ค่าเที่ยว 7,600"
    assert v["22"]["differ"]["0"] is False and v["20"]["differ"]["0"] is True
    assert v["7"]["added"] == {"w1": "SB-KK016"} and "+w1" not in v["7"]["compare"]               # no sheet of SB-KK016 in this file
    assert v["7"]["compare"]["2"] == pw.WORK_NOBODY and v["7"]["differ"]["2"] is True
    assert v["7"]["compare"]["1"] == "ใบลงเวลา หน้า 22: 27 วัน · ค่าเที่ยว 7,600"
    # a name-only trip sheet: matched by name later, said plainly
    assert pw.work_pages_view({"half": "end", "ai_pages": [P14]}, ["แก่งคอย"])["14"]["compare"]["0"] == pw.WORK_BY_NAME
    # a mid-month copy: nothing (the pay page reads only the end-of-month one); another branch's sheet: shown, not used
    assert pw.work_pages_view({**pv, "half": "mid"}, ["แก่งคอย"]) == {}
    other = pw.work_pages_view(pv, ["สระบุรี"])
    assert other["20"]["unused"] == pw.WORK_NOT_USED and other["20"]["compare"] == {} and other["7"]["unused"] == ""


def test_who_may_not_see_pay_cannot_wipe_saved_fixes_by_reading_a_page_again(db, engine, ai_on):
    """Review 2: a re-read drops the page's work-row (and per-person table) fixes; someone without the employees menu was refused the
    change on save but could wipe it by pressing อ่านหน้านี้ใหม่."""
    work_row(db, edits={"edits": {}, "added": [], "work": FIXW})
    with pytest.raises(inbox.Forbidden, match="อ่านหน้านี้ใหม่จะลบการแก้นั้น"):
        inbox.reread_pages(FID, [8], see_pay=False)
    with pytest.raises(inbox.Forbidden, match="ยอดเบิก"):
        inbox._keep_fixed_pages({"line_edits": {"rows": {"5": {"edits": {"0": {"amount": 1}}}}}}, [5])
    inbox._keep_fixed_pages({"line_edits": {"work": FIXW}}, [7])                     # a page with no saved fix: allowed
    inbox._keep_fixed_pages({"line_edits": {"work": FIXW}}, ["x"])                   # the reader refuses a bad page number itself


def test_a_saved_fix_reaches_the_pay_page_at_once(db, engine):
    work_row(db)
    pw._answers["x"] = "old"
    inbox.save_edits(FID, {"edits": {}, "added": [], "work": {"8": {"edits": {"0": {"days": "24"}}}}}, version=inbox.get(FID)["edits_version"])
    assert "x" not in pw._answers


def test_the_check_page_hides_the_re_read_and_shows_the_fixed_code(node_work, tmp_path):
    test = """(() => {
      const made = [];
      globalThis.el = (tag, attrs, ...kids) => { const n = { tag, attrs: attrs || {}, kids: kids.flat().filter((k) => k != null && k !== false),
        classList: { toggle() {} }, addEventListener() {}, set textContent(t) { this._t = t; }, get textContent() { return this._t; } };
        made.push(n); return n; };
      globalThis.document = { querySelector: () => null };
      globalThis.ickRepaint = () => {};
      const words = (n) => typeof n === "string" ? n : [n.attrs.text || "", n._t || "", ...(n.kids || []).map(words)].join(" ");
      ick.f = { ...DATA, can_edit_rows: false }; ick.saved = ickCopy(DATA.preview.line_edits); ick.draft = ickCopy(ick.saved); ick.editable = true;
      const ro = words(ickWorkEl({ n: 8, image: true }));
      ick.f = DATA;
      const rw = words(ickWorkEl({ n: 8, image: true }));
      // a trip sheet whose one row is deleted: + เพิ่มคน is there; an added row carries the server's code and comparison
      ick.draft = ickCopy(ick.saved);
      ickWorkToggle(7, ickWorkView(7, ickWorkOf(DATA, 7), ick.draft)[0]);
      const gone = words(ickWorkEl({ n: 7, image: true }));
      const wp = { kind: "table", rows: [], codes: [], added: { w1: "SB-KK016" }, compare: { "+w1": "ใบลงเวลา หน้า 12: 31 วัน" }, differ: { "+w1": true } };
      const sv = { ...ickEmpty(), work: { "7": { edits: {}, added: [{ id: "w1", code: "016" }] } } };
      const added = ickWorkView(7, wp, ickCopy(sv), sv).map((v) => [v.key, v.code, v.compare, v.differ]);
      return { ro, rw, gone, added, can: [ickCanReread(8), ickCanReread(2)] };
    })()"""
    got = run(test, node_work, tmp_path)
    assert "อ่านหน้านี้ใหม่ (เอาตารางใบลงเวลา)" not in got["ro"] and "อ่านหน้านี้ใหม่ (เอาตารางใบลงเวลา)" in got["rw"]
    assert "+ เพิ่มคน" in got["gone"]
    assert got["added"] == [["+w1", "SB-KK016", "ใบลงเวลา หน้า 12: 31 วัน", True]] and got["can"] == [True, True]


def test_a_kk_truck_helper_is_paid_from_his_trip_sheet_like_a_driver():
    """Owner, 29 Nov 2026: "those are all เด็กรถ that's why the sheets are the same" -- a DAY เด็กรถ's own trip sheet is paid."""
    from app import payroll as pw
    table = {"code": "SB-KK028", "days": 24.0, "ot": None, "trip": 4600.0, "note": "", "unsure": False, "blank": False, "page": 8, "short": "เอกสาร 340"}
    sheet = {"code": "SB-KK028", "days": 27.0, "ot": None, "trip": 7600.0, "note": "", "unsure": False, "blank": False, "page": 20, "short": "เอกสาร 340"}
    got = pw.kk_row(table, sheet, need_sheet=False, driver=True)
    assert (got["days"], got["trip"]) == (27.0, 7600.0) and got["cross"]
    assert pw.HELPER == "เด็กรถ"


def test_the_reader_is_told_a_7_written_like_the_thai_sign_is_a_7_and_a_4_or_7_is_unsure():
    # owner, 30 Nov 2026: Kaeng Khoi's summary page -- this writer's 7 looks like "ฯ"; 78 / 75 / 72 / 77 were read 48 / 45 / 42 / 44 and
    # not marked unsure (7 people underpaid 6,360)
    p = inbox_ai.PROMPT
    assert 'A handwritten 7 may look like "ฯ": read it as 7' in p
    assert "unsure = true whenever a days, OT or trip figure has" in p and "a digit that could be either 4 or 7" in p
    # the same hand writes the advance amounts on that page (review, 30 Nov 2026)
    assert '(700, not 400)' in p and 'either 4 or 7 (a 7 may look like "ฯ")' in p


def test_the_checklist_ticks_the_branchs_scans_and_trip_sheets_once_they_are_in():
    """Owner, 29 Dec 2026: "no tick for kk when i already did it ตารางเที่ยว also done"."""
    def scans(days):
        return [{"employee_id": "SB-KK016", "punched_at": f"{(START + timedelta(days=i)).isoformat()}T08:00:00"} for i in range(days)]
    both = [trip_page(12, "016", "ไม", "31", "4458", bonus="yes"), trip_page(19, "057", "อินสิทธิ์", "27", "11400", bonus="yes")]
    out = pw.build({**kk_src(SUMMARY, *both), "punches": scans(31)}, MONTH, TODAY)
    s, t = file(out, "scan_kk"), file(out, "kk_trips")
    assert s["state"] == "ok" and s["summary"].endswith("ไม่ใช้คิดเงิน: วันทำงาน / OT แก่งคอย มาจากใบลงเวลา")
    lack = "SB-KK006" in t["summary"]                                                # a driver on the list with no sheet of his
    assert t["title"] == "ใบลงเวลา พขร. แก่งคอย (ค่าเที่ยว)" and t["summary"].startswith("2 ใบ (เอกสาร 340 หน้า 12, 19)") and t["state"] == ("warn" if lack else "ok")
    # a file that stops half way has no tick; no sheets: waiting, and where they come from
    half = pw.build({**kk_src(SUMMARY), "punches": scans(10)}, MONTH, TODAY)
    assert file(half, "scan_kk")["state"] == "info" and file(half, "kk_trips")["state"] == "info" and "กล่องรับไฟล์" in file(half, "kk_trips")["summary"]
    # which paper gave a figure is said by the cell itself
    m = one(out, "SB-KK016")["money"]["items"]
    assert m["trip"]["src"] == "ใบลงเวลา" and m["trip"]["how"] == "ตามใบลงเวลา" and one(out, "SB-KK006")["money"]["items"]["trip"]["src"] == "บันทึกการทำงาน"
