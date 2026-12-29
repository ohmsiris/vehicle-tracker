"use strict";
// ไฟล์โอนธนาคาร (owner, 29 Dec 2026)
// The bank's own transfer file of everyone paid by bank, one file for the three forms (app/payroll_bank.py). The server says what stops
// it, by name; no account number ever reaches this page. Until the bank's last file has been uploaded once there is no layout to write.
const pwBank_ = { last: null };          // the last answer, so a redraw of the page does not flicker

// what the card shows. Pure (Node tests)
function pwBankView(b) {
  const s = b && typeof b === "object" ? b : {};
  const list = (x) => (Array.isArray(x) ? x : []);
  const stops = [];
  list(s.waits).forEach((w) => stops.push({ text: `${w.label} — ค้าง ${pwN(w.n)} รายการ` }));
  list(s.missing).forEach((m) => stops.push({ id: m.id, who: m.who, text: "ยังไม่มีเลขบัญชี" }));
  if (s.show && !s.setup) stops.push({ text: "ยังไม่มีแบบไฟล์ของธนาคาร — อัปโหลดไฟล์ที่ส่งธนาคารครั้งก่อน" });
  const notes = [];
  list(s.unknown).forEach((w) => notes.push(`${w} — ยังไม่ระบุว่าจ่ายทางไหน ไม่อยู่ในไฟล์`));
  list(s.shared).forEach((x) => notes.push(`${list(x.who).join(" กับ ")} — เข้าบัญชีเดียวกัน${x.holder ? ` (ชื่อบัญชี ${x.holder})` : ""}`));
  list(s.unnamed).forEach((w) => notes.push(`${w} — ใช้ชื่อพนักงานเป็นชื่อบัญชี`));
  const last = list(s.made)[0] || null;
  const say = last ? `ทำไฟล์ล่าสุด ${last.at_th} · วันที่โอน ${pwDmy(last.pay_date)} · ${pwN(last.people)} คน ${pwBaht(last.total)}` : "";
  return { show: !!s.show, ok: !!s.ok && !stops.length, sum: `${pwN(s.people)} คน · ${pwBaht(s.total || 0)} บาท`, stops, notes, say, changed: !!(last && last.changed),
    tone: !s.ok || stops.length ? "miss" : last && last.changed ? "carry" : "ok" };
}

function pwTransferBox(d) {
  if (!pwCanEdit() || !PW_MONTH_RE.test(d.month || "") || !d.export) return null;
  const box = el("div", { class: "pw-export pw-bank" });
  if (pwBank_.last && pwBank_.last.month === d.month) pwBankDraw(box, pwBank_.last);
  pwBankLoad(box, d.month);
  return box;
}

async function pwBankLoad(box, month) {
  let b;
  try { b = await api(`/api/payroll/bank?month=${month}`); }
  catch (err) { if (box.isConnected) fill(box, el("div", { class: "pw-exp miss" }, el("b", { text: "ไฟล์โอนธนาคาร" }), el("p", { class: "small", text: err.message }))); return; }
  if (!pw_.data || pw_.data.month !== month) return;
  pwBank_.last = { ...b, month };
  if (box.isConnected) pwBankDraw(box, pwBank_.last);
}

