"use strict";

// แบบฟอร์ม (#forms[/YYYY-MM]), owner, 7 Dec 2026 ("I think we're gonna have to have a download page for the forms we use in this
// company"): the one place to get the company's paper forms.
//   * ใบลงเวลา ผลิต สระบุรี is made here for a chosen pay month from IceBox's own list (app/forms.py: the slips' roll-call list, so the
//     printed slips and the roll call agree) -- full code, period written in, two slips an A4 sheet; a blank-name version for new hires;
//     a few people only (a lost slip). Its routes are under /api/attendance: whoever may open เวลาทำงาน, behind the same PIN.
//   * The other forms IceBox already makes link to where they are made; each keeps its own menu (shown greyed with the menu it needs).
// The print comes back as an HTML file: written into a new window to print, or saved as a file.

const fm_ = { data: null, month: null, slip: null, seq: 0, picked: new Set(), blank: 1, pickOpen: false,
  signMonth: null, check: null, checkMonth: null, checkFields: null, checkSeq: 0 };
const FM_MAX_BLANK = 10;               // blank-name sheets in one print (app/forms.py MAX_BLANK)

const fmHeaders = () => ({ "X-App-Token": state.token, ...(hrPinValue() ? { "X-HR-Pin": hrPinValue() } : {}) });
// the print is written into another window (or saved): its font paths must still reach this site
const fmWithBase = (html) => html.replace("<head>", `<head><base href="${location.origin}/">`);

// ------------------------------------------------------------------ open / load
async function openForms(sub = "") {
  showView("forms");
  showErr("fmError", "");
  if (/^\d{4}-\d{2}$/.test(sub || "")) fm_.month = sub;
  const seq = ++fm_.seq;
  if (!fm_.data) fill($("fmBody"), el("p", { class: "muted", text: "กำลังโหลด…" }));
  let d;
  try { d = await api("/api/forms"); }
  catch (err) { if (seq === fm_.seq) { fill($("fmBody"), null); showErr("fmError", `โหลดไม่สำเร็จ: ${err.message}`); } return; }
  if (seq !== fm_.seq) return;
  fm_.data = d;
  if (!fm_.month || !(d.months || []).some((m) => m.month === fm_.month)) fm_.month = d.month;
  fmRender();
  if (fmCheckForm().can) fmLoadCheck();
  if (fmSlipForm().can) await fmLoadSlip();
}

const fmSlipForm = () => (fm_.data.forms || []).find((f) => f.key === "timeslip") || { can: false };

async function fmLoadSlip() {
  const seq = fm_.seq, month = fm_.month;
  fm_.slip = { loading: true };
  fmRenderSlip();
  try { fm_.slip = await api(`/api/attendance/forms/timeslip?month=${encodeURIComponent(month)}`); }
  catch (err) { fm_.slip = err.status === 423 ? { locked: true } : { error: err.message }; }
  if (seq !== fm_.seq || month !== fm_.month) return;
  fm_.picked = new Set([...fm_.picked].filter((id) => (fm_.slip.people || []).some((p) => p.employee_id === id)));
  fmRenderSlip();
}

function fmGoMonth(month) {
  if (!month || month === fm_.month) return;
  fm_.month = month;
  fm_.picked = new Set();
  history.replaceState(null, "", `#forms/${month}`);                  // a reload keeps the month
  fmLoadSlip();
}

// ------------------------------------------------------------------ the page
function fmRender() {
  const others = (fm_.data.forms || []).filter((f) => !["timeslip", "check", "signin"].includes(f.kind));
  fill($("fmBody"),
    el("section", { class: "card fm-card", id: "fmSlip" }),
    el("section", { class: "card fm-card", id: "fmSignin" }),
    el("section", { class: "card fm-card", id: "fmCheck" }),
    el("section", { class: "card fm-card" },
      el("h3", { text: "แบบฟอร์มอื่นที่ทำจาก IceBox" }),
      el("p", { class: "muted small", text: "แต่ละอย่างทำในหน้าของมันเอง — กดเพื่อไปหน้านั้น หรือดาวน์โหลดได้เลย" }),
      el("div", { class: "fm-list" }, ...others.map(fmOther))));
  fmRenderSlip();
  fmRenderSignin();
  fmRenderCheck();
}

