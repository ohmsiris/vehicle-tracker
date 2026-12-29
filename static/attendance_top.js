"use strict";

// เวลาทำงาน, the top of the page (owner, 29 Dec 2026: "i think this is bad design ... so many confusing buttons and why do we have one table
// for both saraburi and kk when we already have the change branch button above"). Three things, drawn by atRenderTop (attendance.js):
//   the bar    ONE branch switch -- the grid, the counts, the LINE list and the ใบลงเวลา card all follow it (at.branch); each branch says
//              how many cells still wait, so the other one is never forgotten
//   the tabs   the page's steps: 1 ใบลงเวลา (the branch's paper slips), 2 ตรวจสแกน (the grid) -- the order he works in since 29 Dec 2026,
//              the slip checked first and the scans decided with it beside them -- and the rarely used (the scanner's files,
//              each worker's own shift times) -- one of them shown at a time (at.tab)
//   the line   what waits in the branch, in place of the nine tiles: the count, how far the deciding is, and a chip per kind of flag that
//              limits the grid to it (the old ประเภทธง list), LINE ไม่ตรง unfolding its list, the half-day suggestions' one button
// Nothing here decides anything. Loaded after attendance_slips.js; nothing runs at load time.

const AT_BRANCHES = ["สระบุรี", "แก่งคอย"];
const AT_BRANCH_KEY = "vt_at_branch";
const AT_TABS = [["slips", "ใบลงเวลา"], ["scan", "ตรวจสแกน"], ["files", "ไฟล์ · ตั้งเวลากะ"]];
const atBranchLabel = (b) => (b === "—" ? "ไม่ระบุสาขา" : b);

// ------------------------------------------------------------------ pure helpers (Node tests)
// the switch's branches: the two sites, then any other name written on someone who has times this month (none today)
function atBranchNames(people) {
  const seen = new Set((people || []).map(atBranchOf));
  return [...AT_BRANCHES, ...[...seen].filter((b) => !AT_BRANCHES.includes(b)).sort()];
}

// one branch's counts (branch null: everyone), from the days as they stand now:
//   open     cells that wait -- a flag nobody decided, and an automatic เด็กรถ day not checked yet (a day that is both counts once), as
//            the old ค้างตัดสิน tile; single / short / twice: the waiting flags of each kind; truck: the เด็กรถ days waiting
//   decided  flags decided; double: ควบกะ days and the "2 กะ?" ones (shown, never asked); suggested: half-day suggestions not applied; line: LINE ไม่ตรง days
function atBranchTally(people, branch) {
  const t = { people: 0, days: 0, open: 0, decided: 0, single: 0, short: 0, twice: 0, noscan: 0, truck: 0, truck_people: 0, double: 0, suggested: 0, ot_minutes: 0, line: 0 };
  for (const p of people || []) {
    if (branch != null && atBranchOf(p) !== branch) continue;
    t.people += 1;
    for (const d of p.days || []) {
      t.days += 1;
      if (atIsFlag(d)) { if (d.review) t.decided += 1; else { t.open += 1; t[d.flag] += 1; } }
      if (atTwo(d)) t.double += 1;
      if (d.suggest && !d.review) t.suggested += 1;
      t.ot_minutes += d.ot_minutes || 0;
    }
    t.open += atTruckExtra(p);
    t.truck += atTruckOpen(p);
    if (p.truck) t.truck_people += 1;
    t.line += ((p.line || {}).mismatch || []).length + (p.days || []).filter(atSecondOpen).length;     // and a second shift only LINE shows
  }
  return t;
}

// how far the deciding is: { total, pct } -- 100 only when nothing waits (99.6% is not "done")
function atProgress(t) {
  const total = t.open + t.decided;
  return { total, pct: !total ? 0 : t.open ? Math.min(99, Math.round((t.decided / total) * 100)) : 100 };
}

// the branch a visit shows: the one asked for (a person's, the slips'), else the one shown last, else the first
function atBranchPick(names, want, cur, stored) {
  for (const b of [want, cur, stored]) if (b != null && names.includes(b)) return b;
  return names[0];
}

