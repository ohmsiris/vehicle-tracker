"""
บัญชี › ยอดขายสายรถ (โปรแกรม): Saraburi's route-truck revenue from the app's own daily sales (ยอดขายรายวัน, route_driver_days), from
the pay month 2026-11 (26 Oct - 25 Nov 2026) on. Owner, 3 Dec 2026, on the November P&L: "you havent inserted รถขาย sales have you".

Up to 2026-10 the route revenue was booked by scripts/import_driver_sales.py from HQ's Drivers.xlsx / payroll PDFs. This books the
months after that the same way -- one entry per route per company month, dated the 25th, source "driver_sales", source_id
"dsales:YYYY-MM:<the route's own driver's code>", Dr 1200 / Cr 4100, the truck on both lines -- so the P&L, the per-truck lines and
acc_checks read a month booked here exactly like a month booked from HQ's figures.

WHAT THE FIGURE IS: the sum of route_driver_days.money over every day of the month the route has a row for -- the route's own
driver's days AND the days a stand-in (สำรองขับ) drove the truck: the stand-in is paid no commission, but the ice was sold and the
money is the route's (home.COUNT_SPARE_SALES says the same for the home page). money is the paper sheet's เงินที่ได้: the day's sales
at list price, cash + credit + billed (driver_days.phone_suggestions: it matches the phone sheet's commission_sales); for the ซอง
routes (route_driver_settings.money_split) it is ซอง baht + หลอด baht. That is gross sales BEFORE fuel -- the pay rules take the truck's
fuel off it only to work out the commission ("(ยอดขาย − ค่าน้ำมันรถ) × %", payroll.GROUP_RULES). So nothing is added: HQ's
written ยอดขาย was that net-of-fuel commission base, which is why import_driver_sales added the fuel (card + cash) and the ซอง back
to reach the gross; the daily sheets are already the gross, and adding fuel would count it twice. (Checked on the live data, 3 Dec
2026: the big trucks' November money is 1.07x their October gross and 1.42x their October written figure; the small trucks', whose
gross = written, 1.11x.) Cash fuel stays a cost of its own (6130, the cash-fuel page).
Unlike the HQ months, which carried only the driver's own days, a month here includes the stand-in days -- slightly more complete.

A DAY COUNTS only when it has money (> 0). A row typed with 0, with quantities but no baht, or with only the สำรองขับ tick is a day
with no sales figure: it is listed as "ไม่มียอด" with the days that have no row at all, and it does not make the 25th "typed".
THE ROUTES are the Saraburi route drivers (employees: active, position พนักงานขับรถสาย -- the list ยอดขายรายวัน shows) plus anyone
with rows that month: a route with nothing typed at all books nothing, but the checklist row says so ("ยังไม่ครบ") and stays
"partial" (not ticked) once the month is booked, until it is typed and booked again.
THE TRUCK: route_driver_days carries no truck, so it is the truck whose main driver he is (the fleet list; else the truck HQ's last
month had for his code). Once a month is booked its trucks stay: a re-book keeps each route's booked truck (a later re-assignment
does not move past revenue); a route booked with no truck takes the fleet's truck when one is found (and that re-books the month).
A route whose driver has no employee code is booked under "dsales:YYYY-MM:id-<employee id>" and says so.

WHICH MONTH IS WHOSE: a month that HQ's data booked (a dsales entry of it does not carry MARK; or no dsales entries at all and
driver_sales_monthly has rows for it) is never replaced by the daily sheets unless forced (the owner's button, after a confirm): the
months up to 2026-10 stay as the owner has seen them. Once the owner has replaced it, its entries all carry MARK and it is a month of
the daily sheets (re-booked like one; driver_sales_monthly keeps HQ's rows for the per-truck page). A month booked here is replaced
whole on every run -- the new entries are inserted first, then the old ones deleted (a failure either way takes the new ones back
out, so the month is never left empty or doubled); a re-run or a late correction never doubles.
scripts/import_driver_sales.py leaves a month booked here alone unless given --force.
driver_sales_monthly (the per-truck profit page, routes_report) is NOT written: that page needs each truck's fuel and driver pay,
which HQ's sheet carried and the daily sheets do not; it says it stops at 10/2569.

WHEN: mgr_jobs.tick -> auto_book() books the pay month that has just ended once its last day (the 25th) has money for nearly every
route (FULL_DAY_SHARE of all routes, the ones with nothing typed included), or GRACE_DAYS after it ended whatever is typed; until the
next month ends it re-books that month when the typed figures (or a missing truck) change. The checklist row (checklist()) says
what is not typed and when the daily sheets changed after booking; the owner's button re-books the month (POST
/api/accounts/route-sales).

KAENG KHOI is not booked here: its route truck (หนึ่ง ชื่นชม) is typed on the same page for his pay, but Kaeng Khoi's revenue comes
from its sales program and the CP tax invoices (acc_sales / acc_cp_invoice) -- booking his days too would count them twice.

summarize(), entry(), entries(), gaps(), pick_trucks(), is_hq_month(), ended_month(), last_day_typed(), due(), signature(),
booked_signature() and checklist_view() are pure and unit-tested.
"""
import logging
import re
import threading
import time
import uuid
from datetime import date, timedelta
from typing import Optional

