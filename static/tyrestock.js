"use strict";

// รถ › ยางสำรอง (#tyre-stock): the spare-wheel store -- app/tyre_store.py. COUNTED, not numbered, per line = size + the truck model the
// wheel goes on (D-Max / Revo / NLR / D-Max #21 เพลาลอย: the rims differ; owner 18 Dec 2026), in two states:
//   พร้อมใช้       a tyre on a rim, can go on a truck (dots = wheels on hand, red outline = missing to the minimum)
//   รอใส่ยางใหม่   a rim whose tyre is finished, waiting for the shop to put a new one on; a tyre bill (บิลซื้อของ › ยางสำรอง, โชคพัฒนา
//                  "เอาล้อมา") moves it back to พร้อมใช้: บิลยางรอเข้าสต็อก suggests each line from the size on the bill, the owner saves it.
// Wheels go in and out mostly from the truck pages (งานยาง / บันทึกเปลี่ยนยาง); here: bills, buy / throw away, รอใส่ยางใหม่, count, minimums.

const tst = { data: null, diffs: null };

async function openTyreStock() {
  showView("tyreStock");
  showErr("tstError", "");
  await loadTyreStock();
}

async function loadTyreStock() {
  try {
    tst.data = await api("/api/tyre-stock");
  } catch (err) {
    showErr("tstError", `โหลดยางสำรองไม่สำเร็จ: ${err.message}`);
    return;
  }
  renderTyreStock();
}

const tstLine = (l) => `${l.size} ${l.fit || "ไม่ระบุรุ่น"}`;

function tstDots(n, min) {
  const shown = Math.max(0, Math.min(n, 12));
  const missing = Math.max(0, Math.min(min - n, 12 - shown));
  return el("span", { class: "tst-dots", "aria-hidden": "true" },
    ...Array.from({ length: shown }, () => el("i", { class: "tst-dot" })),
    ...Array.from({ length: missing }, () => el("i", { class: "tst-dot missing" })),
    n > 12 ? el("span", { class: "muted small", text: ` +${n - 12}` }) : null);
}

function renderTyreStock() {
  const d = tst.data;
  if (!d.ready) { fill($("tstBody"), el("p", { class: "muted", text: "ยังใช้ไม่ได้ — ต้องรันไฟล์ schema_v40.sql และ schema_v126.sql ใน Supabase ก่อน" })); return; }
  const t = d.totals;
  const low = d.lines.filter((l) => l.low);
  const kpi = (label, value, unit, sub, cls = "") => el("div", { class: `tst-kpi ${cls}` }, el("div", { class: "tst-kpi-l", text: label }),
    el("div", { class: "tst-kpi-n" }, el("span", { text: value }), unit ? el("span", { class: "small", text: ` ${unit}` }) : null), el("div", { class: "small tst-kpi-s", text: sub }));
  const fitsNames = [...new Set(d.lines.filter((l) => l.on_hand > 0).map((l) => l.fit).filter(Boolean))];
  fill($("tstBody"),
    low.length ? el("div", { class: "warnings" }, el("strong", { text: "ยางสำรองต่ำกว่าขั้นต่ำ" }),
      el("ul", {}, ...low.map((l) => el("li", { text: `${tstLine(l)}: เหลือ ${l.on_hand} (ขั้นต่ำ ${l.min})` })))) : null,
    tst.diffs && tst.diffs.length ? el("div", { class: "warnings" }, el("strong", { text: "ผลการนับไม่ตรงกับระบบ — ระบบปรับตามที่นับแล้ว" }),
      el("ul", {}, ...tst.diffs.map((x) => el("li", { text: x.diff < 0 ? `${x.size} ${x.fit}: หายไป ${-x.diff} เส้น (ระบบมี ${x.expected} นับได้ ${x.counted}) — ไปอยู่รถคันไหน? ถามช่างเอ๋ / บัญชี` : `${x.size} ${x.fit}: เกินมา ${x.diff} เส้น (ระบบมี ${x.expected} นับได้ ${x.counted})` })))) : null,
    el("div", { class: "tst-bar" }, el("span", { class: "grow" }),
      el("button", { class: "btn", type: "button", text: "+ ซื้อเข้า / ทิ้ง", onclick: tstMove }),
      el("button", { class: "btn", type: "button", text: "+ ส่งรอใส่ยางใหม่", onclick: () => tstRedo() }),
      el("button", { class: "btn primary", type: "button", text: "นับยางจริง", onclick: tstCount })),
    el("div", { class: "tst-kpis" },
      kpi("พร้อมใช้", String(t.ready), "เส้น", fitsNames.length ? fitsNames.join(" / ") : "ยังไม่มี", "good"),
      kpi("รอใส่ยางใหม่", String(t.redo), "กระทะ", t.redo ? "รอบิลยาง" : "ไม่มี", t.redo ? "amber" : ""),
      kpi("ต่ำกว่าขั้นต่ำ", String(t.low), "", t.no_min ? `ยังไม่ได้ตั้งขั้นต่ำ ${t.no_min} รายการ` : "ตั้งครบแล้ว", t.low ? "bad" : ""),
      kpi("นับจริงล่าสุด", d.last_count ? beDate(d.last_count) : "ยังไม่เคยนับ", "", "")),
    el("div", { class: "tst-cols" },
      el("div", {}, tstReadyCard(d)),
      el("div", {}, d.bill_lines.length ? tstBillCard(d) : null, tstRedoCard(d), tstMovesCard(d))),
    tstLists(d));
}

