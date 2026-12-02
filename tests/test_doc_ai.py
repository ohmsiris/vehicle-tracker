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
                   "body": "บริษัท สระบุรีวารีเทพ จำกัด (สาขาสระบุรี) ขอเสนอพิจารณา ...\n\nรายชื่อพนักงาน\n1. นายจรูญ มินฉิมพลี (SB-FR001) จากอัตรา 357.00 บาท/วัน เป็น 400.00 บาท/วัน",
                   "kind": "memo", "employee_code": "SB-FR001",                     # no kind / code in the answer: the memo's own employee
                   "employee": {"id": E1, "code": "SB-FR001", "display_name": "นายจรูญ มินฉิมพลี", "branch": "สระบุรี", "left": False},
                   "employee_unsure": False, "assumptions": ["เนื้อหายังมีช่องว่างให้เติม (… / XX) — เติมให้ครบก่อนออกเอกสาร"]}   # the "..." left in the body is pointed out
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
    for fact in ("employee of this paper: นายจรูญ มินฉิมพลี (SB-FR001)", "position ช่าง", "branch สาขาสระบุรี", "current daily rate 357.00 บาท/วัน",
                 f"today: {TODAY.day} ธันวาคม 2569", "letterhead of this paper: บริษัท สระบุรีวารีเทพ จำกัด (สาขาสระบุรี)",
                 "paper the owner started on: memo (บันทึกข้อความ)", "next pay period starts (the default effective date): 26 ธันวาคม 2569",
                 "employees the note names: nobody else by name, nickname or code -- the paper is about its own employee above", "ขึ้นค่าแรง 357 -> 400 ตั้งแต่ 26/12 ทำงานดี ผ่านทดลองงาน"):
        assert fact in user, fact
    assert "none found" not in user                                             # no "ไม่พบพนักงาน" for the memo's own employee (review 6)


def test_a_letter_keeps_its_recipient_and_enclosure(ai):
    ai(json.dumps({"subject": "แจ้งพนักงานลาออกจากงาน", "to": "เรียน ผู้อำนวยการสำนักงานประกันสังคมจังหวัดสระบุรี", "attachments": "แบบ สปส.6-09 จำนวน 1 ชุด",
                   "body": "ด้วย ...\n\nจึงเรียนมาเพื่อโปรดทราบ และดำเนินการต่อไป"}, ensure_ascii=False))
    out = doc_ai.draft({"doc_type": "letter", "summary": "แจ้งประกันสังคม นายตัวอย่าง ลาออก 30/11", "branch": "แก่งคอย"})
    assert out["to"] == "ผู้อำนวยการสำนักงานประกันสังคมจังหวัดสระบุรี" and out["attachments"] == "แบบ สปส.6-09 จำนวน 1 ชุด"


def test_the_letterhead_of_a_letter_is_the_one_chosen(ai):
    c = ai(json.dumps({"subject": "s", "to": "", "attachments": "", "body": "b"}))
    doc_ai.draft({"doc_type": "announcement", "summary": "หยุดปีใหม่", "branch": "แก่งคอย"})
    user = c.calls[0]["messages"][0]["content"][0]["text"]
    assert "(สาขาแก่งคอย)" in user and "employee of this paper" not in user and "employees the note names: none found" in user


@pytest.mark.parametrize("text", ["not json at all", "{\"subject\": \"x\"}", "[1, 2]", "{\"subject\": \"x\", \"body\": \"  \"}",
                                  "{\"kind\": \"memo\", \"employee_code\": \"SB-FR009\", \"assumptions\": []}", "{\"subject\": 1, \"body\": \"x\"}"])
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
        assert r.status_code == 200 and r.json() == {"subject": "ก", "to": "", "attachments": "", "body": "ข", "kind": "announcement", "employee_code": "",
                                                     "employee": None, "employee_unsure": False, "assumptions": []}
        bad = TestClient(app).post("/api/documents/ai-draft", headers=h, json={"doc_type": "announcement", "summary": "x"})
        assert bad.status_code == 422 and "สรุปสั้น" in bad.json()["detail"]
    finally:
        object.__setattr__(settings, "hr_pin", pin)



