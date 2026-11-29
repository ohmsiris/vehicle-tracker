"""เงินเดือนรายคน (app/payroll_money.py, owner 29 Nov 2026: "i want this page to have full details ... so i know the สะสมคงยกมา ยกไป
too"): every formula and rule, pure -- literal cells in, money out. The October rows are hand-copied from HQ's own 10/2569 sheets
(codes and numbers only, no names): IceBox's formulas must give HQ's รวมรับ / รวมหัก / รับสุทธิ from HQ's own inputs."""
from datetime import date, timedelta

import pytest

from app import payroll as pw
from app import payroll_money as pm
from app.accounting import period_bounds
from tests.test_payroll import END, MONTH, START, TODAY, drove, emp, one, prev, rate, route_src, rule, src
from tests.test_payroll_owner_settings import rider_src, tail

OCT_START, OCT_END = period_bounds("2026-10")                  # 26/09/2026 - 25/10/2026, 30 days
C = pw.cell


def every(first, last, kind="plant", worth=1.0):
    return [(first + timedelta(days=i), worth, kind) for i in range((last - first).days + 1)]


def person(code="X", group="DAY", cells=None, dated=None, spans=None, rate2=None, status="working", first=OCT_START, last=OCT_END,
           loan_items=(), refund_by=None, position="", rate_=None, prev_card=0, hold=False):
    base = {k: pw.NA for k in pw.KEYS}
    base.update(cells or {})
    return {"id": code, "code": code, "name": "ทดสอบ", "group": group, "position": position, "branch": "สระบุรี", "hold": hold,
            "status": {"key": status}, "cells": base, "rate": rate_, "rate2": rate2, "refund_by": refund_by,
            "_dated": dated, "_spans": spans or [], "_loan_items": list(loan_items), "_prev_card": prev_card, "_first": first, "_last": last}


def money(p, rule_=None, start=OCT_START, end=OCT_END, bf=None, owe=None, paid_by="bank", bonus_off=None):
    return pm.person_money(p, rule_ or {}, {"start": start, "end": end, "bf": bf or {"value": 0.0, "state": "ok", "from": None, "month": None, "why": ""},
                                            "owe": owe if owe is not None else {"bf": 0.0, "cf": 0.0, "state": "ok", "why": ""},
                                            "paid_by": paid_by, "bonus_off": bonus_off})


def triple(m):
    return m["income"]["value"], m["deductions"]["value"], m["net"]["value"]


def spans(v, first=OCT_START, last=OCT_END):
    return [(v, first, last)]


def driver(code, group, days, rate_, sales, pct, bags=None, bag_rate=None, fuel=None, full=True, bonus=True, deds=None):
    """A route driver of 10/2026 with HQ's own inputs: `days` route days (every date when full)."""
    dated = every(OCT_START, OCT_END, "route") if full else every(OCT_START, OCT_START + timedelta(days=days - 1), "route")
    cells = {"days": C("ok", days), "rate": C("ok", rate_), "sales": C("ok", sales)}
    if bags is not None:
        cells["bags"] = C("ok", bags)
    if fuel is not None:
        cells["fuel"] = C("ok", fuel)
    for k, v in (deds or {}).items():
        cells[k] = C("ok", v)
    r = {"commission_pct": pct, "bag_rate": bag_rate, "bonus": bonus}
    return person(code, group, cells, dated, spans(rate_), rate_=rate_), r


# --------------------------------------------------------------------------------------------- HQ's October, reproduced
OCTOBER = [
    # code, group, days, rate, sales, %, ซอง, บาท/ซอง, fuel, every day, deductions -> HQ's (รวมรับ, รวมหัก, รับสุทธิ)
    ("SB-PD001", "DRV-D", 29, 368, 17040, 2, 1000, 3, 14560, False, {"advance": 3000, "common": 910, "sso": 429}, (13701, 4339, 9362)),
    ("SB-PD002", "DRV-C", 30, 203, 73767, 3.5, 435, 3, 0, True, {"advance": 3000, "common": 399}, (10977, 3399, 7578)),
    ("SB-PD003", "DRV-A", 30, 120, 112960, 5, None, None, 0, True, {"advance": 3000, "sso": 429}, (10248, 3429, 6819)),
    ("SB-PD006", "DRV-B", 25, 120, 126650, 5, 25, 10, 0, False, {"advance": 3000}, (9583, 3000, 6583)),       # 6,332.5 -> 6,333 (half up)
    ("SB-PD015", "DRV-E", 30, 350, 85195, 2, None, None, None, True, {"advance": 3000}, (13204, 3000, 10204)),   # 1,703.9 -> 1,704
    ("SB-PD020", "DRV-E", 30, 350, 135473, 2, None, None, None, True, {"advance": 3000, "common": 392, "sso": 464}, (14209, 3856, 10353)),
    ("SB-PD041", "DRV-E", 8, 350, 26995, 2, None, None, None, False, {}, (3340, 0, 3340)),
]


@pytest.mark.parametrize("row", OCTOBER, ids=[r[0] for r in OCTOBER])
def test_hqs_october_drivers_come_out_as_hq_paid_them(row):
    code, group, days, rate_, sales, pct, bags, bag_rate, fuel, full, deds, hq = row
    p, r = driver(code, group, days, rate_, sales, pct, bags, bag_rate, fuel, full, deds=deds)
    m = money(p, r)
    assert triple(m) == hq and m["state"] == "ok" and m["missing"] == [] and m["form"] == "drv"


def test_ทวาย_sacks_are_net_of_his_fuel_rounded_down():
    p, r = driver("SB-PD001", "DRV-D", 29, 368, 17040, 2, 1000, 3, 14560, False)
    b = money(p, r)["items"]["bag"]
    assert (b["value"], b["how"]) == (2688.0, "(1,000 − น้ำมัน 14,560 ÷ 140 = 896 ซอง) × 3")
    # November (design): floor(1001 - 34000 / 140 = 758.14) = 758 x 3 = 2,274; never below 0
    p, r = driver("SB-PD001", "DRV-D", 29, 368, 15215, 2, 1001, 3, 34000, False)
    assert money(p, r)["items"]["bag"]["value"] == 2274.0
    p, r = driver("SB-PD001", "DRV-D", 29, 368, 15215, 2, 100, 3, 34000, False)
    assert money(p, r)["items"]["bag"]["value"] == 0.0
    # ทวาย's commission is on his sales, never net of the fuel (that comes off his ซอง)
    assert money(p, r)["items"]["commission"]["value"] == 304.0


