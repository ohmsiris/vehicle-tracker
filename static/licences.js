"use strict";

// ใบอนุญาต · เอกสาร (#licences), owner, 12 Nov 2026: the company's licences and certificates and the drivers' licences, each with its
// scans. Redesigned 15 Dec 2026 (owner: "make it intuitive, make it simple"): the page is ONE chart. The company documents are a row
// per kind and a column per address (ทั้งบริษัท | 72/9 | 72 | 150); the drivers' licences sit under them in bands of how soon they run
// out (หมดแล้ว / ภายใน 2 เดือน / ภายใน 6 เดือน / ใช้ได้นาน), split by site, so who is close and who is fine reads at a glance.
// A cell or a driver opens one panel on the right with the file and every action (upload a new copy, ยื่นแล้ว รอใบใหม่, edit, old copies).
// A new copy is kept (the old one as history), its dates are read and shown in the panel to confirm, and the address on the paper is
// checked against the row. An empty cell that must have a paper is dashed (ยังไม่มี) until one is uploaded or it is marked ไม่ต้องมี.
// The dates also reach the owner's Google Calendar through a private calendar link (server: app/licences.py).

const lc_ = { data: null, edit: null, panel: null, more: false, prev: {} };
const LC_PAD = (n) => String(n).padStart(2, "0");
const lcDate = (iso) => { if (!iso) return ""; const [y, m, d] = iso.slice(0, 10).split("-"); return `${d}/${m}/${y}`; };
const LC_MONTHS = ["ม.ค.", "ก.พ.", "มี.ค.", "เม.ย.", "พ.ค.", "มิ.ย.", "ก.ค.", "ส.ค.", "ก.ย.", "ต.ค.", "พ.ย.", "ธ.ค."];

function lcLeft(r) {
  if (r.state === "never") return ["ไม่มีวันหมดอายุ", "gr"];
  if (r.state === "nodate") return ["ยังไม่ใส่วันที่", "gr"];
  if (r.state === "submitted") return ["ยื่นแล้ว รอใบใหม่", "info"];
  const d = r.days;
  const txt = d < 0 ? `หมดแล้ว ${-d} วัน` : d === 0 ? "หมดวันนี้" : d <= 60 ? `อีก ${d} วัน` : d < 365 ? `อีก ${Math.round(d / 30)} เดือน` : `อีก ${Math.round(d / 365)} ปี`;
  return [txt, r.state === "expired" ? "bad" : r.state === "soon" ? "warn" : "ok"];
}

async function openLicences() {
  showView("licences");
  showErr("lcError", "");
  if (!lc_.data) fill($("lcBody"), el("p", { class: "muted", text: "กำลังโหลด…" }));
  try { lc_.data = await api("/api/licences"); }
  catch (err) { fill($("lcBody"), null); showErr("lcError", `โหลดไม่สำเร็จ: ${err.message}`); return; }
  lcRender();
}

const lcPlace = (key) => (lc_.data.places || []).find((p) => p.key === key);
const lcPlaceText = (key) => { const p = lcPlace(key); return p ? `${p.key} ${p.short}` : "ทั้งบริษัท"; };
const lcClose = () => { lc_.panel = null; lc_.edit = null; lcRender(); };
document.addEventListener("keydown", (e) => { if (e.key === "Escape" && (lc_.panel || lc_.edit) && lc_.data && !$("licencesView").hidden) lcClose(); });

// every row the page knows, by id: the chart's documents, the ones with no address yet, the drivers
function lcRows() {
  const d = lc_.data, out = new Map();
  d.grid.forEach((g) => g.cells.forEach((c) => c.docs.forEach((r) => out.set(r.id, r))));
  d.unplaced.forEach((r) => out.set(r.id, r));
  d.drivers.bands.forEach((b) => Object.values(b.cols).forEach((rs) => rs.forEach((r) => out.set(r.id, r))));
  return out;
}

function lcRender() {
  const d = lc_.data, t = d.tiles;
  const pills = [t.expired ? el("span", { class: "lc-sum bad", text: `หมดแล้ว ${t.expired}` }) : null,
    t.soon ? el("span", { class: "lc-sum warn", text: `ใกล้หมด ${t.soon}` }) : null,
    t.missing ? el("span", { class: "lc-sum miss", text: `ยังไม่มี ${t.missing}` }) : null].filter(Boolean);
  const bar = el("div", { class: "lc-bar" }, ...(pills.length ? pills : [el("span", { class: "lc-sum ok", text: "ครบ ไม่มีอะไรหมดหรือใกล้หมด" })]),
    el("span", { class: "small muted lc-hint", text: "กดช่องหรือชื่อ เพื่อดูไฟล์ อัปโหลด หรือแก้ไข" }), el("span", { class: "grow" }),
    el("button", { class: "btn", type: "button", text: "ปฏิทิน Google", onclick: lcCalendar }),
    el("button", { class: "btn primary", type: "button", text: "+ เพิ่มเอกสาร", onclick: () => lcOpenEdit(null) }));
  const panel = lcPanel();
  document.body.classList.toggle("lc-panel-open", !!panel);  // the chart makes room for the panel on a wide screen
  fill($("lcBody"), bar, el("div", { id: "lcCal" }), lcChart(), lcUnplaced(), panel);
}

