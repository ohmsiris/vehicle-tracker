"use strict";

// ทำความสะอาดหน้าโรง (#foh-clean, owner only; owner 14 Dec 2026, FOH-design-2026-12-14.md section 5): the cleaning captions of the
// shift-leader LINE group, read into records by the server (app/foh_clean.py). Three tabs:
//   ตาราง     #foh-clean[/YYYY-MM]  the month grid laid out like the paper หน้าโรง sheet. A cell opens its detail: the records and
//                                  photos, the owner's own tick, the cause / fix of a miss and ไม่ต้องทำวันนี้. พิมพ์ A4 downloads the
//                                  Excel sheet for สาธารณสุข / อย.
//   รอตรวจ    #foh-clean/queue      the waiting records by working day, newest first. The ones ticked by default (photos all arrived, item
//                                  and point known) are confirmed in one click; แจ้งไม่มีรูป, ไม่รู้ว่างานอะไร and a file still on
//                                  its way are never ticked by default, so they always get their own look.
//   รายการงาน #foh-clean/tasks      all 41 items with their status from a date, เริ่มนับ, and อ่านย้อนหลัง (the backfill).
// Owner only: there is no entry in app/users.py MENUS, so applyMe hides navFohClean from a staff sign-in and staffMayOpen refuses the
// hash; every /api/foh-clean/* endpoint is _check_owner too. Nothing here sends anything to LINE.
// Photos load as <img src=".../photo/<id>?thumb=1&token=..."> (a 404 = ไฟล์ยังไม่มา); a video plays in place when clicked.
// Every load carries a sequence number, so a slower, older answer never paints over a newer one (as cashfuel.js does).
// Loaded BEFORE app.js: nothing here runs at load time.

const fc = {
  tab: "grid", month: "", seq: 0, wired: false,
  grid: null, queue: null, tasks: null, settings: null,
  filter: "all", sel: new Set(), seen: new Set(), open: new Set(), note: "",
  cell: null, cellSeq: 0, pollTimer: null,
};
const FC_STATUS = { now: "บันทึก", later: "ภายหลัง", not_tracked: "ไม่บันทึก", mechanic: "ช่าง", elsewhere: "ที่อื่น" };
const FC_STATUS_ORDER = ["now", "later", "not_tracked", "mechanic", "elsewhere"];
// a grid mark -> [css class, what it means]; the order is the legend's
const FC_MARKS = [
  ["/", "ok", "ยืนยันแล้ว"], ["o", "wait", "รอตรวจ"], ["t", "nophoto", "แจ้งไม่มีรูป"], ["M", "own", "เจ้าของติ๊กเอง"], ["X", "rej", "ไม่ผ่าน"],
  ["-", "miss", "ไม่มีบันทึก"], ["!", "over", "เกินกำหนด"], ["a", "ai", "AI เห็น (ยังไม่นับ)"], [".", "pre", "ก่อนเริ่มนับ / ยังไม่ถึงกำหนด"],
  ["", "none", "ยังไม่ตัดสิน"],
];
const FC_FROM = { post: "เวลาโพสต์", owner: "เจ้าของแก้", ai: "AI" };
const FC_SORTED = { ice: "รูปน้ำแข็ง", sheet: "รูปเอกสาร" };          // what the photo sorter took off a waiting record (photo.sorted_out)
const FC_FLAGS = { caption_unsent: "ข้อความถูกยกเลิกในไลน์", photo_unsent: "มีรูปถูกยกเลิกในไลน์" };
const FC_LINE_SINCE = "2026-12-01";                // the group is recorded from 01/12/2026 (foh_clean.LINE_SINCE)
const FC_NO_FILE = "ไฟล์ยังไม่มา";
const FC_GONE = "ลบไฟล์แล้ว (เก็บ 7 วัน)";        // the 7-day clean-up of the group's files (app/line_media.py)

// ------------------------------------------------------------------ dates and small helpers (pure)
const fcDMY = (iso) => (iso ? `${String(iso).slice(8, 10)}/${String(iso).slice(5, 7)}/${String(iso).slice(0, 4)}` : "");
const fcMY = (month) => `${month.slice(5, 7)}/${month.slice(0, 4)}`;
// Any server time -> Bangkok wall clock {day, hm}. The server sends "+07:00" times, the database "+00:00" ones, and the scan's own
// clock has no zone at all (already Bangkok time): the browser's own zone is never used.
function fcBkk(ts) {
  const s = String(ts || "").trim();
  if (!/^\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}/.test(s)) return null;
  if (!/(Z|[+-]\d{2}(:?\d{2})?)$/i.test(s)) return { day: s.slice(0, 10), hm: s.slice(11, 16) };
  const ms = Date.parse(s.replace(" ", "T").replace(/([+-]\d{2})$/, "$1:00"));
  if (!Number.isFinite(ms)) return null;
  const d = new Date(ms + 7 * 3600000).toISOString();
  return { day: d.slice(0, 10), hm: d.slice(11, 16) };
}
const fcHM = (ts) => (fcBkk(ts) || {}).hm || "";
const fcWhen = (ts) => { const b = fcBkk(ts); return b ? `${fcDMY(b.day)} ${b.hm}` : ""; };
const fcAddDay = (iso, n) => { const d = new Date(`${iso}T00:00:00Z`); d.setUTCDate(d.getUTCDate() + n); return d.toISOString().slice(0, 10); };
const fcShift = (month, n) => { let [y, m] = month.split("-").map(Number); m += n; while (m < 1) { m += 12; y -= 1; } while (m > 12) { m -= 12; y += 1; } return `${y}-${String(m).padStart(2, "0")}`; };
const fcWeekend = (iso) => [0, 6].includes(new Date(`${iso}T00:00:00Z`).getUTCDay());
// "9:05", "09.05", "0905", "21:30" -> "HH:MM" (24 hours); null when not a time
function fcParseHM(text) {
  const m = /^\s*(\d{1,2})\s*[:.]?\s*(\d{2})\s*$/.exec(String(text || ""));
  if (!m || Number(m[1]) > 23 || Number(m[2]) > 59) return null;
  return `${m[1].padStart(2, "0")}:${m[2]}`;
}
const fcMarkOf = (s) => FC_MARKS.find((m) => m[0] === (s || "")) || FC_MARKS[FC_MARKS.length - 1];

// #foh-clean[/YYYY-MM] | #foh-clean/queue | #foh-clean/tasks
function fcParseHash(sub) {
  const p = String(sub || "").split("/").filter(Boolean);
  if (p[0] === "queue" || p[0] === "tasks") return { tab: p[0], month: "" };
  return { tab: "grid", month: /^\d{4}-(0[1-9]|1[0-2])$/.test(p[0] || "") ? p[0] : "" };
}
const fcHash = (tab, month = "") => (tab === "queue" ? "#foh-clean/queue" : tab === "tasks" ? "#foh-clean/tasks" : `#foh-clean${month ? `/${month}` : ""}`);

// A weekly row's ล่าสุด column: amber on its last day (7 days), red from the day after (8), red when never done.
function fcSince(row) {
  if (row.group !== "weekly") return { text: "", level: "" };
  if (!row.last_day) return { text: "ไม่เคย", level: "bad" };
  const n = row.since_days || 0, every = row.every || 7;
  return { text: n === 0 ? "วันนี้" : `${n} วัน`, level: n > every ? "bad" : n >= every ? "warn" : "" };
}

// A waiting record can be confirmed as it stands: an item, and for an item with several points at least one known point.
const fcCanConfirm = (r) => r.status === "pending" && !!r.task_key && !((r.points || []).length && (r.area_unknown || !(r.areas || []).length));
// what the queue shows for the points of a record
function fcAreaText(r) {
  if (!r.task_key || !(r.points || []).length) return "";
  if (r.area_unknown) return "ไม่รู้ว่าจุดไหน";
  if (!(r.areas || []).length) return "ยังไม่ได้เลือกจุด";
  return r.area_named ? (r.areas || []).join(" / ") : `${(r.areas || []).join(" / ")} (ไม่ระบุจุด ติ๊กทุกจุด)`;
}
function fcCounts(records) {
  const rs = records || [];
  return { pending: rs.length, no_photo: rs.filter((r) => r.no_photo && r.task_key).length, unmatched: rs.filter((r) => !r.task_key).length,
    waiting_file: rs.filter((r) => r.waiting_file).length, ai: rs.filter((r) => r.source === "photo_ai").length };
}
const FC_FILTERS = [["all", "ทั้งหมด", "pending"], ["no_photo", "แจ้งไม่มีรูป", "no_photo"], ["unmatched", "ไม่รู้ว่างานอะไร", "unmatched"],
  ["waiting_file", "รอไฟล์จากไลน์", "waiting_file"], ["ai", "AI เห็น", "ai"]];
