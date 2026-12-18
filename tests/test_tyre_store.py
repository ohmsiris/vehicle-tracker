import sys
from datetime import date
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import tyre_store as ts
from app.tyres import InvalidTyre

TODAY = date(2026, 11, 5)
SIX_SPEC = {"front_size": "7.50R16", "rear_size": "7.50R16", "wheels": 6}


def tyre(i, pos, size="215/75R17", brand="Bridgestone"):
    return {"id": f"t{i}", "position": pos, "size": size, "brand": brand, "notes": None}


def six_current():
    return {p: tyre(i, p) for i, p in enumerate(("FL", "FR", "RLO", "RLI", "RRI", "RRO"))}


def test_the_usual_six_wheeler_job_fronts_to_rear_inner_and_new_fronts():
    cur = six_current()
    data = {"done_on": "2026-11-01", "km": 250_000,
            "wheels": {"RLI": {"action": "move", "from": "FL"}, "RRI": {"action": "move", "from": "FR"},
                       "FL": {"action": "new", "size": "215/75R17", "brand": "Michelin", "price": "5200"}, "FR": {"action": "new", "size": "215/75R17"}},
            "removed": {"t3": {"reason": "worn", "to": "scrap"}, "t4": {"reason": "worn", "to": "spare"}}}
    job = ts.clean_job(data, cur, 6, None, TODAY)
    assert sorted((t["id"], dst) for t, dst in job["moves"]) == [("t0", "RLI"), ("t1", "RRI")]
    assert sorted((t["id"], r["to"]) for t, r in job["removed"]) == [("t3", "scrap"), ("t4", "spare")]     # the old inner rears came off
    assert [a["position"] for a in job["added"]] == ["FL", "FR"] and job["added"][0]["price"] == 5200


def test_a_tyre_left_without_a_wheel_must_say_why_and_where():
    cur = six_current()
    data = {"done_on": "2026-11-01", "wheels": {"RLI": {"action": "move", "from": "FL"}, "FL": {"action": "new", "size": "215/75R17"}}}
    with pytest.raises(InvalidTyre):
        ts.clean_job(data, cur, 6, None, TODAY)                      # the old RLI (t3) is not accounted for
    data["removed"] = {"t3": {"reason": "burst"}}
    with pytest.raises(InvalidTyre):
        ts.clean_job(data, cur, 6, None, TODAY)                      # no destination
    data["removed"] = {"t3": {"reason": "burst", "to": "scrap"}}
    assert len(ts.clean_job(data, cur, 6, None, TODAY)["removed"]) == 1


def test_a_spare_from_the_store_needs_a_size_and_a_tyre_cannot_be_in_two_places():
    cur = {"FL": tyre(1, "FL", "205/70R15"), "RL": tyre(2, "RL", "225/75R14")}
    with pytest.raises(InvalidTyre):
        ts.clean_job({"done_on": "2026-11-01", "wheels": {"RR": {"action": "spare"}}}, cur, 4, None, TODAY)
    job = ts.clean_job({"done_on": "2026-11-01", "wheels": {"RR": {"action": "spare", "size": "225/75 R14"}}}, cur, 4, None, TODAY)
    assert job["added"][0]["source"] == "spare" and job["added"][0]["size"] == "225/75R14"
    with pytest.raises(InvalidTyre):                                  # RL kept in place AND moved to RR
        ts.clean_job({"done_on": "2026-11-01", "wheels": {"RR": {"action": "move", "from": "RL"}}}, cur, 4, None, TODAY)


def test_sizes_stay_on_their_axle_in_a_job():
    spec = {"front_size": "205/70R15", "rear_size": "225/75R14"}
    cur = {"FL": tyre(1, "FL", "205/70R15"), "RL": tyre(2, "RL", "225/75R14")}
    with pytest.raises(InvalidTyre):
        ts.clean_job({"done_on": "2026-11-01", "wheels": {"FR": {"action": "move", "from": "RL"}, "RL": {"action": "new"}}}, cur, 4, spec, TODAY)
    with pytest.raises(InvalidTyre):
        ts.clean_job({"done_on": "2026-11-01", "wheels": {"FR": {"action": "spare", "size": "225/75R14"}}}, cur, 4, spec, TODAY)


def test_a_count_returns_what_is_missing_or_extra():
    counted = {("225/75R14", "D-Max"): 1, ("205/70R15", "D-Max"): 3, ("7.50R16", "Hino"): 2, ("225/75R14", "Revo"): 2}
    on_hand = {("225/75R14", "D-Max"): 2, ("205/70R15", "D-Max"): 3, ("225/75R14", "Revo"): 2}
    assert ts.count_diffs(counted, on_hand) == [{"size": "225/75R14", "fit": "D-Max", "counted": 1, "expected": 2, "diff": -1},
                                                {"size": "7.50R16", "fit": "Hino", "counted": 2, "expected": 0, "diff": 2}]