// ------------------------------------------------------------------------------------------------ the chart
function lcChart() {
  const d = lc_.data, places = d.places || [];
  const sites = [];
  places.forEach((p) => { const last = sites[sites.length - 1]; if (last && last.site === p.site) last.n += 1; else sites.push({ site: p.site, n: 1, first: p.key }); });
  const firsts = new Set(sites.map((s) => s.first));
  const weight = {};                                            // an address with few documents gets a narrower column
  places.forEach((p) => { weight[p.key] = 4 + d.grid.filter((g) => g.cells.some((c) => c.col === p.key && (c.state === "docs" || c.state === "missing"))).length; });
  const wsum = Object.values(weight).reduce((a, b) => a + b, 0) || 1;
  const cols = el("colgroup", {}, el("col", { style: "width:17%" }), el("col", { style: "width:15%" }),
    ...places.map((p) => el("col", { style: `width:${(68 * weight[p.key]) / wsum}%` })));
  const head = el("thead", {},
    el("tr", { class: "lc-h1" }, el("th", {}), el("th", { text: "ทั้งบริษัท" }), ...sites.map((s) => el("th", { class: "lc-sep", colspan: String(s.n), text: s.site }))),
    el("tr", {}, el("th", {}), el("th", {}), ...places.map((p) => el("th", { class: firsts.has(p.key) ? "lc-sep" : "", title: p.addr, text: `${p.key} ${p.short}` }))));
  const rows = d.grid.map((g) => el("tr", {}, el("td", { class: "lc-rn", title: g.full, text: g.label }),
    ...g.cells.map((c) => el("td", { class: firsts.has(c.col) ? "lc-sep" : "" }, ...lcCell(g, c)))));
  const dv = d.drivers;
  rows.push(el("tr", { class: "lc-sec" }, el("td", { colspan: String(2 + places.length) },
    el("div", { class: "lc-sec-in" }, el("b", { text: "ใบขับขี่" }), el("span", { class: "small muted", text: `${dv.count} คน · เรียงตามวันหมดอายุ` }),
      el("span", { class: "grow" }), el("button", { class: "linkish small", type: "button", text: "+ เพิ่มใบขับขี่", onclick: () => lcOpenEdit(null, { kind: "driving" }) })))));
  dv.bands.forEach((b) => {
    const chips = (list) => {
      const max = b.key === "ok" && !lc_.more ? 14 : Infinity;
      const out = list.slice(0, max).map(lcChip);
      if (list.length > max) out.push(el("button", { class: "linkish small", type: "button", text: `+ อีก ${list.length - max} คน`, onclick: () => { lc_.more = true; lcRender(); } }));
      return el("div", { class: "lc-chips" }, ...out);
    };
    const company = b.cols.company || [];
    rows.push(el("tr", { class: "lc-band" },
      el("td", { class: "lc-rn" }, el("span", { class: `lc-dot ${b.tone}` }), el("span", { text: b.label }), el("span", { class: "muted lc-n", text: String(b.count) })),
      el("td", { title: company.length ? "ยังไม่ได้ใส่สาขาของคนขับ" : "" }, company.length ? chips(company) : null),
      ...sites.map((s) => el("td", { class: "lc-sep", colspan: String(s.n) }, (b.cols[s.site] || []).length ? chips(b.cols[s.site]) : null))));
  });
  return el("div", { class: "lc-chartwrap" }, el("table", { class: "lc-chart" }, cols, head, el("tbody", {}, ...rows)));
}