from app import supabase
from app.accounting import InvalidEntry, _add_month, _insert_entries, _require, period_bounds, period_of

logger = logging.getLogger("vehicle_tracker.acc_route_sales")

BRANCH = "สระบุรี"
SOURCE = "driver_sales"
FEED = "route_sales"
POSITION = "พนักงานขับรถสาย"      # the route drivers ยอดขายรายวัน lists (driver_days.POSITION)
FIRST_MONTH = "2026-11"          # route_driver_days starts on 26/10/2026, the first day of this pay month
MARK = "จากยอดขายรายวัน"          # in every description written here: tells a month booked here from a month booked from HQ's data
GRACE_DAYS = 7                   # after this many days past the 25th the month is booked with whatever is typed
FULL_DAY_SHARE = 0.9             # the 25th counts as typed once this share of the month's routes has it (as home.FULL_DAY_SHARE)
CHECK_EVERY = 3600.0             # the background job looks once an hour


class HqMonth(InvalidEntry):
    """The month was booked from HQ's data: replacing it needs the owner's confirm (force)."""


def source_id(month: str, key: str) -> str:
    return f"dsales:{month}:{key}"


def route_key(route: dict) -> str:
    """The route's part of source_id: its driver's code (as HQ's months), else his employee id."""
    return route.get("code") or f"id-{route['employee_id']}"


def _dm(d: str) -> str:
    return f"{d[8:10]}/{d[5:7]}"


def runs(days: list[str]) -> str:
    """["2026-11-18", ..., "2026-11-25", "2026-11-28"] -> "18/11-25/11, 28/11"."""
    out, i = [], 0
    ds = sorted(days)
    while i < len(ds):
        j = i
        while j + 1 < len(ds) and date.fromisoformat(ds[j + 1]) - date.fromisoformat(ds[j]) == timedelta(days=1):
            j += 1
        out.append(_dm(ds[i]) if i == j else f"{_dm(ds[i])}-{_dm(ds[j])}")
        i = j + 1
    return ", ".join(out)


def _f(v) -> float:
    try:
        return float(v or 0)
    except (TypeError, ValueError):
        return 0.0


def _check_month(month: str) -> None:
    if not re.fullmatch(r"20\d\d-(0[1-9]|1[0-2])", str(month or "")):
        raise InvalidEntry("เดือนไม่ถูกต้อง")


def _mine(p: Optional[dict]) -> bool:
    return bool(p) and (p.get("branch") or BRANCH) == BRANCH


def expected_routes(people: dict) -> list:
    """The Saraburi route drivers: active, position พนักงานขับรถสาย (the list ยอดขายรายวัน shows)."""
    return [eid for eid, p in people.items() if _mine(p) and p.get("status") == "active" and p.get("position") == POSITION]


