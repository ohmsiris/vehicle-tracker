"""A paper as Excel in the owner's memo template (app/doc_excel.py, owner 1-2 Dec 2026)."""
import base64
import io

import openpyxl
import pytest

from app import doc_excel as dx
from app import documents as dc
from tests.test_documents import PNG
from tests.test_documents_kinds import db  # noqa: F401 -- the fixture

NL = chr(10)
SIG = base64.b64decode(PNG.split(",", 1)[1])
HEAD = {b: {k: dc.LETTERHEADS[b][k] for k in ("name", "address", "phone")} for b in dc.LETTERHEADS}
EMP = {"display_name": "นายตัวอย่าง ทดสอบ", "code": "SB-KK000", "position": "พนักงานขับรถหน้าโรง", "branch": "แก่งคอย"}
BODY = """บริษัท สระบุรีวารีเทพ จำกัด (สาขาแก่งคอย) ขอเสนอพิจารณาปรับอัตราค่าจ้างพนักงาน ตำแหน่งพนักงานขับรถหน้าโรง จำนวน 1 ราย เพื่อให้สอดคล้องกับการผ่านระยะเวลาทดลองงาน ประสิทธิภาพในการปฏิบัติงานที่เป็นไปอย่างเหมาะสม และความรับผิดชอบในการทำงานที่แสดงให้เห็นอย่างต่อเนื่อง ดังรายละเอียดต่อไปนี้

รายชื่อพนักงาน
1. {ชื่อ} ({รหัส}) จากอัตรา 357.00 บาท/วัน เป็น 400.00 บาท/วัน

เหตุผลประกอบการพิจารณา
1. พนักงานได้ปฏิบัติงานครบตามระยะเวลาทดลองงาน
2. มีความรับผิดชอบต่องานที่ได้รับมอบหมาย

ทั้งนี้ ขอให้มีผลการปรับอัตราค่าจ้างตั้งแต่วันที่ 26 ธันวาคม 2569 เป็นต้นไป"""


def memo_card(branch="แก่งคอย", **kw):
    return {"doc_type": "memo", "type_label": "บันทึกข้อความ", "status": "issued", "number": "KK018/2569" if branch == "แก่งคอย" else "SB001/2569", "branch": branch,
            "doc_date": "2026-12-01", "subject": "ขอปรับขึ้นค่าแรงรายวัน {ชื่อ} ({รหัส})", "employee": "นายตัวอย่าง ทดสอบ", "with_signature": True,
            "content": {"to": dc.MEMO_TO, "body": BODY},
            "render": {"employee": EMP, "letterhead": HEAD[branch], "signer": {"name": dc.SIGNER_NAME, "title": "รองผู้จัดการ"}, "loan": None}, **kw}


def sheet(card, sig=None):
    wb = openpyxl.load_workbook(io.BytesIO(dx.to_xlsx(card, sig)))
    return wb.active


def texts(ws):
    return {c.coordinate: c.value for row in ws.iter_rows() for c in row if c.value not in (None, "")}


def find(ws, needle):
    return [k for k, v in texts(ws).items() if needle in str(v)]


# ------------------------------------------------------------------ pure
def test_body_rows_keep_paragraphs_lists_and_headings():
    rows = dx.body_rows("ย่อหน้าแรก ดังนี้\n- เดือนธันวาคม 2569 จำนวน 1,500 บาท\n\n\nรายชื่อพนักงาน\n1. นายก (SB-1)\n2) นายข\n\n**เหตุผล**\n1. ดี\nจึงเรียนมาเพื่อโปรดทราบ\n\n")
    assert rows == [("para", "ย่อหน้าแรก ดังนี้"), ("item", "-", "เดือนธันวาคม 2569 จำนวน 1,500 บาท"), ("gap",), ("heading", "รายชื่อพนักงาน"),
                    ("item", "1.", "นายก (SB-1)"), ("item", "2)", "นายข"), ("gap",), ("heading", "เหตุผล"), ("item", "1.", "ดี"), ("para", "จึงเรียนมาเพื่อโปรดทราบ")]
    assert dx.body_rows("ก่อน {ตารางหัก} หลัง") == [("para", "ก่อน"), ("table",), ("para", "หลัง")]
    assert dx.body_rows("จึงเรียนมาเพื่อทราบ\n1. x")[0] == ("para", "จึงเรียนมาเพื่อทราบ")        # จึง... is never a heading


