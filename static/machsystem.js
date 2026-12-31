// The refrigeration system as a picture, and the freezer's spec: on a tube machine's own page (#machine=<id>).
//
// Owner, 31 Dec 2026: "I need the freezer spec as well", then a picture of the whole system, corrected part by part until
// "models look perfect ... looks good build it". What he settled:
//   * two units carry a spec and are the blue boxes: ฟรีซเซอร์ + Accumulator (its table is below) and คอมเพรสเซอร์ + มอเตอร์
//     (the motor table, machinery.js). Pressing a box jumps to its table. Oil Separator, คอนเดนเซอร์, Receiver and the cooling
//     tower are only shown as being there;
//   * the freezer is a tall column in a steel frame, the accumulator a round drum beside its top on one short leg; the compressor
//     is seen end-on and BELT driven (never in line with the motor), with no valves on it; the condenser sits on the Receiver;
//     the cooling tower is a box wider than tall with a ribbed front; no heat exchanger; every pipe has at most two turns;
//   * the picture has a cooling tower, so a machine with an evaporative condenser gets none ("leave kk bc its evaporative
//     condenser"); a brine-pond machine has no freezer, so it gets neither the picture nor the freezer table.
// The drawing itself is fixed. The model, the motor's kW and the tube counts are the machine's own records; nothing is filled
// in for it, and what is not recorded shows as ไม่ทราบ. Loaded after machinery.js (el, fill, mfield, mmUnknown, mmFig).
const MS_PICTURE = `<svg class="ms-svg" viewBox="0 0 1480 600" role="img" aria-label="ระบบทำความเย็น">
<defs><marker id="msA" viewBox="0 0 10 10" refX="6" refY="5" markerWidth="4.2" markerHeight="4.2" orient="auto-start-reverse"><path d="M0 0 L10 5 L0 10 z" fill="context-stroke"/></marker></defs>
<rect class="unit" data-go="mdFreezer" tabindex="0" role="button" aria-label="ฟรีซเซอร์" x="24" y="20" width="330" height="560" rx="16"/>
<rect class="unit" data-go="mdMotor" tabindex="0" role="button" aria-label="มอเตอร์คอมเพรสเซอร์" x="696" y="124" width="316" height="234" rx="16"/>
<path class="pipe suction" marker-end="url(#msA)" d="M271 73 V40 H792 V160"/>
<path class="pipe discharge" marker-end="url(#msA)" d="M814 166 V40 H1152 V124"/>
<path class="pipe discharge" marker-end="url(#msA)" d="M1152 222 V402"/>
<path class="pipe liquid" d="M1046 466 V492"/>
<path class="pipe liquid" marker-end="url(#msA)" d="M900 550 V574 H400 V262 H226"/>
<path class="valve" d="M510 564 L530 584 V564 L510 584 z"/>
<path class="pipe hotgas" marker-end="url(#msA)" d="M862 521 H452 V232 H226"/>
<path class="water" d="M98 484 H85 M59 480 H48 V101 H134"/>
<path class="thin" d="M220 384 H311 V404"/>
<path class="frame" d="M112 124 V470 M248 124 V470 M112 150 H248 M106 330 H280 M112 440 H248"/>
<path class="frame2" d="M106 308 H280"/><line class="frame2" x1="112" y1="308" x2="112" y2="330"/><line class="frame2" x1="146" y1="308" x2="146" y2="330"/><line class="frame2" x1="214" y1="308" x2="214" y2="330"/><line class="frame2" x1="248" y1="308" x2="248" y2="330"/><line class="frame2" x1="274" y1="308" x2="274" y2="330"/>
<path class="frame2" d="M256 332 V470 M270 332 V470"/><line class="frame2" x1="256" y1="346" x2="270" y2="346"/><line class="frame2" x1="256" y1="360" x2="270" y2="360"/><line class="frame2" x1="256" y1="374" x2="270" y2="374"/><line class="frame2" x1="256" y1="388" x2="270" y2="388"/><line class="frame2" x1="256" y1="402" x2="270" y2="402"/><line class="frame2" x1="256" y1="416" x2="270" y2="416"/><line class="frame2" x1="256" y1="430" x2="270" y2="430"/><line class="frame2" x1="256" y1="444" x2="270" y2="444"/><line class="frame2" x1="256" y1="458" x2="270" y2="458"/>
<rect class="ves" x="132" y="92" width="96" height="20" rx="4"/>
<path class="duct" d="M264 107 L212 132"/><path class="ducti" d="M264 107 L212 132"/>
<rect class="ves" x="140" y="110" width="80" height="264"/>
<circle class="ves" cx="271" cy="103" r="30"/>
<rect class="ves" x="136" y="196" width="88" height="7" rx="2"/><rect class="ves" x="136" y="286" width="88" height="7" rx="2"/>
<rect class="ves" x="136" y="370" width="88" height="8" rx="2"/>
<rect class="ves" x="140" y="378" width="80" height="92"/>
<polygon class="ves" points="140,398 98,432 98,446 140,420"/>
<rect class="ves" x="96" y="470" width="176" height="28" rx="3"/>
<rect class="wfill" x="98" y="480" width="172" height="16" rx="2"/>
<rect class="ves" x="62" y="492" width="22" height="6"/>
<circle class="ves" cx="72" cy="480" r="13"/><path d="M66 473 L80 480 L66 487 z" fill="var(--truck)"/>
<rect class="ves" x="300" y="404" width="22" height="64" rx="11"/>
<text class="n" x="306" y="150" text-anchor="middle">Accumulator</text>
<text class="n" x="180" y="428" text-anchor="middle">คัตเตอร์</text>
<text class="n" x="184" y="493" text-anchor="middle">ถังน้ำ</text>
<text class="n" x="72" y="514" text-anchor="middle">ปั๊มน้ำ</text>
<text class="n" x="94" y="424" text-anchor="end">น้ำแข็ง</text>
<text class="t" x="189" y="540" text-anchor="middle">ฟรีซเซอร์ + Accumulator</text>
<text class="k" data-ms="tubes" x="189" y="564" text-anchor="middle"></text>
<g class="ms-small" transform="translate(234 66) scale(0.62)">
<rect class="skid" x="806" y="304" width="386" height="12" rx="3"/>
<rect class="ves" x="1082" y="290" width="76" height="14" rx="2"/>
<rect class="ves" x="1128" y="200" width="30" height="24" rx="3" transform="rotate(28 1143 212)"/>
<circle class="ves" cx="1120" cy="254" r="40"/><circle class="ves" cx="1120" cy="254" r="31"/>
<circle class="ves" cx="1120" cy="254" r="15"/><circle class="ves" cx="1120" cy="254" r="4"/>
<path class="belt" d="M930 222 L1120 239 M930 286 L1120 269"/>
<path class="guard" d="M940 204 L1120 222 A32 32 0 0 1 1120 286 L940 300 Z"/>
<rect class="ves" x="854" y="296" width="26" height="9" rx="2"/><rect class="ves" x="920" y="296" width="26" height="9" rx="2"/>
<rect class="ves" x="892" y="164" width="16" height="12" rx="2"/>
<path class="ves" stroke-linejoin="round" d="M857.0 300.0 L857.0 258.0 L836.8 233.2 L851.2 195.8 L858.2 188.6 L895.0 173.0 L905.0 173.0 L941.8 188.6 L948.8 195.8 L963.2 233.2 L943.0 258.0 L943.0 300.0 Z"/>
<g transform="translate(900 236) rotate(-69)"><rect class="ves" x="-18" y="-73" width="36" height="14" rx="2"/><rect class="ves" x="-23" y="-80" width="46" height="8" rx="2"/><rect class="ves" x="-19" y="-88" width="38" height="9" rx="3"/><rect class="ves" x="-8" y="-93" width="16" height="6" rx="2"/></g><g transform="translate(900 236) rotate(69)"><rect class="ves" x="-18" y="-73" width="36" height="14" rx="2"/><rect class="ves" x="-23" y="-80" width="46" height="8" rx="2"/><rect class="ves" x="-19" y="-88" width="38" height="9" rx="3"/><rect class="ves" x="-8" y="-93" width="16" height="6" rx="2"/></g><g transform="translate(900 236) rotate(-23)"><rect class="ves" x="-18" y="-73" width="36" height="14" rx="2"/><rect class="ves" x="-23" y="-80" width="46" height="8" rx="2"/><rect class="ves" x="-19" y="-88" width="38" height="9" rx="3"/><rect class="ves" x="-8" y="-93" width="16" height="6" rx="2"/></g><g transform="translate(900 236) rotate(23)"><rect class="ves" x="-18" y="-73" width="36" height="14" rx="2"/><rect class="ves" x="-23" y="-80" width="46" height="8" rx="2"/><rect class="ves" x="-19" y="-88" width="38" height="9" rx="3"/><rect class="ves" x="-8" y="-93" width="16" height="6" rx="2"/></g>
<circle class="ves" cx="867" cy="205" r="11"/><circle class="ves" cx="933" cy="205" r="11"/>
<circle class="ves" cx="850" cy="232" r="6"/><circle class="ves" cx="950" cy="232" r="6"/>
<circle class="ves" cx="900" cy="240" r="29"/><circle class="ves" cx="900" cy="240" r="10"/>
</g>
<text class="n" x="947" y="176" text-anchor="middle">มอเตอร์</text>
<text class="t" x="854" y="296" text-anchor="middle">คอมเพรสเซอร์ + มอเตอร์</text>
<text class="k" data-ms="comp" x="854" y="322" text-anchor="middle"></text>
<rect class="ves" x="1134" y="130" width="36" height="92" rx="18"/>
<text class="t2" x="1182" y="172">Oil</text><text class="t2" x="1182" y="192">Separator</text>
<rect class="ves" x="860" y="410" width="372" height="58" rx="5"/>
<rect class="ves" x="886" y="405" width="8" height="68" rx="2"/>
<rect class="ves" x="1198" y="405" width="8" height="68" rx="2"/>
<text class="t2" x="1046" y="445" text-anchor="middle">คอนเดนเซอร์</text>
<path class="water" marker-end="url(#msA)" d="M1232 424 H1250 V214 H1290"/>
<path class="water" marker-end="url(#msA)" d="M1381 306 V454 H1238"/>
<rect class="ves" x="1302" y="290" width="9" height="28"/><rect class="ves" x="1451" y="290" width="9" height="28"/>
<path class="ves" stroke-linejoin="round" d="M1338 290 L1360 306 H1402 L1424 290 Z"/>
<path class="ves" stroke-linejoin="round" d="M1350 190 L1356 166 H1406 L1412 190 Z"/><rect class="ves" x="1348" y="159" width="66" height="9" rx="3"/>
<rect class="ves" x="1296" y="190" width="170" height="100" rx="3"/>
<line class="thin" x1="1309" y1="193" x2="1309" y2="287"/><line class="thin" x1="1321" y1="193" x2="1321" y2="287"/><line class="thin" x1="1333" y1="193" x2="1333" y2="287"/><line class="thin" x1="1345" y1="193" x2="1345" y2="287"/><line class="thin" x1="1357" y1="193" x2="1357" y2="287"/><line class="thin" x1="1369" y1="193" x2="1369" y2="287"/><line class="thin" x1="1381" y1="193" x2="1381" y2="287"/><line class="thin" x1="1393" y1="193" x2="1393" y2="287"/><line class="thin" x1="1405" y1="193" x2="1405" y2="287"/><line class="thin" x1="1417" y1="193" x2="1417" y2="287"/><line class="thin" x1="1429" y1="193" x2="1429" y2="287"/><line class="thin" x1="1441" y1="193" x2="1441" y2="287"/><line class="thin" x1="1453" y1="193" x2="1453" y2="287"/>
<circle class="ves" cx="1381" cy="384" r="12"/><path d="M1374 379 H1388 L1381 391 z" fill="var(--truck)"/>
<text class="t2" x="1381" y="148" text-anchor="middle">คูลลิ่งทาวเวอร์</text>
<text class="n" x="1363" y="388" text-anchor="end">ปั๊มคอนเดนเซอร์</text>
<text class="pl" x="1312" y="446" text-anchor="middle">น้ำคูลลิ่ง</text>
<rect class="ves" x="940" y="466" width="16" height="26"/><rect class="ves" x="1136" y="466" width="16" height="26"/>
<rect class="ves" x="860" y="490" width="372" height="62" rx="31"/>
<rect class="ves" x="940" y="552" width="16" height="14"/><rect class="ves" x="1136" y="552" width="16" height="14"/>
<text class="t2" x="1046" y="527" text-anchor="middle">Receiver</text>
<text class="pl" x="533" y="30" text-anchor="middle">ท่อดูด</text>
<text class="pl" x="985" y="30" text-anchor="middle">ท่อส่ง</text>
<text class="pl" x="700" y="564" text-anchor="middle">น้ำยาเหลว</text>
<text class="pl" x="657" y="511" text-anchor="middle">แก๊สร้อน (ละลายน้ำแข็ง)</text>
<text class="pl" x="520" y="556" text-anchor="middle">วาล์วจ่ายน้ำยา</text>
</svg>`;