def test_groups_a_b_c_are_paid_on_sales_after_fuel_and_never_below_0():
    p, r = driver("SB-PD003", "DRV-A", 30, 120, 147416, 5, fuel=25180)
    c = money(p, r)["items"]["commission"]
    assert (c["value"], c["how"]) == (6112.0, "(147,416 − น้ำมัน 25,180) × 5%")
    p, r = driver("SB-PD003", "DRV-A", 30, 120, 20000, 5, fuel=25180)
    assert money(p, r)["items"]["commission"]["value"] == 0.0


def test_bonus_needs_every_date_and_can_be_withheld():
    """SB-PD028 and SB-PD049 worked all 30 days in 10/2026 and got no เบี้ยขยัน: HQ withheld it (งดเบี้ยขยัน)."""
    p, r = driver("SB-PD028", "DRV-E", 30, 350, 95743, 2, deds={"advance": 3000, "penalty": 1420, "sso": 464})
    assert money(p, r)["items"]["bonus"]["value"] == 1000.0
    m = money(p, r, bonus_off="ขาดส่งเงิน")
    assert triple(m) == (12415, 4884, 7531) and m["items"]["bonus"]["how"] == "งดเบี้ยขยัน: ขาดส่งเงิน"
    # a half day, a ควบกะ (counts once), a day off
    d = every(OCT_START, OCT_END)
    half = [(x, 0.5 if x == date(2026, 10, 3) else w, k) for x, w, k in d]
    assert pm.full_days(half, 29.5, OCT_START, OCT_END, OCT_START, OCT_END) == (False, "ไม่ครบ: 03/10")
    double = [(x, 2.0 if x == date(2026, 10, 3) else w, k) for x, w, k in d if x != date(2026, 10, 4)]
    assert pm.full_days(double, 31, OCT_START, OCT_END, OCT_START, OCT_END) == (False, "ไม่ครบ: 04/10")
    assert pm.full_days(d, 30, OCT_START, OCT_END, OCT_START + timedelta(days=1), OCT_END)[0] is False      # started inside the period
    assert pm.full_days(None, 30, OCT_START, OCT_END, OCT_START, OCT_END)[0] is True                       # a count only (work record)
    # only drivers whose rule gives it; days not known: not final
    p, r = driver("SB-FR001", "DAY", 30, 390, 0, None)
    assert money(p, {**r, "bonus": True})["items"]["bonus"]["state"] == "na"
    p, r = driver("SB-PD015", "DRV-E", 30, 350, 85195, 2)
    p["cells"]["days"] = C("miss", 25, note="ยังไม่ได้ลง 22/10-25/10")
    assert money(p, r)["items"]["bonus"]["state"] == "miss" and money(p, r)["net"]["value"] is None


def test_wage_two_rates_by_date():
    """SB-PD011 (11/2026): his own route days to 17/11 at 350, his attendance days from 18/11 at 400 -- a ควบกะ date worth 2."""
    dated = every(START, date(2026, 11, 17), "route") + [(date(2026, 11, 18), 2.0, "plant")] + every(date(2026, 11, 19), END)
    days = sum(w for _d, w, _k in dated)
    p = person("SB-PD011", "DRV-E", {"days": C("ok", days), "rate": C("ok", 400)}, dated,
               [(350.0, START, date(2026, 11, 17)), (400.0, date(2026, 11, 18), END)], first=START, last=END)
    w = money(p, {"commission_pct": 2}, START, END)["items"]["wage"]
    assert w["value"] == 23 * 350 + 9 * 400 and w["how"] == "23 วัน × 350 (ถึง 17/11/2026) + 9 วัน × 400 (ตั้งแต่ 18/11/2026)"
    assert [(x["rate"], x["days"], x["from"], x["to"]) for x in w["parts"]] == [(350.0, 23.0, "2026-10-26", "2026-11-17"), (400.0, 9.0, "2026-11-18", "2026-11-25")]
    # a date with no rate at all: not final, never a made-up 0
    p["_spans"] = [(None, START, date(2026, 11, 17)), (400.0, date(2026, 11, 18), END)]
    w = money(p, {}, START, END)["items"]["wage"]
    assert w["state"] == "miss" and w["value"] is None and "26/10/2026" in w["why"]


def test_wage_with_a_second_rate():
    """SB-FR034 (10/2026): 21 x 390 + 5 x 344 = 9,910 -- HQ's own figure."""
    dated = pw.split_dated(every(OCT_START, OCT_START + timedelta(days=25)), {OCT_START + timedelta(days=i): 1.0 for i in range(5)})
    p = person("SB-FR034", "DAY", {"days": {**C("ok", 26), "split": {"plant": 21, "truck": 5}}, "rate": C("ok", 390), "advance": C("ok", 3000)},
               dated, spans(390.0), rate2=344)
    m = money(p)
    assert m["items"]["wage"]["value"] == 9910 and m["items"]["wage"]["how"] == "21 วัน × 390 + 5 วัน × 344 (ออกรถ)" and triple(m) == (9910, 3000, 6910)
    assert m["inputs"]["truck"] == 5 and m["form"] == "fac"
    # no split yet (no วันออกรถ typed): not final -- nothing is guessed, and the net has no grey figure
    p["cells"]["days"] = C("carry", 26, note="ต้องแยกวันออกรถ (344)")
    m = money(p)
    assert m["items"]["wage"]["state"] == "miss" and m["items"]["wage"]["value"] is None and "ยังไม่ได้แยกวันออกรถ (344)" in m["items"]["wage"]["why"]
    assert m["net"] == {"value": None, "state": "miss", "partial": None, "why": ""} and m["missing"][0].startswith("ค่าแรง (ยังไม่ได้แยกวันออกรถ")
    # a ควบกะ date the owner marked: one truck day, the rest of it plant
    assert pw.split_dated([(OCT_START, 2.0, "plant")], {OCT_START: 1.0}) == [(OCT_START, 1.0, "truck"), (OCT_START, 1.0, "plant")]


