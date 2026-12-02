"""หนังสือออก / ประกาศ (schema_v108, owner 2 Dec 2026): papers not about one employee, their company-wide runs next to the per-branch SB / KK run."""
import re
import uuid
from datetime import date

import pytest

from app import documents as dc
from app import employees as em
from app import supabase
from tests.test_documents import E1, E2, Fake, memo, warning

TODAY = date(2026, 12, 2)
SCHEMA = (__import__("pathlib").Path(__file__).resolve().parent.parent / "schema_v108.sql").read_text(encoding="utf-8")


class RunFake(Fake):
    """The small fake, plus PostgREST's in.(...) filter and the unique indexes of schema_v108 (a taken number fails the write)."""

    def _eq(self, rows, params):
        rows = super()._eq(rows, params)
        for k, v in (params or {}).items():
            if isinstance(v, str) and v.startswith("in.("):
                allowed = v[4:-1].split(",")
                rows = [r for r in rows if str(r.get(k)) in allowed]
        return rows

    @staticmethod
    def run_key(r):
        if r.get("doc_seq") is None:
            return None
        if r["doc_type"] in ("letter", "announcement"):
            return ("company", r["doc_type"], r["doc_year"], r["doc_seq"])
        return ("branch", r["branch"], r["doc_year"], r["doc_seq"])

    def update(self, table, match, values):
        if table == "employee_documents" and "doc_seq" in values:
            for r in self._eq(self.t[table], match):
                key = self.run_key({**r, **values})
                if any(o is not r and self.run_key(o) == key for o in self.t[table]):
                    raise supabase.SupabaseError("duplicate key value violates unique constraint")
        return super().update(table, match, values)


@pytest.fixture
def db(monkeypatch):
    d = RunFake()
    for mod in (dc, em):
        for name in ("select", "select_all", "insert", "update", "delete"):
            monkeypatch.setattr(mod.supabase, name, getattr(d, name))
    monkeypatch.setattr(dc, "has_v24", lambda: True)
    monkeypatch.setattr(dc, "has_v108", lambda: True)
    monkeypatch.setattr(dc.loans, "has_v23", lambda: True)
    monkeypatch.setattr(em, "has_v21", lambda: True)
    monkeypatch.setattr(em, "today_th", lambda: TODAY)
    return d


def letter(**kw):
    return {"doc_type": "letter", "branch": "สระบุรี", "doc_date": "2026-12-01", "subject": "แจ้งปรับราคาน้ำแข็ง",
            "content": {"to": "ผู้จัดการร้านตัวอย่างการค้า", "attachments": "", "body": "ตามที่ ...\n\nจึงเรียนมาเพื่อโปรดทราบ"}, **kw}


def announcement(**kw):
    return {"doc_type": "announcement", "branch": "แก่งคอย", "doc_date": "2026-12-01", "subject": "กำหนดการทำงานช่วงปีใหม่",
            "content": {"body": "บริษัทฯ ขอแจ้ง ..."}, **kw}


# ------------------------------------------------------------------ pure
def test_the_three_kinds_of_number():
    assert dc.number_of("memo", "สระบุรี", 2569, 1) == "SB001/2569" and dc.number_of("warning", "แก่งคอย", 2569, 7) == "KK007/2569"
    assert dc.number_of("letter", "แก่งคอย", 2569, 1) == "สบ. 001/2569" and dc.number_of("letter", "สระบุรี", 2570, 12) == "สบ. 012/2570"
    assert dc.number_of("announcement", "สระบุรี", 2569, 3) == "3/2569"
    assert dc.run_filter("memo", "สระบุรี", 2569) == {"branch": "eq.สระบุรี", "doc_type": "in.(warning,memo)", "doc_year": "eq.2569"}
    assert dc.run_filter("letter", "แก่งคอย", 2569) == {"doc_type": "eq.letter", "doc_year": "eq.2569"}


