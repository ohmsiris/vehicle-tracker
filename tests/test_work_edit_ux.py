"""แก่งคอย work rows on the check page, the owner of 29 Nov 2026 on page 15 (SB-KK022 วิน เตีย: trip sheet 27 วัน / 9,175, the summary
page 7 read 24 วัน / 9,195): "field name not aligned. no place for me to edit total when its a reading error like this. 9175 is correct".

1. The work table is an aligned grid: its header and every row are laid on the same column template (static/inboxcheck.js
   ICK_WORK_GRID, app.css .ick-wk-r), ถูกแล้ว / ลบ in the row's own last column; every figure (วัน / OT / ค่าเที่ยว) a plain number box.
2. A row that disagrees with the other paper says so right there, per differing field, and puts it right: ใช้ของใบนี้ ... ที่หน้า 7 ด้วย /
   ใช้ของหน้า 7 ... ที่ใบนี้ (a fix of the OTHER page's row -- found by the person's code on the server, inbox.get work_pages[n].other,
   never a row number guessed), แก้หน้า 7 (that row's figures typed in place), เปิดหน้า 7. The same from the summary's side.
3. The fixes go through the one save (line_edits.work, app/inbox_ai.clean_work_edits); saved, the pay page's amber is gone.

Fakes only -- never the live database, never a paid read."""
import json

import pytest

from app import inbox, inbox_ai
from app import payroll as pw
from tests.test_advance_row_edits import FID
from tests.test_inbox import _client, db, fake_reader, readers  # noqa: F401 -- db / readers: the engine's in-memory inbox_files
from tests.test_inbox_ai import VEH
from tests.test_inbox_check_page import NODE, STATIC, run
from tests.test_payroll import MONTH, TODAY, one, rate, rule, src
from tests.test_payroll_kk_forfeit import kk, kk_file, kk_page, trip_page

# page 7: the summary -- SB-KK022 is its SECOND row (index 1), so a copy that guessed "row 0" would fix the wrong man
SUMMARY = kk_page([("SB-KK016", "นายโม เด", "31", "", "7458", "", False), ("SB-KK022", "วิน เตีย", "24", "", "9195", "", False)])
SHEET = trip_page(15, "022", "วิน เตีย", "27", "9175", bonus="yes")
OTHER = trip_page(12, "016", "ไม", "31", "7458", bonus="yes")                 # agrees with the summary


def pages():
    return json.loads(json.dumps([SUMMARY, OTHER, SHEET]))


def view_of(work=None):
    pv = {"half": "end", "ai_pages": pages(), "branch": "แก่งคอย", **({"line_edits": {"work": work}} if work else {})}
    return pw.work_pages_view(pv, ["แก่งคอย"])


def pay(work=None):
    people = [kk("SB-KK016", "โม เด", nickname="ไม"), kk("SB-KK022", "วิน เตีย")]
    rules = [rule("SB-KK016", "KK-DRV", bonus=True), rule("SB-KK022", "KK-DRV", bonus=True)]
    f = {**kk_file(*pages()), **({"work_edits": work} if work else {})}
    return pw.build(src(employees=people, rules=rules, rates=[rate(p["id"], 440) for p in people], advance_files=[f]), MONTH, TODAY)


