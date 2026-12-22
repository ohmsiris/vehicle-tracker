"use strict";

// ตั้งค่า (#settings): the things that used to be written in the code, changed here instead.
//   * the repair shops: the name, the words that mean it on a bill, who to call
//   * the suppliers (ร้านค้า / ผู้ขาย) the factory buys parts from: the same card, kind "supplier" (static/buy.js reads them)
// One shop is one place: a dealership with several departments (ศูนย์บริการ, ศูนย์ซ่อมสีและตัวถัง) is a single shop whose
// departments are its contacts. The bills keep the department as written; the log, the board and the dashboard see one shop.
// Data: /api/settings/shops (app/shops.py). More settings can be added here later. Loaded BEFORE app.js.

const st = { data: null };

async function openAppSettings() {
  showView("settings");
  showErr("stError", "");
  await loadAppSettings();
}

async function loadAppSettings() {
  try {
    st.data = await api("/api/settings/shops");
  } catch (err) {
    showErr("stError", `โหลดตั้งค่าไม่สำเร็จ: ${err.message}`);
    return;
  }
  $("stNeedsV15").hidden = st.data.ready !== false;
  renderAppSettings();
}

function renderAppSettings() {
  const kind = (s) => s.kind || "repair";
  fill($("stShops"), shopTester(), ...st.data.shops.filter((s) => kind(s) === "repair").map(shopCard), newShopCard("repair"));
  fill($("stSuppliers"), ...st.data.shops.filter((s) => kind(s) === "supplier").map(shopCard), newShopCard("supplier"));
  if (!$("stGps").firstChild) fill($("stGps"), gpsCard());
  if ($("stLine") && !$("stLine").firstChild) loadLinePeople();
  if ($("stLineMedia") && !$("stLineMedia").firstChild) loadLineMedia();
  if ($("stAmrPull") && !$("stAmrPull").firstChild) loadAmrPull();
}

// มิเตอร์ไฟ AMR (owner only, 21 Dec 2026): the 15-minute readings are fetched from PEA's AMR site once a day from 06:00
// (app/amr_pull.py). The logins are Railway variables, never shown here. One off switch; ดึงตอนนี้ reads every meter again.
async function loadAmrPull() {
  const box = $("stAmrPull");
  let r;
  try { r = await api("/api/electricity/amr-pull"); } catch (err) { fill(box, el("p", { class: "muted small", text: err.message })); return; }
  if (!r.ready) { fill(box, el("p", { class: "error", text: r.message || "ยังใช้ไม่ได้" })); return; }
  const on = el("input", { type: "checkbox", checked: !!r.on });
  const said = el("span", { class: "muted small" });
  on.addEventListener("change", async () => {
    on.disabled = true;
    try { await api("/api/electricity/amr-pull", jsonOpts("PUT", { on: on.checked })); said.textContent = "บันทึกแล้ว"; }
    catch (err) { said.textContent = err.message; on.checked = !on.checked; }
    on.disabled = false;
  });
  const now = el("button", { class: "btn small", type: "button", text: "ดึงตอนนี้", disabled: !r.logins });
  now.addEventListener("click", async () => {
    now.disabled = true;
    try { const t = await api("/api/electricity/amr-pull/run", jsonOpts("POST", {})); now.textContent = t.started ? "เริ่มแล้ว — กลับมาดูอีกครั้งใน 2-3 นาที" : "กำลังดึงอยู่"; }
    catch (err) { now.textContent = err.message; now.disabled = false; }
  });
  const when = (at) => `${at.slice(8, 10)}/${at.slice(5, 7)}/${at.slice(0, 4)} ${at.slice(11, 16)} น.`;
  const lines = [];
  if (!r.logins) {
    lines.push(el("li", { class: "error", text: "ยังไม่ได้ใส่รหัส AMR ใน Railway: AMR_USER_1 / AMR_PASS_1, AMR_USER_2 / AMR_PASS_2, AMR_USER_3 / AMR_PASS_3 (มิเตอร์ละชุด)" }));
    if (r.reach) lines.push(el("li", { class: r.reach.ok ? "" : "error", text: r.reach.ok ? `เซิร์ฟเวอร์เปิดเว็บ AMR ได้ (ตรวจ ${when(r.reach.at)})` : `เซิร์ฟเวอร์เปิดเว็บ AMR ไม่ได้ (ตรวจ ${when(r.reach.at)})` }));
  }
  for (const m of (r.last && r.last.meters) || []) {
    const name = `${m.ca ? m.ca.slice(-3) : "รหัสชุดที่ " + m.n}${m.branch ? " " + m.branch : ""}`;
    if (!m.ok) { lines.push(el("li", { class: "error", text: `${name} — ไม่สำเร็จ: ${m.error || ""}` })); continue; }
    const t = m.through ? `ข้อมูลถึง ${m.through.slice(8, 10)}/${m.through.slice(5, 7)}/${m.through.slice(0, 4)} ${m.through.slice(11, 16)} น.` : "ยังไม่มีข้อมูลใหม่";
    lines.push(el("li", { text: `${name} — ${t} · อ่าน ${m.months.length} เดือน` }));
  }
  for (const g of r.gaps || []) lines.push(el("li", { class: "error", text: `${g.ca.slice(-3)} เดือน ${g.month.slice(5, 7)}/${g.month.slice(0, 4)} ขาด ${g.missing.toLocaleString()} ช่วง (เว็บ AMR ก็ไม่มี)` }));
  const last = r.running ? "กำลังดึงอยู่" : !r.last ? "ยังไม่เคยดึง" : `ดึงล่าสุด ${when(r.last.at)}${r.last.ok ? "" : " — ยังไม่ครบ"}`;
  fill(box, el("section", { class: "card stshop" },
    el("div", { class: "strow head" }, el("label", { class: "inline" }, on, `ดึงข้อมูลมิเตอร์ราย 15 นาทีจากเว็บ AMR ของ กฟภ. (วันละครั้ง หลัง ${r.run_hour}:00 น.)`), said),
    el("ul", { class: "small" }, ...lines),
    el("div", { class: "pl-set-actions" }, el("span", { class: "muted small", text: last }), now)));
}

