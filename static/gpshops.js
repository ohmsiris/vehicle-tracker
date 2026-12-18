"use strict";

// ตำแหน่งร้าน (#gps=shops[/<route_id>[/<YYYY-MM-DD>]], a tab of เส้นทางรถ, owner only; owner 17-18 Dec 2026). The route drivers send
// NongTick the sheet number of each shop as they reach it; the server (app/shop_pins.py) puts each message on the spot the truck stood
// at that time. A shop sent from the same spot on several days is พร้อมยืนยัน; the owner confirms it (or moves / clears a pin) here.
// Layout (the mockup the owner OK'd 18 Dec 2026): counts on top, the map left and the route's shops in sheet order right, the day's
// messages below (newest first).
// Data: /api/gps/shops (+ /confirm, /pin, /checkin/<id>, /driver, /regps). Uses gps.js's map (gp.map: one engine for every tab, the
// shops drawn in their own layer) and helpers, app.js's el / api, fleet.js's fill / showErr / goHash.
// Loaded after gps.js: nothing here runs at load time.

const gs = { route: 0, day: "", data: null, seq: 0, layer: null, markers: new Map(), moving: null, busy: false, fitted: "" };
const GS_STATUS = {
  pin: ["มีหมุดแล้ว", "ok"], ready: ["พร้อมยืนยัน", "info"], few: ["รอวันเพิ่ม", ""], clash: ["จุดไม่ตรงกัน", "bad"], none: ["ยังไม่มีข้อความ", "none"],
};
const GS_PLACE = { stood: "รถจอดอยู่ตอนส่ง", before: "รถเพิ่งออกจากจุดนี้", none: "รถกำลังวิ่ง ไม่มีจุดจอดก่อนหน้า", nogps: "ไม่มีข้อมูล GPS วันนี้", pending: "รอ GPS (อ่านตอนตี 2)" };
const gsLink = (route, day) => `#gps=shops${route ? `/${route}${day ? `/${day}` : ""}` : ""}`;

function gsOpen(arg) {
  const m = /^(\d+)?(?:\/(\d{4}-\d{2}-\d{2}))?$/.exec(arg || "");
  gs.route = m && m[1] ? Number(m[1]) : gs.route;
  gs.day = m && m[2] && gpValidDay(m[2]) ? m[2] : (m && m[1] ? "" : gs.day);
  gs.moving = null;
  $("gpMapBox").hidden = false;
  $("gpsView").classList.add("gs-on");
  fill($("gpNotes"));
  fill($("gpLegend"), ...gsLegend());
  gpMapReady().then(gsDrawMap);
  return gsLoad();
}

function gsClose() {
  $("gpsView").classList.remove("gs-on");
  fill($("gpBelow"));
  if (gp.map && gs.layer) gp.map.show(gs.layer, false);
}

async function gsLoad() {
  const mine = ++gs.seq;
  if (!gs.data) fill($("gpBody"), gpLoading("กำลังโหลดตำแหน่งร้าน…"));
  let r;
  try {
    r = await api(`/api/gps/shops?route_id=${gs.route || 0}&day=${gs.day || ""}`);
  } catch (err) {
    if (mine !== gs.seq || gp.tab !== "shops") return;
    showErr("gpError", `โหลดตำแหน่งร้านไม่สำเร็จ: ${err.message}`);
    fill($("gpBody"));
    return;
  }
  if (mine !== gs.seq || gp.tab !== "shops") return;
  showErr("gpError", "");
  gs.data = r;
  if (r.route) { gs.route = r.route.id; gs.day = r.day; }
  gsPaintBar();
  gsRender();
  gsDrawMap(gp.map);
}

