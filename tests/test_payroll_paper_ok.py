"""ได้รับจริง under เบิกล่วงหน้า on the pay page (owner, 29 Dec 2026, SB-PD053): static/payroll.js pwPaperEl. Fakes only."""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
NODE = shutil.which("node")


@pytest.mark.skipif(NODE is None, reason="Node is not installed")
def test_the_press_is_offered_only_on_a_difference_and_sends_both_figures():
    js = (ROOT / "static" / "payroll.js").read_text(encoding="utf-8")
    fn = js[js.index("function pwPaperEl(p) {"):]
    fn = fn[:fn.index("\n}\n") + 2]
    code = """
      const sent = []; let can = true;
      const pw_ = { data: { month: "2026-12" }, people: new Set(), focus: null }, pwCanEdit = () => can, fill = () => {}, pwLoad = async () => {};
      const pwBaht = (v) => Number(v).toLocaleString("en-US", { minimumFractionDigits: 2 });
      const jsonOpts = (method, body) => ({ method, body }), api = async (url, o) => { sent.push([url, o.method, o.body]); };
      const el = (tag, attrs, ...kids) => ({ tag, attrs: attrs || {}, kids });
      """ + fn + """
      const p = (paper) => ({ id: "x", cells: { advance: { paper } } }), btn = (q) => pwPaperEl(q) && pwPaperEl(q).kids[0];
      (async () => {
        const a = btn(p({ row: 39, amount: 1500, paper: 0, ok: false })), b = btn(p({ row: 39, amount: 1500, paper: 0, ok: true })), c = btn(p({ row: 4, amount: 0, paper: 3000, ok: false }));
        await a.attrs.onclick(); await b.attrs.onclick();
        const none = [btn(p(undefined)), btn({ id: "x", cells: {} })]; can = false; none.push(btn(p({ row: 39, amount: 1500, paper: 0, ok: false })));
        console.log(JSON.stringify({ say: [a, b, c].map((x) => x.attrs.text), sent, none }));
      })();"""
    got = json.loads(subprocess.run([NODE, "-e", code], capture_output=True, text=True, encoding="utf-8", check=True).stdout)
    assert got["say"] == ["ได้รับจริง 1,500.00", "ยกเลิก", "ไม่ได้เบิกจริง"] and got["none"] == [None, None, None]
    assert got["sent"] == [["/api/advances/rows/39", "PATCH", {"paper_ok": {"amount": 1500, "paper": 0}}], ["/api/advances/rows/39", "PATCH", {"paper_ok": None}]]
