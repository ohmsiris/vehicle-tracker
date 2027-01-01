"""static/taxinv.js, the list's print box (owner, 25 Dec 2026): a monthly customer's ใบวางบิล (หนองโดน, โรงหมู) can be ticked and downloaded
from the list like a per-bill customer's bill. The pure helpers, run in Node. Skipped when Node is not installed; never the live database."""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

STATIC = Path(__file__).resolve().parent.parent / "static"
NODE = shutil.which("node")
pytestmark = pytest.mark.skipif(NODE is None, reason="Node is not installed")

RUNNER = r"""
const vm = require("vm"), fs = require("fs");
const [page, test] = process.argv.slice(2).map((p) => fs.readFileSync(p, "utf8"));
const ctx = vm.createContext({ console, JSON, Date, Promise, Intl, Number, Math, Map, Set, Object, Array, String, RegExp });
ctx.globalThis = ctx;
vm.runInContext(page, ctx, { filename: "taxinv.js" });
process.stdout.write(JSON.stringify(vm.runInContext(test, ctx)));
"""

DATA = {"templates": {"06": {"bill": False, "monthly": True}, "P": {"bill": True, "monthly": False}}, "monthly_ids": [7024],
        "rows": [{"id": 7024, "kind": "invoice", "doc_no": "SRI-2569-0612035", "doc_date": "2026-12-31", "month": "2026-12", "customer_code": "06", "kg": 4790, "price": 0.53},
                 {"id": 359, "kind": "invoice", "doc_no": "SRI-2569-0610034", "doc_date": None, "month": "2026-10", "customer_code": "06", "kg": 58440, "price": 0.53},
                 {"id": 12, "kind": "invoice", "doc_no": "SRI-2569-12001", "doc_date": "2026-12-01", "month": "2026-12", "customer_code": "P", "kg": 7000, "price": 0.51},
                 {"id": 13, "kind": "credit_note", "doc_no": "CN2569/012", "doc_date": "2026-12-31", "month": "2026-12", "customer_code": "06", "kg": None, "price": None}]}


def run(test: str, tmp_path):
    files = []
    for name, text in (("runner.js", RUNNER), ("test.js", test)):
        f = tmp_path / name
        f.write_text(text, encoding="utf8")
        files.append(str(f))
    out = subprocess.run([NODE, files[0], str(STATIC / "taxinv.js"), files[1]], capture_output=True, text=True, timeout=60)
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout)


def test_a_monthly_bill_made_from_deliveries_has_a_print_box(tmp_path):
    got = run(f"ti_.data = {json.dumps(DATA)}; ti_.data.rows.map((r) => [r.id, !!tiCanPick(r), tiPrintUrls([r])])", tmp_path)
    assert got == [[7024, True, [["/api/tax-invoices/monthly/7024/file.xlsx", "ใบวางบิล"]]],        # หนองโดน's December ใบวางบิล: its own file
                   [359, False, []],                                                             # typed in the old sheet: no deliveries, nothing to print
                   [12, True, [["/api/tax-invoices/bills.xlsx?ids=12", "บิล"]]],                    # a per-bill customer: as before
                   [13, False, []]]                                                              # a credit note: never


def test_the_files_for_what_is_ticked(tmp_path):
    got = run(f"""ti_.data = {json.dumps(DATA)};
      const two = [{{ ...ti_.data.rows[2] }}, {{ ...ti_.data.rows[2], id: 14 }}];
      ti_.data.monthly_ids.push(7025);
      [tiPrintUrls(two), tiPrintUrls([ti_.data.rows[0], {{ ...ti_.data.rows[0], id: 7025 }}])]""", tmp_path)
    assert got[0] == [["/api/tax-invoices/bills.xlsx?ids=12,14", "บิล"]]                           # per-bill: one file, a page each
    assert got[1] == [["/api/tax-invoices/monthly/7024/file.xlsx", "ใบวางบิล"], ["/api/tax-invoices/monthly/7025/file.xlsx", "ใบวางบิล"]]


# ---- the lines under a ใบวางบิล and โรงหมู's ใบกำกับภาษี (owner, 1 Jan 2027) ----

