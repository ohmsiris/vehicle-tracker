"""กล่องรับไฟล์: papers that arrive on their own (owner, 27 Dec 2026). "Some months the ใบเตือน / ใบลาออก / ใบสมัคร and the time sheets
come separate from the month-end summary, some months together": a file with no money pages is still never booked (stored), but it now
opens on ตรวจเอกสาร, each page beside its picture, and its staff matters are recorded there by their own buttons.

Fakes only: the model's answers are made up (no network), supabase is a dict in memory -- never the live database."""
import json
from datetime import date

import pytest

from app import employees, inbox, inbox_ai, inbox_hr, loans, rates, supabase
from tests.test_inbox_ai import VEH, page
from tests.test_inbox_hr import DB, FID, HrClient, ai_item, ai_on, uid

TODAY = date(2026, 12, 27)
PEOPLE = [
    {"id": uid(1), "code": "SB-FR086", "prefix": "นาย", "full_name": "มะเมีย", "nickname": "", "branch": "สระบุรี", "position": "ผลิต", "status": "active",
     "start_date": "2025-01-01"},
    {"id": uid(2), "code": "SB-FR029", "prefix": "นาย", "full_name": "แทะจอ", "nickname": "", "branch": "สระบุรี", "position": "ผลิต", "status": "active",
     "start_date": "2024-01-01"},
]


def hr_reads():
    """The owner's scan in small: a warning letter and a resignation, nothing to book."""
    return [{**page("memo", title="หนังสือเตือน", date_from="2026-12-08", summary="หนังสือเตือน 8 ธ.ค. 69: มะเมีย (SB-FR086) ขึ้นน้ำแข็งเกิน หักเงิน 6,000",
                    person="มะเมีย (SB-FR086)", employee_codes=["SB-FR086"]), "n": 1},
            {**page("memo", title="หนังสือลาออก", date_from="2026-12-25", summary="หนังสือลาออก แทะจอ SB-FR029 วันสุดท้าย 25/12/69",
                    person="แทะจอ (SB-FR029)", employee_codes=["SB-FR029"]), "n": 2}]


ANSWER = [
    ai_item(page=1, kind="warning", employee_code="SB-FR086", employee_name="มะเมีย", summary="ขึ้นน้ำแข็งเกินให้ลูกค้า หักเงิน 6,000",
            doc_date="2026-12-08", offence="ขึ้นน้ำแข็งเกินให้ลูกค้า", punishment="หักเงิน 6,000 บาท", penalty_amount=6000),
    ai_item(page=2, kind="resign", employee_code="SB-FR029", employee_name="แทะจอ", summary="ลาออก", end_date="2026-12-25"),
]


@pytest.fixture
def offline(monkeypatch):
    monkeypatch.setattr(supabase, "configured", lambda: False)
    monkeypatch.setattr(inbox_ai, "_vehicles", lambda: VEH)


@pytest.fixture
def db(monkeypatch):
    d = DB(employees=[dict(p) for p in PEOPLE], employee_loans=[], employee_documents=[], employee_rates=[], employee_pay_rules=[],
           hr_suggestions=[], inbox_files=[], drivers=[], employee_role_changes=[], employee_loan_entries=[])
    for name in ("select", "select_all", "insert", "update", "delete"):
        monkeypatch.setattr(supabase, name, getattr(d, name))
    monkeypatch.setattr(supabase, "configured", lambda: True)
    monkeypatch.setattr(inbox_ai, "_vehicles", lambda: VEH)
    monkeypatch.setattr(employees, "today_th", lambda: TODAY)
    monkeypatch.setattr(employees, "sync_driver", lambda row: None)
    for mod in (employees, loans, rates):
        monkeypatch.setitem(mod._probe, "at", 1e18)
        monkeypatch.setitem(mod._probe, "ok", True)
    return d