function fmOther(f) {
  let act;
  if (!f.can) act = el("span", { class: "muted small", text: `ต้องมีเมนู “${f.needs}”` });
  else if (f.kind === "xlsx") act = el("span", { class: "fm-acts" },
    el("button", { class: "btn small", type: "button", text: "ดาวน์โหลด Excel", onclick: (e) => fmDownload(f.url, f.file, e.currentTarget) }),
    f.hash ? el("button", { class: "btn small fm-quiet", type: "button", text: "ไปที่หน้า", onclick: () => goHash(f.hash) }) : null);
  else act = el("button", { class: "btn small", type: "button", text: "ไปที่หน้า", onclick: () => goHash(f.hash) });
  return el("div", { class: `fm-row${f.can ? "" : " off"}` },
    el("div", { class: "fm-what" }, el("b", { text: f.title }), el("span", { class: "muted small", text: f.what })), act);
}

function fmRenderSlip() {
  const box = $("fmSlip");
  if (!box || !fm_.data) return;
  const f = fmSlipForm(), s = fm_.slip || {};
  const head = el("div", { class: "fm-shead" }, el("h3", { text: f.title || "ใบลงเวลา ผลิต สระบุรี" }), el("span", { class: "muted small", text: f.what || "" }));
  if (!f.can) return fill(box, head, el("p", { class: "muted small", text: `ต้องมีเมนู “${f.needs || "เวลาทำงาน"}” — ขอเจ้าของเพิ่มเมนูให้` }));
  const sel = el("select", { "aria-label": "งวดเดือน", onchange: (e) => fmGoMonth(e.currentTarget.value) },
    ...(fm_.data.months || []).map((m) => el("option", { value: m.month, text: `${m.label} · ${m.period}`, selected: m.month === fm_.month })));
  const month = el("div", { class: "fm-month" }, el("label", { class: "small", text: "งวด" }), sel);
  if (s.loading) return fill(box, head, month, el("p", { class: "muted", text: "กำลังโหลดรายชื่อ…" }));
  if (s.locked) return fill(box, head, month, fmPinBox());
  if (s.error) return fill(box, head, month, el("p", { class: "error", text: `โหลดรายชื่อไม่สำเร็จ: ${s.error}` }));
  const people = s.people || [];
  const n = fm_.picked.size;
  const q = (extra) => `month=${encodeURIComponent(fm_.month)}${extra}`;
  const only = n ? `&only=${encodeURIComponent([...fm_.picked].join(","))}` : "";
  const blank = el("input", { type: "number", min: "1", max: String(FM_MAX_BLANK), value: String(fm_.blank), class: "fm-num", "aria-label": "จำนวนแผ่นใบเปล่า",
    onchange: (e) => { fm_.blank = Math.min(FM_MAX_BLANK, Math.max(1, parseInt(e.currentTarget.value, 10) || 1)); e.currentTarget.value = String(fm_.blank); } });
  fill(box, head, month,
    el("p", { class: "small", text: `${s.period_text || ""} · ${n ? `เลือก ${n} คน (${Math.ceil(n / 2)} แผ่น)` : `${s.count} คน · ${s.sheets} แผ่น${s.groups_text ? ` (${s.groups_text})` : ""}`}` }),
    el("div", { class: "fm-acts" },
      el("button", { class: "btn primary", type: "button", text: n ? `พิมพ์เฉพาะที่เลือก (${n} คน)` : "พิมพ์ใบลงเวลา", disabled: !people.length,
        title: "เปิดหน้าพิมพ์ — ตั้งเครื่องพิมพ์ ขนาด 100% / ไม่ย่อ แล้วตัดตามเส้นประ", onclick: (e) => fmSlipFile(q(only), true, e.currentTarget) }),
      el("button", { class: "btn", type: "button", text: "ดาวน์โหลดไฟล์", disabled: !people.length, title: "เก็บเป็นไฟล์ .html ไว้เปิดพิมพ์ทีหลัง",
        onclick: (e) => fmSlipFile(q(only), false, e.currentTarget) }),
      el("span", { class: "grow" }),
      el("span", { class: "fm-blank" }, el("span", { class: "small", text: "ใบเปล่า (คนใหม่)" }), blank, el("span", { class: "small", text: "แผ่น" }),
        el("button", { class: "btn small", type: "button", text: "พิมพ์ใบเปล่า", title: "ไม่มีชื่อ เขียนรอบเดือนไว้แล้ว — ให้คนใหม่เขียนรหัสและชื่อเอง",
          onclick: (e) => fmSlipFile(q(`&blank=${fm_.blank}`), true, e.currentTarget) }))),
    people.length ? fmPeople(people) : el("p", { class: "muted small", text: "ไม่มีพนักงานผลิต / เด็กรถ สระบุรี ในงวดนี้ — พิมพ์ใบเปล่าแทน" }));
}

