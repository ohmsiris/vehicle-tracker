"use strict";

// พนักงาน: the staff of both branches. A list (#employees) with the same kind of filter card as the other pages, and one page
// per person (#employee=<id>) with the details and, later, their loans, warning letters / memos and payslip checks.
// Data: /api/employees (app/employees.py). The whole section can have a second PIN (HR_PIN on the server): when it is set and
// not given yet, the server answers 423 and the PIN box (hrLockBox) shows instead of the page.
// Loaded BEFORE app.js: nothing here runs at load time; helpers from app.js / board.js / fleet.js are used at call time.

const emp = { all: [], branches: [], positions: [], summary: null, ready: true, loaded: false, current: null, drivers: null };

const EMP_SORTS = {
  code: (a, b) => a.code.localeCompare(b.code),
  name: (a, b) => a.full_name.localeCompare(b.full_name, "th") || a.code.localeCompare(b.code),
  start: (a, b) => (a.start_date || "9999").localeCompare(b.start_date || "9999") || a.code.localeCompare(b.code),
};
const empNorm = (s) => String(s || "").toLowerCase().replace(/[\s\-_.()]/g, "");
const empLabel = (e) => (e.nickname ? `${e.display_name} (${e.nickname})` : e.display_name);
const EMP_GENDER_OF = { "นาย": "ชาย", "นาง": "หญิง", "นางสาว": "หญิง" };
// the same reading as app/employees.py split_prefix: a title typed at the start of the name -> [title, the rest]
const EMP_TITLES = [[/^\s*นางสาว\s*/, "นางสาว"], [/^\s*น\.ส\.\s*/, "นางสาว"], [/^\s*นาง\s*/, "นาง"], [/^\s*นาย\s*/, "นาย"], [/^\s*(?:miss|ms)\.?\s+/i, "นางสาว"], [/^\s*mrs\.?\s*/i, "นาง"], [/^\s*mr\.?\s*/i, "นาย"]];
function empSplitTitle(name) {
  for (const [re, title] of EMP_TITLES) {
    const m = re.exec(name);
    if (m && name.slice(m[0].length).trim()) return [title, name.slice(m[0].length).trim()];
  }
  return [null, name];
}

// ------------------------------------------------------------------ loading + the PIN
async function empLoad() {
  try {
    const d = await api("/api/employees");
    Object.assign(emp, { all: d.employees, branches: d.branches, positions: d.positions, summary: d.summary, ready: d.ready, loaded: true });
    $("hrLockBox").hidden = true;
    return true;
  } catch (err) {
    if (err.status === 423) { showHrLock(); return false; }
    showErr("empError", err.message);
    return false;
  }
}

function showHrLock(wrong = false) {
  $("hrLockBox").hidden = false;
  $("hrPinError").hidden = !wrong;
  $("hrPin").value = "";
  $("hrPin").focus();
}

function submitHrPin() {
  saveHrPin($("hrPin").value.trim());
  $("hrLockBox").hidden = true;
  const wasDetail = !$("employeeView").hidden;
  (wasDetail ? openEmployee(emp.current && emp.current.id) : openEmployees()).then(() => { if (!$("hrLockBox").hidden) showHrLock(true); });
}

// ------------------------------------------------------------------ the list
async function openEmployees() {
  showView("employees");
  showErr("empError", "");
  if (!(await empLoad())) return;
  fillEmpFilters();
  $("empNeedsV21").hidden = emp.ready;
  renderEmployees();
  loadHrSuggestions();
}

// ------------------------------------------------------------------ from the end-of-month papers: confirm or skip each item
// Resignations, warnings and factory loans read from the mid / end-of-month papers (app/hr_suggest.py). Nothing changes until ยืนยัน.
async function loadHrSuggestions() {
  try { renderHrSuggestions(await api("/api/hr/suggestions")); }
  catch (err) { $("empSuggest").replaceChildren(); }        // table not there yet / locked: the list works without it
}

