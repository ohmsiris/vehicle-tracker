"use strict";

// บัญชี › ลงข้อมูล › ตรวจเอกสารก่อนลงบัญชี (#accounts-in/check=<file id>; owner, 28 Nov 2026): an AI-read mid / end-of-month expense
// paper checked BEFORE ลงบัญชี on a whole page instead of the small dialog -- "checking after ลงบัญชี is a mess":
//   * each page's scan beside the lines read from it (the picture stays in view while the lines scroll; click it to zoom);
//   * fixed straight away: วันที่, รายการ (names too), บาท, บัญชี, รถ; ลบ a misread line (เอาคืน brings it back); + เพิ่มบรรทัด a missed one;
//   * ไปที่, a column of its own: where every line will go (an account and truck, already on the cash-fuel page, a note, deleted).
//     Lines that are not booked are greyed and grouped at the bottom of their page, the reason in ไปที่ -- never glued onto the text;
//   * ใบเบิกกลางเดือน (29 Nov 2026): the per-person table (รหัส, ยอดเบิก, ส่วนกลาง, ความผิด, อุปกรณ์) fixed the same way, under its page;
//   * บันทึกในพนักงาน (app/inbox_hr.py): HR pages and staff loans recorded straight away, each item by its own buttons (bottom of file);
//   * บันทึกการแก้ (Ctrl+S) sends every fix at once (POST /api/accounts/inbox/<id>/edits, app/inbox.save_edits: the preview is rebuilt
//     with them, a booked file is booked again with them); ลงบัญชี books exactly what is left, and waits while a fix is not saved.
// Every other file keeps the dialog (inbox.js ibxPreview). Loaded after inbox.js (ibxBadge, ibxRun, ibxSuperseded ... at call time).

const ick = { id: null, f: null, page: null, saved: null, draft: null, version: null, msg: null, seq: 0, wired: false, editable: false, ro: null };
const ICK_MONEY = new Set(["expense", "fuel", "advance"]);        // pages whose lines are booked (acc_docs.build)
const ICK_ADDABLE = new Set(["expense", "fuel"]);                 // pages a missed line can be added to (as the AI read them)
const ICK_LINE = new Set(["book", "cashfuel", "copy", "deleted"]);        // rows that are lines of a page (noted rows are about a page)
const ICK_FIELDS = ["date", "text", "amount", "account", "vehicle_id"];
const ICK_UNSURE = /\s*\(อ่านไม่ชัด\)/g;
const ICK_DEST_NAME = { 1500: "เงินเบิกล่วงหน้า", 1510: "เงินกู้พนักงาน" };
const ICK_PARTS = { expense: "รายการเบิก", fuel: "น้ำมัน", advance: "เบิกล่วงหน้า" };
const ICK_LEAVE = "มีการแก้ที่ยังไม่ได้บันทึก — ออกจากหน้านี้โดยไม่บันทึกไหม?";
const ICK_TRUCK_ACC = ["6100", "6110", "6120", "6130"];

// ---------------------------------------------------------------- pure helpers (tests/test_inbox_check_page.py runs them in Node)
const ickNum = (v) => { const n = parseFloat(String(v ?? "").replace(/,/g, "")); return Number.isFinite(n) ? n : NaN; };
const ickEmpty = () => ({ edits: {}, added: [], rows: {}, work: {} });

// a copy of preview.line_edits the page can change freely (rows: the per-person tables of the advance pages, owner 29 Nov 2026)
function ickCopy(le) {
  const src = le && typeof le === "object" ? le : {};
  const edits = {};
  for (const [k, v] of Object.entries(src.edits || {})) if (v && typeof v === "object") edits[k] = { ...v };
  const rows = {};
  for (const [n, pe] of Object.entries(src.rows && typeof src.rows === "object" ? src.rows : {})) {
    if (!pe || typeof pe !== "object") continue;
    const e = {};
    for (const [i, v] of Object.entries(pe.edits || {})) if (v && typeof v === "object") e[i] = { ...v };
    rows[n] = { edits: e, added: (Array.isArray(pe.added) ? pe.added : []).filter((a) => a && typeof a === "object").map((a) => ({ ...a })) };
    const drop = ickDropOf(pe);
    if (drop.length) rows[n].drop = drop;
  }
  return { edits, added: (Array.isArray(src.added) ? src.added : []).filter((a) => a && typeof a === "object").map((a) => ({ ...a })), rows,
    work: ickWorkCopy(src.work) };
}

// ---- the per-person table of an advance page (owner, 29 Nov 2026: "and how do I edit the numbers"; app/payroll.py edit_page)
// drop: the page's booked lines no row is (advance_pairs rest_lines) taken away by the owner (review, 29 Nov 2026) -- line indexes
const ickDropOf = (pe) => [...new Set((Array.isArray((pe || {}).drop) ? pe.drop : []).filter((j) => Number.isInteger(j)))].sort((a, b) => a - b);
// may this viewer fix the table? Its numbers are the pay page's advances and deductions: only who may see pay (inbox.get can_edit_rows)
// ick.workable: a time sheets file (papers; owner, 27 Dec 2026) -- nothing of it is booked, but its drivers' trip sheets are the pay
// page's and their rows are fixed here like a month-end file's
const ickRowsEd = () => (!!ick.editable || !!ick.workable) && !(ick.f && ick.f.can_edit_rows === false);
const ICK_ROW_NUMS = ["amount", "common", "fault", "other"];
const ICK_ROW_FIELDS = ["code", ...ICK_ROW_NUMS];
const ICK_TOTAL_ROW = /^\s*(?:ยอด)?รวม|^\s*total/i;
const ICK_CODE = /^SB-[A-Z]{2}\d{3}$/;

// a cell of the table as it compares: a money cell blank / a dash -> "", a number -> rounded; a code upper case; ok / delete -> true
function ickRowNorm(f, v) {
  if (ICK_ROW_NUMS.includes(f)) {
    const t = String(v ?? "").replace(/[,\s]/g, "");
    if (!t.replace(/[-–—]/g, "")) return "";
    const n = Number(t);
    return Number.isFinite(n) ? Math.round(n * 100) / 100 : t;
  }
  if (f === "code") return String(v ?? "").trim().toUpperCase();
  if (f === "name") return String(v ?? "").trim().replace(/\s+/g, " ");
  if (f === "ok" || f === "delete") return !!v;
  return String(v ?? "").trim();
}
const ickRowEq = (f, a, b) => ickRowNorm(f, a) === ickRowNorm(f, b);

function ickNormVal(f, v) {
  if (f === "amount") { const n = ickNum(v); return Number.isFinite(n) ? Math.round(n * 100) / 100 : String(v ?? "").trim(); }
  if (f === "vehicle_id") return v || null;
  if (f === "page") return Number(v);
  if (f === "delete" || f === "ok") return !!v;
  return String(v ?? "").trim();
}

// the same fixes always give the same text: what decides "unsaved" (a field typed back to what it was is no fix)
function ickCanon(le) {
  const src = le || {};
  const e = {};
  for (const k of Object.keys(src.edits || {}).sort()) {
    const x = src.edits[k] || {}, o = {};
    for (const f of Object.keys(x).sort()) { if ((f === "delete" || f === "ok") && !x[f]) continue; o[f] = ickNormVal(f, x[f]); }
    if (Object.keys(o).length) e[k] = o;
  }
  const a = (src.added || []).filter((x) => x && !x._gone).map((x) => {
    const o = {};
    for (const f of Object.keys(x).sort()) if (f !== "_gone") o[f] = ickNormVal(f, x[f]);
    return o;
  }).sort((p, q) => (String(p.id) < String(q.id) ? -1 : 1));
  const r = {};                                   // the per-person tables: "<page>:<row index>" and "<page>:+<added id>"
  for (const n of Object.keys(src.rows || {}).sort()) {
    const pe = src.rows[n] || {};
    for (const i of Object.keys(pe.edits || {}).sort()) {
      const x = pe.edits[i] || {}, o = {};
      for (const f of Object.keys(x).sort()) { if ((f === "delete" || f === "ok") && !x[f]) continue; o[f] = ickRowNorm(f, x[f]); }
      if (Object.keys(o).length) r[`${n}:${i}`] = o;
    }
    for (const x of pe.added || []) {
      if (!x || x._gone) continue;
      const o = {};
      for (const f of Object.keys(x).sort()) if (f !== "_gone" && f !== "id") o[f] = ickRowNorm(f, x[f]);
      r[`${n}:+${x.id}`] = o;
    }
    for (const j of ickDropOf(pe)) r[`${n}:-${j}`] = { drop: true };
  }
  const w = ickWorkCanon(src.work);               // the work rows (บันทึกการทำงาน / ใบลงเวลา, 29 Nov 2026)
  return JSON.stringify({ e, a, ...(Object.keys(r).length ? { r } : {}), ...(Object.keys(w).length ? { w } : {}) });
}

// how many lines differ between what is saved and what is on the screen
function ickCount(saved, draft) {
  const s = JSON.parse(ickCanon(saved)), d = JSON.parse(ickCanon(draft));
  let n = 0;
  for (const k of new Set([...Object.keys(s.e), ...Object.keys(d.e)])) if (JSON.stringify(s.e[k]) !== JSON.stringify(d.e[k])) n++;
  const sa = new Map(s.a.map((x) => [x.id, JSON.stringify(x)])), da = new Map(d.a.map((x) => [x.id, JSON.stringify(x)]));
  for (const id of new Set([...sa.keys(), ...da.keys()])) if (sa.get(id) !== da.get(id)) n++;
  const sr = s.r || {}, dr = d.r || {};
  for (const k of new Set([...Object.keys(sr), ...Object.keys(dr)])) if (JSON.stringify(sr[k]) !== JSON.stringify(dr[k])) n++;
  const sw = s.w || {}, dw = d.w || {};
  for (const k of new Set([...Object.keys(sw), ...Object.keys(dw)])) if (JSON.stringify(sw[k]) !== JSON.stringify(dw[k])) n++;
  return n;
}

// what is sent to /edits: every fix, the empty ones and the lines taken out left away
function ickPayload(draft) {
  const edits = {};
  for (const [k, v] of Object.entries(draft.edits || {})) {
    const o = {};
    for (const [f, x] of Object.entries(v || {})) if (!((f === "delete" || f === "ok") && !x)) o[f] = f === "vehicle_id" ? (x || null) : x;
    if (Object.keys(o).length) edits[k] = o;
  }
  const out = { edits, added: (draft.added || []).filter((a) => !a._gone).map(({ _gone, ...a }) => ({ ...a, vehicle_id: a.vehicle_id || null })) };
  const rows = {};
  for (const [n, pe] of Object.entries(draft.rows || {})) {
    const e = {};
    for (const [i, v] of Object.entries((pe || {}).edits || {})) {
      const o = {};
      for (const [f, x] of Object.entries(v || {})) if (!((f === "delete" || f === "ok") && !x)) o[f] = x;
      if (Object.keys(o).length) e[i] = o;
    }
    const added = ((pe || {}).added || []).filter((a) => a && !a._gone).map(({ _gone, ...a }) => a);
    const drop = ickDropOf(pe);
    if (Object.keys(e).length || added.length || drop.length) rows[n] = { edits: e, added, ...(drop.length ? { drop } : {}) };
  }
  if (Object.keys(rows).length) out.rows = rows;
  const work = ickWorkPayload(draft.work);
  if (Object.keys(work).length) out.work = work;
  return out;
}

function ickEq(f, a, b) {
  if (f === "amount") { const x = ickNum(a), y = ickNum(b); return Number.isFinite(x) && Number.isFinite(y) ? Math.abs(x - y) < 0.005 : String(a ?? "").trim() === String(b ?? "").trim(); }
  if (f === "vehicle_id") return (a || "") === (b || "");
  return String(a ?? "").trim() === String(b ?? "").trim();
}

function ickOverlay(base, e) {
  const v = { ...base };
  for (const f of ICK_FIELDS) if (e && e[f] !== undefined) v[f] = f === "vehicle_id" ? (e[f] || "") : e[f];
  return v;
}

// every page of the file: what the AI read it as, what the books made of it, its rows, whether it has a picture
function ickPages(f) {
  const p = (f && f.preview) || {};
  const checks = new Map((p.page_checks || []).map((c) => [c.page, c]));
  const kinds = new Map((p.page_kinds || []).map((k) => [k.page, k]));
  const rows = ((p.batches || [])[0] || {}).rows || [];
  const imgs = p.ai_images || {};
  const reads = new Map((p.ai_pages || []).filter((x) => x && typeof x === "object").map((x) => [x.n, x]));
  const pairs = p.advance_pairs || {};
  // the bookkeeper's checked amount of a fuel line that is on the cash-fuel page already ({line key: baht}; app/acc_docs.page_totals "books")
  const books = {};
  for (const x of (p.acc_docs_batch || {}).pages || []) for (const ln of x.lines || []) { const o = (ln && ln[5]) || {}; if (o.key && o.cf_amount) books[o.key] = Number(o.cf_amount); }
  const todo = f && f.points ? new Set((f.points.open || []).flatMap((x) => x.pages || [])) : null;        // pages with something left to check
  const ns = [...new Set([...kinds.keys(), ...checks.keys(), ...rows.map((r) => r.page)])].filter((n) => n != null).sort((a, b) => a - b);
  return ns.map((n) => {
    const c = checks.get(n) || {}, k = kinds.get(n) || {};
    const kind = c.kind || k.kind || "";
    const rs = rows.filter((r) => r.page === n);
    return {
      n, kind, read_kind: k.kind || kind, kind_th: k.kind_th || c.kind_th || "", title: c.title || k.title || "",
      written: c.written_total ?? null, read_total: c.read_total ?? null, status: c.status || null, summary: c.summary || null,
      person: c.person || null, rows: rs, image: !!(imgs[String(n)] || imgs[n]),
      money: ICK_MONEY.has(kind) || rs.some((r) => ICK_LINE.has(r.dest_kind)), canAdd: ICK_ADDABLE.has(k.kind),
      wait: ickPayWaitOn(f, n),
      warn: todo ? todo.has(n) : c.status === "mismatch" || rs.some((r) => r.flag), books,
      // an advance list: its per-person table as read (rows null = read before the reader returned it) and which booked line each row is
      adv: (k.kind || kind) === "advance" ? ickAdvOf(reads.get(n), pairs[String(n)]) : null,
    };
  });
}

// an advance page's table: { rows: the read's advance_rows (null: read before them), pair: { line: [booked line amount per row], rest } }
function ickAdvOf(read, pair) {
  const has = !!read && Object.prototype.hasOwnProperty.call(read, "advance_rows");
  return { rows: has ? (Array.isArray(read.advance_rows) ? read.advance_rows : []) : null, pair: pair && Array.isArray(pair.line) ? pair : null };
}

// a money cell as app/payroll.py _amount reads it: commas and spaces dropped, NaN when there is no number
const ickRowAmt = (v) => { const t = String(v ?? "").replace(/[,\s]/g, ""); return t === "" ? NaN : Number(t); };
const ickTotalRow = (code, name) => !String(code || "").trim() && !/SB\s*[-–—_]?\s*[A-Za-z0-9]{2}\s*[-–—_]?\s*\d/i.test(String(name || ""))
  && ICK_TOTAL_ROW.test(String(name || ""));
const ickLive = (e) => !!e && Object.entries(e).some(([f, x]) => !((f === "ok" || f === "delete") && !x));

// what one row puts on the page's booked line under these fixes (pe = { edits, added } of the page), as app/payroll.py edit_page does:
// a row nobody fixed keeps its line as read; a fixed row is its own amount (fixed, else as read, else its line's); deleted -> 0
function ickAdvRowEff(pg, i, pe) {
  const raw = (pg.adv.rows || [])[i];
  const line = pg.adv.pair ? pg.adv.pair.line[i] : null;
  const e = ((pe || {}).edits || {})[String(i)];
  if (!raw || typeof raw !== "object" || !ickLive(e)) return line ?? 0;
  if (e.delete) return 0;
  const code = e.code !== undefined ? e.code : raw.code;
  if (ickTotalRow(code, raw.name)) return 0;
  if (line == null && e.amount === undefined) return 0;      // no line is this row: booked only when its ยอดเบิก is fixed (review)
  let a = e.amount !== undefined ? ickRowAmt(e.amount) : ickRowAmt(raw.amount);
  if (e.amount === undefined && !Number.isFinite(a)) a = line ?? NaN;
  return Number.isFinite(a) && a > 0 ? a : 0;
}

// the page's booked 1500 line under these fixes (null: no pairing from the server -- nothing to work out)
function ickAdvSum(pg, pe) {
  if (!pg || !pg.adv || !pg.adv.pair || !pg.adv.rows) return null;
  const drop = new Set(ickDropOf(pe));
  const loose = Array.isArray(pg.adv.pair.rest_lines) ? pg.adv.pair.rest_lines : null;
  let sum = loose ? loose.reduce((t, x) => t + (drop.has(x.i) ? 0 : Number(x.amount) || 0), 0) : Number(pg.adv.pair.rest) || 0;
  for (let i = 0; i < pg.adv.rows.length; i++) sum += ickAdvRowEff(pg, i, pe);
  for (const a of (pe || {}).added || []) {
    if (!a || a._gone || ickTotalRow(a.code, a.name)) continue;
    const x = ickRowAmt(a.amount);
    if (Number.isFinite(x) && x > 0) sum += x;
  }
  return Math.round(sum * 100) / 100;
}

// the table as the screen shows it: each read row with the fixes not saved yet laid over it, then the rows the owner added.
// v: the values shown; chg: the cells typed and not saved yet; edited: a fix of it is saved; unsure: read unsure and nobody saved a fix
// (a saved fix takes the mark away, as the server does); ok: ถูกแล้ว pressed and not saved; state row / new / deleted.
function ickAdvView(pg, draft, saved) {
  const d = draft || ickEmpty(), s = saved || ick.saved || ickEmpty();
  const dp = (d.rows || {})[pg.n] || {}, sp = (s.rows || {})[pg.n] || {};
  const out = [];
  const cols = [...ICK_ROW_FIELDS, "name"];
  const fieldsOf = (base, dE, sE) => {
    const val = (e, f) => (e && e[f] !== undefined ? e[f] : base[f]);
    return new Set(cols.filter((f) => !ickRowEq(f, val(dE, f), val(sE, f))));
  };
  ((pg.adv && pg.adv.rows) || []).forEach((r, i) => {
    if (!r || typeof r !== "object") return;
    const base = { code: r.code ?? "", name: r.name ?? "", amount: r.amount ?? "", common: r.common ?? "", fault: r.fault ?? "", other: r.other ?? "" };
    const dE = (dp.edits || {})[String(i)], sE = (sp.edits || {})[String(i)];
    const v = { ...base };
    for (const f of ICK_ROW_FIELDS) if (dE && dE[f] !== undefined) v[f] = dE[f];
    const line = pg.adv.pair ? (pg.adv.pair.line[i] ?? null) : undefined;
    const chg = fieldsOf(base, dE, sE);
    // no booked line is this row (its code and name match none): it books only once its ยอดเบิก is fixed -- ลงยอดนี้ (review, 29 Nov 2026)
    const unpaired = line === null && !ickTotalRow(v.code, base.name);
    const booked = unpaired && !!dE && dE.amount !== undefined;
    if (booked && !(sE && sE.amount !== undefined)) chg.add("amount");
    out.push({ key: String(i), i, added: false, base, v, chg, edited: ickLive(sE), ok: !!(dE && dE.ok),
      unsure: !!r.unsure && !ickLive(sE), state: dE && dE.delete ? "deleted" : "row", line, unpaired, booked,
      bookedSaved: unpaired && !!sE && sE.amount !== undefined, total: ickTotalRow(v.code, base.name) });
  });
  const blank = { code: "", name: "", amount: "", common: "", fault: "", other: "" };
  const savedAdded = (sp.added || []).filter((a) => a && typeof a === "object");
  const seen = new Set();
  for (const a of dp.added || []) {
    if (!a || typeof a !== "object") continue;
    seen.add(a.id);
    const sa = savedAdded.find((x) => x.id === a.id) || null;
    if (a._gone && !sa) continue;
    const v = { ...blank };
    for (const f of cols) if (a[f] !== undefined) v[f] = a[f];
    out.push({ key: `+${a.id}`, id: a.id, added: true, saved: sa, base: sa ? { ...blank, ...sa } : blank, v,
      chg: sa ? fieldsOf({ ...blank, ...sa }, a, sa) : new Set(cols), edited: !!sa, ok: false, unsure: false,
      state: a._gone ? "deleted" : sa ? "row" : "new", line: undefined, total: ickTotalRow(v.code, v.name) });
  }
  for (const sa of savedAdded) {                  // saved and no longer in the draft: shown struck through, เอาคืน brings it back
    if (seen.has(sa.id)) continue;
    out.push({ key: `+${sa.id}`, id: sa.id, added: true, saved: sa, base: { ...blank, ...sa }, v: { ...blank, ...sa }, chg: new Set(), edited: true,
      ok: false, unsure: false, state: "deleted", line: undefined, total: ickTotalRow(sa.code, sa.name) });
  }
  return out;
}

// the page's booked lines no row is (advance_pairs rest_lines): still booked and still an advance on the pay page, shown under the
// table so a person whose row did not match is never booked twice -- ลบ takes the line away (drop), เอาคืน brings it back
function ickAdvLoose(pg, draft, saved) {
  const d = new Set(ickDropOf(((draft || ickEmpty()).rows || {})[pg.n]));
  const s = new Set(ickDropOf((((saved || ick.saved || ickEmpty()).rows) || {})[pg.n]));
  const rest = pg.adv && pg.adv.pair && Array.isArray(pg.adv.pair.rest_lines) ? pg.adv.pair.rest_lines : [];
  return rest.map((x) => ({ key: `-${x.i}`, j: x.i, text: String(x.text || ""), amount: Number(x.amount) || 0,
    state: d.has(x.i) ? "deleted" : "loose", chg: d.has(x.i) !== s.has(x.i) }));
}

function ickAdvDrop(n, j, on) {
  const pe = ickAdvPage(n);
  const drop = new Set(ickDropOf(pe));
  if (on) drop.add(j); else drop.delete(j);
  if (drop.size) pe.drop = [...drop].sort((a, b) => a - b); else delete pe.drop;
  ickAdvTidy(n);
}

