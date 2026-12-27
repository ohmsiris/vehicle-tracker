"""กล่องรับไฟล์: time sheets that arrive in a file of their own (owner, 27 Dec 2026: "this applies to both the timetable sheet as well ...
some months they're separate some months they're together"; December 2026: the bookkeeper mailed แก่งคอย's slips apart from the
month-end summary). Such a file books nothing and stays "stored", but:

  * the drivers' trip sheets in it are the pay page's, exactly as when they sit in the month-end file -- matched to that month's
    summary by themselves, fixable on ตรวจเอกสาร (the เบี้ยขยัน tick too);
  * the ผลิต slips in it are handed to เวลาทำงาน › ใบลงเวลา of that branch and month (app/timeslip.py reads and checks them there;
    nothing of a slip is read twice here).

Fakes only: made-up page reads, an in-memory inbox, the time slip page replaced -- never the live database, never a paid read."""
import json

import pytest

from app import inbox, inbox_ai, inbox_slips, timeslip
from app import payroll as pw
from tests.test_advance_row_edits import FID
from tests.test_inbox import _client, db, fake_reader, readers  # noqa: F401 -- db / readers: the engine's in-memory inbox_files
from tests.test_inbox_ai import VEH
from tests.test_kk_trip_sheets import engine  # noqa: F401 -- a fixture
from tests.test_payroll import MONTH
from tests.test_payroll_kk_forfeit import kk_file, kk_page, trip_page

ROUND = {"date_from": "2026-11-26", "date_to": "2026-12-25"}
SUMMARY = kk_page([("SB-KK062", "ธนวัฒน์", "29", "", "7420", "", False), ("SB-KK016", "ไม", "31", "", "4458", "", False)])


def slip(n):
    return {"n": n, "page_kind": "memo", "title": "ใบลงเวลา – พนักงานฝ่ายผลิต", "summary": f"ใบลงเวลา ผลิต 2 ใบ (หน้า {n}) รอบ 26 พ.ย. – 25 ธ.ค. 69",
            "person": "", "employee_codes": [], "lines": [], **ROUND}


def sheets_reads():
    return [slip(1), slip(2), {**trip_page(3, "062", "ธนวัฒน์", "29", "7420", bonus="no"), **ROUND},
            {**trip_page(4, "016", "ไม", "31", "7458", bonus="yes"), **ROUND}]


@pytest.fixture
def offline(monkeypatch):
    from app import supabase
    monkeypatch.setattr(supabase, "configured", lambda: False)
    monkeypatch.setattr(inbox_ai, "_vehicles", lambda: VEH)


def stored(db, edits=None, **extra):  # noqa: F811
    pv = inbox_ai.from_pages(sheets_reads(), "เอกสาร 1464.pdf", {}, line_edits=edits)
    pv = {**pv, "ai_images": {str(i): f"accdocs/inbox/{FID}/p{i}.jpg" for i in range(1, 5)}}
    vals = inbox.file_values("scan", json.loads(json.dumps(pv)), None)
    db.rows[FID] = {"id": FID, "file_name": "เอกสาร 1464.pdf", "storage_path": f"inbox/{FID}.pdf", "mime_type": "application/pdf", "batches": [],
                    "choices": {}, "_t": 0, "sha256": "s", **vals, "ai_usage": {"model": "m", "calls": 4, "input_tokens": 1, "output_tokens": 1}, **extra}
    return db.rows[FID]