function fcFiltered(records, filter) {
  const rs = records || [];
  if (filter === "no_photo") return rs.filter((r) => r.no_photo && r.task_key);
  if (filter === "unmatched") return rs.filter((r) => !r.task_key);
  if (filter === "waiting_file") return rs.filter((r) => r.waiting_file);
  if (filter === "ai") return rs.filter((r) => r.source === "photo_ai");
  return rs;
}
// newest first by working day (as the server sorts), the ones with no item last under ไม่รู้ว่างานอะไร
function fcGroups(records) {
  const out = [], byDay = new Map(), loose = [];
  const sorted = [...(records || [])].sort((a, b) => (b.day || "").localeCompare(a.day || "") || (b.done_at || "").localeCompare(a.done_at || "") || b.id - a.id);
  for (const r of sorted) {
    if (!r.task_key) { loose.push(r); continue; }
    if (!byDay.has(r.day)) { const g = { day: r.day, label: fcDMY(r.day), records: [] }; byDay.set(r.day, g); out.push(g); }
    byDay.get(r.day).records.push(r);
  }
  if (loose.length) out.push({ day: null, label: "ไม่รู้ว่างานอะไร", records: loose });
  return out;
}
// The ticks: a record seen for the first time takes the server's "ticked by default"; one the owner unticked stays unticked across reloads.
function fcSyncSel(records) {
  const ids = new Set((records || []).map((r) => r.id));
  for (const id of [...fc.sel]) if (!ids.has(id)) fc.sel.delete(id);
  for (const r of records || []) {
    if (fc.seen.has(r.id)) continue;
    fc.seen.add(r.id);
    if (r.tick && fcCanConfirm(r)) fc.sel.add(r.id);
  }
}
function fcSkippedText(res) {
  const why = new Map();
  for (const s of res.skipped || []) why.set(s.why, (why.get(s.why) || 0) + 1);
  const parts = [...why].map(([w, n]) => `${w} ${n}`);
  return `ยืนยันแล้ว ${res.confirmed || 0} รายการ${parts.length ? ` · ข้าม ${parts.join(", ")}` : ""}`;
}

const fcPhotoUrl = (id, thumb) => `/api/foh-clean/photo/${id}?${thumb ? "thumb=1&" : ""}token=${encodeURIComponent(state.token)}`;

// ------------------------------------------------------------------ the page
function fcWire() {
  if (fc.wired) return;
  fc.wired = true;
  $("fcTabGrid").addEventListener("click", () => goHash(fcHash("grid", fc.month)));
  $("fcTabQueue").addEventListener("click", () => goHash(fcHash("queue")));
  $("fcTabTasks").addEventListener("click", () => goHash(fcHash("tasks")));
}

async function openFohClean(sub = "") {
  showView("fohClean");
  fcWire();
  for (const id of ["fcCellDlg", "fcPhotoDlg"]) { const d = $(id); if (d && d.open) d.close(); }      // Back / a tab while a dialog is open
  const h = fcParseHash(sub);
  fc.tab = h.tab;
  if (h.tab === "grid" && h.month) fc.month = h.month;
  if (h.tab === "grid" && !h.month) fc.month = "";
  fcPaintTabs();
  showErr("fcError", "");
  fcStopPoll();
  if (fc.tab === "queue") return fcLoadQueue();
  if (fc.tab === "tasks") return fcLoadTasks();
  return fcLoadGrid();
}

function fcPaintTabs() {
  for (const [tab, id] of [["grid", "fcTabGrid"], ["queue", "fcTabQueue"], ["tasks", "fcTabTasks"]]) {
    $(id).classList.toggle("active", fc.tab === tab);
    $(id).setAttribute("aria-selected", String(fc.tab === tab));
  }
  const n = fc.queue && fc.queue.ready !== false ? fc.queue.records.length : null;
  $("fcTabQueue").textContent = n ? `รอตรวจ (${n})` : "รอตรวจ";
}

// before schema_v117.sql has been run every GET answers {ready: false, message}
function fcNeedsSchema(message) {
  $("fcTabs").hidden = true;
  fill($("fcBody"), el("div", { class: "edit-banner fc-needs" }, el("strong", { text: "ยังใช้ไม่ได้" }), " — ",
    message || "ต้องรัน schema_v117.sql ใน Supabase ก่อน จึงจะใช้บันทึกทำความสะอาดหน้าโรงได้"));
}

// one load at a time: `seq` is this load's number; a load that is no longer the newest paints nothing
async function fcGet(path, tab, quiet = false) {
  const seq = ++fc.seq;
  if (!quiet) fill($("fcBody"), el("p", { class: "muted", text: "กำลังโหลด…" }));
  let data;
  try { data = await api(path); }
  catch (err) {
    if (seq === fc.seq && fc.tab === tab) { if (!quiet) fill($("fcBody")); showErr("fcError", `โหลดไม่สำเร็จ: ${err.message}`); }
    return null;
  }
  if (seq !== fc.seq || fc.tab !== tab || $("fohCleanView").hidden) return null;
  if (data && data.ready === false) { fcNeedsSchema(data.message); return null; }
  $("fcTabs").hidden = false;
  showErr("fcError", "");
  return data;
}

async function fcDownload(path, btn) {
  if (btn) btn.disabled = true;
  try {
    const res = await fetch(path, { headers: { "X-App-Token": state.token } });
    if (!res.ok) throw new Error((await res.json().catch(() => ({}))).detail || `HTTP ${res.status}`);
    const cd = res.headers.get("Content-Disposition") || "";
    const m = /filename\*=UTF-8''([^;]+)/i.exec(cd) || /filename="?([^";]+)"?/i.exec(cd);
    const url = URL.createObjectURL(await res.blob());
    const a = el("a", { href: url, download: m ? decodeURIComponent(m[1]) : "foh-cleaning.xlsx" });
    document.body.append(a); a.click(); a.remove();
    setTimeout(() => URL.revokeObjectURL(url), 10000);
  } catch (err) { alert(`ดาวน์โหลดไม่สำเร็จ: ${err.message}`); }
  finally { if (btn) btn.disabled = false; }
}

// ------------------------------------------------------------------ photos
function fcNoFile() { return el("span", { class: "fc-thumb fc-nofile", text: FC_NO_FILE }); }

function fcThumb(p) {
  if (p.gone) return el("span", { class: "fc-thumb fc-nofile", text: FC_GONE });
  if (!p.arrived) return fcNoFile();
  const video = p.kind === "video";
  const img = el("img", { src: fcPhotoUrl(p.line_row_id, true), alt: video ? "วิดีโอ" : "รูป", loading: "lazy" });
  const btn = el("button", { class: `fc-thumb${video ? " fc-video" : ""}`, type: "button", title: `${video ? "เล่นวิดีโอ" : "ดูรูปเต็ม"}${p.at ? ` · ${fcWhen(p.at)}` : ""}`,
    onclick: () => (video ? fcPlay(btn, p) : fcBig(p)) }, img, video ? el("span", { class: "fc-vtag", text: "วิดีโอ" }) : null);
  img.addEventListener("error", () => btn.replaceWith(fcNoFile()));
  return btn;
}

function fcPlay(btn, p) {
  const v = el("video", { class: "fc-vid", src: fcPhotoUrl(p.line_row_id, false), controls: true, autoplay: true, playsinline: true, preload: "metadata" });
  v.addEventListener("error", () => v.replaceWith(fcNoFile()));
  btn.replaceWith(v);
}

