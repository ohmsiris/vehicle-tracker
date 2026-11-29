"""The pay forms per branch (owner, 29 Nov 2026: "dont forget to แยกสาขา but Kaeng khoi can you use one template for all" ... "one sheet
only required"): สระบุรี keeps HQ's two forms (drv, fac -- only สระบุรี's people), แก่งคอย is ONE form (kk) for everyone there, with its
own export, workbook (one คำนวณ sheet in the order of HQ's own แก่งคอย sheet), สรุป, วิธีคิด and slips. kk needs schema_v103.sql. And the
owner's two answers of the same day: HQ's copy says "ไม่คืน" without the reason, and a month in which HQ paid his branch but not him
leaves his savings unchanged and final (SB-KK061 เค้ก). Literal rows and fake databases only -- never the live one."""
import io
import re
from datetime import date, datetime, timezone
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from openpyxl import load_workbook

from app import loans, payroll as pw, payroll_close as pc, payroll_export as pe, payroll_money as pm, supabase, users
from tests.test_payroll import MONTH, START, END, drove, emp, one, prev, rate, route_src, rule, src
from tests.test_payroll_close import AFTER, NOW, Db, db, hq_tail, ready_src  # noqa: F401  (db: the fake database fixture)
from tests.test_payroll_export import ACCOUNT, answer, items, part, person
from tests.test_payroll_owner_settings import tail
from tests.test_payroll_page import NODE, run

ROOT = Path(__file__).resolve().parent.parent
WITHHELD = {"savings_refund": "withheld", "savings_refund_month": MONTH, "savings_refund_note": "โกงน้ำแข็งบริษัท"}


def kk(code, name="คน แก่งคอย", **kw):
    return emp(code, name, branch="แก่งคอย", **kw)


# --------------------------------------------------------------------------------------------- the form keys
def test_three_forms_in_the_pages_order_with_their_branch():
    assert list(pm.FORMS) == ["drv", "fac", "kk"] and pm.FORMS["kk"] == "แก่งคอย"
    assert pm.FORM_BRANCH == {"drv": "สระบุรี", "fac": "สระบุรี", "kk": "แก่งคอย"} and pm.NEEDS_V103 == ("kk",)
    assert pm.form_of("KK-DRV", "SB-KK001", "พนักงานขับรถหน้าโรง", "แก่งคอย") == "kk"
    assert pm.form_of("DRV-A", "SB-PD001", "พนักงานขับรถสาย", "สระบุรี") == "drv" and pm.form_of("DAY", "SB-FR001", "ช่าง", "สระบุรี") == "fac"
    # the export endpoint's names
    assert (pe.FORMS["drivers"], pe.FORMS["workers"], pe.FORMS["kk"], pe.FORMS["แก่งคอย"]) == ("drv", "fac", "kk", "kk")


def test_schema_v103_extends_the_check_and_is_safe_to_run_again():
    sql = (ROOT / "schema_v103.sql").read_text(encoding="utf-8")
    assert "create table if not exists pay_forms" in sql and "alter table pay_forms enable row level security" in sql
    assert "revoke all on public.pay_forms from anon, authenticated" in sql and "on conflict (form) do update" in sql
    assert "drop constraint if exists pay_closing_lines_form_check" in sql
    assert "check (form in ('drv', 'fac', 'kk'))" in sql
    v99 = (ROOT / "schema_v99.sql").read_text(encoding="utf-8")
    assert "form         text not null check (form in ('drv', 'fac'))" in v99                       # the name PostgreSQL gives it
    assert not re.search(r"\b(drop table|delete from|truncate)\b", sql, re.I)


def kk_people():
    """แก่งคอย, 11/2026: a driver on ค่าเที่ยว + เบี้ยขยัน, a driver on % of sales, production on OT, the clerk with a loan, a leaver whose
    savings are not paid back (ไม่คืน, with the owner's reason) -- given out of order."""
    k5 = person("k5", "SB-KK081", "KK-PROD", "kk", items(refund=pm.refund_item({"refund": pw.cell("ok", 0, "0")}, pw.refund_decision(WITHHELD, MONTH),
                                                                                {"value": 4000.0})), {"days": None}, bf=4000.0, status="left_before",
                name="ออก แล้ว")
    k5["branch"], k5["refund_by"] = "แก่งคอย", pw.refund_decision(WITHHELD, MONTH)
    k5["status"]["detail"] = "ไม่คืน — โกงน้ำแข็งบริษัท"
    out = [
        person("k3", "SB-KK013", "KK-PROD", "kk", items(wage=9750, ot=1920, savings=500, advance=2000),
               {"days": 30.0, "rate": 325.0, "ot": 48.0, "ot_rate": 40.0}, name="อาซู", position="ผลิต", paid_by="cash",
               parts=[part(30, 325, None, None)]),
        person("k1", "SB-KK001", "KK-DRV", "kk", items(wage=12760, trip=9500, bonus=1000, advance=3000, sso=475),
               {"days": 29.0, "rate": 440.0, "trip": 9500.0}, name="สายัณห์", position="พนักงานขับรถหน้าโรง", parts=[part(29, 440, None, None)]),
        k5,
        person("k4", "SB-KK060", "KK-PROD", "kk", {**items(wage=13500, advance=1000), "loan": pm.item("ok", pm.dec(1000), how="1,000")},
               {"days": 30.0, "rate": 450.0}, name="เสมียน", position="เสมียน", owe={"bf": 5000.0, "cf": 4000.0, "state": "ok", "why": ""},
               parts=[part(30, 450, None, None)]),
        # SB-KK004 (HQ 10/2026): 2% of 157,130 = 3,143
        person("k2", "SB-KK004", "KK-DRV", "kk", items(wage=12000, commission=3143, advance=3000),
               {"days": 30.0, "rate": 400.0, "sales": 157130.0, "pct": 2.0}, name="สายสอง", position="พนักงานขับรถสาย", parts=[part(30, 400, None, None)]),
    ]
    for p in out:
        p["branch"] = "แก่งคอย"
    return out


