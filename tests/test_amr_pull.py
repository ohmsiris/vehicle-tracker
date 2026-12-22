"""The morning AMR robot (app/amr_pull.py, owner 21 Dec 2026): PEA's 15-minute readings fetched from the AMR site once a day -- the
steps a browser takes, the page checked before it is saved, months that are due, retries that never hammer a refused login, one off
switch, and the home page flag."""
from datetime import date, datetime
from urllib.parse import parse_qs

import httpx
import pytest
from fastapi.testclient import TestClient

from app import amr_pull as ap, home as h, main, supabase

CA, CID, METER, POINT = "020019227916", "41234", "23062206", "38202"
USER, PASSWORD = CA, "s3cret-pass"
NOW = datetime(2026, 12, 21, 6, 5)          # Bangkok


# ------------------------------------------------------------------ a stand-in for the AMR site
LOGIN_PAGE = """<html><body><form method="post" action="./Index.aspx" id="frm_main">
<input type="hidden" name="__EVENTTARGET" id="__EVENTTARGET" value="" /><input type="hidden" name="__VIEWSTATE" id="__VIEWSTATE" value="VS1" />
<input type="hidden" name="__VIEWSTATEGENERATOR" value="90059987" /><input type="hidden" name="__EVENTVALIDATION" value="EV1" />
<select name="ddlLanguage" id="ddlLanguage"><option selected="selected" value="th-TH">TH</option><option value="en-US">EN</option></select>
<input name="txtUsername" type="text" id="txtUsername" placeholder="Username" /><input name="txtPassword" type="password" id="txtPassword" />
<button type="button" id="togglePassword"></button><input type="submit" name="btnOK" value="เข้าสู่ระบบ" id="btnOK" />
<input type="submit" name="btnClossImg" value="x" id="btnClossImg" /></form></body></html>"""

MAIN_PAGE = f"""<html><head><title>AMR::Automatic Meter Reading</title><script>
function openUrl(url) {{ document.getElementById('frmMain').src = url + "?CustCode={CA}&Custid={CID}"; }}
</script></head><body><a onclick='javascript:openUrl("selMonthlyProfile.aspx")'>รายเดือน</a><iframe id="frmMain" src="CustDashboard.aspx?CustCode={CA}&Custid={CID}"></iframe></body></html>"""

SEL_PAGE = f"""<html><body><form method="post" action="./selMonthlyProfile.aspx?CustCode={CA}&amp;Custid={CID}" id="form1">
<input type="hidden" name="__VIEWSTATE" value="VS2" /><select name="ddlMeter" id="ddlMeter"><option selected="selected" value="{POINT}">{METER}</option></select>
<input id="rdo15minute" type="radio" name="Summary" value="rdo15minute" checked="checked" /><input id="rdoDay" type="radio" name="Summary" value="rdoDay" />
<select name="ddlMonth"><option value="11">พฤศจิกายน</option><option selected="selected" value="12">ธันวาคม</option></select>
<input type="hidden" name="hdnId" value="{CID}" /><input type="hidden" name="hdnSumMeter" value="0" /><input type="submit" name="btnSubmit" value="ตกลง" /></form></body></html>"""
MP = {"pea_no": METER, "point": POINT, "sum": "0"}


