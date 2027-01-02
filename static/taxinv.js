"use strict";

// ใบกำกับภาษี แก่งคอย (owner, 16 Nov 2026): the bookkeeper types each tax invoice / credit note; the invoice number tells the customer and the
// price (as the Google Sheet's formula did). Top: the fill-in box. Then the month's figures by customer, the checks (numbers used twice, in
// another month, missing), and the list -- filtered by customer, every row editable. Server: app/tax_invoices.py.
// Hash: #tax-invoices/<YYYY-MM>.

const ti_ = { data: null, month: null, to: null, sel: new Set(), pick: new Set(), sort: { key: "date", dir: -1 }, q: "", kind: "invoice", editing: null, date: null, showSetup: false,
  open: new Set(), lines: {}, lineEdit: null,
  showLog: false, log: null };                    // the log of changes (the owner's alone): shown or not, its rows for the months in view   // a ใบวางบิล's lines: which bills are open, their lines (by bill id), the line being edited
const tiPicked = (code) => !ti_.sel.size || ti_.sel.has(code || "?");
const tiB = (v, d = 2) => elN(v, d);
const tiDMY = (iso) => (iso ? `${iso.slice(8, 10)}/${iso.slice(5, 7)}/${Number(iso.slice(0, 4)) + 543}` : "–");
const tiMonthTH = (m) => `${ELEC_TH[Number(m.slice(5, 7)) - 1]} ${Number(m.slice(0, 4)) + 543}`;
const tiShift = (m, n) => { let y = Number(m.slice(0, 4)), mo = Number(m.slice(5, 7)) + n; while (mo < 1) { mo += 12; y -= 1; } while (mo > 12) { mo -= 12; y += 1; } return `${y}-${String(mo).padStart(2, "0")}`; };
const tiNum = (v) => { const t = String(v ?? "").replace(/,/g, "").trim(); return t === "" ? null : Number(t); };
const tiRound = (x) => Math.round((x + 1e-9) * 100) / 100;

// the same reading of a number as app/tax_invoices.parse_number
function tiParse(text) {
  const t = String(text || "").replace("เลขที่", " ").trim();
  let m = t.match(/CN\s*(\d{4})\s*\/\s*(\d+)/i);
  if (m) return { doc_no: `CN${m[1]}/${m[2]}`, kind: "credit_note", code: null };
  m = t.match(/(SRI|IV)\s*-\s*(\d{4})\s*-\s*(\d+)(?:\s*-\s*(\d+))?/i);
  if (!m) return null;
  const pre = m[1].toUpperCase();
  if (m[4] != null) return { doc_no: `${pre}-${m[2]}-${m[3]}-${m[4]}`, kind: "invoice", code: m[3].slice(0, 2) };
  return { doc_no: `${pre}-${m[2]}-${m[3]}`, kind: "invoice", code: m[3].length === 5 ? "P" : m[3].slice(0, 2) };
}
function tiNext(docNo) {                              // SRI-2569-0710001 -> SRI-2569-0710002, CN2569/010 -> CN2569/011
  const m = String(docNo || "").match(/^(.*?)(\d+)$/);
  if (!m) return "";
  return `${m[1]}${String(Number(m[2]) + 1).padStart(m[2].length, "0")}`;
}
function tiPriceOn(code, isoDay) {
  let best = null;
  for (const p of ti_.data.prices) if (p.code === code && p.from_date <= isoDay && (!best || p.from_date > best.from_date)) best = p;
  return best ? Number(best.price) : null;
}
const tiCust = (code) => ti_.data.customers.find((c) => c.code === code) || null;
// customers given the same number format share one run (the CP places, 2 Jan 2027): such a number does not tell whose bill it is
const tiShared = (code) => { const c = tiCust(code); return !!(c && c.number_format) && ti_.data.customers.filter((x) => x.number_format === c.number_format).length > 1; };

async function openTaxInvoices(sub = "") {
  showView("taxInvoices");
  showErr("tiError", "");
  const m = (sub || "").match(/^(\d{4}-\d{2})(?:\.\.(\d{4}-\d{2}))?$/);
  const month = m ? m[1] : null, to = m && m[2] ? m[2] : null;
  if (!ti_.data) fill($("tiBody"), el("p", { class: "muted", text: "กำลังโหลด…" }));
  try { ti_.data = await api(`/api/tax-invoices${month ? `?month=${month}${to ? `&to=${to}` : ""}` : ""}`); }
  catch (err) { fill($("tiBody"), null); showErr("tiError", `โหลดไม่สำเร็จ: ${err.message}`); return; }
  if (ti_.month !== ti_.data.month || ti_.to !== ti_.data.to) { ti_.q = ""; ti_.editing = null; ti_.open = new Set(); ti_.lines = {}; ti_.lineEdit = null; ti_.log = null; }
  const keep = ti_.month === ti_.data.month && !!document.getElementById("tbMaker");
  ti_.month = ti_.data.month; ti_.to = ti_.data.to;
  tiRender(keep);
  if (ti_.showLog) tiLogLoad();
}

async function tiReload() {
  try { ti_.data = await api(`/api/tax-invoices?month=${ti_.month}${ti_.to && ti_.to !== ti_.month ? `&to=${ti_.to}` : ""}`); } catch (err) { showErr("tiError", `โหลดไม่สำเร็จ: ${err.message}`); return; }
  tiRender(true);
  if (typeof tcRefresh === "function") tcRefresh();        // the ใบลดหนี้ box (taxcn.js) follows an edit made in the list
  if (ti_.showLog) tiLogLoad();
}

function tiRender(keepEntry = false) {
  const d = ti_.data, s = d.summary;
  const months = [...new Set([...d.months, d.month, d.to])].sort();
  const range = d.to && d.to !== d.month;
  const go = (m, to) => goHash(`#tax-invoices/${m}${to && to !== m ? `..${to}` : ""}`);
  const bar = el("div", { class: "ti-monthbar" },
    el("button", { class: "btn small", type: "button", text: "‹", title: "เดือนก่อน", onclick: () => go(tiShift(d.month, -1)) }),
    el("select", { class: "ti-month", "aria-label": "เดือน", onchange: (e) => go(e.target.value, range ? d.to : null) },
      ...months.slice().reverse().map((m) => el("option", { value: m, text: tiMonthTH(m), selected: m === d.month }))),
    el("span", { class: "small muted", text: "ถึง" }),
    el("select", { class: "ti-month", "aria-label": "ถึงเดือน", onchange: (e) => go(d.month, e.target.value) },
      ...months.slice().reverse().filter((m) => m >= d.month).map((m) => el("option", { value: m, text: tiMonthTH(m), selected: m === d.to }))),
    el("button", { class: "btn small", type: "button", text: "›", title: "เดือนถัดไป", onclick: () => go(tiShift(d.month, 1)) }),
    range ? el("span", { class: "small muted", text: "ช่องออกบิลใช้เดือนแรก" }) : null);
  const entry = keepEntry && document.getElementById("tbMaker") ? document.getElementById("tbMaker") : tbMaker();
  fill($("tiBody"), bar, entry, tiList(), tiSummary(s), tiChecks(s), tiSetup(), tiLog());
}

