"use strict";

// One repair event read like a bill (and edited from there), plus the page router.
// The truck list and per-truck history live in roster.js and logbook.js now. Data comes from
// /api/vehicles and /api/events/{id} (app/history.py).
//
// Navigation is by URL hash (#roster, #log, #where, #event=<id>) so the browser's Back
// button works and a view can be bookmarked or shared. Loaded BEFORE app.js: nothing runs
// at load time; helpers from board.js / dashboard.js / app.js are used at call time only.

const fleet = { vehicles: [], loaded: false, event: null };

const UUID_RE = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;
const FLEET_VIEWS = ["customers", "iceOrders", "cashFuel", "fohClean", "licences", "payables", "employees", "employee", "loans", "loan", "attendance", "payroll", "advances", "forms", "documents", "document", "roster", "truck", "event", "log", "where", "gps", "plan", "machinery", "machine", "mgr", "mgrCal", "mgrRecurring", "settings", "tyreStock", "odometers", "accounts", "inboxCheck", "electricity", "routes", "salesSheets", "driverDays", "taxInvoices", "sunfood", "oa", "purchases", "purchaseNew", "stock", "sheet", "stockKey", "stockCount"];

// ------------------------------------------------------------------ routing
function route() {
  const h = decodeURIComponent(location.hash.replace(/^#/, ""));
  if (typeof ickMayLeave === "function" && !ickMayLeave(h)) return null;            // fixes on ตรวจเอกสารก่อนลงบัญชี not saved: asked first
  if (typeof staffMayOpen === "function" && !staffMayOpen(h)) { if (state.me.home) goHash(state.me.home); return; }   // not one of this person's menus
  // every page's settings are sections of the one ตั้งค่า page (settings.js, 22 Dec 2026); the pages they used to be still open there
  const moved = { users: "users", "plan-settings": "plan", "mgr-settings": "notify", "machine-plan": "machines" }[h];
  if (moved) { history.replaceState(null, "", `#settings/${moved}`); return openAppSettings(moved); }
  if (h === "settings" || h.startsWith("settings/")) return openAppSettings(h.slice(9));
  if (h === "home") { showView("home"); return loadHome(); }                       // pages without their own hash before (13 Nov 2026: menus for people)
  if (h === "dash") { showView("dash"); return loadDashboard(); }
  if (h === "board") { showView("board"); return loadDueStrip(); }
  if (h === "bills") return showView(lastBillView);
  if (h === "customers") return openCustomers();
  if (h === "ice-orders" || h.startsWith("ice-orders/")) return openIceOrders(h.slice(11));
  if (h === "cash-fuel" || h.startsWith("cash-fuel/")) return openCashFuel(h.slice(10));
  if (h === "licences") return openLicences();
  if (h === "foh-clean" || h.startsWith("foh-clean/")) return openFohClean(h.slice(10));     // ทำความสะอาดหน้าโรง (fohclean.js, owner only): #foh-clean[/YYYY-MM | /queue | /tasks]
  if (h === "payables" || h.startsWith("payables/")) return openPayables(h.slice(9));
  if (h === "driver-days" || h.startsWith("driver-days/")) return openDriverDays(h.slice(12));
  if (h === "tax-invoices" || h.startsWith("tax-invoices/")) return openTaxInvoices(h.slice(13));
  if (h === "sunfood" || h.startsWith("sunfood/")) return openSunfood(h.slice(8));
  if (h === "oa" || h.startsWith("oa/")) return openOa(h.slice(3));                        // แชทลูกค้า (oa.js, owner only): #oa[/chat=<LINE user id>]
  if (h === "roster") return openRoster();
  if (h === "employees") return openEmployees();
  // the pages the pay page opens on one person (owner, 29 Nov 2026): #loans/emp=<id>, #attendance/<month>[/emp=<id>], #documents/emp=<id>
  if (h === "loans" || h.startsWith("loans/")) return openLoans(h.slice(6));
  if (h === "attendance" || h.startsWith("attendance/")) return openAttendance(h.slice(11));
  if (h === "payroll" || h.startsWith("payroll/")) return openPayroll(h.slice(8));
  if (h === "advances" || h.startsWith("advances/")) return openAdvances(h.slice(9));      // เบิกกลางเดือน (advances.js): #advances[/YYYY-MM[/drv|fac|kk]]
  if (h === "forms" || h.startsWith("forms/")) return openForms(h.slice(6));                    // แบบฟอร์ม (forms.js): #forms[/YYYY-MM]
  if (h === "documents" || h.startsWith("documents/")) return openDocuments(h.slice(10));
  const dcx = /^document=(.+)$/.exec(h);
  if (dcx && UUID_RE.test(dcx[1])) return openDocument(dcx[1]);
  const lnx = /^loan=(.+)$/.exec(h);
  if (lnx && UUID_RE.test(lnx[1])) return openLoan(lnx[1]);
  const emx = empParseHash(h);                                                     // #employee=<id>/rates: scrolled to that card
  if (emx) return openEmployee(emx.id, emx.part);
  if (h === "plan") return openPlan();
  if (h === "tyre-stock") return openTyreStock();
  if (h === "odometers") return openOdometers();
  if (h === "accounts") return openAccounts("out");
  if (h === "accounts-in") return openAccounts("in");
  const ick_ = ickParseHash(h);                                                    // ตรวจเอกสารก่อนลงบัญชี (inboxcheck.js), /page=<n>: on that page
  if (ick_) return openInboxCheck(ick_.id, ick_.page);
  if (h === "electricity") return openElectricity();
  if (h === "routes") return openRoutes();
  if (h === "sales-sheets" || h.startsWith("sales-sheets/")) return openSalesSheets(h.slice(13));
  if (h === "mgr") return openMgr();
  if (h === "mgr-calendar") return openMgrCal();
  if (h === "mgr-recurring") return openMgrRecurring();
  if (h === "machinery") return openMachinery("due");                              // เครื่องจักร: one page, three tabs (machplan.js)
  if (h === "machine-parts") return openMachinery("parts");
  if (h === "machine-log") return openMachinery("log");
  if (h === "purchases") return openPurchases();
  if (h === "purchases/parts") return openTruckParts();                            // บิลซื้อของ › อะไหล่รถ (truckparts.js)
  if (h === "purchase-new") return openPurchaseNew();
  if (h === "prices" || /^price=/.test(h)) { history.replaceState(null, "", "#stock"); return openStock(); }      // the old เทียบราคา menu: prices live in each stock item now
  if (h === "stock") return openStock();
  if (h === "stock-sheet") return openStockSheet();
  if (h === "stock-key") return openStockKey();
  if (h === "stock-count") return openStockCount();
  const mach = /^machine=(.+)$/.exec(h);
  if (mach && (mach[1] === "new" || UUID_RE.test(mach[1]))) return openMachinePage(mach[1]);
  const t = /^truck=(.+)$/.exec(h);
  if (t && (t[1] === "new" || UUID_RE.test(t[1]))) return openTruck(t[1]);
  if (h === "log") return openLog();
  if (h === "where") return openWhere();
  if (h === "gps" || h.startsWith("gps=")) return openGps(h.slice(4));            // เส้นทางรถ (gps.js, owner only): #gps=<vehicle_id>/<YYYY-MM-DD> is one truck's day
  const m = /^(vehicle|event)=(.+)$/.exec(h);
  if (m && UUID_RE.test(m[2])) {
    if (m[1] === "event") return openEvent(m[2]);
    history.replaceState(null, "", location.pathname + location.search);       // an old #vehicle=... link: that truck's history, now in the log
    return showTruckLog(m[2]);
  }
  if (h === "search") { history.replaceState(null, "", "#roster"); return openRoster(); }        // the old truck-search page
  return null;
}

function goHash(hash) {
  if (location.hash === hash) route();      // same hash: no hashchange fires, so route by hand
  else location.hash = hash;
}

const goEvent = (id) => goHash(`#event=${id}`);

// ----------------------------------------------------------------- loading
async function ensureVehicles(force = false) {
  if (fleet.loaded && !force) return true;
  try {
    fleet.vehicles = await api("/api/vehicles?include_inactive=true");
    fleet.loaded = true;
    return true;
  } catch (err) {
    fleet.loadError = err.message;
    return false;
  }
}

// replaceChildren() turns a null/undefined argument into the TEXT "null": drop empty slots first.
const fill = (container, ...nodes) => container.replaceChildren(...nodes.filter(Boolean));

const showErr = (id, text) => { const n = $(id); n.hidden = !text; n.textContent = text || ""; };

// ------------------------------------------------------------------ search
const vehNorm = (s) => String(s || "").toLowerCase().replace(/[\s\-_.]/g, "");
const vehHay = (v) => [v.truck_number, v.plate, v.province, v.make, v.model, v.branch].map(vehNorm).join("|");

// 0 = no match. An exact truck number beats a plate prefix beats a match anywhere.
function vehScore(v, tokens) {
  if (!tokens.length) return 1;
  const hay = vehHay(v), num_ = vehNorm(v.truck_number), plate = vehNorm(v.plate);
  let total = 0;
  for (const t of tokens) {
    if (!hay.includes(t)) return 0;
    total += t === num_ ? 100 : plate.startsWith(t) ? 60 : plate.includes(t) ? 40 : 20;
  }
  return total;
}

const numKey = (v) => { const n = parseInt(v.truck_number, 10); return Number.isFinite(n) ? n : 1e9; };

const SORTS = {
  number: (a, b) => (a.branch || "").localeCompare(b.branch || "", "th") || numKey(a) - numKey(b) || a.plate.localeCompare(b.plate),
  recent: (a, b) => (b.last_service_date || "").localeCompare(a.last_service_date || "") || numKey(a) - numKey(b),
  spend: (a, b) => b.spend_total - a.spend_total || numKey(a) - numKey(b),
  count: (a, b) => b.repairs_total - a.repairs_total || numKey(a) - numKey(b),
  stale: (a, b) => (a.last_service_date || "0000").localeCompare(b.last_service_date || "0000") || numKey(a) - numKey(b),
};

// ------------------------------------------------------------- event "bill"
// The bill's files, with "+ เพิ่มรูป" (another page of the bill, or any photo worth keeping -- nothing is read by AI) and ✕ to take one off.
function evFilesCard(d, files) {
  const e = d.event;
  const wrapped = files.map((node, i) => {
    const a = d.attachments[i];
    const del = el("button", { class: "filedel", type: "button", title: "เอาไฟล์นี้ออก", text: "✕", onclick: async (ev) => {
      ev.preventDefault();
      if (!confirm("เอาไฟล์นี้ออกจากบิลใช่ไหม? (ลบถาวร)")) return;
      try { await api(`/api/events/${e.id}/files/${a.id}`, { method: "DELETE" }); openEvent(e.id); } catch (err) { showErr("eventError", `เอาไฟล์ออกไม่สำเร็จ: ${err.message}`); }
    } });
    return el("div", { class: "filewrap" }, node, del);
  });
  const kind = el("select", { "aria-label": "ชนิดไฟล์" }, el("option", { value: "reference_photo", text: "รูปอื่นๆ" }), el("option", { value: "bill", text: "รูปบิล (อีกหน้า)" }));
  const pick = el("input", { type: "file", accept: "image/*,application/pdf", multiple: true, hidden: true });
  const add = el("button", { class: "btn small", type: "button", text: "+ เพิ่มรูป", onclick: () => pick.click() });
  pick.onchange = async () => {
    if (!pick.files.length) return;
    // any number of photos (owner, 11 Nov 2026): sent 10 at a time, so no upload is huge (the server takes any number)
    const all = [...pick.files];
    add.disabled = true;
    let sent = 0;
    try {
      for (let i = 0; i < all.length; i += 10) {
        add.textContent = `กำลังอัปโหลด ${sent}/${all.length}…`;
        const fd = new FormData();
        for (const f of all.slice(i, i + 10)) fd.append("files", f);
        fd.append("kind", kind.value);
        const res = await fetch(`/api/events/${e.id}/files`, { method: "POST", body: fd, headers: { "X-App-Token": state.token } });
        if (!res.ok) { const j = await res.json().catch(() => ({})); throw new Error(j.detail || `HTTP ${res.status}`); }
        sent += Math.min(10, all.length - i);
      }
      openEvent(e.id);
    } catch (err) {
      showErr("eventError", `เพิ่มรูปไม่สำเร็จ${sent ? ` (เพิ่มแล้ว ${sent} จาก ${all.length} รูป)` : ""}: ${err.message}`);
      if (sent) { openEvent(e.id); return; }
      add.disabled = false;
      add.textContent = "+ เพิ่มรูป";
    }
  };
  return el("div", { class: "card" },
    el("div", { class: "evfiles-head" }, el("h2", { text: `ไฟล์แนบ (${files.length})` }), el("span", { class: "grow" }), kind, add, pick),
    files.length ? el("div", { class: "files" }, ...wrapped) : el("p", { class: "muted small", text: "ยังไม่มีไฟล์" }));
}

async function openEvent(id) {
  showView("event");
  $("evBack").textContent = "← สมุดงานซ่อม";
  showErr("eventError", "");
  $("evPaper").replaceChildren(el("p", { class: "muted", text: "กำลังโหลด…" }));
  try {
    const d = await api(`/api/events/${id}`);
    fleet.event = d;
    renderPaper(d);
  } catch (err) {
    $("evPaper").replaceChildren();
    showErr("eventError", err.status === 404 ? "ไม่พบรายการนี้" : `โหลดรายการไม่สำเร็จ: ${err.message}`);
  }
}

const qtyText = (q) => (q === null || q === undefined ? "" : Number(q).toLocaleString("th-TH", { maximumFractionDigits: 3 }));
const moneyText = (n) => (n === null || n === undefined ? "" : fmtMoney(n));

// ---- เติม / เปลี่ยนใหม่ on the oil / fluid lines (owner, 29 Nov 2026: "how can we know if its a เติม or completely new ... maybe a tick?").
// The server says, per fluid line, the owner's choice (set) or the guess with its one-line reason (service_plan.bill_fluids). Only เปลี่ยนใหม่
// resets the item in the maintenance plan; a click saves at once (PATCH .../fluid) and the server answers the bill's fluid lines again
// (one choice can change the guess of the others).
const FLUID_TEXT = { topup: "เติม", change: "เปลี่ยนใหม่" };

function fluidState(info) {
  if (!info) return null;
  const set = info.set === "topup" || info.set === "change" ? info.set : null;
  return {
    on: set || info.guess, auto: !set, note: set ? "(เลือกเอง)" : "(อัตโนมัติ)",
    why: set ? `เลือกเองแล้ว · ถ้าให้ระบบเดาจะเป็น “${FLUID_TEXT[info.guess] || ""}” (${info.reason})` : info.reason,
  };
}

// d.fluid after a save: the answer replaces the bill's fluid lines (and keeps the rule text)
function fluidMerge(fluid, res) {
  return { ...(fluid || {}), ...(res || {}), lines: { ...((res && res.lines) || {}) } };
}

// After a save the lines themselves carry the choice too: a bill edit started without reloading sends each line's fluid_action back
// (startEdit -> readEdit -> update_maintenance_event re-inserts every line), so a stale value there would erase the choice (review, 29 Nov 2026).
function fluidSync(lines, fluid) {
  const rows = (fluid && fluid.lines) || {};
  (lines || []).forEach((l) => { const r = rows[l.id]; if (r) l.fluid_action = r.set === "topup" || r.set === "change" ? r.set : null; });
  return lines;
}

// One fluid line's เติม | เปลี่ยนใหม่. `where`: "cat" beside the หมวด tag, "desc" under the description -- on a phone the table scrolls
// sideways and the last column is off-screen, so the CSS shows the one under the description there instead.
function fluidCell(d, line, where = "cat") {
  const st = fluidState(d.fluid && d.fluid.lines ? d.fluid.lines[line.id] : null);
  if (!st) return null;
  const ui = d.fluidUi || {};
  const ready = !!d.fluid.ready, busy = !!ui.busy, mine = ui.busy === line.id;
  const err = (ui.errors || {})[line.id];
  const why = el("div", { class: "fl-why muted small", hidden: true },
    el("span", { text: st.why }),
    // "ให้ระบบเดา" saves at once and drops the owner's choice: it lives in the opened reason, not beside the note
    !st.auto && ready ? el("button", { type: "button", class: "fl-reset", text: "ให้ระบบเดา", title: "กลับไปใช้การเดาอัตโนมัติ — บันทึกทันที",
      disabled: busy, onclick: () => saveFluid(d, line, null) }) : null);
  const opt = (action) => el("button", { type: "button", class: "fl-opt" + (st.on === action ? " on" : ""), text: FLUID_TEXT[action],
    "aria-pressed": st.on === action ? "true" : "false", disabled: !ready || busy,
    title: ready ? `${FLUID_TEXT[action]} — บันทึกทันที` : "ต้องรัน schema_v105.sql ก่อน จึงจะเลือกเองได้",
    onclick: () => saveFluid(d, line, action) });
  return el("div", { class: `fl-cell at-${where}` + (mine ? " busy" : ""), title: st.why },
    el("span", { class: "fl-switch", role: "group", "aria-label": "เติม หรือ เปลี่ยนใหม่" }, opt("topup"), opt("change")),
    mine ? el("span", { class: "fl-note", text: "กำลังบันทึก…", role: "status" })
      : el("button", { type: "button", class: "fl-note", text: st.note, title: st.why, "aria-expanded": "false",
          onclick: (ev) => { why.hidden = !why.hidden; ev.currentTarget.setAttribute("aria-expanded", why.hidden ? "false" : "true"); } }),
    why,
    err ? el("div", { class: "fl-why error small", role: "alert", text: err }) : null);
}

async function saveFluid(d, line, action) {
  if (fleet.editing || (d.fluidUi && d.fluidUi.busy)) return;   // every switch is disabled while one saves, so no tap is lost unseen
  d.fluidUi = { busy: line.id, errors: {} };
  renderPaper(d);
  try {
    const res = await api(`/api/events/${d.event.id}/lines/${line.id}/fluid`, { method: "PATCH", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ action }) });
    d.fluid = fluidMerge(d.fluid, res);
    fluidSync(d.lines, d.fluid);
    d.fluidUi = null;
  } catch (err) {
    // the message goes beside the switch that was tapped (on a phone the page's error box is far above it)
    d.fluidUi = { busy: null, errors: { [line.id]: `บันทึกไม่สำเร็จ: ${err.message}` } };
  }
  if (fleet.event === d && !fleet.editing) renderPaper(d);       // unless the page moved on
}