def heads(ws):
    return [c.value for c in ws[3]]


# --------------------------------------------------------------------------------------------- แก่งคอย's one workbook
def test_kaeng_khoi_is_one_workbook_with_one_sheet_in_hqs_kk_order():
    wb, s = pe.build(answer(kk_people()), "kk")
    # one calculation sheet for everyone there; then HQ's papers: the cash list (SB-KK013 is paid in cash), the sign sheet
    assert wb.sheetnames == ["สรุป", "วิธีคิด", "คำนวณ", "สลิป", "รับสด แก่งคอย", "เซ็นรับสลิป"]
    K = wb["คำนวณ"]
    h = heads(K)
    seen = [x for x in h if x and "(สลิป)" not in x]
    # HQ's remarks (หมายเหตุ) right after the name (owner, 29 Nov 2026)
    assert seen == ["ลำดับ", "รหัส", "ชื่อ", "หมายเหตุ", "ตำแหน่ง", "กลุ่ม", "จ่ายโดย", "วันทำงาน", "อัตรา/วัน", "ค่าแรง", "OT ชม.", "บาท/ชม. OT",
                    "OT", "ยอดขาย", "% ค่าคอม", "ค่าคอม", "ค่าเที่ยว", "เบี้ยขยัน", "คืนสะสม", "รวมรับ", "รวมหัก", "รับสุทธิ",
                    "สะสม", "เบิกล่วงหน้า", "คืนเงินกู้", "ส่วนกลาง", "passport / ทำบัตร", "ความผิด", "อุปกรณ์ / อื่นๆ", "ปกส.",
                    "ค้างยกมา", "จ่ายค้าง", "ค้างยกไป", "สะสมยกมา", "สะสมยกไป"]
    hidden = [x for x in h if x and "(สลิป)" in x]
    assert hidden and all(K.column_dimensions[K.cell(3, h.index(x) + 1).column_letter].hidden for x in hidden)
    # people by code, as HQ's แก่งคอย sheet lists them; the leaver (savings only) last
    assert [p["code"] for p in s.people] == ["SB-KK001", "SB-KK004", "SB-KK013", "SB-KK060", "SB-KK081"]
    assert [K.cell(r, 2).value for r in range(4, 9)] == ["SB-KK001", "SB-KK004", "SB-KK013", "SB-KK060", "SB-KK081"]
    assert K["A1"].value.startswith("ตารางคำนวณเงินเดือน แก่งคอย · งวด 26/10/2569 – 25/11/2569") and K["A1"].font.name == "Sarabun"
    assert wb["สรุป"]["A1"].value.startswith("สรุปเงินเดือน แก่งคอย") and wb["วิธีคิด"]["A1"].value.startswith("วิธีคิดเงินเดือน แก่งคอย")


def test_the_kk_formulas_show_the_pages_own_figures_and_blank_where_not_his():
    wb, s = pe.build(answer(kk_people()), "kk")
    # no formula had to be replaced by the page's number, but the ไม่คืน leaver's สะสมยกไป (0, not ยกมา − คืน: the money stays) -- said "ไม่คืน"
    assert s.fixed == [("SB-KK081", "สะสมยกไป")]
    gone = wb["คำนวณ"][f"{s.col('save_cf').letter}{s.rows['k5']}"]
    assert gone.value == 0 and gone.comment.text == "ตัวเลขตามหน้าคิดเงิน: ไม่คืน"
    K = wb["คำนวณ"]
    col = lambda key: s.col(key).letter                                     # noqa: E731
    r = {p["code"]: s.rows[p["id"]] for p in s.people}
    v = {p["code"]: s.values[p["id"]] for p in s.people}
    # รวมรับ, รวมหัก and รับสุทธิ stand before the deductions (HQ's รวมรับ / รวมจ่าย / คงเหลือ): the formulas still show the right figures
    assert K[f"{col('deductions')}{r['SB-KK013']}"].value == f"=SUM({col('savings')}{r['SB-KK013']}:{col('sso')}{r['SB-KK013']})"
    assert col("deductions") < col("savings") or len(col("deductions")) < len(col("savings"))
    for code, money in (("SB-KK001", (23260, 3475, 19785)), ("SB-KK004", (15143, 3000, 12143)), ("SB-KK013", (11670, 2500, 9170)),
                        ("SB-KK060", (13500, 2000, 11500)), ("SB-KK081", (0, 0, 0))):
        assert (v[code]["income"], v[code]["deductions"], v[code]["net"]) == money, code
    assert K[f"{col('ot')}{r['SB-KK013']}"].value == f"={col('ot_hours')}{r['SB-KK013']}*{col('ot_rate')}{r['SB-KK013']}" and v["SB-KK013"]["ot"] == 1920
    assert K[f"{col('commission')}{r['SB-KK004']}"].value.startswith("=ROUND(") and v["SB-KK004"]["commission"] == 3143
    assert K[f"{col('pct')}{r['SB-KK004']}"].value == 0.02
    # a figure that is not his: "-" (0 under the money format), never a grey "ยังไม่ครบ"
    for code, key in (("SB-KK001", "ot"), ("SB-KK013", "commission"), ("SB-KK060", "trip")):
        c = K[f"{col(key)}{r[code]}"]
        assert v[code][key] in (0, 0.0, None) and c.comment is None and c.fill.fgColor.rgb != pe.GREY.fgColor.rgb, (code, key)
    assert K[f"{col('ot_hours')}{r['SB-KK001']}"].value is None
    # the loan: คืนเงินกู้ 1,000, จ่ายค้าง = คืนเงินกู้ + passport, ค้างยกไป 4,000
    assert (v["SB-KK060"]["borrow"], v["SB-KK060"]["slip_loan"], v["SB-KK060"]["owe_cf"]) == (1000, 1000, 4000)
    # the slip's sums: OT./เงิน = OT + ค่าคอม + ค่าเที่ยว (where HQ's own sheet put the trip money), อื่นๆ = เบี้ยขยัน + คืนสะสม
    assert (v["SB-KK001"]["slip_pct"], v["SB-KK001"]["slip_other"]) == (9500, 1000) and v["SB-KK013"]["slip_pct"] == 1920
    # the totals row and HQ's แก่งคอย pay-back lines under the payment summary
    total = 4 + len(s.people)
    assert K.cell(total, 1).value == "รวม 5 คน" and K[f"{col('net')}{total}"].value == f"=SUM({col('net')}4:{col('net')}{total - 1})"
    text = [str(K.cell(x, 1).value or "") for x in range(total, K.max_row + 1)]
    assert "ค่าใช้จ่าย 11–25/11/2569" in text and "ค่าน้ำมัน จ่ายสด 11–25/11/2569" in text and "โอนธนาคาร" in text and "รับเงินสด" in text


