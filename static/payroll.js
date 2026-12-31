"use strict";

// คำนวณเงินเดือน (#payroll, #payroll/<month>), owner, 26 Nov 2026. HQ has always worked out everyone's pay; the owner now wants
// IceBox to do it, following แบบคำนวณเงินเดือน (เสนอ).xlsx. STEP ONE is this page, a CHECKLIST: for a pay month (26th to 25th,
// named by the 25th) which inputs of the calculation IceBox already has (green tick), which are stand-ins carried from HQ's last
// sheet or from another source (amber dot) and which are missing (red cross): by kind of input and per person. It calculates nothing
// and writes nothing. Everything shown comes from GET /api/payroll/checklist (app/payroll.py): the page's own menu, so a person given
// only this menu never needs /api/employees, /api/loans, /api/attendance or /api/driver-days.
// Owner, 27 Nov 2026: the workbook's written rules are "the primary for now; make sure it's visible and intuitive to see" -- the card
// กติกาที่ใช้คิดเงิน (at the bottom, after the tables: owner, 30 Dec 2026), and each person's own rule in the unfolded row. แก่งคอย is set aside for now (p.hold):
// its people stay in the table, last and muted, and are in none of the counts.
// Owner, 29 Nov 2026 ("i want this page to have full details (both excels we drafted last night combined so i know the สะสมคงยกมา
// ยกไป too)"): the page now shows the MONEY as well. The รายคน table is split like HQ's two forms (พนักงานขับรถ, then
// ช่าง+ออฟฟิศ+ฝ่ายผลิต), each one wide table: today's marks, then the money columns that apply in that form (ค่าแรง ... รับสุทธิ, the
// carried balances, จ่ายโดย), a totals row, and how each figure was worked out in the unfolded person. A figure that waits for an input
// is never shown as final: grey (the part that is known) or "ยังไม่ครบ", with the reason. Nothing is ever locked (owner, 29 Nov 2026:
// an export button with a status telling him to clear undone items first, instead of closing the month, so he can still fix anything):
// each form has its download, which says first whether it may be exported -- and if not, the list of what to clear, each a jump to the
// person -- and records the export when pressed (next month's สะสมยกมา starts from it). All of it is the server's: p.money, forms,
// export (app/payroll_money.py, app/payroll.py export_status, app/payroll_close.py).

const PW_MONTH_RE = /^20\d\d-(0[1-9]|1[0-2])$/;
const PW_LINK_RE = /^#[A-Za-z0-9][A-Za-z0-9\-_=/.]*$/;          // a page of this site only: the link text comes from the server
const PW_BRANCHES = ["สระบุรี", "แก่งคอย"];
const PW_GROUPS = ["DRV-A", "DRV-B", "DRV-C", "DRV-D", "DRV-E", "DRV-F", "FAC-COM", "DAY", "KK-DRV", "KK-PROD"];     // the workbook's order
const PW_NO_GROUP = "-";               // the group filter's value for people who have no pay group yet
const PW_STATUSES = ["working", "new", "probation", "resigned", "left_before"];
const PW_STATUS_SAY = { working: "ทำงาน", new: "พนักงานใหม่", probation: "ทดลองงาน", resigned: "ลาออกในงวดนี้", left_before: "ลาออกแล้ว รอคืนเงินสะสม" };
// months = the last list the server gave; def = the month it picks when none is asked for; kinds / people = what is unfolded;
// filter / branch / group / status / kind / q = the filters of the per-person table (kind = "people who are not ok for this input");
// rules = the rules card is unfolded (it opens that way); unmatched = the list under เบิกล่วงหน้า is unfolded
// focus = the person to scroll to once the table is drawn (a way back from another page, a saved pay rule)
// hiddenAt = when the tab was last hidden (the page reads again on return, see pwOnVisible); scrollAt = where each form's table was
// scrolled to (kept across every redraw); qTimer = the search box's pause before the tables are drawn again
const pw_ = { seq: 0, data: null, months: [], def: "", busy: false, filter: "all", branch: "", group: "", status: "", kind: "", q: "", kinds: new Set(), people: new Set(), rules: true, unmatched: false, focus: null, hiddenAt: 0,
  scrollAt: {}, qTimer: 0, exporting: null, watch: null };

const pwN = (v) => Number(v || 0).toLocaleString("en-US");
const pwNorm = (s) => String(s || "").toLowerCase().replace(/[\s\-_.]/g, "");
// the nickname in brackets only when it says more than the name does (the same rule as who() in app/payroll.py)
const pwNick = (p) => { const nick = String(p.nickname || "").trim(); return nick && nick !== String(p.name || "").trim().split(/\s+/)[0] ? nick : ""; };
const pwWho = (p) => `${p.code || ""} ${p.name || ""}${pwNick(p) ? ` (${pwNick(p)})` : ""}`.trim();
const pwGone = (p) => !!(p.status && p.status.key === "left_before");       // left in an earlier period: on the list only for the savings refund
// "แก่งคอยพักไว้ก่อน": the branches the server says are set aside (their people carry hold: true and are in no count)
const PW_HOLD_PAY = "ระงับการจ่าย";     // one person's pay of the month held by the owner (person.pay_hold), no branch set aside
const pwHoldSay = () => { const b = ((pw_.data || {}).hold_branches || []).filter(Boolean); return b.length ? `${b.join(", ")}พักไว้ก่อน` : PW_HOLD_PAY; };
// where a value stands in a fixed order; anything not in it goes after, and nothing at all goes last
const pwRank = (order, v) => (!v ? order.length + 1 : order.indexOf(v) < 0 ? order.length : order.indexOf(v));
const pwDmy = (iso) => (/^\d{4}-\d\d-\d\d/.test(iso || "") ? `${iso.slice(8, 10)}/${iso.slice(5, 7)}/${iso.slice(0, 4)}` : "");

// "2026-11" -> "พ.ย. 2026 (26/10/2026 - 25/11/2026)"; on a phone the select is a tight place: "พ.ย. 2026 (26/10 - 25/11)"
function pwMonthLabel(key) {
  const [y, m] = key.split("-").map(Number);
  const py = m === 1 ? y - 1 : y, pm = m === 1 ? 12 : m - 1;
  const two = (n) => String(n).padStart(2, "0");
  const tight = typeof matchMedia === "function" && matchMedia("(max-width: 760px)").matches;
  return tight ? `${TH_MONTHS[m - 1]} ${y} (26/${two(pm)} - 25/${two(m)})` : `${TH_MONTHS[m - 1]} ${y} (26/${two(pm)}/${py} - 25/${two(m)}/${y})`;
}

// ------------------------------------------------------------------ the drawn marks (never an emoji)
// The shape differs as well as the colour: tick = has it, dot = a stand-in, cross = missing, dash = not needed, ring = for information.
const PW_MARK = {
  ok: ["tick", "ok", "ครบ"], carry: ["dot", "warn", "ใช้ค่าแทน"], warn: ["dot", "warn", "ใช้ค่าแทน"],
  miss: ["cross", "bad", "ขาด"], bad: ["cross", "bad", "ขาด"], na: ["dash", "na", "ไม่ต้องใช้"], info: ["ring", "na", "แจ้งให้ทราบ"],
};
const PW_FILE_SAY = { ok: "เรียบร้อย", warn: "ควรตรวจ", bad: "ยังไม่ได้ทำ", info: "แจ้งให้ทราบ" };
const PW_SHAPE = {
  tick: () => sv("path", { d: "M3.4 8.6l3 3 6.2-6.8" }),
  cross: () => sv("path", { d: "M4.4 4.4l7.2 7.2M11.6 4.4l-7.2 7.2" }),
  dash: () => sv("path", { d: "M5 8h6" }),
  dot: () => sv("circle", { cx: "8", cy: "8", r: "3.4", fill: "currentColor", stroke: "none" }),
  ring: () => sv("circle", { cx: "8", cy: "8", r: "3.4", "stroke-width": "1.8" }),
};
function pwMark(state, label, big) {
  const [shape, tone, say] = PW_MARK[state] || PW_MARK.na;
  return el("span", { class: `pw-mark ${tone}${big ? " big" : ""}` },
    sv("svg", { viewBox: "0 0 16 16", width: "16", height: "16", fill: "none", stroke: "currentColor", "stroke-width": "2",
      "stroke-linecap": "round", "stroke-linejoin": "round", role: "img", "aria-label": label || say }, PW_SHAPE[shape]()));
}

// A link to another page of the site: only when the server sent one and this person may open that page.
function pwLink(link, label) {
  if (typeof link !== "string" || !PW_LINK_RE.test(link)) return null;
  if (isStaff() && !staffMayOpen(link.slice(1))) return null;
  return el("a", { class: "pw-link", href: link }, label || "เปิดหน้า", el("span", { "aria-hidden": "true", text: " ›" }));
}

// ------------------------------------------------------------------ where each value is fixed (owner, 29 Nov 2026)
// "When I want to edit เงินกู้ I have to find the page, find the person, find the field": every cell of the unfolded person links to the
// place its value comes from, already on that person (the server's p.go = {cell key: [ref]}, app/payroll.py person_go), and the page it
// opens shows a slim bar back to this month with the person open (pwBackBar, from app.js showView). These helpers are pure: tests run
// them in Node (tests/test_payroll_page.py).
const PW_UUID_RE = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;
const PW_BACK_KEY = "vt_pw_back";
const PW_BACK_HOURS = 8;               // a way back older than this is forgotten
const pwIsId = (v) => typeof v === "string" && PW_UUID_RE.test(v);

// "#payroll/<month>/emp=<id>" -> { month, emp } ("" / null for a part that is not there or not valid)
function pwParseSub(sub) {
  const [m, e] = String(sub || "").split("/");
  const x = /^emp=(.+)$/.exec(e || "");
  return { month: PW_MONTH_RE.test(m || "") ? m : "", emp: x && pwIsId(x[1]) ? x[1] : null };
}
const pwBackHash = (month, emp) => (PW_MONTH_RE.test(month || "") ? `#payroll/${month}${pwIsId(emp) ? `/emp=${emp}` : ""}` : "#payroll");

// One ref of p.go -> { href, label } (a page of this site), { edit: true, label } (the pay rule, edited on this page) or null.
function pwGoHref(ref, month) {
  if (!ref || typeof ref !== "object") return null;
  const m = PW_MONTH_RE.test(month || "") ? month : "";
  let href = "", label = "";
  switch (ref.to) {
    case "rules": return { edit: true, label: "แก้ในหน้านี้" };
    case "employee":
      if (pwIsId(ref.emp) && (ref.part === "rates" || ref.part === "pay")) { href = `#employee=${ref.emp}/${ref.part}`; label = ref.part === "rates" ? "ค่าแรง หน้าพนักงาน" : "ใบ HQ หน้าพนักงาน"; }
      else if (pwIsId(ref.emp) && (ref.part == null || ref.part === "")) { href = `#employee=${ref.emp}`; label = "หน้าพนักงาน"; }
      break;
    case "pay-row":                   // his row on the pay page, unfolded (ต้องตรวจก่อนสรุปเงินเดือน, 29 Nov 2026)
      if (pwIsId(ref.emp) && m) { href = `#payroll/${m}/emp=${ref.emp}`; label = "แถวในหน้าเงินเดือน"; }
      break;
    case "driver-days":
      if (pwIsId(ref.emp) && m) { href = `#driver-days/${ref.emp}/${m}`; label = `ยอดขายรายวัน${ref.say ? ` ${ref.say}` : ""}`; }
      break;
    case "attendance":
      if (pwIsId(ref.emp) && m) { href = `#attendance/${m}/emp=${ref.emp}`; label = "เวลาทำงาน"; }
      break;
    case "slips":                     // the ใบลงเวลา card of แก่งคอย on the timetable page (ผลิต slips paid since 27 Dec 2026)
      if (m && ref.branch === "แก่งคอย") { href = `#attendance/${m}/slips=kk`; label = "ใบลงเวลา แก่งคอย"; }
      break;
    case "check":
      if (pwIsId(ref.file) && Number.isInteger(ref.n) && ref.n > 0 && ref.n < 1000) { href = `#accounts-in/check=${ref.file}/page=${ref.n}`; label = `${ref.say || "เอกสาร"} หน้า ${ref.n}`; }
      break;
    case "loan":
      if (pwIsId(ref.id)) { href = `#loan=${ref.id}`; label = "เงินกู้"; }
      break;
    case "loans":
      if (pwIsId(ref.emp)) { href = `#loans/emp=${ref.emp}`; label = "เงินกู้ของคนนี้"; }
      break;
    case "document":
      if (pwIsId(ref.id)) { href = `#document=${ref.id}`; label = ref.say || "ใบเตือน"; }
      break;
    case "documents":
      if (pwIsId(ref.emp)) { href = `#documents/emp=${ref.emp}`; label = "ใบเตือนของคนนี้"; }
      break;
    case "cash-fuel": href = m ? `#cash-fuel/${m}` : "#cash-fuel"; label = "น้ำมันเงินสด"; break;
    case "accounts-in": href = "#accounts-in"; label = ref.say ? `${ref.say} (กล่องรับไฟล์)` : "กล่องรับไฟล์"; break;
    case "advances":                  // เบิกล่วงหน้า from a sheet of หน้าเบิกกลางเดือน (owner, 7 / 8 Dec 2026): that month, that form
      if (m && (ref.form === "drv" || ref.form === "fac" || ref.form === "kk")) { href = `#advances/${m}/${ref.form}`; label = "หน้าเบิกกลางเดือน"; }
      break;
    default: return null;
  }
  return href && PW_LINK_RE.test(href) ? { href, label } : null;
}
// every link of one cell of a person, in the server's order
const pwGoLinks = (p, key, month) => (((p && p.go) || {})[key] || []).map((r) => pwGoHref(r, month)).filter(Boolean);

// ------------------------------------------------------------------ ต้องตรวจก่อนสรุปเงินเดือน (owner, 29 Nov 2026)
// "how can we prevent this in the future when i check the end month sum, i think the window should show" (SB-KK073: the 400 after his
// probation was agreed in a memo and never entered): what changes inside the pay period, per branch -- probation ending (and the rate
// after it), rates that change, who starts, who leaves, แก่งคอย days that need their dates -- each line a jump to where it is fixed.
// The server's month_watch (app/payroll.py) for the pay page (d.watch) and the drop box's check page (f.pay_watch, static/inboxcheck.js),
// drawn by the same code. Open by default when anything is amber or a line asks to be looked at; folded otherwise. A line is "carry" (to
// fix: amber), "ok" (checked and right), "info" (a notice: a rate change, a leaver) -- review, 29 Nov 2026: notices were drawn as a green
// ตรวจแล้ว nobody did -- and "look" marks a notice to look at (SB-KK073: a 400 that starts before his probation's end).
const PW_WATCH_KINDS = [["paper", "รอตรวจกระดาษ"], ["probation", "ครบทดลองงาน"], ["rate", "อัตราเปลี่ยน"], ["new", "เริ่มงาน"], ["left", "ลาออก"], ["undated", "แยกค่าแรงตามวันที่"]];

// The panel as plain data (Node tests): { amber, look, info, open, say, chips: [{ kind, label, n }], branches: [{ branch, amber, rows: [{ state
// (carry | look | info | ok), kind, label, who, text, links: [{ href, label }] }] }] }. null: nothing to show (no answer). want = the viewer's
// own fold (null: the default).
function pwWatchModel(w, month, want) {
  if (!w || typeof w !== "object") return null;
  const kinds = Object.fromEntries(PW_WATCH_KINDS);
  const branches = (Array.isArray(w.branches) ? w.branches : []).filter((b) => b && typeof b === "object").map((b) => ({
    branch: String(b.branch || ""), amber: Number(b.amber || 0),
    rows: (Array.isArray(b.lines) ? b.lines : []).filter((x) => x && typeof x === "object").map((x) => ({
      state: x.state === "carry" ? "carry" : x.look ? "look" : x.state === "ok" ? "ok" : "info", kind: String(x.kind || ""), label: kinds[x.kind] || "", who: String(x.who || x.code || ""),
      text: String(x.text || ""), links: (Array.isArray(x.go) ? x.go : []).map((r) => pwGoHref(r, month)).filter((l) => l && l.href) })) }));
  const count = (st) => branches.reduce((n, b) => n + b.rows.filter((r) => r.state === st).length, 0);
  const amber = count("carry"), look = count("look"), info = count("info");
  const chips = PW_WATCH_KINDS.map(([kind, label]) => ({ kind, label, n: branches.reduce((n, b) => n + b.rows.filter((r) => r.kind === kind).length, 0) }))
    .filter((c) => c.n > 0);
  const lines = branches.reduce((n, b) => n + b.rows.length, 0);
  const also = [look ? `ควรตรวจ ${pwN(look)}` : "", info ? `แจ้งให้ทราบ ${pwN(info)}` : ""].filter(Boolean).join(" · ");
  const say = w.failed ? "โหลดอัตราค่าแรงไม่สำเร็จ — ยังตรวจไม่ได้"
    : amber ? `ต้องแก้ ${pwN(amber)} รายการ${also ? ` · ${also}` : ""}`
    : lines ? `ไม่มีอะไรต้องแก้${also ? ` · ${also} รายการ` : ""}` : "งวดนี้ไม่มีอะไรเปลี่ยน";
  return { amber, look, info, open: typeof want === "boolean" ? want : amber > 0 || look > 0 || !!w.failed, say, chips, branches, lines };
}