def test_wage_without_dates_is_days_times_the_one_rate():
    p = person("SB-KK013", "KK-PROD", {"days": C("ok", 26), "rate": C("ok", 380), "ot": C("ok", 12)}, None, spans(380.0))
    m = money(p, {"ot_rate": None})
    assert m["items"]["wage"]["value"] == 26 * 380 and m["items"]["ot"]["value"] == 480 and m["items"]["ot"]["how"] == "12 ชม. × 40"
    p["_spans"] = [(350.0, OCT_START, date(2026, 10, 10)), (380.0, date(2026, 10, 11), OCT_END)]
    assert "แยกค่าแรงไม่ได้" in money(p)["items"]["wage"]["why"]
    # dates that do not add up to the cell's days are not trusted: the count is used
    p = person("X", "DAY", {"days": C("ok", 20), "rate": C("ok", 400)}, every(OCT_START, OCT_START + timedelta(days=4)), spans(400.0))
    assert money(p)["items"]["wage"]["value"] == 8000


def test_a_missing_input_is_never_a_final_figure_and_amber_keeps_its_number():
    p, r = driver("SB-PD003", "DRV-A", 30, 120, 112960, 5, fuel=0)
    p["cells"]["fuel"] = C("miss", note="ยังไม่มีใบแจ้งหนี้บัตรน้ำมัน")
    m = money(p, r)
    c = m["items"]["commission"]
    assert (c["value"], c["partial"], c["state"]) == (None, None, "miss") and "ค่าน้ำมัน: ยังไม่มีใบแจ้งหนี้บัตรน้ำมัน" in c["why"]
    assert m["income"]["value"] is None and m["net"]["value"] is None and m["state"] == "miss"
    # route days not all typed: the figure so far is grey (partial), not final
    p, r = driver("SB-PD015", "DRV-E", 30, 350, 85195, 2)
    p["cells"]["sales"] = C("miss", 80000, note="ยังขาด 2 วัน")
    c = money(p, r)["items"]["commission"]
    assert (c["value"], c["partial"]) == (None, 1600.0)
    # a stand-in (carry): the number stays, amber, with the cell's note
    p, r = driver("SB-PD015", "DRV-E", 30, 350, 85195, 2, deds={"advance": 3000})
    p["cells"]["advance"] = C("carry", 3000, note="ตามใบ HQ 10/2026 · รอรายชื่อเบิก")
    m = money(p, r)
    assert m["items"]["advance"]["state"] == "carry" and m["items"]["advance"]["value"] == 3000 and m["net"]["state"] == "carry"
    assert m["net"]["value"] == 10204 and "รอรายชื่อเบิก" in m["items"]["advance"]["why"]
    # na = 0, ok
    assert m["items"]["ot"] == {"value": 0.0, "state": "na", "why": "", "how": "", "partial": None, "src": ""}


def test_a_net_below_zero_is_not_final():
    """HQ trimmed SB-PD011 to 0 in 10/2026; nothing here trims a deduction silently."""
    p = person("SB-PD011", "DRV-E", {"days": C("ok", 15), "rate": C("ok", 350), "advance": C("ok", 3000), "loan": C("ok", 3000), "common": C("ok", 26)},
               every(OCT_START, OCT_START + timedelta(days=14), "route"), spans(350.0),
               loan_items=[{"state": "ok", "amount": 3000.0, "loan": {"id": "L", "kind": "loan"}, "recorded": 3000.0}])
    m = money(p)
    assert m["net"] == {"value": None, "state": "miss", "partial": -776.0, "why": pm.NEGATIVE} and m["missing"][-1] == f"รับสุทธิ ({pm.NEGATIVE})"


def test_commission_needs_a_percent_where_sales_are_asked():
    p = person("SB-FR011", "FAC-COM", {"days": C("ok", 23), "rate": C("ok", 350)}, every(OCT_START, OCT_START + timedelta(days=22)), spans(350.0))
    assert money(p)["items"]["commission"]["state"] == "na"                                 # แพ็ค with no %: none
    assert money(p, {"commission_pct": 1})["items"]["commission"]["state"] == "miss"         # a % but no sales anywhere
    p["cells"]["sales"] = C("miss", note="ยังไม่มีแหล่งข้อมูล")
    p["group"] = "KK-DRV"
    assert "กติกายังไม่มี %" in money(p)["items"]["commission"]["why"]                       # HQ paid him a %, the rule has none


def test_the_loan_is_this_months_instalment_and_the_card_part_is_kept():
    """SB-FR020 (10/2026): ทำบัตร 1,500 -- HQ's ทำบัตร column IS the loan (never both); owed 6,000 -> 4,500."""
    loan = {"id": "L1", "employee_id": "SB-FR020", "kind": "loan", "amount": 6000, "loan_date": "2026-08-01", "status": "active",
            "repay_mode": "monthly_fixed", "repay_amount": 1500, "first_month": "2026-10-01"}
    dues = pw.loan_dues([loan], [], "2026-10")
    p = person("SB-FR020", "DAY", {"days": C("ok", 28), "rate": C("ok", 300), "advance": C("ok", 3000), "loan": pw.loan_cell(dues["SB-FR020"], 1500)},
               every(OCT_START, OCT_START + timedelta(days=27)), spans(300.0), loan_items=dues["SB-FR020"], prev_card=1500)
    owe = pm.loan_ledger([loan], [], dues, "2026-10", OCT_END)["SB-FR020"]
    m = money(p, owe=owe)
    assert triple(m) == (8400, 4500, 3900) and m["items"]["loan"]["card"] == 1500.0
    assert (m["owe_bf"]["value"], m["owe_cf"]["value"]) == (6000.0, 4500.0)
    # a loan that asks nothing this month but is behind: the money takes nothing (the cell shows what is behind)
    late = {"state": "carry", "amount": 0.0, "overdue": 2000.0, "balance": 4000.0, "loan": {"id": "L2"}, "recorded": 0.0}
    p["_loan_items"], p["cells"]["loan"] = [late], pw.loan_cell([late])
    assert money(p)["items"]["loan"]["value"] == 0.0 and money(p)["items"]["loan"]["state"] == "carry"
    # ผ่อนไม่ตายตัว with a balance: the amount must be typed -- not final
    loose = {"state": "miss", "amount": None, "overdue": 0, "balance": 4000.0, "loan": {"id": "L3"}, "recorded": 0.0}
    p["_loan_items"], p["cells"]["loan"] = [loose], pw.loan_cell([loose])
    assert money(p)["items"]["loan"]["state"] == "miss"


