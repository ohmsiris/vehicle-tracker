"use strict";

// รอบเข้า CP (#gps=cp[/<start>/<end>], a tab of เส้นทางรถ, owner only; owner 17 Dec 2026: "I dont particularly want to see the
// points they made but more like the time they went"). When each truck reached CP (CPF สระบุรี) and left, by round (เช้า / เย็น),
// against the queue table (ตารางคิว: the truck due at each time) and against the day's CP ซิลเลอร์ tax invoices -- one invoice per
// trip, so invoices - trips GPS saw = trips GPS cannot see (#3 has no GPS yet, or a day Cartrack sent nothing).
// Data: /api/gps/cp (app/gps_cp.py, from the stored stops: yesterday is the newest day), /api/gps/cp/settings (the queue table).
// Uses gps.js's helpers (gpHM, gpDMY, gpDur, gpMs, gpThai, gpShiftDay, gpValidDay) and app.js's el / fill / api / showErr.
// Loaded after gps.js: nothing here runs at load time.

const GC_WD = ["อา.", "จ.", "อ.", "พ.", "พฤ.", "ศ.", "ส."];
// the report's weekday is Python's: Monday 0 .. Sunday 6
const GC_SUN = 6, GC_SAT = 5;
const GC_ROUNDS = [["morning", "เช้า"], ["evening", "เย็น"]];
const GC_SVG = "http://www.w3.org/2000/svg";
const gc = { start: "", end: "", data: null, seq: 0, day: "", saving: false };

function gcSvg(tag, attrs = {}, ...children) {
  const n = document.createElementNS(GC_SVG, tag);
  for (const [k, v] of Object.entries(attrs)) if (v != null && v !== false) n.setAttribute(k, v);
  for (const c of children) if (c != null) n.append(c);
  return n;
}
const gcWd = (day) => GC_WD[new Date(`${day}T00:00:00Z`).getUTCDay()];
const gcDay = (day) => `${gcWd(day)} ${gpDMY(day)}`;
const gcHM = (min) => (min == null ? "-" : `${gpPad(Math.floor(min / 60) % 24)}:${gpPad(min % 60)}`);
// minutes after midnight of `day` (Thai), running on past midnight (00:26 the next day = 1466)
function gcMinOf(ts, day) {
  const ms = gpMs(ts);
  if (!Number.isFinite(ms)) return null;
  return Math.round((ms - Date.parse(`${day}T00:00:00+07:00`)) / 60000);
}
const gcHours = (min) => (min == null ? "-" : `${Math.floor(min / 60)}:${gpPad(Math.round(min) % 60)}`);

// the pay month (26th-25th) a day is in, and its halves
function gcMonthOf(day) {
  const d = new Date(`${day}T00:00:00Z`);
  if (d.getUTCDate() < 26) d.setUTCMonth(d.getUTCMonth() - 1);
  d.setUTCDate(26);
  const s = d.toISOString().slice(0, 10);
  const e = new Date(d); e.setUTCMonth(e.getUTCMonth() + 1); e.setUTCDate(25);
  return [s, e.toISOString().slice(0, 10)];
}
const GC_TH_MONTH = ["ม.ค.", "ก.พ.", "มี.ค.", "เม.ย.", "พ.ค.", "มิ.ย.", "ก.ค.", "ส.ค.", "ก.ย.", "ต.ค.", "พ.ย.", "ธ.ค."];
function gcMonthLabel(s) {
  const [, e] = gcMonthOf(s);
  return `${s.slice(8, 10)} ${GC_TH_MONTH[+s.slice(5, 7) - 1]} – ${e.slice(8, 10)} ${GC_TH_MONTH[+e.slice(5, 7) - 1]} ${e.slice(0, 4)}`;
}

function gcTruck(vid) {
  const t = (gc.data && (gc.data.trucks.find((x) => x.vehicle_id === vid) || gc.data.vehicles.find((x) => x.vehicle_id === vid))) || {};
  return { label: `#${t.number || "?"}`, plate: t.plate || "", has_gps: t.has_gps !== false, ...t };
}

// ------------------------------------------------------------------ open / load
function gcOpen(arg) {
  const m = /^(\d{4}-\d{2}-\d{2})\/(\d{4}-\d{2}-\d{2})$/.exec(arg || "");
  if (m && gpValidDay(m[1]) && gpValidDay(m[2])) { gc.start = m[1]; gc.end = m[2]; }
  else [gc.start, gc.end] = gcMonthOf(gpToday());
  $("gpMapBox").hidden = true;
  fill($("gpNotes"));
  gcPaintBar();
  return gcLoad();
}
const gcLink = (s, e) => `#gps=cp/${s}/${e}`;