// each state's mark and its spoken name: amber dot to fix, amber dot to look at, a ring for a notice, a tick only when it is right
const PW_WATCH_MARK = { carry: ["carry", "ต้องแก้"], look: ["warn", "ควรตรวจ"], info: ["info", "แจ้งให้ทราบ"], ok: ["ok", "เรียบร้อย"] };

// The panel itself: a card with a fold button, the counts as small chips, then per branch one row a person (a mark, who, what, links).
// onToggle(open) keeps the viewer's fold across redraws. opts.branchTitles: name each branch even when there is one.
function pwWatchEl(w, month, want, onToggle, opts) {
  const m = pwWatchModel(w, month, want);
  if (!m) return null;
  const o = opts || {};
  const id = `pwWatch${Math.random().toString(36).slice(2, 8)}`;
  const many = m.branches.length > 1 || !!o.branchTitles;
  const row = (r) => el("li", { class: `pw-row pw-watch-row ${r.state}` },
    pwMark(...(PW_WATCH_MARK[r.state] || PW_WATCH_MARK.info)),
    el("div", { class: "pw-row-main" }, el("span", { class: "pw-watch-kind", text: r.label }), el("b", { text: r.who }),
      el("div", { class: `small ${r.state === "carry" || r.state === "look" ? "warn-text" : "pw-sub"}`, text: r.text })),
    r.links.length ? el("div", { class: "pw-watch-go" }, ...r.links.map((l) => pwLink(l.href, l.label))) : null);
  const body = el("div", { class: "pw-watch-body", id, hidden: !m.open },
    ...m.branches.map((b) => el("div", { class: "pw-watch-b" },
      many ? el("h4", { class: "pw-watch-bh" }, b.branch || "ไม่ระบุสาขา", b.amber ? el("span", { class: "pw-n warn", text: ` ต้องแก้ ${pwN(b.amber)}` }) : null) : null,
      b.rows.length ? el("ul", { class: "pw-list" }, ...b.rows.map(row)) : el("p", { class: "muted small", text: "ไม่มีใครครบทดลองงาน เปลี่ยนอัตรา เริ่มงาน หรือลาออกในงวดนี้" }))),
    el("p", { class: "muted small pw-watch-foot", text: "อัตราหลังทดลองงานที่ยังไม่ได้ใส่ ทำให้ช่องอัตราของคนนั้นเป็นสีเหลือง และส่งออกเงินเดือนไม่ได้จนกว่าจะแก้" }));
  const btn = el("button", { class: "pw-fold", type: "button", "aria-expanded": String(m.open), "aria-controls": id },
    "ต้องตรวจก่อนสรุปเงินเดือน", el("span", { class: "pw-fold-chev", "aria-hidden": "true", text: "›" }));
  const card = el("div", { class: `card pw-card pw-watch${m.open ? " open" : ""}${m.amber || m.look ? " has-amber" : ""}` },
    el("h3", { class: "pw-h pw-watch-h" }, btn,
      el("span", { class: `pw-n ${m.amber || m.look || w.failed ? "warn" : m.info ? "" : "ok"} pw-watch-say`, text: m.say }),
      ...m.chips.map((c) => el("span", { class: "pw-watch-chip", text: `${c.label} ${pwN(c.n)}` }))),
    body);
  btn.addEventListener("click", () => {
    const open = body.hidden;
    body.hidden = !open; card.classList.toggle("open", open); btn.setAttribute("aria-expanded", String(open));
    if (onToggle) onToggle(open);
  });
  return card;
}

// The truck-only dates of one pay month (rule.truck_days["YYYY-MM"], full ISO dates) as the owner types them: day numbers, "2, 3, 4"
const pwTruckSay = (list) => (Array.isArray(list) ? list : []).filter((d) => /^\d{4}-\d\d-\d\d$/.test(String(d))).map((d) => String(Number(String(d).slice(8, 10)))).join(", ");
const pwHasMonth = (map, month) => !!map && typeof map === "object" && Object.prototype.hasOwnProperty.call(map, month);

// What the pay page sends when the pay rule form is saved: only what changed. A box left empty is null; a number that is no number
// is sent as typed, so the server says what is wrong with it. truck_days = { month, text, none, shown } of the วันออกรถ box (owner, 29 Nov
// 2026): typed days set the month, "ไม่มีวันออกรถ" with the box empty settles it with none, an emptied box forgets the month. shown = the
// days the box was filled with from the timetable's own count (a month it counts by itself, pwTruckFill): left as they were, nothing is
// sent -- the month stays automatic (review, 29 Nov 2026: the box showed only part of the list, and a day added there dropped the rest).
function pwRuleChanges(rule, v) {
  const r = rule || {}, out = {};
  const was = (x) => (x == null || x === "" ? null : Number(x));
  const now = (x) => { const t = String(x == null ? "" : x).replace(/,/g, "").trim(); return t === "" ? null : Number.isFinite(Number(t)) ? Number(t) : String(x).trim(); };
  if (v.pay_group && v.pay_group !== (r.pay_group || "")) out.pay_group = v.pay_group;
  for (const k of ["commission_pct", "bag_rate", "rate2", "sso", "savings_amount", "savings_cap"]) {
    if (!(k in v)) continue;
    const n = now(v[k]);
    if (n !== was(r[k])) out[k] = n;
  }
  if ("bonus" in v && !!v.bonus !== !!r.bonus) out.bonus = !!v.bonus;
  if ("rides_with" in v && (v.rides_with || null) !== (r.rides_with || null)) out.rides_with = v.rides_with || null;
  const t = v.truck_days;
  if (t && PW_MONTH_RE.test(t.month || "")) {
    const has = pwHasMonth(r.truck_days, t.month), was = has ? pwTruckSay(r.truck_days[t.month]) : null;
    const text = String(t.text == null ? "" : t.text).trim();
    if (typeof t.shown === "string") {              // a month the timetable counts by itself: only a change made in the box is sent
      if (text) { if (text !== t.shown) out.truck_days = { month: t.month, days: text }; }
      else if (t.none) out.truck_days = { month: t.month, days: "" };
      else if (has && t.shown !== "") out.truck_days = { month: t.month, clear: true };   // emptied: the timetable's own count again
    }
    else if (text) { if (text !== was) out.truck_days = { month: t.month, days: text }; }
    else if (t.none) { if (was !== "") out.truck_days = { month: t.month, days: "" }; }
    else if (has) out.truck_days = { month: t.month, clear: true };
  }
  // งดเบี้ยขยัน of the pay month on screen (owner, 29 Nov 2026; HQ withheld SB-PD028 and SB-PD049 in 10/2026): ticked with his reason,
  // or taken back; a reason changed on a month already ticked is sent again
  const b = v.bonus_off;
  if (b && PW_MONTH_RE.test(b.month || "")) {
    const has = pwHasMonth(r.bonus_off, b.month), was = has ? String(r.bonus_off[b.month] || "") : null;
    const why = String(b.why == null ? "" : b.why).trim();
    if (b.off) { if (!has || why !== was) out.bonus_off = { month: b.month, off: true, why }; }
    else if (has) out.bonus_off = { month: b.month, off: false };
  }
  return out;
}

// คืนสะสม (owner, 29 Nov 2026: "cant tick คืนสะสม"): what the three buttons and the undo send for the pay month on screen. ไม่คืน (owner,
// 29 Nov 2026, SB-FR081: "ไม่คืน โกงน้ำแข็งบริษัท") needs its reason; the others send none (the server clears it)
const PW_REFUND_SAY = { pay: "คืนในงวดนี้", paid: "คืนแล้ว", withheld: "ไม่คืน" };
const PW_REFUND_GROUP_FIRST = "ยังไม่มีกติกาคิดเงิน — เลือกกลุ่มคิดเงินที่ แก้กติกาคิดเงินของคนนี้ ก่อน แล้วค่อยกดคืนสะสม";
const PW_REFUND_WHY = "ไม่คืน: ต้องใส่เหตุผลก่อน";
const pwRefundNeedsGroup = (p) => !!(p && !p.rule && !pwGone(p));
function pwRefundBody(kind, month, note) {
  if (!kind) return { savings_refund: null };
  if (kind !== "withheld") return { savings_refund: kind, savings_refund_month: month };
  const why = String(note == null ? "" : note).replace(/\s+/g, " ").trim().slice(0, 200);
  return why ? { savings_refund: kind, savings_refund_month: month, savings_refund_note: why } : null;       // null: no reason, nothing to send
}
// "บันทึกแล้ว: ไม่คืน — โกงน้ำแข็งบริษัท" -- the decision as the refund cell and the rule form say it
function pwRefundSaid(by) {
  if (!by || !PW_REFUND_SAY[by.kind]) return "";
  const note = by.kind === "withheld" && by.note ? ` — ${by.note}` : "";
  return `${PW_REFUND_SAY[by.kind]}${note}${by.late ? ` (งวด ${pwMonthShort(by.month)})` : ""}`;
}