def test_with_two_loans_only_the_one_named_for_a_card_is_card():
    """Review, 29 Nov 2026: HQ's ทำบัตร column last month cannot say which of two loans it was -- an ordinary loan must not be printed
    under ทำบัตร with the card one."""
    def due(lid, amount, reason=""):
        return {"state": "ok", "amount": amount, "overdue": 0, "balance": 5000.0, "recorded": 0.0, "loan": {"id": lid, "kind": "loan", "reason": reason}}
    both = [due("L1", 1000, "กู้ซื้อของ"), due("L2", 500, "ทำบัตรต่างด้าว")]
    p = person("SB-FR020", "DAY", {"days": C("ok", 28), "rate": C("ok", 300), "loan": pw.loan_cell(both, 500)},
               every(OCT_START, OCT_START + timedelta(days=27)), spans(300.0), loan_items=both, prev_card=500)
    it = money(p)["items"]["loan"]
    assert (it["value"], it["card"]) == (1500, 500.0) and pw.loan_kinds(both, 500) == ["", pm.CARD]
    unnamed = [due("L1", 1000), due("L2", 500)]
    assert pw.loan_kinds(unnamed, 500) == ["", ""]                           # cannot tell: all under เงินยืม, the total is right
    assert pw.loan_kinds([due("L1", 1500)], 1500) == [pm.CARD]                # his one loan: as before


def test_the_loans_ledger_before_and_after_the_month():
    def loan(**kw):
        return {"id": "L", "employee_id": "P", "kind": "loan", "amount": 9000, "loan_date": "2026-09-01", "status": "active", "repay_mode": "monthly_fixed",
                "repay_amount": 2000, "first_month": "2026-10-01", **kw}

    def entry(amount, pay_month=None, day="2026-10-26", kind="repay"):
        return {"id": f"e{amount}{pay_month}", "loan_id": "L", "kind": kind, "amount": amount, "entry_date": day, "pay_month": pay_month, "created_at": day}
    month, end = "2026-11", END
    # 10/2026 recorded; 11/2026 on the schedule, not recorded yet (an open month before the 26th job): cf takes it off already
    ents = [entry(2000, "2026-10-01")]
    led = pm.loan_ledger([loan()], ents, pw.loan_dues([loan()], ents, month), month, end)["P"]
    assert (led["bf"], led["cf"], led["state"]) == (7000.0, 5000.0, "ok")
    # ... and once the 26th job recorded it: the same figures
    ents2 = ents + [entry(2000, "2026-11-01", day="2026-11-26")]
    assert pm.loan_ledger([loan()], ents2, pw.loan_dues([loan()], ents2, month), month, end)["P"] == led
    # a cash repayment inside the period lowers ค้างยกมา (the schedule lays it on this month's instalment: 1,000 left to take)
    ents3 = ents + [entry(1000, None, day="2026-11-05")]
    led3 = pm.loan_ledger([loan()], ents3, pw.loan_dues([loan()], ents3, month), month, end)["P"]
    assert (led3["bf"], led3["cf"]) == (6000.0, 5000.0)
    # a loan behind schedule: once this month's instalment is recorded the schedule lays it on the oldest month, yet the month's
    # deduction (and so the figures the owner confirmed before ปิดงวด recorded it) stays the same
    behind = [entry(2000, "2026-10-01", day="2026-10-26")]
    short = loan(first_month="2026-09-01")                         # 09/2026 never taken: 2,000 behind
    before = pm.loan_ledger([short], behind, pw.loan_dues([short], behind, month), month, end)["P"]
    rec = behind + [entry(2000, "2026-11-01", day="2026-11-26")]
    after = pm.loan_ledger([short], rec, pw.loan_dues([short], rec, month), month, end)["P"]
    assert (before["bf"], before["cf"]) == (after["bf"], after["cf"]) == (7000.0, 5000.0)
    assert [pm.taken(i) for i in pw.loan_dues([short], behind, month)["P"]] == [2000] and [pm.taken(i) for i in pw.loan_dues([short], rec, month)["P"]] == [2000]
    # a later month's repayment is not this month's: it is not taken off before its month
    late = [entry(2000, "2026-10-01"), entry(2000, "2026-12-01", day="2026-12-26")]
    assert pm.loan_ledger([loan()], late, {}, month, end)["P"]["cf"] == 7000.0
    # a loan taken inside the period is in ค้างยกมา (HQ's SB-PD011, 10/2026: 3,000 lent, 3,000 taken back)
    inside = loan(amount=3000, loan_date="2026-11-10", repay_mode="lump_sum", first_month="2026-11-01")
    led = pm.loan_ledger([inside], [], pw.loan_dues([inside], [], month), month, end)["P"]
    assert (led["bf"], led["cf"]) == (3000.0, 0.0)
    # a loan after the period, a cancelled one: nothing; loans not readable: None
    assert pm.loan_ledger([loan(loan_date="2026-12-01"), loan(id="X", status="cancelled")], [], {}, month, end) == {}
    assert pm.loan_ledger(None, [], {}, month, end) is None


