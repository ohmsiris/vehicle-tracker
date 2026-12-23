"use strict";

// Buying for the factory (เครื่องจักร group), as redesigned with the owner (3 Dec 2026, Ticketing/stock-redesign-spec.md). Three doors:
// IN = a saved purchase bill, OUT = the one weekly paper form, a correction = a count by the owner.
//   #purchases     บิลซื้อของ: add a bill first (pick bill files -> they are READ IN THE BACKGROUND, a queue that keeps going while another
//                  page is open), then รอจับคู่ (a stock bill's lines not matched to a stock item: pick one, or "ไม่ใช่ของในสต็อก"), then the bills
//   #purchase-new  the check screen of one bill (its photos beside it) -> save. Opened alone (from เจ้าหนี้ร้านค้า) it has the add-a-bill box too
//   #stock         สต็อก: one search box, category buttons, ต้องสั่ง (+ the order as LINE text), this week's paper form, the list; a row opens the
//                  item (its prices, movement history, ปรับยอด, เทียบราคาเท่านั้น). One "+ เพิ่มรายการ" form.
//   #stock-sheet   the one weekly paper form ใบเบิกอะไหล่ประจำสัปดาห์ (A4 portrait, two pages) · #stock-key  keying it in, on one screen
//   #stock-count   นับทั้งห้อง: the whole room on one screen, only the items that do not match are typed
//   #prices, #price=<id>   the old เทียบราคา menu (removed): they open สต็อก
// The suppliers are kept on the settings page (ตั้งค่า), with the words that find them on a bill.
// Data: /api/purchases*, /api/stock* (app/purchasing.py, app/stock.py). Loaded BEFORE app.js.
// The queue lives in this page's memory only: refreshing the browser loses bills that were read but not saved.

const bu = {
  opts: null,              // { ready, suppliers, items, machines, branches }
  pick: [],                // files chosen but not started: { blob, name, type }
  mode: "each",            // "each": one bill per file · "one": all the files are pages of one bill
  purpose: "stock",        // what the bills picked next are: stock / repair (one machine's repair) / reference (a model's parts list: no money)
  jobs: [],                // the queue: { id, files, status: queued|reading|ready|error, error, t0, extraction, server, review, manual }
  cur: null,               // the job being checked
  nextId: 1, running: 0, timer: null, notice: "",
  bills: [], wait: null, waitAll: false, stock: null,
  skCat: "",               // the category button chosen on สต็อก ("" = ทั้งหมด, SK_ORDER = ต้องสั่ง)
  room: null,              // นับทั้งห้อง being typed: { date, counter, vals: { item id: "3" }, have: { item id: the shelf on that date }, q, only } (vals are kept on this device until saved)
  key: null,               // คีย์ใบเบิก being typed: { week_from, week_to, mechanic, vals: { item id: "3" } } (kept while you go and look at something)
  dlgSave: null,
};

