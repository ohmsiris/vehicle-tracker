"""
How far each truck drove and what fuel it used, by pay month (owner, 29 Dec 2026: "put the mileage on icebox").

Shown on the truck's page (กม. และน้ำมัน รายเดือน) and, for the odometers read from fuel bill photos, confirmed on จดเลขไมล์.
Two sources of km, never a guess:
  gps   the month's trips (view truck_gps_months); km per litre = those km / every litre filled in the days the GPS covers
  bill  the odometer the driver wrote on the fuel bills (fuel_fills.odometer_km): last - first of the month; the litres are those filled
        AFTER the first reading up to and including the last
A truck with neither says so. Fuel bought elsewhere in the month (PT, cash) has no litres in IceBox: km per litre is then not worked out.
fuel_fills is not the books: the money is booked from the station's file.

A figure an AI read from a photo stays pending until the owner confirms it (hard rule). Confirming a truck's month sends its latest
figure to km_readings, so แผนซ่อมบำรุง counts from it; the rest stay here.
"""
import logging
from datetime import date
from typing import Optional

from app import supabase
from app.attendance import month_range, pay_month_of
from app.service_plan import InvalidPlan, _date, _int, _uuid, today_th

logger = logging.getLogger("truck_km")

KM_NOTE = "เลขไมล์บนบิลน้ำมัน"
MONTHS_SHOWN = 13
SHORT_DAYS = 14                    # a span this short (or shorter) is only a rough km per litre


def _f(v) -> float:
    return float(v or 0)


def _order(fills: list[dict]) -> list[dict]:
    return sorted(fills, key=lambda x: (str(x["day"])[:10], x.get("seq") or 0, x.get("id") or 0))


def month_row(month: str, fills: list[dict], gps: Optional[dict], other_baht: float = 0.0, *, today: Optional[date] = None) -> dict:
    """One truck's month. Pure. fills = its fuel_fills of the month; gps = its truck_gps_months row; other_baht = fuel bought elsewhere.
    open = the month has not ended; partial = the km cover only since..until, not the whole month."""
    start, end = month_range(month)
    fills = _order(fills)
    out = {"month": month, "start": start.isoformat(), "end": end.isoformat(), "km": None, "source": None, "since": None, "until": None,
           "fills": len(fills), "litres": round(sum(_f(x.get("litres")) for x in fills), 3), "baht": round(sum(_f(x["baht"]) for x in fills), 2),
           "other_baht": round(other_baht, 2), "km_per_litre": None, "baht_per_km": None, "pending": False, "rough": False, "problem": None,
           "open": (today or today_th()) <= end, "partial": False}
    window: list[dict] = []
    if gps and _f(gps.get("km")) > 0:
        since = max(start.isoformat(), str(gps.get("gps_from") or start)[:10])
        out.update(km=round(_f(gps["km"]), 1), source="gps", since=since, until=str(gps["last_day"])[:10], partial=since > start.isoformat())
        window = [x for x in fills if str(x["day"])[:10] >= since]
    else:
        read = [x for x in fills if x.get("odometer_km") and x.get("odo_state") != "no"]
        kms = [x["odometer_km"] for x in read]
        if len(read) >= 2 and kms == sorted(kms) and kms[-1] > kms[0]:
            first, last = fills.index(read[0]), fills.index(read[-1])
            window = fills[first + 1:last + 1]
            out.update(km=float(kms[-1] - kms[0]), source="bill", since=str(read[0]["day"])[:10], until=str(read[-1]["day"])[:10],
                       km_from=kms[0], km_to=kms[-1], partial=True, pending=any(x["odo_state"] == "pending" for x in read))
            out["rough"] = (date.fromisoformat(out["until"]) - date.fromisoformat(out["since"])).days <= SHORT_DAYS
        elif len(read) >= 2:
            out["problem"] = "เลขไมล์บนบิลไม่เรียงตามวัน"
    litres = sum(_f(x.get("litres")) for x in window)
    if out["km"] and litres and not other_baht and all(x.get("litres") for x in window):
        out["window_litres"] = round(litres, 3)
        out["km_per_litre"] = round(out["km"] / litres, 2)
        out["baht_per_km"] = round(sum(_f(x["baht"]) for x in window) / out["km"], 2)
    return out