function lcCell(g, c) {
  const sel = (r) => lc_.panel && lc_.panel.id === r.id;
  if (c.state === "na") return [el("span", { class: "lc-na", text: "—" })];
  if (c.state === "docs") {
    return c.docs.map((r) => {
      if (r.not_needed) return el("button", { class: `lc-c nn ${sel(r) ? "sel" : ""}`, type: "button", text: "ไม่ต้องมี", onclick: () => lcOpen({ id: r.id }) });
      const [left, tone] = lcLeft(r);
      return el("button", { class: `lc-c ${tone} ${sel(r) ? "sel" : ""}`, type: "button", title: r.title, onclick: () => lcOpen({ id: r.id }) },
        el("b", { text: r.state === "never" ? "ไม่หมดอายุ" : left }),
        r.expires_on && r.state !== "never" ? el("span", { text: lcDate(r.expires_on) }) : null,
        r.file ? null : el("span", { class: "lc-nofile", text: "ไม่มีไฟล์" }));
    });
  }
  const on = lc_.panel && lc_.panel.row === g.key && lc_.panel.col === c.col;
  if (c.state === "missing") {
    return [el("button", { class: `lc-c miss ${on ? "sel" : ""}`, type: "button", onclick: () => lcOpen({ row: g.key, col: c.col }) },
      el("b", { text: "+ อัปโหลด" }), el("span", { text: "ยังไม่มี" }))];
  }
  return [el("button", { class: `lc-c add ${on ? "sel" : ""}`, type: "button", text: "+", title: "ปกติไม่ต้องมี แต่เพิ่มได้", onclick: () => lcOpen({ row: g.key, col: c.col }) })];
}

function lcChip(r) {
  const [, tone] = lcLeft(r);
  const exp = r.expires_on ? new Date(`${r.expires_on.slice(0, 10)}T00:00:00`) : null;
  const band = r.days == null ? "" : r.days < 0 ? `${-r.days} วัน` : r.days <= 60 ? lcDate(r.expires_on) : r.days <= 182 ? LC_MONTHS[exp.getMonth()] : "";
  const truck = r.truck && (r.days == null || r.days <= 182 || r.same_nick) ? `รถ ${r.truck}` : "";
  const extra = [truck, r.state === "submitted" ? "ยื่นแล้ว" : band].filter(Boolean).join(" · ");
  const cls = r.state === "submitted" ? "info" : r.days == null ? "gr" : r.days < 0 ? "bad" : r.days <= 60 ? "warn" : r.days <= 182 ? "mid" : "ok";
  return el("button", { class: `lc-chip ${cls || tone} ${lc_.panel && lc_.panel.id === r.id ? "sel" : ""}`, type: "button", title: r.person || "", onclick: () => lcOpen({ id: r.id }) },
    el("span", { text: r.nickname || r.person || "?" }), extra ? el("i", { text: extra }) : null);
}

function lcUnplaced() {
  const d = lc_.data;
  if (!d.unplaced.length) return null;
  return el("div", { class: "lc-unplaced" }, el("b", { text: `ยังไม่ระบุที่อยู่ ${d.unplaced.length}` }),
    el("span", { class: "small muted", text: "กดที่อยู่ แล้วจะย้ายเข้าตาราง" }),
    ...d.unplaced.map((r) => el("span", { class: "lc-un-item" }, el("span", { text: r.title }),
      ...(d.cols[r.kind] || []).filter((k) => k !== "company").map((k) => el("button", { class: "btn small", type: "button", text: k, title: lcPlaceText(k),
        onclick: () => lcSave(r.id, { place: k }) })))));
}

// ------------------------------------------------------------------------------------------------ the panel on the right
function lcOpen(p) { lc_.edit = null; lc_.panel = p; lcRender(); }

function lcPanel() {
  const e = lc_.edit, p = lc_.panel;
  if (!e && !p) return null;
  let body;
  if (e) body = lcForm();
  else if (p.id != null) {
    const r = lcRows().get(p.id);
    if (!r) { lc_.panel = null; return null; }
    body = r.not_needed ? lcNotNeeded(r) : lcDoc(r);
  } else body = lcEmpty(p);
  return el("aside", { class: "lc-panel" }, el("button", { class: "lc-x", type: "button", text: "×", title: "ปิด (Esc)", onclick: lcClose }), ...body);
}

function lcKindLabel(kind) { return ((lc_.data.kinds || []).find((k) => k.key === kind) || {}).label || ""; }

