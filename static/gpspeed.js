"use strict";

// ความเร็ว · ติดเครื่อง (#gps=speed[/<start>/<end>[/<branch>]], a tab of เส้นทางรถ, owner only; owner 24 Dec 2026, from a mockup with
// a month of real numbers: "yes looks good"). Which trucks drive over the speed line and how often, and how long the engines run
// while the trucks stand: six headline numbers, a row a truck (sortable, a 12-month line for each), ต้องดู (the findings in words),
// the hours the fast trips set off, the fleet's months, the fastest trips and the longest idling.
// Data: /api/gps/speed (app/gps_speed.py; yesterday is the newest day). The lines and levels are settings: ตั้งค่า › ความเร็ว ·
// ติดเครื่อง (#settings/speed), drawn here by gvOpenSettings from /api/gps/speed/settings.
// A top speed is the top speed of a whole trip (Cartrack says no more), so the page counts trips, not minutes or places.
// เทียบช่วงก่อน is off until asked for (owner: period comparisons are optional, never the default).
// Uses gps.js's helpers (gpDMY, gpDM, gpShiftDay, gpToday, gpValidDay, gpDayLink, gpLoading) and app.js's el / fill / api / showErr.
// Loaded after gps.js: nothing here runs at load time.

const GV_MONTH = ["ม.ค.", "ก.พ.", "มี.ค.", "เม.ย.", "พ.ค.", "มิ.ย.", "ก.ค.", "ส.ค.", "ก.ย.", "ต.ค.", "พ.ย.", "ธ.ค."];
const GV_SVG = "http://www.w3.org/2000/svg";
const GV_SHORT = { "สระบุรี": "สบ", "แก่งคอย": "กค" };
const GV_RATE_BAD = 5;          // trips over the line per 1,000 km: red from here, amber under it
const gv = { start: "", end: "", branch: "", data: null, seq: 0, sort: "over", dir: -1, compare: false, saving: false };

function gvSvg(tag, attrs = {}, ...children) {
  const n = document.createElementNS(GV_SVG, tag);
  for (const [k, v] of Object.entries(attrs)) if (v != null && v !== false) n.setAttribute(k, v);
  for (const c of children) if (c != null) n.append(c);
  return n;
}
const gvN = (v, d = 0) => (v == null ? "-" : Number(v).toLocaleString("en-US", { minimumFractionDigits: d, maximumFractionDigits: d }));
const gvMoney = (v) => Number(v || 0).toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
const gvHM = (min) => (min == null ? "-" : min >= 60 ? `${Math.floor(min / 60)} ชม. ${Math.round(min) % 60} นาที` : `${Math.round(min)} นาที`);
const gvAt = (iso) => `${iso.slice(8, 10)}/${iso.slice(5, 7)} ${iso.slice(11, 16)}`;
const gvMonthName = (m) => GV_MONTH[+m.slice(5, 7) - 1];
function gvLink(s, e, branch = gv.branch) { return `#gps=speed/${s}/${e}${branch ? `/${encodeURIComponent(branch)}` : ""}`; }
function gvLastDays(n) { const end = gpShiftDay(gpToday(), -1); return [gpShiftDay(end, -(n - 1)), end]; }
// the pay month (26th-25th) today is in
function gvPayMonth() {
  const d = new Date(`${gpToday()}T00:00:00Z`);
  if (d.getUTCDate() < 26) d.setUTCMonth(d.getUTCMonth() - 1);
  d.setUTCDate(26);
  const e = new Date(d); e.setUTCMonth(e.getUTCMonth() + 1); e.setUTCDate(25);
  return [d.toISOString().slice(0, 10), e.toISOString().slice(0, 10)];
}
const gvTruck = (vid) => ((gv.data && gv.data.trucks.find((t) => t.vehicle_id === vid)) || {});
const gvTruckName = (t) => `รถ ${t.number || "?"}${t.branch ? ` ${t.branch}` : ""}`;
const gvBr = (t) => el("span", { class: `gv-br${t.branch === "แก่งคอย" ? " kk" : ""}`, title: t.branch || "", text: GV_SHORT[t.branch] || String(t.branch || "-").slice(0, 2) });

// ------------------------------------------------------------------ open / load
function gvOpen(arg) {
  const m = /^(\d{4}-\d{2}-\d{2})\/(\d{4}-\d{2}-\d{2})(?:\/(.+))?$/.exec(arg || "");
  if (m && gpValidDay(m[1]) && gpValidDay(m[2])) {
    gv.start = m[1]; gv.end = m[2];
    try { gv.branch = m[3] ? decodeURIComponent(m[3]) : ""; } catch (_) { gv.branch = ""; }
  } else { [gv.start, gv.end] = gvLastDays(30); gv.branch = ""; }
  $("gpMapBox").hidden = true;
  fill($("gpNotes"));
  gvPaintBar();
  return gvLoad();
}