def test_only_the_columns_someone_at_kaeng_khoi_needs():
    # nobody with OT or sales this month: no OT ชม. / ยอดขาย columns; ค่าเที่ยว only when someone has it
    two = [p for p in kk_people() if p["code"] in ("SB-KK060", "SB-KK081")]
    h = heads(pe.build(answer(two), "kk")[0]["คำนวณ"])
    assert not {"OT ชม.", "OT", "ยอดขาย", "% ค่าคอม", "ค่าคอม", "ค่าเที่ยว", "เบี้ยขยัน"} & set(h)
    assert {"วันทำงาน", "ค่าแรง", "คืนสะสม", "รวมรับ", "สะสมยกไป"} <= set(h)
    assert pe.build(answer([]), "kk")[0].sheetnames == ["สรุป", "วิธีคิด", "คำนวณ", "สลิป", "รับสด แก่งคอย"]          # an empty form still opens


def test_the_kk_slips_are_hqs_three_to_a_page_with_the_ot_hours():
    wb, s = pe.build(answer(kk_people()), "kk", accounts={"k1": ACCOUNT})
    X = wb["สลิป"]
    who = pe.slip_people(s)
    assert [p["code"] for p in who] == ["SB-KK001", "SB-KK004", "SB-KK013", "SB-KK060"]          # the ไม่คืน line of 0: no slip
    assert [b.id for b in X.row_breaks.brk] == [48] and X.print_area == "'สลิป'!$A$1:$J$64"
    assert all(X.row_dimensions[r].height == pe.SLIP_ROW_PT for r in range(1, 4 * 16 + 1))
    assert X["B1"].value == "บริษัท สระบุรีวารีเทพ จำกัด" and X["B1"].font.name == "AngsanaUPC" and X["B1"].font.b
    assert X["H4"].value == ACCOUNT and X["B4"].value == "พนักงานขับรถหน้าโรง"                  # แผนก: his own position
    ot_row = 3 + 3 + 5                                                                            # the first slip's OT line
    assert X.cell(ot_row, 1).value == "OT" and X.cell(ot_row + 32, 2).value == f"='คำนวณ'!{s.col('ot_hours').letter}{s.rows['k3']}"
    assert X.cell(ot_row, 2).value == "-"                                                         # a driver with no OT: "-", not 0
    found = [(ws.title, c.coordinate) for ws in wb for row in ws.iter_rows() for c in row if c.value == ACCOUNT]
    assert found == [("สลิป", "H4")]


def test_hqs_copy_says_withheld_without_the_owners_reason():
    people = kk_people()
    wb, s = pe.build(answer(people), "kk")
    texts = [str(c.value) for ws in wb for row in ws.iter_rows() for c in row if c.value is not None]
    texts += [c.comment.text for ws in wb for row in ws.iter_rows() for c in row if c.comment]
    assert not any("โกง" in t for t in texts)
    assert any(t.endswith(": ไม่คืน") for t in texts)                                  # สรุป: ไม่ออกสลิป ... SB-KK081 ออก แล้ว: ไม่คืน
    # the page's own answer keeps it (the pay page and the rule form show the owner his reason)
    k5 = next(p for p in people if p["code"] == "SB-KK081")
    assert k5["money"]["items"]["refund"]["how"] == "ไม่คืน — โกงน้ำแข็งบริษัท" and k5["status"]["detail"] == "ไม่คืน — โกงน้ำแข็งบริษัท"
    hq = pe.for_hq(k5)
    assert hq["money"]["items"]["refund"]["how"] == "ไม่คืน" and hq["money"]["save_cf"]["note"] == "ไม่คืน" and hq["status"]["detail"] == "ไม่คืน"
    assert "โกง" not in repr(hq) and pe.for_hq(people[0]) is people[0]                 # nobody else is copied
    # the same on สระบุรี's forms
    f = person("g1", "SB-FR081", "DAY", "fac", k5["money"]["items"], {"days": None}, bf=4000.0, status="left_before")
    f["refund_by"] = k5["refund_by"]
    wb2, _ = pe.build(answer([f]), "fac")
    assert not any("โกง" in str(c.value) or (c.comment and "โกง" in c.comment.text) for ws in wb2 for row in ws.iter_rows() for c in row)


