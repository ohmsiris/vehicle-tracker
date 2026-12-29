"""ทำความสะอาดหน้าโรง, the owner's page (static/fohclean.js, design step 4, owner 14 Dec 2026): the page's pieces and wiring (owner only:
no MENUS entry, so applyMe hides the button from staff), nothing sent to LINE, no emojis, and the pure helpers run in Node -- the hash,
Bangkok times from any server time, the ล่าสุด column, what can be confirmed, the day groups, the default ticks that survive a reload,
the queue filters and the bulk-confirm message. Skipped in Node's absence. Literal rows only -- never the live database."""
import json
import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
STATIC = ROOT / "static"
NODE = shutil.which("node")
node = pytest.mark.skipif(NODE is None, reason="Node is not installed")

RUNNER = r"""
const vm = require("vm"), fs = require("fs");
const [test, data, ...pages] = process.argv.slice(2);
const ctx = vm.createContext({ console, JSON, Date, Promise, Number, Math, Map, Set, Object, Array, String, RegExp, URLSearchParams,
  encodeURIComponent, state: { token: "tok en" }, DATA: JSON.parse(fs.readFileSync(data, "utf8")) });
ctx.globalThis = ctx;
for (const p of pages) vm.runInContext(fs.readFileSync(p, "utf8"), ctx, { filename: p });
Promise.resolve(vm.runInContext(fs.readFileSync(test, "utf8"), ctx)).then((r) => process.stdout.write(JSON.stringify(r)));
"""


def run(test: str, data: dict, tmp_path):
    files = []
    for name, text in (("test.js", test), ("data.json", json.dumps(data, ensure_ascii=False)), ("runner.js", RUNNER)):
        p = tmp_path / name
        p.write_text(text, encoding="utf-8")
        files.append(p)
    out = subprocess.run([NODE, str(files[2]), str(files[0]), str(files[1]), str(STATIC / "fohclean.js")], capture_output=True, text=True,
                         encoding="utf-8", env={**os.environ, "TZ": "America/New_York"}, timeout=30)       # not Bangkok: the page must not care
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout)


def rec(i, day="2026-12-13", done_at="2026-12-13T21:30:00+07:00", task="footbath", **kw):
    base = {"id": i, "day": day, "done_at": done_at, "task_key": task, "status": "pending", "source": "line", "no_photo": False,
            "points": ["ซอง", "1-2", "3-4"] if task == "footbath" else [], "areas": ["ซอง", "1-2", "3-4"] if task == "footbath" else [],
            "area_named": False, "area_unknown": False, "waiting_file": False, "tick": True, "photos": [], "flags": []}
    return {**base, **kw}


# --------------------------------------------------------------------------------------------- the page's pieces
def test_the_page_pieces_and_its_wiring():
    page = (STATIC / "index.html").read_text(encoding="utf-8")
    for needle in ('id="navFohClean"', "<span>ทำความสะอาดหน้าโรง</span>", '<section id="fohCleanView" hidden>', 'id="fcTabs"', 'id="fcTabGrid"',
                   'id="fcTabQueue"', 'id="fcTabTasks"', 'id="fcBody"', 'id="fcError"', '<script src="/static/fohclean.js"></script>'):
        assert needle in page, needle
    assert page.index("/static/fohclean.js") < page.index("/static/app.js")
    app_js = (STATIC / "app.js").read_text(encoding="utf-8")
    assert '"fohClean"' in app_js.split("const VIEW_NAMES = ")[1].split("\n")[0]
    assert 'fohClean: "navFohClean"' in app_js and '$("navFohClean").addEventListener("click", () => goHash("#foh-clean"))' in app_js
    fleet_js = (STATIC / "fleet.js").read_text(encoding="utf-8")
    assert 'return openFohClean(h.slice(10))' in fleet_js and '"fohClean"' in fleet_js.split("FLEET_VIEWS = ")[1].split("\n")[0]
    css = (STATIC / "app.css").read_text(encoding="utf-8")
    for cls in (".fc-ok", ".fc-wait", ".fc-nophoto", ".fc-own", ".fc-rej", ".fc-miss", ".fc-over", ".fc-pre", ".fc-ai", ".fc-today"):
        assert f"{cls} " in css or f"{cls}," in css, cls