// ------------------------------------------------------------------ bar: route, day, อ่าน GPS
function gsPaintBar() {
  const d = gs.data;
  const routes = (d.routes || []).slice().sort((a, b) => (b.linked - a.linked) || String(a.label).localeCompare(String(b.label), "th", { numeric: true }));
  const routeSel = el("select", { class: "gc-sel", "aria-label": "รถสาย", onchange: (e) => goHash(gsLink(e.target.value, "")) },
    !d.route ? el("option", { value: "", text: "เลือกรถสาย" }) : null,
    ...routes.map((r) => el("option", { value: r.id, selected: d.route && r.id === d.route.id, text: `รถสาย ${r.label}${r.driver ? ` (${r.driver})` : ""}${r.linked ? "" : " · ยังไม่มีคนขับส่ง"}` })));
  const days = (d.days || []).slice();
  if (d.day && !days.includes(d.day)) days.unshift(d.day);
  const daySel = d.route ? el("select", { class: "gc-sel", "aria-label": "วันที่", onchange: (e) => goHash(gsLink(gs.route, e.target.value)) },
    ...days.map((x) => el("option", { value: x, selected: x === d.day, text: `วันที่ ${gpDMY(x)}` }))) : null;
  const regps = d.route && d.route.vehicle_id ? el("button", { class: "btn small", type: "button", text: "อ่าน GPS วันนี้ใหม่",
    title: "อ่านตำแหน่งรถของวันที่เลือกจาก Cartrack ตอนนี้ แล้วจับคู่ข้อความใหม่ (วันนี้ก็ได้)", onclick: gsRegps }) : null;
  fill($("gpBar"), el("div", { class: "gp-barrow" }, routeSel, daySel, regps,
    el("span", { class: "muted small", text: "คนขับส่งเลขร้านในใบงานทางไลน์น้องติ๊ก ระบบดูว่ารถจอดอยู่ที่ไหนตอนส่ง" })));
}

async function gsRegps(e) {
  const btn = e.currentTarget;
  btn.disabled = true;
  btn.textContent = "กำลังอ่าน GPS…";
  try {
    await api("/api/gps/shops/regps", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ route_id: gs.route, day: gs.day }) });
    await gsLoad();
  } catch (err) {
    showErr("gpError", `อ่าน GPS ไม่สำเร็จ: ${err.message}`);
    btn.disabled = false;
    btn.textContent = "อ่าน GPS วันนี้ใหม่";
  }
}

// ------------------------------------------------------------------ counts and drivers
function gsKpis() {
  const c = gs.data.counts, t = Math.max(1, c.total);
  const bar = el("div", { class: "gs-bar" }, el("span", { class: "ok", style: `width:${(c.pin / t) * 100}%` }), el("span", { class: "info", style: `width:${(c.ready / t) * 100}%` }));
  const k = (label, value, sub, cls = "") => el("div", { class: `kpi ${cls}` }, el("div", { class: "kpi-label", text: label }),
    el("div", { class: "kpi-value", text: String(value) }), sub ? el("div", { class: "kpi-sub" }, sub) : null);
  const waiting = c.unmatched + c.unplaced;
  return el("div", { class: "kpis gs-kpis" },
    k("ร้านในใบงาน", c.total, gs.data.route.label),
    k("มีหมุดแล้ว", c.pin, bar, "ok"),
    k("พร้อมยืนยัน", c.ready, `ส่งจากจุดเดียวกัน ${gs.data.rules.ready_days} วันขึ้นไป`, c.ready ? "info" : ""),
    k("รอวันเพิ่ม", c.few, "ส่งมาแล้วแต่ยังไม่ครบวัน"),
    k("จุดไม่ตรงกัน", c.clash, "แต่ละวันอยู่คนละที่", c.clash ? "bad" : ""),
    k("ข้อความที่ต้องดู", waiting, c.pending ? `รอ GPS ${c.pending} ข้อความ` : "หาร้านไม่เจอ หรือหาที่จอดไม่ได้", waiting ? "warn" : ""));
}