def test_savings_carried_from_the_closed_month_first_else_hqs_sheet():
    me = {"start_date": "2025-01-01", "end_date": None, "status": "active"}
    hq = [{"month": "2026-10", "savings_balance": 21300}, {"month": "2026-09", "savings_balance": 20800}]
    assert pm.savings_bf("2026-11", [], hq, me) == {"value": 21300, "state": "ok", "from": "hq", "month": "2026-10", "why": "ตามใบ HQ 10/2026"}
    closed = [{"month": "2026-11", "save_cf": 21800, "refund": 0}]
    assert pm.savings_bf("2026-12", closed, hq, me) == {"value": 21800, "state": "ok", "from": "closed", "month": "2026-11", "why": "ตามงวด 11/2026 ที่ส่งออกแล้ว"}
    # a month in between neither closed nor HQ's: the balance is a stand-in
    bf = pm.savings_bf("2027-01", closed, hq, me)
    assert bf["state"] == "carry" and bf["value"] == 21800
    assert bf["why"] == "งวด 12/2026 ยังไม่มียอดสะสมของคนนี้ (ยังไม่ได้ส่งออก หรือสาขาพักไว้) — ยอดยกมาตามงวด 11/2026 ที่ส่งออกแล้ว"
    # ... unless he did not work then (a leaver's balance does not move)
    gone = {"start_date": "2025-01-01", "end_date": "2026-11-20", "status": "resigned"}
    assert pm.savings_bf("2027-01", closed, hq, gone)["state"] == "ok"
    # a later HQ sheet printed no balance; neither source (a new hire); HQ's sheets not read
    assert pm.savings_bf("2026-12", [], hq + [{"month": "2026-11", "savings_balance": None}], me)["state"] == "carry"
    assert pm.savings_bf("2026-11", [], [], me) == {"value": 0.0, "state": "ok", "from": None, "month": None, "why": "ยังไม่มียอดสะสม (ไม่มีชื่อในใบ HQ)"}
    assert pm.savings_bf("2026-11", [], hq, me, failed=True)["state"] == "miss"
    # on HQ's sheet, which printed no savings for him (SB-PD050 / PD051, 10/2026): 0, and the words say so (review, 29 Nov 2026)
    assert pm.savings_bf("2026-11", [], [{"month": "2026-10", "savings_balance": None}], me)["why"] == "ใบ HQ ไม่ได้พิมพ์ยอดสะสมของคนนี้ (ถือว่า 0)"


def test_a_month_closed_with_a_figure_not_final_never_reads_back_as_a_final_0():
    """Review, 29 Nov 2026: a month may be closed with red people; their สะสมยกไป is stored empty. Next month must not read it as 0 ok
    (6 leavers waiting for the คืนสะสม tick, 23,000 baht, would have dropped off the page): ยกมา of that month + its สะสม - its คืน
    where known, amber; nothing known: miss."""
    me = {"start_date": "2025-01-01", "end_date": None, "status": "active"}
    hq = [{"month": "2026-10", "savings_balance": 12000}]
    waiting = [{"month": "2026-11", "save_cf": None, "save_bf": 4000, "savings": 0, "refund": None}]
    bf = pm.savings_bf("2026-12", waiting, hq, me)
    assert (bf["value"], bf["state"], bf["from"]) == (4000, "carry", "closed") and "ส่งออกตอนยอดสะสมยกไปยังไม่ครบ" in bf["why"]
    saver = [{"month": "2026-11", "save_cf": None, "save_bf": 12000, "savings": 500, "refund": 0}]
    assert pm.savings_bf("2026-12", saver, hq, me)["value"] == 12500
    blank = [{"month": "2026-11", "save_cf": None, "save_bf": None, "savings": None, "refund": None}]
    assert pm.savings_bf("2026-12", blank, hq, me)["state"] == "miss" and pm.savings_bf("2026-12", blank, hq, me)["value"] is None


def test_a_leaver_left_waiting_when_the_month_closed_is_still_listed_with_his_savings():
    s = route_src(drove("D1", START, END))
    s["employees"].append(emp("G1", status="resigned", end_date="2026-09-20"))
    s["pay_tail"] = [tail("G1", 4000, month="2026-09")]
    s["closings"] = [{"month": "2026-10", "status": "closed"}]
    s["closing_lines"] = [{"month": "2026-10", "employee_id": "G1", "code": "G1", "held": False, "savings": 0.0, "refund": None, "save_bf": 4000,
                           "save_cf": None}]
    g = one(pw.build(s, MONTH, TODAY), "G1")
    assert g["status"]["key"] == "left_before" and g["cells"]["refund"]["value"] == 4000 and g["cells"]["refund"]["state"] == "miss"
    assert "ส่งออกตอนยอดสะสมยกไปยังไม่ครบ" in g["cells"]["refund"]["note"] and "HQ หมายเหตุ" not in g["cells"]["refund"]["note"]
    assert (g["money"]["save_bf"]["value"], g["money"]["save_bf"]["state"]) == (4000, "carry")


def test_a_held_persons_closed_line_is_never_his_balance():
    """Review, 29 Nov 2026: แก่งคอย is set aside -- its people's figures were never confirmed, so HQ's printed balance stays theirs."""
    s = route_src(drove("D1", START, END))
    s["employees"].append(emp("K1", branch="แก่งคอย"))
    s["rules"].append(rule("K1"))
    s["rates"].append(rate("K1"))
    s["pay_tail"] = [tail("K1", 5000, month="2026-10")]
    s["closings"] = [{"month": "2026-10", "status": "closed"}]
    s["closing_lines"] = [{"month": "2026-10", "employee_id": "K1", "code": "K1", "held": True, "savings": None, "refund": 0, "save_bf": None,
                           "save_cf": None}]
    bf = one(pw.build(s, MONTH, TODAY), "K1")["money"]["save_bf"]
    assert (bf["value"], bf["from"]) == (5000, "hq")


