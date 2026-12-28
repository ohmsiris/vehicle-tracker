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


# ------------------------------------------------------------------ หักในงวด (a fine's pay round) and คืนสะสม (a leaver's savings)
def test_the_round_a_pay_day_pays():
    assert inbox_hr.round_paid_on(date(2027, 1, 1)) == "2026-12"         # หัก 1/1/70: the round that ended 25 Dec
    assert inbox_hr.round_paid_on(date(2026, 12, 31)) == "2026-12" and inbox_hr.round_paid_on(date(2027, 2, 1)) == "2027-01"
    assert inbox_hr.round_label("2026-12") == "ธ.ค. 2569 · จ่าย 01/01/2570"


def one_item(db, monkeypatch, *answer, pages=None):
    monkeypatch.setattr(inbox_ai, "_client", lambda: HrClient(list(answer)))
    pv = inbox_ai.from_pages(pages or hr_reads(), "scan.pdf", {})
    items, _ = inbox_hr.read_items(pv)
    stored(db, {**pv, "hr_items": items})
    return items


def test_a_fine_is_set_to_the_round_written_on_the_paper_and_offered_as_a_pick(db, monkeypatch):
    items = one_item(db, monkeypatch, {**ANSWER[0], "deduct_date": "2027-01-01"})
    assert items[0]["fields"]["deduct_month"] == "2026-12" and items[0]["read"]["deduct_date"] == "2027-01-01"
    it = inbox.get(FID, True, "ok")["hr"]["items"][0]
    assert it["picks"]["deduct_month"] == [["2026-12", "ธ.ค. 2569 · จ่าย 01/01/2570"], ["2027-01", "ม.ค. 2570 · จ่าย 01/02/2570"],
                                           ["2027-02", "ก.พ. 2570 · จ่าย 01/03/2570"], ["2027-03", "มี.ค. 2570 · จ่าย 01/04/2570"]]
    assert it["notes"] == [{"text": "บนกระดาษเขียน: หัก 01/01/2570 = งวด ธ.ค. 2569 ตรงกับวันที่ใบเตือน", "warn": False}]
    assert "หักเงิน 6,000.00 ในเงินเดือนงวด ธ.ค. 2569" in it["dest"]


def test_a_paper_that_names_another_round_is_amber_and_the_fine_goes_there(db, monkeypatch):
    one_item(db, monkeypatch, {**ANSWER[0], "deduct_date": "2027-02-01"})
    it = inbox.get(FID, True, "ok")["hr"]["items"][0]
    assert it["fields"]["deduct_month"] == "2027-01" and it["notes"][0]["warn"] is True and "คนละงวด" in it["notes"][0]["text"]
    inbox_hr.apply(FID, it["id"], {}, "owner")
    assert db.t["employee_documents"][0]["content"]["deduct_month"] == "2027-01"
    assert "หักในงวด ม.ค. 2570" in db.t["inbox_files"][0]["preview"]["hr_items"][0]["result"]


def test_no_round_written_means_the_round_of_the_letter_and_the_owner_may_pick_another(db, monkeypatch):
    items = one_item(db, monkeypatch, ANSWER[0])
    assert items[0]["fields"]["deduct_month"] == "2026-12" and not items[0]["read"].get("deduct_date")
    inbox_hr.apply(FID, items[0]["id"], {"fields": {"deduct_month": "2027-02"}}, "owner")
    assert db.t["employee_documents"][0]["content"]["deduct_month"] == "2027-02"


def test_a_round_before_the_letter_or_one_that_is_no_month_is_refused(db, monkeypatch):
    items = one_item(db, monkeypatch, ANSWER[0])
    for bad in ("2026-11", "2026-13", "x"):
        with pytest.raises(inbox.InboxError, match="งวดที่หัก"):
            inbox_hr.apply(FID, items[0]["id"], {"fields": {"deduct_month": bad}}, "owner")
    assert db.t["employee_documents"] == []


