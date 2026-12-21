import sys
from datetime import date
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import truck_parts as tp

TODAY = date(2026, 12, 21)
V = {
    "v57": {"id": "v57", "vehicle_number": "57", "plate_number": "3ฒฆ-8580", "make": "TOYOTA", "model": "Hilux Revo 2.4", "active": True},
    "v11": {"id": "v11", "vehicle_number": "11", "plate_number": "1ฒบ 6251", "make": "ISUZU", "model": "D-Max 2.5", "active": True},
    "v1": {"id": "v1", "vehicle_number": "1", "plate_number": "1ฒถ 8966", "make": "ISUZU", "model": "D-Max 2.5", "active": True},
    "v51": {"id": "v51", "vehicle_number": "51", "plate_number": "2ฒฉ 3729", "make": "ISUZU", "model": "NLR", "active": True},
    "v34": {"id": "v34", "vehicle_number": "34", "plate_number": "84-4764", "make": "HINO", "model": "Dutro 300", "active": True},
}


def job(eid, vid, day, *lines, who="ซ่อมในโรงงาน", source="manual", notes=""):
    return {"id": eid, "vehicle_id": vid, "event_date": day, "performed_by": who, "vendor": None, "notes": notes, "source": source,
            "bill_line_items": [{"line_number": i + 1, "description": d, "quantity": None} for i, d in enumerate(lines)]}


def line(lid, bill, day, desc, qty=1, unit_cost=100.0, no=1, code=""):
    return {"id": lid, "bill_id": bill, "bill_date": day, "line_number": no, "description": desc, "quantity": qty, "unit": "อัน",
            "unit_cost": unit_cost, "line_total": None, "product_code": code, "discount_pct": None}


# the owner's first three ปัญจบวร bills (17-18 Dec 2026) and ช่างเอ๋'s December jobs
JOBS = [
    job("e57", "v57", "2026-12-18", "ถ่ายน้ำมันเครื่อง", "เปลี่ยนกรองน้ำมันเครื่อง", "เช็คช่วงล่าง"),
    job("e51", "v51", "2026-12-17", "ตั้งเบรก 4 ล้อ", "ตั้งเบรกมือ", "คลัทช์ยัน ตั้งใหม่"),
    job("e57b", "v57", "2026-12-14", "เปลี่ยนผ้าเบรกหน้า"),
    job("e11", "v11", "2026-12-14", "เปลี่ยนกระจกมองข้างขวา"),
    job("e1", "v1", "2026-12-11", "ถ่ายน้ำมันเครื่อง", "เปลี่ยนกรองน้ำมันเครื่อง", "เปลี่ยนลูกปืนล้อหน้า"),
    job("e34", "v34", "2026-11-25", "แผ่นคลัช", "ลูกปืนกดคลัช", who="อู่ช่างเก่ง เจริญยนต์"),
]
LINES = [
    line("mirror_r", "b2", "2026-12-18", "เนื้อกระจก IS D-MAX ปี12 RH ธรรมดา", 2, 299.60, 1),
    line("mirror_l", "b2", "2026-12-18", "เนื้อกระจก IS D-MAX ปี12 LH ธรรมดา", 1, 299.60, 2),
    line("oil", "b2", "2026-12-18", "นมค. VAL เพาเวอร์ คอม 10W30 3/6+1L", 1, 3450.0, 3),
    line("belt", "b2", "2026-12-18", "สายพานแอร์ IS D-MAX ALL NEW", 2, 226.84, 4),
    line("npr_mirror", "b2", "2026-12-18", "กระจกมองข้าง IS NPR NEW SAI", 2, 203.30, 5),
    line("pump", "b3", "2026-12-18", "ปั๊มคลัทช์ล่าง IS NPR120 1นิ้ว", 1, 406.60, 1),
    line("washer", "b3", "2026-12-18", "แหวนทองแดง KV 12มิล", 1, 10.70, 2),
    line("filter", "b1", "2026-12-17", "กรองเครื่อง TO VIGO REVO", 2, 206.72, 1),
    line("diesel", "b1", "2026-12-17", "กรองโซล่า TO REVO", 2, 588.72, 2),
]


def by_id(parts):
    return {p["id"]: p for p in parts}