# ------------------------------------------------------------------ context: who the note names, the right paper, no blanks (owner, 2 Dec 2026)
SAO = "44444444-4444-4444-4444-444444444444"
PEOPLE = [
    {"id": E1, "code": "SB-FR001", "prefix": "นาย", "full_name": "จรูญ มินฉิมพลี", "nickname": "รูญ", "branch": "สระบุรี", "position": "ช่าง", "status": "active"},
    {"id": SAO, "code": "SB-FR009", "prefix": "นาง", "full_name": "เสาวคนธ์ วังกิ่ง", "nickname": "ต้น", "branch": "สระบุรี", "position": "หัวหน้างาน",
     "status": "active", "start_date": "2022-01-10", "pay_group": "company"},
    {"id": "55555555-5555-5555-5555-555555555555", "code": "SB-KK003", "prefix": "นาย", "full_name": "สมชาย เพชรจันทร์", "nickname": "ดี", "branch": "แก่งคอย",
     "position": "พนักงานขับรถหน้าโรง", "status": "active"},
    {"id": "66666666-6666-6666-6666-666666666666", "code": "SB-PD010", "prefix": "นาย", "full_name": "สมชาย ใจดี", "nickname": "", "branch": "สระบุรี",
     "position": "พนักงานขับรถสาย", "status": "active"},
    {"id": "77777777-7777-7777-7777-777777777777", "code": "SB-KK010", "prefix": "นาย", "full_name": "ใหญ่( Mr. TUN LIN )", "nickname": "", "branch": "แก่งคอย",
     "position": "ช่าง", "status": "active"},
    {"id": "88888888-8888-8888-8888-888888888888", "code": "SB-PD020", "prefix": "นางสาว", "full_name": "มาลี ศรีสุข", "nickname": "", "branch": "สระบุรี",
     "position": "เสมียน", "status": "resigned", "end_date": "2026-10-31"},
]
OWNER_NOTE = "ปรับเงินเดือนให้ เสาวคนธ์เป็น 450 บาท"


def found(note, people=PEOPLE):
    return [(m["said"], m["how"], [c["code"] for c in m["candidates"]]) for m in doc_ai.match_people(note, people)]


@pytest.mark.parametrize("note, want", [
    (OWNER_NOTE, [("เสาวคนธ์", "first name", ["SB-FR009"])]),                                  # the owner's note, no space after the name
    ("ขึ้นค่าแรง นางเสาวคนธ์ วังกิ่ง 400", [("เสาวคนธ์ วังกิ่ง", "full name", ["SB-FR009"])]),       # prefix + full name: once, not twice
    ("คุณ เสาวคนธ์  วังกิ่ง ทำงานดี", [("เสาวคนธ์ วังกิ่ง", "full name", ["SB-FR009"])]),         # spaces anywhere
    ("พี่ต้นเป็นหัวหน้ากะ", [("ต้น", "nickname", ["SB-FR009"])]),                                  # a nickname after a prefix
    ("ทำงานดี ตั้งแต่ต้นเดือน หลอดใหญ่", []),                                                       # "ดี" "ต้น" "ใหญ่" inside other words: nobody
    ("ขึ้นค่าแรง SB-FR009 เป็น 400", [("SB-FR009", "code", ["SB-FR009"])]),
    ("ขึ้นค่าแรง FR009 เป็น 400", [("FR009", "code", ["SB-FR009"])]),
    ("ขึ้นค่าแรง fr9 เป็น 400", [("fr9", "code", ["SB-FR009"])]),
    ("sb-fr-9 กับ เสาวคนธ์ คนเดียวกัน", [("sb-fr-9", "code", ["SB-FR009"])]),                       # the code and the name of one person: once
    ("สมชายย้ายไปสาขาแก่งคอย", [("สมชาย", "first name", ["SB-KK003", "SB-PD010"])]),              # two สมชาย: both, the answer says which
    ("นายสมชาย ใจดี ขึ้นค่าแรง", [("สมชาย ใจดี", "full name", ["SB-PD010"])]),                     # the full name settles it
    ("น.ส.มาลี ขอหนังสือรับรอง", [("มาลี", "first name", ["SB-PD020"])]),                          # left in October: still found
    ("ขึ้นค่าแรง ประยุทธ 400", []),                                                                 # nobody by that name
])
def test_the_people_a_note_names(note, want):
    assert found(note) == want