# --------------------------------------------------------------------------------------------- the file itself
def test_a_file_of_only_time_sheets_is_stored_opens_on_the_check_page_and_knows_its_branch(offline):
    pv = inbox_ai.from_pages(sheets_reads(), "เอกสาร 1464.pdf", {})
    assert pv["store_only"] is True and pv["papers"] is True and not pv.get("batches") and not pv.get("acc_docs_batch")
    assert pv["month"] == "2026-12" and pv["branch"] == "แก่งคอย"                  # trip sheets are แก่งคอย's drivers'
    vals = inbox.file_values("scan", pv, None)
    assert (vals["status"], vals["month"], vals["branches"]) == ("stored", "2026-12", ["แก่งคอย"]) and inbox.checkable(pv) is True
    assert pv["note"].endswith("— ไม่มีรายการลงบัญชี · ใบลงเวลา ผลิต 2 หน้า อ่านและตรวจที่หน้าใบลงเวลา"
                               " · ใบลงเวลา พขร. 2 ใบ (วัน / ค่าเที่ยว / เบี้ยขยัน) ใช้ในหน้าคำนวณเงินเดือน")
    only_trips = inbox_ai.from_pages(sheets_reads()[2:], "x.pdf", {})
    assert only_trips["papers"] is True and only_trips["branch"] == "แก่งคอย"
    photo = inbox_ai.from_pages([{"n": 1, "page_kind": "other", "title": "", "summary": "", "lines": []}], "x.jpg", {})
    assert not photo.get("papers") and not photo.get("branch")


def test_the_saved_work_fixes_stay_on_a_rebuild_of_a_stored_file(offline):
    fix = {"work": {"3": {"edits": {"0": {"bonus": "yes"}}, "added": []}}}
    pv = inbox_ai.from_pages(sheets_reads(), "เอกสาร 1464.pdf", {}, line_edits=fix)
    assert pv["line_edits"] == fix
    again = inbox_ai.apply_choices({**pv, "slips_sent": {"sheet_id": 5, "pages": [1, 2]}}, {})
    assert again["line_edits"] == fix and again["slips_sent"] == {"sheet_id": 5, "pages": [1, 2]}       # and what was handed over
    gone = inbox_ai.from_pages(sheets_reads(), "เอกสาร 1464.pdf", {}, line_edits={"work": {"1": {"edits": {"0": {"days": 3}}, "added": []}}})
    assert "line_edits" not in gone and any("หน้า 1" in f for f in gone["flags"])                 # page 1 is no work page


# --------------------------------------------------------------------------------------------- the pay page takes its trip sheets
def sheets_file(**kw):
    return {"id": "f1464", "file_name": "เอกสาร 1464.pdf", "kind": "scan", "status": "stored", "papers": True, "month": MONTH, "branches": ["แก่งคอย"],
            "uploaded_at": "2026-12-27T09:00:00", "half": None, "pages": sheets_reads(), **kw}


def test_the_trip_sheets_of_a_stored_time_sheet_file_are_the_pay_pages(offline):
    summary = kk_file(SUMMARY, status="booked", name="เอกสาร 1465.pdf")
    trips = pw.trip_records([summary, sheets_file()])["by_code"]
    assert (trips["SB-KK062"]["days"], trips["SB-KK062"]["trip"], trips["SB-KK062"]["bonus"], trips["SB-KK062"]["short"]) == (29, 7420, "no", "เอกสาร 1464")
    assert pw.work_records([summary, sheets_file()])["SB-KK062"]["short"] == "เอกสาร 1465"          # the summary is still the summary's
    assert pw.trip_records([summary, sheets_file(papers=None)])["by_code"] == {}                   # any other stored scan: never
    assert pw.trip_records([summary, sheets_file(branches=[])])["by_code"] == {}                   # no branch known: not แก่งคอย's
    # the owner's fix on the stored file is what is paid
    fixed = sheets_file(work_edits={"3": {"edits": {"0": {"bonus": "yes", "days": 28}}, "added": []}})
    assert (pw.trip_records([fixed])["by_code"]["SB-KK062"]["bonus"], pw.trip_records([fixed])["by_code"]["SB-KK062"]["days"]) == ("yes", 28)
    assert "stored" in pw.WORK_STATUSES and "papers:preview->papers" in pw.SELECTS["advance_files"]


