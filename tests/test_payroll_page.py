"""คำนวณเงินเดือน, the links of the unfolded person (owner, 29 Nov 2026): static/payroll.js turns the server's refs into the hash of the
page a value is fixed in, and the pages it opens read their new hash parameters (#loans/emp=, #documents/emp=, #attendance/<month>/emp=,
#employee=<id>/<card>, #accounts-in/check=<file>/page=<n>). Their pure helpers, run in Node. Skipped when Node is not installed."""
import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

from app import payroll as pw
from tests.test_payroll import MONTH, TODAY, advance_src, factory_pages, helper_src

STATIC = Path(__file__).resolve().parent.parent / "static"
NODE = shutil.which("node")
pytestmark = pytest.mark.skipif(NODE is None, reason="Node is not installed")

RUNNER = r"""
const vm = require("vm"), fs = require("fs");
const [test, data, ...pages] = process.argv.slice(2);
const store = {};
const sessionStorage = { getItem: (k) => (k in store ? store[k] : null), setItem: (k, v) => { store[k] = String(v); }, removeItem: (k) => { delete store[k]; } };
const ctx = vm.createContext({ console, JSON, Date, Promise, Intl, Number, Math, Map, Set, Object, Array, String, RegExp, sessionStorage,
  TH_MONTHS: ["ม.ค.", "ก.พ.", "มี.ค.", "เม.ย.", "พ.ค.", "มิ.ย.", "ก.ค.", "ส.ค.", "ก.ย.", "ต.ค.", "พ.ย.", "ธ.ค."],
  DATA: JSON.parse(fs.readFileSync(data, "utf8")) });
ctx.globalThis = ctx;
for (const p of pages) vm.runInContext(fs.readFileSync(p, "utf8"), ctx, { filename: p });
Promise.resolve(vm.runInContext(fs.readFileSync(test, "utf8"), ctx)).then((v) => process.stdout.write(JSON.stringify(v)));    // a test may be async
"""
PAGES = ("payroll.js", "loans.js", "documents.js", "attendance.js", "attendance_grid.js", "attendance_top.js", "employees.js", "inboxcheck.js")
EMP = "0b6f7c1e-3c3a-4d1e-9b1a-2f4c5d6e7f80"
DRV = "1c7a8d2f-4d4b-4e2f-8c2b-3a5d6e7f8091"
FILE = "2d8b9e30-5e5c-4f30-9d3c-4b6e7f8091a2"
LOAN = "3e9caf41-6f6d-4041-8e4d-5c7f8091a2b3"


def run(test: str, data: dict, tmp_path):
    files = []
    for name, text in (("test.js", test), ("data.json", json.dumps(data, ensure_ascii=False)), ("runner.js", RUNNER)):
        p = tmp_path / name
        p.write_text(text, encoding="utf-8")
        files.append(p)
    out = subprocess.run([NODE, str(files[2]), str(files[0]), str(files[1]), *[str(STATIC / p) for p in PAGES]],
                         capture_output=True, text=True, encoding="utf-8", env={**os.environ, "TZ": "Asia/Bangkok"}, timeout=30)
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout)


def test_each_ref_becomes_the_hash_of_its_page(tmp_path):
    refs = [{"to": "rules"}, {"to": "employee", "emp": EMP, "part": "rates"}, {"to": "employee", "emp": EMP, "part": "pay"},
            {"to": "driver-days", "emp": EMP}, {"to": "driver-days", "emp": DRV, "say": "ของคนขับ"}, {"to": "attendance", "emp": EMP},
            {"to": "check", "file": FILE, "n": 9, "say": "ใบเบิกกลางเดือน"}, {"to": "loan", "id": LOAN}, {"to": "loans", "emp": EMP},
            {"to": "document", "id": LOAN, "say": "ใบเตือน 04/11/2026"}, {"to": "documents", "emp": EMP}, {"to": "cash-fuel"},
            {"to": "accounts-in", "say": "บัตรน้ำมัน"}, {"to": "accounts-in"}]
    got = run("DATA.refs.map((r) => pwGoHref(r, '2026-11'))", {"refs": refs}, tmp_path)
    assert got == [
        {"edit": True, "label": "แก้ในหน้านี้"},
        {"href": f"#employee={EMP}/rates", "label": "ค่าแรง หน้าพนักงาน"}, {"href": f"#employee={EMP}/pay", "label": "ใบ HQ หน้าพนักงาน"},
        {"href": f"#driver-days/{EMP}/2026-11", "label": "ยอดขายรายวัน"}, {"href": f"#driver-days/{DRV}/2026-11", "label": "ยอดขายรายวัน ของคนขับ"},
        {"href": f"#attendance/2026-11/emp={EMP}", "label": "เวลาทำงาน"},
        {"href": f"#accounts-in/check={FILE}/page=9", "label": "ใบเบิกกลางเดือน หน้า 9"},
        {"href": f"#loan={LOAN}", "label": "เงินกู้"}, {"href": f"#loans/emp={EMP}", "label": "เงินกู้ของคนนี้"},
        {"href": f"#document={LOAN}", "label": "ใบเตือน 04/11/2026"}, {"href": f"#documents/emp={EMP}", "label": "ใบเตือนของคนนี้"},
        {"href": "#cash-fuel/2026-11", "label": "น้ำมันเงินสด"}, {"href": "#accounts-in", "label": "บัตรน้ำมัน (กล่องรับไฟล์)"},
        {"href": "#accounts-in", "label": "กล่องรับไฟล์"}]


def test_a_ref_that_is_not_a_page_of_this_site_gives_no_link(tmp_path):
    bad = [None, "x", {}, {"to": "nowhere"}, {"to": "employee", "emp": EMP, "part": "bank"}, {"to": "employee", "emp": "javascript:alert(1)", "part": "pay"},
           {"to": "loan", "id": "1 OR 1=1"}, {"to": "check", "file": FILE, "n": 0}, {"to": "check", "file": FILE, "n": "3"}, {"to": "check", "file": "f1", "n": 3},
           {"to": "loans", "emp": f"{EMP}/../x"}]
    assert run("DATA.bad.map((r) => pwGoHref(r, '2026-11'))", {"bad": bad}, tmp_path) == [None] * len(bad)
    # no month: the pages that are opened on a month give no link
    got = run("[pwGoHref({ to: 'attendance', emp: DATA.e }, ''), pwGoHref({ to: 'driver-days', emp: DATA.e }, 'x'), pwGoHref({ to: 'cash-fuel' }, '')]", {"e": EMP}, tmp_path)
    assert got == [None, None, {"href": "#cash-fuel", "label": "น้ำมันเงินสด"}]