// ------------------------------------------------------------------ the fill-in box
function tiEntry() {
  const d = ti_.data;
  const today = new Date().toISOString().slice(0, 10);
  if (!ti_.date || ti_.date.slice(0, 7) !== d.month) ti_.date = today.slice(0, 7) === d.month ? today : `${d.month}-01`;
  const kindSeg = el("div", { class: "seg ti-kind" },
    ...[["invoice", "ใบกำกับภาษี"], ["credit_note", "ใบลดหนี้"]].map(([k, text]) => el("button", { type: "button", class: `segbtn${ti_.kind === k ? " active" : ""}`, text,
      onclick: () => { ti_.kind = k; const box = tiEntry(); $("tiEntry").replaceWith(box); } })));
  const f = (label, node, cls = "") => el("label", { class: `ti-f ${cls}` }, el("span", { class: "small muted", text: label }), node);
  const date = el("input", { type: "date", id: "tiDate", value: ti_.date });
  const no = el("input", { type: "text", id: "tiNo", placeholder: ti_.kind === "credit_note" ? "CN2569/011" : "SRI-2569-10001", autocomplete: "off",
    value: ti_.kind === "invoice" && d.last && d.last.next && !d.last.next.startsWith("CN") ? d.last.next : "" });
  // every customer on one run (owner, 2 Jan 2027: "everyone has 1 number running"): the number cannot say whose bill it is, she picks
  const pickFirst = d.customers.some((c) => tiShared(c.code));
  const cust = el("select", { id: "tiCust" }, el("option", { value: "", text: pickFirst ? "— เลือกลูกค้า —" : "— จากเลขที่ —" }),
    ...d.customers.filter((c) => c.active !== false).map((c) => el("option", { value: c.code, text: `${c.code === "P" ? "" : `${c.code} · `}${c.name}` })));
  const kg = el("input", { type: "text", id: "tiKg", inputmode: "decimal", autocomplete: "off" });
  const price = el("input", { type: "text", id: "tiPrice", inputmode: "decimal", autocomplete: "off" });
  const amount = el("input", { type: "text", id: "tiAmount", inputmode: "decimal", autocomplete: "off" });
  const info = el("div", { class: "ti-info small" });
  const kgBox = f("น้ำหนัก (กก.)", kg), priceBox = f("ราคาต่อ กก.", price), amountBox = f("ยอดก่อน VAT (บาท)", amount);
  let priceAuto = true, custAuto = true, noAuto = true;      // noAuto: the number is ours to fill until she types one
  const loadNo = async () => {                               // a customer of a shared run: the run's next number on this day
    if (!noAuto || ti_.kind !== "invoice" || !cust.value || !tiShared(cust.value) || !date.value) return;
    try { const r = await api(`/api/tax-invoices/next?code=${encodeURIComponent(cust.value)}&day=${date.value}`); if (noAuto && r.doc_no) { no.value = r.doc_no; refresh(); } }
    catch (err) { /* the number can still be typed */ }
  };
  const refresh = () => {
    const p = tiParse(no.value);
    if (custAuto) cust.value = p && p.code && tiCust(p.code) && !tiShared(p.code) ? p.code : "";
    const c = tiCust(cust.value);
    const byTotal = c && c.mode === "total";
    const cn = ti_.kind === "credit_note";
    kgBox.hidden = byTotal; priceBox.hidden = byTotal;
    amountBox.hidden = !(byTotal || cn);
    amountBox.querySelector("span").textContent = cn && !byTotal ? "หรือ ยอดก่อน VAT (ถ้าไม่มีน้ำหนัก)" : "ยอดก่อน VAT (บาท)";
    if (priceAuto) { const pr = c && !byTotal ? tiPriceOn(c.code, date.value || `${d.month}-01`) : null; price.value = pr == null ? "" : String(pr); }
    const k = tiNum(kg.value), pr = tiNum(price.value), a = tiNum(amount.value);
    let base = null;
    if (byTotal || (cn && a != null && k == null)) base = a; else if (k != null && pr != null) base = k * pr;
    const parts = [];
    if (no.value.trim() && !p) parts.push(el("span", { class: "ti-bad", text: "เลขที่ไม่ถูกต้อง" }));
    else if (p && p.kind !== ti_.kind) parts.push(el("span", { class: "ti-bad", text: p.kind === "credit_note" ? "เลขนี้เป็นใบลดหนี้ — เลือกประเภท ใบลดหนี้" : "เลขนี้เป็นใบกำกับภาษี — เลือกประเภท ใบกำกับภาษี" }));
    else if (p && p.code && !tiCust(p.code)) parts.push(el("span", { class: "ti-bad", text: `ไม่รู้จักรหัสลูกค้า ${p.code} — เพิ่มที่ “ลูกค้าและราคา” ด้านล่าง` }));
    else if (p && p.code && !c && tiShared(p.code)) parts.push(el("span", { class: "ti-bad", text: "เลือกลูกค้า — เลขที่นี้ใช้ร่วมกันหลายลูกค้า" }));
    else if (c) parts.push(el("b", { text: c.name }), byTotal ? el("span", { class: "muted", text: " · ใส่ยอดรวมของเดือน" }) : null);
    if (base != null && Number.isFinite(base)) {
      const a2 = tiRound(base), v = tiRound(a2 * 0.07);
      parts.push(el("span", { text: `  ก่อน VAT ${tiB(a2)} + VAT ${tiB(v)} = ` }), el("b", { text: `${tiB(tiRound(a2 + v))} บาท` }));
    }
    fill(info, ...parts);
  };
  no.addEventListener("input", () => {
    noAuto = no.value === "";
    const p = tiParse(no.value);
    if (!(p && p.code && tiShared(p.code))) custAuto = true;       // a shared number keeps the customer she picked
    priceAuto = true; refresh();
  });
  cust.addEventListener("change", () => { custAuto = !cust.value; priceAuto = true; refresh(); loadNo(); });
  price.addEventListener("input", () => { priceAuto = price.value === ""; refresh(); });
  [kg, amount].forEach((n) => n.addEventListener("input", refresh));
  date.addEventListener("change", () => { ti_.date = date.value; priceAuto = true; refresh(); loadNo(); });
  const submit = async () => {
    showErr("tiError", "");
    const body = { doc_no: no.value, doc_date: date.value, customer_code: cust.value || null, kg: kg.value, price: price.value,
                   amount: amount.value };
    btn.disabled = true;
    try {
      const row = await api("/api/tax-invoices", jsonOpts("POST", body));
      ti_.date = date.value;
      const nxt = tiNext(row.doc_no);
      if (row.month !== ti_.month) { ti_.data.last = { doc_no: row.doc_no, next: nxt }; goHash(`#tax-invoices/${row.month}`); return; }
      await tiReload();
      $("tiNo").value = nxt; $("tiKg").value = ""; $("tiAmount").value = ""; $("tiNote").value = "";
      $("tiNo").dispatchEvent(new Event("input"));
      const ok = $("tiOk"); if (ok) ok.textContent = `บันทึก ${row.doc_no} แล้ว`;
      ($("tiKg").closest("label").hidden ? $("tiAmount") : $("tiKg")).focus();
    } catch (err) { showErr("tiError", err.message); }
    finally { btn.disabled = false; }
  };
  const btn = el("button", { class: "btn primary", type: "button", text: "เพิ่ม", onclick: submit });
  const box = el("section", { class: "card ti-entry", id: "tiEntry" },
    el("div", { class: "ti-entry-head" }, el("h3", { text: "กรอกใบใหม่" }), kindSeg),
    el("div", { class: "ti-fields", onkeydown: (e) => { if (e.key === "Enter" && e.target.tagName === "INPUT") { e.preventDefault(); submit(); } } },
      f("วันที่", date), f("เลขที่", no, "ti-wide"), f("ลูกค้า", cust, "ti-wide"), kgBox, priceBox, amountBox,
      el("div", { class: "ti-go" }, btn)),
    info, el("div", { id: "tiOk", class: "small ti-ok" }));
  queueMicrotask(refresh);
  return box;
}