def test_the_file_names_follow_the_three_forms():
    issued = {"at": "2026-11-30T03:05:00+00:00", "by": "เจ้าของ"}
    assert pe.filename(answer([]), "kk", issued) == "เงินเดือน แก่งคอย 11-2569 · สรุป · วิธีคิด · คำนวณ · สลิป · รับสด.xlsx"
    assert pe.filename(answer([]), "kk") == "เงินเดือน แก่งคอย 11-2569 · สรุป · วิธีคิด · คำนวณ · สลิป · รับสด (ร่าง).xlsx"
    assert pe.filename(answer([]), "kk", {"hq": True}) == "เงินเดือน แก่งคอย 11-2569 · สรุป · วิธีคิด · คำนวณ · สลิป · รับสด (ตามใบ HQ).xlsx"
    assert pe.filename(answer([]), "drivers", issued) == "เงินเดือน พนักงานขับรถ สระบุรี 11-2569 · สรุป · วิธีคิด · คำนวณ · สลิป.xlsx"
    assert pe.filename(answer([]), "workers", issued) == "เงินเดือน ช่าง+ออฟฟิศ+ฝ่ายผลิต สระบุรี 11-2569 · สรุป · วิธีคิด · คำนวณ · สลิป · รับสด.xlsx"
    assert pe.filename(answer(kk_people()), "kk", issued) == "เงินเดือน แก่งคอย 11-2569 · สรุป · วิธีคิด · คำนวณ · สลิป · รับสด · เซ็นรับสลิป.xlsx"
    with pytest.raises(pw.PayrollError, match=r"drivers, workers หรือ kk"):
        pe.build(answer([]), "everyone")


def test_a_kaeng_khoi_person_is_never_on_saraburis_forms():
    people = kk_people() + [person("d1", "SB-PD001", "DRV-D", "drv", items(wage=9936), {"days": 27.0, "rate": 368.0}, parts=[part(27, 368, None, None)])]
    for p in people[-1:]:
        p["branch"] = "สระบุรี"
    assert [p["code"] for p in pe.people_of(answer(people), "drv")] == ["SB-PD001"]
    assert pe.people_of(answer(people), "fac") == [] and len(pe.people_of(answer(people), "kk")) == 5


# --------------------------------------------------------------------------------------------- the page's answer per branch
def branch_src():
    """สระบุรี: D1 a route driver, W1 production; แก่งคอย: K1 a driver, K2 production."""
    s = route_src(drove("D1", START, END))
    s["employees"] += [emp("W1"), kk("K1", position="พนักงานขับรถหน้าโรง"), kk("K2")]
    s["rules"] += [rule("W1"), rule("K1", "KK-DRV"), rule("K2", "KK-PROD", ot_rate=40)]
    s["rates"] += [rate("W1"), rate("K1", 440), rate("K2", 325)]
    return s


def test_each_branch_has_its_forms_with_their_own_people_totals_and_status():
    out = pw.build(branch_src(), MONTH, AFTER)
    assert {p["code"]: p["money"]["form"] for p in out["people"]} == {"D1": "drv", "W1": "fac", "K1": "kk", "K2": "kk"}
    f, ex = out["forms"], out["export"]
    assert list(f) == list(ex) == ["drv", "fac", "kk"]
    assert {k: v["totals"]["people"] for k, v in f.items()} == {"drv": 1, "fac": 1, "kk": 2}
    assert {k: v["branch"] for k, v in f.items()} == {"drv": "สระบุรี", "fac": "สระบุรี", "kk": "แก่งคอย"}
    assert set(f["kk"]["totals"]["pay"]) == {"bank", "cash", "none"}
    # the kk table's inputs: what anyone at แก่งคอย needs
    assert set(f["kk"]["inputs"]) <= set(pm.FORM_INPUTS["kk"]) and f["kk"]["inputs"][0] == "days"
    # readiness per form: K1 / K2 are only in kk's list; each fingerprint is its own people's
    assert {u.get("id") for u in ex["kk"]["undone"] if u["kind"] == "person"} <= {"K1", "K2"}
    assert not any(u.get("id") in ("K1", "K2") for x in ("drv", "fac") for u in ex[x]["undone"])
    assert ex["kk"]["label"] == "แก่งคอย" and ex["kk"]["people"] == 2 and len({ex[x]["fingerprint"] for x in ex}) == 3
    assert ex["kk"]["button"].startswith("ยังส่งออกไม่ได้") or ex["kk"]["button"] == "ดาวน์โหลด Excel แก่งคอย"


