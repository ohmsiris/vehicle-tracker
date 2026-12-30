"""แบบฟอร์ม (app/forms.py, owner 7 Dec 2026): the forms page's list and its gates, the pay months, the ใบลงเวลา ผลิต สระบุรี print made
from the slips' roll-call list (full code, period written in, blank-name sheets), the endpoints and the page's pieces."""
import re
from datetime import date
from pathlib import Path

import pytest

from app import forms
from app import timeslip as ts

ROOT = Path(__file__).resolve().parent.parent
TODAY = date(2026, 12, 7)
MONTH = "2026-12"                                     # 26/11/2026 - 25/12/2026


def emp(code, name=None, **kw):
    return {"id": f"id-{code}", "code": code, "full_name": name or f"คน {code}", "prefix": "", "branch": "สระบุรี", "position": "ผลิต",
            "status": "active", "start_date": None, "end_date": None, "pay_group": "company", **kw}


EMPLOYEES = [emp("SB-FR025", "แทะจอ"), emp("SB-FR024", "โซอู ( Mr. TIN CHO OO )"), emp("SB-FR112", "ทู (MR. ZAW LIN TUN)", start_date="2026-12-01"),
             emp("SB-FR030", "สมชาย ลาออก", status="resigned", end_date="2026-11-20"),
             emp("SB-FR031", "สมหญิง ออกกลางเดือน", status="resigned", end_date="2026-12-10"),
             emp("SB-FR005", "จ่ายจาก HQ", pay_group="hq"), emp("SB-FR040", "ช่างใหญ่", position="ช่าง"),
             emp("SB-PD001", "ทวาย", position="พนักงานขับรถสาย"), emp("SB-KK010", "แก่งคอย", branch="แก่งคอย"),
             emp("SB-FR200", "มาเดือนหน้า", start_date="2026-12-28")]


@pytest.fixture
def people_db(monkeypatch):
    monkeypatch.setattr(ts, "_employees", lambda: list(EMPLOYEES))


def people(*codes):
    return [{"employee_id": f"id-{c}", "code": c, "name": f"คน {c}"} for c in codes]


# --------------------------------------------------------------------------------------------- the list and its gates
def test_the_owner_may_use_every_form_and_each_names_its_own_gate():
    from app import users
    got = forms.catalogue(None, TODAY)
    assert [f["key"] for f in got["forms"]][0] == "timeslip" and all(f["can"] and f["needs"] is None for f in got["forms"])
    for f in forms.FORMS:                                                     # the gate named is the one the form's own page already has
        assert f["api"] in users.MENUS[f["menu"]]["api"], f["key"]
        assert f["kind"] in ("timeslip", "check", "signin", "xlsx", "page") and (f["kind"] == "timeslip" or f.get("hash") or f.get("url"))
        assert f.get("url", "").startswith(f["api"]) or f["kind"] not in ("xlsx", "check")
    assert not any("/api/payroll" in f["api"] or f["menu"] in users.PAY_MENUS for f in forms.FORMS)   # nothing that shows pay


def test_a_person_without_the_attendance_menu_sees_the_slip_greyed():
    got = {f["key"]: f for f in forms.catalogue(["forms", "stock"], TODAY)["forms"]}
    assert got["timeslip"]["can"] is False and got["timeslip"]["needs"] == "เวลาทำงาน"
    assert got["stock_sheet"]["can"] is True and got["advance"]["needs"] == "เบิกกลางเดือน"
    got = {f["key"]: f for f in forms.catalogue(["forms", "attendance"], TODAY)["forms"]}
    assert got["timeslip"]["can"] is True and got["route_sheet"]["can"] is False


