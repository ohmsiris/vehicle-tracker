"use strict";

// ใบลงเวลา (the paper time slips of ผลิต) on the timetable (#attendance), owner 7 Dec 2026 -- since 29 Dec 2026 the page's second tab, of
// the branch its one switch shows (static/attendance_top.js; atsFollow). Two people work here:
//   the bookkeeper (the page's own lock): uploads the photos / scans of the month's slips, follows the read, sees who handed one in (the
//     roll call: a missing slip is never a penalty) and checks every slip against its photo. The slips are a list grouped by what each one
//     still needs (nobody known, held, to confirm, cells to look at, ready, checked) beside ONE slip: its photo, its 31 rows and the cells
//     to look at with what was read as buttons -- then ตรวจใบนี้แล้ว moves on to the next. Only a checked slip reaches the timetable.
//   the owner (only him, "me first"): the list of what the checked slips say that the scans do not (app/timeslip_check.py) --
//     ยืนยันชัดเจน (one button), ต้องดู (each with its suggestion pre-selected, or none), ดูแล้ว (information) and "ตรงกัน n วัน".
// SCANS ARE PRIMARY: nothing here changes a day by itself; a choice is written as the owner's decision with the note "ใบลงเวลา: ...".
// Data: GET /api/attendance/slips (the bookkeeper's sheet), d.slip of GET /api/attendance (the owner's list; atLoad). Loaded after
// attendance_grid.js; nothing runs at load time (atRenderTop calls atsRender).

const ats_ = { month: null, branch: "สระบุรี", sheet: null, err: "", poll: 0, seq: 0, open: null, urls: {}, busy: false, said: "", roll: false, allSlips: false, allDays: false, uploading: "", fixErr: null,
  edit: null, loading: false };                                  // open: the slip shown; roll: the roll call unfolded; edit: "<slip id>:<day>:<field>" -- a sure cell she opened to correct
const ATS_NOT_HERE = "ใบนี้ไม่ใช่";             // timeslip.SITES' not_here texts start so: a hold that "ใช้ใบนี้ในงวดนี้" cannot release
// The branches with slips (timeslip.SITES; owner, 27 Dec 2026: แก่งคอย's ผลิต slips are read too and its ผลิต are paid from them). One
// sheet a month and branch; the owner's list below (slips against the scans) is สระบุรี's only -- แก่งคอย's checked slips go to
// คำนวณเงินเดือน instead (app/payroll.py).
const ATS_BRANCHES = [["สระบุรี", "ผลิต สระบุรี"], ["แก่งคอย", "แก่งคอย"]];
const atsKK = () => ats_.branch !== "สระบุรี";
const ATS_REMARKS = [["none", "— ไม่มี —"], ["leave_sick", "ลาป่วย"], ["leave_personal", "ลากิจ"], ["leave", "ลา"], ["absent", "ขาด"], ["off", "หยุด"],
  ["forgot_scan", "ลืมสแกน"], ["machine_fault", "เครื่องสแกนเสีย"], ["double_shift", "ควบกะ"], ["swap_shift", "แลกกะ"], ["late", "มาสาย"],
  ["left_early", "กลับก่อน"], ["truck", "ขึ้นรถ"], ["other", "อื่นๆ"]];   // timeslip.REMARK_CLASSES: what a remark in any language means
const ATS_FIRST = "2026-12";                     // the slips start with this pay month (timeslip.FIRST_MONTH)
const ATS_POLL_MS = 4000;
const ATS_PART = 10;                             // a drop of any size goes up this many files at a time (timeslip.UPLOAD_PART; app.js sendScanParts)
const ATS_BANDS = { day_night: ["กลางวัน", "กลางคืน"], shift12: ["กะที่ 1", "กะที่ 2 (ต่อกะ)"] };
const ATS_PICKS = { add: [["approve", "เพิ่ม เต็มวัน"], ["half", "เพิ่ม ครึ่งวัน"], ["unpaid", "ไม่เพิ่ม (ไม่จ่าย)"]],
  short_remark: [["half", "ครึ่งวัน"], ["unpaid", "ไม่จ่าย"], ["approve", "อนุมัติ"]] };      // attendance.SLIP_PICKS
const ATS_STATE = { read: "รอตรวจ", checked: "ตรวจแล้ว", twin: "ซ้ำ (ใช้ใบเดียว)", clash: "ซ้ำไม่ตรงกัน", held: "พักไว้", replaced: "แทนด้วยรูปใหม่" };
const ATS_SUMS = [["total_days", "จำนวนวันทำงาน"], ["total_ot_row", "OT ที่แถวรวมในใบ"], ["total_ot_box", "OT ในสรุป"]];
const atsDmy = (iso) => (/^\d{4}-\d\d-\d\d/.test(iso || "") ? `${iso.slice(8, 10)}/${iso.slice(5, 7)}/${iso.slice(0, 4)}` : iso || "");
const atsHeaders = () => ({ "X-App-Token": state.token, ...(hrPinValue() ? { "X-HR-Pin": hrPinValue() } : {}) });
const atsShown = () => !$("attendanceView").hidden;
// a stored UTC timestamp as Thai time, DD/MM/YYYY HH:MM (a read at 06:30 on 26/12 is 25/12 23:30 UTC)
function atsAt(iso) {
  const d = new Date(iso || "");
  if (Number.isNaN(d.getTime())) return atsDmy(iso);
  const p = Object.fromEntries(new Intl.DateTimeFormat("en-GB", { timeZone: "Asia/Bangkok", year: "numeric", month: "2-digit", day: "2-digit",
    hour: "2-digit", minute: "2-digit", hourCycle: "h23" }).formatToParts(d).map((x) => [x.type, x.value]));
  return `${p.day}/${p.month}/${p.year} ${p.hour}:${p.minute}`;
}
const atsReading = () => !!(ats_.sheet && ats_.sheet.read && ats_.sheet.read.state === "reading");

// ------------------------------------------------------------------ the card
function atsRender() {
  const box = $("atSlips");
  if (!box || !at.data) return;
  const month = at.data.month;
  if (!month || month < ATS_FIRST) { box.hidden = true; box.replaceChildren(); atsStopPoll(); return; }
  box.hidden = false;
  if (ats_.month !== month) {
    Object.assign(ats_, { month, sheet: null, err: "", open: null, said: "", roll: false, allSlips: false, allDays: false });
    atsStopPoll();
    atsLoad();
  } else if (atsReading() && !ats_.poll && !ats_.loading) {
    atsLoad();                                   // back on the page while a read ran: its poll stopped when the page was left
  }
  atsDraw();
}

async function atsLoad() {
  const seq = ++ats_.seq, month = ats_.month;
  ats_.loading = true;
  try {
    const sh = await api(`/api/attendance/slips?month=${encodeURIComponent(month)}&branch=${encodeURIComponent(ats_.branch)}`);
    if (seq !== ats_.seq) return;
    ats_.sheet = sh; ats_.err = "";
  } catch (err) {
    if (seq !== ats_.seq) return;
    if (err.status === 423) { showHrLock(); return; }
    ats_.err = err.message;
  } finally {
    if (seq === ats_.seq) ats_.loading = false;
  }
  atsDraw();
  atsMaybePoll();
}

// the head's one line on where the month's slips stand ({text, tone}; owner, 28 Dec 2026, sent here from the drop box while 15 pages
// were being read: "what is this section and how do i check"): being read / could not be read / waiting to be checked / checked
function atsStatusOf(sh) {
  if (!sh) return null;
  if (sh.status === "checked") return { text: "ตรวจครบแล้ว", tone: "ok" };
  const rd = sh.read || {}, c = sh.counts || {};
  if (rd.state === "reading") return { text: `กำลังอ่านใบลงเวลา${rd.total ? ` ${rd.done || 0} จาก ${rd.total} หน้า` : ""} — ยังตรวจไม่ได้`, tone: "shop" };
  if (rd.state === "error") return { text: "อ่านไม่สำเร็จ — กด อ่านใหม่", tone: "urgent" };
  const left = c.left || 0, fix = Math.max(0, left - (c.ready || 0)), retry = (rd.retry || []).length;
  if (retry) return { text: `อ่านไม่ได้ ${retry} หน้า — กด อ่านใหม่${left ? ` · รอตรวจ ${left} ใบ` : ""}`, tone: "urgent" };
  if (!(c.slips || 0)) return { text: "ยังไม่มีใบลงเวลา — กด + รูป / สแกนใบลงเวลา", tone: "" };
  if (left) return { text: `อ่านแล้ว รอตรวจ ${left} ใบ${fix ? ` (ต้องแก้ ${fix})` : ""}`, tone: "warn" };
  return { text: "ตรวจทุกใบแล้ว — กด ตรวจใบลงเวลาครบ", tone: "warn" };
}