async function gvLoad() {
  const mine = ++gv.seq;
  fill($("gpBody"), gpLoading("กำลังโหลดความเร็วและการจอดติดเครื่อง…"));
  let r;
  try {
    r = await api(`/api/gps/speed?start=${gv.start}&end=${gv.end}${gv.branch ? `&branch=${encodeURIComponent(gv.branch)}` : ""}`);
  } catch (err) {
    if (mine !== gv.seq || gp.tab !== "speed") return;
    showErr("gpError", `โหลดความเร็วไม่สำเร็จ: ${err.message}`);
    fill($("gpBody"));
    return;
  }
  if (mine !== gv.seq || gp.tab !== "speed") return;
  showErr("gpError", "");
  gv.data = r;
  gvPaintBar();
  gvRender();
}

function gvPaintBar() {
  const d = gv.data;
  const branches = (d && d.branches && d.branches.length ? d.branches : ["สระบุรี", "แก่งคอย"]);
  const seg = el("span", { class: "seg gv-seg", role: "group", "aria-label": "สาขา" },
    ...[["", "ทุกสาขา"], ...branches.map((b) => [b, b])].map(([b, t]) => el("button", {
      class: `segbtn${gv.branch === b ? " active" : ""}`, type: "button", text: t, onclick: () => goHash(gvLink(gv.start, gv.end, b)) })));
  const ranges = [["7 วัน", gvLastDays(7)], ["30 วัน", gvLastDays(30)], ["เดือนนี้", gvPayMonth()], ["3 เดือน", gvLastDays(90)]];
  const chips = ranges.map(([t, [s, e]]) => el("button", {
    class: `chip${gv.start === s && gv.end === e ? " gv-on" : ""}`, type: "button", text: t, title: `${gpDMY(s)} - ${gpDMY(e)}`, onclick: () => goHash(gvLink(s, e)) }));
  const from = el("input", { type: "date", value: gv.start, max: gpToday(), "aria-label": "ตั้งแต่วันที่" });
  const to = el("input", { type: "date", value: gv.end, "aria-label": "ถึงวันที่" });
  const go = () => { if (gpValidDay(from.value) && gpValidDay(to.value)) goHash(gvLink(from.value <= to.value ? from.value : to.value, from.value <= to.value ? to.value : from.value)); };
  from.addEventListener("change", go);
  to.addEventListener("change", go);
  const cmp = el("button", { class: `chip${gv.compare ? " gv-on" : ""}`, type: "button", text: "เทียบช่วงก่อน", "aria-pressed": String(gv.compare),
    onclick: () => { gv.compare = !gv.compare; gvPaintBar(); if (gv.data) gvRender(); } });
  const s = d && d.settings;
  fill($("gpBar"), el("div", { class: "gp-barrow gv-bar" }, seg, ...chips,
    el("span", { class: "gp-dates" }, from, el("span", { class: "muted small gv-to", text: "ถึง" }), to), cmp, el("span", { class: "grow" }),
    el("span", { class: "muted small", text: [d && d.data_to ? `ข้อมูลถึง ${gpDMY(d.data_to)}` : null,
      s ? `เกณฑ์ รถเล็ก ${s.line_small} · รถใหญ่ ${s.line_big} กม./ชม.` : null].filter(Boolean).join(" · ") }),
    el("a", { class: "btn small", href: "#settings/speed", text: "ตั้งค่าเกณฑ์" })));
  fill($("gpLegend"));
}

// ------------------------------------------------------------------ the page
function gvRender() {
  const d = gv.data;
  if (!d.trucks.length) {
    fill($("gpBody"), el("p", { class: "card muted", text: d.data_to ? "ไม่มีรถที่วิ่งในช่วงนี้" : "ยังไม่มีข้อมูล GPS ของช่วงนี้ (เก็บทุกคืน ข้อมูลล่าสุดคือเมื่อวาน)" }));
    return;
  }
  fill($("gpBody"), gvKpis(),
    el("div", { class: "gv-cols" },
      el("div", {}, gvTableCard(), el("div", { class: "gv-cols2" }, gvFastCard(), gvIdleCard())),
      el("div", {}, gvWatchCard(), gvHoursCard(), gvMonthsCard())));
}

function gvKpi(label, value, unit, sub, cls = "", delta = null) {
  return el("div", { class: `kpi ${cls}` }, el("div", { class: "kpi-label", text: label }),
    el("div", { class: "kpi-value" }, value, unit ? el("small", { class: "gv-unit", text: ` ${unit}` }) : null),
    sub ? el("div", { class: "kpi-sub", text: sub }) : null, delta);
}