def test_a_letter_needs_no_employee_but_a_letterhead_and_keeps_its_recipient():
    v = dc.clean_document(letter(), today=TODAY)
    assert "employee_id" not in v and v["branch"] == "สระบุรี" and v["loan_id"] is None and v["recipient"] == "ผู้จัดการร้านตัวอย่างการค้า"
    assert v["content"] == {"to": "ผู้จัดการร้านตัวอย่างการค้า", "attachments": "", "body": "ตามที่ ...\n\nจึงเรียนมาเพื่อโปรดทราบ"}
    a = dc.clean_document(announcement(), today=TODAY)
    assert a["content"] == {"body": "บริษัทฯ ขอแจ้ง ..."} and a["branch"] == "แก่งคอย" and "recipient" not in a
    with pytest.raises(dc.InvalidDocument, match="หัวกระดาษ"):
        dc.clean_document(letter(branch="ขอนแก่น"), today=TODAY)
    with pytest.raises(dc.InvalidDocument, match="เลือกพนักงาน"):           # a memo still needs its employee
        dc.clean_document({"doc_type": "memo"}, today=TODAY)


def test_the_migration_is_idempotent_and_keeps_the_branch_run():
    s = SCHEMA.lower()
    assert "alter column employee_id drop not null" in s and "add column if not exists recipient" in s
    assert "uq_employee_documents_branch_number on employee_documents (branch, doc_year, doc_seq)" in s
    assert re.search(r"uq_employee_documents_company_number on employee_documents \(doc_type, doc_year, doc_seq\)\s+where doc_seq is not null and doc_type in \('letter', 'announcement'\)", s)
    assert "drop index if exists uq_employee_documents_number" in s and "drop constraint if exists employee_documents_employee_kind_check" in s
    assert "enable row level security" in s and "create table" not in s          # no new table (employee_documents is already backed up)
    from app import backup
    assert "employee_documents" in backup.TABLES


# ------------------------------------------------------------------ the database calls
def test_letters_and_announcements_have_their_own_company_runs_and_memos_keep_theirs(db):
    m1 = dc.issue_document(dc.create_document(memo())["id"])
    l1 = dc.issue_document(dc.create_document(letter())["id"])
    l2 = dc.issue_document(dc.create_document(letter(branch="แก่งคอย"))["id"])        # the other letterhead: the same run
    a1 = dc.issue_document(dc.create_document(announcement())["id"])
    m2 = dc.issue_document(dc.create_document(warning())["id"])
    kk = dc.issue_document(dc.create_document(warning(employee_id=E2))["id"])
    assert (m1["number"], m2["number"], kk["number"]) == ("SB001/2569", "SB002/2569", "KK001/2569")   # letters in สระบุรี do not count in SB
    assert (l1["number"], l2["number"], a1["number"]) == ("สบ. 001/2569", "สบ. 002/2569", "1/2569")
    assert l2["render"]["letterhead"]["address"].startswith("เลขที่ 150") and l1["render"]["employee"] is None
    assert l1["employee"] == "ผู้จัดการร้านตัวอย่างการค้า" and a1["employee"] == "พนักงานทุกคน" and l1["company"] is True and l1["history"] == []


def test_each_run_restarts_with_the_buddhist_year(db):
    old = dc.issue_document(dc.create_document(letter(doc_date="2025-12-30"))["id"])
    new = dc.issue_document(dc.create_document(letter())["id"])
    a_old = dc.issue_document(dc.create_document(announcement(doc_date="2025-06-01"))["id"])
    a_new = dc.issue_document(dc.create_document(announcement())["id"])
    assert (old["number"], new["number"], a_old["number"], a_new["number"]) == ("สบ. 001/2568", "สบ. 001/2569", "1/2568", "1/2569")


