"""ตั้งค่า is ONE page (owner, 22 Dec 2026: "settings are getting overwhelming ... imagine a game settings"): a list of sections on
the left, one section shown at a time (static/settings.js). The settings that lived on other pages -- the board's, the maintenance
intervals, the CP queue table, the cleaning list's, the people who sign in -- are sections of it, and a person with their own sign-in
sees only the sections of their menus."""
import re
from pathlib import Path

from app import users

STATIC = Path(__file__).resolve().parent.parent / "static"
HTML = (STATIC / "index.html").read_text(encoding="utf-8")
JS = (STATIC / "settings.js").read_text(encoding="utf-8")


def sections() -> list[dict]:
    block = JS[JS.index("const ST_SECTIONS = ["):JS.index("];", JS.index("const ST_SECTIONS = ["))]
    out = []
    for m in re.finditer(r'\{ key: "([^"]+)", group: "([^"]+)", label: "([^"]+)"(.*?)(?=\n  \{ key:|\Z)', block, re.S):
        menu = re.search(r'menu: "([^"]+)"', m.group(4))
        out.append({"key": m.group(1), "group": m.group(2), "label": m.group(3), "menu": menu.group(1) if menu else None})
    return out


def test_every_section_has_its_box_and_nothing_else_does():
    keys = [s["key"] for s in sections()]
    assert keys == ["shops", "gps", "plan", "cp", "suppliers", "line-names", "line-media", "clean", "amr", "notify", "types", "places", "users"]
    assert re.findall(r'id="stSec_([^"]+)"', HTML) and sorted(re.findall(r'id="stSec_([^"]+)"', HTML)) == sorted(keys)
    # the groups stay together in the list (a group's name is written once, above its first section)
    groups = [s["group"] for s in sections()]
    assert [g for i, g in enumerate(groups) if i == 0 or groups[i - 1] != g] == ["รถ", "ซื้อของ", "LINE", "ไฟฟ้า", "บอร์ดผู้จัดการ", "ระบบ"]


def test_there_is_one_settings_menu_and_the_old_pages_are_gone():
    assert HTML.count('id="navSettings"') == 1
    for gone in ('id="navUsers"', 'id="navMgrSettings"', 'id="usersView"', 'id="mgrSettingsView"', 'id="plTabSet"', 'id="plSetPane"'):
        assert gone not in HTML
    side_top = HTML[HTML.index('<nav class="side-top">'):HTML.index("</nav>", HTML.index('<nav class="side-top">'))]
    assert 'id="navHome"' in side_top and 'id="navSettings"' in side_top               # under หน้าแรก, not inside a group
    # the boxes the other pages' scripts draw into are inside the settings page now
    view = HTML[HTML.index('<section id="settingsView"'):HTML.index("</section>", HTML.index('<section id="settingsView"'))]
    for box in ("stShops", "stSuppliers", "stGps", "plSetList", "gcSetBox", "stLine", "stLineMedia", "fcSetBox", "stAmrPull",
                "mgrSetNotify", "mgrSetTypes", "mgrSetPlaces", "usBody"):
        assert HTML.count(f'id="{box}"') == 1 and f'id="{box}"' in view
    # ...and the pages they came from point there; the old addresses still open
    fleet = (STATIC / "fleet.js").read_text(encoding="utf-8")
    assert '{ users: "users", "plan-settings": "plan", "mgr-settings": "notify" }' in fleet
    assert 'href="#settings/plan"' in HTML
    assert 'href: "#settings/clean"' in (STATIC / "fohclean.js").read_text(encoding="utf-8")
    assert 'href: "#settings/cp"' in (STATIC / "gpcp.js").read_text(encoding="utf-8")


def test_a_person_sees_only_the_sections_of_their_menus():
    secs = sections()
    by_menu = {}
    for s in secs:
        by_menu.setdefault(s["menu"], []).append(s["key"])
    assert by_menu == {"app_settings": ["shops", "suppliers"], "maintenance_plan": ["plan"], "mgr_settings": ["notify", "types", "places"],
                       None: ["gps", "cp", "line-names", "line-media", "clean", "amr", "users"]}          # None = the owner's alone
    for menu in (m for m in by_menu if m):
        me = users.me_for({"name": "x", "menus": [menu]})
        assert "#settings" in me["hashes"]                                               # the page opens for them (settings.js picks their sections)
    # the button is one menu's own (each sidebar button in one menu); settings.js shows it to the others by their sections
    assert [k for k, m in users.MENUS.items() if "navSettings" in m["nav"]] == ["app_settings"]
    assert '$("navSettings").hidden = !stVisible().length;' in (STATIC / "users.js").read_text(encoding="utf-8")
    assert "return !!sec.menu && (me.menus || []).includes(sec.menu);" in JS
    # someone with the board's settings alone lands on their first section, and the old link still opens for them
    me = users.me_for({"name": "x", "menus": ["mgr_settings"]})
    assert me["home"] == "#settings/notify" and "#mgr-settings" in me["hashes"] and me["nav"] == []
    assert "#plan-settings" in users.me_for({"name": "x", "menus": ["maintenance_plan"]})["hashes"]
    # the owner's sections stay the owner's on the server whatever the page shows: no menu opens their paths
    everything = list(users.MENUS)
    for path in ("/api/users", "/api/cartrack/box-checks", "/api/line/people", "/api/line/media-cleanup", "/api/universe/status"):
        assert not users.allowed(everything, path), path


def test_the_home_page_links_open_the_right_section():
    from app import home
    import inspect
    src = inspect.getsource(home)
    assert '"link": "#settings/amr"' in src and src.count('link="#settings/gps"') == 2 and '"#settings"' not in src