def test_the_server_says_where_the_same_person_is_on_the_other_paper():
    v = view_of()
    assert v["15"]["other"] == {"0": {"n": 7, "key": "1", "say": "บันทึกการทำงาน"}} and v["15"]["differ"] == {"0": True}
    assert v["7"]["other"] == {"0": {"n": 12, "key": "0", "say": "ใบลงเวลา"}, "1": {"n": 15, "key": "0", "say": "ใบลงเวลา"}}
    assert v["7"]["differ"] == {"0": False, "1": True}
    # by the code AS SAVED: page 15 fixed to 016 points at the summary's first row; a row added on the summary is found by its id
    moved = view_of({"15": {"edits": {"0": {"code": "016"}}, "added": []}, "12": {"edits": {"0": {"code": "033"}}, "added": []}})
    assert moved["15"]["other"]["0"]["key"] == "0"
    # ... but with page 12 still 016's own sheet, page 15 is a second one: not his record, nowhere to copy to (review, 29 Nov 2026)
    assert view_of({"15": {"edits": {"0": {"code": "016"}}, "added": []}})["15"]["other"] == {}
    added = view_of({"7": {"edits": {"1": {"delete": True}}, "added": [{"id": "w1", "code": "SB-KK022", "name": "", "days": 27.0, "ot": "",
                                                                         "trip": 9175.0, "note": "", "bonus": ""}]}})
    assert added["15"]["other"]["0"] == {"n": 7, "key": "+w1", "say": "บันทึกการทำงาน"} and added["15"]["differ"]["0"] is False
    # nobody on the other paper: no place to copy to
    alone = pw.work_pages_view({"half": "end", "ai_pages": [json.loads(json.dumps(SHEET))]}, ["แก่งคอย"])
    assert alone["15"]["other"] == {} and alone["15"]["compare"] == {"0": "ไม่มีในบันทึกการทำงาน"}
    # another branch's file: the sheet is not used, nothing offered
    assert pw.work_pages_view({"half": "end", "ai_pages": pages()}, ["สระบุรี"])["15"]["other"] == {}


# --------------------------------------------------------------------------------------------- the check page (static/inboxcheck.js, in Node)
@pytest.fixture
def data():
    if NODE is None:
        pytest.skip("Node is not installed")
    pv = {"half": "end", "ai_pages": pages(), "branch": "แก่งคอย"}
    return {"preview": pv, "accounts": [], "vehicles": VEH, "work_pages": json.loads(json.dumps(pw.work_pages_view(pv, ["แก่งคอย"])))}


STAND_IN = """
  const made = [];
  globalThis.el = (tag, attrs, ...kids) => { const n = { tag, attrs: attrs || {}, kids: kids.flat().filter((k) => k != null && k !== false),
    className: (attrs || {}).class || "", classList: { toggle() {} }, addEventListener() {}, set textContent(t) { this._t = t; },
    get textContent() { return this._t; } };
    made.push(n); return n; };
  globalThis.document = { querySelector: () => null };
  globalThis.ickRepaint = () => {};
  globalThis.fill = (box, ...k) => { box.kids = k.filter(Boolean); };
  const words = (n) => typeof n === "string" ? n : !n || n.hidden ? "" : [n.attrs.text || "", n._t || "", ...(n.kids || []).map(words)].join(" ");
  const find = (n, pred, out = []) => { if (n && typeof n === "object") { if (pred(n)) out.push(n); for (const k of n.kids || []) find(k, pred, out); } return out; };
  const cls = (n) => String(n.className || n.attrs.class || "");
  ick.f = DATA; ick.saved = ickCopy(DATA.preview.line_edits); ick.draft = ickCopy(ick.saved); ick.editable = true;
"""


