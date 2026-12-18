"""
Tyre jobs and the spare-tyre store (ยางสำรอง). Needs schema_v40.sql (and schema_v126.sql for the lines by truck model).

A TYRE JOB (งานยาง) is what really happens to a truck in one visit: for each wheel, keep its tyre, move another wheel's tyre onto it
("the two fronts go to the rear inner wheels"), put a NEW tyre on, or put a SPARE from the store on. A tyre that ends up on no wheel
must be accounted for -- why it came off (REASONS) and where it went (into the store as a spare, or scrapped) -- so nothing is ever
silently overwritten. Sizes stay on their own axle (tyres.wrong_axle).

The STORE is counted by size, not numbered: tyre_stock_moves is a ledger (+1 a tyre off a truck into the store / a purchase,
-1 a spare onto a truck / one thrown away, +/- a correction after a real count). On hand = the sum per size; each size can have a
minimum (below it = buy more). The monthly real count catches spares that went out without being recorded ("หายไป 1 เส้น").
Since v126 (owner 18 Dec 2026) a store line is size + FIT, the truck model the wheel goes on (D-Max / Revo / NLR / D-Max #21 เพลาลอย:
the rims differ, so a Revo spare never fits a D-Max), and a wheel is READY (พร้อมใช้) or REDO (รอใส่ยางใหม่: a rim whose tyre is finished,
waiting for the shop to put a new one on). A tyre bill (บิลซื้อของ, ยางสำรอง) is matched line by line: a new tyre on a waiting rim
(redo -> ready), new wheels bought (+ready), or not a wheel at all. The suggestion comes from the size read on the bill; the owner saves it.
ช่างเอ๋ decides whether a broken tyre is fixed (back into the store) or thrown away; the owner / the bookkeeper records it.

clean_job / count_diffs are pure (unit-tested); the rest is thin database code.
"""
import re
import time
import uuid
from datetime import date, datetime, timezone
from typing import Optional

from app import supabase
from app.tyres import (FRONT, LABELS, UNKNOWN, InvalidTyre, NotFound, _date, _int, _money, _rows, _spec, _text, _vehicle, default_wheels, norm_size,
                       positions, vehicle_tyres, wrong_axle, forget_choices)

REASONS = {"worn": "ดอกหมด", "burst": "แตก / บวม", "puncture": "ตะปู / ฉีก", "age": "ครบอายุ", "other": "อื่นๆ"}
DESTINATIONS = {"spare": "เก็บเป็นยางสำรอง", "redo": "เก็บกระทะ รอใส่ยางใหม่", "scrap": "ทิ้ง"}
STATES = {"ready": "พร้อมใช้", "redo": "รอใส่ยางใหม่"}
ACTIONS = ("keep", "move", "new", "spare")
KIND_TEXT = {"from_truck": "ถอดจากรถเข้าสต็อก", "purchase": "ซื้อเข้า", "to_truck": "ใส่รถ", "scrap": "ทิ้ง", "count": "ปรับตามนับจริง",
             "redo": "เข้ารอใส่ยางใหม่", "refit": "ใส่ยางใหม่แล้ว"}
NEEDS_V40 = "ต้องรัน schema_v40.sql ใน Supabase ก่อน จึงจะใช้ยางสำรองได้"
NEEDS_V126 = "ต้องรัน schema_v126.sql ใน Supabase ก่อน (ยางสำรองแยกตามรุ่นรถ)"
_probe = {"at": 0.0, "ok": False}
_probe126 = {"at": 0.0, "ok": False}


def has_v40() -> bool:
    now = time.time()
    if now - _probe["at"] < 30:
        return _probe["ok"]
    try:
        supabase.select("tyre_stock_moves", {"select": "id", "limit": "1"})
        ok = True
    except supabase.SupabaseError:
        ok = False
    _probe.update(at=now, ok=ok)
    return ok


def has_v126() -> bool:
    now = time.time()
    if now - _probe126["at"] < 30:
        return _probe126["ok"]
    try:
        supabase.select("tyre_stock_moves", {"select": "fit,state,purchase_line_id", "limit": "1"})
        ok = True
    except supabase.SupabaseError:
        ok = False
    _probe126.update(at=now, ok=ok)
    return ok


