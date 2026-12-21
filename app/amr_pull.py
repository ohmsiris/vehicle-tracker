"""
The morning AMR robot: PEA's 15-minute meter readings are fetched by IceBox itself (owner, 21 Dec 2026; schema_v131.sql).

PEA has no API for its AMR system (https://www.amr.pea.co.th/AMRWEB/), only the web pages the owner used to export by hand. Once a
day from RUN_HOUR (Bangkok) this signs in with each meter's own login, opens the same monthly kWh report (โหลดโปรไฟล์ › รายเดือน,
ราย 15 นาที) and saves it through app/amr.py -- the table the hand exports went to (elec_amr_readings, replaced slot by slot), so
every page reads it as before. A hand export can still be attached at any time.

  * Logins: Railway variables AMR_USER_1 / AMR_PASS_1, AMR_USER_2 / AMR_PASS_2, ... (one pair per meter; never in the code, the
    database or a log). The meter's CA is read from the site after signing in, its branch from its bills.
  * Months read: the current month every day; the month before on the first PREV_DAYS days of a month; and any month from FLOOR on
    that is not complete in the database -- once. A month the site itself has holes in is not asked again: it is listed as a gap
    (settings card and the home page) for the owner to look at, never explained away.
  * What comes back is checked before it is saved: the page must be the kWh report of that CA and every row must be in the month
    asked for. Otherwise nothing of that month is saved.
  * The site ends the session on any request it does not expect, so the steps are exactly a browser's: login form -> main page ->
    report page, one meter at a time, a pause between requests, then ออกจากระบบ.
  * Failures: a run that failed is tried again an hour later, MAX_TRIES times a day. A meter whose LOGIN was refused is not tried
    again that day (so a wrong password never locks the account); ดึงตอนนี้ on the settings card tries everything.
  * One off switch (elec_settings.amr_pull_on, missing = on). Nothing is ever sent anywhere and nothing alerts at night: a failed
    run is on the home page in the morning.
  * With no login set yet, the job only checks once a day that the server can reach the site (amr_pull_reach).
"""
import calendar
import logging
import os
import re
import threading
import time
from datetime import date, datetime, timedelta, timezone
from html.parser import HTMLParser
from typing import Callable, Optional
from zoneinfo import ZoneInfo

import httpx

from app import amr, supabase

logger = logging.getLogger("icebox.amr_pull")

BANGKOK = ZoneInfo("Asia/Bangkok")
BASE = "https://www.amr.pea.co.th/AMRWEB/"
RUN_HOUR = 6                  # once a day, from 06:00 Bangkok
PREV_DAYS = 3                 # the month before is read again on the 1st-3rd (its last slots arrive after midnight)
FLOOR = "2026-01"             # no month before this is fetched by itself (the owner chose 2026 only, 21 Dec 2026)
MAX_TRIES = 4                 # runs a day when one fails (an hour apart)
PAUSE = 1.5                   # seconds between requests to the site
MAX_LOGINS = 9
NEEDS_V131 = "ต้องรัน schema_v131.sql ใน Supabase ก่อน"
AGENT = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36"

ERR = {"login": "เข้าสู่ระบบ AMR ไม่ได้ — ตรวจชื่อผู้ใช้และรหัสผ่านใน Railway",
       "net": "ต่อเว็บ AMR ของ กฟภ. ไม่ได้",
       "site": "หน้าเว็บ AMR ไม่เหมือนเดิม อ่านรายงานไม่ได้",
       "month": "รายงานที่ได้ไม่ตรงกับมิเตอร์หรือเดือนที่ขอ — ไม่ได้บันทึก",
       "branch": "ไม่รู้ว่ามิเตอร์นี้เป็นของสาขาไหน (ยังไม่มีบิลค่าไฟของ CA นี้)",
       "save": "บันทึกลงฐานข้อมูลไม่ได้"}


class PullError(Exception):
    def __init__(self, kind: str, detail: str = ""):
        super().__init__(f"{kind}: {detail}" if detail else kind)
        self.kind, self.detail = kind, detail