// รูปและวิดีโอในกลุ่ม LINE (owner only, 18 Dec 2026): files older than 7 days are cleaned up once a day from 10:00 (app/line_media.py).
// Still kept: every photo / video of a cleaning record รอตรวจ and of its day; checked cleaning photos are kept smaller. One off switch.
async function loadLineMedia() {
  const box = $("stLineMedia");
  let r;
  try { r = await api("/api/line/media-cleanup"); } catch (err) { fill(box, el("p", { class: "muted small", text: err.message })); return; }
  if (!r.ready) { fill(box, el("p", { class: "error", text: r.message || "ยังใช้ไม่ได้" })); return; }
  const on = el("input", { type: "checkbox", checked: !!r.on });
  const said = el("span", { class: "muted small" });
  on.addEventListener("change", async () => {
    on.disabled = true;
    try { await api("/api/line/media-cleanup", jsonOpts("PUT", { on: on.checked })); said.textContent = "บันทึกแล้ว"; }
    catch (err) { said.textContent = err.message; on.checked = !on.checked; }
    on.disabled = false;
  });
  const now = el("button", { class: "btn small", type: "button", text: "ล้างตอนนี้" });
  now.addEventListener("click", async () => {
    now.disabled = true;
    try { const t = await api("/api/line/media-cleanup/run", jsonOpts("POST", {})); now.textContent = t.started ? "เริ่มแล้ว — กลับมาดูอีกครั้งภายหลัง" : "กำลังล้างอยู่"; }
    catch (err) { now.textContent = err.message; now.disabled = false; }
  });
  fill(box, el("section", { class: "card stshop" },
    el("div", { class: "strow head" }, el("label", { class: "inline" }, on, `ลบรูปและวิดีโอที่เก่ากว่า ${r.keep_days} วัน (วันละครั้ง หลัง ${r.run_hour}:00 น.)`), said),
    el("ul", { class: "small" },
      el("li", { text: "ข้อความ เวลา และชื่อคนโพสต์ไม่ถูกลบ ลบเฉพาะไฟล์" }),
      el("li", { text: "ไม่ลบ: รูปและวิดีโอของงานทำความสะอาดที่ยังรอตรวจ และทุกรูปของวันนั้น จนกว่าจะตรวจเสร็จ" }),
      el("li", { text: "รูปงานทำความสะอาดที่ตรวจแล้ว เก็บเป็นรูปขนาดเล็ก" })),
    el("div", { class: "pl-set-actions" }, el("span", { class: "muted small", text: lineMediaLast(r.last, r.running) }), now)));
}