function tstLists(d) {
  return el("div", { hidden: true },
    el("datalist", { id: "tstSizes" }, ...d.sizes.map((s) => el("option", { value: s }))),
    el("datalist", { id: "tstFits" }, ...d.fits.map((f) => el("option", { value: f }))));
}

function tstReadyCard(d) {
  const sizes = [...new Set(d.lines.map((l) => l.size))];
  return el("div", { class: "card tst-card" },
    el("h3", { text: "พร้อมใช้" }), el("p", { class: "muted small", text: "แยกตามรุ่นรถ เพราะกระทะต่างกัน — ใส่ได้เฉพาะรถที่ระบุ" }),
    sizes.length ? el("div", {}, ...sizes.map((size) => {
      const lines = d.lines.filter((l) => l.size === size);
      const total = lines.reduce((a, l) => a + l.on_hand, 0), redo = lines.reduce((a, l) => a + l.redo, 0);
      const axle = lines.every((l) => l.axle === "front") ? "ล้อหน้า" : lines.every((l) => l.axle === "rear") ? "ล้อหลัง" : "";
      return el("div", { class: "tst-size" },
        el("div", { class: "tst-size-h" }, el("strong", { text: size }), el("span", { class: "muted small", text: [axle, `รวม ${total}`, redo ? `รอใส่ยางใหม่อีก ${redo}` : ""].filter(Boolean).join(" · ") })),
        ...lines.map((l) => el("div", { class: `tst-line${l.low ? " low" : ""}${!l.on_hand ? " zero" : ""}` },
          el("span", { class: "tst-fit", text: l.fit || "ไม่ระบุรุ่น" }),
          el("strong", { class: "tst-n", text: String(l.on_hand) }),
          tstDots(l.on_hand, l.min),
          el("span", { class: "tst-fits small", text: l.fits || "ไม่มีรถที่ใช้" }),
          el("button", { class: "linkbtn small", type: "button", text: l.min ? `ขั้นต่ำ ${l.min}` : "ขั้นต่ำ: ตั้ง", title: "ตั้งขั้นต่ำ", onclick: () => tstSetMin(l) }))));
    })) : el("p", { class: "muted", text: "ยังไม่มี — กด “นับยางจริง” หรือ “ซื้อเข้า”" }),
    el("p", { class: "muted small", text: "ล้อเข้า-ออกส่วนใหญ่บันทึกที่หน้ารถ: “งานยาง” (ใช้ยางสำรอง / ถอดเก็บเป็นสำรอง / เก็บกระทะรอใส่ยางใหม่) · ช่างเอ๋เป็นคนตัดสินว่ายางที่ถอดมาเก็บ รอใส่ยางใหม่ หรือทิ้ง" }));
}

function tstRedoCard(d) {
  return el("div", { class: `card tst-card${d.redo.length ? " tst-wait" : ""}` },
    el("h3", { text: "รอใส่ยางใหม่" }),
    el("p", { class: "small tst-wait-note", text: "กระทะที่ยางหมด รอร้านใส่ยางใหม่ ยังไม่นับเป็นพร้อมใช้ · พอบิลยางมา (เช่น โชคพัฒนา “เอาล้อมา”) บันทึกบิลแบบ “ยางสำรอง” แล้วจับคู่ที่ “บิลยางรอเข้าสต็อก” กระทะจะย้ายไปพร้อมใช้" }),
    d.redo.length ? el("div", {}, ...d.redo.map((u) => el("div", { class: "tst-wrow" },
      el("div", {}, el("strong", { text: u.size }), el("span", { text: ` · ${u.fit || "ไม่ระบุรุ่น"}` }),
        el("div", { class: "muted small", text: `ตั้งแต่ ${beDate(u.since)} · รอมา ${u.days} วัน` })),
      el("button", { class: "btn small", type: "button", text: "ใส่ยางใหม่แล้ว", title: "ไม่มีบิลให้จับคู่ — บันทึกเอง", onclick: () => tstRefit(u) }))))
      : el("p", { class: "muted small", text: "ไม่มีกระทะรอ" }));
}

