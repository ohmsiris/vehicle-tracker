"use strict";

// ยาง on the truck page (inside แผนซ่อมบำรุง, under its table and above the history): a chassis drawing seen from above, front at the top.
// Each wheel shows its tyre's age (green under 1 year, yellow 1-2 years, red older, grey dashed = nothing recorded); tap a wheel for the
// tyre on it (brand, size, since when, km used, price, shop) and the tyres it had before. "+ บันทึกเปลี่ยนยาง" puts new tyres on chosen
// wheels (it can start from a tyre bill already saved on the truck), "สลับยาง" moves tyres between wheels, "ขนาดยาง" edits the size /
// wheel count. Data: /api/vehicles/<id>/tyres (app/tyres.py). Loaded after plan.js, before app.js.

const ty = { v: null, d: null, sel: null, box: null, openChangeFor: null, scrollFor: null };
// the repair page's "เปลี่ยนยาง" (manual.js goTyreChange) leaves {id, until}: open บันทึกเปลี่ยนยาง when THAT truck's tyres load, within
// TY_GO_MS -- a load that never finishes (left mid-load, truck not found) must not pop the dialog open on some later visit
const TY_GO_MS = 30000;
const tyGoFor = (id) => !!(ty.openChangeFor && ty.openChangeFor.id === id && Date.now() < ty.openChangeFor.until);
function tyForgetGo() { ty.openChangeFor = null; ty.scrollFor = null; }
// leaving that truck's page (any other hash) drops the request
window.addEventListener("hashchange", () => {
  const h = decodeURIComponent(location.hash.replace(/^#/, ""));
  if (ty.openChangeFor && h !== `truck=${ty.openChangeFor.id}`) ty.openChangeFor = null;
  if (ty.scrollFor && h !== `truck=${ty.scrollFor}`) ty.scrollFor = null;
});
// the plan (plan.js) draws its table and chart ABOVE the tyres, often after them: keep the tyres in view while the change dialog that
// came from the repair page is open, and once more when it closes
function tyKeepInView(id) {
  if (ty.scrollFor && ty.scrollFor === id && tyreBox() && !tyreBox().hidden) tyreBox().scrollIntoView({ block: "start" });
}
// the section lives INSIDE the plan block (under its table), which re-draws itself: keep hold of the node so it can be moved, not lost
const tyreBox = () => ty.box || (ty.box = $("tkTyres"));
const TY_STATE = { ok: "ใหม่กว่า 1 ปี", warn: "1–2 ปี", old: "เกิน 2 ปี", unknown: "ไม่ทราบวันที่ใส่", none: "ยังไม่มีข้อมูล" };

async function renderTruckTyres(v, editing) {
  const box = tyreBox();
  if (!v || editing || !v.vehicle_id) { box.hidden = true; fill(box); return; }
  box.hidden = false;
  if (!ty.v || ty.v.vehicle_id !== v.vehicle_id) ty.sel = null;
  ty.v = v;
  fill(box, el("p", { class: "muted small", text: "กำลังโหลดข้อมูลยาง…" }));
  try {
    ty.d = await api(`/api/vehicles/${v.vehicle_id}/tyres`);
  } catch (err) {
    fill(box, el("p", { class: "error", text: `โหลดข้อมูลยางไม่สำเร็จ: ${err.message}` }));
    if (ty.openChangeFor && ty.openChangeFor.id === v.vehicle_id) tyForgetGo();
    return;
  }
  if (!tk.v || tk.v.vehicle_id !== v.vehicle_id || tk.editing) {       // the page moved on while this was loading
    if (ty.openChangeFor && ty.openChangeFor.id === v.vehicle_id) tyForgetGo();
    return;
  }
  drawTyres();
  if (tyGoFor(v.vehicle_id)) {                         // came from the repair page's "เปลี่ยนยาง" (manual.js goTyreChange): straight to the dialog
    ty.openChangeFor = null;
    ty.scrollFor = v.vehicle_id;
    tyKeepInView(v.vehicle_id);
    if (ty.d.ready !== false) {
      openTyreChange({});
      $("tyDialog").addEventListener("close", () => { tyKeepInView(v.vehicle_id); ty.scrollFor = null; }, { once: true });
    } else ty.scrollFor = null;
  } else if (ty.openChangeFor && Date.now() >= ty.openChangeFor.until) ty.openChangeFor = null;
}

const tyAge = (m) => (m == null ? "?" : m < 12 ? `${m} ด.` : `${Math.floor(m / 12)} ปี${m % 12 ? ` ${m % 12} ด.` : ""}`);
const tySpecText = (s) => {
  const size = s.front_size && s.rear_size && s.front_size === s.rear_size ? s.front_size : [s.front_size && `หน้า ${s.front_size}`, s.rear_size && `หลัง ${s.rear_size}`].filter(Boolean).join(" · ");
  return [size || "ยังไม่ได้ใส่ขนาดยาง", `${s.wheels} ล้อ`, s.radial ? "เรเดียล" : null, s.tubeless ? "ไม่มียางใน" : s.tubeless === false ? "มียางใน" : null].filter(Boolean).join(" · ");
};

function drawTyres() {
  const d = ty.d, v = ty.v;
  const btn = (text, onclick, cls = "") => el("button", { class: `btn small${cls ? ` ${cls}` : ""}`, type: "button", text, onclick });
  if (d.ready === false) {
    fill(tyreBox(), el("section", { class: "card tycard" }, el("h3", { text: "ยาง" }), el("p", { class: "muted small", text: "ยังใช้ส่วนยางไม่ได้ — ต้องรันไฟล์ schema_v36.sql ใน Supabase ก่อน" })));
    return;
  }
  const hasTyres = d.positions.some((w) => w.tyre);
  fill(tyreBox(), el("section", { class: "card tycard" },
    el("div", { class: "ty-head" },
      el("h3", { text: "ยาง" }),
      el("button", { class: "linkbtn small", type: "button", title: "แก้ขนาดยาง / จำนวนล้อ", text: tySpecText(d.spec), onclick: openTyreSpec }),
      el("span", { class: "grow" }),
      hasTyres ? btn("งานยาง (ย้าย / เปลี่ยน / ยางสำรอง)", openTyreJob) : null,
      btn("+ บันทึกเปลี่ยนยาง", () => openTyreChange({}), "primary")),
    el("div", { class: "ty-body" }, tyreChassis(d), tyrePanel(d, v)),
    el("div", { class: "ty-legend small muted" },
      ...["ok", "warn", "old", "none"].map((s) => el("span", {}, el("i", { class: `ty-key ${s}` }), ` ${TY_STATE[s]}`)), " · กดที่ล้อเพื่อดูรายละเอียด")));
}

// the chassis seen from above: front at the top; 6 wheels = dual rear, the front wheels in line with the OUTER rear ones
function tyreChassis(d) {
  const NS = "http://www.w3.org/2000/svg";
  const sv = (tag, attrs, text) => { const n = document.createElementNS(NS, tag); for (const [k, val] of Object.entries(attrs)) n.setAttribute(k, val); if (text != null) n.textContent = text; return n; };
  const ten = d.wheels === 10, six = d.wheels === 6 || ten;    // six = the rear wheels are pairs (6 and 10 wheels)
  const W = 26, H = 54, L = 70, R = 264, IN = 30;              // wheel size, x of the left / right outer wheels, inner wheel offset
  const FY = 52, MY = 196, RY = ten ? 276 : 214;                // y of the front / middle (10 wheels) / rear axle
  const x = { FL: L, FR: R, RL: L, RR: R, RLO: L, RRO: R, RLI: L + IN, RRI: R - IN, MLO: L, MRO: R, MLI: L + IN, MRI: R - IN };
  const svg = sv("svg", { viewBox: `0 0 360 ${ten ? 362 : 300}`, class: "ty-svg", role: "img", "aria-label": "ผังล้อรถ มองจากด้านบน หน้ารถอยู่ด้านบน" });
  svg.append(sv("text", { x: 180, y: 14, class: "ty-front" }, "หน้ารถ"));
  svg.append(sv("line", { x1: 180, y1: FY, x2: 180, y2: RY + 10, class: "ty-frame" }));
  svg.append(sv("line", { x1: L + W, y1: FY + H / 2, x2: R, y2: FY + H / 2, class: "ty-axle" }));
  for (const y of ten ? [MY, RY] : [RY]) {
    svg.append(sv("line", { x1: (six ? L + IN : L) + W, y1: y + H / 2, x2: six ? R - IN : R, y2: y + H / 2, class: "ty-axle" }));
    svg.append(sv("rect", { x: 160, y: y + 10, width: 40, height: 34, rx: 6, class: "ty-diff" }));
  }
  const inner = (p) => six && /^[MR][LR]I$/.test(p);
  for (const w of d.positions) {
    const px = x[w.position], py = w.axle === "front" ? FY : w.row === "mid" ? MY : RY;
    const g = sv("g", { class: `ty-wheel ${w.state}${ty.sel === w.position ? " on" : ""}`, tabindex: "0", role: "button", "aria-label": `${w.label}: ${w.tyre ? `${w.tyre.brand || ""} ${w.tyre.size || ""} ใส่มา ${tyAge(w.months)}` : "ยังไม่มีข้อมูล"}` });
    g.append(sv("rect", { x: px, y: py, width: W, height: H, rx: 6 }));
    const left = px < 180;
    const tx = inner(w.position) ? px + W / 2 : left ? px - 8 : px + W + 8;
    const ty_ = inner(w.position) ? py + H + 16 : py + H / 2 + 4;
    g.append(sv("text", { x: tx, y: ty_, class: "ty-age", "text-anchor": inner(w.position) ? "middle" : left ? "end" : "start" }, w.tyre ? tyAge(w.months) : "–"));
    const pick = () => { ty.sel = ty.sel === w.position ? null : w.position; drawTyres(); };
    g.addEventListener("click", pick);
    g.addEventListener("keydown", (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); pick(); } });
    svg.append(g);
  }
  return el("div", { class: "ty-draw" }, svg);
}

