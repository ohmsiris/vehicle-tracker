"""ยอดขายรายวัน: days that look mistyped (owner, 29 Dec 2026)."""
from datetime import date, timedelta

import pytest

from app import driver_days as dd, home, sales_check as sc, users

A, B = "00000000-0000-4000-8000-00000000000a", "00000000-0000-4000-8000-00000000000b"


def typed(emp, first, n, prices, wobble=20):
    """n plausible days: different bags every day, money = what the bags bring, give or take."""
    out = []
    for i in range(n):
        qty = {"lod": 35 + i * 7 % 23, "lek": 10 + i * 5 % 9, "mo": 28 + i * 3 % 17}
        money = sum(prices[k] * v for k, v in qty.items()) + (wobble if i % 2 else -wobble)
        out.append({"employee_id": emp, "day": (date.fromisoformat(first) + timedelta(days=i)).isoformat(), "qty": qty, "money": money, "spare": False})
    return out


PRICES = {"lod": 34, "lek": 42, "mo": 38}


def test_a_slipped_digit_is_flagged_and_an_ordinary_or_small_day_is_not():
    rows = typed(A, "2026-11-26", 30, PRICES)
    assert sc.flags(rows, "2026-11-26", {}) == []
    right = rows[28]["money"]
    rows[28]["money"] = 339                                                      # 24/12/2026: 339 for 3,390
    rows[5] = {**rows[5], "qty": {"lod": 10, "lek": 4}, "money": 510}            # a short day whose bags agree
    got = sc.flags(rows, "2026-11-26", {})
    assert [(f["day"], f["kind"], f["money"]) for f in got] == [("2026-12-24", "off", 339.0)]
    assert abs(got[0]["expected"] - right) < 60 and got[0]["diff"] == pytest.approx(339 - got[0]["expected"], abs=0.01)


def test_bags_typed_wrong_and_figures_left_out_are_flagged():
    rows = typed(A, "2026-11-26", 30, PRICES)
    rows[3]["qty"]["lod"] *= 10
    rows[7]["qty"], rows[9]["money"] = {}, None
    rows[11] = {**rows[11], "qty": {}, "money": 0}                               # a day off typed as 0 is a figure, not a slip
    rows[13] = {**rows[13], "money": 100000, "spare": True}                      # a spare's day counts for nobody
    assert {f["day"][8:]: f["kind"] for f in sc.flags(rows, "2026-11-26", {})} == {"29": "off", "03": "no_qty", "05": "no_money"}


def test_several_wrong_days_do_not_pull_the_prices_off():
    rows = typed(A, "2026-11-26", 30, PRICES)
    for i in (2, 8, 14, 20, 26):
        rows[i]["money"] *= 10
    know = sc.learn(rows)
    assert all(abs(know["prices"][k] - p) < 3 for k, p in PRICES.items())
    assert len(sc.flags(rows, "2026-11-26", {})) == 5


def test_a_new_driver_is_only_warned_about_a_gross_slip():
    rows = typed(B, "2026-12-20", 4, {"lod": 40, "lek": 45, "mo": 42})
    assert sc.flags(rows, "2026-12-20", {}) == []
    rows[2]["money"] /= 10
    assert [f["day"] for f in sc.flags(rows, "2026-12-20", {})] == ["2026-12-22"]


def test_checked_days_stay_quiet_only_while_the_figures_stand():
    rows = typed(A, "2026-11-26", 30, PRICES)
    rows[28]["money"] = 5000
    check = {(A, "2026-12-24"): {"money": "5000.00", "qty": dict(rows[28]["qty"]), "checked_by": "บัญชี", "checked_at": "2026-12-29T10:00:00Z"}}
    assert sc.flags(rows, "2026-11-26", check)[0]["checked"] == {"by": "บัญชี", "at": "2026-12-29T10:00:00Z"}
    rows[28]["money"] = 500
    assert sc.flags(rows, "2026-11-26", check)[0]["checked"] is None