const msCount = (n) => Number(n).toLocaleString("en-US");
const msSet = (v) => v !== null && v !== undefined && v !== "";

function systemCard(m, motors) {
  const box = el("div", { class: "ms-loop" });
  box.innerHTML = MS_PICTURE;                                   // the fixed drawing; what is typed by people goes in as textContent below
  const put = (key, text, known) => { const t = box.querySelector(`[data-ms="${key}"]`); t.textContent = text; t.classList.toggle("unk", !known); };
  const motor = (motors || []).find((r) => r.kw !== null && r.kw !== undefined);
  const comp = [[m.make, m.model].filter(Boolean).join(" "), motor ? `${mmFig(motor.kw)} kW` : ""].filter(Boolean).join(" · ");
  put("comp", comp || "ไม่ทราบรุ่น", !!comp);
  const tubes = msSet(m.freezer_tubes);
  put("tubes", tubes ? `${msCount(m.freezer_tubes)} หลอด${msSet(m.freezer_plugged) ? ` · อุดแล้ว ${msCount(m.freezer_plugged)}` : ""}` : "ไม่ทราบจำนวนหลอด", tubes);
  box.querySelectorAll("[data-go]").forEach((unit) => {
    const go = () => { const to = $(unit.dataset.go); if (to && !to.hidden) to.scrollIntoView({ behavior: "smooth", block: "center" }); };
    unit.addEventListener("click", go);
    unit.addEventListener("keydown", (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); go(); } });
  });
  const key = (cls, text) => el("span", {}, el("i", { class: cls }), text);
  return el("section", { class: "card mm-card ms-card" }, el("h3", { text: "ระบบทำความเย็น" }), el("div", { class: "ms-frame" }, box,
    el("div", { class: "ms-legend" }, key("ms-k-suction", "ท่อดูด"), key("ms-k-discharge", "ท่อส่ง · แก๊สร้อน"), key("ms-k-liquid", "น้ำยาเหลว"),
      key("ms-k-water", "น้ำ"), key("ms-unitkey", "มีสเปค กดเพื่อดู"))));
}

