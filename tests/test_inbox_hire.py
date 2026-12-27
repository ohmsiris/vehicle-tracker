"""ตรวจเอกสาร › ใบสมัครงาน and the licence copy beside it (owner, 27 Dec 2026). An application the company accepted becomes a
"พนักงานใหม่" card: IceBox first looks whether the person is already on the staff list ("and will you know if the driver has been added
or not"); found = no new person, only what is still empty can be filled; nobody = a new person with the next free code, added by
บันทึก and never twice. A licence copy goes to the person's own ใบขับขี่ card (app/licences.py), never a second place. The ID-card
number is kept apart from the staff list (employee_private) and is not shown to anyone without the staff menu.

Fakes only: the model's answers are made up, supabase is a dict in memory -- never the live database."""
import json
from datetime import date

import pytest

from app import employees, inbox, inbox_ai, inbox_hire, inbox_hr, licences, supabase
from tests.test_inbox_ai import page
from tests.test_inbox_hr import FID, HrClient, ai_item, uid
from tests.test_inbox_papers import TODAY, db, stored  # noqa: F401 -- db is a fixture

DRIVERS = [
    {"id": uid(52), "code": "SB-PD052", "prefix": "นาย", "full_name": "สาคร พรหมทอง", "nickname": "สาคร", "branch": "สระบุรี",
     "position": "พนักงานขับรถหน้าโรง", "status": "active", "start_date": "2026-11-27", "driver_id": uid(952)},
    {"id": uid(53), "code": "SB-PD053", "prefix": "นาย", "full_name": "ประพันธ์ เกิดมาก", "nickname": "หนุ่ย", "branch": "สระบุรี",
     "position": "พนักงานขับรถหน้าโรง", "status": "active", "start_date": "2026-12-03", "driver_id": uid(953)},
    {"id": uid(60), "code": "SB-FR120", "prefix": "นาย", "full_name": "อ่อง", "nickname": "", "branch": "สระบุรี", "position": "ผลิต", "status": "resigned"},
]
V12 = {"id": uid(700), "vehicle_number": "12", "plate_number": "84-4607", "branch": "สระบุรี", "main_driver_id": None, "active": True}
V7 = {"id": uid(701), "vehicle_number": "7", "plate_number": "70-1111", "branch": "สระบุรี", "main_driver_id": uid(952), "active": True}     # สาคร's
V30 = {"id": uid(702), "vehicle_number": "30", "plate_number": "83-0001", "branch": "แก่งคอย", "main_driver_id": None, "active": True}


def reads():
    return [{**page("memo", title="ใบสมัครงาน", date_from="2026-12-12", summary="ใบสมัครงาน สมพล กลิ่นสุคนธ์ พขร.หน้าโรง 400/วัน เริ่ม 12/12/69",
                    person="สมพล กลิ่นสุคนธ์", details="ชื่อ: สมพล กลิ่นสุคนธ์\nชื่อเล่น: เล็ก\nค่าแรง: 400 บาท/วัน\nเริ่มงาน: 12/12/69\nไม่มีช่วงทดลองงาน"), "n": 1},
            {**page("memo", title="ใบสมัครงาน", date_from="2026-12-03", summary="ใบสมัครงาน ประพันธ์ เกิดมาก พขร.หน้าโรง 400/วัน เริ่ม 3/12/69",
                    person="ประพันธ์ เกิดมาก"), "n": 2},
            {**page("memo", title="สำเนาใบขับขี่", summary="สำเนาใบอนุญาตขับรถ ประพันธ์ เกิดมาก", person="ประพันธ์ เกิดมาก"), "n": 3},
            {**page("memo", title="สำเนาใบขับขี่", summary="สำเนาใบอนุญาตขับรถ สมพล กลิ่นสุคนธ์", person="สมพล กลิ่นสุคนธ์"), "n": 4}]


def hire(pg=1, **kw):
    base = dict(page=pg, kind="hire", title="นาย", employee_name="สมพล กลิ่นสุคนธ์", nickname="เล็ก", phone="0961234567", to_position="พนักงานขับรถหน้าโรง",
                to_branch="สระบุรี", daily_rate=400, start_date="2026-12-12", probation="no", id_card="1 2345 67890 12 3", summary="พขร.หน้าโรง 400/วัน")
    return ai_item(**{**base, **kw})


