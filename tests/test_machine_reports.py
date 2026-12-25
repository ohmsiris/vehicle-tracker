import io
import sys
from datetime import date
from pathlib import Path

from openpyxl import load_workbook

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import machine_plan as mp
from app import machine_reports as mr

TODAY = date(2026, 11, 5)
M1 = {"id": "m1", "name": "เครื่อง 1", "kind": "เครื่อง"}
SONG = {"id": "m6", "name": "เครื่องบ่อซอง MYCOM 30 ตัน", "kind": "บ่อซอง"}


def overview():
    progs = mp.merge_programs([])
    rows = []
    for m in (M1, SONG):
        p = progs[mp.program_code_for(m, progs)]
        rows.append({**m, "plan": mp.plan_for_machine(m, p, [{"machine_id": m["id"], "job_key": "oil", "event_date": "2026-06-17", "created_at": "x"}], [], TODAY)})
    return {"ready": True, "machines": rows, "jobs": [{"key": j["key"], "name": j["name"]} for j in mp.JOBS + mp.ON_DEMAND] + [{"key": k, "name": n} for k, n in mp.RETIRED.items()], "today": TODAY.isoformat()}


def test_pm_list_is_one_landscape_page_with_a_dot_per_machine():
    wb = load_workbook(io.BytesIO(mr.pm_list(2026, overview=overview())))
    ws = wb["แผน PM"]
    assert ws.page_setup.orientation == "landscape" and ws.page_setup.fitToHeight == 1
    assert "2569" in ws["A1"].value and ws["E4"].value == "หลอด 1" and ws["F4"].value == "ซอง MYCOM"
    rows = {ws.cell(row=r, column=2).value: r for r in range(5, ws.max_row + 1)}
    assert ws.cell(row=rows["ล้างฟรีซเซอร์ (วนน้ำยา)"], column=5).value == "●" and ws.cell(row=rows["ล้างฟรีซเซอร์ (วนน้ำยา)"], column=6).value == "-"
    assert "ทุกครั้งที่ถ่ายน้ำมัน" in ws.cell(row=rows["ล้างคูลลิ่งทาวเวอร์"], column=4).value
    assert "แวคคั่มฟรีซเซอร์" not in rows                                   # out of the plan
    texts = [str(c.value) for row in ws.iter_rows() for c in row if c.value]
    assert any(t.startswith("ผู้ตรวจสอบ") for t in texts) and not any("ผู้บันทึก" in t for t in texts)
    assert all(c.font.name == "Angsana New" for row in ws.iter_rows() for c in row if c.value)


def test_yearly_report_has_status_month_sheets_and_the_full_list():
    events = [{"id": 1, "machine_id": "m1", "job_key": "oil", "event_date": "2026-06-17", "performed_by": "ช่างเอ๋", "summary": "ถ่ายน้ำมันคอมเพรสเซอร์"},
              {"id": 2, "machine_id": "m1", "job_key": "freezer_vac", "event_date": "2026-03-02", "summary": "แวคคั่มฟรีซเซอร์"}]
    wb = load_workbook(io.BytesIO(mr.yearly_report(2026, today=TODAY, overview=overview(), events=events)))
    assert wb.sheetnames == ["สรุปสถานะ", "ถ่ายน้ำมัน", "คอนเดนเซอร์ ฝาสูบ", "ฟรีซเซอร์ คูลลิ่ง", "โอเวอร์ฮอล ตรวจเช็ค", "รายการทั้งหมด"]
    oil = wb["ถ่ายน้ำมัน"]
    june = next(r for r in range(1, oil.max_row + 1) if oil.cell(row=r, column=1).value == "มิถุนายน")
    assert oil.cell(row=june, column=2).value == "17/6/69 ช่างเอ๋"
    freezer = [str(c.value) for row in wb["ฟรีซเซอร์ คูลลิ่ง"].iter_rows() for c in row if c.value]
    assert "แวคคั่มฟรีซเซอร์" in freezer                                      # done this year: still gets its table
    full = wb["รายการทั้งหมด"]
    assert full.cell(row=5, column=1).value == "17/6/69" and full.cell(row=5, column=3).value == "ถ่ายน้ำมันคอมเพรสเซอร์"


# ------------------------------------------------- one file a branch (owner, 25 Dec 2026: "report should be split by branch")
def two_branches():
    ov = overview()
    ov["machines"][0]["branch"], ov["machines"][1]["branch"] = "สระบุรี", "แก่งคอย"
    return ov


def test_the_pm_list_of_a_branch_has_only_its_machines_and_names_the_branch():
    ws = load_workbook(io.BytesIO(mr.pm_list(2026, overview=two_branches(), branch="สระบุรี")))["แผน PM"]
    texts = [str(c.value) for row in ws.iter_rows() for c in row if c.value]
    assert "หลอด 1" in texts and "ซอง MYCOM" not in texts
    assert any("สาขาเมืองสระบุรี" in t for t in texts) and not any("แก่งคอย" in t for t in texts)
    kk = load_workbook(io.BytesIO(mr.pm_list(2026, overview=two_branches(), branch="แก่งคอย")))["แผน PM"]
    texts = [str(c.value) for row in kk.iter_rows() for c in row if c.value]
    assert "ซอง MYCOM" in texts and "หลอด 1" not in texts and any("สาขาแก่งคอย" in t for t in texts)
    # no branch asked for: every machine, as before
    both = [str(c.value) for row in load_workbook(io.BytesIO(mr.pm_list(2026, overview=two_branches())))["แผน PM"].iter_rows() for c in row if c.value]
    assert "หลอด 1" in both and "ซอง MYCOM" in both


def test_the_yearly_report_of_a_branch_leaves_the_other_branch_out():
    events = [{"id": 1, "machine_id": "m1", "job_key": "oil", "event_date": "2026-06-17", "summary": "ถ่ายน้ำมันคอมเพรสเซอร์"},
              {"id": 2, "machine_id": "m6", "job_key": "oil", "event_date": "2026-01-16", "summary": "ถ่ายน้ำมันคอมเพรสเซอร์"},
              {"id": 3, "machine_id": None, "branch": "แก่งคอย", "area": "ห้องเครื่อง", "event_date": "2026-02-02", "summary": "ซ่อมท่อน้ำ"},
              {"id": 4, "machine_id": None, "branch": "สระบุรี", "area": "หอคูลลิ่ง", "event_date": "2026-02-03", "summary": "เปลี่ยนลูกลอย"}]
    wb = load_workbook(io.BytesIO(mr.yearly_report(2026, today=TODAY, overview=two_branches(), events=events, branch="แก่งคอย")))
    full = [str(c.value) for row in wb["รายการทั้งหมด"].iter_rows() for c in row if c.value]
    assert "ซ่อมท่อน้ำ" in full and "ห้องเครื่อง" in full and "เปลี่ยนลูกลอย" not in full and "16/1/69" in full and "17/6/69" not in full
    status = [str(c.value) for row in wb["สรุปสถานะ"].iter_rows() for c in row if c.value]
    assert any("สาขาแก่งคอย" in t for t in status) and not any(t == "เครื่อง 1" for t in status)
    assert mr.BRANCH_CODE == {"สระบุรี": "SRB", "แก่งคอย": "KK"}