def truck_months(vehicle_id: str) -> dict:
    """The truck page's card: the last months with GPS km or fills, newest first."""
    _uuid(vehicle_id, "รถ")
    who = {"vehicle_id": f"eq.{vehicle_id}"}
    try:
        fills = supabase.select_all("fuel_fills", {"select": "*", **who, "order": "id.asc"})
        gps = {r["month"]: r for r in supabase.select_all("truck_gps_months", {"select": "*", **who, "order": "month.asc"})}
    except supabase.SupabaseError:
        logger.exception("truck_km: fuel_fills / truck_gps_months cannot be read (schema_v149.sql not run yet?)")
        return {"ready": False, "months": []}
    by: dict = {}
    for x in fills:
        by.setdefault(x["month"], []).append(x)
    months = sorted(set(by) | set(gps), reverse=True)[:MONTHS_SHOWN]
    other = other_fuel(vehicle_id, [m for m in months if m in by])
    return {"ready": True, "months": [month_row(m, by.get(m, []), gps.get(m), other.get(m, 0.0)) for m in months]}


def other_fuel(vehicle_id: str, months: list[str]) -> dict:
    """{month: baht} of the truck's booked fuel that is not Bangchak card fuel (PT and cash). A stand-in's Bangchak fill is booked on
    the route's truck, not the truck filled, so Bangchak entries are never looked at here."""
    if not months:
        return {}
    first, last = month_range(min(months))[0], month_range(max(months))[1]
    lines = supabase.select_all("acc_lines", {"select": "id,account,debit,credit,entry:acc_entries!inner(entry_date,source_id)", "vehicle_id": f"eq.{vehicle_id}",
                                              "account": "in.(6120,6130,1400)", "entry.entry_date": f"gte.{first.isoformat()}",
                                              "entry.and": f"(entry_date.lte.{last.isoformat()})", "order": "id.asc"})
    return sum_other(lines)


def sum_other(lines: list[dict]) -> dict:
    out: dict = {}
    for ln in lines:
        e = ln.get("entry") or {}
        source = str(e.get("source_id") or "")
        if source.startswith("fuel:bangchak:") or (ln.get("account") == "1400" and not source.startswith("fuel:")):
            continue                                              # 1400 = the VAT of a fuel card entry (what was paid); any other bill's VAT is not fuel
        m = pay_month_of(date.fromisoformat(str(e["entry_date"])[:10]))
        out[m] = round(out.get(m, 0.0) + _f(ln.get("debit")) - _f(ln.get("credit")), 2)
    return out


# ------------------------------------------------------------------ the figures read from photos, waiting for the owner
def pending() -> dict:
    """จดเลขไมล์: the odometers read from fuel bills and not confirmed yet, a truck and month at a time."""
    try:
        rows = supabase.select_all("fuel_fills", {"select": "id,month,day,seq,vehicle_id,station,odometer_km,note", "odo_state": "eq.pending", "order": "id.asc"})
    except supabase.SupabaseError:
        logger.exception("truck_km: fuel_fills cannot be read (schema_v149.sql not run yet?)")
        return {"trucks": []}
    if not rows:
        return {"trucks": []}
    ids = sorted({r["vehicle_id"] for r in rows if r.get("vehicle_id")})
    trucks = {v["id"]: v for v in supabase.select_all("vehicles", {"select": "id,vehicle_number,plate_number,branch", "id": f"in.({','.join(ids)})", "order": "id.asc"})}
    return {"trucks": group_pending(rows, trucks)}


def group_pending(rows: list[dict], trucks: dict) -> list[dict]:
    out: dict = {}
    for r in _order(rows):
        v = trucks.get(r.get("vehicle_id"))
        if not v:
            continue
        g = out.setdefault((r["month"], v["id"]), {"vehicle_id": v["id"], "month": r["month"], "number": v.get("vehicle_number"), "plate": v.get("plate_number"),
                                                   "branch": v.get("branch"), "readings": []})
        g["readings"].append({"id": r["id"], "day": str(r["day"])[:10], "km": r["odometer_km"], "station": r.get("station"), "note": r.get("note")})
    num = lambda x: (0, int(x)) if str(x or "").isdigit() else (1, 0)                                   # noqa: E731
    return sorted(out.values(), key=lambda g: (g["month"], g["branch"] != "สระบุรี", num(g["number"]), str(g["number"])))


