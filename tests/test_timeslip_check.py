"""ใบลงเวลา against the scans (app/timeslip_check.py, owner 7 Dec 2026): one test per row of the scan-primary table, over real timetable
months -- attendance.build_month on made-up scans --, plus the guards: the bulk suggestions and the pay count never move, slip-only days
never enter days[], the pilot cut-off, the loaded-to date, the clerk's items and the fingerprint."""
import copy
from datetime import date, datetime

import pytest

from app import attendance as at
from app import payroll
from app import timeslip_check as tc

MONTH = "2026-12"                                   # 26/11/2026 - 25/12/2026; slips handed out 07/12/2026
FIRST, LAST = date(2026, 11, 26), date(2026, 12, 25)
E1 = "11111111-1111-1111-1111-111111111111"
E2 = "22222222-2222-2222-2222-222222222222"
E3 = "33333333-3333-3333-3333-333333333333"


def dt(day, hhmm):
    return datetime.fromisoformat(f"{day}T{hhmm}:00")


def emp(eid, code, position="ผลิต", **kw):
    return {"id": eid, "code": code, "prefix": "นาย", "full_name": f"คน {code}", "position": position, "branch": "สระบุรี", "status": "active",
            "pay_group": "company", **kw}


def shifts(*days, start="07:00", end="19:00"):
    return [t for d in days for t in (dt(d, start), dt(d, end))]


def month(punches, reviews=(), emps=None):
    emps = emps or {E1: emp(E1, "SB-FR001")}
    return at.build_month(MONTH, emps, punches, list(reviews))


def row(day, d_in="", d_out="", n_in="", n_out="", ot="", remark="", remark_class="", sure=None, marked_off=False):
    return {"date": day, "d_in": d_in, "d_out": d_out, "n_in": n_in, "n_out": n_out, "ot": ot, "remark": remark, "remark_class": remark_class,
            "sure": sure or {}, "marked_off": marked_off}


def slip(rows, eid=E1, code="SB-FR001", slip_id=1, state="checked", variant="day_night", summary=None, **kw):
    return {"slip_id": slip_id, "employee_id": eid, "code": code, "name": f"คน {code}", "variant": variant, "state": state, "rows": rows,
            "summary": summary or {"total_days": "", "total_ot": "", "remark": ""}, **kw}


def attach(out, slips, **meta):
    return tc.attach(out, slips, {"loaded_to": "2026-12-20", **meta})


def person(out, eid=E1):
    return next(p for p in out["people"] if p["employee_id"] == eid)


def day(out, iso, eid=E1):
    return next(d for d in person(out, eid)["days"] if d["date"] == iso)


def items(out, kind=None):
    return [i for i in out["slip"]["items"] if kind is None or i["kind"] == kind]


# --------------------------------------------------------------------------------------------- reading a row
def test_times_digits_and_remarks_are_read_and_bad_cells_are_unsure():
    assert tc.parse_time("07:00") == 420 and tc.parse_time("7.30") == 450 and tc.parse_time("8") == 480 and tc.parse_time("") is None
    assert tc.parse_time("๑๙.๐๐") == 19 * 60 and tc.parse_time("၁၉:၃၀") == 19 * 60 + 30        # Thai and Myanmar digits
    for bad in ("✓", "〃", "25:00", "7.75"):
        with pytest.raises(ValueError):
            tc.parse_time(bad)
    assert tc.classify("ลาป่วย") == "leave_sick" and tc.classify("ลาครึ่งวัน") == "leave_half" and tc.classify("ลืมสแกน") == "forgot_scan"
    assert tc.classify("ลา") == "leave" and tc.classify("ขึ้นรถ") == "truck" and tc.classify("ไปธุระที่บ้าน") == "other" and tc.classify("") == "none"
    assert tc.classify("နေမကောင်း", "leave_sick") == "leave_sick"                 # Burmese text: the reader's class
    sd = tc.slip_day(row("2026-12-08", "19:00", "07:00"))
    assert sd["minutes"] == 12 * 60 and sd["worked"] and sd["sure"]                 # a night crosses midnight
    sd = tc.slip_day(row("2026-12-08", "07:00", "✓", ot="2", sure={"ot": False}))
    assert not sd["sure"] and sd["unsure"] == ["d_out", "ot"]
    off = tc.slip_day(row("2026-12-08", marked_off=True))
    assert off["kind"] == "off" and off["away"] and not off["blank"]
    both = tc.slip_day(row("2026-12-08", "07:00", "19:00", "19:00", "07:00"), "shift12")
    assert both["double"] and [b["band"] for b in both["bands"]] == ["กะที่ 1", "กะที่ 2"]


