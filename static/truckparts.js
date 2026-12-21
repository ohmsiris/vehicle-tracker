// บิลซื้อของ › อะไหล่รถ (#purchases/parts): the parts of the "อะไหล่รถ (ไม่ระบุคัน)" bills and the truck each piece went on
// (app/truck_parts.py, owner 21 Dec 2026). The server matches every piece to a job of สมุดงานซ่อม done in the factory -- kind of part,
// the truck's model, close days -- each time the page opens; nothing waits for an approval. Here: five tiles, every part newest bill
// first with a chip per piece (green = on a job, amber = no job yet, red = waiting over 14 days -- the owner's eyes only, blue =
// ของใช้รวม), the one switch that turns the matching off, and "เลือกคัน / เปลี่ยนคัน" to put a piece right by hand.
const tparts = { data: null, tab: "bills", box: null };

const tpDm = (iso) => { const m = /^(\d{4})-(\d{2})-(\d{2})/.exec(iso || ""); return m ? `${m[3]}/${m[2]}` : ""; };       // 18/12 (the bill's row carries the year)
const TP_MONTHS = ["ม.ค.", "ก.พ.", "มี.ค.", "เม.ย.", "พ.ค.", "มิ.ย.", "ก.ค.", "ส.ค.", "ก.ย.", "ต.ค.", "พ.ย.", "ธ.ค."];
const tpMonth = (ym) => { const m = /^(\d{4})-(\d{2})/.exec(ym || ""); return m ? `${TP_MONTHS[+m[2] - 1]} ${+m[1] + 543}` : ""; };
const tpBaht = (n) => Math.round(Number(n || 0)).toLocaleString("th-TH");

function tpShowTab(tab) {
  tparts.tab = tab === "parts" ? "parts" : "bills";
  for (const b of document.querySelectorAll("#buTabs [data-tab]")) {
    const on = b.dataset.tab === tparts.tab;
    b.classList.toggle("active", on);
    b.setAttribute("aria-selected", on ? "true" : "false");
  }
  $("buBillsPane").hidden = tparts.tab !== "bills";
  $("buPartsPane").hidden = tparts.tab !== "parts";
  $("tpAutoBox").hidden = tparts.tab !== "parts" || !(tparts.data && tparts.data.ready);
}

async function openTruckParts() {
  showView("purchases");
  tpShowTab("parts");
  showErr("buError", "");
  if (!tparts.data) fill($("tpBody"), el("p", { class: "muted", text: "กำลังโหลด…" }));
  try { tparts.data = await api("/api/purchases/truck-parts"); } catch (err) { fill($("tpBody")); showErr("buError", `โหลดอะไหล่รถไม่สำเร็จ: ${err.message}`); return; }
  renderTruckParts();
}

function tpTile(cls, label, value, unit, sub, extra) {
  return el("div", { class: `tp-tile ${cls}` },
    el("div", { class: "tp-tile-l", text: label }),
    el("div", { class: "tp-tile-n" }, value, " ", el("span", { class: "tp-tile-u", text: unit })),
    el("div", { class: "tp-tile-s", text: sub }), extra || null);
}

function tpTiles(d) {
  const t = d.totals, m = t.month;
  const share = (x) => (m.total > 0 ? `${Math.max(0, Math.min(100, (x / m.total) * 100))}%` : "0%");
  const meter = m.total > 0 ? el("div", { class: "tp-meter", title: "ของเดือนนี้: รู้คันแล้ว · ของใช้รวม · ยังไม่มีงานซ่อม" },
    el("b", { class: "ok", style: `width:${share(t.known.baht)}` }), el("b", { class: "shared", style: `width:${share(t.shared.baht)}` }),
    el("b", { class: "wait", style: `width:${share(t.month_waiting)}` })) : null;
  const w = t.waiting;
  return el("div", { class: "tp-tiles" },
    tpTile("", `ซื้ออะไหล่รถ ${tpMonth(d.month)}`, tpBaht(m.total), "บาท", `${m.bills} บิล · ${m.lines} รายการ · ${m.pieces} ชิ้น`),
    tpTile("ok", "รู้แล้วว่าใช้กับคันไหน", tpBaht(t.known.baht), "บาท",
      t.known.pieces ? `${t.known.pieces} ชิ้น · ${t.known.trucks.slice(0, 4).join(" ")}${t.known.trucks.length > 4 ? ` และอีก ${t.known.trucks.length - 4} คัน` : ""}` : "ยังไม่มี", meter),
    tpTile("shared", "ของใช้รวมหลายคัน", tpBaht(t.shared.baht), "บาท", t.shared.lines ? `${t.shared.lines} รายการ (น้ำมัน จาระบี ฯลฯ)` : "ไม่มี"),
    tpTile(w.pieces ? "wait" : "ok", "ยังไม่มีงานซ่อมที่ใช้", tpBaht(w.baht), "บาท", w.pieces ? `${w.pieces} ชิ้น · เก่าสุด ${w.oldest_days} วัน` : "ไม่มีค้าง"),
    t.old ? tpTile(t.old.pieces ? "bad" : "ok", `ค้างเกิน ${d.rules.old_days} วัน`, String(t.old.pieces), "ชิ้น",
      t.old.pieces ? `${tpBaht(t.old.baht)} บาท · ซื้อตั้งแต่ ${buDmy(t.old.oldest)}` : `เกิน ${d.rules.old_days} วันขึ้นสีแดง เห็นเฉพาะเจ้าของ`) : null);
}