def test_people_who_left_long_ago_are_not_candidates(db):  # noqa: F811
    db.t["employees"] = [dict(PEOPLE[1]), {**PEOPLE[5], "end_date": "2025-01-31"}, dict(PEOPLE[5], id="99999999-9999-9999-9999-999999999999", code="SB-PD021")]
    ids = sorted(p["code"] for p in doc_ai.load_people(TODAY))
    assert ids == ["SB-FR009", "SB-PD021"]
    assert set(doc_ai.load_people(TODAY)[0]) == {"id", "code", "prefix", "full_name", "nickname", "branch", "position", "status", "start_date", "end_date",
                                                 "pay_group", "probation_end"}                 # nothing else of the record goes to the AI


def test_the_next_pay_period_is_the_default_effective_date():
    from datetime import date
    assert doc_ai.next_period_start(date(2026, 12, 2)) == date(2026, 12, 26)
    assert doc_ai.next_period_start(date(2026, 12, 25)) == date(2026, 12, 26)
    assert doc_ai.next_period_start(date(2026, 12, 26)) == date(2027, 1, 26)
    assert doc_ai.next_period_start(date(2027, 2, 10)) == date(2027, 2, 26)


@pytest.fixture
def staff(db):  # noqa: F811
    db.t["employees"] = [dict(p) for p in PEOPLE]
    db.t["employee_rates"] += [{"id": "r9", "employee_id": SAO, "daily_rate": 350, "effective_from": "2026-01-01"},
                               {"id": "r10", "employee_id": SAO, "daily_rate": 330, "effective_from": "2025-01-01"}]
    return db


MEMO_ANSWER = {"kind": "memo", "employee_code": "SB-FR009", "subject": "ขอปรับขึ้นค่าแรงรายวัน นางเสาวคนธ์ วังกิ่ง (SB-FR009)", "to": "เรียน นางเสาวคนธ์",
               "attachments": "", "body": "บริษัท สระบุรีวารีเทพ จำกัด (สาขาสระบุรี) ขอเสนอพิจารณาปรับอัตราค่าจ้างพนักงาน\n\nรายชื่อพนักงาน\n"
               "1. นางเสาวคนธ์ วังกิ่ง (SB-FR009) จากอัตรา 350.00 บาท/วัน เป็น 450.00 บาท/วัน\n\nทั้งนี้ ขอให้มีผลการปรับอัตราค่าจ้างตั้งแต่วันที่ 26 ธันวาคม 2569 เป็นต้นไป",
               "assumptions": ["ให้มีผล 26 ธันวาคม 2569 (ต้นงวดเงินเดือนถัดไป)", "อ่าน “เงินเดือน 450 บาท” เป็นค่าแรงรายวัน 450.00 บาท/วัน", "เหตุผลเขียนให้เอง"]}


@pytest.mark.parametrize("kind", ["letter", "announcement", "memo"])
def test_the_people_named_come_with_their_facts_on_every_kind_of_paper(ai, staff, kind):
    c = ai(json.dumps(MEMO_ANSWER, ensure_ascii=False))
    doc_ai.draft({"doc_type": kind, "summary": OWNER_NOTE, **({"employee_id": E1} if kind == "memo" else {"branch": "สระบุรี"})})
    user = c.calls[0]["messages"][0]["content"][0]["text"]
    assert f"paper the owner started on: {kind}" in user and "next pay period starts (the default effective date): 26 ธันวาคม 2569" in user
    assert ('- "เสาวคนธ์" (first name): 1 match\n  นางเสาวคนธ์ วังกิ่ง (SB-FR009), branch สาขาสระบุรี, position หัวหน้างาน, current daily rate 350.00 บาท/วัน, '
            "nickname ต้น, started 10 มกราคม 2565") in user
    assert ("employee of this paper: นายจรูญ มินฉิมพลี (SB-FR001)" in user) == (kind == "memo")


