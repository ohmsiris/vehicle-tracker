import io
import json
import sys
import uuid
from datetime import date, timedelta
from pathlib import Path

import pytest
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import events, supabase

VEHICLE = str(uuid.uuid4())


def jpeg(color="white", size=(60, 40)) -> bytes:
    out = io.BytesIO()
    Image.new("RGB", size, color).save(out, format="JPEG")
    return out.getvalue()


class FakeSupabase:
    """Stands in for app.supabase: records every call, fails on demand."""

    def __init__(self):
        self.uploads, self.deleted, self.rpcs = [], [], []
        self.vehicle_exists = True
        self.existing_attachments = []   # rows returned for the duplicate check
        self.fail_rpc = False
        self.fail_upload_at = None       # 0-based upload number to fail on

    def select(self, table, params=None):
        if table == "vehicles":
            return [{"id": VEHICLE}] if self.vehicle_exists else []
        if table == "event_attachments":
            return self.existing_attachments
        raise AssertionError(table)

    def storage_upload(self, path, data, content_type):
        if self.fail_upload_at is not None and len(self.uploads) == self.fail_upload_at:
            raise supabase.SupabaseError("upload boom")
        self.uploads.append((path, content_type, len(data)))

    def storage_delete(self, paths):
        self.deleted.extend(paths)

    def rpc(self, fn, args):
        if self.fail_rpc:
            raise supabase.SupabaseError("rpc boom")
        self.rpcs.append((fn, args))
        return args["p"]["event_id"]

    def public_url(self, path):
        return f"https://x.supabase.co/storage/v1/object/public/event-files/{path}"


@pytest.fixture
def fake(monkeypatch):
    f = FakeSupabase()
    for name in ("select", "storage_upload", "storage_delete", "rpc", "public_url"):
        monkeypatch.setattr(events.supabase, name, getattr(f, name))
    return f


def payload(**over):
    base = {
        "vehicle_id": VEHICLE,
        "source": "bill",
        "event": {"event_date": date.today().isoformat(), "mileage": 650316, "vendor": "อู่", "total_cost": 3000,
                  "low_confidence_fields": ["mileage"]},
        "line_items": [
            {"file_index": 0, "description": "ผ้าเบรก", "category": "เบรก", "quantity": 2, "unit": "ชิ้น", "unit_cost": 1000, "line_total": 2000},
            {"file_index": 0, "description": "ค่าแรง", "category": "ค่าแรง", "line_total": 1000},
        ],
        "attachments": [{"type": "bill", "filename": "a.jpg"}, {"type": "reference_photo", "filename": "b.jpg"}],
        "bill_extractions": {"0": {"shop_name": "อู่"}},
    }
    base.update(over)
    return base


FILES = [("a.jpg", jpeg("white")), ("b.jpg", jpeg("gray"))]


def test_happy_path_uploads_then_saves_atomically(fake):
    result = events.save_event(payload(), FILES)
    assert len(fake.uploads) == 2 and len(fake.rpcs) == 1
    fn, args = fake.rpcs[0]
    p = args["p"]
    assert fn == "save_maintenance_event" and p["event_id"] == result["event_id"]
    # every stored object lives under <event_id>/ and has a matching attachment row
    paths = [a["storage_path"] for a in p["attachments"]]
    assert paths == [u[0] for u in fake.uploads]
    assert all(path.startswith(result["event_id"] + "/") and path.endswith(".jpg") for path in paths)
    # lines point at the bill attachment's id; numbering is 1..n
    bill_id = p["attachments"][0]["id"]
    assert [ln["attachment_id"] for ln in p["line_items"]] == [bill_id, bill_id]
    assert [ln["line_number"] for ln in p["line_items"]] == [1, 2]
    # the raw extraction travels with the bill, not the reference photo
    assert p["attachments"][0]["extraction"] == {"shop_name": "อู่"} and p["attachments"][1]["extraction"] is None
    assert p["low_confidence_fields"] == ["mileage"]
    assert [a["type"] for a in result["attachments"]] == ["bill", "reference_photo"]
    assert fake.deleted == []


def test_rpc_failure_removes_uploaded_files(fake):
    fake.fail_rpc = True
    with pytest.raises(supabase.SupabaseError):
        events.save_event(payload(), FILES)
    assert sorted(fake.deleted) == sorted(u[0] for u in fake.uploads) and len(fake.deleted) == 2


