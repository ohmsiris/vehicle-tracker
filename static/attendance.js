"use strict";

// เวลาทำงาน: the fingerprint machine's report, checked day by day before any pay is worked out.
//   #attendance   one pay month (the 26th to the 25th, named by the month of the 25th): upload the machine's .xls, then go through the days that
//                 need the owner -- a single scan, or (ผลิต only) a shift shorter than its length (12 h Saraburi, 9 h Kaeng Khoi) minus 10 minutes -- and decide each one.
// The server pairs the scans into shifts and says what is flagged (app/attendance.py); nothing here decides anything by itself. The one shortcut is
// "ใช้ตามข้อเสนอทั้งหมด": the first 3 single scans of a month come with a suggestion (ค่าแรงครึ่งวัน) that is applied only when this button is pressed.
// Data: /api/attendance (same PIN lock as พนักงาน). Loaded BEFORE app.js: nothing runs at load time; helpers from app.js / board.js / dashboard.js /
// employees.js are used at call time.
// The page (owner, 29 Dec 2026): one bar -- the month, ONE branch switch, the scanner's files -- then the steps as tabs: ตรวจสแกน (one
// line of what waits, then the grid), ใบลงเวลา (static/attendance_slips.js) and the rarely used (files, shift times). The bar, the tabs
// and the line are static/attendance_top.js.
// Two views of the same people: the grid (static/attendance_grid.js -- one row per person, the dates across the top, one panel for the
// decisions: owner, 29 Nov 2026) and one person's cards ("ดูแบบรายการของคนนี้" in his panel). Every decision goes through the same
// functions here whichever view asked for it; atRedraw / atAfter draw the view that is shown.

const at = { data: null, open: new Set(), allDays: new Set(), pending: {}, solo: null,   // solo: the filters before a one-person visit (#attendance/<month>/emp=<id>)
  keep: new Set(), truckBusy: false,              // keep: cards switched (วันเด็กรถ) since the filters last changed -- they stay in view; truckBusy: a switch on its way
  truckChain: Promise.resolve(),                  // the truck reads and writes, one after another (atTruckQueue)
  // the grid: view grid | list; span half | month (remembered per viewer); anchor: a date of the page shown; sel: the cell (or person)
  // the panel shows; rowIds: the rows, fixed until the filters change (a row whose last day was just decided stays to be seen);
  // only: the one person of a #attendance/<month>/emp=<id> visit (onlyName: { id, name }, said when he has no day in a month);
  // also: the person "ดูแบบรายการของคนนี้" opened, kept in the list whatever its filters say, until they change; calmUntil: the panel's
  // buttons wait until then after it moved on by itself (atCalm); panelH: the room kept under the grid (atReserve); narrow: atNarrow
  // back: where the page stood when a person's own page was opened from his name (atLeaveNote), put back on the way back, once
  view: "grid", span: null, anchor: "", sel: null, rowIds: null, only: null, onlyName: null, also: null, calmUntil: 0, panelH: 0, narrow: false, back: null,
  // the top of the page (static/attendance_top.js; owner, 29 Dec 2026): branch -- the ONE branch the whole page shows (null: not chosen
  // yet, the old สาขา filter's value is followed); tab: scan | slips | files; lineOpen: the LINE ไม่ตรง list unfolded
  branch: null, tab: "scan", lineOpen: false };

const AT_DECISIONS = [["approve", "อนุมัติ"], ["half", "ครึ่งวัน"], ["full_penalty", "เต็ม + ใบเตือน + หักเงิน"], ["unpaid", "ไม่จ่าย"],
  ["double", "ควบกะ (2 วัน)"]];                       // owner, 29 Nov 2026: a ควบกะ the scans do not show -- twice the pay