def test_without_schema_v103_only_kaeng_khoi_waits():
    s = branch_src()
    s["pay_forms"] = pw.ABSENT
    ex = pw.build(s, MONTH, AFTER)["export"]
    kkx = ex["kk"]
    assert kkx["need"] == "schema_v103.sql" and kkx["undone"][0] == {"kind": "schema", "why": pw.NEED_KK_WORDS} and not kkx["ok"]
    assert pw.NEED_KK_WORDS.startswith("ต้องรัน schema_v103.sql ก่อน")
    assert all(u["kind"] != "schema" for x in ("drv", "fac") for u in ex[x]["undone"]) and "need" not in ex["drv"]
    s["pay_forms"] = [{"form": "drv"}, {"form": "fac"}, {"form": "kk"}]
    assert all(u["kind"] != "schema" for u in pw.build(s, MONTH, AFTER)["export"]["kk"]["undone"])
    assert pw.has_forms(None, "kk") and pw.has_forms(pw.ABSENT, "drv") and not pw.has_forms(pw.ABSENT, "kk") and not pw.has_forms([{"form": "drv"}], "kk")


def test_hqs_months_are_per_form_kaeng_khoi_too():
    s = branch_src()
    s["pay_prev"] = [prev("D1"), prev("K2")]
    out = pw.build(s, MONTH, AFTER)
    assert pw.hq_months(s, out["people"]) == {"drv": {"2026-10"}, "fac": set(), "kk": {"2026-10"}}
    # HQ's แก่งคอย sheet of 10/2026 is in: the month before needs no export of kk; the workers' form (no HQ row) still does
    assert not any(u["kind"] == "prev" for u in out["export"]["kk"]["undone"])
    assert any(u["kind"] == "prev" for u in out["export"]["fac"]["undone"])
    # 10/2026 itself is HQ's month for kk: a copy, nothing recorded
    s["pay_prev"] += [prev("K2", month="2026-10")]
    old = pw.build(s, "2026-10", AFTER)["export"]["kk"]
    assert old["hq"] and old["ok"] and old["button"] == "ดาวน์โหลด Excel แก่งคอย"


# --------------------------------------------------------------------------------------------- next month's สะสมยกมา, whichever key
def carry_src(exports, lines):
    s = branch_src()
    s["pay_tail"] = [tail(c, 1000.0, month="2026-10") for c in ("D1", "W1", "K1", "K2")]
    s["closings"] = [{"month": MONTH, "status": "closed", "closed_at": NOW.isoformat(), "closed_by": "เจ้าของ", "fingerprint": "x",
                      "exports": {f: {"at": NOW.isoformat(), "by": "เจ้าของ", "fingerprint": "x"} for f in exports}}]
    s["closing_lines"] = [{"month": MONTH, "employee_id": pid, "code": pid, "form": f, "held": held, "savings": 100, "refund": 0, "save_bf": 1000,
                           "save_cf": cf} for pid, f, held, cf in lines]
    return s


def bf(out, code):
    m = one(out, code)["money"]["save_bf"]
    return m["value"], m["from"]


def test_next_month_reads_each_persons_line_whichever_form_key_it_is_under():
    # today's case: drivers exported at 16:00 before แก่งคอย counted -- its KK drivers recorded under drv, held (information only)
    s = carry_src(["drv"], [("D1", "drv", False, 1500), ("K1", "drv", True, 9999)])
    out = pw.build(s, "2026-12", date(2026, 12, 29))
    assert bf(out, "D1") == (1500, "closed")                     # the สระบุรี driver: his exported line
    assert bf(out, "K1") == (1000, "hq")                         # the held line is never a balance: HQ's, as before
    # แก่งคอย exported under kk: its lines are read; a line under kk of a month whose kk export is not recorded is not
    s = carry_src(["drv", "kk"], [("D1", "drv", False, 1500), ("K1", "kk", False, 1200), ("K2", "kk", False, 1300)])
    out = pw.build(s, "2026-12", date(2026, 12, 29))
    assert (bf(out, "K1"), bf(out, "K2")) == ((1200, "closed"), (1300, "closed"))
    assert not any(u["kind"] == "prev" for u in out["export"]["kk"]["undone"])          # 11/2026's kk is exported
    s = carry_src(["drv"], [("K1", "kk", False, 1200)])
    out = pw.build(s, "2026-12", date(2026, 12, 29))
    assert bf(out, "K1")[1] == "hq" and any(u["kind"] == "prev" for u in out["export"]["kk"]["undone"])
    # a counted line recorded under drv of someone now on kk (moved between the exports): his line, whatever its key
    s = carry_src(["drv"], [("K1", "drv", False, 1111)])
    assert bf(pw.build(s, "2026-12", date(2026, 12, 29)), "K1") == (1111, "closed")


# --------------------------------------------------------------------------------------------- the record of kk
def kk_out(people):
    st = {"form": "kk", "label": "แก่งคอย", "ok": True, "hq": False, "undone": [], "n": 0, "fingerprint": pm.fingerprint(people),
          "people": len(people), "button": "ดาวน์โหลด Excel แก่งคอย"}
    return {"export": {"kk": st}, "people": people, "forms": pm.forms(people)}


