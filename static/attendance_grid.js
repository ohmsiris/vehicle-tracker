"use strict";

// เวลาทำงาน as one grid (owner, 29 Nov 2026: "can I get like a table view like the timetable sheet instead ... calendar view instead of
// a list ... dates day at the top then the cells have the table ... concerned about all the buttons"). One row per person, the dates
// across the top, half a pay month at a time (26..10 | 11..25; a phone: a week), the whole-month totals on the right. A cell is one
// button with three short lines (in / out / hours or the result) and no buttons of its own: a click opens the ONE panel under the grid,
// which has the day's decisions and, once one is made, moves on to the next waiting cell by itself.
// Nothing here decides anything: the panel calls the same functions as the card list (static/attendance.js: atDecide, atTruckAnswer ...),
// which stays as "แบบรายการ". Pure helpers first (Node tests: tests/test_attendance_grid.py), the page after. Loaded after attendance.js;
// nothing runs at load time.

const AT_PHONE = "(max-width: 767px)";
const AT_SPAN_KEY = "vt_at_span";
const atEsc = (s) => String(s == null ? "" : s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const atUtc = (iso) => Date.UTC(+iso.slice(0, 4), +iso.slice(5, 7) - 1, +iso.slice(8, 10));
const atDow = (iso) => AT_DOW[new Date(atUtc(iso)).getUTCDay()];
const atDMY = (iso) => `${iso.slice(8, 10)}/${iso.slice(5, 7)}/${iso.slice(0, 4)}`;

// ------------------------------------------------------------------ the dates (pure)
function atDateList(start, end) {
  const out = [];
  for (let t = atUtc(start), e = atUtc(end); t <= e; t += 86400000) out.push(new Date(t).toISOString().slice(0, 10));
  return out;
}

// the two halves of a pay month, from the month's own start and end: the start .. the 10th, the 11th .. the end (26/10-10/11 | 11/11-25/11)
function atHalves(start, end) {
  const all = atDateList(start, end);
  let i = all.indexOf(`${end.slice(0, 8)}10`);
  if (i < 0 || i >= all.length - 1) i = Math.ceil(all.length / 2) - 1;          // a period that is not 26..25: cut in the middle
  return [all.slice(0, i + 1), all.slice(i + 1)].filter((x) => x.length);
}

// a phone's weeks: dates cut into near-equal pieces of at most `max` days (16 days -> 6, 5, 5; 15 -> 5, 5, 5; 31 -> 7, 6, 6, 6, 6)
function atChunks(dates, max = 7) {
  const n = Math.max(1, Math.ceil(dates.length / max)), base = Math.floor(dates.length / n), extra = dates.length % n, out = [];
  for (let i = 0, from = 0; i < n; i++) {
    const len = base + (i < extra ? 1 : 0);
    out.push(dates.slice(from, from + len));
    from += len;
  }
  return out.filter((x) => x.length);
}

const atRangeLabel = (dates) => `${atDM(dates[0])}–${atDM(dates[dates.length - 1])}`;

// the pages the grid shows one at a time: span "half" (the two halves) or "month" (one page); on a phone each is cut into weeks of at
// most 6 days, so the names and every day fit a 375-pixel screen with nothing to scroll sideways (16 days: 6, 5, 5; 31 days: 6, 5 x 5).
// [{ dates, half, week, label }]
const AT_PHONE_DAYS = 6;
function atPages(start, end, span, phone) {
  const bases = span === "month" ? [atDateList(start, end)] : atHalves(start, end), out = [];
  bases.forEach((b, half) => (phone ? atChunks(b, AT_PHONE_DAYS) : [b]).forEach((dates, week) => out.push({ dates, half, week, label: atRangeLabel(dates) })));
  return out;
}
// the page a date is on (the first page when it is on none)
const atPageOf = (pages, date) => Math.max(0, pages.findIndex((g) => g.dates.includes(date)));

// ------------------------------------------------------------------ one cell (pure)
const atDayMap = (p) => { const m = {}; for (const d of p.days || []) m[d.date] = d; return m; };
const AT_SHORT = { approve: "อนุมัติ", half: "½", full_penalty: "หัก", unpaid: "ไม่จ่าย" };

// What a cell shows of one person's date (d = his day, or null: no scans, no review):
//   st    empty (no record) | unpaid (ไม่จ่าย) | need (a flag nobody decided: amber) | tauto (an automatic เด็กรถ day not checked yet:
//         blue, dashed -- ต้องตัดสิน too, owner 29 Nov 2026) | truck (a เด็กรถ day) | norm
//   wait  still waiting (the dot): a flag nobody decided, or an automatic เด็กรถ day this viewer can check
//   l1 l2 l3  in, out ("+1" next day), and the hours -- or the result once decided / what is special about the day
//   tone  the colour of line 3; label: the words a screen reader says
function atCell(p, d, date) {
  const x = atTruckDay(p, date), r = d && d.review ? d.review.decision : "";
  const tAuto = !!d && atTruckEditable(p) && x.state === "auto";
  const flagOpen = !!d && atIsFlag(d) && !d.review;
  const rate = p.truck ? `ร ${atNum(p.truck.rate2)}` : "";
  const c = { date, wait: flagOpen || tAuto, flagOpen, tAuto, minor: !!(flagOpen && d.minor), l1: "", l2: "", l3: "", tone: "" };
  const when = `${atDow(date)} ${atDM(date)}`;
  if (!d) {
    return { ...c, st: "empty", l3: x.on ? rate : "", tone: x.on ? "muted" : "",
      label: `${when}: ${x.on ? "ไม่มีสแกน แต่อยู่ในวันเด็กรถ (ไม่ใช่วันทำงานที่นับ)" : "หยุด / ไม่มีสแกน"}` };
  }
  const sh = d.shifts || [], first = sh[0], last = sh[sh.length - 1];
  if (!sh.length) c.l1 = "เพิ่มเอง";
  else { c.l1 = first.in; c.l2 = last.out ? `${last.out}${last.next_day ? "+1" : ""}` : "—"; }
  const truck = x.on && r !== "unpaid";
  if (r === "unpaid") Object.assign(c, { l3: AT_SHORT.unpaid, tone: "strike" });
  else if (flagOpen) Object.assign(c, { l3: d.flag === "single" ? "ขาเดียว" : `ขาด ${atHM(Math.max(0, p.expected - d.minutes))}`, tone: "warn" });
  else if (r === "half" || r === "full_penalty") Object.assign(c, { l3: AT_SHORT[r], tone: "warn" });
  else if (truck) Object.assign(c, { l3: rate, tone: "truck" });
  else if (r === "approve") Object.assign(c, { l3: AT_SHORT.approve, tone: "ok" });
  else if (d.double) c.l3 = "ควบกะ";
  else c.l3 = sh.some((s) => s.out) ? atHM(d.minutes) : "";
  c.st = r === "unpaid" ? "unpaid" : flagOpen ? "need" : tAuto ? "tauto" : truck ? "truck" : "norm";
  const said = [sh.length ? `เข้า ${c.l1}${last.out ? ` ออก ${last.out}${last.next_day ? " วันถัดไป" : ""}` : " สแกนขาเดียว"}` : "เพิ่มเอง ไม่มีสแกน",
    sh.some((s) => s.out) ? `${atHM(d.minutes)} ชม.` : "",
    flagOpen ? (d.flag === "single" ? "สแกนขาเดียว รอตัดสิน" : `${c.l3} ชม. รอตัดสิน`) : d.review ? (d.review.label || AT_SHORT[r] || "") : "",
    tAuto ? "เด็กรถอัตโนมัติ รอตรวจ" : truck ? `วันเด็กรถ ${atNum(p.truck.rate2)}` : "", d.double ? "ควบกะ" : ""];
  return { ...c, label: `${when}: ${said.filter(Boolean).join(" · ")}` };
}

// a cell the kind filter (atKind) is about: the others are dimmed
function atKindMatch(p, d, date, kind) {
  if (!kind) return true;
  if (kind === "truck") { const x = atTruckDay(p, date); return x.on || !!x.cand; }
  if (!d) return false;
  return kind === "double" ? !!d.double : d.flag === kind;
}

// the person's first waiting date of the month (the pay page's link opens the grid on it), or ""
function atFirstWait(p) {
  const m = atDayMap(p);
  return (p.days || []).map((d) => d.date).sort().find((date) => atCell(p, m[date], date).wait) || "";
}

// ------------------------------------------------------------------ the waiting cells, in the order the panel walks them (pure)
// From the page shown on: its rows top to bottom, each left to right; then the pages after it, then the ones before. rank = [page
// counted from the one shown, row, date] -- a cell just decided is no longer listed, and its rank still says where "next" is.
function atWaitList(rows, pages, from) {
  const out = [], n = pages.length;
  rows.forEach((p, ri) => {
    const m = atDayMap(p);
    pages.forEach((g, pi) => g.dates.forEach((date, di) => {
      if (m[date] && atCell(p, m[date], date).wait) out.push({ eid: p.employee_id, date, rank: [(pi - from + n) % n, ri, di] });
    }));
  });
  return out.sort((a, b) => atCmp(a.rank, b.rank));
}
const atCmp = (a, b) => a[0] - b[0] || a[1] - b[1] || a[2] - b[2];

// where a selection sits in that order (a person picked by his name: just before his first cell of the page shown); null = nowhere
function atRankOf(rows, pages, from, sel) {
  const ri = sel ? rows.findIndex((p) => p.employee_id === sel.eid) : -1;
  if (ri < 0) return null;
  if (!sel.date) return [0, ri, -1];
  const pi = pages.findIndex((g) => g.dates.includes(sel.date));
  if (pi < 0) return null;
  return [(pi - from + pages.length) % pages.length, ri, pages[pi].dates.indexOf(sel.date)];
}

// the next (dir 1) or previous (dir -1) waiting cell from `rank`, round the end; null when nothing waits
function atStep(list, rank, dir) {
  if (!list.length) return null;
  if (!rank) return dir < 0 ? list[list.length - 1] : list[0];
  if (dir > 0) return list.find((x) => atCmp(x.rank, rank) > 0) || list[0];
  for (let i = list.length - 1; i >= 0; i--) if (atCmp(list[i].rank, rank) < 0) return list[i];
  return list[list.length - 1];
}

// the page a visit opens on: the first with a waiting cell, else the latest with any day, else the first
function atDefaultPage(rows, pages) {
  const maps = rows.map((p) => [p, atDayMap(p)]);
  const i = pages.findIndex((g) => maps.some(([p, m]) => g.dates.some((date) => m[date] && atCell(p, m[date], date).wait)));
  if (i >= 0) return i;
  for (let j = pages.length - 1; j >= 0; j--) if (maps.some(([, m]) => pages[j].dates.some((date) => m[date]))) return j;
  return 0;
}

// ------------------------------------------------------------------ the markup (pure: strings, one innerHTML for the whole grid)
const AT_W = { name: 176, day: 58, sum: 112, pname: 80, pday: 43 };          // a phone: 80 + 6 x 43 = 338 of 343 pixels

// "390/344" by a second-rate name (his plant-day rate when the server has it, app/attendance_truck.py annotate)
const atRates = (p) => (p.truck ? (p.rate1 ? `${atNum(p.rate1)}/${atNum(p.truck.rate2)}` : `ร ${atNum(p.truck.rate2)}`) : "");

// the รวม column: the whole month, whatever page is shown
function atSumLines(p) {
  const c = p.counts, t = p.truck;
  const lines = t ? [`โรงงาน ${atNum(t.plant)}`, `เด็กรถ ${atNum(t.truck)}`] : [`${c.days} วัน`, `${atHM(c.minutes)} ชม.`];
  if (p.deduct) lines.push(`หัก ${atMoney(p.deduct)} ฿`);
  return lines;
}

function atCellHtml(p, d, date, opt) {
  const c = atCell(p, d, date), sel = !!(opt.sel && opt.sel.eid === p.employee_id && opt.sel.date === date);
  const cls = `atc s-${c.st}${c.flagOpen && c.tAuto ? " s-tline" : ""}${c.minor ? " s-minor" : ""}${atKindMatch(p, d, date, opt.kind) ? "" : " dim"}${sel ? " sel" : ""}`;
  return `<td><button type="button" class="${cls}" data-d="${date}" aria-label="${atEsc(c.label)}"${sel ? ' aria-current="true"' : ""}>`
    + `<span>${atEsc(c.l1)}</span><span>${atEsc(c.l2)}</span><span class="l3${c.tone ? ` t-${c.tone}` : ""}">${atEsc(c.l3)}</span>`
    + `${c.wait ? '<i class="dot" aria-hidden="true"></i>' : ""}</button></td>`;
}

function atRowHtml(p, dates, opt) {
  const m = atDayMap(p), waits = p.counts.open + atTruckExtra(p), rates = atRates(p);
  const who = !!(opt.sel && opt.sel.eid === p.employee_id && opt.sel.who);
  return `<tr data-e="${atEsc(p.employee_id)}"${waits ? ' class="hasopen"' : ""}><th scope="row" class="atg-name">`
    + `<button type="button" class="atg-who${who ? " sel" : ""}" data-who="1" aria-label="${atEsc(`${p.name} ${p.code}${waits ? ` ค้าง ${waits}` : ""} — ดูข้อมูลของคนนี้`)}"${who ? ' aria-current="true"' : ""}>`
    + `<strong>${atEsc(p.name)}</strong><span class="atg-sub">${atEsc(p.code)}${rates ? ` · ${atEsc(rates)}` : ""}</span>`
    + `${waits ? `<span class="atg-open">ค้าง ${waits}</span>` : ""}</button></th>`
    + dates.map((date) => atCellHtml(p, m[date] || null, date, opt)).join("")
    + (opt.phone ? "" : `<td class="atg-sum">${atSumLines(p).map((x, i) => `<span${i === 2 ? ' class="t-warn"' : ""}>${atEsc(x)}</span>`).join("")}</td>`)
    + "</tr>";
}

// the whole grid: a head row of dates, then the rows grouped by branch and position (as the server sorts them)
function atGridHtml(rows, dates, opt) {
  const w = opt.phone ? { name: AT_W.pname, day: AT_W.pday, sum: 0 } : AT_W;
  const width = w.name + w.day * dates.length + w.sum;
  const head = dates.map((date, i) => {
    const dow = new Date(atUtc(date)).getUTCDay(), dd = date.slice(8, 10);
    const cls = `atg-d${dow === 0 || dow === 6 ? " we" : ""}${date === opt.today ? " today" : ""}`;
    const mon = i === 0 || dd === "01" ? `<small>/${date.slice(5, 7)}</small>` : "";
    return `<th scope="col" class="${cls}" title="${atDMY(date)}"><span>${atDow(date)}</span><b>${+dd}${mon}</b></th>`;
  }).join("");
  const cols = `<colgroup><col style="width:${w.name}px"><col span="${dates.length}" style="width:${w.day}px">${opt.phone ? "" : `<col style="width:${w.sum}px">`}</colgroup>`;
  let body = "", group = null;
  for (let i = 0; i < rows.length; i++) {
    const p = rows[i], g = `${p.branch || "—"} · ${p.position || "—"}`;
    if (g !== group) {
      group = g;
      let n = 0;
      for (let j = i; j < rows.length && `${rows[j].branch || "—"} · ${rows[j].position || "—"}` === g; j++) n++;
      body += `<tr class="atg-grp"><th scope="colgroup" class="atg-name">${atEsc(g)} <span>${n} คน</span></th><td colspan="${dates.length}"></td>${opt.phone ? "" : '<td class="atg-sum"></td>'}</tr>`;
    }
    body += atRowHtml(p, dates, opt);
  }
  return `<table class="atgrid${opt.phone ? " phone" : ""}" style="width:max(${width}px, 100%)">${cols}<thead><tr><th scope="col" class="atg-name">พนักงาน</th>${head}`
    + `${opt.phone ? "" : '<th scope="col" class="atg-sum">รวมทั้งเดือน</th>'}</tr></thead><tbody>${body}</tbody></table>`;
}

// ------------------------------------------------------------------ the page
const atIsPhone = () => typeof window !== "undefined" && !!window.matchMedia && window.matchMedia(AT_PHONE).matches;

function atSpan() {
  if (!at.span) {
    let v = "";
    try { v = localStorage.getItem(AT_SPAN_KEY) || ""; } catch (e) { /* blocked storage: the default */ }
    at.span = v === "month" ? "month" : "half";
  }
  return at.span;
}
function atSetSpan(v) {
  at.span = v;
  try { localStorage.setItem(AT_SPAN_KEY, v); } catch (e) { /* remembered for this visit only */ }
}

// the rows: worked out from the filters once, then fixed until a filter changes (a person whose last day was just decided stays)
function atGridRows() {
  if (!at.rowIds) at.rowIds = atVisiblePeople().map((p) => p.employee_id);
  const by = new Map(at.data.people.map((p) => [p.employee_id, p]));
  return at.rowIds.map((id) => by.get(id)).filter(Boolean);
}

const atCurPages = () => atPages(at.data.start, at.data.end, atSpan(), atIsPhone());
// the page shown: the one with the anchor date; a visit with no anchor opens on atDefaultPage
function atCurPage(pages, rows) {
  if (!at.anchor || !pages.some((g) => g.dates.includes(at.anchor))) at.anchor = pages[atDefaultPage(rows, pages)].dates[0];
  return atPageOf(pages, at.anchor);
}

function atTodayIso() {
  const d = new Date();
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
}

function atRenderGrid() {
  const box = $("atGrid"), rows = atGridRows(), pages = atCurPages(), pi = atCurPage(pages, rows), page = pages[pi];
  const solo = at.only ? at.data.people.find((p) => p.employee_id === at.only) : null;
  fill($("atCount"), `พบ ${rows.length} คน`);
  if (solo) $("atCount").append(` · แสดงเฉพาะ ${solo.name} `, el("a", { href: `#attendance/${at.data.month}`, text: "แสดงทุกคน" }));
  atRenderTools(pages, pi, rows);
  if (!rows.length) {
    const t = at.data.people.length ? ($("atShow").value === "open" ? "ไม่มีวันที่ค้างตัดสิน — เลือก “ทุกคนที่มีเวลาทำงาน” เพื่อดูทั้งหมด" : "ไม่มีรายการที่ตรงกับตัวกรอง")
      : "ยังไม่มีข้อมูลของงวดนี้ — กด “+ อัปโหลดไฟล์จากเครื่องสแกน”";
    box.replaceChildren(el("p", { class: "muted empty", text: t }));
    atRenderPanel();
    return;
  }
  const old = box.querySelector(".atgridwrap"), keep = old ? { top: old.scrollTop, left: old.scrollLeft, page: old.dataset.page } : null;
  const opt = { kind: $("atKind").value, sel: at.sel, phone: atIsPhone(), today: atTodayIso() };
  box.innerHTML = `<div class="atgridwrap" data-page="${atEsc(page.label)}">${atGridHtml(rows, page.dates, opt)}</div>`;
  const wrap = box.firstElementChild;
  if (keep) { wrap.scrollTop = keep.top; if (keep.page === page.label) wrap.scrollLeft = keep.left; }
  atRenderPanel();
}

// one person's row drawn again after an answer about him (the rest of the grid stays as it is)
function atGridRow(p) {
  const tr = [...$("atGrid").querySelectorAll("tr[data-e]")].find((r) => r.dataset.e === p.employee_id);
  if (!tr) return;
  if (!at.data.people.includes(p)) { tr.remove(); return; }          // his only day, added by hand, taken back
  const pages = atCurPages(), page = pages[atCurPage(pages, atGridRows())];
  const a = document.activeElement, focusD = a && tr.contains(a) ? a.dataset.d || (a.dataset.who ? "who" : "") : "";
  const t = document.createElement("tbody");
  t.innerHTML = atRowHtml(p, page.dates, { kind: $("atKind").value, sel: at.sel, phone: atIsPhone() });
  const row = t.firstElementChild;
  tr.replaceWith(row);
  if (focusD) { const n = row.querySelector(focusD === "who" ? "[data-who]" : `[data-d="${focusD}"]`); if (n) n.focus({ preventScroll: true }); }
}

// the bar over the grid: ‹ the halves › and ทั้งเดือน (a phone: ‹ › go a week), how many wait in each half, and the legend
function atRenderTools(pages, pi, rows) {
  const span = atSpan(), phone = atIsPhone(), cur = pages[pi];
  const halves = atHalves(at.data.start, at.data.end), waits = halves.map(() => 0);
  for (const x of atWaitList(rows, halves.map((dates) => ({ dates })), 0)) waits[x.rank[0]] += 1;
  // the bar is drawn anew by each of its buttons: the keyboard focus comes back to the same button (k)
  const go = (k, fn) => () => { fn(); atRenderGrid(); const n = $("atGridTools").querySelector(`[data-k="${k}"]`); if (n && !n.disabled) n.focus(); };
  const turn = (n) => go(n < 0 ? "prev" : "next", () => { at.anchor = pages[pi + n].dates[0]; });
  const half = (i) => go(`half${i}`, () => { if (span !== "half") atSetSpan("half"); at.anchor = halves[i][0]; });
  const unit = phone ? "สัปดาห์" : "ครึ่งเดือน";
  const prev = el("button", { class: "btn small", type: "button", "data-k": "prev", "aria-label": `${unit}ก่อนหน้า`, disabled: pi === 0, onclick: turn(-1), text: "‹" });
  const next = el("button", { class: "btn small", type: "button", "data-k": "next", "aria-label": `${unit}ถัดไป`, disabled: pi >= pages.length - 1, onclick: turn(1), text: "›" });
  const halfBtns = halves.map((h, i) => {
    const on = span === "half" && cur.half === i;
    return el("button", { class: `btn small${on ? " primary" : ""}`, type: "button", "data-k": `half${i}`, "aria-pressed": String(on), onclick: half(i) },
      atRangeLabel(h), waits[i] ? el("span", { class: "atseg-n", text: ` · ค้าง ${waits[i]}` }) : null);
  });
  const month = el("button", { class: `btn small${span === "month" ? " primary" : ""}`, type: "button", "data-k": "month", "aria-pressed": String(span === "month"),
    onclick: go("month", () => atSetSpan(span === "month" ? "half" : "month")), text: "ทั้งเดือน" });
  $("atGridTools").replaceChildren(el("div", { class: "atgtools" },
    // desktop: ‹ 26/10–10/11 | 11/11–25/11 › ทั้งเดือน -- a phone: the halves, then ‹ the week shown ›
    phone ? el("div", { class: "atseg", role: "group", "aria-label": "ครึ่งเดือนที่แสดง" }, ...halfBtns, month) : el("div", { class: "atseg", role: "group", "aria-label": "ช่วงวันที่ที่แสดง" }, prev, ...halfBtns, next),
    phone ? el("div", { class: "atseg", role: "group", "aria-label": "สัปดาห์ที่แสดง" }, prev, el("span", { class: "small atweek", text: `แสดง ${cur.label}` }), next) : month,
    atLegend()));
}

function atLegend() {
  const item = (cls, text) => el("span", { class: "atlg" }, el("i", { class: `atlg-sw ${cls}`, "aria-hidden": "true" }), text);
  return el("div", { class: "atlegend" },
    item("s-need", "ต้องตัดสิน"), item("s-tauto", "เด็กรถอัตโนมัติ รอตรวจ"), item("s-truck", "วันเด็กรถ"), item("s-empty", "หยุด / ไม่มีสแกน / ไม่จ่าย"),
    el("span", { class: "atlg" }, el("i", { class: "atlg-dot", "aria-hidden": "true" }), "ยังรออยู่"),
    el("span", { class: "atlg muted", text: "½ ครึ่งวัน · หัก = เต็ม + ใบเตือน + หักเงิน · +1 ออกวันถัดไป" }));
}

// ------------------------------------------------------------------ the panel: the cell (or person) picked
function atWaitAt(p, date) {
  if (!p || !date) return false;
  const d = (p.days || []).find((x) => x.date === date);
  return !!d && atCell(p, d, date).wait;
}

function atRenderPanel() {
  const box = $("atPanel");
  if (at.view === "list" || !at.data) { box.hidden = true; return; }
  const s = at.sel, p = s ? at.data.people.find((x) => x.employee_id === s.eid) : null;
  if (s && !p) at.sel = null;
  const rows = atGridRows(), pages = atCurPages(), waits = atWaitList(rows, pages, atCurPage(pages, rows)).length;
  box.hidden = !at.sel && !rows.length;                    // nobody in the grid: nothing to say under it
  if (box.hidden) { atFitGrid(); return; }
  if (!at.sel) {
    box.className = "card atpanel idle";
    box.replaceChildren(el("div", { class: "atp-idle" },
      el("span", { class: "small", text: waits ? `กดช่องในตารางเพื่อดูและตัดสิน · ค้าง ${waits} ช่อง` : "ไม่มีช่องที่ค้างตัดสินในรายชื่อนี้ — กดช่องใดก็ได้เพื่อดูรายละเอียด" }),
      waits ? el("button", { class: "btn small primary", type: "button", onclick: () => atGo(1), text: "ไปช่องแรกที่ค้าง ›" }) : null));
  } else {
    box.className = "card atpanel";
    box.replaceChildren(...(at.sel.date ? atDayPanel(p, at.sel.date) : atWhoPanel(p)), atPanelNav(waits));
  }
  atFitGrid();
}

function atPanelHead(p, title, sub) {
  return el("div", { class: "atp-head" },
    el("h3", { id: "atPanelTitle", tabindex: "-1" }, title, el("span", { class: "muted small atp-sub", text: sub })),
    el("button", { class: "btn small", type: "button", onclick: atClosePanel, text: "ปิด" }));
}

function atDayPanel(p, date) {
  const d = p.days.find((x) => x.date === date) || null, x = atTruckDay(p, date);
  const who = el("button", { class: "atp-who", type: "button", title: "ดูข้อมูลของคนนี้", onclick: () => atSelect(p.employee_id, null, { focus: true }), text: p.name });
  const head = atPanelHead(p, el("span", {}, `${atDow(date)} ${atDMY(date)} · `, who), ` ${p.code} · ${p.position || "—"} · ${p.branch || "—"}${p.truck ? ` · ${atRates(p)}` : ""}`);
  if (!d) {                                        // no scans, no review: a day off -- or a day he worked and forgot to scan
    const fake = { date, flag: "manual", shifts: [], review: null };
    return [head, el("p", { class: "atp-facts muted", text: "ไม่มีสแกนวันนี้ (หยุด หรือไม่ได้สแกน)" }),
      p.truck && x.on ? atTruckChip(p, fake) : null,
      el("div", { class: "atp-row" }, el("span", { class: "small", text: "ทำงานแต่ไม่มีสแกน:" }),
        el("button", { class: "btn small", type: "button", onclick: () => atAddManual(p, date, "approve"), text: "เพิ่ม เต็มวัน" }),
        el("button", { class: "btn small", type: "button", onclick: () => atAddManual(p, date, "half"), text: "เพิ่ม ครึ่งวัน" })),
      p.truck ? atTruckControls(p, fake) : null].filter(Boolean);
  }
  const hours = d.shifts.some((s) => s.out) ? `${atHM(d.minutes)} ชม.${p.fixed ? ` (กะ ${atHM(p.expected)} ชม.)` : ""}` : "";
  const facts = el("div", { class: "atp-facts" }, el("strong", { text: atTimesText(d) }), hours ? el("span", { text: hours }) : null,
    atDayStatus(p, d), d.double ? el("span", { class: "badge", title: "ทำ 2 กะในวันเดียว หรือกะเดียวยาวเกิน 1.5 เท่า", text: "ควบกะ" }) : null,
    d.ot_minutes ? el("span", { class: "badge ok", text: `OT ${atHM(d.ot_minutes)}` }) : null,
    d.suggest && !d.review ? el("span", { class: "badge warn", text: "ข้อเสนอ: ครึ่งวัน" }) : null);
  const note = d.review && d.review.note ? el("p", { class: "muted small atp-note", text: `หมายเหตุ: ${d.review.note}` }) : null;
  const decide = d.flag === "ok" ? el("p", { class: "muted small", text: "วันปกติ — ไม่ต้องตัดสิน" }) : el("div", { class: "atp-row" }, atControls(p, d));
  const truck = p.truck ? atTruckControls(p, d) : null;
  return [head, facts, p.truck ? atTruckChip(p, d) : null, note, decide, truck ? el("div", { class: "atp-row" }, truck) : null].filter(Boolean);
}

function atWhoPanel(p) {
  const openDays = p.days.filter((d) => atIsFlag(d) && !d.review);
  const head = atPanelHead(p, el("span", { text: p.name }), ` ${p.code} · ${p.position || "—"} · ${p.branch || "—"}${p.truck ? ` · ${atRates(p)}` : ""}`);
  const list = el("button", { class: "btn small", type: "button", onclick: () => { at.view = "list"; at.open.add(p.employee_id); renderAttendance(); atScrollCard(p.employee_id); },
    text: "ดูแบบรายการของคนนี้" });
  return [head, el("div", { class: "atp-facts" }, atChips(p)), el("p", { class: "muted small atp-note", text: atShiftText(p) }), p.truck ? atTruckHead(p) : null,
    el("div", { class: "atp-row" }, openDays.length ? el("button", { class: "btn small primary", type: "button", onclick: () => atApproveRest(p, openDays),
      text: `อนุมัติที่ค้างทั้งหมดของคนนี้ (${openDays.length})` }) : null, list),
    el("div", { class: "atp-row" }, atManualForm(p))].filter(Boolean);
}

function atPanelNav(waits) {
  return el("div", { class: "atp-nav" },
    el("button", { class: "btn small", type: "button", disabled: !waits, onclick: () => atGo(-1), text: "‹ ก่อนหน้า" }),
    el("span", { class: waits ? "small warn-text" : "small muted", text: waits ? `ค้าง ${waits} ช่อง` : "ครบแล้ว — ไม่มีช่องที่ค้าง" }),
    el("button", { class: "btn small", type: "button", disabled: !waits, onclick: () => atGo(1), text: "ถัดไป ›" }));
}

function atScrollCard(eid) {
  const card = [...document.querySelectorAll("#atList .atcard")].find((c) => c.dataset.emp === eid);
  if (card) card.scrollIntoView({ block: "start" });
}

// the grid keeps out from under the panel: its own height is what the window has left (desktop: the panel is sticky at the bottom;
// a phone: the panel is a sheet over the page)
function atFitGrid() {
  const wrap = $("atGrid").querySelector(".atgridwrap"), panel = $("atPanel"), h = panel.hidden ? 0 : panel.offsetHeight;
  $("attendanceView").style.paddingBottom = atIsPhone() && h ? `${h + 12}px` : "";
  if (wrap) wrap.style.maxHeight = `max(300px, calc(100vh - var(--topbar-h) - ${h + 28}px))`;
}

// ------------------------------------------------------------------ picking, moving, closing
function atSelBtn() {
  const s = at.sel;
  if (!s) return null;
  const tr = [...$("atGrid").querySelectorAll("tr[data-e]")].find((r) => r.dataset.e === s.eid);
  return tr ? tr.querySelector(s.date ? `button[data-d="${s.date}"]` : "button[data-who]") : null;
}

function atMarkSel() {
  for (const n of $("atGrid").querySelectorAll(".sel")) { n.classList.remove("sel"); n.removeAttribute("aria-current"); }
  const b = atSelBtn();
  if (b) { b.classList.add("sel"); b.setAttribute("aria-current", "true"); }
}

// the picked cell in view inside the grid (clear of the sticky names, dates and รวม)
function atRevealSel() {
  const b = atSelBtn(), wrap = b && b.closest(".atgridwrap");
  if (!wrap) return;
  const cell = b.parentElement, head = wrap.querySelector("thead").offsetHeight + 28, name = wrap.querySelector("thead .atg-name").offsetWidth;
  const sum = wrap.querySelector("thead .atg-sum"), right = sum ? sum.offsetWidth : 0;
  if (cell.offsetTop - head < wrap.scrollTop) wrap.scrollTop = Math.max(0, cell.offsetTop - head);
  else if (cell.offsetTop + cell.offsetHeight > wrap.scrollTop + wrap.clientHeight) wrap.scrollTop = cell.offsetTop + cell.offsetHeight - wrap.clientHeight + 4;
  if (b.dataset.d) {
    if (cell.offsetLeft - name < wrap.scrollLeft) wrap.scrollLeft = Math.max(0, cell.offsetLeft - name);
    else if (cell.offsetLeft + cell.offsetWidth > wrap.scrollLeft + wrap.clientWidth - right) wrap.scrollLeft = cell.offsetLeft + cell.offsetWidth - wrap.clientWidth + right;
  }
  // and the page: the cell clear of the panel at the bottom and of the top bar (the grid's own height leaves room for both)
  const r = cell.getBoundingClientRect(), panel = $("atPanel"), bottom = panel.hidden ? window.innerHeight : panel.getBoundingClientRect().top;
  const top = (parseFloat(getComputedStyle(document.documentElement).getPropertyValue("--topbar-h")) || 58) + 8;
  if (r.bottom > bottom - 8) window.scrollBy({ top: Math.min(r.bottom - bottom + 16, r.top - top) });
  else if (r.top < top) window.scrollBy({ top: r.top - top });
}

// pick a cell (date) or a person (no date): the panel shows it; a date on another page turns the page to it
function atSelect(eid, date, opt = {}) {
  at.sel = date ? { eid, date } : { eid, who: true };
  const pages = atCurPages();
  if (date && !pages[atCurPage(pages, atGridRows())].dates.includes(date)) { at.anchor = date; atRenderGrid(); }
  else { atMarkSel(); atRenderPanel(); }
  atRevealSel();
  if (opt.focus) { const t = $("atPanelTitle"); if (t) t.focus({ preventScroll: true }); }
}

// ‹ ก่อนหน้า / ถัดไป ›: the waiting cells in order, round the end (atWaitList)
function atGo(dir) {
  const rows = atGridRows(), pages = atCurPages(), from = atCurPage(pages, rows);
  const next = atStep(atWaitList(rows, pages, from), atRankOf(rows, pages, from, at.sel), dir);
  if (next) atSelect(next.eid, next.date, { focus: true });
  else atRenderPanel();
}

function atClosePanel() {
  const b = atSelBtn();
  at.sel = null;
  atMarkSel();
  atRenderPanel();
  if (b) b.focus({ preventScroll: true });
}

// after an answer about p: the shown view drawn again (the grid: his row, the counts and the panel -- not the whole grid)
function atRedraw(p) {
  if (at.view === "list") return renderAttendance();
  atRenderTop();
  if (p) atGridRow(p);
  const rows = atGridRows(), pages = atCurPages();
  atRenderTools(pages, atCurPage(pages, rows), rows);
  atRenderPanel();
}

// after a decision or a switch about p's `date`: counted again; in the grid, a cell that was waiting and is done now hands the panel
// to the next waiting cell (owner, 29 Nov 2026: no shortcuts to learn -- it moves by itself)
function atAfter(p, date, was) {
  atTally();
  const s = at.sel;
  if (at.view !== "list" && was && s && s.date === date && s.eid === p.employee_id && !atWaitAt(p, date)) {
    atRedraw(p);
    atGo(1);
    return;
  }
  atRedraw(p);
}

function atSetView(v) {
  at.view = v;
  if (at.data) renderAttendance();
}

// once, from initAttendance: one click handler for every cell (no listener per cell), the view switch, the phone width
function atInitGrid() {
  $("atGrid").addEventListener("click", (e) => {
    const b = e.target.closest("button"), tr = b && b.closest("tr[data-e]");
    if (!tr) return;
    if (b.dataset.d) atSelect(tr.dataset.e, b.dataset.d, { focus: true });
    else if (b.dataset.who) atSelect(tr.dataset.e, null, { focus: true });
  });
  $("atPanel").addEventListener("keydown", (e) => { if (e.key === "Escape" && at.sel) atClosePanel(); });
  $("atViewGrid").addEventListener("click", () => atSetView("grid"));
  $("atViewList").addEventListener("click", () => atSetView("list"));
  if (window.matchMedia) {
    const mq = window.matchMedia(AT_PHONE), redraw = () => { if (at.data && at.view !== "list" && !$("attendanceView").hidden) atRenderGrid(); };
    if (mq.addEventListener) mq.addEventListener("change", redraw); else if (mq.addListener) mq.addListener(redraw);
  }
}