# --------------------------------------------------------------------------------------------- the table, row by row
def test_scan_day_ok_and_slip_agrees_or_is_blank_shows_nothing_and_is_counted():
    out = attach(month({E1: shifts("2026-12-08", "2026-12-09", "2026-12-10")}),
                 [slip([row("2026-12-08", "07:00", "19:00"), row("2026-12-10", "7.00", "19.25")])])     # 25 minutes off: the same
    assert [day(out, x)["slip"]["status"] for x in ("2026-12-08", "2026-12-09", "2026-12-10")] == ["match"] * 3
    assert day(out, "2026-12-09")["slip"]["kind"] == "blank"                       # a blank row on a scanned day: never "did not work"
    assert items(out) == [] and out["slip"]["match"] == 3 and person(out)["slip"]["summary"]["match"] == 3
    assert out["slip"]["note"] == {"slips": 1, "checked": True, "mismatch": 0, "open": 0}


def test_a_single_scan_keeps_todays_rule_and_the_slip_times_are_context():
    out = attach(month({E1: [dt("2026-12-08", "07:00")] + shifts("2026-12-10")}),
                 [slip([row("2026-12-08", "07:00", "19:00", remark="ลืมสแกน")])])
    d = day(out, "2026-12-08")
    assert d["flag"] == "single" and d["suggest"] == "half"                         # FREE_SINGLES, unchanged
    assert d["slip"]["kind"] == "single" and d["slip"]["rec"] is None and d["slip"]["strength"] is None
    assert "07:00–19:00" in d["slip"]["text"] and d["slip"]["facts"]["remark_kind"] == "forgot_scan"
    assert items(out) == []


def test_a_short_day_with_a_leave_remark_is_recommended_by_the_scanned_time():
    punches = (shifts("2026-12-08", end="13:30") + shifts("2026-12-11", end="10:00") + shifts("2026-12-14", end="18:45"))
    out = attach(month({E1: punches}), [slip([row("2026-12-08", "07:00", "13:30", remark="ลาครึ่งวัน"),
                                              row("2026-12-11", "07:00", "10:00", remark="ป่วย"),
                                              row("2026-12-14", "07:00", "18:45", remark="กลับก่อน")])])
    half, unpaid = day(out, "2026-12-08")["slip"], day(out, "2026-12-11")["slip"]
    assert (half["kind"], half["rec"]["decision"], half["rec"]["manual"], half["strength"]) == ("short_remark", "half", False, "look")
    assert unpaid["rec"]["decision"] == "unpaid" and "3:00" in unpaid["why"]       # under half a shift scanned
    minor = day(out, "2026-12-14")
    assert minor["minor"] and minor["slip"]["rec"] is None and not minor["slip"]["strength"]       # MINOR_SHORT: as today
    assert [i["date"] for i in items(out)] == ["2026-12-08", "2026-12-11"] and all(i["group"] == "look" for i in items(out))


def test_no_scans_and_the_slip_says_worked_suggests_adding_the_day_in_look():
    out = attach(month({E1: shifts("2026-12-08", "2026-12-15")}),
                 [slip([row("2026-12-09", "07:00", "19:00"), row("2026-12-11", "07:00", "13:00"), row("2026-12-12", "07:00", "")])])
    extra = {x["date"]: x for x in person(out)["slip"]["extra"]}
    full, half, one = extra["2026-12-09"], extra["2026-12-11"], extra["2026-12-12"]
    assert full["rec"] == {"decision": "approve", "manual": True, "label": "เพิ่ม เต็มวัน"} and full["strength"] == "look"
    assert half["rec"]["decision"] == "half" and half["rec"]["label"] == "เพิ่ม ครึ่งวัน"
    assert one["rec"] is None and one["strength"] == "look"                         # one time only: the owner chooses
    assert "2026-12-09" not in {d["date"] for d in person(out)["days"]}             # never into days[]
    assert full["facts"]["bands"] == [{"band": "กลางวัน", "in": "07:00", "out": "19:00"}]
    it = next(i for i in items(out) if i["date"] == "2026-12-09")
    assert it["extra"] and it["open"] and it["note"].startswith("ใบลงเวลา: ไม่มีสแกน")