function renderHrSuggestions(d) {
  const pending = (d.suggestions || []).filter((s) => s.status === "pending");
  const done = (d.suggestions || []).filter((s) => s.status !== "pending").slice(0, 12);
  if (!pending.length && !done.length) { $("empSuggest").replaceChildren(); return; }
  const month = (b) => { const m = /(\d{4})-(\d{2})/.exec(b || ""); return m ? `${["ม.ค.", "ก.พ.", "มี.ค.", "เม.ย.", "พ.ค.", "มิ.ย.", "ก.ค.", "ส.ค.", "ก.ย.", "ต.ค.", "พ.ย.", "ธ.ค."][+m[2] - 1]} ${String(+m[1] + 543).slice(2)}` : b; };
  const act = async (s, what) => {
    try { renderHrSuggestions(await api(`/api/hr/suggestions/${s.id}/${what}`, { method: "POST" })); if (what === "apply") empLoad().then((ok) => ok && renderEmployees()); }
    catch (err) { alert(err.message); }
  };
  const row = (s) => el("div", { class: `hrs-row hrs-${s.status}` },
    el("div", { class: "hrs-main" },
      el("span", { class: `badge hrs-kind hrs-${s.kind}`, text: s.kind_label }), " ",
      el("strong", { text: s.employee ? s.employee.name : s.employee_code }), el("span", { class: "muted small", text: ` ${s.employee_code} · ${month(s.batch)} หน้า ${s.page}` }),
      el("div", { text: s.summary || "" }),
      el("div", { class: "muted small", text: s.status === "pending" ? s.now : `${s.status === "applied" ? "✓ " : "— ไม่ใช้ · "}${s.result || ""}` })),
    el("div", { class: "hrs-actions" },
      s.doc_id ? el("a", { class: "btn small ghost", href: `/api/accounts/docs/${s.doc_id}/image?token=${encodeURIComponent(state.token)}`, target: "_blank", rel: "noopener", text: "ดูต้นฉบับ" }) : null,
      s.status === "pending" ? el("button", { class: "btn small primary", type: "button", text: "ยืนยัน", disabled: !s.employee, onclick: () => act(s, "apply") }) : null,
      s.status === "pending" ? el("button", { class: "btn small ghost", type: "button", text: "ไม่ใช้", onclick: () => act(s, "dismiss") }) : null));
  $("empSuggest").replaceChildren(el("details", { class: "card hrs", open: pending.length > 0 },
    el("summary", {}, el("strong", { text: `จากเอกสารสิ้นเดือน — รอยืนยัน ${pending.length} รายการ` }),
      el("span", { class: "muted small", text: " · ลาออก / หนังสือเตือน / เงินกู้ ที่อ่านจากเอกสาร กด “ยืนยัน” เพื่อลงในระบบพนักงาน" })),
    ...pending.map(row),
    done.length ? el("p", { class: "muted small", text: "ตัดสินแล้วล่าสุด" }) : null, ...done.map(row)));
}

function fillEmpFilters() {
  const keepB = $("emBranch").value, keepP = $("emPosition").value;
  $("emBranch").replaceChildren(el("option", { value: "", text: "ทุกสาขา" }), ...emp.branches.map((b) => el("option", { value: b, text: b })));
  $("emPosition").replaceChildren(el("option", { value: "", text: "ทุกตำแหน่ง" }), ...emp.positions.map((p) => el("option", { value: p, text: p })),
    el("option", { value: "__none", text: "ยังไม่ระบุตำแหน่ง" }));
  $("emBranch").value = keepB;
  $("emPosition").value = keepP;
}

function visibleEmployees() {
  const tokens = $("emSearch").value.trim().split(/\s+/).map(empNorm).filter(Boolean);
  const branch = $("emBranch").value, pos = $("emPosition").value, status = $("emStatus").value, sort = EMP_SORTS[$("emSort").value] || EMP_SORTS.code;
  const gender = $("emGender").value;
  $("emClear").hidden = !(tokens.length || branch || pos || gender || status !== "active" || $("emSort").value !== "code");
  return emp.all
    .filter((e) => (status === "all" ? true : status === "resigned" ? e.status === "resigned" : e.status === "resigned" ? false
      : status === "probation" ? !!(e.probation && e.probation.on) : status === "review" ? !!e.rate_review : true))
    .filter((e) => !branch || e.branch === branch)
    .filter((e) => !pos || (pos === "__none" ? !e.position : e.position === pos))
    .filter((e) => !gender || (gender === "__none" ? !e.gender : e.gender === gender))
    .filter((e) => {
      if (!tokens.length) return true;
      const hay = [e.code, e.display_name, e.nickname, e.position, e.phone, e.branch].map(empNorm).join("|");
      return tokens.every((t) => hay.includes(t));
    })
    .sort(sort);
}

function empBadges(e) {
  const out = [];
  if (e.probation && e.probation.on) out.push(el("span", { class: `badge ${e.probation.soon ? "warn" : ""}`.trim(), title: `ครบทดลองงาน ${beDate(e.probation_end)}`, text: `ทดลองงาน · เหลือ ${e.probation.days_left} วัน` }));
  if (e.pay_group === "hq") out.push(el("span", { class: "badge", text: "HQ จ่าย" }));
  return out;
}

function renderEmpAlerts() {
  const live = emp.all.filter((e) => e.status !== "resigned");
  const soon = live.filter((e) => e.probation && e.probation.soon).sort((a, b) => a.probation.days_left - b.probation.days_left);
  const review = live.filter((e) => e.rate_review);
  const box = [];
  if (soon.length) box.push(el("div", { class: "edit-banner" }, el("strong", { text: "ใกล้ครบทดลองงาน (ภายใน 30 วัน): " }),
    soon.map((e) => `${e.display_name} (${beDate(e.probation_end)} · อีก ${e.probation.days_left} วัน)`).join(" · ")));
  if (review.length) box.push(el("div", { class: "edit-banner" }, el("strong", { text: `ค่าแรงที่ให้ตรวจสอบ ${review.length} คน: ` }), review.map((e) => e.display_name).join(" · "), " ",
    el("button", { class: "btn small", type: "button", text: "ดูเฉพาะรายการนี้", onclick: () => { $("emStatus").value = "review"; renderEmployees(); } })));
  $("empAlerts").replaceChildren(...box);
}