function fcBig(p) {
  let dlg = $("fcPhotoDlg");
  if (!dlg) { dlg = el("dialog", { id: "fcPhotoDlg", class: "fc-photo-dlg" }); document.body.append(dlg); dlg.addEventListener("click", (e) => { if (e.target === dlg) dlg.close(); }); }
  const img = el("img", { class: "fc-big", src: fcPhotoUrl(p.line_row_id, false), alt: "รูป" });
  img.addEventListener("error", () => img.replaceWith(el("p", { class: "muted", text: FC_NO_FILE })));
  fill(dlg, el("div", { class: "fc-big-head" }, el("span", { class: "muted small", text: p.at ? fcWhen(p.at) : "" }), el("span", { class: "grow" }),
    el("button", { class: "btn small", type: "button", text: "ปิด", onclick: () => dlg.close() })), img);
  if (!dlg.open) dlg.showModal();
}

// ------------------------------------------------------------------ ตาราง: the month grid
async function fcLoadGrid(quiet = false) {
  const g = await fcGet(`/api/foh-clean/month${fc.month ? `?m=${fc.month}` : ""}`, "grid", quiet);
  if (!g) return;
  fc.grid = g;
  fc.month = g.month;
  fcPaintGrid();
}

function fcPaintGrid() {
  const g = fc.grid;
  const thisMonth = (g.today || "").slice(0, 7);
  const bar = el("div", { class: "fc-bar" },
    el("button", { class: "btn small", type: "button", text: `‹ ${fcMY(fcShift(g.month, -1))}`, disabled: fcShift(g.month, -1) < FC_LINE_SINCE.slice(0, 7),
      onclick: () => goHash(fcHash("grid", fcShift(g.month, -1))) }),
    el("b", { class: "fc-month", text: fcMY(g.month) }),
    el("button", { class: "btn small", type: "button", text: `${fcMY(fcShift(g.month, 1))} ›`, disabled: g.month >= thisMonth,
      onclick: () => goHash(fcHash("grid", fcShift(g.month, 1))) }),
    el("span", { class: "grow" }),
    g.pending ? el("button", { class: "btn small", type: "button", text: `รอตรวจ ${g.pending}${g.pending_no_photo ? ` (แจ้งไม่มีรูป ${g.pending_no_photo})` : ""}`,
      onclick: () => goHash(fcHash("queue")) }) : el("span", { class: "muted small", text: "ไม่มีรายการรอตรวจในเดือนนี้" }),
    el("button", { class: "btn small", type: "button", text: "พิมพ์ A4 (Excel)", title: "นับเฉพาะที่ยืนยันแล้ว · ถ้ายังมีรายการรอตรวจ แผ่นจะเป็นฉบับร่าง",
      onclick: (e) => fcDownload(`/api/foh-clean/print.xlsx?m=${g.month}`, e.currentTarget) }));
  const info = el("p", { class: "muted small fc-info", text: [g.count_from ? `เริ่มนับ ${fcDMY(g.count_from)}` : "ยังไม่ได้ตั้งวันเริ่มนับ (ยังไม่นับขาด)",
    g.judged_through ? `ตัดสินถึง ${fcDMY(g.judged_through)} (วันหนึ่งตัดสินตอน 08:00 ของวันถัดไป · ทำก่อนตี 4 นับเป็นวันก่อน)` : ""].filter(Boolean).join(" · ") });
  fill($("fcBody"), el("section", { class: "card fc-card" }, bar, info, fcGridTable(g), fcLegend(g)), fcOthers(g));
}

function fcGridTable(g) {
  const days = Array.from({ length: g.days }, (_, i) => fcAddDay(g.first, i));
  if (!g.rows.length) return el("p", { class: "muted", text: "เดือนนี้ไม่มีงานที่บันทึก (สถานะ บันทึก)" });
  const head = el("tr", {}, el("th", { class: "fc-name", text: "งาน" }),
    ...days.map((d) => el("th", { class: `fc-d${d === g.today ? " fc-today" : ""}${fcWeekend(d) ? " fc-we" : ""}`, text: String(Number(d.slice(8))) })),
    el("th", { class: "fc-last", text: "ล่าสุด" }));
  const body = el("tbody");
  for (const group of ["daily", "weekly"]) {
    const rows = g.rows.filter((r) => r.group === group);
    if (!rows.length) continue;
    body.append(el("tr", { class: "fc-grouprow" }, el("th", { class: "fc-name fc-group", text: group === "daily" ? "ทุกวัน" : rows[0].freq }),
      el("td", { colspan: String(days.length + 1) })));
    for (const row of rows) {
      const since = fcSince(row);
      body.append(el("tr", {}, el("th", { class: "fc-name", title: `${row.name} · ${row.freq}`, text: row.label }),
        ...row.cells.map((c) => fcCellTd(g, row, c)),
        el("td", { class: `fc-last ${since.level}`.trim(), text: since.text })));
    }
  }
  return el("div", { class: "fc-scroll" }, el("table", { class: "fc-grid" }, el("thead", {}, head), body));
}

function fcCellTd(g, row, c) {
  const [, cls, label] = fcMarkOf(c.s);
  const future = c.d > g.today;
  const title = `${row.label} ${fcDMY(c.d)}: ${future ? "ยังไม่ถึง" : label}${c.excused ? " · ไม่ต้องทำวันนี้" : ""}${c.cause ? ` · ${c.cause}` : ""}`;
  const td = el("td", { class: `fc-c fc-${cls}${c.d === g.today ? " fc-today" : ""}${c.excused ? " fc-excused" : ""}${c.cause || c.fix ? " fc-noted" : ""}`,
    title, text: c.s || "" });
  if (!future && c.d >= FC_LINE_SINCE) {
    td.tabIndex = 0;
    td.setAttribute("role", "button");
    td.addEventListener("click", () => fcOpenCell(row, c.d));
    td.addEventListener("keydown", (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); fcOpenCell(row, c.d); } });
  }
  return td;
}

function fcLegend(g) {
  const seen = new Set(g.rows.flatMap((r) => r.cells.map((c) => c.s || "")));
  return el("div", { class: "fc-legend" }, ...FC_MARKS.filter(([s]) => s !== "a" || seen.has("a")).map(([s, cls, label]) =>
    el("span", { class: "fc-key" }, el("span", { class: `fc-c fc-${cls}`, text: s }), label)),
    el("span", { class: "fc-key" }, el("span", { class: "fc-c fc-none fc-noted" }), "มีสาเหตุ / การแก้ไข"));
}

function fcOthers(g) {
  if (!(g.others || []).length) return null;
  return el("section", { class: "card fc-card" }, el("h3", { text: "งานอื่นที่มีคนโพสต์ (ไม่นับขาด)" }),
    el("div", { class: "fc-scroll" }, el("table", { class: "fleet fc-others" },
      el("thead", {}, el("tr", {}, ...["เวลา", "งาน", "ผู้โพสต์", "สถานะ"].map((t) => el("th", { text: t })))),
      el("tbody", {}, ...g.others.map((o) => el("tr", {},
        el("td", { class: "num", text: o.done_at ? fcWhen(o.done_at) : fcDMY(o.day) }),
        el("td", { text: `${o.name}${o.task_status_label ? ` (${o.task_status_label})` : ""}` }),
        el("td", { text: o.poster || "" }),
        el("td", {}, o.status === "pending"
          ? el("button", { class: "linkbtn", type: "button", text: `${o.status_label} ›`, onclick: () => goHash(fcHash("queue")) })
          : o.status_label)))))));
}

// ------------------------------------------------------------------ the cell detail (a dialog over the grid)
function fcCellDlg() {
  let dlg = $("fcCellDlg");
  if (!dlg) {
    dlg = el("dialog", { id: "fcCellDlg", class: "wide fc-dlg" });
    document.body.append(dlg);
    dlg.addEventListener("close", () => { fc.cell = null; });
  }
  return dlg;
}

function fcOpenCell(row, day) {
  fc.cell = { task: row.task, area: row.area || "", label: row.label, every: row.every, day, data: null };
  fcLoadCell();
}