def test_two_issued_at_the_same_moment_do_not_share_a_number(db, monkeypatch):
    rival = dc.create_document(letter())
    mine = dc.create_document(letter(subject="อีกฉบับ"))
    real = db.select_all
    raced = {"done": False}

    def racing_select(table, params=None):
        rows = real(table, params)
        if table == "employee_documents" and params and params.get("select") == "doc_seq" and not raced["done"]:
            raced["done"] = True                         # the other click numbers its letter between our read and our write
            for r in db.t["employee_documents"]:
                if r["id"] == rival["id"]:
                    r.update(status="issued", doc_year=2569, doc_seq=1, doc_number="สบ. 001/2569")
        return rows

    monkeypatch.setattr(dc.supabase, "select_all", racing_select)
    got = dc.issue_document(mine["id"])
    assert got["number"] == "สบ. 002/2569" and raced["done"]
    seqs = sorted(r["doc_seq"] for r in db.t["employee_documents"] if r.get("doc_seq"))
    assert seqs == [1, 2]


def test_an_issued_letter_is_frozen_and_a_draft_follows_its_letterhead(db, monkeypatch):
    d = dc.create_document(letter())
    moved = dc.update_document(d["id"], {"branch": "แก่งคอย", "content": {"to": "สำนักงานประกันสังคม", "attachments": "แบบ สปส.6-09", "body": "ด้วย ..."}})
    assert moved["render"]["letterhead"]["name"].endswith("(สาขาแก่งคอย)") and moved["content"]["attachments"] == "แบบ สปส.6-09"
    assert [r["recipient"] for r in db.t["employee_documents"] if r["id"] == d["id"]] == ["สำนักงานประกันสังคม"]
    issued = dc.issue_document(d["id"])
    monkeypatch.setitem(dc.LETTERHEADS, "แก่งคอย", {**dc.LETTERHEADS["แก่งคอย"], "address": "ที่อยู่ใหม่"})
    again = dc.get_document(d["id"])
    assert again["render"]["letterhead"]["address"].startswith("เลขที่ 150") and again["frozen"] is True and issued["number"] == "สบ. 001/2569"
    with pytest.raises(dc.InvalidDocument, match="แก้ไม่ได้"):
        dc.update_document(d["id"], {"subject": "x"})
    with pytest.raises(dc.InvalidDocument, match="เซ็นรับทราบ"):
        dc.acknowledge(d["id"], {"kind": "signed"})
    assert dc.cancel_document(d["id"], {"note": "ผิด"})["status"] == "cancelled"
    copy = dc.duplicate_document(d["id"])
    assert copy["status"] == "draft" and copy["number"] == "" and copy["content"]["to"] == "สำนักงานประกันสังคม" and copy["branch"] == "แก่งคอย"
    assert copy["employee_id"] is None


def test_an_incomplete_letter_or_announcement_is_not_issued(db):
    with pytest.raises(dc.InvalidDocument, match="เรื่อง"):
        dc.issue_document(dc.create_document(letter(subject=""))["id"])
    with pytest.raises(dc.InvalidDocument, match="เรียน"):
        dc.issue_document(dc.create_document(letter(content={"body": "x"}))["id"])
    with pytest.raises(dc.InvalidDocument, match="เนื้อหาของประกาศ"):
        dc.issue_document(dc.create_document(announcement(content={}))["id"])


def test_the_warning_count_ignores_letters_and_announcements(db):
    dc.issue_document(dc.create_document(warning())["id"])
    dc.issue_document(dc.create_document(letter())["id"])
    dc.issue_document(dc.create_document(announcement())["id"])
    assert dc.suggest(E1)["next_level"] == 2 and len(dc.suggest(E1)["warnings"]) == 1
    w = dc.create_document(warning())
    assert [h["number"] for h in w["history"]] == ["SB001/2569"]
    listed = dc.list_documents()["documents"]
    assert sorted(x["doc_type"] for x in listed) == ["announcement", "letter", "warning", "warning"]
    assert [x["doc_type"] for x in dc.list_documents(employee_id=E1)["documents"]] == ["warning", "warning"]