OLD = hire(2, employee_name="ประพันธ์ เกิดมาก", nickname="หนุ่ย", start_date="2026-12-03", probation="", id_card="", phone="")
LIC_OLD = ai_item(page=3, kind="licence", employee_name="ประพันธ์ เกิดมาก", licence_no="61001234", issued_on="2024-07-22", expires_on="2029-07-22")
LIC_NEW = ai_item(page=4, kind="licence", employee_name="สมพล กลิ่นสุคนธ์", licence_no="65009999", issued_on="2025-03-01", expires_on="2030-03-01")


@pytest.fixture
def box(db, monkeypatch):  # noqa: F811
    db.t["employees"] += [dict(p) for p in DRIVERS]
    db.t.update(vehicles=[dict(V12), dict(V7), dict(V30)], company_docs=[], company_doc_files=[], employee_private=[],
                employee_rates=[{"id": uid(353), "employee_id": uid(53), "daily_rate": 400, "effective_from": "2026-12-03", "kind": "probation"}])
    monkeypatch.setattr(inbox_ai, "_vehicles", lambda: [dict(V12)])

    def sync(row):                                   # employees.sync_driver in small: a driver gets his row of `drivers`
        for e in db.t["employees"]:
            if e["id"] == row["id"] and "ขับรถ" in (e.get("position") or "") and not e.get("driver_id"):
                e["driver_id"] = uid(900 + len(db.t["employees"]))
    monkeypatch.setattr(employees, "sync_driver", sync)
    monkeypatch.setattr(inbox, "page_image", lambda fid, n, see_pay=True: b"\xff\xd8\xff" + f"jpg-{n}".encode())
    monkeypatch.setattr(supabase, "storage_upload", db.storage_upload)
    plain = db.insert

    def insert(table, rows, **kw):                   # the serial ids and column defaults of the licence tables
        if table in ("company_docs", "company_doc_files"):
            rows = [{"id": 100 + len(db.t[table]) + i, **({"active": True} if table == "company_docs" else {}), **r} for i, r in enumerate(rows)]
        return plain(table, rows, **kw)
    monkeypatch.setattr(supabase, "insert", insert)

    def make(*answer):
        monkeypatch.setattr(inbox_ai, "_client", lambda: HrClient(list(answer)))
        pv = inbox_ai.from_pages(reads(), "scan.pdf", {})
        items, _ = inbox_hr.read_items(pv)
        stored(db, {**pv, "hr_items": items})
        return items
    return make


def view(access="ok"):
    return {it["id"]: it for it in inbox.get(FID, True, access)["hr"]["items"]}


def emp(db, code):  # noqa: F811
    return next((e for e in db.t["employees"] if e["code"] == code), None)


# ------------------------------------------------------------------ is the person already there?
def test_an_applicant_nobody_knows_is_offered_as_a_new_person_with_the_next_code(db, box):  # noqa: F811
    items = box(hire())
    assert items[0]["id"] == "p1:hire:x" and items[0]["employee_code"] is None
    assert items[0]["fields"] == {"full_name": "สมพล กลิ่นสุคนธ์", "nickname": "เล็ก", "branch": "สระบุรี", "position": "พนักงานขับรถหน้าโรง",
                                  "start_date": "2026-12-12", "daily_rate": 400.0, "probation": "no", "phone": "0961234567", "prefix": "นาย",
                                  "id_card": "1234567890123", "pay_group": "DRV-F", "vehicle_id": None, "paid_by": None, "bank_no": None}
    it = view()["p1:hire:x"]
    assert it["new_code"] == "SB-PD054" and it["employee"] is None and it["block"] is None and it["near"] == []
    assert it["dest"] == "พนักงาน · เพิ่มคนใหม่ รหัส SB-PD054 (รหัสถัดไป) · ค่าแรง 400.00 ตั้งแต่ 12/12/2569"
    assert it["now"] == "ไม่พบในรายชื่อพนักงาน: ไม่มีชื่อ / ชื่อเล่น+นามสกุล ที่ใกล้เคียง · ไม่มีคนเริ่มงานวันที่ 12/12/2569 ที่สระบุรี"
    assert [p[0] for p in it["picks"]["pay_group"]][:1] == [""] and ["DRV-F", "พขร. หน้าโรง (รายวัน)"] in [p[:2] for p in it["picks"]["pay_group"]]
    assert it["picks"]["vehicle_id"] == [["", "ยังไม่ระบุ"], [uid(700), "#12 · 84-4607"]]         # his branch, no main driver yet
    assert it["picks"]["paid_by"] == [["", "ยังไม่ระบุ"], ["bank", "โอนธนาคาร"], ["cash", "เงินสด"]]


