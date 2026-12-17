"""เติม / เปลี่ยนใหม่ on a bill's oil / fluid lines (owner, 29 Nov 2026: "how can we know if its a เติม or completely new ... maybe a tick? like
เติม/เปลี่ยนใหม่ if its done with an oil change, automatically assume เปลี่ยนใหม่ but if its like a small fix like this its a เติม ... This one
assume เติม"). The guess (service_plan.bill_fluids), the plan reading it (only a change resets an item; a top-up shows as เติม, 2+ in 90 days is
amber), the bill page's switch (PATCH /api/events/{id}/lines/{line}/fluid, the bill menus' permission), the schema not run yet, and the page
helpers in Node. Fakes only -- never the live database."""
import json
import os
import shutil
import subprocess
import uuid
from datetime import date
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app import events, history, service_plan as sp, supabase, users

TODAY = date(2026, 11, 29)
VID = "11111111-1111-1111-1111-111111111111"
EID = str(uuid.UUID(int=5))
STATIC = Path(__file__).resolve().parent.parent / "static"


def L(desc, qty=None, unit=None, action=None, **o):
    return {"description": desc, "quantity": qty, "unit": unit, "fluid_action": action, **o}


# the owner's bill: ชมรมย์การช่าง, 28/11/2569, #6 82-6356 แก่งคอย
CHOMROM = [L("ลูกยางเบรคหน้า", 2, "ชุด"), L("น้ำมันเพาเวอร์", 2, "ก.ป"), L("น้ำมันเบรคใหญ่", 1, "ก.ป"), L("ผ้าเบรคหน้า", 1, "ชุด"),
           L("สลักคานหน้า", 2, "ตัว"), L("ชุดซ่อมพวงมาลัยเพาเวอร์", 1, "ชุด"), L("ย้ำผ้าเบรค", 4, "แผ่น"), L("ค่าแรงซ่อม", 1, "งาน")]


def actions(lines, source="bill"):
    return [(f["keys"], f["action"]) if f else None for f in sp.bill_fluids(lines, source)]


# ------------------------------------------------------------------ the guess
def test_the_owners_bill_is_a_top_up_of_both_fluids():
    got = sp.bill_fluids(CHOMROM)
    assert [i for i, f in enumerate(got) if f] == [1, 2]                         # only the two fluid lines; ชุดซ่อมพวงมาลัยเพาเวอร์ is a part
    assert [(f["keys"], f["action"], f["set"]) for f in got if f] == [(["power_steering"], "topup", None), (["brake_clutch_fluid"], "topup", None)]
    assert got[1]["reason"] == "ไม่มีถ่ายน้ำมันเครื่องในบิลนี้ — เดาว่าเติม"


def test_with_an_oil_change_on_the_same_bill_the_other_fluids_are_changed_too():
    bill = [L("น้ำมันเครื่อง", 7, "ลิตร"), L("กรองเครื่อง", 1, "ลูก"), L("น้ำมันเพาเวอร์", 2, "ก.ป"), L("น้ำมันเกียร์", 3, "ลิตร")]
    assert actions(bill) == [(["engine_oil"], "change"), None, (["power_steering"], "change"), (["gearbox_oil"], "change")]
    assert sp.bill_fluids(bill)[2]["reason"] == "ทำพร้อมถ่ายน้ำมันเครื่องในบิลนี้ — เดาว่าเปลี่ยนใหม่"


def test_three_or_more_other_fluids_on_one_bill_is_the_rounds_fluid_job_not_a_fix():
    # #8 83-5687, ชมรมย์การช่าง 13/10/2569: no engine oil on the bill, but five fluids, 2-20 litres -- the 40,000 km items on a visit of their own
    job = [L("น้ำมันเฟืองท้าย", 10, "ลิตร"), L("น้ำมันเกียร์", 9, "ลิตร"), L("น้ำมันคลัช", 2, "ลิตร"), L("น้ำมันเพาเวอร์", 4, "ลิตร"), L("น้ำยาหล่อเย็นหม้อน้ำ", 20, "ลิตร")]
    got = sp.bill_fluids(job)
    assert [f["action"] for f in got] == ["change"] * 5 and got[0]["reason"] == "บิลนี้มีน้ำมัน/น้ำยา 5 อย่าง (งานตามระยะ ไม่ใช่ซ่อมเล็ก) — เดาว่าเปลี่ยนใหม่"
    three = [L("น้ำมันเกียร์ #90"), L("น้ำมันเฟืองท้าย #140"), L("น้ำมันเบรค+ครัช")]
    assert [f["action"] for f in sp.bill_fluids(three)] == ["change"] * 3
    two_kinds = [L("น้ำมันเบรคเล็ก", 1, "ก.ป"), L("น้ำมันเบรค", 1, "ก.ป"), L("น้ำมันเพาเวอร์", 1, "ก.ป")]            # brake twice = one fluid: 2 kinds
    assert [f["action"] for f in sp.bill_fluids(two_kinds)] == ["topup"] * 3
    assert [f["action"] for f in sp.bill_fluids([L("น้ำมันเครื่อง", 1, "ลิตร"), L("น้ำมันเบรค"), L("น้ำมันเพาเวอร์")])] == ["topup"] * 3   # engine oil not counted


@pytest.mark.parametrize("desc,action", [
    ("เติมน้ำมันเบรค", "topup"), ("น้ำมันเครื่อง (เติม)", "topup"), ("น้ำยาหม้อน้ำ เติม", "topup"),
    ("เปลี่ยนน้ำมันเกียร์", "change"), ("ถ่ายน้ำมันเฟืองท้าย", "change"), ("ถ่ายน้ำมันเครื่อง", "change"),
    ("เปลี่ยนถ่ายน้ำหม้อน้ำ/เติมน้ำยา", "change"),                               # the coolant change that also says เติม
])
def test_what_the_line_says_decides_first(desc, action):
    got = sp.bill_fluids([L(desc)])[0]
    assert got and got["action"] == action, desc