def clean_confirm(rows: list[dict], sent: list[dict]) -> list[dict]:
    """What the owner sent back for one truck's month, against what is waiting. [{id, km, state, day}] -- km blank = misread, not used.
    Every waiting figure must be answered, and the kept ones must go up with the days. Pure."""
    want = {str(s.get("id")): s.get("km") for s in sent or []}
    out = []
    for r in _order(rows):
        if str(r["id"]) not in want:
            raise InvalidPlan("รายการเปลี่ยนไปแล้ว — โหลดหน้าใหม่แล้วลองอีกครั้ง")
        km = _int(str(want[str(r["id"])] or "").replace(",", ""), "เลขไมล์")
        if km is not None and km <= 0:
            raise InvalidPlan("เลขไมล์ต้องมากกว่า 0")
        out.append({"id": r["id"], "day": str(r["day"])[:10], "km": km, "state": "ok" if km else "no"})
    kept = [x for x in out if x["km"]]
    for a, b in zip(kept, kept[1:]):
        if b["km"] < a["km"]:
            raise InvalidPlan(f"{_dm(b['day'])}: {b['km']:,} น้อยกว่าวันที่ {_dm(a['day'])} ({a['km']:,}) — แก้ตัวเลข หรือเว้นว่างถ้าอ่านผิด")
    return out


def _dm(day: str) -> str:
    return f"{day[8:10]}/{day[5:7]}"


def confirm(data: dict) -> dict:
    """The owner confirms one truck's month: the kept figures become 'ok', the blank ones 'no', and the latest goes to km_readings."""
    vehicle_id = _uuid(data.get("vehicle_id"), "รถ")
    month = str(data.get("month") or "")
    rows = supabase.select_all("fuel_fills", {"select": "id,day,seq,odometer_km,odo_state", "vehicle_id": f"eq.{vehicle_id}", "month": f"eq.{month}",
                                              "odo_state": "eq.pending", "order": "id.asc"}) if len(month) == 7 else []
    if not rows:
        raise InvalidPlan("ไม่มีเลขไมล์รอยืนยันของรถคันนี้แล้ว — โหลดหน้าใหม่")
    clean = clean_confirm(rows, data.get("readings"))
    was = {r["id"]: r["odometer_km"] for r in rows}
    kept = [x for x in clean if x["km"]]
    if kept:                                                       # first, so a failure leaves the figures waiting (a second try adds nothing twice)
        _to_plan(vehicle_id, kept[-1])
    for x in clean:
        supabase.update("fuel_fills", {"id": f"eq.{x['id']}", "odo_state": "eq.pending"}, {"odometer_km": x["km"] or was[x["id"]], "odo_state": x["state"]})
    return {"saved": len(kept), "unused": len(clean) - len(kept), **pending()}


def _to_plan(vehicle_id: str, last: dict) -> None:
    """The truck's latest confirmed figure as an odometer reading for the plan, unless it already has one that day or a later one."""
    day = _date(last["day"], "วันที่อ่านเลขไมล์", today=today_th())
    have = supabase.select_all("km_readings", {"select": "id,km,end_date", "vehicle_id": f"eq.{vehicle_id}", "kind": "eq.odometer", "order": "end_date.desc,id.asc"})
    if any(str(r["end_date"])[:10] >= last["day"] for r in have):
        return
    before = max((r["km"] for r in have if r.get("km")), default=0)
    if last["km"] < before:
        raise InvalidPlan(f"เลขไมล์ล่าสุด {last['km']:,} น้อยกว่าที่จดไว้แล้ว ({before:,}) — แก้ตัวเลข หรือเว้นว่างถ้าอ่านผิด")
    supabase.insert("km_readings", [{"vehicle_id": vehicle_id, "kind": "odometer", "start_date": None, "end_date": day.isoformat(), "km": last["km"], "notes": KM_NOTE}])