def test_the_forms_menu():
    from app import users
    m = users.MENUS["forms"]
    assert (m["label"], m["group"], m["nav"], m["hash"], m["api"]) == ("แบบฟอร์ม", "พนักงาน", ["navForms"], "#forms", ["/api/forms"])
    assert users.allowed(["forms"], "/api/forms") and not users.allowed(["forms"], "/api/attendance/forms/timeslip.html")
    assert users.allowed(["attendance"], "/api/attendance/forms/timeslip.html")       # the slip: whoever may open เวลาทำงาน
    # ... and the page itself: เวลาทำงาน brings แบบฟอร์ม with it (the clerk who prints the slips), her stored ticks unchanged
    assert users.allowed(["attendance"], "/api/forms") and not users.allowed(["stock"], "/api/forms")
    me = users.me_for({"name": "เมย์", "role": "staff", "menus": ["attendance"]})
    assert me["menus"] == ["attendance"] and "navForms" in me["nav"] and "#forms" in me["hashes"] and me["home"] == "#attendance"


# --------------------------------------------------------------------------------------------- the pay month
def test_months_offered_and_the_default_a_week_ahead():
    assert forms.default_month(TODAY) == MONTH
    assert forms.default_month(date(2026, 12, 19)) == "2027-01"              # slips for the next period are printed before the 26th
    assert forms.default_month(date(2026, 10, 1)) == "2026-12"               # never before the first slips
    assert [m["month"] for m in forms.months(TODAY)] == ["2026-12", "2027-01"]
    assert [m["month"] for m in forms.months(date(2027, 3, 10))] == ["2027-01", "2027-02", "2027-03", "2027-04"]
    assert forms.months(TODAY)[0] == {"month": MONTH, "label": "ธันวาคม 2569", "period": "รอบ 26 พฤศจิกายน ถึง 25 ธันวาคม พ.ศ. 2569"}
    assert forms.check_month("", TODAY) == MONTH and forms.check_month("2027-01", TODAY) == "2027-01"
    for bad, why in (("2026-11", "เริ่มที่งวด"), ("2027-02", "ล่วงหน้า"), ("2026-13", "ไม่ถูกต้อง"), ("x", "ไม่ถูกต้อง")):
        with pytest.raises(forms.FormError, match=why):
            forms.check_month(bad, TODAY)


def test_the_period_blanks_in_thai_with_the_be_year():
    assert forms.period_parts(MONTH) == ("พฤศจิกายน", "ธันวาคม", 2569)
    assert forms.period_parts("2027-01") == ("ธันวาคม", "มกราคม", 2570)        # the 25th's year, as the reader's period_label


def test_rows_26_to_25_and_days_the_period_lacks_are_hatched():
    rows = forms.slip_rows(MONTH)
    assert [r["day"] for r in rows] == list(range(26, 32)) + list(range(1, 26))
    assert [r["day"] for r in rows if r["off"]] == [31]                       # November has 30 days
    assert [r["day"] for r in forms.slip_rows("2027-03") if r["off"]] == [29, 30, 31]   # February 2027
    assert not any(r["off"] for r in forms.slip_rows("2027-01"))


# --------------------------------------------------------------------------------------------- the paper
def _slips(page):
    return re.findall(r'<div class="slip">.*?</table>.*?</div></div></div>', page, re.S)


def test_the_print_has_full_codes_the_period_and_the_readers_layout():
    page = forms.timeslip_html(MONTH, people("SB-FR024", "SB-FR025", "SB-FR112"))
    assert page.count('<section class="sheet">') == 2 and page.count('<div class="slip">') == 4     # an odd list ends with a blank one
    assert "SB-FR024" in page and "SB-FR112" in page and ">FR024<" not in page
    assert page.count('<span class="v">พฤศจิกายน</span>') == 4 and page.count('<span class="v">ธันวาคม</span>') == 4
    assert page.count('<span class="v">2569</span>') == 4
    assert page.count('<td class="day">') == 4 * 31 and page.count('class="sep"') + page.count('class="sep off"') == 4
    for must in ("กลางวัน", "กลางคืน", "OT<br>(ชม.)", "หมายเหตุ", "รวม", "สรุป", "จำนวนวันทำงาน", "รวมชั่วโมง OT", "ตัดตามเส้นประ",
                 "รอบ 26 พฤศจิกายน ถึง 25 ธันวาคม พ.ศ. 2569 · 3 คน (2 แผ่น)"):
        assert must in page, must
    assert "{{" not in page and "undefined" not in page
    assert "หัวหน้า" not in page and "ลายเซ็น" not in page                   # no per-row leader initials column (owner declined)
    last = page.rsplit('<div class="slip">', 1)[1]
    assert '<span class="v"></span></div><div class="grow"><small>ชื่อ – สกุล</small><span class="v"></span>' in last