def test_upload_failure_removes_the_ones_already_uploaded(fake):
    fake.fail_upload_at = 1
    with pytest.raises(supabase.SupabaseError):
        events.save_event(payload(), FILES)
    assert fake.rpcs == [] and fake.deleted == [fake.uploads[0][0]]


def test_duplicate_bill_is_caught_and_can_be_overridden(fake):
    fake.existing_attachments = [{"event_id": "evt-old", "sha256": __import__("hashlib").sha256(FILES[0][1]).hexdigest(), "created_at": "2026-10-01T00:00:00Z"}]
    with pytest.raises(events.DuplicateBill) as exc:
        events.save_event(payload(), FILES)
    assert exc.value.duplicates[0]["event_id"] == "evt-old" and exc.value.duplicates[0]["filename"] == "a.jpg"
    assert fake.uploads == [] and fake.rpcs == []          # nothing written
    events.save_event(payload(), FILES, allow_duplicates=True)
    assert len(fake.rpcs) == 1


def test_reference_photos_are_not_duplicate_checked(fake):
    fake.existing_attachments = [{"event_id": "x", "sha256": "irrelevant", "created_at": "t"}]
    events.save_event(payload(), FILES)   # hashes don't match, and refs are never looked up anyway
    assert len(fake.rpcs) == 1


def test_manual_entry_needs_no_files(fake):
    p = payload(source="manual", attachments=[], bill_extractions={},
                line_items=[{"description": "เปลี่ยนน้ำมันเครื่อง", "category": "ไส้กรองและของเหลว"}])
    p["event"]["performed_by"] = "ช่างเอ๋"
    events.save_event(p, [])
    sent = fake.rpcs[0][1]["p"]
    assert sent["source"] == "manual" and sent["performed_by"] == "ช่างเอ๋" and sent["attachments"] == []
    assert sent["line_items"][0]["attachment_id"] is None


def test_only_a_discount_line_may_be_negative(fake):
    p = payload()                                           # owner, 10 Dec 2026: "ส่วนลดคูปองเงินสด / Cash Coupon" -5,000 on a bill
    p["line_items"].append({"description": "ส่วนลดคูปองเงินสด / Cash Coupon", "category": "ส่วนลด", "line_total": -5000})
    events.save_event(p, FILES)
    assert len(fake.rpcs) == 1
    p = payload()                                           # a minus anywhere else (an AI misreading) is refused, never saved
    p["line_items"].append({"description": "ส่วนลดคูปองเงินสด", "category": "อื่นๆ", "line_total": -5000})
    with pytest.raises(events.InvalidEvent, match="ส่วนลด"):
        events.save_event(p, FILES)
    p = payload()                                           # and a ส่วนลด line that is positive is refused too
    p["line_items"].append({"description": "ส่วนลด", "category": "ส่วนลด", "line_total": 5000})
    with pytest.raises(events.InvalidEvent, match="ติดลบ"):
        events.save_event(p, FILES)
    p = payload()
    p["event"]["total_cost"] = -1
    with pytest.raises(events.InvalidEvent, match="ติดลบ"):
        events.save_event(p, FILES)
    p = payload()
    p["line_items"][0]["quantity"] = -2
    with pytest.raises(events.InvalidEvent, match="ติดลบ"):
        events.save_event(p, FILES)


@pytest.mark.parametrize("mutate, fragment", [
    (lambda p: p.update(vehicle_id="nope"), "เลือกรถ"),
    (lambda p: p.update(source="weird"), "ประเภทรายการ"),
    (lambda p: p["event"].update(event_date="31/12/2026"), "วันที่ไม่ถูกต้อง"),
    (lambda p: p["event"].update(event_date=(date.today() + timedelta(days=30)).isoformat()), "อนาคต"),
    (lambda p: p["event"].update(mileage=-5), "ติดลบ"),
    (lambda p: p["event"].update(total_cost="abc"), "ไม่ถูกต้อง"),
    (lambda p: p.update(line_items=[]), "อย่างน้อย 1 รายการ"),
    (lambda p: p["line_items"][0].update(description="  "), "ยังไม่ได้ใส่ชื่อ"),
    (lambda p: p["line_items"][0].update(category="ของแปลก"), "หมวด"),
    (lambda p: p["line_items"][0].update(file_index=1), "ไม่มีอยู่"),     # index 1 is a reference photo
    (lambda p: p["line_items"][0].update(file_index=9), "ไม่มีอยู่"),
    (lambda p: p.update(attachments=[{"type": "reference_photo", "filename": "a.jpg"}, {"type": "reference_photo", "filename": "b.jpg"}]), "ไฟล์บิล"),
    (lambda p: p.update(attachments=[{"type": "bill", "filename": "a.jpg"}]), "จำนวนไฟล์"),
])
def test_validation_rejects_bad_payloads_before_touching_anything(fake, mutate, fragment):
    p = payload()
    mutate(p)
    # line_items referencing a ref photo must be rejected even when counts match
    with pytest.raises(events.InvalidEvent) as exc:
        events.save_event(p, FILES)
    assert fragment in str(exc.value)
    assert fake.uploads == [] and fake.rpcs == []