def test_reading_a_part_and_a_job_line():
    assert tp.part_type("กรองเครื่อง TO VIGO REVO") == "oil_filter" and "oil_filter" in tp.job_types("เปลี่ยนกรองน้ำมันเครื่อง")
    assert tp.part_type("ปั๊มคลัทช์ล่าง IS NPR120 1นิ้ว") == "clutch_slave" and tp.part_type("ปั๊มคลัตช์ล่าง") == "clutch_slave"
    assert tp.part_type("ลูกปืนกดคลัช") == "clutch_bearing" and tp.part_type("ลูกปืนล้อหน้า D-MAX") == "wheel_bearing"
    assert tp.part_type("แหวนทองแดง KV 12มิล") is None and tp.job_types("เช็คช่วงล่าง") == set()
    assert tp.side_of("เนื้อกระจก IS D-MAX ปี12 RH ธรรมดา") == "R" and tp.side_of("เปลี่ยนกระจกมองข้างซ้าย") == "L" and tp.side_of("กรองโซล่า TO REVO") is None
    assert tp.model_text("กรองเครื่อง TO VIGO REVO") == "Vigo / Revo" and tp.model_text("สายอ่อนคลัทช์ IS NQR NKR") == "NQR / NKR"
    assert tp.model_text("แหวนทองแดง KV 12มิล") == "ทุกรุ่น"
    assert tp.fits(tp.part_models("ปั๊มคลัทช์ล่าง IS NPR120"), V["v51"]) and not tp.fits(tp.part_models("กรองโซล่า TO REVO"), V["v11"])
    assert tp.fits([], V["v34"]) and tp.fits(tp.part_models("ผ้าเบรก HINO DUTRO"), V["v34"]) and not tp.fits(tp.part_models("ผ้าเบรก HINO MEGA"), V["v34"])
    assert tp.shared_kind("น้ำมันเครื่อง Valvoline 10W30") == 0 and tp.shared_kind("นมค. VAL เพาเวอร์ คอม 10W30 3/6+1L") == 0 and tp.shared_kind("กรองน้ำมันเครื่อง") is None and tp.shared_kind("จาระบี") is not None
    assert tp.pieces_of({"quantity": 2}) == 2 and tp.pieces_of({"quantity": 1.5}) == 1 and tp.pieces_of({"quantity": 200}) == 1 and tp.pieces_of({}) == 1


def test_only_work_done_in_the_factory_is_a_job_for_a_part():
    assert tp.in_house(JOBS[0]) and tp.in_house(job("x", "v1", "2026-12-01", "a", who="ช่างเอ๋")) and tp.in_house(job("x", "v1", "2026-12-01", "a", who=None))
    assert not tp.in_house(JOBS[-1]) and not tp.in_house(job("x", "v1", "2026-12-01", "a", source="bill"))
    assert not tp.in_house(job("x", "v1", "2026-12-01", "a", who=None, notes="ประวัติจากศูนย์บริการ ..."))


def test_the_owners_december_bills_match_as_in_the_mockup():
    parts = by_id(tp.match(LINES, JOBS, [], V, TODAY))
    f = parts["filter"]                                      # 2 Revo oil filters: #57's change on the 18th took one, #1 is a D-Max
    assert [(u["truck"], u["date"], u["job"], u["pieces"], u["by"]) for u in f["uses"]] == [("#57 Revo", "2026-12-18", "เปลี่ยนกรองน้ำมันเครื่อง", 1, "auto")]
    assert f["left"] == 1 and f["waiting"] == 1 and f["wait_days"] == 4 and not f["old"]
    m = parts["mirror_r"]                                    # the right mirror glass: #11's job 4 days BEFORE the bill
    assert [(u["truck"], u["days"], u["cost"]) for u in m["uses"]] == [("#11 D-Max", -4, 299.60)] and m["left"] == 1
    assert parts["mirror_l"]["uses"] == [] and parts["mirror_l"]["waiting"] == 1                         # the left one is not the right one
    assert parts["npr_mirror"]["uses"] == []                                                             # an NPR mirror is not a D-Max's
    oil = parts["oil"]
    assert oil["shared"] and oil["waiting"] == 0 and oil["uses"] == []
    assert oil["shared_jobs"] == {"label": "ถ่ายน้ำมันเครื่อง", "jobs": [{"truck": "#57 Revo", "plate": "3ฒฆ-8580", "date": "2026-12-18", "event_id": "e57"}]}
    pump = parts["pump"]                                     # the clutch job names no pump: a near job, never a match
    assert pump["uses"] == [] and pump["hint"]["truck"] == "#51 NLR" and pump["hint"]["job"] == "คลัทช์ยัน ตั้งใหม่"
    assert parts["washer"]["hint"] is None and parts["diesel"]["uses"] == [] and parts["belt"]["left"] == 2
    assert parts["diesel"]["hint"] is None                   # #57's oil filter job is another part's job, not a near one