// ------------------------------------------------------------------ checks and the summary by customer
function tiChecks(s) {
  const items = [];
  if (s.duplicates.length) items.push(el("li", {}, el("b", { text: "เลขที่ซ้ำในเดือนนี้: " }), s.duplicates.join(", ")));
  if (s.other_months && s.other_months.length) {
    const shown = s.other_months.slice(0, 8).map((x) => `${x.doc_no} (${x.months.map(tiMonthTH).join(", ")})`);
    items.push(el("li", {}, el("b", { text: `เลขที่ที่มีในเดือนอื่นด้วย ${s.other_months.length} ใบ: ` }), shown.join(", ") + (s.other_months.length > 8 ? " …" : "")));
  }
  s.gaps.forEach((g) => items.push(el("li", {}, el("b", { text: `เลขที่ขาด (${g.series}…): ` }), g.missing.join(", "))));
  const bad = ti_.data.rows.filter((r) => r.kind === "invoice" && !r.customer_code);
  if (bad.length) items.push(el("li", {}, el("b", { text: "ไม่มีลูกค้า: " }), bad.map((r) => r.doc_no).join(", ")));
  if (!items.length) return null;
  return el("section", { class: "card ti-checks" }, el("h3", { text: "ควรตรวจสอบ" }), el("ul", {}, ...items));
}

function tiToggle(code) {
  if (code === "all") ti_.sel = new Set(); else if (ti_.sel.has(code)) ti_.sel.delete(code); else ti_.sel.add(code);
  tiRender(true);
}

// the summary: pick any customers (all, just CP, X + Y + Z) -- the tiles, the table and the list below follow
function tiSummary(s) {
  const period = ti_.to && ti_.to !== ti_.month ? `${tiMonthTH(ti_.month)} – ${tiMonthTH(ti_.to)}` : tiMonthTH(ti_.month);
  const chips = el("div", { class: "dd-chips" },
    el("button", { type: "button", class: `dd-chip${!ti_.sel.size ? " on" : ""}`, onclick: () => tiToggle("all") }, el("span", { text: "ทุกลูกค้า" })),
    ...s.customers.map((c) => el("button", { type: "button", class: `dd-chip${ti_.sel.has(c.code) ? " on" : ""}`, onclick: () => tiToggle(c.code) },
      el("span", { text: c.name }))));
  const sel = s.customers.filter((c) => tiPicked(c.code));
  const t = { total: 0, amount: 0, vat: 0, kg: 0, invoices: 0, credit_notes: 0 };
  sel.forEach((c) => Object.keys(t).forEach((k) => { t[k] += Number(c[k]) || 0; }));
  const tile = (label, value, sub) => el("div", { class: "lc-tile" }, el("div", { class: "small muted", text: label }), el("b", { text: value }), sub ? el("div", { class: "small muted", text: sub }) : null);
  const tiles = el("div", { class: "lc-tiles" },
    tile("ยอดเงินสุทธิ (รวม VAT)", `฿${tiB(t.total)}`, `ก่อน VAT ${tiB(t.amount)} · VAT ${tiB(t.vat)}`),
    tile("น้ำหนักรวม", `${tiB(t.kg, 0)} กก.`, "ไม่รวมซันฟู้ด (ยอดรวม)"),
    tile("จำนวนใบ", `${t.invoices} ใบ`, t.credit_notes ? `ใบลดหนี้ ${t.credit_notes} ใบ` : "ไม่มีใบลดหนี้"));
  return el("section", { class: "card ti-sumcard" }, el("h3", { text: `สรุป · ${period}` }),
    el("p", { class: "small muted", text: "เลือกได้หลายลูกค้า — กดอีกครั้งเพื่อเอาออก" }), chips, tiles, tiByCustomer(s));
}

function tiByCustomer(s) {
  if (!s.customers.length) return el("p", { class: "muted", text: "ยังไม่มีใบในช่วงนี้" });
  const shown = s.customers.filter((c) => tiPicked(c.code));
  const max = Math.max(1, ...shown.map((c) => Math.abs(c.total)));
  const rows = shown.map((c) => el("tr", { class: "ti-crow" },
    el("td", {}, el("b", { text: c.name })),
    el("td", { class: "r", text: `${c.invoices}${c.credit_notes ? ` (−${c.credit_notes})` : ""}` }),
    el("td", { class: "r", text: c.kg ? tiB(c.kg, 0) : "–" }),
    el("td", { class: "r", text: tiB(c.amount) }), el("td", { class: "r", text: tiB(c.vat) }),
    el("td", { class: "r" }, el("b", { text: tiB(c.total) })),
    el("td", { class: "ti-barcell" }, el("div", { class: "ti-bar", style: `width:${Math.round(Math.abs(c.total) / max * 100)}%` }))));
  const t = { invoices: 0, kg: 0, amount: 0, vat: 0, total: 0 };
  shown.forEach((c) => Object.keys(t).forEach((k) => { t[k] += Number(c[k]) || 0; }));
  return el("div", {},
    el("div", { class: "lc-wrap" }, el("table", { class: "lc-table ti-sum" },
      el("thead", {}, el("tr", {}, ...["ลูกค้า", "ใบ", "น้ำหนัก (กก.)", "ก่อน VAT", "VAT 7%", "ยอดเงินสุทธิ", ""].map((h, i) => el("th", { class: i && i < 6 ? "r" : "", text: h })))),
      el("tbody", {}, ...rows),
      el("tfoot", {}, el("tr", {}, el("td", { text: "รวม" }), el("td", { class: "r", text: String(t.invoices) }), el("td", { class: "r", text: tiB(t.kg, 0) }),
        el("td", { class: "r", text: tiB(t.amount) }), el("td", { class: "r", text: tiB(t.vat) }), el("td", { class: "r" }, el("b", { text: tiB(t.total) })), el("td", {}))))),
    el("p", { class: "small muted", text: "ใบลดหนี้หักออกจากยอดของลูกค้าแล้ว" }));
}

// ------------------------------------------------------------------ the list
function tiList() {
  const d = ti_.data;
  const counts = {};
  d.rows.forEach((r) => { const k = r.customer_code || "?"; counts[k] = (counts[k] || 0) + 1; });
  const chip = (key, text) => el("button", { type: "button", class: `dd-chip${key === "all" ? (!ti_.sel.size ? " on" : "") : (ti_.sel.has(key) ? " on" : "")}`, onclick: () => tiToggle(key) },
    el("span", { text }), el("span", { class: "dd-count", text: String(key === "all" ? d.rows.length : counts[key] || 0) }));
  const chips = el("div", { class: "dd-chips" }, chip("all", "ทั้งหมด"),
    ...Object.keys(counts).sort((a, b) => (counts[b] - counts[a])).map((k) => chip(k, (tiCust(k) || {}).name || "ไม่ระบุลูกค้า")));
  const q = el("input", { type: "text", class: "ti-search", placeholder: "ค้นหาเลขที่", value: ti_.q,
    oninput: (e) => { ti_.q = e.target.value; const tb = $("tiRows"); if (tb) tb.replaceWith(tiRows()); } });
  return el("section", { class: "card" }, el("div", { class: "ti-listhead" }, el("h3", { text: "รายการใบกำกับภาษี / ใบลดหนี้" }), q), chips,
    el("div", { id: "tiPickBar" }, tiPickBar()),
    el("div", { class: "lc-wrap" }, el("table", { class: "lc-table ti-list" },
      el("thead", { id: "tiHead" }, tiHeadRow()),
      tiRows())));
}