// who gets a slip (the slips' roll call): tick a few to print only theirs (a lost or spoilt slip)
function fmPeople(people) {
  const n = fm_.picked.size;
  const rows = people.map((p) => el("label", { class: "fm-person" },
    el("input", { type: "checkbox", checked: fm_.picked.has(p.employee_id),
      onchange: (e) => { if (e.currentTarget.checked) fm_.picked.add(p.employee_id); else fm_.picked.delete(p.employee_id); fmRenderSlip(); } }),
    el("span", { class: "fm-code", text: p.code }), el("span", { text: p.name }),
    p.position ? el("span", { class: "badge", text: p.position }) : null,
    p.leaving_text ? el("span", { class: "badge warn", text: p.leaving_text }) : null,
    p.start_text ? el("span", { class: "badge", text: p.start_text }) : null));
  return el("details", { class: "fm-pick", open: fm_.pickOpen || n > 0, ontoggle: (e) => { fm_.pickOpen = e.currentTarget.open; } },
    el("summary", { class: "small", text: n ? `เลือกแล้ว ${n} คน — เอาติ๊กออกทั้งหมดเพื่อพิมพ์ทุกคน` : `รายชื่อ ${people.length} คน (ติ๊กเพื่อพิมพ์เฉพาะบางคน)` }),
    n ? el("button", { class: "btn small fm-quiet", type: "button", text: "ล้างที่เลือก", onclick: () => { fm_.picked = new Set(); fmRenderSlip(); } }) : null,
    el("div", { class: "fm-people" }, ...rows));
}

// ------------------------------------------------------------------ ใบลงชื่อ สระบุรี (app/signin_sheet.py, owner 30 Dec 2026)
// kept beside the finger scanner for the day it fails: a pay month's sheets, a file for the drivers and a file for everyone else
function fmRenderSignin() {
  const box = $("fmSignin");
  const f = (fm_.data.forms || []).find((x) => x.kind === "signin");
  if (!box || !f) return;
  const months = fm_.data.months || [];
  if (!months.some((m) => m.month === fm_.signMonth)) fm_.signMonth = fm_.data.month;
  const sel = el("select", { "aria-label": "งวดเดือน", onchange: (e) => { fm_.signMonth = e.currentTarget.value; } },
    ...months.map((m) => el("option", { value: m.month, text: `${m.label} · ${m.period}`, selected: m.month === fm_.signMonth })));
  fill(box,
    el("div", { class: "fm-shead" }, el("h3", { text: f.title }), el("span", { class: "muted small", text: f.what })),
    el("div", { class: "fm-month" }, el("label", { class: "small", text: "งวด" }), sel),
    el("div", { class: "fm-acts" }, ...f.groups.map((g) => el("button", { class: "btn primary", type: "button", text: `ดาวน์โหลด ${g.label}`,
      title: "Excel · สั่งพิมพ์ครั้งเดียวได้ทั้งงวด (เลือกไว้ทุกแท็บแล้ว)",
      onclick: (e) => fmDownload(`${f.url}?group=${g.key}&month=${encodeURIComponent(fm_.signMonth)}`, `${f.title}.xlsx`, e.currentTarget) }))));
}