def test_engine_oil_is_a_change_with_the_filter_or_a_full_quantity_and_a_top_up_when_small_and_alone():
    assert actions([L("น้ำมันเครื่อง", 1, "ลิตร"), L("ไส้กรองเครื่อง", 1, "ลูก")])[0][1] == "change"          # the filter makes it a change
    assert actions([L("น้ำมันเครื่อง", 1, "ลิตร")])[0][1] == "topup"
    assert actions([L("น้ำมันเครื่อง 15W-40", 2, "ขวด")])[0][1] == "topup"                                   # a bottle is a litre
    assert actions([L("น้ำมันเครื่อง SHELL 1L", 2, "ขวด")])[0][1] == "topup"
    assert actions([L("น้ำมันเครื่อง SHELL 6L", 1, "แกลลอน")])[0][1] == "change"                              # the size in the text x quantity
    assert actions([L("น้ำมันเครื่อง", 7, "ลิตร")])[0][1] == "change"
    assert actions([L("น้ำมันเครื่อง", 1, "แกลลอน")])[0][1] == "change"                                      # not known in litres: as before, a change
    assert actions([L("น้ำมันเครื่อง")])[0][1] == "change"
    assert actions([L("น้ำมันเครื่อง", 1, "ลิตร"), L("ฟลัชชิ่ง")])[0][1] == "change"                          # a flush goes with an oil change
    small = sp.bill_fluids([L("น้ำมันเครื่อง", 1, "ลิตร"), L("น้ำมันเบรค", 1, "ก.ป")])
    assert [f["action"] for f in small] == ["topup", "topup"]                                                # a topped-up engine oil is no oil change
    assert small[0]["reason"] == "น้ำมันเครื่องแค่ 1 ลิตร ไม่มีกรองน้ำมันเครื่องในบิลนี้ — เดาว่าเติม"


def test_the_owners_choice_wins_and_an_engine_oil_choice_moves_the_rest_of_the_bill():
    got = sp.bill_fluids([L("น้ำมันเพาเวอร์", 2, "ก.ป", action="change"), L("น้ำมันเบรคใหญ่", 1, "ก.ป")])
    assert (got[0]["action"], got[0]["set"], got[0]["guess"]) == ("change", "change", "topup")
    assert got[1]["action"] == "topup"                                                                     # one choice does not decide the other
    got = sp.bill_fluids([L("น้ำมันเครื่อง", 1, "ลิตร", action="change"), L("น้ำมันเบรค")])
    assert [f["action"] for f in got] == ["change", "change"]
    got = sp.bill_fluids([L("น้ำมันเครื่อง", 7, "ลิตร", action="topup"), L("กรองเครื่อง"), L("น้ำมันเบรค")])
    assert [f and f["action"] for f in got] == ["topup", None, "topup"]
    assert sp.bill_fluids([L("น้ำมันเบรค", action="junk")])[0]["set"] is None                              # anything else is "not chosen"


def test_a_job_typed_by_hand_is_a_change_unless_it_says_top_up():
    assert actions([L("น้ำมันพาวเวอร์")], "manual") == [(["power_steering"], "change")]                    # "บันทึกว่าทำแล้ว" on the plan
    assert actions([L("เติมน้ำมันพาวเวอร์")], "manual") == [(["power_steering"], "topup")]


def test_fluid_keys_read_a_top_up_line_but_classify_line_still_ignores_it():
    assert sp.fluid_keys("น้ำมันเครื่อง (เติม)") == ["engine_oil"] and sp.classify_line("น้ำมันเครื่อง (เติม)") is None
    assert sp.fluid_keys("กรองเครื่อง") == [] and sp.fluid_keys("ชุดซ่อมพวงมาลัยเพาเวอร์") == [] and sp.fluid_keys(None) == []
    assert sp.fluid_keys("เติมน้ำยาแอร์") == [] and sp.fluid_keys("เติมลม") == []
    assert sp.fluid_keys("ถ่ายน้ำมันเครื่อง, กรองเครื่อง") == ["engine_oil"]


def test_the_rule_is_said_in_the_ui_text():
    assert "เติม" in sp.FLUID_RULE and "4 ลิตร" in sp.FLUID_RULE and "เฉพาะ “เปลี่ยนใหม่” ที่นับรอบ" in sp.FLUID_RULE


def test_a_full_system_of_gearbox_or_diff_oil_or_coolant_is_a_change_but_brake_and_power_steering_cans_stay_top_ups():
    # review, 29 Nov 2026 -- #24 86-0974, ชมรมย์การช่าง 16/11/2569: a gearbox rebuild and "น้ำมันเกียร์ 4.0 ลิตร" (drained and filled)
    rebuild = [L("ซีลท้ายเกียร์", 1, "ตัว"), L("เฟืองเกียร์ทองเหลือง", 1, "ตัว"), L("น้ำมันเกียร์", 4, "ลิตร"), L("ค่าแรงซ่อม", 1, "งาน")]
    got = sp.bill_fluids(rebuild)[2]
    assert (got["action"], got["reason"]) == ("change", "น้ำมันเกียร์ 4 ลิตร — เต็มระบบ เดาว่าเปลี่ยนใหม่")
    # #4 1ฒถ 8967, dealer 13/10/2569: a new radiator and two 5-litre jugs of coolant
    assert sp.bill_fluids([L("เปลี่ยนหม้อน้ำ", 1, "งาน"), L("น้ำยาหล่อเย็น 5 ลิตร", 2, None)])[1]["action"] == "change"
    assert sp.bill_fluids([L("น้ำยาหล่อเย็น 5 ลิตร", 1, None)])[0]["action"] == "topup"                    # one jug: a top-up (a leak?)
    assert [f["action"] for f in sp.bill_fluids([L("น้ำมันเกียร์", 3, "ลิตร"), L("น้ำมันเฟืองท้าย", 3, "ลิตร")])] == ["change", "change"]   # a 40,000 km visit
    assert sp.bill_fluids([L("น้ำมันเกียร์", 1, "ลิตร")])[0]["action"] == "topup"
    assert sp.bill_fluids([L("น้ำมันเกียร์", 1, "แกลลอน")])[0]["action"] == "topup"                       # litres not known: no full system
    # the owner's own bill is untouched: 2 cans of power-steering oil and 1 of brake fluid have no full-system amount
    assert [f["action"] for f in sp.bill_fluids(CHOMROM) if f] == ["topup", "topup"]
    assert [f["action"] for f in sp.bill_fluids([L("น้ำมันเพาเวอร์", 4, "ลิตร"), L("น้ำมันเบรค", 3, "ก.ป")])] == ["topup", "topup"]


