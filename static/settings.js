"use strict";

// ตั้งค่า (#settings/<section>): ONE page for the settings of every part of the app (owner, 22 Dec 2026: "settings are getting
// overwhelming ... imagine a game settings"). A list of sections on the left, grouped, and one section shown at a time:
//   รถ               ร้านซ่อม / อู่ · GPS รถ · ระยะซ่อมบำรุง (plan.js) · คิว CP แก่งคอย (gpcp.js)
//   เครื่องจักร        รอบงานเครื่องจักร: the programs, which machine follows which, the machine mechanics (machplan.js)
//   ซื้อของ           ร้านค้า / ผู้ขาย (the same shop list, kind "supplier"; static/buy.js reads them)
//   LINE             ชื่อในกลุ่มหัวหน้ากะ · รูปและวิดีโอ · ทำความสะอาดหน้าโรง (fohclean.js)
//   ไฟฟ้า            มิเตอร์ไฟ AMR
//   บอร์ดผู้จัดการ     การแจ้งเตือน · ประเภทของเรื่อง · สถานที่ (mgr.js)
//   ระบบ             ผู้ใช้งาน (users.js)
// A section belongs to a menu of app/users.py (`menu`): a person with their own sign-in sees only the sections of their menus, and a
// section without one is the owner's alone (the server refuses its paths to anyone else anyway). The pages those settings came from
// keep a link here. Each section draws itself into its own box of #settingsView (static/index.html); beside its name in the list
// stands what it has to say at a glance -- how many, switched on or off, something to look at (red / amber / green).
// Loaded BEFORE app.js: nothing here runs at load time.

const st = { data: null, cur: "", jobs: {}, badges: {}, drafts: {}, adding: "", gpsBadOnly: false };

const ST_SECTIONS = [
  { key: "shops", group: "รถ", label: "ร้านซ่อม / อู่", title: "ร้านซ่อม / อู่ / ศูนย์", sub: "ที่ส่งรถไปซ่อม", menu: "app_settings", job: "shops", eager: true,
    load: () => stLoadShops(), acts: () => [stAddShopBtn("repair")] },
  { key: "gps", group: "รถ", label: "GPS รถ", sub: "Cartrack และ GPS Universe", eager: true, load: () => stLoadGps(),
    acts: () => [el("a", { class: "btn small", href: "#gps", text: "ดูเส้นทางรถ" })] },
  { key: "plan", group: "รถ", label: "ระยะซ่อมบำรุง", title: "ระยะซ่อมบำรุง (กม. / เดือน)", sub: "ใช้กับแผนซ่อมบำรุงรถ", menu: "maintenance_plan",
    load: () => openPlanSettings(), acts: () => [el("a", { class: "btn small", href: "#plan", text: "ดูแผนซ่อมบำรุง" })] },
  { key: "cp", group: "รถ", label: "คิว CP แก่งคอย", title: "ตารางคิว CP แก่งคอย", sub: "รถคันไหนถึงกี่โมง ใช้ตัดสินว่าเที่ยวไหนช้า", load: () => gcOpenQueueSettings(),
    acts: () => [el("a", { class: "btn small", href: "#gps=cp", text: "ดูรอบเข้า CP" })] },
  { key: "speed", group: "รถ", label: "ความเร็ว · ติดเครื่อง", title: "เกณฑ์ความเร็วและการจอดติดเครื่อง", sub: "ความเร็วเท่าไรนับว่าเร็วเกิน จอดติดเครื่องเท่าไรขึ้นสีแดง", load: () => gvOpenSettings(),
    acts: () => [el("a", { class: "btn small", href: "#gps=speed", text: "ดูความเร็ว · ติดเครื่อง" })] },
  { key: "machines", group: "เครื่องจักร", label: "รอบงานเครื่องจักร", title: "รอบงานซ่อมบำรุงเครื่องจักร", sub: "งานอะไร ทุกกี่ชั่วโมง / เดือน เครื่องไหนใช้โปรแกรมไหน และรายชื่อช่าง", menu: "machine_plan",
    load: () => loadMachinePrograms(), acts: () => [el("a", { class: "btn small", href: "#machinery", text: "ดูเครื่องจักร" })] },
  { key: "suppliers", group: "ซื้อของ", label: "ร้านค้า / ผู้ขาย", sub: "ที่ซื้ออะไหล่และของใช้ให้โรงงาน", menu: "app_settings", job: "shops", eager: true,
    load: () => stLoadShops(), acts: () => [stAddShopBtn("supplier")] },
  { key: "line-names", group: "LINE", label: "ชื่อในกลุ่มหัวหน้ากะ", title: "ชื่อใน LINE กลุ่มหัวหน้ากะ", sub: "ใช้ดูว่าแต่ละวันทำกะไหน", eager: true, load: () => loadLinePeople() },
  { key: "line-media", group: "LINE", label: "รูปและวิดีโอ", title: "รูปและวิดีโอในกลุ่ม LINE", sub: "เก็บ 7 วัน (บางกลุ่ม 30 วัน)", eager: true, load: () => loadLineMedia() },
  { key: "clean", group: "LINE", label: "ทำความสะอาดหน้าโรง", sub: "วันเริ่มนับ และการอ่านข้อความจากกลุ่มไลน์", load: () => fcOpenSettings(),
    acts: () => [el("a", { class: "btn small", href: "#foh-clean", text: "ดูทำความสะอาดหน้าโรง" })] },
  { key: "amr", group: "ไฟฟ้า", label: "มิเตอร์ไฟ AMR", sub: "ดึงจากเว็บ กฟภ. ทุกเช้า", eager: true, load: () => loadAmrPull(),
    acts: () => [el("a", { class: "btn small", href: "#electricity", text: "ดูค่าไฟฟ้า" })] },
  { key: "notify", group: "บอร์ดผู้จัดการ", label: "การแจ้งเตือน", sub: "ของบอร์ดผู้จัดการ", menu: "mgr_settings", job: "mgr", eager: true, load: () => loadMgrSettings() },
  { key: "types", group: "บอร์ดผู้จัดการ", label: "ประเภทของเรื่อง", sub: "ของบอร์ดผู้จัดการ", menu: "mgr_settings", job: "mgr", eager: true, load: () => loadMgrSettings() },
  { key: "places", group: "บอร์ดผู้จัดการ", label: "สถานที่", sub: "ของบอร์ดผู้จัดการ", menu: "mgr_settings", job: "mgr", eager: true, load: () => loadMgrSettings() },
  { key: "users", group: "ระบบ", label: "ผู้ใช้งาน", sub: "คนที่เข้าระบบด้วยชื่อตัวเอง และเมนูที่เห็น", eager: true, load: () => openUsers() },
];