def test_a_cell_from_a_confirmed_advance_sheet_links_to_that_sheet(tmp_path):
    refs = [{"to": "advances", "form": "fac"}, {"to": "advances", "form": "drv"}, {"to": "advances", "form": "kk"}, {"to": "advances"}]
    got = run("DATA.refs.map((r) => pwGoHref(r, '2026-12')).concat([pwGoHref(DATA.refs[0], '')])", {"refs": refs}, tmp_path)
    assert got == [{"href": "#advances/2026-12/fac", "label": "หน้าเบิกกลางเดือน"}, {"href": "#advances/2026-12/drv", "label": "หน้าเบิกกลางเดือน"},
                   {"href": "#advances/2026-12/kk", "label": "หน้าเบิกกลางเดือน"}, None, None]


def test_the_servers_refs_round_trip_to_links(tmp_path):
    out = pw.build(advance_src(factory_pages()), MONTH, TODAY)
    p = next(x for x in out["people"] if x["code"] == "SB-FR001")
    person = json.loads(json.dumps(p, default=str).replace('"f1"', f'"{FILE}"').replace('"SB-FR001"', f'"{EMP}"'))
    helper = next(x for x in pw.build(helper_src([]), MONTH, TODAY)["people"] if x["code"] == "H1")
    helper = json.loads(json.dumps(helper, default=str).replace('"H1"', f'"{EMP}"').replace('"D1"', f'"{DRV}"'))
    got = run("""({ advance: pwGoLinks(DATA.p, "advance", "2026-11"), loan: pwGoLinks(DATA.p, "loan", "2026-11"), none: pwGoLinks(DATA.p, "nobonus", "2026-11"),
                    days: pwGoLinks(DATA.h, "days", "2026-11") })""", {"p": person, "h": helper}, tmp_path)
    assert got["advance"] == [{"href": f"#accounts-in/check={FILE}/page=9", "label": "ใบเบิกกลางเดือน หน้า 9"}]
    assert got["loan"] == [{"href": f"#loans/emp={EMP}", "label": "เงินกู้ของคนนี้"}] and got["none"] == []
    assert got["days"] == [{"href": f"#attendance/2026-11/emp={EMP}", "label": "เวลาทำงาน"},
                           {"href": f"#driver-days/{DRV}/2026-11", "label": "ยอดขายรายวัน ของคนขับ"}, {"edit": True, "label": "แก้ในหน้านี้"}]


def test_the_pay_page_hash_and_the_way_back(tmp_path):
    got = run("""(() => {
      const before = pwBackMarker();
      pwRemember("2026-11", { id: DATA.e, code: "SB-FR001", name: "คน ทดสอบ", nickname: "" }, `#loans/emp=${DATA.e}`);
      const back = pwBackMarker();
      const later = pwBackMarker(Date.now() + 9 * 3600e3);
      pwForget();
      return { parse: [pwParseSub(""), pwParseSub("2026-11"), pwParseSub(`2026-11/emp=${DATA.e}`), pwParseSub("2026-13/emp=x"), pwParseSub("2026-11/emp=../x")],
               hash: [pwBackHash("2026-11", DATA.e), pwBackHash("2026-11", null), pwBackHash("", DATA.e), pwBackHash("2026-11", "x")],
               before, back, later, gone: pwBackMarker(), say: pwMonthShort("2026-11") };
    })()""", {"e": EMP}, tmp_path)
    assert got["parse"] == [{"month": "", "emp": None}, {"month": "2026-11", "emp": None}, {"month": "2026-11", "emp": EMP},
                            {"month": "", "emp": None}, {"month": "2026-11", "emp": None}]
    assert got["hash"] == [f"#payroll/2026-11/emp={EMP}", "#payroll/2026-11", "#payroll", "#payroll/2026-11"]
    assert got["before"] is None and got["back"] == {"month": "2026-11", "emp": EMP, "who": "SB-FR001 คน ทดสอบ", "views": ["loans", "loan"]}
    assert got["later"] is None and got["gone"] is None and got["say"] == "พ.ย. 2026"


def test_the_rule_form_sends_only_what_changed(tmp_path):
    rule = {"pay_group": "DAY", "commission_pct": None, "bag_rate": 3, "bonus": False, "rate2": "344", "rides_with": None, "sso": 750}
    got = run("""[
      pwRuleChanges(DATA.r, { pay_group: "DAY", commission_pct: "", bag_rate: "3", bonus: false, rate2: "344", rides_with: "", sso: "750" }),
      pwRuleChanges(DATA.r, { pay_group: "DRV-A", commission_pct: "5", bag_rate: "3.5", bonus: true, rate2: "", rides_with: DATA.e, sso: "0" }),
      pwRuleChanges(DATA.r, { sso: "abc", rate2: "1,344" }),
      pwRuleChanges(null, { pay_group: "", sso: "0" }),
      pwRuleChanges(null, { pay_group: "DAY", bonus: false, rides_with: "" }),
    ]""", {"r": rule, "e": EMP}, tmp_path)
    assert got == [{}, {"pay_group": "DRV-A", "commission_pct": 5, "bag_rate": 3.5, "bonus": True, "rate2": None, "rides_with": EMP, "sso": 0},
                   {"sso": "abc", "rate2": 1344}, {"sso": 0}, {"pay_group": "DAY"}]


def test_the_pages_it_opens_read_their_new_hash(tmp_path):
    got = run("""({
      loans: [lnParseSub(`emp=${DATA.e}`), lnParseSub(""), lnParseSub("emp=x"), lnParseSub(`emp=${DATA.e}/x`)],
      docs: [dcParseSub(`emp=${DATA.e}`), dcParseSub("emp=")],
      att: [atParseSub(`2026-11/emp=${DATA.e}`), atParseSub("2026-11"), atParseSub(""), atParseSub(`x/emp=${DATA.e}`)],
      emp: [empParseHash(`employee=${DATA.e}`), empParseHash(`employee=${DATA.e}/rates`), empParseHash(`employee=${DATA.e}/pay`),
            empParseHash(`employee=${DATA.e}/bank`), empParseHash("employee=x")],
      check: [ickParseHash(`accounts-in/check=${DATA.f}`), ickParseHash(`accounts-in/check=${DATA.f}/page=9`), ickParseHash(`accounts-in/check=${DATA.f}/page=0`),
              ickParseHash(`accounts-in/check=${DATA.f}/page=x`), ickParseHash("accounts-in/check=f1"), ickParseHash("accounts-in")],
    })""", {"e": EMP, "f": FILE}, tmp_path)
    assert got["loans"] == [EMP, None, None, None] and got["docs"] == [EMP, None]
    assert got["att"] == [{"month": "2026-11", "emp": EMP}, {"month": "2026-11", "emp": None}, {"month": "", "emp": None}, {"month": "", "emp": EMP}]
    assert got["emp"] == [{"id": EMP, "part": ""}, {"id": EMP, "part": "rates"}, {"id": EMP, "part": "pay"}, None, None]
    assert got["check"] == [{"id": FILE, "page": None}, {"id": FILE, "page": 9}, None, None, None, None]