def now_bkk() -> datetime:
    return datetime.now(BANGKOK).replace(tzinfo=None)


# ------------------------------------------------------------------ logins (Railway variables; never stored or logged)
def logins(env: Optional[dict] = None) -> list[tuple[int, str, str]]:
    """[(n, user, password)] for every AMR_USER_n / AMR_PASS_n pair that is filled in."""
    env = os.environ if env is None else env
    out = []
    for n in range(1, MAX_LOGINS + 1):
        user, password = (env.get(f"AMR_USER_{n}") or "").strip(), env.get(f"AMR_PASS_{n}") or ""
        if user and password:
            out.append((n, user, password))
    return out


# ------------------------------------------------------------------ reading the site's pages (pure)
class _Form(HTMLParser):
    """What a browser would post for a page's form: hidden / text inputs, the ticked radios, the chosen options."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.fields: dict[str, str] = {}
        self.submits: dict[str, str] = {}
        self.texts: dict[str, str] = {}          # the chosen option's label, per select
        self._select: Optional[str] = None
        self._has = False
        self._label = False

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "input":
            name, kind = a.get("name"), (a.get("type") or "text").lower()
            if not name:
                return
            if kind in ("submit", "button", "image"):
                self.submits[name] = a.get("value") or ""
            elif kind in ("radio", "checkbox"):
                if "checked" in a:
                    self.fields[name] = a.get("value") or "on"
            else:
                self.fields[name] = a.get("value") or ""
        elif tag == "select":
            self._select, self._has = a.get("name"), False
        elif tag == "option" and self._select:
            self._label = "selected" in a or not self._has
            if self._label:
                self.fields[self._select] = a.get("value") or ""
                self.texts[self._select] = ""
                self._has = True

    def handle_data(self, data):
        if self._label and self._select:
            self.texts[self._select] += data

    def handle_endtag(self, tag):
        if tag in ("option", "select"):
            self._label = False
        if tag == "select":
            self._select = None


def form(html: str) -> tuple[dict, dict]:
    """(fields, submit buttons) of a page."""
    p = _Form()
    p.feed(html)
    return p.fields, p.submits


def login_post(html: str, user: str, password: str) -> dict:
    """The login page's form, filled in."""
    fields, submits = form(html)
    if "txtUsername" not in fields or "__VIEWSTATE" not in fields:
        raise PullError("site", "no login form")
    return fields | {"txtUsername": user, "txtPassword": password, "btnOK": submits.get("btnOK") or "เข้าสู่ระบบ"}


def customer(main_html: str) -> tuple[str, str]:
    """(CA, the site's own customer id) from the page after signing in: its menu links carry both."""
    code, cid = re.search(r"CustCode=(\d+)", main_html), re.search(r"Custid=(\d+)", main_html)
    if not code or not cid:
        raise PullError("site", "no customer id on the main page")
    return code.group(1), cid.group(1)


ROW = re.compile(r"<td[^>]*>(?:&nbsp;|\s|\xa0)*(\d\d)/(\d\d)/(\d{4}) (\d\d)\.(\d\d)\s*</td>(.*?)</tr>", re.S)
CELL = re.compile(r"<td[^>]*class=['\"]rightdetail['\"][^>]*>([^<]*)</td>")
METER = re.compile(r"หมายเลขมิเตอร์(?:</?\w[^>]*>|&nbsp;|[\s:])*(\d+)")