// ---- บิลยางรอเข้าสต็อก: each line of a tyre bill, suggested from the size on the bill; saved only when the owner presses บันทึก
const TST_ACTIONS = { refit: "ใส่ยางใหม่ให้กระทะที่รอ", purchase: "ล้อใหม่เข้าพร้อมใช้", skip: "ไม่ใช่ล้อ (ค่าแรง ฯลฯ)" };

function tstBillCard(d) {
  const rows = d.bill_lines.map((ln) => tstBillRow(ln, d));
  const saveAll = el("button", { class: "btn small primary", type: "button", text: "บันทึกทุกบรรทัด" });
  saveAll.onclick = async () => {
    saveAll.disabled = true;
    for (const r of rows) { if (!(await r.save(false))) { saveAll.disabled = false; return; } }
    renderTyreStock();
  };
  return el("div", { class: "card tst-card tst-bills" },
    el("div", { class: "tst-head" }, el("h3", { text: "บิลยางรอเข้าสต็อก" }), el("span", { class: "grow" }), rows.length > 1 ? saveAll : null),
    el("p", { class: "muted small", text: "ระบบเดาจากขนาดยางในบิล (สีเหลือง) — ตรวจแล้วกดบันทึก" }),
    ...rows.map((r) => r.node));
}

function tstBillRow(ln, d) {
  const s = ln.suggest;
  const action = el("select", { "aria-label": "บรรทัดนี้คือ" }, ...Object.entries(TST_ACTIONS).map(([k, x]) => el("option", { value: k, text: x })));
  action.value = s.action;
  const size = el("input", { type: "text", autocomplete: "off", list: "tstSizes", placeholder: "ขนาด", value: s.size });
  const fit = el("select", { "aria-label": "รุ่นรถ" });
  const qty = el("input", { type: "text", inputmode: "numeric", value: String(s.qty), "aria-label": "จำนวน" });
  const err = el("p", { class: "error small", hidden: true });
  const extra = el("div", { class: "tst-bill-extra" }, size, fit, qty);
  const fitChoices = () => {
    const z = (size.value || "").replace(/\s+/g, "").toUpperCase();
    if (action.value === "refit") {
      const groups = [...new Set(d.redo.filter((u) => u.size.toUpperCase() === z).map((u) => u.fit))];
      return groups.length ? groups : [""];
    }
    const used = d.lines.filter((l) => l.size.toUpperCase() === z && l.trucks).map((l) => l.fit);
    return [...new Set([...used, ...d.fits])];
  };
  const drawFits = () => {
    const keep = fit.value || s.fit;
    const list = fitChoices();
    fill(fit, ...list.map((f) => el("option", { value: f, text: f || (action.value === "refit" ? "ไม่มีกระทะขนาดนี้รอ" : "เลือกรุ่นรถ") })));
    fit.value = list.includes(keep) ? keep : list[0];
    extra.hidden = action.value === "skip";
  };
  action.onchange = drawFits;
  size.oninput = drawFits;
  drawFits();
  const node = el("div", { class: "tst-bill suggested" },
    el("div", { class: "small" }, el("span", { class: "muted", text: [beDate(ln.bill_date), ln.vendor, ln.bill_no ? `บิล ${ln.bill_no}` : ""].filter(Boolean).join(" · ") })),
    el("div", {}, el("strong", { text: ln.description }), el("span", { class: "muted small", text: ln.quantity != null ? ` · ${ln.quantity} ${ln.unit || ""}` : "" })),
    el("div", { class: "tst-bill-do" }, action, extra, el("button", { class: "btn small", type: "button", text: "บันทึก", onclick: () => save(true) })), err);
  const save = async (redraw) => {
    err.hidden = true;
    try {
      tst.data = await api(`/api/tyre-stock/bill-lines/${ln.id}`, jsonOpts("POST", { action: action.value, size: size.value, fit: fit.value, qty: qty.value }));
    } catch (e) { err.textContent = e.message; err.hidden = false; return false; }
    if (redraw) renderTyreStock();
    return true;
  };
  return { node, save };
}

