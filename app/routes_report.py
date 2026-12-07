"""
รถสาย (#routes): Saraburi's delivery routes, one truck per row, month by month.

Per truck per company month:
  sales    gross route sales
  fuel     card fuel (PT + Bangchak, VAT included) + cash fuel
  pay      driver pay (wage + commission + bag pay + attendance bonus)
  repairs  everything else booked on the truck that month (repairs, tyres, parts) -- not fuel
  profit   sales - fuel - pay - repairs: what the route brings in before the ice itself is paid for
  km       from GPS / odometer readings (acc_docs.km_rate), when the truck has them

TWO SOURCES, never both for one month:
  up to 10/2569  HQ's monthly workbook (driver_sales_monthly, scripts/import_driver_sales.py), kept as it was.
  from 11/2569   IceBox's own data (owner, 7 Dec 2026: "build it from IceBox's own data"), icebox_rows():
                 sales  = the month's booked route sales (acc_route_sales: ยอดขายรายวัน, own days + stand-in days -- owner: keep the
                          stand-in days on the truck; their wage is not), already gross: nothing is added back;
                 card   = the card-fuel entries on the truck, a stand-in's fills (":sub") included -- HQ's rule;
                 cash   = the confirmed cash-fuel lines; a route driver's fill in another truck goes to his own route's truck
                          (owner: "yes", as HQ and the pay rules do), anyone else's stays on the truck filled;
                 pay    = the closed payroll's route drivers (pay_closing_lines form drv, DRV-A..E): wage + commission + bag + bonus.
HQ months: "ครบ" when both stations' fuel is known truck by truck and the cash fuel too; "ไม่มีน้ำมันเงินสด" when only the cash is
missing (small); "ประมาณ" when the fuel per truck was split from a month total by weight; otherwise "short", shown but not ranked.
IceBox months: the first thing still missing names the month (รอใบน้ำมันบัตร / ค่าแรงยังไม่ปิด: not ranked; น้ำมันเงินสดยังไม่ครบ /
ยอดขายยังไม่ครบ: ranked, said so); issues lists every one.

summarize() and icebox_rows() are pure and unit-tested; report() reads the database.
"""
from datetime import date
from typing import Optional

NOT_REPAIRS = ("6120", "6130")          # fuel: already counted


def month_range(month: str) -> tuple[date, date]:
    y, m = (int(x) for x in month.split("-"))
    py, pm = (y - 1, 12) if m == 1 else (y, m - 1)
    return date(py, pm, 26), date(y, m, 25)


def summarize(rows: list[dict], repairs: dict, km: dict, vehicles: dict, current: dict, overrides: Optional[dict] = None) -> dict:
    """rows = driver_sales_monthly (and icebox_rows, the same shape); repairs = {(month, vehicle_id): baht}; km = {(month, vehicle_id): km};
    vehicles = {id: vehicle}; current = {vehicle_id: today's driver name}; overrides = {month: {status, issues}} for the IceBox months."""
    overrides = overrides or {}
    months: dict = {}
    trucks: dict = {}
    for r in rows:
        vid, m = r.get("vehicle_id"), r["month"]
        ms = months.setdefault(m, {"month": m, "complete": True, "cash": False, "estimated": False})
        ms["complete"] = ms["complete"] and bool(r.get("fuel_complete"))
        ms["estimated"] = ms["estimated"] or bool(r.get("fuel_estimated"))
        ms["cash"] = ms["cash"] or r.get("fuel_cash") is not None
        if not vid:
            continue
        v = vehicles.get(vid, {})
        t = trucks.setdefault(vid, {"vehicle_id": vid, "number": v.get("vehicle_number"), "plate": v.get("plate_number"),
                                    "driver_now": current.get(vid), "months": {}})
        x = t["months"].setdefault(m, {"sales": 0.0, "written": 0.0, "fuel": 0.0, "pay": 0.0, "drivers": [], "days": 0.0, "bags": 0.0, "notes": []})
        x["sales"] += float(r.get("gross_sales") or r.get("sales_written") or 0)
        x["written"] += float(r.get("sales_written") or 0)
        x["fuel"] += float(r.get("fuel_card") or 0) + float(r.get("fuel_cash") or 0)
        x["pay"] += float(r.get("total_pay") or 0)
        x["days"] = max(x["days"], float(r.get("days") or 0))
        x["bags"] += float(r.get("bags") or 0)
        if float(r.get("sales_written") or 0) or float(r.get("days") or 0):
            x["drivers"].append(r.get("name"))
        if r.get("note"):
            x["notes"].append(r["note"])
    for m, ms in months.items():
        ms["status"] = ("est" if ms["estimated"] else "ok" if ms["cash"] else "no_cash") if ms["complete"] else "short"
        ms["source"] = "icebox" if m in overrides else "hq"
        ms["issues"] = []
        if m in overrides:
            ms["status"], ms["issues"] = overrides[m]["status"], overrides[m].get("issues") or []
    for vid, t in trucks.items():
        for m, x in t["months"].items():
            x["repairs"] = round(repairs.get((m, vid), 0.0), 2)
            x["km"] = km.get((m, vid))
            x["profit"] = round(x["sales"] - x["fuel"] - x["pay"] - x["repairs"], 2)
            x["margin"] = round(x["profit"] / x["sales"], 4) if x["sales"] else None
            x["per_fuel"] = round(x["sales"] / x["fuel"], 2) if x["fuel"] else None
            x["fuel_per_km"] = round(x["fuel"] / x["km"], 2) if x.get("km") else None
            for k in ("sales", "written", "fuel", "pay"):
                x[k] = round(x[k], 2)
    return {"months": sorted(months.values(), key=lambda ms: ms["month"]),
            "trucks": sorted(trucks.values(), key=lambda t: (len(str(t["number"])) > 3, str(t["number"]).zfill(4)))}


