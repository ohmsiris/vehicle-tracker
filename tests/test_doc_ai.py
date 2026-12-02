"""AI drafting of a memo / letter / announcement from the owner's short note (app/doc_ai.py). The Anthropic client is always mocked."""
import json
from types import SimpleNamespace

import pytest

from app import doc_ai, doc_examples
from app import documents as dc
from app.config import settings
from tests.test_documents_kinds import E1, TODAY, db  # noqa: F401 -- db: the fixture


class FakeClient:
    def __init__(self, text, stop="end_turn"):
        self.text, self.stop, self.calls = text, stop, []
        self.beta = SimpleNamespace(messages=SimpleNamespace(create=self.create))

    def create(self, **kw):
        self.calls.append(kw)
        if isinstance(self.text, Exception):
            raise self.text
        return SimpleNamespace(stop_reason=self.stop, content=[SimpleNamespace(type="thinking", thinking="..."), SimpleNamespace(type="text", text=self.text)],
                               usage=SimpleNamespace(input_tokens=10, output_tokens=10))


@pytest.fixture
def ai(monkeypatch, db):  # noqa: F811
    object.__setattr__(settings, "anthropic_api_key", "test-key")              # conftest puts it back
    db.t["employee_rates"] = [{"id": "r1", "employee_id": E1, "daily_rate": 330, "effective_from": "2026-01-01"},
                              {"id": "r2", "employee_id": E1, "daily_rate": 357, "effective_from": "2026-09-26"},
                              {"id": "r3", "employee_id": E1, "daily_rate": 400, "effective_from": "2027-01-26"}]

    def use(text, stop="end_turn"):
        c = FakeClient(text, stop)
        monkeypatch.setattr(doc_ai, "_client", lambda: c)
        return c
    return use


ANSWER = {"subject": "เรื่อง ขอปรับขึ้นค่าแรงรายวัน นายจรูญ มินฉิมพลี (SB-FR001)", "to": "x", "attachments": "y",
          "body": "บริษัท สระบุรีวารีเทพ จำกัด (สาขาสระบุรี) ขอเสนอพิจารณา ...\n\n\n\nรายชื่อพนักงาน\n1. **นายจรูญ** มินฉิมพลี (SB-FR001) จากอัตรา 357.00 บาท/วัน เป็น 400.00 บาท/วัน"}


def test_the_prompt_is_built_from_the_examples_and_the_facts(ai, db):  # noqa: F811
    c = ai(json.dumps(ANSWER, ensure_ascii=False))
    before = {k: [dict(r) for r in v] for k, v in db.t.items()}
    out = dc_draft = doc_ai.draft({"doc_type": "memo", "summary": "ขึ้นค่าแรง 357 -> 400 ตั้งแต่ 26/12 ทำงานดี ผ่านทดลองงาน", "employee_id": E1})
    assert out == {"subject": "ขอปรับขึ้นค่าแรงรายวัน นายจรูญ มินฉิมพลี (SB-FR001)", "to": "", "attachments": "",
                   "body": "บริษัท สระบุรีวารีเทพ จำกัด (สาขาสระบุรี) ขอเสนอพิจารณา ...\n\nรายชื่อพนักงาน\n1. นายจรูญ มินฉิมพลี (SB-FR001) จากอัตรา 357.00 บาท/วัน เป็น 400.00 บาท/วัน"}
    assert dc_draft is out and db.t == before                                     # nothing saved, nothing issued
    kw = c.calls[0]
    assert kw["model"] == "claude-opus-5-5" and kw["max_tokens"] <= 8000 and "thinking" not in kw and "budget_tokens" not in json.dumps(kw, ensure_ascii=False)
    assert kw["betas"] == ["server-side-fallback-2026-07-01"] and kw["output_config"]["format"]["schema"] == doc_ai.ANSWER_SCHEMA
    assert [m["role"] for m in kw["messages"]] == ["user"]                         # no assistant prefill
    system = kw["system"][0]["text"]
    for ex in doc_examples.REAL_MEMOS + doc_examples.STYLE_EXAMPLES:
        assert ex[2] in system and ex[5].splitlines()[0] in system
    assert "นายธนวัฒน์ บุตรดี (SB-KK062)" in system and "แบบ สปส.6-09 จำนวน 1 ชุด" in system and "จึงเรียนมาเพื่อโปรดพิจารณา" in system
    user = kw["messages"][0]["content"][0]["text"]
    for fact in ("employee: นายจรูญ มินฉิมพลี", "employee code: SB-FR001", "position: ช่าง", "employee branch: สาขาสระบุรี", "current daily rate: 357.00 บาท/วัน",
                 f"today: {TODAY.day} ธันวาคม 2569", "letterhead: บริษัท สระบุรีวารีเทพ จำกัด (สาขาสระบุรี)", "kind: memo (บันทึกข้อความ)",
                 "ขึ้นค่าแรง 357 -> 400 ตั้งแต่ 26/12 ทำงานดี ผ่านทดลองงาน"):
        assert fact in user, fact


