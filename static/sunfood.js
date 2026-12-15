"use strict";

// บิลซันฟู้ด (owner, 15 Dec 2026): the owner's father types each ซันฟู้ด ใบส่งของ -- the number is filled in (the next of the book in
// use), he types kg บด and kg ก้อน and presses Enter. A number typed twice is refused; a number skipped shows in yellow until it is
// typed or marked ยกเลิก. On the 26th one button makes the ใบวางบิล and the ใบกำกับภาษี (his own Excel sheets, numbers given) and
// locks the month. Below: the months billed, kg a month. Server: app/sunfood.py. Hash: #sunfood/<YYYY-MM>.

const sf_ = { data: null, period: null, editing: null, day: null, busy: false };
const sfN = (v, d = 0) => (v == null || v === "" ? "–" : Number(v).toLocaleString("th-TH", { minimumFractionDigits: d, maximumFractionDigits: d }));
const sfDMY = (iso) => (iso ? `${iso.slice(8, 10)}/${iso.slice(5, 7)}/${Number(iso.slice(0, 4)) + 543}` : "–");
const sfBook = (n) => Math.floor((Number(n) - 1) / 50) + 1;
const sfLabel = (n) => `${sfBook(n)}-${n}`;
const sfNum = (v) => { const t = String(v ?? "").replace(/,/g, "").trim(); return t === "" ? null : Number(t); };
const sfIsOwner = () => !(state.me && state.me.role === "staff");
const SF_ICON = {
  edit: '<svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M4 20h4L19 9l-4-4L4 16z"/></svg>',
  down: '<svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M12 3v12"/><path d="M7 10l5 5 5-5"/><path d="M5 21h14"/></svg>',
};
const sfSvg = (name) => { const s = el("span", { class: "sf-svg" }); s.innerHTML = SF_ICON[name]; return s; };

async function openSunfood(sub = "") {
  showView("sunfood");
  showErr("sfError", "");
  const period = /^\d{4}-\d{2}$/.test(sub || "") ? sub : "";
  if (!sf_.data) fill($("sfBody"), el("p", { class: "muted", text: "กำลังโหลด…" }));
  try { sf_.data = await api(`/api/sunfood${period ? `?period=${period}` : ""}`); }
  catch (err) { fill($("sfBody"), null); showErr("sfError", `โหลดไม่สำเร็จ: ${err.message}`); return; }
  if (sf_.period !== sf_.data.period) { sf_.editing = null; }
  sf_.period = sf_.data.period;
  sfRender();
}

async function sfReload(focusEntry = false) {
  try { sf_.data = await api(`/api/sunfood?period=${sf_.period}`); } catch (err) { showErr("sfError", `โหลดไม่สำเร็จ: ${err.message}`); return; }
  sfRender(focusEntry);
}

function sfRender(focusEntry = false) {
  const d = sf_.data;
  const bar = el("div", { class: "sf-period" },
    el("button", { class: "sf-arrow", type: "button", title: "งวดก่อน", onclick: () => goHash(`#sunfood/${d.prev}`), text: "‹" }),
    el("span", { class: "ti-month", text: `งวด ${d.name} · ${sfDMY(d.start)} – ${sfDMY(d.end)}` }),
    el("button", { class: "sf-arrow", type: "button", title: "งวดถัดไป", onclick: () => goHash(`#sunfood/${d.next}`), text: "›" }),
    el("span", { class: "muted small", text: `ราคา บด ${sfN(d.price.crushed, 2)} · ก้อน ${sfN(d.price.block, 2)} บาท/กก.` }));
  const left = el("section", { class: "card sf-notes" }, el("h3", { text: "ใบส่งของ" }), d.bill ? sfLocked() : sfEntry(), sfTable());
  const right = el("div", { class: "sf-side" }, sfTotals(), sfChecks(), sfBillCard());
  fill($("sfBody"), bar, el("div", { class: "sf-grid" }, left, right), sfHistory());
  if (focusEntry && $("sfKgC")) $("sfKgC").focus();
}

