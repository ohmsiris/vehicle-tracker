"""
Read-only history for the "ค้นหารถ" pages: the list of trucks with their
repair totals, one truck's repair events, and one event in full (the
"mock bill" view). Only CONFIRMED events are ever shown.

Everything that decides what the page shows (the one-line preview of an
event, the totals per truck) is a pure function so it is unit-tested; the
database calls are thin.
"""
import time
import uuid
from datetime import date, timedelta
from typing import Optional

from app import fleet, repair_requests, supabase

PREVIEW_LINES = 4          # how many line descriptions the one-line preview names
CHUNK = 50                 # ids per `in.(...)` filter, to keep request URLs short
NON_DESCRIPTIVE = {"ค่าแรง"}   # labour says little about WHAT was done -- named last


class NotFound(Exception):
    pass


# maintenance_events.summary arrives with schema_v4.sql. Until that has been run the
# column does not exist, and asking for it would break every history page, so it is
# probed (and re-probed every 30 s) and only requested once it is there.
_summary_probe = {"at": 0.0, "ok": False}


def _has_summary() -> bool:
    now = time.time()
    if now - _summary_probe["at"] < 30:
        return _summary_probe["ok"]
    try:
        supabase.select("maintenance_events", {"select": "summary", "limit": "1"})
        ok = True
    except supabase.SupabaseError:
        ok = False
    _summary_probe.update(at=now, ok=ok)
    return ok


def _uuid_or_404(value: str) -> str:
    try:
        return str(uuid.UUID(str(value)))
    except ValueError:
        raise NotFound()


def _chunks(seq: list, n: int = CHUNK):
    for i in range(0, len(seq), n):
        yield seq[i:i + n]


# ----------------------------------------------------------------- pure
def preview(lines: list[dict]) -> str:
    """
    A short "what was done" for the history list: the biggest parts/jobs by
    cost, named first, labour last, e.g. "น้ำมันเครื่อง, กรองเครื่อง, จาระบี +3".
    A stand-in until events carry a written summary of their own.
    """
    named = [l for l in lines if (l.get("description") or "").strip() and l.get("category") != "ส่วนลด"]   # a discount never names the job
    if not named:
        return ""
    parts = sorted((l for l in named if l.get("category") not in NON_DESCRIPTIVE), key=lambda l: -(float(l.get("line_total") or 0)))
    labour = [l for l in named if l.get("category") in NON_DESCRIPTIVE]
    ordered = [l["description"].strip() for l in parts + labour]
    shown = ordered[:PREVIEW_LINES]
    rest = len(ordered) - len(shown)
    return ", ".join(shown) + (f" +{rest}" if rest else "")


MONEY_TOLERANCE = 1.0          # baht: VAT rounding, not a real difference
DATE_SLACK_BEFORE = 366        # a bill dated more than a year before it was entered is probably a misread year
DATE_SLACK_AFTER = 1


IMPORT_MARK = "ประวัติจากศูนย์บริการ"        # the start of the notes of an event loaded from a dealership history report (scripts/import_dealer_history.py)


def review_reasons(event: dict, lines: list[dict]) -> list[str]:
    """
    Why a saved bill deserves another look, judged from the bill AS IT IS NOW --
    so fixing the problem makes the badge go away. (The AI's own "I wasn't sure
    of this field" flags are an audit trail from reading time; they are kept in
    the database but are NOT used here: nearly every bill carries one, and they
    never cleared after a person had checked the bill.)
    """
    reasons = []
    total = float(event.get("total_cost") or 0)
    line_sum = sum(float(l.get("line_total") or 0) for l in lines)
    if not lines:
        reasons.append("ไม่มีรายการในบิล")
    elif total and abs(line_sum - total) > MONEY_TOLERANCE:
        reasons.append(f"ยอดรวมไม่ตรงกับรายการ (รายการรวม {line_sum:,.2f} / ยอดรวม {total:,.2f})")
    try:
        if str(event.get("notes") or "").startswith(IMPORT_MARK):         # an old record loaded on purpose: its date is not "far from the day it was saved" by mistake
            return reasons
        d = date.fromisoformat(str(event.get("event_date"))[:10])
        saved = date.fromisoformat(str(event.get("created_at") or event.get("event_date"))[:10])
        if d < saved - timedelta(days=DATE_SLACK_BEFORE) or d > saved + timedelta(days=DATE_SLACK_AFTER):
            reasons.append("วันที่ในบิลห่างจากวันที่บันทึกผิดปกติ (ตรวจปี พ.ศ./ค.ศ.)")
    except ValueError:
        reasons.append("วันที่ไม่ถูกต้อง")
    return reasons