function renderEmployees() {
  renderEmpAlerts();
  const rows = visibleEmployees();
  const s = emp.summary || { active: 0, resigned: 0, by_position: [] };
  fill($("emCount"), `พบ ${rows.length} คน จากที่ทำงานอยู่ ${s.active} คน${s.resigned ? ` (ลาออกแล้ว ${s.resigned})` : ""}`,
    s.by_position.length ? ` · ${s.by_position.map(([p, n]) => `${p} ${n}`).join(" · ")}` : null,
    s.by_gender ? ` · ชาย ${s.by_gender["ชาย"]} · หญิง ${s.by_gender["หญิง"]}${s.by_gender["ยังไม่ระบุ"] ? ` · ยังไม่ระบุเพศ ${s.by_gender["ยังไม่ระบุ"]}` : ""}` : null);
  const head = el("tr", {}, ...["รหัส", "ชื่อ-สกุล", "เพศ", "สาขา", "ตำแหน่ง", "ค่าแรง/วัน", "เริ่มงาน", ""].map((t) => el("th", { text: t })));
  const body = rows.map((e) => {
    const tr = el("tr", { class: `emprow${e.status === "resigned" ? " off" : ""}`, tabindex: "0", onclick: () => goHash(`#employee=${e.id}`) },
      el("td", { class: "emcode", text: e.code }), el("td", {}, el("span", { class: "emname", text: empLabel(e) }), ...empBadges(e)), el("td", { text: e.gender }), el("td", { text: e.branch }),
      el("td", { text: e.position }), el("td", { class: "r", text: e.daily_rate ? `${lnMoney(e.daily_rate)}${e.rate_review ? " ⚑" : ""}` : (e.pay_group === "hq" ? "HQ" : "") }),
      el("td", { text: e.start_date ? beDate(e.start_date) : "" }),
      el("td", {}, e.status === "resigned" ? el("span", { class: "badge", text: "ลาออกแล้ว" }) : null));
    tr.addEventListener("keydown", (ev) => { if (ev.key === "Enter") goHash(`#employee=${e.id}`); });
    return tr;
  });
  $("empList").replaceChildren(rows.length
    ? el("div", { class: "tablewrap" }, el("table", { class: "emptable" }, el("thead", {}, head), el("tbody", {}, ...body)))
    : el("p", { class: "muted empty", text: emp.loaded && !emp.all.length ? "ยังไม่มีพนักงาน — กด “+ เพิ่มพนักงาน”" : "ไม่พบพนักงานที่ตรงกับตัวกรอง" }));
}

function clearEmpFilters() {
  $("emSearch").value = "";
  for (const id of ["emBranch", "emPosition", "emGender"]) $(id).value = "";
  $("emStatus").value = "active";
  $("emSort").value = "code";
  renderEmployees();
}

function exportEmployees() {
  const cols = [["รหัส", (e) => e.code], ["คำนำหน้า", (e) => e.prefix], ["ชื่อ-สกุล", (e) => e.full_name], ["เพศ", (e) => e.gender], ["ชื่อเล่น", (e) => e.nickname], ["สาขา", (e) => e.branch], ["ตำแหน่ง/แผนก", (e) => e.position],
    ["สถานะ", (e) => (e.status === "resigned" ? "ลาออกแล้ว" : "ทำงานอยู่")], ["ค่าแรงต่อวัน", (e) => e.daily_rate], ["ครบทดลองงาน (ค.ศ.)", (e) => e.probation_end], ["จ่ายโดย", (e) => (e.pay_group === "hq" ? "HQ" : "บริษัท")], ["วันเริ่มงาน (ค.ศ.)", (e) => e.start_date], ["วันที่ลาออก (ค.ศ.)", (e) => e.end_date],
    ["เบอร์โทร", (e) => e.phone], ["หมายเหตุ", (e) => e.notes]];
  const q = (x) => `"${String(x ?? "").replace(/"/g, '""')}"`;
  const lines = [cols.map(([h]) => q(h)).join(","), ...visibleEmployees().map((e) => cols.map(([, f]) => q(f(e))).join(","))];
  const blob = new Blob(["﻿" + lines.join("\r\n")], { type: "text/csv;charset=utf-8" });
  const url = URL.createObjectURL(blob);
  const a = el("a", { href: url, download: `พนักงาน-${todayISO()}.csv` });
  document.body.append(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 5000);
}

// ------------------------------------------------------------------ one person
function tenure(startIso, endIso) {
  if (!startIso) return "";
  const s = new Date(`${startIso}T00:00:00`), e = endIso ? new Date(`${endIso}T00:00:00`) : new Date();
  let months = (e.getFullYear() - s.getFullYear()) * 12 + (e.getMonth() - s.getMonth()) - (e.getDate() < s.getDate() ? 1 : 0);
  if (months < 0) months = 0;
  const y = Math.floor(months / 12), m = months % 12;
  return y || m ? [y ? `${y} ปี` : "", m ? `${m} เดือน` : ""].filter(Boolean).join(" ") : "ไม่ถึงเดือน";
}