async function gcLoad() {
  const mine = ++gc.seq;
  fill($("gpBody"), gpLoading("กำลังโหลดรอบเข้า CP…"));
  let r;
  try {
    r = await api(`/api/gps/cp?start=${gc.start}&end=${gc.end}`);
  } catch (err) {
    if (mine !== gc.seq || gp.tab !== "cp") return;
    showErr("gpError", `โหลดรอบเข้า CP ไม่สำเร็จ: ${err.message}`);
    fill($("gpBody"));
    return;
  }
  if (mine !== gc.seq || gp.tab !== "cp") return;
  showErr("gpError", "");
  gc.data = r;
  const withTrips = r.days.filter((d) => d.seen);
  if (!gc.day || !r.days.some((d) => d.day === gc.day)) gc.day = (withTrips[0] || r.days[0] || {}).day || "";
  gcPaintBar();
  gcRender();
}

function gcPaintBar() {
  const [cs] = gcMonthOf(gpToday());
  const months = [];
  let s = cs;
  for (let i = 0; i < 7; i++) { months.push(s); s = gcMonthOf(gpShiftDay(s, -1))[0]; }
  const [ms, me] = gcMonthOf(gc.start || cs);
  const firstHalfEnd = (() => { const d = new Date(`${me}T00:00:00Z`); d.setUTCDate(10); return d.toISOString().slice(0, 10); })();
  const secondHalfStart = gpShiftDay(firstHalfEnd, 1);
  const monthSel = el("select", { class: "gc-sel", "aria-label": "เดือน", onchange: (e) => { const [a, b] = gcMonthOf(e.target.value); goHash(gcLink(a, b)); } },
    ...months.map((m) => el("option", { value: m, selected: m === ms, text: `เดือน ${gcMonthLabel(m)}` })));
  const half = gc.start === ms && gc.end === me ? "all" : (gc.start === ms && gc.end === firstHalfEnd ? "h1" : (gc.start === secondHalfStart && gc.end === me ? "h2" : "custom"));
  const halfSel = el("select", { class: "gc-sel", "aria-label": "ช่วง", onchange: (e) => {
    const v = e.target.value;
    if (v === "all") goHash(gcLink(ms, me));
    else if (v === "h1") goHash(gcLink(ms, firstHalfEnd));
    else if (v === "h2") goHash(gcLink(secondHalfStart, me));
  } },
  el("option", { value: "all", selected: half === "all", text: "ทั้งเดือน" }),
  el("option", { value: "h1", selected: half === "h1", text: `ครึ่งแรก ${gpDM(ms)}–${gpDM(firstHalfEnd)}` }),
  el("option", { value: "h2", selected: half === "h2", text: `ครึ่งหลัง ${gpDM(secondHalfStart)}–${gpDM(me)}` }),
  half === "custom" ? el("option", { value: "custom", selected: true, text: `${gpDMY(gc.start)} – ${gpDMY(gc.end)}` }) : null);
  const d = gc.data;
  fill($("gpBar"), el("div", { class: "gp-barrow" },
    monthSel, halfSel,
    el("span", { class: "muted small", text: `จุด: ${(d && d.place) || "CP แก่งคอย (CPF สระบุรี)"}` }),
    el("span", { class: "grow" }),
    d ? el("span", { class: "muted small", text: `ข้อมูล GPS ถึง ${gpDMY(d.data_to)} (เก็บทุกคืน) · ใบกำกับจากหน้าใบกำกับภาษี` }) : null));
}

// ------------------------------------------------------------------ the page
function gcRender() {
  const d = gc.data;
  if (!d.days.length) { fill($("gpBody"), el("p", { class: "card muted", text: "ยังไม่มีข้อมูลในช่วงนี้ (ข้อมูล GPS ของแต่ละวันเก็บตอนตี 2 ของวันถัดไป)" })); return; }
  fill($("gpBody"), gcKpis(), gcDayCard(), gcChart(), gcTable(),
    el("p", { class: "muted small" }, "ตารางคิว CP (รถคันไหนถึงกี่โมง ใช้ตัดสินว่าเที่ยวไหนช้า) แก้ได้ที่ ", el("a", { href: "#settings/cp", text: "ตั้งค่า › คิว CP แก่งคอย" })));
}

