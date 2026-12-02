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

WHICH MONTH IS WHOSE: a month that HQ's data booked (driver_sales_monthly has rows for it, or a dsales entry of it does not carry
MARK) is never replaced by the daily sheets unless forced (the owner's button, after a confirm): the months up to 2026-10 stay as
the owner has seen them. A month booked here is replaced whole on every run (delete dsales:YYYY-MM:* then insert), so a re-run or a
late correction never doubles. scripts/import_driver_sales.py leaves a month booked here alone unless given --force.

WHEN: mgr_jobs.tick -> auto_book() books the pay month that has just ended once its last day (the 25th) is typed for nearly every
route (home.FULL_DAY_SHARE), or GRACE_DAYS after it ended whatever is typed; until the next month ends it re-books that month when the
typed figures change. The owner's button on the checklist row re-books any month (POST /api/accounts/route-sales).

KAENG KHOI is not booked here: its route truck (หนึ่ง ชื่นชม) is typed on the same page for his pay, but Kaeng Khoi's revenue comes
from its sales program and the CP tax invoices (acc_sales / acc_cp_invoice) -- booking his days too would count them twice.

summarize(), entry(), entries(), is_hq_month(), ended_month(), last_day_typed() and due() are pure and unit-tested.
"""
import logging
import re
import threading
import time
from datetime import date, timedelta
from typing import Optional

from app import supabase
from app.accounting import InvalidEntry, _add_month, _insert_entries, _require, period_bounds, period_of

logger = logging.getLogger("vehicle_tracker.acc_route_sales")

BRANCH = "สระบุรี"
SOURCE = "driver_sales"
FEED = "route_sales"
FIRST_MONTH = "2026-11"          # route_driver_days starts on 26/10/2026, the first day of this pay month
MARK = "จากยอดขายรายวัน"          # in every description written here: tells a month booked here from a month booked from HQ's data
GRACE_DAYS = 7                   # after this many days past the 25th the month is booked with whatever is typed
FULL_DAY_SHARE = 0.9             # the 25th counts as typed once this share of the month's routes has it (as home.FULL_DAY_SHARE)
CHECK_EVERY = 3600.0             # the background job looks once an hour


class HqMonth(InvalidEntry):
    """The month was booked from HQ's data: replacing it needs the owner's confirm (force)."""


def source_id(month: str, code: str) -> str:
    return f"dsales:{month}:{code}"


def _dm(d: str) -> str:
    return f"{d[8:10]}/{d[5:7]}"


def _f(v) -> float:
    try:
        return float(v or 0)
    except (TypeError, ValueError):
        return 0.0


def _check_month(month: str) -> None:
    if not re.fullmatch(r"20\d\d-(0[1-9]|1[0-2])", str(month or "")):
        raise InvalidEntry("เดือนไม่ถูกต้อง")


# ------------------------------------------------------------------ pure
def summarize(month: str, rows: list[dict], people: dict, trucks: dict) -> dict:
    """route_driver_days rows of the month -> one route per Saraburi driver who has rows.
    people = {employee id: {code, full_name, nickname, branch}}; trucks = {employee id: {id, vehicle_number}} (the truck he drives).
    -> {routes: [...], skipped: [{name, branch, money, why}]}. A route: own days / money, the stand-in days (dates) and their money,
    the dates with no row at all, ซอง / หลอด baht for the split routes, money = everything sold on the route that month."""
    start, end = period_bounds(month)
    days = [(start + timedelta(days=i)).isoformat() for i in range((end - start).days + 1)]
    acc: dict = {}
    skipped: dict = {}
    for r in rows:
        day = str(r.get("day") or "")[:10]
        if day not in days:
            continue
        p = people.get(r.get("employee_id"))
        if not p or (p.get("branch") or BRANCH) != BRANCH:
            who = (p or {}).get("full_name") or str(r.get("employee_id"))
            s = skipped.setdefault(r.get("employee_id"), {"name": who, "branch": (p or {}).get("branch"), "money": 0.0,
                                                          "why": "แก่งคอย: ยอดขายมาจากโปรแกรมขาย / ใบกำกับ CP ไม่ลงซ้ำ" if p else "ไม่พบพนักงาน"})
            s["money"] = round(s["money"] + _f(r.get("money")), 2)
            continue
        has = r.get("money") is not None or bool(r.get("qty")) or bool(r.get("spare"))
        if not has:
            continue
        a = acc.setdefault(r["employee_id"], {"employee_id": r["employee_id"], "code": p.get("code") or "", "name": p.get("full_name") or "",
                                              "nickname": p.get("nickname") or "", "own_days": [], "spare_days": [], "own_money": 0.0,
                                              "spare_money": 0.0, "zong": 0.0, "lod": 0.0, "split": False})
        m = _f(r.get("money"))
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
    out = []
    for a in acc.values():
        t = trucks.get(a["employee_id"]) or {}
        seen = set(a["own_days"]) | set(a["spare_days"])
        a.update(own_days=sorted(a["own_days"]), spare_days=sorted(a["spare_days"]), missing=[d for d in days if d not in seen],
                 own_money=round(a["own_money"], 2), spare_money=round(a["spare_money"], 2), zong=round(a["zong"], 2), lod=round(a["lod"], 2),
                 money=round(a["own_money"] + a["spare_money"], 2), vehicle_id=t.get("id"), truck_no=t.get("vehicle_number"))
        out.append(a)
    num = lambda a: (not a["truck_no"], int(a["truck_no"]) if str(a["truck_no"] or "").isdigit() else 999, a["code"])  # noqa: E731
    return {"routes": sorted(out, key=num), "skipped": list(skipped.values())}


def entry(month: str, route: dict) -> Optional[dict]:
    """One route's month -> the ledger entry (None when it sold nothing)."""
    amt = round(route["money"], 2)
    if amt <= 0 or not route.get("code"):
        return None
    y, m = int(month[:4]), int(month[5:7])
    start, end = period_bounds(month)
    lab = f"#{route['truck_no']} " if route.get("truck_no") else ""
    bits = [f"ขับเอง {len(route['own_days'])} วัน {route['own_money']:,.0f}"]
    if route["spare_days"]:
        bits.append(f"สำรองขับ {len(route['spare_days'])} วัน ({', '.join(_dm(d) for d in route['spare_days'])}) {route['spare_money']:,.0f}")
    text = f"ยอดขายสายรถ {lab}{route['name']} {m:02d}/{y + 543} · {MARK} {start.day:02d}/{start.month:02d}-{end.day:02d}/{end.month:02d}: " + " + ".join(bits)
    if route["spare_days"]:
        text += f" = {amt:,.0f}"
    if route.get("split"):
        text += f" · ซอง {route['zong']:,.0f} + หลอด {route['lod']:,.0f}"
    if route["missing"]:
        text += f" · ไม่มียอด {len(route['missing'])} วัน ({', '.join(_dm(d) for d in route['missing'])})"
    if not route.get("vehicle_id"):
        text += " · ไม่พบรถของสายนี้"
    ln = lambda a, d, c: {"account": a, "debit": d, "credit": c, "branch": BRANCH, "vehicle_id": route.get("vehicle_id"), "machine_id": None, "memo": None}  # noqa: E731
    return {"entry_date": date(y, m, 25).isoformat(), "branch": BRANCH, "source": SOURCE, "source_id": source_id(month, route["code"]),
            "party": f"สายรถ {lab}{route['name']}"[:100], "doc_type": "receipt", "doc_no": None, "description": text,
            "lines": [ln("1200", amt, 0.0), ln("4100", 0.0, amt)]}


def entries(month: str, routes: list[dict]) -> list[dict]:
    return [e for e in (entry(month, r) for r in routes) if e]


def is_hq_month(existing: list[dict], hq_rows: int) -> bool:
    """A month booked from HQ's data: driver_sales_monthly has rows for it, or a dsales entry of it was not written here."""
    return hq_rows > 0 or any(MARK not in str(e.get("description") or "") for e in existing)


def ended_month(today: date) -> str:
    """The pay month that ended most recently: on 02/12 and on 26/11 alike it is 2026-11 (26/10 - 25/11)."""
    cur = period_of(today)["month"]
    y, m = _add_month(int(cur[:4]), int(cur[5:7]), -1)
    return f"{y}-{m:02d}"


def last_day_typed(month: str, routes: list[dict]) -> bool:
    """The month's last day (the 25th) has a row for nearly every route of the month."""
    if not routes:
        return False
    end = period_bounds(month)[1].isoformat()
    have = sum(1 for r in routes if end in r["own_days"] or end in r["spare_days"])
    return have >= FULL_DAY_SHARE * len(routes)


def due(today: date, month: str, routes: list[dict]) -> bool:
    """May the job book this month now: it has ended, and its 25th is typed (or GRACE_DAYS have gone by)."""
    end = period_bounds(month)[1]
    if month < FIRST_MONTH or today <= end or not routes:
        return False
    return last_day_typed(month, routes) or (today - end).days >= GRACE_DAYS


def booked_amounts(existing: list[dict]) -> dict:
    """{source_id: revenue} of the entries already in the books (their 4100 credit)."""
    return {e["source_id"]: round(sum(_f(ln.get("credit")) - _f(ln.get("debit")) for ln in e.get("acc_lines") or [] if ln.get("account") == "4100"), 2)
            for e in existing}


# ------------------------------------------------------------------ database
_lock = threading.Lock()


def _people() -> dict:
    return {e["id"]: e for e in supabase.select_all("employees", {"select": "id,code,full_name,nickname,branch", "order": "id.asc"})}


def _trucks(people: dict, month: str) -> dict:
    """{employee id: {id, vehicle_number}}: the truck whose main driver he is in the fleet list (matched by name within his branch, as
    the pay page and ยอดขายรายวัน do); when the fleet has none, the truck HQ's last month had for his code."""
    from app.payroll import _norm, trucks_by_driver
    drivers = supabase.select_all("drivers", {"select": "id,name", "order": "id.asc"})
    vehicles = supabase.select_all("vehicles", {"select": "id,vehicle_number,main_driver_id,usage,branch,active", "order": "id.asc"})
    fleet = trucks_by_driver(drivers, vehicles)
    by_id = {v["id"]: v for v in vehicles}
    last: dict = {}
    for r in supabase.select_all("driver_sales_monthly", {"select": "month,code,vehicle_id", "month": f"lt.{month}", "order": "month.asc"}):
        if r.get("vehicle_id") in by_id:
            last[r["code"]] = by_id[r["vehicle_id"]]
    out = {}
    for eid, p in people.items():
        v = fleet.get((p.get("branch") or BRANCH, _norm(p.get("full_name")))) or last.get(p.get("code"))
        if v:
            out[eid] = {"id": v["id"], "vehicle_number": v.get("vehicle_number")}
    return out


def _existing(month: str) -> list[dict]:
    return supabase.select_all("acc_entries", {"select": "id,source_id,description,acc_lines(account,debit,credit)", "source": f"eq.{SOURCE}",
                                               "source_id": f"like.dsales:{month}:*", "order": "id.asc"})


def _hq_rows(month: str) -> int:
    return len(supabase.select("driver_sales_monthly", {"select": "id", "month": f"eq.{month}", "limit": "1"}))


def _read(month: str) -> dict:
    start, end = period_bounds(month)
    rows = supabase.select_all("route_driver_days", {"select": "employee_id,day,qty,money,spare,money_parts", "day": f"gte.{start.isoformat()}",
                                                     "and": f"(day.lte.{end.isoformat()})", "order": "id.asc"})
    people = _people()
    out = summarize(month, rows, people, _trucks(people, month))
    existing = _existing(month)
    out.update(existing=existing, hq=is_hq_month(existing, _hq_rows(month)))
    return out


def _view(month: str, s: dict, *, written: bool, dry_run: bool, note: str = "") -> dict:
    es = entries(month, s["routes"])
    return {"month": month, "branch": BRANCH, "dry_run": dry_run, "written": written, "hq": s["hq"], "replaced": len(s["existing"]) if written else 0,
            "existing": len(s["existing"]), "total": round(sum(e["lines"][0]["debit"] for e in es), 2), "entries": len(es), "note": note,
            "routes": [{k: r[k] for k in ("code", "name", "nickname", "truck_no", "vehicle_id", "own_money", "spare_money", "money", "zong", "lod", "split")}
                       | {"own_days": len(r["own_days"]), "spare_days": len(r["spare_days"]), "spare_dates": r["spare_days"], "missing": r["missing"]}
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
        if not s["routes"]:
            raise InvalidEntry("ยังไม่มียอดขายรายวันของเดือนนี้")
        _write(month, entries(month, s["routes"]))
        return _view(month, s, written=True, dry_run=False)


def _write(month: str, es: list[dict]) -> None:
    supabase.delete("acc_entries", {"source": f"eq.{SOURCE}", "source_id": f"like.dsales:{month}:*"})
    _insert_entries(es)


_auto = {"at": 0.0}


def auto_book(today: Optional[date] = None) -> Optional[dict]:
    """The background job (mgr_jobs.tick, at most once an hour): book the pay month that has just ended once it is in, and re-book it
    while its typed figures still change. A month booked from HQ's data is left alone. Never raises."""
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
            if booked_amounts(s["existing"]) == {e["source_id"]: e["lines"][1]["credit"] for e in es}:
                return None                                              # already booked with these very figures
            _write(month, es)
            logger.info("route sales %s booked: %d routes", month, len(es))
            return _view(month, s, written=True, dry_run=False)
    except Exception:
        logger.exception("route sales auto-book failed")
        return None
