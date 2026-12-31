"use strict";

// เครื่องจักร: the machines, an index of what is on them (motors, pumps, belts, bearings, breakers ... with
// their specs), and the maintenance reports. ONE page with tabs (owner, 25 Dec 2026; the head and ถึงกำหนด are machplan.js):
//   #machinery      ถึงกำหนด (machplan.js)
//   #machine-parts  the อะไหล่และสเปค tab: the searchable parts / specs list
//   #machine-log    the ประวัติซ่อมบำรุง tab: the maintenance reports -- filter, add, correct
//   #machine=<id>   one machine: its details (view / edit), its parts, its latest reports
// Lists are read-only; a row opens a form (parts, reports) or a page (machines) where changes are made and saved
// on purpose. Data: /api/machines, /api/machine-parts, /api/machine-events (app/machinery.py).
// Loaded BEFORE app.js: nothing here runs at load time.

const mc = {
  opts: { kinds: [], tube_types: [], event_kinds: [], part_statuses: [], ready: true },
  machines: [], parts: { rows: [], total: 0, facets: { locations: [], parts: [] } },
  events: { rows: [], total: 0, stats: { count: 0, total_cost: 0 } }, evLimit: 50,
  mechanics: [], current: null, editing: false, draft: {}, dirty: false,
  partTarget: null, partDraft: {}, evTarget: null, evDraft: {},
};

const machineSub = (m) => [m.tube_type, [m.make, m.model].filter(Boolean).join(" "), m.capacity_tons ? `${m.capacity_tons} ตัน` : null].filter(Boolean).join(" · ");
const goMachine = (id) => goHash(`#machine=${id}`);
const machineById = (id) => mc.machines.find((m) => m.id === id) || null;
const STATUS_CLASS = { Good: "ok", New: "shop", Adjust: "warn", "?": "" };

async function loadMachineryBase() {
  try {
    const [opts, machines, mech] = await Promise.all([api("/api/machinery/options"), api("/api/machines?include_inactive=true"), api("/api/machine-mechanics")]);
    mc.opts = opts;
    mc.machines = machines;
    mc.mechanics = mech.mechanics || [];
    return true;
  } catch (err) {
    return err.message;
  }
}

const needsV9 = () => mc.opts.ready === false;

function showReady(bannerId) {
  const b = $(bannerId);
  if (b) b.hidden = !needsV9();
}

// ================================================================== the อะไหล่และสเปค tab (#machine-parts)
// ---- parts / specs list
function partQuery(extra = {}) {
  const f = { q: $("mpQ").value.trim(), location: $("mpLocation").value, part: $("mpPart").value, ...extra };
  const p = new URLSearchParams({ limit: "500" });
  for (const [k, v] of Object.entries(f)) if (v) p.set(k, v);
  return p.toString();
}

let partsTimer = null;
const scheduleParts = (delay = 250) => { clearTimeout(partsTimer); partsTimer = setTimeout(loadParts, delay); };

async function loadParts() {
  try {
    mc.parts = await api(`/api/machine-parts?${partQuery()}`);
  } catch (err) {
    showErr("mpError", `โหลดรายการอะไหล่ไม่สำเร็จ: ${err.message}`);
    return;
  }
  const keepL = $("mpLocation").value, keepP = $("mpPart").value;
  $("mpLocation").replaceChildren(el("option", { value: "", text: "ทุกที่" }), ...mc.parts.facets.locations.map((f) => el("option", { value: f.value, text: `${f.value} (${f.count})` })));
  $("mpPart").replaceChildren(el("option", { value: "", text: "ทุกชิ้นส่วน" }), ...mc.parts.facets.parts.map((f) => el("option", { value: f.value, text: `${f.value} (${f.count})` })));
  $("mpLocation").value = keepL;
  $("mpPart").value = keepP;
  fill($("mpCount"), `พบ ${mc.parts.total} รายการ${mc.parts.total > mc.parts.rows.length ? ` (แสดง ${mc.parts.rows.length} รายการแรก — ค้นให้แคบลง)` : ""}`);
  fill($("mpList"), ...partRows(mc.parts.rows, { emptyText: "ไม่พบรายการที่ตรงกับตัวกรอง" }));
}

// ---- the compressor motor's nameplate, a table in a card at the top of the machine's own page (owner, 31 Dec 2026: "the necessary details
// like the nameplate", on the machine, not on the main page). Power is in kW: the nameplate's, else the horsepower taken to the
// nearest standard motor size (the server's sum). Nothing recorded shows as ไม่ทราบ. แก้ไข opens the motor's own form; a machine
// with no motor row yet opens a new one already tied to it. The starter is not shown: every machine here is star-delta.
const mmUnknown = () => el("span", { class: "mm-unk", text: "ไม่ทราบ" });
const mmLead = (v) => { const m = /^\s*([\d.,]+)/.exec(String(v ?? "")); return m ? m[1] : String(v ?? "").trim(); };      // "352 (380V)" -> 352: the volts have their own box
const mmModel = (spec) => String(spec || "").split(/\n| · /)[0].trim();                                                   // the make and model: the spec's first line / first part
const mmFig = (v) => (v === null || v === undefined || v === "" ? "" : Number(v).toLocaleString("en-US", { maximumFractionDigits: 2, useGrouping: false }));      // as on a nameplate: 1490, not 1,490

