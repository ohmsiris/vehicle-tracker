"use strict";

// Record page > "ช่างทำเอง (กรอกเอง)": the internal mechanic's own work, entered by hand.
// No bill and no AI reading. It saves through the same POST /api/events as a bill
// (source = "manual"), so it lands in the same history, dashboard and board:
// a manual entry can close the repair requests of that truck, exactly like a bill.
//
// Loaded BEFORE app.js; nothing here runs at load time. Uses helpers from the other
// scripts (state, board, el, $, lineRow, recategorize, selectedVehicle ...) at call time.

const manual = { mode: "queue", saving: false };   // the recording page opens on "แจ้งซ่อม / เข้าคิว"

// Quick buttons for the jobs done most (owner, 1 Dec 2026: "update the blue cards so we have more"): every job found in about 5 or more
// saved repairs (bills + entries, 473 checked on 1 Dec 2026, spellings folded: เบรค/เบรก, L/R/ซ้าย/ขวา, ไส้กรอง/กรอง, เปลี่ยน/ถ่าย ...), with
// the category it was filed under most. Grouped by category (the group used most first), the jobs in a group most used first.
// Categories must be names from the categories table (the server refuses anything else).
const PRESETS = [
  ["ถ่ายน้ำมันเครื่อง", "ไส้กรองและของเหลว"],
  ["เปลี่ยนกรองน้ำมันเครื่อง", "ไส้กรองและของเหลว"],
  ["ถ่ายน้ำมันเบรก", "ไส้กรองและของเหลว"],
  ["เปลี่ยนกรองโซล่า", "ไส้กรองและของเหลว"],
  ["ถ่ายน้ำมันเกียร์", "ไส้กรองและของเหลว"],
  ["เติมน้ำกลั่นแบตเตอรี่", "ไส้กรองและของเหลว"],
  ["ถ่ายน้ำมันเฟืองท้าย", "ไส้กรองและของเหลว"],
  ["เปลี่ยนน้ำยาหม้อน้ำ", "ไส้กรองและของเหลว"],
  ["ถ่ายน้ำมันเพาเวอร์", "ไส้กรองและของเหลว"],
  ["เป่า / ทำความสะอาดกรองอากาศ", "ไส้กรองและของเหลว"],
  ["อัดจาระบี", "ไส้กรองและของเหลว"],
  ["เปลี่ยนกรองอากาศ", "ไส้กรองและของเหลว"],
  ["ถ่ายน้ำมันคลัตช์", "ไส้กรองและของเหลว"],
  ["เปลี่ยนกรองแอร์", "ไส้กรองและของเหลว"],
  ["จาระบีลูกปืนล้อ / เปลี่ยนซีลล้อ", "ช่วงล่าง"],
  ["เปลี่ยนลูกปืนล้อ", "ช่วงล่าง"],
  ["เปลี่ยนบุช", "ช่วงล่าง"],
  ["เช็คช่วงล่าง", "ช่วงล่าง"],
  ["เปลี่ยนลูกหมาก", "ช่วงล่าง"],
  ["เปลี่ยนลูกยางโช้ค", "ช่วงล่าง"],
  ["เปลี่ยนผ้าเบรก", "เบรก"],
  ["เปลี่ยนลูกยางเบรก", "เบรก"],
  ["ตั้งเบรก / ล้างเบรก", "เบรก"],
  ["ปรับตั้งวาล์ว", "เครื่องยนต์"],
  ["เปลี่ยนสายพาน", "เครื่องยนต์"],
  ["ล้างท่อไอดี / EGR", "เครื่องยนต์"],
  ["ตรวจ / เติมลมยาง", "ล้อและยาง"],
  ["ปะยาง", "ล้อและยาง"],
  ["เปลี่ยนซีล / แหวนรองหัวฉีด", "ระบบเชื้อเพลิง"],
  ["เปลี่ยนท่อยาง", "ระบบหล่อเย็น"],
  ["ซ่อมหม้อน้ำ / ปั๊มน้ำ", "ระบบหล่อเย็น"],
  ["เปลี่ยนชุดคลัตช์", "คลัตช์"],
  ["เปลี่ยนกระจกมองข้าง", "ตัวถังและโครงรถ"],
  ["เปลี่ยนใบปัดน้ำฝน", "ตัวถังและโครงรถ"],
  ["เปลี่ยนแบตเตอรี่", "ระบบไฟฟ้า"],
  ["เปลี่ยนหลอดไฟ", "ระบบไฟฟ้า"],
];
// short names for the group labels (the categories' own names stay on the lines)
const PRESET_GROUP = { "ไส้กรองและของเหลว": "ของเหลว / ไส้กรอง", "ตัวถังและโครงรถ": "ตัวถัง" };