def test_the_tiles_add_up_to_the_bills():
    parts = tp.match(LINES, JOBS, [], V, TODAY)
    t = tp.totals(parts, TODAY, (date(2026, 11, 26), date(2026, 12, 25)), owner=True)
    total = round(sum(p["cost"] for p in parts), 2)
    assert t["month"] == {"total": total, "bills": 3, "lines": 9, "pieces": 14}
    assert t["known"] == {"baht": 506.32, "pieces": 2, "trucks": ["#57", "#11"]} and t["shared"] == {"baht": 3450.0, "lines": 1}
    assert round(t["known"]["baht"] + t["shared"]["baht"] + t["month_waiting"], 2) == total == round(t["known"]["baht"] + t["shared"]["baht"] + t["waiting"]["baht"], 2)
    assert t["waiting"]["pieces"] == 11 and t["waiting"]["oldest_days"] == 4 and t["old"] == {"pieces": 0, "baht": 0, "oldest": None}
    assert tp.totals(parts, TODAY, (date(2026, 11, 26), date(2026, 12, 25)), owner=False)["old"] is None


def test_a_piece_waiting_over_14_days_is_red_for_the_owner_only():
    later = date(2027, 1, 2)                                                              # 16 days after 17 Dec, 15 after 18 Dec
    parts = tp.match(LINES, JOBS, [], V, later)
    assert all(p["old"] for p in parts if p["waiting"]) and not by_id(parts)["oil"]["old"]
    t = tp.totals(parts, later, (date(2026, 12, 26), date(2027, 1, 25)), owner=True)
    assert t["old"]["pieces"] == 11 and t["old"]["oldest"] == "2026-12-17" and t["month"]["total"] == 0
    assert tp.public_line(by_id(parts)["diesel"], owner=True)["old"] and not tp.public_line(by_id(parts)["diesel"], owner=False)["old"]
    on_day_14 = by_id(tp.match(LINES, JOBS, [], V, date(2026, 12, 31)))["diesel"]
    assert on_day_14["wait_days"] == 14 and not on_day_14["old"]


def test_days_must_be_close_and_one_piece_goes_to_one_job():
    two = [line("f", "b", "2026-12-10", "กรองเครื่อง IS D-MAX", 3)]
    jobs = [job("early", "v1", "2026-12-02", "เปลี่ยนกรองน้ำมันเครื่อง"),              # 8 days before the bill: too early
            job("a", "v1", "2026-12-11", "เปลี่ยนกรองน้ำมันเครื่อง", "กรองน้ำมันเครื่อง"),   # the same job twice: one piece only
            job("b", "v11", "2026-12-24", "เปลี่ยนกรองน้ำมันเครื่อง"),               # 14 days after: still in
            job("late", "v11", "2026-12-25", "เปลี่ยนกรองน้ำมันเครื่อง"),            # 15 days after: out
            job("revo", "v57", "2026-12-12", "เปลี่ยนกรองน้ำมันเครื่อง")]            # not the model
    p = tp.match(two, jobs, [], V, TODAY)[0]
    assert [u["event_id"] for u in p["uses"]] == ["a", "b"] and p["left"] == 1


def test_the_oldest_bill_takes_the_job_and_a_job_line_is_used_once():
    lines = [line("new", "b2", "2026-12-18", "กรองเครื่อง TO REVO", 1), line("old", "b1", "2026-12-15", "กรองเครื่อง TO REVO", 1)]
    parts = by_id(tp.match(lines, JOBS, [], V, TODAY))
    assert [u["event_id"] for u in parts["old"]["uses"]] == ["e57"] and parts["new"]["uses"] == [] and parts["new"]["waiting"] == 1


def test_front_and_rear_must_agree_where_it_matters():
    lines = [line("rear", "b", "2026-12-15", "ผ้าเบรกหลัง TO REVO", 1), line("front", "b", "2026-12-15", "ผ้าเบรกหน้า TO REVO", 1, no=2)]
    parts = by_id(tp.match(lines, JOBS, [], V, TODAY))
    assert parts["rear"]["uses"] == [] and [u["event_id"] for u in parts["front"]["uses"]] == ["e57b"]