function renderPaper(d) {
  const e = d.event, v = d.vehicle;
  const lineSum = d.lines.reduce((s, l) => s + Number(l.line_total || 0), 0);
  const total = Number(e.total_cost || 0);
  const kv = (k, val) => (val ? el("div", { class: "kv" }, el("span", { class: "kv-k", text: k }), el("span", { class: "kv-v", text: val })) : null);
  const ymd = /^(\d{4})/.exec(e.event_date);

  const table = el("table", { class: "ro" },
    el("thead", {}, el("tr", {}, ...["#", "รายการ", "จำนวน", "หน่วย", "ราคา/หน่วย", "รวม", "หมวด"].map((t, i) => el("th", { class: i >= 2 && i <= 5 ? "r" : "", text: t })))),
    el("tbody", {}, ...d.lines.map((l) => el("tr", { class: l.was_low_confidence ? "lowconf" : "" },
      el("td", { class: "n", text: String(l.line_number) }),
      el("td", { class: "d" }, l.description || "", fluidCell(d, l, "desc")),
      el("td", { class: "r", text: qtyText(l.quantity) }),
      el("td", { text: l.unit || "" }),
      el("td", { class: "r", text: moneyText(l.unit_cost) }),
      el("td", { class: "r", text: moneyText(l.line_total) }),
      el("td", {}, l.category ? el("span", { class: "catchip", text: l.category }) : null, fluidCell(d, l, "cat"))))));
  const hasFluid = d.fluid && d.fluid.lines && Object.keys(d.fluid.lines).length > 0;

  // a click opens the same pop-up as the purchase bills (turn, zoom, Esc to close); the link underneath still works in a new tab
  const popup = (a, i) => (ev) => { ev.preventDefault(); buView(a.url, a.mime_type, `${e.vendor || "บิล"} · ${a.type === "bill" ? "บิล" : "ไฟล์"} ${i + 1}`); };
  const files = d.attachments.map((a, i) => a.mime_type === "application/pdf"
    ? el("a", { class: "filecard", href: a.url, target: "_blank", rel: "noopener", onclick: popup(a, i) }, el("span", { class: "pdfico", text: "PDF" }), el("span", { class: "small", text: a.type === "bill" ? "บิล (เปิด)" : "ไฟล์ (เปิด)" }))
    : el("a", { class: "filethumb", href: a.url, target: "_blank", rel: "noopener", title: "ดูรูปใหญ่ หมุน ขยาย", onclick: popup(a, i) },
        el("img", { src: a.url, alt: a.type === "bill" ? "รูปบิล" : "รูปอื่นๆ", loading: "lazy" }),
        el("span", { class: "filetag", text: a.type === "bill" ? "บิล" : "รูปอื่นๆ" })));

  fleet.editing = false;
  $("evEdit").disabled = !!(d.fluidUi && d.fluidUi.busy);   // not while a เติม / เปลี่ยนใหม่ is being saved (the edit would start from the old choice)
  $("evDelete").hidden = e.source !== "manual";           // only a record entered by hand can be deleted (never a bill)
  fill($("evPaper"),
    e.needs_review ? el("div", { class: "warnings" }, el("strong", { text: "ควรตรวจบิลนี้" }), el("ul", {}, ...e.review_reasons.map((r) => el("li", { text: r })))) : null,
    (fleet.paperCard = el("div", { class: "card paper" },
      el("div", { class: "paper-head" },
        el("div", {},
          el("div", { class: "paper-kind muted small", text: e.source === "manual" ? "บันทึกการซ่อม (กรอกเอง)" : "บิล / ใบเสร็จ" }),
          el("h2", { class: "paper-shop", text: e.vendor || e.performed_by || "ไม่ระบุร้าน" }),
          e.summary ? el("div", { class: "paper-summary", text: e.summary }) : null),
        el("div", { class: "paper-date" }, el("div", { class: "paper-date-be", text: beDate(e.event_date) }),
          el("div", { class: "muted small", text: `พ.ศ. · ค.ศ. ${ymd ? ymd[1] : ""}` }))),
      el("div", { class: "paper-meta" },
        el("div", { class: "kv" }, el("span", { class: "kv-k", text: "รถ" }),
          el("a", { class: "kv-v link", href: `#truck=${v.vehicle_id}`, text: [truckLabel(v), v.branch, `${v.make} ${v.model}`.trim()].filter(Boolean).join(" · ") })),
        kv("เลขไมล์", e.mileage ? `${baht(e.mileage)} กม.` : ""),
        kv("ไมล์ครั้งต่อไป", e.next_service_mileage ? `${baht(e.next_service_mileage)} กม.` : ""),
        kv("ผู้ซ่อม", e.performed_by),
        kv("สาขา", e.branch)),
      el("div", { class: "tablewrap" }, table),
      hasFluid ? el("p", { class: "muted small fl-rule", text: `${d.fluid.rule}${d.fluid.ready ? "" : " · ต้องรัน schema_v105.sql ก่อน จึงจะเลือกเองได้"}` }) : null,
      el("div", { class: "paper-total" },
        el("span", { text: "รวมทั้งสิ้น" }), el("strong", { text: `${fmtMoney(total)} ฿` })),
      tpEventParts(d),                                    // a job done in the factory: the shop parts matched to it (truckparts.js)
      Math.abs(lineSum - total) > 1 && d.lines.length
        ? el("p", { class: "muted small paper-note", text: `ผลรวมของรายการคือ ${fmtMoney(lineSum)} ต่างจากยอดรวมที่บันทึก (อาจมี VAT/ส่วนลด)` }) : null,
      e.notes ? el("div", { class: "paper-notes" }, el("div", { class: "kv-k", text: "หมายเหตุ" }), el("div", { text: e.notes })) : null)),
    d.requests.length ? el("div", { class: "card" },
      el("h2", { text: "งานซ่อมที่บิลนี้ปิด" }),
      ...d.requests.map((r) => el("div", { class: "small", text: `#${r.seq} ${r.problem}${r.reported_by ? ` · ผู้แจ้ง ${r.reported_by}` : ""}` }))) : null,
    evFilesCard(d, files),
    el("p", { class: "muted small", text: `บันทึกเมื่อ ${beDateOf(new Date(e.confirmed_at || e.created_at))}${e.extraction_model ? " · อ่านบิลโดย AI แล้วตรวจสอบโดยคน" : ""}` }));
}