def test_a_machine_gap_day_puts_the_added_day_in_the_clear_group():
    ids = [f"{n}0000000-0000-0000-0000-000000000000" for n in range(1, 7)]
    all_days = [f"2026-12-{x:02d}" for x in range(1, 16)]
    punches = {eid: shifts(*[x for x in all_days if x != "2026-12-10" or eid == ids[5]]) for eid in ids}
    emps = {eid: emp(eid, f"SB-FR{n:03d}") for n, eid in enumerate(ids, 1)}
    slips = [slip([row("2026-12-10", "07:00", "19:00")], eid=eid, code=f"SB-FR{n:03d}", slip_id=n) for n, eid in enumerate(ids[:4], 1)]
    out = attach(month(punches, emps=emps), slips, loaded_to="2026-12-15")
    assert out["slip"]["gap_days"] == ["2026-12-10"]
    added = items(out, "add")
    assert len(added) == 4 and all(i["group"] == "clear" and i["rec"]["decision"] == "approve" for i in added)
    assert out["slip"]["counts"]["clear"] == 4 and out["slip"]["bulk"] is True
    # one person alone missing a day is no machine gap
    alone = attach(month(punches, emps=emps), slips[:1], loaded_to="2026-12-15")
    assert alone["slip"]["gap_days"] == [] and items(alone, "add")[0]["group"] == "look"


def test_a_fully_scanned_day_is_never_a_machine_gap_however_many_slips_claim_it():
    ids = [f"{n:08d}-0000-0000-0000-000000000000" for n in range(1, 21)]
    all_days = [f"2026-12-{x:02d}" for x in range(1, 16)]
    emps = {eid: emp(eid, f"SB-FR{n:03d}") for n, eid in enumerate(ids, 1)}
    # three of the twenty forgot 10/12 while the other seventeen scanned: the machine worked
    punches = {eid: shifts(*[x for x in all_days if x != "2026-12-10" or n > 3]) for n, eid in enumerate(ids, 1)}
    slips = [slip([row("2026-12-10", "07:00", "19:00")], eid=eid, code=f"SB-FR{n:03d}", slip_id=n) for n, eid in enumerate(ids[:3], 1)]
    out = attach(month(punches, emps=emps), slips, loaded_to="2026-12-15")
    assert out["slip"]["gap_days"] == [] and all(i["group"] == "look" for i in items(out, "add")) and out["slip"]["counts"]["clear"] == 0
    # new hires not enrolled yet are all-missing by definition: their slips never make a day one click
    new = [f"9{n:07d}-0000-0000-0000-000000000000" for n in range(1, 4)]
    hires = [slip([row(f"2026-12-{x:02d}", "07:00", "19:00") for x in range(8, 16)], eid=eid, code=f"SB-FR9{n:02d}", slip_id=90 + n)
             for n, eid in enumerate(new, 1)]
    out = attach(month({eid: shifts(*all_days) for eid in ids}, emps=emps), hires, loaded_to="2026-12-15")
    assert out["slip"]["gap_days"] == [] and out["slip"]["counts"]["clear"] == 0 and len(items(out, "add")) == 24


def test_a_slip_day_outside_the_employment_span_is_information_only():
    out = attach(month({E1: shifts("2026-12-12")}), [slip([row("2026-12-08", "07:00", "19:00"), row("2026-12-14", "07:00", "19:00")])],
                 employees={E1: {"code": "SB-FR001", "start_date": "2026-12-10", "status": "active"}})
    before = next(x for x in person(out)["slip"]["extra"] if x["date"] == "2026-12-08")
    assert before["kind"] == "span" and before["rec"] is None and before["ack"] and "ก่อนวันเริ่มงาน 10/12/2026" in before["why"]
    assert next(x for x in person(out)["slip"]["extra"] if x["date"] == "2026-12-14")["kind"] == "add"


def test_no_scans_and_a_leave_remark_needs_nothing_and_is_counted():
    out = attach(month({E1: shifts("2026-12-08")}), [slip([row("2026-12-09", remark="ลากิจ"), row("2026-12-11", marked_off=True),
                                                            row("2026-12-12", remark="ลาป่วย"), row("2026-12-13", remark="", remark_class="absent")])])
    assert items(out) == []                                                          # day rate: leave is unpaid, nothing to write
    assert person(out)["slip"]["summary"]["leave"] == {"ลากิจ": 1, "หยุด": 1, "ลาป่วย": 1}
    assert {x["kind"] for x in person(out)["slip"]["extra"]} == {"leave"}


def test_full_scans_but_the_slip_says_leave_is_an_information_item():
    out = attach(month({E1: shifts("2026-12-08")}), [slip([row("2026-12-08", remark="ขาด")])])
    s = day(out, "2026-12-08")["slip"]
    assert s["kind"] == "away_scanned" and s["ack"] and s["rec"] is None
    assert s["why"] == "สแกนครบแต่ใบลงเวลาเขียนว่า ขาด: อาจเขียนผิดแถว หรือสแกนแทนกัน"
    assert items(out)[0]["group"] == "info" and items(out)[0]["open"]