def test_a_leaver_whose_loans_could_not_be_read_has_no_final_owe():
    p = person("SB-FR095", "", {"refund": C("miss", 2500)}, status="left_before")
    m = pm.person_money(p, {}, {"start": OCT_START, "end": OCT_END, "bf": {"value": 2500.0, "state": "ok"}, "owe": None, "paid_by": None})
    assert m["owe_bf"]["state"] == "miss" and m["owe_bf"]["value"] is None and m["owe_cf"]["value"] is None


def test_save_carried_forward_and_the_refund_month():
    """สะสมยกไป = ยกมา + หักเดือนนี้ - คืน; FR006 10/2026: 58,500 + 500 = 59,000. A month that pays the savings back takes none: ยกไป 0."""
    p = person("SB-FR006", "DAY", {"days": C("ok", 28), "rate": C("ok", 550), "savings": C("ok", 500), "sso": C("ok", 390)},
               every(OCT_START, OCT_START + timedelta(days=27)), spans(550.0))
    m = money(p, bf={"value": 58500.0, "state": "ok", "from": "hq", "month": "2026-09", "why": "ตามใบ HQ 09/2026"})
    assert triple(m) == (15400, 890, 14510) and (m["save_bf"]["value"], m["save_cf"]["value"]) == (58500.0, 59000.0)
    # leaving this month, the owner ticked คืนในงวดนี้: the whole balance in รวมรับ, no สะสม taken, ยกไป 0
    p["cells"]["refund"] = C("ok", 58500)
    p["refund_by"] = {"kind": "pay", "month": "2026-10", "on": "2026-10-29", "late": False}
    m = money(p, bf={"value": 58500.0, "state": "ok", "from": "hq", "month": "2026-09", "why": ""})
    assert m["items"]["refund"]["value"] == 58500 and m["items"]["savings"]["value"] == 0 and m["save_cf"]["value"] == 0
    assert m["income"]["value"] == 15400 + 58500
    # not ticked yet: not final, the balance grey
    p["refund_by"] = None
    m = money(p, bf={"value": 58500.0, "state": "ok", "from": "hq", "month": "2026-09", "why": ""})
    assert (m["items"]["refund"]["state"], m["items"]["refund"]["partial"]) == ("miss", 58500.0) and m["net"]["partial"] == 15400 + 58500 - 890
    # paid back outside payroll: 0, settled -- no สะสม taken that month, ยกไป 0 (review, 29 Nov 2026: it was ยกมา + สะสม)
    p["refund_by"] = {"kind": "paid", "month": "2026-10", "on": None, "late": False}
    m = money(p, bf={"value": 58500.0, "state": "ok", "from": "hq", "month": "2026-09", "why": ""})
    assert m["items"]["refund"] == {"value": 0.0, "state": "ok", "why": "", "how": "คืนแล้ว (ไม่ได้จ่ายในเงินเดือน)", "partial": None, "src": "เจ้าของ",
                                    "outside": True}
    assert m["items"]["savings"]["value"] == 0 and (m["save_cf"]["value"], m["save_cf"]["state"]) == (0.0, "ok")


def test_someone_who_left_before_has_only_his_refund():
    p = person("SB-FR095", "", {"refund": C("miss", 2500)}, status="left_before")
    m = money(p, bf={"value": 2500.0, "state": "ok", "from": "hq", "month": "2026-09", "why": ""}, paid_by=None)
    assert [k for k, v in m["items"].items() if v["state"] != "na"] == ["refund"] and m["state"] == "miss" and m["paid_by"] is None
    p["refund_by"] = {"kind": "pay", "month": "2026-10", "on": None, "late": False}
    p["cells"]["refund"] = C("ok", 2500)
    m = money(p, bf={"value": 2500.0, "state": "ok", "from": "hq", "month": "2026-09", "why": ""})
    assert triple(m) == (2500, 0, 2500) and m["save_cf"]["value"] == 0 and m["form"] == "fac"


def test_the_form_follows_hqs_sheets():
    """HQ 10/2026: all 37 on the drivers' sheet are SB-PD in a driver group; all 70 on the workers' sheet are SB-FR (เด็กรถ among them);
    แก่งคอย's one sheet has everyone there (owner, 29 Nov 2026: "one sheet only required")."""
    for g in ("DRV-A", "DRV-B", "DRV-C", "DRV-D", "DRV-E", "DRV-F", "KK-DRV"):
        assert pm.form_of(g, "SB-PD001") == "drv"
    for g in ("DAY", "FAC-COM", "KK-PROD"):
        assert pm.form_of(g, "SB-FR020") == "fac"
    assert pm.form_of("DAY", "SB-PD099") == "fac"                       # a rule says how he is paid: a DAY person is on the workers' form
    assert pm.form_of("", "SB-PD046") == "drv" and pm.form_of("", "SB-FR081") == "fac"         # leavers with no rule: by the code
    assert pm.form_of("", "SB-KK001", "พนักงานขับรถสาย") == "kk"                # no branch: an SB-KK code is แก่งคอย's
    for g, code, pos in (("KK-DRV", "SB-KK001", "พนักงานขับรถสาย"), ("KK-PROD", "SB-KK013", "ผลิต"), ("", "SB-KK060", "เสมียน"), ("DAY", "X1", "")):
        assert pm.form_of(g, code, pos, "แก่งคอย") == "kk"                          # every one of แก่งคอย, whatever he does
    assert pm.form_of("DRV-A", "SB-PD001", "", "สระบุรี") == "drv" and pm.form_of("DAY", "SB-FR020", "", "สระบุรี") == "fac"