def parse_page(html: str, ca: str, month: str) -> dict:
    """The monthly kWh report page of one CA -> the same shape as amr.parse(). Raises unless it is that CA's kWh report and every
    row is in `month` ('YYYY-MM'): a page that is anything else is never saved. Slots still to come (no kWh yet) are left out."""
    if "กิโลวัตต์ชั่วโมง" not in html:
        raise PullError("site", "not the kWh report")
    if ca not in html:
        raise PullError("month", "another CA")
    rows, cells = [], 0
    for d, mo, y, hh, mm, rest in ROW.findall(html):
        cells += 1
        start = datetime(int(y), int(mo), int(d)) + timedelta(hours=int(hh), minutes=int(mm)) - timedelta(minutes=15)
        if start.strftime("%Y-%m") != month:
            raise PullError("month", f"row {d}/{mo}/{y} {hh}.{mm}")
        for i, v in enumerate(CELL.findall(rest)[:3]):
            if v.strip():
                rows.append({"slot_start": start.strftime("%Y-%m-%d %H:%M:00+07"), "tou": "ABC"[i], "kwh": float(v.replace(",", ""))})
                break
    if not cells:
        raise PullError("site", "no 15-minute rows")
    m = METER.search(html)
    return {"month": month, "ca_no": ca, "meter_no": m.group(1) if m else None, "rows": rows, "cells": cells}


# ------------------------------------------------------------------ which months to read (pure)
def expected_slots(month: str) -> int:
    y, m = int(month[:4]), int(month[5:7])
    return calendar.monthrange(y, m)[1] * 96


def _months(first: str, last: str) -> list[str]:
    out, (y, m) = [], (int(first[:4]), int(first[5:7]))
    while f"{y}-{m:02d}" <= last:
        out.append(f"{y}-{m:02d}")
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    return out


def months_due(today: date, have: dict, gaps: dict, floor: str = FLOOR) -> list[str]:
    """Oldest first. have = {month: slots in the database}; gaps = {month: slots} of months already asked for that the site
    itself did not have in full. The current month always; the month before on the first PREV_DAYS days; any older month from
    `floor` on that is not complete and was not asked for yet."""
    cur = today.strftime("%Y-%m")
    prev = (today.replace(day=1) - timedelta(days=1)).strftime("%Y-%m")
    out = []
    for m in _months(floor, cur):
        if m == cur:
            out.append(m)
        elif (have.get(m) or 0) < expected_slots(m):
            if m not in (gaps or {}) or (m == prev and today.day <= PREV_DAYS):
                out.append(m)
        elif m == prev and today.day <= PREV_DAYS:
            out.append(m)
    return out


# ------------------------------------------------------------------ the site, one meter (network)
def meter_choice(sel_html: str) -> dict:
    """The meter on the report's selection page (one login has one meter): its number, and the site's own ids for it."""
    p = _Form()
    p.feed(sel_html)
    point, pea_no = p.fields.get("ddlMeter") or "", (p.texts.get("ddlMeter") or "").strip()
    if not point.isdigit() or not pea_no.isdigit():
        raise PullError("site", "no meter on the selection page")
    return {"pea_no": pea_no, "point": point, "sum": p.fields.get("hdnSumMeter") or "0"}


def report_path(code: str, cid: str, meter: dict, month: str) -> str:
    """The monthly report's address exactly as the site's own page builds it for โหลดโปรไฟล์ › รายเดือน with ราย 15 นาที, ตามเดือนปกติ,
    กิโลวัตต์ชั่วโมง (kWh), ทั้งคู่ (seen 21 Dec 2026). RepDate is the 1st of the month in พ.ศ."""
    y, m = int(month[:4]), int(month[5:7])
    return (f"showMonthlyProfile.aspx?Custid={cid}&CustCode={code}&PeaNo={meter['pea_no']}&MeterPoint={meter['point']}"
            f"&SumMeter={meter['sum']}&RepDate=01/{m:02d}/{y + 543}&GrphType=Line&DataType=2&RepType=kWh&RateType=&SumType=0&SubSys=0&RoundType=0")


def _get(client: httpx.Client, path: str, pause: Callable[[float], None]) -> httpx.Response:
    pause(PAUSE)
    try:
        r = client.get(path, headers={} if path == "Index.aspx" else {"Referer": BASE + "MainCust.aspx"})
    except httpx.HTTPError as exc:
        raise PullError("net", type(exc).__name__)
    if r.status_code != 200:
        raise PullError("net" if r.status_code >= 500 else "site", f"HTTP {r.status_code}")
    return r


