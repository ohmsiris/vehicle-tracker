import sys
import types
import uuid
from datetime import date, datetime, timedelta

import pytest

from app import attendance as at
from app import employees as em

TODAY = date(2026, 10, 27)
E1 = "11111111-1111-1111-1111-111111111111"
E2 = "22222222-2222-2222-2222-222222222222"
E3 = "33333333-3333-3333-3333-333333333333"


def dt(day, hhmm):
    return datetime.fromisoformat(f"{day}T{hhmm}:00")


def emp(eid, code, position="ผลิต", pay_group="company"):
    return {"id": eid, "code": code, "prefix": "นาย", "full_name": f"คน {code}", "position": position, "branch": "สระบุรี", "status": "active", "pay_group": pay_group}


# ------------------------------------------------------------------ pay months
def test_pay_months_run_from_the_26th_to_the_25th_and_are_named_by_the_25th():
    assert at.pay_month_of(date(2026, 8, 26)) == "2026-09" and at.pay_month_of(date(2026, 9, 25)) == "2026-09"
    assert at.pay_month_of(date(2026, 12, 26)) == "2027-01" and at.pay_month_of(date(2026, 1, 5)) == "2026-01"
    assert at.month_range("2026-09") == (date(2026, 8, 26), date(2026, 9, 25))
    assert at.month_range("2027-01") == (date(2026, 12, 26), date(2027, 1, 25))
    assert at.parse_month("2026-09") == "2026-09"
    with pytest.raises(at.InvalidAttendance):
        at.parse_month("2026-13")


# ------------------------------------------------------------------ pairing the scans
def test_a_day_shift_is_one_in_and_one_out():
    s = at.pair_shifts([dt("2026-09-01", "07:02"), dt("2026-09-01", "19:05")])
    assert len(s) == 1 and s[0]["out"] and at.minutes_of(s[0]) == 12 * 60 + 3


def test_a_night_shift_pairs_across_midnight_and_belongs_to_the_day_it_started():
    s = at.pair_shifts([dt("2026-09-01", "19:01"), dt("2026-09-02", "07:04"), dt("2026-09-02", "19:00"), dt("2026-09-03", "07:00")])
    assert [(x["in"].day, x["out"].day) for x in s] == [(1, 2), (2, 3)]


def test_a_seventeen_hour_day_is_one_shift_not_a_short_night_between_two_days():
    punches = [dt("2026-09-29", "03:49"), dt("2026-09-29", "21:29"), dt("2026-09-30", "03:43"), dt("2026-09-30", "21:07"), dt("2026-10-01", "03:42"), dt("2026-10-01", "20:44")]
    s = at.pair_shifts(punches, 9 * 60)
    assert [(x["in"].strftime("%d %H:%M"), x["out"].strftime("%d %H:%M")) for x in s] == [("29 03:49", "29 21:29"), ("30 03:43", "30 21:07"), ("01 03:42", "01 20:44")]


def test_the_same_scan_pressed_twice_counts_once():
    s = at.pair_shifts([dt("2026-09-01", "07:00"), dt("2026-09-01", "07:03"), dt("2026-09-01", "19:00")])
    assert len(s) == 1 and s[0]["in"].minute == 0


def test_a_lone_scan_is_a_single_scan_and_scans_too_far_apart_do_not_pair():
    s = at.pair_shifts([dt("2026-09-01", "07:00")])
    assert s == [{"in": dt("2026-09-01", "07:00"), "out": None}]
    far = at.pair_shifts([dt("2026-09-01", "07:00"), dt("2026-09-02", "07:00")])      # 24 hours apart
    assert [x["out"] for x in far] == [None, None]


def test_one_stray_evening_scan_does_not_drag_the_following_shifts_out_of_step():
    punches = [dt("2026-09-01", "03:58"), dt("2026-09-01", "16:32"), dt("2026-09-01", "20:00"),       # 20:00 is a stray scan
               dt("2026-09-02", "04:06"), dt("2026-09-02", "17:58"), dt("2026-09-03", "03:55"), dt("2026-09-03", "16:40")]
    s = at.pair_shifts(punches)
    pairs = [(x["in"].strftime("%d %H:%M"), x["out"].strftime("%d %H:%M") if x["out"] else None) for x in s]
    assert pairs == [("01 03:58", "01 16:32"), ("01 20:00", None), ("02 04:06", "02 17:58"), ("03 03:55", "03 16:40")]


# ------------------------------------------------------------------ what is flagged
def test_a_fixed_shift_is_short_when_more_than_ten_minutes_are_missing():
    ok = [{"in": dt("2026-09-01", "07:00"), "out": dt("2026-09-01", "18:50")}]           # 11:50 = exactly 10 short: fine
    short = [{"in": dt("2026-09-01", "07:00"), "out": dt("2026-09-01", "18:49")}]
    assert at.review_flag(ok, True) == "ok" and at.review_flag(short, True) == "short"
    assert at.review_flag(short, False) == "ok"                                           # free hours: never "short"
    assert at.review_flag(short, True, 9 * 60) == "ok"                          # Kaeng Khoi's shift is 9 hours
    assert at.review_flag([{"in": dt("2026-09-01", "07:00"), "out": None}], False) == "single"


# ------------------------------------------------------------------ the month
def month(punches, reviews=(), emps=None):
    emps = emps or {E1: emp(E1, "SB-FR001")}
    return at.build_month("2026-09", emps, punches, list(reviews))


def day_punches(*days, start="07:00", end="19:00"):
    return [t for d in days for t in (dt(d, start), dt(d, end))]


def test_the_first_three_single_scans_get_a_suggestion_and_the_fourth_does_not():
    singles = [dt(f"2026-09-{d:02d}", "07:00") for d in (2, 4, 6, 8)]
    out = month({E1: singles + day_punches("2026-09-10")})
    days = out["people"][0]["days"]
    assert [d["flag"] for d in days] == ["single"] * 4 + ["ok"]
    assert [d["suggest"] for d in days] == ["half", "half", "half", None, None]
    assert [d["single_no"] for d in days] == [1, 2, 3, 4, None]
    assert out["totals"]["single"] == 4 and out["totals"]["open"] == 4 and out["totals"]["suggested"] == 3


def test_a_decision_closes_the_day_and_is_counted():
    rv = [{"employee_id": E1, "work_date": "2026-09-02", "decision": "full_penalty", "deduct_amount": 300, "note": "x", "manual": False}]
    out = month({E1: [dt("2026-09-02", "07:00"), dt("2026-09-04", "07:00")]}, rv)
    p = out["people"][0]
    assert p["counts"]["open"] == 1 and p["counts"]["decided"] == 1 and p["deduct"] == 300.0
    assert p["days"][0]["review"]["label"] == "ค่าแรงเต็ม + ใบเตือน + หักเงิน" and p["days"][0]["suggest"] == "half"


def test_only_the_days_of_the_pay_month_are_shown_and_a_night_shift_counts_on_its_start_day():
    punches = [dt("2026-08-25", "19:00"), dt("2026-08-26", "07:00"),               # started the day before the period: not in it
               dt("2026-09-25", "19:00"), dt("2026-09-26", "07:00"),               # starts on the 25th: in it, though it ends on the 26th
               dt("2026-09-26", "19:00"), dt("2026-09-27", "07:00")]               # starts on the 26th: next month
    days = month({E1: punches})["people"][0]["days"]
    assert [d["date"] for d in days] == ["2026-09-25"] and days[0]["shifts"][0]["next_day"] is True and days[0]["flag"] == "ok"


def test_a_short_fixed_shift_is_flagged_with_no_suggestion_and_free_roles_are_not():
    punches = [dt("2026-09-02", "07:00"), dt("2026-09-02", "16:00")]                  # 9 hours
    assert month({E1: punches})["people"][0]["days"][0]["flag"] == "short"
    assert month({E1: punches})["people"][0]["days"][0]["suggest"] is None
    kk = month({E1: punches}, emps={E1: {**emp(E1, "SB-KK001"), "branch": "แก่งคอย"}})                  # 9 hours is a full shift at Kaeng Khoi
    assert kk["people"][0]["days"][0]["flag"] == "ok" and kk["people"][0]["expected"] == 540
    free = month({E1: punches}, emps={E1: emp(E1, "SB-FR001", position="ช่าง")})
    assert free["people"][0]["days"][0]["flag"] == "ok" and free["totals"]["open"] == 0


def test_a_day_added_by_the_owner_without_a_scan_shows_up_and_hq_paid_people_do_not():
    rv = [{"employee_id": E1, "work_date": "2026-09-05", "decision": "approve", "deduct_amount": 0, "manual": True}]
    out = month({E1: day_punches("2026-09-02")}, rv)
    assert [(d["date"], d["flag"]) for d in out["people"][0]["days"]] == [("2026-09-02", "ok"), ("2026-09-05", "manual")]
    hq = month({E1: day_punches("2026-09-02")}, emps={E1: emp(E1, "SB-FR005", pay_group="hq")})
    assert hq["people"] == [] and hq["hq_skipped"] == 1


def test_two_shifts_on_one_day_are_one_day_with_two_shifts():
    out = month({E1: [dt("2026-09-02", "07:00"), dt("2026-09-02", "16:00"), dt("2026-09-02", "16:30"), dt("2026-09-03", "00:30")]})
    day = out["people"][0]["days"][0]
    assert len(day["shifts"]) == 2 and day["minutes"] == 9 * 60 + 8 * 60


# ------------------------------------------------------------------ a decision from the form
def test_a_decision_is_cleaned_and_bad_ones_are_refused_in_thai():
    v = at.clean_review({"employee_id": E1, "work_date": "2026-09-02", "decision": "full_penalty", "deduct_amount": "1,000", "note": " ขาดบ่อย "}, today=TODAY)
    assert v["deduct_amount"] == 1000.0 and v["note"] == "ขาดบ่อย" and v["manual"] is False
    assert at.clean_review({"employee_id": E1, "work_date": "2026-09-02", "decision": "half", "deduct_amount": 500}, today=TODAY)["deduct_amount"] == 0     # only a penalty deducts
    assert at.clean_review({"employee_id": E1, "work_date": "2026-09-02", "decision": ""}, today=TODAY)["decision"] == ""
    for data, frag in (({"employee_id": "x", "work_date": "2026-09-02"}, "ไม่พบพนักงาน"), ({"employee_id": E1, "work_date": "2569-09-02", "decision": "half"}, "วันที่"),
                       ({"employee_id": E1, "work_date": "2026-09-02", "decision": "zz"}, "เลือกการตัดสิน"),
                       ({"employee_id": E1, "work_date": "2026-09-02", "decision": "full_penalty", "deduct_amount": "-5"}, "ไม่ติดลบ"),
                       ({"employee_id": E1, "work_date": "2026-09-02", "decision": "full_penalty", "deduct_amount": "abc"}, "ไม่ถูกต้อง")):
        with pytest.raises(at.InvalidAttendance, match=frag):
            at.clean_review(data, today=TODAY)


# ------------------------------------------------------------------ reading the machine's file
class FakeSheet:
    def __init__(self, rows):
        self.rows = rows
        self.nrows = len(rows)
        self.ncols = max(len(r) for r in rows)

    def cell_value(self, r, c):
        row = self.rows[r]
        return row[c] if c < len(row) else ""


def fake_xlrd(monkeypatch, rows, names=(at.SHEET,)):
    sheet = FakeSheet(rows)
    book = types.SimpleNamespace(sheet_names=lambda: list(names), sheet_by_name=lambda n: sheet)
    monkeypatch.setitem(sys.modules, "xlrd", types.SimpleNamespace(open_workbook=lambda file_contents=None: book))


