"""ทำความสะอาดหน้าโรง, the photo sorter (app/foh_clean_ai.py, owner 29 Dec 2026): a model looks at the photos attached to a WAITING
record and unticks the ice / loading-sheet ones. It never decides a record, never touches a decided one or a photo the owner ticked back,
keeps the photo when unsure or when the model cannot be asked, and has one off switch. No request leaves these tests: look() is faked,
and ask() is run against a made-up client."""
from datetime import date, datetime
from io import BytesIO
from types import SimpleNamespace

import pytest

from app import foh_clean as fc
from app import foh_clean_ai as ai
from tests.test_foh_clean import bkk, make_db, msg

WHO = "สำเนา 😊"


@pytest.fixture
def db(monkeypatch):
    d = make_db()
    monkeypatch.setattr(fc, "_sb", lambda: d)
    monkeypatch.setattr(fc, "has_v117", lambda: True)
    monkeypatch.setattr(fc, "now_bkk", lambda: datetime(2026, 12, 23, 22, 0))
    monkeypatch.setattr(ai, "has_key", lambda: True)
    return d


def looker(monkeypatch, kinds: dict, calls=None):
    """look() answers by the file's LINE row id (the path ends '<900000 + id>.jpg'); an Exception value is raised."""
    calls = [] if calls is None else calls

    def look(sb, path, caption, model=ai.MODEL):
        lid = int(path.rsplit("/", 1)[1].split(".")[0]) - 900000
        calls.append((lid, caption, model))
        got = kinds.get(lid, "clean")
        if isinstance(got, Exception):
            raise got
        return got, {"input": 1000, "output": 20}
    monkeypatch.setattr(ai, "look", look)
    return calls


def filter_night(db):
    """23/12: an ice load photo at 21:18:09, the filter at 21:18:27, the caption at 21:19 -- the scan attaches both."""
    db.t["line_messages"] = [msg(1, "2026-12-23T21:18:09", WHO, "image"), msg(2, "2026-12-23T21:18:27", WHO, "image"),
                             msg(3, "2026-12-23T21:19", WHO, "text", "ล้างกรองบ่อ1ค่ะ")]
    fc.scan(date(2026, 12, 23))
    return db.recs(match_key="filter")[0]


def photos(db, rec_id):
    return {p["line_row_id"]: p for p in db.t["foh_clean_photos"] if p["clean_id"] == rec_id}


def test_an_ice_photo_is_unticked_and_the_record_still_waits(db, monkeypatch):
    rec = filter_night(db)
    calls = looker(monkeypatch, {1: "ice"})
    assert ai.sort_pass() == {"looked": 2, "taken_off": 1, "failed": 0}
    assert [c[1] for c in calls] == ["ล้างกรองบ่อ1ค่ะ"] * 2                                      # the caption goes with each photo
    p = photos(db, rec["id"])
    assert p[1]["detached"] and p[1]["ai_kind"] == "ice" and p[1]["ai_at"]
    assert not p[2]["detached"] and p[2]["ai_kind"] == "clean"
    rec = db.recs(id=rec["id"])[0]
    assert rec["status"] == "pending" and not rec["no_photo"]                                   # never confirmed for him
    assert fc.to_bkk(rec["done_at"]) == bkk("2026-12-23T21:18:27")                              # the time done is the cleaning photo's now
    shown = fc.records_out([rec])[0]
    assert [(x["line_row_id"], x["detached"], x["sorted_out"]) for x in shown["photos"]] == [(1, True, "ice"), (2, False, "")]
    assert ai.sort_pass() == {"looked": 0, "taken_off": 0, "failed": 0}                         # a photo is looked at once
    fc.scan(date(2026, 12, 23))                                                                  # and the next scan never ticks it back
    assert photos(db, rec["id"])[1]["detached"]


def test_ticking_it_back_is_kept(db, monkeypatch):
    rec = filter_night(db)
    calls = looker(monkeypatch, {1: "ice"})
    ai.sort_pass()
    out = fc.decide(rec["id"], "attach", {"line_row_id": 1})
    assert [(x["detached"], x["sorted_out"], x["attached_by"]) for x in out["photos"] if x["line_row_id"] == 1] == [(False, "", "owner")]
    n = len(calls)
    fc.scan(date(2026, 12, 23))
    assert ai.sort_pass()["looked"] == 0 and len(calls) == n and not photos(db, rec["id"])[1]["detached"]