// "employee=<id>" or "employee=<id>/<card>" (the pay page opens the card a value is fixed in; owner, 29 Nov 2026) -> { id, part }. Pure.
const EMP_PARTS = { rates: "empRatesBox", loans: "empLoansBox", docs: "empDocsBox", pay: "empPayBox" };
function empParseHash(h) {
  const m = /^employee=([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})(?:\/(rates|loans|docs|pay))?$/i.exec(String(h || ""));
  return m ? { id: m[1], part: m[2] || "" } : null;
}
function empScrollTo(part) {
  const box = EMP_PARTS[part] ? document.getElementById(EMP_PARTS[part]) : null;
  const card = box && box.closest("section");
  if (card) card.scrollIntoView({ block: "start" });
}

async function openEmployee(id, part = "") {
  showView("employee");
  showErr("empDetailError", "");
  if (!id) { goHash("#employees"); return; }
  if (!emp.loaded && !(await empLoad())) return;
  try {
    emp.current = await api(`/api/employees/${id}`);
  } catch (err) {
    if (err.status === 423) { showHrLock(); return; }
    showErr("empDetailError", err.message);
    $("empHead").replaceChildren();
    $("empBody").replaceChildren();
    return;
  }
  const drawn = renderEmployee();
  if (!EMP_PARTS[part]) return;
  empScrollTo(part);
  await drawn;                                    // the cards above it grow as they load: in view again once they have
  if (emp.current && emp.current.id === id && !$("employeeView").hidden) empScrollTo(part);
}

function renderEmployee() {
  const e = emp.current;
  const off = e.status === "resigned";
  fill($("empHead"),
    el("div", { class: "tk-title" }, el("span", { class: "tk-no", text: e.code }), el("span", { class: "tk-plate", text: e.display_name }), e.nickname ? el("span", { class: "muted", text: `(${e.nickname})` }) : null),
    el("div", { class: "tk-sub muted", text: [e.branch ? `สาขา${e.branch}` : "", e.position].filter(Boolean).join(" · ") }),
    el("div", { class: "tk-badges" }, off ? el("span", { class: "badge", text: "ลาออกแล้ว" }) : el("span", { class: "badge ok", text: "ทำงานอยู่" }),
      e.position ? el("span", { class: "badge shop", text: e.position }) : null));
  const btn = (text, onclick, cls = "") => el("button", { class: `btn${cls ? ` ${cls}` : ""}`, type: "button", text, onclick });
  fill($("empActions"), off ? btn("กลับเข้าทำงาน", reinstateEmployee) : btn("ลาออก", openResignDialog), btn("ลบ (เพิ่มผิด)", deleteEmployee, "danger"),
    off ? null : btn("เปลี่ยนตำแหน่ง", openRoleDialog), btn("แก้ไข", () => openEmpDialog(e), "primary"));
  const card = (title, ...rows) => el("section", { class: "card tkcard" }, el("h3", { text: title }), ...rows.filter(Boolean));
  const soon = (title, text) => el("section", { class: "card tkcard hsoon" }, el("div", { class: "hsoon-tag", text: "เร็วๆ นี้" }), el("h3", { text: title }), el("p", { class: "muted small", text }));
  fill($("empBody"),
    card("ข้อมูลพนักงาน", kvAll("รหัส", e.code), kvAll("คำนำหน้า", e.prefix), kvAll("ชื่อ-สกุล", e.full_name), kvAll("เพศ", e.gender), kvAll("ชื่อเล่น", e.nickname), kvAll("สาขา", e.branch), kvAll("ตำแหน่ง/แผนก", e.position),
      kvAll("เบอร์โทร", "", e.phone ? el("span", { class: "kv-v" }, el("span", { text: `${e.phone} ` }), callLink(e.phone, "", true)) : null),
      kvAll("คนขับในระบบรถ", e.driver_name)),
    card("การทำงาน", kvAll("สถานะ", off ? "ลาออกแล้ว" : "ทำงานอยู่"), kvAll("วันเริ่มงาน", e.start_date ? beDate(e.start_date) : ""),
      kvAll("อายุงาน", tenure(e.start_date, e.end_date) + (off ? "" : e.start_date ? " (ถึงวันนี้)" : "")),
      off ? kvAll("วันที่ลาออก", e.end_date ? beDate(e.end_date) : "") : null, off ? kvAll("เหตุผล", e.end_reason) : null, kvAll("หมายเหตุ", e.notes)),
    roleHistoryCard(e),
    el("section", { class: "card tkcard" }, el("h3", { text: "ค่าจ้าง / ทดลองงาน" }), el("div", { id: "empRatesBox" }, el("p", { class: "muted small", text: "กำลังโหลด…" }))),
    el("section", { class: "card tkcard" }, el("h3", { text: "เงินกู้ / หักเงินเดือน" }), el("div", { id: "empLoansBox" }, el("p", { class: "muted small", text: "กำลังโหลด…" }))),
    el("section", { class: "card tkcard" }, el("h3", { text: "ใบเตือน / บันทึกข้อความ" }), el("div", { id: "empDocsBox" }, el("p", { class: "muted small", text: "กำลังโหลด…" }))),
    /ขับรถ|พขร/.test(e.position || "") ? el("section", { class: "card tkcard" }, el("h3", { text: "ใบขับขี่" }), el("div", { id: "empLicBox" }, el("p", { class: "muted small", text: "กำลังโหลด…" }))) : null,
    el("section", { class: "card tkcard emp-pay" }, el("h3", { text: "เงินเดือนรายเดือน" }), el("div", { id: "empPayBox" }, el("p", { class: "muted small", text: "กำลังโหลด…" }))));
  return Promise.allSettled([renderEmployeeLoans(e), renderEmployeeDocs(e), renderEmployeeRates(e),
    typeof renderEmployeePay === "function" ? renderEmployeePay(e) : null, typeof lcEmployeeBox === "function" ? lcEmployeeBox(e) : null]);
}

