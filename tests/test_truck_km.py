"""app/truck_km.py: km, litres and km per litre by pay month, and the odometers waiting for the owner."""
from datetime import date

import pytest

from app import truck_km as T
from app.service_plan import InvalidPlan

DONE = date(2026, 12, 29)
V = "11111111-1111-1111-1111-111111111111"


def fill(day, litres=50.0, baht=2000.0, km=None, state=None, seq=0, id=None):
    return {"id": id or int(day[8:10]), "day": day, "seq": seq, "litres": litres, "baht": baht, "odometer_km": km, "odo_state": state or ("pending" if km else None)}


def row(fills, gps=None, other=0.0, today=DONE):
    return T.month_row("2026-12", fills, gps, other, today=today)


def test_gps_km_over_every_litre_of_the_month():
    r = row([fill("2026-11-26"), fill("2026-12-25", 100, 4000)], {"km": 1200.0, "gps_from": "2025-09-25", "last_day": "2026-12-25"})
    assert (r["km"], r["source"], r["km_per_litre"], r["baht_per_km"], r["partial"], r["open"]) == (1200.0, "gps", 8.0, 5.0, False, False)


def test_a_gps_box_fitted_mid_month_counts_only_the_litres_since():
    r = row([fill("2026-11-28"), fill("2026-12-15", 50)], {"km": 400.0, "gps_from": "2026-12-11", "last_day": "2026-12-24"})
    assert r["partial"] and r["since"] == "2026-12-11" and r["km_per_litre"] == 8.0 and r["litres"] == 100


def test_bill_odometers_use_the_litres_after_the_first_reading():
    r = row([fill("2026-11-26"), fill("2026-11-27", 40, km=1000), fill("2026-12-05", 30), fill("2026-12-20", 70, km=1900), fill("2026-12-24", 45)])
    assert (r["km"], r["source"], r["since"], r["until"]) == (900.0, "bill", "2026-11-27", "2026-12-20")
    assert r["window_litres"] == 100 and r["km_per_litre"] == 9.0 and r["pending"] and not r["rough"]


def test_a_misread_figure_is_not_used_and_a_confirmed_one_is_not_pending():
    r = row([fill("2026-12-01", km=1000, state="ok"), fill("2026-12-08", km=9999, state="no"), fill("2026-12-10", km=1450, state="ok")])
    assert r["km"] == 450 and not r["pending"] and r["rough"]


def test_figures_that_go_back_give_no_km():
    r = row([fill("2026-12-01", km=2000), fill("2026-12-10", km=1450)])
    assert r["km"] is None and r["km_per_litre"] is None and r["problem"]


def test_no_reading_says_so_and_other_fuel_stops_the_km_per_litre():
    assert row([fill("2026-12-01"), fill("2026-12-10", km=1450)])["km"] is None
    r = row([fill("2026-12-01", km=1000), fill("2026-12-20", km=1450)], other=8000.0)
    assert r["km"] == 450 and r["km_per_litre"] is None and r["baht_per_km"] is None and r["other_baht"] == 8000


def test_other_fuel_leaves_the_bangchak_entries_out():
    lines = [{"debit": 100, "credit": 0, "entry": {"entry_date": "2026-11-26", "source_id": "cashfuel:2026-12:สระบุรี:1"}},
             {"debit": 50, "credit": 0, "entry": {"entry_date": "2026-12-26", "source_id": "fuel:pt:2027-01:x"}},
             {"account": "1400", "debit": 3.5, "credit": 0, "entry": {"entry_date": "2026-12-26", "source_id": "fuel:pt:2027-01:x"}},
             {"account": "1400", "debit": 700, "credit": 0, "entry": {"entry_date": "2026-12-26", "source_id": "event:1"}},
             {"debit": 999, "credit": 0, "entry": {"entry_date": "2026-12-25", "source_id": "fuel:bangchak:2026-12:NM:x"}}]
    assert T.sum_other(lines) == {"2026-12": 100.0, "2027-01": 53.5}


def test_confirming_needs_every_figure_and_an_order():
    rows = [fill("2026-12-01", km=1000), fill("2026-12-10", km=1450), fill("2026-12-20", km=2000)]
    ok = T.clean_confirm(rows, [{"id": 1, "km": "1,000"}, {"id": 10, "km": ""}, {"id": 20, "km": 2100}])
    assert [(x["km"], x["state"]) for x in ok] == [(1000, "ok"), (None, "no"), (2100, "ok")]
    with pytest.raises(InvalidPlan):
        T.clean_confirm(rows, [{"id": 1, "km": 1000}])
    with pytest.raises(InvalidPlan):
        T.clean_confirm(rows, [{"id": 1, "km": 1000}, {"id": 10, "km": 900}, {"id": 20, "km": 2100}])


class Db:
    def __init__(self, readings):
        self.fills = [{**fill("2026-12-01", km=1000), "vehicle_id": V, "month": "2026-12"}, {**fill("2026-12-20", km=2000), "vehicle_id": V, "month": "2026-12"}]
        self.readings, self.inserted = readings, []

    def select_all(self, table, params, **_k):
        if table == "fuel_fills":
            return [x for x in self.fills if x["odo_state"] == "pending"]
        return self.readings if table == "km_readings" else []

    def update(self, table, match, values):
        next(x for x in self.fills if f"eq.{x['id']}" == match["id"]).update(values)

    def insert(self, table, rows):
        self.inserted += rows
        return rows


@pytest.mark.parametrize("readings, sent", [([], 1), ([{"id": 1, "km": 1500, "end_date": "2026-12-16"}], 1), ([{"id": 1, "km": 2050, "end_date": "2026-12-21"}], 0)])
def test_confirm_sends_the_latest_figure_to_the_plan(monkeypatch, readings, sent):
    db = Db(readings)
    for name in ("select_all", "update", "insert"):
        monkeypatch.setattr(T.supabase, name, getattr(db, name))
    out = T.confirm({"vehicle_id": V, "month": "2026-12", "readings": [{"id": 1, "km": 1000}, {"id": 20, "km": 2000}]})
    assert out["saved"] == 2 and out["trucks"] == [] and [x["odo_state"] for x in db.fills] == ["ok", "ok"]
    assert [(r["km"], r["end_date"], r["notes"]) for r in db.inserted] == [(2000, "2026-12-20", T.KM_NOTE)] * sent


def test_a_latest_figure_below_one_already_written_is_refused_and_stays_waiting(monkeypatch):
    db = Db([{"id": 1, "km": 2500, "end_date": "2026-12-16"}])
    for name in ("select_all", "update", "insert"):
        monkeypatch.setattr(T.supabase, name, getattr(db, name))
    with pytest.raises(InvalidPlan):
        T.confirm({"vehicle_id": V, "month": "2026-12", "readings": [{"id": 1, "km": 1000}, {"id": 20, "km": 2000}]})
    assert db.inserted == [] and {x["odo_state"] for x in db.fills} == {"pending"}


def test_the_odometer_menu_reaches_the_waiting_list_only():
    from app import users
    assert users.allowed(["odometers"], "/api/plan/odometer-pending")
    assert not users.allowed(["odometers"], "/api/plan/truck-km/x")