// who sees a section: the owner all of them, a person with their own sign-in the ones of their menus
function stMay(sec) {
  const me = typeof state !== "undefined" ? state.me : null;
  if (!me || me.role !== "staff") return true;
  return !!sec.menu && (me.menus || []).includes(sec.menu);
}
const stVisible = () => ST_SECTIONS.filter(stMay);

// #settings (the section last looked at, else the first) or #settings/<section>; a section that is not this person's opens their first
async function openAppSettings(sub = "") {
  const fresh = $("settingsView").hidden;
  showView("settings");
  const secs = stVisible();
  if (!secs.length) { fill($("stRail")); showErr("stError", "ยังไม่มีตั้งค่าให้ใช้ — ขอเจ้าของเพิ่มเมนูให้"); return; }
  const sec = secs.find((x) => x.key === sub) || secs.find((x) => x.key === st.cur) || secs[0];
  if (sub !== sec.key) history.replaceState(null, "", `#settings/${sec.key}`);
  if (fresh) { st.jobs = {}; showErr("stError", ""); }                 // coming from another page: everything is read again
  st.cur = sec.key;
  for (const x of ST_SECTIONS) $(`stSec_${x.key}`).hidden = x.key !== sec.key;
  stPaintRail();
  stPaintHead();
  stLoad(sec);
  if (fresh) for (const x of secs) if (x.eager) stLoad(x);             // what the list says beside each name
}

// a section is read once per visit of the page; sections drawn from the same data (job) share the reading
function stLoad(sec) {
  const job = sec.job || sec.key;
  if (!st.jobs[job]) st.jobs[job] = Promise.resolve().then(sec.load).catch((err) => { if (sec.key === st.cur) showErr("stError", err.message); });
  return st.jobs[job];
}