function lineMediaLast(x, running) {
  if (running) return "กำลังล้างอยู่";
  if (!x) return "ยังไม่เคยล้าง";
  const when = `${x.at.slice(8, 10)}/${x.at.slice(5, 7)}/${x.at.slice(0, 4)} ${x.at.slice(11, 16)} น.`;
  if (x.failed) return `ล้างล่าสุด ${when} — ไม่สำเร็จ: ${x.failed}`;
  const mb = (n) => (n / 1048576).toFixed(1);
  return `ล้างล่าสุด ${when} — ลบ ${x.removed} ไฟล์ · ย่อรูปงานที่ตรวจแล้ว ${x.made_small} รูป (${mb(x.bytes_before)} → ${mb(x.bytes_after)} MB)`
    + ` · เก็บไว้เพราะรอตรวจ ${x.kept_waiting} ไฟล์${x.errors ? ` · ผิดพลาด ${x.errors} ครั้ง` : ""}`;
}

// ชื่อใน LINE กลุ่มหัวหน้ากะ (owner only, 3 Dec 2026): who each poster is, so the timetable can read the shift of a day from WHEN they
// posted (app/line_shift.py). "นับเป็นกะ" off = their posts are never shift evidence (the owner's own accounts, the office clerk).
// The posters nobody has named yet come first. /api/line/people.
async function loadLinePeople() {
  const box = $("stLine");
  fill(box, el("p", { class: "muted small", text: "กำลังโหลด…" }));
  let r;
  try { r = await api("/api/line/people"); } catch (err) { fill(box, el("p", { class: "muted small", text: err.message })); return; }
  if (!r.ready) { fill(box, el("p", { class: "error", text: r.message || "ยังใช้ไม่ได้" })); return; }
  const fresh = r.people.filter((x) => !x.mapped);
  fill(box, el("section", { class: "card stshop" },
    el("div", { class: "muted small", text: "ใช้เฉพาะเวลาที่โพสต์ (ไม่อ่านข้อความ) เพื่อดูว่าวันนั้นทำกะไหน — ข้อมูลประกอบเท่านั้น ไม่เปลี่ยนค่าแรง" }),
    fresh.length ? el("p", { class: "small", text: `ยังไม่ได้ระบุ ${fresh.length} คน — เลือกพนักงาน หรือปล่อยว่างถ้าไม่ใช่คนทำกะ แล้วกดบันทึก` }) : null,
    el("table", { class: "stline-table" }, el("tbody", {}, ...r.people.map((x) => linePersonRow(x, r.employees))))));
}

function linePersonRow(x, emps) {
  const pick = el("select", { "aria-label": `พนักงานของ ${x.line_name || x.user_id}` },
    el("option", { value: "", text: "— ไม่ใช่พนักงานที่ทำกะ —" }),
    ...emps.map((e) => el("option", { value: e.id, text: e.label, selected: e.id === x.employee_id ? "" : null })));
  if (x.employee_id && !emps.some((e) => e.id === x.employee_id)) pick.append(el("option", { value: x.employee_id, text: x.employee || "พนักงานที่ลาออก", selected: "" }));
  const counts = el("input", { type: "checkbox", checked: x.mapped ? (x.counts ? "" : null) : "" });
  const note = el("input", { type: "text", maxlength: "200", value: x.note || "", placeholder: "หมายเหตุ", "aria-label": "หมายเหตุ" });
  const said = el("span", { class: "muted small" });
  const save = el("button", { class: "btn small primary", type: "button", text: "บันทึก" });
  save.addEventListener("click", async () => {
    save.disabled = true;
    try {
      await api("/api/line/people", jsonOpts("PUT", { user_id: x.user_id, employee_id: pick.value || null, counts: counts.checked && !!pick.value,
        note: note.value, display_name: x.line_name }));
      said.textContent = "บันทึกแล้ว";
      x.mapped = true;
    } catch (err) { said.textContent = err.message; }
    save.disabled = false;
  });
  const last = x.last ? ` · ล่าสุด ${String(x.last).slice(8, 10)}/${String(x.last).slice(5, 7)}/${String(x.last).slice(0, 4)}` : "";
  return el("tr", { class: x.mapped ? "" : "stline-new" },
    el("td", {}, el("strong", { text: x.line_name || "(ไม่มีชื่อ)" }), el("div", { class: "muted small", text: `โพสต์ในกลุ่ม ${x.group_posts}${last}${x.mapped ? "" : " · ยังไม่ได้ระบุ"}` })),
    el("td", {}, pick), el("td", {}, el("label", { class: "inline small" }, counts, "นับเป็นกะ")), el("td", {}, note), el("td", {}, save, " ", said));
}

