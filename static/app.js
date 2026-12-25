"use strict";

// --------------------------------------------------------------- state
const state = {
  token: "",
  categories: [],
  vehicles: [],          // roster rows, index = option value in every vehicle <select>
  billFiles: [],         // [{blob, name, type, url}]  -- the bill being checked (its files), sent with it when saved
  refFiles: [],          // [{blob, name, type, url}]  -- stored as-is, never extracted
  pickBills: [],         // the bill files picked on the page, not read yet (they become bills in the queue: billqueue.js)
  pickOrderMoved: false, // the picked bills were put in order by hand (↑ ↓): new ones go to the end, no re-sorting
  pickRefs: [],          // the other photos picked on the page (they go with the bill, or with the mechanic's own entry)
  draft: null,
  totalManual: false,     // true once the user types their own header total -- stop auto-following the line sum
};

const $ = (id) => document.getElementById(id);

function el(tag, props = {}, ...children) {
  const node = document.createElement(tag);
  for (const [k, v] of Object.entries(props)) {
    if (k === "class") node.className = v;
    else if (k === "text") node.textContent = v;
    else if (k.startsWith("on")) node.addEventListener(k.slice(2), v);
    else if (v === true) node.setAttribute(k, "");
    else if (v !== false && v != null) node.setAttribute(k, v);
  }
  for (const c of children) if (c != null) node.append(c);
  return node;
}