def test_hq_paying_someone_after_his_last_day_shows_hqs_row_and_says_so():
    """SB-FR101 (review, 29 Nov 2026): IceBox has his last day 02/06/2026, HQ's 10/2026 sheet paid him 27 x 390. HQ's month shows what
    HQ paid; the next month still lists him as a leaver (the record decides), with a word to check the last day."""
    s = src(employees=[emp("A"), emp("F1", status="resigned", end_date="2026-06-02")], rules=[rule("A")], rates=[rate("A")],
            pay_prev=[prev("A", month="2026-10"), {**prev("F1", {"savings": 0}, {"wage": 10530}, month="2026-10"), "savings_balance": 3000}],
            pay_tail=[tail("F1", 3000, month="2026-10")])
    f = one(pw.build(s, "2026-10", date(2026, 10, 30)), "F1")
    assert f["money"]["source"] == "hq" and f["money"]["items"]["wage"]["value"] == 10530 and f["money"]["income"]["value"] == 10530
    assert "หลังวันสุดท้ายในระบบ (02/06/2026)" in f["status"]["detail"]
    g = one(pw.build(s, MONTH, TODAY), "F1")
    assert g["status"]["key"] == "left_before" and g["money"]["source"] == "icebox" and "ตรวจวันลาออก" in g["status"]["detail"]


def test_an_hq_month_is_hqs_own_row():
    own = {"month": "2026-10", "parts": {"wage": 10500, "commission": 1995, "bonus": 1000}, "deductions": {"advance": 3000, "other": 2000, "loan": 0, "card": 0},
           "refund": 0, "savings_balance": 20000, "loan_before": 3500, "loan_after": 1500}
    m = pm.hq_money(person("SB-PD033", "DRV-E", {"days": C("ok", 30)}), own, {"month": "2026-09", "savings_balance": 20000}, "bank")
    assert triple(m) == (13495, 5000, 8495) and m["source"] == "hq" and m["state"] == "ok"
    assert (m["owe_bf"]["value"], m["owe_cf"]["value"], m["save_bf"]["value"], m["save_cf"]["value"]) == (3500.0, 1500.0, 20000.0, 20000)


# --------------------------------------------------------------------------------------------- through build(): the page's answer
def test_the_answer_carries_each_persons_money_and_the_forms():
    s = route_src(drove("D1", START, END, money=1000), docs=[])
    s["employees"].append(emp("W1"))
    s["rules"].append(rule("W1", paid_by="cash"))
    s["rates"].append(rate("W1", 400))
    s["pay_prev"].append(prev("W1", {"savings": 500}))
    s["pay_tail"] = [tail("W1", 10000), tail("D1", 21300)]
    s["punches"] = []
    out = pw.build(s, MONTH, date(2026, 11, 29))
    d1, w1 = one(out, "D1"), one(out, "W1")
    assert not any(k.startswith("_") for p in out["people"] for k in p)                       # nothing private leaves
    assert d1["money"]["form"] == "drv" and w1["money"]["form"] == "fac"
    # D1: DRV-E 350 + 2%, 31 days driven, 31,000 sold: 10,850 + 620 + 1,000 bonus
    assert d1["money"]["income"]["value"] == 12470 and d1["money"]["items"]["bonus"]["value"] == 1000
    assert d1["money"]["save_bf"] == {"value": 21300.0, "state": "ok", "why": "ตามใบ HQ 10/2026", "from": "hq", "month": "2026-10"}
    assert w1["money"]["paid_by"] == "cash" and w1["money"]["items"]["wage"]["state"] == "miss"             # no scans yet: not final
    f = out["forms"]
    assert f["drv"]["label"] == "พนักงานขับรถ สระบุรี" and f["fac"]["label"] == "ช่าง+ออฟฟิศ+ฝ่ายผลิต สระบุรี" and f["kk"]["label"] == "แก่งคอย"
    assert f["kk"]["totals"]["people"] == 0 and f["kk"]["branch"] == "แก่งคอย"
    assert "bonus" in f["drv"]["columns"] and "bonus" not in f["fac"]["columns"] and "net" in f["fac"]["columns"]
    assert f["drv"]["totals"]["people"] == 1 and f["drv"]["totals"]["sums"]["income"] == 12470
    assert f["fac"]["totals"]["partial"]["net"] == 1 and f["fac"]["totals"]["pay"]["cash"]["people"] == 1
    assert [c["key"] for c in out["money_columns"]][:3] == ["wage", "commission", "bag"] and out["money_columns"][-1]["group"] == "จ่าย"
    ex = out["export"]
    assert set(ex) == {"drv", "fac", "kk"} and len(ex["drv"]["fingerprint"]) == 16 and ex["drv"]["fingerprint"] != ex["fac"]["fingerprint"]
    assert not any(k in out for k in ("closing", "can_close", "close_check", "fingerprint"))          # no ปิดงวด any more
    # ended, 10/2026 is HQ's, nothing failed: only the people are undone -- D1's advance is a stand-in (amber), W1 has no days (red)
    assert ex["drv"]["ok"] is False and [(u["id"], u["state"]) for u in ex["drv"]["undone"]] == [("D1", "carry")] and "เบิกล่วงหน้า" in ex["drv"]["undone"][0]["why"]
    assert ex["fac"]["ok"] is False and [u["id"] for u in ex["fac"]["undone"]] == ["W1"]
    assert ex["fac"]["button"] == "ยังส่งออกไม่ได้ — เคลียร์ 1 รายการก่อน" and ex["fac"]["undone"][0]["state"] == "miss"


def test_the_owners_truck_days_pay_each_date_at_its_rate():
    out = pw.build(rider_src(truck_days={MONTH: ["2026-11-02", "2026-11-03", "2026-11-04"]}), MONTH, TODAY)
    w = one(out, "W1")["money"]["items"]["wage"]
    assert w["value"] == 28 * 390 + 3 * 344 and w["how"] == "28 วัน × 390 + 3 วัน × 344 (ออกรถ)"
    w = one(pw.build(rider_src(), MONTH, TODAY), "W1")["money"]["items"]["wage"]
    assert w["state"] == "miss" and w["value"] is None