// ------------------------------------------------------------------ the fill-in row
function sfEntry() {
  const d = sf_.data;
  const today = d.today;
  let day = sf_.day || d.last_day || today;
  if (day < d.start || day > d.end) day = today >= d.start && today <= d.end ? today : d.end < today ? d.end : d.start;
  const dayIn = el("input", { type: "date", id: "sfDay", value: day, min: d.start, max: d.end });
  const book = el("span", { class: "sf-book", id: "sfBookLbl", text: d.next_no ? `${sfBook(d.next_no)}-` : "" });
  const noIn = el("input", { id: "sfNo", inputmode: "numeric", value: d.next_no || "", autocomplete: "off",
    oninput: () => { const n = sfNum(noIn.value.replace(/^.*-/, "")); book.textContent = n ? `${sfBook(n)}-` : ""; } });
  const kc = el("input", { id: "sfKgC", inputmode: "decimal", autocomplete: "off" });
  const kb = el("input", { id: "sfKgB", inputmode: "decimal", autocomplete: "off" });
  const money = el("div", { class: "sf-calc muted", text: "–" });
  const calc = () => {
    const a = (sfNum(kc.value) || 0) * d.price.crushed + (sfNum(kb.value) || 0) * d.price.block;
    money.textContent = a ? sfN(a, 2) : "–"; money.classList.toggle("muted", !a);
  };
  kc.addEventListener("input", calc); kb.addEventListener("input", calc);
  const msg = el("p", { class: "small sf-msg", id: "sfMsg" });
  const go = el("button", { class: "btn primary", type: "button", text: "เพิ่ม (Enter)" });
  const save = async () => {
    if (sf_.busy) return;
    const body = { day: dayIn.value, note_no: noIn.value, kg_crushed: kc.value, kg_block: kb.value };
    if (!body.kg_crushed && !body.kg_block) { msg.textContent = "ใส่น้ำหนัก บด หรือ ก้อน"; msg.className = "small sf-msg ti-bad"; kc.focus(); return; }
    sf_.busy = true; go.disabled = true;
    try {
      await api("/api/sunfood/notes", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
      sf_.day = dayIn.value;
      await sfReload(true);
      const m = $("sfMsg"); if (m) { m.textContent = `บันทึก ${sfLabel(sfNum(String(body.note_no).replace(/^.*-/, "")))} แล้ว`; m.className = "small sf-msg ti-ok"; }
    } catch (err) { msg.textContent = err.message; msg.className = "small sf-msg ti-bad"; }
    finally { sf_.busy = false; go.disabled = false; }
  };
  go.addEventListener("click", save);
  for (const f of [noIn, kc, kb]) f.addEventListener("keydown", (e) => { if (e.key === "Enter") { e.preventDefault(); save(); } });
  dayIn.addEventListener("change", () => { sf_.day = dayIn.value; });
  const f = (lbl, node) => el("label", {}, el("span", { text: lbl }), node);
  return el("div", {},
    el("div", { class: "sf-entry" },
      f("วันที่", dayIn), f("เลขที่ใบส่งของ", el("div", { class: "sf-no" }, book, noIn)), f("บด (กก.)", kc), f("ก้อน (กก.)", kb),
      f("เงิน (บาท)", money), go),
    el("p", { class: "muted small sf-hint", text: "เลขที่ถัดไปขึ้นให้เอง · ใช้เล่มสำรอง (เช่น 108) พิมพ์เลขทับได้เลย เล่มขึ้นให้เอง · เลขซ้ำจะบันทึกไม่ได้" }), msg);
}

function sfLocked() {
  const b = sf_.data.bill;
  return el("p", { class: "sf-lockmsg" }, el("b", { text: `งวดนี้ออกบิลแล้ว (${b.bill_no})` }), " — รายการล็อก แก้ไม่ได้");
}

// ------------------------------------------------------------------ the period's notes, newest first, with the gaps where they are
function sfTable() {
  const d = sf_.data;
  if (!d.notes.length) return el("p", { class: "muted", text: "ยังไม่มีใบส่งของในงวดนี้" });
  const gaps = [...d.gaps].sort((a, b) => b.from - a.from);
  const tb = el("tbody");
  let prevDay = null;
  const gapRow = (g) => el("tr", { class: "sf-gap" }, el("td", { colspan: "7" },
    el("span", { class: "sf-warnicon", text: "!" }), " ", el("b", { text: `ยังไม่ได้กรอก ${g.count === 1 ? sfLabel(g.from) : `${sfLabel(g.from)} – ${g.to}`}` }),
    ` (${g.count} เลข ระหว่าง ${sfDMY(g.after_day).slice(0, 5)} กับ ${sfDMY(g.before_day).slice(0, 5)})`,
    d.bill ? null : el("button", { class: "btn small", type: "button", text: "กรอกต่อ", onclick: () => sfFillFrom(g) }),
    el("button", { class: "btn small", type: "button", text: "ทำเครื่องหมายยกเลิก", onclick: () => sfVoid(g) })));
  for (const n of d.notes) {
    while (gaps.length && gaps[0].from > n.note_no) tb.append(gapRow(gaps.shift()));
    tb.append(sf_.editing === n.id ? sfEditRow(n) : sfRow(n, n.day !== prevDay));
    prevDay = n.day;
  }
  for (const g of gaps) tb.append(gapRow(g));
  const dup = new Set(d.duplicates.map((x) => x.note_no));
  for (const tr of tb.querySelectorAll("tr[data-no]")) if (dup.has(Number(tr.dataset.no))) tr.classList.add("sf-dup");
  return el("table", { class: "sf-t" },
    el("thead", {}, el("tr", {}, ...["วันที่", "เล่ม-เลขที่", "บด (กก.)", "ก้อน (กก.)", "เงิน (บาท)", "", ""].map((t, i) => el("th", { class: i >= 2 && i <= 4 ? "r" : "", text: t })))),
    tb);
}

function sfRow(n, firstOfDay) {
  const d = sf_.data;
  const spare = d.spare.some((s) => s.notes.includes(n.note_no));
  const no = el("td", { class: "sf-mono" }, el("span", { class: "muted", text: `${sfBook(n.note_no)}-` }), String(n.note_no),
    spare ? el("span", { class: "sf-pill", text: "สำรอง" }) : null, n.void ? el("span", { class: "sf-pill", text: "ยกเลิก" }) : null);
  const edit = d.bill ? el("td") : el("td", { class: "r" }, el("button", { class: "sf-ico", type: "button", title: "แก้ไข", onclick: () => { sf_.editing = n.id; sfRender(); } }, sfSvg("edit")));
  return el("tr", { class: `${firstOfDay ? "sf-dayfirst" : ""}${n.void ? " sf-void" : ""}`, "data-no": n.note_no },
    el("td", { text: firstOfDay ? sfDMY(n.day) : "" }), no,
    el("td", { class: "r", text: n.void ? "" : sfN(n.kg_crushed) }), el("td", { class: "r", text: n.void ? "" : sfN(n.kg_block) }),
    el("td", { class: "r", text: n.void ? (n.remark || "") : sfN(n.amount, 2) }), el("td", { class: "small muted", text: n.updated_by || "" }), edit);
}

function sfEditRow(n) {
  const day = el("input", { type: "date", value: n.day, min: sf_.data.start, max: sf_.data.end });
  const no = el("input", { value: n.note_no, inputmode: "numeric", class: "sf-in-no" });
  const kc = el("input", { value: n.kg_crushed ?? "", inputmode: "decimal" });
  const kb = el("input", { value: n.kg_block ?? "", inputmode: "decimal" });
  const err = el("div", { class: "small ti-bad" });
  const save = async () => {
    try {
      await api(`/api/sunfood/notes/${n.id}`, { method: "PUT", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ day: day.value, note_no: no.value, kg_crushed: kc.value, kg_block: kb.value, void: n.void && !kc.value && !kb.value }) });
      sf_.editing = null; await sfReload();
    } catch (e) { err.textContent = e.message; }
  };
  const del = async () => {
    if (!confirm(`ลบใบส่งของ ${sfLabel(n.note_no)} ?`)) return;
    try { await api(`/api/sunfood/notes/${n.id}`, { method: "DELETE" }); sf_.editing = null; await sfReload(); } catch (e) { err.textContent = e.message; }
  };
  for (const f of [no, kc, kb]) f.addEventListener("keydown", (e) => { if (e.key === "Enter") { e.preventDefault(); save(); } if (e.key === "Escape") { sf_.editing = null; sfRender(); } });
  return el("tr", { class: "sf-editrow" }, el("td", {}, day), el("td", {}, no), el("td", { class: "r" }, kc), el("td", { class: "r" }, kb),
    el("td", { class: "r", colspan: "3" },
      el("button", { class: "btn small primary", type: "button", text: "บันทึก", onclick: save }), " ",
      el("button", { class: "btn small", type: "button", text: "ยกเลิก", onclick: () => { sf_.editing = null; sfRender(); } }), " ",
      el("button", { class: "btn small danger", type: "button", text: "ลบ", onclick: del }), err));
}

