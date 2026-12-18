"""ทำความสะอาดหน้าโรง (app/foh_clean.py, app/foh_clean_print.py, the home lines, the endpoints): design 12.9, without rounds (owner 14 Dec
2026: ล้างกรอง is two daily points บ่อ 1 / ถังน้ำดี). Real captions from the shift-leader group 01-14/12/2026; the December fixture is
tests/fixtures/foh_line_2026-12.txt (text rows and the photo / video rows near a cleaning caption, no images)."""
import io
import json
import re
from datetime import date, datetime, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from openpyxl import load_workbook

from app import foh_clean as fc
from app import foh_clean_print as fp
from app import home as h
from app import supabase, users

ROOT = Path(__file__).resolve().parent.parent
FIXTURE = Path(__file__).resolve().parent / "fixtures" / "foh_line_2026-12.txt"
GROUP = "Cshiftleaders"
DEC = date(2026, 12, 1)


def bkk(s: str) -> datetime:
    return datetime.fromisoformat(s)


# --------------------------------------------------------------------------------------------- a small in-memory database
def _split(s: str) -> list[str]:
    out, depth, cur = [], 0, ""
    for ch in s:
        if ch == "," and depth == 0:
            out.append(cur)
            cur = ""
            continue
        depth += ch == "("
        depth -= ch == ")"
        cur += ch
    return out + [cur] if cur else out


def _sv(v):
    if v is None:
        return None
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, list):
        return "{" + ",".join(str(x) for x in v) + "}"
    if isinstance(v, dict):
        return json.dumps(v)
    return str(v)


def _cmp(a: str, b: str):
    for conv in (lambda x: datetime.fromisoformat(x.replace("Z", "+00:00")), float):
        try:
            x, y = conv(a), conv(b)
            if isinstance(x, datetime) and (x.tzinfo is None) != (y.tzinfo is None):
                continue
            return (x > y) - (x < y)
        except (ValueError, TypeError):
            continue
    return (a > b) - (a < b)


class FakeDB:
    SupabaseError = supabase.SupabaseError
    PRIVATE_BUCKET = "customer-files"

    def __init__(self, tables=None):
        self.t = {k: [dict(r) for r in v] for k, v in (tables or {}).items()}
        self.files: dict = {}
        self.ids: dict = {}
        self.calls: list = []

    def rows(self, table):
        if table == "foh_clean_last":
            return self._last()
        return self.t.setdefault(table, [])

    def _last(self):
        out: dict = {}
        for c in self.t.get("foh_clean", []):
            if not c.get("task_key") or not c.get("day") or c.get("area_unknown"):
                continue
            if not (c["status"] == "confirmed" or (c["status"] == "pending" and c["source"] != "photo_ai")):
                continue
            for a in (c.get("areas") or [""]):
                x = out.setdefault((c["task_key"], a), {"task_key": c["task_key"], "area": a, "last_day": None, "last_confirmed_day": None})
                d = str(c["day"])[:10]
                x["last_day"] = max(filter(None, [x["last_day"], d]))
                if c["status"] == "confirmed":
                    x["last_confirmed_day"] = max(filter(None, [x["last_confirmed_day"], d]))
        return list(out.values())

    @classmethod
    def ok(cls, row, key, cond) -> bool:
        if key in ("select", "order", "limit", "offset"):
            return True
        if key in ("and", "or"):
            parts = _split(cond[1:-1])
            tests = [cls.ok(row, p.split(".", 1)[0], p.split(".", 1)[1]) for p in parts]
            return all(tests) if key == "and" else any(tests)
        neg = cond.startswith("not.")
        if neg:
            cond = cond[4:]
        op, val = cond.split(".", 1)
        sv = _sv(row.get(key))
        if op == "eq":
            res = sv == val
        elif op == "neq":
            res = sv != val
        elif op == "in":
            res = sv in _split(val[1:-1])
        elif op == "is":
            res = sv is None if val == "null" else sv == val
        elif op in ("gt", "gte", "lt", "lte"):
            if sv is None:
                res = False
            else:
                c = _cmp(sv, val)
                res = {"gt": c > 0, "gte": c >= 0, "lt": c < 0, "lte": c <= 0}[op]
        else:
            raise AssertionError(cond)
        return not res if neg else res

    def select(self, table, params=None):
        params = params or {}
        self.calls.append(("select", table, dict(params)))
        out = [dict(r) for r in self.rows(table) if all(self.ok(r, k, c) for k, c in params.items())]
        for part in reversed((params.get("order") or "").split(",")):
            if part:
                col, _, d = part.partition(".")
                out.sort(key=lambda r: (r.get(col) is None, _sv(r.get(col)) if not isinstance(r.get(col), int) else r.get(col)), reverse=d.startswith("desc"))
        if "limit" in params and "offset" not in params:
            out = out[: int(params["limit"])]
        return [json.loads(json.dumps(r, default=str)) for r in out]

    def select_all(self, table, params, page=1000):
        return self.select(table, {k: v for k, v in params.items() if k not in ("limit", "offset")})

    DEFAULTS = {"foh_clean": {"areas": [], "area_named": False, "area_unknown": False, "done_at_from": "post", "ai_done_at": None, "status": "pending",
                              "no_photo": False, "line_user_id": None, "poster": None, "worker_id": None, "caption": "", "note": "", "reason": "",
                              "fix": "", "flags": [], "decided_at": None, "decided_by": None, "ai": None, "created_at": "2026-12-14T08:00:00+00:00"},
                "foh_clean_photos": {"kind": "image", "thumb_path": None, "attached_by": "auto", "detached": False, "unsent": False}}

    def insert(self, table, rows, *, on_conflict=None, ignore_duplicates=False):
        self.calls.append(("insert", table, len(rows)))
        out = []
        for r in rows:
            r = json.loads(json.dumps(r, default=str))
            if on_conflict:
                keys = on_conflict.split(",")
                hit = next((x for x in self.rows(table) if all(_sv(x.get(k)) == _sv(r.get(k)) for k in keys) and r.get(keys[0]) is not None), None)
                if hit is not None:
                    if not ignore_duplicates:
                        hit.update(r)
                        out.append(dict(hit))
                    continue
            new = {**self.DEFAULTS.get(table, {}), **r}
            if "id" not in new and table not in ("foh_clean_settings", "foh_clean_tasks"):
                self.ids[table] = self.ids.get(table, 0) + 1
                new["id"] = self.ids[table]
            self.rows(table).append(new)
            out.append(dict(new))
        return out

    def update(self, table, match, values):
        self.calls.append(("update", table, dict(match)))
        out = []
        for r in self.rows(table):
            if all(self.ok(r, k, c) for k, c in match.items()):
                r.update(json.loads(json.dumps(values, default=str)))
                out.append(dict(r))
        return out

    def delete(self, table, match):
        self.calls.append(("delete", table, dict(match)))
        self.t[table] = [r for r in self.rows(table) if not all(self.ok(r, k, c) for k, c in match.items())]

    def storage_upload(self, path, data, content_type, upsert=False, bucket=None):
        self.files[(bucket, path)] = data

    def storage_download(self, path, bucket=None):
        if (bucket, path) not in self.files:
            raise supabase.SupabaseError(f"storage download {path} failed: HTTP 404")
        return self.files[(bucket, path)]

    # helpers for the tests
    def recs(self, **where):
        return [r for r in self.t.get("foh_clean", []) if all(r.get(k) == v for k, v in where.items())]


EMP = {"ปาปี้": "00000000-0000-0000-0000-000000000014", "สำเนา 😊": "00000000-0000-0000-0000-000000000008",
       "อุ๊": "00000000-0000-0000-0000-000000000009", "khin": "00000000-0000-0000-0000-000000000075",
       "Thu Zar": "00000000-0000-0000-0000-000000000017", "หนึ่ง สุกัญญา": "00000000-0000-0000-0000-000000000007"}
EMPLOYEES = [{"id": EMP["ปาปี้"], "code": "SB-FR014", "full_name": "นายปาปี้ ทดสอบ", "nickname": None, "status": "active"},
             {"id": EMP["สำเนา 😊"], "code": "SB-FR008", "full_name": "สำเนา 😊", "nickname": None, "status": "active"},
             {"id": EMP["อุ๊"], "code": "SB-FR009", "full_name": "นางสาวอุ๊ ทดสอบ", "nickname": "อุ๊", "status": "active"},
             {"id": EMP["khin"], "code": "SB-FR075", "full_name": "Khin Test", "nickname": "khin", "status": "active"},
             {"id": EMP["Thu Zar"], "code": "SB-FR017", "full_name": "Thu Zar", "nickname": None, "status": "active"},
             {"id": EMP["หนึ่ง สุกัญญา"], "code": "SB-FR007", "full_name": "สุกัญญา", "nickname": "หนึ่ง", "status": "active"}]


def uid(name: str) -> str:
    return "U" + "".join(f"{ord(c):x}" for c in name)[:30].ljust(30, "0")


def people_rows():
    rows = [{"user_id": uid(n), "employee_id": e, "counts": n != "หนึ่ง สุกัญญา"} for n, e in EMP.items()]
    return rows + [{"user_id": uid("Ohm"), "employee_id": None, "counts": False}, {"user_id": uid("ohm"), "employee_id": None, "counts": False}]


def tasks_rows():
    return [{"key": k, "no": no, "name": name, "sheet_freq": fr, "sort": fc.SORT[k]} for no, k, name, fr, _, _ in fc.TASKS]


def rules_rows():
    return [{"id": i + 1, "task_key": k, "from_day": "2026-12-01", "status": st, "rule": {"every": ev, "unit": "day"}, "need_area": False,
             "set_by": "schema_v117", "set_at": "2026-12-14T00:00:00+00:00"} for i, (no, k, name, fr, st, ev) in enumerate(fc.TASKS)]


def msg(i, at: str, who: str, kind="text", text=None, arrived=True, album=None, group=GROUP, source="group", event="message", unsend=None):
    """A line_messages row (at = Bangkok time 'YYYY-MM-DDTHH:MM[:SS]')."""
    t = bkk(at).replace(tzinfo=fc.BANGKOK)
    return {"id": i, "event_at": t.isoformat(), "event_type": event, "source_type": source, "group_id": group, "user_id": uid(who),
            "display_name": who, "message_type": kind if event == "message" else None, "message_id": str(900000 + i),
            "text": text if kind == "text" else None,
            "media_path": (f"line/{t.astimezone(fc.timezone.utc).date()}/{900000 + i}.{'mp4' if kind == 'video' else 'jpg'}" if arrived and kind != "text" else None),
            "album": album, "unsend_id": unsend}


def make_db(messages=(), **extra):
    tables = {"line_messages": list(messages), "line_people": people_rows(), "employees": EMPLOYEES, "foh_clean_tasks": tasks_rows(),
              "foh_clean_task_rules": rules_rows(), "foh_clean": [], "foh_clean_photos": [], "foh_clean_misses": [],
              "foh_clean_settings": [{"key": "count_from", "value": "2026-12-02"}, {"key": "group_id", "value": GROUP}]}
    tables.update(extra)
    return FakeDB(tables)