// the tab's badge (attendance_top.js): where the branch's slips stand, in two or three words. Pure.
function atsBadgeOf(sh, slip, kk, err) {
  if (err) return { text: "โหลดไม่ได้", tone: "urgent" };
  if (!sh) return null;
  const rd = sh.read || {}, c = sh.counts || {};
  if (rd.state === "reading") return { text: "กำลังอ่าน", tone: "shop" };
  if (rd.state === "error" || (rd.retry || []).length) return { text: "อ่านไม่ได้", tone: "urgent" };
  if (!(c.slips || 0)) return { text: "ยังไม่มีใบ", tone: "" };
  if (sh.status !== "checked") return c.left ? { text: `รอตรวจ ${c.left} ใบ`, tone: "warn" } : { text: "รอกด ตรวจครบ", tone: "warn" };
  // checked: what the slips say that the scans do not waits for the owner (สระบุรี's list; แก่งคอย's go to the pay page)
  const open = !kk && slip && slip.can_decide ? (slip.note || {}).open || 0 : 0;
  return open ? { text: `ต้องดู ${open}`, tone: "warn" } : { text: "ตรวจครบแล้ว", tone: "ok" };
}
const atsBadge = () => atsBadgeOf(ats_.sheet, at.data && at.data.slip, atsKK(), ats_.err);
// the slips of the month and branch on screen have been read (or could not be): the page can choose its opening step (atAutoTab)
const atsKnown = () => !!at.data && ats_.month === at.data.month && ats_.branch === at.branch && !!(ats_.sheet || ats_.err);

function atsDraw() {
  const box = $("atSlips");
  if (!box || box.hidden) return;
  // another tab is shown (attendance_top.js): only this tab's badge follows -- the slip's photo is not fetched for a tab nobody sees
  if (typeof atAutoTab === "function" && atAutoTab()) return;      // the visit opens on this step or the other: drawn there
  if (at.tab && at.tab !== "slips") { if (typeof atRenderTabs === "function") atRenderTabs(); return; }
  const sh = ats_.sheet, s = at.data.slip;
  const old = box.querySelector ? box.querySelector(".ats-list") : null, top = old ? old.scrollTop : 0;      // the list stays where she scrolled it
  // replaceChildren writes a bare null as the word "null" (seen on the card, 28 Dec 2026): only real parts are handed over
  box.replaceChildren(...[
    atsTop(sh),
    // what the checked slips say that the scans do not: the owner's list (สระบุรี; แก่งคอย's checked slips go to คำนวณเงินเดือน)
    atsKK() ? null : el("div", { class: "card ats-ownercard" }, el("h3", { text: "ใบลงเวลาเทียบกับสแกน" }), atsOwner(s)),
    atsWork(sh),
  ].filter(Boolean));
  const list = box.querySelector ? box.querySelector(".ats-list") : null;
  if (list && top) list.scrollTop = top;
  if (ats_.show && sh) { ats_.show = false; if (box.scrollIntoView) box.scrollIntoView({ block: "start" }); }   // asked for by the pay page
  if (typeof atRenderTabs === "function") atRenderTabs();     // the tab's badge follows the sheet
}

// the head of the tab: how many slips wait, how far the checking is, the read, the roll call, and the two buttons (upload, ตรวจครบ)
function atsTop(sh) {
  const wrap = el("div", { class: "card ats-top" });
  if (ats_.err) { wrap.append(el("p", { class: "error small", text: ats_.err })); return wrap; }
  if (!sh) { wrap.append(el("p", { class: "muted small", text: "กำลังโหลด…" })); return wrap; }
  const c = sh.counts || {}, total = c.slips || 0, left = c.left || 0, done = c.checked || 0, fix = Math.max(0, left - (c.ready || 0));
  const st = atsStatusOf(sh), plain = st && st.tone === "warn" && left;        // plain waiting: the number beside it says so already
  const pct = !total ? 0 : left ? Math.min(99, Math.round((done / total) * 100)) : 100;
  const file = el("input", { type: "file", accept: "image/*,application/pdf", multiple: true, hidden: true,
    onchange: (e) => { const f = [...e.target.files]; e.target.value = ""; atsUpload(f, null); } });
  const r = sh.roll || {}, miss = (r.missing || []).length;
  wrap.append(el("div", { class: "atsum-row" },
    // no slip yet: the status beside it says so -- a big red 0 would read as "nothing waits"
    total ? el("div", { class: `atsum-big${left ? "" : " ok"}` }, el("b", { text: left ? String(left) : "ครบ" }),
      el("span", { text: left ? "ใบรอตรวจ" : "ตรวจทุกใบแล้ว" })) : null,
    total ? el("div", { class: "atsum-meter", role: "img", "aria-label": `ตรวจแล้ว ${done} จาก ${total} ใบ` },
      el("div", {}, el("span", { text: `ตรวจแล้ว ${done} จาก ${total} ใบ` }), el("span", { text: `${pct}%` })),
      el("div", { class: "atsum-track" }, el("i", { style: `width:${pct}%` }))) : null,
    left ? el("span", { class: "small nowrap", text: `ต้องแก้ ${fix} · พร้อมตรวจ ${c.ready || 0}` }) : null,
    st && !plain ? el("span", { class: `badge ${st.tone}`.trim(), text: st.text }) : null,
    el("button", { class: "linkbtn small", type: "button", "aria-expanded": String(!!ats_.roll), onclick: () => { ats_.roll = !ats_.roll; atsDraw(); },
      text: `${r.text || "รายชื่อคนที่ส่งใบ"}${miss ? ` · ยังไม่ได้ใบ ${miss} คน` : ""}` }),
    el("span", { class: "atgrow" }),
    el("button", { class: "btn small", type: "button", disabled: atsReading() || !!ats_.uploading, onclick: () => file.click(),
      title: "รูปถ่ายหรือ PDF กี่ไฟล์ก็ได้ — ตัดแยกใบแล้วถ่ายได้หลายใบในรูปเดียว", text: "+ รูป / สแกนใบลงเวลา" }), file,
    el("button", { class: `btn small${total && (c.ready || !left) && sh.status !== "checked" ? " primary" : ""}`, type: "button", disabled: atsReading() || ats_.busy || !total,
      title: "ใบที่ไม่มีอะไรค้างเป็น ตรวจแล้ว ทั้งหมด — ครบทุกใบเมื่อไร งวดนี้ตรวจครบ", onclick: atsCheckAll, text: "ตรวจใบลงเวลาครบ" })));
  const read = atsReadBox(sh);
  wrap.append(...[
    el("p", { class: "muted small ats-topline" }, el("span", { text: sh.period_text || "" }),
      atsKK() ? el("span", { text: " · แก่งคอย: วันทำงานและ OT ของใบที่ตรวจแล้ว ใช้ในหน้าคำนวณเงินเดือน (บันทึกการทำงานใช้เทียบ)" }) : null,
      el("span", { id: "atsUpMsg", text: ats_.uploading ? ` · ${ats_.uploading}` : "" })),
    read,
    ats_.said ? el("p", { class: "ats-said small", text: ats_.said }) : null,
    ats_.roll ? atsRoll(sh) : null,
  ].filter(Boolean));
  return wrap;
}

// a visit from the pay page (#attendance/<month>/slips=kk): that branch's slips, brought into view once they are drawn
function atsWant(b) {
  if (!ATS_BRANCHES.some(([x]) => x === b)) return;
  atsFollow(b);
  ats_.show = true;
}

// the page's branch switch (attendance_top.js): this tab's sheet is that branch's -- read when the tab is next drawn (atsRender)
function atsFollow(b) {
  if (b === ats_.branch || !ATS_BRANCHES.some(([x]) => x === b)) return;
  for (const u of Object.values(ats_.urls)) URL.revokeObjectURL(u);
  Object.assign(ats_, { branch: b, month: null, sheet: null, err: "", open: null, said: "", roll: false, allSlips: false, allDays: false, urls: {}, edit: null });
  atsStopPoll();
}