const fmtMoney = (n) => Number(n || 0).toLocaleString("th-TH", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
const num = (v) => { const n = parseFloat(String(v).replace(/,/g, "")); return Number.isFinite(n) ? n : 0; };

// --------------------------------------------------------------- api
// The พนักงาน section's own PIN (when the server has one): kept for this browser tab only, sent with every request.
const hrPinValue = () => { try { const v = sessionStorage.getItem("vt_hr_pin") || ""; return isPlainAscii(v) ? v : ""; } catch (e) { return ""; } };
// A request header can only carry plain keyboard characters: a code typed with the Thai keyboard on (ๆไำพะ...) would make every request fail with "String contains non ISO-8859-1 code point".
const isPlainAscii = (s) => /^[ -~]*$/.test(String(s || ""));
const NOT_ENGLISH_KEYS = "รหัสมีตัวอักษรภาษาไทย — สลับแป้นพิมพ์เป็นภาษาอังกฤษ (กด Alt + Shift ซ้าย หรือ ~) แล้วใส่ใหม่";
const saveHrPin = (pin) => { try { sessionStorage.setItem("vt_hr_pin", isPlainAscii(pin) ? pin : ""); } catch (e) { /* storage blocked: asked again on the next page */ } };
async function api(path, opts = {}) {
  if (!isPlainAscii(state.token)) { const e = new Error(NOT_ENGLISH_KEYS); e.status = 403; throw e; }
  const res = await fetch(path, { ...opts, headers: { ...(opts.headers || {}), "X-App-Token": state.token, ...(hrPinValue() ? { "X-HR-Pin": hrPinValue() } : {}) } });
  if (!res.ok) {
    let detail = "";
    try { detail = (await res.json()).detail || ""; } catch (_) { /* not json */ }
    if (res.status === 403 && /ไม่มีสิทธิ์|เฉพาะเจ้าของ/.test(detail)) { /* signed in, but not this menu: say so as it is */ }
    else if (res.status === 403) detail = "รหัสเข้าใช้งานไม่ถูกต้อง หรือยังไม่ได้ใส่ — ใส่รหัสในช่อง “รหัสเข้าใช้งาน” ด้านบนแล้วกดตกลง (หรือเปิดลิงก์ที่มี ?token=รหัส ต่อท้าย)";
    else if (res.status === 503 && /APP_TOKEN/.test(detail)) detail = "เซิร์ฟเวอร์ยังไม่ได้ตั้งค่า APP_TOKEN (ตั้งใน Railway › Variables แล้วรอให้ deploy เสร็จ)";
    const err = new Error(detail || `HTTP ${res.status}`);
    err.status = res.status;
    throw err;
  }
  return res.json();
}

// --------------------------------------------------------------- views
// Light is the default; the toggle in the top bar switches to dark and remembers the choice on this device.
function initTheme() {
  const btn = $("themeBtn");
  const paint = () => { btn.textContent = document.documentElement.dataset.theme === "dark" ? "☀" : "☾"; };
  btn.addEventListener("click", () => {
    const dark = document.documentElement.dataset.theme !== "dark";
    if (dark) document.documentElement.dataset.theme = "dark"; else delete document.documentElement.dataset.theme;
    try { localStorage.setItem("vt_theme", dark ? "dark" : "light"); } catch (e) { /* storage blocked: applies for this visit only */ }
    paint();
  });
  paint();
}

let lastBillView = "capture";   // where "บันทึกบิล" in the menu returns to, so a half-reviewed bill isn't abandoned by a peek at the board

const VIEW_NAMES = ["home", "customers", "iceOrders", "cashFuel", "fohClean", "licences", "payables", "employees", "employee", "loans", "loan", "attendance", "payroll", "advances", "forms", "documents", "document", "board", "dash", "capture", "busy", "review", "done", "roster", "truck", "event", "log", "where", "gps", "plan", "machinery", "machineParts", "machinePlan", "machine", "machineLog", "mgr", "mgrCal", "mgrRecurring", "settings", "tyreStock", "odometers", "accounts", "inboxCheck", "electricity", "routes", "salesSheets", "driverDays", "taxInvoices", "sunfood", "oa", "purchases", "purchaseNew", "stock", "sheet", "stockKey", "stockCount"];
// which sidebar entry lights up for each view
const NAV_OF = {
  home: "navHome", customers: "navCustomers", iceOrders: "navIceOrders", cashFuel: "navCashFuel", fohClean: "navFohClean", oa: "navOa", licences: "navLicences", payables: "navPayables", employees: "navEmployees", employee: "navEmployees", loans: "navLoans", loan: "navLoans", attendance: "navAttendance", payroll: "navPayroll", advances: "navAdvances", forms: "navForms", documents: "navDocs", document: "navDocs", board: "navBoard", dash: "navDash", capture: "navBills", busy: "navBills", review: "navBills", done: "navBills",
  roster: "navRoster", truck: "navRoster", event: "navLog", log: "navLog", where: "navWhere", gps: "navGps", plan: "navPlan", tyreStock: "navTyreStock", odometers: "navOdometers", accounts: "navAccounts", inboxCheck: "navAccountsIn", electricity: "navElectricity", routes: "navRoutes", salesSheets: "navSalesSheets", driverDays: "navDriverDays", taxInvoices: "navTaxInvoices", sunfood: "navSunfood", mgr: "navMgr", mgrCal: "navMgrCal", mgrRecurring: "navMgrRecurring", settings: "navSettings", machinery: "navMachIndex", machine: "navMachIndex", machineParts: "navMachParts", machinePlan: "navMachPlan", machineLog: "navMachLog", purchases: "navPurchases", purchaseNew: "navPurchases", stock: "navStock", sheet: "navStock", stockKey: "navStock", stockCount: "navStock",
};

const HR_VIEWS = ["employees", "employee", "loans", "loan", "attendance", "documents", "document"];

function showView(name) {
  // fixes on ตรวจเอกสารก่อนลงบัญชี not saved: asked first, also from the sidebar items that open their page without a hash (28 Nov 2026)
  if (name !== "inboxCheck" && typeof ickMayLeave === "function" && !ickMayLeave("")) return;
  for (const v of VIEW_NAMES) $(v + "View").hidden = v !== name;
  if (["capture", "busy", "review", "done"].includes(name)) lastBillView = name === "busy" ? "capture" : name;
  for (const id of new Set(Object.values(NAV_OF))) $(id).classList.toggle("active", id === NAV_OF[name]);
  // The truck pages are addressed by the URL hash (so Back works); every other page clears it.
  if (!FLEET_VIEWS.includes(name) && location.hash) history.replaceState(null, "", location.pathname + location.search);
  if (!HR_VIEWS.includes(name)) $("hrLockBox").hidden = true;       // the PIN box belongs to the พนักงาน pages only, it must not follow you to the others
  if (typeof pwBackBar === "function") pwBackBar(name);    // the way back to คำนวณเงินเดือน, when a page was opened from it (payroll.js)
  closeSidebarIfDrawer();
  window.scrollTo(0, 0);
}

// ---- Sidebar: open by default on a wide screen (the toggle collapses it and remembers),
// a slide-in drawer on a phone. It never takes room from the page unless you want it to.
const isNarrow = () => window.matchMedia("(max-width: 900px)").matches;

function closeSidebarIfDrawer() {
  if (isNarrow()) { document.body.classList.remove("side-open"); $("menuBtn").setAttribute("aria-expanded", "false"); }
}

function initSidebar() {
  const body = document.body, btn = $("menuBtn");
  let stored = null;
  try { stored = localStorage.getItem("vt_side"); } catch (e) { /* storage blocked */ }
  if (!isNarrow() && stored === "closed") body.classList.add("side-collapsed");
  const sync = () => btn.setAttribute("aria-expanded", String(isNarrow() ? body.classList.contains("side-open") : !body.classList.contains("side-collapsed")));
  btn.addEventListener("click", () => {
    if (isNarrow()) body.classList.toggle("side-open");
    else {
      body.classList.toggle("side-collapsed");
      try { localStorage.setItem("vt_side", body.classList.contains("side-collapsed") ? "closed" : "open"); } catch (e) { /* ignore */ }
    }
    sync();
  });
  $("sideScrim").addEventListener("click", () => { body.classList.remove("side-open"); sync(); });
  document.addEventListener("keydown", (e) => { if (e.key === "Escape" && body.classList.contains("side-open")) { body.classList.remove("side-open"); sync(); } });
  window.addEventListener("resize", sync);
  document.querySelectorAll(".side-head[aria-controls]").forEach((h) => h.addEventListener("click", () => {
    const open = h.getAttribute("aria-expanded") !== "true";
    h.setAttribute("aria-expanded", String(open));
    $(h.getAttribute("aria-controls")).hidden = !open;
  }));
  sync();
}

// --------------------------------------------------------------- vehicles
// "#41 สต๊อคน้ำแข็ง · บต 4622 กรุงเทพมหานคร · ISUZU D-Max"; a truck with no number of its own (its number is its plate) shows its
// nickname instead of the plate twice: "หัวขาว · บฉ 6161 ยโสธร · ISUZU D-Max 2.5" (owner, 19 Nov 2026: which is หัวน้ำเงิน / หัวขาว?)
function vehicleLabel(v) {
  const own = v.truck_number && v.truck_number !== v.plate ? `#${v.truck_number}` : "";
  const plate = [v.plate, v.province].filter(Boolean).join(" ");
  const who = v.nickname ? `${[own, v.nickname].filter(Boolean).join(" ")} · ${plate}` : [own, plate].filter(Boolean).join(" ");
  const mm = `${v.make || ""} ${v.model || ""}`.trim();
  return mm ? `${who} · ${mm}` : who;
}

function fillVehicleSelect(select, selectedIdx = "") {
  select.replaceChildren(el("option", { value: "", text: "— เลือกรถ —" }));
  const byBranch = new Map();
  state.vehicles.forEach((v, i) => {
    if (!byBranch.has(v.branch)) byBranch.set(v.branch, []);
    byBranch.get(v.branch).push([i, v]);
  });
  for (const [branch, rows] of byBranch) {
    rows.sort((a, b) => num(a[1].truck_number) - num(b[1].truck_number));
    const group = el("optgroup", { label: `สาขา${branch}` });
    for (const [i, v] of rows) group.append(el("option", { value: String(i), text: vehicleLabel(v) }));
    select.append(group);
  }
  select.value = String(selectedIdx);
}

const selectedVehicle = (select) => (select.value === "" ? null : state.vehicles[Number(select.value)]);

// --------------------------------------------------------------- file picking
async function prepareImage(file) {
  // Phone photos are often 3-5 MB; shrink before upload (faster on a weak
  // signal, and the server caps size anyway). Small files (LINE-sized,
  // ~350 KB) go through untouched.
  if (!file.type.startsWith("image/") || file.size < 900 * 1024) return file;
  try {
    const bmp = await createImageBitmap(file, { imageOrientation: "from-image" });
    const scale = Math.min(1, 2000 / Math.max(bmp.width, bmp.height));
    const canvas = document.createElement("canvas");
    canvas.width = Math.round(bmp.width * scale);
    canvas.height = Math.round(bmp.height * scale);
    canvas.getContext("2d").drawImage(bmp, 0, 0, canvas.width, canvas.height);
    const blob = await new Promise((r) => canvas.toBlob(r, "image/jpeg", 0.86));
    return blob && blob.size < file.size ? new File([blob], file.name.replace(/\.\w+$/, "") + ".jpg", { type: "image/jpeg" }) : file;
  } catch (_) {
    return file; // e.g. a format the browser can't decode -- let the server decide
  }
}

async function addFiles(list, target, allowPdf) {
  for (const f of list) {
    const isPdf = f.type === "application/pdf" || f.name.toLowerCase().endsWith(".pdf");
    if (!(f.type.startsWith("image/") || (allowPdf && isPdf))) continue;
    const blob = isPdf ? f : await prepareImage(f);
    const item = { blob, name: f.name, type: isPdf ? "application/pdf" : blob.type || "image/jpeg", url: URL.createObjectURL(blob) };
    if (isPdf && target === state.pickBills) await splitPickedPdf(item);
    target.push(item);
  }
  if (target === state.pickBills && !state.pickOrderMoved) sortPickedBills();
  renderPicked();
}

// ---- a PDF of several pages (owner, 16 Dec 2026: an Adobe Scan PDF of several bills was read as ONE bill, and there was no choice to
// make). The server splits a picked PDF into single-page PDFs; f.pages holds them (only when it has 2+ pages), so the bill pages can offer
// "each page is a separate bill". A page read on its own is saved with only that page attached. If the split fails, the PDF stays whole.
async function splitPickedPdf(f) {
  try {
    const fd = new FormData();
    fd.append("file", f.blob, f.name);
    const r = await api("/api/pdf/pages", { method: "POST", body: fd });
    if (!(r.pages > 1)) return;
    const stem = f.name.replace(/\.pdf$/i, "");
    f.pages = r.files.map((b64, i) => {
      const name = `${stem} (หน้า ${i + 1}).pdf`;
      const blob = new File([Uint8Array.from(atob(b64), (c) => c.charCodeAt(0))], name, { type: "application/pdf" });
      return { blob, name, type: "application/pdf", url: URL.createObjectURL(blob) };
    });
  } catch (_) { /* left whole: read as one bill, as before */ }
}

// the bills the picked files make: "page" = every page its own bill, "each" = every file its own bill, "one" = all of them one bill
function billGroups(files, mode) {
  if (mode === "page") return files.flatMap((f) => (f.pages || [f]).map((p) => [p]));
  if (mode === "each") return files.map((f) => [f]);
  return [[...files]];
}

// shows the choices that fit the picked files (radios with data-mode) and returns the one in force: "page" only when a PDF has several
// pages, "each" only with several files. A ticked choice that no longer fits moves to the first one shown.
function billModes(box, radioName, files) {
  const multiPage = files.some((f) => f.pages), many = files.length > 1;
  const shown = { page: multiPage, each: many, one: multiPage || many };
  box.hidden = !shown.one;
  for (const lab of box.querySelectorAll("label[data-mode]")) lab.hidden = !shown[lab.dataset.mode];
  const t = box.querySelector(".mode-one-text");
  if (t) t.textContent = many ? "ทุกไฟล์เป็นบิลใบเดียวกัน (หลายหน้า)" : "ทุกหน้าเป็นบิลใบเดียวกัน";
  if (!shown.one) return "one";
  let cur = box.querySelector(`input[name=${radioName}]:checked`);
  if (!cur || !shown[cur.value]) {
    cur = box.querySelector(`input[name=${radioName}][value=${shown.page ? "page" : "each"}]`);
    cur.checked = true;
  }
  return cur.value;
}

const pdfPagesTag = (f) => (f.pages ? ` · ${f.pages.length} หน้า` : "");

// The bill photos are read top to bottom, and the page with the lines is usually the one taken first (owner, 24 Nov 2026): picked photos are
// put in the order of the number in their name (S__6234329_0.jpg before S__6234330_0.jpg, IMG_0099 before IMG_0100). ↑ ↓ change it by
// hand; once moved by hand, photos added later go to the end instead of re-sorting the list.
const fileNameOrder = (a, b) => a.name.localeCompare(b.name, "en", { numeric: true, sensitivity: "base" });
function sortPickedBills() { state.pickBills.sort(fileNameOrder); }

function movePicked(i, d) {
  const j = i + d, list = state.pickBills;
  if (j < 0 || j >= list.length) return;
  [list[i], list[j]] = [list[j], list[i]];
  state.pickOrderMoved = true;
  renderPicked();
}

function renderPicked() {
  const list = $("billList");
  const n = state.pickBills.length;
  if (!n) state.pickOrderMoved = false;
  list.replaceChildren(...state.pickBills.map((f, i) =>
    el("li", {},
      el("span", { class: "pick-no", text: String(i + 1) }),
      f.type === "application/pdf" ? el("span", { class: "pick-thumb pdf", text: "PDF" }) : el("img", { class: "pick-thumb", src: f.url, alt: "" }),
      el("span", { class: "name", text: f.name }),
      el("span", { class: "muted small", text: `${Math.max(1, Math.round(f.blob.size / 1024))} KB${pdfPagesTag(f)}` }),
      n > 1 ? el("button", { class: "btn small", type: "button", text: "↑", title: "เลื่อนขึ้น", disabled: i === 0, onclick: () => movePicked(i, -1) }) : null,
      n > 1 ? el("button", { class: "btn small", type: "button", text: "↓", title: "เลื่อนลง", disabled: i === n - 1, onclick: () => movePicked(i, 1) }) : null,
      el("button", { class: "btn small", text: "ลบ", onclick: () => { state.pickBills.splice(i, 1); renderPicked(); } }))));
  if ($("billOrderNote")) $("billOrderNote").hidden = n < 2;
  $("refThumbs").replaceChildren(...state.pickRefs.map((f, i) =>
    el("div", { class: "thumb" },
      el("img", { src: f.url, alt: f.name }),
      el("button", { text: "×", title: "ลบ", onclick: () => { state.pickRefs.splice(i, 1); renderPicked(); } }))));
  $("extractBtn").disabled = state.pickBills.length === 0;
  rqRenderModes();
}

function wireDrop(dropId, inputId, target, allowPdf) {
  const drop = $(dropId), input = $(inputId);
  drop.addEventListener("click", () => input.click());
  drop.addEventListener("keydown", (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); input.click(); } });
  input.addEventListener("change", () => { addFiles([...input.files], target, allowPdf); input.value = ""; });
  drop.addEventListener("dragover", (e) => { e.preventDefault(); drop.classList.add("over"); });
  drop.addEventListener("dragleave", () => drop.classList.remove("over"));
  drop.addEventListener("drop", (e) => { e.preventDefault(); drop.classList.remove("over"); addFiles([...e.dataTransfer.files], target, allowPdf); });
}

// --------------------------------------------------------------- extraction: see billqueue.js (the bills are read in the background, then checked one by one)

// --------------------------------------------------------------- review rendering
function flagInput(node, flagged) {
  if (flagged) {
    node.classList.add("flagged");
    const clear = () => node.classList.remove("flagged");
    node.addEventListener("focus", clear, { once: true });
    node.addEventListener("input", clear, { once: true });
  }
  return node;
}

