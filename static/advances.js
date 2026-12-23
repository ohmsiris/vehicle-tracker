"use strict";

// เบิกกลางเดือน (#advances[/YYYY-MM[/drv|fac|kk]]), owner, 7 Dec 2026: the mid-month pay advance of the Saraburi branch, recorded straight
// away by the bookkeeper instead of on paper only. Two sheets a pay month (26th - 25th, named by the 25th; paid on the 15th), like the paper:
//   * พนักงานขับรถ (drv): everyone who may draw starts ticked at the flat 3,000 -- she unticks who did not draw, or types another amount;
//   * ช่าง / ออฟฟิศ / ฝ่ายผลิต (fac): starts empty -- print the blank form, staff write their amounts and sign, upload the scan, the
//     server reads it (each page twice), she checks every row against the scan beside it, fixes, then ยืนยันรายการ.
// Who may draw is the server's (app/advances.py): one salary received first (owner chose "1 salary + warn"); a warning when the wage
// earned so far is under 3,000 -- the bookkeeper sees only the warning, never a rate or a wage; the owner also sees the figure (in a
// tooltip) and may allow an ineligible row. A confirmed sheet is read-only and is what the pay page counts; only the owner reopens it.
// แก่งคอย (kk, owner 8 Dec 2026: "everyone is forced to เบิก unless theyre ineligible"): a third tab, the whole branch on one list, worked
// like the drivers' -- ticked at 3,000 for everyone who may draw, never confirmed, counts for pay as it stands (advAsIs). Before
// schema_v115.sql the server sends it as "missing" (what to run) and the สระบุรี tabs work as before.
// A sheet's warn_note: one muted line when the wage warnings wait for the fingerprint scans (fewer than 7 days of the month in).
// Every change is saved at once (PATCH per row; typing waits a moment). Up / Down / Enter move between the amount boxes like Excel.

const adv_ = { month: null, tab: "drv", data: null, seq: 0, only: false, urls: {}, poll: 0, timers: new Map(), inflight: 0, zoom: 1, uploading: null };
const ADV_FORMS = [["drv", "พนักงานขับรถ"], ["fac", "ช่าง / ออฟฟิศ / ฝ่ายผลิต"], ["kk", "แก่งคอย"]];
const ADV_FLAT = 3000;                 // the drivers' tick = the flat 3,000 (owner, 7 Dec 2026)
const ADV_MAX = 50000;                 // the server refuses more than this (and anything that is not whole baht)
const ADV_POLL_MS = 4000;
const ADV_MAX_FILES = 10;              // per upload, as the server takes them (app/advances.py MAX_FILES)

const advN = (v) => Number(v || 0).toLocaleString("en-US");
const advDmy = (iso) => (/^\d{4}-\d\d-\d\d/.test(iso || "") ? `${iso.slice(8, 10)}/${iso.slice(5, 7)}/${iso.slice(0, 4)}` : "");
const advTwo = (n) => String(n).padStart(2, "0");
// a timestamp in the viewer's own day: DD/MM/YYYY (HH:MM when asked)
function advAt(at, time = false) {
  const d = new Date(at || "");
  if (Number.isNaN(d.getTime())) return advDmy(at);
  const day = `${advTwo(d.getDate())}/${advTwo(d.getMonth() + 1)}/${d.getFullYear()}`;
  return time ? `${day} ${advTwo(d.getHours())}:${advTwo(d.getMinutes())}` : day;
}
const advFormName = (k) => (ADV_FORMS.find((f) => f[0] === k) || [k, k])[1];
const advSheet = () => (adv_.data && adv_.data.forms ? adv_.data.forms[adv_.tab] : null);
const advLocked = (s) => s.status === "confirmed";
const advAsIs = (s) => !!s && (s.form === "drv" || s.form === "kk");     // ticked for everyone who may draw, never confirmed (drivers, แก่งคอย)
const advReading = (s) => !!(s && s.read && s.read.state === "reading");
const advCan = (r) => !r.gone && !!(r.eligible || r.allowed);       // may be given an amount (never on a sheet he is no longer on)
const advHas = (r) => r.amount != null && Number(r.amount) > 0;       // is drawing
const advBadAmt = (r) => r.amount != null && !advParse(String(r.amount)).ok;   // read off the paper over 50,000 / with satang: never confirmable
// a row to look at before confirming -- the same rows the server refuses to confirm (app/advances.py confirm_problems): every unsure
// row, blank or not, until ถูกแล้ว or an amount is typed; an amount that could not have been typed; an amount on a row he may not draw on
const advCheckRow = (r) => !!r.unsure || advBadAmt(r) || (!advCan(r) && r.amount != null);
const advHeaders = () => ({ "X-App-Token": state.token, ...(typeof hrPinValue === "function" && hrPinValue() ? { "X-HR-Pin": hrPinValue() } : {}) });
const advShown = () => !$("advancesView").hidden;

// what was typed in an amount box: "" = not drawing (null); whole baht 0 .. 50,000 only
function advParse(text) {
  const t = String(text == null ? "" : text).replace(/[,\s฿]/g, "").replace(/บาท$/, "");
  if (t === "") return { ok: true, value: null };
  if (!/^\d+(\.\d+)?$/.test(t)) return { ok: false, err: "ใส่เป็นตัวเลข" };
  const n = Number(t);
  if (!Number.isInteger(n)) return { ok: false, err: "ใส่เป็นบาทเต็ม ไม่มีสตางค์" };
  if (n > ADV_MAX) return { ok: false, err: `เกิน ${fmtMoney(ADV_MAX)} บาท` };
  return { ok: true, value: n };
}