// One table for the machine, read like the motor's own nameplate (owner, 31 Dec 2026: "why isnt it in a table", then "you could stack
// it ... like stardelta V and A", "like a motor nameplate"): a motor takes two lines, Δ over Y, each with its own volts and amps;
// the motor's name, power, speed and cos φ are written once beside the pair. Colour (owner: "could do with more colours"): the header
// and the kW in the app's blue, the Δ line blue and the Y line violet; never red or green, which mean bad and good here.
const mmVolts = (v) => { const m = /^\s*(\d[\d.,]*)\s*\/\s*(\d[\d.,]*)/.exec(String(v ?? "")); return m ? [m[1], m[2]] : null; };      // "380 / 660" -> Δ 380, Y 660

function motorCard(m, rows) {
  const th = (text, cls = "") => el("th", { class: cls, text });
  const td = (v, cls = "", unit = "", span = 1) => el("td", { class: cls, rowspan: span > 1 ? span : null },
    v === "" || v == null ? mmUnknown() : v, v !== "" && v != null && unit ? el("span", { class: "mm-sub", text: ` ${unit}` }) : null);
  const lines = (r) => {
    const p = r.part || {};
    const open = () => (r.part ? openPartDialog(r.part) : openPartDialog(null, { location: m.name, equipment: "คอมม์", part: "มอเตอร์", machine_id: m.id, qty: 1, unit: "ตัว" }));
    const power = r.kw == null ? "" : el("span", {}, el("span", { class: "mm-kw", text: `${mmFig(r.kw)} kW` }), p.motor_hp ? el("span", { class: "mm-sub", text: ` · ${mmFig(p.motor_hp)} hp` }) : null);
    const volts = mmVolts(p.motor_volts);
    const whole = !volts && String(p.motor_volts || "").trim();      // volts typed some other way: shown as typed, across both lines
    return [
      el("tr", { class: "mm-first mm-d" }, td(mmModel(p.spec), "", "", 2), td(power, "num", "", 2), el("td", { class: "mm-conn", text: "Δ" }),
        whole ? td(whole, "num", "V", 2) : td(volts ? volts[0] : "", "num mm-l", "V"), td(mmLead(p.delta_a), "num mm-l", "A"),
        td(mmFig(p.motor_rpm), "num", "rpm", 2), td(mmFig(p.motor_pf), "num", "", 2),
        el("td", { class: "mm-act", rowspan: 2 }, el("button", { class: "btn small", type: "button", text: "แก้ไข", onclick: open }))),
      el("tr", { class: "mm-y" }, el("td", { class: "mm-conn", text: "Y" }), whole ? null : td(volts ? volts[1] : "", "num mm-l", "V"), td(mmLead(p.star_a), "num mm-l", "A")),
    ];
  };
  return el("section", { class: "card mm-card" }, el("h3", { text: "มอเตอร์คอมเพรสเซอร์" }),
    el("div", { class: "tablewrap" }, el("table", { class: "mm-table" },
      el("thead", {}, el("tr", {}, th("มอเตอร์"), th("กำลัง", "num"), th("", "mm-conn"), th("แรงดัน", "num"), th("กระแส", "num"), th("รอบ", "num"), th("cos φ", "num"), th(""))),
      el("tbody", {}, ...rows.flatMap(lines)))));
}

async function renderMachineMotor(m) {
  let rows = [];
  try { rows = ((await api("/api/machine-motors")).rows || []).filter((r) => r.machine_id === m.id); } catch (_) { /* the card is extra: the page still opens without it */ }
  $("mdMotor").hidden = !rows.length;
  fill($("mdMotor"), rows.length ? motorCard(m, rows) : null);
  return rows;
}

// one row per part; the electrical details (hp, amps, breaker, contactor, overload) sit under the spec
function sharedNames(p, contextId) {
  const ids = [p.machine_id, ...(p.shared_machine_ids || [])].filter((id) => id && id !== contextId);
  return (p.shared_machine_ids || []).length ? ids.map((id) => (machineById(id) || { name: "?" }).name) : [];
}

function partRows(rows, { emptyText, showLocation = true, contextId = "" } = {}) {
  if (!rows.length) return [el("p", { class: "muted empty", text: emptyText || "ยังไม่มีรายการ" })];
  return rows.map((p) => {
    const shared = sharedNames(p, contextId);
    const electric = [p.motor_hp ? `${p.motor_hp} hp` : null, p.delta_a ? `Δ ${p.delta_a} A` : null, p.star_a ? `★ ${p.star_a} A` : null,
      p.breaker ? `Breaker: ${p.breaker.replace(/\n/g, " / ")}` : null, p.contactor ? `Contactor: ${p.contactor.replace(/\n/g, " / ")}` : null,
      p.overload ? `Overload: ${p.overload.replace(/\n/g, " / ")}` : null].filter(Boolean).join(" · ");
    return el("button", { class: "mprow", type: "button", onclick: () => openPartDialog(p) },
      showLocation ? el("div", { class: "mp-loc", text: p.location }) : null,
      el("div", { class: "mp-main" },
        el("div", { class: "mp-title" }, el("strong", { text: p.equipment || p.part || "–" }), p.equipment && p.part ? el("span", { class: "badge", text: p.part }) : null,
          p.status ? el("span", { class: `badge ${STATUS_CLASS[p.status] || ""}`.trim(), text: p.status }) : null,
          shared.length ? el("span", { class: "badge warn", text: `ใช้ร่วมกับ ${shared.join(", ")}` }) : null),
        p.spec ? el("div", { class: "mp-spec", text: p.spec }) : null,
        electric ? el("div", { class: "muted small", text: electric }) : null,
        p.notes ? el("div", { class: "muted small", text: p.notes }) : null),
      el("div", { class: "mp-qty", text: p.qty ? `${p.qty} ${p.unit || ""}`.trim() : (p.unit || "") }));
  });
}