// A box that has sent nothing for more than 3 days (app/cartrack.py SILENT_DAYS): unplugged or dead -- its km is not counted.
function silentLine(trucks) {
  const cut = new Date(Date.now() - 3 * 86400000).toISOString().slice(0, 10);
  const dmy = (s) => `${s.slice(8, 10)}/${s.slice(5, 7)}/${s.slice(0, 4)}`;
  const quiet = trucks.filter((x) => x.seen && String(x.seen).slice(0, 10) < cut);
  const off = quiet.filter((x) => x.box_off), dead = quiet.filter((x) => !x.box_off);
  if (!quiet.length) return null;
  return el("div", {},
    dead.length ? el("div", { class: "error" }, `กล่อง GPS ไม่ส่งข้อมูลเกิน 3 วัน ${dead.length} คัน (ไม่นับระยะทาง ให้ตรวจกล่อง): `,
      dead.map((x) => `#${x.truck} ${x.branch || ""} ล่าสุด ${dmy(String(x.seen))}`).join(", ")) : null,
    off.length ? el("div", { class: "muted" }, off.map((x) => `#${x.truck} ${x.branch || ""}: ${x.box_off}`).join(" · ")) : null);
}

// The box check (app/cartrack.py box_checks): the last 7 nights of every GPS truck from what the nightly reading stored -- km and
// engine hours a day, km per engine hour; a night the engine ran with no km (count stuck, or standing with the engine on) in red.
// Shown when the card opens: Cartrack is not asked.
function gpsChecks(box) {
  const dm = (s) => `${s.slice(8, 10)}/${s.slice(5, 7)}`;
  const num = (v, d = 0) => (v == null ? "-" : Number(v).toLocaleString(undefined, { maximumFractionDigits: d }));
  api("/api/cartrack/box-checks").then((r) => {
    if (!r.ready || !(r.trucks || []).length) { fill(box, null); return; }
    const lim = r.limits || {};
    const note = (t) => {
      const bits = [];
      if (t.box_off) bits.push(el("span", { class: "muted", text: t.box_off }));
      else if (t.silent) bits.push(el("span", { class: "error", text: `กล่องเงียบตั้งแต่ ${dm(t.silent)}` }));
      if (t.stuck.length) bits.push(el("span", { class: "error", text: `เครื่องติดแต่ไมล์ไม่ขยับ: ${t.stuck.map((n) => `${dm(n.day)} ${n.engine_h} ชม.`).join(", ")}` }));
      if (t.no_clock.length) bits.push(el("span", { class: "error", text: `ไมล์ขยับแต่ชั่วโมงเครื่องไม่เดิน: ${t.no_clock.map((n) => `${dm(n.day)} ${num(n.km)} กม.`).join(", ")}` }));
      if (t.long && t.long.length) bits.push(el("span", { class: "stgps-warn", text: `วิ่งไกลกว่าปกติ (~${num(t.usual_km)} กม.): ${t.long.map((n) => `${dm(n.day)} ${num(n.km)} กม.`).join(", ")}` }));
      if (t.idle) bits.push(el("span", { class: "stgps-warn", text: "เครื่องติดนาน วิ่งน้อย — จอดติดเครื่อง?" }));
      return bits.length ? bits.reduce((acc, b, i) => (i ? [...acc, " · ", b] : [b]), []) : [];
    };
    fill(box, el("div", { class: "small" },
      el("strong", { text: `ตรวจกล่อง GPS ${r.nights} คืนล่าสุด` }),
      el("span", { class: "muted", text: ` — เครื่องติด ${lim.stuck_h} ชม.ขึ้นไปแต่ไมล์ไม่ขยับ = กล่องนับไมล์ค้าง หรือรถจอดติดเครื่อง · ต่ำกว่า ${lim.idle_kmh} กม.ต่อชั่วโมงเครื่อง และเครื่องติด ${lim.idle_h} ชม./วันขึ้นไป = จอดติดเครื่องมาก · วันไหนวิ่งเกิน ${lim.long_factor} เท่าของปกติ (และเกิน ${lim.long_km} กม.) = วิ่งไกลกว่าปกติ` }),
      el("table", { class: "stgps-table" },
        el("thead", {}, el("tr", {}, ...["รถ", "คืน", "กม./วัน", "ปกติ กม./วัน", "ชม.เครื่อง/วัน", "กม./ชม.เครื่อง", ""].map((h) => el("th", { text: h })))),
        el("tbody", {}, ...r.trucks.map((t) => el("tr", {},
          el("td", { text: `#${t.truck} ${t.branch || ""}` }), el("td", { class: "r", text: String(t.nights) }),
          el("td", { class: "r", text: num(t.km_day) }), el("td", { class: "r", text: num(t.usual_km) }), el("td", { class: "r", text: num(t.engine_h_day, 1) }),
          el("td", { class: "r", text: num(t.km_per_h, 1) }), el("td", {}, ...note(t))))))));
  }).catch((err) => fill(box, el("span", { class: "error small", text: err.message })));
}

