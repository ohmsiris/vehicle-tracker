"""
The manager's small calendar (ปฏิทิน on the board page): one visit per truck and per machine, on the day its OIL CHANGE is due.
Everything else rides along with that visit: each item that is overdue, or would come due before the NEXT oil change, is listed
under "ทำพร้อมกันเลย" -- nothing else gets a date of its own (anything urgent goes through แจ้งซ่อม). The grey never-done items of a
truck whose history is complete (and the machine jobs with no record) come along as "ถ้ามีโอกาส".

A truck or machine with no oil change on record has no date: it is listed grey, not counted as overdue (the history is still being
entered). The machine jobs that keep their own interval (ล้างคอนเดนเซอร์, โอเวอร์ฮอลสกรู) are entries of their own. The board's to-dos
with a due date are added by the page itself (it has them already).

The pure functions below are unit-tested; `calendar()` only gathers the two overviews.
"""
from datetime import date, timedelta
from typing import Optional

from app import machine_plan, mgr, mgr_recurring, service_plan, supabase

SOON_DAYS = 14                       # yellow: within this many days (the same window as the board's "ล่วงหน้า")
ROUTINE_DAYS = 400                   # how far ahead the routine work (งานประจำ) is laid out
SLACK_DAYS = 7                       # an item due within a week of the NEXT oil change waits for that one
OIL = "engine_oil"


def tone(days_left: Optional[int]) -> str:
    """late (red) / soon (yellow, within SOON_DAYS) / later (grey) / none (no date)."""
    if days_left is None:
        return "none"
    return "late" if days_left < 0 else "soon" if days_left <= SOON_DAYS else "later"


def truck_visit(row: dict, today: date) -> Optional[dict]:
    """One truck's next visit from its overview row (service_plan.overview()['vehicles'][i]); None when it has no plan or no oil item."""
    if not row.get("has_plan"):
        return None
    items = row.get("items") or []
    oil = next((i for i in items if i["key"] == OIL), None)
    if oil is None or oil.get("waiting_bill"):            # the oil change is done and its bill is to come: no visit until the bill says when
        return None
    day, left = oil.get("due_date"), oil.get("days_left")
    if oil.get("snoozed_until"):                          # snoozed: the day it was put off to
        day = oil["snoozed_until"]
        left = (date.fromisoformat(day) - today).days
    if oil["state"] == "check":                           # read the odometer now: it sits on today, yellow
        day, left = today.isoformat(), 0
    if oil["state"] == "unknown":
        day = left = None
    together, maybe = [], []
    kmpd = (row.get("km_per_day") or {}).get("value")
    if row.get("km_first", True) and kmpd and oil.get("interval_km"):
        every = min(oil["interval_km"] / kmpd, (oil.get("cap_months") or 6) * service_plan.DAYS_PER_MONTH)     # until the NEXT oil change, by km
    else:
        every = (oil.get("interval_months") or 2) * service_plan.DAYS_PER_MONTH
    for it in items:
        if it["key"] == OIL:
            continue
        dl = it.get("days_left")
        if it["state"] in ("overdue", "check"):
            together.append(it["label"])
        elif it["state"] == "unknown":
            if row.get("history_current_on"):             # green tick: no record = never done
                maybe.append(it["label"])
        elif left is not None and dl is not None and dl < left + every - SLACK_DAYS:
            together.append(it["label"])
    num, plate = str(row.get("vehicle_number") or "").strip(), str(row.get("plate_number") or "").strip()
    label = " · ".join(x for x in (f"#{num}" if num and num != plate else "", plate) if x) or "รถ"
    return {"kind": "truck", "id": row["id"], "label": label, "branch": row.get("branch"), "date": day, "days_left": left, "tone": tone(left),
            "main": oil["label"], "together": together if day else [], "maybe": maybe if day else [], "at_shop": row.get("at_shop") or None,
            "green_tick": bool(row.get("history_current_on")), "check": oil["state"] == "check", "check_reason": oil.get("check_reason"),
            "km_left": oil.get("km_left"), "due_km": oil.get("due_km"), "km_estimated": oil.get("km_basis") != "gps" and (oil.get("km_basis") != "odometer" or (row.get("odometer") or {}).get("date") != today.isoformat()),
            "odometer": row.get("odometer"), "anomaly": (row.get("odometer_anomaly") or {}).get("text"), "km_first": row.get("km_first", True)}


