"use strict";

// ใบลดหนี้ ศูนย์จำหน่าย (owner, 22 Dec 2026): the second mode of the ออกบิล box. CPF ศูนย์จำหน่าย is billed ก้อน x 65 kg; CP weighs every
// load and the bookkeeper writes the weighed kg in her book. Here she types that น้ำหนักจริง beside each bill of the month (any day, saved
// box by box) -- the page shows what was short (ขาด: goes on the ใบลดหนี้) and what was over (เกิน: not billed) -- and at the end of the
// month "ออกใบลดหนี้" makes ONE credit note from the short bills. A bill is on one ใบลดหนี้ at most. เลขที่บิลส่งของ is open on every bill.
// Server: app/tax_invoices.py (cn_view, set_weighed, make_cn, undo_cn).

const tc_ = { code: null, data: null, seq: 0, rows: new Map(), two: false };
const TC_TWO_MIN = 1310;                               // the box is this wide (px) or more: the month's bills in two columns side by side; narrower: ONE list
const TC_HOT = 0.05;                                   // short by 5 % of the bill or more: the red mark
const tcShort = (b) => (b.weighed_kg != null && Number(b.weighed_kg) < Number(b.kg) ? tiRound(Number(b.kg) - Number(b.weighed_kg)) : 0);
const tcOver = (b) => (b.weighed_kg != null && Number(b.weighed_kg) > Number(b.kg) ? tiRound(Number(b.weighed_kg) - Number(b.kg)) : 0);
const tcDM = (iso) => (iso ? `${iso.slice(8, 10)}/${iso.slice(5, 7)}` : "–");
const tcTail = (docNo) => String(docNo || "").replace(/^.*-/, "");

function tcBox(custs) {
  if (!tc_.code || !custs.some((c) => c.code === tc_.code)) tc_.code = custs[0].code;
  const box = el("div", { id: "tcBox" }, el("p", { class: "muted small", text: "กำลังโหลด…" }));
  const chips = custs.length > 1 ? el("div", { class: "dd-chips tb-cust" }, ...custs.map((c) => el("button", { type: "button", class: `dd-chip${tc_.code === c.code ? " on" : ""}`,
    onclick: () => { tc_.code = c.code; $("tbMaker").replaceWith(tbMaker()); } }, el("span", { text: c.name })))) : null;
  tcLoad(box);
  return el("div", {}, chips, box);
}

async function tcLoad(box) {
  const my = ++tc_.seq;
  let d;
  try { d = await api(`/api/tax-invoices/cn?code=${encodeURIComponent(tc_.code)}&month=${ti_.month}`); }
  catch (err) { if (my === tc_.seq) fill(box, el("p", { class: "ti-bad", text: err.message })); return; }
  if (my !== tc_.seq || !box.isConnected) return;
  tc_.data = d;
  tcDraw(box);
}

function tcRefresh() {                                 // the list below changed a ใบลดหนี้ (number, date, deleted): the box follows
  const box = document.getElementById("tcBox");
  if (box) tcLoad(box);
}