# ------------------------------------------------------------------ pure
def _blank(eid, p: dict) -> dict:
    return {"employee_id": eid, "code": p.get("code") or "", "name": p.get("full_name") or "", "nickname": p.get("nickname") or "",
            "own_days": [], "spare_days": [], "blank_days": [], "own_money": 0.0, "spare_money": 0.0, "zong": 0.0, "lod": 0.0, "split": False}


def summarize(month: str, rows: list[dict], people: dict, trucks: dict, expected=()) -> dict:
    """route_driver_days rows of the month -> one route per Saraburi route driver (expected: the route drivers' employee ids, whether
    they have rows or not) and per Saraburi driver with rows. people = {employee id: {code, full_name, nickname, branch}};
    trucks = {employee id: {id, vehicle_number}} (the route's truck).
    -> {routes: [...], skipped: [{name, branch, money, why}]}. A route: own days / money, the stand-in days and their money, the days
    with no sales figure (missing: no row, or a row with no money -- blank_days are the latter), ซอง / หลอด baht for the split routes,
    money = everything sold on the route that month."""
    start, end = period_bounds(month)
    days = [(start + timedelta(days=i)).isoformat() for i in range((end - start).days + 1)]
    acc: dict = {}
    skipped: dict = {}
    for r in rows:
        day = str(r.get("day") or "")[:10]
        if day not in days:
            continue
        p = people.get(r.get("employee_id"))
        if not _mine(p):
            who = (p or {}).get("full_name") or str(r.get("employee_id"))
            s = skipped.setdefault(r.get("employee_id"), {"name": who, "branch": (p or {}).get("branch"), "money": 0.0,
                                                          "why": "แก่งคอย: ยอดขายมาจากโปรแกรมขาย / ใบกำกับ CP ไม่ลงซ้ำ" if p else "ไม่พบพนักงาน"})
            s["money"] = round(s["money"] + _f(r.get("money")), 2)
            continue
        a = acc.setdefault(r["employee_id"], _blank(r["employee_id"], p))
        m = _f(r.get("money"))
        if m <= 0:                  # typed 0, only quantities, or only the สำรองขับ tick: no sales figure that day
            a["blank_days"].append(day)
            continue
        if r.get("spare"):
            a["spare_days"].append(day)
            a["spare_money"] += m
        else:
            a["own_days"].append(day)
            a["own_money"] += m
        parts = r.get("money_parts") or {}
        if parts:
            a["split"] = True
            a["zong"] += _f(parts.get("zong"))
            a["lod"] += _f(parts.get("lod"))
    for eid in expected:
        if eid not in acc and _mine(people.get(eid)):
            acc[eid] = _blank(eid, people[eid])
    out = []
    for a in acc.values():
        t = trucks.get(a["employee_id"]) or {}
        seen = set(a["own_days"]) | set(a["spare_days"])
        a.update(own_days=sorted(a["own_days"]), spare_days=sorted(a["spare_days"]), blank_days=sorted(set(a["blank_days"]) - seen),
                 missing=[d for d in days if d not in seen], own_money=round(a["own_money"], 2), spare_money=round(a["spare_money"], 2),
                 zong=round(a["zong"], 2), lod=round(a["lod"], 2), money=round(a["own_money"] + a["spare_money"], 2),
                 vehicle_id=t.get("id"), truck_no=t.get("vehicle_number"))
        out.append(a)
    num = lambda a: (not a["truck_no"], int(a["truck_no"]) if str(a["truck_no"] or "").isdigit() else 999, a["code"], a["name"])  # noqa: E731
    return {"routes": sorted(out, key=num), "skipped": list(skipped.values())}


