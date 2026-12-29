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
  emp.from = null;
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
      el("td", { text: empPosText(e) }), el("td", { class: "r", text: e.daily_rate ? `${lnMoney(e.daily_rate)}${e.rate_review ? " ⚑" : ""}` : (e.pay_group === "hq" ? "HQ" : "") }),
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

// reached from another page by a person's name there (เวลาทำงาน, owner 29 Dec 2026): the back button returns to that page, for this
// person only -- any other way in (the list, a link elsewhere) and it is "← พนักงาน" again
function empCameFrom(id, href, label) {
  emp.from = id && href ? { id, href, label } : null;
}
const empBackOf = (from, id) => (from && from.id === id ? { href: from.href, text: `← ${from.label}` } : { href: "#employees", text: "← พนักงาน" });

async function openEmployee(id, part = "") {
  showView("employee");
  if (!emp.from || emp.from.id !== id) emp.from = null;
  const backBtn = $("emBack");
  if (backBtn) backBtn.textContent = empBackOf(emp.from, id).text;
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

// เลขบัตรประชาชน (owner, 27 Dec 2026; app/staff_private.py): the page only learns WHETHER there is one; the number itself is fetched
// when แสดง is pressed and goes away again with ซ่อน or when the page is left. Never printed, never exported.
async function renderEmployeeIdCard(e, shown) {
  const box = $("empIdCard");
  if (!box) return;
  let d;
  try { d = await api(`/api/employees/${e.id}/id-card${shown ? "?show=1" : ""}`); }
  catch (err) { fill(box, el("span", { class: "muted", text: "–" })); return; }
  if (emp.current !== e || !$("empIdCard")) return;
  if (d.unready) { fill(box, el("span", { class: "muted", text: "–" })); return; }
  const edit = el("button", { class: "linkbtn small", type: "button", text: d.has ? "แก้" : "ใส่", onclick: async () => {
    const v = prompt("เลขบัตรประชาชน 13 หลัก (เว้นว่าง = ลบ)", shown && d.id_card ? d.id_card : "");
    if (v === null) return;
    try { await api(`/api/employees/${e.id}/id-card`, jsonOpts("PUT", { id_card: v.trim() })); renderEmployeeIdCard(e, false); }
    catch (err) { alert(err.message); }
  } });
  if (!d.has) { fill(box, el("span", { class: "muted", text: "ยังไม่มี " }), edit); return; }
  const text = shown && d.id_card ? d.id_card.replace(/^(\d)(\d{4})(\d{5})(\d{2})(\d)$/, "$1 $2 $3 $4 $5") : "• •••• ••••• •• •";
  fill(box, el("span", { text: `${text} ` }),
    el("button", { class: "linkbtn small", type: "button", text: shown ? "ซ่อน" : "แสดง", onclick: () => renderEmployeeIdCard(e, !shown) }), " ", edit);
}

function renderEmployee() {
  const e = emp.current;
  const off = e.status === "resigned";
  fill($("empHead"),
    el("div", { class: "tk-title" }, el("span", { class: "tk-no", text: e.code }), el("span", { class: "tk-plate", text: e.display_name }), e.nickname ? el("span", { class: "muted", text: `(${e.nickname})` }) : null),
    el("div", { class: "tk-sub muted", text: [e.branch ? `สาขา${e.branch}` : "", e.position].filter(Boolean).join(" · ") }),
    el("div", { class: "tk-badges" }, off ? el("span", { class: "badge", text: "ลาออกแล้ว" }) : el("span", { class: "badge ok", text: "ทำงานอยู่" }),
      e.position ? el("span", { class: "badge shop", text: e.position }) : null, e.spare ? el("span", { class: "badge", text: "สแปร์" }) : null));
  const btn = (text, onclick, cls = "") => el("button", { class: `btn${cls ? ` ${cls}` : ""}`, type: "button", text, onclick });
  fill($("empActions"), off ? btn("กลับเข้าทำงาน", reinstateEmployee) : btn("ลาออก", openResignDialog), btn("ลบ (เพิ่มผิด)", deleteEmployee, "danger"),
    off ? null : btn("เปลี่ยนตำแหน่ง", openRoleDialog), btn("แก้ไข", () => openEmpDialog(e), "primary"));
  const card = (title, ...rows) => el("section", { class: "card tkcard" }, el("h3", { text: title }), ...rows.filter(Boolean));
  const soon = (title, text) => el("section", { class: "card tkcard hsoon" }, el("div", { class: "hsoon-tag", text: "เร็วๆ นี้" }), el("h3", { text: title }), el("p", { class: "muted small", text }));
  fill($("empBody"),
    card("ข้อมูลพนักงาน", kvAll("รหัส", e.code), kvAll("คำนำหน้า", e.prefix), kvAll("ชื่อ-สกุล", e.full_name), kvAll("เพศ", e.gender), kvAll("ชื่อเล่น", e.nickname), kvAll("สาขา", e.branch), kvAll("ตำแหน่ง/แผนก", e.position),
      kvAll("เบอร์โทร", "", e.phone ? el("span", { class: "kv-v" }, el("span", { text: `${e.phone} ` }), callLink(e.phone, "", true)) : null),
      kvAll("คนขับในระบบรถ", e.driver_name),
      kvAll("เลขบัตรประชาชน", "", el("span", { class: "kv-v", id: "empIdCard" }, el("span", { class: "muted", text: "…" })))),
    card("การทำงาน", kvAll("สถานะ", off ? "ลาออกแล้ว" : "ทำงานอยู่"),
      kvAll("กะ / เวลาทำงาน", empShiftText(e)),
      kvAll("วันเริ่มงาน", e.start_date ? beDate(e.start_date) : ""),
      kvAll("อายุงาน", tenure(e.start_date, off ? e.end_date : null) + (off ? "" : e.start_date ? " (ถึงวันนี้)" : "")),
      off || e.end_date ? kvAll("วันที่ลาออก", e.end_date ? beDate(e.end_date) : "") : null, off ? kvAll("เหตุผล", e.end_reason) : null, kvAll("หมายเหตุ", e.notes)),
    roleHistoryCard(e),
    el("section", { class: "card tkcard" }, el("h3", { text: "ค่าจ้าง / ทดลองงาน" }), el("div", { id: "empRatesBox" }, el("p", { class: "muted small", text: "กำลังโหลด…" }))),
    el("section", { class: "card tkcard" }, el("h3", { text: "เงินกู้ / หักเงินเดือน" }), el("div", { id: "empLoansBox" }, el("p", { class: "muted small", text: "กำลังโหลด…" }))),
    el("section", { class: "card tkcard" }, el("h3", { text: "ใบเตือน / บันทึกข้อความ" }), el("div", { id: "empDocsBox" }, el("p", { class: "muted small", text: "กำลังโหลด…" }))),
    /ขับรถ|พขร/.test(e.position || "") ? el("section", { class: "card tkcard" }, el("h3", { text: "ใบขับขี่" }), el("div", { id: "empLicBox" }, el("p", { class: "muted small", text: "กำลังโหลด…" }))) : null,
    el("section", { class: "card tkcard emp-pay" }, el("h3", { text: "เงินเดือนรายเดือน" }), el("div", { id: "empPayBox" }, el("p", { class: "muted small", text: "กำลังโหลด…" }))));
  return Promise.allSettled([renderEmployeeLoans(e), renderEmployeeDocs(e), renderEmployeeRates(e), renderEmployeeIdCard(e),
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

// The pay month (26th - 25th) a day is in: { month: "2026-12", start, end }. Pure (Node tests).
function ratePeriod(iso) {
  const [y, m, d] = iso.split("-").map(Number), two = (n) => String(n).padStart(2, "0");
  const i = y * 12 + (m - 1) + (d >= 26 ? 1 : 0), key = (n) => `${Math.floor(n / 12)}-${two((n % 12) + 1)}`;
  return { month: key(i), start: `${key(i - 1)}-26`, end: `${key(i)}-25` };
}
function rateBack(iso, days) {
  const [y, m, d] = iso.split("-").map(Number), x = new Date(Date.UTC(y, m - 1, d - days));
  return x.toISOString().slice(0, 10);
}
// What a new wage's start date means for pay, said under the date (owner, 29 Dec 2026, SB-PD004: 350 started 29/12 and the 12/2026 pay kept
// 120): { text, warn }. warn: a pay month that ended in the last 10 days, still being paid, keeps the old wage -- or part of the
// month the wage starts in does. was = the wage of today, or null. Pure (Node tests).
function rateStartSay(from, today, was) {
  if (!/^20\d\d-\d\d-\d\d$/.test(from || "")) return null;
  const day = (iso) => iso.split("-").reverse().join("/");
  const p = ratePeriod(from), paying = ratePeriod(rateBack(today, 10)), old = was == null ? "" : ` ${lnMoney(was)}`;
  const say = [`เริ่มนับในงวด ${beMonth(p.month)} (${day(p.start)} - ${day(p.end)})`];
  let warn = false;
  if (was != null && from > p.start) { say.push(`วันก่อน ${day(from)} ในงวดนี้ยังคิดค่าแรงเดิม${old}`); warn = true; }
  if (was != null && paying.end < today && paying.end < from) { say.unshift(`งวด ${beMonth(paying.month)} (ถึง ${day(paying.end)}) ไม่เปลี่ยน ยังคิดค่าแรงเดิม${old}`); warn = true; }
  return { text: say.join("\n"), warn };
}
function rateFromDraw() {
  const v = $("rateFrom").value, x = rateStartSay(v, todayISO(), emp.rateWas);
  $("rateFromSay").hidden = !x;
  $("rateFromSay").textContent = x ? x.text : "";
  $("rateFromSay").classList.toggle("warn", !!(x && x.warn));
  $("rateQuick").querySelectorAll("button").forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.day === v)));
}

function openRateDialog(person, d) {
  emp.rateFor = person;
  $("rtTitle").textContent = `ปรับค่าจ้าง — ${person.display_name}`;
  $("rtRate").value = d.current ? d.current.daily_rate : "";
  // no date is filled in: today by itself put a raise after the pay month it was meant for. One press for a pay month's first day.
  emp.rateWas = d.current ? d.current.daily_rate : null;
  const now = ratePeriod(todayISO()), last = ratePeriod(rateBack(now.start, 1)), dm = (iso) => iso.split("-").reverse().join("/");
  fill($("rateQuick"), ...[[last.start, `ต้นงวด ${beMonth(last.month)}`], [now.start, `ต้นงวด ${beMonth(now.month)}`], [todayISO(), "วันนี้"]].map(([day, label]) =>
    el("button", { class: "btn small", type: "button", "data-day": day, text: `${label} (${dm(day).slice(0, 5)})`, onclick: () => {
      $("rateFrom").value = day;
      $("rateFromCap").textContent = dateCaption(day);
      rateFromDraw();
    } })));
  $("rateFrom").value = "";
  $("rateFrom").max = "";
  $("rateFromCap").textContent = dateCaption($("rateFrom").value);
  $("rtKind").value = d.probation && d.probation.on ? "probation" : "normal";
  $("rtReason").value = "";
  $("rtMemo").value = "";
  $("rtReview").checked = false;
  $("rtReviewNote").value = "";
  showErr("rateError", "");
  rateFromDraw();
  $("rateDialog").showModal();
}

async function saveRate() {
  const p = emp.rateFor;
  if (!$("rateFrom").value) { showErr("rateError", "ใส่วันที่เริ่มใช้"); $("rateFrom").focus(); return; }          // never today by silence
  $("rtSave").disabled = true;
  try {
    await api(`/api/employees/${p.id}/rates`, jsonOpts("POST", { daily_rate: $("rtRate").value, effective_from: $("rateFrom").value, kind: $("rtKind").value, reason: $("rtReason").value,
      memo_ref: $("rtMemo").value, review: $("rtReview").checked, review_note: $("rtReviewNote").value }));
    $("rateDialog").close();
    emp.loaded = false;
    await empLoad();
    renderEmployeeRates(p);
  } catch (err) { showErr("rateError", err.message); } finally { $("rtSave").disabled = false; }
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
  const prefix = empCodePrefix($("emdBranch").value, empPos());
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

// ---- the shift and the usual daily rate (owner, 11 Dec 2026: "choose which shift they are ... suggest the daily rate from the position
// just in case I forget"): /api/employees/form-hints, asked once per visit -- the shift times people use by branch and position, the
// usual rate by branch, position and kind
const EMP_FREE = ["เด็กรถ", "พนักงานขับรถ"];          // as app/attendance.py FREE_HOURS: no shift
const empIsFree = (pos) => EMP_FREE.some((p) => String(pos || "").startsWith(p));
const empMin = (hm) => { const m = /^(\d{1,2}):(\d{2})/.exec(hm || ""); return m ? Number(m[1]) * 60 + Number(m[2]) : null; };
function empShiftWord(start) {
  const h = Math.floor((empMin(start) || 0) / 60);
  return h < 4 ? "กะเที่ยงคืน" : h < 12 ? "กะกลางวัน" : h < 20 ? "กะบ่าย" : "กะกลางคืน";
}
function empShiftHours(start, end) {
  const a = empMin(start), b = empMin(end);
  if (a == null || b == null || a === b) return "";
  const m = (b - a + 1440) % 1440;
  return `${Math.floor(m / 60)}${m % 60 ? `:${String(m % 60).padStart(2, "0")}` : ""} ชม.`;
}
async function empLoadHints() {
  if (emp.hints) return emp.hints;
  try { emp.hints = await api("/api/employees/form-hints"); } catch (err) { emp.hints = null; }
  return emp.hints;
}
// ตำแหน่ง is a list (owner, 18 Dec 2026: "for position, it should be a dropdown"): the usual positions and any other in use; ตำแหน่งอื่น…
// opens a box for one that is not on it yet (it joins the list once someone holds it)
const EMP_POS_OTHER = "__other";
function empFillPositions(sel, other, current, blank) {
  const list = [...new Set([...(emp.positions || []), ...(current ? [current] : [])])];
  sel.replaceChildren(el("option", { value: "", text: blank }), ...list.map((p) => el("option", { value: p, text: p })),
    el("option", { value: EMP_POS_OTHER, text: "ตำแหน่งอื่น…" }));
  sel.value = current || "";
  other.value = "";
  other.hidden = true;
}
function empPosPicked(sel, other) {
  other.hidden = sel.value !== EMP_POS_OTHER;
  if (!other.hidden) other.focus();
}
const empPosOf = (sel, other) => (sel.value === EMP_POS_OTHER ? other.value.trim() : sel.value);
const empPos = () => empPosOf($("emdPosition"), $("emdPosOther"));
// สแปร์ (owner, 22 Dec 2026: "from now use สแปร์ only"): a tick for a พนักงานขับรถ who stands in for whoever is off -- a mark beside the
// position, which stays as it is (pay goes by the position); the tick is offered only for a driver
const empIsDriverPos = (pos) => String(pos || "").startsWith("พนักงานขับรถ");
function empSpareRow() {
  const on = empIsDriverPos(empPos());
  $("emdSpareRow").hidden = !on;
  if (!on) $("emdSpare").checked = false;
}
const empPosText = (e) => (e.spare ? `${e.position} · สแปร์` : e.position);

// the กะ choices (owner, 18 Dec 2026: "it should choose for me"): a role with named shifts offers them (Saraburi ผลิต กลางวัน / กลางคืน /
// โรงซอง, หัวหน้างาน and ผู้ช่วย เช้า / บ่าย / ดึก), Kaeng Khoi ผลิต its two teams (กะอาเล / กะขนม, day and night swapping on the 1st and the
// 16th); any other role the shift times people of it use (most common first). Then any time of this person's own, and ตั้งเวลาเอง. A new
// person of a role with only one shift gets it straight away.
function empNamedOf(br, pos) {
  return (emp.hints && emp.hints.named && emp.hints.named[br] && emp.hints.named[br][pos]) || { named: [], teams: [] };
}
const empDM = (iso) => (iso ? `${iso.slice(8, 10)}/${iso.slice(5, 7)}` : "");
const empTeamText = (t) => `${t.name} — ตอนนี้กะ${t.when} ${t.start}–${t.end} (ถึง ${empDM(t.until)} แล้วสลับ)`;
function empFillShift(keepStart, keepEnd, keepName, onlyOffered = false) {
  const pos = empPos(), br = $("emdBranch").value;
  const free = empIsFree(pos);
  $("emdShiftRow").hidden = free;
  $("emdShiftFree").hidden = !free;
  if (free) return;
  const named = empNamedOf(br, pos);
  const h = (emp.hints && emp.hints.shifts && emp.hints.shifts[br]) || {};
  const used = h[pos] || [];
  const count = (a, b) => (used.find((p) => p.start === a && p.end === b) || {}).count || 0;
  const label = (name, a, b, n) => `${name || empShiftWord(a)} ${a}–${b} (${empShiftHours(a, b)})${n ? ` · ${n} คนใช้เวลานี้` : ""}`;
  const choices = [];                                      // [value, text]
  if (named.teams.length) {
    for (const t of named.teams) choices.push([`team:${t.name}`, empTeamText(t)]);
  } else if (named.named.length) {
    const times = (n) => named.named.filter((x) => x.start === n.start && x.end === n.end).length;   // โรงซอง กะกลางวัน shares กะกลางวัน's hours
    for (const n of named.named) choices.push([`n:${n.name}`, label(n.name, n.start, n.end, times(n) > 1 ? 0 : count(n.start, n.end))]);
  } else {
    for (const p of (used.length ? used : h["*"] || [])) choices.push([`${p.start}-${p.end}`, label("", p.start, p.end, p.count)]);
  }
  const byTimes = named.named.find((n) => n.start === keepStart && n.end === keepEnd);
  const keepNamed = named.named.find((n) => n.name === keepName && n.start === keepStart && n.end === keepEnd) || byTimes;
  let keep = keepName && named.teams.some((t) => t.name === keepName) ? `team:${keepName}` : keepNamed ? `n:${keepNamed.name}`
    : keepStart && keepEnd ? `${keepStart}-${keepEnd}` : "";
  const offered = choices.some(([v]) => v === keep);
  if (onlyOffered && !offered) keep = "";                 // a new role or branch: the old choice stays only if the new one offers it
  else if (keep && !offered) choices.unshift([keep, `${label("", keepStart, keepEnd, 0)} — เวลาของคนนี้`]);
  const sel = $("emdShift");
  sel.replaceChildren(el("option", { value: "", text: "— ไม่กำหนด (ใช้เวลากะปกติของสาขา) —" }),
    ...choices.map(([value, text]) => el("option", { value, text })),
    named.teams.length ? null : el("option", { value: "own", text: "ตั้งเวลาเอง…" }));
  const adding = !$("emdSave").dataset.id;
  sel.value = keep || (adding && choices.length === 1 && (named.named.length || named.teams.length || used.length === 1) ? choices[0][0] : "");
  empShiftChanged();
}
function empShiftChanged() {
  const v = $("emdShift").value;
  $("emdShiftOwn").hidden = v !== "own";
  const team = v.startsWith("team:");
  const t = empShiftTimes(v);
  if (t) { $("emdShiftStart").value = t[0]; $("emdShiftEnd").value = t[1]; }
  const [a, b] = v === "own" ? [$("emdShiftStart").value, $("emdShiftEnd").value] : t || ["", ""];
  $("emdShiftCap").textContent = team ? "สลับกลางวัน / กลางคืนทุกวันที่ 1 และ 16 ของเดือน" : a && b ? `เข้า ${a} เลิก ${b} = ${empShiftHours(a, b)}` : v === "own" ? "ใส่เวลาเข้าและเลิกกะ" : "";
}
// {name, start, end} to save (null: the role has no shift)
function empShiftValue() {
  if ($("emdShiftRow").hidden) return null;
  const v = $("emdShift").value;
  if (!v) return { name: "", start: "", end: "" };
  if (v.startsWith("team:")) return { name: v.slice(5), start: "", end: "" };
  const [a, b] = v !== "own" && empShiftTimes(v) || [$("emdShiftStart").value, $("emdShiftEnd").value];   // a choice of the old branch / role: its times
  const n = v.startsWith("n:") && empShiftTimes(v) ? v.slice(2) : (empNamedOf($("emdBranch").value, empPos()).named.find((x) => x.start === a && x.end === b) || {}).name;
  return { name: n || "", start: a, end: b };
}
// the times of a choice: "08:00-20:00", or a named shift "n:กะกลางวัน" (null: none, a team, ตั้งเวลาเอง)
function empShiftTimes(v) {
  if (v.startsWith("n:")) {
    const n = empNamedOf($("emdBranch").value, empPos()).named.find((x) => x.name === v.slice(2));
    return n ? [n.start, n.end] : null;
  }
  return /^\d\d:\d\d-\d\d:\d\d$/.test(v) ? v.split("-") : null;
}
// the กะ line on the person's page
function empShiftText(e) {
  if (empIsFree(e.position)) return "เวลาไม่แน่นอน (ไม่ตั้งกะ)";
  if (e.shift_now) return `${empTeamText({ name: e.shift_name, ...e.shift_now })}`;
  if (e.shift_start && e.shift_end) return `${e.shift_name || empShiftWord(e.shift_start)} ${e.shift_start}–${e.shift_end} (${empShiftHours(e.shift_start, e.shift_end)})`;
  return "ไม่กำหนด (ใช้เวลากะปกติของสาขา)";
}
// the usual daily rate of this branch and position (a trial wage while on probation), filled in for a new person unless typed over
function empRateHint() {
  const box = $("emdRate"), hint = $("emdRateHint");
  if ($("emdRateRow").hidden) { hint.replaceChildren(); return; }
  const pos = empPos(), br = $("emdBranch").value;
  const r = emp.hints && emp.hints.rates && emp.hints.rates[br] && emp.hints.rates[br][pos];
  if (!r || (!r.normal && !r.probation)) { hint.textContent = pos ? `ยังไม่มีค่าแรงของ ${pos} ${br} ให้เทียบ` : ""; return; }
  const prob = !!$("emdProb").value;
  const want = prob ? (r.probation || r.normal) : (r.normal || r.probation);
  if (!box.value.trim() || box.value === box.dataset.suggested) { box.value = String(want); box.dataset.suggested = String(want); }
  hint.textContent = `ค่าแรงปกติของ ${pos} ${br}: ${lnMoney(r.normal || want)} บาท/วัน${r.probation ? ` · ทดลองงาน ${lnMoney(r.probation)}` : ""}` +
    (box.value === box.dataset.suggested ? " — ใส่ให้แล้ว แก้ได้" : "");
}

async function openEmpDialog(e) {
  const isNew = !e;
  $("empDlgTitle").textContent = isNew ? "เพิ่มพนักงาน" : "แก้ไขข้อมูลพนักงาน";
  $("emdBranch").replaceChildren(...emp.branches.map((b) => el("option", { value: b, text: b })));
  $("emdCode").value = e ? e.code : "";
  $("emdName").value = e ? e.full_name : "";
  $("emdPrefix").value = e ? e.prefix : "";
  $("emdGender").value = e ? e.gender : "";
  $("emdNameHint").textContent = "";
  $("emdNick").value = e ? e.nickname : "";
  $("emdBranch").value = e ? e.branch : (emp.branches[0] || "");
  empFillPositions($("emdPosition"), $("emdPosOther"), e ? e.position : "", "— เลือกตำแหน่ง —");
  $("emdSpare").checked = !!(e && e.spare);
  empSpareRow();
  $("emdStart").value = e && e.start_date ? e.start_date : "";
  $("emdStart").max = todayISO();
  $("emdStartCap").textContent = dateCaption($("emdStart").value);
  $("emdEndRow").hidden = isNew;                             // the leaving date: corrected here on someone already on the list (owner, 25 Dec 2026)
  $("emdEnd").value = e && e.end_date ? e.end_date : "";
  $("emdEnd").dataset.was = $("emdEnd").value;
  $("emdEndCap").textContent = dateCaption($("emdEnd").value);
  $("emdPhone").value = e ? e.phone : "";
  $("emdNotes").value = e ? e.notes : "";
  $("emdProb").value = e && e.probation_end ? e.probation_end : "";
  $("emdProbCap").textContent = dateCaption($("emdProb").value);
  $("emdPay").value = e ? e.pay_group : "company";
  $("emdRate").value = "";
  $("emdRate").dataset.suggested = "";
  $("emdRateRow").hidden = !!e;                              // a rate of someone already here is changed on their page ("+ ปรับค่าจ้าง")
  $("emdShiftStart").value = e && e.shift_start ? e.shift_start : "";
  $("emdShiftEnd").value = e && e.shift_end ? e.shift_end : "";
  empFillShift(e && e.shift_start, e && e.shift_end, e && e.shift_name);
  $("emdRateHint").replaceChildren();
  showErr("emdError", "");
  $("emdSave").dataset.id = e ? e.id : "";
  $("emdCode").dataset.suggested = "";
  empSuggestCode();
  $("empDialog").showModal();
  if (!emp.hints) await empLoadHints();                     // the suggestions come a moment later the first time
  if ($("empDialog").open && $("emdSave").dataset.id === (e ? e.id : "")) { empFillShift(e && e.shift_start, e && e.shift_end, e && e.shift_name); empRateHint(); }
  else empRateHint();
}

async function saveEmployee() {
  const id = $("emdSave").dataset.id;
  const body = {
    code: $("emdCode").value, full_name: $("emdName").value, prefix: $("emdPrefix").value, gender: $("emdGender").value, nickname: $("emdNick").value, branch: $("emdBranch").value, position: empPos(),
    start_date: $("emdStart").value || null, phone: $("emdPhone").value, notes: $("emdNotes").value, probation_end: $("emdProb").value || "", pay_group: $("emdPay").value,
    spare: $("emdSpare").checked,
  };
  if (id && $("emdEnd").value !== $("emdEnd").dataset.was) body.end_date = $("emdEnd").value || null;   // sent only when it was changed
  const shift = empShiftValue();
  if (shift) Object.assign(body, { shift_name: shift.name, shift_start: shift.start, shift_end: shift.end });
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
  empFillPositions($("emoPosition"), $("emoPosOther"), "", "— เลือกตำแหน่งใหม่ —");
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
      position: empPosOf($("emoPosition"), $("emoPosOther")), branch: $("emoBranch").value,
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
  $("emrDate").value = (emp.current && emp.current.end_date) || todayISO();   // a last day already written in แก้ไข is offered first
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
  $("emBack").addEventListener("click", () => goHash(emp.from ? emp.from.href : "#employees"));     // openEmployee lets go of a `from` that is not this person's
  $("emdCancel").addEventListener("click", () => $("empDialog").close());
  $("emdSave").addEventListener("click", saveEmployee);
  $("emdPosition").addEventListener("change", () => empPosPicked($("emdPosition"), $("emdPosOther")));
  $("emoPosition").addEventListener("change", () => empPosPicked($("emoPosition"), $("emoPosOther")));
  for (const [id, ev] of [["emdPosition", "change"], ["emdPosOther", "input"], ["emdBranch", "change"], ["emdCode", "input"]]) $(id).addEventListener(ev, empSuggestCode);
  for (const [id, ev] of [["emdPosition", "change"], ["emdPosOther", "input"]]) $(id).addEventListener(ev, empSpareRow);
  // a new position or branch: its shifts and its usual rate (the shift chosen is kept when it is one of the new choices)
  for (const [id, ev] of [["emdPosition", "change"], ["emdPosOther", "change"], ["emdBranch", "change"]]) $(id).addEventListener(ev, () => {
    const cur = empShiftValue();
    empFillShift(cur && cur.start, cur && cur.end, cur && cur.name, true);
    empRateHint();
  });
  $("emdPosOther").addEventListener("input", empRateHint);
  $("emdProb").addEventListener("change", empRateHint);
  $("emdRate").addEventListener("input", empRateHint);
  $("emdShift").addEventListener("change", empShiftChanged);
  for (const id of ["emdShiftStart", "emdShiftEnd"]) $(id).addEventListener("input", empShiftChanged);
  // a title typed in front of the name moves to the คำนำหน้า box at once (and the gender follows it)
  $("emdName").addEventListener("input", () => {
    const [title, rest] = empSplitTitle($("emdName").value);
    if (!title) return;
    $("emdPrefix").value = title;
    $("emdGender").value = EMP_GENDER_OF[title];
    $("emdName").value = rest;
    $("emdNameHint").textContent = `แยกคำนำหน้า “${title}” ให้แล้ว — เพศ: ${EMP_GENDER_OF[title]}`;
  });
  // a Burmese name in brackets ("ชมพู่(Mr.SU SU AUNG)") goes to ชื่อเล่น as "Su Su Aung" -- as the server does (employees.split_english)
  $("emdName").addEventListener("change", () => {
    const m = /^(.*?[^\s(\-])[\s\-]*\(\s*(?:(?:mrs|miss|ms|mr)(?:\.\s*|\s+))?([A-Za-z][A-Za-z .'\-]*?)[\s.]*\)?\s*$/i.exec($("emdName").value.trim());
    if (!m || !/[\u0e00-\u0e7f]/.test(m[1]) || $("emdNick").value.trim()) return;
    const en = m[2].trim().split(/\s+/).map((w) => w.charAt(0).toUpperCase() + w.slice(1).toLowerCase()).join(" ");
    $("emdName").value = m[1].replace(/[\s-]+$/, "");
    $("emdNick").value = en;
    $("emdNameHint").textContent = `ย้ายชื่อภาษาอังกฤษ “${en}” ไปที่ชื่อเล่นให้แล้ว`;
  });
  $("emdPrefix").addEventListener("change", () => {
    const g = EMP_GENDER_OF[$("emdPrefix").value];
    if (g) $("emdGender").value = g;
    $("emdNameHint").textContent = "";
  });
  bindDateField($("emdStart"), $("emdStartCap"));
  bindDateField($("emdProb"), $("emdProbCap"));
  bindDateField($("emdEnd"), $("emdEndCap"));
  $("emdProb3").addEventListener("click", () => {
    if (!$("emdStart").value) { showErr("emdError", "ใส่วันเริ่มงานก่อน"); return; }
    showErr("emdError", "");
    $("emdProb").value = addThreeMonths($("emdStart").value);
    $("emdProbCap").textContent = dateCaption($("emdProb").value);
    empRateHint();
  });
  $("rtCancel").addEventListener("click", () => $("rateDialog").close());
  $("rtSave").addEventListener("click", saveRate);
  bindDateField($("rateFrom"), $("rateFromCap"));
  for (const e of ["input", "change"]) $("rateFrom").addEventListener(e, rateFromDraw);
  $("emrCancel").addEventListener("click", () => $("empResignDialog").close());
  $("emrSave").addEventListener("click", submitResign);
  $("emoCancel").addEventListener("click", () => $("empRoleDialog").close());
  $("emoSave").addEventListener("click", submitRoleChange);
  bindDateField($("emoDate"), $("emoDateCap"));
  bindDateField($("emrDate"), $("emrDateCap"));
  $("hrPinSave").addEventListener("click", submitHrPin);
  $("hrPin").addEventListener("keydown", (ev) => { if (ev.key === "Enter") submitHrPin(); });
}