def test_names_are_escaped():
    page = forms.timeslip_html(MONTH, [{"employee_id": "x", "code": "SB-FR1", "name": '<script>alert("x")</script> & co'}])
    assert "<script>alert" not in page and "&lt;script&gt;" in page and "&amp; co" in page


def test_blank_name_sheets_for_new_hires_keep_the_period():
    page = forms.timeslip_html(MONTH, people("SB-FR024"), blank=2)
    assert page.count('<section class="sheet">') == 2 and page.count('<div class="slip">') == 4 and "SB-FR024" not in page
    assert page.count('<span class="v">ธันวาคม</span>') == 4 and "ใบเปล่า (ไม่มีชื่อ) 2 แผ่น" in page


def test_pick_a_few_in_the_lists_order():
    ps = people("SB-FR024", "SB-FR025", "SB-FR026")
    assert forms.pick(ps, "") == ps and forms.pick(ps, None) == ps
    assert [p["code"] for p in forms.pick(ps, "id-SB-FR026, id-SB-FR024")] == ["SB-FR024", "SB-FR026"]
    assert [p["code"] for p in forms.pick(ps, ["id-SB-FR025"])] == ["SB-FR025"]
    with pytest.raises(forms.FormError, match="ไม่พบ"):
        forms.pick(ps, "id-nobody")


# --------------------------------------------------------------------------------------------- the same list as the roll call
def test_printed_for_exactly_the_roll_calls_list(people_db):
    view = forms.timeslip_people(MONTH, TODAY)
    base = ts.roster(EMPLOYEES, MONTH)
    roll = ts.roll_call_of(base, [])
    printed = [p["code"] for p in view["people"]]
    assert printed == [p["code"] for p in ts.roster_for(MONTH)] == ["SB-FR024", "SB-FR025", "SB-FR031", "SB-FR112"]
    assert set(printed) == {p["code"] for p in roll["missing"]} | {p["code"] for p in roll["leaving"]}
    by = {p["code"]: p for p in view["people"]}
    assert by["SB-FR031"]["leaving_text"] == "ลาออก 10/12/2026" and by["SB-FR112"]["start_text"] == "เริ่ม 01/12/2026"
    assert by["SB-FR024"]["leaving_text"] is None and by["SB-FR024"]["start_text"] is None
    assert view["count"] == 4 and view["sheets"] == 2 and view["period_text"] == "รอบ 26 พฤศจิกายน ถึง 25 ธันวาคม พ.ศ. 2569"
    assert set(view["people"][0]) == {"employee_id", "code", "name", "position", "leaving_text", "start_text"}   # names only: no pay
    assert view["groups_text"] is None and all(p["position"] is None for p in view["people"])            # ผลิต only: nothing to say
    assert "SB-FR200" in [p["code"] for p in forms.timeslip_people("2027-01", TODAY)["people"]]          # starts on the 28th: next month


