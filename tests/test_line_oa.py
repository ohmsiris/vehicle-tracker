"""แชทลูกค้า on the วารีเทพ LINE OA (app/line_oa.py, owner 17 Dec 2026): LINE's signature gates the webhook, the bot answers only from the
owner's answer list and asks him the rest, orders are taken down but never confirmed, the owner's answers go to the customer and
(ticked) into the list, nudges only in the daytime, and everything on the page is the owner's alone."""
import base64
import hashlib
import hmac
import json
from datetime import datetime, timezone

import pytest
from fastapi.testclient import TestClient

from app import line_oa, main, supabase
from app.config import settings

SECRET = "oa-test-secret"


def sign(body: bytes) -> str:
    return base64.b64encode(hmac.new(SECRET.encode(), body, hashlib.sha256).digest()).decode()


class DB:
    """A tiny PostgREST stand-in: eq / in / is / gte filters, order by one column, limit."""

    def __init__(self):
        self.t = {k: [] for k in ("oa_settings", "oa_customers", "oa_messages", "oa_kb", "oa_asks", "oa_log")}
        self.ids = {}

    def _match(self, row, params):
        for k, v in params.items():
            if k in ("select", "order", "limit"):
                continue
            op, _, val = str(v).partition(".")
            cell = row.get(k)
            if op == "eq" and str(cell) != val:
                return False
            if op == "in" and str(cell) not in val.strip("()").split(","):
                return False
            if op == "is" and not ((val == "null" and cell is None) or (val == "true" and cell is True)):
                return False
            if op == "gte" and not (cell is not None and str(cell) >= val):
                return False
        return True

    def select(self, table, params=None):
        params = params or {}
        rows = [dict(r) for r in self.t[table] if self._match(r, params)]
        if params.get("order"):
            col, _, way = params["order"].partition(".")
            rows.sort(key=lambda r: (r.get(col) is None, r.get(col)), reverse=way.startswith("desc"))
        if params.get("limit"):
            rows = rows[: int(params["limit"])]
        return rows

    def insert(self, table, rows, on_conflict=None, ignore_duplicates=False):
        out = []
        for r in rows:
            r = dict(r)
            if on_conflict:
                old = [x for x in self.t[table] if r.get(on_conflict) is not None and x.get(on_conflict) == r.get(on_conflict)]
                if old:
                    if not ignore_duplicates:
                        old[0].update(r)
                        out.append(dict(old[0]))
                    continue
            if table not in ("oa_settings", "oa_customers"):
                self.ids[table] = self.ids.get(table, 0) + 1
                r.setdefault("id", self.ids[table])
            if table == "oa_kb":
                r.setdefault("active", True)
                r.setdefault("uses", 0)
            if table == "oa_asks":
                r.setdefault("status", "open")
                r.setdefault("created_at", "2026-12-17T03:00:00+00:00")
                r.setdefault("notified_at", None)
                r.setdefault("near", None)
            if table == "oa_messages":
                r.setdefault("at", datetime.now(timezone.utc).isoformat())
                r.setdefault("lat", None)
                r.setdefault("kind", "text")
            if table == "oa_customers":
                r.setdefault("bot_on", True)
                r.setdefault("phone", None)
                r.setdefault("last_at", "2026-12-17T03:00:00+00:00")
            self.t[table].append(r)
            out.append(dict(r))
        return out

    def update(self, table, match, values):
        out = []
        for r in self.t[table]:
            if self._match(r, match):
                r.update(values)
                out.append(dict(r))
        return out