function pwBankDraw(box, b) {
  const v = pwBankView(b);
  if (!v.show) { fill(box); return; }
  const day = el("input", { type: "date", value: (box.querySelector("input[type=date]") || {}).value || b.date || "", "aria-label": "วันที่โอน" });
  const err = el("p", { class: "error small", hidden: true });
  const pick = el("input", { type: "file", accept: ".xls", hidden: true, onchange: () => { if (pick.files[0]) pwBankCheck(box, pick.files[0], err); } });
  fill(box, el("div", { class: `pw-exp ${v.tone}` },
    el("div", { class: "pw-exp-head" }, pwMark(v.tone, v.ok ? "พร้อม" : "ยังทำไฟล์ไม่ได้"), el("b", { text: "ไฟล์โอนธนาคาร" }), el("span", { class: "small pw-sub", text: ` · ${v.sum}` })),
    v.say ? el("p", { class: "small", text: v.say + (v.changed ? " — ตัวเลขเปลี่ยนหลังทำไฟล์" : "") }) : null,
    el("div", { class: "pw-bank-go" }, el("label", {}, el("span", { text: "วันที่โอน" }), day),
      el("button", { class: `btn small${v.ok ? " primary" : ""}`, type: "button", text: v.ok ? "ดาวน์โหลดไฟล์โอนธนาคาร" : "ยังทำไฟล์โอนไม่ได้", disabled: !v.ok,
        onclick: (e) => pwBankDownload(b, day.value, e.currentTarget, err) }),
      el("button", { class: "btn small", type: "button", text: "อัปโหลดไฟล์ครั้งก่อน", onclick: () => pick.click() }), pick),
    err,
    v.stops.length ? el("ul", { class: "pw-who pw-exp-list" }, ...v.stops.map((x) => el("li", {}, pwMark("miss"), el("span", {},
      x.id ? el("button", { class: "pw-inline pw-exp-who", type: "button", text: x.who, onclick: () => pwJumpTo(x.id) }) : null, x.id ? ` — ${x.text}` : x.text)))) : null,
    v.notes.length ? el("details", { class: "pw-exp-more" }, el("summary", { class: "small", text: `ควรดู ${pwN(v.notes.length)} เรื่อง` }),
      el("ul", { class: "pw-who pw-exp-list" }, ...v.notes.map((t) => el("li", {}, pwMark("carry"), el("span", { text: t }))))) : null,
    el("div", { class: "pw-bank-check" })));
}

async function pwBankDownload(b, day, btn, err) {
  err.hidden = true; btn.disabled = true;
  const was = btn.textContent; btn.textContent = "กำลังเตรียมไฟล์…";
  try {
    const pin = hrPinValue();
    const res = await fetch("/api/payroll/bank/export", { method: "POST", headers: { "Content-Type": "application/json", "X-App-Token": state.token, ...(pin ? { "X-HR-Pin": pin } : {}) },
      body: JSON.stringify({ month: b.month, date: day, fingerprint: b.fingerprint || "" }) });
    if (!res.ok) { let m = `HTTP ${res.status}`; try { m = (await res.json()).detail || m; } catch (e) { /* not json */ } throw new Error(m); }
    const u = URL.createObjectURL(await res.blob());
    const a = el("a", { href: u, download: pwFileName(res.headers.get("Content-Disposition"), `bank-transfer-${b.month}.xls`) });
    document.body.append(a); a.click(); a.remove();
    setTimeout(() => URL.revokeObjectURL(u), 5000);
    const box = btn.closest(".pw-bank");
    if (box) pwBankLoad(box, b.month);
  } catch (e) { err.textContent = `ทำไฟล์ไม่สำเร็จ: ${e.message}`; err.hidden = false; }
  btn.disabled = false; btn.textContent = was;
}

// the last file sent to the bank: first what it would add, by name; saved only when he presses
async function pwBankCheck(box, file, err, save) {
  err.hidden = true;
  const fd = new FormData();
  fd.append("file", file);
  if (save) fd.append("save", "true");
  let r;
  try { r = await api("/api/payroll/bank/template", { method: "POST", body: fd }); }
  catch (e) { err.textContent = e.message; err.hidden = false; return; }
  if (save) { pwBankLoad(box, (pw_.data || {}).month); return; }
  const part = (title, rows, tone) => (rows.length ? el("li", {}, pwMark(tone), el("span", { text: `${title} ${pwN(rows.length)} คน: ${rows.join(", ")}` })) : null);
  const at = box.querySelector(".pw-bank-check");
  if (at) fill(at, el("p", { class: "small" }, el("b", { text: `${file.name} · ${pwN(r.people)} คน · ${pwBaht(r.total)} บาท` })),
    el("ul", { class: "pw-who pw-exp-list" },
      part("จะเติมเลขบัญชีให้", r.fill.map((x) => x.who), "ok"), part("จะเก็บชื่อบัญชีตามธนาคาร", r.names.map((x) => `${x.who} (${x.holder})`), "ok"),
      part("เลขในไฟล์ไม่ตรงกับ IceBox ไม่เขียนทับ", r.differs.map((x) => x.who), "miss"), part("ยังไม่มีเลขบัญชี", r.none.map((x) => x.who), "miss"),
      part("อยู่ในไฟล์ แต่ไม่มีใน IceBox", r.unknown, "carry")),
    el("button", { class: "btn small primary", type: "button", text: "บันทึก", onclick: (e) => { e.currentTarget.disabled = true; pwBankCheck(box, file, err, true); } }));
}
