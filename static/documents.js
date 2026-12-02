"use strict";

// เอกสารพนักงาน: หนังสือเตือน and บันทึกข้อความ, tracked per employee.
//   #documents       every paper (draft / issued / signed / refused / cancelled), the owner's signature picture, a new-paper dialog
//   #document=<id>   one paper: the form on the left (a draft) or its status (issued), the A4 paper on the right, drawn live, printed from the browser
// The paper is Angsana New 16 pt, the title 22 pt, the letterhead (company, address, phone) 16 pt. The owner's signature is printed only when
// "ใส่ลายเซ็น" is ticked. An issued paper is drawn from the snapshot frozen at issue (so it never changes). Data: /api/documents (app/documents.py).
// Loaded BEFORE app.js: nothing here runs at load time; helpers from app.js / board.js / employees.js are used at call time.
// Also (owner, 2 Dec 2026): หนังสือออก (letter, ที่ สบ. 001/2569) and ประกาศ (announcement, ประกาศที่ 1/2569), papers not about one employee,
// with the letterhead chosen on the paper (schema_v108); every paper can be downloaded as Excel in the owner's memo template
// (/api/documents/<id>/file.xlsx, app/doc_excel.py); a memo / letter / announcement can be drafted by AI from a short note (never saved by it).
// The AI also says which paper the note should be (a pay change typed on a หนังสือออก is a บันทึกข้อความ of that employee): the page then
// offers one button that makes that DRAFT with the AI's words, and lists what the AI assumed (สิ่งที่ AI สมมติ) under the box.
// The owner chooses the kind himself too (2 Dec 2026, "let me choose doc type"): ประเภทเอกสาร at the top of a DRAFT's form changes the paper in
// place (POST /api/documents/<id>/kind, documents.change_kind): what was typed is saved first and moves with it, a warning / memo asks for the
// employee (the picker of a new paper, filled with the person the AI found), and the preview, the number placeholder and the Excel file follow.

// emp = #documents/emp=<employee id>: only that person's papers (the pay page's "ใบเตือนของคนนี้", owner 29 Nov 2026)
// aiOut = the AI's last answer on this paper ({paper, out, assumptions, sw}); aiCarry = what goes with it to the paper made from it
const dc = { all: [], opts: null, ready: true, hasSig: false, sig: null, cur: null, loans: [], draft: null, emp: null, aiNote: "", aiBusy: 0, aiTicket: 0, aiOut: null, aiCarry: null, kindBusy: false, kindGen: 0, locked: [] };
const DC_COMPANY = ["letter", "announcement"];               // not about one employee
const DC_AI_KINDS = ["memo", "letter", "announcement"];
const DC_EMP_KINDS = ["warning", "memo"];
const DC_TYPE_LABEL = { warning: "หนังสือเตือน", memo: "บันทึกข้อความ", letter: "หนังสือออก", announcement: "ประกาศ" };
const DC_KIND_ORDER = ["memo", "warning", "letter", "announcement"];          // the kind selector of a draft
const DC_NEEDS_V108 = "ยังออกหนังสือออก / ประกาศไม่ได้ — ต้องรันไฟล์ schema_v108.sql ใน Supabase ก่อน";
const dcIsCompany = (c) => DC_COMPANY.includes(c.doc_type);
const dcNumberText = (c) => (c.number ? (c.doc_type === "announcement" ? `ที่ ${c.number}` : c.number) : "");

// "emp=<employee id>" -> the id; anything else -> null. Pure.
function dcParseSub(sub) {
  const m = /^emp=([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})$/i.exec(String(sub || ""));
  return m ? m[1] : null;
}

const THAI_MONTHS_FULL = ["มกราคม", "กุมภาพันธ์", "มีนาคม", "เมษายน", "พฤษภาคม", "มิถุนายน", "กรกฎาคม", "สิงหาคม", "กันยายน", "ตุลาคม", "พฤศจิกายน", "ธันวาคม"];
const BLANK_NAME = "(" + " ".repeat(36) + ")";             // an empty name in brackets that survives HTML whitespace
const DC_STATUS_CLASS = { draft: "", issued: "warn", signed: "ok", refused: "urgent", cancelled: "" };
const dcBe = (iso) => { const m = /^(\d{4})-(\d{2})-(\d{2})/.exec(iso || ""); return m ? { d: +m[3], m: THAI_MONTHS_FULL[+m[2] - 1], y: +m[1] + 543 } : null; };
const dcLong = (iso) => { const b = dcBe(iso); return b ? `${b.d} ${b.m} ${b.y}` : String(iso || ""); };
const dcStatusBadge = (c) => el("span", { class: `badge ${DC_STATUS_CLASS[c.status] || ""}`.trim(), text: c.status_label });

const DC_PRESETS = {
  general: { label: "ทั่วไป (เขียนเอง)", subject: "", body: "", ack: false },
  deduct: {
    label: "ขออนุมัติหักเงินเดือน (ผ่อนชำระ)", ack: true, subject: "ขออนุมัติหักชำระค่าใช้จ่าย {ชื่อ} ({รหัส})",
    body: "ตามที่ {ชื่อ} รหัสพนักงาน {รหัส} ตำแหน่ง{ตำแหน่ง} … (เล่าเหตุการณ์ / ที่มาของยอดเงิน) …\n\nจึงขอให้ดำเนินการยอดค่าใช้จ่ายจำนวน {ยอดเงิน} บาท เป็นเงินกู้ยืมของ {ชื่อ} กับบริษัท และหักชำระจากค่าจ้างเป็นรายเดือน เริ่มตั้งแต่เดือน {เริ่มหัก} ดังนี้\n{ตารางหัก}\n\nจึงเรียนมาเพื่อโปรดทราบและดำเนินการ",
  },
  raise: {
    label: "ขอปรับอัตราค่าจ้าง", ack: false, subject: "ขอปรับอัตราค่าจ้าง {ชื่อ} ({รหัส})",
    body: "บริษัท สระบุรีวารีเทพ จำกัด ขอเสนอพิจารณาปรับอัตราค่าจ้างพนักงาน ตำแหน่ง{ตำแหน่ง} จำนวน 1 ราย ดังรายละเอียดต่อไปนี้\n\nรายชื่อพนักงาน\n1. {ชื่อ} ({รหัส}) จากอัตรา … บาท/วัน เป็น … บาท/วัน\n\nเหตุผลประกอบการพิจารณา\n1. …\n\nทั้งนี้ขอให้มีผลการปรับอัตราค่าจ้างตั้งแต่วันที่ … เป็นต้นไป",
  },
};

// ------------------------------------------------------------------ loading
async function dcLoad() {
  try {
    const [opts, d] = await Promise.all([dc.opts ? Promise.resolve(dc.opts) : api("/api/documents/options"), api("/api/documents")]);
    dc.opts = opts;
    Object.assign(dc, { all: d.documents, ready: d.ready, hasSig: d.has_signature });
    $("hrLockBox").hidden = true;
    return true;
  } catch (err) {
    if (err.status === 423) { showHrLock(); return false; }
    showErr("docError", err.message);
    return false;
  }
}

async function dcSignature() {
  if (!dc.hasSig) return null;
  if (!dc.sig) { try { dc.sig = (await api("/api/documents/signature")).data_uri; } catch (e) { dc.sig = null; } }
  return dc.sig;
}

// ------------------------------------------------------------------ the list
async function openDocuments(sub = "") {
  showView("documents");
  showErr("docError", "");
  dc.emp = dcParseSub(sub);
  if (dc.emp) for (const id of ["dcSearch", "dcType", "dcStatus"]) $(id).value = "";        // one person: all his papers
  if (!(await dcLoad())) return;
  $("docNeedsV24").hidden = dc.ready;
  renderSignatureBox();
  renderDocuments();
}

function renderSignatureBox() {
  const box = $("docSigBox");
  box.replaceChildren(...[
    el("span", { class: dc.hasSig ? "badge ok" : "badge warn", text: dc.hasSig ? "ลายเซ็น: ตั้งค่าแล้ว" : "ลายเซ็น: ยังไม่ได้ตั้งค่า" }),
    el("label", { class: "btn small", for: "docSigFile", text: dc.hasSig ? "เปลี่ยนรูปลายเซ็น" : "อัปโหลดรูปลายเซ็น" }),
    dc.hasSig ? el("button", { class: "btn small danger", type: "button", text: "ลบ", onclick: removeSignature }) : null,
    el("span", { class: "muted small", text: "ใช้รูปที่เซ็นบนกระดาษขาว (jpg / png) — ระบบทำพื้นหลังให้โปร่งใสเอง และพิมพ์ลายเซ็นเมื่อติ๊ก “ใส่ลายเซ็น” เท่านั้น" })].filter(Boolean));     // no "null" printed next to the buttons
}

