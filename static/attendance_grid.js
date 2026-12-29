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
const AT_SHORT = { approve: "อนุมัติ", half: "½", full_penalty: "หัก", unpaid: "ไม่จ่าย", double: "ควบกะ ×2" };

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
  const c = { date, wait: flagOpen || tAuto, flagOpen, tAuto, minor: !!(flagOpen && d.minor), l1: "", l2: "", l3: "", l3s: "", tone: "" };
  const when = `${atDow(date)} ${atDM(date)}`;
  // the LINE check (owner, 3 Dec 2026): the shift alone, no times -- "LINE: ดึก"; ยืนยันไม่ได้ shows nothing (neutral)
  const ln = d ? d.line : ((p.line || {}).days || []).find((y) => y.date === date && !y.scans);
  if (ln && ln.status !== "unknown") Object.assign(c, { ln: `LINE: ${ln.shift || "—"}`, lnTone: ln.status === "mismatch" ? "warn" : "muted" });
  // his posts ran on into a second shift the scans do not show and nobody has decided it (atSecondOpen): "LINE: 2 กะ?"
  if (d && atSecondOpen(d)) Object.assign(c, { ln: "LINE: 2 กะ?", lnTone: "warn" });
  const lnSaid = [ln ? (ln.status === "unknown" ? "LINE ยืนยันไม่ได้" : `LINE กะ${ln.shift || ""}${ln.status === "mismatch" ? ` ไม่ตรง: ${ln.text}` : " ตรงกัน"}`) : "",
    d && atLineSecond(d) ? atSecondText(d) : ""].filter(Boolean).join(" · ");
  // the ใบลงเวลา's word on the day (owner, 7 Dec 2026): a line of its own, never the cell's state -- the scans are primary
  const sl = atSlipOf(p, d, date), slLine = atSlipLine(sl);
  if (slLine) Object.assign(c, { sl: slLine, slTone: sl.status === "differ" ? "warn" : "muted" });
  const slSaid = slLine ? `ใบลงเวลา: ${sl.why || sl.text || slLine}` : "";
  if (!d) {
    return { ...c, st: "empty", l3: x.on ? rate : "", tone: x.on ? "muted" : "",
      label: `${when}: ${x.on ? "ไม่มีสแกน แต่อยู่ในวันเด็กรถ (ไม่ใช่วันทำงานที่นับ)" : "หยุด / ไม่มีสแกน"}${lnSaid ? ` · ${lnSaid}` : ""}${slSaid ? ` · ${slSaid}` : ""}` };
  }
  const sh = d.shifts || [], first = sh[0], last = sh[sh.length - 1];
  if (!sh.length && d.flag === "noscan") { c.l1 = "—"; c.l2 = "—"; }      // the slip says he came: no scan at all
  else if (!sh.length) c.l1 = "เพิ่มเอง";
  else if (sh.length > 1) {
    // every scan of the day, not only the first in and the last out (owner, 29 Nov 2026: "timetable only showed one scan which made it
    // difficult to see, you should show all the scans that day" -- SB-FR008 14/11: 00:01 06:49 · 16:22)
    const times = sh.flatMap((s) => [s.exit ? atExitText(s) : s.in, s.out ? `${s.out}${s.next_day ? "+1" : ""}` : null]).filter(Boolean);
    c.l1 = times.slice(0, 2).join(" ");
    c.l2 = times.slice(2).join(" ") || "—";
    c.multi = true;
  } else if (first.exit) { c.l1 = "—"; c.l2 = atExitText(first); }     // only the exit was scanned: it sits on the OUT line, like every other day's
  else { c.l1 = first.in; c.l2 = last.out ? `${last.out}${last.next_day ? "+1" : ""}` : "—"; }
  const truck = x.on && r !== "unpaid";
  if (r === "unpaid") Object.assign(c, { l3: AT_SHORT.unpaid, tone: "strike" });
  else if (flagOpen && d.flag === "single") Object.assign(c, { l3: "ขาเดียว", tone: "warn" });
  else if (flagOpen && d.flag === "twice") Object.assign(c, { l3: "2 กะ?", tone: "warn" });      // a driver's two shifts: ควบกะ or one day
  // a short day: "ขาด 3:11", or "−3:11" where a column is too narrow for the words (a phone, a laptop with the menu open: atNarrow)
  else if (flagOpen && d.flag === "noscan") Object.assign(c, { l3: "ไม่มีสแกน", tone: "warn" });
  else if (flagOpen) { const gap = atHM(Math.max(0, atNeed(p, d) - d.minutes)); Object.assign(c, { l3: `ขาด ${gap}`, l3s: `−${gap}`, tone: "warn" }); }
  else if (r === "half" || r === "full_penalty") Object.assign(c, { l3: AT_SHORT[r], tone: "warn" });
  else if (truck) Object.assign(c, { l3: rate, tone: "truck" });
  else if (r === "approve") Object.assign(c, { l3: AT_SHORT.approve, tone: "ok" });
  else if (r === "double") Object.assign(c, { l3: AT_SHORT.double, tone: "ok" });
  else if (atDouble(d)) c.l3 = "ควบกะ";
  else if (atAskTwo(d)) c.l3 = "2 กะ?";                       // one day in pay until he presses ควบกะ
  else c.l3 = sh.some((s) => s.out) ? atHM(d.minutes) : "";
  c.st = r === "unpaid" ? "unpaid" : flagOpen ? "need" : tAuto ? "tauto" : truck ? "truck" : "norm";
  const said = [!sh.length ? (d.flag === "noscan" ? "ไม่มีสแกน" : "เพิ่มเอง ไม่มีสแกน")
    : sh.length === 1 && first.exit ? `ไม่มีสแกนเข้า ออก ${first.in}${first.exit_next ? " วันถัดไป" : ""} สแกนขาเดียว`
      : `เข้า ${c.l1}${last.out ? ` ออก ${last.out}${last.next_day ? " วันถัดไป" : ""}` : " สแกนขาเดียว"}`,
    sh.some((s) => s.out) ? `${atHM(d.minutes)} ชม.` : "",
    flagOpen ? (d.flag === "single" ? "สแกนขาเดียว รอตัดสิน" : d.flag === "noscan" ? "ใบลงเวลาว่ามา ไม่มีสแกน รอตัดสิน" : d.flag === "twice" ? "2 กะในวันเดียว รอตัดสิน" : `${c.l3} ชม. รอตัดสิน`) : d.review ? (d.review.label || AT_SHORT[r] || "") : "",
    tAuto ? "เด็กรถอัตโนมัติ รอตรวจ" : truck ? `วันเด็กรถ ${atNum(p.truck.rate2)}` : "", atDouble(d) ? "ควบกะ" : atAskTwo(d) ? "อาจทำ 2 กะ นับ 1 วัน" : "", lnSaid, slSaid];
  return { ...c, label: `${when}: ${said.filter(Boolean).join(" · ")}` };
}