def test_a_letter_keeps_its_recipient_and_enclosure(ai):
    ai(json.dumps({"subject": "แจ้งพนักงานลาออกจากงาน", "to": "เรียน ผู้อำนวยการสำนักงานประกันสังคมจังหวัดสระบุรี", "attachments": "แบบ สปส.6-09 จำนวน 1 ชุด",
                   "body": "ด้วย ...\n\nจึงเรียนมาเพื่อโปรดทราบ และดำเนินการต่อไป"}, ensure_ascii=False))
    out = doc_ai.draft({"doc_type": "letter", "summary": "แจ้งประกันสังคม นายตัวอย่าง ลาออก 30/11", "branch": "แก่งคอย"})
    assert out["to"] == "ผู้อำนวยการสำนักงานประกันสังคมจังหวัดสระบุรี" and out["attachments"] == "แบบ สปส.6-09 จำนวน 1 ชุด"


def test_the_letterhead_of_a_letter_is_the_one_chosen(ai):
    c = ai(json.dumps({"subject": "s", "to": "", "attachments": "", "body": "b"}))
    doc_ai.draft({"doc_type": "announcement", "summary": "หยุดปีใหม่", "branch": "แก่งคอย"})
    user = c.calls[0]["messages"][0]["content"][0]["text"]
    assert "(สาขาแก่งคอย)" in user and "employee:" not in user


@pytest.mark.parametrize("text", ["not json at all", "{\"subject\": \"x\"}", "[1, 2]", "{\"subject\": \"x\", \"body\": \"  \"}"])
def test_a_bad_answer_is_a_thai_error_and_nothing_is_saved(ai, db, text):  # noqa: F811
    ai(text)
    before = len(db.t["employee_documents"])
    with pytest.raises(dc.InvalidDocument, match="AI ตอบกลับมาในรูปแบบที่อ่านไม่ได้"):
        doc_ai.draft({"doc_type": "memo", "summary": "ขึ้นค่าแรง 357 -> 400", "employee_id": E1})
    assert len(db.t["employee_documents"]) == before


def test_a_fenced_answer_still_reads():
    assert doc_ai.parse_answer('```json\n{"subject": "ก", "to": "", "attachments": "", "body": "ข"}\n```', "memo")["body"] == "ข"


def test_refusals_cut_offs_failures_and_missing_setup_are_said_in_thai(ai, monkeypatch):
    ai("{}", stop="refusal")
    with pytest.raises(dc.InvalidDocument, match="AI ไม่ร่าง"):
        doc_ai.draft({"doc_type": "letter", "summary": "แจ้งลูกค้า"})
    ai("{}", stop="max_tokens")
    with pytest.raises(dc.InvalidDocument, match="ยาวเกินไป"):
        doc_ai.draft({"doc_type": "letter", "summary": "แจ้งลูกค้า"})
    ai(RuntimeError("network down"))
    with pytest.raises(dc.InvalidDocument, match="เรียก AI ไม่สำเร็จ"):
        doc_ai.draft({"doc_type": "letter", "summary": "แจ้งลูกค้า"})
    with pytest.raises(dc.InvalidDocument, match="หนังสือออก"):
        doc_ai.draft({"doc_type": "warning", "summary": "มาสาย"})
    with pytest.raises(dc.InvalidDocument, match="สรุปสั้น"):
        doc_ai.draft({"doc_type": "memo", "summary": " "})
    object.__setattr__(settings, "anthropic_api_key", "")
    with pytest.raises(dc.InvalidDocument, match="ANTHROPIC_API_KEY"):
        doc_ai.draft({"doc_type": "memo", "summary": "ขึ้นค่าแรง"})


def test_the_endpoint_returns_the_draft_to_the_form(ai, monkeypatch):
    from fastapi.testclient import TestClient
    from app.main import app
    ai(json.dumps({"subject": "ก", "to": "", "attachments": "", "body": "ข"}))
    for k, v in {"app_token": "tok", "supabase_url": "http://x", "supabase_service_key": "k"}.items():
        object.__setattr__(settings, k, v)
    pin = settings.hr_pin
    object.__setattr__(settings, "hr_pin", "4321")
    try:
        h = {"X-App-Token": "tok", "X-HR-Pin": "4321"}
        r = TestClient(app).post("/api/documents/ai-draft", headers=h, json={"doc_type": "announcement", "summary": "หยุดปีใหม่"})
        assert r.status_code == 200 and r.json() == {"subject": "ก", "to": "", "attachments": "", "body": "ข"}
        bad = TestClient(app).post("/api/documents/ai-draft", headers=h, json={"doc_type": "announcement", "summary": "x"})
        assert bad.status_code == 422 and "สรุปสั้น" in bad.json()["detail"]
    finally:
        object.__setattr__(settings, "hr_pin", pin)