REPORT = [["รายงาน"] + [""] * 4, [""] * 5, ["ช่วงเวลา:", "", "2026-08-26 ~ 2026-08-30", "", ""], ["26.0", "27.0", "28.0", "29.0", "30.0"],
          ["ID:", "", "sb-fr001", "", "", "", "", "", "ชื่อ:", "", "สมชาย ใจดี"], ["07:0219:05", "", "19:00", "", "07:00"],
          ["ID:", "", "SB-ZZ999", "", "", "", "", "", "ชื่อ:", "", "คนไม่มี"], ["07:00", "", "", "", ""]]


def test_the_report_is_read_into_scans_per_person_and_day(monkeypatch):
    fake_xlrd(monkeypatch, REPORT)
    r = at.parse_report(b"x")
    assert (r["start"], r["end"]) == (date(2026, 8, 26), date(2026, 8, 30))
    assert [p["code"] for p in r["people"]] == ["SB-FR001", "SB-ZZ999"]
    assert r["people"][0]["name"] == "สมชาย ใจดี"
    assert r["people"][0]["punches"] == [dt("2026-08-26", "07:02"), dt("2026-08-26", "19:05"), dt("2026-08-28", "19:00"), dt("2026-08-30", "07:00")]


def test_a_file_that_is_not_the_machine_report_is_refused_in_thai(monkeypatch):
    fake_xlrd(monkeypatch, REPORT, names=("Sheet1",))
    with pytest.raises(at.InvalidAttendance, match="ไม่พบแผ่นงาน"):
        at.parse_report(b"x")
    fake_xlrd(monkeypatch, [["a"], ["b"]])
    with pytest.raises(at.InvalidAttendance, match="ช่วงวันที่"):
        at.parse_report(b"x")


# ------------------------------------------------------------------ the database
class Fake:
    def __init__(self):
        self.t = {"employees": [emp(E1, "SB-FR001")], "attendance_punches": [], "attendance_reviews": [], "attendance_uploads": [],
                  "employee_pay_rules": []}                     # read by apply_suggestions (a truck day keeps no half day: attendance_truck)

    def _eq(self, rows, params):
        eq = {k: v[3:] for k, v in (params or {}).items() if isinstance(v, str) and v.startswith("eq.")}
        return [r for r in rows if all(str(r.get(k)) == v for k, v in eq.items())]

    def select(self, table, params=None):
        return [dict(r) for r in self._eq(self.t[table], params)]

    select_all = select

    def insert(self, table, rows, on_conflict=None, ignore_duplicates=False):
        out = []
        for r in rows:
            keys = on_conflict.split(",") if on_conflict else []
            hit = next((x for x in self.t[table] if keys and all(x.get(k) == r.get(k) for k in keys)), None)
            if hit:
                if not ignore_duplicates:
                    hit.update(r)
                    out.append(dict(hit))
                continue
            row = {"id": str(uuid.uuid4()), **r}
            self.t[table].append(row)
            out.append(dict(row))
        return out

    def delete(self, table, match):
        for r in self._eq(self.t[table], match):
            self.t[table].remove(r)


@pytest.fixture
def db(monkeypatch):
    d = Fake()
    for name in ("select", "select_all", "insert", "delete"):
        monkeypatch.setattr(at.supabase, name, getattr(d, name))
    monkeypatch.setattr(at, "has_v26", lambda: True)
    monkeypatch.setattr(em, "has_v21", lambda: True)
    monkeypatch.setattr(em, "today_th", lambda: TODAY)
    monkeypatch.setattr(em, "_get", lambda i: next(r for r in d.t["employees"] if r["id"] == i))
    return d


def test_uploading_a_report_adds_its_scans_once_and_names_the_people_it_skipped(db, monkeypatch):
    fake_xlrd(monkeypatch, REPORT)
    r = at.import_report(b"x", "1_report (8).xls")
    assert r["people"] == 1 and r["punches_read"] == 4 and r["punches_added"] == 4 and r["unknown"] == ["SB-ZZ999 คนไม่มี"] and r["month"] == "2026-09"
    again = at.import_report(b"x", "1_report (8).xls")
    assert again["punches_added"] == 0 and len(db.t["attendance_punches"]) == 4 and len(db.t["attendance_uploads"]) == 2


def test_a_decision_is_saved_replaced_and_taken_back(db):
    base = {"employee_id": E1, "work_date": "2026-09-02"}
    assert at.set_review({**base, "decision": "half"})["review"]["decision"] == "half"
    assert at.set_review({**base, "decision": "full_penalty", "deduct_amount": 300})["review"]["deduct_amount"] == 300.0
    assert len(db.t["attendance_reviews"]) == 1 and db.t["attendance_reviews"][0]["decision"] == "full_penalty"
    assert at.set_review({**base, "decision": ""}) == {"review": None} and db.t["attendance_reviews"] == []


def test_a_day_added_by_hand_answers_with_that_person_read_alone(db, monkeypatch):
    """Owner, 29 Dec 2026: "why เพิ่ม เต็มวัน button is so slow" -- the page read the whole month again after it (about 40 reads of the
    database, 3 to 4 seconds). The answer now carries that one person as build_month gives him, read for him alone; a plain decision
    carries nobody (the page has his day already)."""
    asked = []
    real = db.select

    def select(table, params=None):
        asked.append((table, dict(params or {})))
        return real(table, params)
    monkeypatch.setattr(at.supabase, "select", select)
    monkeypatch.setattr(at.supabase, "select_all", lambda table, params, **kw: select(table, params))
    db.t["line_people"] = []
    db.t["employees"].append(emp(E2, "SB-FR002"))
    db.t["attendance_punches"] = [{"employee_id": e, "punched_at": f"2026-09-02T{t}:00"} for e in (E1, E2) for t in ("07:00", "19:05")]
    add = {"employee_id": E1, "work_date": "2026-09-05", "decision": "approve", "manual": True}
    assert "person" not in at.set_review(add)                                    # only when the page asks for him
    del asked[:]
    got = at.set_review({**add, "with_person": True})
    person = got["person"]
    whole = at.build_month("2026-09", {E1: emp(E1, "SB-FR001")}, {E1: [dt("2026-09-02", "07:00"), dt("2026-09-02", "19:05")]},
                           [dict(r) for r in db.t["attendance_reviews"]])["people"][0]
    whole.pop("edge_starts")
    assert person == whole and [(d["date"], d["flag"]) for d in person["days"]] == [("2026-09-02", "ok"), ("2026-09-05", "manual")]
    assert got["review"]["decision"] == "approve" and person["days"][1]["review"] == got["review"]
    scans = [params for table, params in asked if table == "attendance_punches"]
    assert scans and all(params.get("employee_id") == f"eq.{E1}" or params.get("limit") == "1" for params in scans)       # never everyone's scans
    assert "person" not in at.set_review({"employee_id": E1, "work_date": "2026-09-02", "decision": "half", "with_person": True})


def test_a_day_added_by_hand_is_saved_even_when_reading_him_again_fails(db, monkeypatch):
    def boom(*a, **k):
        raise at.supabase.SupabaseError("HTTP 500")
    monkeypatch.setattr(at, "load_person", boom)
    got = at.set_review({"employee_id": E1, "work_date": "2026-09-05", "decision": "half", "manual": True, "with_person": True})
    assert set(got) == {"review"} and got["review"]["decision"] == "half" and len(db.t["attendance_reviews"]) == 1     # the page reads the month itself


def test_a_schema_that_is_there_is_never_asked_about_again(monkeypatch):
    """Each of these questions is a read of the database before the real work (four of them every 30 seconds on a decision): a yes
    stays yes -- a schema file is never taken back; a no is asked again after 30 seconds, as before."""
    asked = []
    monkeypatch.setattr(at.supabase, "select", lambda table, params=None: asked.append(table) or [])
    clock = {"now": 1000.0}
    monkeypatch.setattr(at.time, "time", lambda: clock["now"])
    for probe, fn, n in ((at._probe, at.has_v26, 3), (at._probe27, at.has_v27, 1), (em._probe, em.has_v21, 1)):
        monkeypatch.setitem(probe, "at", 0.0)
        monkeypatch.setitem(probe, "ok", False)
        del asked[:]
        assert fn() is True and len(asked) == n
        clock["now"] += 3600
        assert fn() is True and len(asked) == n

    def boom(table, params=None):
        asked.append(table)
        raise at.supabase.SupabaseError("HTTP 404")
    monkeypatch.setattr(at.supabase, "select", boom)
    monkeypatch.setitem(at._probe27, "at", 0.0)
    monkeypatch.setitem(at._probe27, "ok", False)
    del asked[:]
    assert at.has_v27() is False and at.has_v27() is False and len(asked) == 1
    clock["now"] += 31
    assert at.has_v27() is False and len(asked) == 2


def test_applying_the_suggestions_decides_only_the_open_ones(db, monkeypatch):
    punches = {E1: [dt(f"2026-09-{d:02d}", "07:00") for d in (2, 4, 6, 8)]}
    reviews = [{"employee_id": E1, "work_date": "2026-09-02", "decision": "unpaid", "deduct_amount": 0, "manual": False}]
    monkeypatch.setattr(at, "_load_month", lambda m: at.build_month(m, {E1: emp(E1, "SB-FR001")}, punches, reviews))
    assert at.apply_suggestions("2026-09") == {"applied": 2}                      # single scans no. 2 and 3 are open and suggested; no. 1 already has a decision, no. 4 has no suggestion
    rows = {r["work_date"]: r["decision"] for r in db.t["attendance_reviews"]}
    assert rows == {"2026-09-04": "half", "2026-09-06": "half"}                  # the earlier "unpaid" lives in the real table, not this fake


def test_applying_the_suggestions_of_one_branch_leaves_the_other_alone(db, monkeypatch):
    """Owner, 29 Dec 2026: the page shows one branch at a time; its button says that branch's count and decides that branch's days only."""
    days = [dt(f"2026-09-{d:02d}", "07:00") for d in (2, 4, 6)]
    people = {E1: emp(E1, "SB-FR001"), E2: {**emp(E2, "SB-KK001"), "branch": "แก่งคอย"}}
    monkeypatch.setattr(at, "_load_month", lambda m: at.build_month(m, people, {E1: days, E2: days}, [dict(r) for r in db.t["attendance_reviews"]]))
    assert at.apply_suggestions("2026-09", "แก่งคอย") == {"applied": 3}
    assert {r["employee_id"] for r in db.t["attendance_reviews"]} == {E2}
    assert at.apply_suggestions("2026-09", "ลพบุรี") == {"applied": 0}             # a branch nobody is in: nothing, never everyone
    assert at.apply_suggestions("2026-09") == {"applied": 3}                       # no branch named: everyone still open, as before
    assert {r["employee_id"] for r in db.t["attendance_reviews"]} == {E1, E2} and len(db.t["attendance_reviews"]) == 6


def test_the_schema_is_missing_message_and_the_employee_lock(db, monkeypatch):
    monkeypatch.setattr(at, "has_v26", lambda: False)
    assert at.get_month("2026-09") == {"ready": False}
    with pytest.raises(at.InvalidAttendance, match="schema_v26"):
        at.set_review({"employee_id": E1, "work_date": "2026-09-02", "decision": "half"})
    assert ("attendance_punches", "employee_id") in em.REFERENCED_BY and ("attendance_reviews", "employee_id") in em.REFERENCED_BY