// ------------------------------------------------------------------ open / load
async function openAdvances(sub = "") {
  showView("advances");
  showErr("advError", "");
  const [m, f] = String(sub || "").split("/");
  adv_.month = /^\d{4}-\d{2}$/.test(m || "") ? m : null;            // none: the pay month holding today (the server picks)
  if (ADV_FORMS.some(([k]) => k === f)) adv_.tab = f;
  advFlushAll();                                                     // a box still waiting to save goes now
  advStopPoll();
  const seq = ++adv_.seq;
  if (!adv_.data || (adv_.month && adv_.data.month !== adv_.month)) fill($("advBody"), el("p", { class: "muted", text: "กำลังโหลด…" }));
  let d;
  try { d = await api(`/api/advances${adv_.month ? `?month=${encodeURIComponent(adv_.month)}` : ""}`); }
  catch (err) { if (seq === adv_.seq) { fill($("advBody"), null); showErr("advError", `โหลดไม่สำเร็จ: ${err.message}`); } return; }
  if (seq !== adv_.seq) return;
  adv_.data = d; adv_.month = d.month;
  advRender();
}

function advGoMonth(month) { if (month) goHash(`#advances/${month}/${adv_.tab}`); }
function advSetTab(k) {
  if (k === adv_.tab) return;
  advFlushAll();
  adv_.tab = k;
  history.replaceState(null, "", `#advances/${adv_.data.month}/${k}`);          // a reload keeps the tab
  advRender();
}

// ------------------------------------------------------------------ the page
function advRender() {
  const d = adv_.data;
  if (!d || !d.forms) return;
  if (!d.forms[adv_.tab]) adv_.tab = d.forms.drv ? "drv" : "fac";
  const period = Array.isArray(d.period) ? d.period : [];
  const top = el("section", { class: "card adv-top" },
    el("div", { class: "adv-month" },
      el("button", { class: "btn small", type: "button", text: "‹", title: "เดือนก่อน", "aria-label": "เดือนก่อน", disabled: !d.prev, onclick: () => advGoMonth(d.prev) }),
      el("b", { class: "adv-mlabel", text: `เดือน ${d.label || d.month}` }),
      el("button", { class: "btn small", type: "button", text: "›", title: "เดือนถัดไป", "aria-label": "เดือนถัดไป", disabled: !d.next, onclick: () => advGoMonth(d.next) }),
      el("span", { class: "muted small adv-period", text: `งวด ${advDmy(period[0])} – ${advDmy(period[1])}${d.advance_day ? ` · จ่ายเบิกวันที่ ${advDmy(d.advance_day)}` : ""}` })),
    el("div", { class: "adv-tabs", role: "tablist" }, ...ADV_FORMS.filter(([k]) => d.forms[k]).map(([k, label]) => {
      const s = d.forms[k];
      return el("button", { type: "button", role: "tab", class: `adv-tab${k === adv_.tab ? " on" : ""}`, "aria-selected": String(k === adv_.tab), onclick: () => advSetTab(k) },
        el("b", { text: label }),
        el("span", { class: "small adv-tabsum", id: `advTabSum_${k}` }),
        s.missing ? el("span", { class: "badge warn", text: "ยังใช้ไม่ได้" })
          : advLocked(s) ? el("span", { class: "badge ok", text: "ยืนยันแล้ว" })
          : advReading(s) ? el("span", { class: "badge warn", text: "กำลังอ่านสแกน" })
          : advAsIs(s) ? el("span", { class: "badge ok", text: "ใช้คิดเงินเดือนแล้ว" }) : el("span", { class: "badge", text: "ร่าง" }));
    })));
  fill($("advBody"), top, advSheetCard(advSheet()));
  advPaintTotals();
  advMaybePoll();
}

function advSheetCard(s) {
  // a sheet the server could not make yet (แก่งคอย before schema_v115.sql): what to run, nothing else
  if (s.missing) {
    return el("section", { class: "card adv-card" },
      el("div", { class: "adv-shead" }, el("h3", { text: s.title || `รายการเบิกกลางเดือน : ${advFormName(s.form)}` })),
      el("p", { class: "error", text: s.missing }));
  }
  const locked = advLocked(s), drv = advAsIs(s);
  const hasScan = (s.scans || []).length > 0;
  // the drivers' (and แก่งคอย's) sheet is never confirmed: it counts for pay as it stands, fixed through the month (owner, 7 / 8 Dec 2026)
  const status = locked
    ? el("span", { class: "badge ok", text: `ยืนยันแล้ว${s.confirmed_by ? ` โดย ${s.confirmed_by}` : ""}${s.confirmed_at ? ` ${advAt(s.confirmed_at)}` : ""}` })
    : drv ? el("span", { class: "badge ok", text: "ใช้คิดเงินเดือนตามที่ติ๊กไว้ — แก้ได้จนถึงสิ้นเดือน" })
    : el("span", { class: "badge", text: "ร่าง — ยังไม่ยืนยัน" });
  const hint = locked
    ? el("p", { class: "muted small", text: "ยืนยันแล้ว — แก้ไม่ได้ ใช้ยอดนี้ในหน้าคำนวณเงินเดือน" + (adv_.data.owner ? " · กด “แก้ไขอีกครั้ง” ถ้าต้องแก้" : " · ถ้าต้องแก้ ให้เจ้าของเปิดแก้ไข") })
    : drv
      ? el("p", { class: "muted small", text: `ติ๊ก = เบิก ${fmtMoney(ADV_FLAT)} บาท · ระบบติ๊กให้ทุกคนที่เบิกได้แล้ว — เอาติ๊กออกถ้าไม่เบิก หรือพิมพ์ยอดถ้าไม่เท่า ${fmtMoney(ADV_FLAT)} · พิมพ์ใบให้${s.form === "drv" ? "คนขับ" : "พนักงาน"}ลงชื่อ ไม่ต้องกดยืนยัน · ↑ ↓ Enter เลื่อนช่องเหมือน Excel` })
      : el("p", { class: "muted small", text: "พิมพ์ใบเปล่า → ให้พนักงานเขียนยอดและลงชื่อ → สแกนหรือถ่ายรูปแล้วอัปโหลด → ตรวจกับสแกนทีละแถว → ยืนยันรายการ · หรือพิมพ์ยอดเองได้เลย" });
  const card = el("section", { class: "card adv-card" },
    el("div", { class: "adv-shead" }, el("h3", { text: s.title || `รายการเบิกกลางเดือน : ${advFormName(s.form)}` }), status),
    hint,
    s.warn_note ? el("p", { class: "muted small adv-held", text: s.warn_note }) : null,
    advActions(s),
    advReadBox(s),
    hasScan ? el("div", { class: "adv-check" }, advScanPane(s), el("div", { class: "adv-right" }, advFilter(s), advTable(s)))
      : el("div", {}, advFilter(s), advTable(s)));
  if (!locked && (!drv || hasScan)) advDropOn(card, s);            // the FOH card takes dropped scans anywhere on it
  return card;
}