// a photo / scan of the signature -> a PNG with a clear background (white becomes see-through), not wider than 700 px
async function signatureFromFile(file) {
  const url = URL.createObjectURL(file);
  try {
    const img = await new Promise((res, rej) => { const i = new Image(); i.onload = () => res(i); i.onerror = () => rej(new Error("เปิดรูปนี้ไม่ได้")); i.src = url; });
    const scale = Math.min(1, 700 / img.width);
    const c = document.createElement("canvas");
    c.width = Math.max(1, Math.round(img.width * scale));
    c.height = Math.max(1, Math.round(img.height * scale));
    const g = c.getContext("2d");
    g.drawImage(img, 0, 0, c.width, c.height);
    const data = g.getImageData(0, 0, c.width, c.height), px = data.data;
    let minX = c.width, minY = c.height, maxX = 0, maxY = 0;
    for (let i = 0; i < px.length; i += 4) {
      const lo = Math.min(px[i], px[i + 1], px[i + 2]);
      px[i + 3] = Math.max(0, Math.min(255, (240 - lo) * 8));        // near-white -> clear, ink -> solid
      if (px[i + 3] > 40) { const p = i / 4, x = p % c.width, y = (p - x) / c.width; minX = Math.min(minX, x); maxX = Math.max(maxX, x); minY = Math.min(minY, y); maxY = Math.max(maxY, y); }
    }
    if (maxX <= minX) throw new Error("ไม่พบลายเซ็นในรูป — ใช้รูปที่เซ็นบนกระดาษขาว");
    g.putImageData(data, 0, 0);
    const out = document.createElement("canvas");
    out.width = maxX - minX + 1;
    out.height = maxY - minY + 1;
    out.getContext("2d").drawImage(c, minX, minY, out.width, out.height, 0, 0, out.width, out.height);
    return out.toDataURL("image/png");
  } finally { URL.revokeObjectURL(url); }
}

async function uploadSignature(file) {
  if (!file) return;
  try {
    const uri = await signatureFromFile(file);
    await api("/api/documents/signature", jsonOpts("PUT", { data_uri: uri }));
    dc.hasSig = true;
    dc.sig = uri;
    renderSignatureBox();
  } catch (err) { showErr("docError", err.message); }
  $("docSigFile").value = "";
}

async function removeSignature() {
  if (!confirm("ลบรูปลายเซ็นออกจากระบบ?")) return;
  try {
    await api("/api/documents/signature", { method: "DELETE" });
    dc.hasSig = false;
    dc.sig = null;
    renderSignatureBox();
  } catch (err) { showErr("docError", err.message); }
}

function visibleDocuments() {
  const tokens = $("dcSearch").value.trim().split(/\s+/).map(empNorm).filter(Boolean);
  const type = $("dcType").value, status = $("dcStatus").value;
  $("dcClear").hidden = !(tokens.length || type || status !== "" || dc.emp);
  return dc.all.filter((d) => !dc.emp || d.employee_id === dc.emp).filter((d) => !type || d.doc_type === type).filter((d) => !status || d.status === status)
    .filter((d) => !tokens.length || tokens.every((t) => empNorm([d.employee, d.code, d.number, d.subject, d.type_label].join("|")).includes(t)));
}

function renderDocuments() {
  const rows = visibleDocuments();
  const head = el("tr", {}, ...["เลขที่", "ประเภท", "พนักงาน / ถึง", "เรื่อง", "วันที่", "สถานะ"].map((t) => el("th", { text: t })));
  const body = rows.map((d) => el("tr", { class: `emprow${d.status === "cancelled" ? " off" : ""}`, tabindex: "0", onclick: () => goHash(`#document=${d.id}`) },
    el("td", { class: "emcode", text: dcNumberText(d) || "—" }), el("td", { text: `${d.type_label}${d.doc_type === "warning" && d.warning_level != null ? ` · ${dcLevelShort(d.warning_level)}` : ""}` }),
    el("td", {}, el("div", { class: "emname", text: d.employee || "—" }), el("div", { class: "muted small", text: d.company ? `หัวกระดาษ สาขา${d.branch}` : d.code })), el("td", { class: "small", text: d.subject }),
    el("td", { text: d.date_text }), el("td", {}, dcStatusBadge(d))));
  const mine = dc.emp ? dc.all.find((d) => d.employee_id === dc.emp) : null;
  fill($("dcCount"), `พบ ${rows.length} ฉบับ`, dc.emp ? el("span", { class: "muted", text: ` · เฉพาะ ${mine ? `${mine.code} ${mine.employee}` : "คนนี้"} ` }) : null,
    dc.emp ? el("button", { class: "btn small", type: "button", text: "ดูทุกคน", onclick: () => goHash("#documents") }) : null);
  $("dcList").replaceChildren(rows.length ? el("div", { class: "tablewrap" }, el("table", { class: "emptable lntable" }, el("thead", {}, head), el("tbody", {}, ...body)))
    : el("p", { class: "muted empty", text: dc.all.length ? "ไม่พบเอกสารที่ตรงกับตัวกรอง" : "ยังไม่มีเอกสาร — กด “+ ใบเตือน” “+ บันทึกข้อความ” “+ หนังสือออก” หรือ “+ ประกาศ”" }));
}

const dcLevelShort = (n) => ({ 0: "ว่ากล่าวด้วยวาจา", 1: "ครั้งที่ 1", 2: "ครั้งที่ 2", 3: "ครั้งสุดท้าย" }[n] || "");

function clearDocFilters() {
  if (dc.emp) { dc.emp = null; history.replaceState(null, "", "#documents"); }
  $("dcSearch").value = "";
  $("dcType").value = "";
  $("dcStatus").value = "";
  renderDocuments();
}

// ------------------------------------------------------------------ a new paper: pick the person, a draft is made, the form opens
async function newDocument(docType, employeeId) {
  if (DC_COMPANY.includes(docType)) {                       // a letter / announcement: no one to pick, the letterhead is chosen on the form
    if (dc.opts && !dc.opts.company_ready) { showErr("docError", DC_NEEDS_V108); return; }
    try {
      const d = await api("/api/documents", jsonOpts("POST", { doc_type: docType, branch: "สระบุรี" }));
      goHash(`#document=${d.id}`);
    } catch (err) { showErr("docError", err.message); }
    return;
  }
  if (!emp.loaded && !(await empLoad())) return;
  let person = employeeId ? emp.all.find((e) => e.id === employeeId) : null;
  if (!person) person = dcAskPerson(docType, "", "docError");
  if (!person) return;
  try {
    const d = await api("/api/documents", jsonOpts("POST", { doc_type: docType, employee_id: person.id }));
    goHash(`#document=${d.id}`);
  } catch (err) { showErr("docError", err.message); showErr("empDetailError", err.message); }
}

// The employee picker of a warning / memo: a code or a name typed into a prompt (prefill: what is already in the box) -> the person still working
// whose code it is, else the one whose name has it.
function dcFindPeople(all, typed) {                             // pure
  const t = empNorm(typed || "");
  if (!t) return [];
  const live = (all || []).filter((e) => e.status !== "resigned");
  const exact = live.filter((e) => empNorm(e.code) === t);
  return exact.length ? exact : live.filter((e) => empNorm(e.display_name).includes(t) || empNorm(e.full_name).includes(t));
}

function dcAskPerson(docType, prefill, errId) {
  const typed = prompt(`${DC_TYPE_LABEL[docType] || ""} ให้ใคร? พิมพ์รหัสพนักงาน (เช่น SB-FR001) หรือชื่อ`, prefill || "");
  if (!typed) return null;
  const hits = dcFindPeople(emp.all, typed);
  if (hits.length !== 1) { showErr(errId, hits.length ? `พบ ${hits.length} คน — พิมพ์รหัสพนักงานให้ชัดขึ้น` : "ไม่พบพนักงานคนนี้ (ที่ยังทำงานอยู่)"); return null; }
  return hits[0];
}

// ------------------------------------------------------------------ one paper
async function openDocument(id) {
  showView("document");
  showErr("docDetailError", "");
  if (!id) { goHash("#documents"); return; }
  if (!dc.opts) await dcLoad();
  try {
    dc.cur = await api(`/api/documents/${id}`);
    dc.hasSig = dc.hasSig || dc.cur.with_signature;
    if (!dc.sig) { try { const s = await api("/api/documents/signature"); dc.sig = s.data_uri; dc.hasSig = !!s.data_uri; } catch (e) { /* no signature set yet */ } }
    dc.loans = dc.cur.doc_type === "memo" && dc.cur.employee_id ? (await api(`/api/loans?employee_id=${dc.cur.employee_id}`).catch(() => ({ loans: [] }))).loans : [];
  } catch (err) {
    if (err.status === 423) { showHrLock(); return; }
    showErr("docDetailError", err.message);
    $("docForm").replaceChildren();
    $("docPaperBox").replaceChildren();
    return;
  }
  dc.draft = dc.cur.status === "draft" ? dcDraftOf(dc.cur) : null;
  const carry = dc.aiCarry && dc.aiCarry.id === dc.cur.id ? dc.aiCarry : null;   // made from the AI's answer on another paper
  dc.aiCarry = null;
  dc.aiNote = carry ? carry.note : "";
  dc.aiOut = carry && carry.assumptions.length ? { paper: dc.cur.id, out: null, assumptions: carry.assumptions, sw: null } : null;
  dc.aiBusy = 0;                                                // a draft still being written for the paper before is dropped when it comes
  renderDocument();
}

