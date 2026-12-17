"use strict";

// แชทลูกค้า (#oa, owner only; owner 17 Dec 2026, mockup line-oa/chat_page_mockup.png approved): the วารีเทพ LINE OA's customers.
// The bot answers from คลังคำตอบ; what it cannot answer, and the orders it takes down, wait here (รอคุณตอบ / ออเดอร์ใหม่). The owner's
// answer is pushed to the customer in LINE and, ticked, kept in คลังคำตอบ so the bot answers it next time. Server: app/line_oa.py.
// Owner only: no entry in app/users.py MENUS (applyMe hides the menu from a staff sign-in) and every /api/oa* endpoint is _check_owner.
//   #oa              the page
//   #oa/chat=<uid>   the page with that customer's whole chat open on the right

const oa = { data: null, chat: null, uid: null, kbFilter: "", kbEdit: null, kbNew: false };
const OA_JSON = { "Content-Type": "application/json" };
const OA_PRODUCTS = [["yai", "หลอดใหญ่"], ["bod", "หลอดบด"], ["lek", "หลอดเล็ก"]];
const OA_STATUS = { waiting: ["รอคุณ", "urgent"], order: ["ออเดอร์", "shop"], answered: ["บอทตอบแล้ว", "ok"], owner: ["คุณคุยเอง", ""], new: ["ใหม่", ""] };

async function openOa(sub = "") {
  showView("oa");
  showErr("oaError", "");
  const m = /^chat=(.+)$/.exec(sub || "");
  oa.uid = m ? m[1] : null;
  if (!oa.data) fill($("oaBody"), el("p", { class: "muted", text: "กำลังโหลด…" }));
  try {
    oa.data = await api("/api/oa");
    oa.chat = oa.uid ? await api(`/api/oa/chat/${encodeURIComponent(oa.uid)}`) : null;
  } catch (err) { showErr("oaError", `โหลดไม่สำเร็จ: ${err.message}`); return; }
  oaRender();
}

// after a change: read again and draw, staying where the page is scrolled
async function oaReload() {
  try {
    oa.data = await api("/api/oa");
    oa.chat = oa.uid ? await api(`/api/oa/chat/${encodeURIComponent(oa.uid)}`) : null;
  } catch (err) { showErr("oaError", `โหลดไม่สำเร็จ: ${err.message}`); return; }
  oaRender();
}
const oaBe = (iso) => { if (!iso) return ""; const [y, m, d] = iso.slice(0, 10).split("-"); return `${d}/${m}/${Number(y) + 543}`; };
const oaWhen = (iso) => {
  if (!iso) return "";
  const t = new Date(iso);
  const d = t.toLocaleDateString("en-CA", { timeZone: "Asia/Bangkok" });
  return `${oaBe(d)} ${t.toLocaleTimeString("th-TH", { timeZone: "Asia/Bangkok", hour: "2-digit", minute: "2-digit" })}`;
};
const oaMap = (lat, lng) => `https://www.google.com/maps?q=${lat},${lng}`;

function oaToggle(on, label, onclick, small = false) {
  return el("button", { class: `oa-tog${on ? " on" : ""}${small ? " sm" : ""}`, type: "button", role: "switch", "aria-checked": on ? "true" : "false",
    "aria-label": label, title: label, onclick });
}

