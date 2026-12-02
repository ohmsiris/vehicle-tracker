"""ยอดขายสายรถ (โปรแกรม): Saraburi's route-truck revenue booked from ยอดขายรายวัน (app/acc_route_sales.py, owner 3 Dec 2026)."""
from datetime import date

import pytest
from fastapi.testclient import TestClient

from app import acc_route_sales as rs
from app import accounting as ac
from app import users

M = "2026-11"                                   # 26/10 - 25/11/2026, 31 days
TWAI, WINAI, NUENG = "e-twai", "e-winai", "e-kk"
PEOPLE = [{"id": TWAI, "code": "SB-PD001", "full_name": "ทวาย กำจันทร์", "nickname": "เฉิ่ม", "branch": "สระบุรี"},
          {"id": WINAI, "code": "SB-PD003", "full_name": "วินัย ทิพเนตร", "nickname": "", "branch": "สระบุรี"},
          {"id": NUENG, "code": "SB-KK004", "full_name": "หนึ่ง ชื่นชม", "nickname": "", "branch": "แก่งคอย"}]
DRIVERS = [{"id": 1, "name": "ทวาย  กำจันทร์"}, {"id": 2, "name": "วินัย ทิพเนตร"}, {"id": 3, "name": "หนึ่ง ชื่นชม"}]
VEHICLES = [{"id": "v27", "vehicle_number": "27", "main_driver_id": 1, "usage": "รถสาย", "branch": "สระบุรี", "active": True},
            {"id": "v51", "vehicle_number": "51", "main_driver_id": 2, "usage": "รถสาย", "branch": "สระบุรี", "active": True},
            {"id": "kk6", "vehicle_number": "6", "main_driver_id": 3, "usage": "รถสาย", "branch": "แก่งคอย", "active": True}]


def days(month=M):
    start, end = ac.period_bounds(month)
    return [date.fromordinal(start.toordinal() + i).isoformat() for i in range((end - start).days + 1)]


def month_rows(month=M, twai_money=6000, last_day=True):
    """ทวาย: a ซอง route (money = ซอง + หลอด), a stand-in on 2 days; วินัย: every day; the KK driver: every day (not booked here)."""
    out = []
    for i, d in enumerate(days(month)):
        if not last_day and d == days(month)[-1]:
            continue
        spare = d in ("2026-11-03", "2026-11-10")
        out.append({"employee_id": TWAI, "day": d, "qty": {"zong": 40}, "money": twai_money, "spare": spare,
                    "money_parts": {"zong": twai_money - 500, "lod": 500}})
        if d != "2026-11-15":                    # วินัย has no row on 15/11
            out.append({"employee_id": WINAI, "day": d, "qty": {"lod": 30}, "money": 5000 + i, "spare": False, "money_parts": None})
        out.append({"employee_id": NUENG, "day": d, "qty": {"lod": 20}, "money": 5200, "spare": False, "money_parts": None})
    return out


def people():
    return {p["id"]: p for p in PEOPLE}


# ------------------------------------------------------------------ pure
def test_the_november_figure_counts_every_day_of_the_route_stand_in_days_included():
    s = rs.summarize(M, month_rows(), people(), {TWAI: {"id": "v27", "vehicle_number": "27"}})
    by = {r["code"]: r for r in s["routes"]}
    assert set(by) == {"SB-PD001", "SB-PD003"}                                  # Kaeng Khoi is not booked here
    t = by["SB-PD001"]
    assert (len(t["own_days"]), t["spare_days"], t["own_money"], t["spare_money"], t["money"]) == (29, ["2026-11-03", "2026-11-10"], 174_000, 12_000, 186_000)
    assert (t["zong"], t["lod"], t["split"], t["missing"]) == (31 * 5500, 31 * 500, True, [])
    w = by["SB-PD003"]
    assert w["missing"] == ["2026-11-15"] and w["money"] == sum(5000 + i for i in range(31) if i != 20) and w["vehicle_id"] is None
    assert s["skipped"] == [{"name": "หนึ่ง ชื่นชม", "branch": "แก่งคอย", "money": 31 * 5200, "why": "แก่งคอย: ยอดขายมาจากโปรแกรมขาย / ใบกำกับ CP ไม่ลงซ้ำ"}]
    assert [r["code"] for r in s["routes"]] == ["SB-PD001", "SB-PD003"]          # trucks in number order, a route with no truck last