const AT_DOW = ["อา.", "จ.", "อ.", "พ.", "พฤ.", "ศ.", "ส."];
const atMoney = (n) => Number(n || 0).toLocaleString("th-TH", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
const atHM = (m) => `${Math.floor(m / 60)}:${String(m % 60).padStart(2, "0")}`;
const atKey = (eid, date) => `${eid}|${date}`;
// the flags the owner decides; "twice": a driver's / เด็กรถ's two shifts on one day (owner, 30 Nov 2026, SB-PD051 06/11)
// "noscan": a day a checked ใบลงเวลา says he came with no scan at all (app/slip_table.py; owner, 29 Dec 2026). d.held: his slip is not
// checked yet -- the slip first, the timetable after: the day is not asked until then
const atIsFlag = (d) => (d.flag === "single" || d.flag === "short" || d.flag === "twice" || d.flag === "noscan") && !d.held;
// what a day is held against: what his checked slip claims for it (12 hours with OT 3, 18 for 2 แรง), else his shift
const atNeed = (p, d) => (d && d.need) || p.expected;
// the ควบกะ mark: a driver's two shifts keep it while undecided or decided ควบกะ -- his อนุมัติ (one day) takes it away (review, 30 Nov 2026)
// -- and a day he marked ควบกะ himself, which the scans do not show (owner, 29 Dec 2026, SB-FR014 21/12)
const atDouble = (d) => (d.flag === "twice" ? !d.review || d.review.decision === "double" : (!!d.double && !d.ask_two) || (!!d.review && d.review.decision === "double"));
// as long as two shifts, but not a หัวหน้างาน's day (nor a แก่งคอย ผลิต's on a swap day): one day in pay until he presses ควบกะ (owner,
// 29 Dec 2026, SB-FR013; app/attendance.py doubles_alone). Shown and listed with the ควบกะ days, never waited for. Pure.
const atAskTwo = (d) => !!d.ask_two && !d.review;
const atTwo = (d) => atDouble(d) || atAskTwo(d);
const AT_ASK_TWO = "สแกนยาวเหมือน 2 กะ — นับ 1 วัน จนกว่าคุณจะกด ควบกะ (2 วัน)";
const atAskTwoBadge = (d) => (atAskTwo(d) ? el("span", { class: "badge", title: AT_ASK_TWO, text: "อาจควบกะ — นับ 1 วัน" }) : null);
// the days "อนุมัติที่ค้างทั้งหมด" approves: never a driver's two shifts -- one day there can lose the next day's wage (SB-PD051 06/11)
const atBulkOpen = (p) => p.days.filter((d) => atIsFlag(d) && !d.review && d.flag !== "twice");
// what to press on a driver's two shifts: the next day's own scans tell a mixed-in start from a ควบกะ (owner, 30 Nov 2026, SB-PD051:
// his 04:05 was 07/11's start and 07/11 had no scans -- "either way it should be 28")
function atTwiceHint(p, d) {
  const t = Date.UTC(+d.date.slice(0, 4), +d.date.slice(5, 7) - 1, +d.date.slice(8, 10)) + 86400000, next = new Date(t).toISOString().slice(0, 10);
  const nd = (p.days || []).find((x) => x.date === next), dm = `${next.slice(8, 10)}/${next.slice(5, 7)}`;
  return nd && nd.shifts && nd.shifts.length
    ? `สแกนได้ 2 กะในวันเดียว — วันถัดไป (${dm}) มีสแกนของตัวเองแล้ว: ถ้าไม่ได้ทำควบกะจริง กด อนุมัติ = นับ 1 วัน · ทำควบกะจริง กด ควบกะ (2 วัน)`
    : `สแกนได้ 2 กะในวันเดียว — วันถัดไป (${dm}) ไม่มีสแกนของตัวเอง: สแกนหลังคือกะของวันนั้น หรือทำควบกะ กด ควบกะ (2 วัน) · กด อนุมัติ = นับ 1 วัน วันถัดไปจะหาย`;
}

// ------------------------------------------------------------------ วันเด็กรถ (owner, 29 Nov 2026): pure helpers (Node tests)
// p.truck (app/attendance_truck.py block) is on everyone with a second rate (390 / 344): his เด็กรถ days (days). For someone who rides
// with no one driver the days the scans show as rides (candidates) are เด็กรถ days by themselves, each with its state: "auto" (on, not
// checked yet: รอตรวจ, counted among ค้างตัดสิน so the owner sees it -- paid at the second rate all the same), "checked" (ถูกแล้ว, or
// switched back on), "off" (switched off). Every day has one เด็กรถ switch: "you auto click 'เป็นเด็กรถ' for me when detecting. But the
// button should be an off switch for me in that case instead, so its one system".
const atNum = (n) => Number(n || 0).toLocaleString("th-TH", { maximumFractionDigits: 2 });
const atDM = (iso) => `${iso.slice(8, 10)}/${iso.slice(5, 7)}`;
// the automatic days this viewer can check (counted, badged and kept in the default view only then: someone who cannot switch them, or
// before schema_v101.sql, sees them as "รอเจ้าของตรวจ")
const atTruckOpen = (p) => (p && p.truck && atTruckEditable(p) ? p.truck.open || 0 : 0);
// of those, the days not already ค้าง as a flagged day nobody decided: a day is counted once among ค้างตัดสิน, however many things it
// waits for (review, 29 Nov 2026: an early ride is usually a short day too, and one row read "ค้าง 2")
function atTruckExtra(p) {
  if (!atTruckOpen(p)) return 0;
  const open = new Set((p.days || []).filter((d) => atIsFlag(d) && !d.review).map((d) => d.date));
  return (p.truck.unchecked || []).filter((x) => !open.has(x)).length;
}
// why a day was taken as a ride: "เข้า 05:36 ออก 13:56 · เข้าเร็วกว่าปกติ 2:07 ชม. · ขาดกะ 3:40 ชม."; an early start that still worked his
// whole shift says so (review, 29 Nov 2026: แทะมิน 25/11 04:29 - 17:56 and เชน 02/11 04:48 - 19:43 were taken by themselves)
function atTruckWhy(c, expected) {
  const long = c.minutes && !c.short && expected && c.minutes >= expected ? `ทำ ${atHM(c.minutes)} ชม. ไม่ขาดกะ (อาจไม่ใช่วันเด็กรถ)` : "";
  return [`เข้า ${c.in}${c.out ? ` ออก ${c.out}` : " (สแกนขาเดียว)"}`, c.early ? `เข้าเร็วกว่าปกติ ${atHM(c.early)} ชม.` : "",
    c.short ? `ขาดกะ ${atHM(c.short)} ชม.` : "", long].filter(Boolean).join(" · ");
}
// one day of a second-rate person: { on: a เด็กรถ day, cand: the detected day or null, state: auto | checked | box (on: the pay page's
// box lists it) | off | hand (on by the owner's switch alone) | "" }
function atTruckDay(p, date) {
  const t = p && p.truck;
  if (!t) return { on: false, cand: null, state: "" };
  const on = (t.days || []).includes(date), cand = (t.candidates || []).find((c) => c.date === date) || null;
  return { on, cand, state: cand ? cand.state : on ? "hand" : "" };
}
// "โรงงาน 25 · เด็กรถ 3 (อัตโนมัติ 3)" on the card's head
const atTruckSplit = (t) => `โรงงาน ${atNum(t.plant)} · เด็กรถ ${atNum(t.truck)}${(t.auto || []).length ? ` (อัตโนมัติ ${t.auto.length})` : ""}`;
// the card's line under the shift line (mine = this viewer can switch the days)
function atTruckLine(t, mine = true) {
  const rate = atNum(t.rate2);
  if (t.source === "driver") {
    return `วันเด็กรถ (${rate}): ตามวันที่คนขับออกรถ${t.driver ? ` — ${t.driver}` : ""} · ${t.days.length ? t.days.map(atDM).join(", ") : "ไม่มี"}`
      + (t.waiting ? ` · ยังมีวันที่รอตัดสิน ${t.waiting} วัน (หน้าคำนวณเงินเดือนแยกวันให้เมื่อตัดสินครบ)` : "");
  }
  const todo = (t.unchecked || []).length ? ` · เด็กรถอัตโนมัติ ${t.unchecked.length} วัน ${mine ? "รอตรวจ" : "รอเจ้าของตรวจ"} (นับแล้ว)` : "";
  const box = t.whole ? " · ตามช่องวันออกรถในหน้าคำนวณเงินเดือน (ที่ใส่ไว้คือทั้งหมด)" : "";
  // his dates that do not count (yet): said whatever else there is
  const also = (t.undecided && t.undecided.length ? ` · ${t.undecided.map(atDM).join(", ")} ยังไม่ได้ตัดสินวันนี้ (อนุมัติ = นับเต็มวันที่ ${rate})` : "")
    + (t.not_counted && t.not_counted.length ? ` · ${t.not_counted.map(atDM).join(", ")} ไม่ใช่วันทำงานที่นับ ต้องตรวจ` : "")
    + (t.unpaid && t.unpaid.length ? ` · ${t.unpaid.map(atDM).join(", ")} ตัดสินไม่จ่าย (ไม่นับเป็นวันเด็กรถ)` : "");
  return `วันเด็กรถ (${rate}): ${t.days.length ? t.days.map(atDM).join(", ") : "ไม่มี"}${todo}${box}${also}`;
}

// "<month>" or "<month>/emp=<employee id>" (the pay page opens one person's card; owner, 29 Nov 2026) -> { month, emp }. Pure.
function atParseSub(sub) {
  const [m, e] = String(sub || "").split("/");
  const x = /^emp=([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})$/i.exec(e || "");
  return { month: /^20\d\d-(0[1-9]|1[0-2])$/.test(m || "") ? m : "", emp: x ? x[1] : null };
}

// "<month>/slips=kk" (the pay page opens แก่งคอย's ใบลงเวลา card; owner, 27 Dec 2026) -> the branch, else null. Pure.
function atSlipsBranch(sub) {
  return String(sub || "").split("/")[1] === "slips=kk" ? "แก่งคอย" : null;
}

// ------------------------------------------------------------------ loading
async function atLoad(month) {
  try {
    const d = await api(`/api/attendance${month ? `?month=${encodeURIComponent(month)}` : ""}`);
    $("hrLockBox").hidden = true;
    if (!at.data || at.data.month !== d.month) { at.anchor = ""; at.sel = null; at.rowIds = null; }
    at.data = d;
    $("atNeedsV26").hidden = d.ready !== false;
    if (d.ready === false) { at.data = null; return false; }
    atFillMonths(d.month);
    fill($("atRange"), `${beDate(d.start)} – ${beDate(d.end)}`);
    return true;
  } catch (err) {
    if (err.status === 423) { showHrLock(); return false; }
    showErr("atError", err.message);
    return false;
  }
}

async function openAttendance(sub = "") {
  showView("attendance");
  showErr("atError", "");
  at.keep.clear();
  const want = atParseSub(sub);
  const slipsOf = atSlipsBranch(sub);
  if (slipsOf && typeof atsWant === "function") atsWant(slipsOf);   // that branch's ใบลงเวลา (attendance_slips.js), on its tab
  at.tab = slipsOf ? "slips" : want.emp ? "scan" : at.tab === "files" ? "scan" : at.tab;   // a plain visit: the step he was on
  if (slipsOf || want.emp) at.tabHold = true;                       // a link to a step: the page does not choose another (atAutoTab)
  if (slipsOf) at.branch = slipsOf;
  at.rowIds = null; at.anchor = ""; at.sel = null; at.also = null;  // a visit opens on the half with waiting cells (atRenderGrid)
  at.only = want.emp;
  at.view = "grid";                                                 // every visit opens on the grid; แบบรายการ is for this visit only
  const ids = ["atShow", "atKind", "atBranch", "atPosition", "atSearch"];
  if (want.emp) {                                 // one person: his card open, every filter off so it shows
    if (!at.solo) at.solo = { was: Object.fromEntries(ids.map((id) => [id, $(id).value])), opened: [] };   // what the page showed before, put back later
    if (!at.open.has(want.emp)) { at.open.add(want.emp); at.solo.opened.push(want.emp); }
    for (const [id, v] of [["atShow", "all"], ["atKind", ""], ["atBranch", ""], ["atPosition", ""], ["atSearch", ""]]) $(id).value = v;
  } else if (at.solo) {                           // a plain visit after one person's: his card closed again, the filters as they were (review, 29 Nov 2026)
    for (const e of at.solo.opened) at.open.delete(e);
    for (const id of ids) $(id).value = at.solo.was[id];
    at.solo = null;
  }
  if (!(await atLoad(want.month || $("atMonth").value || ""))) {
    $("atList").replaceChildren(); $("atGrid").replaceChildren(); $("atGridTools").replaceChildren();
    $("atPanel").hidden = true; $("atHistory").hidden = true;
    if ($("atSlips")) $("atSlips").hidden = true;
    if (typeof atTopClear === "function") atTopClear();
    return;
  }
  const p = want.emp ? at.data.people.find((x) => x.employee_id === want.emp) : null;
  // back from a person's own page (his name in the panel, atWhoName): the page as it was left -- once, and only for that same address
  const left = at.back, back = typeof atBackFits === "function" && atBackFits(left, typeof location === "object" ? location.hash : "", at.data.month) ? left : null;
  at.back = null;
  if (typeof atPickBranch === "function") atPickBranch(back ? back.branch : p ? p.branch : slipsOf);   // his branch, the slips' branch, else the one last shown
  atFillFilters();
  if (p) at.onlyName = { id: p.employee_id, name: p.name };      // said if another month has no day of his
  if (p) {                                        // his first waiting cell, the panel open on it (or on him, when nothing waits)
    const first = atFirstWait(p);
    at.sel = first ? { eid: p.employee_id, date: first } : { eid: p.employee_id, who: true };
    if (first) at.anchor = first;
  }
  if (back) Object.assign(at, { tab: "scan", tabHold: true, sel: back.sel, anchor: back.anchor, span: back.span || at.span });
  renderAttendance();
  if (back) {                                     // the same rows under the same panel: the page and the table scrolled as they were
    const wrap = $("atGrid").querySelector(".atgridwrap");
    if (wrap) { wrap.scrollLeft = back.gx; wrap.scrollTop = back.gy; }
    window.scrollTo(0, back.y);
    return;
  }
  // the bar over the grid at the top, under the top bar (its scroll-margin-top, app.css): the halves and the dates row both in view
  if (p) { $("atGridTools").scrollIntoView({ block: "start" }); atRevealSel(); }
}

function atFillFilters() {
  const keepB = $("atBranch").value, keepP = $("atPosition").value;
  const uniq = (f) => [...new Set(at.data.people.map(f).filter(Boolean))].sort();
  $("atBranch").replaceChildren(el("option", { value: "", text: "ทุกสาขา" }), ...uniq((p) => p.branch).map((b) => el("option", { value: b, text: b })));
  // the positions of the branch shown (owner, 29 Dec 2026: one branch at a time)
  const here = at.branch == null ? at.data.people : at.data.people.filter((p) => atBranchOf(p) === at.branch);
  const positions = [...new Set(here.map((p) => p.position).filter(Boolean))].sort();
  $("atPosition").replaceChildren(el("option", { value: "", text: "ทุกตำแหน่ง" }), ...positions.map((x) => el("option", { value: x, text: x })));
  $("atBranch").value = keepB;
  $("atPosition").value = positions.includes(keepP) ? keepP : "";
}

// the counts shown at the top and on every card follow the decisions made in this page, without asking the server again
function atTally() {
  const t = { people: at.data.people.length, days: 0, single: 0, short: 0, twice: 0, open: 0, decided: 0, suggested: 0, ot_minutes: 0, truck_open: 0, truck_people: 0 };
  for (const p of at.data.people) {
    const flagged = p.days.filter(atIsFlag);
    Object.assign(p.counts, { days: p.days.length, single: p.days.filter((d) => d.flag === "single").length, short: p.days.filter((d) => d.flag === "short").length, twice: p.days.filter((d) => d.flag === "twice").length, minor: p.days.filter((d) => d.minor).length, double: p.days.filter(atDouble).length,
      open: flagged.filter((d) => !d.review).length, decided: flagged.filter((d) => d.review).length, minutes: p.days.reduce((s, d) => s + d.minutes, 0), ot_minutes: p.days.reduce((s, d) => s + d.ot_minutes, 0) });
    p.deduct = p.days.reduce((s, d) => s + (d.review ? d.review.deduct_amount : 0), 0);
    t.days += p.counts.days; t.single += p.counts.single; t.short += p.counts.short; t.twice += p.counts.twice; t.open += p.counts.open; t.decided += p.counts.decided;
    t.ot_minutes += p.counts.ot_minutes;
    t.suggested += p.days.filter((d) => d.suggest && !d.review).length;
    if (p.truck) { t.truck_people += 1; t.truck_open += atTruckOpen(p); }
  }
  at.data.totals = t;
}

// ------------------------------------------------------------------ the page
function atVisiblePeople() {
  const show = $("atShow").value, kind = $("atKind").value, position = $("atPosition").value;
  const branch = at.branch != null ? at.branch : $("atBranch").value;        // the page's one branch (attendance_top.js), else the old filter
  const tokens = $("atSearch").value.trim().split(/\s+/).map(empNorm).filter(Boolean);
  if (at.only) return at.data.people.filter((p) => p.employee_id === at.only);     // #attendance/<month>/emp=<id>: him alone
  return at.data.people
    .filter((p) => p.employee_id === at.also || (
      (!branch || atBranchOf(p) === branch) && (!position || p.position === position)
      && (!tokens.length || tokens.every((t) => empNorm([p.name, p.code, p.position, p.branch].join("|")).includes(t)))))
    .filter((p) => {
      if (p.employee_id === at.also) return true;                    // opened from the grid's person panel (ดูแบบรายการของคนนี้)
      if (at.keep.has(p.employee_id) && (!kind || kind === "truck")) return true;     // just switched: stays in view to see it, or undo it
      if (kind === "truck") return !!p.truck && (show !== "open" || atTruckOpen(p) > 0);
      if (!kind && atTruckOpen(p) > 0) return true;                    // an automatic เด็กรถ day not checked yet: ต้องตัดสิน like a flagged day
      if (kind === "double") return p.days.some(atTwo) && (show !== "open" || p.days.some((d) => atIsFlag(d) && !d.review));
      const flagged = p.days.filter((d) => atIsFlag(d) && (!kind || d.flag === kind));
      if (show === "open") return flagged.some((d) => !d.review);
      if (show === "flagged") return flagged.length > 0 || p.days.some((d) => d.flag === "manual");
      return !kind || flagged.length > 0;
    });
}

function renderAttendance() {
  atRenderTop();
  const grid = at.view !== "list";
  $("atList").hidden = grid; $("atGrid").hidden = !grid; $("atGridTools").hidden = !grid;
  if (grid) $("atList").replaceChildren();        // no hidden cards left behind for atRefocus to find (review, 29 Nov 2026)
  if ($("atViewGrid")) $("atViewGrid").hidden = grid;       // one person's cards: the way back to the grid
  if (grid) atRenderGrid(); else atRenderList();
  renderAtHistory();
}

// the top of the page, both views: the bar (branch switch), the tabs, the line of what waits (static/attendance_top.js), the LINE list and
// the ใบลงเวลา card. Drawn again after every decision: the counts follow without asking the server.
function atRenderTop() {
  if (typeof atRenderBar === "function") { atRenderBar(); atRenderTabs(); atRenderSum(); }
  atRenderLine();
  if (typeof atsRender === "function") atsRender();          // the ใบลงเวลา card (static/attendance_slips.js)
}

function atRenderList() {
  $("atPanel").hidden = true;
  atFitGrid();                                    // a phone: no room kept for the grid's panel
  const d = at.data, rows = atVisiblePeople();
  fill($("atCount"), `พบ ${rows.length} คน`);
  atSoloNote();
  const expandAll = el("button", { class: "btn small", type: "button", onclick: () => { const all = rows.every((p) => at.open.has(p.employee_id)); for (const p of rows) all ? at.open.delete(p.employee_id) : at.open.add(p.employee_id); renderAttendance(); },
    text: rows.every((p) => at.open.has(p.employee_id)) && rows.length ? "ปิดทั้งหมด" : "เปิดทั้งหมด" });
  $("atCount").append(" ", rows.length ? expandAll : "");
  $("atList").replaceChildren(...(rows.length ? rows.map(atCard) : [at.only ? atNoRows() : el("p", { class: "muted empty", text: d.people.length ? "ไม่มีรายการที่ตรงกับตัวกรอง" : "ยังไม่มีข้อมูลของงวดนี้ — กด “+ ไฟล์จากเครื่องสแกน”" })]));
}

function atCard(p) {
  const open = at.open.has(p.employee_id), c = p.counts;
  const head = el("button", { class: "athead", type: "button", "aria-expanded": String(open), "data-tk": `head|${p.employee_id}`, onclick: () => { open ? at.open.delete(p.employee_id) : at.open.add(p.employee_id); renderAttendance(); } },
    el("span", { class: "atwho" }, el("strong", { text: p.name }), el("span", { class: "muted small", text: ` ${p.code} · ${p.position || "—"} · ${p.branch || "—"}` })),
    atChips(p), el("span", { class: "atcaret", text: open ? "▾" : "▸" }));
  const card = el("div", { class: `card atcard${c.open || atTruckOpen(p) ? " hasopen" : ""}`, "data-emp": p.employee_id }, head);
  if (open) card.append(atBody(p));
  return card;
}

// The days pay counts twice (app/payroll.py count_attendance): his ควบกะ decision, or a complete day the scans read as about two shifts
// (a shift and a half) that he did not decide as one day (อนุมัติ) or as ไม่จ่าย. Pure.
function atPaysTwice(p, d) {
  const r = d.review ? d.review.decision : "";
  if (r === "double") return true;
  return r !== "approve" && r !== "unpaid" && !!d.double && !d.ask_two && !["short", "single", "manual", "twice"].includes(d.flag) && d.minutes >= Math.floor(((p.expected || 0) * 3) / 2);
}
// A person's days of the month with the ควบกะ ones counted twice, and how many those are after it (owner, 29 Dec 2026: "write the total
// days that combined ควบกะ then () after instead" -- SB-FR014: 19 dates, two of them ควบกะ = "21 วัน (ควบกะ 2)"). Pure.
function atDaysText(p) {
  const two = (p.days || []).filter((d) => atPaysTwice(p, d)).length;
  return two ? `${p.counts.days + two} วัน (ควบกะ ${two})` : `${p.counts.days} วัน`;
}

// a person's badges: his flags, what is waiting, his เด็กรถ split, the money taken
function atChips(p) {
  const c = p.counts;
  return el("span", { class: "atchips" },
      c.single ? el("span", { class: "badge warn", text: `สแกนขาเดียว ${c.single}` }) : null,
      c.short > (c.minor || 0) ? el("span", { class: "badge warn", text: `ไม่ครบเวลา ${c.short - (c.minor || 0)}` }) : null,
      c.minor ? el("span", { class: "badge", title: `ขาดไม่เกิน 20 นาที`, text: `ขาดนิดหน่อย ${c.minor}` }) : null,
      c.double ? el("span", { class: "badge", title: "ทำ 2 กะในวันเดียว หรือกะเดียวยาวเกิน 1.5 เท่า", text: `ควบกะ ${c.double}` }) : null,
      c.open + atTruckExtra(p) ? el("span", { class: "badge urgent", title: atTruckOpen(p) ? `รวมเด็กรถอัตโนมัติรอตรวจ ${atTruckOpen(p)} วัน` : null,
        text: `ค้าง ${c.open + atTruckExtra(p)}` }) : (c.decided ? el("span", { class: "badge ok", text: "ตัดสินครบ" }) : null),
      c.ot_minutes ? el("span", { class: "badge ok", text: `OT ${atHM(c.ot_minutes)} ชม.` }) : null,
      p.truck ? el("span", { class: "badge", title: `วันเด็กรถคิด ${atMoney(p.truck.rate2)} บาท (นับตามที่ตัดสินแล้ว เหมือนหน้าคำนวณเงินเดือน)`, text: atTruckSplit(p.truck) }) : null,
      atTruckOpen(p) ? el("span", { class: "badge warn", text: `เด็กรถอัตโนมัติ ${atTruckOpen(p)} วัน รอตรวจ` }) : null,
      p.deduct ? el("span", { class: "badge", text: `หัก ${atMoney(p.deduct)} ฿` }) : null,
      el("span", { class: "muted small", text: `${atDaysText(p)} · ${atHM(c.minutes)} ชม.` }));
}

function atBody(p) {
  const kind = $("atKind").value, all = at.allDays.has(p.employee_id);
  const tday = (d) => { const x = atTruckDay(p, d.date); return x.on || !!x.cand; };                 // a เด็กรถ day or a detected one
  const days = p.days.filter((d) => all || atIsFlag(d) || atTwo(d) || d.flag === "manual" || tday(d))     // ควบกะ days are shown, not asked
    .filter((d) => all || !kind || (kind === "double" ? atTwo(d) : kind === "truck" ? tday(d) : d.flag === kind) || d.flag === "manual" || tday(d));
  const table = days.length
    ? el("div", { class: "tablewrap" }, el("table", { class: "emptable attable" },
        el("thead", {}, el("tr", {}, ...["วัน", "เวลาสแกน", "ชั่วโมง", "สถานะ", "ตัดสิน"].map((x) => el("th", { text: x })))),
        el("tbody", {}, ...days.map((d) => atDayRow(p, d)))))
    : el("p", { class: "muted small", text: "ไม่มีวันที่ติดธง" });
  const hidden = p.days.length - days.length;
  const toggle = el("button", { class: "btn small", type: "button", onclick: () => { all ? at.allDays.delete(p.employee_id) : at.allDays.add(p.employee_id); renderAttendance(); },
    text: all ? "แสดงเฉพาะวันที่ติดธง" : `ดูเวลาทุกวัน (${p.days.length} วัน${hidden ? `, ซ่อนอยู่ ${hidden}` : ""})` });
  const openDays = atBulkOpen(p);
  const approveRest = openDays.length ? el("button", { class: "btn small", type: "button", onclick: () => atApproveRest(p, openDays), text: `อนุมัติที่ค้างทั้งหมดของคนนี้ (${openDays.length})` }) : null;
  return el("div", { class: "atbody" }, el("p", { class: "muted small atshift", text: atShiftText(p) }), p.truck ? atTruckHead(p) : null, table,
    el("div", { class: "atfoot" }, toggle, approveRest, atManualForm(p)));
}

// "07:50 → 20:00 (+1 วัน)  ·  ..." -- a day's scans as words
const atTimesText = (d) => (d.shifts.length
  ? d.shifts.map((s) => (s.out ? `${s.in} → ${s.out}${s.next_day ? " (+1 วัน)" : ""}${s.extra ? ` (สแกนกลางกะ ${s.extra})` : ""}`
    : s.exit ? `ไม่มีสแกนเข้า → ${s.in}${s.exit_next ? " (+1 วัน)" : ""} (สแกนขาเดียว)` : `${s.in} (สแกนขาเดียว)`)).join("  ·  ")
  : d.flag === "noscan" ? "ไม่มีสแกน" : "ไม่มีสแกน (เพิ่มโดยเจ้าของ)");

// the words of a short day and of a slip day with no scan (pure)
const atDayStatusText = (p, d) => (d.flag === "short" ? `ขาด ${atHM(atNeed(p, d) - d.minutes)} ชม.${d.minor ? " (นิดหน่อย)" : ""}` : d.flag === "noscan" ? "ใบว่ามา ไม่มีสแกน" : "");

function atDayStatus(p, d) {
  return d.flag === "single" ? el("span", { class: "badge warn", text: d.single_no ? `สแกนขาเดียว ครั้งที่ ${d.single_no}` : "สแกนขาเดียว" })
    : d.flag === "short" ? el("span", { class: d.minor ? "badge" : "badge warn", text: atDayStatusText(p, d) })
    : d.flag === "noscan" ? el("span", { class: "badge warn", text: atDayStatusText(p, d) })
    : d.flag === "twice" ? el("span", { class: "badge warn", title: atTwiceHint(p, d), text: "2 กะในวันเดียว" })
    : d.flag === "manual" ? el("span", { class: "badge", text: "เพิ่มเอง" }) : el("span", { class: "badge ok", text: "ปกติ" });
}

// ------------------------------------------------------------------ the LINE check (app/line_shift.py, owner 3 Dec 2026)
// The shift leaders' LINE group says which shift a mapped person was at work for, from WHEN they posted -- information only, it never
// changes the pay. The day shows the shift alone ("LINE: ดึก"), never times (owner: "no time needed"). Only ไม่ตรง days are listed.
const AT_LINE = { match: "LINE ตรงกัน", mismatch: "LINE ไม่ตรง", unknown: "LINE ยืนยันไม่ได้" };

// A second shift only the posts show (app/line_shift.py second_shift; owner, 29 Dec 2026): d.line.second { until, next_day } -- "maybe
// ควบกะ", for him to decide; never counted by itself. Open (atSecondOpen: listed, the cell says "2 กะ?") until the day is decided -- an
// อนุมัติ on a flagged day answered the flag, not this, so it stays open there. Pure.
const atLineSecond = (d) => (d && d.line && d.line.second) || null;
const atSecondOpen = (d) => !!atLineSecond(d) && (!d.review || (d.review.decision === "approve" && d.flag !== "ok"));
const atSecondUntil = (d) => `${d.line.second.until}${d.line.second.next_day ? "+1" : ""}`;
const atSecondText = (d) => `LINE มีโพสต์ถึง ${atSecondUntil(d)} เกินเวลากะ — อาจทำ 2 กะ (ควบกะ)`;
function atSecondBadge(d) {
  if (!atLineSecond(d)) return null;
  return el("span", { class: atSecondOpen(d) ? "badge warn" : "badge", title: `${atSecondText(d)} — ข้อมูลประกอบ ไม่เปลี่ยนค่าแรง ให้คุณตัดสินเอง`,
    text: `LINE ถึง ${atSecondUntil(d)} — อาจควบกะ` });
}

function atLineBadge(x) {
  if (!x) return null;
  const words = x.status === "unknown" ? AT_LINE.unknown : `LINE: ${x.shift || "—"}`;
  return el("span", { class: x.status === "mismatch" ? "badge warn" : x.status === "match" ? "badge ok" : "badge", title: [AT_LINE[x.status], x.text].filter(Boolean).join(" — "),
    text: x.status === "mismatch" ? `${words} (ไม่ตรง)` : words });
}

// the ไม่ตรง days of everyone mapped (of one branch, or of all: branch null), for the owner to look at -- and the days LINE says a second
// shift nobody has decided (atSecondOpen). Pure.
function atLineRows(people, branch) {
  return people.filter((p) => branch == null || atBranchOf(p) === branch).flatMap((p) => [...((p.line || {}).mismatch || []).map((m) => ({ p, m })),
    ...(p.days || []).filter(atSecondOpen).map((d) => ({ p, m: { date: d.date, text: atSecondText(d) } }))]);
}
// a person's branch as the page's switch names it ("—": none written on his record). Pure.
const atBranchOf = (p) => (p && p.branch) || "—";

// the list of them: a click opens that day on the grid
function atRenderLine() {
  const box = $("atLine");
  if (!box) return;
  const rows = atLineRows(at.data.people || [], at.branch);
  box.hidden = !rows.length || !at.lineOpen;                 // unfolded by its chip in the line above (attendance_top.js)
  if (box.hidden) { box.replaceChildren(); return; }
  const dmy = (iso) => `${iso.slice(8, 10)}/${iso.slice(5, 7)}/${iso.slice(0, 4)}`;
  box.replaceChildren(el("p", {}, el("strong", { text: `LINE ไม่ตรงกับสแกน ${rows.length} วัน` }),
    el("span", { class: "muted small", text: " — ข้อมูลประกอบเท่านั้น ไม่เปลี่ยนค่าแรง ให้คุณดูแล้วตัดสินเอง" })),
    el("ul", { class: "atline-list" }, ...rows.map(({ p, m }) => el("li", {},
      el("button", { class: "linkbtn", type: "button", onclick: () => { at.view = "grid"; renderAttendance(); atSelect(p.employee_id, m.date, { focus: true }); },
        text: `${dmy(m.date)} ${p.name} (${p.code})` }), ` — ${m.text}`))));
}

function atDayRow(p, d) {
  const dt = new Date(`${d.date}T00:00:00`);
  const times = atTimesText(d), status = atDayStatus(p, d);
  const ask = !!(p.truck && atTruckOpen(p) && atTruckDay(p, d.date).state === "auto");            // an automatic เด็กรถ day not checked yet
  return el("tr", { class: ask ? "atneed" : d.review ? "atdone" : d.flag === "ok" ? "" : d.minor ? "atneed atminor" : "atneed" },
    el("td", { class: "nowrap", text: `${AT_DOW[dt.getDay()]} ${beDate(d.date).replace(/ \d{4}$/, "")}` }),
    el("td", { text: times }),
    el("td", { class: "r nowrap", text: d.shifts.some((s) => s.out) ? atHM(d.minutes) : "—" }),
    el("td", {}, status, atLineBadge(d.line), atSecondBadge(d), atAskTwoBadge(d), atDouble(d) ? el("span", { class: "badge", text: "ควบกะ" }) : null,
      d.ot_minutes ? el("span", { class: "badge ok", text: `OT ${atHM(d.ot_minutes)}` }) : null, p.truck ? atTruckChip(p, d) : null),
    el("td", {}, d.held ? el("span", { class: "muted small", text: (d.slip || {}).why || "ตรวจใบลงเวลาก่อน" }) : d.flag === "ok" ? atOkControls(p, d) : atControls(p, d),
      p.truck ? atTruckControls(p, d) : null));
}

// ------------------------------------------------------------------ วันเด็กรถ on the card (owner, 29 Nov 2026)
// Who may switch: whoever may save a pay rule (the server says so, truck_can_decide; the switch itself is refused to anyone else). A
// database without schema_v101.sql shows the days read-only.
function atTruckEditable(p) {
  const d = at.data || {};
  return !!(p.truck && p.truck.source === "owner" && d.truck_can_decide && d.truck_ready && !d.truck_closed);
}

function atTruckHead(p) {
  const t = p.truck, d = at.data || {}, mine = atTruckEditable(p);
  const why = t.source === "owner" && d.truck_can_decide && !d.truck_ready ? " · ยังเปิด/ปิดไม่ได้ — ต้องรัน schema_v101.sql ก่อน" : "";
  const todo = mine ? (t.unchecked || []).length : 0;
  const all = todo ? el("button", { class: "btn small", type: "button", ...atTruckBusy(`all|${p.employee_id}`), onclick: () => atTruckAnswer(p, { confirm: true }),
    title: "ทุกวันที่ตรวจพบอัตโนมัติของคนนี้ถูกแล้ว — ยังเปิดอยู่ตามเดิม (ไม่ได้ตัดสินธงของวันนั้น)", text: `เด็กรถอัตโนมัติถูกทั้งหมด (${todo})` }) : null;
  // a date of his that is no counted day (its day was taken away): it has no row of its own, so it is switched off here
  const drop = mine ? (t.not_counted || []).map((x) => el("button", { class: "btn small", type: "button", ...atTruckBusy(`drop|${p.employee_id}|${x}`),
    onclick: () => atTruckAnswer(p, { date: x, truck: false }), text: `เอา ${atDM(x)} ออกจากวันเด็กรถ` })) : [];
  const btns = [all, ...drop].filter(Boolean);
  return el("p", { class: `small attruckline${todo ? " warn-text" : " muted"}` }, atTruckLine(t, mine) + why, ...btns.flatMap((b) => [" ", b]));
}

// the status column of a day: its tag (อัตโนมัติ / ถูกแล้ว / ปิดเอง), why it was detected, and a เด็กรถ day whose flag is not decided yet
function atTruckChip(p, d) {
  const t = p.truck, x = atTruckDay(p, d.date), rate = atNum(t.rate2), mine = atTruckEditable(p);
  if (t.source === "driver") return x.on ? el("span", { class: "badge ok", title: "ตามวันที่คนขับออกรถ", text: `เด็กรถ ${rate}` }) : null;
  const on = !mine && x.on ? el("span", { class: "badge ok", title: x.state === "hand" ? "เจ้าของเลือกเอง" : "ตรวจพบอัตโนมัติ", text: `เด็กรถ ${rate}` }) : null;
  const tag = x.state === "auto" ? el("span", { class: "badge warn", title: `ตรวจพบจากเวลาสแกน — นับเป็นวันเด็กรถ (${rate}) แล้ว รอตรวจ`, text: "อัตโนมัติ" })
    : x.state === "checked" ? el("span", { class: "badge ok", title: "ตรวจพบอัตโนมัติ และตรวจแล้ว", text: "อัตโนมัติ · ถูกแล้ว" })
    : x.state === "box" ? el("span", { class: "badge ok", title: "ใส่ไว้ในช่องวันออกรถของหน้าคำนวณเงินเดือน (ที่ใส่ไว้คือทั้งหมด)", text: "ตามช่องวันออกรถ" })
    : x.state === "off" ? el("span", { class: "badge", title: "ตรวจพบอัตโนมัติ แต่ไม่นับเป็นวันเด็กรถ", text: t.whole ? "ปิด · ตามช่องวันออกรถ" : "ปิดเอง" })
    : null;
  const wait = x.on && (t.undecided || []).includes(d.date)
    ? el("div", { class: "small warn-text", text: `ยังไม่ได้ตัดสินวันนี้ — ยังไม่นับ (อนุมัติ = นับเต็มวันที่ ${rate})` }) : null;
  if (!on && !tag && !wait) return null;
  return el("div", { class: "small attruckask" }, on, tag, x.cand ? el("div", { class: "muted", text: atTruckWhy(x.cand, p.expected) }) : null, wait);
}

// the เด็กรถ switch: one per day, on = paid at the second rate that day (a day with no scans or ไม่จ่าย gets none unless it is on)
function atTruckSwitch(p, d, x) {
  const title = x.state === "auto" ? "ตรวจพบอัตโนมัติ — เปิดอยู่ กดเพื่อปิด" : x.state === "checked" ? "ตรวจพบอัตโนมัติ (ถูกแล้ว) — กดเพื่อปิด"
    : x.state === "box" ? "ตามช่องวันออกรถในหน้าคำนวณเงินเดือน — กดเพื่อปิด"
    : x.state === "off" ? "ตรวจพบอัตโนมัติ แต่ปิดอยู่ — กดเพื่อเปิด" : x.on ? "เลือกเอง — กดเพื่อปิด" : "กดเพื่อนับวันนี้เป็นวันเด็กรถ";
  return el("button", { class: `atswitch${x.on ? " on" : ""}`, type: "button", role: "switch", "aria-checked": x.on ? "true" : "false",
    "aria-label": `เด็กรถ ${atDM(d.date)}`, title, ...atTruckBusy(`sw|${p.employee_id}|${d.date}`), onclick: () => atTruckAnswer(p, { date: d.date, truck: !x.on }) },
    el("span", { class: "atswitch-track", "aria-hidden": "true" }), el("span", { text: "เด็กรถ" }));
}

// a truck control's key (the keyboard focus comes back to it once the page is drawn again, atRefocus) and, while a switch is on its
// way, aria-disabled rather than disabled: a disabled button loses the focus (review, 29 Nov 2026) -- a tap then is ignored (atTruckAnswer)
function atTruckBusy(key) {
  return { "data-tk": key, "aria-disabled": at.truckBusy ? "true" : null };
}

function atTruckControls(p, d) {
  if (!atTruckEditable(p)) return null;
  const x = atTruckDay(p, d.date);
  if (!x.on && !x.cand && !(d.shifts.length && !(d.review && d.review.decision === "unpaid"))) return null;
  // ถูกแล้ว: an automatic day stays on and is no longer รอตรวจ -- the day's own flag (อนุมัติ / ครึ่งวัน ...) is not decided by it
  const ok = x.state === "auto" ? el("button", { class: "btn small", type: "button", ...atTruckBusy(`ok|${p.employee_id}|${d.date}`),
    title: "เด็กรถวันนี้ถูกแล้ว — ยังเปิดอยู่ (ธงของวันนี้ยังต้องตัดสินแยก)", onclick: () => atTruckAnswer(p, { date: d.date, truck: true }), text: "ถูกแล้ว" }) : null;
  return el("div", { class: "atbtns" }, atTruckSwitch(p, d, x), ok);
}

// one switch at a time: a second tap waits for the first reply (two at once could each write over the other; the server also writes
// only on the rule it read). Nothing here decides the day's attendance flag.
async function atTruckAnswer(p, body) {
  if (at.truckBusy || atCalm()) return;
  if (body.confirm) {
    const left = (p.truck.unchecked || []).map(atDM).join(", ");
    if (!confirm(`${p.name}: เด็กรถอัตโนมัติ ${(p.truck.unchecked || []).length} วัน (${left}) ถูกทั้งหมด?`)) return;
  }
  const key = atFocusKey(), was = body.date ? atWaitAt(p, body.date) : false;
  showErr("atError", "");
  at.truckBusy = true;
  at.keep.add(p.employee_id);
  atRedraw(p);
  atRefocus(key);
  try {
    const r = await atTruckQueue(() => api(`/api/payroll/truck-day/${p.employee_id}`, { method: "PUT", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ month: at.data.month, ...body }) }));
    atTruckTake(p, r);
  } catch (err) {
    if (err.status === 423) showHrLock(); else showErr("atError", err.message);
  } finally {
    at.truckBusy = false;
    atAfter(p, body.date || null, was);          // tallies, draws, and in the grid moves to the next waiting cell when this one is done
    atRefocus(key);
  }
}