// ------------------------------------------------------------------ the daily wage, its history and the probation period
async function renderEmployeeRates(person) {
  const box = document.getElementById("empRatesBox");
  if (!box) return;
  try {
    const d = await api(`/api/employees/${person.id}/rates`);
    const cur = d.current, pr = d.probation;
    const probLine = !d.probation_end ? "ไม่ได้อยู่ระหว่างทดลองงาน" : pr.on ? `ทดลองงานถึง ${beDate(d.probation_end)} (เหลือ ${pr.days_left} วัน)` : `ผ่านทดลองงานแล้ว (ครบ ${beDate(d.probation_end)})`;
    fill(box,                                                  // (fill drops the empty slots: replaceChildren would print "null")
      el("div", { class: "hstats" }, hStat(cur ? lnMoney(cur.daily_rate) : "—", "ค่าแรงต่อวัน (บาท)", cur && cur.review ? "warn" : ""), hStat(lnMoney(d.ot_hourly), "OT ต่อชั่วโมง (แก่งคอย ผลิต)")),
      cur ? el("p", { class: "muted small", text: `ใช้ตั้งแต่ ${beDate(cur.effective_from)} · ${cur.kind_label}${cur.reason ? ` · ${cur.reason}` : ""}` }) : el("p", { class: "muted small", text: d.pay_group === "hq" ? "จ่ายโดย HQ — ไม่ต้องคำนวณในระบบนี้" : "ยังไม่มีค่าแรง — กด “+ ปรับค่าจ้าง” เพื่อใส่" }),
      cur && cur.review ? el("p", { class: "small", style: "color:var(--warn)", text: `⚑ ให้ตรวจสอบ: ${cur.review_note || "ตรวจค่าแรง"}` }) : null,
      kvAll("ทดลองงาน", probLine), person.pay_group === "hq" ? kvAll("จ่ายเงินเดือนโดย", "HQ") : null,
      d.rates.length ? el("ul", { class: "hlist" }, ...d.rates.map((r) => el("li", { class: "hrow" },
        el("span", { class: "hrow-main", text: `${beDate(r.effective_from)} · ${lnMoney(r.daily_rate)} บาท/วัน · ${r.kind_label}${r.reason ? ` · ${r.reason}` : ""}${r.memo_ref ? ` (${r.memo_ref})` : ""}` }),
        el("button", { class: "hlink", type: "button", text: "ลบ", onclick: () => deleteRate(r, person) })))) : null,
      el("div", { style: "display:flex;gap:8px;flex-wrap:wrap;margin-top:6px" }, el("button", { class: "btn small", type: "button", text: "+ ปรับค่าจ้าง", onclick: () => openRateDialog(person, d) }),
        el("button", { class: "btn small", type: "button", text: "แก้วันครบทดลองงาน", onclick: () => editProbation(person, d) })));
  } catch (err) {
    box.replaceChildren(el("p", { class: "muted small", text: err.status === 423 ? "ล็อกอยู่ (ใส่ PIN)" : err.message }));
  }
}

function openRateDialog(person, d) {
  emp.rateFor = person;
  $("rtTitle").textContent = `ปรับค่าจ้าง — ${person.display_name}`;
  $("rtRate").value = d.current ? d.current.daily_rate : "";
  $("rtFrom").value = todayISO();
  $("rtFrom").max = "";
  $("rtFromCap").textContent = dateCaption($("rtFrom").value);
  $("rtKind").value = d.probation && d.probation.on ? "probation" : "normal";
  $("rtReason").value = "";
  $("rtMemo").value = "";
  $("rtReview").checked = false;
  $("rtReviewNote").value = "";
  showErr("rtError", "");
  $("rateDialog").showModal();
}

async function saveRate() {
  const p = emp.rateFor;
  $("rtSave").disabled = true;
  try {
    await api(`/api/employees/${p.id}/rates`, jsonOpts("POST", { daily_rate: $("rtRate").value, effective_from: $("rtFrom").value, kind: $("rtKind").value, reason: $("rtReason").value,
      memo_ref: $("rtMemo").value, review: $("rtReview").checked, review_note: $("rtReviewNote").value }));
    $("rateDialog").close();
    emp.loaded = false;
    await empLoad();
    renderEmployeeRates(p);
  } catch (err) { showErr("rtError", err.message); } finally { $("rtSave").disabled = false; }
}

async function deleteRate(r, person) {
  if (!confirm(`ลบค่าแรง ${lnMoney(r.daily_rate)} บาท (เริ่ม ${beDate(r.effective_from)}) ออกจากประวัติ? ใช้เฉพาะกรณีใส่ผิด`)) return;
  try {
    await api(`/api/rates/${r.id}`, { method: "DELETE" });
    emp.loaded = false;
    await empLoad();
    renderEmployeeRates(person);
  } catch (err) { showErr("empDetailError", err.message); }
}