// against the period before (only when เทียบช่วงก่อน is on): more is worse, so more is red
function gvDelta(cur, prev, digits = 0, unit = "") {
  if (!gv.compare || prev == null) return null;
  const diff = cur == null ? null : Number((cur - prev).toFixed(digits));
  const cls = diff == null || diff === 0 ? "" : diff > 0 ? " gv-bad" : " gv-ok";
  return el("div", { class: `gv-delta${cls}`, text: `ช่วงก่อน ${gvN(prev, digits)}${unit}${diff ? ` (${diff > 0 ? "+" : ""}${gvN(diff, digits)})` : ""}` });
}

function gvKpis() {
  const d = gv.data, t = d.totals, p = d.prev, s = d.settings;
  const every = t.every_day.map((vid) => gvTruckName(gvTruck(vid)));
  const top = t.top ? gvTruck(t.top.vehicle_id) : null;
  const idleCls = t.idle_pct == null ? "" : t.idle_pct >= s.idle_red ? "bad" : t.idle_pct >= s.idle_amber ? "warn" : "ok";
  return el("div", { class: "kpis gv-kpis" },
    gvKpi("เที่ยวที่เร็วเกินเกณฑ์", gvN(t.over), "เที่ยว", `รถเล็ก ${s.line_small}+ ${gvN(t.over_small)} · รถใหญ่ ${s.line_big}+ ${gvN(t.over_big)}`, t.over ? "bad" : "ok",
      gvDelta(t.over, p.over)),
    gvKpi("เร็วเกิน ต่อ 1,000 กม.", t.per_1000 == null ? "-" : gvN(t.per_1000, 1), "เที่ยว", `จาก ${gvN(t.km)} กม. · ${t.trucks} คัน`, "", gvDelta(t.per_1000, p.per_1000, 1)),
    gvKpi("รถที่เร็วเกินทุกวันที่วิ่ง", String(every.length), "คัน", every.length ? every.join(" · ") : "ไม่มี", every.length ? "bad" : "ok"),
    gvKpi("เร็วสุดในช่วงนี้", t.top ? String(t.top.speed) : "-", "กม./ชม.",
      t.top ? `${gvTruckName(top)}${t.top.at ? ` · ${gvAt(t.top.at)}` : ""}` : "", t.top && top.line && t.top.speed >= top.line ? "bad" : "", gvDelta(t.top && t.top.speed, p.top)),
    gvKpi("จอดติดเครื่อง รวม", gvN(t.idle_h), "ชม.", t.idle_pct == null ? "" : `${gvN(t.idle_pct)}% ของเวลาเครื่องติด ${gvN(t.run_h)} ชม.`, idleCls,
      gvDelta(t.idle_pct, p.idle_pct, 1, "%")),
    gvKpi("น้ำมันตอนจอดติดเครื่อง (ประมาณ)", gvN(t.litres), "ลิตร", `${gvMoney(t.baht)} บาท ที่ลิตรละ ${gvMoney(s.fuel_price)}`));
}

// ---- a row a truck
const GV_COLS = [
  ["number", "รถ", ""], ["km", "กม.", "r"], ["over", "เที่ยวเร็วเกิน", "gv-wide"], ["per_1000", "ต่อ\n1,000 กม.", "r"], ["over_more", "", "r"],
  ["days_over", "วันที่\nเร็วเกิน", "r"], ["top", "เร็วสุด\nกม./ชม.", "r"], [null, "12 เดือน", ""], [null, "", "gv-gap"],
  ["idle_h", "ชั่วโมง", "gv-wide"], ["idle_pct", "% ของเวลา\nเครื่องติด", "r"], ["idle_per_day", "ชม.\nต่อวัน", "r"], [null, "12 เดือน", ""],
];

function gvSorted() {
  const k = gv.sort, dir = gv.dir;
  const val = (t) => (k === "number" ? null : t[k]);
  return [...gv.data.trucks].sort((a, b) => {
    if (k === "number") return dir * (String(a.branch || "").localeCompare(String(b.branch || ""), "th") || String(a.number).localeCompare(String(b.number), "th", { numeric: true }));
    const x = val(a), y = val(b);
    if (x == null && y == null) return 0;
    if (x == null) return 1;                                     // what is not known goes last either way
    if (y == null) return -1;
    return dir * (x - y) || (b.over - a.over);
  });
}

