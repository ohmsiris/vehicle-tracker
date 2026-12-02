"""static/documents.js, the draft form against saves and the AI drafting call in flight (review of docs-excel, 2 Dec 2026), run in Node with
the page's own functions and a stubbed server. Skipped when Node is not installed."""
import json
import os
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
const ctx = vm.createContext({ console, JSON, Date, Promise, Intl, Number, Math, Map, Set, Object, Array, String, RegExp, setTimeout });
ctx.globalThis = ctx;
vm.runInContext(`
  const el = () => ({});
  const $ = (id) => (id === "dcAiBtn" ? AIBTN : null);
  const AIBTN = { disabled: false, textContent: "" };
  const ERR = {};
  const showErr = (id, msg) => { ERR[id] = msg; };
  const confirm = () => true;
  const jsonOpts = (method, body) => ({ method, body });
  let API = null;                                           // the test's stub of the server
  const api = (url, opts) => API(url, opts);
`, ctx);
vm.runInContext(page, ctx, { filename: "documents.js" });
vm.runInContext(`renderDocForm = () => { FORMS++; }; renderDocPaper = () => {}; renderDocument = () => { FORMS++; }; var FORMS = 0;`, ctx);
Promise.resolve(vm.runInContext(test, ctx)).then((r) => process.stdout.write(JSON.stringify(r)), (e) => { console.error(e); process.exit(1); });
"""

SETUP = """
  const paper = (id, extra) => ({ id, doc_type: "letter", status: "draft", doc_date: "2026-12-02", subject: "เดิม", branch: "สระบุรี", with_signature: true,
                                  content: { to: "ผู้จัดการร้าน", body: "เนื้อหาเดิม" }, render: {}, ...extra });
  const deferred = () => { let resolve, reject; const p = new Promise((a, b) => { resolve = a; reject = b; }); return { p, resolve, reject }; };
  const tick = () => new Promise((r) => setTimeout(r, 0));
  dc.cur = paper("a");
  dc.draft = dcDraftOf(dc.cur);
"""


def run(test: str, tmp_path):
    files = []
    for name, text in (("test.js", "(async () => {" + SETUP + test + "})()"), ("runner.js", RUNNER)):
        p = tmp_path / name
        p.write_text(text, encoding="utf-8")
        files.append(p)
    out = subprocess.run([NODE, str(files[1]), str(STATIC / "documents.js"), str(files[0])],
                         capture_output=True, text=True, encoding="utf-8", env={**os.environ, "TZ": "Asia/Bangkok"}, timeout=30)
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout)


def test_typing_after_a_background_save_is_still_saved(tmp_path):
    """ดาวน์โหลด Excel / หัวกระดาษ / เงินกู้ save the draft quietly: the form keeps writing into the same draft, so the next save sends the fix."""
    got = run("""
      const form = dc.draft;                                  // the object the inputs on screen write into
      const sent = [];
      API = async (url, opts) => { sent.push(JSON.parse(JSON.stringify(opts.body))); return { ...paper("a"), ...opts.body, render: { letterhead: "kk" } }; };
      form.branch = "แก่งคอย";
      const ok = await saveDraft(true);
      form.content.body = "แก้คำผิดแล้ว";                      // typed after the save
      await saveDraft(true);
      return { ok, same: dc.draft === form, letterhead: dc.cur.render.letterhead, body: sent[1].content.body, branch: sent[1].branch,
               shown: dcCurrent().content.body };
    """, tmp_path)
    assert got == {"ok": True, "same": True, "letterhead": "kk", "body": "แก้คำผิดแล้ว", "branch": "แก่งคอย", "shown": "แก้คำผิดแล้ว"}


def test_a_save_that_comes_back_after_another_paper_opened_does_not_cover_it(tmp_path):
    got = run("""
      const slow = deferred();
      API = () => slow.p;
      const saving = saveDraft(true);
      dc.cur = paper("b", { subject: "อีกฉบับ" });
      dc.draft = dcDraftOf(dc.cur);
      slow.resolve(paper("a"));
      return { ok: await saving, cur: dc.cur.id };
    """, tmp_path)
    assert got == {"ok": False, "cur": "b"}


def test_the_ai_answer_lands_in_the_draft_even_after_a_save_meanwhile(tmp_path):
    """The old code dropped the answer when the draft object changed (บันทึกร่าง while Claude wrote) and left the button "กำลังร่าง…" for good."""
    got = run("""
      const ai = deferred();
      API = (url, opts) => (url === "/api/documents/ai-draft" ? ai.p : Promise.resolve({ ...paper("a"), ...opts.body }));
      dc.aiNote = "แจ้งปรับราคา";
      const drafting = aiDraft();
      const busyText = AIBTN.textContent, busy = !!dc.aiBusy;
      await saveDraft(false);                                 // บันทึกร่าง: a new draft object and a redrawn form
      const after = dc.draft;
      ai.resolve({ subject: "แจ้งปรับราคาน้ำแข็ง", to: "ผู้จัดการร้านตัวอย่าง", attachments: "", body: "ตามที่..." });
      await drafting;
      return { busy, busyText, free: dc.aiBusy, subject: after.subject, body: after.content.body, to: after.content.to };
    """, tmp_path)
    assert got == {"busy": True, "busyText": "กำลังร่าง…", "free": 0, "subject": "แจ้งปรับราคาน้ำแข็ง", "body": "ตามที่...", "to": "ผู้จัดการร้านตัวอย่าง"}


def test_the_ai_button_is_never_left_busy(tmp_path):
    got = run("""
      const out = {};
      // 1. another paper opened while Claude writes: the answer goes nowhere, and the new paper's button works
      let ai = deferred();
      API = () => ai.p;
      dc.aiNote = "x";
      let drafting = aiDraft();
      dc.cur = paper("b", { subject: "", content: { body: "" } });
      dc.draft = dcDraftOf(dc.cur);
      dc.aiBusy = 0;                                          // what openDocument does
      ai.resolve({ subject: "ไม่ควรมา", body: "ไม่ควรมา" });
      await drafting;
      out.other = [dc.aiBusy, dc.draft.subject];
      // 2. the server says no: the error is shown and the button is back
      ai = deferred();
      drafting = aiDraft();
      ai.reject(Object.assign(new Error("AI ตอบไม่เป็นรูปแบบที่อ่านได้"), { status: 422 }));
      await drafting;
      out.error = [dc.aiBusy, AIBTN.disabled, AIBTN.textContent, ERR.dcAiError];
      // 3. issued meanwhile (no draft any more): nothing written, not busy
      ai = deferred();
      drafting = aiDraft();
      const issued = dc.draft;
      dc.draft = null;
      ai.resolve({ subject: "ไม่ควรมา", body: "ไม่ควรมา" });
      await drafting;
      out.issued = [dc.aiBusy, issued.subject];
      return out;
    """, tmp_path)
    assert got == {"other": [0, ""], "error": [0, False, "ให้ AI ร่างเรื่องและเนื้อหา", "AI ตอบไม่เป็นรูปแบบที่อ่านได้"], "issued": [0, ""]}
