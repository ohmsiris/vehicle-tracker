"""The LINE group chat, recorded silently (app/line_log.py, owner 1 Dec 2026): LINE's signature is the gate, every event is stored,
nothing is ever sent back, the small log is the owner's only."""
import base64
import hashlib
import hmac
import json

import pytest
from fastapi.testclient import TestClient

from app import line_log, main, supabase

SECRET = "line-test-secret"


def sign(body: bytes) -> str:
    return base64.b64encode(hmac.new(SECRET.encode(), body, hashlib.sha256).digest()).decode()


@pytest.fixture
def env(monkeypatch):
    monkeypatch.setenv("LINE_CHANNEL_SECRET", SECRET)
    monkeypatch.setenv("LINE_CHANNEL_ACCESS_TOKEN", "line-access")
    monkeypatch.delenv("LINE_LOG", raising=False)
    line_log._names.clear()
    rows, updates, uploads, calls = [], [], [], []

    def insert(table, new, **kw):
        assert table == "line_messages"
        out = [{**r, "id": len(rows) + i + 1} for i, r in enumerate(new)]
        rows.extend(out)
        return out

    class Resp:
        def __init__(self, url):
            self.url, self.status_code, self.content = url, 200, b"PHOTO"
            self.headers = {"content-type": "image/jpeg"}

        def json(self):
            return {"displayName": "สมชาย"}

        def raise_for_status(self):
            pass

    def get(url, **kw):
        calls.append(url)
        return Resp(url)

    monkeypatch.setattr(supabase, "insert", insert)
    monkeypatch.setattr(supabase, "update", lambda t, m, v: updates.append((t, m, v)) or [])
    monkeypatch.setattr(supabase, "storage_upload", lambda path, data, ct, upsert=False, bucket=None: uploads.append((path, data, bucket)))
    monkeypatch.setattr(line_log.httpx, "get", get)
    monkeypatch.setattr(line_log.httpx, "post", lambda *a, **k: pytest.fail("never sends anything to LINE"))
    return {"rows": rows, "updates": updates, "uploads": uploads, "calls": calls}


EVENTS = [{"type": "message", "timestamp": 1764556800000, "source": {"type": "group", "groupId": "G1", "userId": "U1"},
           "replyToken": "r1", "message": {"type": "text", "id": "m1", "text": "รถ 27 ยางแตก"}},
          {"type": "message", "timestamp": 1764556801000, "source": {"type": "group", "groupId": "G1", "userId": "U2"},
           "replyToken": "r2", "message": {"type": "image", "id": "m2"}}]


def test_the_webhook_stores_every_event_and_its_photo_and_never_replies(env):
    c = TestClient(main.app)
    body = json.dumps({"events": EVENTS}).encode()
    r = c.post("/api/line/webhook", content=body, headers={"X-Line-Signature": sign(body), "Content-Type": "application/json"})
    assert r.status_code == 200 and r.json() == {"status": "ok"}
    assert [(x["message_type"], x["text"], x["group_id"], x["user_id"]) for x in env["rows"]] == [
        ("text", "รถ 27 ยางแตก", "G1", "U1"), ("image", None, "G1", "U2")]
    assert env["rows"][0]["event_at"].startswith("2025-12-01") and env["rows"][1]["raw"]["message"]["id"] == "m2"
    assert env["uploads"] == [("line/2025-12-01/m2.jpg", b"PHOTO", supabase.PRIVATE_BUCKET)]          # the private bucket
    assert ("line_messages", {"id": "eq.2"}, {"display_name": "สมชาย", "media_path": "line/2025-12-01/m2.jpg"}) in env["updates"]
    assert all("api.line.me/v2/bot/message/reply" not in u and "push" not in u for u in env["calls"])


def test_lines_verify_call_is_answered_and_a_bad_signature_refused(env, monkeypatch):
    c = TestClient(main.app)
    empty = json.dumps({"destination": "x", "events": []}).encode()
    assert c.post("/api/line/webhook", content=empty, headers={"X-Line-Signature": sign(empty)}).status_code == 200
    assert c.post("/api/line/webhook", content=empty, headers={"X-Line-Signature": "bad"}).status_code == 400
    assert env["rows"] == []
    monkeypatch.setenv("LINE_CHANNEL_SECRET", "")
    assert c.post("/api/line/webhook", content=empty, headers={"X-Line-Signature": sign(empty)}).status_code == 400   # no secret: refused


def test_line_log_off_stores_nothing_and_the_log_is_the_owners(env, monkeypatch):
    monkeypatch.setenv("LINE_LOG", "0")
    assert line_log.record(EVENTS) == 0 and env["rows"] == []
    object.__setattr__(main.settings, "app_token", "owner-code")          # restored by conftest
    monkeypatch.setattr(supabase, "select", lambda t, p=None: [{"id": 1, "text": "hi"}])
    c = TestClient(main.app)
    assert c.get("/api/line/log").status_code in (401, 403)
    r = c.get("/api/line/log", headers={"X-App-Token": "owner-code"})
    assert r.status_code == 200 and r.json()["rows"] == [{"id": 1, "text": "hi"}] and r.json()["on"] is False


def test_a_video_still_being_converted_is_left_for_the_retry_and_stored_later(env, monkeypatch):
    """2 Dec 2026: all 13 videos of the first night were missed -- LINE was still converting them. Not ready = no media yet; the
    background retry stores it once LINE says "succeeded"."""
    state = {"status": "processing"}

    class R:
        def __init__(self, url):
            self.url, self.status_code, self.headers = url, 200, {"content-type": "video/mp4"}
            self.content = b"" if url.endswith("/content") and state["status"] != "succeeded" else b"VIDEO"

        def json(self):
            return {"status": state["status"]} if self.url.endswith("/transcoding") else {"displayName": "khin"}

        def raise_for_status(self):
            pass

    monkeypatch.setattr(line_log.httpx, "get", lambda url, **kw: R(url))
    ev = {"type": "message", "timestamp": 1764556800000, "source": {"type": "group", "groupId": "G1", "userId": "U3"},
          "message": {"type": "video", "id": "v1", "duration": 7000}}
    assert line_log.record([ev]) == 1
    assert env["uploads"] == []                                     # not ready: nothing stored, the row has no media yet
    monkeypatch.setattr(supabase, "select", lambda t, p=None: [{"id": 1, "event_at": "2025-12-01T02:40:00+00:00", "raw": ev}])
    assert line_log.retry_media() == 0                              # still converting
    state["status"] = "succeeded"
    assert line_log.retry_media() == 1
    assert env["uploads"] == [("line/2025-12-01/v1.mp4", b"VIDEO", supabase.PRIVATE_BUCKET)]
    assert ("line_messages", {"id": "eq.1"}, {"media_path": "line/2025-12-01/v1.mp4"}) in env["updates"]
