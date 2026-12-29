"""
The checked ใบลงเวลา laid on the scan table -- pure: app/slip_scans.py's reading of a person's scans along his slip, in the shape the
เวลาทำงาน page draws (app/attendance.py build_month's days). Owner, 29 Dec 2026: "if ive checked it should be integrated into the table
somehow"; his order: the slip is checked first, the timetable second, and the decision made on the timetable is the final one.

For a person of a site with the hours rule (timeslip SITES day_minutes) whose slip is checked, his days become:
  ok       the scans cover what the row claims -- closes by itself; the day panel says the slip agrees
  short    scanned in and out, under the claim: d["need"] is the claim (12 hours with OT 3, not the plain 9)
  single   a scan alone -- ALWAYS his to decide, never proposed half a day ("if the single scan is worth doing half day for"); the
           slip's times, which end the scan fits and how far, beside it
  noscan   the slip says he came and there is no scan at all -- a day to decide (a flag of its own, with no scans)
and a day the slip calls off or leaves blank that has scans is shown with what the slip says and is not asked.
A slip that is read and not checked yet: the person's flagged days are held ("ตรวจใบก่อน"), not asked.

Nothing here writes or pays: the days pay takes are the slip's, less the owner's own decisions (app/payroll.py, kk scan decisions).
"""
from datetime import date, datetime, time, timedelta
from typing import Optional

from app import attendance, slip_scans

PENDING_WHY = "ใบลงเวลาของคนนี้ยังตรวจไม่เสร็จ — ตรวจใบก่อน แล้วค่อยตัดสินวันนี้"
FLAG = {"ok": "ok", "wait": "ok", "extra": "ok", "less": "short", "single": "single", "none": "noscan"}


def _hm(minutes: int) -> str:
    return f"{minutes // 60}:{minutes % 60:02d}"


def _hours(minutes: int) -> str:
    return f"{minutes // 60} ชม." if minutes % 60 == 0 else f"{_hm(minutes)} ชม."


def _t(dt: datetime) -> str:
    return dt.strftime("%H:%M")


def _pairs(row: dict) -> list[tuple[str, str]]:
    return [(str(row.get(i) or ""), str(row.get(o) or "")) for i, o in slip_scans.PAIRS if row.get(i) and row.get(o)]


def claim_words(row: Optional[dict], kind: str) -> str:
    """What the slip says of the day, in full: "08:00–20:00 OT 3", "08:00–17:00 + 17:00–08:00 (2 แรง)", "มา", "หยุด"."""
    if kind == "mark":
        return "มา"
    if kind != "work" or not row:
        return "หยุด" if kind == "off" else "ไม่ได้เขียนวันนี้"
    ot = row.get("ot") if isinstance(row.get("ot"), int) else 0
    return " + ".join(f"{a}–{b}" for a, b in _pairs(row)) + (" (2 แรง)" if float(row.get("worth") or 0) >= 2 else "") + (f" OT {ot}" if ot else "")


def claim_short(row: Optional[dict], kind: str) -> str:
    """The same for a cell of the grid: "08–20 +3", "2 แรง", "มา", "หยุด"."""
    if kind == "mark":
        return "มา"
    if kind != "work" or not row:
        return "หยุด" if kind == "off" else "ไม่เขียน"
    if float(row.get("worth") or 0) >= 2:
        return "2 แรง"
    ot = row.get("ot") if isinstance(row.get("ot"), int) else 0
    a, b = _pairs(row)[0]
    return "–".join(x[:2] if x.endswith(":00") else x for x in (a, b)) + (f" +{ot}" if ot else "")


