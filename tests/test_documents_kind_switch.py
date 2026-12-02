"""The kind of a DRAFT, chosen by the owner (2 Dec 2026: "or suggest and have me able to choose it. And let me choose doc type?"):
documents.switch_values (pure) and documents.change_kind / POST /api/documents/<id>/kind."""
import io
import uuid

import openpyxl
import pytest

from app import doc_excel
from app import documents as dc
from app import employees as em
from tests.test_documents import E1, E2, memo, warning
from tests.test_documents_kinds import announcement, db, letter  # noqa: F401  (db: the fixture with the run-safe fake)


def _row(fake, doc_id):
    return next(r for r in fake.t["employee_documents"] if r["id"] == doc_id)


def _schema_rule_holds(fake):
    """schema_v108's employee_documents_employee_kind_check, on every row of the fake."""
    return all((r["doc_type"] in ("warning", "memo")) == (r.get("employee_id") is not None) for r in fake.t["employee_documents"])


def _cells(card):
    return [str(c.value) for row in openpyxl.load_workbook(io.BytesIO(doc_excel.to_xlsx(card))).active.iter_rows() for c in row if c.value]


# ------------------------------------------------------------------ pure
def test_switching_kinds_keeps_the_words_and_puts_aside_what_the_new_kind_has_no_place_for():
    m = {"doc_type": "memo", "employee_id": E1, "subject": "ขอปรับค่าแรง", "loan_id": "L1",
         "content": {"to": "คุณเอ", "body": "ย่อหน้า 1\n\nย่อหน้า 2", "preset": "raise", "show_ack": True}}
    to_letter = dc.switch_values(m, "letter", None)
    assert to_letter["employee_id"] is None and to_letter["loan_id"] is None and to_letter["subject"] == "ขอปรับค่าแรง" and to_letter["recipient"] is None
    assert to_letter["content"]["body"] == "ย่อหน้า 1\n\nย่อหน้า 2" and to_letter["content"]["to"] == ""          # a memo's เรียน is not the letter's
    assert to_letter["content"]["kept"]["memo"] == {"to": "คุณเอ", "preset": "raise", "show_ack": True, "loan_id": "L1", "employee_id": E1}
    lt = {**m, **to_letter, "content": {**to_letter["content"], "to": "ร้านตัวอย่าง", "attachments": "ใบเสนอราคา", "body": "แก้แล้ว"}}
    back = dc.switch_values(lt, "memo", E1)                     # back to the same person: everything returns, the letter's own fields are put aside
    assert back["content"] == {"to": "คุณเอ", "body": "แก้แล้ว", "preset": "raise", "show_ack": True,
                               "kept": {"letter": {"to": "ร้านตัวอย่าง", "attachments": "ใบเสนอราคา"}}}
    assert back["loan_id"] == "L1" and back["employee_id"] == E1
    other = dc.switch_values(lt, "memo", E2)                    # someone else: his memo carries no one else's loan
    assert other["loan_id"] is None and other["content"]["to"] == "คุณเอ"
    again = dc.switch_values({**lt, **back, "doc_type": "memo"}, "letter", None)
    assert again["content"]["to"] == "ร้านตัวอย่าง" and again["content"]["attachments"] == "ใบเสนอราคา" and again["recipient"] == "ร้านตัวอย่าง"
    assert dc.switch_values({**m, "doc_type": "memo"}, "memo", E2)["loan_id"] is None                 # the same kind for another person


def test_a_warning_and_a_memo_share_the_main_text_and_the_level_stays_with_its_person():
    w = {"doc_type": "warning", "employee_id": E1, "subject": dc.WARNING_SUBJECT, "warning_level": 2,
         "content": {"offence_date": "1/12/2569", "offence": "หยุดงานโดยไม่แจ้ง", "punishment": "หักเงิน 500 บาท", "penalty_amount": 500.0, "show_witnesses": True}}
    as_memo = dc.switch_values(w, "memo", E1)
    assert as_memo["content"]["body"] == "หยุดงานโดยไม่แจ้ง" and as_memo["content"]["to"] == dc.MEMO_TO and as_memo["subject"] is None  # not the standard เรื่อง
    assert as_memo["warning_level"] is None and as_memo["content"]["kept"]["warning"]["punishment"] == "หักเงิน 500 บาท"
    w2 = dc.switch_values({**w, **as_memo}, "warning", E1)
    assert w2["warning_level"] == 2 and w2["subject"] == dc.WARNING_SUBJECT and list(w2["content"].pop("kept")) == ["memo"]   # its own fields are out again
    assert w2["content"] == {"offence_date": "1/12/2569", "offence": "หยุดงานโดยไม่แจ้ง", "punishment": "หักเงิน 500 บาท", "penalty_amount": 500.0,
                             "show_witnesses": True}
    assert dc.switch_values({**w, **as_memo}, "warning", E2)["warning_level"] is None                  # another person: worked out for him
    long_letter = {"doc_type": "letter", "subject": "เรื่องยาว", "content": {"to": "", "attachments": "", "body": "ก" * 900}}
    got = dc.switch_values(long_letter, "warning", E1)
    assert len(got["content"]["offence"]) == 800 and got["subject"] == "เรื่องยาว"                       # the page warns before (dcKindLoss)


