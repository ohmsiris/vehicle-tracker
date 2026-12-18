import sys
from datetime import date
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import tyres as ty

TODAY = date(2026, 11, 5)


def test_sizes_are_written_one_way():
    assert ty.norm_size("ยางเรเดียล 225/75R14 MICHELIN XCD2") == "225/75R14"
    assert ty.norm_size("205/70 R15") == "205/70R15"
    assert ty.norm_size("225/75-15") == "225/75R15"
    assert ty.norm_size("ยางใน") == ""


def test_tyre_lines_are_told_apart_from_rubber_parts():
    assert ty.is_tyre_line("ยางเรเดียล 225/75R14 MICHELIN XCD2")
    assert ty.is_tyre_line("ยางเรเดียล 205/70R15 BRIDGESTONE DURAVIS R611")
    assert ty.is_tyre_line("ขางเรเดียล 225/75R14 MICHELIN XCD2")             # misread word: the size still says tyre
    assert ty.is_tyre_line("MICHELIN 225/75 R14 XCD2") and ty.is_tyre_line("เรเดียล 7.50-16")
    for not_tyre in ("ยางกันฝุ่นเบรคหน้า L", "ยางแท่นเครื่อง L-R", "ลูกยางเบรคหน้า L", "ท่อยางหม้อน้ำบน-ล่าง", "ยางฝาครอบวาล์ว", "ยางใน 7.50-16", "ปะยาง"):
        assert not ty.is_tyre_line(not_tyre), not_tyre
    assert ty.brand_of("ยางเรเดียล 205/70R15 BRIDGESTONE DURAVIS R611") == "Bridgestone"


def test_six_wheels_for_big_trucks_four_otherwise():
    assert ty.default_wheels({"vehicle_class": "รถใหญ่"}) == 6
    assert ty.default_wheels({"vehicle_class": "รถเล็ก"}) == 4
    assert ty.positions(6) == ("FL", "FR", "RLO", "RLI", "RRI", "RRO")


def test_change_needs_a_wheel_and_a_date():
    with pytest.raises(ty.InvalidTyre):
        ty.clean_change({"fitted_on": "2026-10-27"}, 4, TODAY)
    with pytest.raises(ty.InvalidTyre):
        ty.clean_change({"positions": ["RL"]}, 4, TODAY)
    with pytest.raises(ty.InvalidTyre):
        ty.clean_change({"positions": ["RLO"], "fitted_on": "2026-10-27"}, 4, TODAY)     # a 6-wheel position on a 4-wheel truck
    with pytest.raises(ty.InvalidTyre):
        ty.clean_change({"positions": ["RL"], "fitted_on": "2569-10-27"}, 4, TODAY)       # a พ.ศ. year
    picked, t = ty.clean_change({"positions": ["RL", "RR"], "unknown_count": "1", "fitted_on": "2026-10-27", "fitted_km": "424,683",
                                 "size": "225/75 R14", "price": "4800"}, 4, TODAY)
    assert picked == ["RL", "RR", "?"] and t["fitted_km"] == 424683 and t["size"] == "225/75R14" and t["price"] == 4800


def test_rotation_must_not_put_two_tyres_on_one_wheel():
    current = {"FL": {"id": "a"}, "FR": {"id": "b"}, "RL": {"id": "c"}, "RR": {"id": "d"}}
    assert ty.clean_rotation({"FL": "RL", "RL": "FL"}, current, 4) == {"FL": "RL", "RL": "FL"}
    with pytest.raises(ty.InvalidTyre):
        ty.clean_rotation({"FL": "RL"}, current, 4)                 # RL's tyre would stay where FL's lands
    with pytest.raises(ty.InvalidTyre):
        ty.clean_rotation({"FL": "FL"}, current, 4)