// เส้นทางรถ (owner, 7 Dec 2026): how many days of trips and tracks are kept (saved every night, and Cartrack's history fetched back
// as far as it goes), and the way to the page. /api/gps/status; a server that has no such route yet (404) shows nothing.
function gpsStoreLine(box) {
  const dmy = (s) => (s ? `${s.slice(8, 10)}/${s.slice(5, 7)}/${s.slice(0, 4)}` : "-");
  api("/api/gps/status").then((r) => {
    const bf = r.backfill || {};
    const kept = !r.ready ? "ประวัติเส้นทาง: ยังไม่มีที่เก็บ (ตารางในฐานข้อมูลยังไม่ได้สร้าง)"
      : r.days_stored ? `ประวัติเส้นทาง: เก็บแล้ว ${r.days_stored} วัน (${dmy(r.first_day)} – ${dmy(r.last_day)})`
        : "ประวัติเส้นทาง: ยังไม่มีวันที่เก็บไว้";
    const back = bf.running ? `กำลังดึงย้อนหลังจาก Cartrack${bf.oldest_tried ? ` ถึง ${dmy(bf.oldest_tried)}` : ""}`
      : bf.done ? `ดึงย้อนหลังครบแล้ว${bf.oldest_tried ? ` (ถึง ${dmy(bf.oldest_tried)})` : ""}${bf.reason ? ` — ${bf.reason}` : ""}`
        : bf.reason ? `ดึงย้อนหลังหยุดอยู่: ${bf.reason}` : "";
    fill(box, el("span", { text: `${kept}${back ? ` · ${back}` : ""} · ` }), el("a", { href: "#gps", text: "ดูเส้นทางรถ" }));
  }).catch((err) => fill(box, err.status === 404 ? null : el("span", { text: `ประวัติเส้นทาง: ${err.message}` })));
}

// Which map the GPS page draws on (owner, 07/12/2026): Google Maps once GOOGLE_MAPS_KEY is in the server's settings, else
// OpenStreetMap. Only whether there is a key is shown, never the key. /api/gps/map-config; a server without the route shows nothing.
function gpsMapLine(box) {
  api("/api/gps/map-config")
    .then((r) => { box.textContent = r && r.google_key ? "แผนที่: Google Maps" : "แผนที่: OpenStreetMap (ยังไม่ได้ใส่ GOOGLE_MAPS_KEY ใน Railway)"; })
    .catch(() => box.remove());
}

// GPS Universe (owner, 22 Dec 2026): the trial trucks whose positions the app collects itself every minute (app/universe.py) --
// which trucks, each one's latest report, since when points are kept, and what the collector last tripped on. /api/universe/status
// reads the database only; a server without the route (404) or with no Universe login set shows nothing.
function universeLine(box) {
  const dmy = (s) => `${s.slice(8, 10)}/${s.slice(5, 7)}/${s.slice(0, 4)}`;
  const hm = (s) => s.slice(11, 16);
  api("/api/universe/status").then((r) => {
    if (!r.configured) { box.remove(); return; }
    if (!r.ready) { box.textContent = "GPS Universe: ยังไม่มีที่เก็บ (ต้องรัน schema_v133.sql)"; return; }
    const today = new Date(Date.now() + 7 * 3600000).toISOString().slice(0, 10);
    const trucks = (r.trucks || []).map((t) => `#${t.truck || "-"} ${t.gps_ts ? (t.gps_ts.slice(0, 10) === today ? hm(t.gps_ts) : dmy(t.gps_ts)) : "ยังไม่มีรายงาน"}`).join(" · ");
    fill(box,
      el("span", { text: `GPS Universe: เก็บตำแหน่งเองทุก 1 นาที ${(r.trucks || []).length} คัน` }),
      trucks ? el("span", { text: ` (รายงานล่าสุด ${trucks})` }) : null,
      r.first_point ? el("span", { text: ` · เก็บตั้งแต่ ${dmy(r.first_point)}` }) : null,
      // Universe's own history, asked at every start and every night to fill what the collector missed (schema_v136)
      (r.trucks || []).some((t) => t.history_at) ? el("span", { text: ` · ประวัติจาก Universe: ${(r.trucks || []).some((t) => t.history_rows) ? "ใช้ได้" : "ยังว่าง"}` }) : null,
      r.resting ? el("span", { class: "error", text: " · Universe ไม่รับการเข้าสู่ระบบ พักการถาม 30 นาที" }) : null,
      r.error ? el("span", { class: "error", text: ` · ${r.error}` }) : null);
  }).catch((err) => { if (err.status === 404) box.remove(); else box.textContent = `GPS Universe: ${err.message}`; });
}