def machine_entries(machine: dict, today: date) -> list[dict]:
    """A machine's oil-change visit (with what rides along) and its own-date jobs, from machine_plan.overview()['machines'][i]."""
    plan = machine.get("plan") or {}
    names = {j["key"]: j["name"] for j in plan.get("jobs") or []}
    out = []
    v = plan.get("visit")
    if v:
        out.append({"kind": "machine", "id": machine["id"], "label": machine["name"], "branch": machine.get("branch"), "date": v["date"], "days_left": v["days_left"],
                    "tone": tone(v["days_left"]), "main": names.get("oil", "ถ่ายน้ำมันคอมเพรสเซอร์"), "green_tick": True,
                    "together": [names[k] for k in v["together"] if k in names] if v["date"] else [], "maybe": [names[k] for k in v["maybe"] if k in names] if v["date"] else []})
    for j in plan.get("jobs") or []:
        if j["key"] != "oil" and not j.get("with_oil") and j.get("due_date"):
            out.append({"kind": "machine", "id": machine["id"], "label": machine["name"], "branch": machine.get("branch"), "date": j["due_date"], "days_left": j["days_left"],
                        "tone": tone(j["days_left"]), "main": j["name"], "together": [], "maybe": []})
    return out


def routine_entries(rules: list[dict], made: set, today: date, until: Optional[date] = None) -> list[dict]:
    """The coming occurrences of the routine work (mgr_recurring), as calendar entries -- the board only creates each one when its
    day comes (or `lead_days` before). `made` = {(recurring_id, due_date)} already on the board, so they are not shown twice.
    A rule that waits for the last one to be done (mode after_done) shows only its next one."""
    until = until or today + timedelta(days=ROUTINE_DAYS)
    out = []
    for r in rules:
        if not r.get("active", True) or not r.get("next_due"):
            continue
        nxt = date.fromisoformat(str(r["next_due"])[:10])
        end = min(until, date.fromisoformat(str(r["end_date"])[:10])) if r.get("end_date") else until
        if r.get("mode") == "after_done":
            days = [nxt] if nxt <= end else []
        else:
            anchor = date.fromisoformat(str(r["start_date"])[:10]) if r.get("start_date") else nxt
            days = [d for d in mgr_recurring.occurrences(r["rule"], anchor, end) if d >= max(nxt, today)]
        for d in days:
            if (r["id"], d.isoformat()) in made:
                continue
            out.append({"kind": "routine", "id": f"{r['id']}:{d.isoformat()}", "recurring_id": r["id"], "label": r["title"], "date": d.isoformat(),
                        "days_left": (d - today).days, "tone": tone((d - today).days), "type_key": r.get("type_key"), "main": r.get("type_label") or "",
                        "time": str(r["time_of_day"])[:5] if r.get("time_of_day") else None, "place": r.get("place"), "notes": r.get("notes"),
                        "described": r.get("described"), "together": [], "maybe": []})
    return out


def build(truck_rows: list[dict], machines: list[dict], today: date) -> dict:
    entries = [e for e in (truck_visit(r, today) for r in truck_rows) if e]
    for m in machines:
        entries += machine_entries(m, today)
    dated = sorted((e for e in entries if e["date"]), key=lambda e: (e["date"], e["kind"], e["label"]))
    return {"today": today.isoformat(), "soon_days": SOON_DAYS, "entries": dated,
            "no_date": [{"kind": e["kind"], "id": e["id"], "label": e["label"], "branch": e.get("branch"), "main": e["main"], "green_tick": e.get("green_tick", False)}
                        for e in entries if not e["date"]]}


def calendar(today: Optional[date] = None) -> dict:
    today = today or service_plan.today_th()
    trucks = service_plan.overview(today=today)["vehicles"] if service_plan.has_v10() else []
    mo = machine_plan.overview(today)
    out = build(trucks, mo["machines"] if mo.get("ready") else [], today)
    rules = mgr.list_recurring()
    made = {(t["recurring_id"], str(t["due_date"])[:10]) for t in supabase.select_all("mgr_tickets", {"select": "recurring_id,due_date", "recurring_id": "not.is.null", "order": "id.asc"})
            if t.get("due_date")} if rules else set()
    out["routine"] = routine_entries(rules, made, today)
    return out