def test_every_photo_taken_off_is_a_record_with_no_photo(db, monkeypatch):
    rec = filter_night(db)
    looker(monkeypatch, {1: "ice", 2: "sheet"})
    assert ai.sort_pass()["taken_off"] == 2
    rec = db.recs(id=rec["id"])[0]
    assert rec["no_photo"] and rec["status"] == "pending" and fc.to_bkk(rec["done_at"]) == bkk("2026-12-23T21:19")
    shown = fc.records_out([rec])[0]
    assert not shown["tick"] and [x["sorted_out"] for x in shown["photos"]] == ["ice", "sheet"]  # not pre-ticked for ยืนยันที่เลือก


@pytest.mark.parametrize("kind", ["unsure", "other", "clean"])
def test_anything_but_ice_or_a_sheet_stays_ticked(db, monkeypatch, kind):
    rec = filter_night(db)
    looker(monkeypatch, {1: kind})
    assert ai.sort_pass()["taken_off"] == 0
    p = photos(db, rec["id"])[1]
    assert not p["detached"] and p["ai_kind"] == kind


def test_a_failure_writes_nothing_and_the_next_run_tries_again(db, monkeypatch):
    rec = filter_night(db)
    calls = looker(monkeypatch, {2: ai.Later("HTTP 529")})                                       # the newest photo is asked first
    assert ai.sort_pass() == {"looked": 0, "taken_off": 0, "failed": 1}
    assert len(calls) == 1 and all(not p["detached"] and p.get("ai_kind") is None for p in photos(db, rec["id"]).values())
    calls = looker(monkeypatch, {1: "ice"})
    assert ai.sort_pass() == {"looked": 2, "taken_off": 1, "failed": 0}


def test_a_decided_record_an_owners_photo_a_video_and_a_missing_file_are_never_looked_at(db, monkeypatch):
    db.t["line_messages"] = [
        msg(1, "2026-12-23T21:18", WHO, "image"), msg(2, "2026-12-23T21:19", WHO, "text", "ล้างกรองบ่อ1ค่ะ"),          # confirmed below
        msg(3, "2026-12-23T21:30", WHO, "video"), msg(4, "2026-12-23T21:30:30", WHO, "image", arrived=False),
        msg(5, "2026-12-23T21:31", WHO, "text", "ล้างห้องน้ำค่ะ"),
        msg(6, "2026-12-23T20:00", WHO, "image")]                                                                       # the owner adds this one
    fc.scan(date(2026, 12, 23))
    done, wait = db.recs(match_key="filter")[0], db.recs(match_key="toilet")[0]
    fc.decide(done["id"], "confirm")
    fc.decide(wait["id"], "attach", {"line_row_id": 6})
    calls = looker(monkeypatch, {i: "ice" for i in range(1, 7)})
    assert ai.sort_pass() == {"looked": 0, "taken_off": 0, "failed": 0} and calls == []
    assert all(not p["detached"] and p.get("ai_kind") is None for p in db.t["foh_clean_photos"])
    next(m for m in db.t["line_messages"] if m["id"] == 4)["media_path"] = "line/2026-12-23/900004.jpg"                 # LINE's file comes
    assert ai.sort_pass()["taken_off"] == 1 and [c[0] for c in calls] == [4]


def test_the_owner_deciding_while_the_model_looks_wins(db, monkeypatch):
    rec = filter_night(db)

    def look(sb, path, caption, model=ai.MODEL):
        if db.recs(id=rec["id"])[0]["status"] == "pending":
            fc.decide(rec["id"], "confirm")                                                      # he confirms during the request
        return "ice", {"input": 0, "output": 0}
    monkeypatch.setattr(ai, "look", look)
    assert ai.sort_pass()["taken_off"] == 0
    assert all(not p["detached"] for p in photos(db, rec["id"]).values()) and db.recs(id=rec["id"])[0]["status"] == "confirmed"


