"""เวลาทำงาน, the top of the page (owner, 29 Dec 2026: "i think this is bad design ... so many confusing buttons and why do we have one
table for both saraburi and kk when we already have the change branch button above"). static/attendance_top.js: ONE branch switch that
the grid, the counts and the ใบลงเวลา tab all follow, the steps as tabs, and one line in place of the nine tiles. Its pure helpers run in
Node (skipped without it) on the made-up month of tests/test_attendance_grid.py -- never the live database."""
import re
from pathlib import Path

import pytest

from tests.test_attendance_grid import js
from tests.test_payroll_page import NODE

node = pytest.mark.skipif(NODE is None, reason="Node is not installed")
STATIC = Path(__file__).resolve().parent.parent / "static"
UPS = [{"filename": "dec.xls", "period_start": "2026-11-26", "period_end": "2026-12-25"},
       {"filename": "nov2.xls", "period_start": "2026-10-26", "period_end": "2026-11-25"},
       {"filename": "nov1.xls", "period_start": "2026-10-26", "period_end": "2026-11-25"}]
# ลามิน and สมชาย are สระบุรี, แดง is แก่งคอย, and one person has no branch written (with one LINE ไม่ตรง day)
PEOPLE = 'const P = [DATA.a, DATA.b, DATA.c, { ...DATA.c, employee_id: "W4", branch: "", line: { mismatch: [{ date: "2026-10-30" }] } }];'


@node
def test_each_branch_counts_its_own_waiting_cells(tmp_path):
    got = js(PEOPLE + """
      const pick = (t) => [t.people, t.days, t.open, t.decided, t.single, t.short, t.twice, t.truck, t.double, t.line];
      return { names: atBranchNames(P), two: atBranchNames([DATA.a, DATA.c]), none: atBranchNames([]),
        srb: pick(atBranchTally(P, "สระบุรี")), kk: pick(atBranchTally(P, "แก่งคอย")), blank: pick(atBranchTally(P, "—")), all: pick(atBranchTally(P, null)) };""",
             tmp_path=tmp_path)
    # the two sites always, in the plant's order; another name only when someone with times carries it
    assert got["names"] == ["สระบุรี", "แก่งคอย", "—"] and got["two"] == got["none"] == ["สระบุรี", "แก่งคอย"]
    # สระบุรี: ลามิน waits on 28/10 (ขาเดียว), 02/11 and 13/11 (ไม่ครบเวลา), สมชาย on 26/10 and 20/11; four flags are decided. The เด็กรถ
    # day still unchecked (02/11) is one of those cells already, so it is not counted twice
    assert got["srb"] == [2, 14, 5, 4, 2, 3, 0, 1, 1, 0]
    assert got["kk"] == [1, 1, 0, 0, 0, 0, 0, 0, 0, 0]
    assert got["blank"] == [1, 1, 0, 0, 0, 0, 0, 0, 0, 1]
    assert got["all"] == [4, 16, 5, 4, 2, 3, 0, 1, 1, 1]


@node
def test_the_bar_says_how_far_the_deciding_is(tmp_path):
    got = js(PEOPLE + """
      return [atProgress(atBranchTally(P, "สระบุรี")), atProgress(atBranchTally(P, "แก่งคอย")), atProgress({ open: 1, decided: 999 }), atProgress({ open: 0, decided: 3 })];""",
             tmp_path=tmp_path)
    assert got == [{"total": 9, "pct": 44}, {"total": 0, "pct": 0},
                   {"total": 1000, "pct": 99},              # one cell still waits: never "100%"
                   {"total": 3, "pct": 100}]


@node
def test_the_chips_are_the_kinds_that_wait(tmp_path):
    got = js(PEOPLE + """
      const srb = atBranchTally(P, "สระบุรี"), kk = atBranchTally(P, "แก่งคอย");
      return [atChipList(srb, ""), atChipList(kk, ""), atChipList(kk, "short"), atChipList({ ...kk, truck_people: 1 }, "")];""", tmp_path=tmp_path)
    assert got[0] == [["", "ทั้งหมด", 5], ["single", "สแกนขาเดียว", 2], ["short", "ไม่ครบเวลา", 3], ["truck", "เด็กรถรอตรวจ", 1], ["double", "ควบกะ", 1]]
    assert got[1] == [["", "ทั้งหมด", 0]]                                    # nothing waits: no row of dead buttons
    assert got[2] == [["", "ทั้งหมด", 0], ["short", "ไม่ครบเวลา", 0]]          # the kind picked stays, so it can be let go
    assert got[3] == [["", "ทั้งหมด", 0], ["truck", "วันเด็กรถ", None]]        # เด็กรถ days all checked: still a way to see them


@node
def test_a_visit_opens_on_the_branch_asked_for_then_the_one_shown_last(tmp_path):
    got = js("""
      const N = ["สระบุรี", "แก่งคอย"];
      return [atBranchPick(N, "แก่งคอย", "สระบุรี", "สระบุรี"), atBranchPick(N, null, "แก่งคอย", "สระบุรี"), atBranchPick(N, "", null, "แก่งคอย"),
              atBranchPick(N, "ลพบุรี", null, "เก่า"), atBranchPick(N, null, null, null)];""", tmp_path=tmp_path)
    # a person's or the slips' branch; else the one on screen; else the one remembered; a name that is not a branch is never shown
    assert got == ["แก่งคอย", "แก่งคอย", "แก่งคอย", "สระบุรี", "สระบุรี"]