def test_the_header_and_every_row_share_one_column_template(data, tmp_path):
    got = run("(() => {" + STAND_IN + """
      const out = {};
      for (const n of [7, 15]) {
        const card = ickWorkEl({ n, image: true });
        const rows = find(card, (x) => cls(x).split(" ").includes("ick-wk-r"));
        const cellsOf = (r) => r.kids.filter((k) => k && cls(k).split(" ").includes("c") && !cls(k).split(" ").includes("c-off"));
        const offs = (r) => r.kids.filter((k) => k && cls(k).split(" ").includes("c-off"));
        out[n] = { templates: [...new Set(rows.map((r) => r.attrs.style))], head: rows[0].kids.map((k) => k.attrs.text),
          counts: rows.map((r) => cellsOf(r).length), fields: rows.slice(1).map((r) => cellsOf(r).map((c) => cls(c).split(" ")[1])),
          numbers: rows.slice(1).map((r) => cellsOf(r).filter((c) => /c-(days|ot|trip)\\b/.test(cls(c))).map((c) => c.kids.filter((k) => k.tag === "input" && k.attrs.inputmode === "decimal").length)),
          ok: rows.slice(1).map((r) => words(cellsOf(r).find((c) => cls(c).includes("c-act")))),
          off: rows.map((r) => offs(r).length), offCls: rows.slice(1).map((r) => cls(r).split(" ").includes("has-off")) };
      }
      out.grid = ICK_WORK_GRID;
      return out;
    })()""", data, tmp_path)
    for n, kind in ((7, "table"), (15, "trip")):
        g = got[str(n)]
        cols = got["grid"][kind]
        assert g["templates"] == ["--wk-cols: " + " ".join(c[2] for c in cols)], n        # header and rows: the very same template
        assert g["head"] == [c[1] for c in cols] and set(g["counts"]) == {len(cols)}
        assert all(f == [f"c-{c[0]}" for c in cols] for f in g["fields"])                  # each cell in its own column, in order
        assert all(x == [1, 1, 1] for x in g["numbers"])                                   # วัน / OT / ค่าเที่ยว: a number box each
        assert all("ถูกแล้ว" in t and "ลบ" in t for t in g["ok"])                         # ถูกแล้ว on every row, in the row
        # วันหยุด is no column (review, 29 Nov 2026): a line of its own under a trip sheet's figures, none on a summary row without one
        assert g["off"] == [0] + [1 if kind == "trip" else 0] * (len(g["off"]) - 1), n
        assert g["offCls"] == [kind == "trip"] * len(g["offCls"]), n
    assert got["grid"]["trip"][-1][0] == got["grid"]["table"][-1][0] == "act"
    assert len(got["grid"]["trip"]) == len(got["grid"]["table"]) == 7 and all(c[0] != "off" for k in ("trip", "table") for c in got["grid"][k])


def test_the_matched_name_is_a_line_of_its_own_never_inside_the_code_cell(data, tmp_path):
    """Owner, 28 Dec 2026 ("a lot of misalignments"): "= SB-KK061 ชื่อในทะเบียน" hung out of the 92 px รหัส cell, so a name that took two
    lines was printed over it. It is a child of the row (a grid line across it, app.css .ick-wk-who), and the row says it has one."""
    got = run("(() => {" + STAND_IN + """
      const out = {};
      for (const n of [7, 15]) {
        const rows = find(ickWorkEl({ n, image: true }), (x) => cls(x).split(" ").includes("ick-wk-r")).slice(1);
        const isWho = (k) => cls(k).split(" ").includes("ick-wk-who");
        out[n] = rows.map((r) => ({ own: r.kids.filter(isWho).length, deep: find(r, isWho).length, has: cls(r).split(" ").includes("has-who"),
          inCode: find(r.kids.find((k) => cls(k).includes("c-code")), isWho).length, text: words(r.kids.find(isWho)).trim() }));
      }
      return out;
    })()""", data, tmp_path)
    rows = got["7"] + got["15"]
    assert rows and any(r["own"] for r in rows)
    for r in rows:
        assert r["inCode"] == 0 and r["deep"] == r["own"] <= 1
        assert r["has"] == bool(r["own"])
        assert not r["own"] or r["text"].startswith("= SB-")
    css = (STATIC / "app.css").read_text(encoding="utf-8")
    assert ".ick-wk-r > .ick-wk-who { grid-column: 1 / -1;" in css and "white-space: nowrap" not in css.split(".ick-wk-r > .ick-wk-who")[1].split("}")[0]


