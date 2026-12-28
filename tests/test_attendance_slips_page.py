"""static/attendance_slips.js (the ใบลงเวลา card on เวลาทำงาน): its pure helpers, run in Node with the page's globals stubbed.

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

# a DOM just big enough for atsDraw: el() builds plain objects, the card keeps what replaceChildren was given
PRELUDE = r"""
function el(tag, attrs, ...kids) {
  const n = { tag, attrs: attrs || {}, kids: [], open: false, append(...k) { this.kids.push(...k); } };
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


def test_the_card_never_prints_the_word_null(tmp_path):
    """Owner, 28 Dec 2026: a bare "null" stood under the card's head (an empty message handed to replaceChildren)."""
    got = run(f"""(() => {{
      ats_.branch = "แก่งคอย"; ats_.month = "2026-12"; ats_.sheet = {SHEET}; ats_.said = "";
      atsDraw();
      return [box.given.some((k) => k === null || k === undefined), box.given.length > 2];
    }})()""", tmp_path)
    assert got == [False, True]


def test_the_checking_part_opens_once_the_sheet_is_there(tmp_path):
    """It stayed folded: the card is drawn once before its sheet arrives, and "closed" was decided on that empty draw."""
    got = run(f"""(() => {{
      const open = () => box.given.find((k) => k && k.tag === "details").open;
      ats_.branch = "แก่งคอย"; ats_.month = "2026-12"; ats_.sheet = null; ats_.clerk = null;
      atsDraw();                                             // the switch to แก่งคอย: nothing loaded yet
      const before = open();
      ats_.sheet = {SHEET};
      atsDraw();
      const after = open();
      ats_.clerk = null; ats_.sheet = {{ ...{SHEET}, status: "checked" }};
      atsDraw();
      const checked = open();
      atsWant("แก่งคอย");                                    // sent here from the pay page or the drop box: the part to work in is open
      atsDraw();
      return [before, after, checked, open()];
    }})()""", tmp_path)
    assert got == [False, True, False, True]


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
        {"text": "อ่านไม่สำเร็จ — กด อ่านใหม่ ด้านล่าง", "tone": "urgent"},
        {"text": "ยังไม่มีใบลงเวลา — อัปโหลดด้านล่าง", "tone": ""},
        {"text": "อ่านแล้ว รอตรวจ 30 ใบ (ต้องแก้ 4)", "tone": "warn"},
        {"text": "อ่านไม่ได้ 1 หน้า — กด อ่านใหม่ ด้านล่าง · รอตรวจ 28 ใบ", "tone": "urgent"},
        {"text": "ตรวจทุกใบแล้ว — กด ตรวจใบลงเวลาครบ", "tone": "warn"},
        {"text": "ตรวจครบแล้ว", "tone": "ok"},
    ]


def test_the_head_shows_that_status(tmp_path):
    got = run(f"""(() => {{
      ats_.branch = "แก่งคอย"; ats_.month = "2026-12"; ats_.clerk = null;
      ats_.sheet = {{ ...{SHEET}, read: {{ state: "reading", done: 3, total: 15 }} }};
      atsDraw();
      return text(box.given[0]);
    }})()""", tmp_path)
    assert "กำลังอ่านใบลงเวลา 3 จาก 15 หน้า" in got and "ยังตรวจไม่ครบ" not in got