@node
def test_the_table_and_the_line_list_show_the_branch_of_the_switch_only(tmp_path):
    got = js(PEOPLE + """
      const F = { atShow: { value: "all" }, atKind: { value: "" }, atBranch: { value: "" }, atPosition: { value: "" }, atSearch: { value: "" } };
      globalThis.$ = (id) => F[id];
      at.data = { ...at.data, month: "2026-11", people: P };
      const ids = () => atVisiblePeople().map((p) => p.employee_id);
      at.branch = "สระบุรี"; const srb = ids();
      at.branch = "แก่งคอย"; const kk = ids();
      at.branch = "—"; const blank = ids();
      at.branch = null; const old = ids();
      const html = (one) => atGridHtml([DATA.a, DATA.c], [DATA.start], { oneBranch: one });
      return { srb, kk, blank, old, line: [atLineRows(P, "สระบุรี").length, atLineRows(P, "—").length, atLineRows(P, null).length],
               head: [html(true).includes("สระบุรี · ผลิต"), html(false).includes("สระบุรี · ผลิต"), html(true).includes(">ผลิต <span>1 คน</span>")] };""", tmp_path=tmp_path)
    assert got["srb"] == ["W1", "W2"] and got["kk"] == ["W3"] and got["blank"] == ["W4"]
    assert sorted(got["old"]) == ["W1", "W2", "W3", "W4"]                    # no switch drawn (the page scripts alone): everyone, as before
    assert got["line"] == [0, 1, 1]
    assert got["head"] == [False, True, True]                                      # one branch on screen: its name is not repeated on every group


@node
def test_the_scan_file_named_on_the_bar_is_this_months(tmp_path):
    got = js("return [atLastUpload(DATA.ups, DATA.start, DATA.end), atLastUpload([DATA.ups[0]], DATA.start, DATA.end), atLastUpload(null, DATA.start, DATA.end)];",
             {"ups": UPS}, tmp_path)
    assert got == [UPS[1], None, None]                                       # newest first; another month's file is not "the latest"


def test_the_page_has_one_branch_switch_and_its_parts():
    """The markup the scripts draw into: one switch, the three tabs' boxes, and none of the controls the redesign took away."""
    html = (STATIC / "index.html").read_text(encoding="utf-8")
    view = html[html.index('id="attendanceView"'):]
    view = view[:view.index("</section>")]
    for one in ("atBranchSeg", "atTabs", "atTabScan", "atTabSlips", "atTabFiles", "atSum", "atOnlyOpen", "atSlips", "atGrid", "atPanel", "atHistory", "atSched"):
        assert len(re.findall(rf'id="{one}"', view)) == 1, one
    for gone in ("atKpis", "atSuggest", "atViewList"):
        assert f'id="{gone}"' not in view, gone
    # the old filters stay only as hidden state the scripts read: nobody is shown a second branch choice
    hidden = view[view.index('<div hidden'):]
    hidden = hidden[:hidden.index("</div>")]
    assert all(f'id="{i}"' in hidden for i in ("atShow", "atBranch", "atKind"))
    assert html.index("/static/attendance_slips.js") < html.index("/static/attendance_top.js")


# --------------------------------------------------------------------------------------------- the order of the steps
# Owner, 29 Dec 2026: he checks the ใบลงเวลา first and decides on the scan table after ("do the summary table first then do the timetable
# after bc at that point i have all the necessary info"), so the tabs follow that order on both branches.
@node
def test_the_slips_are_step_one_and_the_scans_step_two(tmp_path):
    got = js("return [atTabList(true), atTabList(false)];", tmp_path=tmp_path)
    assert got == [[["slips", "ใบลงเวลา", 1], ["scan", "ตรวจสแกน", 2], ["files", "ไฟล์ · ตั้งเวลากะ", None]],
                   # a month before the slips began, or a branch that hands none in: the scans are the only step
                   [["scan", "ตรวจสแกน", 1], ["files", "ไฟล์ · ตั้งเวลากะ", None]]]


@node
def test_a_visit_opens_on_the_first_step_that_still_has_work(tmp_path):
    got = js("""
      const b = (text, tone) => ({ text, tone });
      const open = (o) => atOpenStep({ key: "2026-12|แก่งคอย", done: "", tab: "scan", slipsOn: true, known: true, badge: null, ...o });
      return { waits: [b("รอตรวจ 3 ใบ", "warn"), b("รอกด ตรวจครบ", "warn"), b("อ่านไม่ได้", "urgent"), b("กำลังอ่าน", "shop")].map((x) => open({ badge: x })),
               quiet: [b("ตรวจครบแล้ว", "ok"), b("ยังไม่มีใบ", ""), null].map((x) => open({ badge: x })),
               none: open({ slipsOn: false, known: false }), loading: open({ known: false }),
               once: open({ done: "2026-12|แก่งคอย", badge: b("รอตรวจ 3 ใบ", "warn") }), other: open({ done: "2026-12|สระบุรี", badge: b("รอตรวจ 3 ใบ", "warn") }),
               files: open({ tab: "files", badge: b("รอตรวจ 3 ใบ", "warn") }), failed: open({ failed: true, badge: b("โหลดไม่ได้", "urgent") }) };""", tmp_path=tmp_path)
    assert got["waits"] == ["slips"] * 4                       # slips to check, to confirm, to read again, being read: step 1 first
    assert got["quiet"] == ["scan"] * 3                        # all checked, or none handed in (สระบุรี today): nothing waits there
    assert got["none"] == "scan" and got["loading"] is None    # no slips step at all; still loading: not chosen yet
    assert got["once"] is None and got["other"] == "slips"     # chosen once for a month and branch: he is never moved again
    assert got["files"] is None
    assert got["failed"] == "scan"                             # the slips could not be loaded: nothing to do there, the scans are shown
