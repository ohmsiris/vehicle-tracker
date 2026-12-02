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
  const el = (tag, props, ...kids) => ({ tag, props: props || {}, kids: kids.filter((k) => k != null), addEventListener() {} });   // a tree the tests can read
  const $ = (id) => (id === "dcAiBtn" ? AIBTN : null);
  const AIBTN = { disabled: false, textContent: "" };
  const ERR = {};
  const showErr = (id, msg) => { ERR[id] = msg; };
  const confirm = () => true;
  const jsonOpts = (method, body) => ({ method, body });
  let API = null;                                           // the test's stub of the server
  const api = (url, opts) => API(url, opts);
  const HASHES = [];
  const goHash = (h) => { HASHES.push(h); };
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


# ------------------------------------------------------------------ the AI says which paper it should be (owner, 2 Dec 2026)
SAO = {"id": "44444444-4444-4444-4444-444444444444", "code": "SB-FR009", "display_name": "นางเสาวคนธ์ วังกิ่ง", "branch": "สระบุรี", "left": False}
MEMO_OUT = {"kind": "memo", "employee_code": "SB-FR009", "employee": SAO, "subject": "ขอปรับขึ้นค่าแรงรายวัน นางเสาวคนธ์ วังกิ่ง (SB-FR009)", "to": "",
            "attachments": "", "body": "1. นางเสาวคนธ์ วังกิ่ง (SB-FR009) จากอัตรา 350.00 บาท/วัน เป็น 450.00 บาท/วัน",
            "assumptions": ["ให้มีผล 26 ธันวาคม 2569 (ต้นงวดเงินเดือนถัดไป)", "อ่าน “เงินเดือน 450 บาท” เป็นค่าแรงรายวัน"]}


def test_which_paper_the_answer_belongs_to(tmp_path):
    got = run(f"""
      const out = {json.dumps(MEMO_OUT, ensure_ascii=False)};
      const letter = paper("a"), memoOfHer = {{ ...paper("m"), doc_type: "memo", employee_id: out.employee.id }}, memoOfOther = {{ ...memoOfHer, employee_id: "x" }};
      return {{
        letterToMemo: dcAiSwitch(letter, out),
        sameMemo: dcAiSwitch(memoOfHer, out),
        otherMemo: dcAiSwitch(memoOfOther, out).label,
        nobody: dcAiSwitch(letter, {{ ...out, employee: null }}).hint,
        memoNobody: dcAiSwitch(memoOfOther, {{ ...out, employee: null }}),
        announce: dcAiSwitch(letter, {{ ...out, kind: "announcement", employee: null }}).label,
        oldAnswer: dcAiSwitch(letter, {{ subject: "ก", body: "ข" }}),
        warning: dcAiSwitch(memoOfHer, {{ ...out, kind: "warning" }}).label,
      }};
    """, tmp_path)
    assert got["letterToMemo"] == {"kind": "memo", "employee": SAO, "label": "เปลี่ยนเป็นบันทึกข้อความของ นางเสาวคนธ์ วังกิ่ง (SB-FR009)"}
    assert got["sameMemo"] is None and got["memoNobody"] is None and got["oldAnswer"] is None            # these go into the form as before
    assert got["otherMemo"] == "เปลี่ยนเป็นบันทึกข้อความของ นางเสาวคนธ์ วังกิ่ง (SB-FR009)"
    assert got["nobody"].startswith("AI เห็นว่าเรื่องนี้ควรเป็นบันทึกข้อความ แต่ไม่รู้ว่าเป็นพนักงานคนไหน")
    assert got["announce"] == "เปลี่ยนเป็นประกาศ" and got["warning"] == "เปลี่ยนเป็นหนังสือเตือนของ นางเสาวคนธ์ วังกิ่ง (SB-FR009)"