def test_a_held_branch_is_out_of_the_totals_and_the_fingerprint(monkeypatch):
    monkeypatch.setattr(pw, "HOLD_BRANCHES", ("แก่งคอย",))            # a branch set aside (แก่งคอย until 29 Nov 2026): the mechanism stays
    s = route_src(drove("D1", START, END))
    s["employees"].append(emp("K1", branch="แก่งคอย"))
    s["rules"].append(rule("K1"))
    s["rates"].append(rate("K1"))
    out = pw.build(s, MONTH, TODAY)
    assert one(out, "K1")["hold"] and one(out, "K1")["money"]["form"] == "kk"
    assert out["forms"]["kk"]["totals"]["people"] == 0 and out["forms"]["kk"]["hold"]["people"] == 1
    assert all(u.get("id") != "K1" for f in pm.FORMS for u in out["export"][f]["undone"]) and out["export"]["kk"]["people"] == 0
    k1 = one(out, "K1")
    form = lambda f: pm.fingerprint([p for p in out["people"] if p["money"]["form"] == f])          # noqa: E731
    k1["money"]["items"]["wage"]["value"] = 1.0                       # whatever a held person's figures say, the form's do not move
    assert form("kk") == out["export"]["kk"]["fingerprint"]
    one(out, "D1")["money"]["net"]["value"] = 1.0
    assert form("drv") != out["export"]["drv"]["fingerprint"]


def test_a_closed_months_savings_carry_over_and_settle_a_leaver():
    closings = [{"month": "2026-10", "status": "closed"}]
    s = route_src(drove("D1", START, END))
    s["pay_tail"] = [tail("D1", 20000, month="2026-09")]
    s["closings"] = closings
    s["closing_lines"] = [{"month": "2026-10", "employee_id": "D1", "code": "D1", "savings": 500, "refund": 0, "save_cf": 20500}]
    out = pw.build(s, MONTH, date(2026, 11, 29))
    assert one(out, "D1")["money"]["save_bf"]["value"] == 20500 and one(out, "D1")["money"]["save_bf"]["from"] == "closed"
    assert not [u for u in out["export"]["drv"]["undone"] if u["kind"] == "prev"]          # 10/2026 exported: no stand-in
    # a line of a month that was reopened is not read
    s["closings"] = [{"month": "2026-10", "status": "reopened"}]
    assert one(pw.build(s, MONTH, date(2026, 11, 29)), "D1")["money"]["save_bf"]["value"] == 20000
    # a leaver paid back in a closed month is owed nothing: not listed again
    s = route_src(drove("D1", START, END))
    s["employees"].append(emp("G1", status="resigned", end_date="2026-10-20"))
    s["pay_tail"] = [tail("G1", 5000, month="2026-09")]
    assert [p["code"] for p in pw.build(s, MONTH, TODAY)["people"]] == ["D1", "G1"]
    s["closings"] = closings
    s["closing_lines"] = [{"month": "2026-10", "employee_id": "G1", "code": "G1", "savings": 0, "refund": 5000, "save_cf": 0}]
    assert [p["code"] for p in pw.build(s, MONTH, TODAY)["people"]] == ["D1"]


def test_the_savings_cap_uses_the_closed_months_balance():
    s = src(employees=[emp("A"), emp("S1")], rules=[rule("A"), rule("S1", savings_amount=500, savings_cap=10000)], rates=[rate("A"), rate("S1")],
            pay_prev=[prev("A", {"savings": 500})], pay_tail=[tail("S1", 3000, month="2026-09")],
            closings=[{"month": "2026-10", "status": "closed"}],
            closing_lines=[{"month": "2026-10", "employee_id": "S1", "code": "S1", "savings": 500, "refund": 0, "save_cf": 9800}])
    c = one(pw.build(s, MONTH, TODAY), "S1")["cells"]["savings"]
    assert (c["state"], c["value"]) == ("ok", 200) and "สะสมแล้ว 9,800 ตามงวด 10/2026 ที่ส่งออกแล้ว" in c["note"]


def test_the_closing_lines_hold_every_figure_and_no_account():
    s = route_src(drove("D1", START, END))
    out = pw.build(s, MONTH, TODAY)
    rows = pm.closing_lines(MONTH, out["people"])
    assert rows[0]["employee_id"] == "D1" and rows[0]["form"] == "drv" and rows[0]["income"] == one(out, "D1")["money"]["income"]["value"]
    assert set(rows[0]) >= set(pm.LINE_KEYS) and not any("bank" in k or "account" in k for k in rows[0])
    sql = (__import__("pathlib").Path(pw.__file__).resolve().parent.parent / "schema_v99.sql").read_text(encoding="utf-8")
    for k in rows[0]:
        assert f" {k} " in sql or f" {k}," in sql or f"{k} numeric" in sql or f"    {k} " in sql, k            # every key is a column


def test_bonus_off_is_read_for_its_month_and_shown_on_its_cell():
    s = route_src(drove("D1", START, END))
    s["rules"][0]["bonus_off"] = {MONTH: "ขาดส่งเงิน", "2026-10": ""}
    out = pw.build(s, MONTH, TODAY)
    d1 = one(out, "D1")
    assert d1["cells"]["nobonus"] == {"state": "ok", "value": None, "text": "งด", "note": "งดเบี้ยขยันงวดนี้ (เจ้าของ): ขาดส่งเงิน"}
    assert d1["money"]["items"]["bonus"]["value"] == 0 and d1["go"]["nobonus"] == [{"to": "rules"}] and d1["rule"]["bonus_off"][MONTH] == "ขาดส่งเงิน"
    assert pw.bonus_off(s["rules"][0], "2026-10") == "" and pw.bonus_off(s["rules"][0], "2026-12") is None and pw.bonus_off(None, MONTH) is None


def test_the_pay_page_never_reads_an_account_number():
    for key, cols in pw.SELECTS.items():
        assert "bank_account" not in cols and "account_no" not in cols, key
    assert "paid_by" in pw.SELECTS["employee_pay_rules"]
    import re
    from pathlib import Path
    app = Path(pw.__file__).resolve().parent
    for f in app.rglob("*.py"):                                         # no select, no key of the app names it ...
        if f.name == "payroll_export.py":                               # ... but the owner's Excel download (its slips show it)
            continue
        assert not re.search(r"[\"',]bank_account", f.read_text(encoding="utf-8")), f.name
    assert re.search(r",bank_account", (app / "payroll_export.py").read_text(encoding="utf-8"))