// ลงยอดนี้ on a row no line is: its ยอดเบิก as shown becomes a fix, so the row books (the same as typing it)
function ickAdvBook(n, view, on) {
  const pe = ickAdvPage(n);
  const e = { ...(pe.edits[view.key] || {}) };
  if (on) e.amount = view.v.amount; else delete e.amount;
  if (Object.keys(e).length) pe.edits[view.key] = e; else delete pe.edits[view.key];
  ickAdvTidy(n);
}

// the sums under the table: people (total rows and deleted rows left out), ยอดเบิก and the three columns as shown
function ickAdvSums(view) {
  const live = view.filter((x) => x.state !== "deleted" && !x.total);
  const out = { people: live.length };
  for (const f of ICK_ROW_NUMS) out[f] = Math.round(live.reduce((t, x) => { const n = ickRowAmt(x.v[f]); return t + (Number.isFinite(n) ? n : 0); }, 0) * 100) / 100;
  return out;
}

function ickAdvPage(n) {
  const d = ick.draft;
  d.rows = d.rows || {};
  return d.rows[n] || (d.rows[n] = { edits: {}, added: [] });
}

function ickAdvTidy(n) {
  const pe = (ick.draft.rows || {})[n];
  if (pe && !Object.keys(pe.edits || {}).length && !(pe.added || []).length && !ickDropOf(pe).length) delete ick.draft.rows[n];
}

// a cell typed in the table: kept as a fix of that row (typed back to what it was, the fix goes away)
function ickAdvSet(n, view, f, value) {
  const pe = ickAdvPage(n);
  if (view.added) {
    const a = pe.added.find((x) => x.id === view.id);
    if (a) a[f] = value;
    else if (view.saved) pe.added.push({ ...view.saved, [f]: value });
  } else {
    const e = { ...(pe.edits[view.key] || {}) };
    const saved = ((((ick.saved.rows || {})[n] || {}).edits || {})[view.key] || {})[f];
    if (saved !== undefined && ickRowEq(f, value, saved)) e[f] = saved;
    else if (saved === undefined && ickRowEq(f, value, view.base[f]) && !(f === "amount" && view.unpaired && e.amount !== undefined)) delete e[f];
    else e[f] = value;                            // (a row no line is keeps its ยอดเบิก fix: that is what books it)
    if (Object.keys(e).length) pe.edits[view.key] = e; else delete pe.edits[view.key];
  }
  ickAdvTidy(n);
}

// ถูกแล้ว (flag "ok") or ลบ (flag "delete") on a read row
function ickAdvFlag(n, view, flag, on) {
  const pe = ickAdvPage(n);
  const e = { ...(pe.edits[view.key] || {}) };
  if (on) e[flag] = true; else delete e[flag];
  if (Object.keys(e).length) pe.edits[view.key] = e; else delete pe.edits[view.key];
  ickAdvTidy(n);
}

// ลบ / เอาคืน: a read row is marked deleted; an added row not saved yet just goes, a saved one is marked gone (เอาคืน brings it back)
function ickAdvToggle(n, view) {
  if (!view.added) { ickAdvFlag(n, view, "delete", view.state !== "deleted"); return; }
  const pe = ickAdvPage(n);
  const a = pe.added.find((x) => x.id === view.id);
  if (!view.saved) pe.added = pe.added.filter((x) => x.id !== view.id);
  else if (a) { if (a._gone) delete a._gone; else a._gone = true; }
  else pe.added.push({ ...view.saved });
  ickAdvTidy(n);
}

const ickNewRowId = () => `r${Date.now().toString(36).slice(-6)}${Math.floor(Math.random() * 1296).toString(36).padStart(2, "0")}`;

// + เพิ่มคน: a person the reader missed, blank until typed (a code or a name is needed to save)
function ickAdvAdd(n) {
  const id = ickNewRowId();
  ickAdvPage(n).added.push({ id, code: "", name: "", amount: "", common: "", fault: "", other: "" });
  return id;
}

// ---- the work rows: บันทึกการทำงาน (the summary table) and the drivers' ใบลงเวลา (owner, 29 Nov 2026: "there's no place for me to edit
// what if it's wrong?"). The rows as the pay page reads them come from the server (inbox.get work_pages: app/payroll.py work_pages_view --
// a trip sheet read before its table has one row made from what the reader found); the fixes are line_edits.work, by page and row
// index, laid over them by app/payroll.py edit_work_rows.
const ICK_WORK_NUMS = ["days", "ot", "trip"];
const ICK_WORK_FIELDS = ["code", "name", ...ICK_WORK_NUMS, "note", "bonus", "off"];
const ICK_WORK_BONUS = [["", "ไม่ได้เขียน"], ["yes", "ได้"], ["no", "ไม่ได้"]];

// วันหยุด (owner, 29 Nov 2026 -- SB-KK073: off 11, 12, 13 while his rate changed on 13/11): the day numbers of the pay period he did not
// work, as the reader found them on a trip sheet's grid or as typed: "11, 12, 13", "11-13", "30-2" (the period runs 26 ... 31, 1 ... 25),
// "0" = no day off, "" = not known. -> "11, 12, 13" / "0" / "" in the period's order (comparing what is typed with what is saved), or
// the text as typed when it is not day numbers (the server says what is wrong with it).
const ickDayOrder = (n) => (n >= 26 ? n - 26 : n + 6);
function ickOffText(v) {
  if (Array.isArray(v)) {
    const ns = [...new Set(v.map(Number).filter((n) => Number.isInteger(n) && n >= 1 && n <= 31))].sort((a, b) => ickDayOrder(a) - ickDayOrder(b));
    return ns.length ? ns.join(", ") : "0";
  }
  const t = String(v ?? "").trim().replace(/[–—]/g, "-").replace(/\s*-\s*/g, "-");
  if (t === "" || t === "-") return "";
  if (t === "0" || t === "ไม่มี" || t === "ไม่หยุด") return "0";
  const order = Array.from({ length: 31 }, (_, i) => i + 1).sort((a, b) => ickDayOrder(a) - ickDayOrder(b));
  const out = [];
  for (const part of t.split(/[,\s]+/).filter(Boolean)) {
    const m = /^(\d{1,2})(?:-(\d{1,2}))?$/.exec(part);
    if (!m) return t;
    const a = Number(m[1]), b = m[2] ? Number(m[2]) : a;
    if (a < 1 || a > 31 || b < 1 || b > 31 || ickDayOrder(b) < ickDayOrder(a)) return t;
    out.push(...order.slice(order.indexOf(a), order.indexOf(b) + 1));
  }
  return ickOffText(out);
}

// a cell of a work row as it compares: numbers rounded (blank / a dash ""), a trip sheet's 1-3 digit number padded ("16" -> "016")
function ickWorkNorm(f, v) {
  if (ICK_WORK_NUMS.includes(f)) return ickRowNorm("amount", v);
  if (f === "off") return ickOffText(v);
  if (f === "code") { const c = String(v ?? "").trim().toUpperCase(); return /^\d{1,3}$/.test(c) ? c.padStart(3, "0") : c; }
  if (f === "name" || f === "note") return String(v ?? "").trim().replace(/\s+/g, " ");
  if (f === "ok" || f === "delete") return !!v;
  return String(v ?? "").trim();
}
const ickWorkEq = (f, a, b) => ickWorkNorm(f, a) === ickWorkNorm(f, b);

function ickWorkCopy(src) {
  const out = {};
  for (const [n, pe] of Object.entries(src && typeof src === "object" ? src : {})) {
    if (!pe || typeof pe !== "object") continue;
    const e = {};
    for (const [i, v] of Object.entries(pe.edits || {})) if (v && typeof v === "object") e[i] = { ...v };
    out[n] = { edits: e, added: (Array.isArray(pe.added) ? pe.added : []).filter((a) => a && typeof a === "object").map((a) => ({ ...a })) };
  }
  return out;
}

// "<page>:<row index>" and "<page>:+<added id>" -> the fix, normalised (ickCanon)
function ickWorkCanon(work) {
  const w = {};
  for (const n of Object.keys(work || {}).sort()) {
    const pe = work[n] || {};
    for (const i of Object.keys(pe.edits || {}).sort()) {
      const x = pe.edits[i] || {}, o = {};
      for (const f of Object.keys(x).sort()) { if ((f === "delete" || f === "ok") && !x[f]) continue; o[f] = ickWorkNorm(f, x[f]); }
      if (Object.keys(o).length) w[`${n}:${i}`] = o;
    }
    for (const x of pe.added || []) {
      if (!x || x._gone) continue;
      const o = {};
      for (const f of Object.keys(x).sort()) if (f !== "_gone" && f !== "id") o[f] = ickWorkNorm(f, x[f]);
      w[`${n}:+${x.id}`] = o;
    }
  }
  return w;
}

function ickWorkPayload(work) {
  const out = {};
  for (const [n, pe] of Object.entries(work || {})) {
    const e = {};
    for (const [i, v] of Object.entries((pe || {}).edits || {})) {
      const o = {};
      for (const [f, x] of Object.entries(v || {})) if (!((f === "delete" || f === "ok") && !x)) o[f] = x;
      if (Object.keys(o).length) e[i] = o;
    }
    const added = ((pe || {}).added || []).filter((a) => a && !a._gone).map(({ _gone, ...a }) => a);
    if (Object.keys(e).length || added.length) out[n] = { edits: e, added };
  }
  return out;
}

// the work page of a page as the server gives it ({ kind: "table" | "trip", rows, codes, added, compare, differ, unused }), or null
const ickWorkOf = (f, n) => (((f || {}).work_pages || {})[String(n)]) || null;

// อ่านหน้านี้ใหม่ drops the page's saved table / work-row fixes: someone who may not change them cannot press it there (the server
// refuses it too, app/inbox.py _keep_fixed_pages -- review, 29 Nov 2026)
const ickCanReread = (n) => ickRowsEd() || (!((ick.saved || {}).rows || {})[n] && !((ick.saved || {}).work || {})[n]);

// the work rows as the screen shows them: each row as read with the fixes not saved yet laid over it, then the rows the owner added --
// as ickAdvView: v the values shown, chg the cells typed and not saved, edited a fix is saved, unsure read unsure (or made from the
// page's description: derived) and nobody saved a fix, ok ถูกแล้ว pressed and not saved, state row / new / deleted; code = the staff
// code the server matched the row to, compare = the other paper's figures for him (differ: they disagree).
// how the pay page reads a แก่งคอย person's papers (pay_watch.people: app/payroll.py watch_rows), by staff code
const ickPayWho = (code) => ((((ick.f || {}).pay_watch || {}).people) || {})[code] || null;

// His written days against the days left once his days off are taken from the period (owner, 29 Dec 2026, สมชาย: 30 written, 5 days off
// listed): the pay page's kk_days, worked out again as the owner types. One ถูกแล้ว confirms the days written -- days_ok keeps which two
// figures it was pressed on (app/payroll.py days_asked), so either one edited later asks again. A press made before this was shown does not
// count. -> null (they agree / nothing to compare) | { sig, ok, split, text }. Pure.
function ickDaysGap(v, who, okSig) {
  if (!who || !who.first || who.src === "slip") return null;
  const off = ickOffText(v.off), days = ickRowNorm("amount", v.days);
  if (off === "" || typeof days !== "number") return null;
  const gone = new Set(off === "0" ? [] : off.split(", ").map(Number));
  let left = 0, span = 0;
  for (let d = new Date(`${who.first}T00:00:00Z`); d <= new Date(`${who.last}T00:00:00Z`); d.setUTCDate(d.getUTCDate() + 1)) { span++; if (!gone.has(d.getUTCDate())) left++; }
  if (left === days || (off === "0" && days > span)) return null;
  const sig = `${days}|${off}`, ok = okSig === sig && !who.split;
  return { sig, ok, split: !!who.split, text: ok ? `ยืนยันแล้ว ${days} วัน (วันหยุด ${off} เหลือ ${left} วัน)`
    : `เขียน ${days} วัน แต่หักวันหยุด (${off}) เหลือ ${left} วัน — ${who.split ? "อัตราเปลี่ยนกลางงวด ต้องแก้ วัน หรือ วันหยุด ให้ตรงกัน" : `ถ้า ${days} วันถูก กด ถูกแล้ว · ถ้าไม่ใช่ แก้ วัน หรือ วันหยุด`}` };
}

function ickWorkView(n, wp, draft, saved) {
  const d = draft || ickEmpty(), s = saved || ick.saved || ickEmpty();
  const dp = ((d.work || {})[n]) || {}, sp = ((s.work || {})[n]) || {};
  const out = [];
  const fieldsOf = (base, dE, sE) => {
    const val = (e, f) => (e && e[f] !== undefined ? e[f] : base[f]);
    return new Set(ICK_WORK_FIELDS.filter((f) => !ickWorkEq(f, val(dE, f), val(sE, f))));
  };
  const blank = { code: "", name: "", days: "", ot: "", trip: "", note: "", bonus: "", off: "" };
  ((wp && wp.rows) || []).forEach((r, i) => {
    if (!r || typeof r !== "object") return;
    const base = { ...blank };
    for (const f of ICK_WORK_FIELDS) if (r[f] !== undefined && r[f] !== null) base[f] = r[f];
    const dE = (dp.edits || {})[String(i)], sE = (sp.edits || {})[String(i)];
    const v = { ...base };
    for (const f of ICK_WORK_FIELDS) if (dE && dE[f] !== undefined) v[f] = dE[f];
    const code = ((wp.codes || [])[i]) || "", who = ickPayWho(code), gap = ickDaysGap(v, who, dE && dE.days_ok);
    // read unsure, yet pay asks nothing of this row (its figures agree with the other paper, or his time card is what is paid): said nowhere
    const quiet = !!who && (wp.kind === "trip" ? who.src === "trip" && !who.press : who.src !== "table");
    out.push({ key: String(i), i, added: false, base, v, chg: fieldsOf(base, dE, sE), edited: ickLive(sE), ok: !!(dE && dE.ok) && !(gap && !gap.ok), gap,
      unsure: (!!r.unsure || !!r.derived || !!r.bonus_unsure) && !ickLive(sE) && !quiet, derived: !!r.derived, state: dE && dE.delete ? "deleted" : "row",
      code: ((wp.codes || [])[i]) || "", compare: (wp.compare || {})[String(i)] || "", differ: !!(wp.differ || {})[String(i)], copied: !!(wp.copied || {})[String(i)] });
  });
  const savedAdded = (sp.added || []).filter((a) => a && typeof a === "object");
  const seen = new Set();
  for (const a of dp.added || []) {
    if (!a || typeof a !== "object") continue;
    seen.add(a.id);
    const sa = savedAdded.find((x) => x.id === a.id) || null;
    if (a._gone && !sa) continue;
    const v = { ...blank };
    for (const f of ICK_WORK_FIELDS) if (a[f] !== undefined) v[f] = a[f];
    const k = `+${a.id}`;
    out.push({ key: k, id: a.id, added: true, saved: sa, base: sa ? { ...blank, ...sa } : blank, v,
      chg: sa ? fieldsOf({ ...blank, ...sa }, a, sa) : new Set(ICK_WORK_FIELDS), edited: !!sa, ok: false, unsure: false, derived: false,
      state: a._gone ? "deleted" : sa ? "row" : "new", code: sa ? (((wp || {}).added || {})[a.id] || "") : "",
      compare: sa ? (((wp || {}).compare || {})[k] || "") : "", differ: !!(sa && ((wp || {}).differ || {})[k]), copied: !!(sa && ((wp || {}).copied || {})[k]) });
  }
  for (const sa of savedAdded) {
    if (seen.has(sa.id)) continue;
    out.push({ key: `+${sa.id}`, id: sa.id, added: true, saved: sa, base: { ...blank, ...sa }, v: { ...blank, ...sa }, chg: new Set(), edited: true,
      ok: false, unsure: false, derived: false, state: "deleted", code: "", compare: "", differ: false });
  }
  return out;
}

function ickWorkPage(n) {
  const d = ick.draft;
  d.work = d.work || {};
  return d.work[n] || (d.work[n] = { edits: {}, added: [] });
}

function ickWorkTidy(n) {
  const pe = (ick.draft.work || {})[n];
  if (pe && !Object.keys(pe.edits || {}).length && !(pe.added || []).length) delete ick.draft.work[n];
}

// a cell typed: kept as a fix of that row (typed back to what it was, the fix goes away)
function ickWorkSet(n, view, f, value) {
  const pe = ickWorkPage(n);
  if (view.added) {
    const a = pe.added.find((x) => x.id === view.id);
    if (a) a[f] = value;
    else if (view.saved) pe.added.push({ ...view.saved, [f]: value });
  } else {
    const e = { ...(pe.edits[view.key] || {}) };
    const saved = ((((ick.saved.work || {})[n] || {}).edits || {})[view.key] || {})[f];
    if (saved !== undefined && ickWorkEq(f, value, saved)) e[f] = saved;
    else if (saved === undefined && ickWorkEq(f, value, view.base[f])) delete e[f];
    else e[f] = value;
    if (Object.keys(e).length) pe.edits[view.key] = e; else delete pe.edits[view.key];
  }
  ickWorkTidy(n);
}

function ickWorkFlag(n, view, flag, on) {
  const pe = ickWorkPage(n);
  const e = { ...(pe.edits[view.key] || {}) };
  if (on) e[flag] = true; else delete e[flag];
  if (flag === "ok") { if (on && view.gap && !view.gap.split) e.days_ok = view.gap.sig; else delete e.days_ok; }
  if (Object.keys(e).length) pe.edits[view.key] = e; else delete pe.edits[view.key];
  ickWorkTidy(n);
}

function ickWorkToggle(n, view) {
  if (!view.added) { ickWorkFlag(n, view, "delete", view.state !== "deleted"); return; }
  const pe = ickWorkPage(n);
  const a = pe.added.find((x) => x.id === view.id);
  if (!view.saved) pe.added = pe.added.filter((x) => x.id !== view.id);
  else if (a) { if (a._gone) delete a._gone; else a._gone = true; }
  else pe.added.push({ ...view.saved });
  ickWorkTidy(n);
}

const ickNewWorkId = () => `w${Date.now().toString(36).slice(-6)}${Math.floor(Math.random() * 1296).toString(36).padStart(2, "0")}`;

function ickWorkAdd(n) {
  const id = ickNewWorkId();
  ickWorkPage(n).added.push({ id, code: "", name: "", days: "", ot: "", trip: "", note: "", bonus: "", off: "" });
  return id;
}

// the lines of one page as the screen shows them: the server's row with the fixes not saved yet laid over it.
// state: book (goes to the books) / new (added here, not saved) / unapplied (an added line saved but the server could not use it --
// e.g. its date fell outside the half after another month was picked) / cashfuel (already on the cash-fuel page) / copy (the same
// line is on an earlier page of the file: a second copy of the fuel list, never booked twice -- 27 Dec 2026) / deleted.
// l.chg: the fields changed on the screen and not saved yet (draft against saved); l.unapplied: fields saved but not what the server
// used (its row still shows the read value) -- both per field, so a fix the server left out is never mistaken for one waiting to save.
// an advance page's one booked line when the page has its per-person table: the table's sum (app/inbox_ai.table_line_edits)
const ickTableLine = (pg, key) => !!(pg && pg.adv && pg.adv.rows && key === `p${pg.n}:l1`);

function ickLinesOf(pg, draft, saved) {
  const d = draft || ickEmpty(), s = saved || ick.saved || ickEmpty();
  const out = [], seen = new Set();
  const savedAdded = (id) => (s.added || []).find((x) => x.id === id);
  const fieldsOf = (base, dE, sE) => {
    const val = (e, f) => (e && e[f] !== undefined ? e[f] : base[f]);
    const chg = new Set(ICK_FIELDS.filter((f) => !ickEq(f, val(dE, f), val(sE, f))));
    const un = new Set(ICK_FIELDS.filter((f) => !chg.has(f) && sE && sE[f] !== undefined
      && !ickEq(f, f === "text" ? String(sE[f] ?? "").replace(ICK_UNSURE, "") : sE[f], base[f])));
    return [chg, un];
  };
  for (const r of pg.rows) {
    if (!ICK_LINE.has(r.dest_kind) || !r.key) continue;
    const base = {
      date: r.date || "", text: String(r.text || "").replace(ICK_UNSURE, "").trim(),
      amount: r.dest_kind === "book" ? r.amount : (r.read_amount ?? r.amount), account: r.account || "7900", vehicle_id: r.vehicle_id || "",
    };
    const table = ickTableLine(pg, r.key);
    if (table && pg.adv.pair && r.dest_kind === "book") {     // the list's one line: what the table adds up to now
      const now = ickAdvSum(pg, (d.rows || {})[pg.n]), was = ickAdvSum(pg, (s.rows || {})[pg.n]);
      // the server books the table's sum; a table that sums to nothing as read books the written total (inbox_ai._batch) until a fix
      if (now != null && was != null) base.amount = Math.abs(Number(base.amount) - was) < 0.005 || now > 0 ? now : Number(base.amount);
    }
    const m = /^p\d+:(x[0-9a-z]+)$/.exec(r.key);
    if (m) {                                        // a line the owner added earlier (saved)
      seen.add(m[1]);
      const a = (d.added || []).find((x) => x.id === m[1]);
      const [chg, un] = fieldsOf(base, a, savedAdded(m[1]));
      out.push({ key: r.key, id: m[1], row: r, base, v: a ? ickOverlay(base, a) : base, added: true, inSaved: true, flag: false, chg, unapplied: un,
        state: !a || a._gone ? "deleted" : r.dest_kind === "deleted" ? "book" : r.dest_kind });
      continue;
    }
    // the list's one line: its amount is fixed in the table, never here -- a fix saved before that rule is not used (review, 29 Nov 2026)
    const noAmt = (x) => { if (!table || !x) return x; const { amount, delete: _d, ...rest } = x; return rest; };
    const e = noAmt((d.edits || {})[r.key] || {});
    const [chg, un] = fieldsOf(base, e, noAmt((s.edits || {})[r.key]));
    out.push({ key: r.key, row: r, base, v: ickOverlay(base, e), added: false, flag: !!r.flag && r.dest_kind !== "cashfuel", chg, unapplied: un,
      state: e.delete ? "deleted" : r.dest_kind === "deleted" ? "book" : r.dest_kind });
  }
  const blank = { date: "", text: "", amount: "", account: "7900", vehicle_id: "" };
  for (const a of d.added || []) {
    if (Number(a.page) !== pg.n || seen.has(a.id)) continue;
    const sa = savedAdded(a.id);
    if (a._gone && !sa) continue;
    const v = ickOverlay(blank, a);
    // saved but no row came back: the server left it out (its reason is in หมายเหตุจากการอ่าน); changed since, it waits to be saved again
    const same = !!sa && ICK_FIELDS.every((f) => ickEq(f, v[f], ickOverlay(blank, sa)[f]));
    out.push({ key: `p${pg.n}:${a.id}`, id: a.id, row: null, base: null, v, added: true, inSaved: !!sa, flag: false,
      chg: same ? new Set() : new Set(ICK_FIELDS), unapplied: same ? new Set(ICK_FIELDS) : new Set(),
      state: a._gone ? "deleted" : same ? "unapplied" : "new" });
  }
  const order = { book: 0, new: 0, unapplied: 0, cashfuel: 1, copy: 1, deleted: 2 };
  return out.map((l, i) => [l, i]).sort((x, y) => order[x[0].state] - order[y[0].state] || x[1] - y[1]).map((x) => x[0]);
}