function gvTableCard() {
  const d = gv.data, s = d.settings;
  const maxOver = Math.max(1, ...d.trucks.map((t) => t.over)), maxIdle = Math.max(1, ...d.trucks.map((t) => t.idle_h || 0));
  const th = ([key, label, cls]) => {
    const text = key === "over_more" ? `เกินไป\n${s.over_more}+` : label;
    const on = key && gv.sort === key;
    const node = el("th", { class: `${cls}${key ? " gv-sort" : ""}${on ? " on" : ""}`, colspan: cls === "gv-wide" ? "2" : null,
      title: key ? "กดเพื่อเรียง" : null, "aria-sort": on ? (gv.dir < 0 ? "descending" : "ascending") : null },
    ...text.split("\n").flatMap((part, i) => (i ? [el("br"), part] : [part])), on ? (gv.dir < 0 ? " ▾" : " ▴") : null);
    if (key) node.addEventListener("click", () => {
      if (gv.sort === key) gv.dir = -gv.dir; else { gv.sort = key; gv.dir = key === "number" ? 1 : -1; }
      gvRender();
    });
    return node;
  };
  return el("div", { class: "card gv-card" },
    el("div", { class: "gc-cardhead" }, el("h3", { text: gv.branch ? `รายคัน สาขา${gv.branch}` : "รายคัน" }),
      el("span", { class: "muted small", text: "กดหัวตารางเพื่อเรียง · กดแถวเพื่อดูเส้นทางรายวันของคันนั้น" })),
    el("div", { class: "tablewrap" }, el("table", { class: "gv-table" },
      el("thead", {},
        el("tr", {}, el("th", { colspan: "2" }),
          el("th", { class: "gv-g", colspan: "7" }, "ความเร็ว", el("span", { text: "นับเที่ยวที่ความเร็วสูงสุดถึงเกณฑ์" })), el("th", { class: "gv-gap" }),
          el("th", { class: "gv-g", colspan: "5" }, "จอดติดเครื่อง", el("span", { text: "เครื่องติด รถไม่ขยับ" }))),
        el("tr", {}, ...GV_COLS.map(th))),
      el("tbody", {}, ...gvSorted().map((t) => gvRow(t, maxOver, maxIdle))))),
    el("p", { class: "gv-note", text: "ความเร็ว = ความเร็วสูงสุดของแต่ละเที่ยวจาก GPS (ไม่บอกว่าเร็วช่วงไหนของถนน หรือนานเท่าไร) · จอดติดเครื่องรวมเวลาลงของที่ร้านโดยไม่ดับเครื่อง · "
      + "คนขับ = คนขับประจำรถ · จุดท้ายเส้น 12 เดือน: แดง = 3 เดือนล่าสุดแย่ลง เขียว = ดีขึ้น · เส้นขาด = เดือนที่ไม่มีข้อมูล" }),
    gv.data.trucks.some((t) => t.idle_wide) ? el("p", { class: "gv-note gv-note-flag", text: `รถ GPS Universe: ${GV_WIDE_NOTE}` }) : null);
}

const GV_WIDE_NOTE = "จอดติดเครื่องนับจากทุกจุดจอดที่ IceBox เห็น ส่วนรถ Cartrack ใช้ตัวเลขที่ Cartrack รายงาน ซึ่งนับน้อยกว่า "
  + "ตัวเลขสองแบบนี้เทียบกันตรง ๆ ไม่ได้ จึงไม่ลงสีแดง เหลือง เขียว";

function gvBar(v, max, cls) {
  return el("div", { class: "gv-hb" }, v ? el("i", { class: cls, style: `width:${Math.max(3, Math.round(100 * v / max))}%` }) : null);
}