function stPaintRail() {
  const out = [];
  let group = "";
  for (const s of stVisible()) {
    if (s.group !== group) { group = s.group; out.push(el("div", { class: "stx-g", text: group })); }
    const b = st.badges[s.key];
    out.push(el("a", { class: `stx-i${s.key === st.cur ? " on" : ""}`, href: `#settings/${s.key}`, "aria-current": s.key === st.cur ? "page" : null },
      el("span", { text: s.label }), b && b.text ? el("span", { class: b.cls ? `stx-p ${b.cls}` : "stx-n", text: b.text }) : null));
  }
  fill($("stRail"), ...out);
}

function stPaintHead() {
  const sec = ST_SECTIONS.find((x) => x.key === st.cur);
  if (!sec) return;
  $("stTitle").textContent = sec.title || sec.label;
  $("stSub").textContent = [sec.sub, sec.menu ? "" : "เฉพาะเจ้าของ"].filter(Boolean).join(" · ");
  fill($("stHeadActs"), ...(sec.acts ? sec.acts() : []));
}

// what stands beside a section's name: a plain number (cls ""), or a pill -- "ok" green, "warn" amber, "bad" red
function stBadge(key, text, cls = "") {
  st.badges[key] = { text: text == null ? "" : String(text), cls };
  if (!$("settingsView").hidden) stPaintRail();
}

async function stLoadShops() {
  try {
    st.data = await api("/api/settings/shops");
  } catch (err) {
    for (const id of ["stShops", "stSuppliers"]) fill($(id), el("p", { class: "error", text: `โหลดตั้งค่าไม่สำเร็จ: ${err.message}` }));
    return;
  }
  st.drafts = {};
  st.adding = "";
  renderAppSettings();
}

function renderAppSettings() {
  const kind = (s) => s.kind || "repair";
  for (const n of document.querySelectorAll("#settingsView .stNeedsV15")) n.hidden = st.data.ready !== false;
  if (!$("stShopTest").firstChild) fill($("stShopTest"), shopTester());
  for (const [k, box, key] of [["repair", "stShops", "shops"], ["supplier", "stSuppliers", "suppliers"]]) {
    const list = st.data.shops.filter((s) => kind(s) === k);
    fill($(box), stShopList(list, k));
    stBadge(key, list.length);
  }
}

function stLoadGps() {
  fill($("stGps"), gpsCard());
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
  const paintBadge = () => (!on.checked ? stBadge("amr", "ปิด", "warn") : !r.logins ? stBadge("amr", "ยังไม่มีรหัส", "bad")
    : (r.last && !r.last.ok) || (r.gaps || []).length ? stBadge("amr", "ไม่ครบ", "bad") : stBadge("amr", "เปิด", "ok"));
  paintBadge();
  on.addEventListener("change", () => setTimeout(paintBadge, 600));
  fill(box, el("section", { class: "card stshop" },
    el("div", { class: "strow head" }, el("label", { class: "inline" }, on, `ดึงข้อมูลมิเตอร์ราย 15 นาทีจากเว็บ AMR ของ กฟภ. (วันละครั้ง หลัง ${r.run_hour}:00 น.)`), said),
    el("ul", { class: "small" }, ...lines),
    el("div", { class: "pl-set-actions" }, el("span", { class: "muted small", text: last }), now)));
}

// รูปและวิดีโอในกลุ่ม LINE (owner only, 18 Dec 2026): files older than 7 days are cleaned up once a day from 10:00 (app/line_media.py).
// Still kept: every photo / video of a cleaning record รอตรวจ and of its day; checked cleaning photos are kept smaller. One off switch.
// The groups ticked below keep their files 30 days, then they are cleaned up the same way (owner, 26 Dec 2026: the groups where the
// แก่งคอย fuel station posts its bill photos). The shift-leader group cannot be ticked: it alone would fill the storage.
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
  const paintBadge = () => (!on.checked ? stBadge("line-media", "ปิด", "warn") : r.last && r.last.failed ? stBadge("line-media", "ไม่สำเร็จ", "bad") : stBadge("line-media", "เปิด", "ok"));
  paintBadge();
  on.addEventListener("change", () => setTimeout(paintBadge, 600));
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
      el("li", { text: "รูปงานทำความสะอาดที่ตรวจแล้ว เก็บเป็นรูปขนาดเล็ก" }),
      el("li", { text: `กลุ่มที่ติ๊กไว้ด้านล่าง เก็บ ${r.long_days} วัน แล้วลบเหมือนกัน` })),
    lineMediaGroups(r),
    el("div", { class: "pl-set-actions" }, el("span", { class: "muted small", text: lineMediaLast(r.last, r.running) }), now)));
}