function tyrePanel(d, v) {
  const w = d.positions.find((x) => x.position === ty.sel);
  const kv = (k, val) => (val ? el("div", { class: "ty-kv" }, el("span", { class: "muted", text: k }), el("span", { text: val })) : null);
  if (!w) {
    const bills = d.bills || [];
    return el("div", { class: "ty-panel" },
      el("div", { class: "muted small", text: "กดที่ล้อเพื่อดูยางเส้นนั้น" }),
      bills.length ? el("div", { class: "ty-bills" },
        el("strong", { class: "small", text: "บิลยางที่ยังไม่ได้ใส่ตำแหน่ง" }),
        ...bills.map((b) => el("div", { class: "ty-bill small" },
          el("span", { text: `${beDate(b.date)} · ${b.description}${b.qty ? ` × ${b.qty}` : ""}${b.mileage ? ` · ไมล์ ${baht(b.mileage)}` : ""}` }),
          el("button", { class: "btn small", type: "button", text: "ใส่ตำแหน่ง", onclick: () => openTyreChange({ bill: b }) })))) : null,
      d.unknown.length ? el("div", { class: "ty-bills" },
        el("strong", { class: "small", text: `ยางที่ไม่ทราบว่าอยู่ล้อไหน (${d.unknown.length} เส้น)` }),
        ...d.unknown.map((t) => el("div", { class: "ty-bill small" },
          el("span", { text: [t.fitted_on ? beDate(t.fitted_on) : null, t.brand, t.size].filter(Boolean).join(" · ") || "ไม่มีรายละเอียด" }),
          tyrePlaceSelect(t, d)))) : null);
  }
  const t = w.tyre;
  return el("div", { class: "ty-panel" },
    el("div", { class: "ty-panel-head" }, el("strong", { text: w.label }), el("span", { class: `badge ty-badge ${w.state}`, text: TY_STATE[w.state] })),
    t ? el("div", { class: "ty-kvs small" },
      kv("ยี่ห้อ / ขนาด", [t.brand, t.size].filter(Boolean).join(" · ") || "–"),
      kv("ใส่เมื่อ", t.fitted_on ? `${beDate(t.fitted_on)} · ${tyAge(w.months)}` : "ไม่ทราบ"),
      kv("ไมล์ตอนใส่", t.fitted_km != null ? `${baht(t.fitted_km)} กม.` : ""),
      kv("ใช้ไปแล้ว", w.km_used != null ? `~${baht(w.km_used)} กม.` : ""),
      kv("ราคา / ร้าน", [t.price != null ? `${fmtMoney(t.price)} ฿/เส้น` : null, t.vendor].filter(Boolean).join(" · ")),
      kv("ที่มา", t.source === "spare" ? "ยางสำรองจากสต็อก" : ""),
      kv("หมายเหตุ", t.notes))
      : el("p", { class: "muted small", text: "ยังไม่มีข้อมูลยางล้อนี้" }),
    el("div", { class: "ty-actions" },
      el("button", { class: "btn small primary", type: "button", text: "เปลี่ยนยางล้อนี้", onclick: () => openTyreChange({ positions: [w.position] }) }),
      t ? el("button", { class: "btn small", type: "button", text: "แก้ไข", onclick: () => openTyreEdit(t) }) : null,
      t ? el("button", { class: "btn small danger", type: "button", text: "ลบ (บันทึกผิด)", title: "ยกเลิกยางเส้นนี้ที่บันทึกผิด", onclick: () => tyCancel(t) }) : null),
    w.history.length ? el("div", { class: "ty-hist small" }, el("strong", { text: "ยางเส้นก่อน ๆ" }),
      ...w.history.map((h) => el("div", { class: "muted", text: [`${h.fitted_on ? beDate(h.fitted_on) : "?"} → ${h.removed_on ? beDate(h.removed_on) : "?"}`, h.brand, h.size,
        h.fitted_km != null && h.removed_km != null ? `${baht(h.removed_km - h.fitted_km)} กม.` : null,
        h.removed_reason ? `ถอดเพราะ${TY_REASONS[h.removed_reason] || h.removed_reason}` : null, h.removed_to ? TY_DEST[h.removed_to] : null].filter(Boolean).join(" · ") }))) : null);
}