def _require() -> None:
    if not has_v40():
        raise InvalidTyre(NEEDS_V40)
    if not has_v126():
        raise InvalidTyre(NEEDS_V126)


# ------------------------------------------------------------------ pure
_BIAS = re.compile(r"(?<![\d.])(\d{1,2}\.\d{2})\s*[-R]\s*(\d{2}(?:\.\d)?)", re.I)


def store_size(text) -> str:
    """The store's key for a size: radial "225/75R14", or a big-truck "7.50-16" (written 7.50-16 / 7.50R16 / 7.50 - 16)."""
    s = norm_size(text or "")
    if s:
        return s
    m = _BIAS.search(str(text or ""))
    return f"{m.group(1)}-{m.group(2)}" if m else ""


def clean_removal(raw, size: Optional[str], label: str) -> dict:
    """Why a tyre came off and where it went -- both are required."""
    raw = raw if isinstance(raw, dict) else {}
    reason, to = raw.get("reason"), raw.get("to")
    if reason not in REASONS:
        raise InvalidTyre(f"ยาง{label}ที่ถอดออก: เลือกว่าเปลี่ยนเพราะอะไร")
    if to not in DESTINATIONS:
        raise InvalidTyre(f"ยาง{label}ที่ถอดออก: เลือกว่าเก็บเป็นยางสำรองหรือทิ้ง")
    if to in ("spare", "redo") and not store_size(size):
        raise InvalidTyre(f"ยาง{label}: ไม่รู้ขนาด จึงเก็บเข้าสต็อกไม่ได้ — แก้ขนาดยางเส้นนี้ก่อน หรือเลือก “ทิ้ง”")
    return {"reason": reason, "to": to}


def clean_job(data: dict, current: dict, wheels: int, spec: Optional[dict], today: date) -> dict:
    """One tyre job. `current` = position -> the tyre on that wheel now (rows of `tyres`). Returns
    {done_on, km, moves: [(tyre, dst)], removed: [(tyre, {reason, to})], added: [{position, source, size, brand, price, vendor, event_id}]}."""
    allowed = positions(wheels)
    done_on = _date(data.get("done_on"), "วันที่ทำ", today)
    if not done_on:
        raise InvalidTyre("ใส่วันที่ทำงานยาง")
    km = _int(data.get("km"), "เลขไมล์")
    vendor = _text(data.get("vendor"), 100)
    plan = data.get("wheels") if isinstance(data.get("wheels"), dict) else {}
    for p in plan:
        if p not in allowed:
            raise InvalidTyre(f"ตำแหน่งล้อไม่ถูกต้อง: {p}")
    final: dict = {}                                   # position -> ("old", tyre) | ("new", spec)
    used_sources: set = set()
    added = []
    for p in allowed:
        w = plan.get(p) if isinstance(plan.get(p), dict) else {"action": "keep"}
        action = w.get("action") or "keep"
        if action not in ACTIONS:
            raise InvalidTyre(f"ล้อ{LABELS[p]}: ไม่รู้จักงานนี้")
        if action == "keep":
            if p in current:
                final[p] = ("old", current[p])
        elif action == "move":
            src = w.get("from")
            if src not in current or src == p:
                raise InvalidTyre(f"ล้อ{LABELS[p]}: เลือกล้อที่ย้ายยางมา")
            if src in used_sources:
                raise InvalidTyre(f"ยางล้อ{LABELS[src]}ถูกย้ายไปสองที่")
            used_sources.add(src)
            why = wrong_axle(current[src].get("size"), p, spec)
            if why:
                raise InvalidTyre(f"ย้ายยาง{LABELS[src]}ไป{LABELS[p]}: {why}")
            final[p] = ("old", current[src])
        else:
            size_raw = _text(w.get("size"), 40) or ((spec or {}).get("front_size") if p in ("FL", "FR") else (spec or {}).get("rear_size"))
            size = (store_size(size_raw) or size_raw) if size_raw else None
            if action == "spare" and not store_size(size):
                raise InvalidTyre(f"ล้อ{LABELS[p]}: ใส่ขนาดของยางสำรองที่ใช้")
            why = wrong_axle(size, p, spec)
            if why:
                raise InvalidTyre(f"ล้อ{LABELS[p]}: {why}")
            event_id = w.get("event_id") or None
            if event_id:
                try:
                    event_id = str(uuid.UUID(str(event_id)))
                except ValueError:
                    raise InvalidTyre("บิลที่เลือกไม่ถูกต้อง")
            new = {"position": p, "source": "spare" if action == "spare" else "new", "size": size, "brand": _text(w.get("brand"), 60),
                   "price": _money(w.get("price")) if action == "new" else None, "vendor": vendor if action == "new" else None, "event_id": event_id}
            added.append(new)
            final[p] = ("new", new)
    # a tyre that was kept in place but whose wheel was given to another tyre is a conflict, caught here: each old tyre at most once
    seen = [t["id"] for kind, t in final.values() if kind == "old"]
    if len(seen) != len(set(seen)):
        raise InvalidTyre("ยางเส้นเดียวอยู่สองล้อ — ล้อที่ “คงเดิม” ต้องไม่ถูกย้ายยางออกไปด้วย")
    on_wheels = set(seen)
    moves = [(t, p) for p, (kind, t) in final.items() if kind == "old" and t["position"] != p]
    removals_raw = data.get("removed") if isinstance(data.get("removed"), dict) else {}
    removed = []
    for t in current.values():
        if t["id"] not in on_wheels:
            removed.append((t, clean_removal(removals_raw.get(t["id"]), t.get("size"), LABELS.get(t["position"], ""))))
    if not moves and not removed and not added:
        raise InvalidTyre("ยังไม่ได้เปลี่ยนอะไรเลย")
    return {"done_on": done_on, "km": km, "moves": moves, "removed": removed, "added": added, "notes": _text(data.get("notes"), 300)}