function tcDraw(box) {
  const d = tc_.data, made = d.cn;
  const f = (label, node, cls = "") => el("label", { class: `ti-f ${cls}` }, el("span", { class: "small muted", text: label }), node);
  const prices = [...new Set(d.bills.filter((b) => b.price != null).map((b) => Number(b.price)))];
  const no = el("input", { type: "text", id: "tcNo", autocomplete: "off", value: made ? made.doc_no : d.next_no, disabled: !!made });
  const date = el("input", { type: "date", id: "tcDate", value: made ? (made.doc_date || "") : d.next_date, disabled: !!made });
  const reason = el("select", { id: "tcReason", disabled: !!made }, ...d.reasons.map((t) => el("option", { value: t, text: t, selected: made && made.note === t })));
  const live = el("div", { class: "tc-live", id: "tcLive" });
  const head = el("div", { class: "ti-fields tc-head" },
    f("เลขที่ใบลดหนี้", no), f("วันที่ใบลดหนี้", date), f("ลดหนี้ของบิลเดือน", el("input", { type: "text", value: tiMonthTH(d.month), disabled: true })),
    f("เหตุผล", reason, "ti-wide"), f("ราคาต่อ กก. (จากบิล)", el("input", { type: "text", value: prices.length === 1 ? String(prices[0]) : prices.length ? "หลายราคา" : "–", disabled: true })),
    live);
  const notes = [];
  if (made) notes.push(el("p", { class: "small tc-made" }, el("b", { text: `ออก ${made.doc_no} แล้ว` }),
    " — น้ำหนักจริงของบิลในใบนี้ล็อกไว้ ถ้าต้องแก้ให้ยกเลิกใบลดหนี้ก่อนแล้วออกใหม่ · เลขที่บิลส่งของยังใส่ได้"));
  if (d.typed.length) notes.push(el("p", { class: "ti-bad small", text: `เดือนนี้มีใบลดหนี้ที่กรอกยอดเอง: ${d.typed.map((c) => `${c.doc_no} (−${tiB(c.amount)})`).join(", ")}`
    + (made ? " — ตรวจว่าไม่ได้หักซ้ำ" : " — ถ้าจะออกจากน้ำหนักจริง ให้ลบใบนั้นในรายการด้านล่างก่อน (กันหักซ้ำ)") }));
  tc_.rows = new Map();
  // two columns only where both fit side by side (a 2560 screen, 1920 at 100 %); otherwise one list with one heading -- never two lists
  // one under the other (owner, 22 Dec 2026: "why two sections")
  tc_.two = tcFitsTwo(box) && d.bills.length > 12;
  const half = Math.ceil(d.bills.length / 2);
  const grid = !d.bills.length ? el("p", { class: "muted tb-none", text: `ยังไม่มีบิล ${d.name} ในเดือน ${tiMonthTH(d.month)}` })
    : tc_.two ? el("div", { class: "tc-two" }, tcGrid(d.bills.slice(0, half)), tcGrid(d.bills.slice(half)))
      : el("div", { class: "tc-one" }, tcGrid(d.bills));
  const act = el("div", { class: "tc-act", id: "tcAct" });
  const cards = el("div", { class: "tc-cards", id: "tcCards" });
  fill(box, head, ...notes, grid, act, cards);
  tcSummary();
}

const tcFitsTwo = (box) => box.clientWidth >= TC_TWO_MIN;

window.addEventListener("resize", () => {                // the window grew or shrank past the point where two columns fit: lay the list out again
  const box = document.getElementById("tcBox");
  if (!box || !tc_.data || !tc_.data.bills.length || box.contains(document.activeElement)) return;
  if ((tcFitsTwo(box) && tc_.data.bills.length > 12) !== tc_.two) tcDraw(box);
});

function tcGrid(bills) {
  const d = tc_.data, cust = tiCust(d.code) || {};
  const heads = [["วันที่", ""], ["เลขที่ใบกำกับภาษี", ""], ["ก้อน", "r"], ["น้ำหนักในบิล", "r"], ["น้ำหนักจริง (CP ชั่ง)", "r tc-in"], ["เกิน", "r"], ["ขาด", "r"],
    ["ลดหนี้ (บาท)", "r"], ["เลขที่บิลส่งของ", ""]];
  const body = el("tbody", {}, ...bills.map((b) => {
    const locked = !!b.cn_id;
    const w = el("input", { type: "text", class: "dd-in tc-w", inputmode: "decimal", autocomplete: "off", value: b.weighed_kg == null ? "" : String(Number(b.weighed_kg)),
      disabled: locked, "aria-label": `น้ำหนักจริง ${b.doc_no}`, title: locked ? "อยู่ในใบลดหนี้แล้ว" : "" });
    const note = el("input", { type: "text", class: "dd-in tc-note", autocomplete: "off", value: b.delivery_note || "", "aria-label": `เลขที่บิลส่งของ ${b.doc_no}` });
    const cells = { over: el("td", { class: "r tc-ov" }), short: el("td", { class: "r tc-sh" }), amt: el("td", { class: "r tc-amt" }) };
    const bags = cust.kg_per_bag && b.kg != null && Number.isInteger(Number(b.kg) / Number(cust.kg_per_bag)) ? String(Number(b.kg) / Number(cust.kg_per_bag)) : "";
    const tr = el("tr", {}, el("td", { class: "nowrap muted", text: tcDM(b.doc_date) }), el("td", { class: "nowrap", text: b.doc_no }),
      el("td", { class: "r muted", text: bags }), el("td", { class: "r", text: b.kg != null ? tiB(b.kg, 0) : "–" }),
      el("td", { class: "r" }, w), cells.over, cells.short, cells.amt, el("td", {}, note));
    tc_.rows.set(b.id, { b, tr, w, note, cells });
    w.addEventListener("focus", () => w.select());              // a click on a filled box: the next digits replace the weight, they are not added to it
    w.addEventListener("change", () => tcSave(b.id, "weighed_kg"));
    note.addEventListener("change", () => tcSave(b.id, "delivery_note"));
    [w, note].forEach((inp) => inp.addEventListener("keydown", (e) => {          // Enter / ↓ = the same box of the next bill, ↑ = the one before
      if (e.key !== "Enter" && e.key !== "ArrowDown" && e.key !== "ArrowUp") return;
      e.preventDefault();
      const cls = inp === w ? "tc-w" : "tc-note";
      const all = [...document.querySelectorAll(`#tcBox input.${cls}:not(:disabled)`)];
      const next = all[all.indexOf(inp) + (e.key === "ArrowUp" ? -1 : 1)];
      if (next) { next.focus(); next.select(); } else inp.blur();
    }));
    tcRowCells(b.id);
    return tr;
  }));
  return el("div", { class: "lc-wrap" }, el("table", { class: "dd-grid tc-grid" },
    el("thead", {}, el("tr", {}, ...heads.map(([h, cls]) => el("th", { class: cls, text: h })))), body));
}