# --------------------------------------------------------------------------------------------- the check page
def test_the_check_page_compares_each_sheet_with_the_months_summary_in_the_other_file(db, engine, monkeypatch):  # noqa: F811
    stored(db)
    summary = kk_file(SUMMARY, status="booked", name="เอกสาร 1465.pdf")
    asked = []
    monkeypatch.setattr(pw, "month_work_files", lambda month, skip=None: asked.append((month, skip)) or [summary])
    got = inbox.get(FID)
    assert asked == [("2026-12", FID)] and set(got["work_pages"]) == {"3", "4"} and got["can_edit_rows"] is True and got["edits_version"]
    p3, p4 = got["work_pages"]["3"], got["work_pages"]["4"]
    assert p3["kind"] == "trip" and p3["codes"] == ["SB-KK062"] and p3["unused"] == ""
    assert p3["compare"] == {"0": "บันทึกการทำงาน เอกสาร 1465 หน้า 7: 29 วัน · ค่าเที่ยว 7,420.00 · ตรงกัน"} and p3["differ"] == {"0": False}
    assert p4["compare"] == {"0": "บันทึกการทำงาน เอกสาร 1465 หน้า 7: 31 วัน · ค่าเที่ยว 4,458.00"} and p4["differ"] == {"0": True}
    assert p3["other"] == {} and p4["other"] == {}                       # the other paper is in another file: nothing is copied across
    assert got["work_with"] == "เอกสาร 1465.pdf"
    monkeypatch.setattr(pw, "month_work_files", lambda month, skip=None: [])
    alone = inbox.get(FID)
    assert alone["work_pages"]["3"]["compare"] == {"0": "ไม่มีในบันทึกการทำงาน"} and alone["work_with"] is None


def test_the_bonus_tick_and_the_days_are_fixed_on_the_stored_file(db, engine, monkeypatch):  # noqa: F811
    stored(db)
    monkeypatch.setattr(pw, "month_work_files", lambda month, skip=None: [])
    v0 = inbox.get(FID)["edits_version"]
    out = inbox.save_edits(FID, {"edits": {}, "added": [], "work": {"3": {"edits": {"0": {"bonus": "yes", "days": "28"}}}}}, version=v0)
    row = db.rows[FID]
    assert row["preview"]["line_edits"] == {"work": {"3": {"edits": {"0": {"bonus": "yes", "days": 28.0}}, "added": []}}}
    assert row["status"] == "stored" and row["preview"]["papers"] is True and row["branches"] == ["แก่งคอย"] and out["edits_version"] != v0
    f = {**row, "papers": True, "pages": row["preview"]["ai_pages"], "work_edits": row["preview"]["line_edits"]["work"]}
    assert (pw.trip_records([f])["by_code"]["SB-KK062"]["bonus"], pw.trip_records([f])["by_code"]["SB-KK062"]["days"]) == ("yes", 28)
    with pytest.raises(inbox.InboxError, match="ไฟล์นี้ไม่มีรายการลงบัญชี"):
        inbox.save_edits(FID, {"edits": {"p3:l1": {"amount": 5}}, "added": []}, version=out["edits_version"])
    with pytest.raises(inbox.Forbidden):
        inbox.save_edits(FID, {"work": {"3": {"edits": {"0": {"bonus": "no"}}}}}, see_pay=False, version=out["edits_version"])
    inbox.save_edits(FID, {"work": {}}, version=out["edits_version"])
    assert "line_edits" not in db.rows[FID]["preview"]