function gvRow(t, maxOver, maxIdle) {
  const s = gv.data.settings;
  const none = (why) => el("span", { class: "muted", title: why, text: "-" });
  const noSpeed = "GPS ของรถคันนี้ยังไม่ส่งความเร็วในช่วงนี้", noIdle = "GPS ของรถคันนี้ยังไม่ส่งสถานะเครื่องยนต์ในช่วงนี้";
  const overCls = !t.over ? "zero" : (t.per_1000 || 0) >= GV_RATE_BAD ? "bad" : "warn";
  const topCls = t.top == null ? "" : t.top >= t.line + s.over_more ? " gv-bad" : t.top >= t.line ? " gv-warn" : "";
  // a GPS Universe truck's idling counts every stop: not Cartrack's measure, so the levels (made for Cartrack's) never colour it
  const pctCls = t.idle_pct == null ? "" : t.idle_wide ? "wide" : t.idle_pct >= s.idle_red ? "bad" : t.idle_pct >= s.idle_amber ? "warn" : "ok";
  const who = [t.plate, t.usage, t.driver].filter(Boolean).join(" · ");
  const prev = (text) => (gv.compare && text && t.prev && t.prev.days ? el("div", { class: "gv-prev", text }) : null);
  const tr = el("tr", { class: "gv-row", tabindex: "0", title: `ดูเส้นทางรายวันของ${gvTruckName(t)}` },
    el("td", { class: "gv-nm" }, gvBr(t), el("b", { text: `รถ ${t.number || "?"}` }), " ", el("span", { class: "muted", text: t.class || "" }),
      t.source === "universe" ? el("span", { class: "gv-src", text: `Universe${t.since ? ` · ตั้งแต่ ${gpDM(t.since)}` : ""}` }) : null,
      el("div", { class: "gv-who", text: who })),
    el("td", { class: "r", text: gvN(t.km) }),
    el("td", { class: `gv-num ${overCls}` }, t.speed_known ? el("b", { text: gvN(t.over) }) : none(noSpeed), prev(`ก่อน ${gvN(t.prev.over)}`)),
    el("td", { class: "gv-bc" }, gvBar(t.over, maxOver, "over")),
    el("td", { class: "r" }, !t.speed_known ? none(noSpeed) : t.over ? gvN(t.per_1000, 1) : el("span", { class: "muted", text: "0" })),
    el("td", { class: "r" }, !t.speed_known ? none(noSpeed) : t.over_more ? gvN(t.over_more) : el("span", { class: "muted", text: "0" })),
    el("td", { class: "r" }, !t.speed_known ? none(noSpeed) : el("span", { class: t.over ? "" : "muted" }, t.over ? el("b", { text: String(t.days_over) }) : "0",
      el("span", { class: "muted", text: `/${t.days_speed}` }))),
    el("td", { class: `r${topCls}` }, t.top == null ? none(noSpeed) : el("b", { text: String(t.top) })),
    el("td", { class: "gv-sp" }, gvSpark(t.months_over, t.trend_over, 12, "เที่ยวต่อ 1,000 กม.")),
    el("td", { class: "gv-gap" }),
    el("td", { class: "gv-num" }, t.idle_known ? el("b", { text: gvN(t.idle_h, 1) }) : none(noIdle)),
    el("td", { class: "gv-bc" }, gvBar(t.idle_h, maxIdle, "idle")),
    el("td", { class: "r" }, t.idle_pct == null ? none(noIdle) : el("span", { class: `gv-pill ${pctCls}`, title: t.idle_wide ? GV_WIDE_NOTE : "", text: `${gvN(t.idle_pct)}%` }),
      prev(t.prev && t.prev.idle_pct != null ? `ก่อน ${gvN(t.prev.idle_pct)}%` : "")),
    el("td", { class: "r" }, t.idle_per_day == null ? none(noIdle) : gvN(t.idle_per_day, 1)),
    el("td", { class: "gv-sp" }, gvSpark(t.months_idle, t.trend_idle, 60, "% ของเวลาเครื่องติด")));
  const open = () => goHash(gpDayLink(t.vehicle_id, gv.data.data_to || gv.end));
  tr.addEventListener("click", open);
  tr.addEventListener("keydown", (e) => { if (e.key === "Enter") open(); });
  return tr;
}

// 12 months as a thin line (a month without data is a gap); the end dot says where it is heading
function gvSpark(values, trend, floor, unit) {
  const known = (values || []).map((v, i) => [i, v]).filter(([, v]) => v != null);
  if (known.length < 2) return el("span", { class: "muted small", text: known.length ? "ยังไม่ครบเดือน" : "-" });
  const W = 92, H = 26, P = 3.5;
  const top = Math.max(floor, ...known.map(([, v]) => v));
  const x = (i) => P + i * (W - 2 * P) / 11, y = (v) => H - P - (v / top) * (H - 2 * P);
  let path = "", prev = null;
  for (const [i, v] of known) { path += `${prev == null || i - prev > 1 ? "M" : "L"}${x(i).toFixed(1)},${y(v).toFixed(1)} `; prev = i; }
  const [li, lv] = known[known.length - 1];
  const months = gv.data.months;
  const tip = known.map(([i, v]) => `${gvMonthName(months[i].month)} ${gvN(v, 1)}`).join(" · ");
  return gvSvg("svg", { class: "gv-spark", width: W, height: H, viewBox: `0 0 ${W} ${H}`, role: "img",
    "aria-label": `${unit} 12 เดือน${trend === "up" ? " แย่ลง" : trend === "down" ? " ดีขึ้น" : ""}` },
  gvSvg("title", {}, `${unit}: ${tip}`),
  gvSvg("line", { class: "gv-base", x1: P, y1: H - P, x2: W - P, y2: H - P }),
  gvSvg("path", { class: "gv-line", d: path.trim() }),
  gvSvg("circle", { class: `gv-dot${trend === "up" ? " bad" : trend === "down" ? " ok" : ""}`, cx: x(li).toFixed(1), cy: y(lv).toFixed(1), r: 3.6 }));
}