def test_the_router_and_the_bar_are_wired():
    fleet = (STATIC / "fleet.js").read_text(encoding="utf-8")
    for needle in ('h.startsWith("loans/")) return openLoans(h.slice(6))', 'h.startsWith("attendance/")) return openAttendance(h.slice(11))',
                   'h.startsWith("documents/")) return openDocuments(h.slice(10))', "empParseHash(h)", "ickParseHash(h)", "openInboxCheck(ick_.id, ick_.page)"):
        assert needle in fleet, needle
    assert 'id="pwBack"' in (STATIC / "index.html").read_text(encoding="utf-8")
    assert "pwBackBar(name)" in (STATIC / "app.js").read_text(encoding="utf-8")
    js = (STATIC / "payroll.js").read_text(encoding="utf-8")
    assert "/api/payroll/rules/" in js and "bank" not in js


def test_the_way_back_shows_only_on_the_page_the_link_opened(tmp_path):
    # review, 29 Nov 2026: after one link the bar must not follow him to #roster or #machinery from the sidebar
    got = run("""(() => {
      const bar = { hidden: true, kids: 0, replaceChildren() { this.kids = 0; } };
      globalThis.document = { getElementById: (id) => (id === "pwBack" ? bar : null) };
      globalThis.el = () => ({});
      globalThis.fill = (b, ...k) => { b.kids = k.filter(Boolean).length; };
      const p = { id: DATA.e, code: "SB-FR001", name: "คน ทดสอบ", nickname: "" };
      const views = [`#employee=${DATA.e}/rates`, `#driver-days/${DATA.e}/2026-11`, `#attendance/2026-11/emp=${DATA.e}`, `#accounts-in/check=${DATA.f}/page=9`,
                     `#loan=${DATA.e}`, `#loans/emp=${DATA.e}`, `#document=${DATA.e}`, `#documents/emp=${DATA.e}`, "#cash-fuel/2026-11", "#accounts-in",
                     "#roster", "#loansx", ""].map(pwBackViews);
      const seen = [];
      pwRemember("2026-11", p, `#loans/emp=${DATA.e}`);
      for (const v of ["loans", "loan", "loans", "payroll", "loans", "roster", "loans"]) { pwBackBar(v); seen.push([v, !bar.hidden]); }
      pwRemember("2026-11", p, "#roster");                // not a page of the links: nothing remembered
      const none = pwBackMarker();
      sessionStorage.setItem("vt_pw_back", JSON.stringify({ month: "2026-11", emp: DATA.e, who: "x", at: Date.now() }));   // an older marker, no views
      const old = pwBackMarker();
      return { views, seen, none, old };
    })()""", {"e": EMP, "f": FILE}, tmp_path)
    assert got["views"] == [["employee", "employees"], ["driverDays"], ["attendance"], ["inboxCheck", "accounts"], ["loans", "loan"], ["loans", "loan"],
                            ["documents", "document"], ["documents", "document"], ["cashFuel"], ["inboxCheck", "accounts"], [], [], []]
    # shown on the loan list and a loan under it, hidden on the pay page; another page forgets it for good
    assert got["seen"] == [["loans", True], ["loan", True], ["loans", True], ["payroll", False], ["loans", True], ["roster", False], ["loans", False]]
    assert got["none"] is None and got["old"] is None


def test_attendance_puts_its_filters_back_after_one_person(tmp_path):
    got = run("""(() => {
      const box = {};
      for (const id of ["atShow", "atKind", "atBranch", "atPosition", "atSearch", "atError", "atMonth", "atKpis", "atList", "atSuggest", "atHistory"])
        box[id] = { value: "", hidden: false, replaceChildren() {} };
      Object.assign(box.atShow, { value: "open" }); Object.assign(box.atKind, { value: "short" }); Object.assign(box.atSearch, { value: "สม" });
      globalThis.$ = (id) => box[id];
      globalThis.showView = () => {}; globalThis.showErr = () => {};
      atLoad = () => new Promise(() => {});            // the part before the first await is what is tested
      const vals = () => ["atShow", "atKind", "atBranch", "atPosition", "atSearch"].map((id) => box[id].value);
      at.open.add(DATA.f);                              // a card he had opened himself stays open
      openAttendance(`2026-11/emp=${DATA.e}`);
      const solo = [vals(), at.open.has(DATA.e)];
      openAttendance(`2026-11/emp=${DATA.f}`);          // a second person straight after: still put back to the first filters
      openAttendance("2026-11");
      const plain = [vals(), at.open.has(DATA.e), at.open.has(DATA.f), at.solo];
      openAttendance("2026-11");                        // and a plain visit with nothing to put back changes nothing
      return { solo, plain, again: vals() };
    })()""", {"e": EMP, "f": FILE}, tmp_path)
    assert got["solo"] == [["all", "", "", "", ""], True]
    assert got["plain"] == [["open", "short", "", "", "สม"], False, True, None]
    assert got["again"] == ["open", "short", "", "", "สม"]


def test_a_cancelled_leave_keeps_the_page_in_the_hash(tmp_path):
    got = run("[ickHash(DATA.f, 9), ickHash(DATA.f, null), ickHash(DATA.f, 'all'), ickHash(DATA.f, 0)]", {"f": FILE}, tmp_path)
    assert got == [f"#accounts-in/check={FILE}/page=9"] + [f"#accounts-in/check={FILE}"] * 3


def test_the_rule_form_sends_the_owners_savings_and_truck_days(tmp_path):
    # owner, 29 Nov 2026: หักสะสม (how much, until how much) and the truck-only days of this period, typed as day numbers
    rule = {"pay_group": "DAY", "rate2": 344, "savings_amount": 500, "savings_cap": None, "truck_days": {"2026-10": ["2026-10-02"], "2026-11": ["2026-11-02", "2026-11-03"]}}
    got = run("""[
      pwRuleChanges(DATA.r, { savings_amount: "500", savings_cap: "10,000" }),
      pwRuleChanges(DATA.r, { savings_amount: "" }),
      pwRuleChanges(DATA.r, { truck_days: { month: "2026-11", text: "2, 3", none: false } }),
      pwRuleChanges(DATA.r, { truck_days: { month: "2026-11", text: "2-4", none: false } }),
      pwRuleChanges(DATA.r, { truck_days: { month: "2026-11", text: "", none: false } }),
      pwRuleChanges(DATA.r, { truck_days: { month: "2026-11", text: "", none: true } }),
      pwRuleChanges(DATA.r, { truck_days: { month: "2026-12", text: "", none: false } }),
      pwRuleChanges(DATA.r, { truck_days: { month: "2026-12", text: "", none: true } }),
      pwRuleChanges(DATA.r, { truck_days: undefined }),
      pwTruckSay(DATA.r.truck_days["2026-11"]), pwTruckSay([]), pwTruckSay(null), pwTruckSay(["x", "2026-10-30"]),
      pwRefundBody("pay", "2026-11"), pwRefundBody("paid", "2026-11"), pwRefundBody(null, "2026-11"),
    ]""", {"r": rule}, tmp_path)
    assert got == [{"savings_cap": 10000}, {"savings_amount": None},
                   {}, {"truck_days": {"month": "2026-11", "days": "2-4"}}, {"truck_days": {"month": "2026-11", "clear": True}},
                   {"truck_days": {"month": "2026-11", "days": ""}}, {}, {"truck_days": {"month": "2026-12", "days": ""}}, {},
                   "2, 3", "", "", "30",
                   {"savings_refund": "pay", "savings_refund_month": "2026-11"}, {"savings_refund": "paid", "savings_refund_month": "2026-11"},
                   {"savings_refund": None}]