const dcDraftOf = (c) => ({ doc_date: c.doc_date, subject: c.subject, warning_level: c.warning_level, with_signature: c.with_signature, loan_id: c.loan_id || "", branch: c.branch, content: { ...c.content } });

function dcCurrent() {                                      // what the paper shows now: the form while drafting, else what was issued
  const c = dc.cur;
  return dc.draft ? { ...c, doc_date: dc.draft.doc_date, subject: dc.draft.subject, warning_level: dc.draft.warning_level, with_signature: dc.draft.with_signature, content: dc.draft.content, loan_id: dc.draft.loan_id } : c;
}

function renderDocument() {
  const c = dc.cur;
  const btn = (text, onclick, cls = "") => el("button", { class: `btn${cls ? ` ${cls}` : ""}`, type: "button", text, onclick });
  fill($("docHead"),
    el("div", { class: "tk-title" }, el("span", { class: "tk-plate", text: `${c.type_label}${c.number ? ` ${dcNumberText(c)}` : ""}` }), el("span", { class: "muted", text: c.employee })),
    el("div", { class: "tk-badges" }, dcStatusBadge(c), c.frozen ? el("span", { class: "muted small", text: "ออกเอกสารแล้ว — แก้ไม่ได้" }) : null));
  const actions = [];
  if (c.status === "draft") actions.push(btn("ลบร่าง", deleteDraft, "danger"), btn("บันทึกร่าง", () => saveDraft(false)), btn("ออกเอกสาร (ใส่เลขที่ + ล็อก)", issueDocument, "primary"));
  else {
    if (c.status !== "cancelled") actions.push(btn("ยกเลิกเอกสาร", cancelDocument, "danger"));
    actions.push(btn("สร้างฉบับใหม่จากฉบับนี้", duplicateDocument));
  }
  fill($("docActions"), ...actions);
  renderDocForm();
  renderDocPaper();
}

function renderDocForm() {
  const c = dc.cur, d = dc.draft, box = $("docForm");
  const parts = [];
  // ---- print options (always)
  const sig = el("input", { type: "checkbox", id: "dcSig", checked: dcCurrent().with_signature, onchange: onSigToggle });
  const printBar = el("div", { class: "card doc-toolbar" },
    el("label", { class: "check" }, sig, " ใส่ลายเซ็น (ผู้ลงนามของบริษัท)"), dc.hasSig ? null : el("span", { class: "small", style: "color:var(--warn)", text: "ยังไม่ได้อัปโหลดรูปลายเซ็น (หน้ารายการเอกสาร)" }),
    c.doc_type === "warning" ? el("label", { class: "check" }, el("input", { type: "checkbox", id: "dcWit", checked: !!dcCurrent().content.show_witnesses, onchange: onWitnessToggle }), " พิมพ์ช่องพยาน (กรณีไม่ยอมเซ็น)") : null,
    el("button", { class: "btn primary", type: "button", text: "พิมพ์ / บันทึกเป็น PDF", onclick: printDocument }),
    el("button", { class: "btn", type: "button", text: "ดาวน์โหลด Excel", title: "แบบฟอร์มบันทึกข้อความ (Angsana New, A4 หนึ่งหน้า) — ลายเซ็นตามช่อง “ใส่ลายเซ็น”", onclick: (e) => downloadExcel(e.currentTarget) }));
  parts.push(printBar);
  if (d) parts.push(editorCard());
  else parts.push(statusCard());
  if (c.doc_type === "warning" && c.history.length) parts.push(el("section", { class: "card" }, el("h3", { text: "ใบเตือนก่อนหน้าของคนนี้" }),
    el("ul", { class: "hlist" }, ...c.history.map((h) => el("li", { class: "hrow", style: "cursor:pointer", onclick: () => goHash(`#document=${h.id}`) },
      el("span", { class: "hrow-main", text: `${h.number || "ร่าง"} · ${h.date_text}${h.level != null ? ` · ${dcLevelShort(h.level)}` : ""}` }), el("span", { class: "hrow-side muted small", text: (dc.opts.statuses[h.status] || "") }))))));
  box.replaceChildren(...parts);
}

function dcField(label, node, hint) { return el("div", { class: "dcfield" }, el("label", { text: label }), node, hint ? el("div", { class: "muted small", text: hint }) : null); }

function editorCard() {
  const c = dc.cur, d = dc.draft;
  const input = (key, opts = {}) => {
    const i = el("input", { type: opts.type || "text", value: (opts.content ? d.content[key] : d[key]) ?? "", maxlength: opts.max || "200", placeholder: opts.ph || "" });
    if (opts.type === "date") i.max = todayISO();
    i.addEventListener("input", () => { (opts.content ? d.content : d)[key] = i.value; renderDocPaper(); });
    return i;
  };
  const area = (key, rows, ph) => {
    const t = el("textarea", { rows: String(rows), placeholder: ph || "", maxlength: "6000" });
    t.value = d.content[key] || "";
    t.addEventListener("input", () => { d.content[key] = t.value; renderDocPaper(); });
    return t;
  };
  const chips = (list, target, joiner) => el("div", { class: "dcchips" }, ...list.map((x) => el("button", { class: "chipbtn", type: "button", text: x, onclick: () => {
    d.content[target] = d.content[target] ? `${d.content[target]}${joiner}${x}` : x;
    renderDocForm();
    renderDocPaper();
  } })));
  const date = input("doc_date", { type: "date" });
  const dateCap = el("div", { class: "datecap" });
  bindDateField(date, dateCap);
  date.addEventListener("change", () => { d.doc_date = date.value; renderDocPaper(); });
  const fields = [dcField("วันที่ในเอกสาร", el("div", {}, date, dateCap))];
  if (c.doc_type === "warning") {
    const level = el("select", {}, ...Object.entries(dc.opts.levels).map(([k, v]) => el("option", { value: k, text: v })));
    level.value = String(d.warning_level ?? 1);
    level.addEventListener("change", () => { d.warning_level = Number(level.value); renderDocPaper(); });
    const suggested = `แนะนำ: ${dc.opts.levels[String(c.suggest_level)]}${c.history.length ? ` (เคยเตือนมาแล้ว ${c.history.filter((h) => h.status !== "cancelled" && h.status !== "draft").length} ฉบับ)` : ""}`;
    fields.push(dcField("ระดับการเตือน", level, suggested), dcField("เรื่อง", input("subject", { max: "200" })),
      dcField("วันที่กระทำผิด", input("offence_date", { content: true, max: "60", ph: "เช่น 1/10/2569 หรือ 20-21 ตุลาคม 2569" })),
      dcField("ความผิดที่กระทำ", el("div", {}, area("offence", 3, "เช่น ไม่ส่งซีทีสายหลายครั้ง"), chips(dc.opts.offences, "offence", " / "))),
      dcField("การลงโทษ", el("div", {}, area("punishment", 2, "เช่น หักเงินวันที่ 1/10/2569 1,000 บาท"), chips(["ตักเตือนเป็นลายลักษณ์อักษร", "หักเงิน … บาท", "พักงาน … วัน"], "punishment", " · "))),
      dcField("ยอดเงินที่หัก (บาท) — ถ้ามี", input("penalty_amount", { content: true, max: "12", ph: "เก็บไว้ใช้ตรวจสลิปเงินเดือนภายหลัง" })));
  } else if (dcIsCompany(c)) {
    const head = el("select", {}, ...((dc.opts && dc.opts.branches) || ["สระบุรี", "แก่งคอย"]).map((b) => el("option", { value: b, text: `สาขา${b}` })));
    head.value = d.branch || c.branch || "สระบุรี";
    head.addEventListener("change", () => { d.branch = head.value; saveDraft(true); });   // the letterhead comes back from the server
    fields.unshift(dcField("หัวกระดาษ", head, c.doc_type === "letter" ? "เลขที่หนังสือ (สบ. 001/2569) เป็นลำดับเดียวทั้งบริษัท ไม่ขึ้นกับสาขา" : "เลขที่ประกาศ (1/2569) เป็นลำดับเดียวทั้งบริษัท"));
    if (c.doc_type === "letter") {
      const att = area("attachments", 2, "เช่น แบบ สปส.6-09 จำนวน 1 ชุด (ไม่มีให้เว้นว่าง)");
      att.maxLength = 400;
      fields.push(dcField("เรียน", input("to", { content: true, max: "200", ph: "เช่น ผู้จัดการร้าน… / ผู้อำนวยการสำนักงานประกันสังคมจังหวัดสระบุรี" })),
        dcField("เรื่อง", input("subject", { max: "200" })), dcField("สิ่งที่ส่งมาด้วย", att));
    } else {
      fields.push(dcField("เรื่อง", input("subject", { max: "200" })));
    }
    fields.push(dcField("เนื้อหา", area("body", 12, "พิมพ์เนื้อหา — เว้นบรรทัดเพื่อขึ้นย่อหน้าใหม่ · ขึ้นต้นบรรทัดด้วย 1. หรือ - เป็นรายการ"),
      c.doc_type === "announcement" ? "ระบบเติม “จึงประกาศมาเพื่อทราบโดยทั่วกัน” และ “ประกาศ ณ วันที่ …” ให้เอง" : "ปิดท้ายด้วย “จึงเรียนมาเพื่อ…” ในเนื้อหา"));
  } else {
    const preset = el("select", {}, ...Object.entries(DC_PRESETS).map(([k, v]) => el("option", { value: k, text: v.label })));
    preset.value = d.content.preset || "general";
    preset.addEventListener("change", () => {
      const p = DC_PRESETS[preset.value];
      if ((d.content.body || d.subject) && !confirm("เปลี่ยนแบบ? หัวข้อและเนื้อหาที่พิมพ์ไว้จะถูกแทนที่")) { preset.value = d.content.preset || "general"; return; }
      d.content.preset = preset.value;
      d.subject = p.subject;
      d.content.body = p.body;
      d.content.show_ack = p.ack;
      renderDocForm();
      renderDocPaper();
    });
    const loanSel = el("select", {}, el("option", { value: "", text: "— ไม่แนบ —" }), ...dc.loans.filter((l) => l.status !== "cancelled").map((l) => el("option", { value: l.id, text: `${l.kind_label} ${lnMoney(l.amount)} บาท · ${beDate(l.loan_date)} · ${l.plan}` })));
    loanSel.value = d.loan_id || "";
    loanSel.addEventListener("change", () => { d.loan_id = loanSel.value; saveDraft(true); });
    const ack = el("input", { type: "checkbox", checked: !!d.content.show_ack });
    ack.addEventListener("change", () => { d.content.show_ack = ack.checked; renderDocPaper(); });
    fields.push(dcField("แบบสำเร็จรูป", preset), dcField("เรียน", input("to", { content: true, max: "100" })), dcField("เรื่อง", input("subject", { max: "200" })),
      dcField("เนื้อหา", el("div", {}, area("body", 12, "พิมพ์เนื้อหา — เว้นบรรทัดเพื่อขึ้นย่อหน้าใหม่"),
        el("div", { class: "muted small", text: "ใส่ได้: " }), el("div", { class: "dcchips" }, ...["{ชื่อ}", "{รหัส}", "{ตำแหน่ง}", "{สาขา}", "{ยอดเงิน}", "{เริ่มหัก}", "{ตารางหัก}"].map((t) => el("button", { class: "chipbtn", type: "button", text: t, onclick: () => {
          d.content.body = `${d.content.body || ""}${t}`;
          renderDocForm();
          renderDocPaper();
        } }))))),
      dcField("แนบตารางหักจากเงินกู้", loanSel, "ยอดและตารางหักดึงจากหน้าเงินกู้ (ใช้ {ตารางหัก} กำหนดตำแหน่งตารางในเนื้อหา)"),
      el("label", { class: "check" }, ack, " พิมพ์ช่องให้พนักงานเซ็นรับทราบ / ยินยอม"));
  }
  const notes = DC_AI_KINDS.includes(c.doc_type) ? aiBox() : aiNotesOnly();
  return el("section", { class: "card dcform" }, el("h3", { text: "กรอกข้อมูล" }), kindField(), notes, ...fields,
    el("p", { class: "error", id: "dcError", hidden: true }));
}