def test_an_applicant_already_on_the_staff_list_is_found_and_compared(db, box):  # noqa: F811
    items = box(OLD)
    assert items[0]["employee_code"] == "SB-PD053" and items[0]["match"] == "name"
    it = view()["p2:hire:SB-PD053"]
    assert it["employee"]["code"] == "SB-PD053" and it["block"] is None and it["now"].startswith("มีแล้ว ตรงกัน")
    assert it["dest"] == "พนักงาน · นายประพันธ์ เกิดมาก (SB-PD053) · ไม่เพิ่มคนใหม่ · เติม: กลุ่มคิดเงิน"      # the group his position has
    assert it["compare"] == [
        {"label": "ชื่อ - สกุล", "paper": "ประพันธ์ เกิดมาก", "system": "ประพันธ์ เกิดมาก (SB-PD053)", "same": True},
        {"label": "วันเริ่มงาน", "paper": "03/12/2569", "system": "03/12/2569", "same": True},
        {"label": "ค่าแรง / วัน", "paper": "400.00", "system": "400.00", "same": True},
        {"label": "ตำแหน่ง", "paper": "พนักงานขับรถหน้าโรง", "system": "พนักงานขับรถหน้าโรง", "same": True}]
    assert it["empty"] == ["pay_group", "paid_by", "bank_no", "id_card"]


def test_someone_there_with_nothing_left_to_fill_has_nothing_to_record(db, box, monkeypatch):  # noqa: F811
    from app import payroll_export
    db.t["employee_pay_rules"] = [{"employee_id": uid(53), "pay_group": "DRV-F", "paid_by": "bank"}]
    db.t["employee_private"] = [{"employee_id": uid(53), "id_card": "3456789012345"}]
    monkeypatch.setattr(payroll_export, "accounts", lambda: {uid(53): "111-2-33333-4"})
    box(OLD)
    it = view()["p2:hire:SB-PD053"]
    assert it["empty"] == [] and it["block"] == "มีแล้ว ตรงกัน — ไม่มีอะไรต้องบันทึก"
    assert "111-2-33333-4" not in json.dumps(it, ensure_ascii=False) and "3456789012345" not in json.dumps(it, ensure_ascii=False)


def test_a_different_start_day_or_wage_is_shown_and_never_changed_from_here(db, box):  # noqa: F811
    box({**OLD, "daily_rate": 420, "start_date": "2026-12-04"})
    it = view()["p2:hire:SB-PD053"]
    assert [c["same"] for c in it["compare"]] == [True, False, False, True]
    assert it["now"].startswith("มีแล้ว แต่ไม่ตรงกับกระดาษ: วันเริ่มงาน, ค่าแรง / วัน — แก้ที่หน้าพนักงาน") and it["notes"][-1]["warn"] is True
    inbox_hr.apply(FID, it["id"], {"fields": {"pay_group": "DRV-F"}}, "owner")              # filling what is empty still works
    assert emp(db, "SB-PD053")["start_date"] == "2026-12-03" and len(db.t["employee_rates"]) == 1


def test_someone_close_but_not_sure_is_named_and_the_owner_decides(db, box):  # noqa: F811
    box(hire(employee_name="ประพล เกิดมี", nickname="", start_date="2026-12-03"))
    it = view()["p1:hire:x"]
    assert it["employee"] is None and "ใกล้เคียง: นายประพันธ์ เกิดมาก (SB-PD053)" in it["now"] and "เริ่มงานวันเดียวกัน" in it["now"]
    assert [n["code"] for n in it["near"]] == ["SB-PD053"] and it["block"] == "มีคนชื่อใกล้เคียงในระบบ — เลือกคนเดิม หรือกด “คนใหม่” ก่อน"
    with pytest.raises(inbox.InboxError, match="ชื่อใกล้เคียง"):
        inbox_hr.apply(FID, it["id"], {}, "owner")                                       # never added on a guess
    inbox_hr.set_person(FID, it["id"], "")                                               # "คนใหม่"
    assert view()["p1:hire:x"]["block"] is None
    inbox_hr.set_person(FID, it["id"], "SB-PD053")                                       # ... or the one it is
    assert view()["p1:hire:x"]["employee"]["code"] == "SB-PD053"