def test_a_pay_change_typed_on_a_letter_comes_back_as_a_memo_for_that_employee(ai, staff):
    """The owner's first try: "ปรับเงินเดือนให้ เสาวคนธ์เป็น 450 บาท" on a หนังสือออก."""
    ai(json.dumps(MEMO_ANSWER, ensure_ascii=False))
    before = {k: [dict(r) for r in v] for k, v in staff.t.items()}
    out = doc_ai.draft({"doc_type": "letter", "summary": OWNER_NOTE, "branch": "สระบุรี"})
    assert out["kind"] == "memo" and out["employee_code"] == "SB-FR009" and out["to"] == "" and out["attachments"] == ""      # no เรียน the employee
    assert out["employee"] == {"id": SAO, "code": "SB-FR009", "display_name": "นางเสาวคนธ์ วังกิ่ง", "branch": "สระบุรี", "left": False}
    assert out["assumptions"] == MEMO_ANSWER["assumptions"] and "350.00 บาท/วัน เป็น 450.00 บาท/วัน" in out["body"]
    assert staff.t == before                                                        # nothing saved, nothing issued


def test_an_answer_naming_nobody_is_given_the_person_its_own_paper_names(ai, staff):
    ai(json.dumps({**MEMO_ANSWER, "employee_code": ""}, ensure_ascii=False))       # the code is not in employee_code but in the paper it wrote
    out = doc_ai.draft({"doc_type": "letter", "summary": OWNER_NOTE})
    assert out["employee"]["code"] == "SB-FR009" and out["employee_unsure"] is False
    ai(json.dumps({**MEMO_ANSWER, "employee_code": ""}, ensure_ascii=False))       # two สมชาย, the paper names her: not a สมชาย
    out = doc_ai.draft({"doc_type": "letter", "summary": "ขึ้นค่าแรง สมชาย 400"})
    assert out["kind"] == "memo" and out["employee"] is None and out["employee_code"] == "" and out["employee_unsure"] is True


NOBODY_MEMO = {"kind": "memo", "employee_code": "", "subject": "ขอปรับขึ้นค่าแรงรายวัน", "to": "", "attachments": "",
               "body": "บริษัท สระบุรีวารีเทพ จำกัด (สาขาสระบุรี) ขอเสนอพิจารณาปรับอัตราค่าจ้างพนักงาน", "assumptions": ["มีสมชาย 2 คน — เลือกพนักงานเอง"]}


def test_the_ais_deliberate_no_employee_is_kept(ai, staff):
    """Review 2: the server used to put an employee back in when the AI said "" on purpose."""
    # A: on นายจรูญ's memo the note is about one of two สมชาย, neither is จรูญ: not written into จรูญ's memo as if about him
    ai(json.dumps(NOBODY_MEMO, ensure_ascii=False))
    out = doc_ai.draft({"doc_type": "memo", "summary": "ขึ้นค่าแรง สมชาย 400", "employee_id": E1})
    assert (out["kind"], out["employee"], out["employee_code"], out["employee_unsure"]) == ("memo", None, "", True)
    # B: on a letter, the only person found is not the one the AI wrote about ("ช่างคนใหม่"): no button for him
    ai(json.dumps({**NOBODY_MEMO, "assumptions": ["ไม่พบพนักงานที่ระบุ"]}, ensure_ascii=False))
    out = doc_ai.draft({"doc_type": "letter", "summary": "ขึ้นค่าแรง ช่างคนใหม่ 400 บาท นายสมชาย ใจดี แนะนำมา"})
    assert out["employee"] is None and out["employee_unsure"] is True and out["assumptions"] == ["ไม่พบพนักงานที่ระบุ"]
    # the memo's own employee still fills in when the note names nobody else (or only him)
    for note in ("ขึ้นค่าแรง 357 -> 400 ตั้งแต่ 26/12", "ขึ้นค่าแรง นายจรูญ 400"):
        ai(json.dumps(NOBODY_MEMO, ensure_ascii=False))
        out = doc_ai.draft({"doc_type": "memo", "summary": note, "employee_id": E1})
        assert out["employee"]["code"] == "SB-FR001" and out["employee_unsure"] is False, note
    # a letter that stays a letter is about nobody, and nobody is missing
    ai(json.dumps({**NOBODY_MEMO, "kind": "letter"}, ensure_ascii=False))
    assert doc_ai.draft({"doc_type": "letter", "summary": "แจ้งร้านปรับราคา"})["employee_unsure"] is False