# ------------------------------------------------------------------ the worker's own shift time, and overtime
def kk(eid=E1, code="SB-KK001", position="ผลิต", **extra):
    return {**emp(eid, code, position=position), "branch": "แก่งคอย", **extra}


def test_a_clock_time_and_a_shift_length_are_read_past_midnight_too():
    assert at.parse_clock("08:00") == 480 and at.parse_clock("08:00:00") == 480 and at.parse_clock("") is None and at.parse_clock(None) is None
    assert at.clock_text(at.parse_clock("8:05")) == "08:05"
    assert at.schedule_minutes("08:00", "17:00") == 540 and at.schedule_minutes("20:00", "08:00") == 720
    assert at.schedule_minutes("08:00", "") is None and at.schedule_minutes("08:00", "08:00") is None
    for bad in ("25:00", "8", "ab", "12:61"):
        with pytest.raises(at.InvalidAttendance, match="เวลาไม่ถูกต้อง"):
            at.parse_clock(bad)


def test_a_workers_own_shift_time_replaces_the_default_for_him_only():
    nine = [dt("2026-09-02", "08:00"), dt("2026-09-02", "17:00")]
    sar = {E1: emp(E1, "SB-FR001")}                                                    # Saraburi ผลิต: 12 h by default, so 9 h is short
    assert month({E1: nine}, emps=sar)["people"][0]["days"][0]["flag"] == "short"
    own = {E1: {**emp(E1, "SB-FR001"), "shift_start": "08:00:00", "shift_end": "17:00:00"}}
    p = month({E1: nine}, emps=own)["people"][0]
    assert p["days"][0]["flag"] == "ok" and p["expected"] == 540 and p["schedule"] == {"start": "08:00", "end": "17:00"}
    free = {E1: {**emp(E1, "SB-FR001", position="ช่าง"), "shift_start": "08:00", "shift_end": "17:00"}}      # a free-hours role with a set time is checked against it
    assert month({E1: [dt("2026-09-02", "08:00"), dt("2026-09-02", "14:00")]}, emps=free)["people"][0]["days"][0]["flag"] == "short"


def test_kaeng_khoi_ผลิต_work_past_the_nine_hour_shift_is_overtime():
    punches = [dt("2026-09-02", "08:00"), dt("2026-09-02", "17:05"),            # 9:05: within the 10 minute grace, no OT
               dt("2026-09-03", "08:00"), dt("2026-09-03", "20:10"),            # 12:10: 3:10 of OT
               dt("2026-09-04", "08:00"), dt("2026-09-04", "16:55")]            # 8:55: not short, no OT
    p = month({E1: punches}, emps={E1: kk()})["people"][0]
    assert [d["flag"] for d in p["days"]] == ["ok", "ok", "ok"] and [d["ot_minutes"] for d in p["days"]] == [0, 190, 0]
    assert p["counts"]["ot_minutes"] == 190 and p["ot_applies"] is True
    out = month({E1: punches}, emps={E1: kk()})
    assert out["totals"]["ot_minutes"] == 190
    other = month({E1: punches}, emps={E1: emp(E1, "SB-FR001")})["people"][0]      # Saraburi has no OT
    assert other["ot_applies"] is False and other["counts"]["ot_minutes"] == 0
    wash = month({E1: punches}, emps={E1: kk(position="ล้างกระสอบ")})["people"][0]  # only ผลิต at Kaeng Khoi
    assert wash["counts"]["ot_minutes"] == 0


def test_the_settings_list_and_save_a_workers_shift_time(db, monkeypatch):
    def update(table, match, values):
        rows = db._eq(db.t[table], match)
        for r in rows:
            r.update(values)
        return rows
    monkeypatch.setattr(at.supabase, "update", update)
    monkeypatch.setattr(at, "has_v27", lambda: True)
    db.t["employees"].append({**kk(E2, "SB-KK002"), "pay_group": "hq"})
    first = at.list_schedules()
    assert [p["code"] for p in first["people"]] == ["SB-FR001"] and first["people"][0]["default_minutes"] == 720 and first["people"][0]["start"] is None     # HQ-paid are left out
    out = at.set_schedule({"employee_id": E1, "start": "08:00", "end": "17:00"})
    assert out == {"employee_id": E1, "start": "08:00", "end": "17:00", "minutes": 540}
    assert at.list_schedules()["people"][0]["minutes"] == 540
    assert at.set_schedule({"employee_id": E1, "start": "", "end": ""})["minutes"] is None and db.t["employees"][0]["shift_start"] is None
    for data, frag in (({"employee_id": E1, "start": "08:00", "end": ""}, "ให้ครบทั้งสองช่อง"), ({"employee_id": E1, "start": "08:00", "end": "08:00"}, "ไม่เป็นเวลาเดียวกัน"),
                       ({"employee_id": "x", "start": "", "end": ""}, "ไม่พบพนักงาน"), ({"employee_id": E1, "start": "99:00", "end": "17:00"}, "เวลาไม่ถูกต้อง")):
        with pytest.raises(at.InvalidAttendance, match=frag):
            at.set_schedule(data)
    monkeypatch.setattr(at, "has_v27", lambda: False)
    with pytest.raises(at.InvalidAttendance, match="schema_v27"):
        at.set_schedule({"employee_id": E1, "start": "08:00", "end": "17:00"})


def test_เด็กรถ_and_drivers_have_free_hours_no_shift_time_no_ot(db, monkeypatch):
    assert at.is_free_hours("เด็กรถ") and at.is_free_hours("พนักงานขับรถสาย") and at.is_free_hours("พนักงานขับรถหน้าโรง") and not at.is_free_hours("ผลิต")
    punches = [dt("2026-09-02", "03:00"), dt("2026-09-02", "20:00")]
    boy = {E1: {**kk(position="เด็กรถ"), "shift_start": "08:00", "shift_end": "17:00"}}      # a stored time is ignored for them
    p = month({E1: punches}, emps=boy)["people"][0]
    assert p["free"] is True and p["schedule"] is None and p["days"][0]["flag"] == "ok" and p["days"][0]["ot_minutes"] == 0
    monkeypatch.setattr(at, "has_v27", lambda: True)
    db.t["employees"][0]["position"] = "เด็กรถ"
    assert at.list_schedules()["people"] == []                                                # not offered in the settings list
    with pytest.raises(at.InvalidAttendance, match="ตั้งเวลากะไม่ได้"):
        at.set_schedule({"employee_id": E1, "start": "08:00", "end": "17:00"})


# ---- one missed scan must not flip a day worker into nights (owner, 27 Nov 2026: ประดิษฐ์ / สุทธิสาร, หน้าโรง drivers who start ~04:30)
def _days_404_1720(first, n, skip_in=()):
    from datetime import datetime, timedelta
    out = []
    for i in range(n):
        d = datetime.fromisoformat(first) + timedelta(days=i)
        if i not in skip_in:
            out.append(d.replace(hour=4, minute=40))
        out.append(d.replace(hour=17, minute=20))
    return out


def test_with_a_usual_start_a_missed_morning_scan_stays_a_missed_scan():
    punches = _days_404_1720("2026-11-01", 10, skip_in={3})                 # 4 Nov: no morning scan
    old = at.pair_shifts(punches, 9 * 60)
    assert any(s["in"].hour == 17 and s["out"] for s in old)                  # without it the month flips to evening -> morning
    new = at.pair_shifts(punches, 9 * 60, usual_start=4 * 60 + 40)
    assert [s for s in new if not s["out"]] == [{"in": punches[6], "out": None}]          # only the 4th's 17:20 is alone
    assert all(s["in"].hour == 4 for s in new if s["out"])                    # every other shift starts at 04:40


def test_the_usual_start_is_learned_only_when_steady():
    assert at.usual_start_of(_days_404_1720("2026-10-01", 12), 9 * 60) == 4 * 60 + 40
    assert at.usual_start_of(_days_404_1720("2026-10-01", 5), 9 * 60) is None          # too few shifts to tell
    mixed = _days_404_1720("2026-10-01", 6) + [p.replace(day=p.day + 10, hour=(p.hour + 9) % 24) for p in _days_404_1720("2026-10-01", 6)]
    assert at.usual_start_of(sorted(mixed), 9 * 60) is None                   # days and nights mixed: the old rule stays
    assert at.ROLE_START.get(("สระบุรี", "พนักงานขับรถหน้าโรง")) == 300 and ("แก่งคอย", "พนักงานขับรถหน้าโรง") not in at.ROLE_START


def test_the_usual_start_is_used_only_when_it_leaves_no_more_scans_alone():
    from datetime import datetime, timedelta
    flip = _days_404_1720("2026-11-01", 10, skip_in={3})
    assert all(s["in"].hour == 4 for s in at.pair_month(flip, 9 * 60, 4 * 60 + 40) if s["out"])          # the flip is fixed
    extra = []                                                                                           # in 04:40, out 15:00, extra scan 15:40
    for i in range(10):
        d = datetime(2026, 11, 1) + timedelta(days=i)
        extra += [d.replace(hour=4, minute=40), d.replace(hour=15)] + ([d.replace(hour=15, minute=40)] if i in (2, 6) else [])
    s = at.pair_month(extra, 9 * 60, 6 * 60)                     # the extra scan is read inside the shift: nothing alone, nothing flipped
    assert all(x["out"] and x["in"].hour == 4 for x in s) and sum(1 for x in s if x.get("extra")) == 2


def test_office_clerks_of_both_branches_start_about_eight():
    assert at.role_start("สระบุรี", "เสมียนออฟฟิศ") == 8 * 60 and at.role_start("แก่งคอย", "เสมียน") == 8 * 60
    assert at.role_start("สระบุรี", "พนักงานขับรถหน้าโรง") == 5 * 60 and at.role_start("แก่งคอย", "ผลิต") is None


def test_the_workers_own_shift_time_decides_days_or_nights():
    # 07:50 / 20:05 every day; on the 27th only the morning scan (ปิ๊ปาย, 26 Oct 2026). With nothing earlier the first day reads as 20:05 -> 07:50.
    punches = [dt("2026-08-26", "07:42"), dt("2026-08-26", "20:37"), dt("2026-08-27", "07:56")] + day_punches("2026-08-28", "2026-08-29", "2026-08-30", start="07:50", end="20:05")
    plain = month({E1: punches})["people"][0]["days"]
    assert plain[0]["shifts"][1] == {"in": "20:37", "out": "07:56", "next_day": True, "minutes": 679}
    own = dict(emp(E1, "SB-FR025"), shift_start="08:00", shift_end="20:00")
    days = month({E1: punches}, emps={E1: own})["people"][0]["days"]
    assert [(d["date"][5:], d["flag"]) for d in days][:2] == [("08-26", "ok"), ("08-27", "single")]
    assert days[0]["shifts"] == [{"in": "07:42", "out": "20:37", "next_day": False, "minutes": 775}]


def _crew_change(days_first=6, nights=5):
    """08:00 - 20:00 for some days, a day off, then 20:00 - 08:00 nights (moved to the night crew part way through the month)."""
    out, d = [], datetime(2026, 11, 1)
    for i in range(days_first):
        out += [d + timedelta(days=i, hours=8), d + timedelta(days=i, hours=20)]
    first_night = d + timedelta(days=days_first + 1, hours=20)
    for i in range(nights):
        out += [first_night + timedelta(days=i), first_night + timedelta(days=i, hours=12)]
    return out


def test_a_move_onto_the_stored_crew_reads_as_one():
    punches = _crew_change()                            # days, a day off, then nights: the roster (stored) says nights now
    s = at.pair_shifts(punches, 12 * 60, usual_start=20 * 60)
    assert all(x["out"] for x in s)
    assert [x["in"].hour for x in s] == [8] * 6 + [20] * 5