def test_one_entry_per_route_dated_the_25th_with_the_truck_on_both_lines():
    s = rs.summarize(M, month_rows(), people(), {TWAI: {"id": "v27", "vehicle_number": "27"}})
    es = rs.entries(M, s["routes"])
    assert len(es) == 2
    e = next(x for x in es if x["source_id"] == "dsales:2026-11:SB-PD001")
    assert (e["entry_date"], e["branch"], e["source"], e["party"], e["doc_type"]) == ("2026-11-25", "สระบุรี", "driver_sales", "สายรถ #27 ทวาย กำจันทร์", "receipt")
    assert [(ln["account"], ln["debit"], ln["credit"], ln["vehicle_id"], ln["branch"]) for ln in e["lines"]] == [
        ("1200", 186_000, 0.0, "v27", "สระบุรี"), ("4100", 0.0, 186_000, "v27", "สระบุรี")]
    assert e["description"] == ("ยอดขายสายรถ #27 ทวาย กำจันทร์ 11/2569 · จากยอดขายรายวัน 26/10-25/11: ขับเอง 29 วัน 174,000"
                                " + สำรองขับ 2 วัน (03/11, 10/11) 12,000 = 186,000 · ซอง 170,500 + หลอด 15,500")
    w = next(x for x in es if x["source_id"] == "dsales:2026-11:SB-PD003")
    assert "ไม่มียอด 1 วัน (15/11)" in w["description"] and "ไม่พบรถของสายนี้" in w["description"] and w["party"] == "สายรถ วินัย ทิพเนตร"
    assert rs.MARK in w["description"]
    assert rs.entry(M, {**s["routes"][0], "money": 0}) is None                  # a route that sold nothing books nothing


def test_a_month_booked_from_hq_data_is_told_apart():
    mine = {"description": f"ยอดขายสายรถ #27 ทวาย 11/2569 · {rs.MARK} 26/10-25/11: ..."}
    hq = {"description": "ยอดขายสายรถ #27 ทวาย กำจันทร์ 10/2569 · ยอดเขียน 17,040 + ซอง 1,108 ถุง + น้ำมัน 29,740"}
    assert not rs.is_hq_month([], 0) and not rs.is_hq_month([mine], 0)
    assert rs.is_hq_month([hq], 0) and rs.is_hq_month([mine, hq], 0) and rs.is_hq_month([], 3)


def test_the_job_books_the_month_just_ended_once_its_25th_is_typed():
    assert rs.ended_month(date(2026, 12, 2)) == "2026-11" and rs.ended_month(date(2026, 11, 26)) == "2026-11"
    assert rs.ended_month(date(2026, 11, 25)) == "2026-10"
    full = rs.summarize(M, month_rows(), people(), {})["routes"]
    short = rs.summarize(M, month_rows(last_day=False), people(), {})["routes"]
    assert not rs.due(date(2026, 11, 25), M, full)                              # the month has not ended
    assert rs.due(date(2026, 11, 26), M, full)                                  # ended and the 25th is in
    assert not rs.due(date(2026, 11, 26), M, short) and not rs.due(date(2026, 12, 1), M, short)
    assert rs.due(date(2026, 12, 2), M, short)                                  # GRACE_DAYS later: whatever is typed
    assert not rs.due(date(2026, 12, 2), M, [])
    old = rs.summarize("2026-10", [{"employee_id": TWAI, "day": "2026-10-20", "money": 1, "qty": {}}], people(), {})["routes"]
    assert not rs.due(date(2026, 11, 2), "2026-10", old)                        # before the daily sheets began: HQ's months


# ------------------------------------------------------------------ with a fake database
class FakeDb:
    def __init__(self, rows, dsm=()):
        self.rows, self.dsm, self.store, self.writes = rows, list(dsm), [], 0

    def select_all(self, table, params, page=1000):
        if table == "route_driver_days":
            lo, hi = params["day"][4:], params["and"][9:-1]
            return [r for r in self.rows if lo <= r["day"] <= hi]
        if table == "employees":
            return PEOPLE
        if table == "drivers":
            return DRIVERS
        if table == "vehicles":
            return VEHICLES
        if table == "driver_sales_monthly":
            return [r for r in self.dsm if r["month"] < params["month"][3:]]
        if table == "acc_entries":
            pre = params["source_id"][5:-1]
            return [e for e in self.store if e["source_id"].startswith(pre)]
        raise AssertionError(table)

    def select(self, table, params):
        assert table == "driver_sales_monthly"
        return [r for r in self.dsm if r["month"] == params["month"][3:]]

    def delete(self, table, match):
        assert table == "acc_entries" and match["source"] == "eq.driver_sales"
        pre = match["source_id"][5:-1]
        self.store = [e for e in self.store if not e["source_id"].startswith(pre)]

    def insert_entries(self, es):
        self.writes += 1
        self.store += [{"id": f"x{len(self.store) + i}", "source_id": e["source_id"], "description": e["description"],
                        "acc_lines": [{k: ln[k] for k in ("account", "debit", "credit")} for ln in e["lines"]]} for i, e in enumerate(es)]