// one truck read or write at a time, in the order asked: a decision's read-again (atTruckRefresh) waits for a switch still on its way,
// so the answer taken last is always the newest (review, 29 Nov 2026: a switch's late answer drew the block from before a decision)
function atTruckQueue(fn) {
  const run = at.truckChain.then(fn, fn);
  at.truckChain = run.then(() => {}, () => {});
  return run;
}

// a server answer about one person (a switch, or his block read again): his block, and his days' "half a day" suggestions as the
// server has them now -- a เด็กรถ day takes none, a detected day switched off may take one again (app/attendance_truck.py suggestions)
function atTruckTake(p, r) {
  if (r.truck) p.truck = r.truck; else delete p.truck;
  const s = r.suggest;
  if (s && typeof s === "object") for (const d of p.days || []) if (Object.prototype.hasOwnProperty.call(s, d.date)) d.suggest = s[d.date];
}

// the truck control that had the keyboard focus, found again once the cards are drawn anew: the same control, else that day's switch
// (a ถูกแล้ว that is gone), else his card's head
function atFocusKey() {
  const a = typeof document !== "undefined" ? document.activeElement : null;
  return (a && a.dataset && a.dataset.tk) || "";
}
// The keyboard focus put on a control by the page itself: on one inside the grid's panel it must not scroll the page. The panel is sticky
// at the bottom and the page keeps that much scroll padding for it (app.css, --at-panel-h), so a focus that may scroll takes a control of
// the panel for one hidden under it and moves the page by the panel's height (owner, 29 Dec 2026: "when i press เด็กรถ the page jumps
// up"; the หักกี่บาท box did the same). A card of แบบรายการ is brought into view as before.
function atFocus(n) {
  if (n) n.focus({ preventScroll: !!(n.closest && n.closest("#atPanel")) });
}
function atRefocus(key) {
  if (!key || typeof document === "undefined") return;
  const [, eid, date] = key.split("|");
  for (const k of [key, date ? `sw|${eid}|${date}` : "", `head|${eid}`]) {
    // only a control that is drawn: one in a hidden view takes no focus, and the next choice is tried (review, 29 Nov 2026)
    const n = k ? [...document.querySelectorAll(`[data-tk="${k}"]`)].find((x) => x.getClientRects().length) : null;
    if (n) { atFocus(n); return; }
  }
  const title = document.getElementById("atPanelTitle");    // the grid: the control is gone with the cell the panel moved on from
  if (title && at.view !== "list") title.focus({ preventScroll: true });
}