// the grid's own cell of that day (null when the day is in another month)
function fcGridCell(task, area, day) {
  const row = fc.grid && fc.grid.rows.find((r) => r.task === task && (r.area || "") === area);
  return row ? row.cells.find((c) => c.d === day) || null : null;
}

async function fcLoadCell() {
  const cur = fc.cell;
  if (!cur) return;
  const seq = ++fc.cellSeq;
  const dlg = fcCellDlg();
  fill(dlg, fcCellHead(cur), el("p", { class: "muted", text: "กำลังโหลด…" }));
  if (!dlg.open) dlg.showModal();
  let data;
  try { data = await api(`/api/foh-clean/cell?${new URLSearchParams({ task: cur.task, area: cur.area, day: cur.day })}`); }
  catch (err) { if (seq === fc.cellSeq) fill(dlg, fcCellHead(cur), el("p", { class: "error", text: err.message }), fcCellClose(dlg)); return; }
  if (seq !== fc.cellSeq || fc.cell !== cur) return;
  cur.data = data;
  fcPaintCell();
}

function fcCellHead(cur) {
  const today = fc.grid ? fc.grid.today : "";
  const go = (n) => { fc.cell.day = fcAddDay(fc.cell.day, n); fcLoadCell(); };
  return el("div", { class: "fc-dlg-head" },
    el("h3", { text: `${cur.label} - ${fcDMY(cur.day)}` }), el("span", { class: "grow" }),
    el("button", { class: "btn small", type: "button", text: `‹ ${fcDMY(fcAddDay(cur.day, -1))}`, disabled: cur.day <= FC_LINE_SINCE, onclick: () => go(-1) }),
    el("button", { class: "btn small", type: "button", text: `${fcDMY(fcAddDay(cur.day, 1))} ›`, disabled: !!today && cur.day >= today, onclick: () => go(1) }));
}
const fcCellClose = (dlg) => el("div", { class: "dialog-actions" }, el("button", { class: "btn", type: "button", text: "ปิด", onclick: () => dlg.close() }));

function fcPaintCell() {
  const cur = fc.cell, d = cur.data, dlg = fcCellDlg();
  const c = fcGridCell(cur.task, cur.area, cur.day);
  const done = d.records.some((r) => r.status === "confirmed" || (r.status === "pending" && r.source !== "photo_ai"));
  const state = c ? fcMarkOf(c.s) : null;
  const err = el("p", { class: "error", hidden: true });
  const fail = (e) => { err.hidden = false; err.textContent = e.message; };
  const after = () => { fcLoadCell(); fcLoadGrid(true).then(() => { if (fc.cell === cur && cur.data) fcPaintCell(); }); };
  const parts = [fcCellHead(cur),
    el("p", { class: "muted small" }, state ? el("span", { class: `fc-c fc-${state[1]} fc-inline`, text: c.s || "" }) : null, state ? ` ${state[2]}` : "",
      d.every > 1 ? `${state ? " · " : ""}ภายใน ${d.every} วัน` : `${state ? " · " : ""}ทุกวัน`,
      d.status && d.status !== "now" ? ` · สถานะงาน: ${FC_STATUS[d.status] || d.status} (ไม่นับขาด)` : ""),
    err];
  parts.push(d.records.length ? el("div", { class: "fc-recs" }, ...d.records.map((r) => fcCellRec(r, after, fail)))
    : el("p", { class: "muted", text: "ไม่มีโพสต์ของวันนี้" }));
  if (d.every > 1) parts.push(el("p", { class: "small" }, el("b", { text: "ทำล่าสุด: " }), d.recent.length ? d.recent.map(fcDMY).join(" · ") : "ยังไม่เคยมีบันทึก"));
  if (!done) {
    parts.push(fcManualForm(cur, after, fail));
    parts.push(fcMissForm(cur, d.miss, after, fail));
  } else if (d.miss && (d.miss.cause || d.miss.fix || d.miss.excused)) {
    parts.push(fcMissForm(cur, d.miss, after, fail));
  }
  parts.push(fcCellClose(dlg));
  fill(dlg, ...parts);
}

function fcCellRec(r, after, fail) {
  const act = async (action, body = {}, ask = "") => {
    if (ask && !confirm(ask)) return;
    try { await api(`/api/foh-clean/records/${r.id}`, jsonOpts("POST", { action, ...body })); after(); } catch (e) { fail(e); }
  };
  const rejectBox = el("div", { class: "fc-inline-form", hidden: true });
  const btns = [];
  if (r.status === "pending") {
    btns.push(el("button", { class: "btn small primary", type: "button", text: "ยืนยัน", disabled: !fcCanConfirm(r),
      title: fcCanConfirm(r) ? "" : "เลือกงาน / จุดในหน้ารอตรวจก่อน", onclick: () => act("confirm") }));
    btns.push(el("button", { class: "btn small danger", type: "button", text: "ไม่ผ่าน…", onclick: () => { rejectBox.hidden = !rejectBox.hidden; } }));
    fill(rejectBox, fcRejectForm((reason, fix) => act("reject", { reason, fix })));
  } else if (r.source === "owner" && r.status === "confirmed") {
    btns.push(el("button", { class: "btn small danger", type: "button", text: "ยกเลิกที่ติ๊กเอง", onclick: () => act("void", {}, "ยกเลิกรายการที่ติ๊กเองนี้?") }));
  } else if (r.status === "confirmed" || r.status === "rejected") {
    btns.push(el("button", { class: "btn small", type: "button", text: "เปิดใหม่ (กลับไปรอตรวจ)", onclick: () => act("reopen") }));
  }
  return el("div", { class: `fc-rec fc-rec-${r.status}` },
    fcRecHead(r, false),
    r.decided_at ? el("p", { class: "muted small", text: `${r.status_label} ${fcWhen(r.decided_at)}${r.decided_by ? ` โดย${r.decided_by}` : ""}` }) : null,
    r.status === "rejected" ? el("p", { class: "small" }, el("b", { text: "เหตุผล: " }), r.reason || "-", r.fix ? ` · การแก้ไข: ${r.fix}` : "") : null,
    (r.photos || []).some((p) => !p.detached) ? el("div", { class: "fc-thumbs" }, ...r.photos.filter((p) => !p.detached).map(fcThumb)) : null,
    btns.length ? el("div", { class: "fc-acts" }, ...btns) : null, rejectBox);
}

// one line about a record: time, poster, caption, item and points, and what needs a look
function fcRecHead(r, withTask = true) {
  const badges = [];
  if (r.source === "owner") badges.push(["ok", "เจ้าของติ๊กเอง"]);
  if (r.no_photo && r.source === "line") badges.push(["warn", "แจ้งไม่มีรูป"]);
  if (r.waiting_file) badges.push(["", "รอไฟล์จากไลน์"]);
  if (r.source === "photo_ai") badges.push(["", "AI เห็น"]);
  const sorted = r.status === "pending" ? (r.photos || []).filter((p) => p.sorted_out).length : 0;
  if (sorted) badges.push(["", `AI เอาออก ${sorted} รูป`]);
  if (r.task_key && r.area_unknown) badges.push(["warn", "ไม่รู้ว่าจุดไหน"]);
  if (r.task_status && r.task_status !== "now") badges.push(["", `${r.task_status_label} (ไม่นับขาด)`]);
  for (const f of r.flags || []) badges.push(["bad", FC_FLAGS[f] || f]);
  const who = r.worker_name && r.worker_name !== r.poster ? `${r.poster} (ผู้ทำ ${r.worker_name})` : r.poster;
  return el("div", { class: "fc-rec-head" },
    el("span", { class: "fc-time", text: fcHM(r.done_at) || "--:--" }),
    el("span", { class: "fc-poster", text: who || "" }),
    r.caption ? el("span", { class: "fc-caption", text: `“${r.caption}”` }) : null,
    withTask && r.task_key ? el("span", { class: "fc-task", text: [r.task_name, fcAreaText(r)].filter(Boolean).join(" · ") }) : null,
    !withTask && r.points && r.points.length && !r.area_unknown ? el("span", { class: "muted small", text: fcAreaText(r) }) : null,
    ...badges.map(([cls, t]) => el("span", { class: `badge ${cls}`.trim(), text: t })),
    r.note ? el("span", { class: "fc-note small", text: `หมายเหตุ: ${r.note}` }) : null);
}

