"""A service visit on a machine is ONE event (owner, 29 Dec 2026: "prefer an event over line item as 1 event like this i cant change
the hour. Make it more like car maintenance"). The jobs ticked in one "บันทึกว่าทำแล้ว" stay a row each -- the plan counts from them --
but the planned jobs of one machine on one day read, and are edited, as one visit: one date, one hour-meter figure, who, cost, notes."""
import itertools
import sys
from datetime import date
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import machine_plan as mp
from app import machinery as mc
from app import supabase

TODAY = date(2026, 12, 29)
M1 = "11111111-1111-4111-8111-111111111111"
M2 = "22222222-2222-4222-8222-222222222222"


class FakeDb:
    """The few PostgREST filters these calls use: eq., in.(...), not.is.null."""
    def __init__(self):
        self.t = {"machines": [{"id": M1, "name": "เครื่องบ่อซอง Sabroe 30 ตัน", "kind": "บ่อซอง", "branch": "สระบุรี", "active": True, "never_overhauled": True},
                               {"id": M2, "name": "เครื่อง 5", "kind": "เครื่อง", "branch": "สระบุรี", "active": True}],
                  "machine_events": [], "machine_readings": [], "machine_programs": []}
        self.n = itertools.count(1)

    def _hit(self, row, params):
        for k, v in params.items():
            if k in ("select", "order", "limit", "offset"):
                continue
            got = row.get(k)
            if v == "not.is.null":
                ok = got is not None
            elif v.startswith("eq."):
                ok = str(got) == v[3:]
            elif v.startswith("in.("):
                ok = str(got) in v[4:-1].split(",")
            else:
                raise AssertionError(f"filter not faked: {k}={v}")
            if not ok:
                return False
        return True

    def select(self, table, params=None):
        return [dict(r) for r in self.t[table] if self._hit(r, params or {})]

    def select_all(self, table, params, page=1000):
        return self.select(table, params)

    def insert(self, table, rows, **kw):
        out = []
        for r in rows:
            n = next(self.n)
            row = {"id": f"e{n:03d}", "created_at": f"2026-12-29T08:00:{n:02d}", "purchase_bill_id": None, "hours_at": None, **r}
            self.t[table].append(row)
            out.append(dict(row))
        return out

    def update(self, table, match, values):
        hit = [r for r in self.t[table] if self._hit(r, match)]
        for r in hit:
            r.update(values)
        return [dict(r) for r in hit]

    def delete(self, table, match):
        self.t[table] = [r for r in self.t[table] if not self._hit(r, match)]


@pytest.fixture
def db(monkeypatch):
    fake = FakeDb()
    for name in ("select", "select_all", "insert", "update", "delete"):
        monkeypatch.setattr(supabase, name, getattr(fake, name))
    monkeypatch.setattr(mc, "has_v9", lambda: True)
    monkeypatch.setattr(mc, "has_v33", lambda: True)
    monkeypatch.setattr(mp, "has_v34", lambda: True)
    return fake


def done(machine=M1, day="2026-12-28", keys=("oil", "grease", "cooling"), **kw):
    return mp.jobs_done(machine, {"done_date": day, "job_keys": list(keys), **kw}, TODAY)


def events(db, machine=M1):
    return sorted((e for e in db.t["machine_events"] if e["machine_id"] == machine), key=lambda e: e["id"])


