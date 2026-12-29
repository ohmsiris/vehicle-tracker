"""เวลาทำงาน as one grid (owner, 29 Nov 2026: "can I get like a table view like the timetable sheet instead ... calendar view instead of a
list ... dates day at the top then the cells have the table ... concerned about all the buttons"). static/attendance_grid.js: the halves
of a pay month and a phone's weeks, what one cell shows (state, three lines, the waiting dot), the order the panel walks the waiting
cells, the page a visit opens on, and the markup. Pure helpers run in Node (skipped without it); app/attendance_truck.py gives a
second-rate person his plant-day rate for the "390/344" by his name. Literal rows and fakes only -- never the live database."""
import pytest

from app import attendance_truck as at
from tests.test_attendance_truck import MONTH, TODAY, lamin, reads  # noqa: F401  (reads: the fixture)
from tests.test_payroll_page import NODE, run

node = pytest.mark.skipif(NODE is None, reason="Node is not installed")
START, END = "2026-10-26", "2026-11-25"


def shift(i, o=None, minutes=0, next_day=False):
    return {"in": i, "out": o, "next_day": next_day, "minutes": minutes}


def day(date, flag="ok", minutes=730, shifts=None, review=None, **kw):
    return {"date": date, "flag": flag, "minutes": minutes, "ot_minutes": 0, "minor": False, "double": False, "single_no": None, "suggest": None,
            "shifts": [shift("07:50", "20:00", minutes)] if shifts is None else shifts, "review": review, **kw}


def rv(decision, amount=0, label=""):
    return {"decision": decision, "label": label, "deduct_amount": amount, "note": "", "manual": False}


def counts(days, open_=0):
    return {"days": len(days), "single": 0, "short": 0, "minor": 0, "double": 0, "open": open_, "decided": 0, "minutes": sum(d["minutes"] for d in days), "ot_minutes": 0}


CAND = {"in": "05:36", "out": "13:56", "minutes": 500, "usual": "07:51", "early": 127, "short": 220, "single": False}
A_DAYS = [
    day("2026-10-27"),
    day("2026-10-28", "single", 0, [shift("07:52")]),
    day("2026-11-02", "short", 500, [shift("05:36", "13:56", 500)]),                       # short, and an automatic เด็กรถ day
    day("2026-11-03", "short", 560, [shift("05:41", "14:53", 560)], rv("approve")),        # approved, เด็กรถ checked
    day("2026-11-04", "ok", 730),                                                           # detected, switched off
    day("2026-11-12", "ok", 732, [shift("19:50", "08:02", 732, True)]),                   # a night: out the next day
    day("2026-11-13", "short", 700, [shift("07:50", "19:30", 700)], minor=True),            # 20 minutes short
    day("2026-11-14", "single", 0, [shift("07:50")], rv("unpaid")),
    day("2026-11-15", "single", 0, [shift("07:50")], rv("half")),
    day("2026-11-16", "short", 600, [shift("07:50", "17:50", 600)], rv("full_penalty", 200)),
    day("2026-11-17", "manual", 0, [], rv("approve")),
    day("2026-11-18", "ok", 1100, [shift("06:00", "00:20", 1100, True)], double=True),
]
TRUCK = {"rate2": 344, "source": "owner", "driver": "", "days": ["2026-11-02", "2026-11-03"], "auto": ["2026-11-02", "2026-11-03"], "unchecked": ["2026-11-02"],
         "off": ["2026-11-04"], "not_counted": [], "undecided": ["2026-11-02"], "unpaid": [], "truck": 1, "plant": 9, "whole": False, "open": 1, "waiting": 3,
         "candidates": [{**CAND, "date": "2026-11-02", "state": "auto"}, {**CAND, "date": "2026-11-03", "state": "checked"}, {**CAND, "date": "2026-11-04", "state": "off"}]}
A = {"employee_id": "W1", "code": "SB-PD001", "name": "ลามิน <ทดสอบ>", "position": "ผลิต", "branch": "สระบุรี", "expected": 720, "fixed": True,
     "days": A_DAYS, "counts": counts(A_DAYS, 3), "deduct": 200, "truck": TRUCK, "rate1": 390}
B_DAYS = [day("2026-10-26", "single", 0, [shift("07:50")]), day("2026-11-20", "short", 679, [shift("07:50", "19:09", 679)])]
B = {"employee_id": "W2", "code": "SB-PD002", "name": "สมชาย", "position": "ผลิต", "branch": "สระบุรี", "expected": 720, "fixed": True,
     "days": B_DAYS, "counts": counts(B_DAYS, 2), "deduct": 0}
C = {"employee_id": "W3", "code": "KK-PD001", "name": "แดง", "position": "ผลิต", "branch": "แก่งคอย", "expected": 540, "fixed": True,
     "days": [day("2026-10-30", minutes=540)], "counts": counts([day("2026-10-30", minutes=540)]), "deduct": 0}
DATA = {"a": A, "b": B, "c": C}
SETUP = "at.data = { start: DATA.start, end: DATA.end, truck_can_decide: true, truck_ready: true, truck_closed: false };"


def js(test, extra=None, tmp_path=None):
    return run(f"(() => {{ {SETUP} {test} }})()", {**DATA, "start": START, "end": END, **(extra or {})}, tmp_path)


# --------------------------------------------------------------------------------------------- the dates
@node
def test_the_halves_of_a_pay_month_and_a_phones_weeks(tmp_path):
    got = js("""
      const half = atHalves(DATA.start, DATA.end), wk = (span) => atPages(DATA.start, DATA.end, span, true).map((g) => [g.label, g.half, g.week]);
      return { n: atDateList(DATA.start, DATA.end).length, halves: half.map((h) => [h.length, atRangeLabel(h)]),
               desk: atPages(DATA.start, DATA.end, "half", false).map((g) => g.label), month: atPages(DATA.start, DATA.end, "month", false).map((g) => g.dates.length),
               phone: wk("half"), phoneMonth: atPages(DATA.start, DATA.end, "month", true).map((g) => g.dates.length),
               chunks: [16, 15, 31, 7, 8, 1].map((n) => atChunks(Array.from({ length: n }, (_, i) => i)).map((c) => c.length)),
               feb: atHalves("2027-01-26", "2027-02-25").map((h) => atRangeLabel(h)), odd: atHalves("2026-11-01", "2026-11-05").map((h) => h.length),
               of: [atPageOf(atPages(DATA.start, DATA.end, "half", true), "2026-11-02"), atPageOf(atPages(DATA.start, DATA.end, "half", false), "2026-11-11"),
                    atPageOf(atPages(DATA.start, DATA.end, "half", false), "2026-12-01")] };""", tmp_path=tmp_path)
    assert got["n"] == 31
    assert got["halves"] == [[16, "26/10–10/11"], [15, "11/11–25/11"]]
    assert got["desk"] == ["26/10–10/11", "11/11–25/11"] and got["month"] == [31]
    assert got["phone"] == [["26/10–31/10", 0, 0], ["01/11–05/11", 0, 1], ["06/11–10/11", 0, 2],
                            ["11/11–15/11", 1, 0], ["16/11–20/11", 1, 1], ["21/11–25/11", 1, 2]]
    assert got["phoneMonth"] == [6, 5, 5, 5, 5, 5]                    # a phone: at most 6 days, so every day fits 375 pixels
    assert got["chunks"] == [[6, 5, 5], [5, 5, 5], [7, 6, 6, 6, 6], [7], [4, 4], [1]]
    assert got["feb"] == ["26/01–10/02", "11/02–25/02"]
    assert got["odd"] == [3, 2]                                         # not a 26..25 period: cut in the middle
    assert got["of"] == [1, 1, 0]


