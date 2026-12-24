"use strict";
// ร้านสาขา · สาขาเปิดใหม่ (app/chain_stores.py): two tabs of รถสาย · ใบขาย.
//   ร้านสาขา      every 7-11 / Big C / Lotus's / CJ branch on the drivers' sheets, one row per รหัสสาขา (the row IS the sheet's row).
//   สาขาเปิดใหม่  the branches CP ALL's "Pre-Opening Data" mails and Big C's "PO New Store" mails announce, waiting for a รถสาย;
//                CP's notices about shops we deliver. (The tab was "7-11 เปิดใหม่" until Big C's mails joined it, 24 Dec 2026.)
// The same pool is offered inside เพิ่มลูกค้า on a driver's sheet (csBranchForm), so a branch can be added from either side.

const cs_ = { data: null, tab: "chains", chain: "all", q: "", sort: null, desc: false, gone: false, picks: {}, result: null };
const CS_CH = { "7-11": "c7", bigc: "cb", lotus: "cl", cj: "cj" };
const csDmy = (iso) => (iso ? String(iso).slice(0, 10).split("-").reverse().join("/") : "");
const csWhen = (at) => {            // a moment the server stamped (UTC) as the day here; a plain date stays as it is
  if (!at) return "";
  if (String(at).length <= 10) return csDmy(at);
  const d = new Date(at);
  return Number.isNaN(d.getTime()) ? csDmy(at) : d.toLocaleDateString("en-GB", { timeZone: "Asia/Bangkok" });
};
const csChip = (chain) => el("span", { class: `cs-ch ${CS_CH[chain] || ""}`, text: (cs_.data.chains.find((c) => c.key === chain) || { label: chain }).label });
const csPack = (s) => (s.prices && s.prices.pack ? fmtMoney(s.prices.pack) : "");
const csRouteText = (r) => `${r.truck_no} · ${r.name || ""}${r.driver ? ` · ${r.driver}` : ""}`;
const csPost = (path, body) => api(`/api/sales-routes/chain-stores/${path}`, jsonOpts("POST", body));

function csTabs(active, waiting) {
  const tab = (key, label, hash, n) => el("button", { class: `tab${active === key ? " active" : ""}`, type: "button", onclick: () => goHash(hash) },
    label, n ? el("span", { class: "cs-cnt", text: n }) : null);
  return el("div", { class: "tabs cs-tabs" }, tab("days", "ใบขายวันนี้", "#sales-sheets"), tab("chains", "ร้านสาขา", "#sales-sheets/chains"),
    tab("pool", "สาขาเปิดใหม่", "#sales-sheets/pool", waiting));
}

// the tabs on the drivers' overview: the count of waiting branches comes a moment later (the page does not wait for it)
function csOverviewTabs() {
  const box = el("div", {}, csTabs("days", 0));
  api("/api/sales-routes/chain-stores").then((d) => { cs_.data = d; box.replaceChildren(csTabs("days", d.counts.waiting)); }).catch(() => { /* the tabs stay, without a count */ });
  return box;
}

async function csOpen(tab) {
  cs_.tab = tab === "pool" ? "pool" : "chains";
  const body = $("ssBody");
  if (!cs_.data) fill(body, csTabs(cs_.tab, 0), el("p", { class: "muted", text: "กำลังโหลด…" }));
  await csLoad();
}

async function csLoad() {
  try { cs_.data = await api("/api/sales-routes/chain-stores"); }
  catch (err) { fill($("ssBody"), csTabs(cs_.tab, 0)); showErr("ssError", `โหลดไม่สำเร็จ: ${err.message}`); return; }
  showErr("ssError", "");
  csPaint();
}