APP_FROM = "2026-11"                    # = acc_route_sales.FIRST_MONTH: route_driver_days starts on 26/10/2026
ROUTE_PAY_GROUPS = ("DRV-A", "DRV-B", "DRV-C", "DRV-D", "DRV-E")      # the route drivers (DRV-F = หน้าโรง drivers: not on a truck)
ISSUES = [("short", "รอใบน้ำมันบัตร"), ("pay", "ค่าแรงยังไม่ปิด"), ("est", "น้ำมันบัตรเป็นค่าประมาณ"), ("cash_part", "น้ำมันเงินสดยังไม่ครบ"),
          ("sales_gap", "ยอดขายยังไม่ครบ")]                              # most serious first: the first one found names the month


def _dm(iso: str) -> str:
    return f"{iso[8:10]}/{iso[5:7]}"


def _key(name) -> str:
    return "".join(str(name or "").split())


def icebox_rows(month: str, routes: list[dict], card: dict, cash: dict, pay: dict, *, pay_closed: bool, route_until: Optional[dict] = None,
                today: Optional[date] = None) -> tuple[list[dict], dict]:
    """One month from IceBox's own data -> (rows shaped like driver_sales_monthly, {status, issues}).
    routes = acc_route_sales.summarize()["routes"] (code, name, vehicle_id, own/spare money and days, missing days);
    card = payroll.card_fuel_view(); cash = payroll.cash_fuel_view(); pay = {employee code: baht} (DRV-A..E of the closed month);
    route_until = {employee id: last day on the route} (a route that ended mid-month: its later days are not missing sales)."""
    route_until = route_until or {}
    by_vehicle: dict = {}
    for r in routes:
        if r.get("vehicle_id") and r["money"] > 0:
            by_vehicle.setdefault(r["vehicle_id"], []).append(r)
    # cash fuel: a route driver's fill in another truck goes to his own route's truck (not on a day he was ticked สำรองขับ: he did not
    # drive his route that day); anyone else's fill stays on the truck filled
    own = {_key(r["name"]): r for r in routes if r.get("vehicle_id") and r["money"] > 0}
    cash_to: dict = {}
    for vid, lines in ((cash or {}).get("lines") or {}).items():
        for ln in lines:
            r = own.get(_key(ln.get("driver_name")))
            to = r["vehicle_id"] if r and ln.get("day") not in set(r.get("spare_days") or []) else vid
            cash_to[to] = round(cash_to.get(to, 0.0) + float(ln.get("amount") or 0), 2)
    card_by = {vid: round(float(((card or {}).get("by_vehicle") or {}).get(vid) or 0) + float(((card or {}).get("stand_in") or {}).get(vid) or 0), 2)
               for vid in by_vehicle}
    rows, gaps = [], []
    for vid, rs in by_vehicle.items():
        total = sum(r["money"] for r in rs)
        for r in rs:                                       # two routes on one truck in a month: its fuel split by their sales
            share = r["money"] / total if total else 1 / len(rs)
            until = route_until.get(r.get("employee_id"))
            missing = [d for d in r.get("missing") or [] if not (until and d > until)]
            if today:
                missing = [d for d in missing if d <= today.isoformat()]
            note = ""
            if until and any(d > until for d in r.get("missing") or []):
                note = f"ขับสายถึง {_dm(until)}"
            if missing:
                gaps.append(r)
                note = " · ".join(x for x in (note, f"ไม่มียอด {len(missing)} วัน") if x)
            rows.append({"month": month, "vehicle_id": vid, "code": r.get("code"), "name": r.get("name"),
                         "gross_sales": round(r["money"], 2), "sales_written": round(r["own_money"], 2),
                         "fuel_card": round(card_by.get(vid, 0.0) * share, 2), "fuel_cash": round(cash_to.get(vid, 0.0) * share, 2),
                         "total_pay": round(float(pay.get(r.get("code")) or 0), 2), "days": len(r.get("own_days") or []), "bags": 0,
                         "fuel_complete": True, "fuel_estimated": False, "note": note})
    lack = ((card or {}).get("lack_by_branch") or {}).get("สระบุรี") or []
    halves = ((cash or {}).get("halves") or {})
    found = {
        "short": f"ยังไม่มีใบ {', '.join(lack)}" if lack else "",
        "pay": "" if pay_closed else "ยังไม่ได้ปิดเงินเดือนคนขับเดือนนี้ (หน้าเงินเดือน)",
        "est": f"ประมาณ: {', '.join((card or {}).get('estimated') or [])}" if (card or {}).get("estimated") else "",
        "cash_part": "" if halves and all(h.get("state") == "ok" for h in halves.values()) else
                     "งวด " + " / ".join(f"{k}: {'ยังไม่ยืนยัน' if h.get('state') == 'pending' else 'ยังไม่มี'}" for k, h in sorted(halves.items())
                                         if h.get("state") != "ok") if halves else "ยังไม่มีน้ำมันเงินสด",
        "sales_gap": "; ".join(f"#{r.get('truck_no') or '?'} {r['name'].split(' ')[0]}" for r in gaps),
    }
    issues = [f"{label}: {found[k]}" for k, label in ISSUES if found[k]]
    status = next((k for k, _ in ISSUES if found[k]), "ok")
    return rows, {"status": status, "issues": issues}