DMAX = {"id": "v21", "vehicle_number": "21", "plate_number": "1ฒฒ 1987", "make": "ISUZU", "model": "D-Max 2.5"}
DMAX2 = {"id": "v1", "vehicle_number": "1", "plate_number": "1ฒถ 8966", "make": "ISUZU", "model": "D-Max 1.9"}
REVO = {"id": "v55", "vehicle_number": "55", "plate_number": "3ฒฆ-8584", "make": "TOYOTA", "model": "Hilux Revo 2.4"}
NLR = {"id": "v50", "vehicle_number": "50", "plate_number": "2ฒฉ 3728", "make": "ISUZU", "model": "NLR"}
OLD = {"id": "vb", "vehicle_number": "บพ 1093", "plate_number": "บพ 1093", "make": "TOYOTA", "model": None, "nickname": "หัวน้ำเงิน"}
SMALL = {"front_size": "205/70R15", "rear_size": "225/75R14"}


def test_a_wheel_belongs_to_its_model_line_unless_the_truck_has_its_own():
    assert [ts.model_fit(v) for v in (DMAX, DMAX2, REVO, NLR, OLD)] == ["D-Max", "D-Max", "Revo", "NLR", "หัวน้ำเงิน"]
    own = {**SMALL, "rear_fit": "D-Max #21 เพลาลอย"}
    assert ts.wheel_fit(DMAX, own, "FL") == "D-Max" and ts.wheel_fit(DMAX, own, "RR") == "D-Max #21 เพลาลอย"
    assert ts.wheel_fit(DMAX, own, "?") == "D-Max #21 เพลาลอย"                       # a wheel not known counts as a rear one
    assert ts.wheel_fit(REVO, SMALL, "RL") == "Revo"


def test_which_trucks_a_line_fits_and_the_trucks_of_that_model_it_does_not():
    specs = [{"vehicle_id": "v21", **SMALL, "rear_fit": "D-Max #21 เพลาลอย"}, {"vehicle_id": "v1", **SMALL}, {"vehicle_id": "v55", **SMALL},
             {"vehicle_id": "v50", "front_size": "225/75R15", "rear_size": "225/75R15"}]
    t = ts.fit_trucks([DMAX, DMAX2, REVO, NLR], specs)
    assert sorted(t) == [("205/70R15", "D-Max"), ("205/70R15", "Revo"), ("225/75R14", "D-Max"), ("225/75R14", "D-Max #21 เพลาลอย"),
                         ("225/75R14", "Revo"), ("225/75R15", "NLR")]
    assert ts.fits_text("D-Max", t[("225/75R14", "D-Max")]) == "ล้อหลัง #1 (ยกเว้น #21)"
    assert ts.fits_text("D-Max", t[("205/70R15", "D-Max")]) == "ล้อหน้า #1 #21"
    assert ts.fits_text("NLR", t[("225/75R15", "NLR")]) == "ทุกล้อ #50"
    many = {"front": [], "rear": [{**DMAX2, "id": f"x{i}", "vehicle_number": str(i)} for i in range(8)], "except": [DMAX]}
    assert ts.fits_text("D-Max", many) == "ล้อหลัง D-Max 8 คัน (ยกเว้น #21)"


def test_balances_and_the_rims_waiting_oldest_first():
    moves = [{"size": "205/70R15", "fit": "D-Max", "state": "ready", "qty": 4, "moved_on": "2026-12-18"},
             {"size": "205/70R15", "fit": "D-Max", "state": "redo", "qty": 2, "moved_on": "2026-12-18"},
             {"size": "205/70R15", "fit": "D-Max", "state": "redo", "qty": 1, "moved_on": "2026-12-20"},
             {"size": "205/70R15", "fit": "D-Max", "state": "redo", "qty": -1, "moved_on": "2026-12-21"},
             {"size": "205/70R15", "fit": "D-Max", "state": "ready", "qty": 1, "moved_on": "2026-12-21"}]
    assert ts.balances(moves) == {("205/70R15", "D-Max", "ready"): 5, ("205/70R15", "D-Max", "redo"): 2}
    assert [(u["since"], u["days"]) for u in ts.redo_units(moves, date(2026, 12, 22))] == [("2026-12-18", 4), ("2026-12-20", 2)]


def test_a_tyre_bill_line_is_suggested_from_its_size():
    redo = {("205/70R15", "D-Max"): 2}
    trucks = {("225/75R14", "D-Max"): 29, ("225/75R14", "Revo"): 3, ("205/70R15", "D-Max"): 30}
    assert ts.suggest_bill_line("เอาล้อมา 205/70R15 BRIDGESTONE", 2, redo, trucks) == {"action": "refit", "size": "205/70R15", "fit": "D-Max", "qty": 2}
    assert ts.suggest_bill_line("ยาง 225/75 R14 Duraturn", "4", redo, trucks) == {"action": "purchase", "size": "225/75R14", "fit": "D-Max", "qty": 4}
    assert ts.suggest_bill_line("ค่าถอดใส่", None, redo, trucks) == {"action": "skip", "size": "", "fit": "", "qty": 1}
    assert ts.suggest_bill_line("ยาง 7.50-16", 1, redo, trucks)["fit"] == ""                    # a size no truck uses: the owner picks the line


def test_store_sizes_include_big_truck_bias_sizes():
    assert ts.store_size("ยาง 7.50-16 14PR") == "7.50-16" and ts.store_size("7.50R16") == "7.50-16" and ts.store_size("225/75 R14") == "225/75R14"
    assert ts.store_size("215/75R17.5") == "215/75R17.5" and ts.store_size("ยางใน") == ""