@pytest.fixture
def db(monkeypatch):
    d = make_db()
    monkeypatch.setattr(fc, "_sb", lambda: d)
    monkeypatch.setattr(fc, "has_v117", lambda: True)
    monkeypatch.setattr(fc, "now_bkk", lambda: datetime(2026, 12, 14, 15, 0))
    monkeypatch.setattr(fc, "_video_cache", {})
    return d


def fixture_messages():
    out = []
    for line in FIXTURE.read_text(encoding="utf-8").splitlines():
        if not line or line.startswith("#"):
            continue
        i, t, who, kind, val = line.split("|", 4)
        at = (datetime.fromisoformat(t) + timedelta(hours=7)).isoformat()
        kind = {"t": "text", "i": "image", "v": "video"}[kind]
        out.append(msg(int(i), at, who, kind, val if kind == "text" else None, arrived=val == "1"))
    return out


# --------------------------------------------------------------------------------------------- the matcher
REAL = [  # section 3.2: every real caption seen 01-14/12/2026
    ("ทำความสะอาดล้างห้องน้ำค่ะ", [("toilet", [], False, False)]),
    ("ทำความสะอาดห้องน้ำค่ะ", [("toilet", [], False, False)]),
    ("ล้างทำความสะอาดห้องน้ำค่ะ", [("toilet", [], False, False)]),
    ("เปลี่ยนน้ำล้างเท้าค่ะ", [("footbath", ["ซอง", "1-2", "3-4"], False, False)]),
    ("เปลี่ยนน้ำอ่างล้างเท้าค่ะ", [("footbath", ["ซอง", "1-2", "3-4"], False, False)]),
    ("เปลี่ยนนามล้างเท้าค่ะ", [("footbath", ["ซอง", "1-2", "3-4"], False, False)]),
    ("เปลี่ยนน้ำอ่างล้างกระสอบค่ะ", [("sackbath", [], False, False)]),
    ("เปลี่ยนน้ำล้างเท้าเปลี่ยนน้ำล้างกระสอบค่ะ", [("footbath", ["ซอง", "1-2", "3-4"], False, False), ("sackbath", [], False, False)]),
    ("เปลี่ยนน้ำล้างเท้าเปลี่ยนน้ำอ่างล้างกระสอบค่ะ", [("footbath", ["ซอง", "1-2", "3-4"], False, False), ("sackbath", [], False, False)]),
    ("ล้างกรองถังน้ำดีค่ะ", [("filter", ["ถังน้ำดี"], True, False)]),
    ("ล้างกองถังน้ำดีค่ะ", [("filter", ["ถังน้ำดี"], True, False)]),
    ("เปลี่ยนน้ำล้างกรองถังน้ำดีค่ะ", [("filter", ["ถังน้ำดี"], True, False)]),
    (", ล้างกรองถังน้ำดีค่ะ", [("filter", ["ถังน้ำดี"], True, False)]),
    ("ล้างกรองบ่อ 1 ค่ะ", [("filter", ["บ่อ 1"], True, False)]),
    ("ล้างกองบ่อ 1 ค่ะ", [("filter", ["บ่อ 1"], True, False)]),
    ("ตรวจหลังล้างกรองค่ะ", [("water_test", [], False, False)]),
    ("ล้างทำความสะอาดม่านค่ะ", [("curtain", ["1-2", "3-4", "5", "ซอง"], False, False)]),
    ("ทำความสะอาดฝาบ่อค่ะ", [("tank_lid", [], False, False)]),
    ("ล้างทำความสะอาดตู้บนค่ะ", [("cold_top", [], False, False)]),
    ("คนขับหน้าโรงล้างทำความสะอาดรถค่ะ", [("truck", [], False, False)]),
    ("ถังเอามาจากโรบินสันล้างเสร็จแล้วค่ะ", [("rental_bins", [], False, False)]),
]


@pytest.mark.parametrize("text,want", REAL)
def test_every_real_caption_matches(text, want):
    assert fc.match(text) == want


@pytest.mark.parametrize("text,want", [
    ("ตรวจหลังล้างกรองค่ะ", [("water_test", [], False, False)]),                           # the water test, not another filter wash
    ("อุณหภูมิตู้แพ็ค", []), ("อุณหภูมิตู้แพ็คค่ะ", []), ("ค่าน้ำเกลือบ่อ 1 17 ค่ะ", []),    # temperatures / brine: never cleaning
    ("คนขับหน้าโรงล้างทำความสะอาดรถที่ลาน", [("truck", [], False, False)]),               # รถ hides ลาน
    ("เปลี่ยนน้ำอ่างล้างเท้าแลกเปลี่ยนน้ำอ่างล้างกระสอบค่ะ", [("footbath", ["ซอง", "1-2", "3-4"], False, False), ("sackbath", [], False, False)]),
    ("ถัง 450 ของบางใหญ่ที่เก็บมาจากงานโรบินสันล้างใส่รถเบอร์ 39 ไว้เลยนะคะ", [("rental_bins", [], False, False)]),
    ("ล้างม่าน 3-4", [("curtain", ["3-4"], True, False)]),
    ("ล้างม่าน 1/2", [("curtain", ["1-2"], True, False)]),
    ("ล้างพื้นห้องเครื่อง 5", [("mroom_floor", ["3-4-5"], True, False)]),
    ("ล้างพื้นห้องเครื่อง 3/4/5", [("mroom_floor", ["3-4-5"], True, False)]),
    ("ล้างห้องน้ำแข็ง", []),                                                                 # not the toilet: the scan keeps it as '?'
    ("ล้างม่าน ล้างกรองบ่อ 1", [("curtain", ["1-2", "3-4", "5", "ซอง"], False, False), ("filter", ["บ่อ 1"], True, False)]),
    ("ล้างเท้า 14/12", [("footbath", ["ซอง", "1-2", "3-4"], False, False)]),             # a date is never an area
    ("ล้างเท้า 5", [("footbath", [], True, True)]),                                        # no foot bath at 5: ไม่รู้ว่าจุดไหน
    ("ล้างเท้า ซอง", [("footbath", ["ซอง"], True, False)]),
    ("ล้างกรองบ่อ 2", [("filter", [], True, True)]),
    ("เติมคลอรีน", [("footbath", ["ซอง", "1-2", "3-4"], False, False), ("sackbath", [], False, False)]),
    ("เติมคลอรีนอ่างเท้า", [("footbath", ["ซอง", "1-2", "3-4"], False, False)]),
    ("เติมคลอรีนอ่างกระสอบ", [("sackbath", [], False, False)]),
    ("ล้างห้องเย็น", []), ("ล้างพื้น", []), ("ล้างเสร็จแล้วค่ะ", []),                      # the owner picks
    ("ตรวจ pH TDS", [("water_test", [], False, False)]),
    ("ล้างเท้า 8:00", [("footbath", ["ซอง", "1-2", "3-4"], False, False)]),              # a time is never an area
    ("ล้างเท้า 08.00 น ค่ะ", [("footbath", ["ซอง", "1-2", "3-4"], False, False)]),
    ("ล้างอ่างน้ำมัน", [("oil_tub", [], False, False)]),                                     # longer first: not อ่างน้ำ
    ("ล้างหลอดไฟดักแมลง", [("bug_lamp", [], False, False)]),
    ("ล้างชั้นวางกระสอบ", [("sack_rack", [], False, False)]),
    ("ล้างตู้เเพค", [("cold_pack", [], False, False)]),
    # review 14 Dec 2026 (L4-L6): ไม่สามารถ is not รถ; ขัดข้อง (broken) is not ขัด; ตรวจ alone is the mechanic looking; clock words and
    # counts are never points; หนึ่ง is 1 only after an item word or บ่อ; บ่อ N is a point of the filter only
    ("กวาดลานแล้วค่ะ ไม่สามารถล้างได้", [("yard", [], False, False)]),
    ("ห้องเย็นตู้บนขัดข้องค่ะ", []), ("ห้องเครื่อง 1 ขัดข้อง", []), ("ช่างตรวจตู้บนค่ะ", []),
    ("ขัดตู้บน", [("cold_top", [], False, False)]),
    ("ล้างห้องเครื่อง 2 ทุ่ม", [("mroom_floor", ["1-2", "3-4-5", "ซอง"], False, False)]),
    ("เปลี่ยนน้ำล้างเท้าตี 4", [("footbath", ["ซอง", "1-2", "3-4"], False, False)]),
    ("เปลี่ยนน้ำล้างเท้า 8 โมง", [("footbath", ["ซอง", "1-2", "3-4"], False, False)]),
    ("เปลี่ยนน้ำล้างเท้า 8 น ค่ะ", [("footbath", ["ซอง", "1-2", "3-4"], False, False)]),
    ("เปลี่ยนน้ำล้างเท้า 3 อ่าง", [("footbath", ["ซอง", "1-2", "3-4"], False, False)]),
    ("ล้างม่าน 4 ผืน", [("curtain", ["1-2", "3-4", "5", "ซอง"], False, False)]),
    ("ล้างม่านพี่หนึ่งทำ", [("curtain", ["1-2", "3-4", "5", "ซอง"], False, False)]),
    ("ล้างม่าน หนึ่ง", [("curtain", ["1-2"], True, False)]),
    ("ล้างกรองบ่อหนึ่งค่ะ", [("filter", ["บ่อ 1"], True, False)]),
    ("ล้างกรองบ่อ 1 น้ำใส", [("filter", ["บ่อ 1"], True, False)]),
    ("เปลี่ยนน้ำล้างเท้าโรงซองบ่อ 1", [("footbath", ["ซอง"], True, False)]),
    ("เติมคลอรีน 4 จุด", [("footbath", ["ซอง", "1-2", "3-4"], False, False), ("sackbath", [], False, False)]),
    ("เติมคลอรีนอ่างเท้า 100 ppm", [("footbath", ["ซอง", "1-2", "3-4"], False, False), ("chlorine_ppm", [], False, False)]),
])
def test_matcher_edge_cases(text, want):
    assert fc.match(text) == want


def test_candidates_need_a_job_word_and_no_reading():
    assert fc.is_candidate("ล้างเสร็จแล้วค่ะ") and fc.is_candidate("เติมคลอรีน")
    assert not fc.is_candidate("ม่าน 3-4") and not fc.is_candidate("อุณหภูมิบ่อหนึ่งค่ะ") and not fc.is_candidate("พนักงานกะเช้า 8 โมงถึง 20:00 น ค่ะ")
    assert fc.normalise("ล้างกองบ่อ 1 ค่ะ") == "ล้างกรองบ่อ1" and fc.normalise("ตรวจ pH TDS") == "ตรวจphtds"
    assert fc.areas_in("3-4ล้างกรองบ่อ1", "curtain") == (["3-4"], True, False)                # only up to the next job word
    assert fc.areas_in("", "curtain") == (["1-2", "3-4", "5", "ซอง"], False, False)