// ------------------------------------------------------------------ the kind of a draft (owner, 2 Dec 2026: "let me choose doc type")
function kindField() {
  const c = dc.cur;
  const sel = el("select", { id: "dcKind", disabled: !!dc.aiBusy || !!dc.kindBusy },
    ...DC_KIND_ORDER.map((k) => el("option", { value: k, text: DC_TYPE_LABEL[k], disabled: DC_COMPANY.includes(k) && !!dc.opts && dc.opts.company_ready === false })));
  sel.value = c.doc_type;
  sel.addEventListener("change", () => changeKind(sel.value, sel));
  return dcField("ประเภทเอกสาร", sel, "เปลี่ยนได้เฉพาะร่าง (ยังไม่มีเลขที่) — ข้อความที่พิมพ์ไว้ไปด้วย ช่องที่ประเภทใหม่ไม่มีเก็บไว้ให้เมื่อเปลี่ยนกลับ");
}

// who goes in the picker when a draft becomes a warning / memo: the person the AI found for this note, else the paper's own employee, else the
// one it had as that kind before (content.kept). A code, or "". Pure.
function dcKindPrefill(c, kind, aiOut, people) {
  const ai = aiOut && aiOut.paper === c.id && aiOut.out && aiOut.out.employee && !aiOut.out.employee.left ? aiOut.out.employee : null;
  if (ai && ai.code) return ai.code;
  const kept = (c.content || {}).kept || {};
  const id = c.employee_id || (kept[kind] || {}).employee_id || Object.values(kept).map((v) => v && v.employee_id).find(Boolean);
  const p = id ? (people || []).find((e) => e.id === id) : null;
  return p ? p.code : "";
}

// What the change would really lose (Thai lines for a confirm; [] = nothing, no question asked): everything else moves with the paper or is
// kept aside by the server for the way back (documents.switch_values). Pure.
function dcKindLoss(c, d, kind, person) {
  const out = [], co = (d && d.content) || {}, kept = (c.content || {}).kept || {};
  const loan = c.doc_type === "memo" ? { id: d && d.loan_id, owner: c.employee_id } : { id: (kept.memo || {}).loan_id, owner: (kept.memo || {}).employee_id };
  if (kind === "memo" && loan.id && person && person.id !== loan.owner) out.push("ตารางหักเงินกู้ที่แนบไว้เป็นเงินกู้ของอีกคน — จะถูกเอาออกจากบันทึกข้อความ");
  const text = String((c.doc_type === "warning" ? co.offence : co.body) || "");
  if (kind === "warning" && text.length > 800) out.push(`ช่อง “ความผิดที่กระทำ” ยาวได้ไม่เกิน 800 ตัวอักษร — ข้อความส่วนท้าย ${text.length - 800} ตัวอักษรจะถูกตัดทิ้ง`);
  if (DC_COMPANY.includes(kind) && /\{(ชื่อ|รหัส|ตำแหน่ง|สาขา|ยอดเงิน|เริ่มหัก|ตารางหัก)\}/.test(`${(d && d.subject) || ""}\n${text}`)) {
    out.push(`เนื้อหามีช่องเติมของพนักงาน เช่น {ชื่อ} — ${DC_TYPE_LABEL[kind]}ไม่มีพนักงานให้เติม จะพิมพ์ออกมาตามที่เขียนไว้`);
  }
  return out;
}

// เปลี่ยนประเภทเอกสาร: the draft on screen is saved as it is (nothing typed is lost), then changed on the server, and the form, the paper and its
// number placeholder are drawn again from the answer. sel: the select to put back when nothing changed. true = changed.
async function changeKind(kind, sel) {
  const c = dc.cur, d = dc.draft;
  const back = () => { if (sel) sel.value = c ? c.doc_type : ""; };
  if (!c || !d || c.status !== "draft" || c.number || dc.kindBusy || !DC_TYPE_LABEL[kind]) { back(); return false; }
  if (dc.aiBusy) { back(); showErr("docDetailError", "รอให้ AI ทำงานเสร็จก่อนแล้วค่อยเปลี่ยนประเภท"); return false; }
  showErr("docDetailError", "");
  let person = null;
  if (DC_EMP_KINDS.includes(kind)) {
    if (!emp.loaded && !(await empLoad())) { back(); return false; }
    person = dcAskPerson(kind, dcKindPrefill(c, kind, dc.aiOut, emp.all), "docDetailError");
    if (!person || (kind === c.doc_type && person.id === c.employee_id)) { back(); return false; }
  } else if (kind === c.doc_type) {
    return false;
  } else if (dc.opts && dc.opts.company_ready === false) {
    back();
    showErr("docDetailError", DC_NEEDS_V108);
    return false;
  }
  const loss = dcKindLoss(c, d, kind, person);
  if (loss.length && !confirm(`เปลี่ยนเป็น${DC_TYPE_LABEL[kind]}?\n\n${loss.map((t) => `- ${t}`).join("\n")}`)) { back(); return false; }
  dc.kindBusy = true;
  dcLockForm(true);
  aiButtonState();
  let changed = false;
  try {
    if (!(await saveDraft(true))) { back(); return false; }      // what was typed and not saved yet goes with the paper
    if (!dc.cur || dc.cur.id !== c.id) return false;            // another paper was opened meanwhile
    dc.kindGen++;                                               // a save of the form of the kind before, still on its way, is not shown over the answer
    const card = await api(`/api/documents/${c.id}/kind`, jsonOpts("POST", { doc_type: kind, employee_id: person ? person.id : null }));
    if (!dc.cur || dc.cur.id !== c.id) return false;
    const loans = card.doc_type === "memo" && card.employee_id ? ((await api(`/api/loans?employee_id=${card.employee_id}`).catch(() => ({ loans: [] }))).loans || []) : [];
    if (!dc.cur || dc.cur.id !== c.id) return false;
    dc.cur = card;
    dc.loans = loans;
    dc.draft = card.status === "draft" ? dcDraftOf(card) : null;
    const a = dc.aiOut;                                         // the AI's answer not used yet: still offered on the new kind
    if (a && a.paper === card.id && a.out && a.sw) a.sw = dcAiSwitch(card, a.out) || { hint: `เป็น${DC_TYPE_LABEL[card.doc_type]}แล้ว — ร่างของ AI ยังไม่ได้ใส่ลงฉบับนี้` };
    changed = true;
    return true;
  } catch (err) {
    back();
    showErr("docDetailError", err.status === 423 ? "ล็อกอยู่ — ใส่ PIN ก่อน" : `เปลี่ยนประเภทไม่สำเร็จ: ${err.message}`);
    return false;
  } finally {
    dc.kindBusy = false;
    dcLockForm(false);
    if (changed) renderDocument();                              // the head, the form of the new kind and the paper with its number placeholder
    else aiButtonState();
  }
}