def test_the_truck_box_stays_for_the_owners_own_split_and_a_refund_waits_for_a_group(tmp_path):
    # review, 29 Nov 2026: a เด็กรถ whose driver gives no split lost the วันออกรถ box once his dates were saved (his days cell then has
    # a split too) -- the server marks the owner's split (split_by "owner"); and a tick on someone paid this period with no rule waits
    # for his group (the server refuses a made-up DAY)
    people = [
        {"rule": {"rate2": 344}, "cells": {"days": {}}},
        {"rule": {"rate2": 344}, "cells": {"days": {"split": {"plant": 29, "truck": 2}, "split_by": "owner"}}},
        {"rule": {"rate2": 344, "rides_with": "D"}, "cells": {"days": {}}},
        {"rule": {"rate2": 344, "rides_with": "D"}, "cells": {"days": {"split": {"plant": 29, "truck": 2}, "split_by": "owner"}}},
        {"rule": {"rate2": 344, "rides_with": "D"}, "cells": {"days": {"split": {"plant": 30, "truck": 1}}}},
        {"rule": {"rides_with": "D"}, "cells": {"days": {}}},
        {"rule": None, "cells": {}},
    ]
    gone = [{"rule": None, "status": {"key": "resigned"}}, {"rule": None, "status": {"key": "left_before"}}, {"rule": {"pay_group": "DAY"}, "status": {"key": "resigned"}}]
    got = run("[DATA.p.map((p) => pwTruckOn(p, '2026-11')), pwTruckOn(DATA.p[0], ''), DATA.g.map(pwRefundNeedsGroup)]", {"p": people, "g": gone}, tmp_path)
    assert got == [[True, True, True, True, False, False, False], False, [True, False, False]]


def test_the_refund_cell_has_its_buttons_and_the_rule_form_its_new_boxes():
    js = (STATIC / "payroll.js").read_text(encoding="utf-8")
    for needle in ('"คืนในงวดนี้"', '"คืนแล้ว"', 'btn("ยกเลิก", null)', 'c.key === "refund" ? pwRefundEl(p) : c.key === "days" ? pwNoWorkEl(p) : c.key === "advance" ? pwPaperEl(p) : null', 'num("savings_amount", "หักสะสม (บาท/เดือน)"',
                   'num("savings_cap", "หักสะสมจนครบ (บาท)"', 'name: "truck_days"', '"ไม่มีวันออกรถ"', "วันออกรถ (${pwN(r.rate2)}) งวดนี้"):
        assert needle in js, needle


# ------------------------------------------------------------------ the money (owner, 29 Nov 2026: "full details ... so i know the
# สะสมคงยกมา ยกไป too"): HQ's two forms as wide tables, the Excel downloads and their status. The page's pure helpers.
def test_a_money_figure_is_never_shown_as_final_when_it_is_not(tmp_path):
    items = [{"value": 9936.0, "state": "ok", "how": "27 วัน × 368", "why": "", "partial": None},
             {"value": 350.0, "state": "carry", "why": "ส่วนกลาง: อ่านไม่ชัด", "partial": None},
             {"value": None, "state": "miss", "why": "รอเจ้าของกด คืนในงวดนี้ / คืนแล้ว", "partial": 4000.0},
             {"value": None, "state": "miss", "why": "ยังไม่ได้แยกวันออกรถ (344)", "partial": None},
             {"value": 0.0, "state": "na", "why": "", "partial": None},
             {"value": 1703.9, "state": "ok", "why": "", "partial": None}, None]
    got = run("""({ items: DATA.items.map((it) => pwMoneyText(it, "ค่าแรง")),
                    baht: [pwBaht(1000), pwBaht(1703.9), pwBaht(-250), pwBaht(0), pwBaht(null), pwBaht("x"), pwBaht(9150.004)],
                    net: pwMoneyCell(DATA.m, "net", "รับสุทธิ"), wage: pwMoneyCell(DATA.m, "wage"), bal: pwMoneyCell(DATA.m, "save_cf"), none: pwMoneyCell(null, "net") })""",
              {"items": items, "m": {"items": {"wage": items[3]}, "net": {"value": None, "state": "miss", "partial": None, "why": ""},
                                     "save_cf": {"value": 21300.0, "state": "ok", "why": ""}, "missing": ["ค่าแรง (ยังไม่ได้แยกวันออกรถ (344))"]}}, tmp_path)
    assert got["items"] == [
        {"text": "9,936.00", "cls": "", "title": "ค่าแรง: 27 วัน × 368"},
        {"text": "350.00", "cls": "carry", "title": "ค่าแรง: ใช้ค่าแทน — ส่วนกลาง: อ่านไม่ชัด"},
        {"text": "4,000.00", "cls": "part", "title": "ค่าแรง: ยังไม่ครบ (ที่รู้แล้ว 4,000.00) — รอเจ้าของกด คืนในงวดนี้ / คืนแล้ว"},
        {"text": "ยังไม่ครบ", "cls": "miss", "title": "ค่าแรง: ยังไม่ได้แยกวันออกรถ (344)"},
        {"text": "", "cls": "na", "title": None}, {"text": "1,703.90", "cls": "", "title": None}, {"text": "", "cls": "na", "title": None}]
    assert got["baht"] == ["1,000.00", "1,703.90", "-250.00", "0.00", "", "", "9,150.00"]        # money always shows 2 decimals (owner, 23 Dec 2026)
    # a total that is not final says what it waits for
    assert got["net"] == {"text": "ยังไม่ครบ", "cls": "miss", "title": "รับสุทธิ: ค่าแรง (ยังไม่ได้แยกวันออกรถ (344))"}
    assert got["wage"]["cls"] == "miss" and got["bal"] == {"text": "21,300.00", "cls": "", "title": None}
    assert got["none"] == {"text": "", "cls": "na", "title": None}