def test_a_week_away_from_the_stored_crew_is_two_missed_scans():
    # โซอู, day roster, 8 - 16 Nov 2026: 19:59 only on the 9th, 07:5x / 20:xx on the 10th - 14th, 07:51 only on the 15th. The owner: day shift.
    punches = day_punches(*[f"2026-11-0{i}" for i in range(1, 9)], start="07:50", end="20:11") + [dt("2026-11-09", "19:59")]
    for d in ("2026-11-10", "2026-11-11", "2026-11-12", "2026-11-13", "2026-11-14"):
        punches += [dt(d, "07:51"), dt(d, "20:05")]
    punches += [dt("2026-11-15", "07:51"), dt("2026-11-16", "07:58"), dt("2026-11-16", "20:08")]
    s = at.pair_shifts(punches, 12 * 60, usual_start=8 * 60)
    assert [x["in"].strftime("%d %H:%M") for x in s if not x["out"]] == ["09 19:59", "15 07:51"]
    assert all(x["in"].hour == 7 for x in s if x["out"])


def test_one_missed_scan_still_does_not_turn_a_12_hour_month_around():
    punches = _crew_change(days_first=10, nights=0)
    del punches[7]                                                         # the 4th: no OUT
    s = at.pair_month(punches, 12 * 60, 8 * 60)
    assert [x["in"].hour for x in s if x["out"]] == [8] * 9 and sum(1 for x in s if not x["out"]) == 1


def test_a_shift_that_is_not_12_hours_never_changes_crew():
    punches = _days_404_1720("2026-11-01", 10, skip_in={3})
    assert all(s["in"].hour == 4 for s in at.pair_shifts(punches, 9 * 60, usual_start=4 * 60 + 40) if s["out"])


def test_saraburi_mechanics_come_in_in_the_morning_and_leave_whenever():
    # จรูญ, 5 - 7 Nov 2026: plain pairing reads 23:42 -> 09:36 nights; the owner: ช่าง come in at 08 - 10 and leave whenever the work is done
    punches = [dt("2026-09-05", "06:19"), dt("2026-09-05", "23:42"), dt("2026-09-06", "09:36"), dt("2026-09-06", "22:31"),
               dt("2026-09-07", "10:21"), dt("2026-09-07", "21:22"), dt("2026-09-08", "10:54")]
    plain = month({E1: punches})["people"][0]["days"]
    assert plain[0]["shifts"][1]["in"] == "23:42"
    days = month({E1: punches}, emps={E1: emp(E1, "SB-FR001", position="ช่าง")})["people"][0]["days"]
    assert [[(s["in"], s["out"]) for s in d["shifts"]] for d in days] == [[("06:19", "23:42")], [("09:36", "22:31")], [("10:21", "21:22")], [("10:54", None)]]
    assert at.MORNING_IN.get(("แก่งคอย", "ช่าง")) is None


def test_an_extra_scan_inside_a_shift_does_not_turn_the_month_around():
    # ทู, 4 - 8 Nov 2026: midnight to noon, scanned in about 23:30; an extra 09:05 scan on the 5th read the rest of the month as 12:00 -> 23:30
    days = ["2026-11-04", "2026-11-05", "2026-11-06", "2026-11-07"]
    punches = [dt("2026-11-03", "23:26"), dt("2026-11-04", "09:05"), dt("2026-11-04", "12:13")]
    for d in days:
        punches += [dt(d, "23:32"), datetime.fromisoformat(f"{d}T12:00:00") + timedelta(days=1)]
    s = at.pair_shifts(punches, 12 * 60, usual_start=at.near_start(punches, 0))
    assert [(x["in"].strftime("%H:%M"), x["out"].strftime("%H:%M")) for x in s] == [("23:26", "12:13")] + [("23:32", "12:00")] * 4
    assert s[0]["extra"] == dt("2026-11-04", "09:05")
    assert at.near_start(punches, 0) == 23 * 60 + 32 and at.near_start(punches, 23 * 60 + 45) == 23 * 60 + 45     # a few minutes off: kept


def test_the_timed_readings_last_scan_alone_is_not_held_against_it():
    punches = [dt("2026-11-01", "23:30"), dt("2026-11-02", "12:00"), dt("2026-11-02", "23:30"), dt("2026-11-03", "12:00"), dt("2026-11-03", "23:30")]
    assert at.pair_month(punches, 12 * 60, 23 * 60 + 30)[0]["in"].hour == 23            # the plain reading (12:00 -> 23:30) leaves none alone


def test_a_day_only_a_little_short_is_still_flagged_but_marked_minor():
    punches = day_punches("2026-09-01", start="08:00", end="19:45") + day_punches("2026-09-02", start="08:00", end="19:30")
    days = month({E1: punches})["people"][0]
    assert [(d["flag"], d["minor"]) for d in days["days"]] == [("short", True), ("short", False)]        # 15 min short / 30 min short
    assert days["counts"]["short"] == 2 and days["counts"]["minor"] == 1 and days["counts"]["open"] == 2


def test_the_midnight_crew_scanning_in_before_midnight_counts_for_the_next_day():
    # owner, 27 Nov 2026: 00:00 - 12:00 crew, in at 23:55 -> it read as a second shift ("2 กะ") on the day before
    assert at.work_day(dt("2026-11-03", "23:55"), 0) == date(2026, 11, 4)
    assert at.work_day(dt("2026-11-03", "00:10"), 0) == date(2026, 11, 3)
    assert at.work_day(dt("2026-11-03", "07:54"), 20 * 60) == date(2026, 11, 3)          # the other crew's start stays on its own date
    own = dict(emp(E1, "SB-FR037"), shift_start="00:00", shift_end="12:00")
    punches = [dt("2026-09-01", "00:00"), dt("2026-09-01", "12:01"), dt("2026-09-01", "23:55"), dt("2026-09-02", "12:09")]
    days = month({E1: punches}, emps={E1: own})["people"][0]["days"]
    assert [(d["date"], len(d["shifts"]), d["double"]) for d in days] == [("2026-09-01", 1, False), ("2026-09-02", 1, False)]


def test_the_exit_of_the_shift_before_the_month_is_not_a_day_of_it():
    # สำเนา, 15:00 - 00:00: 00:05 on 26 Oct is the 25 Oct shift's exit (its IN is in the earlier file)
    own = dict(emp(E1, "SB-FR008", position="หัวหน้างาน"), shift_start="15:00", shift_end="00:00")
    punches = [dt("2026-08-26", "00:05"), dt("2026-08-26", "14:43"), dt("2026-08-27", "00:33"), dt("2026-08-27", "14:47"), dt("2026-08-28", "00:12")]
    days = month({E1: punches}, emps={E1: own})["people"][0]["days"]
    assert [(d["date"], d["flag"]) for d in days] == [("2026-08-26", "ok"), ("2026-08-27", "ok")]


def test_a_double_shift_is_marked():
    own = dict(emp(E1, "SB-FR009", position="หัวหน้างาน"), shift_start="23:00", shift_end="08:00")
    punches = [dt("2026-09-01", "22:54"), dt("2026-09-02", "14:50"), dt("2026-09-02", "22:58"), dt("2026-09-03", "08:01")]
    days = month({E1: punches}, emps={E1: own})["people"][0]
    assert [d["double"] for d in days["days"]] == [True, False] and days["counts"]["double"] == 1


def test_saraburi_truck_helpers_start_in_the_early_morning():
    # ชาย, 26 - 28 Oct 2026: 04:49 - 21:01 every day read as 21:01 -> 04:49 nights (7.5 h is nearer 9 h than 16 h)
    assert at.role_start("สระบุรี", "เด็กรถ") == 5 * 60
    punches = [dt("2026-09-01", "04:49"), dt("2026-09-01", "21:01"), dt("2026-09-02", "04:49"), dt("2026-09-02", "20:55"), dt("2026-09-03", "04:48"), dt("2026-09-03", "22:11")]
    days = month({E1: punches}, emps={E1: emp(E1, "SB-FR055", position="เด็กรถ")})["people"][0]["days"]
    assert [[(s["in"], s["out"]) for s in d["shifts"]] for d in days] == [[("04:49", "21:01")], [("04:49", "20:55")], [("04:48", "22:11")]]


def test_a_night_workers_last_scan_is_the_start_of_a_shift_not_the_out_of_the_morning_before():
    """Owner, 29 Nov 2026 (SB-FR009, nights 23:00 - 08:00): 08:05 on the 25th (the exit of the 24th's night, its IN missed) and 23:01 on
    the 25th (the start of the 25th's night, its OUT in December's file) were one 15-hour shift read as ควบกะ. Now: 24/11 a single, 25/11 a
    single -- each its own day."""
    from datetime import datetime, timedelta, date
    stamps = []
    d = date(2026, 10, 25)
    while d < date(2026, 11, 24):
        stamps += [datetime.combine(d, datetime.min.time()) + timedelta(hours=23, minutes=2), datetime.combine(d + timedelta(days=1), datetime.min.time()) + timedelta(hours=8, minutes=3)]
        d += timedelta(days=1)
    stamps += [datetime(2026, 11, 25, 8, 5), datetime(2026, 11, 25, 23, 1)]
    worker = {**emp(E1, "SB-FR009"), "shift_start": "23:00", "shift_end": "08:00"}
    got = at.build_month("2026-11", {E1: worker}, {E1: sorted(stamps)}, [])["people"][0]
    days = {x["date"]: x for x in got["days"]}
    assert days["2026-11-24"]["flag"] == "single" and days["2026-11-24"]["shifts"][0]["in"] == "08:05"
    assert days["2026-11-25"]["flag"] == "single" and days["2026-11-25"]["shifts"][0]["in"] == "23:01" and not days["2026-11-25"]["double"]
    assert days["2026-11-23"]["flag"] == "ok"
    # a 12-hour crew's normal night (19:00 - 07:00) at the file's end is a shift, not split
    m = [datetime(2026, 11, 24, 19, 0), datetime(2026, 11, 25, 7, 0)]
    assert at.split_last_start(at.pair_shifts(m, 720), 7 * 60, 720) == at.pair_shifts(m, 720)


# ------------------------------------------------------------------ HQ's November payroll against the app (owner, 30 Nov 2026)
def _nights(first, last, start_hm, end_hm, off=()):
    """A night crew's scans: in at start_hm on each work day (or the evening before, for a start after 12:00 on the clock that
    belongs to the next day), out at end_hm the next morning; `off` = work days with no shift."""
    out, d = [], first
    sh, sm = map(int, start_hm.split(":"))
    eh, em_ = map(int, end_hm.split(":"))
    while d <= last:
        if d not in off:
            base = datetime.combine(d, datetime.min.time())
            out += [base + timedelta(hours=sh, minutes=sm), base + timedelta(days=1, hours=eh, minutes=em_)]
        d += timedelta(days=1)
    return out


