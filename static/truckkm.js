"use strict";

// กม. และน้ำมัน (owner, 29 Dec 2026: "put the mileage on icebox"; app/truck_km.py). Two pieces:
//   truckKmBox      on a truck's page: km, litres and km per litre by pay month, newest first
//   loadOdoPending  on จดเลขไมล์: the odometers read from fuel bill photos; nothing goes to the maintenance plan until a person confirms them

const TKM_FIRST = 3;                                              // months shown before "เดือนก่อนหน้า"
const tkmDay = (iso) => `${+iso.slice(8, 10)}/${+iso.slice(5, 7)}`;
const tkmNum = (n, d) => Number(n).toLocaleString("th-TH", { minimumFractionDigits: d, maximumFractionDigits: d });

// The words under หมายเหตุ. Pure: tested in Node.
function tkmNotes(m) {
  const out = [];
  if (m.source === "bill") out.push(`เลขไมล์บนบิล ${tkmNum(m.km_from, 0)} ถึง ${tkmNum(m.km_to, 0)}`);
  if (m.problem) out.push(m.problem);
  if (m.fills && !m.km && !m.problem) out.push("ไม่มีเลขไมล์และไม่มี GPS");
  if (m.other_baht > 0) out.push(`เติม PT หรือเงินสดด้วย ${tkmNum(m.other_baht, 2)} บาท จึงคิด กม./ลิตร ไม่ได้`);
  if (m.rough && m.km_per_litre) out.push("ช่วงที่วัดสั้น ใช้ดูคร่าวๆ");
  return out;
}

const tkmSpan = (m) => (!m.km ? "" : m.partial ? `${tkmDay(m.since)}–${tkmDay(m.until)}` : m.open ? `ถึง ${tkmDay(m.until)}` : "ทั้งเดือน");

function tkmRow(m) {
  const dash = el("span", { class: "muted", text: "–" });
  return el("tr", {},
    el("td", {}, el("strong", { text: beMonth(m.month) })),
    el("td", {}, m.km ? el("strong", { text: tkmNum(m.km, 0) }) : dash.cloneNode(true)),
    el("td", { class: "muted small", text: m.km ? `${m.source === "gps" ? "GPS" : "บิลน้ำมัน"} ${tkmSpan(m)}` : "" }),
    el("td", {}, m.fills ? tkmNum(m.litres, 2) : dash.cloneNode(true)),
    el("td", {}, m.fills ? tkmNum(m.baht, 2) : dash.cloneNode(true)),
    el("td", {}, m.km_per_litre ? el("strong", { text: tkmNum(m.km_per_litre, 2) }) : dash.cloneNode(true)),
    el("td", {}, m.baht_per_km ? tkmNum(m.baht_per_km, 2) : dash.cloneNode(true)),
    el("td", { class: "l small muted" }, m.pending ? el("a", { class: "badge warn", href: "#odometers", text: "รอยืนยันเลขไมล์" }) : null, m.pending ? " " : null, tkmNotes(m).join(" · ")));
}

function truckKmBox(vehicleId) {
  const box = el("div", { class: "card tkm", hidden: true });
  api(`/api/plan/truck-km/${vehicleId}`).then((d) => {
    if (!d.ready) return;
    box.hidden = false;
    const title = el("h3", { text: "กม. และน้ำมัน รายเดือน" });
    if (!d.months.length) { fill(box, title, el("p", { class: "muted small", text: "ยังไม่มีข้อมูล: รถคันนี้ไม่มี GPS และยังไม่มีบิลน้ำมันในระบบ" })); return; }
    const body = el("tbody", {}, ...d.months.slice(0, TKM_FIRST).map(tkmRow));
    const rest = d.months.slice(TKM_FIRST);
    const more = rest.length ? el("button", { class: "btn small", type: "button", text: `เดือนก่อนหน้า (${rest.length})`, onclick: () => { body.append(...rest.map(tkmRow)); more.remove(); } }) : null;
    fill(box, title, el("p", { class: "muted small", text: "เดือนนับ 26 ถึง 25 · ลิตรและบาทคือน้ำมันบางจากที่เติมรถคันนี้จริง" }),
      el("div", { class: "tkm-wrap" }, el("table", {},
        el("thead", {}, el("tr", {}, ...["เดือน", "กม.", "วัดจาก", "ลิตร", "บาท", "กม./ลิตร", "บาท/กม."].map((t) => el("th", { text: t })), el("th", { class: "l", text: "หมายเหตุ" }))),
        body)), more);
  }).catch((err) => { box.hidden = false; fill(box, el("p", { class: "error", text: `โหลดระยะทางรายเดือนไม่สำเร็จ: ${err.message}` })); });
  return box;
}

