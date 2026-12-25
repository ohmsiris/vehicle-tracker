from datetime import date

import pytest

from app import employees as em
from app.config import settings

TODAY = date(2026, 10, 26)


@pytest.fixture
def conf():
    """Change the (frozen) settings for one test, then put them back."""
    saved = {}

    def setter(**kw):
        for k, v in kw.items():
            saved.setdefault(k, getattr(settings, k))
            object.__setattr__(settings, k, v)
    yield setter
    for k, v in saved.items():
        object.__setattr__(settings, k, v)
OTHERS = [{"id": "1", "code": "SB-FR001", "full_name": "นายก"}, {"id": "2", "code": "SB-PD033", "full_name": "นายข"}]


def make(**kw):
    return {"code": "sb-fr200", "full_name": "  นายสมชาย   ใจดี ", "branch": "สระบุรี", "position": "ผลิต", **kw}


def test_a_new_employee_is_cleaned():
    v = em.clean_employee(make(phone=" 081 234 5678 ", start_date="2026-09-01", notes="", nickname=""), others=OTHERS, today=TODAY)
    assert v["code"] == "SB-FR200" and v["full_name"] == "สมชาย ใจดี" and v["prefix"] == "นาย" and v["gender"] == "ชาย"      # the title moved out of the name
    assert v["branch"] == "สระบุรี" and v["position"] == "ผลิต"
    assert v["phone"] == "081 234 5678" and v["start_date"] == "2026-09-01" and v["notes"] is None and v["nickname"] is None and "driver_id" not in v
    assert "status" not in v                                  # ลาออก / กลับเข้าทำงาน have their own steps


@pytest.mark.parametrize("data,fragment", [
    (make(code=""), "รหัสพนักงาน"), (make(code="ก-1"), "ตัวอักษรอังกฤษ"), (make(code="sb-fr001"), "มีรหัส SB-FR001 อยู่แล้ว"),
    (make(full_name="  "), "ชื่อ-สกุล"), (make(branch="กรุงเทพ"), "สาขา"), (make(start_date="2026-12-01"), "อนาคต"),
    (make(start_date="2569-01-01"), "ค.ศ."), (make(start_date="xx"), "ไม่ถูกต้อง"),
])
def test_bad_input_is_refused_in_thai(data, fragment):
    with pytest.raises(em.InvalidEmployee, match=fragment):
        em.clean_employee(data, others=OTHERS, today=TODAY)


def test_an_edit_only_touches_the_keys_sent_and_may_keep_its_own_code():
    existing = {"id": "1", "code": "SB-FR001", "full_name": "นายก", "start_date": "2025-01-01"}
    assert em.clean_employee({"position": "ช่าง"}, existing=existing, others=OTHERS[1:], today=TODAY) == {"position": "ช่าง"}
    assert em.clean_employee({"code": "sb-fr001"}, existing=existing, others=OTHERS[1:], today=TODAY) == {"code": "SB-FR001"}
    with pytest.raises(em.InvalidEmployee):
        em.clean_employee({"code": "SB-PD033"}, existing=existing, others=OTHERS[1:], today=TODAY)


def test_the_start_date_cannot_be_after_the_leaving_date():
    existing = {"id": "1", "code": "SB-FR001", "status": "resigned", "end_date": "2026-03-01"}
    with pytest.raises(em.InvalidEmployee, match="วันเริ่มงาน"):
        em.clean_employee({"start_date": "2026-05-01"}, existing=existing, others=[], today=TODAY)


def test_the_leaving_date_is_corrected_in_the_edit_and_the_status_is_left_alone():
    # owner, 25 Dec 2026: เวย์'s last day was written 25/12/2569 and there was nowhere to change it
    gone = {"id": "1", "code": "SB-FR040", "status": "resigned", "start_date": "2025-01-01", "end_date": "2026-10-25"}
    assert em.clean_employee({"end_date": "2027-10-25"}, existing=gone, others=[], today=TODAY) == {"end_date": "2027-10-25"}   # a year ahead
    here = {"id": "1", "code": "SB-FR040", "status": "active", "start_date": "2025-01-01", "end_date": None}
    assert em.clean_employee({"end_date": "2027-12-25"}, existing=here, others=[], today=TODAY) == {"end_date": "2027-12-25"}   # still working
    assert em.clean_employee({"end_date": ""}, existing={**here, "end_date": "2027-12-25"}, others=[], today=TODAY) == {"end_date": None}
    assert "end_date" not in em.clean_employee({"position": "ช่าง"}, existing=gone, others=[], today=TODAY)                      # not sent: not touched
    assert "end_date" not in em.clean_employee(make(end_date="2027-01-01"), others=OTHERS, today=TODAY)                          # never on an add
    for bad, frag in (("2024-12-31", "วันเริ่มงาน"), ("2570-12-25", "ค.ศ."), ("2030-01-01", "อนาคต"), ("xx", "ไม่ถูกต้อง")):
        with pytest.raises(em.InvalidEmployee, match=frag):
            em.clean_employee({"end_date": bad}, existing=here, others=[], today=TODAY)


