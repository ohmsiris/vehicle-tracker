"use strict";

// แผนซ่อมบำรุงรถ: the vehicle maintenance programme.
//   #plan        every truck: what is overdue / due soon, and (second tab) the settings: months per group, km per item
//   a truck page shows that truck's own plan underneath its details (renderTruckPlan, called from roster.js):
//   its group, an Isuzu-style chart (what the latest event did, what is overdue / unknown, the next rounds) and its history
// Lists are read-only; recording that something was done, or how far a truck drives, happens in a dialog.
// Data: /api/plan/* (app/service_plan.py). Loaded BEFORE app.js: nothing here runs at load time.

const pl = {
  opts: { ready: true, rule_sets: [], items: [], soon_days: 10 },
  overview: null, settings: null, reminder: null,
  simDays: 0, simTimer: null,                  // the "look ahead" slider: how many days from today
  detail: null,
  dlg: null,                       // what the open dialog is doing: { kind, vehicle, draft }
};

const PL_STATE_TEXT = { overdue: "เลยกำหนด", check: "ถึงเวลาเช็คเลขไมล์", soon: "ใกล้ถึงกำหนด", ok: "ปกติ", unknown: "ยังไม่มีประวัติ" };
const PL_BADGE = { overdue: "urgent", check: "warn", soon: "warn", ok: "ok", unknown: "" };
// waiting_bill (owner, 22 Dec 2026): the truck is back from the job that did this item and the bill has not come -- shown as
// "ทำแล้ว รอบิล", never as late; the bill starts the round again when it is saved (service_plan.mark_waiting_bill)
const plNeedsAttention = (i) => !i.waiting_bill && (i.state === "overdue" || i.state === "check" || i.state === "soon");
const PL_WAIT_TITLE = "รถกลับมาจากงานซ่อมที่มีรายการนี้แล้ว แต่ยังไม่มีบิล — บันทึกบิลแล้วรอบจะเริ่มนับใหม่เอง";
const plWaitChip = (i) => el("span", { class: "badge shop", title: PL_WAIT_TITLE, text: `${i.label} · ทำแล้ว รอบิล` });
// the truck's own mark, beside "อยู่ที่อู่": back from the repair, the bill to come
const plBackChip = (w) => (w ? el("span", { class: "badge shop", title: "งานซ่อมอยู่ในขั้น “กลับมา” ที่บอร์ดซ่อม — ยังไม่ได้เพิ่มบิล",
  text: `กลับมาแล้ว รอบิล${w.by ? ` · ${w.by}` : ""}${w.since ? ` · ${beDate(w.since)}` : ""}` }) : null);
// km first: "check" = read the odometer before sending the truck anywhere (the group's months have passed, or only the estimate is past the km)
const plCheckText = (i) => (i.check_reason === "estimate" ? "ประมาณว่าถึงระยะแล้ว — อ่านเลขไมล์ก่อน"
  : i.check_reason === "anomaly" ? "เลขไมล์ของรถคันนี้ผิดปกติ — ตรวจเลขไมล์ก่อน" : "ครบเวลาตามกลุ่ม — อ่านเลขไมล์ก่อน");