def entry(month: str, route: dict) -> Optional[dict]:
    """One route's month -> the ledger entry (None when it sold nothing)."""
    amt = round(route["money"], 2)
    if amt <= 0:
        return None
    y, m = int(month[:4]), int(month[5:7])
    start, end = period_bounds(month)
    lab = f"#{route['truck_no']} " if route.get("truck_no") else ""
    bits = [f"ขับเอง {len(route['own_days'])} วัน {route['own_money']:,.0f}"]
    if route["spare_days"]:
        bits.append(f"สำรองขับ {len(route['spare_days'])} วัน ({runs(route['spare_days'])}) {route['spare_money']:,.0f}")
    text = f"ยอดขายสายรถ {lab}{route['name']} {m:02d}/{y + 543} · {MARK} {start.day:02d}/{start.month:02d}-{end.day:02d}/{end.month:02d}: " + " + ".join(bits)
    if route["spare_days"]:
        text += f" = {amt:,.0f}"
    if route.get("split"):
        text += f" · ซอง {route['zong']:,.0f} + หลอด {route['lod']:,.0f}"
    if route["missing"]:
        text += f" · ไม่มียอด {len(route['missing'])} วัน ({runs(route['missing'])})"
    if not route.get("vehicle_id"):
        text += " · ไม่พบรถของสายนี้"
    if not route.get("code"):
        text += " · คนขับไม่มีรหัสพนักงาน"
    ln = lambda a, d, c: {"account": a, "debit": d, "credit": c, "branch": BRANCH, "vehicle_id": route.get("vehicle_id"), "machine_id": None, "memo": None}  # noqa: E731
    return {"entry_date": date(y, m, 25).isoformat(), "branch": BRANCH, "source": SOURCE, "source_id": source_id(month, route_key(route)),
            "party": f"สายรถ {lab}{route['name']}"[:100], "doc_type": "receipt", "doc_no": None, "description": text,
            "lines": [ln("1200", amt, 0.0), ln("4100", 0.0, amt)]}


def entries(month: str, routes: list[dict]) -> list[dict]:
    return [e for e in (entry(month, r) for r in routes) if e]


def _label(r: dict) -> str:
    first = (r.get("name") or "").split(" ")[0] or r.get("code") or "?"
    return f"#{r['truck_no']} {first}" if r.get("truck_no") else first


def gaps(routes: list[dict]) -> dict:
    """What the month's daily sheets are missing: routes with no figure at all (booked nothing), days with no figure on the routes
    that have sales, routes with no truck. -> {empty, days, no_truck, text} (text "" when complete)."""
    empty = [r for r in routes if r["money"] <= 0]
    short = [r for r in routes if r["money"] > 0 and r["missing"]]
    no_truck = [r for r in routes if r["money"] > 0 and not r.get("vehicle_id")]
    days = sum(len(r["missing"]) for r in short)
    parts = []
    if empty:
        parts.append(f"{len(empty)} สายยังไม่มียอดเลย ({', '.join(_label(r) for r in empty)})")
    if short:
        parts.append(f"ไม่มียอด {days} วัน ใน {len(short)} สาย (" + "; ".join(f"{_label(r)} {runs(r['missing'])}" for r in short) + ")")
    if no_truck:
        parts.append(f"{len(no_truck)} สายไม่พบรถ ({', '.join(_label(r) for r in no_truck)})")
    return {"empty": len(empty), "days": days, "no_truck": len(no_truck), "text": ("ยังไม่ครบ: " + " · ".join(parts)) if parts else ""}


def pick_trucks(people: dict, current: dict, booked: dict, vehicles: dict, month: str) -> dict:
    """{employee id: {id, vehicle_number}}: the truck already booked for the route this month (booked = {source_id: vehicle id}) when
    it has one, else the fleet's truck now (current)."""
    out = {}
    for eid, p in people.items():
        vid = booked.get(source_id(month, p.get("code") or f"id-{eid}"))
        if vid and vid in vehicles:
            out[eid] = {"id": vid, "vehicle_number": vehicles[vid].get("vehicle_number")}
        elif current.get(eid):
            out[eid] = current[eid]
    return out


def is_hq_month(existing: list[dict], hq_rows: int) -> bool:
    """A month booked from HQ's data: a dsales entry of it was not written here; or it has no dsales entries and driver_sales_monthly
    has rows for it. (After the owner replaced an HQ month every entry carries MARK: from then on it is a month of the daily sheets.)"""
    if existing:
        return any(MARK not in str(e.get("description") or "") for e in existing)
    return hq_rows > 0