def test_the_switch_turns_the_automatic_matching_off():
    parts = by_id(tp.match(LINES, JOBS, [], V, TODAY, auto=False))
    assert all(not p["uses"] for p in parts.values()) and parts["oil"]["shared"] and parts["filter"]["waiting"] == 2


def test_what_a_person_decided_comes_first():
    links = [
        {"id": "k1", "purchase_line_id": "filter", "kind": "not", "event_id": "e57", "created_at": "1"},                       # not #57's
        {"id": "k2", "purchase_line_id": "diesel", "kind": "truck", "vehicle_id": "v57", "event_id": "e57", "pieces": 1, "created_at": "2"},
        {"id": "k3", "purchase_line_id": "belt", "kind": "truck", "vehicle_id": "v1", "event_id": None, "pieces": 2, "used_on": "2026-12-19", "created_at": "3"},
        {"id": "k4", "purchase_line_id": "washer", "kind": "spare", "created_at": "4"},
        {"id": "k5", "purchase_line_id": "pump", "kind": "shared", "created_at": "5"},
        {"id": "k6", "purchase_line_id": "oil", "kind": "truck", "vehicle_id": "v57", "event_id": "e57", "pieces": 1, "created_at": "6"},
    ]
    parts = by_id(tp.match(LINES, JOBS, links, V, TODAY))
    assert parts["filter"]["uses"] == [] and parts["filter"]["waiting"] == 2
    d = parts["diesel"]["uses"][0]
    assert (d["truck"], d["by"], d["link_id"], d["event_id"]) == ("#57 Revo", "hand", "k2", "e57") and parts["diesel"]["left"] == 1
    b = parts["belt"]["uses"][0]
    assert (b["truck"], b["pieces"], b["date"], b["event_id"], b["cost"]) == ("#1 D-Max", 2, "2026-12-19", None, 453.68) and parts["belt"]["waiting"] == 0
    assert parts["washer"]["spare"] and parts["washer"]["waiting"] == 0 and parts["pump"]["shared"] and parts["pump"]["waiting"] == 0
    assert not parts["oil"]["shared"] and parts["oil"]["uses"][0]["job"] == "ถ่ายน้ำมันเครื่อง"            # tied to a truck by hand: a part again


def test_clean_link_checks_the_truck_the_job_and_the_pieces():
    part = by_id(tp.match(LINES, JOBS, [], V, TODAY))["filter"]
    events = {e["id"]: e for e in JOBS if tp.in_house(e)}
    ok = tp.clean_link({"action": "truck", "event_id": "e57b"}, part, owner=False, vehicles=V, events=events)
    assert ok == {"kind": "truck", "vehicle_id": "v57", "event_id": "e57b", "pieces": 1, "used_on": None}
    free = tp.clean_link({"action": "truck", "vehicle_id": "v1", "pieces": "2", "used_on": "2026-12-20"}, part, owner=False, vehicles=V, events=events)
    assert free["pieces"] == 2 and free["used_on"] == "2026-12-20" and free["event_id"] is None
    assert tp.clean_link({"action": "not", "event_id": "e57"}, part, owner=False, vehicles=V, events=events)["event_id"] == "e57"
    assert tp.clean_link({"action": "spare"}, part, owner=True, vehicles=V, events=events)["kind"] == "spare"
    for bad in ({"action": "spare"}, {"action": "truck"}, {"action": "truck", "vehicle_id": "nobody"}, {"action": "truck", "vehicle_id": "v1", "pieces": 3},
                {"action": "truck", "vehicle_id": "v1", "event_id": "e57"}, {"action": "truck", "event_id": "e34"}, {"action": "not"},
                {"action": "truck", "vehicle_id": "v1", "used_on": "2569-12-20"}, {"action": "delete"}):
        with pytest.raises(tp.InvalidPart):
            tp.clean_link(bad, part, owner=False, vehicles=V, events=events)