// the list's order: newest first, or click a heading to sort by it (again = the other way) -- owner, 16 Nov 2026
const TI_SORT = { doc: (r) => r.doc_no, date: (r) => `${r.doc_date || `${r.month}-00`} ${r.doc_no}`, cust: (r) => (tiCust(r.customer_code) || {}).name || r.customer_name || "",
  kg: (r) => Number(r.kg) || 0, total: (r) => (r.kind === "credit_note" ? -1 : 1) * Number(r.total), printed: (r) => (r.printed_at ? 1 : 0) };
function tiHeadRow() {
  const cols = [["", null], ["เลขที่", "doc"], ["วันที่", "date"], ["ลูกค้า", "cust"], ["น้ำหนัก", "kg"], ["ราคา", null], ["ก่อน VAT", null], ["VAT", null],
    ["สุทธิ", "total"], ["พิมพ์แล้ว", "printed"], ["", null]];
  return el("tr", {}, ...cols.map(([h, key], i) => {
    const right = i >= 4 && i <= 8;
    if (!key) return el("th", { class: right ? "r" : "", text: h });
    const on = ti_.sort.key === key;
    return el("th", { class: `${right ? "r " : ""}ti-sortable${on ? " on" : ""}`, title: "กดเพื่อเรียง",
      onclick: () => { ti_.sort = on ? { key, dir: -ti_.sort.dir } : { key, dir: key === "cust" || key === "doc" ? 1 : -1 }; fill($("tiHead"), tiHeadRow()); tiRedrawList(); } },
      h, on ? (ti_.sort.dir < 0 ? " ▼" : " ▲") : "");
  }));
}

const tiPrintable = (r) => r.kind === "invoice" && r.doc_date && r.kg != null && r.price != null && ((ti_.data.templates || {})[r.customer_code] || {}).bill;
// a monthly customer's ใบวางบิล made from deliveries (หนองโดน, โรงหมู) has its own file: it gets the same box (owner, 25 Dec 2026)
const tiMonthlyDoc = (r) => r.kind === "invoice" && (ti_.data.monthly_ids || []).includes(r.id);
const tiCanPick = (r) => !!(tiMonthlyDoc(r) || tiPrintable(r));
// the files for the ticked rows: the bills of a per-bill customer in one file (a page each), each ใบวางบิล its own file
function tiPrintUrls(rows) {
  const bills = rows.filter((r) => !tiMonthlyDoc(r) && tiPrintable(r)), monthly = rows.filter(tiMonthlyDoc);
  return [...(bills.length ? [[`/api/tax-invoices/bills.xlsx?ids=${bills.map((r) => r.id).join(",")}`, "บิล"]] : []),
    ...monthly.map((r) => [`/api/tax-invoices/monthly/${r.id}/file.xlsx`, "ใบวางบิล"])];
}

// a ใบวางบิล whose customer also gets a one-line ใบเสร็จรับเงิน / ใบกำกับภาษี for the month (monthly_tax_<code>.xlsx: โรงหมู)
const tiHasTaxDoc = (r) => tiMonthlyDoc(r) && !!r.doc_date && !!((ti_.data.templates || {})[r.customer_code] || {}).tax;
const tiTaxUrl = (r) => `/api/tax-invoices/monthly/${r.id}/tax.xlsx`;
const tiTaxName = (r) => `ใบกำกับภาษี ${(tiCust(r.customer_code) || {}).name || ""} ${r.month}.xlsx`;

// the bar over the list: what is ticked to print, and the buttons (one Excel tab for all of them; the download ticks พิมพ์แล้ว)
function tiPickBar() {
  const rows = ti_.data.rows.filter((r) => ti_.pick.has(r.id));
  const codes = new Set(rows.map((r) => r.customer_code));
  const shown = ti_.data.rows.filter((r) => tiPicked(r.customer_code) && tiCanPick(r) && !r.printed_at);
  const pickUnprinted = el("button", { class: "btn", type: "button", text: `เลือกบิลที่ยังไม่พิมพ์ (${shown.length})`, disabled: !shown.length,
    onclick: () => { shown.forEach((r) => ti_.pick.add(r.id)); tiRedrawList(); } });
  if (!rows.length) return el("div", { class: "ti-pickbar" }, el("span", { class: "small muted", text: "ติ๊กช่องหน้าบิลเพื่อพิมพ์หลายใบในครั้งเดียว" }), pickUnprinted);
  const dl = el("button", { class: "btn primary", type: "button", text: `ดาวน์โหลดเพื่อพิมพ์ (${rows.length} ใบ)`, disabled: codes.size > 1,
    onclick: async () => {
      const name = (tiCust([...codes][0]) || {}).name || "";
      const ids = rows.map((r) => r.id);                     // downloaded = printed (owner, 17 Nov 2026)
      const monthly = rows.filter(tiMonthlyDoc);
      let ok = true, n = 0;
      for (const [url, what] of tiPrintUrls(rows)) {
        const file = what === "บิล" ? `บิล ${name} ${rows.length - monthly.length} ใบ.xlsx` : `ใบวางบิล ${name} ${monthly[n++].month}.xlsx`;
        ok = (await tbDownload(url, file, dl)) && ok;
      }
      if (ok) await tiSetPrinted(ids, true);
    } });
  const clear = el("button", { class: "btn", type: "button", text: "ไม่เลือก", onclick: () => { ti_.pick.clear(); tiRedrawList(); } });
  const withTax = rows.filter(tiHasTaxDoc);              // โรงหมู: the one-line ใบกำกับภาษี that goes with each ticked ใบวางบิล (owner, 1 Jan 2027)
  const dlTax = withTax.length ? el("button", { class: "btn", type: "button", text: `ดาวน์โหลดใบกำกับภาษี (${withTax.length} ใบ)`,
    onclick: async () => { for (const r of withTax) await tbDownload(tiTaxUrl(r), tiTaxName(r), dlTax); } }) : null;
  return el("div", { class: "ti-pickbar" }, el("b", { text: `เลือก ${rows.length} ใบ` }),
    codes.size > 1 ? el("span", { class: "ti-bad small", text: "เลือกได้ทีละลูกค้า" }) : null, dl, dlTax, clear, pickUnprinted);
}

function tiRedrawList() {
  const tb = $("tiRows"); if (tb) tb.replaceWith(tiRows());
  const bar = $("tiPickBar"); if (bar) fill(bar, tiPickBar());
}

async function tiSetPrinted(ids, printed) {
  try {
    const res = await api("/api/tax-invoices/printed", jsonOpts("POST", { ids, printed }));
    ti_.data.rows.forEach((r) => { if (ids.includes(r.id)) r.printed_at = res.printed_at; });
    if (printed) ids.forEach((i) => ti_.pick.delete(i));
    tiRedrawList();
  } catch (err) { showErr("tiError", err.message); }
}