def _icebox_month(month: str, today: date) -> tuple[list[dict], dict]:
    from app import acc_route_sales, payroll, supabase
    s = acc_route_sales._read(month)
    card = payroll.card_fuel_view(supabase.select_all("acc_entries", {"select": payroll.SELECTS["acc_entries"], "source": "eq.card_fuel",
                                                                      "source_id": f"like.fuel:*:{month}:*", "order": "id.asc"}))
    cash = payroll.cash_fuel_view(supabase.select_all("cash_fuel_lines", {"select": payroll.SELECTS["cash_fuel_lines"], "branch": "eq.สระบุรี",
                                                                         "month": f"eq.{month}", "order": "id.asc"}))
    closing = supabase.select("pay_closings", {"select": "month,status", "month": f"eq.{month}", "limit": "1"})
    closed = bool(closing) and closing[0].get("status") == "closed"
    pay: dict = {}
    if closed:
        for ln in supabase.select_all("pay_closing_lines", {"select": "code,pay_group,wage,commission,bag,bonus", "month": f"eq.{month}",
                                                            "form": "eq.drv", "branch": "eq.สระบุรี", "order": "code.asc"}):
            if ln.get("pay_group") in ROUTE_PAY_GROUPS:
                pay[ln["code"]] = pay.get(ln["code"], 0.0) + sum(float(ln.get(k) or 0) for k in ("wage", "commission", "bag", "bonus"))
    ids = [r["employee_id"] for r in s["routes"] if r.get("employee_id")]
    until = {}
    if ids:
        for rule in supabase.select_all("employee_pay_rules", {"select": "employee_id,route_until", "employee_id": f"in.({','.join(ids)})",
                                                               "order": "employee_id.asc"}):
            if rule.get("route_until"):
                until[rule["employee_id"]] = str(rule["route_until"])[:10]
    return icebox_rows(month, s["routes"], card, cash, pay, pay_closed=closed, route_until=until, today=today)