function fcRejectForm(save) {
  const reason = el("input", { type: "text", placeholder: "เหตุผล (ต้องใส่) เช่น รูปเก่า, ไม่ใช่ห้องน้ำ, ไม่เห็นว่าเปลี่ยนน้ำ", maxlength: "300" });
  const fix = el("input", { type: "text", placeholder: "การแก้ไข ป้องกัน (ถ้ามี)", maxlength: "300" });
  return el("div", { class: "fc-form" }, reason, fix, el("button", { class: "btn small danger", type: "button", text: "บันทึกว่าไม่ผ่าน", onclick: () => {
    if (!reason.value.trim()) { reason.focus(); reason.setCustomValidity("ใส่เหตุผลที่ไม่ผ่าน"); reason.reportValidity(); return; }
    save(reason.value.trim(), fix.value.trim());
  } }));
}

function fcWorkerSelect(value) {
  const emps = (fc.queue && fc.queue.employees) || [];
  const sel = el("select", { class: "fc-worker", "aria-label": "ผู้ทำ" }, el("option", { value: "", text: "— ไม่ระบุผู้ทำ —" }),
    ...emps.map((e) => el("option", { value: e.id, text: e.code ? `${e.name} (${e.code})` : e.name })));
  sel.value = value || "";
  return sel;
}

// เจ้าของติ๊กเอง: a job done with no post; a note is required (M on screen, / on the print)
function fcManualForm(cur, after, fail) {
  const note = el("input", { type: "text", placeholder: "หมายเหตุ (ต้องใส่) เช่น ทำแล้ว เขียนบนรูป ไม่ได้พิมพ์ข้อความ", maxlength: "500" });
  const worker = fcWorkerSelect("");
  if (!fc.queue) fcEnsureLists().then(() => { if (fc.queue && worker.isConnected) worker.replaceWith(fcWorkerSelect(worker.value)); });
  const box = el("details", { class: "fc-more" }, el("summary", { text: "ติ๊กเอง: ทำแล้วแต่ไม่มีโพสต์…" }),
    el("div", { class: "fc-form" }, note, worker, el("button", { class: "btn small primary", type: "button", text: "บันทึกว่าทำแล้ว", onclick: async () => {
      if (!note.value.trim()) { note.setCustomValidity("ใส่หมายเหตุว่าทำแล้วอย่างไร"); note.reportValidity(); note.setCustomValidity(""); return; }
      const w = box.querySelector(".fc-worker");
      const body = { task: cur.task, day: cur.day, note: note.value.trim(), ...(cur.area ? { areas: [cur.area] } : {}), ...(w && w.value ? { worker_id: w.value } : {}) };
      try { await api("/api/foh-clean/manual", jsonOpts("POST", body)); after(); } catch (e) { fail(e); }
    } })));
  return box;
}

// สาเหตุ / การแก้ไข ป้องกัน of a missed cell (printed in the problem table) and ไม่ต้องทำวันนี้ (no home warning; it still prints X)
function fcMissForm(cur, miss, after, fail) {
  const m = miss || {};
  const cause = el("input", { type: "text", placeholder: "สาเหตุ เช่น ไฟตก เครื่องดับ", maxlength: "300", value: m.cause || "" });
  const fix = el("input", { type: "text", placeholder: "การแก้ไข ป้องกัน", maxlength: "300", value: m.fix || "" });
  const excused = el("input", { type: "checkbox", checked: !!m.excused });
  return el("details", { class: "fc-more", open: !!(m.cause || m.fix || m.excused) }, el("summary", { text: "บันทึกปัญหา (สาเหตุ / การแก้ไข) · ไม่ต้องทำวันนี้" }),
    el("div", { class: "fc-form" }, cause, fix,
      el("label", { class: "fc-check" }, excused, " ไม่ต้องทำวันนี้ (ไม่เตือนในหน้าแรก แต่ยังพิมพ์ X เพราะไม่ได้ทำ)"),
      el("button", { class: "btn small", type: "button", text: "บันทึก", onclick: async () => {
        try {
          await api("/api/foh-clean/miss", jsonOpts("PUT", { task: cur.task, area: cur.area, day: cur.day, cause: cause.value.trim(), fix: fix.value.trim(), excused: excused.checked }));
          after();
        } catch (e) { fail(e); }
      } })));
}

// the item list and the employees come with the queue; the cell detail's worker picker needs them too
async function fcEnsureLists() {
  if (fc.queue) return fc.queue;
  try { const q = await api("/api/foh-clean/queue"); if (q && q.ready !== false) fc.queue = q; } catch (e) { /* the picker stays without names */ }
  return fc.queue;
}

// ------------------------------------------------------------------ รอตรวจ: the confirm queue
async function fcLoadQueue(quiet = false) {
  const q = await fcGet("/api/foh-clean/queue", "queue", quiet);
  if (!q) return;
  fc.queue = q;
  fcSyncSel(q.records);
  fcPaintQueue();
}

function fcPaintQueue() {
  const q = fc.queue;
  fcPaintTabs();
  const counts = fcCounts(q.records);
  if (!FC_FILTERS.some(([k, , n]) => k === fc.filter && (k === "all" || counts[n]))) fc.filter = "all";
  const shown = fcFiltered(q.records, fc.filter);
  const chosen = shown.filter((r) => fc.sel.has(r.id) && fcCanConfirm(r));
  const bulk = el("button", { class: "btn primary", type: "button", text: `ยืนยันที่เลือก (${chosen.length})`, disabled: !chosen.length,
    onclick: (e) => fcBulk(e.currentTarget, chosen.map((r) => r.id)) });
  const filters = el("div", { class: "fc-filters" }, el("span", { class: "muted small", text: "แสดง:" }),
    ...FC_FILTERS.filter(([k, , n]) => k === "all" || counts[n]).map(([k, label, n]) => el("button", {
      class: `chip${fc.filter === k ? " fc-chip-on" : ""}`, type: "button", "aria-pressed": String(fc.filter === k),
      text: k === "all" ? label : `${label} ${counts[n]}`, onclick: () => { fc.filter = k; fcPaintQueue(); } })));
  const head = el("div", { class: "fc-bar" }, el("b", { class: "fc-month", text: `รอตรวจ ${counts.pending}` }), bulk, el("span", { class: "grow" }), filters);
  const note = fc.note ? el("p", { class: "ok-text small fc-flash", text: fc.note }) : null;
  const tip = el("p", { class: "muted small", text: "ติ๊กไว้ให้แล้วเฉพาะรายการที่รูปมาครบและรู้ว่างานไหน จุดไหน · แจ้งไม่มีรูป, ไม่รู้ว่างานอะไร และรอไฟล์ ต้องดูแยกทีละรายการ" });
  const groups = fcGroups(shown).map((grp) => fcDayGroup(grp));
  fill($("fcBody"), el("section", { class: "card fc-card" }, head, note, tip,
    groups.length ? el("div", { class: "fc-groups" }, ...groups) : el("p", { class: "muted", text: "ไม่มีรายการรอตรวจ" })),
    (q.flagged || []).length ? fcFlaggedCard(q.flagged) : null);
}

function fcDayGroup(grp) {
  const can = grp.records.filter(fcCanConfirm);
  const all = can.length && can.every((r) => fc.sel.has(r.id));
  return el("div", { class: "fc-day" },
    el("div", { class: "fc-day-head" }, el("b", { text: grp.label }), el("span", { class: "muted small", text: `${grp.records.length} รายการ` }), el("span", { class: "grow" }),
      can.length ? el("button", { class: "btn small", type: "button", text: all ? "ไม่เลือกทั้งวัน" : "เลือกทั้งวัน", onclick: () => {
        for (const r of can) { if (all) fc.sel.delete(r.id); else fc.sel.add(r.id); }
        fcPaintQueue();
      } }) : null),
    ...grp.records.map(fcQueueRec));
}