// the fields typed on the screen and not saved yet
function ickChanged(l) {
  return l.chg || new Set(l.base ? [] : ICK_FIELDS);
}

// รวมบรรทัด of a page: what is left on it (cash-fuel lines count, as acc_docs.build counts them against the paper)
// a line that is not booked: already on the cash-fuel page, a copy of a line on an earlier page of the file (27 Dec 2026), or deleted
function ickOff(l) {
  return l.state === "cashfuel" || l.state === "copy" || l.state === "deleted";
}

function ickPageSum(lines) {
  return Math.round(lines.filter((l) => l.state !== "deleted" && l.state !== "unapplied").reduce((s, l) => s + (Number.isFinite(ickNum(l.v.amount)) ? ickNum(l.v.amount) : 0), 0) * 100) / 100;
}

function ickAccName(code, accounts) {
  if (ICK_DEST_NAME[code]) return ICK_DEST_NAME[code];
  const a = (accounts || []).find((x) => x[0] === code);
  return a ? String(a[1]).replace(/\s*\(ไม่ใช่ค่าใช้จ่าย\)\s*$/, "") : "";
}

function ickVehLabel(v) {
  if (!v) return "";
  const n = v.vehicle_number, p = v.plate_number;
  return n && p && String(n) !== String(p) ? `#${n} (${p})` : String(n || p || "");
}

// ไปที่ of a line that goes to the books, worked out on the page as the owner types (the server says the same: inbox_ai.dest_text)
function ickDestText(account, vid, accounts, vehicles) {
  const name = ickAccName(account, accounts);
  const v = vid ? (vehicles || []).find((x) => x.id === vid) : null;
  return `บัญชี ${account}${name ? ` ${name}` : ""}${v ? ` · รถ ${ickVehLabel(v)}` : ""}`;
}

// the server's own text while nothing on the line waits to be saved (it also says when the paper's truck is not in the register);
// worked out here only for a line changed on the screen, or added and not saved yet
function ickDest(l, accounts, vehicles) {
  if (l.state === "deleted") return ["deleted", "ลบแล้ว · ไม่ลง"];
  if (l.state === "unapplied") return ["unapplied", "ใส่ไม่ได้ · ไม่ลงบัญชี — ดูหมายเหตุจากการอ่าน แล้วแก้ให้ถูก"];
  const changed = ickChanged(l).size > 0;
  if (l.state === "cashfuel" || l.state === "copy") return [l.state, `${l.row.dest}${changed ? " · ตรวจใหม่เมื่อบันทึก" : ""}`];
  if (l.row && l.row.dest && !changed) return ["book", l.row.dest];
  return ["book", ickDestText(l.v.account, l.v.vehicle_id, accounts, vehicles)];
}

// the first day of the file's half (26th of the month before / 11th): where a line added on a page with no dates starts
function ickHalfStart(month, half) {
  if (!/^\d{4}-\d{2}$/.test(month || "")) return "";
  const [y, m] = month.split("-").map(Number);
  if (half === "end") return `${month}-11`;
  return m === 1 ? `${y - 1}-12-26` : `${y}-${String(m - 1).padStart(2, "0")}-26`;
}

const ickNewId = () => `x${Date.now().toString(36).slice(-6)}${Math.floor(Math.random() * 1296).toString(36).padStart(2, "0")}`;

// ---------------------------------------------------------------- the page
const ickDirty = () => !!(ick.saved && ick.draft && ickCount(ick.saved, ick.draft) > 0);

function ickWire() {
  if (ick.wired) return;
  ick.wired = true;
  window.addEventListener("beforeunload", (e) => { if (!$("inboxCheckView").hidden && ickDirty()) { e.preventDefault(); e.returnValue = ""; } });
  document.addEventListener("keydown", (e) => {
    if ($("inboxCheckView").hidden || !(e.ctrlKey || e.metaKey) || String(e.key).toLowerCase() !== "s") return;
    e.preventDefault();
    ickSave();
  });
  window.addEventListener("resize", ickMeasure);
}

// "accounts-in/check=<file id>" or ".../page=<n>" (the pay page opens a list on the page a person's line was read from; owner,
// 29 Nov 2026) -> { id, page } (page null = the first page); anything else -> null. Pure.
function ickParseHash(h) {
  const m = /^accounts-in\/check=([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})(?:\/page=([1-9]\d{0,2}))?$/i.exec(String(h || ""));
  return m ? { id: m[1], page: m[2] ? Number(m[2]) : null } : null;
}

// the hash of a list on one page (page 1..999; "all" or none = the list's own hash). Pure.
const ickHash = (id, page) => `#accounts-in/check=${id}${Number.isInteger(page) && page > 0 && page < 1000 ? `/page=${page}` : ""}`;

// fleet.js route() and app.js showView(): leaving with fixes not saved asks first (the sidebar, its hashless items, the browser's Back)
function ickMayLeave(h) {
  if (!ick.id || $("inboxCheckView").hidden || (ickParseHash(h) || {}).id === ick.id || !ickDirty()) return true;
  if (confirm(ICK_LEAVE)) { ick.draft = ickCopy(ick.saved); return true; }
  history.replaceState(null, "", ickHash(ick.id, ick.page));     // the page shown kept in the hash, so a reload opens it (review, 29 Nov 2026)
  return false;
}

async function openInboxCheck(id, page = null) {
  showView("inboxCheck");
  ickWire();
  if (ick.id !== id) { ick.page = null; ick.stripX = 0; ick.msg = null; ick.saved = ick.draft = null; ick.autoAcc = ick.manualAcc = null; ickHr.drafts = {}; ickHr.msgs = {}; ick.workOpen = new Set(); ick.offOn = new Set(); ick.flagsOpen = false; }
  if (Number.isInteger(page) && page > 0) ick.page = page;          // a page asked for by the link (ickRender falls back to the first)
  ick.id = id;
  const seq = ++ick.seq;
  fill($("ickBody"), el("p", { class: "muted", text: "กำลังโหลด…" }));
  let f;
  try { f = await api(`/api/accounts/inbox/${id}`); }
  catch (err) {
    if (seq !== ick.seq) return;
    fill($("ickBody"), el("p", { class: "error", text: `เปิดไฟล์ไม่สำเร็จ: ${err.message}` }),
      el("button", { class: "btn", type: "button", text: "กลับไปกล่องรับไฟล์", onclick: () => goHash("#accounts-in") }));
    return;
  }
  if (seq !== ick.seq) return;
  if (!ickCheckable(f.preview)) {                     // not an AI-read expense paper (or one read before this page): the dialog
    ick.id = null;
    history.replaceState(null, "", "#accounts-in");
    await openAccounts("in");
    ibxPreview(id);
    return;
  }
  ickTake(f);
  ickRender();
}

// the same rule as app/inbox.row_view "check": an AI-read expense paper whose rows say where they go (one read before this page has
// none -- it stays on the dialog, whose อ่านใหม่ (no AI cost) gives it them)
function ickCheckable(p) {
  return ickPapers(p) || !!(p && p.acc_docs_batch && (((p.batches || [])[0] || {}).rows || []).some((r) => r.key && r.dest_kind));
}

// staff papers that came on their own (owner, 27 Dec 2026; app/inbox.is_papers): the file books nothing -- no lines to fix, no
// บันทึกการแก้, no ลงบัญชี -- its pages are shown beside their pictures and its staff matters recorded by their own buttons
function ickPapers(p) {
  return !!(p && p.papers && p.store_only && !p.acc_docs_batch);
}

const ickLinesEditable = (p) => !ickPapers(p) && ickCheckable(p);

function ickTake(f) {
  ick.f = f;
  ick.saved = ickCopy((f.preview || {}).line_edits);
  ick.draft = ickCopy(ick.saved);
  ick.version = f.edits_version || "";
  ick.editable = ickLinesEditable(f.preview) && f.status !== "ai_running" && !f.pending;
  ick.workable = ickPapers(f.preview) && Object.keys(f.work_pages || {}).length > 0 && f.status !== "ai_running" && !f.pending;
}

// ---- a time sheets file (owner, 27 Dec 2026: the slips mailed apart from the month-end file; app/inbox_slips.py) -- pure parts
// the badge of a file of papers: what is in it
function ickPapersBadge(f) {
  const sheets = Object.keys((f || {}).work_pages || {}).length > 0 || !!(f || {}).slips;
  const hr = (((f || {}).hr || {}).items || []).length > 0;
  return `${!sheets || hr ? "เอกสารพนักงาน · " : ""}${sheets ? "ใบลงเวลา · " : ""}ไม่มีรายการลงบัญชี`;
}

// [1, 2, 3, 7] -> "1-3, 7"
function ickSpans(pages) {
  const out = [];
  let a = null, b = null;
  for (const n of pages || []) {
    if (a === null) { a = b = n; continue; }
    if (n === b + 1) { b = n; continue; }
    out.push(a === b ? String(a) : `${a}-${b}`);
    a = b = n;
  }
  if (a !== null) out.push(a === b ? String(a) : `${a}-${b}`);
  return out.join(", ");
}

const ickSlipPage = (f, n) => !!((f || {}).slips && ((f.slips.pages || []).includes(n)));

// the ผลิต slips card (inbox.get "slips"): { title, lines, send: [the branches a send button is offered for], link, warn }
function ickSlipsLines(s) {
  const pages = s.pages || [];
  const title = `ใบลงเวลา ผลิต ${pages.length} หน้า (หน้า ${ickSpans(pages)})`;
  const where = "เวลาทำงาน › ใบลงเวลา";
  if (s.sent) {
    const m = String(s.sent.month || s.month || "");
    const lines = [`ส่งไปหน้า ${where} (${s.sent.branch}) งวด ${m.slice(5)}/${m.slice(0, 4)} แล้ว — อ่านและตรวจที่หน้านั้น ไม่อ่านซ้ำที่นี่`];
    if (s.state) lines.push(`ที่หน้าใบลงเวลาตอนนี้: ${s.state}`);
    lines.push("ใบที่ตรวจแล้วเท่านั้นที่ใช้คิดเงินเดือน");
    return { title, lines, send: [], link: s.link || "", warn: false };
  }
  if (!s.branch) return { title, lines: [`ยังไม่รู้ว่าเป็นใบลงเวลาของสาขาไหน — เลือกสาขาเพื่อส่งไปหน้า ${where}`], send: [...(s.branches || [])], link: "", warn: true };
  return { title, lines: [`ยังไม่ได้ส่งไปหน้า ${where} — อ่านและตรวจที่หน้านั้น ไม่อ่านที่นี่`], send: [s.branch], link: "", warn: true };
}

async function ickSlipsSend(branch) {
  const f = ick.f;
  if (!f || ick.slipsBusy) return;
  if (ickDirty()) { ickSay("มีการแก้ที่ยังไม่ได้บันทึก — บันทึกการแก้ก่อน แล้วค่อยส่งใบลงเวลา", true); return; }
  ick.slipsBusy = true;
  ickRender();
  let res = null;
  await ibxRun(f.id, async () => {
    try { res = await api(`/api/accounts/inbox/${f.id}/slips/send`, jsonOpts("POST", { branch })); }
    catch (err) { ick.msg = { text: err.message, bad: true }; }
  });
  ick.slipsBusy = false;
  if (res) { ick.msg = { text: `ส่งใบลงเวลา ผลิต ไปหน้าใบลงเวลา ${branch} แล้ว`, bad: false }; ickTake(res); }
  ickRender();
}

function ickSlipsEl(f) {
  const s = (f || {}).slips;
  if (!s) return null;
  const c = ickSlipsLines(s);
  return el("div", { class: `ick-card ick-slips${c.warn ? " warn" : ""}` }, el("strong", { text: c.title }),
    ...c.lines.map((t, i) => el("p", { class: i === 0 && c.warn ? "small warn-text" : "small", text: t })),
    el("div", { class: "ick-footbtns" },
      ...c.send.map((b) => el("button", { class: "btn small primary", type: "button", "data-ibx-file": f.id, disabled: !!ick.slipsBusy,
        text: ick.slipsBusy ? "กำลังส่ง…" : `ส่งไปหน้าใบลงเวลา ${b}`, onclick: () => ickSlipsSend(b) })),
      c.link ? el("a", { class: "btn small", href: c.link, text: `เปิดหน้าใบลงเวลา ${s.sent.branch}` }) : null));
}

// under the bar of a time sheets file: which month-end file its drivers' sheets are compared with (found by month, never chosen)
function ickWorkWithEl(f) {
  if (!ick.workable || !Object.values(f.work_pages || {}).some((w) => w.kind === "trip")) return null;
  return f.work_with
    ? el("div", { class: "ick-note", text: `ใบลงเวลา พขร. ของไฟล์นี้เทียบกับบันทึกการทำงานใน ${f.work_with} (เอกสารสิ้นเดือนของงวดเดียวกัน หาให้เอง)` })
    : el("div", { class: "ick-note warn", text: "ยังไม่มีเอกสารสิ้นเดือนของงวดนี้ที่อ่านแล้ว — ยังเทียบใบลงเวลา พขร. กับบันทึกการทำงานไม่ได้ (หน้าคำนวณเงินเดือนใช้ใบลงเวลานี้ได้เลย)" });
}

function ickSay(text, bad = false) {
  ick.msg = text ? { text, bad } : null;
  const box = $("ickMsg");
  if (box) fill(box, ick.msg ? el("span", { class: ick.msg.bad ? "warn-text" : "ok-text", text: ick.msg.text }) : null);
  if (box && !window.ResizeObserver) ickMeasure();
}

function ickRender() {
  const f = ick.f;
  const pages = ickPages(f);
  if (ick.page !== "all" && !pages.some((x) => x.n === ick.page)) ick.page = pages.length ? pages[0].n : "all";
  const shown = ick.page === "all" ? pages : pages.filter((x) => x.n === ick.page);
  const was = document.querySelector("#inboxCheckView .ick-strip");
  if (was) ick.stripX = was.scrollLeft;
  fill($("ickBody"), ickTop(f), ickStrip(pages), ickPayWatch(f),
    el("div", { id: "ickMain", class: "ick-main" }, ick.page === "all" || ickSlipPage(f, ick.page) ? ickSlipsEl(f) : null,
      ick.page === "all" ? ickHrAll(f) : null, ...shown.map(ickPageEl),
      !pages.length ? el("p", { class: "muted", text: "ไม่มีหน้าในไฟล์นี้" }) : null));
  ickStripRestore();
  ickRefresh();
  ickMeasure();
  ickWatchTop();
}

// ต้องตรวจก่อนสรุปเงินเดือน (owner, 29 Nov 2026): a branch's month-end file shows, per branch of the file, what changes in its pay
// period -- probation ending, rates, who starts / leaves, แก่งคอย days that need their dates -- from the server (inbox.get pay_watch:
// app/payroll.py file_watch, the pay page's month_watch), drawn by the pay page's own pwWatchEl. Open when anything is amber; the
// viewer's fold kept per file while the page is open.
function ickPayWatch(f) {
  if (!f || !f.pay_watch || typeof pwWatchEl !== "function") return null;
  ick.watchOpen = ick.watchOpen || {};
  const want = Object.prototype.hasOwnProperty.call(ick.watchOpen, f.id) ? ick.watchOpen[f.id] : null;
  const card = pwWatchEl(ickWatchNow(f), f.pay_watch.month || f.month || "", want, (open) => { ick.watchOpen[f.id] = open; }, { branchTitles: true });
  // a link to a page of THIS file turns the page here, as the strip does, keeping the fixes not yet saved (review, 29 Nov 2026: the hash
  // change opened the file afresh and its unsaved วันหยุด / figures were gone with no question); another file's link leaves as usual
  // (ickMayLeave asks first)
  if (card && card.querySelectorAll) {
    for (const a of card.querySelectorAll("a.pw-link")) {
      const to = ickSameFilePage(a.getAttribute("href"), f.id);
      if (to !== null) a.addEventListener("click", (e) => { e.preventDefault(); ickGoPage(to); });
    }
  }
  return card;
}