def test_the_mismatch_note_offers_both_ways_and_the_other_pages_editor(data, tmp_path):
    got = run("(() => {" + STAND_IN + """
      const note = (n, key) => { const card = ickWorkEl({ n, image: true });
        const row = find(card, (x) => x.attrs["data-work-key"] === `${n}:${key}`)[0];
        return words(find(row, (x) => cls(x).startsWith("ick-wk-x"))[0]); };
      const out = { sheet: note(15, "0"), summary: note(7, "1"), fine: note(7, "0") };
      ick.workOpen = new Set(["15:0"]);
      const card = ickWorkEl({ n: 15, image: true });
      out.editor = find(card, (x) => cls(x) === "ick-wk-ed").map(words);
      out.boxes = find(card, (x) => x.tag === "input" && /หน้า 7$/.test(x.attrs["aria-label"] || "")).map((x) => [x.attrs["aria-label"], x.attrs.value]);
      ick.f = { ...DATA, can_edit_rows: false };
      out.ro = note(15, "0");
      return out;
    })()""", data, tmp_path)
    s = got["sheet"]
    assert "บันทึกการทำงาน หน้า 7: 24 วัน · ค่าเที่ยว 9,195.00 — ใบนี้: 27 วัน · ค่าเที่ยว 9,175.00 · คัดลอกไม่ตรง จ่ายตามใบนี้" in s
    assert "ใช้ของใบนี้ (27 วัน · ค่าเที่ยว 9,175.00) ที่หน้า 7 ด้วย" in s and "ใช้ของหน้า 7 (24 วัน · ค่าเที่ยว 9,195.00) ที่ใบนี้" in s
    assert "แก้หน้า 7" in s and "เปิดหน้า 7" in s
    m = got["summary"]
    assert "ใบลงเวลา หน้า 15: 27 วัน · ค่าเที่ยว 9,175.00 — แถวนี้: 24 วัน · ค่าเที่ยว 9,195.00 · แถวนี้คัดลอกไม่ตรง จ่ายตามใบลงเวลา" in m
    assert "ใช้ของแถวนี้ (24 วัน · ค่าเที่ยว 9,195.00) ที่ใบลงเวลา หน้า 15 ด้วย" in m and "ใช้ของใบลงเวลา หน้า 15 (27 วัน · ค่าเที่ยว 9,175.00) ที่แถวนี้" in m
    assert "ตรงกับใบลงเวลา หน้า 12" in got["fine"] and "ใช้ของ" not in got["fine"]
    assert got["boxes"] == [["วัน บันทึกการทำงาน หน้า 7", "24"], ["ค่าเที่ยว บันทึกการทำงาน หน้า 7", "9195"], ["OT ชม. บันทึกการทำงาน หน้า 7", ""]]
    assert "บันทึกการทำงาน หน้า 7 (วิน เตีย):" in got["editor"][0]
    # who may not fix pay sees what differs and the page link, no buttons
    assert "หน้า 7: 24 วัน" in got["ro"] and "ใช้ของ" not in got["ro"] and "แก้หน้า 7" not in got["ro"] and "เปิดหน้า 7" in got["ro"]


def test_copying_across_writes_the_other_pages_row_by_the_persons_code(data, tmp_path):
    got = run("(() => {" + STAND_IN + """
      const view = (n) => ickWorkView(n, ickWorkOf(DATA, n), ick.draft);
      const out = {};
      out.copied = ickWorkAcross(15, view(15)[0], true);                    // ใช้ของใบนี้ ... ที่หน้า 7 ด้วย
      out.there = ickPayload(ick.draft).work;
      out.after = ickWorkOther(15, view(15)[0]);
      out.after = { fields: out.after.fields, pending: out.after.pending };
      out.n = ickCount(ick.saved, ick.draft);
      out.again = ickWorkAcross(15, view(15)[0], true);                     // they agree now: nothing to copy
      ick.draft = ickCopy(ick.saved);
      ickWorkAcross(15, view(15)[0], false);                                // ใช้ของหน้า 7 ... ที่ใบนี้
      out.here = ickPayload(ick.draft).work;
      ick.draft = ickCopy(ick.saved);
      ickWorkAcross(7, view(7)[1], false);                                  // from the summary's side: ใช้ของใบลงเวลา หน้า 15 ที่แถวนี้
      out.fromSummary = ickPayload(ick.draft).work;
      ick.draft = ickCopy(ick.saved);
      const o = ickWorkOther(15, view(15)[0]);                              // แก้หน้า 7: typed in place, onto that row
      ickWorkSet(o.n, o.view, "trip", "9,175");
      out.typed = ickPayload(ick.draft).work;
      out.typedFields = ickWorkOther(15, view(15)[0]).fields;
      ickWorkSet(o.n, ickWorkOther(15, view(15)[0]).view, "trip", "9195");   // typed back: no fix left
      out.back = ickPayload(ick.draft).work || {};
      // a code being retyped: the server's match is of the saved code -- nothing offered until it is saved
      ickWorkSet(15, view(15)[0], "code", "016");
      out.retyped = ickWorkOther(15, view(15)[0]);
      return out;
    })()""", data, tmp_path)
    assert got["copied"] == ["days", "trip"]
    assert got["there"] == {"7": {"edits": {"1": {"days": 27, "trip": 9175}}, "added": []}}           # row 1: SB-KK022's, not row 0
    assert got["after"] == {"fields": [], "pending": True} and got["n"] == 1 and got["again"] == []
    assert got["here"] == {"15": {"edits": {"0": {"days": 24, "trip": 9195}}, "added": []}}
    assert got["fromSummary"] == got["there"]
    assert got["typed"] == {"7": {"edits": {"1": {"trip": "9,175"}}, "added": []}} and got["typedFields"] == ["days"]
    assert got["back"] == {} and got["retyped"] is None
    # what the page sends is what the save accepts
    pv = {"ai_pages": pages()}
    assert inbox_ai.clean_work_edits(pv, got["there"]) == {"7": {"edits": {"1": {"days": 27.0, "trip": 9175.0}}, "added": []}}