// the chips of the line: [kind, label, count or null] -- a kind nothing waits for is left out unless it is the one picked
function atChipList(t, kind) {
  const out = [["", "ทั้งหมด", t.open]];
  for (const [k, label] of [["single", "สแกนขาเดียว"], ["short", "ไม่ครบเวลา"], ["twice", "2 กะในวันเดียว"], ["noscan", "ใบมา ไม่มีสแกน"]]) if (t[k] || kind === k) out.push([k, label, t[k]]);
  if (t.truck_people || kind === "truck") out.push(["truck", t.truck ? "เด็กรถรอตรวจ" : "วันเด็กรถ", t.truck || null]);
  if (t.double || kind === "double") out.push(["double", "ควบกะ", t.double]);
  return out;
}

// the scanner's file of the month shown, newest first in the list the server sends (it lists other months' files too)
function atLastUpload(ups, start, end) {
  return (ups || []).find((u) => u.period_start <= end && u.period_end >= start) || null;
}

// ------------------------------------------------------------------ the branch
function atStored() {
  try { return localStorage.getItem(AT_BRANCH_KEY); } catch (e) { return null; }       // blocked storage: the first branch
}

// a visit (openAttendance, once the month is loaded): the branch it shows, and the ใบลงเวลา card on the same one
function atPickBranch(want) {
  at.branch = atBranchPick(atBranchNames(at.data.people), want || null, at.branch, atStored());
  if (typeof atsFollow === "function") atsFollow(at.branch);
}

// the switch: everything below follows -- the rows, the counts, the positions, the slips; a cell picked in the other branch is let go
function atSetBranch(b) {
  if (b === at.branch || !at.data) return;
  at.branch = b;
  try { localStorage.setItem(AT_BRANCH_KEY, b); } catch (e) { /* remembered for this visit only */ }
  for (const id of ["atPosition", "atKind", "atSearch"]) $(id).value = "";
  Object.assign(at, { sel: null, anchor: "", lineOpen: false, view: "grid", pending: {} });
  if (typeof atsFollow === "function") atsFollow(b);
  atFillFilters();
  atFiltersChanged();                            // the rows again, and the whole page drawn (a one-person visit ends)
  const on = $("atBranchSeg").querySelector('[aria-pressed="true"]');
  if (on) on.focus({ preventScroll: true });
}

// ------------------------------------------------------------------ the bar
function atRenderBar() {
  const box = $("atBranchSeg");
  if (!box || !at.data) return;
  const had = box.contains(document.activeElement);
  box.replaceChildren(...atBranchNames(at.data.people).map((b) => {
    const t = atBranchTally(at.data.people, b), on = b === at.branch;
    return el("button", { class: `atbr${on ? " on" : ""}`, type: "button", "aria-pressed": String(on), onclick: () => atSetBranch(b) }, atBranchLabel(b),
      t.open ? el("small", { class: "n", text: `ค้าง ${t.open}` }) : t.people ? el("small", { class: "n ok", text: "ครบ" }) : null);
  }));
  if (had) { const on = box.querySelector('[aria-pressed="true"]'); if (on) on.focus({ preventScroll: true }); }
  const up = atLastUpload(at.data.uploads, at.data.start, at.data.end), here = atBranchTally(at.data.people, at.branch).people;
  fill($("atLastFile"), [up ? `ไฟล์สแกนล่าสุด ${beDate(up.at)}` : at.data.people.length ? "" : "ยังไม่มีไฟล์สแกนของงวดนี้", here ? `${here} คน` : ""].filter(Boolean).join(" · "));
}

// ------------------------------------------------------------------ the tabs
// ใบลงเวลา is a step only from the month the slips began, for a branch that hands them in (attendance_slips.js)
const atSlipsTabOn = () => typeof ATS_FIRST !== "undefined" && !!at.data && at.data.month >= ATS_FIRST && ATS_BRANCHES.some(([b]) => b === at.branch);

// The tabs in their order, each step with its number: [[key, label, n | null]]. Without the ใบลงเวลา step the scans are step 1. Pure.
function atTabList(slipsOn) {
  let n = 0;
  return AT_TABS.filter(([k]) => k !== "slips" || slipsOn).map(([k, label]) => [k, label, k === "files" ? null : ++n]);
}