function tstMovesCard(d) {
  return el("div", { class: "card tst-card" }, el("h3", { text: "ความเคลื่อนไหวล่าสุด" }),
    d.moves.length ? el("div", { class: "tst-moves" }, ...d.moves.map((m) => el("div", { class: "tst-move small" },
      el("span", { text: beDate(m.moved_on) }),
      el("strong", { class: m.state === "redo" ? "amb" : m.qty > 0 ? "plus" : "minus", text: `${m.qty > 0 ? "+" : ""}${m.qty}` }),
      el("span", {}, el("span", { text: `${m.size} ${m.fit || ""}` }), m.state === "redo" ? el("span", { class: "tst-state", text: " รอใส่ยางใหม่" }) : null),
      el("span", { class: "muted", text: [d.kinds[m.kind] || m.kind, m.truck, m.brand, m.notes].filter(Boolean).join(" · ") }),
      m.purchase_line_id && m.state === "ready" ? el("button", { class: "linkbtn small", type: "button", text: "ยกเลิกจับคู่บิล", onclick: () => tstUnlink(m) }) : el("span"))))
      : el("p", { class: "muted small", text: "ยังไม่มี" }));
}

async function tstUnlink(m) {
  if (!confirm(`ยกเลิกการจับคู่บิลบรรทัดนี้? (${m.size} ${m.fit} ${m.qty > 0 ? "+" : ""}${m.qty}) — บรรทัดบิลจะกลับไปรอเข้าสต็อก`)) return;
  try { tst.data = await api(`/api/tyre-stock/bill-lines/${m.purchase_line_id}`, { method: "DELETE" }); } catch (e) { showErr("tstError", e.message); return; }
  renderTyreStock();
}

// ---- dialogs
function tstDialog(title, body, onSave, saveText = "บันทึก") {
  let dlg = $("tstDialog");
  if (!dlg) { dlg = el("dialog", { id: "tstDialog" }); document.body.append(dlg); }
  const err = el("p", { class: "error", hidden: true });
  const save = el("button", { class: "btn primary", type: "button", text: saveText });
  save.onclick = async () => {
    save.disabled = true;
    err.hidden = true;
    try { await onSave(); dlg.close(); renderTyreStock(); } catch (e) { err.textContent = e.message; err.hidden = false; }
    save.disabled = false;
  };
  fill(dlg, el("h3", { text: title }), body, err,
    el("div", { class: "dialog-actions" }, el("span", { class: "grow" }), el("button", { class: "btn", type: "button", text: "ยกเลิก", onclick: () => dlg.close() }), save));
  dlg.showModal();
}

const tstInput = (v, attrs = {}) => { const i = el("input", { type: "text", autocomplete: "off", ...attrs }); i.value = v ?? ""; return i; };
const tstField = (label, node) => el("label", { class: "ty-field" }, el("span", { class: "muted small", text: label }), node);
const tstSizeInput = (v = "") => tstInput(v, { placeholder: "เช่น 225/75R14 หรือ 7.50-16", list: "tstSizes" });
const tstFitInput = (v = "") => tstInput(v, { placeholder: "เช่น D-Max, Revo, NLR", list: "tstFits" });

function tstMove() {
  const kind = el("select", {}, el("option", { value: "purchase", text: "ซื้อเข้า (+)" }), el("option", { value: "scrap", text: "ทิ้ง (−)" }));
  const size = tstSizeInput(), fit = tstFitInput();
  const qty = tstInput("1", { inputmode: "numeric" });
  const brand = tstInput("", { placeholder: "ยี่ห้อ (ถ้ามี)" });
  const date = tstInput(todayISO(), { type: "date" });
  const notes = tstInput("", { placeholder: "เช่น ซื้อจากโชคพัฒนา" });
  tstDialog("ซื้อเข้า / ทิ้ง (พร้อมใช้)", el("div", {},
    el("p", { class: "muted small", text: "ล้อที่มากับบิลยาง ให้จับคู่ที่ “บิลยางรอเข้าสต็อก” แทน จะได้ไม่นับซ้ำ" }),
    el("div", { class: "ty-fields" }, tstField("ซื้อเข้า หรือ ทิ้ง", kind), tstField("ขนาด", size), tstField("รุ่นรถ", fit), tstField("จำนวน (เส้น)", qty),
      tstField("ยี่ห้อ", brand), tstField("วันที่", date), tstField("หมายเหตุ", notes))),
    async () => { tst.data = await api("/api/tyre-stock/moves", jsonOpts("POST", { kind: kind.value, size: size.value, fit: fit.value, qty: qty.value, brand: brand.value, moved_on: date.value, notes: notes.value })); });
}

