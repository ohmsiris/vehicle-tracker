"""
Office logins (owner, 10 Nov 2026): the bookkeeper gets their own sign-in and sees only the menus the owner ticks for them.

* The owner keeps signing in with the old access code (APP_TOKEN): that is everything, including this page of people. The owner can
  also have their own name + password: a person with role "owner" sees everything too (owner, 10 Nov 2026).
* The owner adds a person (name, sign-in name, which menus) and gets a one-time link. The person opens it on their own computer and
  chooses their own password, so nobody else ever knows it. A forgotten password = the owner makes a new link.
* Signing in gives the browser a long random token (only its sha256 is kept, in app_sessions). It is sent exactly like the access code
  (X-App-Token), so every page works unchanged; the server refuses any /api/ path outside the person's menus (main.py, role_gate).
* Five wrong passwords lock the name for 10 minutes.
"""
import hashlib
import hmac
import re
import secrets
import threading
import time
from datetime import datetime, timedelta, timezone
from typing import Optional

PW_TRIES, LOCK_MINUTES, INVITE_DAYS, MIN_PW = 5, 10, 7, 8

# What a person can be given. `nav` = the menu buttons shown, `hash` = the page opened (and `also`: the other pages it links to -- a
# prefix ending in "=" is a page of one thing, "#truck=<id>"), `api` = the server paths allowed, `group` = the sidebar section it is in.
# EVERY page of the app can be given (owner, 13 Nov 2026: "just in case I need to share with someone"); the five first ones keep their
# keys and order, so the people who already have them keep exactly what they had. A menu opens its page for viewing AND changing what is
# on it -- the same as the owner. Mapped page by page (13 Nov 2026) from each page's own calls to the server.
# The one page that can NOT be given is the home page (#home, /api/home): it sums up every part of the business, so it is the owner's
# alone (owner, 21 Nov 2026) -- no entry here, and the endpoint itself checks for the owner.
GROUPS = ["หน้าแรก", "บัญชี", "รถสาย", "ผู้จัดการ", "พนักงาน", "รถ", "เครื่องจักร", "ตั้งค่า"]
# Lines under a section's ticks on the ผู้ใช้งาน page. ตั้งค่า (owner, 23 Dec 2026): the ticks there are named after the sections of the
# ตั้งค่า page they open; this says where the rest of that page's sections come from.
GROUP_NOTES = {"ตั้งค่า": ["การแจ้งเตือน · ประเภทของเรื่อง · สถานที่ เป็นของบอร์ดผู้จัดการ", "ระยะซ่อมบำรุง มากับเมนู แผนซ่อมบำรุงรถ",
                          "ส่วนอื่นของหน้าตั้งค่า (GPS, LINE, มิเตอร์ไฟ, ผู้ใช้งาน ฯลฯ) เฉพาะเจ้าของ"]}
_BILL = ['/api/events', '/api/categorize', '/api/summarize', '/api/pdf/']     # /api/pdf/: splitting a picked PDF into its pages, its pages as pictures
_TRUCK = ['/api/vehicles', '/api/drivers', '/api/tyres', '/api/plan/']
_ACC_PNL = ['/api/accounts/report', '/api/accounts/year', '/api/accounts/unit-cost', '/api/accounts/entries', '/api/accounts/docs',
            '/api/accounts/files', '/api/accounts/feed-mark', '/api/accounts/checks',
            '/api/accounts/route-sales']     # re-booking route sales: the endpoint itself lets only the owner through (3 Dec 2026)