def test_truck_helpers_are_printed_after_the_production_staff_with_their_own_heading(monkeypatch):
    # owner, 25 Dec 2026: "เด็กรถ too", from the round of 26/12/2026
    monkeypatch.setattr(ts, "_employees", lambda: EMPLOYEES + [emp("SB-FR021", "เอ้", position="เด็กรถ"), emp("SB-FR067", "ลี", position="เด็กรถ")])
    assert "เด็กรถ" not in [p["position"] for p in forms.timeslip_people(MONTH, TODAY)["people"]]
    view = forms.timeslip_people("2027-01", TODAY)
    assert [p["code"] for p in view["people"]] == ["SB-FR024", "SB-FR025", "SB-FR112", "SB-FR200", "SB-FR021", "SB-FR067"]
    assert [p["position"] for p in view["people"]] == [None] * 4 + ["เด็กรถ"] * 2 and view["groups_text"] == "ผลิต 4 คน · เด็กรถ 2 คน"
    page, _name = forms.timeslip_form("2027-01", TODAY)
    assert page.count("<span>ใบลงเวลา – พนักงานฝ่ายผลิต</span><small>ผลิต</small>") == 4
    assert page.count("<span>ใบลงเวลา – เด็กรถ</span><small>เด็กรถ</small>") == 2
    assert page.index("SB-FR200") < page.index("SB-FR021") < page.index("SB-FR067")
    blank, _name = forms.timeslip_form("2027-01", TODAY, blank=1)
    assert blank.count("พนักงานฝ่ายผลิต</span>") == 2 and "เด็กรถ</span>" not in blank


def test_the_print_uses_the_roll_call_loader(monkeypatch):
    seen = []
    monkeypatch.setattr(ts, "roster_for", lambda month: seen.append(month) or people("SB-FR024", "SB-FR025"))
    page, name = forms.timeslip_form("2027-01", TODAY)
    assert seen == ["2027-01"] and "SB-FR025" in page and "รอบ 26 ธันวาคม ถึง 25 มกราคม พ.ศ. 2570" in page
    assert name == "ใบลงเวลา ผลิต สระบุรี มกราคม 2570.html"
    page, name = forms.timeslip_form(MONTH, TODAY, only="id-SB-FR025")
    assert "SB-FR025" in page and "SB-FR024" not in page and name == "ใบลงเวลา ผลิต สระบุรี (เลือกคน) ธันวาคม 2569.html"
    seen.clear()
    page, name = forms.timeslip_form(MONTH, TODAY, blank=1)
    assert seen == [] and "SB-FR" not in page and name == "ใบลงเวลา ผลิต สระบุรี ใบเปล่า ธันวาคม 2569.html"
    for bad in ("x", -1, 11):
        with pytest.raises(forms.FormError):
            forms.timeslip_form(MONTH, TODAY, blank=bad)
    monkeypatch.setattr(ts, "roster_for", lambda month: [])
    with pytest.raises(forms.FormError, match="ใบเปล่าแทน"):
        forms.timeslip_form(MONTH, TODAY)


# --------------------------------------------------------------------------------------------- the endpoints
@pytest.fixture
def client(monkeypatch):
    from fastapi.testclient import TestClient

    from app import main
    from app.config import settings
    object.__setattr__(settings, "app_token", "owner-code")
    object.__setattr__(settings, "supabase_url", "http://x")
    object.__setattr__(settings, "supabase_service_key", "k")
    menus = {"u_clerk": ["forms", "attendance"], "u_shop": ["forms", "stock"], "u_drv": ["sales_sheets"]}
    monkeypatch.setattr(main.users, "session_user", lambda tok: {"name": "เมย์", "role": "staff", "menus": menus[tok]} if tok in menus else None)
    monkeypatch.setattr(main.mgr, "today_th", lambda: TODAY)
    monkeypatch.setattr(ts, "_employees", lambda: list(EMPLOYEES))
    return TestClient(main.app)