# ---------------------------------------------------------------------------------------------- reading rows as visits
def test_the_jobs_of_one_machine_and_day_read_as_one_visit():
    rows = [{"id": "a", "machine_id": M1, "event_date": "2026-12-28", "job_key": "oil", "summary": "ถ่ายน้ำมันคอมเพรสเซอร์", "kind": "หล่อลื่น / จาระบี", "hours_at": 0, "created_at": "1",
             "cost": 1500, "notes": "น้ำมัน 2 ถัง · ค่าใช้จ่ายรวมทุกงานที่ทำวันนี้ (2 งาน)", "performed_by": "ช่างเอ๋"},
            {"id": "b", "machine_id": M1, "event_date": "2026-12-28", "job_key": "grease", "summary": "จาระบีมอเตอร์คอมเพรสเซอร์", "kind": "หล่อลื่น / จาระบี", "hours_at": 0, "created_at": "2",
             "performed_by": "ช่างเอ๋"},
            {"id": "c", "machine_id": M1, "event_date": "2026-12-28", "job_key": None, "summary": "เปลี่ยนสายพานพัดลม", "kind": "ซ่อม", "created_at": "3"},              # not a planned job
            {"id": "d", "machine_id": M1, "event_date": "2026-12-28", "job_key": "oil", "summary": "ซ่อมจากบิล", "kind": "ซ่อม", "purchase_bill_id": "bill", "created_at": "4"},   # a repair bill's own entry
            {"id": "e", "machine_id": M2, "event_date": "2026-12-28", "job_key": "oil", "summary": "ถ่ายน้ำมันคอมเพรสเซอร์", "kind": "หล่อลื่น / จาระบี", "created_at": "5"},        # another machine
            {"id": "f", "machine_id": M1, "event_date": "2026-04-24", "job_key": "headwash", "summary": "ล้างฝาสูบ", "kind": "ทำความสะอาด", "created_at": "0"}]                 # another day
    shown = mc.group_visits(rows)
    assert [r.get("ids") or r["id"] for r in shown] == [["a", "b"], "c", "d", ["e"], ["f"]]                      # nothing is lost, the visit stands where its first row did
    v = shown[0]
    assert v["visit"] and v["job_keys"] == ["oil", "grease"] and v["summary"] == "ถ่ายน้ำมันคอมเพรสเซอร์ · จาระบีมอเตอร์คอมเพรสเซอร์"
    assert v["hours_at"] == 0 and not v["hours_mixed"] and v["cost"] == 1500 and v["performed_by"] == "ช่างเอ๋"
    assert v["notes"] == "น้ำมัน 2 ถัง"                                                                     # the old "cost covers N jobs" line is not said again
    mixed = mc.visit_of([{**rows[0], "hours_at": 100}, {**rows[1], "hours_at": None}])
    assert mixed["hours_mixed"] and mixed["hours_at"] == 100


def test_the_history_lists_a_visit_once_and_whole_when_one_of_its_jobs_fits(db):
    done(keys=("oil", "grease", "cooling"), hours_at=0)
    done(machine=M2, keys=("oil",))
    res = mc.list_events()
    assert res["total"] == 2 and [len(r["jobs"]) for r in res["rows"]] == [3, 1] and res["rows"][0]["machine_name"] == "เครื่องบ่อซอง Sabroe 30 ตัน"
    only = mc.list_events(kind="ทำความสะอาด")                                                              # ล้างคูลลิ่งทาวเวอร์ is the one job of that kind
    assert only["total"] == 1 and only["rows"][0]["job_keys"] == ["oil", "grease", "cooling"]


# ---------------------------------------------------------------------------------------------- saving and editing a visit
def test_ticking_jobs_makes_one_visit_with_the_cost_and_notes_written_once(db):
    done(keys=("overhaul", "oil", "grease"), hours_at=0, cost=4200, notes="เปลี่ยนแหวน", performed_by="ช่างเอ๋")
    rows = events(db)
    assert [r["job_key"] for r in rows] == ["overhaul", "oil", "grease"] and {r["hours_at"] for r in rows} == {0} and {r["performed_by"] for r in rows} == {"ช่างเอ๋"}
    assert [r["cost"] for r in rows] == [4200, None, None] and [r["notes"] for r in rows] == ["เปลี่ยนแหวน", None, None]
    assert db.t["machines"][0]["never_overhauled"] is False                                                 # an overhaul is on record now
    v = mp.get_visit(M1, "2026-12-28")
    assert v["job_keys"] == ["overhaul", "oil", "grease"] and v["cost"] == 4200 and v["hours_at"] == 0


def test_the_hour_meter_of_a_visit_is_changed_once_for_every_job(db):
    """What the owner could not do: six lines each carried the figure, and none of them offered it."""
    done(keys=("overhaul", "cooling", "belts", "oil", "grease", "headwash"), hours_at=0)
    ids = [r["id"] for r in events(db)]
    mp.save_visit(M1, "2026-12-28", {"done_date": "2026-12-28", "job_keys": ["overhaul", "cooling", "belts", "oil", "grease", "headwash"], "hours_at": "35120", "performed_by": "ช่างเอ๋"}, TODAY)
    rows = events(db)
    assert [r["id"] for r in rows] == ids and {r["hours_at"] for r in rows} == {35120} and {r["performed_by"] for r in rows} == {"ช่างเอ๋"}
    # the figure can be taken off again, and the date moved: every job moves with it
    mp.save_visit(M1, "2026-12-28", {"done_date": "2026-12-27", "job_keys": ["overhaul", "cooling", "belts", "oil", "grease", "headwash"], "hours_at": ""}, TODAY)
    assert {r["hours_at"] for r in events(db)} == {None} and {r["event_date"] for r in events(db)} == {"2026-12-27"}
    with pytest.raises(mc.NotFound):
        mp.get_visit(M1, "2026-12-28")