def test_resigning_takes_a_date_and_a_reason():
    e = {"status": "active", "start_date": "2025-01-01"}
    assert em.clean_resign({"end_date": "2026-10-20", "reason": " ย้ายบ้าน "}, existing=e, today=TODAY) == {"status": "resigned", "end_date": "2026-10-20", "end_reason": "ย้ายบ้าน"}
    assert em.clean_resign({}, existing=e, today=TODAY)["end_date"] == "2026-10-26"
    assert em.clean_resign({"end_date": "2026-12-01"}, existing=e, today=TODAY)["end_date"] == "2026-12-01"        # a notice already given
    for bad, frag in (({"end_date": "2027-06-01"}, "อนาคต"), ({"end_date": "2024-12-31"}, "ก่อนวันเริ่มงาน")):
        with pytest.raises(em.InvalidEmployee, match=frag):
            em.clean_resign(bad, existing=e, today=TODAY)
    with pytest.raises(em.InvalidEmployee, match="ลาออกไปแล้ว"):
        em.clean_resign({}, existing={"status": "resigned"}, today=TODAY)


def test_the_head_count_is_by_position_for_people_still_working():
    rows = [{"position": "ผลิต", "status": "active"}, {"position": "ผลิต", "status": "active"}, {"position": "ช่าง", "status": "active"},
            {"position": "ช่าง", "status": "resigned"}, {"position": None, "status": "active"}]
    s = em.summarize(rows)
    assert s["active"] == 4 and s["resigned"] == 1 and s["by_position"] == [("ผลิต", 2), ("ช่าง", 1), ("ยังไม่ระบุ", 1)]


def test_the_pin_is_only_asked_when_one_is_set(conf):
    em.check_pin("")                                          # none configured: open to the app token
    conf(hr_pin="4321")
    with pytest.raises(em.PinRequired):
        em.check_pin("")
    with pytest.raises(em.PinRequired):
        em.check_pin("0000")
    em.check_pin("4321")


def test_nothing_can_be_deleted_while_something_is_attached(monkeypatch):
    monkeypatch.setattr(em, "has_v21", lambda: True)
    monkeypatch.setattr(em, "_get", lambda eid: {"id": "e1", "status": "active"})
    monkeypatch.setattr(em, "REFERENCED_BY", [("employee_loans", "employee_id")])
    monkeypatch.setattr(em.supabase, "select", lambda table, params: [{"id": "x"}])
    with pytest.raises(em.InvalidEmployee, match="ลาออก"):
        em.delete_employee("e1")
    deleted = []
    monkeypatch.setattr(em.supabase, "select", lambda table, params: [])
    monkeypatch.setattr(em.supabase, "delete", lambda table, match: deleted.append((table, match)))
    em.delete_employee("e1")
    assert deleted == [("employees", {"id": "eq.e1"})]


def test_a_closed_pay_month_blocks_deleting_in_a_fresh_process(monkeypatch):
    """Review, 29 Nov 2026: pay_closing_lines is known without app/payroll_close.py being imported (it is only imported when ปิดงวด is
    pressed), and it is asked for its own column -- it has no id (its key is month + employee_id)."""
    import subprocess
    import sys
    code = "from app import employees as em; print(('pay_closing_lines', 'employee_id') in em.REFERENCED_BY)"
    out = subprocess.run([sys.executable, "-X", "utf8", "-c", code], capture_output=True, text=True, cwd=str(__import__("pathlib").Path(__file__).parents[1]))
    assert out.stdout.strip() == "True", out.stderr
    asked = []

    def select(table, params):
        asked.append((table, params["select"]))
        if params["select"] != "employee_id":
            raise em.supabase.SupabaseError("column pay_closing_lines.id does not exist")
        return [{"employee_id": "e1"}]
    monkeypatch.setattr(em, "has_v21", lambda: True)
    monkeypatch.setattr(em, "_get", lambda eid: {"id": "e1", "status": "resigned"})
    monkeypatch.setattr(em, "REFERENCED_BY", [("pay_closing_lines", "employee_id")])
    monkeypatch.setattr(em.supabase, "select", select)
    with pytest.raises(em.InvalidEmployee, match="ลาออก"):
        em.delete_employee("e1")
    assert asked == [("pay_closing_lines", "employee_id")]


def test_every_endpoint_of_the_section_is_locked_by_the_pin(conf):
    from fastapi.testclient import TestClient
    from app.main import app
    conf(app_token="tok", supabase_url="http://x", supabase_service_key="k", hr_pin="4321")
    c = TestClient(app)
    h = {"X-App-Token": "tok"}
    assert c.get("/api/employees", headers=h).status_code == 423
    assert c.post("/api/employees", headers=h, json={}).status_code == 423
    assert c.delete("/api/employees/x", headers=h).status_code == 423
    assert c.get("/api/employees", headers={**h, "X-HR-Pin": "0000"}).status_code == 423
    assert c.get("/api/employees").status_code == 403           # no app token at all