function fcQueueRec(r) {
  const err = el("p", { class: "error small", hidden: true });
  const fail = (e) => { err.hidden = false; err.textContent = e.message; };
  const act = (action, body = {}) => fcQueueAct(r, action, body, fail);
  const needsPick = !r.task_key || (r.points.length && r.area_unknown);
  const open = needsPick || fc.open.has(r.id);
  const box = el("input", { type: "checkbox", class: "fc-tick", checked: fc.sel.has(r.id), disabled: !fcCanConfirm(r), "aria-label": "เลือกรายการนี้",
    title: fcCanConfirm(r) ? "" : "เลือกงาน / จุดก่อน", onchange: (e) => { if (e.target.checked) fc.sel.add(r.id); else fc.sel.delete(r.id); fcPaintQueue(); } });
  const rejectBox = el("div", { class: "fc-inline-form", hidden: true }, fcRejectForm((reason, fix) => act("reject", { reason, fix })));
  const noteBox = el("div", { class: "fc-inline-form", hidden: true });
  const noteIn = el("input", { type: "text", maxlength: "500", value: r.note || "", placeholder: "หมายเหตุ" });
  fill(noteBox, el("div", { class: "fc-form" }, noteIn, el("button", { class: "btn small", type: "button", text: "บันทึกหมายเหตุ", onclick: () => act("note", { note: noteIn.value.trim() }) })));
  const acts = el("div", { class: "fc-acts" },
    el("button", { class: "btn small primary", type: "button", text: "ยืนยัน", disabled: !fcCanConfirm(r), onclick: () => act("confirm") }),
    el("button", { class: "btn small danger", type: "button", text: "ไม่ผ่าน…", onclick: () => { rejectBox.hidden = !rejectBox.hidden; } }),
    el("button", { class: "btn small", type: "button", text: "หมายเหตุ", onclick: () => { noteBox.hidden = !noteBox.hidden; } }),
    !needsPick ? el("button", { class: "btn small", type: "button", text: open ? "ซ่อนการแก้ไข" : "แก้งาน / จุด / เวลา / ผู้ทำ", onclick: () => {
      if (fc.open.has(r.id)) fc.open.delete(r.id); else fc.open.add(r.id);
      fcPaintQueue();
    } }) : null,
    !r.task_key ? el("button", { class: "btn small", type: "button", text: "ไม่ใช่งานทำความสะอาด", onclick: () => act("dismiss") }) : null);
  return el("div", { class: `fc-rec${fc.sel.has(r.id) ? " fc-sel" : ""}` },
    el("div", { class: "fc-rec-top" }, box, fcRecHead(r)),
    open ? fcEditBox(r, act, fail) : null,
    fcQueuePhotos(r, act),
    acts, rejectBox, noteBox, err);
}

// งาน, จุด, เวลาทำ, ผู้ทำ: every change is saved at once (edit); confirming is a separate click
function fcEditBox(r, act, fail) {
  const tasks = (fc.queue && fc.queue.tasks) || [];
  const task = el("select", { "aria-label": "งาน" }, el("option", { value: "", text: "— เลือกงาน —" }),
    ...tasks.map((t) => el("option", { value: t.key, text: `${t.name}${t.status !== "now" ? ` (${FC_STATUS[t.status] || t.status})` : ""}` })));
  task.value = r.task_key || "";
  task.addEventListener("change", () => { if (task.value) act("edit", { task_key: task.value }); });
  const pts = (r.points || []).map((a) => el("label", { class: "fc-check" },
    el("input", { type: "checkbox", value: a, checked: !r.area_unknown && (r.areas || []).includes(a) }), ` ${a}`));
  const ptsBox = pts.length ? el("span", { class: "fc-pts" }, ...pts) : null;
  if (ptsBox) ptsBox.addEventListener("change", () => {
    const areas = [...ptsBox.querySelectorAll("input:checked")].map((i) => i.value);
    if (!areas.length) { fail(new Error("เลือกอย่างน้อย 1 จุด")); return; }
    act("edit", { areas });
  });
  const b = fcBkk(r.done_at) || { day: r.day || "", hm: "" };
  const day = el("input", { type: "date", value: b.day, "aria-label": "วันที่ทำ" });
  const hm = el("input", { type: "text", class: "fc-hm", value: b.hm, inputmode: "numeric", placeholder: "ชช:นน", maxlength: "5", "aria-label": "เวลาทำ (24 ชม.)" });
  const worker = fcWorkerSelect(r.worker_id);
  worker.addEventListener("change", () => act("edit", { worker_id: worker.value || null }));
  return el("div", { class: "fc-edit" },
    el("div", { class: "fc-field" }, el("span", { class: "muted small", text: "งาน" }), task),
    ptsBox ? el("div", { class: "fc-field" }, el("span", { class: "muted small", text: "จุด" }), ptsBox) : null,
    el("div", { class: "fc-field" }, el("span", { class: "muted small", text: `เวลาทำ (${FC_FROM[r.done_at_from] || "เวลาโพสต์"})` }),
      el("span", { class: "fc-when" }, day, hm, el("button", { class: "btn small", type: "button", text: "บันทึกเวลา", onclick: () => {
        const t = fcParseHM(hm.value);
        if (!day.value || !t) { fail(new Error("ใส่วันที่และเวลาให้ครบ (เวลาแบบ 24 ชม. เช่น 21:30)")); return; }
        act("edit", { done_at: `${day.value}T${t}` });
      } }))),
    el("div", { class: "fc-field" }, el("span", { class: "muted small", text: "ผู้ทำ" }), worker));
}

// the record's photos; untick one to take it off, + เพิ่มรูปจากวันนี้ for a photo the reader did not attach
function fcQueuePhotos(r, act) {
  const photos = r.photos || [];
  const picker = el("div", { class: "fc-picker", hidden: true });
  const items = photos.map((p) => el("div", { class: `fc-ph${p.detached ? " fc-detached" : ""}` }, fcThumb(p),
    el("label", { class: "fc-check fc-use small", title: p.detached ? "ใส่รูปนี้คืน" : "ติ๊กออกเพื่อเอารูปนี้ออกจากรายการ" },
      el("input", { type: "checkbox", checked: !p.detached, onchange: (e) => act(e.target.checked ? "attach" : "detach", { line_row_id: p.line_row_id }) }),
      p.unsent ? "ถูกยกเลิกในไลน์" : p.sorted_out ? "AI เอาออก" : p.attached_by === "owner" ? "เพิ่มเอง" : ""),
    p.sorted_out ? el("span", { class: "muted small fc-sorted", text: FC_SORTED[p.sorted_out] || "" }) : null));
  const add = el("button", { class: "btn small", type: "button", text: "+ เพิ่มรูปจากวันนี้", onclick: () => {
    picker.hidden = !picker.hidden;
    if (!picker.hidden) fcLoadPicker(r, picker, act);
  } });
  return el("div", { class: "fc-photos" },
    items.length ? el("div", { class: "fc-thumbs" }, ...items) : el("span", { class: "muted small", text: "ไม่มีรูป" }), add, picker);
}

async function fcLoadPicker(r, box, act) {
  fill(box, el("p", { class: "muted small", text: "กำลังโหลดรูปของวันนี้…" }));
  let d;
  try { d = await api(`/api/foh-clean/day-photos?${new URLSearchParams({ day: r.day, poster: r.line_user_id || r.poster || "" })}`); }
  catch (err) { fill(box, el("p", { class: "error small", text: err.message })); return; }
  const have = new Set((r.photos || []).filter((p) => !p.detached).map((p) => p.line_row_id));
  const list = (d.photos || []).filter((p) => !have.has(p.line_row_id));
  if (!list.length) { fill(box, el("p", { class: "muted small", text: "ไม่มีรูปอื่นของวันนี้ในกลุ่ม" })); return; }
  fill(box, el("p", { class: "muted small", text: `รูปของวันที่ ${fcDMY(d.day)} (04:00 - 04:00) คนที่โพสต์ข้อความนี้ก่อน · กดเพิ่มเพื่อใส่ในรายการนี้` }),
    el("div", { class: "fc-thumbs" }, ...list.map((p) => el("div", { class: `fc-ph${p.same_poster ? " fc-same" : ""}` }, fcThumb(p),
      el("span", { class: "muted small", text: `${fcHM(p.at)} ${p.poster || ""}` }),
      el("button", { class: "btn small", type: "button", text: "เพิ่ม", onclick: () => act("attach", { line_row_id: p.line_row_id }) })))));
}