// the views a link of this page opens, and the pages under them (a loan from the loan list, the inbox from a check page): the bar shows
// on these only; any other page reached later (the sidebar) forgets the way back (review, 29 Nov 2026)
const PW_BACK_VIEWS = [[/^#employee=/, ["employee", "employees"]], [/^#driver-days(\/|$)/, ["driverDays"]], [/^#attendance(\/|$)/, ["attendance"]],
  [/^#accounts-in(\/|$)/, ["inboxCheck", "accounts"]], [/^#loans?(=|\/|$)/, ["loans", "loan"]], [/^#documents?(=|\/|$)/, ["documents", "document"]],
  [/^#cash-fuel(\/|$)/, ["cashFuel"]]];
const pwBackViews = (href) => { const hit = PW_BACK_VIEWS.find(([re]) => re.test(String(href || ""))); return hit ? hit[1].slice() : []; };

// the way back, remembered for this tab only: { month, emp, who, views, at }
function pwRemember(month, p, href) {
  const views = pwBackViews(href);
  if (!views.length) return;
  try { sessionStorage.setItem(PW_BACK_KEY, JSON.stringify({ month, emp: p && p.id, who: p ? pwWho(p) : "", views, at: Date.now() })); } catch (e) { /* storage blocked: no bar */ }
}
function pwForget() { try { sessionStorage.removeItem(PW_BACK_KEY); } catch (e) { /* blocked */ } }
const PW_VIEW_OK = /^[A-Za-z]{1,40}$/;
function pwBackMarker(now) {
  let b = null;
  try { b = JSON.parse(sessionStorage.getItem(PW_BACK_KEY) || "null"); } catch (e) { return null; }
  if (!b || typeof b !== "object" || !PW_MONTH_RE.test(b.month || "") || !(Number(b.at) > 0)) return null;
  if ((now || Date.now()) - Number(b.at) > PW_BACK_HOURS * 3600e3) return null;
  const views = Array.isArray(b.views) ? b.views.filter((v) => typeof v === "string" && PW_VIEW_OK.test(v)) : [];
  if (!views.length) return null;
  return { month: b.month, emp: pwIsId(b.emp) ? b.emp : null, who: typeof b.who === "string" ? b.who.slice(0, 80) : "", views };
}
const pwMonthShort = (key) => { const [y, m] = String(key).split("-").map(Number); return `${TH_MONTHS[m - 1]} ${y}`; };

// app.js showView: every page but this one shows "← กลับไปคำนวณเงินเดือน <เดือน>" while a way back is remembered
function pwBackBar(view) {
  const bar = typeof document !== "undefined" ? document.getElementById("pwBack") : null;
  if (!bar) return;
  let back = view === "payroll" ? null : pwBackMarker();
  if (back && !back.views.includes(view)) { pwForget(); back = null; }   // a page the link did not open: the way back is over
  bar.hidden = !back;
  if (!back) { bar.replaceChildren(); return; }
  fill(bar, el("a", { class: "pw-back-a", href: pwBackHash(back.month, back.emp), text: `← กลับไปคำนวณเงินเดือน ${pwMonthShort(back.month)}` }),
    back.who ? el("span", { class: "muted small pw-back-who", text: back.who }) : null,
    el("button", { class: "pw-back-x", type: "button", "aria-label": "ปิดแถบนี้", title: "ปิดแถบนี้", text: "×", onclick: () => { pwForget(); bar.hidden = true; } }));
}

// ------------------------------------------------------------------ the money (owner, 29 Nov 2026), pure helpers (Node tests)
// the pay forms per branch (owner, 29 Nov 2026: "dont forget to แยกสาขา" ... "one sheet only required"): สระบุรี's two in HQ's order
// (พนักงานขับรถ, ช่าง+ออฟฟิศ+ฝ่ายผลิต), then แก่งคอย's one for everyone there
const PW_FORMS = ["drv", "fac", "kk"];
const PW_EXPORT_FORM = { drv: "drivers", fac: "workers", kk: "kk" };          // the export endpoint's names for the forms
const PW_DRIVER_GROUPS = ["DRV-A", "DRV-B", "DRV-C", "DRV-D", "DRV-E", "DRV-F", "KK-DRV"];     // เบี้ยขยัน is for drivers only (owner, 27 Nov 2026)
// the inputs drawn as plain columns beside the money: only those the marks do not already show (v9's yellow % / บาทต่อซอง / วันออกรถ)
const PW_INPUT_COLS = { pct: { label: "% ค่าคอม", short: "% คอม" }, bag_rate: { label: "บาทต่อซอง", short: "บาท/ซอง" },
  truck: { label: "วันออกรถ", short: "วันออกรถ" }, rate2: { label: "อัตราออกรถ (บาท/วัน)", short: "อัตราออกรถ" },
  ot_rate: { label: "บาทต่อชั่วโมง OT", short: "บาท/ชม. OT" } };
const PW_SUM_KEYS = ["income", "deductions"];                      // drawn a little bolder; รับสุทธิ is bold
const PW_SEARCH_MS = 180;                                          // a pause in typing before both wide tables are drawn again (a phone)

// baht as the forms print it: no satang when whole ("9,936"), else two places ("1,703.90")
const pwBaht = (v) => {
  if (v == null || v === "") return "";
  const n = Number(v);
  if (!Number.isFinite(n)) return "";
  return n.toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
};

// which pay form a person is on: the server's money.form; without it the same rule as app/payroll_money.py form_of (แก่งคอย: one
// form for everyone there, by his branch, else an SB-KK code)
function pwFormOf(p) {
  const f = p && p.money && p.money.form;
  if (PW_FORMS.includes(f)) return f;
  const g = (p && p.group) || "", b = (p && p.branch) || "";
  if (b === "แก่งคอย" || (!b && /^SB-KK/i.test((p && p.code) || ""))) return "kk";
  if (g) return PW_DRIVER_GROUPS.includes(g) ? "drv" : "fac";
  return /^SB-PD/i.test((p && p.code) || "") || String((p && p.position) || "").startsWith("พนักงานขับรถ") ? "drv" : "fac";
}

// One money figure -> { text, cls, title }. cls: "" final, "carry" a stand-in (amber, with its reason), "part" not final but a part is
// known (grey: that part), "miss" not final and nothing known ("ยังไม่ครบ"), "na" not his (empty). Never a made-up number as final.
function pwMoneyText(it, label, why) {
  if (!it || typeof it !== "object" || it.state === "na") return { text: "", cls: "na", title: null };
  const lab = label ? `${label}: ` : "";
  const reason = it.why || why || "";
  if (it.value != null && it.state !== "miss") {
    if (it.state === "carry") return { text: pwBaht(it.value), cls: "carry", title: `${lab}ใช้ค่าแทน — ${reason || "รอยืนยัน"}` };
    return { text: pwBaht(it.value), cls: "", title: it.how ? `${lab}${it.how}` : null };
  }
  if (it.partial != null) return { text: pwBaht(it.partial), cls: "part", title: `${lab}ยังไม่ครบ (ที่รู้แล้ว ${pwBaht(it.partial)}) — ${reason || "ยังไม่มีตัวเลข"}` };
  return { text: "ยังไม่ครบ", cls: "miss", title: `${lab}${reason || "ยังไม่มีตัวเลข"}` };
}
// a person's figure for one money column (an item, a total or a balance); a total that is not final says what it waits for
function pwMoneyCell(m, key, label) {
  if (!m || typeof m !== "object") return { text: "", cls: "na", title: null };
  const it = (m.items || {})[key] || m[key];
  const waits = ["income", "deductions", "net"].includes(key) ? (m.missing || []).filter(Boolean).join(" · ") : "";
  return pwMoneyText(it, label, waits);
}

// the columns of one form: the input columns, the money columns (the server's money_columns, in its order, those this form shows) and
// the header groups over them ({group, span, first})
function pwFormCols(d, form) {
  const f = ((d && d.forms) || {})[form];
  if (!f) return { inputs: [], money: [], groups: [] };
  const want = new Set(f.columns || []);
  const money = ((d && d.money_columns) || []).filter((c) => c && want.has(c.key));
  const inputs = (f.inputs || []).filter((k) => PW_INPUT_COLS[k]).map((k) => ({ key: k, ...PW_INPUT_COLS[k] }));
  const groups = [];
  money.forEach((c) => { const g = groups[groups.length - 1]; if (g && g.group === (c.group || "")) g.span += 1; else groups.push({ group: c.group || "", span: 1, first: c.key }); });
  return { inputs, money, groups };
}
// an input as its column shows it: % for the commission, plain numbers otherwise
const pwInputText = (key, v) => (v == null || v === "" || !Number.isFinite(Number(v)) ? "" : key === "pct" ? `${pwN(v)}%` : pwN(v));

// one sum of a form's totals row: the Σ, grey with "ยังไม่ครบ n คน" when some of it is not final yet
function pwTotalsText(t, key) {
  const sums = (t && t.sums) || {}, n = Number(((t && t.partial) || {})[key] || 0);
  if (!(key in sums)) return { text: "", cls: "na", title: null };
  return n ? { text: pwBaht(sums[key]), cls: "part", title: `รวมเฉพาะส่วนที่รู้แล้ว — ยังไม่ครบ ${pwN(n)} คน` } : { text: pwBaht(sums[key]), cls: "", title: null };
}

// One form's export status (the server's export_status) -> what its part of the card shows: { enabled, button, say, tone, mark, rows,
// more, n, notes, owes }. rows: what is to be cleared, in the server's order (the month's own blockers, then the people: red, then amber), the
// first `max`; a person's row has his id (the jump to his row). A form of a month HQ worked out is a copy of HQ's figures: always
// enabled; notes = its people HQ's sheet does not have whose figures are not final (nothing to clear, said only); owes = leavers who
// will still owe on a loan after this pay (owner, 29 Dec 2026): beside the button, which stays on. mark = what the
// heading's mark says to a screen reader. Pure (Node tests).
function pwExportRow(u) {
  return { kind: u.kind || "", id: u.kind === "person" && typeof u.id === "string" && u.id ? u.id : null, who: u.who || "",
    month: u.kind === "prev" && PW_MONTH_RE.test(u.month || "") ? u.month : null, why: u.why || "",
    tone: u.kind === "person" && u.state === "carry" ? "carry" : "miss" };
}
function pwExportView(st, max) {
  const s = st && typeof st === "object" ? st : {};
  const cap = Number.isInteger(max) && max > 0 ? max : 10;
  const list = (x) => (Array.isArray(x) ? x : []).filter((u) => u && typeof u === "object").map(pwExportRow);
  const rows = list(s.undone), notes = s.hq ? list(s.notes) : [];
  const enabled = !!s.ok && (s.hq || !rows.length);
  const n = rows.length;
  // ready and not yet downloaded reads green "พร้อมแล้ว" (owner, 29 Nov 2026: "can i get a พร้อมแล้ว status")
  const tone = s.hq ? "info" : !enabled ? "miss" : s.changed ? "carry" : "ok";
  const mark = s.hq ? "สำเนาตามใบ HQ" : !enabled ? "ยังส่งออกไม่ได้" : s.changed ? "มีการแก้หลังส่งออก" : s.exported ? "ส่งออกแล้ว" : "พร้อมแล้ว";
  const label = s.label || "";
  return { enabled, n, tone, mark, rows: rows.slice(0, cap), more: Math.max(0, rows.length - cap), notes, owes: list(s.owes),
    button: enabled ? s.button || `ดาวน์โหลด Excel ${label}`.trim() : s.button || `ยังส่งออกไม่ได้ — เคลียร์ ${pwN(n)} รายการก่อน`,
    say: s.say || (enabled ? "พร้อมแล้ว — ยังไม่ได้ส่งออก" : "") };
}

// สะสม / ค้าง of the unfolded person, spelled out: "ยกมา 21,300 + หักงวดนี้ 500 = ยกไป 21,800 (ตามใบ HQ 10/2026)"
const pwBalVal = (x) => (!x ? "ยังไม่ครบ" : x.value != null ? pwBaht(x.value) : x.partial != null ? `${pwBaht(x.partial)} (ยังไม่ครบ)` : "ยังไม่ครบ");
function pwSaveSay(m) {
  const items = (m && m.items) || {}, bf = (m && m.save_bf) || {}, cf = (m && m.save_cf) || {};
  const sv = items.savings || {}, rf = items.refund || {};
  let s = `ยกมา ${pwBalVal(bf)}`;
  if (sv.state && sv.state !== "na") s += ` + หักงวดนี้ ${pwBalVal(sv)}`;
  if (rf.state && rf.state !== "na") s += ` − คืน ${pwBalVal(rf)}`;
  s += ` = ยกไป ${pwBalVal(cf)}`;
  if (bf.why) s += ` (${bf.why})`;
  if (cf.state && cf.state !== "ok" && cf.why && cf.why !== bf.why) s += ` — ${cf.why}`;
  if (cf.note) s += ` · ${cf.note} (เงินสะสมอยู่กับบริษัท)`;          // ไม่คืน: why the balance went to 0
  return s;
}
function pwOweSay(m) {
  const ln = ((m && m.items) || {}).loan || {}, bf = (m && m.owe_bf) || {}, cf = (m && m.owe_cf) || {};
  if ((!ln.state || ln.state === "na") && Number(bf.value) === 0 && Number(cf.value) === 0) return "ไม่มีเงินกู้ค้าง";
  const card = Number(ln.card || 0);
  let s = `ยกมา ${pwBalVal(bf)}`;
  if (ln.state && ln.state !== "na") s += ` − หักงวดนี้ ${pwBalVal(ln)}${card > 0 ? ` (ทำบัตร ${pwBaht(card)})` : ""}`;
  s += ` = ยกไป ${pwBalVal(cf)}`;
  if (cf.state && cf.state !== "ok" && cf.why) s += ` — ${cf.why}`;
  return s;
}
// จ่ายโดย in words, from the labels the server sends with the form's totals (the page itself names no account and no number)
function pwPaidSay(d, form, key) {
  const pay = ((((d || {}).forms || {})[form] || {}).totals || {}).pay || {};
  return (pay[key || "none"] || pay.none || {}).label || "ยังไม่ระบุ";
}

// the file name the server gives (Content-Disposition, UTF-8 first), or the fallback; never a path
const pwSafeName = (n) => String(n || "").replace(/[\\/:*?"<>|\u0000-\u001f]/g, "").trim().slice(0, 150);
function pwFileName(cd, fallback) {
  const s = String(cd || "");
  const star = /filename\*\s*=\s*UTF-8''([^;]+)/i.exec(s);
  if (star) { try { const n = pwSafeName(decodeURIComponent(star[1].trim().replace(/^"|"$/g, ""))); if (n) return n; } catch (e) { /* a bad escape: the plain name */ } }
  const plain = /filename\s*=\s*"([^"]+)"/i.exec(s) || /filename\s*=\s*([^;]+)/i.exec(s);
  return (plain && pwSafeName(plain[1])) || fallback;
}

// the page reads again EVERY time it comes back into view (owner, 29 Nov 2026: "why again?" -- the page was left open in a tab while
// ถูกแล้ว was pressed on the drop-box check page, and the dot stayed yellow; a 20-second wait let a quick return keep the old answer,
// review 29 Nov 2026). Cheap when nothing changed: the server answers "same" to the stamp the page holds. Never while he is typing in
// a rule form or a dialog, nor while a read or a download is on its way (review, 29 Nov 2026: a redraw mid-download put the buttons
// back on, and a second export could start beside the first).
const pwShouldReload = (s) => !!(s && s.onPage && !s.busy && !s.editing && !s.exporting);

// งดเบี้ยขยัน needs schema_v99.sql (the server says so through the export status's need)
const pwHasV99 = (d) => !Object.values((d && d.export) || {}).some((s) => s && s.need === "schema_v99.sql");

// ------------------------------------------------------------------ loading
function openPayroll(sub) {
  showView("payroll");
  const want = pwParseSub(sub);
  pwForget();                                 // back on the pay page: the bar has done its job
  if (want.emp) {                             // from another page's way back: that person open, every filter off so he shows
    pw_.people.add(want.emp);
    Object.assign(pw_, { focus: want.emp, filter: "all", branch: "", group: "", status: "", kind: "", q: "" });
  }
  // always read again on opening (owner, 29 Nov 2026: "why again?" -- a fix made on another page, e.g. ถูกแล้ว on the drop-box check
  // page, stayed yellow here for up to a minute while the server's 60-second copy lasted)
  return pwLoad(want.month, true);
}

// quiet = the read on return to the tab: the table stays as it is, and an answer the same as the one on screen is not drawn again
async function pwLoad(month, fresh, quiet) {
  const seq = ++pw_.seq;                      // a slow answer for an older month must not overwrite a newer one
  showErr("pwError", "");
  const want = month || pw_.def;
  const same = !!(pw_.data && pw_.data.ready !== false && want && pw_.data.month === want);
  pw_.busy = true;
  pwDrawBar(want);
  if (!same) { fill($("pwBody"), el("p", { class: "muted", text: "กำลังโหลด…" })); pw_.scrollAt = {}; }
  const qs = new URLSearchParams();
  if (month) qs.set("month", month);
  if (fresh) qs.set("fresh", "true");
  if (quiet && same && pw_.data.stamp) qs.set("have", pw_.data.stamp);
  let d;
  try { d = await api(`/api/payroll/checklist${qs.toString() ? `?${qs}` : ""}`); }
  catch (err) {
    if (seq !== pw_.seq) return;
    if (quiet && same) { pw_.busy = false; pwDrawBar(want); showErr("pwError", `โหลดใหม่ไม่สำเร็จ: ${err.message} — ตัวเลขบนหน้านี้อาจไม่ใช่ล่าสุด`); return; }
    pw_.busy = false; pw_.data = null;
    pwDrawBar(want);
    fill($("pwBody"), el("button", { class: "btn", type: "button", text: "ลองใหม่", onclick: () => pwLoad(month, fresh) }));
    showErr("pwError", `โหลดไม่สำเร็จ: ${err.message}`);
    return;
  }
  if (seq !== pw_.seq) return;
  pw_.busy = false;
  if (pwSameAnswer(d, pw_.data)) { pwDrawBar(want); return; }     // nothing changed: the page stays exactly as it is
  const y = quiet && typeof window !== "undefined" ? window.scrollY : null;
  pw_.data = d && typeof d === "object" ? d : {};
  const months = (pw_.data.months || []).filter((m) => PW_MONTH_RE.test(m));
  if (months.length) pw_.months = months;
  if (!month && PW_MONTH_RE.test(pw_.data.month || "")) pw_.def = pw_.data.month;
  pwRender();
  if (y != null && window.scrollY !== y) window.scrollTo(0, y);
}

// the server's "nothing changed" (it was sent the stamp of the answer on screen)
const pwSameAnswer = (d, had) => !!(d && d.same === true && had && had.stamp && d.stamp === had.stamp);

// Back in view (another tab, or another window: focus): read the month on screen again, quietly (the table stays until the answer
// arrives: pwLoad's "same" path). Not while a rule form is open or a dialog is up -- what he typed would be lost.
function pwOnVisible(e) {
  if (typeof document === "undefined") return;
  if (document.visibilityState === "hidden" || (e && e.type === "blur")) { pw_.hiddenAt = pw_.hiddenAt || Date.now(); return; }
  const was = pw_.hiddenAt;
  pw_.hiddenAt = 0;
  const view = $("payrollView");
  const editing = !!document.querySelector("#pwBody details.pw-rule[open]");
  if (!was || !pwShouldReload({ hiddenMs: Date.now() - was, onPage: !!(view && !view.hidden), busy: pw_.busy, editing, exporting: !!pw_.exporting })) return;
  const month = (pw_.data && PW_MONTH_RE.test(pw_.data.month || "")) ? pw_.data.month : "";
  pwLoad(month, true, true);
}
if (typeof document !== "undefined" && typeof document.addEventListener === "function") document.addEventListener("visibilitychange", pwOnVisible);
if (typeof window !== "undefined" && typeof window.addEventListener === "function") { window.addEventListener("blur", pwOnVisible); window.addEventListener("focus", pwOnVisible); }

// The month select (changing it sets the hash, so Back works) and the reload button.
function pwDrawBar(selected) {
  const months = pw_.months.slice();
  if (PW_MONTH_RE.test(selected || "") && !months.includes(selected)) months.push(selected);
  months.sort().reverse();
  const sel = months.length ? el("select", { class: "pw-month", "aria-label": "งวดเงินเดือน (วันที่ 26 ถึง 25 ตั้งชื่อตามเดือนของวันที่ 25)",
    onchange: (e) => goHash(`#payroll/${e.target.value}`) }, ...months.map((m) => el("option", { value: m, text: pwMonthLabel(m) }))) : null;
  if (sel && selected) sel.value = selected;
  fill($("pwBar"), sel,
    el("button", { class: "btn", type: "button", disabled: pw_.busy, title: "ดึงข้อมูลล่าสุดจากทุกแหล่งอีกครั้ง", text: pw_.busy ? "กำลังโหลด…" : "โหลดใหม่",
      onclick: () => pwLoad(selected || "", true) }));
}

// ------------------------------------------------------------------ the page
function pwRender() {
  const d = pw_.data;
  if (d.ready === false) {        // the table of pay rules is not there yet: say which file to run, and nothing else
    pw_.months = [];
    pwDrawBar("");
    fill($("pwBody"), el("div", { class: "edit-banner" }, "ยังใช้หน้านี้ไม่ได้ — ต้องรันไฟล์ ", el("strong", { text: d.need || "schema_v93.sql" }), " ใน Supabase ก่อน"));
    return;
  }
  pwDrawBar(d.month || "");
  pwKeepScroll();                 // the whole page is drawn again: where the tables were scrolled to is read before they go
  const failed = (d.failed || []).filter(Boolean);
  // the order a phone reads it in: the numbers, what to do, what to decide, the long lists, then the rules
  // (at the bottom, after the tables: owner, 30 Dec 2026)
  fill($("pwBody"),
    pwTiles(d),
    pwPeriodNote(d),
    typeof pwCashBox === "function" ? pwCashBox(d) : null,                  // สรุปเงินสด: static/paycash.js
    pwWatchEl(d.watch, d.month || "", pw_.watch && pw_.watch.month === d.month ? pw_.watch.open : null, (open) => { pw_.watch = { month: d.month, open }; }),
    pwExportCard(d),
    typeof pwTransferBox === "function" ? pwTransferBox(d) : null,          // ไฟล์โอนธนาคาร: static/paytransfer.js
    pwFilesCard(d),
    pwDecisionsCard(d),
    pwKindsCard(d),
    pwPeopleCard(d),
    pwRulesCard(d),
    failed.length ? el("p", { class: "muted small pw-failed", text: `โหลดไม่ได้บางส่วน: ${failed.join(", ")}` }) : null);
  pwDrawPeople();
  pwShowFocus();
}

// the person a way back (or a saved pay rule) asked for: in view, unfolded
function pwShowFocus() {
  const id = pw_.focus;
  if (!id) return;
  pw_.focus = null;
  const row = [...document.querySelectorAll("#pwPeople tr.pw-person")].find((r) => r.dataset.pwId === id);
  if (row) row.scrollIntoView({ block: "center" });
}

// One line under the tiles when the period is not an ordinary ended one: HQ already worked it out, or it is still running.
function pwPeriodNote(d) {
  const n = Number(d.hq_done || 0);
  if (n > 0) return el("p", { class: "pw-period small", text: `งวดนี้ HQ คิดและจ่ายแล้ว (มีใบ HQ ${pwN(n)} คน) — ตัวเงินในตารางเป็นยอดตามใบ HQ · รายการหักใช้ยอดจากใบ HQ ของงวดนี้ ช่องอื่นแสดงเฉพาะข้อมูลที่ IceBox มีเอง` });
  if (d.closed === false) return el("p", { class: "pw-period small", text: `งวดนี้ยังไม่จบ${pwDmy(d.end) ? ` (ถึง ${pwDmy(d.end)})` : ""} — ตรวจข้อมูลถึงเมื่อวานเท่านั้น` });
  return null;
}

// ------------------------------------------------------------------ the downloads and their status (owner, 29 Nov 2026)
// Under the tiles, one part a form: its status first ("ส่งออกแล้ว dd/mm/yyyy hh:mm โดย ...", or that the figures changed since), then
// its download -- the owner only, and only once nothing is undone; until then the button says how many items to clear and the list
// under it names each one (a person: a jump to his row, unfolded; the month before: a link to it). One part a form: สระบุรี's two, then
// แก่งคอย's one (its own workbook, one sheet for everyone there).
// what one download holds (owner, 29 Nov 2026: "i need the full package"): the v9 tabs, then HQ's own papers (รับสด: the cash pay list,
// เซ็นรับสลิป: the slip sign sheet -- each only when someone of the form is paid that way). The server's export status says the
// form's own tabs (tabs: app/payroll_export.py tabs, as the file name); an older answer without them reads the whole set.
const PW_EXPORT_TABS = "สรุป · วิธีคิด · คำนวณ · สลิป · รับสด · เซ็นรับสลิป";
const pwExportTabs = (st) => (Array.isArray(st && st.tabs) && st.tabs.length ? st.tabs.join(" · ") : PW_EXPORT_TABS);

function pwExportCard(d) {
  const owner = pwCanEdit();
  const month = PW_MONTH_RE.test(d.month || "") ? d.month : "";
  if (!month || !d.forms || !d.export) return null;
  const parts = PW_FORMS.filter((f) => d.forms[f] && d.export[f]).map((f) => {
    const v = pwExportView(d.export[f]);
    const inside = pwExportTabs(d.export[f]);
    const item = (r) => el("li", {}, pwMark(r.tone), el("span", {}, r.id
      ? el("button", { class: "pw-inline pw-exp-who", type: "button", text: r.who || "ดูคนนี้", title: "ไปที่แถวของคนนี้", onclick: () => pwJumpTo(r.id) })
      : r.month ? el("a", { class: "pw-link", href: `#payroll/${r.month}`, text: `งวด ${pwMonthShort(r.month)}` }) : null,
      r.why ? `${r.id || r.month ? " — " : ""}${r.why}` : null));
    const list = v.rows.length ? el("ul", { class: "pw-who pw-exp-list" }, ...v.rows.map(item)) : null;
    const rest = v.more ? el("details", { class: "pw-exp-more" }, el("summary", { class: "small", text: `ดูอีก ${pwN(v.more)} รายการ` }),
      el("ul", { class: "pw-who pw-exp-list" }, ...pwExportView(d.export[f], v.n).rows.slice(v.rows.length).map(item))) : null;
    // a month HQ worked out: who of this form is not on HQ's sheet and not final -- said, nothing to clear (the month is HQ's)
    const notes = v.notes.length ? el("details", { class: "pw-exp-more" },
      el("summary", { class: "small", text: `ไม่อยู่ในใบ HQ ตัวเลขยังไม่ครบ ${pwN(v.notes.length)} คน` }),
      el("ul", { class: "pw-who pw-exp-list" }, ...v.notes.map(item))) : null;
    const owes = v.owes.length ? el("div", { class: "pw-exp-owes" },
      el("p", { class: "small warn-text", text: `ลาออกแต่ยังค้างเงินกู้ ${pwN(v.owes.length)} คน — ส่งออกได้ แต่ควรดูก่อน` }),
      el("ul", { class: "pw-who pw-exp-list" }, ...v.owes.map(item))) : null;
    // whose daily wage does not go with the pay group, or starts only after this month: said, nothing to clear (owner, 29 Dec 2026)
    const wages = (d.people || []).filter((p) => p && p.id && !p.hold && p.money && p.money.form === f).map((p) => [p, pwWageOf(p)]).filter((x) => x[1]);
    const wage = wages.length ? el("div", { class: "pw-exp-owes" },
      el("p", { class: "small warn-text", text: `ค่าแรงควรตรวจ ${pwN(wages.length)} คน — ส่งออกได้ แต่ควรดูก่อน` }),
      el("ul", { class: "pw-who pw-exp-list" }, ...wages.map(([p, w]) => item({ id: p.id, who: pwWho(p), why: w.text, tone: "carry" })))) : null;
    // one download at a time (review, 29 Nov 2026): while one runs every button is off, and the one running says so
    const on = v.enabled && !pw_.exporting;
    return el("div", { class: `pw-exp ${v.tone}`.trim() },
      el("div", { class: "pw-exp-head" }, pwMark(v.tone, v.mark), el("b", { text: d.forms[f].label || f }),
        v.say ? el("span", { class: "small pw-sub", text: ` · ${v.say}` }) : null),
      owner ? el("button", { class: `btn small${v.enabled ? " primary" : ""}`, type: "button", text: pw_.exporting === f ? "กำลังเตรียมไฟล์…" : v.button,
        disabled: !on, "data-pw-exp": f, "data-ok": v.enabled ? "1" : "0", "data-text": v.button,
        title: v.enabled ? `ชุดเต็มตามแบบ HQ (${d.forms[f].label || f}): ${inside} · กดแล้วบันทึกว่าส่งออก` : null,
        onclick: v.enabled ? (e) => pwDownload(f, e.currentTarget) : null }) : v.enabled ? null : el("p", { class: "muted small", text: v.button }),
      owner ? el("p", { class: "muted small pw-exp-tabs", text: `ในไฟล์: ${inside}` }) : null,
      owes, wage, list, rest, notes);
  });
  return parts.length ? el("div", { class: "pw-export" }, ...parts) : null;
}

// a person of an export's list: his row in view, unfolded, every filter off so he shows
function pwJumpTo(id) {
  if (!id) return;
  pw_.people.add(id);
  Object.assign(pw_, { focus: id, filter: "all", branch: "", group: "", status: "", kind: "", q: "" });
  pwRender();
}

// one form as the final Excel (สรุป, วิธีคิด, คำนวณ, สลิป, รับสด, เซ็นรับสลิป), and the export recorded: POST with the figures this page shows (their
// fingerprint). 409 = not ready, or the figures changed since the page was read: the page reads again and shows why. One at a time
// (review, 29 Nov 2026): the other form's button is off until this one is done; the server holds a lock as well.
async function pwDownload(form, btn) {
  const d = pw_.data || {}, month = d.month;
  const st = (d.export || {})[form] || {};
  if (!PW_MONTH_RE.test(month || "") || !PW_EXPORT_FORM[form] || pw_.exporting) return;
  pw_.exporting = form;
  pwExportButtons(form, btn);
  showErr("pwError", "");
  let failed = null;
  try {
    if (!isPlainAscii(state.token)) throw new Error(NOT_ENGLISH_KEYS);
    const pin = hrPinValue();
    const res = await fetch("/api/payroll/export", { method: "POST", headers: { "Content-Type": "application/json", "X-App-Token": state.token, ...(pin ? { "X-HR-Pin": pin } : {}) },
      body: JSON.stringify({ month, form: PW_EXPORT_FORM[form], fingerprint: st.fingerprint || "" }) });
    if (!res.ok) {
      let msg = `HTTP ${res.status}`;
      try { const x = (await res.json()).detail; if (typeof x === "string" && x) msg = x; } catch (e) { /* not json */ }
      const err = new Error(msg); err.status = res.status; throw err;
    }
    const label = ((d.forms || {})[form] || {}).label || form;
    const name = pwFileName(res.headers.get("Content-Disposition"), `เงินเดือน ${label} ${month}.xlsx`);
    const u = URL.createObjectURL(await res.blob());
    const a = el("a", { href: u, download: name });
    document.body.append(a); a.click(); a.remove();
    setTimeout(() => URL.revokeObjectURL(u), 5000);
  } catch (err) {
    failed = err;
  } finally {
    pw_.exporting = null;
  }
  if (failed && failed.status !== 409) { pwExportButtons(null); showErr("pwError", `ดาวน์โหลดไม่สำเร็จ: ${failed.message}`); return; }
  try { await pwLoad(month, true, true); } catch (e) { /* pwLoad says so itself */ }   // 409: what is undone now; done: ส่งออกแล้ว
  pwExportButtons(null);               // the read failed or found nothing new (nothing drawn again): the buttons back as they were
  if (failed) showErr("pwError", failed.message);
}

// The export card's buttons: all off while a download runs ("กำลังเตรียมไฟล์…" on the one pressed), else each as its status says
// (data-ok / data-text, set when it was drawn). Run again after the read that follows a download: when that read fails nothing is
// drawn again, and the buttons would stay off (review, 29 Nov 2026).
function pwExportButtons(running, pressed) {
  const all = typeof document !== "undefined" && typeof document.querySelectorAll === "function" ? [...document.querySelectorAll("button[data-pw-exp]")] : [];
  if (pressed && !all.includes(pressed)) all.push(pressed);
  for (const b of all) {
    if (running) { b.disabled = true; if (b === pressed || (b.dataset && b.dataset.pwExp === running)) b.textContent = "กำลังเตรียมไฟล์…"; }
    else if (b.isConnected !== false) { b.disabled = !(b.dataset && b.dataset.ok === "1"); if (b.dataset && b.dataset.text) b.textContent = b.dataset.text; }
  }
}

function pwGoPeople() { pwDrawPeople(); const c = $("pwPeopleCard"); if (c) c.scrollIntoView({ block: "start" }); }

// Four tiles, all about the people being paid this period (someone who left earlier and only waits for savings, and a branch that
// is set aside, are in the first tile's small print). They are buttons: they set the per-person table's filter and take you to it.
function pwTiles(d) {
  const s = d.summary || {};
  const tile = (label, value, sub, tone, filter) => el("button", { class: `kpi kpi-btn ${tone}`.trim(), type: "button", title: "ดูรายชื่อในตาราง รายคน",
    onclick: () => { pw_.filter = filter; pw_.kind = ""; pw_.status = ""; pwGoPeople(); } },
    el("div", { class: "kpi-label", text: label }), el("div", { class: "kpi-value", text: pwN(value) }), el("div", { class: "kpi-sub", text: sub }));
  const sub = [Number(s.left_before || 0) > 0 ? `ลาออกแล้ว รอคืนเงินสะสม ${pwN(s.left_before)} คน` : "", `HQ จ่ายเอง ${pwN(s.hq_paid)} คน`, d.days ? `งวดนี้ ${pwN(d.days)} วัน` : "",
    Number(s.hold || 0) > 0 ? `${pwHoldSay()} ${pwN(s.hold)} คน` : ""];
  return el("div", { class: "pw-tiles" },
    tile("คนที่ต้องจ่าย", s.worked != null ? s.worked : s.people, sub.filter(Boolean).join(" · "), "", "all"),
    tile("พร้อมคำนวณ", s.ok, "ข้อมูลของงวดนี้ครบทุกช่องที่ต้องใช้", s.ok > 0 ? "ok" : "", "ok"),
    tile("ใช้ค่าแทนอยู่", s.carry, "ไม่ขาด แต่ยังมีช่องที่เป็นค่าแทน — ยืนยันได้ในขั้นต่อไป", s.carry > 0 ? "warn" : "", "carry"),
    tile("ยังขาดข้อมูล", s.miss, "มีช่องที่ยังไม่มีข้อมูลเลย", s.miss > 0 ? "bad" : "", "miss"));
}

// A rule as the server writes it ("ค่าแรง = วัน × 120 · ค่าคอม = (ยอดขาย − ค่าน้ำมันรถ) × 5% · ...") drawn part by part: what is paid in
// bold, each part kept whole on a wide screen. skip = leave a part out (the group table has a column of its own for เบี้ยขยัน).
function pwFormula(text, skip) {
  return String(text || "").split(" · ").filter((part) => part && !(skip && skip(part))).flatMap((part, i) => {
    const at = part.indexOf(" = ");
    const node = el("span", { class: "pw-f" }, at > 0 ? el("b", { text: part.slice(0, at) }) : null, at > 0 ? part.slice(at) : part);
    return i ? [el("span", { class: "pw-f-sep", "aria-hidden": "true", text: " · " }), node] : [node];
  });
}

// กติกาที่ใช้คิดเงิน: the workbook's written rules, open (owner, 27 Nov 2026), after the tables (owner, 30 Dec 2026). One line per pay group
// (how it is worked out, with the group's real numbers; how many people; เบี้ยขยัน as a drawn tick or dash) and the general rules
// under it; on a phone each group becomes a small block. All of it is the server's "rules".
function pwRulesCard(d) {
  const r = d.rules || {};
  const groups = (r.groups || []).filter(Boolean), general = (r.general || []).filter(Boolean);
  if (!groups.length && !general.length) return null;
  const row = (g) => {
    const n = Number(g.people || 0), hold = Number(g.hold || 0);
    return el("tr", { class: n && hold >= n ? "hold" : "" },
      el("td", { class: "pw-r-g" }, el("b", { text: g.group || "" }), g.label ? el("span", { text: g.label }) : null,
        n && hold >= n ? el("span", { class: "pw-chip", text: pwHoldSay() }) : null),
      el("td", { class: "pw-r-f" }, ...pwFormula(g.formula, (part) => part.startsWith("เบี้ยขยัน"))),
      el("td", { class: "pw-r-n" }, n ? `${pwN(n)} คน` : el("span", { class: "muted", text: "–" }),
        hold && hold < n ? el("span", { class: "pw-r-h", text: `(พักไว้ ${pwN(hold)})` }) : null),
      el("td", { class: "pw-r-b" }, pwMark(g.bonus ? "ok" : "na", g.bonus ? "ได้เบี้ยขยัน" : "ไม่มีเบี้ยขยัน"),
        el("span", { class: "pw-r-bt", "aria-hidden": "true", text: g.bonus ? " เบี้ยขยัน" : " ไม่มีเบี้ยขยัน" })));
  };
  const body = el("div", { class: "pw-rules", id: "pwRules", hidden: !pw_.rules },
    el("div", { class: "pw-rules-in" },
      groups.length ? el("table", { class: "pw-rtable" },
        el("thead", {}, el("tr", {}, el("th", { scope: "col", text: "กลุ่ม" }), el("th", { scope: "col", text: "คิดอย่างไร" }),
          el("th", { scope: "col", class: "pw-r-n", text: "จำนวนคน" }), el("th", { scope: "col", class: "pw-r-b", text: "เบี้ยขยัน" }))),
        el("tbody", {}, ...groups.map(row))) : null,
      general.length ? el("div", { class: "pw-rules-gen" }, el("h4", { text: "กติกาทั่วไป" }), el("ul", {}, ...general.map((t) => el("li", { text: t })))) : null));
  const btn = el("button", { class: "pw-fold", type: "button", "aria-expanded": String(pw_.rules), "aria-controls": "pwRules" },
    "กติกาที่ใช้คิดเงิน", el("span", { class: "pw-fold-chev", "aria-hidden": "true", text: "›" }));
  const card = el("div", { class: `card pw-card pw-rules-card${pw_.rules ? " open" : ""}` },
    el("h3", { class: "pw-h" }, btn, r.source ? el("span", { class: "muted small", text: ` ${r.source}` }) : null), body);
  btn.addEventListener("click", () => {
    pw_.rules = !pw_.rules;
    body.hidden = !pw_.rules; card.classList.toggle("open", pw_.rules); btn.setAttribute("aria-expanded", String(pw_.rules));
  });
  return card;
}

// ต้องอัปโหลด / ต้องทำ: the files to drop in and the buttons to press, in the server's order (the order to do them).
function pwFilesCard(d) {
  const files = (d.files || []).filter(Boolean);
  const left = files.filter((f) => f.state === "bad" || f.state === "warn").length;
  return el("div", { class: "card pw-card pw-files-card" },
    el("h3", { class: "pw-h" }, "ต้องอัปโหลด / ต้องทำ", files.length ? el("span", { class: "muted small", text: left ? ` เหลือ ${left} จาก ${files.length} อย่าง` : " ครบแล้ว" }) : null),
    files.length ? el("ul", { class: "pw-list" }, ...files.map((f) => el("li", { class: "pw-row" },
      pwMark(f.state === "ok" || f.state === "warn" || f.state === "bad" ? f.state : "info", PW_FILE_SAY[f.state] || PW_FILE_SAY.info, true),
      el("div", { class: "pw-row-main" }, el("strong", { text: f.title || f.key || "" }), f.summary ? el("div", { class: "small pw-sub", text: f.summary }) : null),
      pwLink(f.link, f.link_label))))
      : el("p", { class: "muted small", text: "ไม่มีอะไรต้องอัปโหลดหรือกดเพิ่มสำหรับงวดนี้" }));
}

// "ครบ a · ค่าแทน b · ขาด c จาก n คน" (parts that are zero are left out). Nobody needing it is "ไม่มีใครต้องใช้" only when that
// is known: a kind the server marks with a note ("not known yet") says so instead, and one only a branch that is set aside needs
// says that ("แก่งคอยพักไว้ก่อน 28 คน"). The numbers never include that branch (k.hold = how many of its people need this input).
function pwKindCount(k) {
  const hold = Number(k.hold || 0);
  if (!Number(k.need || 0)) return el("span", { class: `pw-count ${k.note ? "pw-unknown" : "muted"}`, text: k.note ? "ยังไม่รู้" : hold ? `${pwHoldSay()} ${pwN(hold)} คน` : "ไม่มีใครต้องใช้" });
  const parts = [["ok", "ครบ", k.ok], ["warn", "ค่าแทน", k.carry], ["bad", "ขาด", k.miss]].filter((x) => Number(x[2] || 0) > 0);
  return el("span", { class: "pw-count", title: hold ? `ไม่นับ ${pwHoldSay()} ${pwN(hold)} คน` : null },
    ...parts.flatMap(([tone, word, n], i) => [i ? " · " : null, el("span", { class: `pw-n ${tone}`, text: `${word} ${pwN(n)}` })]),
    `${parts.length ? " " : ""}จาก ${pwN(k.need)} คน`);
}

// the same three numbers as one thin stacked bar (the count beside it says it in words)
function pwMeter(k) {
  const need = Number(k.need || 0);
  if (!need) return null;
  const part = (tone, n) => (Number(n || 0) > 0 ? el("i", { class: tone, style: `width:${(100 * Number(n) / need).toFixed(2)}%` }) : null);
  return el("span", { class: "pw-meter", "aria-hidden": "true" }, part("ok", k.ok), part("warn", k.carry), part("bad", k.miss));
}

// เบิกล่วงหน้า only: the lines of the mid-month lists that are nobody's on the pay list (no staff code, someone who left, someone HQ
// pays), folded under the kind's own line. All of it is the server's "advance_unmatched": who (as the list writes it), amount, file, why.
function pwUnmatched(list) {
  const rows = (list || []).filter(Boolean);
  if (!rows.length) return null;
  const body = el("ul", { class: "pw-who", id: "pwUnmatched", hidden: !pw_.unmatched },
    ...rows.map((r) => el("li", {}, pwMark("info", "จับคู่กับพนักงานไม่ได้"),
      el("span", {}, el("b", { text: r.who || "ไม่มีชื่อ" }), ` — ${fmtMoney(r.amount)} บาท`, r.why ? ` · ${r.why}` : null,
        r.file ? el("span", { class: "muted", text: ` · ${r.file}` }) : null))));
  const btn = el("button", { class: "pw-fold", type: "button", "aria-expanded": String(pw_.unmatched), "aria-controls": "pwUnmatched" },
    `ชื่อในใบเบิกที่จับคู่กับพนักงานไม่ได้ ${pwN(rows.length)} รายการ`, el("span", { class: "pw-fold-chev", "aria-hidden": "true", text: "›" }));
  const box = el("div", { class: `pw-unm small${pw_.unmatched ? " open" : ""}` }, btn, body);
  btn.addEventListener("click", () => {
    pw_.unmatched = !pw_.unmatched;
    body.hidden = !pw_.unmatched; box.classList.toggle("open", pw_.unmatched); btn.setAttribute("aria-expanded", String(pw_.unmatched));
  });
  return box;
}

// One input of the calculation. The row unfolds (a real button: Tab, Enter / Space) to list who is not ok: people with something
// of their own to fix first, then one line for the many who share the same words ("107 คน"). The names are one press away, in the table.
// d = the whole answer: the เบิกล่วงหน้า line also carries the names of the lists that found nobody (pwUnmatched).
function pwKind(k, i, d) {
  const rows = (k.rows || []).filter(Boolean), more = Number(k.more || 0);
  const can = rows.length > 0 || more > 0;
  const key = k.key || `kind${i}`;
  const id = `pwKind${i}`;
  const body = can ? el("div", { class: "pw-kind-body", id, hidden: !pw_.kinds.has(key) }) : null;
  const draw = () => { if (!body.firstChild) fill(body,
    el("ul", { class: "pw-who" }, ...rows.map((r) => el("li", {}, pwMark(r.state),
      el("span", {}, el("b", { text: r.who || "" }), r.detail ? ` — ${r.detail}` : null)))),
    el("p", { class: "small pw-more" }, more > 0 ? `และอีก ${pwN(more)} คน · ` : null,
      el("button", { class: "pw-inline", type: "button", text: "ดูรายชื่อทั้งหมดในตาราง รายคน",
        onclick: () => { pw_.kind = key; pw_.filter = "all"; pw_.status = ""; pwGoPeople(); } }))); };
  // flat children: stacked in a narrow card, one aligned line (title | count | bar | source) in a wide one (see .pw-kinds in app.css)
  const src = [k.source ? el("span", { text: k.source }) : null,
    k.note ? el("span", { class: "pw-unknown", text: k.note }) : null,
    k.later ? el("span", { class: "pw-later" }, el("i", { text: "รอขั้นต่อไป" }), ` ${k.later}`) : null].filter(Boolean);
  // the mark's spoken label follows the words beside it: "not known yet", or only a branch that is set aside needs it
  const nobody = !Number(k.need || 0);
  const inner = [pwMark(k.state, nobody && k.note ? "ยังไม่รู้" : nobody && Number(k.hold || 0) ? pwHoldSay() : null, true),
    el("span", { class: "pw-kind-top" }, el("strong", { text: k.title || key }), pwKindCount(k)),
    pwMeter(k),
    src.length ? el("span", { class: "muted small pw-src" }, ...src) : null,
    can ? el("span", { class: "pw-chev", "aria-hidden": "true", text: "›" }) : null];
  const item = el("li", { class: `pw-kind${can && pw_.kinds.has(key) ? " open" : ""}` });
  const head = can ? el("button", { class: "pw-kind-btn", type: "button", "aria-expanded": String(pw_.kinds.has(key)), "aria-controls": id,
    onclick: () => {
      const open = !pw_.kinds.has(key);
      if (open) { pw_.kinds.add(key); draw(); } else pw_.kinds.delete(key);
      body.hidden = !open; item.classList.toggle("open", open); head.setAttribute("aria-expanded", String(open));
    } }, ...inner) : el("div", { class: "pw-kind-btn plain" }, ...inner);
  if (can && pw_.kinds.has(key)) draw();
  item.append(el("div", { class: "pw-kind-head" }, head, pwLink(k.link, k.link_label)));
  if (body) item.append(body);
  const loose = key === "advance" ? pwUnmatched((d || {}).advance_unmatched) : null;
  if (loose) item.append(loose);
  return item;
}

function pwKindsCard(d) {
  const kinds = (d.kinds || []).filter(Boolean);
  const later = kinds.some((k) => k.later);
  const hold = Number((d.summary || {}).hold || 0);
  return el("div", { class: "card pw-card" },
    el("h3", { class: "pw-h" }, "ข้อมูลที่ต้องใช้คำนวณ", kinds.length ? el("span", { class: "muted small", text: ` ${kinds.length} อย่าง ตามลำดับช่องในแบบคำนวณ` }) : null),
    hold ? el("p", { class: "muted small pw-later-say" }, el("span", { class: "pw-chip", text: pwHoldSay() }),
      ` ตัวเลขทุกบรรทัดไม่นับ ${pwN(hold)} คนนี้`) : null,
    later ? el("p", { class: "muted small pw-later-say" }, el("span", { class: "pw-later" }, el("i", { text: "รอขั้นต่อไป" })),
      " = ยังไม่มีที่ลงหรือยืนยันในระบบ อัปโหลดหรือกดอะไรในหน้านี้ก็ยังไม่เป็นสีเขียว — จะทำได้ในขั้นต่อไปของงานนี้") : null,
    kinds.length ? el("ul", { class: "pw-list pw-kinds" }, ...kinds.map((k, i) => pwKind(k, i, d))) : el("p", { class: "muted small", text: "ยังไม่มีรายการข้อมูลของงวดนี้" }));
}

// ------------------------------------------------------------------ รายคน
const pwCellState = (c) => (c && ["ok", "carry", "miss"].includes(c.state) ? c.state : "na");       // anything unknown counts as "not needed"
const pwCellText = (c) => (!c ? "" : c.text || (c.value != null && c.value !== "" ? (typeof c.value === "number" ? pwN(c.value) : String(c.value)) : ""));
// the ช่องที่ยังไม่ครบ filter: one input that is not ok, or (PW_NET_KIND) a รับสุทธิ that is not final or amber
const PW_NET_KIND = "~net";
const pwKindOpen = (p, key) => (key === PW_NET_KIND ? !!(p && p.money && p.money.state && p.money.state !== "ok") : ["carry", "miss"].includes(pwCellState(((p && p.cells) || {})[key])));

function pwPeopleCard(d) {
  const people = (d.people || []).filter(Boolean);
  const paid = people.filter((p) => !pwGone(p)), gone = people.length - paid.length;
  const counted = paid.filter((p) => !p.hold), aside = paid.length - counted.length;       // a branch that is set aside is in no count
  const n = (st) => counted.filter((p) => p.state === st).length;       // the same people the tiles count
  const seg = (kind, label, opts) => el("div", { class: "seg", role: "group", "aria-label": label },
    ...opts.map(([value, text, title]) => el("button", { class: "segbtn", type: "button", "data-pw": kind, "data-v": value, text, title: title || null,
      onclick: () => { pw_[kind] = value; pwDrawPeople(); } })));
  const extra = [aside ? `${pwHoldSay()} ${pwN(aside)} คน` : "", gone ? `ลาออกแล้ว รอคืนเงินสะสม ${pwN(gone)} คน` : ""].filter(Boolean).join(" · ");
  const branches = [...new Set(people.map((p) => p.branch).filter(Boolean))]
    .sort((a, b) => pwRank(PW_BRANCHES, a) - pwRank(PW_BRANCHES, b) || a.localeCompare(b, "th"));
  if (pw_.branch && !branches.includes(pw_.branch)) pw_.branch = "";
  const groups = new Map();           // n = the people counted, h = those set aside with their branch
  paid.forEach((p) => { if (!p.group) return; const g = groups.get(p.group) || { label: p.group_label || "", n: 0, h: 0 }; g[p.hold ? "h" : "n"] += 1; groups.set(p.group, g); });
  const none = paid.filter((p) => !p.group).length;
  if (pw_.group && !(groups.has(pw_.group) || (pw_.group === PW_NO_GROUP && none))) pw_.group = "";
  const groupN = (x) => (x.h ? (x.n ? `${pwN(x.n)} + พักไว้ ${pwN(x.h)}` : `พักไว้ก่อน ${pwN(x.h)}`) : pwN(x.n));
  const groupSel = el("select", { id: "pwGroup", "aria-label": "กลุ่มคิดเงิน", onchange: (e) => { pw_.group = e.target.value; pwDrawPeople(); } },
    el("option", { value: "", text: "ทุกกลุ่ม" }),
    ...[...groups].sort((a, b) => pwRank(PW_GROUPS, a[0]) - pwRank(PW_GROUPS, b[0]) || a[0].localeCompare(b[0]))
      .map(([g, x]) => el("option", { value: g, text: `${g}${x.label ? ` · ${x.label}` : ""} (${groupN(x)})` })),
    none ? el("option", { value: PW_NO_GROUP, text: `ยังไม่ได้ตั้งกลุ่ม (${none})` }) : null);
  groupSel.value = pw_.group;
  // every status with its count, so the few who are not simply "ทำงาน" can be found
  const byStatus = (key) => people.filter((p) => (p.status || {}).key === key).length;
  if (pw_.status && !byStatus(pw_.status)) pw_.status = "";
  const statusSel = el("select", { id: "pwStatus", "aria-label": "สถานะพนักงาน", onchange: (e) => { pw_.status = e.target.value; pwDrawPeople(); } },
    el("option", { value: "", text: "ทุกสถานะ" }),
    ...PW_STATUSES.map((key) => el("option", { value: key, disabled: !byStatus(key), text: `${PW_STATUS_SAY[key]} (${pwN(byStatus(key))})` })));
  statusSel.value = pw_.status;
  // "who is not ok for input X": the same list a kind's line counts (so never a branch that is set aside)
  const cols = (d.columns || []).filter((c) => c && c.key);
  const open = (key) => people.filter((p) => !p.hold && pwKindOpen(p, key)).length;
  if (pw_.kind && !open(pw_.kind)) pw_.kind = "";
  const kindSel = el("select", { id: "pwKindSel", "aria-label": "ช่องที่ยังไม่ครบ", onchange: (e) => { pw_.kind = e.target.value; pwDrawPeople(); } },
    el("option", { value: "", text: "ทุกช่อง" }),
    open(PW_NET_KIND) ? el("option", { value: PW_NET_KIND, text: `รับสุทธิยังไม่ครบ / ค่าแทน (${pwN(open(PW_NET_KIND))})` }) : null,
    ...cols.filter((c) => open(c.key)).map((c) => el("option", { value: c.key, text: `ยังไม่ครบ: ${c.label || c.key} (${pwN(open(c.key))})` })));
  kindSel.value = pw_.kind;
  const money = !!d.forms;
  const legend = el("div", { class: "pw-legend small muted" },
    ...["ok", "carry", "miss", "na"].map((st) => el("span", {}, pwMark(st), ` ${st === "ok" ? "มีข้อมูลของงวดนี้" : st === "carry" ? "ค่าแทน / รอยืนยัน" : st === "miss" ? "ขาด" : "ไม่มีในงวดนี้"}`)),
    money ? el("span", {}, el("span", { class: "pw-lg-m carry", text: "1,000" }), " เงินที่ใช้ค่าแทน") : null,
    money ? el("span", {}, el("span", { class: "pw-lg-m part", text: "1,000" }), " ยังไม่ครบ (เฉพาะส่วนที่รู้แล้ว)") : null,
    el("span", { text: money ? "เลื่อนตารางไปทางขวาเพื่อดูเงิน · กดที่แถวเพื่อดูหมายเหตุและวิธีคิดเงิน" : "กดที่แถวเพื่อดูหมายเหตุของทุกช่อง" }));
  return el("div", { class: "card pw-card", id: "pwPeopleCard" },
    el("h3", { class: "pw-h", text: money ? "รายคน และเงินเดือน" : "รายคน" }),
    el("div", { class: "pw-tools", id: "pwTools" },
      // the four numbers are the people the tiles count; who else is in the table is said in words under the tools (a phone has no hover)
      seg("filter", "กรองตามความครบของข้อมูล", [["all", `ทั้งหมด ${pwN(counted.length)}`],
        ["miss", `ยังขาด ${pwN(n("miss"))}`], ["carry", `ค่าแทน ${pwN(n("carry"))}`], ["ok", `พร้อม ${pwN(n("ok"))}`]]),
      seg("branch", "กรองตามสาขา", [["", "ทุกสาขา"], ...branches.map((b) => [b, b])]),
      groupSel, statusSel, kindSel,
      el("input", { type: "text", id: "pwSearch", inputmode: "search", autocomplete: "off", placeholder: "ค้นหา: รหัส ชื่อ ชื่อเล่น สถานะ", "aria-label": "ค้นหาพนักงาน", value: pw_.q,
        oninput: (e) => { pw_.q = e.target.value; clearTimeout(pw_.qTimer); pw_.qTimer = setTimeout(pwDrawPeople, PW_SEARCH_MS); } }),
      el("span", { class: "muted small pw-shown", id: "pwCount", role: "status" })),
    extra ? el("p", { class: "muted small pw-extra", text: `ในตารางมีอีก ${pwN(aside + gone)} คนที่ไม่นับในตัวเลขข้างบน: ${extra}` }) : null,
    legend,
    el("div", { id: "pwPeople" }));
}

// where each form's table is scrolled to, into pw_.scrollAt (review, 29 Nov 2026: the reload on return drew the whole page first, so
// reading the new, empty tables lost both positions -- now read before anything is replaced)
function pwKeepScroll() {
  if (typeof document === "undefined") return;
  document.querySelectorAll("#pwPeople .pw-tablewrap[data-pw-form]").forEach((w) => { pw_.scrollAt[w.dataset.pwForm] = [w.scrollLeft, w.scrollTop]; });
}

// The table only (the toolbar stays, so the search box keeps its focus while typing).
function pwDrawPeople() {
  const d = pw_.data, box = $("pwPeople");
  if (!d || !box) return;
  document.querySelectorAll("#pwTools .segbtn").forEach((b) => {
    const on = pw_[b.dataset.pw] === b.dataset.v;
    b.classList.toggle("active", on); b.setAttribute("aria-pressed", String(on));
  });
  [["pwStatus", "status"], ["pwKindSel", "kind"]].forEach(([id, k]) => { const s = $(id); if (s && s.value !== pw_[k]) s.value = pw_[k]; });
  const cols = (d.columns || []).filter((c) => c && c.key), all = (d.people || []).filter(Boolean);
  const q = pwNorm(pw_.q);
  // "ยังขาด / ค่าแทน / พร้อม" are about the people being paid (what the tiles count); someone who only waits for savings shows under
  // "ทั้งหมด" and under his own status, and the people of a branch that is set aside under "ทั้งหมด" or when their branch is chosen
  const mine = (p) => !p.hold || pw_.branch === p.branch;
  const rows = all.filter((p) => (pw_.filter === "all" || (p.state === pw_.filter && mine(p) && (!pwGone(p) || pw_.status === "left_before")))
    && (!pw_.branch || p.branch === pw_.branch)
    && (!pw_.group || (!pwGone(p) && (pw_.group === PW_NO_GROUP ? !p.group : p.group === pw_.group)))
    && (!pw_.status || (p.status || {}).key === pw_.status)
    && (!pw_.kind || (mine(p) && pwKindOpen(p, pw_.kind)))
    && (!q || pwNorm(`${p.code} ${p.name} ${p.nickname || ""} ${(p.status || {}).label || ""}`).includes(q)));
  $("pwCount").textContent = rows.length === all.length ? `แสดง ${pwN(rows.length)} คน` : `แสดง ${pwN(rows.length)} จาก ${pwN(all.length)} คน`;
  if (!rows.length) { fill(box, el("p", { class: "muted small pw-none", text: all.length ? "ไม่มีใครตรงกับตัวกรองนี้" : "ยังไม่มีรายชื่อของงวดนี้" })); return; }
  const has = (list, c) => list.some((p) => pwCellState((p.cells || {})[c.key]) !== "na");
  const empty = cols.filter((c) => c.key !== "group" && !has(all, c));
  // where each table was scrolled to: drawing again (a search letter, a reload on return) keeps the money columns he was looking at
  pwKeepScroll();
  // one table per HQ form (owner, 29 Nov 2026: "split like HQ"); an older answer without forms keeps the one table of marks
  const forms = d.forms && typeof d.forms === "object" ? PW_FORMS.filter((f) => d.forms[f]) : [];
  const sections = forms.length
    ? forms.map((f) => pwFormTable(d, f, rows.filter((p) => pwFormOf(p) === f), all.filter((p) => pwFormOf(p) === f), cols, has))
    : [pwFormTable(d, "", rows, all, cols, has)];
  fill(box, ...sections,
    empty.length ? el("p", { class: "muted small pw-empty-cols", text: `ช่องที่ยังไม่มีข้อมูลของใครในงวดนี้ ไม่แสดงในตาราง: ${empty.map((c) => c.label || c.key).join(", ")}` }) : null);
  box.querySelectorAll(".pw-tablewrap[data-pw-form]").forEach((w) => { const at = pw_.scrollAt[w.dataset.pwForm]; if (at) { w.scrollLeft = at[0]; w.scrollTop = at[1]; } });
}

// One of HQ's forms: its heading (how many people, how many final, รับสุทธิ in all), one wide table -- รหัส / ชื่อ sticky, the marks
// (the inputs someone ON THIS FORM has), the plain input columns, then the money columns of this form under their groups -- a totals
// row (the people counted; a branch set aside apart, information only), and how much goes by transfer / in cash.
// f = "" draws the old table of marks alone. rows = the people the filters leave, mine = everyone on this form.
function pwFormTable(d, f, rows, mine, cols, has) {
  if (!rows.length) return null;
  const form = f ? d.forms[f] : null;
  const fc = f ? pwFormCols(d, f) : { inputs: [], money: [], groups: [] };
  const ins = cols.filter((c) => c.key !== "group" && has(mine, c));
  const ncol = 4 + ins.length + fc.inputs.length + fc.money.length + (fc.money.length ? 0 : 1);
  const starts = new Set(fc.groups.map((g) => g.first));
  const groups = new Map();           // one heading per branch + pay group; inside a group the people keep the server's order
  rows.forEach((p) => { const k = pwGone(p) ? "~gone" : `${p.branch || ""}|${p.group || ""}`; if (!groups.has(k)) groups.set(k, []); groups.get(k).push(p); });
  // the people counted first, then those who only wait for savings, and a branch that is set aside last
  // (one person whose own pay is held stays in his group, in his place: the block is set aside only when everyone in it is)
  const aside = (list) => list.every((p) => p.hold);
  const sorted = [...groups.values()].sort((a, b) => Number(aside(a)) - Number(aside(b)) || Number(pwGone(a[0])) - Number(pwGone(b[0]))
    || pwRank(PW_BRANCHES, a[0].branch) - pwRank(PW_BRANCHES, b[0].branch)
    || String(a[0].branch || "").localeCompare(String(b[0].branch || ""), "th")
    || pwRank(PW_GROUPS, a[0].group) - pwRank(PW_GROUPS, b[0].group) || String(a[0].group || "").localeCompare(String(b[0].group || "")));
  const body = el("tbody", {});
  for (const list of sorted) {
    const p0 = list[0], gone = pwGone(p0), hold = aside(list);
    const n = (st) => list.filter((p) => !p.hold && p.state === st).length;       // a block that is set aside shows no red or amber count
    body.append(el("tr", { class: `pw-group${hold ? " hold" : ""}` }, el("th", { colspan: String(ncol), scope: "colgroup" }, el("span", { class: "pw-group-in" },
      el("b", { text: gone ? "ลาออกแล้ว · รอคืนเงินสะสม" : [p0.branch, p0.group || "ยังไม่ได้ตั้งกลุ่ม"].filter(Boolean).join(" · ") }),
      !gone && p0.group_label ? ` ${p0.group_label}` : null,
      el("span", { class: "muted", text: ` · ${pwN(list.length)} คน` }),
      hold ? " " : null, hold ? el("span", { class: "pw-chip", text: pwHoldSay() }) : null,
      n("miss") ? el("span", { class: "pw-n bad", text: ` · ขาด ${pwN(n("miss"))}` }) : null,
      n("carry") ? el("span", { class: "pw-n warn", text: ` · ค่าแทน ${pwN(n("carry"))}` }) : null))));
    list.forEach((p) => body.append(...pwPersonRows(p, cols, ins, fc, starts, ncol)));
  }
  const th = (text, cls, more) => el("th", { scope: "col", class: cls || null, text, ...(more || {}) });
  const inTh = (c, cls) => el("th", { scope: "col", class: cls, title: c.label || null }, el("abbr", { title: c.label || null, text: c.short || c.label || c.key }));
  const two = fc.money.length > 0;
  const lead = (more) => [th("รหัส", "pw-c-code", more), th("ชื่อ", "pw-c-name", more), th("ตำแหน่ง", "pw-c-pos", more), th("สถานะ", "pw-c-st", more)];
  const head = two
    ? el("thead", {},
      el("tr", { class: "pw-hg" }, ...lead({ rowspan: "2" }),
        ins.length + fc.inputs.length ? el("th", { scope: "colgroup", colspan: String(ins.length + fc.inputs.length), class: "pw-hgrp", text: "ข้อมูลที่ใช้คิด" }) : null,
        ...fc.groups.map((g) => el("th", { scope: "colgroup", colspan: String(g.span), class: "pw-hgrp pw-g-start", text: g.group }))),
      el("tr", { class: "pw-hc" }, ...ins.map((c) => inTh(c, "pw-c-in")), ...fc.inputs.map((c) => inTh(c, "pw-c-in pw-c-inp")),
        ...fc.money.map((c) => th(c.label || c.key, `pw-mh${starts.has(c.key) ? " pw-g-start" : ""}${c.key === "net" ? " net" : ""}`))))
    : el("thead", {}, el("tr", {}, ...lead(), ...ins.map((c) => inTh(c, "pw-c-in")), el("th", { scope: "col", class: "pw-c-caret", "aria-label": "ดูรายละเอียด" })));
  const label = form ? form.label || f : "";
  const table = el("table", { class: "pw-table" }, head, body, form && two ? pwTotalsFoot(d, f, ins.length + fc.inputs.length, fc, starts) : null);
  const wrap = el("div", { class: "pw-tablewrap", tabindex: "0", role: "region", "data-pw-form": f || "all",
    "aria-label": `ตาราง${label ? ` ${label}` : "รายคน"} เลื่อนซ้ายขวาได้` }, table);
  if (!form) return wrap;
  const t = form.totals || {}, hold = Number((form.hold || {}).people || 0);
  const net = pwTotalsText(t, "net");
  const filtered = rows.length !== mine.length;
  const pays = Object.entries(t.pay || {}).filter(([, x]) => x && Number(x.people || 0) > 0);
  return el("section", { class: "pw-form", "aria-label": label },
    el("h4", { class: "pw-form-h" }, el("b", { text: label }),
      el("span", { class: "muted", text: `${pwN(t.people)} คน` }),
      Number(t.ok || 0) ? el("span", { class: "pw-n ok", text: `ครบ ${pwN(t.ok)}` }) : null,
      Number(t.carry || 0) ? el("span", { class: "pw-n warn", text: `ค่าแทน ${pwN(t.carry)}` }) : null,
      Number(t.miss || 0) ? el("span", { class: "pw-n bad", text: `ยังไม่ครบ ${pwN(t.miss)}` }) : null,
      el("span", { class: "pw-form-net" }, "รับสุทธิรวม ", el("b", { class: net.cls ? `pw-lg-m ${net.cls}` : null, title: net.title, text: net.text || "0" }), " บาท"),
      hold ? el("span", { class: "muted small", text: `ไม่นับ ${pwHoldSay()} ${pwN(hold)} คน` }) : null),
    wrap,
    two ? el("p", { class: "small muted pw-form-pay" },
      pays.length ? `จ่ายโดย: ${pays.map(([, x]) => `${x.label} ${pwN(x.people)} คน ${pwBaht(x.net)} บาท${x.partial ? ` (ยังไม่ครบ ${pwN(x.partial)} คน)` : ""}`).join(" · ")}` : "",
      filtered ? `${pays.length ? " · " : ""}แถวรวมเป็นยอดของทั้งแบบ ไม่ขึ้นกับตัวกรอง` : "") : null);
}

// the totals row of a form (the people counted, sticky at the bottom of the table), and under it, apart, a branch that is set aside
function pwTotalsFoot(d, f, nInfo, fc, starts) {
  const form = d.forms[f], t = form.totals || {}, h = form.hold || {};
  const row = (cls, title, say, src) => el("tr", { class: cls },
    el("td", { class: "pw-c-code" }, title, el("div", { class: "pw-c-sub", text: say })),
    el("td", { class: "pw-c-name", text: say }), el("td", { class: "pw-c-pos" }), el("td", { class: "pw-c-st" }),
    nInfo ? el("td", { colspan: String(nInfo) }) : null,
    ...fc.money.map((c) => {
      const x = c.key === "paid_by" ? { text: "", cls: "na", title: null } : pwTotalsText(src, c.key);
      return el("td", { class: `pw-m ${x.cls}${starts.has(c.key) ? " pw-g-start" : ""}${c.key === "net" ? " net" : ""}`, title: x.title, text: x.text });
    }));
  return el("tfoot", {},
    Number(h.people || 0) ? row("hold", (d.hold_branches || []).filter(Boolean).join(", ") || PW_HOLD_PAY, `${pwN(h.people)} คน ไม่นับในรวม`, h) : null,
    row("pw-total", "รวม", `${pwN(t.people)} คน`, t));
}

const PW_STATUS_TONE = { new: "info", probation: "warn", resigned: "bad", left_before: "bad" };
const PW_STATE_SAY = { ok: "พร้อมคำนวณ", carry: "ใช้ค่าแทนอยู่", miss: "ยังขาดข้อมูล" };

// One input cell: the mark, and the value beside it when there is one. The note is the hover title (and is in the unfolded row).
function pwCell(c, col) {
  const st = pwCellState(c);
  const text = st === "na" ? "" : pwCellText(c);
  return el("td", { class: `pw-in ${st}`, title: c && c.note ? `${col.label || col.key}: ${c.note}` : null }, pwMark(st), text ? el("span", { class: "pw-v", text }) : null);
}

// A leaver who will still owe on a loan after this pay (payroll_money.leaver_owes, owner 29 Dec 2026): what is left and what would take it
// all this month, with the way to the loan. A notice: nothing on this page changes by it.
function pwOwesEl(p) {
  const o = p.owes;
  if (!o) return null;
  const month = (pw_.data || {}).month;
  const links = (o.loans || []).map((x) => pwGoHref({ to: "loan", id: x.id }, month)).filter((g) => g && g.href && !(isStaff() && !staffMayOpen(g.href.slice(1))));
  return el("div", { class: "pw-owes small" }, pwMark("carry", "ควรตรวจ"),
    el("div", {}, el("b", { class: "warn-text", text: o.text }), o.how ? el("div", { text: o.how }) : null,
      links.length ? el("div", { class: "pw-go" }, ...links.flatMap((g, i) => [i ? " · " : null,
        el("a", { class: "pw-go-a", href: g.href, text: `${g.label}${links.length > 1 ? ` ${pwBaht(o.loans[i].amount)}` : ""} →`, onclick: () => pwRemember(month, p, g.href) })])) : null));
}

// The normal ค่าคอม and บาทต่อซอง of the pay group just chosen, as the form's two boxes show them (owner, 29 Dec 2026: "it didnt auto
// adjust commision for me"): blank for a group that has none. Back on the group he is saved in: his own saved numbers. Pure (Node tests).
function pwGroupFill(rule, group, numbers) {
  const r = rule || {}, n = (numbers || {})[group] || {}, text = (v) => (v == null || v === "" ? "" : String(v));
  return group === (r.pay_group || "") ? { pct: text(r.commission_pct), bag: text(r.bag_rate), own: true } : { pct: text(n.pct), bag: text(n.bag), own: false };
}

// หักสะสม left blank on the rule form: HQ's last sheet decides, so the box says what that takes (owner, 31 Dec 2026, SB-FR006 saving 500 a
// month by HQ's sheet: "it doesnt show up on here i had to type 500 manually") -- the amount as the box's grey placeholder and in the
// line under it. { placeholder, hint }. Pure (Node tests).
function pwSaveHint(p) {
  const base = "0 = ไม่หัก · ว่าง = ตามใบ HQ ล่าสุด", r = (p && p.rule) || {}, c = ((p && p.cells) || {}).savings;
  if (r.savings_amount != null || !c || c.state === "miss") return { placeholder: "", hint: base };
  const v = Number(c.value) || 0;
  return v > 0 ? { placeholder: String(v), hint: `${base} · ตอนนี้หัก ${pwBaht(v)} ตามใบ HQ` } : { placeholder: "", hint: `${base} · ตอนนี้ไม่หัก` };
}

// หักสะสม of a new person (the server's savings_new: on no HQ sheet, nothing set, nothing saved yet): the usual amount and stop of the
// group chosen in the form -- drivers' or everyone else's (the server's savings_usual) -- for the two boxes, his to change; nothing is
// taken until he saves (owner, 31 Dec 2026: "so you can suggest when new ppl come in as well auto suggest"). null: not new, no group
// yet, or a server without savings_usual. Pure (Node tests).
function pwSaveFill(p, group, usual) {
  const r = (p && p.rule) || {}, u = (usual || {})[PW_DRIVER_GROUPS.includes(group) ? "drivers" : "others"];
  if (!p || !p.savings_new || !group || !u || u.amount == null || r.savings_amount != null || r.savings_cap != null) return null;
  return { amount: String(u.amount), cap: u.cap == null ? "" : String(u.cap) };
}

// Does this person's daily wage go with a pay group (the saved one, or the one just chosen in the form)? { kind, badge, text, how } or
// null. "fit": a rate of this period is not the group's normal one. "late": a new wage starts only after this pay month. f = the server's
// wage_facts, end = the period's last day. A notice: no figure, no state and no export changes by it. Pure (Node tests).
function pwWageNote(f, group, numbers, end) {
  if (!f || !(f.rates || []).length) return null;
  const want = ((numbers || {})[group] || {}).rate, l = f.later, now = f.rates.map(pwBaht).join(" / ");
  const off = want != null && f.rates.some((x) => Number(x) !== Number(want));
  const after = l ? `ค่าแรงใหม่ ${pwBaht(l.rate)} เริ่ม ${pwDmy(l.from)} หลังจบงวดนี้ (${pwDmy(end)})` : "";
  const how = `ถ้าจะใช้ทั้งงวดนี้: + ปรับค่าจ้าง ตั้งวันเริ่ม ${pwDmy(f.from)}`;
  if (off) return { kind: "fit", badge: "ค่าแรงไม่ตรงกลุ่ม", how,
    text: [`ค่าแรงงวดนี้ ${now} บาท/วัน แต่กลุ่ม ${group} ปกติ ${pwBaht(want)}`, after].filter(Boolean).join(" · ") };
  if (l && l.look) return { kind: "late", badge: "ค่าแรงใหม่ยังไม่เริ่มงวดนี้", how, text: `${after} · งวดนี้ยังคิด ${now} บาท/วัน` };
  return null;
}
const pwWageOf = (p, group) => pwWageNote(p.wage_facts, group == null ? p.group : group, (pw_.data || {}).group_numbers, (pw_.data || {}).end);

function pwWageEl(p, group) {
  const w = pwWageOf(p, group);
  if (!w) return null;
  const month = (pw_.data || {}).month, g = pwGoHref({ to: "employee", emp: p.id, part: "rates" }, month);
  const link = g && g.href && !(isStaff() && !staffMayOpen(g.href.slice(1)));
  return el("div", { class: "pw-owes small" }, pwMark("carry", "ควรตรวจ"),
    el("div", {}, el("b", { class: "warn-text", text: w.text }), el("div", { text: w.how }),
      link ? el("div", { class: "pw-go" }, el("a", { class: "pw-go-a", href: g.href, text: `${g.label} →`, onclick: () => pwRemember(month, p, g.href) })) : null));
}

// What the unfolded row shows: every input this person needs as "label: value: note", then the ones with nothing in this period.
function pwDetail(p, cols) {
  const cells = p.cells || {};
  const used = cols.filter((c) => pwCellState(cells[c.key]) !== "na");
  const off = cols.filter((c) => !used.includes(c));
  // two rates inside the period (a raise, a change of work) are both said: the rate cell's own words, "350 / 400"
  const has2 = p.rate2 != null && p.rate2 !== "";
  const rateSay = !has2 && (cells.rate || {}).text ? cells.rate.text : fmtMoney(p.rate);
  const rate = pwGone(p) ? "" : p.rate != null && p.rate !== "" ? `ค่าแรง ${rateSay} บาท/วัน${has2 ? ` · อัตราที่สอง ${fmtMoney(p.rate2)} บาท/วัน` : ""}` : "ยังไม่มีค่าแรงในระบบ";
  const st = p.status || {};
  const missing = (p.missing || []).filter(Boolean);
  return el("div", { class: "pw-panel" },
    el("div", { class: "pw-panel-head" }, el("b", { text: pwWho(p) }),
      el("span", { class: "muted small", text: [p.position || "", p.group ? `${p.group}${p.group_label ? ` ${p.group_label}` : ""}` : "", rate, st.label ? `${st.label}${st.detail ? ` (${st.detail})` : ""}` : ""].filter(Boolean).join(" · ") }),
      p.hold ? el("span", { class: "pw-chip", text: pwHoldSay() }) : null),
    // this person's own rule, in the workbook's words with his numbers, above the notes
    p.formula ? el("p", { class: "pw-formula" }, el("span", { class: "pw-formula-k", text: "คิดอย่างไร" }), ...pwFormula(p.formula)) : null,
    missing.length ? el("p", { class: "small pw-lack", text: `ขาด: ${missing.join(", ")}` }) : null,
    pwOwesEl(p),
    pwWageEl(p),
    pwMoneyBlock(p),
    used.length ? el("dl", { class: "pw-notes" }, ...used.flatMap((c) => {
      const x = cells[c.key], xs = pwCellState(x), text = pwCellText(x);
      const cut = c.key === "days" ? pwCutLine(x) : null, note = cut ? cut.note : x.note;
      return [el("div", { class: `pw-note ${xs}` }, el("dt", {}, pwMark(xs), ` ${c.label || c.key}`),
        el("dd", {}, text ? el("b", { class: "pw-v", text }) : null, text && note ? " · " : null, note || (text ? null : el("span", { class: "muted", text: PW_MARK[xs][2] })),
          pwGoEl(p, c.key), c.key === "refund" ? pwRefundEl(p) : c.key === "days" ? pwNoWorkEl(p) : c.key === "advance" ? pwPaperEl(p) : null)),
        // his ตรวจสแกน decisions on a แก่งคอย slip's days: a line of its own, with the way to that table
        cut ? el("div", { class: "pw-note pw-cut" }, el("dt", { text: cut.label }),
          el("dd", {}, el("b", { class: "pw-v", text: cut.value }), " · ", cut.text, pwCutGo(p))) : null];
    })) : el("p", { class: "muted small", text: "คนนี้ไม่มีช่องที่ต้องใช้ในการคำนวณ" }),
    off.length && used.length && !pwGone(p) ? el("p", { class: "muted small pw-off", text: `ไม่มีในงวดนี้: ${off.map((c) => c.label || c.key).join(", ")}` }) : null,
    pwRuleBox(p));
}

// The pay rule's own fields are edited on this page (no other page has them): the owner only -- the server refuses anyone else.
const pwCanEdit = () => !(typeof isStaff === "function" && isStaff());

// "แก้ที่ เวลาทำงาน → · ใบเบิกกลางเดือน หน้า 3 →" under a cell's note: each opens that place on this person and remembers the way back
// A แก่งคอย slip person's days less his ตรวจสแกน decisions (payroll.slip_cut, owner 29 Dec 2026: "on its own line on the pay page"):
// the line's words, and the days cell's own note without them (said once). null: nothing was taken off.
function pwCutLine(c) {
  const cut = c && c.cut;
  if (!cut || !(cut.items || []).length) return null;
  return { label: "หักตามตรวจสแกน", value: `−${pwN(cut.off)} วัน`, text: cut.text, note: String(c.note || "").replace(` · ${cut.text}`, "") };
}

function pwCutGo(p) {
  const month = (pw_.data || {}).month, g = pwGoHref({ to: "attendance", emp: p.id }, month);
  if (!g || !g.href || (isStaff() && !staffMayOpen(g.href.slice(1)))) return null;
  return el("div", { class: "pw-go small" }, el("span", { class: "muted", text: "แก้ที่ " }),
    el("a", { class: "pw-go-a", href: g.href, text: `${g.label} →`, onclick: () => pwRemember(month, p, g.href) }));
}

function pwGoEl(p, key) {
  const month = (pw_.data || {}).month;
  // "แก้ในหน้านี้" opens the rule form: not for someone who left (the form is not there then)
  const links = pwGoLinks(p, key, month).filter((g) => (g.edit ? pwCanEdit() && !pwGone(p) : !(isStaff() && !staffMayOpen(g.href.slice(1)))));
  if (!links.length) return null;
  return el("div", { class: "pw-go small" }, el("span", { class: "muted", text: "แก้ที่ " }),
    ...links.flatMap((g, i) => [i ? el("span", { class: "muted", "aria-hidden": "true", text: " · " }) : null, g.edit
      ? el("button", { class: "pw-inline pw-go-a", type: "button", text: `${g.label} →`, onclick: () => pwOpenRule(p, key) })
      : el("a", { class: "pw-go-a", href: g.href, text: `${g.label} →`, onclick: () => pwRemember(month, p, g.href) })]));
}

// which box of the pay rule form a cell's "แก้ในหน้านี้" puts the cursor in (days: the วันออกรถ box when the form has one)
const PW_RULE_FOCUS = { group: "pay_group", sso: "sso", rate: "rate2", days: "rides_with", savings: "savings_amount", nobonus: "bonus_off" };
const PW_ROUTE_GROUPS = ["DRV-A", "DRV-B", "DRV-C", "DRV-D", "DRV-E"];

function pwOpenRule(p, key) {
  const box = [...document.querySelectorAll(".pw-rule")].find((b) => b.dataset.pwId === p.id);
  if (!box) return;
  box.open = true;
  const field = (key === "days" && box.querySelector('[name="truck_days"]')) || box.querySelector(`[name="${PW_RULE_FOCUS[key] || "pay_group"}"]`);
  box.scrollIntoView({ block: "nearest" });
  if (field) field.focus();
}

// The refund cell's own buttons: paid back in this payroll / already paid back outside it, or the tick taken back. The owner only (the
// server refuses anyone else); also for someone who left before this period, who has no rule form.
function pwRefundEl(p) {
  const month = (pw_.data || {}).month || "";
  if (!pwCanEdit() || !p.id || !PW_MONTH_RE.test(month)) return null;
  // someone paid in this period with no rule yet: his group first -- the server refuses to make one up (review, 29 Nov 2026)
  if (pwRefundNeedsGroup(p)) return el("div", { class: "pw-refund" }, el("span", { class: "muted small", text: PW_REFUND_GROUP_FIRST }));
  const r = p.rule || {}, by = p.refund_by;
  const later = !by && PW_REFUND_SAY[r.savings_refund] && PW_MONTH_RE.test(r.savings_refund_month || "") && r.savings_refund_month > month;
  const msg = el("span", { class: "small pw-rule-msg", role: "status" });
  const btns = [];
  const why = el("input", { name: "savings_refund_note", type: "text", autocomplete: "off", maxlength: "200", placeholder: "เหตุผลที่ไม่คืน (ต้องใส่)",
    "aria-label": "เหตุผลที่ไม่คืนสะสม", value: by && by.kind === "withheld" ? String(by.note || "") : "" });
  const send = async (kind) => {
    const body = pwRefundBody(kind, month, why.value);
    if (!body) { fill(msg, el("span", { class: "warn-text", text: PW_REFUND_WHY })); why.focus(); return; }
    btns.forEach((b) => { b.disabled = true; });
    fill(msg, "กำลังบันทึก…");
    try {
      await api(`/api/payroll/rules/${p.id}`, jsonOpts("PATCH", body));
    } catch (err) {
      btns.forEach((b) => { b.disabled = false; });
      fill(msg, el("span", { class: "warn-text", text: `บันทึกไม่สำเร็จ: ${err.message}` }));
      return;
    }
    pw_.people.add(p.id);
    pw_.focus = p.id;
    await pwLoad(month, true);
  };
  const btn = (text, kind, cls) => { const b = el("button", { class: `btn small${cls ? ` ${cls}` : ""}`, type: "button", text, onclick: () => send(kind) }); btns.push(b); return b; };
  const said = by ? `บันทึกแล้ว: ${pwRefundSaid(by)}`
    : later ? `บันทึกไว้สำหรับงวด ${pwMonthShort(r.savings_refund_month)}: ${pwRefundSaid({ kind: r.savings_refund, note: r.savings_refund_note })}` : "";
  // ไม่คืน: the reason box, then its button (a decision already made can be changed back with ยกเลิก)
  return el("div", { class: "pw-refund" },
    said ? el("span", { class: "muted small", text: said }) : null,
    ...(said ? [btn("ยกเลิก", null)] : [btn("คืนในงวดนี้", "pay", "primary"), btn("คืนแล้ว", "paid"), why, btn("ไม่คืน", "withheld")]), msg);
}

// ไม่ได้ทำงานเลยงวดนี้ (owner, 29 Dec 2026: "if someone didnt work a single day all month just have a button for me to click saying they didnt
// work"): under วันทำงาน, only for someone no source gives a single day of work once the period is over (the server says so:
// person.no_work.can); pressed, the cell's note says when and ยกเลิก takes it back. The owner only.
const PW_NO_WORK = "ไม่ได้ทำงานเลยงวดนี้";
function pwNoWorkEl(p) {
  const month = (pw_.data || {}).month || "", w = p.no_work || {};
  if (!pwCanEdit() || !p.id || !PW_MONTH_RE.test(month) || !(w.can || w.on)) return null;
  const msg = el("span", { class: "small pw-rule-msg", role: "status" });
  const btn = el("button", { class: "btn small", type: "button", text: w.on ? "ยกเลิก" : PW_NO_WORK, onclick: async () => {
    btn.disabled = true;
    fill(msg, "กำลังบันทึก…");
    try {
      await api(`/api/payroll/rules/${p.id}`, jsonOpts("PATCH", { no_work: { month, on: !w.on } }));
    } catch (err) {
      btn.disabled = false;
      fill(msg, el("span", { class: "warn-text", text: `บันทึกไม่สำเร็จ: ${err.message}` }));
      return;
    }
    pw_.people.add(p.id);
    pw_.focus = p.id;
    await pwLoad(month, true);
  } });
  return el("div", { class: "pw-refund" }, btn, msg);
}

// ได้รับจริง (owner, 29 Dec 2026, SB-PD053: he drew 1,500.00 that the signed paper does not have): under เบิกล่วงหน้า, only when หน้าเบิกกลางเดือน
// and the drop box's paper write different amounts. One press settles these two figures; either one changing asks again. The owner only.
function pwPaperEl(p) {
  const month = (pw_.data || {}).month || "", w = ((p.cells || {}).advance || {}).paper;
  if (!pwCanEdit() || !w || !w.row) return null;
  const msg = el("span", { class: "small pw-rule-msg", role: "status" });
  const btn = el("button", { class: "btn small", type: "button", text: w.ok ? "ยกเลิก" : w.amount ? `ได้รับจริง ${pwBaht(w.amount)}` : "ไม่ได้เบิกจริง", onclick: async () => {
    btn.disabled = true;
    fill(msg, "กำลังบันทึก…");
    try {
      await api(`/api/advances/rows/${w.row}`, jsonOpts("PATCH", { paper_ok: w.ok ? null : { amount: w.amount, paper: w.paper } }));
    } catch (err) {
      btn.disabled = false;
      fill(msg, el("span", { class: "warn-text", text: `บันทึกไม่สำเร็จ: ${err.message}` }));
      return;
    }
    pw_.people.add(p.id);
    pw_.focus = p.id;
    await pwLoad(month, true);
  } });
  return el("div", { class: "pw-refund" }, btn, msg);
}

// the วันออกรถ box: anyone with a second rate whose days no driver splits (a เด็กรถ whose driver's days do split his needs none). A
// split the owner's own dates made (split_by "owner") keeps the box, to correct or clear them (review, 29 Nov 2026: a เด็กรถ whose
// driver gives no split this month lost the box once his dates were saved)
function pwTruckOn(p, month) {
  const r = (p && p.rule) || {}, dc = ((p && p.cells) || {}).days || {};
  return !!(month && r.rate2 && (!r.rides_with || !dc.split || dc.split_by === "owner"));
}

// the วันออกรถ box's other place (owner, 29 Nov 2026): the timetable counts the days the scans show as rides by itself, with a
// เด็กรถ switch on every day -- what it counts is said here (cells.days.truck_auto), since this box holds only what was typed or switched on
function pwTruckPick(p, month) {
  if (!p || p.branch !== "สระบุรี") return null;          // the branch whose days come from the timetable (payroll.ATT_BRANCH)
  const to = pwGoHref({ to: "attendance", emp: p.id }, month);
  const a = ((p.cells || {}).days || {}).truck_auto || null;
  const said = a && !a.whole ? `หน้าเวลาทำงานนับวันเด็กรถให้: ${a.days.length ? pwTruckSay(a.days) : "ไม่มี"}${a.auto.length ? ` (อัตโนมัติ ${a.auto.length})` : ""}`
    + " · แก้ในช่องนี้ = ใช้ตามที่ใส่ทั้งหมด · ลบให้ว่าง = กลับไปนับอัตโนมัติ" : "";
  const link = to ? el("a", { class: "pw-go-a small", href: to.href, text: "หรือเปิด/ปิดในหน้าเวลาทำงาน →", onclick: () => pwRemember(month, p, to.href) }) : null;
  return said ? el("span", {}, el("small", { class: "muted", text: said }), " ", link) : link;
}

// what the วันออกรถ box is filled with: a month the timetable counts by itself (cells.days.truck_auto, not settled in the box) shows every
// เด็กรถ day it counts, so a day added here keeps the others (the box saved is the whole list); else what was typed. { text, none, shown }
function pwTruckFill(p, month) {
  const r = (p && p.rule) || {}, a = (((p && p.cells) || {}).days || {}).truck_auto || null;
  if (a && !a.whole) { const text = pwTruckSay(a.listed || a.days); return { text, none: false, shown: text }; }
  const has = pwHasMonth(r.truck_days, month), text = has ? pwTruckSay(r.truck_days[month]) : "";
  return { text, none: has && text === "", shown: null };
}

// กติกาคิดเงินของคนนี้: group, commission, baht per ซอง, เบี้ยขยัน, the second rate, the driver a เด็กรถ rides with, ปกส., หักสะสม (how
// much a month, until how much), and the truck-only days of this period for someone with a second rate who rides with no one driver
function pwRuleBox(p) {
  if (!pwCanEdit() || pwGone(p) || !p.id) return null;
  const r = p.rule || {};
  const d = pw_.data || {}, month = PW_MONTH_RE.test(d.month || "") ? d.month : "";
  const truckOn = pwTruckOn(p, month);
  // งดเบี้ยขยัน of this month: drivers only, once schema_v99.sql is in
  const offOn = !!(month && pwHasV99(d) && PW_DRIVER_GROUPS.includes(r.pay_group || p.group || ""));
  const offHas = offOn && pwHasMonth(r.bonus_off, month);
  const fillT = truckOn ? pwTruckFill(p, month) : { text: "", none: false, shown: null };
  const people = ((pw_.data || {}).people || []).filter(Boolean);
  const drivers = people.filter((x) => x.id !== p.id && !pwGone(x) && (PW_ROUTE_GROUPS.includes(x.group) || x.position === "พนักงานขับรถสาย"))
    .sort((a, b) => String(a.code || "").localeCompare(String(b.code || "")));
  if (r.rides_with && !drivers.some((x) => x.id === r.rides_with)) {
    const was = people.find((x) => x.id === r.rides_with);
    drivers.unshift(was || { id: r.rides_with, code: "", name: "คนขับเดิม (ไม่อยู่ในรายชื่องวดนี้)" });
  }
  const msg = el("span", { class: "small pw-rule-msg", role: "status" });
  const num = (name, label, value, hint, placeholder) => el("label", { class: "pw-rule-f" }, el("span", { text: label }),
    el("input", { name, type: "text", inputmode: "decimal", autocomplete: "off", value: value == null ? "" : String(value), ...(placeholder ? { placeholder } : {}) }),
    hint ? el("small", { class: "muted", text: hint }) : null);
  const saveHint = pwSaveHint(p);
  const group = el("select", { name: "pay_group" }, r.pay_group ? null : el("option", { value: "", text: "ยังไม่ได้ตั้ง" }),
    ...PW_GROUPS.map((g) => el("option", { value: g, text: g })));
  group.value = r.pay_group || "";
  // another group: its normal ค่าคอม and บาทต่อซอง in the boxes, to be changed or saved by him; the wage is only held against it (owner, 29 Dec 2026)
  const fits = el("div", { class: "pw-rule-wide", hidden: true });
  group.addEventListener("change", () => {
    const g = group.value, x = pwGroupFill(r, g, d.group_numbers), f = form.elements;
    for (const [name, v] of [["commission_pct", x.pct], ["bag_rate", x.bag]]) {
      f[name].value = v;
      const box = f[name].closest(".pw-rule-f");
      box.querySelectorAll(".pw-rule-auto").forEach((n) => n.remove());
      if (!x.own) box.append(el("small", { class: "pw-rule-auto", text: v === "" ? `กลุ่ม ${g} ไม่มี` : `ตามกลุ่ม ${g} · แก้ได้` }));
    }
    const note = x.own ? null : pwWageEl(p, g);
    fill(fits, note);
    fits.hidden = !note;
  });
  const rides = el("select", { name: "rides_with" }, el("option", { value: "", text: "ไม่ตามใคร" }),
    ...drivers.map((x) => el("option", { value: x.id, text: `${x.code || ""} ${x.name || ""}${pwNick(x) ? ` (${pwNick(x)})` : ""}`.trim() })));
  rides.value = r.rides_with || "";
  const bonus = el("input", { name: "bonus", type: "checkbox" });
  bonus.checked = !!r.bonus;
  const none = el("input", { name: "truck_none", type: "checkbox" });
  none.checked = fillT.none;
  const trucks = truckOn ? [el("label", { class: "pw-rule-f" }, el("span", { text: `วันออกรถ (${pwN(r.rate2)}) งวดนี้` }),
    el("input", { name: "truck_days", type: "text", inputmode: "numeric", autocomplete: "off", value: fillT.text, placeholder: "เช่น 2, 3, 4" }),
    el("small", { class: "muted", text: `วันที่ในงวด ${pwDmy(d.start)} - ${pwDmy(d.end)} · คั่นด้วย , หรือใส่ 2-4` })),
    el("label", { class: "pw-rule-f pw-rule-c" }, none, el("span", { text: "ไม่มีวันออกรถ" })), pwTruckPick(p, month)] : [];
  const off = el("input", { name: "bonus_off", type: "checkbox" });
  off.checked = offHas;
  const offs = offOn ? [el("label", { class: "pw-rule-f pw-rule-c" }, off, el("span", { text: "งดเบี้ยขยันงวดนี้" })),
    el("label", { class: "pw-rule-f" }, el("span", { text: "เหตุผลที่งด" }),
      el("input", { name: "bonus_why", type: "text", autocomplete: "off", maxlength: "200", value: offHas ? String(r.bonus_off[month] || "") : "", placeholder: "เช่น มาสาย 3 ครั้ง" }))] : [];
  const save = el("button", { class: "btn small primary", type: "submit", text: "บันทึกกติกา" });
  const form = el("form", { class: "pw-rule-form", action: "javascript:void 0" },
    el("label", { class: "pw-rule-f" }, el("span", { text: "กลุ่มคิดเงิน" }), group),
    num("commission_pct", "ค่าคอม (%)", r.commission_pct, ""),
    num("bag_rate", "บาทต่อซอง", r.bag_rate, ""),
    el("label", { class: "pw-rule-f pw-rule-c" }, bonus, el("span", { text: "ได้เบี้ยขยัน" })),
    num("rate2", "อัตราที่สอง (บาท/วัน)", r.rate2, "วันออกรถอย่างเดียว · ว่าง = ไม่มี"),
    el("label", { class: "pw-rule-f" }, el("span", { text: "เด็กรถ: ตามคนขับ" }), rides),
    num("sso", "ปกส. (บาท/เดือน)", r.sso, "0 = ไม่หัก (ไม่อยู่ในประกันสังคม) · ว่าง = ใช้ยอดจากใบ HQ ล่าสุด"),
    num("savings_amount", "หักสะสม (บาท/เดือน)", r.savings_amount, saveHint.hint, saveHint.placeholder),
    num("savings_cap", "หักสะสมจนครบ (บาท)", r.savings_cap, "หยุดหักเมื่อสะสมถึงยอดนี้ · ว่าง = ไม่กำหนด"),
    ...trucks,
    ...offs,
    fits,
    el("div", { class: "pw-rule-act" }, save, msg));
  // a new person: the usual หักสะสม of the group in the form goes in the two boxes -- now, and again when another group is chosen -- until
  // he types his own there (owner, 31 Dec 2026). Only what is in the boxes when he saves is sent.
  let usual = null;
  const suggest = () => {
    const f = form.elements, x = pwSaveFill(p, group.value, d.savings_usual);
    const untouched = usual ? f.savings_amount.value === usual.amount && f.savings_cap.value === usual.cap : f.savings_amount.value === "" && f.savings_cap.value === "";
    const box = f.savings_amount.closest(".pw-rule-f");
    box.querySelectorAll(".pw-rule-auto").forEach((n) => n.remove());
    if (!untouched) return;                    // his own figure now: no longer the usual one, and left alone
    f.savings_amount.value = x ? x.amount : "";
    f.savings_cap.value = x ? x.cap : "";
    usual = x;
    if (x) box.append(el("small", { class: "pw-rule-auto", text: "ยอดปกติ · หักเมื่อกดบันทึก" }));
  };
  group.addEventListener("change", suggest);
  suggest();
  form.addEventListener("submit", async (e) => {
    e.preventDefault();
    const f = form.elements;
    const body = pwRuleChanges(p.rule, { pay_group: f.pay_group.value, commission_pct: f.commission_pct.value, bag_rate: f.bag_rate.value, bonus: f.bonus.checked,
      rate2: f.rate2.value, rides_with: f.rides_with.value, sso: f.sso.value, savings_amount: f.savings_amount.value, savings_cap: f.savings_cap.value,
      truck_days: truckOn ? { month, text: f.truck_days.value, none: f.truck_none.checked, shown: fillT.shown } : undefined,
      bonus_off: offOn ? { month, off: f.bonus_off.checked, why: f.bonus_why.value } : undefined });
    if (!Object.keys(body).length) { fill(msg, "ไม่มีอะไรเปลี่ยน"); return; }
    save.disabled = true;
    fill(msg, "กำลังบันทึก…");
    try {
      await api(`/api/payroll/rules/${p.id}`, jsonOpts("PATCH", body));
    } catch (err) {
      save.disabled = false;
      fill(msg, el("span", { class: "warn-text", text: `บันทึกไม่สำเร็จ: ${err.message}` }));
      return;
    }
    pw_.people.add(p.id);
    pw_.focus = p.id;                         // the whole month is read again: this person's cells follow the new rule
    await pwLoad(((pw_.data || {}).month) || "", true);
  });
  return el("details", { class: "pw-rule", "data-pw-id": p.id },
    el("summary", {}, "แก้กติกาคิดเงินของคนนี้", el("span", { class: "muted small", text: ` กลุ่ม · ค่าคอม · ซอง · เบี้ยขยัน · อัตราที่สอง · ตามคนขับ · ปกส. · หักสะสม${truckOn ? " · วันออกรถ" : ""}${offOn ? " · งดเบี้ยขยัน" : ""}` })),
    form,
    r.sso_source ? el("p", { class: "muted small", text: `ปกส. ตอนนี้: ${r.sso_source}` }) : null,
    // the decision on his savings, said where his rule is (changed back at the คืนสะสม cell: ยกเลิก)
    PW_REFUND_SAY[r.savings_refund] ? el("p", { class: "muted small", text: `คืนสะสม: ${pwRefundSaid({ kind: r.savings_refund, note: r.savings_refund_note })}`
      + `${PW_MONTH_RE.test(r.savings_refund_month || "") ? ` (งวด ${pwMonthShort(r.savings_refund_month)})` : ""} · แก้ที่ช่อง คืนสะสม` }) : null,
    el("p", { class: "muted small", text: "ค่าแรงต่อวัน แก้ที่หน้าพนักงาน · จ่ายโดยบริษัท / HQ แก้ที่ปุ่ม “แก้ไข” ของหน้าพนักงาน" }));
}

// cols = every column (the unfolded row lists them all), ins = the ones drawn as narrow columns; fc = the form's input and money
// columns (pwFormCols), starts = the money columns that open a header group, ncol = how many columns the table has
function pwPersonRows(p, cols, ins, fc, starts, ncol) {
  const id = p.id || p.code || "";
  const cells = p.cells || {}, st = p.status || {};
  const money = fc && fc.money.length > 0;
  const m = p.money || null, wage = pwWageOf(p);
  const cell = el("td", { colspan: String(ncol) });
  const detail = el("tr", { class: "pw-detail", hidden: !pw_.people.has(id) }, cell);
  const btn = el("button", { class: "pw-caret", type: "button", "aria-expanded": String(pw_.people.has(id)), "aria-label": `ดูหมายเหตุของ ${pwWho(p)}`, text: "›" });
  const tone = ["ok", "carry", "miss"].includes(p.state) ? p.state : "";
  const nick = pwNick(p);
  // someone set aside with his branch: the row is muted and its edge carries no colour (his own marks stay, to be read when wanted)
  const row = el("tr", { class: `pw-person ${p.hold ? "hold" : tone}${pw_.people.has(id) ? " open" : ""}`, "data-pw-id": id,
    onclick: () => {                // the button's own click bubbles up to here, so keyboard and mouse share one path
      const open = detail.hidden;
      if (open) { pw_.people.add(id); if (!cell.firstChild) cell.append(pwDetail(p, cols)); } else pw_.people.delete(id);
      detail.hidden = !open; row.classList.toggle("open", open); btn.setAttribute("aria-expanded", String(open));
    } },
    // the person's own state as a shape too (tick / dot / cross), not only as the colour of the row's edge. On a phone the name
    // (and a status that is not plain "ทำงาน") sits under the code, so the first ticks show without scrolling sideways. With the money
    // the table is wide: the unfold button sits in the sticky code cell, always in reach.
    el("td", { class: "pw-c-code" }, money ? el("span", { class: "pw-c-top" }, tone ? pwMark(tone, PW_STATE_SAY[tone]) : null, el("span", { text: p.code || "" }), btn) : null,
      money ? null : tone ? pwMark(tone, PW_STATE_SAY[tone]) : null, money ? null : tone ? " " : null, money ? null : p.code || "",
      el("div", { class: "pw-c-sub" }, `${p.name || ""}${nick ? ` (${nick})` : ""}`,
        st.key && st.key !== "working" && st.label ? el("span", { class: `lc-badge ${PW_STATUS_TONE[st.key] || ""}`.trim(), text: st.label }) : null)),
    el("td", { class: "pw-c-name" }, p.name || "", nick ? el("span", { class: "muted", text: ` (${nick})` }) : null),
    el("td", { class: "pw-c-pos", title: p.position || null, text: p.position || "" }),
    el("td", { class: "pw-c-st" }, el("span", { class: `lc-badge ${PW_STATUS_TONE[st.key] || ""}`.trim(), text: st.label || "–" }),
      p.pay_hold ? el("span", { class: "lc-badge bad pw-held", title: p.pay_hold.why || null, text: PW_HOLD_PAY }) : null,
      p.owes ? el("span", { class: "lc-badge warn pw-held", title: p.owes.text, text: `ยังค้างเงินกู้ ${pwBaht(p.owes.amount)}` }) : null,
      wage ? el("span", { class: "lc-badge warn pw-held", title: wage.text, text: wage.badge }) : null,
      st.detail ? el("div", { class: "muted pw-st-d", text: st.detail }) : null),
    ...ins.map((c) => pwCell(cells[c.key], c)),
    ...(fc ? fc.inputs : []).map((c) => el("td", { class: "pw-in pw-c-inp", text: pwInputText(c.key, ((m && m.inputs) || {})[c.key]) })),
    ...(money ? fc.money.map((c) => (c.key === "net" && p.pay_hold && m ? pwHeldNetTd(p, c, starts) : pwMoneyTd(m, c, starts))) : [el("td", { class: "pw-c-caret" }, btn)]));
  if (pw_.people.has(id)) cell.append(pwDetail(p, cols));
  return [row, detail];
}

// one money cell of a person: the figure (grey / "ยังไม่ครบ" when not final, amber for a stand-in) with its reason as the hover title;
// จ่ายโดย in words only
function pwMoneyTd(m, c, starts) {
  const cls = `pw-m${starts.has(c.key) ? " pw-g-start" : ""}${c.key === "net" ? " net" : ""}${PW_SUM_KEYS.includes(c.key) ? " sum" : ""}`;
  if (!m) return el("td", { class: `${cls} na` });
  if (c.key === "paid_by") return el("td", { class: `${cls} pay${m.paid_by ? "" : " none"}`, text: pwPaidSay(pw_.data, m.form, m.paid_by) });
  const x = pwMoneyCell(m, c.key, c.label);
  return el("td", { class: `${cls} ${x.cls}`.trim(), title: x.title, text: x.text });
}

// รับสุทธิ of someone whose pay is held: what is paid (0.00), and under it what is held
function pwHeldNetTd(p, c, starts) {
  const x = pwMoneyCell(p.money, "net", c.label);
  return el("td", { class: `pw-m net sum${starts.has(c.key) ? " pw-g-start" : ""}`, title: `${PW_HOLD_PAY}: ${p.pay_hold.why || ""}` }, "0.00",
    el("div", { class: "pw-c-held", text: `ระงับ ${x.text || "ยังไม่ครบ"}` }));
}

// ระงับการจ่าย (owner, 29 Dec 2026, SB-PD049: "cant pay him at all he wrecked the truck"): his month stays worked out, nothing of it is paid;
// ยกเลิก counts him again. Under the money block, the owner only; a reason is asked.
function pwPayHoldEl(p) {
  const month = (pw_.data || {}).month || "", h = p.pay_hold;
  const said = h ? el("p", { class: "pw-bal pw-held-say" }, el("b", { text: `${PW_HOLD_PAY}: ` }),
    `จ่ายจริงงวดนี้ 0.00 · ${h.why || ""}${h.on ? ` (เจ้าของ ${pwDmy(h.on)})` : ""}`) : null;
  if (!pwCanEdit() || !p.id || !PW_MONTH_RE.test(month) || pwGone(p) || !p.rule) return said;
  const msg = el("span", { class: "small pw-rule-msg", role: "status" });
  const why = h ? null : el("input", { name: "pay_hold_why", type: "text", autocomplete: "off", maxlength: "200", placeholder: "เหตุผลที่ระงับ (ต้องใส่)", "aria-label": "เหตุผลที่ระงับการจ่าย" });
  const btn = el("button", { class: "btn small", type: "button", text: h ? "ยกเลิกการระงับ" : `${PW_HOLD_PAY}งวดนี้`, onclick: async () => {
    if (!h && !why.value.trim()) { fill(msg, el("span", { class: "warn-text", text: "ใส่เหตุผลก่อน" })); why.focus(); return; }
    btn.disabled = true;
    fill(msg, "กำลังบันทึก…");
    try {
      await api(`/api/payroll/rules/${p.id}`, jsonOpts("PATCH", { pay_hold: h ? { month, on: false } : { month, on: true, why: why.value.trim() } }));
    } catch (err) {
      btn.disabled = false;
      fill(msg, el("span", { class: "warn-text", text: `บันทึกไม่สำเร็จ: ${err.message}` }));
      return;
    }
    pw_.people.add(p.id);
    pw_.focus = p.id;
    await pwLoad(month, true);
  } });
  return el("div", {}, said, el("div", { class: "pw-refund" }, why, btn, msg));
}

// เงินเดือนงวดนี้ of the unfolded person: each figure as it was worked out (the v9 วิธีคิด tab: how, from where, what it waits for),
// รวมรับ / รวมหัก / รับสุทธิ, then สะสม and ค้าง carried, and how he is paid
function pwMoneyBlock(p) {
  const m = p.money;
  if (!m || typeof m !== "object") return null;
  const d = pw_.data || {};
  const tr = (cls, label, x, how, why, src) => el("tr", { class: cls || null },
    el("th", { scope: "row", text: label }),
    el("td", { class: `num ${x.cls}`.trim(), text: x.text || (x.cls === "na" ? "0" : "") }),
    el("td", { class: "how" }, how || null, how && src ? el("span", { class: "muted", text: ` · ${src}` }) : !how && src ? el("span", { class: "muted", text: src }) : null,
      why ? el("span", { class: "why", text: why }) : null));
  const lines = (m.lines || []).filter(Boolean).map((l) => {
    const x = pwMoneyText(l);
    return tr(l.state, l.label || l.key, x, l.how, l.state !== "ok" ? l.why : "", l.src);
  });
  const total = (key, label) => {
    const x = pwMoneyCell(m, key);
    const it = m[key] || {};
    const why = it.state === "miss" ? it.why || "ยังไม่ครบ — รอรายการที่ยังไม่ครบข้างบน" : it.state === "carry" ? "มีรายการที่ใช้ค่าแทน" : "";
    return tr(`sum ${it.state || ""}`.trim(), label, x, "", why, "");
  };
  const src = m.source === "hq" ? " (ตามใบ HQ)" : "";
  return el("div", { class: "pw-money" },
    el("h4", { text: `เงินเดือนงวดนี้${src}` }),
    lines.length ? el("table", { class: "pw-mt" }, el("tbody", {}, ...lines, total("income", "รวมรับ"), total("deductions", "รวมหัก"), total("net", "รับสุทธิ")))
      : el("p", { class: "muted small", text: "ไม่มีรายการเงินของคนนี้ในงวดนี้" }),
    el("p", { class: "pw-bal" }, el("b", { text: "สะสม: " }), pwSaveSay(m)),
    el("p", { class: "pw-bal" }, el("b", { text: "เงินกู้ค้าง: " }), pwOweSay(m)),
    el("p", { class: "pw-bal" }, el("b", { text: "จ่ายโดย: " }), pwPaidSay(d, m.form, m.paid_by)),
    pwPayHoldEl(p));
}

function pwDecisionsCard(d) {
  // what the owner still has to settle, then what he said he would bring (x.wait): the same list, the waiting ones marked
  const list = (d.decisions || []).filter(Boolean);
  if (!list.length) return null;
  const wait = list.filter((x) => x.wait).length, ask = list.length - wait;
  return el("div", { class: "card pw-card" },
    el("h3", { class: "pw-h" }, "เรื่องที่ต้องตัดสินใจก่อนคำนวณ",
      el("span", { class: "muted small", text: ` ${[ask ? `${ask} เรื่อง` : "", wait ? `รอเจ้าของ ${wait} เรื่อง` : ""].filter(Boolean).join(" · ")}` })),
    el("ol", { class: "pw-decisions" }, ...list.map((x) => el("li", {}, el("strong", { text: x.title || "" }),
      x.wait ? " " : null, x.wait ? el("span", { class: "pw-chip wait", text: "รอเจ้าของ" }) : null,
      x.detail ? el("div", { class: "small pw-sub", text: x.detail }) : null))));
}
