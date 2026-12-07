"use strict";

// เส้นทางรถ (GPS) (#gps, owner only; the owner said yes on 07/12/2026): every truck on a map right now (ตอนนี้), and one truck's day
// (รายวัน, #gps=<vehicle_id>/<YYYY-MM-DD>): the day's track drawn bold over the truck's usual route (its last ~30 stored days drawn
// faint, so the usual way shows as a band), each stop numbered on the map and listed with when, how long, where, and a Street View
// link -- to see a long stop, or a stop off the usual way, without phoning the driver.
// Data: /api/gps/live, /api/gps/day (the server's gps routes, owner only like /api/cartrack/*). Owner only here too: the page has no
// entry in app/users.py PAGES, so a staff sign-in never gets the menu (applyMe hides navGps) nor the hash (staffMayOpen).
// The map is Leaflet, loaded from unpkg only the first time this page opens (most visits to the app never need it); when it cannot
// load, the lists still show. Times are read from Cartrack's "+07" strings as Thai time, whatever the browser's own time zone.
// Loaded BEFORE app.js: nothing here runs at load time.

const GP_LEAFLET_JS = "https://unpkg.com/leaflet@1.9.4/dist/leaflet.js";
const GP_LEAFLET_JS_SRI = "sha256-20nQCchB9co0qIjJZRGuk2/Z9VM+kNiyxNV1lvTlZBo=";
const GP_LEAFLET_CSS = "https://unpkg.com/leaflet@1.9.4/dist/leaflet.css";
const GP_LEAFLET_CSS_SRI = "sha256-p4NxAoJBhIIN+hmNHrzRCf9tD/miZyoHS5obTRR9BMY=";
const GP_TILES = "https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png";
const GP_HOME = [14.53, 100.91];          // Saraburi: where the map starts before any truck is drawn
const GP_REFRESH_MS = 30000;              // ตอนนี้ re-asks every 30 s (the server keeps Cartrack's answer ~15 s, so open pages stay under its rate limit)
const GP_USUAL_MIN_DAYS = 7;              // fewer stored days than this: the server cannot say what is "off the usual route" yet

const gp = {
  tab: "live", vid: "", day: "",
  live: null, liveSeq: 0, liveFitted: false, timer: null,
  dayData: null, daySeq: 0, stopMarkers: [],
  map: null, mapP: null, leafletP: null, liveLayer: null, dayLayer: null, liveMarkers: new Map(),
  wired: false,
};

// ------------------------------------------------------------------ time and numbers
const gpPad = (n) => String(n).padStart(2, "0");
// "2026-12-06 00:04:10+07" (Cartrack), "2026-12-07T03:01:02.123+00:00" (the server's own clock) -> epoch ms; NaN when unreadable.
// No offset at all is taken as Thai time: that is what Cartrack sends.
function gpMs(ts) {
  const m = /^(\d{4}-\d{2}-\d{2})[T ](\d{2}:\d{2})(:\d{2})?(?:\.\d+)?\s*(Z|[+-]\d{2}(?::?\d{2})?)?$/.exec(String(ts || "").trim());
  if (!m) return NaN;
  let off = m[4] || "+07:00";
  if (/^[+-]\d{2}$/.test(off)) off += ":00";
  else if (/^[+-]\d{4}$/.test(off)) off = `${off.slice(0, 3)}:${off.slice(3)}`;
  return Date.parse(`${m[1]}T${m[2]}${m[3] || ":00"}${off}`);
}
// a Date whose UTC fields are the Thai wall clock -- read it with getUTC*, never with the browser's zone
const gpThai = (ms) => new Date(ms + 7 * 3600000);
const gpToday = () => gpThai(Date.now()).toISOString().slice(0, 10);
function gpHM(ts) {
  const ms = gpMs(ts);
  if (!Number.isFinite(ms)) return "-";
  const d = gpThai(ms);
  return `${gpPad(d.getUTCHours())}:${gpPad(d.getUTCMinutes())}`;
}
function gpHMS(ms) {
  const d = gpThai(ms);
  return `${gpPad(d.getUTCHours())}:${gpPad(d.getUTCMinutes())}:${gpPad(d.getUTCSeconds())}`;
}
const gpDMY = (day) => (day ? `${day.slice(8, 10)}/${day.slice(5, 7)}/${day.slice(0, 4)}` : "-");
const gpDM = (day) => (day ? `${day.slice(8, 10)}/${day.slice(5, 7)}` : "-");
// a real calendar day (a typed 30/02 would otherwise roll over to March)
const gpValidDay = (s) => /^\d{4}-\d{2}-\d{2}$/.test(s || "") && !Number.isNaN(Date.parse(`${s}T00:00:00Z`))
  && new Date(`${s}T00:00:00Z`).toISOString().slice(0, 10) === s;