function tiRows() {
  const q = ti_.q.trim().toLowerCase();
  const all = ti_.data.rows.filter((r) => tiPicked(r.customer_code)
    && (!q || r.doc_no.toLowerCase().includes(q) || (r.note || "").toLowerCase().includes(q) || (r.ticket_no || "").toLowerCase().includes(q)));
  const val = TI_SORT[ti_.sort.key] || TI_SORT.date;
  all.sort((a, b) => { const x = val(a), y = val(b); return (x < y ? -1 : x > y ? 1 : 0) * ti_.sort.dir || (a.doc_no < b.doc_no ? 1 : -1); });
  const LIMIT = 600, rows = all.slice(0, LIMIT);
  const body = el("tbody", { id: "tiRows" });
  rows.forEach((r) => {
    body.append(ti_.editing === r.id ? tiEditRow(r) : tiRow(r));
    if (tiMonthlyDoc(r) && ti_.open.has(r.id)) body.append(tiLinesRow(r));
  });
  if (all.length > LIMIT) body.append(el("tr", {}, el("td", { colspan: "11", class: "muted small", text: `แสดง ${LIMIT} จาก ${all.length} ใบ — เลือกลูกค้าหรือค้นหาเลขที่เพื่อให้แคบลง` })));
  if (!rows.length) body.append(el("tr", {}, el("td", { colspan: "11", class: "muted", text: "ไม่มีรายการ" })));
  return body;
}

// CP ซิลเลอร์ has two items (200 / 100 ก้อน, owner 19 Nov 2026): the list shows which, the edit row can change it
const tiItems = (code) => ((tiCust(code) || {}).items || []);
const tiItemShort = (t) => { const m = String(t || "").match(/(\d+)\s*ก้อน/); return m ? `${m[1]} ก้อน` : String(t || "").replace(/\s*\(.*\)$/, ""); };

const tiCnBills = (r) => (r.kind === "credit_note" ? ti_.data.rows.filter((x) => x.cn_id === r.id).length : 0);   // made from bills (taxcn.js)

function tiRow(r) {
  const cn = r.kind === "credit_note", sign = cn ? -1 : 1;
  const onCn = r.cn_id ? ti_.data.rows.find((x) => x.id === r.cn_id) : null, nBills = tiCnBills(r);
  return el("tr", { class: cn ? "ti-cn" : "" },
    el("td", {}, tiCanPick(r) ? el("input", { type: "checkbox", checked: ti_.pick.has(r.id), title: tiMonthlyDoc(r) ? "เลือกเพื่อพิมพ์ใบวางบิล" : "เลือกเพื่อพิมพ์",
      onchange: (e) => { if (e.target.checked) ti_.pick.add(r.id); else ti_.pick.delete(r.id); const bar = $("tiPickBar"); if (bar) fill(bar, tiPickBar()); } }) : null),
    el("td", { class: "nowrap" }, cn ? el("span", { class: "badge", text: "ใบลดหนี้" }) : null, ` ${r.doc_no}`,
      r.cn_id && r.weighed_kg != null ? el("span", { class: "ti-cntag", title: onCn ? `อยู่ในใบลดหนี้ ${onCn.doc_no}` : "อยู่ในใบลดหนี้",
        text: `ลดหนี้ −${tiB(Number(r.kg) - Number(r.weighed_kg), 0)} กก.${onCn ? ` · ${onCn.doc_no}` : ""}` }) : null),
    el("td", { class: "nowrap", text: tiDMY(r.doc_date) }),
    el("td", { class: tiMonthlyDoc(r) ? "ti-custcell" : "nowrap" }, el("span", { class: "ti-nw", text: (tiCust(r.customer_code) || {}).name || r.customer_name || "–" }),
      tiItems(r.customer_code).length > 1 && r.item ? el("span", { class: "small muted", text: ` · ${tiItemShort(r.item)}` }) : null,
      nBills ? el("span", { class: "small", text: ` · ${nBills} บิล` }) : null,
      // a ใบวางบิล opens to its deliveries (in this column, and free to drop under the name: the list has no width to spare below 1920)
      tiMonthlyDoc(r) ? el("button", { class: `btn small ti-linesbtn${ti_.open.has(r.id) ? " on" : ""}`, type: "button", "aria-expanded": ti_.open.has(r.id) ? "true" : "false",
        title: "ดู / แก้ไขรายการส่งของทีละบรรทัด", text: `${ti_.open.has(r.id) ? "▾" : "▸"} ${tiLineCount(r)} รายการ`, onclick: () => tiToggleLines(r.id) }) : null),
    el("td", { class: "r", text: r.kg != null ? tiB(r.kg, 0) : "–" }),
    el("td", { class: "r", text: r.price != null ? String(Number(r.price)) : "–" }),
    el("td", { class: "r", text: tiB(sign * r.amount) }), el("td", { class: "r", text: tiB(sign * r.vat) }),
    el("td", { class: "r" }, el("b", { text: tiB(sign * r.total) })),
    el("td", { class: "ti-printed" }, r.kind === "invoice" ? el("input", { type: "checkbox", checked: !!r.printed_at, title: r.printed_at ? `พิมพ์แล้ว ${tiDMY(r.printed_at.slice(0, 10))}` : "ยังไม่พิมพ์",
      onchange: (e) => tiSetPrinted([r.id], e.target.checked) }) : null),
    el("td", {}, el("button", { class: "btn small", type: "button", text: "แก้ไข", onclick: () => { ti_.editing = r.id; $("tiRows").replaceWith(tiRows()); } })));
}