// ================================================================== a part (form in a dialog)
const PART_FIELDS = [
  ["location", "สถานที่ / เครื่อง", { list: "mpLocationList", placeholder: "เช่น เครื่อง 1, โรงซอง 1, ระบบน้ำ", wide: true }],
  ["equipment", "อุปกรณ์", { placeholder: "เช่น ปั๊มน้ำเย็น, พัดลม, โม่" }],
  ["part", "ชิ้นส่วน", { list: "mpPartList", placeholder: "เช่น มอเตอร์, สายพาน, ลูกปืน" }],
  ["spec", "สเปค", { placeholder: "เช่น Calpeda NM65/12C/B, B-82", wide: true }],
  ["qty", "จำนวน", { type: "number" }],
  ["unit", "หน่วย", { placeholder: "ตัว / เส้น / ตลับ" }],
  ["bearing_bore", "รูลูกปืน", { placeholder: "เช่น หุน" }],
];
const PART_ELECTRIC = [
  ["motor_hp", "แรงม้า (hp)", { type: "number" }], ["motor_kw", "กำลัง (kW) ตามป้าย", { type: "number", placeholder: "ว่างไว้ = คิดจากแรงม้า" }],
  ["delta_a", "Delta A"], ["star_a", "Star A"],
  ["motor_volts", "แรงดัน Δ / Y (V)", { placeholder: "380 / 660" }], ["motor_rpm", "รอบ (rpm)", { type: "number" }], ["motor_pf", "cos φ", { type: "number", placeholder: "0.9" }],
  ["link", "ลิงก์ datasheet / รุ่นใน catalogue", { wide: true }],
  ["breaker", "Breaker", { wide: true }], ["contactor", "Magnetic Contactor", { area: true, wide: true }], ["overload", "Overload", { wide: true }],
  ["current_contactor", "Contactor ที่ใช้อยู่จริง", { area: true, wide: true }], ["current_overload", "Overload ที่ใช้อยู่จริง", { wide: true }], ["desired_a", "แอมป์ที่ต้องการ (Desired A)"],
];

// a labelled input bound to a draft object (so what is typed survives a redraw)
function mfield(draft, key, label, { type = "text", list, placeholder, area = false, wide = false, caption = false, maxlength = 300 } = {}) {
  const input = el(area ? "textarea" : "input", { id: `mf_${key}`, ...(area ? { rows: "2" } : { type, autocomplete: "off" }), maxlength: String(maxlength) });
  input.value = draft[key] ?? "";
  if (list) input.setAttribute("list", list);
  if (placeholder) input.placeholder = placeholder;
  if (type === "number") { input.inputMode = "decimal"; input.step = "any"; }
  const cap = caption ? el("div", { class: "datecap" }) : null;
  if (cap) bindDateField(input, cap);
  input.addEventListener("input", () => { draft[key] = input.value; });
  return el("div", { class: `mfield${wide ? " wide" : ""}` }, el("label", { for: `mf_${key}`, text: label }), input, cap);
}

function mselect(draft, key, label, options, { blank = "— ไม่ระบุ —", wide = false, onChange } = {}) {
  // blank: null is a field that always has a value (ประเภทงาน, a machine's ประเภท): no empty choice, and the first one is the default
  const sel = el("select", { id: `mf_${key}` }, blank === null ? null : el("option", { value: "", text: blank }), ...options.map(([v, t]) => el("option", { value: v, text: t })));
  if (blank === null && !draft[key] && options.length) draft[key] = options[0][0];
  const cur = draft[key] || "";
  if (cur && !options.some(([v]) => v === cur)) sel.append(el("option", { value: cur, text: cur }));
  sel.value = cur;
  sel.addEventListener("change", () => { draft[key] = sel.value; if (onChange) onChange(); });
  return el("div", { class: `mfield${wide ? " wide" : ""}` }, el("label", { for: `mf_${key}`, text: label }), sel);
}

function openPartDialog(p, defaults = {}) {
  mc.partTarget = p || null;
  mc.partDraft = p ? { ...p, qty: p.qty ?? "", machine_id: p.machine_id || "", shared_machine_ids: [...(p.shared_machine_ids || [])] }
    : { location: "", machine_id: "", shared_machine_ids: [], status: "", ...defaults };
  $("pdTitle").textContent = p ? "รายละเอียดอะไหล่ / สเปค" : "เพิ่มรายการอะไหล่ / สเปค";
  const d = mc.partDraft;
  // Owner, 31 Dec 2026, on a compressor motor's form: "status not needed?? since we dont have like the queue for motors anyways /
  // and the boxes". A motor's form has no สถานะ box; a compressor motor's has no ใช้ร่วมกับเครื่องอื่น ticks either (it drives one
  // machine). What is already stored stays in the draft, so saving sends it back unchanged.
  const isMotor = String(d.part || "").trim() === "มอเตอร์";
  const isCompressorMotor = isMotor && String(d.equipment || "").trim().startsWith("คอม");
  const hasElectric = d.part === "มอเตอร์" || PART_ELECTRIC.some(([k]) => d[k] !== undefined && d[k] !== null && d[k] !== "");      // a motor's form opens on its nameplate boxes
  fill($("pdBody"),
    el("div", { class: "mfields" },
      ...PART_FIELDS.map(([k, l, o]) => mfield(d, k, l, o)),
      mselect(d, "machine_id", "ผูกกับเครื่อง", mc.machines.filter((m) => m.active !== false).map((m) => [m.id, m.name]), { blank: "— ไม่ผูกเครื่อง (พื้นที่ทั่วไป) —" }),
      isMotor ? null : mselect(d, "status", "สถานะ", mc.opts.part_statuses.map((s) => [s, s]), { blank: "— ไม่ระบุ —" }),
      isCompressorMotor ? null : sharedPicker(d)),
    el("details", { class: "mdetails", open: hasElectric }, el("summary", { text: "ข้อมูลมอเตอร์ / ไฟฟ้า" }),
      el("div", { class: "mfields" }, ...PART_ELECTRIC.map(([k, l, o]) => mfield(d, k, l, o)))),
    el("div", { class: "mfields" }, mfield(d, "notes", "หมายเหตุ", { wide: true })),
    el("datalist", { id: "mpLocationList" }, ...mc.parts.facets.locations.map((f) => el("option", { value: f.value }))),
    el("datalist", { id: "mpPartList" }, ...mc.parts.facets.parts.map((f) => el("option", { value: f.value }))));
  $("pdDelete").hidden = !p;
  showErr("pdError", "");
  $("partDialog").showModal();
}

