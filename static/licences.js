"use strict";

// ใบอนุญาต · เอกสาร (#licences), owner, 12 Nov 2026: the company's licences and certificates and the drivers' licences, each with its
// scans. The tiles count what has expired / falls due / has no file; ต้องทำตอนนี้ lists those first; then เอกสารบริษัท and ใบขับขี่.
// A new copy is uploaded on its row: the server keeps it (the old one as history), reads its dates, and the form below opens with them
// to confirm. The dates also reach the owner's Google Calendar through a private calendar link (server: app/licences.py).
// By address (owner, 15 Dec 2026): the company documents are a grid, a row per kind and a column per address (ทั้งบริษัท | 72/9 | 72 |
// 150). A cell is clicked to view / upload / edit; an empty cell that must have one is dashed and counts as ยังไม่มี; kind and address
// come from the cell, so there is no สาขา list to pick from. The upload form says whether the address on the paper matches the row.

const lc_ = { data: null, edit: null, busy: false, pop: null };
const LC_PAD = (n) => String(n).padStart(2, "0");
const lcDate = (iso) => { if (!iso) return ""; const [y, m, d] = iso.slice(0, 10).split("-"); return `${d}/${m}/${y}`; };

function lcLeft(r) {
  if (r.state === "never") return ["ไม่มีวันหมดอายุ", "gr"];
  if (r.state === "nodate") return ["ยังไม่ใส่วันที่", "gr"];
  if (r.state === "submitted") return ["ยื่นแล้ว รอใบใหม่", "info"];
  const d = r.days;
  const txt = d < 0 ? `หมดแล้ว ${-d} วัน` : d === 0 ? "หมดวันนี้" : d <= 60 ? `อีก ${d} วัน` : d < 365 ? `อีก ${Math.round(d / 30)} เดือน` : `อีก ${(d / 365).toFixed(1)} ปี`;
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

function lcRender() {
  const d = lc_.data, t = d.tiles;
  const tile = (label, n, tone) => el("div", { class: `lc-tile ${tone || ""}` }, el("div", { class: "small muted", text: label }), el("b", { text: String(n) }));
  const tiles = el("div", { class: "lc-tiles" }, tile("หมดแล้ว", t.expired, t.expired ? "bad" : ""), tile("ใกล้หมด", t.soon, t.soon ? "warn" : ""),
    tile("ยังไม่มี", t.missing, t.missing ? "miss" : ""), tile("ยังไม่มีไฟล์", t.nofile), tile("ใช้ได้", t.ok, t.ok ? "good" : ""));
  const bar = el("div", { class: "lc-bar" }, el("span", { class: "grow" }),
    el("button", { class: "btn", type: "button", text: "ปฏิทิน Google", onclick: lcCalendar }),
    el("button", { class: "btn primary", type: "button", text: "+ เพิ่มเอกสารอื่น", onclick: () => lcOpenEdit(null) }));
  const parts = [bar, tiles, el("div", { id: "lcEdit" }), el("div", { id: "lcCal" })];
  parts.push(el("h3", { class: "lc-h", text: "ต้องทำตอนนี้" }),
    d.act.length ? lcTable(d.act, true) : el("p", { class: "muted small", text: "ไม่มีเอกสารที่ต้องต่อหรือขอใหม่ในช่วงนี้" }));
  parts.push(el("h3", { class: "lc-h", text: "เอกสารบริษัท" }), lcGrid());
  d.sections.forEach((s) => {
    parts.push(el("h3", { class: "lc-h", text: `${s.label} (${s.count})` }),
      s.rows.length ? lcTable(s.rows, false) : el("p", { class: "muted small", text: "ทั้งหมดอยู่ใน ต้องทำตอนนี้ ด้านบน" }));
  });
  fill($("lcBody"), ...parts);
  if (lc_.edit) lcDrawEdit();
}

document.addEventListener("keydown", (e) => { if (e.key === "Escape" && lc_.pop) { lc_.pop = null; lcRender(); } });
const lcPlace = (key) => (lc_.data.places || []).find((p) => p.key === key);
const lcPlaceText = (key) => { const p = lcPlace(key); return p ? `${p.key} ${p.branch}` : "ทั้งบริษัท"; };

// the grid: a row per kind, a column per address; each cell opens its own small menu (lc_.pop) right under it
function lcGrid() {
  const d = lc_.data, places = d.places || [];
  const sites = [];
  places.forEach((p) => { const last = sites[sites.length - 1]; if (last && last.site === p.site) last.n += 1; else sites.push({ site: p.site, n: 1, first: p.key }); });
  const head1 = el("tr", { class: "lc-g-sites" }, el("th", {}), el("th", { text: "ทั้งบริษัท" }),
    ...sites.map((s) => el("th", { class: "lc-g-sep", colspan: String(s.n), text: s.site })));
  const firsts = new Set(sites.map((s) => s.first));
  const weight = {};                                            // an address with few documents gets a narrower column
  places.forEach((p) => { weight[p.key] = 2 + d.grid.filter((g) => g.cells.some((c) => c.col === p.key && (c.state === "docs" || c.state === "missing"))).length; });
  const wsum = Object.values(weight).reduce((a, b) => a + b, 0) || 1;
  const head2 = el("tr", {}, el("th", { text: "เอกสาร" }), el("th", {}),
    ...places.map((p) => el("th", { class: firsts.has(p.key) ? "lc-g-sep" : "" }, el("span", { text: p.key }), el("span", { class: "muted", text: ` ${p.branch}` }),
      el("div", { class: "lc-g-addr", text: p.addr }))));
  const body = d.grid.map((row) => el("tr", {},
    el("td", { class: "lc-g-name" }, el("div", { text: row.label }), row.note ? el("div", { class: "small muted", text: row.note }) : null),
    ...row.cells.map((c) => el("td", { class: `lc-g-cell ${firsts.has(c.col) ? "lc-g-sep" : ""}` }, ...lcCell(row, c)))));
  const parts = [el("div", { class: "lc-gwrap" }, el("table", { class: "lc-grid-t" },
    el("colgroup", {}, el("col", { style: "width:20%" }), el("col", { style: "width:14%" }),
      ...places.map((p) => el("col", { style: `width:${(66 * weight[p.key]) / wsum}%` }))),
    el("thead", {}, head1, head2), el("tbody", {}, ...body)))];
  if (d.unplaced.length) {
    parts.push(el("div", { class: "lc-unplaced" }, el("b", { text: `ยังไม่ระบุที่อยู่ (${d.unplaced.length})` }),
      el("span", { class: "small muted", text: "กดที่อยู่ แล้วจะย้ายเข้าตาราง" }),
      ...d.unplaced.map((r) => el("span", { class: "lc-un-item" },
        el("span", { text: `${r.title}${r.expires_on ? ` · ${lcDate(r.expires_on)}` : ""}` }),
        ...(d.cols[r.kind] || []).filter((k) => k !== "company").map((k) => el("button", { class: "btn small", type: "button", text: k, title: lcPlaceText(k),
          onclick: () => lcSave(r.id, { place: k }) }))))));
  }
  return el("div", {}, ...parts);
}

function lcCell(row, c) {
  const open = lc_.pop && lc_.pop.row === row.key && lc_.pop.col === c.col;
  const toggle = () => { lc_.pop = open ? null : { row: row.key, col: c.col }; lcRender(); };
  if (c.state === "na") return [el("span", { class: "lc-g-na", text: "—" })];
  const out = [];
  if (c.state === "docs") {
    c.docs.forEach((r) => {
      if (r.not_needed) { out.push(el("button", { class: "lc-c nn", type: "button", text: "ไม่ต้องมี", onclick: toggle })); return; }
      const [left, tone] = lcLeft(r);
      const sub = [r.expires_on && r.state !== "never" ? lcDate(r.expires_on) : "", r.doc_no || ""].filter(Boolean).join(" · ");
      out.push(el("button", { class: `lc-c ${tone}`, type: "button", onclick: toggle, title: r.title },
        el("span", { class: "lc-c-main", text: r.state === "never" ? (r.file ? "มีไฟล์" : "ไม่มีวันหมดอายุ") : left }),
        sub ? el("span", { class: "lc-c-sub", text: sub }) : null,
        r.file ? null : el("span", { class: "lc-c-nofile", text: "ยังไม่มีไฟล์" })));
    });
  } else if (c.state === "missing") {
    out.push(el("button", { class: "lc-c miss", type: "button", onclick: toggle }, el("span", { class: "lc-c-add", text: "+ อัปโหลด" }), el("span", { text: " ยังไม่มี" })));
  } else {
    out.push(el("button", { class: "lc-c add", type: "button", text: "+", title: "ปกติไม่ต้องมี แต่เพิ่มได้", onclick: toggle }));
  }
  if (open) out.push(lcPop(row, c));
  return out;
}

function lcPop(row, c) {
  const close = () => { lc_.pop = null; lcRender(); };
  const where = row.kind === "other" ? "" : lcPlaceText(c.col);
  const head = [el("b", { text: row.label }), where ? el("div", { class: "small muted", text: where }) : null];
  const acts = [];
  const real = c.docs.filter((r) => !r.not_needed), nn = c.docs.find((r) => r.not_needed);
  real.forEach((r) => {
    const input = el("input", { type: "file", accept: "image/*,application/pdf", hidden: true, onchange: (e) => { lc_.pop = null; if (e.target.files[0]) lcUpload(r, e.target.files[0]); } });
    acts.push(el("div", { class: "lc-pop-row" },
      real.length > 1 ? el("div", { class: "small", text: r.title + (r.doc_no ? ` · ${r.doc_no}` : "") }) : null,
      el("div", { class: "lc-pop-btns" },
        r.file ? el("button", { class: "btn small", type: "button", text: "ดูไฟล์", onclick: () => lcView(r.file.id) }) : null,
        r.file ? el("button", { class: "btn small", type: "button", text: "ดาวน์โหลด", onclick: () => lcView(r.file.id, true) }) : null,
        input, el("button", { class: "btn small primary", type: "button", text: r.file ? "อัปโหลดใบใหม่" : "อัปโหลด", onclick: () => input.click() }),
        r.state !== "never" && r.state !== "nodate" ? el("button", { class: "btn small", type: "button", text: r.submitted_on ? "ยังไม่ได้ยื่น" : "ยื่นแล้ว รอใบใหม่",
          onclick: () => { lc_.pop = null; lcSave(r.id, { submitted_on: r.submitted_on ? null : new Date().toISOString().slice(0, 10) }); } }) : null,
        el("button", { class: "btn small", type: "button", text: "แก้ไข", onclick: () => { lc_.pop = null; lcOpenEdit(r); } })),
      r.old_files.length ? el("div", { class: "small muted" }, el("span", { text: "ฉบับเก่า: " }),
        ...r.old_files.map((f, i) => el("button", { class: "linkish small", type: "button", text: `${i ? " · " : ""}${lcDate(f.uploaded_at)}`, title: f.name, onclick: () => lcView(f.id) }))) : null));
  });
  if (nn) {
    acts.push(el("div", { class: "lc-pop-btns" }, el("span", { class: "small muted", text: "ทำเครื่องหมายไว้ว่าไม่ต้องมี" }),
      el("button", { class: "btn small", type: "button", text: "ต้องมี", onclick: async () => {
        lc_.pop = null;
        try { await api(`/api/licences/${nn.id}`, { method: "DELETE" }); await openLicences(); } catch (err) { alert(err.message); } } })));
  } else if (!real.length || row.kind !== "other") {
    const kind = row.kind, place = c.col === "company" ? "" : c.col;
    const input = el("input", { type: "file", accept: "image/*,application/pdf", hidden: true, onchange: (e) => { lc_.pop = null; if (e.target.files[0]) lcAddUpload(kind, place, e.target.files[0]); } });
    acts.push(el("div", { class: "lc-pop-btns" },
      real.length ? el("span", { class: "small muted", text: "อีกฉบับที่นี่:" }) : null,
      input, el("button", { class: `btn small ${real.length ? "" : "primary"}`, type: "button", text: real.length ? "+ อัปโหลดอีกฉบับ" : "อัปโหลดไฟล์", onclick: () => input.click() }),
      real.length ? null : el("button", { class: "btn small", type: "button", text: "ใส่วันที่เอง", onclick: () => { lc_.pop = null; lcOpenEdit(null, { kind, place }); } }),
      c.state === "missing" ? el("button", { class: "btn small", type: "button", text: "ไม่ต้องมี", title: "ที่อยู่นี้ไม่ต้องมีเอกสารนี้: เลิกนับเป็นยังไม่มี",
        onclick: async () => { lc_.pop = null; try { await api("/api/licences", jsonOpts("POST", { kind, place, not_needed: true })); await openLicences(); } catch (err) { alert(err.message); } } }) : null));
  }
  return el("div", { class: "lc-pop" }, el("button", { class: "lc-pop-x", type: "button", text: "×", title: "ปิด", onclick: close }), ...head, ...acts);
}

async function lcAddUpload(kind, place, file) {                // an empty cell: the row is made with its kind and address, then the file
  let doc;
  try { doc = await api("/api/licences", jsonOpts("POST", { kind, place })); }
  catch (err) { alert(err.message); return; }
  return lcUpload({ ...doc, place: doc.place, place_label: lcPlaceText(doc.place), old_files: [] }, file);
}

function lcName(r) {
  if (r.kind === "driving") return [`ใบขับขี่ · ${r.person || "?"}${r.nickname ? ` (${r.nickname})` : ""}`, r.truck ? `รถ ${r.truck}` : ""];
  return [r.title, [r.place_label || "", r.doc_no ? `เลขที่ ${r.doc_no}` : "", r.kind_note].filter(Boolean).join(" · ")];
}

function lcTable(rows, act) {
  return el("div", { class: "lc-wrap" }, el("table", { class: "lc-table" },
    el("tbody", {}, ...rows.map((r) => {
      const [name, sub] = lcName(r);
      const [left, tone] = lcLeft(r);
      const input = el("input", { type: "file", accept: "image/*,application/pdf", hidden: true, onchange: (e) => e.target.files[0] && lcUpload(r, e.target.files[0]) });
      return el("tr", {},
        el("td", {}, el("div", { class: "lc-name" }, r.kind === "driving" && r.employee_id
          ? el("a", { href: `#employee=${r.employee_id}`, text: name, title: "เปิดประวัติพนักงาน" }) : el("span", { text: name })),
          sub ? el("div", { class: "small muted", text: sub }) : null,
          r.old_files.length ? el("div", { class: "small muted" }, el("span", { text: "ฉบับเก่า: " }),
            ...r.old_files.map((f, i) => el("button", { class: "linkish small", type: "button", text: `${i ? " · " : ""}${lcDate(f.uploaded_at)}`, title: f.name, onclick: () => lcView(f.id) }))) : null,
          el("div", { class: "lc-acts small" },
          r.file ? el("button", { class: "linkish", type: "button", text: "ดูไฟล์", onclick: () => lcView(r.file.id) }) : el("span", { class: "muted", text: "ยังไม่มีไฟล์" }),
          r.file ? el("button", { class: "linkish", type: "button", text: "ดาวน์โหลด", onclick: () => lcView(r.file.id, true) }) : null,
          input, el("button", { class: "linkish", type: "button", text: r.file ? "อัปโหลดใบใหม่" : "อัปโหลด", onclick: () => input.click() }),
          act && r.state !== "nodate" && r.state !== "never" ? el("button", { class: "linkish", type: "button", text: r.submitted_on ? "ยังไม่ได้ยื่น" : "ยื่นแล้ว รอใบใหม่",
            onclick: () => lcSave(r.id, { submitted_on: r.submitted_on ? null : new Date().toISOString().slice(0, 10) }) }) : null,
          el("button", { class: "linkish", type: "button", text: "แก้ไข", onclick: () => lcOpenEdit(r) }))),
        el("td", { class: "lc-date", text: r.expires_on ? lcDate(r.expires_on) : "—" }),
        el("td", { class: "lc-state" }, el("span", { class: `lc-badge ${tone}`, text: left })));
    }))));
}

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

async function lcUpload(r, file) {
  lc_.edit = { row: r, reading: true, file: file.name };
  lcDrawEdit();
  const fd = new FormData();
  fd.append("file", file);
  let res;
  try { res = await api(`/api/licences/${r.id}/files`, { method: "POST", body: fd }); }
  catch (err) { lc_.edit = null; lcDrawEdit(); alert(`อัปโหลดไม่สำเร็จ: ${err.message}`); return; }
  const s = res.suggest || {};
  lc_.edit = { row: r, uploaded: true, readError: res.read && res.read.error, check: res.place_check, values: {
    issued_on: s.issued_on || "", expires_on: s.expires_on || r.expires_on || "", doc_no: s.doc_no || r.doc_no || "" } };
  try { lc_.data = await api("/api/licences"); } catch (_) { /* the form still works */ }
  lcRender();
}

function lcOpenEdit(r, preset) {
  lc_.edit = { row: r, values: r ? { kind: r.kind, title: r.title, place: r.place || "", employee_id: r.employee_id || "", doc_no: r.doc_no || "",
    issued_on: r.issued_on || "", expires_on: r.expires_on || "", warn_days: r.warn_days == null ? "" : r.warn_days, note: r.note || "" }
    : { kind: "other", title: "", place: "", employee_id: "", doc_no: "", issued_on: "", expires_on: "", warn_days: "", note: "", ...(preset || {}) } };
  lcDrawEdit();
}

// the address of a document: buttons, only the ones its kind can sit at (ทั้งบริษัท for a whole-company paper)
function lcPlacePick(v, kind) {
  const cols = (lc_.data.cols || {})[kind] || [];
  if (cols.length === 1 && cols[0] === "company") return el("div", { class: "lc-fixed", text: "ทั้งบริษัท" });
  if (v.place && !cols.includes(v.place)) v.place = "";
  if (!v.place && !cols.includes("company")) v.place = cols[0] || "";
  return el("div", { class: "lc-opts" }, ...cols.map((k) => {
    const p = lcPlace(k), on = (v.place || "company") === k;
    return el("button", { class: `lc-opt ${on ? "on" : ""}`, type: "button", onclick: () => { v.place = k === "company" ? "" : k; lcDrawEdit(); } },
      el("b", { text: p ? `${p.key} ${p.branch}` : "ทั้งบริษัท" }), el("span", { text: p ? p.addr : " " }));
  }));
}

function lcDrawEdit() {
  const box = $("lcEdit");
  if (!box) return;
  const e = lc_.edit;
  if (!e) { fill(box, null); return; }
  if (e.reading) { fill(box, el("section", { class: "card lc-form" }, el("p", { text: `กำลังเก็บไฟล์และอ่านวันที่จาก ${e.file}… (ประมาณ 10–30 วินาที)` }))); box.scrollIntoView({ block: "nearest" }); return; }
  const d = lc_.data, v = e.values, r = e.row;
  const input = (key, attrs = {}) => el("input", { type: "text", value: v[key] == null ? "" : v[key], oninput: (ev) => { v[key] = ev.target.value; }, onchange: (ev) => { v[key] = ev.target.value; }, ...attrs });
  const field = (label, ctl) => el("label", { class: "lc-field" }, el("span", { class: "small muted", text: label }), ctl);
  const kind = el("select", { onchange: (ev) => { v.kind = ev.target.value; lcDrawEdit(); } },
    ...d.kinds.map((k) => el("option", { value: k.key, text: k.label, selected: k.key === v.kind })));
  const isDriver = (r ? r.kind : v.kind) === "driving";
  const fields = [];
  if (!r) fields.push(field("ประเภท", kind));
  if (isDriver) {
    if (!r) fields.push(field("คนขับ", el("select", { onchange: (ev) => { v.employee_id = ev.target.value; } }, el("option", { value: "", text: "— เลือก —" }),
      ...d.drivers.map((p) => el("option", { value: p.id, text: `${p.name}${p.truck ? ` · รถ ${p.truck}` : ""}`, selected: p.id === v.employee_id })))));
  } else if (!e.uploaded) {                                   // a new paper's form: its name and address come from its row
    fields.push(field("ชื่อเอกสาร", input("title", { placeholder: (d.kinds.find((k) => k.key === v.kind) || {}).label || "" })));
  }
  fields.push(field("เลขที่", input("doc_no")), field("วันที่ออก", input("issued_on", { type: "date" })),
    field("วันหมดอายุ / ครบกำหนด", input("expires_on", { type: "date" })));
  if (!e.uploaded) fields.push(field("เตือนก่อน (วัน)", input("warn_days", { type: "number", min: "0", placeholder: "ตามประเภท" })));
  fields.push(field("หมายเหตุ", input("note")));
  const title = r ? (e.uploaded ? `ไฟล์ใหม่ของ ${lcName(r)[0]} — ตรวจวันที่แล้วกดบันทึก` : `แก้ไข ${lcName(r)[0]}`) : "เพิ่มเอกสาร";
  const ck = e.uploaded && e.check;
  const where = e.uploaded && !isDriver && r && r.place_label ? el("span", { class: "lc-pill", text: r.place_label }) : null;
  fill(box, el("section", { class: "card lc-form" }, el("div", { class: "lc-formhead" }, el("h3", { text: title }), where),
    e.readError ? el("p", { class: "warn-text small", text: e.readError }) : e.uploaded ? el("p", { class: "muted small", text: "วันที่ด้านล่างอ่านจากไฟล์ — แก้ได้ถ้าไม่ตรง" }) : null,
    ck ? el("p", { class: `lc-check ${ck.ok ? "ok" : "bad"}`, text: ck.ok ? `ที่อยู่ในไฟล์ตรงกับ ${ck.row_label}`
      : `ที่อยู่ในไฟล์เป็นของ ${ck.file_label}${ck.row_label ? ` ไม่ใช่ ${ck.row_label}` : ""} — ตรวจก่อนบันทึก` }) : null,
    el("div", { class: "lc-grid" }, ...fields),
    !isDriver && !e.uploaded ? el("div", { class: "lc-field" }, el("span", { class: "small muted", text: "ที่อยู่" }), lcPlacePick(v, r ? r.kind : v.kind)) : null,
    el("div", { class: "lc-formbar" },
      r && !e.uploaded ? el("button", { class: "btn danger", type: "button", text: "เอาออกจากรายการ", onclick: lcRemove }) : null,
      el("span", { class: "grow" }),
      el("button", { class: "btn", type: "button", text: "ยกเลิก", onclick: () => { lc_.edit = null; lcDrawEdit(); } }),
      el("button", { class: "btn primary", type: "button", text: "บันทึก", onclick: lcSubmit }))));
  box.scrollIntoView({ block: "nearest" });
}

async function lcSubmit() {
  const e = lc_.edit, v = { ...e.values };
  if (!e.row && v.kind === "driving" && !v.employee_id) { alert("เลือกคนขับก่อน"); return; }
  if (e.row) { delete v.kind; delete v.employee_id; }
  if (e.uploaded) v.submitted_on = null;                       // the new paper is here: the reminders start again from its date
  try {
    if (e.row) await api(`/api/licences/${e.row.id}`, jsonOpts("PATCH", v));
    else await api("/api/licences", jsonOpts("POST", v));
    lc_.edit = null;
    await openLicences();
  } catch (err) { alert(err.message); }
}

async function lcRemove() {
  const r = lc_.edit.row;
  if (!window.confirm(`เอา “${lcName(r)[0]}” ออกจากรายการ? (ไฟล์ที่อัปโหลดไว้ยังเก็บอยู่)`)) return;
  try { await api(`/api/licences/${r.id}`, { method: "DELETE" }); lc_.edit = null; await openLicences(); }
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