def test_the_task_list_has_41_items_and_the_schema_seeds_the_same():
    assert len(fc.TASKS) == 41 and sorted(t[0] for t in fc.TASKS) == list(range(1, 42))
    assert "chlorine_topup" not in fc.TASK_KEYS
    now = [t for t in fc.TASKS if t[4] == "now"]
    assert len(now) == 13 and sum(len(fc.points_of(t[1])) for t in now) == 21                 # 21 grid rows
    assert sum(len(fc.points_of(t[1])) for t in now if t[5] == 1) == 12
    sql = (ROOT / "schema_v117.sql").read_text(encoding="utf-8")
    seeded = re.findall(r"\((\d+), '(\w+)', '([^']*)', '([^']*)', (\d+)\)", sql)
    assert [(int(n), k, name, fr, int(s)) for n, k, name, fr, s in seeded] == [(no, k, name, fr, fc.SORT[k]) for no, k, name, fr, _, _ in fc.TASKS]
    rules = re.findall(r"\('(\w+)', '(now|later|not_tracked|mechanic|elsewhere)', (\d+)\)", sql)
    assert [(k, st, int(e)) for k, st, e in rules] == [(k, st, ev) for _, k, _, _, st, ev in fc.TASKS]
    assert "'\"2026-12-02\"'" in sql and "having count(distinct group_id) = 1" in sql and "round" not in sql.split("-- ----")[1]
    assert "line_messages_event_at on line_messages (event_at)" in sql and "revoke all on foh_clean_last from anon, authenticated" in sql


# --------------------------------------------------------------------------------------------- days
def test_the_working_day_changes_at_four_and_a_day_is_judged_at_eight():
    assert fc.working_day(bkk("2026-12-07T00:02")) == date(2026, 12, 6)
    assert fc.working_day(bkk("2026-12-07T03:59")) == date(2026, 12, 6)
    assert fc.working_day(bkk("2026-12-07T04:00")) == date(2026, 12, 7)
    assert fc.working_day(bkk("2026-12-07T07:15")) == date(2026, 12, 7)
    d = date(2026, 12, 13)
    assert not fc.judged(d, bkk("2026-12-14T07:59")) and fc.judged(d, bkk("2026-12-14T08:00"))
    assert fc.last_judged(bkk("2026-12-14T07:59")) == date(2026, 12, 12) and fc.last_judged(bkk("2026-12-14T08:00")) == d


# --------------------------------------------------------------------------------------------- attaching photos
def P(i, at, who="สำเนา", album=None, unsent=False):
    return {"id": i, "at": bkk(at), "poster": who, "album": album, "unsent": unsent}


def C(i, at, who="สำเนา"):
    return {"id": i, "at": bkk(at), "poster": who}


def test_photos_before_the_caption_are_its_own():
    media = [P(1, "2026-12-13T20:00"), P(2, "2026-12-13T21:20"), P(3, "2026-12-13T21:25"), P(4, "2026-12-13T21:31"), P(5, "2026-12-13T21:31", "อุ๊")]
    got = fc.attach([C(10, "2026-12-13T21:32")], media, [C(10, "2026-12-13T21:32")])
    assert got == {10: [2, 3, 4]}                     # 20:00 is past the 10-minute gap; อุ๊'s photo is not สำเนา's


def test_the_run_back_stops_at_the_posters_previous_text_and_after_30_minutes():
    media = [P(1, "2026-12-13T07:00"), P(2, "2026-12-13T07:05"), P(3, "2026-12-13T07:09"), P(4, "2026-12-13T07:15"), P(5, "2026-12-13T07:22")]
    texts = [C(9, "2026-12-13T07:06", "สำเนา"), C(10, "2026-12-13T07:30")]
    assert fc.attach([C(10, "2026-12-13T07:30")], media, texts) == {10: [3, 4, 5]}
    long = [P(i, f"2026-12-13T06:{m:02d}") for i, m in enumerate(range(20, 60, 5), start=1)]
    assert fc.attach([C(10, "2026-12-13T07:00")], long, [C(10, "2026-12-13T07:00")]) == {10: [3, 4, 5, 6, 7, 8]}     # 06:30 .. 06:55


def test_a_caption_posted_before_its_photos_takes_the_next_five_minutes():
    # 08/12 07:23 อุ๊ "ล้างทำความสะอาดห้องน้ำค่ะ", then the toilet photos
    media = [P(1, "2026-12-08T07:23:40", "อุ๊"), P(2, "2026-12-08T07:24:10", "อุ๊"), P(3, "2026-12-08T07:29", "อุ๊")]
    texts = [C(10, "2026-12-08T07:23", "อุ๊"), C(11, "2026-12-08T07:59", "อุ๊")]
    assert fc.attach([C(10, "2026-12-08T07:23", "อุ๊")], media, texts) == {10: [1, 2]}


def test_photos_between_two_captions_go_to_the_later_one():
    media = [P(1, "2026-12-13T21:20"), P(2, "2026-12-13T21:21"), P(3, "2026-12-13T21:23"), P(4, "2026-12-13T21:24")]
    caps = [C(10, "2026-12-13T21:22"), C(11, "2026-12-13T21:25")]
    assert fc.attach(caps, media, caps) == {10: [1, 2], 11: [3, 4]}
    # A caption with nothing before it never takes the photos of the text that follows them (12/12 08:02: the crew photo before
    # "พนักงานกะเช้า ..." is not the foot bath's)
    media = [P(1, "2026-12-12T08:02:20", "อุ๊")]
    texts = [C(10, "2026-12-12T08:02", "อุ๊"), C(11, "2026-12-12T08:02:40", "อุ๊")]
    assert fc.attach([texts[0]], media, texts) == {10: []}


def test_a_mixed_loading_burst_is_capped_at_12_loose_photos_but_an_album_is_never_split():
    media = [P(i, f"2026-12-13T21:{10 + i:02d}") for i in range(1, 16)]               # 15 photos a minute apart
    got = fc.attach([C(99, "2026-12-13T21:26")], media, [C(99, "2026-12-13T21:26")])
    assert got[99] == list(range(4, 16))                                                  # the nearest 12
    album = [P(100 + i, f"2026-12-13T21:{10 + i:02d}", album="set1") for i in range(15)]
    got = fc.attach([C(99, "2026-12-13T21:26")], album, [C(99, "2026-12-13T21:26")])
    assert got[99] == [100 + i for i in range(15)]


def test_unsent_taken_and_other_posters_photos_are_never_attached():
    media = [P(1, "2026-12-02T07:55", "khin"), P(2, "2026-12-02T07:57", "อุ๊", unsent=True), P(3, "2026-12-02T07:58", "อุ๊")]
    cap = C(10, "2026-12-02T08:00", "อุ๊")
    assert fc.attach([cap], media, [cap], taken={3}) == {10: []}                          # 02/12: khin took the water-test photos
    picker = fc.day_photos(date(2026, 12, 2), media + [P(4, "2026-12-03T03:00", "khin"), P(5, "2026-12-03T04:10", "khin")], "อุ๊")
    assert [m["id"] for m in picker] == [2, 3, 1, 4]                                       # the poster's first; 03:00 is still 02/12


# --------------------------------------------------------------------------------------------- the scan
def test_scan_makes_records_once_and_keeps_the_owners_changes(db):
    db.t["line_messages"] = [
        msg(1, "2026-12-13T21:30", "สำเนา 😊", "image"), msg(2, "2026-12-13T21:31", "สำเนา 😊", "image"),
        msg(3, "2026-12-13T21:32", "สำเนา 😊", "text", "เปลี่ยนน้ำล้างเท้าค่ะ"),
        msg(4, "2026-12-13T21:40", "สำเนา 😊", "text", "ล้างห้องน้ำแข็ง"),                    # no item: '?'
        msg(5, "2026-12-13T21:41", "สำเนา 😊", "text", "อุณหภูมิบ่อหนึ่ง"),                   # not a candidate
        msg(6, "2026-12-13T21:42", "Ohm", "text", "ตรวจน้ำไม่มีใครส่งมาหลายวันแล้วนะครับ"),  # the owner's own account: never a record
        msg(7, "2026-12-13T21:43", "สำเนา 😊", "text", "ล้างม่าน", group="Cother"),         # another group
        msg(8, "2026-12-13T21:44", "สำเนา 😊", "text", "ล้างม่าน", source="user"),          # a one-to-one chat
    ]
    out = fc.scan(date(2026, 12, 13))
    assert out["new"] == 2 and out["photos_added"] == 2
    foot = db.recs(match_key="footbath")[0]
    assert (foot["task_key"], foot["areas"], foot["area_named"], foot["no_photo"], foot["day"], foot["poster"]) == (
        "footbath", ["ซอง", "1-2", "3-4"], False, False, "2026-12-13", "สำเนา")
    assert fc.to_bkk(foot["done_at"]) == bkk("2026-12-13T21:30") and foot["worker_id"] == EMP["สำเนา 😊"]
    q = db.recs(match_key="?")[0]
    assert q["task_key"] is None and q["line_row_id"] == 4 and len(db.t["foh_clean"]) == 2
    # the owner moves the '?' record to an item; a rerun creates nothing and changes nothing the owner did
    fc.decide(q["id"], "edit", {"task_key": "cold_top"})
    fc.decide(foot["id"], "detach", {"line_row_id": 1})
    again = fc.scan(date(2026, 12, 13))
    assert again["new"] == 0 and len(db.t["foh_clean"]) == 2 and db.recs(id=q["id"])[0]["task_key"] == "cold_top"
    rows = {p["line_row_id"]: p for p in db.t["foh_clean_photos"] if p["clean_id"] == foot["id"]}
    assert rows[1]["detached"] and not rows[2]["detached"]                                       # the untick is kept
    assert fc.to_bkk(db.recs(id=foot["id"])[0]["done_at"]) == bkk("2026-12-13T21:31")            # the earliest photo still ticked


def test_late_photos_join_a_waiting_record(db):
    db.t["line_messages"] = [msg(3, "2026-12-08T07:23", "อุ๊", "text", "ล้างทำความสะอาดห้องน้ำค่ะ")]
    fc.scan(date(2026, 12, 8))
    rec = db.recs(match_key="toilet")[0]
    assert rec["no_photo"]
    db.t["line_messages"] += [msg(4, "2026-12-08T07:20", "อุ๊", "image", arrived=False), msg(5, "2026-12-08T07:22", "อุ๊", "video", arrived=False)]
    fc.scan(date(2026, 12, 8))
    rec = db.recs(id=rec["id"])[0]
    assert not rec["no_photo"] and fc.to_bkk(rec["done_at"]) == bkk("2026-12-08T07:20")
    shown = fc.records_out([rec])[0]
    assert shown["waiting_file"] and not shown["tick"] and [p["arrived"] for p in shown["photos"]] == [False, False]
    for m in db.t["line_messages"]:
        if m["id"] in (4, 5):
            m["media_path"] = f"line/x/{m['message_id']}.jpg"
    shown = fc.records_out([db.recs(id=rec["id"])[0]])[0]
    assert shown["tick"] and not shown["waiting_file"]