def test_a_warning_with_no_fine_has_no_round(db, monkeypatch):
    items = one_item(db, monkeypatch, {**ANSWER[0], "penalty_amount": 0, "punishment": "ตักเตือน"})
    assert items[0]["fields"]["deduct_month"] is None
    it = inbox.get(FID, True, "ok")["hr"]["items"][0]
    assert "deduct_month" not in it["picks"]
    inbox_hr.apply(FID, it["id"], {}, "owner")
    assert "deduct_month" not in db.t["employee_documents"][0]["content"]


def test_the_savings_note_on_a_resignation_becomes_the_pay_pages_own_choice(db, monkeypatch):
    db.t["employee_pay_rules"] = [{"employee_id": uid(2), "pay_group": "DAY"}]
    one_item(db, monkeypatch, {**ANSWER[1], "refund_date": "2027-02-01"})
    it = inbox.get(FID, True, "ok")["hr"]["items"][0]
    assert (it["fields"]["refund"], it["fields"]["refund_month"]) == ("pay", "2027-01")
    assert [p[0] for p in it["picks"]["refund"]] == ["", "pay", "paid", "withheld"]
    assert it["notes"][0]["text"] == "บนกระดาษเขียน: คืนสะสม 01/02/2570 = งวด ม.ค. 2570"
    inbox_hr.apply(FID, it["id"], {}, "owner")
    rule = db.t["employee_pay_rules"][0]
    assert (rule["savings_refund"], rule["savings_refund_month"], rule["savings_refund_on"]) == ("pay", "2027-01", TODAY.isoformat())
    assert "คืนสะสมในงวด ม.ค. 2570" in db.t["inbox_files"][0]["preview"]["hr_items"][0]["result"]


def test_no_savings_choice_writes_nothing_on_the_pay_rule_and_not_paying_back_needs_its_reason(db, monkeypatch):
    db.t["employee_pay_rules"] = [{"employee_id": uid(2), "pay_group": "DAY"}]
    items = one_item(db, monkeypatch, ANSWER[1])
    assert items[0]["fields"]["refund"] is None
    with pytest.raises(inbox.InboxError, match="เหตุผล"):
        inbox_hr.apply(FID, items[0]["id"], {"fields": {"refund": "withheld"}}, "owner")
    inbox_hr.apply(FID, items[0]["id"], {}, "owner")
    assert "savings_refund" not in db.t["employee_pay_rules"][0]
    assert next(e for e in db.t["employees"] if e["code"] == "SB-FR029")["status"] == "resigned"


def test_what_the_reader_was_unsure_of_is_said_on_the_card(db, monkeypatch):
    one_item(db, monkeypatch, {**ANSWER[1], "unsure": "วันสุดท้ายเขียน 25 ม.ค. 2570 แล้วขีดแก้เป็น ธ.ค."})
    it = inbox.get(FID, True, "ok")["hr"]["items"][0]
    assert {"text": "อ่านไม่ชัด: วันสุดท้ายเขียน 25 ม.ค. 2570 แล้วขีดแก้เป็น ธ.ค. — ตรวจกับรูปก่อนบันทึก", "warn": True} in it["notes"]


def test_the_page_read_hands_its_details_to_the_staff_call(db, monkeypatch):
    c = HrClient(ANSWER)
    monkeypatch.setattr(inbox_ai, "_client", lambda: c)
    reads = hr_reads()
    reads[0]["details"] = "การลงโทษ: หักเงิน 6,000 บาท หัก 1/1/70"
    inbox_hr.read_items(inbox_ai.from_pages(reads, "scan.pdf", {}))
    assert c.sent["pages"][0]["details"] == "การลงโทษ: หักเงิน 6,000 บาท หัก 1/1/70" and c.sent["pages"][1]["details"] == ""
    assert "details" in inbox_ai.PAGE_SCHEMA["required"] and "deduct_date" in inbox_hr._schema()["properties"]["items"]["items"]["required"]