// The form and the paper's buttons on screen, read-only while the kind changes (on = false gives back exactly what it took).
function dcLockForm(on) {
  if (!on) { for (const n of dc.locked) n.disabled = false; dc.locked = []; return; }
  for (const id of ["docForm", "docActions"]) {
    const box = $(id);
    if (!box || !box.querySelectorAll) continue;
    for (const n of box.querySelectorAll("input, textarea, select, button")) if (!n.disabled) { n.disabled = true; dc.locked.push(n); }
  }
}

// ------------------------------------------------------------------ AI drafting: a short note -> เรื่อง + the body, put into the form only
function aiBox() {
  const c = dc.cur;
  const ready = !dc.opts || dc.opts.ai !== false;
  const note = el("textarea", { rows: "2", maxlength: "1000", placeholder: c.doc_type === "memo" ? "เช่น ขึ้นค่าแรง 357 -> 400 ตั้งแต่ 26/12 ทำงานดี ผ่านทดลองงาน"
    : c.doc_type === "letter" ? "เช่น แจ้งร้านตัวอย่างการค้า ปรับราคาน้ำแข็งหลอดใหญ่ 1 ม.ค. 70 เพราะค่าไฟขึ้น" : "เช่น หยุดปีใหม่ 1 ม.ค. 70 วันเดียว 31 ธ.ค. หน้าโรงปิด 15.00 น." });
  note.value = dc.aiNote;
  note.addEventListener("input", () => { dc.aiNote = note.value; });
  const btn = el("button", { class: "btn small primary", type: "button", id: "dcAiBtn", text: dc.aiBusy ? "กำลังร่าง…" : "ให้ AI ร่างเรื่องและเนื้อหา", disabled: !ready || !!dc.aiBusy || !!dc.kindBusy, onclick: aiDraft });
  return el("div", { class: "dcfield dc-ai" }, el("label", { text: "สรุปสั้น ๆ ให้ AI ร่าง" }), note,
    el("div", { style: "display:flex;gap:8px;align-items:center;flex-wrap:wrap;margin-top:6px" }, btn,
      el("span", { class: "muted small", text: ready ? "AI เขียนลงในช่องด้านล่างให้แก้ต่อ — ยังไม่บันทึกและไม่ออกเอกสารจนกว่าจะกดเอง" : "ยังไม่ได้ตั้งค่า ANTHROPIC_API_KEY บนเซิร์ฟเวอร์" })),
    el("p", { class: "error", id: "dcAiError", hidden: true }), ...aiResult());
}

// a paper without the AI box (หนังสือเตือน) made from the AI's answer on another paper: what the AI assumed, still shown (review 4)
function aiNotesOnly() {
  const parts = aiResult();
  return parts.length ? el("div", { class: "dcfield dc-ai" }, ...parts) : null;
}

// what the AI's last answer says, under the box: the paper it should be (one button) and what it assumed
function aiResult() {
  const a = dc.aiOut, c = dc.cur;
  if (!a || a.paper !== c.id) return [];
  const parts = [];
  if (a.sw && a.out) {
    const o = a.out, sw = a.sw;
    const preview = el("details", { class: "small" }, el("summary", { text: "ดูร่างที่ AI เขียน" }),
      o.subject ? el("div", {}, el("b", { text: "เรื่อง " }), o.subject) : null, o.to ? el("div", {}, el("b", { text: "เรียน " }), o.to) : null,
      el("div", { class: "dc-ai-preview", text: o.body }));
    const gone = !!(sw.employee && sw.employee.left);
    const what = sw.label ? `AI เห็นว่าเรื่องนี้ควรเป็น${DC_TYPE_LABEL[sw.kind]}${sw.employee ? `ของ ${sw.employee.display_name} (${sw.employee.code})` : ""} — ยังไม่ได้ใส่ร่างลงใน${c.type_label}ฉบับนี้` : sw.hint;
    parts.push(el("div", { class: "dc-ai-switch" }, el("div", { class: "small", text: what }),
      sw.label && !gone ? el("button", { class: "btn small primary", type: "button", id: "dcAiSwitch", text: sw.label, disabled: !!dc.aiBusy, onclick: aiSwitch }) : null,
      sw.label && !gone ? el("div", { class: "muted small", text: dcUntouched(c, dc.draft) ? `${c.type_label}ฉบับนี้ยังว่างอยู่ (ยังไม่มีเลขที่) — จะลบทิ้งให้เมื่อสร้างฉบับใหม่` : `${c.type_label}ฉบับนี้บันทึกและคงไว้ตามเดิม` }) : null,
      gone ? el("div", { class: "small", style: "color:var(--warn)", text: "คนนี้ลาออกแล้ว — ออกเอกสารใหม่ให้ไม่ได้" }) : null,
      preview, el("button", { class: "btn small", type: "button", id: "dcAiHere", text: `ใส่ลง${c.type_label}ฉบับนี้แทน`, disabled: !!dc.aiBusy, onclick: aiUseHere })));
  }
  if (a.assumptions.length) parts.push(el("div", { class: "dc-ai-notes" }, el("div", { class: "small", style: "font-weight:600", text: "สิ่งที่ AI สมมติ — ตรวจก่อนออกเอกสาร" }),
    el("ul", { class: "small" }, ...a.assumptions.map((t) => el("li", { text: t })))));
  return parts;
}

// The AI's answer against the paper on screen. Pure. null = it belongs here (written into the form); {kind, employee, label} = make that paper
// instead; {hint} = no one to make it for (a memo needs an employee) -- also on this very kind of paper when the AI could not settle who
// (employee_unsure: two สมชาย, or someone not found), so a note about another person never lands in this person's memo.
function dcAiSwitch(cur, out) {
  const kind = out && DC_TYPE_LABEL[out.kind] ? out.kind : cur.doc_type;
  const label = DC_TYPE_LABEL[kind];
  if (DC_EMP_KINDS.includes(kind)) {
    const e = out && out.employee;
    if (!e) {
      if (kind === cur.doc_type && !(out && out.employee_unsure)) return null;
      return { hint: kind === cur.doc_type ? `AI ไม่แน่ใจว่าเรื่องนี้เป็นของพนักงานคนไหน (ดูสิ่งที่ AI สมมติด้านล่าง) — ยังไม่ได้ใส่ร่างลงใน${label}ฉบับนี้`
        : `AI เห็นว่าเรื่องนี้ควรเป็น${label} แต่ไม่รู้ว่าเป็นพนักงานคนไหน — สร้างจากปุ่ม “+ ${label}” ที่หน้ารายการเอกสาร แล้วให้ AI ร่างอีกครั้ง` };
    }
    if (kind === cur.doc_type && e.id === cur.employee_id) return null;
    return { kind, employee: e, label: `เปลี่ยนเป็น${label}ของ ${e.display_name} (${e.code})` };
  }
  return kind === cur.doc_type ? null : { kind, employee: null, label: `เปลี่ยนเป็น${label}` };
}

// a draft nobody has written anything on yet (neither saved nor in the form): safe to remove when the AI's paper replaces it. Pure.
function dcUntouched(c, d) {
  if (!c || c.status !== "draft" || c.number) return false;
  const keys = ["body", "offence", "punishment", "attachments", ...(c.doc_type === "letter" ? ["to"] : [])];
  const filled = (x) => !!x && (!!String(x.subject || "").trim() || !!x.loan_id || keys.some((k) => !!String((x.content || {})[k] || "").trim()));
  return !filled(c) && !filled(d);
}

function aiButtonState() {                                     // the buttons of the form on screen now (a redraw makes new ones)
  const b = $("dcAiBtn");
  if (b) {
    b.disabled = !!dc.aiBusy || !!dc.kindBusy || !!(dc.opts && dc.opts.ai === false);
    b.textContent = dc.aiBusy ? "กำลังร่าง…" : "ให้ AI ร่างเรื่องและเนื้อหา";
  }
  for (const id of ["dcAiSwitch", "dcAiHere", "dcKind"]) { const s = $(id); if (s) s.disabled = !!dc.aiBusy || !!dc.kindBusy; }
}

