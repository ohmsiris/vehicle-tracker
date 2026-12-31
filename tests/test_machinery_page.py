"""เครื่องจักร is ONE page with tabs (owner, 25 Dec 2026): ถึงกำหนด, อะไหล่และสเปค, ประวัติซ่อมบำรุง. The three tabs keep the addresses and
the menu ticks the three old pages had, the programs are a section of ตั้งค่า, and the menu shows one button."""
import re
from pathlib import Path

from app import users

STATIC = Path(__file__).resolve().parent.parent / "static"
HTML = (STATIC / "index.html").read_text(encoding="utf-8")
PLAN_JS = (STATIC / "machplan.js").read_text(encoding="utf-8")
FLEET_JS = (STATIC / "fleet.js").read_text(encoding="utf-8")
APP_JS = (STATIC / "app.js").read_text(encoding="utf-8")


def test_the_menu_has_one_machinery_button_and_the_old_pages_are_gone():
    assert HTML.count('id="navMachIndex"') == 1
    for gone in ('id="navMachParts"', 'id="navMachPlan"', 'id="navMachLog"', 'id="machinePlanView"', 'id="machinePartsView"', 'id="machineLogView"'):
        assert gone not in HTML
    for gone in ('"machineParts"', '"machinePlan"', '"machineLog"', "navMachParts", "navMachPlan", "navMachLog"):
        assert gone not in APP_JS and gone not in FLEET_JS
    # บิลซื้อของ and สต๊อก stay where they were (owner: "good leave it be")
    assert HTML.count('id="navPurchases"') == 1 and HTML.count('id="navStock"') == 1


def test_each_tab_has_its_pane_inside_the_page_and_its_old_address():
    view = HTML[HTML.index('<section id="machineryView"'):HTML.index("</section>", HTML.index('<section id="machineryView"'))]
    tabs = re.findall(r'\{ key: "(\w+)", hash: "([\w-]+)", label: "([^"]+)", pane: "(\w+)" \}', PLAN_JS)
    assert [(k, h, label) for k, h, label, _ in tabs] == [("due", "machinery", "ถึงกำหนด"), ("parts", "machine-parts", "อะไหล่และสเปค"),
                                                          ("log", "machine-log", "ประวัติซ่อมบำรุง")]
    for key, address, _, pane in tabs:
        assert HTML.count(f'id="{pane}"') == 1 and f'id="{pane}"' in view
        assert f'h === "{address}"' in FLEET_JS and f'openMachinery("{key}")' in FLEET_JS
    # what each tab draws into is inside its pane
    for box in ("mcStrip", "mcRows", "mcMatrix", "mpList", "mlList", "mcBranchSeg", "mppReport", "mppPm"):
        assert HTML.count(f'id="{box}"') == 1 and f'id="{box}"' in view


def test_the_menu_ticks_are_the_same_keys_and_each_opens_its_tab():
    m = users.MENUS
    assert m["machinery"]["nav"] == ["navMachIndex"] and m["machinery"]["hash"] == "#machinery"
    assert m["machine_parts"]["hash"] == "#machine-parts" and m["machine_log"]["hash"] == "#machine-log"
    assert m["machine_plan"]["hash"] == "#settings/machines"                      # the programs: a section of ตั้งค่า
    for key in ("machine_parts", "machine_plan", "machine_log"):
        assert m[key]["nav"] == []                                                # no button of their own: users.js shows เครื่องจักร for any tab
    assert "/api/machine-files" in m["machinery"]["api"]                           # the two files belong to ถึงกำหนด
    parts_only = users.me_for({"id": "u", "username": "n", "name": "น้อย", "role": "staff", "menus": ["machine_parts"]})
    assert parts_only["hashes"] == ["#machine-parts"] and parts_only["home"] == "#machine-parts"
    users_js = (STATIC / "users.js").read_text(encoding="utf-8")
    assert '$("navMachIndex").hidden = !mcTabsFor().length' in users_js