class FakeDb:
    def __init__(self):
        self.t = {
            "purchase_bills": [{"id": "b1", "bill_date": "2026-12-17", "bill_no": "V602391/69", "vendor_id": "s1", "vendor_name": None, "total": 1590.88, "due_date": "2027-01-16"}],
            "purchase_lines": [{k: v for k, v in ln.items() if k != "bill_date"} for ln in LINES if ln["bill_id"] == "b1"],
            "truck_part_links": [], "truck_part_settings": [], "maintenance_events": JOBS, "vehicles": list(V.values()),
            "shops": [{"id": "s1", "name": "หจก. ปัญจบวรอะไหล่"}]}

    def select_all(self, table, params=None, *a):
        return [dict(r) for r in self.t[table]]

    select = select_all

    def insert(self, table, rows, **kw):
        if kw.get("on_conflict"):
            self.t[table] = [r for r in self.t[table] if r[kw["on_conflict"]] != rows[0][kw["on_conflict"]]]
        self.t[table] += [{"id": f"new{len(self.t[table])}", "created_at": str(len(self.t[table])), **r} for r in rows]
        return rows

    def delete(self, table, match):
        keep = lambda r: any(str(r.get(k)) != v.split(".", 1)[1] for k, v in match.items())          # noqa: E731
        self.t[table] = [r for r in self.t[table] if keep(r)]


@pytest.fixture
def db(monkeypatch):
    fake = FakeDb()
    for name in ("select_all", "select", "insert", "delete"):
        monkeypatch.setattr(tp.supabase, name, getattr(fake, name))
    monkeypatch.setattr(tp, "has_v132", lambda: True)
    return fake


F, D = "00000000-0000-0000-0000-00000000000f", "00000000-0000-0000-0000-00000000000d"


def test_the_page_the_job_and_the_home_line(db):
    for ln in db.t["purchase_lines"]:
        ln["id"] = F if ln["id"] == "filter" else D
    v = tp.view(TODAY, owner=True)
    assert v["ready"] and v["auto"] and v["month"] == "2026-12" and v["bills"][0]["vendor"] == "หจก. ปัญจบวรอะไหล่"
    assert [ln["description"] for ln in v["bills"][0]["lines"]] == ["กรองเครื่อง TO VIGO REVO", "กรองโซล่า TO REVO"]
    assert v["totals"]["known"]["baht"] == 206.72 and v["totals"]["old"]["pieces"] == 0
    assert tp.view(TODAY, owner=False)["totals"]["old"] is None
    ep = tp.event_parts("e57", TODAY)
    assert ep["total"] == 206.72 and ep["parts"][0]["bill_no"] == "V602391/69" and ep["parts"][0]["job"] == "เปลี่ยนกรองน้ำมันเครื่อง"
    assert tp.event_parts("e11", TODAY) == {"parts": [], "total": 0}
    assert tp.home_data(TODAY)["pieces"] == 0 and tp.home_data(date(2027, 1, 5))["pieces"] == 3

    c = tp.line_choices(F, TODAY, owner=True)
    assert c["jobs"][0]["event_id"] == "e57" and c["jobs"][0]["same_kind"] and c["trucks"][0]["fits"] and "อู่ช่างเก่ง" not in str(c["jobs"])
    out = tp.decide(F, {"action": "not", "event_id": "e57"}, "เจ้าของ", TODAY, True)                  # "not this truck"
    assert out["line"]["uses"] == [] and tp.event_parts("e57", TODAY)["parts"] == []
    tp.decide(F, {"action": "truck", "event_id": "e57b", "pieces": 1}, "เจ้าของ", TODAY, True)
    assert tp.event_parts("e57b", TODAY)["total"] == 206.72 and db.t["truck_part_links"][-1]["created_by"] == "เจ้าของ"
    with pytest.raises(tp.InvalidPart):
        tp.decide(F, {"action": "spare"}, "office", TODAY, False)
    tp.decide(F, {"action": "auto"}, "เจ้าของ", TODAY, True)                                           # back to the automatic match
    assert db.t["truck_part_links"] == [] and tp.event_parts("e57", TODAY)["total"] == 206.72
    with pytest.raises(tp.NotFound):
        tp.line_choices("00000000-0000-0000-0000-0000000000aa", TODAY, True)
    with pytest.raises(tp.InvalidPart):
        tp.line_choices("not-a-uuid", TODAY, True)

    assert tp.set_auto(False) == {"auto": False} and not tp.view(TODAY, True)["auto"] and tp.event_parts("e57", TODAY)["parts"] == []


def test_before_the_schema_file_is_run_nothing_breaks(monkeypatch):
    monkeypatch.setattr(tp, "has_v132", lambda: False)
    assert tp.view(TODAY, True) == {"ready": False, "needs": tp.NEEDS_V132} and tp.event_parts("e", TODAY) == {"parts": [], "total": 0}
    assert tp.home_data(TODAY) == {"ready": False}