# ------------------------------------------------------------------ store lines (size + fit), pure
_FAMILIES = (("d-max", "D-Max"), ("dmax", "D-Max"), ("revo", "Revo"), ("nlr", "NLR"))


def model_fit(v: dict) -> str:
    """The line a truck's wheels belong to by its model: D-Max (1.9 and 2.5 alike), Revo, NLR; else its nickname / model / make."""
    m = (v.get("model") or "").lower()
    for key, name in _FAMILIES:
        if key in m:
            return name
    return (v.get("nickname") or v.get("model") or v.get("make") or "").strip()


def wheel_fit(v: dict, spec: Optional[dict], position: str) -> str:
    """The line one wheel belongs to: the truck's own front/rear fit when set (#21's floating rear axle), else its model's."""
    own = (spec or {}).get("front_fit" if position in FRONT else "rear_fit")
    return (own or "").strip() or model_fit(v)


def balances(moves: list[dict]) -> dict:
    """(size, fit, state) -> how many, from the ledger."""
    out: dict = {}
    for m in moves:
        key = (m["size"], m.get("fit") or "", m.get("state") or "ready")
        out[key] = out.get(key, 0) + int(m["qty"])
    return out


def redo_units(moves: list[dict], today: date) -> list[dict]:
    """The rims waiting for a new tyre, one by one, oldest first (a new tyre goes on the one that waited longest)."""
    queues: dict = {}
    for m in sorted((m for m in moves if (m.get("state") or "ready") == "redo"), key=lambda m: (str(m["moved_on"]), str(m.get("created_at") or ""))):
        q = queues.setdefault((m["size"], m.get("fit") or ""), [])
        n = int(m["qty"])
        if n > 0:
            q.extend([str(m["moved_on"])] * n)
        else:
            del q[:-n]
    out = []
    for (size, fit), days in queues.items():
        for d in days:
            out.append({"size": size, "fit": fit, "since": d, "days": (today - date.fromisoformat(d)).days})
    return sorted(out, key=lambda u: (u["since"], u["size"], u["fit"]))


def truck_label(v: dict) -> str:
    n, plate = str(v.get("vehicle_number") or "").strip(), (v.get("plate_number") or "").strip()
    return f"#{n}" if n and n != plate else plate