def test_the_files_are_asked_for_one_branch_at_a_time():
    main = (STATIC.parent / "app" / "main.py").read_text(encoding="utf-8")
    for route in ("/api/machine-files/report.xlsx", "/api/machine-files/pm-list.xlsx"):
        block = main[main.index(f'"{route}"'):main.index(f'"{route}"') + 900]
        assert 'branch: str = ""' in block and "branch=" in block
    assert "&branch=" in PLAN_JS


def test_the_compressor_motor_nameplate_is_on_the_machines_own_page_not_on_the_parts_tab():
    """Owner, 31 Dec 2026: "why is it in the main page cant it be on the machine"."""
    html = (Path(__file__).resolve().parent.parent / "static" / "index.html").read_text(encoding="utf-8")
    machine_page = html[html.index('<section id="machineView"'):]
    assert 'id="mdMotor"' in machine_page[:machine_page.index("</section>")]
    assert machine_page.index('id="mdHead"') < machine_page.index('id="mdMotor"') < machine_page.index('id="mdPlan"')
    assert "mmTable" not in html and "mmBox" not in html


def test_the_motor_table_stacks_delta_over_star_like_a_nameplate():
    """Owner, 31 Dec 2026: "you could stack it tgt no??? like stardelta V and A ... like a motor nameplate"."""
    js = (Path(__file__).resolve().parent.parent / "static" / "machinery.js").read_text(encoding="utf-8")
    card = js[js.index("function motorCard"):js.index("async function renderMachineMotor")]
    assert 'text: "Δ"' in card and 'text: "Y"' in card          # a line for each connection
    assert card.index('th("แรงดัน"') < card.index('th("กระแส"')  # one volts column and one amps column for both lines
    assert "กระแส Δ" not in card and "กระแส Y" not in card
    assert "rows.flatMap(lines)" in card                          # two table rows a motor


def test_the_delta_star_column_has_no_header_word():
    """Owner, 31 Dec 2026, pinned on the header: "ต่อ not needed". The Δ and Y marks stay, they tell the two lines apart."""
    js = (Path(__file__).resolve().parent.parent / "static" / "machinery.js").read_text(encoding="utf-8")
    card = js[js.index("function motorCard"):js.index("async function renderMachineMotor")]
    assert 'th("ต่อ"' not in card and 'th("", "mm-conn")' in card


def test_the_motor_table_is_coloured_without_red_or_green():
    """Owner, 31 Dec 2026: "could do with more colours". Δ blue, Y violet, header and kW in the app's blue; red and green mean
    bad and good in IceBox, so they stay off plain nameplate values."""
    css = (Path(__file__).resolve().parent.parent / "static" / "app.css").read_text(encoding="utf-8")
    rules = [line for line in css.splitlines() if line.startswith((".mm-table", ".mm-kw"))]
    joined = "\n".join(rules)
    assert "tr.mm-d td.mm-conn" in joined and "tr.mm-y td.mm-conn" in joined and ".mm-kw" in joined
    assert "--ok" not in joined and "--bad" not in joined


def test_a_motors_form_has_no_status_box_and_a_compressor_motors_no_shared_ticks():
    """Owner, 31 Dec 2026, on a compressor motor's form: "status not needed?? since we dont have like the queue for motors anyways /
    and the boxes". The stored values stay in the draft and go back unchanged on save."""
    js = (Path(__file__).resolve().parent.parent / "static" / "machinery.js").read_text(encoding="utf-8")
    form = js[js.index("function openPartDialog"):js.index("function sharedPicker")]
    assert 'isMotor ? null : mselect(d, "status"' in form
    assert "isCompressorMotor ? null : sharedPicker(d)" in form
    save = js[js.index("async function savePart"):js.index("async function savePart") + 500]
    assert '["status"]' in save and "shared_machine_ids" in save      # still sent from the draft: nothing stored is wiped


# ---- the refrigeration system picture and the freezer's spec, on a tube machine's own page (owner, 31 Dec 2026: "looks good build it")
def _system_js():
    return (STATIC / "machsystem.js").read_text(encoding="utf-8")