function gpShiftDay(day, n) {
  const d = new Date(`${day}T00:00:00Z`);
  d.setUTCDate(d.getUTCDate() + n);
  return d.toISOString().slice(0, 10);
}
// "เมื่อสักครู่" / "12 นาทีที่แล้ว" / "เมื่อ 08:15" (today) / "06/12/2026 17:40"
function gpAgo(ts) {
  const ms = gpMs(ts);
  if (!Number.isFinite(ms)) return "-";
  const min = Math.floor((Date.now() - ms) / 60000);
  if (min < 1) return "เมื่อสักครู่";
  if (min < 60) return `${min} นาทีที่แล้ว`;
  const day = gpThai(ms).toISOString().slice(0, 10);
  return day === gpToday() ? `เมื่อ ${gpHM(ts)}` : `${gpDMY(day)} ${gpHM(ts)}`;
}
function gpDur(min) {
  const m = Math.max(0, Math.round(Number(min) || 0));
  if (m < 60) return `${m} นาที`;
  const h = Math.floor(m / 60), r = m % 60;
  return r ? `${h} ชม. ${r} นาที` : `${h} ชม.`;
}
const gpKm = (v) => Number(v || 0).toLocaleString("th-TH", { maximumFractionDigits: 1 });
const gpNum = (v) => (v == null || v === "" || !Number.isFinite(Number(v)) ? null : Number(v));
const gpTruckCmp = (a, b) => String(a.branch || "").localeCompare(String(b.branch || ""), "th")
  || String(a.truck || "").localeCompare(String(b.truck || ""), "th", { numeric: true });

// Google's encoded polyline, precision 5 (what the server sends for a track) -> [[lat, lng], ...]. A cut-off string gives the points
// read so far rather than a broken one.
function gpDecode(str) {
  const s = String(str || ""), pts = [];
  let i = 0, lat = 0, lng = 0;
  while (i < s.length) {
    const d = [0, 0];
    for (let k = 0; k < 2; k++) {
      let shift = 0, result = 0, b;
      do {
        if (i >= s.length) return pts;
        b = s.charCodeAt(i++) - 63;
        result |= (b & 0x1f) << shift;
        shift += 5;
      } while (b >= 0x20);
      d[k] = result & 1 ? ~(result >> 1) : result >> 1;
    }
    lat += d[0]; lng += d[1];
    pts.push([lat / 1e5, lng / 1e5]);
  }
  return pts;
}

// ------------------------------------------------------------------ small pieces
function gpSv(lat, lng) {
  const a = gpNum(lat), b = gpNum(lng);
  if (a == null || b == null || (a === 0 && b === 0)) return null;
  return el("a", { class: "gp-sv", href: `https://www.google.com/maps/@?api=1&map_action=pano&viewpoint=${a.toFixed(6)},${b.toFixed(6)}`,
    target: "_blank", rel: "noopener noreferrer", title: "เปิดภาพถนนจริงตรงจุดนี้ใน Google Maps", text: "Street View", onclick: (e) => e.stopPropagation() });
}
// moving / engine on while parked / engine off; a box that is off or silent is greyed whatever its last report said
function gpState(t) {
  if (t.box_off) return { key: "nobox", text: "ปิดกล่อง GPS" };
  if (t.silent) return { key: "nobox", text: "กล่องไม่ส่งข้อมูล" };
  if (t.moving) return { key: "moving", text: "กำลังวิ่ง" };
  if (t.ignition) return { key: "idle", text: "จอดติดเครื่อง" };
  return { key: "parked", text: "ดับเครื่อง" };
}
const gpTruckName = (t) => `#${t.truck || "-"}${t.branch ? ` ${t.branch}` : ""}`;
const gpCssVar = (name, dflt) => (getComputedStyle(document.documentElement).getPropertyValue(name) || "").trim() || dflt;
function gpDayLink(vid, day) { return `#gps=${vid}/${day}`; }
function gpDayBtn(t) {
  return el("button", { class: "btn small", type: "button", text: "ดูวันนี้", title: "เส้นทางและจุดจอดของคันนี้วันนี้",
    onclick: (e) => { e.stopPropagation(); goHash(gpDayLink(t.vehicle_id, gpToday())); } });
}
function gpLoading(text) { return el("p", { class: "card muted", text }); }

// ------------------------------------------------------------------ the map (Leaflet, loaded on first use)
function gpLoadLeaflet() {
  if (window.L && window.L.map) return Promise.resolve(window.L);
  if (gp.leafletP) return gp.leafletP;
  gp.leafletP = new Promise((resolve, reject) => {
    if (!document.querySelector(`link[href="${GP_LEAFLET_CSS}"]`)) {
      document.head.append(el("link", { rel: "stylesheet", href: GP_LEAFLET_CSS, integrity: GP_LEAFLET_CSS_SRI, crossorigin: "" }));
    }
    const s = el("script", { src: GP_LEAFLET_JS, integrity: GP_LEAFLET_JS_SRI, crossorigin: "" });
    const stop = setTimeout(() => { s.remove(); reject(new Error("ช้าเกินไป")); }, 20000);
    s.addEventListener("load", () => { clearTimeout(stop); if (window.L && window.L.map) resolve(window.L); else reject(new Error("ไฟล์แผนที่ไม่สมบูรณ์")); });
    s.addEventListener("error", () => { clearTimeout(stop); s.remove(); reject(new Error("ต่อ unpkg.com ไม่ได้")); });
    document.head.append(s);
  }).catch((err) => { gp.leafletP = null; throw err; });         // the next visit to the page tries again
  return gp.leafletP;
}