// a link's page when it opens a page of the file shown ("#accounts-in/check=<id>/page=18" -> 18; no page -> "first"), else null. Pure.
function ickSameFilePage(href, id) {
  const to = ickParseHash(String(href || "").replace(/^#/, ""));
  return to && id && to.id.toLowerCase() === String(id).toLowerCase() ? (to.page || "first") : null;
}

// The slip pages pay still waits on (owner, 29 Dec 2026: "if I havent pressed ถูกแล้ว since its required for the salary to work then warn me
// with the yellow dot"): the "paper" lines of pay_watch, the pay page's own test (app/payroll.py paper_waits). A line that ถูกแล้ว settles
// is done here from the press on, not from the save: {...line, pressed}. Pure but for the draft.
function ickPressed(f, x) {
  if (!x.press || !x.at || x.at.file !== f.id) return false;
  const rows = ickWorkView(x.at.n, ickWorkOf(f, x.at.n), ick.draft).filter((v) => !v.added), mine = rows.filter((v) => v.code && v.code === x.code);
  return (mine.length ? mine : rows.length === 1 ? rows : []).some((v) => {
    const of = (le) => ((((le || {}).work || {})[x.at.n] || {}).edits || {})[v.key], d = of(ick.draft);
    return ickLive(d) && JSON.stringify(ickWorkCanon({ 1: { edits: { 0: d } } })) !== JSON.stringify(ickWorkCanon({ 1: { edits: { 0: of(ick.saved) || {} } } })) && !(v.gap && !v.gap.ok);
  });
}
const ickPayWaits = (f) => (((f || {}).pay_watch || {}).branches || []).flatMap((b) => b.lines || [])
  .filter((x) => x && x.kind === "paper" && x.state === "carry" && x.at && x.at.file === f.id && !ickPressed(f, x));
const ickPayWaitOn = (f, n) => ickPayWaits(f).filter((x) => x.at.n === n).map((x) => x.text).join(" · ");
// pay_watch with the pressed ones said as waiting for the save, no longer counted
const ickWatchNow = (f) => ({ ...f.pay_watch, branches: (f.pay_watch.branches || []).map((b) => {
  const lines = (b.lines || []).map((x) => (x && x.kind === "paper" && x.state === "carry" && ickPressed(f, x) ? { ...x, state: "info", text: "ตรวจแล้ว — รอกด บันทึกการแก้" } : x));
  return { ...b, lines, amber: (b.amber || 0) - lines.filter((x, i) => x !== b.lines[i]).length };
}) });

// a press or a fix on a slip: its page's dot and the ต้องตรวจก่อนสรุปเงินเดือน line follow at once (drawn again only when they change)
function ickWaitRefresh() {
  const f = ick.f;
  if (!f || !f.pay_watch) return;
  const now = ickPayWaits(f).map((x) => `${x.at.n}:${x.code}`).join(" ");
  if (now === ick.waitSig) return;
  ick.waitSig = now;
  const strip = document.querySelector("#inboxCheckView .ick-strip");
  if (strip) { ick.stripX = strip.scrollLeft; strip.replaceWith(ickStrip(ickPages(f))); ickStripRestore(); }
  const old = document.querySelector("#inboxCheckView .pw-watch"), fresh = old ? ickPayWatch(f) : null;
  if (old && fresh) old.replaceWith(fresh);
}

// the page shown turned to n, as the strip turns it: drawn again from the draft (nothing fetched, nothing lost)
function ickGoPage(n) {
  const pages = ickPages(ick.f);
  ick.page = n === "first" ? (pages.length ? pages[0].n : "all") : n;
  ickRender();
  window.scrollTo(0, 0);
}

// the bar's height, so the scan sticks just under it -- measured again whenever the bar grows or shrinks (หมายเหตุจากการอ่าน opened,
// a message shown, a narrower window), not only on render
function ickMeasure() {
  const top = document.querySelector("#inboxCheckView .ick-top"), body = $("ickBody");
  if (top && body) body.style.setProperty("--ick-top", `${top.offsetHeight}px`);
}

function ickWatchTop() {
  const top = document.querySelector("#inboxCheckView .ick-top");
  if (!top) return;
  if (window.ResizeObserver) {
    if (!ick.ro) ick.ro = new ResizeObserver(() => ickMeasure());
    ick.ro.disconnect();
    ick.ro.observe(top);
  } else {
    const det = top.querySelector("details");
    if (det) det.addEventListener("toggle", ickMeasure);
  }
}

function ickTop(f) {
  const p = f.preview || {};
  const sup = ibxSuperseded(f);
  const half = p.half === "mid" ? "กลางเดือน (26–10)" : p.half === "end" ? "ปลายเดือน (11–25)" : "";
  const back = el("button", { class: "btn small", type: "button", text: "กลับ", onclick: () => { if (!ickDirty() || confirm(ICK_LEAVE)) { ick.draft = ickCopy(ick.saved); goHash("#accounts-in"); } } });
  const fileLink = el("a", { class: "btn small", href: `/api/accounts/inbox/${f.id}/file?token=${encodeURIComponent(state.token)}`, target: "_blank", rel: "noopener", text: "เปิดไฟล์" });
  const papers = ickPapers(p);
  const save = papers && !ick.workable ? null : el("button", { id: "ickSave", class: "btn", type: "button", "data-ibx-file": f.id, onclick: ickSave });
  const book = f.status === "read" && !sup ? el("button", { id: "ickBook", class: "btn primary", type: "button", "data-ibx-file": f.id, text: "ลงบัญชี", onclick: ickBook })
    : sup && (p.batches || []).length ? el("button", { id: "ickBook", class: "btn", type: "button", "data-ibx-file": f.id, text: "ลงบัญชีไฟล์นี้อีกครั้ง", onclick: ickBook }) : null;
  const why = el("span", { id: "ickWhy", class: "ick-why" });
  const hr = f.hr || {};
  const hrRead = hr.can_read && hr.access === "ok" ? el("button", { id: "ickHrRead", class: "btn", type: "button", "data-ibx-file": f.id, onclick: ickHrRead,
    title: "อ่านหน้าเรื่องพนักงานและรายการเงินกู้พนักงานของไฟล์นี้ด้วย AI (ใช้ค่า AI เล็กน้อย)", text: "อ่านเรื่องพนักงาน" }) : null;
  const conflicts = (f.conflicts || []).length ? el("div", { class: "ick-note warn" },
    el("strong", { text: "ยังมีเรื่องที่ต้องเลือกก่อนลงบัญชี: " }), (f.conflicts || []).map((c) => c.message || IBX_CONFLICT[c.key] || "ต้องเลือก").join(" · "), " ",
    el("button", { class: "btn small primary", type: "button", text: ibxChoiceLabel(f), onclick: ickChoose })) : null;
  return el("div", { class: "ick-top" },
    el("div", { class: "ick-bar" }, back, el("h2", { text: f.file_name || "ไฟล์" }),
      papers ? el("span", { class: "badge ick-papers", text: ickPapersBadge(f) }) : ibxBadge(f),
      el("div", { class: "ick-actions" }, fileLink, hrRead, save, book)),
    el("div", { class: "ick-sub small" },
      el("span", { class: "muted", text: [(f.branches || []).join(", ") || p.branch, f.month ? `งวด ${ibxMonth(f.month)}` : null, half].filter(Boolean).join(" · ") }),
      el("span", { id: "ickTotals" }), el("span", { id: "ickHr", class: "ick-hr-count" }), why, el("span", { id: "ickMsg", "aria-live": "polite" })),
    f.status === "booked" ? el("div", { class: "ick-note" }, "ไฟล์นี้ลงบัญชีแล้ว — บันทึกการแก้แล้วระบบลงบัญชีใหม่ตามที่แก้ให้ทันที") : null,
    f.pending ? el("div", { class: "ick-note warn", text: `อ่านใหม่แล้ว ${f.pending.message || "ต้องเลือกก่อน"} — รายการเดิมยังอยู่ในบัญชี · เลือกก่อนแล้วค่อยแก้รายการ` }) : null,
    sup ? el("div", { class: "ick-note warn", text: `ไฟล์นี้ถูกแทนที่ด้วย ${sup.by || "ไฟล์ที่ส่งทีหลัง"} — รายการของไฟล์นั้นอยู่ในบัญชีแทน` })
      : f.error ? el("div", { class: "ick-note warn", text: f.error }) : null,
    conflicts, ickFlagsEl(f), papers ? ickWorkWithEl(f) : null);
}

// หมายเหตุจากการอ่าน: the same จุดที่ควรตรวจ as in กล่องรับไฟล์ (inbox.js ibxPointsEl), counted and cleared here too. Only this box and the
// strip's dots are drawn again after a press: nothing typed on the page and not saved yet is touched.
function ickFlagsEl(f) {
  const p = f.points;
  if (!p || !(p.open.length + p.cleared.length + p.info.length)) return null;
  const box = el("details", { class: `ick-flags${p.open.length ? "" : " quiet"}`, open: !!ick.flagsOpen, ontoggle: (e) => { ick.flagsOpen = e.target.open; } },
    el("summary", { text: `หมายเหตุจากการอ่าน — ${p.open.length ? `ต้องตรวจ ${p.open.length} จุด` : "ไม่มีจุดที่ต้องตรวจ"}` }),
    ibxPointsEl(f, () => {
      if (ick.f !== f) return;
      const old = document.querySelector("#inboxCheckView .ick-flags"), fresh = ickFlagsEl(f);
      if (old && fresh) old.replaceWith(fresh);
      const strip = document.querySelector("#inboxCheckView .ick-strip");
      if (strip) { ick.stripX = strip.scrollLeft; strip.replaceWith(ickStrip(ickPages(f))); ickStripRestore(); }
    }));
  // ไปหน้า N turns the page here, keeping the fixes not saved yet (as the pay watch's links do)
  if (box.querySelectorAll) for (const a of box.querySelectorAll("a.ibx-pt-go")) {
    const to = ickSameFilePage(a.getAttribute("href"), f.id);
    if (to !== null) a.addEventListener("click", (e) => { e.preventDefault(); ickGoPage(to); });
  }
  return box;
}

function ickStrip(pages) {
  const chip = (key, label, sub, warn, hrN, wait) => el("button", { class: "ick-chip", type: "button", "aria-pressed": String(ick.page === key),
    onclick: (e) => { const nav = e.currentTarget.closest(".ick-strip"); if (nav) ick.stripX = nav.scrollLeft; ick.page = key; ickRender(); window.scrollTo(0, 0); } },
    el("span", { text: label }), sub ? el("small", { text: sub }) : null, warn || wait ? el("span", { class: "ick-dot", title: wait ? `เงินเดือนยังรอหน้านี้: ${wait}` : "มีจุดที่ควรตรวจ" }) : null,
    hrN ? el("span", { class: "ick-hrn", title: `เรื่องพนักงานรอบันทึก ${hrN} รายการ`, text: String(hrN) }) : null);
  const allHr = ickHrItems(ick.f).filter((it) => it.status === "pending").length;
  const nav = el("nav", { class: "ick-strip", "aria-label": "หน้าในไฟล์" },
    ...pages.map((pg) => chip(pg.n, `หน้า ${pg.n}`, pg.kind_th, pg.warn, ickHrPendingOn(ick.f, pg.n), pg.wait)), chip("all", "ทุกหน้า", `${pages.length} หน้า`, false, allHr));
  // the strip stays where it was slid to when a page is opened (owner, 28 Nov 2026: it went back to หน้า 1 every time): its position is
  // kept when a chip is pressed and put back by ickStripRestore once the new strip is on the page
  nav.addEventListener("scroll", () => { ick.stripX = nav.scrollLeft; }, { passive: true });
  return nav;
}

// the strip back where it was, and the open page's chip in view if it is off the edge
function ickStripRestore() {
  const nav = document.querySelector("#inboxCheckView .ick-strip");
  if (!nav) return;
  nav.scrollLeft = ick.stripX || 0;
  const on = nav.querySelector('[aria-pressed="true"]');
  if (on) {
    const a = on.getBoundingClientRect(), b = nav.getBoundingClientRect();
    if (a.left < b.left) nav.scrollLeft -= b.left - a.left + 24;
    else if (a.right > b.right) nav.scrollLeft += a.right - b.right + 24;
  }
  ick.stripX = nav.scrollLeft;
}

function ickPageEl(pg) {
  const slip = ickSlipPage(ick.f, pg.n);                    // a ผลิต slip page of a time sheets file: read and checked on the ใบลงเวลา page
  const head = el("div", { class: "ick-page-head" }, el("h3", { text: `หน้า ${pg.n}` }),
    slip ? el("span", { class: "badge", text: "ใบลงเวลา ผลิต" }) : pg.kind_th ? el("span", { class: "badge", text: pg.kind_th }) : null,
    pg.title ? el("span", { class: "muted small", text: pg.title }) : null,
    slip ? el("span", { class: "muted small", text: "· อ่านและตรวจที่หน้าใบลงเวลา" }) : null);
  const side = pg.money ? ickTable(pg)      // a page the AI found no money on can still take a missed line
    : pg.canAdd && ick.editable ? el("div", { class: "ick-stack" }, ickCard(pg), ickTable(pg)) : ickCard(pg);
  const onPage = ickHrSplit(ick.f, pg).onPage;              // บันทึกในพนักงาน of a memo page (a loan line's sits under its line)
  const adv = pg.read_kind === "advance" ? ickAdvEl(pg) : null;   // the list's ส่วนกลาง / ความผิด / อุปกรณ์ per person (28 Nov 2026)
  const work = ickWorkEl(pg);                                     // บันทึกการทำงาน / ใบลงเวลา: วัน / OT / ค่าเที่ยว per person (29 Nov 2026)
  return el("section", { class: "ick-page", id: `ickP${pg.n}`, "data-page": String(pg.n) }, head,
    el("div", { class: "ick-grid" }, ickScan(pg), onPage.length || adv || work ? el("div", { class: "ick-stack" }, side, adv, work, ...onPage.map(ickHrEl)) : side));
}

// ---------------------------------------------------------------- ใบเบิกกลางเดือน: the per-person table (owner, 28 Nov 2026; editable 29 Nov 2026)
// The AI page read's advance_rows (app/inbox_ai.py) beside the scan, and -- owner, 29 Nov 2026: "and how do I edit the numbers" -- fixed
// right here: รหัส, ยอดเบิก, ส่วนกลาง, ความผิด, อุปกรณ์ per person; ถูกแล้ว on a row read unsure; + เพิ่มคน a person the reader missed; ลบ
// a misread row (เอาคืน brings it back). Saved with the lines by บันทึกการแก้ (Ctrl+S) as line_edits.rows (app/inbox_ai.clean_row_edits);
// the pay page (app/payroll.py advance_view) and the page's booked 1500 line both read the fixed table (app/payroll.py edit_page), so
// the page's total above follows as the owner types (ickAdvSum). A page read before the reader returned the table has none:
// อ่านหน้านี้ใหม่ reads that page again from its stored image (one paid AI call, POST /api/accounts/inbox/<id>/pages/reread) -- and a
// page read again starts its table afresh (its saved fixes go).
const ICK_ADV_COLS = [["common", "ส่วนกลาง"], ["fault", "ความผิด"], ["other", "อุปกรณ์"]];
const ICK_ADV_TITLE = "รายคน: ยอดเบิก / ส่วนกลาง / ความผิด / อุปกรณ์ (แก้ได้ เทียบกับรูป)";

// the table of a page as ickPages gives it, or worked out from the file when the page came from elsewhere
function ickAdvFor(pg) {
  if (pg.adv) return pg.adv;
  const p = (ick.f && ick.f.preview) || {};
  return ickAdvOf((p.ai_pages || []).find((x) => x && x.n === pg.n), (p.advance_pairs || {})[String(pg.n)]);
}

// The end-of-month file's advance pages are the SIGNED copies, and they alone carry the handwritten ส่วนกลาง / ความผิด / อุปกรณ์: the pay
// page reads those columns from them (app/payroll.py advance_view; owner, 29 Nov 2026), the advances themselves from the mid-month file.
function ickAdvEl(pg0) {
  const pg = { ...pg0, adv: ickAdvFor(pg0) };
  const end = ((ick.f && ick.f.preview) || {}).half === "end";
  const busy = ick.rereading === pg.n;
  const btn = ick.editable && pg.image && ickCanReread(pg.n) ? el("button", { class: "btn small", type: "button", "data-ibx-file": ick.f.id, disabled: !!ick.rereading,
    text: busy ? "กำลังอ่านใหม่…" : "อ่านหน้านี้ใหม่ (เอาส่วนกลาง / ความผิด)", onclick: () => ickReread(pg) }) : null;
  if (!pg.adv.rows) {
    return el("div", { class: "ick-card ick-adv-card" }, el("strong", { text: ICK_ADV_TITLE }),
      el("p", { class: "small warn-text", text: "หน้านี้อ่านก่อนมีช่องส่วนกลาง / ความผิด / อุปกรณ์ — หน้าคำนวณเงินเดือนยังเอายอดเหล่านี้ไปใช้ไม่ได้ จนกว่าจะอ่านหน้านี้ใหม่" }), btn);
  }
  const view = ickAdvView(pg, ick.draft);
  const loose = end ? [] : ickAdvLoose(pg, ick.draft);
  const foot = el("tr", { "data-adv-foot": String(pg.n) });
  const body = el("tbody", {}, ...view.map((v) => ickAdvRowEl(pg, v, end)), ...loose.map((x) => ickAdvLooseEl(pg, x)));
  const table = el("div", { class: "ick-adv-wrap" }, el("table", { class: "ick-adv edit" },
    el("thead", {}, el("tr", {}, ...["รหัส", "ชื่อ", "ยอดเบิก", ...ICK_ADV_COLS.map((c) => c[1]), ""].map((t, i) => el("th", { text: t, class: i >= 2 && t ? "num" : "" })))),
    body, el("tfoot", {}, foot)));
  ickAdvPaintFoot(pg, foot);
  const unsure = view.filter((v) => v.unsure && !v.ok && v.state !== "deleted" && !v.chg.size);
  const allOk = ickRowsEd() && unsure.length ? el("button", { class: "btn small", type: "button", text: `ถูกแล้วทั้งตาราง (${unsure.length} แถวอ่านไม่ชัด)`,
    title: "ดูกับรูปแล้ว ทุกแถวที่อ่านไม่ชัดในตารางนี้ถูกต้อง", onclick: () => { for (const v of unsure) ickAdvFlag(pg.n, v, "ok", true); ickRepaint(pg.n); } }) : null;
  const add = ickRowsEd() ? el("button", { class: "btn small", type: "button", text: "+ เพิ่มคน", onclick: () => {
    const id = ickAdvAdd(pg.n);
    ickRepaint(pg.n);
    const box = document.querySelector(`#inboxCheckView [data-adv-key="${pg.n}:+${id}"] input`);
    if (box) box.focus();
  } }) : null;
  return el("div", { class: "ick-card ick-adv-card" }, el("strong", { text: ICK_ADV_TITLE }),
    view.length || loose.length ? table : el("p", { class: "small muted", text: "AI ไม่ได้อ่านแถวรายคนของหน้านี้ — กด + เพิ่มคน หรือถ้ากระดาษมีช่องส่วนกลาง / ความผิด ให้อ่านหน้านี้ใหม่" }),
    el("div", { class: "ick-footbtns" }, allOk, add),
    el("p", { class: "small muted", text: end ? "ยอดเบิกใช้จากไฟล์กลางเดือน"
      : "ส่วนกลาง / ความผิด / อุปกรณ์ ใช้จากฉบับเซ็นรับในเอกสารปลายเดือน ถ้ามี" }),
    el("p", { class: "small muted", text: ickRowsEd() ? "หน้าคำนวณเงินเดือนใช้ตัวเลขในตารางนี้ · แก้แล้วกด บันทึกการแก้ (Ctrl+S)"
      : ick.editable ? "หน้าคำนวณเงินเดือนใช้ตัวเลขในตารางนี้ · แก้ตารางนี้ได้เฉพาะผู้มีเมนูรายชื่อพนักงาน (รวมค่าจ้าง)" : "หน้าคำนวณเงินเดือนใช้ตัวเลขในตารางนี้" }), btn);
}

// a booked line of the page that no row is (ickAdvLoose): its text and amount, ลบ / เอาคืน (review, 29 Nov 2026)
function ickAdvLooseEl(pg, x) {
  const del = el("button", { class: "linkbtn small", type: "button", text: x.state === "deleted" ? "เอาคืน" : "ลบ",
    "aria-label": x.state === "deleted" ? "เอาบรรทัดนี้คืน" : "ลบบรรทัดนี้" });
  del.disabled = !ickRowsEd();
  del.onclick = () => { ickAdvDrop(pg.n, x.j, x.state !== "deleted"); ickRepaint(pg.n); };
  const row = el("tr", { "data-adv-key": `${pg.n}:${x.key}`, class: ["loose", x.state === "deleted" ? "deleted" : "", x.chg ? "chg" : ""].filter(Boolean).join(" "),
    title: "บรรทัดนี้ลงบัญชีและเป็นยอดเบิกในหน้าคำนวณเงินเดือนอยู่ แต่ไม่ตรงกับแถวใดในตาราง (รหัส / ชื่อไม่ตรง) — ถ้าเป็นคนเดียวกับแถวด้านบน ลบบรรทัดนี้ แล้วกด ลงยอดนี้ ที่แถวนั้น" },
    el("td", { text: "–" }),
    el("td", {}, el("span", { text: x.text || "–" }), el("span", { class: "small warn-text", text: x.state === "deleted" ? " (ลบแล้ว รอบันทึก)" : " บรรทัดที่ไม่ตรงกับแถวใด" })),
    el("td", { class: "num", text: fmtMoney(x.amount) }), ...ICK_ADV_COLS.map(() => el("td", {})), el("td", {}, del));
  return row;
}

function ickAdvPaintFoot(pg, box) {
  const target = box || document.querySelector(`#inboxCheckView [data-adv-foot="${pg.n}"]`);
  if (!target) return;
  const sums = ickAdvSums(ickAdvView(pg, ick.draft));
  fill(target, el("td", { colspan: "2", text: `รวม ${sums.people} คน` }), el("td", { class: "num", text: fmtMoney(sums.amount) }),
    ...ICK_ADV_COLS.map(([k]) => el("td", { class: "num", text: fmtMoney(sums[k]) })), el("td", {}));
}

// one row of the table: inputs for รหัส and the four money cells (the name too on a row the owner added), ถูกแล้ว on a row read unsure,
// ลบ / เอาคืน. On a mid-month page a row whose booked line says another amount says so (the line is what the books and the pay page
// use until the row is fixed or marked ถูกแล้ว).
function ickAdvRowEl(pg, v0, end) {
  let v = v0;
  const ro = !ickRowsEd() || v.state === "deleted";
  const refresh = () => { v = ickAdvView(pg, ick.draft).find((x) => x.key === v.key) || v; };
  const inp = (f, attrs) => {
    const x = el("input", { type: "text", value: String(v.v[f] ?? ""), ...attrs });
    x.disabled = ro;
    return x;
  };
  const code = inp("code", { maxlength: "12", placeholder: "SB-XX000", "aria-label": "รหัส", class: "code" });
  const name = v.added ? inp("name", { maxlength: "100", placeholder: "ชื่อ", "aria-label": "ชื่อ" }) : null;
  const nums = {};
  for (const f of ICK_ROW_NUMS) nums[f] = inp(f, { inputmode: "decimal", "aria-label": f === "amount" ? "ยอดเบิก" : ICK_ADV_COLS.find((c) => c[0] === f)[1], class: "num" });
  const used = el("span", { class: "ick-adv-used small", hidden: true });
  const bookBtn = !ro && !end && v.unpaired ? el("button", { class: "linkbtn small", type: "button" }) : null;
  // a blank ยอดเบิก on the list = this person took nothing: said quietly in the box itself, never "ยังไม่ลงบัญชี" (owner, 29 Dec 2026:
  // "is it they didnt เบิก"). The signed end-of-month copy's ยอดเบิก is not used, so nothing is said there.
  const none = (x) => { const t = ickRowNorm("amount", x); return t === "" || t === 0; };
  if (!end && !v.added && none(v.v.amount)) { nums.amount.value = ""; nums.amount.setAttribute("placeholder", "ไม่ได้เบิก"); }
  const flagText = el("span", {});
  const okBtn = !ro && !v.added ? el("button", { class: "linkbtn small ick-okbtn", type: "button" }) : null;
  const flag = !v.added ? el("span", { class: "ick-flag" }, flagText, okBtn) : null;
  const del = el("button", { class: "linkbtn small", type: "button", text: v.state === "deleted" ? "เอาคืน" : "ลบ",
    "aria-label": v.state === "deleted" ? "เอาแถวนี้คืน" : "ลบแถวนี้" });
  del.disabled = !ickRowsEd();
  const cells = { code: el("td", {}, code), name: el("td", {}, name || el("span", { class: "ick-adv-name", text: v.v.name || "–" }), flag),
    amount: el("td", { class: "num" }, nums.amount, used, bookBtn) };
  for (const [f] of ICK_ADV_COLS) cells[f] = el("td", { class: "num" }, nums[f]);
  const row = el("tr", { "data-adv-key": `${pg.n}:${v.key}` }, cells.code, cells.name, cells.amount, ...ICK_ADV_COLS.map(([f]) => cells[f]), el("td", {}, del));
  const paint = () => {
    const unsure = v.unsure && !v.chg.size && v.state !== "deleted";
    // an ordinary row gets no state class: "row" is the app's flex helper (app.css .row), which laid every <tr> out on its own and
    // pulled the boxes out from under their column names (owner, 27 Dec 2026: "misalignment")
    row.className = [v.state === "row" ? "" : v.state, v.edited ? "edited" : "", unsure && !v.ok ? "unsure" : ""].filter(Boolean).join(" ");
    for (const f of [...ICK_ROW_FIELDS, "name"]) if (cells[f]) cells[f].classList.toggle("chg", v.state !== "new" && v.chg.has(f));
    if (flag) {
      const typed = v.unsure && v.chg.size > 0 && v.state !== "deleted";        // the note stays while a figure is typed: the row does not jump
      flag.hidden = !unsure && !typed;
      flagText.className = v.ok || typed ? "ok-text" : "warn-text";
      flagText.textContent = typed ? "แก้แล้ว (รอบันทึก)" : v.ok ? "✓ ถูกแล้ว " : "อ่านไม่ชัด ";      // short: the name's column is narrow
      if (okBtn) { okBtn.hidden = typed; okBtn.textContent = v.ok ? "ยกเลิก" : "ถูกแล้ว"; }
    }
    // what the books use for this person while nobody fixed the row: its line as read (mid-month only: the signed copy books nothing)
    const shown = ickRowAmt(v.v.amount);
    const differs = !end && !v.added && !v.unpaired && v.state !== "deleted" && v.line != null && !v.edited && !v.chg.size && !v.ok && !v.total
      && Math.abs(v.line - (Number.isFinite(shown) ? shown : 0)) >= 0.005;
    // a row no booked line is (its code and name match none): nothing of it is booked until ลงยอดนี้ or a typed ยอดเบิก (review)
    const blank = none(v.v.amount);
    const loose = !end && !v.added && v.unpaired && v.state !== "deleted" && !v.booked && !blank;
    // blank on the list, but not surely "took nothing": the figure was not readable, or the เบิกกลางเดือน page has one for him
    const sheet = blank && !end && !v.added && !v.total && !differs && v.state !== "deleted"
      ? Number(((ick.f || {}).sheet_advances || {})[String(v.v.code || "").trim().toUpperCase()]) || 0 : 0;
    const dim = blank && !end && !v.added && !v.total && !differs && !sheet && v.unsure && !v.ok && !v.edited && !v.chg.size && v.state !== "deleted";
    used.hidden = !differs && !loose && !sheet && !dim;
    used.className = "ick-adv-used small warn-text";
    used.textContent = differs ? `ลงบัญชีอยู่ ${fmtMoney(v.line)}` : loose ? "ยังไม่ลงบัญชี " : sheet ? `เบิกกลางเดือนมี ${fmtMoney(sheet)}` : dim ? "ยอดอ่านไม่ชัด" : "";
    used.title = differs ? "ยอดที่อ่านจากบรรทัดของหน้า (ลงบัญชีและใช้ในหน้าคำนวณเงินเดือนอยู่) ไม่ตรงกับแถวนี้ — แก้ยอด หรือกด ถูกแล้ว ให้ใช้ยอดในแถวนี้"
      : loose ? "แถวนี้ไม่ตรงกับบรรทัดที่อ่านได้ (รหัส / ชื่อไม่ตรง) — ถ้ายอดของคนนี้อยู่ใน บรรทัดที่ไม่ตรงกับแถวใด ด้านล่าง ลบบรรทัดนั้น แล้วกด ลงยอดนี้"
        : sheet ? "ในกระดาษไม่มียอดเบิกของคนนี้ แต่หน้าเบิกกลางเดือนมี — หน้าคำนวณเงินเดือนใช้ยอดในหน้าเบิกกลางเดือน ดูว่าอันไหนถูก"
          : dim ? "อ่านช่องยอดเบิกไม่ชัด — ดูกับรูป ถ้าว่างจริงกด ถูกแล้ว ถ้ามียอดให้พิมพ์" : "";
    if (bookBtn) {
      const undo = v.booked && !v.bookedSaved && ickRowEq("amount", v.v.amount, v.base.amount);
      bookBtn.hidden = v.state === "deleted" || (v.booked && !undo) || (!v.booked && !(Number.isFinite(shown) && shown > 0));
      bookBtn.textContent = undo ? "ยกเลิกลงยอด" : "ลงยอดนี้";
      bookBtn.title = undo ? "ไม่ลงบัญชียอดของแถวนี้" : "ลงบัญชียอดเบิกของแถวนี้ (เป็นยอดเบิกของคนนี้ในหน้าคำนวณเงินเดือน)";
    }
  };
  const on = (f, input) => input && input.addEventListener("input", () => {
    ickAdvSet(pg.n, v, f, input.value);
    refresh();
    paint();
    ickAdvSync(pg);
  });
  on("code", code);
  on("name", name);
  for (const f of ICK_ROW_NUMS) on(f, nums[f]);
  if (okBtn) okBtn.onclick = () => { ickAdvFlag(pg.n, v, "ok", !v.ok); refresh(); paint(); ickAdvSync(pg); };
  if (bookBtn) bookBtn.onclick = () => { ickAdvBook(pg.n, v, !v.booked); refresh(); paint(); ickAdvSync(pg); };
  del.onclick = () => { ickAdvToggle(pg.n, v); ickRepaint(pg.n); };
  paint();
  return row;
}

// after a cell of the table changed: its sums, the page's 1500 line (unless the owner is typing in it), every page's ✓ total, the bar
function ickAdvSync(pg) {
  ickAdvPaintFoot(pg);
  const page = ickPages(ick.f).find((x) => x.n === pg.n);
  const old = document.querySelector(`#inboxCheckView [data-key="p${pg.n}:l1"]`);
  if (page && old && !old.contains(document.activeElement)) {
    const l = ickLinesOf(page, ick.draft).find((x) => x.key === `p${pg.n}:l1`);
    if (l) old.replaceWith(ickLineEl(page, l));
  }
  for (const q of ickPages(ick.f)) ickPaintTotal(q);
  ickRefresh();
}

// ---------------------------------------------------------------- บันทึกการทำงาน / ใบลงเวลา: the work rows (owner, 29 Nov 2026)
// "there's no place for me to edit what if it's wrong?" -- beside the scan, like the advance table: the summary page's วัน / OT / ค่าเที่ยว
// / หมายเหตุ per person, a driver's trip sheet's รหัส / ชื่อ / วัน / ค่าเที่ยว / OT / เบี้ยขยัน (ได้ / ไม่ได้ / ไม่ได้เขียน). Each row says what the
// other paper writes for the same person (app/payroll.py work_pages_view) -- for แก่งคอย's drivers the trip sheet is what the pay page
// uses and the summary is compared. Saved with the other fixes by บันทึกการแก้ (Ctrl+S) as line_edits.work (app/inbox_ai.clean_work_edits),
// read straight by the pay page (app/payroll.py edit_work_rows). Only who may see pay fixes them (inbox.get can_edit_rows).
const ICK_WORK_TITLE = { table: "บันทึกการทำงาน รายคน: วัน / OT / ค่าเที่ยว (แก้ได้ เทียบกับรูป)",
  trip: "ใบลงเวลา พขร.: วัน / ค่าเที่ยว / OT / เบี้ยขยัน (แก้ได้ เทียบกับรูป)" };
// the columns of a work table, [field, header, width] -- the header and every row are laid on the SAME template (owner, 29 Nov 2026:
// "field name not aligned"), sized so the whole row, ถูกแล้ว / ลบ included, fits the panel beside the scan at 1366 px with the menu open;
// a narrower panel (app.css @container) puts each row on two lines with the labels over the boxes.
// วันหยุด (owner, 29 Nov 2026: a แก่งคอย person's days off, so a rate that changes inside the period can be split) is NOT a column: it sits
// on a line of its own under the figures (review, 29 Nov 2026 -- an 8th column pushed every row onto three lines at 1366 px with the
// menu open). Always on a trip sheet (one person a page); on the summary only on a row that has one, or when ใส่วันหยุด is pressed.
const ICK_WORK_GRID = {
  table: [["code", "รหัส", "92px"], ["name", "ชื่อ", "minmax(84px, 1fr)"], ["days", "วัน", "52px"], ["ot", "OT ชม.", "56px"], ["trip", "ค่าเที่ยว", "84px"],
    ["note", "หมายเหตุ", "minmax(72px, .8fr)"], ["act", "ตรวจ", "104px"]],
  trip: [["code", "รหัส", "76px"], ["name", "ชื่อ", "minmax(84px, 1fr)"], ["days", "วัน", "52px"], ["trip", "ค่าเที่ยว", "84px"], ["ot", "OT ชม.", "56px"],
    ["bonus", "เบี้ยขยัน", "96px"], ["act", "ตรวจ", "104px"]],
};
// is the วันหยุด line drawn on a row: a trip sheet's always; a summary row's when it has one (saved, read or typed) or the page's
// ใส่วันหยุด is on. Pure.
const ickWorkOffShown = (kind, v, on) => kind === "trip" || !!on || ickOffText((v && v.v || {}).off) !== "" || !!(v && v.chg && v.chg.has && v.chg.has("off"));
const ICK_WORK_COLS = { table: ICK_WORK_GRID.table.slice(2, -1), trip: ICK_WORK_GRID.trip.slice(2, -1) };   // the boxes after รหัส / ชื่อ
const ICK_WORK_LABEL = { code: "รหัส", name: "ชื่อ", days: "วัน", ot: "OT ชม.", trip: "ค่าเที่ยว", note: "หมายเหตุ", bonus: "เบี้ยขยัน", off: "วันหยุด" };
const ickWorkTemplate = (kind) => `--wk-cols: ${ICK_WORK_GRID[kind === "trip" ? "trip" : "table"].map((c) => c[2]).join(" ")}`;
const ICK_WORK_CMP = ["days", "trip", "ot"];                      // what the pay page compares between the two papers (app/payroll.py _cross)
const ickWorkFig = (f, x) => {
  const t = Number(x).toLocaleString("en-US", { maximumFractionDigits: 2 });
  return f === "days" ? `${t} วัน` : f === "ot" ? `OT ${t} ชม.` : `ค่าเที่ยว ${Number(x).toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
};
const ickWorkFigs = (v, fields) => fields.map((f) => ickWorkFig(f, ickWorkNorm(f, v.v[f]))).join(" · ");

// the same person's row on the other paper (inbox.get work_pages[n].other: its page and row key, found by his staff code on the server --
// never a row number guessed here), as the screen shows it now: both rows with their unsaved fixes. fields = the figures the two write
// differently (days exact, baht / hours more than 1 apart, a blank on either side no difference -- as the pay page, app/payroll.py _cross).
// null: no other row known, this row's or that row's code is being retyped (the server matched the saved codes -- review, 29 Nov 2026:
// page 7 row 11 retyped 022 -> 023 still offered 022's sheet a copy onto it), or one of the two is deleted / new.
function ickWorkOther(n, v, draft) {
  const wp = ickWorkOf(ick.f, n);
  if (!wp || !v || v.state === "deleted" || v.state === "new" || v.chg.has("code")) return null;
  const o = (wp.other || {})[v.key];
  const owp = o ? ickWorkOf(ick.f, o.n) : null;
  const ov = owp ? ickWorkView(o.n, owp, draft || ick.draft).find((x) => x.key === String(o.key)) : null;
  if (!ov || ov.state === "deleted" || ov.chg.has("code")) return null;
  const fields = ICK_WORK_CMP.filter((f) => {
    const a = ickWorkNorm(f, v.v[f]), b = ickWorkNorm(f, ov.v[f]);
    return typeof a === "number" && typeof b === "number" && (f === "days" ? a !== b : Math.abs(a - b) > 1);
  });
  return { n: o.n, key: String(o.key), say: o.say || (wp.kind === "trip" ? "บันทึกการทำงาน" : "ใบลงเวลา"), view: ov, fields,
    pending: v.chg.size > 0 || ov.chg.size > 0 };
}

// ใช้ของใบนี้ ... ที่หน้า 7 ด้วย (toOther) / ใช้ของหน้า 7 ... ที่ใบนี้: the figures the two papers write differently copied onto the other
// row (or onto this one) as a fix, through the same draft as typing -- saved by บันทึกการแก้ (checked by app/inbox_ai.clean_work_edits),
// marked as edited, typed back or ลบ undoes it. -> the fields copied ([] when they already agree)
function ickWorkAcross(n, v, toOther) {
  const o = ickWorkOther(n, v);
  if (!o || !o.fields.length) return [];
  const [from, toN, toV] = toOther ? [v, o.n, o.view] : [o.view, n, v];
  for (const f of o.fields) ickWorkSet(toN, toV, f, ickWorkNorm(f, from.v[f]));
  return o.fields;
}

function ickWorkEl(pg) {
  const wp = ickWorkOf(ick.f, pg.n);
  if (!wp) return null;
  const kind = wp.kind === "trip" ? "trip" : "table";
  const view = ickWorkView(pg.n, wp, ick.draft);
  const head = el("div", { class: "ick-wk-r head", style: ickWorkTemplate(kind), role: "row" },
    ...ICK_WORK_GRID[kind].map(([f, t]) => el("div", { class: `c c-${f}${ICK_WORK_NUMS.includes(f) ? " num" : ""}`, role: "columnheader", text: t })));
  const table = el("div", { class: "ick-wk", role: "table", "aria-label": ICK_WORK_TITLE[kind] }, head, ...view.map((v) => ickWorkRowEl(pg, wp, v)));
  const unsure = view.filter((v) => v.unsure && !v.ok && v.state !== "deleted" && !v.chg.size);
  const allOk = ickRowsEd() && unsure.length ? el("button", { class: "btn small", type: "button", text: `ถูกแล้วทั้งตาราง (${unsure.length} แถวต้องตรวจ)`,
    title: "ดูกับรูปแล้ว ทุกแถวที่ต้องตรวจในตารางนี้ถูกต้อง", onclick: () => { for (const v of unsure) ickWorkFlag(pg.n, v, "ok", true); ickRepaint(pg.n); } }) : null;
  const live = view.filter((v) => v.state !== "deleted");
  // a trip sheet is one person's: a row can be added only when it has none left (its only row deleted -- review, 29 Nov 2026)
  const add = ickRowsEd() && (kind === "table" || !live.length) ? el("button", { class: "btn small", type: "button", text: "+ เพิ่มคน", onclick: () => {
    const id = ickWorkAdd(pg.n);
    ickRepaint(pg.n);
    const box = document.querySelector(`#inboxCheckView [data-work-key="${pg.n}:+${id}"] input`);
    if (box) box.focus();
  } }) : null;
  // ใส่วันหยุด (summary only: a trip sheet always shows its line): the วันหยุด line on every row of this table, for a แก่งคอย person
  // whose rate changes inside the period (the pay page / ต้องตรวจก่อนสรุปเงินเดือน says whose); rows that have one always show it
  ick.offOn = ick.offOn || new Set();
  const offOn = ick.offOn.has(pg.n);
  const offBtn = kind === "table" && ickRowsEd() && view.length ? el("button", { class: "btn small", type: "button", "aria-pressed": String(offOn),
    text: offOn ? "ซ่อนช่องวันหยุดที่ว่าง" : "ใส่วันหยุด",
    title: "วันหยุดของคนที่อัตราค่าแรงเปลี่ยนกลางงวด — หน้าเงินเดือนใช้แยกค่าแรงตามวันที่",
    onclick: () => { if (offOn) ick.offOn.delete(pg.n); else ick.offOn.add(pg.n); ickRepaint(pg.n); } }) : null;
  const derived = view.some((v) => v.derived && v.state !== "deleted");
  const unchecked = view.some((v) => v.derived && !v.edited && v.state !== "deleted");      // made from the description, nobody checked it
  const busy = ick.rereading === pg.n;
  const again = kind === "trip" && derived && ick.editable && pg.image && ickCanReread(pg.n) ? el("button", { class: "btn small", type: "button", "data-ibx-file": ick.f.id,
    disabled: !!ick.rereading, text: busy ? "กำลังอ่านใหม่…" : "อ่านหน้านี้ใหม่ (เอาตารางใบลงเวลา)", onclick: () => ickReread(pg, "ตารางใบลงเวลา (วัน / ค่าเที่ยว / เบี้ยขยัน)") }) : null;
  return el("div", { class: "ick-card ick-adv-card" }, el("strong", { text: ICK_WORK_TITLE[kind] }),
    unchecked ? el("p", { class: "small warn-text", text: "หน้านี้อ่านก่อนมีตารางใบลงเวลา — แถวนี้ทำจากคำอธิบายหน้า ตรวจกับรูปแล้วกด ถูกแล้ว หรือแก้ตัวเลข หรืออ่านหน้านี้ใหม่" }) : null,
    view.length ? table : el("p", { class: "small muted", text: ickRowsEd() ? "ไม่มีแถว — กด + เพิ่มคน" : "ไม่มีแถว" }),
    el("div", { class: "ick-footbtns" }, allOk, add, offBtn),
    wp.unused ? el("p", { class: "small warn-text", text: wp.unused }) : el("p", { class: "small muted", text: kind === "trip"
      ? "เงินเดือนจ่ายตามใบลงเวลานี้ (บันทึกการทำงานคัดลอกจากใบนี้ ไม่ตรงกันก็จ่ายตามใบนี้) · ไม่ต้องกด ถูกแล้ว ยกเว้นหน้าที่มีจุดเหลือง · เบี้ยขยัน ตามติ๊ก ถ้าไม่ได้ติ๊ก หยุดได้ 4 วัน"
      : "เงินเดือนจ่ายตามใบลงเวลาของแต่ละคน ตารางนี้คัดลอกมา ไม่ตรงกันก็ไม่ต้องแก้ (คนที่ไม่มีใบลงเวลา และค่าเที่ยวที่อยู่ในตารางนี้อย่างเดียว ใช้ตารางนี้)" }),
    el("p", { class: "small muted", text: ickRowsEd() ? (ick.workable ? "แก้แล้วกด บันทึกการแก้ (Ctrl+S) · บันทึกการทำงานอยู่ในเอกสารสิ้นเดือน แก้ที่หน้าตรวจของไฟล์นั้น"
      : "แก้แล้วกด บันทึกการแก้ (Ctrl+S) · ตัวเลขที่ไม่ตรงกับอีกใบ แก้ได้ที่นี่ทั้งสองใบ")
      : ick.editable || ick.workable ? "แก้ตารางนี้ได้เฉพาะผู้มีเมนูรายชื่อพนักงาน (รวมค่าจ้าง)" : "" }), again);
}