async function editProbation(person, d) {
  const hint = d.default_probation_end ? `\n(3 เดือนจากวันเริ่มงาน = ${d.default_probation_end})` : "";
  const v = prompt(`วันครบทดลองงาน (ค.ศ. เช่น 2027-01-19) — เว้นว่าง = ไม่อยู่ระหว่างทดลองงาน${hint}`, d.probation_end || d.default_probation_end || "");
  if (v === null) return;
  try {
    emp.current = await api(`/api/employees/${person.id}`, jsonOpts("PATCH", { probation_end: v.trim() }));
    emp.loaded = false;
    await empLoad();
    renderEmployee();
  } catch (err) { showErr("empDetailError", err.message); }
}

function addThreeMonths(iso) {                              // the last day of a 3-month trial: 15 Oct -> 14 Jan
  const [y, m, d] = iso.split("-").map(Number);
  const idx = y * 12 + (m - 1) + 3, ny = Math.floor(idx / 12), nm = (idx % 12) + 1;
  const last = new Date(ny, nm, 0).getDate();
  const end = new Date(ny, nm - 1, Math.min(d, last));
  end.setDate(end.getDate() - 1);
  return `${end.getFullYear()}-${String(end.getMonth() + 1).padStart(2, "0")}-${String(end.getDate()).padStart(2, "0")}`;
}

// ------------------------------------------------------------------ add / edit
// รหัสถัดไป (owner, 7 Dec 2026): สระบุรี drivers (รถสาย and หน้าโรง) are SB-PD, everyone else at สระบุรี SB-FR, แก่งคอย SB-KK; the next
// number = the highest used so far (resigned people too) + 1. A suggestion only -- HQ's slip has the final say.
function empCodePrefix(branch, position) {
  if (branch === "แก่งคอย") return "SB-KK";
  if (branch === "สระบุรี") return /ขับ|พขร/.test(position || "") ? "SB-PD" : "SB-FR";
  return "";
}
function empNextCode(prefix) {
  const re = new RegExp(`^${prefix}(\\d+)$`);
  let max = 0;
  for (const x of emp.all || []) {
    const m = re.exec(String(x.code || "").toUpperCase());
    if (m) max = Math.max(max, Number(m[1]));
  }
  return `${prefix}${String(max + 1).padStart(3, "0")}`;
}
function empSuggestCode() {
  const box = $("emdCode"), hint = $("emdCodeHint");
  const adding = !$("emdSave").dataset.id;
  const cur = box.value.trim().toUpperCase();
  const prefix = empCodePrefix($("emdBranch").value, $("emdPosition").value);
  if (!prefix || (!adding && /\d/.test(cur))) { hint.replaceChildren(); return; }   // editing: only a code with no number yet
  const next = empNextCode(prefix);
  if (adding && (!/\d/.test(cur) || cur === box.dataset.suggested)) {   // empty, just "SB-PD", or our own earlier suggestion
    box.value = next;
    box.dataset.suggested = next;
  }
  hint.replaceChildren(el("span", { class: "muted", text: `รหัสถัดไป (${prefix}): ` }),
    box.value.trim().toUpperCase() === next ? el("b", { text: next })
      : el("button", { class: "linkbtn small", type: "button", text: `${next} — ใช้รหัสนี้`, onclick: () => { box.value = next; box.dataset.suggested = next; empSuggestCode(); } }));
}

async function openEmpDialog(e) {
  const isNew = !e;
  $("empDlgTitle").textContent = isNew ? "เพิ่มพนักงาน" : "แก้ไขข้อมูลพนักงาน";
  $("emdBranch").replaceChildren(...emp.branches.map((b) => el("option", { value: b, text: b })));
  $("emdPosList").replaceChildren(...emp.positions.map((p) => el("option", { value: p })));
  $("emdCode").value = e ? e.code : "";
  $("emdName").value = e ? e.full_name : "";
  $("emdPrefix").value = e ? e.prefix : "";
  $("emdGender").value = e ? e.gender : "";
  $("emdNameHint").textContent = "";
  $("emdNick").value = e ? e.nickname : "";
  $("emdBranch").value = e ? e.branch : (emp.branches[0] || "");
  $("emdPosition").value = e ? e.position : "";
  $("emdStart").value = e && e.start_date ? e.start_date : "";
  $("emdStart").max = todayISO();
  $("emdStartCap").textContent = dateCaption($("emdStart").value);
  $("emdPhone").value = e ? e.phone : "";
  $("emdNotes").value = e ? e.notes : "";
  $("emdProb").value = e && e.probation_end ? e.probation_end : "";
  $("emdProbCap").textContent = dateCaption($("emdProb").value);
  $("emdPay").value = e ? e.pay_group : "company";
  $("emdRate").value = "";
  $("emdRateRow").hidden = !!e;                              // a rate of someone already here is changed on their page ("+ ปรับค่าจ้าง")
  showErr("emdError", "");
  $("emdSave").dataset.id = e ? e.id : "";
  $("emdCode").dataset.suggested = "";
  empSuggestCode();
  $("empDialog").showModal();
}