// "เปลี่ยนยาง" is not a line here (owner, 1 Dec 2026: "isn't gonna make it hard to track tires?"): it opens the truck's page at its tyres,
// with "บันทึกเปลี่ยนยาง" open (tyres.js), so the new tyres go on their wheels with their size, brand and shop.
function goTyreChange() {
  const veh = selectedVehicle($("vehicleSelect"));
  const note = $("mTyreNote");
  if (!veh) {
    note.hidden = false;
    note.textContent = "เลือกรถด้านบนก่อน แล้วกด “เปลี่ยนยาง” อีกครั้ง — ระบบจะพาไปหน้ารถคันนั้นที่ส่วนยาง";
    $("vehicleSelect").focus();
    return;
  }
  if (!veh.id) {                                         // the roster fell back to the CSV list: no truck page to go to
    note.hidden = false;
    note.textContent = "เปิดหน้ารถคันนี้ไม่ได้ตอนนี้ (โหลดรายชื่อรถจากฐานข้อมูลไม่สำเร็จ) — ลองโหลดหน้าใหม่";
    return;
  }
  if (typeof staffMayOpen === "function" && !staffMayOpen(`truck=${veh.id}`)) {
    note.hidden = false;
    note.textContent = "เปิดหน้ารถไม่ได้ (ไม่มีเมนูนี้) — ให้เจ้าของบันทึกเปลี่ยนยางที่หน้ารถ";
    return;
  }
  note.hidden = true;
  if (typeof ty !== "undefined") ty.openChangeFor = { id: veh.id, until: Date.now() + TY_GO_MS };   // used once, and only soon (tyres.js)
  goHash(`#truck=${veh.id}`);
}

function renderPresets() {
  const groups = [];
  for (const p of PRESETS) {
    let g = groups.find((x) => x.cat === p[1]);
    if (!g) groups.push(g = { cat: p[1], items: [] });
    g.items.push(p);
  }
  const chip = (p) => el("button", { class: "chipbtn", type: "button", text: p[0], onclick: () => addPreset(p) });
  $("mPresets").replaceChildren(...groups.map((g) => el("div", { class: "preset-group" },
    el("span", { class: "preset-label muted small", text: PRESET_GROUP[g.cat] || g.cat }),
    ...g.items.map(chip),
    g.cat === "ล้อและยาง" ? el("button", { class: "chipbtn chipgo", type: "button", id: "mTyreGo", text: "เปลี่ยนยาง →",
      title: "เปิดหน้ารถคันนี้ที่ส่วนยาง เพื่อบันทึกว่าเปลี่ยนล้อไหน ขนาด ยี่ห้อ ร้าน", onclick: goTyreChange }) : null)),
    el("p", { class: "warn-text small", id: "mTyreNote", hidden: true }));
}

const mRows = () => [...document.querySelectorAll("#manualLines tbody tr")];
const mHooks = { changed: () => manualTotals(), renumber: () => mRows().forEach((tr, i) => { tr.querySelector(".n").textContent = String(i + 1); }) };
const isBlankRow = (tr) => !tr.querySelector("[data-f=description]").value.trim() && !num(tr.querySelector("[data-f=line_total]").value);