// The tube plate seen from the end: a plain drawing of a plate full of tubes (square ones for หลอดเหลี่ยม), not a count of its own.
function freezerPlate(m) {
  const square = m.tube_type === "หลอดเหลี่ยม";
  const dots = [];
  for (let r = -6; r <= 6; r++) {
    for (let c = -7; c <= 7; c++) {
      const x = 150 + c * 11 + (r % 2 ? 5.5 : 0), y = 96 + r * 9.6, d = Math.hypot(x - 150, y - 96);
      if (d < 66 && d > 10) dots.push(square ? `<rect x="${x - 3}" y="${y - 3}" width="6" height="6"/>` : `<circle cx="${x}" cy="${y}" r="3.1"/>`);
    }
  }
  const box = el("div", { class: "ms-plate" });
  box.innerHTML = `<svg class="ms-svg" viewBox="0 0 300 250" role="img" aria-label="แผ่นหน้าหลอด"><circle class="shell" cx="150" cy="96" r="78"/><g class="dots">${dots.join("")}</g>`
    + `<circle class="shell" cx="150" cy="96" r="9"/><text x="150" y="200" text-anchor="middle">แผ่นหน้าหลอด</text><text class="big" data-ms="plate" x="150" y="230" text-anchor="middle"></text></svg>`;
  const t = box.querySelector('[data-ms="plate"]');
  t.textContent = msSet(m.freezer_tubes) ? `${msCount(m.freezer_tubes)} หลอด` : "ไม่ทราบจำนวนหลอด";
  t.classList.toggle("unk", !msSet(m.freezer_tubes));
  return box;
}