// his block read again after a flag of his is decided (his เด็กรถ / plant split follows it): one person, not the whole month
async function atTruckRefresh(p) {
  try {
    atTruckTake(p, await atTruckQueue(() => api(`/api/attendance/truck/${p.employee_id}?month=${encodeURIComponent(at.data.month)}`)));
  } catch (err) { showErr("atError", err.message); }
}

// who may confirm a ใบลงเวลา suggestion: the owner only (the server says so, slip.can_decide -- owner, 7 Dec 2026 "me first")
const atSlipCan = () => !!(at.data && at.data.slip && at.data.slip.can_decide);

// The decisions offered on a day. Someone read along his checked ใบลงเวลา (p.slipread, owner 29 Dec 2026) is paid the slip's days: a
// second shift is the slip's "2 แรง", so ควบกะ is not offered here (it would not reach his pay) -- unless the day already carries it.
function atDecisionKinds(p, d) {
  const cur = d.review ? d.review.decision : "";
  return AT_DECISIONS.filter(([k]) => (d.flag !== "manual" || k === "approve" || k === "half" || k === "double")
    && !(p.slipread && k === "double" && cur !== "double"));
}

// Why no day can be added by hand for him: his days are the slip's. "" for everyone else.
const atSlipAddNote = (p) => (p && p.slipread ? "วันทำงานของคนนี้มาจากใบลงเวลา — ถ้ามาทำงานวันนี้ แก้ที่ใบลงเวลา" : "");