function lcDoc(r) {
  const [left, tone] = lcLeft(r);
  const driver = r.kind === "driving";
  const where = driver ? [r.person, r.truck ? `รถ ${r.truck}` : "", r.site].filter(Boolean).join(" · ") : (r.place_label || "ทั้งบริษัท");
  const input = el("input", { type: "file", accept: "image/*,application/pdf", hidden: true, onchange: (ev) => ev.target.files[0] && lcUpload(r, ev.target.files[0]) });
  const kv = [["เลขที่", r.doc_no], ["วันที่ออก", lcDate(r.issued_on)], ["หมายเหตุ", r.note]].filter(([, v]) => v);
  return [
    el("h3", { class: "lc-p-title", text: driver ? `ใบขับขี่ · ${r.nickname || r.person || ""}` : r.title }),
    el("div", { class: "muted", text: where }),
    el("div", { class: `lc-p-big ${tone}`, text: r.state === "never" ? "ไม่มีวันหมดอายุ" : left }),
    // a paper judged by its age (หนังสือรับรอง: green under 3 months, yellow to 6, then red; owner 25 Dec 2026) shows both days
    r.expires_on ? el("div", { class: "muted", text: r.yellow_on ? `ครบ 3 เดือน ${lcDate(r.yellow_on)} · ครบ 6 เดือน ${lcDate(r.expires_on)}`
      : `${lcKind(r).pay ? "ครบกำหนด" : "หมดอายุ"} ${lcDate(r.expires_on)}` }) : null,
    kv.length ? el("div", { class: "lc-kv" }, ...kv.flatMap(([k, v]) => [el("span", { text: k }), el("b", { text: v })])) : null,
    lcPreview(r),
    el("div", { class: "lc-p-acts" }, input,
      el("button", { class: "btn primary", type: "button", text: r.file ? "อัปโหลดใบใหม่" : "อัปโหลด", onclick: () => input.click() }),
      r.expires_on ? el("button", { class: "btn", type: "button", text: r.submitted_on ? "ยังไม่ได้ยื่น" : "ยื่นแล้ว รอใบใหม่",
        onclick: () => lcSave(r.id, { submitted_on: r.submitted_on ? null : new Date().toISOString().slice(0, 10) }) }) : null,
      r.file ? el("button", { class: "btn", type: "button", text: "ดาวน์โหลด", onclick: () => lcView(r.file.id, true) }) : null,
      el("button", { class: "btn", type: "button", text: "แก้ไข", onclick: () => lcOpenEdit(r) })),
    r.old_files.length ? el("div", { class: "small muted lc-p-old" }, el("span", { text: "ฉบับเก่า: " }),
      ...r.old_files.map((f, i) => el("button", { class: "linkish small", type: "button", text: `${i ? " · " : ""}${lcDate(f.uploaded_at)}`, title: f.name, onclick: () => lcView(f.id) }))) : null,
    driver && r.employee_id ? el("p", { class: "small" }, el("a", { href: `#employee=${r.employee_id}`, text: "ประวัติพนักงาน →" })) : null];
}

function lcKind(r) { return { pay: ["land_tax", "sign_tax"].includes(r.kind) }; }

// the current copy, shown in the panel: a picture as itself, a PDF as a button that opens it
function lcPreview(r) {
  if (!r.file) return el("div", { class: "lc-prev empty", text: "ยังไม่มีไฟล์" });
  const box = el("button", { class: "lc-prev", type: "button", title: "เปิดไฟล์", onclick: () => lcView(r.file.id) }, el("span", { class: "muted", text: "กำลังโหลดไฟล์…" }));
  const show = (v) => fill(box, v.img ? el("img", { src: v.img, alt: r.file.name || "" }) : el("span", { class: "muted", text: `${r.file.name || "ไฟล์"} · กดเพื่อเปิด` }));
  const have = lc_.prev[r.file.id];
  if (have) { if (have.img !== undefined) show(have); return box; }
  lc_.prev[r.file.id] = {};
  fetch(`/api/licences/files/${r.file.id}`, { headers: { "X-App-Token": state.token } })
    .then((res) => (res.ok ? res.blob() : null))
    .then((b) => { const v = { img: b && b.type.startsWith("image/") ? URL.createObjectURL(b) : null }; lc_.prev[r.file.id] = v; show(v); })
    .catch(() => { lc_.prev[r.file.id] = { img: null }; show({ img: null }); });
  return box;
}

function lcEmpty(p) {
  const d = lc_.data, g = d.grid.find((x) => x.key === p.row);
  if (!g) { lc_.panel = null; return []; }
  const c = g.cells.find((x) => x.col === p.col) || {};
  const kind = g.kind, place = p.col === "company" ? "" : p.col;
  const input = el("input", { type: "file", accept: "image/*,application/pdf", hidden: true, onchange: (ev) => ev.target.files[0] && lcAddUpload(kind, place, ev.target.files[0]) });
  return [
    el("h3", { class: "lc-p-title", text: g.full }), el("div", { class: "muted", text: lcPlaceText(p.col) }),
    el("div", { class: "lc-p-big gr", text: "ยังไม่มี" }),
    el("p", { class: "small muted", text: c.state === "missing" ? "ที่อยู่นี้ควรมีเอกสารนี้" : "ปกติที่อยู่นี้ไม่ต้องมี แต่เพิ่มได้" }),
    el("div", { class: "lc-p-acts" }, input,
      el("button", { class: "btn primary", type: "button", text: "อัปโหลดไฟล์", onclick: () => input.click() }),
      el("button", { class: "btn", type: "button", text: "ใส่วันที่เอง", onclick: () => lcOpenEdit(null, { kind, place }) }),
      c.state === "missing" ? el("button", { class: "btn", type: "button", text: "ไม่ต้องมี", title: "เลิกนับเป็นยังไม่มี",
        onclick: async () => { try { const doc = await api("/api/licences", jsonOpts("POST", { kind, place, not_needed: true })); lc_.panel = { id: doc.id }; await openLicences(); } catch (err) { alert(err.message); } } }) : null)];
}