def test_the_owners_note_on_an_empty_letter_becomes_her_memo(tmp_path):
    """The letter is left alone while the answer is shown; the switch makes a DRAFT memo with the AI's words (nothing issued), removes the
    never-touched empty letter, and opens the memo with the assumptions still shown."""
    got = run(f"""
      const out = {json.dumps(MEMO_OUT, ensure_ascii=False)};
      dc.cur = paper("e", {{ subject: "", content: {{ to: "", attachments: "", body: "" }} }});
      dc.draft = dcDraftOf(dc.cur);
      const calls = [];
      API = async (url, opts) => {{
        calls.push([opts && opts.method || "GET", url, opts && opts.body ? JSON.parse(JSON.stringify(opts.body)) : null]);
        if (url === "/api/documents/ai-draft") return out;
        if (url === "/api/documents") return {{ id: "new-memo", ...opts.body }};
        return {{ ok: true }};
      }};
      dc.aiNote = "ปรับเงินเดือนให้ เสาวคนธ์เป็น 450 บาท";
      await aiDraft();
      const shown = {{ label: dc.aiOut.sw.label, assumptions: dc.aiOut.assumptions, subject: dc.draft.subject, body: dc.draft.content.body, to: dc.draft.content.to,
                      untouched: dcUntouched(dc.cur, dc.draft) }};
      await aiSwitch();
      return {{ shown, calls, hashes: HASHES, carry: dc.aiCarry, busy: dc.aiBusy }};
    """, tmp_path)
    assert got["shown"] == {"label": "เปลี่ยนเป็นบันทึกข้อความของ นางเสาวคนธ์ วังกิ่ง (SB-FR009)", "assumptions": MEMO_OUT["assumptions"],
                            "subject": "", "body": "", "to": "", "untouched": True}                     # the letter's form is not written into
    assert got["calls"][1:] == [
        ["POST", "/api/documents", {"doc_type": "memo", "employee_id": SAO["id"], "subject": MEMO_OUT["subject"], "content": {"body": MEMO_OUT["body"], "preset": "general"}}],
        ["DELETE", "/api/documents/e", None]]                                                           # no /issue anywhere
    assert got["hashes"] == ["#document=new-memo"] and got["busy"] == 0
    assert got["carry"] == {"id": "new-memo", "note": "ปรับเงินเดือนให้ เสาวคนธ์เป็น 450 บาท", "assumptions": MEMO_OUT["assumptions"]}


def test_a_letter_with_writing_on_it_is_kept_and_the_answer_can_still_go_into_it(tmp_path):
    got = run(f"""
      const out = {json.dumps(MEMO_OUT, ensure_ascii=False)};
      const calls = [];
      API = async (url, opts) => {{
        calls.push([opts && opts.method, url]);
        return url === "/api/documents/ai-draft" ? out : url === "/api/documents/a" ? {{ ...paper("a"), ...opts.body }} : {{ id: "new-memo" }};
      }};
      dc.aiNote = "ปรับเงินเดือนให้ เสาวคนธ์เป็น 450 บาท";
      await aiDraft();                                        // the letter already has เรื่อง "เดิม": confirm() says yes
      const before = {{ subject: dc.draft.subject, body: dc.draft.content.body, untouched: dcUntouched(dc.cur, dc.draft) }};
      await aiSwitch();
      const kept = calls.map((c) => c.join(" "));
      // the other way: the owner keeps the letter -- "ใส่ลงหนังสือออกฉบับนี้แทน"
      dc.aiOut = {{ paper: dc.cur.id, out, assumptions: out.assumptions, sw: dcAiSwitch(dc.cur, out) }};
      aiUseHere();
      return {{ before, kept, here: [dc.draft.subject, dc.draft.content.body, dc.aiOut.sw] }};
    """, tmp_path)
    assert got["before"] == {"subject": "เดิม", "body": "เนื้อหาเดิม", "untouched": False}
    assert got["kept"] == ["POST /api/documents/ai-draft", "PATCH /api/documents/a", "POST /api/documents"]   # saved and kept, no DELETE
    assert got["here"] == [MEMO_OUT["subject"], MEMO_OUT["body"], None]


def test_a_failed_switch_is_said_in_thai_and_frees_the_buttons(tmp_path):
    got = run(f"""
      const out = {json.dumps(MEMO_OUT, ensure_ascii=False)};
      dc.aiOut = {{ paper: dc.cur.id, out, assumptions: [], sw: dcAiSwitch(dc.cur, out) }};
      API = async (url, opts) => {{
        if (url === "/api/documents/a") return {{ ...paper("a"), ...opts.body }};       // the letter (with writing on it) is saved first
        throw Object.assign(new Error("คนนี้ลาออกแล้ว — ออกเอกสารใหม่ไม่ได้"), {{ status: 422 }});
      }};
      await aiSwitch();
      return {{ err: ERR.dcAiError, busy: dc.aiBusy, btn: [AIBTN.disabled, AIBTN.textContent], hashes: HASHES }};
    """, tmp_path)
    assert got == {"err": "สร้างบันทึกข้อความไม่สำเร็จ: คนนี้ลาออกแล้ว — ออกเอกสารใหม่ไม่ได้", "busy": 0,
                   "btn": [False, "ให้ AI ร่างเรื่องและเนื้อหา"], "hashes": []}