def test_the_midnight_crews_lone_exit_on_the_26th_closes_the_26ths_shift_and_is_a_day_to_approve():
    """SB-FR037, 00:00 - 12:00, in at 23:5x the evening before (work_day: the next day's shift). His 26/10 shift's IN (25/10 23:54) is in
    the October file; the lone 26/10 11:59 was skipped as the exit of a shift before the month -- but that shift is 26/10's. Now 26/10 is
    a single scan day the owner can approve; with the 25/10 IN loaded it is a whole shift."""
    worker = {**emp(E1, "SB-FR037"), "shift_start": "00:00", "shift_end": "12:00"}
    off = {date(2026, 11, 1), date(2026, 11, 8), date(2026, 11, 15)}         # work days off: the 31/10, 7/11, 14/11 evenings have no IN
    stamps = [dt("2026-10-26", "11:59")] + _nights(date(2026, 10, 26), date(2026, 11, 24), "23:54", "11:58", off)
    got = at.build_month("2026-11", {E1: worker}, {E1: sorted(stamps)}, [])["people"][0]
    days = {d["date"]: d for d in got["days"]}
    assert days["2026-10-26"]["flag"] == "single" and days["2026-10-26"]["shifts"][0]["in"] == "11:59"
    assert days["2026-10-27"]["flag"] == "ok" and days["2026-10-27"]["shifts"][0]["in"] == "23:54"     # 26/10 23:54 -> 27/10's shift
    assert len(got["days"]) == 28 and got["counts"]["open"] == 1
    approved = at.build_month("2026-11", {E1: worker}, {E1: sorted(stamps)}, [{"employee_id": E1, "work_date": "2026-10-26", "decision": "approve"}])
    from app import payroll
    assert payroll.count_attendance(approved["people"][0], date(2026, 10, 26), date(2026, 11, 25))["total"] == 28
    loaded = at.build_month("2026-11", {E1: worker}, {E1: sorted(stamps + [dt("2026-10-25", "23:55")])}, [])["people"][0]
    first = loaded["days"][0]
    assert first["date"] == "2026-10-26" and first["flag"] == "ok" and first["shifts"][0]["in"] == "23:55"


def test_an_evening_or_night_crews_lone_exit_on_the_26th_still_belongs_to_the_month_before():
    # SB-FR054, nights 20:00 - 08:00 (owner, 30 Nov 2026): a lone 26/10 08:01 is the exit of the 25/10 night -- not a day of November
    worker = {**emp(E1, "SB-FR054"), "shift_start": "20:00", "shift_end": "08:00"}
    off = {date(2026, 11, 2), date(2026, 11, 9), date(2026, 11, 16)}
    stamps = [dt("2026-10-26", "08:01")] + _nights(date(2026, 10, 26), date(2026, 11, 24), "19:55", "08:02", off)
    got = at.build_month("2026-11", {E1: worker}, {E1: sorted(stamps)}, [])["people"][0]
    assert got["days"][0]["date"] == "2026-10-26" and got["days"][0]["flag"] == "ok" and got["days"][0]["shifts"][0]["in"] == "19:55"
    assert got["counts"]["single"] == 0 and got["counts"]["open"] == 0
    # 23:00 - 08:00 (9 hours) and 15:00 - 00:00: the same
    nine = {**emp(E1, "SB-FR009", position="หัวหน้างาน"), "shift_start": "23:00", "shift_end": "08:00"}
    stamps = [dt("2026-10-26", "08:01")] + _nights(date(2026, 10, 26), date(2026, 11, 24), "23:01", "08:03", off)
    assert at.build_month("2026-11", {E1: nine}, {E1: sorted(stamps)}, [])["people"][0]["counts"]["single"] == 0
    # a day shift's lone exit on the 26th is that day's, as before
    day_ = {**emp(E1, "SB-FR001"), "shift_start": "08:00", "shift_end": "17:00"}
    stamps = [dt("2026-10-26", "17:02")] + day_punches("2026-10-27", "2026-10-28", "2026-10-29", start="08:00", end="17:00")
    got = at.build_month("2026-11", {E1: day_}, {E1: stamps}, [])["people"][0]["days"]
    assert [(d["date"], d["flag"]) for d in got] == [("2026-10-26", "single"), ("2026-10-27", "ok"), ("2026-10-28", "ok"), ("2026-10-29", "ok")]


def test_a_drivers_day_of_two_shifts_waits_for_the_owner_and_his_double_shift_counts_two():
    """SB-PD051 (หน้าโรง driver, about 03:50 - 16:00; owner, 30 Nov 2026): 06/11 03:46, 15:16, 18:19 and 07/11 04:05 were read as
    03:46 - 15:16 and 18:19 - 04:05, both on 06/11, counted once without asking -- 07/11 vanished. Now 06/11 is flagged "twice" (marked
    ควบกะ), waits among the open days, and the owner's ควบกะ counts it 2; อนุมัติ 1; ครึ่งวัน ½."""
    from app import payroll
    drv = emp(E1, "SB-PD051", position="พนักงานขับรถหน้าโรง")
    days_ = [date(2026, 11, 3) + timedelta(days=i) for i in range(6)]
    stamps = [t for d in days_ if d not in (date(2026, 11, 6), date(2026, 11, 7)) for t in (dt(d.isoformat(), "03:50"), dt(d.isoformat(), "16:02"))]
    stamps += [dt("2026-11-06", "03:46"), dt("2026-11-06", "15:16"), dt("2026-11-06", "18:19"), dt("2026-11-07", "04:05")]
    got = at.build_month("2026-11", {E1: drv}, {E1: sorted(stamps)}, [])["people"][0]
    d6 = next(d for d in got["days"] if d["date"] == "2026-11-06")
    assert d6["flag"] == "twice" and d6["double"] and [(s["in"], s["out"]) for s in d6["shifts"]] == [("03:46", "15:16"), ("18:19", "04:05")]
    assert got["counts"]["twice"] == 1 and got["counts"]["open"] == 1 and got["free"]
    att = payroll.count_attendance(got, date(2026, 10, 26), date(2026, 11, 25))
    assert att["open"] == [date(2026, 11, 6)] and att["total"] == 4
    for decision, total in (("double", 6), ("approve", 5), ("half", 4.5), ("unpaid", 4)):
        r = [{"employee_id": E1, "work_date": "2026-11-06", "decision": decision}]
        person = at.build_month("2026-11", {E1: drv}, {E1: sorted(stamps)}, r)["people"][0]
        assert person["counts"]["open"] == 0 and person["counts"]["decided"] == 1
        assert payroll.count_attendance(person, date(2026, 10, 26), date(2026, 11, 25))["total"] == total, decision
    # one shift a day stays "ok", never asked; a single scan is still "single"
    assert at.review_flag([{"in": dt("2026-11-03", "03:50"), "out": dt("2026-11-03", "16:02")}], False, 720, True) == "ok"
    assert at.review_flag([{"in": dt("2026-11-03", "03:50"), "out": None}, {"in": dt("2026-11-03", "18:00"), "out": dt("2026-11-03", "20:00")}], False, 720, True) == "single"


def test_a_production_workers_two_shifts_are_unchanged():
    # not free hours: two shifts on a day are still "ok" and read as ควบกะ by the scans (counted 2 when long enough), as before
    own = dict(emp(E1, "SB-FR009", position="หัวหน้างาน"), shift_start="23:00", shift_end="08:00")
    punches = [dt("2026-09-01", "22:54"), dt("2026-09-02", "14:50"), dt("2026-09-02", "22:58"), dt("2026-09-03", "08:01")]
    days = month({E1: punches}, emps={E1: own})["people"][0]
    assert [d["flag"] for d in days["days"]] == ["ok", "ok"] and days["counts"]["open"] == 0 and days["counts"]["twice"] == 0


def test_a_drivers_break_rescan_is_one_day_never_a_question_and_his_approve_takes_the_double_mark_away():
    """Review, 30 Nov 2026: a driver or เด็กรถ who scans out for a break and back in has two complete pairs on a normal day -- one day,
    never two (owner, 28 Nov 2026), so not "twice" and never a question holding the export. Only a day of at least one and a half of
    his shifts (PD051's 03:46 - 15:16 / 18:19 - 04:05, 1,276 minutes) waits. His อนุมัติ there (one day) takes the ควบกะ mark away."""
    from app import payroll
    drv = emp(E1, "SB-PD099", position="พนักงานขับรถหน้าโรง")
    days_ = [date(2026, 11, 3) + timedelta(days=i) for i in range(5)]
    stamps = [dt(d.isoformat(), t) for d in days_ for t in ("04:30", "11:00", "12:00", "17:00")]
    got = at.build_month("2026-11", {E1: drv}, {E1: stamps}, [])["people"][0]
    assert [d["flag"] for d in got["days"]] == ["ok"] * 5 and got["counts"]["open"] == 0 and got["counts"]["twice"] == 0
    assert not any(d["double"] for d in got["days"])
    att = payroll.count_attendance(got, date(2026, 10, 26), date(2026, 11, 25))
    assert att["open"] == [] and att["total"] == 5
    helper = emp(E1, "SB-FR099", position="เด็กรถ")                        # a เด็กรถ's long day with a break: 15:30 of work, still one day
    stamps = [dt("2026-11-10", t) for t in ("04:45", "10:00", "10:45", "21:00")]
    one = at.build_month("2026-11", {E1: helper}, {E1: stamps}, [])["people"][0]
    assert one["days"][0]["flag"] == "ok" and one["counts"]["open"] == 0
    # PD051-shaped: the mark follows the decision
    pd = emp(E1, "SB-PD051", position="พนักงานขับรถหน้าโรง")
    stamps = [dt("2026-11-05", "03:50"), dt("2026-11-05", "16:02"), dt("2026-11-06", "03:46"), dt("2026-11-06", "15:16"), dt("2026-11-06", "18:19"),
              dt("2026-11-07", "04:05")]
    for decision, double in ((None, True), ("double", True), ("approve", False), ("half", False)):
        r = [{"employee_id": E1, "work_date": "2026-11-06", "decision": decision}] if decision else []
        d6 = next(d for d in at.build_month("2026-11", {E1: pd}, {E1: stamps}, r)["people"][0]["days"] if d["date"] == "2026-11-06")
        assert d6["flag"] == "twice" and d6["double"] is double, decision
    out = at.build_month("2026-11", {E1: pd}, {E1: stamps}, [])
    assert out["totals"]["twice"] == 1 and out["totals"]["open"] == 1


# ------------------------------------------------------------------ ใบลงเวลา on the timetable (owner, 7 Dec 2026)
SLIP_MONTH = "2026-12"                         # 26/11/2026 - 25/12/2026; slips handed out 07/12/2026
SLIP_TODAY = date(2026, 12, 26)
SHEET_ID = 7


def slip_read(d_in="", d_out="", remark="", cls="none"):
    return {"d_in": d_in, "d_out": d_out, "n_in": "", "n_out": "", "ot": "", "remark": remark, "remark_class": cls, "off": False, "unsure": [], "crossed": []}


def stored_slip(days, eid=E1):
    """A checked slip as timeslip_slips keeps it (both reads the same), turned into what timeslip.slips_for gives (plain_slip)."""
    from app import timeslip
    s = {"id": 9, "employee_id": eid, "page": 1, "pos": 0, "variant": "day_night", "uniform": False, "state": "checked", "edits": {},
         "rows": [{"day": day, "a": r, "b": r} for day, r in days.items()], "summary": {"a": {"total_days": ""}, "b": {"total_days": ""}}}
    return timeslip.plain_slip(s, SLIP_MONTH, {eid: {"code": "SB-FR001", "name": "คน SB-FR001"}})


# SB-FR001: day shifts 8 - 12 Dec, no scans on the 10th, one scan on the 11th; E2 and E3 scanned on the 10th (no machine gap)
SLIP_PUNCHES = {E1: [t for d in ("08", "09", "12") for t in (dt(f"2026-12-{d}", "07:00"), dt(f"2026-12-{d}", "19:00"))] + [dt("2026-12-11", "07:00")],
                E2: [dt("2026-12-10", "07:00"), dt("2026-12-10", "19:00"), dt("2026-12-12", "07:00"), dt("2026-12-12", "19:00")],
                E3: [dt("2026-12-10", "07:05"), dt("2026-12-10", "19:00")]}