@pytest.fixture
def env(monkeypatch):
    monkeypatch.setenv("LINE_OA_CHANNEL_SECRET", SECRET)
    monkeypatch.setenv("LINE_OA_ACCESS_TOKEN", "oa-access")
    db = DB()
    db.insert("oa_kb", [{"question": "ราคาซื้อเองที่หน้าโรง", "answer": "หลอดใหญ่ 45 หลอดบด 50 หลอดเล็ก 55"},
                        {"question": "ราคางานอีเวนต์", "answer": "50 บาทต่อกระสอบ ขั้นต่ำ 10 กระสอบ ส่งฟรี"}])
    for name in ("select", "insert", "update"):
        monkeypatch.setattr(supabase, name, getattr(db, name))
    sent = []

    class Resp:
        status_code, text = 200, ""

        def json(self):
            return {"displayName": "นก ร้านส้มตำ"}

    def post(url, json=None, **kw):
        sent.append((url.rsplit("/v2/bot", 1)[1], json))
        return Resp()

    monkeypatch.setattr(line_oa.httpx, "post", post)
    monkeypatch.setattr(line_oa.httpx, "get", lambda url, **kw: Resp())
    monkeypatch.setattr(line_oa, "DEBOUNCE", 0)
    monkeypatch.setattr(line_oa, "daytime", lambda at=None: True)
    monkeypatch.setattr(line_oa, "near_routes", lambda lat, lng: {"lat": lat, "lng": lng, "trucks": [{"truck": "27", "pass_days": 20}]})
    decisions = []
    monkeypatch.setattr(line_oa, "decide", lambda kb, history, asks, cust: decisions.pop(0) if decisions else pytest.fail("no AI answer queued"))
    return {"db": db, "sent": sent, "ai": decisions}


def ev(text=None, uid="U1", mid="m1", token="r1", **msg):
    message = {"type": "text", "id": mid, "text": text, **msg} if text is not None else {"id": mid, **msg}
    return {"type": "message", "timestamp": int(datetime.now(timezone.utc).timestamp() * 1000), "source": {"type": "user", "userId": uid}, "replyToken": token, "message": message}


def ans(reply="", action="answered", q="", kb=(), phone="", order=None):
    return {"reply": reply, "action": action, "owner_question": q, "kb_used": list(kb), "phone": phone, "order": order}


def sends(env, kind):
    return [b for p, b in env["sent"] if p == f"/message/{kind}"]


# ------------------------------------------------------------------ the webhook
def test_only_lines_signed_by_the_oa_channel_are_taken(env):
    c = TestClient(main.app)
    body = json.dumps({"events": []}).encode()
    assert c.post("/api/line-oa/webhook", content=body, headers={"X-Line-Signature": "bad"}).status_code == 400
    assert c.post("/api/line-oa/webhook", content=body, headers={"X-Line-Signature": sign(body)}).json() == {"status": "ok"}


def test_the_nongtick_group_secret_does_not_open_the_oa_webhook(env, monkeypatch):
    monkeypatch.setenv("LINE_OA_CHANNEL_SECRET", "")
    body = b'{"events": []}'
    assert not line_oa.signature_ok(body, sign(body))


def test_a_known_question_is_answered_from_the_list_by_the_free_reply(env):
    env["ai"].append(ans("หน้าโรงหลอดใหญ่ 45 บาทค่ะ", kb=[1]))
    assert line_oa.handle([ev("หลอดใหญ่เท่าไหร่คะ")]) == 1
    assert sends(env, "reply") == [{"replyToken": "r1", "messages": [{"type": "text", "text": "หน้าโรงหลอดใหญ่ 45 บาทค่ะ"}]}]
    assert sends(env, "push") == []
    db = env["db"].t
    assert [m["direction"] for m in db["oa_messages"]] == ["in", "bot"] and db["oa_asks"] == []
    assert db["oa_kb"][0]["uses"] == 1 and db["oa_customers"][0]["display_name"] == "นก ร้านส้มตำ"


def test_an_unknown_question_gets_a_holding_reply_and_waits_for_the_owner(env):
    line_oa.set_setting("notify_user_id", "UOWNER")
    env["ai"].append(ans("ขอบคุณค่ะ ขอตรวจสอบแล้วจะตอบกลับนะคะ", "ask_owner", "มีน้ำแข็งแห้งขายไหม"))
    line_oa.handle([ev("มีน้ำแข็งแห้งไหม")])
    ask = env["db"].t["oa_asks"][0]
    assert ask["kind"] == "question" and ask["question"] == "มีน้ำแข็งแห้งขายไหม" and ask["status"] == "open"
    nudge = sends(env, "push")
    assert len(nudge) == 1 and nudge[0]["to"] == "UOWNER" and "มีน้ำแข็งแห้งขายไหม" in nudge[0]["messages"][0]["text"]
    assert ask["notified_at"]