function tcRowCells(id) {
  const r = tc_.rows.get(id); if (!r) return;
  const b = r.b, s = tcShort(b), o = tcOver(b), pct = s && Number(b.kg) ? s / Number(b.kg) : 0;
  r.cells.over.textContent = o ? `+${tiB(o, 0)}` : "";
  fill(r.cells.short, s ? `−${tiB(s, 0)} ` : null, s ? el("span", { class: pct >= TC_HOT ? "tc-hot" : "tc-pct", text: `${(pct * 100).toFixed(1)}%` }) : null);
  r.cells.amt.textContent = s ? `−${tiB(tiRound(s * Number(b.price)))}` : "";
  r.tr.className = s ? "tc-short" : o ? "tc-over" : "";
}

async function tcSave(id, field) {
  const r = tc_.rows.get(id); if (!r) return;
  const inp = field === "weighed_kg" ? r.w : r.note;
  showErr("tiError", "");
  inp.classList.remove("flagged");
  try {
    const res = await api(`/api/tax-invoices/${id}/weighed`, jsonOpts("PUT", { [field]: inp.value }));
    Object.assign(r.b, res.bill);
    tc_.data.draft = res.draft;
    if (field === "weighed_kg" && document.activeElement !== inp) inp.value = r.b.weighed_kg == null ? "" : String(Number(r.b.weighed_kg));
    tcRowCells(id);
    tcSummary();
    const row = ti_.data.rows.find((x) => x.id === id);          // the list below shows the same bill
    if (row) Object.assign(row, res.bill);
  } catch (err) { inp.classList.add("flagged"); showErr("tiError", `บันทึกไม่สำเร็จ (${r.b.doc_no}): ${err.message}`); }
}