# ------------------------------------------------------------------ the database calls
def test_a_draft_memo_becomes_a_letter_and_back_on_the_server(db):  # noqa: F811
    d = dc.create_document(memo(employee_id=E2, subject="แจ้งปรับราคา", content={"body": "ตามที่ ...", "show_ack": True}))
    assert d["branch"] == "แก่งคอย"
    lt = dc.change_kind(d["id"], {"doc_type": "letter", "employee_id": E1})              # an employee given for a letter is not kept
    assert (lt["id"], lt["doc_type"], lt["employee_id"], lt["branch"], lt["status"]) == (d["id"], "letter", None, "แก่งคอย", "draft")   # letterhead stays
    assert lt["subject"] == "แจ้งปรับราคา" and lt["content"]["body"] == "ตามที่ ..." and lt["render"]["employee"] is None and _schema_rule_holds(db)
    lt = dc.update_document(d["id"], {"subject": "แจ้งปรับราคา", "content": {"to": "ร้านเอ", "attachments": "", "body": "ตามที่ ... (แก้)",
                                                                           "kept": {"memo": {"to": "จากฟอร์ม"}}}})
    assert lt["content"]["kept"]["memo"]["show_ack"] is True and lt["content"]["kept"]["memo"]["to"] == dc.MEMO_TO      # the form cannot rewrite it
    back = dc.change_kind(d["id"], {"doc_type": "memo", "employee_id": E1})
    assert (back["doc_type"], back["employee_id"], back["branch"]) == ("memo", E1, "สระบุรี") and _schema_rule_holds(db)   # the employee's letterhead
    assert back["content"]["body"] == "ตามที่ ... (แก้)" and back["content"]["show_ack"] is True and back["content"]["kept"]["letter"]["to"] == "ร้านเอ"
    assert _row(db, d["id"])["recipient"] is None and back["render"]["employee"]["code"] == "SB-FR001"
    assert dc.issue_document(d["id"])["number"] == "SB001/2569"                       # numbered in the run of the kind it is now


def test_a_switched_paper_is_numbered_in_its_new_run_and_the_excel_follows(db):  # noqa: F811
    d = dc.create_document(letter(branch="สระบุรี"))
    m = dc.change_kind(d["id"], {"doc_type": "memo", "employee_id": E2})
    assert m["branch"] == "แก่งคอย"
    cells = _cells(m)
    assert "ที่  KK......../2569" in cells and not any(v.startswith("ที่  สบ.") for v in cells)
    a = dc.change_kind(dc.create_document(memo())["id"], {"doc_type": "announcement"})
    assert "ที่  ......../2569" in _cells(a) and a["branch"] == "สระบุรี"
    lt = dc.change_kind(dc.create_document(announcement())["id"], {"doc_type": "letter"})
    assert "ที่  สบ. ......../2569" in _cells(lt) and lt["branch"] == "แก่งคอย"
    assert dc.issue_document(d["id"])["number"] == "KK001/2569" and dc.issue_document(a["id"])["number"] == "1/2569"


def test_to_a_warning_the_level_is_suggested_for_that_person(db):  # noqa: F811
    dc.issue_document(dc.create_document(warning())["id"])
    m = dc.create_document(memo(content={"body": "มาสาย 3 ครั้ง"}))
    w = dc.change_kind(m["id"], {"doc_type": "warning", "employee_id": E1})
    assert w["warning_level"] == 2 and w["content"]["offence"] == "มาสาย 3 ครั้ง" and w["subject"] == "ขออนุมัติหักเงิน" and w["suggest_level"] == 2
    assert [h["number"] for h in w["history"]] == ["SB001/2569"]