function sfFillFrom(g) {
  const no = $("sfNo"); if (!no) return;
  no.value = g.from; no.dispatchEvent(new Event("input"));
  const day = $("sfDay"); if (day) { day.value = g.after_day >= sf_.data.start ? g.after_day : sf_.data.start; day.dispatchEvent(new Event("change")); }
  window.scrollTo({ top: 0, behavior: "smooth" });
  const kc = $("sfKgC"); if (kc) kc.focus();
}

async function sfVoid(g) {
  const nums = []; for (let k = g.from; k <= g.to; k++) nums.push(k);
  const which = nums.length === 1 ? sfLabel(g.from) : `${sfLabel(g.from)} – ${g.to} (${nums.length} เลข)`;
  const why = prompt(`ทำเครื่องหมายยกเลิก ${which}\nเหตุผล (เช่น เขียนผิด ฉีกทิ้ง):`, "");
  if (why === null) return;
  try {
    for (const k of nums) {
      await api("/api/sunfood/notes", { method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ day: g.before_day, note_no: k, void: true, remark: why || "ยกเลิก" }) });
    }
  } catch (e) { showErr("sfError", e.message); }
  await sfReload();
}

// ------------------------------------------------------------------ the right side: totals, checks, the bill
function sfTotals() {
  const d = sf_.data, t = d.totals;
  const upto = d.notes.length ? sfDMY(d.notes.reduce((a, n) => (n.day > a ? n.day : a), d.notes[0].day)).slice(0, 5) : "";
  const kv = (k, v, cls = "") => [el("span", { text: k }), el("b", { class: cls, text: v })];
  return el("section", { class: "card" }, el("h3", {}, "ยอดงวดนี้ ", upto ? el("span", { class: "muted small", text: `(ถึง ${upto})` }) : null),
    el("div", { class: "sf-kv" },
      ...kv("ใบส่งของ", `${t.notes} ใบ`), ...kv("น้ำแข็งบด", `${sfN(t.kg_crushed)} กก.`), ...kv("น้ำแข็งก้อน", `${sfN(t.kg_block)} กก.`),
      ...kv("รวมเงิน (ก่อน VAT)", sfN(t.amount, 2)), ...kv("VAT 7%", sfN(t.vat, 2)), ...kv("รวมทั้งสิ้น", sfN(t.total, 2), "sf-big")));
}