// Picking a truck fills in its branch; and once there is a mileage, "the mileage of the next time" is that + the truck's oil-change distance
// (10,000 small / 20,000 big, from the plan: roster.oil_km) -- ONLY when the bill has an engine-oil line: a tyre or repair bill also carries
// the mileage (a good odometer reading) but is not an oil change, and its next-mileage would become the truck's "ครบกำหนดที่".
// A next-mileage the bill itself gave, or one you typed, is never overwritten; one this filled in follows the mileage and the lines.
// The saved screen: a button to that truck's page (its plan, latest repairs, history) to check the bill landed right.
function doneTruck(veh) {
  const b = $("doneTruckBtn");
  const id = veh && (veh.vehicle_id || veh.id);
  b.hidden = !id;
  b.onclick = id ? () => goHash(`#truck=${id}`) : null;
}

const OIL_LINE =/^\s*(?:ถ่าย|เปลี่ยน|ค่า)?\s*น้ำมันเครื่อง/;
const hasOilLine = (container) => [...document.querySelectorAll(`${container} [data-f=description]`)].some((i) => OIL_LINE.test(i.value));

function bindVehicleAutofill({ vehicleSel, branchEl, mileageEl, nextEl, hintEl, fillBranchNow = false, hasOil = null }) {
  const veh = () => selectedVehicle(vehicleSel);
  const hint = (text) => { if (hintEl) hintEl.textContent = text; };
  nextEl.dataset.auto = nextEl.value === "" ? "1" : "follow";
  // A next-mileage already there (read off the bill, or filled in when the bill was first saved) follows a CORRECTED mileage too
  // (owner, 15 Nov 2026: fixing a misread odometer left the old next-mileage behind) -- always by the truck's own oil distance from the
  // plan (10,000 small / 20,000 big), never the shop's: truck 32 (รถใหญ่) came with the shop's +10,000. Until the mileage is changed
  // the figure is left as it was, but when it is not the plan's distance a note says so, with a button to use the plan's figure.
  // Typing in the box yourself stops all of this.
  const m0 = num(mileageEl.value), n0 = nextEl.value;
  const planNote = () => {
    const v = veh(), km = v && v.oil_km, gap = num(n0) - m0;
    if (!hintEl || !km || !(m0 > 0) || !(num(n0) > 0) || gap === km) { hint(""); return; }
    fill(hintEl, el("span", { text: `ในบิลคือเลขไมล์ ${gap >= 0 ? "+" : "−"} ${baht(Math.abs(gap))} — รอบน้ำมันเครื่องของรถคันนี้คือ ${baht(km)} ` }),
      el("button", { class: "linkbtn", type: "button", text: `ใช้ ${baht(m0 + km)}`, onclick: () => { nextEl.value = String(m0 + km); nextEl.dataset.auto = ""; hint(""); } }));
  };
  const suggest = () => {
    if (nextEl.dataset.auto === "follow") {
      const v = veh(), mileage = num(mileageEl.value), km = v && v.oil_km;
      if (!(mileage > 0) || mileage === m0 || !km) { nextEl.value = n0; planNote(); return; }
      nextEl.value = String(Math.round(mileage + km));
      hint(`= เลขไมล์ใหม่ + ${baht(km)} (รอบน้ำมันเครื่องของรถคันนี้) — แก้ได้`);
      return;
    }
    if (nextEl.dataset.auto !== "1") return;
    const v = veh(), km = v && v.oil_km, mileage = num(mileageEl.value);
    if (hasOil && !hasOil()) { nextEl.value = ""; hint(mileage > 0 ? "ไม่มีรายการน้ำมันเครื่องในบิลนี้ — ไม่ต้องใส่ (เลขไมล์ยังใช้เป็นเลขไมล์ล่าสุดของรถ)" : ""); return; }
    if (km && mileage > 0) { nextEl.value = String(Math.round(mileage + km)); hint(`= เลขไมล์ + ${baht(km)} (รอบน้ำมันเครื่องของรถคันนี้) — แก้ได้`); }
    else { nextEl.value = ""; hint(""); }
  };
  nextEl._suggest = suggest;                      // the bill lines call it again when they change
  nextEl.addEventListener("input", () => { nextEl.dataset.auto = nextEl.value === "" ? "1" : ""; hint(""); });
  mileageEl.addEventListener("input", suggest);
  vehicleSel.addEventListener("change", () => {
    const v = veh();
    if (v && v.branch) branchEl.value = v.branch;
    suggest();
  });
  if (fillBranchNow && veh() && veh().branch) branchEl.value = veh().branch;       // the truck's branch wins over what was read off the bill
  suggest();
}

// the shops to pick from: the shops you send trucks to, then the other names used before (the many spellings of one shop are already folded into it by the server)
const vendorNames = () => [...new Set([...(board.shops || []), ...(board.fixers || [])])];

const AT_MILEAGE_ROWS = 2;                         // readings shown on each side of this bill's date
// Under the mileage box: what this truck's other bills say, just before and just after this bill's date -- so a mistyped or misread odometer is seen at once.
// A mileage lower than an earlier bill's, or higher than a later one's, is flagged. `excludeId` = the bill being edited (it is not its own neighbour).
function bindMileageHistory({ vehicleSel, dateEl, mileageEl, hintEl, excludeId = "" }) {
  const cache = new Map();
  const load = (v) => { if (!cache.has(v.id)) cache.set(v.id, api(`/api/vehicles/${v.id}/mileage`).catch(() => [])); return cache.get(v.id); };
  let seq = 0;
  const paint = async () => {
    const my = ++seq, v = selectedVehicle(vehicleSel);
    if (!v) { fill(hintEl, ""); return; }
    const rows = (await load(v)).filter((r) => r.event_id !== excludeId);
    if (my !== seq) return;                         // the truck or date changed while this was loading
    const date = dateEl.value, mileage = num(mileageEl.value);
    if (!rows.length) { fill(hintEl, "ยังไม่มีเลขไมล์จากบิลอื่นของรถคันนี้"); return; }
    const before = rows.filter((r) => !date || r.event_date <= date).slice(0, AT_MILEAGE_ROWS);
    const after = rows.filter((r) => date && r.event_date > date).slice(-AT_MILEAGE_ROWS).reverse();      // the nearest later ones, newest first
    const fmt = (r) => `${beDate(r.event_date)} · ${Number(r.mileage).toLocaleString("th-TH")}`;
    const parts = [...after.map(fmt), "▶ บิลนี้", ...before.map(fmt)];
    const problems = [];
    if (mileage && before.length && mileage < before[0].mileage) problems.push(`น้อยกว่าบิล ${beDate(before[0].event_date)} (${Number(before[0].mileage).toLocaleString("th-TH")}) ที่เก่ากว่า`);
    if (mileage && after.length && mileage > after[after.length - 1].mileage) problems.push(`มากกว่าบิล ${beDate(after[after.length - 1].event_date)} (${Number(after[after.length - 1].mileage).toLocaleString("th-TH")}) ที่ใหม่กว่า`);
    fill(hintEl, el("div", { text: `ไมล์ที่เคยบันทึก: ${parts.join("  |  ")}` }),
      problems.length ? el("div", { class: "mileage-warn", text: `⚠ ${problems.join(" · ")} — ตรวจเลขไมล์อีกที` }) : null);
  };
  vehicleSel.addEventListener("change", paint);
  dateEl.addEventListener("input", paint);
  mileageEl.addEventListener("input", paint);
  paint();
}

function eventField(label, node, { wide = false } = {}) {
  return el("label", { class: "field" + (wide ? " wide" : "") }, el("span", { text: label }), node);
}

function render(draft, pickedVehicle) {
  const ev = draft.event;
  const flags = new Set(ev.low_confidence_fields);

  // warnings
  const box = $("warnings");
  box.hidden = draft.warnings.length === 0;
  box.replaceChildren(el("strong", { text: "ควรตรวจสอบ" }), el("ul", {}, ...draft.warnings.map((w) => el("li", { text: w }))));

  // vehicle: the one the user picked, else the roster match from the bill's plate
  let vIdx = "";
  if (pickedVehicle) vIdx = state.vehicles.indexOf(pickedVehicle);
  else if (draft.bill_vehicle.roster_match) vIdx = state.vehicles.findIndex((v) => v.plate === draft.bill_vehicle.roster_match.plate && v.branch === draft.bill_vehicle.roster_match.branch);
  const vSel = el("select", { id: "evVehicle" });
  fillVehicleSelect(vSel, vIdx < 0 ? "" : vIdx);
  flagInput(vSel, flags.has("vehicle") || vSel.value === "");

  const inp = (id, type, value, extra = {}) => el("input", { id, type, value: value ?? "", ...extra });
  const form = $("eventForm");
  form.replaceChildren(
    eventField("รถ", vSel),
    eventField("วันที่ (ในบิลเป็น พ.ศ.)", el("div", {}, flagInput(inp("evDate", "date", ev.event_date), flags.has("event_date")), el("div", { id: "evDateCap", class: "datecap" }))),
    // a free text box that also offers the shops (and the other names used before) -- for when the bill's name was not read, or is written another way
    eventField("ร้าน / อู่", el("div", {}, flagInput(inp("evVendor", "text", ev.vendor, { list: "evVendorList", autocomplete: "off", placeholder: "พิมพ์ หรือเลือกจากรายการ" }), flags.has("vendor")),
      el("datalist", { id: "evVendorList" }, ...vendorNames().map((n) => el("option", { value: n }))),
      ev.vendor_read && ev.vendor && ev.vendor_read !== ev.vendor ? el("div", { class: "datecap", text: `บิลเขียนว่า “${ev.vendor_read}” — รวมเป็นร้านนี้ (แก้ได้)` }) : null)),
    el("input", { type: "hidden", id: "evBranch", value: ev.branch || "" }),         // สาขา = the truck's, never typed (owner, 11 Nov 2026)
    eventField("เลขไมล์", el("div", {}, flagInput(inp("evMileage", "number", ev.mileage, { inputmode: "numeric" }), flags.has("mileage")), el("div", { id: "evMileHint", class: "datecap mileage-hint" }))),
    eventField("ไมล์ครั้งต่อไป", el("div", {}, flagInput(inp("evNext", "number", ev.next_service_mileage, { inputmode: "numeric" }), flags.has("next_service_mileage")), el("div", { id: "evNextHint", class: "datecap" }))),
    eventField("ยอดรวมในบิล (บาท)", flagInput(inp("evTotal", "number", ev.total_cost, { step: "0.01", inputmode: "decimal" }), flags.has("total_cost"))),
    eventField("หมายเหตุ", el("textarea", { id: "evNotes", text: ev.notes || "" }), { wide: true }),
  );
  state.totalManual = false;
  setCatStatus("");
  form.querySelectorAll("input,select").forEach((n) => n.addEventListener("input", updateTotals));
  $("evTotal").addEventListener("input", () => { state.totalManual = true; });
  bindDateField($("evDate"), $("evDateCap"));
  vSel.addEventListener("change", renderFixes);   // the "which repairs does this close" list follows the truck
  vSel.addEventListener("change", renderTyrePick);  // so do the wheels of a tyre bill
  bindVehicleAutofill({ vehicleSel: vSel, branchEl: $("evBranch"), mileageEl: $("evMileage"), nextEl: $("evNext"), hintEl: $("evNextHint"), fillBranchNow: true,
    hasOil: () => hasOilLine("#billBlocks") });
  bindMileageHistory({ vehicleSel: vSel, dateEl: $("evDate"), mileageEl: $("evMileage"), hintEl: $("evMileHint") });
  renderFixes();

  // one block per bill file, photo beside its own rows
  const blocks = $("billBlocks");
  blocks.replaceChildren(...draft.bills.map((b) => billBlock(b, draft.line_items.filter((li) => li.file_index === b.file_index))));
  takeVatLines(draft);
  renderTotalsBox();
  updateTotals();
  $("evNext")._suggest();                          // now that the bill's lines are on the page, look again for an oil-change line
  tp.vehicleId = null; tp.picked = new Set(); tp.touched = false;      // a new bill: no wheels picked yet
  renderTyrePick();
}