def test_unsent_captions_and_photos(db):
    db.t["line_messages"] = [
        msg(1, "2026-12-13T07:20", "อุ๊", "image"), msg(2, "2026-12-13T07:21", "อุ๊", "text", "ทำความสะอาดห้องน้ำค่ะ"),
        msg(3, "2026-12-13T21:25", "สำเนา 😊", "image"), msg(4, "2026-12-13T21:26", "สำเนา 😊", "text", "ล้างกรองบ่อ 1 ค่ะ"),
        msg(5, "2026-12-13T21:27", "สำเนา 😊", "image"), msg(6, "2026-12-13T21:28", "สำเนา 😊", "text", "ล้างกรองถังน้ำดีค่ะ"),
        msg(7, "2026-12-13T22:00", "สำเนา 😊", "text", "ทำความสะอาดฝาบ่อค่ะ")]
    fc.scan(date(2026, 12, 13))
    toilet, bo, tank, lid = db.recs(match_key="toilet")[0], db.recs(line_row_id=4)[0], db.recs(line_row_id=6)[0], db.recs(line_row_id=7)[0]
    fc.decide(toilet["id"], "confirm", {})
    fc.decide(tank["id"], "confirm", {})
    db.t["line_messages"] += [msg(20, "2026-12-13T21:40", "อุ๊", event="unsend", unsend="900002"),            # the confirmed toilet caption
                              msg(21, "2026-12-13T22:01", "สำเนา 😊", event="unsend", unsend="900007"),       # the waiting ฝาบ่อ caption
                              msg(22, "2026-12-13T21:42", "สำเนา 😊", event="unsend", unsend="900005"),       # the confirmed record's photo
                              msg(23, "2026-12-13T21:43", "สำเนา 😊", event="unsend", unsend="900003")]       # the waiting record's photo
    fc.scan(date(2026, 12, 13))
    assert db.recs(id=lid["id"])[0]["status"] == "void" and db.recs(id=bo["id"])[0]["status"] == "pending"
    assert db.recs(id=bo["id"])[0]["no_photo"]                                                     # its only photo was unsent
    t = db.recs(id=toilet["id"])[0]
    assert t["status"] == "confirmed" and t["flags"] == ["caption_unsent"]
    k = db.recs(id=tank["id"])[0]
    assert k["status"] == "confirmed" and k["flags"] == ["photo_unsent"]
    kp = [p for p in db.t["foh_clean_photos"] if p["clean_id"] == tank["id"]][0]
    assert kp["unsent"] and not kp["detached"]                                                     # evidence stays on a decided record
    bp = [p for p in db.t["foh_clean_photos"] if p["clean_id"] == bo["id"]][0]
    assert bp["unsent"] and bp["detached"]
    assert {r["id"] for r in fc.queue()["flagged"]} == {toilet["id"], tank["id"]}
    fc.decide(toilet["id"], "ack")
    assert db.recs(id=toilet["id"])[0]["flags"] == ["caption_unsent_seen"] and fc.records_out(db.recs(id=toilet["id"]))[0]["flags"] == []
    assert {r["id"] for r in fc.queue()["flagged"]} == {tank["id"]}
    # the unsend is read again for 2 days: a looked-at flag never comes back (review 14 Dec 2026, L3)
    assert fc.scan(date(2026, 12, 13))["flagged"] == 0 and db.recs(id=toilet["id"])[0]["flags"] == ["caption_unsent_seen"]
    assert {r["id"] for r in fc.queue()["flagged"]} == {tank["id"]}
    fc.decide(tank["id"], "ack")
    assert not fc.queue()["flagged"]


def test_scan_never_changes_a_decided_record(db):
    db.t["line_messages"] = [msg(2, "2026-12-13T07:21", "อุ๊", "text", "ล้างทำความสะอาดม่านค่ะ")]
    fc.scan(date(2026, 12, 13))
    rec = db.recs(match_key="curtain")[0]
    fc.decide(rec["id"], "confirm", {"areas": ["3-4"], "done_at": "2026-12-13T06:50", "worker_id": EMP["khin"]})
    before = dict(db.recs(id=rec["id"])[0])
    db.t["line_messages"] += [msg(1, "2026-12-13T07:15", "อุ๊", "image")]
    fc.scan(date(2026, 12, 13))
    after = db.recs(id=rec["id"])[0]
    assert after == before and not [p for p in db.t["foh_clean_photos"] if p["clean_id"] == rec["id"]]
    assert (after["areas"], after["area_named"], after["done_at_from"], after["day"]) == (["3-4"], True, "owner", "2026-12-13")


def test_editing_done_at_moves_the_working_day(db):
    db.t["line_messages"] = [msg(2, "2026-12-07T04:10", "สำเนา 😊", "text", "ล้างกรองบ่อ 1 ค่ะ")]
    fc.scan(date(2026, 12, 6))
    rec = db.recs(match_key="filter")[0]
    assert rec["day"] == "2026-12-07"
    out = fc.decide(rec["id"], "edit", {"done_at": "2026-12-07T03:30"})                    # done at 03:30, posted at 04:10
    assert out["day"] == "2026-12-06" and out["done_at_from"] == "owner"
    fc.scan(date(2026, 12, 6))
    assert db.recs(id=rec["id"])[0]["day"] == "2026-12-06"                                  # the scan keeps the owner's time
    with pytest.raises(fc.FohCleanError):
        fc.decide(rec["id"], "edit", {"done_at": "2026-12-20T10:00"})


def test_job_returns_at_once_while_a_run_is_going(monkeypatch):
    started = []

    def start(self, k):                         # the thread starts with the lock already held, and the run releases it
        assert fc._job_lock.locked()
        started.append(k["name"])
        fc._job_lock.release()
    monkeypatch.setattr(fc, "has_v117", lambda: True)
    monkeypatch.setattr(fc.threading, "Thread", lambda **k: type("T", (), {"start": lambda self: start(self, k)})())
    monkeypatch.setitem(fc._job_state, "last", 0.0)
    with fc._job_lock:
        assert fc.job() is False and fc.rescan("2026-12-01") == {"started": False, "message": "กำลังทำอยู่"}
    assert fc.job() is True and started == ["foh-clean"]
    assert fc.job() is False                                                                # throttled: once in 5 minutes
    assert fc.rescan("2026-12-01") == {"started": True, "since": "2026-12-01"} and started[-1] == "foh-clean-rescan"


def _photos_of(db, rec_id, live=True):
    return sorted(p["line_row_id"] for p in db.t["foh_clean_photos"] if p["clean_id"] == rec_id and (not live or not p["detached"]))


def test_a_two_item_caption_keeps_its_photos_when_one_item_is_decided_or_unticked(db):
    # review 14 Dec 2026 (L1): confirming the foot bath of a two-item caption took the photos off the sack bath still waiting
    db.t["line_messages"] = [msg(1, "2026-12-13T21:20", "สำเนา 😊", "image"), msg(2, "2026-12-13T21:21", "สำเนา 😊", "image"),
                             msg(3, "2026-12-13T21:22", "สำเนา 😊", "text", "เปลี่ยนน้ำล้างเท้าเปลี่ยนน้ำล้างกระสอบค่ะ")]
    fc.scan(date(2026, 12, 13))
    foot, sack = db.recs(match_key="footbath")[0], db.recs(match_key="sackbath")[0]
    assert _photos_of(db, foot["id"]) == _photos_of(db, sack["id"]) == [1, 2]
    fc.decide(foot["id"], "confirm", {})
    fc.decide(sack["id"], "detach", {"line_row_id": 2})
    out = fc.scan(date(2026, 12, 13))
    assert out["photos_removed"] == 0 and out["photos_added"] == 0
    s = db.recs(id=sack["id"])[0]
    assert _photos_of(db, sack["id"]) == [1] and not s["no_photo"] and fc.to_bkk(s["done_at"]) == bkk("2026-12-13T21:20")
    fc.decide(sack["id"], "attach", {"line_row_id": 2})
    fc.decide(foot["id"], "reopen")
    fc.decide(foot["id"], "detach", {"line_row_id": 1})                          # an untick on one record binds only that record
    fc.decide(foot["id"], "confirm", {})
    fc.scan(date(2026, 12, 13))
    assert _photos_of(db, sack["id"]) == [1, 2] and _photos_of(db, foot["id"]) == [2]


def test_a_caption_posted_again_after_an_unsend_gets_the_photos(db):
    # review 14 Dec 2026 (L2): the void record kept its photos from the caption posted again, which became แจ้งไม่มีรูป
    db.t["line_messages"] = [msg(1, "2026-12-13T21:20", "สำเนา 😊", "image"), msg(2, "2026-12-13T21:21", "สำเนา 😊", "text", "ล้างกรองบ่อ 2 ค่ะ")]
    fc.scan(date(2026, 12, 13))
    old = db.recs(line_row_id=2)[0]
    assert _photos_of(db, old["id"]) == [1]
    db.t["line_messages"] += [msg(3, "2026-12-13T21:22", "สำเนา 😊", event="unsend", unsend="900002"),
                              msg(4, "2026-12-13T21:23", "สำเนา 😊", "text", "ล้างกรองบ่อ 1 ค่ะ")]
    fc.scan(date(2026, 12, 13))
    new = db.recs(line_row_id=4)[0]
    assert db.recs(id=old["id"])[0]["status"] == "void"
    assert _photos_of(db, new["id"]) == [1] and not db.recs(id=new["id"])[0]["no_photo"]
    fc.scan(date(2026, 12, 13))                                                  # and it stays
    assert _photos_of(db, new["id"]) == [1] and not db.recs(id=new["id"])[0]["no_photo"]


def test_an_owner_photo_from_earlier_in_the_day_keeps_its_time(db):
    # review 14 Dec 2026 (L7): a photo older than the rows the scan reads (since - 2 h) was dropped from the times, and the record became
    # แจ้งไม่มีรูป again with the caption's time
    db.t["line_messages"] = [msg(1, "2026-12-12T10:00", "khin", "image"), msg(2, "2026-12-12T14:30", "อุ๊", "text", "ตรวจหลังล้างกรองค่ะ")]
    fc.scan(date(2026, 12, 12))
    rec = db.recs(line_row_id=2)[0]
    assert rec["no_photo"]
    fc.decide(rec["id"], "attach", {"line_row_id": 1})
    rec = db.recs(id=rec["id"])[0]
    assert not rec["no_photo"] and fc.to_bkk(rec["done_at"]) == bkk("2026-12-12T10:00")
    fc.scan()                                                                     # the last 48 h from 14/12 15:00: rows from 12/12 13:00
    after = db.recs(id=rec["id"])[0]
    assert not after["no_photo"] and fc.to_bkk(after["done_at"]) == bkk("2026-12-12T10:00") and after["day"] == "2026-12-12"


def test_the_owners_change_during_a_scan_wins(db, monkeypatch):
    # review 14 Dec 2026 (S1): every write of the scan is conditional on what it read
    db.t["line_messages"] = [msg(1, "2026-12-13T21:20", "สำเนา 😊", "image"), msg(2, "2026-12-13T21:21", "สำเนา 😊", "text", "ล้างกรองบ่อ 1 ค่ะ"),
                             msg(3, "2026-12-13T21:30", "สำเนา 😊", "text", "ทำความสะอาดฝาบ่อค่ะ")]
    fc.scan(date(2026, 12, 13))
    bo, lid = db.recs(line_row_id=2)[0], db.recs(line_row_id=3)[0]
    db.t["line_messages"] += [msg(4, "2026-12-13T21:31", "สำเนา 😊", event="unsend", unsend="900003")]
    real_select = db.select

    def select(table, params=None):                                              # the owner acts right after the scan read the records
        out = real_select(table, params)
        if table == "foh_clean" and (params or {}).get("line_row_id"):
            for r in db.t["foh_clean"]:
                if r["id"] == lid["id"]:
                    r.update(status="confirmed")
                if r["id"] == bo["id"]:
                    r.update(done_at="2026-12-13T20:00:00+07:00", day="2026-12-13", done_at_from="owner")
            db.t["line_messages"] = [m for m in db.t["line_messages"] if m["id"] != 1] + [msg(5, "2026-12-13T21:19", "สำเนา 😊", "image")]
        if table == "foh_clean_photos":                                          # ... and keeps the photo the scan is about to drop
            for p in db.t["foh_clean_photos"]:
                if p["line_row_id"] == 1:
                    p["attached_by"] = "owner"
        return out
    monkeypatch.setattr(db, "select", select)
    out = fc.scan(date(2026, 12, 13))
    assert out["voided"] == 0 and db.recs(id=lid["id"])[0]["status"] == "confirmed"
    b = db.recs(id=bo["id"])[0]
    assert (b["done_at"], b["done_at_from"]) == ("2026-12-13T20:00:00+07:00", "owner")
    assert 1 in _photos_of(db, bo["id"])
    monkeypatch.setattr(db, "select", real_select)
    fc.scan(date(2026, 12, 13))                                                   # the next scan flags the confirmed one
    assert db.recs(id=lid["id"])[0]["flags"] == ["caption_unsent"]