# ------------------------------------------------------------------ บันทึก: the new person, once
def test_a_new_person_is_added_with_rate_rule_truck_and_id(db, box):  # noqa: F811
    box(hire(), LIC_NEW)
    inbox_hr.apply(FID, "p1:hire:x", {"fields": {"vehicle_id": uid(700), "paid_by": "bank", "bank_no": "123-4-56789-0"}}, "owner")
    e = emp(db, "SB-PD054")
    assert (e["full_name"], e["nickname"], e["branch"], e["position"], e["start_date"], e["phone"], e.get("probation_end")) == (
        "สมพล กลิ่นสุคนธ์", "เล็ก", "สระบุรี", "พนักงานขับรถหน้าโรง", "2026-12-12", "0961234567", None)
    rate = next(r for r in db.t["employee_rates"] if r["employee_id"] == e["id"])
    assert (rate["daily_rate"], rate["effective_from"], rate["kind"]) == (400.0, "2026-12-12", "normal")
    rule = next(r for r in db.t["employee_pay_rules"] if r["employee_id"] == e["id"])
    assert (rule["pay_group"], rule["paid_by"], rule["bank_account"]) == ("DRV-F", "bank", "123-4-56789-0")
    assert db.t["employee_private"] == [{"employee_id": e["id"], "id_card": "1234567890123", "id": db.t["employee_private"][0]["id"],
                                         "updated_at": db.t["employee_private"][0]["updated_at"]}]
    assert db.t["vehicles"][0]["main_driver_id"] == e["driver_id"] is not None
    done = {it["id"]: it for it in db.t["inbox_files"][0]["preview"]["hr_items"]}
    it = done["p1:hire:x"]
    assert (it["status"], it["employee_code"]) == ("applied", "SB-PD054")
    assert it["result"].startswith("นายสมพล กลิ่นสุคนธ์ (SB-PD054) · เพิ่มพนักงานใหม่ เริ่ม 12/12/2569 · ค่าแรง 400.00/วัน")
    assert "123-4-56789-0" not in it["result"] and "1234567890123" not in it["result"]          # never printed back
    assert done["p4:licence:x"]["employee_code"] == "SB-PD054"                               # his licence copy now knows whose it is
    with pytest.raises(inbox.InboxError, match="บันทึกรายการนี้ไปแล้ว"):
        inbox_hr.apply(FID, "p1:hire:x", {}, "owner")
    assert sum(1 for x in db.t["employees"] if x["full_name"] == "สมพล กลิ่นสุคนธ์") == 1


def test_a_trial_period_gives_the_probation_rate_and_its_last_day(db, box):  # noqa: F811
    box(hire(probation="yes"))
    inbox_hr.apply(FID, "p1:hire:x", {}, "owner")
    e = emp(db, "SB-PD054")
    assert e["probation_end"] == "2027-03-11" and next(r for r in db.t["employee_rates"] if r["employee_id"] == e["id"])["kind"] == "probation"


def test_someone_typed_in_meanwhile_is_never_added_twice(db, box):  # noqa: F811
    box(hire())
    db.t["employees"].append({"id": uid(54), "code": "SB-PD054", "full_name": "สมพล กลิ่นสุคนธ์", "nickname": "เล็ก", "branch": "สระบุรี",
                              "position": "พนักงานขับรถหน้าโรง", "status": "active", "start_date": "2026-12-12"})
    with pytest.raises(inbox.InboxError, match=r"มีคนนี้ในรายชื่อพนักงานแล้ว: .*SB-PD054"):
        inbox_hr.apply(FID, "p1:hire:x", {}, "owner")
    assert sum(1 for x in db.t["employees"] if x["full_name"] == "สมพล กลิ่นสุคนธ์") == 1


def test_a_name_read_unsure_must_be_fixed_or_confirmed_first(db, box):  # noqa: F811
    box(hire(employee_name="...พล กลิ่นสุคนธ์", name_unsure=True, unsure="ชื่อต้นอ่านไม่ชัด"))
    assert view()["p1:hire:x"]["name_unsure"] is True
    with pytest.raises(inbox.InboxError, match="ตรวจชื่อ - สกุลกับรูปก่อน"):
        inbox_hr.apply(FID, "p1:hire:x", {}, "owner")
    inbox_hr.apply(FID, "p1:hire:x", {"fields": {"full_name": "สมพล กลิ่นสุคนธ์"}}, "owner")
    assert emp(db, "SB-PD054")["full_name"] == "สมพล กลิ่นสุคนธ์"


