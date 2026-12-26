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


MAIN, BILLS, OTHER = "Cmain", "Cbills", "Cother"        # the shift-leader group, a fuel-bill group, a group nobody ticked


def row(i, at, kind="image", group=MAIN):
    return {"id": i, "event_at": at, "message_type": kind, "media_path": f"line/{at[:10]}/{i}.{'mp4' if kind == 'video' else 'jpg'}",
            "media_cleanup": None, "group_id": group, "source_type": "group", "event_type": "message"}


def joined(i, at, group, kind="join"):
    return {"id": i, "event_at": at, "message_type": None, "media_path": None, "media_cleanup": None, "group_id": group,
            "source_type": "group", "event_type": kind}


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
        "foh_clean_settings": [{"key": "count_from", "value": "2026-12-02"}, {"key": "group_id", "value": MAIN}],
    }
    files = {r["media_path"]: big for r in t["line_messages"]}
    removed, uploads = [], {}

    def select(table, params=None):
        params = params or {}
        rows = list(t[table])
        if table == "line_messages":
            if "event_at" in params:                                  # the run: files older than the cut-off, not cleaned up yet
                cutoff = params["event_at"][3:]
                rows = [r for r in rows if datetime.fromisoformat(r["event_at"]) < datetime.fromisoformat(cutoff)]
            if "media_path" in params:
                rows = [r for r in rows if r["media_path"]]
            if "media_cleanup" in params:
                rows = [r for r in rows if r["media_cleanup"] is None]
            for col in ("event_type", "group_id"):                    # the groups list: in.(a,b)
                if col in params:
                    rows = [r for r in rows if r[col] in params[col][4:-1].split(",")]
        elif "key" in params:
            rows = [r for r in rows if r["key"] == params["key"][3:]]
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


# ------------------------------------------------------------------ the groups kept a month (the fuel station's bill photos)
def test_a_ticked_groups_file_is_kept_until_it_is_a_month_old():
    at = lambda d: f"2026-{d}T10:05:00+07:00"                              # noqa: E731
    assert lm.kept_long(row(1, at("12-05"), group=BILLS), {BILLS}, NOW)
    assert lm.kept_long(row(1, at("11-18"), group=BILLS), {BILLS}, NOW)                    # exactly 30 days: still kept
    assert not lm.kept_long(row(1, "2026-11-18T10:04:00+07:00", group=BILLS), {BILLS}, NOW)   # a minute older: cleaned up as usual
    assert not lm.kept_long(row(1, at("12-05"), group=OTHER), {BILLS}, NOW)               # a group nobody ticked
    assert not lm.kept_long(row(1, at("12-05"), group=None), {BILLS}, NOW)                # a one-to-one chat
    assert not lm.kept_long({"id": 1, "event_at": None, "group_id": BILLS}, {BILLS}, NOW)


def test_run_keeps_a_ticked_groups_photos_a_month_then_removes_them(db):
    msgs = db["t"]["line_messages"]
    msgs += [row(20, "2026-12-07T09:00:00+07:00", group=BILLS),         # 11 days old, ticked group -> stays
             row(21, "2026-11-20T09:00:00+07:00", group=BILLS),         # 28 days old -> stays
             row(22, "2026-11-17T09:00:00+07:00", group=BILLS),         # 31 days old -> gone
             row(23, "2026-12-07T09:00:00+07:00", group=OTHER)]         # 11 days old, not ticked -> gone
    db["t"]["line_settings"] = [{"key": "media_long_groups", "value": [BILLS]}]
    out = lm.run(NOW)
    by = {r["id"]: r for r in msgs}
    assert [by[i]["media_cleanup"] for i in (20, 21, 22, 23)] == [None, None, "gone", "gone"]
    assert by[22]["media_path"] in db["removed"] and by[20]["media_path"] not in db["removed"]
    assert out["kept_long"] == 2 and out["removed"] == 5 and out["kept_waiting"] == 2
    # a month later the two are cleaned up like the rest
    later = lm.run(datetime(2027, 1, 20, 10, 5))
    assert by[20]["media_cleanup"] == by[21]["media_cleanup"] == "gone" and later["kept_long"] == 0


