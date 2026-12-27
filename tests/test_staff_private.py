"""The ID-card number of an employee (owner, 27 Dec 2026: "nice to have"): kept apart from the staff list (employee_private), read one
person at a time by whoever may open พนักงาน, hidden until แสดง, never in a list, a print or an export.

Fakes only: supabase is a dict in memory."""
import re
from pathlib import Path

import pytest

from app import backup, employees, staff_private, supabase
from tests.test_inbox_hr import DB, uid

APP = Path(staff_private.__file__).resolve().parent
ROOT = APP.parent


@pytest.fixture
def db(monkeypatch):
    d = DB(employees=[{"id": uid(1), "code": "SB-PD054", "full_name": "สมพล กลิ่นสุคนธ์", "branch": "สระบุรี", "status": "active"}], employee_private=[])
    for name in ("select", "select_all", "insert", "update", "delete"):
        monkeypatch.setattr(supabase, name, getattr(d, name))
    monkeypatch.setattr(supabase, "configured", lambda: True)
    monkeypatch.setitem(employees._probe, "at", 1e18)
    monkeypatch.setitem(employees._probe, "ok", True)
    return d


def test_the_number_is_kept_once_and_shown_only_when_asked(db):
    assert staff_private.view(uid(1)) == {"has": False, "id_card": None}
    assert staff_private.save(uid(1), {"id_card": "1-2345-67890-12-3"}) == {"has": True, "id_card": None}
    assert staff_private.view(uid(1)) == {"has": True, "id_card": None}                     # the page opens without it ...
    assert staff_private.view(uid(1), show=True) == {"has": True, "id_card": "1234567890123"}  # ... แสดง asks for it
    staff_private.save(uid(1), {"id_card": "3 4567 89012 34 5"})
    assert [r["id_card"] for r in db.t["employee_private"]] == ["3456789012345"]             # one row a person
    assert staff_private.have([uid(1), uid(2)]) == {uid(1)}
    assert staff_private.save(uid(1), {"id_card": ""}) == {"has": False, "id_card": None}    # emptied
    assert staff_private.have([uid(1)]) == set()


def test_a_number_that_is_not_13_digits_and_a_person_who_is_not_there_are_refused(db):
    with pytest.raises(employees.InvalidEmployee, match="13 หลัก"):
        staff_private.save(uid(1), {"id_card": "12345"})
    with pytest.raises(employees.NotFound):
        staff_private.save(uid(9), {"id_card": "1234567890123"})
    with pytest.raises(employees.NotFound):
        staff_private.view(uid(9), show=True)
    assert db.t["employee_private"] == []


def test_a_table_that_is_not_there_yet_says_nothing(db, monkeypatch):
    def gone(*a, **k):
        raise supabase.SupabaseError("relation employee_private does not exist")
    monkeypatch.setattr(supabase, "select_all", gone)
    monkeypatch.setattr(supabase, "select", lambda t, p=None: gone() if t == "employee_private" else db.select(t, p))
    assert staff_private.have([uid(1)]) is None
    assert staff_private.view(uid(1)) == {"has": False, "id_card": None, "unready": True}


def test_any_id_number_in_a_text_is_blanked():
    assert staff_private.hide("บัตร 1 2345 67890 12 3 โทร 0961234567") == f"บัตร {staff_private.HIDDEN} โทร 0961234567"
    assert staff_private.hide("เลขที่ 1-2345-67890-12-3.") == f"เลขที่ {staff_private.HIDDEN}."
    assert staff_private.hide("ยอด 12345678901234 บาท") == "ยอด 12345678901234 บาท"            # 14 digits: not an ID number


def test_only_this_module_reads_the_table_and_it_is_private_and_backed_up():
    for f in APP.rglob("*.py"):
        if f.name not in ("staff_private.py", "backup.py"):
            assert "employee_private" not in f.read_text(encoding="utf-8"), f.name
    sql = (ROOT / "schema_v143.sql").read_text(encoding="utf-8").lower()
    assert "create table if not exists employee_private" in sql and "alter table employee_private enable row level security" in sql
    assert re.search(r"references employees\s*\(id\) on delete cascade", sql) and "employee_private" in backup.TABLES
    for f in (ROOT / "static").glob("driver*.js"):                               # never in the drivers' phone app
        assert "id-card" not in f.read_text(encoding="utf-8"), f.name


def test_the_person_page_asks_for_the_number_only_on_show():
    js = (ROOT / "static" / "employees.js").read_text(encoding="utf-8")
    assert '/id-card${shown ? "?show=1" : ""}' in js and "renderEmployeeIdCard(e, false)" in js and "เลขบัตรประชาชน" in js
    main = (APP / "main.py").read_text(encoding="utf-8")
    assert '@app.get("/api/employees/{employee_id}/id-card")' in main and '@app.put("/api/employees/{employee_id}/id-card")' in main