def test_what_a_new_person_needs_is_asked_before_anything_is_written(db, box):  # noqa: F811
    box(hire(daily_rate=0, start_date=""))
    assert view()["p1:hire:x"]["block"] == "ใส่ วันเริ่มงาน, ค่าแรง / วัน ก่อน"
    for bad, say in (({"daily_rate": "400", "start_date": "2026-12-12", "paid_by": "cheque"}, "จ่ายทาง"),
                     ({"daily_rate": "400", "start_date": "2026-12-12", "id_card": "12"}, "เลขบัตร"),
                     ({"daily_rate": "400", "start_date": "2026-12-12", "pay_group": "", "paid_by": "bank"}, "กลุ่มคิดเงิน"),
                     ({"daily_rate": "400", "start_date": "2026-12-12", "vehicle_id": uid(1)}, "รถ")):
        with pytest.raises(inbox.InboxError, match=say):
            inbox_hr.apply(FID, "p1:hire:x", {"fields": bad}, "owner")
    assert emp(db, "SB-PD054") is None


def test_filling_what_is_empty_on_someone_already_there(db, box):  # noqa: F811
    box(OLD)
    inbox_hr.apply(FID, "p2:hire:SB-PD053", {"fields": {"pay_group": "DRV-F", "paid_by": "cash", "id_card": "3456789012345"}}, "owner")
    rule = db.t["employee_pay_rules"][0]
    assert (rule["employee_id"], rule["pay_group"], rule["paid_by"]) == (uid(53), "DRV-F", "cash")
    assert db.t["employee_private"][0]["id_card"] == "3456789012345"
    assert len([e for e in db.t["employees"] if e["code"].startswith("SB-PD")]) == 2          # nobody new
    assert "เติม: กลุ่มคิดเงิน, จ่ายทาง, เลขบัตรประชาชน" in db.t["inbox_files"][0]["preview"]["hr_items"][0]["result"]


def test_a_brother_or_someone_hired_long_ago_is_never_taken_for_the_applicant(db, box):  # noqa: F811
    people = db.t["employees"]
    assert inbox_hire.find("ประพันธ์ เกิดมาก", "", people, "2026-12-03")[0]["code"] == "SB-PD053"
    assert inbox_hire.find("ประพัน เกิดมาก", "", people, "2026-12-05")[0]["code"] == "SB-PD053"       # a clerk's spelling, a day typed late
    assert inbox_hire.find("หนุ่ย เกิดมาก", "หนุ่ย", people)[0]["code"] == "SB-PD053"                  # nickname + surname
    assert inbox_hire.find("ประสิทธิ์ เกิดมาก", "", people, "2026-12-03") == (None, None)            # the same surname: his brother
    assert inbox_hire.find("ประพันธ์ เกิดมาก", "", people, "2027-06-01") == (None, None)             # started half a year apart
    items = box(hire(employee_name="ประสิทธิ์ เกิดมาก", nickname="", start_date="2026-12-03"))
    assert items[0]["employee_code"] is None
    assert [n["code"] for n in view()["p1:hire:x"]["near"]] == ["SB-PD053"]                         # named, for the owner to say


def test_the_owner_may_say_it_is_a_new_person_after_all(db, box):  # noqa: F811
    box(OLD)
    inbox_hr.set_person(FID, "p2:hire:SB-PD053", "")
    it = view()["p2:hire:SB-PD053"]
    assert it["employee"] is None and it["new_code"] == "SB-PD054"
    assert it["block"] == "ใส่ ทดลองงาน (มี / ไม่มี) ก่อน"      # his call: the same name is no block now, only what the paper did not say
    assert "นายประพันธ์ เกิดมาก (SB-PD053)" in it["now"]