// The step a visit opens on (owner, 29 Dec 2026: the slips first, the scan table after): ใบลงเวลา while its slips wait for someone (to
// be checked, confirmed, read again, or still being read), else ตรวจสแกน -- a branch with no slip handed in has nothing waiting on step
// 1. Chosen once for a month and branch (s.done = the key it was chosen for), never while the slips are still loading (known), never
// off the files tab; slips that could not be loaded (failed) have nothing to do on them. -> "slips" | "scan" | null (not to be chosen
// now). Pure.
function atOpenStep(s) {
  if (s.done === s.key || s.tab === "files") return null;
  if (!s.slipsOn) return "scan";
  if (!s.known) return null;
  return !s.failed && s.badge && ["warn", "urgent", "shop"].includes(s.badge.tone) ? "slips" : "scan";
}

const atTabKey = () => `${at.data.month}|${at.branch}`;

// Opens the page on that step, once per month and branch. A step he picked himself, a link to one person or to a branch's slips, and
// a cell he already opened are never moved (at.tabDone). -> true when it changed the tab (and drew it).
function atAutoTab() {
  if (!at.data) return false;
  const key = atTabKey(), slipsOn = atSlipsTabOn();
  if (at.tabHold || at.sel || at.only) { at.tabHold = false; at.tabDone = key; return false; }
  const to = atOpenStep({ key, done: at.tabDone, tab: at.tab, slipsOn, known: typeof atsKnown === "function" && atsKnown(),
    badge: slipsOn && typeof atsBadge === "function" ? atsBadge() : null, failed: typeof ats_ !== "undefined" && !!ats_.err });
  if (!to) return false;
  at.tabDone = key;
  if (to === at.tab) return false;
  atSetTab(to, true);
  return true;
}

function atRenderTabs() {
  const box = $("atTabs");
  if (!box || !at.data) return;
  const slips = atSlipsTabOn();
  if (at.tab === "slips" && !slips) at.tab = "scan";
  if (atAutoTab()) return;                                   // it drew the tabs itself, on the step it opened
  const t = atBranchTally(at.data.people, at.branch);
  const badge = { scan: t.open ? { text: `ค้าง ${t.open}`, tone: "urgent" } : t.people ? { text: "ครบแล้ว", tone: "ok" } : null,
    slips: slips && typeof atsBadge === "function" ? atsBadge() : null };
  const had = box.contains(document.activeElement) ? document.activeElement.dataset.tab : "";
  box.hidden = false;
  box.replaceChildren(...atTabList(slips).map(([k, label, n]) => {
    const on = k === at.tab, b = badge[k];
    return el("button", { class: `attab${on ? " on" : ""}${k === "files" ? " quiet" : ""}`, type: "button", role: "tab", "aria-selected": String(on), "data-tab": k, onclick: () => atSetTab(k) },
      n == null ? null : el("i", { "aria-hidden": "true", text: String(n) }), el("span", { text: label }),
      b ? el("span", { class: `badge ${b.tone}`.trim(), text: b.text }) : null);
  }));
  if (had) { const n = box.querySelector(`[data-tab="${had}"]`); if (n) n.focus({ preventScroll: true }); }
  atShowTab();
}

function atShowTab() {
  for (const [id, k] of [["atTabScan", "scan"], ["atTabSlips", "slips"], ["atTabFiles", "files"]]) $(id).hidden = at.tab !== k;
}

function atSetTab(k, auto) {
  if (k === at.tab || !at.data) return;
  at.tab = k;
  if (!auto) at.tabDone = atTabKey();                        // his own pick: the page never moves him off it
  if (k === "scan") { renderAttendance(); return; }          // the grid measures its room: drawn once it is shown again
  atRenderTabs();
  atFitGrid();                                               // no room kept under the page for the grid's panel
  if (k === "slips" && typeof atsDraw === "function") atsDraw();
  if (k === "files" && !$("atSched").open) $("atSched").open = true;      // its list loads as it opens (initAttendance)
}

// ------------------------------------------------------------------ the line of what waits
function atSetKind(k) {
  $("atKind").value = $("atKind").value === k ? "" : k;      // the chip picked again: back to everything
  atFiltersChanged();
  const n = $("atSum").querySelector(`[data-chip="${$("atKind").value}"]`);
  if (n) n.focus({ preventScroll: true });
}