// the other machines a part also serves (a grinder shared by machines 1 and 2)
function sharedPicker(d) {
  const live = mc.machines.filter((m) => m.active !== false);
  return el("div", { class: "mfield wide" }, el("label", { text: "ใช้ร่วมกับเครื่องอื่น (เช่น เครื่องบดที่ใช้ร่วมกัน)" }),
    el("div", { class: "sharedpick" }, ...live.map((m) => el("label", { class: "check" },
      el("input", { type: "checkbox", checked: (d.shared_machine_ids || []).includes(m.id), onchange: (e) => {
        const set = new Set(d.shared_machine_ids || []);
        if (e.target.checked) set.add(m.id); else set.delete(m.id);
        d.shared_machine_ids = [...set];
      } }), ` ${m.name}`))));
}

async function savePart() {
  const body = {};
  for (const [k] of [...PART_FIELDS, ...PART_ELECTRIC, ["machine_id"], ["status"], ["notes"]]) body[k] = mc.partDraft[k] ?? "";
  if ((mc.partDraft.shared_machine_ids || []).length || (mc.partTarget && (mc.partTarget.shared_machine_ids || []).length)) body.shared_machine_ids = mc.partDraft.shared_machine_ids || [];
  try {
    if (mc.partTarget) await api(`/api/machine-parts/${mc.partTarget.id}`, jsonOpts("PATCH", body));
    else await api("/api/machine-parts", jsonOpts("POST", body));
  } catch (err) {
    showErr("pdError", err.message);
    return;
  }
  $("partDialog").close();
  await refreshMachineryViews();
}

async function deletePart() {
  const p = mc.partTarget;
  if (!p || !confirm(`ลบรายการ “${[p.equipment, p.part, p.spec].filter(Boolean).join(" · ")}” ออกจากดัชนีใช่ไหม?`)) return;
  try {
    await api(`/api/machine-parts/${p.id}`, { method: "DELETE" });
  } catch (err) {
    showErr("pdError", err.message);
    return;
  }
  $("partDialog").close();
  await refreshMachineryViews();
}

// whatever machinery page is showing reloads (counts, lists)
async function refreshMachineryViews() {
  await loadMachineryBase();
  if (!$("machineryView").hidden) {
    if (mpn.tab === "parts") await loadParts();
    else if (mpn.tab === "log") await loadEvents(true);
    else await openMachineryData();                       // also sets the number beside the menu
  }
  if (!$("machineView").hidden && mc.current) { await renderMachinePage(); loadMachineAttention(); }
}

// ================================================================== one machine (#machine=<id>)
async function openMachinePage(id) {
  showView("machine");
  showErr("mdError", "");
  mc.dirty = false;
  const ok = await loadMachineryBase();
  if (ok !== true) { showErr("mdError", `โหลดข้อมูลเครื่องจักรไม่สำเร็จ: ${ok}`); return; }
  if (id === "new") {
    mc.current = null;
    mc.editing = true;
    let picked = "";
    try { picked = localStorage.getItem("mcBranch") || ""; } catch (_) { /* private mode */ }      // the overview's branch switch (machplan.js)
    mc.draft = { branch: (state.branches || []).includes(picked) ? picked : (state.branches || [])[0] || "", kind: "เครื่อง", number: "", tube_type: "", make: "", model: "", capacity_tons: "", notes: "", active: true, name: "" };
    await renderMachinePage();
    return;
  }
  mc.current = machineById(id);
  if (!mc.current) { showErr("mdError", "ไม่พบเครื่องนี้"); fill($("mdHead")); fill($("mdBody")); fill($("mdActions")); return; }
  mc.editing = false;
  mc.draft = machineDraft(mc.current);
  await renderMachinePage();
}

const machineDraft = (m) => ({ branch: m.branch, kind: m.kind, number: m.number ?? "", tube_type: m.tube_type || "", make: m.make || "", model: m.model || "",
  capacity_tons: m.capacity_tons ?? "", notes: m.notes || "", active: m.active !== false, name: m.name, condenser: m.condenser || "",
  hours_per_day: m.hours_per_day ?? "", days_per_week: m.days_per_week ?? "", never_overhauled: !!m.never_overhauled,
  overhaul_rounds: m.overhaul_plan && m.overhaul_plan.rounds ? m.overhaul_plan.rounds : "" });
// "overhaul in N oil changes", set by hand on a compressor whose last overhaul has no date (machines.overhaul_plan)
const overhaulSetText = (m) => (m.overhaul_plan && m.overhaul_plan.rounds
  ? `ไม่ทราบวันที่ครั้งก่อน · ตั้งไว้: โอเวอร์ฮอลในอีก ${m.overhaul_plan.rounds} รอบถ่ายน้ำมัน นับจาก ${beDate(m.overhaul_plan.from)}` : "");

