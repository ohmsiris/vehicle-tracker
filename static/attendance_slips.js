"use strict";

// ใบลงเวลา (the paper time slips of ผลิต สระบุรี) on the timetable (#attendance), owner 7 Dec 2026. One card, two people:
//   the bookkeeper (the page's own lock): uploads the photos / scans of the month's slips, follows the read, sees who handed one in (the
//     roll call: a missing slip is never a penalty) and checks every slip against its photo -- the unsure cells marked, fixed in place or
//     "ตรงกับรูป", the person picked -- then ตรวจใบลงเวลาครบ. Only a checked slip reaches the timetable (app/timeslip.py).
//   the owner (only him, "me first"): the list of what the checked slips say that the scans do not (app/timeslip_check.py) --
//     ยืนยันชัดเจน (one button), ต้องดู (each with its suggestion pre-selected, or none), ดูแล้ว (information) and "ตรงกัน n วัน".
// SCANS ARE PRIMARY: nothing here changes a day by itself; a choice is written as the owner's decision with the note "ใบลงเวลา: ...".
// Data: GET /api/attendance/slips (the bookkeeper's sheet), d.slip of GET /api/attendance (the owner's list; atLoad). Loaded after
// attendance_grid.js; nothing runs at load time (atRenderTop calls atsRender).

const ats_ = { month: null, branch: "สระบุรี", sheet: null, err: "", poll: 0, seq: 0, open: null, urls: {}, busy: false, said: "", clerk: null, allSlips: false, allDays: false, uploading: "",
  edit: null, loading: false };                                  // edit: "<slip id>:<day>:<field>" -- a sure cell she opened to correct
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
const ATS_SUMS = [["total_days", "จำนวนวันทำงาน"], ["total_ot_row", "OT แถวรวม"], ["total_ot_box", "OT ในสรุป"]];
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
    Object.assign(ats_, { month, sheet: null, err: "", open: null, said: "", clerk: null, allSlips: false, allDays: false });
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
  if (rd.state === "error") return { text: "อ่านไม่สำเร็จ — กด อ่านใหม่ ด้านล่าง", tone: "urgent" };
  const left = c.left || 0, fix = Math.max(0, left - (c.ready || 0)), retry = (rd.retry || []).length;
  if (retry) return { text: `อ่านไม่ได้ ${retry} หน้า — กด อ่านใหม่ ด้านล่าง${left ? ` · รอตรวจ ${left} ใบ` : ""}`, tone: "urgent" };
  if (!(c.slips || 0)) return { text: "ยังไม่มีใบลงเวลา — อัปโหลดด้านล่าง", tone: "" };
  if (left) return { text: `อ่านแล้ว รอตรวจ ${left} ใบ${fix ? ` (ต้องแก้ ${fix})` : ""}`, tone: "warn" };
  return { text: "ตรวจทุกใบแล้ว — กด ตรวจใบลงเวลาครบ", tone: "warn" };
}

function atsDraw() {
  const box = $("atSlips");
  if (!box || box.hidden) return;
  const sh = ats_.sheet, s = at.data.slip;
  const st = atsStatusOf(sh);
  const status = st ? el("span", { class: `badge ${st.tone}`.trim(), text: st.text }) : null;
  // the bookkeeper's part opens by itself until the month is checked -- decided once the sheet is there, not on the empty first draw
  // (28 Dec 2026: it stayed folded after a switch of branch)
  if (ats_.clerk === null && sh) ats_.clerk = sh.status !== "checked";
  const clerk = el("details", { class: "ats-clerk", ontoggle: (e) => { ats_.clerk = e.currentTarget.open; } },
    el("summary", { text: `ส่วนของเสมียน: อัปโหลดและตรวจใบลงเวลา${sh ? ` · ${sh.roll.text}` : ""}` }), atsClerk(sh));
  clerk.open = !!ats_.clerk;
  const pick = el("span", { class: "atseg", role: "group", "aria-label": "สาขา" }, ...ATS_BRANCHES.map(([b, t]) =>
    el("button", { class: `btn small${b === ats_.branch ? " primary" : ""}`, type: "button", "aria-pressed": String(b === ats_.branch), text: t,
      onclick: () => atsBranch(b) })));
  // replaceChildren writes a bare null as the word "null" (seen on the card, 28 Dec 2026): only real parts are handed over
  box.replaceChildren(...[
    el("div", { class: "ats-head" }, el("h3", { text: "ใบลงเวลา" }), pick,
      el("span", { class: "muted small", text: sh ? sh.period_text : "" }), status),
    ats_.said ? el("p", { class: "ats-said small", text: ats_.said }) : null,
    atsKK() ? el("p", { class: "muted small", text: "แก่งคอย: วันทำงานและ OT ของใบที่ตรวจแล้ว ใช้ในหน้าคำนวณเงินเดือน (บันทึกการทำงานใช้เทียบ)" }) : atsOwner(s), clerk,
  ].filter(Boolean));
  if (ats_.show && sh) { ats_.show = false; if (box.scrollIntoView) box.scrollIntoView({ block: "start" }); }   // asked for by the pay page
}