@pytest.mark.parametrize("name,prefix,rest,gender", [
    ("นายจรูญ  มินฉิมพลี", "นาย", "จรูญ มินฉิมพลี", "ชาย"), ("นางสาวกัญญพัชร ศรีไชยมูล", "นางสาว", "กัญญพัชร ศรีไชยมูล", "หญิง"),
    ("นางสำเนา ทิพเนตร", "นาง", "สำเนา ทิพเนตร", "หญิง"), ("นาง สาวิตรี", "นาง", "สาวิตรี", "หญิง"), ("น.ส. สมศรี ใจดี", "นางสาว", "สมศรี ใจดี", "หญิง"),
    ("นายใหญ่( Mr. TUN LIN )", "นาย", "ใหญ่( Mr. TUN LIN )", "ชาย"), ("Mr. Aung Aung", "นาย", "Aung Aung", "ชาย"), ("Mrs. New San", "นาง", "New San", "หญิง"),
    ("Miss Aay Aay Ma", "นางสาว", "Aay Aay Ma", "หญิง"),
    ("ตุ๊กตา ( Mrs. THU ZAR WIN )", "นาง", "ตุ๊กตา ( Mrs. THU ZAR WIN )", "หญิง"),          # the title is inside the name: kept there, the gender is known
    ("ปิยวรรณ (หญิง) ถิ่นช่วง", None, "ปิยวรรณ (หญิง) ถิ่นช่วง", "หญิง"),                    # only a hint: no prefix, the gender is
    ("สุกัญญา", None, "สุกัญญา", None), ("นายกฤษดา", "นาย", "กฤษดา", "ชาย"), ("นาย", None, "นาย", None),
])
def test_the_prefix_and_gender_are_read_from_the_name(name, prefix, rest, gender):
    assert em.split_prefix(name) == (prefix, rest, gender)


def test_a_title_typed_into_the_name_box_moves_to_its_own_field():
    v = em.clean_employee(make(full_name="นางสาวพลอย รักดี"), others=[], today=TODAY)
    assert (v["prefix"], v["full_name"], v["gender"]) == ("นางสาว", "พลอย รักดี", "หญิง")
    assert em.display_name(v["prefix"], v["full_name"]) == "นางสาวพลอย รักดี"


def test_a_chosen_prefix_decides_the_gender_and_beats_one_in_the_name():
    v = em.clean_employee(make(full_name="สมชาย ใจดี", prefix="นาย", gender="หญิง"), others=[], today=TODAY)
    assert (v["prefix"], v["gender"]) == ("นาย", "ชาย")
    v = em.clean_employee(make(full_name="นายสมชาย ใจดี", prefix="นาง"), others=[], today=TODAY)
    assert (v["prefix"], v["full_name"], v["gender"]) == ("นาง", "สมชาย ใจดี", "หญิง")


def test_without_a_prefix_the_gender_is_set_by_hand_or_left_empty():
    v = em.clean_employee(make(full_name="สุกัญญา"), others=[], today=TODAY)
    assert v["prefix"] is None and v["gender"] is None
    assert em.clean_employee(make(full_name="สุกัญญา", gender="หญิง"), others=[], today=TODAY)["gender"] == "หญิง"
    assert em.clean_employee(make(full_name="ปิยวรรณ (หญิง) ถิ่นช่วง"), others=[], today=TODAY)["gender"] == "หญิง"


def test_clearing_the_prefix_on_an_edit_and_bad_values():
    existing = {"id": "1", "code": "SB-FR001", "prefix": "นาย", "gender": "ชาย", "full_name": "จรูญ"}
    v = em.clean_employee({"prefix": "", "gender": "หญิง"}, existing=existing, others=[], today=TODAY)
    assert v == {"prefix": None, "gender": "หญิง"}
    for bad, frag in (({"prefix": "คุณ"}, "นาย / นาง / นางสาว"), ({"gender": "x"}, "ชาย หรือ หญิง")):
        with pytest.raises(em.InvalidEmployee, match=frag):
            em.clean_employee(bad, existing=existing, others=[], today=TODAY)


def test_the_head_count_also_counts_by_gender():
    rows = [{"status": "active", "gender": "ชาย"}, {"status": "active", "gender": "หญิง"}, {"status": "active", "gender": "หญิง"},
            {"status": "active"}, {"status": "resigned", "gender": "ชาย"}]
    assert em.summarize(rows)["by_gender"] == {"ชาย": 1, "หญิง": 2, "ยังไม่ระบุ": 1}