function gcKpi(label, value, sub, cls = "") {
  return el("div", { class: `kpi ${cls}` }, el("div", { class: "kpi-label", text: label }), el("div", { class: "kpi-value" }, value),
    sub ? el("div", { class: "kpi-sub" }, sub) : null);
}

function gcKpis() {
  const s = gc.data.summary;
  const f = (r) => `${s.first[r].ok}/${s.first[r].n}`;
  const firstOk = s.first.morning.ok + s.first.evening.ok, firstN = s.first.morning.n + s.first.evening.n;
  const unseen = s.invoices - s.seen_on_invoice_days;
  const perTruck = gc.data.trucks.filter((t) => s.per_truck[t.vehicle_id]).map((t) => `${gcTruck(t.vehicle_id).label} ${s.per_truck[t.vehicle_id]}`).join(" · ");
  return el("div", { class: "kpis gc-kpis" },
    gcKpi("เที่ยวที่ GPS เห็น", String(s.trips), perTruck || "-"),
    gcKpi("ใบกำกับ CP ซิลเลอร์", String(s.invoices),
      s.invoice_days ? `${s.invoice_days} วันที่มีใบ · GPS ไม่เห็น ${unseen} เที่ยว` : "ยังไม่มีใบกำกับในช่วงนี้"),
    gcKpi("คันแรกถึงตามคิว", el("span", {}, el("span", { text: f("morning") }), el("small", { class: "gc-kpi-unit", text: " เช้า  " }),
      el("span", { text: f("evening") }), el("small", { class: "gc-kpi-unit", text: " เย็น" })),
      "ถึงไม่เกินเวลาคันแรกในคิว + เผื่อ", firstN && firstOk === firstN ? "ok" : (firstN && firstOk < firstN / 2 ? "bad" : "")),
    gcKpi("อยู่ใน CP ต่อเที่ยว (ค่ากลาง)", s.inside_median == null ? "-" : `${gcHours(s.inside_median)} ชม.`, "ถึงประตู → ออกประตู"),
    gcKpi("เที่ยวช้ากว่าคิว", String(s.late), `ช้ากว่าเวลาในตารางคิวเกิน ${gc.data.settings.late_min} นาที`, s.late ? "bad" : "ok"),
    gcKpi("อยู่นานกว่าปกติ", String(s.long), "นานกว่า 1.5 เท่าของปกติของรถคันนั้น", s.long ? "bad" : ""),
    s.over ? gcKpi("GPS เห็นมากกว่าใบกำกับ", `${s.over} วัน`, "มีเที่ยวเข้า CP ที่ไม่มีใบกำกับ — ตรวจ", "bad") : null);
}

// ---- one day as a timeline: 03:00 to 03:00 the next morning
function gcDayCard() {
  const d = gc.data, day = d.days.find((x) => x.day === gc.day) || d.days[0];
  const i = d.days.indexOf(day);
  const go = (k) => { const n = d.days[k]; if (n) { gc.day = n.day; gcRedrawDay(); } };
  const prev = el("button", { class: "btn small", type: "button", text: "‹ วันก่อน", disabled: i >= d.days.length - 1, onclick: () => go(i + 1) });
  const next = el("button", { class: "btn small", type: "button", text: "วันถัดไป ›", disabled: i <= 0, onclick: () => go(i - 1) });
  return el("div", { class: "card gc-daycard", id: "gcDayCard" },
    el("div", { class: "gc-cardhead" }, el("h3", { text: gcDay(day.day) }), prev, next,
      el("span", { class: "muted small", text: "แถบ = ตั้งแต่ถึงประตู CP จนออก · เส้นบาง = ขับจากโรงงาน · ขีดเขียว = เวลาในตารางคิว" })),
    gcGantt(day),
    el("div", { class: "gp-legend small muted" },
      el("span", { class: "gp-key" }, el("span", { class: "gc-sw drive" }), "ขับจากโรงงานไป CP"),
      el("span", { class: "gp-key" }, el("span", { class: "gc-sw scale" }), "ตาชั่ง"),
      el("span", { class: "gp-key" }, el("span", { class: "gc-sw in" }), "อยู่ใน CP"),
      el("span", { class: "gp-key" }, el("span", { class: "gc-sw late" }), "ช้ากว่าคิว / อยู่นานกว่าปกติ"),
      el("span", { class: "gp-key" }, el("span", { class: "gc-sw slot" }), "เวลาในตารางคิว"),
      el("span", { class: "gp-key" }, el("span", { class: "gc-sw win" }), "ช่วงออกจากโรงงานตามตาราง")));
}
function gcRedrawDay() { const c = $("gcDayCard"); if (c) c.replaceWith(gcDayCard()); }