SLIP_DAYS = {8: slip_read("07:00", "19:00"), 9: slip_read("07:00", "19:00", "ลาป่วย", "leave_sick"), 10: slip_read("07:00", "19:00"),
             11: slip_read("07:00", "19:00"), 12: slip_read("07:00", "19:00")}


class SlipDb(Fake):
    def __init__(self):
        super().__init__()
        self.t["employees"] = [{**emp(E1, "SB-FR001"), "start_date": "2025-01-01", "end_date": None}, emp(E2, "SB-FR002"), emp(E3, "SB-FR003")]
        self.t["attendance_uploads"] = [{"filename": "dec.xls", "period_start": "2026-11-26", "period_end": "2026-12-20", "people": 3, "punches_added": 11,
                                         "unknown_codes": None, "created_at": "2026-12-21T09:00:00+07:00"}]
        self.t["pay_closings"] = []
        self.t["timeslip_sheets"] = [{"id": SHEET_ID, "month": SLIP_MONTH, "acks": {}}]

    def update(self, table, match, values):
        out = []
        for r in self._eq(self.t[table], match):
            r.update(values)
            out.append(dict(r))
        return out


@pytest.fixture
def slipdb(db, monkeypatch):
    """The timetable of SLIP_MONTH over SLIP_PUNCHES and whatever reviews `frozen` holds (None: the database's), with SB-FR001's checked slip."""
    from app import timeslip
    d = SlipDb()
    for name in ("select", "select_all", "insert", "delete", "update"):
        monkeypatch.setattr(at.supabase, name, getattr(d, name))
    monkeypatch.setattr(em, "today_th", lambda: SLIP_TODAY)
    emps = {e["id"]: e for e in d.t["employees"]}
    d.frozen = None
    monkeypatch.setattr(at, "_load_month", lambda m: at.build_month(m, emps, SLIP_PUNCHES, list(d.frozen if d.frozen is not None else d.t["attendance_reviews"])))
    d.slip = stored_slip(SLIP_DAYS)
    monkeypatch.setattr(timeslip, "slips_for", lambda m: {"month": m, "ready": True, "sheet_id": SHEET_ID, "status": "checked", "checked_at": None,
                                                          "acks": dict(d.t["timeslip_sheets"][0]["acks"]), "slips": [d.slip], "pending": []})
    return d


def _strip_slips(out):
    """The month without what the slips added: what it was before them."""
    import copy
    out = copy.deepcopy(out)
    at._drop_slips(out)
    for k in ("uploads", "decisions", "free_singles", "ready"):
        out.pop(k, None)
    return out


def test_get_month_lays_the_checked_slips_over_the_timetable_and_moves_nothing(slipdb):
    from app import payroll
    out = at.get_month(SLIP_MONTH)
    p = next(x for x in out["people"] if x["employee_id"] == E1)
    by = {d["date"]: d for d in p["days"]}
    assert "2026-12-10" not in by                                                   # a slip-only day never enters days[] ...
    assert [x["date"] for x in p["slip"]["extra"]] == ["2026-12-10"]                # ... it is an extra, suggested, in ต้องดู
    add = next(i for i in out["slip"]["items"] if i["kind"] == "add")
    assert add["rec"] == {"decision": "approve", "manual": True, "label": "เพิ่ม เต็มวัน"} and add["group"] == "look" and add["open"]
    assert by["2026-12-09"]["slip"]["kind"] == "away_scanned" and by["2026-12-08"]["slip"]["status"] == "match"
    assert by["2026-12-11"]["slip"]["kind"] == "single" and by["2026-12-11"]["suggest"] == "half"      # the forgotten scan keeps today's rule
    assert out["slip"]["sheet"] == {"id": SHEET_ID, "status": "checked", "checked_at": None} and out["slip"]["loaded_to"] == "2026-12-12"
    assert out["totals"]["slip_open"] == 2 and "slip_error" not in out
    # nothing the timetable or the pay page counts has moved
    plain = at.build_month(SLIP_MONTH, {e["id"]: e for e in slipdb.t["employees"]}, SLIP_PUNCHES, [])
    assert _strip_slips(out) == plain
    for q in plain["people"]:
        mine = next(x for x in out["people"] if x["employee_id"] == q["employee_id"])
        assert payroll.count_attendance(mine, date(2026, 11, 26), date(2026, 12, 25)) == payroll.count_attendance(q, date(2026, 11, 26), date(2026, 12, 25))


def test_a_slip_failure_never_blanks_the_timetable_and_earlier_months_have_none(slipdb, monkeypatch):
    from app import timeslip

    def boom(m):
        raise RuntimeError("down")
    monkeypatch.setattr(timeslip, "slips_for", boom)
    out = at.get_month(SLIP_MONTH)
    assert out["slip_error"] == at.SLIP_ERROR and "slip" not in out and out["people"] and out["ready"]
    assert not any("slip" in d for p in out["people"] for d in p["days"])
    monkeypatch.setattr(timeslip, "slips_for", lambda m: pytest.fail("no slips before 2026-12"))
    assert "slip" not in at.get_month("2026-11") and "slip_error" not in at.get_month("2026-11")


def test_the_real_get_path_keeps_the_slips_and_says_who_may_confirm(slipdb):
    from app import attendance_truck
    out = attendance_truck.get_month(SLIP_MONTH, SLIP_TODAY, True)
    assert out["slip"]["can_decide"] is True and out["slip"]["items"] and any("slip" in d for p in out["people"] for d in p["days"])
    assert attendance_truck.get_month(SLIP_MONTH, SLIP_TODAY, False)["slip"]["can_decide"] is False


def test_the_bulk_suggestions_never_apply_a_slip_item(slipdb):
    assert at.apply_suggestions(SLIP_MONTH) == {"applied": 1}                       # the single scan of the 11th: FREE_SINGLES, as before
    assert [(r["work_date"], r["decision"]) for r in slipdb.t["attendance_reviews"]] == [("2026-12-11", "half")]
    assert not any((r.get("note") or "").startswith("ใบลงเวลา") for r in slipdb.t["attendance_reviews"])


def test_apply_slip_items_refuses_a_stale_list_and_writes_what_the_owner_chose(slipdb):
    out = at.get_month(SLIP_MONTH)
    seen, add = out["slip"]["fingerprint"], next(i for i in out["slip"]["items"] if i["kind"] == "add")
    with pytest.raises(at.SlipsStale):
        at.apply_slip_items(SLIP_MONTH, [{"key": add["key"], "decision": "approve"}], "not-what-he-saw")
    with pytest.raises(at.InvalidAttendance, match="เลือกการตัดสินให้ถูกต้อง"):
        at.apply_slip_items(SLIP_MONTH, [{"key": add["key"], "decision": "full_penalty"}], seen)
    with pytest.raises(at.InvalidAttendance, match="ไม่มีแล้ว"):
        at.apply_slip_items(SLIP_MONTH, [{"key": "nobody:2026-12-10:add", "decision": "approve"}], seen)
    assert slipdb.t["attendance_reviews"] == []
    got = at.apply_slip_items(SLIP_MONTH, [{"key": add["key"], "decision": "approve"}], seen, who="เจ้าของ")
    assert got == {"written": 1, "skipped": [], "acked": 0, "exported": None}
    r = slipdb.t["attendance_reviews"][0]
    assert (r["employee_id"], r["work_date"], r["decision"], r["manual"]) == (E1, "2026-12-10", "approve", True)
    assert r["note"].startswith("ใบลงเวลา: ไม่มีสแกน")
    after = at.get_month(SLIP_MONTH)                                                 # the day is the owner's now: the item is closed
    assert after["slip"]["fingerprint"] != seen and not any(i["kind"] == "add" and i["open"] for i in after["slip"]["items"])
    with pytest.raises(at.SlipsStale):                                               # the old tab cannot write again
        at.apply_slip_items(SLIP_MONTH, [{"key": add["key"], "decision": "half"}], seen)


def test_apply_slip_items_never_overwrites_a_decision_made_meanwhile(slipdb):
    seen = at.get_month(SLIP_MONTH)["slip"]
    add = next(i for i in seen["items"] if i["kind"] == "add")
    slipdb.frozen = []                                                               # the list read before ...
    slipdb.t["attendance_reviews"].append({"id": "x", "employee_id": E1, "work_date": "2026-12-10", "decision": "half", "manual": True, "note": "เจ้าของ"})
    got = at.apply_slip_items(SLIP_MONTH, [{"key": add["key"], "decision": "approve"}], seen["fingerprint"])    # ... the decision made meanwhile
    assert got["written"] == 0 and got["skipped"] == [{"employee_id": E1, "work_date": "2026-12-10"}]
    assert [(r["decision"], r["note"]) for r in slipdb.t["attendance_reviews"]] == [("half", "เจ้าของ")]


def test_slip_acks_close_information_items_and_an_exported_month_refuses_the_bulk(slipdb):
    out = at.get_month(SLIP_MONTH)
    info = next(i for i in out["slip"]["items"] if i["kind"] == "away_scanned")
    assert info["ack"] and info["open"] and info["group"] == "info"
    with pytest.raises(at.InvalidAttendance, match="ไม่มีแล้ว"):
        at.ack_slip_items(SLIP_MONTH, ["nobody"])
    got = at.ack_slip_items(SLIP_MONTH, [info["key"]], who="เจ้าของ")
    assert got["acked"] == 1 and set(slipdb.t["timeslip_sheets"][0]["acks"]) == {info["key"]}
    again = at.get_month(SLIP_MONTH)
    assert got["fingerprint"] == again["slip"]["fingerprint"] and next(i for i in again["slip"]["items"] if i["key"] == info["key"])["acked"]
    assert at.ack_slip_items(SLIP_MONTH, [info["key"]], on=False)["fingerprint"] == out["slip"]["fingerprint"]
    assert slipdb.t["timeslip_sheets"][0]["acks"] == {}
    # an ack through apply too, with the list it was made on
    assert at.apply_slip_items(SLIP_MONTH, [{"key": info["key"], "ack": True}], out["slip"]["fingerprint"])["acked"] == 1
    # the ผลิต form exported: said, and the one-click bulk refused (one by one still works)
    slipdb.t["pay_closings"] = [{"month": SLIP_MONTH, "status": "closed", "exports": {"fac": {"at": "2026-12-26T10:00:00+07:00", "by": "เจ้าของ"}}}]
    now = at.get_month(SLIP_MONTH)["slip"]
    assert now["exported"]["text"] == "เดือนนี้ส่งออกแล้ว — ยืนยันแล้วต้องดาวน์โหลดใหม่" and now["bulk"] is False
    add = next(i for i in now["items"] if i["kind"] == "add")
    with pytest.raises(at.InvalidAttendance, match="ส่งออกแล้ว"):
        at.apply_slip_items(SLIP_MONTH, [{"key": add["key"], "decision": "approve"}], now["fingerprint"], bulk=True)
    one = at.apply_slip_items(SLIP_MONTH, [{"key": add["key"], "decision": "approve"}], now["fingerprint"])
    assert one["written"] == 1 and one["exported"] == "เดือนนี้ส่งออกแล้ว — ยืนยันแล้วต้องดาวน์โหลดใหม่"