def test_each_form_shows_its_own_columns_under_their_groups(tmp_path):
    cols = [{"key": k, "label": k, "group": g} for k, g in (("wage", "รายได้"), ("commission", "รายได้"), ("bag", "รายได้"), ("refund", "รายได้"),
            ("income", "รายได้"), ("savings", "รายการหัก"), ("deductions", "รายการหัก"), ("net", "สุทธิ"), ("save_bf", "ยอดยก"), ("save_cf", "ยอดยก"), ("paid_by", "จ่าย"))]
    d = {"money_columns": cols, "forms": {
        "drv": {"label": "พนักงานขับรถ", "columns": ["wage", "commission", "bag", "income", "savings", "deductions", "net", "save_bf", "save_cf", "paid_by"],
                "inputs": ["days", "rate", "sales", "bags", "fuel", "pct", "bag_rate"]},
        "fac": {"label": "ช่าง+ออฟฟิศ+ฝ่ายผลิต", "columns": ["wage", "refund", "income", "deductions", "net", "save_bf", "save_cf", "paid_by"], "inputs": ["days", "rate", "rate2"]}}}
    got = run("""({ drv: pwFormCols(DATA.d, "drv"), fac: pwFormCols(DATA.d, "fac"), none: pwFormCols(DATA.d, "kk"), empty: pwFormCols({}, "drv"),
                    inp: [pwInputText("pct", 3.5), pwInputText("bag_rate", 3), pwInputText("rate2", null), pwInputText("truck", "x")] })""", {"d": d}, tmp_path)
    assert [c["key"] for c in got["drv"]["money"]] == ["wage", "commission", "bag", "income", "savings", "deductions", "net", "save_bf", "save_cf", "paid_by"]
    assert [i["key"] for i in got["drv"]["inputs"]] == ["pct", "bag_rate"]           # the marks already show days, rate, sales, ซอง, fuel
    assert got["drv"]["groups"] == [{"group": "รายได้", "span": 4, "first": "wage"}, {"group": "รายการหัก", "span": 2, "first": "savings"},
                                    {"group": "สุทธิ", "span": 1, "first": "net"}, {"group": "ยอดยก", "span": 2, "first": "save_bf"}, {"group": "จ่าย", "span": 1, "first": "paid_by"}]
    assert [c["key"] for c in got["fac"]["money"]][:3] == ["wage", "refund", "income"] and [i["key"] for i in got["fac"]["inputs"]] == ["rate2"]
    assert got["none"] == got["empty"] == {"inputs": [], "money": [], "groups": []}
    assert got["inp"] == ["3.5%", "3", "", ""]


def test_who_is_on_which_form(tmp_path):
    people = [{"money": {"form": "fac"}, "group": "DRV-A"}, {"group": "DRV-D"}, {"group": "KK-DRV"}, {"group": "DAY", "code": "SB-PD099"},
              {"code": "SB-PD011"}, {"code": "SB-FR081"}, {"position": "พนักงานขับรถสาย"}, {}]
    assert run("DATA.p.map(pwFormOf)", {"p": people}, tmp_path) == ["fac", "drv", "drv", "fac", "drv", "fac", "drv", "fac"]
    # แก่งคอย: one form for everyone there (owner, 29 Nov 2026: "one sheet only required"), by the branch, else an SB-KK code
    kk = [{"money": {"form": "kk"}}, {"branch": "แก่งคอย", "group": "KK-DRV"}, {"branch": "แก่งคอย", "group": "KK-PROD", "code": "SB-KK013"},
          {"branch": "แก่งคอย", "code": "SB-KK060", "position": "เสมียน"}, {"code": "SB-KK001"}, {"branch": "สระบุรี", "code": "SB-KK001", "group": "DRV-A"},
          {"money": {"form": "zz"}, "branch": "แก่งคอย"}]
    assert run("DATA.p.map(pwFormOf)", {"p": kk}, tmp_path) == ["kk", "kk", "kk", "kk", "kk", "drv", "kk"]


def test_the_totals_row_and_the_export_status(tmp_path):
    t = {"sums": {"net": 551361.0, "income": 721877.0, "savings": 11500.0}, "partial": {"net": 9, "income": 9}}
    undone = [{"kind": "period", "why": "งวดยังไม่จบ (ถึง 25/11/2026)"}, {"kind": "prev", "month": "2026-10", "why": "ยังไม่ได้ส่งออก"}]
    undone += [{"kind": "person", "id": f"id{i}", "code": f"SB-FR{i:03d}", "who": f"SB-FR{i:03d} ชื่อ", "state": "miss" if i < 8 else "carry", "why": "x"}
               for i in range(12)]
    st = {"form": "fac", "label": "ช่าง+ออฟฟิศ+ฝ่ายผลิต", "ok": False, "hq": False, "undone": undone, "n": 14,
          "button": "ยังส่งออกไม่ได้ — เคลียร์ 14 รายการก่อน", "say": "ยังไม่ได้ส่งออก · ยังส่งออกไม่ได้ — เคลียร์ 14 รายการก่อน"}
    ready = {"label": "พนักงานขับรถ", "ok": True, "hq": False, "undone": [], "button": "ดาวน์โหลด Excel พนักงานขับรถ", "say": "ยังไม่ได้ส่งออก", "exported": None}
    done = {**ready, "exported": {"at_th": "29/11/2026 16:30", "by": "เจ้าของ"}, "say": "ส่งออกแล้ว 29/11/2026 16:30 โดย เจ้าของ"}
    moved = {**done, "changed": True, "say": "ส่งออกแล้ว 29/11/2026 16:30 — มีการแก้หลังส่งออก ดาวน์โหลดใหม่"}
    hq = {"label": "พนักงานขับรถ", "ok": True, "hq": True, "undone": [], "button": "ดาวน์โหลด Excel พนักงานขับรถ", "say": "งวด 10/2026 HQ คิดเงินเดือนแล้ว",
          "notes": [{"kind": "person", "id": "x1", "code": "SB-FR110", "who": "SB-FR110 ชื่อ", "state": "miss", "why": "ค่าแรง"}]}
    got = run("""({ net: pwTotalsText(DATA.t, "net"), sav: pwTotalsText(DATA.t, "savings"), none: pwTotalsText(DATA.t, "paid_by"),
                    wait: pwExportView(DATA.st), five: pwExportView(DATA.st, 5), ready: pwExportView(DATA.ready), done: pwExportView(DATA.done),
                    moved: pwExportView(DATA.moved), hq: pwExportView(DATA.hq), empty: pwExportView(null),
                    lying: pwExportView({ ok: true, undone: [{ kind: "period", why: "x" }] }) })""",
              {"t": t, "st": st, "ready": ready, "done": done, "moved": moved, "hq": hq}, tmp_path)
    assert got["net"] == {"text": "551,361.00", "cls": "part", "title": "รวมเฉพาะส่วนที่รู้แล้ว — ยังไม่ครบ 9 คน"}
    assert got["sav"] == {"text": "11,500.00", "cls": "", "title": None} and got["none"]["cls"] == "na"
    # not ready: the button is off and says how many; the month's own items first, a person's row carries his id for the jump
    w = got["wait"]
    assert (w["enabled"], w["n"], w["tone"], w["button"]) == (False, 14, "miss", "ยังส่งออกไม่ได้ — เคลียร์ 14 รายการก่อน")
    assert w["rows"][0] == {"kind": "period", "id": None, "who": "", "month": None, "why": "งวดยังไม่จบ (ถึง 25/11/2026)", "tone": "miss"}
    assert w["rows"][1]["month"] == "2026-10" and w["rows"][2]["id"] == "id0" and w["rows"][2]["tone"] == "miss"
    assert len(w["rows"]) == 10 and w["more"] == 4 and got["five"]["more"] == 9
    assert [r["tone"] for r in got["five"]["rows"]] == ["miss"] * 5
    # ready / exported / changed since / HQ's month: the button is on
    assert (got["ready"]["enabled"], got["ready"]["tone"], got["ready"]["button"]) == (True, "ok", "ดาวน์โหลด Excel พนักงานขับรถ")
    assert (got["done"]["enabled"], got["done"]["tone"], got["done"]["say"]) == (True, "ok", "ส่งออกแล้ว 29/11/2026 16:30 โดย เจ้าของ")
    assert (got["moved"]["enabled"], got["moved"]["tone"]) == (True, "carry") and got["moved"]["say"].endswith("ดาวน์โหลดใหม่")
    assert (got["hq"]["enabled"], got["hq"]["tone"]) == (True, "info") and [r["id"] for r in got["hq"]["notes"]] == ["x1"]     # said, never blocking
    assert got["ready"]["notes"] == [] and got["wait"]["notes"] == []
    # what the heading's mark says to a screen reader (review, 29 Nov 2026: "ใช้ค่าแทน" for changed since)
    assert [got[k]["mark"] for k in ("wait", "ready", "done", "moved", "hq")] == ["ยังส่งออกไม่ได้", "พร้อมแล้ว", "ส่งออกแล้ว", "มีการแก้หลังส่งออก", "สำเนาตามใบ HQ"]
    assert got["empty"]["enabled"] is False and got["lying"]["enabled"] is False          # never enabled with something undone