// GPS รถ (Cartrack), step one: is the key in the server's settings working, and which of Cartrack's vehicles are trucks here?
// The key itself is never typed or shown here: it lives in the server's settings (CARTRACK_USER, CARTRACK_API_KEY). The owner's
// Cartrack user sees every branch of HQ, so the other vehicles are only counted. /api/cartrack/check (app/cartrack.py), owner only.
function gpsCard() {
  const out = el("div", { class: "small stgps-out" });
  const btn = el("button", { class: "btn small primary", type: "button", text: "ตรวจการเชื่อมต่อ" });
  const plates = (list) => list.map((x) => (x.truck ? `#${x.truck} ` : "") + (x.plate || "-")).join(", ");
  btn.addEventListener("click", async () => {
    btn.disabled = true;
    fill(out, el("span", { class: "muted", text: "กำลังถาม Cartrack…" }));
    try {
      const r = await api("/api/cartrack/check");
      const by = Object.entries(r.matched_by_branch || {}).map(([b, n]) => `${b} ${n} คัน`).join(" · ");
      const n = r.nightly || {};
      const night = !n.ready ? "ยังบันทึกเลขไมล์ GPS ไม่ได้ (ต้องรัน schema_v97.sql)"
        : n.last_day ? `บันทึกเลขไมล์ GPS ทุกคืน ${n.at} น. — ล่าสุด ${n.last_day.slice(8, 10)}/${n.last_day.slice(5, 7)}/${n.last_day.slice(0, 4)} ${n.trucks} คัน · ระยะทาง 7 วันล่าสุด ${n.km_rows_7d} รายการ (ใช้ในแผนซ่อมบำรุง)`
        : `บันทึกเลขไมล์ GPS ทุกคืน ${n.at} น. — ยังไม่มีบันทึก (คืนแรกเริ่มนับ คืนถัดไปได้ระยะทางวันแรก)`;
      const now = el("button", { class: "btn small", type: "button", text: "บันทึกเลขไมล์ตอนนี้" });
      now.addEventListener("click", async () => {
        now.disabled = true;
        try {
          const t = await api("/api/cartrack/reading", jsonOpts("POST", {}));
          now.textContent = `บันทึกแล้ว ${t.trucks} คัน` + (t.km_rows ? ` · ระยะทาง ${t.km_rows} คัน รวม ${t.km.toLocaleString()} กม.` : "");
        } catch (err) { now.textContent = err.message; now.disabled = false; }
      });
      fill(out,
        el("div", { class: "pl-set-actions" }, el("span", { class: "muted", text: night }), n.ready ? now : null),
        el("div", {}, el("strong", { text: "เชื่อมต่อได้" }), ` — Cartrack มีรถ ${r.vehicles} คัน ตรงกับรถในระบบ ${r.matched} คัน`, by ? ` (${by})` : ""),
        silentLine(r.trucks || []),
        r.not_here_count ? el("details", { open: (r.not_here || []).some((x) => x.guess) ? "" : null },
          el("summary", { text: `รถใน Cartrack ที่ไม่ตรงกับรถในระบบ ${r.not_here_count} คัน — ไม่นำมาใช้` + ((r.not_here || []).some((x) => x.guess) ? " (บางคันอาจเป็นรถเรา)" : "") }),
          el("div", { class: "muted", text: "ถ้าเป็นรถเรา ให้แก้ทะเบียนใน Cartrack หรือในหน้ารถให้ตรงกัน (ตัวอักษร + เลข) แล้วกดตรวจใหม่" }),
          el("table", { class: "stgps-table" }, el("tbody", {}, ...(r.not_here || []).map((x) => el("tr", {},
            el("td", { text: x.plate || "-" }), el("td", { class: "muted", text: x.name || "" }),
            el("td", {}, x.guess ? el("strong", { text: `อาจเป็น #${x.guess.truck} ${x.guess.plate} (${x.guess.branch || "-"})` }) : "")))))) : null,
        r.no_gps_count ? el("div", {}, `รถในระบบที่ยังไม่เจอใน Cartrack ${r.no_gps_count} คัน: `, el("span", { class: "muted", text: plates(r.no_gps) })) : null,
        el("details", {}, el("summary", { text: "ข้อมูลที่ Cartrack ส่งมา (สำหรับตั้งค่าขั้นต่อไป)" }),
          el("div", { class: "muted", text: (r.fields || []).join(", ") || "-" }),
          el("pre", { class: "stgps-pre", text: JSON.stringify(r.sample || {}, null, 1) })));
    } catch (err) { fill(out, el("span", { class: "error", text: err.message })); }
    btn.disabled = false;
  });
  const checks = el("div", { class: "stgps-checks" });
  gpsChecks(checks);
  const store = el("div", { class: "muted small stgps-store" });
  gpsStoreLine(store);
  const mapLine = el("div", { class: "muted small" });
  gpsMapLine(mapLine);
  const uniLine = el("div", { class: "muted small" });
  universeLine(uniLine);
  return el("section", { class: "card stshop" },
    el("div", { class: "muted small", text: "ชื่อผู้ใช้และ API key ของ Cartrack ใส่ไว้ในการตั้งค่าของเซิร์ฟเวอร์เท่านั้น (CARTRACK_USER, CARTRACK_API_KEY) ไม่ต้องพิมพ์ที่นี่ — ปุ่มนี้ถามครั้งเดียว ไม่บันทึกอะไร" }),
    store, uniLine, mapLine, el("div", { class: "pl-set-actions" }, btn), out, checks);
}