// ------------------------------------------------------------------- mode
function setMode(mode) {
  manual.mode = mode;
  const man = mode === "manual", queue = mode === "queue";
  $("queueMode").hidden = !queue;
  $("vehicleCard").hidden = queue;                      // the request form has its own truck box
  $("photosCard").hidden = queue;
  $("billMode").hidden = man || queue;
  $("manualMode").hidden = !man;
  $("extractBtn").hidden = man || queue;
  $("manualSaveBtn").hidden = !man;
  $("vehicleNote").hidden = man;
  for (const [id, on] of [["modeQueue", queue], ["modeBill", mode === "bill"], ["modeManual", man]]) {
    $(id).classList.toggle("active", on);
    $(id).setAttribute("aria-selected", String(on));
  }
  $("captureError").hidden = true;
  showErrorIn("manualError", "");
  setCatStatus("");
  if (man) prepareManual();
}

function showErrorIn(id, text) {
  const n = $(id);
  n.hidden = !text;
  n.textContent = text || "";
}

// First time in manual mode (or after a save): a sensible empty form.
function prepareManual() {
  if (!$("mDate").value) $("mDate").value = todayISO();
  $("mDateCap").textContent = dateCaption($("mDate").value);
  fillWhoSelect();
  if (!$("mWho").value) setWho(WHO_IN_HOUSE);
  if (!mRows().length) addManualRow({});
  renderManualFixes();
  manualTotals();
}

// ---- who did it: ซ่อมในโรงงาน first (the place, not the mechanic's name -- owner, 11 Dec 2026), then every shop (a shop with several
// departments -- the Isuzu dealership's service centre and body shop -- once per department), then "อื่นๆ" to type a name. The text
// box mWho holds the value.
const WHO_OTHER = "__other";
const WHO_IN_HOUSE = "ซ่อมในโรงงาน";

function whoChoices() {
  const dir = board.shopContacts || {};
  const shops = board.shops.filter((s) => s !== WHO_IN_HOUSE).flatMap((s) => {
    const cs = (dir[s] || {}).contacts || [];
    return cs.length > 1 ? cs.map((c) => `${s} (${c.label})`) : [s];
  });
  return [...new Set([WHO_IN_HOUSE, ...shops])];
}

function fillWhoSelect() {
  const sel = $("mWhoSel");
  const keep = sel.value;
  sel.replaceChildren(...whoChoices().map((n) => el("option", { value: n, text: n })), el("option", { value: WHO_OTHER, text: "อื่นๆ (พิมพ์เอง)" }));
  if (keep) sel.value = keep;
}

function setWho(name) {
  const sel = $("mWhoSel");
  const known = [...sel.options].some((o) => o.value === name && o.value !== WHO_OTHER);
  sel.value = known ? name : WHO_OTHER;
  $("mWho").value = name || "";
  $("mWho").hidden = known;
}

// ------------------------------------------------------------------- rows
function addManualRow(item) {
  const tbody = document.querySelector("#manualLines tbody");
  const tr = lineRow(item, mHooks);
  tbody.append(tr);
  mHooks.renumber();
  manualTotals();
  return tr;
}

function addPreset([text, category]) {
  const blank = mRows().find(isBlankRow);
  if (blank) {                       // fill the empty row instead of leaving a gap
    blank.querySelector("[data-f=description]").value = text;
    blank.querySelector("[data-f=category]").value = category;
    blank.dataset.catManual = "1";
  } else {
    addManualRow({ description: text, category }).dataset.catManual = "1";
  }
}

function manualSum() {
  return mRows().reduce((s, tr) => s + num(tr.querySelector("[data-f=line_total]").value), 0);
}

function manualTotals() {
  const sum = Math.round(manualSum() * 100) / 100;
  $("mTotals").replaceChildren(sum > 0 ? el("span", {}, "รวมค่าใช้จ่าย ", el("span", { class: "big", text: `${fmtMoney(sum)} ฿` })) : "ไม่ใส่ราคาก็ได้ — ระบบเก็บเป็นรายการที่ทำ");
}