def test_the_balances_are_spelled_out(tmp_path):
    ok = {"items": {"savings": {"value": 500.0, "state": "ok"}, "refund": {"value": 0.0, "state": "na"}, "loan": {"value": 2000.0, "state": "ok", "card": 1500.0}},
          "save_bf": {"value": 59000.0, "state": "ok", "why": "ตามใบ HQ 10/2026"}, "save_cf": {"value": 59500.0, "state": "ok", "why": ""},
          "owe_bf": {"value": 6000.0, "state": "ok"}, "owe_cf": {"value": 4000.0, "state": "ok"}}
    gone = {"items": {"savings": {"value": 0.0, "state": "na"}, "refund": {"value": None, "state": "miss", "partial": 4000.0}, "loan": {"value": 0.0, "state": "na"}},
            "save_bf": {"value": 4000.0, "state": "ok", "why": "ตามใบ HQ 09/2026"}, "save_cf": {"value": None, "state": "miss", "why": "รอเจ้าของกด คืนในงวดนี้ / คืนแล้ว"},
            "owe_bf": {"value": 0.0, "state": "ok"}, "owe_cf": {"value": 0.0, "state": "ok"}}
    d = {"forms": {"drv": {"totals": {"pay": {"cash": {"label": "เงินสด"}, "none": {"label": "ยังไม่ระบุ"}}}}}}
    got = run("""[pwSaveSay(DATA.ok), pwOweSay(DATA.ok), pwSaveSay(DATA.gone), pwOweSay(DATA.gone), pwSaveSay(null),
                  pwPaidSay(DATA.d, "drv", "cash"), pwPaidSay(DATA.d, "drv", null), pwPaidSay({}, "fac", "cash")]""", {"ok": ok, "gone": gone, "d": d}, tmp_path)
    assert got == ["ยกมา 59,000.00 + หักงวดนี้ 500.00 = ยกไป 59,500.00 (ตามใบ HQ 10/2026)", "ยกมา 6,000.00 − หักงวดนี้ 2,000.00 (ทำบัตร 1,500.00) = ยกไป 4,000.00",
                   "ยกมา 4,000.00 − คืน 4,000.00 (ยังไม่ครบ) = ยกไป ยังไม่ครบ (ตามใบ HQ 09/2026) — รอเจ้าของกด คืนในงวดนี้ / คืนแล้ว", "ไม่มีเงินกู้ค้าง",
                   "ยกมา ยังไม่ครบ = ยกไป ยังไม่ครบ", "เงินสด", "ยังไม่ระบุ", "ยังไม่ระบุ"]


def test_the_download_name_and_the_reload_on_return(tmp_path):
    cd = "attachment; filename=\"payroll.xlsx\"; filename*=UTF-8''%E0%B9%80%E0%B8%87%E0%B8%B4%E0%B8%99%E0%B9%80%E0%B8%94%E0%B8%B7%E0%B8%AD%E0%B8%99%2011-2569.xlsx"
    got = run("""({ names: [pwFileName(DATA.cd, "f.xlsx"), pwFileName('attachment; filename="a b.xlsx"', "f"), pwFileName(DATA.up, "f"),
                            pwFileName(DATA.broken, "f"), pwFileName(null, "f.xlsx")],
                    reload: [pwShouldReload({ onPage: true, hiddenMs: 25000 }), pwShouldReload({ onPage: true, hiddenMs: 5000 }), pwShouldReload({ onPage: false, hiddenMs: 9e9 }),
                             pwShouldReload({ onPage: true, hiddenMs: 9e9, busy: true }), pwShouldReload({ onPage: true, hiddenMs: 9e9, editing: true }), pwShouldReload(null),
                             pwShouldReload({ onPage: true, hiddenMs: 9e9, exporting: true })] })""",
              {"cd": cd, "up": "attachment; filename*=UTF-8''..%2F..%2Fx.xlsx", "broken": "attachment; filename*=UTF-8''%E0%A4%A"}, tmp_path)
    assert got["names"] == ["เงินเดือน 11-2569.xlsx", "a b.xlsx", "....x.xlsx", "f", "f.xlsx"]
    # every return reads again, a quick one too (review, 29 Nov 2026: a 20-second wait let "why again?" happen once more)
    assert got["reload"] == [True, True, False, False, False, False, False]          # never mid-download (review, 29 Nov 2026)