def ended_month(today: date) -> str:
    """The pay month that ended most recently: on 02/12 and on 26/11 alike it is 2026-11 (26/10 - 25/11)."""
    cur = period_of(today)["month"]
    y, m = _add_month(int(cur[:4]), int(cur[5:7]), -1)
    return f"{y}-{m:02d}"


def last_day_typed(month: str, routes: list[dict]) -> bool:
    """The month's last day (the 25th) has money for nearly every route of the month (the routes with nothing typed count too)."""
    if not routes:
        return False
    end = period_bounds(month)[1].isoformat()
    have = sum(1 for r in routes if end in r["own_days"] or end in r["spare_days"])
    return have >= FULL_DAY_SHARE * len(routes)


def due(today: date, month: str, routes: list[dict]) -> bool:
    """May the job book this month now: it has ended, something is typed, and its 25th is in (or GRACE_DAYS have gone by)."""
    end = period_bounds(month)[1]
    if month < FIRST_MONTH or today <= end or not any(r["money"] > 0 for r in routes):
        return False
    return last_day_typed(month, routes) or (today - end).days >= GRACE_DAYS


def signature(es: list[dict]) -> dict:
    """{source_id: (revenue, truck)} of the entries to write."""
    return {e["source_id"]: (round(e["lines"][1]["credit"], 2), e["lines"][1].get("vehicle_id")) for e in es}


def booked_signature(existing: list[dict]) -> dict:
    """{source_id: (revenue, truck)} of the entries in the books (their 4100 lines). Two entries with one source_id add up, so a
    doubled month never looks the same as the figures."""
    out: dict = {}
    for e in existing:
        amt, vid = out.get(e["source_id"], (0.0, None))
        for ln in e.get("acc_lines") or []:
            if ln.get("account") == "4100":
                amt += _f(ln.get("credit")) - _f(ln.get("debit"))
                vid = vid or ln.get("vehicle_id")
        out[e["source_id"]] = (round(amt, 2), vid)
    return out


def booked_trucks(existing: list[dict]) -> dict:
    """{source_id: the truck on its lines} of the entries in the books."""
    out = {}
    for e in existing:
        vid = next((ln.get("vehicle_id") for ln in e.get("acc_lines") or [] if ln.get("vehicle_id")), None)
        if vid:
            out.setdefault(e["source_id"], vid)
    return out


def checklist_view(month: str, s: dict, today: date) -> Optional[dict]:
    """The checklist row's extra: {note, partial, rebook}. None for HQ's months (before FIRST_MONTH); a month not ended yet: only
    rebook False. Ended: what is not typed, whether the daily sheets changed since the month was booked."""
    if month < FIRST_MONTH:
        return None
    if today <= period_bounds(month)[1]:
        return {"note": None, "partial": False, "rebook": False}
    g = gaps(s["routes"])
    es = entries(month, s["routes"])
    notes = [g["text"]] if g["text"] else []
    if s["hq"]:
        notes.append("เดือนนี้ลงจากข้อมูล HQ — กด ลงยอดใหม่ เพื่อแทนด้วยยอดขายรายวัน")
    elif s["existing"] and booked_signature(s["existing"]) != signature(es):
        total = sum(e["lines"][1]["credit"] for e in es)
        notes.append(f"ยอดขายรายวันแก้หลังลงบัญชี (ตอนนี้ {total:,.2f} ฿) — กด ลงยอดใหม่")
    return {"note": " · ".join(notes) or None, "partial": bool(g["empty"]) and bool(s["existing"]), "rebook": True}


# ------------------------------------------------------------------ database
_lock = threading.Lock()


def _people() -> dict:
    return {e["id"]: e for e in supabase.select_all("employees", {"select": "id,code,full_name,nickname,branch,status,position", "order": "id.asc"})}