def test_double_shift_disagreements_are_information_and_agreement_is_quiet():
    punches = (shifts("2026-12-08")                                                 # one shift, slip writes both bands
               + [dt("2026-12-11", "07:00"), dt("2026-12-11", "19:00"), dt("2026-12-11", "19:30"), dt("2026-12-12", "07:00")]   # two shifts
               + [dt("2026-12-15", "07:00"), dt("2026-12-15", "19:00"), dt("2026-12-15", "19:30"), dt("2026-12-16", "07:00")])
    rows = [row("2026-12-08", "07:00", "19:00", "19:00", "07:00"), row("2026-12-11", "07:00", "19:00"),
            row("2026-12-15", "07:00", "19:00", "19:30", "07:00")]
    leader = {E1: emp(E1, "SB-FR001", position="หัวหน้างาน")}      # counted 2 by the scans alone
    out = attach(month({E1: punches}, emps=leader), [slip(rows)])
    assert payroll.two_shifts(day(out, "2026-12-11"), 720)
    one, two = day(out, "2026-12-08")["slip"], day(out, "2026-12-11")["slip"]
    assert one["kind"] == "double_slip" and one["why"] == "ใบเขียนควบกะ สแกนกะเดียว: นับ 1 วันตามสแกน" and one["rec"] is None
    assert two["kind"] == "double_scan" and two["ack"] and two["rec"] is None
    assert day(out, "2026-12-15")["slip"]["status"] == "match"
    # anyone else (owner, 29 Dec 2026): one day until he presses ควบกะ -- the slip writing two shifts is said; one
    # shift on it is what pay counts, so only its time out is said
    out = attach(month({E1: punches}), [slip(rows)])
    assert day(out, "2026-12-11")["slip"]["kind"] == "time"
    ask = day(out, "2026-12-15")["slip"]
    assert ask["kind"] == "double_ask" and ask["ack"] and ask["rec"] is None and "นับ 1 วันจนกว่าคุณจะกด ควบกะ" in ask["why"]
    assert all(i["rec"] is None for i in items(out))                                # scans primary: no review writes


def test_a_time_beyond_30_minutes_is_information_and_the_scan_wins():
    out = attach(month({E1: shifts("2026-12-08") + shifts("2026-12-09", end="19:40")}),
                 [slip([row("2026-12-08", "07:00", "20:00"), row("2026-12-09", "07:00", "20:00")])])
    far = day(out, "2026-12-08")["slip"]
    assert far["kind"] == "time" and far["rec"] is None and far["ack"]
    assert far["why"] == "ใบ 07:00–20:00 · สแกน 07:00–19:00 (ห่าง 60 นาที) · นับตามสแกน"
    assert day(out, "2026-12-09")["slip"]["status"] == "match"                     # 20 minutes: the same
    assert day(out, "2026-12-08")["flag"] == "ok" and day(out, "2026-12-08")["suggest"] is None


def test_ot_is_a_separate_information_list_from_scanned_minutes_past_the_shift():
    out = attach(month({E1: shifts("2026-12-08", end="21:00") + shifts("2026-12-09")}),
                 [slip([row("2026-12-08", "07:00", "21:00", ot="2"), row("2026-12-09", "07:00", "19:00", ot="4")],
                       summary={"total_days": "2", "total_ot": "6", "ot_row": "6", "remark": ""})])
    ot = person(out)["slip"]["ot"]
    assert day(out, "2026-12-08")["ot_minutes"] == 0                                # Saraburi: the timetable has no OT
    assert ot["days"] == [{"date": "2026-12-08", "slip": 2, "scan_minutes": 110, "differ": False},
                          {"date": "2026-12-09", "slip": 4, "scan_minutes": 0, "differ": True}]
    assert (ot["slip_hours"], ot["written"], ot["written_row"], ot["scan_minutes"], ot["differ"]) == (6, 6, 6, 110, 1)
    assert items(out) == []                                                          # no button, no item


def test_the_bookkeepers_summary_against_icebox_count_is_one_person_item():
    punches = {E1: shifts("2026-12-08", "2026-12-09") + [dt("2026-12-11", "07:00")]}
    out = attach(month(punches), [slip([row("2026-12-08", "07:00", "19:00")], summary={"total_days": "๕ วัน", "total_ot": "", "remark": ""})])
    it = items(out, "sum_days")
    assert len(it) == 1 and it[0]["date"] == "summary" and it[0]["ack"]
    assert it[0]["why"] == "ใบสรุป 5 วัน · IceBox นับ 2 วัน (รอตัดสิน 1 วัน): ใช้ตามรายวัน"
    assert person(out)["slip"]["summary"]["counted_days"] == 2.0
    same = attach(month({E1: shifts("2026-12-08", "2026-12-09")}), [slip([], summary={"total_days": "2"})])
    assert items(same, "sum_days") == []