def test_the_scroll_survives_the_reload_and_the_same_answer_is_not_drawn_again(tmp_path):
    """Review, 29 Nov 2026: the reload on return drew the whole page, then read the NEW, empty tables -- both positions were lost. The
    positions are read before anything is replaced, and an empty table never overwrites them."""
    got = run("""(() => {
      const wraps = [{ dataset: { pwForm: "drv" }, scrollLeft: 900, scrollTop: 300 }, { dataset: { pwForm: "fac" }, scrollLeft: 40, scrollTop: 0 }];
      globalThis.document = { querySelectorAll: (q) => (q.startsWith("#pwPeople") ? wraps : []) };
      pwKeepScroll();
      wraps.length = 0;                                   // the page drawn again: the new tables are not there yet
      pwKeepScroll();
      const kept = JSON.parse(JSON.stringify(pw_.scrollAt));
      delete globalThis.document;
      return { kept, same: [pwSameAnswer({ same: true, stamp: "a" }, { stamp: "a" }), pwSameAnswer({ same: true, stamp: "a" }, { stamp: "b" }),
                            pwSameAnswer({ month: "2026-11", stamp: "a" }, { stamp: "a" }), pwSameAnswer({ same: true, stamp: "a" }, null)] };
    })()""", {}, tmp_path)
    assert got == {"kept": {"drv": [900, 300], "fac": [40, 0]}, "same": [True, False, False, False]}


def test_the_server_says_same_to_the_stamp_the_page_holds():
    from tests.test_payroll import END, START, drove, route_src
    out = pw.build(route_src(drove("D1", START, END)), MONTH, TODAY)
    out["stamp"] = pw.stamp(out)
    assert len(out["stamp"]) == 16 and pw.stamp(out) == out["stamp"]                       # the stamp itself is not in what it stamps
    assert pw.same_as(out, out["stamp"]) == {"same": True, "stamp": out["stamp"], "month": MONTH}
    assert pw.same_as(out, "") is None and pw.same_as(out, "0" * 16) is None
    changed = {**out, "summary": {**out["summary"], "miss": out["summary"]["miss"] + 1}}
    assert pw.stamp(changed) != out["stamp"]


def test_the_rule_form_sends_the_bonus_tick(tmp_path):
    rule = {"pay_group": "DRV-A", "bonus": True, "bonus_off": {"2026-10": "มาสาย"}}
    got = run("""[
      pwRuleChanges(DATA.r, { bonus_off: { month: "2026-11", off: true, why: " ขาดงาน " } }),
      pwRuleChanges(DATA.r, { bonus_off: { month: "2026-11", off: false, why: "" } }),
      pwRuleChanges(DATA.r, { bonus_off: { month: "2026-10", off: true, why: "มาสาย" } }),
      pwRuleChanges(DATA.r, { bonus_off: { month: "2026-10", off: true, why: "มาสาย 3 ครั้ง" } }),
      pwRuleChanges(DATA.r, { bonus_off: { month: "2026-10", off: false, why: "มาสาย" } }),
      pwRuleChanges(DATA.r, { bonus_off: { month: "x", off: true } }),
      pwRuleChanges(null, { bonus_off: { month: "2026-11", off: true } }),
    ]""", {"r": rule}, tmp_path)
    assert got == [{"bonus_off": {"month": "2026-11", "off": True, "why": "ขาดงาน"}}, {}, {}, {"bonus_off": {"month": "2026-10", "off": True, "why": "มาสาย 3 ครั้ง"}},
                   {"bonus_off": {"month": "2026-10", "off": False}}, {}, {"bonus_off": {"month": "2026-11", "off": True, "why": ""}}]


def test_the_servers_money_never_shows_a_figure_that_is_not_final(tmp_path):
    # every person of a built month, every money column of his form: a value the server did not make final is grey or "ยังไม่ครบ"
    out = json.loads(json.dumps(pw.build(advance_src(factory_pages()), MONTH, TODAY), default=str))
    got = run("""(() => {
      const bad = [], seen = { final: 0, open: 0 };
      for (const p of DATA.d.people) {
        const f = pwFormOf(p), cols = pwFormCols(DATA.d, f).money;
        if (!p.money || p.money.form !== f) bad.push(["form", p.code]);
        for (const c of cols) {
          if (c.key === "paid_by") continue;
          const it = (p.money.items || {})[c.key] || p.money[c.key];
          const x = pwMoneyCell(p.money, c.key, c.label);
          if (it.value == null) { seen.open += 1; if (!["part", "miss"].includes(x.cls)) bad.push([p.code, c.key, x]); }
          else if (it.state !== "na") { seen.final += 1; if (x.text !== pwBaht(it.value)) bad.push([p.code, c.key, x]); }
        }
      }
      return { bad, seen, forms: Object.keys(DATA.d.forms || {}) };
    })()""", {"d": out}, tmp_path)
    assert got["bad"] == [] and got["seen"]["final"] > 0 and got["forms"] == ["drv", "fac", "kk"]


def test_the_downloads_are_the_owners_wired_and_nothing_is_closed():
    js = (STATIC / "payroll.js").read_text(encoding="utf-8")
    for needle in ('fetch("/api/payroll/export", { method: "POST"', 'body: JSON.stringify({ month, form: PW_EXPORT_FORM[form], fingerprint: st.fingerprint || "" })',
                   '"X-App-Token": state.token', 'PW_EXPORT_FORM = { drv: "drivers", fac: "workers", kk: "kk" }', 'PW_FORMS = ["drv", "fac", "kk"]', "failed.status !== 409",
                   'document.addEventListener("visibilitychange", pwOnVisible)', "onclick: () => pwJumpTo(r.id)", "pwExportCard(d),"):
        assert needle in js, needle
    # the owner only: the download buttons sit behind pwCanEdit(), and a button never works while something is undone
    card = js[js.index("function pwExportCard("):js.index("function pwJumpTo(")]
    assert "const owner = pwCanEdit();" in card and 'owner ? el("button"' in card and "const on = v.enabled && !pw_.exporting;" in card
    assert "disabled: !on" in card and "onclick: v.enabled ?" in card and 'role: "status"' not in card
    # one download at a time: a second press is ignored, and the buttons come back however the read after it ends
    dl = js[js.index("async function pwDownload("):js.index("function pwExportButtons(")]
    assert "|| pw_.exporting) return;" in dl and "pw_.exporting = form;" in dl and "pw_.exporting = null;" in dl and dl.rstrip().count("pwExportButtons(null);") == 2
    # no close, no reopen, nothing locked: none of it is left on the page
    for gone in ("/api/payroll/close", "/api/payroll/reopen", "pwCloseDialog", "pwReopenDialog", "pwClosed", "can_close", "close_check", "d.closing"):
        assert gone not in js, gone
    html = (STATIC / "index.html").read_text(encoding="utf-8")
    pay = html[html.index('id="payrollView"'):]
    pay = pay[:pay.index("</section>")]
    for text in (js, pay, (STATIC / "app.css").read_text(encoding="utf-8")):
        assert "ปิดงวด" not in text and "เปิดงวด" not in text
    css = (STATIC / "app.css").read_text(encoding="utf-8")
    assert ".pw-table tfoot td { position: sticky; bottom: 0;" in css and ".pw-table thead tr.pw-hc th { top: 28px; }" in css