@pytest.fixture
def db(monkeypatch):
    fake = FakeDb(month_rows())
    for name in ("select_all", "select", "delete"):
        monkeypatch.setattr(rs.supabase, name, getattr(fake, name))
    monkeypatch.setattr(rs, "_insert_entries", fake.insert_entries)
    monkeypatch.setattr(rs, "_require", lambda: None)
    monkeypatch.setattr(ac, "has_v41", lambda: True)
    monkeypatch.setitem(rs._auto, "at", 0.0)
    return fake


def test_booking_a_month_writes_one_entry_per_route_and_a_rerun_replaces_it(db):
    out = rs.book_month("สระบุรี", M, today=date(2026, 12, 3))
    assert (out["written"], out["entries"], out["hq"], out["total"]) == (True, 2, False, 186_000 + sum(5000 + i for i in range(31) if i != 20))
    assert {e["source_id"] for e in db.store} == {"dsales:2026-11:SB-PD001", "dsales:2026-11:SB-PD003"}
    db.store.append({"id": "oct", "source_id": "dsales:2026-10:SB-PD001", "description": "ยอดเขียน 17,040", "acc_lines": []})
    db.rows = month_rows(twai_money=7000)                                       # a late correction on ยอดขายรายวัน
    again = rs.book_month("สระบุรี", M, today=date(2026, 12, 3))
    assert again["replaced"] == 2 and len([e for e in db.store if e["source_id"].startswith("dsales:2026-11:")]) == 2
    twai = next(e for e in db.store if e["source_id"] == "dsales:2026-11:SB-PD001")
    assert twai["acc_lines"][0]["debit"] == 31 * 7000
    assert any(e["id"] == "oct" for e in db.store)                              # October (HQ's) is never touched


def test_a_dry_run_writes_nothing_and_shows_the_routes(db):
    out = rs.book_month("สระบุรี", M, dry_run=True, today=date(2026, 11, 20))  # even before the month ends
    assert out["dry_run"] and not out["written"] and db.writes == 0 and not db.store
    r = next(x for x in out["routes"] if x["code"] == "SB-PD001")
    assert (r["truck_no"], r["vehicle_id"], r["own_days"], r["spare_days"], r["money"]) == ("27", "v27", 29, 2, 186_000)
    assert out["skipped"][0]["name"] == "หนึ่ง ชื่นชม"


def test_refusals_kaeng_khoi_an_unfinished_month_and_hq_months(db):
    with pytest.raises(ac.InvalidEntry, match="แก่งคอย"):
        rs.book_month("แก่งคอย", M, today=date(2026, 12, 3))
    with pytest.raises(ac.InvalidEntry, match="ยังไม่จบ"):
        rs.book_month("สระบุรี", M, today=date(2026, 11, 25))
    with pytest.raises(ac.InvalidEntry, match="HQ"):
        rs.book_month("สระบุรี", "2026-10", today=date(2026, 12, 3))
    db.dsm = [{"month": M, "code": "SB-PD001", "vehicle_id": "v27"}]           # HQ's November imported: the month is HQ's
    with pytest.raises(rs.HqMonth):
        rs.book_month("สระบุรี", M, today=date(2026, 12, 3))
    assert not db.store
    assert rs.book_month("สระบุรี", M, force=True, today=date(2026, 12, 3))["entries"] == 2      # the owner confirmed


def test_hq_entries_without_the_mark_make_the_month_hqs(db):
    db.store = [{"id": "h", "source_id": "dsales:2026-11:SB-PD001", "description": "ยอดเขียน 17,040 + น้ำมัน 29,740", "acc_lines": []}]
    with pytest.raises(rs.HqMonth):
        rs.book_month("สระบุรี", M, today=date(2026, 12, 3))
    assert rs.auto_book(today=date(2026, 12, 3)) is None and db.store[0]["id"] == "h"


