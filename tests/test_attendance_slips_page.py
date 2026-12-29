"""static/attendance_slips.js (the ใบลงเวลา tab of เวลาทำงาน): its pure helpers, run in Node with the page's globals stubbed.

Skipped when Node is not installed. Each test sends a small script that runs after the page script in the same context and prints JSON.
"""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

STATIC = Path(__file__).resolve().parent.parent / "static"
NODE = shutil.which("node")
pytestmark = pytest.mark.skipif(NODE is None, reason="Node is not installed")

# a DOM just big enough for atsDraw: el() builds plain objects, the tab keeps what replaceChildren was given
PRELUDE = r"""
function el(tag, attrs, ...kids) {
  const n = { tag, attrs: attrs || {}, kids: [], open: false, append(...k) { this.kids.push(...k); }, replaceChildren(...k) { this.kids = k; } };
  n.kids.push(...kids);
  return n;
}
const box = { hidden: false, given: null, replaceChildren(...k) { this.given = k; }, scrollIntoView() {} };
function $(id) { return id === "atSlips" ? box : { hidden: false }; }
const at = { data: { month: "2026-12", slip: null } };
const state = { token: "t" };
function hrPinValue() { return ""; }
const text = (n) => (n == null ? "" : typeof n === "string" ? n : [n.attrs && n.attrs.text || "", ...(n.kids || []).map(text)].join(" "));
"""

RUNNER = r"""
const vm = require("vm"), fs = require("fs");
const [prelude, page, test] = process.argv.slice(2).map((p) => fs.readFileSync(p, "utf8"));
const ctx = vm.createContext({ console, JSON, Date, Promise, setTimeout, clearTimeout, Intl, Number, Math, Map, Set, Object, Array, String, RegExp, URL });
vm.runInContext(prelude, ctx);
vm.runInContext(page, ctx, { filename: "attendance_slips.js" });
Promise.resolve(vm.runInContext(test, ctx)).then((v) => process.stdout.write(JSON.stringify(v)));
"""


def run(test: str, tmp_path):
    files = []
    for name, body in (("prelude.js", PRELUDE), ("test.js", test), ("runner.js", RUNNER)):
        p = tmp_path / name
        p.write_text(body, encoding="utf-8")
        files.append(p)
    out = subprocess.run([NODE, str(files[2]), str(files[0]), str(STATIC / "attendance_slips.js"), str(files[1])],
                         capture_output=True, text=True, encoding="utf-8", timeout=30)
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout)


SHEET = """{ id: 1, status: "draft", period_text: "รอบ 26 พฤศจิกายน ถึง 25 ธันวาคม พ.ศ. 2569", roll: { text: "ได้ใบลงเวลา 0 จาก 29 คน" },
  counts: { slips: 0, checked: 0, left: 0, ready: 0 }, slips: [], read: null }"""
SLIP = """{ id: 5, page: 1, pos: 0, state: "read", match: "code", employee_id: "e5", code: "SB-KK060", name: "สรินทร์", variant: "shift12",
  problems: [], checkable: true, days: [], sum: {} }"""


def test_the_tab_never_prints_the_word_null(tmp_path):
    """Owner, 28 Dec 2026: a bare "null" stood under the card's head (an empty message handed to replaceChildren)."""
    got = run(f"""(() => {{
      ats_.branch = "แก่งคอย"; ats_.month = "2026-12"; ats_.sheet = {SHEET}; ats_.said = "";
      atsDraw();
      const empty = box.given.slice();
      ats_.sheet = {{ ...{SHEET}, counts: {{ slips: 1, checked: 0, left: 1, ready: 1 }}, slips: [{SLIP}] }};
      atsDraw();
      const bad = (k) => k === null || k === undefined;
      return [empty.some(bad), empty.length, box.given.some(bad), box.given.length];
    }})()""", tmp_path)
    assert got == [False, 1, False, 2]          # no slip yet: the head alone; with slips: the head and the list beside one slip


def test_another_tab_draws_nothing(tmp_path):
    """The ใบลงเวลา tab is not shown: nothing is built (a slip's photo is not fetched for a tab nobody sees)."""
    got = run(f"""(() => {{
      ats_.branch = "แก่งคอย"; ats_.month = "2026-12"; ats_.sheet = {SHEET};
      at.tab = "scan"; atsDraw();
      const hidden = box.given;
      at.tab = "slips"; atsDraw();
      return [hidden, box.given.length];
    }})()""", tmp_path)
    assert got == [None, 1]


def test_the_page_branch_switch_moves_the_slips_too(tmp_path):
    """Owner, 29 Dec 2026: "why ... when we already have the change branch button above" -- one switch, and the slips follow it."""
    got = run(f"""(() => {{
      ats_.branch = "สระบุรี"; ats_.month = "2026-12"; ats_.sheet = {SHEET}; ats_.open = 7;
      atsFollow("แก่งคอย");
      const moved = [ats_.branch, ats_.month, ats_.sheet, ats_.open];
      ats_.month = "2026-12"; ats_.sheet = {SHEET};
      atsFollow("แก่งคอย");                                  // the same branch again: nothing is thrown away
      atsFollow("ลพบุรี");                                   // a branch with no slips sheet: it stays where it was
      return [moved, ats_.branch, ats_.month];
    }})()""", tmp_path)
    assert got == [["แก่งคอย", None, None, None], "แก่งคอย", "2026-12"]