def test_an_owner_decision_is_never_resuggested_and_a_contradiction_is_said_once():
    rv = [{"employee_id": E1, "work_date": "2026-12-08", "decision": "unpaid", "deduct_amount": 0, "note": "x", "manual": False},
          {"employee_id": E1, "work_date": "2026-12-10", "decision": "half", "deduct_amount": 0, "note": "", "manual": False},
          {"employee_id": E1, "work_date": "2026-12-12", "decision": "approve", "deduct_amount": 0, "note": "", "manual": False},
          {"employee_id": E1, "work_date": "2026-12-14", "decision": "approve", "deduct_amount": 0, "note": "", "manual": True}]
    punches = shifts("2026-12-08") + [dt("2026-12-10", "07:00")] + shifts("2026-12-12", end="13:00")
    out = attach(month({E1: punches}, rv), [slip([row("2026-12-08", "07:00", "19:00"), row("2026-12-10", "07:00", "19:00", remark="ลืมสแกน"),
                                                  row("2026-12-12", "07:00", "13:00", remark="ลาครึ่งวัน"), row("2026-12-14", remark="ลากิจ")])])
    told = day(out, "2026-12-08")["slip"]
    assert told["kind"] == "decided" and told["why"] == "คุณตัดสินแล้ว: ไม่จ่าย · ใบลงเวลาบอก: ทำงานเต็มวัน" and told["rec"] is None
    assert day(out, "2026-12-10")["slip"]["status"] == "match"                     # the forgotten-scan half day: the slip never removes it
    assert day(out, "2026-12-12")["slip"]["why"] == "คุณตัดสินแล้ว: อนุมัติ · ใบลงเวลาบอก: ครึ่งวัน"
    assert day(out, "2026-12-14")["slip"]["why"] == "คุณตัดสินแล้ว: อนุมัติ · ใบลงเวลาบอก: ลากิจ"
    assert all(i["rec"] is None for i in items(out)) and all(i["kind"] == "decided" for i in items(out))
    assert [d["review"]["decision"] for d in person(out)["days"]] == ["unpaid", "half", "approve", "approve"]


def test_a_truck_remark_of_a_second_rate_worker_links_to_the_truck_day_question():
    emps = {E1: emp(E1, "SB-FR001"), E2: emp(E2, "SB-FR002")}
    punches = {E1: shifts("2026-12-08", end="16:00"), E2: shifts("2026-12-08")}
    slips = [slip([row("2026-12-08", "07:00", "16:00", remark="ขึ้นรถ"), row("2026-12-09", "05:00", "15:00", remark="ตามรถ")]),
             slip([row("2026-12-08", "07:00", "19:00", remark="ขึ้นรถ")], eid=E2, code="SB-FR002", slip_id=2)]
    out = attach(month(punches, emps=emps), slips, second_rate=[E1])
    s = day(out, "2026-12-08")["slip"]
    assert (s["kind"], s["link"], s["rec"]) == ("truck", "truck", None)
    extra = person(out)["slip"]["extra"][0]
    assert extra["kind"] == "truck" and extra["rec"] is None                       # no เพิ่ม suggestion on a ride either
    other = day(out, "2026-12-08", E2)["slip"]
    assert other["kind"] == "other" and other["rec"] is None and not other["ack"]  # not a second-rate worker: the remark is shown raw


def test_a_leave_remark_on_a_short_day_of_a_second_rate_worker_has_no_preselect():
    out = attach(month({E1: shifts("2026-12-08", end="15:00")}), [slip([row("2026-12-08", "07:00", "15:00", remark="ลา")])], second_rate=[E1])
    s = day(out, "2026-12-08")["slip"]
    assert s["kind"] == "short_remark" and s["rec"] is None and "อาจเป็นวันเด็กรถ" in s["why"]