def report() -> dict:
    from app import supabase
    from app.acc_docs import km_rate
    from app import acc_route_sales, mgr
    today = mgr.today_th()
    rows = [r for r in supabase.select_all("driver_sales_monthly", {"select": "*", "order": "id.asc"}) if r["month"] < APP_FROM]
    overrides: dict = {}
    m = APP_FROM
    while m <= acc_route_sales.ended_month(today):         # the IceBox months that have ended (sales booked or not yet)
        got, ov = _icebox_month(m, today)
        if got:
            rows += got
            overrides[m] = ov
        y, mo = int(m[:4]), int(m[5:7])
        m = f"{y + (mo == 12)}-{1 if mo == 12 else mo + 1:02d}"
    vehicles = {v["id"]: v for v in supabase.select_all("vehicles", {"select": "id,vehicle_number,plate_number,branch,main_driver_id", "order": "id.asc"})}
    drivers = {d["id"]: d["name"] for d in supabase.select_all("drivers", {"select": "id,name", "order": "id.asc"})}
    current = {vid: drivers.get(v.get("main_driver_id")) for vid, v in vehicles.items() if v.get("main_driver_id")}
    vids = sorted({r["vehicle_id"] for r in rows if r.get("vehicle_id")})
    months = sorted({r["month"] for r in rows})
    note = (f"ตั้งแต่ {APP_FROM[5:7]}/{int(APP_FROM[:4]) + 543} คิดจากข้อมูลใน IceBox เอง (ยอดขายรายวัน · น้ำมันบัตร · น้ำมันเงินสด · เงินเดือนที่ปิดแล้ว)"
            " — ยอดขายรวมวันที่คนอื่นขับแทน ค่าแรงคนขับแทนไม่รวม · ก่อนนั้นจากไฟล์ HQ · ต.ค. 69 ไฟล์ HQ ไม่มีน้ำมันเงินสด รถเล็กกำไรสูงไปราว 27,500")
    if not months:
        return {"months": [], "trucks": [], "note": note}
    first, last = month_range(months[0])[0], month_range(months[-1])[1]
    repairs: dict = {}
    entries = {e["id"]: e["entry_date"] for e in supabase.select_all("acc_entries", {"select": "id,entry_date", "entry_date": f"gte.{first.isoformat()}",
                                                                                    "and": f"(entry_date.lte.{last.isoformat()})", "order": "id.asc"})}
    exp = {a["code"] for a in supabase.select_all("acc_accounts", {"select": "code,kind", "order": "code.asc"}) if a["kind"] == "expense"} - set(NOT_REPAIRS)
    for i in range(0, len(vids), 50):
        for ln in supabase.select_all("acc_lines", {"select": "entry_id,account,debit,credit,vehicle_id", "vehicle_id": f"in.({','.join(vids[i:i + 50])})", "order": "id.asc"}):
            d = entries.get(ln["entry_id"])
            if not d or ln["account"] not in exp:
                continue
            dd = date.fromisoformat(d)
            m = f"{dd.year}-{dd.month:02d}" if dd.day <= 25 else (f"{dd.year + 1}-01" if dd.month == 12 else f"{dd.year}-{dd.month + 1:02d}")
            repairs[(m, ln["vehicle_id"])] = repairs.get((m, ln["vehicle_id"]), 0.0) + float(ln["debit"]) - float(ln["credit"])
    readings = supabase.select_all("km_readings", {"select": "vehicle_id,kind,start_date,end_date,km", "order": "id.asc"}) if vids else []
    km: dict = {}
    for vid in vids:
        mine = [r for r in readings if r["vehicle_id"] == vid]
        if not mine:
            continue
        for m in months:
            s, e = month_range(m)
            rate, _ = km_rate(mine, s, e)
            if rate:
                km[(m, vid)] = round(rate * ((e - s).days + 1))
    return summarize(rows, repairs, km, vehicles, current, overrides) | {"note": note}