function sfChecks() {
  const d = sf_.data;
  const item = (ok, title, sub) => el("div", { class: "sf-check" }, el("span", { class: ok ? "sf-okicon" : "sf-warnicon", text: ok ? "✓" : "!" }),
    el("div", {}, ok ? el("span", { text: title }) : el("b", { text: title }), sub ? el("div", { class: "small muted", text: sub }) : null));
  const rows = [];
  if (d.duplicates.length) rows.push(el("div", { class: "sf-check sf-bad" }, el("span", { class: "sf-badicon", text: "!" }),
    el("div", {}, el("b", { text: `เลขที่ซ้ำ ${d.duplicates.length} เลข` }),
      ...d.duplicates.map((x) => el("div", { class: "small", text: `${x.label} — ${x.days.map((y) => sfDMY(y).slice(0, 5)).join(", ")} · ตรวจกระดาษแล้วแก้เลขให้ถูก` })))));
  else rows.push(item(true, "ไม่มีเลขที่ซ้ำ"));
  const n = d.gaps.reduce((a, g) => a + g.count, 0);
  rows.push(n ? item(false, `ยังไม่ได้กรอก ${n} เลข`, d.gaps.map((g) => (g.count === 1 ? sfLabel(g.from) : `${sfLabel(g.from)} – ${g.to}`)).join(", ") + " · กรอก หรือทำเครื่องหมายยกเลิก")
    : item(true, "เลขที่ครบ ไม่มีข้าม"));
  for (const s of d.spare) rows.push(item(true, `เล่มสำรอง ${s.book} ใช้ ${s.notes.length} ใบ`, s.notes.length > 1 ? `${Math.min(...s.notes)} – ${Math.max(...s.notes)}` : String(s.notes[0])));
  return el("section", { class: "card" }, el("h3", { text: "ตรวจก่อนออกบิล" }), ...rows);
}