// ----------------------------------------------- closing waiting repairs
function renderManualFixes() {
  const veh = selectedVehicle($("vehicleSelect"));
  const mine = veh ? board.active.filter((r) => r.vehicle_id === veh.id) : [];
  $("manualFixesCard").hidden = manual.mode !== "manual" || mine.length === 0;
  $("manualFixesList").replaceChildren(...mine.map((r) => {
    const box = el("input", { type: "checkbox", "data-id": r.request_id });
    box.checked = board.attached.includes(r.request_id);
    return el("label", { class: "fixrow" }, box,
      el("span", {}, `${r.problem} `,
        el("span", { class: "muted small", text: r.status === "awaiting_bill" ? "(ซ่อมแล้ว รอบิล)" : r.status === "at_shop" ? `(อยู่ที่ ${r.shop})` : `(ยังไม่ได้ซ่อม · แจ้ง ${thDate(r.request_date)})` })));
  }));
}

// ------------------------------------------------------------------- save
function readManual() {
  const veh = selectedVehicle($("vehicleSelect"));
  const v = (id) => $(id).value.trim();
  const rows = mRows().filter((tr) => !isBlankRow(tr));
  const sum = Math.round(manualSum() * 100) / 100;
  return {
    vehicle_id: veh ? veh.id : null,
    source: "manual",
    event: {
      event_date: v("mDate") || null, performed_by: v("mWho") || null, mileage: num(v("mMileage")) || null,
      total_cost: sum > 0 ? sum : null, notes: v("mNotes") || null, summary: v("mSummary") || null,
    },
    line_items: rows.map((tr) => {
      const g = (n) => tr.querySelector(`[data-f=${n}]`).value.trim();
      return {
        file_index: null, description: g("description"), category: g("category") || null, quantity: num(g("quantity")) || null,
        unit: g("unit") || null, unit_cost: num(g("unit_cost")) || null, line_total: num(g("line_total")) || null,
      };
    }),
    attachments: state.pickRefs.map((f) => ({ type: "reference_photo", filename: f.name })),
    bill_extractions: {},
    fixes_request_ids: [...document.querySelectorAll("#manualFixesList input:checked")].map((b) => b.dataset.id),
  };
}

async function saveManual() {
  if (manual.saving) return;
  const p = readManual();
  const problems = [];
  if (!p.vehicle_id) problems.push("ยังไม่ได้เลือกรถ");
  if (!p.event.performed_by) problems.push("ยังไม่ได้ใส่ว่าใครทำ");
  if (!p.event.event_date) problems.push("ยังไม่ได้ใส่วันที่");
  if (!p.line_items.length) problems.push("ยังไม่ได้ใส่ว่าทำอะไร");
  showErrorIn("manualError", problems.join(" · "));
  if (problems.length) return;

  manual.saving = true;
  const btn = $("manualSaveBtn");
  btn.disabled = true;
  btn.textContent = "กำลังบันทึก…";
  try {
    const res = await postEvent(p, false, state.pickRefs);
    if (!res.ok) {
      let detail = "";
      try { detail = (await res.json()).detail || ""; } catch (_) { /* not json */ }
      showErrorIn("manualError", detail || `บันทึกไม่สำเร็จ (HTTP ${res.status}) — ข้อมูลที่กรอกยังอยู่ ลองอีกครั้ง`);
      return;
    }
    const saved = await res.json();
    const rest = evLateFiles(p, state.pickRefs);            // any number of photos: the ones after the first dozen follow a few at a time
    showLatePhotos(saved.event_id, rest.length ? await sendLatePhotos(saved.event_id, rest, (d, all) => { btn.textContent = `กำลังอัปโหลดรูป ${d}/${all}…`; }) : null);
    const veh = selectedVehicle($("vehicleSelect"));
    $("doneText").textContent = `${veh ? vehicleLabel(veh) : ""} · ${beDate(p.event.event_date)} · ${p.line_items.length} รายการ · ${p.event.performed_by} (รหัส ${saved.event_id.slice(0, 8)})`;
    const closed = p.fixes_request_ids.length;
    $("doneClosed").hidden = closed === 0;
    $("doneClosed").textContent = closed ? `ปิดงานซ่อมให้แล้ว ${closed} งาน` : "";
    state.pickRefs.forEach((f) => URL.revokeObjectURL(f.url));
    state.pickRefs.length = 0;                              // the photos went with this entry
    resetAfterSave();
    resetManualForm();
    rqSaved(null);
    doneTruck(veh);
    showView("done");
  } catch (err) {
    showErrorIn("manualError", "เชื่อมต่อเซิร์ฟเวอร์ไม่ได้ — ข้อมูลที่กรอกยังอยู่ ลองอีกครั้ง");
  } finally {
    manual.saving = false;
    btn.disabled = false;
    btn.textContent = "บันทึก";
  }
}