function gsDrivers() {
  const d = gs.data;
  if (!(d.senders || []).length && (d.drivers || []).length) return null;
  const rows = (d.senders || []).map((s) => {
    const sel = el("select", { class: "gc-sel", "aria-label": `รถสายของ ${s.display_name}` },
      el("option", { value: "", text: "เลือกรถสาย" }),
      ...(d.routes || []).map((r) => el("option", { value: r.id, selected: r.id === s.suggest_route_id, text: `${r.label}${r.driver ? ` (${r.driver})` : ""}` })));
    return el("div", { class: "gs-sender" }, el("b", { text: s.display_name }), el("span", { class: "muted small", text: `ส่งล่าสุด ${gpAgo(s.last_at)}` }), sel,
      el("button", { class: "btn small primary", type: "button", text: "ผูกกับรถสาย", onclick: () => {
        if (!sel.value) { showErr("gpError", "เลือกรถสายก่อน"); return; }
        gsSave("/api/gps/shops/driver", "PUT", { user_id: s.user_id, route_id: Number(sel.value), display_name: s.display_name });
      } }),
      el("button", { class: "linkbtn small", type: "button", text: "ไม่ใช่คนขับ", title: "ซ่อนบัญชีนี้ (เช่น บัญชีของเจ้าของหรือพนักงานออฟฟิศ) ข้อความของเขาไม่นับเป็นการส่งเลขร้าน",
        onclick: () => gsSave("/api/gps/shops/driver", "PUT", { user_id: s.user_id, not_driver: true, display_name: s.display_name }) }));
  });
  return el("div", { class: "card gs-drivers" },
    el("h3", { text: "คนที่ส่งไลน์หาน้องติ๊ก (ยังไม่ได้ผูกกับรถสาย)" }),
    el("p", { class: "muted small", text: "ผูกบัญชีไลน์ของคนขับกับรถสายของเขาครั้งเดียว เลขที่เขาส่งจะอ่านตามใบงานของสายนั้น (ระบบเดาจากชื่อไว้ให้แล้ว ตรวจก่อนกด)" }),
    ...(rows.length ? rows : [el("p", { class: "muted", text: "ยังไม่มีใครส่งไลน์หาน้องติ๊ก" })]));
}

// ------------------------------------------------------------------ the page
function gsRender() {
  const d = gs.data;
  if (!d.route) {
    fill($("gpNotes"), gsDrivers());
    fill($("gpBody"), el("p", { class: "card muted", text: "ยังไม่มีคนขับที่ผูกกับรถสาย ให้คนขับเพิ่มน้องติ๊กเป็นเพื่อนแล้วส่งเลขร้าน จากนั้นผูกเขากับรถสายด้านบน" }));
    fill($("gpBelow"));
    return;
  }
  fill($("gpNotes"), gsKpis(), gsDrivers(), gs.moving ? gsMoveNote() : null);
  fill($("gpBody"), gsShopList());
  fill($("gpBelow"), gsMessages());
}

function gsPill(status) {
  const [text, cls] = GS_STATUS[status] || [status, ""];
  return el("span", { class: `gs-pill ${cls}`, text });
}

function gsInfo(s) {
  if (s.status === "pin") return s.far_m != null && s.far_m > gs.data.rules.clash_m ? `ข้อความล่าสุดห่างหมุด ${s.far_m.toLocaleString()} ม.` : (s.days ? `${s.days} วัน` : "ตั้งเอง");
  if (s.status === "ready" || s.status === "few") {
    const top = s.spots[0];
    if (!top) return `${s.days} วัน (ยังหาที่จอดไม่ได้)`;
    return top.n > 1 ? `${s.days} วัน ห่างกันไม่เกิน ${s.spread_m} ม.` : `${s.days} วัน`;
  }
  if (s.status === "clash") return `${s.spots.length} จุด ห่างกัน ${gsSpotGap(s.spots).toLocaleString()} ม.`;
  return "-";
}
function gsSpotGap(spots) {
  let m = 0;
  for (let i = 0; i < spots.length; i++) for (let j = i + 1; j < spots.length; j++) m = Math.max(m, gsMeters(spots[i], spots[j]));
  return Math.round(m);
}
function gsMeters(a, b) {
  const r = Math.PI / 180, x = (b.lng - a.lng) * r * Math.cos(((a.lat + b.lat) / 2) * r), y = (b.lat - a.lat) * r;
  return Math.sqrt(x * x + y * y) * 6371000;
}