// ------------------------------------------------------------------ ใบลงเวลา on a cell (pure; app/timeslip_check.py, owner 7 Dec 2026)
// a scan alone that closes its day's shift (no IN scanned): the time, "+1" when it was made the morning after (a night crew's 08:25)
const atExitText = (s) => `${s.in}${s.exit_next ? "+1" : ""}`;

// d.slip on a timetable day; a day only the slip has (no scans) is one of p.slip.extra -- never one of p.days
const atSlipOf = (p, d, date) => (d && d.slip) || ((p.slip || {}).extra || []).find((x) => x.date === date) || null;
const AT_SLIP_WORDS = { unsure: "อ่านไม่ชัด", pending: "ยังไม่ตรวจ", held: "รอเสมียน" };

// the cell's "ใบ:" line: nothing where the slip agrees; what it says otherwise, short
function atSlipLine(s) {
  if (!s || s.status === "match") return "";
  if (s.kind === "read") return s.cell ? `ใบ: ${s.cell}` : "";      // read along the checked slip (app/slip_table.py): what the slip claims, short
  if (AT_SLIP_WORDS[s.status]) return `ใบ: ${AT_SLIP_WORDS[s.status]}`;
  if (s.kind === "add") return s.rec ? `ใบ: ${s.rec.label.replace(/^เพิ่ม /, "")}?` : "ใบ: ทำงาน?";
  if (s.kind === "single") return "ใบ: มีเวลา";                 // a forgotten scan: today's rule; the slip's times are context (day panel)
  const label = ["away_scanned", "short_remark"].includes(s.kind) ? (s.facts || {}).remark_label : "";     // ลาป่วย, not the words in full
  const t = label || String(s.text || "").replace(/^ใบ(เขียน)?\s*/, "") || "ดู";
  // cut short, never leaving a Thai vowel / tone mark hanging off the end
  return `ใบ: ${t.length > 10 ? `${t.slice(0, 9).replace(/[ัิ-ฺ็-๎]+$/, "")}…` : t}`;
}

// a cell the kind filter (atKind) is about: the others are dimmed
function atKindMatch(p, d, date, kind) {
  if (!kind) return true;
  if (kind === "truck") { const x = atTruckDay(p, date); return x.on || !!x.cand; }
  if (!d) return false;
  return kind === "double" ? atTwo(d) : d.flag === kind;
}

// the person's first waiting date of the month (the pay page's link opens the grid on it), or ""
function atFirstWait(p) {
  const m = atDayMap(p);
  return (p.days || []).map((d) => d.date).sort().find((date) => atCell(p, m[date], date).wait) || "";
}