def test_no_nudge_at_night_it_waits_for_the_morning_job(env, monkeypatch):
    line_oa.set_setting("notify_user_id", "UOWNER")
    monkeypatch.setattr(line_oa, "daytime", lambda at=None: False)
    env["ai"].append(ans("ขอตรวจสอบนะคะ", "ask_owner", "ส่งชลบุรีได้ไหม"))
    line_oa.handle([ev("ส่งชลบุรีได้ไหม")])
    assert sends(env, "push") == [] and env["db"].t["oa_asks"][0]["notified_at"] is None
    line_oa._job_at = 0.0
    line_oa.job()
    assert sends(env, "push") == []                       # still night
    monkeypatch.setattr(line_oa, "daytime", lambda at=None: True)
    line_oa._job_at = 0.0
    line_oa.job()
    assert len(sends(env, "push")) == 1 and env["db"].t["oa_asks"][0]["notified_at"]


def test_several_lines_together_are_answered_once(env):
    env["ai"].append(ans("สวัสดีค่ะ งานวันไหนคะ", "collecting"))
    line_oa.handle([ev("สวัสดีค่ะ", mid="a", token="ra"), ev("อยากสั่งน้ำแข็งไปงานบวช", mid="b", token="rb")])
    assert [b["replyToken"] for b in sends(env, "reply")] == ["rb"]


def test_a_newer_line_takes_over_the_answer(env):
    env["db"].insert("oa_customers", [{"user_id": "U1"}])
    env["db"].insert("oa_messages", [{"user_id": "U1", "direction": "in", "text": "a"}, {"user_id": "U1", "direction": "in", "text": "b"}])
    assert line_oa.respond("U1", "r", 1, wait=0) is None and sends(env, "reply") == []


def test_the_same_event_twice_is_stored_and_answered_once(env):
    env["ai"].append(ans("ได้ค่ะ"))
    line_oa.handle([ev("ส่งได้ไหม")])
    line_oa.handle([ev("ส่งได้ไหม")])
    assert len(env["db"].t["oa_messages"]) == 2 and len(sends(env, "reply")) == 1


def test_groups_are_never_read_or_answered(env):
    e = ev("hello")
    e["source"] = {"type": "group", "groupId": "G1", "userId": "U1"}
    assert line_oa.handle([e]) == 0 and env["sent"] == [] and env["db"].t["oa_messages"] == []


def test_the_bot_stays_quiet_when_switched_off_whole_or_for_one_customer(env):
    line_oa.set_bot(False)
    line_oa.handle([ev("ราคาเท่าไหร่", mid="x1")])
    assert sends(env, "reply") == [] and len(env["db"].t["oa_messages"]) == 1       # still stored for the owner
    line_oa.set_bot(True)
    line_oa.set_bot(False, "U1")
    line_oa.handle([ev("ราคาเท่าไหร่", mid="x2")])
    assert sends(env, "reply") == []
    assert [r["what"] for r in env["db"].t["oa_log"]] == ["bot_on", "bot_on", "bot_on"]


def test_when_the_ai_fails_the_customer_still_gets_a_holding_reply_and_the_owner_is_asked(env, monkeypatch):
    monkeypatch.setattr(line_oa, "decide", lambda *a: (_ for _ in ()).throw(RuntimeError("down")))
    line_oa.handle([ev("ขายส่งไหม")])
    assert sends(env, "reply")[0]["messages"][0]["text"] == line_oa.HOLDING
    assert env["db"].t["oa_asks"][0]["question"] == "ขายส่งไหม"