// ------------------------------------------------------------ editing a saved bill
// The "แก้ไข" button turns the bill into a form: header fields, the truck, a short written
// summary, and the line items (the same row as the review page, with the same AI
// category re-check when a name is corrected). Saving replaces the lines in one database
// transaction (PATCH /api/events/{id} -> update_maintenance_event in schema_v4.sql).
// Photos and the requests the bill closed are not touched.
const editRows = () => [...document.querySelectorAll("#editLines tbody tr")];

function editLineSum() {
  return editRows().reduce((s, tr) => s + num(tr.querySelector("[data-f=line_total]").value), 0);
}

// A line was changed: the header total follows the lines (unless the person typed their own total).
function editTotalsChanged() {
  if (!fleet.totalManual) {
    const t = $("edTotal");
    t.value = String(Math.round(editLineSum() * 100) / 100);
  }
  editTotalsBar();
}

// Only redraws the "sum of lines / total" strip. Used when the form first opens, so the SAVED
// total is shown untouched until something is actually edited.
function editTotalsBar() {
  const sum = Math.round(editLineSum() * 100) / 100;
  const header = Math.round(num($("edTotal").value) * 100) / 100;
  const box = $("edTotals");
  box.replaceChildren(el("span", {}, "ผลรวมรายการ ", el("span", { class: "big", text: fmtMoney(sum) })));
  if (Math.abs(header - sum) > 0.005) {
    box.append(el("span", {}, "ยอดรวมที่ตั้งไว้ ", el("span", { class: "big", text: fmtMoney(header) })),
      el("button", { class: "btn small", type: "button", text: "ตั้งยอดรวม = ผลรวมรายการ", onclick: () => { fleet.totalManual = false; editTotalsChanged(); } }));
  }
}