function sfBillCard() {
  const d = sf_.data;
  const kv = (k, v) => [el("span", { text: k }), el("span", { class: "sf-num", text: v })];
  const box = el("section", { class: "card" }, el("h3", { text: d.bill ? "บิลงวดนี้" : "ออกบิลสิ้นงวด" }),
    el("div", { class: "sf-kv sf-billkv" }, ...kv("ใบวางบิล", d.next_bill_no), ...kv("ใบกำกับภาษี", d.next_iv_no), el("span", { text: "วันที่ในบิล" }), el("b", { text: sfDMY(d.bill_day) })));
  if (d.bill) {
    box.append(el("div", { class: "sf-files" },
      el("button", { class: "btn primary", type: "button", onclick: (e) => sfDownload(d.bill.id, "bill", e.currentTarget) }, sfSvg("down"), " ใบวางบิล (Excel)"),
      el("button", { class: "btn primary", type: "button", onclick: (e) => sfDownload(d.bill.id, "iv", e.currentTarget) }, sfSvg("down"), " ใบกำกับภาษี (Excel)")));
    if (sfIsOwner() && d.bill.source === "app") box.append(el("button", { class: "linkbtn small sf-undo", type: "button", text: "ยกเลิกบิลนี้ (เจ้าของ)", onclick: () => sfUndo(d.bill) }));
    return box;
  }
  const go = el("button", { class: "btn primary big sf-billbtn", type: "button", text: "ออกใบวางบิล + ใบกำกับภาษี", disabled: !d.can_bill });
  go.addEventListener("click", async () => {
    if (!confirm(`ออกบิลงวด ${d.name}\nใบวางบิล ${d.next_bill_no} · ใบกำกับภาษี ${d.next_iv_no}\nรวมทั้งสิ้น ${sfN(d.totals.total, 2)} บาท\n\nออกแล้วรายการในงวดนี้จะล็อก`)) return;
    go.disabled = true;
    try {
      const b = await api("/api/sunfood/bill", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ period: d.period }) });
      await sfReload();
      await sfDownload(b.id, "bill"); await sfDownload(b.id, "iv");
    } catch (e) { showErr("sfError", e.message); go.disabled = false; }
  });
  box.append(go, el("p", { class: "small muted sf-why", text: d.can_bill ? "ออกแล้วรายการในงวดนี้ล็อก แก้ได้โดยยกเลิกบิลเท่านั้น" : `ยังกดไม่ได้: ${d.why_not.join(" · ")}` }));
  return box;
}

async function sfUndo(b) {
  if (!confirm(`ยกเลิกบิล ${b.bill_no} / ${b.iv_no} ?\nใบกำกับภาษีเดือนนี้จะถูกลบ รายการใบส่งของกลับมาแก้ได้ (บันทึกประวัติไว้)`)) return;
  try { await api(`/api/sunfood/bill/${b.id}`, { method: "DELETE" }); await sfReload(); } catch (e) { showErr("sfError", e.message); }
}