def _page(r: httpx.Response) -> str:
    return r.url.path.rsplit("/", 1)[-1].lower()


def new_client(transport: Optional[httpx.BaseTransport] = None) -> httpx.Client:
    return httpx.Client(base_url=BASE, follow_redirects=True, timeout=httpx.Timeout(90.0, connect=20.0), transport=transport,
                        headers={"User-Agent": AGENT, "Accept-Language": "th-TH,th;q=0.9"})


def sign_in(client: httpx.Client, user: str, password: str, pause: Callable[[float], None]) -> tuple[str, str]:
    """-> (CA, customer id). Raises PullError('login') when the site shows the login page again."""
    first = _get(client, "Index.aspx", pause)
    data = login_post(first.text, user, password)
    pause(PAUSE)
    try:
        r = client.post("Index.aspx", data=data)
    except httpx.HTTPError as exc:
        raise PullError("net", type(exc).__name__)
    if r.status_code != 200:
        raise PullError("net" if r.status_code >= 500 else "site", f"HTTP {r.status_code}")
    if _page(r) != "maincust.aspx" and "MainCust.aspx" in r.text:      # sent on by a script instead of a redirect
        r = _get(client, "MainCust.aspx", pause)
    if _page(r) != "maincust.aspx":
        raise PullError("login" if _page(r) in ("index.aspx", "") else "site", _page(r))
    return customer(r.text)


def sign_out(client: httpx.Client) -> None:
    try:
        client.get("Logout.aspx")
    except httpx.HTTPError:
        pass


def month_counts(since: str = FLOOR) -> dict:
    """{ca: {month: slots}} in the database from `since` on."""
    out: dict = {}
    for r in supabase.rpc("amr_month_slots", {"p_from": f"{since}-01"}) or []:
        out.setdefault(r["ca"], {})[r["month"]] = r["slots"]
    return out


def branch_of(ca: str) -> str:
    rows = supabase.select("elec_amr_readings", {"select": "branch", "ca_no": f"eq.{ca}", "limit": "1"}) \
        or supabase.select("elec_bills", {"select": "branch", "ca_no": f"eq.{ca}", "limit": "1"})
    if not rows or not rows[0].get("branch"):
        raise PullError("branch")
    return rows[0]["branch"]


def pull_meter(n: int, user: str, password: str, today: date, have: dict, gaps: dict, *,
               transport: Optional[httpx.BaseTransport] = None, pause: Callable[[float], None] = time.sleep) -> dict:
    """One login: sign in, read every month that is due, save, sign out. Never raises; never puts the login in what it returns.
    have / gaps = {ca: {month: slots}} (gaps is updated in place)."""
    out = {"n": n, "ca": None, "branch": None, "ok": False, "months": [], "through": None}
    client = new_client(transport)
    signed_in = False
    try:
        code, cid = sign_in(client, user, password, pause)
        signed_in = True
        out["ca"] = code
        out["branch"] = branch = branch_of(code)
        mine = gaps.setdefault(code, {})
        cur = today.strftime("%Y-%m")
        meter = None
        for month in months_due(today, have.get(code) or {}, mine):
            if meter is None:
                meter = meter_choice(_get(client, f"selMonthlyProfile.aspx?CustCode={code}&Custid={cid}", pause).text)
            page = _get(client, report_path(code, cid, meter, month), pause)
            if _page(page) != "showmonthlyprofile.aspx":
                raise PullError("site", _page(page))
            rep = parse_page(page.text, code, month)
            if rep["meter_no"] != meter["pea_no"]:
                raise PullError("month", "another meter")
            try:
                amr.save(rep, branch)
            except supabase.SupabaseError:
                raise PullError("save")
            slots = len(rep["rows"])
            out["months"].append({"month": month, "slots": slots, "expected": expected_slots(month)})
            if rep["rows"]:
                out["through"] = max(out["through"] or "", rep["rows"][-1]["slot_start"])
            if month != cur:
                if slots < expected_slots(month):
                    mine[month] = slots
                else:
                    mine.pop(month, None)
        out["ok"] = True
    except PullError as exc:
        out["kind"], out["error"], out["detail"] = exc.kind, ERR.get(exc.kind, exc.kind), exc.detail[:120]
        logger.warning("amr_pull: login %d (%s) failed: %s", n, out["ca"] or "-", exc)
    except Exception as exc:                                       # noqa: BLE001 -- one meter never stops the others
        out["kind"], out["error"] = "site", ERR["site"]
        logger.exception("amr_pull: login %d failed: %s", n, type(exc).__name__)
    finally:
        if signed_in:
            sign_out(client)
        client.close()
    return out