def test_wheel_view_ages_and_history():
    rows = [{"id": "1", "position": "RL", "fitted_on": "2024-09-01", "fitted_km": 400000, "removed_on": "2026-10-27"},
            {"id": "2", "position": "RL", "fitted_on": "2026-10-27", "fitted_km": 424683, "removed_on": None},
            {"id": "3", "position": "FL", "fitted_on": "2024-06-01", "removed_on": None},
            {"id": "4", "position": "?", "fitted_on": "2023-01-01", "removed_on": None}]
    v = ty.wheel_view({"wheels": 4, "front_size": "205/70R15"}, {"vehicle_class": "รถเล็ก"}, rows, TODAY, 425000)
    by = {w["position"]: w for w in v["positions"]}
    assert by["RL"]["tyre"]["id"] == "2" and by["RL"]["state"] == "ok" and by["RL"]["km_used"] == 317 and [h["id"] for h in by["RL"]["history"]] == ["1"]
    assert by["FL"]["state"] == "old" and by["FL"]["months"] == 29
    assert by["FR"]["state"] == "none"
    assert [u["id"] for u in v["unknown"]] == ["4"]


def test_bill_tyres_lists_unplaced_tyre_lines():
    events = [{"id": "e1", "event_date": "2026-10-27", "mileage": 424683, "vendor": "สระบุรี เซอร์วิส",
               "bill_line_items": [{"description": "ยางเรเดียล 225/75R14 MICHELIN XCD2", "quantity": 2, "unit_cost": 4800, "line_total": 9600}]},
              {"id": "e2", "event_date": "2026-10-02", "bill_line_items": [{"description": "ยางกันฝุ่นเบรคหน้า L", "quantity": 1, "line_total": 100}]},
              {"id": "e3", "event_date": "2026-10-16", "bill_line_items": [{"description": "ยางเรเดียล 205/70R15 BRIDGESTONE", "quantity": 2, "line_total": 6400}]}]
    out = ty.bill_tyres(events, placed_events={"e3"})
    assert len(out) == 1 and out[0]["size"] == "225/75R14" and out[0]["brand"] == "Michelin" and out[0]["qty"] == 2 and out[0]["mileage"] == 424683



def test_tyre_changes_show_in_the_history_one_line_per_change():
    rows = [{"position": "RL", "fitted_on": "2026-10-27", "fitted_km": 424683, "size": "225/75R14", "brand": "Michelin", "event_id": "e1"},
            {"position": "RR", "fitted_on": "2026-10-27", "fitted_km": 424683, "size": "225/75R14", "brand": "Michelin", "event_id": "e1"},
            {"position": "FL", "fitted_on": "2025-01-05", "size": "205/70R15", "brand": None, "event_id": None}]
    h = sorted(ty.history_rows(rows), key=lambda r: r["done_date"])
    assert h[1]["label"] == "เปลี่ยนยาง 2 เส้น (หลังซ้าย · หลังขวา)" and h[1]["event_id"] == "e1" and h[1]["odometer_km"] == 424683 and h[1]["notes"] == "Michelin 225/75R14"
    assert h[0]["label"] == "เปลี่ยนยาง 1 เส้น (หน้าซ้าย)" and h[0]["source"] == "manual"



def test_a_rear_size_cannot_go_on_the_front_and_the_other_way_round():
    spec = {"front_size": "205/70R15", "rear_size": "225/75R14"}
    ok = {"positions": ["RL", "RR"], "fitted_on": "2026-10-27", "size": "225/75R14"}
    assert ty.clean_change(ok, 4, TODAY, spec)[0] == ["RL", "RR"]
    with pytest.raises(ty.InvalidTyre):
        ty.clean_change({**ok, "positions": ["FL", "RL"]}, 4, TODAY, spec)            # rear size on a front wheel
    with pytest.raises(ty.InvalidTyre):
        ty.clean_change({**ok, "positions": ["RR"], "size": "205/70 R15"}, 4, TODAY, spec)
    assert ty.clean_change({**ok, "positions": ["FL"]}, 4, TODAY, {"front_size": "225/75R15", "rear_size": "225/75R15"})     # same size all round: anywhere
    assert ty.clean_change({**ok, "positions": ["FL"], "size": "215/70R15"}, 4, TODAY, spec)                               # another size: allowed (just unusual)



