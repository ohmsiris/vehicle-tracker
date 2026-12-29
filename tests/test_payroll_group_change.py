"""A changed pay group brings its commission, and a wage that does not go with it is said (owner, 29 Dec 2026, SB-PD004 moved from DRV-A,
120 a day + 5%, to DRV-E, 350 a day + 2%: "almost made a mistake it didnt auto adjust commision for me"; then the 350 was saved as
starting 29/12, after the pay month: "it said เริ่ม now but it didnt change the month"). Notices only: no figure and no export changes.

Literal rows only -- never the live database."""
import copy
from datetime import date

import pytest

from app import payroll as pw
from tests.test_payroll import drove, emp, one, prev, rate, rule, src
from tests.test_payroll_page import NODE, run

MONTH, START, END, AFTER = "2026-12", date(2026, 11, 26), date(2026, 12, 25), date(2026, 12, 29)
node = pytest.mark.skipif(NODE is None, reason="Node is not installed")


def make(rates=None, group="DRV-E", pct=2, today=AFTER, month=MONTH, others=0, other_rate=350, status="active", end_date=None, **r):
    ids = ["D1"] + [f"O{i}" for i in range(others)]
    s = src(employees=[emp(c, f"คน {c}", position="พนักงานขับรถสาย", **({"status": status, "end_date": end_date} if c == "D1" else {})) for c in ids],
            rules=[rule("D1", group, commission_pct=pct, bonus=True, **r)] + [rule(c, "DRV-E", commission_pct=2, bonus=True) for c in ids[1:]],
            rates=(rates if rates is not None else [rate("D1", 120)]) + [rate(c, other_rate) for c in ids[1:]],
            pay_prev=[prev(c, month="2026-11") for c in ids], route=[x for c in ids for x in drove(c, START, END)])
    return pw.build(s, month, today)


def note(out, tmp_path, group=None):
    p = one(out, "D1")
    return run("pwWageNote(DATA.f, DATA.g, DATA.n, DATA.end)", {"f": p["wage_facts"], "g": group or p["group"], "n": out["group_numbers"], "end": out["end"]}, tmp_path)


# ---- the numbers of a group
def test_the_groups_normal_numbers():
    n = make()["group_numbers"]
    assert n["DRV-A"] == {"pct": 5, "bag": None, "rate": 120} and n["DRV-B"] == {"pct": 5, "bag": 10, "rate": 120}
    assert n["DRV-E"] == {"pct": 2, "bag": None, "rate": 350} and n["DRV-F"] == {"pct": None, "bag": None, "rate": None}
    assert set(n) == set(pw.GROUP_ORDER)


def test_a_whole_group_raised_is_the_new_normal():
    assert make(others=4, other_rate=360)["group_numbers"]["DRV-E"]["rate"] == 360
    assert make(others=1, other_rate=360)["group_numbers"]["DRV-E"]["rate"] == 350          # too few to say


@node
def test_choosing_a_group_fills_its_commission_and_the_saved_group_gets_its_own_back(tmp_path):
    data = {"n": make()["group_numbers"], "r": {"pay_group": "DRV-B", "commission_pct": 4.5, "bag_rate": 10}}
    got = run("['DRV-E', 'DRV-A', 'DRV-C', 'DRV-F', 'KK-DRV', 'DRV-B'].map((g) => pwGroupFill(DATA.r, g, DATA.n))", data, tmp_path)
    assert [(x["pct"], x["bag"], x["own"]) for x in got] == [("2", "", False), ("5", "", False), ("3.5", "3", False), ("", "", False), ("", "", False), ("4.5", "10", True)]
    # a server without group_numbers yet: blank boxes are not sent by themselves -- pwRuleChanges sends what is on screen
    sent = run("pwRuleChanges({ pay_group: 'DRV-A', commission_pct: 5 }, { pay_group: 'DRV-E', commission_pct: pwGroupFill({ pay_group: 'DRV-A' }, 'DRV-E', DATA.n).pct, bag_rate: '' })", data, tmp_path)
    assert sent == {"pay_group": "DRV-E", "commission_pct": 2}


# ---- the wage against the group
@node
def test_the_old_wage_in_the_new_group_is_said(tmp_path):
    w = note(make(), tmp_path)
    assert (w["kind"], w["badge"]) == ("fit", "ค่าแรงไม่ตรงกลุ่ม") and w["text"] == "ค่าแรงงวดนี้ 120.00 บาท/วัน แต่กลุ่ม DRV-E ปกติ 350.00"
    assert w["how"] == "ถ้าจะใช้ทั้งงวดนี้: + ปรับค่าจ้าง ตั้งวันเริ่ม 26/11/2026"