# --------------------------------------------------------------------------------------------- ผลิต slips -> เวลาทำงาน › ใบลงเวลา
@pytest.fixture
def slips_page(monkeypatch):
    """The ใบลงเวลา page, replaced: the sheet of a month and branch, and what was handed to it."""
    sent = []
    monkeypatch.setattr(timeslip, "_ensure_sheet", lambda month, branch=timeslip.BRANCH: {"id": 5 if branch == "แก่งคอย" else 6, "month": month, "branch": branch})
    monkeypatch.setattr(timeslip, "add_scan", lambda sheet_id, files, who, **kw: sent.append((sheet_id, [(n, d) for n, d in files], who)) or {"pages": 2})
    monkeypatch.setattr(inbox_slips, "pdf_of", lambda data, pages: b"PDF:" + ",".join(map(str, pages)).encode())
    monkeypatch.setattr(inbox_slips, "today", lambda: __import__("datetime").date(2026, 12, 27))
    return sent


def test_the_slip_pages_are_the_production_slips_never_a_drivers_sheet(offline):
    pv = inbox_ai.from_pages(sheets_reads(), "เอกสาร 1464.pdf", {})
    assert inbox_slips.slip_pages(pv) == [1, 2]
    assert inbox_slips.slip_pages({"ai_pages": [{"n": 1, "page_kind": "memo", "title": "หนังสือเตือน"}]}) == []


def test_a_paid_read_hands_the_slips_to_the_slip_page_once(offline, slips_page):
    pv = inbox_ai.from_pages(sheets_reads(), "เอกสาร 1464.pdf", {})
    row = {"id": FID, "file_name": "เอกสาร 1464.pdf", "preview": {}}
    inbox_slips.after_read(row, b"%PDF-whole", pv)
    assert slips_page == [(5, [("เอกสาร 1464.pdf (ใบลงเวลา หน้า 1-2).pdf", b"PDF:1,2")], "กล่องรับไฟล์")]
    sent = pv["slips_sent"]
    assert (sent["branch"], sent["month"], sent["sheet_id"], sent["pages"]) == ("แก่งคอย", "2026-12", 5, [1, 2]) and sent["at"]
    # อ่านด้วย AI pressed again on the same file: what was handed over is carried, nothing is sent twice
    again = inbox_ai.from_pages(sheets_reads(), "เอกสาร 1464.pdf", {})
    inbox_slips.after_read({**row, "preview": pv}, b"%PDF-whole", again)
    assert len(slips_page) == 1 and again["slips_sent"] == sent
    # a file whose every page is a slip goes over as it is (the same bytes: the slip page knows a file it already has)
    whole = inbox_ai.from_pages([slip(1), slip(2)], "ใบลงเวลา.pdf", {"branch": "แก่งคอย"})
    whole["branch"] = "แก่งคอย"
    inbox_slips.after_read({"id": FID, "file_name": "ใบลงเวลา.pdf", "preview": {}}, b"%PDF-whole", whole)
    assert slips_page[-1][1] == [("ใบลงเวลา.pdf", b"%PDF-whole")]


def test_a_month_end_file_keeps_its_slips_and_a_failed_hand_over_is_said(offline, slips_page, monkeypatch):
    expense = {"acc_docs_batch": {"batch": "x"}, "month": "2026-12", "branch": "แก่งคอย", "ai_pages": [slip(1)], "flags": []}
    inbox_slips.after_read({"id": FID, "file_name": "a.pdf", "preview": {}}, b"x", expense)
    assert slips_page == [] and "slips_sent" not in expense                          # only a file of papers hands its slips over

    def busy(*a, **k):
        raise timeslip.TimeslipError("กำลังอ่านอยู่ — รอให้เสร็จก่อน")
    monkeypatch.setattr(timeslip, "add_scan", busy)
    pv = inbox_ai.from_pages(sheets_reads(), "เอกสาร 1464.pdf", {})
    inbox_slips.after_read({"id": FID, "file_name": "เอกสาร 1464.pdf", "preview": {}}, b"%PDF-", pv)      # never raises
    assert "slips_sent" not in pv and any("ใบลงเวลา ผลิต 2 หน้า ยังไม่ได้ส่งไปหน้าใบลงเวลา (กำลังอ่านอยู่" in f for f in pv["flags"])
    unknown = inbox_ai.from_pages([slip(1), slip(2)], "ใบลงเวลา.pdf", {})
    inbox_slips.after_read({"id": FID, "file_name": "ใบลงเวลา.pdf", "preview": {}}, b"%PDF-", unknown)
    assert "slips_sent" not in unknown and not unknown.get("branch")                 # no branch known: the card asks which