// ------------------------------------------------------------------ ใบตรวจก่อนรับเงินเบิก (app/advance_check.py, owner 17 Dec 2026)
// the drivers who draw the mid-month advance of a pay month, a tab a branch; ล้างรถ always, the other boxes ticked here
const fmCheckForm = () => (fm_.data.forms || []).find((f) => f.kind === "check") || { can: false };

async function fmLoadCheck(month = fm_.checkMonth) {
  const seq = ++fm_.checkSeq;
  fm_.check = { ...(fm_.check || {}), loading: true };
  fmRenderCheck();
  let d;
  try { d = await api(`/api/advances/check-sheet${month ? `?month=${encodeURIComponent(month)}` : ""}`); }
  catch (err) { if (seq === fm_.checkSeq) { fm_.check = { error: err.message }; fmRenderCheck(); } return; }
  if (seq !== fm_.checkSeq) return;
  fm_.check = d;
  fm_.checkMonth = d.month;
  if (!fm_.checkFields) fm_.checkFields = new Set((d.choices || []).filter((c) => c.on).map((c) => c.key));
  fmRenderCheck();
}

function fmRenderCheck() {
  const box = $("fmCheck");
  if (!box || !fm_.data) return;
  const f = fmCheckForm(), d = fm_.check || {};
  const head = el("div", { class: "fm-shead" }, el("h3", { text: f.title || "ใบตรวจก่อนรับเงินเบิก" }), el("span", { class: "muted small", text: f.what || "" }));
  if (!f.can) return fill(box, head, el("p", { class: "muted small", text: `ต้องมีเมนู “${f.needs || "เบิกกลางเดือน"}” — ขอเจ้าของเพิ่มเมนูให้` }));
  if (d.error) return fill(box, head, el("p", { class: "error", text: `โหลดไม่สำเร็จ: ${d.error}` }));
  if (!d.month) return fill(box, head, el("p", { class: "muted", text: "กำลังโหลด…" }));
  const sel = el("select", { "aria-label": "งวดเดือน", onchange: (e) => fmLoadCheck(e.currentTarget.value) },
    ...(d.months || []).map((m) => el("option", { value: m.month, text: `${m.label} · เบิกวันที่ 15`, selected: m.month === d.month })));
  const ticks = el("div", { class: "fm-ticks" },
    el("span", { class: "small muted", text: "ช่องในใบ:" }),
    ...(d.always || []).map((t) => el("label", { class: "fm-tick" }, el("input", { type: "checkbox", checked: true, disabled: true }), el("span", { text: t }))),
    ...(d.choices || []).map((c) => el("label", { class: "fm-tick" },
      el("input", { type: "checkbox", checked: fm_.checkFields.has(c.key),
        onchange: (e) => { if (e.currentTarget.checked) fm_.checkFields.add(c.key); else fm_.checkFields.delete(c.key); } }),
      el("span", { text: c.label }))));
  const total = (d.branches || []).reduce((n, b) => n + b.count, 0);
  const lines = (d.branches || []).map((b) => el("div", { class: "fm-cbranch" },
    el("b", { text: `${b.branch}: ${b.count} คน` }),
    b.left_out.length ? el("span", { class: "muted small", text: `ไม่ได้เบิก (ไม่อยู่ในใบ) ${b.left_out.length} คน: ${b.left_out.join(", ")}` }) : null));
  const url = () => `/api/advances/check-sheet.xlsx?month=${encodeURIComponent(d.month)}&fields=${encodeURIComponent([...fm_.checkFields].join(",") || "none")}`;
  fill(box, head,
    el("div", { class: "fm-month" }, el("label", { class: "small", text: "งวด" }), sel, d.loading ? el("span", { class: "muted small", text: "กำลังโหลด…" }) : null),
    ticks,
    el("div", { class: "fm-clist" }, ...lines),
    (d.missing || []).length ? el("p", { class: "muted small", text: `ยังไม่มีใบเบิกกลางเดือนของ ${d.missing.join(" / ")} งวดนี้ — เปิดหน้าเบิกกลางเดือนก่อน` }) : null,
    el("div", { class: "fm-acts" },
      el("button", { class: "btn primary", type: "button", text: "ดาวน์โหลด Excel", disabled: !total || d.loading,
        title: "แท็บละสาขา · A4 แนวตั้ง", onclick: (e) => fmDownload(url(), f.file, e.currentTarget) })));
}

