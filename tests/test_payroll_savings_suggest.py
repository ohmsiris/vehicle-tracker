"""หักสะสม on the rule form (owner, 31 Dec 2026). SB-FR006 saves 500 a month by HQ's last sheet, and the form's box was blank: "ying has
her หักสะสม every month but it doesnt show up on here i had to type 500 manually" -- so a blank box now says what is being taken. And
"so you can suggest when new ppl come in as well auto suggest": a new person's form gets the usual amount and stop in its boxes, his
to change, and nothing is taken until he saves. Checked that day on the December sheets: 12 drivers save 1,000 a month until 20,000,
44 of everyone else 500 until 10,000.

Literal rows only -- never the live database."""
from datetime import date

import pytest

from app import home, payroll as pw
from tests.test_payroll import emp, one, prev, rate, rule, src
from tests.test_payroll_page import NODE, run

MONTH, TODAY = "2026-12", date(2026, 12, 29)
node = pytest.mark.skipif(NODE is None, reason="Node is not installed")
DRIVER = {"position": "พนักงานขับรถหน้าโรง"}


def make(rules, sheet=(), employees=None, closed=None):
    codes = [r["employee_id"] for r in rules]
    s = src(employees=employees or [emp(c, f"คน {c}") for c in codes], rules=rules, rates=[rate(c) for c in codes],
            pay_prev=[prev(c, {"savings": v}) for c, v in sheet] + [prev("HQ", {})])
    if closed:
        s.update(closed)
    return pw.build(s, MONTH, TODAY)


# ---- the usual amount and stop
def test_the_usual_saving_is_one_for_drivers_and_one_for_everyone_else():
    out = make([rule("A1")])
    assert out["savings_usual"] == {"drivers": {"amount": 1000, "cap": 20000}, "others": {"amount": 500, "cap": 10000}}


def test_what_most_people_with_their_own_saving_have_is_the_usual_one():
    more = [rule(f"N{i}", savings_amount=600, savings_cap=12000) for i in range(3)]
    assert make(more + [rule("A1")])["savings_usual"]["others"] == {"amount": 600, "cap": 12000}
    assert make(more[:2] + [rule("A1")])["savings_usual"]["others"] == {"amount": 500, "cap": 10000}          # too few to say
    # set to take nothing, or with no stop (SB-FR006): not a usual one
    odd = [rule("Z1", savings_amount=0), rule("Z2", savings_amount=0), rule("Z3", savings_amount=0), rule("Y1", savings_amount=500)]
    assert make(odd)["savings_usual"]["others"] == {"amount": 500, "cap": 10000}
    assert make(more + [rule("D1", "DRV-F")])["savings_usual"]["drivers"] == {"amount": 1000, "cap": 20000}    # the others' is not the drivers'


# ---- who is new
def test_only_someone_on_no_hq_sheet_with_nothing_set_is_new():
    out = make([rule("NEW"), rule("OLD"), rule("SET", savings_amount=500, savings_cap=10000), rule("NONE", savings_amount=0)], sheet=[("OLD", 500)])
    assert [one(out, c)["savings_new"] for c in ("NEW", "OLD", "SET", "NONE")] == [True, False, False, False]
    assert one(out, "NEW")["cells"]["savings"]["state"] == "carry" and one(out, "NEW")["cells"]["savings"]["value"] == 0      # as before: nothing taken


# ---- the form (static/payroll.js)
@node
def test_a_blank_box_says_what_the_hq_sheet_takes(tmp_path):
    out = make([rule("OLD"), rule("DONE"), rule("SET", savings_amount=500, savings_cap=10000), rule("NEW")], sheet=[("OLD", 500), ("DONE", 0)])
    got = run("DATA.p.map((p) => pwSaveHint(p))", {"p": [one(out, c) for c in ("OLD", "DONE", "SET", "NEW")]}, tmp_path)
    assert got[0] == {"placeholder": "500", "hint": "0 = ไม่หัก · ว่าง = ตามใบ HQ ล่าสุด · ตอนนี้หัก 500.00 ตามใบ HQ"}
    assert got[1] == {"placeholder": "", "hint": "0 = ไม่หัก · ว่าง = ตามใบ HQ ล่าสุด · ตอนนี้ไม่หัก"}
    assert got[2] == {"placeholder": "", "hint": "0 = ไม่หัก · ว่าง = ตามใบ HQ ล่าสุด"}                     # his own figure is in the box
    assert got[3] == {"placeholder": "", "hint": "0 = ไม่หัก · ว่าง = ตามใบ HQ ล่าสุด · ตอนนี้ไม่หัก"}