def test_a_job_can_be_added_to_a_visit_or_taken_out_and_nothing_else_is_touched(db):
    done(keys=("oil", "grease"), hours_at=120, cost=900, notes="น้ำมัน 2 ถัง")
    done(machine=M2, keys=("oil",))
    db.insert("machine_events", [{"machine_id": M1, "event_date": "2026-12-28", "job_key": None, "summary": "เปลี่ยนสายพานพัดลม", "kind": "ซ่อม"}])
    res = mp.save_visit(M1, "2026-12-28", {"done_date": "2026-12-28", "job_keys": ["oil", "cooling"], "hours_at": 120, "cost": 900, "notes": "น้ำมัน 2 ถัง"}, TODAY)
    assert res["removed"] == 1
    mine = [(r["job_key"], r["hours_at"], r.get("cost"), r.get("notes")) for r in events(db)]
    assert mine == [("oil", 120, 900, "น้ำมัน 2 ถัง"), (None, None, None, None), ("cooling", 120, None, None)]      # the free report of that day is not part of the visit
    assert [r["job_key"] for r in events(db, M2)] == ["oil"]
    # a visit keeps at least one job, and only jobs that exist
    for bad in ([], ["nope"]):
        with pytest.raises(mc.InvalidMachinery):
            mp.save_visit(M1, "2026-12-28", {"done_date": "2026-12-28", "job_keys": bad}, TODAY)
    assert len(events(db)) == 3


def test_more_jobs_ticked_for_a_day_that_has_a_visit_join_it(db):
    done(keys=("oil", "grease"), hours_at=120, cost=900, performed_by="ช่างเอ๋")
    done(keys=("grease", "cooling"), cost=100, notes="ล้างเพิ่ม")                       # grease is already there: not written twice
    rows = events(db)
    assert [r["job_key"] for r in rows] == ["oil", "grease", "cooling"]
    assert {r["hours_at"] for r in rows} == {120} and {r["performed_by"] for r in rows} == {"ช่างเอ๋"}
    assert [r["cost"] for r in rows] == [1000, None, None] and rows[0]["notes"] == "ล้างเพิ่ม"


def test_a_visit_cannot_be_moved_onto_another_visit_of_the_machine(db):
    done(day="2026-12-28", keys=("oil",))
    done(day="2026-12-20", keys=("cooling",))
    with pytest.raises(mc.InvalidMachinery, match="20/12/2026"):
        mp.save_visit(M1, "2026-12-28", {"done_date": "2026-12-20", "job_keys": ["oil"]}, TODAY)
    assert [r["event_date"] for r in events(db)] == ["2026-12-28", "2026-12-20"]


def test_the_meter_never_runs_backwards_between_visits_and_readings(db):
    done(day="2026-12-01", keys=("oil",), hours_at=1000)
    db.t["machine_readings"].append({"id": "r1", "machine_id": M1, "read_on": "2026-12-20", "hours": 1400})
    with pytest.raises(mc.InvalidMachinery, match="ไม่น้อยกว่าครั้งก่อน"):
        done(day="2026-12-28", keys=("cooling",), hours_at=1300)                   # below the reading of the 20th
    with pytest.raises(mc.InvalidMachinery, match="มากกว่าครั้งหลัง"):
        mp.save_visit(M1, "2026-12-01", {"done_date": "2026-12-01", "job_keys": ["oil"], "hours_at": 1500}, TODAY)
    mp.save_visit(M1, "2026-12-01", {"done_date": "2026-12-01", "job_keys": ["oil"], "hours_at": 1100}, TODAY)      # its own old figure is not in the way
    with pytest.raises(mc.InvalidMachinery, match="ไม่น้อยกว่าครั้งก่อน"):
        mp.add_reading(M1, {"read_on": "2026-12-10", "hours": 1050}, TODAY)        # a reading is held to the visits' figures too
    assert [r["hours_at"] for r in events(db)] == [1100]