def test_the_box_shows_the_switch_and_what_the_ai_assumed(tmp_path):
    got = run(f"""
      const out = {json.dumps(MEMO_OUT, ensure_ascii=False)};
      const texts = (n) => (n == null ? [] : typeof n === "string" ? [n] : [n.props.text, ...n.kids.flatMap(texts)].filter((t) => typeof t === "string"));
      dc.cur = paper("e", {{ type_label: "หนังสือออก", subject: "", content: {{ to: "", body: "" }} }});
      dc.draft = dcDraftOf(dc.cur);
      dc.aiOut = {{ paper: "e", out, assumptions: out.assumptions, sw: dcAiSwitch(dc.cur, out) }};
      const box = texts(aiBox());
      dc.aiOut = {{ paper: "e", out: null, assumptions: out.assumptions, sw: null }};         // the memo opened from it: the assumptions only
      const after = texts(aiBox());
      dc.aiOut = {{ paper: "other", out, assumptions: out.assumptions, sw: null }};          // another paper's answer: nothing
      return {{ box, after, other: aiResult().length }};
    """, tmp_path)
    for t in ("เปลี่ยนเป็นบันทึกข้อความของ นางเสาวคนธ์ วังกิ่ง (SB-FR009)", "สิ่งที่ AI สมมติ — ตรวจก่อนออกเอกสาร", *MEMO_OUT["assumptions"], MEMO_OUT["body"],
              "หนังสือออกฉบับนี้ยังว่างอยู่ (ยังไม่มีเลขที่) — จะลบทิ้งให้เมื่อสร้างฉบับใหม่", "ใส่ลงหนังสือออกฉบับนี้แทน"):
        assert t in got["box"], t
    assert "สิ่งที่ AI สมมติ — ตรวจก่อนออกเอกสาร" in got["after"] and not any(t.startswith("เปลี่ยนเป็น") for t in got["after"]) and got["other"] == 0


TEXTS = """const texts = (n) => (n == null ? [] : typeof n === "string" ? [n] : [n.props.text, ...n.kids.flatMap(texts)].filter((t) => typeof t === "string"));
      const find = (n, id) => (n == null || typeof n === "string" ? null : n.props.id === id ? n : n.kids.map((k) => find(k, id)).find(Boolean) || null);"""


def test_what_was_typed_on_the_paper_is_saved_before_the_switch(tmp_path):
    """Review 3: the letter on the server was empty, the owner had typed เรียน / เรื่อง and not saved; the switch used to leave it behind."""
    got = run(f"""
      {TEXTS}
      const out = {json.dumps(MEMO_OUT, ensure_ascii=False)};
      dc.cur = paper("e", {{ type_label: "หนังสือออก", subject: "", content: {{ to: "", attachments: "", body: "" }} }});
      dc.draft = dcDraftOf(dc.cur);
      dc.draft.subject = "แจ้งปรับราคา";                           // typed, not saved
      dc.draft.content.to = "ผู้จัดการร้านเอ";
      const calls = [];
      let failSave = false;
      API = async (url, opts) => {{
        calls.push([opts.method, url, JSON.parse(JSON.stringify(opts.body || null))]);
        if (url === "/api/documents/e") {{ if (failSave) throw new Error("เครือข่ายขัดข้อง"); return {{ ...paper("e"), ...opts.body }}; }}
        return {{ id: "new-memo" }};
      }};
      dc.aiOut = {{ paper: "e", out, assumptions: out.assumptions, sw: dcAiSwitch(dc.cur, out) }};
      const said = texts(aiBox());
      await aiSwitch();
      const ok = {{ calls: calls.map((c) => [c[0], c[1]]), saved: calls[0][2], hashes: HASHES.slice() }};
      calls.length = 0; HASHES.length = 0; failSave = true;
      dc.cur = paper("e", {{ type_label: "หนังสือออก", subject: "", content: {{ to: "", body: "" }} }});
      dc.draft = dcDraftOf(dc.cur);
      dc.draft.content.body = "พิมพ์ไว้";
      dc.aiOut = {{ paper: "e", out, assumptions: [], sw: dcAiSwitch(dc.cur, out) }};
      await aiSwitch();
      return {{ said, ok, failed: {{ calls: calls.map((c) => [c[0], c[1]]), err: ERR.dcAiError, hashes: HASHES, busy: dc.aiBusy }} }};
    """, tmp_path)
    assert "หนังสือออกฉบับนี้บันทึกและคงไว้ตามเดิม" in got["said"]
    assert got["ok"]["calls"] == [["PATCH", "/api/documents/e"], ["POST", "/api/documents"]]               # saved first, kept (no DELETE), no /issue
    assert got["ok"]["saved"]["subject"] == "แจ้งปรับราคา" and got["ok"]["saved"]["content"]["to"] == "ผู้จัดการร้านเอ"
    assert got["ok"]["hashes"] == ["#document=new-memo"]
    assert got["failed"] == {"calls": [["PATCH", "/api/documents/e"]], "err": "บันทึกหนังสือออกฉบับนี้ไม่สำเร็จ — ยังไม่ได้สร้างบันทึกข้อความ",
                             "hashes": [], "busy": 0}