# --------------------------------------------------------------------------------------------- one cell
@node
def test_what_each_cell_shows(tmp_path):
    got = js("""
      const m = atDayMap(DATA.a), cell = (p, date) => { const c = atCell(p, (p === DATA.a ? m : atDayMap(p))[date] || null, date);
        return [c.st, c.l1, c.l2, c.l3, c.tone, c.wait, c.minor, c.flagOpen && c.tAuto]; };
      return Object.fromEntries([["empty", "2026-10-29"], ["ok", "2026-10-27"], ["single", "2026-10-28"], ["autoShort", "2026-11-02"], ["checked", "2026-11-03"],
        ["off", "2026-11-04"], ["night", "2026-11-12"], ["minor", "2026-11-13"], ["unpaid", "2026-11-14"], ["half", "2026-11-15"], ["penalty", "2026-11-16"],
        ["manual", "2026-11-17"], ["double", "2026-11-18"]].map(([k, date]) => [k, cell(DATA.a, date)]).concat([["short41", cell(DATA.b, "2026-11-20")]]));""",
             tmp_path=tmp_path)
    assert got == {
        "empty": ["empty", "", "", "", "", False, False, False],
        "ok": ["norm", "07:50", "20:00", "12:10", "", False, False, False],
        "single": ["need", "07:52", "—", "ขาเดียว", "warn", True, False, False],
        "autoShort": ["need", "05:36", "13:56", "ขาด 3:40", "warn", True, False, True],    # amber, with the เด็กรถ dashed line too
        "checked": ["truck", "05:41", "14:53", "ร 344", "truck", False, False, False],
        "off": ["norm", "07:50", "20:00", "12:10", "", False, False, False],
        "night": ["norm", "19:50", "08:02+1", "12:12", "", False, False, False],
        "minor": ["need", "07:50", "19:30", "ขาด 0:20", "warn", True, True, False],
        "unpaid": ["unpaid", "07:50", "—", "ไม่จ่าย", "strike", False, False, False],
        "half": ["norm", "07:50", "—", "½", "warn", False, False, False],
        "penalty": ["norm", "07:50", "17:50", "หัก", "warn", False, False, False],
        "manual": ["norm", "เพิ่มเอง", "", "อนุมัติ", "ok", False, False, False],
        "double": ["norm", "06:00", "00:20+1", "ควบกะ", "", False, False, False],
        "short41": ["need", "07:50", "19:09", "ขาด 0:41", "warn", True, False, False]}


@node
def test_a_truck_day_alone_is_blue_and_waits_only_for_whoever_can_check_it(tmp_path):
    got = js("""
      const p = { ...DATA.a, days: DATA.a.days.map((d) => d.date === "2026-11-02" ? { ...d, review: { decision: "approve", label: "อนุมัติ" } } : d) };
      const d = p.days.find((x) => x.date === "2026-11-02"), one = () => { const c = atCell(p, d, d.date); return [c.st, c.l3, c.wait]; };
      const owner = one();
      at.data.truck_can_decide = false;
      const other = one();
      at.data.truck_can_decide = true;
      const drv = atCell({ ...p, truck: { ...p.truck, source: "driver", candidates: [], unchecked: [] } }, d, d.date);
      // a date in his เด็กรถ days with no day of his (not counted): grey, the rate in grey, nothing waits
      const gone = atCell({ ...p, truck: { ...p.truck, days: [...p.truck.days, "2026-11-22"] } }, null, "2026-11-22");
      return { owner, other, drv: [drv.st, drv.l3, drv.wait], gone: [gone.st, gone.l3, gone.tone, gone.wait],
               label: atCell(p, d, d.date).label, empty: atCell(p, null, "2026-10-29").label };""", tmp_path=tmp_path)
    assert got["owner"] == ["tauto", "ร 344", True]               # ต้องตัดสิน too (owner, 29 Nov 2026), already paid at 344
    assert got["other"] == ["truck", "ร 344", False]              # รอเจ้าของตรวจ: not this viewer's to check
    assert got["drv"] == ["truck", "ร 344", False]
    assert got["gone"] == ["empty", "ร 344", "muted", False]
    assert got["label"] == "จ. 02/11: เข้า 05:36 ออก 13:56 · 8:20 ชม. · อนุมัติ · เด็กรถอัตโนมัติ รอตรวจ"
    assert got["empty"] == "พฤ. 29/10: หยุด / ไม่มีสแกน"


# --------------------------------------------------------------------------------------------- the waiting cells
@node
def test_the_panel_walks_the_waiting_cells_in_order(tmp_path):
    got = js("""
      const rows = [DATA.a, DATA.b], halves = atPages(DATA.start, DATA.end, "half", false);
      const show = (l) => l.map((x) => `${x.eid} ${x.date}`);
      const from0 = atWaitList(rows, halves, 0), from1 = atWaitList(rows, halves, 1);
      const step = (sel, dir, from = 0) => { const x = atStep(atWaitList(rows, halves, from), atRankOf(rows, halves, from, sel), dir); return x && `${x.eid} ${x.date}`; };
      // 02/11 just decided: no longer listed, and "next" still goes on from where it was
      const a2 = { ...DATA.a, days: DATA.a.days.map((d) => d.date === "2026-11-02" ? { ...d, review: { decision: "approve" } } : d), truck: { ...DATA.a.truck, unchecked: [], open: 0,
        candidates: DATA.a.truck.candidates.map((c) => ({ ...c, state: c.state === "auto" ? "checked" : c.state })) } };
      const after = atStep(atWaitList([a2, DATA.b], halves, 0), atRankOf([a2, DATA.b], halves, 0, { eid: "W1", date: "2026-11-02" }), 1);
      return { from0: show(from0), from1: show(from1),
               next: step({ eid: "W1", date: "2026-10-28" }, 1), prev: step({ eid: "W1", date: "2026-10-28" }, -1), wrap: step({ eid: "W2", date: "2026-11-20" }, 1),
               who: step({ eid: "W2", who: true }, 1), none: step(null, 1), last: step(null, -1), gone: step({ eid: "nobody", date: "2026-11-02" }, 1),
               after: `${after.eid} ${after.date}`, empty: atStep([], [0, 0, 0], 1),
               phone: show(atWaitList(rows, atPages(DATA.start, DATA.end, "half", true), 1)) };""", tmp_path=tmp_path)
    assert got["from0"] == ["W1 2026-10-28", "W1 2026-11-02", "W2 2026-10-26", "W1 2026-11-13", "W2 2026-11-20"]
    assert got["from1"] == ["W1 2026-11-13", "W2 2026-11-20", "W1 2026-10-28", "W1 2026-11-02", "W2 2026-10-26"]
    assert (got["next"], got["prev"], got["wrap"]) == ("W1 2026-11-02", "W2 2026-11-20", "W1 2026-10-28")
    assert got["who"] == "W2 2026-10-26" and got["none"] == "W1 2026-10-28" and got["last"] == "W2 2026-11-20" and got["gone"] == "W1 2026-10-28"
    assert got["after"] == "W2 2026-10-26" and got["empty"] is None
    # a phone, from its second week (01/11-05/11): that week first, then the weeks after it, then round to the first
    assert got["phone"] == ["W1 2026-11-02", "W1 2026-11-13", "W2 2026-11-20", "W1 2026-10-28", "W2 2026-10-26"]


@node
def test_a_visit_opens_on_the_half_with_waiting_cells(tmp_path):
    got = js("""
      const halves = atPages(DATA.start, DATA.end, "half", false), weeks = atPages(DATA.start, DATA.end, "half", true);
      const done = (p, upto) => ({ ...p, days: p.days.map((d) => d.date <= upto && !d.review ? { ...d, review: { decision: "approve" } } : d),
                                   truck: p.truck && { ...p.truck, unchecked: [], open: 0, candidates: [] } });
      return { both: atDefaultPage([DATA.a, DATA.b], halves), second: atDefaultPage([done(DATA.a, "2026-11-10"), done(DATA.b, "2026-11-10")], halves),
               none: atDefaultPage([done(DATA.a, "2026-12-31"), done(DATA.b, "2026-12-31")], halves), early: atDefaultPage([DATA.c], halves),
               nobody: atDefaultPage([], halves), week: atDefaultPage([done(DATA.a, "2026-11-10")], weeks),
               first: [atFirstWait(DATA.a), atFirstWait(DATA.b), atFirstWait(DATA.c), atFirstWait(done(DATA.a, "2026-11-12"))] };""", tmp_path=tmp_path)
    assert (got["both"], got["second"], got["none"], got["early"], got["nobody"]) == (0, 1, 1, 0, 0)
    assert got["week"] == 3                                             # 11/11-15/11: 13/11 waits
    assert got["first"] == ["2026-10-28", "2026-10-26", "", "2026-11-13"]