def test_the_card_sends_by_hand_and_shows_where_the_slips_went(db, engine, slips_page, monkeypatch):  # noqa: F811
    stored(db)
    monkeypatch.setattr(pw, "month_work_files", lambda month, skip=None: [])
    monkeypatch.setattr(inbox, "_download", lambda row: b"%PDF-whole")
    monkeypatch.setattr(inbox_slips, "state_of", lambda month, branch: "ได้ใบลงเวลา 28 จาก 28 คน · ยังตรวจไม่ครบ 3 ใบ")
    card = inbox.get(FID)["slips"]
    assert card == {"pages": [1, 2], "branch": "แก่งคอย", "month": "2026-12", "sent": None, "state": None, "link": "#attendance/2026-12/slips=kk",
                    "branches": ["สระบุรี", "แก่งคอย"]}
    out = inbox_slips.send(FID, {}, "owner")
    assert slips_page == [(5, [("เอกสาร 1464.pdf (ใบลงเวลา หน้า 1-2).pdf", b"PDF:1,2")], "owner")]
    assert out["slips"]["sent"]["pages"] == [1, 2] and out["slips"]["state"] == "ได้ใบลงเวลา 28 จาก 28 คน · ยังตรวจไม่ครบ 3 ใบ"
    assert db.rows[FID]["preview"]["slips_sent"]["sheet_id"] == 5 and db.rows[FID]["status"] == "stored"
    with pytest.raises(inbox.InboxError, match="ส่งไปแล้ว"):
        inbox_slips.send(FID, {}, "owner")
    stored(db)
    inbox_slips.send(FID, {"branch": "สระบุรี"}, "owner")                              # the owner says which branch's slips they are
    assert slips_page[-1][0] == 6 and inbox.get(FID)["slips"]["link"] == "#attendance/2026-12"
    stored(db)
    with pytest.raises(inbox.InboxError, match="สาขา"):
        inbox_slips.send(FID, {"branch": "ลพบุรี"}, "owner")
    assert len(slips_page) == 2


def test_time_sheets_are_never_read_as_staff_matters(offline):
    from app import inbox_hr
    warning = {"n": 5, "page_kind": "memo", "title": "หนังสือเตือน", "summary": "ใบเตือน SB-FR009 หักเงิน 2,000 บาท", "person": "", "employee_codes": [], "lines": []}
    pv = inbox_ai.from_pages([*sheets_reads(), warning], "x.pdf", {})
    assert [p["page"] for p in inbox_hr.sources(pv)["pages"]] == [5]             # not the slips, not the drivers' sheets


def test_the_route_is_there():
    from pathlib import Path
    root = Path(inbox.__file__).resolve().parent
    assert '@app.post("/api/accounts/inbox/{file_id}/slips/send")' in (root / "main.py").read_text(encoding="utf-8")
    js = (root.parent / "static" / "inboxcheck.js").read_text(encoding="utf-8")
    assert "/slips/send" in js and "function ickSlipsEl" in js