// the section's PIN (the same as the พนักงาน pages): asked here, kept for this visit
function fmPinBox() {
  const input = el("input", { type: "password", inputmode: "numeric", autocomplete: "off", "aria-label": "PIN ส่วนพนักงาน", class: "fm-pin" });
  const go = () => { saveHrPin(input.value.trim()); fmLoadSlip(); };
  input.addEventListener("keydown", (e) => { if (e.key === "Enter") go(); });
  setTimeout(() => input.focus(), 0);
  return el("div", { class: "fm-lock" }, el("span", { class: "small", text: "ส่วนพนักงานล็อกอยู่ — ใส่ PIN ก่อน" }), input,
    el("button", { class: "btn small", type: "button", text: "ตกลง", onclick: go }));
}

// ------------------------------------------------------------------ files
async function fmSlipFile(query, print, btn) {
  const w = print ? window.open("", "_blank") : null;
  if (print && !w) { alert("เบราว์เซอร์บล็อกหน้าต่างใหม่ — อนุญาตป๊อปอัปของเว็บนี้แล้วลองใหม่"); return; }
  if (w) w.document.write("<p style='font-family:sans-serif;padding:16px'>กำลังทำใบลงเวลา…</p>");
  if (btn) btn.disabled = true;
  showErr("fmError", "");
  try {
    const res = await fetch(`/api/attendance/forms/timeslip.html?${query}`, { headers: fmHeaders() });
    if (!res.ok) {
      let msg = `HTTP ${res.status}`; try { msg = (await res.json()).detail || msg; } catch (e) { /* not json */ }
      if (res.status === 423) { fm_.slip = { locked: true }; fmRenderSlip(); }
      throw new Error(msg);
    }
    const html = fmWithBase(await res.text());
    if (w) { w.document.open(); w.document.write(html); w.document.close(); return; }
    const m = /filename\*=UTF-8''([^;]+)/i.exec(res.headers.get("Content-Disposition") || "");
    fmSave(new Blob([html], { type: "text/html" }), m ? decodeURIComponent(m[1]) : "ใบลงเวลา.html");
  } catch (err) { if (w) w.close(); showErr("fmError", `ทำใบลงเวลาไม่สำเร็จ: ${err.message}`); }
  finally { if (btn) btn.disabled = false; }
}

async function fmDownload(url, name, btn) {
  if (btn) btn.disabled = true;
  showErr("fmError", "");
  try {
    const res = await fetch(url, { headers: fmHeaders() });
    if (!res.ok) { let msg = `HTTP ${res.status}`; try { msg = (await res.json()).detail || msg; } catch (e) { /* not json */ } throw new Error(msg); }
    const m = /filename\*=UTF-8''([^;]+)/i.exec(res.headers.get("Content-Disposition") || "");
    fmSave(await res.blob(), m ? decodeURIComponent(m[1]) : name || "form.xlsx");
  } catch (err) { showErr("fmError", `ดาวน์โหลดไม่สำเร็จ: ${err.message}`); }
  finally { if (btn) btn.disabled = false; }
}

function fmSave(blob, name) {
  const url = URL.createObjectURL(blob);
  const a = el("a", { href: url, download: name });
  document.body.append(a); a.click(); a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 10000);
}
