"""
The fingerprint scans read ALONG a checked ใบลงเวลา -- pure: no database, no clock.

Owner, 29 Dec 2026, on แก่งคอย's timetable: "if ive checked it should be integrated into the table somehow ... Kaengkhoi is 9+3, then it
should check if they really worked 9 hours or 12 hours that day so it doesnt fix 12 hours like saraburi does" / "and the days they come
and dont come as well" / "overall goal of this is so that I can check if they worked full that day and basically if the single scan is
worth doing half day for, saraburi will be like this in the future".

Why along the slip: without one the timetable has to guess which scan opens a shift (app/attendance.py pair_month), and a crew that
turns between days and nights is guessed wrong -- SB-KK067, 08/12/2026: slip 20:00-08:00, scans 19:46 and 08:02 the morning after, shown
as a day shift 08:45-19:46. The checked slip says when each shift was, so every scan is read on the row it belongs to.

What a row CLAIMS is what pay takes from it, not its handwriting: the site's day (timeslip SITES day_minutes) for each shift it is
worth, and an hour for each hour of OT -- 08:00-20:00 with OT 3 = 12 hours, 05:00-15:00 with no OT = 9, 2 แรง = 18. The scans agree
when they cover that, half an hour short at most (GRACE; owner, 7 Dec 2026: "30 min is fine").

read_along() -> one result per date the slip or the scans speak about:
  {"date", "kind": work | mark | off | blank | none, "need": minutes claimed, "spans": the slip's shifts [(start, end)],
   "shifts": the scans [{"in", "out" | None, "exit": True on a scan alone at the end of a shift}], "minutes": scanned,
   "verdict": ok (the scans cover the claim) | wait (the shift ends after the last scan loaded: the next file has its scans) | less (both ends scanned, under the claim: "short" minutes) | single (a scan alone:
              "lone" [{"at", "end": in | out, "gap": minutes from that time on the slip}]) | none (the slip says he came, no scan)
              | extra (scans on a day the slip calls off or leaves blank)}
A day off with no scans is not listed.
"""
from datetime import date, datetime, time, timedelta
from typing import Optional

GRACE = 30                         # minutes the scans may be under the claim (owner, 7 Dec 2026: "30 min is fine")
NEAR = 30                          # a scan alone this close to a time on the slip is that time's scan
REACH = timedelta(hours=8)         # a scan this far outside a row's written hours is still read on that row
DUP = timedelta(minutes=30)        # a second scan this soon after the first is the same scan pressed twice (attendance.DUP_GAP)
FREE_SHIFT = timedelta(hours=16)   # two scans on days the slip does not claim are one shift when no further apart
PAIRS = (("d_in", "d_out"), ("n_in", "n_out"))


def _clock(value) -> Optional[int]:
    try:
        h, m = str(value).split(":")
        return int(h) * 60 + int(m) if 0 <= int(h) < 24 and 0 <= int(m) < 60 else None
    except (ValueError, AttributeError):
        return None


def spans_of(row: dict) -> list[tuple[datetime, datetime]]:
    """A slip row's shifts as moments: an out at or before its in is the next morning, and the second pair never starts before the
    first one ended (08:00-17:00 then 17:00-08:00; 20:00-08:00 then 08:00-17:00)."""
    base = datetime.combine(date.fromisoformat(row["date"]), time())
    out, after = [], None
    for i, o in PAIRS:
        a, b = _clock(row.get(i)), _clock(row.get(o))
        if a is None or b is None:
            continue
        start = base + timedelta(minutes=a)
        while after is not None and start < after:
            start += timedelta(days=1)
        end = datetime.combine(start.date(), time()) + timedelta(minutes=b)
        if end <= start:
            end += timedelta(days=1)
        out.append((start, end))
        after = end
    return out