def stored(db, preview):
    row = {"id": FID, "file_name": "Adobe Scan 27 Dec 2569 BE.pdf", "kind": "scan", "storage_path": f"inbox/{FID}.pdf", "mime_type": "application/pdf",
           "batches": [], "choices": {}, "sha256": "s1", "ai_usage": {"model": "m", "calls": 2, "input_tokens": 1, "output_tokens": 1},
           **{k: v for k, v in inbox.file_values("scan", json.loads(json.dumps(preview)), None).items() if k != "ai_usage"}}
    db.t["inbox_files"] = [row]
    return row


# ------------------------------------------------------------------ the file is kept, never booked, and opens on the check page
def test_a_file_of_only_staff_papers_is_stored_and_opens_on_the_check_page(offline):
    pv = inbox_ai.from_pages(hr_reads(), "Adobe Scan 27 Dec 2569 BE.pdf", {})
    assert pv["store_only"] is True and not pv.get("batches") and not pv.get("acc_docs_batch")      # nothing of it can be booked
    assert pv["papers"] is True and pv["month"] == "2026-12"
    assert inbox.status_of(pv) == "stored" and inbox.checkable(pv) is True


def test_a_stored_file_with_no_staff_paper_keeps_the_dialog(offline):
    pv = inbox_ai.from_pages([{**page("payslip", title="สลิปเงินเดือน", date_from="2026-12-25"), "n": 1}], "slip.pdf", {})
    assert pv["store_only"] is True and not pv.get("papers") and inbox.checkable(pv) is False


def test_an_expense_paper_is_not_called_papers(offline, monkeypatch):
    from tests.test_inbox_ai import MID_PAGES
    monkeypatch.setattr(inbox_ai, "_cash_fuel_lines", lambda m, b, h: [])
    monkeypatch.setattr(inbox_ai, "_earlier_docs", lambda *a: [])
    pv = inbox_ai.from_pages([{**p, "n": i} for i, p in enumerate(json.loads(json.dumps(MID_PAGES)), 1)], "x.pdf", {})
    assert pv.get("acc_docs_batch") and not pv.get("papers")


def test_a_paid_read_keeps_the_page_pictures_and_reads_the_staff_matters(db, monkeypatch):
    ai_on()
    c = HrClient(ANSWER, pages=[{k: v for k, v in r.items() if k != "n"} for r in hr_reads()])
    monkeypatch.setattr(inbox_ai, "_client", lambda: c)
    monkeypatch.setattr(inbox_ai, "page_images", lambda name, data: [b"jpg1", b"jpg2"])
    from app import acc_docs
    kept = {}
    monkeypatch.setattr(acc_docs, "store_page_images", lambda prefix, imgs: kept.update(imgs) or {n: f"accdocs/{prefix}/p{n}.jpg" for n in imgs})
    pv = inbox_ai.run({"id": FID, "file_name": "Adobe Scan 27 Dec 2569 BE.pdf"}, b"%PDF-")
    assert kept == {1: b"jpg1", 2: b"jpg2"} and pv["ai_images"] == {1: f"accdocs/inbox/{FID}/p1.jpg", 2: f"accdocs/inbox/{FID}/p2.jpg"}
    assert [(it["kind"], it["employee_code"], it["status"]) for it in pv["hr_items"]] == [
        ("warning", "SB-FR086", "pending"), ("resign", "SB-FR029", "pending")]
    assert c.hr_calls == 1 and pv["store_only"] is True


# ------------------------------------------------------------------ recorded by its own buttons, the file stays "stored"
@pytest.fixture
def read(db, monkeypatch):
    c = HrClient(ANSWER)
    monkeypatch.setattr(inbox_ai, "_client", lambda: c)
    pv = inbox_ai.from_pages(hr_reads(), "Adobe Scan 27 Dec 2569 BE.pdf", {})
    items, _ = inbox_hr.read_items(pv)
    return stored(db, {**pv, "hr_items": items})