// ลบ (บันทึกผิด): take back a tyre entered by mistake (owner 18 Dec 2026) -- the server puts a store spare back in ยางสำรอง, puts the tyre
// the same job took off that wheel back on, and keeps a record of the cancel (tyre_log)
async function tyCancel(t) {
  const label = [t.brand, t.size, t.fitted_on ? `ใส่ ${beDate(t.fitted_on)}` : null].filter(Boolean).join(" · ");
  const lines = [`ลบยางเส้นนี้ที่บันทึกผิดใช่ไหม?`, label,
    t.source === "spare" ? "· ยางสำรองเส้นนี้จะกลับเข้าสต็อกยางสำรอง" : null,
    "· ถ้างานเดียวกันถอดยางเส้นเดิมของล้อนี้ออก ยางเส้นเดิมจะกลับขึ้นล้อ",
    "(ถ้าเปลี่ยนยางจริง ให้ใช้ “เปลี่ยนยางล้อนี้” หรือ “งานยาง”)"].filter(Boolean);
  if (!confirm(lines.join("\n"))) return false;
  if (!(await tyreCall(`/api/tyres/${t.id}`, { method: "DELETE" }))) return false;
  ty.sel = null;
  drawTyres();
  return true;
}

const TY_REASONS = { worn: "ดอกหมด", burst: "แตก / บวม", puncture: "ตะปู / ฉีก", age: "ครบอายุ", other: "อื่นๆ" };
const TY_DEST = { spare: "เก็บเป็นยางสำรอง", redo: "เก็บกระทะ รอใส่ยางใหม่", scrap: "ทิ้ง" };