def test_unsure_unmatched_clash_held_pending_and_unknown_forms_go_to_the_clerk_with_no_recommendation():
    emps = {E1: emp(E1, "SB-FR001"), E2: emp(E2, "SB-FR002"), E3: emp(E3, "SB-FR003")}
    punches = {E1: shifts("2026-12-08"), E2: shifts("2026-12-08"), E3: shifts("2026-12-08")}
    slips = [slip([row("2026-12-09", "07:00", "19:00", sure={"d_out": False})], slip_id=1),
             slip([row("2026-12-09", "07:00", "19:00")], eid=None, code="SB-FR099", slip_id=2),
             slip([row("2026-12-09", "07:00", "19:00")], eid=E2, code="SB-FR002", slip_id=3),
             slip([row("2026-12-10", "07:00", "19:00")], eid=E2, code="SB-FR002", slip_id=4),
             slip([row("2026-12-09", "07:00", "19:00")], eid=E3, code="SB-FR003", slip_id=5, variant="")]
    out = attach(month(punches, emps=emps), slips)
    assert items(out) == []                                                          # nothing reaches the owner
    assert sorted((f["slip_id"], f["kind"]) for f in out["slip"]["fix"]) == [(1, "unsure"), (2, "unmatched"), (3, "clash"), (4, "clash"), (5, "variant")]
    assert person(out)["slip"]["extra"][0]["status"] == "unsure"
    assert out["slip_people"][0]["kind"] == "unmatched" and out["slip_people"][0]["code"] == "SB-FR099"
    assert day(out, "2026-12-08", E2)["slip"]["status"] == "held" and day(out, "2026-12-08", E3)["slip"]["status"] == "held"
    assert out["slip"]["note"]["checked"] is False
    held = attach(month({E1: shifts("2026-12-08")}), [slip([row("2026-12-09", "07:00", "19:00")], state="held", hold="ใบนี้เขียนเดือน ต.ค.")])
    assert held["slip"]["fix"][0]["text"] == "ใบนี้เขียนเดือน ต.ค." and items(held) == []
    pending = attach(month({E1: shifts("2026-12-08")}), [slip([row("2026-12-09", "07:00", "19:00")], state="read")])
    assert day(pending, "2026-12-08")["slip"]["text"] == "ใบ: ยังไม่ตรวจ" and items(pending) == []
    assert pending["slip"]["note"] == {"slips": 1, "checked": False, "mismatch": 0, "open": 0}
    twin = attach(month({E1: shifts("2026-12-08")}), [slip([], slip_id=1), slip([], slip_id=2, state="twin")])
    assert twin["slip"]["fix"] == []                                                 # a twin is kept once, never a clash


def test_a_free_text_remark_is_shown_raw_with_no_recommendation():
    out = attach(month({E1: shifts("2026-12-08")}), [slip([row("2026-12-08", "07:00", "19:00", remark="ไปธุระที่บ้าน"),
                                                            row("2026-12-09", remark="ไปธุระที่บ้าน")])])
    s = day(out, "2026-12-08")["slip"]
    assert (s["kind"], s["text"], s["rec"], s["ack"]) == ("other", "ไปธุระที่บ้าน", None, False)
    note = person(out)["slip"]["extra"][0]
    assert note["kind"] == "note" and note["rec"] is None and items(out) == []


def test_rows_before_the_pilot_date_never_recommend():
    out = attach(month({E1: shifts("2026-11-28", "2026-12-08")}), [slip([row("2026-12-03", "07:00", "19:00"), row("2026-11-28", remark="ขาด")])])
    early = person(out)["slip"]["extra"][0]
    assert early["date"] == "2026-12-03" and early["rec"] is None and early["strength"] is None and "ก่อนเริ่มใช้ใบลงเวลา 07/12/2026" in early["why"]
    assert day(out, "2026-11-28")["slip"]["ack"] is False and items(out) == []


def test_slip_days_after_the_last_loaded_scan_are_left_alone():
    out = attach(month({E1: shifts("2026-12-08")}), [slip([row("2026-12-16", "07:00", "19:00")])], loaded_to="2026-12-15")
    assert person(out)["slip"]["extra"] == [] and out["slip"]["loaded_to"] == "2026-12-15"
    derived = tc.attach(month({E1: shifts("2026-12-08", "2026-12-14")}), [slip([row("2026-12-14", "07:00", "19:00"), row("2026-12-13", "07:00", "19:00")])])
    assert derived["slip"]["loaded_to"] == "2026-12-13" and [x["date"] for x in person(derived)["slip"]["extra"]] == ["2026-12-13"]
    uploads = {**month({E1: shifts("2026-12-08")}), "uploads": [{"period_start": "2026-11-26", "period_end": "2026-12-10"}]}
    assert tc.attach(uploads, [])["slip"]["loaded_to"] == "2026-12-10"


