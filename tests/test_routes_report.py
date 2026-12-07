from app.routes_report import month_range, summarize
from datetime import date


def test_month_range():
    assert month_range("2026-01") == (date(2025, 12, 26), date(2026, 1, 25))


def test_summarize_profit_status_and_shared_truck():
    rows = [
        {"month": "2026-07", "vehicle_id": "v1", "name": "ก ข", "gross_sales": 100000, "sales_written": 90000, "fuel_card": 8000, "fuel_cash": 2000,
         "total_pay": 12000, "days": 30, "bags": 0, "fuel_complete": True},
        {"month": "2026-07", "vehicle_id": "v1", "name": "ค ง", "gross_sales": 20000, "sales_written": 20000, "fuel_card": 1000, "fuel_cash": None,
         "total_pay": 3000, "days": 5, "bags": 0, "fuel_complete": True},
        {"month": "2026-02", "vehicle_id": "v1", "name": "ก ข", "gross_sales": 50000, "sales_written": 50000, "fuel_card": 0, "fuel_cash": None,
         "total_pay": 9000, "days": 28, "bags": 0, "fuel_complete": False},
    ]
    out = summarize(rows, {("2026-07", "v1"): 5000}, {("2026-07", "v1"): 3000}, {"v1": {"vehicle_number": "38", "plate_number": "84-7169"}}, {"v1": "สำรวย อสุรินทร์"})
    assert [m["status"] for m in out["months"]] == ["short", "ok"]
    x = out["trucks"][0]["months"]["2026-07"]
    assert (x["sales"], x["fuel"], x["pay"], x["repairs"], x["profit"]) == (120000, 11000, 15000, 5000, 89000)
    assert x["drivers"] == ["ก ข", "ค ง"] and x["fuel_per_km"] == round(11000 / 3000, 2) and out["trucks"][0]["driver_now"] == "สำรวย อสุรินทร์"


# ---------------------------------------------------------------- from 11/2569: IceBox's own data (owner, 7 Dec 2026)
def _route(vid, code, name, own, spare=0.0, missing=(), spare_days=(), eid=None, truck="9"):
    return {"employee_id": eid or code, "code": code, "name": name, "vehicle_id": vid, "truck_no": truck, "own_money": own, "spare_money": spare,
            "money": own + spare, "own_days": ["2026-11-01"] * 3, "spare_days": list(spare_days), "missing": list(missing)}


CARD_OK = {"by_vehicle": {"v1": 1000.0, "v2": 500.0}, "stand_in": {"v1": 200.0}, "lack_by_branch": {"สระบุรี": []}, "estimated": []}
CASH_OK = {"halves": {1: {"state": "ok"}, 2: {"state": "ok"}},
           "lines": {"v1": [{"day": "2026-11-02", "amount": 300.0, "driver_name": "นายเอ ใจดี"}],
                     "v9": [{"day": "2026-11-03", "amount": 400.0, "driver_name": "นายเอ  ใจดี"},      # his fill in another truck: to his own
                            {"day": "2026-11-04", "amount": 50.0, "driver_name": "ช่างบี"}],          # someone else's: stays on v9
                     "v2": [{"day": "2026-11-05", "amount": 70.0, "driver_name": "นายเอ ใจดี"}]}}     # a day he was สำรองขับ: stays on v2


def test_icebox_month_sales_fuel_and_pay_per_truck():
    from app import routes_report as rr
    routes = [_route("v1", "SB-PD001", "นายเอ ใจดี", 10000, 2000, spare_days=["2026-11-05"]), _route("v2", "SB-PD002", "นายซี", 5000)]
    rows, ov = rr.icebox_rows("2026-11", routes, CARD_OK, CASH_OK, {"SB-PD001": 900.0, "SB-PD002": 400.0}, pay_closed=True)
    a = next(r for r in rows if r["vehicle_id"] == "v1")
    assert a["gross_sales"] == 12000 and a["sales_written"] == 10000              # stand-in days stay in the truck's sales
    assert a["fuel_card"] == 1200 and a["fuel_cash"] == 700                       # card + the stand-in's card fills; cash 300 + 400
    assert a["total_pay"] == 900
    b = next(r for r in rows if r["vehicle_id"] == "v2")
    assert b["fuel_cash"] == 70 and ov == {"status": "ok", "issues": []}
    out = rr.summarize(rows, {}, {}, {"v1": {"vehicle_number": "1"}, "v2": {"vehicle_number": "2"}}, {}, {"2026-11": ov})
    assert out["months"][0]["source"] == "icebox" and out["months"][0]["status"] == "ok"
    assert out["trucks"][0]["months"]["2026-11"]["profit"] == 12000 - 1900 - 900


def test_two_routes_on_one_truck_share_its_fuel_by_sales():
    from app import routes_report as rr
    routes = [_route("v1", "A", "เอ", 3000), _route("v1", "B", "บี", 1000)]
    rows, _ = rr.icebox_rows("2026-11", routes, {"by_vehicle": {"v1": 800.0}, "lack_by_branch": {"สระบุรี": []}}, {"halves": {1: {"state": "ok"}, 2: {"state": "ok"}}},
                             {}, pay_closed=True)
    assert sorted(r["fuel_card"] for r in rows) == [200, 600]                     # never counted twice


def test_icebox_month_status_names_what_is_missing():
    from app import routes_report as rr
    routes = [_route("v1", "A", "เอ ใจดี", 3000, missing=["2026-11-20", "2026-11-21"])]
    rows, ov = rr.icebox_rows("2026-11", routes, {"by_vehicle": {}, "lack_by_branch": {"สระบุรี": ["PT"]}}, {"halves": {1: {"state": "ok"}, 2: {"state": "pending"}}},
                              {}, pay_closed=False)
    assert ov["status"] == "short" and len(ov["issues"]) == 4                     # card first; pay, cash, sales listed too
    assert rows[0]["note"] == "ไม่มียอด 2 วัน"
    # the route ended on the 19th (owner: #9 moved to a หน้าโรง truck): the later days are not missing sales
    rows, ov = rr.icebox_rows("2026-11", routes, {"by_vehicle": {}, "lack_by_branch": {"สระบุรี": []}}, {"halves": {1: {"state": "ok"}, 2: {"state": "ok"}}},
                              {}, pay_closed=True, route_until={"A": "2026-11-19"})
    assert ov["status"] == "ok" and rows[0]["note"] == "ขับสายถึง 19/11"