def test_an_expired_reply_token_falls_back_to_a_push(env, monkeypatch):
    calls = []

    class R:
        def __init__(self, code):
            self.status_code, self.text = code, "Invalid reply token"

    monkeypatch.setattr(line_oa.httpx, "post", lambda url, json=None, **kw: calls.append(url) or R(400 if url.endswith("/reply") else 200))
    env["ai"].append(ans("ได้ค่ะ"))
    line_oa.handle([ev("โอเค")])
    assert [u.rsplit("/", 1)[1] for u in calls if "/message/" in u] == ["reply", "push"]
    assert env["db"].t["oa_messages"][-1]["sent_ok"] is True


# ------------------------------------------------------------------ orders
ORDER = {"name": "ป้าเล็ก", "phone": "0861234567", "date": "2026-12-27", "time": "ก่อน 7 โมง", "place": "งานบวช ต.ตาลเดี่ยว",
         "yai": 15, "bod": 10, "lek": 0, "price_per_bag": 50, "note": ""}


def test_an_event_order_is_taken_down_with_the_bags_and_total_and_never_confirmed(env):
    env["ai"].append(ans("รับเรื่องแล้วค่ะ ทางร้านจะยืนยันอีกครั้งนะคะ", "order", "งานบวช 27/12 25 กระสอบ", order=ORDER))
    line_oa.handle([ev("งานบวช 27 ธค หลอดใหญ่ 15 บด 10 เบอร์ 0861234567")])
    ask = env["db"].t["oa_asks"][0]
    assert ask["kind"] == "order" and ask["status"] == "open"
    assert ask["order_info"]["bags"] == 25 and ask["order_info"]["total"] == 1250.0
    assert env["db"].t["oa_customers"][0]["phone"] == "0861234567"


def test_more_details_update_the_same_waiting_order(env):
    env["ai"] += [ans("รับเรื่องแล้วค่ะ", "order", "งานบวช", order=ORDER),
                  ans("แก้เป็น 30 กระสอบแล้วค่ะ", "order", "งานบวช 30 กระสอบ", order={**ORDER, "bod": 15})]
    line_oa.handle([ev("สั่ง", mid="o1")])
    line_oa.handle([ev("ขอเพิ่มบดเป็น 15", mid="o2")])
    asks = env["db"].t["oa_asks"]
    assert len(asks) == 1 and asks[0]["order_info"]["bags"] == 30 and asks[0]["question"] == "งานบวช 30 กระสอบ"


def test_a_route_customer_pin_is_checked_against_the_truck_routes(env):
    env["ai"].append(ans("ราคาขึ้นอยู่กับพื้นที่ค่ะ ขอตรวจสอบรถสายก่อนนะคะ", "route", "ร้านส้มตำ หนองแค วันละ 3 กระสอบ",
                         order={**ORDER, "yai": 3, "bod": 0, "price_per_bag": 0}))
    line_oa.handle([ev(mid="p1", type="location", title="ร้านส้มตำ", address="หนองแค", latitude=14.33, longitude=100.87)])
    ask = env["db"].t["oa_asks"][0]
    assert ask["kind"] == "route" and ask["near"]["trucks"][0]["truck"] == "27"
    assert ask["order_info"]["total"] is None                # no price for a route customer
    assert env["db"].t["oa_messages"][0]["text"] == "[ตำแหน่ง] ร้านส้มตำ หนองแค"


# ------------------------------------------------------------------ the owner answers
def test_the_owners_answer_goes_to_the_customer_and_trains_the_list(env):
    env["ai"].append(ans("ขอตรวจสอบนะคะ", "ask_owner", "มีน้ำแข็งแห้งขายไหม"))
    line_oa.handle([ev("มีน้ำแข็งแห้งไหม")])
    env["sent"].clear()
    out = line_oa.answer_ask(1, {"text": "ไม่มีค่ะ มีหลอดใหญ่ บด และเล็กค่ะ", "keep": True})
    assert out["status"] == "answered" and out["kb_id"] == 3
    assert sends(env, "push") == [{"to": "U1", "messages": [{"type": "text", "text": "ไม่มีค่ะ มีหลอดใหญ่ บด และเล็กค่ะ"}]}]
    kb = env["db"].t["oa_kb"][-1]
    assert kb["question"] == "มีน้ำแข็งแห้งขายไหม" and kb["source"] == "answer"
    with pytest.raises(line_oa.OAError):
        line_oa.answer_ask(1, {"text": "again"})