function aiFill(cur, kind, out) {                              // the answer into the form of this paper
  if (kind === "warning") { cur.content.offence = out.body || ""; return; }     // a warning keeps its standard เรื่อง
  cur.subject = out.subject || cur.subject;
  cur.content.body = out.body || "";
  if (kind === "letter") {
    if (out.to) cur.content.to = out.to;
    cur.content.attachments = out.attachments || "";
  }
  if (kind === "memo") cur.content.preset = cur.content.preset || "general";
}

async function aiDraft() {
  const c = dc.cur, d = dc.draft;
  if (!d || dc.aiBusy || dc.kindBusy) return;
  if (!dc.aiNote.trim()) { showErr("dcAiError", "พิมพ์สรุปสั้น ๆ ก่อน"); return; }
  if ((d.subject || (d.content.body || "").trim()) && !confirm("ให้ AI เขียนเรื่องและเนื้อหาใหม่แทนที่พิมพ์ไว้?")) return;
  const ticket = ++dc.aiTicket;
  dc.aiBusy = ticket;
  aiButtonState();
  showErr("dcAiError", "");
  let out = null, error = null;
  try {
    out = await api("/api/documents/ai-draft", jsonOpts("POST", { doc_type: c.doc_type, summary: dc.aiNote, employee_id: c.employee_id || null, branch: d.branch || c.branch }));
  } catch (err) { error = err; }
  finally { if (dc.aiBusy === ticket) dc.aiBusy = 0; }          // never left "busy", whatever happened meanwhile
  // still the same paper, still a draft? (saving it meanwhile -- บันทึกร่าง, ดาวน์โหลด Excel, หัวกระดาษ -- may have made a new draft object)
  const cur = dc.cur && dc.cur.id === c.id ? dc.draft : null;
  if (!cur) return;                                             // another paper is open, or this one was issued: nowhere to put it
  if (error) {
    aiButtonState();
    showErr("dcAiError", error.status === 423 ? "ล็อกอยู่ — ใส่ PIN ก่อน" : error.message);
    return;
  }
  const sw = dcAiSwitch(dc.cur, out);                           // the paper as it is now
  dc.aiOut = { paper: c.id, out, assumptions: Array.isArray(out.assumptions) ? out.assumptions : [], sw };
  if (!sw) aiFill(cur, dc.cur.doc_type, out);                   // another paper's words stay out of this one until the owner says so
  renderDocForm();
  renderDocPaper();
}

function aiUseHere() {                                          // "ใส่ลงฉบับนี้แทน": the owner keeps this paper after all
  const a = dc.aiOut;
  if (!a || !a.out || !dc.draft || a.paper !== dc.cur.id || dc.aiBusy) return;     // not while the switch is making the other paper
  aiFill(dc.draft, dc.cur.doc_type, a.out);
  a.sw = null;
  renderDocForm();
  renderDocPaper();
}

// "เปลี่ยนเป็นบันทึกข้อความของ ...": a new DRAFT of the right kind carrying the AI's words (nothing issued); this paper is saved as it is on
// screen (what was typed and not yet saved is not lost, review 3) and kept, or removed when it is a draft nobody wrote on. The new paper opens
// with the AI's assumptions still shown. Nobody who left: the server would refuse, so there is no button (review 7).
async function aiSwitch() {
  const a = dc.aiOut, c = dc.cur;
  if (!a || !a.sw || !a.sw.label || !a.out || a.paper !== c.id || dc.aiBusy || dc.kindBusy || (a.sw.employee && a.sw.employee.left)) return;
  const o = a.out, sw = a.sw, branch = (dc.draft && dc.draft.branch) || c.branch || "สระบุรี";
  const body = sw.kind === "memo" ? { doc_type: "memo", employee_id: sw.employee.id, subject: o.subject, content: { body: o.body, preset: "general" } }
    : sw.kind === "warning" ? { doc_type: "warning", employee_id: sw.employee.id, content: { offence: o.body } }
    : sw.kind === "letter" ? { doc_type: "letter", branch, subject: o.subject, content: { to: o.to || "", attachments: o.attachments || "", body: o.body } }
    : { doc_type: "announcement", branch, subject: o.subject, content: { body: o.body } };
  const ticket = ++dc.aiTicket;
  dc.aiBusy = ticket;
  aiButtonState();
  showErr("dcAiError", "");
  try {
    const empty = dcUntouched(c, dc.draft);
    if (!empty && dc.draft && !(await saveDraft(true))) {
      if (dc.cur && dc.cur.id === c.id) showErr("dcAiError", `บันทึก${c.type_label || DC_TYPE_LABEL[c.doc_type]}ฉบับนี้ไม่สำเร็จ — ยังไม่ได้สร้าง${DC_TYPE_LABEL[sw.kind]}`);
      return;
    }
    if (!dc.cur || dc.cur.id !== c.id) return;                  // another paper was opened meanwhile
    const made = await api("/api/documents", jsonOpts("POST", body));
    if (empty && dc.cur && dc.cur.id === c.id && dcUntouched(dc.cur, dc.draft)) {
      try { await api(`/api/documents/${c.id}`, { method: "DELETE" }); } catch (e) { /* kept: an empty draft does no harm */ }
    }
    dc.aiCarry = { id: made.id, note: dc.aiNote, assumptions: a.assumptions };
    goHash(`#document=${made.id}`);
  } catch (err) {
    showErr("dcAiError", err.status === 423 ? "ล็อกอยู่ — ใส่ PIN ก่อน" : `สร้าง${DC_TYPE_LABEL[sw.kind]}ไม่สำเร็จ: ${err.message}`);
  } finally {
    if (dc.aiBusy === ticket) dc.aiBusy = 0;
    aiButtonState();
  }
}

// ------------------------------------------------------------------ Excel: the server builds the file (app/doc_excel.py)
async function downloadExcel(btn) {
  if (dc.draft && !(await saveDraft(true))) return;              // the file is made from what is saved
  if (btn) btn.disabled = true;
  try {
    if (!isPlainAscii(state.token)) throw new Error(NOT_ENGLISH_KEYS);
    const pin = hrPinValue();
    const res = await fetch(`/api/documents/${dc.cur.id}/file.xlsx`, { headers: { "X-App-Token": state.token, ...(pin ? { "X-HR-Pin": pin } : {}) } });
    if (!res.ok) { let msg = `HTTP ${res.status}`; try { msg = (await res.json()).detail || msg; } catch (e) { /* not json */ } throw new Error(msg); }
    const cd = res.headers.get("Content-Disposition") || "";
    const m = /filename\*=UTF-8''([^;]+)/i.exec(cd);
    let name = `${dc.cur.type_label}.xlsx`;
    if (m) { try { name = decodeURIComponent(m[1]); } catch (e) { /* keep the plain name */ } }
    const u = URL.createObjectURL(await res.blob());
    const a = el("a", { href: u, download: name });
    document.body.append(a); a.click(); a.remove();
    setTimeout(() => URL.revokeObjectURL(u), 5000);
  } catch (err) { showErr("docDetailError", `ดาวน์โหลดไม่สำเร็จ: ${err.message}`); }
  finally { if (btn) btn.disabled = false; }
}

function statusCard() {
  const c = dc.cur;
  const rows = [kvAll("สถานะ", "", dcStatusBadge(c)), kvAll("เลขที่", c.number), kvAll("วันที่ในเอกสาร", c.date_text), c.issued_at ? kvAll("ออกเมื่อ", dcLong(c.issued_at.slice(0, 10))) : null,
    c.acknowledged_date ? kvAll(c.status === "refused" ? "ปฏิเสธลงนามเมื่อ" : "เซ็นรับทราบเมื่อ", dcLong(c.acknowledged_date)) : null, c.witnesses ? kvAll("พยาน", c.witnesses) : null, kvAll("หมายเหตุ", c.notes)];
  const btn = (text, onclick, cls = "") => el("button", { class: `btn small${cls ? ` ${cls}` : ""}`, type: "button", text, onclick });
  const acts = c.status === "cancelled" || dcIsCompany(c) ? [] : [btn("พนักงานเซ็นรับทราบแล้ว", () => acknowledge("signed"), "primary"), btn("ปฏิเสธลงนาม (ใส่พยาน)", () => acknowledge("refused")),
    c.status === "issued" ? null : btn("กลับเป็นรอเซ็น", () => acknowledge("issued"))].filter(Boolean);
  return el("section", { class: "card" }, el("h3", { text: "สถานะเอกสาร" }), ...rows.filter(Boolean),
    el("div", { class: "tk-link", style: "display:flex;gap:8px;flex-wrap:wrap" }, ...acts), c.status === "issued" && !dcIsCompany(c) ? el("p", { class: "muted small", text: "พิมพ์ → ให้พนักงานเซ็นบนกระดาษ → กดปุ่ม “พนักงานเซ็นรับทราบแล้ว” (หรือ “ปฏิเสธลงนาม” พร้อมชื่อพยาน)" }) : null);
}