// what follows the weights: the running total beside the fields, the buttons, and the three cards (the foot of the ใบลดหนี้ as on paper,
// the month against the scale, twelve months of ใบลดหนี้ as a share of the billing)
function tcSummary() {
  const d = tc_.data, made = d.cn, s = d.draft.sums, st = d.draft.stats;
  const live = $("tcLive"), act = $("tcAct"), cards = $("tcCards");
  if (!live || !act || !cards) return;
  fill(live, el("div", { class: "small muted", text: s.bills ? `ขาด ${s.bills} จาก ${st.bills} ใบ · ${tiB(s.kg, 0)} กก. · ก่อน VAT ${tiB(s.amount)} + VAT ${tiB(s.vat)}` : `ยังไม่มีบิลที่ขาด · ใส่น้ำหนักแล้ว ${st.weighed} จาก ${st.bills} ใบ` }),
    s.bills ? el("b", { text: `−${tiB(s.total)} บาท` }) : null);
  const missing = st.bills - st.weighed;
  const loose = made ? d.bills.filter((b) => !b.cn_id && tcShort(b) > 0) : [];
  const hint = el("span", { class: "small muted", text: "ใส่น้ำหนักจริงจากสมุดได้ทุกวัน บันทึกให้ทันทีทีละช่อง · Enter / ลูกศรลง = ช่องถัดไป ใช้แป้นตัวเลขได้ · สิ้นเดือนกด ออกใบลดหนี้ — เอาเฉพาะใบที่ขาด" });
  if (made) {
    const undo = el("button", { class: "btn danger", type: "button", text: `ยกเลิกใบลดหนี้ ${made.doc_no}`, onclick: async () => {
      if (!confirm(`ยกเลิกใบลดหนี้ ${made.doc_no}? บิลในใบจะกลับมาแก้น้ำหนักจริงได้ แล้วออกใบลดหนี้ใหม่ได้`)) return;
      try { await api(`/api/tax-invoices/cn/${made.id}`, { method: "DELETE" }); tcRefresh(); tiReloadQuiet(); } catch (err) { showErr("tiError", err.message); } } });
    const dl = el("button", { class: "btn primary", type: "button", text: `ดาวน์โหลด ${made.doc_no} (Excel)`, title: "ใบลดหนี้ตามแบบที่ใช้อยู่ เปิดใน Excel แล้วพิมพ์",
      onclick: () => tbDownload(`/api/tax-invoices/cn/${made.id}/file.xlsx`, `ใบลดหนี้ ${made.doc_no.replace("/", "-")}.xlsx`, dl) });
    fill(act, dl, undo, loose.length ? el("span", { class: "ti-bad small", text: `มีบิลที่ขาดแต่ไม่อยู่ในใบลดหนี้ ${loose.length} ใบ (${loose.map((b) => tcTail(b.doc_no)).join(", ")}) — ยกเลิกแล้วออกใหม่` }) : null);
  } else {
    const make = el("button", { class: "btn primary", type: "button", text: `ออกใบลดหนี้ ${$("tcNo") ? $("tcNo").value : d.next_no}`, disabled: !s.bills || d.typed.length > 0,
      onclick: async () => {
        if (missing && !confirm(`ยังไม่ได้ใส่น้ำหนักจริง ${missing} ใบ — ออกใบลดหนี้เฉพาะใบที่ใส่แล้ว?`)) return;
        showErr("tiError", "");
        make.disabled = true;
        try {
          await api("/api/tax-invoices/cn", jsonOpts("POST", { code: d.code, month: d.month, doc_no: $("tcNo").value, doc_date: $("tcDate").value, reason: $("tcReason").value }));
          tcRefresh(); tiReloadQuiet();
        } catch (err) { showErr("tiError", err.message); make.disabled = false; }
      } });
    if ($("tcNo")) $("tcNo").oninput = () => { make.textContent = `ออกใบลดหนี้ ${$("tcNo").value}`; };
    fill(act, make, hint);
  }
  const hot = d.draft.lines.filter((ln) => { const b = d.bills.find((x) => x.id === ln.invoice_id); return b && Number(b.kg) && ln.kg / Number(b.kg) >= TC_HOT; });
  const row = (label, value, cls = "") => el("tr", { class: cls }, el("td", { text: label }), el("td", { class: "r", text: value }));
  const foot = el("section", { class: "card tc-card" }, el("h3", { text: `${made ? made.doc_no : ($("tcNo") ? $("tcNo").value : d.next_no)} · ${d.name}` }),
    el("table", { class: "tc-foot" }, el("tbody", {},
      row("มูลค่าตามใบกำกับภาษีเดิม", tiB(st.billed_amount)), row("มูลค่าที่ถูกต้อง", tiB(tiRound(st.billed_amount - s.amount))),
      row("ผลต่าง (ลดหนี้ก่อน VAT)", `−${tiB(s.amount)}`, "tc-cut"), row("ภาษีมูลค่าเพิ่ม 7%", `−${tiB(s.vat)}`, "tc-cut"),
      row("จำนวนเงินทั้งสิ้น", `−${tiB(s.total)}`, "tc-cut tc-big"))),
    s.words ? el("p", { class: "tc-words small", text: `(${s.words})` }) : null);
  const tile = (label, value, unit, cls = "") => el("div", { class: `tc-tile ${cls}` }, el("span", { class: "small muted", text: label }), el("b", {}, value, unit ? el("span", { class: "small muted", text: ` ${unit}` }) : null));
  const net = tiRound(st.over_kg - st.short_kg);
  const checks = el("section", { class: "card tc-card tc-check" }, el("h3", { text: `น้ำหนักจริงเทียบกับบิล · ${tiMonthTH(d.month)}` }),
    el("div", { class: "tc-tiles" }, tile("ใส่น้ำหนักแล้ว", String(st.weighed), `จาก ${st.bills}`), tile(`ขาด ${st.short_bills} ใบ`, `−${tiB(st.short_kg, 0)}`, "กก.", "bad"),
      tile(`เกิน ${st.over_bills} ใบ`, `+${tiB(st.over_kg, 0)}`, "กก.", "warn"), tile("เกิน ไม่ได้เก็บเงิน", tiB(st.over_amount), "บาท", "warn")),
    el("ul", {},
      missing ? el("li", { text: `ยังไม่ได้ใส่น้ำหนักจริง ${missing} ใบ` }) : null,
      hot.length ? el("li", { text: `ขาดตั้งแต่ 5% ขึ้นไป ${hot.length} ใบ: ${hot.map((ln) => { const b = d.bills.find((x) => x.id === ln.invoice_id); return `${tcTail(ln.doc_no)} (${(ln.kg / Number(b.kg) * 100).toFixed(1)}%)`; }).join(", ")}` }) : null,
      st.weighed && net ? el("li", { text: net > 0 ? `CP ได้น้ำแข็งมากกว่าที่ออกบิล สุทธิ ${tiB(net, 0)} กก. แต่ใบลดหนี้คืนเงินเฉพาะใบที่ขาด` : `CP ได้น้ำแข็งน้อยกว่าที่ออกบิล สุทธิ ${tiB(-net, 0)} กก.` }) : null,
      el("li", { class: "muted", text: "บิล 1 ใบอยู่ในใบลดหนี้ได้ใบเดียว · เดือนหนึ่งมีใบลดหนี้ได้ใบเดียว" })));
  fill(cards, foot, checks, tcTrend());
}