def test_a_one_off_answer_is_not_kept(env):
    env["ai"].append(ans("ขอตรวจสอบนะคะ", "ask_owner", "พรุ่งนี้มารับ 8 โมงได้ไหม"))
    line_oa.handle([ev("พรุ่งนี้มารับ 8 โมงได้ไหม")])
    line_oa.answer_ask(1, {"text": "ได้ค่ะ", "keep": False})
    assert len(env["db"].t["oa_kb"]) == 2


def test_an_order_is_confirmed_only_by_the_owner(env):
    env["ai"].append(ans("รับเรื่องแล้วค่ะ", "order", "งานบวช", order=ORDER))
    line_oa.handle([ev("สั่ง")])
    out = line_oa.answer_ask(1, {"text": "ยืนยันออเดอร์ค่ะ", "status": "confirmed", "keep": True})
    assert out["status"] == "confirmed" and out["kb_id"] is None       # an order answer is never kept in the list


def test_a_failed_push_leaves_the_question_open(env, monkeypatch):
    env["ai"].append(ans("ขอตรวจสอบนะคะ", "ask_owner", "q"))
    line_oa.handle([ev("q")])

    class R:
        status_code, text = 429, "quota"

    monkeypatch.setattr(line_oa.httpx, "post", lambda *a, **k: R())
    with pytest.raises(line_oa.OAError):
        line_oa.answer_ask(1, {"text": "ตอบ"})
    assert env["db"].t["oa_asks"][0]["status"] == "open"


def test_answer_list_edits_are_logged_and_never_deleted(env):
    row = line_oa.save_kb({"question": "ส่งวันอาทิตย์ไหม", "answer": "ส่งทุกวัน"})
    line_oa.save_kb({"active": False}, row["id"])
    assert env["db"].t["oa_kb"][-1]["active"] is False and len(env["db"].t["oa_kb"]) == 3
    assert [r["what"] for r in env["db"].t["oa_log"]] == ["kb_add", "kb_edit"]
    with pytest.raises(line_oa.OAError):
        line_oa.save_kb({"question": "x", "answer": ""})


def test_the_owner_links_his_line_with_a_code(env):
    code = line_oa.link_code()["code"]
    line_oa.handle([ev(code.lower(), uid="UOWNER")])
    assert line_oa.setting("notify_user_id") == "UOWNER" and env["db"].t["oa_messages"] == []
    assert line_oa.setting("link_code") is None                # used once
    env["ai"].append(ans("ขอตรวจสอบนะคะ", "ask_owner", code))
    line_oa.handle([ev(code, uid="USTRANGER", mid="m2")])          # the same code again is just a customer's line
    assert line_oa.setting("notify_user_id") == "UOWNER"


def test_the_page_lists_what_waits_and_each_chat(env):
    env["ai"] += [ans("ขอตรวจสอบนะคะ", "ask_owner", "q1"), ans("หลอดใหญ่ 45 ค่ะ", kb=[1])]
    line_oa.handle([ev("q1", uid="U1", mid="a")])
    line_oa.handle([ev("ราคา", uid="U2", mid="b")])
    o = line_oa.overview()
    assert o["stats"]["open"] == 1 and o["asks"][0]["chat"][0]["text"] == "q1"
    status = {c["user_id"]: c["status"] for c in o["conversations"]}
    assert status == {"U1": "waiting", "U2": "answered"}