def fit_trucks(vehicles: list[dict], specs: list[dict]) -> dict:
    """(size, fit) -> {"front": [vehicle], "rear": [vehicle], "except": [vehicle]}: which trucks a store line fits, and the trucks of
    that model and size that do NOT take it (their own rim, e.g. #21)."""
    by_id = {v["id"]: v for v in vehicles}
    out: dict = {}
    for s in specs:
        v = by_id.get(s["vehicle_id"])
        if not v:
            continue
        for axle, pos in (("front", "FL"), ("rear", "RL")):
            size = store_size(s.get(f"{axle}_size"))
            if not size:
                continue
            fit = wheel_fit(v, s, pos)
            out.setdefault((size, fit), {"front": [], "rear": [], "except": []})[axle].append(v)
            own = model_fit(v)
            if fit != own:
                out.setdefault((size, own), {"front": [], "rear": [], "except": []})["except"].append(v)
    return out


def fits_text(fit: str, entry: Optional[dict]) -> str:
    """"ล้อหลัง D-Max 29 คัน (ยกเว้น #21)" / "ล้อหน้า #55 #56 #57" / "NLR #50 #51 #52 #53 ทุกล้อ"."""
    if not entry:
        return ""
    front, rear = entry["front"], entry["rear"]
    nums = lambda vs: " ".join(truck_label(v) for v in sorted(vs, key=lambda v: (len(str(v.get("vehicle_number") or "")), str(v.get("vehicle_number") or ""))))
    def part(label, vs):
        return f"{label} {fit} {len(vs)} คัน" if len(vs) > 6 else f"{label} {nums(vs)}"
    if front and {v["id"] for v in front} == {v["id"] for v in rear}:
        parts = [part("ทุกล้อ", front)]
    else:
        parts = [part(label, vs) for label, vs in (("ล้อหน้า", front), ("ล้อหลัง", rear)) if vs]
    text = " · ".join(parts)
    if entry["except"]:
        text += f" (ยกเว้น {nums(entry['except'])})"
    return text


def count_diffs(counted: dict, on_hand: dict) -> list[dict]:
    """A real count against what the ledger says: the lines (size, fit) that differ (+ found more, - missing)."""
    out = []
    for (size, fit), n in counted.items():
        have = on_hand.get((size, fit), 0)
        if n != have:
            out.append({"size": size, "fit": fit, "counted": n, "expected": have, "diff": n - have})
    return out


def suggest_bill_line(description: Optional[str], quantity, redo: dict, trucks: dict) -> dict:
    """What a tyre-bill line most likely is, from the size on the bill: a new tyre on a waiting rim of that size (โชคพัฒนา "เอาล้อมา"),
    else new wheels of that size for the line most trucks use, else not a wheel (labour, valves). `redo` = (size, fit) -> rims waiting;
    `trucks` = (size, fit) -> how many trucks use it. Only a suggestion: the owner saves it."""
    size = store_size(description)
    try:
        qty = max(1, int(float(quantity))) if quantity not in (None, "") else 1
    except (TypeError, ValueError):
        qty = 1
    if not size:
        return {"action": "skip", "size": "", "fit": "", "qty": qty}
    waiting = sorted(((n, fit) for (s, fit), n in redo.items() if s == size and n > 0), reverse=True)
    if waiting:
        return {"action": "refit", "size": size, "fit": waiting[0][1], "qty": qty}
    used = sorted(((n, fit) for (s, fit), n in trucks.items() if s == size), reverse=True)
    return {"action": "purchase", "size": size, "fit": used[0][1] if used else "", "qty": qty}


# ------------------------------------------------------------------ database
def _move(size: str, qty: int, kind: str, moved_on: str, *, fit: str = "", state: str = "ready", vehicle_id=None, tyre_id=None, brand=None, notes=None,
          purchase_line_id=None) -> None:
    supabase.insert("tyre_stock_moves", [{"size": size, "fit": fit, "state": state, "qty": qty, "kind": kind, "moved_on": moved_on, "vehicle_id": vehicle_id,
                                          "tyre_id": tyre_id, "brand": brand, "notes": notes, "purchase_line_id": purchase_line_id}])