def test_recording_kk_moves_the_held_drv_lines_and_keeps_the_drivers_record(db):
    db.heads[MONTH] = {"month": MONTH, "status": "closed", "closed_at": NOW.isoformat(), "closed_by": "เจ้าของ", "fingerprint": "a4d0",
                       "totals": {"drv": {"people": 1}}, "open_items": {"drv": []}, "history": [],
                       "answer": {"exports": {"drv": {"at": NOW.isoformat(), "by": "เจ้าของ", "fingerprint": "a4d0", "people": 1}}}}
    db.lines = [{"month": MONTH, "employee_id": "d1", "code": "SB-PD001", "form": "drv", "held": False, "save_cf": 1500},
                {"month": MONTH, "employee_id": "k1", "code": "SB-KK001", "form": "drv", "held": True, "save_cf": None}]
    people = [p for p in kk_people() if p["code"] != "SB-KK081"]
    entry = pc.record(MONTH, "kk", kk_out(people), "เจ้าของ", NOW)
    assert entry["people"] == 4 and entry["fingerprint"] == pm.fingerprint(people)
    by = {(r["employee_id"]): r for r in db.lines}
    assert by["k1"]["form"] == "kk" and by["k1"]["held"] is False and by["k1"]["branch"] == "แก่งคอย"      # one line a person: moved to kk
    assert by["d1"]["form"] == "drv" and by["d1"]["save_cf"] == 1500                                      # the drivers' record untouched
    ex = db.heads[MONTH]["answer"]["exports"]
    assert set(ex) == {"drv", "kk"} and ex["drv"]["fingerprint"] == "a4d0" and set(db.heads[MONTH]["totals"]) == {"drv", "kk"}
    assert ("delete", "pay_closing_lines", {"month": f"eq.{MONTH}", "form": "eq.kk", "employee_id": "not.in.(k1,k2,k3,k4)"}) in db.writes


def test_without_schema_v103_the_kk_record_is_refused_and_nothing_is_written(db, monkeypatch):
    def refuse(table, rows, on_conflict=None, ignore_duplicates=False):
        if table == "pay_closing_lines" and any(r["form"] == "kk" for r in rows):
            raise supabase.SupabaseError('insert pay_closing_lines failed: HTTP 400 {"code":"23514","message":"new row for relation '
                                         '\\"pay_closing_lines\\" violates check constraint \\"pay_closing_lines_form_check\\""}')
        return Db.insert(db, table, rows, on_conflict, ignore_duplicates)
    monkeypatch.setattr(supabase, "insert", refuse)
    with pytest.raises(pw.PayrollError, match="ต้องรัน schema_v103.sql ก่อน"):
        pc.record(MONTH, "kk", kk_out(kk_people()[:2]), "เจ้าของ", NOW)
    assert db.heads == {} and db.lines == [] and db.writes == []
    # a refusal of a drv / fac line is not dressed up as the missing file
    def always(table, rows, on_conflict=None, ignore_duplicates=False):
        raise supabase.SupabaseError('insert failed: HTTP 400 {"code":"23514"}')
    monkeypatch.setattr(supabase, "insert", always)
    d1 = person("d1", "SB-PD001", "DRV-D", "drv", items(wage=9936), {"days": 27.0, "rate": 368.0})
    out = kk_out([d1])
    out["export"] = {"drv": {**out["export"]["kk"], "form": "drv"}}
    with pytest.raises(supabase.SupabaseError):
        pc.record(MONTH, "drv", out, "เจ้าของ", NOW)


def test_the_kk_download_is_recorded_under_kk_and_named_for_the_branch(monkeypatch):
    from app import main, mgr
    old = main.settings.app_token
    object.__setattr__(main.settings, "app_token", "secret")
    try:
        monkeypatch.setattr(main.supabase, "configured", lambda: True)
        monkeypatch.setattr(users, "session_user", lambda t: None)
        monkeypatch.setattr(mgr, "today_th", lambda: date(2026, 11, 29))
        monkeypatch.setattr(loans, "has_v23", lambda: False)
        people = kk_people()
        ready = kk_out(people)["export"]
        asked = []
        monkeypatch.setattr(pw, "load", lambda month, today, fresh=False: {**answer(people, ready), "forms": pm.forms(people)})
        monkeypatch.setattr(pe, "accounts", lambda: {"k1": ACCOUNT})
        monkeypatch.setattr(pc, "record", lambda month, form, out, by, now=None: asked.append((month, form)) or
                            {"at": "2026-11-29T10:00:00+00:00", "by": by, "fingerprint": ready["kk"]["fingerprint"], "people": 5})
        c = TestClient(main.app)
        r = c.post("/api/payroll/export", json={"month": MONTH, "form": "kk", "fingerprint": ready["kk"]["fingerprint"]}, headers={"X-App-Token": "secret"})
        assert r.status_code == 200 and asked == [(MONTH, "kk")]
        from urllib.parse import quote
        assert quote("เงินเดือน แก่งคอย 11-2569 · สรุป · วิธีคิด · คำนวณ · สลิป · รับสด · เซ็นรับสลิป.xlsx") in r.headers["content-disposition"]
        wb = load_workbook(io.BytesIO(r.content))
        assert wb.sheetnames == ["สรุป", "วิธีคิด", "คำนวณ", "สลิป", "รับสด แก่งคอย", "เซ็นรับสลิป"] and wb["สลิป"]["H4"].value == ACCOUNT
        assert not any(ACCOUNT in str(c.value) for t in ("รับสด แก่งคอย", "เซ็นรับสลิป") for row in wb[t].iter_rows() for c in row)
        assert "ส่งออก 29/11/2569 17:00 โดย เจ้าของ" in wb["คำนวณ"]["A1"].value
        # the figures changed since the page was read: refused, nothing recorded
        r = c.post("/api/payroll/export", json={"month": MONTH, "form": "kk", "fingerprint": "0" * 16}, headers={"X-App-Token": "secret"})
        assert r.status_code == 409 and asked == [(MONTH, "kk")] and r.json()["export"]["form"] == "kk"
    finally:
        object.__setattr__(main.settings, "app_token", old)