def test_the_list_endpoint_says_what_each_person_may_use(client):
    got = client.get("/api/forms", headers={"X-App-Token": "owner-code"}).json()
    assert all(f["can"] for f in got["forms"]) and got["month"] == MONTH and [m["month"] for m in got["months"]] == ["2026-12", "2027-01"]
    shop = {f["key"]: f["can"] for f in client.get("/api/forms", headers={"X-App-Token": "u_shop"}).json()["forms"]}
    assert shop["timeslip"] is False and shop["stock_sheet"] is True
    assert client.get("/api/forms", headers={"X-App-Token": "u_drv"}).status_code == 403          # no แบบฟอร์ม menu
    assert client.get("/api/forms", headers={"X-App-Token": "wrong"}).status_code == 403


def test_the_slip_print_is_for_whoever_may_open_attendance(client):
    r = client.get("/api/attendance/forms/timeslip.html?month=2026-12", headers={"X-App-Token": "u_clerk"})
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/html")
    assert r.headers["content-disposition"].startswith("attachment;") and "SB-FR024" in r.text and "SB-PD001" not in r.text
    assert client.get("/api/attendance/forms/timeslip.html", headers={"X-App-Token": "u_shop"}).status_code == 403
    assert client.get("/api/attendance/forms/timeslip", headers={"X-App-Token": "u_shop"}).status_code == 403
    got = client.get("/api/attendance/forms/timeslip?month=2026-12", headers={"X-App-Token": "u_clerk"}).json()
    assert [p["code"] for p in got["people"]] == ["SB-FR024", "SB-FR025", "SB-FR031", "SB-FR112"]
    r = client.get("/api/attendance/forms/timeslip.html?month=2026-11", headers={"X-App-Token": "owner-code"})
    assert r.status_code == 400 and "เริ่มที่งวด" in r.json()["detail"]
    r = client.get("/api/attendance/forms/timeslip.html?blank=2", headers={"X-App-Token": "owner-code"})
    assert r.status_code == 200 and r.text.count('<div class="slip">') == 4 and "SB-FR" not in r.text


def test_the_slip_is_behind_the_hr_pin(client):
    from app.config import settings
    saved = settings.hr_pin
    object.__setattr__(settings, "hr_pin", "4321")
    try:
        assert client.get("/api/attendance/forms/timeslip.html", headers={"X-App-Token": "u_clerk"}).status_code == 423
        assert client.get("/api/attendance/forms/timeslip", headers={"X-App-Token": "u_clerk"}).status_code == 423
        assert client.get("/api/attendance/forms/timeslip.html", headers={"X-App-Token": "u_clerk", "X-HR-Pin": "4321"}).status_code == 200
        assert client.get("/api/forms", headers={"X-App-Token": "u_clerk"}).status_code == 200        # the list itself has no names
    finally:
        object.__setattr__(settings, "hr_pin", saved)


# --------------------------------------------------------------------------------------------- the page
def test_the_page_pieces():
    page = (ROOT / "static" / "index.html").read_text(encoding="utf-8")
    for needle in ('id="navForms"', '<section id="formsView" hidden>', 'id="fmBody"', 'id="fmError"', '<script src="/static/forms.js"></script>'):
        assert needle in page, needle
    assert page.index("/static/forms.js") < page.index("/static/app.js")
    app_js = (ROOT / "static" / "app.js").read_text(encoding="utf-8")
    assert '"forms"' in app_js and 'forms: "navForms"' in app_js and '$("navForms").addEventListener("click", () => goHash("#forms"))' in app_js
    fleet_js = (ROOT / "static" / "fleet.js").read_text(encoding="utf-8")
    assert 'return openForms(h.slice(6))' in fleet_js and '"forms"' in fleet_js.split("FLEET_VIEWS = ")[1].split("\n")[0]
    js = (ROOT / "static" / "forms.js").read_text(encoding="utf-8")
    assert "/api/attendance/forms/timeslip.html" in js and "/api/forms" in js and "X-HR-Pin" in js
    assert not re.findall("[\U0001F000-\U0001FAFF☀-➿⬀-⯿️]", js)