function tiEditRow(r) {
  const inp = (v, attrs = {}) => el("input", { type: "text", value: v == null ? "" : String(v), autocomplete: "off", ...attrs });
  const no = inp(r.doc_no), date = el("input", { type: "date", value: r.doc_date || "" });
  const cust = el("select", {}, el("option", { value: "", text: "— ไม่ระบุ —" }),
    ...ti_.data.customers.map((c) => el("option", { value: c.code, text: c.name, selected: c.code === r.customer_code })));
  const kg = inp(r.kg, { inputmode: "decimal" }), price = inp(r.price == null ? "" : Number(r.price), { inputmode: "decimal" });
  const amount = inp(r.amount, { inputmode: "decimal", title: "ยอดก่อน VAT — ใช้เมื่อไม่มีน้ำหนัก (ซันฟู้ด / ใบลดหนี้)" });
  const f = (label, node, cls = "") => el("label", { class: `ti-f ${cls}` }, el("span", { class: "small muted", text: label }), node);
  const itemBox = el("span", { class: "ti-editslot" }), amountBox = f("ก่อน VAT (ซันฟู้ด / ใบลดหนี้)", amount);
  let item = null;
  const drawItem = () => {                                 // a dropdown only for a customer with more than one item
    const list = tiItems(cust.value);
    item = list.length > 1 ? el("select", { "aria-label": "รายการ" }, ...list.map((t) => el("option", { value: t, text: tiItemShort(t), selected: t === r.item }))) : null;
    fill(itemBox, item ? f("รายการ", item) : null);
    const c = ti_.data.customers.find((x) => x.code === cust.value);
    amountBox.hidden = !((c && c.mode === "total") || r.kind === "credit_note");     // the amount is typed only where there is no weight
  };
  cust.addEventListener("change", drawItem);
  drawItem();
  const save = async () => {
    showErr("tiError", "");
    const c = ti_.data.customers.find((x) => x.code === cust.value);
    const byAmount = (c && c.mode === "total") || (r.kind === "credit_note" && tiNum(kg.value) == null);
    const body = { doc_no: no.value, doc_date: date.value || null, month: r.month, customer_code: cust.value || null, kg: kg.value, price: price.value,
                   amount: byAmount ? amount.value : null, ...(item ? { item: item.value } : {}) };
    try { await api(`/api/tax-invoices/${r.id}`, jsonOpts("PUT", body)); ti_.editing = null; await tiReload(); }
    catch (err) { showErr("tiError", `บันทึกไม่สำเร็จ: ${err.message}`); }
  };
  const made = tiCnBills(r) > 0;                           // a ใบลดหนี้ made from its bills: its sums are theirs, only the number and date are typed
  const monthly = tiMonthlyDoc(r);                         // a ใบวางบิล made from deliveries: the same -- its lines are edited under it
  const del = async () => {
    if (!confirm(made ? `ยกเลิกใบลดหนี้ ${r.doc_no}? บิลในใบจะกลับมาแก้น้ำหนักจริงได้ แล้วออกใบลดหนี้ใหม่ได้`
      : monthly ? `ยกเลิกใบวางบิล ${r.doc_no}? รายการส่งของจะกลับมาเป็นยังไม่วางบิล` : `ลบ ${r.doc_no}?`)) return;
    try { await api(`/api/tax-invoices/${r.id}`, { method: "DELETE" }); ti_.editing = null; await tiReload(); }
    catch (err) { showErr("tiError", `ลบไม่สำเร็จ: ${err.message}`); }
  };
  // owner, 19 Nov 2026: one full-width strip with labelled boxes, not boxes squeezed into the list's columns
  return el("tr", { class: "ti-editrow", onkeydown: (e) => { if (e.key === "Enter") { e.preventDefault(); save(); } if (e.key === "Escape") { ti_.editing = null; $("tiRows").replaceWith(tiRows()); } } },
    el("td", { colspan: "11" }, el("div", { class: "ti-editbox" },
      f("เลขที่", no, "ti-wide"), f("วันที่", date),
      ...(made ? [el("span", { class: "small muted", text: `ยอดมาจากบิล ${tiCnBills(r)} ใบที่น้ำหนักขาด — แก้น้ำหนักจริงที่โหมด ใบลดหนี้ ด้านบน` })]
        : monthly ? [el("span", { class: "small muted", text: `ยอดมาจากรายการส่งของ ${tiLineCount(r)} รายการ — กด “${tiLineCount(r)} รายการ” ข้างชื่อลูกค้าเพื่อแก้ทีละบรรทัด` })]
        : [f("ลูกค้า", cust, "ti-wide"), itemBox, f("น้ำหนัก (กก.)", kg), f("ราคา", price), amountBox]),
      el("div", { class: "ti-editbtns" },
        el("button", { class: "btn primary", type: "button", text: "บันทึก", onclick: save }),
        el("button", { class: "btn", type: "button", text: "ยกเลิก", onclick: () => { ti_.editing = null; $("tiRows").replaceWith(tiRows()); } }),
        el("button", { class: "btn danger", type: "button", text: made ? "ยกเลิกใบลดหนี้" : monthly ? "ยกเลิกใบวางบิล" : "ลบ", onclick: del })))),
  );
}

// ------------------------------------------------------------------ a ใบวางบิล's lines, under its row (owner, 1 Jan 2027)
// December's โรงหมู bill was one row in the list: 27 deliveries behind it that could not be seen or fixed there. The row opens ("▸ 27 รายการ"):
// the deliveries on it, each with its own แก้ไข (as every CP ซิลเลอร์ bill has) -- pressed first, then the boxes. The line stays on the same
// ใบวางบิล; the bill's kg and money follow, and its พิมพ์แล้ว is cleared (the printed paper no longer matches).
const tiLineCount = (r) => (ti_.lines[r.id] ? ti_.lines[r.id].length : (ti_.data.monthly_lines || {})[r.id] || 0);

async function tiLoadLines(id) {
  try { ti_.lines[id] = (await api(`/api/tax-invoices/monthly/${id}/lines`)).lines; }
  catch (err) { showErr("tiError", `โหลดรายการส่งของไม่สำเร็จ: ${err.message}`); ti_.open.delete(id); }
  tiRedrawList();
}

function tiToggleLines(id) {
  if (ti_.open.has(id)) { ti_.open.delete(id); if (ti_.lineEdit && (ti_.lines[id] || []).some((l) => l.id === ti_.lineEdit)) ti_.lineEdit = null; }
  else { ti_.open.add(id); tiLoadLines(id); }
  tiRedrawList();
}

// after a line changed: the bill's new sums into the list (and the summary, the ออกบิล box and the ใบลดหนี้ box, which read the same rows)
async function tiLinesSaved(res) {
  ti_.lines[res.invoice.id] = res.lines;
  ti_.lineEdit = null;
  await tiReload();
  if (typeof tbMonthlyRefresh === "function") tbMonthlyRefresh();
}

function tiLinesRow(r) {
  const lines = ti_.lines[r.id];
  const c = tiCust(r.customer_code) || {};
  if (!lines) return el("tr", { class: "ti-linesrow" }, el("td", { colspan: "11", class: "muted small", text: "กำลังโหลดรายการส่งของ…" }));
  const dlBill = el("button", { class: "btn small", type: "button", text: "ดาวน์โหลดใบวางบิล",
    onclick: async () => { if (await tbDownload(`/api/tax-invoices/monthly/${r.id}/file.xlsx`, `ใบวางบิล ${c.name || ""} ${r.month}.xlsx`, dlBill)) tiSetPrinted([r.id], true); } });
  const dlTax = tiHasTaxDoc(r) ? el("button", { class: "btn small", type: "button", text: "ดาวน์โหลดใบกำกับภาษี", onclick: () => tbDownload(tiTaxUrl(r), tiTaxName(r), dlTax) }) : null;
  const sum = (k) => lines.reduce((a, l) => a + (Number(l[k]) || 0), 0);
  const head = ["", "วันที่ส่ง", "เลขที่บิลส่งของ", "รายการ", "กระสอบ", "น้ำหนัก", "ราคา", "จำนวนเงิน", ""];
  const body = el("tbody", {});
  lines.forEach((l, i) => body.append(ti_.lineEdit === l.id ? tiLineEdit(r, l, c, lines.length) : el("tr", {},
    el("td", { class: "muted small", text: String(i + 1) }), el("td", { class: "nowrap", text: tiDMY(l.day) }), el("td", { class: "nowrap", text: l.note_no || "–" }),
    el("td", { text: l.item || "" }), el("td", { class: "r", text: l.bags != null ? tiB(l.bags, 0) : "–" }), el("td", { class: "r", text: tiB(l.kg, 0) }),
    el("td", { class: "r", text: String(Number(l.price)) }), el("td", { class: "r", text: tiB(l.amount) }),
    el("td", { class: "r" }, el("button", { class: "btn small", type: "button", text: "แก้ไข", onclick: () => { ti_.lineEdit = l.id; tiRedrawList(); } })))));
  // the whole width of the list (owner, 1 Jan 2027: the panel sat in a 1,180 px column on his 2560 screen)
  return el("tr", { class: "ti-linesrow" }, el("td", { colspan: "11" }, el("div", { class: "ti-lines" },
    el("div", { class: "ti-lineshead" }, el("b", { text: `รายการส่งของในใบวางบิล ${r.doc_no} — ${lines.length} รายการ` }), el("span", { class: "ti-linesbtns" }, dlBill, dlTax)),
    el("table", { class: "lc-table ti-list ti-linetable" },
      el("thead", {}, el("tr", {}, ...head.map((h, i) => el("th", { class: i >= 4 && i <= 7 ? "r" : "", text: h })))),
      body,
      el("tfoot", {}, el("tr", {}, el("td", {}), el("td", { colspan: "3", text: "รวม" }), el("td", { class: "r", text: lines.some((l) => l.bags != null) ? tiB(sum("bags"), 0) : "" }),
        el("td", { class: "r", text: tiB(sum("kg"), 0) }), el("td", {}), el("td", { class: "r" }, el("b", { text: tiB(sum("amount")) })), el("td", {})))))));
}