def test_the_page_is_the_owners_alone(env, monkeypatch):
    object.__setattr__(settings, "app_token", "owner-code")
    c = TestClient(main.app)
    assert c.get("/api/oa").status_code == 403
    assert c.get("/api/oa", headers={"x-app-token": "owner-code"}).status_code == 200
    r = c.post("/api/oa/kb", json={"question": "", "answer": ""}, headers={"x-app-token": "owner-code"})
    assert r.status_code == 400


def test_the_ai_answer_is_checked(env):
    good = {"reply": "ได้ค่ะ", "action": "answered", "owner_question": "", "kb_used": [1], "phone": "", "order": None}
    assert line_oa.parse_answer(json.dumps(good))["kb_used"] == [1]
    with pytest.raises(ValueError):
        line_oa.parse_answer(json.dumps({**good, "action": "discount"}))


def test_the_prompt_holds_the_rules_the_owner_set():
    p = line_oa.PROMPT
    for rule in ("discount", "confirm an order", "phone number", "ANSWER LIST", "ค่ะ", "ใช้แบบนี้", "ภาษาไทยสุภาพกึ่งทางการ",
                 "Do not apologise for normal", "📍 สาขาสระบุรี"):
        assert rule in p


def test_the_pay_month_starts_on_the_26th():
    assert line_oa.period_start(datetime(2026, 12, 17, 9, tzinfo=line_oa.THAI)).date().isoformat() == "2026-11-26"
    assert line_oa.period_start(datetime(2026, 12, 27, 9, tzinfo=line_oa.THAI)).date().isoformat() == "2026-12-26"
    assert line_oa.period_start(datetime(2026, 1, 5, 9, tzinfo=line_oa.THAI)).date().isoformat() == "2025-12-26"


# ------------------------------------------------------------------ answering from the owner's work LINE (owner, 17 Dec 2026)
def _ask_waiting(env, question, uid="U1", mid="q"):
    env["ai"].append(ans("ขอตรวจสอบนะคะ", "ask_owner", question))
    line_oa.handle([ev(question, uid=uid, mid=mid)])
    return env["db"].t["oa_asks"][-1]


@pytest.fixture
def owner(env, monkeypatch):
    """The owner's work LINE is linked; LINE gives each nudge bubble an id."""
    line_oa.set_setting("notify_user_id", "UOWNER")
    count = {"n": 0}

    class Resp:
        status_code, text = 200, ""

        def __init__(self, body):
            self.body = body

        def json(self):
            if "messages" in (self.body or {}) and "to" in self.body:
                out = []
                for _ in self.body["messages"]:
                    count["n"] += 1
                    out.append({"id": f"L{count['n']}", "quoteToken": "q"})
                return {"sentMessages": out}
            return {"displayName": "หญิง"}

    def post(url, json=None, **kw):
        env["sent"].append((url.rsplit("/v2/bot", 1)[1], json))
        return Resp(json)

    monkeypatch.setattr(line_oa.httpx, "post", post)
    return env


def test_replying_to_the_nudge_answers_that_customer_and_keeps_the_answer(owner):
    ask = _ask_waiting(owner, "งาน 30 คนกี่กระสอบ")
    nudge = sends(owner, "push")[-1]
    assert nudge["to"] == "UOWNER" and "งาน 30 คนกี่กระสอบ" in nudge["messages"][0]["text"]
    owner["sent"].clear()
    line_oa.handle([ev("ประมาณ 1-2 กระสอบค่ะ", uid="UOWNER", mid="o1", token="ro", quotedMessageId="L1")])
    assert sends(owner, "push") == [{"to": "U1", "messages": [{"type": "text", "text": "ประมาณ 1-2 กระสอบค่ะ"}]}]
    assert sends(owner, "reply")[0]["replyToken"] == "ro" and "ส่งให้" in sends(owner, "reply")[0]["messages"][0]["text"]
    db = owner["db"].t
    assert db["oa_asks"][0]["status"] == "answered" and db["oa_kb"][-1]["answer"] == "ประมาณ 1-2 กระสอบค่ะ"
    assert db["oa_kb"][-1]["question"] == ask["question"]
    assert [m["direction"] for m in db["oa_messages"] if m["user_id"] == "UOWNER"] == []      # never stored as a customer's line
    assert [m for m in db["oa_messages"] if m["direction"] == "owner"][0]["user_id"] == "U1"