def test_the_sheets_figures_copied_to_the_summary_clear_the_pay_pages_note():
    before = one(pay(), "SB-KK022")["cells"]
    assert (before["days"]["state"], before["trip"]["state"]) == ("ok", "ok")
    assert "คัดลอกไม่ตรง: ใบลงเวลา หน้า 15: 9,175 · บันทึกการทำงาน หน้า 7: 9,195 — จ่ายตามใบลงเวลา" in before["trip"]["note"]
    fix = inbox_ai.clean_work_edits({"ai_pages": pages()}, {"7": {"edits": {"1": {"days": 27, "trip": 9175}}, "added": []}})
    after = one(pay(fix), "SB-KK022")["cells"]
    assert (after["days"]["state"], after["days"]["value"], after["trip"]["state"], after["trip"]["value"]) == ("ok", 27, "ok", 9175)
    assert "ตรงกับบันทึกการทำงาน (เอกสาร 340 หน้า 7)" in after["trip"]["note"] and "ไม่ตรง" not in after["trip"]["note"]
    assert one(pay(fix), "SB-KK016")["cells"]["trip"]["state"] == "ok"                 # the first row untouched
    assert view_of(fix)["15"]["differ"] == {"0": False} and view_of(fix)["7"]["differ"]["1"] is False


# --------------------------------------------------------------------------------------------- review fixes, 29 Nov 2026
DUP_SHEET = trip_page(16, "022", "วิน", "26", "8000", bonus="yes")             # a second sheet read as 022: a misread code
DUP_SUMMARY = kk_page([("SB-KK022", "วิน เตีย", "20", "", "5000", "", False)], n=8)   # SB-KK022 again on the summary's page 8


def dup_pages():
    return json.loads(json.dumps([SUMMARY, DUP_SUMMARY, OTHER, SHEET, DUP_SHEET]))


def test_a_code_twice_in_the_file_gets_no_copy_only_the_row_the_pay_page_uses():
    v = pw.work_pages_view({"half": "end", "ai_pages": dup_pages(), "branch": "แก่งคอย"}, ["แก่งคอย"])
    # the pay page's records: sheet page 15 (the first) and summary page 7 -- they still point at each other
    assert v["15"]["other"] == {"0": {"n": 7, "key": "1", "say": "บันทึกการทำงาน"}}
    assert v["7"]["other"]["1"] == {"n": 15, "key": "0", "say": "ใบลงเวลา"}
    # the second sheet and the second summary row: nowhere to copy to, told why, to be checked
    assert v["16"]["other"] == {} and v["16"]["differ"] == {"0": True}
    assert v["16"]["compare"]["0"] == "รหัสนี้มีอีกใบในไฟล์นี้ (หน้า 15) — หน้าคำนวณเงินเดือนใช้ใบนั้น ตรวจรหัสกับรูป"
    assert v["8"]["other"] == {} and v["8"]["differ"] == {"0": True}
    assert v["8"]["compare"]["0"] == "รหัสนี้มีอีกแถวในไฟล์นี้ (หน้า 7) — หน้าคำนวณเงินเดือนใช้แถวนั้น ตรวจรหัสกับรูป"
    # the first sheet's code fixed to another man's: the second sheet is now 022's record, and it is offered the copy
    moved = pw.work_pages_view({"half": "end", "ai_pages": dup_pages(), "branch": "แก่งคอย",
                                "line_edits": {"work": {"15": {"edits": {"0": {"code": "033"}}, "added": []}}}}, ["แก่งคอย"])
    assert moved["16"]["other"] == {"0": {"n": 7, "key": "1", "say": "บันทึกการทำงาน"}}


