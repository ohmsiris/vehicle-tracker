"""Owner, 25 Dec 2026: photos are never limited. The per-upload caps that were left (บิลซื้อของ 12 pages, ใบเบิก and ใบลงเวลา 10 files,
แนบไฟล์ 20) are gone; a long purchase bill is read a dozen pages at a time and joined. (บันทึกบิล: tests/test_events.py.)"""
import io
import sys
from pathlib import Path

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import acc_files
from app import purchase_extraction as px


def jpeg(i: int) -> bytes:
    out = io.BytesIO()
    Image.new("RGB", (60 + i, 40), "white").save(out, format="JPEG")
    return out.getvalue()


def part(**over):
    base = {"vendor_name": None, "vendor_tax_id": None, "vendor_phone": None, "bill_no": None, "date": None, "due_date": None, "vat_mode": "none",
            "subtotal": None, "discount": None, "vat_amount": None, "total": None, "line_items": [], "low_confidence_fields": []}
    return {**base, **over}


def ln(name):
    return {"description": name, "product_code": "", "quantity": 1, "unit": "ตัว", "unit_price": 10, "discount": None, "discount_pct": None,
            "line_total": 10, "low_confidence_fields": []}


def test_the_parts_of_a_long_bill_are_joined_into_one():
    one = part(vendor_name="สุขอนันต์", bill_no="IV001", date="2026-12-20", vat_mode="excluded", line_items=[ln("a"), ln("b")], low_confidence_fields=["date"])
    two = part(line_items=[ln("c")], subtotal=999)                                    # a page sum in the middle
    three = part(vendor_name="ร้านอื่น", line_items=[ln("d")], subtotal=40, vat_amount=2.8, total=42.8, vat_mode="excluded", low_confidence_fields=["total"])
    got = px.join_parts([one, two, three])
    assert [x["description"] for x in got["line_items"]] == ["a", "b", "c", "d"]      # every line, in page order
    assert (got["vendor_name"], got["bill_no"], got["date"]) == ("สุขอนันต์", "IV001", "2026-12-20")   # the top: the first part that has it
    assert (got["subtotal"], got["vat_amount"], got["total"]) == (40, 2.8, 42.8)      # the bottom: the last part that has it
    assert got["vat_mode"] == "excluded" and got["low_confidence_fields"] == ["date", "total"]
    assert set(got) == set(px.SCHEMA["required"])
    assert px.join_parts([part(), part()])["vat_mode"] == "none"


def test_a_bill_of_up_to_a_dozen_pages_is_one_read_and_a_longer_one_is_read_in_groups(monkeypatch):
    asked = []

    def once(files, ask):
        asked.append((len(files), ask))
        return part(vendor_name=f"v{len(asked)}", line_items=[ln(f"{d!r}") for d, _m in files]), {"input_tokens": 10, "output_tokens": 1}
    monkeypatch.setattr(px, "_read_once", once)
    monkeypatch.setattr(px, "PARALLEL_READS", 1)                                      # in order, so `asked` is too
    bill, usage = px.read_bill([(b"%d" % i, "image/jpeg") for i in range(12)])
    assert [n for n, _ in asked] == [12] and "pages" not in asked[0][1] and usage == {"input_tokens": 10, "output_tokens": 1}
    asked.clear()
    bill, usage = px.read_bill([(b"%d" % i, "image/jpeg") for i in range(30)])
    assert [n for n, _ in asked] == [12, 12, 6] and usage == {"input_tokens": 30, "output_tokens": 3}
    assert "pages 1 to 12 of 30" in asked[0][1] and "pages 25 to 30 of 30" in asked[2][1]
    assert [x["description"] for x in bill["line_items"]] == [repr(b"%d" % i) for i in range(30)]


def _client(monkeypatch):
    from fastapi.testclient import TestClient

    from app import main
    object.__setattr__(main.settings, "app_token", "secret")
    object.__setattr__(main.settings, "anthropic_api_key", "k")
    monkeypatch.setattr(main.supabase, "configured", lambda: True)
    return main, TestClient(main.app)


def _files(n):
    return [("files", (f"p{i}.jpg", jpeg(i), "image/jpeg")) for i in range(n)]


def test_the_purchase_bill_calls_take_any_number_of_pages(monkeypatch):
    main, client = _client(monkeypatch)
    seen = {}
    monkeypatch.setattr(main, "read_purchase_bill", lambda prepared: seen.update(read=len(prepared)) or (part(), {}))
    monkeypatch.setattr(main.purchasing, "has_v16", lambda: False)
    monkeypatch.setattr(main.purchasing, "draft_from_extraction", lambda ex, items: ex)
    assert client.post("/api/purchases/extract?token=secret", files=_files(20)).status_code == 200 and seen["read"] == 20
    monkeypatch.setattr(main.purchasing, "save_bill", lambda data, raws, **k: seen.update(saved=len(raws)) or {"id": "b"})
    monkeypatch.setattr(main.stock_suggest, "suggest_soon", lambda: None)
    assert client.post("/api/purchases?token=secret", data={"payload": "{}"}, files=_files(20)).status_code == 200 and seen["saved"] == 20


def test_the_scan_calls_take_any_number_of_files_and_pass_hold(monkeypatch):
    main, client = _client(monkeypatch)
    from app import advances, timeslip
    seen = []
    monkeypatch.setattr(advances, "add_scan", lambda sid, files, who, start_thread=True, hold=False: seen.append(("adv", len(files), hold)) or {})
    monkeypatch.setattr(timeslip, "add_scan", lambda sid, files, who, replace=None, start_thread=True, hold=False:
                        seen.append(("ts", len(files), replace, start_thread, hold)) or {})
    monkeypatch.setattr(main.employees, "check_pin", lambda pin: None)
    assert client.post("/api/advances/1/scan?token=secret&hold=1", files=_files(25)).status_code == 200
    assert client.post("/api/advances/1/scan?token=secret", files=_files(11)).status_code == 200
    assert client.post("/api/attendance/slips/1/scan?token=secret&hold=1", files=_files(25)).status_code == 200
    assert client.post("/api/attendance/slips/1/scan?token=secret&replace=7", files=_files(1)).status_code == 200
    assert seen == [("adv", 25, True), ("adv", 11, False), ("ts", 25, None, True, True), ("ts", 1, 7, True, False)]


def test_accounting_files_take_any_number(monkeypatch):
    files = [(f"f{i}.pdf", b"%d" % i) for i in range(45)]
    rows = acc_files.clean_upload("electricity", "2026-12-0", "all", files, feeds={"electricity"}, branches=("สระบุรี",))
    assert len(rows) == 45
    main, client = _client(monkeypatch)
    seen = {}
    monkeypatch.setattr(acc_files, "upload", lambda feed, period, branch, raws: seen.update(n=len(raws)) or [])
    r = client.post("/api/accounts/files?token=secret", data={"feed": "electricity", "period": "2026-12-0", "branch": "all"}, files=_files(45))
    assert r.status_code == 200 and seen["n"] == 45