# --------------------------------------------------------------------------------------------- SB-KK061: not paid, the balance stays
def test_a_month_hq_paid_his_branch_but_not_him_leaves_the_savings_final():
    me = {"status": "active", "start_date": "2024-01-01"}
    hq = [{"month": "2026-09", "savings_balance": 6500.0}]
    # HQ's แก่งคอย sheets of 09 and 10/2026 are in; she is on 09 only (home for a month)
    got = pm.savings_bf("2026-11", [], hq, me, sheets={"2026-08", "2026-09", "2026-10"})
    assert (got["value"], got["state"], got["from"], got["month"]) == (6500.0, "ok", "hq", "2026-09")
    assert got["why"] == "ไม่ได้รับเงินเดือนงวด 10/2026 — ยอดเท่าเดิม ตามใบ HQ 09/2026" and got["unpaid"] == ["2026-10"]
    # without knowing HQ's sheets of her branch: as before, amber
    assert pm.savings_bf("2026-11", [], hq, me)["state"] == "carry"
    # a month in between that DID pay her (her row, no balance printed): still amber
    paid = hq + [{"month": "2026-10", "savings_balance": None}]
    assert pm.savings_bf("2026-11", [], paid, me, sheets={"2026-09", "2026-10"})["state"] == "carry"
    # a month no HQ sheet of her branch covers (and not exported): not known, amber
    got = pm.savings_bf("2026-12", [], hq, me, sheets={"2026-09", "2026-10"})
    assert got["state"] == "carry" and "11/2026" in got["why"]
    # two months away: both named
    got = pm.savings_bf("2026-11", [], [{"month": "2026-08", "savings_balance": 6000.0}], me, sheets={"2026-08", "2026-09", "2026-10"})
    assert got["state"] == "ok" and got["why"].startswith("ไม่ได้รับเงินเดือนงวด 09/2026, 10/2026 — ยอดเท่าเดิม")


def test_sb_kk061_on_the_page_is_final_with_the_note():
    s = branch_src()
    s["employees"].append(kk("SB-KK061", "เค้ก"))
    s["rules"].append(rule("SB-KK061", "KK-PROD", ot_rate=40))
    s["rates"].append(rate("SB-KK061", 325))
    s["pay_tail"] = [tail("SB-KK061", 6500.0, month="2026-09"), tail("K2", 2000.0, month="2026-09"), tail("K2", 2500.0, month="2026-10"),
                     tail("D1", 900.0, month="2026-10")]
    m = one(pw.build(s, MONTH, AFTER), "SB-KK061")["money"]["save_bf"]
    assert (m["value"], m["state"]) == (6500.0, "ok") and m["why"] == "ไม่ได้รับเงินเดือนงวด 10/2026 — ยอดเท่าเดิม ตามใบ HQ 09/2026"
    # HQ's sheet of สระบุรี is no proof for แก่งคอย: without K2's 10/2026 row her 10/2026 is not known
    s["pay_tail"] = [r for r in s["pay_tail"] if not (r["code"] == "K2" and r["month"] == "2026-10")]
    assert one(pw.build(s, MONTH, AFTER), "SB-KK061")["money"]["save_bf"]["state"] == "carry"


# --------------------------------------------------------------------------------------------- the page (Node)
@pytest.mark.skipif(NODE is None, reason="Node is not installed")
def test_the_page_draws_the_three_forms_in_order(tmp_path):
    d = {"money_columns": [{"key": "wage", "label": "ค่าแรง", "group": "รายได้"}, {"key": "ot", "label": "OT", "group": "รายได้"},
                           {"key": "net", "label": "รับสุทธิ", "group": "สุทธิ"}],
         "forms": {"kk": {"label": "แก่งคอย", "columns": ["wage", "ot", "net"], "inputs": ["days", "rate", "ot", "ot_rate", "pct"]},
                   "fac": {"label": "ช่าง+ออฟฟิศ+ฝ่ายผลิต สระบุรี", "columns": ["wage", "net"], "inputs": ["days"]},
                   "drv": {"label": "พนักงานขับรถ สระบุรี", "columns": ["net"], "inputs": ["days"]}}}
    got = run("""({ order: PW_FORMS.filter((f) => DATA.d.forms[f]), names: PW_FORMS.map((f) => PW_EXPORT_FORM[f]),
                    kk: pwFormCols(DATA.d, "kk"), view: pwExportView({ form: "kk", label: "แก่งคอย", ok: false, hq: false, need: "schema_v103.sql",
                      undone: [{ kind: "schema", why: "ต้องรัน schema_v103.sql ก่อน" }] }) })""", {"d": d}, tmp_path)
    assert got["order"] == ["drv", "fac", "kk"] and got["names"] == ["drivers", "workers", "kk"]
    assert [c["key"] for c in got["kk"]["inputs"]] == ["ot_rate", "pct"] and [c["key"] for c in got["kk"]["money"]] == ["wage", "ot", "net"]
    v = got["view"]
    assert v["enabled"] is False and v["rows"][0]["why"] == "ต้องรัน schema_v103.sql ก่อน" and v["button"].startswith("ยังส่งออกไม่ได้")