def test_the_second_sheet_offers_no_copy_on_the_check_page(tmp_path):
    if NODE is None:
        pytest.skip("Node is not installed")
    pv = {"half": "end", "ai_pages": dup_pages(), "branch": "แก่งคอย"}
    d = {"preview": pv, "accounts": [], "vehicles": VEH, "work_pages": json.loads(json.dumps(pw.work_pages_view(pv, ["แก่งคอย"])))}
    got = run("(() => {" + STAND_IN + """
      const note = (n, key) => { const card = ickWorkEl({ n, image: true });
        const row = find(card, (x) => x.attrs["data-work-key"] === `${n}:${key}`)[0];
        return words(find(row, (x) => cls(x).startsWith("ick-wk-x"))[0]); };
      const v16 = ickWorkView(16, ickWorkOf(DATA, 16), ick.draft)[0];
      return { dup: note(16, "0"), other: ickWorkOther(16, v16), copied: ickWorkAcross(16, v16, true), n: ickCount(ick.saved, ick.draft) };
    })()""", d, tmp_path)
    assert "รหัสนี้มีอีกใบในไฟล์นี้ (หน้า 15)" in got["dup"] and "ใช้ของ" not in got["dup"] and "แก้หน้า" not in got["dup"]
    assert got["other"] is None and got["copied"] == [] and got["n"] == 0


def test_the_other_rows_code_retyped_offers_no_copy(data, tmp_path):
    got = run("(() => {" + STAND_IN + """
      const view = (n) => ickWorkView(n, ickWorkOf(DATA, n), ick.draft);
      const note = (n, key) => { const card = ickWorkEl({ n, image: true });
        const row = find(card, (x) => x.attrs["data-work-key"] === `${n}:${key}`)[0];
        return words(find(row, (x) => cls(x).startsWith("ick-wk-x"))[0]); };
      ickWorkSet(7, view(7)[1], "code", "SB-KK023");                     // page 7 row 11 retyped, not saved
      const out = { other: ickWorkOther(15, view(15)[0]), copied: ickWorkAcross(15, view(15)[0], true), sheet: note(15, "0"),
                    work: ickPayload(ick.draft).work };
      return out;
    })()""", data, tmp_path)
    assert got["other"] is None and got["copied"] == []
    assert "ใช้ของ" not in got["sheet"] and "แก้หน้า" not in got["sheet"] and "บันทึกการทำงาน หน้า 7: 24 วัน" in got["sheet"]
    assert got["work"] == {"7": {"edits": {"1": {"code": "SB-KK023"}}, "added": []}}           # only the retyped code, no figures