const BU_VAT = [["none", "ไม่มี VAT"], ["excluded", "VAT 7% บวกเพิ่มท้ายบิล"], ["included", "ราคารวม VAT แล้ว"]];
const BU_NEW_ITEM = "__new";
const BU_PARALLEL = 3;
const buMoney = (n) => (n === null || n === undefined || n === "" ? "–" : Number(n).toLocaleString("th-TH", { minimumFractionDigits: 2, maximumFractionDigits: 2 }));
const buQty = (n) => (n === null || n === undefined ? "–" : Number(n).toLocaleString("th-TH", { maximumFractionDigits: 3 }));
const buClock = (ms) => { const s = Math.max(0, Math.floor(ms / 1000)); return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`; };

async function buLoadOptions() {
  bu.opts = await api("/api/purchases/options");
  return bu.opts;
}

const buNeedsV16 = (id, ready) => { $(id).hidden = ready !== false; };

// keep the chosen value of a filter while its options are rebuilt
function buFillSelect(sel, blank, values) {
  const keep = sel.value;
  sel.replaceChildren(el("option", { value: "", text: blank }), ...values.map((v) => el("option", { value: v, text: v })));
  sel.value = values.includes(keep) ? keep : "";
}

const buDmy = (iso) => { const m = /^(\d{4})-(\d{2})-(\d{2})/.exec(iso || ""); return m ? `${m[3]}/${m[2]}/${+m[1] + 543}` : ""; };     // 26/11/2569

// ================================================================== บิลซื้อของ (#purchases): add a bill · รอจับคู่ · the bills
async function openPurchases() {
  showView("purchases");
  tpShowTab("bills");                                  // the other tab is อะไหล่รถ (truckparts.js)
  showErr("buError", "");
  $("buUploadSlot").append($("bnUpload"));             // the add-a-bill box is the top of this page
  if (bu.presetMachine && !bu.cur) buSetPurpose("repair");            // sent by a machine's "บันทึกบิลซ่อม": the bills picked next are that machine's repair
  buShowHome();
  let r;
  try { [r] = await Promise.all([api("/api/purchases?limit=500"), buLoadOptions()]); } catch (err) { showErr("buError", `โหลดบิลไม่สำเร็จ: ${err.message}`); return; }
  buNeedsV16("buNeedsV16", r.ready);
  bu.bills = r.bills;
  buFillSelect($("buVendor"), "ทุกร้าน", [...new Set(bu.bills.map((b) => b.vendor).filter(Boolean))].sort());
  buFillSelect($("buBranch"), "ทุกสาขา", [...new Set(bu.bills.map((b) => b.branch).filter(Boolean))].sort());
  renderPurchases();
  await buLoadWaiting();
}

function buPeriodStart(kind) {
  const t = todayISO();
  if (kind === "month") return `${t.slice(0, 7)}-01`;
  if (kind === "year") return `${t.slice(0, 4)}-01-01`;
  return kind ? addDaysISO(t, -Number(kind)) : "";
}

// the bills, one compact line each: date, shop, bill no., lines, branch, amount; the whole line opens the bill
function renderPurchases() {
  const q = $("buQ").value.trim().toLowerCase(), vendor = $("buVendor").value, branch = $("buBranch").value, from = buPeriodStart($("buPeriod").value);
  const rows = bu.bills.filter((b) => (!q || [b.vendor, b.vendor_name, b.bill_no].filter(Boolean).join(" ").toLowerCase().includes(q))
    && (!vendor || b.vendor === vendor) && (!branch || b.branch === branch) && (!from || b.bill_date >= from));
  const refs = rows.filter((b) => b.purpose === "reference").length;
  const total = rows.reduce((s, b) => s + (b.purpose === "reference" ? 0 : Number(b.total || 0)), 0);       // a reference parts list is not money spent
  fill($("buCount"), `${rows.length} บิล · รวม ${buMoney(total)} บาท${refs ? ` (ไม่นับบิลอ้างอิง ${refs} ใบ)` : ""}`);
  if (!rows.length) { fill($("buList"), el("p", { class: "muted empty", text: bu.bills.length ? "ไม่พบบิลที่ตรงกับตัวกรอง" : "ยังไม่มีบิลซื้อของ — เลือกไฟล์บิลด้านบน" })); return; }
  const open = (b) => () => openPurchaseBill(b.id);
  fill($("buList"), el("div", { class: "bu-scroll" }, el("table", { class: "lines bubills" },
    el("thead", {}, el("tr", {}, ...[["วันที่"], ["ร้าน"], ["เลขที่บิล", "bb-no"], ["รายการ", "r bb-n"], ["สาขา", "bb-br"], ["ยอด", "r"]].map(([t, c]) => el("th", { class: c || "", text: t })))),
    el("tbody", {}, ...rows.map((b) => el("tr", { class: "bubill-row", tabindex: "0", role: "button", onclick: open(b), onkeydown: (e) => { if (e.key === "Enter") open(b)(); } },
      el("td", { class: "nowrap", text: buDmy(b.bill_date) }),
      el("td", {}, el("strong", { text: b.vendor || "ไม่ระบุร้าน" }), buPurposeText(b) || b.source === "manual" ? el("span", { class: "muted small", text: ` · ${[buPurposeText(b), b.source === "manual" ? "กรอกเอง" : null].filter(Boolean).join(" · ")}` }) : null),
      el("td", { class: "small bb-no", text: b.bill_no || "" }),
      el("td", { class: "r bb-n", text: String(b.lines) }),
      el("td", { class: "small bb-br", text: b.branch || "" }),
      el("td", { class: `r nowrap bubill-total${b.purpose === "reference" ? " muted" : ""}`, text: b.purpose === "reference" ? `(${buMoney(b.total)} ไม่นับ)` : buMoney(b.total) })))))));
}

async function openPurchaseBill(id, errId = "buError") {
  let b;
  try { b = await api(`/api/purchases/${id}`); } catch (err) { showErr(errId, err.message); return; }
  const files = b.attachments.map((a, i) => el("button", { class: "btn small", type: "button", onclick: () => buView(a.url, a.mime_type, `${b.vendor || "บิล"} · ${a.mime_type === "application/pdf" ? "ไฟล์" : "รูป"} ${i + 1}`), text: a.mime_type === "application/pdf" ? `ไฟล์ ${i + 1}` : `รูป ${i + 1}` }));
  const vat = (BU_VAT.find(([k]) => k === b.vat_mode) || [, ""])[1];
  const sentOf = Object.fromEntries(((b.send && b.send.rows) || []).filter((r) => r.sent).map((r) => [r.item_id, r]));
  const itemCell = (ln) => {
    if (ln.item_name) return el("td", {}, ln.item_name, sentOf[ln.item_id]
      ? el("div", { class: "muted small", text: `ส่ง${b.send.branches[0]}แล้ว ${buQty(sentOf[ln.item_id].sent)} ${sentOf[ln.item_id].unit || ""}`.trim() }) : null);
    if (ln.not_stock) return el("td", {}, el("span", { class: "muted", text: "ไม่ใช่ของในสต็อก " }),          // undo: back to รอจับคู่
      el("button", { class: "btn small", type: "button", text: "เอากลับไปรอจับคู่", onclick: async () => {
        try { bu.wait = await api(`/api/purchases/lines/${ln.id}`, jsonOpts("PATCH", { not_stock: false })); } catch (err) { showErr("buDlgError", err.message); return; }
        renderWaiting();
        openPurchaseBill(b.id, errId);
      } }));
    return el("td", { class: "muted", text: (b.purpose || "stock") === "stock" ? "ยังไม่ระบุ (รอจับคู่)" : "–" });
  };
  buOpenDialog(`${b.vendor || "ไม่ระบุร้าน"} · ${buDmy(b.bill_date)}`, [
    el("p", { class: "muted small", text: [buPurposeText(b), b.bill_no ? `เลขที่ ${b.bill_no}` : null, b.branch, vat, b.due_date ? `ครบกำหนดจ่าย ${buDmy(b.due_date)}` : null, b.source === "manual" ? "กรอกเอง ไม่มีบิล" : null].filter(Boolean).join(" · ") }),
    files.length ? el("div", { class: "chips" }, ...files) : null,
    el("div", { class: "bu-scroll" }, el("table", { class: "lines bu-lines-view" },
      el("thead", {}, el("tr", {}, ...["รายการในบิล", "เป็นของ", "จำนวน", "รวม", "ต่อหน่วยจริง"].map((t) => el("th", { text: t })))),
      el("tbody", {}, ...b.lines.map((ln) => el("tr", {},
        el("td", {}, ln.description, ln.machine_name || ln.used_for ? el("div", { class: "muted small", text: [ln.machine_name, ln.used_for].filter(Boolean).join(" · ") }) : null,
          ln.product_code || ln.discount_pct ? el("div", { class: "muted small", text: [ln.product_code ? `รหัสร้าน ${ln.product_code}` : null, ln.discount_pct ? `ราคาต่อหน่วย ${buMoney(ln.unit_price)} ส่วนลด ${buQty(ln.discount_pct)}%` : null].filter(Boolean).join(" · ") }) : null),
        itemCell(ln),
        el("td", { class: "nowrap", text: `${buQty(ln.quantity)} ${ln.unit || ""}`.trim() }),
        el("td", { class: "nowrap", text: buMoney(ln.line_total) }),
        el("td", { class: "nowrap", text: ln.unit_cost === null ? "–" : `${buMoney(ln.unit_cost)} ฿` })))))),
    el("p", { class: "bu-sum", text: `ยอดบิล ${buMoney(b.total)} บาท` }),
    b.notes ? el("p", { class: "muted small", text: b.notes }) : null,
    el("div", { class: "pl-set-actions" }, el("button", { class: "btn small primary", type: "button", text: "แก้ไขบิลนี้", onclick: () => { $("buDialog").close(); buEditBill(b); } }),
      ...(b.send && b.send.rows.length ? b.send.branches.map((br) => el("button", { class: "btn small", type: "button", text: `ส่ง${br}`, onclick: () => buSendDialog(b, br, errId) })) : []),
      el("button", { class: "btn small danger", type: "button", text: "ลบบิลนี้", onclick: async () => {
      if (!confirm("ลบบิลนี้ทั้งใบใช่ไหม? (รายการและราคาในบิลนี้จะหายไปด้วย)")) return;
      try { await api(`/api/purchases/${b.id}`, { method: "DELETE" }); } catch (err) { showErr("buDlgError", err.message); return; }
      $("buDialog").close();
      openPurchases();
    } })),
  ], null);
}

// ---- รอจับคู่: a stock bill's lines that are not a stock item yet. Each line comes with a suggestion (app/stock_suggest.py, owner 16 Dec 2026:
// "filling in the boxes for each item gets confusing"): the item it is, a new item already named the standard way, or not a shelf part.
// ใช่ / ใช้ชื่อนี้ does what it says; แก้ชื่อ = one box with the whole name; อื่นๆ = pick an item by hand / ไม่ใช่ของในสต็อก. Nothing changes until one is pressed.
async function buLoadWaiting() {
  try { bu.wait = await api("/api/purchases/unlinked"); } catch (err) { bu.wait = null; showErr("buError", `โหลดรายการรอจับคู่ไม่สำเร็จ: ${err.message}`); }
  renderWaiting();
}

function renderWaiting() {
  const lines = (bu.wait && bu.wait.lines) || [];
  $("buWaitBox").hidden = !lines.length || !bu.opts;
  if ($("buWaitBox").hidden) return;
  fill($("buWaitTitle"), `รอจับคู่ (${lines.length})`);
  const sure = lines.filter((ln) => ln.suggest && ln.suggest.sure);
  const pending = lines.filter((ln) => ln.pending).length;
  const unsure = lines.filter((ln) => !ln.suggest || !ln.suggest.sure).length;
  const WAIT_SHOW = 8;
  const list = bu.waitUnsure ? lines.filter((ln) => !ln.suggest || !ln.suggest.sure) : lines;
  const shown = bu.waitAll ? list : list.slice(0, WAIT_SHOW);
  const status = pending && bu.wait.suggest
    ? (bu.suggestErr ? `แนะนำไม่สำเร็จ: ${bu.suggestErr}` : `กำลังคิดชื่อให้ ${pending} รายการ…`) : "";
  fill($("buWait"),
    el("div", { class: "buwait-bar" },
      el("span", { class: "muted small", text: status || (bu.wait.suggest ? "ตรวจคำแนะนำแล้วกดยืนยันทีละแถว หรือยืนยันทั้งหมดที่แน่ใจ" : "") }),
      el("span", { class: "buwait-sp" }),
      unsure ? el("button", { class: "btn small", type: "button", text: bu.waitUnsure ? "ดูทั้งหมด" : `ดูเฉพาะที่ต้องตรวจ (${unsure})`,
        onclick: () => { bu.waitUnsure = !bu.waitUnsure; renderWaiting(); } }) : null,
      sure.length ? el("button", { class: "btn small primary", type: "button", text: `ยืนยันทั้งหมดที่แน่ใจ (${sure.length})`,
        onclick: (e) => buAcceptAll(sure, e.currentTarget) }) : null),
    ...shown.map(buWaitRow),
    list.length > WAIT_SHOW
      ? el("button", { class: "linkbtn small buwait-more", type: "button", text: bu.waitAll ? "ย่อรายการ" : `ดูทั้งหมด ${list.length} รายการ`,
          onclick: () => { bu.waitAll = !bu.waitAll; renderWaiting(); } })
      : "");
  if (pending && bu.wait.suggest && !bu.suggesting && !bu.suggestErr) buSuggestMore();
}

// the lines with no suggestion yet: one shop per call, until none is left (the server also starts this right after a bill is saved)
async function buSuggestMore() {
  bu.suggesting = true;
  try {
    for (let i = 0; i < 10; i++) {
      const r = await api("/api/purchases/unlinked/suggest", jsonOpts("POST", {}));
      bu.wait = r;
      renderWaitingQuiet();
      if (!r.left || !r.done) break;
    }
  } catch (err) { bu.suggestErr = err.message; }
  bu.suggesting = false;
  renderWaitingQuiet();
}

function renderWaitingQuiet() {                      // re-draw without losing a name being typed
  if (bu.waitEdit && document.activeElement && document.activeElement.classList.contains("buwait-edit")) return;
  renderWaiting();
}

function buWaitRow(ln) {
  const s = ln.suggest;
  const info = [ln.vendor || "ไม่ระบุร้าน", ln.quantity != null ? `${buQty(ln.quantity)} ${ln.unit || ""}`.trim() : null,
    ln.unit_cost == null ? null : `${buMoney(ln.unit_cost)} ฿/${ln.unit || "หน่วย"}`, ln.product_code ? `รหัสร้าน ${ln.product_code}` : null].filter(Boolean).join(" · ");
  const left = [el("span", { class: "small nowrap", text: buDmy(ln.bill_date) }),
    el("div", { class: "buwait-desc" }, ln.description, el("div", { class: "muted small buwait-info", text: info }))];
  const btn = (text, onclick, primary = false, disabled = false) => el("button", { class: `btn small${primary ? " primary" : ""}`, type: "button", text, onclick, disabled });
  let mid, acts;
  if (bu.waitEdit === ln.id) {                                       // แก้ชื่อ: the whole name in one box
    const box = el("input", { class: "buwait-edit", type: "text", value: (s && s.action === "new" && s.name) || (s && s.action === "match" && s.name) || ln.description,
      "aria-label": "ชื่อรายการ" });
    const save = () => buAccept(ln, { accept: true, name: box.value });
    box.addEventListener("keydown", (e) => { if (e.key === "Enter") save(); if (e.key === "Escape") { bu.waitEdit = null; renderWaiting(); } });
    setTimeout(() => { box.focus(); box.select(); }, 0);
    mid = el("div", {}, box, el("div", { class: "muted small buwait-why", text: "พิมพ์ชื่อเต็มแบบเดียวกับรายการอื่น: ชนิด ยี่ห้อ รุ่น สเปค (ลูกปืน/สายพาน: ชนิด + ขนาด) — ถ้าตรงกับชื่อที่มีอยู่จะจับคู่กับรายการนั้น" }));
    acts = [btn("บันทึก", save, true), btn("ยกเลิก", () => { bu.waitEdit = null; renderWaiting(); })];
  } else if (bu.waitOther === ln.id || !s) {                         // pick by hand (also when there is no suggestion)
    const sel = buItemSelect({ item_id: "" }, (val) => buLinkLine(ln, val, sel));
    mid = el("div", {}, ln.pending && bu.wait.suggest && !bu.suggestErr && bu.waitOther !== ln.id ? el("div", { class: "muted small", text: "กำลังคิดชื่อให้…" }) : null, sel);
    acts = [btn("ตั้งชื่อเอง", () => { bu.waitEdit = ln.id; bu.waitOther = null; renderWaiting(); }),
      btn("ไม่ใช่ของในสต็อก", (e) => buNotStock(ln, e.currentTarget)),
      s ? btn("กลับ", () => { bu.waitOther = null; renderWaiting(); }) : null];
  } else {
    const other = btn("อื่นๆ ▾", () => { bu.waitOther = ln.id; bu.waitEdit = null; renderWaiting(); });
    const tag = (cls, text) => el("span", { class: `tag buwait-tag ${cls}`, text });
    const check = s.sure ? null : tag("t-check", "ตรวจดู");
    if (s.action === "match") {
      mid = el("div", {}, tag("t-old", "ของเดิม"), check, s.code ? el("span", { class: "buwait-code", text: s.code }) : null, el("span", { class: "buwait-name", text: s.name }),
        s.why ? el("div", { class: "muted small buwait-why", text: s.why }) : null,
        s.unit_ask ? el("div", { class: "buwait-flag", text: s.unit_ask }) : null);
      acts = [btn("ใช่", () => buAccept(ln, { accept: true }), true), other];
    } else if (s.action === "not_stock") {
      mid = el("div", {}, tag("t-no", "ไม่เก็บสต็อก"), check, el("span", { class: "buwait-name light", text: s.why }));
      acts = [btn("ใช่", () => buAccept(ln, { accept: true }), true), btn("เก็บสต็อก ▾", () => { bu.waitOther = ln.id; renderWaiting(); })];
    } else {
      const parts = [s.category ? `หมวด ${s.category}` : null, s.brand && !s.name.includes(s.brand) ? `ยี่ห้อ ${s.brand}` : null, s.why || null].filter(Boolean).join(" · ");
      mid = el("div", {}, tag("t-new", "รายการใหม่"), check,
        s.needs_brand
          ? el("span", { class: "buwait-name" }, `${s.kind} `, el("span", { class: "buwait-nobrand", text: "ไม่ทราบยี่ห้อ" }), ` ${[s.model, s.spec].filter(Boolean).join(" ")}`)
          : el("span", { class: "buwait-name", text: s.name }),
        s.needs_brand
          ? el("div", { class: "buwait-flag" }, el("span", { text: "บิลไม่ได้บอกยี่ห้อ เลือก:" }),
              ...s.choices.map((b) => el("button", { class: "chip-btn", type: "button", text: b, onclick: () => buPickBrand(ln, b) })),
              // ไม่มียี่ห้อ (owner, 23 Dec 2026: กระดาษทราย): the name is the rest -- ชนิด + เบอร์ + สเปค -- and ใช้ชื่อนี้ opens
              el("button", { class: "chip-btn", type: "button", text: "ไม่มียี่ห้อ", onclick: () => buPickBrand(ln, "") }),
              el("button", { class: "chip-btn", type: "button", text: "อื่นๆ…", onclick: () => { const b = (prompt("ยี่ห้อ", "") || "").trim(); if (b) buPickBrand(ln, b); } }))
          : (parts ? el("div", { class: "muted small buwait-why", text: parts }) : null),
        s.unit_ask ? el("div", { class: "buwait-flag", text: s.unit_ask }) : null);
      acts = [btn("ใช้ชื่อนี้", () => buAccept(ln, { accept: true }), true, s.needs_brand),
        btn("แก้ชื่อ", () => { bu.waitEdit = ln.id; renderWaiting(); }), other];
    }
  }
  return el("div", { class: `buwait-row${s && !s.sure ? " unsure" : ""}` }, ...left, mid, el("div", { class: "buwait-acts" }, ...acts.filter(Boolean)));
}

// PATCH one waiting line; a bill unit the item does not know (ลัง on the bill, แพ็ก on the shelf) is asked once and sent again (owner, 16 Dec 2026)
async function buPatchLine(id, body) {
  try { return await api(`/api/purchases/lines/${id}`, jsonOpts("PATCH", body)); }
  catch (err) {
    if (!String(err.message).startsWith("หน่วยไม่ตรง")) throw err;
    const n = parseFloat(String(prompt(err.message, "") || "").replace(/,/g, ""));
    if (!(n > 0)) throw new Error("ยังไม่ได้บันทึก — ต้องใส่จำนวนต่อหน่วยก่อน");
    return api(`/api/purchases/lines/${id}`, jsonOpts("PATCH", { ...body, per_unit: n }));
  }
}

async function buAccept(ln, body) {
  try { bu.wait = await buPatchLine(ln.id, body); await buLoadOptions(); }
  catch (err) { showErr("buError", err.message); return; }
  showErr("buError", "");
  bu.waitEdit = null; bu.waitOther = null; bu.stock = null;
  fill($("buWaitNote"), `บันทึกแล้ว: “${ln.description}”`);
  renderWaiting();
}

async function buPickBrand(ln, brand) {                 // "" = ไม่มียี่ห้อ
  try { bu.wait = await api(`/api/purchases/lines/${ln.id}`, jsonOpts("PATCH", brand ? { brand } : { no_brand: true })); } catch (err) { showErr("buError", err.message); return; }
  renderWaiting();
}

async function buAcceptAll(sure, b) {
  if (!confirm(`ยืนยัน ${sure.length} รายการตามที่แนะนำใช่ไหม?`)) return;
  b.disabled = true;
  let r;
  try { r = await api("/api/purchases/unlinked/accept", jsonOpts("POST", { ids: sure.map((ln) => ln.id) })); await buLoadOptions(); }
  catch (err) { b.disabled = false; showErr("buError", err.message); return; }
  bu.wait = r; bu.stock = null;
  fill($("buWaitNote"), `ยืนยันแล้ว ${r.accepted} รายการ` + (r.failed.length ? ` · ไม่สำเร็จ ${r.failed.length}: ${r.failed.map((f) => `“${f.description}” (${f.error})`).join(", ")}` : ""));
  renderWaiting();
}

async function buLinkLine(ln, val, sel) {

  if (val === BU_NEW_ITEM && isStaff() && !staffMayOpen("stock")) {          // บิลซื้อของ without สต็อก: a new item by name, through the bill line
    sel.value = "";
    const name = (prompt("ชื่อรายการใหม่ (ตั้งหมวด/รุ่นได้ทีหลังที่หน้าสต็อก)", ln.description) || "").trim();
    if (!name) return;
    sel.disabled = true;
    try { bu.wait = await api(`/api/purchases/lines/${ln.id}`, jsonOpts("PATCH", { new_item: { name } })); await buLoadOptions(); }
    catch (err) { sel.disabled = false; showErr("buError", err.message); return; }
    fill($("buWaitNote"), `สร้างรายการใหม่และจับคู่แล้ว: “${ln.description}”`);
    bu.stock = null;
    renderWaiting();
    return;
  }
  if (val === BU_NEW_ITEM) { sel.value = ""; openStockAdd({ fromLine: ln }); return; }
  if (!val) return;
  sel.disabled = true;
  try { bu.wait = await buPatchLine(ln.id, { item_id: val }); await buLoadOptions(); }       // the item learned the text
  catch (err) { sel.disabled = false; showErr("buError", err.message); return; }
  fill($("buWaitNote"), `จับคู่แล้ว: “${ln.description}”`);
  bu.stock = null;
  renderWaiting();
}

async function buNotStock(ln, btn) {
  btn.disabled = true;
  try { bu.wait = await api(`/api/purchases/lines/${ln.id}`, jsonOpts("PATCH", { not_stock: true })); } catch (err) { btn.disabled = false; showErr("buError", err.message); return; }
  fill($("buWaitNote"), `ย้ายออกแล้ว: “${ln.description}” (ไม่ใช่ของในสต็อก — เอากลับได้ที่บิลใบนั้น)`);
  renderWaiting();
}

// ================================================================== the check screen of one bill (#purchase-new)
async function openPurchaseNew() {
  showView("purchaseNew");
  showErr("bnError", "");
  try { await buLoadOptions(); } catch (err) { showErr("bnError", `โหลดข้อมูลไม่สำเร็จ: ${err.message}`); return; }
  buNeedsV16("bnNeedsV16", bu.opts.ready);
  if (bu.cur) { buShowReview(); return; }
  if (staffMayOpen("purchases")) { history.replaceState(null, "", "#purchases"); openPurchases(); return; }     // the add-a-bill box is on บิลซื้อของ now
  if (bu.presetMachine) buSetPurpose("repair");
  $("bnUploadSlot").append($("bnUpload"));             // opened from a page that may not open บิลซื้อของ (เจ้าหนี้ร้านค้า): the box here
  buShowHome();
}

// the add-a-bill box: the files picked, the queue of bills being read, the note of the last save
function buShowHome() {
  $("bnUpload").hidden = false;
  $("bnReview").hidden = true;
  $("bnNotice").hidden = !bu.notice;
  $("bnNotice").textContent = bu.notice;                 // stays until the next bill is started or opened (the page can be routed twice)
  buRenderPick();
  buRenderQueue();
}

// back from the check screen: to บิลซื้อของ (or the box on this page, for someone who may not open บิลซื้อของ)
function buLeaveReview() {
  bu.cur = null;
  if (staffMayOpen("purchases")) { goHash("#purchases"); return; }
  $("bnUploadSlot").append($("bnUpload"));
  buShowHome();
  window.scrollTo(0, 0);
}

function buShowReview() {
  $("bnUpload").hidden = true;
  $("bnReview").hidden = false;
  buRenderOrigin();
  buRenderReview();
  window.scrollTo(0, 0);
}

function buRenderPick() {
  fill($("bnFiles"), ...bu.pick.map((f, i) => el("li", {},
    el("span", { class: "name", text: f.name }),
    el("span", { class: "muted small", text: `${Math.max(1, Math.round(f.blob.size / 1024))} KB${pdfPagesTag(f)}` }),
    el("button", { class: "btn small", type: "button", text: "ลบ", onclick: () => { bu.pick.splice(i, 1); buRenderPick(); } }))));
  bu.mode = billModes($("bnModes"), "bnMode", bu.pick);
  const bills = billGroups(bu.pick, bu.mode).length;
  $("bnRead").disabled = bu.pick.length === 0;
  $("bnRead").textContent = bu.pick.length > 1 || bills > 1 ? `อ่านบิล (${bills} ใบ)` : "อ่านบิล";
}

async function buAddFiles(list) {
  for (const f of list) {
    const isPdf = f.type === "application/pdf" || f.name.toLowerCase().endsWith(".pdf");
    if (!f.type.startsWith("image/") && !isPdf) continue;
    const blob = isPdf ? f : await prepareImage(f);
    const item = { blob, name: f.name, type: isPdf ? "application/pdf" : blob.type || "image/jpeg" };
    if (isPdf) await splitPickedPdf(item);           // a PDF of several pages can be read page by page (app.js)
    bu.pick.push(item);
  }
  buRenderPick();
}

// ---- the background queue: up to BU_PARALLEL bills are read at once; it keeps running while another page is open
function buStartJobs() {
  if (!bu.pick.length) return;
  bu.notice = "";
  $("bnNotice").hidden = true;
  const groups = billGroups(bu.pick, billModes($("bnModes"), "bnMode", bu.pick));
  for (const files of groups) {
    for (const f of files) f.url = f.url || URL.createObjectURL(f.blob);
    bu.jobs.push({ id: bu.nextId++, files, status: "queued", error: "", t0: null, extraction: null, server: null, review: null, manual: false, purpose: bu.purpose });
  }
  bu.pick = [];
  buRenderPick();
  buRenderQueue();
  buPump();
}

function buPump() {
  while (bu.running < BU_PARALLEL) {
    const job = bu.jobs.find((j) => j.status === "queued");
    if (!job) break;
    buRunJob(job);
  }
}

async function buRunJob(job) {
  job.status = "reading";
  job.t0 = Date.now();
  job.error = "";
  bu.running++;
  buTick();
  buRenderQueue();
  buBadge();
  const fd = new FormData();
  for (const f of job.files) fd.append("files", f.blob, f.name);
  try {
    if (!bu.opts) await buLoadOptions();
    job.abort = new AbortController();
    const r = await api("/api/purchases/extract", { method: "POST", body: fd, signal: job.abort.signal });
    if (job.cancelled) return;
    job.extraction = r.extraction;
    job.server = r.draft;
    job.status = "ready";
  } catch (err) {
    if (job.cancelled) return;                     // ยกเลิก while it was read: the job is gone already (finally still runs)
    job.status = "error";
    job.error = err.message;
  } finally {
    bu.running--;
    buRenderQueue();
    buBadge();
    buPump();
  }
}

// a ticking clock on the jobs being read, only while there are some
function buTick() {
  if (bu.timer) return;
  bu.timer = setInterval(() => {
    if (!bu.jobs.some((j) => j.status === "reading")) { clearInterval(bu.timer); bu.timer = null; return; }
    for (const s of document.querySelectorAll(".bujob-clock")) {
      const job = bu.jobs.find((j) => String(j.id) === s.dataset.id);
      if (job && job.t0) s.textContent = buClock(Date.now() - job.t0);
    }
  }, 1000);
}

// the number beside "บิลซื้อของ" in the menu: bills read or being read that are not saved yet
function buBadge() {
  if (typeof navBadge === "function") navBadge("navPurchases", bu.jobs.length, false);
}

function buJobTitle(job) {
  const tag = job.purpose === "repair" ? "[ซ่อมเครื่อง] " : job.purpose === "reference" ? "[อ้างอิง ไม่นับเงิน] " : job.purpose === "tyres" ? "[ยางสำรอง] " : job.purpose === "truck_parts" ? "[อะไหล่รถ] " : "";
  return tag + (job.manual ? "กรอกเอง (ไม่มีบิล)" : job.files.map((f) => f.name).join(", "));
}

function buRenderQueue() {
  $("bnQueueBox").hidden = bu.jobs.length === 0;
  fill($("bnQueue"), ...bu.jobs.map((job) => {
    const d = job.server || {};
    const status = job.status === "reading" ? el("span", { class: "muted small" }, el("span", { class: "spin" }), "กำลังอ่านบิล… ", el("span", { class: "bujob-clock", "data-id": String(job.id), text: buClock(Date.now() - job.t0) }))
      : job.status === "queued" ? el("span", { class: "muted small", text: "รอคิว…" })
      : job.status === "error" ? el("span", { class: "error small", text: `อ่านไม่สำเร็จ: ${job.error}` })
      : el("span", { class: "small", text: job.manual ? "กรอกค้างไว้ ยังไม่ได้บันทึก"
        : `${d.vendor_name || "ไม่ทราบร้าน"} · ${d.date ? beDate(d.date) : "ไม่ทราบวันที่"} · ${(d.line_items || []).length} รายการ · ${buMoney(d.total)} ฿` });
    const actions = [];
    if (job.status === "ready") actions.push(el("button", { class: "btn small primary", type: "button", text: "ตรวจและบันทึก", onclick: () => buOpenJob(job) }));
    if (job.status === "error") actions.push(el("button", { class: "btn small", type: "button", text: "ลองใหม่", onclick: () => { job.status = "queued"; buRenderQueue(); buPump(); } }));
    if (job.status !== "reading") actions.push(el("button", { class: "btn small danger", type: "button", text: "เอาออก", onclick: () => buRemoveJob(job, true) }));
    else actions.push(el("button", { class: "btn small", type: "button", text: "ยกเลิก", title: "เลือกไฟล์ผิด — หยุดอ่านบิลนี้", onclick: () => {
      if (!confirm(`หยุดอ่านบิลนี้และเอาออกจากรายการ?\n${buJobTitle(job)}`)) return;
      job.cancelled = true;                          // owner, 14 Dec 2026: "I pressed the wrong file" -- nothing is saved before it is checked
      if (job.abort) job.abort.abort();
      buRemoveJob(job, false);
    } }));
    return el("div", { class: `card bujob ${job.status}` }, el("div", {}, el("div", { class: "bujob-name", text: buJobTitle(job) }), status), el("div", { class: "bujob-actions" }, ...actions));
  }));
}

// ส่งแก่งคอย from a saved bill: the bill's shelf items, one row each -- what the bill brought, what was already sent on from it, what is on
// the shelf now, and a box for what leaves this time. One save writes an เบิกออก per filled box (to_branch, noted "จากบิล <no>"); blank = stays.
function buSendDialog(b, branch, errId) {
  const d = { move_date: todayISO() };
  const boxes = [];
  const q = (n, unit) => (n === null || n === undefined ? "–" : `${buQty(n)} ${unit || ""}`.trim());
  const rows = b.send.rows.map((r) => {
    const box = el("input", { type: "number", step: "any", min: "0", inputmode: "decimal", "aria-label": `ส่ง${branch} ${r.item_name}` });   // no grey hint: it reads as typed
    boxes.push([r, box]);
    return el("tr", {},
      el("td", {}, r.item_name, r.lines.some((t) => t !== r.item_name) ? el("div", { class: "muted small", text: r.lines.join(" · ") }) : null),
      el("td", { class: "nowrap r", text: q(r.bill_qty, r.unit) }),
      el("td", { class: "nowrap r", text: r.sent ? q(r.sent, r.unit) : "–" }),
      el("td", { class: `nowrap r${r.on_hand < 0 ? " bad" : ""}`, text: q(r.on_hand, r.unit) }),
      el("td", { class: "busend-q" }, box));
  });
  buOpenDialog(`ส่ง${branch} · ${b.vendor || "ไม่ระบุร้าน"} ${b.bill_no || ""}`.trim(), [
    el("p", { class: "muted small", text: `ใส่จำนวนที่ส่งไป${branch}ครั้งนี้ — เว้นว่าง = ยังอยู่ที่ห้องอะไหล่` }),
    el("div", { class: "mfields" }, mfield(d, "move_date", "วันที่ส่ง", { type: "date", caption: true })),
    el("div", { class: "bu-scroll" }, el("table", { class: "lines bu-lines-view busend" },
      el("thead", {}, el("tr", {}, ...[["รายการในสต็อก"], ["บิลนี้ซื้อมา", "r"], [`ส่ง${branch}ไปแล้ว`, "r"], ["คงเหลือในห้อง", "r"], [`ส่งครั้งนี้`]].map(([t, c]) => el("th", { class: c || "", text: t })))),
      el("tbody", {}, ...rows))),
  ], async () => {
    const out = boxes.filter(([, box]) => String(box.value).trim() !== "").map(([r, box]) => ({ item_id: r.item_id, qty: box.value }));
    if (!out.length) throw new Error("ยังไม่ได้ใส่จำนวนที่ส่ง");
    // from THIS bill: never more than it brought (owner's first use, 23 Dec 2026: 9 สายพาน B-82 sent on a bill of 2 -- the whole shelf).
    // Older things of the same item go out from the item's own ปรับยอด › ส่งแก่งคอย, not under this bill's name.
    const over = boxes.filter(([r, box]) => String(box.value).trim() !== "" && r.bill_qty !== null && num(box.value) + r.sent > r.bill_qty + 1e-9).map(([r]) => r.item_name);
    if (over.length) throw new Error(`ส่งเกินจำนวนที่บิลนี้ซื้อมา: ${over.join(", ")} — ของเก่าในห้องให้ส่งจาก “ปรับยอด” ของรายการนั้น`);
    const res = await api("/api/stock/moves/batch", jsonOpts("POST", { kind: "out", to_branch: branch, move_date: d.move_date, notes: b.send.tag, rows: out }));
    if (bu.stock) bu.stock = res;
    const minus = res.negative || [];
    setTimeout(async () => {                             // the bill's window again, with what was sent
      await openPurchaseBill(b.id, errId);
      if (minus.length) showErr("buDlgError", `ส่งแล้ว แต่ยอดในห้องอะไหล่ติดลบ: ${minus.join(", ")} — ตรวจยอดรับเข้าหรือจำนวนที่ส่ง`);
    }, 0);
  });
  if (boxes.length) boxes[0][1].focus();
}

function buRemoveJob(job, ask) {
  if (ask && !confirm(`เอาบิลนี้ออกจากรายการใช่ไหม? (ยังไม่ได้บันทึก)\n${buJobTitle(job)}`)) return;
  for (const f of job.files) if (f.url) URL.revokeObjectURL(f.url);
  bu.jobs = bu.jobs.filter((j) => j !== job);
  if (bu.cur === job) bu.cur = null;
  buRenderQueue();
  buBadge();
}

// "แก้ไขบิลนี้": the saved bill opens on the check page (its photos beside it); saving writes the changes back to the same bill
async function buEditBill(b) {
  if (!bu.opts) { try { await buLoadOptions(); } catch (err) { showErr("buError", err.message); return; } }
  const lines = b.lines.map((ln) => ({ ...buBlankLine(), description: ln.description, product_code: ln.product_code || "", quantity: ln.quantity ?? "", unit: ln.unit || "", unit_price: ln.unit_price ?? "", line_total: ln.line_total ?? "", discount_pct: ln.discount_pct ?? "",
    item_id: ln.item_id || "", auto_item: ln.item_id || "", used_for: ln.used_for || "", unlinked_by_hand: !ln.item_id, low_confidence_fields: ln.low_confidence_fields || [],
    not_stock: !!ln.not_stock }));
  const review = { source: b.source, purpose: b.purpose || "stock", machine_id: b.machine_id || (b.purpose === "repair" ? BU_NOT_MACHINE : ""), machine_model: b.machine_model || "",
    vendor_id: b.vendor_id || "", vendor_name: b.vendor_name || "", new_vendor: b.vendor_id ? "" : (b.vendor_name || ""), bill_date: String(b.bill_date).slice(0, 10), bill_no: b.bill_no || "", due_date: b.due_date ? String(b.due_date).slice(0, 10) : "",
    branch: b.branch || "", vat_mode: b.vat_mode || "none", subtotal: b.subtotal ?? "", vat_amount: b.vat_amount ?? "", discount: b.discount ?? "", total: b.total ?? "", notes: b.notes || "",
    receive_stock: !!b.received_stock, low: [], lines: lines.length ? lines : [buBlankLine()] };
  const files = b.attachments.map((a, i) => ({ url: a.url, type: a.mime_type, name: `${a.mime_type === "application/pdf" ? "ไฟล์" : "รูป"} ${i + 1}`, remote: true }));
  const job = { id: -1, files, status: "ready", error: "", t0: null, extraction: null, server: null, review, manual: false, purpose: review.purpose, editId: b.id };
  bu.cur = job;
  bu.notice = "";
  goHash("#purchase-new");                                // that page shows the bill being checked when there is one
}

function buOpenJob(job) {
  bu.cur = job;
  bu.notice = "";
  if (!job.review) job.review = buMakeReview(job.server, job.purpose);
  if ($("purchaseNewView").hidden) goHash("#purchase-new");          // the check screen is its own page (from บิลซื้อของ's queue)
  else buShowReview();
}

// draft = what the server read (null to type a bill in by hand)
function buMakeReview(draft, purpose = "stock") {
  const d = draft || {};
  const models = (bu.opts && bu.opts.machine_models) || [];
  const review = {
    source: draft ? "bill" : "manual",
    purpose, machine_id: purpose === "repair" ? (bu.presetMachine || "") : "", machine_model: models.length === 1 ? models[0] : "",
    vendor_id: d.vendor_id || "", vendor_name: d.vendor_name || "", new_vendor: d.vendor_id ? "" : (d.vendor_name || ""),
    vendor_usual: d.vendor_usual || "",                                                     // what this supplier's bills always were
    vendor_vat: d.vendor_vat || "",                                                         // ... and their VAT (owner, 7 Dec 2026)
    bill_date: d.date || todayISO(), bill_no: d.bill_no || "", due_date: d.due_date || "", branch: "สระบุรี", vat_mode: d.vat_mode || "none",
    subtotal: d.subtotal ?? "", vat_amount: d.vat_amount ?? "", discount: d.discount ?? "", total: d.total ?? "", notes: "", receive_stock: true,
    low: d.low_confidence_fields || [],
    lines: (d.line_items || []).map((ln) => {
      const found = ln.item_id ? { id: ln.item_id } : buMatch([ln.description, ln.product_code].filter(Boolean).join(" "));          // the item list may have changed while the bill waited
      return { ...buBlankLine(), ...ln, item_id: found ? found.id : "", auto_item: found ? found.id : "",
        quantity: ln.quantity ?? "", unit: ln.unit || "", unit_price: ln.unit_price ?? "", line_total: ln.line_total ?? "", discount_pct: ln.discount_pct ?? "" };
    }),
  };
  if (!review.lines.length) review.lines.push(buBlankLine());
  return review;
}

// ---- the original bill, next to what was read (images can be turned for reading; PDFs open in a tab)
function buRenderOrigin() {
  const job = bu.cur;
  const files = job ? job.files : [];
  $("bnOrigin").hidden = files.length === 0;
  fill($("bnThumbs"), ...files.map((f) => buThumb(f)));
}

// One bill file as a small preview that can be turned (↻) and opened large in the pop-up below. Used by the purchase bills, the repair-bill
// review and the repair record: `f` is {url, type, name} (a turn made here is kept in f.turns).
function buThumb(f) {
  if (f.type === "application/pdf") return buPdfThumbs(f);
  let turns = f.turns || 0;
  const img = el("img", { src: f.url, alt: f.name || "บิล", title: "กดเพื่อดูภาพใหญ่", loading: "lazy" });
  const apply = () => {
    img.style.transform = `rotate(${turns * 90}deg)`;
    const odd = turns % 2 === 1;
    img.style.maxWidth = odd ? "var(--thumb-h)" : "100%";
    img.style.maxHeight = odd ? "var(--thumb-w)" : "100%";
  };
  apply();
  img.addEventListener("click", () => buView(f.url, f.type, f.name, () => f.turns || 0, (t) => { f.turns = t; turns = t; apply(); }));
  return el("div", { class: "bu-thumb" }, img,
    el("button", { class: "btn small rot", type: "button", title: "หมุนรูป (เฉพาะที่ดูตรงนี้)", text: "↻", onclick: () => { turns = (turns + 1) % 4; f.turns = turns; apply(); } }));
}

// A PDF shows its pages as pictures, one preview per page, turned and zoomed like photos (owner, 16 Dec 2026: only a "เปิดไฟล์" button
// showed). The server draws the pages (/api/pdf/preview); they are kept on f (f.pageFiles) so turning a page survives a re-render. The
// PDF itself is still what is read and saved, and "เปิด PDF" opens it. If the pages cannot be drawn, the old button stays.
function buPdfThumbs(f) {
  const open = () => el("button", { class: "btn small", type: "button", text: `เปิด PDF ${f.name || ""}`.trim(), onclick: () => buView(f.url, f.type, f.name) });
  const box = el("div", { class: "bu-pdfpages" });
  const paint = () => fill(box, ...f.pageFiles.map((p) => buThumb(p)), el("div", { class: "bu-pdfopen" }, open()));
  if (f.pageFiles) { paint(); return box; }
  fill(box, el("div", { class: "bu-thumb" }, el("span", { class: "muted small" }, el("span", { class: "spin" }), "กำลังเปิดหน้า PDF…")));
  (async () => {
    try {
      const blob = f.blob || await (await fetch(f.url)).blob();
      const fd = new FormData();
      fd.append("file", blob, f.name || "bill.pdf");
      const r = await api("/api/pdf/preview", { method: "POST", body: fd });
      const n = r.pages.length;
      f.pageFiles = r.pages.map((b64, i) => ({ type: "image/jpeg", name: n > 1 ? `${f.name || "PDF"} · หน้า ${i + 1}` : f.name,
        url: URL.createObjectURL(new Blob([Uint8Array.from(atob(b64), (c) => c.charCodeAt(0))], { type: "image/jpeg" })) }));
      paint();
    } catch (_) {
      fill(box, el("div", { class: "bu-thumb" }, open()));
    }
  })();
  return box;
}

// ---- the original bill in a pop-up: click the picture / press Esc to close, so checking is one click in and one out
function buView(url, type, name, getTurns, setTurns) {
  let turns = getTurns ? getTurns() : 0;
  const body = $("buViewerBody");
  body.classList.remove("zoomed");
  $("buViewerName").textContent = name || "";
  const isPdf = type === "application/pdf";
  $("buViewerRot").hidden = isPdf;
  $("buViewerZoom").hidden = isPdf;
  if (isPdf) {
    fill(body, el("iframe", { src: url, title: name || "บิล" }));
  } else {
    const img = el("img", { src: url, alt: name || "บิล" });
    const apply = () => { img.style.transform = `rotate(${turns * 90}deg)`; };
    apply();
    img.addEventListener("click", () => { body.classList.toggle("zoomed"); });
    $("buViewerRot").onclick = () => { turns = (turns + 1) % 4; apply(); if (setTurns) setTurns(turns); };
    $("buViewerZoom").onclick = () => { body.classList.toggle("zoomed"); };
    fill(body, img);
  }
  $("buViewer").showModal();
}

function buBlankLine() {
  return { description: "", quantity: "", unit: "", unit_price: "", line_total: "", discount_pct: "", item_id: "", new_item: null, learn: false, unlinked_by_hand: false, used_for: "", low_confidence_fields: [] };
}

// The same rule as the server (app/shops.py explain): lower-case, no spaces / dots / dashes; "a+b" = both parts;
// the most specific word wins. Used to show the match while a line is typed in.
const buNorm = (t) => String(t || "").toLowerCase().replace(/[\s\-_.]/g, "");
// one word of an item found in a bill line: spaces, dashes, dots and quotes between its characters do not matter (SC-N2 = SCN2), but a code is a WHOLE code ("B-1" is not in
// "B-105", "UCF207" is not in "UCF207-20"). The same rule as the server's word_regex.
function buWordRegex(word) {
  const chars = [...String(word || "")].filter((c) => !/[\s\-_."']/.test(c));
  if (!chars.length) return null;
  const ascii = (c) => /^[A-Za-z0-9]$/.test(c);
  const esc = (c) => c.replace(/[.*+?^${}()|[\]\\\/]/g, "\\$&");
  const pre = ascii(chars[0]) ? "(?<![A-Za-z0-9])" : "";
  const post = ascii(chars[chars.length - 1]) ? "(?![A-Za-z0-9]|[-/]\\d+(?![A-Za-z]))" : "";
  const volt = /^\d{2,3}v$/i.test(chars.join("")) ? "(?:AC|DC)?" : "";              // a voltage is the same word however the bill ends it: 24V = 24VAC
  return new RegExp(pre + chars.map(esc).join("[\\s\\-_.\"']*") + volt + post, "i");
}

// the coil / supply voltage a line or an item's name states ("24VAC", "220 V"); the same rule as the server's voltages()
const BU_VOLT_AS = { 100: 110, 230: 220, 240: 220, 400: 380, 415: 380 }, BU_VOLTS = [12, 24, 48, 110, 200, 220, 380];
function buVoltages(text) {
  const out = new Set();
  for (const m of String(text || "").matchAll(/(?<![0-9.])(\d{2,3})\s*V(?:AC|DC)?(?![A-Za-z0-9])/gi)) {
    const v = BU_VOLT_AS[Number(m[1])] || Number(m[1]);
    if (BU_VOLTS.includes(v)) out.add(v);
  }
  return out;
}
const buVoltClash = (a, b) => a.size > 0 && b.size > 0 && ![...a].some((v) => b.has(v));

// The same part in two voltages is two items: a line that says 24V is never the 220V one, and a line that says no voltage is not decided by a word
// both of them carry (the bare model). The same rule as the server's match_item.
function buMatch(description) {
  const text = String(description || "");
  if (!text.trim() || !bu.opts) return null;
  const said = buVoltages(text), volts = new Map(bu.opts.items.map((it) => [it.id, buVoltages(it.name)]));
  let best = null, bestLen = 0;
  for (const it of bu.opts.items) {
    const own = volts.get(it.id);
    if (buVoltClash(said, own)) continue;
    for (const w of [...(it.aliases || []), it.name]) {
      const parts = String(w).split("+").map((p) => p.trim()).filter(Boolean);
      const regexes = parts.map(buWordRegex);
      if (!parts.length || regexes.some((r) => !r)) continue;
      const len = parts.reduce((s, p) => s + buNorm(p).length, 0);
      if (len > bestLen && regexes.every((r) => r.test(text))) {
        if (own.size && !said.size && bu.opts.items.some((o) => o.id !== it.id && buVoltClash(volts.get(o.id), own) && regexes.every((r) => r.test(o.name)))) continue;
        best = it; bestLen = len;
      }
    }
  }
  return best;
}

function buRenderReview() {
  const d = bu.cur.review;
  const flag = (key, node) => { if (d.low.includes(key)) node.classList.add("flagged"); return node; };
  // a spare-tyre / truck-parts bill can also be from a tyre / repair shop (โชคพัฒนา): its debt joins that shop's truck bills
  const pool = buForTrucks(d.purpose) ? bu.opts.suppliers.concat(bu.opts.tyre_shops || []) : bu.opts.suppliers;
  const sups = pool.filter((s) => s.active !== false || s.id === d.vendor_id);
  const vendorSel = el("select", { id: "bnVendor" }, el("option", { value: "", text: "— ไม่ระบุร้าน —" }),
    ...sups.map((s) => el("option", { value: s.id, text: s.name })),
    el("option", { value: "__new", text: "+ ร้านใหม่ (เพิ่มเข้ารายชื่อร้าน)" }));
  vendorSel.value = d.vendor_id || (d.new_vendor ? "__new" : "");
  const newVendor = el("input", { type: "text", maxlength: "60", value: d.new_vendor, placeholder: "ชื่อร้านใหม่", "aria-label": "ชื่อร้านใหม่" });
  newVendor.hidden = vendorSel.value !== "__new";
  vendorSel.addEventListener("change", () => {
    d.vendor_id = vendorSel.value === "__new" ? "" : vendorSel.value;
    newVendor.hidden = vendorSel.value !== "__new";
    if (!newVendor.hidden && !newVendor.value) newVendor.value = d.vendor_name;
    d.new_vendor = newVendor.hidden ? "" : newVendor.value;
  });
  newVendor.addEventListener("input", () => { d.new_vendor = newVendor.value; });

  fill($("bnHead"), buPurposeBlock(d),
    el("div", { class: "mfields" },
      flag("vendor_name", el("div", { class: "mfield" }, el("label", { for: "bnVendor", text: "ร้าน" }), vendorSel, newVendor,
        d.vendor_name ? el("div", { class: "muted small", text: `ในบิลเขียนว่า: ${d.vendor_name}` }) : null)),
      flag("date", mfield(d, "bill_date", "วันที่ในบิล", { type: "date", caption: true })),
      flag("bill_no", mfield(d, "bill_no", "เลขที่บิล", { maxlength: 60 })),
      mfield(d, "due_date", "ครบกำหนดจ่าย (ถ้ามี)", { type: "date", caption: true }),
      mselect(d, "branch", "สาขา", bu.opts.branches.map((b) => [b, b]), { blank: "— ไม่ระบุ —" }),
      flag("vat_mode", mselect(d, "vat_mode", "VAT", BU_VAT, { blank: "— เลือก —", onChange: buRenderSum })),
      // this shop's earlier bills were all another VAT kind (วิบูลย์: no VAT, read as "VAT added"): suggest, never switch by itself
      d.vendor_vat && d.vendor_vat !== d.vat_mode && BU_VAT.some(([k]) => k === d.vendor_vat) ? el("div", { class: "mfield hint" },
        el("p", { class: "warn-text small", text: `บิลของร้านนี้ที่ผ่านมาเป็น “${BU_VAT.find(([k]) => k === d.vendor_vat)[1]}” ทุกใบ` }),
        el("button", { class: "btn", type: "button", text: `เปลี่ยนเป็น ${BU_VAT.find(([k]) => k === d.vendor_vat)[1]}`,
          onclick: () => { d.vat_mode = d.vendor_vat; buRenderReview(); } })) : null,
      flag("total", mfield(d, "total", "ยอดรวมที่จ่ายจริง (บาท)", { type: "number" }))));
  $("mf_total").addEventListener("input", buRenderSum);
  buRenderLines();
  fill($("bnFoot"),
    el("div", { class: "mfields" }, mfield(d, "notes", "หมายเหตุ", { wide: true, maxlength: 500 })),
    d.purpose && d.purpose !== "stock" ? el("p", { class: "muted small", text: d.purpose === "repair" ? "บิลซ่อมเครื่อง: อะไหล่ใช้กับเครื่องนี้เลย ไม่รับเข้าสต็อก"
      : d.purpose === "tyres" ? "บิลยางสำรอง: นับเป็นค่ายางรถ ค้างจ่ายร้าน ไม่ขึ้นประวัติรถคันไหน ไม่รับเข้าห้องอะไหล่"
      : d.purpose === "truck_parts" ? "บิลอะไหล่รถ: นับเป็นค่าซ่อมรถ ค้างจ่ายร้าน ไม่รับเข้าห้องอะไหล่โรงงาน" : "บิลอ้างอิง: ไม่รับเข้าสต็อก และไม่นับเงินที่ไหนเลย" })
      : el("label", { class: "mgcheck" }, (() => { const c = el("input", { type: "checkbox" }); c.checked = d.receive_stock; c.addEventListener("change", () => { d.receive_stock = c.checked; }); return c; })(),
      "รับของเข้าสต็อกด้วย", el("span", { class: "muted small", text: " (ของที่ซื้อเข้าสต็อกก่อนเสมอ — เอาติ๊กออกเฉพาะบิลที่ไม่ใช่ของเข้าห้องอะไหล่)" })));
}

function buItemSelect(ln, onChange) {
  const sel = el("select", { "aria-label": "เป็นของรายการไหน" }, el("option", { value: "", text: "— ยังไม่ระบุ —" }),
    el("option", { value: BU_NEW_ITEM, text: "+ รายการใหม่" }),
    ...bu.opts.items.filter((i) => i.active !== false || i.id === ln.item_id).map((i) => el("option", { value: i.id, text: i.name })));
  sel.value = ln.new_item ? BU_NEW_ITEM : (ln.item_id || "");
  sel.addEventListener("change", () => onChange(sel.value));
  return sel;
}

function buRenderLines() {
  const d = bu.cur.review;
  // ส่วนลด % (a parts shop's own column: ราคาต่อหน่วย, ส่วนลด, ราคาสุทธิ): shown on a truck-parts bill and wherever a line was read with one
  const withDiscount = d.purpose === "truck_parts" || d.lines.some((ln) => ln.discount_pct !== "" && ln.discount_pct !== null && ln.discount_pct !== undefined);
  const rows = d.lines.map((ln, i) => {
    const inp = (key, attrs = {}) => {
      const x = el("input", { type: attrs.type || "text", ...attrs });
      x.value = ln[key] ?? "";
      if (attrs.type === "number") { x.step = "any"; x.inputMode = "decimal"; }
      if ((ln.low_confidence_fields || []).includes(key)) x.classList.add("flagged");
      x.addEventListener("input", () => { ln[key] = x.value; if (["quantity", "unit_price", "line_total"].includes(key)) buRenderSum(); });
      if (key === "discount_pct") { x.min = "0"; x.max = "100"; }
      if (key === "description") x.addEventListener("change", () => {
        if (ln.new_item || (ln.item_id && ln.item_id !== ln.auto_item) || ln.unlinked_by_hand) return;    // chosen by hand: leave it
        const hit = buMatch([x.value, ln.product_code].filter(Boolean).join(" "));     // with the shop's code, as the server matches
        ln.item_id = hit ? hit.id : "";
        ln.auto_item = ln.item_id;
        buRenderLines();
      });
      return x;
    };
    const newName = el("input", { type: "text", maxlength: "120", placeholder: "ชื่อรายการใหม่", "aria-label": "ชื่อรายการใหม่" });
    newName.hidden = !ln.new_item;
    if (ln.new_item) newName.value = ln.new_item.name;
    newName.addEventListener("input", () => { if (ln.new_item) ln.new_item.name = newName.value; });
    const itemSel = buItemSelect(ln, (v) => {
      ln.new_item = v === BU_NEW_ITEM ? { name: ln.description } : null;
      ln.item_id = v === BU_NEW_ITEM ? "" : v;
      ln.learn = !!ln.item_id && ln.item_id !== ln.auto_item;          // picked by hand: remember this text for next time
      ln.unlinked_by_hand = !v;
      newName.hidden = !ln.new_item;
      if (ln.new_item) { newName.value = ln.new_item.name; newName.focus(); }
    });
    return el("tr", {},
      el("td", { class: "n", text: String(i + 1) }),
      el("td", {}, inp("description", { maxlength: "300", "aria-label": "รายการ" })),
      el("td", {}, inp("quantity", { type: "number", "aria-label": "จำนวน" })),
      el("td", {}, inp("unit", { maxlength: "20", "aria-label": "หน่วย" })),
      el("td", {}, inp("unit_price", { type: "number", "aria-label": "ราคาต่อหน่วย" })),
      withDiscount ? el("td", {}, inp("discount_pct", { type: "number", "aria-label": "ส่วนลด %" })) : null,
      el("td", {}, inp("line_total", { type: "number", "aria-label": "รวม" })),
      d.purpose === "tyres" ? el("td", { class: "bu-item muted small", text: "ยางสำรอง — ไม่ผูกกับรายการในห้องอะไหล่" })
        : d.purpose === "truck_parts" ? el("td", { class: "bu-item muted small", text: ln.product_code ? `รหัสร้าน ${ln.product_code}` : "อะไหล่รถ" })
        : el("td", { class: "bu-item" }, itemSel, newName, ln.auto_item && ln.item_id === ln.auto_item ? el("div", { class: "muted small", text: "รู้แล้วว่าเป็นของอะไร" }) : null),
      el("td", {}, el("button", { class: "btn small", type: "button", title: "ลบบรรทัดนี้", text: "✕", onclick: () => { d.lines.splice(i, 1); if (!d.lines.length) d.lines.push(buBlankLine()); buRenderLines(); } })));
  });
  fill($("bnLines"), el("table", { class: "lines bu-lines" },
    el("thead", {}, el("tr", {}, ...["#", "รายการในบิล", "จำนวน", "หน่วย", "ราคา/หน่วย", withDiscount ? "ส่วนลด %" : null, "รวม", d.purpose === "truck_parts" ? "รหัสสินค้า" : "เป็นของ (สำหรับเทียบราคา)", ""]
      .filter((t) => t !== null).map((t) => el("th", { text: t })))),
    el("tbody", {}, ...rows)));
  buRenderSum();
}

function buLineAmount(ln) {
  if (ln.line_total !== "" && ln.line_total !== null) return num(ln.line_total);
  return num(ln.quantity) * num(ln.unit_price) * (1 - Math.min(Math.max(num(ln.discount_pct), 0), 100) / 100);
}

function buRenderSum() {
  const d = bu.cur && bu.cur.review;
  if (!d) return;
  const sum = d.lines.reduce((s, ln) => s + buLineAmount(ln), 0);
  const expected = d.vat_mode === "excluded" ? sum * 1.07 : sum;
  const total = d.total === "" || d.total === null ? null : num(d.total);
  const off = total !== null && Math.abs(total - expected) > 1;
  // the same strip as the ซ่อมรถ bill (owner, 22 Dec 2026: the one small grey line was too small to check a bill by): big figures on the tinted card
  const vat = d.vat_mode === "excluded";
  const big = (label, n, cls = "") => el("span", {}, label + " ", el("span", { class: `big ${cls}`.trim(), text: fmtMoney(n) }));
  fill($("bnSum"),
    el("div", { class: "totals-main" },
      big(vat ? "ก่อน VAT" : "ผลรวมรายการ", sum),
      vat ? big("VAT 7%", expected - sum) : null,
      vat ? big("รวมทั้งสิ้น", expected) : null),
    el("div", { class: "totals-main" },
      total === null ? el("span", { class: "muted", text: "ยังไม่ได้ใส่ยอดบิล (จะใช้ยอดรวมรายการ)" })
        : off ? el("span", { class: "bad" }, "ยอดบิล ", el("span", { class: "big", text: fmtMoney(total) }), " ไม่ตรง — ตรวจรายการหรือส่วนลดอีกที")
        : el("span", { class: "good" }, "ตรงกับยอดบิล ", el("span", { class: "big", text: fmtMoney(total) }))));
}

async function buSave(allowDuplicates = false) {
  const job = bu.cur;
  const d = job.review;
  const btn = $("bnSave");
  if (btn.disabled) return;
  showErr("bnSaveError", "");
  if (d.purpose === "repair" && !d.machine_id) return showErr("bnSaveError", "บิลซ่อมเครื่อง: เลือกเครื่องที่ซ่อม หรือ “ไม่ใช่เครื่องในรายการ” (มอเตอร์ ปั๊ม)");
  if (d.purpose === "reference" && !String(d.machine_model || "").trim()) return showErr("bnSaveError", "บิลอ้างอิง: เลือกรุ่นเครื่องก่อน");
  const lines = d.lines.filter((ln) => String(ln.description || "").trim() || ln.line_total !== "" || ln.quantity !== "");
  const editing = !!job.editId;
  const payload = {
    source: d.source, vendor_id: d.vendor_id || null, new_vendor: d.vendor_id ? null : (d.new_vendor || null), vendor_name: d.vendor_name || d.new_vendor || null,
    bill_date: d.bill_date, bill_no: d.bill_no, due_date: d.due_date || null, branch: d.branch, vat_mode: d.vat_mode || "none",
    subtotal: d.subtotal, vat_amount: d.vat_amount, discount: d.discount, total: d.total, notes: d.notes, receive_stock: d.receive_stock,
    purpose: d.purpose || "stock", machine_id: d.machine_id && d.machine_id !== BU_NOT_MACHINE ? d.machine_id : null, machine_model: d.machine_model || null,
    extraction: job.extraction,
    lines: lines.map((ln) => ({ description: ln.description, product_code: ln.product_code || null, quantity: ln.quantity, unit: ln.unit, unit_price: ln.unit_price, line_total: ln.line_total,
      discount_pct: ln.discount_pct === "" ? null : ln.discount_pct,
      item_id: ln.item_id || null, new_item: ln.new_item, learn: ln.learn, unlinked_by_hand: !!ln.unlinked_by_hand, used_for: ln.used_for || null,
      low_confidence_fields: ln.low_confidence_fields || [], not_stock: !!ln.not_stock && !ln.item_id && !ln.new_item })),
  };
  const fd = new FormData();
  fd.append("payload", JSON.stringify(payload));
  if (allowDuplicates) fd.append("allow_duplicates", "true");
  if (d.source === "bill" && !editing) for (const f of job.files) fd.append("files", f.blob, f.name);
  btn.disabled = true;
  try {
    if (editing) await api(`/api/purchases/${job.editId}`, { method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify(payload) });
    else await api("/api/purchases", { method: "POST", body: fd });
  } catch (err) {
    btn.disabled = false;
    if (err.status === 409 && confirm(`${err.message} — บันทึกซ้ำอีกครั้งใช่ไหม?`)) return buSave(true);
    showErr("bnSaveError", err.message);
    return;
  }
  btn.disabled = false;
  bu.opts = null;                                        // a new supplier / item may have been made
  if (editing) { buLeaveReview(); return; }
  buRemoveJob(job, false);
  bu.notice = `บันทึกบิลแล้ว: ${d.new_vendor || d.vendor_name || "ไม่ระบุร้าน"} · ${buDmy(d.bill_date)}`;
  // a tyre bill (โชคพัฒนา "เอาล้อมา"): straight on to ยางสำรอง, where its lines wait to be matched (new tyres on the waiting rims / new
  // wheels), suggested from the sizes on the bill -- unless more bills are still waiting to be checked here (owner 18 Dec 2026)
  if (d.purpose === "tyres") bu.notice += " · บิลยาง: จับคู่เข้าสต็อกที่หน้า ยางสำรอง";
  buLeaveReview();
  if (d.purpose === "tyres" && !bu.jobs.length) goHash("#tyre-stock");
}

// ================================================================== สต็อก (#stock)
const SK_ORDER = "__order";                     // the ต้องสั่ง button
const SK_NONE = "__none__";                     // the items with no category

async function openStock() {
  showView("stock");
  showErr("skError", "");
  if (bu.stock) renderStock();                   // what was there, at once; then the fresh numbers
  await loadStock();
  if (!isNarrow()) $("skQ").focus({ preventScroll: true });          // type at once, like the vehicle search (not on a phone: the keyboard would cover the page)
}

async function buFetchStock() {
  bu.stock = await api("/api/stock");
  return bu.stock;
}

async function loadStock() {
  try { await buFetchStock(); } catch (err) { showErr("skError", `โหลดสต็อกไม่สำเร็จ: ${err.message}`); return; }
  buNeedsV16("skNeedsV16", bu.stock.ready);
  renderStock();
}

// The search: every word typed must be somewhere in the item (code, name, kind, brand, model, spec, remark, category, the bill words), in any
// order; spaces, dashes, dots and capitals do not matter -- "sc n1" = SC-N1, "6208 c3", "fuji 40a".
const skNorm = (t) => String(t || "").toLowerCase().replace(/[\s\-_.\/,()"'+*]/g, "");
const skHay = (i) => skNorm([i.code, i.name, i.kind, i.brand, i.model, i.spec, i.remark, i.category, i.location, ...(i.aliases || [])].filter(Boolean).join("|"));
const skCatKey = (i) => i.category || SK_NONE;
const skCatLabel = (k) => (k === SK_NONE ? "ไม่มีหมวด" : k);

// the categories, biggest first (the same order on the page, the paper form and the keying screen); the items in each by kind, brand, model, spec
function skCatOrder(items) {
  const n = new Map();
  for (const i of items) n.set(skCatKey(i), (n.get(skCatKey(i)) || 0) + 1);
  return [...n.keys()].sort((a, b) => (a === SK_NONE) - (b === SK_NONE) || n.get(b) - n.get(a) || a.localeCompare(b, "th"));
}

function skSortItems(items, cats) {
  const pos = new Map(cats.map((c, k) => [c, k]));
  const keys = ["kind", "brand", "model", "spec", "name"];
  return [...items].sort((a, b) => {
    const c = (pos.get(skCatKey(a)) ?? 999) - (pos.get(skCatKey(b)) ?? 999);
    if (c) return c;
    for (const k of keys) { const x = String(a[k] || "").localeCompare(String(b[k] || ""), "th", { numeric: true }); if (x) return x; }
    return 0;
  });
}

const skQtyUnit = (i) => `${buQty(i.on_hand)} ${i.unit || ""}`.trim();

function renderStock() {
  const s = bu.stock;
  if (!s) return;
  const all = s.items.filter((i) => i.active !== false);
  const cats = skCatOrder(all);
  const tokens = $("skQ").value.trim().split(/\s+/).map(skNorm).filter(Boolean);
  const found = tokens.length ? all.filter((i) => { const h = skHay(i); return tokens.every((t) => h.includes(t)); }) : all;
  const order = all.filter((i) => i.low);
  if (bu.skCat && bu.skCat !== SK_ORDER && !cats.includes(bu.skCat)) bu.skCat = "";
  if (bu.skCat === SK_ORDER && !order.length) bu.skCat = "";
  const count = (k) => found.filter((i) => (k === SK_ORDER ? i.low : skCatKey(i) === k)).length;
  const catBtn = (k, label, n) => el("button", { class: `skcat${bu.skCat === k ? " on" : ""}${k === SK_ORDER ? " order" : ""}${n ? "" : " zero"}`, type: "button",
    "aria-pressed": String(bu.skCat === k), onclick: () => { bu.skCat = bu.skCat === k && k ? "" : k; renderStock(); } }, label, el("span", { class: "n", text: String(n) }));
  fill($("skCats"), catBtn("", "ทั้งหมด", found.length), ...cats.map((k) => catBtn(k, skCatLabel(k), count(k))), order.length ? catBtn(SK_ORDER, "ต้องสั่ง", count(SK_ORDER)) : null);
  skRenderOrder(tokens.length ? [] : order);                         // while searching, the results come right under the box
  skRenderWeek();
  $("skWeek").hidden = tokens.length > 0;
  const shown = skSortItems(bu.skCat === SK_ORDER ? found.filter((i) => i.low) : bu.skCat ? found.filter((i) => skCatKey(i) === bu.skCat) : found, cats);
  fill($("skCount"), `${shown.length} รายการ${tokens.length ? ` ที่ตรงกับ “${$("skQ").value.trim()}”` : ""}`);
  if (!shown.length) {
    fill($("skList"), el("p", { class: "muted empty", text: s.items.length ? "ไม่พบรายการที่ตรงกับคำค้น — ลองพิมพ์รุ่นหรือสเปคสั้นๆ เช่น sc n1" : "ยังไม่มีรายการ — กด “+ เพิ่มรายการ” หรือบันทึกบิลซื้อของ" }));
    return;
  }
  const rows = [];
  let band = null;
  const bands = !bu.skCat || bu.skCat === SK_ORDER;
  for (const i of shown) {
    if (bands && skCatKey(i) !== band) { band = skCatKey(i); rows.push(el("tr", { class: "skband" }, el("td", { colspan: "5", text: skCatLabel(band) }))); }
    const open = () => openStockItem(i);
    rows.push(el("tr", { class: `skrow${i.low ? " low" : ""}${i.stocked === false ? " priceonly" : ""}`, tabindex: "0", role: "button", onclick: open, onkeydown: (e) => { if (e.key === "Enter") open(); } },
      el("td", { class: "small nowrap sk-code", text: i.code || "" }),
      el("td", { class: "sk-name" }, el("span", { text: i.name }), i.remark ? el("div", { class: "muted small", text: i.remark }) : null),
      el("td", { class: "r nowrap" }, i.stocked === false ? el("span", { class: "muted small", text: "เทียบราคา" }) : el("strong", { text: skQtyUnit(i) })),
      el("td", { class: "r nowrap sk-min", text: i.stocked === false || i.min_qty === null || i.min_qty === undefined ? "" : buQty(i.min_qty) }),
      el("td", { class: "r nowrap small sk-price", text: i.last ? `${buMoney(i.last.unit_cost)} ฿` : "–", title: i.last ? `${i.last.vendor || ""} ${buDmy(i.last.bill_date)}` : "" })));
  }
  fill($("skList"), el("table", { class: "lines sktable" },
    el("thead", {}, el("tr", {}, ...[["รหัส", "sk-code"], ["รายการ"], ["คงเหลือ", "r"], ["ขั้นต่ำ", "r sk-min"], ["ราคาล่าสุด", "r sk-price"]].map(([t, c]) => el("th", { class: c || "", text: t })))),
    el("tbody", {}, ...rows)));
}

// ---- ต้องสั่ง: below the minimum (no minimum: run out); the order as plain text for LINE, grouped by the shop it is usually bought at
function skRenderOrder(order) {
  const card = $("skOrder");
  card.hidden = !order.length;
  if (!order.length) return;
  const cats = skCatOrder(order), SHOW = 10, sorted = skSortItems(order, cats);
  fill(card, el("div", { class: "skorder-head" }, el("h3", { class: "section-title", text: `ต้องสั่ง (${order.length})` }),
    el("button", { class: "btn small", type: "button", text: "คัดลอกข้อความ LINE", onclick: (e) => skCopyOrder(order, e.currentTarget) })),
    el("div", { class: "skorder-list" }, ...sorted.slice(0, SHOW).map((i) => el("button", { class: "skorder-item", type: "button", onclick: () => openStockItem(i) },
      el("span", { text: i.name }), el("span", { class: "muted", text: ` เหลือ ${skQtyUnit(i)}` }))),
      order.length > SHOW ? el("button", { class: "linkbtn small", type: "button", text: `ดูทั้งหมด ${order.length} รายการ`, onclick: () => { bu.skCat = SK_ORDER; renderStock(); $("skCats").scrollIntoView({ block: "start" }); } }) : null),
    order.some((i) => i.min_qty === null || i.min_qty === undefined)
      ? el("p", { class: "muted small", text: "รายการที่ยังไม่ได้ตั้งขั้นต่ำ ขึ้นที่นี่เมื่อหมด — ตั้งขั้นต่ำได้ในหน้ารายการ (0 = ไม่ต้องสั่ง)" }) : null);
}

function skOrderText(order, today) {
  const groups = new Map();
  for (const i of skSortItems(order, skCatOrder(order))) {
    const shop = i.usual_vendor || "";
    if (!groups.has(shop)) groups.set(shop, []);
    groups.get(shop).push(i);
  }
  const shops = [...groups.keys()].sort((a, b) => (!a) - (!b) || a.localeCompare(b, "th"));
  const lines = [`ของต้องสั่ง ห้องอะไหล่ช่าง สระบุรี (${buDmy(today)})`];
  for (const shop of shops) {
    lines.push(shop || "ร้านอื่น / ยังไม่เคยซื้อ");
    for (const i of groups.get(shop)) lines.push(`- ${i.name} เหลือ ${skQtyUnit(i)}${i.last && i.last.unit_cost !== null && i.last.unit_cost !== undefined ? ` (ล่าสุด ${buMoney(i.last.unit_cost)} บาท)` : ""}`);
  }
  return lines.join("\n");
}

async function skCopyOrder(order, btn) {
  const text = skOrderText(order, bu.stock.today || todayISO());
  try { await navigator.clipboard.writeText(text); }
  catch (_) {                                                         // no clipboard (an old phone browser): show the text to copy by hand
    buOpenDialog("ข้อความสั่งของ", [el("p", { class: "muted small", text: "กดค้างที่ข้อความ แล้วเลือก คัดลอก" }), el("textarea", { class: "skcopy", rows: "14", readonly: "readonly", text })], null);
    return;
  }
  const was = btn.textContent;
  btn.textContent = "คัดลอกแล้ว";
  setTimeout(() => { btn.textContent = was; }, 1800);
}

// ---- this week's paper form: keyed or not, and the two buttons
function skRenderWeek() {
  const s = bu.stock, last = (s.sheets || [])[0], today = s.today || todayISO();
  const done = last && last.week_to >= addDaysISO(today, -6);
  fill($("skWeek"),
    el("span", { class: done ? "skweek-ok" : "skweek-due", text: done ? `ใบเบิกสัปดาห์นี้: คีย์แล้ว (${buDmy(last.week_from)} – ${buDmy(last.week_to)})`
      : `ใบเบิกสัปดาห์นี้: ยังไม่ได้คีย์${last ? ` (ล่าสุดคีย์ถึง ${buDmy(last.week_to)})` : ""}` }),
    el("span", { class: "grow" }),
    el("button", { class: "btn primary small", type: "button", text: "คีย์ใบเบิก", onclick: () => goHash("#stock-key") }),
    el("button", { class: "btn small", type: "button", text: "พิมพ์ใบ", onclick: () => goHash("#stock-sheet") }),
    el("button", { class: "btn small", type: "button", text: "นับทั้งห้อง", onclick: () => goHash("#stock-count") }),
    el("span", { class: "skweek-room muted small", text: s.room_count ? `นับทั้งห้องล่าสุด ${buDmy(s.room_count.date)} · ตรวจ ${s.room_count.checked} รายการ · ไม่ตรง ${s.room_count.differ}` : "ยังไม่เคยนับทั้งห้อง" }));
}

// one standard name per item: ชนิด + ยี่ห้อ + รุ่น + สเปค (the server builds it too; an item without a ชนิด keeps the name it was typed with)
const SK_FIELDS = [["kind", "ชนิด (เช่น แมกเนติก โอเวอร์โหลด เบรกเกอร์)", { maxlength: 60 }], ["brand", "ยี่ห้อ", { maxlength: 40 }], ["model", "รุ่น / เบอร์", { maxlength: 60 }],
  ["spec", "สเปค (เช่น 220V 40A)", { maxlength: 200 }], ["name", "ชื่อรายการ (ตั้งให้เองจาก ชนิด + ยี่ห้อ + รุ่น + สเปค · สายพานและลูกปืน: ชนิด + รุ่น ไม่ใส่ยี่ห้อ)", { wide: true, maxlength: 120 }],
  ["remark", "คำอธิบายสั้น (โชว์ใต้ชื่อ: รูมิล/รูหุน ชื่ออื่นของของชิ้นนี้)", { wide: true, maxlength: 200 }],
  ["category", "หมวด", { maxlength: 40 }], ["unit", "หน่วย", { maxlength: 20 }], ["code", "รหัส", { maxlength: 12 }], ["location", "ที่เก็บ / ชั้น", { maxlength: 60 }]];
const SK_BRAND_FREE = ["สายพาน", "ลูกปืน", "ตลับลูกปืน"];            // parts that interchange by size: named by kind + size only; the brand is a field (and a price column)
const skStandardName = (d) => (SK_BRAND_FREE.some((k) => String(d.kind || "").trim().startsWith(k)) ? [d.kind, d.model] : [d.kind, d.brand, d.model, d.spec])
  .map((x) => String(x || "").trim()).filter(Boolean).join(" ");
const SK_SHORTHAND = "รูมิล = รูวัดเป็นมิลลิเมตร · รูหุน = รูวัดเป็นหุน (1 หุน = 1/8 นิ้ว = 3.2 มม. · 1 นิ้ว = 8 หุน)";

// หมวด and หน่วย are picked from a list (the ones already used + the usual ones; the last choice types a new one). The หมวด is guessed as the parts are
// typed: first from the items of the same ชนิด already in the list (แมกเนติก -> ไฟฟ้า), then from words in the name (SK_CATEGORY_WORDS). No AI: instant.
const SK_UNITS = ["ตัว", "ชิ้น", "อัน", "ชุด", "คู่", "ลูก", "ม้วน", "เส้น", "เมตร", "ขวด", "หลอด", "กระป๋อง", "กล่อง", "แพ็ก", "ถุง", "ลิตร", "กก."];
const SK_CATEGORY_WORDS = [
  ["ท่อ-ประปา", /ท่อ|ข้อต่อ|วาล์ว|ก๊อก|เทปพันเกลียว|กาวประสานท่อ|พีวีซี|pvc/i],
  ["ไฟฟ้า", /แมกเนติก|โอเวอร์โหลด|เบรกเกอร์|เบรคเกอร์|รีเลย์|ไทเมอร์|สายไฟ|ปลั๊ก|สวิตช์|สวิทช์|หลอดไฟ|ไพลอต|ฟิวส์|เทปพันสายไฟ|เคเบิล|มอเตอร์|คอนแทค|ลูกลอย|ซ็อกเก็ต|อินเวอร์เตอร์|ตู้ไฟ|มิเตอร์|breaker|contactor|relay/i],
  ["เชื่อม-ตัด", /ลวดเชื่อม|ใบตัด|ใบเจียร|ใบเลื่อย/],
  ["โซ่", /โซ่|สเตอร์/],
  ["ลูกปืน", /ลูกปืน|bearing/i],
  ["สายพาน", /สายพาน|belt/i],
  ["น้ำมัน-จาระบี", /น้ำมัน|จาระบี|จารบี|grease/i],
  ["น้ำยา-กาว", /น้ำยา|กาว|ซิลิโคน|สเปรย์|silicone/i],
  ["นอต-สกรู", /น็อต|นอต|สกรู|แหวนรอง|โบลท์|bolt/i],
];

function skMostCommon(values) {
  const c = new Map();
  for (const v of values) if (v) c.set(v, (c.get(v) || 0) + 1);
  return [...c.entries()].sort((a, b) => b[1] - a[1])[0]?.[0] || "";
}

// {category, unit, why}: what an item with these parts most likely is
function skGuess(d) {
  const kind = String(d.kind || "").trim().toLowerCase();
  const same = kind ? (bu.stock?.items || []).filter((i) => String(i.kind || "").trim().toLowerCase() === kind) : [];
  let category = skMostCommon(same.map((i) => i.category)), why = category ? `ชนิด “${d.kind}” อยู่หมวดนี้` : "";
  if (!category) {
    const text = [d.kind, d.name, d.brand, d.model, d.spec].filter(Boolean).join(" ");
    const hit = SK_CATEGORY_WORDS.find(([, re]) => re.test(text));
    if (hit) { category = hit[0]; why = "จากคำในชื่อ"; }
  }
  return { category, unit: skMostCommon(same.map((i) => i.unit)), why };
}

const skCategories = () => [...new Set([...(bu.stock?.items || []).map((i) => i.category).filter(Boolean), ...SK_CATEGORY_WORDS.map(([c]) => c)])].sort((a, b) => a.localeCompare(b, "th"));
const skUnits = () => [...new Set([...SK_UNITS, ...(bu.stock?.items || []).map((i) => i.unit).filter(Boolean)])];

// a pick-list whose last choice types a new value ("หมวดใหม่…"); box._set(value) chooses one from code, box._touched says the person chose
function skChoice(d, key, label, values, newLabel) {
  const id = `mf_${key}`, opts = [...values];
  const sel = el("select", { id }, el("option", { value: "", text: "— เลือก —" }), ...opts.map((v) => el("option", { value: v, text: v })), el("option", { value: "__new", text: newLabel }));
  const other = el("input", { type: "text", maxlength: key === "unit" ? "20" : "40", placeholder: "พิมพ์ชื่อใหม่", "aria-label": `${label} (ใหม่)`, hidden: true });
  const hint = el("div", { class: "datecap" });
  const box = el("div", { class: "mfield" }, el("label", { for: id, text: label }), sel, other, hint);
  box._set = (v) => {
    if (v && !opts.includes(v)) { opts.push(v); sel.insertBefore(el("option", { value: v, text: v }), sel.lastChild); }
    sel.value = v || "";
    other.hidden = true;
    d[key] = v || "";
  };
  box._hint = (text) => fill(hint, text || "");
  box._touched = false;
  sel.addEventListener("change", () => {
    box._touched = true;
    box._hint("");
    if (sel.value === "__new") { other.hidden = false; other.value = ""; d[key] = ""; other.focus(); }
    else { other.hidden = true; d[key] = sel.value; }
  });
  other.addEventListener("input", () => { box._touched = true; d[key] = other.value.trim(); });
  box._set(d[key]);
  return box;
}

const SK_MOVE = [["count", "นับได้จริง"], ["in", "รับเข้า"], ["out", "เบิกออก"]];
const SK_MOVE_NAME = { in: "รับเข้า", out: "เบิกออก", count: "นับ" };
// ส่งแก่งคอย (owner, 23 Dec 2026: แก่งคอย keeps no stock yet -- its things are received at สระบุรี and sent on): an เบิกออก that says where
// it went. In ปรับยอด it is a choice of its own ("send:แก่งคอย"); the server gets kind "out" + to_branch.
const skSendBranches = () => (bu.stock && bu.stock.send_branches) || [];
function skMoveBody(item, d) {
  const send = String(d.kind).startsWith("send:") ? d.kind.slice(5) : "";
  return { item_id: item.id, ...d, kind: send ? "out" : d.kind, ...(send ? { to_branch: send } : {}) };
}

// ---- the item: everything about one part in one panel -- on hand + minimum, ปรับยอด, prices, movement history, its details, the switches
async function openStockItem(item) {
  const d = { ...item, code: item.code || "", remark: item.remark || "", kind: item.kind || "", brand: item.brand || "", model: item.model || "", spec: item.spec || "",
    category: item.category || "", unit: item.unit || "", location: item.location || "", min_qty: item.min_qty ?? "", aliases: (item.aliases || []).join(", "),
    track_out: item.track_out !== false, price_only: !!item.price_only,
    unit_sizes: Object.entries(item.unit_sizes || {}).map(([k, v]) => `${k}=${v}`).join(", ") };
  const stockedNow = item.stocked !== false;
  const adj = stockedNow ? skAdjustBox(item) : null;
  const catBox = skChoice(d, "category", "หมวด", skCategories(), "หมวดใหม่…"), unitBox = skChoice(d, "unit", "หน่วย", skUnits(), "หน่วยใหม่…");
  const check = (key, label, note) => el("label", { class: "mgcheck" }, (() => { const c = el("input", { type: "checkbox" }); c.checked = !!d[key]; c.addEventListener("change", () => { d[key] = c.checked; }); return c; })(),
    ` ${label} `, el("span", { class: "muted small", text: note }));
  const head = el("div", { class: "skitem-head" },
    el("div", {}, el("div", { class: "muted small", text: [item.code, item.category, item.usual_vendor ? `ซื้อประจำ: ${item.usual_vendor}` : null].filter(Boolean).join(" · ") }),
      stockedNow ? el("div", { class: "skitem-have" }, el("strong", { text: `มี ${skQtyUnit(item)}` }), item.low ? el("span", { class: "badge urgent", text: "ต้องสั่ง" }) : null)
        : el("div", { class: "skitem-have muted", text: "เทียบราคาเท่านั้น — ไม่เก็บสต็อก" })),
    stockedNow ? mfield(d, "min_qty", "ขั้นต่ำ (เว้นว่าง = สั่งเมื่อหมด · 0 = ไม่ต้องสั่ง)", { type: "number" }) : null);
  buOpenDialog(item.name, [
    head,
    adj,
    el("section", { class: "skitem-sec", id: "skPrices" }, el("p", { class: "muted small", text: "กำลังโหลดราคา…" })),
    el("section", { class: "skitem-sec", id: "skMoves" }),
    el("details", { class: "skitem-sec" }, el("summary", { text: "รายละเอียด (ชื่อ หมวด หน่วย คำในบิล)" }),
      el("div", { class: "mfields" }, ...SK_FIELDS.map(([k, l, o]) => (k === "category" ? catBox : k === "unit" ? unitBox : mfield(d, k, l, o))),
        el("p", { class: "muted small wide", text: SK_SHORTHAND }),
        mfield(d, "unit_sizes", "บิลมาเป็นหน่วยใหญ่ (เช่น ลัง=20 คือ 1 ลัง = 20 ของหน่วยข้างบน · คั่นด้วย ,)", { wide: true, maxlength: 200 }),
        mfield(d, "aliases", "คำที่เจอในบิลแล้วนับเป็นรายการนี้ (คั่นด้วย , — เช่น SC-N8; รุ่นเดียวกันหลายสเปคใช้คู่ เช่น TR-N2/3+12-18A)", { wide: true, maxlength: 2000 }))),
    el("div", { class: "skitem-sec" },
      check("track_out", "เบิกด้วยการติ๊ก", "(ไม่ติ๊ก = ของสิ้นเปลือง: ในใบเบิกเป็นช่อง “เหลือ” แทนช่องติ๊ก)"),
      check("price_only", "เทียบราคาเท่านั้น (ไม่เก็บสต็อก)", "(เก็บราคาไว้เทียบ แต่ไม่มียอด ไม่อยู่ในใบเบิก ไม่ขึ้นต้องสั่ง และบิลไม่รับเข้าสต็อก)"),
      el("div", { class: "pl-set-actions" }, el("button", { class: "btn small danger", type: "button", text: "ปิดใช้รายการนี้", onclick: async () => {
        if (!confirm(`ปิดใช้ “${item.name}” ใช่ไหม? (ไม่ขึ้นในสต็อกและใบเบิกอีก ประวัติและราคายังอยู่)`)) return;
        try { bu.stock = await api(`/api/stock/items/${item.id}`, jsonOpts("PATCH", { active: false })); } catch (err) { showErr("buDlgError", err.message); return; }
        bu.opts = null;
        $("buDialog").close();
        renderStock();
      } }))),
  ], async () => {
    const mv = adj && adj._pending();                  // a ปรับยอด typed but its own button not pressed: saved with the rest, not lost (taken now, so it cannot go twice)
    const body = { ...Object.fromEntries(SK_FIELDS.map(([k]) => [k, d[k]])), min_qty: d.min_qty, track_out: !!d.track_out, price_only: !!d.price_only };
    if (d.kind) delete body.name;                                  // the server builds the standard name from the parts
    body.aliases = String(d.aliases || "").split(",").map((w) => w.trim()).filter(Boolean);
    body.unit_sizes = String(d.unit_sizes || "");
    try {
      bu.stock = await api(`/api/stock/items/${item.id}`, jsonOpts("PATCH", body));
      bu.opts = null;                                  // the bill page's item list is stale now
      if (mv) bu.stock = await api("/api/stock/moves", jsonOpts("POST", mv));
    } catch (e) { if (mv) adj._release(); throw e; }
    renderStock();
  });
  for (const k of ["kind", "brand", "model", "spec"]) $(`mf_${k}`).addEventListener("input", () => skSyncName(d));
  skSyncName(d);
  skLoadPrices(item);
  skLoadMoves(item);
}

// ปรับยอด: one action, three choices -- นับได้จริง (a count) / รับเข้า / เบิกออก -- with its date and note; saved at once, the panel opens again
function skAdjustBox(item) {
  const d = { kind: "count", qty: "", move_date: todayISO(), notes: "" };
  const seg = el("div", { class: "modeswitch small", role: "tablist", "aria-label": "ปรับยอดแบบไหน" });
  const qtyBox = mfield(d, "qty", "นับได้จริง", { type: "number" });
  const paint = () => {
    for (const b of seg.children) b.classList.toggle("active", b.dataset.k === d.kind);
    qtyBox.querySelector("label").textContent = d.kind === "count" ? `นับได้จริง (${item.unit || "หน่วย"})` : `จำนวน (${item.unit || "หน่วย"})`;
  };
  seg.append(...SK_MOVE.concat(skSendBranches().map((b) => [`send:${b}`, `ส่ง${b}`]))
    .map(([k, t]) => el("button", { class: "modebtn", type: "button", role: "tab", "data-k": k, text: t, onclick: () => { d.kind = k; paint(); } })));
  const err = el("p", { class: "error", hidden: true });
  let taken = false;                                   // the typed move goes out once: by this button or by the panel's บันทึก, not both
  const save = el("button", { class: "btn small primary", type: "button", text: "บันทึกยอด", onclick: async () => {
    if (taken) return;
    taken = true;
    err.hidden = true;
    save.disabled = true;
    try { bu.stock = await api("/api/stock/moves", jsonOpts("POST", skMoveBody(item, d))); }
    catch (e) { taken = false; err.textContent = e.message; err.hidden = false; save.disabled = false; return; }
    renderStock();
    const fresh = bu.stock.items.find((i) => i.id === item.id);
    if (fresh) openStockItem(fresh);
  } });
  const box = el("details", { class: "skitem-sec skadjust" }, el("summary", { text: `ปรับยอด (${["นับได้จริง", "รับเข้า", "เบิกออก"].concat(skSendBranches().map((b) => `ส่ง${b}`)).join(" / ")})` }), seg,
    el("div", { class: "mfields" }, qtyBox, mfield(d, "move_date", "วันที่", { type: "date", caption: true }), mfield(d, "notes", "หมายเหตุ", { wide: true, maxlength: 300 })),
    err, el("div", { class: "pl-set-actions" }, save));
  box._pending = () => {
    if (taken || String(d.qty ?? "").trim() === "") return null;
    taken = true;
    save.disabled = true;
    return skMoveBody(item, d);
  };
  box._release = () => { taken = false; save.disabled = false; };
  paint();
  return box;
}

// what this item cost: the last and cheapest, shop by shop, brand by brand, and every purchase (what the เทียบราคา page showed)
async function skLoadPrices(item) {
  const box = $("skPrices");                                        // this panel's box: a late reply must not land in the next item's panel
  if (!box) return;
  let r;
  try { r = await api(`/api/stock/items/${item.id}/prices`); } catch (err) { if (box.isConnected) fill(box, el("p", { class: "error small", text: `โหลดราคาไม่สำเร็จ: ${err.message}` })); return; }
  if (!box.isConnected) return;                                     // the panel was closed (or another item opened) meanwhile
  const unit = item.unit ? `/${item.unit}` : "";
  const money = (v) => (v === null || v === undefined ? "–" : `${buMoney(v)} ฿${unit}`);
  if (!r.count) { fill(box, el("h4", { class: "section-title", text: "ราคา" }), el("p", { class: "muted small", text: "ยังไม่เคยซื้อ — ราคาจะขึ้นที่นี่เมื่อบันทึกบิลที่มีของชิ้นนี้" })); return; }
  const tbl = (cols, rows) => el("div", { class: "bu-scroll" }, el("table", { class: "lines skprice-table" }, el("thead", {}, el("tr", {}, ...cols.map((c) => el("th", { text: c })))), el("tbody", {}, ...rows)));
  const parts = [el("h4", { class: "section-title", text: "ราคา" }),
    el("div", { class: "pisum" },
      r.last ? el("div", {}, el("div", { class: "muted small", text: "ล่าสุด" }), el("strong", { class: "pibig", text: money(r.last.unit_cost) }), el("div", { class: "small", text: `${r.last.vendor || "ไม่ระบุร้าน"} · ${buDmy(r.last.bill_date)}` })) : null,
      r.lowest ? el("div", {}, el("div", { class: "muted small", text: "ถูกสุดที่เคยซื้อ" }), el("strong", { class: "pibig prlow", text: money(r.lowest.unit_cost) }), el("div", { class: "small", text: `${r.lowest.vendor || "ไม่ระบุร้าน"} · ${buDmy(r.lowest.bill_date)}` })) : null)];
  if (r.by_vendor.length > 1) parts.push(el("div", { class: "muted small", text: "แต่ละร้าน" }), tbl(["ร้าน", "ล่าสุด", "วันที่", "ซื้อ"], r.by_vendor.map((v, i) => el("tr", { class: i === 0 ? "cheapest" : "" },
    el("td", { text: v.vendor }), el("td", { class: "nowrap", text: money(v.last_cost) }), el("td", { class: "nowrap small", text: buDmy(v.last_date) }), el("td", { text: `${v.times} ครั้ง` })))));
  if (r.by_brand.length > 1) parts.push(el("div", { class: "muted small", text: "แต่ละยี่ห้อ" }), tbl(["ยี่ห้อ", "ล่าสุด", "ร้าน", "ถูกสุด"], r.by_brand.map((b, i) => el("tr", { class: i === 0 ? "cheapest" : "" },
    el("td", { text: b.brand }), el("td", { class: "nowrap", text: `${money(b.last_cost)} · ${buDmy(b.last_date)}` }), el("td", { text: b.last_vendor || "ไม่ระบุร้าน" }),
    el("td", { class: "nowrap", text: `${money(b.lowest_cost)} · ${b.lowest_vendor || "ไม่ระบุร้าน"}` })))));
  parts.push(el("details", {}, el("summary", { class: "small", text: `ประวัติการซื้อ (${r.history.length}${r.count > r.history.length ? ` จาก ${r.count}` : ""})` }),
    tbl(["วันที่", "ร้าน", "ชื่อในบิล", "จำนวน", "ต่อหน่วย"], r.history.map((h) => el("tr", {},
      el("td", { class: "nowrap small", text: buDmy(h.bill_date) }), el("td", { text: h.vendor || "–" }), el("td", { class: "muted small", text: h.description }),
      el("td", { class: "nowrap", text: `${buQty(h.quantity)} ${h.unit || ""}`.trim() }), el("td", { class: "r nowrap", text: h.unit_cost === null ? "–" : `${buMoney(h.unit_cost)} ฿` }))))));
  fill(box, ...parts);
}

async function skLoadMoves(item) {
  const box = $("skMoves");
  if (!box) return;
  let history;
  try { history = await api(`/api/stock/items/${item.id}/moves`); } catch (_) { history = []; }
  if (!box.isConnected) return;
  if (!history.length) { fill(box); return; }
  fill(box, el("details", {}, el("summary", { class: "small", text: `ความเคลื่อนไหว (${history.length})` }),
    ...history.map((m) => el("div", { class: "prhist small" }, el("span", { text: buDmy(m.move_date) }), el("span", { text: m.kind === "out" && m.to_branch ? `ส่ง${m.to_branch}` : (SK_MOVE_NAME[m.kind] || m.kind) }),
      el("strong", { text: m.kind === "count" && Number(m.qty) === 0 ? "ตรงกับระบบ" : `${m.qty > 0 ? "+" : ""}${buQty(m.qty)}` }), el("span", { class: "muted", text: [m.machine_name, m.notes].filter(Boolean).join(" · ") }),
      m.purchase_line_id ? el("span", { class: "muted", text: "จากบิล" }) : m.sheet_id ? el("span", { class: "muted", text: "จากใบเบิก" })
        : el("button", { class: "btn small danger", type: "button", text: "ลบ", onclick: async () => {
          if (!confirm("ลบรายการเคลื่อนไหวนี้ใช่ไหม?")) return;
          try { await api(`/api/stock/moves/${m.id}`, { method: "DELETE" }); } catch (err) { showErr("buDlgError", err.message); return; }
          await loadStock();
          const fresh = bu.stock && bu.stock.items.find((i) => i.id === item.id);
          if (fresh) openStockItem(fresh);
        } })))));
}

function skSyncName(d) {                       // while typing the parts, the name field shows the standard name (and cannot be typed over)
  const name = $("mf_name");
  if (!name) return;
  name.readOnly = !!String(d.kind || "").trim();
  if (name.readOnly) { d.name = skStandardName(d); name.value = d.name; }
}

// ---- "+ เพิ่มรายการ": the one add form -- one row to start, "+ เพิ่มแถว" for more; the standard name is built per row. From รอจับคู่ (fromLine) it is
// one new item, and the bill line is matched to it after the save.
async function openStockAdd({ fromLine = null } = {}) {
  if (!bu.stock) { try { await buFetchStock(); } catch (err) { showErr(fromLine ? "buError" : "skError", err.message); return; } }
  const d = { category: "" }, rows = [], list = el("div", { class: "skm" });
  let createdId = null;
  const catBox = skChoice(d, "category", "หมวด", skCategories(), "หมวดใหม่…");
  const addRow = () => {
    const f = (ph, cls, type = "text") => el("input", { type, placeholder: ph, autocomplete: "off", class: cls, "aria-label": ph, ...(type === "number" ? { min: "0", step: "any", inputmode: "decimal" } : {}) });
    const r = { kind: f("ชนิด เช่น แมกเนติก", "skm-kind"), brand: f("ยี่ห้อ", "skm-brand"), model: f("รุ่น / เบอร์", "skm-model"), spec: f("สเปค เช่น 220V", "skm-spec"),
      unit: f("หน่วย", "skm-unit"), qty: f(fromLine ? "มีตอนนี้" : "มีตอนนี้ (นับ)", "skm-qty", "number") }, name = el("div", { class: "skm-name muted small" });
    r.unit.setAttribute("list", "skmUnitList");
    const sync = () => {
      fill(name, skStandardName({ kind: r.kind.value, brand: r.brand.value, model: r.model.value, spec: r.spec.value }));
      if (rows[0] === r && !catBox._touched) { const g = skGuess({ kind: r.kind.value, brand: r.brand.value, model: r.model.value, spec: r.spec.value }); if (g.category) { catBox._set(g.category); catBox._hint(`เดาให้: ${g.category} (${g.why}) — เปลี่ยนได้`); } }
    };
    for (const k of ["kind", "brand", "model", "spec"]) r[k].addEventListener("input", sync);
    rows.push(r);
    list.append(el("div", { class: "skm-row" }, r.kind, r.brand, r.model, r.spec, r.unit, r.qty, name));
  };
  addRow();
  if (fromLine && fromLine.unit) rows[0].unit.value = fromLine.unit;
  buOpenDialog(fromLine ? "รายการใหม่จากบรรทัดในบิล" : "เพิ่มรายการ", [
    fromLine ? el("p", { class: "buwait-from", text: `ในบิล: “${fromLine.description}” · ${fromLine.vendor || "ไม่ระบุร้าน"} · ${buDmy(fromLine.bill_date)} — บันทึกแล้วบรรทัดนี้จะจับคู่กับรายการใหม่ให้` }) : null,
    el("p", { class: "muted small", text: "ใส่ชนิดอย่างน้อยในแต่ละแถว — ชื่อมาตรฐานสร้างให้เอง (โชว์ใต้แถว) รุ่นใช้เป็นคำที่เจอในบิล “มีตอนนี้” = ยอดตั้งต้น (เว้นว่างได้) ถ้ามีแถวไหนผิด ระบบบอกเลขแถวและยังไม่บันทึกอะไรเลย" }),
    el("div", { class: "mfields" }, catBox),
    el("datalist", { id: "skmUnitList" }, ...skUnits().map((u) => el("option", { value: u }))),
    list,
    fromLine ? null : el("button", { class: "btn small", type: "button", text: "+ เพิ่มแถว", onclick: () => { addRow(); rows[rows.length - 1].kind.focus(); } }),
  ], async () => {
    if (!createdId) {                                  // a retry after the link failed does not make the item twice
      const body = rows.map((r) => ({ kind: r.kind.value, brand: r.brand.value, model: r.model.value, spec: r.spec.value, unit: r.unit.value, qty: r.qty.value }));
      const r = await api("/api/stock/items/batch", jsonOpts("POST", { category: d.category, rows: body }));
      bu.stock = r;
      bu.opts = null;                                  // the bill page's item list is stale now
      createdId = (r.created_ids && r.created_ids[0]) || "made";
    }
    if (fromLine && createdId !== "made") {
      bu.wait = await buPatchLine(fromLine.id, { item_id: createdId });
      try { await buLoadOptions(); } catch (_) { bu.opts = null; }          // the list reloads when next needed
      fill($("buWaitNote"), `สร้างรายการใหม่และจับคู่แล้ว: “${fromLine.description}”`);
      renderWaiting();
    }
    if (!$("stockView").hidden) renderStock();
  });
  rows[0].kind.focus();
}


// ================================================================== the dialog
function buOpenDialog(title, nodes, onSave) {
  $("buDlgTitle").textContent = title;
  fill($("buDlgBody"), ...nodes);
  showErr("buDlgError", "");
  bu.dlgSave = onSave;
  $("buDlgSave").hidden = !onSave;
  $("buDlgSave").disabled = false;
  $("buDlgCancel").textContent = onSave ? "ยกเลิก" : "ปิด";
  $("buDialog").showModal();
}

async function buDialogSave() {
  const btn = $("buDlgSave");
  if (!bu.dlgSave || btn.disabled) return;
  btn.disabled = true;
  try {
    await bu.dlgSave();
  } catch (err) {
    showErr("buDlgError", err.message);
    btn.disabled = false;
    return;
  }
  $("buDialog").close();
}

// ================================================================== init
function initBuy() {
  for (const id of ["buQ", "buVendor", "buBranch", "buPeriod"]) $(id).addEventListener(id === "buQ" ? "input" : "change", renderPurchases);
  const drop = $("bnDrop"), input = $("bnInput");
  drop.addEventListener("click", () => input.click());
  drop.addEventListener("keydown", (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); input.click(); } });
  input.addEventListener("change", () => { buAddFiles([...input.files]); input.value = ""; });
  drop.addEventListener("dragover", (e) => { e.preventDefault(); drop.classList.add("over"); });
  drop.addEventListener("dragleave", () => drop.classList.remove("over"));
  drop.addEventListener("drop", (e) => { e.preventDefault(); drop.classList.remove("over"); buAddFiles([...e.dataTransfer.files]); });
  for (const r of document.querySelectorAll("input[name=bnMode]")) r.addEventListener("change", buRenderPick);
  $("bnRead").addEventListener("click", buStartJobs);
  for (const b of document.querySelectorAll("#bnPurposes [data-purpose]")) b.addEventListener("click", () => buSetPurpose(b.dataset.purpose));
  buSetPurpose("stock");
  $("bnManual").addEventListener("click", async () => {
    if (!bu.opts) { try { await buLoadOptions(); } catch (err) { showErr($("purchasesView").contains($("bnUpload")) ? "buError" : "bnError", err.message); return; } }     // pressed before the page finished loading
    const job = { id: bu.nextId++, files: [], status: "ready", error: "", t0: null, extraction: null, server: null, review: buMakeReview(null, bu.purpose), manual: true, purpose: bu.purpose };
    bu.jobs.push(job);
    buBadge();
    buOpenJob(job);
  });
  $("bnAddLine").addEventListener("click", () => { bu.cur.review.lines.push(buBlankLine()); buRenderLines(); });
  $("bnBack").addEventListener("click", buLeaveReview);
  $("bnDiscard").addEventListener("click", () => {
    if (!bu.cur) return;
    const j = bu.cur;
    if (j.editId) { if (confirm("ยกเลิกการแก้ไข (ไม่เปลี่ยนอะไรในบิลนี้) ใช่ไหม?")) buLeaveReview(); return; }
    if (confirm("ทิ้งบิลนี้ทั้งใบ (ยังไม่ได้บันทึก) ใช่ไหม?")) { buRemoveJob(j, false); buLeaveReview(); }
  });
  $("bnSave").addEventListener("click", () => buSave(false));
  $("skQ").addEventListener("input", renderStock);
  $("skQ").addEventListener("keydown", (e) => { if (e.key === "Escape" && $("skQ").value) { $("skQ").value = ""; renderStock(); } });
  $("skAdd").addEventListener("click", () => openStockAdd());
  $("shPrint").addEventListener("click", skPrintSheet);
  $("shXlsx").addEventListener("click", (e) => skSheetXlsx(e.currentTarget));
  $("shBack").addEventListener("click", () => goHash("#stock"));
  $("kyBack").addEventListener("click", () => goHash("#stock"));
  $("kySave").addEventListener("click", () => skKeySave(false));
  $("rcBack").addEventListener("click", () => goHash("#stock"));
  $("rcSave").addEventListener("click", rcCheck);
  $("rcQ").addEventListener("input", () => { if (bu.room) { bu.room.q = $("rcQ").value; rcFilter(); } });
  $("buDlgCancel").addEventListener("click", () => $("buDialog").close());
  $("buViewerClose").addEventListener("click", () => $("buViewer").close());
  $("buViewer").addEventListener("click", (e) => { if (e.target === $("buViewer")) $("buViewer").close(); });          // a click on the dim area closes it
  $("buViewer").addEventListener("close", () => fill($("buViewerBody")));
  $("buDlgSave").addEventListener("click", buDialogSave);
  initTruckParts();
  // bills read but not saved live in this page only: warn before a refresh or closing the tab throws them away
  window.addEventListener("beforeunload", (e) => { if (bu.jobs.some((j) => j.status !== "error") || skKeyTyped()) { e.preventDefault(); e.returnValue = ""; } });
}


// ================================================================== the weekly paper form (#stock-sheet) and keying it (#stock-key)
// ONE form, ใบเบิกอะไหล่ประจำสัปดาห์ (owner, 3 Dec 2026), A4 portrait, exactly two pages: every stocked part, grouped by category in the stock page's
// order, two columns of rows a page. A part: รหัส · รายการ · มี · six tick boxes (1 tick = 1 piece taken) · "เกิน 6". A consumable (track_out = false:
// welding rod, discs, chain ...): one "เหลือ ____" box (what is left on the shelf). Each category band has a blank second line (the owner writes the
// Burmese there). Price-only and inactive items are not printed. The rows are laid out here, column by column, so the paper is always two pages.
const SHEET_BOXES = 6;
const SP = { page1: 247, page2: 225, rowMax: 7, band: 1.55 };            // mm of rows a column holds on page 1 / page 2 (under the headers, above the footer); a band = 1.55 rows

function skSheetItems() {
  const items = bu.stock.items.filter((i) => i.active !== false && !i.price_only);
  return skSortItems(items, skCatOrder(items));
}

// [[col, col], [col, col]]: the items (and the category bands) of each column of the two pages, and the row height in mm that makes them fit
function skSheetLayout(items) {
  const entries = [];
  let cat = null;
  for (const i of items) {
    if (skCatKey(i) !== cat) { cat = skCatKey(i); entries.push({ band: skCatLabel(cat) }); }
    entries.push({ item: i });
  }
  const units = entries.reduce((s, e) => s + (e.band ? SP.band : 1), 0);
  let row = Math.min(SP.rowMax, (2 * (SP.page1 + SP.page2)) / (units + 6));
  for (let tries = 0; tries < 40; tries++, row *= 0.97) {
    const caps = [SP.page1, SP.page1, SP.page2, SP.page2].map((mm) => mm / row);
    const cols = [[], [], [], []];
    let c = 0, used = 0, band = null, ok = true;
    for (const e of entries) {
      if (e.band) band = e.band;
      const need = e.band ? SP.band + 1 : 1;                 // a band goes with its first row: never alone at the foot of a column
      if (used + need > caps[c]) {
        if (++c > 3) { ok = false; break; }
        used = 0;
        if (!e.band) { cols[c].push({ band: `${band} (ต่อ)`, cont: true }); used += SP.band; }      // a category carried to the next column is named again
      }
      cols[c].push(e);
      used += e.band ? SP.band : 1;
    }
    if (ok) return { pages: [[cols[0], cols[1]], [cols[2], cols[3]]], row };
  }
  return null;
}

async function openStockSheet() {
  showView("sheet");
  showErr("shError", "");
  try { await buFetchStock(); } catch (err) { showErr("shError", `โหลดสต็อกไม่สำเร็จ: ${err.message}`); return; }
  renderStockSheet();
}

function renderStockSheet() {
  if (!bu.stock) return;
  const items = skSheetItems(), layout = skSheetLayout(items), today = buDmy(bu.stock.today || todayISO());
  if (!layout) { showErr("shError", `รายการเยอะเกินกว่าจะลงกระดาษ 2 หน้า (${items.length} รายการ)`); return; }
  const { pages, row } = layout;
  const blank = (w) => el("span", { class: "ss-blank", style: `min-width:${w}` });
  const box = (cls = "") => el("span", { class: `ss-box${cls ? ` ${cls}` : ""}` });
  const colHead = () => el("div", { class: "sp-row sp-colhead" }, el("span", { class: "sp-code", text: "รหัส" }), el("span", { class: "sp-name", text: "รายการ" }),
    el("span", { class: "sp-have", text: "มี" }), el("span", { class: "sp-ticks", text: "ติ๊ก 1 ช่อง = 1 ชิ้น" }), el("span", { class: "sp-more", text: "เกิน 6" }));
  const line = (e) => {
    if (e.band) return el("div", { class: "sp-band" }, el("div", { class: "sp-band-name", text: e.band }), el("div", { class: "sp-band-blank" }));
    const i = e.item;
    return el("div", { class: "sp-row" }, el("span", { class: "sp-code", text: i.code || "" }), el("span", { class: "sp-name", text: i.name }),
      el("span", { class: "sp-have", text: buQty(i.on_hand) }),
      i.track_out === false ? el("span", { class: "sp-left" }, "เหลือ ", el("span", { class: "sp-left-line" }), ` ${i.unit || ""}`)
        : el("span", { class: "sp-ticks" }, ...Array.from({ length: SHEET_BOXES }, () => box())),
      i.track_out === false ? null : el("span", { class: "sp-more" }, box("wide")));
  };
  const cols = (pair) => el("div", { class: "sp-cols" }, ...pair.map((col) => el("div", { class: "sp-col" }, colHead(), ...col.map(line))));
  const page1 = el("div", { class: "sp-page" },
    el("div", { class: "sp-head" }, el("h1", { text: "ใบเบิกอะไหล่ประจำสัปดาห์" }),
      el("div", { class: "ss-meta" }, "สัปดาห์ที่ ", blank("26mm"), " ถึง ", blank("26mm"), "   ช่าง ", blank("40mm"), "   สาขา ", blank("24mm"), "   หน้า 1/2"),
      el("p", { class: "ss-how", text: "ติ๊ก 1 ช่อง = 1 ชิ้นที่หยิบ · เกิน 6 ชิ้น เขียนจำนวนในช่อง “เกิน 6” · ของสิ้นเปลือง: เขียนที่เหลือบนชั้นในช่อง “เหลือ” ทุกสิ้นสัปดาห์ · ของที่ไม่มีในรายการ เขียนท้ายหน้า 2 · ไม่ต้องเขียนวัน" })),
    cols(pages[0]));
  const page2 = el("div", { class: "sp-page" },
    el("div", { class: "sp-head small" }, el("div", { class: "ss-meta" }, el("strong", { text: "ใบเบิกอะไหล่ประจำสัปดาห์ (ต่อ)" }), "   สัปดาห์ที่ ", blank("26mm"), " ถึง ", blank("26mm"), "   หน้า 2/2")),
    cols(pages[1]),
    el("div", { class: "sp-foot" },
      el("table", { class: "sp-xtable" }, el("thead", {}, el("tr", {}, el("th", { text: "ของที่ไม่มีในรายการ (เขียนชื่อ/รุ่น)" }), el("th", { text: "จำนวน" }), el("th", { text: "ใช้กับ" }))),
        el("tbody", {}, ...Array.from({ length: 3 }, () => el("tr", { class: "sp-xrow" }, el("td"), el("td"), el("td"))))),
      el("div", { class: "ss-foot" }, el("span", {}, "ลายเซ็นช่าง ", blank("45mm")), el("span", {}, "คีย์ลงระบบแล้ว ", box(), "  วันที่ ", blank("24mm"), "  ผู้คีย์ ", blank("30mm")),
        el("span", { class: "ss-stamp", text: `พิมพ์ ${today} · “มี” = จำนวนในระบบตอนพิมพ์` }))));
  const paper = el("div", { class: "stocksheet sp", style: `--sp-row:${row.toFixed(2)}mm` }, page1, page2);
  fill($("shPaper"), paper);
  const consumables = items.filter((i) => i.track_out === false).length;
  fill($("shCount"), `${items.length} รายการ (ติ๊ก ${items.length - consumables} · ช่อง “เหลือ” ${consumables}) · กระดาษ A4 แนวตั้ง 2 หน้า`);
}

// the same paper as an Excel file (owner, 6 Dec 2026: printing from Excel keeps the layout). The items go in this page's order, so the paper and
// the keying screen still agree; the server only lays them out (app/stock_sheet_xlsx.py).
async function skSheetXlsx(btn) {
  if (!bu.stock) return;
  showErr("shError", "");
  // bearings: the model alone (UCF208-24 says what it is; owner, 6 Dec 2026: "no need to write the type")
  const items = skSheetItems().map((i) => { const category = skCatLabel(skCatKey(i));
    return { code: i.code || "", name: category === "ลูกปืน" && i.model ? i.model : i.name, have: buQty(i.on_hand), unit: i.unit || "", left: i.track_out === false, category }; });
  const printed = buDmy(bu.stock.today || todayISO());
  btn.disabled = true;
  try {
    const res = await fetch("/api/stock/sheet.xlsx", { method: "POST", headers: { "Content-Type": "application/json", "X-App-Token": state.token },
      body: JSON.stringify({ items, printed, burmese: $("shMy").checked }) });
    if (!res.ok) { let msg = `HTTP ${res.status}`; try { msg = (await res.json()).detail || msg; } catch (e) { /* not json */ } throw new Error(msg); }
    const u = URL.createObjectURL(await res.blob());
    const a = el("a", { href: u, download: `ใบเบิกอะไหล่ประจำสัปดาห์ ${printed.replace(/\//g, "-")}.xlsx` });
    document.body.append(a); a.click(); a.remove();
    setTimeout(() => URL.revokeObjectURL(u), 5000);
  } catch (err) { showErr("shError", `ดาวน์โหลดไม่สำเร็จ: ${err.message}`); }
  finally { btn.disabled = false; }
}

function skPrintSheet() {
  document.body.classList.add("printing-sheet");
  const done = () => { document.body.classList.remove("printing-sheet"); window.removeEventListener("afterprint", done); };
  window.addEventListener("afterprint", done);
  window.print();
}

// ---- คีย์ใบเบิก: the paper typed in on one screen, in the paper's order. One box a part: "เบิก" (the ticks added up; blank = none taken) or, for a
// consumable, "เหลือ" (what was left on the shelf; blank = not counted, nothing written). Saved in one go, all dated the week's end; a bad row
// saves nothing and is named. Keying a week that shares a day with one keyed before asks first, then replaces it.
const skKeyTyped = () => !!(bu.key && Object.values(bu.key.vals).some((v) => String(v).trim() !== ""));

async function openStockKey() {
  showView("stockKey");
  showErr("kyError", "");
  $("kySave").disabled = true;
  try { await buFetchStock(); } catch (err) { fill($("kyList")); fill($("kyHead")); fill($("kySum")); showErr("kyError", `โหลดสต็อกไม่สำเร็จ: ${err.message} — กดรีเฟรชหน้า`); return; }
  $("kySave").disabled = false;
  if (!bu.key) {
    const today = bu.stock.today || todayISO(), last = (bu.stock.sheets || [])[0];
    let from = last ? addDaysISO(last.week_to, 1) : addDaysISO(today, -6);
    if (from > today || from < addDaysISO(today, -27)) from = addDaysISO(today, -6);
    bu.key = { week_from: from, week_to: today, mechanic: "", vals: {} };
  }
  renderStockKey();
}

function renderStockKey() {
  const k = bu.key, items = skSheetItems();
  fill($("kyHead"), el("div", { class: "mfields" },
    mfield(k, "week_from", "สัปดาห์ที่ (วันแรก)", { type: "date", caption: true }), mfield(k, "week_to", "ถึง (วันสุดท้าย — วันที่ลงในระบบ)", { type: "date", caption: true }),
    mfield(k, "mechanic", "ช่าง", { maxlength: 60 })));
  const inputs = [];
  const rows = [];
  let cat = null;
  for (const i of items) {
    if (skCatKey(i) !== cat) { cat = skCatKey(i); rows.push(el("div", { class: "kyband", text: skCatLabel(cat) })); }
    const left = i.track_out === false;
    const x = el("input", { type: "text", inputmode: "decimal", autocomplete: "off", placeholder: left ? "เหลือ" : "เบิก", "aria-label": `${left ? "เหลือ" : "เบิก"} ${i.name}` });
    x.value = k.vals[i.id] ?? "";
    x.addEventListener("input", () => { k.vals[i.id] = x.value; skKeySum(); });
    x.addEventListener("keydown", (e) => { if (e.key === "Enter") { e.preventDefault(); const n = inputs[inputs.indexOf(x) + 1]; if (n) n.focus(); else $("kySave").focus(); } });
    inputs.push(x);
    rows.push(el("label", { class: `kyrow${left ? " left" : ""}` }, el("span", { class: "ky-code", text: i.code || "" }), el("span", { class: "ky-name", text: i.name }),
      el("span", { class: "ky-have muted small", text: `มี ${skQtyUnit(i)}` }), el("span", { class: "ky-in" }, x, el("span", { class: "ky-tag small", text: left ? "เหลือ" : "เบิก" }))));
  }
  fill($("kyList"), ...rows);
  skKeySum();
}

function skKeySum() {
  if (!bu.key) return;
  const n = Object.values(bu.key.vals).filter((v) => String(v).trim() !== "").length;
  fill($("kySum"), n ? `ใส่แล้ว ${n} แถว` : "ยังไม่ได้ใส่");
}

async function skKeySave(replace) {
  const btn = $("kySave");
  if (btn.disabled) return;
  if (!bu.key || !bu.stock) { showErr("kyError", "โหลดสต็อกไม่สำเร็จ — กดรีเฟรชหน้า"); return; }
  showErr("kyError", "");
  const k = bu.key, items = skSheetItems();
  const rows = items.filter((i) => String(k.vals[i.id] ?? "").trim() !== "")
    .map((i) => ({ item_id: i.id, [i.track_out === false ? "left" : "out"]: String(k.vals[i.id]).trim() }));
  btn.disabled = true;
  let r;
  try { r = await api("/api/stock/sheets", jsonOpts("POST", { week_from: k.week_from, week_to: k.week_to, mechanic: k.mechanic, rows, replace })); }
  catch (err) {
    btn.disabled = false;
    if (err.status === 409 && confirm(`${err.message}\n\nกด ตกลง = ใช้ใบนี้แทนใบเดิม (ตัวเลขของใบเดิมถูกเอาออกทั้งหมด)\nกด ยกเลิก = กลับไปแก้วันที่`)) return skKeySave(true);
    showErr("kyError", err.message);
    return;
  }
  btn.disabled = false;
  bu.stock = r;
  bu.key = null;
  if (r.negative && r.negative.length) alert(`บันทึก ${r.written} รายการแล้ว\nแต่ของเหล่านี้ในระบบติดลบ (เช็คว่านับยอดหรือจำนวนที่ติ๊กถูกไหม):\n- ${r.negative.join("\n- ")}`);
  goHash("#stock");
}


// ================================================================== นับทั้งห้อง (#stock-count)
// The whole room on one screen, in the paper's order (owner, 23 Dec 2026: "only write those that don't match, counting the whole room would be
// tedious" -- one button for the whole room). Every stocked item with what the records say is there on the count's date and one box: a number is
// typed ONLY where the shelf differs (0 = none there). One save: the typed items are counts (like ปรับยอด › นับได้จริง); every other item is
// written as checked and matching -- its quantity is kept, never zeroed. An item the records show below nothing cannot "match" and is named
// until it is counted. What is typed is kept on this device until it is saved, so a locked phone or a refresh loses nothing.
const RC_KEY = "icebox.stockCount";
const rc = { rows: new Map(), inputs: [] };           // item id -> { item, row, input, diff } of the page as drawn

function rcDraft() {
  try { const d = JSON.parse(localStorage.getItem(RC_KEY) || "null"); return d && typeof d === "object" && d.vals && typeof d.vals === "object" ? d : null; } catch (_) { return null; }
}
function rcKeep() {
  const r = bu.room;
  try { localStorage.setItem(RC_KEY, JSON.stringify({ date: r.date, counter: r.counter, vals: r.vals })); } catch (_) { /* a full or private store: the page still holds it */ }
}
const rcTyped = () => !!(bu.room && Object.values(bu.room.vals).some((v) => String(v).trim() !== ""));

// one row's state: { typed, bad, val, have, d } -- d = counted minus the records (below 0 = ขาด, above = เกิน)
function rcState(i) {
  const raw = String(bu.room.vals[i.id] ?? "").trim(), have = Number(bu.room.have[i.id] || 0);
  if (raw === "") return { typed: false, have };
  const val = Number(raw.replace(/,/g, ""));
  if (!/^[\d.,]+$/.test(raw) || !Number.isFinite(val) || val < 0) return { typed: true, bad: true, have };
  return { typed: true, val, have, d: Math.round((val - have) * 10000) / 10000 };
}
const rcPrice = (i) => (i.last && i.last.unit_cost !== null && i.last.unit_cost !== undefined ? Number(i.last.unit_cost) : null);

async function openStockCount() {
  showView("stockCount");
  showErr("rcError", "");
  $("rcSave").disabled = true;
  try {
    await buFetchStock();
    if (!bu.room) {
      const d = rcDraft(), today = bu.stock.today || todayISO();
      bu.room = { date: d && /^\d{4}-\d{2}-\d{2}$/.test(d.date || "") && d.date <= today ? d.date : today, counter: (d && d.counter) || "", vals: d ? d.vals : {}, have: {}, q: "", only: false };
    }
    await rcFetchShelf();
  } catch (err) { fill($("rcList")); fill($("rcKpis")); fill($("rcCats")); showErr("rcError", `โหลดสต็อกไม่สำเร็จ: ${err.message} — กดรีเฟรชหน้า`); return; }
  $("rcSave").disabled = false;
  $("rcQ").value = bu.room.q;
  renderStockCount();
}

// what the records say is on the shelf on the count's date (a count keyed the day after still compares with that day)
async function rcFetchShelf() {
  const r = await api(`/api/stock/room?date=${encodeURIComponent(bu.room.date)}`);
  bu.room.have = r.have || {};
  bu.room.date = r.date;
}

function renderStockCount() {
  const r = bu.room, items = skSheetItems();
  const date = el("input", { type: "date", id: "rcDate", max: bu.stock.today || todayISO() });
  date.value = r.date;
  date.addEventListener("change", async () => {
    if (!date.value || date.value === r.date) return;
    const was = r.date;
    r.date = date.value;
    showErr("rcError", "");
    try { await rcFetchShelf(); } catch (err) { r.date = was; showErr("rcError", err.message); }
    rcKeep();
    renderStockCount();
  });
  const who = el("input", { type: "text", id: "rcWho", maxlength: "60", autocomplete: "off" });
  who.value = r.counter;
  who.addEventListener("input", () => { r.counter = who.value; rcKeep(); });
  fill($("rcHead"), el("div", { class: "mfield" }, el("label", { for: "rcDate", text: "วันที่นับ" }), date), el("div", { class: "mfield" }, el("label", { for: "rcWho", text: "ผู้นับ" }), who));
  rc.rows = new Map();
  rc.inputs = [];
  const blocks = [];
  let cat = null, cols = null;
  for (const i of items) {
    if (skCatKey(i) !== cat) {
      cat = skCatKey(i);
      cols = el("div", { class: "rccols" });
      blocks.push(el("section", { class: "rcblock", "data-cat": cat }, el("div", { class: "rcband" }, el("span", { text: skCatLabel(cat) }), el("span", { class: "rcband-n muted small" })), cols));
    }
    const x = el("input", { type: "text", inputmode: "decimal", autocomplete: "off", placeholder: "นับได้", "aria-label": `นับได้ ${i.name}` });
    x.value = r.vals[i.id] ?? "";
    x.addEventListener("input", () => { if (x.value.trim() === "") delete r.vals[i.id]; else r.vals[i.id] = x.value; rcKeep(); rcPaintRow(i.id); rcSum(); });
    x.addEventListener("keydown", (e) => {
      const step = e.key === "Enter" || e.key === "ArrowDown" ? 1 : e.key === "ArrowUp" ? -1 : 0;
      if (!step) return;
      e.preventDefault();
      const shown = rc.inputs.filter((n) => !n.closest("[hidden]")), n = shown[shown.indexOf(x) + step];
      if (n) { n.focus(); n.select(); } else if (step > 0) $("rcSave").focus();
    });
    const diff = el("span", { class: "rc-diff" });
    const row = el("label", { class: "rcrow" }, el("span", { class: "rc-name" }, el("span", { class: "rc-code", text: i.code || "" }), i.name),
      el("span", { class: "rc-have" }), el("span", { class: "rc-in" }, x), diff);
    rc.rows.set(i.id, { item: i, row, input: x, diff, block: blocks[blocks.length - 1] });
    rc.inputs.push(x);
    cols.append(row);
  }
  fill($("rcList"), ...(blocks.length ? blocks : [el("p", { class: "muted empty", text: "ยังไม่มีรายการในสต็อก" })]));
  const jump = (k) => { const b = blocks.find((n) => n.dataset.cat === k); if (b) b.scrollIntoView({ block: "start", behavior: "smooth" }); };
  fill($("rcCats"), ...blocks.map((b) => el("button", { class: "skcat", type: "button", "data-cat": b.dataset.cat, onclick: () => jump(b.dataset.cat) }, skCatLabel(b.dataset.cat), el("span", { class: "n" }))),
    el("button", { class: `skcat rc-only${r.only ? " on" : ""}`, type: "button", "aria-pressed": String(r.only), onclick: (e) => { r.only = !r.only; e.currentTarget.classList.toggle("on", r.only); e.currentTarget.setAttribute("aria-pressed", String(r.only)); rcFilter(); } }, "เฉพาะที่ใส่แล้ว", el("span", { class: "n", id: "rcOnlyN" })));
  for (const id of rc.rows.keys()) rcPaintRow(id);
  rcSum();
  rcFilter();
}

function rcPaintRow(id) {
  const o = rc.rows.get(id);
  if (!o) return;
  const i = o.item, s = rcState(i);
  o.row.className = `rcrow${!s.typed ? (s.have < 0 ? " minus" : "") : s.bad ? " bad" : s.d === 0 ? " same" : s.d < 0 ? " short" : " over"}`;
  const have = o.row.querySelector(".rc-have");
  have.textContent = `${buQty(s.have)} ${i.unit || ""}`.trim();
  o.diff.textContent = !s.typed ? (s.have < 0 ? "ติดลบ ต้องนับ" : "") : s.bad ? "ไม่ใช่ตัวเลข" : s.d === 0 ? "ตรง" : s.d < 0 ? `ขาด ${buQty(-s.d)}` : `เกิน ${buQty(s.d)}`;
}

// the numbers of the whole count: what is typed, how it differs, what it is worth at the last price paid. What is short and what is over are
// added up apart, never netted: a box too many of one thing does not make up for a part missing of another.
function rcTotals() {
  const t = { total: 0, typed: 0, same: 0, bad: [], short: [], over: [], minus: [], lost: 0, extra: 0, noPrice: 0 };
  for (const i of skSheetItems()) {
    const s = rcState(i);
    t.total++;
    if (!s.typed) { if (s.have < 0) t.minus.push(i); continue; }
    t.typed++;
    if (s.bad) { t.bad.push(i); continue; }
    if (s.d === 0) { t.same++; continue; }
    (s.d < 0 ? t.short : t.over).push({ item: i, ...s });
    const price = rcPrice(i);
    if (price === null) t.noPrice++; else if (s.d < 0) t.lost += price * s.d; else t.extra += price * s.d;
  }
  t.rest = t.total - t.typed - t.minus.length;                 // saved as checked and matching
  return t;
}

function rcSum() {
  if (!bu.room) return;
  const t = rcTotals();
  const tile = (cls, label, big, small) => el("div", { class: `rckpi${cls ? ` ${cls}` : ""}` }, el("div", { class: "rckpi-l", text: label }), el("div", { class: "rckpi-n" }, big, small ? el("small", { text: ` ${small}` }) : null));
  fill($("rcKpis"),
    tile("", "ทั้งห้อง", String(t.total), `รายการ · ใส่แล้ว ${t.typed}`),
    tile(t.short.length ? "bad" : "", "ขาด", String(t.short.length), `รายการ · ${buMoney(t.lost)} บาท`),
    tile(t.over.length ? "over" : "", "เกิน", String(t.over.length), `รายการ · ${buMoney(t.extra)} บาท`),
    tile("ok", "ที่เหลือ = ตรง", String(t.rest + t.same), "รายการ"),
    t.short.length + t.over.length ? el("div", { class: "rckpi-note muted small", text: `มูลค่าคิดจากราคาซื้อล่าสุด${t.noPrice ? ` · ${t.noPrice} รายการที่ไม่ตรงยังไม่มีราคาซื้อ` : ""}` }) : null);
  const per = new Map();
  for (const o of rc.rows.values()) { const k = skCatKey(o.item), c = per.get(k) || { n: 0, typed: 0 }; c.n++; if (rcState(o.item).typed) c.typed++; per.set(k, c); }
  for (const b of $("rcCats").querySelectorAll("[data-cat]")) { const c = per.get(b.dataset.cat) || { n: 0, typed: 0 }; b.querySelector(".n").textContent = c.typed ? `${c.typed}/${c.n}` : String(c.n); b.classList.toggle("part", c.typed > 0); }
  for (const b of $("rcList").querySelectorAll(".rcblock")) { const c = per.get(b.dataset.cat) || { n: 0, typed: 0 }; b.querySelector(".rcband-n").textContent = c.typed ? `${c.n} รายการ · ใส่แล้ว ${c.typed}` : `${c.n} รายการ`; }
  const only = $("rcOnlyN");
  if (only) only.textContent = String(t.typed);
  fill($("rcSum"), el("strong", { text: t.typed ? `ใส่แล้ว ${t.typed} รายการ` : "ยังไม่ได้ใส่" }), ` · ที่เหลือ ${t.rest} รายการ บันทึกว่าตรง คงยอดเดิม`,
    t.minus.length ? el("span", { class: "rc-warn", text: ` · ติดลบ ${t.minus.length} รายการ ต้องใส่จำนวนที่นับได้` }) : null);
}

// the search box and "เฉพาะที่ใส่แล้ว": rows (and a หมวด with none left) are hidden, never removed -- what is typed stays
function rcFilter() {
  const r = bu.room, tokens = r.q.trim().split(/\s+/).map(skNorm).filter(Boolean);
  for (const o of rc.rows.values()) {
    const h = tokens.length ? skHay(o.item) : "";
    o.row.hidden = (tokens.length && !tokens.every((t) => h.includes(t))) || (r.only && !rcState(o.item).typed);
  }
  for (const b of $("rcList").querySelectorAll(".rcblock")) b.hidden = !b.querySelector(".rcrow:not([hidden])");
}

// ตรวจก่อนบันทึก: only what differs is listed; the rest is said in one line, and saved with one button
function rcCheck() {
  if (!bu.room || !bu.stock || $("rcSave").disabled) return;
  showErr("rcError", "");
  const r = bu.room, t = rcTotals();
  if (t.bad.length) {
    showErr("rcError", `จำนวนไม่ใช่ตัวเลข: ${t.bad.map((i) => `${i.code || ""} ${i.name}`.trim()).join(", ")}`);
    const first = rc.rows.get(t.bad[0].id);
    if (first) { r.q = ""; r.only = false; $("rcQ").value = ""; rcFilter(); first.input.focus(); }
    return;
  }
  const d = { rest: true };
  const differ = [...t.short, ...t.over].sort((a, b) => a.d - b.d);
  const worth = (x) => { const p = rcPrice(x.item); return p === null ? null : p * x.d; };
  const rest = el("input", { type: "checkbox", id: "rcRest" });
  rest.checked = true;
  const chips = el("div", { class: "rcchips" });
  const paint = () => fill(chips, el("span", { class: "rcchip short", text: `ขาด ${t.short.length}` }), el("span", { class: "rcchip over", text: `เกิน ${t.over.length}` }),
    el("span", { class: "rcchip ok", text: `ตรง ${t.same + (d.rest ? t.rest : 0)}` }), d.rest && !t.minus.length ? null : el("span", { class: "rcchip", text: `ยังไม่ตรวจ ${t.minus.length + (d.rest ? 0 : t.rest)}` }));
  rest.addEventListener("change", () => { d.rest = rest.checked; paint(); });
  paint();
  buOpenDialog(`ตรวจก่อนบันทึก · นับทั้งห้อง ${buDmy(r.date)}`, [
    el("p", { class: "muted small", text: "ยอดในระบบจะถูกปรับเป็นจำนวนที่นับได้ ลงวันที่นับ · ผลต่างทุกรายการเก็บไว้ในความเคลื่อนไหวของรายการนั้น" }),
    chips,
    differ.length ? el("div", { class: "bu-scroll" }, el("table", { class: "lines rctable" },
      el("thead", {}, el("tr", {}, ...[["รหัส"], ["รายการที่ไม่ตรง"], ["ในระบบ", "r"], ["นับได้", "r"], ["ผลต่าง", "r"], ["มูลค่า (บาท)", "r"]].map(([h, c]) => el("th", { class: c || "", text: h })))),
      el("tbody", {}, ...differ.map((x) => el("tr", {}, el("td", { class: "small muted nowrap", text: x.item.code || "" }), el("td", { text: x.item.name }),
        el("td", { class: "r nowrap", text: `${buQty(x.have)} ${x.item.unit || ""}`.trim() }), el("td", { class: "r nowrap" }, el("strong", { text: buQty(x.val) }), ` ${x.item.unit || ""}`),
        el("td", { class: `r nowrap ${x.d < 0 ? "rc-short" : "rc-over"}`, text: x.d < 0 ? `ขาด ${buQty(-x.d)}` : `เกิน ${buQty(x.d)}` }),
        el("td", { class: `r nowrap ${worth(x) === null ? "muted" : x.d < 0 ? "rc-short" : "rc-over"}`, text: worth(x) === null ? "ไม่มีราคา" : buMoney(worth(x)) })))),
      el("tfoot", {},
        el("tr", {}, el("td", { colspan: "5" }, el("strong", { text: "มูลค่าที่ขาด" }), t.noPrice ? el("span", { class: "muted small", text: ` (ราคาซื้อล่าสุด · ไม่รวม ${t.noPrice} รายการที่ยังไม่มีราคา)` }) : null),
          el("td", { class: "r nowrap rc-short", text: buMoney(t.lost) })),
        el("tr", {}, el("td", { colspan: "5" }, el("strong", { text: "มูลค่าที่เกิน" })), el("td", { class: "r nowrap rc-over", text: buMoney(t.extra) })))))
      : el("p", { class: "rc-none", text: t.typed ? "ที่ใส่มาตรงกับในระบบทุกรายการ" : "ไม่ได้ใส่จำนวนเลย = ทั้งห้องตรงกับในระบบ" }),
    el("label", { class: "rcrest", for: "rcRest" }, rest, el("span", {}, el("strong", { text: `ที่เหลือ ${t.rest} รายการตรงกับในระบบ` }), " — บันทึกว่าตรวจแล้ววันนี้ ยอดไม่เปลี่ยน ไม่ถูกปรับเป็น 0",
      el("span", { class: "muted small", text: " (เอาติ๊กออก = บันทึกเฉพาะที่ใส่ ที่เหลือถือว่ายังไม่ได้ตรวจ)" }))),
    t.minus.length ? el("p", { class: "warn-text small", text: `ในระบบติดลบและยังไม่ได้ใส่จำนวน ไม่ถูกบันทึกว่าตรง: ${t.minus.map((i) => `${i.code || ""} ${i.name}`.trim()).join(", ")}` }) : null,
  ], () => rcSave(d.rest));
}

async function rcSave(restMatch) {
  const r = bu.room, items = skSheetItems();
  const rows = items.filter((i) => String(r.vals[i.id] ?? "").trim() !== "").map((i) => ({ item_id: i.id, counted: String(r.vals[i.id]).trim().replace(/,/g, "") }));
  const seen = Object.fromEntries(items.map((i) => [i.id, Number(r.have[i.id] || 0)]));
  let out;
  try { out = await api("/api/stock/room", jsonOpts("POST", { move_date: r.date, counter: r.counter, rows, rest_match: restMatch, seen })); }
  catch (err) {
    if (err.status === 409) {                                // the records moved while the room was counted: show the new numbers, keep what is typed
      try { await buFetchStock(); await rcFetchShelf(); } catch (_) { /* the message below still says what happened */ }
      renderStockCount();
    }
    throw err;
  }
  bu.stock = out;
  bu.room = null;
  try { localStorage.removeItem(RC_KEY); } catch (_) { /* nothing kept */ }
  if (out.left && out.left.length) alert(`บันทึก ${out.written} รายการแล้ว (ไม่ตรง ${out.differ})\nยังไม่ถูกบันทึกว่าตรง ต้องนับ:\n- ${out.left.join("\n- ")}`);
  goHash("#stock");
}



// ================================================================== what a bill is: stock / a machine's repair / a reference parts list
// a repair of something that is no machine on the list (a motor or pump rewound at a shop, owner 6 Dec 2026): chosen on purpose, never by
// leaving the machine blank -- a compressor's bill with its machine forgotten must not slip out of that machine's history
const BU_NOT_MACHINE = "none";
const BU_PURPOSE_NOTE = {
  stock: "ของที่ซื้อเข้าห้องอะไหล่ — นับเงิน และรับเข้าสต็อก",
  repair: "อะไหล่ / งานซ่อม — นับเป็นค่าซ่อมเครื่องจักร · เลือกเครื่องถ้าเป็นเครื่องในรายการ (ขึ้นในประวัติงานซ่อมของเครื่องนั้น บิลหนึ่งใบ = เครื่องเดียว) · มอเตอร์ / ปั๊ม ที่ไม่ใช่เครื่องในรายการ เลือก “ไม่ใช่เครื่องในรายการ”",
  reference: "รายการอะไหล่ของรุ่นเครื่อง (เช่น ใบรายการ MYCOM 8WB-HE) — เก็บไว้รู้ว่ารุ่นนี้มีอะไหล่อะไร ราคาเท่าไหร่ ไม่นับเงินที่ไหนเลย",
  tyres: "ยางรถที่ซื้อมาเก็บไว้ ยังไม่ได้ใส่รถคันไหน (เช่น โชคพัฒนา “เอาล้อมา”) — นับเป็นค่ายางรถ และค้างจ่ายร้าน · ยางที่ใส่รถแล้ว บันทึกเป็นบิลซ่อมรถของคันนั้น",
  truck_parts: "อะไหล่รถจากร้านอะไหล่ที่บิลไม่ได้ระบุคัน (เช่น ปัญจบวรอะไหล่) — นับเป็นค่าซ่อมรถ และค้างจ่ายร้าน ไม่รับเข้าห้องอะไหล่โรงงาน · บิลอู่ที่ระบุคัน บันทึกเป็นบิลซ่อมรถของคันนั้น",
};
const buForTrucks = (purpose) => purpose === "tyres" || purpose === "truck_parts";      // bought for the trucks, no truck named (purchasing.TRUCK_PURPOSES)

function buSetPurpose(purpose) {
  bu.purpose = purpose;
  if (purpose !== "repair") bu.presetMachine = "";
  for (const b of document.querySelectorAll("#bnPurposes [data-purpose]")) {
    b.classList.toggle("active", b.dataset.purpose === purpose);
    b.setAttribute("aria-selected", String(b.dataset.purpose === purpose));
  }
  fill($("bnPurposeNote"), BU_PURPOSE_NOTE[purpose] || "");
}

function buPurposeText(b) {
  if (b.purpose === "repair") return `ซ่อม ${b.machine_name || "เครื่องจักร"}`;
  if (b.purpose === "reference") return `อ้างอิง ${b.machine_model || ""} (ไม่นับเงิน)`.replace("  ", " ");
  if (b.purpose === "tyres") return "ยางสำรอง (ไม่ระบุคัน)";
  if (b.purpose === "truck_parts") return "อะไหล่รถ (ไม่ระบุคัน)";
  return null;
}

// on the check page: what this bill is, and its machine (repair) or model (reference)
function buPurposeBlock(d) {
  d.purpose = d.purpose || "stock";
  const purposes = (bu.opts && bu.opts.purposes) || { stock: "ซื้อเข้าสต็อก", repair: "ซ่อมเครื่องจักร", reference: "รายการอะไหล่อ้างอิง (ไม่นับเงิน)", tyres: "ยางสำรอง / ยางรถ (ไม่ระบุคัน)", truck_parts: "อะไหล่รถ (ไม่ระบุคัน)" };
  const sel = el("select", { id: "bnPurpose", "aria-label": "บิลนี้คือ" }, ...Object.entries(purposes).map(([k, v]) => el("option", { value: k, text: v })));
  sel.value = d.purpose;
  sel.addEventListener("change", () => { d.purpose = sel.value; buRenderReview(); });
  const parts = [el("div", { class: "mfield" }, el("label", { for: "bnPurpose", text: "บิลนี้คือ" }), sel)];
  if (d.purpose === "stock" && d.vendor_usual && d.vendor_usual !== "stock" && purposes[d.vendor_usual]) {
    // the supplier's earlier bills were all repairs (หจก. สระบุรีวิบูลย์เจริญการไฟฟ้า: motor work, owner 2 Dec 2026): suggest, never switch by itself
    parts.push(el("div", { class: "mfield hint" }, el("p", { class: "warn-text small", text: "บิลของร้านนี้ที่ผ่านมาเป็น “" + purposes[d.vendor_usual] + "” ทุกใบ" }),
      el("button", { class: "btn", type: "button", text: "เปลี่ยนเป็น " + purposes[d.vendor_usual], onclick: () => { d.purpose = d.vendor_usual; buRenderReview(); } })));
  }
  if (d.purpose === "repair") {
    parts.push(mselect(d, "machine_id", "เครื่องที่ซ่อม", (bu.opts.machines || []).filter((m) => m.active !== false || m.id === d.machine_id).map((m) => [m.id, m.name]).concat([[BU_NOT_MACHINE, "ไม่ใช่เครื่องในรายการ (มอเตอร์ ปั๊ม ฯลฯ)"]]), { blank: "— เลือกเครื่อง —" }));
  } else if (d.purpose === "reference") {
    parts.push(mfield(d, "machine_model", "รุ่นเครื่อง (ใช้กับทุกเครื่องรุ่นนี้)", { list: "bnModelList", placeholder: "MYCOM 8WB-HE", maxlength: 80 }),
      el("datalist", { id: "bnModelList" }, ...(bu.opts.machine_models || []).map((m) => el("option", { value: m }))));
  }
  return el("div", { class: `bn-purpose ${d.purpose}` }, el("div", { class: "mfields" }, ...parts), el("p", { class: "muted small", text: BU_PURPOSE_NOTE[d.purpose] }));
}

// the machine page's button: every price and part known for this machine
async function openMachinePrices(machine) {
  let r;
  try { r = await api(`/api/machines/${machine.id}/prices`); } catch (err) { alert(err.message); return; }
  const q = el("input", { type: "search", placeholder: "ค้นหาอะไหล่ ร้าน", "aria-label": "ค้นหา", class: "mp-q" });
  const body = el("tbody");
  const paint = () => {
    const t = q.value.trim().toLowerCase();
    const rows = r.rows.filter((x) => !t || [x.description, x.vendor].filter(Boolean).join(" ").toLowerCase().includes(t));
    fill(body, ...(rows.length ? rows.map((x) => el("tr", { class: x.counts ? "" : "mp-ref" },
      el("td", { class: "nowrap", text: beDate(x.bill_date) }), el("td", { text: x.vendor || "" }),
      el("td", {}, el("span", { class: `badge${x.counts ? "" : " shop"}`, text: x.purpose === "reference" ? "อ้างอิง" : x.purpose === "repair" ? "ซ่อม" : "ซื้อ" })),
      el("td", { text: x.description }), el("td", { class: "r nowrap", text: `${buQty(x.quantity)} ${x.unit || ""}`.trim() }),
      el("td", { class: "r nowrap", text: x.unit_cost === null || x.unit_cost === undefined ? "–" : `${buMoney(x.unit_cost)} ฿` }),
      el("td", { class: "r nowrap", text: x.line_total === null || x.line_total === undefined ? "–" : buMoney(x.line_total) })))
      : [el("tr", {}, el("td", { colspan: "7", class: "muted", text: r.rows.length ? "ไม่พบรายการที่ตรงกับคำค้น" : "ยังไม่มีบิลของเครื่องนี้ — บันทึกบิลซื้อของแบบ “ซ่อมเครื่องจักร” หรือ “รายการอะไหล่อ้างอิง”" }))]));
  };
  q.addEventListener("input", paint);
  paint();
  const model = [r.machine.make, r.machine.model].filter(Boolean).join(" ");
  buOpenDialog(`ราคาและอะไหล่ · ${r.machine.name}`, [
    el("p", { class: "muted small", text: `${model ? `รุ่น ${model} · ` : ""}ค่าใช้จ่ายของเครื่องนี้ ${buMoney(r.spent)} บาท (ไม่นับบิลอ้างอิง) · ${r.bills} บิล${r.reference_lines ? ` · รายการอ้างอิงของรุ่นนี้ ${r.reference_lines} รายการ` : ""}` }),
    q,
    el("div", { class: "bu-scroll" }, el("table", { class: "lines mp-table" },
      el("thead", {}, el("tr", {}, ...["วันที่", "ร้าน", "ประเภท", "รายการ", "จำนวน", "ต่อหน่วยจริง", "รวม"].map((t) => el("th", { text: t })))), body)),
  ], null);
}