def test_the_savings_dropdown_is_one_list_over_the_two_fields(tmp_path):
    from tests.test_inbox_check_page import NODE, run
    if NODE is None:
        pytest.skip("Node is not installed")
    it = {"id": "a", "fields": {"refund": "pay", "refund_month": "2027-01"},
          "picks": {"refund": [["", "ยังไม่ตัดสิน"], ["pay", "คืนในงวด"], ["paid", "คืนแล้ว (นอกเงินเดือน)"], ["withheld", "ไม่คืน (ต้องใส่เหตุผล)"]],
                    "refund_month": [["2026-12", "ธ.ค. 2569 · จ่าย 01/01/2570"], ["2027-01", "ม.ค. 2570 · จ่าย 01/02/2570"]]}}
    got = run("""(() => {
      const it = DATA.it;
      const out = { options: ickHrRefundOptions(it).map((o) => o[0]), label: ickHrRefundOptions(it)[2][1],
                    now: ickHrRefundValue("pay", "2027-01"), none: ickHrRefundValue(null, null), back: ickHrRefundFields("pay:2026-12"),
                    off: ickHrRefundFields("withheld") };
      ickHrDraft(it, ickHrRefundFields("pay:2027-01")); out.same = ickHr.drafts.a || null;          // what was read: no draft
      ickHrDraft(it, ickHrRefundFields("paid")); out.changed = ickHr.drafts.a;
      return out;
    })()""", {"it": it}, tmp_path)
    assert got == {"options": ["", "pay:2026-12", "pay:2027-01", "paid", "withheld"], "label": "คืนในงวด ม.ค. 2570 · จ่าย 01/02/2570",
                   "now": "pay:2027-01", "none": "", "back": {"refund": "pay", "refund_month": "2026-12"},
                   "off": {"refund": "withheld", "refund_month": ""}, "same": None, "changed": {"refund": "paid", "refund_month": ""}}


# ------------------------------------------------------------------ the list's label (owner, 28 Dec 2026)
def test_the_label_of_a_papers_file_says_what_still_waits_and_then_that_it_is_recorded(read):
    """Owner, 28 Dec 2026, on "เก็บไว้ ไม่ลงบัญชี" beside a scan whose every card he had recorded: "if its like this id say
    something like บันทึกแล้ว would be better". Never "recorded" while a card still waits."""
    row = inbox.get(FID, True, "ok")
    assert row["papers_state"] == {"label": "รอบันทึก 2 เรื่อง", "tone": "warn"} and row["status"] == "stored"
    inbox_hr.dismiss(FID, "p2:resign:SB-FR029", "owner")
    assert inbox.get(FID, True, "ok")["papers_state"] == {"label": "รอบันทึก 1 เรื่อง", "tone": "warn"}
    inbox_hr.apply(FID, "p1:warning:SB-FR086", {}, "owner")
    assert inbox.get(FID, True, "ok")["papers_state"] == {"label": "บันทึกแล้ว", "tone": "ok"}


def test_the_label_of_other_stored_files_stays():
    slip = {"n": 1, "page_kind": "memo", "title": "ใบลงเวลา – พนักงานฝ่ายผลิต"}
    papers = {"papers": True, "store_only": True}
    assert inbox.papers_state({"store_only": True}) is None                                         # any other stored file
    assert inbox.papers_state({**papers, "hr_items": []}) is None                                    # nothing to record in it
    assert inbox.papers_state({**papers, "hr_items": [{"status": "dismissed"}]}) == {"label": "ตรวจแล้ว ไม่บันทึก", "tone": ""}
    assert inbox.papers_state({**papers, "ai_pages": [slip]}) == {"label": "รอส่งใบลงเวลา", "tone": "warn"}
    assert inbox.papers_state({**papers, "ai_pages": [slip], "slips_sent": {"sheet_id": 5}}) == {"label": "ส่งใบลงเวลาแล้ว", "tone": "ok"}
    both = {**papers, "ai_pages": [slip], "hr_items": [{"status": "applied"}, {"status": "pending"}]}
    assert inbox.papers_state(both) == {"label": "รอบันทึก 1 เรื่อง", "tone": "warn"}
    assert inbox.papers_state({**both, "hr_items": [{"status": "applied"}]}) == {"label": "รอส่งใบลงเวลา", "tone": "warn"}
    assert inbox.papers_state({**both, "hr_items": [{"status": "applied"}], "slips_sent": {"sheet_id": 5}}) == {"label": "บันทึกแล้ว", "tone": "ok"}
    assert inbox.row_view({"id": "x", "status": "stored", "preview": {**papers, "acc_docs_batch": {"batch": "b"}}})["papers_state"] is None