@node
def test_a_new_persons_boxes_get_the_usual_saving_of_his_group(tmp_path):
    out = make([rule("NEW"), rule("OLD"), rule("SET", savings_amount=300)], sheet=[("OLD", 500)])
    data = {"u": out["savings_usual"], "new": one(out, "NEW"), "old": one(out, "OLD"), "set": one(out, "SET")}
    got = run("[pwSaveFill(DATA.new, 'DAY', DATA.u), pwSaveFill(DATA.new, 'DRV-F', DATA.u), pwSaveFill(DATA.new, 'KK-DRV', DATA.u),"
              " pwSaveFill(DATA.new, 'KK-PROD', DATA.u), pwSaveFill(DATA.new, '', DATA.u), pwSaveFill(DATA.old, 'DAY', DATA.u),"
              " pwSaveFill(DATA.set, 'DAY', DATA.u), pwSaveFill(DATA.new, 'DAY', undefined)]", data, tmp_path)
    assert got == [{"amount": "500", "cap": "10000"}, {"amount": "1000", "cap": "20000"}, {"amount": "1000", "cap": "20000"},
                   {"amount": "500", "cap": "10000"}, None, None, None, None]
    # nothing is sent by itself: only what he leaves in the boxes when he saves
    sent = run("const x = pwSaveFill(DATA.new, 'DAY', DATA.u);"
               "[pwRuleChanges(DATA.new.rule, { savings_amount: x.amount, savings_cap: x.cap }), pwRuleChanges(DATA.new.rule, { savings_amount: '', savings_cap: '' })]",
               data, tmp_path)
    assert sent == [{"savings_amount": 500, "savings_cap": 10000}, {}]


# ---- the home page's เงินเดือน chip: HQ's sheets stopped at 10/2026, the pay page's own exports go on
def test_the_pay_feed_is_the_newest_of_hqs_sheet_and_an_exported_month():
    assert home.newest_pay("2026-10", "2026-12") == "2026-12" and home.newest_pay("2026-10", None) == "2026-10"
    assert home.newest_pay(None, "2026-12") == "2026-12" and home.newest_pay(None, None) is None
    chip = next(x for x in home.build_fresh({"payroll": home.newest_pay("2026-10", "2026-12")}, date(2027, 1, 5)) if x["label"] == "เงินเดือน")
    assert chip["value"] == home.month_text("2026-12") and chip["tone"] == "ok"


# ---- HQ's last sheet (10/2026) stays the stand-in however old it gets
HQ_READ = "ใบสรุปเงินเดือน HQ"                        # the read's name in "failed" (the other reads of the loader are not faked here)


def hq_reads(monkeypatch, fail=False):
    """A database whose newest HQ sheet is 10/2026: -> the list of the employee_pay_months reads asked."""
    from app import supabase
    asked = []

    def fake(table, params=None, page=1000):
        if table == "employees":
            return [emp("A"), emp("B")]
        if table != "employee_pay_months":
            return []
        m = params["month"]
        asked.append(m)
        if m.startswith("gte."):
            return [prev("A", {"savings": 0}), prev("B", {"savings": 500})] if m[4:] <= "2026-10" else []
        if m.startswith("lt."):
            old = [{"month": x, "code": c, "employee_id": c, "grp": "factory", "refund": 0, "flags": [], "savings_balance": 3000, "bag": None, "other": None}
                   for x in ("2026-09", "2026-10") for c in ("A", "B") if x < m[3:]]
            return old
        if fail:
            raise supabase.SupabaseError("boom")
        return [prev("A", {"savings": 0}), prev("B", {"savings": 500})] if m == "eq.2026-10" else []
    monkeypatch.setattr(supabase, "select_all", fake)
    return asked


def test_the_last_hq_sheet_still_stands_in_when_it_is_older_than_the_look_back(monkeypatch):
    """Owner, 31 Dec 2026: "hq doesnt do saraburi salaries anymore". From the pay month 2027-04 the 10/2026 sheet was out of the 5
    months read, and everyone it says 0 for (95 people's สะสม, 112 people's ปกส.) would have turned red and held every form."""
    asked = hq_reads(monkeypatch)
    s = pw._read("2027-04")
    assert sorted(asked[:2]) == ["gte.2026-11", "lt.2026-11"] and asked[2:] == ["eq.2026-10"] and HQ_READ not in s["failed"]
    assert sorted((r["month"], r["code"]) for r in s["pay_prev"]) == [("2026-10", "A"), ("2026-10", "B")]
    assert sorted((r["month"], r["code"]) for r in s["pay_tail"]) == [("2026-09", "A"), ("2026-09", "B"), ("2026-10", "A"), ("2026-10", "B")]      # each row once
    out = pw.build(s, "2027-04", date(2027, 4, 27))
    a, b = one(out, "A")["cells"], one(out, "B")["cells"]
    assert a["savings"]["state"] == "na" and a["sso"]["state"] == "na"                      # as the sheet says: nothing, and not asked
    assert (b["savings"]["state"], b["savings"]["value"]) == ("ok", 500)
    assert next(f for f in out["files"] if f["key"] == "prev_sheet")["summary"] == "ยังไม่มีใบ 03/2027 — ใช้ใบ 10/2026 แทน (2 คน)"


def test_inside_the_look_back_nothing_more_is_read(monkeypatch):
    asked = hq_reads(monkeypatch)
    s = pw._read("2027-03")
    assert sorted(asked) == ["gte.2026-10", "lt.2026-10"] and len(s["pay_prev"]) == 2 and len(s["pay_tail"]) == 4


def test_a_last_sheet_that_cannot_be_read_is_a_failed_read_not_no_sheet(monkeypatch):
    hq_reads(monkeypatch, fail=True)
    s = pw._read("2027-04")
    assert s["pay_prev"] is None and HQ_READ in s["failed"]
    assert one(pw.build(s, "2027-04", date(2027, 4, 27)), "A")["cells"]["savings"]["note"] == "โหลดใบสรุปเงินเดือน HQ ไม่สำเร็จ"