function atControls(p, d) {
  const key = atKey(p.employee_id, d.date), cur = d.review ? d.review.decision : "";
  const buttons = atDecisionKinds(p, d).map(([k, label]) =>
    el("button", { class: `btn small${cur === k ? " primary" : ""}${!d.review && d.suggest === k ? " suggested" : ""}`, type: "button",
      title: !d.review && d.suggest === k ? "ข้อเสนอของระบบ" : null,
      onclick: () => (k === "full_penalty" ? atAskPenalty(p, d) : atDecide(p, d, k, 0)), text: label }));
  const wrap = el("div", { class: "atbtns" }, ...buttons);
  // what the day's ใบลงเวลา suggests (owner, 7 Dec 2026): its own mark and words, apart from the half-day suggestion above (whose bulk
  // button stays FREE_SINGLES only) -- shown to the owner only ("me first": only he confirms a slip's suggestion); the clerk sees the
  // slip's facts in the panel, never a suggestion to press
  const slipRec = atSlipCan() && !d.review && d.slip && d.slip.rec && d.slip.key ? d.slip.rec : null;
  if (slipRec) {
    const hit = buttons.find((b) => b.textContent === (AT_DECISIONS.find(([k]) => k === slipRec.decision) || [])[1]);
    if (hit) { hit.classList.add("slipsug"); hit.title = `ใบลงเวลาเสนอ: ${slipRec.label}`; }
    wrap.append(el("span", { class: "badge slipsug", title: d.slip.why || null, text: `ใบลงเวลาเสนอ: ${slipRec.label}` }));
  }
  if (cur === "full_penalty") wrap.append(el("span", { class: "small", text: `หัก ${atMoney(d.review.deduct_amount)} ฿` }));
  if (key in at.pending) {
    const input = el("input", { type: "number", min: "0", step: "1", inputmode: "decimal", placeholder: "หักกี่บาท", value: at.pending[key], class: "atamount", "aria-label": "จำนวนเงินที่หัก",
      oninput: (e) => { at.pending[key] = e.target.value; } });
    wrap.append(input, el("button", { class: "btn small primary", type: "button", onclick: () => atDecide(p, d, "full_penalty", at.pending[key]), text: "บันทึก" }),
      el("button", { class: "btn small", type: "button", onclick: () => { delete at.pending[key]; atRedraw(); }, text: "ยกเลิก" }));
    setTimeout(() => atFocus(input), 0);
  }
  if (d.review) wrap.append(el("button", { class: "btn small", type: "button", onclick: () => atDecide(p, d, "", 0), title: "เอาการตัดสินออก", text: "✕" }));
  return wrap;
}