def test_unknown_vehicle_rejected(fake):
    fake.vehicle_exists = False
    with pytest.raises(events.InvalidEvent):
        events.save_event(payload(), FILES)
    assert fake.uploads == []


def test_non_image_file_rejected_with_its_name(fake):
    with pytest.raises(events.InvalidEvent) as exc:
        events.save_event(payload(), [("a.jpg", b"not an image"), FILES[1]])
    assert "a.jpg" in str(exc.value) and fake.uploads == []


# ------------------------------------------------------------------ endpoint
def _client(monkeypatch):
    from fastapi.testclient import TestClient

    from app import main
    object.__setattr__(main.settings, "app_token", "secret")
    monkeypatch.setattr(main.supabase, "configured", lambda: True)
    return main, TestClient(main.app)


def _post(client, p, files=FILES, **extra):
    return client.post(
        "/api/events?token=secret",
        data={"payload": json.dumps(p), **extra},
        files=[("files", (n, d, "image/jpeg")) for n, d in files],
    )


def test_endpoint_status_mapping(monkeypatch):
    main, client = _client(monkeypatch)

    monkeypatch.setattr(main.events, "save_event", lambda data, raws, allow_duplicates=False: {"event_id": "e1", "attachments": []})
    assert _post(client, payload()).json() == {"event_id": "e1", "attachments": []}
    assert client.post("/api/events", data={"payload": "{}"}).status_code == 403
    assert client.post("/api/events?token=secret", data={"payload": "not json"}).status_code == 400

    def invalid(*a, **k): raise events.InvalidEvent("ยังไม่ได้เลือกรถ")
    monkeypatch.setattr(main.events, "save_event", invalid)
    r = _post(client, payload())
    assert r.status_code == 422 and "เลือกรถ" in r.json()["detail"]

    def dup(*a, **k): raise events.DuplicateBill([{"filename": "a.jpg", "event_id": "old", "saved_at": "t"}])
    monkeypatch.setattr(main.events, "save_event", dup)
    r = _post(client, payload())
    assert r.status_code == 409 and r.json()["duplicates"][0]["event_id"] == "old"

    def boom(*a, **k): raise supabase.SupabaseError("secret internals")
    monkeypatch.setattr(main.events, "save_event", boom)
    r = _post(client, payload())
    assert r.status_code == 502 and "internals" not in r.text     # details stay in the log, not the response


def test_endpoint_passes_allow_duplicates_flag(monkeypatch):
    main, client = _client(monkeypatch)
    seen = {}
    monkeypatch.setattr(main.events, "save_event", lambda data, raws, allow_duplicates=False: seen.update(flag=allow_duplicates) or {"event_id": "e", "attachments": []})
    _post(client, payload(), allow_duplicates="true")
    assert seen["flag"] is True


def test_endpoint_503_when_supabase_unconfigured():
    from fastapi.testclient import TestClient

    from app import main
    object.__setattr__(main.settings, "app_token", "secret")
    r = TestClient(main.app).post("/api/events?token=secret", data={"payload": "{}"})
    assert r.status_code == 503


def test_same_file_twice_in_one_batch_is_a_clear_error_not_a_db_failure(fake):
    same = jpeg("white")
    p = payload(source="manual", bill_extractions={},
                attachments=[{"type": "reference_photo", "filename": "a.jpg"}, {"type": "reference_photo", "filename": "b.jpg"}],
                line_items=[{"description": "x"}])
    with pytest.raises(events.InvalidEvent) as exc:
        events.save_event(p, [("a.jpg", same), ("b.jpg", same)])
    assert "b.jpg" in str(exc.value) and "a.jpg" in str(exc.value)
    assert fake.uploads == [] and fake.rpcs == []