// one tyre coming off: why, and where it goes (ช่างเอ๋ decides fix-and-keep or throw away)
function tyRemovalRow(t, label, store) {
  const cur = store[t.id] || (store[t.id] = { reason: "", to: "" });
  const reason = el("select", { "aria-label": "เปลี่ยนเพราะ" }, el("option", { value: "", text: "เปลี่ยนเพราะ…" }), ...Object.entries(TY_REASONS).map(([k, x]) => el("option", { value: k, text: x })));
  const to = el("select", { "aria-label": "ยางเดิมไปไหน" }, el("option", { value: "", text: "ยางเดิมไปไหน…" }), ...Object.entries(TY_DEST).map(([k, x]) => el("option", { value: k, text: x })));
  reason.value = cur.reason;
  to.value = cur.to;
  reason.onchange = () => { cur.reason = reason.value; };
  to.onchange = () => { cur.to = to.value; };
  return el("div", { class: "ty-removal" }, el("span", { class: "small", text: `${label}: ${[t.brand, t.size, t.fitted_on ? `ใส่ ${beDate(t.fitted_on)}` : null].filter(Boolean).join(" · ") || "ยางเดิม"}` }), reason, to);
}

// ---- "งานยาง": what really happens in one visit -- per wheel keep / move from another wheel / new / a spare from the store.
// Every tyre that ends up on no wheel must say why it came off and where it went, so nothing is overwritten.
function openTyreJob() {
  const d = ty.d, s = d.spec || {};
  const f = (s.front_size || "").toUpperCase(), r = (s.rear_size || "").toUpperCase();
  const isFront = (p) => p === "FL" || p === "FR";
  const fits = (size, p) => { const z = (size || "").toUpperCase(); return !(z && f && r && f !== r && ((isFront(p) && z === r) || (!isFront(p) && z === f))); };
  const byPos = Object.fromEntries(d.positions.map((w) => [w.position, w]));
  const removal = {};
  const rows = d.positions.map((w) => {
    const sel = el("select", { "aria-label": `${w.label}: ทำอะไร` },
      el("option", { value: "keep", text: w.tyre ? "คงเดิม" : "ว่าง (ไม่ใส่)" }),
      ...d.positions.filter((x) => x.position !== w.position && x.tyre && fits(x.tyre.size, w.position))
        .map((x) => el("option", { value: `move:${x.position}`, text: `ย้ายยางจาก${x.label}` })),
      el("option", { value: "new", text: "ยางใหม่" }), el("option", { value: "spare", text: "ยางสำรองจากสต็อก" }));
    const size = tyInput(isFront(w.position) ? s.front_size : s.rear_size || s.front_size, { placeholder: "ขนาด", list: "tySizeList" });
    const brand = tyInput("", { placeholder: "ยี่ห้อ", list: "tyBrandList" });
    const price = tyInput("", { inputmode: "decimal", placeholder: "ราคา/เส้น" });
    const extra = el("div", { class: "ty-job-extra", hidden: true }, size, brand, price);
    sel.onchange = () => { extra.hidden = !["new", "spare"].includes(sel.value); price.hidden = sel.value !== "new"; redraw(); };
    const now = w.tyre ? [w.tyre.brand, w.tyre.size, tyAge(w.months)].filter(Boolean).join(" · ") : "ว่าง";
    return { w, sel, size, brand, price, node: el("div", { class: "ty-job-row" }, el("strong", { class: "small", text: w.label }), el("span", { class: "muted small", text: now }), sel, extra) };
  });
  const removedBox = el("div", { class: "ty-removed" });
  const redraw = () => {
    const onWheels = new Set();
    for (const x of rows) {
      if (x.sel.value === "keep" && x.w.tyre) onWheels.add(x.w.tyre.id);
      if (x.sel.value.startsWith("move:")) onWheels.add(byPos[x.sel.value.slice(5)].tyre.id);
    }
    const off = d.positions.filter((w) => w.tyre && !onWheels.has(w.tyre.id));
    fill(removedBox, off.length ? el("div", { class: "muted small", text: "ยางที่ถอดออก — ต้องบอกว่าเปลี่ยนเพราะอะไร และไปไหน" }) : null,
      ...off.map((w) => tyRemovalRow(w.tyre, `ยางเดิม${w.label}`, removal)));
  };
  redraw();
  const date = tyInput(todayISO(), { type: "date" });
  const cap = el("div", { class: "datecap" });
  bindDateField(date, cap);
  const km = tyInput(d.km_now || "", { inputmode: "numeric", placeholder: "เลขไมล์" });
  const vendor = tyInput("", { placeholder: "ร้าน (ถ้าซื้อยางใหม่)", list: "tyVendorList" });
  const notes = tyInput("", { maxlength: "300" });
  tyreDialog("งานยาง", el("div", {},
    el("p", { class: "muted small", text: "เลือกว่าแต่ละล้อทำอะไร — เช่น รถ 6 ล้อ: ย้ายยางหน้าไปหลังใน แล้วใส่ยางใหม่ที่หน้า · อายุและไมล์ของยางติดไปกับเส้นนั้น" }),
    el("div", { class: "ty-job" }, ...rows.map((x) => x.node)), removedBox,
    el("div", { class: "ty-fields" }, tyField("วันที่ทำ", date, cap), tyField("เลขไมล์", km), tyField("ร้าน", vendor), tyField("หมายเหตุ", notes)), tyLists()),
    (err) => {
      const wheels = {};
      for (const x of rows) {
        const v = x.sel.value;
        if (v === "keep") continue;
        wheels[x.w.position] = v.startsWith("move:") ? { action: "move", from: v.slice(5) }
          : { action: v, size: x.size.value, brand: x.brand.value, price: v === "new" ? x.price.value : "" };
      }
      return tyreCall(`/api/vehicles/${ty.v.vehicle_id}/tyres/job`, jsonOpts("POST", { done_on: date.value, km: km.value, vendor: vendor.value, notes: notes.value, wheels, removed: removal }), err);
    }, "บันทึกงานยาง");
}