@node
def test_a_new_wage_that_starts_after_the_pay_month_is_said(tmp_path):
    late = [rate("D1", 120), rate("D1", 350, "2026-12-29")]
    assert note(make(late), tmp_path)["text"].endswith("ปกติ 350.00 · ค่าแรงใหม่ 350.00 เริ่ม 29/12/2026 หลังจบงวดนี้ (25/12/2026)")
    # a group with no normal wage: the late start alone
    w = note(make([rate("D1", 400), rate("D1", 430, "2026-12-29")], group="DRV-F", pct=None), tmp_path)
    assert w["kind"] == "late" and w["text"] == "ค่าแรงใหม่ 430.00 เริ่ม 29/12/2026 หลังจบงวดนี้ (25/12/2026) · งวดนี้ยังคิด 400.00 บาท/วัน"


@node
def test_the_right_wage_says_nothing(tmp_path):
    assert note(make([rate("D1", 120), rate("D1", 350, "2026-11-26")]), tmp_path) is None
    assert note(make([rate("D1", 350)]), tmp_path) is None
    assert note(make([rate("D1", 350), rate("D1", 360, "2026-12-26")]), tmp_path) is None      # meant for the next pay month
    assert note(make([rate("D1", 350), rate("D1", 360, "2027-01-05")]), tmp_path) is None      # a date chosen ahead
    assert note(make([rate("D1", 350)]), tmp_path, "DRV-A")["kind"] == "fit"                   # ... until another group is chosen


@node
def test_a_raise_inside_the_month_leaves_part_of_it_on_the_old_wage(tmp_path):
    w = note(make([rate("D1", 120), rate("D1", 350, "2026-12-10")]), tmp_path)
    assert w["text"] == "ค่าแรงงวดนี้ 120.00 / 350.00 บาท/วัน แต่กลุ่ม DRV-E ปกติ 350.00"


def test_who_is_not_held_against_the_group():
    assert one(make([rate("D1", 300, kind="probation")]), "D1")["wage_facts"] is None
    assert one(make(route_until="2026-11-17"), "D1")["wage_facts"] is None                     # SB-PD011: at หน้าโรง on 400
    assert one(make([]), "D1")["wage_facts"] is None                                           # no wage at all: its own red cell says so
    assert one(make(today=date(2027, 1, 26)), "D1")["wage_facts"] is None                      # a month long paid: a rule has no dates
    late = [rate("D1", 350), rate("D1", 400, "2026-12-29")]
    assert one(make(late, status="resigned", end_date="2026-12-20"), "D1")["wage_facts"]["later"] is None


def test_the_notice_changes_no_figure_and_blocks_no_export(monkeypatch):
    with_it = make([rate("D1", 120), rate("D1", 350, "2026-12-29")])
    monkeypatch.setattr(pw, "wage_facts", lambda *a: None)
    without = make([rate("D1", 120), rate("D1", 350, "2026-12-29")])
    assert one(with_it, "D1")["wage_facts"]
    strip = lambda o: {**{k: v for k, v in o.items() if k != "people"}, "people": [{k: v for k, v in p.items() if k != "wage_facts"} for p in o["people"]]}
    assert strip(copy.deepcopy(with_it)) == strip(copy.deepcopy(without))


# ---- + ปรับค่าจ้าง: the start date
@node
def test_the_start_date_says_which_pay_month_it_counts_in(tmp_path):
    test = """(() => { globalThis.lnMoney = (v) => Number(v).toFixed(2); globalThis.beMonth = (k) => k;
      return DATA.map(([from, today, was]) => rateStartSay(from, today, was)); })()"""
    got = run(test, [["2026-12-29", "2026-12-29", 120], ["2026-11-26", "2026-12-29", 120], ["2026-12-26", "2026-12-29", 120],
                     ["2026-12-26", "2027-01-10", 120], ["", "2026-12-29", 120], ["2026-12-29", "2026-12-29", None]], tmp_path)
    assert got[0] == {"warn": True, "text": "งวด 2026-12 (ถึง 25/12/2026) ไม่เปลี่ยน ยังคิดค่าแรงเดิม 120.00\nเริ่มนับในงวด 2027-01 (26/12/2026 - 25/01/2027)"
                                            "\nวันก่อน 29/12/2026 ในงวดนี้ยังคิดค่าแรงเดิม 120.00"}
    assert got[1] == {"warn": False, "text": "เริ่มนับในงวด 2026-12 (26/11/2026 - 25/12/2026)"}
    assert got[2]["warn"] is True and "งวด 2026-12 (ถึง 25/12/2026) ไม่เปลี่ยน" in got[2]["text"]
    assert got[3] == {"warn": False, "text": "เริ่มนับในงวด 2027-01 (26/12/2026 - 25/01/2027)"} and got[4] is None and got[5]["warn"] is False
    assert run("['2026-12-25', '2026-12-26', '2027-01-01'].map((d) => ratePeriod(d))", {}, tmp_path) == [
        {"month": "2026-12", "start": "2026-11-26", "end": "2026-12-25"}, {"month": "2027-01", "start": "2026-12-26", "end": "2027-01-25"},
        {"month": "2027-01", "start": "2026-12-26", "end": "2027-01-25"}]