function oaRender() {
  const d = oa.data;
  $("oaBotLabel").textContent = d.bot_on ? "เปิด" : "ปิด";
  $("oaBotLabel").className = d.bot_on ? "oa-on" : "muted";
  fill($("oaBotSwitch"), oaToggle(d.bot_on, "บอทตอบอัตโนมัติ", () => oaSetBot(!d.bot_on)));
  const s = d.stats;
  const notes = [];
  if (!d.ready) notes.push(el("div", { class: "card note" }, el("span", {}, el("b", { text: "ยังไม่ได้เชื่อม LINE OA " }),
    "ตั้ง LINE_OA_CHANNEL_SECRET และ LINE_OA_ACCESS_TOKEN ใน Railway แล้วตั้ง Webhook URL เป็น ",
    el("code", { text: `${location.origin}/api/line-oa/webhook` }))));
  if (!d.ai) notes.push(el("div", { class: "card note" }, el("span", { text: "ยังไม่ได้ตั้งค่า ANTHROPIC_API_KEY บอทจะตอบได้แค่ข้อความรอ และส่งทุกคำถามมาให้คุณ" })));
  fill($("oaBody"),
    ...notes,
    el("div", { class: "oa-stats" },
      oaStat("รอคุณตอบ", s.open, s.open ? "bad" : ""),
      oaStat("ออเดอร์ / รถสายใหม่", s.orders, ""),
      oaStat(`บอทตอบเอง (รอบ ${oaBe(s.since)})`, `${s.bot_only} / ${s.chats}`, s.chats ? "ok" : ""),
      oaStat("คำตอบในคลัง", s.kb, ""),
      oaNotify()),
    el("div", { class: "oa-grid" },
      el("div", {}, oaAsksCard(), oaOrdersCard()),
      oa.chat ? oaChatCard() : oaConvsCard()),
    oaKbCard());
}

function oaStat(label, value, tone) {
  return el("div", { class: `oa-stat ${tone}` }, el("span", { class: "muted small", text: label }), el("b", { text: String(value) }));
}

function oaNotify() {
  const d = oa.data;
  const box = el("div", { class: "oa-stat oa-notify" }, el("span", { class: "muted small", text: "แจ้งเตือนทาง LINE (กลางวัน)" }));
  if (d.notify) {
    box.append(el("div", { class: "row" }, el("b", { class: "oa-on", text: "เชื่อมแล้ว" }),
      el("button", { class: "btn small", type: "button", text: "ยกเลิก", onclick: async () => {
        try { await api("/api/oa/notify", { method: "DELETE" }); oaReload(); } catch (err) { showErr("oaError", err.message); }
      } })));
  } else {
    const out = el("span", { class: "small" });
    box.append(el("div", { class: "row" }, el("button", { class: "btn small", type: "button", text: "ขอรหัสเชื่อม", onclick: async () => {
      try {
        const c = await api("/api/oa/notify/code", { method: "POST" });
        fill(out, "ส่ง ", el("b", { text: c.code }), ` ใน LINE งานของคุณไปที่ LINE OA วารีเทพ ภายใน ${c.minutes} นาที`);
      } catch (err) { showErr("oaError", err.message); }
    } }), out));
  }
  return box;
}

async function oaSetBot(on, uid = null) {
  try {
    await api(uid ? `/api/oa/chat/${encodeURIComponent(uid)}/bot` : "/api/oa/bot", { method: "PUT", headers: OA_JSON, body: JSON.stringify({ on }) });
    oaReload();
  } catch (err) { showErr("oaError", err.message); }
}

// ------------------------------------------------------------------ what waits for the owner
function oaBubble(m) {
  const own = m.direction !== "in";
  const by = m.direction === "bot" ? "บอท" : m.direction === "owner" ? "คุณ" : "";
  const body = m.kind === "location" && m.lat != null
    ? el("a", { class: "oa-pin", href: oaMap(m.lat, m.lng), target: "_blank", rel: "noopener", text: `${m.text || "[ตำแหน่ง]"} (ดูแผนที่)` })
    : document.createTextNode(m.text || "");
  return el("div", { class: `oa-bub ${own ? "b" : "c"}${m.sent_ok === false ? " fail" : ""}` },
    by ? el("span", { class: "by", text: m.sent_ok === false ? `${by} · ส่งไม่สำเร็จ` : by }) : null, body);
}