async function renderMachinePage() {
  const m = mc.current;
  if (m) mc.current = machineById(m.id) || m;
  fill($("mdHead"), ...(m ? [el("h2", { class: "tk-title", text: mc.current.name }), el("div", { class: "muted", text: [machineSub(mc.current), mc.current.branch].filter(Boolean).join(" · ") }),
    mc.current.active === false ? el("div", { class: "rr-badges" }, el("span", { class: "badge", text: "เลิกใช้แล้ว" })) : null]
    : [el("h2", { class: "tk-title", text: "เพิ่มเครื่องใหม่" })]));
  const btn = (text, onclick, cls = "") => el("button", { class: `btn${cls ? ` ${cls}` : ""}`, type: "button", text, onclick });
  fill($("mdActions"), ...(mc.editing
    ? [btn("ยกเลิก", cancelMachineEdit), btn("บันทึก", saveMachine, "primary")]
    : [btn("ราคาและอะไหล่ทั้งหมด", () => openMachinePrices(m)), btn("บันทึกบิลซ่อม (เสียจริง)", () => openRepairBill(m)), btn("บันทึกว่าทำแล้ว", () => openJobsDone(m, []), "primary"), btn("แก้ไข", startMachineEdit)]));
  const cards = [];
  if (mc.editing) {
    const d = mc.draft;
    cards.push(tkCard("ข้อมูลเครื่อง", el("div", { class: "mfields" },
      mselect(d, "branch", "สาขา", (state.branches || []).map((b) => [b, b]), { blank: "— เลือกสาขา —" }),
      mselect(d, "kind", "ประเภท", mc.opts.kinds.map((k) => [k, k]), { blank: null, onChange: () => { mc.dirty = true; renderMachinePage(); } }),
      d.kind === "บ่อซอง" ? null : mfield(d, "number", "เลขเครื่อง", { type: "number" }),
      mfield(d, "tube_type", "ชนิดหลอด", { list: "mdTubeList", placeholder: "หลอดใหญ่ / หลอดเหลี่ยม / หลอดเล็ก" }),
      mfield(d, "make", "ยี่ห้อ", { placeholder: "MYCOM / Sabroe" }), mfield(d, "model", "รุ่น", { placeholder: "8WB-HE" }),
      mfield(d, "capacity_tons", "ขนาด (ตัน)", { type: "number" }),
      mselect(d, "condenser", "คอนเดนเซอร์", (mc.opts.condensers || []).map((k) => [k, k])),
      mfield(d, "hours_per_day", "เดินเครื่องกี่ชม./วัน (ถ้าไม่มีมิเตอร์)", { type: "number", placeholder: "24" }),
      mfield(d, "days_per_week", "เดินเครื่องกี่วัน/สัปดาห์", { type: "number", placeholder: d.kind === "บ่อซอง" ? "6" : "7" }),
      mfield(d, "name", "ชื่อที่แสดง (ว่างไว้ = ตั้งให้เอง)", { wide: true, maxlength: 80 }),
      el("datalist", { id: "mdTubeList" }, ...mc.opts.tube_types.map((t) => el("option", { value: t })))),
      m ? el("label", { class: "check tk-active" }, el("input", { type: "checkbox", checked: d.active, onchange: (e) => { d.active = e.target.checked; mc.dirty = true; } }), " ใช้งานอยู่") : null,
      el("label", { class: "check tk-active" }, el("input", { id: "mf_never_overhauled", type: "checkbox", checked: d.never_overhauled,
        onchange: (e) => { d.never_overhauled = e.target.checked; mc.dirty = true; if (d.never_overhauled) { d.overhaul_rounds = ""; $("mf_overhaul_rounds").value = ""; } } }),
        " ไม่เคยโอเวอร์ฮอลคอมเพรสเซอร์ตัวนี้ ", el("span", { class: "muted small", text: "(ระบบจะขึ้นเป็นงานเร่งด่วน จนกว่าจะบันทึกโอเวอร์ฮอลครั้งแรก)" })),
      // overhauled before, but nobody wrote the date: the owner says in how many oil changes the next one is
      m ? el("label", { class: "check tk-active md-ohset", for: "mf_overhaul_rounds" }, "เคยโอเวอร์ฮอลแล้วแต่ไม่ทราบวันที่ — ให้โอเวอร์ฮอลในอีก",
        el("input", { id: "mf_overhaul_rounds", type: "number", inputMode: "numeric", min: "1", max: "24", step: "1", value: d.overhaul_rounds,
          oninput: (e) => { d.overhaul_rounds = e.target.value; mc.dirty = true; if (e.target.value) { d.never_overhauled = false; $("mf_never_overhauled").checked = false; } } }),
        "รอบถ่ายน้ำมัน ", el("span", { class: "muted small", text: "(นับจากการถ่ายน้ำมันครั้งล่าสุด · ว่างไว้ = นับจากวันที่บันทึกโอเวอร์ฮอล)" })) : null),
      tkCard("หมายเหตุ", el("div", { class: "mfields" }, mfield(d, "notes", "หมายเหตุ (ไม่บังคับ)", { wide: true }))));
    document.querySelectorAll("#mdBody input, #mdBody select, #mdBody textarea").forEach((n) => n.addEventListener("input", () => { mc.dirty = true; }));
  } else {
    const c = mc.current;
    cards.push(tkCard("ข้อมูลเครื่อง", kvAll("สาขา", c.branch), kvAll("ประเภท", c.kind), kvAll("เลขเครื่อง", c.number), kvAll("ชนิดหลอด", c.tube_type), kvAll("ยี่ห้อ", c.make), kvAll("รุ่น", c.model),
      kvAll("ขนาด", c.capacity_tons ? `${c.capacity_tons} ตัน` : ""), kvAll("คอนเดนเซอร์", c.condenser), kvAll("สถานะ", c.active === false ? "เลิกใช้แล้ว" : "ใช้งานอยู่"),
      kvAll("เดินเครื่อง", Number(c.hours_per_day) === 0 && c.hours_per_day !== null && c.hours_per_day !== "" ? "พักใช้งาน (0 ชม./วัน)"
        : c.hours_per_day || c.days_per_week ? `${c.hours_per_day || 24} ชม./วัน × ${c.days_per_week || (c.kind === "บ่อซอง" ? 6 : 7)} วัน/สัปดาห์` : ""),
      kvAll("โอเวอร์ฮอล", c.never_overhauled ? "ไม่เคยโอเวอร์ฮอล" : overhaulSetText(c))));
    if (c.notes) cards.push(tkCard("หมายเหตุ", el("p", { class: "tk-notes", text: c.notes })));
  }
  fill($("mdBody"), ...cards);
  // the machine's parts and latest reports (only for a saved machine)
  $("mdMotor").hidden = true;                                   // shown again below, for a saved machine in use that is not being edited
  $("mdSystem").hidden = true;                                  // the system picture and the freezer's spec (machsystem.js): the same
  $("mdFreezer").hidden = true;
  $("mdParts").hidden = !m || mc.editing;
  $("mdEvents").hidden = !m || mc.editing;
  $("mdPlan").hidden = !m || mc.editing;
  if (m && !mc.editing) {
    await renderMachinePlan(m);
    renderMachineSystem(mc.current, mc.current.active !== false ? await renderMachineMotor(mc.current) : []);
    const [parts, events] = await Promise.all([api(`/api/machine-parts?machine_id=${m.id}&limit=500`), api(`/api/machine-events?machine_id=${m.id}&limit=8`)]);
    $("mdPartCount").textContent = parts.total ? `(${parts.total})` : "";
    fill($("mdPartList"), ...partRows(parts.rows, { emptyText: "ยังไม่มีรายการอะไหล่ของเครื่องนี้ — กด “+ เพิ่มรายการ”", showLocation: false, contextId: m.id }));
    $("mdEventCount").textContent = events.total ? `(${events.total})` : "";
    fill($("mdEventList"), ...(events.rows.length ? events.rows.map(eventRow) : [el("p", { class: "muted empty", text: "ยังไม่มีบันทึกงานซ่อมของเครื่องนี้" })]));
    $("mdEventAll").hidden = events.total <= events.rows.length;
  }
}