// one line's boxes (after แก้ไข): Enter saves, Esc leaves. กระสอบ x kg-per-bag gives the kg where the customer is billed by the bag (โรงหมู).
function tiLineEdit(r, l, c, count) {
  const byBags = c.entry === "bags" && c.kg_per_bag;
  const inp = (v, attrs = {}) => el("input", { type: "text", value: v == null ? "" : String(Number(v)), autocomplete: "off", inputmode: "decimal", ...attrs });
  const f = (label, node, cls = "") => el("label", { class: `ti-f ${cls}` }, el("span", { class: "small muted", text: label }), node);
  const day = el("input", { type: "date", value: l.day || "" });
  const note = el("input", { type: "text", value: l.note_no || "", autocomplete: "off" });
  const bags = inp(l.bags), kg = inp(l.kg, { readOnly: !!byBags }), price = inp(l.price);
  const info = el("span", { class: "small muted ti-lineinfo" });
  const refresh = () => {
    if (byBags) { const b = tiNum(bags.value); kg.value = b == null ? "" : String(b * Number(c.kg_per_bag)); }
    const k = tiNum(kg.value), p = tiNum(price.value);
    info.textContent = k != null && p != null ? `${tiB(k, 0)} กก. x ${p} = ${tiB(tiRound(k * p))} บาท` : "";
  };
  [bags, kg, price].forEach((n) => n.addEventListener("input", refresh));
  refresh();
  const close = () => { ti_.lineEdit = null; tiRedrawList(); };
  const save = async () => {
    showErr("tiError", "");
    try { await tiLinesSaved(await api(`/api/tax-invoices/monthly/lines/${l.id}`, jsonOpts("PUT", { day: day.value, note_no: note.value, bags: bags.value, kg: kg.value, price: price.value }))); }
    catch (err) { showErr("tiError", `บันทึกไม่สำเร็จ: ${err.message}`); }
  };
  const del = async () => {
    if (!confirm(`ลบรายการส่งของ ${tiDMY(l.day)} ${l.note_no || ""} ออกจากใบวางบิล ${r.doc_no}?`)) return;
    showErr("tiError", "");
    try { await tiLinesSaved(await api(`/api/tax-invoices/monthly/lines/${l.id}`, { method: "DELETE" })); }
    catch (err) { showErr("tiError", `ลบไม่สำเร็จ: ${err.message}`); }
  };
  return el("tr", { class: "ti-editrow", onkeydown: (e) => { if (e.key === "Enter") { e.preventDefault(); save(); } if (e.key === "Escape") close(); } },
    el("td", { colspan: "9" }, el("div", { class: "ti-editbox ti-linebox" },
      f("วันที่ส่ง", day), f("เลขที่บิลส่งของ", note), f("จำนวนกระสอบ", bags), f(byBags ? "น้ำหนัก (กก.) — คิดให้" : "น้ำหนัก (กก.)", kg), f("ราคา", price), info,
      el("div", { class: "ti-editbtns" },
        el("button", { class: "btn primary", type: "button", text: "บันทึก", onclick: save }),
        el("button", { class: "btn", type: "button", text: "ยกเลิก", onclick: close }),
        count > 1 ? el("button", { class: "btn danger", type: "button", text: "ลบ", onclick: del }) : null))));
}

// ------------------------------------------------------------------ customers and prices
function tiSetup() {
  const d = ti_.data;
  const head = el("button", { class: "btn small", type: "button", text: ti_.showSetup ? "ซ่อน" : "ดู / แก้ไข", onclick: () => { ti_.showSetup = !ti_.showSetup; tiRender(true); } });
  const card = el("section", { class: "card" }, el("div", { class: "ti-listhead" }, el("h3", { text: "ลูกค้าและราคา" }), head),
    el("p", { class: "small muted", text: "รหัสลูกค้า = เลข 2 หลักหลังปีในเลขที่ (SRI-2569-07… = 07) · เลขที่ที่มี 5 หลักหลังปี = CP ซิลเลอร์ · ราคาใหม่ใช้ตั้งแต่วันที่ที่ใส่" }));
  if (!ti_.showSetup) return card;
  const rows = d.customers.map((c) => {
    const hist = d.prices.filter((p) => p.code === c.code).slice().reverse();
    return el("tr", {},
      el("td", { class: "nowrap", text: c.code === "P" ? "5 หลัก" : c.code }), el("td", {}, el("b", { text: c.name })),
      el("td", { text: c.mode === "total" ? "ยอดรวม" : `ต่อ ${c.unit}` }),
      el("td", {}, ...hist.map((p) => el("div", { class: "small ti-price" }, el("b", { text: String(Number(p.price)) }), ` ตั้งแต่ ${tiDMY(p.from_date)} `,
        el("button", { class: "linkbtn small", type: "button", text: "ลบ", onclick: async () => {
          if (!confirm(`ลบราคา ${Number(p.price)} ของ ${c.name}?`)) return;
          try { await api(`/api/tax-invoices-setup/prices/${p.id}`, { method: "DELETE" }); await tiReload(); } catch (err) { showErr("tiError", err.message); } } }))),
        c.mode === "total" ? el("span", { class: "small muted", text: "ไม่ใช้ราคา" }) : null));
  });
  const pc = el("select", {}, ...d.customers.filter((c) => c.mode !== "total").map((c) => el("option", { value: c.code, text: c.name })));
  const pp = el("input", { type: "text", inputmode: "decimal", placeholder: "0.51", class: "ti-small" });
  const pf = el("input", { type: "date", value: `${d.month}-01` });
  const addPrice = el("div", { class: "ti-addrow" }, el("b", { class: "small", text: "ราคาใหม่: " }), pc, pp, el("span", { class: "small muted", text: "ตั้งแต่" }), pf,
    el("button", { class: "btn small primary", type: "button", text: "เพิ่มราคา", onclick: async () => {
      try { await api("/api/tax-invoices-setup/prices", jsonOpts("POST", { code: pc.value, price: pp.value, from_date: pf.value })); await tiReload(); }
      catch (err) { showErr("tiError", err.message); } } }));
  const cc = el("input", { type: "text", placeholder: "รหัส เช่น 15", class: "ti-small" }), cn = el("input", { type: "text", placeholder: "ชื่อลูกค้า" });
  const cm = el("select", {}, el("option", { value: "kg", text: "คิดตามน้ำหนัก" }), el("option", { value: "total", text: "ใส่ยอดรวม" }));
  const addCust = el("div", { class: "ti-addrow" }, el("b", { class: "small", text: "ลูกค้าใหม่ / แก้ชื่อ: " }), cc, cn, cm,
    el("button", { class: "btn small primary", type: "button", text: "บันทึกลูกค้า", onclick: async () => {
      try { await api("/api/tax-invoices-setup/customers", jsonOpts("POST", { code: cc.value, name: cn.value, mode: cm.value })); await tiReload(); }
      catch (err) { showErr("tiError", err.message); } } }));
  card.append(el("div", { class: "lc-wrap" }, el("table", { class: "lc-table" },
    el("thead", {}, el("tr", {}, ...["รหัส", "ลูกค้า", "คิดเงิน", "ราคา (ล่าสุดก่อน)"].map((h) => el("th", { text: h })))), el("tbody", {}, ...rows))), addPrice, addCust);
  return card;
}