// ------------------------------------------------------------------ the owner's list (d.slip)
function atsOwner(s) {
  const wrap = el("div", { class: "ats-owner" });
  if (at.data.slip_error) { wrap.append(el("p", { class: "error small", text: at.data.slip_error })); return wrap; }
  if (!s) { wrap.append(el("p", { class: "muted small", text: "ยังไม่มีใบลงเวลาที่เสมียนตรวจแล้วของงวดนี้" })); return wrap; }
  const open = (s.items || []).filter((i) => i.open), can = !!s.can_decide;
  const clear = open.filter((i) => i.group === "clear"), look = open.filter((i) => i.group === "look"), info = open.filter((i) => i.group === "info");
  wrap.append(el("p", { class: "small" }, el("strong", { text: `ตรงกัน ${s.match || 0} วัน` }),
    el("span", { class: "muted", text: ` · ${s.note_words || "ยังไม่มีใบที่ตรวจแล้ว"} · สแกนเป็นหลัก ใบลงเวลาเป็นข้อมูลประกอบ` })));
  if (s.exported) wrap.append(el("p", { class: "error small", text: s.exported.text }));
  if (!can && open.length) wrap.append(el("p", { class: "muted small", text: "เฉพาะเจ้าของยืนยันได้ — รายการด้านล่างแสดงให้ดูเท่านั้น" }));
  if (clear.length) {
    const all = el("button", { class: "btn small primary", type: "button", disabled: !can || !s.bulk || ats_.busy,
      title: s.bulk ? null : s.exported ? s.exported.text : null, text: `ยืนยันทั้งหมด (${clear.length})`,
      onclick: () => atsApplyAll(clear) });
    wrap.append(el("details", { class: "ats-group ats-clear" }, el("summary", { text: `ยืนยันชัดเจน ${clear.length} รายการ — วันที่เครื่องสแกนพลาดเกือบทุกคน` }),
      el("ul", { class: "ats-items" }, ...clear.map((i) => atsItem(i, can, false))), el("div", { class: "ats-row" }, all)));
  }
  if (look.length) {
    wrap.append(el("div", { class: "ats-group" }, el("h4", { text: `ต้องดู ${look.length} รายการ` }),
      el("ul", { class: "ats-items" }, ...look.map((i) => atsItem(i, can, true)))));
  }
  if (info.length) {
    wrap.append(el("div", { class: "ats-group" }, el("h4", { text: `ดูแล้ว ${info.length} รายการ (ข้อมูลประกอบ ไม่เปลี่ยนค่าแรง)` }),
      el("ul", { class: "ats-items" }, ...info.map((i) => atsItem(i, can, false))),
      can && info.length > 1 ? el("div", { class: "ats-row" }, el("button", { class: "btn small", type: "button", disabled: ats_.busy,
        onclick: () => atsAck(info.map((i) => i.key)), text: `ดูแล้วทั้งหมด (${info.length})` })) : null));
  }
  if (!clear.length && !look.length && !info.length && (s.items || []).length) wrap.append(el("p", { class: "muted small", text: "ไม่มีรายการค้าง — ดูครบแล้ว" }));
  // a day already decided is never suggested again nor overwritten: where the slip says otherwise it is only listed here
  const decided = (s.items || []).filter((i) => i.kind === "decided" && !i.acked);
  if (decided.length) {
    wrap.append(el("details", { class: "ats-group" }, el("summary", { class: "small", text: `ตัดสินแล้วแต่ใบลงเวลาบอกต่าง ${decided.length} วัน (ไม่เปลี่ยนอะไร)` }),
      el("ul", { class: "ats-items small" }, ...decided.map((i) => el("li", {}, atsWho(i), ` — ${i.why || ""}`)))));
  }
  const fix = s.fix || [];
  if (fix.length) {
    wrap.append(el("details", { class: "ats-group" }, el("summary", { class: "small", text: `รอเสมียนแก้ ${fix.length} รายการ (ยังไม่เสนออะไร)` }),
      el("ul", { class: "ats-items small" }, ...fix.map((f) => el("li", { text: `${f.code || "—"} ${f.name || ""}${f.date ? ` · ${atsDmy(f.date)}` : ""} · ${f.text}` })))));
  }
  const odd = (at.data.slip_people || []).filter((x) => x.kind === "no_timetable" || x.kind === "unmatched");
  if (odd.length) {
    wrap.append(el("p", { class: "muted small", text: `ใบที่ไม่มีในตารางเวลา: ${odd.map((x) => `${x.code || "—"} ${x.name || ""} (${x.text})`).join(", ")}` }));
  }
  return wrap;
}

function atsWho(i) {
  const p = at.data.people.find((x) => x.employee_id === i.employee_id);
  const words = `${i.date === "summary" ? "ทั้งเดือน" : atsDmy(i.date)} ${i.name || ""} (${i.code || "—"})`;
  if (!p || i.date === "summary") return el("strong", { text: words });
  return el("button", { class: "linkbtn", type: "button", title: "ดูวันนี้ในตาราง", text: words,
    onclick: () => { at.view = "grid"; renderAttendance(); atSelect(p.employee_id, i.date, { focus: true }); } });
}

function atsItem(i, can, choose) {
  const li = el("li", { class: `ats-item${i.status === "differ" ? " differ" : ""}` }, atsWho(i), el("span", { text: ` — ${i.text || ""}` }),
    i.why ? el("div", { class: "muted small", text: i.why }) : null);
  if (!can) return li;
  const row = el("div", { class: "ats-row" });
  if (choose) {
    const pre = i.rec ? i.rec.decision : "";
    for (const [k, label] of ATS_PICKS[i.kind] || []) {
      row.append(el("button", { class: `btn small${k === pre ? " slipsug" : ""}`, type: "button", disabled: ats_.busy,
        title: k === pre ? "ใบลงเวลาเสนอ" : null, text: label, onclick: () => atsApply([{ key: i.key, decision: k }], false) }));
    }
    if (!pre) row.append(el("span", { class: "muted small", text: "ไม่มีข้อเสนอ — เลือกเอง" }));
  } else if (i.ack) {
    row.append(el("button", { class: "btn small", type: "button", disabled: ats_.busy, onclick: () => atsAck([i.key]), text: "ดูแล้ว" }));
  }
  if (i.link === "truck") row.append(el("span", { class: "muted small", text: " ตอบวันเด็กรถในตาราง" }));
  li.append(row);
  return li;
}

async function atsApplyAll(items) {
  if (!confirm(`ยืนยัน ${items.length} รายการตามที่ใบลงเวลาเสนอ?\nบันทึกเป็นการตัดสินของคุณ (แก้รายวันได้ภายหลัง)`)) return;
  await atsApply(items.filter((i) => i.rec).map((i) => ({ key: i.key, decision: i.rec.decision })), true);
}

async function atsApply(picks, bulk) {
  if (ats_.busy || !picks.length) return;
  ats_.busy = true;
  showErr("atError", "");
  try {
    const r = await api("/api/attendance/slip-items/apply", jsonOpts("POST", { month: at.data.month, fingerprint: at.data.slip.fingerprint, picks, bulk }));
    ats_.said = [r.written ? `บันทึกแล้ว ${r.written} วัน` : "", (r.skipped || []).length ? `ข้าม ${r.skipped.length} วัน (มีการตัดสินอยู่แล้ว ไม่เขียนทับ)` : "",
      r.acked ? `ดูแล้ว ${r.acked} รายการ` : "", r.exported || ""].filter(Boolean).join(" · ");
    await atLoad(at.data.month);
  } catch (err) {
    if (err.status === 423) { showHrLock(); return; }
    showErr("atError", err.message);
    if (err.status === 409) await atLoad(at.data.month);                       // the list changed: show the one there is now
  } finally {
    ats_.busy = false;
  }
  renderAttendance();
}

async function atsAck(keys) {
  if (ats_.busy) return;
  ats_.busy = true;
  showErr("atError", "");
  try {
    const r = await api("/api/attendance/slip-items/ack", jsonOpts("POST", { month: at.data.month, keys, on: true }));
    const s = at.data.slip, done = new Set(keys);
    for (const i of s.items) if (done.has(i.key)) Object.assign(i, { acked: true, open: false });
    s.fingerprint = r.fingerprint;
    s.counts = r.counts;
    s.note = { ...(s.note || {}), open: (r.counts.clear || 0) + (r.counts.look || 0) + (r.counts.info || 0) };
  } catch (err) {
    if (err.status === 423) showHrLock(); else showErr("atError", err.message);
  } finally {
    ats_.busy = false;
  }
  atRenderTop();
}

// ------------------------------------------------------------------ the bookkeeper's part (GET /api/attendance/slips)
// What a slip still needs, as the list's groups in the order she works through them. Pure.
const ATS_GROUPS = [["who", "ไม่รู้ว่าเป็นใบของใคร"], ["held", "พักไว้"], ["clash", "ใบซ้ำที่ไม่ตรงกัน"], ["name", "รอยืนยันคน"], ["fix", "มีช่องที่ต้องตรวจ"],
  ["ready", "พร้อมตรวจ"], ["done", "ตรวจแล้ว"], ["gone", "ใบซ้ำ / แทนด้วยรูปใหม่"]];
const ATS_WAITING = ["who", "held", "clash", "name", "fix", "ready"];
function atsGroupOf(x) {
  if (x.state === "twin" || x.state === "replaced") return "gone";
  if (x.state === "checked") return "done";
  if (x.state === "held") return "held";
  if (x.match === "none" || !x.employee_id) return "who";
  if (x.state === "clash") return "clash";
  if (x.match === "name") return "name";
  return (x.problems || []).length ? "fix" : "ready";
}