function startMachineEdit() { mc.editing = true; mc.draft = machineDraft(mc.current); mc.dirty = false; renderMachinePage(); }

function cancelMachineEdit() {
  if (mc.dirty && !confirm("ยังไม่ได้บันทึก ยกเลิกการแก้ไขใช่ไหม?")) return;
  if (!mc.current) { goHash(mcHomeHash()); return; }
  mc.editing = false;
  showErr("mdError", "");
  renderMachinePage();
}

async function saveMachine() {
  showErr("mdError", "");
  const body = { ...mc.draft };
  if (!mc.current) delete body.active;
  delete body.overhaul_rounds;                       // saved on its own (it is counted from the machine's last oil change), and only when changed
  const rounds = String(mc.draft.overhaul_rounds ?? "").trim();
  try {
    const res = mc.current ? await api(`/api/machines/${mc.current.id}`, jsonOpts("PATCH", body)) : await api("/api/machines", jsonOpts("POST", body));
    if (mc.current && rounds !== String(machineDraft(mc.current).overhaul_rounds)) await api(`/api/machines/${mc.current.id}/overhaul-round`, jsonOpts("PUT", { rounds }));
    mc.dirty = false;
    await loadMachineryBase();
    if (!mc.current) { goMachine(res.machine_id); return; }
    mc.editing = false;
    await renderMachinePage();
    window.scrollTo(0, 0);
  } catch (err) {
    showErr("mdError", err.message);
    window.scrollTo(0, 0);
  }
}

// ================================================================== the ประวัติซ่อมบำรุง tab (#machine-log)
function fillEventFilters() {
  const keepM = $("mlMachine").value, keepK = $("mlKind").value;
  $("mlMachine").replaceChildren(el("option", { value: "", text: "ทุกเครื่อง / พื้นที่" }),
    ...mc.machines.filter((m) => m.active !== false).map((m) => el("option", { value: m.id, text: m.name })));
  $("mlKind").replaceChildren(el("option", { value: "", text: "ทุกประเภทงาน" }), ...mc.opts.event_kinds.map((k) => el("option", { value: k, text: k })));
  $("mlMachine").value = keepM;
  $("mlKind").value = keepK;
}

function eventQuery(extra = {}) {
  // the branch picked in the head narrows the list -- unless one machine is picked, which says more
  const f = { q: $("mlQ").value.trim(), machine_id: $("mlMachine").value, branch: $("mlMachine").value ? "" : mcBranch(), kind: $("mlKind").value,
    date_from: $("mlFrom").value, date_to: $("mlTo").value, ...extra };
  const p = new URLSearchParams();
  for (const [k, v] of Object.entries(f)) if (v) p.set(k, v);
  return p.toString();
}

let eventsTimer = null;
const scheduleEvents = (delay = 250) => { clearTimeout(eventsTimer); eventsTimer = setTimeout(() => loadEvents(true), delay); };