def test_the_slip_routes_are_the_owners_only(slipdb, monkeypatch):
    from fastapi.testclient import TestClient

    from app import main, users
    was = main.settings.app_token
    object.__setattr__(main.settings, "app_token", "secret")
    try:
        monkeypatch.setattr(main.supabase, "configured", lambda: True)
        monkeypatch.setattr(main.employees, "check_pin", lambda pin: None)
        monkeypatch.setattr(users, "session_user", lambda t: {"id": 1, "name": "เมย์", "username": "may", "menus": ["attendance"]} if t == "u_hr" else None)
        monkeypatch.setattr(users, "is_owner_user", lambda u: False)
        c = TestClient(main.app)
        out = at.get_month(SLIP_MONTH)["slip"]
        add = next(i for i in out["items"] if i["kind"] == "add")
        body = {"month": SLIP_MONTH, "fingerprint": out["fingerprint"], "picks": [{"key": add["key"], "decision": "approve"}]}
        assert c.post("/api/attendance/slip-items/apply", json=body, headers={"X-App-Token": "u_hr"}).status_code == 403     # the clerk: no
        assert c.post("/api/attendance/slip-items/ack", json={"month": SLIP_MONTH, "keys": ["x"]}, headers={"X-App-Token": "u_hr"}).status_code == 403
        assert slipdb.t["attendance_reviews"] == []
        stale = c.post("/api/attendance/slip-items/apply", json={**body, "fingerprint": "old"}, headers={"X-App-Token": "secret"})
        assert stale.status_code == 409 and "เปลี่ยนไปแล้ว" in stale.json()["detail"]
        ok = c.post("/api/attendance/slip-items/apply", json=body, headers={"X-App-Token": "secret"})
        assert ok.status_code == 200 and ok.json()["written"] == 1 and slipdb.t["attendance_reviews"][0]["manual"] is True
    finally:
        object.__setattr__(main.settings, "app_token", was)


def test_the_pay_page_gets_a_note_and_one_decision_line_never_a_hold(slipdb):
    from app import payroll, timeslip
    emps = slipdb.t["employees"]
    month = at.build_month(SLIP_MONTH, {e["id"]: e for e in emps}, SLIP_PUNCHES, [])
    people = {p["employee_id"]: p for p in month["people"]}
    got = timeslip.slips_for(SLIP_MONTH)
    notes = payroll.slip_notes(SLIP_MONTH, {"got": got}, people, emps, [], [], slipdb.t["attendance_uploads"])
    assert notes["people"] == {E1: "ใบลงเวลา: ตรวจแล้ว · ไม่ตรง 2 · รอตัดสิน 2"} and notes["open"] == 2
    assert not any("slip" in p for p in people.values())                            # worked on a copy: the pay page's month is untouched
    first, last = date(2026, 11, 26), date(2026, 12, 25)
    att = payroll.count_attendance(people[E1], first, last)
    plain, noted = payroll.attendance_cell(att, None, first, last, None), payroll.attendance_cell(att, None, first, last, None, notes["people"][E1])
    assert noted["state"] == plain["state"] and noted["value"] == plain["value"] and noted["note"] == f"{plain['note']} · {notes['people'][E1]}"
    assert payroll.slip_notes(SLIP_MONTH, {"error": True}, people, emps, [], [], []) is None                   # unread: nothing said, nothing held
    assert payroll.slip_notes(SLIP_MONTH, {"got": {**got, "slips": [{"rows": "broken"}]}}, people, emps, [], [], []) is None
    ctx = {"rules": {}, "rates": {}, "start": first, "end": last, "advance": {"branches": set(), "by_person": {}}, "slip": notes}
    lines = payroll.build_decisions([], ctx)
    assert [x["title"] for x in lines] == ["ใบลงเวลา: รอคุณดู 2 รายการ"] and lines[0]["wait"] is False
    assert payroll.build_decisions([], {**ctx, "slip": None}) == []


# ------------------------------------------------------------------ a set 12-hour shift decides days or nights (owner, 29 Dec 2026)
NIGHT = {**emp(E1, "SB-FR086"), "shift_start": "20:00", "shift_end": "08:00"}


def _dec(punches, worker=NIGHT, reviews=()):
    got = at.build_month("2026-12", {E1: worker}, {E1: sorted(punches)}, list(reviews))["people"][0]
    return got, {d["date"][5:]: d for d in got["days"]}


def _fr086(first=date(2026, 11, 13)):
    """SB-FR086's scans (กะกลางคืน): in about 19:45, out about 08:04, every night to 25/12 -- but nothing on the evenings of 22, 24
    and 25 Nov (a rest night, then two nights with no IN scanned: only the 08:30 and the 08:04 that ended them)."""
    off = {date(2026, 11, 22), date(2026, 11, 24), date(2026, 11, 25)}
    stamps = _nights(first, date(2026, 12, 24), "19:45", "08:04", off) + [dt("2026-11-25", "08:30"), dt("2026-11-26", "08:04"), dt("2026-12-25", "19:59")]
    return [t for t in stamps if t.date() >= first]


def test_a_night_workers_month_is_not_read_as_days_because_two_ins_were_missed_before_it():
    """The owner's screen, 29 Dec 2026: "why is it inverted" -- every day of SB-FR086's month read in 08:04, out 19:45, 19 minutes
    short; "isnt it supposed to be based on the shift?? day or night"."""
    got, days = _dec(_fr086())
    assert days["11-26"]["shifts"] == [{"in": "19:45", "out": "08:04", "next_day": True, "minutes": 739}] and days["11-26"]["flag"] == "ok"
    assert all(s["in"] == "19:45" for d in got["days"][:-1] for s in d["shifts"]) and got["counts"]["short"] == 0
    assert got["days"][-1]["date"] == "2026-12-25" and got["days"][-1]["shifts"][0]["in"] == "19:59"       # its OUT is in the next file
    assert len(got["days"]) == 30
    # the same without the earlier days in the file (a first upload): still his set shift
    got, days = _dec(_fr086(first=date(2026, 11, 25)))
    assert days["11-26"]["shifts"][0]["in"] == "19:45" and got["counts"]["short"] == 0
    # a pay month before CREW_SINCE keeps the reading its decisions were made on
    old = at.build_month("2026-11", {E1: NIGHT}, {E1: [t - timedelta(days=30) for t in _fr086()]}, [])["people"][0]
    assert old["days"][0]["shifts"][0]["in"] == "08:04"


def test_a_new_night_worker_who_comes_in_early_is_still_on_nights():
    # SB-FR115, first scan 21/12/2026: in 19:32 - 19:44, out 08:00 - 08:03. Half an hour early is not "far from his start"
    stamps = [dt("2026-12-21", "19:32"), dt("2026-12-22", "08:02"), dt("2026-12-22", "19:44"), dt("2026-12-23", "08:00"), dt("2026-12-23", "19:41"),
              dt("2026-12-24", "08:03"), dt("2026-12-24", "19:41"), dt("2026-12-25", "08:01"), dt("2026-12-25", "19:41")]
    got, days = _dec(stamps)
    assert [d["shifts"][0]["in"] for d in got["days"]] == ["19:32", "19:44", "19:41", "19:41", "19:41"]
    assert [d["flag"] for d in got["days"]] == ["ok"] * 4 + ["single"]


def test_scans_that_plainly_say_the_other_crew_are_still_read_that_way():
    """SB-FR093, set to nights, Dec 2026: in 07:52, out 20:05 and later, with clean rest days between -- he works days. Read as nights
    every rest day would leave two scans alone; the set shift does not overrule that."""
    days_on = [date(2026, 11, 14) + timedelta(days=i) for i in range(42) if i % 9 != 8]
    stamps = [t for d in days_on for t in (datetime.combine(d, datetime.min.time()) + timedelta(hours=7, minutes=52),
                                           datetime.combine(d, datetime.min.time()) + timedelta(hours=20, minutes=5))]
    got, days = _dec(stamps)
    assert all(s["in"] == "07:52" and s["out"] == "20:05" for d in got["days"] for s in d["shifts"]) and got["counts"]["single"] == 0
    # and a move ONTO the set crew part way through still reads as one (two weeks of days 07:52 - 20:05, a day off, then nights), each
    # shift saying which start it was read on. A few days on the other crew are read on the set shift, with the two scans at the change alone
    def moved(days_first):
        d0 = datetime(2026, 11, 15)
        first = [d0 + timedelta(days=i, hours=h, minutes=m) for i in range(days_first) for h, m in ((7, 52), (20, 5))]
        night = d0 + timedelta(days=days_first + 1, hours=19, minutes=50)
        return first + [night + timedelta(days=i, hours=h, minutes=m) for i in range(8) for h, m in ((0, 0), (12, 15))]
    s = at.pair_shifts(moved(14), 12 * 60, usual_start=20 * 60, crew=True)
    assert [x["in"].hour for x in s] == [7] * 14 + [19] * 8 and [x["start"] for x in s] == [8 * 60] * 14 + [20 * 60] * 8 and all(x["out"] for x in s)
    s = at.pair_shifts(moved(4), 12 * 60, usual_start=20 * 60, crew=True)
    assert {x["start"] for x in s} == {20 * 60} and sum(1 for x in s if not x["out"]) == 2
    assert "start" not in at.pair_shifts(_crew_change(), 12 * 60, usual_start=20 * 60)[0]


def test_a_night_with_no_in_scanned_keeps_its_morning_exit_on_its_own_day():
    """SB-FR068 on nights, 15 - 16/12/2026 (owner, 29 Dec 2026: "the 8am jumps to the next day when its the 20:00 the day before they
    didnt scan"): no scan on the evening of the 15th; the 08:25 of the 16th sat in the 16th's box beside the 16th's own night, and he had
    added the 15th by hand."""
    stamps = _nights(date(2026, 12, 10), date(2026, 12, 20), "20:00", "08:00", {date(2026, 12, 15)}) + [dt("2026-12-16", "08:25")]
    got, days = _dec(stamps)
    assert days["12-15"]["shifts"] == [{"in": "08:25", "out": None, "next_day": False, "minutes": 0, "exit": True, "exit_next": True}]
    assert days["12-15"]["flag"] == "single" and days["12-16"]["flag"] == "ok"
    assert days["12-16"]["shifts"] == [{"in": "20:00", "out": "08:00", "next_day": True, "minutes": 720}]
    # the day he had added by hand and its decision are the same day: decided, nothing counted twice
    got, days = _dec(stamps, reviews=[{"employee_id": E1, "work_date": "2026-12-15", "decision": "approve", "manual": True}])
    assert days["12-15"]["review"]["decision"] == "approve" and got["counts"]["open"] == 0 and len(got["days"]) == 11
    # a month before CREW_SINCE: where it was
    old = at.build_month("2026-11", {E1: NIGHT}, {E1: sorted(t - timedelta(days=30) for t in stamps)}, [])["people"][0]
    assert [d["date"] for d in old["days"] if d["flag"] == "single"] == ["2026-11-16"]