def remove_into(t: dict, removal: dict, removed_on: str, km: Optional[int], v: dict, spec: Optional[dict]) -> None:
    """Take one tyre off its wheel: why, where to; a usable one goes into the store (+1 ready on its truck's line), a finished one on a rim
    worth a new tyre goes to รอใส่ยางใหม่."""
    supabase.update("tyres", {"id": f"eq.{t['id']}"}, {"removed_on": removed_on, "removed_km": km, "removed_reason": removal["reason"], "removed_to": removal["to"]})
    if removal["to"] in ("spare", "redo"):
        _move(store_size(t.get("size")), 1, "from_truck", removed_on, fit=wheel_fit(v, spec, t["position"]), state="ready" if removal["to"] == "spare" else "redo",
              vehicle_id=v["id"], tyre_id=t["id"], brand=t.get("brand"), notes=f"ถอดจาก{LABELS.get(t['position'], '')} · {REASONS[removal['reason']]}")


def tyre_job(vehicle_id: str, data: dict) -> dict:
    from app.service_plan import today_th
    _require()
    v = _vehicle(vehicle_id)
    spec = _spec(v["id"])
    wheels = (spec or {}).get("wheels") or default_wheels(v)
    current = {r["position"]: r for r in _rows(v["id"]) if not r.get("removed_on") and r["position"] != UNKNOWN}
    job = clean_job(data, current, wheels, spec, today_th())
    for t, removal in job["removed"]:
        remove_into(t, removal, job["done_on"], job["km"], v, spec)
    for t, dst in job["moves"]:
        note = f"ย้ายจาก{LABELS[t['position']]} ({job['done_on']})"
        supabase.update("tyres", {"id": f"eq.{t['id']}"}, {"position": dst, "notes": f"{t['notes']} · {note}" if t.get("notes") else note})
    for a in job["added"]:
        row = supabase.insert("tyres", [{"vehicle_id": v["id"], "position": a["position"], "size": a["size"], "brand": a["brand"], "fitted_on": job["done_on"],
                                         "fitted_km": job["km"], "price": a["price"], "vendor": a["vendor"], "event_id": a["event_id"], "source": a["source"],
                                         "notes": job["notes"]}])[0]
        if a["source"] == "spare":
            _move(store_size(a["size"]), -1, "to_truck", job["done_on"], fit=wheel_fit(v, spec, a["position"]), vehicle_id=v["id"], tyre_id=row["id"],
                  brand=a["brand"], notes=f"ใส่{LABELS[a['position']]}")
    forget_choices()
    return vehicle_tyres(v["id"])


def _all_moves() -> list[dict]:
    return supabase.select_all("tyre_stock_moves", {"select": "size,fit,state,qty,moved_on,created_at", "order": "id.asc"})


def _fleet() -> tuple[list[dict], list[dict]]:
    vehicles = supabase.select_all("vehicles", {"select": "id,vehicle_number,plate_number,make,model,nickname", "active": "is.true", "order": "id.asc"})
    specs = supabase.select_all("vehicle_tyre_specs", {"select": "*", "order": "vehicle_id.asc"})
    return vehicles, specs


def _first_count() -> Optional[str]:
    rows = supabase.select("tyre_stock_sizes", {"select": "counted_on", "counted_on": "not.is.null", "order": "counted_on.asc", "limit": "1"})
    return str(rows[0]["counted_on"]) if rows else None


def _waiting_bill_lines(redo: dict, trucks: dict) -> list[dict]:
    """Lines of tyre bills (ยางสำรอง) dated on or after the first real count, not yet matched to the store and not marked "not a wheel".
    (A bill before the count is already in the counted numbers.)"""
    since = _first_count()
    if not since:
        return []
    bills = supabase.select_all("purchase_bills", {"select": "id,bill_date,bill_no,vendor_id,vendor_name", "purpose": "eq.tyres", "bill_date": f"gte.{since}",
                                                   "order": "bill_date.desc,id.asc"})
    if not bills:
        return []
    lines = supabase.select_all("purchase_lines", {"select": "id,bill_id,line_number,description,quantity,unit,unit_cost,tyre_skipped",
                                                   "bill_id": f"in.({','.join(b['id'] for b in bills)})", "order": "line_number.asc"})
    ids = [l["id"] for l in lines]
    done = {m["purchase_line_id"] for m in supabase.select_all("tyre_stock_moves", {"select": "purchase_line_id", "purchase_line_id": f"in.({','.join(ids)})",
                                                                                   "order": "id.asc"})} if ids else set()
    from app import shops
    names = {s["id"]: s["name"] for s in shops.snapshot()}
    order = {b["id"]: i for i, b in enumerate(bills)}
    by_bill = {b["id"]: b for b in bills}
    out = []
    for l in sorted(lines, key=lambda l: (order[l["bill_id"]], l["line_number"])):
        if l["id"] in done or l.get("tyre_skipped"):
            continue
        b = by_bill[l["bill_id"]]
        out.append({"id": l["id"], "bill_id": b["id"], "bill_date": b["bill_date"], "bill_no": b.get("bill_no"), "vendor": names.get(b.get("vendor_id")) or b.get("vendor_name"),
                    "description": l["description"], "quantity": l.get("quantity"), "unit": l.get("unit"), "unit_cost": l.get("unit_cost"),
                    "suggest": suggest_bill_line(l["description"], l.get("quantity"), redo, trucks)})
    return out