def test_the_system_picture_is_under_the_machines_name_and_the_freezer_table_under_the_motor_table():
    machine_page = HTML[HTML.index('<section id="machineView"'):]
    machine_page = machine_page[:machine_page.index("</section>")]
    order = [machine_page.index(f'id="{box}"') for box in ("mdHead", "mdSystem", "mdMotor", "mdFreezer", "mdPlan")]
    assert order == sorted(order)
    assert HTML.index('src="/static/machinery.js"') < HTML.index('src="/static/machsystem.js"') < HTML.index('src="/static/machplan.js"')
    page_js = (STATIC / "machinery.js").read_text(encoding="utf-8")
    assert "renderMachineSystem(mc.current" in page_js[page_js.index("async function renderMachinePage"):page_js.index("function startMachineEdit")]


def test_only_a_tube_machine_in_use_gets_the_freezer_table_and_one_with_a_cooling_tower_the_picture():
    """A brine-pond machine has no freezer column. Owner, 31 Dec 2026: "leave kk bc its evaporative condenser" (the picture has a cooling tower)."""
    js = _system_js()
    block = js[js.index("function renderMachineSystem"):]
    assert 'm.kind === "เครื่อง"' in block and "m.active !== false" in block
    assert 'm.condenser !== "Evaporative"' in block
    page_js = (STATIC / "machinery.js").read_text(encoding="utf-8")
    assert 'mselect(d, "condenser", "คอนเดนเซอร์"' in page_js and "mc.opts.condensers" in page_js


def test_the_picture_shows_the_parts_the_owner_settled_on_and_none_he_took_out():
    js = _system_js()
    picture = js[js.index("const MS_PICTURE"):js.index("function systemCard")]
    for part in ("Accumulator", "Oil", "Separator", "คอนเดนเซอร์", "Receiver", "คูลลิ่งทาวเวอร์", "ปั๊มคอนเดนเซอร์", "วาล์วจ่ายน้ำยา", "คัตเตอร์"):
        assert part in picture
    for gone in ("Heat Exchanger", "mesh", "บางเครื่องไม่มี"):
        assert gone not in picture


def test_the_picture_carries_no_figures_of_its_own():
    """The model, the kW and the tube count come from the machine's own records; nothing is filled in for it."""
    js = _system_js()
    for baked in ("1,339", "1339", "8WB", "160 kW", "MYCOM"):
        assert baked not in js
    card = js[js.index("function systemCard"):js.index("function freezerCard")]
    assert "m.make" in card and "m.model" in card and "freezer_tubes" in card and "textContent" in card


def test_the_two_boxes_with_a_spec_jump_to_their_tables():
    js = _system_js()
    picture = js[js.index("const MS_PICTURE"):js.index("function systemCard")]
    assert 'data-go="mdFreezer"' in picture and 'data-go="mdMotor"' in picture
    assert "scrollIntoView" in js


def test_what_is_not_recorded_about_the_freezer_shows_as_not_known():
    js = _system_js()
    card = js[js.index("function freezerCard"):js.index("function openFreezerDialog")]
    assert "mmUnknown()" in card
    for label in ("ผู้ผลิต", "ปีที่ติดตั้ง", "หลอดทั้งหมด", "ใช้งาน", "อุดแล้ว", "ขนาดหลอด", "ความยาวหลอด", "วัสดุหลอด", "แก้ไข"):
        assert label in card


def test_the_freezer_form_saves_only_the_freezer_boxes_of_the_machine():
    js = _system_js()
    save = js[js.index("async function saveFreezer"):]
    assert "/api/machines/" in save and '"PATCH"' in save
    for key in ("freezer_make", "freezer_year", "freezer_tubes", "freezer_plugged", "freezer_tube_size", "freezer_tube_length", "freezer_tube_material"):
        assert key in js
    assert HTML.count('id="freezerDialog"') == 1 and HTML.count('id="fzSave"') == 1