// status null (an order card before ยืนยัน / รับไม่ได้ is pressed): the message is sent and the order stays open
function oaAnswerBox(a, { placeholder, status = "answered", prefill = "" }) {
  const ta = el("textarea", { placeholder, rows: "2" });
  ta.value = prefill;
  const keep = el("input", { type: "checkbox" });
  const q = el("input", { type: "text", value: a.question || "", "aria-label": "เก็บเป็นคำถาม" });
  const err = el("p", { class: "error", hidden: true });
  const send = async (st) => {
    err.hidden = true;
    if (!ta.value.trim()) { ta.focus(); return; }
    try {
      if (!st) await api(`/api/oa/chat/${encodeURIComponent(a.user_id)}/send`, { method: "POST", headers: OA_JSON, body: JSON.stringify({ text: ta.value }) });
      else await api(`/api/oa/asks/${a.id}/answer`, { method: "POST", headers: OA_JSON,
        body: JSON.stringify({ text: ta.value, status: st, keep: keep.checked, kb_question: q.value }) });
      oaReload();
    } catch (e) { err.textContent = e.message; err.hidden = false; }
  };
  const pick = () => ta.dataset.status || status;
  ta.addEventListener("keydown", (e) => { if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) send(pick()); });
  const dismiss = el("button", { class: "btn", type: "button", text: "ไม่ต้องตอบ", onclick: async () => {
    try { await api(`/api/oa/asks/${a.id}/dismiss`, { method: "POST" }); oaReload(); } catch (e) { err.textContent = e.message; err.hidden = false; }
  } });
  const parts = [el("div", { class: "oa-ans" }, ta, el("div", { class: "row" },
    el("button", { class: "btn primary", type: "button", text: "ส่ง", title: "ส่งถึงลูกค้าใน LINE (Ctrl+Enter)", onclick: () => send(pick()) }), dismiss)), err];
  if (a.kind === "question") {
    const label = el("label", { class: "oa-keep" }, keep, " เก็บเข้าคลังคำตอบ เป็นคำถาม:", q);
    keep.addEventListener("change", () => { q.disabled = !keep.checked; });
    keep.checked = true;
    parts.push(label);
  }
  return { node: el("div", {}, ...parts), ta };
}

function oaAsksCard() {
  const asks = oa.data.asks.filter((a) => a.kind === "question");
  const card = el("div", { class: "card" }, el("h2", { text: `รอคุณตอบ (${asks.length})` }));
  if (!asks.length) { card.append(el("p", { class: "muted", text: "ไม่มีคำถามค้าง" })); return card; }
  for (const a of asks) {
    card.append(el("div", { class: "oa-q" },
      el("div", { class: "oa-qtop" }, el("a", { class: "oa-who", href: `#oa/chat=${encodeURIComponent(a.user_id)}`, text: a.display_name || "ลูกค้า" }),
        el("span", { class: "muted small", text: oaWhen(a.created_at) })),
      ...a.chat.map(oaBubble),
      oaNear(a),
      oaAnswerBox(a, { placeholder: "พิมพ์คำตอบ ส่งถึงลูกค้าใน LINE ทันที" }).node));
  }
  return card;
}

function oaNear(a) {
  const n = a.near;
  if (!n) return null;
  const link = el("a", { href: `#gps=near/${n.lat},${n.lng}`, text: "ค้นหาจุดบนเส้นทางรถ" });
  if (!n.trucks) return el("p", { class: "muted small oa-near" }, "เช็กเส้นทางรถไม่สำเร็จ · ", link);
  if (!n.trucks.length) return el("p", { class: "muted small oa-near" }, "ไม่มีรถสายผ่านใกล้ตำแหน่งนี้ (30 วันล่าสุด) · ", link);
  return el("p", { class: "small oa-near" }, el("b", { text: "รถสายที่ผ่านแถวนี้: " }),
    n.trucks.map((t) => `รถ ${t.truck || "?"}${t.branch ? ` ${t.branch}` : ""} ผ่าน ${t.pass_days}/${t.days_driven} วัน${t.at ? ` ราว ${t.at}` : ""}`).join(" · "),
    " · ", link);
}