function lcNotNeeded(r) {
  return [el("h3", { class: "lc-p-title", text: r.title }), el("div", { class: "muted", text: r.place_label || "ทั้งบริษัท" }),
    el("div", { class: "lc-p-big gr", text: "ไม่ต้องมี" }),
    el("p", { class: "small muted", text: "ทำเครื่องหมายไว้ว่าที่อยู่นี้ไม่ต้องมีเอกสารนี้ จึงไม่นับเป็นยังไม่มี" }),
    el("div", { class: "lc-p-acts" }, el("button", { class: "btn", type: "button", text: "ต้องมี", onclick: async () => {
      try { await api(`/api/licences/${r.id}`, { method: "DELETE" }); lc_.panel = null; await openLicences(); } catch (err) { alert(err.message); } } }))];
}

// ------------------------------------------------------------------------------------------------ saving, uploading, the form
async function lcView(fileId, download = false) {
  const w = download ? null : window.open("", "_blank");
  if (w) w.document.write("<p style='font-family:sans-serif;padding:16px'>กำลังเปิด…</p>");
  try {
    const res = await fetch(`/api/licences/files/${fileId}${download ? "?download=1" : ""}`, { headers: { "X-App-Token": state.token } });
    if (!res.ok) throw new Error((await res.json().catch(() => ({}))).detail || `HTTP ${res.status}`);
    const url = URL.createObjectURL(await res.blob());
    if (w) { w.location.href = url; return; }
    const m = /filename\*=UTF-8''([^;]+)/.exec(res.headers.get("Content-Disposition") || "");
    const a = el("a", { href: url, download: m ? decodeURIComponent(m[1]) : "file" });
    document.body.append(a); a.click(); a.remove();
    setTimeout(() => URL.revokeObjectURL(url), 10000);
  } catch (err) { if (w) w.close(); alert(err.message); }
}

async function lcSave(id, body) {
  try { await api(`/api/licences/${id}`, jsonOpts("PATCH", body)); await openLicences(); }
  catch (err) { alert(err.message); }
}

async function lcAddUpload(kind, place, file) {                // an empty cell: the row is made with its kind and address, then the file
  let doc;
  try { doc = await api("/api/licences", jsonOpts("POST", { kind, place })); }
  catch (err) { alert(err.message); return; }
  return lcUpload({ ...doc, place_label: lcPlaceText(doc.place), old_files: [] }, file);
}

async function lcUpload(r, file) {
  lc_.panel = { id: r.id };
  lc_.edit = { row: r, reading: true, file: file.name };
  lcRender();
  const fd = new FormData();
  fd.append("file", file);
  let res;
  try { res = await api(`/api/licences/${r.id}/files`, { method: "POST", body: fd }); }
  catch (err) { lc_.edit = null; lcRender(); alert(`อัปโหลดไม่สำเร็จ: ${err.message}`); return; }
  const s = res.suggest || {};
  try { lc_.data = await api("/api/licences"); } catch (_) { /* the form still works */ }
  const row = lcRows().get(r.id) || r;
  lc_.edit = { row, uploaded: true, readError: res.read && res.read.error, check: res.place_check, values: {
    issued_on: s.issued_on || "", expires_on: s.expires_on || row.expires_on || "", doc_no: s.doc_no || row.doc_no || "" } };
  lcRender();
}

function lcOpenEdit(r, preset) {
  lc_.edit = { row: r, values: r ? { kind: r.kind, title: r.title, place: r.place || "", employee_id: r.employee_id || "", doc_no: r.doc_no || "",
    issued_on: r.issued_on || "", expires_on: r.expires_on || "", warn_days: r.warn_days == null ? "" : r.warn_days, note: r.note || "" }
    : { kind: "other", title: "", place: "", employee_id: "", doc_no: "", issued_on: "", expires_on: "", warn_days: "", note: "", ...(preset || {}) } };
  if (r) lc_.panel = { id: r.id };
  lcRender();
}

const lcDrawEdit = () => lcRender();