def test_a_caption_with_a_record_is_never_matched_again(db, monkeypatch):
    # review 14 Dec 2026 (L8): after a change of WORDS a rescan never puts a second record beside one the owner moved or dismissed
    db.t["line_messages"] = [msg(1, "2026-12-13T21:20", "สำเนา 😊", "text", "ล้างห้องน้ำแข็ง")]
    fc.scan(date(2026, 12, 13))
    q = db.recs(line_row_id=1)[0]
    fc.decide(q["id"], "dismiss")
    monkeypatch.setattr(fc, "match", lambda text, day=None: [("cold_top", [], False, False)])
    assert fc.scan(date(2026, 12, 13))["new"] == 0 and len(db.t["foh_clean"]) == 1


def test_a_backfill_answered_started_always_runs(monkeypatch):
    # review 14 Dec 2026 (S4): the lock is taken before the thread starts, so the 5-minute job cannot slip in between
    threads = []
    monkeypatch.setattr(fc, "has_v117", lambda: True)
    monkeypatch.setattr(fc.threading, "Thread", lambda **k: type("T", (), {"start": lambda self: threads.append(k)})())
    monkeypatch.setitem(fc._job_state, "last", 0.0)
    try:
        assert fc.rescan("2026-12-01")["started"] is True and fc._job_lock.locked()
        assert fc.job() is False and len(threads) == 1                           # the job waits for the backfill
    finally:
        fc._job_lock.release()


def test_scan_does_nothing_before_the_schema_or_without_a_group(db, monkeypatch):
    db.t["foh_clean_settings"] = [{"key": "count_from", "value": "2026-12-02"}]
    db.t["line_messages"] = [msg(2, "2026-12-13T07:21", "อุ๊", "text", "ล้างทำความสะอาดม่านค่ะ")]
    assert fc.scan(date(2026, 12, 13)) == {"ready": True, "skipped": "no group"} and not db.t["foh_clean"]
    monkeypatch.setattr(fc, "has_v117", lambda: False)
    assert fc.scan() == {"ready": False} and fc.month_view("2026-12")["ready"] is False


# --------------------------------------------------------------------------------------------- the grid
def rec(i, task, day, status="pending", areas=None, source="line", no_photo=False, **k):
    return {"id": i, "task_key": task, "day": day, "status": status, "areas": areas if areas is not None else [a for a in fc.points_of(task) if a],
            "source": source, "no_photo": no_photo, "area_unknown": False, **k}


def grid(records, misses=(), now="2026-12-14T15:00", rules=None, count_from=date(2026, 12, 2), month="2026-12", for_print=False, last=()):
    return fc.month_grid(tasks_rows(), rules or rules_rows(), records, list(misses), list(last), month, bkk(now), count_from, for_print=for_print)


def row(g, task, area=""):
    return next(r for r in g["rows"] if r["task"] == task and r["area"] == area)


def marks(r, upto=31):
    return "".join(c["s"] or " " for c in r["cells"][:upto])


def test_daily_misses_count_only_once_judged_and_from_count_from():
    g = grid([rec(1, "toilet", "2026-12-13")], now="2026-12-14T07:59")
    assert marks(row(g, "toilet"), 15) == ".-----------o  "                                    # 13/12 done; 14/12 not judged yet
    assert marks(row(grid([], now="2026-12-14T08:00"), "toilet"), 15) == ".------------  "
    assert len(g["rows"]) == 21 and [r["group"] for r in g["rows"]].count("daily") == 12
    later = rules_rows() + [{"id": 99, "task_key": "toilet", "from_day": "2026-12-10", "status": "later", "rule": {"every": 1}},
                            {"id": 100, "task_key": "toilet", "from_day": "2026-12-12", "status": "now", "rule": {"every": 1}}]
    assert marks(row(grid([], rules=later), "toilet"), 15) == ".--------..--  "               # counts again from 12/12


def test_a_status_changed_later_never_changes_a_past_month():
    feb = rules_rows() + [{"id": 99, "task_key": "curtain", "from_day": "2027-02-01", "status": "later", "rule": {"every": 7}}]
    dec, dec2 = grid([]), grid([], rules=feb)
    assert [r["label"] for r in dec["rows"]] == [r["label"] for r in dec2["rows"]] and marks(row(dec, "curtain", "1-2")) == marks(row(dec2, "curtain", "1-2"))
    p1 = grid([], for_print=True)
    p2 = grid([], rules=feb, for_print=True)
    assert p1["problems"] == p2["problems"]
    assert not [r for r in grid([], rules=feb, month="2027-02", now="2027-02-20T10:00")["rows"] if r["task"] == "curtain"]


def test_cell_precedence_and_text_only_counts_on_screen():
    recs = [rec(1, "toilet", "2026-12-05", "rejected", reason="รูปเก่า"), rec(2, "toilet", "2026-12-05"),
            rec(3, "toilet", "2026-12-06", "rejected", reason="ไม่ใช่ห้องน้ำ"),
            rec(4, "sackbath", "2026-12-10", no_photo=True), rec(5, "toilet", "2026-12-07", "confirmed", source="owner", note="x"),
            rec(6, "toilet", "2026-12-08", "pending", source="photo_ai")]
    g = grid(recs)
    t = row(g, "toilet")
    assert [t["cells"][i]["s"] for i in (4, 5, 6, 7)] == ["o", "X", "M", "a"]
    assert t["cells"][4]["ids"] == [1, 2] and t["cells"][7]["missed"] and not t["cells"][4]["missed"]
    assert row(g, "sackbath")["cells"][9]["s"] == "t" and not row(g, "sackbath")["cells"][9]["missed"]


def test_weekly_points_are_due_within_7_days_of_last_done():
    recs = [rec(1, "curtain", "2026-12-03", areas=["3-4"]), rec(2, "curtain", "2026-12-12", "rejected", areas=["3-4"]),
            rec(3, "curtain", "2026-12-13", "pending", areas=["3-4"], source="photo_ai")]
    g = grid(recs)
    c34 = row(g, "curtain", "3-4")
    assert marks(c34, 15) == "..o.......!Xa! "                          # done 03/12: due by 10/12, ! from 11/12; rejected / AI never reset
    assert marks(row(g, "curtain", "1-2"), 15) == ".........!!!!! "     # never done: counts from 02/12, overdue from 10/12
    assert c34["last_day"] == "2026-12-03" and c34["since_days"] == 11 and row(g, "curtain", "1-2")["since_days"] is None
    old = grid([], last=[{"task_key": "dip_tank", "area": "", "last_day": "2026-09-15", "last_confirmed_day": "2026-09-15"}])
    assert row(old, "dip_tank")["since_days"] == 90                     # last done long ago, from the view (no date window)


def test_items_that_are_not_now_are_never_missed_and_listed_apart():
    g = grid([rec(1, "truck", "2026-12-08"), rec(2, "rental_bins", "2026-12-07", "confirmed")])
    assert not [r for r in g["rows"] if r["task"] in ("truck", "rental_bins")]
    assert [(o["task"], o["task_status_label"], o["status"]) for o in g["others"]] == [("truck", "ที่อื่น", "pending"), ("rental_bins", "ไม่บันทึก", "confirmed")]
    assert g["pending"] == 1


def test_owner_notes_on_a_missed_cell_and_excused_days(db):
    out = fc.set_miss({"task": "mroom_floor", "area": "1-2", "day": "2026-12-10", "cause": "ไฟตก เครื่องดับ", "excused": True})
    assert out["excused"] and out["noted_by"] == "เจ้าของ"
    with pytest.raises(fc.FohCleanError):
        fc.set_miss({"task": "mroom_floor", "area": "5", "day": "2026-12-10", "cause": "x"})
    g = fc.month_view("2026-12")
    c = row(g, "mroom_floor", "1-2")["cells"][9]
    assert (c["s"], c["missed"], c["excused"], c["cause"]) == ("-", True, True, "ไฟตก เครื่องดับ")
    assert row(g, "mroom_floor", "3-4-5")["cells"][9]["cause"] == ""                       # per point
    assert fc.set_miss({"task": "mroom_floor", "area": "1-2", "day": "2026-12-10"})["deleted"] and not db.t["foh_clean_misses"]


# --------------------------------------------------------------------------------------------- the owner's decisions
def test_confirm_reject_reopen_bulk_and_manual(db):
    db.t["line_messages"] = [msg(1, "2026-12-13T07:20", "อุ๊", "image"), msg(2, "2026-12-13T07:21", "อุ๊", "text", "ทำความสะอาดห้องน้ำค่ะ"),
                             msg(3, "2026-12-13T08:01", "อุ๊", "text", "เปลี่ยนน้ำล้างเท้าเปลี่ยนน้ำล้างกระสอบค่ะ"),
                             msg(4, "2026-12-13T09:00", "อุ๊", "text", "ล้างเท้า 5"), msg(5, "2026-12-13T09:05", "อุ๊", "text", "ล้างเสร็จแล้วค่ะ")]
    fc.scan(date(2026, 12, 13))
    q = fc.queue()
    by = {r["line_row_id"] * 10 + len(r["areas"]): r for r in q["records"]}
    assert q["counts"] == {"pending": 5, "no_photo": 3, "unmatched": 1, "ai": 0, "waiting_file": 0, "ticked": 1, "flagged": 0}
    assert [r["tick"] for r in q["records"] if r["tick"]] == [True] and by[20]["tick"]
    unknown = next(r for r in q["records"] if r["area_unknown"])
    unmatched = next(r for r in q["records"] if not r["task_key"])
    done = fc.bulk_confirm([r["id"] for r in q["records"]])
    assert done["confirmed"] == 3 and sorted(x["why"] for x in done["skipped"]) == ["ยังไม่ได้เลือกงาน", "ยังไม่ได้เลือกจุด"]
    with pytest.raises(fc.FohCleanError):
        fc.decide(unknown["id"], "confirm", {})
    assert fc.decide(unknown["id"], "confirm", {"areas": ["3-4"]})["status"] == "confirmed"
    with pytest.raises(fc.FohCleanError):
        fc.decide(unmatched["id"], "reject", {"reason": ""})
    assert fc.decide(unmatched["id"], "dismiss")["status"] == "dismissed"
    toilet = db.recs(match_key="toilet")[0]
    with pytest.raises(fc.FohCleanError):
        fc.decide(toilet["id"], "reject", {"reason": "รูปเก่า"})                               # decided: reopen first
    assert fc.decide(toilet["id"], "reopen")["status"] == "pending"
    out = fc.decide(toilet["id"], "reject", {"reason": "รูปเก่า", "fix": "ถ่ายใหม่ทุกวัน"})
    assert (out["status"], out["reason"], out["decided_by"]) == ("rejected", "รูปเก่า", "เจ้าของ")
    with pytest.raises(fc.FohCleanError):
        fc.manual_tick({"task": "cold_top", "day": "2026-12-05"})                             # a note is required
    m = fc.manual_tick({"task": "cold_top", "day": "2026-12-05", "note": "เขียนบนรูป ล้างทำความสะอาดตู้บน", "worker_id": EMP["อุ๊"]})
    assert (m["source"], m["status"], m["worker_name"]) == ("owner", "confirmed", "อุ๊")
    g = fc.month_view("2026-12")
    assert row(g, "cold_top")["cells"][4]["s"] == "M" and row(g, "toilet")["cells"][12]["s"] == "X"
    with pytest.raises(fc.FohCleanError):
        fc.decide(m["id"], "reopen")
    assert fc.decide(m["id"], "void")["status"] == "void"