// one part's "ใช้กับ" cell: a chip per job it went on, then what is left
function tpUsedCell(ln) {
  const out = [];
  for (const u of ln.uses) {
    const text = [u.truck, [tpDm(u.date), u.job].filter(Boolean).join(" ")].filter(Boolean).join(" · ") + (u.pieces > 1 ? ` × ${u.pieces}` : "");
    const chip = u.event_id
      ? el("a", { class: "tp-chip ok", href: `#event=${u.event_id}`, title: `${u.plate ? `ทะเบียน ${u.plate} · ` : ""}เปิดงานซ่อมนี้`, text })
      : el("span", { class: "tp-chip ok", title: u.plate ? `ทะเบียน ${u.plate}` : "", text: text || "เลือกคันเอง" });
    out.push(el("div", {}, chip, u.by === "hand" ? el("span", { class: "tp-note", text: " เลือกเอง" }) : null));
    if (u.by === "auto" && u.days < 0) out.push(el("div", { class: "tp-note amb", text: `งานทำก่อนวันบิล ${-u.days} วัน` }));
  }
  if (ln.shared) {
    out.push(el("div", {}, el("span", { class: "tp-chip shared", text: "ของใช้รวม ไม่ผูกคันเดียว" })));
    const sj = ln.shared_jobs;
    if (sj && sj.jobs.length) out.push(el("div", { class: "tp-note", text: `งาน${sj.label}หลังวันบิล: ${sj.jobs.map((j) => `${j.truck.split(" ")[0]} ${tpDm(j.date)}`).join(" · ")}` }));
  } else if (ln.spare) {
    out.push(el("div", {}, el("span", { class: "tp-chip spare", text: `เก็บเป็นอะไหล่สำรอง ${ln.left} ชิ้น (เจ้าของรับทราบแล้ว)` })));
  } else if (ln.waiting) {
    const days = `${ln.wait_days} วัน`;
    out.push(el("div", {}, el("span", { class: `tp-chip ${ln.old ? "old" : "wait"}`,
      text: ln.uses.length ? `เหลือ ${ln.waiting} ยังไม่มีงานซ่อม · ${days}` : `ยังไม่มีงานซ่อม · ${days}` })));
    if (ln.hint) out.push(el("div", { class: "tp-note", title: ln.hint.plate ? `ทะเบียน ${ln.hint.plate}` : "", text: `ใกล้เคียง: ${ln.hint.truck} ${tpDm(ln.hint.date)} ${ln.hint.job}` }));
  }
  return out;
}

function tpPips(ln) {
  if (ln.shared || ln.pieces > 12) return null;
  const used = ln.pieces - ln.left;
  return el("span", { class: "tp-pips", "aria-hidden": "true" },
    ...Array.from({ length: ln.pieces }, (_, i) => el("i", { class: i < used ? "" : ln.spare ? "s" : ln.old ? "o" : "e" })));
}

function tpLineRow(ln) {
  const code = [ln.product_code, ln.discount_pct ? `ส่วนลด ${buQty(ln.discount_pct)}%` : "", ln.pieces === 1 && Number(ln.quantity) !== 1 ? `ในบิล ${buQty(ln.quantity)} ${ln.unit}` : ""].filter(Boolean).join(" · ");
  return el("tr", {},
    el("td", {}, ln.description, code ? el("div", { class: "tp-code", text: code }) : null),
    el("td", {}, el("span", { class: "tp-model", text: ln.model_text })),
    el("td", { class: "r nowrap" }, String(ln.pieces), tpPips(ln)),
    el("td", { class: "r nowrap", text: fmtMoney(ln.piece_cost) }),
    el("td", {}, ...tpUsedCell(ln)),
    el("td", { class: "r" }, el("button", { type: "button", class: "linkish small nowrap", text: ln.uses.length || ln.shared || ln.spare ? "เปลี่ยนคัน" : "เลือกคัน",
      onclick: () => tpOpenLine(ln.id) })));
}