# --------------------------------------------------------------------------------------------- the markup
@node
def test_the_grid_markup_has_no_buttons_in_cells_and_groups_the_rows(tmp_path):
    got = js("""
      const dates = atHalves(DATA.start, DATA.end)[1], sel = { eid: "W1", date: "2026-11-13" };
      const html = atGridHtml([DATA.a, DATA.b, DATA.c], dates, { kind: "", sel, phone: false, today: "2026-11-20" });
      const phone = atGridHtml([DATA.a], dates.slice(0, 5), { kind: "", sel: null, phone: true, today: "" });
      const dim = atRowHtml(DATA.a, dates, { kind: "single", sel: null, phone: false });
      const cells = html.match(/<button[^>]*class="atc[^"]*"/g) || [];
      return { cells: cells.length, buttons: (html.match(/<button/g) || []).length, groups: (html.match(/class="atg-grp"/g) || []).map(() => 1).length,
               groupText: html.match(/<tr class="atg-grp"><th[^>]*>([^<]*) <span>(\\d+ คน)/g),
               sel: (html.match(/class="atc[^"]*\\bsel\\b[^"]*" data-d="([^"]+)"/) || [])[1], current: (html.match(/aria-current="true"/g) || []).length,
               dots: (html.match(/class="dot"/g) || []).length, today: /class="atg-d today" title="20\\/11\\/2026"/.test(html), we: (html.match(/atg-d we/g) || []).length,
               escaped: html.includes("ลามิน &lt;ทดสอบ&gt;") && !html.includes("<ทดสอบ>"), rates: html.includes("SB-PD001 · 390/344"),
               open: html.includes('<span class="atg-open">ค้าง 3</span>'), sum: html.includes('<td class="atg-sum"><span>โรงงาน 9</span><span>เด็กรถ 1</span><span class="t-warn">หัก 200.00 ฿</span></td>'),
               plainSum: html.includes('<td class="atg-sum"><span>2 วัน</span><span>11:19 ชม.</span></td>'),
               width: (html.match(/style="width:max\\((\\d+)px, 100%\\)"/) || [])[1], phoneSum: phone.includes("atg-sum"),
               phoneWidth: (phone.match(/style="width:max\\((\\d+)px, 100%\\)"/) || [])[1],
               dimmed: (dim.match(/ dim/g) || []).length, cellsInRow: (dim.match(/class="atc/g) || []).length,
               dayCols: (html.match(/<col span="\\d+"[^>]*>/) || [])[0] };""", tmp_path=tmp_path)
    assert got["cells"] == 45 and got["buttons"] == 48                # 3 people x 15 days, and one name button each: nothing else
    assert got["groupText"] == ['<tr class="atg-grp"><th scope="colgroup" class="atg-name">สระบุรี · ผลิต <span>2 คน',
                                '<tr class="atg-grp"><th scope="colgroup" class="atg-name">แก่งคอย · ผลิต <span>1 คน']
    assert got["sel"] == "2026-11-13" and got["current"] == 1
    assert got["dots"] == 2                                           # 13/11 (W1) and 20/11 (W2) wait in this half
    assert got["today"] and got["we"] == 4                            # 14, 15, 21, 22/11
    assert got["escaped"] and got["rates"] and got["open"] and got["sum"] and got["plainSum"]
    assert got["width"] == str(156 + 48 * 15 + 96)                   # the least: the days share what is left of the window
    assert got["phoneSum"] is False and got["phoneWidth"] == str(76 + 40 * 5)
    assert got["dayCols"] == '<col span="15">'                         # no width of their own
    assert got["cellsInRow"] == 15 and got["dimmed"] == 13            # ประเภทธง สแกนขาเดียว: only 14/11 and 15/11 stay bright


@node
def test_the_span_is_remembered_and_never_breaks_without_storage(tmp_path):
    got = run("""(() => {
      const none = atSpan();                                         // no localStorage at all (Node): the default
      at.span = null;
      globalThis.localStorage = { v: {}, getItem(k) { return this.v[k] || null; }, setItem(k, x) { this.v[k] = x; } };
      atSetSpan("month");
      at.span = null;
      const kept = atSpan();
      globalThis.localStorage = { getItem() { throw new Error("blocked"); }, setItem() { throw new Error("blocked"); } };
      at.span = null;
      const blocked = atSpan();
      atSetSpan("month");
      return { none, kept, blocked, after: at.span };
    })()""", {}, tmp_path)
    assert got == {"none": "half", "kept": "month", "blocked": "half", "after": "month"}


# --------------------------------------------------------------------------------------------- 390/344
def test_a_second_rate_person_gets_his_plant_day_rate(reads):  # noqa: F811
    reads["rates"] = {"W1": [{"employee_id": "W1", "daily_rate": "400", "effective_from": "2026-12-01"},
                             {"employee_id": "W1", "daily_rate": "390", "effective_from": "2026-01-01"}]}
    got = at.annotate({"ready": True, "month": MONTH, "people": [lamin()], "totals": {}}, TODAY, True)
    assert got["people"][0]["rate1"] == 390.0                          # the rate in force on the period's last day (25/11)
    reads["rates"] = None                                              # employee_rates not read: the grid shows "ร 344" alone
    assert "rate1" not in at.annotate({"ready": True, "month": MONTH, "people": [lamin()], "totals": {}}, TODAY, True)["people"][0]
    reads["rates"] = {}
    assert "rate1" not in at.annotate({"ready": True, "month": MONTH, "people": [lamin()], "totals": {}}, TODAY, True)["people"][0]