def test_a_code_written_another_way_is_the_person_without_a_false_warning():
    out = doc_ai.parse_answer(json.dumps({**MEMO_ANSWER, "employee_code": "FR009"}, ensure_ascii=False), "letter", [PEOPLE[1]])
    assert out["employee_code"] == "SB-FR009" and out["employee"]["id"] == SAO and out["assumptions"] == MEMO_ANSWER["assumptions"]
    fr9 = doc_ai.parse_answer(json.dumps({**MEMO_ANSWER, "employee_code": "fr-9"}, ensure_ascii=False), "letter", [PEOPLE[1]])
    assert fr9["employee_code"] == "SB-FR009"


# live first names / nicknames that are everyday words (review of the live list, 2 Dec 2026), on people made up for the test
WORDY = [{"id": f"w{i}", "code": f"SB-KK{100 + i}", "prefix": "นาย", "full_name": f"{n} ทดสอบ", "nickname": "", "branch": "แก่งคอย", "position": "ช่าง",
          "status": "active"} for i, n in enumerate(["หนึ่ง", "สำเนา", "ประสงค์", "ชำนาญ", "สะอาด", "วินัย", "ตีห้า", "อำนาจ", "ปริญญา", "เม", "รวม", "ชาย",
                                                       "ใหญ่", "ธนวัฒน์"])]
WORDY.append({"id": "w99", "code": "SB-FR099", "prefix": "นาย", "full_name": "สมบัติ ใจดี", "nickname": "สม", "branch": "สระบุรี", "position": "ช่าง", "status": "active"})


@pytest.mark.parametrize("note", [
    "แจ้งร้านตัวอย่างการค้า ส่งสำเนาใบกำกับภาษีจำนวนหนึ่งชุด", "บริษัทมีความประสงค์จะปรับราคาน้ำแข็ง", "ประกาศ ให้ทุกคนช่วยรักษาความสะอาดในโรงงาน",
    "ประกาศ เรื่องระเบียบวินัย ห้ามดื่มสุรา", "ประกาศ เรื่องระเบียบ วินัย ห้ามดื่มสุรา", "เข้างานตีห้า ทุกวัน", "ผู้มีอำนาจลงนาม", "สำเนาปริญญาบัตร",
    "ประกาศวันหยุด สงกรานต์ 13-15 เม.ย.", "เงินช่วยเหลือ รวม 5,000 บาท", "รับสมัครพนักงาน ชาย-หญิง", "แจ้งคุณสมบัติผู้สมัคร", "พี่ชาย ไม่สบาย",
    "น้องชายของพนักงานขอเข้าทำงาน", "ถุง ใหญ่ ขึ้นราคา 5 บาท", "น้ำแข็งหลอดใหญ่", "แจ้งสาขาแก่งคอย KK 2 คน", "มีความชำนาญ",
])
def test_everyday_words_are_not_people(note):
    """Review 1: these named someone (and the AI was given his rate)."""
    assert found(note, WORDY) == []


@pytest.mark.parametrize("note, want", [
    ("ขึ้นค่าแรง ธนวัฒน์ 400 มีความชำนาญ", [("ธนวัฒน์", "first name", ["SB-KK113"])]),             # the real name, not the word
    ("ขึ้นค่าแรงธนวัฒน์400", [("ธนวัฒน์", "first name", ["SB-KK113"])]),                             # glued to a lead word and a figure
    ("นายวินัย ขาดงาน 2 วัน", [("วินัย", "first name", ["SB-KK105"])]),                              # a word-name after a prefix
    ("คุณหนึ่ง ย้ายไปสระบุรี", [("หนึ่ง", "first name", ["SB-KK100"])]),
    ("นายชาย ขึ้นค่าแรง", [("ชาย", "first name", ["SB-KK111"])]),
    ("คุณสม ย้ายสาขา", [("สม", "nickname", ["SB-FR099"])]),
    ("ขึ้นค่าแรง ชำนาญ ทดสอบ 400", [("ชำนาญ ทดสอบ", "full name", ["SB-KK103"])]),                   # the full name always counts
    ("kk100 ขึ้นค่าแรง", [("kk100", "code", ["SB-KK100"])]),
])
def test_word_names_still_count_with_a_prefix_a_full_name_or_a_code(note, want):
    assert found(note, WORDY) == want