function renderTruckParts() {
  const d = tparts.data;
  $("tpAutoBox").hidden = tparts.tab !== "parts" || !d.ready;
  if (!d.ready) { fill($("tpBody"), el("div", { class: "edit-banner", text: `ยังใช้หน้านี้ไม่ได้ — ${d.needs}` })); return; }
  $("tpAuto").checked = !!d.auto;
  const rows = d.bills.flatMap((b) => [
    el("tr", { class: "tp-bill" }, el("td", { colspan: "6" },
      el("button", { type: "button", class: "linkish", title: "เปิดบิล", onclick: () => openPurchaseBill(b.id), text: [buDmy(b.bill_date), b.vendor, b.bill_no].filter(Boolean).join(" · ") }),
      el("span", { class: "muted", text: ` · ${fmtMoney(b.total)} บาท${b.due_date ? ` · ครบกำหนด ${buDmy(b.due_date)}` : ""}` }))),
    ...b.lines.map(tpLineRow)]);
  const r = d.rules;
  const rule = (n, head, text) => el("div", { class: "tp-rule" }, el("b", { text: String(n) }), el("span", {}, head ? el("b", { text: head }) : null, head ? " " : null, text));
  fill($("tpBody"),
    d.auto ? null : el("div", { class: "edit-banner", text: "ปิดการจับคู่อัตโนมัติอยู่ — ระบบแสดงเฉพาะที่เลือกคันเอง" }),
    tpTiles(d),
    el("div", { class: "tp-cols" },
      el("div", { class: "card tp-list" },
        el("h3", { class: "tp-h", text: "อะไหล่ทุกชิ้น ใหม่สุดอยู่บน" }),
        el("div", { class: "muted small", text: "ทุน/ชิ้น รวม VAT และหักส่วนลดของร้านแล้ว" }),
        rows.length ? el("div", { class: "bu-scroll" }, el("table", { class: "lines tp-table" },
          el("thead", {}, el("tr", {}, ...[["อะไหล่"], ["รุ่นรถ"], ["ซื้อ", "r"], ["ทุน/ชิ้น", "r"], ["ใช้กับ"], [""]].map(([t, c]) => el("th", { class: c || "", text: t })))),
          el("tbody", {}, ...rows)))
          : el("p", { class: "muted empty", text: "ยังไม่มีบิลอะไหล่รถ — บันทึกบิลของร้านอะไหล่ที่แท็บ “บิลทั้งหมด” เลือกชนิด “อะไหล่รถ (ไม่ระบุคัน)”" }),
        el("div", { class: "tp-legend" },
          el("span", {}, el("span", { class: "tp-chip ok", text: "เขียว" }), " จับคู่กับงานซ่อมแล้ว"),
          el("span", {}, el("span", { class: "tp-chip wait", text: "เหลือง" }), " ซื้อแล้วยังไม่มีงานที่ใช้"),
          d.owner ? el("span", {}, el("span", { class: "tp-chip old", text: "แดง" }), ` ค้างเกิน ${r.old_days} วัน`) : null,
          el("span", {}, el("span", { class: "tp-chip shared", text: "ฟ้า" }), " ของใช้รวม"))),
      el("div", { class: "card tp-rules" },
        el("h3", { class: "tp-h", text: "ระบบจับคู่อย่างไร" }),
        rule(1, "ชนิดอะไหล่ตรงกับงาน", "เช่น กรองเครื่อง กับ เปลี่ยนกรองน้ำมันเครื่อง"),
        rule(2, "รุ่นรถตรงกัน", "อ่านจากชื่อในบิล (D-MAX, REVO, NPR) เทียบกับรุ่นของคันที่ซ่อม"),
        rule(3, "วันใกล้กัน", `งานซ่อมหลังวันบิลไม่เกิน ${r.after_days} วัน หรือก่อนวันบิลไม่เกิน ${r.before_days} วัน`),
        rule(4, "1 ชิ้น ต่อ 1 งาน", "ซื้อ 2 ใช้ 1 จะเหลือ 1 รอจนมีงานถัดไป"),
        rule(5, "", "จับคู่เองทันที กด “เปลี่ยนคัน” ได้ถ้าผิด · ปิดได้ที่สวิตช์ด้านบน"),
        d.owner ? rule(6, "", `ชิ้นที่ค้างเกิน ${r.old_days} วัน แจ้งเจ้าของคนเดียวที่หน้าแรกตอนเช้า`) : null,
        el("p", { class: "muted small", text: "ใช้เฉพาะงานที่ช่างในโรงงานบันทึกในสมุดงานซ่อม · ราคาอะไหล่จะขึ้นในหน้างานซ่อมของคันนั้นเอง" }))));
}