def test_rotation_keeps_each_size_on_its_own_axle():
    spec = {"front_size": "205/70R15", "rear_size": "225/75R14"}
    current = {"RL": {"id": "a", "size": "225/75R14"}, "RR": {"id": "b", "size": "225/75R14"}, "FL": {"id": "c", "size": "205/70R15"}}
    assert ty.clean_rotation({"RL": "RR", "RR": "RL"}, current, 4, spec) == {"RL": "RR", "RR": "RL"}
    with pytest.raises(ty.InvalidTyre):
        ty.clean_rotation({"RL": "FR"}, current, 4, spec)


def test_a_ten_wheeler_has_two_dual_rear_axles():
    from app import tyres
    assert len(tyres.positions(10)) == 10 and tyres.positions(10)[2:6] == ("MLO", "MLI", "MRI", "MRO")
    assert tyres.clean_spec({"wheels": "10"})["wheels"] == 10
    import pytest
    with pytest.raises(tyres.InvalidTyre):
        tyres.clean_spec({"wheels": "8"})
    v = tyres.wheel_view({"wheels": 10}, {"vehicle_class": "รถใหญ่"}, [], __import__("datetime").date(2026, 11, 12), None)
    assert [w["row"] for w in v["positions"]].count("mid") == 4 and v["positions"][2]["label"] == "กลางซ้ายนอก"


# ---- owner, 1 Dec 2026: per-axle sizes, pick lists for shop / brand / size
SPEC_DMAX = {"front_size": "205/70R15", "rear_size": "225/75R14"}


def test_front_and_rear_changed_together_each_wheel_keeps_its_own_axles_size():
    data = {"positions": ["FL", "FR", "RL", "RR"], "fitted_on": "2026-11-01", "size": "",
            "sizes": {"FL": "205/70 R15", "FR": "205/70R15", "RL": "225/75R14", "RR": "225/75-14"}}
    picked, t = ty.clean_change(data, 4, TODAY, SPEC_DMAX)
    assert picked == ["FL", "FR", "RL", "RR"]
    assert t["sizes"] == {"FL": "205/70R15", "FR": "205/70R15", "RL": "225/75R14", "RR": "225/75R14"}
    # a wheel without its own size takes its axle's size from the truck (not the other axle's)
    _, t = ty.clean_change({"positions": ["FL", "RL"], "fitted_on": "2026-11-01"}, 4, TODAY, SPEC_DMAX)
    assert t["sizes"] == {"FL": "205/70R15", "RL": "225/75R14"}


def test_the_old_single_size_still_works():
    picked, t = ty.clean_change({"positions": ["RL", "RR"], "unknown_count": "1", "fitted_on": "2026-10-27", "size": "225/75 R14"}, 4, TODAY, SPEC_DMAX)
    assert picked == ["RL", "RR", "?"] and t["size"] == "225/75R14" and t["sizes"] == {"RL": "225/75R14", "RR": "225/75R14", "?": "225/75R14"}
    # sizes for wheels that were not ticked are ignored
    _, t = ty.clean_change({"positions": ["RL"], "fitted_on": "2026-10-27", "sizes": {"FL": "225/75R14"}}, 4, TODAY, SPEC_DMAX)
    assert t["sizes"] == {"RL": "225/75R14"}


def test_a_real_wrong_axle_size_is_still_refused_per_wheel():
    with pytest.raises(ty.InvalidTyre, match="ยางหลัง"):
        ty.clean_change({"positions": ["FL", "RL"], "fitted_on": "2026-11-01", "sizes": {"FL": "225/75R14", "RL": "225/75R14"}}, 4, TODAY, SPEC_DMAX)
    with pytest.raises(ty.InvalidTyre, match="ยางหน้า"):
        ty.clean_change({"positions": ["RL"], "fitted_on": "2026-11-01", "sizes": {"RL": "205/70R15"}}, 4, TODAY, SPEC_DMAX)
    with pytest.raises(ty.InvalidTyre):                     # the one shared size of the old body: still checked on every wheel
        ty.clean_change({"positions": ["FL"], "fitted_on": "2026-11-01", "size": "225/75R14"}, 4, TODAY, SPEC_DMAX)