MENUS = {
    "sales_sheets": {"label": "ใบขายรถสาย (มือถือ)", "group": "รถสาย", "pos": 2, "nav": ["navSalesSheets"], "hash": "#sales-sheets", "api": ["/api/sales-routes"]},
    "routes": {"label": "รถสาย · กำไรต่อคัน", "group": "รถสาย", "pos": 1, "nav": ["navRoutes"], "hash": "#routes", "api": ["/api/routes"]},
    "cash_fuel": {"label": "น้ำมันเงินสด (รายการค่าน้ำมัน)", "group": "บัญชี", "pos": 3, "nav": ["navCashFuel"], "hash": "#cash-fuel", "api": ["/api/cash-fuel"]},
    "orders": {"label": "ยอดสั่งน้ำแข็ง (หน้าโรง)", "group": "รถสาย", "pos": 4, "nav": ["navIceOrders"], "hash": "#ice-orders", "api": ["/api/ice-orders"]},
    "customers": {"label": "ทะเบียนลูกค้า (รวมบัตรประชาชน)", "group": "รถสาย", "pos": 3, "nav": ["navCustomers"], "hash": "#customers", "api": ["/api/customers"]},
    # ---- every other page (13 Nov 2026)
    "tax_invoices": {"label": "ใบกำกับภาษี แก่งคอย", "group": "บัญชี", "pos": 6, "nav": ["navTaxInvoices"], "hash": "#tax-invoices",
                     "api": ["/api/tax-invoices"]},
    "sunfood": {"label": "บิลซันฟู้ด", "group": "บัญชี", "pos": 7, "nav": ["navSunfood"], "hash": "#sunfood", "api": ["/api/sunfood"]},
    "driver_days": {"label": "ยอดขายรายวัน (คิดเงินเดือน)", "group": "รถสาย", "pos": 5, "nav": ["navDriverDays"], "hash": "#driver-days", "api": ["/api/driver-days"]},
    "accounts_in": {"label": "ลงข้อมูล / แนบไฟล์", "group": "บัญชี", "pos": 1, "nav": ["navAccountsIn"], "hash": "#accounts-in", "also": ["#event="],
                    "api": ["/api/accounts/", *_BILL]},
    "electricity": {"label": "ค่าไฟฟ้า", "group": "บัญชี", "pos": 2, "nav": ["navElectricity"], "hash": "#electricity", "api": ["/api/electricity"]},
    "payables": {"label": "เจ้าหนี้ร้านค้า", "group": "บัญชี", "pos": 4, "nav": ["navPayables"], "hash": "#payables", "also": ["#event=", "#purchase-new"],
                 "api": ["/api/payables", "/api/purchases", *_BILL]},
    # งบกำไรขาดทุน alone reads the books but does not feed them: every /api/accounts/ path it had, EXCEPT the drop box (/api/accounts/inbox),
    # which books and removes whole files -- that is ลงข้อมูล's job (owner, 24 Nov 2026). The checks are read-only, so both menus have them.
    "accounts": {"label": "งบกำไรขาดทุน", "group": "บัญชี", "pos": 5, "nav": ["navAccounts"], "hash": "#accounts", "also": ["#event="], "api": [*_ACC_PNL, *_BILL]},
    "licences": {"label": "ใบอนุญาต · เอกสาร", "group": "ผู้จัดการ", "pos": 1, "nav": ["navLicences"], "hash": "#licences", "api": ["/api/licences"]},
    "mgr_board": {"label": "บอร์ดของฉัน", "group": "ผู้จัดการ", "pos": 2, "nav": ["navMgr"], "hash": "#mgr", "api": ["/api/mgr/board", "/api/mgr/tickets", "/api/today"]},
    "mgr_calendar": {"label": "ปฏิทิน", "group": "ผู้จัดการ", "pos": 3, "nav": ["navMgrCal"], "hash": "#mgr-calendar",
                     "api": ["/api/mgr/calendar", "/api/mgr/board", "/api/mgr/tickets", "/api/today"]},
    "mgr_recurring": {"label": "งานประจำ", "group": "ผู้จัดการ", "pos": 4, "nav": ["navMgrRecurring"], "hash": "#mgr-recurring", "api": ["/api/mgr/recurring", "/api/mgr/board"]},
    # The settings of every page are sections of ONE ตั้งค่า page (owner, 22 Dec 2026): #settings/<section>. Its sidebar button
    # (navSettings) is shown to whoever has a menu with a section there -- app_settings, mgr_settings, maintenance_plan (static/settings.js
    # ST_SECTIONS) -- and each person sees only the sections of their own menus; the old #mgr-settings / #plan-settings links still open.
    # On the ผู้ใช้งาน page the two settings-only menus are ticked in a ตั้งค่า box of their own, named after the sections they open
    # (owner, 23 Dec 2026: the list still said ตั้งค่าบอร์ด under ผู้จัดการ and ตั้งค่า (ร้าน / อู่) under รถ); the keys are the same, so
    # nobody's access changed. ระยะซ่อมบำรุง stays part of แผนซ่อมบำรุงรถ: both are /api/plan/.
    "mgr_settings": {"label": "การแจ้งเตือน · ประเภทของเรื่อง · สถานที่", "group": "ตั้งค่า", "pos": 2, "nav": [], "hash": "#settings/notify", "also": ["#settings", "#mgr-settings"],
                     "api": ["/api/mgr/settings", "/api/mgr/types", "/api/mgr/places", "/api/today"]},
    "employees": {"label": "รายชื่อพนักงาน (รวมค่าจ้าง)", "group": "พนักงาน", "pos": 1, "nav": ["navEmployees"], "hash": "#employees", "also": ["#employee="],
                  "api": ["/api/employees", "/api/rates/", "/api/hr/"]},
    "loans": {"label": "เงินกู้", "group": "พนักงาน", "pos": 2, "nav": ["navLoans"], "hash": "#loans", "also": ["#loan="], "api": ["/api/loans", "/api/employees"]},
    "attendance": {"label": "เวลาทำงาน", "group": "พนักงาน", "pos": 3, "nav": ["navAttendance"], "hash": "#attendance", "api": ["/api/attendance"]},
    # pay rides on a menu and an API prefix of its own (26 Nov 2026): everything the page shows comes from /api/payroll
    "payroll": {"label": "คำนวณเงินเดือน", "group": "พนักงาน", "pos": 4, "nav": ["navPayroll"], "hash": "#payroll", "api": ["/api/payroll"]},
    "documents": {"label": "ใบเตือน / บันทึกข้อความ", "group": "พนักงาน", "pos": 5, "nav": ["navDocs"], "hash": "#documents", "also": ["#document="],
                  "api": ["/api/documents", "/api/employees"]},
    # เบิกกลางเดือน (owner, 7 Dec 2026): who draws the mid-month advance, recorded straight away; no rate or wage is ever shown here
    "advances": {"label": "เบิกกลางเดือน", "group": "พนักงาน", "pos": 6, "nav": ["navAdvances"], "hash": "#advances", "api": ["/api/advances"]},
    # แบบฟอร์ม (owner, 7 Dec 2026): the list of the company's forms only -- each form keeps its own menu's gate (app/forms.py); the
    # ใบลงเวลา itself is under /api/attendance, for whoever has เวลาทำงาน
    "forms": {"label": "แบบฟอร์ม", "group": "พนักงาน", "pos": 7, "nav": ["navForms"], "hash": "#forms", "api": ["/api/forms"]},
    "dashboard": {"label": "ภาพรวม (รถ)", "group": "รถ", "pos": 1, "nav": ["navDash"], "hash": "#dash", "api": ["/api/dashboard"]},
    "repair_board": {"label": "สถานะงานซ่อม", "group": "รถ", "pos": 2, "nav": ["navBoard"], "hash": "#board", "also": ["#truck="],
                     "api": ["/api/requests", "/api/extract", *_BILL, *_TRUCK]},
    "repair_bills": {"label": "บันทึกงานซ่อม (อ่านบิล)", "group": "รถ", "pos": 3, "nav": ["navBills"], "hash": "#bills",
                     "api": ["/api/extract", "/api/requests", "/api/vehicles", *_BILL]},
    "where_trucks": {"label": "รถอยู่ที่ไหน", "group": "รถ", "pos": 4, "nav": ["navWhere"], "hash": "#where", "api": ["/api/requests", "/api/vehicles"]},
    "repair_log": {"label": "สมุดงานซ่อม", "group": "รถ", "pos": 5, "nav": ["navLog"], "hash": "#log", "also": ["#event=", "#vehicle="],
                   "api": ["/api/log", "/api/vehicles", *_BILL]},
    "truck_roster": {"label": "ทะเบียนรถ", "group": "รถ", "pos": 6, "nav": ["navRoster"], "hash": "#roster", "also": ["#truck="], "api": [*_TRUCK]},
    "odometers": {"label": "จดเลขไมล์", "group": "รถ", "pos": 7, "nav": ["navOdometers"], "hash": "#odometers", "api": ["/api/plan/odometer-sheet", "/api/plan/readings", "/api/plan/odometer-pending"]},
    "tyre_stock": {"label": "ยางสำรอง", "group": "รถ", "pos": 8, "nav": ["navTyreStock"], "hash": "#tyre-stock", "api": ["/api/tyre-stock"]},
    "maintenance_plan": {"label": "แผนซ่อมบำรุงรถ (รวมตั้งค่าระยะ)", "group": "รถ", "pos": 9, "nav": ["navPlan"], "hash": "#plan", "also": ["#plan-settings", "#settings"],
                         "api": ["/api/plan/", "/api/vehicles"]},
    "app_settings": {"label": "ร้านซ่อม / อู่ · ร้านค้า / ผู้ขาย", "group": "ตั้งค่า", "pos": 1, "nav": ["navSettings"], "hash": "#settings", "api": ["/api/settings/shops"]},
    # เครื่องจักร is ONE sidebar button and one page with tabs (owner, 25 Dec 2026): ถึงกำหนด (machinery), อะไหล่และสเปค (machine_parts) and
    # ประวัติซ่อมบำรุง (machine_log) -- each tab keeps its own address and its own tick, so nobody's access changed. The button (navMachIndex)
    # is shown to whoever has any of the three (static/users.js). The programs' settings (machine_plan) are a section of the ตั้งค่า page.
    "machinery": {"label": "เครื่องจักร: ถึงกำหนด (รวมรายงาน)", "group": "เครื่องจักร", "pos": 1, "nav": ["navMachIndex"], "hash": "#machinery", "also": ["#machine="],
                  "api": ["/api/machinery", "/api/machines", "/api/machine-mechanics", "/api/machine-parts", "/api/machine-events", "/api/machine-readings",
                          "/api/machine-files"]},
    "machine_parts": {"label": "เครื่องจักร: อะไหล่และสเปค", "group": "เครื่องจักร", "pos": 2, "nav": [], "hash": "#machine-parts",
                      "api": ["/api/machinery/options", "/api/machines", "/api/machine-mechanics", "/api/machine-parts"]},
    "machine_plan": {"label": "รอบงานเครื่องจักร (ในหน้าตั้งค่า)", "group": "เครื่องจักร", "pos": 3, "nav": [], "hash": "#settings/machines", "also": ["#settings", "#machine-plan"],
                     "api": ["/api/machine-program", "/api/machine-mechanics", "/api/machine-files"]},
    "machine_log": {"label": "เครื่องจักร: ประวัติซ่อมบำรุง", "group": "เครื่องจักร", "pos": 4, "nav": [], "hash": "#machine-log",
                    "api": ["/api/machinery/options", "/api/machines", "/api/machine-mechanics", "/api/machine-events"]},
    # บิลซื้อของ also holds the bill lines waiting to be matched (รอจับคู่); เทียบราคา is gone as a menu (owner, 3 Dec 2026: prices live in
    # each stock item) -- an old saved tick "prices" is simply dropped (no staff had it on 3 Dec 2026; it must not quietly become the full
    # บิลซื้อของ + สต็อก rights), and its old pages open สต็อก
    "purchases": {"label": "บิลซื้อของ", "group": "เครื่องจักร", "pos": 5, "nav": ["navPurchases"], "hash": "#purchases", "also": ["#purchase-new"],
                  "api": ["/api/purchases", "/api/prices", "/api/pdf/"]},
    "stock": {"label": "สต็อก", "group": "เครื่องจักร", "pos": 7, "nav": ["navStock"], "hash": "#stock", "also": ["#stock-sheet", "#stock-key", "#stock-count", "#prices", "#price="],
              "api": ["/api/stock"]},
}
ALWAYS = ("/api/meta", "/api/auth/")          # every signed-in person
# a menu that brings another page with it: แบบฟอร์ม prints the ใบลงเวลา, so whoever has เวลาทำงาน opens it too (spec, 7 Dec 2026: the forms
# page is open to the same people as the attendance page; each form keeps its own gate, app/forms.py)
IMPLIED = {"attendance": ("forms",)}