def stock_view() -> dict:
    from app.service_plan import today_th
    if not has_v40() or not has_v126():
        return {"ready": False, "lines": [], "redo": [], "moves": [], "bill_lines": []}
    today = today_th()
    moves_all = _all_moves()
    bal = balances(moves_all)
    size_rows = supabase.select_all("tyre_stock_sizes", {"select": "size,fit,min_qty,counted_on", "order": "size.asc,fit.asc"})
    mins = {(r["size"], r["fit"]): r["min_qty"] for r in size_rows}
    vehicles, specs = _fleet()
    trucks = fit_trucks(vehicles, specs)
    ready = {(s, f): n for (s, f, st), n in bal.items() if st == "ready"}
    redo = {(s, f): n for (s, f, st), n in bal.items() if st == "redo"}
    keys = {k for k, n in ready.items() if n} | {k for k, n in redo.items() if n} | {k for k, n in mins.items() if n} | set(trucks)
    count_of = lambda k: len({v["id"] for v in trucks.get(k, {}).get("front", []) + trucks.get(k, {}).get("rear", [])})
    size_weight: dict = {}
    for k in keys:
        size_weight[k[0]] = size_weight.get(k[0], 0) + count_of(k)
    lines = []
    for k in sorted(keys, key=lambda k: (-size_weight[k[0]], k[0], -count_of(k), k[1])):
        n, mn = ready.get(k, 0), mins.get(k, 0)
        axles = trucks.get(k, {})
        lines.append({"size": k[0], "fit": k[1], "on_hand": n, "redo": redo.get(k, 0), "min": mn, "low": n < mn, "trucks": count_of(k),
                      "axle": "front" if axles.get("front") and not axles.get("rear") else "rear" if axles.get("rear") and not axles.get("front") else "",
                      "fits": fits_text(k[1], axles)})
    recent = supabase.select("tyre_stock_moves", {"select": "*", "order": "moved_on.desc,created_at.desc", "limit": "60"})
    by_id = {v["id"]: v for v in vehicles}
    counted_days = [str(r["counted_on"]) for r in size_rows if r.get("counted_on")]
    fits = sorted({k[1] for k in keys if k[1]})
    return {"ready": True, "reasons": REASONS, "kinds": KIND_TEXT, "states": STATES, "fits": fits,
            "sizes": sorted({k[0] for k in keys}),
            "lines": lines, "redo": redo_units(moves_all, today),
            "totals": {"ready": sum(n for n in ready.values() if n > 0), "redo": sum(n for n in redo.values() if n > 0),
                       "low": sum(1 for l in lines if l["low"]), "no_min": sum(1 for l in lines if not l["min"] and (l["on_hand"] or l["trucks"]))},
            "moves": [{**m, "truck": truck_label(by_id[m["vehicle_id"]]) if m.get("vehicle_id") in by_id else ""} for m in recent],
            "bill_lines": _waiting_bill_lines(redo, {k: count_of(k) for k in trucks}),
            "last_count": max(counted_days) if counted_days else None}


def _clean_size(value) -> str:
    s = store_size(value)
    if not s:
        raise InvalidTyre("ขนาดยางไม่ถูกต้อง เช่น 225/75R14 หรือ 7.50-16")
    return s


def _clean_fit(value) -> str:
    f = (_text(value, 40) or "").strip()
    if not f:
        raise InvalidTyre("เลือกรุ่นรถที่ล้อนี้ใส่ได้ (เช่น D-Max, Revo, NLR)")
    return f