@pytest.fixture
def db(monkeypatch):
    tables = {"route_driver_days": typed(A, "2026-10-26", 61, PRICES), "route_day_checks": [], "drivers": [], "vehicles": [], "sale_routes": [],
              "sale_drivers": [], "route_driver_settings": [], "employees": [{"id": A, "code": "SB-PD022", "full_name": "ก ข", "nickname": "ประสงค์",
                                                                              "branch": "สระบุรี", "position": dd.POSITION}]}
    tables["route_driver_days"][59]["money"] = 339

    def rows(table, params):
        out = tables[table]
        for key in ("day", "and"):
            for cond in str(params.get(key) or "").strip("()").replace("day.", "").split(","):
                op, _, v = cond.partition(".")
                out = [r for r in out if not v or {"gte": r["day"] >= v, "lte": r["day"] <= v, "lt": r["day"] < v, "eq": r["day"] == v}[op]]
        if table == "employees" and params.get("position"):
            out = [r for r in out if f"eq.{r['position']}" == params["position"]]
        return [dict(r) for r in out]
    monkeypatch.setattr(dd.supabase, "select_all", rows)
    monkeypatch.setattr(dd.supabase, "select", rows)

    def insert(table, new, on_conflict=None, **_):
        assert (table, on_conflict) == ("route_day_checks", "employee_id,day")   # nothing but the check is ever written
        tables[table] = new
        return new
    monkeypatch.setattr(dd.supabase, "insert", insert)
    monkeypatch.setattr(dd.supabase, "delete", lambda table, match: tables.update({table: []}) if table == "route_day_checks" else pytest.fail(table))
    return tables


def test_the_page_the_list_and_the_home_line_agree_and_a_check_clears_them(db):
    ov = dd.overview("2026-12", 0)
    assert [(f["day"], f["nickname"], f["money"]) for f in ov["flags"]] == [("2026-12-24", "ประสงค์", 339.0)]
    assert ov["drivers"][0]["filled"] == 30 and ov["summary"][0]["days_worked"] == 30          # the days before the month are learned from, not counted
    sheet = dd.sheet(A, "2026-12", 0)
    assert abs(sheet["know"]["prices"]["lod"] - 34) < 3 and not any(r["checked"] for r in sheet["rows"])
    line = home.todo_sales_check(dd.home_flags(date(2026, 12, 29)))
    assert [(i["title"], i["level"], i["link"]) for i in line] == [("ยอดขายรายวันควรตรวจกับใบกระดาษ 1 วัน (12/2026)", "warn", "#driver-days//2026-12")]
    assert line[0]["detail"].startswith("ประสงค์ 24/12 ลง 339.00 ควรราว ")
    assert dd.set_checked(A, "2026-12-24", True, "บัญชี")["checked"]["by"] == "บัญชี"
    assert dd.overview("2026-12", 0)["flags"][0]["checked"]["by"] == "บัญชี" and dd.home_flags(date(2026, 12, 29)) == []
    assert [r["day"] for r in dd.sheet(A, "2026-12", 0)["rows"] if r["checked"]] == ["2026-12-24"]
    assert dd.set_checked(A, "2026-12-24", False, "บัญชี") == {"checked": None} and len(dd.home_flags(date(2026, 12, 29))) == 1


def test_the_page_works_before_the_table_exists(db, monkeypatch):
    real = dd.supabase.select_all

    def gone(table, params):
        if table == "route_day_checks":
            raise dd.supabase.SupabaseError("no such table")
        return real(table, params)
    monkeypatch.setattr(dd.supabase, "select_all", gone)
    assert len(dd.overview("2026-12", 0)["flags"]) == 1 and dd.sheet(A, "2026-12", 0)["rows"]


def test_pay_does_not_read_the_check():
    import pathlib
    for f in pathlib.Path("app").glob("pay*.py"):
        assert "sales_check" not in f.read_text(encoding="utf-8") and "route_day_checks" not in f.read_text(encoding="utf-8")
    assert users.allowed(["driver_days"], "/api/driver-days/abc/checked")