const editHooks = { changed: () => { editTotalsChanged(); if ($("edNext") && $("edNext")._suggest) $("edNext")._suggest(); }, renumber: () => editRows().forEach((tr, i) => { tr.querySelector(".n").textContent = String(i + 1); }) };

function startEdit() {
  const d = fleet.event;
  if (!d || fleet.editing) return;
  fleet.editing = true;
  fleet.totalManual = false;              // the total follows the lines as soon as one is changed (the saved total is shown until then)
  $("evEdit").disabled = true;
  showErr("eventError", "");
  const e = d.event;
  const input = (id, type, value, extra = {}) => el("input", { id, type, value: value ?? "", ...extra });
  const field = (label, node, wide = false) => el("label", { class: "field" + (wide ? " wide" : "") }, el("span", { text: label }), node);

  const vIdx = state.vehicles.findIndex((v) => v.id === d.vehicle.vehicle_id);
  const vSel = el("select", { id: "edVehicle" });
  fillVehicleSelect(vSel, vIdx < 0 ? "" : vIdx);

  const tbody = el("tbody", {});
  d.lines.forEach((l) => {
    const tr = lineRow({
      description: l.description, quantity: l.quantity, unit: l.unit, unit_cost: l.unit_cost, line_total: l.line_total,
      category: l.category, low_confidence_fields: l.low_confidence_fields || [],
    }, editHooks);
    tr.dataset.attachment = l.attachment_id || "";
    tr.dataset.fluid = l.fluid_action || "";            // the owner's เติม / เปลี่ยนใหม่ goes with the line through the edit (kept fresh by fluidSync)
    tr._flags = l.low_confidence_fields || [];
    tbody.append(tr);
  });
  const head = el("tr", {}, ...["#", "รายการ", "จำนวน", "หน่วย", "ราคา/หน่วย", "รวม", "หมวด", ""].map((t) => el("th", { text: t })));

  const dateInput = input("edDate", "date", e.event_date);
  const form = el("div", { class: "card paper editing" },
    el("div", { class: "edit-banner" }, el("strong", { text: "กำลังแก้ไขบิลนี้" }), el("span", { class: "muted small", text: " — กด “บันทึกการแก้ไข” ด้านล่างเมื่อเสร็จ ยังไม่บันทึกอะไรจนกว่าจะกด" })),
    el("div", { class: "grid" },
      field("รถ", vSel),
      field("วันที่ (ในบิลเป็น พ.ศ.)", el("div", {}, dateInput, el("div", { id: "edDateCap", class: "datecap" }))),
      field("ร้าน / อู่", el("div", {}, input("edVendor", "text", e.vendor, { maxlength: "200", list: "edVendorList", autocomplete: "off", placeholder: "พิมพ์ หรือเลือกจากรายการ" }),
        el("datalist", { id: "edVendorList" }, ...vendorNames().map((n) => el("option", { value: n }))))),
      field("ผู้ซ่อม", input("edPerformedBy", "text", e.performed_by, { maxlength: "200" })),
      el("input", { type: "hidden", id: "edBranch", value: e.branch || "" }),          // สาขา = the truck's, never typed (owner, 11 Nov 2026)
      field("เลขไมล์", el("div", {}, input("edMileage", "number", e.mileage, { inputmode: "numeric" }), el("div", { id: "edMileHint", class: "datecap mileage-hint" }))),
      field("ไมล์ครั้งต่อไป", el("div", {}, input("edNext", "number", e.next_service_mileage, { inputmode: "numeric" }), el("div", { id: "edNextHint", class: "datecap" }))),
      field("ยอดรวม (บาท)", input("edTotal", "number", e.total_cost, { step: "0.01", inputmode: "decimal" })),
      field("สรุปสั้นๆ ว่าซ่อมอะไร (ไม่บังคับ — แสดงในรายการประวัติ)", el("div", { class: "row" },
        input("edSummary", "text", e.summary, { maxlength: "500", placeholder: "เช่น ถ่ายน้ำมันเครื่อง + เปลี่ยนผ้าเบรกหลัง" }),
        el("button", { class: "btn", id: "edAiSummary", type: "button", text: "✨ ให้ AI เขียนให้", onclick: draftSummary })), true),
      field("หมายเหตุ", el("textarea", { id: "edNotes", text: e.notes || "" }), true)),
    el("h2", { class: "edit-h2", text: "รายการในบิล" }),
    el("div", { class: "tablewrap" }, el("table", { class: "lines", id: "editLines" }, el("thead", {}, head), tbody)),
    el("button", { class: "btn addrow", type: "button", text: "+ เพิ่มรายการ", onclick: () => { tbody.append(lineRow({}, editHooks)); editHooks.renumber(); editTotalsChanged(); } }),
    el("div", { class: "totals", id: "edTotals" }),
    el("div", { class: "actions" },
      el("button", { class: "btn", type: "button", text: "ยกเลิกการแก้ไข", onclick: () => renderPaper(fleet.event) }),
      el("button", { class: "btn primary big", id: "edSave", type: "button", text: "บันทึกการแก้ไข", onclick: saveEdit })));

  fleet.paperCard.replaceWith(form);
  fleet.paperCard = form;
  bindDateField($("edDate"), $("edDateCap"));
  bindVehicleAutofill({ vehicleSel: $("edVehicle"), branchEl: $("edBranch"), mileageEl: $("edMileage"), nextEl: $("edNext"), hintEl: $("edNextHint"),
    hasOil: () => hasOilLine("#editLines"), fillBranchNow: true });
  bindMileageHistory({ vehicleSel: $("edVehicle"), dateEl: $("edDate"), mileageEl: $("edMileage"), hintEl: $("edMileHint"), excludeId: (d.event && (d.event.id || d.event.event_id)) || "" });
  $("edTotal").addEventListener("input", () => { fleet.totalManual = true; editTotalsChanged(); });
  editHooks.renumber();
  editTotalsBar();
  form.scrollIntoView({ behavior: "smooth", block: "start" });
}