// ------------------------------------------------------------------ the paper
function dcFill(text, snap) {                                   // {ชื่อ} {รหัส} ... in a memo's words
  const e = snap.employee, l = snap.loan;
  if (!e) return text || "";                                    // a letter / announcement: no one's name to put in
  const map = { "{ชื่อ}": e.display_name, "{รหัส}": e.code, "{ตำแหน่ง}": e.position, "{สาขา}": e.branch, "{ยอดเงิน}": l ? lnMoney(l.amount) : "…", "{เริ่มหัก}": l && l.first_month ? dcLong(`${l.first_month}-01`).replace(/^1 /, "") : "…" };
  return Object.entries(map).reduce((s, [k, v]) => s.split(k).join(v), text || "");
}

function loanTable(l) {
  if (!l || !l.schedule.length) return null;
  let left = l.amount;
  return el("table", { class: "dp-table" }, el("thead", {}, el("tr", {}, ...["เดือนที่หัก", "ยอดหัก (บาท)", "คงเหลือ"].map((t) => el("th", { text: t })))),
    el("tbody", {}, ...l.schedule.map((r) => { left = Math.round((left - r.amount) * 100) / 100; return el("tr", {}, el("td", { text: `${THAI_MONTHS_FULL[+r.month.slice(5) - 1]} ${+r.month.slice(0, 4) + 543}` }), el("td", { class: "r", text: lnMoney(r.amount) }), el("td", { class: "r", text: lnMoney(Math.max(left, 0)) })); })));
}

function sigBlock(c, snap, withSig, lead) {
  return el("div", { class: "dp-sig" }, lead ? el("div", { text: lead }) : null,
    el("div", { class: "dp-sigline" }, el("span", { text: "ลงชื่อ" }), el("span", { class: "dp-signame" }, withSig && dc.sig ? el("img", { src: dc.sig, alt: "" }) : null)),
    el("div", { text: `(${snap.signer.name})` }), el("div", { text: snap.signer.title }));
}

function ackBlock(snap, lines) {
  return el("div", { class: "dp-sig" }, ...lines.map((t) => el("div", { text: t })), el("div", { class: "dp-sigline" }, el("span", { text: "ลงชื่อ" }), el("span", { class: "dp-signame" })),
    el("div", { text: `(${snap.employee.display_name})` }), el("div", { text: "พนักงาน" }));
}

function buildPaper(c) {
  const snap = c.render, head = snap.letterhead, b = dcBe(c.doc_date), co = c.content || {};
  const paper = el("div", { class: "docpaper", id: "docPaper" },
    el("div", { class: "dp-letterhead" }, el("div", { class: "dp-co", text: head.name }), el("div", { text: head.address }), el("div", { text: head.phone })), el("hr", { class: "dp-rule" }));
  if (c.doc_type === "warning") {
    const lv = c.warning_level;
    dcAppend(paper, el("div", { class: "dp-title", text: lv === 0 ? "บันทึกการตักเตือนด้วยวาจา" : "หนังสือเตือน" }),
      lv ? el("div", { class: "dp-center", text: lv === 3 ? "(เตือนครั้งสุดท้าย)" : `(เตือนเป็นลายลักษณ์อักษร ครั้งที่ ${lv})` }) : null,
      el("div", { class: "dp-right", text: b ? `วันที่ ${b.d} เดือน ${b.m} พ.ศ. ${b.y}` : "วันที่ ……" }),
      dpRow("เรื่อง", c.subject), dpRow("เรียน", snap.employee.display_name), dpRow("", `รหัสพนักงาน ${snap.employee.code}     ตำแหน่ง ${snap.employee.position}`),
      el("div", { class: "dp-gap" }), dpRow("วันที่กระทำผิด", co.offence_date), dpRow("ความผิด", co.offence), dpRow("การลงโทษ", co.punishment), el("div", { class: "dp-gap" }),
      el("div", { text: "จึงแจ้งมาเพื่อทราบ" }), el("div", { class: "dp-gap" }),
      sigBlock(c, snap, c.with_signature, `ในนามบริษัท สระบุรีวารีเทพ จำกัด`), el("div", { class: "dp-gap" }),
      ackBlock(snap, ["รับทราบความผิดและการลงโทษ", "โดยยอมรับว่ากระทำผิดจริง"]));
    if (co.show_witnesses) paper.append(el("div", { class: "dp-gap" }), el("div", { class: "dp-witness" }, el("div", { text: "กรณีพนักงานไม่ลงชื่อรับทราบ" }),
      el("div", { class: "dp-wrow" }, el("div", {}, el("div", { class: "dp-sigline" }, el("span", { text: "ลงชื่อ" }), el("span", { class: "dp-signame" })), el("div", { text: BLANK_NAME }), el("div", { text: "พยาน" })),
        el("div", {}, el("div", { class: "dp-sigline" }, el("span", { text: "ลงชื่อ" }), el("span", { class: "dp-signame" })), el("div", { text: BLANK_NAME }), el("div", { text: "พยาน" })))));
  } else if (dcIsCompany(c)) {
    const year = b ? b.y : "";
    const body = (co.body || "").split(/\n\s*\n/).filter((x) => x.trim()).map((p) => el("p", { class: "dp-p", text: p.trim() }));
    const signOff = (lead) => el("div", { class: "dp-sig" }, el("div", { text: lead }),
      el("div", { class: "dp-sigline", style: "justify-content:center" }, el("span", { class: "dp-signame wide" }, c.with_signature && dc.sig ? el("img", { src: dc.sig, alt: "" }) : null)),
      el("div", { text: `(${snap.signer.name})` }), el("div", { text: snap.signer.title }), el("div", { text: "บริษัท สระบุรีวารีเทพ จำกัด" }));
    if (c.doc_type === "letter") {
      dcAppend(paper, el("div", { class: "dp-meta" }, el("span", { text: `ที่ ${c.number || `สบ. ......../${year}`}` }), el("span", { text: b ? `วันที่ ${b.d} ${b.m} ${b.y}` : "วันที่ ……" })),
        dpRow("เรื่อง", c.subject), dpRow("เรียน", co.to || ""), co.attachments ? el("div", { class: "dp-row" }, el("span", { text: "สิ่งที่ส่งมาด้วย" }), el("span", { class: "dp-v", text: co.attachments })) : null,
        el("div", { class: "dp-gap" }), ...body, el("div", { class: "dp-gap" }), signOff("ขอแสดงความนับถือ"));
    } else {
      const end = "จึงประกาศมาเพื่อทราบโดยทั่วกัน";
      dcAppend(paper, el("div", { class: "dp-title", text: "ประกาศ บริษัท สระบุรีวารีเทพ จำกัด" }), el("div", { class: "dp-center", text: `ที่ ${c.number || `......../${year}`}` }),
        el("div", { class: "dp-center", style: "font-weight:700", text: `เรื่อง ${c.subject || ""}` }), el("hr", { class: "dp-rule", style: "width:30%;margin:2px auto 14px;border-top-width:1px" }),
        ...body, (co.body || "").includes(end) ? null : el("p", { class: "dp-p", text: end }), el("div", { class: "dp-gap" }),
        signOff(b ? `ประกาศ ณ วันที่ ${b.d} ${b.m} ${b.y}` : "ประกาศ ณ วันที่ ……"));
    }
  } else {
    paper.append(el("div", { class: "dp-title ul", text: "บันทึกข้อความ" }),
      el("div", { class: "dp-meta" }, el("span", { text: `เลขที่ ${c.number || `${c.branch === "แก่งคอย" ? "KK" : "SB"}......../${b ? b.y : ""}`}` }), el("span", { text: b ? `วันที่ ${b.d} ${b.m} ${b.y}` : "วันที่ ……" })),
      dpRow("เรื่อง", dcFill(c.subject, snap)), dpRow("เรียน", co.to || ""));
    const body = dcFill(co.body, snap), paras = body.split(/\n\s*\n/).filter((x) => x.trim());
    let tableDone = false;
    const table = loanTable(snap.loan);
    for (const p of paras) {
      if (p.trim() === "{ตารางหัก}") { tableDone = true; if (table) paper.append(table.cloneNode(true)); continue; }
      if (p.includes("{ตารางหัก}")) { const [a, z] = p.split("{ตารางหัก}"); tableDone = true; paper.append(el("p", { class: "dp-p", text: a.trim() })); if (table) paper.append(table.cloneNode(true)); if (z.trim()) paper.append(el("p", { class: "dp-p", text: z.trim() })); continue; }
      paper.append(el("p", { class: "dp-p", text: p.trim() }));
    }
    if (table && !tableDone) paper.append(table);
    paper.append(el("div", { class: "dp-gap" }), el("div", { class: "dp-sig" }, el("div", { text: "ขอแสดงความนับถือ" }),
      el("div", { class: "dp-sigline", style: "justify-content:center" }, el("span", { class: "dp-signame wide" }, c.with_signature && dc.sig ? el("img", { src: dc.sig, alt: "" }) : null)),
      el("div", { text: `(${snap.signer.name})` }), el("div", { text: snap.signer.title }), el("div", { text: "บริษัท สระบุรีวารีเทพ จำกัด" })));
    if (co.show_ack) paper.append(el("div", { class: "dp-gap" }), ackBlock(snap, ["ข้าพเจ้ารับทราบและยินยอมให้หักเงินตามรายการข้างต้น"]));
  }
  return paper;
}