# ------------------------------------------------------------------ the licence copy -> the person's own ใบขับขี่ card
def test_a_licence_copy_of_someone_with_none_makes_the_card_and_keeps_the_picture(db, box):  # noqa: F811
    box(LIC_OLD)
    it = view()["p3:licence:SB-PD053"]
    assert it["now"] == "ยังไม่มีใบขับขี่ในระบบ" and it["dest"] == "ใบขับขี่ · นายประพันธ์ เกิดมาก (SB-PD053) · เพิ่ม หมดอายุ 22/07/2572 + รูปหน้า 3"
    inbox_hr.apply(FID, it["id"], {}, "owner")
    doc = db.t["company_docs"][0]
    assert (doc["kind"], doc["employee_id"], doc["doc_no"], doc["issued_on"], doc["expires_on"]) == ("driving", uid(53), "61001234", "2024-07-22", "2029-07-22")
    f = db.t["company_doc_files"][0]
    assert (f["doc_id"], f["current"], f["name"]) == (doc["id"], True, "Adobe Scan 27 Dec 2569 BE.pdf หน้า 3.jpg")
    assert db.files[f["storage_path"]].endswith(b"jpg-3")


def test_a_licence_already_there_gets_its_picture_and_a_different_date_is_the_owners_call(db, box):  # noqa: F811
    db.t["company_docs"] = [{"id": 7, "kind": "driving", "employee_id": uid(53), "doc_no": None, "issued_on": None, "expires_on": "2029-07-22", "active": True}]
    box(LIC_OLD)
    it = view()["p3:licence:SB-PD053"]
    assert it["now"] == "ในระบบมีแล้ว: หมดอายุ 22/07/2572 · ยังไม่มีรูป — ตรงกับสำเนา" and "แนบรูปหน้า 3" in it["dest"] and it["block"] is None
    inbox_hr.apply(FID, it["id"], {}, "owner")
    assert len(db.t["company_docs"]) == 1 and db.t["company_docs"][0]["doc_no"] == "61001234" and len(db.t["company_doc_files"]) == 1
    # read again with another date: amber, and บันทึก writes the date the owner leaves in the box
    box({**LIC_OLD, "expires_on": "2030-07-22"})
    it = view()["p3:licence:SB-PD053"]
    assert "ไม่ตรงกับสำเนา" in it["now"] and it["notes"][-1]["warn"] is True


def test_a_licence_with_picture_and_the_same_date_has_nothing_to_record(db, box):  # noqa: F811
    db.t["company_docs"] = [{"id": 7, "kind": "driving", "employee_id": uid(53), "doc_no": "61001234", "issued_on": "2024-07-22", "expires_on": "2029-07-22", "active": True}]
    db.t["company_doc_files"] = [{"id": 1, "doc_id": 7, "name": "x.jpg", "current": True}]
    box(LIC_OLD)
    assert view()["p3:licence:SB-PD053"]["block"] == "มีแล้ว ตรงกัน — ไม่มีอะไรต้องบันทึก"


def test_a_licence_of_nobody_yet_waits_for_its_person(db, box):  # noqa: F811
    box(LIC_NEW)
    assert view()["p4:licence:x"]["block"] == "เลือกพนักงานก่อน"


# ------------------------------------------------------------------ the ID number stays with who may see staff data
def test_the_id_number_is_not_sent_to_someone_without_the_staff_menu(db, box):  # noqa: F811
    box(hire(summary="สมัครงาน บัตร 1-2345-67890-12-3"))
    for access in ("none", "locked"):
        text = json.dumps(inbox.get(FID, True, access), ensure_ascii=False)
        assert "1234567890123" not in text and "67890" not in text and "0961234567" in text      # only the ID number is cut
    out = inbox.get(FID, True, "ok")
    assert view()["p1:hire:x"]["fields"]["id_card"] == "1234567890123"
    assert "hr_items" not in out["preview"]                                    # one copy of the items leaves the server: the checked one


def test_the_id_number_in_the_page_details_is_cut_too(db, box, monkeypatch):  # noqa: F811
    box(hire())
    row = db.t["inbox_files"][0]
    row["preview"]["ai_pages"][0]["details"] = "ชื่อ: สมพล\nเลขบัตรประชาชน: 1 2345 67890 12 3\nเบอร์: 0961234567"
    row["preview"]["ai_pages"][0]["summary"] = "ใบสมัครงาน สมพล บัตร 1 2345 67890 12 3"
    for access in ("none", "ok"):                    # the written facts are for the server's own read: they never leave it
        out = inbox.get(FID, True, access)
        assert all("details" not in pg for pg in out["preview"]["ai_pages"])
    assert "67890" not in json.dumps(inbox.get(FID, True, "none"), ensure_ascii=False)
    assert db.t["inbox_files"][0]["preview"]["ai_pages"][0]["details"].count("67890") == 1     # the stored read is untouched