function atRenderSum() {
  const box = $("atSum");
  if (!box || !at.data) return;
  const d = at.data, t = atBranchTally(d.people, at.branch), kind = $("atKind").value, pr = atProgress(t);
  $("atOnlyOpen").checked = $("atShow").value === "open";
  box.hidden = false;
  if (!t.people) {
    box.replaceChildren(el("p", { class: "muted", text: d.people.length ? `ยังไม่มีเวลาทำงานของ${atBranchLabel(at.branch)}ในงวดนี้` : "ยังไม่มีข้อมูลของงวดนี้ — กด “+ ไฟล์จากเครื่องสแกน”" }));
    return;
  }
  const big = el("div", { class: `atsum-big${t.open ? "" : " ok"}` }, el("b", { text: t.open ? String(t.open) : "ครบ" }),
    el("span", { text: t.open ? "ช่องรอตัดสิน" : "ไม่มีช่องรอตัดสิน" }));
  const meter = pr.total ? el("div", { class: "atsum-meter", role: "img", "aria-label": `ตัดสินแล้ว ${t.decided} จาก ${pr.total}` },
    el("div", {}, el("span", { text: `ตัดสินแล้ว ${t.decided} จาก ${pr.total}` }), el("span", { text: `${pr.pct}%` })),
    el("div", { class: "atsum-track" }, el("i", { style: `width:${pr.pct}%` }))) : null;
  const chips = el("div", { class: "atsum-chips", role: "group", "aria-label": "ดูเฉพาะ" }, el("span", { class: "muted small", text: "ดูเฉพาะ" }),
    ...atChipList(t, kind).map(([k, label, n]) => el("button", { class: `atchip${k === kind ? " on" : ""}${k === "double" ? " info" : ""}`, type: "button",
      "aria-pressed": String(k === kind), "data-chip": k, onclick: () => atSetKind(k) }, label, n == null ? null : el("b", { text: ` ${n}` }))),
    // LINE ไม่ตรง: information only (it never changes pay) -- the chip unfolds its list under the line
    t.line ? el("button", { class: `atchip info${at.lineOpen ? " on" : ""}`, type: "button", "aria-expanded": String(!!at.lineOpen), "data-chip": "line",
      title: "กะใน LINE กลุ่มหัวหน้ากะ ไม่ตรงกับสแกน หรือโพสต์ต่อเนื่องเกินเวลากะ (ไม่เปลี่ยนค่าแรง)", onclick: atToggleLine }, "LINE ไม่ตรง", el("b", { text: ` ${t.line}` })) : null);
  const ot = t.ot_minutes ? el("span", { class: "muted small nowrap", title: "ส่วนที่ทำเกินกะ", text: `โอทีรวม ${atHM(t.ot_minutes)} ชม.` }) : null;
  const free = d.free_singles;
  const sug = t.suggested ? el("button", { class: "btn small suggested", type: "button", onclick: atApplySuggestions,
    title: `สแกนขาเดียวครั้งที่ 1–${free} ของเดือน: ข้อเสนอคือ “ค่าแรงครึ่งวัน” (ครั้งที่ ${free + 1} เป็นต้นไปไม่มีข้อเสนอ ต้องเลือกเอง)`,
    text: `ใช้ข้อเสนอครึ่งวัน (${t.suggested} วัน)` }) : null;
  const row = el("div", { class: "atsum-row" }, big, meter, chips, ot, el("span", { class: "atgrow" }), sug);
  box.replaceChildren(...[row,
    d.truck_error ? el("p", { class: "error small", text: `วันเด็กรถ: ${d.truck_error}` }) : null,
    d.slip_error ? el("p", { class: "error small", text: d.slip_error }) : null].filter(Boolean));
}

function atToggleLine() {
  at.lineOpen = !at.lineOpen;
  atRenderSum();
  atRenderLine();
  const n = $("atSum").querySelector('[data-chip="line"]');
  if (n) n.focus({ preventScroll: true });
}

// the month could not be loaded: nothing of the top is left standing
function atTopClear() {
  for (const id of ["atBranchSeg", "atTabs", "atSum", "atLine"]) if ($(id)) $(id).replaceChildren();
  for (const id of ["atTabs", "atSum", "atLine"]) if ($(id)) $(id).hidden = true;
  if ($("atLastFile")) fill($("atLastFile"), "");
}