def test_no_close_wording_in_what_the_server_says():
    """Every string the pay modules and their routes can show or send (not their docstrings, which keep the owner's own words)."""
    import ast
    app = STATIC.parent / "app"
    bad = []
    for name in ("payroll.py", "payroll_money.py", "payroll_export.py", "payroll_close.py", "payroll_rules.py", "main.py"):
        tree = ast.parse((app / name).read_text(encoding="utf-8"))
        docs = {id(n.body[0].value) for n in ast.walk(tree) if isinstance(n, (ast.Module, ast.FunctionDef, ast.ClassDef, ast.AsyncFunctionDef))
                and n.body and isinstance(n.body[0], ast.Expr) and isinstance(getattr(n.body[0], "value", None), ast.Constant)}
        for n in ast.walk(tree):
            if isinstance(n, ast.Constant) and isinstance(n.value, str) and id(n) not in docs and ("ปิดงวด" in n.value or "เปิดงวด" in n.value):
                bad.append((name, n.lineno, n.value[:60]))
    assert bad == []


def test_the_export_buttons_are_all_off_while_one_runs_and_back_after(tmp_path):
    """Review, 29 Nov 2026: the other form's button stayed on during a download (two exports at once), and a failed read after a good
    download left the pressed one on "กำลังเตรียมไฟล์…"."""
    got = run("""(() => {
      const mk = (f, ok, text) => ({ dataset: { pwExp: f, ok: ok ? "1" : "0", text }, disabled: !ok, textContent: text, isConnected: true });
      const bs = [mk("drv", true, "ดาวน์โหลด Excel พนักงานขับรถ"), mk("fac", false, "ยังส่งออกไม่ได้ — เคลียร์ 9 รายการก่อน")];
      globalThis.document = { querySelectorAll: (q) => (q === "button[data-pw-exp]" ? bs : []) };
      pwExportButtons("drv", bs[0]);
      const during = bs.map((b) => [b.disabled, b.textContent]);
      pwExportButtons(null);
      return { during, after: bs.map((b) => [b.disabled, b.textContent]) };
    })()""", {}, tmp_path)
    assert got["during"] == [[True, "กำลังเตรียมไฟล์…"], [True, "ยังส่งออกไม่ได้ — เคลียร์ 9 รายการก่อน"]]
    assert got["after"] == [[False, "ดาวน์โหลด Excel พนักงานขับรถ"], [True, "ยังส่งออกไม่ได้ — เคลียร์ 9 รายการก่อน"]]


def test_the_rule_form_keeps_every_box_on_one_line_and_one_height():
    """Owner, 28 Dec 2026 ("misalignment", แก้กติกาคิดเงินของคนนี้): ได้เบี้ยขยัน was pinned to the bottom of its row, so it dropped under
    the boxes whenever a neighbour had a hint under it, and the dropdowns were about 3 px shorter than the text boxes (the browser
    draws them so). A tick box sits on the boxes' line under an empty label line, and the form's boxes share one height."""
    css = (STATIC / "app.css").read_text(encoding="utf-8")
    rule = lambda sel: css.split("\n" + sel + " {", 1)[1].split("}", 1)[0]   # noqa: E731 -- the rule that starts a line with this selector
    tick = rule(".pw-rule-c")
    assert "align-self" not in tick and "grid-template-rows: auto 40px" in tick and "align-items: center" in tick
    assert 'content: "\\00a0"' in rule(".pw-rule-c::before")                 # the empty label line over the tick box
    assert "height: 40px" in rule('.pw-rule-f input[type="text"], .pw-rule-f select')
    # the form's fixed height stands: the shared dropdown rule below leaves it alone
    assert ".pw-rule-f select { min-height: 0; }" in css


def test_a_dropdown_is_as_tall_as_a_text_box_of_the_same_padding():
    """Owner, 28 Dec 2026 ("misalignment"): the browser ignores line-height on a <select>, so everywhere in the app a dropdown was about
    3 px shorter than the text box beside it. One shared rule gives it the text box's own sum (the 1.6 line + the padding + the border);
    a place whose boxes have another padding says so in --sel-pad, and a dropdown that stands with buttons or has a fixed height keeps
    its size (those rows were measured against their buttons)."""
    css = (STATIC / "app.css").read_text(encoding="utf-8")
    assert "\nselect { min-height: calc(1.6em + 2 * var(--sel-pad, 9px) + 2px); }\n" in css
    assert "line-height: 1.6;" in css.split("\nbody {", 1)[1].split("}", 1)[0]            # the line the sum stands on
    pads = {sel.strip(): pad for line in css.split("\n") if "{ --sel-pad:" in line
            for pad in [line.split("--sel-pad:")[1].split(";")[0].strip()] for sel in line.split("{")[0].split(",")}
    # each place's --sel-pad is the padding its own rule gives the text boxes beside the dropdown
    assert pads == {"table.lines select": "7px", ".ti-f select": "7px", ".ti-addrow select": "7px", ".acx-rv-line select": "5px", ".ti-editrow select": "5px",
                    ".ick-r select": "5px", ".ick-hr-f select": "5px", ".tst-bill select": "4px", ".ick-wk select": "4px", ".ick-adv.edit select": "4px"}
    keep = css.split("\n.dash-filters select, .pl-truck select,", 1)[1].split("{", 1)
    assert keep[1].startswith(" min-height: 0; }")
    for sel in (".acx-bar select", ".pw-tools select", ".odo-bar select", "select.cs-sel", ".mfields select", ".cf-ltable select", ".ti-editbox select", ".pw-rule-f select"):
        assert sel in ".dash-filters select, .pl-truck select," + keep[0], sel
    # the drivers' phone app has its own stylesheet and is not touched
    assert "app.css" not in (STATIC / "driver.html").read_text(encoding="utf-8")


def test_a_cut_from_the_scan_table_gets_a_line_of_its_own_under_the_days(tmp_path):
    """Owner, 29 Dec 2026: a ครึ่งวัน / ไม่จ่าย on แก่งคอย's scan table comes off the slip's days "on its own line on the pay page"."""
    text = "ใบลงเวลา 30 วัน − ตรวจสแกน 1.5 วัน = จ่าย 28.5 วัน · ครึ่งวัน 27/10 (หัก 0.5) · ไม่จ่าย 28/10 (หัก 1)"
    cell = {"state": "ok", "value": 28.5, "text": "28.5 วัน", "note": f"ตามใบลงเวลา ผลิต ที่ตรวจแล้ว (หน้า 3) · {text}",
            "cut": {"slip": 30, "off": 1.5, "paid": 28.5, "text": text, "items": [{"date": "2026-10-27", "decision": "half", "off": 0.5}]}}
    got = run("[pwCutLine(DATA.cell), pwCutLine({ state: 'ok', note: 'ตามใบลงเวลา' }), pwCutLine(null)]", {"cell": cell}, tmp_path)
    assert got == [{"label": "หักตามตรวจสแกน", "value": "−1.5 วัน", "text": text, "note": "ตามใบลงเวลา ผลิต ที่ตรวจแล้ว (หน้า 3)"}, None, None]