// Drafts the summary from the lines as they are on the form right now (so it follows your edits).
// Fills the box only -- nothing is saved until "บันทึกการแก้ไข".
async function draftSummary() {
  const btn = $("edAiSummary"), box = $("edSummary");
  if (box.value.trim() && !confirm("ช่องสรุปมีข้อความอยู่แล้ว ให้ AI เขียนใหม่ทับไหม?")) return;
  const lines = readEdit().line_items.map((l) => ({ description: l.description, category: l.category, quantity: l.quantity, unit: l.unit }));
  if (!lines.length) { showErr("eventError", "ยังไม่มีรายการให้สรุป"); return; }
  btn.disabled = true;
  const label = btn.textContent;
  btn.textContent = "กำลังเขียน…";
  showErr("eventError", "");
  try {
    const res = await api("/api/summarize", { method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ lines, performed_by: $("edPerformedBy").value.trim() || null }) });
    box.value = res.summary;
  } catch (err) {
    showErr("eventError", `ให้ AI สรุปไม่สำเร็จ: ${err.message}`);
  } finally {
    btn.disabled = false;
    btn.textContent = label;
  }
}

function readEdit() {
  const v = (id) => $(id).value.trim();
  const veh = selectedVehicle($("edVehicle"));
  return {
    vehicle_id: veh ? veh.id : null,
    event: {
      event_date: v("edDate") || null, vendor: v("edVendor") || null, performed_by: v("edPerformedBy") || null, branch: v("edBranch") || null,
      mileage: num(v("edMileage")) || null, next_service_mileage: num(v("edNext")) || null, total_cost: num(v("edTotal")) || null,
      notes: $("edNotes").value.trim() || null, summary: v("edSummary") || null,
    },
    line_items: editRows().flatMap((tr) => {
      const g = (n) => tr.querySelector(`[data-f=${n}]`).value.trim();
      if (!g("description") && !num(g("line_total"))) return [];                  // an untouched blank row
      return [{
        attachment_id: tr.dataset.attachment || null, description: g("description"), category: g("category") || null,
        quantity: num(g("quantity")) || null, unit: g("unit") || null, unit_cost: num(g("unit_cost")) || null, line_total: num(g("line_total")) || null,
        // lines nobody touched keep the AI's "not sure" flags; edited lines are now human-checked
        low_confidence_fields: tr.dataset.edited === "1" ? [] : tr._flags || [],
        fluid_action: tr.dataset.fluid || null,
      }];
    }),
  };
}