function oaOrdersCard() {
  const orders = oa.data.asks.filter((a) => a.kind !== "question");
  const card = el("div", { class: "card" }, el("h2", { text: `ออเดอร์ใหม่ (${orders.length})` }));
  if (!orders.length) { card.append(el("p", { class: "muted", text: "ไม่มีออเดอร์ค้าง" })); return card; }
  for (const a of orders) {
    const o = a.order_info || {};
    const items = OA_PRODUCTS.filter(([k]) => o[k]).map(([k, n]) => `${n} ${o[k]}`).join(" · ");
    const rows = [
      ["วันที่ส่ง", o.date ? `${oaBe(o.date)}${o.time ? ` ${o.time}` : ""}` : (o.time || "ยังไม่ได้บอก")],
      ["ที่ส่ง", o.place || "ยังไม่ได้บอก"],
      [a.kind === "route" ? "ต่อวัน" : "สินค้า", items ? `${items} = ${o.bags} กระสอบ` : "ยังไม่ได้บอก"],
      ["ราคา", o.total ? `${o.price_per_bag} × ${o.bags} = ${fmtMoney(o.total)} บาท` : a.kind === "route" ? "ขึ้นอยู่กับพื้นที่" : "-"],
      ["เบอร์", o.phone || a.phone || "ยังไม่ได้บอก"],
    ];
    const phone = o.phone || a.phone;
    const box = oaAnswerBox(a, { placeholder: "พิมพ์ข้อความถึงลูกค้า (ออเดอร์ยังค้างไว้) หรือกดปุ่มด้านขวาให้ร่างข้อความยืนยัน / ปฏิเสธ", status: null });
    const confirm = el("button", { class: "btn primary", type: "button", text: "ยืนยันกับลูกค้า", onclick: () => {
      box.ta.dataset.status = "confirmed";
      box.ta.value = a.kind === "route" ? "ทางร้านตรวจสอบแล้ว มีรถสายผ่านแถวนั้นค่ะ จะให้รถเข้าไปส่งตั้งแต่ วันที่ … ราคากระสอบละ … บาทค่ะ"
        : `ยืนยันออเดอร์ค่ะ ${items} รวม ${o.bags || "…"} กระสอบ ส่งวันที่ ${o.date ? oaBe(o.date) : "…"}${o.total ? ` รวม ${fmtMoney(o.total)} บาท` : ""} ขอบคุณค่ะ`;
      box.ta.focus();
    } });
    const decline = el("button", { class: "btn", type: "button", text: "รับไม่ได้", onclick: () => {
      box.ta.dataset.status = "declined";
      box.ta.value = a.kind === "route" ? "ขออภัยค่ะ ตอนนี้ยังไม่มีรถสายผ่านแถวนั้นค่ะ" : "ขออภัยค่ะ วันดังกล่าวทางร้านไม่สามารถจัดส่งได้ค่ะ";
      box.ta.focus();
    } });
    card.append(el("div", { class: "oa-order" },
      el("div", { class: "oa-qtop" }, el("a", { class: "oa-who", href: `#oa/chat=${encodeURIComponent(a.user_id)}`,
        text: `${o.name || a.display_name || "ลูกค้า"} · ${a.kind === "route" ? "ลูกค้ารถสายใหม่" : "งานอีเวนต์"}` }),
        el("span", { class: "muted small", text: oaWhen(a.updated_at || a.created_at) })),
      el("div", { class: "oa-orow" },
        el("div", { class: "oa-ol" }, ...rows.flatMap(([k, v]) => [el("span", { text: k }), el("span", { text: v })])),
        el("div", { class: "oa-oact" }, el("div", { class: "row" },
          phone ? el("a", { class: "oa-icobtn", href: `tel:${phone.replace(/[^0-9+]/g, "")}`, title: "โทร", "aria-label": "โทร" }, oaPhoneIcon()) : null, confirm), decline)),
      a.question ? el("p", { class: "muted small", text: a.question }) : null,
      oaNear(a),
      el("p", { class: "muted small", text: "บอทบอกลูกค้าแล้วว่าทางร้านจะยืนยันอีกครั้ง ยังไม่ได้ยืนยันออเดอร์" }),
      box.node));
  }
  return card;
}