// ------------------------------------------------------------------ buttons: print, upload, confirm, reopen
function advActions(s) {
  const locked = advLocked(s), drv = advAsIs(s), owner = !!adv_.data.owner;
  const blank = !drv && !locked && !(s.scans || []).length && !s.rows.some((r) => r.amount != null);
  const print = el("button", { class: "btn", type: "button", text: "พิมพ์ใบเบิก (Excel)",
    title: blank ? "ใบเปล่า ให้พนักงานเขียนยอดเอง" : "ใบเบิกพร้อมยอดที่บันทึกไว้",
    onclick: (e) => advPrint(s, !blank, e.currentTarget) });
  const printBlank = !drv && !blank ? el("button", { class: "btn small adv-quiet", type: "button", text: "ใบเปล่า", title: "พิมพ์ใบเปล่า ไม่มียอด", onclick: (e) => advPrint(s, false, e.currentTarget) }) : null;
  let upload = null;
  if (!locked) {
    const input = el("input", { type: "file", accept: "image/*,application/pdf", multiple: true, hidden: true });
    input.addEventListener("change", () => { const files = [...input.files]; input.value = ""; advUpload(s, files); });
    upload = el("span", { class: "adv-up" }, input,
      el("button", { class: drv ? "btn small adv-quiet" : "btn", type: "button", text: "อัปโหลดสแกน", disabled: advReading(s) || !!adv_.uploading,
        title: drv ? `ไม่ต้องสแกนใบ${s.form === "drv" ? "คนขับ" : "นี้"} — ใช้ได้ถ้าอยากเก็บไว้ตรวจ` : "รูปถ่ายหรือ PDF ของใบเบิกที่เขียนแล้ว (หลายรูปได้) — ระบบอ่านแต่ละหน้า 2 รอบ",
        onclick: () => input.click() }));
  }
  const why = el("span", { class: "warn-text small adv-why", id: "advWhy" });
  const confirmBtn = locked || drv ? null : el("button", { class: "btn primary", type: "button", id: "advConfirm", text: "ยืนยันรายการ", onclick: (e) => advConfirm(s, e.currentTarget) });
  const reopen = locked && owner ? el("button", { class: "btn", type: "button", text: "แก้ไขอีกครั้ง", title: "เปิดให้แก้ได้อีก (เจ้าของเท่านั้น)", onclick: (e) => advReopen(s, e.currentTarget) }) : null;
  return el("div", { class: "adv-actions" }, print, printBlank, upload, el("span", { class: "grow" }), why, confirmBtn, reopen,
    el("span", { class: "small adv-upmsg", id: "advUpMsg", text: adv_.uploading && adv_.uploading.sheet === s.id ? adv_.uploading.msg : "" }));
}

async function advPrint(s, filled, btn) {
  if (btn) btn.disabled = true;
  showErr("advError", "");
  try {
    advFlushAll(); await advSettled();
    const res = await fetch(`/api/advances/${s.id}/form.xlsx?filled=${filled ? 1 : 0}`, { headers: advHeaders() });
    if (!res.ok) { let msg = `HTTP ${res.status}`; try { msg = (await res.json()).detail || msg; } catch (e) { /* not json */ } throw new Error(msg); }
    const url = URL.createObjectURL(await res.blob());
    const m = /filename\*=UTF-8''([^;]+)/i.exec(res.headers.get("Content-Disposition") || "");
    const a = el("a", { href: url, download: m ? decodeURIComponent(m[1]) : `เบิกกลางเดือน ${advFormName(s.form)} ${adv_.data.label || adv_.data.month}.xlsx` });
    document.body.append(a); a.click(); a.remove();
    setTimeout(() => URL.revokeObjectURL(url), 10000);
  } catch (err) { showErr("advError", `พิมพ์ใบเบิกไม่สำเร็จ: ${err.message}`); }
  finally { if (btn) btn.disabled = false; }
}