def test_record_change_saves_each_wheel_with_its_own_size(monkeypatch):
    from app import service_plan, supabase, tyre_store
    inserted = []
    monkeypatch.setattr(ty, "has_v36", lambda: True)
    monkeypatch.setattr(tyre_store, "has_v40", lambda: False)
    monkeypatch.setattr(ty, "_vehicle", lambda vid: {"id": vid, "vehicle_class": "รถเล็ก"})
    monkeypatch.setattr(ty, "_spec", lambda vid: {**SPEC_DMAX, "wheels": 4})
    monkeypatch.setattr(ty, "_rows", lambda vid: [])
    monkeypatch.setattr(ty, "vehicle_tyres", lambda vid: {"ok": True})
    monkeypatch.setattr(service_plan, "today_th", lambda: TODAY)
    monkeypatch.setattr(supabase, "insert", lambda table, rows, **kw: inserted.extend(rows) or rows)
    ty._choices.update(at=1e18, data={"x": 1})
    ty.record_change("v1", {"positions": ["FL", "RL"], "fitted_on": "2026-11-01", "brand": "Michelin", "vendor": "โชคพัฒนา",
                            "sizes": {"FL": "205/70R15", "RL": "225/75R14"}})
    assert {r["position"]: r["size"] for r in inserted} == {"FL": "205/70R15", "RL": "225/75R14"}
    assert all("sizes" not in r and r["vendor"] == "โชคพัฒนา" for r in inserted)
    assert ty._choices["data"] is None                      # the shop just typed is offered next time


def test_a_front_and_rear_change_is_one_line_in_the_history():
    rows = [{"position": p, "fitted_on": "2026-11-01", "size": z, "brand": "Michelin", "event_id": None}
            for p, z in (("FL", "205/70R15"), ("FR", "205/70R15"), ("RL", "225/75R14"), ("RR", "225/75R14"))]
    h = ty.history_rows(rows)
    assert len(h) == 1 and h[0]["label"].startswith("เปลี่ยนยาง 4 เส้น") and h[0]["notes"] == "Michelin 205/70R15 / 225/75R14"


def test_pick_lists_shops_most_used_first_with_the_own_mechanic_always_there():
    rows = [{"vendor": "โชคพัฒนา", "brand": "MICHELIN XCD2", "size": "225/75R14"}, {"vendor": "โชคพัฒนา", "brand": "Michelin XCD2", "size": "225/75 R14"},
            {"vendor": "โชค พัฒนา", "brand": "Michelin XCD2", "size": "205/70R15"}, {"vendor": "ช่างเอ๋D", "brand": None, "size": None}]
    bills = [{"vendor": "บริษัท จึงกงเฮง", "lines": ["ยางเรเดียล 205/70R15 BRIDGESTONE DURAVIS", "ค่าแรง"]},
             {"vendor": "บริษัท จึงกงเฮง", "lines": ["ปะยาง"]}, {"vendor": None, "lines": []}]
    stock = [{"brand": "Bridgestone", "size": "7.50-16"}]
    fold = lambda n: "อิซูซุจึงกงเฮงแก่งคอย" if "จึงกงเฮง" in n else n                   # noqa: E731  (shops.fold_vendor)
    out = ty.pick_lists(rows, bills, stock, fold=fold)
    assert out["vendors"] == ["โชคพัฒนา", "อิซูซุจึงกงเฮงแก่งคอย", "ช่างเอ๋"]
    assert out["brands"] == ["Michelin XCD2", "Bridgestone"]          # one entry per spelling, the not-all-capitals way
    assert out["sizes"] == ["225/75R14", "205/70R15", "7.50-16"]
    assert ty.pick_lists([], [])["vendors"] == ["ช่างเอ๋"]          # nothing recorded yet: the own mechanic is still there