// The freezer's spec as a ruled table like the motor's (owner: "table" = a ruled table with a header row): the tubes in use over
// the tubes plugged, as Δ sits over Y on the motor's.
function freezerCard(m) {
  const th = (text, cls = "") => el("th", { class: cls, text });
  const td = (v, cls = "", span = 1, unit = "") => el("td", { class: cls, rowspan: span > 1 ? span : null },
    msSet(v) ? v : mmUnknown(), msSet(v) && unit ? el("span", { class: "mm-sub", text: ` ${unit}` }) : null);
  const tubes = msSet(m.freezer_tubes) ? Number(m.freezer_tubes) : null, plugged = msSet(m.freezer_plugged) ? Number(m.freezer_plugged) : null;
  const maker = msSet(m.freezer_make) || msSet(m.freezer_year)
    ? el("span", {}, msSet(m.freezer_make) ? m.freezer_make : mmUnknown(), el("span", { class: "mm-sub", text: " · " }), msSet(m.freezer_year) ? String(m.freezer_year) : mmUnknown()) : "";
  return el("section", { class: "card mm-card ms-card" }, el("h3", { text: "ฟรีซเซอร์" }),
    el("div", { class: "ms-freezer" }, freezerPlate(m),
      el("div", { class: "tablewrap" }, el("table", { class: "mm-table ms-table" },
        el("thead", {}, el("tr", {}, th("ผู้ผลิต · ปีที่ติดตั้ง"), th("หลอดทั้งหมด", "num"), th("", "mm-conn"), th("จำนวน", "num"), th("ขนาดหลอด", "num"), th("ความยาวหลอด", "num"), th("วัสดุหลอด"), th(""))),
        el("tbody", {},
          el("tr", { class: "mm-first mm-d" }, td(maker, "", 2), td(tubes === null ? "" : el("span", { class: "mm-kw", text: msCount(tubes) }), "num", 2, "หลอด"),
            el("td", { class: "mm-conn", text: "ใช้งาน" }), td(tubes !== null && plugged !== null ? msCount(tubes - plugged) : "", "num mm-l"),
            td(m.freezer_tube_size, "num", 2), td(m.freezer_tube_length, "num", 2), td(m.freezer_tube_material, "", 2),
            el("td", { class: "mm-act", rowspan: 2 }, el("button", { class: "btn small", type: "button", text: "แก้ไข", onclick: () => openFreezerDialog(m) }))),
          el("tr", { class: "mm-y" }, el("td", { class: "mm-conn", text: "อุดแล้ว" }), td(plugged === null ? "" : msCount(plugged), "num mm-l")))))));
}