function billBlock(bill, items) {
  const file = state.billFiles[bill.file_index];
  const preview = el("div", { class: "preview" });
  if (!file) preview.append(el("p", { class: "muted small", text: "(ไม่มีตัวอย่างไฟล์)" }));
  else if (file.type === "application/pdf") preview.append(el("iframe", { src: file.url, title: bill.filename }), el("button", { class: "btn small", type: "button", text: "ดูแบบเต็มจอ", onclick: () => buView(file.url, file.type, bill.filename) }));
  else preview.append(buThumb({ url: file.url, type: file.type, name: bill.filename, turns: file.turns || 0 }));      // turn it (↻) or click for the big pop-up with zoom

  const right = el("div", {}, el("h3", {}, `บิลที่ ${bill.file_index + 1}`, el("span", { class: "muted small", text: bill.filename })));
  if (!bill.ok) {
    right.append(el("p", { class: "bill-error", text: `อ่านไฟล์นี้ไม่สำเร็จ: ${bill.error}` }));
  } else {
    const tbody = el("tbody", { "data-file": String(bill.file_index) });
    items.forEach((it) => tbody.append(lineRow(it)));
    const head = el("tr", {}, ...["#", "รายการ", "จำนวน", "หน่วย", "ราคา/หน่วย", "รวม", "หมวด", ""].map((t) => el("th", { text: t })));
    right.append(
      el("div", { class: "tablewrap" }, el("table", { class: "lines" }, el("thead", {}, head), tbody)),
      el("div", { class: "addrow-bar" },
        el("button", { class: "btn addrow", text: "+ เพิ่มรายการ", onclick: () => { tbody.append(lineRow({})); renumber(); linesChanged(); } })),
    );
  }
  return el("div", { class: "card bill" }, preview, right);
}

// ---- VAT: ONE tick for the whole review, next to the total (owner, 24 Nov 2026 -- "VAT is always worked out from the total, not
// each bill"). Ticked, it is 7 % of all the lines on every photo and shows at once beside the total; type another amount and it
// stays as typed (a bill that rounds its VAT its own way). A VAT line the reader found on a bill is taken out of that bill's table
// and becomes this amount, so VAT is never counted twice. It is saved as one "VAT 7%" line (category อื่นๆ) like before.
const VAT_LINE_RE = /^\s*(vat|ภาษีมูลค่าเพิ่ม)/i;     // not plain "ภาษี": vehicle tax / withholding lines stay their own lines (same test as app/accounting.py)
const VAT_RATE = 0.07;

function takeVatLines(draft) {
  let found = 0, amount = 0, file = null;
  document.querySelectorAll("#billBlocks tbody").forEach((tbody) => {
    [...tbody.querySelectorAll("tr")].forEach((tr) => {
      if (!VAT_LINE_RE.test(tr.querySelector("[data-f=description]").value)) return;
      found++;
      amount += num(tr.querySelector("[data-f=line_total]").value);
      if (file === null) file = Number(tbody.dataset.file);
      tr.remove();
    });
  });
  const okBills = (draft.bills || []).filter((b) => b.ok);
  state.vat = { on: found > 0, manual: found > 0, amount: round2(amount),
                file: file ?? (okBills.length ? okBills[okBills.length - 1].file_index : 0) };
  renumber();
  // no VAT line, but the lines + 7 % = the bill's total (server: batch.build_draft): the lines are before VAT -- tick it with that amount
  if (!found && draft.vat_to_add) {
    state.vat.on = true;
    state.vat.amount = round2(draft.vat_to_add);
    state.vat.manual = Math.abs(state.vat.amount - vatCalc()) > 0.005;        // the bill's own rounding, kept as written
  }
}

const vatOn = () => !!(state.vat && state.vat.on);
const vatCalc = () => round2(lineSum({ vat: false }) * VAT_RATE);

// keeps an automatic VAT at 7 % of the lines as they change
function syncVat() {
  if (vatOn() && !state.vat.manual) state.vat.amount = vatCalc();
}

// the totals card: built once per bill (so typing in the VAT box keeps its focus), its numbers refreshed by updateTotals()
function renderTotalsBox() {
  if (!state.vat) state.vat = { on: false, manual: false, amount: 0, file: 0 };
  const box = el("input", { type: "checkbox", id: "vatOn" });
  box.checked = vatOn();
  box.addEventListener("change", () => {
    state.vat.on = box.checked;
    state.vat.manual = false;
    linesChanged();
  });
  const amt = el("input", { type: "number", id: "vatAmount", step: "0.01", inputmode: "decimal", class: "vat-amount" });
  amt.addEventListener("input", () => {
    state.vat.manual = true;
    state.vat.amount = round2(num(amt.value));
    linesChanged();
  });
  const reset = el("button", { type: "button", class: "btn small", id: "vatReset", onclick: () => { state.vat.manual = false; linesChanged(); } });
  $("totalsBox").replaceChildren(
    el("div", { class: "totals-main" },
      el("span", {}, el("span", { id: "subLabel", text: "ผลรวมรายการ " }), el("span", { class: "big", id: "subSum" })),
      el("span", { id: "vatPart", class: "vat-part" }, "VAT 7% ", amt, reset),
      el("span", { id: "grandPart" }, "รวมทั้งสิ้น ", el("span", { class: "big", id: "grandSum" }))),
    el("label", { class: "mgcheck vat-toggle" }, box, "บิลยังไม่รวม VAT — บวก VAT 7% จากยอดรวม"),
    el("div", { id: "totalsMismatch", class: "totals-mismatch" }),
  );
}

// ส่วนลด (owner, 10 Dec 2026): a line worded as a discount goes to the ส่วนลด category by itself and its amount is made negative; it is
// the only line that may be below 0 (the server refuses a minus anywhere else -- a misread amount is never saved as a discount).
const DISCOUNT = "ส่วนลด";
const DISCOUNT_RE = /ส่วนลด|ลดราคา|คูปอง|discount|coupon|rebate/i;

// `hooks` lets another page (the bill editor on the truck history) reuse this exact row with its own
// totals and numbering; the review page uses the defaults.
function lineRow(it, hooks = { changed: () => linesChanged(), renumber: () => renumber() }) {
  const flags = new Set(it.low_confidence_fields || []);
  const cell = (cls, node) => el("td", { class: cls }, node);
  const text = (name, v, fl) => flagInput(el("input", { type: "text", "data-f": name, value: v ?? "" }), fl);
  const numIn = (name, v, fl, step = "any") => flagInput(el("input", { type: "number", step, inputmode: "decimal", "data-f": name, value: v ?? "" }), fl);
  const cat = flagInput(el("select", { "data-f": "category" }, el("option", { value: "", text: "—" }), ...state.categories.map((c) => el("option", { value: c, text: c }))), flags.has("category"));
  cat.value = it.category || "";
  // Picking a category by hand takes this row out of automatic re-sorting.
  cat.addEventListener("change", () => { tr.dataset.catManual = "1"; cat.classList.remove("auto"); });

  const tr = el("tr", {},
    cell("num", el("span", { class: "n" })),
    cell("desc", text("description", it.description, flags.has("description"))),
    cell("qty", numIn("quantity", it.quantity, flags.has("quantity"))),
    cell("unit", text("unit", it.unit, flags.has("unit"))),
    cell("price", numIn("unit_cost", it.unit_cost, false, "0.01")),
    cell("total", numIn("line_total", it.line_total, flags.has("cost"), "0.01")),
    cell("cat", cat),
    cell("", el("button", { class: "btn danger", title: "ลบแถว", text: "✕", onclick: () => { tr.remove(); hooks.renumber(); hooks.changed(); } })),
  );
  const f = (n) => tr.querySelector(`[data-f=${n}]`);
  // Corrected the wording -> the old category belonged to the OLD wording; re-decide it.
  f("description").addEventListener("input", () => { tr.dataset.descEdited = "1"; });
  f("description").addEventListener("change", () => recategorize([tr]));
  if (flags.has("category")) tr.dataset.catUncertain = "1";   // the model itself wasn't sure of this one
  const setIfFinite = (node, v) => { node.value = Number.isFinite(v) && v > 0 ? String(Math.round(v * 100) / 100) : node.value; };
  f("quantity").addEventListener("input", () => { if (num(f("unit_cost").value) > 0) setIfFinite(f("line_total"), num(f("quantity").value) * num(f("unit_cost").value)); hooks.changed(); });
  f("unit_cost").addEventListener("input", () => { if (num(f("quantity").value) > 0) setIfFinite(f("line_total"), num(f("quantity").value) * num(f("unit_cost").value)); hooks.changed(); });
  f("line_total").addEventListener("input", () => { if (num(f("quantity").value) > 0) setIfFinite(f("unit_cost"), num(f("line_total").value) / num(f("quantity").value)); hooks.changed(); });
  tr.addEventListener("input", () => { tr.dataset.edited = "1"; });      // any touch: the AI-uncertainty flags no longer apply to this line
  // a discount: its category from its wording (unless picked by hand), its money negative
  const discount = (notify) => {
    if (cat.value !== DISCOUNT && tr.dataset.catManual !== "1" && DISCOUNT_RE.test(f("description").value) && state.categories.includes(DISCOUNT)) {
      cat.value = DISCOUNT;
      cat.classList.add("auto");
    }
    if (cat.value !== DISCOUNT) return;
    let flipped = false;
    for (const k of ["line_total", "unit_cost"]) {
      const v = num(f(k).value);
      if (v > 0) { f(k).value = String(-v); flipped = true; }
    }
    if (flipped && notify) hooks.changed();
  };
  f("description").addEventListener("change", () => discount(true));
  cat.addEventListener("change", () => discount(true));
  f("line_total").addEventListener("change", () => discount(true));
  f("unit_cost").addEventListener("change", () => discount(true));
  discount(false);
  queueMicrotask(() => hooks.renumber());
  return tr;
}