function oaPhoneIcon() {
  const ns = "http://www.w3.org/2000/svg";
  const svg = document.createElementNS(ns, "svg");
  svg.setAttribute("viewBox", "0 0 24 24"); svg.setAttribute("width", "18"); svg.setAttribute("height", "18");
  svg.setAttribute("fill", "none"); svg.setAttribute("stroke", "currentColor"); svg.setAttribute("stroke-width", "2");
  const p = document.createElementNS(ns, "path");
  p.setAttribute("d", "M22 16.9v3a2 2 0 0 1-2.2 2 19.8 19.8 0 0 1-8.6-3.1 19.5 19.5 0 0 1-6-6A19.8 19.8 0 0 1 2.1 4.2 2 2 0 0 1 4.1 2h3a2 2 0 0 1 2 1.7c.1.9.4 1.8.7 2.7a2 2 0 0 1-.5 2.1L8 9.8a16 16 0 0 0 6 6l1.3-1.3a2 2 0 0 1 2.1-.4c.9.3 1.8.6 2.7.7a2 2 0 0 1 1.7 2z");
  svg.append(p);
  return svg;
}

// ------------------------------------------------------------------ the chats
function oaConvsCard() {
  const convs = oa.data.conversations;
  const card = el("div", { class: "card" }, el("h2", { text: "บทสนทนาล่าสุด" }),
    el("p", { class: "muted small oa-sub", text: "สวิตช์ขวา: ปิดบอทเฉพาะลูกค้ารายนี้ (เวลาคุณคุยเอง) · กดชื่อเพื่อดูแชททั้งหมด" }));
  if (!convs.length) { card.append(el("p", { class: "muted", text: "ยังไม่มีลูกค้าทักมา" })); return card; }
  for (const c of convs) {
    const [label, tone] = OA_STATUS[c.status] || ["", ""];
    card.append(el("div", { class: "oa-conv" },
      el("div", { class: "oa-convtext" }, el("a", { class: "oa-who", href: `#oa/chat=${encodeURIComponent(c.user_id)}`, text: c.display_name || "ลูกค้า" }),
        el("div", { class: "oa-last", text: c.last ? `${oaWhen(c.last.at)} · ${c.last.text || ""}` : "" })),
      label ? el("span", { class: `badge ${tone}`, text: label }) : el("span"),
      oaToggle(c.bot_on !== false, "บอทตอบลูกค้ารายนี้", () => oaSetBot(c.bot_on === false, c.user_id), true)));
  }
  return card;
}

function oaChatCard() {
  const c = oa.chat.customer;
  const ta = el("textarea", { rows: "2", placeholder: "พิมพ์ข้อความถึงลูกค้า (ส่งเข้า LINE ทันที)" });
  const err = el("p", { class: "error", hidden: true });
  const send = async () => {
    err.hidden = true;
    if (!ta.value.trim()) return;
    try {
      await api(`/api/oa/chat/${encodeURIComponent(c.user_id)}/send`, { method: "POST", headers: OA_JSON, body: JSON.stringify({ text: ta.value }) });
      oaReload();
    } catch (e) { err.textContent = e.message; err.hidden = false; }
  };
  ta.addEventListener("keydown", (e) => { if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) send(); });
  const list = el("div", { class: "oa-chatlist" }, ...oa.chat.messages.map((m) => el("div", {}, el("span", { class: "muted small oa-at", text: oaWhen(m.at) }), oaBubble(m))));
  const card = el("div", { class: "card" },
    el("div", { class: "oa-qtop" }, el("h2", { style: "margin:0", text: c.display_name || "ลูกค้า" }),
      el("div", { class: "row oa-center" }, el("span", { class: "muted small", text: "บอทตอบ" }),
        oaToggle(c.bot_on !== false, "บอทตอบลูกค้ารายนี้", () => oaSetBot(c.bot_on === false, c.user_id), true),
        el("a", { class: "btn small", href: "#oa", text: "ปิด" }))),
    c.phone ? el("p", { class: "muted small", text: `เบอร์ที่ให้ไว้: ${c.phone}` }) : null,
    list, el("div", { class: "oa-ans" }, ta, el("button", { class: "btn primary", type: "button", text: "ส่ง", onclick: send })), err);
  setTimeout(() => { list.scrollTop = list.scrollHeight; }, 0);
  return card;
}