function gpMapFail(why) {
  $("gpMap").hidden = true;
  $("gpLegend").hidden = true;
  const msg = $("gpMapMsg");
  msg.hidden = false;
  msg.textContent = `โหลดแผนที่ไม่สำเร็จ (${why}) — ยังดูรายการด้านล่างได้ ลองเปิดหน้านี้ใหม่อีกครั้ง`;
}

// one map for both tabs, made the first time the page is visible (Leaflet measures its box when it is made)
function gpMapReady() {
  if (gp.map) { gp.map.invalidateSize(); return Promise.resolve(gp.map); }
  if (gp.mapP) return gp.mapP;
  gp.mapP = gpLoadLeaflet().then((L) => {
    $("gpMap").hidden = false;
    $("gpMapMsg").hidden = true;
    $("gpLegend").hidden = false;
    const map = L.map("gpMap", { zoomControl: true }).setView(GP_HOME, 10);
    map.attributionControl.setPrefix('<a href="https://leafletjs.com" target="_blank" rel="noopener noreferrer">Leaflet</a>');
    // The app's pages send no Referer at all (Referrer-Policy: no-referrer in app/main.py, so the ?token= link never leaks);
    // OpenStreetMap's tile servers refuse tile requests with no Referer, so the tiles alone send the site's origin -- never a path.
    L.tileLayer(GP_TILES, { maxZoom: 19, attribution: "&copy; OpenStreetMap contributors", referrerPolicy: "strict-origin" }).addTo(map);
    // the wheel scrolls the page past the map until the map is clicked: the lists below it must stay reachable with the wheel
    map.scrollWheelZoom.disable();
    map.on("click focus", () => map.scrollWheelZoom.enable());
    map.on("mouseout blur", () => map.scrollWheelZoom.disable());
    gp.liveLayer = L.layerGroup();
    gp.dayLayer = L.layerGroup();
    gp.map = map;
    // Leaflet only watches the window: the sidebar folding open/closed widens the map box without a window resize
    if (window.ResizeObserver) new ResizeObserver(() => map.invalidateSize()).observe($("gpMap"));
    return map;
  }).catch((err) => { gp.mapP = null; gpMapFail(err.message); return null; });
  return gp.mapP;
}

function gpUseLayer(which) {
  if (!gp.map) return;
  const on = which === "live" ? gp.liveLayer : gp.dayLayer, off = which === "live" ? gp.dayLayer : gp.liveLayer;
  if (gp.map.hasLayer(off)) gp.map.removeLayer(off);
  if (!gp.map.hasLayer(on)) on.addTo(gp.map);
}

function gpShowMap() {
  const box = $("gpMapBox");
  if (box && isNarrow()) box.scrollIntoView({ block: "nearest", behavior: "smooth" });
}