def _trucks(people: dict, month: str, existing: list[dict]) -> dict:
    """{employee id: {id, vehicle_number}}: the truck booked for the route this month already, else the truck whose main driver he is
    in the fleet list (matched by name within his branch, as the pay page and ยอดขายรายวัน do), else the truck HQ's last month had
    for his code."""
    from app.payroll import _norm, trucks_by_driver
    drivers = supabase.select_all("drivers", {"select": "id,name", "order": "id.asc"})
    vehicles = supabase.select_all("vehicles", {"select": "id,vehicle_number,main_driver_id,usage,branch,active", "order": "id.asc"})
    fleet = trucks_by_driver(drivers, vehicles)
    by_id = {v["id"]: v for v in vehicles}
    last: dict = {}
    for r in supabase.select_all("driver_sales_monthly", {"select": "month,code,vehicle_id", "month": f"lt.{month}", "order": "month.asc"}):
        if r.get("vehicle_id") in by_id:
            last[r["code"]] = by_id[r["vehicle_id"]]
    current = {}
    for eid, p in people.items():
        v = fleet.get((p.get("branch") or BRANCH, _norm(p.get("full_name")))) or last.get(p.get("code"))
        if v:
            current[eid] = {"id": v["id"], "vehicle_number": v.get("vehicle_number")}
    return pick_trucks(people, current, booked_trucks(existing), by_id, month)


def _existing(month: str) -> list[dict]:
    return supabase.select_all("acc_entries", {"select": "id,source_id,description,acc_lines(account,debit,credit,vehicle_id)", "source": f"eq.{SOURCE}",
                                               "source_id": f"like.dsales:{month}:*", "order": "id.asc"})


def app_months(months) -> set:
    """Of these months, the ones booked here (a dsales entry carries MARK): scripts/import_driver_sales.py leaves them alone unless
    --force."""
    return {m for m in months if any(MARK in str(e.get("description") or "") for e in supabase.select_all(
        "acc_entries", {"select": "description", "source": f"eq.{SOURCE}", "source_id": f"like.dsales:{m}:*", "order": "id.asc"}))}


def _hq_rows(month: str) -> int:
    return len(supabase.select("driver_sales_monthly", {"select": "id", "month": f"eq.{month}", "limit": "1"}))


def _read(month: str) -> dict:
    start, end = period_bounds(month)
    rows = supabase.select_all("route_driver_days", {"select": "employee_id,day,qty,money,spare,money_parts", "day": f"gte.{start.isoformat()}",
                                                     "and": f"(day.lte.{end.isoformat()})", "order": "id.asc"})
    people = _people()
    existing = _existing(month)
    out = summarize(month, rows, people, _trucks(people, month, existing), expected_routes(people))
    out.update(existing=existing, hq=is_hq_month(existing, _hq_rows(month)))
    return out


def _view(month: str, s: dict, *, written: bool, dry_run: bool, note: str = "") -> dict:
    es = entries(month, s["routes"])
    g = gaps(s["routes"])
    return {"month": month, "branch": BRANCH, "dry_run": dry_run, "written": written, "hq": s["hq"], "replaced": len(s["existing"]) if written else 0,
            "existing": len(s["existing"]), "total": round(sum(e["lines"][0]["debit"] for e in es), 2), "entries": len(es), "note": note,
            "gaps": g["text"], "not_booked": [_label(r) for r in s["routes"] if r["money"] <= 0],
            "routes": [{k: r[k] for k in ("code", "name", "nickname", "truck_no", "vehicle_id", "own_money", "spare_money", "money", "zong", "lod", "split")}
                       | {"own_days": len(r["own_days"]), "spare_days": len(r["spare_days"]), "spare_dates": r["spare_days"], "missing": r["missing"],
                          "blank_days": r["blank_days"]}
                       for r in s["routes"]],
            "skipped": s["skipped"]}