def test_row_heights_follow_the_thai_text_length():
    assert dx.text_units("ที่") == 1 and dx.text_units("บันทึกข้อความ") == 10          # marks above / below take no room
    assert dx.row_height("สั้น", dx.LINE_CHARS) == 21.0
    two, three = dx.row_height("ก" * 150, dx.LINE_CHARS), dx.row_height("ก" * 200, dx.LINE_CHARS)
    assert (two, three) == (46.8, 70.2) and dx.line_count("ก" * 200, dx.LINE_CHARS) == 3     # Excel's AutoFit: 23.4 a line


# Paragraphs Excel itself wrapped (AutoFit of Angsana New 16 at the paper's widths, 2 Dec 2026): (text, the lines Excel needed, where).
# The first guess (110 a line) gave these too few rows, and the printed paper lost each one's last line.
EXCEL_MEASURED = [
    (" " * 12 + "ตามที่ นายตัวอย่าง ทดสอบ ตำแหน่งพนักงานขับรถสาย ได้ขับรถเบอร์ 30 ทะเบียน 84-3954 เฉี่ยวชนเสาไฟฟ้าหน้าร้านลูกค้า เมื่อวันที่ 20 พฤศจิกายน 2569 "
     "ทำให้กระจกมองข้างและกันชนหน้าได้รับความเสียหาย โดยบริษัทฯ ได้สำรองจ่ายค่าซ่อมไปก่อนเป็นเงิน 4,500 บาท", 3, dx.LINE_CHARS),
    (" " * 12 + "จากการสอบข้อเท็จจริง พนักงานยอมรับว่าเหตุเกิดจากความประมาทของตนเอง และยินยอมให้หักค่าจ้างเพื่อชดใช้ ดังนี้", 2, dx.LINE_CHARS),
]


@pytest.mark.parametrize("text,lines,per_line", EXCEL_MEASURED)
def test_a_paragraph_gets_every_line_excel_needs(text, lines, per_line):
    assert dx.line_count(text, per_line) >= lines
    assert dx.row_height(text, per_line) >= round(lines * dx.LINE_PT, 1)


def test_a_line_never_counts_more_characters_than_excel_was_seen_to_fit():
    """Excel's AutoFit of 269 paragraphs / items never fitted fewer than 84.1 a line on A:H, 74.5 on C:H and 61.3 on D:H: a larger
    count than that would give some paragraph one row too few, and its last line would be cut off the paper."""
    assert dx.LINE_CHARS < 84.1 and dx.LIST_CHARS < 74.5 and dx.VALUE_CHARS < 61.3
    assert dx.LINE_PT >= 23.4                                     # a shorter row clips the bottom of a long paragraph's last line


def test_the_file_name_says_ร่าง_only_for_a_draft():
    assert dx.file_name(memo_card()) == "บันทึกข้อความ KK018-2569 นายตัวอย่าง ทดสอบ.xlsx"
    assert dx.file_name(memo_card(status="draft", number="")) == "บันทึกข้อความ ร่าง นายตัวอย่าง ทดสอบ.xlsx"
    assert dx.file_name({"doc_type": "announcement", "type_label": "ประกาศ", "status": "issued", "number": "1/2569", "subject": "หยุดปีใหม่"}) == "ประกาศ ที่ 1-2569 หยุดปีใหม่.xlsx"