// the slips in the list's order: by group, then as they lie in the scan -- [{ g, x }]; the set-aside ones (gone) only when asked for
function atsOrder(slips, all) {
  const rank = Object.fromEntries(ATS_GROUPS.map(([k], i) => [k, i]));
  return (slips || []).map((x) => ({ g: atsGroupOf(x), x })).filter((o) => all || o.g !== "gone")
    .sort((a, b) => rank[a.g] - rank[b.g] || (a.x.page - b.x.page) || (a.x.pos - b.x.pos));
}

// the slip the tab shows: the one picked while it is still listed, else the first that waits, else the first
function atsPickShown(order, open) {
  return order.find((o) => o.x.id === open) || order.find((o) => ATS_WAITING.includes(o.g)) || order[0] || null;
}

// the next slip that waits after `id`, round the end; null when no other one waits
function atsNextWait(order, id) {
  const i = order.findIndex((o) => o.x.id === id), n = order.length;
  for (let k = 1; k < n; k++) { const o = order[(Math.max(i, 0) + k) % n]; if (ATS_WAITING.includes(o.g) && o.x.id !== id) return o.x.id; }
  return null;
}

// a row's few words: what the slip needs (the group says the rest), or what a checked one came to
function atsRowNote(o) {
  const x = o.x, sum = x.sum || {};
  const red = (x.flags || []).length ? `สีแดง ${x.flags.length} รายการ` : "";
  if (o.g === "done") return [`${(sum.total_days || {}).value || "—"} วัน`, (sum.total_ot_box || {}).value ? `OT ${(sum.total_ot_box || {}).value}` : "", red].filter(Boolean).join(" · ");
  if (o.g === "ready") return red || "ไม่มีอะไรค้าง";
  if (o.g === "gone") return ATS_STATE[x.state] || "";
  return (x.problems || []).join(" · ").replace(/^ไม่รู้ว่าเป็นใคร: /, "").replace(/ช่องที่ต้องตรวจ /, "");
}

// a cell of a shift whose in and out are the same time (timeslip.SAME_TIME): refused by the server, so nothing here confirms it
const atsSameTime = (c) => !!(c && !c.sure && String(c.why || "").startsWith("เข้าและออกเป็นเวลาเดียวกัน"));
const atsFixErrOf = (x, day) => (ats_.fixErr && ats_.fixErr.id === x.id && ats_.fixErr.day === day ? ats_.fixErr.text : "");

// the cells of a slip still to look at, in paper order: [{ day, field, label, why, reads }] -- reads: what the two reads gave, as values
// a press can send (a clean time / whole OT hours), "" = blank on the paper. Pure.
function atsAskList(x) {
  const [b1, b2] = ATS_BANDS[x.variant] || ATS_BANDS.day_night;
  const label = { d_in: `${b1} เข้า`, d_out: `${b1} ออก`, n_in: `${b2} เข้า`, n_out: `${b2} ออก`, ot: "OT", remark: "หมายเหตุ" };
  const clean = (f, v) => (f === "ot" ? /^\d{1,2}$/.test(v) : /^\d{1,2}:\d{2}$/.test(v) || v === "–");
  const out = [];
  for (const d of x.days || []) {
    if (d.status === "unread") continue;
    for (const f of d.open || []) {
      const c = (d.cells || {})[f] || {};
      // a shift that starts and ends at the same time: what was read is the mistake itself -- it is typed, not pressed
      const reads = f === "remark" || atsSameTime(c) ? [] : [...new Set([c.a, c.b].map((v) => (v == null ? "" : String(v))).filter((v) => v && clean(f, v)))];
      out.push({ day: d.day, field: f, label: label[f] || f, why: c.why || "ไม่ชัด", reads });
    }
  }
  return out;
}

// the list (grouped) beside the one slip shown
function atsWork(sh) {
  if (!sh || ats_.err) return null;
  const all = sh.slips || [];
  // no slip yet: the head says so and holds the button -- a second card would only repeat it
  if (!all.length) {
    return atsReading() ? el("div", { class: "card" }, el("p", { class: "muted empty", text: "กำลังอ่านใบลงเวลา — ใบจะขึ้นที่นี่เมื่ออ่านครบทุกหน้า" })) : null;
  }
  const order = atsOrder(all, ats_.allSlips), cur = atsPickShown(order, ats_.open);
  ats_.open = cur ? cur.x.id : null;
  const list = el("div", { class: "card ats-list" });
  for (const [g, title] of ATS_GROUPS) {
    const rows = order.filter((o) => o.g === g);
    if (!rows.length) continue;
    list.append(el("h4", { class: g === "done" ? "done" : g === "gone" ? "gone" : "" }, el("span", { text: title }), el("b", { text: String(rows.length) })),
      ...rows.map((o) => {
        const x = o.x, on = cur && x.id === cur.x.id, note = atsRowNote(o);
        return el("button", { class: `ats-rowbtn${on ? " on" : ""}`, type: "button", "aria-current": on ? "true" : null, title: note || null,
          onclick: () => { ats_.open = x.id; ats_.edit = null; ats_.allDays = false; atsDraw(); } },
          el("strong", { text: x.code || (x.code_read ? `${x.code_read} ?` : "?") }), el("span", { class: "ats-rowname", text: x.name || x.name_read || "" }),
          el("span", { class: `ats-rownote small ${(x.flags || []).length ? "bad-text" : "muted"}`, text: note }), el("span", { class: "muted small nowrap", text: `หน้า ${x.page}` }));
      }));
  }
  if (all.some((x) => atsGroupOf(x) === "gone")) {
    list.append(el("button", { class: "linkbtn small ats-listmore", type: "button", onclick: () => { ats_.allSlips = !ats_.allSlips; atsDraw(); },
      text: ats_.allSlips ? "ซ่อนใบซ้ำ / ใบที่ถ่ายใหม่แทนแล้ว" : "แสดงใบซ้ำ / ใบที่ถ่ายใหม่แทนแล้วด้วย" }));
  }
  return el("div", { class: "ats-two" }, list, cur ? atsDetail(cur, order) : null);
}

// the slip shown: who and where, what it needs, the way to the one before and to the next that waits -- then the slip against its photo
function atsDetail(cur, order) {
  const x = cur.x, i = order.indexOf(cur), next = atsNextWait(order, x.id);
  const go = (id) => () => { ats_.open = id; ats_.edit = null; ats_.allDays = false; atsDraw(); };
  return el("div", { class: "card ats-detail" },
    el("div", { class: "ats-dhead" },
      el("h3", { text: `${x.code || x.code_read || "?"} ${x.name || x.name_read || ""}`.trim() }),
      el("span", { class: `badge${x.state === "checked" ? " ok" : (x.problems || []).length ? " warn" : ""}`, text: ATS_STATE[x.state] || x.state }),
      el("span", { class: "muted small nowrap", text: `หน้า ${x.page} ใบที่ ${x.pos + 1}` }),
      (x.problems || []).length ? el("span", { class: "small warn-text", text: x.problems.join(" · ") }) : null,
      (x.flags || []).length ? el("span", { class: "badge urgent", title: x.flags.join("\n"), text: `สีแดง ${x.flags.length} รายการ` }) : null,
      el("span", { class: "atgrow" }),
      el("button", { class: "btn small", type: "button", disabled: i <= 0, onclick: i > 0 ? go(order[i - 1].x.id) : null, text: "‹ ใบก่อนหน้า" }),
      el("button", { class: "btn small", type: "button", disabled: !next, onclick: next ? go(next) : null, text: "ใบถัดไปที่รอตรวจ ›" })),
    atsSlipView(x));
}

function atsReadBox(sh) {
  const rd = sh.read;
  if (!rd || !rd.state || rd.state === "idle") return null;
  if (rd.state === "reading") {
    return el("div", { class: "adv-reading" }, el("span", { class: "adv-spin", "aria-hidden": "true" }),
      el("span", { text: "กำลังอ่านใบลงเวลา (อ่านแต่ละใบ 2 แบบ)… หน้านี้จะอัปเดตเอง — ออกจากหน้านี้ได้ ระบบอ่านต่อให้" }));
  }
  const retry = (rd.retry || []).length;
  const again = rd.state === "error" || retry ? el("button", { class: "btn small", type: "button", disabled: !!ats_.uploading, onclick: atsReread, text: "อ่านใหม่" }) : null;
  if (rd.state === "error") return el("p", { class: "error small" }, `อ่านไม่สำเร็จ${rd.error ? `: ${rd.error}` : ""} `, again);
  return el("p", { class: "muted small" }, `อ่านแล้ว${rd.at ? ` ${atsAt(rd.at)}` : ""}`, retry ? el("span", { class: "error", text: ` · อ่านไม่ได้ ${retry} หน้า ` }) : null, again);
}