async function saveEmployee() {
  const id = $("emdSave").dataset.id;
  const body = {
    code: $("emdCode").value, full_name: $("emdName").value, prefix: $("emdPrefix").value, gender: $("emdGender").value, nickname: $("emdNick").value, branch: $("emdBranch").value, position: $("emdPosition").value,
    start_date: $("emdStart").value || null, phone: $("emdPhone").value, notes: $("emdNotes").value, probation_end: $("emdProb").value || "", pay_group: $("emdPay").value,
  };
  $("emdSave").disabled = true;
  try {
    const saved = await api(id ? `/api/employees/${id}` : "/api/employees", jsonOpts(id ? "PATCH" : "POST", body));
    if (!id && $("emdRate").value.trim()) {                  // a new person's first wage, from the day they started (a trial wage while on probation)
      await api(`/api/employees/${saved.id}/rates`, jsonOpts("POST", { daily_rate: $("emdRate").value, effective_from: $("emdStart").value || todayISO(), kind: $("emdProb").value ? "probation" : "normal",
        reason: "เริ่มงาน" }));
    }
    $("empDialog").close();
    emp.loaded = false;
    await empLoad();
    if (id) { emp.current = saved; renderEmployee(); } else goHash(`#employee=${saved.id}`);
  } catch (err) {
    showErr("emdError", err.message);
  } finally {
    $("emdSave").disabled = false;
  }
}

// ------------------------------------------------------------------ เปลี่ยนตำแหน่ง: promote / demote / move, the old position kept (owner, 24 Nov 2026)
function roleHistoryCard(e) {
  const rows = e.role_changes || [];
  return el("section", { class: "card tkcard" }, el("h3", { text: "ประวัติตำแหน่ง" }),
    rows.length ? el("div", { class: "role-hist" }, ...rows.map((r) => el("div", { class: "role-row" },
      el("div", { class: "role-when small muted", text: beDate(r.change_date) }),
      el("div", { class: "role-what" },
        el("span", { text: `${r.from_position || "–"} → ${r.to_position || "–"}` }),
        r.from_branch !== r.to_branch ? el("span", { class: "muted small", text: ` · สาขา ${r.from_branch || "–"} → ${r.to_branch || "–"}` }) : null,
        r.reason ? el("div", { class: "muted small", text: r.reason }) : null),
      el("button", { class: "linkbtn small", type: "button", text: "ลบ", title: "ลบรายการนี้ (บันทึกผิด) — ตำแหน่งปัจจุบันไม่เปลี่ยน", onclick: () => deleteRoleChange(r) }))))
      : el("p", { class: "muted small", text: e.start_date ? `เริ่มงาน ${beDate(e.start_date)} ในตำแหน่ง${e.position ? ` ${e.position}` : "ปัจจุบัน"} — ยังไม่เคยเปลี่ยนตำแหน่ง (กด “เปลี่ยนตำแหน่ง” เพื่อบันทึก)` : "ยังไม่เคยเปลี่ยนตำแหน่ง — กด “เปลี่ยนตำแหน่ง” เพื่อบันทึก ตำแหน่งเดิมจะถูกเก็บไว้ที่นี่" }));
}

function openRoleDialog() {
  const e = emp.current;
  $("emoTitle").textContent = `เปลี่ยนตำแหน่ง — ${empLabel(e)}`;
  $("emoNow").textContent = `ตอนนี้: ${e.position || "ยังไม่ระบุตำแหน่ง"} · สาขา${e.branch} — ตำแหน่งเดิมจะถูกเก็บไว้ใน “ประวัติตำแหน่ง”`;
  const positions = [...new Set([...(emp.positions || []), ...(emp.all || []).map((x) => x.position).filter(Boolean)])];
  fill($("emoPositions"), ...positions.map((p) => el("option", { value: p })));
  $("emoPosition").value = "";
  fill($("emoBranch"), ...(emp.branches || [e.branch]).map((b) => el("option", { value: b, text: b })));
  $("emoBranch").value = e.branch;
  $("emoDate").value = todayISO();
  $("emoDateCap").textContent = dateCaption($("emoDate").value);
  $("emoReason").value = "";
  showErr("emoError", "");
  $("empRoleDialog").showModal();
  $("emoPosition").focus();
}

async function submitRoleChange() {
  $("emoSave").disabled = true;
  try {
    emp.current = await api(`/api/employees/${emp.current.id}/role`, jsonOpts("POST", {
      position: $("emoPosition").value, branch: $("emoBranch").value,
      change_date: $("emoDate").value || null, reason: $("emoReason").value }));
    $("empRoleDialog").close();
    emp.loaded = false;
    await empLoad();
    renderEmployee();
  } catch (err) {
    showErr("emoError", err.message);
  } finally {
    $("emoSave").disabled = false;
  }
}

async function deleteRoleChange(r) {
  if (!confirm(`ลบ “${r.kind_text} ${r.from_position || "–"} → ${r.to_position || "–"}” (${beDate(r.change_date)}) ออกจากประวัติ?\n\nใช้เมื่อบันทึกผิดเท่านั้น — ตำแหน่งปัจจุบันจะไม่ถูกเปลี่ยนกลับ (แก้ได้ที่ “แก้ไข”)`)) return;
  try {
    emp.current = await api(`/api/employees/${emp.current.id}/role/${r.id}`, { method: "DELETE" });
    renderEmployee();
  } catch (err) {
    showErr("empDetailError", err.message);
  }
}