# ------------------------------------------------------------------ the workbook
@pytest.mark.parametrize("branch,prefix", [("สระบุรี", "SB"), ("แก่งคอย", "KK")])
def test_a_memo_copies_the_template(branch, prefix):
    ws = sheet(memo_card(branch))
    t = texts(ws)
    assert t["A1"] == dc.LETTERHEADS[branch]["name"] and t["A2"] == dc.LETTERHEADS[branch]["address"] and t["A3"] == "โทร. 080-030-7033"
    assert ws["A1"].font.sz == 18 and ws["A1"].font.b and ws["A2"].font.sz == 15 and all(ws[f"{c}3"].border.bottom.style == "medium" for c in "ABCDEFGH")
    assert t["A5"] == "บันทึกข้อความ" and ws["A5"].font.sz == 22 and ws["A5"].font.b and ws["A5"].font.u == "single" and ws["A5"].alignment.horizontal == "center"
    assert t["A6"].startswith(f"ที่  {prefix}") and t["E6"] == "วันที่  1 ธันวาคม 2569" and ws["E6"].alignment.horizontal == "right"
    assert t["A8"] == "เรื่อง     ขอปรับขึ้นค่าแรงรายวัน นายตัวอย่าง ทดสอบ (SB-KK000)" and t["A9"] == f"เรียน     {dc.MEMO_TO}"
    assert ws.row_dimensions[10].height == 22.0
    merged = {str(r) for r in ws.merged_cells.ranges}
    assert {"A1:H1", "A2:H2", "A3:H3", "A5:H5", "A6:D6", "E6:H6", "A8:H8", "A9:H9"} <= merged
    # the body, row by row
    first = find(ws, "ขอเสนอพิจารณา")[0]
    assert t[first].startswith(" " * 12) and ws[first].alignment.wrap_text and ws.row_dimensions[int(first[1:])].height > 42
    head = find(ws, "รายชื่อพนักงาน")[0]
    assert ws[head].font.b and ws[head].font.u == "single"
    item = find(ws, "จากอัตรา 357.00 บาท/วัน")[0]
    r = int(item[1:])
    assert item == f"C{r}" and t[f"B{r}"] == "1." and f"C{r}:H{r}" in merged and ws[item].alignment.wrap_text
    # the sign-off, centred in D:H
    for words in ("ขอแสดงความนับถือ", f"({dc.SIGNER_NAME})", "รองผู้จัดการ", "บริษัท สระบุรีวารีเทพ จำกัด"):
        cell = [k for k, v in t.items() if v == words][-1]
        assert cell.startswith("D") and f"{cell}:H{cell[1:]}" in merged and ws[cell].alignment.horizontal == "center"
    lead = int([k for k, v in t.items() if v == "ขอแสดงความนับถือ"][0][1:])
    assert all(f"D{lead + i}" not in t for i in (1, 2, 3)) and t[f"D{lead + 4}"] == f"({dc.SIGNER_NAME})"     # three rows to sign in
    # every word in Angsana New, every text cell merged wide (nothing spills into a neighbour)
    assert {ws[k].font.name for k in t} == {"Angsana New"}
    starts = {str(rg).split(":")[0] for rg in ws.merged_cells.ranges}
    assert all(k in starts or k.startswith("B") for k in t), [k for k in t if k not in starts]


def test_the_page_is_one_a4_portrait_page_without_gridlines():
    ws = sheet(memo_card())
    assert int(ws.page_setup.paperSize) == 9 and ws.page_setup.orientation == "portrait"
    assert ws.sheet_properties.pageSetUpPr.fitToPage and ws.page_setup.fitToWidth == 1 and ws.page_setup.fitToHeight == 1
    assert ws.sheet_view.showGridLines is False and ws.print_options.horizontalCentered
    assert ws.print_area == f"'บันทึกข้อความ'!$A$1:$H${ws.max_row}"
    assert [ws.column_dimensions[c].width for c in "ABCDEFGH"] == [5, 4, 14, 14, 14, 14, 14, 14]


def test_the_signature_goes_in_only_with_ใส่ลายเซ็น():
    assert len(sheet(memo_card(), SIG)._images) == 1
    assert len(sheet(memo_card(with_signature=False), SIG)._images) == 0
    assert len(sheet(memo_card(), None)._images) == 0


def test_a_draft_says_nothing_of_ร่าง_on_the_paper():
    ws = sheet(memo_card(status="draft", number=""))
    t = texts(ws)
    assert t["A6"] == "ที่  KK......../2569" and not find(ws, "ร่าง")


def test_a_letter_has_its_number_recipient_and_enclosure():
    card = {"doc_type": "letter", "type_label": "หนังสือออก", "status": "issued", "number": "สบ. 001/2569", "branch": "สระบุรี", "doc_date": "2026-12-01",
            "subject": "แจ้งพนักงานลาออกจากงาน", "with_signature": True,
            "content": {"to": "ผู้อำนวยการสำนักงานประกันสังคมจังหวัดสระบุรี", "attachments": "แบบ สปส.6-09 จำนวน 1 ชุด", "body": "ด้วย ...\n\nจึงเรียนมาเพื่อโปรดทราบ"},
            "render": {"employee": None, "letterhead": HEAD["สระบุรี"], "signer": {"name": dc.SIGNER_NAME, "title": "รองผู้จัดการ"}, "loan": None}}
    ws = sheet(card, SIG)
    t = texts(ws)
    assert "ที่  สบ. 001/2569" in t.values() and "เรียน     ผู้อำนวยการสำนักงานประกันสังคมจังหวัดสระบุรี" in t.values()
    assert "สิ่งที่ส่งมาด้วย     แบบ สปส.6-09 จำนวน 1 ชุด" in t.values() and "ขอแสดงความนับถือ" in t.values() and "บันทึกข้อความ" not in t.values()
    assert len(ws._images) == 1