def test_the_daily_rates_never_fail_the_truck_days(monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("no table")
    monkeypatch.setattr(at.supabase, "select_all", boom)
    assert at._day_rates() is None
    monkeypatch.setattr(at.supabase, "select_all", lambda table, params: [{"employee_id": "W1", "daily_rate": 390, "effective_from": "2026-01-01"},
                                                                          {"employee_id": "W2", "daily_rate": 350, "effective_from": "2026-01-01"}])
    assert sorted(at._day_rates()) == ["W1", "W2"]


# --------------------------------------------------------------------------------------------- review fixes (29 Nov 2026)
@node
def test_a_flag_kind_limits_the_walk_the_counts_and_the_half_a_visit_opens_on(tmp_path):
    got = js("""
      const rows = [DATA.a, DATA.b], halves = atPages(DATA.start, DATA.end, "half", false), show = (l) => l.map((x) => `${x.eid} ${x.date}`);
      const step = (sel, kind) => { const x = atStep(atWaitList(rows, halves, 0, kind), atRankOf(rows, halves, 0, sel), 1); return x && `${x.eid} ${x.date}`; };
      return { single: show(atWaitList(rows, halves, 0, "single")), short: show(atWaitList(rows, halves, 0, "short")),
               truck: show(atWaitList(rows, halves, 0, "truck")), double: show(atWaitList(rows, halves, 0, "double")),
               // approving W1's 28/10 with สแกนขาเดียว chosen: on to W2's 26/10 (the next single scan), not to W1's 02/11 (a faded ขาด cell)
               next: step({ eid: "W1", date: "2026-10-28" }, "single"), plain: step({ eid: "W1", date: "2026-10-28" }, ""),
               page: [atDefaultPage([DATA.b], halves, "short"), atDefaultPage([DATA.b], halves, "single"), atDefaultPage([DATA.b], halves, "double")] };""",
             tmp_path=tmp_path)
    assert got["single"] == ["W1 2026-10-28", "W2 2026-10-26"]
    assert got["short"] == ["W1 2026-11-02", "W1 2026-11-13", "W2 2026-11-20"]
    assert got["truck"] == ["W1 2026-11-02"]                           # the automatic เด็กรถ day
    assert got["double"] == []
    assert got["next"] == "W2 2026-10-26" and got["plain"] == "W1 2026-11-02"
    assert got["page"] == [1, 0, 1]                                    # his short day is in the second half; no ควบกะ waits: the latest half


@node
def test_a_short_day_says_minus_where_the_column_is_narrow_and_the_next_day_mark_is_small(tmp_path):
    got = js("""
      const dates = atHalves(DATA.start, DATA.end)[1], cell = (narrow) => atRowHtml(DATA.b, dates, { kind: "", sel: null, phone: false, narrow });
      const big = { ...DATA.b, days: [{ ...DATA.b.days[1], minutes: 59 }] };
      return { wide: /ขาด 0:41/.test(cell(false)), narrow: /−0:41/.test(cell(true)) && !/>ขาด 0:41</.test(cell(true)),
               label: /aria-label="[^"]*ขาด 0:41 ชม\\. รอตัดสิน/.test(cell(true)),
               ten: /−11:01/.test(atRowHtml(big, dates, { kind: "", sel: null, phone: false, narrow: false })),
               night: /19:50<\\/span><span>08:02<small class="nx">\\+1<\\/small><\\/span>/.test(atRowHtml(DATA.a, dates, { kind: "", sel: null, phone: false })),
               l3s: [atCell(DATA.b, DATA.b.days[1], "2026-11-20").l3s, atCell(DATA.a, atDayMap(DATA.a)["2026-10-28"], "2026-10-28").l3s] };""", tmp_path=tmp_path)
    assert got["wide"] and got["narrow"] and got["label"]               # the words are still said to a screen reader
    assert got["ten"]                                                   # "ขาด 11:01" never fits a cell: "−11:01"
    assert got["night"]
    assert got["l3s"] == ["−0:41", ""]


@node
def test_the_columns_the_wheel_the_panel_room_and_the_arrow_keys(tmp_path):
    got = js("""
      return {
        narrow: [atNarrow(1123, 16, false), atNarrow(1049, 16, false), atNarrow(1400, 31, false), atNarrow(2000, 31, false), atNarrow(2000, 5, true)],
        reserve: [atReserve(0, 180, false), atReserve(260, 180, false), atReserve(260, 60, true), atReserve(undefined, 0, true)],
        wheel: [atWheelSplit(100, 500, 2000), atWheelSplit(100, 40, 2000), atWheelSplit(100, 500, 30), atWheelSplit(100, 0, 2000),
                atWheelSplit(-100, 500, 2000), atWheelSplit(100, 500, 0)],
        arrow: [atArrow("ArrowRight", 0, -1, 3, 15), atArrow("ArrowRight", 0, 14, 3, 15), atArrow("ArrowLeft", 1, 0, 3, 15), atArrow("ArrowLeft", 1, -1, 3, 15),
                atArrow("ArrowUp", 0, 4, 3, 15), atArrow("ArrowDown", 1, 4, 3, 15), atArrow("ArrowDown", 2, 4, 3, 15), atArrow("Enter", 0, 0, 3, 15)] };""",
             tmp_path=tmp_path)
    # 1440 with the menu open (about 1,123 pixels): 54 a day, the words; 1366 (about 1,049): 49 a day, "−3:11"; a phone: always short
    assert got["narrow"] == [False, True, True, False, True]
    assert got["reserve"] == [180, 260, 60, 0]                         # stepping between cells never shrinks it; idle starts again
    assert got["wheel"] == [{"page": 100, "grid": 0}, {"page": 40, "grid": 60}, {"page": 30, "grid": 70}, None, None, None]
    assert got["arrow"] == [[0, 0], None, [1, -1], None, None, [2, 4], None, None]


@node
def test_a_one_person_visit_with_no_day_says_so_and_offers_the_way_back(tmp_path):
    got = js("""
      globalThis.el = (tag, props = {}, ...kids) => ({ tag, props, kids: kids.filter((k) => k != null) });
      const count = { items: [], append(...x) { this.items.push(...x); } };
      globalThis.$ = (id) => (id === "atCount" ? count : { value: "open" });
      at.data = { ...at.data, month: "2026-11", people: [DATA.a, DATA.b] };
      const text = (n) => (typeof n === "string" ? n : (n.props.text || "") + n.kids.map(text).join(""));
      at.only = "W9"; at.onlyName = { id: "W9", name: "สมศรี" };
      const none = atNoRows();
      atSoloNote();
      const noteNone = count.items.map(text).join("");
      count.items = []; at.onlyName = null;
      const nameless = text(atNoRows());
      at.only = "W2";
      atSoloNote();
      const here = count.items.map(text).join(""), link = count.items.find((x) => x.tag === "a");
      at.only = null;
      return { none: text(none), noteNone, nameless, here, href: link.props.href, plain: text(atNoRows()) };""", tmp_path=tmp_path)
    assert got["none"] == "สมศรี ไม่มีเวลาทำงานในงวดนี้ (26/10/2026 – 25/11/2026) แสดงทุกคน"
    assert got["noteNone"] == " · แสดงทุกคน"                          # the grid (or list) says why, once
    assert got["nameless"].startswith("คนนี้ ไม่มีเวลาทำงานในงวดนี้")
    assert got["here"] == " · แสดงเฉพาะ สมชาย แสดงทุกคน" and got["href"] == "#attendance/2026-11"
    assert got["plain"] == "ไม่มีวันที่ค้างตัดสิน — เอาเครื่องหมาย “เฉพาะคนที่ค้าง” ออกเพื่อดูทุกคน"


@node
def test_the_list_opened_from_the_grid_keeps_its_person_and_a_tap_just_after_a_move_is_ignored(tmp_path):
    got = js("""
      const F = { atShow: { value: "open" }, atKind: { value: "" }, atBranch: { value: "" }, atPosition: { value: "" }, atSearch: { value: "" } };
      globalThis.$ = (id) => F[id];
      const done = { ...DATA.c, employee_id: "W4" };                         // nothing waits: "เฉพาะที่ยังต้องตัดสิน" leaves him out
      at.data = { ...at.data, people: [DATA.b, done] };
      const before = atVisiblePeople().map((p) => p.employee_id);
      at.also = "W4";
      const kept = atVisiblePeople().map((p) => p.employee_id);
      F.atBranch.value = "สระบุรี";
      const branch = atVisiblePeople().map((p) => p.employee_id);           // asked for by name: shown whatever the filters say
      at.calmUntil = Date.now() + 10000;
      const calm = atCalm();
      at.calmUntil = Date.now() - 1;
      return { before, kept, branch, calm, after: atCalm() };""", tmp_path=tmp_path)
    assert got["before"] == ["W2"] and got["kept"] == ["W2", "W4"] and got["branch"] == ["W2", "W4"]
    assert got["calm"] is True and got["after"] is False


@node
def test_a_drivers_day_of_two_shifts_is_amber_and_waits_until_decided(tmp_path):
    # owner, 30 Nov 2026 (SB-PD051 06/11): 03:46 - 15:16 and 18:19 - 04:05 on one day -- ควบกะ, or the next day's start read into it
    two = [shift("03:46", "15:16", 690), shift("18:19", "04:05", 586, True)]
    drv = {**B, "employee_id": "W4", "code": "SB-PD051", "position": "พนักงานขับรถหน้าโรง", "fixed": False, "free": True,
           "days": [day("2026-11-06", "twice", 1276, two, double=True), day("2026-11-07", "twice", 1276, two, rv("double"), double=True)]}
    got = js("""
      const p = DATA.drv, c = (d) => { const x = atCell(p, d, d.date); return [x.st, x.l1, x.l2, x.l3, x.tone, x.wait]; };
      return { open: c(p.days[0]), done: c(p.days[1]), label: atCell(p, p.days[0], p.days[0].date).label, flag: [atIsFlag(p.days[0]), atIsFlag(p.days[1])],
               wait: atWaitList([p], atPages(DATA.start, DATA.end, "half", false), 1, "").map((x) => x.date) };""", {"drv": drv}, tmp_path=tmp_path)
    assert got["open"] == ["need", "03:46 15:16", "18:19 04:05+1", "2 กะ?", "warn", True]
    assert got["done"] == ["norm", "03:46 15:16", "18:19 04:05+1", "ควบกะ ×2", "ok", False]
    assert "2 กะในวันเดียว รอตัดสิน" in got["label"] and got["flag"] == [True, True]
    assert got["wait"] == ["2026-11-06"]


@node
def test_a_drivers_two_shifts_say_which_button_keeps_the_next_day_and_are_never_bulk_approved(tmp_path):
    # review, 30 Nov 2026 (SB-PD051 06/11: his 04:05 was 07/11's start, 07/11 had no scans -- อนุมัติ would lose 07/11)
    two = [shift("03:46", "15:16", 690), shift("18:19", "04:05", 586, True)]
    drv = {**B, "employee_id": "W4", "code": "SB-PD051", "position": "พนักงานขับรถหน้าโรง", "fixed": False, "free": True,
           "days": [day("2026-11-05", minutes=732, shifts=[shift("03:50", "16:02", 732)]), day("2026-11-06", "twice", 1276, two, double=True),
                    day("2026-11-10", "twice", 1276, two, double=True), day("2026-11-11", minutes=732, shifts=[shift("03:50", "16:02", 732)]),
                    day("2026-11-12", "single", 0, [shift("03:50")]), day("2026-11-13", "twice", 1276, two, rv("approve"), double=False),
                    day("2026-11-14", "twice", 1276, two, rv("double"), double=True)]}
    got = js("""
      const p = DATA.drv, d = (date) => p.days.find((x) => x.date === date);
      const approved = atCell(p, d("2026-11-13"), "2026-11-13");
      d("2026-11-06").review = { decision: "approve", label: "อนุมัติ", deduct_amount: 0, note: "", manual: false };     // decided here, not reloaded
      return { has: atTwiceHint(p, d("2026-11-10")), next: atTwiceHint(p, d("2026-11-10")).includes("11/11"),
               empty: atTwiceHint({ days: [d("2026-11-10")] }, d("2026-11-10")),
               dbl: p.days.map(atDouble), bulk: atBulkOpen(p).map((x) => x.date), cell: [approved.l3, approved.label.includes("ควบกะ")] };""",
              {"drv": drv}, tmp_path=tmp_path)
    assert "มีสแกนของตัวเองแล้ว" in got["has"] and "อนุมัติ = นับ 1 วัน" in got["has"] and got["next"]
    assert "ไม่มีสแกนของตัวเอง" in got["empty"] and "ควบกะ (2 วัน)" in got["empty"] and "วันถัดไปจะหาย" in got["empty"]
    assert got["dbl"] == [False, False, True, False, False, False, True]
    assert got["bulk"] == ["2026-11-12"]
    assert got["cell"] == ["อนุมัติ", False]


@node
def test_the_line_check_shows_the_shift_alone_and_never_a_time(tmp_path):
    # owner, 3 Dec 2026: the LINE group's shift on the day ("LINE: ดึก"), no times; ยืนยันไม่ได้ is neutral and shows nothing
    ok = day("2026-11-12", "ok", 540, [shift("23:00", "08:00", 540, True)], line={"status": "match", "shift": "ดึก", "text": ""})
    off = day("2026-11-13", "ok", 540, [shift("14:55", "23:58", 543)], line={"status": "mismatch", "shift": "ดึก", "text": "LINE เป็นกะดึก แต่สแกนเป็นกะบ่าย"})
    unk = day("2026-11-14", "ok", 540, [shift("23:00", "08:00", 540, True)], line={"status": "unknown", "shift": None, "text": ""})
    p = {**C, "employee_id": "W9", "days": [ok, off, unk], "counts": counts([ok, off, unk]),
         "line": {"days": [{"date": "2026-11-20", "status": "mismatch", "shift": "บ่าย", "text": "มีโพสต์ใน LINE กะบ่าย แต่ไม่มีสแกน", "scans": False}]}}
    got = js("""
      const p = DATA.p, c = (d, date) => { const x = atCell(p, d, date); return [x.ln || "", x.lnTone || "", x.label]; };
      return { ok: c(p.days[0], "2026-11-12"), off: c(p.days[1], "2026-11-13"), unk: c(p.days[2], "2026-11-14"), none: c(null, "2026-11-20"),
               html: atCellHtml(p, p.days[0], "2026-11-12", {}), plain: atCellHtml(DATA.c, DATA.c.days[0], "2026-10-30", {}) };""", {"p": p}, tmp_path=tmp_path)
    assert got["ok"][:2] == ["LINE: ดึก", "muted"] and "LINE กะดึก ตรงกัน" in got["ok"][2]
    assert got["off"][:2] == ["LINE: ดึก", "warn"] and "ไม่ตรง: LINE เป็นกะดึก แต่สแกนเป็นกะบ่าย" in got["off"][2]
    assert got["unk"][:2] == ["", ""] and "LINE ยืนยันไม่ได้" in got["unk"][2]
    assert got["none"][:2] == ["LINE: บ่าย", "warn"] and "แต่ไม่มีสแกน" in got["none"][2]
    assert 'class="ln t-muted">LINE: ดึก</span>' in got["html"] and "has-ln" in got["html"]
    assert "has-ln" not in got["plain"] and 'class="ln' not in got["plain"]        # nobody mapped: the cell as before


@node
def test_the_slip_says_its_word_on_a_line_of_its_own_and_never_changes_the_cell(tmp_path):
    # owner, 7 Dec 2026: the ใบลงเวลา beside the scans -- "ใบ:" only where it does not agree; a slip-only day is an extra, not a day
    ok = day("2026-11-12", "ok", 730, slip={"kind": "ok", "status": "match", "text": "", "why": "", "rec": None})
    away = day("2026-11-13", "ok", 730, slip={"kind": "away_scanned", "status": "info", "text": "ใบเขียน ลาป่วย", "why": "สแกนครบแต่ใบลงเวลาเขียนว่า ลาป่วย", "rec": None})
    single = day("2026-11-14", "single", 0, [shift("07:50")], slip={"kind": "single", "status": "info", "text": "ใบ กลางวัน 07:00–19:00", "why": "สแกนขาเดียว: ใช้กฎเดิม", "rec": None})
    grey = day("2026-11-15", "ok", 730, slip={"kind": "pending", "status": "pending", "text": "ใบ: ยังไม่ตรวจ", "why": "", "rec": None})
    p = {**C, "employee_id": "W8", "days": [ok, away, single, grey], "counts": counts([ok, away, single, grey]),
         "slip": {"extra": [{"date": "2026-11-16", "kind": "add", "status": "differ", "text": "เพิ่ม เต็มวัน", "why": "ไม่มีสแกน · ใบลงเวลาบอกว่าทำงาน",
                             "rec": {"decision": "approve", "manual": True, "label": "เพิ่ม เต็มวัน"}, "key": "W8:2026-11-16:add"}]}}
    got = js("""
      const p = DATA.p, c = (d, date) => { const x = atCell(p, d, date); return [x.sl || "", x.slTone || "", x.st, x.l3, x.wait, x.label]; };
      return { ok: c(p.days[0], "2026-11-12"), away: c(p.days[1], "2026-11-13"), single: c(p.days[2], "2026-11-14"), grey: c(p.days[3], "2026-11-15"),
               extra: c(null, "2026-11-16"), none: c(null, "2026-11-17"), html: atCellHtml(p, null, "2026-11-16", {}),
               plain: atCellHtml(DATA.c, DATA.c.days[0], "2026-10-30", {}), lines: [atSlipLine(null), atSlipLine({ status: "differ", kind: "short_remark", text: "ลาครึ่งวันไปหาหมอที่ตลาด" })] };""",
             {"p": p}, tmp_path=tmp_path)
    assert got["ok"][0] == "" and "ใบลงเวลา" not in got["ok"][5]                    # agrees: nothing shown
    assert got["away"][:2] == ["ใบ: ลาป่วย", "muted"] and "ใบลงเวลา: สแกนครบแต่ใบลงเวลาเขียนว่า ลาป่วย" in got["away"][5]
    assert got["away"][2:5] == ["norm", "12:10", False]                             # the cell itself as before: the scans decide
    assert got["single"][0] == "ใบ: มีเวลา" and got["single"][2:5] == ["need", "ขาเดียว", True]
    assert got["grey"][:2] == ["ใบ: ยังไม่ตรวจ", "muted"]
    assert got["extra"][:3] == ["ใบ: เต็มวัน?", "warn", "empty"] and got["extra"][4] is False and "ใบลงเวลา: ไม่มีสแกน" in got["extra"][5]
    assert got["none"][0] == ""
    assert 'class="sl t-warn">ใบ: เต็มวัน?</span>' in got["html"] and "has-sl" in got["html"]
    assert "has-sl" not in got["plain"] and 'class="sl' not in got["plain"]        # no slip: the cell as before
    assert got["lines"] == ["", "ใบ: ลาครึ่งว…"]                                  # no vowel left hanging


@node
def test_a_slip_suggestion_is_marked_for_the_owner_only(tmp_path):
    # owner, 7 Dec 2026 "me first": only he confirms a slip's suggestion -- the clerk (HR PIN) sees the slip's facts, never a button marked
    short = day("2026-11-20", "short", 400, [shift("07:50", "14:30", 400)],
                slip={"kind": "short_remark", "status": "differ", "text": "ป่วย", "why": "สแกนทำงาน 6:40 ชม.", "strength": "look", "key": "W2:2026-11-20:short_remark",
                      "rec": {"decision": "unpaid", "manual": False, "label": "ไม่จ่าย"}, "facts": {"words": "กลางวัน 07:00–14:30 · หมายเหตุ ป่วย"}})
    got = js("""
      globalThis.el = (tag, attrs, ...kids) => { const a = attrs || {}, o = { tag, cls: a.class || "", text: a.text || "", title: a.title || "", kids: kids.filter(Boolean) };
        o.textContent = o.text; o.classList = { add: (c) => { o.cls += " " + c; } }; o.append = (...k) => { o.kids.push(...k.filter(Boolean)); }; return o; };
      const flat = (o) => !o || typeof o !== "object" ? [] : [o.cls + "|" + o.text + "|" + o.title, ...(o.kids || []).flatMap(flat)];
      const see = (can) => { at.data.slip = { can_decide: can }; return { ctl: flat(atControls(DATA.p, DATA.d)).join(" ; "), facts: flat(atSlipFacts(DATA.d.slip)).join(" ; ") }; };
      return { owner: see(true), clerk: see(false) };""", {"p": B, "d": short}, tmp_path=tmp_path)
    assert "slipsug" in got["owner"]["ctl"] and "ใบลงเวลาเสนอ: ไม่จ่าย" in got["owner"]["ctl"] and "ใบลงเวลาเสนอ" in got["owner"]["facts"]
    assert "slipsug" not in got["clerk"]["ctl"] and "ใบลงเวลาเสนอ" not in got["clerk"]["ctl"]
    assert "ใบลงเวลาเสนอ" not in got["clerk"]["facts"] and "ป่วย" in got["clerk"]["facts"]


@node
def test_a_focus_put_on_a_control_of_the_panel_never_scrolls_the_page(tmp_path):
    # owner, 29 Dec 2026: "when i press เด็กรถ the page jumps up". The panel is sticky at the bottom and the page keeps that much scroll
    # padding for it, so a focus that may scroll takes a control inside the panel for one hidden under it and moves the page by the panel's
    # height. The switch (atRefocus, once the panel is drawn again) and the หักกี่บาท box both go through atFocus.
    got = js("""
      const node = (inPanel) => { const o = { said: null, closest: (s) => (s === "#atPanel" && inPanel ? {} : null), focus: (opt) => { o.said = opt || {}; } }; return o; };
      const panel = node(true), card = node(false);
      atFocus(panel); atFocus(card); atFocus(null);
      const src = [atRefocus, atControls].map((f) => String(f));
      return { panel: panel.said, card: card.said, plain: src.map((s) => /\\.focus\\(/.test(s)), helper: src.map((s) => /atFocus\\(/.test(s)) };""", tmp_path=tmp_path)
    assert got["panel"] == {"preventScroll": True}                    # in the panel: the page stays where it is
    assert got["card"] == {"preventScroll": False}                    # a card of แบบรายการ: brought into view as before
    assert got["plain"] == [True, False]                               # atRefocus: only the panel's title, which already keeps the page still
    assert got["helper"] == [True, True]


# --------------------------------------------------------------------------------------------- a second shift the scans do not show
EL = """
      globalThis.el = (tag, attrs, ...kids) => { const a = attrs || {}, o = { tag, cls: a.class || "", text: a.text || "", title: a.title || "", kids: kids.filter(Boolean) };
        o.textContent = o.text; o.classList = { add: (c) => { o.cls += " " + c; } }; o.append = (...k) => { o.kids.push(...k.filter(Boolean)); }; return o; };
      const flat = (o) => !o || typeof o !== "object" ? [] : [o.text, ...(o.kids || []).flatMap(flat)].filter(Boolean);"""
SECOND = {"status": "match", "shift": "เช้า", "text": "", "second": {"until": "22:11", "next_day": False}}


def _leader(days):
    return {"employee_id": "W5", "code": "SB-FR014", "name": "พรทิพย์", "position": "หัวหน้างาน", "branch": "สระบุรี", "expected": 540, "fixed": True,
            "days": days, "counts": counts(days), "deduct": 0}


@node
def test_a_long_day_outside_the_double_rule_is_one_day_until_he_presses(tmp_path):
    # owner, 29 Dec 2026 (SB-FR013): "no other person other than หัวหน้างาน or kk prod ... should be allowed that unless i tick"
    two = [shift("07:59", "21:37", 818)]
    p = {**_leader([day("2026-12-02", minutes=818, shifts=two, double=True, ask_two=True),
                    day("2026-12-03", minutes=818, shifts=two, double=True, ask_two=True, review=rv("double")),
                    day("2026-12-18", minutes=818, shifts=two, double=True, ask_two=True, review=rv("approve"))]), "position": "อีเวนต์"}
    got = js(EL + """
      const p = DATA.p, [ask, yes, no] = p.days;
      return { dbl: p.days.map(atDouble), ask: p.days.map(atAskTwo), list: p.days.map((d) => atKindMatch(p, d, d.date, "double")), days: atDaysText(p),
               l3: p.days.map((d) => atCell(p, d, d.date).l3), wait: atCell(p, ask, ask.date).wait, said: atCell(p, ask, ask.date).label,
               badge: [atAskTwoBadge(ask).textContent, atAskTwoBadge(yes), atAskTwoBadge(no)], press: flat(atOkControls(p, ask)).includes("ควบกะ (2 วัน)") };""",
             {"p": p}, tmp_path=tmp_path)
    assert got["dbl"] == [False, True, False] and got["ask"] == [True, False, False]
    assert got["list"] == [True, True, False]                       # the ควบกะ chip lists the ones to look at too
    assert got["days"] == "4 วัน (ควบกะ 1)"                           # three dates, only the one he pressed counted twice
    assert got["l3"] == ["2 กะ?", "ควบกะ ×2", "อนุมัติ"] and got["wait"] is False      # asked quietly: pay does not wait for it
    assert "อาจทำ 2 กะ นับ 1 วัน" in got["said"]
    assert got["badge"] == ["อาจควบกะ — นับ 1 วัน", None, None] and got["press"] is True


@node
def test_a_normal_day_can_be_marked_a_double_shift(tmp_path):
    # owner, 29 Dec 2026 (SB-FR014 21/12, scanned 06:56 -> 16:15, worked on to midnight): "she worked two shifts ... and I cant add double
    # shift too" -- a normal day said "วันปกติ — ไม่ต้องตัดสิน" and had no button at all
    p = _leader([day("2026-11-20", minutes=559, shifts=[shift("06:56", "16:15", 559)]),
                 day("2026-11-21", minutes=559, shifts=[shift("06:56", "16:15", 559)], review=rv("double", label="ควบกะ (จ่าย 2 วัน)")),
                 day("2026-11-22", "manual", 0, [], rv("approve"))])
    # the scans' own ควบกะ: twice when it covers a shift and a half (13:30 of a 9-hour shift) and he did not say one day or ไม่จ่าย
    two = [shift("06:56", "22:20", 924)]
    long = _leader([day("2026-11-20", minutes=924, shifts=two, double=True), day("2026-11-21", minutes=924, shifts=two, review=rv("half"), double=True)])
    one = _leader([day("2026-11-20", minutes=924, shifts=two, review=rv("approve"), double=True), day("2026-11-21", minutes=924, shifts=two, review=rv("unpaid"), double=True),
                   day("2026-11-22", minutes=600, shifts=[shift("06:56", "12:00", 304), shift("13:00", "17:56", 296)], double=True)])    # a lunch re-scan
    got = js(EL + """
      const p = DATA.p, [plain, marked, hand] = p.days;
      return { plain: flat(atOkControls(p, plain)), marked: flat(atOkControls(p, marked)), hand: flat(atControls(p, hand)),
               dbl: p.days.map(atDouble), cell: [atCell(p, marked, marked.date).l3, atCell(p, marked, marked.date).label.includes("ควบกะ")],
               sum: [atSumLines(p), atSumLines({ ...p, days: [plain, hand] , counts: { ...p.counts, days: 2 } }), atDaysText(DATA.long), atDaysText(DATA.one)] };""",
             {"p": p, "long": long, "one": one}, tmp_path=tmp_path)
    assert got["plain"] == ["ทำ 2 กะในวันนี้ (สแกนไม่แสดง):", "ควบกะ (2 วัน)"]                 # one button, nothing else to decide
    assert got["marked"] == ["อนุมัติ", "ครึ่งวัน", "เต็ม + ใบเตือน + หักเงิน", "ไม่จ่าย", "ควบกะ (2 วัน)", "✕"]   # decided: it can be changed or taken back
    assert got["hand"] == ["อนุมัติ", "ครึ่งวัน", "ควบกะ (2 วัน)", "✕"]                         # a day added by hand: a ควบกะ too
    assert got["dbl"] == [False, True, False]                                              # his ควบกะ is counted with the scans' own
    assert got["cell"] == ["ควบกะ ×2", True]
    # owner, 29 Dec 2026: "write the total days that combined ควบกะ then () after instead" -- the ควบกะ days counted twice, as pay does
    assert got["sum"] == [["4 วัน (ควบกะ 1)", "18:38 ชม."], ["2 วัน", "18:38 ชม."], "4 วัน (ควบกะ 2)", "3 วัน"]


@node
def test_posts_that_ran_on_past_the_shift_say_maybe_a_double_shift_until_he_decides(tmp_path):
    # app/line_shift.py second_shift: information only -- the cell and the LINE list say it, pay does not move
    one = [shift("06:56", "16:15", 559)]
    p = _leader([day("2026-11-20", minutes=559, shifts=one, line=SECOND),                                         # nobody decided
                 day("2026-11-21", "single", 0, [shift("06:57")], rv("approve"), line=SECOND),                    # the lone scan approved: not this
                 day("2026-11-22", minutes=559, shifts=one, review=rv("double"), line=SECOND),                    # ควบกะ: answered
                 day("2026-11-23", minutes=559, shifts=one, review=rv("approve"), line=SECOND),                   # one day: answered
                 day("2026-11-24", minutes=559, shifts=one, line={"status": "match", "shift": "เช้า", "text": ""})])
    got = js(EL + """
      const p = DATA.p;
      return { open: p.days.map(atSecondOpen), ln: p.days.map((d) => { const c = atCell(p, d, d.date); return [c.ln, c.lnTone]; }),
               said: atCell(p, p.days[0], p.days[0].date).label, rows: atLineRows([p], "สระบุรี").map((r) => [r.m.date, r.m.text]),
               tally: atBranchTally([p], "สระบุรี").line, badge: p.days.map((d) => { const b = atSecondBadge(d); return b ? [b.cls, b.text] : null; }),
               ctl: [flat(atOkControls(p, p.days[0])).length, flat(atOkControls(p, p.days[4])).length] };""", {"p": p}, tmp_path=tmp_path)
    assert got["open"] == [True, True, False, False, False]
    assert got["ln"] == [["LINE: 2 กะ?", "warn"], ["LINE: 2 กะ?", "warn"], ["LINE: เช้า", "muted"], ["LINE: เช้า", "muted"], ["LINE: เช้า", "muted"]]
    assert "LINE มีโพสต์ถึง 22:11 เกินเวลากะ — อาจทำ 2 กะ (ควบกะ)" in got["said"]
    assert got["rows"] == [["2026-11-20", "LINE มีโพสต์ถึง 22:11 เกินเวลากะ — อาจทำ 2 กะ (ควบกะ)"], ["2026-11-21", "LINE มีโพสต์ถึง 22:11 เกินเวลากะ — อาจทำ 2 กะ (ควบกะ)"]]
    assert got["tally"] == 2
    assert got["badge"] == [["badge warn", "LINE ถึง 22:11 — อาจควบกะ"], ["badge warn", "LINE ถึง 22:11 — อาจควบกะ"], ["badge", "LINE ถึง 22:11 — อาจควบกะ"],
                            ["badge", "LINE ถึง 22:11 — อาจควบกะ"], None]
    assert got["ctl"] == [5, 2]                                    # LINE says a second shift: every button; a plain day: the ควบกะ one alone


@node
def test_the_total_with_its_double_shifts_is_never_cut_off_in_the_narrow_column(tmp_path):
    # the รวม column is 96 pixels (the budget of a 1366 laptop): "21 วัน (ควบกะ 2)" breaks before its bracket, and neither part breaks inside
    got = js("return [atSumHtml('21 วัน (ควบกะ 2)'), atSumHtml('19 วัน'), atSumHtml('หัก 200.00 ฿'), atSumHtml('เด็กรถ 3')];", tmp_path=tmp_path)
    assert got == ['<span class="atg-days"><b>21 วัน</b> <b>(ควบกะ 2)</b></span>', "<span>19 วัน</span>", '<span class="t-warn">หัก 200.00 ฿</span>', "<span>เด็กรถ 3</span>"]


# --------------------------------------------------------------------------------------------- his own page, from his name
@node
def test_a_persons_name_in_the_panel_opens_his_own_page_for_those_who_may(tmp_path):
    """Owner, 29 Dec 2026: "need this button to allow me to click into that employees page". The page holds pay: no link for a sign-in
    that was not given employee pages, and never one built from an id that is not an id."""
    got = js("""
      const P = { employee_id: DATA.id, name: "ตุ๊กตา" }, asked = [];
      const may = (yes) => (h) => { asked.push(h); return yes; };
      return { owner: atEmpHref(P, false, may(false)), staffYes: atEmpHref(P, true, may(true)), staffNo: atEmpHref(P, true, may(false)), asked,
               bad: [atEmpHref({ employee_id: "W1" }, false, may(true)), atEmpHref({}, false, may(true)), atEmpHref(null, false, may(true))] };""",
             {"id": "0b6f7c1e-3c3a-4d1e-9b1a-2f4c5d6e7f80"}, tmp_path)
    href = "#employee=0b6f7c1e-3c3a-4d1e-9b1a-2f4c5d6e7f80"
    assert got["owner"] == href and got["staffYes"] == href and got["staffNo"] is None
    assert got["asked"] == [href[1:], href[1:]]                    # the owner is never asked; a staff sign-in is asked for this very page
    assert got["bad"] == [None, None, None]


@node
def test_the_way_back_from_his_page_is_the_place_that_was_left(tmp_path):
    got = js("""
      const back = { hash: "#attendance/2026-11", month: "2026-11" };
      return [atBackFits(back, "#attendance/2026-11", "2026-11"), atBackFits(back, "#attendance", "2026-11"), atBackFits(back, "#attendance/2026-11", "2026-12"),
              atBackFits(null, "#attendance/2026-11", "2026-11"),
              empBackOf({ id: "a", href: "#attendance/2026-11", label: "เวลาทำงาน" }, "a"), empBackOf({ id: "a", href: "#attendance/2026-11", label: "เวลาทำงาน" }, "b"), empBackOf(null, "a")];""",
             tmp_path=tmp_path)
    # the same address and month: put back; the menu, another month, or no note: an ordinary visit
    assert got[:4] == [True, False, False, False]
    list_ = {"href": "#employees", "text": "← พนักงาน"}
    assert got[4:] == [{"href": "#attendance/2026-11", "text": "← เวลาทำงาน"}, list_, list_]     # another person's page: back to the list as ever


@node
def test_a_day_added_by_hand_takes_the_person_from_the_answer_and_never_reads_the_month_again(tmp_path):
    """Owner, 29 Dec 2026: "why เพิ่ม เต็มวัน button is so slow" -- after the save the page read the whole month again (about 40 reads of
    the database, 3 to 4 seconds). The save now answers with that one person (app/attendance.py set_review) and the page takes him:
    one call. Somebody whose ใบลงเวลา is laid on the month is still read whole (the slips are compared over everyone), and so is an
    answer with nobody in it (the read of him failed)."""
    got = js("""
      const calls = [], drawn = [];
      globalThis.showErr = () => {};
      globalThis.atAfter = (p, date, was) => drawn.push(["after", p.employee_id, date, was]);
      globalThis.renderAttendance = () => drawn.push(["whole"]);
      globalThis.atLoad = async (m) => { calls.push(["GET month", m]); return true; };
      const added = { ...DATA.day, review: { decision: "approve", label: "อนุมัติ", deduct_amount: 0, note: "", manual: true } };
      const answer = (p) => ({ review: added.review, person: { ...p, days: [...p.days, added], counts: { ...p.counts, days: p.days.length + 1 }, line: DATA.line } });
      let reply = answer;
      globalThis.api = async (path, opts) => {
        calls.push([opts ? opts.method : "GET", path, opts && opts.body ? JSON.parse(opts.body) : null]);
        return path.startsWith("/api/attendance/truck/") ? { truck: null } : reply(who);
      };
      let who = { ...DATA.b, days: [...DATA.b.days], counts: { ...DATA.b.counts } };
      at.data = { ...at.data, month: "2026-11", people: [who] };
      at.view = "grid";
      return (async () => {
        await atAddManual(who, "2026-11-21", "approve");
        const fast = { calls: calls.splice(0), drawn: drawn.splice(0), days: who.days.map((d) => d.date), flag: who.days[2].flag, line: who.line, same: at.data.people[0] === who };
        who = { ...DATA.a, days: [...DATA.a.days], slip: { items: [], extra: [] } };                   // a ใบลงเวลา laid on him: the whole month
        at.data.people = [who];
        await atAddManual(who, "2026-11-21", "half");
        const slip = { calls: calls.splice(0).map((c) => c[0]), drawn: drawn.splice(0), days: who.days.length };
        who = { ...DATA.b, days: [...DATA.b.days] };
        reply = () => ({ review: added.review });                                                      // nobody in the answer: the whole month, as before
        await atAddManual(who, "2026-11-21", "approve");
        const none = { calls: calls.splice(0).map((c) => c[0]), drawn: drawn.splice(0) };
        const other = { ...DATA.b, days: [...DATA.b.days] };
        return { fast, slip, none, wrong: atTakePerson(other, { ...DATA.c }), kept: other.days.length, nothing: atTakePerson(other, null) };
      })();""", {"day": day("2026-11-21", "manual", 0, []), "line": {"counts": {"match": 1, "unknown": 0, "mismatch": 0}, "days": [], "mismatch": []}}, tmp_path)
    fast = got["fast"]
    assert [c[:2] for c in fast["calls"]] == [["PUT", "/api/attendance/review"]]                       # one call: no month read again
    assert fast["calls"][0][2] == {"employee_id": "W2", "work_date": "2026-11-21", "decision": "approve", "manual": True, "with_person": True}
    assert fast["days"] == ["2026-10-26", "2026-11-20", "2026-11-21"] and fast["flag"] == "manual" and fast["same"] is True
    assert fast["line"]["counts"]["match"] == 1 and fast["drawn"] == [["after", "W2", "2026-11-21", False]]
    assert got["slip"] == {"calls": ["PUT", "GET month"], "drawn": [["whole"]], "days": len(A_DAYS)}
    assert got["none"] == {"calls": ["PUT", "GET month"], "drawn": [["whole"]]}
    assert got["wrong"] is False and got["kept"] == 2 and got["nothing"] is False                      # somebody else's answer changes nothing



@node
def test_a_day_read_along_the_checked_slip_shows_the_claim_and_what_is_left_to_decide(tmp_path):
    # owner, 29 Dec 2026, แก่งคอย: "if ive checked it should be integrated into the table somehow" -- app/slip_table.py's days
    note = lambda cell, status="differ", why="": {"kind": "read", "status": status, "cell": cell, "text": cell, "why": why, "facts": {"words": ""}}  # noqa: E731
    ok = day("2026-12-08", "ok", 723, [shift("07:55", "19:58", 723)], need=720, slip={"kind": "read", "status": "match", "cell": "", "why": "", "facts": {"words": "08:00–20:00 OT 3 · ตรงกับสแกน"}})
    less = day("2026-12-09", "short", 542, [shift("08:00", "17:02", 542)], need=720, slip=note("08–20 +3", why="ใบลงเวลา 08:00–20:00 OT 3 = 12 ชม. — สแกนได้ 9:02 ชม. ขาด 2:58"))
    single = day("2026-12-10", "single", 0, [shift("19:53")], need=720, single_no=1, slip=note("20–08 +3"))
    none = day("2026-12-11", "noscan", 0, [], need=720, slip=note("08–20 +3", why="ใบลงเวลาว่ามา 08:00–20:00 OT 3 — ไม่มีสแกนเลย"))
    cut = day("2026-12-12", "noscan", 0, [], rv("unpaid"), need=720, slip=note("08–20 +3"))
    extra = day("2026-12-13", "ok", 729, [shift("07:50", "19:59", 729)], need=0, slip=note("หยุด"))
    held = day("2026-12-14", "single", 0, [shift("07:50")], held="slip", slip={"kind": "pending", "status": "pending", "text": "", "why": "ใบลงเวลาของคนนี้ยังตรวจไม่เสร็จ", "facts": {"words": ""}})
    days = [ok, less, single, none, cut, extra, held]
    p = {**C, "employee_id": "W9", "days": days, "counts": counts(days, 3), "slipread": {"state": "checked", "box_days": 28, "box_ot": 64,
         "totals": {"slip_dates": 27, "slip_days": 28.0, "scan_dates": 25, "both": 25, "slip_only": 2, "scan_only": 1, "single": 1, "less": 1}}}
    got = js("""
      const p = DATA.p, c = (i) => { const d = p.days[i], x = atCell(p, d, d.date); return [x.st, x.l1, x.l2, x.l3, x.tone, x.wait, x.sl || "", x.slTone || ""]; };
      at.data.people = [p];
      const t = atBranchTally([p], null);
      return { ok: c(0), less: c(1), single: c(2), none: c(3), cut: c(4), extra: c(5), held: c(6), flags: p.days.map(atIsFlag),
               tally: [t.open, t.decided, t.noscan, t.single, t.short], chips: atChipList(t, ""), label: atCell(p, p.days[3], "2026-12-11").label,
               status: [atDayStatusText(p, p.days[1]), atDayStatusText(p, p.days[3])], times: atTimesText(p.days[3]),
               sums: atSlipSums(p), pay: atSlipPayHint(p, p.days[3]), plain: [atSlipSums(DATA.c), atSlipPayHint(DATA.c, DATA.c.days[0])],
               kinds: [atDecisionKinds(p, p.days[2]), atDecisionKinds(p, { ...p.days[2], review: { decision: "double" } }), atDecisionKinds(DATA.c, DATA.c.days[0])]
                 .map((ks) => ks.map(([k]) => k).join(" ")),
               add: [atSlipAddNote(p), atSlipAddNote({ ...p, slipread: { state: "pending" } }), atSlipAddNote(DATA.c)] };""",
             {"p": p}, tmp_path=tmp_path)
    assert got["ok"] == ["norm", "07:55", "19:58", "12:03", "", False, "", ""]                       # agrees: closed, nothing said
    assert got["less"] == ["need", "08:00", "17:02", "ขาด 2:58", "warn", True, "ใบ: 08–20 +3", "warn"]  # short of the CLAIM (12 h), not of 9 h
    assert got["single"] == ["need", "19:53", "—", "ขาเดียว", "warn", True, "ใบ: 20–08 +3", "warn"]
    assert got["none"] == ["need", "—", "—", "ไม่มีสแกน", "warn", True, "ใบ: 08–20 +3", "warn"]
    assert got["cut"][:6] == ["unpaid", "—", "—", "ไม่จ่าย", "strike", False]
    assert got["extra"] == ["norm", "07:50", "19:59", "12:09", "", False, "ใบ: หยุด", "warn"]         # said, never asked
    assert got["held"] == ["norm", "07:50", "—", "", "", False, "ใบ: ยังไม่ตรวจ", "muted"]            # the slip first: not asked yet
    assert got["flags"] == [False, True, True, True, True, False, False]
    assert got["tally"] == [3, 1, 1, 1, 1] and ["noscan", "ใบมา ไม่มีสแกน", 1] in got["chips"]
    assert "ใบลงเวลาว่ามา ไม่มีสแกน รอตัดสิน" in got["label"] and "ใบลงเวลา: ใบลงเวลาว่ามา 08:00–20:00 OT 3 — ไม่มีสแกนเลย" in got["label"]
    assert got["status"] == ["ขาด 2:58 ชม.", "ใบว่ามา ไม่มีสแกน"] and got["times"] == "ไม่มีสแกน"
    assert got["sums"] == "ใบลงเวลา: มา 27 วัน นับ 28 วัน (ช่องสรุป 28 วัน · OT 64) · สแกน 25 วัน · ใบมา ไม่มีสแกน 2 · มีสแกน ใบไม่มี 1 · ขาเดียว 1 · สแกนน้อยกว่าใบ 1"
    assert got["pay"] == "เงินเดือนใช้วันตามใบลงเวลา: อนุมัติ = นับตามใบ · ครึ่งวัน = หัก 0.5 วัน · ไม่จ่าย = ไม่นับวันนี้ (OT และ 2 แรง แก้ที่ใบลงเวลา)"
    # his days and a second shift are the slip's to say: no ควบกะ press and no day added here (neither would reach his pay)
    assert got["kinds"] == ["approve half full_penalty unpaid", "approve half full_penalty unpaid double", "approve half full_penalty unpaid double"]
    assert got["add"] == ["วันทำงานของคนนี้มาจากใบลงเวลา — ถ้ามาทำงานวันนี้ แก้ที่ใบลงเวลา",
                          "วันทำงานของคนนี้มาจากใบลงเวลา — ถ้ามาทำงานวันนี้ แก้ที่ใบลงเวลา", ""]
    assert got["plain"] == ["", ""]                                                                   # nobody else is told any of it