def test_the_other_pages_editor_closes_when_it_has_nothing_to_do(data, tmp_path):
    got = run("(() => {" + STAND_IN + """
      const view = (n) => ickWorkView(n, ickWorkOf(DATA, n), ick.draft);
      const wp = ickWorkOf(DATA, 15);
      let v = view(15)[0];
      const has = (c) => find(c.box, (x) => cls(x) === "ick-wk-ed").length;
      const out = {};
      ick.workOpen = new Set(["15:0"]);
      let c = ickWorkCrossEl({ n: 15 }, wp, () => v, () => {});
      out.open = has(c);
      // typed in the editor until the two agree: the editor stays (the cursor in it), with its close button
      const o = ickWorkOther(15, v);
      ickWorkSet(o.n, o.view, "days", "27");
      ickWorkSet(o.n, ickWorkOther(15, v).view, "trip", "9175");
      c.paint(false);
      out.agreeOpen = has(c);
      out.agreeWords = words(c.box);
      // drawn again (a repaint, a save): nothing left to fix -- the editor closed
      c = ickWorkCrossEl({ n: 15 }, wp, () => v, () => {});
      out.redrawn = has(c);
      out.keyLeft = ick.workOpen.has("15:0");
      // opened again on a disagreement, then this row's code retyped: no row to write to -- the editor goes, not left typing into nothing
      ick.draft = ickCopy(ick.saved); v = view(15)[0];
      ick.workOpen = new Set(["15:0"]);
      c = ickWorkCrossEl({ n: 15 }, wp, () => v, () => {});
      out.reopened = has(c);
      ickWorkSet(15, v, "code", "016"); v = view(15)[0];
      c.paint(false);
      out.retyped = has(c);
      out.retypedKey = ick.workOpen.has("15:0");
      out.aria = [c.box.attrs.role, c.box.attrs["aria-colspan"]];
      return out;
    })()""", data, tmp_path)
    assert got["open"] == 1 and got["agreeOpen"] == 1
    assert "ตรงกับบันทึกการทำงาน หน้า 7 (รอบันทึก)" in got["agreeWords"] and "ปิดช่องแก้หน้า 7" in got["agreeWords"]
    assert got["redrawn"] == 0 and got["keyLeft"] is False
    assert got["reopened"] == 1 and got["retyped"] == 0 and got["retypedKey"] is False
    assert got["aria"] == ["cell", "7"]                                         # the whole row: 7 columns (วันหยุด is a line, not a column)


def test_a_new_file_starts_with_every_editor_closed():
    src_js = open("static/inboxcheck.js", encoding="utf-8").read()
    reset = next(ln for ln in src_js.splitlines() if ln.strip().startswith("if (ick.id !== id) {"))
    assert "ick.workOpen = new Set();" in reset


# --------------------------------------------------------------------------------------------- the one save, end to end
@pytest.fixture
def engine(monkeypatch, db, readers):
    monkeypatch.setattr(inbox_ai, "_vehicles", lambda: VEH)
    monkeypatch.setattr(inbox_ai, "_cash_fuel_lines", lambda m, b, h: [])
    monkeypatch.setattr(inbox_ai, "_earlier_docs", lambda *a: [])
    readers.append(fake_reader("scan", 0, log=[]))


def test_a_copy_saved_once_is_on_both_papers_and_the_pay_page_forgets(db, engine, monkeypatch):
    from app import supabase
    monkeypatch.setattr(supabase, "configured", lambda: False)
    rs = [{**SUMMARY, "n": 7, "summary": "บันทึกการทำงาน", "branch_hints": ["แก่งคอย"]}, {**SHEET, "n": 8, "summary": "ใบลงเวลา", "branch_hints": ["แก่งคอย"]}]
    pv = inbox_ai.from_pages(json.loads(json.dumps(rs)), "สิ้นเดือน.pdf", {})
    db.rows[FID] = {"id": FID, "file_name": "สิ้นเดือน.pdf", "kind": "scan", "status": "read", "storage_path": f"inbox/{FID}.pdf",
                    "mime_type": "application/pdf", "batches": [], "choices": {}, "branches": ["แก่งคอย"], "_t": 0, "sha256": "s",
                    "ai_usage": {"model": "m", "calls": 8, "input_tokens": 8000, "output_tokens": 1600}, "month": "2026-11", "half": "end",
                    "preview": json.loads(json.dumps({**pv, "half": "end"}))}
    got = inbox.get(FID)                                                     # GET: reads only
    assert got["work_pages"]["8"]["other"] == {"0": {"n": 7, "key": "1", "say": "บันทึกการทำงาน"}} and got["work_pages"]["8"]["differ"]["0"]
    assert "line_edits" not in db.rows[FID]["preview"]
    pw._answers["x"] = "old"
    out = inbox.save_edits(FID, {"edits": {}, "added": [], "work": {"7": {"edits": {"1": {"days": 27, "trip": 9175}}, "added": []}}},
                           version=got["edits_version"])
    assert "x" not in pw._answers                                            # the pay page reads it at once
    assert out["work_pages"]["8"]["differ"] == {"0": False} and out["work_pages"]["7"]["differ"]["1"] is False
    assert db.rows[FID]["preview"]["line_edits"]["work"] == {"7": {"edits": {"1": {"days": 27.0, "trip": 9175.0}}, "added": []}}
    # without the employees menu: refused, as any work fix
    with pytest.raises(inbox.Forbidden):
        inbox.save_edits(FID, {"edits": {}, "added": [], "work": {"7": {"edits": {"1": {"days": 24}}, "added": []}}}, see_pay=False,
                         version=out["edits_version"])


