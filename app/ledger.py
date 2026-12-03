"""The stock ledger's one rule for changing the past.

stock_moves holds in (+) / out (-) / count, and what is on the shelf is the plain sum. A count is stored as the CHANGE that brought the shelf
to the number counted on its date -- not the number itself. So when a move dated before a count is added, removed or changed later (a week's
paper keyed late, a sheet replaced, a bill edited or matched late, a back-dated ปรับยอด, a move deleted), the first count after it must take
that change the other way, or the shelf would no longer show what was counted that day. `reanchor` works out those corrections (pure);
`settle` writes them and gives back what to put back if the rest of the save fails.

A count is the last word on its day: it is worked out from everything dated on or before its date (on_hand until= is inclusive), so a change
dated the SAME day as a count is taken by that count too -- a delivery matched later on the day it was counted, a bill whose date is moved
onto or off the count's day, a same-day move deleted. (The weekly paper's เหลือ is written at the end of the week, and every sheet move is
dated the week's last day.) Of several counts on one day the first one saved takes it; the later ones already stand on it. Counts among
themselves go by when they were saved: a new count is the latest word on its day (a same-day recount is not swallowed by the morning's
count), and a count taken out is taken by the next count saved after it.
"""
from __future__ import annotations

import logging

from app import supabase

log = logging.getLogger(__name__)


def _day(value) -> str:
    return str(value or "")[:10]


def reanchor(ledger: list[dict], changes: list[dict]) -> dict:
    """ledger: the saved moves that stay (need id, item_id, kind, qty, move_date). changes: [{item_id, move_date, qty}] -- a move added (its
    qty) or taken out (minus its qty). Returns {count move id: its new qty} for the counts that absorb a change: for each change, the earliest
    count of that item dated on or after it. Counts later than that one are unaffected (it already holds the shelf at its number)."""
    counts = sorted((m for m in ledger if m.get("kind") == "count" and m.get("id")), key=lambda m: (_day(m.get("move_date")), str(m.get("created_at") or "")))
    out: dict = {}
    for ch in changes:
        qty = float(ch.get("qty") or 0)
        if not qty:
            continue
        d = _day(ch.get("move_date"))
        if ch.get("kind") == "count":                         # a count: only a count saved after it takes it (a new one has no created_at = the latest)
            at = (d, str(ch.get("created_at") or "\uffff"))
            hit = next((c for c in counts if c["item_id"] == ch["item_id"] and (_day(c.get("move_date")), str(c.get("created_at") or "")) > at), None)
        else:
            hit = next((c for c in counts if c["item_id"] == ch["item_id"] and _day(c.get("move_date")) >= d), None)
        if hit is None:
            continue
        out[hit["id"]] = round(out.get(hit["id"], float(hit["qty"])) - qty, 4)
    return out


def applied(ledger: list[dict], adjust: dict) -> list[dict]:
    """The ledger with the corrections from `reanchor` put in (for working out what comes next before anything is written)."""
    return [{**m, "qty": adjust[m["id"]]} if m.get("id") in adjust else m for m in ledger]


def settle(ledger: list[dict], changes: list[dict]) -> list[tuple]:
    """Write the corrections for `changes`. Returns [(move id, old qty)] so a save that fails after this can `undo` it."""
    adjust = reanchor(ledger, changes)
    return write(ledger, adjust)


def write(ledger: list[dict], adjust: dict) -> list[tuple]:
    before = {m["id"]: m["qty"] for m in ledger if m.get("id") in adjust}
    done: list[tuple] = []
    try:
        for move_id, qty in adjust.items():
            if float(before[move_id]) == float(qty):
                continue
            supabase.update("stock_moves", {"id": f"eq.{move_id}"}, {"qty": qty})
            done.append((move_id, before[move_id]))
    except Exception:
        undo(done)
        raise
    return done


def undo(done: list[tuple]) -> None:
    for move_id, qty in reversed(done):
        try:
            supabase.update("stock_moves", {"id": f"eq.{move_id}"}, {"qty": qty})
        except Exception:                                     # best effort: the error that got us here is the one the caller reports
            log.exception("could not put back stock count %s", move_id)


def moves_of(item_ids) -> list[dict]:
    """The saved moves of these items (what reanchor needs)."""
    ids = sorted({i for i in item_ids if i})
    if not ids:
        return []
    return supabase.select_all("stock_moves", {"select": "id,item_id,kind,qty,move_date,sheet_id,purchase_line_id,created_at",
                                               "item_id": f"in.({','.join(ids)})", "order": "id.asc"})