function atsRoll(sh) {
  const r = sh.roll || {};
  const names = (list) => list.map((x) => `${x.code || "—"} ${x.name || ""}`.trim()).join(", ");
  return el("div", { class: "ats-roll small" },
    el("strong", { text: r.text || "" }),
    (r.missing || []).length ? el("div", { text: `ยังไม่ได้ใบ ${r.missing.length} คน: ${names(r.missing)} ${atsKK() ? "(คนที่ไม่มีใบ ใช้ตัวเลขจากบันทึกการทำงาน)" : "(ไม่ใช่การลงโทษ — สแกนเป็นหลัก)"}` }) : null,
    (r.leaving || []).length ? el("div", { class: "muted", text: `ลาออกในงวด: ${r.leaving.map((x) => `${x.code} ${x.name} (${x.leaving_text}${x.has_slip ? " มีใบ" : ""})`).join(", ")}` }) : null,
    (r.retake || []).length ? el("div", { class: "warn-text", text: `ถ่ายใหม่: ${r.retake.map((x) => x.text).join(" · ")}` }) : null,
    (r.unmatched || []).length ? el("div", { class: "warn-text", text: `ยังไม่รู้ว่าเป็นของใคร ${r.unmatched.length} ใบ` }) : null,
    (r.held || []).length ? el("div", { class: "muted", text: `พักไว้ ${r.held.length} ใบ: ${r.held.map((x) => `${x.code || "—"} (${x.why || ""})`).join(", ")}` }) : null);
}

// ------------------------------------------------------------------ one slip against its photo
async function atsImage(slipId) {
  if (ats_.urls[slipId]) return ats_.urls[slipId];
  const res = await fetch(`/api/attendance/slips/slip/${slipId}/image`, { headers: atsHeaders() });
  if (!res.ok) throw new Error(`HTTP ${res.status}`);
  ats_.urls[slipId] = URL.createObjectURL(await res.blob());
  return ats_.urls[slipId];
}

function atsSlipView(x) {
  const fig = el("figure", { class: "ats-photo" }, el("p", { class: "muted small", text: "กำลังโหลดรูป…" }));
  atsImage(x.id).then((u) => fig.replaceChildren(el("img", { src: u, alt: `ใบลงเวลา ${x.code || ""}` })))
    .catch(() => fig.replaceChildren(el("p", { class: "muted small", text: "โหลดรูปไม่ได้" })));
  return el("div", { class: "ats-slipview" }, fig,
    el("div", { class: "ats-check" }, atsSlipTools(x), x.marks && x.marks.on ? atsMarks(x) : atsDays(x), atsSums(x)), atsAsk(x));
}

// a slip marked on the DATE NUMBERS, no times (the mechanic's, the route driver's; owner, 29 Dec 2026: "they mark it there. on the date
// ... is there a tick or smth that will make my life easier"): each date as it now stands -- his pick on this screen, else what is
// saved, else what the read proposes (timeslip.marks_view) -- counted beside the สรุป box. Pure.
function atsMarksOf(m, picks) {
  const days = (m.days || []).map((d) => ({ ...d, now: (picks || {})[d.day] || d.mark || d.proposed || "work" }));
  const count = days.filter((d) => d.now === "work").length, off = days.length - count;
  const box = m.box == null ? "ช่องสรุปในใบว่างหรืออ่านไม่ได้" : `ช่องสรุปในใบ ${m.box} วัน — ${m.box === count ? "ตรงกัน" : "ไม่ตรง"}`;
  return { days, count, off, same: m.box == null ? null : m.box === count, words: `มา ${count} วัน · หยุด ${off} วัน · ${box}`,
    ready: !m.confirmed || Object.keys(picks || {}).length > 0, send: Object.fromEntries(days.map((d) => [d.day, d.now])) };
}

// one button a date: a press turns มา into หยุด and back; nothing is saved (and nothing counts) until ยืนยันวันตามนี้
function atsMarks(x) {
  const m = x.marks, picks = ats_.marks && ats_.marks.id === x.id ? ats_.marks.picks : {};
  const v = atsMarksOf(m, picks), gone = ["twin", "replaced"].includes(x.state);
  const set = (next) => () => { ats_.marks = { id: x.id, picks: next }; atsDraw(); };
  const chips = v.days.map((d) => el("button", { class: `ats-mark ${d.now}${d.mark && !picks[d.day] ? " saved" : ""}`, type: "button", disabled: gone || ats_.busy,
    "aria-pressed": String(d.now === "work"), title: d.why || (d.now === "work" ? "กดเพื่อเปลี่ยนเป็น หยุด" : "กดเพื่อเปลี่ยนเป็น มา"),
    onclick: set({ ...picks, [d.day]: d.now === "work" ? "off" : "work" }) },
    el("strong", { text: String(d.day) }), el("span", { text: d.now === "work" ? "มา" : "หยุด" })));
  return el("div", { class: "ats-marksbox" },
    el("p", { class: "small", text: "ใบนี้ขีดที่ตัวเลขวันที่ ไม่มีเวลา — เทียบกับรูป กดวันที่ที่ไม่ตรงเพื่อสลับ มา / หยุด แล้วกดยืนยัน" }),
    el("div", { class: "ats-marks" }, ...chips),
    el("div", { class: "ats-row small" },
      el("strong", { class: v.same === false ? "warn-text" : v.same ? "ats-okline" : "", text: v.words }),
      el("span", { class: "atgrow" }),
      gone ? null : el("button", { class: "btn small", type: "button", disabled: ats_.busy, onclick: set(Object.fromEntries(v.days.map((d) => [d.day, "work"]))), text: "มาทุกวัน" }),
      gone || !Object.keys(picks).length ? null : el("button", { class: "btn small", type: "button", disabled: ats_.busy, onclick: set({}), text: "ยกเลิกที่กด" }),
      gone ? null : v.ready
        ? el("button", { class: "btn small primary", type: "button", disabled: ats_.busy, onclick: () => atsFix(x, { marks: v.send }), text: "ยืนยันวันตามนี้" })
        : el("span", { class: "muted", text: "ยืนยันวันแล้ว — กดวันที่เมื่อจะแก้" })));
}

// beside the rows: the cells to look at, each with what was read as buttons (one press instead of typing), then ตรวจใบนี้แล้ว
function atsAsk(x) {
  // a slip marked on the dates, not confirmed yet: its dates are confirmed together (atsMarks), no cell is asked one by one
  const marksTodo = !!(x.marks && x.marks.on && !x.marks.confirmed);
  const gone = ["twin", "replaced"].includes(x.state), asks = gone || marksTodo ? [] : atsAskList(x), unread = (x.days || []).filter((d) => d.status === "unread").length;
  const flags = gone ? [] : x.flags || [];
  const MAX = 12, side = el("div", { class: `ats-ask${asks.length || unread || flags.length ? "" : " calm"}` });
  // RED (owner, 29 Dec 2026: "the OT should be checked as well if it doesnt match show red"): a row whose OT does not follow from its
  // hours, a total that is not the สรุป box's -- said before the slip is checked and for as long as it stands, on a checked slip too.
  // Nothing is corrected for him and the slip can still be checked: he asks the person, then corrects the cell or the box.
  if (flags.length) {
    side.append(el("div", { class: "ats-red" }, el("h4", { text: `สีแดง ${flags.length} รายการ — ชั่วโมงกับ OT หรือยอดรวมไม่ลงกัน` }),
      el("ul", {}, ...flags.map((t) => el("li", { text: t }))),
      el("p", { class: "small", text: "ตัวเลขในใบไม่ถูกแก้ให้ — ถามพนักงานแล้วแก้ช่องที่ผิด หรือแก้ช่องสรุป (เงินเดือนใช้ช่องสรุป)" })));
  }
  if (asks.length) {
    side.append(el("h4", { text: `ช่องที่ต้องตรวจ ${asks.length} ช่อง` }), ...asks.slice(0, MAX).map((a) => el("div", { class: "ats-askrow" },
      el("div", {}, el("strong", { text: `วันที่ ${a.day} · ${a.label}` }), el("span", { class: "muted small", text: ` ${a.why}` })),
      el("div", { class: "ats-row" },
        ...a.reads.map((v) => el("button", { class: "btn small", type: "button", disabled: ats_.busy, title: "ในรูปเขียนค่านี้",
          onclick: () => atsFix(x, { day: a.day, field: a.field, value: v }), text: v })),
        el("button", { class: "btn small", type: "button", disabled: ats_.busy, title: "ช่องนี้ว่างในรูป",
          onclick: () => atsFix(x, { day: a.day, field: a.field, value: "" }), text: "ว่าง" }),
        a.field === "remark" || !a.reads.length ? el("span", { class: "muted small", text: a.why.startsWith("เข้าและออกเป็นเวลาเดียวกัน") ? "พิมพ์เวลาที่ถูกในตาราง" : "หรือพิมพ์ในตาราง" }) : null))));
    if (asks.length > MAX) side.append(el("p", { class: "muted small", text: `อีก ${asks.length - MAX} ช่อง — ดูช่องสีเหลืองในตาราง` }));
    side.append(el("p", { class: "muted small", text: "ค่าอื่น: พิมพ์ในช่องสีเหลืองของตาราง" }));
  }
  const refused = atsFixErrOf(x, null);
  if (refused) side.append(el("p", { class: "small bad-text", role: "alert", text: `บันทึกไม่ได้: ${refused}` }));
  if (unread) side.append(el("p", { class: "small warn-text", text: `อ่านไม่ได้ ${unread} วัน (แถวสีเทา) — พิมพ์ตามรูป หรือกด ว่าง ของวันนั้น หรือส่งรูปใหม่` }));
  if (x.checkable) {
    side.append(el("p", { class: "small", text: flags.length ? `ไม่มีช่องค้าง แต่ยังมีสีแดง ${flags.length} รายการ — กดตรวจได้ สีแดงจะยังแสดงอยู่` : "ไม่มีช่องค้าง — เทียบกับรูปแล้วกด" }),
      el("button", { class: "btn primary", type: "button", disabled: ats_.busy,
      onclick: () => atsFix(x, { checked: true }), text: "ตรวจใบนี้แล้ว" }));
  } else if (x.state === "checked") {
    side.append(el("p", { class: "small ats-okline", text: "ตรวจแล้ว — กดช่องในตารางเมื่อจะแก้ (ใบจะกลับไปรอตรวจ)" }));
  } else if (!asks.length && !unread && (x.problems || []).length) {
    side.append(el("p", { class: "small warn-text", text: x.problems.join(" · ") }));
  }
  return side;
}

