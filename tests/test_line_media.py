"""The LINE group's photos / videos are kept 7 days (app/line_media.py, owner 18 Dec 2026): what the cleaning review still needs is
never removed, checked cleaning photos are kept smaller, the message rows stay, one off switch, once a day in the daytime."""
from datetime import datetime
from io import BytesIO

import pytest
from fastapi.testclient import TestClient

from app import line_media as lm, main, supabase

NOW = datetime(2026, 12, 18, 10, 5)          # Bangkok


def photo_bytes(px=2000) -> bytes:
    from PIL import Image
    im = Image.effect_noise((px, px * 3 // 4), 80).convert("RGB")
    buf = BytesIO()
    im.save(buf, "JPEG", quality=95)
    return buf.getvalue()


def row(i, at, kind="image"):
    return {"id": i, "event_at": at, "message_type": kind, "media_path": f"line/{at[:10]}/{i}.{'mp4' if kind == 'video' else 'jpg'}",
            "media_cleanup": None}


# ------------------------------------------------------------------ decide (pure)
def test_a_photo_of_a_waiting_record_is_kept():
    assert lm.decide(row(1, "2026-12-05T10:00:00+07:00"), {"pending"}, set()) == "keep"
    assert lm.decide(row(1, "2026-12-05T10:00:00+07:00"), {"pending", "confirmed"}, set()) == "keep"


def test_every_photo_of_a_day_with_a_waiting_record_is_kept_for_the_picker():
    d = datetime(2026, 12, 5).date()
    assert lm.decide(row(1, "2026-12-05T10:00:00+07:00"), (), {d}) == "keep"
    # 02:00 on 06/12 still belongs to the working day 05/12 (the day changes at 04:00)
    assert lm.decide(row(2, "2026-12-06T02:00:00+07:00"), (), {d}) == "keep"
    assert lm.decide(row(3, "2026-12-06T05:00:00+07:00"), (), {d}) == "gone"
    # the database gives UTC: 2026-12-05T20:00Z is 03:00 on 06/12 Bangkok -> working day 05/12
    assert lm.decide(row(4, "2026-12-05T20:00:00+00:00"), (), {d}) == "keep"


def test_a_checked_cleaning_photo_is_kept_small_and_its_video_goes():
    assert lm.decide(row(1, "2026-12-05T10:00:00+07:00"), {"confirmed"}, set()) == "small"
    assert lm.decide(row(1, "2026-12-05T10:00:00+07:00"), {"rejected"}, set()) == "small"
    assert lm.decide(row(2, "2026-12-05T10:00:00+07:00", "video"), {"confirmed"}, set()) == "gone"


def test_everything_else_goes():
    assert lm.decide(row(1, "2026-12-05T10:00:00+07:00"), (), set()) == "gone"
    assert lm.decide(row(1, "2026-12-05T10:00:00+07:00"), {"dismissed"}, set()) == "gone"
    assert lm.decide(row(1, "2026-12-05T10:00:00+07:00"), {"void"}, set()) == "gone"


def test_a_row_with_no_time_is_never_removed():
    assert lm.decide({"id": 1, "event_at": None, "message_type": "image"}, (), set()) == "keep"


def test_shrink_makes_a_smaller_jpeg_and_leaves_what_it_cannot_read():
    from PIL import Image
    big = photo_bytes()
    small = lm.shrink(big)
    assert small and len(small) < len(big)
    assert max(Image.open(BytesIO(small)).size) == lm.SMALL_PX
    assert lm.shrink(b"not a picture") is None


def test_due_once_a_day_from_ten_and_a_failure_again_an_hour_later():
    assert not lm.due(datetime(2026, 12, 18, 9, 59), None)
    assert lm.due(datetime(2026, 12, 18, 10, 0), None)
    assert lm.due(NOW, {"at": "2026-12-17T10:01"})
    assert not lm.due(NOW, {"at": "2026-12-18T10:01"})
    assert not lm.due(datetime(2026, 12, 18, 10, 30), {"at": "2026-12-18T10:01", "failed": "x"})
    assert lm.due(datetime(2026, 12, 18, 11, 2), {"at": "2026-12-18T10:01", "failed": "x"})


# ------------------------------------------------------------------ run (against a fake database)
@pytest.fixture
def db(monkeypatch):
    big = photo_bytes()
    t = {
        "line_messages": [
            row(1, "2026-12-05T10:00:00+07:00"),                     # waiting record -> keep
            row(2, "2026-12-05T11:00:00+07:00"),                     # same day as a waiting record -> keep
            row(3, "2026-12-08T10:00:00+07:00"),                     # confirmed record -> small
            row(4, "2026-12-08T10:05:00+07:00", "video"),            # confirmed record's video -> gone
            row(5, "2026-12-08T12:00:00+07:00"),                     # nobody's -> gone
            row(6, "2026-12-09T09:00:00+07:00"),                     # detached from a confirmed record -> gone
            row(7, "2026-12-17T09:00:00+07:00"),                     # newer than 7 days -> not looked at
        ],
        "foh_clean": [{"id": 10, "status": "pending", "day": "2026-12-05"}, {"id": 11, "status": "confirmed", "day": "2026-12-08"},
                      {"id": 12, "status": "confirmed", "day": "2026-12-09"}],
        "foh_clean_photos": [{"clean_id": 10, "line_row_id": 1, "detached": False}, {"clean_id": 11, "line_row_id": 3, "detached": False},
                             {"clean_id": 11, "line_row_id": 4, "detached": False}, {"clean_id": 12, "line_row_id": 6, "detached": True}],
        "line_settings": [],
    }
    files = {r["media_path"]: big for r in t["line_messages"]}
    removed, uploads = [], {}

    def select(table, params=None):
        params = params or {}
        rows = list(t[table])
        if table == "line_messages":
            cutoff = params["event_at"][3:]
            rows = [r for r in rows if r["media_cleanup"] is None and datetime.fromisoformat(r["event_at"]) < datetime.fromisoformat(cutoff)]
        return [dict(r) for r in rows]

    def update(table, match, values):
        ids = match["id"]
        ids = [int(x) for x in ids[4:-1].split(",")] if ids.startswith("in.") else [int(ids[3:])]
        for r in t[table]:
            if r["id"] in ids:
                r.update(values)
        return []

    def insert(table, rows, **kw):
        t[table] = [r for r in t[table] if r["key"] not in {x["key"] for x in rows}] + rows
        return rows

    monkeypatch.setattr(supabase, "select", select)
    monkeypatch.setattr(supabase, "select_all", lambda table, params, **kw: select(table, params))
    monkeypatch.setattr(supabase, "update", update)
    monkeypatch.setattr(supabase, "insert", insert)
    monkeypatch.setattr(supabase, "storage_remove", lambda paths, bucket: removed.extend(paths))
    monkeypatch.setattr(supabase, "storage_download", lambda path, bucket: files[path])
    monkeypatch.setattr(supabase, "storage_upload", lambda path, data, ctype, upsert, bucket: uploads.__setitem__(path, data))
    lm._probe["ok"] = True
    return {"t": t, "removed": removed, "uploads": uploads, "big": big}


def test_run_keeps_what_the_review_needs_and_removes_the_rest(db):
    out = lm.run(NOW)
    by = {r["id"]: r for r in db["t"]["line_messages"]}
    assert sorted(db["removed"]) == sorted([by[4]["media_path"], by[5]["media_path"], by[6]["media_path"]])
    assert [by[i]["media_cleanup"] for i in range(1, 8)] == [None, None, "small", "gone", "gone", "gone", None]
    assert list(db["uploads"]) == [by[3]["media_path"]] and len(db["uploads"][by[3]["media_path"]]) < len(db["big"])
    assert out["removed"] == 3 and out["made_small"] == 1 and out["kept_waiting"] == 2 and out["errors"] == 0
    # the rows themselves are never deleted
    assert len(db["t"]["line_messages"]) == 7
    # a second run finds nothing new to do
    db["removed"].clear()
    again = lm.run(NOW)
    assert db["removed"] == [] and again["removed"] == 0 and again["made_small"] == 0 and again["kept_waiting"] == 2


def test_once_the_owner_has_checked_the_record_its_day_is_cleaned_up(db):
    db["t"]["foh_clean"][0]["status"] = "confirmed"
    lm.run(NOW)
    by = {r["id"]: r for r in db["t"]["line_messages"]}
    assert by[1]["media_cleanup"] == "small" and by[2]["media_cleanup"] == "gone"


def test_nothing_is_removed_when_the_cleaning_records_cannot_be_read(db, monkeypatch):
    real = supabase.select_all

    def broken(table, params, **kw):
        if table == "foh_clean":
            raise supabase.SupabaseError("down")
        return real(table, params)
    monkeypatch.setattr(supabase, "select_all", broken)
    with pytest.raises(supabase.SupabaseError):
        lm.run(NOW)
    assert db["removed"] == [] and db["uploads"] == {}


def test_a_failed_removal_is_not_marked_gone(db, monkeypatch):
    def refuse(paths, bucket):
        raise supabase.SupabaseError("refused")
    monkeypatch.setattr(supabase, "storage_remove", refuse)
    out = lm.run(NOW)
    assert out["errors"] == 1 and out["removed"] == 0
    assert not any(r["media_cleanup"] == "gone" for r in db["t"]["line_messages"])


def test_the_off_switch_stops_the_daily_run(db, monkeypatch):
    started = []
    monkeypatch.setattr(lm, "start", lambda: started.append(1) or True)
    db["t"]["line_settings"] = [{"key": "media_cleanup_on", "value": False}]
    assert lm.job(NOW) is False and started == []
    db["t"]["line_settings"] = [{"key": "media_cleanup_on", "value": True}]
    assert lm.job(NOW) is True and started == [1]
    db["t"]["line_settings"] = []                                     # missing = on
    assert lm.job(NOW) is True
    assert lm.job(datetime(2026, 12, 18, 3, 0)) is False             # never at night


# ------------------------------------------------------------------ the endpoints are the owner's only
def test_the_endpoints_are_owner_only(db, monkeypatch):
    client = TestClient(main.app)
    object.__setattr__(main.settings, "app_token", "owner-code")          # restored by conftest
    assert client.get("/api/line/media-cleanup", headers={"X-App-Token": "wrong"}).status_code == 403
    assert client.put("/api/line/media-cleanup", json={"on": False}, headers={"X-App-Token": "wrong"}).status_code == 403
    assert client.post("/api/line/media-cleanup/run", headers={"X-App-Token": "wrong"}).status_code == 403
    ok = {"X-App-Token": "owner-code"}
    assert client.get("/api/line/media-cleanup", headers=ok).json()["on"] is True
    assert client.put("/api/line/media-cleanup", json={"on": False}, headers=ok).json()["on"] is False
    assert client.put("/api/line/media-cleanup", json={"on": "no"}, headers=ok).status_code == 400