function csPaint() {
  if (ss_.routeId || !/^#sales-sheets\/(chains|pool)/.test(location.hash)) return;      // the reader moved on while it loaded
  const d = cs_.data;
  fill($("ssBody"), csTabs(cs_.tab, d.counts.waiting), cs_.tab === "pool" ? csPool(d) : csRegister(d));
}

const csKpi = (label, value, sub, cls = "") => el("div", { class: `kpi ${cls}` }, el("div", { class: "kpi-label" }, label),
  el("div", { class: "kpi-value" }, ...[].concat(value)), el("div", { class: "kpi-sub" }, sub || ""));

function csStatus(s) {
  const out = [];
  if (s.flags.includes("waiting")) out.push(el("span", { class: "badge bad", text: "รอจัดรถสาย" }));
  if (s.flags.includes("cp_closed")) out.push(el("span", { class: "badge bad", text: "CP แจ้งปิดถาวร" }));
  if (s.flags.includes("dup")) out.push(el("span", { class: "badge bad", text: "รหัสซ้ำ 2 ใบงาน" }));
  if (s.flags.includes("no_price")) out.push(el("span", { class: "badge warn", text: "ยังไม่มีราคา" }));
  if (s.flags.includes("no_code")) out.push(el("span", { class: "badge warn", text: "ไม่มีรหัสสาขา" }));
  if (!out.length) out.push(s.status === "on_sheet" ? el("span", { class: "badge ok", text: "ส่งอยู่" })
    : el("span", { class: "badge", text: s.status === "dropped" ? "เลิกส่งแล้ว" : "ไม่ส่งร้านนี้" }));
  return out;
}

// ------------------------------------------------------------------ ร้านสาขา: the register
function csRegister(d) {
  const live = d.stores.filter((s) => s.status === "on_sheet" || s.status === "waiting");
  const gone = d.stores.filter((s) => s.status === "dropped" || s.status === "dismissed");
  const kpis = el("div", { class: "kpis" }, ...d.chains.map((c) => {
    const mine = live.filter((s) => s.chain === c.key), on = mine.filter((s) => s.status === "on_sheet");
    const wait = mine.filter((s) => s.status === "waiting").length, closed = mine.filter((s) => s.flags.includes("cp_closed")).length;
    const noPrice = mine.filter((s) => s.flags.includes("no_price")).length, noCode = mine.filter((s) => s.flags.includes("no_code")).length;
    const bad = [wait && `รอจัดรถสาย ${wait}`, closed && `CP แจ้งปิดถาวร ${closed}`].filter(Boolean).join(" · ");
    const warn = [noPrice && `ยังไม่มีราคา ${noPrice}`, noCode && `ไม่มีรหัสสาขา ${noCode}`].filter(Boolean).join(" · ");
    const prices = [...new Set(on.map((s) => (s.prices || {}).pack).filter(Boolean))].sort((a, b) => a - b);
    const sub = bad ? el("span", { class: "cs-bad", text: bad }) : warn ? el("span", { class: "cs-warn", text: warn })
      : prices.length === 1 ? `แพ็ค ${fmtMoney(prices[0])} ทุกร้าน` : prices.length ? `แพ็ค ${fmtMoney(prices[0])} - ${fmtMoney(prices[prices.length - 1])}` : "";
    return csKpi(csChipLabel(c), [String(on.length), el("small", { text: " ร้านที่ส่งอยู่" })], sub);
  }), csKpi("ต้องดู", [String(d.counts.attention), el("small", { text: " ร้าน" })],
    d.counts.attention ? "ดูรายการทางขวา" : "ไม่มีร้านที่ต้องดู", d.counts.attention ? "bad" : "ok"));

  // the table
  const tbody = el("tbody"), note = el("p", { class: "muted small cs-note" });
  const chips = el("div", { class: "cs-chips" });
  const cols = [["chain", "เครือ"], ["code", "รหัสสาขา"], ["name", "ชื่อสาขา"], ["route", "รถสาย"], ["driver", "คนขับ"], ["pack", "แพ็ค"], ["status", "สถานะ"], ["cp", "หมายเหตุจาก CP"]];
  const keyOf = { chain: (s) => s.chain, code: (s) => (s.code || "").padStart(6, "0"), name: (s) => s.name,
    route: (s) => (s.route ? [String(parseInt(s.route.truck_no, 10) || 9999).padStart(5, "0"), String(s.seq || 0).padStart(4, "0")].join("-") : "zzz"),
    driver: (s) => (s.route && s.route.driver) || "\uffff", pack: (s) => String(Math.round(((s.prices || {}).pack || 0) * 100)).padStart(9, "0"),
    status: (s) => s.status, cp: (s) => (s.cp_note ? "0" : "1") };
  const head = el("tr", {}, ...cols.map(([k, label]) => el("th", { class: `cs-th cs-c-${k}`, title: "กดเพื่อเรียง", onclick: () => {
    if (cs_.sort === k) { if (cs_.desc) { cs_.sort = null; cs_.desc = false; } else cs_.desc = true; } else { cs_.sort = k; cs_.desc = false; }
    paint();
  } }, label, el("span", { class: "cs-sort", "data-k": k }))));
  const paint = () => {
    const pool = cs_.gone ? gone : live;
    fill(chips, ...[["all", "ทั้งหมด"], ...d.chains.map((c) => [c.key, c.label])].map(([k, label]) => el("button", { type: "button",
      class: `chip${cs_.chain === k && !cs_.gone ? " cs-on" : ""}`, text: `${label} ${live.filter((s) => k === "all" || s.chain === k).length}`,
      onclick: () => { cs_.chain = k; cs_.gone = false; paint(); } })),
    gone.length ? el("button", { type: "button", class: `chip${cs_.gone ? " cs-on" : ""}`, text: `เลิกส่งแล้ว ${gone.length}`, onclick: () => { cs_.gone = !cs_.gone; paint(); } }) : null,
    el("span", { class: "grow" }), search,
    el("span", { class: "muted small", text: cs_.sort ? "" : "เรียง: ต้องดูก่อน" }));
    const q = cs_.q.trim().toLowerCase();
    let rows = pool.filter((s) => (cs_.gone || cs_.chain === "all" || s.chain === cs_.chain)
      && (!q || [s.code, s.name, s.sheet_name, s.route && `รถ ${s.route.truck_no}`, s.route && s.route.name, s.route && s.route.driver].some((x) => x && String(x).toLowerCase().includes(q))));
    if (cs_.sort) { const f = keyOf[cs_.sort]; rows = [...rows].sort((a, b) => f(a).localeCompare(f(b), "th") * (cs_.desc ? -1 : 1)); }
    head.querySelectorAll(".cs-sort").forEach((x) => { x.textContent = x.dataset.k === cs_.sort ? (cs_.desc ? " ▼" : " ▲") : ""; });
    fill(tbody, ...rows.map((s) => el("tr", { class: "cs-row", tabindex: "0", onclick: () => csHistory(s.id), onkeydown: (e) => { if (e.key === "Enter") csHistory(s.id); } },
      el("td", {}, csChip(s.chain)), el("td", { class: "cs-code", text: s.code || "-" }), el("td", { class: "cs-nm", text: s.name }),
      el("td", {}, s.route ? `รถ ${s.route.truck_no} · ลำดับ ${s.seq}` : el("span", { class: "muted", text: "ยังไม่มีรถสาย" })),
      el("td", { text: (s.route && s.route.driver) || "" }),
      el("td", { class: "cs-num" }, csPack(s) || (s.status === "on_sheet" ? el("span", { class: "cs-warn", text: "ยังไม่มี" }) : "")),
      el("td", {}, ...csStatus(s)), el("td", { class: "small muted", text: s.cp_note || (s.status === "waiting" && s.open_date ? `เปิดร้าน ${csDmy(s.open_date)}` : "") }))));
    note.textContent = `แสดง ${rows.length} จาก ${pool.length} ร้าน · กดที่แถวเพื่อดูประวัติร้าน (วันที่เข้าใบงาน ย้ายรถสาย เปลี่ยนราคา ใครแก้)`;
  };
  const search = el("input", { type: "search", class: "cs-search", placeholder: "ค้นหา รหัสสาขา / ชื่อ / รถสาย", value: cs_.q, oninput: (e) => { cs_.q = e.target.value; paintRows(); } });
  const paintRows = () => { const at = search.selectionStart; paint(); search.focus(); try { search.setSelectionRange(at, at); } catch (e) { /* not every browser lets a search box be asked */ } };
  paint();
  const table = el("div", { class: "card" },
    el("div", { class: "cs-cardhead" }, el("div", {}, el("h3", { text: "ร้านสาขาทั้งหมด" }),
      el("div", { class: "muted small", text: "หนึ่งแถวต่อหนึ่งรหัสสาขา · แถวเดียวกับในใบงานคนขับ แก้ที่ไหนก็เปลี่ยนทั้งสองที่" })),
    el("span", { class: "grow" }), el("button", { class: "btn", type: "button", text: "+ เพิ่มสาขา", onclick: () => csAddDialog() })),
    chips, el("div", { class: "cs-scroll" }, el("table", { class: "cs-table cs-regtable" }, el("thead", {}, head), tbody)), note);

  // right: branches per route, and the things to look at
  const withShops = d.routes.map((r) => ({ ...r, total: Object.values(r.chains).reduce((a, b) => a + b, 0) })).filter((r) => r.total).sort((a, b) => b.total - a.total);
  const top = Math.max(1, ...withShops.map((r) => r.total));
  const bars = el("div", { class: "card" }, el("h3", { text: "ร้านสาขาต่อรถสาย" }),
    el("div", { class: "muted small", text: withShops.length ? `${withShops.length} สายมีร้านสาขา · กดที่สายเพื่อดูเฉพาะร้านของสายนั้น` : "ยังไม่มีร้านสาขาในใบงาน" }),
    el("div", { class: "cs-bars" }, ...withShops.map((r) => el("button", { type: "button", class: "cs-br",
      title: d.chains.filter((c) => r.chains[c.key]).map((c) => `${c.label} ${r.chains[c.key]}`).join(" · "),
      onclick: () => { cs_.q = `รถ ${r.truck_no}`; cs_.chain = "all"; cs_.gone = false; search.value = cs_.q; paint(); } },
    el("span", { class: "cs-brname" }, el("b", { text: r.truck_no }), " ", el("span", { class: "muted", text: r.name || "" })),
    el("span", { class: "cs-bw", style: `width:${Math.max(4, Math.round((r.total / top) * 100))}%` },
      ...d.chains.filter((c) => r.chains[c.key]).map((c) => el("i", { class: `cs-s ${CS_CH[c.key]}`, style: `flex:${r.chains[c.key]}` }))),
    el("b", { text: r.total })))),
    el("div", { class: "cs-lg" }, ...d.chains.map((c) => el("span", {}, el("i", { class: `cs-s ${CS_CH[c.key]}` }), c.label))));
  return el("div", {}, kpis, el("div", { class: "cs-cols" }, table, el("div", {}, bars, csAttention(d))));
}

const csChipLabel = (c) => el("span", { class: `cs-ch ${CS_CH[c.key] || ""}`, text: c.label });

function csAttention(d) {
  const items = [];
  const wait = d.stores.filter((s) => s.status === "waiting");
  if (wait.length) {
    items.push(el("div", { class: "cs-att" }, el("div", {}, el("b", { text: `รอจัดรถสาย ${wait.length} ร้าน` }),
      el("div", { class: "muted small", text: wait.slice(0, 8).map((s) => s.code).join(" · ") + (wait.length > 8 ? " …" : "") })),
    el("button", { class: "btn small", type: "button", text: "ไปที่ สาขาเปิดใหม่", onclick: () => goHash("#sales-sheets/pool") })));
  }
  d.stores.filter((s) => s.status === "on_sheet" && s.flags.length).forEach((s) => {
    const where = `รถ ${s.route.truck_no} ลำดับ ${s.seq}`;
    const toSheet = (text) => el("button", { class: "btn small", type: "button", text, onclick: () => goHash(`#sales-sheets/${s.route.id}/customers`) });
    const head = el("b", { class: "cs-link", text: `${s.sheet_name}`, onclick: () => csHistory(s.id) });
    if (s.flags.includes("cp_closed")) items.push(el("div", { class: "cs-att" }, el("div", {}, head, el("div", { class: "muted small", text: `CP แจ้ง${s.cp_note || "ปิดถาวร"} · ยังอยู่ในใบงาน ${where}` })),
      el("button", { class: "btn small", type: "button", text: "เลิกส่งร้านนี้", onclick: () => csDrop(s) })));
    if (s.flags.includes("dup")) items.push(el("div", { class: "cs-att" }, el("div", {}, head.cloneNode(true), el("div", { class: "muted small", text: `รหัสสาขา ${s.code} อยู่ในใบงาน ${where} และ ${(s.dup_on || []).map((x) => `รถ ${x}`).join(", ") || "อีกรถสายหนึ่ง"}` })), toSheet("เปิดใบงาน")));
    if (s.flags.includes("no_price")) items.push(el("div", { class: "cs-att" }, el("div", {}, head.cloneNode(true), el("div", { class: "muted small", text: `${where} · ยังไม่มีราคาแพ็ค` })), toSheet("ใส่ราคา")));
    if (s.flags.includes("no_code")) items.push(el("div", { class: "cs-att" }, el("div", {}, head.cloneNode(true), el("div", { class: "muted small", text: `${where} · ชื่อในใบงานไม่มีรหัสสาขา` })), toSheet("ใส่รหัสสาขา")));
  });
  return el("div", { class: "card" }, el("h3", { text: "ต้องดู" }), ...(items.length ? items : [el("p", { class: "muted small", text: "ไม่มีร้านที่ต้องดู" })]));
}

async function csDrop(s) {
  const where = s.route ? ` รถ ${s.route.truck_no}` : "";
  if (!confirm(`เลิกส่ง "${s.sheet_name || s.name}"? (เอาออกจากใบงาน${where} ประวัติการขายยังอยู่)`)) return;
  try { await csPost("drop", { store_id: s.id || s.store_id }); } catch (err) { alert(err.message); return; }
  await csLoad();
}

// ------------------------------------------------------------------ สาขาเปิดใหม่: the pool
// days since the branch opened; Big C's mails give no opening day, so its first delivery day stands in
const csDue = (s) => (s.days_open != null ? s.days_open : s.days_deliver);

function csDays(s) {
  if (s.days_open == null && s.days_deliver != null) {
    return s.days_deliver >= 0 ? el("span", { class: "badge bad", text: s.days_deliver ? `เลยวันส่ง ${s.days_deliver} วัน` : "ส่งสินค้าวันนี้" })
      : el("span", { class: "badge ok", text: `อีก ${-s.days_deliver} วันถึงวันส่ง` });
  }
  if (s.days_open == null) return el("span", { class: "badge", text: "ยังไม่ระบุวันเปิด" });
  return s.days_open >= 0 ? el("span", { class: "badge bad", text: s.days_open ? `เปิดแล้ว ${s.days_open} วัน` : "เปิดวันนี้" })
    : el("span", { class: "badge ok", text: `อีก ${-s.days_open} วัน` });
}

function csPlace(s) {
  const p = s.place || {};
  return ([p.tambon && `ต.${p.tambon}`, p.amphoe && `อ.${p.amphoe}`, p.province && `จ.${p.province}`].filter(Boolean).join(" ") || p.address || "")
    + [p.type, p.open24 ? "เปิด 24 ชั่วโมง" : ""].filter(Boolean).map((x) => ` · ${x}`).join("");
}

function csRouteSelect(d, value, first = "เลือกรถสาย") {
  const groups = {};
  d.routes.forEach((r) => { (groups[r.branch || ""] = groups[r.branch || ""] || []).push(r); });
  const opts = (rows) => rows.map((r) => el("option", { value: r.id, text: csRouteText(r), selected: String(value || "") === String(r.id) }));
  const keys = Object.keys(groups);
  return el("select", { class: "cs-sel" }, el("option", { value: "", text: first }),
    ...(keys.length > 1 ? keys.map((k) => el("optgroup", { label: k }, ...opts(groups[k]))) : opts(d.routes)));
}

function csPool(d) {
  const wait = d.stores.filter((s) => s.status === "waiting");
  const opened = wait.filter((s) => csDue(s) != null && csDue(s) >= 0).length;
  const reports = d.files.filter((f) => (f.chain || "7-11") === "7-11");
  const kinds = {};
  d.changes.forEach((c) => { const k = c.closed ? "ปิดถาวร" : "อื่น ๆ"; kinds[k] = (kinds[k] || 0) + 1; });
  const kpis = el("div", { class: "kpis" },
    csKpi("รอจัดรถสาย", [String(wait.length), el("small", { text: " ร้าน" })],
      wait.length ? (opened ? `ถึงวันเปิดร้านหรือวันส่งสินค้าแล้ว ${opened} ร้าน ยังไม่อยู่ในใบงานคนขับ` : "ยังไม่ถึงวันเปิดร้าน") : "ไม่มีร้านค้าง", wait.length ? (opened ? "bad" : "warn") : "ok"),
    csKpi("เข้าใบงานแล้ว (30 วัน)", String(d.counts.added_30d), "ร้านที่เพิ่มเข้าใบงานจากรายการนี้", d.counts.added_30d ? "ok" : ""),
    csKpi("CP แจ้งเปลี่ยนแปลง", [String(d.changes.length), el("small", { text: " ร้าน" })],
      d.changes.length ? Object.entries(kinds).map(([k, n]) => `${k} ${n}`).join(" · ") : "ไม่มีรายการค้าง", d.changes.length ? "warn" : ""),
    csKpi("อีเมลล่าสุดจาก CP", el("span", { class: "cs-kdate", text: csDmy(d.last_cp_date) || "-" }),
      `อ่านแล้ว ${reports.length} ฉบับ · ${d.mail.last_used_at ? `อีเมลเข้าล่าสุด ${csWhen(d.mail.last_used_at)}` : d.mail.key_set ? "สร้างรหัสแล้ว รออีเมลฉบับแรก" : "ยังไม่ได้ตั้งค่าอ่านอีเมลเอง"}`));

  // waiting for a รถสาย
  const rows = wait.map((s) => {
    const sel = csRouteSelect(d, cs_.picks[s.id]);
    const btn = el("button", { class: "btn primary", type: "button", text: "เพิ่มเข้าใบงาน", disabled: !cs_.picks[s.id] });
    sel.addEventListener("change", () => { cs_.picks[s.id] = sel.value; btn.disabled = !sel.value; });
    btn.addEventListener("click", async () => {
      const r = d.routes.find((x) => String(x.id) === sel.value);
      btn.disabled = true; btn.textContent = "กำลังเพิ่ม…";
      try {
        const out = await csPost("assign", { store_id: s.id, route_id: Number(sel.value) });
        delete cs_.picks[s.id];
        cs_.result = { ok: true, text: `เพิ่ม ${out.name} เข้าใบงาน รถ ${out.truck_no} ลำดับ ${out.seq} แล้ว`, route: r && r.id };
      } catch (err) { alert(err.message); }
      await csLoad();
    });
    return el("tr", {}, el("td", {}, csChip(s.chain)), el("td", { class: "cs-code", text: s.code }),
      el("td", {}, el("div", { class: "cs-nm cs-link", text: s.name, title: "ดูประวัติร้าน", onclick: () => csHistory(s.id) }), el("div", { class: "muted small", text: csPlace(s) })),
      el("td", {}, el("div", { text: csDmy(s.open_date) || "-" }), csDays(s), s.prev_open_date ? el("div", { class: "muted small", text: `เลื่อนจาก ${csDmy(s.prev_open_date)}` }) : null),
      el("td", { text: csDmy(s.deliver_date) }),
      el("td", {}, s.has_map || s.has_ll || d.owner ? el("button", { class: "cs-map", type: "button", text: s.has_map || s.has_ll ? "ดูแผนที่" : "ใส่พิกัด", onclick: () => csMap(s) })
        : el("span", { class: "muted small", text: "-" }),
      s.ll_wait ? el("div", { class: "cs-warn small", text: "พิกัดรอยืนยัน" }) : null),
      el("td", {}, el("div", { class: "cs-act" }, sel, btn)));
  });
  const done = cs_.result;
  cs_.result = null;
  const waiting = el("div", { class: "card" },
    el("div", { class: "cs-cardhead" }, el("div", {}, el("h3", { text: "รอจัดรถสาย" }),
      el("div", { class: "muted small", text: "ร้านจากอีเมล Pre-Opening Data ของ CP ALL และอีเมล PO New Store ของ Big C · เลือกรถสายแล้วกดเพิ่ม ร้านจะเข้าใบงานคนขับทันที (วางบิล · ราคาแพ็คของเครือ)" })),
    el("span", { class: "grow" }), el("button", { class: "btn", type: "button", text: "+ เพิ่มสาขาเอง", onclick: () => csAddDialog() })),
    done ? el("p", { class: "cs-done" }, done.text, " ", done.route ? el("a", { href: `#sales-sheets/${done.route}/customers`, text: "เปิดใบงาน" }) : null) : null,
    rows.length ? el("div", { class: "cs-scroll" }, el("table", { class: "cs-table cs-pooltable" }, el("thead", {}, el("tr", {},
      ...["เครือ", "รหัสสาขา", "ชื่อสาขา", "วันที่เปิดร้าน", "ส่งสินค้าเข้าร้าน", "แผนที่"].map((t) => el("th", { text: t })), el("th", { class: "cs-right", text: "รถสาย" }))),
    el("tbody", {}, ...rows))) : el("p", { class: "muted", text: "ไม่มีร้านที่รอจัดรถสาย" }),
    el("p", { class: "muted small cs-note", text: "ถ้า CP แจ้งเลื่อนเปิด วันที่ในแถวจะเปลี่ยนเองและบอกวันเดิมไว้ · Big C ไม่แจ้งวันเปิดร้าน แจ้งเฉพาะวันส่งสินค้าครั้งแรก · ร้านที่เราไม่ส่ง กดที่ชื่อร้านแล้วเลือก ไม่ส่งร้านนี้" }));

  // CP's notices about shops we deliver
  const changes = el("div", { class: "card" }, el("h3", { text: "CP แจ้งเปลี่ยนแปลงร้านที่ส่งอยู่" }),
    el("div", { class: "muted small", text: "จากแผ่น ร้านเลื่อนเปิด · ร้านรีโนเวท · ร้านปิดดำเนินการ · แก้ไขข้อมูลร้าน ในไฟล์เดียวกัน · ระบบไม่เอาร้านออกจากใบงานเอง" }),
    ...(d.changes.length ? d.changes.map((c) => el("div", { class: "cs-chg" }, el("span", { class: "cs-code", text: c.code }),
      el("div", {}, el("span", { class: `cs-nm${c.store_id ? " cs-link" : ""}`, text: c.name, onclick: () => { if (c.store_id) csHistory(c.store_id); } }), " ",
        c.closed ? el("span", { class: "badge bad", text: "ปิดถาวร" }) : null,
        ...c.lines.map((line) => el("div", { class: "muted small", text: line })),
        el("div", { class: "muted small", text: c.route ? `อยู่ในใบงาน รถ ${c.route.truck_no} ลำดับ ${c.seq}` : c.store_id ? "ไม่อยู่ในใบงานของรถสายใด" : "ร้านนี้ไม่อยู่ในทะเบียนร้านสาขาของเรา" })),
      el("div", { class: "cs-chgbtn" },
        c.can_drop && c.closed ? el("button", { class: "btn small danger", type: "button", text: "เลิกส่งร้านนี้", onclick: () => csDrop({ store_id: c.store_id, sheet_name: c.name, route: c.route }) }) : null,
        el("button", { class: "btn small", type: "button", text: "รับทราบ", onclick: async (e) => {
          e.target.disabled = true;
          try { await csPost("ack", { notice_ids: c.notice_ids }); } catch (err) { alert(err.message); }
          await csLoad();
        } })))) : [el("p", { class: "muted small", text: "ไม่มีรายการที่ยังไม่ได้รับทราบ" })]));

  // the mails read, and reading them
  const pick = el("input", { type: "file", accept: ".xls,.xlsx,.pdf", multiple: true, hidden: true, onchange: () => { csUpload([...pick.files]); pick.value = ""; } });
  const up = cs_.upload;
  cs_.upload = null;
  const mail = el("div", { class: "card cs-drop" }, el("div", { class: "cs-cardhead" }, el("div", {}, el("h3", { text: "อีเมลร้านเปิดใหม่ที่อ่านแล้ว" }),
    el("div", { class: "muted small", text: "CP ALL และ Big C · ใหม่สุดอยู่บน · เรียงตามวันที่ส่ง" })), el("span", { class: "grow" }),
  el("button", { class: "btn small", type: "button", text: "+ วางไฟล์จากอีเมล", title: "ไฟล์ Excel ของ CP หรือ PDF ใบสั่งซื้อร้านเปิดใหม่ของ Big C", onclick: () => pick.click() }), pick),
  up ? el("div", { class: "cs-up" }, ...up.map((f) => el("div", { class: f.result === "refused" ? "cs-bad" : f.result === "read" ? "cs-ok" : "muted" },
    `${f.name}: ${f.result === "read" ? `อ่านแล้ว ${f.text}` : f.text}`, ...(f.problems || []).map((p) => el("div", { class: "cs-warn small", text: p })))))
    : null,
  ...(d.files.length ? d.files.slice(0, 40).map((f) => el("div", { class: "cs-log" }, el("span", { text: csDmy(f.cp_date) || csWhen(f.received_at), title: f.filename || "" }), el("span", { text: f.text })))
    : [el("p", { class: "muted small", text: "ยังไม่มีไฟล์ · ลากไฟล์ Excel จากอีเมล CP หรือ PDF ใบสั่งซื้อของ Big C มาวางที่นี่ได้" })]),
  el("div", { class: "cs-mailrow" },
    el("span", { class: `small ${d.mail.last_used_at ? "muted" : "cs-warn"}`, text: d.mail.last_used_at
      ? `IceBox อ่านอีเมลเองทุกชั่วโมง · อีเมลเข้าล่าสุด ${csWhen(d.mail.last_used_at)}`
      : d.mail.key_set ? "สร้างรหัสแล้ว แต่ยังไม่มีอีเมลเข้ามา · ตรวจว่าวางสคริปต์ใน Gmail และกด install แล้ว"
        : "ยังไม่ได้ตั้งค่าให้ IceBox อ่านอีเมลเอง · ตอนนี้ต้องวางไฟล์เอง" }),
    el("span", { class: "grow" }),
    d.owner ? el("button", { class: "btn small", type: "button", text: "ตั้งค่าอ่านอีเมล", onclick: csMailDialog }) : null));
  mail.addEventListener("dragover", (e) => { e.preventDefault(); mail.classList.add("cs-over"); });
  mail.addEventListener("dragleave", () => mail.classList.remove("cs-over"));
  mail.addEventListener("drop", (e) => { e.preventDefault(); mail.classList.remove("cs-over"); csUpload([...e.dataTransfer.files]); });
  return el("div", {}, kpis, el("div", { class: "cs-cols" }, el("div", {}, waiting, changes), el("div", {}, mail)));
}

async function csUpload(files) {
  if (!files.length) return;
  const fd = new FormData();
  files.forEach((f) => fd.append("files", f));
  try {
    const res = await fetch("/api/sales-routes/chain-stores/upload", { method: "POST", body: fd, headers: { "X-App-Token": state.token } });
    const out = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(out.detail || `อ่านไฟล์ไม่สำเร็จ (HTTP ${res.status})`);
    cs_.upload = out.files;
  } catch (err) { alert(err.message); return; }
  await csLoad();
}

// ------------------------------------------------------------------ where a branch is (owner, 24 Dec 2026: CP's picture in a popup was "bad design")
// A real map with the branch's pin (the map of เส้นทางรถ: Google Maps when the server has a key, else OpenStreetMap), the coordinates
// as numbers with a Google Maps link, and -- for the owner -- the trucks whose stored GPS routes pass closest, each with its รถสาย, so
// the รถสาย to give a new branch to can be picked from here. CP's own picture stays one small link away. A point an AI read off that
// picture is marked รอยืนยัน until the owner confirms it.
const CS_LL_FROM = { mail: "จากอีเมลของ Big C", cp_map: "อ่านจากรูปแผนที่ของ CP", typed: "เจ้าของใส่เอง" };

async function csMapEngine(box, owner) {
  const kind = owner ? await gpPickEngine() : "leaflet";             // the Google key is handed to the owner only
  if (kind === "google" && !gp.googleFailed) {
    try { return gpGoogleEngine(await gpLoadGoogle(gp.googleKey), box); } catch (err) { box.replaceChildren(); box.removeAttribute("style"); }
  }
  return gpLeafletEngine(await gpLoadLeaflet(), box);
}

async function csMap(s) {
  let map = null, url = null, closed = false;
  const close = () => { closed = true; if (map) { try { map.destroy(); } catch (e) { /* half-made */ } } if (url) URL.revokeObjectURL(url); dlg.close(); dlg.remove(); };
  const body = el("div", { class: "cs-mapbody" }, el("p", { class: "muted", text: "กำลังโหลด…" }));
  const dlg = el("dialog", { class: "ss-dialog cs-mapdlg" }, el("div", { class: "ss-dlg-head" },
    el("h3", {}, "ตำแหน่งร้าน ", csChip(s.chain), " ", s.code ? `${s.code} ` : "", s.name),
    el("button", { class: "btn small", type: "button", text: "ปิด", onclick: () => close() })), body);
  dlg.addEventListener("cancel", (e) => { e.preventDefault(); close(); });
  document.body.append(dlg);
  dlg.showModal();

  const cpPicture = async (box) => {                                  // CP's own picture, asked for only when it is wanted
    fill(box, el("p", { class: "muted small", text: "กำลังโหลดรูป…" }));
    try {
      if (!url) {
        const res = await fetch(`/api/sales-routes/chain-stores/${s.id}/map`, { headers: { "X-App-Token": state.token } });
        if (!res.ok) throw new Error("โหลดรูปแผนที่ไม่ได้");
        url = URL.createObjectURL(await res.blob());
      }
      if (!closed) fill(box, el("img", { class: "cs-mapimg", src: url, alt: "รูปแผนที่จาก CP" }));
    } catch (err) { fill(box, el("p", { class: "cs-bad small", text: err.message })); }
  };

  const paint = async (p) => {
    if (closed) return;
    if (map) { try { map.destroy(); } catch (e) { /* half-made */ } map = null; }
    const has = p.lat != null;
    const mapBox = el("div", { class: "cs-mapbox" });
    const picBox = el("div", { class: "cs-picbox", hidden: true });
    const nearBox = el("div", { class: "cs-near" });
    const save = async (payload, btn) => {
      if (btn) btn.disabled = true;
      try {
        const next = await csPost(`${s.id}/place`, payload);
        if (cs_.data) { const row = cs_.data.stores.find((x) => x.id === s.id); if (row) { row.has_ll = next.lat != null; row.ll_wait = !next.confirmed; } }
        await paint(next);
      } catch (err) { alert(err.message); if (btn) btn.disabled = false; }
    };
    const pointIn = el("input", { type: "text", class: "cs-llin", autocomplete: "off", placeholder: "วางพิกัด เช่น 14.575894, 100.792270 หรือลิงก์ Google Maps",
      "aria-label": "พิกัดหรือลิงก์ Google Maps" });
    const pointForm = el("form", { class: "cs-llform", hidden: has, onsubmit: (e) => { e.preventDefault(); if (pointIn.value.trim()) save({ point: pointIn.value.trim() }, e.submitter); } },
      pointIn, el("button", { class: "btn primary", type: "submit", text: "บันทึกพิกัด" }));
    const copy = el("button", { class: "btn small", type: "button", text: "คัดลอก", onclick: async () => {
      try { await navigator.clipboard.writeText(p.text); copy.textContent = "คัดลอกแล้ว"; } catch (e) { /* no clipboard: the text can be selected */ }
    } });
    const side = el("div", { class: "cs-mapside" },
      el("div", { class: "cs-llcard" },
        el("div", { class: "muted small", text: "พิกัด" }),
        has ? el("div", { class: "cs-llrow" }, el("span", { class: "cs-ll", text: p.text }), copy) : el("div", { class: "cs-llnone", text: "ยังไม่มีพิกัดของร้านนี้" }),
        has ? el("div", { class: "cs-llparts" }, el("span", {}, el("span", { class: "muted small", text: "ละติจูด " }), el("b", { text: p.lat.toFixed(6) })),
          el("span", {}, el("span", { class: "muted small", text: "ลองจิจูด " }), el("b", { text: p.lng.toFixed(6) }))) : null,
        has ? el("div", { class: "cs-llfrom small" }, el("span", { class: "muted", text: CS_LL_FROM[p.from] || "" }),
          p.confirmed ? null : el("span", { class: "badge warn", text: "รอยืนยัน" })) : null,
        has && !p.confirmed ? el("p", { class: "cs-warn small", text: p.owner
          ? "พิกัดนี้ระบบอ่านจากตัวเลขในรูปของ CP · เทียบกับรูปแล้วกดยืนยัน หรือแก้ให้ถูก"
          : "พิกัดนี้ระบบอ่านจากตัวเลขในรูปของ CP · รอเจ้าของยืนยัน" }) : null,
        p.address ? el("div", { class: "muted small", text: p.address }) : null,
        el("div", { class: "cs-llacts" },
          has ? el("a", { class: "btn primary", href: p.maps_url, target: "_blank", rel: "noopener noreferrer", text: "เปิดใน Google Maps" }) : null,
          has && p.owner && !p.confirmed ? el("button", { class: "btn", type: "button", text: "ยืนยันพิกัด", onclick: (e) => save({ confirm: true }, e.target) }) : null,
          has && p.owner ? el("button", { class: "btn small", type: "button", text: "แก้พิกัด", onclick: () => { pointForm.hidden = !pointForm.hidden; if (!pointForm.hidden) pointIn.focus(); } }) : null,
          p.has_map ? el("button", { class: "cs-map", type: "button", text: "รูปแผนที่จาก CP", onclick: () => {
            picBox.hidden = !picBox.hidden;
            if (!picBox.hidden) cpPicture(picBox);
          } }) : null),
        p.owner ? pointForm : null,
        !has && !p.owner ? el("p", { class: "muted small", text: "เจ้าของใส่พิกัดของร้านนี้ได้จากหน้านี้" }) : null),
      picBox, nearBox);
    fill(body, has ? mapBox : (p.has_map ? el("div", { class: "cs-mapbox cs-nomap" }) : el("div", { class: "cs-mapbox cs-nomap" },
      el("p", { class: "muted", text: "ยังไม่มีพิกัด จึงยังแสดงแผนที่ไม่ได้" }))), side);
    if (!has) {
      if (p.has_map) { picBox.hidden = true; cpPicture(body.firstChild); }   // no point yet: CP's picture is all there is to show
      return;
    }
    const at = [p.lat, p.lng];
    let layer = null;
    try {
      map = await csMapEngine(mapBox, p.owner);
      if (closed) { map.destroy(); map = null; return; }
      layer = map.group();
      map.show(layer, true);
      map.marker(layer, at, { node: el("span", { class: "gp-target" }), title: s.name, z: 900,
        popup: el("div", { class: "gp-pop" }, el("strong", { text: `${s.code || ""} ${s.name}`.trim() }), el("div", { class: "muted", text: p.text })) });
      map.view(at, 15);
    } catch (err) {
      fill(mapBox, el("p", { class: "cs-bad small", text: `โหลดแผนที่ไม่สำเร็จ (${err.message}) · ใช้ปุ่ม เปิดใน Google Maps แทนได้` }));
      map = null;
    }
    if (!p.owner) return;

    // the trucks that pass closest (the owner's: it is read from the trucks' GPS)
    fill(nearBox, el("h4", { class: "cs-h4", text: "รถสายที่วิ่งผ่านใกล้ที่สุด" }), el("p", { class: "muted small", text: "กำลังเทียบกับเส้นทาง GPS ที่เก็บไว้… (ครั้งแรกอาจใช้เวลาราว 10 วินาที)" }));
    let r;
    try { r = await api(`/api/sales-routes/chain-stores/${s.id}/near`); } catch (err) {
      if (!closed) fill(nearBox, el("h4", { class: "cs-h4", text: "รถสายที่วิ่งผ่านใกล้ที่สุด" }), el("p", { class: "cs-bad small", text: err.message }));
      return;
    }
    if (closed) return;
    const trucks = (r.trucks || []).filter((t) => t.pass_days > 0 || t.closest_m <= 2000).slice(0, 8);
    const waiting = s.status === "waiting";
    const row = (t) => {
      const share = t.days_driven ? t.pass_days / t.days_driven : 0;
      const road = t.road ? (t.road.on_route ? "อยู่บนเส้นทาง" : `อ้อม +${gpM(t.road.detour_m)} · ${t.road.detour_min} นาที`) : "";
      const times = (t.times || []).map((x) => x.at).join(", ");
      return el("div", { class: `cs-nrow${t.route ? "" : " far"}` },
        el("div", { class: "cs-ntruck" }, el("strong", { text: t.route ? `รถ ${t.route.truck_no}` : gpTruckName(t) }),
          el("div", { class: "muted small", text: t.route ? [t.route.name, t.route.driver].filter(Boolean).join(" · ") : "ไม่มีใบงานรถสาย" })),
        el("div", { class: "cs-npass" },
          t.pass_days ? el("span", { class: `badge ${share >= 0.6 ? "ok" : "warn"}`, text: `ผ่าน ${t.pass_days} จาก ${t.days_driven} วัน` }) : el("span", { class: "badge", text: "ไม่ผ่านในระยะ 500 ม." }),
          el("div", { class: "small" }, el("b", { text: `ใกล้สุด ${gpM(t.closest_m)}` }), times ? el("span", { class: "muted", text: ` · ราว ${times}` }) : null),
          road ? el("div", { class: "muted small", text: road }) : null),
        waiting && t.route ? el("button", { class: "btn small", type: "button", text: "เลือกรถนี้", title: "เลือกรถสายนี้ในแถวของร้าน แล้วกด เพิ่มเข้าใบงาน",
          onclick: () => { cs_.picks[s.id] = String(t.route.id); close(); csPaint(); } }) : el("span", {}));
    };
    fill(nearBox, el("h4", { class: "cs-h4", text: "รถสายที่วิ่งผ่านใกล้ที่สุด" }),
      el("p", { class: "muted small", text: `จากเส้นทาง GPS ${csDmy(r.since)} ถึง ${csDmy(r.until)} · ผ่าน คือเข้าใกล้ร้านในระยะ ${gpM(r.radius)} · เวลาเป็นค่าประมาณ` }),
      ...(trucks.length ? trucks.map(row) : [el("p", { class: "muted small", text: "ไม่มีรถคันไหนวิ่งเข้าใกล้ร้านนี้ในระยะ 2 กม." })]),
      el("a", { class: "small", href: `#gps=near/${p.lat.toFixed(6)},${p.lng.toFixed(6)}/30/500`, text: "ดูละเอียดในหน้า ค้นหาจุด", onclick: () => close() }));
    if (!map || !layer) return;
    const pts = [at];
    const ring = gpNearRing(p.lat, p.lng, r.radius || 500);
    map.line(layer, ring, { color: gpCssVar("--gp-ring", "#e8590c"), opacity: 0.7, weight: 2 });
    pts.push(...ring);
    trucks.forEach((t) => {
      const q = [gpNum(t.point && t.point[0]), gpNum(t.point && t.point[1])];
      if (q[0] == null || q[1] == null) return;
      pts.push(q);
      map.line(layer, [q, at], { color: gpCssVar("--gp-ring", "#e8590c"), opacity: 0.35, weight: 1 });
      map.marker(layer, q, { node: el("span", { class: `gp-npin${t.pass_days ? "" : " far"}`, text: String((t.route && t.route.truck_no) || t.truck || "?") }),
        title: t.route ? `รถ ${t.route.truck_no} ${t.route.name || ""}` : gpTruckName(t), rise: true, z: t.pass_days ? 400 : 0,
        popup: el("div", { class: "gp-pop" }, el("strong", { text: t.route ? `รถ ${t.route.truck_no} ${t.route.name || ""}` : gpTruckName(t) }),
          el("div", { text: t.pass_days ? `ผ่าน ${t.pass_days} จาก ${t.days_driven} วันที่วิ่ง` : "ไม่ผ่านในรัศมี" }),
          el("div", { class: "muted", text: `ใกล้สุด ${gpM(t.closest_m)}` })) });
    });
    if (pts.length > 1) map.fit(pts, 28, 16);
  };

  try { await paint(await api(`/api/sales-routes/chain-stores/${s.id}/place`)); } catch (err) { if (!closed) fill(body, el("p", { class: "cs-bad", text: err.message })); }
}

// ------------------------------------------------------------------ one branch: what it is, its history, what can be done
async function csHistory(storeId) {
  let h;
  try { h = await api(`/api/sales-routes/chain-stores/${storeId}/history`); } catch (err) { alert(err.message); return; }
  const s = h.store, d = cs_.data;
  const close = () => { dlg.close(); dlg.remove(); };
  const fact = (label, value) => (value ? el("div", { class: "cs-fact" }, el("span", { class: "muted small", text: label }), el("span", {}, value)) : null);
  const act = async (fn) => { try { await fn(); } catch (err) { alert(err.message); return; } close(); await csLoad(); };
  const foot = [];
  if (s.status === "waiting" || s.status === "dropped" || s.status === "dismissed") {
    const sel = csRouteSelect(d, "");
    foot.push(sel, el("button", { class: "btn primary", type: "button", text: s.status === "dropped" ? "เพิ่มเข้าใบงานอีกครั้ง" : "เพิ่มเข้าใบงาน", onclick: () => {
      if (!sel.value) { alert("เลือกรถสาย"); return; }
      act(() => csPost("assign", { store_id: s.id, route_id: Number(sel.value) }));
    } }));
  }
  if (s.status === "waiting") foot.unshift(el("button", { class: "btn", type: "button", text: "ไม่ส่งร้านนี้", onclick: () => {
    const note = prompt(`ไม่ส่ง "${s.sheet_name}" — เหตุผล (ไม่ใส่ก็ได้)`, "");
    if (note === null) return;
    act(() => csPost("dismiss", { store_id: s.id, on: true, note }));
  } }), el("span", { class: "grow" }));
  if (s.status === "dismissed") foot.unshift(el("button", { class: "btn", type: "button", text: "นำกลับเข้ารายการรอ", onclick: () => act(() => csPost("dismiss", { store_id: s.id, on: false })) }), el("span", { class: "grow" }));
  if (s.status === "dropped") foot.unshift(el("span", { class: "grow" }));
  if (s.status === "on_sheet") foot.push(el("span", { class: "grow" }),
    el("button", { class: "btn", type: "button", text: `เปิดใบงาน รถ ${s.route.truck_no}`, onclick: () => { close(); goHash(`#sales-sheets/${s.route.id}/customers`); } }));
  const dlg = el("dialog", { class: "ss-dialog cs-histdlg" },
    el("div", { class: "ss-dlg-head" }, el("h3", {}, csChip(s.chain), " ", s.code ? `${s.code} ` : "", s.name), el("button", { class: "btn small", type: "button", text: "ปิด", onclick: close })),
    el("div", { class: "cs-facts" }, fact("สถานะ", el("span", {}, ...csStatus(s))), fact("ชื่อในใบงาน", s.sheet_name),
      fact(s.status === "dropped" ? "รถสายเดิม" : "รถสาย", s.route ? `รถ ${s.route.truck_no} ${s.route.name || ""} · ลำดับ ${s.seq}${s.route.driver ? ` · ${s.route.driver}` : ""}` : ""),
      fact("แพ็ค", csPack(s) ? `${csPack(s)} บาท · วางบิล` : ""), fact("วันที่เปิดร้าน", [csDmy(s.open_date), s.prev_open_date ? ` (เลื่อนจาก ${csDmy(s.prev_open_date)})` : ""].join("")),
      fact("ส่งสินค้าเข้าร้าน", csDmy(s.deliver_date)), fact("ที่ตั้ง", [(s.place || {}).address, csPlace(s)].filter(Boolean).join(" ")),
      s.has_map || s.has_ll || d.owner ? fact("แผนที่", el("button", { class: "cs-map", type: "button", text: s.has_map || s.has_ll ? "ดูแผนที่" : "ใส่พิกัด", onclick: () => { close(); csMap(s); } })) : null),
    el("h4", { class: "cs-h4", text: "ประวัติ" }),
    el("div", { class: "cs-hist" }, ...(h.lines.length ? h.lines.map((x) => el("div", { class: "cs-log" }, el("span", { text: csWhen(x.at) }),
      el("span", {}, x.text, x.who ? el("span", { class: "muted small", text: ` · ${x.who}` }) : null))) : [el("p", { class: "muted small", text: "ยังไม่มีประวัติ" })])),
    foot.length ? el("div", { class: "ss-dlg-foot cs-foot" }, ...foot) : null);
  document.body.append(dlg);
  dlg.showModal();
}

// ------------------------------------------------------------------ a branch into the pool or onto a sheet
// The form of ร้านสาขา. With `route` (inside เพิ่มลูกค้า of that driver's sheet) the branch goes onto that sheet: a waiting branch is
// clicked from the pool, or a new one is typed. Without it (the tabs' "+ เพิ่มสาขา") the office picks a รถสาย or leaves it waiting.
function csBranchForm({ route, lastSeq, onDone, onCancel }) {
  const d = cs_.data;
  const st = { chain: "7-11", pick: null, checked: null, timer: null };
  const box = el("div", { class: "cs-form" });
  const code = el("input", { type: "text", inputmode: "numeric", maxlength: "6", autocomplete: "off" });
  const name = el("input", { type: "text", maxlength: "90", autocomplete: "off" });
  const sheet = el("input", { type: "text", maxlength: "120" });
  const seq = el("input", { type: "number", min: "1" });
  const pack = el("input", { type: "text", inputmode: "decimal" });
  const openDate = el("input", { type: "date" });
  const routeSel = route ? null : csRouteSelect(d, "", "ยังไม่จัดรถสาย (รอในรายการ)");
  const line = el("p", { class: "cs-check small", hidden: true });
  const msg = el("p", { class: "error small", hidden: true });
  const chips = el("div", { class: "cs-chs" }), picks = el("div", { class: "cs-picks" });
  const f = (label, input, cls = "") => el("label", { class: `ss-f ${cls}` }, el("span", { class: "small muted", text: label }), input);
  const chainOf = () => d.chains.find((c) => c.key === st.chain);
  const prefix = { "7-11": "7-11", bigc: "Big C", lotus: "Lotus's", cj: "CJx" };
  const built = () => {
    const n = name.value.trim().replace(/\s+/g, " "), c = code.value.trim();
    if (!n || !c) return "";
    const p = prefix[st.chain], has = n.toLowerCase().startsWith(p.toLowerCase());
    return `${has ? "" : `${p} `}${st.chain === "7-11" ? n.replace(/^PTTOR\b\s*/i, "ปตท. ") : n} (รหัสสาขา ${c})`;
  };
  const routeId = () => (route ? route.id : Number(routeSel.value) || null);
  const nextSeq = () => {
    const rid = routeId();
    if (!rid) return "";
    const mine = d.stores.filter((s) => s.status === "on_sheet" && s.route && s.route.id === rid && s.chain === st.chain).map((s) => s.seq);
    if (mine.length) return Math.max(...mine) + 1;
    return route && lastSeq ? lastSeq + 1 : "";
  };
  const paint = () => {
    const c = chainOf(), wait = d.stores.filter((s) => s.status === "waiting" && s.chain === st.chain);
    fill(chips, ...d.chains.map((x) => {
      const n = d.stores.filter((s) => s.status === "waiting" && s.chain === x.key).length;
      return el("button", { type: "button", class: `cs-chp${x.key === st.chain ? " cs-on" : ""}`, onclick: () => { st.chain = x.key; st.pick = null; st.checked = null; line.hidden = true; paint(); } },
        x.label, route && n ? el("i", { text: n }) : null);
    }));
    fill(picks, ...(route ? (wait.length ? wait.map((s) => el("button", { type: "button", class: `cs-pk${st.pick === s.id ? " cs-on" : ""}`,
      onclick: () => { st.pick = st.pick === s.id ? null : s.id; sheet.value = s.sheet_name; paint(); } },
    el("i", { class: "cs-rd" }), el("b", { text: s.code }), el("span", {}, el("span", { class: "cs-nm", text: s.name }), el("span", { class: "muted small", text: ` ${csPlace(s)}` })), csDays(s)))
      : [el("p", { class: "muted small cs-empty", text: `ไม่มีสาขา ${c.label} ที่รอจัดรถสาย · พิมพ์สาขาใหม่ด้านล่าง` })]) : []));
    typed.hidden = !!st.pick;
    sheetF.hidden = false;
    sheet.readOnly = !st.pick;
    sheet.classList.toggle("cs-ro", !st.pick);
    if (!st.pick) sheet.value = built();
    seq.placeholder = String(nextSeq() || "ต่อท้าย");
    if (st.packFor !== st.chain) { pack.value = c.prices && c.prices.pack ? fmtMoney(c.prices.pack) : ""; st.packFor = st.chain; }
    pack.readOnly = c.fixed;
    pack.classList.toggle("cs-ro", c.fixed);
    packNote.textContent = c.fixed ? "" : "ราคา CJ ต่างกันแต่ละร้าน แก้ได้";
    seqF.hidden = !routeId();
    openF.hidden = !!route || !!routeId();
    saveBtn.textContent = routeId() ? (route ? "เพิ่มลูกค้า" : "เพิ่มเข้าใบงาน") : "เพิ่มเข้ารายการรอ";
  };
  const check = () => {
    clearTimeout(st.timer);
    st.checked = null;
    if (!st.pick) sheet.value = built();
    const c = code.value.trim();
    if (!/^\d{3,6}$/.test(c)) { line.hidden = !c; line.className = "cs-check small cs-bad"; line.textContent = c ? "รหัสสาขาเป็นตัวเลข 3-6 หลัก" : ""; return; }
    st.timer = setTimeout(async () => {
      try {
        const r = await api(`/api/sales-routes/chain-stores/check?chain=${encodeURIComponent(st.chain)}&code=${encodeURIComponent(c)}`);
        if (code.value.trim() !== c) return;
        st.checked = r.ok;
        line.hidden = false; line.className = `cs-check small ${r.ok ? "cs-ok" : "cs-bad"}`; line.textContent = r.text;
      } catch (err) { /* the save checks again */ }
    }, 250);
  };
  code.addEventListener("input", () => { code.value = code.value.replace(/\D/g, ""); check(); });
  name.addEventListener("input", () => { if (!st.pick) sheet.value = built(); });
  if (routeSel) routeSel.addEventListener("change", paint);
  const typed = el("div", { class: "cs-typed" }, el("div", { class: "cs-gc" }, f("รหัสสาขา *", code), f("ชื่อสาขา *", name)), line);
  const sheetF = f("ชื่อในใบงาน (ใส่ให้เอง)", sheet, "wide");
  const seqF = f("ลำดับในสาย", seq);
  const openF = f("วันที่เปิดร้าน (ถ้ารู้)", openDate);
  const packNote = el("span", { class: "muted small" });
  const save = async () => {
    msg.hidden = true;
    const rid = routeId();
    let call;
    if (st.pick) call = () => csPost("assign", { store_id: st.pick, route_id: rid, seq: seq.value || null, name: sheet.value.trim() });
    else {
      if (!/^\d{3,6}$/.test(code.value.trim())) { msg.textContent = "ใส่รหัสสาขา (ตัวเลข 3-6 หลัก)"; msg.hidden = false; code.focus(); return; }
      if (!name.value.trim()) { msg.textContent = "ใส่ชื่อสาขา"; msg.hidden = false; name.focus(); return; }
      call = () => csPost("add", { chain: st.chain, code: code.value.trim(), name: name.value.trim(), route_id: rid, seq: seq.value || null,
        open_date: openDate.value || null, pack: chainOf().fixed ? null : ssN(pack.value) });
    }
    saveBtn.disabled = true;
    try { const out = await call(); onDone(out); }
    catch (err) { msg.textContent = err.message; msg.hidden = false; saveBtn.disabled = false; }
  };
  const saveBtn = el("button", { class: "btn primary", type: "button", onclick: save });
  box.append(chips, picks, typed, el("div", { class: "cs-g3" }, sheetF, routeSel ? f("รถสาย", routeSel) : null, seqF, openF,
    el("div", { class: "ss-f" }, el("span", { class: "small muted", text: "การจ่าย" }), el("input", { type: "text", value: "วางบิล", readonly: true, class: "cs-ro", tabindex: "-1" })),
    el("label", { class: "ss-f" }, el("span", { class: "small muted", text: "แพ็ค (บาท)" }), pack, packNote)),
  el("p", { class: "muted small", text: "ชื่อ ราคา และวางบิลใส่ให้เองตามร้านของเครือนั้น · ถ้ารหัสสาขาซ้ำกับร้านที่มีอยู่จะบอกว่าอยู่รถสายไหน และเพิ่มไม่ได้" }),
  msg, el("div", { class: "ss-dlg-foot" }, onCancel ? el("button", { class: "btn", type: "button", text: "ยกเลิก", onclick: onCancel }) : el("span"), el("span", { class: "grow" }), saveBtn));
  paint();
  return box;
}

// inside เพิ่มลูกค้า on a driver's sheet (salesheets.js): loads the pool first
async function csSheetForm(route, customers, onDone) {
  cs_.data = await api("/api/sales-routes/chain-stores");
  return csBranchForm({ route: { id: route.id, truck_no: route.truck_no }, lastSeq: Math.max(0, ...customers.map((x) => x.seq)), onDone });
}

function csAddDialog() {
  const close = () => { dlg.close(); dlg.remove(); };
  const dlg = el("dialog", { class: "ss-dialog cs-adddlg" }, el("div", { class: "ss-dlg-head" }, el("h3", { text: "เพิ่มสาขา" }),
    el("button", { class: "btn small", type: "button", text: "ปิด", onclick: close })),
  el("p", { class: "muted small", text: "สาขาของ Big C · Lotus's · CJ หรือ 7-11 ที่ CP ยังไม่ส่งอีเมลมา · เลือกรถสายเลย หรือปล่อยรอไว้ในรายการ" }),
  csBranchForm({ route: null, onCancel: close, onDone: async (out) => {
    close();
    if (out.truck_no) cs_.result = { ok: true, text: `เพิ่ม ${out.name} เข้าใบงาน รถ ${out.truck_no} ลำดับ ${out.seq} แล้ว` };
    await csLoad();
  } }));
  document.body.append(dlg);
  dlg.showModal();
}

// ------------------------------------------------------------------ the owner: let IceBox read the mailbox
function csMailDialog() {
  const d = cs_.data, close = () => { dlg.close(); dlg.remove(); };
  const out = el("div", {});
  const make = async (btn) => {
    if (d.mail.key_set && !confirm("สร้างรหัสใหม่? สคริปต์เดิมใน Gmail จะใช้ไม่ได้ ต้องวางสคริปต์ใหม่แทน")) return;
    btn.disabled = true;
    let r;
    try { r = await csPost("mail-key", {}); } catch (err) { alert(err.message); btn.disabled = false; return; }
    d.mail.key_set = true;
    const area = el("textarea", { class: "cs-script", readonly: true, rows: "12" });
    area.value = r.script;
    fill(out, el("p", { class: "cs-warn small", text: "สคริปต์นี้มีรหัสอยู่ข้างใน แสดงครั้งเดียว อย่าส่งให้คนอื่น" }), area,
      el("button", { class: "btn primary", type: "button", text: "คัดลอกสคริปต์", onclick: async (e) => {
        try { await navigator.clipboard.writeText(r.script); e.target.textContent = "คัดลอกแล้ว"; } catch (x) { area.select(); }
      } }),
      el("ol", { class: "cs-steps" },
        el("li", {}, "เปิด ", el("a", { href: "https://script.google.com/home/projects/create", target: "_blank", rel: "noopener", text: "script.google.com" }), " ด้วย Gmail ที่ได้รับอีเมลจาก CP และ Big C (รวมอีเมลที่ส่งต่อมา) · ถ้าเคยวางสคริปต์ไว้แล้ว เปิดโปรเจ็กต์เดิมได้เลย"),
        el("li", { text: "ลบโค้ดที่มีอยู่ทั้งหมด แล้ววางสคริปต์ที่คัดลอกไว้ กดบันทึก" }),
        el("li", { text: "เลือกฟังก์ชัน install ที่แถบด้านบน แล้วกด Run (เรียกใช้)" }),
        el("li", { text: "Google จะถามสิทธิ์ ให้กดอนุญาต (อ่าน Gmail และส่งไฟล์มาที่ IceBox)" }),
        el("li", { text: "เสร็จแล้ว IceBox จะได้อีเมล Pre-Opening Data ของ CP และ PO New Store ของ Big C ทุกชั่วโมง รวมอีเมลเก่า 200 วัน" })));
  };
  const dlg = el("dialog", { class: "ss-dialog cs-maildlg" }, el("div", { class: "ss-dlg-head" }, el("h3", { text: "ให้ IceBox อ่านอีเมลร้านเปิดใหม่เอง" }),
    el("button", { class: "btn small", type: "button", text: "ปิด", onclick: () => { close(); csLoad(); } })),
  el("p", { class: "small", text: "สคริปต์เล็ก ๆ ใน Gmail ของเจ้าของจะส่งไฟล์ Excel ของอีเมล Pre-Opening Data (CP ALL) และไฟล์ PDF กับข้อความของอีเมล PO New Store (Big C) มาที่ IceBox ทุกชั่วโมง ไม่อ่านอีเมลอื่น ไม่แก้ ไม่ลบอะไรใน Gmail" }),
  el("p", { class: "muted small", text: "สคริปต์ที่สร้างก่อน 24/12/2026 อ่านเฉพาะอีเมลของ CP · ถ้าต้องการให้อ่านของ Big C ด้วย ให้สร้างรหัสและสคริปต์ใหม่แล้ววางแทนของเดิม" }),
  el("p", { class: "muted small", text: d.mail.key_set ? `ตั้งค่าไว้แล้ว${d.mail.last_used_at ? ` · อีเมลเข้าล่าสุด ${csWhen(d.mail.last_used_at)}` : " · ยังไม่มีอีเมลเข้ามา"}` : "ยังไม่ได้ตั้งค่า" }),
  el("button", { class: "btn", type: "button", text: d.mail.key_set ? "สร้างรหัสและสคริปต์ใหม่" : "สร้างรหัสและสคริปต์", onclick: (e) => make(e.target) }), out);
  document.body.append(dlg);
  dlg.showModal();
}