def test_owner_only_no_menu_entry_so_staff_never_get_the_button_or_the_hash():
    from app import users
    for m in users.MENUS.values():
        assert "navFohClean" not in m.get("nav", []) and not m.get("hash", "").startswith("#foh-clean")
        assert not any(a.startswith("/api/foh-clean") for a in m.get("api", []))


def test_nothing_is_sent_to_line_and_no_emojis():
    js = (STATIC / "fohclean.js").read_text(encoding="utf-8")
    assert "api.line.me" not in js and "/push" not in js and "/reply" not in js
    assert not re.findall("[\U0001F000-\U0001FAFF☀-➿⬀-⯿️]", js)
    assert not re.search(r"cctv|ค่าแรง|เงินเดือน", js, re.I)
    for path in re.findall(r"/api/[a-z\-]+", js):                     # only its own owner-only endpoints
        assert path == "/api/foh-clean", path


# --------------------------------------------------------------------------------------------- pure helpers (Node)
@node
def test_the_hash_of_each_tab(tmp_path):
    got = run("""[fcParseHash(""), fcParseHash("2026-11"), fcParseHash("queue"), fcParseHash("tasks"), fcParseHash("2026-13"), fcParseHash("x"),
      fcHash("grid"), fcHash("grid", "2026-12"), fcHash("queue", "2026-12"), fcHash("tasks")]""", {}, tmp_path)
    assert got == [{"tab": "grid", "month": ""}, {"tab": "grid", "month": "2026-11"}, {"tab": "queue", "month": ""}, {"tab": "tasks", "month": ""},
                   {"tab": "grid", "month": ""}, {"tab": "grid", "month": ""},
                   "#foh-clean", "#foh-clean/2026-12", "#foh-clean/queue", "#foh-clean/tasks"]


@node
def test_times_are_bangkok_whatever_the_server_or_browser_zone(tmp_path):
    got = run("""[fcWhen("2026-12-13T21:32:00+07:00"), fcWhen("2026-12-07T17:02:00+00:00"), fcWhen("2026-12-07T17:02:00Z"),
      fcWhen("2026-12-14T09:05:11"), fcHM("2026-12-08 00:27:00+07"), fcWhen(null), fcWhen("nonsense"),
      fcDMY("2026-12-02"), fcMY("2026-12"), fcAddDay("2026-12-31", 1), fcAddDay("2026-12-01", -1), fcShift("2026-01", -1), fcShift("2026-12", 1)]""",
              {}, tmp_path)
    assert got == ["13/12/2026 21:32", "08/12/2026 00:02", "08/12/2026 00:02", "14/12/2026 09:05", "00:27", "", "",
                   "02/12/2026", "12/2026", "2027-01-01", "2026-11-30", "2025-12", "2027-01"]


@node
def test_the_weekly_last_done_column(tmp_path):
    rows = [{"group": "daily"}, {"group": "weekly", "last_day": None, "every": 7}, {"group": "weekly", "last_day": "2026-12-14", "since_days": 0, "every": 7},
            {"group": "weekly", "last_day": "2026-12-08", "since_days": 6, "every": 7}, {"group": "weekly", "last_day": "2026-12-07", "since_days": 7, "every": 7},
            {"group": "weekly", "last_day": "2026-12-06", "since_days": 8, "every": 7}]
    got = run("DATA.rows.map(fcSince)", {"rows": rows}, tmp_path)
    assert got == [{"text": "", "level": ""}, {"text": "ไม่เคย", "level": "bad"}, {"text": "วันนี้", "level": ""}, {"text": "6 วัน", "level": ""},
                   {"text": "7 วัน", "level": "warn"}, {"text": "8 วัน", "level": "bad"}]


@node
def test_the_time_done_is_typed_as_24_hours(tmp_path):
    got = run('["21:30", "9:05", "09.05", "0905", " 7:00 ", "24:00", "12:60", "9", "ab:cd", ""].map(fcParseHM)', {}, tmp_path)
    assert got == ["21:30", "09:05", "09:05", "09:05", "07:00", None, None, None, None, None]