// "ลองพิมพ์ชื่อในบิล": which shop a vendor text becomes, and by which word -- to check a word before trusting it
function shopTester() {
  const input = el("input", { type: "text", maxlength: "200", placeholder: "พิมพ์ชื่อร้านตามที่เขียนในบิล เช่น ไดนาโม", "aria-label": "ทดสอบชื่อในบิล" });
  const out = el("div", { class: "small sttest-out" });
  let seq = 0;
  const run = async () => {
    const text = input.value.trim(), mine = ++seq;
    if (!text) { fill(out); return; }
    try {
      const r = await api(`/api/settings/shops/test?name=${encodeURIComponent(text)}`);
      if (mine !== seq) return;
      fill(out, r.matched
        ? el("span", {}, "นับเป็นร้าน ", el("strong", { text: r.shop }), " (เจอคำว่า ", el("strong", { text: r.word }), ")")
        : el("span", { class: "muted", text: "ไม่ตรงร้านไหน — จะแสดงตามที่เขียนในบิล" }));
    } catch (err) { fill(out, el("span", { class: "error", text: err.message })); }
  };
  input.addEventListener("input", () => { clearTimeout(shopTester.t); shopTester.t = setTimeout(run, 250); });
  return el("section", { class: "card stshop sttest" },
    el("div", { class: "muted small", text: "ลองทดสอบ — พิมพ์ชื่อร้านที่เห็นในบิล แล้วดูว่าระบบนับเป็นร้านไหน" }), input, out,
    el("div", { class: "muted small", text: "คำทั่วไป เช่น “ไดนาโม” ที่มีหลายร้านใช้ร่วมกัน ให้ใส่เป็นคู่ด้วยเครื่องหมาย + เช่น มงคล+ไดนาโม คือต้องเจอทั้งสองคำในบิลถึงจะนับเป็นร้านนี้ (ลำดับไหนก็ได้) ถ้าเจอแค่ ไดนาโม เฉยๆ จะไม่ถูกจับเป็นร้านใดเลย" }));
}

// the board's shop buttons, the call buttons and the log's shop filter all read the shop list: tell them
async function stRefreshElsewhere() {
  if (typeof loadMeta === "function") await loadMeta();
}