def test_the_tyres_page_data_carries_the_pick_lists(monkeypatch):
    from app import shops, supabase, tyre_store
    calls = []

    def select_all(table, params):
        calls.append(table)
        return {"tyres": [{"vendor": "โชคพัฒนา", "brand": "Michelin", "size": "225/75R14"}],
                "maintenance_events": [{"id": "e1", "vendor": "ชมรมย์การช่าง", "bill_line_items": [{"description": "ยางเรเดียล 225/75R14 MICHELIN", "category": "ล้อและยาง"}]}],
                "tyre_stock_moves": [{"brand": "Deestone", "size": "7.50-16"}]}[table]
    monkeypatch.setattr(supabase, "select_all", select_all)
    monkeypatch.setattr(tyre_store, "has_v40", lambda: True)
    monkeypatch.setattr(shops, "fold_vendor", lambda n: n)
    ty.forget_choices()
    out = ty.fleet_choices()
    assert out["vendors"] == ["ชมรมย์การช่าง", "โชคพัฒนา", "ช่างเอ๋"]          # a tyre bill's shop counts as much as a tyre record's
    assert set(out["brands"]) == {"Michelin", "Deestone"} and out["sizes"][0] == "225/75R14"
    n = len(calls)
    ty.fleet_choices()
    assert len(calls) == n                                   # kept: not asked again on the next truck page
    ty.forget_choices()


def test_the_change_dialog_lists_and_the_unknown_wheel_field_only_with_a_bill():
    src = (Path(__file__).resolve().parent.parent / "static" / "tyres.js").read_text(encoding="utf-8")
    body = src[src.index("function openTyreChange("):src.index("function openTyreRotate(")]
    assert "const unknown = need ? tyInput(" in body and "unknown ? tyField(\"ยางในบิลที่ไม่รู้ว่าใส่ล้อไหน (เส้น)\"" in body
    assert "ไม่ทราบว่าล้อไหน (เส้น)" not in body                       # the old unclear name
    assert "tyChoice(bill ? bill.vendor : \"\", ch.vendors" in body and "tyChoice(bill ? bill.brand : \"\", ch.brands" in body
    assert "sizes: Object.fromEntries(t.map((p) => [p, sizeOf(p)]))" in body
    assert "\"ขนาดยางหน้า\"" in body and "\"ขนาดยางหลัง\"" in body


def test_pick_lists_shops_only_from_bills_that_sold_or_patched_a_tyre():
    # review, 1 Dec 2026: the dealer and ชมรมย์การช่าง were "tyre shops" only for wheel nuts, hub caps and an air check (live data)
    bills = [{"vendor": "อิซูซุจึงกงเฮงแก่งคอย", "lines": ["ตรวจ/เติมลมยาง (หน้า60/หลัง 100)*ตรวจเช็คสภาพยาง ความลึกดอกยางล้อหน้า 6 มม.", "นอตล้อ(อีซูซุ)(ใหม่)"]},
             {"vendor": "อิซูซุจึงกงเฮงแก่งคอย", "lines": ["ฝาครอบดุมล้อ(อีซูซุ)(ใหม่)"]},
             {"vendor": "อิซูซุจึงกงเฮงแก่งคอย", "lines": ["สลักล็อคนอตยึดดุมล้อ(ตรีเพชร)(ใหม่)"]},
             {"vendor": "ชมรมย์การช่าง", "lines": ["น๊อตล้อหลัง"]}, {"vendor": "ชมรมย์การช่าง", "lines": ["ปลอกน็อตล้อหลัง R"]},
             {"vendor": "โชคพัฒนา", "lines": ["ยางเรเดียล 225/75R14 MICHELIN XCD2"]},
             {"vendor": "ร้านยางเจริญ", "lines": ["ปะยางใน ล้อหลังซ้าย"]}]
    out = ty.pick_lists([], bills)
    assert out["vendors"] == ["ร้านยางเจริญ", "โชคพัฒนา", "ช่างเอ๋"]
    # a past tyre record's shop still counts whatever it is
    assert ty.pick_lists([{"vendor": "ชมรมย์การช่าง"}], bills[3:5])["vendors"] == ["ชมรมย์การช่าง", "ช่างเอ๋"]