def test_the_owner_attaches_a_photo_of_another_poster(db):
    db.t["line_messages"] = [msg(1, "2026-12-02T07:50", "khin", "image"), msg(2, "2026-12-02T08:00", "อุ๊", "text", "ตรวจหลังล้างกรองค่ะ"),
                             msg(3, "2026-12-02T08:01", "อุ๊", "image", group="Cother")]
    fc.scan(date(2026, 12, 2))
    r = db.recs(match_key="water_test")[0]
    assert r["no_photo"]
    pick = fc.day_photos_view("2026-12-02", "อุ๊")
    assert [p["line_row_id"] for p in pick["photos"]] == [1] and pick["photos"][0]["poster"] == "khin"
    out = fc.decide(r["id"], "attach", {"line_row_id": 1})
    assert not out["no_photo"] and out["photos"][0]["attached_by"] == "owner"
    assert out["done_at"].startswith("2026-12-02T07:50")
    with pytest.raises(fc.FohCleanError):
        fc.decide(r["id"], "attach", {"line_row_id": 3})                                   # another group's photo
    fc.decide(r["id"], "edit", {"worker_id": EMP["khin"]})
    assert fc.records_out(db.recs(id=r["id"]))[0]["worker_name"] == "khin"
    fc.scan(date(2026, 12, 2))
    assert [p["attached_by"] for p in db.t["foh_clean_photos"]] == ["owner"]


def test_tasks_and_settings(db, monkeypatch):
    t = fc.tasks_view()
    assert len(t["tasks"]) == 41 and t["statuses"]["now"] == "บันทึก"
    cur = next(x for x in t["tasks"] if x["key"] == "walls")
    assert (cur["status"], cur["since"], cur["freq"]) == ("later", "2026-12-01", "ภายใน 7 วัน")
    with pytest.raises(fc.FohCleanError):
        fc.set_status({"task": "walls", "status": "now", "from_day": "2026-12-10"})          # never back in time
    out = fc.set_status({"task": "walls", "status": "now", "from_day": "2026-12-20"})
    assert out["status"] == "later" and out["history"][-1]["status"] == "now" and out["history"][-1]["every"] == 7
    assert fc.settings_view()["count_from"] == "2026-12-02" and fc.settings_view()["group_id"] == GROUP
    assert fc.set_settings({"count_from": "2026-12-05"})["count_from"] == "2026-12-05"
    with pytest.raises(fc.FohCleanError):
        fc.set_settings({"count_from": "2026-11-30"})


# --------------------------------------------------------------------------------------------- the December reconciliation (design section 8)
@pytest.fixture
def december(db):
    db.t["line_messages"] = fixture_messages()
    out = fc.scan(date(2026, 12, 1))
    return db, out


def days_of(db, task, area=""):
    out = set()
    for r in db.t["foh_clean"]:
        if r["task_key"] == task and fc.counts_done(r) and (area in r["areas"] if fc.multi_point(task) else True):
            out.add(int(r["day"][8:10]))
    return sorted(out)


def test_december_backfill_matches_the_research(december):
    """Expected numbers were read by hand from texts.txt (the captions of 01-14/12/2026, post times in Bangkok, the 04:00 cut applied) and
    agree with design section 8: toilet 02-14/12 except 10/12 (power dip) = 12 days; foot baths every evening 01-13/12 (12/12 only the
    morning text) = 13; sack tub 05, 06, 10, 11, 12/12 = 5; filter บ่อ 1 and ถังน้ำดี every night 01-13/12 (the 00:02 / 00:03 washes of
    07/12 count for 06/12) = 13 each; water test 02-06/12 = 5; ม่าน and ฝาบ่อ 14/12 only; floors, yard, บ่อจุ่มซอง and the cold rooms 0;
    ล้างรถ 08/12; the rental bins posted 08/12 00:27 = working day 07/12. The owner's own "ตรวจน้ำไม่มีใครส่งมา..." (14/12) and the office
    clerk's instruction about the Robinson bins (06/12) are not records (line_people.counts false)."""
    db, out = december
    assert days_of(db, "toilet") == [2, 3, 4, 5, 6, 7, 8, 9, 11, 12, 13, 14]
    for a in ("ซอง", "1-2", "3-4"):
        assert days_of(db, "footbath", a) == list(range(1, 14))
    assert days_of(db, "sackbath") == [5, 6, 10, 11, 12]
    assert days_of(db, "filter", "บ่อ 1") == list(range(1, 14)) and days_of(db, "filter", "ถังน้ำดี") == list(range(1, 14))
    assert days_of(db, "water_test") == [2, 3, 4, 5, 6]
    assert days_of(db, "curtain", "5") == [14] and days_of(db, "tank_lid") == [14]
    for t in ("yard", "mroom_floor", "dip_tank", "cold_top", "cold_bottom", "cold_pack"):
        assert not [r for r in db.t["foh_clean"] if r["task_key"] == t]
    assert days_of(db, "truck") == [8] and days_of(db, "rental_bins") == [7]
    assert not db.recs(match_key="?") and not [r for r in db.t["foh_clean"] if r["poster"] in ("Ohm", "หนึ่ง สุกัญญา")]
    # the queue after the backfill (design: "about 70"): 80 records from 76 captions (the 4 combined foot + sack captions of 06, 10, 11
    # and 12/12 make 2 each), all waiting. แจ้งไม่มีรูป: the 10, 11, 12/12 morning foot / sack texts, the 02/12 and 03/12 water tests
    # (khin's photos, อุ๊'s caption), and 4 second captions for the same filter point (their photos went to the first one)
    assert out["new"] == len(db.t["foh_clean"]) == 80 and all(r["status"] == "pending" for r in db.t["foh_clean"])
    no_photo = sorted({r["line_row_id"] for r in db.t["foh_clean"] if r["no_photo"]})
    assert no_photo == [259, 540, 1343, 2308, 2453, 2578, 2716, 3002, 3008]
    assert fc.scan(date(2026, 12, 1))["new"] == 0 and len(db.t["foh_clean"]) == 80


def test_december_grid_looks_like_the_design_example(december):
    db, _ = december
    g = fc.month_view("2026-12", bkk("2026-12-14T15:00"))
    assert marks(row(g, "toilet"), 14) == ".oooooooo-oooo"
    assert marks(row(g, "footbath", "1-2"), 14) == "oooooooooooto "                    # 12/12: only the morning text, no photo
    assert marks(row(g, "sackbath"), 14) == ".---oo---ttt- "
    assert marks(row(g, "yard"), 14) == ".------------ "
    assert marks(row(g, "filter", "บ่อ 1"), 14) == "ooooooooooooo "
    assert marks(row(g, "water_test"), 14) == ".ttooo------- "                       # 02 and 03/12: khin's photos, อุ๊'s caption
    assert marks(row(g, "curtain", "3-4"), 14) == ".........!!!!o"
    assert marks(row(g, "dip_tank"), 14) == ".........!!!!!"
    assert g["pending"] == 80 and g["judged_through"] == "2026-12-13"
    assert {(o["task"], o["day"]) for o in g["others"]} == {("truck", "2026-12-08"), ("rental_bins", "2026-12-07")}


# --------------------------------------------------------------------------------------------- the printed sheet
def sheet(data: bytes):
    wb = load_workbook(io.BytesIO(data))
    return wb.active


def texts_of(ws):
    return [str(c.value) for r in ws.iter_rows() for c in r if c.value is not None]


def test_the_print_counts_only_confirmed_records(december):
    db, _ = december
    body, name = fp.print_month("2026-12", bkk("2026-12-15T09:00"))
    ws = sheet(body)
    assert name == "foh-cleaning-2569-12.xlsx"
    assert ws["A1"].value == "ฉบับร่าง — ยังมี 80 รายการรอตรวจ" and ws["A2"].value == "บันทึกการทำความสะอาดหน้าโรง ประจำเดือน ธันวาคม พ.ศ. 2569"
    assert ws.page_setup.orientation == "landscape" and ws.page_setup.fitToHeight == 0 and ws.page_setup.fitToWidth == 1
    assert ws["A3"].font.name == "Angsana New"
    head = next(r for r in range(1, 10) if ws.cell(row=r, column=1).value == "เครื่องจักร/อุปกรณ์")
    assert [ws.cell(row=head, column=c).value for c in range(3, 34)] == list(range(1, 32))
    toilet = next(r for r in range(head, head + 30) if ws.cell(row=r, column=1).value == "ห้องน้ำพนักงาน")
    days = [ws.cell(row=toilet, column=c).value or "" for c in range(3, 34)]
    assert days[:14] == [""] * 9 + ["X"] + [""] * 4                                         # waiting records count for nothing yet; 10/12 missed
    # confirm everything: / where done, X where missed, the banner goes
    fc.bulk_confirm([r["id"] for r in db.t["foh_clean"]])
    fc.decide(db.recs(match_key="toilet", day="2026-12-13")[0]["id"], "reopen")
    fc.decide(db.recs(match_key="toilet", day="2026-12-13")[0]["id"], "reject", {"reason": "รูปเก่า"})
    fc.set_miss({"task": "toilet", "day": "2026-12-10", "cause": "ไฟตก เครื่องดับ"})
    body, _ = fp.print_month("2026-12", bkk("2026-12-15T09:00"))
    ws = sheet(body)
    assert ws["A1"].value == "บันทึกการทำความสะอาดหน้าโรง ประจำเดือน ธันวาคม พ.ศ. 2569" and "ฉบับร่าง" not in " ".join(texts_of(ws))
    head = next(r for r in range(1, 10) if ws.cell(row=r, column=1).value == "เครื่องจักร/อุปกรณ์")
    rows = {ws.cell(row=r, column=1).value: r for r in range(head + 1, head + 40)}
    line = lambda label: "".join(ws.cell(row=rows[label], column=c).value or " " for c in range(3, 34))   # noqa: E731
    assert line("ห้องน้ำพนักงาน")[:15] == " ////////X//X/ "
    assert line("อ่างล้างเท้า 1-2")[:15] == "/////////////X "                                    # 14/12: judged, nothing posted
    assert line("ม่าน 3-4")[:15] == "         X   / "                                          # the first overdue day only
    assert line("บ่อจุ่มซอง")[:15] == "         X     "
    assert line("ล้างรถ")[7] == "/" and ws.cell(row=rows["ล้างรถ"], column=2).value == "-"     # other items: / only
    assert ws.cell(row=rows["ผู้ตรวจสอบ"], column=5).value is None
    workers = ws.cell(row=rows["ผู้ปฏิบัติงาน"], column=3).value
    assert workers == "1"                                                                    # 01/12: สำเนา only
    legend = next(t for t in texts_of(ws) if t.startswith("ผู้ปฏิบัติงาน : "))
    assert legend == "ผู้ปฏิบัติงาน : 1 = สำเนา   2 = นายปาปี้ ทดสอบ   3 = อุ๊"                # nickname, else full name; emoji stripped;
    # the clerk and the owner are absent (their posts are never records, and never a worker)
    assert len(ws.row_breaks.brk) == 1
    brk = ws.row_breaks.brk[0].id
    table = next(r for r in range(brk, ws.max_row + 1) if ws.cell(row=r, column=1).value == "วันที่")
    assert table > brk and ws.cell(row=table, column=2).value == "สาเหตุ" and ws.cell(row=table, column=17).value == "การแก้ไข ป้องกัน"
    lines = [(ws.cell(row=r, column=1).value, ws.cell(row=r, column=2).value, ws.cell(row=r, column=29).value)
             for r in range(table + 1, ws.max_row + 1) if ws.cell(row=r, column=1).value]
    assert ("10/12/2569", "ห้องน้ำพนักงาน ไม่มีบันทึก: ไฟตก เครื่องดับ", "เจ้าของ") in lines
    assert ("13/12/2569", "ห้องน้ำพนักงาน ไม่ผ่าน: รูปเก่า", "เจ้าของ") in lines
    assert ("02/12/2569-14/12/2569", "พื้นห้องเครื่อง (3 จุด) ไม่มีบันทึก", None) in lines
    assert ("10/12/2569", "ม่าน (4 จุด) เกิน 7 วัน (ยังไม่เคยมีบันทึก)", None) in lines
    assert any(t.startswith("ทวนสอบโดย") for t in texts_of(ws))