function gcGantt(day) {
  const d = gc.data, set = d.settings;
  const W = 1500, L = 120, R = 16, rowH = 46, top = 26;
  const t0 = 3 * 60, t1 = 27 * 60;
  const x = (m) => L + (Math.max(t0, Math.min(t1, m)) - t0) / (t1 - t0) * (W - L - R);
  const trucks = d.trucks;
  const H = top + trucks.length * rowH + 8;
  const svg = gcSvg("svg", { viewBox: `0 0 ${W} ${H}`, class: "gc-gantt", role: "img", "aria-label": `รอบเข้า CP ${gpDMY(day.day)}` });
  for (const [r] of GC_ROUNDS) {
    const w = (set.leave_window || {})[r];
    if (w) { const a = gcHMmin(w[0]), b = gcHMmin(w[1]); svg.append(gcSvg("rect", { x: x(a), y: top - 4, width: Math.max(2, x(b) - x(a)), height: H - top, class: "gc-win" })); }
  }
  for (let h = 4; h <= 26; h += 2) {
    const xx = x(h * 60);
    svg.append(gcSvg("line", { x1: xx, x2: xx, y1: top - 4, y2: H - 4, class: "gc-grid" }),
      gcSvg("text", { x: xx, y: 14, class: "gc-ax", "text-anchor": "middle" }, `${gpPad(h % 24)}:00`));
  }
  trucks.forEach((t, i) => {
    const y = top + i * rowH, tr = gcTruck(t.vehicle_id);
    svg.append(gcSvg("text", { x: 0, y: y + 17, class: "gc-lb" }, tr.label), gcSvg("text", { x: 0, y: y + 32, class: "gc-ax" }, tr.plate));
    const trips = GC_ROUNDS.flatMap(([r]) => day.rounds[r].trips).filter((p) => p.vehicle_id === t.vehicle_id);
    const state = day.truck_state[t.vehicle_id];
    const blank = !trips.length && (!t.has_gps || state === "nodata" || state === "parked");
    if (blank) svg.append(gcSvg("rect", { x: L, y: y + 6, width: W - L - R, height: rowH - 14, rx: 6, class: !t.has_gps || state === "parked" ? "gc-none" : "gc-nodata" }));
    // queue slots (over the blank row too: #3's times still show)
    for (const [r] of GC_ROUNDS) {
      const it = ((set.queue || {})[r] || []).find((q) => q.vehicle_id === t.vehicle_id);
      if (!it) continue;
      const base = gcHMmin(it.time);
      const slots = r === "evening" ? [base] : [0, 1, 2].map((k) => base + k * set.morning_every_h * 60).filter((m) => m < 15 * 60);
      for (const s of slots) svg.append(gcSvg("line", { x1: x(s), x2: x(s), y1: y + 2, y2: y + rowH - 6, class: "gc-slot" }));
    }
    if (blank) {
      const msg = !t.has_gps ? "ไม่มี GPS — นับจากใบกำกับ" : (state === "nodata" ? "ไม่มีข้อมูล GPS วันนี้" : "ไม่ได้ออกรถ");
      svg.append(gcSvg("text", { x: (L + W - R) / 2, y: y + rowH / 2 + 3, class: "gc-ax", "text-anchor": "middle" }, msg));
      return;
    }
    for (const p of trips) {
      const a = gcMinOf(p.arrive, day.day), b = p.leave ? gcMinOf(p.leave, day.day) : t1;
      const lp = p.left_plant ? gcMinOf(p.left_plant, day.day) : null;
      if (lp != null) svg.append(gcSvg("rect", { x: x(lp), y: y + 15, width: Math.max(1, x(a) - x(lp)), height: 6, rx: 3, class: "gc-drive" }));
      if (p.scale_at) { const s = gcMinOf(p.scale_at, day.day); svg.append(gcSvg("rect", { x: x(s), y: y + 11, width: Math.max(3, x(s + (p.scale_min || 0)) - x(s)), height: 14, rx: 2, class: "gc-scale" })); }
      const bad = p.is_late || p.long;
      const bar = gcSvg("rect", { x: x(a), y: y + 4, width: Math.max(4, x(b) - x(a)), height: rowH - 12, rx: 6, class: bad ? "gc-in bad" : "gc-in" });
      bar.append(gcSvg("title", {}, gcTripText(p)));
      svg.append(bar);
      const mid = (x(a) + x(b)) / 2, wide = x(b) - x(a) > 70;
      svg.append(gcSvg("text", { x: wide ? mid : x(b) + 4, y: y + 18, class: wide ? "gc-bt" : "gc-ax", "text-anchor": wide ? "middle" : "start" },
        `${gpHM(p.arrive)}–${p.leave ? gpHM(p.leave) : "…"}`));
      if (x(b) - x(a) > 120) svg.append(gcSvg("text", { x: mid, y: y + 30, class: "gc-bt2", "text-anchor": "middle" },
        p.open ? "ยังอยู่ตอนข้อมูลหมด" : `${gcHours(p.inside_min)}${p.late_min != null && p.is_late ? ` · ช้า ${p.late_min} นาที` : ""}`));
    }
  });
  return el("div", { class: "gc-ganttwrap" }, svg);
}
const gcHMmin = (s) => { const m = /^(\d{1,2}):(\d{2})$/.exec(String(s || "")); return m ? +m[1] * 60 + +m[2] : null; };