def _clean_qty(value, most: int = 100) -> int:
    qty = _int(value, "จำนวน") or 0
    if not 1 <= qty <= most:
        raise InvalidTyre(f"จำนวนต้อง 1–{most}")
    return qty


def _balance(size: str, fit: str, state: str) -> int:
    return balances([m for m in _all_moves() if m["size"] == size and (m.get("fit") or "") == fit]).get((size, fit, state), 0)


def add_moves(data: dict) -> dict:
    """ซื้อเข้า (+n) or ทิ้ง (-n) straight from the store (ready wheels)."""
    from app.service_plan import today_th
    _require()
    kind = data.get("kind")
    if kind not in ("purchase", "scrap"):
        raise InvalidTyre("เลือกว่าเป็นการซื้อเข้าหรือทิ้ง")
    size, fit = _clean_size(data.get("size")), _clean_fit(data.get("fit"))
    qty = _clean_qty(data.get("qty"))
    moved_on = _date(data.get("moved_on"), "วันที่", today_th()) or today_th().isoformat()
    _move(size, qty if kind == "purchase" else -qty, kind, moved_on, fit=fit, brand=_text(data.get("brand"), 60), notes=_text(data.get("notes"), 200))
    return stock_view()


def send_redo(data: dict) -> dict:
    """A rim goes to รอใส่ยางใหม่: from the ready wheels (its tyre is finished) or one that was never in the store."""
    from app.service_plan import today_th
    _require()
    size, fit = _clean_size(data.get("size")), _clean_fit(data.get("fit"))
    qty = _clean_qty(data.get("qty"), 20)
    day = _date(data.get("moved_on"), "วันที่", today_th()) or today_th().isoformat()
    notes = _text(data.get("notes"), 200)
    if data.get("source") == "ready":
        have = _balance(size, fit, "ready")
        if have < qty:
            raise InvalidTyre(f"{size} {fit} พร้อมใช้มีแค่ {have} — ถ้ากระทะนี้ไม่ได้อยู่ในพร้อมใช้ เลือก “กระทะที่ไม่ได้นับไว้”")
        _move(size, -qty, "redo", day, fit=fit, state="ready", notes=notes or "ยางหมด ส่งรอใส่ยางใหม่")
    _move(size, qty, "redo", day, fit=fit, state="redo", notes=notes)
    return stock_view()


def _refit(size: str, fit: str, qty: int, day: str, *, brand=None, notes=None, purchase_line_id=None) -> None:
    have = _balance(size, fit, "redo")
    if have < qty:
        raise InvalidTyre(f"{size} {fit} รอใส่ยางใหม่มีแค่ {have} กระทะ")
    _move(size, -qty, "refit", day, fit=fit, state="redo", brand=brand, notes=notes, purchase_line_id=purchase_line_id)
    _move(size, qty, "refit", day, fit=fit, state="ready", brand=brand, notes=notes, purchase_line_id=purchase_line_id)


def refit(data: dict) -> dict:
    """The new tyre is on a waiting rim, with no bill to match (the bill path is link_bill_line)."""
    from app.service_plan import today_th
    _require()
    size, fit = _clean_size(data.get("size")), _clean_fit(data.get("fit"))
    day = _date(data.get("moved_on"), "วันที่", today_th()) or today_th().isoformat()
    _refit(size, fit, _clean_qty(data.get("qty"), 20), day, brand=_text(data.get("brand"), 60), notes=_text(data.get("notes"), 200))
    return stock_view()