// a tyre whose wheel isn't known: pick the wheel straight from the list
function tyrePlaceSelect(t, d) {
  const free = d.positions.filter((w) => !w.tyre);
  const sel = el("select", { "aria-label": "เลือกล้อ" }, el("option", { value: "", text: "ใส่ที่ล้อ…" }), ...free.map((w) => el("option", { value: w.position, text: w.label })));
  sel.addEventListener("change", () => sel.value && tyreCall(`/api/tyres/${t.id}`, jsonOpts("PATCH", { position: sel.value })));
  return free.length ? sel : el("span", { class: "muted", text: "ทุกล้อมียางแล้ว" });
}

async function tyreCall(path, opts, errBox) {
  try {
    ty.d = await api(path, opts);
  } catch (err) {
    if (errBox) { errBox.hidden = false; errBox.textContent = err.message; } else alert(err.message);
    return false;
  }
  drawTyres();
  return true;
}

// ---- dialogs (built on demand; one <dialog> reused)
function tyreDialog(title, body, onSave, saveText = "บันทึก") {
  let dlg = $("tyDialog");
  if (!dlg) { dlg = el("dialog", { id: "tyDialog", class: "wide" }); document.body.append(dlg); }
  const err = el("p", { class: "error", hidden: true });
  const save = el("button", { class: "btn primary", type: "button", text: saveText });
  save.addEventListener("click", async () => { save.disabled = true; err.hidden = true; const ok = await onSave(err); save.disabled = false; if (ok) dlg.close(); });
  fill(dlg, el("h3", { text: title }), body, err,
    el("div", { class: "dialog-actions" }, el("span", { class: "grow" }), el("button", { class: "btn", type: "button", text: "ยกเลิก", onclick: () => dlg.close() }), save));
  dlg.showModal();
}

const tyField = (label, input, extra) => el("label", { class: "ty-field" }, el("span", { class: "muted small", text: label }), input, extra || null);
const tyInput = (value, attrs = {}) => { const i = el("input", { type: "text", autocomplete: "off", ...attrs }); i.value = value ?? ""; return i; };

// a pick list that still takes a new name (owner, 1 Dec 2026: "a dropdown might be better"): the known ones, then "+ พิมพ์เอง…" opens a
// text box -- the same pattern as plan.js plShopPick. `options` = values or [value, text]; a value given that is not in the list is added to it.
function tyChoice(value, options, { placeholder = "", label = "" } = {}) {
  const OWN = "__own", opts = [];
  const add = (o, first) => { const [v, t] = Array.isArray(o) ? o : [o, o]; if (v && !opts.some((x) => x[0] === v)) { if (first) opts.unshift([v, t]); else opts.push([v, t]); } };
  (options || []).forEach((o) => add(o));
  const sel = el("select", { "aria-label": label });
  const own = tyInput("", { placeholder, "aria-label": `${label} (พิมพ์เอง)`, hidden: true });
  const draw = () => {
    const keep = sel.value;
    fill(sel, el("option", { value: "", text: "— เลือก —" }), ...opts.map(([v, t]) => el("option", { value: v, text: t })), el("option", { value: OWN, text: "+ พิมพ์เอง…" }));
    sel.value = keep;
  };
  sel.addEventListener("change", () => { own.hidden = sel.value !== OWN; if (!own.hidden) { own.value = ""; own.focus(); } });
  const c = {
    node: el("div", { class: "ty-choice" }, sel, own), sel, own,
    get value() { return sel.value === OWN ? own.value.trim() : sel.value; },
    set value(v) { v = v == null ? "" : String(v).trim(); if (v && !opts.some((x) => x[0] === v)) { add(v, true); draw(); } sel.value = v; own.hidden = true; },
    listen(fn) { sel.addEventListener("change", fn); own.addEventListener("input", fn); },
  };
  draw();
  c.value = value;
  return c;
}

// the shops / brands / sizes the fleet already used (server: tyres.pick_lists), as <datalist>s for the plain text boxes of the other tyre dialogs
const tyChoices = () => ty.d.choices || { vendors: ["ช่างเอ๋"], brands: [], sizes: [] };
const tyLists = () => el("div", { hidden: true },
  el("datalist", { id: "tyVendorList" }, ...tyChoices().vendors.map((n) => el("option", { value: n }))),
  el("datalist", { id: "tyBrandList" }, ...tyChoices().brands.map((n) => el("option", { value: n }))),
  el("datalist", { id: "tySizeList" }, ...[ty.d.spec.front_size, ty.d.spec.rear_size, ...tyChoices().sizes].filter((x, i, a) => x && a.indexOf(x) === i).map((n) => el("option", { value: n }))));