function tcTrend() {
  const d = tc_.data, s = d.draft.sums;
  const pts = d.trend.map((t) => {
    const cur = t.month === d.month;
    const credit = cur && !d.cn && !t.credit_notes ? s.amount : t.credit;           // this month, not made yet: as it stands
    return { month: t.month, cur, open: cur && !d.cn, none: !credit, pct: t.invoiced > 0 && credit ? credit / t.invoiced * 100 : 0 };
  });
  const done = d.trend.filter((t) => t.credit_notes && t.invoiced > 0 && !(t.month === d.month && !d.cn));
  const avg = done.length ? done.reduce((a, t) => a + t.credit, 0) / done.reduce((a, t) => a + t.invoiced, 0) * 100 : 0;
  const max = Math.max(0.1, ...pts.map((p) => p.pct));
  const bars = pts.map((p) => el("div", { class: `tc-bar${p.cur ? " now" : ""}` },
    el("div", { class: `tc-barv${p.none ? " muted" : ""}`, text: p.none ? "ไม่มีใบ" : `${p.pct.toFixed(1)}%` }),
    el("div", { class: `tc-barcol ${p.none ? "none" : p.open ? "open" : p.pct > avg ? "bad" : "ok"}`, style: p.none ? "" : `height:${Math.max(3, Math.round(p.pct / max * 86))}px` }),
    el("div", { class: "tc-barm", text: ELEC_TH[Number(p.month.slice(5, 7)) - 1] })));
  return el("section", { class: "card tc-card" }, el("h3", { text: "ลดหนี้คิดเป็น % ของยอดบิล · 12 เดือน" }),
    el("p", { class: "small muted", text: `เฉลี่ย ${avg.toFixed(1)}% · แดง = สูงกว่าเฉลี่ย เขียว = ต่ำกว่า${pts.some((p) => p.open && !p.none) ? " · เดือนนี้ยังไม่ออกใบ" : ""}` }),
    el("div", { class: "tc-chart" }, ...bars));
}