def test_with_one_ask_open_a_plain_message_answers_it(owner):
    _ask_waiting(owner, "มีน้ำแข็งแห้งไหม")
    owner["sent"].clear()
    line_oa.handle([ev("ไม่มีค่ะ", uid="UOWNER", mid="o1")])
    assert sends(owner, "push")[0]["to"] == "U1" and owner["db"].t["oa_asks"][0]["status"] == "answered"


def test_with_several_open_he_is_asked_which_or_uses_a_number(owner):
    _ask_waiting(owner, "q1", uid="U1", mid="a")
    second = _ask_waiting(owner, "q2", uid="U2", mid="b")
    owner["sent"].clear()
    line_oa.handle([ev("คำตอบ", uid="UOWNER", mid="o1")])
    assert sends(owner, "push") == [] and "#" in sends(owner, "reply")[0]["messages"][0]["text"]
    assert all(a["status"] == "open" for a in owner["db"].t["oa_asks"])
    owner["sent"].clear()
    line_oa.handle([ev(f"#{second['id']} ส่งได้ค่ะ", uid="UOWNER", mid="o2")])
    assert sends(owner, "push") == [{"to": "U2", "messages": [{"type": "text", "text": "ส่งได้ค่ะ"}]}]
    assert [a["status"] for a in owner["db"].t["oa_asks"]] == ["open", "answered"]


def test_a_reply_to_a_nudge_already_answered_sends_nothing(owner):
    _ask_waiting(owner, "q1")
    line_oa.handle([ev("ตอบแล้ว", uid="UOWNER", mid="o1", quotedMessageId="L1")])
    owner["sent"].clear()
    line_oa.handle([ev("อีกครั้ง", uid="UOWNER", mid="o2", quotedMessageId="L1")])
    assert sends(owner, "push") == [] and "ปิดไปแล้ว" in sends(owner, "reply")[0]["messages"][0]["text"]


def test_an_order_only_gets_the_message_and_stays_open(owner):
    owner["ai"].append(ans("รับทราบค่ะ", "order", "งานบวช 12 กระสอบ"))
    line_oa.handle([ev("สั่ง 12 กระสอบ", mid="a")])
    assert owner["db"].t["oa_asks"][0]["kind"] == "order"
    owner["sent"].clear()
    line_oa.handle([ev("เดี๋ยวโทรกลับนะคะ", uid="UOWNER", mid="o1")])
    assert sends(owner, "push")[0]["to"] == "U1"
    assert owner["db"].t["oa_asks"][0]["status"] == "open" and len(owner["db"].t["oa_kb"]) == 2


def test_the_owner_with_nothing_open_is_told_so_and_the_bot_never_answers_him(owner):
    line_oa.handle([ev("สวัสดี", uid="UOWNER", mid="o1")])
    assert sends(owner, "push") == [] and "ไม่มีเรื่อง" in sends(owner, "reply")[0]["messages"][0]["text"]
    assert owner["db"].t["oa_messages"] == [] and owner["db"].t["oa_customers"] == []


def test_the_quoted_nudge_picks_the_ask_even_with_several_open(owner):
    _ask_waiting(owner, "q1", uid="U1", mid="a")           # nudge bubbles L1 (the ask), L2 (how to answer)
    _ask_waiting(owner, "q2", uid="U2", mid="b")           # L3, L4
    owner["sent"].clear()
    line_oa.handle([ev("ตอบ q2", uid="UOWNER", mid="o1", quotedMessageId="L3")])
    assert sends(owner, "push") == [{"to": "U2", "messages": [{"type": "text", "text": "ตอบ q2"}]}]
    assert [a["status"] for a in owner["db"].t["oa_asks"]] == ["open", "answered"]