def test_a_drum_or_pail_in_the_text_is_where_it_was_drawn_from_so_the_quantity_is_the_litres():
    # review, 29 Nov 2026: "209L" x 2.5 was read as 522.5 litres
    assert sp.line_litres(L("น้ำมันเฟืองท้าย 85W-140 GL5 209L(ตรีเพชร)(ใหม่)", 2.5)) == 2.5
    assert sp.line_litres(L("น้ำมันเกียร์สไปแรกซ์ 80W-90 API GL4 20L(ตรีเพชร)(ใหม่)-ZC", 14)) == 14
    assert sp.line_litres(L("น้ำมันเครื่อง (EXPERT21)15W40 (205L)", 10)) == 10
    assert sp.line_litres(L("น้ำมันเครื่อง (EXPERT21)15W40 (205L)")) is None                           # no quantity: not known
    assert sp.line_litres(L("น้ำมันเครื่อง SHELL 6L", 1)) == 6 and sp.line_litres(L("น้ำมันเครื่อง-เกียร์15W40 CI4 1L", 3)) == 3
    assert sp.line_litres(L("น้ำยาหล่อเย็น 5 ลิตร", 2)) == 10
    drum = sp.bill_fluids([L("น้ำมันเครื่อง (EXPERT21)15W40 (205L)", 2)])[0]                              # 2 litres from the drum, no filter
    assert (drum["action"], drum["reason"]) == ("topup", "น้ำมันเครื่องแค่ 2 ลิตร ไม่มีกรองน้ำมันเครื่องในบิลนี้ — เดาว่าเติม")
    assert sp.bill_fluids([L("น้ำมันเครื่อง (EXPERT21)15W40 (205L)", 10)])[0]["action"] == "change"


def test_a_labour_line_that_says_change_makes_the_parts_line_of_the_same_fluid_a_change():
    # the dealer writes the work ("เปลี่ยนน้ำมันเกียร์") and the oil (a parts line) apart
    got = sp.bill_fluids([L("เปลี่ยนน้ำมันเกียร์", 1, "งาน"), L("น้ำมันเกียร์ 80W-90 1L", 2), L("น้ำมันเบรค", 1, "ก.ป")])
    assert [f["action"] for f in got] == ["change", "change", "topup"]                                   # brake fluid: no change word for it
    assert got[1]["reason"] == "บิลนี้มีบรรทัด “เปลี่ยน/ถ่ายน้ำมันเกียร์” — เปลี่ยนใหม่"
    oil = sp.bill_fluids([L("เปลี่ยนถ่ายน้ำมันเครื่อง", 1, "งาน"), L("น้ำมันเครื่อง 1L", 2)])
    assert [f["action"] for f in oil] == ["change", "change"]
    assert sp.bill_fluids([L("เติมน้ำมันเกียร์"), L("น้ำมันเกียร์", 1, "ลิตร")])[1]["action"] == "topup"   # a เติม line says nothing for the others


@pytest.mark.parametrize("desc,key", [
    ("เปลี่ยนถ่ายน้ำมันเครื่อง", "engine_oil"), ("เปลี่ยนถ่ายน้ำมันเกียร์", "gearbox_oil"), ("เปลี่ยนถ่ายน้ำมันเบรก", "brake_clutch_fluid"),
    ("เปลี่ยนน้ำมันพวงมาลัยเพาเวอร์", "power_steering"), ("น้ำมันพวงมาลัยพาวเวอร์ ATF", "power_steering"), ("ค่าเปลี่ยนน้ำมันเกียร์", "gearbox_oil"),
])
def test_both_change_words_and_the_dealers_power_steering_wording_are_read(desc, key):
    assert sp.classify_line(desc) == key and sp.fluid_keys(desc) == [key]
    assert sp.bill_fluids([L(desc)])[0]["action"] == ("change" if "เปลี่ยน" in desc else "topup")      # alone, a can of it is a top-up


def test_the_isuzu_engine_and_gearbox_oil_stays_the_engine_oil():
    # review finding 6 rejected: "น้ำมันเครื่อง-เกียร์15W40" is Isuzu's engine oil (sold for both); on the live dealer bills it is the oil change
    # itself -- 6L + 1L beside "เปลี่ยนน้ำมันเครื่อง, กรองเครื่อง" -- so reading it as gearbox oil would lose the engine oil
    bill = [L("เปลี่ยนน้ำมันเครื่อง, กรองเครื่อง", 1, "งาน"), L("น้ำมันเครื่อง-เกียร์15W40 CI4 6L(ตรีเพชร)(ใหม่)", 1), L("น้ำมันเครื่อง-เกียร์15W40 CI4 1L(ตรีเพชร)(ใหม่)", 1)]
    assert [(f["keys"], f["action"]) for f in sp.bill_fluids(bill)] == [(["engine_oil"], "change")] * 3


def test_the_rule_text_names_the_flush_the_full_system_and_the_labour_line():
    assert "ฟลัชชิ่ง" in sp.FLUID_RULE and "เต็มระบบ" in sp.FLUID_RULE and "2.5 ลิตร" in sp.FLUID_RULE and "6 ลิตร" in sp.FLUID_RULE
    assert "ตัวเดียวกันในบิลนั้นด้วย" in sp.FLUID_RULE and sp.FLUID_RULE.count("เดาอัตโนมัติ") == 1