// after an await: is this tab still the one on screen? (an answer that comes late never paints over another tab)
const fcOnTab = (tab) => fc.tab === tab && !$("fohCleanView").hidden;

// a decision or a change on one record: the record comes back as the page shows it and takes its place (a decided one leaves)
async function fcQueueAct(r, action, body, fail) {
  let out;
  try { out = await api(`/api/foh-clean/records/${r.id}`, jsonOpts("POST", { action, ...body })); }
  catch (e) { fail(e); return; }
  const q = fc.queue;
  if (!q) return;
  q.records = q.records.filter((x) => x.id !== r.id);
  q.flagged = (q.flagged || []).filter((x) => x.id !== r.id);
  if (out.status === "pending") q.records.push(out);
  else if ((out.flags || []).length && (out.status === "confirmed" || out.status === "rejected")) q.flagged.push(out);
  if (out.status !== "pending") { fc.sel.delete(r.id); fc.open.delete(r.id); }
  fc.note = { confirm: "ยืนยันแล้ว 1 รายการ", reject: "บันทึกว่าไม่ผ่านแล้ว", dismiss: "ย้ายออกแล้ว (ไม่ใช่งานทำความสะอาด)", attach: "เพิ่มรูปแล้ว",
    detach: "เอารูปออกแล้ว", edit: "แก้แล้ว", note: "บันทึกหมายเหตุแล้ว", ack: "รับทราบแล้ว", reopen: "เปิดใหม่แล้ว กลับไปรอตรวจ" }[action] || "";
  fc.grid = null;
  if (!fcOnTab("queue")) return;                   // the owner moved to another tab meanwhile: painted when รอตรวจ opens again
  fcPaintQueue();
}

async function fcBulk(btn, ids) {
  if (!ids.length) return;
  btn.disabled = true;
  let res;
  try { res = await api("/api/foh-clean/records/bulk", jsonOpts("POST", { ids })); }
  catch (err) { btn.disabled = false; alert(err.message); return; }
  fc.note = fcSkippedText(res);
  fc.grid = null;
  fcLoadQueue(true);
}

// decided records whose caption or a photo was unsent in LINE afterwards: looked at (รับทราบ) or opened again
function fcFlaggedCard(flagged) {
  return el("section", { class: "card fc-card" }, el("h3", { text: `ตัดสินแล้ว แต่มีการยกเลิกข้อความ / รูปในไลน์ (${flagged.length})` }),
    ...flagged.map((r) => {
      const err = el("p", { class: "error small", hidden: true });
      const fail = (e) => { err.hidden = false; err.textContent = e.message; };
      return el("div", { class: "fc-rec" }, fcRecHead(r),
        el("p", { class: "muted small", text: `${r.status_label} · ${fcDMY(r.day)}` }),
        el("div", { class: "fc-acts" },
          el("button", { class: "btn small", type: "button", text: "รับทราบ", onclick: () => fcQueueAct(r, "ack", {}, fail) }),
          el("button", { class: "btn small", type: "button", text: "เปิดใหม่ (กลับไปรอตรวจ)", onclick: () => fcQueueAct(r, "reopen", {}, fail) })), err);
    }));
}

// ------------------------------------------------------------------ รายการงาน: the items, เริ่มนับ and the backfill
async function fcLoadTasks() {
  const seq0 = fc.seq + 1;
  const t = await fcGet("/api/foh-clean/tasks", "tasks");
  if (!t) return;
  if (fc.seq !== seq0 || fc.tab !== "tasks") return;
  fc.tasks = t;
  fcPaintTasks();
}

function fcPaintTasks() {
  const t = fc.tasks;
  const order = (st) => { const i = FC_STATUS_ORDER.indexOf(st); return i < 0 ? 99 : i; };
  const tasks = [...t.tasks].sort((a, b) => order(a.status) - order(b.status) || (a.no || 0) - (b.no || 0));
  const body = el("tbody", {}, ...tasks.flatMap((x) => fcTaskRow(x)));
  fill($("fcBody"),
    el("section", { class: "card fc-card" }, el("h3", { text: `รายการงาน (${tasks.length})` }),
      el("p", { class: "muted small", text: "เปลี่ยนสถานะได้เอง โดยเริ่มตั้งแต่วันนี้หรือหลังจากนี้ (ไม่ย้อนหลัง เดือนที่พิมพ์ไปแล้วจึงพิมพ์ออกมาเหมือนเดิม) · เปลี่ยนกติกา เพิ่มจุด หรือคำในข้อความ ให้แจ้งขอเปลี่ยน" }),
      el("div", { class: "fc-scroll" }, el("table", { class: "fleet fc-tasks" },
        el("thead", {}, el("tr", {}, ...["#", "งาน", "ความถี่", "จุด", "สถานะ", "ตั้งแต่", ""].map((h) => el("th", { text: h })))), body))),
    el("p", { class: "muted small" }, "วันเริ่มนับ และการอ่านข้อความย้อนหลังจากกลุ่มไลน์ อยู่ที่ ", el("a", { href: "#settings/clean", text: "ตั้งค่า › ทำความสะอาดหน้าโรง" })));
}

// one item: its row, and under it (when เปลี่ยนสถานะ is pressed) a full-width row to pick the status and the day it starts
function fcTaskRow(x) {
  const today = fc.tasks.today || "";
  const later = (x.history || []).filter((h) => h.from_day > today);
  const past = (x.history || []).filter((h) => h.from_day <= today);
  const edit = el("tr", { class: "fc-editrow", hidden: true });
  const sel = el("select", { "aria-label": "สถานะ" }, ...Object.entries(fc.tasks.statuses || FC_STATUS).map(([k, v]) => el("option", { value: k, text: v })));
  sel.value = x.status;
  const from = el("input", { type: "date", value: today, min: today, "aria-label": "เริ่มวันที่" });
  const err = el("p", { class: "error small", hidden: true });
  fill(edit, el("td"), el("td", { colspan: "6" }, el("div", { class: "fc-form" }, el("span", { class: "small", text: `${x.name}: สถานะ` }), sel,
    el("span", { class: "small", text: "ตั้งแต่" }), from,
    el("button", { class: "btn small primary", type: "button", text: "บันทึก", onclick: async (e) => {
      const btn = e.currentTarget;
      btn.disabled = true;
      try {
        const got = await api("/api/foh-clean/tasks", jsonOpts("PUT", { task: x.key, status: sel.value, from_day: from.value }));
        const i = fc.tasks.tasks.findIndex((y) => y.key === x.key);
        if (i >= 0) fc.tasks.tasks[i] = got;
        fc.grid = null; fc.queue = null;
        if (fcOnTab("tasks")) fcPaintTasks();
      } catch (er) { err.hidden = false; err.textContent = er.message; btn.disabled = false; }
    } }),
    el("button", { class: "btn small", type: "button", text: "ยกเลิก", onclick: () => { edit.hidden = true; } })), err));
  const tr = el("tr", { class: x.status === "now" ? "" : "fc-off" },
    el("td", { class: "num", text: String(x.no || "") }),
    el("td", { title: (x.words || []).length ? `คำในข้อความ: ${x.words.join(" · ")}` : "" }, el("span", { text: x.name }),
      past.length > 1 ? el("div", { class: "muted small", text: `เดิม: ${past.slice(0, -1).map((h) => `${h.status_label} ตั้งแต่ ${fcDMY(h.from_day)}`).join(" · ")}` }) : null,
      later.length ? el("div", { class: "small fc-next", text: `จะเปลี่ยน: ${later.map((h) => `${h.status_label} ตั้งแต่ ${fcDMY(h.from_day)}`).join(" · ")}` }) : null),
    el("td", { class: "fc-nowrap", text: x.freq }),
    el("td", { class: "fc-nowrap", text: (x.points || []).map((p) => p.area).filter(Boolean).join(" / ") || "-" }),
    el("td", {}, el("span", { class: `badge${x.status === "now" ? " ok" : ""}`, text: x.status_label || "-" })),
    el("td", { class: "num", text: fcDMY(x.since) }),
    el("td", {}, el("button", { class: "btn small", type: "button", text: "เปลี่ยนสถานะ", onclick: () => { edit.hidden = !edit.hidden; } })));
  return [tr, edit];
}