def test_a_name_misread_stops_being_a_doubt_once_the_owner_checked_his_row():
    """Owner, 29 Nov 2026: "already fixed but it doesnt update again" -- the paper's misread name kept the row amber after he fixed it."""
    from datetime import date
    from app import payroll as pw
    person = {"full_name": "หล่ายเมียววิน", "nickname": None}
    row = {"code": "SB-KK029", "name": "นส่ายเมี่ยววิน", "days": 27.0, "ot": None, "trip": 7600.0, "note": "", "unsure": False,
           "clash": "", "short": "เอกสาร 340", "page": 22}
    def run(w):
        cells = {"days": pw.NA, "ot": pw.NA, "trip": pw.cell("ok", 0, "0")}
        pw.apply_work(cells, w, date(2026, 10, 26), date(2026, 11, 25), {}, person)
        return cells["days"]
    first = run(dict(row))
    assert first["state"] == "carry" and "ไม่ตรงกับชื่อในระบบ หล่ายเมียววิน" in first["note"]
    assert run({**row, "edited": True})["state"] == "ok"
    assert run({**row, "table": {"edited": True}})["state"] == "ok"


def test_a_month_of_no_work_needs_no_trip_money():
    """SB-KK047, 11/2026: left without working (owner, 29 Nov 2026) -- 0 days, an empty ค่าเที่ยว is not a doubt."""
    from datetime import date
    from app import payroll as pw
    row = {"code": "SB-KK047", "name": "นายอาธง", "days": 0.0, "ot": None, "trip": None, "note": "", "unsure": False, "clash": "",
           "short": "เอกสาร 340", "page": 7, "edited": True}
    cells = {"days": pw.NA, "ot": pw.NA, "trip": pw.cell("miss", None, "", "ยังไม่มีค่าเที่ยว")}
    pw.apply_work(cells, row, date(2026, 10, 26), date(2026, 11, 25), {}, {"full_name": "อาธง"})
    assert cells["days"]["state"] == "ok" and (cells["trip"]["state"], cells["trip"]["value"]) == ("ok", 0)


def test_days_off_on_the_summary_show_on_asking(data, tmp_path):
    """วันหยุด is a line under the figures (review, 29 Nov 2026): on a summary row only once ใส่วันหยุด is pressed (or the row has one)."""
    got = run("(() => {" + STAND_IN + """
      const rows = (card) => find(card, (x) => cls(x).split(" ").includes("ick-wk-r") && !cls(x).split(" ").includes("head"));
      const offs = (card) => rows(card).map((r) => find(r, (x) => cls(x).split(" ").includes("c-off")).length);
      const btn = (card) => find(card, (x) => x.tag === "button" && /วันหยุด/.test(x.attrs.text || ""))[0];
      const out = { before: offs(ickWorkEl({ n: 7, image: true })), say: btn(ickWorkEl({ n: 7, image: true })).attrs.text,
        tripBtn: !!btn(ickWorkEl({ n: 15, image: true })) };
      ick.offOn = new Set([7]);
      const card = ickWorkEl({ n: 7, image: true });
      out.after = offs(card);
      out.sayAfter = btn(card).attrs.text;
      out.label = words(find(rows(card)[0], (x) => cls(x).split(" ").includes("c-off"))[0]);
      return out;
    })()""", data, tmp_path)
    assert set(got["before"]) == {0} and got["say"] == "ใส่วันหยุด" and got["tripBtn"] is False
    assert set(got["after"]) == {1} and got["sayAfter"] == "ซ่อนช่องวันหยุดที่ว่าง" and "วันหยุด" in got["label"]