# ------------------------------------------------------------------ the plan
def ev(lines, day="2026-11-28", source="bill", eid="e1", km=None):
    return {"id": eid, "vehicle_id": VID, "event_date": day, "mileage": km, "source": source, "bill_line_items": lines}


def test_a_top_up_is_not_a_service_done_but_is_kept_as_a_top_up():
    hits, tops = sp.bill_reads([ev(CHOMROM, km=410_000)])
    assert hits == []
    assert [(t["item_key"], t["done_date"], t["top_up"], t["odometer_km"], t["event_id"]) for t in tops] == [
        ("power_steering", "2026-11-28", True, 410_000, "e1"), ("brake_clutch_fluid", "2026-11-28", True, 410_000, "e1")]
    assert sp.bill_hits([ev(CHOMROM)]) == []


def test_a_change_the_same_day_drops_the_top_up_and_lines_that_are_no_fluid_are_read_as_before():
    hits, tops = sp.bill_reads([ev([L("น้ำมันเบรค")], eid="a"), ev([L("ถ่ายน้ำมันเครื่อง"), L("น้ำมันเบรค"), L("กรองอากาศ")], eid="b")])
    assert sorted(h["item_key"] for h in hits) == ["air_filter", "brake_clutch_fluid", "engine_oil"] and tops == []
    hits, tops = sp.bill_reads([ev([L("เติมน้ำมันเครื่อง"), L("กรองอากาศ")])])
    assert [h["item_key"] for h in hits] == ["air_filter"] and [t["item_key"] for t in tops] == ["engine_oil"]


def test_the_plan_is_reset_only_by_a_change():
    group = {"code": "B4", "rule_set": sp.BIG, "months_per_step": 4, "step_km": 20_000, "label": "x"}
    vehicle = {"id": VID, "vehicle_class": sp.BIG}
    old = ev([L("ถ่ายน้ำมันเครื่อง"), L("กรองเครื่อง"), L("น้ำมันเพาเวอร์")], day="2025-06-01", eid="old")
    hits, tops = sp.bill_reads([old, ev(CHOMROM)])
    plan = sp.vehicle_plan(vehicle, group=group, records=hits, readings=[], overrides=[], today=TODAY)
    ps = next(i for i in plan["items"] if i["key"] == "power_steering")
    assert ps["last_date"] == "2025-06-01"                                                                 # the 28/11 top-up did not reset it
    changed = [{**ln, "fluid_action": "change"} if ln["description"] == "น้ำมันเพาเวอร์" else ln for ln in CHOMROM]
    hits2, _ = sp.bill_reads([old, ev(changed)])
    plan2 = sp.vehicle_plan(vehicle, group=group, records=hits2, readings=[], overrides=[], today=TODAY)
    assert next(i for i in plan2["items"] if i["key"] == "power_steering")["last_date"] == "2026-11-28"   # the owner's เปลี่ยนใหม่ does


def test_two_top_ups_in_90_days_are_amber():
    tops = [{"item_key": "power_steering", "done_date": d} for d in ("2026-09-15", "2026-11-28", "2026-05-01")] + \
           [{"item_key": "brake_clutch_fluid", "done_date": "2026-11-28"}]
    got = sp.top_up_counts(tops, TODAY)
    assert [(r["key"], r["count"], r["leak"], r["last_date"]) for r in got] == [
        ("power_steering", 2, True, "2026-11-28"), ("brake_clutch_fluid", 1, False, "2026-11-28")]
    assert got[0]["label"] == "น้ำมันพาวเวอร์" and sp.top_up_counts([], TODAY) == []


def test_the_truck_page_shows_top_ups_in_its_history(monkeypatch):
    monkeypatch.setattr(sp, "today_th", lambda: TODAY)
    monkeypatch.setattr(sp, "_vehicles", lambda **k: [{"id": VID, "vehicle_class": sp.BIG, "vehicle_number": "6", "plate_number": "82-6356"}])
    monkeypatch.setattr(sp, "has_v10", lambda: False)
    monkeypatch.setattr(sp, "has_v105", lambda: True)
    monkeypatch.setattr(sp, "_groups", lambda: {})
    monkeypatch.setattr(sp, "_vehicle_groups", lambda: {})
    monkeypatch.setattr(sp, "_plan_settings", lambda: {"soon_days": 10})
    monkeypatch.setattr(sp, "_snoozes", lambda: {})
    asked = []
    monkeypatch.setattr(sp.supabase, "select_all", lambda table, params: asked.append(params["select"]) or [ev(CHOMROM)])
    from app import tyres
    monkeypatch.setattr(tyres, "has_v36", lambda: False)
    d = sp.vehicle_detail(VID)
    # a big truck: the brake fluid is its own item (owner, 11 Dec 2026)
    assert [(h["item_key"], h.get("top_up")) for h in d["history"]] == [("power_steering", True), ("brake_fluid", True)]
    assert [(t["key"], t["count"], t["leak"]) for t in d["top_ups"]] == [("brake_fluid", 1, False), ("power_steering", 1, False)]   # plan order on a tie
    assert "fluid_action" in asked[0] and "quantity" in asked[0]


def test_the_plan_reads_bills_without_fluid_action_until_v105_is_run(monkeypatch):
    monkeypatch.setattr(sp, "has_v105", lambda: False)
    assert sp.event_select() == "id,vehicle_id,event_date,mileage,source,notes,bill_line_items(description,quantity,unit)"
    monkeypatch.setattr(sp, "has_v105", lambda: True)
    assert sp.event_select().endswith("bill_line_items(description,quantity,unit,fluid_action)")


def test_the_v105_probe_says_no_when_the_column_is_missing(monkeypatch):
    def missing(table, params):
        raise supabase.SupabaseError('select bill_line_items failed: HTTP 400 {"code":"42703","message":"column bill_line_items.fluid_action does not exist"}')
    monkeypatch.setattr(sp.supabase, "select", missing)
    monkeypatch.setitem(sp._v105, "at", 0.0)
    monkeypatch.setitem(sp._v105, "ok", False)
    assert sp.has_v105() is False
    monkeypatch.setattr(sp.supabase, "select", lambda table, params: [])
    monkeypatch.setitem(sp._v105, "at", 0.0)
    assert sp.has_v105() is True