// the scan goes up with its own progress; the server stores it, splits a PDF into pages and reads them in the background -- the page
// asks again every few seconds until the read is done (a person may leave the page meanwhile: it carries on)
function advUpload(s, files) {
  if (!files.length || adv_.uploading) return;
  if (files.length > ADV_MAX_FILES) { showErr("advError", `อัปโหลดได้ไม่เกิน ${ADV_MAX_FILES} ไฟล์ต่อครั้ง`); return; }
  // HEIC is not decoded on the server (no decoder): a phone's own upload hands over a JPEG anyway; a file with no known type goes up
  // and the server opens it if it can (app/advances.py _pages_of)
  const heic = files.find((f) => /heic|heif/i.test(f.type) || /\.(heic|heif)$/i.test(f.name));
  if (heic) { showErr("advError", `ไฟล์ ${heic.name} เป็น HEIC — ระบบเปิดไม่ได้ ส่งเป็น JPG แทน`); return; }
  const bad = files.find((f) => f.type && !/^image\//.test(f.type) && !/pdf/i.test(f.type) && !/\.(pdf|jpe?g|png|webp)$/i.test(f.name));
  if (bad) { showErr("advError", `ไฟล์ ${bad.name} ไม่ใช่รูปหรือ PDF`); return; }
  showErr("advError", "");
  advFlushAll();
  const fd = new FormData();
  files.forEach((f) => fd.append("files", f, f.name));
  const say = (msg) => { adv_.uploading = { sheet: s.id, msg }; const n = $("advUpMsg"); if (n) n.textContent = msg; };
  say(`กำลังส่ง ${files.length} ไฟล์…`);
  document.querySelectorAll("#advBody .adv-up button").forEach((b) => { b.disabled = true; });
  const xhr = new XMLHttpRequest();
  xhr.open("POST", `/api/advances/${s.id}/scan`);
  xhr.upload.onprogress = (e) => { if (e.lengthComputable) say(`กำลังส่งไฟล์ ${Math.round((e.loaded / e.total) * 100)}%`); };
  const done = (err, body) => {
    adv_.uploading = null;
    if (err) showErr("advError", `อัปโหลดไม่สำเร็จ: ${err}`);
    else s.read = { ...(s.read || {}), ...((body && body.read) || { state: "reading" }), unmatched: [] };
    if (advShown() && adv_.data && adv_.data.forms[s.form] === s) advRender();
  };
  xhr.onload = () => {
    let j = {};
    try { j = JSON.parse(xhr.responseText || "{}"); } catch (e) { /* not json */ }
    if (xhr.status >= 200 && xhr.status < 300) done(null, j);
    else done(j.detail || `HTTP ${xhr.status}`);
  };
  xhr.onerror = () => done("เชื่อมต่อเซิร์ฟเวอร์ไม่ได้ — ลองอีกครั้ง");
  try {
    Object.entries(advHeaders()).forEach(([k, v]) => xhr.setRequestHeader(k, v));
    xhr.send(fd);
  } catch (e) { done(typeof NOT_ENGLISH_KEYS === "string" && !isPlainAscii(state.token) ? NOT_ENGLISH_KEYS : e.message); }
}

function advDropOn(card, s) {
  ["dragenter", "dragover"].forEach((t) => card.addEventListener(t, (e) => {
    if (!e.dataTransfer || ![...(e.dataTransfer.types || [])].includes("Files")) return;
    e.preventDefault(); card.classList.add("adv-over");
  }));
  ["dragleave", "drop"].forEach((t) => card.addEventListener(t, (e) => {
    if (t === "dragleave" && card.contains(e.relatedTarget)) return;
    card.classList.remove("adv-over");
  }));
  card.addEventListener("drop", (e) => {
    if (!e.dataTransfer || !e.dataTransfer.files.length) return;
    e.preventDefault();
    if (advReading(s)) { showErr("advError", "กำลังอ่านสแกนที่ส่งไปแล้ว — รอให้อ่านเสร็จก่อน"); return; }
    advUpload(s, [...e.dataTransfer.files]);
  });
}

// why ยืนยันรายการ cannot be pressed yet ("" = it can)
function advBlocker(s) {
  if (advLocked(s)) return "";
  if (advReading(s)) return "กำลังอ่านสแกน — รอให้อ่านเสร็จก่อน";
  const no = (f) => s.rows.map((r, i) => (f(r) ? i + 1 : 0)).filter(Boolean);
  const list = (a) => `${a.slice(0, 6).join(", ")}${a.length > 6 ? " …" : ""}`;
  const unsure = no((r) => r.unsure);
  if (unsure.length) return `ยังกดไม่ได้: ลำดับ ${list(unsure)} อ่านไม่ชัด — ดูกับสแกน แล้วกด “ถูกแล้ว” หรือแก้ยอด`;
  const wrong = no(advBadAmt);
  if (wrong.length) return `ยังกดไม่ได้: ลำดับ ${list(wrong)} ยอดใช้ไม่ได้ (เกิน ${fmtMoney(ADV_MAX)} บาท หรือมีสตางค์) — แก้ยอด`;
  const gone = no((r) => r.gone && r.amount != null);
  if (gone.length) return `ยังกดไม่ได้: ลำดับ ${list(gone)} ไม่อยู่ในรายชื่อของใบนี้แล้วแต่มียอด — ล้างยอด`;
  const odd = no((r) => !advCan(r) && r.amount != null);
  if (odd.length) return `ยังกดไม่ได้: ลำดับ ${list(odd)} ยังเบิกไม่ได้แต่มียอด — ล้างยอด หรือให้เจ้าของอนุญาต`;
  const bad = document.querySelector("#advBody .adv-amt.flagged");
  if (bad) return "มีช่องที่ใส่ไม่ถูก (สีแดง) — แก้ก่อน";
  return "";
}

async function advConfirm(s, btn) {
  showErr("advError", "");
  btn.disabled = true;
  advFlushAll(); await advSettled();
  const why = advBlocker(s);
  if (why) { showErr("advError", why); advPaintTotals(); return; }
  const list = s.rows.filter(advHas), total = list.reduce((a, r) => a + Number(r.amount), 0);
  if (!confirm(`ยืนยันรายการเบิกกลางเดือน ${advFormName(s.form)} เดือน ${adv_.data.label || adv_.data.month}\n${list.length} คน รวม ${fmtMoney(total)} บาท\n\nยืนยันแล้วแก้ไม่ได้ (เจ้าของเปิดแก้ได้) — ยอดนี้ใช้คิดเงินเดือน`)) { advPaintTotals(); return; }
  // scan pages no read got through: their people would count as "not drawn" -- only when she says she typed those pages herself
  const unread = (s.read && s.read.retry) || [];
  if (unread.length && !confirm(`สแกนหน้า ${unread.join(", ")} อ่านไม่ได้\n\nพิมพ์ยอดของคนในหน้านั้นครบแล้วใช่ไหม? คนที่ไม่มียอดจะนับว่าไม่ได้เบิก\n(ถ้ายังไม่ได้พิมพ์ กด ยกเลิก แล้วกด “อ่านใหม่”)`)) { advPaintTotals(); return; }
  try { adv_.data.forms[s.form] = await api(`/api/advances/${s.id}/confirm${unread.length ? "?unread_ok=1" : ""}`, jsonOpts("POST", {})); }
  catch (err) { showErr("advError", `ยืนยันไม่สำเร็จ: ${err.message}`); advPaintTotals(); return; }
  if (typeof todayToast === "function") todayToast("ยืนยันแล้ว");
  advRender();
}

async function advReopen(s, btn) {
  if (!confirm(`เปิดรายการเบิก ${advFormName(s.form)} เดือน ${adv_.data.label || adv_.data.month} ให้แก้ไขได้อีกครั้ง?\n\nระหว่างนี้หน้าคำนวณเงินเดือนจะกลับไปใช้รายการเดิมจนกว่าจะยืนยันใหม่`)) return;
  btn.disabled = true;
  try { adv_.data.forms[s.form] = await api(`/api/advances/${s.id}/reopen`, jsonOpts("POST", {})); }
  catch (err) { showErr("advError", `เปิดแก้ไขไม่สำเร็จ: ${err.message}`); btn.disabled = false; return; }
  advRender();
}

// ------------------------------------------------------------------ the scan read: progress, result, lines that matched nobody
function advReadBox(s) {
  const rd = s.read;
  if (!rd || !rd.state || rd.state === "idle") return null;
  if (rd.state === "reading") {
    return el("div", { class: "adv-reading", id: "advReading" }, el("span", { class: "adv-spin", "aria-hidden": "true" }),
      el("span", { text: "กำลังอ่านสแกน (อ่านแต่ละหน้า 2 รอบ)… ใช้เวลาสักครู่ หน้านี้จะอัปเดตเอง — ออกจากหน้านี้ได้ ระบบอ่านต่อให้" }));
  }
  // อ่านใหม่: the pages no read got through (failed, or the read died with the server) -- app/advances.py reread
  const retry = (rd.retry || []).length;
  const again = !advLocked(s) && (rd.state === "error" || retry)
    ? el("button", { class: "btn small", type: "button", text: "อ่านใหม่", title: retry ? `อ่านหน้าที่ยังอ่านไม่ได้อีกครั้ง (${retry} หน้า)` : "อ่านสแกนอีกครั้ง",
      disabled: !!adv_.uploading, onclick: (e) => advReread(s, e.currentTarget) }) : null;
  if (rd.state === "error") {
    return el("div", { class: "adv-readres" },
      el("p", { class: "error small", text: `อ่านสแกนไม่สำเร็จ${rd.error ? `: ${rd.error}` : ""} — กด “อ่านใหม่” หรือพิมพ์ยอดเอง` }), again);
  }
  const um = rd.unmatched || [];
  const unsure = s.rows.filter((r) => r.unsure).length;
  return el("div", { class: "adv-readres" },
    el("p", { class: "muted small", text: `อ่านสแกนแล้ว${rd.at ? ` ${advAt(rd.at, true)}` : ""} · ตรวจกับสแกนทุกแถว${unsure ? ` · อ่านไม่ชัด ${unsure} แถว (สีส้ม)` : ""}` }),
    retry ? el("p", { class: "error small" }, `อ่านไม่ได้ ${retry} หน้า${rd.error ? ` (${rd.error})` : ""} — กด “อ่านใหม่” หรือดูหน้านั้นแล้วพิมพ์ยอดเอง `, again) : null,
    um.length ? el("div", { class: "adv-unmatched" },
      el("b", { text: `อ่านได้แต่หาคนในรายชื่อไม่เจอ ${um.length} บรรทัด — ดูกับสแกน แล้วใส่ยอดให้คนที่ถูกเอง` }),
      el("ul", {}, ...um.map((u) => el("li", {},
        el("span", { class: "adv-code", text: u.code || "—" }), ` ${u.name || "(ไม่มีชื่อ)"} · `,
        el("b", { text: u.amount_text ? `“${u.amount_text}”` : "ไม่มียอด" }))))) : null);
}

async function advReread(s, btn) {
  if (btn) btn.disabled = true;
  showErr("advError", "");
  try { await api(`/api/advances/${s.id}/reread`, jsonOpts("POST", {})); }
  catch (err) { showErr("advError", `อ่านใหม่ไม่สำเร็จ: ${err.message}`); if (btn) btn.disabled = false; return; }
  s.read = { ...(s.read || {}), state: "reading", error: null, retry: [] };
  if (advShown() && adv_.data && adv_.data.forms[s.form] === s) advRender();
}

function advMaybePoll() {
  const d = adv_.data;
  if (!d || !ADV_FORMS.some(([k]) => advReading(d.forms[k]))) { advStopPoll(); return; }
  if (adv_.poll) return;
  const seq = adv_.seq, month = d.month;
  const tick = async () => {
    adv_.poll = 0;
    if (!advShown() || seq !== adv_.seq) return;
    let nd;
    try { nd = await api(`/api/advances?month=${encodeURIComponent(month)}`); }
    catch (e) { adv_.poll = setTimeout(tick, ADV_POLL_MS * 2); return; }            // a blip: ask again a little later
    if (!advShown() || seq !== adv_.seq) return;
    const was = ADV_FORMS.filter(([k]) => advReading(adv_.data.forms[k])).map(([k]) => k);
    const finished = was.some((k) => !advReading(nd.forms[k]));
    if (!finished) { adv_.poll = setTimeout(tick, ADV_POLL_MS); return; }
    if (adv_.timers.size || adv_.inflight) { advFlushAll(); adv_.poll = setTimeout(tick, 1000); return; }   // her last change lands first
    adv_.data = nd;
    advRender();
  };
  adv_.poll = setTimeout(tick, ADV_POLL_MS);
}
function advStopPoll() { if (adv_.poll) clearTimeout(adv_.poll); adv_.poll = 0; }

// ------------------------------------------------------------------ the scan beside the rows
// The sheet's scan as page images: one entry per page, numbered 1.. across every uploaded file in upload order (a PDF is split into
// its pages; the name already says "หน้า 2"), each shown from GET /api/advances/{id}/scan/{n} -- app/advances.py scan_pages
function advPages(s) {
  return (s.scans || []).map((p, i) => ({ n: p.n != null ? Number(p.n) : i + 1, label: `${i + 1}. ${p.name || "สแกน"}` }));
}

async function advImage(sheetId, n) {
  const key = `${sheetId}/${n}`;
  if (adv_.urls[key]) return adv_.urls[key];
  const res = await fetch(`/api/advances/${sheetId}/scan/${n}`, { headers: advHeaders() });
  if (!res.ok) throw new Error(`HTTP ${res.status}`);
  adv_.urls[key] = URL.createObjectURL(await res.blob());
  return adv_.urls[key];
}

function advScanPane(s) {
  const pages = advPages(s);
  const imgs = [];
  const setZoom = (z) => { adv_.zoom = z; imgs.forEach((i) => { i.style.width = `${z * 100}%`; }); };
  const figs = pages.map((p) => {
    const fig = el("figure", { class: "adv-page" }, el("figcaption", { class: "muted small", text: p.label }), el("p", { class: "muted small", text: "กำลังโหลดรูป…" }));
    advImage(s.id, p.n).then((u) => {
      const img = el("img", { src: u, alt: p.label, class: "adv-img" });
      img.style.width = `${adv_.zoom * 100}%`;
      imgs.push(img);
      fig.replaceChild(img, fig.lastChild);
    }).catch((err) => fig.replaceChild(el("p", { class: "error small", text: `โหลดรูปไม่ได้: ${err.message}` }), fig.lastChild));
    return fig;
  });
  return el("div", { class: "adv-scan" },
    el("div", { class: "adv-scanbar" }, el("b", { text: `สแกน ${pages.length} หน้า` }), el("span", { class: "grow" }),
      ...[[1, "พอดี"], [1.6, "ขยาย"], [2.4, "ขยายมาก"]].map(([z, t]) => el("button", { class: "btn small", type: "button", text: t, onclick: () => setZoom(z) }))),
    el("div", { class: "adv-pages" }, ...figs));
}

function advFilter(s) {
  const n = s.rows.filter(advCheckRow).length;
  if (!n && !(s.scans || []).length) { adv_.only = false; return null; }
  const box = el("input", { type: "checkbox", checked: adv_.only && n > 0 });
  box.addEventListener("change", () => { adv_.only = box.checked; advApplyFilter(); });
  return el("label", { class: "check adv-filter" }, box, ` เฉพาะที่ต้องตรวจ (${n})`);
}
function advApplyFilter() {
  const s = advSheet();
  if (!s) return;
  const byId = new Map(s.rows.map((r) => [String(r.id), r]));
  document.querySelectorAll("#advBody tr.adv-row").forEach((tr) => { const r = byId.get(tr.dataset.id); tr.hidden = adv_.only && !!r && !advCheckRow(r); });
}

// ------------------------------------------------------------------ the rows
function advTable(s) {
  const drv = advAsIs(s);
  if (!s.rows.length) return el("p", { class: "muted", text: "ยังไม่มีรายชื่อในใบนี้" });
  const body = el("tbody", {}, ...s.rows.map((r, i) => advRow(s, r, i)));
  const table = el("table", { class: `adv-table${drv ? " adv-drv" : ""}` },
    el("thead", {}, el("tr", {}, ...[["ลำดับ", "adv-c-n"], ["Scan No.", "adv-c-code"], ["ชื่อ", "adv-c-name"], ["แผนก", "adv-c-dept"], [drv ? "เบิก (บาท)" : "จำนวนเงิน (บาท)", "adv-c-amt"], ["หมายเหตุ", "adv-c-notes"]]
      .map(([t, c]) => el("th", { class: c, text: t })))),
    body,
    el("tfoot", {}, el("tr", {},
      el("td", { class: "adv-foot-label", colspan: "4", text: "รวม" }),
      el("td", { class: "adv-c-amt", id: "advFootTotal" }),
      el("td", { class: "muted small", id: "advFootCount" }))));
  queueMicrotask(advApplyFilter);
  return el("div", { class: "adv-wrap" }, table);
}

function advRow(s, r, i) {
  const drv = advAsIs(s), locked = advLocked(s), owner = !!adv_.data.owner;
  const tr = el("tr", { class: "adv-row", "data-id": String(r.id) });
  const amt = el("input", { type: "text", inputmode: "numeric", class: "adv-amt", autocomplete: "off", "aria-label": `ยอดเบิก ${r.name || r.code || ""}` });
  const tick = drv ? el("input", { type: "checkbox", class: "adv-tick", "aria-label": `เบิก ${fmtMoney(ADV_FLAT)} บาท ${r.name || ""}`, title: `ติ๊ก = เบิก ${fmtMoney(ADV_FLAT)} บาท` }) : null;
  const err = el("div", { class: "error small adv-err", hidden: true });
  const notes = el("div", { class: "adv-notes" });
  const nameCell = el("td", { class: "adv-c-name" }, el("b", { text: r.name || "" }));
  // _seq: the latest request of this row (an older answer is ignored); _busy: requests on the way; _want: the amount last asked for
  r._seq = r._seq || 0; r._busy = 0; r._want = undefined;

  const showError = (msg) => { err.textContent = msg || ""; err.hidden = !msg; };
  const save = async (body) => {
    const my = ++r._seq;
    if ("amount" in body) r._want = body.amount;
    adv_.inflight += 1; r._busy += 1;
    tr.classList.add("adv-saving");
    try {
      const nr = await api(`/api/advances/rows/${r.id}`, jsonOpts("PATCH", body));
      if (my === r._seq) { Object.assign(r, nr); if (!("earned" in nr)) delete r.earned; showError(""); }
    } catch (e) {
      if (my === r._seq) showError(`บันทึกไม่สำเร็จ: ${e.message}`);       // the box goes back to what is saved (paint), the reason stays under it
    } finally {
      adv_.inflight -= 1; r._busy -= 1;
      if (my === r._seq) { r._want = undefined; tr.classList.remove("adv-saving"); paint(); }
      advPaintTotals();
    }
  };
  const saveAmount = () => {
    adv_.timers.delete(r.id);
    const p = advParse(amt.value);
    if (!p.ok) return;
    const cur = r._want !== undefined ? r._want : r.amount == null ? null : Number(r.amount);
    if (p.value === cur) return;
    save({ amount: p.value });
  };
  const schedule = () => {
    const old = adv_.timers.get(r.id);
    if (old) clearTimeout(old.t);
    adv_.timers.set(r.id, { t: setTimeout(saveAmount, 700), fire: () => { const o = adv_.timers.get(r.id); if (o) clearTimeout(o.t); saveAmount(); } });
  };

  amt.addEventListener("input", () => {
    const p = advParse(amt.value);
    amt.classList.toggle("flagged", !p.ok);
    showError(p.ok ? "" : p.err);
    if (tick && p.ok) tick.checked = p.value != null && p.value > 0;
    if (p.ok) schedule(); else { const o = adv_.timers.get(r.id); if (o) { clearTimeout(o.t); adv_.timers.delete(r.id); } }
    advPaintTotals();
  });
  amt.addEventListener("change", () => { const o = adv_.timers.get(r.id); if (o) o.fire(); });
  amt.addEventListener("blur", () => { if (!amt.classList.contains("flagged") && !adv_.timers.has(r.id) && !r._busy) paint(); });   // "3000" shows as "3,000"
  amt.addEventListener("focus", () => amt.select());
  amt.addEventListener("keydown", advKey);
  if (tick) {
    tick.addEventListener("change", () => {
      const o = adv_.timers.get(r.id); if (o) { clearTimeout(o.t); adv_.timers.delete(r.id); }
      const v = tick.checked ? ADV_FLAT : null;
      amt.value = v == null ? "" : advN(v); amt.classList.remove("flagged"); showError("");
      save({ amount: v });
      advPaintTotals();
    });
    tick.addEventListener("keydown", advKey);
  }

  const paint = () => {
    const can = advCan(r), off = locked || (!can && r.amount == null);
    tr.className = `adv-row${r.unsure ? " adv-unsure" : ""}${!can ? " adv-no" : ""}${r.leaving ? " adv-leaving" : ""}`;
    amt.disabled = off;
    if (tick) tick.disabled = off;
    amt.placeholder = !can && !locked ? "ยังเบิกไม่ได้" : "";
    if (document.activeElement !== amt && !amt.classList.contains("flagged")) amt.value = r.amount == null ? "" : advN(r.amount);
    if (tick) tick.checked = advHas(r);
    amt.title = r.source === "scan" && r.read_text != null ? `อ่านจากสแกน: “${r.read_text}”` : r.source === "auto" ? `ระบบใส่ให้ ${fmtMoney(ADV_FLAT)} — แก้ได้` : "";
    nameCell.title = r.earned != null ? `ค่าแรงถึงวันนี้ ${fmtMoney(r.earned)} บาท (เห็นเฉพาะเจ้าของ)` : "";
    tr.hidden = adv_.only && !advCheckRow(r);
    const chips = [];
    if (!r.eligible) {
      chips.push(el("span", { class: `adv-chip ${r.allowed ? "muted" : "bad"}`, text: `ยังเบิกไม่ได้${r.reason ? `: ${r.reason}` : ""}` }));
      if (r.allowed) chips.push(el("span", { class: "adv-chip ok", text: "เจ้าของอนุญาตให้เบิก" }));
      if (owner) {
        const box = el("input", { type: "checkbox", checked: !!r.allowed, disabled: locked });
        box.addEventListener("change", () => {
          if (!box.checked && r.amount != null) {
            if (!confirm(`ยกเลิกการอนุญาต ${r.name || ""} — ยอด ${fmtMoney(r.amount)} บาทจะถูกล้าง?`)) { box.checked = true; return; }
            save({ allowed: false, amount: null });
          } else save({ allowed: box.checked });
        });
        chips.push(el("label", { class: "adv-chip adv-allow", title: "เจ้าของเท่านั้น: ให้คนนี้เบิกได้แม้ยังไม่เข้าเงื่อนไข" }, box, " อนุญาต"));
      }
    }
    const leaveSay = r.leaving ? r.leaving_text || `ลาออก ${advDmy(r.leaving)}` : "";
    if (leaveSay) chips.push(el("span", { class: "adv-chip muted", text: leaveSay }));
    if (r.warn) chips.push(el("span", { class: "adv-chip warn", text: r.warn_text || "ค่าแรงถึงวันนี้ยังไม่ถึง 3,000",
      title: r.earned != null ? `ค่าแรงถึงวันนี้ ${fmtMoney(r.earned)} บาท (เห็นเฉพาะเจ้าของ)` : "เตือนเท่านั้น — เบิกได้" }));
    if (r.unsure) {
      chips.push(el("span", { class: "adv-chip warn", text: `อ่านไม่ชัด${r.read_text != null ? ` · อ่านได้ “${r.read_text || "ว่าง"}”` : ""}` }));
      if (!locked && !can && r.amount != null) {
        chips.push(el("button", { class: "btn small", type: "button", text: "ล้างยอด", title: "คนนี้ยังเบิกไม่ได้", onclick: () => { amt.value = ""; save({ amount: null }); } }));
      } else if (!locked && advBadAmt(r)) {
        chips.push(el("span", { class: "adv-chip bad", text: `ยอดใช้ไม่ได้ (เกิน ${fmtMoney(ADV_MAX)} บาท หรือมีสตางค์) — พิมพ์ยอดที่ถูก` }));
      } else if (!locked) {
        chips.push(el("button", { class: "btn small primary", type: "button", text: "ถูกแล้ว", title: "ดูกับสแกนแล้ว ยอดถูกต้อง",
          onclick: async () => { const o = adv_.timers.get(r.id); if (o) o.fire(); await advSettled(); save({ unsure: false }); } }));
      }
    } else if (!locked && !can && r.amount != null) {
      chips.push(el("button", { class: "btn small", type: "button", text: "ล้างยอด", title: "คนนี้ยังเบิกไม่ได้", onclick: () => { amt.value = ""; save({ amount: null }); } }));
    }
    if (r.note && r.note !== leaveSay) chips.push(el("span", { class: "adv-chip muted adv-note", text: r.note }));
    if (!locked) chips.push(el("button", { class: "adv-notebtn", type: "button", text: r.note && r.note !== leaveSay ? "แก้หมายเหตุ" : "+ หมายเหตุ", onclick: () => {
      const v = prompt(`หมายเหตุ ${r.name || ""}`, r.note && r.note !== leaveSay ? r.note : "");
      if (v == null) return;
      save({ note: v.trim() || null });
    } }));
    fill(notes, ...chips);
  };

  tr.append(
    el("td", { class: "adv-c-n", text: String(i + 1) }),
    el("td", { class: "adv-c-code" }, el("span", { class: "adv-code", text: r.code || "" })),
    nameCell,
    el("td", { class: "adv-c-dept muted small", text: r.dept || "" }),
    el("td", { class: "adv-c-amt" }, el("div", { class: "adv-amtbox" }, tick, amt), err),
    el("td", { class: "adv-c-notes" }, notes));
  paint();
  return tr;
}

// Moving like Excel (the house pattern, driverdays.js ddKey): Enter / Down go to the next row's box, Shift+Enter / Up to the one above;
// leaving a box saves it at once
function advKey(e) {
  const k = e.key;
  const step = k === "ArrowDown" || (k === "Enter" && !e.shiftKey) ? 1 : k === "ArrowUp" || (k === "Enter" && e.shiftKey) ? -1 : 0;
  if (!step || e.altKey || e.ctrlKey || e.metaKey) return;
  e.preventDefault();
  const cls = e.target.classList.contains("adv-tick") ? ".adv-tick" : ".adv-amt";
  const list = [...document.querySelectorAll(`#advBody ${cls}`)].filter((x) => !x.disabled && !x.closest("tr").hidden);
  const next = list[list.indexOf(e.target) + step];
  if (!next) return;
  next.focus();
  if (next.select) next.select();
}

function advFlushAll() { [...adv_.timers.values()].forEach((o) => o.fire()); }
async function advSettled() {
  for (let i = 0; i < 100 && (adv_.inflight || adv_.timers.size); i++) await new Promise((ok) => setTimeout(ok, 100));
}

// the tabs' "N คน · รวม X บาท", the table's total and the confirm button -- after every change
function advPaintTotals() {
  const d = adv_.data;
  if (!d || !d.forms) return;
  ADV_FORMS.forEach(([k]) => {
    const s = d.forms[k], n = $(`advTabSum_${k}`);
    if (!s || !n || s.missing) return;
    const list = s.rows.filter(advHas);
    n.textContent = `${list.length} คน · รวม ${fmtMoney(list.reduce((a, r) => a + Number(r.amount), 0))} บาท`;
  });
  const s = advSheet();
  if (!s || s.missing) return;
  const list = s.rows.filter(advHas), total = list.reduce((a, r) => a + Number(r.amount), 0);
  if ($("advFootTotal")) $("advFootTotal").textContent = fmtMoney(total);
  if ($("advFootCount")) $("advFootCount").textContent = `${list.length} คนเบิก จาก ${s.rows.length} คน`;
  const btn = $("advConfirm"), why = $("advWhy");
  let w = advLocked(s) ? "" : advBlocker(s);         // the drivers' and แก่งคอย's sheets have no confirm, but what is wrong on them is still said
  if (!btn && w) w = w.replace("ยังกดไม่ได้: ", "ต้องแก้: ");
  if (btn) btn.disabled = !!w || !!adv_.uploading;
  if (why) why.textContent = w;
}