// A normal day (owner, 29 Dec 2026, SB-FR014 21/12: "she worked two shifts ... and I cant add double shift too"): the scans are
// complete, so nothing waits -- but a second shift they do not show can be marked: ควบกะ (2 วัน). Every button once the day carries a
// decision (to change it or take it back), the scans read it as ควบกะ, or LINE says a second shift (atLineSecond).
function atOkControls(p, d) {
  if (d.review || d.double || atLineSecond(d)) return atControls(p, d);
  if (p.slipread) return null;                       // read along his checked slip: a second shift is the slip's to say, not a guess here
  return el("div", { class: "atbtns" }, el("span", { class: "muted small", text: "ทำ 2 กะในวันนี้ (สแกนไม่แสดง):" }),
    el("button", { class: "btn small", type: "button", title: "นับวันนี้เป็น 2 วัน", onclick: () => atDecide(p, d, "double", 0), text: "ควบกะ (2 วัน)" }));
}

function atAskPenalty(p, d) {
  if (atCalm()) return;
  at.pending[atKey(p.employee_id, d.date)] = d.review && d.review.decision === "full_penalty" ? String(d.review.deduct_amount) : "";
  atRedraw();
}

async function atDecide(p, d, decision, amount) {
  if (atCalm()) return;                           // the panel has just moved on by itself: a second tap is not for this cell
  showErr("atError", "");
  const was = atWaitAt(p, d.date);
  try {
    const r = await api("/api/attendance/review", { method: "PUT", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ employee_id: p.employee_id, work_date: d.date, decision, deduct_amount: amount || 0, manual: d.flag === "manual" }) });
    d.review = r.review;
    delete at.pending[atKey(p.employee_id, d.date)];
    if (!r.review && d.flag === "manual") p.days = p.days.filter((x) => x !== d);        // a day added by hand disappears with its decision
    if (!p.days.length) at.data.people = at.data.people.filter((x) => x !== p);
    if (p.truck) await atTruckRefresh(p);                                                // his เด็กรถ / plant split follows the decision
    atAfter(p, d.date, was);                                                             // the grid moves on to the next waiting cell
  } catch (err) { if (err.status === 423) showHrLock(); else showErr("atError", err.message); }
}

