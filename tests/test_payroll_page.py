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
process.stdout.write(JSON.stringify(vm.runInContext(fs.readFileSync(test, "utf8"), ctx)));
"""
PAGES = ("payroll.js", "loans.js", "documents.js", "attendance.js", "employees.js", "inboxcheck.js")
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
    for needle in ('"คืนในงวดนี้"', '"คืนแล้ว"', 'btn("ยกเลิก", null)', 'c.key === "refund" ? pwRefundEl(p) : null', 'num("savings_amount", "หักสะสม (บาท/เดือน)"',
                   'num("savings_cap", "หักสะสมจนครบ (บาท)"', 'name: "truck_days"', '"ไม่มีวันออกรถ"', "วันออกรถ (${pwN(r.rate2)}) งวดนี้"):
        assert needle in js, needle