function tstRedo() {
  const source = el("select", {}, el("option", { value: "ready", text: "ย้ายจากพร้อมใช้ (ยางหมด)" }), el("option", { value: "outside", text: "กระทะที่ไม่ได้นับไว้ในพร้อมใช้" }));
  const size = tstSizeInput(), fit = tstFitInput();
  const qty = tstInput("1", { inputmode: "numeric" });
  const date = tstInput(todayISO(), { type: "date" });
  const notes = tstInput("", { placeholder: "เช่น ส่งโชคพัฒนาเปลี่ยนยาง" });
  tstDialog("ส่งรอใส่ยางใหม่", el("div", { class: "ty-fields" }, tstField("กระทะมาจาก", source), tstField("ขนาด", size), tstField("รุ่นรถ", fit),
    tstField("จำนวน (กระทะ)", qty), tstField("วันที่", date), tstField("หมายเหตุ", notes)),
    async () => { tst.data = await api("/api/tyre-stock/redo", jsonOpts("POST", { source: source.value, size: size.value, fit: fit.value, qty: qty.value, moved_on: date.value, notes: notes.value })); });
}

function tstRefit(u) {
  const brand = tstInput("", { placeholder: "ยี่ห้อยางใหม่ (ถ้ามี)" });
  const date = tstInput(todayISO(), { type: "date" });
  const notes = tstInput("", { placeholder: "เช่น ช่างเอ๋เปลี่ยนเอง" });
  const sameSize = tst.data.bill_lines.filter((ln) => ln.suggest.size === u.size);
  tstDialog(`ใส่ยางใหม่แล้ว: ${u.size} ${u.fit}`, el("div", {},
    sameSize.length ? el("div", { class: "warnings" }, el("strong", { text: `มีบิลยาง ${u.size} รอจับคู่ ${sameSize.length} บรรทัด — ถ้ายางมากับบิลนั้น จับคู่ที่ “บิลยางรอเข้าสต็อก” แทน` })) : null,
    el("p", { class: "muted small", text: "กระทะ 1 วงจะย้ายจากรอใส่ยางใหม่ไปพร้อมใช้" }),
    el("div", { class: "ty-fields" }, tstField("ยี่ห้อ", brand), tstField("วันที่", date), tstField("หมายเหตุ", notes))),
    async () => { tst.data = await api("/api/tyre-stock/refit", jsonOpts("POST", { size: u.size, fit: u.fit, qty: 1, brand: brand.value, moved_on: date.value, notes: notes.value })); });
}

function tstCount() {
  const rows = tst.data.lines.map((l) => ({ l, input: tstInput("", { inputmode: "numeric", placeholder: String(l.on_hand) }) }));
  const extraSize = tstSizeInput(), extraFit = tstFitInput();
  const extraQty = tstInput("", { inputmode: "numeric", placeholder: "จำนวน" });
  tstDialog("นับยางสำรองจริง (พร้อมใช้)", el("div", {},
    el("p", { class: "muted small", text: "ใส่จำนวนล้อพร้อมใช้ที่นับได้จริง (ช่องว่าง = ไม่ได้นับรายการนั้น ระบบคงตัวเลขเดิม) — ถ้าไม่ตรงกับระบบ จะขึ้นว่าหายไป / เกินมากี่เส้น · กระทะรอใส่ยางใหม่ไม่ต้องนับที่นี่" }),
    el("div", { class: "tst-count" }, ...rows.map((x) => el("label", { class: "tst-count-row" }, el("strong", { text: tstLine(x.l) }), el("span", { class: "muted small", text: `ระบบมี ${x.l.on_hand}` }), x.input)),
      el("div", { class: "tst-count-row extra" }, extraSize, extraFit, extraQty))),
    async () => {
      const counts = rows.filter((x) => x.input.value.trim() !== "").map((x) => ({ size: x.l.size, fit: x.l.fit, qty: x.input.value }));
      if (extraSize.value.trim() && extraQty.value.trim()) counts.push({ size: extraSize.value, fit: extraFit.value, qty: extraQty.value });
      const res = await api("/api/tyre-stock/count", jsonOpts("POST", { counts }));
      tst.diffs = res.diffs;
      tst.data = res;
    }, "บันทึกผลนับ");
}

function tstSetMin(l) {
  const n = tstInput(l.min || "", { inputmode: "numeric" });
  tstDialog(`ขั้นต่ำ ${tstLine(l)}`, el("div", {}, el("p", { class: "muted small", text: "มีน้อยกว่านี้ = ขึ้นเตือนให้ซื้อเพิ่ม (0 = ไม่เตือน)" }), tstField("ขั้นต่ำ (เส้น)", n)),
    async () => { tst.data = await api("/api/tyre-stock/min", jsonOpts("POST", { size: l.size, fit: l.fit, min: n.value || "0" })); });
}