# ------------------------------------------------- a driver is ONE record, edited here
class FakeDb:
    """employees / drivers / vehicles as lists; just what sync_driver and delete_employee use."""
    def __init__(self, employees=(), drivers=(), vehicles=()):
        self.t = {"employees": [dict(r) for r in employees], "drivers": [dict(r) for r in drivers], "vehicles": [dict(r) for r in vehicles]}
        self.n = 0

    def _match(self, rows, match):
        return [r for r in rows if all(r.get(k) == v[3:] for k, v in match.items())]

    def select(self, table, params=None):
        params = params or {}
        return [dict(r) for r in self._match(self.t[table], {k: v for k, v in params.items() if isinstance(v, str) and v.startswith("eq.")})]

    def insert(self, table, rows, **kw):
        self.n += 1
        row = {**rows[0], "id": f"new{self.n}"}
        self.t[table].append(row)
        return [row]

    def update(self, table, match, values):
        rows = self._match(self.t[table], match)
        for r in rows:
            r.update(values)
        return rows

    def delete(self, table, match):
        for r in self._match(self.t[table], match):
            self.t[table].remove(r)


@pytest.fixture
def fake(monkeypatch):
    def make_db(**kw):
        d = FakeDb(**kw)
        for name in ("select", "insert", "update", "delete"):
            monkeypatch.setattr(em.supabase, name, getattr(d, name))
        monkeypatch.setattr(em.fleet, "has_v6", lambda: True)
        monkeypatch.setattr(em.fleet, "has_v7", lambda: True)
        monkeypatch.setattr(em.fleet, "_changed", lambda: None)
        monkeypatch.setattr(em, "has_v21", lambda: True)
        monkeypatch.setattr(em, "REFERENCED_BY", [])                  # (the loans module adds its table here; this fake has none)
        monkeypatch.setattr(em, "_all", lambda: [dict(r) for r in d.t["employees"]])
        monkeypatch.setattr(em, "_drivers", lambda: {r["id"]: r for r in d.t["drivers"]})
        return d
    return make_db


E1, E2 = "11111111-1111-1111-1111-111111111111", "22222222-2222-2222-2222-222222222222"


def emp(id_, **kw):
    return {"id": id_, "code": f"SB-{id_}", "full_name": "สมชาย ใจดี", "nickname": "ชาย", "phone": "081", "branch": "สระบุรี", "position": "พนักงานขับรถสาย",
            "status": "active", "driver_id": None, "notes": None, **kw}


def test_a_driver_position_creates_the_driver_record_and_links_it(fake):
    d = fake(employees=[emp(E1)])
    em.sync_driver(d.t["employees"][0])
    assert d.t["drivers"] == [{"id": "new1", "name": "สมชาย ใจดี", "phone": "081", "branch": "สระบุรี", "notes": None, "active": True, "nickname": "ชาย"}]
    assert d.t["employees"][0]["driver_id"] == "new1"


def test_other_positions_get_no_driver_record(fake):
    d = fake(employees=[emp(E1, position="ผลิต")])
    em.sync_driver(d.t["employees"][0])
    assert d.t["drivers"] == [] and d.t["employees"][0]["driver_id"] is None


def test_editing_the_employee_updates_the_driver_record(fake):
    d = fake(employees=[emp(E1, driver_id="d1")], drivers=[{"id": "d1", "name": "เก่า", "phone": None, "active": True}])
    em.edit_employee(E1, {"phone": "099 111", "nickname": "ใหม่"})
    assert d.t["drivers"][0]["phone"] == "099 111" and d.t["drivers"][0]["nickname"] == "ใหม่" and d.t["drivers"][0]["name"] == "สมชาย ใจดี"


def test_resigning_switches_the_driver_off_and_frees_their_trucks_and_coming_back_switches_on(fake):
    d = fake(employees=[emp(E1, driver_id="d1")], drivers=[{"id": "d1", "name": "x", "active": True}], vehicles=[{"id": "v1", "vehicle_number": "6", "main_driver_id": "d1"}])
    em.resign(E1, {"end_date": "2026-10-20"})
    assert d.t["drivers"][0]["active"] is False and d.t["vehicles"][0]["main_driver_id"] is None
    em.reinstate(E1)
    assert d.t["drivers"][0]["active"] is True


def test_an_employee_on_a_truck_cannot_be_deleted_but_a_mistake_takes_its_driver_record_with_it(fake):
    d = fake(employees=[emp(E1, driver_id="d1"), emp(E2, driver_id="d2")], drivers=[{"id": "d1", "name": "a", "active": True}, {"id": "d2", "name": "b", "active": True}],
             vehicles=[{"id": "v1", "vehicle_number": "6", "main_driver_id": "d1"}])
    with pytest.raises(em.InvalidEmployee, match="#6"):
        em.delete_employee(E1)
    em.delete_employee(E2)
    assert [e["id"] for e in d.t["employees"]] == [E1] and [x["id"] for x in d.t["drivers"]] == ["d1"]