async function sfDownload(id, kind, btn) {
  if (btn) btn.disabled = true;
  try {
    const res = await fetch(`/api/sunfood/bill/${id}/${kind}.xlsx`, { headers: { "X-App-Token": state.token } });
    if (!res.ok) { let msg = `HTTP ${res.status}`; try { msg = (await res.json()).detail || msg; } catch (e) { /* not json */ } throw new Error(msg); }
    const cd = res.headers.get("Content-Disposition") || "";
    const m = cd.match(/filename\*=UTF-8''([^;]+)/);
    const u = URL.createObjectURL(await res.blob());
    const a = el("a", { href: u, download: m ? decodeURIComponent(m[1]) : `${kind}.xlsx` });
    document.body.append(a); a.click(); a.remove();
    setTimeout(() => URL.revokeObjectURL(u), 5000);
  } catch (err) { showErr("sfError", `ดาวน์โหลดไม่สำเร็จ: ${err.message}`); }
  finally { if (btn) btn.disabled = false; }
}

// ------------------------------------------------------------------ the months: kg a month (chart) and the bills (table)
function sfHistory() {
  const h = sf_.data.history;
  if (!h.length) return null;
  const months = [...h].sort((a, b) => (a.period < b.period ? -1 : 1)).slice(-13);
  const W = 1600, H = 300, L = 52, B = 34, T = 26, pw = W - L - 12, ph = H - B - T;
  const top = Math.max(...months.map((m) => (Number(m.kg_crushed) + Number(m.kg_block)) / 1000), 1);
  const step = top > 400 ? 100 : top > 200 ? 50 : 25;
  const ymax = Math.ceil(top / step) * step;
  const ns = "http://www.w3.org/2000/svg";
  const svg = document.createElementNS(ns, "svg");
  svg.setAttribute("viewBox", `0 0 ${W} ${H}`); svg.setAttribute("class", "sf-chart");
  const add = (tag, attrs, text) => { const n = document.createElementNS(ns, tag); for (const [k, v] of Object.entries(attrs)) n.setAttribute(k, v); if (text != null) n.textContent = text; svg.append(n); return n; };
  svg.innerHTML = '<defs><pattern id="sfHatchC" patternUnits="userSpaceOnUse" width="6" height="6" patternTransform="rotate(45)"><rect width="6" height="6" fill="#fff"/><line x1="0" y1="0" x2="0" y2="6" stroke="#257de0" stroke-width="3"/></pattern><pattern id="sfHatchB" patternUnits="userSpaceOnUse" width="6" height="6" patternTransform="rotate(45)"><rect width="6" height="6" fill="#fff"/><line x1="0" y1="0" x2="0" y2="6" stroke="#f47230" stroke-width="3"/></pattern></defs>';
  for (let v = 0; v <= ymax; v += step) {
    const y = T + ph - (ph * v) / ymax;
    add("line", { x1: L, x2: W - 12, y1: y, y2: y, class: "sf-grid-line" });
    add("text", { x: L - 8, y: y + 4, "text-anchor": "end", class: "sf-axis" }, String(v));
  }
  add("text", { x: L - 8, y: T - 12, "text-anchor": "end", class: "sf-axis" }, "ตัน");
  const slot = pw / months.length, bw = Math.min(slot * 0.56, 90);
  months.forEach((m, i) => {
    const cx = L + slot * (i + 0.5), x = cx - bw / 2;
    const c = Number(m.kg_crushed) / 1000, b = Number(m.kg_block) / 1000;
    const hc = (ph * c) / ymax, hb = (ph * b) / ymax, yc = T + ph - hc, yb = yc - hb - (hb ? 2 : 0);
    const g = document.createElementNS(ns, "g"); svg.append(g);
    const tip = document.createElementNS(ns, "title");
    tip.textContent = `${m.name}${m.open ? " (ยังไม่จบงวด)" : ""}\nบด ${sfN(m.kg_crushed)} กก.\nก้อน ${sfN(m.kg_block)} กก.\n${m.notes} ใบส่งของ · ${sfN(m.total, 2)} บาท`;
    g.append(tip);
    const r = (attrs) => { const n = document.createElementNS(ns, "path"); for (const [k, v] of Object.entries(attrs)) n.setAttribute(k, v); g.append(n); };
    r({ d: `M${x},${T + ph} V${yc} H${x + bw} V${T + ph} Z`, fill: m.open ? "url(#sfHatchC)" : "#257de0" });
    if (hb > 0) { const rr = Math.min(4, hb); r({ d: `M${x},${yc - 2} V${yb + rr} Q${x},${yb} ${x + rr},${yb} H${x + bw - rr} Q${x + bw},${yb} ${x + bw},${yb + rr} V${yc - 2} Z`, fill: m.open ? "url(#sfHatchB)" : "#f47230" }); }
    add("text", { x: cx, y: yb - 7, "text-anchor": "middle", class: "sf-barval" }, sfN(c + b));
    add("text", { x: cx, y: H - 12, "text-anchor": "middle", class: "sf-xlab" }, `${m.name}${m.open ? " (ยังไม่จบ)" : ""}`);
  });
  add("line", { x1: L, x2: W - 12, y1: T + ph, y2: T + ph, class: "sf-base" });
  const tb = el("tbody");
  let tn = 0, tc = 0, tbk = 0, ta = 0, tt = 0;
  for (const m of h) {
    if (!m.open) { tn += m.notes; tc += Number(m.kg_crushed); tbk += Number(m.kg_block); ta += Number(m.amount); tt += Number(m.total); }
    const files = m.open ? el("span", { class: "muted small", text: "ยังไม่ออกบิล" }) : el("span", {},
      m.source === "app" ? el("button", { class: "sf-dl", type: "button", title: "ใบวางบิล (Excel)", onclick: (e) => sfDownload(m.id, "bill", e.currentTarget) }, sfSvg("down"), "วางบิล") : null,
      el("button", { class: "sf-dl", type: "button", title: "ใบกำกับภาษี (Excel)", onclick: (e) => sfDownload(m.id, "iv", e.currentTarget) }, sfSvg("down"), "ใบกำกับ"));
    tb.append(el("tr", { class: m.period === sf_.data.period ? "sf-here" : "", onclick: (ev) => { if (!ev.target.closest("button")) goHash(`#sunfood/${m.period}`); } },
      el("td", {}, el("b", { text: m.name })),
      el("td", {}, m.open ? el("span", { class: "sf-pill warn", text: "กำลังกรอก" }) : `${m.bill_no} · ${m.iv_no}`),
      el("td", { class: "r", text: sfN(m.notes) }), el("td", { class: "r", text: sfN(m.kg_crushed) }), el("td", { class: "r", text: sfN(m.kg_block) }),
      el("td", { class: "r", text: sfN(m.amount, 2) }), el("td", { class: "r" }, el("b", { text: sfN(m.total, 2) })), el("td", { class: "r nowrap" }, files)));
  }
  tb.append(el("tr", { class: "sf-total" }, el("td", {}, el("b", { text: "รวมที่ออกบิลแล้ว" })), el("td"),
    el("td", { class: "r" }, el("b", { text: sfN(tn) })), el("td", { class: "r" }, el("b", { text: sfN(tc) })), el("td", { class: "r" }, el("b", { text: sfN(tbk) })),
    el("td", { class: "r" }, el("b", { text: sfN(ta, 2) })), el("td", { class: "r" }, el("b", { text: sfN(tt, 2) })), el("td")));
  return el("section", { class: "card sf-history" }, el("h3", { text: "ย้อนหลัง" }),
    el("div", { class: "sf-legend" }, el("span", {}, el("i", { style: "background:#257de0" }), "น้ำแข็งบด"), el("span", {}, el("i", { style: "background:#f47230" }), "น้ำแข็งก้อน"),
      el("span", { class: "muted", text: "ตัวเลขบนแท่ง = รวม (ตัน) · ลายขีด = งวดที่ยังไม่จบ · ชี้ที่แท่งดูรายละเอียด" })),
    svg,
    el("table", { class: "sf-t sf-htable" },
      el("thead", {}, el("tr", {}, ...["งวด", "เลขที่", "ใบส่งของ", "บด (กก.)", "ก้อน (กก.)", "ก่อน VAT", "รวม VAT", "ไฟล์"].map((t, i) => el("th", { class: i >= 2 ? "r" : "", text: t })))),
      tb));
}