// ------------------------------------------------------------------ the waiting cells, in the order the panel walks them (pure)
// From the page shown on: its rows top to bottom, each left to right; then the pages after it, then the ones before. rank = [page
// counted from the one shown, row, date] -- a cell just decided is no longer listed, and its rank still says where "next" is.
// With a ประเภทธง chosen (kind), only the cells of that kind -- the bright ones; the dimmed cells are not walked to nor counted (review,
// 29 Nov 2026: "สแกนขาเดียว" chosen, approving one moved the panel to a faded ขาด cell).
const atWaitsAt = (p, d, date, kind) => !!d && atCell(p, d, date).wait && atKindMatch(p, d, date, kind);
function atWaitList(rows, pages, from, kind = "") {
  const out = [], n = pages.length;
  rows.forEach((p, ri) => {
    const m = atDayMap(p);
    pages.forEach((g, pi) => g.dates.forEach((date, di) => {
      if (atWaitsAt(p, m[date], date, kind)) out.push({ eid: p.employee_id, date, rank: [(pi - from + n) % n, ri, di] });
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
function atDefaultPage(rows, pages, kind = "") {
  const maps = rows.map((p) => [p, atDayMap(p)]);
  const i = pages.findIndex((g) => maps.some(([p, m]) => g.dates.some((date) => atWaitsAt(p, m[date], date, kind))));
  if (i >= 0) return i;
  for (let j = pages.length - 1; j >= 0; j--) if (maps.some(([, m]) => pages[j].dates.some((date) => m[date]))) return j;
  return 0;
}

// ------------------------------------------------------------------ sizes, the wheel, the arrows (pure)
// The name and รวม columns are fixed; the days share what is left, never under `day` pixels (review, 29 Nov 2026: with the menu open a
// 1366 / 1440 laptop has about 1,050 / 1,120 pixels -- 1,034 / 1,108 once the rows scroll -- and fixed 58-pixel days pushed the last
// days under รวม): 156 + 16 x 48 + 96 = 1,020. A phone: the names and at most 6 days of at least 40 pixels -- 76 + 6 x 40 = 316,
// inside a 360-pixel screen's 334.
const AT_W = { name: 156, day: 48, sum: 96, pname: 76, pday: 40 };
const AT_FULL_DAY = 54;                    // a day column this wide shows "ขาด 3:11"; narrower, "−3:11"
// whether the day columns are too narrow for the words, from the room the grid has (pixels inside its frame) and the days shown
function atNarrow(avail, n, phone) {
  if (phone) return true;
  const room = Math.max(avail, AT_W.name + AT_W.sum + AT_W.day * n) - AT_W.name - AT_W.sum;
  return room / Math.max(1, n) < AT_FULL_DAY;
}

// the room kept for the panel under the grid: what it needs now, and while it shows days, never less than it has needed (stepping from
// cell to cell does not make the grid jump up and down; review, 29 Nov 2026) -- idle or hidden, what it needs now
const atReserve = (prev, h, idle) => (idle ? h : Math.max(prev || 0, h));

// The mouse wheel over the grid, down: the page goes first, until the grid's top reaches the top bar, and only then the rows inside it --
// so the grid comes fully into view above the panel instead of its rows scrolling away under it (review, 29 Nov 2026). gap: how far
// the grid's top is below the top bar; room: how far the page can still go down. { page, grid } pixels, or null: the browser's own.
function atWheelSplit(dy, gap, room) {
  if (!(dy > 0) || gap <= 1 || room <= 1) return null;
  const page = Math.min(dy, gap, room);
  return { page, grid: dy - page };
}

// the arrow keys between the cells (an extra: Tab and Enter work as well) -- ci -1 is the name; [row, column] or null at an edge
function atArrow(key, ri, ci, nRows, nCols) {
  if (key === "ArrowLeft") return ci >= 0 ? [ri, ci - 1] : null;
  if (key === "ArrowRight") return ci < nCols - 1 ? [ri, ci + 1] : null;
  if (key === "ArrowUp") return ri > 0 ? [ri - 1, ci] : null;
  if (key === "ArrowDown") return ri < nRows - 1 ? [ri + 1, ci] : null;
  return null;
}

// ------------------------------------------------------------------ the markup (pure: strings, one innerHTML for the whole grid)

// "390/344" by a second-rate name (his plant-day rate when the server has it, app/attendance_truck.py annotate)
const atRates = (p) => (p.truck ? (p.rate1 ? `${atNum(p.rate1)}/${atNum(p.truck.rate2)}` : `ร ${atNum(p.truck.rate2)}`) : "");

// the รวม column: the whole month, whatever page is shown
function atSumLines(p) {
  const c = p.counts, t = p.truck;
  const lines = t ? [`โรงงาน ${atNum(t.plant)}`, `เด็กรถ ${atNum(t.truck)}`] : [atDaysText(p), `${atHM(c.minutes)} ชม.`];        // "21 วัน (ควบกะ 2)": the ควบกะ days counted twice
  if (p.deduct) lines.push(`หัก ${atMoney(p.deduct)} ฿`);
  return lines;
}

// one line of the รวม column; "21 วัน (ควบกะ 2)" breaks before its bracket where the column is narrow, never inside a part and never cut off
function atSumHtml(x) {
  const m = /^(.+ วัน) (\(.+\))$/.exec(x);
  if (m) return `<span class="atg-days"><b>${atEsc(m[1])}</b> <b>${atEsc(m[2])}</b></span>`;
  return `<span${x.startsWith("หัก ") ? ' class="t-warn"' : ""}>${atEsc(x)}</span>`;
}

function atCellHtml(p, d, date, opt) {
  const c = atCell(p, d, date), sel = !!(opt.sel && opt.sel.eid === p.employee_id && opt.sel.date === date);
  const cls = `atc s-${c.st}${c.multi ? " multi" : ""}${c.ln ? " has-ln" : ""}${c.sl ? " has-sl" : ""}${c.flagOpen && c.tAuto ? " s-tline" : ""}${c.minor ? " s-minor" : ""}${atKindMatch(p, d, date, opt.kind) ? "" : " dim"}${sel ? " sel" : ""}`;
  const l3 = c.l3s && (opt.narrow || c.l3.length > 8) ? c.l3s : c.l3;                  // "ขาด 10:41" never fits: "−10:41"
  const l2 = atEsc(c.l2).replace(/\+1/g, '<small class="nx">+1</small>');
  return `<td><button type="button" class="${cls}" data-d="${date}" aria-label="${atEsc(c.label)}"${sel ? ' aria-current="true"' : ""}>`
    + `<span>${atEsc(c.l1).replace(/\+1/g, '<small class="nx">+1</small>')}</span><span>${l2}</span><span class="l3${c.tone ? ` t-${c.tone}` : ""}">${atEsc(l3)}</span>`
    + `${c.ln ? `<span class="ln t-${c.lnTone}">${atEsc(c.ln)}</span>` : ""}`
    + `${c.sl ? `<span class="sl t-${c.slTone}">${atEsc(c.sl)}</span>` : ""}`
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
    + (opt.phone ? "" : `<td class="atg-sum">${atSumLines(p).map(atSumHtml).join("")}</td>`)
    + "</tr>";
}

// the whole grid: a head row of dates, then the rows grouped by branch and position (as the server sorts them); opt.oneBranch: the page
// shows one branch (its switch says which), so a group is named by its position alone
function atGridHtml(rows, dates, opt) {
  const label = (g) => (opt.oneBranch ? g.slice(g.indexOf(" · ") + 3) : g);
  const w = opt.phone ? { name: AT_W.pname, day: AT_W.pday, sum: 0 } : AT_W;
  const width = w.name + w.day * dates.length + w.sum;
  const head = dates.map((date, i) => {
    const dow = new Date(atUtc(date)).getUTCDay(), dd = date.slice(8, 10);
    const cls = `atg-d${dow === 0 || dow === 6 ? " we" : ""}${date === opt.today ? " today" : ""}`;
    const mon = i === 0 || dd === "01" ? `<small>/${date.slice(5, 7)}</small>` : "";
    return `<th scope="col" class="${cls}" title="${atDMY(date)}"><span>${atDow(date)}</span><b>${+dd}${mon}</b></th>`;
  }).join("");
  // the days have no width of their own: they share what the name and รวม leave (the table is never narrower than `width`)
  const cols = `<colgroup><col style="width:${w.name}px"><col span="${dates.length}">${opt.phone ? "" : `<col style="width:${w.sum}px">`}</colgroup>`;
  let body = "", group = null;
  for (let i = 0; i < rows.length; i++) {
    const p = rows[i], g = `${p.branch || "—"} · ${p.position || "—"}`;
    if (g !== group) {
      group = g;
      let n = 0;
      for (let j = i; j < rows.length && `${rows[j].branch || "—"} · ${rows[j].position || "—"}` === g; j++) n++;
      body += `<tr class="atg-grp"><th scope="colgroup" class="atg-name">${atEsc(label(g))} <span>${n} คน</span></th><td colspan="${dates.length}"></td>${opt.phone ? "" : '<td class="atg-sum"></td>'}</tr>`;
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
const atKindNow = () => $("atKind").value;
// the page shown: the one with the anchor date; a visit with no anchor opens on atDefaultPage
function atCurPage(pages, rows) {
  if (!at.anchor || !pages.some((g) => g.dates.includes(at.anchor))) at.anchor = pages[atDefaultPage(rows, pages, atKindNow())].dates[0];
  return atPageOf(pages, at.anchor);
}
const atTopbarH = () => (typeof getComputedStyle === "function" ? parseFloat(getComputedStyle(document.documentElement).getPropertyValue("--topbar-h")) : 0) || 58;

// the day columns too narrow for "ขาด 3:11" in the room the grid has now (its frame and a scroll bar taken off)
const atNarrowNow = (n) => atNarrow(($("atGrid").clientWidth || 0) - 18, n, atIsPhone());

function atTodayIso() {
  const d = new Date();
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
}

function atRenderGrid() {
  const box = $("atGrid"), rows = atGridRows(), pages = atCurPages(), pi = atCurPage(pages, rows), page = pages[pi];
  fill($("atCount"), `พบ ${rows.length} คน`);
  atSoloNote();
  atRenderTools(pages, pi, rows);
  if (!rows.length) {
    box.replaceChildren(atNoRows());
    atRenderPanel();
    return;
  }
  const old = box.querySelector(".atgridwrap"), keep = old ? { top: old.scrollTop, left: old.scrollLeft, page: old.dataset.page } : null;
  at.narrow = atNarrowNow(page.dates.length);
  const opt = { kind: atKindNow(), sel: at.sel, phone: atIsPhone(), today: atTodayIso(), narrow: at.narrow, oneBranch: at.branch != null };
  box.innerHTML = `<div class="atgridwrap" data-page="${atEsc(page.label)}">${atGridHtml(rows, page.dates, opt)}</div>`;
  const wrap = box.firstElementChild;
  if (keep) { wrap.scrollTop = keep.top; if (keep.page === page.label) wrap.scrollLeft = keep.left; }
  atRenderPanel();
}

// one person's row drawn again after an answer about him (the rest of the grid stays as it is)
function atGridRow(p) {
  const tr = [...$("atGrid").querySelectorAll("tr[data-e]")].find((r) => r.dataset.e === p.employee_id);
  if (!tr) return;
  if (!at.data.people.includes(p)) { atRenderGrid(); return; }     // his only day, added by hand, taken back: the group's count too
  const pages = atCurPages(), page = pages[atCurPage(pages, atGridRows())];
  const a = document.activeElement, focusD = a && tr.contains(a) ? a.dataset.d || (a.dataset.who ? "who" : "") : "";
  const t = document.createElement("tbody");
  t.innerHTML = atRowHtml(p, page.dates, { kind: atKindNow(), sel: at.sel, phone: atIsPhone(), narrow: at.narrow });
  const row = t.firstElementChild;
  tr.replaceWith(row);
  if (focusD) { const n = row.querySelector(focusD === "who" ? "[data-who]" : `[data-d="${focusD}"]`); if (n) n.focus({ preventScroll: true }); }
}

// the bar over the grid: ‹ the halves › and ทั้งเดือน (a phone: ‹ › go a week), how many wait in each half, and the legend
function atRenderTools(pages, pi, rows) {
  const span = atSpan(), phone = atIsPhone(), cur = pages[pi];
  const halves = atHalves(at.data.start, at.data.end), waits = halves.map(() => 0);
  for (const x of atWaitList(rows, halves.map((dates) => ({ dates })), 0, atKindNow())) waits[x.rank[0]] += 1;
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
  // back to halves: the half of the cell picked, else the one a visit opens on (review, 29 Nov 2026: not always the first half)
  const month = el("button", { class: `btn small${span === "month" ? " primary" : ""}`, type: "button", "data-k": "month", "aria-pressed": String(span === "month"),
    onclick: go("month", () => { const to = span === "month" ? "half" : "month"; atSetSpan(to); if (to === "half") at.anchor = (at.sel && at.sel.date) || ""; }), text: "ทั้งเดือน" });
  // the keyboard's way past the 1,600 cells of a half: straight to the panel (shown only while it has the focus)
  const skip = rows.length ? el("button", { class: "btn small atskip", type: "button", onclick: () => atFocusPanel(false), text: "ข้ามตาราง ไปที่แผงตัดสิน" }) : null;
  $("atGridTools").replaceChildren(...(skip ? [skip] : []), el("div", { class: "atgtools" },
    // desktop: ‹ 26/10–10/11 | 11/11–25/11 › ทั้งเดือน -- a phone: the halves, then ‹ the week shown ›
    phone ? el("div", { class: "atseg", role: "group", "aria-label": "ครึ่งเดือนที่แสดง" }, ...halfBtns, month) : el("div", { class: "atseg", role: "group", "aria-label": "ช่วงวันที่ที่แสดง" }, prev, ...halfBtns, next),
    phone ? el("div", { class: "atseg", role: "group", "aria-label": "สัปดาห์ที่แสดง" }, prev, el("span", { class: "small atweek", text: `แสดง ${cur.label}` }), next) : month,
    atLegend()));
}

function atLegend() {
  const item = (cls, text) => el("span", { class: "atlg" }, el("i", { class: `atlg-sw ${cls}`, "aria-hidden": "true" }), text);
  return el("div", { class: "atlegend" },
    item("s-need", "ต้องตัดสิน"), item("s-minor", "ขาดไม่เกิน 20 นาที"), item("s-tauto", "เด็กรถอัตโนมัติ รอตรวจ"), item("s-truck", "วันเด็กรถ"), item("s-empty", "หยุด / ไม่มีสแกน / ไม่จ่าย"),
    el("span", { class: "atlg" }, el("i", { class: "atlg-dot", "aria-hidden": "true" }), "ยังรออยู่"),
    el("span", { class: "atlg muted", text: "½ ครึ่งวัน · หัก = เต็ม + ใบเตือน + หักเงิน · +1 ออกวันถัดไป" }));
}

// ------------------------------------------------------------------ the panel: the cell (or person) picked
function atWaitAt(p, date) {
  if (!p || !date) return false;
  const d = (p.days || []).find((x) => x.date === date);
  return !!d && atCell(p, d, date).wait;
}

// the rows' empty grid (or list): why, and for a one-person visit whose person has no day in the period, who and the way back
function atNoRows() {
  if (at.only) {
    const who = (at.onlyName && at.onlyName.id === at.only && at.onlyName.name) || "คนนี้";
    return el("p", { class: "muted empty" }, `${who} ไม่มีเวลาทำงานในงวดนี้ (${atDMY(at.data.start)} – ${atDMY(at.data.end)}) `, atEveryoneLink());
  }
  return el("p", { class: "muted empty", text: at.data.people.length ? ($("atShow").value === "open" ? "ไม่มีวันที่ค้างตัดสิน — เอาเครื่องหมาย “เฉพาะคนที่ค้าง” ออกเพื่อดูทุกคน" : "ไม่มีรายการที่ตรงกับตัวกรอง")
    : "ยังไม่มีข้อมูลของงวดนี้ — กด “+ ไฟล์จากเครื่องสแกน”" });
}

// "แสดงทุกคน": the month without the one-person filter (the filters as they were before it: openAttendance)
function atEveryoneLink() {
  const href = `#attendance/${at.data.month}`;
  return el("a", { href, text: "แสดงทุกคน", onclick: (e) => { if (location.hash === href) { e.preventDefault(); openAttendance(at.data.month); } } });
}

// the count line of a one-person visit, in both views: whom it shows (or that he has no day this period), and the way back to everyone
// (review, 29 Nov 2026: someone with no scans opened an empty page with no way back)
function atSoloNote() {
  if (!at.only || !at.data) return;
  const p = at.data.people.find((x) => x.employee_id === at.only);
  $("atCount").append(p ? ` · แสดงเฉพาะ ${p.name} ` : " · ", atEveryoneLink());           // no day of his: atNoRows says so below
}

// the keyboard focus into the panel: its title, else its first button (keep: the page does not scroll for it)
function atFocusPanel(keep = true) {
  const box = $("atPanel");
  if (box.hidden) return;
  const t = $("atPanelTitle") || box.querySelector("button:not([disabled])");
  if (t) t.focus({ preventScroll: keep });
}

function atRenderPanel() {
  const box = $("atPanel");
  if (at.view === "list" || !at.data) { box.hidden = true; return; }
  const s = at.sel, p = s ? at.data.people.find((x) => x.employee_id === s.eid) : null;
  if (s && !p) at.sel = null;
  // the panel is drawn anew: a button of it that had the keyboard focus is gone -- the focus stays in the panel (its title) instead of
  // dropping to the top of the page, 1,600 cells away (review, 29 Nov 2026)
  const had = typeof document !== "undefined" && box.contains(document.activeElement);
  const kind = atKindNow(), rows = atGridRows(), pages = atCurPages(), waits = atWaitList(rows, pages, atCurPage(pages, rows), kind).length;
  box.hidden = !at.sel && !rows.length;                    // nobody in the grid: nothing to say under it
  if (box.hidden) { atFitGrid(); return; }
  const of = kind ? ` (เฉพาะ${$("atKind").selectedOptions[0].text})` : "";
  if (!at.sel) {
    box.className = "card atpanel idle";
    box.replaceChildren(el("div", { class: "atp-idle" },
      el("span", { class: "small", text: waits ? `กดช่องในตารางเพื่อดูและตัดสิน · ค้าง ${waits} ช่อง${of}` : `ไม่มีช่องที่ค้างตัดสินในรายชื่อนี้${of} — กดช่องใดก็ได้เพื่อดูรายละเอียด` }),
      waits ? el("button", { class: "btn small primary", type: "button", onclick: () => atGo(1), text: "ไปช่องแรกที่ค้าง ›" }) : null));
  } else {
    box.className = "card atpanel";
    box.replaceChildren(...(at.sel.date ? atDayPanel(p, at.sel.date) : atWhoPanel(p)), atPanelNav(waits, of));
  }
  atFitGrid();
  if (had && !box.contains(document.activeElement)) atFocusPanel();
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
    const ln = ((p.line || {}).days || []).find((y) => y.date === date && !y.scans);
    return [head, el("p", { class: "atp-facts muted", text: "ไม่มีสแกนวันนี้ (หยุด หรือไม่ได้สแกน)" }),
      ln ? el("p", { class: "atp-facts" }, atLineBadge(ln), el("span", { class: "small", text: ` ${ln.text} — ข้อมูลประกอบ ไม่เปลี่ยนค่าแรง` })) : null,
      atSlipFacts(atSlipOf(p, null, date)),
      p.truck && x.on ? atTruckChip(p, fake) : null,
      atSlipAddNote(p) ? el("p", { class: "muted small", text: atSlipAddNote(p) })
      : el("div", { class: "atp-row" }, el("span", { class: "small", text: "ทำงานแต่ไม่มีสแกน:" }),
        el("button", { class: "btn small", type: "button", onclick: () => atAddManual(p, date, "approve"), text: "เพิ่ม เต็มวัน" }),
        el("button", { class: "btn small", type: "button", onclick: () => atAddManual(p, date, "half"), text: "เพิ่ม ครึ่งวัน" }),
        el("button", { class: "btn small", type: "button", title: "ทำ 2 กะในวันนี้ — นับ 2 วัน", onclick: () => atAddManual(p, date, "double"), text: "เพิ่ม ควบกะ (2 วัน)" })),
      p.truck ? atTruckControls(p, fake) : null].filter(Boolean);
  }
  const hours = d.shifts.some((s) => s.out) ? `${atHM(d.minutes)} ชม.${d.need ? ` (ใบลงเวลา ${atHM(d.need)} ชม.)` : p.fixed && !p.slipread ? ` (กะ ${atHM(p.expected)} ชม.)` : ""}` : "";
  const facts = el("div", { class: "atp-facts" }, el("strong", { text: atTimesText(d) }), hours ? el("span", { text: hours }) : null,
    atDayStatus(p, d), atLineBadge(d.line), atSecondBadge(d), atAskTwoBadge(d),
    atDouble(d) ? el("span", { class: "badge", title: d.double ? "ทำ 2 กะในวันเดียว หรือกะเดียวยาวเกิน 1.5 เท่า" : "คุณตัดสินเป็นควบกะ (นับ 2 วัน)", text: "ควบกะ" }) : null,
    d.ot_minutes ? el("span", { class: "badge ok", text: `OT ${atHM(d.ot_minutes)}` }) : null,
    d.suggest && !d.review ? el("span", { class: "badge warn", text: "ข้อเสนอ: ครึ่งวัน" }) : null);
  const note = d.review && d.review.note ? el("p", { class: "muted small atp-note", text: `หมายเหตุ: ${d.review.note}` }) : null;
  // a day the scans read as ควบกะ can be decided too: อนุมัติ = one day (often the morning scan of the night before, owner 29 Nov 2026);
  // and a normal day can be marked ควบกะ -- a second shift the scans do not show (atOkControls; owner, 29 Dec 2026, SB-FR014 21/12)
  const second = atSecondOpen(d) ? el("p", { class: "muted small", text: `${atSecondText(d)} — ถ้าทำ 2 กะ กด ควบกะ (2 วัน)${d.flag === "ok" ? " · ถ้าไม่ใช่ กด อนุมัติ = นับ 1 วัน" : ""}` }) : null;
  const payHint = atSlipPayHint(p, d);
  const decide = d.held ? el("p", { class: "muted small", text: (d.slip || {}).why || "ตรวจใบลงเวลาก่อน" })
    : d.flag !== "ok" ? el("div", {}, d.flag === "twice" ? el("p", { class: "muted small", text: atTwiceHint(p, d) }) : null, second,
      payHint ? el("p", { class: "muted small", text: payHint }) : null, el("div", { class: "atp-row" }, atControls(p, d)))
    : p.slipread ? el("div", {}, d.review ? null : el("p", { class: "muted small", text: d.double ? "ใบลงเวลาเขียน 2 แรง (นับ 2 วัน) — สแกนครบ" : "ไม่ต้องตัดสิน" }),
      el("div", { class: "atp-row" }, atOkControls(p, d)))
    : el("div", {}, atAskTwo(d) ? el("p", { class: "muted small", text: atLineSecond(d) ? `${AT_ASK_TWO} · ${atSecondText(d)}` : AT_ASK_TWO }) : d.double && !d.ask_two ? el("p", { class: "muted small", text: "สแกนอ่านเป็นควบกะ (นับ 2 วัน) — ถ้าเป็นสแกนเช้าของกะคืนก่อน กด อนุมัติ = นับ 1 วัน" })
        : second || (d.review ? null : el("p", { class: "muted small", text: "วันปกติ — ไม่ต้องตัดสิน" })),
        el("div", { class: "atp-row" }, atOkControls(p, d)));
  const truck = p.truck ? atTruckControls(p, d) : null;
  return [head, facts, atSlipFacts(d.slip), p.truck ? atTruckChip(p, d) : null, note, decide, truck ? el("div", { class: "atp-row" }, truck) : null].filter(Boolean);
}

// ------------------------------------------------------------------ a person read along his checked slip (app/slip_table.py; pure)
// The days on both sides (owner, 29 Dec 2026: "and the days they come and dont come as well"): "" for anyone else
function atSlipSums(p) {
  const r = p.slipread;
  if (!r || r.state !== "checked" || !r.totals) return r && r.state === "pending" ? "ใบลงเวลายังตรวจไม่เสร็จ — ตรวจใบก่อน แล้วค่อยตัดสินวันที่ติดธง" : "";
  const t = r.totals, n = (x) => String(x).replace(/\.0$/, "");
  const box = r.box_days == null ? "" : ` (ช่องสรุป ${n(r.box_days)} วัน${r.box_ot == null ? "" : ` · OT ${n(r.box_ot)}`})`;
  return [`ใบลงเวลา: มา ${t.slip_dates} วัน นับ ${n(t.slip_days)} วัน${box}`, `สแกน ${t.scan_dates} วัน`, t.slip_only ? `ใบมา ไม่มีสแกน ${t.slip_only}` : "",
    t.scan_only ? `มีสแกน ใบไม่มี ${t.scan_only}` : "", t.single ? `ขาเดียว ${t.single}` : "", t.less ? `สแกนน้อยกว่าใบ ${t.less}` : ""].filter(Boolean).join(" · ");
}
// what his decision on such a day does to pay: the slip's days are paid, less what he decides here (owner, 29 Dec 2026: the slip
// first, the timetable after, and the timetable's decision is the final one)
const atSlipPayHint = (p, d) => (p.slipread && p.slipread.state === "checked" && d && (d.flag !== "ok" || d.review)
  ? "เงินเดือนใช้วันตามใบลงเวลา: อนุมัติ = นับตามใบ · ครึ่งวัน = หัก 0.5 วัน · ไม่จ่าย = ไม่นับวันนี้ (OT และ 2 แรง แก้ที่ใบลงเวลา)" : "");

// the day panel's ใบลงเวลา line (owner, 7 Dec 2026): what the paper says and why it is shown -- beside the scans, never instead of them; a
// suggestion of it is marked for the owner only (atSlipCan, "me first") and confirmed by him in the ใบลงเวลา list (static/attendance_slips.js)
// or with the day's own buttons -- the clerk sees the facts with no suggestion
function atSlipFacts(s) {
  if (!s) return null;
  const f = s.facts || {}, why = s.status === "match" ? "" : s.why || s.text || "";
  const words = [f.words || (s.status === "match" ? "ตรงกับสแกน" : ""), why].filter(Boolean).join(" — ");
  return el("p", { class: "atp-facts atp-slip" }, el("span", { class: `badge${s.status === "differ" ? " warn" : ""}`, text: "ใบลงเวลา" }),
    el("span", { class: "small", text: ` ${words || "—"}` }),
    s.rec && s.key && atSlipCan() ? el("span", { class: "badge slipsug", text: `ใบลงเวลาเสนอ: ${s.rec.label}` }) : null);
}

// his own page (ข้อมูลพนักงาน, การทำงาน, ค่าจ้าง) from his name in the panel (owner, 29 Dec 2026: "need this button to allow me to click
// into that employees page"): the hash, or null for a sign-in that may not open employee pages -- they hold pay. Pure.
function atEmpHref(p, staff, mayOpen) {
  const id = String((p && p.employee_id) || "");
  if (!/^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i.test(id)) return null;
  return staff && !mayOpen(`employee=${id}`) ? null : `#employee=${id}`;
}
// where the page stands now, kept for the way back: the month, the branch, the cell or person picked, the half shown and the scroll
function atLeaveNote() {
  const wrap = $("atGrid").querySelector(".atgridwrap");
  return { hash: location.hash, month: at.data.month, branch: at.branch, sel: at.sel ? { ...at.sel } : null, anchor: at.anchor, span: at.span,
    y: window.scrollY, gx: wrap ? wrap.scrollLeft : 0, gy: wrap ? wrap.scrollTop : 0 };
}
// is this visit the way back from his page? The same address and the same month as when the page was left. Pure.
const atBackFits = (back, hash, month) => !!back && back.hash === hash && back.month === month;
function atWhoName(p) {
  const staff = typeof isStaff === "function" && isStaff();
  const href = atEmpHref(p, staff, typeof staffMayOpen === "function" ? staffMayOpen : () => false);
  if (!href) return el("span", { text: p.name });
  return el("a", { class: "atp-who atp-emp", href, title: "เปิดหน้าพนักงานของคนนี้", text: p.name, onclick: () => {
    at.back = atLeaveNote();
    if (typeof empCameFrom === "function") empCameFrom(p.employee_id, at.back.hash, "เวลาทำงาน");
  } });
}

function atWhoPanel(p) {
  const openDays = atBulkOpen(p);
  const head = atPanelHead(p, atWhoName(p), ` ${p.code} · ${p.position || "—"} · ${p.branch || "—"}${p.truck ? ` · ${atRates(p)}` : ""}`);
  // his card in the list -- shown there even if the list's filters would leave him out now (his last waiting day just decided: review,
  // 29 Nov 2026), until a filter changes
  const list = el("button", { class: "btn small", type: "button", onclick: () => { at.view = "list"; at.also = p.employee_id; at.open.add(p.employee_id); renderAttendance(); atScrollCard(p.employee_id); },
    text: "ดูแบบรายการของคนนี้" });
  const sums = atSlipSums(p);
  return [head, el("div", { class: "atp-facts" }, atChips(p)), el("p", { class: "muted small atp-note", text: atShiftText(p) }),
    sums ? el("p", { class: "small atp-note", text: sums }) : null, p.truck ? atTruckHead(p) : null,
    el("div", { class: "atp-row" }, openDays.length ? el("button", { class: "btn small primary", type: "button", onclick: () => atApproveRest(p, openDays),
      text: `อนุมัติที่ค้างทั้งหมดของคนนี้ (${openDays.length})` }) : null, list),
    el("div", { class: "atp-row" }, atManualForm(p))].filter(Boolean);
}

function atPanelNav(waits, of = "") {
  return el("div", { class: "atp-nav" },
    el("button", { class: "btn small", type: "button", disabled: !waits, onclick: () => atGo(-1), text: "‹ ก่อนหน้า" }),
    el("span", { class: waits ? "small warn-text" : "small muted", text: waits ? `ค้าง ${waits} ช่อง${of}` : `ครบแล้ว — ไม่มีช่องที่ค้าง${of}` }),
    el("button", { class: "btn small", type: "button", disabled: !waits, onclick: () => atGo(1), text: "ถัดไป ›" }));
}

function atScrollCard(eid) {
  const card = [...document.querySelectorAll("#atList .atcard")].find((c) => c.dataset.emp === eid);
  if (card) card.scrollIntoView({ block: "start" });
}

// the grid keeps out from under the panel: its own height is what the window has left once its top reaches the top bar (desktop: the
// panel is sticky at the bottom, and the wheel brings the grid up to there first -- atOnWheel; a phone: the panel is a sheet over the
// page). --at-panel-h: the page's scroll padding (app.css), so a cell the keyboard goes to is scrolled clear of the panel.
function atFitGrid() {
  const wrap = $("atGrid").querySelector(".atgridwrap"), panel = $("atPanel"), h = panel.hidden ? 0 : panel.offsetHeight;
  at.panelH = atReserve(at.panelH, h, panel.hidden || panel.classList.contains("idle"));
  $("attendanceView").style.paddingBottom = atIsPhone() && h ? `${h + 12}px` : "";
  document.documentElement.style.setProperty("--at-panel-h", `${h}px`);
  if (wrap) wrap.style.maxHeight = `max(300px, calc(100vh - var(--topbar-h) - ${at.panelH + 28}px))`;
}

// the wheel over the grid (desktop): the page first, the rows after (atWheelSplit)
function atOnWheel(e) {
  if (e.ctrlKey || atIsPhone() || Math.abs(e.deltaY) <= Math.abs(e.deltaX)) return;
  const wrap = e.target.closest && e.target.closest(".atgridwrap");
  if (!wrap || wrap.scrollHeight <= wrap.clientHeight + 1) return;          // rows that all fit: the page scrolls as it always does
  const dy = e.deltaMode === 1 ? e.deltaY * 16 : e.deltaMode === 2 ? e.deltaY * window.innerHeight : e.deltaY;
  const s = atWheelSplit(dy, wrap.getBoundingClientRect().top - atTopbarH(), document.documentElement.scrollHeight - window.innerHeight - window.scrollY);
  if (!s) return;
  e.preventDefault();
  window.scrollBy(0, s.page);
  if (s.grid) wrap.scrollTop += s.grid;
}

// the arrow keys between the cells and the names (atArrow): one handler for the whole grid
function atOnArrow(e) {
  if (e.altKey || e.ctrlKey || e.metaKey || e.shiftKey || !e.key.startsWith("Arrow")) return;
  const b = e.target.closest && e.target.closest("button"), tr = b && b.closest("tr[data-e]");
  if (!tr) return;
  const rows = [...$("atGrid").querySelectorAll("tr[data-e]")], cells = [...tr.querySelectorAll("button.atc")];
  const to = atArrow(e.key, rows.indexOf(tr), b.dataset.d ? cells.indexOf(b) : -1, rows.length, cells.length);
  if (!to) return;
  e.preventDefault();
  const r = rows[to[0]], n = to[1] < 0 ? r.querySelector("button[data-who]") : r.querySelectorAll("button.atc")[to[1]];
  if (n) n.focus();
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
  const next = atStep(atWaitList(rows, pages, from, atKindNow()), atRankOf(rows, pages, from, at.sel), dir);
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
// reveal: the picked cell kept in view (a taller panel -- the amount field -- may have covered it)
function atRedraw(p, reveal = true) {
  if (at.view === "list") return renderAttendance();
  atRenderTop();
  if (p) atGridRow(p);
  const rows = atGridRows(), pages = atCurPages();
  atRenderTools(pages, atCurPage(pages, rows), rows);
  atRenderPanel();
  if (reveal && at.sel) atRevealSel();
}

// A moment after the panel moved on by itself, its buttons do nothing: a quick double tap on อนุมัติ would otherwise decide the next
// cell, unseen, its อนุมัติ being in the same place (review, 29 Nov 2026). atDecide / atAskPenalty / atTruckAnswer ask atCalm.
const AT_CALM_MS = 450;
const atCalm = () => Date.now() < (at.calmUntil || 0);

// after a decision or a switch about p's `date`: counted again; in the grid, a cell that was waiting and is done now hands the panel
// to the next waiting cell (owner, 29 Nov 2026: no shortcuts to learn -- it moves by itself)
function atAfter(p, date, was) {
  atTally();
  const s = at.sel;
  if (at.view !== "list" && was && s && s.date === date && s.eid === p.employee_id && !atWaitAt(p, date)) {
    atRedraw(p, false);
    const before = at.sel;
    atGo(1);
    if (at.sel !== before) at.calmUntil = Date.now() + AT_CALM_MS;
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
  $("atGrid").addEventListener("keydown", atOnArrow);
  $("atGrid").addEventListener("wheel", atOnWheel, { passive: false });
  $("atPanel").addEventListener("keydown", (e) => { if (e.key === "Escape" && at.sel) atClosePanel(); });
  $("atViewGrid").addEventListener("click", () => atSetView("grid"));     // shown over one person's cards only
  const shown = () => at.data && at.view !== "list" && !$("attendanceView").hidden;
  if (window.matchMedia) {
    const mq = window.matchMedia(AT_PHONE), redraw = () => { if (shown()) atRenderGrid(); };
    if (mq.addEventListener) mq.addEventListener("change", redraw); else if (mq.addListener) mq.addListener(redraw);
  }
  // a wider or narrower window: the grid's height again, and its cells again when "ขาด 3:11" / "−3:11" changes (atNarrow)
  let wait = 0;
  window.addEventListener("resize", () => {
    clearTimeout(wait);
    wait = setTimeout(() => {
      if (!shown()) return;
      const pages = atCurPages(), page = pages[atCurPage(pages, atGridRows())];
      if (page && atNarrowNow(page.dates.length) !== at.narrow) atRenderGrid(); else atFitGrid();
    }, 150);
  });
}