async function tpSetAuto(on) {
  $("tpAuto").disabled = true;
  try {
    await api("/api/purchases/truck-parts/auto", { method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ on }) });
    await openTruckParts();
  } catch (err) { $("tpAuto").checked = !on; showErr("buError", `บันทึกไม่สำเร็จ: ${err.message}`); }
  $("tpAuto").disabled = false;
}

// ---- เลือกคัน / เปลี่ยนคัน: where the pieces are now, the in-house jobs near the bill's day, any truck, ของใช้รวม, kept as a spare (owner)
async function tpOpenLine(id) {
  let c;
  try { c = await api(`/api/purchases/truck-parts/lines/${id}`); } catch (err) { showErr("buError", err.message); return; }
  tparts.box = c;
  buOpenDialog("อะไหล่ชิ้นนี้ใช้กับคันไหน", tpLineBox(c), null);
}

async function tpDecide(body) {
  const id = tparts.box.line.id;
  showErr("buDlgError", "");
  try {
    tparts.box = await api(`/api/purchases/truck-parts/lines/${id}`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
  } catch (err) { showErr("buDlgError", err.message); return; }
  fill($("buDlgBody"), ...tpLineBox(tparts.box));
  try { tparts.data = await api("/api/purchases/truck-parts"); renderTruckParts(); } catch (err) { /* the box is right; the page reloads on the next open */ }
}

function tpLineBox(c) {
  const ln = c.line;
  const hand = ln.uses.filter((u) => u.by === "hand").reduce((s, u) => s + u.pieces, 0);
  const free = ln.pieces - hand;                                     // pieces a person can still place (an automatic match gives way)
  const now = ln.uses.map((u) => el("div", { class: "tp-now" },
    el("span", { class: "tp-chip ok", text: [u.truck, [tpDm(u.date), u.job].filter(Boolean).join(" ")].filter(Boolean).join(" · ") + (u.pieces > 1 ? ` × ${u.pieces}` : "") }),
    el("span", { class: "tp-note", text: u.by === "hand" ? " เลือกเอง" : " ระบบจับคู่" }),
    u.by === "hand" ? el("button", { type: "button", class: "btn small", text: "เอาออก", onclick: () => tpDecide({ action: "remove", link_id: u.link_id }) })
      : el("button", { type: "button", class: "btn small", text: "ไม่ใช่คันนี้", title: "ระบบจะไม่จับคู่ชิ้นนี้กับงานนี้อีก", onclick: () => tpDecide({ action: "not", event_id: u.event_id }) })));
  const qty = el("input", { type: "number", min: "1", max: String(Math.max(1, free)), value: "1", class: "tp-qty", inputmode: "numeric", "aria-label": "จำนวนชิ้น" });
  const pieces = () => Math.max(1, Math.min(free, parseInt(qty.value, 10) || 1));
  const usedEvents = new Set(ln.uses.map((u) => u.event_id).filter(Boolean));
  const jobs = c.jobs.filter((j) => !usedEvents.has(j.event_id));
  const jobRow = (j) => el("tr", { class: j.fits && j.same_kind ? "tp-best" : j.fits ? "" : "tp-off" },
    el("td", { class: "nowrap" }, el("strong", { text: j.truck }), el("div", { class: "tp-note", text: j.plate }), j.fits ? null : el("div", { class: "tp-note amb", text: "คนละรุ่นกับอะไหล่" })),
    el("td", { class: "nowrap", text: `${buDmy(j.date)}` }, el("div", { class: "tp-note", text: j.days === 0 ? "วันเดียวกับบิล" : j.days > 0 ? `หลังบิล ${j.days} วัน` : `ก่อนบิล ${-j.days} วัน` })),
    el("td", { class: "small", text: j.lines.join(" · ") }),
    el("td", { class: "r" }, el("button", { type: "button", class: "btn small primary", text: "ใช้กับงานนี้", disabled: free < 1,
      onclick: () => tpDecide({ action: "truck", event_id: j.event_id, vehicle_id: j.vehicle_id, pieces: pieces() }) })));
  const truckSel = el("select", { "aria-label": "รถ" }, el("option", { value: "", text: "— เลือกรถ —" }),
    ...c.trucks.map((t) => el("option", { value: t.id, text: t.label + (t.fits ? "" : " (คนละรุ่น)") })));
  const day = el("input", { type: "date", value: c.bill_date, "aria-label": "วันที่ใช้" });
  const state = ln.shared ? "ตอนนี้เป็นของใช้รวม ไม่ผูกคันเดียว" : ln.spare ? "ตอนนี้เก็บเป็นอะไหล่สำรอง (เจ้าของรับทราบแล้ว)" : "";
  return [
    el("p", {}, el("strong", { text: ln.description }), el("span", { class: "muted", text: ` · ${ln.model_text} · ซื้อ ${ln.pieces} ชิ้น · ทุน/ชิ้น ${fmtMoney(ln.piece_cost)} · บิลวันที่ ${buDmy(c.bill_date)}` })),
    now.length ? el("div", { class: "tp-nows" }, ...now) : null,
    state ? el("p", { class: "muted small", text: state }) : null,
    el("h4", { class: "tp-h4", text: "งานของช่างในโรงงานช่วงใกล้วันบิล" }),
    free > 1 ? el("label", { class: "small tp-qtyrow" }, "จำนวนชิ้นที่ใช้กับงานที่เลือก ", qty) : null,
    jobs.length ? el("div", { class: "bu-scroll tp-jobs" }, el("table", { class: "lines" }, el("tbody", {}, ...jobs.map(jobRow))))
      : el("p", { class: "muted small", text: "ไม่มีงานซ่อมในโรงงานช่วงนี้" }),
    el("h4", { class: "tp-h4", text: "หรือเลือกรถเอง (ยังไม่มีงานในสมุดงานซ่อม)" }),
    el("div", { class: "tp-pick" }, truckSel, day, el("button", { type: "button", class: "btn small", text: "ใช้กับคันนี้", disabled: free < 1,
      onclick: () => { if (!truckSel.value) { showErr("buDlgError", "เลือกรถก่อน"); return; } tpDecide({ action: "truck", vehicle_id: truckSel.value, used_on: day.value, pieces: pieces() }); } })),
    el("div", { class: "tp-pick tp-other" },
      ln.shared ? null : el("button", { type: "button", class: "btn small", text: "เป็นของใช้รวมหลายคัน", onclick: () => tpDecide({ action: "shared" }) }),
      c.owner && !ln.spare && !ln.shared ? el("button", { type: "button", class: "btn small", text: "เก็บเป็นอะไหล่สำรอง (รับทราบ)", title: "ไม่นับเป็นของค้าง", onclick: () => tpDecide({ action: "spare" }) }) : null,
      el("button", { type: "button", class: "btn small", text: "ให้ระบบจับคู่เอง", title: "ล้างที่เลือกเองของบรรทัดนี้ทั้งหมด", onclick: () => tpDecide({ action: "auto" }) })),
  ];
}

// ---- the job's own page (fleet.js renderPaper): the shop parts that went on it
function tpEventParts(d) {
  const p = d.parts;
  if (!p || !p.parts.length) return null;
  return el("div", { class: "tp-evparts" },
    el("div", { class: "kv-k", text: "อะไหล่จากร้านที่ใช้กับงานนี้ (จับคู่จากบิลซื้อของ)" }),
    ...p.parts.map((r) => el("div", { class: "tp-evrow" },
      el("span", {}, el("strong", { text: r.job || r.description }),
        el("div", { class: "tp-evsrc" }, "อะไหล่: ", el("a", { class: "link", href: "#purchases/parts", text: `${r.description}${r.pieces > 1 ? ` × ${r.pieces}` : ""}` }),
          ` · ${[r.vendor, r.bill_no].filter(Boolean).join(" ")}${r.by === "hand" ? " · เลือกเอง" : ""}`)),
      el("strong", { class: "nowrap", text: fmtMoney(r.cost) }))),
    el("div", { class: "tp-evrow tp-evsum" }, el("strong", { text: "ค่าอะไหล่ของงานนี้" }), el("strong", { text: `${fmtMoney(p.total)} ฿` })));
}

function initTruckParts() {
  for (const b of document.querySelectorAll("#buTabs [data-tab]")) b.addEventListener("click", () => goHash(b.dataset.tab === "parts" ? "#purchases/parts" : "#purchases"));
  $("tpAuto").addEventListener("change", () => tpSetAuto($("tpAuto").checked));
}