function renumber() {
  let n = 0;
  document.querySelectorAll("#billBlocks tbody tr").forEach((tr) => { tr.querySelector(".n").textContent = String(++n); });
}

// --------------------------------------------------------------- totals + payload
function readLines({ vat = true } = {}) {
  const out = [];
  document.querySelectorAll("#billBlocks tbody").forEach((tbody) => {
    tbody.querySelectorAll("tr").forEach((tr) => {
      const g = (n) => tr.querySelector(`[data-f=${n}]`).value.trim();
      const description = g("description");
      if (!description && !num(g("line_total"))) return; // an untouched blank row
      out.push({
        file_index: Number(tbody.dataset.file),
        description,
        category: g("category") || null,
        quantity: num(g("quantity")) || null,
        unit: g("unit") || null,
        unit_cost: num(g("unit_cost")) || null,
        line_total: num(g("line_total")) || null,
      });
    });
  });
  if (vat && vatOn() && state.vat.amount) {      // the one VAT of the whole review (see renderTotalsBox)
    out.push({ file_index: state.vat.file, description: "VAT 7%", category: "อื่นๆ", quantity: null, unit: null, unit_cost: null,
               line_total: state.vat.amount });
  }
  return out.map((l, i) => ({ line_number: i + 1, ...l }));
}

// --------------------------------------------------------------- re-categorize
let catSeq = 0;

// The status line sits next to the re-categorize button: one on the review page, one on the manual form.
function setCatStatus(text, isError = false) {
  for (const id of ["catStatus", "mCatStatus"]) {
    const n = $(id);
    if (!n) continue;
    n.textContent = text;
    n.classList.toggle("err", isError);
  }
}

// Re-decide categories from the CURRENT description text (server: /api/categorize).
// Rows whose category the user picked by hand are left alone. A response is
// ignored if the user has since touched that row again (stale) -- latest wins.
async function recategorize(trs) {
  const all = trs.filter((tr) => tr.querySelector("[data-f=description]").value.trim());
  const rows = all.filter((tr) => tr.dataset.catManual !== "1");
  const skipped = all.length - rows.length;
  if (!rows.length) {
    if (skipped) setCatStatus(`ข้าม ${skipped} รายการที่คุณเลือกหมวดเอง`);
    return;
  }
  const stamp = String(++catSeq);
  const sels = rows.map((tr) => tr.querySelector("[data-f=category]"));
  rows.forEach((tr, i) => { tr.dataset.catSeq = stamp; sels[i].classList.add("busy"); });
  setCatStatus("กำลังจัดหมวด…");
  try {
    const res = await api("/api/categorize", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ items: rows.map((tr) => ({
        description: tr.querySelector("[data-f=description]").value.trim(),
        unit: tr.querySelector("[data-f=unit]").value.trim() || null,
      })) }),
    });
    let changed = 0;
    rows.forEach((tr, i) => {
      const sel = sels[i];
      sel.classList.remove("busy");
      if (tr.dataset.catSeq !== stamp || tr.dataset.catManual === "1") return; // superseded or user took over
      const cat = res.categories[i];
      if (cat && sel.value !== cat) {
        sel.value = cat;
        sel.classList.remove("flagged");
        sel.classList.add("auto");
        sel.addEventListener("focus", () => sel.classList.remove("auto"), { once: true });
        changed++;
      }
    });
    setCatStatus((changed ? `จัดหมวดใหม่ ${changed} รายการ` : "หมวดถูกต้องแล้ว ไม่มีอะไรเปลี่ยน")
      + (skipped ? ` · ข้าม ${skipped} รายการที่คุณเลือกเอง` : ""));
  } catch (err) {
    sels.forEach((s) => s.classList.remove("busy"));
    setCatStatus("จัดหมวดอัตโนมัติไม่สำเร็จ — เลือกหมวดเองได้ หรือกดปุ่มจัดหมวดใหม่อีกครั้ง", true);
  }
}

const round2 = (n) => Math.round(n * 100) / 100;
const lineSum = (opts) => readLines(opts).reduce((s, l) => s + (l.line_total || 0), 0);

// Any edit to the line items: the header total follows the new sum, unless
// the user has typed their own total (then it's theirs to keep).
function linesChanged() {
  syncVat();
  renderTyrePick();
  if ($("evNext") && $("evNext")._suggest) $("evNext")._suggest();
  if (!state.totalManual) {
    const t = $("evTotal");
    t.value = String(round2(lineSum()));
    t.classList.remove("flagged");
  }
  updateTotals();
}

function updateTotals() {
  if (!state.draft) return;
  const sum = round2(lineSum());
  const header = round2(num($("evTotal")?.value));
  // The header total follows the line items (see linesChanged), so the only
  // time the two differ is the moment the page opens -- the total the model
  // read hasn't been replaced yet; the top warning box already explains that
  // mismatch -- or after you type your own total. Show it only then.
  if (!$("subSum")) renderTotalsBox();
  const on = vatOn();
  $("subLabel").textContent = on ? "ก่อน VAT " : "ผลรวมรายการ ";
  $("subSum").textContent = fmtMoney(lineSum({ vat: false }));
  $("vatPart").hidden = !on;
  $("grandPart").hidden = !on;
  $("grandSum").textContent = fmtMoney(sum);
  const amt = $("vatAmount");
  if (document.activeElement !== amt) amt.value = on ? String(state.vat.amount) : "";
  const calc = vatCalc();
  const off = on && Math.abs(calc - state.vat.amount) > 0.005;     // typed (or read off the bill) and not 7 % of the lines
  $("vatReset").hidden = !off;
  $("vatReset").textContent = `ใช้ 7% = ${fmtMoney(calc)}`;
  const parts = [];
  if (Math.abs(header - sum) > 0.005) {
    parts.push(el("span", {}, "ยอดรวมที่ตั้งไว้ ", el("span", { class: "big", text: fmtMoney(header) })));
    parts.push(el("button", {
      class: "btn", text: on ? "ตั้งยอดรวม = รวมทั้งสิ้น" : "ตั้งยอดรวม = ผลรวมรายการ",
      onclick: () => { state.totalManual = false; linesChanged(); },
    }));
  }
  $("totalsMismatch").replaceChildren(...parts);
}

function buildPayload() {
  const veh = selectedVehicle($("evVehicle"));
  const v = (id) => $(id).value.trim();
  // Bill files first, then reference photos -- the server relies on this
  // order (each line's file_index is an index into `attachments`).
  const bill_extractions = {};
  (state.draft?.bills || []).forEach((b) => { if (b.ok && b.extraction) bill_extractions[String(b.file_index)] = b.extraction; });
  return {
    vehicle_id: veh ? veh.id : null,
    source: "bill",
    event: {
      event_date: v("evDate") || null, vendor: v("evVendor") || null, branch: v("evBranch") || null,
      mileage: num(v("evMileage")) || null, next_service_mileage: num(v("evNext")) || null,
      total_cost: num(v("evTotal")) || null, notes: v("evNotes"),
      low_confidence_fields: state.draft ? state.draft.event.low_confidence_fields : [],
    },
    line_items: readLines(),
    attachments: [
      ...state.billFiles.map((f) => ({ type: "bill", filename: f.name })),
      ...state.refFiles.map((f) => ({ type: "reference_photo", filename: f.name })),
    ],
    bill_extractions,
    fixes_request_ids: selectedFixIds(),
  };
}

function showReviewError(text) {
  const err = $("reviewError");
  err.hidden = !text;
  err.textContent = text || "";
}

let saving = false;