# ------------------------------------------------------------------ settings (elec_settings: key / value)
_probe = {"ok": False}


def ready() -> bool:
    if _probe["ok"]:
        return True
    try:
        supabase.select("elec_settings", {"select": "key", "limit": "1"})
        _probe["ok"] = True
    except supabase.SupabaseError:
        return False
    return True


def _settings() -> dict:
    return {r["key"]: r.get("value") for r in supabase.select("elec_settings", {"select": "key,value"})}


def _put(key: str, value) -> None:
    supabase.insert("elec_settings", [{"key": key, "value": value, "updated_at": datetime.now(timezone.utc).isoformat()}],
                    on_conflict="key")


def gap_list(gaps: dict) -> list[dict]:
    """[{ca, month, slots, missing}] oldest first: the months the site itself did not have in full."""
    return sorted(({"ca": ca, "month": m, "slots": n, "missing": expected_slots(m) - n}
                   for ca, ms in (gaps or {}).items() for m, n in (ms or {}).items() if n < expected_slots(m)),
                  key=lambda g: (g["month"], g["ca"]))


def view() -> dict:
    """GET /api/electricity/amr-pull: the switch, how many logins are set, the last run, gaps (owner only)."""
    if not ready():
        return {"ready": False, "message": NEEDS_V131}
    s = _settings()
    return {"ready": True, "on": s.get("amr_pull_on") is not False, "logins": len(logins()), "run_hour": RUN_HOUR,
            "last": s.get("amr_pull_last"), "gaps": gap_list(s.get("amr_pull_gaps")), "reach": s.get("amr_pull_reach"),
            "running": _lock.locked()}


def set_on(on: bool) -> dict:
    """PUT /api/electricity/amr-pull {"on": bool}: the one off switch."""
    if not ready():
        raise supabase.SupabaseError(NEEDS_V131)
    _put("amr_pull_on", bool(on))
    return view()


def home_data() -> dict:
    """For the home page: is a run missing or failed this morning (app/home.py todo_amr_pull)."""
    if not ready():
        return {"ready": False}
    s = _settings()
    return {"ready": True, "on": s.get("amr_pull_on") is not False, "logins": len(logins()), "run_hour": RUN_HOUR,
            "last": s.get("amr_pull_last"), "gaps": gap_list(s.get("amr_pull_gaps"))}


# ------------------------------------------------------------------ the run
def run(now: Optional[datetime] = None, last: Optional[dict] = None, *, everything: bool = False,
        transport: Optional[httpx.BaseTransport] = None, pause: Callable[[float], None] = time.sleep) -> dict:
    """One pull of every login. `last` = today's earlier run: its meters that were read, or whose login was refused, are kept as
    they are unless `everything` (the owner's ดึงตอนนี้). Returns what is stored as amr_pull_last."""
    now = now or now_bkk()
    day = now.date().isoformat()
    same_day = bool(last) and last.get("day") == day
    before = {m["n"]: m for m in (last.get("meters") or [])} if same_day else {}
    have = month_counts()
    gaps = _settings().get("amr_pull_gaps") or {}
    meters = []
    for n, user, password in logins():
        old = before.get(n)
        if old and not everything and (old.get("ok") or old.get("kind") == "login"):
            meters.append(old)
            continue
        meters.append(pull_meter(n, user, password, now.date(), have, gaps, transport=transport, pause=pause))
        _put("amr_pull_gaps", gaps)
    return {"at": now.isoformat(timespec="minutes"), "day": day, "tries": (last.get("tries", 1) + 1) if same_day else 1,
            "ok": bool(meters) and all(m.get("ok") for m in meters), "meters": meters}