// ------------------------------------------------------------------ the log of changes (the owner's alone; owner, 1 Jan 2027)
// December's โรงหมู bill was cancelled and made again twice in an afternoon and a line deleted: nothing said who, or the old values. The
// server now keeps every change on this page (app/tax_invoices.py _log); this card lists those of the months in view, newest first.
const TI_LOG_ACT = { line_add: "เพิ่มรายการส่งของ", line_edit: "แก้รายการส่งของ", line_delete: "ลบรายการส่งของ", bill_make: "ออกใบวางบิล", bill_cancel: "ยกเลิกใบวางบิล",
  doc_add: "เพิ่มใบ", doc_edit: "แก้ใบ", doc_delete: "ลบใบ", cn_make: "ออกใบลดหนี้", cn_cancel: "ยกเลิกใบลดหนี้", price_add: "เพิ่มราคา", price_delete: "ลบราคา" };
const TI_LOG_GONE = new Set(["line_delete", "bill_cancel", "doc_delete", "cn_cancel", "price_delete"]);
const TI_LOG_F = { day: "วันที่ส่ง", note_no: "เลขที่บิลส่งของ", item: "รายการ", bags: "กระสอบ", kg: "น้ำหนัก", price: "ราคา", amount: "ก่อน VAT", vat: "VAT", total: "สุทธิ",
  doc_no: "เลขที่", doc_date: "วันที่", month: "เดือน", customer_code: "ลูกค้า", note: "หมายเหตุ", weighed_kg: "น้ำหนักจริง", delivery_note: "เลขที่บิลส่งของ",
  lines: "รายการส่งของ", bills: "บิล", from_date: "ตั้งแต่" };
// what a made / deleted thing shows of itself (an edit shows every value that changed)
const TI_LOG_SHOW = { line: ["bags", "kg", "price", "amount"], doc: ["lines", "bills", "kg", "amount", "total"], price: ["price", "from_date"] };

function tiLogVal(k, v) {
  if (v == null || v === "") return "–";
  if (["amount", "vat", "total"].includes(k)) return tiB(v);
  if (["kg", "bags", "weighed_kg"].includes(k)) return tiB(v, Number(v) % 1 ? 2 : 0);
  if (k === "price") return String(Number(v));
  if (["day", "doc_date", "from_date"].includes(k)) return tiDMY(String(v));
  if (k === "customer_code") return (tiCust(v) || {}).name || String(v);
  return String(v);
}

function tiLogTime(iso) {                                  // Bangkok time, whatever zone the computer's clock is in
  const d = new Date(new Date(iso).getTime() + 7 * 3600 * 1000), p = (n) => String(n).padStart(2, "0");
  return `${p(d.getUTCDate())}/${p(d.getUTCMonth() + 1)}/${d.getUTCFullYear() + 543} ${p(d.getUTCHours())}:${p(d.getUTCMinutes())}`;
}

// "กระสอบ 600 → 500 · น้ำหนัก 12,000 → 10,000" for an edit; what the thing was (or is) for a delete / a new one
function tiLogDetail(r) {
  const kind = r.action.split("_")[0] === "line" ? "line" : r.action.split("_")[0] === "price" ? "price" : "doc";
  if (r.action.endsWith("_edit")) {
    const keys = [...new Set([...Object.keys(r.old || {}), ...Object.keys(r.new || {})])];
    return keys.map((k) => `${TI_LOG_F[k] || k} ${tiLogVal(k, (r.old || {})[k])} → ${tiLogVal(k, (r.new || {})[k])}`).join(" · ");
  }
  const v = r.old || r.new || {};
  return TI_LOG_SHOW[kind].filter((k) => v[k] != null).map((k) => `${TI_LOG_F[k] || k} ${tiLogVal(k, v[k])}`).join(" · ");
}

const tiLogWhat = (r) => [r.doc_no, r.line_day ? tiDMY(r.line_day) : null, r.line_note].filter(Boolean).join(" · ") || "–";

async function tiLogLoad() {
  try { ti_.log = await api(`/api/tax-invoices/log?month=${ti_.month}${ti_.to && ti_.to !== ti_.month ? `&to=${ti_.to}` : ""}`); }
  catch (err) { ti_.log = { rows: [], error: err.message }; }
  const card = document.getElementById("tiLogCard"); if (card) card.replaceWith(tiLog());
}

function tiLog() {
  if (typeof state === "undefined" || !state.me || state.me.role !== "owner") return null;
  const head = el("button", { class: "btn small", type: "button", text: ti_.showLog ? "ซ่อน" : "ดู",
    onclick: () => { ti_.showLog = !ti_.showLog; document.getElementById("tiLogCard").replaceWith(tiLog()); if (ti_.showLog) tiLogLoad(); } });
  const card = el("section", { class: "card", id: "tiLogCard" }, el("div", { class: "ti-listhead" }, el("h3", { text: "ประวัติการแก้ไข" }), head),
    el("p", { class: "small muted", text: "ใครเพิ่ม แก้ ลบ ยกเลิก หรือออกใบใหม่ พร้อมค่าเดิม · เจ้าของเห็นคนเดียว · ล่าสุดอยู่บน · เริ่มบันทึก 01/01/2570" }));
  if (!ti_.showLog) return card;
  const log = ti_.log;
  if (!log) { card.append(el("p", { class: "muted small", text: "กำลังโหลด…" })); return card; }
  if (log.error) { card.append(el("p", { class: "ti-bad", text: `โหลดไม่สำเร็จ: ${log.error}` })); return card; }
  if (!log.rows.length) { card.append(el("p", { class: "muted", text: "ยังไม่มีการแก้ไขของเอกสารในช่วงนี้" })); return card; }
  card.append(el("div", { class: "lc-wrap" }, el("table", { class: "lc-table ti-list ti-logtable" },
    el("thead", {}, el("tr", {}, ...["เวลา", "ผู้ทำ", "ทำอะไร", "ลูกค้า", "เอกสาร / รายการ", "ค่าเดิม → ค่าใหม่"].map((h) => el("th", { text: h })))),
    el("tbody", {}, ...log.rows.map((r) => el("tr", {},
      el("td", { class: "nowrap", text: tiLogTime(r.at) }), el("td", { class: "nowrap", text: r.who || "–" }),
      el("td", { class: "nowrap" }, el("span", { class: TI_LOG_GONE.has(r.action) ? "ti-bad" : "", text: TI_LOG_ACT[r.action] || r.action })),
      el("td", { class: "nowrap", text: (tiCust(r.customer_code) || {}).name || r.customer_code || "–" }),
      el("td", { class: "nowrap", text: tiLogWhat(r) }), el("td", { text: tiLogDetail(r) })))))));
  if (log.rows.length >= (log.limit || 500)) card.append(el("p", { class: "small muted", text: `แสดง ${log.rows.length} รายการล่าสุด` }));
  return card;
}