def test_the_driver_positions():
    assert all(em.is_driver_position(p) for p in ("พนักงานขับรถ", "พนักงานขับรถสาย", "พนักงานขับรถหน้าโรง"))
    assert not any(em.is_driver_position(p) for p in ("ผลิต", "", None, "ช่าง"))


# ---- เปลี่ยนตำแหน่ง: the old position stays on record
def test_a_role_change_keeps_the_old_position_and_branch():
    e = emp(E1, start_date="2025-01-01")
    c = em.clean_role_change({"kind": "move", "position": " พนักงานขับรถหน้าโรง ", "change_date": "2026-10-20", "reason": " ปัญหาสุขภาพ "}, existing=e, today=TODAY)
    assert c == {"employee_id": E1, "change_date": "2026-10-20", "kind": "change", "from_position": "พนักงานขับรถสาย", "to_position": "พนักงานขับรถหน้าโรง",
                 "from_branch": "สระบุรี", "to_branch": "สระบุรี", "reason": "ปัญหาสุขภาพ"}
    assert em.clean_role_change({"kind": "promote", "position": "หัวหน้างาน"}, existing=e, today=TODAY)["change_date"] == "2026-10-26"     # default today


@pytest.mark.parametrize("data,frag", [
    ({"kind": "promote", "position": ""}, "ตำแหน่งใหม่"),
    ({"kind": "promote", "position": "พนักงานขับรถสาย"}, "เหมือนเดิม"),
    ({"kind": "move", "position": "ช่าง", "branch": "ที่อื่น"}, "สาขา"),
    ({"kind": "move", "position": "ช่าง", "change_date": "2024-01-01"}, "วันเริ่มงาน"),
])
def test_a_role_change_is_refused_when_it_makes_no_sense(data, frag):
    with pytest.raises(em.InvalidEmployee, match=frag):
        em.clean_role_change(data, existing=emp(E1, start_date="2025-01-01"), today=TODAY)
    with pytest.raises(em.InvalidEmployee, match="ลาออก"):
        em.clean_role_change({"kind": "move", "position": "ช่าง"}, existing=emp(E1, status="resigned"), today=TODAY)


def test_changing_role_writes_the_history_then_the_employee(fake, monkeypatch):
    d = fake(employees=[emp(E1)])
    d.t["employee_role_changes"] = []
    monkeypatch.setattr(em.supabase, "select_all", lambda table, params: [dict(r) for r in d.t[table] if r.get("employee_id") == params["employee_id"][3:]])
    out = em.change_role(E1, {"kind": "move", "position": "พนักงานขับรถหน้าโรง", "reason": "ปัญหาสุขภาพ"})
    assert d.t["employees"][0]["position"] == "พนักงานขับรถหน้าโรง"
    assert [(r["from_position"], r["to_position"]) for r in d.t["employee_role_changes"]] == [("พนักงานขับรถสาย", "พนักงานขับรถหน้าโรง")]
    assert out["position"] == "พนักงานขับรถหน้าโรง" and out["role_changes"][0]["kind_text"] == "เปลี่ยนตำแหน่ง"


# ------------------------------------------------------------------ Burmese names, the shift, the form's suggestions (owner, 11 Dec 2026)
@pytest.mark.parametrize("name, th, en", [
    ("ชมพู่(Mr.SU SU AUNG)", "ชมพู่", "Su Su Aung"),
    ("ตุ๊กตา ( Mrs. THU ZAR WIN )", "ตุ๊กตา", "Thu Zar Win"),
    ("อองกู-( Mr. AUNG KO KO )", "อองกู", "Aung Ko Ko"),
    ("ส้ม(Mr.Win KO KO )", "ส้ม", "Win Ko Ko"),
    ("องุ่น (Miss Aay Aay Ma)", "องุ่น", "Aay Aay Ma"),
    ("เท(TUN LIN)", "เท", "Tun Lin"),
    ("มิน ตุน อ๋อง(Mr. min thu aung)", "มิน ตุน อ๋อง", "Min Thu Aung"),
    ("สมชาย ใจดี", "สมชาย ใจดี", None),
    ("ปิยวรรณ (หญิง) ถิ่นช่วง", "ปิยวรรณ (หญิง) ถิ่นช่วง", None),
    ("Mr. John Smith", "Mr. John Smith", None),
])
def test_the_burmese_name_in_brackets_is_split_off(name, th, en):
    assert em.split_english(name) == (th, en)


def test_a_latin_name_is_written_as_a_name():
    assert em.name_case("THAN ZAW") == "Than Zaw" and em.name_case("yin aung") == "Yin Aung" and em.name_case("ไมค์") == "ไมค์"