def test_weekly_x_carries_into_the_next_month_on_day_one():
    recs = [rec(1, "curtain", "2026-12-20", "confirmed", areas=["1-2"])]
    g = grid(recs, month="2027-01", now="2027-01-20T10:00", for_print=True)
    c = marks(row(g, "curtain", "1-2"), 20)
    assert c[:3] == "X  "                                                     # done 20/12, overdue from 28/12: X again on 01/01, then blank
    cur = [p for p in g["problems"] if p["task"] == "curtain"]
    assert [(p["days"], p["what"]) for p in cur if "1-2" in p["areas"]] == [("01/01/2570", "ม่าน 1-2 เกิน 7 วัน (ล่าสุด 20/12/2569)")]
    # only confirmed records reset the clock on paper
    pend = grid([rec(1, "curtain", "2026-12-05", areas=["1-2"])], for_print=True)
    assert marks(row(pend, "curtain", "1-2"), 15) == "    " + " " * 5 + "X     "
    conf = grid([rec(1, "curtain", "2026-12-05", "confirmed", areas=["1-2"])], for_print=True)
    assert marks(row(conf, "curtain", "1-2"), 15) == "    /       X  "


# --------------------------------------------------------------------------------------------- home
def home_data(records=(), misses=(), last=(), pending=None, count_from=date(2026, 12, 2)):
    return {"ready": True, "rules": rules_rows(), "count_from": count_from, "records": list(records), "misses": list(misses), "last": list(last),
            "pending": pending or {"count": 0, "no_photo": 0, "oldest_day": None}}


def titles(items):
    return [(i["level"], i["title"]) for i in items]


def test_home_warns_from_eight_with_streaks_and_weekly_thresholds():
    done_daily = [rec(100 + i, t, f"2026-12-{d:02d}") for i, (t, d) in enumerate((t, d) for t in ("toilet", "footbath", "sackbath", "filter", "water_test")
                                                                                   for d in range(2, 14))]
    yard_ok = [rec(300 + d, "yard", f"2026-12-{d:02d}") for d in range(2, 13)]
    weekly = [rec(400, "curtain", "2026-12-05", areas=["1-2", "3-4", "5", "ซอง"]), rec(401, "tank_lid", "2026-11-29", "confirmed"),
              rec(402, "cold_top", "2026-12-06", "rejected"), rec(403, "cold_bottom", "2026-12-01", "pending", source="photo_ai")]
    last = [{"task_key": "dip_tank", "area": "", "last_day": "2026-09-15"}, {"task_key": "cold_pack", "area": "", "last_day": "2026-12-01"}]
    misses = [{"task_key": "mroom_floor", "area": "ซอง", "day": "2026-12-13", "excused": True}]
    data = home_data(done_daily + yard_ok + weekly, misses, last, {"count": 6, "no_photo": 2, "oldest_day": "2026-12-09"})
    got = titles(h.todo_foh_clean(data, datetime(2026, 12, 14, 8, 30, tzinfo=h.mgr.THAI_TZ)))
    assert ("warn", "พื้นลานด้านหน้า ไม่มีบันทึก 13/12/2026") in got
    assert ("bad", "พื้นห้องเครื่อง 1-2 ไม่มีบันทึก 12 วันติด") in got and ("bad", "พื้นห้องเครื่อง 3-4-5 ไม่มีบันทึก 12 วันติด") in got
    assert not [t for t in got if "พื้นห้องเครื่อง ซอง" in t[1]]                         # excused: silent
    assert ("warn", "ม่าน 3-4 ไม่ได้ล้าง 9 วัน") in got                                   # done 05/12, 9 days on 14/12
    assert ("warn", "ฝาบ่อ ไม่ได้ล้าง 15 วัน") not in got and ("bad", "ฝาบ่อ ไม่ได้ล้าง 15 วัน") in got
    assert ("bad", "บ่อจุ่มซอง ไม่ได้ล้าง 90 วัน") in got                                  # the view: no date window
    assert ("bad", "ห้องเย็นตู้บน ยังไม่เคยมีบันทึก") in got                               # a rejected record never counts
    assert ("bad", "ห้องเย็นตู้ล่าง ยังไม่เคยมีบันทึก") in got                              # nor an AI-only one
    assert ("warn", "ห้องเย็นเก็บน้ำแข็งแพ็ค ไม่ได้ล้าง 13 วัน") in got
    assert ("info", "หน้าโรง รอตรวจ 6 รายการ (แจ้งไม่มีรูป 2)") in got and ("warn", "หน้าโรง มีรายการรอตรวจเกิน 3 วัน") in got
    assert not [t for t in got if t[1].startswith(("ห้องน้ำ", "อ่างล้างเท้า", "ล้างกรอง", "ตรวจน้ำ"))]
    assert all(i["link"] == "#foh-clean" for i in h.todo_foh_clean(data, datetime(2026, 12, 14, 8, 30)))
    early = titles(h.todo_foh_clean(data, datetime(2026, 12, 14, 7, 59)))
    assert ("warn", "พื้นลานด้านหน้า ไม่มีบันทึก 13/12/2026") not in early                 # 13/12 is judged at 08:00 only


def test_home_says_nothing_before_count_from_or_before_the_schema():
    data = home_data(count_from=date(2026, 12, 14))
    assert h.todo_foh_clean(data, datetime(2026, 12, 14, 9, 0)) == []
    assert h.todo_foh_clean({"ready": False}, datetime(2026, 12, 14, 9, 0)) == []
    two = titles(h.todo_foh_clean(home_data(count_from=date(2026, 12, 12)), datetime(2026, 12, 14, 9, 0)))
    assert ("warn", "ห้องน้ำพนักงาน ไม่มีบันทึก 13/12/2026") in two and not [t for t in two if "วันติด" in t[1]]
    assert not [t for t in two if "ม่าน" in t[1]]                                           # weekly: overdue only 8 days after เริ่มนับ


def test_home_wires_the_cleaning_source():
    assert "foh_clean" in h.HOME_SOURCES
    out = h.build_home({name: h._FAILED for name in h.HOME_SOURCES}, date(2026, 12, 14), datetime(2026, 12, 14, 9, 0))
    assert "todo.foh_clean" in out["failed"]


# --------------------------------------------------------------------------------------------- endpoints and photos
@pytest.fixture
def client(db, monkeypatch):
    from app import main
    object.__setattr__(main.settings, "app_token", "secret")
    monkeypatch.setattr(main.supabase, "configured", lambda: True)
    everything = list(users.MENUS)
    monkeypatch.setattr(users, "session_user", lambda t: {"id": 1, "name": "บัญชี", "username": "acc1", "role": "staff", "menus": everything}
                        if t == "u_all" else None)
    return TestClient(main.app)


ENDPOINTS = [("get", "/api/foh-clean/month?m=2026-12", None), ("get", "/api/foh-clean/queue", None),
             ("get", "/api/foh-clean/cell?task=toilet&day=2026-12-10", None), ("get", "/api/foh-clean/day-photos?day=2026-12-02", None),
             ("post", "/api/foh-clean/records/bulk", {"ids": []}), ("post", "/api/foh-clean/records/1", {"action": "note", "note": "x"}),
             ("post", "/api/foh-clean/manual", {"task": "cold_top", "day": "2026-12-05", "note": "x"}),
             ("put", "/api/foh-clean/miss", {"task": "toilet", "day": "2026-12-10", "cause": "x"}), ("get", "/api/foh-clean/tasks", None),
             ("put", "/api/foh-clean/tasks", {"task": "walls", "status": "now", "from_day": "2026-12-20"}), ("get", "/api/foh-clean/settings", None),
             ("put", "/api/foh-clean/settings", {"count_from": "2026-12-02"}), ("get", "/api/foh-clean/photo/1?thumb=1", None),
             ("get", "/api/foh-clean/print.xlsx?m=2026-12", None), ("post", "/api/foh-clean/rescan?since=2026-12-01", None)]


def test_every_endpoint_is_the_owners_alone(client, db, monkeypatch):
    monkeypatch.setattr(fc, "rescan", lambda since=None: {"started": True, "since": since})
    db.t["line_messages"] = [msg(1, "2026-12-13T07:20", "อุ๊", "image"), msg(2, "2026-12-13T07:21", "อุ๊", "text", "ทำความสะอาดห้องน้ำค่ะ")]
    db.files[("customer-files", db.t["line_messages"][0]["media_path"])] = _jpeg()
    fc.scan(date(2026, 12, 13))
    for method, path, body in ENDPOINTS:
        kw = {"json": body} if body is not None else {}
        assert getattr(client, method)(path, headers={"X-App-Token": "u_all"}, **kw).status_code == 403, path
        assert getattr(client, method)(path, **kw).status_code == 403, path
        r = getattr(client, method)(path, headers={"X-App-Token": "secret"}, **kw)
        assert r.status_code == 200, (path, r.text)
    assert client.post("/api/foh-clean/rescan?since=2026-12-01&token=secret").json() == {"started": True, "since": "2026-12-01"}
    r = client.get("/api/foh-clean/print.xlsx?m=2026-12&token=secret")
    assert r.headers["content-disposition"] == 'attachment; filename="foh-cleaning-2569-12.xlsx"'
    assert client.post("/api/foh-clean/records/1?token=secret", json={"action": "reject"}).status_code == 400
    assert client.post("/api/foh-clean/records/999?token=secret", json={"action": "note"}).status_code == 404