// the groups the bot is in: a tick = that group's photos and videos are kept r.long_days days (saved at once; the whole list is sent)
function lineMediaGroups(r) {
  const groups = r.groups || [];
  if (!groups.length) return null;
  const said = el("span", { class: "muted small" });
  const boxes = [];
  const dmy = (d) => (d ? `${d.slice(8, 10)}/${d.slice(5, 7)}/${d.slice(0, 4)}` : "");
  const rows = groups.map((g) => {
    const tick = el("input", { type: "checkbox", checked: g.long ? "" : null, disabled: g.main ? "" : null });
    if (!g.main) boxes.push([g.group_id, tick]);
    tick.addEventListener("change", async () => {
      boxes.forEach(([, b]) => { b.disabled = true; });
      try {
        await api("/api/line/media-cleanup", jsonOpts("PUT", { long_groups: boxes.filter(([, b]) => b.checked).map(([id]) => id) }));
        said.textContent = "บันทึกแล้ว";
      } catch (err) { said.textContent = err.message; tick.checked = !tick.checked; }
      boxes.forEach(([, b]) => { b.disabled = false; });
    });
    const about = g.main ? `กลุ่มหัวหน้ากะ · เก็บ ${r.keep_days} วันเสมอ`
      : [g.joined ? `บอทเข้ากลุ่ม ${dmy(g.joined)}` : "", `เก็บอยู่ ${g.files || 0} ไฟล์`].filter(Boolean).join(" · ");
    return el("label", { class: "stlm-group" }, tick, el("span", {}, el("strong", { text: g.name || "กลุ่ม LINE (ยังไม่ทราบชื่อ)" }),
      el("span", { class: "muted small", text: ` ${about}` })));
  });
  return el("div", { class: "stlm-groups" },
    el("div", { class: "strow head" }, el("strong", { text: `กลุ่มที่เก็บรูปและวิดีโอไว้ ${r.long_days} วัน` }), said), ...rows);
}

function lineMediaLast(x, running) {
  if (running) return "กำลังล้างอยู่";
  if (!x) return "ยังไม่เคยล้าง";
  const when = `${x.at.slice(8, 10)}/${x.at.slice(5, 7)}/${x.at.slice(0, 4)} ${x.at.slice(11, 16)} น.`;
  if (x.failed) return `ล้างล่าสุด ${when} — ไม่สำเร็จ: ${x.failed}`;
  const mb = (n) => (n / 1048576).toFixed(1);
  return `ล้างล่าสุด ${when} — ลบ ${x.removed} ไฟล์ · ย่อรูปงานที่ตรวจแล้ว ${x.made_small} รูป (${mb(x.bytes_before)} → ${mb(x.bytes_after)} MB)`
    + ` · เก็บไว้เพราะรอตรวจ ${x.kept_waiting} ไฟล์${x.kept_long ? ` · ยังไม่ครบ 30 วัน ${x.kept_long} ไฟล์` : ""}${x.errors ? ` · ผิดพลาด ${x.errors} ครั้ง` : ""}`;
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
  stBadge("line-names", fresh.length ? `ยังไม่ระบุ ${fresh.length}` : "", "warn");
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
      if (!x.mapped) { x.mapped = true; row.classList.remove("stline-new"); stLineLeft(-1); }
    } catch (err) { said.textContent = err.message; }
    save.disabled = false;
  });
  const last = x.last ? ` · ล่าสุด ${String(x.last).slice(8, 10)}/${String(x.last).slice(5, 7)}/${String(x.last).slice(0, 4)}` : "";
  const row = el("tr", { class: x.mapped ? "" : "stline-new" },
    el("td", {}, el("strong", { text: x.line_name || "(ไม่มีชื่อ)" }), el("div", { class: "muted small", text: `โพสต์ในกลุ่ม ${x.group_posts}${last}${x.mapped ? "" : " · ยังไม่ได้ระบุ"}` })),
    el("td", {}, pick), el("td", {}, el("label", { class: "inline small" }, counts, "นับเป็นกะ")), el("td", {}, note), el("td", {}, save, " ", said));
  return row;
}