def test_an_issued_paper_keeps_its_kind(db):  # noqa: F811
    d = dc.create_document(letter())
    dc.issue_document(d["id"])
    with pytest.raises(dc.InvalidDocument, match="เปลี่ยนประเภทไม่ได้"):
        dc.change_kind(d["id"], {"doc_type": "memo", "employee_id": E1})
    dc.cancel_document(d["id"], {"note": "ผิดประเภท"})
    with pytest.raises(dc.InvalidDocument, match="ยกเลิกแล้วสร้างฉบับใหม่"):
        dc.change_kind(d["id"], {"doc_type": "announcement"})
    row = _row(db, d["id"])
    assert (row["doc_type"], row.get("employee_id"), row["doc_number"]) == ("letter", None, "สบ. 001/2569")


def test_issued_in_another_tab_meanwhile_the_change_writes_nothing(db, monkeypatch):  # noqa: F811
    d = dc.create_document(letter())
    stale = dict(_row(db, d["id"]))
    dc.issue_document(d["id"])                                  # the other tab numbered it after this one read it as a draft
    real = dc._get
    calls = {"n": 0}

    def first_stale(doc_id):
        calls["n"] += 1
        return dict(stale) if calls["n"] == 1 else real(doc_id)

    monkeypatch.setattr(dc, "_get", first_stale)
    with pytest.raises(dc.InvalidDocument, match="เปลี่ยนประเภทไม่ได้"):
        dc.change_kind(d["id"], {"doc_type": "memo", "employee_id": E1})
    row = _row(db, d["id"])
    assert (row["doc_type"], row.get("employee_id"), row["status"], row["doc_number"]) == ("letter", None, "issued", "สบ. 001/2569")


def test_the_same_checks_as_a_new_paper(db, monkeypatch):  # noqa: F811
    d = dc.create_document(letter())
    with pytest.raises(dc.InvalidDocument, match="เลือกพนักงาน"):
        dc.change_kind(d["id"], {"doc_type": "memo"})
    with pytest.raises(dc.InvalidDocument, match="เลือกประเภทเอกสาร"):
        dc.change_kind(d["id"], {"doc_type": "receipt"})
    with pytest.raises(em.NotFound):
        dc.change_kind(d["id"], {"doc_type": "warning", "employee_id": str(uuid.uuid4())})
    db.t["employees"][1]["status"] = "resigned"
    with pytest.raises(dc.InvalidDocument, match="ลาออกแล้ว"):
        dc.change_kind(d["id"], {"doc_type": "memo", "employee_id": E2})
    m = dc.create_document(memo())
    monkeypatch.setattr(dc, "has_v108", lambda: False)
    with pytest.raises(dc.InvalidDocument, match="schema_v108"):
        dc.change_kind(m["id"], {"doc_type": "letter"})
    assert _row(db, d["id"])["doc_type"] == "letter" and _row(db, m["id"])["doc_type"] == "memo" and _schema_rule_holds(db)
    same = dc.change_kind(m["id"], {"doc_type": "memo", "employee_id": E1})       # nothing to change
    assert same["doc_type"] == "memo" and same["employee_id"] == E1


def test_the_kind_endpoint_is_locked_like_the_other_document_writes():
    from fastapi.testclient import TestClient
    from app.config import settings
    from app.main import app
    saved = {k: getattr(settings, k) for k in ("app_token", "supabase_url", "supabase_service_key", "hr_pin")}
    for k, v in {"app_token": "tok", "supabase_url": "http://x", "supabase_service_key": "k", "hr_pin": "4321"}.items():
        object.__setattr__(settings, k, v)
    try:
        c = TestClient(app)
        doc = str(uuid.uuid4())
        assert c.post(f"/api/documents/{doc}/kind", json={"doc_type": "letter"}).status_code == 403
        assert c.post(f"/api/documents/{doc}/kind", headers={"X-App-Token": "tok"}, json={"doc_type": "letter"}).status_code == 423
        assert c.post(f"/api/documents/{doc}/kind", headers={"X-App-Token": "tok", "X-HR-Pin": "0000"}, json={"doc_type": "letter"}).status_code == 423
    finally:
        for k, v in saved.items():
            object.__setattr__(settings, k, v)


def test_no_emoji_in_the_new_tests_and_code():
    import re
    from pathlib import Path
    root = Path(__file__).resolve().parent.parent
    emoji = re.compile("[\\U0001F000-\\U0001FAFF\\u2600-\\u27BF\\u2B00-\\u2BFF\\uFE0F]")       # written as escapes: this file is checked too
    for f in ("tests/test_documents_kind_switch.py", "tests/test_documents_page.py", "static/documents.js", "app/documents.py"):
        assert not emoji.findall((root / f).read_text(encoding="utf-8")), f