def due(now: datetime, last: Optional[dict]) -> bool:
    """From RUN_HOUR, once a Bangkok day; a run with a meter that failed for anything but its login is tried again an hour later,
    MAX_TRIES runs a day at most."""
    if now.hour < RUN_HOUR:
        return False
    if not last or last.get("day") != now.date().isoformat():
        return True
    if last.get("ok") or (last.get("tries") or 1) >= MAX_TRIES:
        return False
    if not last.get("failed") and not any(not m.get("ok") and m.get("kind") != "login" for m in last.get("meters") or []):
        return False
    try:
        return now - datetime.fromisoformat(str(last["at"])) >= timedelta(hours=1)
    except (KeyError, ValueError):
        return False


def reach(transport: Optional[httpx.BaseTransport] = None, now: Optional[datetime] = None) -> dict:
    """Can this server open the site's login page at all (no login used)?"""
    out = {"at": (now or now_bkk()).isoformat(timespec="minutes"), "ok": False}
    client = new_client(transport)
    try:
        r = client.get("Index.aspx")
        fields, _ = form(r.text) if r.status_code == 200 else ({}, {})
        out |= {"status": r.status_code, "ok": r.status_code == 200 and "txtUsername" in fields}
    except httpx.HTTPError as exc:
        out["error"] = f"{type(exc).__name__}: {str(exc)[:200]}"
    finally:
        client.close()
    return out


_lock = threading.Lock()


def _run_and_store(everything: bool) -> None:
    last = None
    try:
        last = _settings().get("amr_pull_last")
        res = run(last=last, everything=everything)
        _put("amr_pull_last", res)
        logger.info("amr_pull: %s", {"ok": res["ok"], "meters": [(m.get("ca"), m.get("ok"), m.get("kind")) for m in res["meters"]]})
    except Exception as exc:                                       # noqa: BLE001 -- tried again an hour later (due)
        logger.exception("amr_pull: run failed")
        now = now_bkk()
        same = bool(last) and last.get("day") == now.date().isoformat()
        try:
            _put("amr_pull_last", {"at": now.isoformat(timespec="minutes"), "day": now.date().isoformat(),
                                   "tries": (last.get("tries", 1) + 1) if same else 1, "ok": False,
                                   "meters": (last.get("meters") or []) if same else [], "failed": type(exc).__name__})
        except Exception:                                          # noqa: BLE001
            pass
    finally:
        _lock.release()


def start(everything: bool = False) -> bool:
    """Starts a run in its own thread; False when one is going. Also POST /api/electricity/amr-pull/run (the owner's ดึงตอนนี้)."""
    if not _lock.acquire(blocking=False):
        return False
    try:
        threading.Thread(target=_run_and_store, args=(everything,), name="amr-pull", daemon=True).start()
    except BaseException:
        _lock.release()
        raise
    return True


_checked = {"at": 0.0}


def job(now: Optional[datetime] = None) -> bool:
    """Called by the once-a-minute loop (app/mgr_jobs.py): starts the day's run when it is due and switched on; with no login set,
    only notes once a day whether the site can be reached. Looks at the settings every 5 minutes at most. Never raises."""
    try:
        now = now or now_bkk()
        if now.hour < RUN_HOUR or time.monotonic() - _checked["at"] < 300 and _checked["at"]:
            return False
        _checked["at"] = time.monotonic()
        if not ready():
            return False
        s = _settings()
        if s.get("amr_pull_on") is False:
            return False
        if not logins():
            if str((s.get("amr_pull_reach") or {}).get("at") or "")[:10] != now.date().isoformat():
                _put("amr_pull_reach", reach(now=now))
            return False
        if not due(now, s.get("amr_pull_last")):
            return False
        return start()
    except Exception:                                              # noqa: BLE001
        logger.exception("amr_pull: job check failed")
        return False