def vehicle_rows(vehicles: list[dict], status: dict[str, dict], events: list[dict], drivers: Optional[dict] = None) -> list[dict]:
    """One row per truck: identity + live status + lifetime repair count / spend (+ usage and main driver once schema_v6 is in)."""
    drivers = drivers or {}
    spend: dict[str, list] = {}
    for e in events:
        s = spend.setdefault(e["vehicle_id"], [0, 0.0])
        s[0] += 1
        s[1] += float(e.get("total_cost") or 0)
    out = []
    for v in vehicles:
        st = status.get(v["id"], {})
        n, total = spend.get(v["id"], [0, 0.0])
        out.append({
            "vehicle_id": v["id"], "plate": v["plate_number"], "province": v.get("plate_province") or "",
            "truck_number": v.get("vehicle_number") or "", "branch": v.get("branch") or "",
            "make": v.get("make") or "", "model": v.get("model") or "",
            "active": v.get("active", True) is not False, "usage": v.get("usage") or "", "notes": v.get("notes") or "",
            "driver_id": v.get("main_driver_id") or "", "driver": (drivers.get(v.get("main_driver_id")) or {}).get("name", ""),
            "driver_nickname": (drivers.get(v.get("main_driver_id")) or {}).get("nickname") or "",
            "driver_phone": (drivers.get(v.get("main_driver_id")) or {}).get("phone") or "",
            **{k: v.get(k) or "" for k in fleet.V7_VEHICLE_KEYS}, "nickname": v.get("nickname") or "", "history_current_on": v.get("history_current_on") or "",
            "open_requests": int(st.get("open_requests") or 0), "awaiting_bill_requests": int(st.get("awaiting_bill_requests") or 0),
            "at_shop_requests": int(st.get("at_shop_requests") or 0),
            "last_service_date": st.get("last_service_date"), "days_since_service": st.get("days_since_service"),
            "last_known_mileage": st.get("last_known_mileage"), "next_service_mileage": st.get("next_service_mileage"),
            "next_service_from_plan": bool(st.get("next_service_from_plan")),
            "repairs_total": n, "spend_total": round(total, 2),
        })
    return out


def event_rows(events: list[dict], lines: list[dict], attachments: list[dict]) -> list[dict]:
    """Events (newest first, as given) with the preview and counts the list needs."""
    by_event: dict[str, list] = {}
    for l in lines:
        by_event.setdefault(l["event_id"], []).append(l)
    files: dict[str, int] = {}
    for a in attachments:
        files[a["event_id"]] = files.get(a["event_id"], 0) + 1
    out = []
    for e in events:
        ls = by_event.get(e["id"], [])
        out.append({
            "event_id": e["id"], "event_date": e["event_date"], "vendor": e.get("vendor"), "performed_by": e.get("performed_by"),
            "source": e.get("source") or "bill", "total_cost": e.get("total_cost"), "mileage": e.get("mileage"),
            "summary": (e.get("summary") or "").strip() or None, "preview": preview(ls), "line_count": len(ls), "file_count": files.get(e["id"], 0),
            "review_reasons": (reasons := review_reasons(e, ls)), "needs_review": bool(reasons),
        })
    return out


# --------------------------------------------------------------- database
def list_vehicles(include_inactive: bool = False) -> list[dict]:
    v6 = fleet.has_v6()
    params = {"select": "id,plate_number,plate_province,vehicle_number,make,model,branch,active" + (",usage,main_driver_id,notes" if v6 else "")
                        + ("," + ",".join(fleet.V7_VEHICLE_KEYS) if fleet.has_v7() else "") + (",nickname" if fleet.has_v8() else "")
                        + (",history_current_on" if fleet.has_v32() else ""),
              "order": "branch.asc,vehicle_number.asc,id.asc"}
    if not include_inactive:
        params["active"] = "eq.true"
    vehicles = supabase.select_all("vehicles", params)
    status = {r["vehicle_id"]: r for r in supabase.select_all("v_vehicle_status", {
        "select": "vehicle_id,open_requests,awaiting_bill_requests,last_service_date,days_since_service,last_known_mileage,next_service_mileage,last_oil_mileage"
                  + (",at_shop_requests" if repair_requests.has_v5() else ""),
        "order": "vehicle_id.asc"})}
    events = supabase.select_all("v_events", {"select": "vehicle_id,total_cost", "order": "event_id.asc"})
    _merge_odometer_readings(status)
    fill_oil_due(status, _oil_km(vehicles))
    return vehicle_rows(vehicles, status, events, fleet.drivers_by_id() if v6 else None)


def fill_oil_due(status: dict, oil_km: dict) -> None:
    """"ครบกำหนดที่" when the latest oil change has no "ไมล์ครั้งต่อไป" written on its bill (schema_v77): that change's odometer plus
    the plan's oil interval for the truck (10,000 small / 20,000 big, or what the plan settings say) -- the same figure the plan page
    shows. Never an older bill's written figure: a newer oil change replaces it (truck 56, 15 Nov 2026)."""
    for vid, st in status.items():
        if st.get("next_service_mileage") is None and st.get("last_oil_mileage") and oil_km.get(vid):
            st["next_service_mileage"] = int(st["last_oil_mileage"]) + int(oil_km[vid])
            st["next_service_from_plan"] = True