def test_a_night_written_on_the_row_it_ends_matches_the_day_it_started():
    out = attach(month({E1: [dt("2026-12-09", "19:00"), dt("2026-12-10", "07:00")]}), [slip([row("2026-12-10", n_in="19:00", n_out="07:00")])])
    assert day(out, "2026-12-09")["slip"]["status"] == "match" and day(out, "2026-12-09")["slip"]["facts"]["row"] == "2026-12-10"
    assert person(out)["slip"]["extra"] == []
    # the midnight crew: the 23:55 IN counts for the next day (work_day); the card's HH:MM sits the evening before
    d = {"date": "2026-12-10", "shifts": [{"in": "23:55", "out": "12:00", "minutes": 725, "next_day": True}]}
    assert tc.overlap(tc.slip_day(row("2026-12-10", "00:00", "12:00")), d) >= 700
    assert tc.match_rows([tc.slip_day(row("2026-12-10", "00:00", "12:00"))], [d]) == {"2026-12-10": "2026-12-10"}


def test_a_row_whose_own_scanned_day_went_to_a_neighbour_row_never_adds_that_day():
    # the midnight crew: 09/12's 00:00-12:00 is placed on 10/12's scans (00:05-08:00, short); 10/12's own row is left over
    out = attach(month({E1: [dt("2026-12-10", "00:05"), dt("2026-12-10", "08:00")]}),
                 [slip([row("2026-12-09", "00:00", "12:00"), row("2026-12-10", "12:30", "23:30")])])
    dates = {d["date"] for d in person(out)["days"]}
    extra = person(out)["slip"]["extra"]
    assert all(x["rec"] is None and x["strength"] is None for x in extra if x["date"] in dates)
    moved = next(x for x in extra if x["date"] == "2026-12-10")
    assert moved["kind"] == "moved" and moved["status"] == "info" and "ไม่มีสแกน" not in moved["why"]
    assert not [i for i in items(out) if i["date"] == "2026-12-10" and i["rec"]]


def test_a_slip_whose_person_has_no_timetable_row_is_listed_apart():
    out = attach(month({E1: shifts("2026-12-08")}), [slip([row("2026-12-09", "07:00", "19:00")], eid=E3, code="SB-FR003", slip_id=7)],
                 employees={E3: {"code": "SB-FR003", "name": "นาย คนใหม่", "start_date": "2026-12-01", "status": "active"}})
    sp = out["slip_people"]
    assert len(sp) == 1 and sp[0]["kind"] == "no_timetable" and sp[0]["name"] == "นาย คนใหม่"
    assert sp[0]["extra"][0]["rec"]["decision"] == "approve" and items(out, "add")[0]["employee_id"] == E3
    assert E3 not in {p["employee_id"] for p in out["people"]}


def test_uniform_times_are_flagged_and_keep_an_added_day_out_of_one_click():
    days = [f"2026-12-{x:02d}" for x in range(8, 17)]
    punches = [t for i, x in enumerate(days) for t in (dt(x, f"06:{30 + i * 3:02d}"), dt(x, "19:00"))]       # starts 06:30 .. 06:54
    rows = [row(x, "07:00", "19:00") for x in days] + [row("2026-12-18", "07:00", "19:00")]
    out = attach(month({E1: punches}), [slip(rows)])
    assert person(out)["slip"]["uniform"] is True
    add = items(out, "add")[0]
    assert add["group"] == "look" and "เหมือนกันทุกวัน" in add["why"]


# --------------------------------------------------------------------------------------------- the guards
def test_existing_suggestions_totals_and_the_pay_count_are_unchanged_by_attach():
    punches = {E1: [dt(f"2026-12-{x:02d}", "07:00") for x in (8, 10, 12, 14)] + shifts("2026-12-16")}
    before = month(punches)
    after = attach(copy.deepcopy(before), [slip([row(f"2026-12-{x:02d}", "07:00", "19:00", remark="ลืมสแกน") for x in (8, 10, 12, 14, 16, 18)])])
    assert [d["suggest"] for d in person(after)["days"]] == [d["suggest"] for d in person(before)["days"]] == ["half", "half", "half", None, None]
    assert after["totals"]["suggested"] == before["totals"]["suggested"] == 3
    assert {k: v for k, v in after["totals"].items() if not k.startswith("slip_")} == before["totals"]
    assert payroll.count_attendance(person(after), FIRST, LAST) == payroll.count_attendance(person(before), FIRST, LAST)
    assert [d["date"] for d in person(after)["days"]] == [d["date"] for d in person(before)["days"]]          # 18/12 stays extra
    assert [x["date"] for x in person(after)["slip"]["extra"]] == ["2026-12-18"]
    stripped = copy.deepcopy(after)
    for p in stripped["people"]:
        p.pop("slip", None)
        for d in p["days"]:
            d.pop("slip", None)
    for k in ("slip", "slip_people"):
        stripped.pop(k)
    for k in ("slip_mismatch", "slip_open"):
        stripped["totals"].pop(k)
    assert stripped == before                                                        # only keys were added