// the number beside ชื่อในกลุ่มหัวหน้ากะ follows the saving, without reading the list again
function stLineLeft(step) {
  const b = st.badges["line-names"];
  const n = Math.max(0, (b && b.text ? Number(b.text.replace(/\D+/g, "")) : 0) + step);
  stBadge("line-names", n ? `ยังไม่ระบุ ${n}` : "", "warn");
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
// Shown when the section opens: Cartrack is not asked. The trucks with something to look at come first (red, then amber), their
// number stands beside GPS รถ in the list, and "แสดงเฉพาะคันที่ต้องดู" leaves only them.
function gpsChecks(box) {
  const dm = (s) => `${s.slice(8, 10)}/${s.slice(5, 7)}`;
  const num = (v, d = 0) => (v == null ? "-" : Number(v).toLocaleString(undefined, { maximumFractionDigits: d }));
  const level = (t) => (!t.box_off && (t.silent || t.stuck.length || t.no_clock.length) ? 2 : (t.long && t.long.length) || t.idle ? 1 : 0);
  api("/api/cartrack/box-checks").then((r) => {
    if (!r.ready || !(r.trucks || []).length) { stBadge("gps", ""); fill(box, el("h4", { text: "ตรวจกล่อง GPS" }), el("p", { class: "muted small", text: "ยังไม่มีเลขไมล์ GPS ที่บันทึกไว้ให้ตรวจ" })); return; }
    const lim = r.limits || {};
    const trucks = r.trucks.map((t) => ({ ...t, level: level(t) })).sort((x, y) => y.level - x.level);
    const red = trucks.filter((t) => t.level === 2).length, amber = trucks.filter((t) => t.level === 1).length;
    stBadge("gps", red + amber ? `ต้องดู ${red + amber}` : "ปกติ", red ? "bad" : amber ? "warn" : "ok");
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
    const body = el("tbody");
    const paint = () => fill(body, ...trucks.filter((t) => !st.gpsBadOnly || t.level).map((t) => el("tr", {},
      el("td", { text: `#${t.truck} ${t.branch || ""}` }), el("td", { class: "r", text: String(t.nights) }),
      el("td", { class: "r", text: num(t.km_day) }), el("td", { class: "r", text: num(t.usual_km) }), el("td", { class: "r", text: num(t.engine_h_day, 1) }),
      el("td", { class: "r", text: num(t.km_per_h, 1) }), el("td", {}, ...note(t)))));
    const only = el("input", { type: "checkbox", checked: st.gpsBadOnly });
    only.addEventListener("change", () => { st.gpsBadOnly = only.checked; paint(); });
    paint();
    fill(box,
      el("h4", {}, `ตรวจกล่อง GPS ${r.nights} คืนล่าสุด`,
        red + amber ? el("span", { class: `badge ${red ? "urgent" : "warn"}`, text: `ต้องดู ${red + amber} คัน` }) : el("span", { class: "badge ok", text: "ปกติทุกคัน" }),
        el("span", { class: "grow" }), red + amber ? el("label", { class: "stx-sw" }, only, "แสดงเฉพาะคันที่ต้องดู") : null),
      el("p", { class: "muted small", text: `เครื่องติด ${lim.stuck_h} ชม.ขึ้นไปแต่ไมล์ไม่ขยับ = กล่องนับไมล์ค้าง หรือรถจอดติดเครื่อง · ต่ำกว่า ${lim.idle_kmh} กม.ต่อชั่วโมงเครื่อง และเครื่องติด ${lim.idle_h} ชม./วันขึ้นไป = จอดติดเครื่องมาก · วันไหนวิ่งเกิน ${lim.long_factor} เท่าของปกติ (และเกิน ${lim.long_km} กม.) = วิ่งไกลกว่าปกติ` }),
      el("div", { class: "stx-scroll" }, el("table", { class: "stx-t" },
        el("thead", {}, el("tr", {}, ...["รถ", "คืน", "กม./วัน", "ปกติ กม./วัน", "ชม.เครื่อง/วัน", "กม./ชม.เครื่อง", ""].map((h, i) => el("th", { class: i && i < 6 ? "r" : "", text: h })))),
        body)));
  }).catch((err) => fill(box, el("h4", { text: "ตรวจกล่อง GPS" }), el("span", { class: "error small", text: err.message })));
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
    fill(box, el("span", { text: `${kept}${back ? ` · ${back}` : ""}` }));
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
function universeLine(box, card) {
  const dmy = (s) => `${s.slice(8, 10)}/${s.slice(5, 7)}/${s.slice(0, 4)}`;
  const hm = (s) => s.slice(11, 16);
  api("/api/universe/status").then((r) => {
    if (!r.configured) { card.remove(); return; }
    if (!r.ready) { box.textContent = "GPS Universe: ยังไม่มีที่เก็บ (ต้องรัน schema_v133.sql)"; return; }
    const today = new Date(Date.now() + 7 * 3600000).toISOString().slice(0, 10);
    const trucks = (r.trucks || []).map((t) => `#${t.truck || "-"} ${t.gps_ts ? (t.gps_ts.slice(0, 10) === today ? hm(t.gps_ts) : dmy(t.gps_ts)) : "ยังไม่มีรายงาน"}`).join(" · ");
    fill(box,
      el("span", { text: `เก็บตำแหน่งเองทุก 1 นาที ${(r.trucks || []).length} คัน` }),
      trucks ? el("span", { text: ` (รายงานล่าสุด ${trucks})` }) : null,
      r.first_point ? el("span", { text: ` · เก็บตั้งแต่ ${dmy(r.first_point)}` }) : null,
      // Universe's own history, asked at every start and every night to fill what the collector missed (schema_v136)
      (r.trucks || []).some((t) => t.history_at) ? el("span", { text: ` · ประวัติจาก Universe: ${(r.trucks || []).some((t) => t.history_rows) ? "ใช้ได้" : "ยังว่าง"}` }) : null,
      r.resting ? el("span", { class: "error", text: " · Universe ไม่รับการเข้าสู่ระบบ พักการถาม 30 นาที" }) : null,
      r.error ? el("span", { class: "error", text: ` · ${r.error}` }) : null);
  }).catch((err) => { if (err.status === 404) card.remove(); else box.textContent = `GPS Universe: ${err.message}`; });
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
  const checks = el("section", { class: "card wide" });
  gpsChecks(checks);
  const store = el("div", { class: "small stgps-store" });
  gpsStoreLine(store);
  const mapLine = el("div", { class: "small" });
  gpsMapLine(mapLine);
  const uniLine = el("div", { class: "small" });
  const uniCard = el("section", { class: "card" }, el("h4", { text: "GPS Universe" }), uniLine);
  universeLine(uniLine, uniCard);
  return el("div", { class: "stx-cards" },
    el("section", { class: "card" }, el("h4", { text: "Cartrack" }),
      el("p", { class: "muted small", text: "ชื่อผู้ใช้และ API key ของ Cartrack ใส่ไว้ในการตั้งค่าของเซิร์ฟเวอร์เท่านั้น (CARTRACK_USER, CARTRACK_API_KEY) ไม่ต้องพิมพ์ที่นี่ — ปุ่มนี้ถามครั้งเดียว ไม่บันทึกอะไร" }),
      el("div", { class: "pl-set-actions" }, btn), out),
    el("div", { class: "stx-stack" }, el("section", { class: "card" }, el("h4", { text: "เส้นทางและแผนที่" }), store, mapLine), uniCard),
    checks);
}

// "ลองพิมพ์ชื่อในบิล": which shop a vendor text becomes, and by which word -- to check a word before trusting it
function shopTester() {
  const input = el("input", { type: "text", maxlength: "200", placeholder: "ลองพิมพ์ชื่อร้านตามที่เขียนในบิล เช่น ไดนาโม", "aria-label": "ทดสอบชื่อในบิล" });
  const hint = "พิมพ์ชื่อร้านที่เห็นในบิล แล้วดูว่าระบบนับเป็นร้านไหน";
  const out = el("div", { class: "small sttest-out" }, el("span", { class: "muted", text: hint }));
  let seq = 0;
  const run = async () => {
    const text = input.value.trim(), mine = ++seq;
    if (!text) { fill(out, el("span", { class: "muted", text: hint })); return; }
    try {
      const r = await api(`/api/settings/shops/test?name=${encodeURIComponent(text)}`);
      if (mine !== seq) return;
      fill(out, r.matched
        ? el("span", {}, "นับเป็นร้าน ", el("strong", { text: r.shop }), " (เจอคำว่า ", el("strong", { text: r.word }), ")")
        : el("span", { class: "muted", text: "ไม่ตรงร้านไหน — จะแสดงตามที่เขียนในบิล" }));
    } catch (err) { fill(out, el("span", { class: "error", text: err.message })); }
  };
  input.addEventListener("input", () => { clearTimeout(shopTester.t); shopTester.t = setTimeout(run, 250); });
  return el("section", { class: "card stx-test" }, input, out,
    el("div", { class: "muted small full", text: "คำทั่วไป เช่น “ไดนาโม” ที่มีหลายร้านใช้ร่วมกัน ให้ใส่เป็นคู่ด้วยเครื่องหมาย + เช่น มงคล+ไดนาโม คือต้องเจอทั้งสองคำในบิลถึงจะนับเป็นร้านนี้ (ลำดับไหนก็ได้) ถ้าเจอแค่ ไดนาโม เฉยๆ จะไม่ถูกจับเป็นร้านใดเลย" }));
}

// the board's shop buttons, the call buttons and the log's shop filter all read the shop list: tell them
async function stRefreshElsewhere() {
  if (typeof loadMeta === "function") await loadMeta();
}

// "+ เพิ่มร้าน" at the top of the section: a row for the new name opens at the top of the list
function stAddShopBtn(kind) {
  return el("button", { class: "btn small primary", type: "button", text: kind === "supplier" ? "+ เพิ่มร้านค้า" : "+ เพิ่มร้าน", onclick: () => {
    st.adding = kind;
    renderAppSettings();
    const input = document.querySelector("#settingsView .stx-add input");
    if (input) input.focus();
  } });
}

// The shops of one kind as ONE list (22 Dec 2026: a card per shop made the page pages long): a row is the name, the words that mean
// it on a bill, who to call and ใช้งาน (saved at once). Pressing a row opens what can be changed under it; what is being typed there
// (st.drafts) stays while another row is saved or opened.
function stShopList(shops, kind) {
  const head = el("div", { class: "stx-row th" }, el("span", { text: kind === "supplier" ? "ร้านค้า / ผู้ขาย" : "ร้าน" }), el("span", { text: "คำที่เจอในบิล" }),
    el("span", { text: "เบอร์โทร" }), el("span", {}), el("span", {}));
  const rows = shops.flatMap((s) => (st.drafts[s.id] ? [stShopRow(s), stShopEditor(s)] : [stShopRow(s)]));
  return el("section", { class: "card stx-list" }, head, st.adding === kind ? stNewShopRow(kind) : null, ...rows,
    shops.length || st.adding === kind ? null : el("p", { class: "muted stx-none", text: "ยังไม่มีร้านในรายการ" }));
}

const stChevron = (up) => {
  const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  for (const [k, v] of Object.entries({ class: "ico", viewBox: "0 0 24 24", width: "18", height: "18", fill: "none", stroke: "currentColor", "stroke-width": "1.8",
    "stroke-linecap": "round", "stroke-linejoin": "round", "aria-hidden": "true" })) svg.setAttribute(k, v);
  const path = document.createElementNS("http://www.w3.org/2000/svg", "path");
  path.setAttribute("d", up ? "M6 15l6-6 6 6" : "M6 9l6 6 6-6");
  svg.append(path);
  return svg;
};

function stShopRow(s) {
  const open = !!st.drafts[s.id];
  const toggle = () => {
    if (open) delete st.drafts[s.id];
    else st.drafts[s.id] = { name: s.name, aliases: [...s.aliases], contacts: s.contacts.map((c) => ({ ...c })) };
    renderAppSettings();
  };
  const active = el("input", { type: "checkbox", checked: s.active !== false });
  active.addEventListener("change", async () => {
    active.disabled = true;
    showErr("stError", "");
    try {
      st.data = await api(`/api/settings/shops/${s.id}`, jsonOpts("PATCH", { active: active.checked }));
    } catch (err) { showErr("stError", err.message); active.checked = !active.checked; active.disabled = false; return; }
    await stRefreshElsewhere();
    renderAppSettings();
  });
  const sw = el("label", { class: "stx-sw", onclick: (e) => e.stopPropagation() }, active, "ใช้งาน");
  return el("div", { class: `stx-row${open ? " open" : ""}${s.active === false ? " off" : ""}`, onclick: (e) => { if (!open && !e.target.closest("button, a, input, label")) toggle(); } },
    el("div", { class: "stx-name" }, el("b", { text: s.name }), s.in_house ? el("span", { class: "badge", text: "งานที่ทำเองในโรงงาน" }) : null),
    el("div", { class: "stx-words" }, ...s.aliases.map((w) => el("span", { class: "stx-w", text: w }))),
    el("div", { class: "stx-tel" }, ...(s.contacts.length ? s.contacts.map((c) => el("div", { text: [c.label, c.phone].filter(Boolean).join(" ") }))
      : [el("span", { class: "muted", text: "ยังไม่มีเบอร์" })])),
    sw,
    el("button", { class: "stx-chev", type: "button", "aria-expanded": String(open), "aria-label": open ? `ปิด ${s.name}` : `แก้ไข ${s.name}`, title: open ? "ปิด" : "แก้ไข", onclick: toggle }, stChevron(open)));
}

function stShopEditor(s) {
  const d = st.drafts[s.id];
  const msg = el("span", { class: "muted small" });
  const name = el("input", { type: "text", maxlength: "60", value: d.name, "aria-label": "ชื่อร้าน" });
  name.addEventListener("input", () => { d.name = name.value; });

  const aliasBox = el("div", { class: "chips" });
  const drawAliases = () => {
    const input = el("input", { type: "text", maxlength: "60", placeholder: "คำที่เจอในบิล เช่น จึงกงเฮง หรือคู่ มงคล+ไดนาโม", "aria-label": "เพิ่มคำ" });
    const add = () => { const w = input.value.trim(); if (w && !d.aliases.includes(w)) { d.aliases.push(w); drawAliases(); aliasBox.querySelector("input").focus(); } };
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
      st.data = await api(`/api/settings/shops/${s.id}`, jsonOpts("PATCH", { name: d.name, aliases: d.aliases, contacts: d.contacts }));
    } catch (err) { msg.textContent = err.message; msg.className = "error small"; return; }
    delete st.drafts[s.id];
    await stRefreshElsewhere();
    renderAppSettings();
  };
  return el("div", { class: "stx-edit", "data-shop": s.id }, el("div", { class: "stx-edit-in" },
    el("div", { class: "full" }, el("h4", { text: "ชื่อร้าน" }), name),
    el("div", {}, el("h4", { text: "คำที่เจอในบิลหรือที่พิมพ์ แล้วให้นับเป็นร้านนี้ (ชื่อร้านเองนับอยู่แล้ว)" }), aliasBox),
    el("div", {}, el("h4", { text: "เบอร์โทร — ร้านเดียวหลายแผนกก็ใส่เป็นหลายเบอร์ในร้านเดียว" }), contactBox),
    el("div", { class: "full stx-foot" }, el("button", { class: "btn small primary", type: "button", text: "บันทึก", onclick: save }),
      el("button", { class: "btn small", type: "button", text: "ยกเลิก", onclick: () => { delete st.drafts[s.id]; renderAppSettings(); } }), msg)));
}

// the new shop's name; once added, its row opens so the words and the phone numbers can be typed straight away
function stNewShopRow(kind) {
  const supplier = kind === "supplier";
  const name = el("input", { type: "text", maxlength: "60", placeholder: supplier ? "ชื่อร้านค้า / ผู้ขายใหม่" : "ชื่อร้าน / อู่ / ศูนย์ ใหม่", "aria-label": "ชื่อร้านใหม่" });
  const msg = el("span", { class: "muted small", text: "เพิ่มแล้วใส่คำที่เจอในบิลและเบอร์โทรต่อได้เลย" });
  const add = async () => {
    const typed = name.value.trim();
    const had = new Set(st.data.shops.map((x) => x.id));
    try {
      st.data = await api("/api/settings/shops", jsonOpts("POST", { name: typed, kind }));
    } catch (err) { msg.textContent = err.message; msg.className = "error small"; return; }
    st.adding = "";
    const made = st.data.shops.find((x) => !had.has(x.id));
    if (made) st.drafts[made.id] = { name: made.name, aliases: [...made.aliases], contacts: made.contacts.map((c) => ({ ...c })) };
    await stRefreshElsewhere();
    renderAppSettings();
    const opened = made && document.querySelector(`#settingsView .stx-edit[data-shop="${made.id}"]`);
    if (opened) { opened.scrollIntoView({ block: "nearest" }); const first = opened.querySelector(".stword-add input"); if (first) first.focus(); }
  };
  name.addEventListener("keydown", (e) => { if (e.key === "Enter") { e.preventDefault(); add(); } });
  return el("div", { class: "stx-row stx-add" }, name,
    el("div", { class: "stx-foot" }, el("button", { class: "btn small primary", type: "button", text: "เพิ่ม", onclick: add }),
      el("button", { class: "btn small", type: "button", text: "ยกเลิก", onclick: () => { st.adding = ""; renderAppSettings(); } }), msg));
}