// the address of a document: buttons, only the ones its kind can sit at (ทั้งบริษัท for a whole-company paper)
function lcPlacePick(v, kind) {
  const cols = (lc_.data.cols || {})[kind] || [];
  if (cols.length === 1 && cols[0] === "company") return el("div", { class: "lc-fixed", text: "ทั้งบริษัท" });
  if (v.place && !cols.includes(v.place)) v.place = "";
  if (!v.place && !cols.includes("company")) v.place = cols[0] || "";
  return el("div", { class: "lc-opts" }, ...cols.map((k) => {
    const p = lcPlace(k), on = (v.place || "company") === k;
    return el("button", { class: `lc-opt ${on ? "on" : ""}`, type: "button", onclick: () => { v.place = k === "company" ? "" : k; lcRender(); } },
      el("b", { text: p ? `${p.key} ${p.short}` : "ทั้งบริษัท" }), el("span", { text: p ? p.addr : " " }));
  }));
}

function lcName(r) {
  if (r.kind === "driving") return `ใบขับขี่ · ${r.nickname || r.person || ""}`;
  return r.title;
}

function lcForm() {
  const e = lc_.edit;
  if (e.reading) return [el("h3", { class: "lc-p-title", text: lcName(e.row) }), el("p", { text: `กำลังเก็บไฟล์และอ่านวันที่จาก ${e.file}…` }), el("p", { class: "small muted", text: "ประมาณ 10–30 วินาที" })];
  const d = lc_.data, v = e.values, r = e.row;
  const input = (key, attrs = {}) => el("input", { type: "text", value: v[key] == null ? "" : v[key], oninput: (ev) => { v[key] = ev.target.value; }, onchange: (ev) => { v[key] = ev.target.value; }, ...attrs });
  const field = (label, ctl) => el("label", { class: "lc-field" }, el("span", { class: "small muted", text: label }), ctl);
  const isDriver = (r ? r.kind : v.kind) === "driving";
  const fields = [];
  if (!r) {
    fields.push(field("ประเภท", el("select", { onchange: (ev) => { v.kind = ev.target.value; lcRender(); } },
      ...d.kinds.map((k) => el("option", { value: k.key, text: k.label, selected: k.key === v.kind })))));
  }
  if (isDriver) {
    if (!r) fields.push(field("คนขับ", el("select", { onchange: (ev) => { v.employee_id = ev.target.value; } }, el("option", { value: "", text: "— เลือก —" }),
      ...d.drivers_list.map((p) => el("option", { value: p.id, text: `${p.name}${p.truck ? ` · รถ ${p.truck}` : ""}`, selected: p.id === v.employee_id })))));
  } else if (!e.uploaded) {                                   // a new paper's form: its name and address come from its row
    fields.push(field("ชื่อเอกสาร", input("title", { placeholder: lcKindLabel(v.kind) })));
  }
  fields.push(field("เลขที่", input("doc_no")), field("วันที่ออก", input("issued_on", { type: "date" })),
    field("วันหมดอายุ / ครบกำหนด", input("expires_on", { type: "date" })));
  if (!e.uploaded) fields.push(field("เตือนก่อน (วัน)", input("warn_days", { type: "number", min: "0", placeholder: "ตามประเภท" })));
  fields.push(field("หมายเหตุ", input("note")));
  const title = r ? (e.uploaded ? `ไฟล์ใหม่ · ${lcName(r)}` : `แก้ไข · ${lcName(r)}`) : "เพิ่มเอกสาร";
  const ck = e.uploaded && e.check;
  return [
    el("h3", { class: "lc-p-title", text: title }),
    r && !isDriver ? el("div", { class: "muted", text: r.place_label || "ทั้งบริษัท" }) : null,
    e.readError ? el("p", { class: "warn-text small", text: e.readError }) : e.uploaded ? el("p", { class: "muted small", text: "วันที่อ่านจากไฟล์ แก้ได้ถ้าไม่ตรง แล้วกดบันทึก" }) : null,
    ck ? el("p", { class: `lc-check ${ck.ok ? "ok" : "bad"}`, text: ck.ok ? `ที่อยู่ในไฟล์ตรงกับ ${ck.row_label}`
      : `ที่อยู่ในไฟล์เป็นของ ${ck.file_label}${ck.row_label ? ` ไม่ใช่ ${ck.row_label}` : ""} ตรวจก่อนบันทึก` }) : null,
    !isDriver && !e.uploaded ? el("div", { class: "lc-field" }, el("span", { class: "small muted", text: "ที่อยู่" }), lcPlacePick(v, r ? r.kind : v.kind)) : null,
    el("div", { class: "lc-fields" }, ...fields),
    el("div", { class: "lc-p-acts" },
      el("button", { class: "btn primary", type: "button", text: "บันทึก", onclick: lcSubmit }),
      el("button", { class: "btn", type: "button", text: "ยกเลิก", onclick: () => { lc_.edit = null; if (!r) lc_.panel = null; lcRender(); } }),
      el("span", { class: "grow" }),
      r && !e.uploaded ? el("button", { class: "btn danger", type: "button", text: "เอาออกจากรายการ", onclick: lcRemove }) : null)];
}