def test_saving_moves_the_burmese_name_to_the_nickname_but_never_over_another():
    v = em.clean_employee(make(full_name="นายชมพู่(Mr.SU SU AUNG)", nickname=""), others=[], today=TODAY)
    assert (v["prefix"], v["full_name"], v["nickname"]) == ("นาย", "ชมพู่", "Su Su Aung")
    v = em.clean_employee(make(full_name="ชมพู่(Mr.SU SU AUNG)", nickname="ชมพู่"), others=[], today=TODAY)
    assert v["full_name"] == "ชมพู่(Mr.SU SU AUNG)" and v["nickname"] == "ชมพู่"            # a different nickname: nothing is lost
    v = em.clean_employee({"full_name": "ชมพู่ (MR.SU SU AUNG)"}, existing={"id": "x", "nickname": "Su Su Aung"}, others=[], today=TODAY)
    assert v == {"full_name": "ชมพู่", "nickname": "Su Su Aung"}
    assert em.clean_employee({"nickname": "THAE MAUNG MAUNG"}, existing={"id": "x"}, others=[], today=TODAY) == {"nickname": "Thae Maung Maung"}


def test_the_shift_is_saved_and_checked():
    v = em.clean_employee(make(shift_start="20:00", shift_end="08:00"), others=[], today=TODAY)
    assert (v["shift_start"], v["shift_end"]) == ("20:00", "08:00")
    assert em.clean_employee({"shift_start": "", "shift_end": ""}, existing={"id": "x", "position": "ผลิต"}, others=[], today=TODAY) == \
        {"shift_start": None, "shift_end": None}
    for bad in ({"shift_start": "08:00", "shift_end": ""}, {"shift_start": "08:00", "shift_end": "08:00"}, {"shift_start": "25:00", "shift_end": "08:00"}):
        with pytest.raises(em.InvalidEmployee):
            em.clean_employee(bad, existing={"id": "x", "position": "ผลิต"}, others=[], today=TODAY)


def test_free_hours_have_no_shift_and_a_move_there_clears_it():
    v = em.clean_employee(make(position="เด็กรถ", shift_start="08:00", shift_end="20:00"), others=[], today=TODAY)
    assert v["shift_start"] is None and v["shift_end"] is None
    v = em.clean_employee({"position": "พนักงานขับรถสาย"}, existing={"id": "x", "position": "ผลิต", "shift_start": "08:00:00", "shift_end": "20:00:00"},
                          others=[], today=TODAY)
    assert v == {"position": "พนักงานขับรถสาย", "shift_start": None, "shift_end": None}
    assert em.clean_employee({"position": "แพ็ค"}, existing={"id": "x", "position": "ผลิต", "shift_start": "08:00:00", "shift_end": "20:00:00"},
                             others=[], today=TODAY) == {"position": "แพ็ค"}


def test_the_form_hints_give_the_shifts_in_use_and_the_usual_rate():
    people = [{"id": str(i), "branch": "สระบุรี", "position": "ผลิต", "status": "active", "shift_start": "20:00:00", "shift_end": "08:00:00"} for i in range(3)] \
        + [{"id": "d", "branch": "สระบุรี", "position": "ผลิต", "status": "active", "shift_start": "08:00:00", "shift_end": "20:00:00"},
           {"id": "p", "branch": "สระบุรี", "position": "ผลิต", "status": "active", "shift_start": None},
           {"id": "r", "branch": "สระบุรี", "position": "ผลิต", "status": "resigned", "shift_start": "11:00:00", "shift_end": "20:00:00"},
           {"id": "h", "branch": "สระบุรี", "position": "ผลิต", "status": "active", "pay_group": "hq"},
           {"id": "k", "branch": "สระบุรี", "position": "เด็กรถ", "status": "active"}]
    current = {**{str(i): {"daily_rate": 390, "rate_kind": "normal"} for i in range(3)}, "d": {"daily_rate": 390, "rate_kind": "normal"},
               "p": {"daily_rate": 350, "rate_kind": "probation"}, "h": {"daily_rate": 900, "rate_kind": "normal"}, "k": {"daily_rate": 344, "rate_kind": "normal"}}
    h = em.form_hints_of(people, current)
    assert h["shifts"]["สระบุรี"]["ผลิต"] == [{"start": "20:00", "end": "08:00", "count": 3}, {"start": "08:00", "end": "20:00", "count": 1}]
    assert h["shifts"]["สระบุรี"]["*"][0]["count"] == 3                                     # a resigned person's 11:00 is not offered
    assert h["rates"]["สระบุรี"]["ผลิต"] == {"normal": 390.0, "probation": 350.0, "n": 5}     # HQ's pay is not counted
    assert h["rates"]["สระบุรี"]["เด็กรถ"]["normal"] == 344.0


def test_papers_write_a_burmese_name_after_the_thai_one_and_never_a_thai_nickname():
    from app.employees import display_name, with_foreign_name
    assert with_foreign_name("ชมพู่", "Su Su Aung") == "ชมพู่ (Su Su Aung)"
    assert display_name("นาย", "ชมพู่", "Su Su Aung") == "นายชมพู่ (Su Su Aung)"
    assert display_name("นาย", "ศุภกร ใจดี", "ไมค์") == "นายศุภกร ใจดี"          # a Thai nickname is not on a paper
    assert display_name("นาง", "ดา (Nan San San)", "Nan San San") == "นางดา (Nan San San)"   # never twice
    assert display_name("นาย", "สมชาย", None) == "นายสมชาย"
    assert with_foreign_name("", "Su Su Aung") == "Su Su Aung"