async function atApproveRest(p, days) {
  if (!confirm(`อนุมัติ ${days.length} วันที่ยังค้างของ ${p.name} (จ่ายเต็มวันทั้งหมด)?`)) return;
  showErr("atError", "");
  try {
    for (const d of days) {
      const r = await api("/api/attendance/review", { method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ employee_id: p.employee_id, work_date: d.date, decision: "approve" }) });
      d.review = r.review;
    }
  } catch (err) { if (err.status === 423) showHrLock(); else showErr("atError", err.message); }
  if (p.truck) await atTruckRefresh(p);                                                  // his เด็กรถ / plant split follows the decisions
  atAfter(p, null, false);
}

// One person as the server read him again, alone (the answer to a day added by hand): his days, counts, money taken and LINE check
// are replaced in place -- the same object, so the grid's row and the panel still hold him. His truck days (atTruckRefresh) and his
// ใบลงเวลา are not in the answer and stay. false when the answer is not him. Pure.
function atTakePerson(p, got) {
  if (!p || !got || got.employee_id !== p.employee_id || !Array.isArray(got.days)) return false;
  p.days = got.days;
  p.counts = got.counts || p.counts;
  p.deduct = got.deduct || 0;
  if (got.line) p.line = got.line; else delete p.line;
  return true;
}

// A day he worked with no scans, added by hand (a full day, a half, a ควบกะ). The save answers with him alone, read again
// (app/attendance.py set_review, with_person), and the page takes that: the whole month is NOT read again (owner, 29 Dec 2026: "why
// เพิ่ม เต็มวัน button is so slow" -- that read is about 40 reads of the database, 3 to 4 seconds a press). Somebody whose ใบลงเวลา
// is laid on the month is still read whole (the slips are compared over everyone), and so is an answer with nobody in it.
async function atAddManual(p, day, decision) {
  if (!day) return showErr("atError", "เลือกวันที่ก่อน");
  showErr("atError", "");
  try {
    const r = await api("/api/attendance/review", { method: "PUT", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ employee_id: p.employee_id, work_date: day, decision, manual: true, with_person: true }) });
    if (!p.slip && atTakePerson(p, r && r.person)) {
      if (p.truck) await atTruckRefresh(p);                                                // his เด็กรถ / plant split follows the new day
      return atAfter(p, day, false);
    }
    await atLoad(at.data.month);
    renderAttendance();
  } catch (err) { if (err.status === 423) showHrLock(); else showErr("atError", err.message); }
}

function atManualForm(p) {
  if (atSlipAddNote(p)) return el("span", { class: "atmanual muted small", text: atSlipAddNote(p) });
  const date = el("input", { type: "date", min: at.data.start, max: at.data.end, "aria-label": "วันที่ทำงานแต่ไม่มีสแกน" });
  const add = (decision) => () => atAddManual(p, date.value, decision);
  return el("span", { class: "atmanual" }, el("span", { class: "muted small", text: "ทำงานแต่ไม่มีสแกน:" }), date,
    el("button", { class: "btn small", type: "button", onclick: add("approve"), text: "เพิ่ม เต็มวัน" }), el("button", { class: "btn small", type: "button", onclick: add("half"), text: "เพิ่ม ครึ่งวัน" }));
}

// "ใช้ข้อเสนอครึ่งวัน": the suggestions of the branch shown only (owner, 29 Dec 2026: the page is one branch at a time)
async function atApplySuggestions() {
  const b = at.branch, n = b == null ? at.data.totals.suggested : atBranchTally(at.data.people, b).suggested;
  if (!confirm(`ใช้ข้อเสนอ “ค่าแรงครึ่งวัน” กับ ${n} วัน${b ? `ของ${atBranchLabel(b)}` : ""}?\nแก้เป็นอย่างอื่นรายวันได้ภายหลัง`)) return;
  showErr("atError", "");
  try {
    await api("/api/attendance/apply-suggestions", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ month: at.data.month, branch: b == null ? "" : b }) });
    await atLoad(at.data.month);
    renderAttendance();
  } catch (err) { showErr("atError", err.message); }
}

// ------------------------------------------------------------------ upload
async function atUploadFiles(files) {
  const note = $("atUploadNote");
  note.hidden = false;
  note.replaceChildren(el("span", { class: "muted", text: "กำลังอ่านไฟล์…" }));
  const lines = [];
  let month = "";
  for (const f of files) {
    try {
      const body = new FormData();
      body.append("file", f);
      const r = await api("/api/attendance/upload", { method: "POST", body });
      month = r.month;
      lines.push(el("div", {}, el("strong", { text: f.name }), ` — งวด ${beDate(r.period_start)} – ${beDate(r.period_end)} · ${r.people} คน · อ่านสแกน ${r.punches_read} รายการ (ใหม่ ${r.punches_added})`,
        r.unknown.length ? el("details", {}, el("summary", { class: "small", text: `ข้าม ${r.unknown.length} รหัสที่ไม่มีในรายชื่อพนักงาน (เช่น คนที่ออกไปนานแล้ว)` }), el("div", { class: "muted small", text: r.unknown.join(", ") })) : null));
    } catch (err) {
      lines.push(el("div", { class: "error", text: `${f.name}: ${err.message}` }));
    }
  }
  note.replaceChildren(...lines);
  at.rowIds = null;                               // new people may have come with the file
  if (month) {
    if (await atLoad(month)) { atFillFilters(); renderAttendance(); }
  }
}