function gsShopList() {
  const d = gs.data;
  const ready = d.shops.filter((s) => s.status === "ready");
  const head = el("div", { class: "gs-listhead" }, el("h3", {}, "ร้านในใบงาน ", el("span", { class: "muted small", text: "เรียงตามเลขในใบงาน" })),
    ready.length ? el("button", { class: "btn small primary", type: "button", text: `ยืนยันที่พร้อมทั้งหมด (${ready.length})`,
      onclick: () => gsSave("/api/gps/shops/confirm", "POST", { customer_ids: ready.map((s) => s.id) }) }) : null);
  const rows = d.shops.map((s) => {
    const act = s.status === "ready"
      ? el("button", { class: "btn small primary", type: "button", text: "ยืนยัน", onclick: (e) => { e.stopPropagation(); gsSave("/api/gps/shops/confirm", "POST", { customer_ids: [s.id] }); } })
      : el("button", { class: "linkbtn small", type: "button", text: s.pin ? "ย้ายหมุด" : (s.status === "clash" ? "เลือกจุด" : "วางหมุดเอง"),
        onclick: (e) => { e.stopPropagation(); gsStartMove(s); } });
    return el("tr", { id: `gsShop${s.id}`, class: `gs-row ${s.status}${s.sent_today ? " today" : ""}`, onclick: () => gsFocus(s) },
      el("td", { class: "gs-seq", text: String(s.seq ?? "") }),
      el("td", { text: s.name || "-" }),
      el("td", {}, gsPill(s.status)),
      el("td", { class: "muted small", text: gsInfo(s) }),
      el("td", { class: "gs-act" }, act));
  });
  return el("div", { class: "card gs-list" }, head,
    el("div", { class: "gs-scroll" }, el("table", { class: "gs-table" },
      el("thead", {}, el("tr", {}, el("th", { text: "เลข" }), el("th", { text: "ร้าน" }), el("th", { text: "สถานะ" }), el("th", { text: "ข้อมูล" }), el("th"))),
      el("tbody", {}, ...rows))));
}

function gsMessages() {
  const d = gs.data;
  const shopsBySeq = d.shops.slice().sort((a, b) => (a.seq ?? 0) - (b.seq ?? 0));
  const rows = d.checkins.map((c) => {
    let shop;
    if (c.ignored) shop = el("span", { class: "muted" }, c.note || "ไม่นับ", " ", el("button", { class: "linkbtn small", type: "button", text: "นับ",
      onclick: () => gsSave(`/api/gps/shops/checkin/${c.id}`, "PUT", { ignored: false }) }));
    else if (!c.customer_id) {
      const sel = el("select", { class: "gc-sel", "aria-label": "เลือกร้าน", onchange: (e) => e.target.value && gsSave(`/api/gps/shops/checkin/${c.id}`, "PUT", { customer_id: Number(e.target.value) }) },
        el("option", { value: "", text: "เลือกร้าน" }), ...shopsBySeq.map((s) => el("option", { value: s.id, text: `${s.seq} ${s.name}` })));
      shop = el("span", { class: "gs-pick" }, sel, el("button", { class: "linkbtn small", type: "button", text: "ไม่ใช่ร้านในสาย",
        onclick: () => gsSave(`/api/gps/shops/checkin/${c.id}`, "PUT", { ignored: true }) }));
    } else shop = el("span", {}, `${c.seq ?? ""} ${c.name || ""}`, " ", el("button", { class: "linkbtn small muted", type: "button", text: "ไม่นับ",
      title: "ข้อความนี้ไม่ใช่ตอนอยู่ที่ร้าน (ส่งผิด ส่งซ้ำ)", onclick: () => gsSave(`/api/gps/shops/checkin/${c.id}`, "PUT", { ignored: true }) }));
    const where = c.place === "stood" || c.place === "before"
      ? `${GS_PLACE[c.place]} · ${gpHM(c.still_start)}–${gpHM(c.still_end)}` : GS_PLACE[c.place] || c.place;
    const how = c.how === "number" ? "เลขในใบงาน" : c.how === "name" ? "ชื่อใกล้เคียง" : c.how === "manual" ? "เลือกเอง" : "หาร้านไม่เจอ";
    const warn = !c.ignored && (!c.customer_id || c.place === "none" || c.place === "nogps");
    return el("tr", { class: `${warn ? "warn" : ""}${c.ignored ? " ignored" : ""}`, onclick: () => c.lat != null && gp.map && gp.map.view([c.lat, c.lng], 17) },
      el("td", { class: "gs-tm", text: gpHMS(gpMs(c.sent_at)) }),
      el("td", { text: `“${c.text}”` }),
      el("td", {}, shop),
      el("td", { class: "muted small", text: how }),
      el("td", { class: "muted small", text: where }),
      el("td", { class: "muted small r", text: c.gap_m != null ? `${c.gap_m.toLocaleString()} ม.` : "" }));
  });
  return el("div", { class: "card gs-msgs" },
    el("h3", {}, `ข้อความจากคนขับ ${gpDMY(d.day)} `, el("span", { class: "muted small", text: `${d.checkins.length} รายการ · ใหม่สุดอยู่บน · กดแถวเพื่อดูบนแผนที่` })),
    d.checkins.length ? el("div", { class: "gs-scroll2" }, el("table", { class: "gs-table" },
      el("thead", {}, el("tr", {}, el("th", { text: "เวลา" }), el("th", { text: "ข้อความ" }), el("th", { text: "ร้าน" }), el("th", { text: "จับคู่" }),
        el("th", { text: "ตำแหน่งที่ใช้" }), el("th", { class: "r", text: "ห่างจากหมุด" }))),
      el("tbody", {}, ...rows))) : el("p", { class: "muted", text: "ไม่มีข้อความในวันนี้" }));
}