def test_the_page_lets_the_sheets_rows_be_fixed_and_says_where_the_slips_are(offline, tmp_path):
    from tests.test_inbox_check_page import run
    pv = json.loads(json.dumps(inbox_ai.from_pages(sheets_reads(), "เอกสาร 1464.pdf", {})))
    wp = pw.work_pages_view(pv, ["แก่งคอย"], None)
    card = {"pages": [1, 2], "branch": "แก่งคอย", "month": "2026-12", "sent": None, "state": None, "link": "#attendance/2026-12/slips=kk",
            "branches": ["สระบุรี", "แก่งคอย"]}
    sent = {**card, "sent": {"branch": "แก่งคอย", "month": "2026-12", "sheet_id": 5, "pages": [1, 2]}, "state": "ได้ใบลงเวลา 28 จาก 28 คน · ตรวจแล้ว 3 จาก 28 ใบ"}
    got = run("""(() => {
      const f = { ...DATA.f, status: "stored" };
      const out = {};
      ickTake(f);
      out.papers = [ickPapers(f.preview), ick.editable, ick.workable, ickRowsEd()];
      ickTake({ ...f, can_edit_rows: false });
      out.noPay = [ick.workable, ickRowsEd()];
      ickTake({ ...f, work_pages: {} });
      out.noSheets = [ick.workable, ickRowsEd()];
      ickTake({ ...f, status: "ai_running" });
      out.running = ick.workable;
      ickTake(f);
      const d = ick.draft;
      ickWorkSet(3, ickWorkView(3, f.work_pages["3"], d, ick.saved)[0], "bonus", "yes");
      out.count = ickCount(ick.saved, d);
      out.payload = ickPayload(d);
      out.badge = [ickPapersBadge(f), ickPapersBadge({ ...f, work_pages: {}, slips: null }), ickPapersBadge({ ...f, hr: { items: [{ id: "a" }] } })];
      out.card = [ickSlipsLines(DATA.card), ickSlipsLines(DATA.sent), ickSlipsLines({ ...DATA.card, branch: null, link: null })];
      out.isSlip = [ickSlipPage(f, 1), ickSlipPage(f, 3), ickSlipPage({ ...f, slips: null }, 1)];
      return out;
    })()""", {"f": {"id": "x", "file_name": "เอกสาร 1464.pdf", "preview": pv, "work_pages": wp, "can_edit_rows": True, "edits_version": "v", "slips": card},
              "card": card, "sent": sent}, tmp_path)
    assert got["papers"] == [True, False, True, True] and got["noPay"] == [True, False] and got["noSheets"] == [False, False] and got["running"] is False
    assert got["count"] == 1 and got["payload"]["work"] == {"3": {"edits": {"0": {"bonus": "yes"}}, "added": []}}
    assert got["badge"] == ["ใบลงเวลา · ไม่มีรายการลงบัญชี", "เอกสารพนักงาน · ไม่มีรายการลงบัญชี", "เอกสารพนักงาน · ใบลงเวลา · ไม่มีรายการลงบัญชี"]
    wait, done, ask = got["card"]
    assert wait == {"title": "ใบลงเวลา ผลิต 2 หน้า (หน้า 1-2)", "lines": ["ยังไม่ได้ส่งไปหน้า เวลาทำงาน › ใบลงเวลา — อ่านและตรวจที่หน้านั้น ไม่อ่านที่นี่"],
                    "send": ["แก่งคอย"], "link": "", "warn": True}
    assert done == {"title": "ใบลงเวลา ผลิต 2 หน้า (หน้า 1-2)",
                    "lines": ["ส่งไปหน้า เวลาทำงาน › ใบลงเวลา (แก่งคอย) งวด 12/2026 แล้ว — อ่านและตรวจที่หน้านั้น ไม่อ่านซ้ำที่นี่",
                              "ที่หน้าใบลงเวลาตอนนี้: ได้ใบลงเวลา 28 จาก 28 คน · ตรวจแล้ว 3 จาก 28 ใบ", "ใบที่ตรวจแล้วเท่านั้นที่ใช้คิดเงินเดือน"],
                    "send": [], "link": "#attendance/2026-12/slips=kk", "warn": False}
    assert ask["send"] == ["สระบุรี", "แก่งคอย"] and ask["lines"][0].startswith("ยังไม่รู้ว่าเป็นใบลงเวลาของสาขาไหน")
    assert got["isSlip"] == [True, False, False]