function renderAtHistory() {
  const box = $("atHistory"), ups = at.data.uploads || [];
  box.hidden = !ups.length;
  if (!ups.length) return;
  box.replaceChildren(el("h3", { text: "ไฟล์ที่อัปโหลดล่าสุด" }), el("div", { class: "tablewrap" }, el("table", { class: "emptable" },
    el("thead", {}, el("tr", {}, ...["ไฟล์", "งวด", "คน", "สแกนใหม่", "อัปโหลดเมื่อ"].map((x) => el("th", { text: x })))),
    el("tbody", {}, ...ups.map((u) => el("tr", {}, el("td", { text: u.filename }), el("td", { text: `${beDate(u.period_start)} – ${beDate(u.period_end)}` }), el("td", { class: "r", text: String(u.people) }),
      el("td", { class: "r", text: String(u.punches_added) }), el("td", { text: beDate(u.at) })))))));
}

// ------------------------------------------------------------------ wiring
function atShiftMonth(n) {                      // n = -1: the month before (the list runs newest first, so that is the next entry)
  const sel = $("atMonth"), to = sel.selectedIndex - n;
  if (to < 0 || to >= sel.options.length) return;
  sel.selectedIndex = to;
  atChangeMonth();
}

async function atChangeMonth() {
  at.pending = {};
  at.keep.clear();
  at.rowIds = null; at.anchor = ""; at.sel = null; at.also = null;   // a one-person visit stays on him: atSoloNote says so, with the way back
  if (await atLoad($("atMonth").value)) { atFillFilters(); renderAttendance(); }
}

function initAttendance() {
  $("atMonth").addEventListener("change", atChangeMonth);
  $("atPrev").addEventListener("click", () => atShiftMonth(-1));
  $("atNext").addEventListener("click", () => atShiftMonth(1));
  $("atUpload").addEventListener("click", () => $("atFile").click());
  $("atFile").addEventListener("change", async (e) => { const files = [...e.target.files]; e.target.value = ""; if (files.length) await atUploadFiles(files); });
  $("atSearch").addEventListener("input", atFiltersChanged);
  $("atSched").addEventListener("toggle", () => { if ($("atSched").open) atLoadSchedules(); });
  $("atSchedSearch").addEventListener("input", renderSchedules);
  $("atSchedShow").addEventListener("change", renderSchedules);
  for (const id of ["atShow", "atBranch", "atPosition", "atKind"]) $(id).addEventListener("change", atFiltersChanged);
  // "เฉพาะคนที่ค้าง": the old แสดง filter's two ends (open | all)
  $("atOnlyOpen").addEventListener("change", (e) => { $("atShow").value = e.target.checked ? "open" : "all"; atFiltersChanged(); });
  atInitGrid();
}

// a filter changed: the rows are worked out again (and a one-person visit becomes the whole team under these filters)
function atFiltersChanged() {
  at.keep.clear();
  at.rowIds = null;
  at.also = null;
  if (at.only) {
    at.only = null;
    try { if (at.data) history.replaceState(null, "", `#attendance/${at.data.month}`); } catch (e) { /* the hash stays: harmless */ }
  }
  if (at.data) renderAttendance();
}

// ------------------------------------------------------------------ the month list
const AT_MONTH_NAMES = ["มกราคม", "กุมภาพันธ์", "มีนาคม", "เมษายน", "พฤษภาคม", "มิถุนายน", "กรกฎาคม", "สิงหาคม", "กันยายน", "ตุลาคม", "พฤศจิกายน", "ธันวาคม"];

function atCurrentPayMonth() {                  // 26 Aug .. 25 Sep is "2026-09": from the 26th on it is next month's
  const d = new Date(), idx = d.getFullYear() * 12 + d.getMonth() + (d.getDate() >= 26 ? 1 : 0);
  return `${Math.floor(idx / 12)}-${String(idx % 12 + 1).padStart(2, "0")}`;
}

function atFillMonths(selected) {
  const sel = $("atMonth"), cur = atCurrentPayMonth(), top = selected && selected > cur ? selected : cur;
  const base = +top.slice(0, 4) * 12 + (+top.slice(5, 7) - 1);
  const list = [];
  for (let i = 0; i < 36; i++) { const idx = base - i; list.push(`${Math.floor(idx / 12)}-${String(idx % 12 + 1).padStart(2, "0")}`); }
  if (selected && !list.includes(selected)) list.push(selected);
  sel.replaceChildren(...list.map((ym) => el("option", { value: ym, text: `${AT_MONTH_NAMES[+ym.slice(5, 7) - 1]} ${+ym.slice(0, 4) + 543}` })));
  sel.value = selected || list[0];
}

// ------------------------------------------------------------------ shift times (settings): the default for the branch and position, and each worker's own exception
function atShiftText(p) {
  if (p.schedule) return `เวลากะ ${p.schedule.start}–${p.schedule.end} (ตั้งเวลาเอง) = ${atHM(p.expected)} ชม.${p.ot_applies ? " · ที่เกินกะนับเป็น OT" : ""}`;
  if (p.free) return "เด็กรถ / คนขับ: เวลาไม่แน่นอน — ไม่เช็คทำงานไม่ครบเวลา และไม่มี OT";
  if (p.fixed) return `เวลากะตามค่าเริ่มต้น ${atHM(p.expected)} ชม.${p.ot_applies ? " · ที่เกินกะนับเป็น OT" : ""} — เปลี่ยนได้ที่แท็บ “ไฟล์ · ตั้งเวลากะ”`;
  return "ไม่กำหนดเวลากะ (ตั้งเวลาได้ที่แท็บ “ไฟล์ · ตั้งเวลากะ”)";
}

async function atLoadSchedules() {
  try {
    at.sched = await api("/api/attendance/schedules");
    renderSchedules();
  } catch (err) {
    if (err.status === 423) return showHrLock();
    showErr("atError", err.message);
  }
}

function renderSchedules() {
  const box = $("atSchedBody");
  if (!at.sched) return;
  if (!at.sched.ready) { box.replaceChildren(el("div", { class: "edit-banner" }, "ยังตั้งเวลาไม่ได้ — ต้องรันไฟล์ ", el("strong", { text: "schema_v27.sql" }), " ใน Supabase ก่อน")); return; }
  const tokens = $("atSchedSearch").value.trim().split(/\s+/).map(empNorm).filter(Boolean), show = $("atSchedShow").value;
  const rows = at.sched.people
    .filter((p) => show === "own" ? p.start : show === "fixed" ? p.default_minutes != null || p.start : true)
    .filter((p) => !tokens.length || tokens.every((t) => empNorm([p.name, p.code, p.position, p.branch].join("|")).includes(t)));
  fill($("atSchedCount"), `${rows.length} คน · ตั้งเวลาเองแล้ว ${at.sched.people.filter((p) => p.start).length} คน`);
  box.replaceChildren(rows.length ? el("div", { class: "tablewrap" }, el("table", { class: "emptable attable" },
    el("thead", {}, el("tr", {}, ...["พนักงาน", "ตำแหน่ง · สาขา", "ค่าเริ่มต้น", "เริ่ม", "เลิก", "ชม.", ""].map((x) => el("th", { text: x })))),
    el("tbody", {}, ...rows.map(atSchedRow)))) : el("p", { class: "muted empty", text: "ไม่พบคนที่ตรงกับตัวกรอง" }));
}

function atSchedRow(p) {
  const start = el("input", { type: "time", class: "attime", value: p.start || "", "aria-label": `เวลาเริ่มของ ${p.name}` });
  const end = el("input", { type: "time", class: "attime", value: p.end || "", "aria-label": `เวลาเลิกของ ${p.name}` });
  const hours = el("td", { class: "r nowrap", text: p.minutes ? atHM(p.minutes) : "" });
  const save = async () => {
    if (!!start.value !== !!end.value) return;                       // wait until both are filled (or both emptied)
    showErr("atError", "");
    try {
      const r = await api("/api/attendance/schedule", { method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ employee_id: p.employee_id, start: start.value, end: end.value }) });
      Object.assign(p, { start: r.start, end: r.end, minutes: r.minutes });
      renderSchedules();
      if (await atLoad(at.data.month)) renderAttendance();         // the review below follows the new time
    } catch (err) { showErr("atError", err.message); }
  };
  start.addEventListener("change", save);
  end.addEventListener("change", save);
  const clear = el("button", { class: "btn small", type: "button", title: "กลับไปใช้ค่าเริ่มต้น", onclick: () => { start.value = ""; end.value = ""; save(); }, text: "ใช้ค่าเริ่มต้น" });
  return el("tr", { class: p.start ? "atdone" : "" },
    el("td", {}, el("strong", { text: p.name }), el("div", { class: "muted small", text: p.code })),
    el("td", { class: "small", text: `${p.position || "—"} · ${p.branch || "—"}` }),
    el("td", { class: "small", text: p.default_minutes != null ? `${atHM(p.default_minutes)} ชม.` : "เวลาอิสระ" }),
    el("td", {}, start), el("td", {}, end), hours, el("td", {}, p.start ? clear : null));
}