def report_page(month: str, filled_days: int, ca: str = CA, word: str = "กิโลวัตต์ชั่วโมง", upto_slot: int = 96, meter: str = METER) -> str:
    """The site's monthly page: every 15 minutes of the month, the kWh in the RATE A / B / C column (blank for slots to come)."""
    y, m = int(month[:4]), int(month[5:7])
    rows = []
    for d in range(1, ap.expected_slots(month) // 96 + 1):
        for s in range(1, 97):
            hh, mm = divmod(s * 15, 60)
            have = d < filled_days or (d == filled_days and s <= upto_slot)
            cells = ["", "", ""]
            if have:
                cells[1 if s <= 36 or s > 88 else 0] = "1,000.50" if (d, s) == (1, 1) else "100.25"
            tds = "".join(f"<td class='rightdetail'>{c}</td>" for c in cells) + f"<td class='rightdetail'>{'100.25' if have else '0.00'}</td>"
            rows.append(f"<tr><td class='leftcenter'>{d:02d}/{m:02d}/{y} {hh:02d}.{mm:02d}</td>{tds}</tr>")
    return (f'<html><body><span>ประจำเดือน</span> : <span id="txtHeader" class="txtDetail">x {y + 543}</span><table><tr><td><span>บัญชีผู้ใช้ไฟ</span> : </td>'
            f'<td class="alignLeft"> <span id="txtCustCode" class="txtDetail">{ca}</span></td></tr><tr><td><span>หมายเลขมิเตอร์</span> : </td>'
            f'<td class="alignLeft"> <span id="txtMeterNo" class="txtDetail">{meter}</span></td></tr></table>รายงานข้อมูล{word}รายเดือน'
            f"<table>{''.join(rows)}</table></body></html>")


class Site:
    """Signs in with USER / PASSWORD, ends the session on any request it does not expect (as the real site does), counts requests."""

    def __init__(self, pages: dict, password: str = PASSWORD):
        self.pages, self.password = pages, password          # pages = {month: html}
        self.session = False
        self.log: list[str] = []
        self.paths = {}

    def handler(self, req: httpx.Request) -> httpx.Response:
        page = req.url.path.rsplit("/", 1)[-1]
        self.log.append(f"{req.method} {page}")
        to = lambda p: httpx.Response(302, headers={"location": f"/AMRWEB/{p}"})        # noqa: E731
        if page == "Index.aspx" and req.method == "GET":
            return httpx.Response(200, text=LOGIN_PAGE)
        if page == "Index.aspx":
            body = {k: v[0] for k, v in parse_qs(req.content.decode(), keep_blank_values=True).items()}
            assert body["__VIEWSTATE"] == "VS1" and body["__EVENTVALIDATION"] == "EV1" and body["btnOK"] == "เข้าสู่ระบบ" and "btnClossImg" not in body
            self.session = body["txtUsername"] == USER and body["txtPassword"] == self.password
            return to("MainCust.aspx") if self.session else httpx.Response(200, text=LOGIN_PAGE)
        if page == "Logout.aspx":
            self.session = False
            return to("Index.aspx")
        if not self.session:
            return to("Index.aspx")
        if page == "MainCust.aspx":
            return httpx.Response(200, text=MAIN_PAGE)
        asked = req.url.raw_path.decode().split("/AMRWEB/", 1)[-1]
        if asked == f"selMonthlyProfile.aspx?CustCode={CA}&Custid={CID}":
            return httpx.Response(200, text=SEL_PAGE)
        month = {ap.report_path(CA, CID, MP, m): m for m in self.pages}.get(asked)
        if month and req.headers.get("referer") == ap.BASE + "MainCust.aspx":
            return httpx.Response(200, text=self.pages[month])
        self.session = False                                                           # anything else: the site signs you out
        return to("Index.aspx")


class Db:
    """elec_settings, the month counts, and what was saved."""

    def __init__(self, have=None, settings=None):
        self.have = have or {}
        self.settings = dict(settings or {})
        self.saved: list[dict] = []

    def select(self, table, params=None):
        if table == "elec_settings":
            return [{"key": k, "value": v} for k, v in self.settings.items()]
        if table == "elec_amr_readings":
            return [{"branch": "สระบุรี"}]
        raise AssertionError(table)

    def insert(self, table, rows, on_conflict=None, **kw):
        if table == "elec_settings":
            assert on_conflict == "key"
            for r in rows:
                self.settings[r["key"]] = r["value"]
        elif table == "elec_amr_readings":
            assert on_conflict == "ca_no,slot_start"
            self.saved += rows
        else:
            raise AssertionError(table)
        return rows

    def rpc(self, fn, args):
        assert fn == "amr_month_slots" and args == {"p_from": "2026-01-01"}
        return [{"ca": ca, "month": m, "slots": n} for ca, ms in self.have.items() for m, n in ms.items()]


FULL_2026 = {m: ap.expected_slots(m) for m in ap._months("2026-01", "2026-11")}


@pytest.fixture
def db(monkeypatch):
    d = Db(have={CA: dict(FULL_2026)})
    for name in ("select", "insert", "rpc"):
        monkeypatch.setattr(supabase, name, getattr(d, name))
    monkeypatch.setattr(ap, "_probe", {"ok": True})
    monkeypatch.setattr(ap, "logins", lambda env=None: [(1, USER, PASSWORD)])
    return d


def go(site, db, now=NOW, **kw):
    return ap.run(now, db.settings.get("amr_pull_last"), transport=httpx.MockTransport(site.handler), pause=lambda s: None, **kw)


# ------------------------------------------------------------------ the pages (pure)
def test_the_login_form_is_posted_as_a_browser_would():
    data = ap.login_post(LOGIN_PAGE, "u", "p")
    assert data == {"__EVENTTARGET": "", "__VIEWSTATE": "VS1", "__VIEWSTATEGENERATOR": "90059987", "__EVENTVALIDATION": "EV1",
                    "ddlLanguage": "th-TH", "txtUsername": "u", "txtPassword": "p", "btnOK": "เข้าสู่ระบบ"}
    with pytest.raises(ap.PullError):
        ap.login_post("<html>ปิดปรับปรุง</html>", "u", "p")


def test_the_ca_and_customer_id_come_from_the_main_page():
    assert ap.customer(MAIN_PAGE) == (CA, CID)
    with pytest.raises(ap.PullError):
        ap.customer("<html></html>")


def test_the_report_address_is_the_one_the_sites_own_page_builds():
    assert ap.meter_choice(SEL_PAGE) == MP
    assert ap.report_path(CA, "32441", MP, "2026-11") == (
        "showMonthlyProfile.aspx?Custid=32441&CustCode=020019227916&PeaNo=23062206&MeterPoint=38202&SumMeter=0&RepDate=01/11/2569"
        "&GrphType=Line&DataType=2&RepType=kWh&RateType=&SumType=0&SubSys=0&RoundType=0")           # the owner's own address, 21 Dec 2026
    assert "RepDate=01/01/2570" in ap.report_path(CA, CID, MP, "2027-01")
    with pytest.raises(ap.PullError):
        ap.meter_choice("<html><select name='ddlMeter'></select></html>")


def test_a_report_page_gives_the_same_rows_as_a_hand_export():
    rep = ap.parse_page(report_page("2026-12", 2, upto_slot=3), CA, "2026-12")
    assert (rep["month"], rep["ca_no"], rep["meter_no"], rep["cells"]) == ("2026-12", CA, METER, 31 * 96)
    assert len(rep["rows"]) == 96 + 3                              # slots still to come are left out
    assert rep["rows"][0] == {"slot_start": "2026-12-01 00:00:00+07", "tou": "B", "kwh": 1000.5}      # "1,000.50", ends 00.15
    assert rep["rows"][36] == {"slot_start": "2026-12-01 09:00:00+07", "tou": "A", "kwh": 100.25}
    assert rep["rows"][95]["slot_start"] == "2026-12-01 23:45:00+07"                                    # the row "01/12 24.00"
    assert rep["rows"][-1]["slot_start"] == "2026-12-02 00:30:00+07"
    # the hand export's markup (&nbsp; before the date, plain cells) reads the same
    old = "<td class='detail'>หมายเลขมิเตอร์ : </td><td>23062206&nbsp;</td>กิโลวัตต์ชั่วโมง 020019227916 " \
          "<tr><td class='leftcenter'>&nbsp;05/01/2026 09.15</td><td class='rightdetail'>80</td><td class='rightdetail'></td><td class='rightdetail'></td><td class='rightdetail'>80</td></tr>"
    assert ap.parse_page(old, CA, "2026-01")["rows"] == [{"slot_start": "2026-01-05 09:00:00+07", "tou": "A", "kwh": 80.0}]
    assert ap.parse_page(old, CA, "2026-01")["meter_no"] == METER


def test_a_page_that_is_not_that_meters_month_is_never_read():
    with pytest.raises(ap.PullError) as e:
        ap.parse_page(report_page("2026-11", 31), CA, "2026-12")                    # another month came back
    assert e.value.kind == "month"
    with pytest.raises(ap.PullError) as e:
        ap.parse_page(report_page("2026-12", 5, ca="020019229615"), CA, "2026-12")  # another meter's page
    assert e.value.kind == "month"
    with pytest.raises(ap.PullError) as e:
        ap.parse_page(report_page("2026-12", 5, word="กิโลวาร์"), CA, "2026-12")       # not the kWh report
    assert e.value.kind == "site"
    with pytest.raises(ap.PullError) as e:
        ap.parse_page(LOGIN_PAGE + "กิโลวัตต์ชั่วโมง" + CA, CA, "2026-12")              # no rows at all
    assert e.value.kind == "site"


# ------------------------------------------------------------------ which months (pure)
def test_the_current_month_every_day_and_the_month_before_on_the_first_days():
    assert ap.months_due(date(2026, 12, 21), FULL_2026, {}) == ["2026-12"]
    assert ap.months_due(date(2027, 1, 2), FULL_2026 | {"2026-12": 31 * 96}, {}) == ["2026-12", "2027-01"]
    assert ap.months_due(date(2027, 1, 4), FULL_2026 | {"2026-12": 31 * 96}, {}) == ["2027-01"]


def test_a_month_that_is_not_complete_is_read_once_and_then_listed_as_a_gap():
    have = FULL_2026 | {"2026-03": 0, "2026-08": 2000}
    del have["2026-03"]
    assert ap.months_due(date(2026, 12, 21), have, {}) == ["2026-03", "2026-08", "2026-12"]
    assert ap.months_due(date(2026, 12, 21), have, {"2026-03": 0, "2026-08": 2000}) == ["2026-12"]      # asked already: the site has no more
    assert ap.months_due(date(2026, 12, 21), {}, {})[0] == "2026-01"                                    # nothing before FLOOR
    # the month before, still short on the 2nd, is asked again even if it was a gap yesterday
    assert ap.months_due(date(2026, 12, 2), FULL_2026 | {"2026-11": 2800}, {"2026-11": 2800}) == ["2026-11", "2026-12"]


def test_logins_are_the_filled_pairs_of_railway_variables():
    env = {"AMR_USER_1": " 0200 ", "AMR_PASS_1": "a", "AMR_USER_2": "x", "AMR_PASS_2": "", "AMR_USER_3": "y", "AMR_PASS_3": "c"}
    assert ap.logins(env) == [(1, "0200", "a"), (3, "y", "c")]
    assert ap.logins({}) == []


# ------------------------------------------------------------------ a run
def test_a_morning_run_signs_in_reads_the_month_saves_it_and_signs_out(db):
    site = Site({"2026-12": report_page("2026-12", 21, upto_slot=20)})
    out = go(site, db)
    assert site.log == ["GET Index.aspx", "POST Index.aspx", "GET MainCust.aspx", "GET selMonthlyProfile.aspx", "GET showMonthlyProfile.aspx",
                        "GET Logout.aspx", "GET Index.aspx"]
    assert out["ok"] and out["day"] == "2026-12-21" and out["tries"] == 1
    assert out["meters"] == [{"n": 1, "ca": CA, "branch": "สระบุรี", "ok": True, "through": "2026-12-21 04:45:00+07",
                              "months": [{"month": "2026-12", "slots": 20 * 96 + 20, "expected": 31 * 96}]}]
    assert len(db.saved) == 20 * 96 + 20
    assert db.saved[0] == {"slot_start": "2026-12-01 00:00:00+07", "tou": "B", "kwh": 1000.5, "branch": "สระบุรี", "ca_no": CA,
                           "meter_no": METER, "multiplier": 1}
    assert PASSWORD not in str(out) and PASSWORD not in str(db.settings)


def test_missing_months_are_filled_and_a_month_the_site_lacks_becomes_a_gap(db):
    db.have[CA] = {m: n for m, n in FULL_2026.items() if m not in ("2026-04", "2026-05")}
    site = Site({"2026-04": report_page("2026-04", 31), "2026-05": report_page("2026-05", 20), "2026-12": report_page("2026-12", 21)})
    out = go(site, db)
    assert [(m["month"], m["slots"]) for m in out["meters"][0]["months"]] == [("2026-04", 30 * 96), ("2026-05", 20 * 96), ("2026-12", 21 * 96)]
    assert db.settings["amr_pull_gaps"] == {CA: {"2026-05": 20 * 96}}
    assert ap.gap_list(db.settings["amr_pull_gaps"]) == [{"ca": CA, "month": "2026-05", "slots": 1920, "missing": 31 * 96 - 1920}]
    assert site.log.count("GET selMonthlyProfile.aspx") == 1                        # the selection page once, then each month


def test_a_refused_login_saves_nothing_and_is_not_tried_again_that_day(db):
    site = Site({"2026-12": report_page("2026-12", 21)}, password="changed")
    out = go(site, db)
    m = out["meters"][0]
    assert not out["ok"] and (m["ok"], m["kind"], m["error"], m["detail"]) == (False, "login", ap.ERR["login"], "index.aspx") and db.saved == []
    assert site.log == ["GET Index.aspx", "POST Index.aspx"]
    db.settings["amr_pull_last"] = out
    assert not ap.due(datetime(2026, 12, 21, 9, 0), out)                            # never hammers a wrong password
    again = go(site, db, now=datetime(2026, 12, 21, 9, 0))
    assert again["meters"] == out["meters"] and site.log == ["GET Index.aspx", "POST Index.aspx"]
    site.password = PASSWORD                                                        # the owner fixed it and pressed ดึงตอนนี้
    assert go(site, db, now=datetime(2026, 12, 21, 9, 5), everything=True)["ok"]


def test_a_wrong_page_saves_nothing_of_that_month_and_the_run_is_tried_again_in_an_hour(db):
    site = Site({"2026-12": report_page("2026-12", 21, meter="99999999")})          # the site answers with another meter's page
    assert go(site, db)["meters"][0]["kind"] == "month" and db.saved == []
    site = Site({"2026-12": report_page("2026-11", 30)})                            # the site answers with another month
    out = go(site, db)
    m = out["meters"][0]
    assert (m["ok"], m["kind"]) == (False, "month") and db.saved == [] and site.log[-2] == "GET Logout.aspx"
    assert not ap.due(datetime(2026, 12, 21, 6, 30), out) and ap.due(datetime(2026, 12, 21, 7, 5), out)
    site.pages["2026-12"] = report_page("2026-12", 21)
    db.settings["amr_pull_last"] = out
    again = go(site, db, now=datetime(2026, 12, 21, 7, 5))
    assert again["ok"] and again["tries"] == 2 and len(db.saved) == 21 * 96


def test_a_site_that_cannot_be_reached_is_a_failed_meter_not_a_crash(db):
    def down(req):
        raise httpx.ConnectTimeout("no route")
    out = ap.run(NOW, None, transport=httpx.MockTransport(down), pause=lambda s: None)
    assert (out["ok"], out["meters"][0]["kind"], out["meters"][0]["error"]) == (False, "net", ap.ERR["net"])
    assert ap.reach(httpx.MockTransport(down), NOW) == {"at": "2026-12-21T06:05", "ok": False, "error": "ConnectTimeout: no route"}
    assert ap.reach(httpx.MockTransport(Site({}).handler), NOW) == {"at": "2026-12-21T06:05", "ok": True, "status": 200}


# ------------------------------------------------------------------ once a day
def test_due_from_six_once_a_day_with_at_most_four_runs():
    ok = {"day": "2026-12-21", "at": "2026-12-21T06:05", "ok": True, "tries": 1, "meters": [{"n": 1, "ok": True}]}
    bad = ok | {"ok": False, "meters": [{"n": 1, "ok": False, "kind": "net"}]}
    assert not ap.due(datetime(2026, 12, 21, 5, 59), None) and ap.due(datetime(2026, 12, 21, 6, 0), None)
    assert not ap.due(datetime(2026, 12, 21, 12, 0), ok) and ap.due(datetime(2026, 12, 22, 6, 0), ok)
    assert not ap.due(datetime(2026, 12, 21, 7, 4), bad) and ap.due(datetime(2026, 12, 21, 7, 5), bad)
    assert not ap.due(datetime(2026, 12, 21, 12, 0), bad | {"tries": 4})
    assert ap.due(datetime(2026, 12, 21, 7, 5), bad | {"meters": [], "failed": "KeyError"})


def test_the_job_respects_the_switch_and_only_checks_reach_without_logins(db, monkeypatch):
    started, probes = [], []
    monkeypatch.setattr(ap, "start", lambda everything=False: started.append(1) or True)
    monkeypatch.setattr(ap, "reach", lambda transport=None, now=None: probes.append(1) or {"at": "2026-12-21T06:05", "ok": True, "status": 200})
    fresh = lambda: monkeypatch.setattr(ap, "_checked", {"at": 0.0})                # noqa: E731
    fresh()
    assert not ap.job(datetime(2026, 12, 21, 5, 0)) and ap.job(NOW) and started == [1]
    assert not ap.job(NOW) and started == [1]                                       # the settings are looked at every 5 minutes at most
    fresh()
    db.settings["amr_pull_on"] = False
    assert not ap.job(NOW) and started == [1]
    db.settings["amr_pull_on"] = True
    monkeypatch.setattr(ap, "logins", lambda env=None: [])
    fresh()
    assert not ap.job(NOW) and probes == [1] and db.settings["amr_pull_reach"]["ok"] is True
    fresh()
    assert not ap.job(NOW) and probes == [1]                                        # once a day


# ------------------------------------------------------------------ the home page flag (pure)
def test_the_home_page_flags_a_failed_meter_a_missing_run_and_gaps():
    base = {"ready": True, "on": True, "logins": 3, "run_hour": 6, "gaps": []}
    ok = {"day": "2026-12-21", "ok": True, "meters": [{"n": 1, "ca": CA, "ok": True}]}
    morning = datetime(2026, 12, 21, 7, 42)
    assert h.todo_amr_pull(base | {"last": ok}, morning) == []
    assert h.todo_amr_pull({"ready": False}, morning) == [] and h.todo_amr_pull(base | {"on": False}, morning) == []
    assert h.todo_amr_pull(base | {"logins": 0, "last": None}, morning) == []
    bad = ok | {"ok": False, "meters": [{"n": 1, "ca": CA, "ok": True}, {"n": 2, "ca": None, "ok": False, "kind": "login", "error": ap.ERR["login"]}]}
    (i,) = h.todo_amr_pull(base | {"last": bad}, morning)
    assert (i["key"], i["level"], i["title"], i["link"]) == ("amr_pull", "warn", "ดึงมิเตอร์ไฟ AMR ไม่สำเร็จ 1 มิเตอร์", "#settings/amr")
    assert i["detail"] == f"รหัสชุดที่ 2: {ap.ERR['login']}"
    (i,) = h.todo_amr_pull(base | {"last": ok | {"day": "2026-12-20"}}, morning)
    assert i["title"] == "วันนี้ยังไม่ได้ดึงมิเตอร์ไฟ AMR" and i["detail"] == "ดึงล่าสุด 20/12/2026"
    assert h.todo_amr_pull(base | {"last": ok | {"day": "2026-12-20"}}, datetime(2026, 12, 21, 6, 30)) == []      # still its hour
    (i,) = h.todo_amr_pull(base | {"last": ok, "gaps": [{"ca": CA, "month": "2026-05", "slots": 1920, "missing": 1056}]}, morning)
    assert i["title"] == "มิเตอร์ไฟ AMR ข้อมูลไม่ครบ 1 เดือน" and i["detail"].startswith("916 05/2026 ขาด 1,056 ช่วง")


# ------------------------------------------------------------------ the owner's switch
def test_only_the_owner_sees_and_sets_the_switch(db, monkeypatch):
    object.__setattr__(main.settings, "app_token", "owner-token")           # restored by conftest
    c = TestClient(main.app)
    assert c.get("/api/electricity/amr-pull", headers={"x-app-token": "nope"}).status_code == 403
    r = c.get("/api/electricity/amr-pull", headers={"x-app-token": "owner-token"}).json()
    assert (r["ready"], r["on"], r["logins"], r["run_hour"], r["last"], r["gaps"]) == (True, True, 1, 6, None, [])
    assert PASSWORD not in str(r) and USER not in str(r)
    r = c.put("/api/electricity/amr-pull", json={"on": False}, headers={"x-app-token": "owner-token"}).json()
    assert r["on"] is False and db.settings["amr_pull_on"] is False
    assert c.put("/api/electricity/amr-pull", json={"on": "no"}, headers={"x-app-token": "owner-token"}).status_code == 400