# --------------------------------------------------------------------------------------------- review fixes (29 Nov 2026)
def test_hqs_sheets_cover_months_per_sheet_not_per_branch():
    """สระบุรี has two HQ sheets: its drivers' sheet in for a month is no month of its workers' (review, 29 Nov 2026)."""
    by_id = {"D1": emp("D1", position="พนักงานขับรถสาย"), "W1": emp("W1"), "K2": kk("K2")}
    by_code = {k: k for k in by_id}
    rules = {"D1": rule("D1", "DRV-A"), "W1": rule("W1"), "K2": rule("K2", "KK-PROD")}
    rows = [{"month": "2026-10", "code": "SB-PD009", "grp": "drivers"},                      # grp as HQ's sheet has it
            {"month": "2026-09", "code": "W1", "employee_id": "W1"},                          # no grp (an older read): his sheet today
            {"month": "2026-08", "code": "SB-KK090"}, {"month": "2026-07", "code": "SB-FR090"}, {"month": "2026-07", "code": "X9"}]
    got = pm.sheet_months(rows, by_id, by_code, rules)
    assert got == {"drivers": {"2026-10"}, "factory": {"2026-09", "2026-07"}, "kk": {"2026-08"}}
    assert [pm.sheet_of(by_id[k], rules[k]) for k in ("D1", "W1", "K2")] == ["drivers", "factory", "kk"]
    assert pm.FORM_GRP == {"drv": "drivers", "fac": "factory", "kk": "kk"}


def test_hqs_drivers_sheet_alone_does_not_make_a_workers_month_unpaid():
    s = branch_src()
    # 10/2026: only HQ's สระบุรี drivers' sheet is in; W1 (workers' form) printed 3,000 on 09/2026's factory sheet
    s["pay_tail"] = [{**tail("W1", 3000.0, month="2026-09"), "grp": "factory"}, {**tail("D1", 900.0, month="2026-10"), "grp": "drivers"}]
    m = one(pw.build(s, MONTH, AFTER), "W1")["money"]["save_bf"]
    assert (m["value"], m["state"]) == (3000.0, "carry") and "10/2026" in m["why"] and "unpaid" not in m
    # HQ's factory sheet of 10/2026 is in too, without him: not paid that month, the balance stays and is final
    s["pay_tail"].append({**tail("SB-FR200", 100.0, month="2026-10"), "employee_id": None, "grp": "factory"})
    m = one(pw.build(s, MONTH, AFTER), "W1")["money"]["save_bf"]
    assert (m["value"], m["state"]) == (3000.0, "ok") and m["why"] == "ไม่ได้รับเงินเดือนงวด 10/2026 — ยอดเท่าเดิม ตามใบ HQ 09/2026"


def test_a_branch_without_a_form_of_its_own_is_never_paid_silently_on_saraburis():
    s = branch_src()
    s["employees"].append(emp("N1", branch="หนองแค"))
    s["rules"].append(rule("N1"))
    s["rates"].append(rate("N1"))
    out = pw.build(s, MONTH, AFTER)
    assert one(out, "N1")["money"]["form"] == "fac"
    u = next(x for x in out["export"]["fac"]["undone"] if x.get("id") == "N1")
    assert u["state"] == "miss" and u["why"].startswith("สาขาหนองแค ยังไม่มีแบบฟอร์มเงินเดือนของตัวเอง (ตอนนี้อยู่ในแบบ ช่าง+ออฟฟิศ+ฝ่ายผลิต สระบุรี)")
    assert out["export"]["fac"]["ok"] is False
    assert not any(x.get("id") == "W1" and "แบบฟอร์ม" in x["why"] for x in out["export"]["fac"]["undone"])     # สระบุรี's own: no such item


def test_hqs_copy_cuts_only_the_reasons_own_words():
    """A reason that is also an ordinary word (ลาออก) is cut only where it stands as the reason (review, 29 Nov 2026)."""
    people = kk_people()
    k5 = next(p for p in people if p["code"] == "SB-KK081")
    why = {**WITHHELD, "savings_refund_note": "ลาออก"}
    k5["refund_by"] = pw.refund_decision(why, MONTH)
    k5["money"]["items"]["refund"] = {**k5["money"]["items"]["refund"], "how": "ไม่คืน — ลาออก", "withheld": "ไม่คืน — ลาออก"}
    k5["status"].update(label="ลาออกแล้ว", detail="ไม่คืน — ลาออก")
    hq = pe.for_hq(k5)
    assert hq["status"]["label"] == "ลาออกแล้ว" and hq["status"]["detail"] == "ไม่คืน"
    assert hq["money"]["items"]["refund"]["how"] == "ไม่คืน" and hq["money"]["items"]["refund"]["withheld"] == "ไม่คืน"
    assert hq["refund_by"]["note"] == "" and k5["refund_by"]["note"] == "ลาออก" and k5["status"]["detail"] == "ไม่คืน — ลาออก"


def test_the_kk_slip_shows_ot_hours_only_for_someone_with_ot_and_its_own_cash_words():
    wb, s = pe.build(answer(kk_people()), "kk")
    X, K = wb["สลิป"], wb["คำนวณ"]
    ot = [X.cell(r, 2).value for r in range(1, X.max_row + 1) if X.cell(r, 1).value == "OT"]
    codes = [p["code"] for p in pe.slip_people(s)]
    got = dict(zip(codes, ot))
    assert got["SB-KK013"] == f"='คำนวณ'!{s.col('ot_hours').letter}{s.rows['k3']}"
    assert all(got[c] == "-" for c in codes if c != "SB-KK013")
    texts = [str(c.value) for row in K.iter_rows() for c in row if c.value is not None]
    assert "เงินสดที่ต้องเบิก (รับเงินสด + ค่าใช้จ่าย + ค่าน้ำมันจ่ายสด)" in texts and not any("คืนสำรอง" in t for t in texts)
    assert "ช่องที่ไม่ใช่ของคนนั้นว่างไว้ (ช่องเงินเป็น -)" in K["A2"].value