const plToday = () => { const d = new Date(); return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`; };
const plKm = (n) => (n === null || n === undefined ? "–" : `${baht(n)} กม.`);
const plMonths = (m) => (m === null || m === undefined ? "–" : `${Number.isInteger(m) ? m : (Math.round(m * 10) / 10)} เดือน`);

function plDueText(i) {
  if (i.state === "unknown") return "ยังไม่มีประวัติ";
  if (i.est_due) return "ครบระยะแล้ว (ประมาณจากเลขไมล์ล่าสุด ที่อ่านภายใน 30 วัน) — ถึงเวลาทำ";
  if (i.state === "check") return plCheckText(i);
  if (i.days_left === null) return "ปกติ";
  const by = i.due_by === "km" ? "ครบระยะทาง" : "ครบเวลา";
  if (i.days_left < 0) return `${by} เลยมา ${-i.days_left} วัน`;
  if (i.days_left === 0) return `${by} วันนี้`;
  return `${by} อีก ${i.days_left} วัน`;
}

function plKmPerDay(k) {
  if (!k || !k.value) return "ยังไม่มีข้อมูลระยะทาง";
  const base = `${Math.round(k.value)} กม./วัน`;
  return k.source === "default" ? `ประมาณ ${base} (ตามกลุ่มของรถคันนี้ — ยังไม่มีข้อมูลระยะทางจริง)` : `${base} (${k.note})`;
}

const plSourceText = (src) => (src === "bill" ? "จากบิล" : src === "baseline" ? "เริ่มนับ" : "ช่างทำเอง / บันทึกเอง");
const plLabel = (v) => [v.vehicle_number && v.vehicle_number !== v.plate_number ? `#${v.vehicle_number}` : null, v.plate_number, v.nickname].filter(Boolean).join(" · ");   // no number of its own: the plate once

// The day the page is looking at: today, or (slider) some days ahead. Nothing is saved by looking ahead.
const plAsOf = () => (pl.simDays > 0 ? addDaysISO(plToday(), pl.simDays) : "");
const plAsOfQuery = (sep = "?") => (pl.simDays > 0 ? `${sep}as_of=${plAsOf()}` : "");

function plChip(i, v) {
  const over = i.km_left !== null && i.km_left !== undefined && i.km_left < 0 ? ` · ≈ เกิน ${baht(-i.km_left)} กม.` : "";
  const when = i.est_due ? `ครบระยะ (ประมาณ)${over}` : i.state === "check" ? `เช็คเลขไมล์${i.km_left !== null && i.km_left !== undefined ? ` · ≈ ${i.km_left >= 0 ? "เหลือ" : "เกิน"} ${baht(Math.abs(i.km_left))} กม.` : ""}`
    : i.days_left < 0 ? `เลย ${-i.days_left} วัน` : i.days_left === 0 ? "วันนี้" : `อีก ${i.days_left} วัน`;
  if (i.snoozed_until) return el("span", { class: "badge", title: "เลื่อนเตือนอยู่", text: `💤 ${i.label} · เลื่อนเตือนถึง ${beDate(i.snoozed_until)}` });
  if (!v) return el("span", { class: `badge ${PL_BADGE[i.state]}`.trim(), title: plDueText(i), text: `${i.label} · ${when}` });
  return el("button", { class: `badge ${PL_BADGE[i.state]} plchip-btn`.trim(), type: "button", title: `${plDueText(i)} — กดเพื่อเลื่อนเตือน`, text: `${i.label} · ${when}`, onclick: () => openSnoozeDialog(v, i) });
}

async function plLoadOptions() {
  try { pl.opts = await api("/api/plan/options"); } catch (err) { return err.message; }
  return true;
}

// ================================================================== the page (#plan)
async function openPlan() {
  showView("plan");
  showErr("plError", "");
  const ok = await plLoadOptions();
  if (ok !== true) { showErr("plError", `โหลดแผนซ่อมบำรุงไม่สำเร็จ: ${ok}`); return; }
  $("plNeedsV10").hidden = pl.opts.ready !== false;
  await ensureVehicles();
  const branches = [...new Set(fleet.vehicles.map((v) => v.branch).filter(Boolean))].sort();
  const keep = $("plBranch").value;
  $("plBranch").replaceChildren(el("option", { value: "", text: "ทุกสาขา" }), ...branches.map((b) => el("option", { value: b, text: b })));
  $("plBranch").value = keep;
  const keepClass = $("plClass").value;
  $("plClass").replaceChildren(el("option", { value: "", text: "รถทุกขนาด" }), ...pl.opts.rule_sets.map((c) => el("option", { value: c, text: c })));
  $("plClass").value = keepClass;
  loadOverview();
}

async function loadOverview() {
  const p = new URLSearchParams();
  if ($("plBranch").value) p.set("branch", $("plBranch").value);
  if ($("plClass").value) p.set("vehicle_class", $("plClass").value);
  if (pl.simDays > 0) p.set("as_of", plAsOf());
  try {
    pl.overview = await api(`/api/plan/overview?${p}`);
  } catch (err) {
    showErr("plError", `โหลดแผนซ่อมบำรุงไม่สำเร็จ: ${err.message}`);
    return;
  }
  renderOverview();
  if ($("plPreview").open) loadPreview();
}

// ---- look ahead: slide the day forward and see which trucks fall due, and what the reminder would say that day
function setSim(days) {
  pl.simDays = days;
  $("plSim").value = String(days);
  $("plSimLabel").textContent = days === 0 ? "วันนี้" : `อีก ${days} วัน · ${beDate(plAsOf())} — จำลองเฉยๆ ไม่ได้บันทึกอะไร`;
  $("plSimLabel").classList.toggle("warn", days > 0);
  $("plSimReset").hidden = days === 0;
  clearTimeout(pl.simTimer);
  pl.simTimer = setTimeout(loadOverview, 250);
}

async function loadPreview() {
  fill($("plPreviewText"), "กำลังคำนวณ…");
  let r;
  try {
    r = await api(`/api/plan/reminders${plAsOfQuery()}`);
  } catch (err) {
    fill($("plPreviewText"), `โหลดไม่สำเร็จ: ${err.message}`);
    return;
  }
  fill($("plPreviewText"), r.text || `ไม่มีรายการที่ต้องเตือนในวันนั้น (เตือนเฉพาะที่เหลือไม่เกิน ${r.soon_days} วัน)`);
  fill($("plPreviewMeta"), `${r.items.filter((x) => !x.waiting_bill).length} รายการที่จะเตือน${r.snoozed.length ? ` · ที่เลื่อนเตือนไว้ ${r.snoozed.length}` : ""} · ${r.enabled ? "เปิดเตือนอยู่" : "ปิดการเตือนอยู่"} — ตัวเลขข้างเมนู “แผนซ่อมบำรุง” นับรายการเหล่านี้ (ไม่ส่ง LINE)`);
}

// owner, 19 Nov 2026: the trucks come most urgent first -- engine oil overdue on top (the server's priority), the rest after;
// each tile is also a filter (click it), and the dropdown has one entry per kind of trouble
const PL_OIL = ["engine_oil"];             // engine oil alone (owner, 19 Nov 2026: a late filter on its own does not count)
const plLive = (v, state) => v.items.some((i) => i.state === state && !i.snoozed_until && !i.waiting_bill);
const plOilDue = (v) => v.items.some((i) => PL_OIL.includes(i.key) && plNeedsAttention(i) && !i.snoozed_until);
const PL_SHOW = {
  due: (v) => v.counts.overdue || v.counts.check || v.counts.soon || v.odometer_anomaly,
  oil: plOilDue,
  overdue: (v) => plLive(v, "overdue"),
  check: (v) => plLive(v, "check") || !!v.odometer_anomaly,
  soon: (v) => plLive(v, "soon"),
  nohistory: (v) => v.has_plan && !(v.counts.overdue + (v.counts.check || 0) + v.counts.soon + v.counts.ok),
  all: () => true,
};

function plSetShow(show) {
  $("plShow").value = $("plShow").value === show && show !== "due" ? "due" : show;     // the same tile again: back to "ที่ต้องทำ"
  renderOverview();
  $("plList").scrollIntoView({ behavior: "smooth", block: "start" });
}

function renderOverview() {
  const o = pl.overview;
  if (!o) return;
  const t = o.totals, k = o.trucks;
  const show = $("plShow").value;
  const q = $("plQ").value.trim().toLowerCase();
  const found = o.vehicles.filter((v) => !q || [v.plate_number, v.vehicle_number, v.nickname, v.make, v.model, v.usage].filter(Boolean).join(" ").toLowerCase().includes(q));
  const n = (key) => found.filter(PL_SHOW[key]).length;             // each tile counts exactly the trucks it lists when clicked (the search box too)
  const oilTrucks = n("oil"), overdue = n("overdue"), check = n("check"), soon = n("soon");
  fill($("plKpis"),
    plKpi("น้ำมันเครื่องถึงกำหนด", oilTrucks, "คัน — คันที่เลยมากที่สุดอยู่บนสุด", oilTrucks ? "bad" : "", "oil", show),
    plKpi("รถที่มีรายการเลยกำหนด", overdue, `${t.overdue} รายการ (เลขไมล์จริงถึงระยะ หรือเกินเวลาสูงสุด)`, overdue ? "bad" : "", "overdue", show),
    plKpi("รถที่ควรอ่านเลขไมล์", check, `${t.check || 0} รายการ — อ่านเลขไมล์ก่อนส่งซ่อม${k.anomaly ? ` · ข้อมูลไมล์ผิดปกติ ${k.anomaly} คัน` : ""}`, check ? "warn" : "", "check", show),
    plKpi("รถที่ใกล้ถึงกำหนด", soon, `ภายใน ${o.soon_days || pl.opts.soon_days} วัน · ${t.soon} รายการ`, soon ? "warn" : "", "soon", show),
    plKpi("รถที่ยังไม่มีประวัติเลย", n("nohistory"), "บันทึกครั้งล่าสุดเพื่อเริ่มนับ", "", "nohistory", show),
    plKpi("รถทั้งหมด", found.length, `${t.ok} รายการอยู่ในระยะ — กดเพื่อดูทุกคัน`, "", "all", show));
  const rows = found.filter(PL_SHOW[show] || PL_SHOW.all);
  const nothing = show === "due" && !rows.length;
  fill($("plCount"), `${rows.length} คัน${nothing ? ` — ไม่มีรถที่ต้องทำตอนนี้${k.no_history ? ` · แต่ยังมี ${k.no_history} คันที่ไม่มีประวัติเลย (เลือก “ที่ยังไม่มีประวัติเลย” เพื่อดู)` : ""}` : ""}${k.no_group ? ` · ${k.no_group} คันยังไม่ได้เลือกกลุ่มแผน (เลือกได้ที่ ตั้งค่า › ระยะซ่อมบำรุง)` : ""}`);
  fill($("plList"), ...(rows.length ? rows.map(planCard) : [el("p", { class: "muted empty", text: "ไม่พบรถที่ตรงกับตัวกรอง" })]));
}

function plKpi(label, value, sub, tone, show, current) {
  return el("button", { class: `kpi kpi-btn ${tone}${show && show === current ? " on" : ""}`.trim(), type: "button", title: "กดเพื่อดูเฉพาะรถกลุ่มนี้",
    onclick: () => plSetShow(show) },
    el("div", { class: "kpi-label", text: label }), el("div", { class: "kpi-value", text: String(value) }), el("div", { class: "kpi-sub", text: sub }));
}

// chips in the order that matters: engine oil first, then overdue, read-the-odometer, soon -- the most overdue first
const plChipOrder = (i) => [PL_OIL.includes(i.key) ? 0 : 1, i.est_due ? 1 : { overdue: 0, check: 2, soon: 3 }[i.state] ?? 4, i.days_left ?? 0];
const plByUrgency = (a, b) => { const x = plChipOrder(a), y = plChipOrder(b); return x[0] - y[0] || x[1] - y[1] || x[2] - y[2]; };

// a truck with the green tick has its whole history in: an item with no record there was never done (grey, not counted as due)
const plNeverChip = (i) => el("span", { class: "badge never", title: "รถคันนี้ประวัติครบ (✓) แต่ไม่เคยมีบันทึกรายการนี้ — อาจไม่เคยทำเลย", text: `${i.label} · ไม่เคยทำ` });

function planCard(v) {
  const attention = v.items.filter(plNeedsAttention).sort(plByUrgency);
  const needsReading = PL_SHOW.check(v);                                         // the same trucks the "ควรอ่านเลขไมล์" tile lists
  const waiting = v.items.filter((i) => i.waiting_bill);                         // done by a job that is back, the bill to come
  const never = v.history_current_on ? v.items.filter((i) => i.state === "unknown" && !i.waiting_bill) : [];
  const known = v.counts.overdue + (v.counts.check || 0) + v.counts.soon + v.counts.ok;
  const shop = v.at_shop;                                                        // on the repair board as "อยู่ที่อู่": the plan can wait until it is back
  const red = attention.some((i) => i.state === "overdue"), calm = shop || (v.awaiting_bill && !attention.length);      // nothing else to do: faded like a truck at a shop
  return el("div", { class: `card plcard ${red ? "overdue" : attention.length ? "soon" : ""}${calm ? " at-shop" : ""}`.trim() },
    el("div", { class: "pl-top" },
      el("a", { class: "pl-title", href: `#truck=${v.id}` }, el("strong", { text: plLabel(v) || "–" }), historyTick(v), v.branch ? el("span", { class: "muted small", text: ` ${v.branch}` }) : null),
      shop ? el("span", { class: "badge shop", title: "อยู่ในบอร์ดซ่อมว่า “อยู่ที่อู่” — รอให้กลับมาก่อนค่อยดูแผน", text: `🔧 อยู่ที่อู่${shop.shop ? ` · ${shop.shop}` : ""}${shop.since ? ` · ตั้งแต่ ${beDate(shop.since)}` : ""}` }) : null,
      shop ? null : plBackChip(v.awaiting_bill),
      el("span", { class: "badge", title: v.group ? v.group.label : "", text: v.group ? `${v.group.code} · ${plMonths(v.group.months)} ต่อ ${baht(v.group.step_km)} กม.` : "ยังไม่ได้เลือกกลุ่มแผน" }),
      el("span", { class: "grow" }),
      needsReading ? el("button", { class: "btn small", type: "button", text: "อ่านเลขไมล์", title: "ใส่เลขไมล์จากหน้าปัด", onclick: () => openReadingDialog(v, "odometer") }) : null,
      v.in_queue ? el("span", { class: "badge warn", title: v.in_queue.problem || "", text: `อยู่ในคิวซ่อมแล้ว${v.in_queue.since ? ` · ${beDate(v.in_queue.since)}` : ""}` })
        : !shop && attention.length ? el("button", { class: "btn small", type: "button", text: "เข้าคิวซ่อม", title: "เพิ่มในบอร์ดซ่อมช่อง “รอซ่อม” พร้อมรายการที่ถึงกำหนด", onclick: (e) => plQueue(v, attention, e.currentTarget) }) : null,
      el("button", { class: "btn small", type: "button", text: "ข้อความส่งอู่", onclick: () => openShopText(v) }),
      v.has_plan ? el("button", { class: "btn small", type: "button", text: "+ บันทึกว่าทำแล้ว", onclick: () => openRecordDialog(v, attention.map((i) => i.key)) }) : null),
    !v.has_plan ? el("p", { class: "muted small" }, "ยังไม่ได้เลือกกลุ่มแผน — เลือกได้ที่ ", el("a", { href: "#settings/plan", text: "ตั้งค่า › ระยะซ่อมบำรุง › รถแต่ละคันใช้กลุ่มไหน" }), " (หรือปล่อยว่างถ้าไม่ต้องทำตาราง)")
      : attention.length || waiting.length || never.length ? el("div", { class: "pl-chips" }, ...attention.map((i) => plChip(i, v)), ...waiting.map(plWaitChip), ...never.map(plNeverChip))
      : el("p", { class: "muted small", text: known ? `ปกติทุกรายการที่มีประวัติ (${known}/${v.items.length} รายการ)` : "ยังไม่มีประวัติเลย — กด “บันทึกว่าทำแล้ว” เพื่อเริ่มนับ" }),
    v.odometer_anomaly ? el("p", { class: "warn-text small", text: `⚠ ${v.odometer_anomaly.text}` }) : null,
    v.has_plan ? el("div", { class: "muted small", text: v.km_first === false ? "ไมล์เสีย — นับตามเวลาของกลุ่ม" : plKmPerDay(v.km_per_day) }) : null);
}

// "เข้าคิวซ่อม" (owner, 24 Nov 2026): the same as the repair board's "เข้าคิว ↓" on its due list -- one request in รอซ่อม, its problem the
// items that need doing (most urgent first), so the truck is in the queue without going to the board
async function plQueue(v, items, btn) {
  const problem = DUE_PREFIX + items.map((i) => i.label).join(", ");
  btn.disabled = true;
  try {
    const open = (await api("/api/requests?scope=active")).filter((r) => r.vehicle_id === v.id);
    if (open.length && !confirm(`${plLabel(v)} มีงานที่ยังไม่ปิดอยู่แล้ว ${open.length} งาน:\n${open.map((r) => `• ${r.problem}`).join("\n")}\n\nเพิ่ม “${problem}” อีกงานใช่ไหม?`)) {
      btn.disabled = false;
      return;
    }
    await api("/api/requests", jsonOpts("POST", { vehicle_id: v.id, problem, reported_by: null, urgent: false, shop: null, request_date: todayISO() }));
  } catch (err) {
    btn.disabled = false;
    showErr("plError", `เข้าคิวซ่อมไม่สำเร็จ: ${err.message}`);
    return;
  }
  v.in_queue = { problem, since: todayISO() };
  renderOverview();
}

// ================================================================== the settings: ตั้งค่า › ระยะซ่อมบำรุง (#settings/plan; a tab of this
// page until 22 Dec 2026 -- settings.js shows the section and calls this to fill it)
async function openPlanSettings() {
  showErr("plSetError", "");
  const ok = await plLoadOptions();
  if (ok !== true) { showErr("plSetError", `โหลดตั้งค่าไม่สำเร็จ: ${ok}`); return; }
  if (pl.opts.ready === false) { showErr("plSetError", "ยังใช้แผนซ่อมบำรุงไม่ได้ — ต้องรันไฟล์ schema_v10.sql ใน Supabase ก่อน"); return; }
  await ensureVehicles();
  await loadSettings();
}

async function loadSettings() {
  try {
    [pl.settings, pl.reminder] = await Promise.all([api("/api/plan/intervals"), api("/api/plan/reminder-settings")]);
  } catch (err) {
    showErr("plSetError", `โหลดตั้งค่าไม่สำเร็จ: ${err.message}`);
    return;
  }
  renderSettings();
}

// the reminders: how many days ahead "coming close" starts, and which items are reminded about by LINE
function reminderCard() {
  const r = pl.reminder;
  if (!r) return null;
  const enabled = el("input", { type: "checkbox", id: "plrOn" });
  enabled.checked = !!r.enabled;
  const soon = el("input", { type: "number", id: "plrSoon", min: "1", max: "60", step: "1", value: String(r.soon_days) });
  const all = el("input", { type: "checkbox" });
  const boxes = r.all_items.map((it) => {
    const b = el("input", { type: "checkbox", "data-key": it.key });
    b.checked = r.items.includes(it.key);
    b.addEventListener("change", () => { all.checked = boxes.every((l) => l.querySelector("input").checked); });
    return el("label", { class: "pl-pick" }, b, el("span", { text: it.label }));
  });
  all.checked = boxes.every((l) => l.querySelector("input").checked);
  all.addEventListener("change", () => { for (const l of boxes) l.querySelector("input").checked = all.checked; });
  const msg = el("span", { class: "muted small" });
  return el("section", { class: "card plset" },
    el("h3", { text: "เตือนรอบซ่อมบำรุง" }),
    el("p", { class: "muted small", text: "เตือน 3 ขั้น: เหลือไม่เกิน N วัน → ถึงวันครบกำหนด → เลยกำหนด แสดงเป็นตัวเลขข้างเมนู “แผนซ่อมบำรุง” จนกว่าจะทำหรือกด “เลื่อนเตือน” — ลองดูล่วงหน้าได้ที่แถบเลื่อนในหน้าแผนซ่อมบำรุง" }),
    el("label", { class: "inline" }, enabled, "เปิดการเตือนรอบซ่อมบำรุง"),
    el("div", { class: "mgset-time" }, el("label", { for: "plrSoon", text: "เริ่มเตือนเมื่อเหลือไม่เกิน (วัน)" }), soon),
    el("p", { class: "muted small", text: "เตือนเรื่องอะไรบ้าง (ปกติเตือนทุกเรื่อง)" }),
    el("label", { class: "pl-pick pl-pickall" }, all, el("strong", { text: "เลือกทั้งหมด" })),
    el("div", { class: "pl-picks" }, ...boxes),
    el("div", { class: "pl-set-actions" }, el("button", { class: "btn small primary", type: "button", text: "บันทึก", onclick: async () => {
      try {
        pl.reminder = await api("/api/plan/reminder-settings", jsonOpts("PUT", { enabled: enabled.checked, soon_days: soon.value,
          items: boxes.map((l) => l.querySelector("input")).filter((b) => b.checked).map((b) => b.dataset.key) }));
        pl.opts.soon_days = pl.reminder.soon_days;
        msg.textContent = "บันทึกแล้ว"; msg.className = "muted small";
      } catch (err) { msg.textContent = err.message; msg.className = "error small"; }
    } }), msg));
}

function plSettingMsg(msg, text) { msg.textContent = text; msg.className = "error small"; }

function renderSettings() {
  const data = pl.settings;
  if (!data) return;
  const groups = el("section", { class: "card plset pl-wide" },
    el("h3", { text: "กลุ่มของรถ: ระยะกม. หนึ่งรอบ เท่ากับกี่เดือน" }),
    el("p", { class: "muted small", text: "รถแต่ละคันอยู่ในหนึ่งกลุ่ม (เลือกได้ที่ “รถแต่ละคันใช้กลุ่มไหน” ด้านล่าง) เดือนของทุกรายการคำนวณจากตรงนี้ เช่น 2 เดือน ต่อ 10,000 กม. แปลว่ารายการ 40,000 กม. ทำทุก 8 เดือน ใส่เดือน หรือ กม./วัน อย่างใดอย่างหนึ่ง (ถ้าใส่ทั้งสองอย่างใช้เดือน)" }),
    el("div", { class: "pl-grp-head small muted" }, el("span", { text: "กลุ่ม" }), el("span", { text: "เดือนต่อรอบ" }), el("span", { text: "หรือ กม./วัน" }), el("span", {})),
    ...data.groups.map(groupRow));
  const rules = Object.entries(data.rule_sets).map(([rule, items]) =>
    el("section", { class: "card plset" },
      el("h3", { text: `${rule}: ระยะกม. ของแต่ละรายการ` }),
      el("p", { class: "muted small", text: rule === "รถเล็ก" ? "D-Max, Revo" : "NLR / NMR / NPR, รถ 6 ล้อ, รถ 10 ล้อ (Hino / Isuzu)" }),
      ...items.map((it) => kmRow(rule, it))));
  fill($("plSetList"), reminderCard(), groups, ...rules, trucksCard());
}

function groupRow(g) {
  const mo = el("input", { type: "number", inputmode: "decimal", min: "0", step: "0.5", value: g.months_per_step ?? "", "aria-label": `${g.code} เดือน` });
  const kd = el("input", { type: "number", inputmode: "decimal", min: "0", step: "1", value: g.km_per_day ?? "", "aria-label": `${g.code} กม./วัน` });
  const msg = el("span", { class: "muted small" });
  const save = async () => {
    try {
      pl.settings = await api("/api/plan/groups", jsonOpts("PUT", { code: g.code, months_per_step: mo.value, km_per_day: kd.value }));
    } catch (err) { plSettingMsg(msg, err.message); return; }
    renderSettings();
  };
  const reset = async () => {
    try {
      pl.settings = await api(`/api/plan/groups?code=${encodeURIComponent(g.code)}`, { method: "DELETE" });
    } catch (err) { plSettingMsg(msg, err.message); return; }
    renderSettings();
  };
  const def = g.default || {};
  const defText = def.months_per_step ? `${plMonths(def.months_per_step)}` : def.km_per_day ? `${def.km_per_day} กม./วัน` : "";
  return el("div", { class: `pl-grp-row${g.customised ? " custom" : ""}` },
    el("div", {}, el("strong", { text: `${g.code}` }), el("span", { text: ` ${g.label}` }),
      el("div", { class: "muted small", text: `${g.trucks} คัน · ตอนนี้ ${plMonths(g.months)} ต่อ ${baht(g.step_km)} กม. ≈ ${g.implied_km_per_day ? Math.round(g.implied_km_per_day) : "–"} กม./วัน${defText ? ` · ค่าเริ่มต้น ${defText}` : ""}` }),
      g.oil_km ? el("div", { class: "small", text: `→ น้ำมันเครื่องของกลุ่มนี้ทุก ${baht(g.oil_km)} กม. ≈ ${plMonths(g.oil_months === null ? null : Math.round(g.oil_months * 10) / 10)} (เปลี่ยนกม.ได้ที่รายการด้านล่าง)` }) : null),
    mo, kd, el("div", { class: "pl-set-actions" }, el("button", { class: "btn small", type: "button", text: "บันทึก", onclick: save }),
      g.customised ? el("button", { class: "btn small", type: "button", text: "ค่าเริ่มต้น", onclick: reset }) : null, msg));
}

// Which truck follows which group. Picking only marks the row; nothing changes until "บันทึก" and a confirmation,
// because the group decides every interval of the truck.
function trucksCard() {
  const data = pl.settings;
  if (!data.vehicles || !data.vehicles.length) return null;
  const staged = new Map();                                       // vehicle id -> new group code ("" = no plan)
  const byCode = Object.fromEntries(data.groups.map((g) => [g.code, g]));
  const name = (code) => (code ? `${code}${byCode[code] ? ` ${byCode[code].label}` : ""}` : "ไม่ทำตาราง");
  const msg = el("span", { class: "muted small" });
  const saveBtn = el("button", { class: "btn small primary", type: "button", text: "บันทึก", disabled: true });
  const undoBtn = el("button", { class: "btn small", type: "button", text: "ยกเลิกที่แก้", hidden: true });
  const rows = [];
  const sync = () => {
    saveBtn.disabled = staged.size === 0;
    saveBtn.textContent = staged.size ? `บันทึกการเปลี่ยนกลุ่ม (${staged.size} คัน)` : "บันทึก";
    undoBtn.hidden = staged.size === 0;
  };
  const list = el("div", { class: "pl-trucks" });
  let branch = null;
  for (const v of data.vehicles) {
    if (v.branch !== branch) { branch = v.branch; list.append(el("div", { class: "pl-trucks-branch muted small", text: branch || "ไม่ระบุสาขา" })); }
    const sel = el("select", { "aria-label": `กลุ่มของ ${plLabel(v)}` },
      el("option", { value: "", text: "— ไม่ทำตาราง —" }), ...data.groups.map((g) => el("option", { value: g.code, text: `${g.code} ${g.label}` })));
    sel.value = v.group_code || "";
    const row = el("label", { class: "pl-truck" }, el("span", { class: "pl-truck-name", text: plLabel(v) || "–" }), sel);
    sel.addEventListener("change", () => {
      if (sel.value === (v.group_code || "")) staged.delete(v.id); else staged.set(v.id, sel.value);
      row.classList.toggle("changed", staged.has(v.id));
      sync();
    });
    rows.push({ v, row, sel });
    list.append(row);
  }
  undoBtn.addEventListener("click", () => {
    for (const { v, row, sel } of rows) { sel.value = v.group_code || ""; row.classList.remove("changed"); }
    staged.clear();
    sync();
  });
  saveBtn.addEventListener("click", async () => {
    const changes = [...staged].map(([id, code]) => ({ id, code, v: data.vehicles.find((x) => x.id === id) }));
    const lines = changes.slice(0, 15).map((c) => `• ${plLabel(c.v)}: ${name(c.v.group_code)} → ${name(c.code)}`);
    if (changes.length > 15) lines.push(`และอีก ${changes.length - 15} คัน`);
    if (!confirm(`เปลี่ยนกลุ่มของรถ ${changes.length} คัน\n\n${lines.join("\n")}\n\nรอบเวลาของทุกรายการของรถเหล่านี้จะคำนวณใหม่ทั้งหมด ยืนยันไหม?`)) return;
    saveBtn.disabled = true;
    try {
      pl.settings = await api("/api/plan/vehicle-groups", jsonOpts("PUT", { changes: changes.map((c) => ({ vehicle_id: c.id, group_code: c.code })) }));
    } catch (err) { plSettingMsg(msg, err.message); saveBtn.disabled = false; return; }
    if (typeof loadToday === "function") loadToday(true);
    renderSettings();
  });
  return el("section", { class: "card plset pl-trucks-card" },
    el("h3", { text: "รถแต่ละคันใช้กลุ่มไหน" }),
    el("p", { class: "muted small", text: "เลือกกลุ่มของแต่ละคัน แถวที่แก้จะเป็นสีเหลือง ยังไม่เปลี่ยนจริงจนกว่าจะกด “บันทึกการเปลี่ยนกลุ่ม” และยืนยัน" }),
    list, el("div", { class: "pl-set-actions pl-trucks-actions" }, saveBtn, undoBtn, msg));
}

function kmRow(rule, it) {
  const km = el("input", { type: "number", inputmode: "numeric", min: "0", step: "1000", value: it.interval_km ?? "", "aria-label": `${it.label} กม.` });
  const msg = el("span", { class: "muted small" });
  const save = async () => {
    try {
      pl.settings = await api("/api/plan/intervals", jsonOpts("PUT", { vehicle_class: rule, item_key: it.key, interval_km: km.value }));
    } catch (err) { plSettingMsg(msg, err.message); return; }
    renderSettings();
  };
  const reset = async () => {
    try {
      pl.settings = await api(`/api/plan/intervals?vehicle_class=${encodeURIComponent(rule)}&item_key=${it.key}`, { method: "DELETE" });
    } catch (err) { plSettingMsg(msg, err.message); return; }
    renderSettings();
  };
  return el("div", { class: `pl-km-row${it.customised ? " custom" : ""}` },
    el("div", {}, el("strong", { text: it.label }), el("div", { class: "muted small", text: `ค่าเริ่มต้น ${baht(it.default_km)} กม.${it.only_for ? ` · ${it.only_for}` : ""}` })),
    km, el("div", { class: "pl-set-actions" }, el("button", { class: "btn small", type: "button", text: "บันทึก", onclick: save }),
      it.customised ? el("button", { class: "btn small", type: "button", text: "คืนค่าเริ่มต้น", onclick: reset }) : null, msg));
}

// ================================================================== one truck's plan
async function renderTruckPlan(v, editing) {
  const box = $("tkPlan");
  if (!v || editing || !v.vehicle_id) { box.hidden = true; fill(box, tyreBox()); return; }
  box.hidden = false;
  fill(box, el("p", { class: "muted small", text: "กำลังโหลดแผนซ่อมบำรุง…" }), tyreBox());
  let d;
  try {
    d = await api(`/api/plan/vehicles/${v.vehicle_id}${plAsOfQuery()}`);
  } catch (err) {
    fill(box, el("p", { class: "error", text: `โหลดแผนซ่อมบำรุงไม่สำเร็จ: ${err.message}` }), tyreBox());
    return;
  }
  if (!tk.v || tk.v.vehicle_id !== v.vehicle_id || tk.editing) return;      // the page moved on while this was loading
  pl.detail = d;
  fill(box, ...truckPlanNodes(d));
  if (typeof tyKeepInView === "function") tyKeepInView(v.vehicle_id);   // came from the repair page's "เปลี่ยนยาง": the tyres stay in view
}

// Top-ups (เติม) of each oil / fluid in the last 90 days: 2 or more is amber -- a leak to look at (owner, 29 Nov 2026). Pure: tested in Node.
function plTopUpChips(d) {
  const days = d.leak_days || 90, many = d.leak_count || 2;
  // the last date is in the text itself: a title is hover-only, never seen on a phone
  return (d.top_ups || []).map((t) => ({ text: `${t.label} เติม ${t.count} ครั้งใน ${days} วัน${t.count >= many ? " — รั่วไหม?" : ""} (ล่าสุด ${plDmy(t.last_date)})`,
    warn: t.count >= many }));
}

const PL_TOPUP_NOTE = "“เติม” ไม่นับเป็นรอบ — ถ้าจริง ๆ เปลี่ยนใหม่ ให้กดเลือก “เปลี่ยนใหม่” ที่หน้าบิล";

const plDmy = (iso) => { const m = /^(\d{4})-(\d{2})-(\d{2})/.exec(String(iso || "")); return m ? `${m[3]}/${m[2]}/${Number(m[1]) + 543}` : ""; };    // DD/MM/YYYY (พ.ศ.)

function plTopUps(d) {
  const chips = plTopUpChips(d);
  return chips.length ? el("div", { class: "pl-leaks" }, ...chips.map((c) => el("span", { class: "pl-leak" + (c.warn ? " warn" : ""), text: c.text }))) : null;
}

const plRefreshTruck = () => (tk.v ? renderTruckPlan(tk.v, tk.editing) : null);

function truckPlanNodes(d) {
  const v = { id: d.vehicle.id, plate_number: d.vehicle.plate_number, vehicle_number: d.vehicle.vehicle_number, nickname: d.vehicle.nickname,
    history_current_on: d.vehicle.history_current_on, items: d.items, next_visit: d.next_visit, next_visit_date: d.next_visit_date, awaiting_bill: d.awaiting_bill };
  const head = el("div", { class: "mchead" }, el("h3", { class: "section-title", text: "แผนซ่อมบำรุง" }), plBackChip(d.awaiting_bill), el("span", { class: "grow" }),
    el("button", { class: "btn small", type: "button", text: "ข้อความส่งอู่", onclick: () => openShopText(v) }),
    d.has_plan ? el("button", { class: "btn small", type: "button", text: "+ บันทึกว่าทำแล้ว", onclick: () => openRecordDialog(v, []) }) : null,
    el("button", { class: "btn small", type: "button", text: "+ ระยะทาง (GPS / เลขไมล์)", onclick: () => openReadingDialog(v) }));
  // The group decides every interval of this truck: shown here, changed on the plan's settings (all trucks in one place, with a confirmation).
  const groupBar = el("div", { class: "card pl-groupbar" },
    el("div", { class: "pl-groupinfo" },
      el("div", { class: "muted small", text: "กลุ่มของรถคันนี้" }),
      el("div", {}, d.group ? el("strong", { text: `${d.group.code} · ${d.group.label}` }) : el("strong", { class: "muted", text: "ยังไม่ได้เลือกกลุ่ม (ไม่ทำตาราง)" })),
      d.group ? el("div", { class: "muted small", text: d.km_first === false
        ? `ไมล์เสีย: นับตามเวลา ${plMonths(d.group.months)} ต่อ ${baht(d.group.step_km)} กม. (อย่างไหนถึงก่อน)`
        : `นับตามกม.เป็นหลัก · ครบ ${plMonths(d.group.months)} ต่อ ${baht(d.group.step_km)} กม. = ถึงเวลาเช็คเลขไมล์ · เกิน 6 เดือนต่อ ${baht(d.group.rule_set === "รถใหญ่" ? 20000 : 10000)} กม. = เลยกำหนด` }) : null),
    el("div", { class: "pl-groupside" },
      el("a", { class: "muted small", href: "#settings/plan", text: "เปลี่ยนกลุ่มได้ที่ ตั้งค่า › ระยะซ่อมบำรุง" }),
      el("label", { class: "pl-odo small", title: "เลขไมล์ของรถคันนี้ใช้ไม่ได้ — แผนจะนับตามเวลาของกลุ่มแทนกม." },
        el("input", { type: "checkbox", checked: !!d.vehicle.odometer_broken, onchange: (e) => plSetOdometerBroken(d.vehicle.id, e.target.checked, e.target) }), " ไมล์เสีย (นับตามเวลา)")));
  if (!d.has_plan) {
    return [head, groupBar, el("p", { class: "muted", text: "ยังไม่ได้เลือกกลุ่ม จึงยังไม่มีตาราง — เลือกได้ที่ ตั้งค่า › ระยะซ่อมบำรุง (หรือปล่อยว่างถ้ารถคันนี้ไม่ต้องทำตาราง)" }), tyreBox()];
  }
  const odo = (d.odometer ? ` · เลขไมล์ล่าสุด ${plKm(d.odometer.km)} (${beDate(d.odometer.date)})` : "")
    + (d.gps_now ? ` · ตอนนี้${d.gps_now.measured ? "" : " ≈"} ${plKm(d.gps_now.km)} (GPS วัดได้ ${plKm(d.gps_now.gps_km)} ตั้งแต่จดเลขไมล์${d.gps_now.missing ? `, ขาด ${d.gps_now.missing} วัน` : " — ไม่ต้องจดเลขไมล์รอบ 17"})` : "");
  // History = the repair records themselves (bills and jobs recorded by hand): the same records as สมุดงานซ่อม, edited there.
  const history = d.history.length ? el("details", { class: "card pl-hist", open: true }, el("summary", { text: `ประวัติที่ทำแล้ว (${d.history.length})` }),
    el("p", { class: "muted small", text: "ทุกรายการอยู่ใน “สมุดงานซ่อม” ด้วย — กด “ดู / แก้ไข” เพื่อแก้วันที่ รายการ หรือลบ (ถ้ากดผิด)" }),
    d.history.some((h) => h.top_up) ? el("p", { class: "muted small", text: PL_TOPUP_NOTE }) : null,
    plTopUps(d),
    ...d.history.map((h) => el("div", { class: "pl-hrow" + (h.top_up ? " topup" : "") },
      el("span", { text: beDate(h.done_date) }), el("strong", { text: h.label }), h.top_up ? el("span", { class: "pl-topup-tag", text: "เติม" }) : null,
      el("span", { class: "muted small", text: [h.odometer_km ? plKm(h.odometer_km) : null, plSourceText(h.source), h.notes].filter(Boolean).join(" · ") }),
      h.event_id ? el("a", { class: "btn small", href: `#event=${h.event_id}`, text: "ดู / แก้ไข" })
        : h.kind === "tyre" ? el("span", { class: "muted small", text: "แก้ที่ส่วน ยาง" })
        : h.id ? el("button", { class: "btn small danger", type: "button", text: "ลบ", onclick: () => deleteRecord(h) }) : null))) : null;
  // the GPS box's nightly rows (app/cartrack.py, one a night) are summed per month here; the rest are listed one by one
  // (a row over several days -- a box that skipped a night -- is split by day; each row can still be opened and deleted)
  // (app/universe.py writes the same kind of row for the trucks with Universe's box)
  const nightly = d.readings.filter((r) => r.kind === "gps" && (r.notes === "Cartrack อัตโนมัติ" || r.notes === "Universe อัตโนมัติ"));
  const months = {};
  nightly.forEach((r) => {
    const s = new Date(`${String(r.start_date || r.end_date).slice(0, 10)}T00:00:00Z`), e = new Date(`${String(r.end_date).slice(0, 10)}T00:00:00Z`);
    const n = Math.max(1, Math.round((e - s) / 86400000) + 1), per = (Number(r.km) || 0) / n;
    for (let i = 0; i < n; i++) {
      const m = new Date(s.getTime() + i * 86400000).toISOString().slice(0, 7);
      months[m] = months[m] || { km: 0, days: 0, rows: [] };
      months[m].km += per; months[m].days += 1;
      if (!months[m].rows.includes(r)) months[m].rows.push(r);
    }
  });
  const others = d.readings.filter((r) => !nightly.includes(r));
  const readings = d.readings.length ? el("details", { class: "card pl-hist" }, el("summary", { text: `ข้อมูลระยะทาง (${others.length + Object.keys(months).length})` }),
    ...Object.entries(months).sort((a, b) => (a[0] < b[0] ? 1 : -1)).map(([m, x]) => el("details", { class: "pl-hmonth" },
      el("summary", { class: "pl-hrow" }, el("span", { text: `${m.slice(5, 7)}/${Number(m.slice(0, 4)) + 543}` }), el("strong", { text: `GPS ${plKm(Math.round(x.km))}` }),
        el("span", { class: "muted small", text: `${x.rows[0].notes} ${x.days} วัน` })),
      ...x.rows.map((r) => el("div", { class: "pl-hrow" },
        el("span", { text: r.start_date && r.start_date !== r.end_date ? `${beDate(r.start_date)} – ${beDate(r.end_date)}` : beDate(r.end_date) }),
        el("strong", { text: `GPS ${plKm(r.km)}` }), el("span", {}),
        el("button", { class: "btn small danger", type: "button", text: "ลบ", onclick: () => deleteReading(r) }))))),
    ...others.map((r) => el("div", { class: "pl-hrow" },
      el("span", { text: r.kind === "gps" ? `${beDate(r.start_date)} – ${beDate(r.end_date)}` : beDate(r.end_date) }),
      el("strong", { text: r.kind === "gps" ? `GPS ${plKm(r.km)}` : `เลขไมล์ ${plKm(r.km)}` }),
      el("span", { class: "muted small", text: r.notes || "" }),
      r.event_id ? el("a", { class: "btn small", href: `#event=${r.event_id}`, text: "ดู / แก้ไข" })      // a bill's mileage: edited on the bill
        : el("button", { class: "btn small danger", type: "button", text: "ลบ", onclick: () => deleteReading(r) })))) : null;
  const simBanner = d.simulated ? el("div", { class: "edit-banner", text: `กำลังดูล่วงหน้า ณ ${beDate(d.as_of)} (จำลองเฉยๆ ไม่ได้บันทึกอะไร) — เลื่อนแถบที่หน้า “แผนซ่อมบำรุง” กลับมาวันนี้เพื่อเลิกจำลอง` }) : null;
  const anomaly = d.odometer_anomaly ? el("div", { class: "warnings" }, el("strong", { text: "ข้อมูลไมล์ผิดปกติ" }), el("p", { class: "small", text: `${d.odometer_anomaly.text} — ค่าประมาณของรถคันนี้อาจไม่แม่น ตรวจเลขไมล์และบิลที่ขาดไป` })) : null;
  return [head, simBanner, groupBar, anomaly, el("p", { class: "muted small", text: `ระยะทางต่อวัน: ${plKmPerDay(d.km_per_day)}${odo}` }), planCalc(d), planChart(d), truckKmBox(d.vehicle.id), tyreBox(), history, readings];      // ยาง (tyres.js) sits under the table
}

async function plSetOdometerBroken(id, on, box) {
  box.disabled = true;
  try {
    await api(`/api/plan/vehicles/${id}/odometer-broken`, jsonOpts("PUT", { broken: on }));
    await plRefreshTruck();
  } catch (err) {
    box.checked = !on;
    alert(`บันทึกไม่สำเร็จ: ${err.message}`);
  } finally {
    box.disabled = false;
  }
}

// The Isuzu-style chart: columns = the latest event, then the next rounds; rows = the items.
const PL_CELL = { done: ["✓", "pl-done", "ทำไปแล้วในครั้งล่าสุด"], due: ["●", "pl-due", "ถึงกำหนดในรอบนี้"], overdue: ["●", "pl-over", "เลยกำหนด — ทำพร้อมเปลี่ยนน้ำมันเครื่องรอบนี้ (ช้ากว่ากำหนด)"], unknown: ["?", "pl-unk", "ไม่ทราบว่าเคยทำเมื่อไหร่ ควรตรวจ"] };

function planChart(d) {
  const c = d.chart;
  if (!c) {
    return el("div", { class: "card pl-empty" },
      el("strong", { text: "ยังไม่มีประวัติ" }),
      el("p", { class: "muted", text: "ยังไม่ได้ทำ / ยังไม่มีบันทึกของรถคันนี้ — พอมีบิลหรือกด “บันทึกว่าทำแล้ว” ตารางจะขึ้นเองและขยับตามทุกครั้งที่บันทึกเพิ่ม" }));
  }
  const heads = c.columns.map((col) => el("th", { class: `pl-ch${col.n === 0 ? " latest" : ""}` },
    el("div", { class: "pl-ch-label", text: col.label }),
    el("div", { class: "pl-ch-date small", text: beDate(col.date) }),
    el("div", { class: "pl-ch-km small", text: col.km !== null && col.km !== undefined ? `${baht(col.km)} กม.` : (col.n === 0 ? "ไม่ทราบเลขไมล์" : "") })));
  const noHistory = c.no_history ? el("div", { class: "edit-banner" }, "ยังไม่มีประวัติของรถคันนี้ — ตารางนับรอบจากวันนี้ ช่อง ? คือไม่ทราบว่าแต่ละรายการเคยทำเมื่อไหร่ (ควรตรวจ) ส่วนรอบถัดไปบอกว่าแต่ละรอบต้องทำอะไร พอมีบิลหรือกด “+ บันทึกว่าทำแล้ว” ตารางจะนับจากวันที่ทำจริง") : null;
  const body = c.rows.map((r) => el("tr", { class: `pl-st-${r.state}` },          // (prefixed: a bare "check" class is the big ✓ of the saved screen)
    el("th", { class: "pl-rowh", scope: "row" }, el("div", { class: "pl-rowname", text: r.label }),
      el("div", { class: "muted small", text: `ทุก ${[r.interval_km ? plKm(r.interval_km) : null, r.interval_months ? plMonths(r.interval_months) : null].filter(Boolean).join(" / ")}` })),
    el("td", { class: "pl-last" }, r.last_date ? beDate(r.last_date) : "–", r.last_date ? el("div", { class: "muted small", text: plSourceText(r.last_source) }) : null),
    ...r.cells.map((cell) => {
      const spec = cell ? PL_CELL[cell] : null;
      return el("td", { class: `pl-cell${spec ? ` ${spec[1]}` : ""}`, title: spec ? `${r.label}: ${spec[2]}` : "", text: spec ? spec[0] : "" });
    })));
  return el("div", { class: "card pl-chartbox" }, noHistory,
    el("div", { class: "pl-chartscroll" },
      el("table", { class: "pl-chart" },
        el("thead", {}, el("tr", {}, el("th", { class: "pl-rowh", text: "รายการ" }), el("th", { class: "pl-ch", text: "ทำล่าสุด" }), ...heads)),
        el("tbody", {}, ...body))),
    el("div", { class: "pl-legend small muted" },
      el("span", {}, el("b", { class: "pl-done", text: "✓" }), " ทำในครั้งล่าสุด"),
      el("span", {}, el("b", { class: "pl-due", text: "●" }), " ถึงกำหนดในรอบนั้น"),
      el("span", {}, el("b", { class: "pl-over", text: "●" }), " เลยกำหนด (ทำพร้อมรอบนั้น)"),
      el("span", {}, el("b", { class: "pl-unk", text: "?" }), " ไม่ทราบประวัติ"),
      el("span", { text: "ทุกรอบคือรอบเปลี่ยนน้ำมันเครื่อง — รายการที่ถึงกำหนดระหว่างรอบ ไปทำพร้อมรอบถัดไป · พอใส่เลขไมล์ จะขึ้นกม. ของแต่ละรอบให้" })));
}

async function deleteRecord(h) {
  if (!confirm(`ลบบันทึก “${h.label}” วันที่ ${beDate(h.done_date)} ใช่ไหม?`)) return;
  try { await api(`/api/plan/records/${h.id}`, { method: "DELETE" }); } catch (err) { alert(err.message); return; }
  await plRefreshTruck();
}

async function deleteReading(r) {
  if (!confirm("ลบข้อมูลระยะทางนี้ใช่ไหม?")) return;
  try { await api(`/api/plan/readings/${r.id}`, { method: "DELETE" }); } catch (err) { alert(err.message); return; }
  await plRefreshTruck();
}

// ================================================================== dialogs
async function plAfterSave() {
  $("planDialog").close();
  if (typeof loadToday === "function") loadToday(true);
  if (!$("planView").hidden) await loadOverview();
  await plRefreshTruck();
}

// ---- the calculator: for each item how much of its interval is used, and how many km / days are left
function planCalc(d) {
  const rows = d.items.filter((i) => i.progress !== null && i.progress !== undefined).sort((a, b) => b.progress - a.progress);
  if (!rows.length) return null;
  return el("div", { class: "card plcalc" },
    el("h4", { class: "mgh", text: "เหลืออีกเท่าไหร่ถึงรอบ" }),
    el("p", { class: "muted small", text: d.km_first === false
      ? `แถบเต็ม = ถึงรอบ · เหลือง = เหลือไม่เกิน ${d.soon_days} วัน · แดง = เลยกำหนด (ไมล์เสีย: นับตามเวลา)`
      : `นับตามกม.: แดง = เลขไมล์จริงถึงระยะ หรือเกินเวลาสูงสุด · เหลือง “เช็คเลขไมล์” = ครบเวลาตามกลุ่ม หรือค่าประมาณถึงระยะ — อ่านเลขไมล์ก่อนส่งซ่อม · กม. ที่มี ≈ คือค่าประมาณ` }),
    ...rows.map((i) => calcRow(d, i)));
}

function calcRow(d, i) {
  const pct = Math.round(i.progress * 100);
  const tone = i.waiting_bill ? "wait" : i.state === "overdue" ? "bad" : i.state === "soon" || i.state === "check" ? "warn" : "ok";
  const left = (n, approx) => `${n >= 0 ? "เหลือ" : "เกิน"} ${approx ? "≈ " : ""}${baht(Math.abs(n))} กม.${approx ? " (ประมาณ)" : ""}`;
  const approx = i.km_basis !== "gps" && (i.km_basis !== "odometer" || (d.odometer && d.odometer.date !== d.as_of));     // gps = measured by the box every night
  const km = i.km_left !== null ? left(i.km_left, approx) : i.est_km_left !== null ? left(i.est_km_left, true) : null;
  const days = i.waiting_bill ? null : i.state === "check" ? plCheckText(i)
    : i.days_left === null ? null : i.days_left < 0 ? `เลยมา ${-i.days_left} วัน` : i.days_left === 0 ? "ครบวันนี้" : `อีก ${i.days_left} วัน`;
  const v = { id: d.vehicle.id, plate_number: d.vehicle.plate_number, vehicle_number: d.vehicle.vehicle_number, nickname: d.vehicle.nickname };
  const snooze = i.snoozed_until
    ? el("span", { class: "plcalc-snz" }, el("span", { class: "badge", text: `💤 เลื่อนเตือนถึง ${beDate(i.snoozed_until)}` }),
        el("button", { class: "btn small", type: "button", text: "ยกเลิกการเลื่อน", onclick: () => clearSnooze(v, i) }))
    : i.waiting_bill ? el("span", { class: "badge shop", title: PL_WAIT_TITLE, text: "ทำแล้ว รอบิล" })
    : plNeedsAttention(i) && !d.simulated ? el("button", { class: "btn small", type: "button", text: "💤 เลื่อนเตือน", onclick: () => openSnoozeDialog(v, i) }) : null;
  return el("div", { class: `plcalc-row ${tone}` },
    el("div", { class: "plcalc-head" }, el("strong", { text: i.label }),
      el("span", { class: "muted small", text: d.km_first === false || !i.cap_months
        ? `ทุก ${[i.interval_km ? plKm(i.interval_km) : null, i.interval_months ? plMonths(i.interval_months) : null].filter(Boolean).join(" / ")}`
        : `ทุก ${plKm(i.interval_km)}${i.due_km ? ` (ครบที่ ${baht(i.due_km)})` : ""} · ไม่เกิน ${plMonths(i.cap_months)}` }), el("span", { class: "grow" }), snooze),
    el("div", { class: `pl-bar ${tone}`, role: "progressbar", "aria-valuemin": "0", "aria-valuemax": "100", "aria-valuenow": String(Math.min(pct, 100)), title: `ใช้ไป ${pct}%` },
      el("span", { style: `width:${Math.min(pct, 100)}%` })),
    el("div", { class: "plcalc-text small" }, el("span", { text: `ใช้ไป ${pct}%` }), km ? el("span", { text: km }) : null,
      days ? el("span", { class: `plcalc-days ${tone}`, text: i.state === "check" ? days : `${days}${i.due_date ? ` (${beDate(i.due_date)}${i.due_by === "km" ? " · ครบระยะทาง" : " · ครบเวลาสูงสุด"})` : ""}` }) : null));
}

// ---- snooze: "do not remind me about this for N days"
function openSnoozeDialog(v, i) {
  pl.dlg = { kind: "snooze", vehicle: v, item: i, draft: { days: "3" } };
  const d = pl.dlg.draft;
  const chips = [1, 3, 7, 14, 30].map((n) => el("button", { class: "chipbtn", type: "button", text: `${n} วัน`, onclick: () => { d.days = String(n); $("mf_days").value = d.days; } }));
  fill($("pdlgBody"),
    el("p", { class: "muted small", text: `${plLabel(v)} — ${i.label}${i.due_date ? ` · ครบกำหนด ${beDate(i.due_date)}` : ""}` }),
    el("div", { class: "edit-banner", text: "เลื่อนเฉพาะการเตือน — รายการนี้ยังเป็นสถานะเดิมในแผน พอครบวันที่เลื่อน ระบบจะเตือนใหม่ และถ้าทำรายการนี้ไปแล้ว การเลื่อนจะหมดไปเอง" }),
    el("div", { class: "chips" }, ...chips),
    el("div", { class: "mfields" }, mfield(d, "days", "เลื่อนเตือนกี่วัน", { type: "number" })));
  plOpenDialog("เลื่อนเตือน", "เลื่อนเตือน");
}

async function clearSnooze(v, i) {
  try { await api(`/api/plan/snooze?vehicle_id=${v.id}&item_key=${i.key}`, { method: "DELETE" }); } catch (err) { alert(err.message); return; }
  await plAfterSave();
}

function plOpenDialog(title, saveText) {
  $("pdlgSave").hidden = false;                      // the shop message hides it (nothing to save there)
  $("pdlgTitle").textContent = title;
  $("pdlgSave").textContent = saveText;
  $("pdlgSave").disabled = false;
  showErr("pdlgError", "");
  $("planDialog").showModal();
}

function openRecordDialog(v, preset = []) {
  const items = v.items || [];
  pl.dlg = { kind: "record", vehicle: v, draft: { done_date: plToday(), odometer_km: "", performed_by: "", notes: "" }, picked: new Set(preset) };
  const boxes = [];
  const all = el("input", { type: "checkbox", id: "plp_all" });
  const syncAll = () => { all.checked = boxes.length > 0 && boxes.every((b) => b.checked); };
  all.addEventListener("change", () => {
    for (const b of boxes) { b.checked = all.checked; if (all.checked) pl.dlg.picked.add(b.dataset.key); else pl.dlg.picked.delete(b.dataset.key); }
  });
  const picks = el("div", { class: "pl-picks" }, ...items.map((i) => {
    const box = el("input", { type: "checkbox", id: `plp_${i.key}`, "data-key": i.key });
    box.checked = pl.dlg.picked.has(i.key);
    box.addEventListener("change", () => { if (box.checked) pl.dlg.picked.add(i.key); else pl.dlg.picked.delete(i.key); syncAll(); });
    boxes.push(box);
    return el("label", { class: "pl-pick", for: `plp_${i.key}` }, box, el("span", { text: i.label }),
      plNeedsAttention(i) ? el("span", { class: `badge ${PL_BADGE[i.state]}`, text: PL_STATE_TEXT[i.state] }) : null);
  }));
  syncAll();
  fill($("pdlgBody"),
    el("p", { class: "muted small", text: `${plLabel(v)} — เลือกสิ่งที่ทำ แล้วใส่วันที่ที่ทำจริง รายการนี้จะไปอยู่ใน “สมุดงานซ่อม” ด้วย และแก้ไขหรือลบได้ที่นั่น` }),
    el("label", { class: "pl-pick pl-pickall", for: "plp_all" }, all, el("strong", { text: "เลือกทั้งหมด" })),
    picks,
    el("div", { class: "mfields" },
      mfield(pl.dlg.draft, "done_date", "วันที่ทำ", { type: "date", caption: true }),
      mfield(pl.dlg.draft, "odometer_km", "เลขไมล์ (กม.) ถ้ามี", { type: "number" }),
      plShopPick(pl.dlg.draft, "performed_by", "ผู้ทำ / ร้าน (ถ้ามี)"),
      mfield(pl.dlg.draft, "notes", "หมายเหตุ")));
  plOpenDialog("บันทึกว่าทำแล้ว", "บันทึก");
}

// who did it: a pick-list of the shops and the mechanics the board knows (app.js vendorNames), or "พิมพ์เอง…" for someone else
function plShopPick(draft, key, label) {
  const names = vendorNames(), OWN = "__own";
  const cur = draft[key] || "";
  if (cur && !names.includes(cur)) names.push(cur);
  const sel = el("select", { id: `mf_${key}` }, el("option", { value: "", text: "— ไม่ระบุ —" }), ...names.map((n) => el("option", { value: n, text: n })), el("option", { value: OWN, text: "+ พิมพ์เอง…" }));
  const own = el("input", { type: "text", maxlength: "200", placeholder: "พิมพ์ชื่อผู้ทำ / ร้าน", "aria-label": `${label} (พิมพ์เอง)`, hidden: true });
  sel.value = cur;
  sel.addEventListener("change", () => {
    if (sel.value === OWN) { own.hidden = false; own.value = ""; draft[key] = ""; own.focus(); }
    else { own.hidden = true; draft[key] = sel.value; }
  });
  own.addEventListener("input", () => { draft[key] = own.value.trim(); });
  return el("div", { class: "mfield" }, el("label", { for: `mf_${key}`, text: label }), sel, own);
}

function openReadingDialog(v, kind = "gps") {
  pl.dlg = { kind: "reading", vehicle: v, draft: { kind, start_date: "", end_date: plToday(), km: "", notes: "" } };
  const d = pl.dlg.draft;
  const gpsOnly = el("div", { class: "mfields" }, mfield(d, "start_date", "ตั้งแต่วันที่", { type: "date", caption: true }));
  const draw = () => {
    gpsOnly.hidden = d.kind !== "gps";
    // the field's own <label> (not "the element before the input": the date box is wrapped by datefield.js)
    const lab = (id) => document.querySelector(`#pdlgBody label[for="${id}"]`) || { };
    lab("mf_end_date").textContent = d.kind === "gps" ? "ถึงวันที่" : "วันที่อ่านเลขไมล์";
    lab("mf_km").textContent = d.kind === "gps" ? "ระยะทางที่วิ่งในช่วงนี้ (กม.)" : "เลขไมล์ (กม.)";
  };
  fill($("pdlgBody"),
    el("p", { class: "muted small", text: `${plLabel(v)} — ระยะทางจากแอป GPS (รวมทั้งช่วง) หรือเลขไมล์จากหน้าปัด ถ้ามี ระบบจะใช้บอกกม. ของแต่ละรอบ และเตือนก่อนถ้ารถวิ่งมากกว่าที่กลุ่มสมมติไว้` }),
    el("div", { class: "mfields" }, mselect(d, "kind", "ชนิดข้อมูล", [["gps", "ระยะทางจาก GPS (ทั้งช่วง)"], ["odometer", "เลขไมล์จากหน้าปัด"]], { blank: "—", onChange: draw })),
    gpsOnly,
    el("div", { class: "mfields" }, mfield(d, "end_date", "ถึงวันที่", { type: "date", caption: true }), mfield(d, "km", "ระยะทาง (กม.)", { type: "number" }), mfield(d, "notes", "หมายเหตุ", { wide: true })));
  draw();
  plOpenDialog(`${kind === "odometer" ? "อ่านเลขไมล์" : "บันทึกระยะทางที่วิ่ง"} — ${plLabel(v) || "รถ"}`, "บันทึก");   // the truck in the title: no reading on the wrong truck
}

async function savePlanDialog() {
  const dlg = pl.dlg;
  const btn = $("pdlgSave");
  if (!dlg || btn.disabled) return;
  const d = dlg.draft;
  btn.disabled = true;                               // one click, one save
  try {
    if (dlg.kind === "record") {
      await api("/api/plan/services", jsonOpts("POST", { vehicle_id: dlg.vehicle.id, items: [...dlg.picked], done_date: d.done_date, odometer_km: d.odometer_km,
        performed_by: d.performed_by, notes: d.notes }));
    } else if (dlg.kind === "snooze") {
      await api("/api/plan/snooze", jsonOpts("POST", { vehicle_id: dlg.vehicle.id, item_key: dlg.item.key, days: d.days }));
    } else {
      // more than 1,000 km a day since the last reading is asked about before it is saved; a LOWER figure the server refuses
      // (owner, 19 Nov 2026: 366,876 for #52 landed on #9, read at 608,485 the same day)
      const last = dlg.vehicle.odometer, km = Number(String(d.km || "").replace(/,/g, ""));
      if (d.kind === "odometer" && last && last.km && km) {
        const days = Math.max(1, Math.round((new Date(d.end_date) - new Date(last.date)) / 86400000));
        if (km >= last.km && (km - last.km) / days > 1000 && !confirm(`${baht(km)} กม. ไม่เข้ากับเลขไมล์ล่าสุดของ ${plLabel(dlg.vehicle)} (${baht(last.km)} กม. เมื่อ ${beDate(last.date)}) — ใช่รถคันนี้แน่ไหม?`)) {
          btn.disabled = false; return;
        }
      }
      await api("/api/plan/readings", jsonOpts("POST", { vehicle_id: dlg.vehicle.id, kind: d.kind, start_date: d.kind === "gps" ? d.start_date : "", end_date: d.end_date, km: d.km, notes: d.notes }));
    }
  } catch (err) {
    showErr("pdlgError", err.message);
    btn.disabled = false;
    return;
  }
  await plAfterSave();
}

// ================================================================== the message to the shop (owner, 13 Nov 2026)
// Tick what the truck needs; the text the owner sends the shop on LINE is written for them -- the truck, the jobs one per line by their
// proper names (owner: "don't take my format completely": น้ำมันพาวเวอร์, not พาวเวอร์), the checks, and "เช็คต้องฟลัชชิ่งไหม" last -- then
// copied. The next oil change and what goes with it (and, on a truck with the whole history in, what was never done) start ticked; only
// the truck's own jobs are listed; nothing is saved. กรองโซล่า and กรองดักน้ำ are two lines, both from the plan's one fuel-filter item.
const PL_SHOP = [               // [tick id, the plan item it follows, the words; part: job / check / ask]
  ["engine_oil", "engine_oil", "น้ำมันเครื่อง", "job"],
  ["engine_filter", "engine_filter", "กรองน้ำมันเครื่อง", "job"],
  ["fuel_filter", "fuel_filter", "กรองโซล่า", "job"],
  ["fuel_trap", "fuel_filter", "กรองดักน้ำ", "job"],
  ["air_filter", "air_filter", "กรองอากาศ", "job"],
  ["gearbox_oil", "gearbox_oil", "น้ำมันเกียร์", "job"],
  ["diff_oil", "diff_oil", "น้ำมันเฟืองท้าย", "job"],
  ["brake_clutch_fluid", "brake_clutch_fluid", "น้ำมันเบรก / คลัตช์", "job"],
  ["brake_fluid", "brake_fluid", "น้ำมันเบรก", "job"],
  ["clutch_fluid", "clutch_fluid", "น้ำมันคลัตช์", "job"],
  ["air_dryer", "air_dryer", "แอร์ดรายเยอร์", "job"],
  ["power_steering", "power_steering", "น้ำมันพาวเวอร์", "job"],
  ["coolant", "coolant", "น้ำยาหล่อเย็น", "job"],
  ["injector_washers", "injector_washers", "เปลี่ยนแหวนรองหัวฉีด", "job"],
  ["valve_adjust", "valve_adjust", "ปรับตั้งวาล์ว", "job"],
  ["intake_manifold", "intake_manifold", "ล้างท่อร่วมไอดี", "job"],
  ["wheel_hub_grease", "wheel_hub_grease", "เปลี่ยนจารบีล้อ", "job"],
  ["wheel_grease", "wheel_grease", null, "check"],
  ["chassis_check", "chassis_check", "เช็คช่วงล่าง", "check"],
  ["engine_flush", "engine_flush", "เช็คฟลัชชิ่งน้ำมันเครื่อง", "ask"],
];

function plShopTitle(v) {
  const num = v.vehicle_number && v.vehicle_number !== v.plate_number ? v.vehicle_number : null;
  return [num ? `รายการเบอร์ ${num}` : `รายการ ${v.nickname || v.plate_number || ""}`.trim(), num || v.nickname ? v.plate_number : null].filter(Boolean).join("\n");
}

function plShopWords(v, row) {
  if (row[1] !== "wheel_grease") return row[2];
  const g = ((v.items || []).find((i) => i.key === "wheel_grease") || {}).label || "";
  return /ลูกปืน/.test(g) ? "ตรวจเช็คลูกปืนล้อ" : "อัดจารบีทุกจุด";
}

function plShopText(v, picked, extra) {
  const part = (p) => PL_SHOP.filter((r) => r[3] === p && picked.has(r[0])).map((r) => plShopWords(v, r));
  const more = String(extra || "").split("\n").map((x) => x.trim()).filter(Boolean);
  return [plShopTitle(v), part("job").join("\n"), [...part("check"), ...more].join("\n"), part("ask").join("\n")].filter(Boolean).join("\n\n");
}

function openShopText(v) {
  const items = v.items || [];
  const byKey = Object.fromEntries(items.map((i) => [i.key, i]));
  const due = (k) => plNeedsAttention(byKey[k] || {}) || (v.history_current_on && (byKey[k] || {}).state === "unknown" && !(byKey[k] || {}).waiting_bill);
  const has = new Set(items.map((i) => i.key));                           // only this truck's own jobs (a big truck has no แหวนรองหัวฉีด ...)
  const rows = PL_SHOP.filter((r) => !has.size || has.has(r[1]));
  const visit = new Set(v.next_visit || []);                                  // the next oil change and everything that goes with it
  const picked = new Set(rows.filter((r) => items.length && (visit.has(r[1]) || due(r[1]))).map((r) => r[0]));
  pl.dlg = { kind: "shoptext", vehicle: v, draft: {} };
  let extra = "";
  const out = el("textarea", { class: "pl-shoptext", rows: 14, "aria-label": "ข้อความส่งอู่" });
  const redo = () => { out.value = plShopText(v, picked, extra); };
  const box = (r) => {
    const i = byKey[r[1]];
    const cb = el("input", { type: "checkbox", checked: picked.has(r[0]), onchange: (e) => { if (e.target.checked) picked.add(r[0]); else picked.delete(r[0]); redo(); } });
    return el("label", { class: "pl-pick" }, cb, el("span", { text: plShopWords(v, r) }),
      i && (plNeedsAttention(i) || (v.history_current_on && i.state === "unknown"))
        ? el("span", { class: `badge ${PL_BADGE[i.state] || ""}`, text: i.state === "unknown" ? "ไม่เคยทำ" : PL_STATE_TEXT[i.state] }) : null);
  };
  const copy = el("button", { class: "btn primary", type: "button", text: "คัดลอกข้อความ", onclick: async () => {
    try { await navigator.clipboard.writeText(out.value); } catch (_) { out.select(); document.execCommand("copy"); }
    copy.textContent = "คัดลอกแล้ว ✓"; setTimeout(() => { copy.textContent = "คัดลอกข้อความ"; }, 1800);
  } });
  fill($("pdlgBody"),
    el("p", { class: "muted small", text: `${plLabel(v)}${v.next_visit_date ? ` — รอบเปลี่ยนน้ำมันเครื่องถัดไป ${beDate(v.next_visit_date)} ติ๊กไว้ให้แล้ว` : ""} — ติ๊กรายการ ข้อความด้านล่างจะเขียนให้ แล้วกดคัดลอกไปวางใน LINE ของอู่ (ไม่ได้บันทึกอะไร)` }),
    el("div", { class: "pl-shopgrid" },
      el("div", { class: "pl-picks" }, ...rows.map(box),
        el("label", { class: "lc-field" }, el("span", { class: "small muted", text: "เพิ่มเติม (บรรทัดละรายการ)" }),
          el("textarea", { rows: 3, placeholder: "เช่น เช็คแอร์", oninput: (e) => { extra = e.target.value; redo(); } }))),
      el("div", { class: "pl-shopout" }, out, copy)));
  redo();
  plOpenDialog("ข้อความส่งอู่", "ปิด");
  $("pdlgSave").hidden = true;
}

// ================================================================== init
function initPlan() {
  $("plSim").addEventListener("input", () => setSim(Number($("plSim").value)));
  $("plSimReset").addEventListener("click", () => setSim(0));
  $("plPreview").addEventListener("toggle", () => { if ($("plPreview").open) loadPreview(); });
  $("plQ").addEventListener("input", renderOverview);
  $("plShow").addEventListener("change", renderOverview);
  $("plBranch").addEventListener("change", loadOverview);
  $("plClass").addEventListener("change", loadOverview);
  $("pdlgCancel").addEventListener("click", () => $("planDialog").close());
  $("pdlgSave").addEventListener("click", savePlanDialog);
}