def claim_of(row: dict, day_minutes: int) -> Optional[dict]:
    """What one slip row says of its date: {date, kind, spans, need, worth, ot}; None for a row that could not be read."""
    status = row.get("status")
    if status == "unread":
        return None
    spans = spans_of(row) if status == "written" else []
    ot = row.get("ot") if isinstance(row.get("ot"), int) else 0
    worth = float(row.get("worth") or 0) or float(len(spans))
    kind = "work" if spans else "mark" if status in ("written", "marked") else "off" if status == "off" else "blank"
    return {"date": row["date"], "kind": kind, "spans": spans, "worth": worth if kind in ("work", "mark") else 0.0, "ot": ot,
            "need": int(day_minutes * worth + 60 * ot) if kind == "work" else 0}


def _dedupe(punches: list[datetime]) -> list[datetime]:
    kept: list[datetime] = []
    for p in sorted(punches):
        if not kept or p - kept[-1] >= DUP:
            kept.append(p)
    return kept


def _windows(claims: list[dict]) -> list[tuple[datetime, datetime, dict]]:
    """Each working row's stretch of the clock: REACH around its hours, shared half and half with the rows beside it."""
    work = sorted((c for c in claims if c["kind"] == "work"), key=lambda c: c["spans"][0][0])
    out = []
    for i, c in enumerate(work):
        lo, hi = c["spans"][0][0] - REACH, c["spans"][-1][1] + REACH
        if i:
            prev_end = work[i - 1]["spans"][-1][1]
            lo = max(lo, min(c["spans"][0][0], prev_end + (c["spans"][0][0] - prev_end) / 2))
        if i + 1 < len(work):
            nxt = work[i + 1]["spans"][0][0]
            end = c["spans"][-1][1]
            hi = min(hi, max(nxt if nxt < end else end, end + (nxt - end) / 2) if nxt >= end else nxt)
        out.append((lo, hi, c))
    return out


def _pair(mine: list[datetime], spans: list[tuple[datetime, datetime]]) -> list[dict]:
    """A row's scans as shifts: each scan is the in or the out it lies nearest; an in then an out is a shift, anything else a scan alone.
    Scans that all lie nearest one and the same time are a shift at other hours than the slip's: paired as they come."""
    ends = [(t, kind, k) for k, (a, b) in enumerate(spans) for t, kind in ((a, "in"), (b, "out"))]
    labels = []
    for p in mine:
        opened = bool(labels) and labels[-1][0] == "in"
        labels.append(min(ends, key=lambda e: (abs((p - e[0]).total_seconds()), 0 if (e[1] == "out") == opened else 1))[1:])
    if len(mine) >= 2 and len(set(labels)) == 1:
        return [{"in": mine[i], "out": mine[i + 1] if i + 1 < len(mine) else None, "exit": False} for i in range(0, len(mine), 2)]
    shifts, opened = [], None
    for p, (kind, _) in zip(mine, labels):
        if kind == "in":
            if opened is not None:
                shifts.append({"in": opened, "out": None, "exit": False})
            opened = p
        elif opened is not None:
            shifts.append({"in": opened, "out": p, "exit": False})
            opened = None
        else:
            shifts.append({"in": p, "out": None, "exit": True})
    if opened is not None:
        shifts.append({"in": opened, "out": None, "exit": False})
    return shifts