def test_a_monthly_bill_with_a_tax_invoice_form_has_its_second_file(tmp_path):
    data = {**DATA, "templates": {**DATA["templates"], "10": {"bill": False, "monthly": True, "tax": True}}, "monthly_ids": [7024, 7129], "monthly_lines": {"7129": 27},
            "customers": [{"code": "10", "name": "CPF โรงหมู"}],
            "rows": DATA["rows"] + [{"id": 7129, "kind": "invoice", "doc_no": "SRI-2569-1012012", "doc_date": "2026-12-31", "month": "2026-12", "customer_code": "10", "kg": 308000, "price": 0.65}]}
    got = run(f"""ti_.data = {json.dumps(data)};
      const pig = ti_.data.rows[4], nongdon = ti_.data.rows[0];
      const before = tiLineCount(pig);
      ti_.lines[7129] = [{{ id: 1 }}, {{ id: 2 }}];
      [tiHasTaxDoc(pig), tiTaxUrl(pig), tiTaxName(pig), tiHasTaxDoc(nongdon), tiHasTaxDoc(ti_.data.rows[2]), before, tiLineCount(pig), tiLineCount(nongdon), tiPrintUrls([pig])]""", tmp_path)
    assert got[:3] == [True, "/api/tax-invoices/monthly/7129/tax.xlsx", "ใบกำกับภาษี CPF โรงหมู 2026-12.xlsx"]
    assert got[3:5] == [False, False]                                  # หนองโดน has no such form; a per-bill customer's bill IS its tax invoice
    assert got[5:8] == [27, 2, 0]                                      # the count on the button: the view's, then the loaded lines'
    assert got[8] == [["/api/tax-invoices/monthly/7129/file.xlsx", "ใบวางบิล"]]          # ดาวน์โหลดเพื่อพิมพ์ still gives the ใบวางบิล


# ---- the owner's log of changes (1 Jan 2027) ----

def test_the_log_says_what_changed_in_plain_words(tmp_path):
    rows = [{"at": "2027-01-01T09:19:05+00:00", "action": "line_delete", "doc_no": "SRI-2569-1012012", "line_day": "2026-12-06", "line_note": "4790/239491",
             "old": {"day": "2026-12-06", "bags": 600, "kg": 12000, "price": 0.65, "amount": 7800}},
            {"at": "2026-12-31T17:30:00+00:00", "action": "line_edit", "doc_no": "SRI-2569-1012012", "line_day": "2026-12-07", "line_note": "4790/239492",
             "old": {"bags": 600, "kg": 12000, "amount": 7800}, "new": {"bags": 500, "kg": 10000, "amount": 6500}},
            {"at": "2027-01-01T09:18:00+00:00", "action": "bill_cancel", "doc_no": "SRI-2569-1012012", "old": {"doc_no": "SRI-2569-1012012", "kg": 308000, "amount": 200200, "total": 214214, "lines": 27}},
            {"at": "2027-01-01T09:34:00+00:00", "action": "doc_edit", "doc_no": "SRI-2569-1012011", "old": {"doc_no": "SRI-2569-1012011", "doc_date": "2026-12-31"}, "new": {"doc_no": "SRI-2569-1012012", "doc_date": "2026-12-30"}}]
    got = run(f"""ti_.data = {json.dumps({**DATA, "customers": []})};
      const elN = (x, d = 0) => Number(x).toLocaleString("th-TH", {{ minimumFractionDigits: d, maximumFractionDigits: d }});     // static/elec.js
      const rows = {json.dumps(rows)};
      [rows.map(tiLogDetail), rows.map(tiLogWhat), rows.map((r) => tiLogTime(r.at)), tiLog()]""", tmp_path)
    assert got[0] == ["กระสอบ 600 · น้ำหนัก 12,000 · ราคา 0.65 · ก่อน VAT 7,800.00",                     # a deleted line: what it was
                      "กระสอบ 600 → 500 · น้ำหนัก 12,000 → 10,000 · ก่อน VAT 7,800.00 → 6,500.00",        # an edit: old → new
                      "รายการส่งของ 27 · น้ำหนัก 308,000 · ก่อน VAT 200,200.00 · สุทธิ 214,214.00",
                      "เลขที่ SRI-2569-1012011 → SRI-2569-1012012 · วันที่ 31/12/2569 → 30/12/2569"]
    assert got[1][0] == "SRI-2569-1012012 · 06/12/2569 · 4790/239491" and got[1][2] == "SRI-2569-1012012"
    assert got[2] == ["01/01/2570 16:19", "01/01/2570 00:30", "01/01/2570 16:18", "01/01/2570 16:34"]    # Bangkok time, พ.ศ.
    assert got[3] is None                                              # no signed-in owner: the card is not drawn at all