function gcTripText(p) {
  const parts = [];
  if (p.left_plant) parts.push(`ออกจากโรงงาน ${gpHM(p.left_plant)}`);
  if (p.scale_at) parts.push(`ตาชั่ง ${gpHM(p.scale_at)} (${p.scale_min} นาที)`);
  parts.push(`ถึง CP ${gpHM(p.arrive)}`, p.leave ? `ออก ${gpHM(p.leave)} (อยู่ ${gcHours(p.inside_min)} ชม.)` : "ยังอยู่ใน CP ตอนข้อมูลหมด");
  if (p.slot != null) parts.push(`คิว ${gcHM(p.slot)} · ${p.late_min > 0 ? `ช้า ${p.late_min} นาที` : `ก่อน ${-p.late_min} นาที`}`);
  return parts.join(" · ");
}

// ---- trips per day: GPS seen + not seen (from the invoices), newest on the right
function gcChart() {
  const days = gc.data.days.filter((d) => d.weekday !== GC_SUN || d.seen).slice().reverse();
  const W = 1500, H = 230, L = 34, B = 28, T = 16;
  const max = Math.max(4, ...days.map((d) => Math.max(d.seen, d.invoices ? d.invoices.n : 0))) + 1;
  const bw = (W - L - 70) / Math.max(1, days.length);
  const y = (v) => T + (H - T - B) * (1 - v / max);
  const svg = gcSvg("svg", { viewBox: `0 0 ${W} ${H}`, class: "gc-chart", role: "img", "aria-label": "เที่ยวเข้า CP ต่อวัน" });
  for (let v = 0; v <= max; v += 2) svg.append(gcSvg("line", { x1: L, x2: W - 70, y1: y(v), y2: y(v), class: "gc-grid" }), gcSvg("text", { x: L - 6, y: y(v) + 4, class: "gc-ax", "text-anchor": "end" }, String(v)));
  days.forEach((d, i) => {
    const x = L + i * bw + bw * 0.18, w = bw * 0.64;
    const unseen = d.unseen != null && d.unseen > 0 ? d.unseen : 0;
    svg.append(gcSvg("rect", { x, y: y(d.seen), width: w, height: y(0) - y(d.seen), rx: 3, class: "gc-bar" }));
    if (unseen) svg.append(gcSvg("rect", { x, y: y(d.seen + unseen), width: w, height: y(d.seen) - y(d.seen + unseen), rx: 3, class: "gc-bar unseen" }));
    const tot = d.seen + unseen;
    svg.append(gcSvg("text", { x: x + w / 2, y: y(tot) - 4, class: "gc-ax", "text-anchor": "middle" }, d.invoices ? `${d.seen}+${unseen}` : String(d.seen)));
    if (d.unseen != null && d.unseen < 0) svg.append(gcSvg("circle", { cx: x + w / 2, cy: y(tot) - 18, r: 6, class: "gc-over" }));
    svg.append(gcSvg("text", { x: x + w / 2, y: H - 10, class: d.weekday === GC_SUN ? "gc-ax bad" : "gc-ax", "text-anchor": "middle" }, String(+d.day.slice(8, 10))));
  });
  return el("div", { class: "card" },
    el("div", { class: "gc-cardhead" }, el("h3", { text: "เที่ยวเข้า CP ต่อวัน" }),
      el("span", { class: "muted small", text: "น้ำเงิน = GPS เห็น · เทา = มีใบกำกับแต่ GPS ไม่เห็น (#3 ไม่มี GPS หรือวันที่ไม่มีข้อมูล) · จุดแดง = GPS เห็นมากกว่าใบกำกับ" })),
    el("div", { class: "gc-ganttwrap" }, svg));
}