def test_slips_are_grouped_by_what_each_needs(tmp_path):
    got = run("""(() => {
      const s = (id, page, more) => ({ id, page, pos: 0, state: "read", match: "code", employee_id: "e" + id, problems: [], ...more });
      const slips = [
        s(1, 5, {}), s(2, 4, { problems: ["ช่องที่ต้องตรวจ 2 ช่อง"] }), s(3, 3, { match: "name" }), s(4, 2, { state: "clash" }),
        s(5, 1, { state: "held" }), s(6, 9, { match: "none", employee_id: null }), s(7, 8, { state: "checked" }), s(8, 7, { state: "twin" }),
        s(9, 6, { state: "replaced" }), s(10, 1, { problems: ["x"], pos: 1 }), s(11, 1, { problems: ["x"] }),
      ];
      const order = atsOrder(slips, false), all = atsOrder(slips, true);
      return { groups: slips.map(atsGroupOf), order: order.map((o) => o.x.id), all: all.map((o) => o.x.id),
        shown: [atsPickShown(order, 7).x.id, atsPickShown(order, 99).x.id, atsPickShown(atsOrder([slips[6]], false), null).x.id, atsPickShown([], 1)],
        next: [atsNextWait(order, 6), atsNextWait(order, 1), atsNextWait(order, 7), atsNextWait(atsOrder([slips[0], slips[6]], false), 1)] };
    })()""", tmp_path)
    assert got["groups"] == ["ready", "fix", "name", "clash", "held", "who", "done", "gone", "gone", "fix", "fix"]
    # who, held, clash, name, fix (as they lie in the scan: page, then place on the page), ready, done -- the set-aside ones only when asked
    assert got["order"] == [6, 5, 4, 3, 11, 10, 2, 1, 7]
    assert got["all"] == [6, 5, 4, 3, 11, 10, 2, 1, 7, 9, 8]
    # the one picked while it is listed; else the first that waits; a list of checked ones still shows one; no slip, nothing
    assert got["shown"] == [7, 6, 7, None]
    # after a slip is checked the next waiting one opens: on down the list, round the end past the checked ones, none when it was the last
    assert got["next"] == [5, 6, 6, None]


def test_a_row_says_in_few_words_what_the_slip_needs(tmp_path):
    got = run("""(() => {
      const o = (g, x) => atsRowNote({ g, x });
      return [
        o("who", { problems: ["ไม่รู้ว่าเป็นใคร: ไม่มีรหัส", "ช่องที่ต้องตรวจ 4 ช่อง"] }),
        o("fix", { problems: ["ช่องที่ต้องตรวจ 2 ช่อง"] }),
        o("ready", { problems: [] }),
        o("done", { sum: { total_days: { value: "30" }, total_ot_box: { value: "71" } } }),
        o("done", { sum: {} }),
        o("gone", { state: "twin" }) !== "",
      ];
    })()""", tmp_path)
    assert got == ["ไม่มีรหัส · 4 ช่อง", "2 ช่อง", "ไม่มีอะไรค้าง", "30 วัน · OT 71", "— วัน", True]


def test_the_cells_to_look_at_come_with_what_the_two_reads_gave(tmp_path):
    """One press settles a cell the two reads disagree on: each clean read is a button, a messy read is not offered."""
    got = run("""(() => atsAskList({ variant: "shift12", days: [
      { day: "2026-12-04", status: "ok", open: ["ot"], cells: { ot: { a: "3", b: "4", why: "อ่านสองครั้งไม่ตรงกัน" } } },
      { day: "2026-12-05", status: "unread", open: ["d_in"], cells: {} },
      { day: "2026-12-06", status: "ok", open: ["d_out", "remark", "ot"], cells: { d_out: { a: "20:00", b: "2O:00" }, remark: { a: "ลา", b: "สา" }, ot: { a: 3, b: "3" } } },
      { day: "2026-12-07", status: "ok", open: [], cells: {} },
    ] }).map((q) => [q.day.slice(8), q.field, q.why, q.reads]))()""", tmp_path)
    assert got == [
        ["04", "ot", "อ่านสองครั้งไม่ตรงกัน", ["3", "4"]],
        ["06", "d_out", "ไม่ชัด", ["20:00"]],           # "2O:00" is not a time: only the clean read is offered
        ["06", "remark", "ไม่ชัด", []],                 # words are typed, never pressed
        ["06", "ot", "ไม่ชัด", ["3"]],                  # the same value twice is one button
    ]