def test_a_lone_exit_counts_for_the_day_its_shift_began():
    assert at.exit_day(dt("2026-12-16", "08:25"), 20 * 60, 720) == date(2026, 12, 15)          # nights
    assert at.exit_day(dt("2026-12-07", "00:12"), 15 * 60, 540) == date(2026, 12, 6)           # 15:00 - 00:00 (SB-FR008, 6/12/2026)
    assert at.exit_day(dt("2026-12-16", "11:59"), 0, 720) == date(2026, 12, 16)                # the midnight crew: its own date
    assert at.exit_day(dt("2026-12-16", "06:10"), 0, 720) == date(2026, 12, 16)                # ... an early leave too
    assert at.exit_day(dt("2026-12-16", "17:02"), 8 * 60, 540) == date(2026, 12, 16)           # a day shift
    # 15:00 - 00:00 with no IN on the 6th: the 00:12 of the 7th is the 6th's
    late = {**emp(E1, "SB-FR008", position="หัวหน้างาน"), "shift_start": "15:00", "shift_end": "00:00"}
    stamps = [dt("2026-12-05", "14:47"), dt("2026-12-06", "00:09"), dt("2026-12-07", "00:12"), dt("2026-12-07", "14:45"), dt("2026-12-08", "00:20")]
    got, days = _dec(stamps, worker=late)
    assert [(k, d["flag"]) for k, d in days.items()] == [("12-05", "ok"), ("12-06", "single"), ("12-07", "ok")] and days["12-06"]["shifts"][0]["exit_next"]
    # a day shift's exit alone is marked as the exit, on its own date
    day_ = {**emp(E1, "SB-FR001"), "shift_start": "08:00", "shift_end": "17:00"}
    got, days = _dec(day_punches("2026-12-01", "2026-12-02", start="08:00", end="17:00") + [dt("2026-12-03", "17:05")], worker=day_)
    assert days["12-03"]["shifts"] == [{"in": "17:05", "out": None, "next_day": False, "minutes": 0, "exit": True, "exit_next": False}]
    # no set shift (a driver back after midnight, a ช่าง): the end of the day is not known, the scan stays where it was
    driver = emp(E1, "SB-PD001", position="พนักงานขับรถหน้าโรง")
    stamps = day_punches("2026-12-01", "2026-12-02", start="05:00", end="15:00") + [dt("2026-12-03", "20:10")]
    got, days = _dec(stamps, worker=driver)
    assert days["12-03"]["flag"] == "single" and "exit" not in days["12-03"]["shifts"][0]


# ------------------------------------------------------------------ the time between two shifts is never a shift (owner, 29 Dec 2026)
LATE = {**emp(E1, "SB-FR017", position="ผู้ช่วยหัวหน้างาน"), "shift_start": "15:00", "shift_end": "00:00"}


def _fr017():
    """SB-FR017's scans, 11 - 19/12/2026 (15:00 - 00:00; no shift on the 12th) and her posts in the shift leaders' group: on the 13th to
    the 17th the first post came more than two hours after the scan in, so the session's window missed it."""
    scans = [("11", "14:50"), ("12", "00:17"), ("13", "14:46"), ("14", "00:08"), ("14", "14:48"), ("15", "00:22"), ("15", "14:48"), ("16", "00:17"),
             ("16", "14:51"), ("17", "00:06"), ("17", "14:49"), ("18", "00:23"), ("18", "14:50"), ("19", "00:16")]
    posts = [("11", "16:19", "11", "23:41"), ("13", "17:05", "14", "00:02"), ("14", "16:58", "15", "00:18"), ("15", "16:52", "15", "23:50"),
             ("16", "16:58", "16", "23:46"), ("17", "18:32", "18", "00:12"), ("18", "16:01", "19", "00:02")]
    line = [{"start": dt(f"2026-12-{a}", b), "end": dt(f"2026-12-{c}", d), "posts": 20, "shift": "บ่าย", "real": True} for a, b, c, d in posts]
    return [dt(f"2026-12-{d}", t) for d, t in scans], line


def test_the_hours_at_home_between_two_shifts_are_not_a_double_shift():
    """The owner's screen, 29 Dec 2026 ("this is wrong"): 13/12 a single scan 14:46, then 00:08 - 14:48, 00:22 - 14:48 and 00:17 - 14:51
    as ควบกะ (pay counts those 2), then 00:06 14:49 / 00:23 a single scan."""
    scans, line = _fr017()
    got = at.build_month("2026-12", {E1: LATE}, {E1: scans}, [], {E1: line})["people"][0]
    assert [(d["date"][8:], d["shifts"][0]["in"], d["shifts"][0]["out"], d["flag"], d["double"]) for d in got["days"]] == [
        ("11", "14:50", "00:17", "ok", False), ("13", "14:46", "00:08", "ok", False), ("14", "14:48", "00:22", "ok", False),
        ("15", "14:48", "00:17", "ok", False), ("16", "14:51", "00:06", "ok", False), ("17", "14:49", "00:23", "ok", False),
        ("18", "14:50", "00:16", "ok", False)]
    assert all(len(d["shifts"]) == 1 for d in got["days"]) and got["counts"]["double"] == 0 and got["counts"]["open"] == 0
    assert all(d["line"]["status"] == "match" for d in got["days"])
    # a decision he made on one of those days stays on its day
    seen = at.build_month("2026-12", {E1: LATE}, {E1: scans}, [{"employee_id": E1, "work_date": "2026-12-13", "decision": "approve"}], {E1: line})
    assert seen["people"][0]["days"][1]["review"]["decision"] == "approve" and len(seen["people"][0]["days"]) == 7
    # without the LINE posts the same scans read the same
    plain = at.build_month("2026-12", {E1: LATE}, {E1: scans}, [])["people"][0]
    assert [d["shifts"][0]["in"] for d in plain["days"]] == [d["shifts"][0]["in"] for d in got["days"]] and plain["counts"]["double"] == 0


def test_only_the_gap_between_two_shifts_is_split_and_two_lone_scans_of_a_day_are_joined():
    gap = [{"in": dt("2026-12-14", "00:08"), "out": dt("2026-12-14", "14:48")}]
    assert at.split_gaps(gap, 15 * 60, 540) == [{"in": dt("2026-12-14", "00:08"), "out": None, "exit": True}, {"in": dt("2026-12-14", "14:48"), "out": None}]
    # her own shift, a real double (her shift and the night after it), a shift on another crew's hours: as they are
    for a, b in ((("2026-12-13", "14:46"), ("2026-12-14", "00:08")), (("2026-12-13", "14:46"), ("2026-12-14", "08:05")), (("2026-12-13", "06:55"), ("2026-12-13", "16:02"))):
        kept = [{"in": dt(*a), "out": dt(*b)}]
        assert at.split_gaps(kept, 15 * 60, 540) == kept
    a, b = {"in": dt("2026-12-16", "23:43"), "out": None}, {"in": dt("2026-12-17", "08:03"), "out": None, "line_day": date(2026, 12, 17), "exit": True}
    assert at.join_lone([b, a]) == [{"in": a["in"], "out": b["in"], "line_day": date(2026, 12, 17)}]
    assert at.join_lone([{**b, "in": dt("2026-12-16", "08:03")}, {**a}]) == [{**b, "in": dt("2026-12-16", "08:03")}, a]     # an exit, then an IN: two scans alone
    far = {"in": dt("2026-12-17", "23:50"), "out": None}
    assert at.join_lone([a, far]) == [a, far]                                                # more than MAX_SHIFT apart


# ------------------------------------------------------------------ no set shift: a lone scan near the usual time out is shown as the exit
HELPER = emp(E1, "SB-FR055", position="เด็กรถ")


# SB-FR055's own scans, 25/11 - 25/12/2026: minutes from 25/11 00:00, three base-36 digits each
FR055 = ("00907v0zc1c52452g43903k94a74o65ft5s46ir6vz7nh8r69x4a86az9bc2c3rcg8d7ieb2fsbgisgvkhn3is2j3ojv1k7wkznlbtm3cmg0n76oc7onwpecps6qjhqw0rngs00sr5t41tthu8a"
         "uz7vc1w2zxjzybg")


def _fr055(shift_days=0, skip=()):
    scans = [datetime(2026, 11, 25) + timedelta(minutes=int(FR055[i:i + 3], 36), days=shift_days) for i in range(0, len(FR055), 3)]
    return [t for t in scans if t.strftime("%m-%d") not in skip]


def test_a_lone_evening_scan_of_a_worker_with_no_set_shift_is_shown_as_his_exit_on_its_own_day():
    """The owner's screen, 29 Dec 2026 (SB-FR055, เด็กรถ: in 04:32 - 04:59, out 20:52 - 21:27): 21:06, 22:16, 21:02 and 21:38 stood on the
    IN line with a dash under them -- "could it be dash, 21:06 instead of 21:06, dash"."""
    approve = [{"employee_id": E1, "work_date": "2026-12-02", "decision": "approve", "deduct_amount": 0, "note": "", "manual": False}]
    p, days = _dec(_fr055(), HELPER, approve)
    for d, t in (("12-02", "21:06"), ("12-03", "22:16"), ("12-07", "21:02"), ("12-11", "21:38"), ("12-16", "21:43")):
        assert days[d]["flag"] == "single" and days[d]["shifts"] == [{"in": t, "out": None, "next_day": False, "minutes": 0, "exit": True, "exit_next": False}]
    assert days["12-02"]["review"]["decision"] == "approve"                      # his decision stays where it is
    assert days["12-09"]["shifts"][0]["in"] == "04:59" and "exit" not in days["12-09"]["shifts"][0]        # a complete day: untouched
    assert p["counts"]["single"] == 5 and p["counts"]["days"] == 28              # every day and flag as before
    # nothing but the mark changes: the same month with the marks taken off is the month as it was read before
    plain = at.mark_lone_exits
    try:
        at.mark_lone_exits = lambda by_day: None
        was, _ = _dec(_fr055(), HELPER, approve)
    finally:
        at.mark_lone_exits = plain
    for d in p["days"]:
        for s in d["shifts"]:
            s.pop("exit", None), s.pop("exit_next", None)
    assert p == was


def test_the_exit_mark_needs_steady_days_of_his_own_and_leaves_older_months_alone():
    few = [t for t in _fr055() if t >= dt("2026-11-30", "00:00") and t < dt("2026-12-09", "00:00")]        # five complete days: too few to know his day
    _, got = _dec(few, HELPER)
    assert got["12-02"]["flag"] == "single" and all("exit" not in s for d in got.values() for s in d["shifts"])
    old = at.build_month("2026-11", {E1: HELPER}, {E1: _fr055(shift_days=-30)}, [])["people"][0]
    assert {"2026-11-02", "2026-11-03"} <= {d["date"] for d in old["days"] if d["flag"] == "single"}
    assert all("exit" not in s for d in old["days"] for s in d["shifts"])        # a month before the new reading: as it was
    # a worker with a set shift is read by it, never by this
    assert at.mark_lone_exits({}) is None
    # a post where in and out are the same time of day (24 hours on): a lone scan there is not plainly the out
    day = lambda d, a, b=None: [{"in": dt(f"2026-12-{d:02d}", a), "out": dt(f"2026-12-{d + 1:02d}", b) if b else None}]      # noqa: E731
    by_day = {date(2026, 12, d): day(d, "15:55", "15:46") for d in range(1, 20, 2)}
    by_day[date(2026, 12, 22)] = day(22, "15:46")
    at.mark_lone_exits(by_day)
    assert "exit" not in by_day[date(2026, 12, 22)][0]
    # and the pure rule on a steady day: 3 hours from the usual out at most, and an hour nearer it than the usual in
    by_day = {date(2026, 12, d): [{"in": dt(f"2026-12-{d:02d}", "04:45"), "out": dt(f"2026-12-{d:02d}", "21:10")}] for d in range(1, 11)}
    by_day.update({date(2026, 12, 20 + i): day(20 + i, t) for i, t in enumerate(("21:06", "00:10", "00:11", "12:40", "04:51"))})
    at.mark_lone_exits(by_day)
    assert [bool(by_day[date(2026, 12, 20 + i)][0].get("exit")) for i in range(5)] == [True, True, False, False, False]