// ---- ต้องดู
function gvWatchCard() {
  const d = gv.data;
  const day = d.data_to || gv.end;
  return el("div", { class: "card gv-card" }, el("div", { class: "gc-cardhead" }, el("h3", { text: "ต้องดู" })),
    d.watch.length ? el("div", { class: "gv-watch" }, ...d.watch.map((w) => el("div", { class: "gv-w" },
      el("a", { class: "gv-wt", href: gpDayLink(w.vehicle_id, day), text: w.title }),
      el("span", { class: `gv-pill ${w.level}`, text: w.tag }),
      el("div", { class: "gv-ws", text: w.text }))))
      : el("p", { class: "muted", text: "ไม่มีรายการที่ต้องดูในช่วงนี้" }));
}

// ---- the hours the fast trips set off
function gvHoursCard() {
  const hours = gv.data.hours, total = hours.reduce((a, b) => a + b, 0);
  const W = 388, H = 112, Y0 = 16, step = (W - 8) / 24, max = Math.max(1, ...hours);
  const labelled = new Set([...hours.map((v, h) => [v, h])].sort((a, b) => b[0] - a[0]).slice(0, 3).filter(([v]) => v > 0).map(([, h]) => h));
  const svg = gvSvg("svg", { class: "gv-chart", viewBox: `0 0 ${W} ${H + 22}`, role: "img", "aria-label": "เที่ยวที่เร็วเกินเกณฑ์ ตามชั่วโมงที่ออกเที่ยว" });
  hours.forEach((v, h) => {
    const bx = 4 + h * step + 2, bw = step - 4;
    if (v) {
      const hh = Math.max(3, (H - Y0) * v / max);
      svg.append(gvSvg("rect", { class: "gv-barbad", x: bx.toFixed(1), y: (H - hh).toFixed(1), width: bw.toFixed(1), height: hh.toFixed(1), rx: 3 },
        gvSvg("title", {}, `${String(h).padStart(2, "0")}:00 - ${String(h).padStart(2, "0")}:59 · ${v} เที่ยว`)));
      if (labelled.has(h)) svg.append(gvSvg("text", { class: "gv-lv", x: (bx + bw / 2).toFixed(1), y: (H - hh - 4).toFixed(1), "text-anchor": "middle" }, String(v)));
    }
    if (h % 3 === 0) svg.append(gvSvg("text", { class: "gv-ax", x: (bx + bw / 2).toFixed(1), y: H + 15, "text-anchor": "middle" }, String(h).padStart(2, "0")));
  });
  svg.append(gvSvg("line", { class: "gv-axis", x1: 4, y1: H, x2: W - 4, y2: H }));
  return el("div", { class: "card gv-card" },
    el("div", { class: "gc-cardhead" }, el("h3", { text: "เร็วเกินช่วงไหนของวัน" }), el("span", { class: "muted small", text: `ตามเวลาออกเที่ยว · ${gvN(total)} เที่ยว` })),
    total ? svg : el("p", { class: "muted", text: "ไม่มีเที่ยวที่เร็วเกินเกณฑ์ในช่วงนี้" }));
}

// ---- the fleet's 12 months: two small charts (never two scales on one)
function gvMonthsChart(key, fmt, id) {
  const months = gv.data.months;
  const vals = months.map((m) => m[key]);
  const known = vals.filter((v) => v != null);
  if (!known.length) return el("p", { class: "muted small", text: "ยังไม่มีข้อมูล" });
  const W = 388, H = 90, X0 = 4, Y0 = 16, BW = 22, step = (W - X0 - 8) / 12;
  const top = Math.max(...known) * 1.12 || 1, lo = Math.min(...known), hi = Math.max(...known);
  const svg = gvSvg("svg", { class: "gv-chart", viewBox: `0 0 ${W} ${H + 24}`, role: "img" },
    gvSvg("defs", {}, gvSvg("pattern", { id, width: 6, height: 6, patternUnits: "userSpaceOnUse", patternTransform: "rotate(45)" },
      gvSvg("rect", { class: "gv-hatchbg", width: 6, height: 6 }), gvSvg("line", { class: "gv-hatch", x1: 0, y1: 0, x2: 0, y2: 6 }))));
  for (const g of [0.5, 1]) {
    const gy = Y0 + (H - Y0) * (1 - g / 1.12);
    svg.append(gvSvg("line", { class: "gv-gridl", x1: X0, y1: gy.toFixed(1), x2: W - 4, y2: gy.toFixed(1) }));
  }
  let lowDone = false, highDone = false;
  months.forEach((m, i) => {
    const v = vals[i], bx = X0 + i * step + (step - BW) / 2;
    svg.append(gvSvg("text", { class: "gv-ax", x: (bx + BW / 2).toFixed(1), y: H + 16, "text-anchor": "middle" }, gvMonthName(m.month)));
    if (v == null) return;
    const hh = Math.max(2, (H - Y0) * v / top), last = i === months.length - 1;
    svg.append(gvSvg("rect", { class: `gv-barm${m.partial ? " partial" : ""}`, x: bx.toFixed(1), y: (H - hh).toFixed(1), width: BW, height: hh.toFixed(1), rx: 4,
      fill: m.partial ? `url(#${id})` : null }, gvSvg("title", {}, `${gvMonthName(m.month)} ${m.month.slice(0, 4)}${m.partial ? ` (ถึง ${gpDM(gv.data.data_to)})` : ""} · ${fmt(v)}`)));
    const isLow = v === lo && !lowDone && lo !== hi, isHigh = v === hi && !highDone && lo !== hi;
    if (isLow) lowDone = true;
    if (isHigh) highDone = true;
    if (isLow || isHigh || last) svg.append(gvSvg("text", { class: `gv-lv${isHigh ? " bad" : isLow ? " ok" : ""}`, x: (bx + BW / 2).toFixed(1), y: (H - hh - 5).toFixed(1), "text-anchor": "middle" }, fmt(v)));
  });
  svg.append(gvSvg("line", { class: "gv-axis", x1: X0, y1: H, x2: W - 4, y2: H }));
  return svg;
}