def opened(menus: list[str]) -> list[str]:
    """The menus a person works with: his own, plus what they bring (IMPLIED), in MENUS order. What is stored stays his own ticks."""
    have = set(menus or [])
    have |= {x for m in list(have) for x in IMPLIED.get(m, ())}
    return [m for m in MENUS if m in have]


class UserError(ValueError):
    """Refused, with a message shown as it is."""


def _hash_pw(pw: str, salt: str) -> str:
    return hashlib.pbkdf2_hmac("sha256", pw.encode(), bytes.fromhex(salt), 200_000).hex()


def _sha(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def clean_username(u: str) -> str:
    return (u or "").strip().lower()


def valid_username(u: str) -> bool:
    return bool(re.fullmatch(r"[a-z0-9._-]{3,30}", u or ""))


def valid_password(pw: str) -> Optional[str]:
    """None when fine, else why not."""
    if len(pw or "") < MIN_PW:
        return f"รหัสผ่านต้องยาวอย่างน้อย {MIN_PW} ตัว"
    if not re.fullmatch(r"[ -~]+", pw):
        return "รหัสผ่านมีตัวอักษรภาษาไทย — สลับแป้นพิมพ์เป็นภาษาอังกฤษแล้วใส่ใหม่"
    return None


def clean_menus(menus) -> list[str]:
    given = set(menus or [])
    return [m for m in MENUS if m in given]


def is_owner_user(user: Optional[dict]) -> bool:
    return bool(user) and user.get("role") == "owner"


def allowed(menus: list[str], path: str) -> bool:
    """May someone with these menus call this /api/ path?"""
    if path.startswith(ALWAYS):
        return True
    return any(path.startswith(p) for m in opened(menus) for p in MENUS[m]["api"])


# Per-person pay (a payroll sheet dropped in ลงข้อมูล: every name with its wage) is only for whoever may open the employees' pay.
PAY_MENUS = ("employees", "payroll")


def sees_pay(user: Optional[dict]) -> bool:
    """May this signed-in person see per-person pay? An owner, or a person with one of PAY_MENUS. None (nobody) may not -- the owner's
    access code is checked by the caller."""
    if not user:
        return False
    if is_owner_user(user):
        return True
    return any(m in PAY_MENUS for m in (user.get("menus") or []))


def menu_options() -> list[dict]:
    """Every menu, in the sidebar's order, with its section."""
    order = sorted(MENUS, key=lambda k: (GROUPS.index(MENUS[k]["group"]), MENUS[k]["pos"]))
    return [{"key": k, "label": MENUS[k]["label"], "group": MENUS[k]["group"]} for k in order]


def me_for(user: Optional[dict]) -> dict:
    """What the page needs to know about who is signed in. None = the owner's access code."""
    if user is None or is_owner_user(user):
        return {"role": "owner", "name": user["name"] if user else "เจ้าของ", "username": user.get("username") if user else None,
                "menus": list(MENUS), "nav": None, "hashes": None, "home": None}
    menus = clean_menus(user.get("menus"))
    pages = opened(menus)
    return {"role": "staff", "name": user["name"], "username": user.get("username"), "menus": menus,
            "nav": [n for m in pages for n in MENUS[m]["nav"]], "hashes": [h for m in pages for h in [MENUS[m]["hash"], *MENUS[m].get("also", [])]],
            "home": MENUS[menus[0]]["hash"] if menus else None}


# --------------------------------------------------------------------------------------------- sessions (cached a minute)
_cache: dict = {}
_lock = threading.Lock()
CACHE_SECONDS = 60


def session_user(token: str) -> Optional[dict]:
    """The person a browser token belongs to, or None. Cached for a minute: a signed-out / disabled person stops within a minute."""
    from app import supabase
    if not token or len(token) > 200 or not supabase.configured():
        return None
    h = _sha(token)
    now = time.monotonic()
    with _lock:
        hit = _cache.get(h)
        if hit and hit[1] > now:
            return hit[0]
    user = None
    rows = supabase.select("app_sessions", {"select": "id,user_id,revoked,last_seen", "token_hash": f"eq.{h}", "limit": "1"})
    if rows and not rows[0]["revoked"]:
        u = supabase.select("app_users", {"select": "id,name,username,menus,role,active", "id": f"eq.{rows[0]['user_id']}", "limit": "1"})
        if u and u[0]["active"]:
            user = u[0]
            seen = rows[0]["last_seen"]
            t = datetime.now(timezone.utc)
            if not seen or t - datetime.fromisoformat(seen) > timedelta(minutes=10):
                supabase.update("app_sessions", {"id": f"eq.{rows[0]['id']}"}, {"last_seen": t.isoformat()})
    with _lock:
        if len(_cache) > 500:
            _cache.clear()
        _cache[h] = (user, now + CACHE_SECONDS)
    return user


def _forget_cache() -> None:
    with _lock:
        _cache.clear()


def _new_session(user_id: int, agent: str) -> str:
    from app import supabase
    from app.route_sales import phone_label
    token = "u_" + secrets.token_urlsafe(32)
    supabase.insert("app_sessions", [{"token_hash": _sha(token), "user_id": user_id, "agent": phone_label(agent)[:60],
                                      "last_seen": datetime.now(timezone.utc).isoformat()}])
    return token


# --------------------------------------------------------------------------------------------- signing in
def login(username: str, password: str, agent: str = "") -> dict:
    from app import supabase
    u = clean_username(username)
    rows = supabase.select("app_users", {"select": "*", "username": f"eq.{u}", "limit": "1"}) if valid_username(u) else []
    shown = re.sub(r"\s+", " ", username or "").strip()[:60]
    if not rows and shown:                                    # the name shown in the app works too (เจ้าของ), if only one person has it
        by_name = supabase.select("app_users", {"select": "*", "name": f"eq.{shown}", "limit": "2"})
        rows = by_name if len(by_name) == 1 else []
    if not rows or not rows[0]["active"] or not rows[0]["pw_hash"]:
        raise UserError("ชื่อผู้ใช้หรือรหัสผ่านไม่ถูกต้อง")
    user = rows[0]
    now = datetime.now(timezone.utc)
    if user["locked_until"] and datetime.fromisoformat(user["locked_until"]) > now:
        raise UserError(f"ใส่รหัสผิดหลายครั้ง ลองใหม่ใน {LOCK_MINUTES} นาที")
    if not hmac.compare_digest(_hash_pw(password or "", user["pw_salt"]), user["pw_hash"]):
        failed = user["failed"] + 1
        lock = (now + timedelta(minutes=LOCK_MINUTES)).isoformat() if failed >= PW_TRIES else None
        supabase.update("app_users", {"id": f"eq.{user['id']}"}, {"failed": 0 if lock else failed, "locked_until": lock})
        raise UserError("ชื่อผู้ใช้หรือรหัสผ่านไม่ถูกต้อง")
    supabase.update("app_users", {"id": f"eq.{user['id']}"}, {"failed": 0, "locked_until": None})
    return {"token": _new_session(user["id"], agent), "me": me_for(user)}


def logout(token: str) -> None:
    from app import supabase
    if token:
        supabase.update("app_sessions", {"token_hash": f"eq.{_sha(token)}"}, {"revoked": True})
        _forget_cache()


def invite_info(code: str) -> dict:
    u = _invited(code)
    return {"name": u["name"], "username": u["username"]}


def _invited(code: str) -> dict:
    from app import supabase
    if not code or len(code) > 100:
        raise UserError("ลิงก์นี้ใช้ไม่ได้แล้ว — ขอลิงก์ใหม่จากเจ้าของ")
    rows = supabase.select("app_users", {"select": "*", "invite_hash": f"eq.{_sha(code)}", "limit": "1"})
    if not rows or not rows[0]["active"] or not rows[0]["invite_expires"] or \
            datetime.fromisoformat(rows[0]["invite_expires"]) < datetime.now(timezone.utc):
        raise UserError("ลิงก์นี้ใช้ไม่ได้แล้ว — ขอลิงก์ใหม่จากเจ้าของ")
    return rows[0]


def accept_invite(code: str, password: str, agent: str = "") -> dict:
    """The person chooses their own password from the owner's one-time link, and is signed in."""
    from app import supabase
    u = _invited(code)
    why = valid_password(password)
    if why:
        raise UserError(why)
    salt = secrets.token_hex(16)
    supabase.update("app_users", {"id": f"eq.{u['id']}"}, {"pw_salt": salt, "pw_hash": _hash_pw(password, salt), "invite_hash": None,
                                                         "invite_expires": None, "failed": 0, "locked_until": None})
    supabase.update("app_sessions", {"user_id": f"eq.{u['id']}", "revoked": "eq.false"}, {"revoked": True})   # old password's browsers
    _forget_cache()
    return {"token": _new_session(u["id"], agent), "me": me_for(u)}


# --------------------------------------------------------------------------------------------- the owner's page
def _invite(user_id: int) -> str:
    from app import supabase
    code = secrets.token_urlsafe(24)
    supabase.update("app_users", {"id": f"eq.{user_id}"}, {"invite_hash": _sha(code),
                                                         "invite_expires": (datetime.now(timezone.utc) + timedelta(days=INVITE_DAYS)).isoformat()})
    return code


def list_users() -> dict:
    from app import supabase
    users = supabase.select_all("app_users", {"select": "id,name,username,menus,role,active,pw_hash,invite_expires,created_at", "order": "id.asc"})
    sess: dict = {}
    for s in supabase.select_all("app_sessions", {"select": "user_id,agent,created_at,last_seen", "revoked": "eq.false",
                                                  "order": "last_seen.desc.nullslast"}):
        sess.setdefault(s["user_id"], []).append({"agent": s["agent"], "since": s["created_at"], "last_seen": s["last_seen"]})
    out = []
    for u in users:
        out.append({"id": u["id"], "name": u["name"], "username": u["username"], "menus": clean_menus(u["menus"]), "active": u["active"],
                    "owner": u.get("role") == "owner",
                    "password_set": bool(u["pw_hash"]), "invite_open": bool(u["invite_expires"]) and
                    datetime.fromisoformat(u["invite_expires"]) > datetime.now(timezone.utc), "sessions": sess.get(u["id"], [])})
    return {"users": out, "menus": menu_options(), "group_notes": GROUP_NOTES, "invite_days": INVITE_DAYS}


def create_user(name: str, username: str, menus, owner: bool = False) -> dict:
    from app import supabase
    name = re.sub(r"\s+", " ", name or "").strip()[:60]
    u = clean_username(username)
    if not name:
        raise UserError("ใส่ชื่อ")
    if not valid_username(u):
        raise UserError("ชื่อเข้าระบบ: ภาษาอังกฤษตัวเล็ก / ตัวเลข 3-30 ตัว เช่น account1")
    if supabase.select("app_users", {"select": "id", "username": f"eq.{u}", "limit": "1"}):
        raise UserError("ชื่อเข้าระบบนี้มีคนใช้แล้ว")
    row = supabase.insert("app_users", [{"name": name, "username": u, "menus": clean_menus(menus),
                                         "role": "owner" if owner else "staff"}])[0]
    return {"id": row["id"], "invite": _invite(row["id"])}


def update_user(user_id: int, body: dict) -> dict:
    from app import supabase
    values = {}
    if "menus" in body:
        values["menus"] = clean_menus(body["menus"])
    if "active" in body:
        values["active"] = bool(body["active"])
    if "owner" in body:
        values["role"] = "owner" if body["owner"] else "staff"
    if "name" in body:
        n = re.sub(r"\s+", " ", str(body["name"] or "")).strip()[:60]
        if not n:
            raise UserError("ใส่ชื่อ")
        values["name"] = n
    if not values:
        raise UserError("ไม่มีอะไรเปลี่ยน")
    rows = supabase.update("app_users", {"id": f"eq.{int(user_id)}"}, values)
    if not rows:
        raise UserError("ไม่พบผู้ใช้นี้")
    if values.get("active") is False:
        supabase.update("app_sessions", {"user_id": f"eq.{int(user_id)}", "revoked": "eq.false"}, {"revoked": True})
    _forget_cache()
    return {"ok": True}


def new_invite(user_id: int) -> dict:
    """A new one-time link (forgotten password, or the first link ran out). The old password stops working only when the new one is set."""
    from app import supabase
    if not supabase.select("app_users", {"select": "id", "id": f"eq.{int(user_id)}", "limit": "1"}):
        raise UserError("ไม่พบผู้ใช้นี้")
    return {"invite": _invite(int(user_id))}


def sign_out_all(user_id: int) -> dict:
    from app import supabase
    n = len(supabase.update("app_sessions", {"user_id": f"eq.{int(user_id)}", "revoked": "eq.false"}, {"revoked": True}))
    _forget_cache()
    return {"signed_out": n}