function atsSlipTools(x) {
  const row = el("div", { class: "ats-row small" });
  // the person: picked by her when the code was not read, or two people's (a name alone is a suggestion she confirms)
  if (x.match !== "code" || x.state === "held") {
    const people = new Map();
    // everyone of the sheet's branch (sh.people); a sheet from before that list came: the timetable's people of the branch
    for (const p of ats_.sheet.people || at.data.people.filter((q) => q.branch === ats_.branch)) people.set(p.employee_id, `${p.code} ${p.name}`);
    for (const p of (ats_.sheet.roll || {}).missing || []) people.set(p.employee_id, `${p.code} ${p.name}`);
    const sel = el("select", { "aria-label": "เลือกพนักงานของใบนี้", onchange: (e) => atsFix(x, { employee_id: e.target.value || null }) },
      el("option", { value: "", text: x.employee_id ? "— ไม่ใช่คนนี้ —" : "— เลือกพนักงาน —" }),
      ...[...people].sort((a, b) => a[1].localeCompare(b[1])).map(([id, t]) => el("option", { value: id, text: t, selected: id === x.employee_id })));
    row.append(el("label", { text: x.match === "name" ? "จับคู่จากชื่อ ยืนยันคน: " : "พนักงาน: " }), sel);
    // a name-only match: the right person is already chosen -- one press confirms him (picking him again would change nothing)
    if (x.match === "name" && x.employee_id) {
      row.append(el("button", { class: "btn small", type: "button", disabled: ats_.busy, onclick: () => atsFix(x, { employee_id: x.employee_id }), text: "ยืนยันคนนี้" }));
    }
  }
  if (!ATS_BANDS[x.variant]) {                   // the headers were not read ("unknown"): she says which form it is
    row.append(el("select", { "aria-label": "แบบฟอร์ม", onchange: (e) => e.target.value && atsFix(x, { variant: e.target.value }) },
      el("option", { value: "", text: "— หัวคอลัมน์ —" }), el("option", { value: "day_night", text: "กลางวัน / กลางคืน" }),
      el("option", { value: "shift12", text: "กะที่ 1 / กะที่ 2 (ต่อกะ)" })));
  }
  if (x.state === "held") {
    // another branch's slip, or a header not read (the form picker above releases it), is not released here: the server refuses it
    const fixed = (x.held || "").startsWith(ATS_NOT_HERE) || (x.held || "").startsWith("อ่านหัวตาราง");
    row.append(el("span", { class: "warn-text", text: `${x.held || "พักไว้"} ` }),
      fixed ? null : el("button", { class: "btn small", type: "button", onclick: () => atsFix(x, { release: true }), text: "ใช้ใบนี้ในงวดนี้" }));
  }
  if (x.state === "clash") row.append(el("button", { class: "btn small", type: "button", onclick: () => atsFix(x, { keep: true }), text: "ใช้ใบนี้ (อีกใบไม่ใช้)" }));
  if (x.retake || x.days.some((d) => d.status === "unread")) {
    const file = el("input", { type: "file", accept: "image/*,application/pdf", hidden: true,
      onchange: (e) => { const f = [...e.target.files]; e.target.value = ""; atsUpload(f, x.id); } });
    row.append(file, el("button", { class: "btn small", type: "button", disabled: atsReading() || !!ats_.uploading, onclick: () => file.click(), text: "ส่งรูปใหม่ของใบนี้" }));
  }
  if (!["twin", "replaced"].includes(x.state)) {
    row.append(el("button", { class: "btn small", type: "button", onclick: () => confirm("ไม่ใช้ใบนี้? (เช่น ใบของสาขาอื่น หรือรูปที่ส่งผิด)") && atsFix(x, { drop: true }), text: "ไม่ใช้ใบนี้" }));
  }
  if (x.uniform) row.append(el("span", { class: "muted", text: "เวลาในใบเหมือนกันทุกวัน" }));
  return row;
}

// the 31 rows: written, unread or with a cell to look at first; the rest behind "แสดงทุกวัน"
function atsDays(x) {
  const [b1, b2] = ATS_BANDS[x.variant] || ATS_BANDS.day_night;
  const rows = x.days.filter((d) => ats_.allDays || d.status !== "blank" || d.open.length);
  const table = el("table", { class: "ats-days" },
    el("thead", {}, el("tr", {}, el("th", { text: "วันที่" }), el("th", { colspan: "2", text: b1 }), el("th", { colspan: "2", text: b2 }),
      el("th", { text: "OT" }), el("th", { text: "หมายเหตุ" }), el("th", { text: "" }))),
    el("tbody", {}, ...rows.flatMap((d) => [el("tr", { class: d.status === "unread" ? "unread" : d.open.length ? "open" : "" },
      el("td", { class: "nowrap", text: String(d.day) }),
      ...["d_in", "d_out", "n_in", "n_out", "ot", "remark"].map((f) => atsCell(x, d, f)),
      el("td", { class: "nowrap" }, d.status === "unread" || d.open.length ? el("button", { class: "btn small", type: "button", title: "วันนี้ไม่ได้เขียนอะไร",
        onclick: () => atsFix(x, { day: d.day, blank: true }), text: "ว่าง" }) : null,
        d.edited && d.open.length ? el("button", { class: "btn small", type: "button", title: "ช่องที่ยังไม่ได้ใส่ของวันนี้ว่างในรูป",
          onclick: () => atsFix(x, { day: d.day, rest: true }), text: "ที่เหลือว่าง" }) : null)),
      // said under the row, in red: its OT does not follow from its hours; its shift starts and ends at the same time (to be
      // typed right -- nothing confirms it); a save of this row the server refused
      atsOtBad(d) ? el("tr", { class: "ats-badrow" }, el("td", {}), el("td", { colspan: "7", text: d.ot_check.words })) : null,
      ["d_in", "d_out", "n_in", "n_out"].some((f) => atsSameTime((d.cells || {})[f])) ? el("tr", { class: "ats-badrow" }, el("td", {}),
        el("td", { colspan: "7", text: "เข้าและออกเป็นเวลาเดียวกันไม่ได้ — พิมพ์เวลาที่ถูกในช่องสีเหลือง แล้วกด Enter (เวลาแบบ 24 ชม. 2 ทุ่ม = 20:00)" })) : null,
      atsFixErrOf(x, d.day) ? el("tr", { class: "ats-badrow" }, el("td", {}), el("td", { colspan: "7", role: "alert", text: `บันทึกไม่ได้: ${atsFixErrOf(x, d.day)}` })) : null].filter(Boolean))));
  return el("div", { class: "ats-daywrap" }, table, rows.length < x.days.length
    ? el("button", { class: "linkbtn small", type: "button", onclick: () => { ats_.allDays = true; atsDraw(); }, text: `แสดงทุกวัน (ว่าง ${x.days.length - rows.length} วัน)` }) : null);
}