function gvMonthsCard() {
  const d = gv.data, months = d.months, last = months[months.length - 1];
  const span = `${gvMonthName(months[0].month)} ${months[0].month.slice(0, 4)} - ${gvMonthName(last.month)} ${last.month.slice(0, 4)}`;
  return el("div", { class: "card gv-card" },
    el("div", { class: "gc-cardhead" }, el("h3", { text: gv.branch ? `รายเดือน สาขา${gv.branch}` : "รายเดือน ทั้งบริษัท" }),
      el("span", { class: "muted small", text: `${span}${last.partial && d.data_to ? ` · เดือนล่าสุดถึงวันที่ ${d.data_to.slice(8, 10)}` : ""}` })),
    el("p", { class: "gv-ct" }, "เที่ยวเร็วเกิน ต่อ 1,000 กม.", el("span", { text: "ยิ่งต่ำยิ่งดี" })), gvMonthsChart("per_1000", (v) => gvN(v, 1), "gvHatchA"),
    el("p", { class: "gv-ct" }, "จอดติดเครื่อง % ของเวลาเครื่องติด", el("span", { text: "ยิ่งต่ำยิ่งดี" })), gvMonthsChart("idle_pct", (v) => `${gvN(v)}%`, "gvHatchB"));
}

// ---- the lists
function gvRouteLink(r) { return el("a", { class: "gv-lk", href: gpDayLink(r.vehicle_id, r.day), text: "ดูเส้นทาง" }); }
function gvWho(r) { const t = gvTruck(r.vehicle_id); return el("td", { class: "gv-nw" }, gvBr(t), el("b", { text: `รถ ${t.number || "?"}` })); }

function gvFastCard() {
  const rows = gv.data.fastest;
  return el("div", { class: "card gv-card" },
    el("div", { class: "gc-cardhead" }, el("h3", { text: "เที่ยวที่เร็วสุด" }), el("span", { class: "muted small", text: `${gpDMY(gv.data.start)} - ${gpDMY(gv.data.data_to || gv.end)}` })),
    rows.length ? el("div", { class: "tablewrap" }, el("table", { class: "gv-list" },
      el("thead", {}, el("tr", {}, el("th", { text: "วันเวลา" }), el("th", { text: "รถ" }), el("th", { class: "r", text: "กม./ชม." }), el("th", { text: "เส้นทางของเที่ยว" }),
        el("th", { class: "r", text: "กม." }), el("th", {}))),
      el("tbody", {}, ...rows.map((r) => el("tr", {},
        el("td", { class: "muted gv-nw", text: gvAt(r.at) }), gvWho(r),
        el("td", { class: `r ${r.well_over ? "gv-bad" : "gv-warn"}` }, el("b", { text: String(r.speed) })),
        el("td", { text: r.from === r.to ? `${r.from} (ไปกลับ)` : `${r.from} → ${r.to}` }),
        el("td", { class: "r muted", text: gvN(r.km, 1) }), el("td", { class: "r" }, gvRouteLink(r)))))))
      : el("p", { class: "muted", text: "ไม่มีเที่ยวที่เร็วเกินเกณฑ์ในช่วงนี้" }));
}