def test_the_head_says_in_plain_words_where_the_slips_stand(tmp_path):
    got = run(f"""(() => {{
      const sh = (more) => ({{ ...{SHEET}, ...more }});
      const c = (slips, checked, left, ready) => ({{ slips, checked, left, ready }});
      return [
        atsStatusOf(null),
        atsStatusOf(sh({{ read: {{ state: "reading", done: 3, total: 15 }} }})),
        atsStatusOf(sh({{ read: {{ state: "reading" }} }})),
        atsStatusOf(sh({{ read: {{ state: "error", error: "x" }} }})),
        atsStatusOf(sh({{}})),
        atsStatusOf(sh({{ read: {{ state: "done", retry: [] }}, counts: c(30, 0, 30, 26) }})),
        atsStatusOf(sh({{ read: {{ state: "done", retry: [4] }}, counts: c(28, 0, 28, 28) }})),
        atsStatusOf(sh({{ read: {{ state: "done", retry: [] }}, counts: c(30, 30, 0, 0) }})),
        atsStatusOf(sh({{ status: "checked", read: {{ state: "done" }}, counts: c(30, 30, 0, 0) }})),
      ];
    }})()""", tmp_path)
    assert got == [
        None,
        {"text": "กำลังอ่านใบลงเวลา 3 จาก 15 หน้า — ยังตรวจไม่ได้", "tone": "shop"},
        {"text": "กำลังอ่านใบลงเวลา — ยังตรวจไม่ได้", "tone": "shop"},
        {"text": "อ่านไม่สำเร็จ — กด อ่านใหม่", "tone": "urgent"},
        {"text": "ยังไม่มีใบลงเวลา — กด + รูป / สแกนใบลงเวลา", "tone": ""},
        {"text": "อ่านแล้ว รอตรวจ 30 ใบ (ต้องแก้ 4)", "tone": "warn"},
        {"text": "อ่านไม่ได้ 1 หน้า — กด อ่านใหม่ · รอตรวจ 28 ใบ", "tone": "urgent"},
        {"text": "ตรวจทุกใบแล้ว — กด ตรวจใบลงเวลาครบ", "tone": "warn"},
        {"text": "ตรวจครบแล้ว", "tone": "ok"},
    ]


def test_the_head_shows_that_status(tmp_path):
    got = run(f"""(() => {{
      ats_.branch = "แก่งคอย"; ats_.month = "2026-12";
      ats_.sheet = {{ ...{SHEET}, read: {{ state: "reading", done: 3, total: 15 }} }};
      atsDraw();
      return text(box.given[0]);
    }})()""", tmp_path)
    assert "กำลังอ่านใบลงเวลา 3 จาก 15 หน้า" in got and "ยังตรวจไม่ครบ" not in got


MARKS = """{ on: true, confirmed: false, box: 18, count: 18, off: 12, same: true, days: [
  { day: 26, date: "2026-11-26", mark: null, proposed: "work", why: "" }, { day: 29, date: "2026-11-29", mark: null, proposed: "off", why: "ในรูปวงหรือขีดหยุดไว้" },
  { day: 1, date: "2026-12-01", mark: null, proposed: "work", why: "" }] }"""


def test_a_slip_marked_on_the_dates_is_one_press_a_date(tmp_path):
    """Owner, 29 Dec 2026: "they mark it there. on the date ... is there a tick or smth that will make my life easier"."""
    got = run(f"""(() => {{
      const m = {MARKS};
      const first = atsMarksOf(m, {{}});
      const flipped = atsMarksOf(m, {{ 1: "off" }});
      const saved = atsMarksOf({{ ...m, confirmed: true, box: null, days: m.days.map((d) => ({{ ...d, mark: d.proposed }})) }}, {{}});
      return [first.days.map((d) => d.now), first.count, first.off, first.words, first.ready, first.send,
              flipped.count, flipped.words, flipped.ready, saved.words, saved.ready];
    }})()""", tmp_path)
    assert got == [["work", "off", "work"], 2, 1, "มา 2 วัน · หยุด 1 วัน · ช่องสรุปในใบ 18 วัน — ไม่ตรง", True, {"1": "work", "26": "work", "29": "off"},
                   1, "มา 1 วัน · หยุด 2 วัน · ช่องสรุปในใบ 18 วัน — ไม่ตรง", True,
                   "มา 2 วัน · หยุด 1 วัน · ช่องสรุปในใบว่างหรืออ่านไม่ได้", False]


def test_the_marks_slip_is_drawn_as_date_buttons_not_as_a_table_of_times(tmp_path):
    got = run(f"""(() => {{
      const x = {{ id: 23, state: "read", marks: {MARKS}, days: [], sum: {{ bonus: {{ value: true, sure: true }} }}, problems: [] }};
      const block = atsMarks(x);
      const sums = text(atsSums(x));
      return [text(block).includes("มา 2 วัน · หยุด 1 วัน"), text(block).includes("ยืนยันวันตามนี้"), text(block).includes("มาทุกวัน"), sums.includes("เบี้ยขยัน")];
    }})()""", tmp_path)
    assert got == [True, True, True, True]
