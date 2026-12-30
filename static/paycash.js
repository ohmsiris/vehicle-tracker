"use strict";
// สรุปเงินสด (owner, 30 Dec 2026: "Need a table like this i could visualize for mid month end month")
// How much cash to have ready per branch, กลางเดือน or สิ้นเดือน. Everything comes from GET /api/payroll/cash (app/payroll_cash.py), the
// owner only: a figure not in yet has value null and says why. A total with one missing is the known part, marked ยังไม่ครบ.
const pwCash_ = { last: null, half: "", month: "" };      // half = the button pressed, for the month on screen only

// what the card shows. Pure (Node tests)
function pwCashView(c, half) {
  const s = c && c[half];
  if (!s) return null;
  const rows = s.rows || [];
  const add = (cells) => { const known = cells.filter((x) => x.value != null);
    return { value: known.length ? Math.round(known.reduce((n, x) => n + x.value, 0) * 100) / 100 : null, state: known.length < cells.length ? "miss" : cells.some((x) => x.state === "part") ? "part" : "ok" }; };
  const line = (key, pay, exp) => ({ key, pay, exp, sum: add([pay, exp]) });
  const list = rows.map((r) => line(r.key, r.pay, r.exp));
  const pay = add(rows.map((r) => r.pay)), exp = add(rows.map((r) => r.exp)), all = add(rows.flatMap((r) => [r.pay, r.exp]));
  const what = half === "mid" ? "เงินเบิกสด" : "เงินเดือนสด";
  const lacks = rows.flatMap((r) => [[r.pay, what], [r.exp, "คชจ. + น้ำมัน"]].filter(([x]) => x.why).map(([x, name]) => ({ text: `${r.key} ${name}: ${x.why}`, state: x.value == null ? "miss" : "carry" })));
  const most = Math.max(0, ...list.map((r) => r.sum.value || 0));
  const bars = most ? list.map((r) => ({ key: r.key, pay: ((r.pay.value || 0) / most) * 100, exp: ((r.exp.value || 0) / most) * 100, sum: r.sum })) : [];
  const bank = s.bank ? { rows: s.bank, sum: add(s.bank) } : null;
  return { what, list, total: { key: "รวม", pay, exp, sum: all }, lacks, bars, bank, notes: s.notes || [], from: s.from, to: s.to };
}
const pwCashParts = (x) => (x.parts || []).map(([k, v]) => `${k} ${pwBaht(v)}`).join(" · ");

function pwCashBox(d) {
  if (!pwCanEdit() || !PW_MONTH_RE.test(d.month || "") || !d.export) return null;
  const box = el("div", { class: "pw-cash" });
  if (pwCash_.last && pwCash_.last.month === d.month) pwCashDraw(box, pwCash_.last);
  pwCashLoad(box, d.month);
  return box;
}

async function pwCashLoad(box, month) {
  let c;
  try { c = await api(`/api/payroll/cash?month=${month}`); }
  catch (err) { if (box.isConnected) fill(box, el("section", { class: "card pw-card" }, el("h3", { class: "pw-h", text: "สรุปเงินสด" }), el("p", { class: "error small", text: `โหลดไม่สำเร็จ: ${err.message}` }))); return; }
  if (!pw_.data || pw_.data.month !== month) return;
  pwCash_.last = c;
  if (box.isConnected) pwCashDraw(box, c);
}

function pwCashDraw(box, c) {
  if (pwCash_.month !== c.month) { pwCash_.month = c.month; pwCash_.half = ""; }
  const half = pwCash_.half || c.half;
  const v = pwCashView(c, half);
  if (!v) { fill(box); return; }
  const tab = (key, text) => el("button", { class: `segbtn${half === key ? " active" : ""}`, type: "button", text, "aria-pressed": String(half === key),
    onclick: () => { pwCash_.half = key; pwCashDraw(box, c); const b = box.querySelector(".segbtn.active"); if (b) b.focus({ preventScroll: true }); } });
  const num = (x) => el("td", { class: `num ${x.state}`, title: pwCashParts(x) || null }, x.value == null ? "—" : pwBaht(x.value));
  const row = (r, cls) => el("tr", { class: cls || null }, el("th", { scope: "row", text: r.key }), num(r.pay), num(r.exp), num(r.sum));
  const all = v.total.sum;
  const seg = (cls, name, width, x) => (width ? el("i", { class: cls, style: `width:${width}%`, title: `${name} ${pwBaht(x.value)}` }) : null);
  fill(box, el("section", { class: "card pw-card" },
    el("div", { class: "pw-cash-head" }, el("h3", { class: "pw-h", text: "สรุปเงินสด" }),
      el("div", { class: "seg", role: "group", "aria-label": "ช่วงของเดือน" }, tab("mid", "กลางเดือน"), tab("end", "สิ้นเดือน")),
      el("span", { class: "small muted", text: `คชจ. + น้ำมัน ${v.from} - ${v.to}` })),
    el("div", { class: "pw-cash-grid" },
      el("div", {},
        el("div", { text: "เงินสดที่ต้องเตรียม" }),
        el("div", { class: `pw-cash-big ${all.state}` }, el("span", { text: all.value == null ? "—" : pwBaht(all.value) }), all.state === "ok" ? null : el("span", { class: "small", text: all.value == null ? "ยังไม่มีข้อมูล" : "ยังไม่ครบ" })),
        el("table", { class: "pw-cash-t" }, el("thead", {}, el("tr", {}, ...["สาขา", v.what, "คชจ. + น้ำมัน", "รวม"].map((t) => el("th", { scope: "col", text: t })))),
          el("tbody", {}, ...v.list.map((r) => row(r)), row(v.total, "sum")))),
      el("div", {},
        v.bars.length ? el("div", { class: "pw-cash-bars" }, ...v.bars.flatMap((b) => [
          el("div", { class: "pw-cash-name" }, el("b", { text: b.key }), el("span", { text: b.sum.value == null ? "—" : pwBaht(b.sum.value) })),
          el("div", { class: "pw-cash-bar" }, seg("pay", v.what, b.pay, v.list.find((r) => r.key === b.key).pay), seg("exp", "คชจ. + น้ำมัน", b.exp, v.list.find((r) => r.key === b.key).exp))]),
          el("div", { class: "pw-cash-key small" }, el("span", {}, el("i", { class: "pay" }), v.what), el("span", {}, el("i", { class: "exp" }), "คชจ. + น้ำมัน"))) : null,
        el("div", { class: "pw-cash-bank" },
          el("div", { class: "pw-cash-name" }, el("span", { text: "โอนธนาคาร" }), el("b", { text: !v.bank ? "ไม่มี" : v.bank.sum.value == null ? "—" : pwBaht(v.bank.sum.value) })),
          el("div", { class: "small muted", text: !v.bank ? "เงินเบิกกลางเดือนจ่ายเป็นเงินสด"
            : [...v.bank.rows.map((r) => `${r.key} ${r.value == null ? "—" : pwBaht(r.value)}`), "ไม่ต้องใช้เงินสด"].join(" · ") })))),
    v.lacks.length || v.notes.length ? el("ul", { class: "pw-who pw-exp-list pw-cash-say" },
      ...v.lacks.map((x) => el("li", {}, pwMark(x.state), el("span", { text: x.text }))), ...v.notes.map((t) => el("li", {}, pwMark("carry", "ควรตรวจ"), el("span", { text: t })))) : null));
}