// ------------------------------------------------------------------ saving
async function gsSave(path, method, body) {
  if (gs.busy) return;
  gs.busy = true;
  try {
    await api(path, { method, headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
    showErr("gpError", "");
    await gsLoad();
  } catch (err) {
    showErr("gpError", `บันทึกไม่สำเร็จ: ${err.message}`);
  } finally {
    gs.busy = false;
  }
}

// ย้ายหมุด / วางหมุดเอง / เลือกจุด: the next click on the map is the shop's place
function gsStartMove(s) {
  gs.moving = s;
  gsRender();
  gsFocus(s);
}
function gsMoveNote() {
  const s = gs.moving;
  return el("div", { class: "card note gs-move" },
    el("span", {}, el("b", { text: `วางหมุด: ${s.seq} ${s.name}` }), " — คลิกบนแผนที่ตรงที่ร้านอยู่"),
    el("span", { class: "gp-pop-acts" },
      s.pin ? el("button", { class: "btn small danger", type: "button", text: "ล้างหมุด", onclick: () => { gs.moving = null; gsSave("/api/gps/shops/pin", "PUT", { customer_id: s.id }); } }) : null,
      el("button", { class: "btn small", type: "button", text: "ยกเลิก", onclick: () => { gs.moving = null; gsRender(); } })));
}
function gsMapClick(at) {
  if (gp.tab !== "shops" || !gs.moving) return;
  const s = gs.moving;
  gs.moving = null;
  gsSave("/api/gps/shops/pin", "PUT", { customer_id: s.id, lat: at[0], lng: at[1] });
}

// ------------------------------------------------------------------ the map
function gsLegend() {
  const key = (cls, text) => el("span", { class: "gp-key" }, el("span", { class: `gs-mk ${cls}`, text: "1" }), text);
  return [key("pin", "มีหมุดแล้ว"), key("ready", "พร้อมยืนยัน"), key("clash", "จุดไม่ตรงกัน"), key("few", "ส่งมาแล้ว ยังไม่ครบวัน"),
    el("span", { class: "gp-key" }, el("span", { class: "gs-dot" }), "จุดจอดวันนี้ที่ยังไม่มีชื่อ"),
    el("span", { class: "gp-key muted", text: "ตัวเลข = เลขร้านในใบงาน" })];
}

function gsPopup(s, spot) {
  const [text] = GS_STATUS[s.status] || [s.status];
  const sv = gpSv(spot.lat, spot.lng);
  return el("div", { class: "gp-pop" }, el("b", { text: `${s.seq} ${s.name}` }), el("span", { class: "muted", text: `${text} · ${gsInfo(s)}` }),
    spot.days != null && s.status !== "pin" ? el("span", { class: "muted small", text: `จุดนี้: ${spot.days} วัน ${spot.n} ครั้ง` }) : null,
    el("span", { class: "gp-pop-acts" },
      s.status === "ready" ? el("button", { class: "btn small primary", type: "button", text: "ยืนยัน", onclick: () => gsSave("/api/gps/shops/confirm", "POST", { customer_ids: [s.id] }) }) : null,
      s.status === "clash" ? el("button", { class: "btn small", type: "button", text: "ใช้จุดนี้",
        onclick: () => gsSave("/api/gps/shops/pin", "PUT", { customer_id: s.id, lat: spot.lat, lng: spot.lng }) }) : null,
      el("button", { class: "linkbtn small", type: "button", text: s.pin ? "ย้ายหมุด" : "วางหมุดเอง", onclick: () => gsStartMove(s) }), sv));
}

function gsDrawMap(map) {
  if (!map || gp.tab !== "shops" || !gs.data || !gs.data.route) return;
  if (!gs.layer) gs.layer = map.group();
  gpUseLayer("shops");
  map.clear(gs.layer);
  gs.markers.clear();
  const d = gs.data, pts = [];
  const track = gpDecode(d.track);
  if (track.length > 1) {
    map.line(gs.layer, track, { color: gpCssVar("--gp-casing", "#ffffff"), opacity: 0.7, weight: 6 });
    map.line(gs.layer, track, { color: gpCssVar("--gp-track", "#2f5bea"), opacity: 0.45, weight: 3 });
  }
  for (const st of d.stops || []) {
    if (st.named || gpNum(st.lat) == null) continue;
    map.marker(gs.layer, [st.lat, st.lng], { node: el("span", { class: "gs-dot" }), z: -100, title: "จุดจอดที่ยังไม่มีชื่อ",
      popup: el("div", { class: "gp-pop" }, el("b", { text: "จุดจอดที่ยังไม่มีชื่อ" }), el("span", { class: "muted", text: `${gpHM(st.start_ts)}–${gpHM(st.end_ts)}` }), gpSv(st.lat, st.lng)) });
  }
  for (const s of d.shops) {
    const list = s.pin ? [{ lat: s.pin.lat, lng: s.pin.lng }] : s.status === "clash" ? s.spots : s.spots.slice(0, 1);
    list.forEach((spot, i) => {
      if (gpNum(spot.lat) == null) return;
      pts.push([spot.lat, spot.lng]);
      const mk = map.marker(gs.layer, [spot.lat, spot.lng], { node: el("span", { class: `gs-mk ${s.status}`, text: String(s.seq ?? "") }),
        z: s.status === "clash" ? 400 : s.status === "ready" ? 300 : s.status === "pin" ? 200 : 100, rise: true, title: `${s.seq} ${s.name}`, popup: gsPopup(s, spot) });
      if (!i) gs.markers.set(s.id, mk);
    });
  }
  const key = `${d.route.id}/${d.day}`;
  if (gs.fitted !== key) {
    const fitTo = pts.length ? pts : track;
    if (fitTo.length) map.fit(fitTo, 28, 16);
    gs.fitted = key;
  }
}

function gsFocus(s) {
  document.querySelectorAll("#gpBody .gs-row.active").forEach((r) => r.classList.remove("active"));
  const row = $(`gsShop${s.id}`);
  if (row) row.classList.add("active");
  const mk = gs.markers.get(s.id);
  if (mk && gp.map) { gp.map.view(gp.map.pos(mk), Math.max(gp.map.zoom(), 16)); gp.map.open(mk); }
}