def link_bill_line(line_id: str, data: dict) -> dict:
    """A tyre-bill line into the store: "refit" (new tyres on waiting rims), "purchase" (new wheels), or "skip" (not a wheel)."""
    _require()
    try:
        line_id = str(uuid.UUID(str(line_id)))
    except ValueError:
        raise NotFound()
    rows = supabase.select("purchase_lines", {"select": "id,description,bill_id,purchase_bills(bill_date,bill_no,purpose,vendor_name)", "id": f"eq.{line_id}", "limit": "1"})
    if not rows or (rows[0].get("purchase_bills") or {}).get("purpose") != "tyres":
        raise NotFound()
    line, bill = rows[0], rows[0]["purchase_bills"]
    if supabase.select("tyre_stock_moves", {"select": "id", "purchase_line_id": f"eq.{line_id}", "limit": "1"}):
        raise InvalidTyre("บรรทัดนี้เข้าสต็อกยางแล้ว")
    action = data.get("action")
    if action == "skip":
        supabase.update("purchase_lines", {"id": f"eq.{line_id}"}, {"tyre_skipped": True})
        return stock_view()
    if action not in ("refit", "purchase"):
        raise InvalidTyre("เลือกว่าบรรทัดนี้คืออะไร")
    size, fit, qty = _clean_size(data.get("size")), _clean_fit(data.get("fit")), _clean_qty(data.get("qty"), 50)
    note = " · ".join(x for x in (f"จากบิล {bill.get('bill_no')}" if bill.get("bill_no") else "จากบิล", line["description"][:80]) if x)
    day = str(bill["bill_date"])
    if action == "refit":
        _refit(size, fit, qty, day, notes=note, purchase_line_id=line_id)
    else:
        _move(size, qty, "purchase", day, fit=fit, notes=note, purchase_line_id=line_id)
    return stock_view()


def unlink_bill_line(line_id: str) -> dict:
    """Undo a match: what that bill line put in the store comes out again, and it waits in the list again."""
    _require()
    try:
        line_id = str(uuid.UUID(str(line_id)))
    except ValueError:
        raise NotFound()
    supabase.delete("tyre_stock_moves", {"purchase_line_id": f"eq.{line_id}"})
    supabase.update("purchase_lines", {"id": f"eq.{line_id}"}, {"tyre_skipped": False})
    return stock_view()


def count_stock(data: dict) -> dict:
    """The real count of ready wheels: {counts: [{size, fit, qty}]}. Each line that differs gets a correction; the differences are returned."""
    from app.service_plan import today_th
    _require()
    raw = data.get("counts") if isinstance(data.get("counts"), list) else []
    counted: dict = {}
    for r in raw:
        if not isinstance(r, dict) or r.get("qty") is None or str(r.get("qty")).strip() == "":
            continue
        size, fit = _clean_size(r.get("size")), _clean_fit(r.get("fit"))
        counted[(size, fit)] = _int(r.get("qty"), f"จำนวน {size} {fit}") or 0
    if not counted:
        raise InvalidTyre("ใส่จำนวนที่นับได้อย่างน้อยหนึ่งรายการ")
    day = today_th().isoformat()
    ready = {(s, f): n for (s, f, st), n in balances(_all_moves()).items() if st == "ready"}
    diffs = count_diffs(counted, ready)
    for d in diffs:
        _move(d["size"], d["diff"], "count", day, fit=d["fit"], notes=f"นับจริง {d['counted']} เส้น (ระบบ {d['expected']})")
    now = datetime.now(timezone.utc).isoformat()
    supabase.insert("tyre_stock_sizes", [{"size": s, "fit": f, "min_qty": _min_of(s, f), "counted_on": day, "updated_at": now} for s, f in counted],
                    on_conflict="size,fit")
    return {**stock_view(), "diffs": diffs, "counted_on": day}


def _min_of(size: str, fit: str) -> int:
    rows = supabase.select("tyre_stock_sizes", {"select": "min_qty", "size": f"eq.{size}", "fit": f"eq.{fit}", "limit": "1"})
    return rows[0]["min_qty"] if rows else 0


def set_min(data: dict) -> dict:
    _require()
    size, fit = _clean_size(data.get("size")), _clean_fit(data.get("fit"))
    n = _int(data.get("min"), "ขั้นต่ำ") or 0
    if n > 50:
        raise InvalidTyre("ขั้นต่ำมากเกินไป")
    rows = supabase.select("tyre_stock_sizes", {"select": "counted_on", "size": f"eq.{size}", "fit": f"eq.{fit}", "limit": "1"})
    supabase.insert("tyre_stock_sizes", [{"size": size, "fit": fit, "min_qty": n, "counted_on": rows[0]["counted_on"] if rows else None,
                                          "updated_at": datetime.now(timezone.utc).isoformat()}], on_conflict="size,fit")
    return stock_view()


def low_sizes() -> list[dict]:
    """The lines below their minimum (for reminders)."""
    try:
        return [s for s in stock_view()["lines"] if s["low"]]
    except supabase.SupabaseError:
        return []