def test_cancelling_a_mistaken_spare_returns_it_and_puts_the_old_tyre_back_on(monkeypatch):
    from app import supabase, tyre_store
    import app.service_plan as sp
    tid, vid, oid = "11111111-1111-1111-1111-111111111111", "22222222-2222-2222-2222-222222222222", "33333333-3333-3333-3333-333333333333"
    new = {"id": tid, "vehicle_id": vid, "position": "FL", "size": "205/70R15", "brand": "Bridgestone", "source": "spare", "fitted_on": "2026-12-18", "removed_on": None}
    old = {"id": oid, "vehicle_id": vid, "position": "FL", "size": "205/70R15", "brand": "Maxxis", "source": "new", "fitted_on": "2025-02-01",
           "removed_on": "2026-12-18", "removed_to": "redo", "removed_reason": "worn", "created_at": "2025-02-01T00:00:00Z"}
    calls = {"insert": [], "delete": [], "update": []}
    def select(table, params):
        if table == "tyres":
            return [new]
        if table == "vehicles":
            return [{"id": vid, "vehicle_class": "รถเล็ก", "make": "ISUZU", "model": "D-Max 2.5", "nickname": None}]
        if table == "vehicle_tyre_specs":
            return [{"vehicle_id": vid, "front_size": "205/70R15", "rear_size": "225/75R14"}]
        if table == "tyre_stock_moves":
            return [{"size": "205/70R15", "fit": "D-Max", "state": "redo"}]
        return []
    monkeypatch.setattr(ty, "has_v36", lambda: True)
    monkeypatch.setattr(tyre_store, "has_v40", lambda: True)
    monkeypatch.setattr(tyre_store, "has_v126", lambda: True)
    monkeypatch.setattr(sp, "today_th", lambda: date(2026, 12, 18))
    monkeypatch.setattr(supabase, "select", select)
    monkeypatch.setattr(supabase, "select_all", lambda table, params: [old, new])
    monkeypatch.setattr(supabase, "insert", lambda table, rows, **kw: calls["insert"].append((table, rows)) or rows)
    monkeypatch.setattr(supabase, "delete", lambda table, params: calls["delete"].append((table, params)))
    monkeypatch.setattr(supabase, "update", lambda table, match, values: calls["update"].append((table, match, values)))
    monkeypatch.setattr(ty, "vehicle_tyres", lambda v: {"vehicle": v})
    ty._choices.update(at=1e18, data={"vendors": ["old"]})
    assert ty.delete_tyre(tid) == {"vehicle": vid}
    assert ty._choices["data"] is None                                          # the pick lists are made again
    log = [r for t, rows in calls["insert"] if t == "tyre_log" for r in rows]
    assert log[0]["tyre"]["id"] == tid and log[0]["restored"]["back_on"] == oid      # the cancel is on record
    moves = [r for t, rows in calls["insert"] if t == "tyre_stock_moves" for r in rows]
    assert [(m["qty"], m["fit"], m["state"]) for m in moves] == [(1, "D-Max", "ready"), (-1, "D-Max", "redo")]   # spare back; old rim out of รอใส่ยางใหม่
    assert calls["delete"] == [("tyres", {"id": f"eq.{tid}"})]
    assert calls["update"] == [("tyres", {"id": f"eq.{oid}"}, {"removed_on": None, "removed_km": None, "removed_reason": None, "removed_to": None})]


def test_cancelling_a_mistaken_tyre_puts_back_the_one_the_same_job_took_off():
    old = {"id": "o", "position": "FL", "fitted_on": "2025-01-01", "removed_on": "2026-12-18", "created_at": "2025-01-01T00:00:00Z"}
    older = {"id": "o2", "position": "FL", "fitted_on": "2023-01-01", "removed_on": "2025-01-01", "created_at": "2023-01-01T00:00:00Z"}
    new = {"id": "n", "position": "FL", "fitted_on": "2026-12-18", "removed_on": None}
    other = {"id": "x", "position": "FR", "fitted_on": "2026-12-18", "removed_on": None}
    assert ty.cancel_plan(new, [older, old, new, other])["id"] == "o"
    assert ty.cancel_plan(new, [older, new]) is None                           # nothing came off that wheel that day: the wheel is left empty
    assert ty.cancel_plan({**new, "position": "?"}, [old, new]) is None        # a tyre with no wheel took nothing off
    assert ty.cancel_plan({**new, "removed_on": "2026-12-20"}, [old, new]) is None
    twin = {"id": "t", "position": "FL", "fitted_on": "2026-12-18", "removed_on": None}
    assert ty.cancel_plan(new, [old, new, twin]) is None                       # another tyre is on that wheel: never two on one wheel