// ---- the table: one row a day and round, newest first
function gcTable() {
  const d = gc.data;
  // a truck with no GPS and no trip in the period is all "ไม่มี GPS": named in the heading instead of a column
  const blind = d.trucks.filter((t) => !t.has_gps && !d.summary.per_truck[t.vehicle_id]);
  const trucks = d.trucks.filter((t) => !blind.includes(t));
  const head = el("tr", {}, el("th", { text: "วันที่" }), el("th", { text: "ใบกำกับ / GPS" }), el("th", { text: "รอบ" }), el("th", { text: "เที่ยว" }),
    el("th", { text: "คันแรกของรอบ" }), ...trucks.map((t) => { const tr = gcTruck(t.vehicle_id); return el("th", { class: "nowrap" }, tr.label, el("span", { class: "muted small", text: ` ${tr.plate}` })); }));
  const rows = [];
  for (const day of d.days) {
    if (day.weekday === GC_SUN && !day.seen) continue;
    GC_ROUNDS.forEach(([r, label], k) => {
      const rd = day.rounds[r];
      if (r === "evening" && !rd.expected && !rd.trips.length && day.weekday === GC_SAT) return;
      const cells = [];
      if (k === 0 || (day.weekday === GC_SAT && !day.rounds.evening.expected && !day.rounds.evening.trips.length)) {
        const span = day.weekday === GC_SAT && !day.rounds.evening.expected && !day.rounds.evening.trips.length ? 1 : 2;
        cells.push(el("th", { rowspan: span, class: "gc-dh", onclick: () => { gc.day = day.day; gcRedrawDay(); $("gcDayCard").scrollIntoView({ behavior: "smooth", block: "start" }); } },
          el("div", { class: "muted small", text: gcWd(day.day) }), el("b", { text: gpDMY(day.day) }), day.sunday_trip ? el("div", { class: "gc-bad small", text: "วันอาทิตย์ไม่มีรอบ CP" }) : null),
        el("td", { rowspan: span, class: "gc-inv" }, gcInvCell(day)));
      }
      cells.push(el("td", { class: "gc-rd", text: label }),
        el("td", { class: "gc-cnt" }, el("b", { text: String(rd.trips.length) }), rd.expected ? el("span", { class: "muted", text: `/${rd.expected}` }) : null),
        el("td", { class: "gc-first" }, gcFirstCell(rd)));
      for (const t of trucks) cells.push(gcTruckCell(day, r, t));
      rows.push(el("tr", { class: k === 0 ? "gc-r1" : "gc-r2" }, ...cells));
    });
  }
  return el("div", { class: "card gp-tablecard" },
    el("div", { class: "gc-cardhead gc-pad" }, el("h3", { text: "รายละเอียดตามรอบ" }),
      blind.length ? el("span", { class: "small gc-warn", text: `${blind.map((t) => gcTruck(t.vehicle_id).label).join(" ")} ไม่มี GPS — เที่ยวของรถคันนี้อยู่ในช่อง "ไม่เห็นใน GPS"` }) : null,
      el("span", { class: "muted small", text: "ใหม่สุดก่อน · กดวันที่เพื่อดูเส้นเวลา · ในแต่ละช่อง: ลำดับที่ถึง CP ในรอบ · ออกจากโรงงาน › ถึง CP → ออกจาก CP · ชั่วโมงใน CP · ช้า = นาทีที่ช้ากว่าตารางคิว" })),
    el("div", { class: "tablewrap" }, el("table", { class: "gc-table" }, el("thead", {}, head), el("tbody", {}, ...rows))));
}

function gcInvCell(day) {
  if (!day.invoices) return el("div", { class: "muted small" }, el("div", { text: "ยังไม่มีใบกำกับ" }), el("div", { text: `GPS เห็น ${day.seen}` }));
  const i = day.invoices;
  return el("div", {},
    el("div", {}, el("b", { text: `${i.n} ใบ` })),
    i.half ? el("div", { class: "muted small", text: `เต็ม ${i.full} · ครึ่ง ${i.half}` }) : null,
    el("div", { class: "small" }, `GPS เห็น ${day.seen}`),
    day.unseen > 0 ? el("div", { class: "small gc-warn", text: `ไม่เห็นใน GPS ${day.unseen}` }) : null,
    day.unseen < 0 ? el("div", { class: "small gc-bad", text: `GPS เห็นเกินใบกำกับ ${-day.unseen} — ตรวจ` }) : null);
}