def test_the_v105_probe_raises_a_passing_failure_and_never_keeps_it_as_not_run(monkeypatch):
    # review, 29 Nov 2026: a 504 kept as "not run" for 30 s hid the owner's choices and a bill edited then sent them back empty
    calls = []

    def down(table, params):
        calls.append(1)
        raise supabase.SupabaseError("select bill_line_items failed: HTTP 504 upstream timed out")
    monkeypatch.setattr(sp.supabase, "select", down)
    monkeypatch.setitem(sp._v105, "at", 0.0)
    monkeypatch.setitem(sp._v105, "ok", False)
    with pytest.raises(supabase.SupabaseError):
        sp.has_v105()
    assert sp._v105["at"] == 0.0                                             # nothing kept: the next call asks again
    with pytest.raises(supabase.SupabaseError):
        sp.has_v105()
    assert len(calls) == 2
    monkeypatch.setattr(sp.supabase, "select", lambda table, params: [])
    assert sp.has_v105() is True
    monkeypatch.setattr(sp.supabase, "select", down)
    assert sp.has_v105() is True and len(calls) == 2                         # once there it stays: a column does not go away


def test_the_bill_page_get_is_a_502_when_the_probe_fails_not_a_page_without_the_choices(monkeypatch):
    main, c = _client(monkeypatch)

    def down():
        raise supabase.SupabaseError("HTTP 503")
    monkeypatch.setattr(main.service_plan, "has_v105", down)
    monkeypatch.setattr(main.history, "event_detail", lambda *a: (_ for _ in ()).throw(AssertionError("read without knowing v105")))
    assert c.get(f"/api/events/{EID}?token=secret").status_code == 502


# ------------------------------------------------------------------ saving the switch
class FakeDb:
    def __init__(self):
        self.lines = [{"id": str(uuid.UUID(int=i)), "line_number": i, **L(ln["description"], ln["quantity"], ln["unit"])} for i, ln in enumerate(CHOMROM, 1)]
        self.updates = []

    def select(self, table, params=None):
        assert table == "maintenance_events" and params["status"] == "eq.confirmed"
        return [{"id": EID, "source": "bill"}] if params["id"] == f"eq.{EID}" else []

    def select_all(self, table, params, page=1000):
        assert table == "bill_line_items" and params["event_id"] == f"eq.{EID}"
        return [dict(ln) for ln in self.lines]

    def update(self, table, match, values):
        self.updates.append((table, match, values))
        return [{"id": match["id"][3:]}]


@pytest.fixture
def db(monkeypatch):
    d = FakeDb()
    for name in ("select", "select_all", "update"):
        monkeypatch.setattr(sp.supabase, name, getattr(d, name))
    monkeypatch.setattr(sp, "has_v105", lambda: True)
    return d


def test_setting_a_line_saves_only_that_line_and_answers_the_bills_fluids(db):
    power = db.lines[1]["id"]
    out = sp.set_fluid_action(EID, power, "change")
    assert db.updates == [("bill_line_items", {"id": f"eq.{power}", "event_id": f"eq.{EID}"}, {"fluid_action": "change"})]
    assert out["ready"] is True and set(out["lines"]) == {db.lines[1]["id"], db.lines[2]["id"]}
    assert (out["lines"][power]["action"], out["lines"][power]["set"]) == ("change", "change")
    assert out["lines"][db.lines[2]["id"]]["action"] == "topup"
    sp.set_fluid_action(EID, power, None)
    assert db.updates[-1][2] == {"fluid_action": None}                       # back to the guess


def test_setting_refuses_a_bad_value_a_part_line_another_bill_and_a_missing_schema(db, monkeypatch):
    with pytest.raises(sp.InvalidPlan):
        sp.set_fluid_action(EID, db.lines[1]["id"], "both")
    with pytest.raises(sp.InvalidPlan):
        sp.set_fluid_action(EID, db.lines[5]["id"], "topup")                   # ชุดซ่อมพวงมาลัยเพาเวอร์: a part
    with pytest.raises(sp.NotFound):
        sp.set_fluid_action(EID, str(uuid.uuid4()), "topup")
    with pytest.raises(sp.NotFound):
        sp.set_fluid_action(str(uuid.uuid4()), db.lines[1]["id"], "topup")
    with pytest.raises(sp.InvalidPlan):
        sp.set_fluid_action("nope", db.lines[1]["id"], "topup")
    monkeypatch.setattr(sp, "has_v105", lambda: False)
    with pytest.raises(sp.NeedsSchema):
        sp.set_fluid_action(EID, db.lines[1]["id"], "topup")
    assert db.updates == []


def _client(monkeypatch):
    from app import main
    object.__setattr__(main.settings, "app_token", "secret")
    monkeypatch.setattr(main.supabase, "configured", lambda: True)
    return main, TestClient(main.app)