function shopCard(s) {
  const d = { name: s.name, active: s.active !== false, aliases: [...s.aliases], contacts: s.contacts.map((c) => ({ ...c })) };
  const msg = el("span", { class: "muted small" });
  const name = el("input", { type: "text", maxlength: "60", value: d.name, "aria-label": "ชื่อร้าน" });
  name.addEventListener("input", () => { d.name = name.value; });
  const active = el("input", { type: "checkbox" });
  active.checked = d.active;
  active.addEventListener("change", () => { d.active = active.checked; });

  const aliasBox = el("div", { class: "chips" });
  const drawAliases = () => {
    const input = el("input", { type: "text", maxlength: "60", placeholder: "คำที่เจอในบิล เช่น จึงกงเฮง หรือคู่ มงคล+ไดนาโม", "aria-label": "เพิ่มคำ" });
    const add = () => { const w = input.value.trim(); if (w && !d.aliases.includes(w)) { d.aliases.push(w); drawAliases(); } };
    input.addEventListener("keydown", (e) => { if (e.key === "Enter") { e.preventDefault(); add(); } });
    fill(aliasBox, ...d.aliases.map((w, i) => el("span", { class: "stword" }, w, el("button", { type: "button", title: "เอาคำนี้ออก", "aria-label": `เอา ${w} ออก`, text: "✕", onclick: () => { d.aliases.splice(i, 1); drawAliases(); } }))),
      el("span", { class: "stword-add" }, input, el("button", { class: "btn small", type: "button", text: "+ เพิ่มคำ", onclick: add })));
  };
  drawAliases();

  const contactBox = el("div", { class: "stcontacts" });
  const drawContacts = () => {
    fill(contactBox, ...d.contacts.map((c, i) => {
      const label = el("input", { type: "text", maxlength: "40", value: c.label, placeholder: "แผนก / ชื่อคน เช่น ศูนย์บริการ", "aria-label": "แผนก" });
      const phone = el("input", { type: "tel", maxlength: "30", value: c.phone, placeholder: "081-234-5678", "aria-label": "เบอร์โทร" });
      label.addEventListener("input", () => { c.label = label.value; });
      phone.addEventListener("input", () => { c.phone = phone.value; });
      return el("div", { class: "strow" }, label, phone, el("button", { class: "btn small", type: "button", title: "ลบเบอร์นี้", text: "✕", onclick: () => { d.contacts.splice(i, 1); drawContacts(); } }));
    }), el("button", { class: "btn small", type: "button", text: "+ เพิ่มเบอร์ / แผนก", onclick: () => { d.contacts.push({ label: "", phone: "" }); drawContacts(); } }));
  };
  drawContacts();

  const save = async () => {
    try {
      st.data = await api(`/api/settings/shops/${s.id}`, jsonOpts("PATCH", { name: d.name, active: d.active, aliases: d.aliases, contacts: d.contacts }));
    } catch (err) { msg.textContent = err.message; msg.className = "error small"; return; }
    await stRefreshElsewhere();
    renderAppSettings();
  };
  return el("section", { class: `card stshop${d.active ? "" : " off"}` },
    el("div", { class: "strow head" }, name, el("label", { class: "inline small" }, active, "ใช้งาน"),
      s.in_house ? el("span", { class: "badge", text: "งานที่ทำเองในโรงงาน" }) : null),
    el("div", { class: "muted small", text: "คำที่เจอในบิลหรือที่พิมพ์ แล้วให้นับเป็นร้านนี้ (ชื่อร้านเองนับอยู่แล้ว)" }), aliasBox,
    el("div", { class: "muted small sthead", text: "เบอร์โทร — ร้านเดียวหลายแผนกก็ใส่เป็นหลายเบอร์ในร้านเดียว" }), contactBox,
    el("div", { class: "pl-set-actions" }, el("button", { class: "btn small primary", type: "button", text: "บันทึก", onclick: save }), msg));
}

function newShopCard(kind) {
  const supplier = kind === "supplier";
  const name = el("input", { type: "text", maxlength: "60", placeholder: supplier ? "ชื่อร้านค้า / ผู้ขายใหม่" : "ชื่อร้าน / อู่ / ศูนย์ ใหม่", "aria-label": "ชื่อร้านใหม่" });
  const msg = el("span", { class: "muted small" });
  const add = async () => {
    try {
      st.data = await api("/api/settings/shops", jsonOpts("POST", { name: name.value, kind }));
    } catch (err) { msg.textContent = err.message; msg.className = "error small"; return; }
    await stRefreshElsewhere();
    renderAppSettings();
  };
  name.addEventListener("keydown", (e) => { if (e.key === "Enter") { e.preventDefault(); add(); } });
  return el("section", { class: "card stshop stnew" }, el("div", { class: "strow head" }, name, el("button", { class: "btn small primary", type: "button", text: "+ เพิ่มร้าน", onclick: add })),
    el("div", { class: "muted small", text: "เพิ่มแล้วค่อยใส่คำที่เจอในบิลและเบอร์โทรในการ์ดของร้าน" }), msg);
}