function fcScanText(scan) {
  if (!scan) return "";
  if (scan.running) return `กำลังอ่านข้อความ${scan.since ? ` ตั้งแต่ ${fcDMY(String(scan.since).slice(0, 10))}` : ""}…`;
  if (scan.error) return `อ่านครั้งล่าสุดไม่สำเร็จ: ${scan.error}`;
  if (!scan.finished_at) return "ยังไม่ได้อ่านตั้งแต่เปิดเซิร์ฟเวอร์ (ระบบอ่านข้อความ 48 ชั่วโมงล่าสุดเองทุก 5 นาที)";
  const r = scan.result || {};
  const nums = r.ready === false ? "ยังไม่ได้รัน schema_v117.sql" : r.skipped ? "ยังไม่ได้ตั้งกลุ่มไลน์"
    : `ข้อความ ${r.rows || 0} · รายการใหม่ ${r.new || 0} · ปรับ ${r.updated || 0} · เพิ่มรูป ${r.photos_added || 0} · ยกเลิก ${r.voided || 0}`;
  return `อ่านล่าสุด ${fcWhen(scan.finished_at)}${scan.since ? ` (ตั้งแต่ ${fcDMY(String(scan.since).slice(0, 10))})` : ""} · ${nums}`;
}

function fcSettingsCard() {
  const s = fc.settings || {};
  if (s.error) return el("section", { class: "card fc-card" }, el("p", { class: "error", text: `โหลดการตั้งค่าไม่สำเร็จ: ${s.error}` }));
  const err = el("p", { class: "error small", hidden: true });
  const fail = (e) => { err.hidden = false; err.textContent = e.message; };
  const from = el("input", { type: "date", value: s.count_from || "", min: FC_LINE_SINCE, "aria-label": "เริ่มนับ" });
  const since = el("input", { type: "date", value: FC_LINE_SINCE, min: FC_LINE_SINCE, "aria-label": "อ่านย้อนหลังตั้งแต่" });
  const scanLine = el("p", { class: "small", id: "fcScanLine", text: fcScanText(s.scan) });
  const ps = s.photo_sort || {};
  const sortBox = el("input", { type: "checkbox", checked: !!ps.on, disabled: !ps.ready || !ps.key, onchange: async (e) => {
    try { fc.settings = await api("/api/foh-clean/settings", jsonOpts("PUT", { photo_sort: e.target.checked })); fc.queue = null; fcPaintSettings(); }
    catch (er) { e.target.checked = !e.target.checked; fail(er); }
  } });
  return el("section", { class: "card fc-card" },
    el("div", { class: "fc-field" }, el("b", { text: "เริ่มนับ" }),
      el("span", { class: "muted small", text: "ก่อนวันนี้แสดงเฉพาะที่มีบันทึก ไม่นับขาด · ตั้งแต่วันนี้ ขาด, คำเตือนหน้าแรก และ X ในใบพิมพ์ เริ่มพร้อมกัน" }),
      el("div", { class: "fc-form" }, from, el("button", { class: "btn small", type: "button", text: "บันทึกวันเริ่มนับ", onclick: async () => {
        if (!from.value) { fail(new Error("ใส่วันที่")); return; }
        try { fc.settings = await api("/api/foh-clean/settings", jsonOpts("PUT", { count_from: from.value })); fc.grid = null; fcPaintSettings(); } catch (e) { fail(e); }
      } }))),
    el("div", { class: "fc-field" }, el("b", { text: "กลุ่มไลน์" }),
      el("span", { class: "small", text: s.group_id ? "ตั้งแล้ว (กลุ่มหัวหน้ากะ) · อ่านอย่างเดียว ไม่ส่งอะไรเข้าไลน์" : "ยังไม่ได้ตั้งกลุ่ม — ยังอ่านข้อความไม่ได้" })),
    el("div", { class: "fc-field" }, el("b", { text: "อ่านข้อความย้อนหลัง" }),
      el("span", { class: "muted small", text: "ปกติระบบอ่านเองทุก 5 นาที · ใช้ปุ่มนี้ครั้งแรก (ตั้งแต่ 01/12/2026) หรือเมื่อต้องการอ่านใหม่ · ไม่เปลี่ยนรายการที่ตัดสินแล้ว" }),
      el("div", { class: "fc-form" }, since, el("button", { class: "btn small", type: "button", text: "อ่านใหม่ตั้งแต่วันที่นี้", disabled: !!(s.scan && s.scan.running) || !s.group_id,
        onclick: async (e) => {
          e.currentTarget.disabled = true;
          try {
            const r = await api(`/api/foh-clean/rescan?since=${encodeURIComponent(since.value || FC_LINE_SINCE)}`, { method: "POST" });
            if (!r.started) fail(new Error(r.message || "กำลังทำอยู่"));
          } catch (er) { fail(er); }
          fcPoll(0);
        } })),
      scanLine),
    el("div", { class: "fc-field" }, el("b", { text: "AI คัดรูป" }),
      el("span", { class: "muted small", text: "AI ดูรูปของรายการที่รอตรวจ แล้วเอารูปน้ำแข็งขึ้นรถ และรูปเอกสารการโหลด (ใบเบิก ใบสั่งขาย) ออกจากรายการ · รูปที่เอาออกยังอยู่ ติ๊กกลับได้ · ไม่ยืนยันรายการแทน" }),
      el("label", { class: "fc-check small" }, sortBox, "เปิดใช้"),
      el("span", { class: "small", text: fcSortText(ps) })),
    err);
}

function fcSortText(ps) {
  if (!ps.ready) return "ยังใช้ไม่ได้ — ต้องรันไฟล์ schema_v144.sql ใน Supabase ก่อน";
  if (!ps.key) return "ยังใช้ไม่ได้ — ยังไม่ได้ตั้ง ANTHROPIC_API_KEY";
  const m = ps.month || {};
  return `เดือนนี้ดูแล้ว ${m.looked || 0} รูป · เอาออก ${m.taken_off || 0} รูป`;
}

// ตั้งค่า › ทำความสะอาดหน้าโรง (#settings/clean, on the รายการงาน tab of this page until 22 Dec 2026): settings.js shows the section and
// calls this to fill it
async function fcOpenSettings() {
  fcStopPoll();
  try { fc.settings = await api("/api/foh-clean/settings"); } catch (e) { fc.settings = { ready: true, error: e.message }; }
  fcPaintSettings();
  if (fc.settings.scan && fc.settings.scan.running) fcPoll();
}

function fcPaintSettings() {
  const s = fc.settings || {};
  fill($("fcSetBox"), s.ready === false ? el("p", { class: "error", text: s.message || "ยังใช้ไม่ได้ — ต้องรันไฟล์ schema_v117.sql ใน Supabase ก่อน" }) : fcSettingsCard());
}

const fcSettingsShown = () => !$("settingsView").hidden && !$("stSec_clean").hidden;

// while a scan runs, its line in ตั้งค่า is asked again every 3 s (only while that section is on screen); once it ends the grid and
// the queue are read again the next time they open
function fcStopPoll() { if (fc.pollTimer) { clearTimeout(fc.pollTimer); fc.pollTimer = null; } }
function fcPoll(wait = 3000) {
  fcStopPoll();
  fc.pollTimer = setTimeout(async () => {
    fc.pollTimer = null;
    if (!fcSettingsShown()) return;
    let s;
    try { s = await api("/api/foh-clean/settings"); } catch (e) { return; }
    if (!fcSettingsShown() || !s || s.ready === false) return;
    const was = fc.settings && fc.settings.scan && fc.settings.scan.running;
    fc.settings = s;
    if (s.scan && s.scan.running) { const line = $("fcScanLine"); if (line) line.textContent = fcScanText(s.scan); fcPoll(); return; }
    if (was || wait === 0) { fc.grid = null; fc.queue = null; }
    fcPaintSettings();
  }, wait);
}