def test_an_announcement_ends_with_its_own_words_once():
    card = {"doc_type": "announcement", "type_label": "ประกาศ", "status": "issued", "number": "1/2569", "branch": "แก่งคอย", "doc_date": "2026-12-01",
            "subject": "หยุดปีใหม่", "with_signature": False, "content": {"body": "บริษัทฯ ขอแจ้ง ดังนี้\n1. วันที่ 1 มกราคม 2570 หยุด"},
            "render": {"employee": None, "letterhead": HEAD["แก่งคอย"], "signer": {"name": dc.SIGNER_NAME, "title": "รองผู้จัดการ"}, "loan": None}}
    t = list(texts(sheet(card)).values())
    assert "ประกาศ บริษัท สระบุรีวารีเทพ จำกัด" in t and "ที่  1/2569" in t and "เรื่อง  หยุดปีใหม่" in t and "ประกาศ ณ วันที่ 1 ธันวาคม 2569" in t
    assert sum(dx.ANNOUNCE_END in str(v) for v in t) == 1 and not any("เรียน" in str(v) for v in t)
    card["content"]["body"] += "\n\nจึงประกาศมาเพื่อทราบโดยทั่วกัน"
    assert sum(dx.ANNOUNCE_END in str(v) for v in texts(sheet(card)).values()) == 1


def test_a_warning_and_a_memo_with_a_loan_table():
    w = {"doc_type": "warning", "type_label": "หนังสือเตือน", "status": "issued", "number": "SB004/2569", "branch": "สระบุรี", "doc_date": "2026-12-01",
         "subject": dc.WARNING_SUBJECT, "warning_level": 2, "with_signature": True,
         "content": {"offence_date": "20 พฤศจิกายน 2569", "offence": "หยุดงาน\nไม่แจ้ง", "punishment": "หักเงิน 500 บาท", "show_witnesses": True},
         "render": {"employee": EMP, "letterhead": HEAD["สระบุรี"], "signer": {"name": dc.SIGNER_NAME, "title": "ผู้บริหาร"}, "loan": None}}
    ws = sheet(w, SIG)
    t = list(texts(ws).values())
    assert "หนังสือเตือน" in t and "(เตือนเป็นลายลักษณ์อักษร ครั้งที่ 2)" in t and "หยุดงาน / ไม่แจ้ง" in t and t.count("พยาน") == 2 and "(นายตัวอย่าง ทดสอบ)" in t
    assert len(ws._images) == 1
    loan = {"amount": 5500, "first_month": "2026-11", "schedule": [{"month": "2026-11", "amount": 2000}, {"month": "2026-12", "amount": 2000}, {"month": "2027-01", "amount": 1500}]}
    m = memo_card(content={"to": dc.MEMO_TO, "body": "ยอด {ยอดเงิน} บาท เริ่มหัก {เริ่มหัก}\n{ตารางหัก}\nจึงเรียนมาเพื่อโปรดทราบ", "show_ack": True})
    m["render"] = {**m["render"], "loan": loan}
    t = list(texts(sheet(m)).values())
    assert " " * 12 + "ยอด 5,500 บาท เริ่มหัก พฤศจิกายน 2569" in t and "เดือนที่หัก" in t and "มกราคม 2570" in t and "1,500" in t and "0" in t
    assert "ข้าพเจ้ารับทราบและยินยอมให้หักเงินตามรายการข้างต้น" in t


def test_the_endpoint_sends_the_saved_paper_with_its_signature(db, monkeypatch):  # noqa: F811
    from urllib.parse import unquote
    from fastapi.testclient import TestClient
    from app.config import settings
    from app.main import app
    from tests.test_documents import memo as memo_data
    d = dc.issue_document(dc.create_document(memo_data(content={"body": "ทดสอบ\n1. ข้อแรก"}))["id"])
    dc.set_signature(PNG)
    saved = {k: getattr(settings, k) for k in ("app_token", "supabase_url", "supabase_service_key", "hr_pin")}
    for k, v in {"app_token": "tok", "supabase_url": "http://x", "supabase_service_key": "k", "hr_pin": "4321"}.items():
        object.__setattr__(settings, k, v)
    try:
        r = TestClient(app).get(f"/api/documents/{d['id']}/file.xlsx", headers={"X-App-Token": "tok", "X-HR-Pin": "4321"})
    finally:
        for k, v in saved.items():
            object.__setattr__(settings, k, v)
    assert r.status_code == 200 and r.headers["content-type"].startswith("application/vnd.openxmlformats")
    assert unquote(r.headers["content-disposition"].split("UTF-8''")[1]) == "บันทึกข้อความ SB001-2569 นายจรูญ มินฉิมพลี.xlsx"
    ws = openpyxl.load_workbook(io.BytesIO(r.content)).active
    assert ws["A1"].value == dc.LETTERHEADS["สระบุรี"]["name"] and len(ws._images) == 1 and ws["A6"].value == "ที่  SB001/2569"