function gcFirstCell(rd) {
  const f = rd.first;
  if (!f) return el("span", { class: "muted", text: rd.expected ? "ไม่มีเที่ยวที่ GPS เห็น" : "–" });
  const tr = gcTruck(f.vehicle_id);
  return el("div", { title: `ตารางคิว: ออกจากโรงงาน ${f.window[0]}–${f.window[1]} · คันแรกถึง CP ${gcHM(f.target)}` },
    el("div", { class: "nowrap" }, el("b", { text: tr.label }), " ออกจากโรงงาน ",
      f.left_plant ? el("span", { class: f.left_ok === false ? "gc-bad" : "gc-ok", text: gpHM(f.left_plant) }) : el("span", { class: "muted", text: "ไม่ทราบ" })),
    el("div", { class: "nowrap" }, "ถึง CP ",
      el("span", { class: f.arrive_ok === false ? "gc-bad" : "gc-ok", text: gpHM(f.arrive) }),
      el("span", { class: "muted small", text: ` คิว ${f.window[0]}–${f.window[1]} / ${gcHM(f.target)}` })));
}

function gcTruckCell(day, r, t) {
  const trips = day.rounds[r].trips.filter((p) => p.vehicle_id === t.vehicle_id);
  if (!trips.length) {
    const st = day.truck_state[t.vehicle_id];
    const inQueue = ((gc.data.settings.queue || {})[r] || []).some((q) => q.vehicle_id === t.vehicle_id);
    if (!t.has_gps) return el("td", { class: "gc-na", text: "ไม่มี GPS" });
    if (st === "nodata") return el("td", { class: "gc-nodata", text: "ไม่มีข้อมูล GPS" });
    if (st === "parked") return el("td", { class: "gc-na", text: "ไม่ได้ออกรถ" });
    if (!inQueue || !day.rounds[r].expected) return el("td", { class: "gc-na", text: "–" });
    return el("td", { class: "gc-empty", text: "ไม่ได้เข้า" });
  }
  return el("td", {}, ...trips.map((p) => el("div", { class: `gc-v${p.is_late || p.long ? " bad" : ""}`, title: gcTripText(p) },
    el("span", { class: "gc-rn", text: String(p.order) }),
    el("span", { class: "gc-lv", title: "ออกจากโรงงาน", text: p.left_plant ? gpHM(p.left_plant) : "–" }), el("span", { class: "gc-lv", text: "›" }),
    el("b", { text: gpHM(p.arrive) }), " → ",
    p.leave ? el("span", {}, gpHM(p.leave), gcMinOf(p.leave, day.day) >= 1440 ? el("small", { class: "muted", text: " (+1)" }) : null)
      : el("i", { class: "muted", text: "ยังอยู่" }),
    el("span", { class: `gc-du${p.long ? " gc-bad" : ""}`, text: p.inside_min != null ? gcHours(p.inside_min) : "" }),
    el("span", { class: "gc-late gc-bad", text: p.is_late ? `ช้า ${p.late_min}` : "" }))));
}

// ---- ตารางคิว: the truck due at each time. A section of the settings page (ตั้งค่า › คิว CP แก่งคอย, #settings/cp) since 22 Dec 2026:
// settings.js shows the section and calls gcOpenQueueSettings to fill it; /api/gps/cp/settings gives the table and the trucks to choose.
async function gcOpenQueueSettings() {
  const box = $("gcSetBox");
  fill(box, el("p", { class: "muted", text: "กำลังโหลด…" }));
  let r;
  try { r = await api("/api/gps/cp/settings"); } catch (err) { fill(box, el("p", { class: "error", text: `โหลดตารางคิวไม่สำเร็จ: ${err.message}` })); return; }
  fill(box, gcQueueCard(r.settings, r.vehicles));
}