// the line under a row: what the other paper writes for the same person and, when the two disagree, the fix right there (owner, 29 Nov
// 2026: "no place for me to edit total when its a reading error like this") -- copy either way, fix the other paper's figures in place
// (แก้หน้า 7), or open that page. Rewritten as the owner types (paint(false)); the inline editor is rebuilt only when opened / closed, so
// typing in it never loses the cursor -- but it goes the moment it has no row to write to (a code retyped), and once the two agree it
// keeps its ปิดช่องแก้ button until it is closed or the page is drawn again (review, 29 Nov 2026: it stayed open with no way to close it).
// -> { box, paint }
// The checked ใบลงเวลา ผลิต of a summary row's person beside the row (owner, 29 Dec 2026: "have you checked the prod ppl against the table
// cards if yes then why doesnt it show here"; pay_watch.slips from app/payroll.py slip_beside): compared as the pay page does
// (kk_slip_row: days as they are, a blank OT = 0), again as the owner types. -> null | { cls: "ok-text" | "warn-text", text }. Pure.
function ickSlipBeside(v, x) {
  if (!x || !v || v.state === "deleted") return null;
  const paper = "ใบลงเวลา ผลิต";
  if (x.state !== "checked") return { cls: "warn-text", text: x.state === "pending" ? `${paper} ของคนนี้ยังไม่ได้ตรวจ` : x.state === "failed" ? `โหลด${paper} ไม่สำเร็จ` : `ไม่มี${paper} ของคนนี้` };
  const amt = (f) => { const n = ickRowAmt(v.v[f]); return Number.isFinite(n) ? n : null; };
  const days = amt("days"), ot = amt("ot"), blank = days === null && ot === null && amt("trip") === null;
  const off = blank ? [] : [["days", days], ["ot", ot || 0]].filter(([f, n]) => n !== null && x[f] !== null && x[f] !== undefined && n !== x[f]);
  const slip = `${paper} หน้า ${x.page}: ${ickWorkFig("days", x.days)} · ${ickWorkFig("ot", x.ot)}`;
  const own = (x.only || []).map((t) => ` · ${t}`).join("");
  if (off.length) return { cls: own ? "warn-text" : "muted", text: `จ่ายตาม ${slip} · แถวนี้คัดลอกไม่ตรง: ${off.map(([f, n]) => ickWorkFig(f, n)).join(" · ")}${own}` };
  return { cls: own ? "warn-text" : "ok-text", text: `${slip}${blank ? "" : " · ตรงกัน"}${own}` };
}

function ickWorkCrossEl(pg, wp, getV, onChange) {
  const ed = ickRowsEd();
  const trip = wp.kind === "trip";
  ick.workOpen = ick.workOpen || new Set();
  const openKey = () => `${pg.n}:${getV().key}`;
  const isOpen = () => ick.workOpen.has(openKey());
  const state = () => { const v = getV(); const o = ickWorkOther(pg.n, v), x = slipOf(v);
    return { v, o, warn: (!!x && x.cls === "warn-text") || !!(v.gap && !v.gap.ok) || (!o && !!(v.differ && !v.copied && v.compare)) }; };
  const toggle = (o) => el("button", { class: "linkbtn small ick-wk-edtoggle", type: "button", text: isOpen() ? `ปิดช่องแก้หน้า ${o.n}` : `แก้หน้า ${o.n}`,
    "aria-expanded": String(isOpen()), onclick: () => {
      if (isOpen()) ick.workOpen.delete(openKey()); else ick.workOpen.add(openKey());
      paint(true);
      const first = isOpen() && box.querySelector ? box.querySelector(".ick-wk-ed input") : null;     // straight into the first box
      const back = box.querySelector ? box.querySelector(".ick-wk-edtoggle") : null;
      if (first) first.focus(); else if (back) back.focus();
    } });
  const slipOf = (v) => (trip ? null : ickSlipBeside(v, ((((ick.f || {}).pay_watch || {}).slips) || {})[ickWorkNorm("code", v.v.code)]));
  const kids = (s) => {
    const x = slipOf(s.v), href = `#attendance/${((ick.f || {}).pay_watch || {}).month}/slips=kk`;
    const g = s.v.state !== "deleted" ? s.v.gap : null;
    return [...(g ? [el("div", { class: `ick-work-cmp small ${g.ok ? "ok-text" : "warn-text"}`, text: g.text })] : []), ...(x ? [el("div", { class: "ick-work-cmp small" }, el("span", { class: x.cls, text: x.text }), x.cls !== "warn-text" ? null : " · ",
      x.cls !== "warn-text" ? null : el("a", { class: "small", href, text: "เปิดใบลงเวลา" }))] : []), ...paperKids(s)];
  };
  const paperKids = ({ v, o }) => {
    if (!o) return v.compare && v.state !== "deleted" ? [el("span", { class: `ick-work-cmp small ${v.copied ? "muted" : v.differ ? "warn-text" : /ตรงกัน$/.test(v.compare) ? "ok-text" : "muted"}`,
      text: v.copied ? `${v.compare} · ${trip ? "คัดลอกไม่ตรง จ่ายตามใบนี้" : "แถวนี้คัดลอกไม่ตรง จ่ายตามใบลงเวลา"}` : `${v.differ ? "ไม่ตรงกับ " : ""}${v.compare}` })] : [];
    const open = el("button", { class: "linkbtn small", type: "button", text: `เปิดหน้า ${o.n}`, title: `ดู${o.say} หน้า ${o.n} กับรูป`,
      onclick: () => ickWorkGoRow(o.n, o.key) });
    if (!o.fields.length) return [el("span", { class: "small" }, el("span", { class: "ok-text", text: `ตรงกับ${o.say} หน้า ${o.n}${o.pending ? " (รอบันทึก)" : ""}` }),
      " · ", open, ed && isOpen() ? " · " : null, ed && isOpen() ? toggle(o) : null)];
    const here = trip ? "ใบนี้" : "แถวนี้", there = trip ? `หน้า ${o.n}` : `ใบลงเวลา หน้า ${o.n}`;
    const mine = ickWorkFigs(v, o.fields), theirs = ickWorkFigs(o.view, o.fields);
    const go = (toOther) => () => {
      ickWorkAcross(pg.n, getV(), toOther);
      const key = getV().key;
      ickRepaint(pg.n);
      if (o.n !== pg.n) ickRepaint(o.n);
      // the row repainted: the cursor back on it (ตรวจ column), not dropped to the top of the page
      const back = document.querySelector(`#inboxCheckView [data-work-key="${pg.n}:${key}"] .c-act button`);
      if (back) back.focus();
    };
    return [
      el("span", { class: "small muted", text: `${o.say} หน้า ${o.n}: ${theirs} — ${here}: ${mine} · ${trip ? "คัดลอกไม่ตรง จ่ายตามใบนี้" : "แถวนี้คัดลอกไม่ตรง จ่ายตามใบลงเวลา"}` }),
      el("div", { class: "ick-wk-x-acts" }, ed ? el("button", { class: "btn small", type: "button", text: `ใช้ของ${here} (${mine}) ที่${there} ด้วย`, onclick: go(true),
        title: `แก้${o.say} หน้า ${o.n} ให้เป็นตัวเลขของ${here} — บันทึกการแก้แล้ว หน้าคำนวณเงินเดือนจะตรงกัน` }) : null,
      ed ? el("button", { class: "btn small", type: "button", text: `ใช้ของ${there} (${theirs}) ที่${here}`, onclick: go(false),
        title: `แก้${here}ให้เป็นตัวเลขของ${o.say} หน้า ${o.n}` }) : null,
      ed ? toggle(o) : null, open),
    ];
  };
  // แก้หน้า 7: that person's row on the other paper -- its compared figures as plain number boxes, each written as a fix of THAT row
  const editorEl = ({ o }) => {
    if (!ed || !o || !isOpen()) return null;
    return el("div", { class: "ick-wk-ed", role: "group", "aria-label": `แก้${o.say} หน้า ${o.n}` },
      el("span", { class: "small muted", text: `${o.say} หน้า ${o.n}${o.view.v.name ? ` (${o.view.v.name})` : ""}:` }),
      ...ICK_WORK_CMP.map((f) => {
        const x = el("input", { type: "text", inputmode: "decimal", class: "num", value: String(o.view.v[f] ?? ""), "aria-label": `${ICK_WORK_LABEL[f]} ${o.say} หน้า ${o.n}` });
        x.addEventListener("input", () => {
          const now = ickWorkOther(pg.n, getV());
          if (now) ickWorkSet(now.n, now.view, f, x.value);
          paint(false);
          onChange();
        });
        x.addEventListener("change", () => { if (o.n !== pg.n && $(`ickP${o.n}`)) ickRepaint(o.n); });
        return el("label", { class: "ick-wk-ed-f" }, el("span", { text: ICK_WORK_LABEL[f] }), x);
      }));
  };
  const s0 = state();
  if (!s0.o || !s0.o.fields.length) ick.workOpen.delete(openKey());     // drawn afresh with nothing left to fix: the editor closed
  const k0 = kids(s0);
  const msg = el("div", { class: "ick-wk-x-msg" }, ...k0);
  let editor = editorEl(s0);
  // the note spans the whole row, as one cell of it (a row's children are cells to a screen reader)
  const span = String((ICK_WORK_GRID[trip ? "trip" : "table"] || []).length);
  const box = el("div", { class: `ick-wk-x${s0.warn ? " warn" : ""}`, role: "cell", "aria-colspan": span }, msg, editor);
  box.hidden = !k0.length;
  const paint = (whole) => {
    const s = state();
    if (!s.o && isOpen()) { ick.workOpen.delete(openKey()); whole = true; }   // no row to write to any more (a code retyped): no editor
    const k = kids(s);
    fill(msg, ...k);
    box.className = `ick-wk-x${s.warn ? " warn" : ""}`;
    if (whole) { editor = editorEl(s); fill(box, msg, editor); }
    box.hidden = !k.length;
  };
  return { box, paint };
}