def test_the_endpoint_saves_with_the_bill_permission_and_maps_errors(monkeypatch):
    main, c = _client(monkeypatch)
    calls, dropped = [], []
    monkeypatch.setattr(main.service_plan, "set_fluid_action", lambda e, l, a: calls.append((e, l, a)) or {"ready": True, "lines": {}})
    monkeypatch.setattr(main.logsource, "invalidate", lambda: dropped.append("log"))
    monkeypatch.setattr(main.home, "forget_part", lambda name: dropped.append(name))
    url = f"/api/events/{EID}/lines/{uuid.UUID(int=2)}/fluid"
    assert c.patch(url, json={"action": "topup"}).status_code == 403
    r = c.patch(url + "?token=secret", json={"action": "change"})
    assert r.status_code == 200 and calls == [(EID, str(uuid.UUID(int=2)), "change")] and dropped == ["log", "plan"]
    # a person with a bill menu may set it; one without may not
    monkeypatch.setattr(users, "session_user", lambda t: {"id": 1, "name": "x", "username": "x",
                                                          "menus": ["repair_log"] if t == "u_log" else ["sales_sheets"]})
    assert c.patch(url, json={"action": "topup"}, headers={"X-App-Token": "u_log"}).status_code == 200
    r = c.patch(url, json={"action": "topup"}, headers={"X-App-Token": "u_sales"})
    assert r.status_code == 403 and "ไม่มีสิทธิ์" in r.json()["detail"]

    def needs(*a): raise main.service_plan.NeedsSchema(main.service_plan.NEEDS_V105)
    monkeypatch.setattr(main.service_plan, "set_fluid_action", needs)
    r = c.patch(url + "?token=secret", json={"action": "topup"})
    assert r.status_code == 503 and "schema_v105.sql" in r.json()["detail"]

    def bad(*a): raise main.service_plan.InvalidPlan("x")
    monkeypatch.setattr(main.service_plan, "set_fluid_action", bad)
    assert c.patch(url + "?token=secret", json={"action": "x"}).status_code == 422

    def gone(*a): raise main.service_plan.NotFound()
    monkeypatch.setattr(main.service_plan, "set_fluid_action", gone)
    assert c.patch(url + "?token=secret", json={}).status_code == 404


def test_the_bill_page_get_adds_the_fluids_and_writes_nothing(monkeypatch):
    main, c = _client(monkeypatch)
    lines = [{"id": f"l{i}", **ln} for i, ln in enumerate(CHOMROM)]
    asked = []
    monkeypatch.setattr(main.history, "event_detail", lambda eid, with_fluid=False: asked.append(with_fluid) or
                        {"event": {"id": eid, "source": "bill"}, "lines": [{k: v for k, v in ln.items() if k != "fluid_action"} for ln in lines]})
    monkeypatch.setattr(main.service_plan, "has_v105", lambda: False)
    for name in ("insert", "update", "delete", "rpc"):
        monkeypatch.setattr(main.supabase, name, lambda *a, **k: (_ for _ in ()).throw(AssertionError("a GET wrote")))
    d = c.get(f"/api/events/{EID}?token=secret").json()
    assert asked == [False] and d["fluid"]["ready"] is False
    assert {k: v["action"] for k, v in d["fluid"]["lines"].items()} == {"l1": "topup", "l2": "topup"}
    assert d["fluid"]["rule"] == sp.FLUID_RULE and d["fluid"]["text"] == {"topup": "เติม", "change": "เปลี่ยนใหม่"}


def test_event_detail_asks_for_the_choice_only_once_v105_is_in(monkeypatch):
    asked = []
    row = {"id": EID, "event_date": "2026-11-28", "created_at": "2026-11-28T05:00:00+00:00", "source": "bill", "total_cost": 0, "vehicle_id": VID,
           "low_confidence_fields": [], "vehicles": {}}
    monkeypatch.setattr(history.supabase, "select", lambda table, params=None: [row] if table == "maintenance_events" else [])
    monkeypatch.setattr(history.supabase, "select_all", lambda table, params, page=1000: asked.append((table, params["select"])) or [])
    monkeypatch.setattr(history, "_has_summary", lambda: True)
    history.event_detail(EID)
    history.event_detail(EID, True)
    lines = [s for t, s in asked if t == "bill_line_items"]
    assert "fluid_action" not in lines[0] and lines[0].startswith("id,") and lines[1].endswith(",fluid_action")


# ------------------------------------------------------------------ the choice goes through an edit
def test_an_edit_keeps_the_owners_choice_and_refuses_junk(monkeypatch):
    sent = []
    monkeypatch.setattr(events.supabase, "select", lambda table, params: [{"id": VID, "branch": "แก่งคอย"}])
    monkeypatch.setattr(events.supabase, "rpc", lambda fn, args: sent.append(args["p"]["line_items"]))
    monkeypatch.setattr(events, "truck_branch", lambda vid, branch: "แก่งคอย")
    body = {"vehicle_id": VID, "event": {"event_date": "2026-11-28"},
            "line_items": [{"description": "น้ำมันเพาเวอร์", "fluid_action": "change"}, {"description": "ผ้าเบรคหน้า", "fluid_action": None}]}
    events.update_event(EID, body)
    assert sent[0][0]["fluid_action"] == "change" and "fluid_action" not in sent[0][1]
    with pytest.raises(events.InvalidEvent):
        events.update_event(EID, {**body, "line_items": [{"description": "น้ำมันเพาเวอร์", "fluid_action": "maybe"}]})


def test_schema_v105_is_idempotent_and_keeps_the_function_locked():
    sql = (Path(__file__).resolve().parent.parent / "schema_v105.sql").read_text(encoding="utf-8")
    assert "add column if not exists fluid_action" in sql and "drop constraint if exists bill_line_items_fluid_action_check" in sql
    assert "create or replace function update_maintenance_event" in sql and "set search_path = public, pg_temp" in sql
    assert "revoke execute on function update_maintenance_event(jsonb) from public, anon, authenticated" in sql
    assert "enable row level security" in sql and "create table" not in sql


# ------------------------------------------------------------------ the page helpers in Node
NODE = shutil.which("node")
RUNNER = r"""
const vm = require("vm"), fs = require("fs");
const [fleet, plan, test] = process.argv.slice(2).map((p) => fs.readFileSync(p, "utf8"));
const ctx = vm.createContext({ console, JSON, Date, Number, Math, Object, Array, String, RegExp });
ctx.globalThis = ctx;
vm.runInContext(fleet, ctx, { filename: "fleet.js" });
vm.runInContext(plan, ctx, { filename: "plan.js" });
Promise.resolve(vm.runInContext(test, ctx)).then((r) => process.stdout.write(JSON.stringify(r)));     // a test may be async
"""