async function loadEvents(reset) {
  const offset = reset ? 0 : mc.events.rows.length;
  try {
    const res = await api(`/api/machine-events?${eventQuery({ limit: mc.evLimit, offset })}`);
    mc.events = reset ? res : { ...res, rows: mc.events.rows.concat(res.rows) };
  } catch (err) {
    showErr("mlError", `โหลดประวัติซ่อมบำรุงไม่สำเร็จ: ${err.message}`);
    return;
  }
  fill($("mlSummary"), el("strong", { text: `พบ ${mc.events.total} รายการ${mc.events.stats.total_cost ? ` · ค่าใช้จ่ายรวม ${fmtMoney(mc.events.stats.total_cost)} ฿` : ""}` }));
  fill($("mlList"), ...(mc.events.rows.length ? mc.events.rows.map(eventRow) : [el("p", { class: "muted empty", text: "ยังไม่มีบันทึก — กด “+ บันทึกงาน”" })]));
  const left = mc.events.total - mc.events.rows.length;
  $("mlMore").hidden = left <= 0;
  $("mlMore").textContent = `แสดงเพิ่ม (อีก ${left} รายการ)`;
}

// a service visit: the planned jobs done on one machine that day, as ONE entry (owner, 29 Dec 2026) -- its date, the hour meter, who,
// and the jobs as tags. A click opens the whole visit to edit (machplan.js openVisit).
function visitRow(e) {
  const d = beDate(e.event_date).split(" ");
  const meta = [e.performed_by_all && e.performed_by_all.length ? `โดย ${e.performed_by_all.join(", ")}` : null, e.notes].filter(Boolean).join(" · ");
  return el("button", { class: "logrow done visit", type: "button", onclick: () => openVisit(e) },
    el("div", { class: "evdate" }, el("div", { class: "evday", text: d[0] }), el("div", { class: "evmon", text: `${d[1]} ${d[2]}` })),
    el("div", { class: "evmain" },
      el("div", { class: "evtitle" }, el("strong", { text: e.machine_name || "ทั่วไป" }),
        el("span", { class: "badge shop", text: `ซ่อมบำรุง ${e.jobs.length} งาน` }),
        el("span", { class: `vs-meter${e.hours_at === null || e.hours_at === undefined ? " none" : ""}`,
          text: e.hours_at === null || e.hours_at === undefined ? "ยังไม่ได้ใส่มิเตอร์" : `มิเตอร์ ${Number(e.hours_at).toLocaleString("en-US")} ชม.` }),
        e.branch ? el("span", { class: "muted small", text: e.branch }) : null),
      el("div", { class: "vs-jobs" }, ...e.jobs.map((j) => el("span", { class: "vs-job", text: j.summary }))),
      meta ? el("div", { class: "muted small", text: meta }) : null),
    el("div", { class: "evtotal", text: e.cost ? `${fmtMoney(e.cost)} ฿` : "–" }));
}

function eventRow(e) {
  if (e.visit) return visitRow(e);
  const d = beDate(e.event_date).split(" ");
  const where = e.machine_name || e.area || "ทั่วไป";
  const meta = [e.performed_by ? `โดย ${e.performed_by}` : null, e.vendor ? `ร้าน ${e.vendor}` : null, [e.brand, e.model].filter(Boolean).join(" ") || null, e.serial_number ? `S/N ${e.serial_number}` : null].filter(Boolean).join(" · ");
  return el("button", { class: "logrow done", type: "button", onclick: () => openEventDialog(e) },
    el("div", { class: "evdate" }, el("div", { class: "evday", text: d[0] }), el("div", { class: "evmon", text: `${d[1]} ${d[2]}` })),
    el("div", { class: "evmain" },
      el("div", { class: "evtitle" }, el("strong", { text: where }), e.equipment ? el("span", { class: "muted small", text: e.equipment }) : null,
        el("span", { class: "badge shop", text: e.kind }), e.branch ? el("span", { class: "muted small", text: e.branch }) : null),
      el("div", { class: "evsummary", text: e.summary }),
      e.reason ? el("div", { class: "muted small", text: `เหตุผล: ${e.reason}` }) : null,
      meta ? el("div", { class: "muted small", text: meta }) : null),
    el("div", { class: "evtotal", text: e.cost ? `${fmtMoney(e.cost)} ฿` : "–" }));
}

// ---- a report (form in a dialog)
const EVENT_DETAIL = [["brand", "ยี่ห้อ"], ["model", "รุ่น"], ["serial_number", "Serial Number"], ["vendor", "ร้าน / ผู้ขาย"], ["vendor_contact", "เบอร์ติดต่อ / ไลน์ร้าน"]];

function openEventDialog(e, defaults = {}) {
  mc.evTarget = e || null;
  mc.evDraft = e ? { ...e, machine_id: e.machine_id || "", cost: e.cost ?? "" }
    : { event_date: todayISO(), machine_id: "", branch: (state.branches || [])[0] || "", area: "", equipment: "", kind: "ซ่อม", summary: "", reason: "", brand: "", model: "",
        serial_number: "", vendor: "", vendor_contact: "", performed_by: "", cost: "", notes: "", job_key: "", hours_at: "", ...defaults };
  $("evdTitle").textContent = e ? "แก้ไขบันทึกซ่อมบำรุง" : "บันทึกงานซ่อมบำรุง";
  drawEventForm();
  showErr("evdError", "");
  $("evDialog").showModal();
}