def _minutes(shifts: list[dict]) -> int:
    return sum(int((s["out"] - s["in"]).total_seconds() // 60) for s in shifts if s["out"])


def _lone(shifts: list[dict], spans: list[tuple[datetime, datetime]]) -> list[dict]:
    out = []
    for s in shifts:
        if s["out"] is None:
            end = "out" if s["exit"] else "in"
            out.append({"at": s["in"], "end": end,
                        "gap": min(int(abs((s["in"] - (b if end == "out" else a)).total_seconds()) // 60) for a, b in spans) if spans else None})
    return out


def read_along(rows: list[dict], punches: list[datetime], day_minutes: int, first: Optional[date] = None,
               loaded_to: Optional[datetime] = None) -> list[dict]:
    """The scans of one person against his slip's rows (timeslip.plain_slip's "rows"), see the module's words.
    first: the period's first day -- a scan alone on its morning that no row reaches is the exit of the night before the period, not a
    scan on a day off. loaded_to: the last scan loaded of anyone -- a shift the slip ends after it is not "a scan alone" or "no scan"
    but "wait": its scans are in the next file."""
    claims = [c for c in (claim_of(r, day_minutes) for r in rows) if c]
    by_date = {c["date"]: c for c in claims}
    windows = _windows(claims)
    kept = _dedupe(punches)
    taken: dict[str, list[datetime]] = {}
    free: list[datetime] = []
    for p in kept:
        home = next((c for lo, hi, c in windows if lo <= p < hi), None)
        if home is not None:
            taken.setdefault(home["date"], []).append(p)
        else:
            free.append(p)
    # a shift that runs straight into the next row's (a night, then a day from the same hour): the one scan at the join ends the first
    # and opens the second
    for (_, _, a), (_, _, b) in zip(windows, windows[1:]):
        join = b["spans"][0][0]
        if abs((join - a["spans"][-1][1]).total_seconds()) <= NEAR * 60:
            for p in (taken.get(a["date"]) or []) + (taken.get(b["date"]) or []):
                if abs((p - join).total_seconds()) <= NEAR * 60:
                    for c in (a, b):
                        if p not in taken.setdefault(c["date"], []):
                            taken[c["date"]] = sorted(taken[c["date"]] + [p])
    if first is not None:
        free = [p for i, p in enumerate(free) if not (p.date() == first and p.hour < 12 and (i == 0 or free[i - 1].date() < first)
                                                      and (i + 1 == len(free) or free[i + 1] - p > FREE_SHIFT or free[i + 1].date() > first))]
    # scans no working row reaches: shifts of their own, on the date they began
    loose: dict[str, list[dict]] = {}
    i = 0
    while i < len(free):
        p, q = free[i], free[i + 1] if i + 1 < len(free) else None
        between = q is not None and any(p < x < q for got in taken.values() for x in got)
        if q is not None and q - p <= FREE_SHIFT and not between:
            loose.setdefault(p.date().isoformat(), []).append({"in": p, "out": q, "exit": False})
            i += 2
        else:
            loose.setdefault(p.date().isoformat(), []).append({"in": p, "out": None, "exit": False})
            i += 1
    out = []
    for iso in sorted(set(by_date) | set(loose)):
        c = by_date.get(iso) or {"date": iso, "kind": "none", "spans": [], "worth": 0.0, "ot": 0, "need": 0}
        more = loose.get(iso) or []
        if c["kind"] == "work":
            shifts = _pair(taken.get(iso) or [], c["spans"])
            minutes, lone = _minutes(shifts), _lone(shifts, c["spans"])
            verdict = "none" if not shifts else "single" if lone else "ok" if minutes >= c["need"] - GRACE else "less"
            if loaded_to is not None and c["spans"][-1][1] > loaded_to and (verdict == "none" or (verdict == "single" and not any(x["end"] == "out" for x in lone))):
                verdict = "wait"                       # the file ends before this shift did
            res = {**c, "shifts": shifts, "minutes": minutes, "verdict": verdict, "lone": lone, "outside": more,
                   **({"short": c["need"] - minutes} if verdict == "less" else {})}
        elif c["kind"] == "mark":
            res = {**c, "shifts": more, "minutes": _minutes(more), "verdict": "ok" if more else "none", "lone": [], "outside": []}
        elif more:
            res = {**c, "shifts": more, "minutes": _minutes(more), "verdict": "extra", "lone": [], "outside": []}
        else:
            continue
        out.append(res)
    return out


def totals(reads: list[dict]) -> dict:
    """The days on both sides (owner, 29 Dec 2026: "and the days they come and dont come as well"): the dates the slip says he came and
    what it counts them as, the dates with a scan, and how they meet."""
    came = [r for r in reads if r["kind"] in ("work", "mark")]
    scanned = [r for r in reads if r["shifts"]]
    return {"slip_dates": len(came), "slip_days": sum(r["worth"] for r in came), "scan_dates": len(scanned),
            "both": sum(1 for r in came if r["shifts"]), "slip_only": sum(1 for r in came if not r["shifts"]),
            "scan_only": sum(1 for r in reads if r["verdict"] == "extra"),
            "single": sum(1 for r in reads if r["verdict"] == "single"), "less": sum(1 for r in reads if r["verdict"] == "less")}