def test_a_line_starting_with_an_equals_sign_stays_text():
    """openpyxl stores "=..." as a formula: Excel then says the file is damaged and drops the line from the paper."""
    card = memo_card(content={"to": dc.MEMO_TO, "body": NL.join(["ราคา", "- =ราคาเดิม 50 บาท", "1. =A1*2", "", "รายชื่อพนักงาน", "1. x"])}, subject="=เรื่อง")
    ws = sheet(card)
    cells = {k: ws[k] for k, v in texts(ws).items() if "=" in str(v)}
    assert {str(c.value).strip() for c in cells.values()} >= {"=ราคาเดิม 50 บาท", "=A1*2"}
    assert all(c.data_type == "s" for c in cells.values())
    w = {"doc_type": "warning", "type_label": "หนังสือเตือน", "status": "draft", "number": "", "branch": "สระบุรี", "doc_date": "2026-12-01", "subject": "x",
         "warning_level": 1, "with_signature": False, "content": {"offence_date": "=1/12", "offence": "=SUM(A1)", "punishment": "=x"},
         "render": {"employee": EMP, "letterhead": HEAD["สระบุรี"], "signer": {"name": dc.SIGNER_NAME, "title": "ผู้บริหาร"}, "loan": None}}
    ws = sheet(w)
    eq = [k for k, v in texts(ws).items() if str(v).startswith("=")]
    assert len(eq) == 3 and all(ws[k].data_type == "s" for k in eq) and "=SUM(A1)" in texts(ws).values()


def test_a_long_subject_and_several_enclosures_hang_under_their_text():
    subject = "ขอส่งเอกสารหลักฐานการจ่ายค่าจ้างและการนำส่งเงินสมทบกองทุนประกันสังคมประจำปี 2569 ของบริษัท สระบุรีวารีเทพ จำกัด ทั้งสองสาขา เพื่อประกอบการตรวจสอบ"
    items = ["1. สำเนาทะเบียนลูกจ้าง จำนวน 1 ชุด", "2. สำเนาแบบ สปส.1-10 จำนวน 11 ฉบับ", "3. สำเนาใบเสร็จรับเงิน จำนวน 11 ฉบับ"]
    card = {"doc_type": "letter", "type_label": "หนังสือออก", "status": "issued", "number": "สบ. 012/2569", "branch": "แก่งคอย", "doc_date": "2026-12-02",
            "subject": subject, "with_signature": False,
            "content": {"to": "ผู้อำนวยการสำนักงานประกันสังคมจังหวัดสระบุรี", "attachments": NL.join([items[0], "", items[1], items[2]]),
                        "body": NL.join(["ด้วย ...", "", "จึงเรียนมาเพื่อโปรดทราบ"])},
            "render": {"employee": None, "letterhead": HEAD["แก่งคอย"], "signer": {"name": dc.SIGNER_NAME, "title": "รองผู้จัดการ"}, "loan": None}}
    ws = sheet(card)
    t = texts(ws)
    merged = {str(r) for r in ws.merged_cells.ranges}
    r = int(find(ws, "ขอส่งเอกสาร")[0][1:])
    assert t[f"A{r}"] == "เรื่อง" and t[f"C{r}"] == subject and f"A{r}:B{r}" in merged and f"C{r}:H{r}" in merged
    assert ws[f"C{r}"].alignment.wrap_text and ws.row_dimensions[r].height == 2 * dx.LINE_PT
    assert t[f"A{r + 1}"] == "เรียน     ผู้อำนวยการสำนักงานประกันสังคมจังหวัดสระบุรี"          # a short one keeps the template's one line
    a = r + 2
    assert t[f"A{a}"] == "สิ่งที่ส่งมาด้วย" and f"A{a}:C{a}" in merged
    assert [t.get(f"D{a + i}") for i in range(3)] == items and all(f"D{a + i}:H{a + i}" in merged for i in range(3)) and f"A{a + 1}" not in t
    assert {ws[k].font.name for k in t} == {"Angsana New"}