def test_a_slip_printed_with_the_burmese_name_is_still_the_same_person():
    from app.timeslip import name_same
    assert name_same("ชมพู่ (Su Su Aung)", "ชมพู่") is True
    assert name_same("ชมพู่(Mr.SU SU AUNG)", "ชมพู่ (Su Su Aung)") is True


def test_kaeng_khoi_teams_swap_day_and_night_on_the_1st_and_the_16th():
    """Owner, 18 Dec 2026: every 16th and 1st; from 16/12 อาเล is day 08:00-20:00, ขนม night 20:00-08:00."""
    now = lambda name, d: em.team_now("แก่งคอย", "ผลิต", name, d)
    assert now("กะอาเล", date(2026, 12, 18)) == {"when": "กลางวัน", "start": "08:00", "end": "20:00", "until": "2026-12-31"}
    assert now("กะขนม", date(2026, 12, 31))["when"] == "กลางคืน"
    assert now("กะอาเล", date(2027, 1, 1))["when"] == "กลางคืน" and now("กะอาเล", date(2027, 1, 15))["until"] == "2027-01-15"
    assert now("กะขนม", date(2027, 1, 1)) == {"when": "กลางวัน", "start": "08:00", "end": "20:00", "until": "2027-01-15"}
    assert now("กะอาเล", date(2027, 1, 16))["when"] == "กลางวัน"
    assert now("กะอาเล", date(2026, 12, 15))["when"] == "กลางคืน"           # the half-month before
    assert em.team_now("สระบุรี", "ผลิต", "กะอาเล", date(2026, 12, 18)) is None
    c = em.shift_choices("แก่งคอย", "ผลิต", date(2026, 12, 18))
    assert [t["name"] for t in c["teams"]] == ["กะอาเล", "กะขนม"] and c["named"] == []
    assert [n["name"] for n in em.shift_choices("สระบุรี", "ผลิต")["named"]] == ["กะกลางวัน", "กะกลางคืน", "โรงซอง กะเที่ยงคืน", "โรงซอง กะกลางวัน"]
    assert [n["name"] for n in em.shift_choices("สระบุรี", "ผู้ช่วยหัวหน้างาน")["named"]] == ["กะเช้า", "กะบ่าย", "กะดึก"]
    assert em.shift_choices("สระบุรี", "แพ็ค") == {"named": [], "teams": []}


def test_a_named_shift_sets_its_times_and_a_team_keeps_none():
    v = em.clean_employee(make(shift_name="โรงซอง กะกลางวัน", shift_start="", shift_end=""), others=[], today=TODAY)
    assert (v["shift_name"], v["shift_start"], v["shift_end"]) == ("โรงซอง กะกลางวัน", "08:00", "20:00")
    v = em.clean_employee(make(shift_name="กะกลางคืน", shift_start="", shift_end=""), others=[], today=TODAY)
    assert (v["shift_name"], v["shift_start"], v["shift_end"]) == ("กะกลางคืน", "20:00", "08:00")
    v = em.clean_employee(make(branch="แก่งคอย", code="sb-kk200", shift_name="กะขนม", shift_start="08:00", shift_end="17:00"), others=[], today=TODAY)
    assert (v["shift_name"], v["shift_start"], v["shift_end"]) == ("กะขนม", None, None)
    with pytest.raises(em.InvalidEmployee, match="กะขนม"):
        em.clean_employee(make(shift_name="กะขนม"), others=[], today=TODAY)          # not a Saraburi shift
    # moved to a role without that shift: the name goes, the times stay; times set by hand clear the name
    old = {"id": "x", "branch": "สระบุรี", "position": "ผลิต", "shift_name": "กะกลางวัน", "shift_start": "08:00:00", "shift_end": "20:00:00"}
    assert em.clean_employee({"position": "แพ็ค"}, existing=old, others=[], today=TODAY) == {"position": "แพ็ค", "shift_name": None}
    assert em.clean_employee({"shift_start": "07:00", "shift_end": "19:00"}, existing=old, others=[], today=TODAY) == \
        {"shift_start": "07:00", "shift_end": "19:00", "shift_name": None}
    assert em.clean_employee({"position": "เด็กรถ"}, existing=old, others=[], today=TODAY) == \
        {"position": "เด็กรถ", "shift_name": None, "shift_start": None, "shift_end": None}