def _card(s: dict, day: date) -> dict:
    out = {"in": _t(s["in"]), "out": _t(s["out"]) if s["out"] else None, "next_day": bool(s["out"] and s["out"].date() != s["in"].date()),
           "minutes": int((s["out"] - s["in"]).total_seconds() // 60) if s["out"] else 0}
    if s.get("exit") and not s["out"]:
        out.update({"exit": True, "exit_next": s["in"].date() > day})
    return out


def _lone_words(r: dict) -> str:
    said = []
    for x in r["lone"]:
        end, other = ("เข้า", "ออก") if x["end"] == "in" else ("ออก", "เข้า")
        near = x["gap"] is not None and x["gap"] <= slip_scans.NEAR
        said.append(f"สแกน {_t(x['at'])} " + (f"ตรงกับเวลา{end}ในใบ" if near else f"ห่างจากเวลา{end}ในใบ {_hm(x['gap'] or 0)} ชม.") + f" ไม่มีสแกน{other}")
    return " · ".join(said)


def slip_note(r: dict, row: Optional[dict]) -> dict:
    """d["slip"] of one read: {kind "read", status match | differ | info, cell (the grid's short line), why, facts {words}}."""
    words, short = claim_words(row, r["kind"]), claim_short(row, r["kind"])
    outside = " · สแกนอื่นนอกเวลาในใบ " + ", ".join(_t(s["in"]) for s in r.get("outside") or []) if r.get("outside") else ""
    v = r["verdict"]
    if v == "ok":
        return {"kind": "read", "status": "match", "cell": "", "why": "", "facts": {"words": f"{words} · ตรงกับสแกน{outside}"}}
    if v == "wait":
        return {"kind": "read", "status": "info", "cell": "รอสแกนออก", "text": "รอสแกนออก", "why": "กะนี้จบหลังสแกนล่าสุดที่โหลด — รอไฟล์สแกนถัดไป",
                "facts": {"words": words}}
    if v == "less":
        why = f"ใบลงเวลา {words} = {_hours(r['need'])} — สแกนได้ {_hm(r['minutes'])} ชม. ขาด {_hm(r['short'])}"
    elif v == "single":
        why = f"ใบลงเวลา {words} — {_lone_words(r)}"
    elif v == "none":
        why = f"ใบลงเวลาว่ามา {words} — ไม่มีสแกนเลย"
    else:
        why = f"ใบลงเวลา{'ว่าหยุด' if r['kind'] == 'off' else 'ไม่ได้เขียนวันนี้'} — แต่มีสแกน"
    return {"kind": "read", "status": "differ", "cell": short, "text": short, "why": why + outside, "facts": {"words": ""}}


def lay_person(p: dict, slip: dict, punches: list[datetime], reviews: list[dict], day_minutes: int, start: date, end: date,
               loaded_to: Optional[datetime] = None) -> dict:
    """One person's days rebuilt from his checked slip (timeslip.plain_slip) and his scans; his decisions stay on their dates."""
    rows = {r["date"]: r for r in slip.get("rows") or []}
    mine = sorted(x for x in punches if x >= datetime.combine(start - timedelta(days=1), time(12)))
    reads = [r for r in slip_scans.read_along(slip.get("rows") or [], mine, day_minutes, first=start, loaded_to=loaded_to)
             if start.isoformat() <= r["date"] <= end.isoformat()]
    by_date = {str(r["work_date"])[:10]: r for r in reviews if r.get("employee_id") == p["employee_id"]}
    days, singles = [], 0
    for r in reads:
        day = date.fromisoformat(r["date"])
        flag = FLAG[r["verdict"]]
        if flag == "single":
            singles += 1
        whole = r["kind"] == "work" and r["verdict"] in ("ok", "less")
        over = r["minutes"] - day_minutes * max(1, int(r["worth"])) if whole else 0
        rev = by_date.get(r["date"])
        days.append({"date": r["date"], "shifts": [_card(s, day) for s in r["shifts"]], "flag": flag, "minutes": r["minutes"],
                     "ot_minutes": over if over > attendance.LATE_GRACE else 0, "minor": False, "double": r["kind"] == "work" and r["worth"] >= 2,
                     "single_no": singles if flag == "single" else None, "suggest": None, "review": attendance.review_card(rev) if rev else None,
                     "need": r["need"], "slip": slip_note(r, rows.get(r["date"]))})
    seen = {d["date"] for d in days}
    for iso, rev in by_date.items():       # a day he added by hand where the slip and the scans are both silent: kept, as the page keeps it
        if rev.get("manual") and iso not in seen and start.isoformat() <= iso <= end.isoformat():
            days.append({"date": iso, "shifts": [], "flag": "manual", "minutes": 0, "ot_minutes": 0, "minor": False, "double": False,
                         "single_no": None, "suggest": None, "review": attendance.review_card(rev), "need": 0})
    days.sort(key=lambda d: d["date"])
    p["days"] = days
    p["counts"] = _counts(days)
    p["deduct"] = round(sum(d["review"]["deduct_amount"] for d in days if d["review"]), 2)
    summary = slip.get("summary") or {}
    p["slipread"] = {"state": "checked", "slip_id": slip.get("slip_id"), "box_days": summary.get("total_days"), "box_ot": summary.get("total_ot"),
                     "totals": slip_scans.totals(reads)}
    return p


ASKED = attendance.FLAGS + ("noscan",)


def _counts(days: list[dict]) -> dict:
    flagged = [d for d in days if d.get("flag") in ASKED and not d.get("held")]
    return {"days": len(days), "single": sum(d.get("flag") == "single" for d in days), "short": sum(d.get("flag") == "short" for d in days),
            "twice": sum(d.get("flag") == "twice" for d in days), "noscan": sum(d.get("flag") == "noscan" for d in days),
            "minor": sum(1 for d in days if d.get("minor")), "double": sum(1 for d in days if d.get("double")),
            "open": sum(not d.get("review") for d in flagged), "decided": sum(bool(d.get("review")) for d in flagged),
            "minutes": sum(d.get("minutes") or 0 for d in days), "ot_minutes": sum(d.get("ot_minutes") or 0 for d in days)}


def lay(out: dict, punches: dict[str, list[datetime]], reviews: list[dict], sites: dict, loaded_to: Optional[datetime] = None) -> dict:
    """The month (attendance.build_month's out) with every checked slip of `sites` laid on its person.
    sites: {branch: {"day_minutes", "slips": [timeslip.plain_slip], "pending": [{employee_id, ...}], "open_marks": [employee_id]}} --
    open_marks: slips marked on the date numbers whose dates nobody confirmed yet (nothing to hold the scans against)."""
    start, end = date.fromisoformat(out["start"]), date.fromisoformat(out["end"])
    loaded_to = loaded_to or max((max(v) for v in punches.values() if v), default=None)
    laid = waiting = 0
    for p in out.get("people") or []:
        site = sites.get(p.get("branch") or "")
        if not site or not site.get("day_minutes"):
            continue
        eid = p["employee_id"]
        slip = next((s for s in site.get("slips") or [] if s.get("employee_id") == eid), None)
        if slip is not None and eid not in (site.get("open_marks") or []):
            lay_person(p, slip, punches.get(eid) or [], reviews, site["day_minutes"], start, end, loaded_to)
            laid += 1
        elif any(x.get("employee_id") == eid for x in site.get("pending") or []) or slip is not None:
            for d in p.get("days") or []:
                if d.get("flag") in attendance.FLAGS and not d.get("review"):
                    d["held"] = "slip"
                    d["suggest"] = None
                    d["slip"] = {"kind": "pending", "status": "pending", "text": "", "why": PENDING_WHY, "facts": {"words": ""}}
            p["counts"] = {**(p.get("counts") or {}), **_counts(p.get("days") or [])}
            p["slipread"] = {"state": "pending"}
            waiting += 1
    people = out.get("people") or []
    totals = out.setdefault("totals", {})
    for k in ("days", "single", "short", "twice", "open", "decided", "ot_minutes"):
        totals[k] = sum((p.get("counts") or {}).get(k) or 0 for p in people)
    totals["suggested"] = sum(1 for p in people for d in p.get("days") or [] if d.get("suggest") and not d.get("review"))
    out["slipread"] = {"people": laid, "pending": waiting}
    return out