function gvIdleCard() {
  const rows = gv.data.idlers;
  return el("div", { class: "card gv-card" },
    el("div", { class: "gc-cardhead" }, el("h3", { text: "จอดติดเครื่องนานสุด" }), el("span", { class: "muted small", text: "รวมทั้งเที่ยว เครื่องติด รถไม่ขยับ" })),
    rows.length ? el("div", { class: "tablewrap" }, el("table", { class: "gv-list" },
      el("thead", {}, el("tr", {}, el("th", { text: "วันเวลา" }), el("th", { text: "รถ" }), el("th", { class: "r", text: "จอดติดเครื่อง" }), el("th", { text: "ที่ไหน" }), el("th", {}))),
      el("tbody", {}, ...rows.map((r) => el("tr", {},
        el("td", { class: "muted gv-nw", text: gvAt(r.at) }), gvWho(r),
        el("td", { class: `r gv-nw${r.still ? " gv-bad" : ""}` }, el("b", { text: gvHM(r.idle_min) })),
        el("td", {}, r.still || r.from === r.to ? r.from : `${r.from} → ${r.to}`,
          el("div", { class: "gv-who", text: r.still ? "รถไม่ขยับ" : `จากเที่ยว ${gvHM(r.trip_min)} · ${gvN(r.km, 1)} กม.` })),
        el("td", { class: "r" }, gvRouteLink(r)))))))
      : el("p", { class: "muted", text: "ไม่มีเที่ยวที่จอดติดเครื่องเกิน 1 ชั่วโมงในช่วงนี้" }));
}

// ------------------------------------------------------------------ ตั้งค่า › ความเร็ว · ติดเครื่อง (#settings/speed)
// settings.js shows the section and calls gvOpenSettings to fill it.
async function gvOpenSettings() {
  const box = $("gvSetBox");
  fill(box, el("p", { class: "muted", text: "กำลังโหลด…" }));
  let r;
  try { r = await api("/api/gps/speed/settings"); } catch (err) { fill(box, el("p", { class: "error", text: `โหลดเกณฑ์ไม่สำเร็จ: ${err.message}` })); return; }
  fill(box, gvSettingsCard(r.settings, r.defaults || {}));
}

function gvSettingsCard(set, defaults) {
  const inputs = {};
  const num = (key, label, step = "1") => {
    const input = el("input", { type: "number", min: "0", step, value: key === "fuel_price" ? Number(set[key]).toFixed(2) : String(set[key]), inputmode: "decimal", "aria-label": label });
    inputs[key] = input;
    return el("label", { class: "gc-qnum" }, label, input);
  };
  const msg = el("span", { class: "small muted" });
  const save = el("button", { class: "btn primary small", type: "button", text: "บันทึกเกณฑ์", onclick: async () => {
    if (gv.saving) return;
    const body = Object.fromEntries(Object.entries(inputs).map(([k, i]) => [k, i.value]));
    gv.saving = true; save.disabled = true; msg.textContent = "กำลังบันทึก…"; msg.className = "small muted";
    try {
      await api("/api/gps/speed/settings", { method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
      msg.textContent = "บันทึกแล้ว";                       // the board reads the settings again every time it opens
    } catch (err) {
      msg.textContent = `บันทึกเกณฑ์ไม่สำเร็จ: ${err.message}`; msg.className = "small error";
    } finally { gv.saving = false; save.disabled = false; }
  } });
  const dflt = defaults.line_small ? `ค่าเริ่มต้น: รถเล็ก ${defaults.line_small} · รถใหญ่ ${defaults.line_big} กม./ชม. · จอดติดเครื่อง เหลือง ${defaults.idle_amber}% แดง ${defaults.idle_red}%` : "";
  return el("section", { class: "card gc-queue" },
    el("div", { class: "gc-qgrid" },
      el("div", { class: "gc-qround" }, el("h4", { text: "ความเร็ว (กม./ชม.)" }),
        num("line_small", "รถเล็ก: เที่ยวที่เร็วถึงเท่านี้นับว่าเร็วเกิน"), num("line_big", "รถใหญ่: เที่ยวที่เร็วถึงเท่านี้นับว่าเร็วเกิน"),
        num("over_more", "เกินเกณฑ์ไปอีกเท่านี้นับว่าเกินมาก")),
      el("div", { class: "gc-qround" }, el("h4", { text: "จอดติดเครื่อง (% ของเวลาเครื่องติด)" }),
        num("idle_amber", "สีเหลืองตั้งแต่"), num("idle_red", "สีแดงตั้งแต่")),
      el("div", { class: "gc-qround" }, el("h4", { text: "ประมาณน้ำมันตอนจอดติดเครื่อง" }),
        num("lph_small", "รถเล็ก ลิตรต่อชั่วโมง", "0.1"), num("lph_big", "รถใหญ่ ลิตรต่อชั่วโมง", "0.1"), num("fuel_price", "ราคาน้ำมัน บาทต่อลิตร", "0.01"))),
    el("div", { class: "gc-qhint muted small", text: `เกณฑ์ใหม่ใช้กับทุกช่วงเวลาทันที ไม่ต้องคำนวณข้อมูลเก่าใหม่ · ความเร็วตั้งได้ตั้งแต่ 70 กม./ชม.${dflt ? ` · ${dflt}` : ""}` }),
    el("div", { class: "gp-barrow" }, save, msg));
}