def test_the_fingerprint_is_stable_acks_close_items_and_an_exported_month_warns():
    def run(**meta):
        return attach(month({E1: shifts("2026-12-08")}), [slip([row("2026-12-08", remark="ขาด"), row("2026-12-09", "07:00", "19:00")])], **meta)
    a, b = run(), run()
    assert a["slip"]["fingerprint"] == b["slip"]["fingerprint"] and a["totals"]["slip_open"] == 2
    acked = run(acks={f"{E1}:2026-12-08:away_scanned": {"by": "owner"}})
    assert acked["totals"]["slip_open"] == 1 and acked["slip"]["fingerprint"] != a["slip"]["fingerprint"]
    assert next(i for i in items(acked) if i["kind"] == "away_scanned")["acked"] is True
    exported = run(exported={"at": "2026-12-26T10:00:00"})
    assert exported["slip"]["bulk"] is False and exported["slip"]["exported"]["text"] == "เดือนนี้ส่งออกแล้ว — ยืนยันแล้วต้องดาวน์โหลดใหม่"
    assert a["slip"]["note_words"] == "ใบลงเวลา: ตรวจแล้ว · ไม่ตรง 2 · รอตัดสิน 2"
    assert tc.note_words({"slips": 0}) == ""


# --------------------------------------------------------------------------------------------- the store's shape (app/timeslip.py)
def test_from_store_reads_what_timeslip_slips_for_gives():
    """timeslip.slips_for's slips (plain_slip, from stored reads) through from_store into attach: a blank row's OT 0 is blank (never a
    written row), a written OT is hours, an unsure cell stays unsure, the รวม row's OT is ot_row, pending slips stay grey."""
    from app import timeslip as ts

    def read(d_in="", d_out="", ot="", remark="", cls="none", unsure=()):
        return {"d_in": d_in, "d_out": d_out, "n_in": "", "n_out": "", "ot": ot, "remark": remark, "remark_class": cls, "off": False,
                "unsure": list(unsure), "crossed": []}
    stored = {"id": 5, "employee_id": E1, "page": 1, "pos": 0, "variant": "day_night", "uniform": False, "state": "checked", "edits": {},
              "rows": [{"day": 8, "a": read("07:00", "19:00", ot="2"), "b": read("07:00", "19:00", ot="2")},
                       {"day": 9, "a": read("07:00", "19:00", unsure=["d_out"]), "b": read("07:00", "19:00")},
                       {"day": 10, "a": read("07:00", "19:00"), "b": read("07:00", "19:00")}],
              "summary": {"a": {"total_days": "3", "total_ot_row": "2"}, "b": {"total_days": "3", "total_ot_row": "2"}}}
    got = {"month": MONTH, "ready": True, "sheet_id": 1, "status": "checked", "acks": {},
           "slips": [ts.plain_slip(stored, MONTH, {E1: {"code": "SB-FR001", "name": "คน SB-FR001"}})],
           "pending": [{"slip_id": 6, "employee_id": E2, "code": "SB-FR002", "name": "คน SB-FR002", "state": "read", "variant": "day_night", "hold": None}]}
    slips = tc.from_store(got)
    s = slips[0]
    by = {r["date"]: r for r in s["rows"]}
    assert by["2026-12-08"]["ot"] == "2" and by["2026-11-26"]["ot"] == "" and "days" not in s
    assert s["summary"] == {"total_days": 3, "total_ot": None, "ot_row": 2, "remark": ""}
    assert tc.slip_day(by["2026-11-26"])["blank"] and tc.slip_day(by["2026-12-08"])["ot"] == 2
    assert tc.slip_day(by["2026-12-09"])["unsure"] == ["d_out"]
    assert slips[1] == got["pending"][0] and tc.from_store(None) == [] and tc.from_store({"slips": [], "pending": []}) == []
    emps = {E1: emp(E1, "SB-FR001"), E2: emp(E2, "SB-FR002")}
    out = attach(month({E1: shifts("2026-12-08", "2026-12-09"), E2: shifts("2026-12-08")}, emps=emps), slips)
    assert day(out, "2026-12-08")["slip"]["status"] == "match" and day(out, "2026-12-09")["slip"]["status"] == "unsure"
    assert [d["date"] for d in person(out)["slip"]["extra"]] == ["2026-12-10"] and person(out)["slip"]["ot"]["written_row"] == 2
    assert [f["kind"] for f in out["slip"]["fix"]] == ["unsure"] and day(out, "2026-12-08", E2)["slip"]["text"] == "ใบ: ยังไม่ตรวจ"
    assert person(out)["slip"]["summary"]["written_days"] == 3