async function confirmSave() {
  if (saving) return;
  const p = buildPayload();
  const problems = [];
  if (!p.vehicle_id) problems.push("ยังไม่ได้เลือกรถ");
  if (!p.event.event_date) problems.push("ยังไม่ได้ใส่วันที่");
  if (!p.line_items.length) problems.push("ไม่มีรายการในบิล");
  if (!state.billFiles.length) problems.push("ไม่มีไฟล์บิล (ตัวอย่างข้อมูล บันทึกไม่ได้)");
  showReviewError(problems.join(" · "));
  if (problems.length) return;

  saving = true;
  const btn = $("confirmBtn");
  btn.disabled = true;
  btn.textContent = "กำลังบันทึก…";
  try {
    let res = await postEvent(p, false);
    if (res.status === 409) {
      const dup = (await res.json()).duplicates || [];
      const names = dup.map((d) => `${d.filename} (บันทึกไว้เมื่อ ${beDateOf(new Date(d.saved_at))})`).join("\n");
      if (!confirm(`บิลนี้เคยบันทึกไว้แล้ว:\n${names}\n\nต้องการบันทึกซ้ำอีกครั้งไหม?`)) return;
      res = await postEvent(p, true);
    }
    if (!res.ok) {
      let detail = "";
      try { detail = (await res.json()).detail || ""; } catch (_) { /* not json */ }
      showReviewError(detail || `บันทึกไม่สำเร็จ (HTTP ${res.status}) — ข้อมูลที่กรอกยังอยู่ ลองอีกครั้ง`);
      return;
    }
    const saved = await res.json();
    const rest = evLateFiles(p);                            // the other photos after the first dozen: onto the saved bill, a few at a time
    const late = rest.length ? await sendLatePhotos(saved.event_id, rest, (d, all) => { btn.textContent = `กำลังอัปโหลดรูป ${d}/${all}…`; }) : null;
    showLatePhotos(saved.event_id, late);
    const veh = selectedVehicle($("evVehicle"));
    $("doneText").textContent =
      `${veh ? vehicleLabel(veh) : ""} · ${beDate(p.event.event_date)} · ${p.line_items.length} รายการ · ${state.billFiles.length + state.refFiles.length - (late ? late.files.length : 0)} ไฟล์ (รหัส ${saved.event_id.slice(0, 8)})`;
    const closed = p.fixes_request_ids.length;
    const tyresNote = await saveTyrePick(veh, p, saved.event_id);
    $("doneClosed").hidden = closed === 0 && !tyresNote;
    $("doneClosed").textContent = [closed ? `ปิดงานซ่อมให้แล้ว ${closed} งาน` : "", tyresNote].filter(Boolean).join(" · ");
    resetAfterSave();
    rqSaved(veh ? veh.id : null);                          // off the queue of bills waiting to be checked
    doneTruck(veh);
    showView("done");
  } catch (err) {
    showReviewError("เชื่อมต่อเซิร์ฟเวอร์ไม่ได้ — ข้อมูลที่กรอกยังอยู่ ลองอีกครั้ง");
  } finally {
    saving = false;
    btn.disabled = false;
    btn.textContent = "ยืนยันและบันทึก";
  }
}

// ---- a tyre bill: pick the wheels right here, before saving (the tyres go on the truck's ยาง section with this bill)
const TP_SIZE = /(\d{3})\s*\/\s*(\d{2})\s*(?:Z?R|-)?\s*(\d{2}(?:\.\d)?)/i;
const TP_NOT = /ยางใน|จุ๊บ|ปะ|ยางกันฝุ่น|ยางแท่น|ยางรอง|ยางหูโช้ค|ยางกันกระแทก|ยางปัด|ท่อยาง|ลูกยาง|ยางฝา|ยางเบ้า|ยางกัน|ยางโอริง|ยางหิ้ว|ยางรัด|ซีลยาง/;
const TP_BRANDS = ["MICHELIN", "BRIDGESTONE", "DUNLOP", "YOKOHAMA", "GOODYEAR", "MAXXIS", "DEESTONE", "OTANI", "TOYO", "HANKOOK", "FALKEN", "CONTINENTAL", "KUMHO", "NITTO", "PIRELLI"];
// a tyre: "225/75R14" alone is enough (the reading sometimes gets the word wrong: "ขางเรเดียล"); else the word and a size / เรเดียล
const tpIsTyre = (d) => !TP_NOT.test(d || "") && (/\d{3}\s*\/\s*\d{2}\s*Z?R\s*\d{2}/i.test(d || "")
  || (/ยาง|เรเดียล|tire|tyre/i.test(d || "") && (TP_SIZE.test(d || "") || /เรเดียล|ยางนอก/.test(d || ""))));
const tpSize = (d) => { const m = TP_SIZE.exec(d || ""); return m ? `${m[1]}/${m[2]}R${m[3]}` : ""; };
const tpBrand = (d) => { const up = String(d || "").toUpperCase(); const b = TP_BRANDS.find((x) => up.includes(x)); return b ? b[0] + b.slice(1).toLowerCase() : ""; };
const tp = { vehicleId: null, data: null, picked: new Set(), seq: 0, touched: false, suggested: "" };

// which wheels a tyre bill most likely is, from the truck's sizes: a size that is only the front's -> the front pair, only the rear's -> the
// rear wheels; as many tyres as the truck has wheels -> all. Same size front and rear (or a 6-wheeler's 2 rear tyres) -> no guess.
function tpSuggest(d, size, qty) {
  const s = d.spec || {}, all = d.positions.map((w) => w.position);
  const front = all.filter((p) => p === "FL" || p === "FR"), rear = all.filter((p) => !front.includes(p));
  if (qty >= all.length) return { picks: all, why: "จำนวนเส้นเท่ากับจำนวนล้อ" };
  if (!size) return { picks: [], why: "" };
  const isFront = s.front_size === size, isRear = s.rear_size === size;
  if (isFront && isRear) return { picks: [], why: `ขนาด ${size} ใช้ทั้งหน้าและหลัง — เลือกเองว่าล้อไหน` };
  if (isFront && qty === front.length) return { picks: front, why: `${size} = ยางหน้า` };
  if (isRear && qty === rear.length) return { picks: rear, why: `${size} = ยางหลัง` };
  if (isFront || isRear) return { picks: [], why: `${size} = ยาง${isFront ? "หน้า" : "หลัง"} แต่มี ${qty} เส้น — เลือกเองว่าล้อไหน` };
  return { picks: [], why: s.front_size || s.rear_size ? `${size} ไม่ตรงกับขนาดยางที่บันทึกไว้ของรถคันนี้ (หน้า ${s.front_size || "–"} · หลัง ${s.rear_size || "–"})` : "" };
}

async function renderTyrePick() {
  const card = $("tyrePickCard");
  if (!card) return;
  const sel = $("evVehicle");
  const veh = sel ? selectedVehicle(sel) : null;
  const lines = state.draft ? readLines().filter((l) => tpIsTyre(l.description)) : [];
  if (!lines.length) { card.hidden = true; return; }
  card.hidden = false;
  if (!veh) { fill(card, el("h2", { text: "ยางในบิลนี้" }), el("p", { class: "warn-text small", text: "⚠ ยังไม่ได้เลือกรถ — เลือกรถด้านบนก่อน แล้วระบบจะแนะนำล้อให้ตามขนาดยางของรถคันนั้น" })); return; }
  if (tp.vehicleId !== veh.id) {
    tp.vehicleId = veh.id; tp.data = null; tp.picked = new Set(); tp.touched = false; tp.suggested = "";
    const seq = ++tp.seq;
    fill(card, el("h2", { text: "ยางในบิลนี้" }), el("p", { class: "muted small", text: "กำลังโหลดล้อของรถคันนี้…" }));
    try { const d = await api(`/api/vehicles/${veh.id}/tyres`); if (seq === tp.seq) tp.data = d; } catch (err) { if (seq === tp.seq) tp.data = { error: err.message }; }
    if (seq !== tp.seq) return;
  }
  const d = tp.data;
  if (!d || d.error || d.ready === false) {
    fill(card, el("h2", { text: "ยางในบิลนี้" }), el("p", { class: "muted small", text: d && d.error ? `โหลดล้อไม่สำเร็จ: ${d.error} — บันทึกบิลได้ แล้วใส่ตำแหน่งทีหลังที่หน้ารถ` : "ใส่ตำแหน่งยางได้ที่หน้ารถหลังบันทึก" }));
    return;
  }
  const qty = lines.reduce((n, l) => n + (l.quantity || 1), 0);
  const sizes = [...new Set(lines.map((l) => tpSize(l.description)).filter(Boolean))];
  const hint = tpSuggest(d, sizes.length === 1 ? sizes[0] : "", qty);
  if (!tp.touched) { tp.picked = new Set(hint.picks); tp.suggested = hint.picks.length ? `แนะนำจากขนาดยางของรถเบอร์ ${veh.truck_number || "?"} (${hint.why}) — แก้ได้` : ""; }
  const age = (m) => (m == null ? "" : m < 12 ? `${m} ด.` : `${Math.floor(m / 12)} ปี`);
  const boxes = d.positions.map((w) => {
    const b = el("input", { type: "checkbox", value: w.position, checked: tp.picked.has(w.position) });
    b.addEventListener("change", () => { tp.touched = true; b.checked ? tp.picked.add(w.position) : tp.picked.delete(w.position); count.textContent = countText(); limit(); });
    const auto = !tp.touched && hint.picks.includes(w.position);
    return el("label", { class: `check ty-pick${auto ? " ty-suggest" : ""}`, title: auto ? "ระบบเลือกให้จากขนาดยาง — แก้ได้" : "" }, b, ` ${w.label}`, w.tyre ? el("span", { class: "muted small", text: ` (เดิม ${[w.tyre.brand, age(w.months)].filter(Boolean).join(" · ") || "มีข้อมูล"})` }) : null);
  });
  const countText = () => `เลือกแล้ว ${tp.picked.size} / ${qty} ล้อ`;
  const count = el("span", { class: "muted small", text: countText() });
  const sz = sizes.length === 1 ? sizes[0] : "", fs = (d.spec || {}).front_size || "", rs = (d.spec || {}).rear_size || "";
  const wrongAxle = (pos) => !!(sz && fs && rs && fs !== rs && ((["FL", "FR"].includes(pos) && sz === rs) || (!["FL", "FR"].includes(pos) && sz === fs)));
  const limit = () => boxes.forEach((l) => { const i = l.querySelector("input"); i.disabled = wrongAxle(i.value) || (!i.checked && tp.picked.size >= qty); });   // no more wheels than tyres; never the wrong axle
  limit();
  fill(card, el("h2", {}, "ยางในบิลนี้ ", el("span", { class: "muted small", text: `${lines.map((l) => `${tpSize(l.description) || l.description} × ${l.quantity || 1}`).join(", ")} — เลือกล้อที่เปลี่ยน (ไม่เลือกก็ได้ ใส่ทีหลังที่หน้ารถ)` })),
    el("div", { class: "ty-picks" }, ...boxes), count,
    tp.suggested && !tp.touched ? el("p", { class: "muted small", text: tp.suggested }) : !hint.picks.length && hint.why ? el("p", { class: "muted small", text: hint.why }) : null);
}