def book_month(branch: str, month: str, *, dry_run: bool = False, force: bool = False, today: Optional[date] = None) -> dict:
    """Book (or with dry_run only show) one company month of route sales. Refuses Kaeng Khoi, a month before FIRST_MONTH, a month not
    ended yet (unless dry_run), and -- unless force -- a month booked from HQ's data."""
    from app.service_plan import today_th
    _check_month(month)
    if branch != BRANCH:
        raise InvalidEntry("แก่งคอย: ยอดขายมาจากโปรแกรมขายและใบกำกับ CP — ไม่ได้ลงจากยอดขายรายวัน")
    if month < FIRST_MONTH:
        raise InvalidEntry("ยอดขายรายวันเริ่ม 26/10/2569 — เดือนก่อนหน้านั้นลงจากข้อมูล HQ แล้ว")
    _require()
    today = today or today_th()
    end = period_bounds(month)[1]
    with _lock:
        s = _read(month)
        if dry_run:
            return _view(month, s, written=False, dry_run=True)
        if today <= end:
            raise InvalidEntry(f"เดือนนี้ยังไม่จบ (ถึง {end.day:02d}/{end.month:02d}/{end.year + 543}) — ลงได้ตั้งแต่ 26/{end.month:02d}")
        if s["hq"] and not force:
            raise HqMonth("เดือนนี้ลงยอดขายสายรถจากข้อมูล HQ (ใบสรุปเงินเดือนคนขับ) แล้ว — แทนด้วยยอดจากยอดขายรายวันหรือไม่?")
        if not any(r["money"] > 0 for r in s["routes"]):
            raise InvalidEntry("ยังไม่มียอดขายรายวันของเดือนนี้")
        _write(month, entries(month, s["routes"]))
        return _view(month, s, written=True, dry_run=False)


def _drop(ids: list[str]) -> None:
    for i in range(0, len(ids), 100):
        supabase.delete("acc_entries", {"id": f"in.({','.join(ids[i:i + 100])})"})       # the lines go with their entry


def _write(month: str, es: list[dict]) -> None:
    """Replace the month's dsales entries: insert the new ones first, then delete the old ones by id. If the insert fails (half done),
    or the delete does, the new ones are taken back out -- the month keeps its old entries, never none, never both."""
    old = [e["id"] for e in _existing(month)]
    fresh = [{**e, "id": str(uuid.uuid4())} for e in es]
    new = [e["id"] for e in fresh]
    try:
        _insert_entries(fresh)
        _drop(old)
    except Exception:
        try:
            _drop(new)
        except Exception:
            logger.exception("route sales %s: could not take back the new entries", month)
        raise


def checklist(month: str, today: Optional[date] = None) -> Optional[dict]:
    """The checklist row's extra for the accounts page (accounting.report): see checklist_view."""
    from app.service_plan import today_th
    _check_month(month)
    today = today or today_th()
    if month < FIRST_MONTH or today <= period_bounds(month)[1]:
        return checklist_view(month, {}, today)
    return checklist_view(month, _read(month), today)


_auto = {"at": 0.0}


def auto_book(today: Optional[date] = None) -> Optional[dict]:
    """The background job (mgr_jobs.tick, at most once an hour): book the pay month that has just ended once it is in, and re-book it
    while its typed figures (or a route's missing truck) still change. A month booked from HQ's data is left alone. Never raises."""
    if _auto["at"] and time.monotonic() - _auto["at"] < CHECK_EVERY:
        return None
    _auto["at"] = time.monotonic()
    try:
        from app.accounting import has_v41
        from app.service_plan import today_th
        if not has_v41():
            return None
        today = today or today_th()
        month = ended_month(today)
        if month < FIRST_MONTH:
            return None
        with _lock:
            s = _read(month)
            if s["hq"] or not due(today, month, s["routes"]):
                return None
            es = entries(month, s["routes"])
            if booked_signature(s["existing"]) == signature(es):
                return None                                              # already booked with these very figures
            _write(month, es)
            g = gaps(s["routes"])
            logger.info("route sales %s booked: %d routes%s", month, len(es), f" ({g['text']})" if g["text"] else "")
            return _view(month, s, written=True, dry_run=False)
    except Exception:
        logger.exception("route sales auto-book failed")
        return None