@pytest.mark.skipif(NODE is None, reason="Node is not installed")
def test_page_helpers(tmp_path):
    test = """(() => {
      const guess = { keys: ["power_steering"], set: null, guess: "topup", reason: "ไม่มีถ่ายน้ำมันเครื่องในบิลนี้ — เดาว่าเติม", action: "topup" };
      const chosen = { ...guess, set: "change", action: "change" };
      const merged = fluidMerge({ ready: true, rule: "R", lines: { a: guess, b: guess } }, { ready: true, lines: { a: chosen } });
      return {
        auto: fluidState(guess), set: fluidState(chosen), none: fluidState(null), merged: [merged.rule, Object.keys(merged.lines)],
        chips: plTopUpChips({ leak_days: 90, leak_count: 2, top_ups: [{ label: "น้ำมันพาวเวอร์", count: 2, last_date: "2026-11-28" },
                                                                         { label: "น้ำมันเบรก / คลัตช์", count: 1, last_date: "2026-11-28" }] }),
        nochips: plTopUpChips({}),
      };
    })()"""
    files = []
    for name, text in (("runner.js", RUNNER), ("test.js", test)):
        p = tmp_path / name
        p.write_text(text, encoding="utf-8")
        files.append(p)
    out = subprocess.run([NODE, str(files[0]), str(STATIC / "fleet.js"), str(STATIC / "plan.js"), str(files[1])],
                         capture_output=True, text=True, encoding="utf-8", env={**os.environ, "TZ": "Asia/Bangkok"}, timeout=30)
    assert out.returncode == 0, out.stderr
    got = json.loads(out.stdout)
    assert got["auto"] == {"on": "topup", "auto": True, "note": "(อัตโนมัติ)", "why": "ไม่มีถ่ายน้ำมันเครื่องในบิลนี้ — เดาว่าเติม"}
    assert got["set"]["on"] == "change" and got["set"]["note"] == "(เลือกเอง)" and "ถ้าให้ระบบเดาจะเป็น “เติม”" in got["set"]["why"]
    assert got["none"] is None and got["merged"] == ["R", ["a"]]
    assert got["chips"] == [{"text": "น้ำมันพาวเวอร์ เติม 2 ครั้งใน 90 วัน — รั่วไหม? (ล่าสุด 28/11/2569)", "warn": True},     # the date in the text: seen on a phone
                            {"text": "น้ำมันเบรก / คลัตช์ เติม 1 ครั้งใน 90 วัน (ล่าสุด 28/11/2569)", "warn": False}]
    assert got["nochips"] == []


def _run_page(tmp_path, test):
    files = []
    for name, text in (("runner.js", RUNNER), ("test.js", test)):
        p = tmp_path / name
        p.write_text(text, encoding="utf-8")
        files.append(p)
    out = subprocess.run([NODE, str(files[0]), str(STATIC / "fleet.js"), str(STATIC / "plan.js"), str(files[1])],
                         capture_output=True, text=True, encoding="utf-8", env={**os.environ, "TZ": "Asia/Bangkok"}, timeout=30)
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout)


# a stand-in for app.js's el(): a plain tree, so the switch can be looked at without a browser
FAKE_EL = """
globalThis.el = (tag, props = {}, ...children) => ({ tag, props, children: children.filter((c) => c != null) });
const walk = (n, f, out = []) => { if (n && typeof n === "object") { if (f(n)) out.push(n); (n.children || []).forEach((c) => walk(c, f, out)); } return out; };
const cls = (n) => String((n.props && n.props.class) || "");
const opts = (n) => walk(n, (x) => cls(x).split(" ").includes("fl-opt"));
"""


@pytest.mark.skipif(NODE is None, reason="Node is not installed")
def test_a_switch_click_also_updates_the_lines_so_a_later_edit_keeps_it(tmp_path):
    # review, 29 Nov 2026: tap เปลี่ยนใหม่, then แก้ไข without reloading -> startEdit seeded the old (null) choice and the edit erased it
    got = _run_page(tmp_path, FAKE_EL + """(async () => {
      const row = (set, guess) => ({ keys: ["power_steering"], set, guess, reason: "r", action: set || guess });
      const d = { event: { id: "E" }, lines: [{ id: "a", description: "น้ำมันเพาเวอร์", fluid_action: null },
                                              { id: "b", description: "น้ำมันเบรคใหญ่", fluid_action: "change" },
                                              { id: "c", description: "ผ้าเบรคหน้า" }],
                  fluid: { ready: true, rule: "R", lines: { a: row(null, "topup"), b: row("change", "topup") } } };
      fleet.event = d; fleet.editing = false;
      const seen = [], sent = [];
      renderPaper = (x) => seen.push(JSON.stringify(x.fluidUi || null));
      api = async (path, opts) => { sent.push([path, opts.method, opts.body]);
        return { ready: true, lines: { a: row("change", "topup"), b: row(null, "topup") } }; };
      const p = saveFluid(d, d.lines[0], "change");
      const busy = seen.slice();
      await saveFluid(d, d.lines[1], "topup");                                  // a second tap while the first saves: refused, and the page shows why
      await p;
      const after = d.lines.map((l) => l.fluid_action);
      // a failed save: the message is kept for that line, beside its switch
      api = async () => { const e = new Error("ต้องรัน schema_v105.sql"); e.status = 503; throw e; };
      await saveFluid(d, d.lines[0], "topup");
      return { sent, busy, after, ui: d.fluidUi, sync: fluidSync([{ id: "x", fluid_action: "topup" }, { id: "y" }], { lines: { x: { set: null } } }) };
    })()""")
    assert got["sent"] == [["/api/events/E/lines/a/fluid", "PATCH", '{"action":"change"}']]
    assert got["busy"] == ['{"busy":"a","errors":{}}']
    assert got["after"] == ["change", None, None]                                # what startEdit will send back with each line
    assert got["ui"] == {"busy": None, "errors": {"a": "บันทึกไม่สำเร็จ: ต้องรัน schema_v105.sql"}}
    assert got["sync"] == [{"id": "x", "fluid_action": None}, {"id": "y"}]