// after the bill is saved: the picked wheels get the new tyres, pointing at this bill
async function saveTyrePick(veh, p, eventId) {
  if (!veh || tp.vehicleId !== veh.id || !tp.picked.size) { tp.vehicleId = null; return ""; }
  const line = p.line_items.find((l) => tpIsTyre(l.description)) || {};
  const price = line.unit_cost || (line.line_total && line.quantity ? line.line_total / line.quantity : null);
  const positions = [...tp.picked];
  tp.vehicleId = null; tp.picked = new Set();
  try {
    await api(`/api/vehicles/${veh.id}/tyres`, jsonOpts("POST", { positions, fitted_on: p.event.event_date, fitted_km: p.event.mileage, size: tpSize(line.description),
      brand: tpBrand(line.description), price, vendor: p.event.vendor, event_id: eventId }));
    return `ใส่ยาง ${positions.length} ล้อให้แล้ว`;
  } catch (err) {
    return `บันทึกล้อไม่สำเร็จ (${err.message}) — ใส่ตำแหน่งได้ที่หน้ารถ`;
  }
}

// Any number of photos on one bill (owner, 25 Dec 2026: 20+ photos dropped on a bill were refused as "too many files"). The bill's own
// files always go with the bill, in the one call that saves it; so do the other photos up to EV_FIRST files in all. The other photos
// after that follow onto the saved bill EV_CHUNK at a time (sendLatePhotos), so a big drop is never one huge upload.
const EV_FIRST = 12, EV_CHUNK = 8;
const evFirstCount = (payload, files) => Math.max(payload.attachments.filter((a) => a.type === "bill").length, Math.min(files.length, EV_FIRST));
const evLateFiles = (payload, files = [...state.billFiles, ...state.refFiles]) => files.slice(evFirstCount(payload, files));

function postEvent(payload, allowDuplicates, files = [...state.billFiles, ...state.refFiles]) {
  const n = evFirstCount(payload, files);
  const fd = new FormData();
  fd.append("payload", JSON.stringify({ ...payload, attachments: payload.attachments.slice(0, n) }));
  fd.append("allow_duplicates", allowDuplicates ? "true" : "false");
  files.slice(0, n).forEach((f) => fd.append("files", f.blob, f.name));
  return fetch("/api/events", { method: "POST", body: fd, headers: { "X-App-Token": state.token } });
}

// one call of other photos onto a saved bill; a photo the bill already has is passed over by the server (skip_same)
async function evSendPhotos(eventId, files) {
  const fd = new FormData();
  files.forEach((f) => fd.append("files", f.blob, f.name));
  fd.append("kind", "reference_photo");
  fd.append("skip_same", "true");
  let res;
  try { res = await fetch(`/api/events/${eventId}/files`, { method: "POST", body: fd, headers: { "X-App-Token": state.token } }); }
  catch (_) { throw new Error("เชื่อมต่อเซิร์ฟเวอร์ไม่ได้"); }
  if (res.ok) return;
  let detail = "";
  try { detail = (await res.json()).detail || ""; } catch (_) { /* not json */ }
  const err = new Error(detail || `HTTP ${res.status}`);
  err.status = res.status;
  throw err;
}

// The rest of a bill's other photos, EV_CHUNK at a time. A call that fails for the connection or the server is tried 3 times; one the
// server refuses (a file it cannot open) is sent again photo by photo, so only the bad photo stays out. Returns what could not be
// added: {files, why} -- the bill itself is saved already.
async function sendLatePhotos(eventId, files, onProgress = () => {}) {
  const failed = [];
  let why = "", done = 0;
  const refused = (err) => err.status >= 400 && err.status < 500 && err.status !== 408 && err.status !== 429;
  const send = async (part) => {
    for (let tries = 1; ; tries++) {
      try { await evSendPhotos(eventId, part); return; }
      catch (err) {
        if (refused(err) || tries >= 3) throw err;
        await new Promise((r) => setTimeout(r, 1500 * tries));
      }
    }
  };
  for (let i = 0; i < files.length; i += EV_CHUNK) {
    const part = files.slice(i, i + EV_CHUNK);
    onProgress(done, files.length);
    try { await send(part); }
    catch (err) {
      if (refused(err) && part.length > 1) {
        for (const f of part) {
          try { await send([f]); } catch (e) { failed.push(f); why = e.message; }
        }
      } else { failed.push(...part); why = err.message; }
    }
    done += part.length;
  }
  onProgress(done, files.length);
  return { files: failed, why };
}

// ---- scans read in the background (ใบเบิก: advances.js, ใบลงเวลา: attendance_slips.js): any number of files (owner, 25 Dec 2026:
// photos are never limited). A drop goes up `part` files at a time; every part but the last is only stored (url(true): ?hold=1) and
// the last one starts ONE read of them all, so no upload is huge. A stored part that fails for the connection or the server is tried
// 3 times; the last part is sent once, as before (it may have started the read). -> {ok, status, body, error, sent (files that got
// there), total}
function scanPartXhr(url, files, headers, onFraction) {
  return new Promise((resolve) => {
    const fd = new FormData();
    files.forEach((f) => fd.append("files", f, f.name));
    const xhr = new XMLHttpRequest();
    xhr.open("POST", url);
    xhr.upload.onprogress = (e) => { if (e.lengthComputable) onFraction(e.loaded / e.total); };
    xhr.onload = () => {
      let j = {};
      try { j = JSON.parse(xhr.responseText || "{}"); } catch (e) { /* not json */ }
      resolve({ status: xhr.status, body: j });
    };
    xhr.onerror = () => resolve({ status: 0, body: { detail: "เชื่อมต่อเซิร์ฟเวอร์ไม่ได้ — ลองอีกครั้ง" } });
    try {
      Object.entries(headers).forEach(([k, v]) => xhr.setRequestHeader(k, v));
      xhr.send(fd);
    } catch (e) { resolve({ status: -1, body: { detail: !isPlainAscii(state.token) ? NOT_ENGLISH_KEYS : e.message } }); }
  });
}

async function sendScanParts({ url, files, headers, part = 10, onProgress = () => {} }) {
  const size = (list) => list.reduce((n, f) => n + (f.size || 1), 0);
  const all = size(files);
  let before = 0, sent = 0;
  for (let i = 0; i < files.length; i += part) {
    const chunk = files.slice(i, i + part), last = i + part >= files.length;
    let r;
    for (let tries = 1; ; tries++) {
      r = await scanPartXhr(url(!last), chunk, headers(), (frac) => onProgress(Math.min(100, Math.round(((before + frac * size(chunk)) / all) * 100))));
      if (last || tries >= 3 || !(r.status === 0 || r.status >= 500)) break;
      await new Promise((go) => setTimeout(go, 1500 * tries));
    }
    if (!(r.status >= 200 && r.status < 300)) return { ok: false, status: r.status, body: r.body, error: r.body.detail || `HTTP ${r.status}`, sent, total: files.length };
    before += size(chunk);
    sent += chunk.length;
    if (last) return { ok: true, status: r.status, body: r.body, sent, total: files.length };
  }
  return { ok: false, status: 0, body: {}, error: "ยังไม่ได้เลือกไฟล์", sent: 0, total: 0 };
}

// what to say when a drop stopped part-way: the files that got there are stored; `reading` = their read could be started
const scanPartNote = (r, reading) => (r.sent ? ` — ส่งแล้ว ${r.sent} จาก ${r.total} ไฟล์ ${reading ? "และกำลังอ่านอยู่ ส่งไฟล์ที่เหลือหลังอ่านเสร็จ" : "แต่ยังไม่ได้อ่าน ส่งไฟล์ที่เหลืออีกครั้ง ระบบจะอ่านทั้งหมด"}` : "");

// the saved screen: other photos that did not make it onto the bill, with a button to send them again (the bill is saved either way)
function showLatePhotos(eventId, late) {
  const box = $("doneLate");
  if (!late || !late.files.length) { box.hidden = true; box.replaceChildren(); return; }
  const btn = el("button", { class: "btn small", type: "button", text: "อัปโหลดรูปที่เหลืออีกครั้ง" });
  btn.addEventListener("click", async () => {
    btn.disabled = true;
    const again = await sendLatePhotos(eventId, late.files, (d, all) => { btn.textContent = `กำลังอัปโหลดรูป ${d}/${all}…`; });
    showLatePhotos(eventId, again);
    if (!again.files.length) { box.hidden = false; fill(box, el("span", { class: "small", text: `แนบรูปที่เหลือครบแล้ว ${late.files.length} รูป` })); }
  });
  box.hidden = false;
  fill(box, el("span", { class: "error small", text: `บิลบันทึกแล้ว แต่รูปอื่นๆ ${late.files.length} รูปยังไม่ได้แนบ${late.why ? ` (${late.why})` : ""} ` }), btn);
}

function resetAfterSave() {
  [...state.billFiles, ...state.refFiles].forEach((f) => URL.revokeObjectURL(f.url));
  state.billFiles.length = 0;
  state.refFiles.length = 0;
  state.draft = null;
  showReviewError("");
  renderPicked();
  $("vehicleSelect").value = "";
  clearAttachment();
  loadBoard();            // the requests this bill closed move off the board
}