def _oil_km(vehicles: list[dict]) -> dict:
    try:
        from app import service_plan
        return service_plan.oil_km_by_vehicle(vehicles)
    except Exception:                                  # noqa: BLE001 -- the card then simply shows no due figure
        __import__("logging").getLogger(__name__).exception("could not work out the oil intervals")
        return {}


def latest_odometer(status: dict, readings: list[dict]) -> None:
    """"ไมล์ล่าสุดที่บันทึก" is the highest of the bills' odometers AND the odometer readings typed on the plan page (km_readings kind
    'odometer'): a reading taken after the last repair would otherwise never show."""
    for r in readings:
        if r.get("kind") != "odometer" or r.get("km") is None:
            continue
        st = status.setdefault(r["vehicle_id"], {"vehicle_id": r["vehicle_id"]})
        if st.get("last_known_mileage") is None or int(r["km"]) > int(st["last_known_mileage"]):
            st["last_known_mileage"] = int(r["km"])


def _merge_odometer_readings(status: dict) -> None:
    try:
        readings = supabase.select_all("km_readings", {"select": "vehicle_id,kind,km", "kind": "eq.odometer", "order": "id.asc"})
    except supabase.SupabaseError:                     # the plan's schema is not in yet: the bills' figure alone
        return
    latest_odometer(status, readings)


def vehicle_events(vehicle_id: str) -> list[dict]:
    vid = _uuid_or_404(vehicle_id)
    events = supabase.select_all("maintenance_events", {
        "select": "id,event_date,vendor,performed_by,source,total_cost,mileage,low_confidence_fields,created_at" + (",summary" if _has_summary() else ""),
        "vehicle_id": f"eq.{vid}", "status": "eq.confirmed", "order": "event_date.desc,created_at.desc,id.asc"})
    ids = [e["id"] for e in events]
    lines, attachments = [], []
    for chunk in _chunks(ids):
        lines += supabase.select_all("bill_line_items", {
            "select": "event_id,line_number,description,category,line_total", "event_id": f"in.({','.join(chunk)})",
            "order": "event_id.asc,line_number.asc"})
        attachments += supabase.select_all("event_attachments", {
            "select": "id,event_id", "event_id": f"in.({','.join(chunk)})", "order": "id.asc"})
    return event_rows(events, lines, attachments)


def vehicle_mileage(vehicle_id: str) -> list[dict]:
    """The odometer readings of one truck's confirmed bills, newest bill first: [{event_id, event_date, mileage}]."""
    vid = _uuid_or_404(vehicle_id)
    rows = supabase.select_all("maintenance_events", {"select": "id,event_date,mileage", "vehicle_id": f"eq.{vid}", "status": "eq.confirmed", "mileage": "not.is.null",
                                                      "order": "event_date.desc,created_at.desc,id.asc"})
    return [{"event_id": r["id"], "event_date": r["event_date"], "mileage": r["mileage"]} for r in rows]


def event_detail(event_id: str, with_fluid: bool = False) -> dict:
    """`with_fluid`: the lines also carry fluid_action (the owner's เติม / เปลี่ยนใหม่ -- only once schema_v105.sql has been run)."""
    eid = _uuid_or_404(event_id)
    rows = supabase.select("maintenance_events", {
        "select": "id,event_date,vendor,performed_by,source,branch,mileage,next_service_mileage,total_cost,notes,low_confidence_fields,"
                  "extraction_model,created_at,confirmed_at,vehicle_id," + ("summary," if _has_summary() else "")
                  + "vehicles(plate_number,plate_province,vehicle_number,branch,make,model)",
        "id": f"eq.{eid}", "status": "eq.confirmed", "limit": "1"})
    if not rows:
        raise NotFound()
    e = rows[0]
    v = e.pop("vehicles", None) or {}
    lines = supabase.select_all("bill_line_items", {
        "select": "id,line_number,description,category,quantity,unit,unit_cost,line_total,was_low_confidence,low_confidence_fields,attachment_id"
                  + (",fluid_action" if with_fluid else ""),
        "event_id": f"eq.{eid}", "order": "line_number.asc"})
    atts = supabase.select_all("event_attachments", {
        "select": "id,type,mime_type,storage_path,sort_order", "event_id": f"eq.{eid}", "order": "sort_order.asc,id.asc"})
    requests = supabase.select("repair_requests", {
        "select": "seq,problem,reported_by,fixed_by,request_date", "fixed_event_id": f"eq.{eid}", "order": "seq.asc"})
    return {
        "event": {**e, "review_reasons": (reasons := review_reasons(e, lines)), "needs_review": bool(reasons)},
        "vehicle": {"vehicle_id": e["vehicle_id"], "plate": v.get("plate_number"), "province": v.get("plate_province") or "",
                    "truck_number": v.get("vehicle_number") or "", "branch": v.get("branch") or "",
                    "make": v.get("make") or "", "model": v.get("model") or ""},
        "lines": lines,
        "attachments": [{"id": a["id"], "type": a["type"], "mime_type": a["mime_type"], "url": supabase.public_url(a["storage_path"])} for a in atts],
        "requests": requests,
    }