def test_pure_parts():
    assert inbox_hire.next_code("SB-PD", [{"code": "SB-PD053"}, {"code": "sb-pd007"}, {"code": "SB-FR120"}]) == "SB-PD054"
    assert inbox_hire.code_prefix("แก่งคอย", "ผลิต") == "SB-KK" and inbox_hire.code_prefix("สระบุรี", "ผลิต") == "SB-FR"
    assert inbox_hire.id_digits("1-2345-67890-12-3") == "1234567890123" and inbox_hire.id_digits("12") is None and inbox_hire.id_digits("") is None
    assert inbox_hire.default_group("สระบุรี", "พนักงานขับรถหน้าโรง") == "DRV-F" and inbox_hire.default_group("แก่งคอย", "ผลิต") == "KK-PROD"
    assert inbox_hire.default_group("สระบุรี", "พนักงานขับรถสาย") is None          # which route group is the owner's call
    assert licences.KINDS["driving"]["label"] == "ใบขับขี่" and date(2026, 12, 27) == TODAY


# ------------------------------------------------------------------ the card on the check page (static/inboxcheck.js)
def test_the_card_shows_a_new_person_all_fields_and_someone_there_only_the_empty_ones(tmp_path):
    from tests.test_inbox_check_page import NODE, run
    if NODE is None:
        pytest.skip("Node is not installed")
    new = {"id": "n", "kind": "hire", "employee": None, "block": None, "fields": {"full_name": "สมพล", "branch": "สระบุรี"}, "near": [], "empty": None}
    old = {"id": "o", "kind": "hire", "employee_code": "SB-PD053", "employee": {"code": "SB-PD053"}, "block": "มีแล้ว ตรงกัน — เติมช่องที่ยังว่างก่อนถ้าจะบันทึก",
           "fields": {}, "empty": ["paid_by", "id_card"]}
    ask = {"id": "q", "kind": "hire", "employee": None, "block": "ชื่อใกล้เคียง", "hard": True, "fields": {}, "near": [{"code": "SB-PD053"}]}
    need = {"id": "m", "kind": "hire", "employee": None, "block": "ใส่ วันเริ่มงาน ก่อน", "fields": {}, "near": []}
    lic = {"id": "l", "kind": "licence", "employee": None, "block": "เลือกพนักงานก่อน", "fields": {}}
    got = run("""(() => {
      const names = (it) => ickHireFields(it).map((g) => g.map((f) => f[0]));
      const out = { kinds: [ICK_HR_KIND.hire, ICK_HR_KIND.licence], licence: ICK_HR_FIELDS.licence.map((f) => f[0]),
                    new: names(DATA.new), old: names(DATA.old),
                    blocked: [DATA.new, DATA.old, DATA.ask, DATA.need, DATA.lic].map((it) => ickHrBlocked(it)) };
      ickHrDraft(DATA.old, { paid_by: "cash" }); ickHrDraft(DATA.ask, { nickname: "x" }); ickHrDraft(DATA.need, { start_date: "2026-12-12" });
      ickHrDraft(DATA.lic, { expires_on: "2029-01-01" });
      out.after = [DATA.old, DATA.ask, DATA.need, DATA.lic].map((it) => ickHrBlocked(it));
      ickHr.nameOk.n = true;
      out.body = ickHrBody(DATA.new); out.body_old = ickHrBody(DATA.old);
      return out;
    })()""", {"new": new, "old": old, "ask": ask, "need": need, "lic": lic}, tmp_path)
    assert got["kinds"] == ["ใบสมัครงาน", "ใบขับขี่"] and got["licence"] == ["licence_no", "issued_on", "expires_on"]
    assert got["new"] == [["prefix", "full_name", "nickname", "branch", "position", "start_date", "daily_rate", "probation", "phone"],
                          ["pay_group", "vehicle_id", "paid_by", "bank_no", "id_card"]]
    assert got["old"] == [[], ["paid_by", "id_card"]]                    # nothing of the person's record, only what is empty there
    assert got["blocked"] == [False, True, True, True, True]
    assert got["after"] == [False, True, False, True]                    # a person to decide, or nobody picked, is not fixed by typing
    assert got["body"] == {"fields": {}, "employee_code": None, "name_ok": True}
    assert got["body_old"] == {"fields": {"paid_by": "cash"}, "employee_code": "SB-PD053"}