def test_without_a_tick_every_group_is_cleaned_after_seven_days(db):
    db["t"]["line_messages"].append(row(20, "2026-12-07T09:00:00+07:00", group=BILLS))
    lm.run(NOW)
    assert db["t"]["line_messages"][-1]["media_cleanup"] == "gone"


def test_the_shift_leader_group_is_never_kept_a_month(db):
    db["t"]["line_settings"] = [{"key": "media_long_groups", "value": [MAIN]}]      # written by hand: still not honoured
    out = lm.run(NOW)
    by = {r["id"]: r for r in db["t"]["line_messages"]}
    assert by[5]["media_cleanup"] == "gone" and out["kept_long"] == 0
    with pytest.raises(lm.InvalidGroups):
        lm.set_long_groups([MAIN])


def test_the_groups_list_and_ticking_them(db, monkeypatch):
    monkeypatch.setattr(lm, "group_name", lambda gid: {BILLS: "บิลน้ำมันแก่งคอย"}.get(gid))
    db["t"]["line_messages"] += [joined(30, "2026-12-01T04:57:00+00:00", MAIN), joined(31, "2026-12-26T06:06:57+00:00", BILLS),
                                 joined(32, "2026-12-25T18:30:00+00:00", OTHER),             # 01:30 on 26/12 in Bangkok
                                 joined(33, "2026-12-20T06:00:00+00:00", "Cleft"), joined(34, "2026-12-21T06:00:00+00:00", "Cleft", "leave"),
                                 row(35, "2026-12-26T14:00:00+07:00", group=BILLS), row(36, "2026-12-26T14:01:00+07:00", group=BILLS)]
    got = lm.view()
    assert got["long_days"] == 30 and got["keep_days"] == 7
    assert [(g["group_id"], g["main"], g["long"], g["files"]) for g in got["groups"]] == [
        (BILLS, False, False, 2), (OTHER, False, False, 0), (MAIN, True, False, None)]     # newest first, the shift-leader group last
    assert [g["joined"] for g in got["groups"]] == ["2026-12-26", "2026-12-26", "2026-12-01"]
    assert got["groups"][0]["name"] == "บิลน้ำมันแก่งคอย" and got["groups"][1]["name"] is None
    after = lm.set_long_groups([BILLS])
    assert [g["long"] for g in after["groups"]] == [True, False, False] and lm.long_groups() == {BILLS}
    assert lm.set_long_groups([])["groups"][0]["long"] is False                             # unticked again
    for bad in (["Cleft"], ["Cnobody"], "Cbills", [1]):                                     # a group the bot left / unknown / not a list
        with pytest.raises(lm.InvalidGroups):
            lm.set_long_groups(bad)


def test_a_groups_name_is_read_from_line_once_and_a_failure_is_not_remembered(monkeypatch):
    from app import line_log
    calls = []

    class Reply:
        def __init__(self, code, body):
            self.status_code, self._body = code, body

        def json(self):
            return self._body
    replies = [Reply(500, {}), Reply(200, {"groupName": " บิลน้ำมัน "})]

    def get(url, headers, timeout):
        calls.append(url)
        return replies.pop(0)
    monkeypatch.setattr(lm.httpx, "get", get)
    monkeypatch.setattr(line_log, "access_token", lambda: "")
    lm._group_names.clear()
    assert lm.group_name("Cx") is None and calls == []                    # no token: LINE is not asked
    monkeypatch.setattr(line_log, "access_token", lambda: "tok")
    assert lm.group_name("Cx") is None                                    # LINE said no: asked again next time
    assert lm.group_name("Cx") == "บิลน้ำมัน" and lm.group_name("Cx") == "บิลน้ำมัน"
    assert calls == ["https://api.line.me/v2/bot/group/Cx/summary"] * 2
    lm._group_names.clear()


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
    assert client.put("/api/line/media-cleanup", json={"long_groups": [BILLS]}, headers={"X-App-Token": "wrong"}).status_code == 403
    assert client.put("/api/line/media-cleanup", json={"long_groups": ["Cnobody"]}, headers=ok).status_code == 400
    db["t"]["line_messages"].append(joined(40, "2026-12-26T06:06:57+00:00", BILLS))
    assert [g["long"] for g in client.put("/api/line/media-cleanup", json={"long_groups": [BILLS]}, headers=ok).json()["groups"]] == [True, False]