def test_a_photo_on_both_records_of_a_caption_is_asked_once(db, monkeypatch):
    db.t["line_messages"] = [msg(1, "2026-12-23T21:18", WHO, "image"),
                             msg(2, "2026-12-23T21:19", WHO, "text", "เปลี่ยนน้ำล้างเท้าเปลี่ยนน้ำล้างกระสอบ")]
    fc.scan(date(2026, 12, 23))
    assert len(db.t["foh_clean_photos"]) == 2
    calls = looker(monkeypatch, {1: "ice"})
    assert ai.sort_pass() == {"looked": 1, "taken_off": 2, "failed": 0} and len(calls) == 1
    assert all(p["detached"] and p["ai_kind"] == "ice" for p in db.t["foh_clean_photos"])


def test_the_off_switch_no_key_and_the_run_limit(db, monkeypatch):
    rec = filter_night(db)
    calls = looker(monkeypatch, {1: "ice"})
    assert fc.settings_view()["photo_sort"] == {"ready": True, "key": True, "on": True, "month": {"looked": 0, "taken_off": 0}}
    assert fc.set_settings({"photo_sort": False})["photo_sort"]["on"] is False
    assert ai.sort_pass() == {"skipped": "off"} and calls == []
    with pytest.raises(fc.FohCleanError):
        fc.set_settings({"photo_sort": "yes"})
    fc.set_settings({"photo_sort": True})
    monkeypatch.setattr(ai, "has_key", lambda: False)
    assert ai.sort_pass() == {"skipped": "no key"} and calls == []
    monkeypatch.setattr(ai, "has_key", lambda: True)
    assert ai.sort_pass(limit=1)["looked"] == 1 and [c[0] for c in calls] == [2]                  # one a run, the newest first
    assert ai.sort_pass()["taken_off"] == 1
    assert fc.settings_view()["photo_sort"]["month"] == {"looked": 2, "taken_off": 1}
    assert fc.set_settings({"count_from": "2026-12-03"})["count_from"] == "2026-12-03"           # เริ่มนับ still saves as before
    assert photos(db, rec["id"])[1]["detached"]


def test_the_scan_thread_runs_the_sorter_and_a_scan_failure_is_not_hidden(db, monkeypatch):
    filter_night(db)
    looker(monkeypatch, {1: "ice"})
    fc._job_lock.acquire()
    fc._run(date(2026, 12, 23))
    assert fc._job_state["result"]["sort"] == {"looked": 2, "taken_off": 1, "failed": 0} and fc._job_state["error"] is None
    monkeypatch.setattr(ai, "sort_pass", lambda: 1 / 0)                                          # the sorter breaking never fails the scan
    fc._job_lock.acquire()
    fc._run(date(2026, 12, 23))
    assert "error" in fc._job_state["result"]["sort"] and fc._job_state["error"] is None and fc._job_state["result"]["rows"] == 3


def test_a_trial_reads_decided_photos_and_changes_nothing(db, monkeypatch):
    rec = filter_night(db)
    fc.decide(rec["id"], "detach", {"line_row_id": 1})                                           # the owner unticked the ice photo himself
    fc.decide(rec["id"], "confirm")
    before = [dict(p) for p in db.t["foh_clean_photos"]], [dict(r) for r in db.t["foh_clean"]]
    assert ai.check_run() is None                                                                # nothing asked for
    db.t["foh_clean_settings"].append({"key": ai.CHECK_KEY, "value": {"model": "claude-sonnet-5-6", "since": "2026-12-01"}})
    calls = looker(monkeypatch, {1: "ice"})
    out = ai.check_run()
    assert out == {"model": "claude-sonnet-5-6", "since": "2026-12-01", "at": "2026-12-23T22:00:00", "photos": 2, "errors": 0,
                   "input_tokens": 2000, "output_tokens": 40}
    assert {c[2] for c in calls} == {"claude-sonnet-5-6"}
    rows = {r["key"]: r["value"] for r in db.t["foh_clean_settings"]}
    assert rows[ai.CHECK_RESULT]["verdicts"] == {"1": "ice", "2": "clean"} and ai.CHECK_KEY not in rows   # taken once
    assert ([dict(p) for p in db.t["foh_clean_photos"]], [dict(r) for r in db.t["foh_clean"]]) == before
    assert ai.check_run() is None