// ------------------------------------------------------------------ page
function gpWire() {
  if (gp.wired) return;
  gp.wired = true;
  $("gpTabLive").addEventListener("click", () => goHash("#gps"));
  $("gpTabDay").addEventListener("click", () => {
    if (gp.vid) { goHash(gpDayLink(gp.vid, gp.day || gpToday())); return; }
    gp.tab = "day";                                     // no truck chosen yet: the picker, on the same #gps address
    gpPaintTabs();
    gpLoadDay();
  });
  // leaving the page (any other address) stops the 30-second refresh; coming back to the browser tab refreshes at once
  window.addEventListener("hashchange", () => { if (!/^#gps(=|$)/.test(location.hash)) gpStopTimer(); });
  document.addEventListener("visibilitychange", () => {
    if (!document.hidden && gp.tab === "live" && !$("gpsView").hidden && !gp.timer) gpLoadLive();
  });
}

function gpPaintTabs() {
  for (const [id, tab] of [["gpTabLive", "live"], ["gpTabDay", "day"]]) {
    $(id).classList.toggle("active", gp.tab === tab);
    $(id).setAttribute("aria-selected", String(gp.tab === tab));
  }
}

// #gps -> ตอนนี้; #gps=<vehicle_id>/<YYYY-MM-DD> -> that truck's day (today when the date is missing)
async function openGps(arg) {
  if (typeof isStaff === "function" && isStaff()) return;          // owner only (route() has already sent staff home)
  gpWire();
  showView("gps");
  const m = /^([^/]+)(?:\/(.*))?$/.exec(arg || "");
  if (m && UUID_RE.test(m[1])) {
    gp.tab = "day";
    gp.vid = m[1];
    const today = gpToday();
    gp.day = gpValidDay(m[2]) && m[2] <= today ? m[2] : today;
  } else gp.tab = "live";
  gpPaintTabs();
  showErr("gpError", "");
  // the lists never wait for the map (a slow or blocked unpkg.com would leave the page blank): whatever data is in hand is drawn
  // on the map once it is ready
  gpMapReady().then((map) => {
    if (!map || $("gpsView").hidden) return;
    if (gp.tab === "live" && gp.live) { gpUseLayer("live"); gpRenderLive(); }
    else if (gp.tab === "day" && gp.dayData && gp.dayData.vehicle_id === gp.vid && gp.dayData.day === gp.day) { gpUseLayer("day"); gpDayMap(gp.dayData); }
  });
  if (gp.tab === "live") { gp.liveFitted = false; return gpLoadLive(true); }
  return gpLoadDay();
}

// ------------------------------------------------------------------ ตอนนี้
function gpStopTimer() { clearTimeout(gp.timer); gp.timer = null; }
function gpSchedule() {
  gpStopTimer();
  if (gp.tab === "live" && !$("gpsView").hidden && !document.hidden) gp.timer = setTimeout(gpTick, GP_REFRESH_MS);
}
function gpTick() {
  gp.timer = null;
  // checked on every tick: a page opened from the menu without an address change leaves no hashchange behind
  if ($("gpsView").hidden || gp.tab !== "live" || document.hidden) return;
  gpLoadLive();
}

async function gpLoadLive(first = false) {
  gpUseLayer("live");
  if (first) {
    gpPaintLiveBar();
    $("gpNotes").replaceChildren();
    if (gp.live) gpRenderLive(); else fill($("gpBody"), gpLoading("กำลังถามตำแหน่งรถ…"));
  }
  const mine = ++gp.liveSeq;
  let r;
  try {
    r = await api("/api/gps/live");
  } catch (err) {
    if (mine !== gp.liveSeq || gp.tab !== "live") return;
    showErr("gpError", `โหลดตำแหน่งรถไม่สำเร็จ: ${err.message}`);
    if (!gp.live) fill($("gpBody"));
    gpSchedule();
    return;
  }
  if (mine !== gp.liveSeq) return;
  gp.live = r;
  if (gp.tab !== "live" || $("gpsView").hidden) return;
  showErr("gpError", "");
  gpRenderLive();
  gpSchedule();
}

function gpPaintLiveBar() {
  const at = el("span", { id: "gpLiveAt", class: "muted small" });
  const again = el("button", { class: "btn small", type: "button", text: "อัปเดตตอนนี้", onclick: () => gpLoadLive() });
  fill($("gpBar"), el("div", { class: "gp-barrow" }, el("span", { id: "gpLiveCounts", class: "gp-counts" }), el("span", { class: "grow" }), at, again));
  fill($("gpLegend"),
    ...[["moving", "กำลังวิ่ง"], ["idle", "จอดติดเครื่อง"], ["parked", "ดับเครื่อง"], ["nobox", "กล่องปิด / ไม่ส่งข้อมูล"]]
      .map(([k, t]) => el("span", { class: "gp-key" }, el("span", { class: `gp-dot ${k}` }), t)));
}

function gpRenderLive() {
  if (!$("gpLiveAt")) gpPaintLiveBar();
  const trucks = (gp.live.trucks || []).filter((t) => gpNum(t.lat) != null && gpNum(t.lng) != null).sort(gpTruckCmp);
  const atMs = gpMs(gp.live.at);
  $("gpLiveAt").textContent = `อัปเดต ${gpHMS(Number.isFinite(atMs) ? atMs : Date.now())} · ทุก 30 วินาที`;
  const n = { moving: 0, idle: 0, parked: 0, nobox: 0 };
  for (const t of trucks) n[gpState(t).key]++;
  fill($("gpLiveCounts"),
    el("strong", { text: `${trucks.length} คัน` }),
    el("span", { text: ` · วิ่ง ${n.moving} · จอดติดเครื่อง ${n.idle} · ดับเครื่อง ${n.parked}` }),
    n.nobox ? el("span", { class: "muted", text: ` · กล่องปิด/ไม่ส่งข้อมูล ${n.nobox}` }) : null);
  gpLiveMarkers(trucks);
  if (!trucks.length) { fill($("gpBody"), el("p", { class: "card muted", text: "ยังไม่มีรถที่ GPS ส่งตำแหน่งมา" })); return; }
  fill($("gpBody"), el("div", { class: "card gp-tablecard" }, el("div", { class: "tablewrap" },
    el("table", { class: "gp-live" },
      el("thead", {}, el("tr", {}, ...["รถ", "สถานะ", "ความเร็ว", "ที่อยู่", "รายงานล่าสุด", ""].map((h) => el("th", { text: h })))),
      el("tbody", {}, ...trucks.map(gpLiveRow))))));
}

function gpLiveRow(t) {
  const st = gpState(t);
  const focus = () => gpFocusTruck(t.vehicle_id);
  return el("tr", { class: `gp-row ${st.key}`, tabindex: "0", title: "แสดงบนแผนที่", onclick: focus, onkeydown: (e) => { if (e.key === "Enter") focus(); } },
    el("td", { class: "gp-c-truck" }, el("strong", { text: gpTruckName(t) }), el("div", { class: "muted small", text: t.plate || "" })),
    el("td", { class: "gp-c-state" }, el("span", { class: `gp-dot ${st.key}` }), ` ${st.text}`,
      t.box_off ? el("div", { class: "muted small", text: t.box_off }) : null),
    el("td", { class: "gp-c-speed r", text: st.key === "nobox" ? "-" : `${Math.round(gpNum(t.speed) || 0)} กม./ชม.` }),
    el("td", { class: "gp-c-addr small", text: t.address || "-" }),
    el("td", { class: "gp-c-seen small", text: gpAgo(t.event_ts) }),
    el("td", { class: "gp-c-acts" }, gpDayBtn(t), " ", gpSv(t.lat, t.lng)));
}

function gpPinIcon(t) {
  const st = gpState(t);
  return window.L.divIcon({ className: "gp-pinwrap", iconSize: [0, 0], html: el("span", { class: `gp-pin ${st.key}`, text: String(t.truck || "?") }) });
}

function gpLivePopup(t) {
  const st = gpState(t);
  return el("div", { class: "gp-pop" },
    el("div", {}, el("strong", { text: gpTruckName(t) }), el("span", { class: "muted", text: t.plate ? ` · ${t.plate}` : "" })),
    el("div", {}, el("span", { class: `gp-dot ${st.key}` }), ` ${st.text}`, st.key === "moving" ? ` ${Math.round(gpNum(t.speed) || 0)} กม./ชม.` : ""),
    t.box_off ? el("div", { class: "muted", text: t.box_off }) : null,
    t.address ? el("div", { class: "muted", text: t.address }) : null,
    el("div", { class: "muted", text: `รายงานล่าสุด ${gpAgo(t.event_ts)}` }),
    el("div", { class: "gp-pop-acts" }, gpDayBtn(t), gpSv(t.lat, t.lng)));
}

// the markers are kept between refreshes (moved, re-coloured, popup refreshed) so an open popup stays open
function gpLiveMarkers(trucks) {
  if (!gp.map) return;
  gpUseLayer("live");                 // the map may have come after the first gpUseLayer call (Leaflet still loading then)
  const L = window.L, seen = new Set();
  for (const t of trucks) {
    seen.add(t.vehicle_id);
    const at = [gpNum(t.lat), gpNum(t.lng)];
    const z = t.moving ? 600 : t.ignition ? 300 : 0;
    let mk = gp.liveMarkers.get(t.vehicle_id);
    if (!mk) {
      mk = L.marker(at, { icon: gpPinIcon(t), title: gpTruckName(t), riseOnHover: true, zIndexOffset: z }).bindPopup(gpLivePopup(t));
      gp.liveMarkers.set(t.vehicle_id, mk);
      mk.addTo(gp.liveLayer);
    } else {
      mk.setLatLng(at);
      mk.setIcon(gpPinIcon(t));
      mk.setZIndexOffset(z);
      mk.setPopupContent(gpLivePopup(t));
    }
  }
  for (const [vid, mk] of gp.liveMarkers) if (!seen.has(vid)) { gp.liveLayer.removeLayer(mk); gp.liveMarkers.delete(vid); }
  if (!gp.liveFitted && trucks.length) {
    gp.liveFitted = true;
    gp.map.fitBounds(L.latLngBounds(trucks.map((t) => [gpNum(t.lat), gpNum(t.lng)])), { padding: [30, 30], maxZoom: 13 });
  }
}

function gpFocusTruck(vid) {
  const mk = gp.liveMarkers.get(vid);
  if (!gp.map || !mk) return;
  gp.map.setView(mk.getLatLng(), Math.max(gp.map.getZoom(), 14));
  mk.openPopup();
  gpShowMap();
}

// ------------------------------------------------------------------ รายวัน
// the trucks to choose from: the live list (every truck that has GPS); when it cannot be had, at least the truck being shown
async function gpEnsureLive() {
  if (gp.live) return;
  try { gp.live = await api("/api/gps/live"); } catch (err) { /* the picker falls back to the truck on screen */ }
}

function gpPaintDayBar() {
  const today = gpToday();
  const trucks = [...((gp.live && gp.live.trucks) || [])].sort(gpTruckCmp);
  const d = gp.dayData && gp.dayData.vehicle_id === gp.vid ? gp.dayData : null;
  if (gp.vid && !trucks.some((t) => t.vehicle_id === gp.vid)) trucks.unshift({ vehicle_id: gp.vid, truck: d ? d.truck : "?", branch: d ? d.branch : "", plate: d ? d.plate : "" });
  const pick = el("select", { "aria-label": "รถ", class: "gp-pick" },
    gp.vid ? null : el("option", { value: "", text: "— เลือกรถ —" }),
    ...trucks.map((t) => el("option", { value: t.vehicle_id, text: `${gpTruckName(t)}${t.plate ? ` · ${t.plate}` : ""}`, selected: t.vehicle_id === gp.vid })));
  pick.addEventListener("change", () => { if (pick.value) goHash(gpDayLink(pick.value, gp.day || today)); });
  const day = gp.day || today;
  const date = el("input", { type: "date", value: day, max: today, "aria-label": "วันที่" });
  date.addEventListener("change", () => { if (gp.vid && gpValidDay(date.value) && date.value <= today) goHash(gpDayLink(gp.vid, date.value)); });
  const go = (n) => () => { if (gp.vid) goHash(gpDayLink(gp.vid, gpShiftDay(day, n))); };
  fill($("gpBar"), el("div", { class: "gp-barrow gp-daybar" }, pick,
    el("span", { class: "gp-dates" },
      el("button", { class: "btn small", type: "button", text: "< วันก่อน", disabled: !gp.vid, onclick: go(-1) }),
      date,
      el("button", { class: "btn small", type: "button", text: "วันถัดไป >", disabled: !gp.vid || day >= today, onclick: go(1) })),
    el("span", { class: "muted small gp-dmy", text: gpDMY(day) })));
  fill($("gpLegend"),
    el("span", { class: "gp-key" }, el("span", { class: "gp-line today" }), day === today ? "เส้นทางวันนี้" : "เส้นทางวันที่เลือก"),
    el("span", { class: "gp-key" }, el("span", { class: "gp-line usual" }), "เส้นทางปกติ (30 วันก่อนหน้า)"),
    el("span", { class: "gp-key" }, el("span", { class: "gp-stop" }, "1"), "จุดจอด"),
    el("span", { class: "gp-key" }, el("span", { class: "gp-stop long" }, "2"), "จอดนาน"),
    el("span", { class: "gp-key" }, el("span", { class: "gp-stop off" }, "3"), "นอกเส้นทางปกติ"),
    el("span", { class: "gp-key" }, el("span", { class: "gp-stop home" }, "4"), "ที่โรงน้ำแข็ง"));
}

async function gpLoadDay() {
  gpStopTimer();
  gpUseLayer("day");
  if (gp.dayLayer) gp.dayLayer.clearLayers();
  gp.stopMarkers = [];
  $("gpNotes").replaceChildren();
  gpPaintDayBar();
  // the picker's list comes alongside the day, not before it (the live answer asks Cartrack when the server has none kept)
  if (!gp.live) gpEnsureLive().then(() => { if (gp.tab === "day" && gp.live) gpPaintDayBar(); });
  if (!gp.vid) { fill($("gpBody"), el("p", { class: "card muted", text: "เลือกรถที่จะดูเส้นทาง" })); return; }
  const mine = ++gp.daySeq;
  const today = gp.day === gpToday();
  fill($("gpBody"), gpLoading(today ? "กำลังถามเส้นทางวันนี้จาก Cartrack…" : "กำลังโหลด… (วันที่ยังไม่ได้เก็บไว้ ต้องถาม Cartrack อาจใช้เวลาราว 10–20 วินาที)"));
  let d;
  try {
    d = await api(`/api/gps/day?vehicle_id=${encodeURIComponent(gp.vid)}&day=${encodeURIComponent(gp.day)}`);
  } catch (err) {
    if (mine !== gp.daySeq || gp.tab !== "day" || $("gpsView").hidden) return;   // the owner has moved on: leave their page alone
    showErr("gpError", `โหลดเส้นทางไม่สำเร็จ: ${err.message}`);
    fill($("gpBody"));
    return;
  }
  if (mine !== gp.daySeq || gp.tab !== "day") return;
  showErr("gpError", "");
  gp.dayData = d;
  gpPaintDayBar();
  gpRenderDay(d);
}

function gpRenderDay(d) {
  const s = d.summary || {};
  const stops = d.stops || [];
  const judged = (d.usual_days || 0) >= GP_USUAL_MIN_DAYS;
  fill($("gpNotes"),
    d.ready === false ? el("p", { class: "gp-note warn", text: "ยังไม่ได้เปิดที่เก็บประวัติเส้นทาง (ตารางในฐานข้อมูลยังไม่มี) — ดูได้เฉพาะที่ถาม Cartrack ตอนนี้" }) : null,
    d.source === "cartrack" && d.day === gpToday() ? el("p", { class: "gp-note", text: "ข้อมูลวันนี้ถึงตอนนี้ (ยังไม่จบวัน)" }) : null,
    !judged ? el("p", { class: "gp-note muted", text: "ยังมีประวัติไม่พอบอกเส้นทางปกติ (ต้อง 7 วันขึ้นไป)" }) : null);
  gpDayMap(d);
  const bits = [
    ["กม.", gpKm(s.km)], ["เที่ยว", String(s.trips || 0)], ["เวลาวิ่ง", gpDur(s.moving_min)], ["จอด", `${s.stops || 0} ครั้ง`],
    ["จอดนาน", String(s.long_stops || 0), s.long_stops ? "bad" : ""],
    judged ? ["นอกเส้นทาง", String(s.off_route || 0), s.off_route ? "warn" : ""] : null,
    ["ออก", s.first_out ? gpHM(s.first_out) : "-"], ["กลับ", s.last_in ? gpHM(s.last_in) : "-"],
  ].filter(Boolean);
  const head = el("div", { class: "card gp-sum" },
    el("div", { class: "gp-sum-title" }, el("strong", { text: `${gpTruckName(d)}${d.plate ? ` · ${d.plate}` : ""}` }), el("span", { class: "muted", text: ` · ${gpDMY(d.day)}` })),
    el("div", { class: "gp-sum-row" }, ...bits.map(([k, v, tone]) => el("span", { class: `gp-stat ${tone || ""}`.trim() }, el("span", { class: "muted small", text: k }), el("b", { text: v })))));
  fill($("gpBody"), head, gpDaysStrip(d), gpTimeline(d, stops));
}

// the truck's stored days, oldest left, so the strip reads like the วันก่อน / วันถัดไป buttons
function gpDaysStrip(d) {
  const days = [...(d.days || [])].reverse();
  if (!days.length) return null;
  const strip = el("div", { class: "gp-days", role: "list", "aria-label": "วันที่เก็บไว้" },
    ...days.map((x) => el("button", { class: `gp-daychip${x.day === d.day ? " active" : ""}`, type: "button", role: "listitem",
      title: `${gpDMY(x.day)} · ${gpKm(x.km)} กม. · จอด ${x.stops || 0} ครั้ง`, onclick: () => goHash(gpDayLink(gp.vid, x.day)) },
      el("b", { text: gpDM(x.day) }), el("span", { text: `${gpKm(x.km)} กม.` }))));
  // the chosen day in the middle of the strip (scrollLeft only: scrollIntoView would also move the page on a phone)
  setTimeout(() => {
    const a = strip.querySelector(".active");
    strip.scrollLeft = a ? a.offsetLeft - (strip.clientWidth - a.offsetWidth) / 2 : strip.scrollWidth;
  }, 0);
  return el("div", { class: "card gp-dayscard" }, el("div", { class: "muted small", text: `วันที่เก็บไว้ของคันนี้ (${days.length} วันล่าสุด)` }), strip);
}

function gpStopPlace(p) {
  const g = p.geofence || "", t = p.place || "";
  if (g && t && g !== t) return [el("strong", { text: g }), el("div", { class: "muted small", text: t })];
  return [el("span", { text: g || t || "ไม่ทราบที่อยู่" })];
}

function gpTimeline(d, stops) {
  // ignition cycles parked at the plant are trips too, but not driving: "did not run" goes by the moving trips
  const moved = (d.summary && d.summary.trips) || (d.trips || []).filter((t) => t.moving).length;
  if (!moved && !stops.length) {
    return el("p", { class: "card muted", text: d.day === gpToday() ? "วันนี้รถยังไม่ได้วิ่ง" : `รถไม่ได้วิ่งในวันที่ ${gpDMY(d.day)}` });
  }
  if (!stops.length) return el("p", { class: "card muted", text: "ไม่มีจุดจอดระหว่างทาง (ออกแล้วกลับโดยไม่หยุด)" });
  const s = d.summary || {};
  return el("div", { class: "card gp-tl" },
    el("h3", { class: "gp-tl-title", text: `จุดจอด ${stops.length} ครั้ง` }),
    s.first_out ? el("div", { class: "gp-tl-edge muted small", text: `ออกวิ่ง ${gpHM(s.first_out)}` }) : null,
    el("ol", { class: "gp-stops" }, ...stops.map((p, i) => gpStopRow(p, i))),
    s.last_in ? el("div", { class: "gp-tl-edge muted small", text: `จบการวิ่ง ${gpHM(s.last_in)}` }) : null);
}

function gpStopClass(p) { return `gp-stop${p.long ? " long" : ""}${p.off_route ? " off" : ""}${p.home ? " home" : ""}`; }

function gpStopRow(p, i) {
  const n = p.n || i + 1;
  const engine = gpNum(p.engine_on_min) ? ` (ติดเครื่อง ${gpDur(p.engine_on_min)})` : "";
  const open = () => gpFocusStop(i);
  return el("li", { class: `gp-stoprow${p.long ? " long" : ""}${p.off_route ? " off" : ""}`, id: `gpStop${i}`, tabindex: "0",
    onclick: open, onkeydown: (e) => { if (e.key === "Enter") open(); } },
    el("span", { class: gpStopClass(p), text: String(n) }),
    el("div", { class: "gp-stop-main" },
      el("div", {}, el("b", { text: `${gpHM(p.start_ts)}–${gpHM(p.end_ts)}` }), `  จอด ${gpDur(p.minutes)}${engine}`),
      el("div", { class: "gp-stop-place" }, ...gpStopPlace(p)),
      p.long || p.off_route ? el("div", { class: "gp-badges" },
        p.long ? el("span", { class: "badge urgent", text: "จอดนาน" }) : null,
        p.off_route ? el("span", { class: "badge warn", text: "นอกเส้นทางปกติ" }) : null) : null),
    el("div", { class: "gp-stop-acts" }, gpSv(p.lat, p.lng)));
}

function gpStopPopup(p, i) {
  const engine = gpNum(p.engine_on_min) ? ` (ติดเครื่อง ${gpDur(p.engine_on_min)})` : "";
  return el("div", { class: "gp-pop" },
    el("strong", { text: `จุดจอดที่ ${p.n || i + 1}` }),
    el("div", { text: `${gpHM(p.start_ts)}–${gpHM(p.end_ts)} · จอด ${gpDur(p.minutes)}${engine}` }),
    el("div", { class: "gp-stop-place" }, ...gpStopPlace(p)),
    p.long ? el("div", { class: "error", text: "จอดนาน" }) : null,
    p.off_route ? el("div", { class: "gp-offtext", text: "นอกเส้นทางปกติ" }) : null,
    el("div", { class: "gp-pop-acts" }, gpSv(p.lat, p.lng)));
}

function gpDayMap(d) {
  if (!gp.map) return;
  gpUseLayer("day");
  const L = window.L, layer = gp.dayLayer;
  layer.clearLayers();
  gp.stopMarkers = [];
  const usualColor = gpCssVar("--gp-usual", "#5b6270"), usualOp = Number(gpCssVar("--gp-usual-op", "0.12")) || 0.12;
  for (const line of d.usual || []) {
    const pts = gpDecode(line);
    if (pts.length > 1) L.polyline(pts, { color: usualColor, opacity: usualOp, weight: 8, lineCap: "round", lineJoin: "round", interactive: false }).addTo(layer);
  }
  const track = gpDecode(d.track);
  if (track.length > 1) {
    // a light casing under the line keeps it readable over any road colour, in both themes
    L.polyline(track, { color: gpCssVar("--gp-casing", "#ffffff"), opacity: 0.85, weight: 7, interactive: false }).addTo(layer);
    L.polyline(track, { color: gpCssVar("--gp-track", "#2f5bea"), opacity: 0.95, weight: 4, interactive: false }).addTo(layer);
  }
  const stopPts = [];
  (d.stops || []).forEach((p, i) => {
    const lat = gpNum(p.lat), lng = gpNum(p.lng);
    if (lat == null || lng == null || (lat === 0 && lng === 0)) { gp.stopMarkers[i] = null; return; }
    stopPts.push([lat, lng]);
    const mk = L.marker([lat, lng], { icon: L.divIcon({ className: "gp-pinwrap", iconSize: [0, 0], html: el("span", { class: gpStopClass(p), text: String(p.n || i + 1) }) }),
      zIndexOffset: p.long ? 500 : p.off_route ? 400 : p.home ? 0 : 200, title: `จุดจอดที่ ${p.n || i + 1}` }).bindPopup(gpStopPopup(p, i));
    mk.on("popupopen", () => gpMarkStop(i));
    mk.addTo(layer);
    gp.stopMarkers[i] = mk;
  });
  const fitTo = track.length > 1 ? track : stopPts;
  if (fitTo.length) { gp.map.fitBounds(L.latLngBounds(fitTo), { padding: [28, 28], maxZoom: 16 }); return; }
  // nothing driven that day: where the truck is now, else the home view
  const t = ((gp.live && gp.live.trucks) || []).find((x) => x.vehicle_id === d.vehicle_id);
  if (t && gpNum(t.lat) != null && gpNum(t.lng) != null) gp.map.setView([gpNum(t.lat), gpNum(t.lng)], 13);
  else gp.map.setView(GP_HOME, 10);
}

function gpMarkStop(i) {
  document.querySelectorAll("#gpBody .gp-stoprow.active").forEach((r) => r.classList.remove("active"));
  const row = $(`gpStop${i}`);
  if (row) row.classList.add("active");
}

function gpFocusStop(i) {
  gpMarkStop(i);
  const mk = gp.stopMarkers[i];
  if (!gp.map || !mk) return;
  gp.map.setView(mk.getLatLng(), Math.max(gp.map.getZoom(), 15));
  mk.openPopup();
  gpShowMap();
}