function drawEventForm() {
  const d = mc.evDraft;
  const noMachine = !d.machine_id;
  const hasDetail = EVENT_DETAIL.some(([k]) => d[k]);
  // the equipment suggestions come from the parts index of the chosen machine
  const equipment = [...new Set(mc.parts.rows.filter((p) => !d.machine_id || p.machine_id === d.machine_id).map((p) => p.equipment).filter(Boolean))];
  fill($("evdBody"),
    el("div", { class: "mfields" },
      mfield(d, "event_date", "วันที่ทำ", { type: "date", caption: true }),
      mselect(d, "kind", "ประเภทงาน", mc.opts.event_kinds.map((k) => [k, k]), { blank: null }),
      mselect(d, "machine_id", "เครื่อง", mc.machines.filter((m) => m.active !== false || m.id === d.machine_id).map((m) => [m.id, m.name]),
        { blank: "— ไม่ใช่เครื่องใดเครื่องหนึ่ง (ระบุพื้นที่) —", wide: true, onChange: () => drawEventForm() }),
      noMachine ? mselect(d, "branch", "สาขา", (state.branches || []).map((b) => [b, b]), { blank: "— เลือกสาขา —" }) : null,
      noMachine ? mfield(d, "area", "พื้นที่ / ระบบ", { placeholder: "เช่น ระบบน้ำ, ตู้แพ็ค, โรงซอง" }) : null,
      mfield(d, "equipment", "อุปกรณ์", { list: "evEquipList", placeholder: "เช่น พัดลม, ปั๊มน้ำเย็น", wide: true }),
      mfield(d, "summary", "ทำอะไร", { placeholder: "เช่น เปลี่ยนสายพานพัดลม", wide: true, maxlength: 500 }),
      mfield(d, "reason", "สาเหตุ / เหตุผล", { wide: true, maxlength: 500 }),
      mechanicPick(d, "performed_by", "ผู้ทำ"), mfield(d, "cost", "ค่าใช้จ่าย (฿)", { type: "number" }),
      d.job_key ? mfield(d, "hours_at", "มิเตอร์ตอนทำ (ชม.) — ไม่บังคับ แต่ทำให้นับชั่วโมงแม่นขึ้น", { type: "number", wide: true }) : null),
    d.job_key ? el("p", { class: "muted small", text: `งานตามแผน: ${(typeof planJobName === "function" && planJobName(d.job_key)) || d.job_key} — บันทึกแล้วระบบนับรอบใหม่จากวันที่นี้` }) : null,
    el("details", { class: "mdetails", open: hasDetail }, el("summary", { text: "ถ้าเปลี่ยนอะไหล่: ยี่ห้อ รุ่น ร้าน" }),
      el("div", { class: "mfields" }, ...EVENT_DETAIL.map(([k, l]) => mfield(d, k, l, { wide: k === "vendor_contact" })))),
    el("div", { class: "mfields" }, mfield(d, "notes", "หมายเหตุ", { wide: true, maxlength: 500 })),
    el("datalist", { id: "evEquipList" }, ...equipment.map((n) => el("option", { value: n }))));
}

async function saveEvent() {
  const d = mc.evDraft;
  const body = { event_date: d.event_date, kind: d.kind || "ซ่อม", machine_id: d.machine_id || "", equipment: d.equipment, summary: d.summary, reason: d.reason,
    performed_by: d.performed_by, cost: d.cost, notes: d.notes };
  for (const [k] of EVENT_DETAIL) body[k] = d[k];
  if (d.job_key || (mc.evTarget && mc.evTarget.job_key)) body.job_key = d.job_key || "";
  if (d.hours_at !== "" && d.hours_at !== null && d.hours_at !== undefined) body.hours_at = d.hours_at;
  if (!d.machine_id) { body.branch = d.branch; body.area = d.area; }
  try {
    if (mc.evTarget) await api(`/api/machine-events/${mc.evTarget.id}`, jsonOpts("PATCH", body));
    else await api("/api/machine-events", jsonOpts("POST", body));
  } catch (err) {
    showErr("evdError", err.message);
    return;
  }
  $("evDialog").close();
  await refreshMachineryViews();
}

// ================================================================== init
function initMachinery() {
  initMachPlan();
  $("mpQ").addEventListener("input", () => scheduleParts());
  for (const id of ["mpLocation", "mpPart"]) $(id).addEventListener("change", () => scheduleParts(0));
  $("mpAdd").addEventListener("click", () => openPartDialog(null));
  $("mcAddMachine").addEventListener("click", () => goMachine("new"));
  $("pdCancel").addEventListener("click", () => $("partDialog").close());
  $("pdSave").addEventListener("click", savePart);
  $("pdDelete").addEventListener("click", deletePart);
  $("mdBack").addEventListener("click", () => {
    if (mc.editing && mc.dirty && !confirm("ยังไม่ได้บันทึก ออกจากหน้านี้ใช่ไหม?")) return;
    mc.editing = false;
    goHash(mcHomeHash());
  });
  $("mdPartAdd").addEventListener("click", () => openPartDialog(null, { location: mc.current.name, machine_id: mc.current.id }));
  $("mdEventAll").addEventListener("click", () => { $("mlMachine").value = mc.current.id; goHash("#machine-log"); });
  for (const id of ["mlQ"]) $(id).addEventListener("input", () => scheduleEvents());
  for (const id of ["mlMachine", "mlKind"]) $(id).addEventListener("change", () => scheduleEvents(0));
  bindDateField($("mlFrom"), $("mlFromCap"));
  bindDateField($("mlTo"), $("mlToCap"));
  $("mlFrom").addEventListener("change", () => scheduleEvents(0));
  $("mlTo").addEventListener("change", () => scheduleEvents(0));
  $("mlClear").addEventListener("click", () => { for (const id of ["mlQ", "mlMachine", "mlKind", "mlFrom", "mlTo"]) $(id).value = ""; $("mlFromCap").textContent = ""; $("mlToCap").textContent = ""; scheduleEvents(0); });
  $("mlMore").addEventListener("click", () => loadEvents(false));
  $("mlAdd").addEventListener("click", () => openEventDialog(null, $("mlMachine").value ? { machine_id: $("mlMachine").value } : {}));
  $("evdCancel").addEventListener("click", () => $("evDialog").close());
  $("evdSave").addEventListener("click", saveEvent);
}
