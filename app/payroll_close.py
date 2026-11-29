"""
ปิดงวด -- the owner closes a pay month on the pay page (owner, 29 Nov 2026: "i want this page to have full details ... so i know the
สะสมคงยกมา ยกไป too"; his answer: a ปิดงวด button, owner only, with a confirm that lists what is still yellow / red; the month's figures
frozen; the page then shows the stored figures with a "ปิดงวดแล้ว dd/mm/yyyy" banner and a way to reopen, owner only).

close(): the month must have ended, not be one HQ worked out, not be closed already, and the month before must be closed or HQ's (the
savings carry over from it: this month's สะสมยกมา is its สะสมยกไป). The answer is built afresh (never the cache) and must give the very
figures the owner confirmed (payroll_money.fingerprint) -- else 409, so nothing he did not see is stored. Then this month's loan
instalments are recorded (loans.apply_month: the same, idempotent entries the 26th job writes), the month is built again on them, its
lines are written, and the closed row LAST (it is the commit flag: lines without it are never read). Every cached answer is forgotten:
the next month's carry-over just changed.

reopen(): only the newest closed month (the chain is opened from its end). First the closed figures are copied, whole, to
pay_closing_archive (the answer, totals, open items and every line: HQ may already have printed slips from them, and closing the month
again replaces the row and its lines -- review, 29 Nov 2026); then the row becomes 'reopened' with who / when / why; the lines stay
(ignored from then on) and so do the loan entries (the 26th job's own). Nothing else of the month is touched.

Tables: pay_closings + pay_closing_lines + pay_closing_archive (schema_v99.sql, RLS, backed up). This module and payroll_rules are the only writers of pay
data; app/payroll.py only reads. The answer stored carries no account number: the pay page never reads one.
"""
from __future__ import annotations

import json
from datetime import date, datetime, timezone
from typing import Optional

from app import loans as loan_rules
from app import payroll as pw
from app import payroll_money as pm
from app.accounting import period_bounds

CHUNK = 200                                       # lines written per request
NEED = f"ยังปิดงวดไม่ได้ — ต้องรันไฟล์ {pw.NEEDS_CLOSE} ใน Supabase ก่อน"
CHANGED = "ตัวเลขเปลี่ยนตั้งแต่เปิดหน้า — โหลดใหม่แล้วกดปิดงวดอีกครั้ง"


def _missing_table(exc: Exception) -> bool:
    return any(x in str(exc) for x in pw.NO_TABLE)


def header(month: str) -> Optional[dict]:
    """The pay_closings row of a month (None: never closed). Raises PayrollError when schema_v99.sql is not run."""
    from app import supabase
    try:
        rows = supabase.select("pay_closings", {"select": pw.SELECTS["pay_closings"] + ",history", "month": f"eq.{month}", "limit": "1"})
    except supabase.SupabaseError as exc:
        if _missing_table(exc):
            raise pw.PayrollError(NEED)
        raise
    return rows[0] if rows else None


def is_closed(month: str) -> bool:
    """Is this pay month closed? (No table yet = nothing is closed.) payroll_rules refuses a month-specific edit of a closed month."""
    try:
        h = header(month)
    except pw.PayrollError:
        return False
    return bool(h and h.get("status") == "closed")


def _plain(x):
    """The answer as JSON the database takes (dates as text)."""
    return json.loads(json.dumps(x, ensure_ascii=False, default=str))


def _build(month: str, today: date) -> dict:
    return pw.build(pw._read(month), month, today)


def _check(out: dict, fingerprint: str) -> None:
    if not out["can_close"]["ok"]:
        raise pw.PayrollError(out["can_close"]["why"])
    if not fingerprint or out["fingerprint"] != str(fingerprint):
        raise pw.PayrollConflict(CHANGED)


def stored(out: dict, by: str, now: datetime) -> dict:
    """The answer as it is kept: every person's money marked closed, the banner filled in."""
    keep = _plain(out)
    for p in keep.get("people") or []:
        if isinstance(p.get("money"), dict):
            p["money"]["source"] = "closed"
    keep["closing"] = {"closed_on": now.date().isoformat(), "closed_at": now.isoformat(), "by": by, "fingerprint": out["fingerprint"]}
    keep["can_close"] = {"ok": False, "why": "ปิดงวดแล้ว"}
    return keep