// a cell: unsure ones open (type, or ✓ = what is shown matches the photo); a sure one -- read the same twice, or hers -- opens on a click,
// so her own typo, or a value both reads got wrong the same way, can be put right
const atsOtBad = (d) => !!(d.ot_check && d.ot_check.ok === false);

const ATS_DAY_STATE = { off: "หยุด", came: "มา", two: "2 แรง · นับ 2 วัน" };

function atsCell(x, d, f) {
  const c = (d.cells || {})[f] || { value: "", sure: true };
  const key = `${x.id}:${d.day}:${f}`, editing = ats_.edit === key;
  // แก่งคอย: the หมายเหตุ column is the day's state, taken from the times -- หยุด, มา, or 2 แรง (two full shifts = 2 days) -- not
  // the handwriting (owner, 29 Dec 2026: "you trying to read it makes it so that the field is almost never correct ... could you
  // write so i know you know its 2 shifts" / "its either they didnt come they came or they worked two shifts"). Nothing to confirm;
  // another note a read saw is a quiet "look at the photo".
  if (f === "remark" && d.state != null && c.sure) {
    return el("td", { class: "nowrap ats-state" },
      d.state === "two" ? el("span", { class: "badge ok", title: "IceBox นับจากเวลา: สองกะเต็มในวันเดียว = 2 วัน", text: ATS_DAY_STATE.two })
        : el("span", { class: "muted", text: ATS_DAY_STATE[d.state] || "·" }),
      d.hint ? el("span", { class: "small ats-hint", title: `ในใบมีหมายเหตุ: ${d.hint}`, text: " มีหมายเหตุ ดูรูป" }) : null);
  }
  if (c.sure && !editing) {
    // bad: this row's OT against its hours (ot_check). settled: the two reads differed here and only this reading fits the row's hours
    const bad = f === "ot" && atsOtBad(d);
    const cls = [c.edited ? "edited" : "", bad ? "bad" : "", c.settled ? "settled" : ""].filter(Boolean).join(" ");
    const read = (v) => (v === "" || v == null ? "ว่าง" : v);
    const title = bad ? d.ot_check.words : c.settled ? `อ่านสองครั้งได้ ${read(c.a)} / ${read(c.b)} — ใช้ค่าที่ชั่วโมงกับ OT ลงกัน · กดเพื่อแก้` : "แก้ช่องนี้";
    if (["twin", "replaced"].includes(x.state)) return el("td", { class: cls, title: bad || c.settled ? title : null, text: c.value || "" });
    return el("td", { class: cls }, el("button", { class: "linkbtn ats-edit", type: "button", title,
      "aria-label": `แก้ วันที่ ${d.day} ${f}`, onclick: () => { ats_.edit = key; atsDraw(); }, text: c.value || "·" }));
  }
  const reads = [c.a, c.b].map((v) => (v === "" || v == null ? "ว่าง" : v)).join(" / ");
  const input = el("input", { type: "text", value: c.value || "", class: "ats-in", "aria-label": `วันที่ ${d.day} ${f}`,
    title: c.sure ? "แก้ค่า แล้วกด Enter" : `${c.why || "ไม่ชัด"} · อ่านได้ ${reads}`,
    onchange: (e) => { ats_.edit = null; atsFix(x, { day: d.day, field: f, value: e.target.value.trim() }); },
    onkeydown: (e) => { if (e.key === "Escape" && editing) { ats_.edit = null; atsDraw(); } } });
  if (editing) setTimeout(() => input.focus(), 0);
  // the remark's meaning (ลาป่วย, ขาด ...) when the reads differ on it: a Burmese or English word has no Thai keyword to place it
  const cls = f === "remark" ? el("select", { "aria-label": `วันที่ ${d.day} ประเภทหมายเหตุ`, title: "หมายเหตุนี้หมายถึง",
    onchange: (e) => { ats_.edit = null; atsFix(x, { day: d.day, field: "remark_class", value: e.target.value }); } },
    ...ATS_REMARKS.map(([k, label]) => el("option", { value: k, text: label, selected: k === (d.remark_class || "none") }))) : null;
  return el("td", { class: c.sure ? "edited" : "unsure" }, input, cls, !c.sure && d.status !== "unread" && !atsSameTime(c)
    ? el("button", { class: "btn small", type: "button", title: c.value ? "ค่าที่แสดงตรงกับรูป" : "ช่องนี้ว่างในรูป",
      onclick: () => atsFix(x, { day: d.day, field: f, ok: true }), text: "✓" }) : null);
}

// The rows added up beside the สรุป box (owner, 29 Dec 2026: "this note should check if the total matches ... if it doesnt match show
// red"): [{ key (the box figure the line is about, or "open"), text, tone: ok | bad | warn | muted }] from the server's count
// (timeslip.totals_view). A box figure the two reads give differently says both. A slip of marks says its days in the marks box. Pure.
function atsTotalsOf(x) {
  const t = x.totals;
  if (!t) return [];
  const n = (v) => String(Math.round(v * 100) / 100);
  const line = (key, label, mine, box, ok, from) => {
    const v = (x.sum || {})[key] || {};
    if (v.sure === false) {
      const reads = [...new Set([v.a, v.b].map((r) => (r == null || r === "" ? "ว่าง" : String(r))))].join(" / ");
      return { key, text: `${label} ${n(mine)} · ${from}อ่านได้ ${reads} — กดค่าที่ตรงกับรูป หรือพิมพ์`, tone: "warn" };
    }
    return box == null ? { key, text: `${label} ${n(mine)} · ช่องสรุปว่างหรืออ่านไม่ได้`, tone: "muted" }
      : { key, text: `${label} ${n(mine)} · ${from} ${n(box)} — ${ok ? "ตรงกัน" : `ไม่ตรง (ต่าง ${n(Math.abs(mine - box))})`}`, tone: ok ? "ok" : "bad" };
  };
  const out = [];
  if (!t.marks) out.push(line("total_days", "วันทำงาน: นับจากตาราง", t.days, t.box_days, t.days_ok, "ช่องสรุป"));
  out.push(line("total_ot_box", "OT: รวมจากตาราง", t.ot, t.box_ot, t.ot_ok, t.ot_from === "row" ? "แถวรวม" : "ช่องสรุป"));
  if (t.open) out.push({ key: "open", text: `ยังมี ${t.open} ช่องที่ยังไม่ได้ยืนยัน — ยอดอาจเปลี่ยน`, tone: "muted" });
  return out;
}