async function lcSubmit() {
  const e = lc_.edit, v = { ...e.values };
  if (!e.row && v.kind === "driving" && !v.employee_id) { alert("เลือกคนขับก่อน"); return; }
  if (e.row) { delete v.kind; delete v.employee_id; }
  if (e.uploaded) v.submitted_on = null;                       // the new paper is here: the reminders start again from its date
  try {
    if (e.row) await api(`/api/licences/${e.row.id}`, jsonOpts("PATCH", v));
    else { const doc = await api("/api/licences", jsonOpts("POST", v)); lc_.panel = { id: doc.id }; }
    lc_.edit = null;
    await openLicences();
  } catch (err) { alert(err.message); }
}

async function lcRemove() {
  const r = lc_.edit.row;
  if (!window.confirm(`เอา “${lcName(r)}” ออกจากรายการ? (ไฟล์ที่อัปโหลดไว้ยังเก็บอยู่)`)) return;
  try { await api(`/api/licences/${r.id}`, { method: "DELETE" }); lc_.edit = null; lc_.panel = null; await openLicences(); }
  catch (err) { alert(err.message); }
}

function lcCalendar() {
  const box = $("lcCal");
  if (box.childNodes.length) { fill(box, null); return; }
  const url = `${location.origin}${lc_.data.feed_path}`;
  const inp = el("input", { type: "text", value: url, readonly: true, class: "lc-url", onclick: (e) => e.target.select() });
  fill(box, el("section", { class: "card lc-form" }, el("h3", { text: "ส่งวันที่เข้า Google Calendar" }),
    el("p", { class: "small", text: "ทำครั้งเดียว: เปิด Google Calendar บนคอมพิวเตอร์ › ปฏิทินอื่นๆ (+) › จาก URL › วางลิงก์นี้ › เพิ่มปฏิทิน" }),
    el("div", { class: "lc-urlrow" }, inp, el("button", { class: "btn", type: "button", text: "คัดลอก",
      onclick: async () => { try { await navigator.clipboard.writeText(url); } catch (_) { inp.select(); document.execCommand("copy"); } } })),
    el("p", { class: "small muted", text: "ทุกวันหมดอายุ / วันครบกำหนดจะขึ้นในปฏิทินชื่อ “IceBox ใบอนุญาต · เอกสาร” พร้อมวันเตือนล่วงหน้า · Google อัปเดตเองทุกครึ่งวันถึงหนึ่งวัน · ลิงก์นี้เป็นความลับ อย่าส่งต่อ" })));
}

// the driver's own record: their licence, linked both ways (owner, 12 Nov 2026), and added / uploaded / dated right here too (owner,
// 7 Dec 2026: "drivers license should be here too") -- the same company_docs row the ใบอนุญาต · เอกสาร page shows.
const lcEmp = { person: null, form: null };

async function lcEmployeeBox(person) {
  const box = document.getElementById("empLicBox");
  if (!box) return;
  lcEmp.person = person;
  let d;
  try { d = await api(`/api/licences/employee/${person.id}`); } catch (_) { box.closest("section").remove(); return; }
  if (lcEmp.person !== person) return;                         // another person opened meanwhile
  lcEmp.docs = d.docs;
  lcEmpDraw();
}