// ------------------------------------------------------------------ leaving / back / mistake
function openResignDialog() {
  $("emrDate").value = todayISO();
  $("emrDate").max = "";
  $("emrDateCap").textContent = dateCaption($("emrDate").value);
  $("emrReason").value = "";
  showErr("emrError", "");
  $("emrTitle").textContent = `ลาออก — ${empLabel(emp.current)}`;
  $("empResignDialog").showModal();
}

async function submitResign() {
  $("emrSave").disabled = true;
  try {
    emp.current = await api(`/api/employees/${emp.current.id}/resign`, jsonOpts("POST", { end_date: $("emrDate").value || null, reason: $("emrReason").value }));
    $("empResignDialog").close();
    emp.loaded = false;
    await empLoad();
    renderEmployee();
  } catch (err) {
    showErr("emrError", err.message);
  } finally {
    $("emrSave").disabled = false;
  }
}

async function reinstateEmployee() {
  if (!confirm(`ให้ ${empLabel(emp.current)} กลับเข้าทำงาน? (ล้างวันที่และเหตุผลที่ลาออก — ประวัติอื่นยังอยู่)`)) return;
  try {
    emp.current = await api(`/api/employees/${emp.current.id}/reinstate`, jsonOpts("POST", {}));
    emp.loaded = false;
    await empLoad();
    renderEmployee();
  } catch (err) { showErr("empDetailError", err.message); }
}

async function deleteEmployee() {
  if (!confirm(`ลบ ${empLabel(emp.current)} ออกจากระบบ?\n\nใช้เฉพาะกรณีเพิ่มผิด — ถ้าเป็นคนที่ลาออกจริง ให้กด “ลาออก” แทน เพื่อเก็บประวัติไว้`)) return;
  try {
    await api(`/api/employees/${emp.current.id}`, { method: "DELETE" });
    emp.loaded = false;
    goHash("#employees");
  } catch (err) { showErr("empDetailError", err.message); }
}

// ------------------------------------------------------------------ init
function initEmployees() {
  $("emSearch").addEventListener("input", renderEmployees);
  for (const id of ["emBranch", "emPosition", "emGender", "emStatus", "emSort"]) $(id).addEventListener("change", renderEmployees);
  $("emClear").addEventListener("click", clearEmpFilters);
  $("emAdd").addEventListener("click", () => { emp.loaded ? openEmpDialog(null) : empLoad().then((ok) => ok && openEmpDialog(null)); });
  $("emExport").addEventListener("click", exportEmployees);
  $("emBack").addEventListener("click", () => goHash("#employees"));
  $("emdCancel").addEventListener("click", () => $("empDialog").close());
  $("emdSave").addEventListener("click", saveEmployee);
  for (const [id, ev] of [["emdPosition", "input"], ["emdPosition", "change"], ["emdBranch", "change"], ["emdCode", "input"]]) $(id).addEventListener(ev, empSuggestCode);
  // a title typed in front of the name moves to the คำนำหน้า box at once (and the gender follows it)
  $("emdName").addEventListener("input", () => {
    const [title, rest] = empSplitTitle($("emdName").value);
    if (!title) return;
    $("emdPrefix").value = title;
    $("emdGender").value = EMP_GENDER_OF[title];
    $("emdName").value = rest;
    $("emdNameHint").textContent = `แยกคำนำหน้า “${title}” ให้แล้ว — เพศ: ${EMP_GENDER_OF[title]}`;
  });
  $("emdPrefix").addEventListener("change", () => {
    const g = EMP_GENDER_OF[$("emdPrefix").value];
    if (g) $("emdGender").value = g;
    $("emdNameHint").textContent = "";
  });
  bindDateField($("emdStart"), $("emdStartCap"));
  bindDateField($("emdProb"), $("emdProbCap"));
  $("emdProb3").addEventListener("click", () => {
    if (!$("emdStart").value) { showErr("emdError", "ใส่วันเริ่มงานก่อน"); return; }
    showErr("emdError", "");
    $("emdProb").value = addThreeMonths($("emdStart").value);
    $("emdProbCap").textContent = dateCaption($("emdProb").value);
  });
  $("rtCancel").addEventListener("click", () => $("rateDialog").close());
  $("rtSave").addEventListener("click", saveRate);
  bindDateField($("rtFrom"), $("rtFromCap"));
  $("emrCancel").addEventListener("click", () => $("empResignDialog").close());
  $("emrSave").addEventListener("click", submitResign);
  $("emoCancel").addEventListener("click", () => $("empRoleDialog").close());
  $("emoSave").addEventListener("click", submitRoleChange);
  bindDateField($("emoDate"), $("emoDateCap"));
  bindDateField($("emrDate"), $("emrDateCap"));
  $("hrPinSave").addEventListener("click", submitHrPin);
  $("hrPin").addEventListener("keydown", (ev) => { if (ev.key === "Enter") submitHrPin(); });
}