// ------------------------------------------------------------------ คลังคำตอบ
function oaKbCard() {
  const all = oa.data.kb;
  const f = oa.kbFilter.trim().toLowerCase();
  const rows = all.filter((k) => !f || `${k.question} ${k.answer}`.toLowerCase().includes(f))
    .sort((a, b) => (b.active - a.active) || (b.id - a.id));
  const search = el("input", { type: "text", placeholder: "ค้นหา", value: oa.kbFilter, "aria-label": "ค้นหาคำตอบ" });
  search.addEventListener("input", () => { oa.kbFilter = search.value; const pos = search.selectionStart; oaRender();
    const s = document.querySelector("#oaBody .oa-kbh input"); if (s) { s.focus(); s.setSelectionRange(pos, pos); } });
  const head = el("div", { class: "oa-kbh" }, el("h2", { style: "margin:0", text: `คลังคำตอบ (${all.filter((k) => k.active).length})` }),
    el("div", { class: "row" }, search, el("button", { class: "btn", type: "button", text: "+ เพิ่มคำตอบ", onclick: () => { oa.kbNew = true; oa.kbEdit = null; oaRender(); } })));
  const tbody = el("tbody");
  if (oa.kbNew) tbody.append(oaKbEditRow(null));
  for (const k of rows) tbody.append(oa.kbEdit === k.id ? oaKbEditRow(k) : el("tr", { class: k.active ? "" : "oa-off" },
    el("td", {}, k.question, k.source === "answer" && Date.now() - new Date(k.created_at) < 7 * 864e5 ? el("span", { class: "oa-new", text: "ใหม่" }) : null),
    el("td", { text: k.answer }),
    el("td", { class: "num", text: String(k.uses || 0) }),
    el("td", { text: oaBe((k.updated_at || "").slice(0, 10)) }),
    el("td", { class: "oa-kbact" },
      el("button", { class: "btn small", type: "button", text: "แก้", onclick: () => { oa.kbEdit = k.id; oa.kbNew = false; oaRender(); } }),
      el("button", { class: "btn small", type: "button", text: k.active ? "ปิด" : "เปิดใช้", title: k.active ? "บอทจะไม่ใช้คำตอบนี้" : "",
        onclick: () => oaKbSave(k.id, { active: !k.active }) }))));
  return el("div", { class: "card" }, head,
    el("p", { class: "muted small oa-sub", text: "บอทตอบลูกค้าได้เฉพาะเรื่องที่อยู่ในคลังนี้ เรื่องอื่นจะส่งมาถามคุณ · ปิด = บอทไม่ใช้ (ไม่ลบ)" }),
    el("table", { class: "oa-kb" }, el("thead", {}, el("tr", {}, el("th", { text: "คำถาม" }), el("th", { text: "คำตอบที่บอทใช้" }),
      el("th", { class: "num", text: "ใช้ไป" }), el("th", { text: "แก้ล่าสุด" }), el("th"))), tbody));
}

function oaKbEditRow(k) {
  const q = el("textarea", { rows: "2", "aria-label": "คำถาม" });
  const a = el("textarea", { rows: "2", "aria-label": "คำตอบ" });
  q.value = k ? k.question : ""; a.value = k ? k.answer : "";
  const save = () => oaKbSave(k ? k.id : null, { question: q.value, answer: a.value });
  for (const t of [q, a]) t.addEventListener("keydown", (e) => { if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) save(); });
  setTimeout(() => q.focus(), 0);
  return el("tr", { class: "oa-editing" }, el("td", {}, q), el("td", {}, a), el("td"), el("td"),
    el("td", { class: "oa-kbact" }, el("button", { class: "btn small primary", type: "button", text: "บันทึก", onclick: save }),
      el("button", { class: "btn small", type: "button", text: "ยกเลิก", onclick: () => { oa.kbEdit = null; oa.kbNew = false; oaRender(); } })));
}

async function oaKbSave(id, body) {
  try {
    await api(id ? `/api/oa/kb/${id}` : "/api/oa/kb", { method: id ? "PUT" : "POST", headers: OA_JSON, body: JSON.stringify(body) });
    oa.kbEdit = null; oa.kbNew = false;
    oaReload();
  } catch (err) { showErr("oaError", err.message); }
}