// เปิดหน้า 7 from the other paper: that page shown (or, with every page on the screen, left as it is) and the person's row brought into
// view and its first box focused -- not the top of a 20-row table to look through (review, 29 Nov 2026)
function ickWorkGoRow(n, key) {
  const sel = `#inboxCheckView [data-work-key="${n}:${key}"]`;
  if (!(ick.page === "all" && document.querySelector(sel))) { ick.page = n; ickRender(); window.scrollTo(0, 0); }
  const row = document.querySelector(sel);
  if (!row) return;
  if (row.scrollIntoView) row.scrollIntoView({ block: "center" });
  const first = row.querySelector("input:not([disabled]), button:not([disabled])");
  if (first) first.focus({ preventScroll: true });
  row.classList.add("flash");
  setTimeout(() => row.classList.remove("flash"), 1600);
}

function ickWorkRowEl(pg, wp, v0) {
  let v = v0;
  const ro = !ickRowsEd() || v.state === "deleted";
  const refresh = () => { v = ickWorkView(pg.n, ickWorkOf(ick.f, pg.n), ick.draft).find((x) => x.key === v.key) || v; };
  const inp = (f, attrs) => {
    const x = el("input", { type: "text", value: String(v.v[f] ?? ""), ...attrs });
    x.disabled = ro;
    return x;
  };
  const kind = wp.kind === "trip" ? "trip" : "table";
  const trip = kind === "trip";
  const lab = (f) => el("span", { class: "ick-wk-lab", "aria-hidden": "true", text: ICK_WORK_LABEL[f] });
  const code = inp("code", { maxlength: "12", placeholder: trip ? "016" : "SB-XX000", "aria-label": "รหัส", class: "code" });
  const name = trip || v.added ? inp("name", { maxlength: "100", placeholder: "ชื่อ", "aria-label": "ชื่อ" }) : null;
  const boxes = {};
  for (const [f] of ICK_WORK_COLS[kind]) {
    if (f === "bonus") {
      const sel = el("select", { "aria-label": "เบี้ยขยัน" }, ...ICK_WORK_BONUS.map(([val, t]) => el("option", { value: val, text: t })));
      sel.value = String(v.v.bonus ?? "");
      sel.disabled = ro;
      boxes[f] = sel;
    } else if (f === "note") boxes[f] = inp(f, { maxlength: "100", "aria-label": ICK_WORK_LABEL[f], class: "note" });
    else boxes[f] = inp(f, { inputmode: "decimal", "aria-label": ICK_WORK_LABEL[f], class: "num" });       // every figure a plain number box
  }
  // the staff code the pay page matched the row to ("016" on a แก่งคอย sheet = SB-KK016), until the code is retyped
  // with the registered name (owner, 29 Nov 2026: "can i know who this person is like proper name the read is bad"): always shown once
  // matched, so a badly read name can be checked against who will really be paid. A line of its own under รหัส + ชื่อ (owner, 28 Dec
  // 2026, "a lot of misalignments": it hung out of the รหัส cell, so a name on two lines was printed over it)
  const known = v.code ? (((ick.f || {}).work_names || {})[v.code] || "") : "";
  const who = v.code && (known || v.code !== ickWorkNorm("code", v.v.code))
    ? el("div", { class: "ick-wk-who small muted", role: "cell", text: `= ${v.code}${known ? ` ${known}` : " (ไม่พบในรายชื่อพนักงาน)"}` }) : null;
  const flagText = el("span", {});
  const flag = !v.added ? el("span", { class: "ick-flag" }, flagText) : null;
  // ถูกแล้ว on every row the reader gave, in the row's own last column (owner, 29 Nov 2026: it was off-screen, the row scrolled sideways)
  const okBtn = !ro && !v.added ? el("button", { class: "linkbtn small ick-okbtn", type: "button" }) : null;
  const del = el("button", { class: "linkbtn small", type: "button", text: v.state === "deleted" ? "เอาคืน" : "ลบ",
    "aria-label": v.state === "deleted" ? "เอาแถวนี้คืน" : "ลบแถวนี้" });
  del.disabled = !ickRowsEd();
  const cell = (f, ...kids) => el("div", { class: `c c-${f}${ICK_WORK_NUMS.includes(f) ? " num" : ""}`, role: "cell" }, ...kids);
  const cells = { code: cell("code", lab("code"), code),
    name: cell("name", lab("name"), name || el("span", { class: "ick-wk-name", text: v.v.name || "–" }), flag) };
  ICK_WORK_COLS[kind].forEach(([f], i) => { cells[f] = cell(f, lab(f), boxes[f]); cells[f].className += ` f${i + 1}`; });
  // วันหยุด: a line of its own under the figures, its label beside the box (ickWorkOffShown says when it is drawn)
  const offBox = ickWorkOffShown(kind, v, ick.offOn && ick.offOn.has(pg.n))
    ? inp("off", { maxlength: "120", placeholder: "11, 12, 13", "aria-label": "วันหยุด (เลขวันที่ของงวด)", class: "off",
      title: "วันที่ไม่ได้ทำงานในงวด เช่น 11, 12, 13 หรือ 11-13 · 0 = ไม่ได้หยุด · ว่าง = ไม่รู้ — ใช้แยกค่าแรงเมื่ออัตราเปลี่ยนกลางงวด" }) : null;
  if (offBox) {
    offBox.value = ickOffText(v.v.off);
    cells.off = el("div", { class: "c c-off", role: "cell", "aria-colspan": String(ICK_WORK_COLS[kind].length + 1) },
      el("span", { class: "ick-wk-offlab", "aria-hidden": "true", text: "วันหยุด" }), offBox,
      el("span", { class: "ick-wk-offhint small muted", text: "เช่น 11-13 · 0 = ไม่หยุด" }));
  }
  const cross = ickWorkCrossEl(pg, wp, () => v, () => ickRefresh());
  const row = el("div", { class: `ick-wk-r${offBox ? " has-off" : ""}`, style: ickWorkTemplate(kind), role: "row", "data-work-key": `${pg.n}:${v.key}` },
    cells.code, cells.name, ...ICK_WORK_COLS[kind].map(([f]) => cells[f]), cell("act", okBtn, del), who, cells.off || null, cross.box);
  const savedOk = !!((((((ick.saved || {}).work || {})[pg.n] || {}).edits || {})[v.key] || {}).ok);
  const noted = !!flag && v.state !== "deleted" && (v.unsure || savedOk);      // has a note's line under the name; none is added or taken away by a press
  const paint = () => {
    const unsure = v.unsure && !v.chg.size && v.state !== "deleted";
    if (who) who.hidden = v.chg.has("code");
    row.className = ["ick-wk-r", offBox ? "has-off" : "", who && !who.hidden ? "has-who" : "", v.state, v.edited ? "edited" : "", unsure && !v.ok ? "unsure" : ""].filter(Boolean).join(" ");
    for (const f of ICK_WORK_FIELDS) if (cells[f]) cells[f].classList.toggle("chg", v.state !== "new" && v.chg.has(f));
    if (flag) {
      flag.hidden = !noted;
      flagText.className = v.ok || !unsure ? "ok-text" : "warn-text";
      flagText.textContent = v.chg.size ? "แก้แล้ว (รอบันทึก)" : v.ok ? (savedOk ? "ตรวจกับรูปแล้ว" : "ถูกแล้ว (รอบันทึก)")
        : !unsure ? "\u00a0" : v.derived ? "ทำจากคำอธิบายหน้า" : "อ่านไม่ชัด";
    }
    if (okBtn) {                                     // pressed = green with a tick; the same words, so the column never wraps to a second line
      okBtn.textContent = "ถูกแล้ว";
      okBtn.classList.toggle("on", v.ok);
      okBtn.ariaPressed = String(!!v.ok);
      okBtn.title = v.ok ? "ดูกับรูปแล้ว ถูกต้อง — กดอีกครั้งเพื่อเอาออก" : "ดูกับรูปแล้ว แถวนี้ถูกต้อง";
    }
  };
  const on = (f, input, ev = "input") => input && input.addEventListener(ev, () => {
    ickWorkSet(pg.n, v, f, input.value);
    refresh();
    paint();
    cross.paint(false);
    ickRefresh();
  });
  on("code", code);
  on("name", name);
  for (const [f] of ICK_WORK_COLS[kind]) on(f, boxes[f], f === "bonus" ? "change" : "input");
  on("off", offBox);
  // with every page on the screen (ทุกหน้า) the other paper's row shows the new comparison once the box is left
  for (const x of [code, ...Object.values(boxes)]) x.addEventListener("change", () => {
    const o = (wp.other || {})[v.key];
    if (o && o.n !== pg.n && $(`ickP${o.n}`)) ickRepaint(o.n);
  });
  if (okBtn) okBtn.onclick = () => { ickWorkFlag(pg.n, v, "ok", !v.ok); refresh(); paint(); cross.paint(false); ickRefresh(); };
  del.onclick = () => { ickWorkToggle(pg.n, v); ickRepaint(pg.n); };
  paint();
  return row;
}

async function ickReread(pg, what = "ช่องส่วนกลาง / ความผิด / อุปกรณ์ รายคน") {
  const f = ick.f;
  if (!f || ick.rereading) return;
  if (ickDirty()) { ickSay("มีการแก้ที่ยังไม่ได้บันทึก — บันทึกการแก้ก่อน แล้วค่อยอ่านหน้านี้ใหม่", true); return; }
  const gone = (ick.saved.rows || {})[pg.n] || (ick.saved.work || {})[pg.n];
  if (!confirm(`อ่านหน้า ${pg.n} ใหม่ด้วย AI เพื่อเอา${what}?\nใช้ค่า AI 1 ครั้ง (1 หน้า) · บรรทัดของหน้านี้จะอ่านใหม่ด้วย${gone ? " · การแก้ตารางของหน้านี้ที่บันทึกไว้จะหายไป" : ""}${f.status === "booked" ? " และไฟล์นี้จะลงบัญชีใหม่ทันที" : ""}`)) return;
  ick.rereading = pg.n;
  ickRender();
  await ibxRun(f.id, async () => {
    try {
      const res = await api(`/api/accounts/inbox/${f.id}/pages/reread`, jsonOpts("POST", { pages: [pg.n] }));
      if (ick.f === f) {
        const failed = ibxRebookFailed(res).map((x) => x.text);
        const bad = ((res.reread || {}).failed || []).length > 0;
        ick.msg = res.message ? { text: res.message, bad: true }
          : { text: `${bad ? `อ่านหน้า ${pg.n} ใหม่ไม่สำเร็จ — ยังใช้ที่อ่านไว้เดิม` : `อ่านหน้า ${pg.n} ใหม่แล้ว`}${res.booked_again ? " · ลงบัญชีใหม่แล้ว" : ""}${failed.length ? ` · ${failed.join(" · ")}` : ""}`, bad: bad || failed.length > 0 };
        ickTake(res);
      }
    } catch (err) { ick.msg = { text: err.message, bad: true }; }
  });
  ick.rereading = null;
  ickRender();
}

const ICK_SCAN_WAITS = [2000, 4000, 8000, 15000, 30000];      // about a minute: longer than a new version takes to come up
function ickScan(pg) {
  const box = el("div", { class: "ick-scan" });
  const none = () => fill(box, el("p", { class: "ick-noimg", text: "ไม่มีรูปหน้านี้" }));
  if (!pg.image) { none(); return box; }
  // the picture is there but did not come (owner, 29 Dec 2026, หน้า 26 opened in the seconds a new version was being put up: "why no
  // photo" -- the page said there was none): asked for again by itself, then by a button; ไม่มีรูปหน้านี้ only when the file has none
  const src = `/api/accounts/inbox/${ick.id}/page/${pg.n}?token=${encodeURIComponent(state.token)}`;
  let tries = 0;
  const load = () => {
    const img = el("img", { alt: `หน้า ${pg.n}`, loading: "lazy", src: tries ? `${src}&again=${tries}` : src });
    img.onerror = () => {
      const wait = ICK_SCAN_WAITS[tries++];
      fill(box, el("div", { class: "ick-noimg" }, el("p", { text: wait ? "โหลดรูปไม่สำเร็จ กำลังลองใหม่…" : "โหลดรูปไม่สำเร็จ" }),
        el("button", { class: "btn small", type: "button", text: "โหลดรูปอีกครั้ง", onclick: load })));
      if (wait) setTimeout(() => { if (box.isConnected && !box.querySelector("img")) load(); }, wait);
    };
    img.onclick = () => img.classList.toggle("zoom");
    fill(box, img, el("p", { class: "muted small ick-hint", text: "กดที่รูปเพื่อขยาย" }));
  };
  load();
  return box;
}