def test_the_check_page_gets_the_staff_matters_of_a_papers_file(read):
    out = inbox.get(FID, True, "ok")
    assert out["status"] == "stored" and out["check"] is True
    got = {it["kind"]: it for it in out["hr"]["items"]}
    assert got["warning"]["employee"]["code"] == "SB-FR086" and got["warning"]["block"] is None
    assert "ยังทำงานอยู่" in got["resign"]["now"]


def test_a_warning_of_a_papers_file_is_recorded_once_and_the_file_stays_stored(db, read):
    inbox_hr.apply(FID, "p1:warning:SB-FR086", {}, "owner")
    doc = db.t["employee_documents"][0]
    assert (doc["doc_type"], doc["doc_date"], doc["content"]["penalty_amount"], doc["status"]) == ("warning", "2026-12-08", 6000.0, "signed")
    assert "Adobe Scan 27 Dec 2569 BE.pdf หน้า 1" in doc["notes"]
    row = db.t["inbox_files"][0]
    assert row["status"] == "stored" and row["preview"]["hr_items"][0]["status"] == "applied"
    with pytest.raises(inbox.InboxError, match="บันทึกรายการนี้ไปแล้ว"):
        inbox_hr.apply(FID, "p1:warning:SB-FR086", {}, "owner")
    assert len(db.t["employee_documents"]) == 1


def test_a_resignation_of_a_papers_file_is_recorded(db, read):
    inbox_hr.apply(FID, "p2:resign:SB-FR029", {}, "owner")
    emp = next(e for e in db.t["employees"] if e["code"] == "SB-FR029")
    assert (emp["status"], emp["end_date"]) == ("resigned", "2026-12-25")


def test_a_file_that_is_neither_keeps_refusing(db, offline_pv=None):
    pv = {"store_only": True, "kind": "scan", "label": "x", "flags": [], "batches": []}
    stored(db, pv)
    with pytest.raises(inbox.InboxError, match="ไม่ใช่เอกสาร"):
        inbox_hr.dismiss(FID, "p1:warning:x", "owner")


def test_a_free_reread_keeps_what_was_recorded(db, read):
    inbox_hr.apply(FID, "p1:warning:SB-FR086", {}, "owner")
    inbox.reread(FID)
    row = db.t["inbox_files"][0]
    assert row["status"] == "stored" and row["preview"]["papers"] is True
    assert [it["status"] for it in row["preview"]["hr_items"]] == ["applied", "pending"]


# ------------------------------------------------------------------ the list and the check page (static/inbox.js, static/inboxcheck.js)
def test_the_list_says_how_many_staff_matters_wait(read):
    row = inbox.get(FID, True, "ok")
    assert row["papers"] is True and row["hr_pending"] == 2 and row["store_only"] is True
    inbox_hr.dismiss(FID, "p2:resign:SB-FR029", "owner")
    assert inbox.get(FID, True, "ok")["hr_pending"] == 1


def test_the_check_page_opens_a_papers_file_but_offers_no_line_editing(offline, tmp_path):
    from tests.test_inbox_check_page import NODE, run
    if NODE is None:
        pytest.skip("Node is not installed")
    pv = inbox_ai.from_pages(hr_reads(), "scan.pdf", {}, images={1: "accdocs/inbox/a/p1.jpg"})
    got = run("""(() => {
      const p = DATA.preview;
      return { open: ickCheckable(p), papers: ickPapers(p), lines: ickLinesEditable(p),
               pages: ickPages(DATA).map((x) => [x.n, x.kind, x.money, x.canAdd, x.image]),
               plain: [ickCheckable({ store_only: true }), ickPapers({ acc_docs_batch: {}, papers: true, store_only: true })] };
    })()""", {"preview": json.loads(json.dumps(pv))}, tmp_path)
    assert got == {"open": True, "papers": True, "lines": False, "pages": [[1, "memo", False, False, True], [2, "memo", False, False, False]],
                   "plain": [False, False]}