const FREEZER_FIELDS = [
  ["freezer_make", "ผู้ผลิต", { maxlength: 60 }], ["freezer_year", "ปีที่ติดตั้ง", { type: "number", placeholder: "เช่น 2019 หรือ 2562" }],
  ["freezer_tubes", "หลอดทั้งหมด (หลอด)", { type: "number" }], ["freezer_plugged", "อุดแล้ว (หลอด)", { type: "number" }],
  ["freezer_tube_size", "ขนาดหลอด", { maxlength: 40 }], ["freezer_tube_length", "ความยาวหลอด", { maxlength: 40 }],
  ["freezer_tube_material", "วัสดุหลอด", { maxlength: 40 }],
];
let freezerDraft = null;

function openFreezerDialog(m) {
  freezerDraft = { id: m.id };
  FREEZER_FIELDS.forEach(([k]) => { freezerDraft[k] = m[k] ?? ""; });
  $("fzTitle").textContent = `ฟรีซเซอร์ · ${m.name}`;
  fill($("fzBody"), el("div", { class: "mfields" }, ...FREEZER_FIELDS.map(([k, l, o]) => mfield(freezerDraft, k, l, o))),
    el("p", { class: "muted small", text: "ช่องที่เว้นว่างจะแสดงเป็น ไม่ทราบ" }));
  showErr("fzError", "");
  $("fzCancel").onclick = () => $("freezerDialog").close();
  $("fzSave").onclick = saveFreezer;
  $("freezerDialog").showModal();
}

async function saveFreezer() {
  showErr("fzError", "");
  const body = {};
  FREEZER_FIELDS.forEach(([k]) => { body[k] = String(freezerDraft[k] ?? "").trim(); });
  try {
    await api(`/api/machines/${freezerDraft.id}`, jsonOpts("PATCH", body));
    $("freezerDialog").close();
    await loadMachineryBase();
    await renderMachinePage();
  } catch (err) {
    showErr("fzError", err.message);
  }
}

// Called by the machine's page (machinery.js) once its motor table is drawn; motors = that machine's rows of /api/machine-motors.
function renderMachineSystem(m, motors) {
  const tube = !!m && m.kind === "เครื่อง" && m.active !== false;          // a brine-pond machine has no freezer column
  const picture = tube && m.condenser !== "Evaporative";                   // the picture has a cooling tower
  $("mdSystem").hidden = !picture;
  $("mdFreezer").hidden = !tube;
  fill($("mdSystem"), picture ? systemCard(m, motors) : null);
  fill($("mdFreezer"), tube ? freezerCard(m) : null);
}