function lcEmpDraw() {
  const box = document.getElementById("empLicBox");
  if (!box) return;
  const docs = lcEmp.docs || [], f = lcEmp.form;
  const parts = docs.map((x) => {
    const [left, tone] = lcLeft(x);
    const input = el("input", { type: "file", accept: "image/*,application/pdf", hidden: true, onchange: (e) => e.target.files[0] && lcEmpUpload(x, e.target.files[0]) });
    return el("div", { class: "lc-empdoc" },
      el("div", { class: "lc-emprow" }, el("span", { text: `${x.title}${x.doc_no ? ` · เลขที่ ${x.doc_no}` : ""}` }),
        el("span", { text: x.expires_on ? lcDate(x.expires_on) : "—" }), el("span", { class: `lc-badge ${tone}`, text: left })),
      el("div", { class: "lc-acts small" },
        x.file ? el("button", { class: "linkish", type: "button", text: "ดูไฟล์", onclick: () => lcView(x.file.id) }) : el("span", { class: "muted", text: "ยังไม่มีไฟล์" }),
        input, el("button", { class: "linkish", type: "button", text: x.file ? "อัปโหลดใบใหม่" : "อัปโหลด", onclick: () => input.click() }),
        el("button", { class: "linkish", type: "button", text: "แก้ไขวันที่", onclick: () => { lcEmp.form = { doc: x, values: { doc_no: x.doc_no || "", issued_on: x.issued_on || "", expires_on: x.expires_on || "" } }; lcEmpDraw(); } })));
  });
  if (!docs.length && !f) {
    const input = el("input", { type: "file", accept: "image/*,application/pdf", hidden: true, onchange: (e) => e.target.files[0] && lcEmpAdd(e.target.files[0]) });
    parts.push(el("p", { class: "muted small", text: "ยังไม่มีในทะเบียน" }),
      el("div", { class: "lc-acts" }, input,
        el("button", { class: "btn small primary", type: "button", text: "+ อัปโหลดใบขับขี่", title: "รูปหรือ PDF — ระบบอ่านวันหมดอายุให้", onclick: () => input.click() }),
        el("button", { class: "btn small", type: "button", text: "ใส่วันที่เอง (ไม่มีรูป)", onclick: () => lcEmpAdd(null) })));
  }
  if (f && f.reading) parts.push(el("p", { class: "small", text: `กำลังเก็บไฟล์และอ่านวันที่จาก ${f.reading}… (ประมาณ 10–30 วินาที)` }));
  else if (f) {
    const v = f.values;
    const inp = (key, attrs = {}) => el("input", { type: "text", value: v[key] || "", oninput: (ev) => { v[key] = ev.target.value; }, onchange: (ev) => { v[key] = ev.target.value; }, ...attrs });
    const field = (label, ctl) => el("label", { class: "lc-field" }, el("span", { class: "small muted", text: label }), ctl);
    parts.push(el("div", { class: "lc-form" },
      f.readError ? el("p", { class: "warn-text small", text: f.readError }) : f.uploaded ? el("p", { class: "muted small", text: "วันที่ด้านล่างอ่านจากไฟล์ — แก้ได้ถ้าไม่ตรง แล้วกดบันทึก" }) : null,
      el("div", { class: "lc-grid" }, field("เลขที่", inp("doc_no")), field("วันที่ออก", inp("issued_on", { type: "date" })),
        field("วันหมดอายุ", inp("expires_on", { type: "date" }))),
      el("div", { class: "lc-formbar" }, el("span", { class: "grow" }),
        el("button", { class: "btn small", type: "button", text: "ยกเลิก", onclick: () => { lcEmp.form = null; lcEmployeeBox(lcEmp.person); } }),
        el("button", { class: "btn small primary", type: "button", text: "บันทึก", onclick: lcEmpSave }))));
  }
  parts.push(el("p", { class: "small" }, el("a", { href: "#licences", text: "ทะเบียนทั้งหมด: ใบอนุญาต · เอกสาร →" })));
  fill(box, ...parts);
}

async function lcEmpAdd(file) {                                 // a new ใบขับขี่ row for this person, then its file (if any)
  try {
    const doc = await api("/api/licences", jsonOpts("POST", { kind: "driving", employee_id: lcEmp.person.id }));
    lcEmp.docs = [{ ...doc, file: null, state: "nodate", days: null }];
    if (file) return lcEmpUpload(doc, file);
    lcEmp.form = { doc, values: { doc_no: "", issued_on: "", expires_on: "" } };
    lcEmpDraw();
  } catch (err) { alert(err.message); }
}

async function lcEmpUpload(doc, file) {
  lcEmp.form = { doc, reading: file.name };
  lcEmpDraw();
  const fd = new FormData();
  fd.append("file", file);
  let res;
  try { res = await api(`/api/licences/${doc.id}/files`, { method: "POST", body: fd }); }
  catch (err) { lcEmp.form = null; alert(`อัปโหลดไม่สำเร็จ: ${err.message}`); return lcEmployeeBox(lcEmp.person); }
  const sg = res.suggest || {};
  lcEmp.form = { doc, uploaded: true, readError: res.read && res.read.error, values: {
    doc_no: sg.doc_no || doc.doc_no || "", issued_on: sg.issued_on || "", expires_on: sg.expires_on || doc.expires_on || "" } };
  lcEmpDraw();
}

async function lcEmpSave() {
  const f = lcEmp.form, body = { ...f.values };
  if (f.uploaded) body.submitted_on = null;                    // the new paper is here: the reminders start again from its date
  try {
    await api(`/api/licences/${f.doc.id}`, jsonOpts("PATCH", body));
    lcEmp.form = null;
    lc_.data = null;                                            // the register page reloads with it
    await lcEmployeeBox(lcEmp.person);
  } catch (err) { alert(err.message); }
}