def test_use_here_waits_while_the_switch_runs(tmp_path):
    got = run(f"""
      {TEXTS}
      const out = {json.dumps(MEMO_OUT, ensure_ascii=False)};
      dc.cur.type_label = "หนังสือออก";
      dc.aiOut = {{ paper: "a", out, assumptions: [], sw: dcAiSwitch(dc.cur, out) }};
      dc.aiBusy = 7;                                            // the switch is making the memo
      const box = aiBox();
      aiUseHere();
      return {{ here: find(box, "dcAiHere").props.disabled, sw: find(box, "dcAiSwitch").props.disabled, subject: dc.draft.subject }};
    """, tmp_path)
    assert got == {"here": True, "sw": True, "subject": "เดิม"}


def test_no_switch_button_for_someone_who_left(tmp_path):
    got = run(f"""
      {TEXTS}
      const out = {json.dumps({**MEMO_OUT, "employee": {**SAO, "left": True}}, ensure_ascii=False)};
      dc.cur.type_label = "หนังสือออก";
      dc.aiOut = {{ paper: "a", out, assumptions: [], sw: dcAiSwitch(dc.cur, out) }};
      const calls = [];
      API = async (url) => {{ calls.push(url); return {{ id: "x" }}; }};
      const box = aiBox();
      await aiSwitch();
      return {{ button: !!find(box, "dcAiSwitch"), said: texts(box), calls, here: !!find(box, "dcAiHere") }};
    """, tmp_path)
    assert got["button"] is False and got["calls"] == [] and got["here"] is True
    assert "คนนี้ลาออกแล้ว — ออกเอกสารใหม่ให้ไม่ได้" in got["said"]


def test_an_unsettled_employee_does_not_land_in_this_persons_memo(tmp_path):
    """Review 2: on นายจรูญ's memo, "ขึ้นค่าแรง สมชาย 400" with two สมชาย -- the AI's words are not written into จรูญ's memo."""
    got = run(f"""
      const out = {{ ...{json.dumps(MEMO_OUT, ensure_ascii=False)}, employee: null, employee_code: "", employee_unsure: true }};
      dc.cur = {{ ...paper("m", {{ subject: "", content: {{ body: "" }} }}), doc_type: "memo", employee_id: "e1", type_label: "บันทึกข้อความ" }};
      dc.draft = dcDraftOf(dc.cur);
      API = async () => out;
      dc.aiNote = "ขึ้นค่าแรง สมชาย 400";
      await aiDraft();
      const kept = [dc.draft.subject, dc.draft.content.body], hint = dc.aiOut.sw.hint;
      aiUseHere();                                               // the owner can still put it here himself
      return {{ kept, hint, here: dc.draft.content.body, settled: dcAiSwitch(dc.cur, {{ ...out, employee_unsure: false }}) }};
    """, tmp_path)
    assert got["kept"] == ["", ""] and got["hint"].startswith("AI ไม่แน่ใจว่าเรื่องนี้เป็นของพนักงานคนไหน")
    assert got["here"] == MEMO_OUT["body"] and got["settled"] is None


def test_a_warning_made_from_the_answer_still_shows_what_the_ai_assumed(tmp_path):
    """Review 4: the warning form has no AI box, and the assumptions were lost on it."""
    got = run(f"""
      {TEXTS}
      globalThis.bindDateField = () => {{}};
      globalThis.todayISO = () => "2026-12-02";
      dc.opts = {{ levels: {{ "0": "ว่ากล่าวด้วยวาจา", "1": "ครั้งที่ 1" }}, offences: [] }};
      dc.cur = {{ ...paper("w", {{ subject: "", content: {{ offence: "หยุดงานโดยไม่แจ้งล่วงหน้า" }} }}), doc_type: "warning", type_label: "หนังสือเตือน", employee_id: "e1",
                 history: [], suggest_level: 1, warning_level: 1 }};
      dc.draft = dcDraftOf(dc.cur);
      dc.aiOut = {{ paper: "w", out: null, assumptions: ["วันที่กระทำผิดไม่ได้ระบุ — เติมก่อนออกเอกสาร"], sw: null }};
      const withNotes = texts(editorCard());
      dc.aiOut = null;
      const without = texts(editorCard());
      return {{ withNotes, without }};
    """, tmp_path)
    assert "สิ่งที่ AI สมมติ — ตรวจก่อนออกเอกสาร" in got["withNotes"] and "วันที่กระทำผิดไม่ได้ระบุ — เติมก่อนออกเอกสาร" in got["withNotes"]
    assert "สิ่งที่ AI สมมติ — ตรวจก่อนออกเอกสาร" not in got["without"] and "สรุปสั้น ๆ ให้ AI ร่าง" not in got["withNotes"]