def _jpeg(w=800, h=600) -> bytes:
    from PIL import Image
    buf = io.BytesIO()
    Image.new("RGB", (w, h), (10, 120, 200)).save(buf, "JPEG")
    return buf.getvalue()


def test_the_photo_endpoint_serves_only_attached_group_photos(client, db):
    db.t["line_messages"] = [msg(1, "2026-12-13T07:20", "อุ๊", "image"), msg(2, "2026-12-13T07:21", "อุ๊", "text", "ทำความสะอาดห้องน้ำค่ะ"),
                             msg(3, "2026-12-13T07:22", "อุ๊", "image", group="Cother"), msg(4, "2026-12-13T07:23", "อุ๊", "image", source="user"),
                             msg(5, "2026-12-11T10:00", "อุ๊", "image"), msg(6, "2026-12-13T07:10", "อุ๊", "video"),
                             msg(7, "2026-12-13T07:15", "อุ๊", "image", arrived=False)]
    for m in db.t["line_messages"]:
        if m.get("media_path"):
            db.files[("customer-files", m["media_path"])] = _jpeg()
    fc.scan(date(2026, 12, 13))
    assert sorted(p["line_row_id"] for p in db.t["foh_clean_photos"]) == [1, 6, 7]
    get = lambda i, q="": client.get(f"/api/foh-clean/photo/{i}?token=secret{q}")             # noqa: E731
    full = get(1)
    assert full.status_code == 200 and full.headers["content-type"] == "image/jpeg" and full.headers["cache-control"] == "private, max-age=3600"
    assert full.headers["x-content-type-options"] == "nosniff"
    small = get(1, "&thumb=1")
    from PIL import Image
    assert max(Image.open(io.BytesIO(small.content)).size) == fc.THUMB_PX
    stored = [p["thumb_path"] for p in db.t["foh_clean_photos"] if p["line_row_id"] == 1]
    assert stored == ["foh-clean/thumbs/900001.jpg"] and ("customer-files", "foh-clean/thumbs/900001.jpg") in db.files
    assert get(1, "&thumb=1").content == small.content
    assert get(6, "&thumb=1").content == fc.video_placeholder() and get(6).headers["content-type"] == "video/mp4"
    assert get(7).status_code == 404 and get(7).json()["detail"] == "ไฟล์ยังไม่มา"
    for i in (3, 4, 5, 2, 99):                                                                  # other group, 1:1, not attached, a text, none
        assert get(i).status_code == 404 and get(i).json()["detail"] == "ไม่พบรูปนี้", i



def test_a_file_removed_by_the_7_day_clean_up_says_so(client, db):
    # app/line_media.py (owner 18 Dec 2026): the row stays, the file goes; the page says ลบแล้ว, not ยังไม่มา; a stored thumbnail still shows
    db.t["line_messages"] = [msg(1, "2026-12-13T07:20", "อุ๊", "image"), msg(6, "2026-12-13T07:10", "อุ๊", "video"),
                             msg(2, "2026-12-13T07:21", "อุ๊", "text", "ทำความสะอาดห้องน้ำค่ะ")]
    for m in db.t["line_messages"]:
        if m.get("media_path"):
            db.files[("customer-files", m["media_path"])] = _jpeg()
    fc.scan(date(2026, 12, 13))
    get = lambda i, q="": client.get(f"/api/foh-clean/photo/{i}?token=secret{q}")             # noqa: E731
    assert get(1, "&thumb=1").status_code == 200                                                # the thumbnail is stored now
    for m in db.t["line_messages"]:
        if m["id"] in (1, 6):
            m["media_cleanup"] = "gone"
    assert get(1).status_code == 404 and get(1).json()["detail"] == fc.GONE_FILE
    assert get(1, "&thumb=1").status_code == 200
    assert get(6).status_code == 404 and get(6).json()["detail"] == fc.GONE_FILE
    shown = fc.records_out(db.recs(match_key="toilet"))[0]
    assert sorted(p["gone"] for p in shown["photos"]) == [True, True]


def test_a_video_is_served_by_byte_ranges(client, db, monkeypatch):
    # review 14 Dec 2026 (S2): Safari plays a <video> only from a server that answers Range (206 + Content-Range)
    monkeypatch.setattr(fc, "_video_cache", {})
    db.t["line_messages"] = [msg(6, "2026-12-13T07:10", "อุ๊", "video"), msg(2, "2026-12-13T07:21", "อุ๊", "text", "ทำความสะอาดห้องน้ำค่ะ")]
    body = bytes(range(256)) * 40
    db.files[("customer-files", db.t["line_messages"][0]["media_path"])] = body
    fc.scan(date(2026, 12, 13))
    downloads = []
    real = db.storage_download
    monkeypatch.setattr(db, "storage_download", lambda path, bucket=None: downloads.append(path) or real(path, bucket))
    url = "/api/foh-clean/photo/6?token=secret"
    full = client.get(url)
    assert full.status_code == 200 and full.content == body and full.headers["accept-ranges"] == "bytes"
    first = client.get(url, headers={"Range": "bytes=0-1"})
    assert first.status_code == 206 and first.content == body[:2] and first.headers["content-range"] == f"bytes 0-1/{len(body)}"
    assert first.headers["content-type"] == "video/mp4"
    rest = client.get(url, headers={"Range": "bytes=100-"})
    assert rest.status_code == 206 and rest.content == body[100:] and rest.headers["content-range"] == f"bytes 100-{len(body) - 1}/{len(body)}"
    tail = client.get(url, headers={"Range": "bytes=-10"})
    assert tail.status_code == 206 and tail.content == body[-10:]
    assert client.get(url, headers={"Range": f"bytes={len(body)}-"}).status_code == 416
    assert client.get(url, headers={"Range": "bytes=0-1,5-6"}).status_code == 200                    # several ranges: the whole file
    assert len(downloads) == 1                                                                          # one download from Storage
    assert client.get(url, headers={"Range": "bytes=0-1", "X-App-Token": "u_all"}).status_code == 403  # still the owner's alone

def test_the_modules_never_talk_to_line_and_have_no_emoji():
    for name in ("foh_clean.py", "foh_clean_print.py"):
        text = (ROOT / "app" / name).read_text(encoding="utf-8")
        assert "api.line.me" not in text and "api-data.line.me" not in text and "/message/push" not in text and "/message/reply" not in text
        assert "import line_log" not in text and not re.search(r"[\U0001F300-\U0001FAFF☀-➿]", text), name


def test_the_scheduler_runs_the_cleaning_scan_after_the_line_media(monkeypatch):
    from app import cartrack, gps_routes, mgr_jobs
    order = []
    monkeypatch.setattr(mgr_jobs, "close_loans", lambda: order.append("loans"))
    monkeypatch.setattr(mgr_jobs, "retry_line_media", lambda: order.append("media"))
    monkeypatch.setattr(fc, "job", lambda: order.append("foh") or 1 / 0)                      # a failure never stops the loop
    monkeypatch.setattr(mgr_jobs, "book_route_sales", lambda: order.append("sales"))
    monkeypatch.setattr(mgr_jobs, "book_app_payroll", lambda: None)
    monkeypatch.setattr(cartrack, "nightly", lambda: None)
    monkeypatch.setattr(gps_routes, "job", lambda: None)
    monkeypatch.setattr(mgr_jobs.mgr, "has_v12", lambda: False)
    mgr_jobs.tick()
    assert order == ["loans", "media", "foh", "sales"]


# the staff caption list (owner 15 Dec 2026): every line of the list reads as its item and point; checking items count with ตรวจ / เช็ค /
# วัด; measuring a bath's chlorine is not changing its water
CAPTION_LIST = [
    ("ล้างห้องน้ำพนักงาน", [("toilet", [])]),
    ("เปลี่ยนน้ำอ่างล้างเท้า ซอง", [("footbath", ["ซอง"])]),
    ("เปลี่ยนน้ำอ่างล้างเท้า เครื่อง 1-2", [("footbath", ["1-2"])]),
    ("เปลี่ยนน้ำอ่างล้างเท้า เครื่อง 3-4", [("footbath", ["3-4"])]),
    ("เปลี่ยนน้ำอ่างล้างกระสอบ", [("sackbath", [])]),
    ("ล้างพื้นลานด้านหน้า", [("yard", [])]),
    ("ล้างพื้นห้องเครื่อง 1-2", [("mroom_floor", ["1-2"])]),
    ("ล้างพื้นห้องเครื่อง 3-4-5", [("mroom_floor", ["3-4-5"])]),
    ("ล้างพื้นห้องเครื่อง ซอง", [("mroom_floor", ["ซอง"])]),
    ("ล้างกรองบ่อ 1", [("filter", ["บ่อ 1"])]),
    ("ล้างกรองถังน้ำดี", [("filter", ["ถังน้ำดี"])]),
    ("ตรวจน้ำ pH TDS", [("water_test", [])]),
    ("ล้างม่าน เครื่อง 1-2", [("curtain", ["1-2"])]),
    ("ล้างม่าน เครื่อง 3-4", [("curtain", ["3-4"])]),
    ("ล้างม่าน เครื่อง 5", [("curtain", ["5"])]),
    ("ล้างม่าน ซอง", [("curtain", ["ซอง"])]),
    ("ล้างบ่อจุ่มซอง", [("dip_tank", [])]),
    ("ล้างฝาบ่อ", [("tank_lid", [])]),
    ("ล้างห้องเย็นตู้บน", [("cold_top", [])]),
    ("ล้างห้องเย็นตู้ล่าง", [("cold_bottom", [])]),
    ("ล้างห้องเย็นแพ็ค", [("cold_pack", [])]),
    ("ล้างพื้นไลน์ผลิต", [("line_floor", [])]),
    ("ล้างพื้นบ่อตกตะกอน", [("settling_floor", [])]),
    ("ล้างผนัง", [("walls", [])]),
    ("เช็ดหลอดไฟ", [("lights", [])]),
    ("ล้างเพดาน", [("ceiling", [])]),
    ("ล้างเครน", [("crane", [])]),
    ("ล้างราววางกระสอบ", [("sack_rack", [])]),
    ("ทำความสะอาดหลอดไฟดักแมลง", [("bug_lamp", [])]),
    ("ตรวจถังดับเพลิง", [("extinguisher", [])]),
    ("เช็คถังดับเพลิง", [("extinguisher", [])]),
    ("วัดคลอรีนอ่างล้างเท้า 100 ppm", [("chlorine_ppm", [])]),
    ("วัดคลอรีนอ่างล้างกระสอบ 800 ppm", [("chlorine_ppm", [])]),
    ("เปลี่ยนน้ำอ่างล้างเท้า 100 ppm", [("footbath", ["ซอง", "1-2", "3-4"]), ("chlorine_ppm", [])]),
    ("ช่างตรวจตู้บน", []),
]


@pytest.mark.parametrize("text,want", CAPTION_LIST)
def test_the_staff_caption_list_reads_right(text, want):
    assert [(k, a) for k, a, *_ in fc.match(text)] == want