let savingEdit = false;

async function saveEdit() {
  if (savingEdit) return;
  const body = readEdit();
  const problems = [];
  if (!body.vehicle_id) problems.push("ยังไม่ได้เลือกรถ");
  if (!body.event.event_date) problems.push("ยังไม่ได้ใส่วันที่");
  if (!body.line_items.length) problems.push("ไม่มีรายการในบิล");
  showErr("eventError", problems.join(" · "));
  if (problems.length) return;

  savingEdit = true;
  const btn = $("edSave");
  btn.disabled = true;
  btn.textContent = "กำลังบันทึก…";
  try {
    await api(`/api/events/${fleet.event.event.id}`, { method: "PATCH", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
    fleet.loaded = false;                      // the truck's totals / last-repair date just changed
    await openEvent(fleet.event.event.id);     // show the saved bill again, as stored
    showErr("eventError", "");
  } catch (err) {
    showErr("eventError", err.status === 503 || err.status === 422 || err.status === 404 ? err.message : `บันทึกการแก้ไขไม่สำเร็จ: ${err.message}`);
    btn.disabled = false;
    btn.textContent = "บันทึกการแก้ไข";
  } finally {
    savingEdit = false;
  }
}

// --------------------------------------------------------------------- init
async function deleteEvent() {
  const d = fleet.event;
  if (!d || d.event.source !== "manual") return;
  const names = d.lines.map((l) => l.description).join(", ");
  if (!confirm(`ลบรายการนี้ใช่ไหม?\n${beDate(d.event.event_date)} · ${names}\n\nลบแล้วกู้คืนไม่ได้ และแผนซ่อมบำรุงจะไม่นับรายการนี้อีก`)) return;
  try {
    await api(`/api/events/${d.event.id}`, { method: "DELETE" });
  } catch (err) {
    showErr("eventError", `ลบไม่สำเร็จ: ${err.message}`);
    return;
  }
  fleet.loaded = false;                                   // the truck list counts repairs
  showTruckLog(d.vehicle.vehicle_id);
}

function initFleet() {
  $("evDelete").addEventListener("click", deleteEvent);
  $("evEdit").addEventListener("click", startEdit);
  $("evBack").addEventListener("click", () => {
    if (fleet.backTo) goHash(fleet.backTo);
    else if (fleet.event) showTruckLog(fleet.event.vehicle.vehicle_id);      // this truck's whole history
    else goHash("#log");
  });
  window.addEventListener("hashchange", route);
}