@node
def test_marks_map_to_a_css_class(tmp_path):
    got = run('["/", "M", "o", "t", "X", "a", "-", "!", ".", "", "?"].map((s) => fcMarkOf(s)[1])', {}, tmp_path)
    assert got == ["ok", "own", "wait", "nophoto", "rej", "ai", "miss", "over", "pre", "none", "none"]


@node
def test_what_can_be_confirmed_and_the_area_wording(tmp_path):
    recs = [rec(1), rec(2, task=None, points=[], areas=[]), rec(3, area_unknown=True, areas=[]), rec(4, status="confirmed"),
            rec(5, task="toilet"), rec(6, areas=["1-2"], area_named=True), rec(7, areas=[])]
    got = run("DATA.recs.map((r) => [fcCanConfirm(r), fcAreaText(r)])", {"recs": recs}, tmp_path)
    assert got == [[True, "ซอง / 1-2 / 3-4 (ไม่ระบุจุด ติ๊กทุกจุด)"], [False, ""], [False, "ไม่รู้ว่าจุดไหน"], [False, "ซอง / 1-2 / 3-4 (ไม่ระบุจุด ติ๊กทุกจุด)"],
                   [True, ""], [True, "1-2"], [False, "ยังไม่ได้เลือกจุด"]]


@node
def test_day_groups_newest_first_and_unmatched_last(tmp_path):
    recs = [rec(1, day="2026-12-12", done_at="2026-12-12T08:02:00+07:00"), rec(2, task=None, day="2026-12-10", points=[], areas=[]),
            rec(3, day="2026-12-13", done_at="2026-12-13T07:30:00+07:00"), rec(4, day="2026-12-13", done_at="2026-12-13T21:32:00+07:00")]
    got = run("fcGroups(DATA.recs).map((g) => [g.label, g.records.map((r) => r.id)])", {"recs": recs}, tmp_path)
    assert got == [["13/12/2026", [4, 3]], ["12/12/2026", [1]], ["ไม่รู้ว่างานอะไร", [2]]]


@node
def test_default_ticks_and_an_untick_survives_a_reload(tmp_path):
    first = [rec(1), rec(2, no_photo=True, tick=False), rec(3, waiting_file=True, tick=False), rec(4, task=None, points=[], areas=[], tick=False)]
    again = [rec(1), rec(2, no_photo=True, tick=False), rec(5)]                  # 3 and 4 decided meanwhile, 5 is new
    got = run("""fcSyncSel(DATA.first); const a = [...fc.sel].sort();
      fc.sel.delete(1);                                                         // the owner unticks 1
      fcSyncSel(DATA.again); const b = [...fc.sel].sort();
      [a, b]""", {"first": first, "again": again}, tmp_path)
    assert got == [[1], [5]]


@node
def test_queue_counts_filters_and_the_bulk_message(tmp_path):
    recs = [rec(1), rec(2, no_photo=True), rec(3, task=None, points=[], areas=[]), rec(4, waiting_file=True), rec(5, source="photo_ai"),
            rec(6, task=None, points=[], areas=[], no_photo=True)]
    got = run("""[fcCounts(DATA.recs), ["all", "no_photo", "unmatched", "waiting_file", "ai"].map((f) => fcFiltered(DATA.recs, f).map((r) => r.id)),
      fcSkippedText({confirmed: 12, skipped: [{id: 1, why: "ตัดสินแล้ว"}, {id: 2, why: "ยังไม่ได้เลือกจุด"}, {id: 3, why: "ตัดสินแล้ว"}]}),
      fcSkippedText({confirmed: 3, skipped: []}), fcPhotoUrl(42, true), fcPhotoUrl(42, false)]""", {"recs": recs}, tmp_path)
    assert got[0] == {"pending": 6, "no_photo": 1, "unmatched": 2, "waiting_file": 1, "ai": 1}
    assert got[1] == [[1, 2, 3, 4, 5, 6], [2], [3, 6], [4], [5]]
    assert got[2] == "ยืนยันแล้ว 12 รายการ · ข้าม ตัดสินแล้ว 2, ยังไม่ได้เลือกจุด 1"
    assert got[3] == "ยืนยันแล้ว 3 รายการ"
    assert got[4:] == ["/api/foh-clean/photo/42?thumb=1&token=tok%20en", "/api/foh-clean/photo/42?token=tok%20en"]