# ------------------------------------------- closing repair requests with a bill
def test_bill_can_close_requests_of_its_own_truck(fake, monkeypatch):
    rid = str(uuid.uuid4())
    original = fake.select

    def select(table, params=None):
        if table == "repair_requests":
            assert params["vehicle_id"] == f"eq.{VEHICLE}"          # scoped to THIS truck
            return [{"id": rid}]
        return original(table, params)
    monkeypatch.setattr(events.supabase, "select", select)
    events.save_event(payload(fixes_request_ids=[rid]), FILES)
    assert fake.rpcs[0][1]["p"]["fixes_request_ids"] == [rid]


def test_bill_cannot_close_another_trucks_request(fake, monkeypatch):
    rid = str(uuid.uuid4())
    original = fake.select
    monkeypatch.setattr(events.supabase, "select", lambda t, p=None: [] if t == "repair_requests" else original(t, p))
    with pytest.raises(events.InvalidEvent) as exc:
        events.save_event(payload(fixes_request_ids=[rid]), FILES)
    assert "ไม่ใช่ของรถคันนี้" in str(exc.value)
    assert fake.uploads == [] and fake.rpcs == []


@pytest.mark.parametrize("bad", ["not-a-list", ["not-a-uuid"], ["x'; drop table"]])
def test_fixes_request_ids_must_be_uuids(fake, bad):
    with pytest.raises(events.InvalidEvent):
        events.save_event(payload(fixes_request_ids=bad), FILES)
    assert fake.uploads == [] and fake.rpcs == []


# ------------------------------------------------ พ.ศ. typed where ค.ศ. is expected
def test_buddhist_year_in_the_event_date_gets_a_specific_message(fake):
    p = payload()
    p["event"]["event_date"] = "2569-10-20"        # พ.ศ. 2569 = ค.ศ. 2026
    with pytest.raises(events.InvalidEvent) as exc:
        events.save_event(p, FILES)
    msg = str(exc.value)
    assert "พ.ศ." in msg and "2026" in msg and "อนาคต" not in msg      # says what's wrong, not just "future date"
    assert fake.uploads == [] and fake.rpcs == []


# ------------------------------------------------- manual entries (no bill) + typed summary
def manual_payload(**over):
    p = {"vehicle_id": VEHICLE, "source": "manual",
         "event": {"event_date": date.today().isoformat(), "performed_by": "ช่างเอ๋", "mileage": 480000, "total_cost": None, "summary": "ถ่ายน้ำมันเครื่อง"},
         "line_items": [{"description": "ถ่ายน้ำมันเครื่อง", "category": "ไส้กรองและของเหลว"}, {"description": "เปลี่ยนกรองเครื่อง", "category": "ไส้กรองและของเหลว", "line_total": 250}],
         "attachments": [], "bill_extractions": {}}
    p.update(over)
    return p


def test_manual_entry_saves_with_no_files_and_no_prices(fake, monkeypatch):
    updates = []
    monkeypatch.setattr(events.supabase, "update", lambda t, m, v: updates.append((t, m, v)) or [{}])
    monkeypatch.setattr(events.history, "_has_summary", lambda: True)
    r = events.save_event(manual_payload(), [])
    sent = fake.rpcs[0][1]["p"]
    assert sent["source"] == "manual" and sent["performed_by"] == "ช่างเอ๋" and sent["attachments"] == [] and sent["vendor"] is None
    assert [l["line_total"] for l in sent["line_items"]] == [None, 250]            # prices are optional for the mechanic's work
    assert all(l["attachment_id"] is None for l in sent["line_items"])
    # the summary typed on the form is stored (the save function itself doesn't take one)
    assert updates == [("maintenance_events", {"id": f"eq.{r['event_id']}"}, {"summary": "ถ่ายน้ำมันเครื่อง"})]


def test_manual_entry_can_carry_reference_photos_only(fake, monkeypatch):
    monkeypatch.setattr(events.supabase, "update", lambda *a: [{}])
    monkeypatch.setattr(events.history, "_has_summary", lambda: True)
    p = manual_payload(attachments=[{"type": "reference_photo", "filename": "a.jpg"}])
    events.save_event(p, [("a.jpg", jpeg("white"))])
    assert [a["type"] for a in fake.rpcs[0][1]["p"]["attachments"]] == ["reference_photo"]
    assert len(fake.uploads) == 1