// The สรุป box, one line a figure: what the ROWS come to, the box as written, whether they agree -- and on that same line the way to
// set the box (owner, 29 Dec 2026, on a yellow days box showing only "27": "isnt there a sum for me so I know if the summary is
// correct?" / "like right here"). A figure the reads give differently: each value read is one press, or he types; a clear one opens
// on แก้ (pay takes the box: a row he corrects is followed here by hand).
function atsSums(x) {
  const gone = ["twin", "replaced"].includes(x.state);
  const lines = gone ? [] : atsTotalsOf(x), tone = { ok: "ok", bad: "bad", warn: "warn", muted: "" };
  const editor = (k, label) => {
    const v = (x.sum || {})[k] || { value: "", sure: true };
    const key = `${x.id}:sum:${k}`, editing = ats_.edit === key;
    if (gone) return el("strong", { text: v.value || "—" });
    if (v.sure && !editing) {
      return el("button", { class: "btn small", type: "button", title: "แก้ตัวเลขในช่องสรุป", "aria-label": `แก้ ${label}`,
        onclick: () => { ats_.edit = key; atsDraw(); }, text: `แก้ (${v.value || "ว่าง"})` });
    }
    const input = el("input", { type: "text", value: v.sure ? v.value || "" : "", class: "ats-in", "aria-label": label, placeholder: "พิมพ์",
      onchange: (e) => { ats_.edit = null; atsFix(x, { sum: k, value: e.target.value.trim() }); },
      onkeydown: (e) => { if (e.key === "Escape" && editing) { ats_.edit = null; atsDraw(); } } });
    if (editing) setTimeout(() => input.focus(), 0);
    const reads = v.sure ? [] : [...new Set([v.a, v.b].map((r) => (r == null ? "" : String(r))).filter(Boolean))];
    return el("span", { class: "ats-row" }, ...reads.map((r) => el("button", { class: "btn small", type: "button", disabled: ats_.busy,
      title: "ในรูปเขียนค่านี้", onclick: () => { ats_.edit = null; atsFix(x, { sum: k, value: r }); }, text: r })), input);
  };
  // our own sums first (days, OT); the paper's รวม row last, named as the paper's and only when something is written there -- he took
  // its "—" for the rows' sum (29 Dec 2026)
  const rows = ["total_days", "total_ot_box", "total_ot_row"].map((k) => {
    const label = (ATS_SUMS.find((p) => p[0] === k) || [k, k])[1];
    const line = lines.find((l) => l.key === k), v = (x.sum || {})[k] || { value: "", sure: true };
    if (k === "total_ot_row") {
      if (v.sure && !v.value) return null;
      const reads = [...new Set([v.a, v.b].map((r) => (r == null || r === "" ? "ว่าง" : String(r))))].join(" / ");
      return el("div", { class: "ats-sumrow paper" },
        el("span", { class: "ats-sumtext", text: `ในใบเขียนที่แถวรวม: OT ${v.sure ? v.value : `อ่านได้ ${reads}`}` }), editor(k, label));
    }
    return el("div", { class: `ats-sumrow ${line ? tone[line.tone] : v.sure ? "" : "warn"}`.trim() },
      el("span", { class: "ats-sumtext", text: line ? line.text : `${label}${gone || !v.sure ? "" : `: ${v.value || "—"}`}` }), editor(k, label));
  });
  // a note both reads saw in the box (SB-KK055: "ไปเป็นเด็กรถ CP ... 200 บาท") is said plainly; one read's alone (a signature) stays small
  const remark = (x.sum || {}).remark || {}, rem = remark.value;
  // "30 + เบี้ยขยัน." in the days box: said as written -- the pay page decides เบี้ยขยัน by the group's rule and compares the summary
  const bonus = ((x.sum || {}).bonus || {}).value ? el("span", { class: "badge", title: "หน้าคำนวณเงินเดือนตัดสินเบี้ยขยันตามกติกาของกลุ่ม และเทียบกับบันทึกการทำงาน",
    text: "ช่องสรุปเขียน เบี้ยขยัน" }) : null;
  const open = lines.find((l) => l.key === "open");
  return el("div", { class: "ats-sumbox" }, ...rows,
    open ? el("p", { class: "muted small", text: open.text }) : null,
    bonus || (rem && !remark.both) ? el("div", { class: "ats-row small" }, bonus, rem && !remark.both ? el("span", { class: "muted", text: `หมายเหตุสรุป: ${rem}` }) : null) : null,
    rem && remark.both ? el("p", { class: "small ats-boxnote" }, el("strong", { text: `หมายเหตุในช่องสรุป: ${rem}` }),
      el("span", { text: " — ใบลงเวลาจ่ายเฉพาะวันและ OT · เงินตามหมายเหตุนี้ดูที่หน้าคำนวณเงินเดือน" })) : null);
}

async function atsFix(x, body) {
  if (ats_.busy) return;
  ats_.busy = true;
  ats_.fixErr = null;
  showErr("atError", "");
  let reload = false;
  // ตรวจใบนี้แล้ว: the next slip that waits is shown (as the grid's panel moves on by itself)
  const next = body.checked ? atsNextWait(atsOrder(ats_.sheet.slips, ats_.allSlips), x.id) : null;
  try {
    const got = await api(`/api/attendance/slips/${x.id}`, jsonOpts("PATCH", body));
    if (next) { ats_.open = next; ats_.edit = null; ats_.allDays = false; }
    const list = ats_.sheet.slips, i = list.findIndex((y) => y.id === x.id);
    if (i >= 0) list[i] = got;
    if (body.marks) ats_.marks = null;               // saved: the buttons show what is stored now
    // the person, a clash or a check moves the roll call / the other slips / what the timetable gets: read the sheet again
    reload = "employee_id" in body || body.keep || body.drop || body.release || body.checked || x.state === "checked";
  } catch (err) {
    // a refused save is said where he is looking -- under its row, or beside ตรวจใบนี้แล้ว -- not only at the top of the page (owner,
    // 29 Dec 2026, pressing ✓ on a refused cell far down a slip: "now i cant click anything" / "like it wont go")
    if (err.status === 423) showHrLock(); else { ats_.fixErr = { id: x.id, day: body.day == null ? null : Number(body.day), text: err.message }; showErr("atError", err.message); }
  } finally {
    ats_.busy = false;
  }
  if (reload) { await atsLoad(); if (body.checked || x.state === "checked") { await atLoad(at.data.month); renderAttendance(); } return; }
  atsDraw();
}

async function atsCheckAll() {
  if (ats_.busy || !ats_.sheet) return;
  ats_.busy = true;
  showErr("atError", "");
  try {
    const r = await api(`/api/attendance/slips/${ats_.sheet.id}/checked`, jsonOpts("POST", {}));
    ats_.sheet = r.sheet;
    ats_.said = `ตรวจแล้ว ${r.checked} ใบ${r.why ? ` · ${r.why}` : " · ครบทั้งเดือน"}`;
    await atLoad(at.data.month);
  } catch (err) {
    if (err.status === 423) showHrLock(); else showErr("atError", err.message);
  } finally {
    ats_.busy = false;
  }
  renderAttendance();
}

// ------------------------------------------------------------------ upload and the read (as static/advances.js)
function atsUpload(files, replace) {
  const sh = ats_.sheet;
  if (!sh || !files.length || ats_.uploading) return;
  const heic = files.find((f) => /heic|heif/i.test(f.type) || /\.(heic|heif)$/i.test(f.name));
  if (heic) { showErr("atError", `ไฟล์ ${heic.name} เป็น HEIC — ระบบเปิดไม่ได้ ส่งเป็น JPG แทน`); return; }
  showErr("atError", "");
  const say = (msg) => { ats_.uploading = msg; const n = $("atsUpMsg"); if (n) n.textContent = msg; };
  say(`กำลังส่ง ${files.length} ไฟล์…`);
  const done = (err, reading) => {
    ats_.uploading = "";
    if (err) showErr("atError", `อัปโหลดไม่สำเร็จ: ${err}`);
    if (err && !reading) { atsDraw(); return; }
    sh.read = { ...(sh.read || {}), state: "reading", error: null, retry: [] };
    if (atsShown() && ats_.sheet === sh) { atsDraw(); atsMaybePoll(); }
  };
  // any number of files: ATS_PART at a time, read once the last part is in (app.js sendScanParts). A "ถ่ายใหม่" photo of one slip
  // (replace) goes in one call, as it always did.
  sendScanParts({ url: (hold) => `/api/attendance/slips/${sh.id}/scan${replace ? `?replace=${replace}` : hold ? "?hold=1" : ""}`, files, headers: atsHeaders,
    part: replace ? files.length : ATS_PART, onProgress: (pct) => say(`กำลังส่งไฟล์ ${pct}%`) }).then(async (r) => {
    if (r.status === 423) { ats_.uploading = ""; showHrLock(); return; }
    if (r.ok) { done(null, true); return; }
    if (!r.sent) { done(r.error, false); return; }
    // it stopped part-way: the files that got there are read now (อ่านใหม่ reads what is stored), the rest is sent again after
    let started = false;
    try { await api(`/api/attendance/slips/${sh.id}/reread`, jsonOpts("POST", {})); started = true; } catch (e) { /* said below: stored, not read yet */ }
    done(r.error + scanPartNote(r, started), started);
  });
  atsDraw();
}

async function atsReread() {
  showErr("atError", "");
  try { await api(`/api/attendance/slips/${ats_.sheet.id}/reread`, jsonOpts("POST", {})); }
  catch (err) { if (err.status === 423) showHrLock(); else showErr("atError", `อ่านใหม่ไม่สำเร็จ: ${err.message}`); return; }
  ats_.sheet.read = { ...(ats_.sheet.read || {}), state: "reading", error: null, retry: [] };
  atsDraw();
  atsMaybePoll();
}

function atsMaybePoll() {
  if (!atsReading()) { atsStopPoll(); return; }
  if (ats_.poll) return;
  const seq = ats_.seq, id = ats_.sheet.id;
  const tick = async () => {
    ats_.poll = 0;
    if (!atsShown() || seq !== ats_.seq) return;
    let sh;
    try { sh = await api(`/api/attendance/slips/sheet/${id}`); }
    catch (e) { ats_.poll = setTimeout(tick, ATS_POLL_MS * 2); return; }          // a blip: ask again a little later
    if (!atsShown() || seq !== ats_.seq) return;
    if (sh.read && sh.read.state === "reading") {
      const was = (ats_.sheet.read || {}).done;
      ats_.sheet = sh;
      if (sh.read.done !== was) atsDraw();         // "กำลังอ่าน 3 จาก 15 หน้า" moves as the pages come in
      ats_.poll = setTimeout(tick, ATS_POLL_MS); return;
    }
    ats_.sheet = sh;
    atsDraw();
  };
  ats_.poll = setTimeout(tick, ATS_POLL_MS);
}

function atsStopPoll() { if (ats_.poll) clearTimeout(ats_.poll); ats_.poll = 0; }