// ------------------------------------------------------------------ จดเลขไมล์: รอยืนยัน
async function loadOdoPending() {
  const box = $("odoPending");
  try { renderOdoPending((await api("/api/plan/odometer-pending")).trucks); } catch (err) { fill(box, el("p", { class: "error", text: `โหลดเลขไมล์จากบิลไม่สำเร็จ: ${err.message}` })); }
}

const okpTitle = (n) => `เลขไมล์จากบิลน้ำมัน รอยืนยัน ${n} คัน`;

function renderOdoPending(trucks) {
  const box = $("odoPending");
  if (!trucks.length) { fill(box); return; }
  fill(box, el("div", { class: "card okp" },
    el("strong", { text: okpTitle(trucks.length) }),
    el("p", { class: "muted small", text: "อ่านจากลายมือคนขับบนรูปบิล แก้ตัวเลขได้ ลบให้ว่างถ้าอ่านผิด ยืนยันแล้วเลขล่าสุดของแต่ละคันจะไปที่แผนซ่อมบำรุง" }),
    ...trucks.map(odoPendingRow)));
}

function odoPendingRow(t) {
  const inputs = t.readings.map((r) => {
    const i = el("input", { type: "text", inputmode: "numeric", value: baht(r.km), "aria-label": `${t.plate} ${tkmDay(r.day)}` });
    i.addEventListener("input", () => i.classList.toggle("blank", !i.value.trim()));
    return i;
  });
  const err = el("p", { class: "error", hidden: true });
  const ok = el("button", { class: "btn small primary", type: "button", text: `ยืนยัน ${beMonth(t.month)}` });
  ok.onclick = async () => {
    ok.disabled = true; err.hidden = true;
    try {
      const res = await api("/api/plan/odometer-pending", jsonOpts("POST", { vehicle_id: t.vehicle_id, month: t.month, readings: t.readings.map((r, n) => ({ id: r.id, km: inputs[n].value.replace(/,/g, "").trim() })) }));
      row.remove();
      if (!res.trucks.length) renderOdoPending([]);
      else $("odoPending").querySelector("strong").textContent = okpTitle(res.trucks.length);      // the other rows stay as typed
      odo.data = await api("/api/plan/odometer-sheet");                    // the truck's ล่าสุด moves on; what is typed in the other rows stays
      renderOdometers();
    } catch (e) { err.textContent = `ยืนยันไม่สำเร็จ: ${e.message}`; err.hidden = false; ok.disabled = false; }
  };
  const row = el("div", { class: "okp-row" },
    el("a", { href: `#truck=${t.vehicle_id}`, class: "odo-name" }, el("strong", { text: `#${t.number} ${t.plate}` }), el("span", { class: "muted small", text: ` ${t.branch || ""}` })),
    el("div", { class: "okp-vals" }, ...t.readings.map((r, n) => el("label", { class: r.note ? "unclear" : "", title: r.note || "" }, tkmDay(r.day) + (r.note ? " ไม่ชัด" : ""), inputs[n]))),
    ok, err);
  return row;
}