def test_manual_entry_can_close_a_requests_of_that_truck(fake, monkeypatch):
    rid = str(uuid.uuid4())
    original = fake.select
    monkeypatch.setattr(events.supabase, "select", lambda t, p=None: [{"id": rid}] if t == "repair_requests" else original(t, p))
    monkeypatch.setattr(events.supabase, "update", lambda *a: [{}])
    monkeypatch.setattr(events.history, "_has_summary", lambda: True)
    events.save_event(manual_payload(fixes_request_ids=[rid]), [])
    assert fake.rpcs[0][1]["p"]["fixes_request_ids"] == [rid]


def test_no_summary_typed_means_no_extra_write(fake, monkeypatch):
    def nope(*a): raise AssertionError("must not write a summary when none was typed")
    monkeypatch.setattr(events.supabase, "update", nope)
    p = manual_payload()
    p["event"]["summary"] = "   "
    events.save_event(p, [])
    assert len(fake.rpcs) == 1


def test_summary_write_failure_never_loses_the_saved_repair(fake, monkeypatch):
    def boom(*a): raise supabase.SupabaseError("column missing")
    monkeypatch.setattr(events.supabase, "update", boom)
    monkeypatch.setattr(events.history, "_has_summary", lambda: True)
    assert events.save_event(manual_payload(), [])["event_id"]                     # saved; the summary just didn't stick


def test_no_summary_write_before_schema_v4(fake, monkeypatch):
    monkeypatch.setattr(events.history, "_has_summary", lambda: False)
    monkeypatch.setattr(events.supabase, "update", lambda *a: (_ for _ in ()).throw(AssertionError("column doesn't exist yet")))
    events.save_event(manual_payload(), [])


def test_overlong_summary_is_refused_before_anything_is_written(fake):
    p = manual_payload()
    p["event"]["summary"] = "ก" * 501
    with pytest.raises(events.InvalidEvent):
        events.save_event(p, [])
    assert fake.rpcs == [] and fake.uploads == []


# ------------------------------------------- any number of photos on one bill (owner, 25 Dec 2026: 20+ photos were refused as "too many files")
def test_endpoint_takes_any_number_of_files(monkeypatch):
    main, client = _client(monkeypatch)
    seen = {}
    monkeypatch.setattr(main.events, "save_event", lambda data, raws, allow_duplicates=False: seen.update(n=len(raws)) or {"event_id": "e", "attachments": []})
    files = [(f"p{i}.jpg", jpeg(size=(60 + i, 40))) for i in range(30)]
    assert _post(client, payload(), files=files).status_code == 200
    assert seen["n"] == 30


def test_endpoint_adds_any_number_of_photos_to_a_saved_bill(monkeypatch):
    main, client = _client(monkeypatch)
    seen = {}
    monkeypatch.setattr(main.events, "add_files", lambda eid, raws, kind="reference_photo", skip_same=False: seen.update(n=len(raws), kind=kind, skip=skip_same) or [])
    files = [("files", (f"p{i}.jpg", jpeg(size=(60 + i, 40)), "image/jpeg")) for i in range(25)]
    r = client.post("/api/events/e1/files?token=secret", data={"skip_same": "true"}, files=files)
    assert r.status_code == 200 and seen == {"n": 25, "kind": "reference_photo", "skip": True}
    client.post("/api/events/e1/files?token=secret", files=files[:1])
    assert seen["skip"] is False                         # the truck page's "+ เพิ่มรูป" still names a photo the bill already has


def test_add_files_passes_over_a_photo_the_bill_already_has(fake, monkeypatch):
    import hashlib
    eid = str(uuid.uuid4())
    old, new = jpeg("white"), jpeg("red")
    rows = []
    monkeypatch.setattr(events.supabase, "select", lambda table, params=None: [{"id": eid}] if table == "maintenance_events"
                        else [{"sha256": hashlib.sha256(old).hexdigest(), "sort_order": 3}])
    monkeypatch.setattr(events.supabase, "insert", lambda table, r: rows.extend(r), raising=False)

    with pytest.raises(events.InvalidEvent) as exc:      # as before: refused by name
        events.add_files(eid, [("old.jpg", old), ("new.jpg", new)])
    assert "old.jpg" in str(exc.value) and fake.uploads == [] and rows == []

    out = events.add_files(eid, [("old.jpg", old), ("new.jpg", new), ("new2.jpg", new)], skip_same=True)
    assert len(out) == 1 and len(fake.uploads) == 1 and [r["sort_order"] for r in rows] == [4]
    assert events.add_files(eid, [("old.jpg", old)], skip_same=True) == [] and len(fake.uploads) == 1