const tyIsFront = (p) => p === "FL" || p === "FR";

function openTyreChange({ positions = [], bill = null }) {
  const d = ty.d, s = d.spec, ch = tyChoices();
  // from a bill: pre-tick the wheels its size fits (front pair / rear pair / all), highlighted yellow so it is clear the app chose them
  const hint = bill && !positions.length && typeof tpSuggest === "function" ? tpSuggest(d, bill.size || "", Number(bill.qty) || 1) : null;
  const suggested = new Set(hint ? hint.picks : []);
  if (suggested.size) positions = [...suggested];
  const picks = d.positions.map((w) => {
    const box = el("input", { type: "checkbox", value: w.position });
    box.checked = positions.includes(w.position);
    return el("label", { class: `check ty-pick${suggested.has(w.position) ? " ty-suggest" : ""}`, title: suggested.has(w.position) ? "ระบบเลือกให้จากขนาดยาง — แก้ได้" : "" },
      box, ` ${w.label}${w.tyre ? "" : " (ว่าง)"}`);
  });
  const boxes = picks.map((p) => p.querySelector("input"));
  const ticked = () => boxes.filter((b) => b.checked).map((b) => b.value);
  const removal = {};
  const removedBox = el("div", { class: "ty-removed" });
  const drawRemoved = () => {
    const off = d.positions.filter((w) => w.tyre && ticked().includes(w.position));
    fill(removedBox, off.length ? el("div", { class: "muted small", text: "ยางเดิมที่ถูกเปลี่ยน — ต้องบอกว่าเปลี่ยนเพราะอะไร และไปไหน" }) : null,
      ...off.map((w) => tyRemovalRow(w.tyre, `ยางเดิม${w.label}`, removal)));
  };
  boxes.forEach((b) => b.addEventListener("change", drawRemoved));
  const hintNote = hint && (hint.picks.length || hint.why)
    ? el("p", { class: `small ${hint.picks.length ? "ty-suggest-note" : "muted"}`, text: hint.picks.length ? `ระบบเลือกให้ (ไฮไลต์เหลือง): ${hint.why} — แก้ได้` : hint.why }) : null;
  const date = tyInput(bill ? bill.date : todayISO(), { type: "date" });
  const cap = el("div", { class: "datecap" });
  bindDateField(date, cap);

  // ---- size: each axle has its own box, filled from the truck's sizes (owner, 1 Dec 2026: "there's no way i can remember all of them").
  // Ticking front wheels shows the front size, rear wheels the rear size; front AND rear ticked (sizes differ) shows both, and each wheel is
  // saved with its own axle's size. A bill's size wins for the axle it fits (both, when it fits neither). Ticks never change what is in a box.
  const f = s.front_size || "", r = s.rear_size || "", twoSizes = !!(f && r && f !== r);
  const sizeList = [...(twoSizes ? [[f, `${f} (ยางหน้าของรถคันนี้)`], [r, `${r} (ยางหลังของรถคันนี้)`]] : f || r ? [[f || r, `${f || r} (ขนาดของรถคันนี้)`]] : []), ...ch.sizes];
  const billSize = bill && bill.size ? bill.size : "";
  const billAxle = billSize && twoSizes ? (billSize === f ? "front" : billSize === r ? "rear" : "") : "";
  const sizeF = tyChoice(billSize && billAxle !== "rear" ? billSize : f || r, sizeList, { placeholder: "เช่น 205/70R15", label: "ขนาดยางหน้า" });
  const sizeR = tyChoice(billSize && billAxle !== "front" ? billSize : r || f, sizeList, { placeholder: "เช่น 225/75R14", label: "ขนาดยางหลัง" });
  const sizeOf = (p) => (twoSizes && tyIsFront(p) ? sizeF : sizeR).value;      // one size for the whole truck: the one box (sizeR)
  const fieldF = tyField("ขนาดยางหน้า", sizeF.node), fieldR = tyField("ขนาดยางหลัง", sizeR.node);
  const drawSizes = () => {
    const t = ticked(), hasF = t.some(tyIsFront), hasR = t.some((p) => !tyIsFront(p));
    const both = twoSizes && hasF && hasR;
    fieldF.hidden = !(twoSizes && hasF);
    fieldR.hidden = twoSizes && hasF && !hasR;
    fieldF.firstChild.textContent = both ? "ขนาดยางหน้า" : "ขนาด";
    fieldR.firstChild.textContent = both ? "ขนาดยางหลัง" : "ขนาด";
  };

  const brand = tyChoice(bill ? bill.brand : "", ch.brands, { placeholder: "เช่น Michelin XCD2", label: "ยี่ห้อ / รุ่น" });
  const km = tyInput(bill ? bill.mileage : "", { inputmode: "numeric", placeholder: "เลขไมล์ตอนเปลี่ยน" });
  const price = tyInput(bill && bill.unit_cost ? Math.round(bill.unit_cost) : "", { inputmode: "decimal", placeholder: "ราคาต่อเส้น" });
  const vendor = tyChoice(bill ? bill.vendor : "", ch.vendors, { placeholder: "ชื่อร้าน", label: "ร้าน" });
  const notes = tyInput("", { maxlength: "300" });
  const billNote = bill ? el("p", { class: "muted small", text: `จากบิล ${beDate(bill.date)} · ${bill.description}${bill.qty ? ` × ${bill.qty} เส้น — เลือกล้อให้ครบ ${bill.qty} ล้อ` : ""}` }) : null;
  // a bill of N tyres: no more than N wheels can be ticked; fewer is fine when the rest go in "ยางในบิลที่ไม่รู้ว่าใส่ล้อไหน" (only shown for a bill)
  const need = bill && Number(bill.qty) > 0 ? Number(bill.qty) : 0;
  const unknown = need ? tyInput("", { inputmode: "numeric", placeholder: "0" }) : null;
  const unknownCount = () => (unknown ? Number(unknown.value) || 0 : 0);
  const counter = need ? el("span", { class: "muted small" }) : null;
  // a size that is one axle's cannot go on the other (same rule as the server: tyres.wrong_axle) -- said here, refused on saving
  const axleNote = el("p", { class: "warn-text small", hidden: true });
  const wrongAxle = (pos) => {
    const raw = sizeOf(pos), sz = tpSize(raw) || raw.replace(/\s+/g, "").toUpperCase();
    if (!sz || !twoSizes) return "";
    if (tyIsFront(pos) && sz === r.toUpperCase()) return `${sz} เป็นขนาดยางหลังของรถคันนี้ — ใส่ล้อหน้าไม่ได้`;
    if (!tyIsFront(pos) && sz === f.toUpperCase()) return `${sz} เป็นขนาดยางหน้าของรถคันนี้ — ใส่ล้อหลังไม่ได้`;
    return "";
  };
  const recount = () => {
    drawSizes();
    const why = ticked().map(wrongAxle).find(Boolean) || "";
    axleNote.hidden = !why;
    axleNote.textContent = why;
    const n = ticked().length, u = unknownCount();
    for (const b of boxes) b.disabled = !!(need && !b.checked && n + u >= need);
    if (!need) return;
    counter.textContent = `เลือกแล้ว ${n}${u ? ` + ไม่รู้ว่าล้อไหน ${u}` : ""} / ${need} เส้น${n + u < need ? ` — ขาดอีก ${need - n - u}` : " — ครบ"}`;
    counter.className = `small ${n + u === need ? "muted" : "warn-text"}`;
  };
  boxes.forEach((b) => b.addEventListener("change", recount));
  if (unknown) unknown.addEventListener("input", recount);
  sizeF.listen(recount);
  sizeR.listen(recount);
  recount();
  drawRemoved();
  tyreDialog("บันทึกเปลี่ยนยาง", el("div", {},
    billNote,
    el("div", { class: "muted small", text: "ล้อที่เปลี่ยน" }), el("div", { class: "ty-picks" }, ...picks), counter, axleNote, hintNote, removedBox,
    el("div", { class: "ty-fields" },
      tyField("วันที่เปลี่ยน", date, cap), tyField("เลขไมล์", km), fieldF, fieldR, tyField("ยี่ห้อ / รุ่น", brand.node),
      tyField("ราคาต่อเส้น (฿)", price), tyField("ร้าน", vendor.node),
      unknown ? tyField("ยางในบิลที่ไม่รู้ว่าใส่ล้อไหน (เส้น)", unknown,
        el("span", { class: "muted small", text: "ใช้เมื่อบิลมียางหลายเส้นแต่ไม่รู้ว่าเส้นไหนใส่ล้อไหน — เก็บไว้เป็น “ยางที่ไม่ทราบว่าอยู่ล้อไหน” แล้วค่อยใส่ล้อทีหลัง" })) : null,
      tyField("หมายเหตุ", notes))),
    (err) => {
      const t = ticked(), n = t.length + unknownCount();
      const say = (text) => { err.hidden = false; err.textContent = text; return false; };
      if (need && n !== need) return say(`บิลนี้มี ${need} เส้น — เลือกล้อ ${need} ล้อ (ถ้าไม่รู้ว่าล้อไหน ใส่จำนวนในช่อง “ยางในบิลที่ไม่รู้ว่าใส่ล้อไหน”)`);
      const why = t.map(wrongAxle).find(Boolean);
      if (why) return say(`${why} — เลือกขนาดใหม่ (ถ้าขนาดยางที่บันทึกไว้ของรถผิด แก้ได้ที่ “ขนาดยาง”)`);
      return tyreCall(`/api/vehicles/${ty.v.vehicle_id}/tyres`, jsonOpts("POST", {
        positions: t, unknown_count: unknownCount(), sizes: Object.fromEntries(t.map((p) => [p, sizeOf(p)])),
        size: unknownCount() ? billSize || sizeR.value : "",            // the tyres of unknown wheel (from a bill) take the bill's size
        fitted_on: date.value, fitted_km: km.value, brand: brand.value, price: price.value, vendor: vendor.value, notes: notes.value,
        event_id: bill ? bill.event_id : null, removed: removal,
      }), err);
    });
}