@node
def test_the_scan_line(tmp_path):
    got = run("""[fcScanText({running: true, since: "2026-12-01 00:00:00"}),
      fcScanText({running: false, finished_at: "2026-12-14T09:05:11", since: "2026-12-01 00:00:00",
                  result: {ready: true, rows: 3675, new: 80, updated: 0, photos_added: 250, voided: 1}}),
      fcScanText({running: false, finished_at: "2026-12-14T09:05:11", result: {ready: true, skipped: "no group"}}),
      fcScanText({running: false, error: "boom"})]""", {}, tmp_path)
    assert got == ["กำลังอ่านข้อความ ตั้งแต่ 01/12/2026…",
                   "อ่านล่าสุด 14/12/2026 09:05 (ตั้งแต่ 01/12/2026) · ข้อความ 3675 · รายการใหม่ 80 · ปรับ 0 · เพิ่มรูป 250 · ยกเลิก 1",
                   "อ่านล่าสุด 14/12/2026 09:05 · ยังไม่ได้ตั้งกลุ่มไลน์", "อ่านครั้งล่าสุดไม่สำเร็จ: boom"]


@node
def test_a_late_answer_never_paints_over_another_tab(tmp_path):
    # review 14 Dec 2026 (S3): a decision answered after the owner moved to ตาราง left the queue painted over the grid
    got = run("""const view = { hidden: false };
      globalThis.$ = (id) => (id === "fohCleanView" ? view : null);
      globalThis.jsonOpts = (m, b) => ({ method: m, body: b });
      let answer; globalThis.api = () => new Promise((res) => { answer = res; });
      const painted = []; globalThis.fcPaintQueue = () => painted.push("queue");
      (async () => {
        fc.tab = "queue"; fc.queue = { records: [DATA.r], flagged: [] };
        const p1 = fcQueueAct(DATA.r, "note", { note: "x" }, () => {});
        fc.tab = "grid"; answer({ ...DATA.r, note: "x" }); await p1;
        const p2 = fcQueueAct(DATA.r, "note", { note: "y" }, () => {});
        fc.tab = "queue"; answer({ ...DATA.r, note: "y" }); await p2;
        return [painted, fc.queue.records.map((x) => x.note)];
      })()""", {"r": rec(1)}, tmp_path)
    assert got == [["queue"], ["y"]]                                       # the data is kept; only the tab on screen is painted
    src = (STATIC / "fohclean.js").read_text(encoding="utf-8")
    assert src.count('if (fcOnTab("tasks")) fcPaintTasks();') == 1
    # เริ่มนับ and the backfill are a section of ตั้งค่า since 22 Dec 2026: saving there draws its own box only, never this page's tab
    assert "fcPaintSettings(); } catch (e) { fail(e); }" in src
    paint_tasks = src[src.index("function fcPaintTasks() {"):src.index("// one item: its row")]
    assert "fcSettingsCard" not in paint_tasks and 'href: "#settings/clean"' in paint_tasks


@node
def test_the_photo_sorter_line_in_settings(tmp_path):
    """ตั้งค่า: what the AI คัดรูป line says (owner 29 Dec 2026), and the two things a taken-off photo can be."""
    got = run("""[fcSortText({ ready: false }), fcSortText({ ready: true, key: false }),
      fcSortText({ ready: true, key: true, on: true, month: { looked: 120, taken_off: 14 } }), fcSortText({ ready: true, key: true }), FC_SORTED]""",
              {}, tmp_path)
    assert "schema_v144.sql" in got[0] and "ANTHROPIC_API_KEY" in got[1]
    assert got[2] == "เดือนนี้ดูแล้ว 120 รูป · เอาออก 14 รูป" and got[3] == "เดือนนี้ดูแล้ว 0 รูป · เอาออก 0 รูป"
    assert got[4] == {"ice": "รูปน้ำแข็ง", "sheet": "รูปเอกสาร"}
    js = (STATIC / "fohclean.js").read_text(encoding="utf-8")
    assert "p.sorted_out" in js and 'jsonOpts("PUT", { photo_sort: e.target.checked })' in js