def test_the_prompt_forbids_blanks_and_carries_the_defaults():
    system = doc_ai.system_prompt()
    for rule in ("NO PLACEHOLDERS. Never write \"…\", \"...\", \"XX\"", "the start of the next pay period, given in the facts (pay periods run from the 26th to the 25th)",
                 "\"เงินเดือน 450 บาท\" = 450.00 บาท/วัน", "Never a letter addressed to the employee", "NOT from the paper the owner happened to start on",
                 "When one name has several candidates", "never make up a code, a position or a rate", "never a date copied from these instructions", "say in assumptions that the reasons were assumed",
                 "Never invent money figures, dates, names or prices"):
        assert rule in system, rule
    rules = system[:system.index("THE OWNER'S REAL MEMOS")]
    assert rules.count("...") == 1 and rules.count("…") == 1                       # only inside the rule that forbids them
    assert "26 ธันวาคม 2569" not in rules           # today's default: from 26 Dec the AI would copy a stale date (review 5); the facts give it
    schema = doc_ai.ANSWER_SCHEMA
    assert set(schema["required"]) == {"kind", "employee_code", "subject", "to", "attachments", "body", "assumptions"}
    assert schema["properties"]["kind"]["enum"] == ["memo", "warning", "letter", "announcement"] and schema["properties"]["assumptions"]["type"] == "array"


def test_parse_answer_reads_the_new_fields():
    sao = PEOPLE[1]
    out = doc_ai.parse_answer(json.dumps(MEMO_ANSWER, ensure_ascii=False), "letter", [sao])
    assert (out["kind"], out["employee_code"], out["employee"]["id"], out["to"]) == ("memo", "SB-FR009", SAO, "")
    # a kind it does not know -> the paper's own; assumptions as one string -> lines; a code that is nobody found -> dropped, said in Thai
    odd = doc_ai.parse_answer(json.dumps({"kind": "fax", "employee_code": "SB-XX999", "subject": "ก", "to": "เรียน ร้านเอ", "attachments": "",
                                          "body": "ข", "assumptions": "- วันที่สมมติ\n2. เหตุผลสมมติ\n"}, ensure_ascii=False), "letter", [sao])
    assert (odd["kind"], odd["to"], odd["employee"], odd["employee_code"]) == ("letter", "ร้านเอ", None, "")
    assert odd["assumptions"] == ["วันที่สมมติ", "เหตุผลสมมติ"]
    lost = doc_ai.parse_answer(json.dumps({**MEMO_ANSWER, "employee_code": "SB-XX999", "assumptions": None}, ensure_ascii=False), "memo", [sao])
    assert lost["employee"] is None and lost["employee_code"] == "" and lost["assumptions"] == ["AI ระบุรหัสพนักงาน SB-XX999 ซึ่งไม่ตรงกับคนที่พบในสรุป — ตรวจชื่อพนักงานอีกครั้ง"]
    # a blank left in the paper is pointed out, whatever the prompt said
    blank = doc_ai.parse_answer(json.dumps({**MEMO_ANSWER, "body": "จากอัตรา XX บาท/วัน", "assumptions": []}), "memo", [sao])
    assert blank["assumptions"] == ["เนื้อหายังมีช่องว่างให้เติม (… / XX) — เติมให้ครบก่อนออกเอกสาร"]
    assert doc_ai.parse_answer(json.dumps({**MEMO_ANSWER, "assumptions": []}), "memo", [sao])["assumptions"] == []
    with pytest.raises(dc.InvalidDocument, match="AI ตอบกลับมาในรูปแบบที่อ่านไม่ได้"):
        doc_ai.parse_answer('{"kind": "memo", "employee_code": "SB-FR009", "subject": "ก", "body": ', "memo", [sao])