def test_the_shift_shown_is_the_team_or_the_named_shift_the_times_are():
    assert em.shift_name_of({"branch": "สระบุรี", "position": "ผลิต", "shift_start": "00:00:00", "shift_end": "12:00:00"}) == "โรงซอง กะเที่ยงคืน"
    assert em.shift_name_of({"branch": "สระบุรี", "position": "ผลิต", "shift_start": "08:00:00", "shift_end": "20:00:00"}) == "กะกลางวัน"
    assert em.shift_name_of({"branch": "สระบุรี", "position": "ผลิต", "shift_name": "โรงซอง กะกลางวัน", "shift_start": "08:00:00", "shift_end": "20:00:00"}) == "โรงซอง กะกลางวัน"
    assert em.shift_name_of({"branch": "สระบุรี", "position": "ผลิต", "shift_name": "โรงซอง กะกลางวัน", "shift_start": "20:00", "shift_end": "08:00"}) == "กะกลางคืน"
    assert em.shift_name_of({"branch": "สระบุรี", "position": "หัวหน้างาน", "shift_start": "23:00", "shift_end": "08:00"}) == "กะดึก"
    assert em.shift_name_of({"branch": "สระบุรี", "position": "ผลิต", "shift_start": "11:00", "shift_end": "20:00"}) is None
    assert em.shift_name_of({"branch": "แก่งคอย", "position": "ผลิต", "shift_name": "กะอาเล"}) == "กะอาเล"


def test_before_schema_v129_a_named_shift_saves_by_its_times_and_a_team_cannot_be_saved(monkeypatch):
    monkeypatch.setattr(em, "has_v129", lambda: False)
    assert em._fit_v129({"shift_name": "กะกลางวัน", "shift_start": "08:00", "shift_end": "20:00"}) == {"shift_start": "08:00", "shift_end": "20:00"}
    with pytest.raises(em.InvalidEmployee, match="schema_v129"):
        em._fit_v129({"shift_name": "กะอาเล", "shift_start": None, "shift_end": None})
    monkeypatch.setattr(em, "has_v129", lambda: True)
    assert em._fit_v129({"shift_name": "กะอาเล", "shift_start": None})["shift_name"] == "กะอาเล"


# --------------------------------------------------------------------------------------------- สแปร์ (owner 22 Dec 2026): a mark beside the position
def test_spare_is_a_mark_on_a_driver_and_never_changes_the_position():
    front = {"id": "9", "code": "SB-PD052", "full_name": "สาคร พรหมทอง", "position": "พนักงานขับรถหน้าโรง", "branch": "สระบุรี"}
    assert em.clean_employee({"spare": True}, existing=front, others=OTHERS, today=TODAY) == {"spare": True}       # the position is not touched
    assert em.clean_employee({"spare": False}, existing=front, others=OTHERS, today=TODAY) == {}                    # nothing to take off
    assert em.clean_employee({"spare": False}, existing={**front, "spare": True}, others=OTHERS, today=TODAY) == {"spare": False}
    assert em.clean_employee({"spare": "yes"}, existing=front, others=OTHERS, today=TODAY) == {}                    # only a real tick
    # only a พนักงานขับรถ carries it: a tick on anyone else is dropped, and a spare moved to another job loses it
    assert "spare" not in em.clean_employee(make(spare=True), others=OTHERS, today=TODAY)
    assert em.clean_employee(make(position="พนักงานขับรถสาย", spare=True), others=OTHERS, today=TODAY)["spare"] is True
    assert em.clean_employee({"position": "ช่าง"}, existing={**front, "spare": True}, others=OTHERS, today=TODAY) == {"position": "ช่าง", "spare": False}
    assert em.is_spare({**front, "spare": True}) and not em.is_spare(front) and not em.is_spare({**front, "position": "ช่าง", "spare": True})
    assert em.present({**front, "spare": True}, {})["spare"] is True and em.present(front, {})["spare"] is False


def test_before_schema_v134_nobody_can_be_marked_spare(monkeypatch):
    monkeypatch.setattr(em, "has_v134", lambda: False)
    assert em._fit_v134({"spare": False, "phone": "1"}) == {"phone": "1"} and em._fit_v134({"phone": "1"}) == {"phone": "1"}
    with pytest.raises(em.InvalidEmployee, match="schema_v134"):
        em._fit_v134({"spare": True})
    monkeypatch.setattr(em, "has_v134", lambda: True)
    assert em._fit_v134({"spare": True}) == {"spare": True}


def test_the_staff_form_has_the_spare_tick_for_drivers_only():
    from pathlib import Path
    root = Path(__file__).resolve().parent.parent
    page = (root / "static" / "index.html").read_text(encoding="utf-8")
    js = (root / "static" / "employees.js").read_text(encoding="utf-8")
    assert 'id="emdSpareRow" hidden' in page and 'id="emdSpare" type="checkbox"> สแปร์<' in page
    for needle in ("function empSpareRow()", 'spare: $("emdSpare").checked', "empPosText(e)", '$("emdSpare").checked = !!(e && e.spare)'):
        assert needle in js, needle
    assert "alter table employees add column if not exists spare boolean not null default false;" in (root / "schema_v134.sql").read_text(encoding="utf-8")