function resetManualForm() {
  document.querySelector("#manualLines tbody").replaceChildren();
  for (const id of ["mMileage", "mSummary", "mNotes"]) $(id).value = "";
  $("mDate").value = todayISO();
  showErrorIn("manualError", "");
  setCatStatus("");
}

// ------------------------------------- from the board's "ช่างทำเอง" button
// Opens this form for that repair request: truck, date and mechanic filled in, and the
// request ticked, so saving the entry completes it.
function startManualFor(request, who, dateISO) {
  board.attached = [request.request_id];
  board.attachedInfo = request;
  const idx = state.vehicles.findIndex((v) => v.id === request.vehicle_id);
  $("vehicleSelect").value = idx >= 0 ? String(idx) : "";
  showView("capture");
  setMode("manual");
  fillWhoSelect();
  setWho(who || WHO_IN_HOUSE);
  $("mDate").value = dateISO || todayISO();
  $("mDateCap").textContent = dateCaption($("mDate").value);
  const blank = mRows().find(isBlankRow);
  if (blank) blank.querySelector("[data-f=description]").value = request.problem || "";     // the reported problem is a good start
  renderManualFixes();
  renderAttachNote();
}

// --------------------------------------------------------------------- init
function initManual() {
  $("modeQueue").addEventListener("click", () => setMode("queue"));
  $("modeBill").addEventListener("click", () => setMode("bill"));
  $("modeManual").addEventListener("click", () => setMode("manual"));
  setMode(manual.mode);
  $("mAddRow").addEventListener("click", () => addManualRow({}));
  $("mWhoSel").addEventListener("change", () => {
    const other = $("mWhoSel").value === WHO_OTHER;
    $("mWho").hidden = !other;
    $("mWho").value = other ? "" : $("mWhoSel").value;
    if (other) $("mWho").focus();
  });
  // Typed names get a category automatically when you leave the box; this does every row at once (or retries).
  // Rows whose category came from a shortcut button, or that you picked yourself, are left alone.
  $("mRecat").addEventListener("click", () => {
    const rows = mRows().filter((tr) => tr.querySelector("[data-f=description]").value.trim());
    if (!rows.length) { setCatStatus("ยังไม่มีรายการให้จัดหมวด — พิมพ์ว่าทำอะไรก่อน"); return; }
    recategorize(rows);
  });
  $("manualSaveBtn").addEventListener("click", saveManual);
  renderPresets();
  bindDateField($("mDate"), $("mDateCap"));
  $("vehicleSelect").addEventListener("change", renderManualFixes);
  $("fixSelf").addEventListener("click", () => {
    if (!fixTarget) return;
    const request = fixTarget, who = $("fixBy").value.trim(), when = $("fixDate").value;
    $("fixDialog").close();
    startManualFor(request, who, when);
  });
}
