"""A picked PDF of several pages can be read as one bill per page (owner, 16 Dec 2026): app.files.split_pdf and /api/pdf/pages."""
import base64

import pymupdf
import pytest

from app.files import UnsupportedFile, split_pdf


def _pdf(pages: int) -> bytes:
    doc = pymupdf.open()
    for i in range(pages):
        doc.new_page().insert_text((72, 72), f"bill {i + 1}")
    return doc.tobytes()


def test_split_gives_one_single_page_pdf_per_page_in_order():
    out = split_pdf(_pdf(3))
    assert len(out) == 3
    for i, raw in enumerate(out):
        d = pymupdf.open(stream=raw, filetype="pdf")
        assert d.page_count == 1 and f"bill {i + 1}" in d[0].get_text()


def test_one_page_pdf_comes_back_as_it_is():
    raw = _pdf(1)
    assert split_pdf(raw) == [raw]


def test_not_a_pdf_is_refused():
    with pytest.raises(UnsupportedFile):
        split_pdf(b"\xff\xd8\xff not a pdf")


def test_endpoint_owner_and_purchases_staff(monkeypatch):
    from fastapi.testclient import TestClient

    from app import main
    from app.config import settings
    object.__setattr__(settings, "app_token", "owner-code")
    monkeypatch.setattr(main.users, "session_user", lambda tok: {"name": "ญิ๋ง", "role": "staff", "menus": ["purchases"]} if tok == "u_buy" else None)
    c = TestClient(main.app)
    r = c.post("/api/pdf/pages", files={"file": ("scan.pdf", _pdf(2), "application/pdf")}, headers={"X-App-Token": "owner-code"})
    assert r.status_code == 200 and r.json()["pages"] == 2
    assert pymupdf.open(stream=base64.b64decode(r.json()["files"][1]), filetype="pdf").page_count == 1
    one = c.post("/api/pdf/pages", files={"file": ("one.pdf", _pdf(1), "application/pdf")}, headers={"X-App-Token": "u_buy"}).json()
    assert one == {"pages": 1, "files": []}
    assert c.post("/api/pdf/pages", files={"file": ("x.pdf", b"nope", "application/pdf")}, headers={"X-App-Token": "owner-code"}).status_code == 422
    assert c.post("/api/pdf/pages", files={"file": ("x.pdf", _pdf(2), "application/pdf")}, headers={"X-App-Token": "wrong"}).status_code == 403


def test_preview_draws_each_page_as_a_jpeg():
    from app.files import pdf_page_images
    out = pdf_page_images(_pdf(2))
    assert len(out) == 2 and all(p[:3] == b"\xff\xd8\xff" for p in out)
    with pytest.raises(UnsupportedFile):
        pdf_page_images(b"not a pdf")


def test_preview_endpoint_for_purchases_staff(monkeypatch):
    from fastapi.testclient import TestClient

    from app import main
    from app.config import settings
    object.__setattr__(settings, "app_token", "owner-code")
    monkeypatch.setattr(main.users, "session_user", lambda tok: {"name": "ญิ๋ง", "role": "staff", "menus": ["purchases"]} if tok == "u_buy" else None)
    c = TestClient(main.app)
    r = c.post("/api/pdf/preview", files={"file": ("scan.pdf", _pdf(3), "application/pdf")}, headers={"X-App-Token": "u_buy"})
    assert r.status_code == 200 and len(r.json()["pages"]) == 3
    assert base64.b64decode(r.json()["pages"][0])[:3] == b"\xff\xd8\xff"
