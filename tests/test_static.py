import re
from collections import Counter
from pathlib import Path

STATIC = Path(__file__).resolve().parent.parent / "static"


def test_no_two_scripts_define_the_same_top_level_name():
    """The pages are plain scripts sharing one global scope, so a second `function truckRow` silently replaces the
    first (that once made the "where are my trucks" page draw roster cards with 'undefined' in them)."""
    names = Counter()
    for js in sorted(STATIC.glob("*.js")):
        for m in re.finditer(r"^(?:async\s+)?function\s+(\w+)|^(?:const|let|var)\s+(\w+)\s*=", js.read_text(encoding="utf-8"), re.M):
            names[m.group(1) or m.group(2)] += 1
    assert [n for n, c in names.items() if c > 1] == []


def test_a_select_s_empty_choice_is_never_also_one_of_its_choices():
    """The maintenance dialog's ประเภทงาน listed ซ่อม twice: the empty choice was labelled ซ่อม and the list of kinds
    has ซ่อม too (the same for a machine's ประเภท and เครื่อง). A field that always has a value has no empty choice."""
    from app import machinery

    choices = set(machinery.KINDS + machinery.EVENT_KINDS + machinery.PART_STATUSES + machinery.TUBE_TYPES)
    blanks = re.findall(r'blank:\s*"([^"]*)"', (STATIC / "machinery.js").read_text(encoding="utf-8"))
    assert blanks
    assert [b for b in blanks if b in choices] == []


def test_no_two_elements_of_the_page_share_an_id():
    """$("rtFrom") gives the FIRST element of that id: the Routes page's month list took the place of + ปรับค่าจ้าง's start date, so the
    date typed there was never read and every new wage was saved as starting today (owner, 29 Dec 2026, SB-PD004: "it said เริ่ม now but it
    didnt change the month")."""
    ids = Counter(re.findall(r'\sid="([^"]+)"', (STATIC / "index.html").read_text(encoding="utf-8")))
    assert [i for i, c in ids.items() if c > 1] == []


def test_the_calendar_button_can_be_tapped_on_an_iphone():
    """Safari on an iPhone opens its calendar only for a tap on the date input itself, not for showPicker(): the button beside วันที่โอน
    did nothing (owner, 30 Dec 2026). There the unseen input lies over the button, and a tapped input keeps the focus."""
    css = (STATIC / "app.css").read_text(encoding="utf-8")
    rule = re.search(r"@supports \(-webkit-touch-callout: none\) \{\s*\.dtf > input\.dtf-real \{([^}]*)\}", css)
    assert rule and "pointer-events: auto" in rule.group(1) and "z-index: 1" in rule.group(1)
    assert css.index("pointer-events: none", css.index(".dtf > input.dtf-real {")) < rule.start()      # the rule comes after the one it changes
    assert "if (!tapped) text.focus()" in (STATIC / "datefield.js").read_text(encoding="utf-8")