def test_without_schema_v108_only_the_old_kinds_work(db, monkeypatch):
    monkeypatch.setattr(dc, "has_v108", lambda: False)
    with pytest.raises(dc.InvalidDocument, match="schema_v108"):
        dc.create_document(letter())
    assert dc.create_document(memo())["status"] == "draft"
    assert dc.options()["company_ready"] is False


def test_the_options_tell_the_page_about_the_new_kinds(db):
    o = dc.options()
    assert o["types"]["letter"] == "หนังสือออก" and o["types"]["announcement"] == "ประกาศ" and o["company_types"] == ["letter", "announcement"]
    assert o["branches"] == ["สระบุรี", "แก่งคอย"] and o["company_ready"] is True and o["ai"] is False


def test_permissions_are_unchanged_for_the_new_endpoints():
    from fastapi.testclient import TestClient
    from app.config import settings
    from app.main import app
    saved = {k: getattr(settings, k) for k in ("app_token", "supabase_url", "supabase_service_key", "hr_pin")}
    for k, v in {"app_token": "tok", "supabase_url": "http://x", "supabase_service_key": "k", "hr_pin": "4321"}.items():
        object.__setattr__(settings, k, v)
    try:
        c = TestClient(app)
        h = {"X-App-Token": "tok"}
        doc = str(uuid.uuid4())
        assert c.get(f"/api/documents/{doc}/file.xlsx", headers=h).status_code == 423
        assert c.post("/api/documents/ai-draft", headers=h, json={"doc_type": "memo", "summary": "ขึ้นค่าแรง"}).status_code == 423
        assert c.post("/api/documents", headers={**h, "X-HR-Pin": "0000"}, json=letter()).status_code == 423
        assert c.get(f"/api/documents/{doc}/file.xlsx").status_code == 403
        assert c.post("/api/documents/ai-draft", json={}).status_code == 403
    finally:
        for k, v in saved.items():
            object.__setattr__(settings, k, v)


def test_no_emoji_in_the_changed_page_scripts():
    from pathlib import Path
    root = Path(__file__).resolve().parent.parent
    emoji = re.compile("[\U0001F000-\U0001FAFF☀-➿⬀-⯿️]")
    for f in ("static/documents.js", "app/doc_excel.py", "app/doc_ai.py", "app/doc_examples.py", "app/documents.py"):
        hits = emoji.findall((root / f).read_text(encoding="utf-8"))
        assert not hits, (f, hits)
    page = (root / "static/index.html").read_text(encoding="utf-8")            # the page keeps its plain marks (the theme toggle); no pictures
    assert not re.findall("[\U0001F000-\U0001FAFF]", page)
    docs = page[page.index('<section id="documentsView"'):page.index('<section id="loansView"')]
    assert not emoji.findall(docs)


def test_two_clicks_on_issue_for_the_same_draft_number_it_once(db, monkeypatch):
    """The other tab issued this very paper between our draft check and our write: ours changes nothing and says so (no second number, no gap)."""
    mine = dc.create_document(letter())
    real = db.select_all
    raced = {"done": False}

    def racing_select(table, params=None):
        rows = real(table, params)
        if table == "employee_documents" and params and params.get("select") == "doc_seq" and not raced["done"]:
            raced["done"] = True
            for r in db.t["employee_documents"]:
                if r["id"] == mine["id"]:
                    r.update(status="issued", doc_year=2569, doc_seq=1, doc_number="สบ. 001/2569")
        return rows

    monkeypatch.setattr(dc.supabase, "select_all", racing_select)
    with pytest.raises(dc.InvalidDocument, match="ออกเอกสารไปแล้ว"):
        dc.issue_document(mine["id"])
    row = next(r for r in db.t["employee_documents"] if r["id"] == mine["id"])
    assert (row["doc_seq"], row["doc_number"]) == (1, "สบ. 001/2569")