def test_the_background_job_books_once_and_again_only_when_the_figures_change(db, monkeypatch):
    assert rs.auto_book(today=date(2026, 11, 25)) is None and db.writes == 0   # the month has not ended
    rs._auto["at"] = 0.0
    out = rs.auto_book(today=date(2026, 11, 26))
    assert out["entries"] == 2 and db.writes == 1
    assert rs.auto_book(today=date(2026, 11, 26)) is None                       # once an hour at most
    rs._auto["at"] = 0.0
    assert rs.auto_book(today=date(2026, 11, 27)) is None and db.writes == 1    # same figures: nothing written
    db.rows = month_rows(twai_money=6100)
    rs._auto["at"] = 0.0
    assert rs.auto_book(today=date(2026, 11, 28))["entries"] == 2 and db.writes == 2
    assert len(db.store) == 2


def test_the_job_waits_for_the_25th_then_books_after_the_grace_days(db):
    db.rows = month_rows(last_day=False)
    assert rs.auto_book(today=date(2026, 11, 27)) is None and db.writes == 0
    rs._auto["at"] = 0.0
    assert rs.auto_book(today=date(2026, 12, 2))["entries"] == 2


def test_the_job_never_raises(db, monkeypatch):
    monkeypatch.setattr(rs, "_read", lambda month: 1 / 0)
    assert rs.auto_book(today=date(2026, 12, 3)) is None


def test_the_minute_loop_runs_the_route_sales_job(monkeypatch):
    from app import mgr_jobs
    called = []
    monkeypatch.setattr(rs, "auto_book", lambda: called.append(1))
    monkeypatch.setattr(mgr_jobs, "close_loans", lambda: 0)
    monkeypatch.setattr(mgr_jobs, "retry_line_media", lambda: 0)
    monkeypatch.setattr(mgr_jobs.mgr, "has_v12", lambda: False)
    from app import cartrack
    monkeypatch.setattr(cartrack, "nightly", lambda: None)
    mgr_jobs.tick()
    assert called == [1]


# ------------------------------------------------------------------ the checklist row
def test_the_checklist_row_is_ticked_only_when_the_month_is_booked_and_only_for_saraburi():
    rows = {f["key"]: f for f in ac.feed_status(None, {}, {})}
    assert rows["route_sales"]["state"] == "pending" and "อัตโนมัติ" in rows["route_sales"]["note"]
    assert rows["route_sales"]["th"] == "ยอดขายสายรถ (โปรแกรม)"
    done = {f["key"]: f for f in ac.feed_status(2, {"driver_sales": (31, 4_066_665.0)}, {})}["route_sales"]
    assert (done["state"], done["entries"], done["total"]) == ("auto", 31, 4_066_665.0)
    assert "route_sales" not in {f["key"] for f in ac.feed_status(1, {}, {})}               # a monthly row: the second half
    assert "route_sales" not in {f["key"] for f in ac.feed_status(None, {}, {}, branch="แก่งคอย")}
    assert {f["key"]: f for f in ac.feed_status(None, {}, {})}["truck_bill"]["state"] == "auto"      # the other program rows as before


# ------------------------------------------------------------------ the owner's button
def test_only_the_owner_rebooks_a_month(monkeypatch):
    from app import main
    object.__setattr__(main.settings, "app_token", "secret")
    monkeypatch.setattr(main.supabase, "configured", lambda: True)
    calls = []

    def book(branch, month, dry_run=False, force=False):
        calls.append((branch, month, dry_run, force))
        if month == "2026-10" and not force:
            raise rs.HqMonth("เดือนนี้ลงจากข้อมูล HQ แล้ว")
        return {"entries": 30, "total": 1.0}
    monkeypatch.setattr(rs, "book_month", book)
    everything = list(users.MENUS)
    monkeypatch.setattr(users, "session_user", lambda t: {"id": 1, "name": "บัญชี", "username": "acc1", "menus": everything} if t == "u_all"
                        else {"id": 2, "name": "เจ้าของ", "username": "boss", "menus": [], "role": "owner"} if t == "u_boss" else None)
    c = TestClient(main.app)
    body = {"month": M}
    assert c.post("/api/accounts/route-sales", json=body, headers={"X-App-Token": "u_all"}).status_code == 403
    assert c.post("/api/accounts/route-sales", json=body).status_code == 403
    assert calls == []
    assert c.post("/api/accounts/route-sales", json=body, headers={"X-App-Token": "u_boss"}).json() == {"entries": 30, "total": 1.0}
    r = c.post("/api/accounts/route-sales", json={"month": "2026-10"}, headers={"X-App-Token": "secret"})
    assert r.status_code == 409 and "HQ" in r.json()["detail"]
    assert c.post("/api/accounts/route-sales", json={"month": "2026-10", "force": True}, headers={"X-App-Token": "secret"}).status_code == 200
    assert calls == [("สระบุรี", M, False, False), ("สระบุรี", "2026-10", False, False), ("สระบุรี", "2026-10", False, True)]