// append / replace, leaving out what is not there (Node.append(null) would print the word "null")
function dcAppend(node, ...kids) { node.append(...kids.filter((k) => k != null)); }

function dpRow(k, v) {
  return el("div", { class: "dp-row" }, el("span", { class: "dp-k", text: k }), el("span", { class: "dp-v", text: v || "" }));
}

function renderDocPaper() {
  const box = $("docPaperBox");
  if (!box || !dc.cur) return;
  box.replaceChildren(buildPaper(dcCurrent()));
}

function printDocument() {
  if (dc.draft && !confirm("ยังเป็นร่าง (ไม่มีเลขที่) — พิมพ์เป็นตัวอย่างใช่ไหม? ถ้าจะใช้จริงให้กด “ออกเอกสาร” ก่อน")) return;
  document.body.classList.add("printing-doc");
  const done = () => { document.body.classList.remove("printing-doc"); window.removeEventListener("afterprint", done); };
  window.addEventListener("afterprint", done);
  window.print();
}

// ------------------------------------------------------------------ actions
async function onSigToggle() {
  const on = $("dcSig").checked;
  if (dc.draft) { dc.draft.with_signature = on; renderDocPaper(); return; }
  try { dc.cur = await api(`/api/documents/${dc.cur.id}/print-options`, jsonOpts("POST", { with_signature: on })); renderDocPaper(); } catch (err) { showErr("docDetailError", err.message); }
}

async function onWitnessToggle() {
  const on = $("dcWit").checked;
  if (dc.draft) { dc.draft.content.show_witnesses = on; renderDocPaper(); return; }
  try { dc.cur = await api(`/api/documents/${dc.cur.id}/print-options`, jsonOpts("POST", { show_witnesses: on })); renderDocPaper(); } catch (err) { showErr("docDetailError", err.message); }
}

function draftBody() {
  const d = dc.draft;
  const body = { doc_type: dc.cur.doc_type, employee_id: dc.cur.employee_id || null,     // the form's kind: a form of the kind before is refused (documents.update_document)
                 doc_date: d.doc_date, subject: d.subject, warning_level: d.warning_level, with_signature: d.with_signature, loan_id: d.loan_id || null, content: d.content };
  if (dcIsCompany(dc.cur)) { body.branch = d.branch || dc.cur.branch; delete body.loan_id; delete body.warning_level; }
  return body;
}

async function saveDraft(quiet) {
  const id = dc.cur.id, gen = dc.kindGen;
  const stale = () => !dc.cur || dc.cur.id !== id || dc.kindGen !== gen;
  try {
    const saved = await api(`/api/documents/${id}`, jsonOpts("PATCH", draftBody()));
    if (stale()) return false;                                  // another paper was opened, or the kind changed meanwhile: do not show this one over it
    dc.cur = saved;
    if (quiet && dc.draft) {
      // a save in the background (ดาวน์โหลด Excel, หัวกระดาษ, เงินกู้, ก่อนออกเอกสาร): the form on screen keeps writing into dc.draft,
      // so the same object stays -- replacing it would leave every later keystroke in a copy nobody saves
      renderDocPaper();
      return true;
    }
    dc.draft = dcDraftOf(dc.cur);
    if (quiet) { renderDocPaper(); return true; }
    renderDocument();
    return true;
  } catch (err) {
    if (!stale()) showErr("docDetailError", err.message);       // a save sent before a change of kind here is refused by the server: nothing to say
    return false;
  }
}

async function issueDocument() {
  if (dc.kindBusy || !(await saveDraft(true))) return;
  const run = dc.cur.doc_type === "letter" ? "ของหนังสือออกทั้งบริษัท (สบ. …/ปี)" : dc.cur.doc_type === "announcement" ? "ของประกาศทั้งบริษัท (…/ปี)" : `ของสาขา${dc.cur.branch}`;
  if (!confirm(`ออกเอกสารฉบับนี้?\n\nได้เลขที่ตามลำดับ${run} และ “แก้ไขไม่ได้อีก” (ถ้าผิดต้องยกเลิกแล้วทำใหม่)`)) return;
  try {
    dc.cur = await api(`/api/documents/${dc.cur.id}/issue`, jsonOpts("POST", {}));
    dc.draft = null;
    renderDocument();
  } catch (err) { showErr("docDetailError", err.message); }
}

async function deleteDraft() {
  if (!confirm("ลบร่างนี้?")) return;
  try { await api(`/api/documents/${dc.cur.id}`, { method: "DELETE" }); goHash("#documents"); } catch (err) { showErr("docDetailError", err.message); }
}

async function cancelDocument() {
  const note = prompt(`ยกเลิก ${dc.cur.type_label} ${dc.cur.number}?\n(เก็บไว้ในประวัติ ไม่นับเป็นการเตือนอีก) — เหตุผล:`);
  if (note === null) return;
  try { dc.cur = await api(`/api/documents/${dc.cur.id}/cancel`, jsonOpts("POST", { note })); renderDocument(); } catch (err) { showErr("docDetailError", err.message); }
}

async function duplicateDocument() {
  try { const d = await api(`/api/documents/${dc.cur.id}/duplicate`, jsonOpts("POST", {})); goHash(`#document=${d.id}`); } catch (err) { showErr("docDetailError", err.message); }
}

async function acknowledge(kind) {
  const body = { kind };
  if (kind !== "issued") {
    const date = prompt("วันที่ (ค.ศ. เช่น 2026-10-26) — เว้นว่าง = วันนี้", todayISO());
    if (date === null) return;
    body.date = date.trim() || todayISO();
  }
  if (kind === "refused") {
    const w = prompt("ชื่อพยานที่รับรู้การปฏิเสธลงนาม (คั่นด้วย ,)");
    if (!w) return;
    body.witnesses = w;
  }
  try { dc.cur = await api(`/api/documents/${dc.cur.id}/acknowledge`, jsonOpts("POST", body)); renderDocument(); } catch (err) { showErr("docDetailError", err.message); }
}

// ------------------------------------------------------------------ on a person's page
async function renderEmployeeDocs(person) {
  const box = document.getElementById("empDocsBox");
  if (!box) return;
  try {
    const d = await api(`/api/documents?employee_id=${person.id}`);
    if (!d.ready) { box.replaceChildren(el("p", { class: "muted small", text: "ต้องรัน schema_v24.sql ก่อนจึงใช้เอกสารได้" })); return; }
    const counting = d.documents.filter((x) => x.doc_type === "warning" && ["issued", "signed", "refused"].includes(x.status));
    box.replaceChildren(
      el("div", { class: "hstats" }, hStat(counting.length, "ใบเตือนที่ออกแล้ว", counting.length >= 2 ? "warn" : ""), hStat(d.documents.filter((x) => x.doc_type === "memo" && x.status !== "cancelled").length, "บันทึกข้อความ")),
      d.documents.length ? el("ul", { class: "hlist" }, ...d.documents.map((x) => el("li", { class: "hrow", style: "cursor:pointer", onclick: () => goHash(`#document=${x.id}`) },
        el("span", { class: "hrow-main", text: `${x.type_label}${x.warning_level != null && x.doc_type === "warning" ? ` · ${dcLevelShort(x.warning_level)}` : ""} · ${x.date_text}${x.number ? ` · ${x.number}` : ""}` }),
        el("span", { class: "hrow-side muted small", text: x.status_label })))) : el("p", { class: "muted small", text: "ไม่มีเอกสาร" }),
      el("div", { style: "display:flex;gap:8px;flex-wrap:wrap" }, el("button", { class: "btn small", type: "button", text: "+ ใบเตือน", onclick: () => newDocument("warning", person.id) }),
        el("button", { class: "btn small", type: "button", text: "+ บันทึกข้อความ", onclick: () => newDocument("memo", person.id) })));
  } catch (err) {
    box.replaceChildren(el("p", { class: "muted small", text: err.status === 423 ? "ล็อกอยู่ (ใส่ PIN)" : err.message }));
  }
}

// ------------------------------------------------------------------ init
function initDocuments() {
  $("dcSearch").addEventListener("input", renderDocuments);
  for (const id of ["dcType", "dcStatus"]) $(id).addEventListener("change", renderDocuments);
  $("dcClear").addEventListener("click", clearDocFilters);
  $("dcNewWarning").addEventListener("click", () => newDocument("warning"));
  $("dcNewMemo").addEventListener("click", () => newDocument("memo"));
  $("dcNewLetter").addEventListener("click", () => newDocument("letter"));
  $("dcNewAnnouncement").addEventListener("click", () => newDocument("announcement"));
  $("docSigFile").addEventListener("change", (e) => uploadSignature(e.target.files[0]));
  $("dcBack").addEventListener("click", () => goHash("#documents"));
}