// --------------------------------------------------------------- the access key
// Kept on this device (localStorage) so a phone does not ask for it again every time the tab is closed; an older key
// kept for the tab only (sessionStorage) is picked up once. Storage can be blocked (private window): then it is just
// remembered until the tab closes.
function storedToken() {
  try { return localStorage.getItem("vt_token") || sessionStorage.getItem("vt_token") || ""; } catch (e) { return ""; }
}

function saveToken(token) {
  try { localStorage.setItem("vt_token", token); } catch (e) { /* blocked: the in-memory copy still works for this visit */ }
  try { sessionStorage.setItem("vt_token", token); } catch (e) { /* ignore */ }
}

// --------------------------------------------------------------- init
async function init() {
  const bootHash = location.hash;       // a bookmarked / reloaded truck or bill page: kept through start-up, routed to once the data is loaded
  const params = new URLSearchParams(location.search);
  state.token = params.get("token") || storedToken();
  if (!isPlainAscii(state.token)) { state.token = ""; saveToken(""); }          // a code saved with the Thai keyboard on can never work: forget it
  if (params.get("token")) { saveToken(state.token); history.replaceState(null, "", location.pathname + (params.get("sample") ? "?sample=1" : "") + location.hash); }
  if (params.get("invite")) { initTheme(); showInvite(params.get("invite")); return; }          // the one-time link: choose a password (users.js)

  wireDrop("billDrop", "billInput", state.pickBills, true);
  wireDrop("refDrop", "refInput", state.pickRefs, false);
  $("extractBtn").addEventListener("click", rqEnqueue);
  $("backBtn").addEventListener("click", () => { rq.cur = null; showView("capture"); });
  $("confirmBtn").addEventListener("click", confirmSave);
  $("newBtn").addEventListener("click", rqNext);
  initBillQueue();
  $("toBoardBtn").addEventListener("click", () => showView("board"));
  $("navBoard").addEventListener("click", () => { showView("board"); loadDueStrip(); });
  $("navBills").addEventListener("click", () => showView(lastBillView));
  $("navDash").addEventListener("click", () => { showView("dash"); loadDashboard(); });
  $("navRoster").addEventListener("click", () => goHash("#roster"));
  $("navLog").addEventListener("click", () => goHash("#log"));
  $("navWhere").addEventListener("click", () => goHash("#where"));
  $("navGps").addEventListener("click", () => goHash("#gps"));
  $("navPlan").addEventListener("click", () => goHash("#plan"));
  $("navTyreStock").addEventListener("click", () => goHash("#tyre-stock"));
  $("navOdometers").addEventListener("click", () => goHash("#odometers"));
  $("navAccounts").addEventListener("click", () => goHash("#accounts"));
  $("navAccountsIn").addEventListener("click", () => goHash("#accounts-in"));
  $("navElectricity").addEventListener("click", () => goHash("#electricity"));
  $("navRoutes").addEventListener("click", () => goHash("#routes"));
  $("navSalesSheets").addEventListener("click", () => goHash("#sales-sheets"));
  $("navDriverDays").addEventListener("click", () => goHash("#driver-days"));
  $("navTaxInvoices").addEventListener("click", () => goHash("#tax-invoices"));
  $("navSunfood").addEventListener("click", () => goHash("#sunfood"));
  $("navCustomers").addEventListener("click", () => goHash("#customers"));
  $("navIceOrders").addEventListener("click", () => goHash("#ice-orders"));
  $("navCashFuel").addEventListener("click", () => goHash("#cash-fuel"));
  $("navLicences").addEventListener("click", () => goHash("#licences"));
  $("navFohClean").addEventListener("click", () => goHash("#foh-clean"));
  $("navOa").addEventListener("click", () => goHash("#oa"));
  $("navPayables").addEventListener("click", () => goHash("#payables"));
  $("loginForm").addEventListener("submit", loginWithName);
  $("logoutBtn").addEventListener("click", logout);
  $("navSettings").addEventListener("click", () => goHash("#settings"));
  $("navMgr").addEventListener("click", () => goHash("#mgr"));
  $("navEmployees").addEventListener("click", () => goHash("#employees"));
  $("navLoans").addEventListener("click", () => goHash("#loans"));
  $("navAttendance").addEventListener("click", () => goHash("#attendance"));
  $("navPayroll").addEventListener("click", () => goHash("#payroll"));
  $("navAdvances").addEventListener("click", () => goHash("#advances"));
  $("navForms").addEventListener("click", () => goHash("#forms"));
  $("navDocs").addEventListener("click", () => goHash("#documents"));
  $("navMgrCal").addEventListener("click", () => goHash("#mgr-calendar"));
  $("navMgrRecurring").addEventListener("click", () => goHash("#mgr-recurring"));
  $("navMachIndex").addEventListener("click", () => goHash("#machinery"));
  $("navMachParts").addEventListener("click", () => goHash("#machine-parts"));
  $("navMachPlan").addEventListener("click", () => goHash("#machine-plan"));
  $("navMachLog").addEventListener("click", () => goHash("#machine-log"));
  $("navPurchases").addEventListener("click", () => goHash("#purchases"));
  $("navStock").addEventListener("click", () => goHash("#stock"));
  initSidebar();
  initTheme();
  // The button only re-checks lines where it can help: ones whose wording the
  // user edited, or whose category the model flagged as unsure. Everything else
  // was categorized from the PHOTO at extraction time, which a text-only
  // re-check can't beat -- re-sorting those could only make them worse.
  $("recatBtn").addEventListener("click", () => {
    const rows = [...document.querySelectorAll("#billBlocks tbody tr")];
    const eligible = rows.filter((tr) => tr.dataset.descEdited === "1" || tr.dataset.catUncertain === "1");
    if (!eligible.length) {
      setCatStatus("ไม่มีรายการที่ต้องจัดหมวดใหม่ — ยังไม่ได้แก้ชื่อรายการไหน และระบบมั่นใจหมวดทุกรายการ");
      return;
    }
    recategorize(eligible);
  });
  $("tokenSave").addEventListener("click", () => {
    const typed = $("tokenInput").value.trim();
    $("tokenError").textContent = NOT_ENGLISH_KEYS;
    $("tokenError").hidden = isPlainAscii(typed);
    if (!isPlainAscii(typed)) { $("tokenInput").value = ""; $("tokenInput").focus(); return; }
    try { sessionStorage.setItem("vt_code_tried", "1"); } catch (e) { /* storage blocked: no message, as before */ }
    state.token = typed; saveToken(state.token); location.href = "/"; });

  showView("home");                     // the app opens on the home page (clears the hash, as every non-truck page does)
  if (bootHash) history.replaceState(null, "", location.pathname + location.search + bootHash);
  await loadMeta();
  await initBoard();
  initDashboard();
  initHome();
  initFleet();
  initLog();
  initRoster();
  initEmployees();
  initLoans();
  initAttendance();
  initDocuments();
  initMachinery();
  initBuy();
  initPlan();
  initMgr();
  initManual();
  if (isStaff()) {                        // a person with their own sign-in: straight to their first menu, never the owner's home page
    if (location.hash && staffMayOpen(decodeURIComponent(location.hash.slice(1)))) route();
    else if (state.me.home) goHash(state.me.home);
    else { showView("home"); fill($("homeView"), el("p", { class: "card", text: "ยังไม่มีเมนูให้ใช้ — ขอเจ้าของเพิ่มเมนูให้" })); }
    return;
  }
  if (location.hash) route();
  else if (params.get("tab") !== "dash" && !params.get("sample")) loadHome();
  if (params.get("tab") === "dash") { showView("dash"); loadDashboard(); }
  if (params.get("sample")) {
    state.draft = await api("/api/dev/sample-draft");
    render(state.draft, null);
    showView("review");
  }
}

async function loadMeta() {
  try {
    const meta = await api("/api/meta");
    state.categories = meta.categories;
    state.vehicles = meta.vehicles;
    board.fixers = meta.fixers || [];
    board.shops = meta.shops || [];
    board.shopContacts = meta.shop_contacts || {};
    state.usages = meta.usages || [];
    state.branches = meta.branches || [];
    state.fleetReady = meta.fleet_ready;
    state.fleetV7 = !!meta.fleet_v7;
    state.fleetV8 = !!meta.fleet_v8;
    state.me = meta.me || null;
    applyMe();
    state.vehicleClasses = meta.vehicle_classes || [];
    $("addShop").replaceChildren(el("option", { value: "", text: "ยังไม่ได้ส่งอู่ (รอซ่อม)" }), ...board.shops.map((n) => el("option", { value: n, text: `ส่งอู่เลย: ${n}` })));
    $("tokenBox").hidden = true;
    document.body.classList.remove("signed-out", "booting");
    fillVehicleSelect($("vehicleSelect"));
    fillVehicleSelect($("addVehicle"));
    if (typeof startToday === "function") startToday();          // the bar at the top and the numbers beside the menu
  } catch (err) {
    $("tokenBox").hidden = false;
    document.body.classList.remove("booting");
    if (err.status === 403 || err.status === 503) { document.body.classList.add("signed-out"); setTimeout(() => $("loginUser").focus(), 0); }
    // a wrong access code used to just bring the login card back with no word (owner, 21 Nov 2026: "I typed my password, it didn't work")
    let tried = false;
    try { tried = sessionStorage.getItem("vt_code_tried") === "1"; sessionStorage.removeItem("vt_code_tried"); } catch (e) { /* blocked */ }
    if (tried && err.status === 403) {
      $("tokenError").textContent = "รหัสเข้าใช้งานไม่ถูกต้อง — ถ้าเป็นรหัสผ่านของชื่อผู้ใช้ ให้ใส่ที่ช่อง “ชื่อเข้าระบบ” และ “รหัสผ่าน” ด้านบนแทน";
      $("tokenError").hidden = false;
      const det = $("tokenInput").closest("details"); if (det) det.open = true;
    }
    $("vehicleSelect").replaceChildren(el("option", { value: "", text: err.status === 403 || err.status === 503 ? "ต้องใส่รหัสเข้าใช้งานก่อน" : "โหลดรายชื่อรถไม่สำเร็จ" }));
  }
}

init();