def close(month, fingerprint, by: str, today: date, now: Optional[datetime] = None) -> dict:
    """POST /api/payroll/close {month, fingerprint}: the owner closes the month (see the module's words). -> the month as the page now
    shows it (served from what was stored)."""
    from app import supabase
    month = pw.parse_month(month)
    had = header(month)
    if had and had.get("status") == "closed":
        raise pw.PayrollError(f"งวด {pw.my(month)} ปิดแล้ว")
    if today <= period_bounds(month)[1]:
        raise pw.PayrollError(f"งวดยังไม่จบ (ถึง {pw.dmy(period_bounds(month)[1])})")
    _check(_build(month, today), fingerprint)                 # what he saw, before anything is written
    if loan_rules.has_v23():
        loan_rules.apply_month(month, note=f"หักเงินเดือน {month} (บันทึกเมื่อปิดงวด)")
    out = _build(month, today)                                # on the recorded instalments: the same figures
    _check(out, fingerprint)
    now = now or datetime.now(timezone.utc)
    keep = stored(out, by, now)
    lines = [_plain(r) for r in pm.closing_lines(month, out["people"])]
    supabase.delete("pay_closing_lines", {"month": f"eq.{month}"})                 # a month closed before and reopened: its old lines go
    for i in range(0, len(lines), CHUNK):
        supabase.insert("pay_closing_lines", lines[i:i + CHUNK])
    history = list((had or {}).get("history") or [])          # reopen() put the earlier close / reopen pair there
    row ={"month": month, "status": "closed", "closed_at": now.isoformat(), "closed_by": by, "reopened_at": None, "reopened_by": None, "reopen_note": None,
           "fingerprint": out["fingerprint"], "totals": _plain({f: v["totals"] for f, v in out["forms"].items()}), "open_items": _plain(out["close_check"]),
           "answer": keep, "history": history}
    supabase.insert("pay_closings", [row], on_conflict="month")                    # last: the commit flag
    pw.forget()
    return pw.served(month, today, {**row, "answer": keep})


def reopen(month, note, by: str, today: date, now: Optional[datetime] = None) -> dict:
    """POST /api/payroll/reopen {month, note}: the owner opens a closed month again -- the newest closed one only (a later closed month's
    balances come from this one). The closed figures go to pay_closing_archive first; the row stays, as 'reopened', with who / when /
    why; its lines are kept and ignored."""
    from app import supabase
    month = pw.parse_month(month)
    had = header(month)
    if not had or had.get("status") != "closed":
        raise pw.PayrollError(f"งวด {pw.my(month)} ยังไม่ได้ปิด")
    after = pw.add_month(month, 1)
    if is_closed(after):
        raise pw.PayrollError(f"ต้องเปิดงวด {pw.my(after)} ก่อน (ยอดยกมาของงวดนั้นมาจากงวดนี้)")
    now = now or datetime.now(timezone.utc)
    text = pw._norm(note)[:300] or None
    # the figures as they were closed, whole, before anything changes: a later close replaces the row and its lines
    full = supabase.select("pay_closings", {"select": pw.SELECTS["pay_closing_full"], "month": f"eq.{month}", "limit": "1"})
    lines = supabase.select_all("pay_closing_lines", {"select": pw.SELECTS["pay_closing_archive_lines"], "month": f"eq.{month}", "order": "employee_id.asc"})
    old = full[0] if full else {}
    supabase.insert("pay_closing_archive", [_plain({"month": month, "closed_at": had.get("closed_at"), "closed_by": had.get("closed_by"),
                                                    "reopened_at": now.isoformat(), "reopened_by": by, "reopen_note": text,
                                                    "fingerprint": had.get("fingerprint"), "totals": old.get("totals"), "open_items": old.get("open_items"),
                                                    "answer": old.get("answer"), "lines": lines or []})])
    history = list(had.get("history") or []) + [{"closed_at": had.get("closed_at"), "closed_by": had.get("closed_by"), "reopened_at": now.isoformat(),
                                                  "reopened_by": by, "reopen_note": text, "fingerprint": had.get("fingerprint")}]
    supabase.update("pay_closings", {"month": f"eq.{month}"}, {"status": "reopened", "reopened_at": now.isoformat(), "reopened_by": by,
                                                              "reopen_note": text, "history": history})
    pw.forget()
    return {"month": month, "status": "reopened", "reopened_at": now.isoformat(), "by": by}