# --------------------------------------------------------------------------------------------- one request
def jpeg(size=(3000, 2000)) -> bytes:
    from PIL import Image
    buf = BytesIO()
    Image.new("RGB", size, (30, 90, 160)).save(buf, "JPEG")
    return buf.getvalue()


class FakeClient:
    def __init__(self, reply=None, stop="end_turn", exc=None):
        self.reply, self.stop, self.exc, self.sent = reply, stop, exc, []
        self.messages = self

    def with_options(self, **kw):
        self.options = kw
        return self

    def create(self, **kw):
        self.sent.append(kw)
        if self.exc:
            raise self.exc
        return SimpleNamespace(stop_reason=self.stop, usage=SimpleNamespace(input_tokens=900, output_tokens=30),
                               content=[SimpleNamespace(type="thinking", thinking=""), SimpleNamespace(type="text", text=self.reply)])


def test_the_photo_is_sent_small_and_the_answer_is_one_of_the_kinds(monkeypatch):
    from PIL import Image
    small = ai.small_jpeg(jpeg())
    assert max(Image.open(BytesIO(small)).size) == ai.MAX_SIDE
    c = FakeClient('{"kind": "ice"}')
    monkeypatch.setattr(ai, "_client", lambda: c)
    assert ai.ask(small, "ล้างกรอง") == ("ice", {"input": 900, "output": 30})
    sent = c.sent[0]
    assert sent["model"] == "claude-haiku-5-5" and sent["output_config"]["format"]["schema"]["properties"]["kind"]["enum"] == list(ai.KINDS)
    assert "temperature" not in sent and "thinking" not in sent                                  # neither is accepted / needed on this model
    assert sent["messages"][0]["content"][0]["type"] == "image" and "ล้างกรอง" in sent["messages"][0]["content"][1]["text"]
    for reply, stop in (('{"kind": "banana"}', "end_turn"), ("not json", "end_turn"), ('{"kind": "ice"}', "refusal"), ('{"kind": "ice"}', "max_tokens")):
        monkeypatch.setattr(ai, "_client", lambda r=reply, s=stop: FakeClient(r, s))
        assert ai.ask(small, "")[0] == "unsure", (reply, stop)                                   # the photo stays ticked


def test_a_request_that_fails_is_left_for_later_and_a_bad_picture_is_not(monkeypatch):
    import anthropic
    import httpx2 as httpx
    req = httpx.Request("POST", "https://api.anthropic.com/v1/messages")

    def status(cls, code):
        return cls("x", response=httpx.Response(code, request=req), body=None)
    for exc in (status(anthropic.RateLimitError, 429), status(anthropic.InternalServerError, 500), status(anthropic.AuthenticationError, 401),
                anthropic.APIConnectionError(request=req)):
        monkeypatch.setattr(ai, "_client", lambda e=exc: FakeClient(exc=e))
        with pytest.raises(ai.Later):
            ai.ask(b"x", "")
    monkeypatch.setattr(ai, "_client", lambda: FakeClient(exc=status(anthropic.BadRequestError, 400)))
    assert ai.ask(b"x", "")[0] == "unsure"

    class Store:
        SupabaseError = fc._sb().SupabaseError
        PRIVATE_BUCKET = "customer-files"

        def storage_download(self, path, bucket=None):
            return b"not a picture"
    monkeypatch.setattr(ai, "_client", lambda: 1 / 0)                                            # no request for a file Pillow cannot open
    assert ai.look(Store(), "line/x/1.jpg", "")[0] == "unsure"


def test_the_schema_file_adds_the_two_columns():
    from pathlib import Path
    sql = (Path(__file__).resolve().parent.parent / "schema_v144.sql").read_text(encoding="utf-8")
    assert "add column if not exists ai_kind" in sql and "add column if not exists ai_at" in sql and "create table" not in sql
    for k in ai.KINDS:
        assert f"'{k}'" in sql