// a visit from the pay page (#attendance/<month>/slips=kk): that branch's card, brought into view once it is drawn
function atsWant(b) {
  if (!ATS_BRANCHES.some(([x]) => x === b)) return;
  if (b !== ats_.branch) {
    for (const u of Object.values(ats_.urls)) URL.revokeObjectURL(u);
    Object.assign(ats_, { branch: b, month: null, sheet: null, err: "", open: null, said: "", clerk: null, allSlips: false, allDays: false, urls: {}, edit: null });
    atsStopPoll();
  }
  ats_.show = true;
  ats_.clerk = true;                             // sent here to work on the slips: the part to do it in is open
}

// the other branch's sheet of the same month
function atsBranch(b) {
  if (b === ats_.branch) return;
  for (const u of Object.values(ats_.urls)) URL.revokeObjectURL(u);
  Object.assign(ats_, { branch: b, sheet: null, err: "", open: null, said: "", clerk: null, allSlips: false, allDays: false, urls: {}, edit: null });
  atsStopPoll();
  atsDraw();
  atsLoad();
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
function atsClerk(sh) {
  const wrap = el("div", { class: "ats-clerkbody" });
  if (ats_.err) { wrap.append(el("p", { class: "error small", text: ats_.err })); return wrap; }
  if (!sh) { wrap.append(el("p", { class: "muted small", text: "กำลังโหลด…" })); return wrap; }
  const file = el("input", { type: "file", accept: "image/*,application/pdf", multiple: true, hidden: true,
    onchange: (e) => { const f = [...e.target.files]; e.target.value = ""; atsUpload(f, null); } });
  wrap.append(el("div", { class: "ats-row" },
    el("button", { class: "btn small primary", type: "button", disabled: atsReading() || !!ats_.uploading, onclick: () => file.click(),
      text: "+ อัปโหลดรูป / สแกนใบลงเวลา" }), file,
    el("span", { class: "muted small", id: "atsUpMsg", text: ats_.uploading || "รูปถ่ายหรือ PDF กี่ไฟล์ก็ได้ — ตัดแยกใบแล้วถ่ายได้หลายใบในรูปเดียว" })));
  wrap.append(atsReadBox(sh));
  wrap.append(atsRoll(sh));
  const c = sh.counts || {};
  wrap.append(el("div", { class: "ats-row" },
    el("span", { class: "small", text: `ใบทั้งหมด ${c.slips || 0} · ตรวจแล้ว ${c.checked || 0} · ต้องแก้ ${Math.max(0, (c.left || 0) - (c.ready || 0))} · พร้อมตรวจ ${c.ready || 0}` }),
    el("button", { class: "btn small primary", type: "button", disabled: atsReading() || ats_.busy, onclick: atsCheckAll, text: "ตรวจใบลงเวลาครบ" })));
  const live = (sh.slips || []).filter((x) => ats_.allSlips || !["twin", "replaced"].includes(x.state));
  const order = (x) => (x.problems.length ? 0 : x.state === "read" ? 1 : 2);
  live.sort((a, b) => order(a) - order(b) || (a.page - b.page) || (a.pos - b.pos));
  wrap.append(el("ul", { class: "ats-slips" }, ...live.map(atsSlipRow)));
  if ((sh.slips || []).some((x) => ["twin", "replaced"].includes(x.state))) {
    wrap.append(el("button", { class: "linkbtn small", type: "button", onclick: () => { ats_.allSlips = !ats_.allSlips; atsDraw(); },
      text: ats_.allSlips ? "ซ่อนใบซ้ำ / ใบที่ถ่ายใหม่แทนแล้ว" : "แสดงใบซ้ำ / ใบที่ถ่ายใหม่แทนแล้วด้วย" }));
  }
  return wrap;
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

function atsSlipRow(x) {
  const open = ats_.open === x.id;
  const head = el("button", { class: "ats-sliphead", type: "button", "aria-expanded": String(open), onclick: () => { ats_.open = open ? null : x.id; atsDraw(); } },
    el("strong", { text: `${x.code || x.code_read || "?"} ${x.name || x.name_read || ""}` }),
    el("span", { class: "muted small", text: ` · หน้า ${x.page} ใบที่ ${x.pos + 1} · ` }),
    el("span", { class: `badge${x.state === "checked" ? " ok" : x.problems.length ? " warn" : ""}`, text: ATS_STATE[x.state] || x.state }),
    x.problems.length ? el("span", { class: "small warn-text", text: ` ${x.problems.join(" · ")}` }) : null);
  return el("li", { class: `ats-slip${open ? " open" : ""}` }, head, open ? atsSlipView(x) : null);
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
  const side = el("div", { class: "ats-check" }, atsSlipTools(x), atsDays(x), atsSums(x));
  if (x.checkable) side.append(el("div", { class: "ats-row" }, el("button", { class: "btn small primary", type: "button", disabled: ats_.busy,
    onclick: () => atsFix(x, { checked: true }), text: "ตรวจใบนี้แล้ว" })));
  return el("div", { class: "ats-slipview" }, fig, side);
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
    el("tbody", {}, ...rows.map((d) => el("tr", { class: d.status === "unread" ? "unread" : d.open.length ? "open" : "" },
      el("td", { class: "nowrap", text: String(d.day) }),
      ...["d_in", "d_out", "n_in", "n_out", "ot", "remark"].map((f) => atsCell(x, d, f)),
      el("td", { class: "nowrap" }, d.status === "unread" || d.open.length ? el("button", { class: "btn small", type: "button", title: "วันนี้ไม่ได้เขียนอะไร",
        onclick: () => atsFix(x, { day: d.day, blank: true }), text: "ว่าง" }) : null,
        d.edited && d.open.length ? el("button", { class: "btn small", type: "button", title: "ช่องที่ยังไม่ได้ใส่ของวันนี้ว่างในรูป",
          onclick: () => atsFix(x, { day: d.day, rest: true }), text: "ที่เหลือว่าง" }) : null)))));
  return el("div", { class: "ats-daywrap" }, table, rows.length < x.days.length
    ? el("button", { class: "linkbtn small", type: "button", onclick: () => { ats_.allDays = true; atsDraw(); }, text: `แสดงทุกวัน (ว่าง ${x.days.length - rows.length} วัน)` }) : null);
}

// a cell: unsure ones open (type, or ✓ = what is shown matches the photo); a sure one -- read the same twice, or hers -- opens on a click,
// so her own typo, or a value both reads got wrong the same way, can be put right
function atsCell(x, d, f) {
  const c = (d.cells || {})[f] || { value: "", sure: true };
  const key = `${x.id}:${d.day}:${f}`, editing = ats_.edit === key;
  if (c.sure && !editing) {
    if (["twin", "replaced"].includes(x.state)) return el("td", { class: c.edited ? "edited" : "", text: c.value || "" });
    return el("td", { class: c.edited ? "edited" : "" }, el("button", { class: "linkbtn ats-edit", type: "button", title: "แก้ช่องนี้",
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
  return el("td", { class: c.sure ? "edited" : "unsure" }, input, cls, !c.sure && d.status !== "unread"
    ? el("button", { class: "btn small", type: "button", title: c.value ? "ค่าที่แสดงตรงกับรูป" : "ช่องนี้ว่างในรูป",
      onclick: () => atsFix(x, { day: d.day, field: f, ok: true }), text: "✓" }) : null);
}

function atsSums(x) {
  const parts = ATS_SUMS.map(([k, label]) => {
    const v = (x.sum || {})[k] || { value: "", sure: true };
    return el("label", { class: v.sure ? "" : "unsure" }, `${label} `, v.sure ? el("strong", { text: v.value || "—" })
      : el("input", { type: "text", value: v.value || "", class: "ats-in", onchange: (e) => atsFix(x, { sum: k, value: e.target.value.trim() }) }));
  });
  const rem = ((x.sum || {}).remark || {}).value;
  return el("div", { class: "ats-row small ats-sums" }, ...parts, rem ? el("span", { class: "muted", text: `หมายเหตุสรุป: ${rem}` }) : null);
}

async function atsFix(x, body) {
  if (ats_.busy) return;
  ats_.busy = true;
  showErr("atError", "");
  let reload = false;
  try {
    const got = await api(`/api/attendance/slips/${x.id}`, jsonOpts("PATCH", body));
    const list = ats_.sheet.slips, i = list.findIndex((y) => y.id === x.id);
    if (i >= 0) list[i] = got;
    // the person, a clash or a check moves the roll call / the other slips / what the timetable gets: read the sheet again
    reload = "employee_id" in body || body.keep || body.drop || body.release || body.checked || x.state === "checked";
  } catch (err) {
    if (err.status === 423) showHrLock(); else showErr("atError", err.message);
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
