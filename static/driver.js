"use strict";
/* รถสาย · ใบขาย -- the driver's phone (app/route_sales.py). Plain JS for old phones (no ?. or ??), no libraries.

   The day lives on the phone first: every tap saves to localStorage at once and the whole day is sent to the server shortly after
   (and again when the signal comes back). `rev` counts the phone's saves; the server ignores a save older than what it has.
   Only today can be changed (plus an unsent yesterday, until noon); ส่งใบขาย locks the day, and the office reopens it on request.
   Screens: sign in (name, then a 4-digit PIN) -> the day with three tabs: รับน้ำแข็ง · ลูกค้า · ปิดวัน.
   No ice, no selling (owner, 16 Nov 2026): until a trip is entered on รับน้ำแข็ง the customer list says so and a tap on a shop offers
   the way there (an old debt can still be collected); a product with nothing loaded cannot be sold. ปิดวัน takes what came back
   (คืน, doc.returns) beside รับ / ขาย / ควรเหลือ; หน้าโรง's own count wins on the server when there is one.
*/
(function () {
  var TOKEN_KEY = "icebox_driver_token";
  var BOOT_KEY = "icebox_driver_boot";
  var S = { token: null, boot: null, day: null, doc: null, rev: 0, savedRev: 0, status: "open", sheetMeta: {}, tab: "customers",
            q: "", owing: false, syncing: false, syncTimer: null, failCount: 0, scrollToNext: true };

  // ------------------------------------------------------------------ small helpers
  function $(id) { return document.getElementById(id); }
  function esc(s) { return String(s == null ? "" : s).replace(/[&<>"']/g, function (c) { return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]; }); }
  function n(x) { var v = parseFloat(String(x == null ? "" : x).replace(/,/g, "")); return isFinite(v) ? v : 0; }
  function fmt(v, d) { return n(v).toLocaleString("th-TH", { minimumFractionDigits: d || 0, maximumFractionDigits: d || 0 }); }
  function money(v) { return fmt(n(v), 2); }               // money always shows 2 decimals (owner, 23 Dec 2026)
  function store(k, v) { try { if (v == null) localStorage.removeItem(k); else localStorage.setItem(k, JSON.stringify(v)); } catch (e) { /* full / blocked */ } }
  function load(k) { try { var v = localStorage.getItem(k); return v ? JSON.parse(v) : null; } catch (e) { return null; } }
  function nowHM() { var d = new Date(); return ("0" + d.getHours()).slice(-2) + ":" + ("0" + d.getMinutes()).slice(-2); }
  function hm(iso) { var d = new Date(iso); return isNaN(d) ? "" : ("0" + d.getHours()).slice(-2) + ":" + ("0" + d.getMinutes()).slice(-2); }
  var TH_DAYS = ["อาทิตย์", "จันทร์", "อังคาร", "พุธ", "พฤหัสฯ", "ศุกร์", "เสาร์"];
  var TH_MON = ["ม.ค.", "ก.พ.", "มี.ค.", "เม.ย.", "พ.ค.", "มิ.ย.", "ก.ค.", "ส.ค.", "ก.ย.", "ต.ค.", "พ.ย.", "ธ.ค."];
  function thDate(iso) { var p = iso.split("-"); var d = new Date(+p[0], +p[1] - 1, +p[2]); return "วัน" + TH_DAYS[d.getDay()] + " " + (+p[2]) + " " + TH_MON[+p[1] - 1]; }
  var toastT = null;
  function toast(msg, bad) { var t = $("toast"); t.textContent = msg; t.className = "toast" + (bad ? " bad" : ""); t.hidden = false;
    clearTimeout(toastT); toastT = setTimeout(function () { t.hidden = true; }, bad ? 4500 : 2000); }

  var ICONS = {
    truck: '<path d="M3 7h11v9H3z"/><path d="M14 10h4l3 3v3h-7"/><circle cx="7" cy="18" r="1.6"/><circle cx="17" cy="18" r="1.6"/>',
    store: '<path d="M4 9l1.6-5h12.8L20 9"/><path d="M4 9h16v1.5a2.7 2.7 0 0 1-5.3 0 2.7 2.7 0 0 1-5.4 0 2.7 2.7 0 0 1-5.3 0z"/><path d="M5.5 13v7h13v-7"/><path d="M10 20v-4h4v4"/>',
    clip: '<rect x="5" y="4" width="14" height="17" rx="2"/><path d="M9 4V3h6v1"/><path d="M9 13l2 2 4-4"/>',
    search: '<circle cx="11" cy="11" r="6"/><path d="M20 20l-4.5-4.5"/>',
    cloud: '<path d="M7 18a4 4 0 0 1-.5-8A6 6 0 0 1 18 9a4 4 0 0 1 0 9z"/><path d="M9.5 13.5l2 2 3.5-3.5"/>',
    cloudwait: '<path d="M7 18a4 4 0 0 1-.5-8A6 6 0 0 1 18 9a4 4 0 0 1 0 9z"/><path d="M12 10.5v3.5M12 16.5v.01"/>',
    lock: '<rect x="5" y="11" width="14" height="10" rx="2"/><path d="M8 11V8a4 4 0 0 1 8 0v3"/>',
    cash: '<rect x="3" y="6" width="18" height="12" rx="2"/><circle cx="12" cy="12" r="2.5"/><path d="M6.5 9.5v.01M17.5 14.5v.01"/>',
    back: '<path d="M15 5l-7 7 7 7"/>',
    plus: '<path d="M12 5v14M5 12h14"/>',
    minus: '<path d="M5 12h14"/>',
    send: '<path d="M4 12l16-8-6 16-2.5-6.5z"/><path d="M11.5 13.5L20 4"/>',
    out: '<path d="M14 8V5a2 2 0 0 0-2-2H5a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h7a2 2 0 0 0 2-2v-3"/><path d="M9 12h12m-3-3l3 3-3 3"/>',
    next: '<path d="M9 6l6 6-6 6"/>'
  };
  function ic(name, cls) { return '<svg class="i' + (cls ? " " + cls : "") + '" viewBox="0 0 24 24" aria-hidden="true">' + ICONS[name] + "</svg>"; }

  function api(method, path, body) {
    var h = { "Content-Type": "application/json" };
    if (S.token) h["X-Driver-Token"] = S.token;
    return fetch(path, { method: method, headers: h, body: body ? JSON.stringify(body) : undefined, cache: "no-store" }).then(function (r) {
      return r.json().catch(function () { return {}; }).then(function (j) {
        if (r.status === 401) { signedOut(); throw new Error("signin"); }
        if (!r.ok) { var e = new Error(j.detail || ("ผิดพลาด " + r.status)); e.status = r.status; throw e; }
        return j;
      });
    });
  }

  // ------------------------------------------------------------------ products, prices, customers, money
  function products() { return (S.boot && S.boot.products) || []; }
  function label(k) { var p = products().filter(function (x) { return x.key === k; })[0]; return p ? p.label : k; }
  function customers() {
    var list = (S.boot.customers || []).slice();
    (S.doc.new_customers || []).forEach(function (c) { list.push({ id: c.key, seq: 900 + list.length, name: c.name, phone: c.phone || "", prices: c.prices || {}, billing: "cash", fresh: true }); });
    return list;
  }
  function custById(id) { return customers().filter(function (c) { return String(c.id) === String(id); })[0]; }
  function priceOf(c, sale, k) {        // the route list's price; for a product not on the shop's list, the price the driver typed
    var p = (c && c.prices) || {};
    if (p[k] != null) return n(p[k]);
    var x = sale && sale.xp && n(sale.xp[k]);
    return x > 0 ? x : null;
  }
  function shortOf(k) { var p = products().filter(function (x) { return x.key === k; })[0]; return p && p.short ? p.short : label(k); }
  function sellable(c) {               // what this customer can be sold: the products with a price (free customers: the bag ices)
    if (c.free) return products().filter(function (p) { return ["lod", "lek", "mo"].indexOf(p.key) >= 0; });
    var pr = c.prices || {};
    return products().filter(function (p) { return pr[p.key] != null; });
  }
  function isFree(c, sale) { return !!(c.free || (sale && sale.free)); }
  function grossOf(c, sale) {
    if (isFree(c, sale)) return 0;
    if (sale && sale.office_amount != null && sale.office_amount !== "") return Math.max(n(sale.office_amount), 0);   // the office set this line's total
    var t = 0; products().forEach(function (p) { var q = n(sale && sale.q && sale.q[p.key]); if (q) t += q * (priceOf(c, sale, p.key) || 0); });
    return Math.round(t * 100) / 100;
  }
  function amountOf(c, sale) { var g = grossOf(c, sale); return Math.round((g - Math.min(Math.max(n(sale && sale.discount), 0), g)) * 100) / 100; }
  function paidOf(c, sale) {
    if (c.billing === "invoice" || isFree(c, sale)) return 0;
    var a = amountOf(c, sale);
    if (sale.pay === "credit") return 0;
    if (sale.pay === "part") return Math.min(n(sale.paid), a);
    return a;
  }
  function soldTo(id) { var s = S.doc.sales[String(id)]; return !!(s && (Object.keys(s.q || {}).some(function (k) { return n(s.q[k]); }) || n(s.old_paid))); }
  function totals() {
    var loaded = {}, sold = {}, cash = 0, credit = 0, inv = 0, old = 0, amt = 0, shops = 0, disc = 0, freeShops = 0;
    products().forEach(function (p) { loaded[p.key] = 0; sold[p.key] = 0; });
    (S.doc.loads || []).forEach(function (ld) { products().forEach(function (p) { loaded[p.key] += n(ld.q && ld.q[p.key]); }); });
    Object.keys(S.doc.sales || {}).forEach(function (id) {
      var s = S.doc.sales[id], c = custById(id); if (!c) return;
      products().forEach(function (p) { sold[p.key] += n(s.q && s.q[p.key]); });
      var a = amountOf(c, s); amt += a; disc += grossOf(c, s) - a;
      if (isFree(c, s) && Object.keys(s.q || {}).some(function (k) { return n(s.q[k]); })) freeShops += 1;
      if (c.billing === "invoice") inv += a; else { var pd = paidOf(c, s); cash += pd; credit += a - pd; }
      old += n(s.old_paid);
      if (soldTo(id)) shops += 1;
    });
    return { loaded: loaded, sold: sold, cash: cash, credit: credit, invoiced: inv, old: old, amount: amt, shops: shops, discount: disc, freeShops: freeShops };
  }
  // No ice, no selling (owner, 16 Nov 2026): nothing can be sold until the ice loaded onto the truck is entered (รับน้ำแข็ง)
  function loadedNow() {
    var l = {}; products().forEach(function (p) { l[p.key] = 0; });
    (S.doc.loads || []).forEach(function (ld) { products().forEach(function (p) { l[p.key] += n(ld.q && ld.q[p.key]); }); });
    return l;
  }
  function hasIce() { var l = loadedNow(); return products().some(function (p) { return l[p.key] > 0; }); }
  function hasRet(k) { var r = S.doc.returns; return !!(r && r[k] != null && r[k] !== ""); }
  function balanceOf(id) { return n((S.boot.balances || {})[String(id)]); }
  function nextCustomer(afterId) {          // the next shop in route order not served yet (after afterId, wrapping round)
    var list = customers(), ids = list.map(function (x) { return String(x.id); });
    var start = afterId != null ? ids.indexOf(String(afterId)) + 1 : 0;
    var rest = list.slice(start).concat(list.slice(0, start));
    return rest.filter(function (x) { return !soldTo(x.id) && String(x.id) !== String(afterId); })[0] || null;
  }
  function lastServed() {
    var best = null;
    customers().forEach(function (c) { var s = S.doc.sales[String(c.id)]; if (soldTo(c.id) && (!best || (s.t || "") >= (best.t || ""))) best = { id: c.id, t: s.t }; });
    return best ? best.id : null;
  }

  // ------------------------------------------------------------------ the day on the phone, and sending it
  function dayKey() { return "icebox_day_" + S.boot.route.id + "_" + S.day; }
  function emptyDoc() { return { loads: [], sales: {}, new_customers: [], km_end: null, cash: null, closed: false }; }
  function persist() { store(dayKey(), { doc: S.doc, rev: S.rev, savedRev: S.savedRev, status: S.status }); }
  function locked() { return S.status === "closed" || S.status === "checked" || S.boot.editable === false; }
  function changed() {
    if (locked()) return;
    S.rev += 1; persist(); paintSync();
    clearTimeout(S.syncTimer); S.syncTimer = setTimeout(sync, 700);
  }
  function sync() {
    if (S.syncing || S.savedRev >= S.rev) { paintSync(); return; }
    if (navigator.onLine === false) { paintSync(); return; }
    S.syncing = true; paintSync();
    var rev = S.rev, day = S.day;
    api("PUT", "/api/d/day", { day: day, rev: rev, doc: S.doc }).then(function (r) {
      S.syncing = false; S.failCount = 0;
      if (day !== S.day) return;
      if (r.stale && (r.rev || 0) > rev) {           // the office changed this day: its copy wins (owner, 11 Nov 2026)
        S.savedRev = r.rev; toast("ออฟฟิศแก้ใบขายนี้แล้ว — โหลดตัวเลขใหม่"); reload(true); return;
      }
      S.savedRev = Math.max(S.savedRev, r.rev || rev);
      if (r.status) S.status = r.status;
      if (r.notice) { S.doc.closed = false; persist(); toast(r.notice, true); render(); return; }     // the server kept the day open
      var map = r.id_map || {}, keys = Object.keys(map);
      if (keys.length) {                          // new customers the office now knows: swap the phone's temporary keys
        keys.forEach(function (k) { if (S.doc.sales[k]) { S.doc.sales[map[k]] = S.doc.sales[k]; delete S.doc.sales[k]; } });
        S.doc.new_customers = (S.doc.new_customers || []).filter(function (c) { return !map[c.key]; });
        persist(); reload(false);
        return;
      }
      persist(); paintSync();
      if (S.savedRev < S.rev) sync();
    }).catch(function (e) {
      S.syncing = false;
      if (e.message === "signin") return;
      if (e.status === 422) { toast(e.message, true); reload(true); return; }      // locked on the server: take the server's copy
      S.failCount += 1; paintSync();
      clearTimeout(S.syncTimer); S.syncTimer = setTimeout(sync, Math.min(60000, 3000 * S.failCount));
    });
  }
  window.addEventListener("online", function () { sync(); });
  setInterval(function () { if (S.boot && S.savedRev < S.rev) sync(); }, 30000);

  function paintSync() {
    var el = $("sync"); if (!el) return;
    if (locked()) { el.className = "sync lock"; el.innerHTML = ic("lock", "s") + "ส่งแล้ว"; return; }
    if (S.savedRev >= S.rev) { el.className = "sync"; el.innerHTML = ic("cloud", "s") + "บันทึกแล้ว"; return; }
    if (navigator.onLine === false || S.failCount) { el.className = "sync off"; el.innerHTML = ic("cloudwait", "s") + "รอสัญญาณ"; return; }
    el.className = "sync wait"; el.innerHTML = ic("cloudwait", "s") + "กำลังส่ง";
  }

  function openDay(boot) {
    S.boot = boot; S.day = boot.day;
    var local = load(dayKey()), server = boot.sheet || null;
    S.sheetMeta = server || {};
    if (server && server.status !== "open") local = null;            // sent (locked) on the server: its copy wins
    if (!server && local && local.savedRev > 0) local = null;        // reached the server once and is gone now: the office deleted it
    if (local && (!server || local.rev > server.rev)) { S.doc = local.doc; S.rev = local.rev; S.savedRev = server ? server.rev : (local.savedRev || 0); S.status = local.doc && local.doc.closed ? "closed" : "open"; }
    else if (server) { S.doc = server.doc || emptyDoc(); S.rev = server.rev; S.savedRev = server.rev; S.status = server.status; }
    else { S.doc = emptyDoc(); S.rev = 0; S.savedRev = 0; S.status = "open"; }
    if (!S.doc.sales) S.doc.sales = {};
    if (!S.doc.loads) S.doc.loads = [];
    S.scrollToNext = true;
    persist(); render();
    if (S.savedRev < S.rev) sync();
  }
  function reload(discardLocal, day) {
    var d = day || S.day;
    if (discardLocal && S.boot) store("icebox_day_" + S.boot.route.id + "_" + d, null);
    return api("GET", "/api/d/me" + (d && S.boot && d !== S.boot.today ? "?day=" + d : "")).then(function (b) { store(BOOT_KEY, b); openDay(b); })
      .catch(function (e) { if (e.message !== "signin") toast("ไม่มีสัญญาณ ลองใหม่อีกครั้ง", true); });
  }

  // ------------------------------------------------------------------ sign in
  function signedOut() { S.token = null; store(TOKEN_KEY, null); showSignIn(); }
  function showSignIn() {
    closeSheet();
    $("app").innerHTML = '<div class="signin"><h1>ใบขายรถสาย</h1><p>เลือกชื่อของคุณ</p><div class="names" id="names"><div class="empty">กำลังโหลด…</div></div></div>';
    api("GET", "/api/d/drivers").then(function (r) {
      var list = r.drivers || [];
      $("names").innerHTML = list.length ? list.map(function (d) {
        return '<button class="name-btn" data-id="' + d.id + '" data-name="' + esc(d.name) + '"><b>' + esc(d.truck_no) + "</b><span>" + esc(d.name) + "<small>" + esc(d.route) + "</small></span></button>";
      }).join("") : '<div class="empty">ยังไม่มีชื่อ — ให้ออฟฟิศตั้งรหัสก่อน</div>';
    }).catch(function () { $("names").innerHTML = '<div class="empty">ต้องต่ออินเทอร์เน็ตตอนเข้าครั้งแรก</div>'; });
    $("names").onclick = function (e) { var b = e.target.closest(".name-btn"); if (b) showPin(+b.getAttribute("data-id"), b.getAttribute("data-name")); };
  }
  function showPin(id, name) {
    var pin = "";
    $("app").innerHTML = '<div class="signin"><h1>' + esc(name) + '</h1><p>ใส่รหัส 4 หลัก</p><div class="pin"><div class="dots" id="dots"><i></i><i></i><i></i><i></i></div>' +
      '<div class="err" id="perr"></div><div class="pad" id="pad">' + [1, 2, 3, 4, 5, 6, 7, 8, 9].map(function (k) { return '<button data-k="' + k + '">' + k + "</button>"; }).join("") +
      '<button data-k="back" aria-label="กลับ">' + ic("back") + '</button><button data-k="0">0</button><button data-k="del" aria-label="ลบ">⌫</button></div></div></div>';
    function paint() { var dots = $("dots").children; for (var i = 0; i < 4; i++) dots[i].className = i < pin.length ? "on" : ""; }
    $("pad").onclick = function (e) {
      var b = e.target.closest("button"); if (!b) return;
      var k = b.getAttribute("data-k");
      if (k === "back") { showSignIn(); return; }
      if (k === "del") { pin = pin.slice(0, -1); paint(); return; }
      if (pin.length >= 4) return;
      pin += k; paint();
      if (pin.length === 4) {
        $("perr").textContent = "กำลังตรวจ…";
        api("POST", "/api/d/login", { driver_id: id, pin: pin }).then(function (r) { S.token = r.token; store(TOKEN_KEY, r.token); start(); })
          .catch(function (err) { pin = ""; paint(); $("perr").textContent = err.message === "Failed to fetch" ? "ไม่มีสัญญาณ ลองใหม่" : err.message; });
      }
    };
  }

  // ------------------------------------------------------------------ the day screen
  function render() {
    var b = S.boot;
    $("app").innerHTML =
      '<div class="top"><div class="top-row"><div class="who"><div class="route">สาย ' + esc(b.route.truck_no) + " · " + esc(b.route.name) + " · " + esc(b.driver.name) + "</div>" +
      '<div class="date">' + thDate(S.day) + (S.day !== b.today ? " (เมื่อวาน)" : "") + '</div></div><div class="sync" id="sync"></div></div>' +
      '<div class="cards"><div class="mini"><div class="k">บนรถ</div><div class="v" id="onTruck"></div></div><div class="mini"><div class="k">เงินสด</div><div class="v cash" id="cashNow"></div></div></div>' +
      '<div class="prog"><i id="progBar"></i></div><div class="prog-t" id="progT"></div></div>' +
      '<main id="main"></main>' +
      '<nav class="tabs"><button data-tab="loads" class="' + (S.tab === "loads" ? "on" : "") + '">' + ic("truck", "l") + "รับน้ำแข็ง</button>" +
      '<button data-tab="customers" class="' + (S.tab === "customers" ? "on" : "") + '">' + ic("store", "l") + "ลูกค้า</button>" +
      '<button data-tab="close" class="' + (S.tab === "close" ? "on" : "") + '">' + ic("clip", "l") + "ปิดวัน</button></nav>";
    $("app").querySelector(".tabs").onclick = function (e) { var t = e.target.closest("button"); if (!t) return; S.tab = t.getAttribute("data-tab"); S.scrollToNext = true; render(); window.scrollTo(0, 0); };
    paintTop(); paintSync();
    if (S.tab === "loads") renderLoads(); else if (S.tab === "close") renderClose(); else renderCustomers();
  }
  function paintTop() {
    var t = totals(), parts = [];
    products().forEach(function (p) {
      var left = t.loaded[p.key] - t.sold[p.key];
      if (t.loaded[p.key] || t.sold[p.key]) parts.push(esc(shortOf(p.key)) + " " + (left < 0 ? '<span class="neg">' + fmt(left) + "</span>" : fmt(left)));
    });
    $("onTruck").innerHTML = parts.length ? parts.join(" · ") : '<span class="' + (locked() ? "none" : "none warn") + '">ยังไม่ได้รับ' + (locked() ? "" : " — แตะเพื่อใส่") + "</span>";
    var card = $("onTruck").parentNode, go = parts.length || locked() ? null : function () { goLoads(null); };
    card.onclick = go;                              // empty: a tap goes to รับน้ำแข็ง, so it is a button while it does
    card.onkeydown = go ? function (e) { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); go(); } } : null;
    if (go) { card.setAttribute("role", "button"); card.setAttribute("tabindex", "0"); card.style.cursor = "pointer"; }
    else { card.removeAttribute("role"); card.removeAttribute("tabindex"); card.style.cursor = ""; }
    $("cashNow").textContent = "฿" + money(t.cash + t.old);
    var all = customers().length || 1;
    $("progBar").style.width = Math.min(100, Math.round(100 * t.shops / all)) + "%";
    $("progT").textContent = "ไปแล้ว " + t.shops + " จาก " + customers().length + " ร้าน";
  }
  function banners() {
    var b = S.boot, h = "";
    if (locked()) {
      var when = S.sheetMeta.closed_at ? " " + hm(S.sheetMeta.closed_at) : "";
      var asked = S.sheetMeta.reopen_requested_at;
      h += '<div class="banner lock">' + ic("lock") + '<div class="t"><b>' + (S.status === "checked" ? "ออฟฟิศตรวจแล้ว" : "ส่งใบขายแล้ว" + when) + "</b><small>ล็อกแล้ว ดูได้อย่างเดียว</small></div>" +
        (S.status === "closed" ? '<button class="bb" id="askOpen">' + (asked ? "ขอแล้ว ✓" : "ขอแก้") + "</button>" : "") + "</div>";
    } else if (S.day !== b.today) {
      h += '<div class="banner warn"><div class="t"><b>กำลังแก้ใบขายเมื่อวาน</b><small>ส่งก่อนเที่ยง หลังจากนั้นจะล็อก</small></div><button class="bb" id="goToday">ไปวันนี้</button></div>';
    } else if (b.pending_yesterday) {
      h += '<div class="banner warn"><div class="t"><b>ใบขายเมื่อวานยังไม่ได้ส่ง</b><small>ส่งได้ถึงเที่ยงวันนี้</small></div><button class="bb" id="goYesterday">เปิด</button></div>';
    }
    return h;
  }
  function wireBanners() {
    if ($("askOpen")) $("askOpen").onclick = function () {
      if (S.sheetMeta.reopen_requested_at) { toast("ขอไปแล้ว รอออฟฟิศเปิดให้"); return; }
      api("POST", "/api/d/reopen-request", { day: S.day }).then(function (r) { S.sheetMeta.reopen_requested_at = r.reopen_requested_at; toast("ส่งคำขอแล้ว รอออฟฟิศ"); render(); })
        .catch(function (e) { if (e.message !== "signin") toast(e.message === "Failed to fetch" ? "ไม่มีสัญญาณ" : e.message, true); });
    };
    if ($("goToday")) $("goToday").onclick = function () { reload(false, S.boot.today); };
    if ($("goYesterday")) $("goYesterday").onclick = function () { reload(false, S.boot.pending_yesterday); };
  }

  // ---- customers
  function renderCustomers() {
    var m = $("main"), owing = Object.keys(S.boot.balances || {}).filter(function (k) { return n(S.boot.balances[k]) > 0; }).length;
    m.innerHTML = banners() + (locked() || hasIce() ? "" : noIceBox(true)) + '<div class="tools"><label class="search">' + ic("search", "s") + '<input id="q" type="search" placeholder="ค้นหาร้าน หรือเลขที่" value="' + esc(S.q) + '" autocomplete="off"></label>' +
      (owing ? '<button class="filter' + (S.owing ? " on" : "") + '" id="owing">ค้าง ' + owing + "</button>" : "") + "</div>" +
      '<div class="list" id="list"></div>' + (locked() ? "" : '<button class="add" id="addc">' + ic("plus", "s") + "เพิ่มลูกค้าเอง (ร้านที่ไม่มีในรายชื่อ)</button>");
    $("q").oninput = function () { S.q = this.value; paintList(); };
    if ($("owing")) $("owing").onclick = function () { S.owing = !S.owing; renderCustomers(); };
    $("list").onclick = function (e) { var r = e.target.closest(".cust"); if (r) openSale(r.getAttribute("data-id")); };
    if ($("addc")) $("addc").onclick = function () { if (hasIce()) openNewCustomer(); else openNoIce(null); };
    if ($("goload")) $("goload").onclick = function () { goLoads(null); };
    wireBanners(); paintList();
  }
  // the card on top of the customer list while nothing is loaded; also the body of the sheet a customer tap opens
  function noIceBox(withButton) {
    var o = S.boot.order_today, bal = S.boot.balances || {};
    var owing = Object.keys(bal).some(function (k) { return n(bal[k]) > 0; });
    return '<div class="box noice"><div class="noice-t">' + ic("truck", "l") + "<div><b>ยังไม่ได้ใส่น้ำแข็งที่รับขึ้นรถ — ใส่ก่อนจึงจะขายได้</b>" +
      "<small>บนรถยังไม่มีน้ำแข็งให้ขาย" + (o && orderText(o) ? " · สั่งไว้ " + esc(orderText(o)) : "") + "</small></div></div>" +
      (withButton ? '<button class="btn primary big" id="goload">' + ic("truck", "s") + "ใส่น้ำแข็งที่รับ</button>" +
        (owing ? '<p class="note">เก็บเงินค้างเก่าได้ตามปกติ — แตะชื่อร้าน</p>' : "") : "") + "</div>";
  }
  // a customer tapped while nothing is loaded: say why it cannot be sold, offer the way to รับน้ำแข็ง (and an old debt, which needs no ice)
  function openNoIce(id) {
    var c = id != null ? custById(id) : null;
    var bal = c ? balanceOf(c.id) : 0;
    var other = c && !c.free && !c.fresh && c.billing !== "invoice" && bal > 0 ? "เก็บเงินค้างเก่า ฿" + money(bal) : c && soldTo(c.id) ? "ดูรายการร้านนี้" : "";
    openSheet('<div class="sheet-head"><button class="back" id="sx" aria-label="กลับ">' + ic("back", "l") + "</button><h2>" +
      (c ? (c.fresh ? "" : c.seq + ". ") + esc(c.name) : "ยังขายไม่ได้") + "</h2></div>" +
      '<div class="sheet-body">' + noIceBox(false) + '<div class="box"><h3>ทำอย่างไร</h3><ol class="howto">' +
      "<li>กด <b>ใส่น้ำแข็งที่รับ</b></li><li>ใส่จำนวนที่รับขึ้นรถแต่ละอย่าง แล้วกด <b>บันทึก</b></li><li>" + (c ? "กลับมาขายร้านนี้ได้เลย" : "ขายได้ตามปกติ") + "</li></ol>" +
      (other && bal > 0 ? '<p class="note">ร้านนี้ค้าง ฿' + money(bal) + " — เก็บเงินค้างได้เลย ไม่ต้องมีน้ำแข็ง</p>" : "") + "</div></div>" +
      '<div class="actions' + (other ? "" : " one") + '">' + (other ? '<button class="btn" id="niother">' + esc(other) + "</button>" : "") +
      '<button class="btn primary" id="nigo">' + ic("truck", "s") + "ใส่น้ำแข็งที่รับ</button></div>");
    $("sx").onclick = closeSheet;
    if ($("niother")) $("niother").onclick = function () { openSale(c.id, true); };
    $("nigo").onclick = function () { goLoads(c ? c.id : null); };
  }
  // straight to a new trip on รับน้ำแข็ง (filled from today's order, if any: the driver checks it and saves); once saved, back to selling
  function goLoads(thenId) {
    closeSheet(); S.tab = "loads"; render(); window.scrollTo(0, 0);
    if (locked()) return;
    openLoad(-1, function () {
      S.tab = "customers"; S.scrollToNext = true; render(); window.scrollTo(0, 0);
      toast("รับน้ำแข็งแล้ว ✓ ขายได้เลย");
      if (thenId != null && custById(thenId)) openSale(thenId);
    });
  }
  function paintList() {
    var q = S.q.trim().toLowerCase();
    var nx = locked() ? null : nextCustomer(lastServed());
    var rows = customers().filter(function (c) {
      if (S.owing && !(balanceOf(c.id) > 0)) return false;
      return !q || (c.name + " " + c.seq + " " + (c.bins || "")).toLowerCase().indexOf(q) >= 0;   // bins still searchable
    });
    $("list").innerHTML = rows.length ? rows.map(function (c) {
      var s = S.doc.sales[String(c.id)], sold = soldTo(c.id), isNext = nx && String(nx.id) === String(c.id);
      var meta = [];
      if (isNext) meta.push('<span class="chip next">ร้านถัดไป</span>');
      if (c.billing === "invoice") meta.push('<span class="chip">วางบิล</span>');
      if (c.fresh) meta.push('<span class="chip warn">เพิ่มเอง · เงินสด</span>');
      var bal = balanceOf(c.id); if (bal > 0) meta.push('<span class="chip warn">ค้าง ฿' + money(bal) + "</span>");
      if (c.free) meta.push('<span class="chip">ฟรี</span>');
      var right;
      if (sold) {
        var what = products().filter(function (p) { return n(s.q && s.q[p.key]); }).map(function (p) { return p.label + " " + fmt(s.q[p.key]); });
        if (n(s.old_paid)) what.push("เก่า ฿" + money(s.old_paid));
        right = '<span class="right"><b>฿' + money(amountOf(c, s) + n(s.old_paid)) + "</b>" + esc(what.join(" · ")) + (s.pay === "credit" ? " · ค้าง" : "") + "</span>";
      } else {
        var pr = c.prices || {}, first = ["lod", "lek", "mo", "pack", "zong", "kak"].filter(function (k) { return pr[k] != null; })[0];
        right = '<span class="right">' + (c.free ? "" : first ? money(pr[first]) + "฿" + (first === "pack" || first === "zong" || first === "kak" ? "<br>" + esc(label(first)) : "") : "") + "</span>";
      }
      return '<button class="cust' + (sold ? " done" : "") + (isNext ? " next" : "") + '" data-id="' + esc(c.id) + '"><span class="no">' + (sold ? "✓" : c.fresh ? "+" : c.seq) +
        '</span><span class="mid"><span class="nm">' + esc(c.name) + '</span><span class="meta">' + meta.join(" ") + "</span></span>" + right + "</button>";
    }).join("") : '<div class="empty">' + (S.owing ? "ไม่มีร้านค้าง" : "ไม่พบ") + "</div>";
    if (nx && !q && !S.owing && S.scrollToNext && lastServed() != null) {
      S.scrollToNext = false;
      var el = document.querySelector('.cust[data-id="' + nx.id + '"]');
      if (el) el.scrollIntoView({ block: "center" });
    }
  }

  // ---- one customer's sale (full-screen sheet)
  function openSheet(html) { var sh = $("sheet"); sh.innerHTML = html; sh.hidden = false; sh.scrollTop = 0; document.body.style.overflow = "hidden"; }
  function closeSheet() { var sh = $("sheet"); if (!sh) return; sh.hidden = true; sh.innerHTML = ""; document.body.style.overflow = ""; }
  // max: the most it may hold (a product sold before anything of it was loaded: it may only come down) -> no + and typing capped
  function stepper(id, val, ro, max) {
    var dis = ro ? " disabled" : "", capped = max != null && !ro;
    return '<div class="step"><button data-step="' + id + '" data-d="-1" aria-label="ลด"' + dis + ">" + ic("minus") + '</button><input class="num" id="' + id +
      '" inputmode="numeric" pattern="[0-9]*" value="' + (val ? val : "") + '" placeholder="0"' + dis + (capped ? ' data-max="' + max + '"' : "") +
      '><button data-step="' + id + '" data-d="1" aria-label="เพิ่ม"' + (ro || capped ? " disabled" : "") + ">" + ic("plus") + "</button></div>";
  }
  function capInput(inp) {
    var mx = inp.getAttribute("data-max");
    if (mx != null && n(inp.value) > n(mx)) { inp.value = n(mx) || ""; return true; }
    return false;
  }
  function bindSteppers(root, onChange) {
    root.addEventListener("click", function (e) {
      var b = e.target.closest("button[data-step]"); if (!b) return;
      var inp = $(b.getAttribute("data-step")); var v = Math.max(0, n(inp.value) + n(b.getAttribute("data-d")));
      inp.value = v || ""; capInput(inp); onChange();
    });
    root.addEventListener("input", function (e) {
      if (!e.target.classList.contains("num")) return;
      if (capInput(e.target)) toast("ยังไม่ได้รับ — เพิ่มไม่ได้ แก้ที่ รับน้ำแข็ง", true);
      onChange();
    });
    root.addEventListener("focusin", function (e) { if (e.target.classList.contains("num")) setTimeout(function () { try { e.target.select(); } catch (x) {} }, 0); });
  }

  function openSale(id, force) {
    var c = custById(id); if (!c) return;
    if (!force && !locked() && !hasIce()) { openNoIce(id); return; }     // nothing on the truck: say so instead of opening the sale
    var s = JSON.parse(JSON.stringify(S.doc.sales[String(id)] || { q: {}, pay: "cash" }));
    if (!s.q) s.q = {};
    if (!s.pay) s.pay = "cash";
    var ro = locked(), showExtra = !!(n(s.discount) || s.free), pickOther = false;
    var added = Object.keys(s.q).filter(function (k) { return n(s.q[k]); }).concat(Object.keys(s.xp || {}));
    // what is on the truck for this shop: loaded minus what the other shops took (this shop's own line not counted)
    var tt = totals(), avail = {}, noLoad = {};
    // nothing of it loaded: cannot be sold. Already on the line (sold before รับน้ำแข็ง was filled in): it may come down, never go up
    var cap = {};
    products().forEach(function (p) {
      avail[p.key] = tt.loaded[p.key] - tt.sold[p.key] + n(s.q[p.key]); noLoad[p.key] = !(tt.loaded[p.key] > 0);
      if (noLoad[p.key] && n(s.q[p.key])) cap[p.key] = n(s.q[p.key]);
    });
    function blocked(k) { return noLoad[k] && cap[k] == null; }
    function qStep(k) { return stepper("q_" + k, n(s.q[k]), ro || blocked(k), noLoad[k] ? cap[k] : null); }
    function onTruckHint(k) {
      if (ro) return "";
      if (noLoad[k]) return '<div class="pp nold" id="av_' + k + '">ยังไม่ได้รับ ' + esc(label(k)) + (cap[k] != null ? " — แก้ที่ รับน้ำแข็ง" : "") + "</div>";
      var left = avail[k] - n(s.q[k]);
      return '<div class="pp av' + (left < 0 ? " over" : "") + '" id="av_' + k + '">' + (left < 0 ? "เกินที่รับ " + fmt(-left) : "บนรถเหลือ " + fmt(left)) + "</div>";
    }
    function paintHints() {
      products().forEach(function (p) {
        var el = $("av_" + p.key); if (!el || noLoad[p.key]) return;
        var left = avail[p.key] - n(s.q[p.key]);
        el.className = "pp av" + (left < 0 ? " over" : ""); el.textContent = left < 0 ? "เกินที่รับ " + fmt(-left) : "บนรถเหลือ " + fmt(left);
      });
    }
    function draw() {
      var list = sellable(c), listed = list.map(function (p) { return p.key; });
      // products not on this shop's list (owner, 12 Nov 2026): the driver adds one and types its price; the office sees it
      var others = c.free ? [] : products().filter(function (p) { return listed.indexOf(p.key) < 0; });
      var shown = others.filter(function (p) { return added.indexOf(p.key) >= 0; });
      var left = others.filter(function (p) { return added.indexOf(p.key) < 0; });
      var bal = balanceOf(c.id), invoice = c.billing === "invoice", dis = ro ? " disabled" : "";
      var html = '<div class="sheet-head"><button class="back" id="sx" aria-label="กลับ">' + ic("back", "l") + "</button><h2>" + (c.fresh ? "" : c.seq + ". ") + esc(c.name) + "<small>" + esc(c.bins || "") + "</small></h2></div>" +
        '<div class="sheet-body" id="sb">';
      if (ro) html += '<div class="banner lock">' + ic("lock") + '<div class="t"><b>ล็อกแล้ว</b><small>ดูได้อย่างเดียว</small></div></div>';
      if (invoice) html += '<div class="banner warn"><div class="t"><b>วางบิล</b><small>ให้ลูกค้าเซ็นบิล ไม่ต้องเก็บเงิน</small></div></div>';
      if (c.free) html += '<div class="banner ok"><div class="t"><b>ลูกค้าฟรี</b><small>ไม่คิดเงิน · ใส่แค่จำนวน</small></div></div>';
      html += '<div class="box"><h3>ขายวันนี้</h3>' + (list.length ? list.map(function (p) {
        var price = priceOf(c, s, p.key);
        return '<div class="prow' + (blocked(p.key) ? " off" : "") + '"><div><div class="pl">' + esc(p.label) + '</div><div class="pp">' + (isFree(c, s) ? "ฟรี" : "฿" + money(price) + " / หน่วย") + "</div>" +
          onTruckHint(p.key) + "</div>" + qStep(p.key) + "</div>";
      }).join("") : shown.length ? "" : '<p class="note">ร้านนี้ยังไม่มีราคา — กด “+ สินค้าอื่น” หรือติดต่อออฟฟิศ</p>');
      html += shown.map(function (p) {
        var xp = s.xp && n(s.xp[p.key]);
        return '<div class="prow xrow' + (blocked(p.key) ? " off" : "") + '"><div><div class="pl">' + esc(p.label) + ' <span class="chip warn">นอกรายการ</span></div>' +
          '<div class="pp xpp">฿<input class="num xpin" id="xp_' + p.key + '" inputmode="decimal" value="' + (xp || "") + '" placeholder="' + (invoice ? "ราคา" : "ใส่ราคา") + '"' + dis + "></div>" +
          onTruckHint(p.key) + "</div>" + qStep(p.key) + "</div>";
      }).join("");
      if (!ro && left.length) {
        html += pickOther
          ? '<div class="xpick"><p class="note">ขายอะไรเพิ่ม (ไม่มีในรายการของร้านนี้)</p><div class="quick">' +
            left.map(function (p) { return '<button data-addp="' + p.key + '"' + (noLoad[p.key] ? " disabled" : "") + ">" + esc(p.label) + (noLoad[p.key] ? "<small>ยังไม่ได้รับ</small>" : "") + "</button>"; }).join("") + "</div></div>"
          : '<button class="more" id="addp">+ สินค้าอื่น</button>';
      }
      if (shown.length) html += '<p class="note">สินค้านอกรายการ: ' + (invoice ? "ใส่ราคาถ้ารู้ ถ้าไม่รู้ ออฟฟิศใส่ให้" : "ใส่ราคาที่เก็บจริง") + " · ออฟฟิศจะเห็นทุกครั้ง</p>";
      html += '<div class="total"><span>รวม</span><b id="amt">' + (isFree(c, s) ? "ฟรี" : "฿" + money(amountOf(c, s))) + "</b></div>";
      if (!ro && S.doc.sales[String(c.id)]) html += '<button class="clear-link" id="sclear">ล้างรายการร้านนี้</button>';
      if (!c.free && !ro) {
        if (!showExtra) html += '<button class="more" id="extra">+ ส่วนลด / แจกฟรี</button>';
        else html += '<div class="box" style="background:var(--soft)"><h3>ส่วนลด / แจกฟรี (เฉพาะที่ได้รับอนุญาต)</h3>' +
          '<div class="line"><span class="lbl">ส่วนลด (บาท)</span><input class="num wide" id="disc" inputmode="decimal" value="' + (n(s.discount) || "") + '" placeholder="0"></div>' +
          '<div class="seg" style="grid-template-columns:1fr 1fr"><button data-free="0" class="' + (s.free ? "" : "on") + '">คิดเงิน</button><button data-free="1" class="' + (s.free ? "on" : "") + '">แจกฟรีครั้งนี้</button></div>' +
          '<h3 style="margin-top:4px">เพราะอะไร</h3><div class="seg" style="grid-template-columns:1fr 1fr">' +
          '<button data-reason="factory" class="' + (s.reason === "factory" ? "on" : "") + '">น้ำแข็งเสีย / แตก (โรงงาน)</button>' +
          '<button data-reason="other" class="' + (s.reason === "other" ? "on" : "") + '">อื่น ๆ</button></div>' +
          '<p class="note">' + (s.reason === "factory" ? "ความผิดโรงงาน — ไม่หักค่าคอมของคุณ" : s.reason === "other" ? "นับเป็นยอดขายที่ลดลง" : "เลือกเหตุผลก่อนบันทึก") + " · ออฟฟิศจะเห็นและตรวจทุกครั้ง</p></div>";
      }
      if (c.fresh && !isFree(c, s)) html += '<p class="note">ร้านที่เพิ่มเอง — เก็บเงินสดเท่านั้น</p>';
      else if (!invoice && !isFree(c, s)) {
        html += '<div class="seg" id="pay"><button data-pay="cash" class="' + (s.pay === "cash" ? "on" : "") + '"' + dis + '>จ่ายสด</button><button data-pay="credit" class="' + (s.pay === "credit" ? "on credit" : "") + '"' + dis +
          '>ค้าง</button><button data-pay="part" class="' + (s.pay === "part" ? "on" : "") + '"' + dis + ">จ่ายบางส่วน</button></div>";
        if (s.pay === "part") html += '<div class="line"><span class="lbl">รับเงินมา</span><input class="num wide" id="paid" inputmode="decimal" value="' + (s.paid ? s.paid : "") + '" placeholder="0"' + dis + "></div>";
      }
      html += "</div>";
      if (!invoice && !c.free && (bal > 0 || n(s.old_paid))) {     // only when there is ยอดค้าง (owner: confusing otherwise)
        html += '<div class="box debt"><h3>' + ic("cash", "s") + "เก็บเงินค่าน้ำแข็งวันก่อน (จ่ายเก่า)</h3>" +
          (bal > 0 ? '<p class="note" style="color:var(--warn)">ค้างในระบบ ฿' + money(bal) + "</p>" : '<p class="note">ลูกค้าจ่ายค่าน้ำแข็งที่ค้างไว้ ใส่ตรงนี้ ไม่ต้องขายวันนี้ก็ได้</p>') +
          (ro || !(bal > 0) ? "" : '<div class="quick"><button id="payall">ทั้งหมด ฿' + money(bal) + "</button></div>") +
          '<div class="line"><span class="lbl">รับมา</span><input class="num wide" id="oldp" inputmode="decimal" value="' + (s.old_paid ? s.old_paid : "") + '" placeholder="0"' + dis + "></div></div>";
      }
      html += "</div>";
      html += ro ? '<div class="actions one"><button class="btn" id="sclose">' + ic("back", "s") + "กลับ</button></div>"
        : '<div class="actions"><button class="btn" id="sback">' + ic("back", "s") + 'ย้อนกลับ</button><button class="btn primary" id="ssave">บันทึก · ร้านถัดไป' + ic("next", "s") + "</button></div>";
      openSheet(html);
      $("sx").onclick = closeSheet;
      if (ro) { $("sclose").onclick = closeSheet; return; }
      if ($("extra")) $("extra").onclick = function () { readInputs(); showExtra = true; draw(); };
      if ($("addp")) $("addp").onclick = function () { readInputs(); pickOther = true; draw(); };
      bindSteppers($("sb"), function () { readInputs(); paintHints(); $("amt").textContent = isFree(c, s) ? "ฟรี" : "฿" + money(amountOf(c, s)); });
      $("sb").addEventListener("click", function (e) {
        var pay = e.target.closest("button[data-pay]");
        if (pay) { readInputs(); s.pay = pay.getAttribute("data-pay"); draw(); return; }
        var fr = e.target.closest("button[data-free]");
        if (fr) { readInputs(); if (fr.getAttribute("data-free") === "1") s.free = true; else delete s.free; draw(); return; }
        var ap = e.target.closest("button[data-addp]");
        if (ap) {
          readInputs(); added.push(ap.getAttribute("data-addp")); pickOther = false; draw();
          var inp = $("xp_" + ap.getAttribute("data-addp")); if (inp && !inp.value && c.billing !== "invoice") inp.focus();
          return;
        }
        var rs = e.target.closest("button[data-reason]");
        if (rs) { readInputs(); s.reason = rs.getAttribute("data-reason"); draw(); }
      });
      if ($("payall")) $("payall").onclick = function () { $("oldp").value = balanceOf(c.id); };
      $("sback").onclick = closeSheet;                // back to the customer list (nothing saved)
      if ($("sclear")) $("sclear").onclick = function () {
        if (!window.confirm("ล้างรายการของร้านนี้ทั้งหมด?")) return;
        delete S.doc.sales[String(c.id)]; changed(); closeSheet(); afterSale();
      };
      $("ssave").onclick = function () { readInputs(); save(); };
    }
    function readInputs() {
      products().forEach(function (p) { var el = $("q_" + p.key); if (el) { var v = n(el.value); if (v) s.q[p.key] = v; else delete s.q[p.key]; } });
      if ($("paid")) s.paid = n($("paid").value);
      if ($("oldp")) s.old_paid = n($("oldp").value);
      if ($("disc")) { var dv = n($("disc").value); if (dv) s.discount = dv; else delete s.discount; }
      products().forEach(function (p) {
        var el = $("xp_" + p.key); if (!el) return;
        var v = n(el.value); s.xp = s.xp || {};
        if (v > 0) s.xp[p.key] = v; else delete s.xp[p.key];
      });
      if (s.xp && !Object.keys(s.xp).length) delete s.xp;
    }
    function save() {
      var any = Object.keys(s.q).some(function (k) { return n(s.q[k]); }) || n(s.old_paid);
      if (!c.free && (s.free || n(s.discount)) && !s.reason) { toast("เลือกเหตุผลของส่วนลด / แจกฟรี", true); return; }
      var noPrice = c.billing === "invoice" || isFree(c, s) ? [] : Object.keys(s.q).filter(function (k) { return n(s.q[k]) && priceOf(c, s, k) == null; });
      if (noPrice.length) { toast("ใส่ราคาของ " + noPrice.map(label).join(" ") + " ก่อนบันทึก", true); return; }
      if (s.xp) { Object.keys(s.xp).forEach(function (k) { if (!n(s.q[k])) delete s.xp[k]; }); if (!Object.keys(s.xp).length) delete s.xp; }
      if (!s.free && !n(s.discount)) delete s.reason;
      if (any) { delete s.price; s.t = s.t || nowHM(); s.paid = paidOf(c, s); S.doc.sales[String(c.id)] = s; } else delete S.doc.sales[String(c.id)];
      changed(); afterSale();
      if (!hasIce()) { closeSheet(); toast("บันทึกแล้ว ✓"); return; }     // an old debt taken with nothing loaded: back to the list
      var nx = nextCustomer(c.id);                  // straight to the next shop on the route
      if (nx) { openSale(nx.id); toast("บันทึกแล้ว ✓"); }
      else { closeSheet(); toast("ครบทุกร้านแล้ว ✓"); }
    }
    draw();
  }
  function afterSale() { paintTop(); if (S.tab === "customers") { S.scrollToNext = true; paintList(); } }

  // A shop not on the route list (owner, 10 Nov 2026: only the office adds customers). It stays on today's sheet only, cash only,
  // and the office is told; the office adds it to the list if it becomes a regular.
  function openNewCustomer() {
    var pr = [["lod", "ใหญ่"], ["lek", "เล็ก"], ["mo", "บด"]];
    openSheet('<div class="sheet-head"><button class="back" id="sx" aria-label="กลับ">' + ic("back", "l") + '</button><h2>เพิ่มลูกค้าเอง</h2></div><div class="sheet-body"><div class="box">' +
      '<p class="note">สำหรับร้านที่ไม่มีในรายชื่อ — ขายเงินสดเท่านั้น ออฟฟิศจะได้รับแจ้งและเพิ่มเข้ารายชื่อให้ถ้าเป็นลูกค้าประจำ</p>' +
      '<label class="lbl" for="ncn">ชื่อร้าน</label><input class="txt" id="ncn" autocomplete="off">' +
      '<label class="lbl" for="nct">เบอร์โทรร้าน (ถ้ามี)</label><input class="txt" id="nct" inputmode="tel" autocomplete="off">' +
      '<p class="lbl">ราคาต่อหน่วย (บาท) — ใส่เฉพาะที่ขาย</p>' + pr.map(function (x) {
        return '<div class="prow"><div><div class="pl">' + x[1] + '</div></div><input class="num" id="ncp_' + x[0] + '" inputmode="decimal" placeholder="0"></div>';
      }).join("") + "</div></div>" +
      '<div class="actions one"><button class="btn primary" id="ncs">' + ic("plus", "s") + "เพิ่มแล้วขาย</button></div>");
    $("sx").onclick = closeSheet;
    $("ncs").onclick = function () {
      var name = $("ncn").value.trim(), prices = {};
      pr.forEach(function (x) { var v = n($("ncp_" + x[0]).value); if (v > 0) prices[x[0]] = v; });
      if (!name) { toast("ใส่ชื่อร้าน", true); return; }
      if (!Object.keys(prices).length) { toast("ใส่ราคาอย่างน้อย 1 อย่าง", true); return; }
      var key = "new:" + Date.now();
      S.doc.new_customers = (S.doc.new_customers || []).concat([{ key: key, name: name, phone: $("nct").value.trim(), prices: prices }]);
      changed(); closeSheet(); openSale(key);
    };
  }

  // ---- loads
  // ---- tomorrow's ice (owner, 11 Nov 2026): order it today; the next day's sheet offers it as เที่ยว 1
  function dmy(iso) { var a = String(iso || "").split("-"); return a.length === 3 ? a[2] + "/" + a[1] + "/" + a[0] : ""; }
  function orderText(o) {
    var q = (o && o.q) || {};
    return products().filter(function (p) { return n(q[p.key]); }).map(function (p) { return p.label + " " + fmt(q[p.key]); }).join(" · ");
  }
  function orderCards(withToday) {
    var b = S.boot || {}, html = "";
    if (withToday && b.order_today && !(S.doc.loads || []).length && !locked()) {
      html += '<div class="box order"><div class="line"><div class="ordtxt"><b>เมื่อวานสั่งไว้</b><small>' + esc(orderText(b.order_today)) + "</small></div>" +
        '<button class="btn primary" id="useord">รับตามที่สั่ง</button></div></div>';
    }
    if (b.next_day) {
      html += '<div class="box order"><div class="line"><div class="ordtxt"><b>สั่งน้ำแข็งพรุ่งนี้ ' + dmy(b.next_day) + "</b><small>" +
        (b.order_next ? esc(orderText(b.order_next)) : "ยังไม่ได้สั่ง") + "</small></div>" +
        '<button class="btn' + (b.order_next ? "" : " primary") + '" id="ordnext">' + (b.order_next ? "แก้ยอดสั่ง" : "สั่ง") + "</button></div></div>";
    }
    return html;
  }
  function wireOrderCards() {
    if ($("useord")) $("useord").onclick = function () {
      S.doc.loads.push({ q: JSON.parse(JSON.stringify(S.boot.order_today.q || {})), t: nowHM(), from_order: true });
      changed(); render(); toast("รับตามที่สั่งแล้ว — แตะเที่ยว 1 เพื่อแก้จำนวนได้");
    };
    if ($("ordnext")) $("ordnext").onclick = openOrder;
  }
  function openOrder() {
    var o = (S.boot.order_next && S.boot.order_next.q) || {};
    openSheet('<div class="sheet-head"><button class="back" id="sx" aria-label="กลับ">' + ic("back", "l") + "</button><h2>สั่งน้ำแข็งพรุ่งนี้<small>" + dmy(S.boot.next_day) + "</small></h2></div>" +
      '<div class="sheet-body" id="ob"><div class="box">' + products().map(function (p) {
        return '<div class="prow"><div class="pl">' + esc(p.label) + "</div>" + stepper("o_" + p.key, n(o[p.key]), false) + "</div>";
      }).join("") + '<p class="note">หน้าโรงจะเห็นยอดนี้ · แก้ได้จนถึงวันพรุ่งนี้</p></div></div>' +
      '<div class="actions"><button class="btn" id="oc">ยกเลิก</button><button class="btn primary" id="os">ส่งยอดสั่ง</button></div>');
    $("sx").onclick = closeSheet; $("oc").onclick = closeSheet;
    bindSteppers($("ob"), function () {});
    $("os").onclick = function () {
      var q = {};
      products().forEach(function (p) { var v = n($("o_" + p.key).value); if (v) q[p.key] = v; });
      var btn = $("os"); btn.disabled = true; btn.textContent = "กำลังส่ง…";
      api("PUT", "/api/d/order", { day: S.boot.next_day, q: q }).then(function (r) {
        S.boot.order_next = r.order; store(BOOT_KEY, S.boot);
        closeSheet(); render(); toast(r.order ? "ส่งยอดสั่งแล้ว ✓" : "ยกเลิกยอดสั่งแล้ว");
      }).catch(function (e) {
        btn.disabled = false; btn.textContent = "ส่งยอดสั่ง";
        if (e.message !== "signin") toast(e.status ? e.message : "ไม่มีสัญญาณ — ลองใหม่อีกครั้ง", true);
      });
    };
  }

  function renderLoads() {
    var m = $("main"), loads = S.doc.loads || [];
    m.innerHTML = banners() + orderCards(true) + (loads.length ? '<div class="list" id="loads">' + loads.map(function (ld, i) {
      var what = products().filter(function (p) { return n(ld.q && ld.q[p.key]); }).map(function (p) { return p.label + " " + fmt(ld.q[p.key]); }).join(" · ");
      return '<button class="cust" data-i="' + i + '"><span class="no">' + (i + 1) + '</span><span class="mid"><span class="nm">เที่ยว ' + (i + 1) + " · " + esc(ld.t || "") + (ld.from_order ? " · ตามที่สั่ง" : "") +
        '</span><span class="trip-what">' + esc(what || "—") + "</span></span></button>";
    }).join("") + "</div>" : '<div class="empty">ยังไม่ได้รับน้ำแข็งวันนี้</div>') +
      (locked() ? "" : '<button class="add" id="addl">' + ic("plus", "s") + "รับน้ำแข็ง" + (loads.length ? "เที่ยวใหม่" : "") + "</button>");
    if ($("loads")) $("loads").onclick = function (e) { var b = e.target.closest(".cust"); if (b) openLoad(+b.getAttribute("data-i")); };
    if ($("addl")) $("addl").onclick = function () { openLoad(-1); };
    wireBanners(); wireOrderCards();
  }
  function openLoad(i, after) {          // after: what to do once a new trip is saved (goLoads: back to selling)
    var ld = i >= 0 ? JSON.parse(JSON.stringify(S.doc.loads[i])) : { q: {}, t: nowHM() };
    var ro = locked(), o = S.boot.order_today;
    var fromOrder = i < 0 && !(S.doc.loads || []).length && o && orderText(o);    // the first trip: suggest what was ordered, the driver checks it
    if (fromOrder) { ld.q = JSON.parse(JSON.stringify(o.q || {})); ld.from_order = true; }
    openSheet('<div class="sheet-head"><button class="back" id="sx" aria-label="กลับ">' + ic("back", "l") + "</button><h2>รับน้ำแข็ง เที่ยว " + (i >= 0 ? i + 1 : (S.doc.loads.length + 1)) + "<small>" + esc(ld.t) + "</small></h2></div>" +
      '<div class="sheet-body" id="lb">' + (fromOrder ? '<div class="banner warn"><div class="t"><b>ใส่ตามที่สั่งไว้ให้แล้ว</b><small>แก้ให้ตรงกับที่รับขึ้นรถจริง แล้วกดบันทึก</small></div></div>' : "") +
      '<div class="box">' + products().map(function (p) {
        return '<div class="prow"><div class="pl">' + esc(p.label) + "</div>" + stepper("l_" + p.key, n(ld.q[p.key]), ro) + "</div>";
      }).join("") + "</div></div>" +
      (ro ? '<div class="actions one"><button class="btn" id="lx">' + ic("back", "s") + "กลับ</button></div>"
        : '<div class="actions"><button class="btn" id="ld">' + (i >= 0 ? "ลบเที่ยวนี้" : "ยกเลิก") + '</button><button class="btn primary" id="ls">บันทึก</button></div>'));
    $("sx").onclick = closeSheet;
    if (ro) { $("lx").onclick = closeSheet; return; }
    bindSteppers($("lb"), function () {});
    $("ld").onclick = function () { if (i >= 0) { S.doc.loads.splice(i, 1); changed(); } closeSheet(); render(); };
    $("ls").onclick = function () {
      ld.q = {};
      products().forEach(function (p) { var v = n($("l_" + p.key).value); if (v) ld.q[p.key] = v; });
      if (ld.from_order) {                          // edited = what was saved is not what was ordered (the office sees it)
        var oq = (o && o.q) || {};
        var same = products().every(function (p) { return n(ld.q[p.key]) === n(oq[p.key]); });
        if (same) delete ld.edited; else ld.edited = true;
      }
      if (!Object.keys(ld.q).length) { toast("ใส่จำนวนอย่างน้อย 1 อย่าง", true); return; }
      if (i >= 0) S.doc.loads[i] = ld; else S.doc.loads.push(ld);
      changed(); closeSheet();
      if (after && i < 0) after(); else render();
    };
  }

  // ---- close the day
  function renderClose() {
    var t = totals(), m = $("main"), ro = locked(), dis = ro ? " disabled" : "";
    var used = products().filter(function (p) { return t.loaded[p.key] || t.sold[p.key] || hasRet(p.key); });
    var ret = S.doc.returns || {};
    var html = banners();
    var foh = S.sheetMeta.returns_foh && Object.keys(S.sheetMeta.returns_foh).length ? S.sheetMeta.returns_foh : null;
    // รับ / ขาย / ควรเหลือ, and what the driver brought back (owner, 16 Nov 2026); หน้าโรง's own count beside it once there is one
    html += '<div class="box"><h3>น้ำแข็งที่คืน (เหลือบนรถตอนกลับถึงโรง)</h3>';
    if (used.length) {
      html += '<div class="grid4"' + (foh ? ' style="grid-template-columns:minmax(0,1fr) repeat(3,minmax(0,.75fr)) minmax(0,1fr) minmax(0,.9fr)"' : "") + '><span class="h"></span><span class="h">รับ</span><span class="h">ขาย</span>' +
        '<span class="h">ควรเหลือ</span><span class="h">คืน</span>' + (foh ? '<span class="h">หน้าโรงนับ</span>' : "") +
        used.map(function (p) {
          var left = t.loaded[p.key] - t.sold[p.key], has = hasRet(p.key), diff = has ? n(ret[p.key]) - left : 0;
          var need = !has && (t.loaded[p.key] || t.sold[p.key]);         // must be answered before sending: 0 is an answer
          var mine = ro ? '<span class="c"><b>' + (has ? fmt(ret[p.key]) : "—") + "</b></span>"
            : '<input class="num' + (need ? " need" : "") + '" placeholder="' + (need ? "ใส่" : "") + '" data-ret="' + p.key + '" inputmode="numeric" pattern="[0-9]*" value="' + (has ? n(ret[p.key]) : "") + '" aria-label="คืน ' + esc(p.label) + '">';
          var cell = "";
          if (foh) {
            var counted = foh[p.key] != null && foh[p.key] !== "";      // a box the office left blank: not counted, the driver's number is used
            var got = n(foh[p.key]), fd = got - left, differ = counted && has && n(ret[p.key]) !== got;
            cell = !counted ? '<span class="c muted">—</span>'
              : '<span class="c' + (differ ? " bad-t" : "") + '">' + fmt(got) + (fd ? '<br><span class="' + (fd < 0 ? "bad-t" : "warn-t") + '">' + (fd < 0 ? "ขาด " : "เกิน ") + fmt(Math.abs(fd)) + "</span>" : ' <span class="ok-t">✓</span>') + "</span>";
          }
          return "<b>" + esc(p.label) + '</b><span class="c">' + fmt(t.loaded[p.key]) + '</span><span class="c">' + fmt(t.sold[p.key]) + '</span><span class="c"><b>' + fmt(left) + "</b>" +
            (has ? "<br>" + (diff ? '<span class="' + (diff < 0 ? "bad-t" : "warn-t") + '">' + (diff < 0 ? "ขาด " : "เกิน ") + fmt(Math.abs(diff)) + "</span>" : '<span class="ok-t">ตรง ✓</span>') : "") +
            "</span>" + mine + cell;
        }).join("") + "</div>" +
        (ro ? "" : (function () {   // owner, 21 Nov 2026: say plainly which boxes are still empty and that 0 must be typed
          var blank = used.filter(function (p) { return !hasRet(p.key) && (t.loaded[p.key] || t.sold[p.key]); }).map(function (p) { return p.label; });
          return (blank.length ? '<p class="note bad-t"><b>ยังไม่ได้ใส่: ' + esc(blank.join(", ")) + '</b> — ต้องใส่ทุกช่องก่อนส่ง ไม่เหลือให้ใส่ 0</p>' : "") +
            '<p class="note">นับน้ำแข็งที่เหลือบนรถแล้วใส่ช่อง “คืน” ทุกช่อง — ไม่เหลือใส่ 0 · ควรเหลือ = รับ − ขาย</p>';
        })()) +
        (foh && used.some(function (p) { return hasRet(p.key) && foh[p.key] != null && foh[p.key] !== "" && n(ret[p.key]) !== n(foh[p.key]); }) ? '<p class="note bad-t">ที่คนขับใส่ไม่ตรงกับหน้าโรงนับ — ออฟฟิศใช้ตัวเลขหน้าโรง</p>' : "");
    } else html += '<p class="note">ยังไม่มีการรับ / ขาย</p>';
    html += "</div>";
    html += '<div class="box"><div class="line"><h3 style="margin:0">' + ic("truck", "s") + 'ไมล์</h3><input class="num wide" id="kme" inputmode="numeric" value="' + (S.doc.km_end || "") + '" placeholder="0"' + dis + "></div></div>";
    var cash = S.doc.cash || {}, counted = 0;
    html += '<div class="box"><h3>' + ic("cash", "s") + "นับเงิน</h3>" + (S.boot.notes || []).map(function (note) {
      var c = n(cash[String(note)]); counted += c * note;
      return '<div class="cashrow"><b>' + fmt(note) + ' ×</b><input class="num" data-note="' + note + '" inputmode="numeric" pattern="[0-9]*" value="' + (c || "") + '" placeholder="0"' + dis +
        '><span class="sub">' + (c ? "฿" + fmt(c * note, 2) : "") + "</span></div>";
    }).join("");
    counted += n(cash.coins);
    html += '<div class="cashrow"><b>เหรียญ</b><input class="num wide" data-note="coins" inputmode="decimal" value="' + (n(cash.coins) || "") + '" placeholder="฿"' + dis + '><span class="sub"></span></div>';
    var expect = t.cash + t.old, cdiff = counted - expect;
    html += '<div class="sumgrid"><span>ต้องมีเงินสด</span><b>฿' + money(expect) + "</b><span>นับได้</span><b>฿" + money(counted) + "</b>" +
      (S.doc.cash ? '<span>ต่าง</span><b class="' + (Math.abs(cdiff) < 1 ? "ok-t" : cdiff < 0 ? "bad-t" : "warn-t") + '">' + (Math.abs(cdiff) < 1 ? "ตรง ✓" : (cdiff < 0 ? "ขาด ฿" : "เกิน ฿") + money(Math.abs(cdiff))) + "</b>" : "") + "</div></div>";
    // owner, 19 Nov 2026: ขายทั้งหมด, เงินสด, จ่ายเก่า, วางบิล -- then, set apart, คงค้าง
    html += '<div class="box"><h3>สรุปวันนี้</h3><div class="sumgrid"><span>ขายทั้งหมด</span><b>฿' + money(t.amount) + "</b>" +
      "<span>เงินสด</span><b>฿" + money(t.cash) + "</b><span>จ่ายเก่า</span><b>฿" + money(t.old) + "</b><span>วางบิล</span><b>฿" + money(t.invoiced) + "</b>" +
      '<span class="gap">คงค้าง</span><b class="gap">฿' + money(t.credit) + "</b>" +
      (t.discount ? "<span>ส่วนลด</span><b>฿" + money(t.discount) + "</b>" : "") + (t.freeShops ? "<span>แจกฟรี</span><b>" + t.freeShops + " ร้าน</b>" : "") + "</div></div>";
    if (!ro) html += '<button class="btn primary big" id="closeday">' + ic("send", "s") + 'ส่งใบขาย · ปิดวัน</button><p class="note" style="text-align:center;margin-top:6px">ส่งแล้วจะล็อก ถ้าต้องแก้ต้องขอออฟฟิศ</p>';
    var testing = S.boot.route.branch === "ทดสอบ";              // the owner's test route: a button to wipe it and try again (19 Nov 2026)
    if (testing) html += '<div class="box testbox"><h3>บัญชีทดสอบ</h3><p class="note">ลบทุกวันของสายทดสอบ (ขาย รับ คืน เงิน ยอดสั่ง) แล้วเริ่มใหม่ — สายจริงไม่ถูกแตะ</p>' +
      '<button class="btn big" id="testreset">ล้างข้อมูลทดสอบ · เริ่มใหม่</button></div>';
    html += '<div class="foot"><button class="link" id="logout">' + ic("out", "s") + "ออกจากระบบ</button></div>";
    m.innerHTML = S.status !== "open" ? html.replace('<div class="foot">', orderCards(false) + '<div class="foot">') : html;   // sent: remind to order tomorrow
    wireOrderCards();
    wireBanners();
    $("logout").onclick = logout;
    if (testing) $("testreset").onclick = function () {
      if (!window.confirm("ลบข้อมูลทุกวันของสายทดสอบแล้วเริ่มใหม่?")) return;
      clearTimeout(S.syncTimer);
      api("POST", "/api/d/test-reset").then(function () {
        var pre = "icebox_day_" + S.boot.route.id + "_";
        try { Object.keys(localStorage).forEach(function (k) { if (k.indexOf(pre) === 0) localStorage.removeItem(k); }); } catch (e) { /* blocked */ }
        S.rev = 0; S.savedRev = 0; S.tab = "loads";
        toast("ล้างข้อมูลทดสอบแล้ว ✓"); reload(true);
      }).catch(function (e) { toast(e.message || "ล้างไม่สำเร็จ", true); });
    };
    if (ro) { m.onchange = null; return; }
    m.onchange = function (e) {
      var el = e.target;
      if (el.hasAttribute("data-ret")) {
        var rk = el.getAttribute("data-ret"); if (!S.doc.returns) S.doc.returns = {};
        var rv = parseFloat(String(el.value).replace(/,/g, "").trim());       // blank or not a number: no answer (0 is an answer)
        if (isFinite(rv)) S.doc.returns[rk] = Math.max(0, rv); else { delete S.doc.returns[rk]; el.value = ""; }
        if (!Object.keys(S.doc.returns).length) S.doc.returns = null;
      }
      else if (el.hasAttribute("data-note")) { if (!S.doc.cash) S.doc.cash = {}; S.doc.cash[el.getAttribute("data-note")] = n(el.value); }
      else if (el.id === "kme") S.doc.km_end = n(el.value) || null;
      else return;
      changed(); var y = window.scrollY; renderClose(); window.scrollTo(0, y); paintTop();
    };
    $("closeday").onclick = function () {
      // owner, 19 Nov 2026: no คืน or no cash count = the day cannot be sent (the server holds the same rule: route_sales.close_missing)
      var must = [];
      // name the products still blank (owner, 21 Nov 2026: สาย 57 typed บด and ใหญ่ but left เล็ก / แพ็ค empty and could not tell why)
      var blank = used.filter(function (p) { return (t.loaded[p.key] || t.sold[p.key]) && !hasRet(p.key); }).map(function (p) { return p.label; });
      if (blank.length) must.push("น้ำแข็งที่คืน: " + blank.join(", ") + " (ไม่เหลือใส่ 0)");
      var cashed = S.doc.cash && Object.keys(S.doc.cash).some(function (k) { var v = S.doc.cash[k]; return v != null && String(v).trim() !== ""; });
      if (!cashed) must.push("นับเงิน (จำนวนแบงก์แต่ละแบบ)");
      if (must.length) { window.alert("ยังส่งไม่ได้ — ต้องใส่ก่อน:\n• " + must.join("\n• ")); return; }
      var missing = [];
      if (!S.doc.km_end) missing.push("ไมล์");
      var msg = (missing.length ? "ยังไม่ได้ใส่: " + missing.join(", ") + "\n\n" : "") + "ส่งแล้วจะล็อก แก้ไม่ได้ ส่งเลยไหม?";
      if (!window.confirm(msg)) return;
      S.doc.closed = true; S.rev += 1; persist();
      clearTimeout(S.syncTimer); sync();
      S.status = "closed"; S.sheetMeta.closed_at = new Date().toISOString(); persist();
      toast("ส่งใบขายแล้ว ✓"); render();
    };
  }
  function logout() {
    if (S.savedRev < S.rev && !window.confirm("ยังมีข้อมูลที่ยังไม่ได้ส่ง ออกจากระบบแล้วข้อมูลจะยังอยู่ในเครื่อง ออกเลยไหม?")) return;
    api("POST", "/api/d/logout").catch(function () {}).then(function () { signedOut(); });
  }

  // ------------------------------------------------------------------ start
  function start() {
    S.token = load(TOKEN_KEY);
    if (!S.token) { showSignIn(); return; }
    var cached = load(BOOT_KEY);
    api("GET", "/api/d/me").then(function (b) { store(BOOT_KEY, b); openDay(b); })
      .catch(function (e) {
        if (e.message === "signin") return;
        if (cached) {
          var d = new Date(), day = d.getFullYear() + "-" + ("0" + (d.getMonth() + 1)).slice(-2) + "-" + ("0" + d.getDate()).slice(-2);   // the phone's own date
          var b = JSON.parse(JSON.stringify(cached));
          if (b.day !== day) {                     // a boot from another day: its order for "tomorrow" is today's only if that is today
            b.sheet = null; b.pending_yesterday = null; b.editable = true;
            b.order_today = b.next_day === day ? b.order_next : null; b.order_next = null; b.next_day = null;
          }
          b.today = day; b.day = day;
          openDay(b); toast("ไม่มีสัญญาณ — ใช้ข้อมูลในเครื่อง", true);
        } else $("app").innerHTML = '<div class="boot">ต่ออินเทอร์เน็ตไม่ได้ ลองใหม่อีกครั้ง</div>';
      });
  }
  if ("serviceWorker" in navigator) { try { navigator.serviceWorker.register("/d/sw.js", { scope: "/d/" }); } catch (e) { /* not supported */ } }
  start();
})();