@pytest.mark.skipif(NODE is None, reason="Node is not installed")
def test_the_switch_disables_while_saving_shows_its_error_and_keeps_the_reset_inside_the_reason(tmp_path):
    got = _run_page(tmp_path, FAKE_EL + """(() => {
      const row = { keys: ["power_steering"], set: "change", guess: "topup", reason: "ไม่มีถ่ายน้ำมันเครื่องในบิลนี้ — เดาว่าเติม", action: "change" };
      const d = { event: { id: "E" }, lines: [], fluid: { ready: true, lines: { a: row, b: { ...row, set: null, action: "topup" } } } };
      const idle = fluidCell(d, { id: "a" }, "desc");
      d.fluidUi = { busy: "b", errors: {} };
      const busyOther = fluidCell(d, { id: "a" });
      const busyMine = fluidCell(d, { id: "b" });
      d.fluidUi = { busy: null, errors: { a: "บันทึกไม่สำเร็จ: x" } };
      const failed = fluidCell(d, { id: "a" });
      const notReady = fluidCell({ ...d, fluidUi: null, fluid: { ...d.fluid, ready: false } }, { id: "a" });
      const why = (n) => walk(n, (x) => cls(x).startsWith("fl-why muted"))[0];
      return {
        idle: [cls(idle), opts(idle).map((o) => [o.children.length ? "" : o.props.text, !!o.props.disabled, cls(o)]),
               walk(idle, (x) => cls(x) === "fl-note").map((n) => n.props.text),
               why(idle).props.hidden, walk(why(idle), (x) => cls(x) === "fl-reset").map((n) => n.props.text)],
        busyOther: opts(busyOther).map((o) => !!o.props.disabled),
        busyMine: [cls(busyMine), walk(busyMine, (x) => cls(x) === "fl-note").map((n) => [n.tag, n.props.text])],
        failed: walk(failed, (x) => cls(x) === "fl-why error small").map((n) => [n.props.role, n.props.text]),
        notReady: [opts(notReady).map((o) => !!o.props.disabled), walk(notReady, (x) => cls(x) === "fl-reset").length],
      };
    })()""")
    assert got["idle"][0] == "fl-cell at-desc"                                   # the copy under the description (shown on a phone)
    assert got["idle"][1] == [["เติม", False, "fl-opt"], ["เปลี่ยนใหม่", False, "fl-opt on"]]
    assert got["idle"][2] == ["(เลือกเอง)"] and got["idle"][3] is True             # "ให้ระบบเดา" is no longer next to the note ...
    assert got["idle"][4] == ["ให้ระบบเดา"]                                        # ... but inside the reason, opened on purpose
    assert got["busyOther"] == [True, True]                                      # another line saving: this one cannot be tapped (no lost tap)
    assert got["busyMine"] == ["fl-cell at-cat busy", [["span", "กำลังบันทึก…"]]]
    assert got["failed"] == [["alert", "บันทึกไม่สำเร็จ: x"]]
    assert got["notReady"] == [[True, True], 0]


def test_jobs_recorded_by_hand_that_are_not_plan_items_show_in_the_history():
    # owner, 17 Dec 2026: #51's "ตั้งเบรกมือ / ตั้งเบรก 4 ล้อ / คลัทช์ยัน ตั้งใหม่" recorded in สมุดงานซ่อม did not show on the truck's history
    hand = ev([L("ตั้งเบรกมือ"), L("ตั้งเบรก 4 ล้อ"), L("ถ่ายน้ำมันเครื่อง"), L("น้ำมันเพาเวอร์ (เติม)"), L("  ")], day="2026-12-17", source="manual", eid="m1", km=430_000)
    dealer = {**ev([L("แหวนรองน๊อตแคร้ง"), L("บริการล้างรถฟรี")], source="manual", eid="d1"), "notes": "ประวัติจากศูนย์บริการ (รายงานประวัติการซ่อม)"}
    got = sp.manual_jobs([hand, ev(CHOMROM), dealer], sp.BIG)               # a bill's parts lines (ผ้าเบรคหน้า, ค่าแรงซ่อม) are not jobs, nor a dealer report's: left out
    assert [(r["label"], r["done_date"], r["odometer_km"], r["source"], r["event_id"]) for r in got] == [
        ("ตั้งเบรกมือ", "2026-12-17", 430_000, "manual", "m1"), ("ตั้งเบรก 4 ล้อ", "2026-12-17", 430_000, "manual", "m1")]
    hits, tops = sp.bill_reads([hand], {VID: sp.BIG})                         # the oil change and the top-up still come through bill_reads, once
    assert [h["item_key"] for h in hits] == ["engine_oil"] and [t["item_key"] for t in tops] == ["power_steering"]


def test_the_truck_page_lists_a_hand_recorded_job(monkeypatch):
    monkeypatch.setattr(sp, "today_th", lambda: TODAY)
    monkeypatch.setattr(sp, "_vehicles", lambda **k: [{"id": VID, "vehicle_class": sp.BIG, "vehicle_number": "51", "plate_number": "2ฒฉ 3729"}])
    monkeypatch.setattr(sp, "has_v10", lambda: False)
    monkeypatch.setattr(sp, "has_v105", lambda: True)
    monkeypatch.setattr(sp, "_groups", lambda: {})
    monkeypatch.setattr(sp, "_vehicle_groups", lambda: {})
    monkeypatch.setattr(sp, "_plan_settings", lambda: {"soon_days": 10})
    monkeypatch.setattr(sp, "_snoozes", lambda: {})
    monkeypatch.setattr(sp.supabase, "select_all", lambda table, params: [ev([L("เปลี่ยนลูกหมากเกียร์")], day="2026-11-20", source="manual", eid="m2"),
                                                                           ev([L("ถ่ายน้ำมันเครื่อง")], day="2026-11-10", eid="b1")])
    from app import tyres
    monkeypatch.setattr(tyres, "has_v36", lambda: False)
    d = sp.vehicle_detail(VID)
    assert [(h["label"], h["done_date"], h.get("event_id")) for h in d["history"]] == [
        ("เปลี่ยนลูกหมากเกียร์", "2026-11-20", "m2"), ("น้ำมันเครื่อง", "2026-11-10", "b1")]