function openTyreRotate() {
  const d = ty.d;
  const s = d.spec || {}, f = (s.front_size || "").toUpperCase(), r = (s.rear_size || "").toUpperCase();
  const fits = (tyre, pos) => {               // same rule as the server: a size that is one axle's stays on that axle
    const sz = (tyre.size || "").toUpperCase(), front = pos === "FL" || pos === "FR";
    return !(sz && f && r && f !== r && ((front && sz === r) || (!front && sz === f)));
  };
  const rows = d.positions.filter((w) => w.tyre).map((w) => {
    const sel = el("select", { "aria-label": `${w.label} ไปล้อ` }, ...d.positions.filter((x) => fits(w.tyre, x.position))
      .map((x) => el("option", { value: x.position, text: x.position === w.position ? `${x.label} (อยู่ที่เดิม)` : x.label })));
    sel.value = w.position;
    return { w, sel, row: el("div", { class: "ty-rot" }, el("span", { text: `${w.label} · ${[w.tyre.brand, tyAge(w.months)].filter(Boolean).join(" · ")}` }), el("span", { class: "muted", text: "→" }), sel) };
  });
  tyreDialog("สลับยาง", el("div", {}, el("p", { class: "muted small", text: "เลือกว่ายางแต่ละเส้นย้ายไปล้อไหน — อายุและไมล์ของยางติดไปกับเส้นนั้น" }), ...rows.map((r) => r.row)),
    (err) => tyreCall(`/api/vehicles/${ty.v.vehicle_id}/tyres/rotate`, jsonOpts("POST", { moves: Object.fromEntries(rows.map((r) => [r.w.position, r.sel.value])) }), err));
}