function gcQueueCard(settings, vehicles) {
  const set = JSON.parse(JSON.stringify(settings));
  const big = vehicles.filter((v) => v.class !== "รถเล็ก").sort((a, b) => String(a.branch).localeCompare(String(b.branch), "th")
    || String(a.number).localeCompare(String(b.number), "th", { numeric: true }));
  const truckOpt = (sel) => [el("option", { value: "", text: "— เลือกรถ —" }),
    ...big.map((v) => el("option", { value: v.vehicle_id, selected: v.vehicle_id === sel, text: `#${v.number} ${v.plate} (${v.branch || "-"})` }))];
  const lists = {};
  const roundBox = (r, label) => {
    const list = el("div", { class: "gc-qlist" });
    lists[r] = list;
    const addRow = (it = { vehicle_id: "", time: "" }) => {
      const row = el("div", { class: "gc-qrow" },
        el("span", { class: "gc-rn" }),
        el("select", { class: "gc-qtruck", "aria-label": "รถ" }, ...truckOpt(it.vehicle_id)),
        el("input", { class: "gc-qtime", type: "text", inputmode: "numeric", placeholder: "04:30", value: it.time || "", "aria-label": "เวลา" }),
        el("button", { class: "btn small", type: "button", text: "ลบ", onclick: () => { row.remove(); renumber(); } }));
      list.append(row);
      renumber();
    };
    const renumber = () => [...list.children].forEach((row, i) => { row.querySelector(".gc-rn").textContent = String(i + 1); });
    for (const it of set.queue[r] || []) addRow(it);
    return el("div", { class: "gc-qround" }, el("h4", { text: `รอบ${label}` }), list,
      el("button", { class: "btn small", type: "button", text: "+ เพิ่มรถ", onclick: () => addRow() }));
  };
  const num = (v, label) => el("label", { class: "gc-qnum" }, label, el("input", { type: "number", min: "0", value: String(v), inputmode: "numeric" }));
  const every = num(set.morning_every_h, "รอบเช้า: รถคันเดิมกลับมาทุก (ชั่วโมง)");
  const expM = num(set.expected.morning, "เที่ยวรอบเช้า");
  const expE = num(set.expected.evening, "เที่ยวรอบเย็น");
  const expS = num(set.expected.saturday_evening, "เที่ยวรอบเย็นวันเสาร์");
  const late = num(set.late_min, "ช้ากว่าคิวเกินกี่นาทีถือว่าช้า");
  const win = (r) => el("label", { class: "gc-qnum" }, `ออกจากโรงงานรอบ${r === "morning" ? "เช้า" : "เย็น"}`,
    el("span", { class: "gc-qwin" }, el("input", { type: "text", value: set.leave_window[r][0], "data-k": `${r}0` }), "–", el("input", { type: "text", value: set.leave_window[r][1], "data-k": `${r}1` })));
  const winM = win("morning"), winE = win("evening");
  const msg = el("span", { class: "small muted" });
  const save = el("button", { class: "btn primary small", type: "button", text: "บันทึกตารางคิว", onclick: async () => {
    if (gc.saving) return;
    const body = {
      queue: Object.fromEntries(GC_ROUNDS.map(([r]) => [r, [...lists[r].children].map((row) => ({
        vehicle_id: row.querySelector(".gc-qtruck").value, time: row.querySelector(".gc-qtime").value.trim().replace(".", ":") })).filter((x) => x.vehicle_id)])),
      morning_every_h: every.querySelector("input").value,
      expected: { morning: expM.querySelector("input").value, evening: expE.querySelector("input").value, saturday_evening: expS.querySelector("input").value },
      late_min: late.querySelector("input").value,
      leave_window: Object.fromEntries(GC_ROUNDS.map(([r]) => [r, [0, 1].map((k) => (r === "morning" ? winM : winE).querySelector(`[data-k="${r}${k}"]`).value.trim().replace(".", ":"))])),
    };
    gc.saving = true; save.disabled = true; msg.textContent = "กำลังบันทึก…";
    try {
      await api("/api/gps/cp/settings", { method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
      msg.textContent = "บันทึกแล้ว"; msg.className = "small muted";          // รอบเข้า CP reads the table again every time it opens
    } catch (err) {
      msg.textContent = `บันทึกตารางคิวไม่สำเร็จ: ${err.message}`; msg.className = "small error";
    } finally { gc.saving = false; save.disabled = false; }
  } });
  return el("section", { class: "card gc-queue" },
    el("div", { class: "gc-qgrid" }, ...GC_ROUNDS.map(([r, l]) => roundBox(r, l)),
      el("div", { class: "gc-qround" }, el("h4", { text: "เกณฑ์" }), every, expM, expE, expS, late, winM, winE)),
    el("div", { class: "gc-qhint muted small", text: "รอบเช้า: เที่ยวที่ 2 ของรถแต่ละคันคิดจากเวลาในตาราง + ชั่วโมงที่ตั้งไว้ · รอบเย็น: คันละ 1 เที่ยว · เวลาปกติที่ GPS เห็นจริงดูได้จากเส้นเวลาในหน้า รอบเข้า CP" }),
    el("div", { class: "gp-barrow" }, save, msg));
}