// a memo, an HR paper, a cover or the typed fuel table: what it says, who it is about, and that it is not booked
function ickCard(pg) {
  const noted = pg.rows.find((r) => r.dest_kind === "noted");
  let body = null;
  if (pg.summary && /^\s*\{/.test(pg.summary)) {
    try {
      const parts = JSON.parse(pg.summary);
      body = el("ul", { class: "small ick-parts" }, ...Object.entries(parts).map(([k, v]) => el("li", {}, `${ICK_PARTS[k] || (pg.kind === "fuel_table" ? `รถ ${k}` : k)} `, el("b", { text: `${fmtMoney(v)} ฿` }))));
    } catch (_) { body = null; }
  }
  if (!body && pg.summary) body = el("p", { class: "small", text: pg.summary });
  return el("div", { class: "ick-card" },
    el("strong", { text: pg.title || pg.kind_th || `หน้า ${pg.n}` }), body,
    pg.person ? el("div", { class: "small" }, el("span", { class: "muted", text: "เกี่ยวกับ: " }), pg.person) : null,
    pg.written != null ? el("div", { class: "small muted", text: `ยอดที่เขียนบนกระดาษ ${fmtMoney(pg.written)} ฿` }) : null,
    el("div", {}, el("span", { class: "ick-dest noted", text: noted ? noted.dest : "ไม่ลงบัญชี · ข้อมูลประกอบ" })));
}

function ickTable(pg) {
  const lines = ickLinesOf(pg, ick.draft);
  const on = lines.filter((l) => l.state === "book" || l.state === "new" || l.state === "unapplied"), off = lines.filter(ickOff);
  const total = el("div", { class: "ick-total", "data-total": String(pg.n) });
  const add = pg.canAdd && ick.editable ? el("button", { class: "btn small", type: "button", text: "+ เพิ่มบรรทัด", onclick: () => ickAdd(pg, lines) }) : null;
  const unsure = lines.filter((l) => l.flag && !l.added && l.state !== "deleted" && !ickChanged(l).size);
  const allOk = unsure.length && ick.editable ? el("button", { class: "btn small", type: "button", text: `ถูกแล้วทั้งหน้า (${unsure.length} บรรทัดอ่านไม่ชัด)`,
    title: "ดูกับรูปแล้ว ทุกบรรทัดที่อ่านไม่ชัดในหน้านี้ถูกต้อง", onclick: () => { for (const l of unsure) ickSetOk(l.key, true); ickRepaint(pg.n); } }) : null;
  const byLine = ickHrSplit(ick.f, pg).byLine;
  const withHr = (l) => [ickLineEl(pg, l), ...byLine.filter((it) => it.line_key === l.key).map(ickHrEl)];
  const box = el("div", { class: "ick-lines" },
    el("div", { class: "ick-r head", "aria-hidden": "true" }, ...["วันที่", "รายการ", "บาท", "บัญชี", "รถ", "ไปที่", ""].map((t, i) => el("span", { class: `c-${["date", "text", "amt", "acc", "veh", "dest", "act"][i]}`, text: t }))),
    ...on.flatMap(withHr),
    !on.length ? el("p", { class: "muted small ick-empty", text: "ไม่มีบรรทัดที่จะลงบัญชีจากหน้านี้" }) : null,
    off.length ? el("div", { class: "ick-divider", text: "ไม่ลงบัญชีจากหน้านี้" }) : null,
    ...off.flatMap(withHr),
    el("div", { class: "ick-foot" }, total, el("span", { class: "ick-footbtns" }, allOk, add)));
  ickPaintTotal(pg, total);
  return box;
}

// a list's title without what changes from page to page (its month, หน้าที่ 2, (ต่อ), spaces) -- as app/acc_docs._list_name
const ickListName = (t) => String(t || "").replace(/เดือน\s*[ก-๙.]+\s*\d{2,4}|\(?หน้า(?:ที่)?\s*\d+(?:\s*\/\s*\d+)?\)?|\(ต่อ\)/g, "").replace(/\s+/g, "");

// the page's lines with the bookkeeper's own amount for the fuel that is on น้ำมันเงินสด already (a misread figure is not a gap)
const ickBooksOf = (pg, l) => (l.state === "cashfuel" && !l.chg.has("amount") && (pg.books || {})[l.key]) || null;
function ickBooksSum(pg, lines) {
  return Math.round(lines.reduce((t, l) => { const h = ickBooksOf(pg, l); return h == null ? t : t + h - (Number.isFinite(ickNum(l.v.amount)) ? ickNum(l.v.amount) : 0); }, ickPageSum(lines)) * 100) / 100;
}

function ickPaintTotal(pg, box) {
  const target = box || document.querySelector(`#inboxCheckView [data-total="${pg.n}"]`);
  if (!target) return;
  const a = ickPageSum(ickLinesOf(pg, ick.draft)), b = pg.written;
  if (b == null) { fill(target, el("span", { class: "muted", text: `รวมบรรทัด ${fmtMoney(a)} ฿ · ไม่มียอดบนกระดาษ (ยอดรวมอาจเขียนไว้ที่หน้าถัดไป)` })); return; }
  // a list over two pages has one total, written under its last page, for the whole list (owner, 29 Nov 2026)
  // -- or its total so far is carried forward: a later page's total then covers the pages before it, theirs written or not (29 Dec 2026).
  // The same rule as the server's (app/acc_docs.page_totals): right only when it adds up; as read first, then with the amounts the
  // bookkeeper has checked on น้ำมันเงินสด for the fuel lines that are there already.
  const all = ickPages(ick.f), at = all.findIndex((x) => x.n === pg.n);
  const carried = (sum) => {
    let t = 0;
    for (let i = at - 1; i >= 0; i--) {
      const q = all[i];
      if (q.kind !== pg.kind || ickListName(q.title) !== ickListName(pg.title)) break;
      t += sum(q);
      if (t > 0 && Math.abs(t + sum(pg) - b) < 0.5) return t;
    }
    return 0;
  };
  const asRead = (q) => ickPageSum(ickLinesOf(q, ick.draft)), hers = (q) => ickBooksSum(q, ickLinesOf(q, ick.draft));
  const ok = Math.abs(a - b) < 0.5, before = ok ? 0 : carried(asRead), run = before > 0;
  const c = hers(pg), withHers = !ok && !run && Math.abs(a - c) >= 0.005 && (Math.abs(c - b) < 0.5 || carried(hers) > 0);
  fill(target, el("span", { class: ok || run || withHers ? "ok-text" : "warn-text",
    text: ok ? `✓ รวมบรรทัด ${fmtMoney(a)} = บนกระดาษ ${fmtMoney(b)} ฿`
      : withHers ? `✓ ตรงกับบนกระดาษ ${fmtMoney(b)} ฿ เมื่อใช้ยอดในน้ำมันเงินสด (อ่านจากรูปได้ ${fmtMoney(a)})`
      : run ? `✓ รวมบรรทัด ${fmtMoney(a)} + หน้าก่อน ${fmtMoney(before)} = บนกระดาษ ${fmtMoney(b)} ฿ (ยอดรวมทั้งใบ)`
        : `รวมบรรทัด ${fmtMoney(a)} · บนกระดาษ ${fmtMoney(b)} · ต่าง ${fmtMoney(Math.abs(a - b))} ฿` }));
}

function ickAccSelect(code) {
  const list = ick.f.accounts || [];
  const s = el("select", { "aria-label": "บัญชี" }, ...list.map(([c, n]) => el("option", { value: c, text: `${c} ${n}` })));
  if (code && !list.some((x) => x[0] === code)) s.prepend(el("option", { value: code, text: code }));
  s.value = code || "7900";
  return s;
}

function ickVehSelect(vid) {
  const s = el("select", { "aria-label": "รถ" }, el("option", { value: "", text: "— ไม่ระบุรถ —" }));
  const by = new Map();
  for (const v of ick.f.vehicles || []) { const b = v.branch || "อื่นๆ"; if (!by.has(b)) by.set(b, []); by.get(b).push(v); }
  for (const [b, vs] of by) {
    s.append(el("optgroup", { label: `สาขา${b}` }, ...vs.slice().sort((x, y) => num(x.vehicle_number) - num(y.vehicle_number))
      .map((v) => el("option", { value: v.id, text: ickVehLabel(v) }))));
  }
  s.value = vid || "";
  return s;
}

const ickTruckAcc = () => new Set(ick.f.truck_accounts || ICK_TRUCK_ACC);

function ickLineEl(pg, l0) {
  let l = l0;
  const ro = !ick.editable || l.state === "deleted";
  const amtText = (v) => (typeof v === "number" ? fmtMoney(v) : String(v ?? ""));
  const date = el("input", { type: "date", value: l.v.date || "", "aria-label": "วันที่" });
  const text = el("input", { type: "text", value: l.v.text || "", maxlength: "200", "aria-label": "รายการ", placeholder: l.state === "new" ? "รายการ" : null });
  const amt = el("input", { type: "text", inputmode: "decimal", value: amtText(l.v.amount), "aria-label": "บาท", placeholder: l.state === "new" ? "0.00" : null });
  const acc = ickAccSelect(l.v.account);
  const veh = ickVehSelect(l.v.vehicle_id);
  const dest = el("span", { class: "ick-dest" });
  const del = el("button", { class: "linkbtn small", type: "button", text: l.state === "deleted" ? "เอาคืน" : "ลบ",
    "aria-label": l.state === "deleted" ? "เอาบรรทัดนี้คืน" : "ลบบรรทัดนี้" });
  for (const x of [date, text, amt, acc, veh]) x.disabled = ro;
  del.disabled = !ick.editable;
  if (ickTableLine(pg, l.key)) {                  // the list's one line: its amount is the per-person table's sum (review, 29 Nov 2026)
    amt.disabled = del.disabled = true;
    amt.title = del.title = "ยอดนี้คือผลรวมของตารางรายคนด้านล่าง — แก้ยอดเบิกของแต่ละคนในตาราง";
  }
  const cell = (cls, ...kids) => el("span", { class: `c-${cls}` }, ...kids);
  // อ่านไม่ชัด + ถูกแล้ว: the owner checked it against the scan and it is right -- nothing to retype (owner, 28 Nov 2026)
  const okNow = () => !!((ick.draft.edits || {})[l.key] || {}).ok;
  const okBtn = l.flag && !ro && !l.added ? el("button", { class: "linkbtn small ick-okbtn", type: "button" }) : null;
  const flagText = l.flag ? el("span", {}) : null;
  const flag = l.flag ? el("span", { class: "ick-flag" }, flagText, okBtn) : null;
  // the note stays under the box whatever is pressed or typed, only its words change: the row keeps its height (owner, 29 Dec 2026)
  const paintFlag = () => {
    if (!flag) return;
    const typed = ickChanged(l).size > 0, ok = okNow();
    flagText.className = typed || ok ? "ok-text" : "warn-text";
    flagText.textContent = typed ? "แก้แล้ว (รอบันทึก)" : ok ? "ถูกแล้ว (รอบันทึก) " : "อ่านไม่ชัด ";
    if (okBtn) { okBtn.hidden = typed; okBtn.textContent = ok ? "ยกเลิก" : "ถูกแล้ว"; }
  };
  if (okBtn) okBtn.onclick = () => { ickSetOk(l.key, !okNow()); paintFlag(); ickRefresh(); };
  const accNote = el("span", { class: "ick-accnote muted small", hidden: true });
  const cells = { date: cell("date", date), text: cell("text", text, flag), amount: cell("amt", amt), account: cell("acc", acc, accNote), vehicle_id: cell("veh", veh) };
  const row = el("div", { class: `ick-r ${l.state}${l.row && l.row.edited ? " edited" : ""}`, "data-key": l.key },
    cells.date, cells.text, cells.amount, cells.account, cells.vehicle_id, cell("dest", dest), cell("act", del));
  const paint = () => {
    const ch = ickChanged(l);
    row.className = `ick-r ${l.state}${l.row && l.row.edited ? " edited" : ""}`;
    for (const f of ICK_FIELDS) {
      const un = l.state !== "unapplied" && l.unapplied.has(f) && !ch.has(f);       // saved, but not what the server used
      cells[f].classList.toggle("chg", l.state !== "new" && ch.has(f));
      cells[f].classList.toggle("unapplied", un);
      cells[f].title = un ? "ที่แก้ไว้ใช้ไม่ได้ — ดูหมายเหตุจากการอ่าน" : "";
    }
    veh.hidden = !ickTruckAcc().has(acc.value) && !veh.value;
    const [k, t] = ickDest(l, ick.f.accounts, ick.f.vehicles);
    dest.className = `ick-dest ${k}`;
    dest.textContent = t;
    paintFlag();
  };
  const on = (f, input, read) => {
    const go = () => {
      ickSet(l, f, read());
      l = ickLinesOf(pg, ick.draft).find((x) => x.key === l.key) || l;
      paint();
      ickPaintTotal(pg);
      ickRefresh();
    };
    input.addEventListener("input", go);
    input.addEventListener("change", go);
  };
  on("date", date, () => date.value);
  on("text", text, () => text.value);
  on("amount", amt, () => amt.value);
  on("account", acc, () => acc.value);
  on("vehicle_id", veh, () => veh.value || null);
  // retyped รายการ -> its บัญชี re-picked from the new wording, unless the owner picked the บัญชี himself (owner, 28 Nov 2026)
  const auto = ick.autoAcc || (ick.autoAcc = new Set()), manual = ick.manualAcc || (ick.manualAcc = new Set());
  acc.addEventListener("change", (e) => { if (e.isTrusted) { auto.delete(l.key); manual.add(l.key); accNote.hidden = true; } });
  text.addEventListener("change", async () => {
    const t = text.value.trim();
    const picked = () => manual.has(l.key) || (l.state !== "new" && ickChanged(l).has("account") && !auto.has(l.key));
    if (ro || !t || picked() || (l.state !== "new" && !ickChanged(l).has("text"))) return;
    accNote.hidden = false;
    accNote.textContent = "กำลังเลือกหมวดจากชื่อ…";
    let r = null;
    try { r = await api("/api/accounts/inbox/suggest-account", jsonOpts("POST", { text: t })); } catch (err) { r = null; }
    if (text.value.trim() !== t || picked() || !r || !r.account) { accNote.hidden = !auto.has(l.key); if (!r || !r.account) accNote.textContent = ""; return; }
    auto.add(l.key);
    if (acc.value !== r.account) { acc.value = r.account; acc.dispatchEvent(new Event("change")); }
    accNote.textContent = r.source === "history" && r.like ? `หมวดตามชื่อใหม่ (เหมือน “${r.like}” ที่เคยลง)` : "หมวดตามชื่อใหม่";
  });
  del.onclick = () => ickToggle(pg, l);
  paint();
  return row;
}

function ickSetOk(key, on) {
  const d = ick.draft, e = { ...(d.edits[key] || {}) };
  if (on) e.ok = true; else delete e.ok;
  if (Object.keys(e).length) d.edits[key] = e; else delete d.edits[key];
}

// one field typed: kept as a fix of that line (typed back to what it was, the fix goes away)
function ickSet(l, field, value) {
  const d = ick.draft;
  if (l.added) {
    const a = d.added.find((x) => x.id === l.id);
    if (a) a[field] = value;
    else if (l.row) d.added.push({ id: l.id, page: l.row.page, ...l.base, [field]: value });
    return;
  }
  const e = { ...(d.edits[l.key] || {}) };
  const saved = ((ick.saved.edits || {})[l.key] || {})[field];
  if (saved !== undefined && ickEq(field, value, saved)) e[field] = saved;              // typed back to what is saved
  else if (saved === undefined && ickEq(field, value, l.base[field])) delete e[field];  // typed back to what was read: no fix
  else e[field] = value;
  if (Object.keys(e).length) d.edits[l.key] = e; else delete d.edits[l.key];
}

function ickToggle(pg, l) {
  const d = ick.draft;
  if (l.added && !l.inSaved) d.added = d.added.filter((a) => a.id !== l.id);
  else if (l.added) {
    const a = d.added.find((x) => x.id === l.id);
    if (a) { if (a._gone) delete a._gone; else a._gone = true; }
    else { const s = (ick.saved.added || []).find((x) => x.id === l.id); if (s) d.added.push({ ...s }); }
  } else {
    const e = { ...(d.edits[l.key] || {}) };
    if (e.delete) delete e.delete; else e.delete = true;
    if (Object.keys(e).length) d.edits[l.key] = e; else delete d.edits[l.key];
  }
  ickRepaint(pg.n);
}

function ickAdd(pg, lines) {
  const last = [...lines].reverse().find((l) => l.state !== "deleted");
  const p = ick.f.preview || {};
  const id = ickNewId();
  ick.draft.added.push({ id, page: pg.n, date: (last && last.v.date) || ickHalfStart(p.month, p.half), text: "", amount: "",
    account: (last && last.v.account) || (pg.read_kind === "fuel" ? "6130" : "7900") });
  ickRepaint(pg.n);
  const row = document.querySelector(`#inboxCheckView [data-key="p${pg.n}:${id}"] .c-text input`);
  if (row) row.focus();
}

function ickRepaint(n) {
  const pg = ickPages(ick.f).find((x) => x.n === n);
  const old = $(`ickP${n}`);
  if (pg && old) old.replaceWith(ickPageEl(pg));
  ickRefresh();
}

// the bar: how many fixes wait, whether ลงบัญชี may go, the file's totals as they stand on the screen
function ickRefresh() {
  const f = ick.f;
  if (!f) return;
  const n = ickCount(ick.saved, ick.draft);
  const save = $("ickSave"), book = $("ickBook"), why = $("ickWhy"), totals = $("ickTotals");
  if (save) {
    save.textContent = ick.saving ? "กำลังบันทึก…" : n ? `บันทึกการแก้ (${n})` : "บันทึกการแก้";
    save.disabled = !n || !!ick.saving || ibx.busy.has(f.id);
    save.className = n ? "btn primary" : "btn";
    save.title = "Ctrl+S";
  }
  if (book) {
    book.disabled = n > 0 || !!ick.saving || ibx.busy.has(f.id);
    book.className = n ? "btn" : book.textContent === "ลงบัญชี" ? "btn primary" : "btn";
  }
  if (why) why.textContent = n ? "บันทึกการแก้ก่อน แล้วค่อยลงบัญชี" : "";
  const hrBox = $("ickHr"), hrRead = $("ickHrRead");
  if (hrBox) {
    const items = ickHrItems(f), pending = items.filter((it) => it.status === "pending");
    const stuck = (f.hr || {}).access === "ok" ? pending.filter((it) => it.block).length : 0, waiting = pending.length - stuck;
    hrBox.textContent = !items.length ? "" : !pending.length ? `เรื่องพนักงาน: ตัดสินครบแล้ว (${items.length})`
      : `เรื่องพนักงาน: ${waiting} รอบันทึก${stuck ? ` · ${stuck} บันทึกไม่ได้ (มีแล้ว / ต้องเลือก) — กดไม่บันทึกหรือแก้` : ""}`;
    hrBox.className = `ick-hr-count${waiting ? " wait" : ""}`;
  }
  if (hrRead) { hrRead.textContent = ickHr.reading ? "กำลังอ่าน…" : "อ่านเรื่องพนักงาน"; hrRead.disabled = ickHr.reading || ibx.busy.has(f.id); }
  if (totals && !ickPapers(f.preview)) {
    const b = ((f.preview || {}).batches || [])[0] || {};
    // รวมแถว = what will be booked; the paper's own total also holds the fuel already on the cash-fuel page, so the difference counts it
    let rows = 0, cf = 0;
    for (const pg of ickPages(f)) {
      if (!pg.money && !pg.canAdd) continue;
      for (const l of ickLinesOf(pg, ick.draft)) {
        const a = Number.isFinite(ickNum(l.v.amount)) ? ickNum(l.v.amount) : 0;
        if (l.state === "book" || l.state === "new") rows += a; else if (l.state === "cashfuel") cf += ickBooksOf(pg, l) ?? a;      // a copy is in neither: the file's total counts the list once
      }
    }
    rows = Math.round(rows * 100) / 100; cf = Math.round(cf * 100) / 100;
    const ft = b.file_total, cfText = cf ? ` (+ มีแล้วในน้ำมันเงินสด ${ibxMoney(cf)})` : "";
    fill(totals, ft != null
      ? el("span", { class: ibxSame(ft, rows + cf) ? "ok-text" : "warn-text", text: `ยอดในไฟล์ ${ibxMoney(ft)} · รวมแถว ${ibxMoney(rows)}${cfText} · ต่าง ${ibxMoney(Math.abs(ft - rows - cf))} ฿` })
      : el("span", { class: "muted", text: `ไฟล์ไม่มียอดรวม · รวมแถว ${ibxMoney(rows)}${cfText} ฿` }));
  }
  ickWaitRefresh();
  ickSay(ick.msg ? ick.msg.text : "", ick.msg ? ick.msg.bad : false);
}

async function ickSave() {
  if (!ick.f || !ickDirty() || ick.saving) return;
  const f = ick.f;
  ick.saving = true;
  const main = $("ickMain");
  if (main) { main.inert = true; main.setAttribute("aria-busy", "true"); }      // nothing typed while it saves (a re-book takes seconds)
  ickRefresh();
  let res = null;
  await ibxRun(f.id, async () => {
    // version: the fixes this page opened with -- saved from another tab meanwhile, the server refuses instead of wiping them
    try { res = await api(`/api/accounts/inbox/${f.id}/edits`, jsonOpts("POST", { line_edits: ickPayload(ick.draft), version: ick.version })); }
    catch (err) { ick.msg = { text: err.message, bad: true }; }
  });
  ick.saving = false;
  if (main) { main.inert = false; main.removeAttribute("aria-busy"); }
  if (res) {
    const failed = ibxRebookFailed(res).map((x) => x.text);
    ick.msg = res.message ? { text: res.message, bad: true }
      : { text: (res.booked_again ? "บันทึกแล้ว · ลงบัญชีใหม่ตามที่แก้แล้ว" : "บันทึกแล้ว") + (failed.length ? ` · ${failed.join(" · ")}` : ""), bad: failed.length > 0 };
    ickTake(res);
    ickRender();
  } else ickRefresh();
}

async function ickBook() {
  const f = ick.f;
  if (!f || ickDirty()) return;
  const sup = ibxSuperseded(f);
  if (sup && !confirm(`${f.file_name} ถูกแทนที่ด้วย ${sup.by || "ไฟล์ที่ส่งทีหลัง"} แล้ว\nถ้าลงบัญชีไฟล์นี้อีกครั้ง รายการจากไฟล์นี้จะกลับไปแทนของ${sup.by ? ` ${sup.by}` : "ไฟล์นั้น"} ในบัญชี\nลงบัญชีไฟล์นี้อีกครั้งไหม?`)) return;
  let ok = false;
  await ibxRun(f.id, async () => {
    try {
      const r = await api(`/api/accounts/inbox/${f.id}/book`, { method: "POST" });
      ibx.msgs = [{ text: `${f.file_name}: ลงบัญชีแล้ว ${fmtMoney(r.booked_total || 0)} ฿${r.rebooked ? ` · ลงใหม่ ${ibxInt(r.rebooked)} ไฟล์ที่เกี่ยวข้องให้ด้วย` : ""}` }, ...ibxRebookFailed(r)];
      ok = true;
    } catch (err) { ick.msg = { text: err.message, bad: true }; }
  });
  if (ok) { ick.saved = ick.draft = null; goHash("#accounts-in"); } else ickRefresh();
}

// a question to answer (month, branch, half, replace): the dialog's choose flow, then this page again
function ickChoose() {
  const id = ick.id;
  if (ickDirty() && !confirm("มีการแก้ที่ยังไม่ได้บันทึก — ไปเลือกโดยทิ้งการแก้นี้ไหม? (กด ยกเลิก แล้วบันทึกการแก้ก่อนได้)")) return;
  ibxPreview(id).then(() => {
    const dlg = $("ibxDialog");
    if (dlg) dlg.addEventListener("close", () => { if (ick.id === id && !$("inboxCheckView").hidden) openInboxCheck(id); }, { once: true });
  });
}

// ---------------------------------------------------------------- บันทึกในพนักงาน (owner, 28 Nov 2026; app/inbox_hr.py)
// HR pages and staff loans of the paper recorded STRAIGHT AWAY, one item at a time, each by its own buttons (never by ลงบัญชี): who
// it goes to (the ไปที่ pill), the fields read from the paper (editable), what พนักงาน has now, then บันทึก / ไม่บันทึก.
const ICK_HR_KIND = { warning: "หนังสือเตือน", resign: "ลาออก", loan: "เงินกู้", loan_terms: "เปลี่ยนการผ่อน", role_change: "เปลี่ยนตำแหน่ง",
  hire: "ใบสมัครงาน", licence: "ใบขับขี่" };
const ICK_HR_FIELDS = {          // [field, label, input]
  warning: [["doc_date", "วันที่หนังสือ", "date"], ["offence_date", "วันที่ทำผิด", "date"], ["level", "ครั้งที่", "level"],
    ["offence", "ความผิด", "text"], ["punishment", "บทลงโทษ", "text"], ["penalty_amount", "หักเงิน (บาท)", "money"],
    ["deduct_month", "หักในงวด", "pick"]],
  resign: [["end_date", "วันสุดท้ายที่ทำงาน", "date"], ["reason", "เหตุผล", "text"], ["refund", "คืนสะสม", "refund"],
    ["refund_note", "เหตุผลที่ไม่คืน", "refund_note"]],
  loan: [["loan_kind", "ประเภท", "loan_kind"], ["amount", "ยอดกู้ (บาท)", "money"], ["loan_date", "วันที่กู้", "date"],
    ["repay_amount", "หักต่อเดือน (บาท)", "money"], ["first_month", "เริ่มหักเดือน", "month"], ["reason", "เหตุผล", "text"]],
  loan_terms: [["repay_amount", "หักต่อเดือน (บาท)", "money"], ["first_month", "เริ่มหักเดือน", "month"]],
  role_change: [["change_date", "มีผลวันที่", "date"], ["to_position", "ตำแหน่งใหม่", "position"], ["to_branch", "สาขา", "branch"],
    ["daily_rate", "ค่าแรงต่อวัน (บาท)", "money"], ["reason", "เหตุผล", "text"]],
  licence: [["licence_no", "เลขที่ใบขับขี่", "short"], ["issued_on", "วันออก", "date"], ["expires_on", "วันหมดอายุ", "date"]],
};
// ใบสมัครงาน (owner, 27 Dec 2026; app/inbox_hire.py): a new person gets every field -- the second group is optional, to be filled now or
// later on the พนักงาน page; someone ALREADY on the staff list gets only what is still empty there (never the person's own record)
const ICK_HIRE_MAIN = [["prefix", "คำนำหน้า", "pick"], ["full_name", "ชื่อ - สกุล", "text"], ["nickname", "ชื่อเล่น", "short"], ["branch", "สาขา", "hbranch"],
  ["position", "ตำแหน่ง", "position"], ["start_date", "วันเริ่มงาน", "date"], ["daily_rate", "ค่าแรง / วัน (บาท)", "money"],
  ["probation", "ทดลองงาน", "pick"], ["phone", "เบอร์โทร", "short"]];
const ICK_HIRE_MORE = [["pay_group", "กลุ่มคิดเงิน", "pick"], ["vehicle_id", "รถที่ขับ (คนขับหลัก)", "pick"], ["paid_by", "จ่ายทาง", "pick"],
  ["bank_no", "เลขบัญชี (พิมพ์เอง)", "plain"], ["id_card", "เลขบัตรประชาชน", "secret"]];
function ickHireFields(it) {
  if (it.employee) return [[], ICK_HIRE_MORE.filter(([f]) => (it.empty || []).includes(f))];
  return [ICK_HIRE_MAIN, ICK_HIRE_MORE];
}
const ickHr = { drafts: {}, msgs: {}, busy: null, reading: false, people: null, loading: null, nameOk: {} };

const ickHrItems = (f) => ((f && f.hr && f.hr.items) || []);
const ickHrPendingOn = (f, n) => ickHrItems(f).filter((it) => it.page === n && it.status === "pending").length;

// which items sit under a line of the page (a 1510 loan line) and which on the page itself (a memo; a line no longer shown)
function ickHrSplit(f, pg) {
  const keys = new Set(pg.rows.map((r) => r.key).filter(Boolean));
  const mine = ickHrItems(f).filter((it) => it.page === pg.n);
  return { byLine: mine.filter((it) => it.line_key && keys.has(it.line_key)), onPage: mine.filter((it) => !(it.line_key && keys.has(it.line_key))) };
}

// a field as its input shows it: the owner's draft over what was read (a month as YYYY-MM)
function ickHrValue(it, field) {
  const d = ickHr.drafts[it.id] || {};
  const v = d[field] !== undefined ? d[field] : (it.fields || {})[field];
  if (v == null) return "";
  if (field === "first_month") return String(v).slice(0, 7);
  return String(v);
}

const ickHrEdited = (it) => Object.keys(ickHr.drafts[it.id] || {}).length > 0;

// คืนสะสม is ONE dropdown on the card (owner, 27 Dec 2026: "what about คืนสะสม can i choose too"): ยังไม่ตัดสิน / คืนในงวด <each round> /
// คืนแล้ว / ไม่คืน -- kept as the two fields the server checks (refund + refund_month, app/inbox_hr.clean_fields)
const ickHrRefundValue = (refund, month) => (refund === "pay" ? (month ? `pay:${month}` : "") : (refund || ""));
function ickHrRefundFields(value) {
  const m = /^pay:(\d{4}-\d{2})$/.exec(String(value || ""));
  return m ? { refund: "pay", refund_month: m[1] } : { refund: String(value || ""), refund_month: "" };
}
function ickHrRefundOptions(it) {
  const picks = it.picks || {}, out = [];
  for (const [k, label] of picks.refund || []) {
    if (k === "pay") for (const [m, text] of picks.refund_month || []) out.push([`pay:${m}`, `${label} ${text}`]);
    else out.push([k, label]);
  }
  return out;
}
// a draft value over what was read: the same as read = no draft (so บันทึก says nothing was changed)
function ickHrDraft(it, changes) {
  const d = { ...(ickHr.drafts[it.id] || {}) };
  for (const [field, value] of Object.entries(changes)) {
    const read = (it.fields || {})[field];
    if (String(value ?? "") === (read == null ? "" : String(read))) delete d[field]; else d[field] = value;
  }
  if (Object.keys(d).length) ickHr.drafts[it.id] = d; else delete ickHr.drafts[it.id];
}

// DD/MM/YYYY (Buddhist year) HH:MM, Bangkok time
function ickHrWhen(iso) {
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return "";
  const t = new Date(d.getTime() + 7 * 3600 * 1000);
  const p = (x) => String(x).padStart(2, "0");
  return `${p(t.getUTCDate())}/${p(t.getUTCMonth() + 1)}/${t.getUTCFullYear() + 543} ${p(t.getUTCHours())}:${p(t.getUTCMinutes())}`;
}

function ickHrInput(it, field, label, kind, ro) {
  const opts = (ick.f.hr || {}).options || {};
  const value = ickHrValue(it, field);
  let input;
  if (kind === "level") {
    input = el("select", {}, el("option", { value: "", text: `ตามระบบ${it.level ? ` (ครั้งที่ ${it.level})` : ""}` }),
      ...[1, 2, 3].map((n) => el("option", { value: String(n), text: `ครั้งที่ ${n}` })));
  } else if (kind === "loan_kind") {
    input = el("select", {}, ...Object.entries(opts.loan_kinds || { loan: "เงินกู้ทั่วไป" }).map(([k, t]) => el("option", { value: k, text: t })));
  } else if (kind === "position") {
    const list = opts.positions || [];
    input = el("select", {}, el("option", { value: "", text: "— เลือกตำแหน่ง —" }), ...list.map((p) => el("option", { value: p, text: p })));
    if (value && !list.includes(value)) input.append(el("option", { value, text: value }));
  } else if (kind === "branch") {
    input = el("select", {}, el("option", { value: "", text: "สาขาเดิม" }), ...(opts.branches || []).map((b) => el("option", { value: b, text: b })));
  } else if (kind === "hbranch") {                  // a new person's branch: one must be chosen
    input = el("select", {}, el("option", { value: "", text: "— เลือกสาขา —" }), ...(opts.branches || []).map((b) => el("option", { value: b, text: b })));
  } else if (kind === "secret") {                   // the ID-card number: hidden until แสดง (never shown to someone without the staff menu)
    input = el("input", { type: "password", value, inputmode: "numeric", maxlength: "17", autocomplete: "off", placeholder: "13 หลัก (ไม่บังคับ)" });
    const show = el("button", { class: "linkbtn small", type: "button", text: "แสดง" });
    show.addEventListener("click", () => { const on = input.type === "password"; input.type = on ? "text" : "password"; show.textContent = on ? "ซ่อน" : "แสดง"; });
    input.disabled = ro;
    const go = () => { ickHrDraft(it, { [field]: input.value }); ickHrButtons(it); };
    input.addEventListener("input", go);
    return el("label", { class: "ick-hr-f f-secret" }, el("span", { class: "muted small" }, label, " ", show), input);
  } else if (kind === "plain" || kind === "short") {
    input = el("input", { type: "text", value, maxlength: kind === "plain" ? "25" : "60", autocomplete: "off", inputmode: kind === "plain" ? "numeric" : null,
      placeholder: kind === "plain" ? "ไม่บังคับ" : null });
  } else if (kind === "pick") {                     // a choice the server offers for this item (หักในงวด): none offered = no field
    const list = (it.picks || {})[field] || [];
    if (!list.length) return null;
    input = el("select", {}, ...list.map(([v, t]) => el("option", { value: v, text: t })));
    if (value && !list.some(([v]) => v === value)) input.append(el("option", { value, text: value }));
  } else if (kind === "refund") {                   // คืนสะสม: one dropdown over refund + refund_month
    const list = ickHrRefundOptions(it);
    if (!list.length) return null;
    input = el("select", {}, ...list.map(([v, t]) => el("option", { value: v, text: t })));
    input.value = ickHrRefundValue(ickHrValue(it, "refund"), ickHrValue(it, "refund_month"));
    input.disabled = ro;
    input.addEventListener("change", () => { ickHrDraft(it, ickHrRefundFields(input.value)); ickHrRepaint(it.page); });
    return el("label", { class: "ick-hr-f f-text" }, el("span", { class: "muted small", text: label }), input);
  } else if (kind === "refund_note") {              // only when ไม่คืน is chosen
    if (ickHrValue(it, "refund") !== "withheld") return null;
    input = el("input", { type: "text", value, maxlength: "200", placeholder: "ต้องใส่" });
    kind = "text";
  } else {
    input = el("input", { type: kind === "money" ? "text" : kind, value, inputmode: kind === "money" ? "decimal" : null, maxlength: kind === "text" ? "300" : null });
  }
  if (input.tagName === "SELECT") input.value = value;
  input.disabled = ro;
  const go = () => {
    const d = { ...(ickHr.drafts[it.id] || {}) };
    const read = (it.fields || {})[field];
    const was = read == null ? "" : field === "first_month" ? String(read).slice(0, 7) : String(read);
    if (input.value === was) delete d[field]; else d[field] = input.value;
    if (Object.keys(d).length) ickHr.drafts[it.id] = d; else delete ickHr.drafts[it.id];
    ickHrButtons(it);
  };
  input.addEventListener("input", go);
  input.addEventListener("change", go);
  return el("label", { class: `ick-hr-f f-${kind} k-${field}` }, el("span", { class: "muted small", text: label }), input);
}

// the people to pick from (/api/employees, the HR section's own list): loaded once, the first time a picker is used
async function ickHrPeople() {
  if (ickHr.people) return ickHr.people;
  if (!ickHr.loading) {
    ickHr.loading = api("/api/employees").then((d) => { ickHr.people = d.employees || []; return ickHr.people; })
      .catch((err) => { ickHr.loading = null; throw err; });
  }
  return ickHr.loading;
}

function ickHrPicker(it) {
  const listId = `ickHrPeople-${it.id.replace(/[^A-Za-z0-9_-]/g, "_")}`;
  const list = el("datalist", { id: listId });
  const input = el("input", { type: "search", list: listId, placeholder: "เปลี่ยนคน: ค้นหารหัส / ชื่อ", "aria-label": "เลือกพนักงาน", class: "ick-hr-pick" });
  const fillList = async () => {
    try {
      const people = await ickHrPeople();
      if (!list.children.length) {
        list.append(...people.map((p) => el("option", { value: p.code,
          label: `${p.display_name}${p.nickname ? ` (${p.nickname})` : ""} · ${p.position || "-"} · ${p.branch}${p.status === "resigned" ? " · ลาออกแล้ว" : ""}` })));
      }
    } catch (err) { ickHr.msgs[it.id] = { text: `โหลดรายชื่อไม่สำเร็จ: ${err.message}`, bad: true }; ickHrRepaint(it.page); }
  };
  input.addEventListener("focus", fillList, { once: true });
  input.addEventListener("change", () => {
    const code = input.value.trim().toUpperCase();
    if (!code) return;
    if (ickHr.people && !ickHr.people.some((p) => String(p.code).toUpperCase() === code)) {
      ickHr.msgs[it.id] = { text: `ไม่พบรหัส ${code} — เลือกจากรายชื่อ`, bad: true };
      ickHrRepaint(it.page);
      return;
    }
    ickHrAct(it, "person", { employee_code: code });
  });
  return el("span", { class: "ick-hr-picker" }, input, list);
}

function ickHrNote(msg) {
  return msg ? el("div", { class: msg.bad ? "warn-text small" : "ok-text small", text: msg.text }) : null;
}

function ickHrEl(it) {
  const hr = ick.f.hr || {};
  const busy = ickHr.busy === it.id;
  const box = el("div", { class: `ick-hr ${it.status}`, "data-hr": it.id });
  const head = el("div", { class: "ick-hr-head" }, el("span", { class: "badge ick-hr-kind", text: ICK_HR_KIND[it.kind] || it.kind }),
    el("strong", { text: "บันทึกในพนักงาน" }), it.summary ? el("span", { class: "muted small", text: it.summary }) : null);
  const dest = el("span", { class: `ick-dest hr${it.status === "dismissed" ? " off" : ""}`, text: it.dest || "พนักงาน" });
  if (it.status === "applied") {
    fill(box, head, dest, el("div", { class: "ick-hr-done" }, el("span", { class: "ok-text", text: `บันทึกแล้ว — ${it.result || ""}` }),
      it.applied_at ? el("span", { class: "muted small", text: ` · ${ickHrWhen(it.applied_at)}${it.applied_by ? ` · ${it.applied_by}` : ""}` }) : null));
    return box;
  }
  if (it.status === "dismissed") {
    const back = el("button", { class: "linkbtn small", type: "button", text: "เอากลับมา", disabled: busy || hr.access !== "ok", onclick: () => ickHrAct(it, "reopen") });
    fill(box, head, dest, el("div", { class: "ick-hr-off muted" }, "ไม่บันทึก · ", back), ickHrNote(ickHr.msgs[it.id]));
    return box;
  }
  if (hr.access === "none") {
    fill(box, head, dest, el("p", { class: "muted small", text: it.block || "บันทึกเรื่องพนักงานได้เฉพาะผู้ที่มีเมนูรายชื่อพนักงาน" }));
    return box;
  }
  if (hr.access === "locked") {
    const pin = el("input", { type: "password", inputmode: "numeric", autocomplete: "off", placeholder: "PIN ส่วนพนักงาน", "aria-label": "PIN ส่วนพนักงาน" });
    const go = el("button", { class: "btn small", type: "button", text: "ปลดล็อก", onclick: () => ickHrUnlock(pin.value.trim()) });
    pin.addEventListener("keydown", (e) => { if (e.key === "Enter") ickHrUnlock(pin.value.trim()); });
    fill(box, head, dest, el("div", { class: "ick-hr-lock" }, el("span", { class: "muted small", text: "ส่วนพนักงานล็อกอยู่ — ใส่ PIN เพื่อดูและบันทึก" }), pin, go));
    return box;
  }
  const e = it.employee;
  const who = it.kind === "hire" ? ickHireWho(it, busy) : el("div", { class: "ick-hr-who" }, el("span", { class: "muted small", text: "คน: " }),
    e ? el("strong", { text: `${e.name} (${e.code})` }) : el("strong", { class: "warn-text", text: `ยังไม่ได้เลือก${it.employee_name_read ? ` — ในกระดาษ: ${it.employee_name_read}` : ""}` }),
    e ? el("span", { class: "muted small", text: ` ${e.position || ""} · ${e.branch || ""}${e.status === "resigned" ? " · ลาออกแล้ว" : ""}` }) : null,
    ickHrPicker(it));
  let fields = el("div", { class: "ick-hr-fields" }, ...(ICK_HR_FIELDS[it.kind] || []).map(([f, label, kind]) => ickHrInput(it, f, label, kind, busy)));
  if (it.kind === "hire") {
    const [main, more] = ickHireFields(it);
    const row = (list) => el("div", { class: "ick-hr-fields" }, ...list.map(([f, label, kind]) => ickHrInput(it, f, label, kind, busy)));
    const ok = el("input", { type: "checkbox", checked: !!ickHr.nameOk[it.id], disabled: busy });
    ok.addEventListener("change", () => { ickHr.nameOk[it.id] = ok.checked; });
    fields = el("div", { class: "ick-hire" }, ickHireCompare(it), main.length ? row(main) : null,
      it.name_unsure && !e ? el("label", { class: "ick-hire-ok small warn-text" }, ok, " ชื่ออ่านไม่ชัด — ตรวจกับรูปแล้ว ชื่อในช่องถูกต้อง") : null,
      more.length ? el("div", { class: "ick-hire-more muted small", text: e ? "ยังว่างในระบบ — เติมได้ที่นี่ (ไม่บังคับ)" : "ไม่บังคับ — ใส่ตอนนี้ หรือทีหลังที่หน้าพนักงาน" }) : null,
      more.length ? row(more) : null);
  }
  // what the paper itself writes about a choice (หัก 1/1/70, คืนสะสม 1/2/2570) and what was read unsure: amber = look before บันทึก
  const notes = (it.notes || []).map((n) => el("div", { class: `ick-hr-note small ${n.warn ? "warn-text" : "ok-text"}`, text: n.text }));
  // a loan's first month as the owner reads it (16 Dec 2026: the payout day, never the pay month) -- follows the month box as it is typed
  const pay = it.kind === "loan" || it.kind === "loan_terms" ? el("div", { class: "ick-hr-note small", "data-hr-pay": it.id }) : null;
  const now = el("div", { class: "ick-hr-now small" }, el("span", { class: "muted", text: "ในระบบตอนนี้: " }), it.now || "—");
  const save = el("button", { class: "btn small primary", type: "button", "data-hr-save": it.id, text: busy ? "กำลังบันทึก…" : "บันทึก", onclick: () => ickHrApply(it) });
  const skip = el("button", { class: "btn small", type: "button", text: "ไม่บันทึก", disabled: busy, onclick: () => ickHrAct(it, "dismiss") });
  const why = el("span", { class: "ick-hr-why small", "data-hr-why": it.id });
  fill(box, head, dest, who, it.mismatch ? el("div", { class: "warn-text small", text: it.mismatch }) : null, fields, pay, ...notes, now,
    el("div", { class: "ick-hr-act" }, save, skip, why), ickHrNote(ickHr.msgs[it.id]));
  ickHrButtons(it, box);
  return box;
}

// บันทึก is off, with the reason beside it, while the item would duplicate what is there (or nobody is picked) and nothing was changed
function ickHrButtons(it, root) {
  const scope = root || [...document.querySelectorAll("#inboxCheckView [data-hr]")].find((x) => x.dataset.hr === it.id);
  if (!scope) return;
  const save = scope.querySelector("[data-hr-save]"), why = scope.querySelector("[data-hr-why]");
  const blocked = ickHrBlocked(it);
  if (save) { save.disabled = blocked || ickHr.busy === it.id; save.title = blocked ? it.block : ""; }
  if (why) why.textContent = blocked ? it.block : ickHrEdited(it) ? "แก้แล้ว — กดบันทึกเพื่อใช้ค่าที่แก้" : "";
  const pay = scope.querySelector("[data-hr-pay]"), month = ickHrValue(it, "first_month");
  if (pay) pay.textContent = /^\d{4}-\d{2}$/.test(month) ? `หักครั้งแรก: เงินเดือนออก ${lnPayDay(month)}` : "";      // lnPayDay: loans.js
}

// บันทึก is off while the item cannot be recorded as it stands: nobody picked, a question only the owner can answer (hard: the same
// person or a new one), or nothing typed yet that could change the answer. A new person (ใบสมัครงาน) needs nobody picked.
function ickHrBlocked(it) {
  if (!it.block) return false;
  return !!it.hard || !ickHrEdited(it) || (!it.employee && it.kind !== "hire");
}

function ickHrBody(it) {
  const body = { fields: { ...(ickHr.drafts[it.id] || {}) }, employee_code: it.employee_code || null };
  if (it.kind === "hire" && ickHr.nameOk[it.id]) body.name_ok = true;
  return body;
}

function ickHrApply(it) {
  ickHrAct(it, "apply", ickHrBody(it));
}

// ใบสมัครงาน: who it is -- someone found on the staff list (with a way to say "not him"), the close names to choose from, or a new person
function ickHireWho(it, busy) {
  const e = it.employee, d = ickHr.drafts[it.id] || {};
  const pick = (code) => () => ickHrAct(it, "person", { employee_code: code });
  const parts = [el("span", { class: "muted small", text: "คน: " })];
  if (e) {
    parts.push(el("strong", { class: "ok-text", text: `มีในระบบแล้ว: ${e.name} (${e.code})` }),
      el("span", { class: "muted small", text: ` ${e.position || ""} · ${e.branch || ""}${e.status === "resigned" ? " · ลาออกแล้ว" : ""}` }),
      el("button", { class: "linkbtn small", type: "button", text: "ไม่ใช่คนนี้ — เป็นคนใหม่", disabled: busy, onclick: pick("") }));
  } else {
    const near = it.near || [], asking = near.length > 0 && it.match !== "new";
    const code = ("branch" in d || "position" in d) ? "รหัสออกตอนบันทึก ตามสาขาและตำแหน่งที่เลือก" : it.new_code ? `รหัส ${it.new_code}` : "เลือกสาขาก่อน";
    parts.push(el("strong", { class: asking ? "warn-text" : "", text: asking ? "ไม่แน่ใจว่ามีในระบบแล้วหรือยัง — เลือก:" : `ไม่พบในระบบ — จะเพิ่มเป็นคนใหม่ · ${code}` }));
    for (const n of near) parts.push(el("button", { class: "btn small", type: "button", text: `คนเดิม: ${n.name}`, disabled: busy, onclick: pick(n.code) }));
    if (asking) parts.push(el("button", { class: "btn small", type: "button", text: "คนใหม่", disabled: busy, onclick: pick("") }));
  }
  parts.push(ickHrPicker(it));
  return el("div", { class: "ick-hr-who" }, ...parts);
}

// the paper beside IceBox, line by line (someone already on the staff list)
function ickHireCompare(it) {
  if (!it.compare || !it.compare.length) return null;
  return el("table", { class: "ick-hire-cmp small" },
    el("thead", {}, el("tr", {}, el("th", {}), el("th", { text: "ในกระดาษ" }), el("th", { text: "ใน IceBox" }), el("th", {}))),
    el("tbody", {}, ...it.compare.map((c) => el("tr", { class: c.same ? "" : "diff" }, el("td", { class: "muted", text: c.label }),
      el("td", { text: c.paper }), el("td", { text: c.system }), el("td", { class: c.same ? "ok-text" : "warn-text", text: c.same ? "ตรงกัน" : "ไม่ตรง" })))));
}

async function ickHrAct(it, what, body) {
  if (ickHr.busy || !ick.f) return;
  const f = ick.f;
  ickHr.busy = it.id;
  delete ickHr.msgs[it.id];
  ickHrRepaint(it.page);
  let res = null;
  await ibxRun(f.id, async () => {
    try { res = await api(`/api/accounts/inbox/${f.id}/hr/${encodeURIComponent(it.id)}/${what}`, jsonOpts("POST", body || {})); }
    catch (err) { ickHr.msgs[it.id] = { text: err.status === 423 ? "ส่วนพนักงานล็อกอยู่ — ใส่ PIN ก่อน" : err.message, bad: true }; }
  });
  ickHr.busy = null;
  if (res && ick.f === f) {
    if (what === "apply") delete ickHr.drafts[it.id];   // picking the person keeps the fields the owner corrected
    ickHrTake(res);
  }
  ickHrRepaint(it.page);
  ickRefresh();
}

// a reply to an HR action: only the HR part of the file changes (line fixes waiting on the screen stay as they are)
function ickHrTake(res) {
  ick.f = { ...ick.f, hr: res.hr, ai_usage: res.ai_usage, preview: { ...(ick.f.preview || {}), hr_items: (res.preview || {}).hr_items } };
}

function ickHrRepaint(n) {
  if (!ick.f) return;
  if (ick.page === "all") { ickRender(); return; }
  ickRepaint(n);
  const strip = document.querySelector("#inboxCheckView .ick-strip");
  if (strip) { ick.stripX = strip.scrollLeft; strip.replaceWith(ickStrip(ickPages(ick.f))); ickStripRestore(); }
}

async function ickHrUnlock(pin) {
  if (!pin) return;
  saveHrPin(pin);
  try { ickHrTake(await api(`/api/accounts/inbox/${ick.id}`)); }
  catch (err) { ickSay(err.message, true); return; }
  ick.msg = ick.f.hr && ick.f.hr.access === "locked" ? { text: "PIN ไม่ถูกต้อง", bad: true } : null;
  ickRender();
}

async function ickHrRead() {
  const f = ick.f;
  if (!f || ickHr.reading) return;
  ickHr.reading = true;
  ickRefresh();
  await ibxRun(f.id, async () => {
    try {
      const res = await api(`/api/accounts/inbox/${f.id}/hr/read`, { method: "POST" });
      if (ick.f === f) { ickHrTake(res); ick.msg = { text: `อ่านเรื่องพนักงานแล้ว: ${ickHrItems(ick.f).length} รายการ`, bad: false }; }
    } catch (err) { ick.msg = { text: err.message, bad: true }; }
  });
  ickHr.reading = false;
  ickRender();
}

// ทุกหน้า: every item of the file in one list, each with the page it is on
function ickHrAll(f) {
  const items = ickHrItems(f);
  if (!items.length) return null;
  const st = { pending: "รอบันทึก", applied: "บันทึกแล้ว", dismissed: "ไม่บันทึก" };
  return el("section", { class: "ick-hr-all", id: "ickHrAll" }, el("h3", { text: `เรื่องพนักงานในไฟล์นี้ (${items.length})` }),
    el("ul", {}, ...items.map((it) => el("li", { class: `s-${it.status}` },
      el("button", { class: "linkbtn small", type: "button", text: `หน้า ${it.page}`, onclick: () => { ick.page = it.page; ickRender(); window.scrollTo(0, 0); } }),
      el("span", { class: "badge ick-hr-kind", text: ICK_HR_KIND[it.kind] || it.kind }),
      el("span", { class: "ick-hr-all-dest", text: (it.dest || "").replace(/^พนักงาน · /, "") }),
      el("span", { class: `ick-hr-st ${it.status}${it.status === "pending" && it.block ? " stuck" : ""}`,
        text: it.status === "pending" && it.block && (f.hr || {}).access === "ok" ? it.block : st[it.status] || it.status })))));
}