function openTyreSpec() {
  const s = ty.d.spec;
  const front = tyInput(s.front_size, { placeholder: "เช่น 205/70R15" }), rear = tyInput(s.rear_size, { placeholder: "เช่น 225/75R14" });
  const wheels = el("select", {}, el("option", { value: "4", text: "4 ล้อ" }), el("option", { value: "6", text: "6 ล้อ (หลังคู่)" }),
    el("option", { value: "10", text: "10 ล้อ (หลังคู่ 2 เพลา)" }));
  wheels.value = String(s.wheels);
  const radial = el("input", { type: "checkbox", checked: !!s.radial }), tubeless = el("input", { type: "checkbox", checked: !!s.tubeless });
  const notes = tyInput(s.notes, { maxlength: "300" });
  // ยางสำรอง line of each axle: empty = the model's own (D-Max / Revo / NLR); set only when this truck's rims differ (#21's floating rear axle)
  const own = ty.d.model_fit || "";
  const frontFit = tyInput(s.front_fit, { placeholder: own || "เช่น D-Max", maxlength: "40" }), rearFit = tyInput(s.rear_fit, { placeholder: own || "เช่น D-Max", maxlength: "40" });
  tyreDialog("ขนาดยาง", el("div", {}, el("div", { class: "ty-fields" },
    tyField("ขนาดยางหน้า", front), tyField("ขนาดยางหลัง", rear), tyField("จำนวนล้อ", wheels), tyField("หมายเหตุ", notes),
    el("label", { class: "check" }, radial, " เรเดียล"), el("label", { class: "check" }, tubeless, " ไม่มียางใน (Tubeless)")),
    el("p", { class: "muted small", text: `ยางสำรองกลุ่มไหน — ว่าง = ${own || "ตามรุ่นรถ"} · ใส่ชื่อเองเฉพาะรถที่กระทะไม่เหมือนรุ่นเดียวกัน (เช่น “D-Max #21 เพลาลอย”)` }),
    el("div", { class: "ty-fields" }, tyField("ยางสำรองล้อหน้า", frontFit), tyField("ยางสำรองล้อหลัง", rearFit))),
    (err) => tyreCall(`/api/vehicles/${ty.v.vehicle_id}/tyre-spec`, jsonOpts("PUT", { front_size: front.value, rear_size: rear.value, wheels: wheels.value,
      radial: radial.checked, tubeless: tubeless.checked, notes: notes.value, front_fit: frontFit.value, rear_fit: rearFit.value }), err));
}

function openTyreEdit(t) {
  const date = tyInput(t.fitted_on, { type: "date" }), cap = el("div", { class: "datecap" });
  bindDateField(date, cap);
  const km = tyInput(t.fitted_km, { inputmode: "numeric" }), size = tyInput(t.size, { list: "tySizeList" }), brand = tyInput(t.brand, { list: "tyBrandList" });
  const price = tyInput(t.price, { inputmode: "decimal" }), vendor = tyInput(t.vendor, { list: "tyVendorList" }), notes = tyInput(t.notes, { maxlength: "300" });
  const del = el("button", { class: "btn small danger", type: "button", text: "ลบ (บันทึกผิด)", onclick: async () => { if (await tyCancel(t)) $("tyDialog").close(); } });
  tyreDialog("แก้ไขยาง", el("div", { class: "ty-fields" },
    tyField("วันที่ใส่", date, cap), tyField("เลขไมล์ตอนใส่", km), tyField("ขนาด", size), tyField("ยี่ห้อ / รุ่น", brand),
    tyField("ราคาต่อเส้น (฿)", price), tyField("ร้าน", vendor), tyField("หมายเหตุ", notes), el("div", {}, del), tyLists()),
    (err) => tyreCall(`/api/tyres/${t.id}`, jsonOpts("PATCH", { fitted_on: date.value, fitted_km: km.value, size: size.value, brand: brand.value,
      price: price.value, vendor: vendor.value, notes: notes.value }), err));
}
