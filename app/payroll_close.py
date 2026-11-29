"""
ส่งออกแล้ว -- the record of a form's pay month as the owner exported it (owner, 29 Nov 2026: "i think it should wait til everything is
ready? but like i think ปิดงวด sounds like i wont be able to fix anything. I think an export button with status telling me to clear
undone items first would be more appropriate??"). It replaces the old close / reopen: nothing is ever locked, the pay page always works
the month out from the latest data, and the owner can fix anything at any time. What is kept is only what was handed out: each form's
figures the moment its final Excel was downloaded (POST /api/payroll/export, app/payroll_export.py export()), so that

  * next month's สะสมยกมา starts from the exported สะสมยกไป (payroll.build reads the lines of every exported form), and
  * the page can say "ส่งออกแล้ว dd/mm/yyyy hh:mm โดย ..." -- or, when the figures changed since, that the file should be downloaded again.

record(): called by the export only once payroll.export_status says the form is ready and the figures are the very ones the owner saw.
Per month AND form: one pay_closings row a month (status closed = some form of it was exported), its answer.exports = {form: {at, by,
fingerprint, people}}; the lines of the form's people in pay_closing_lines (one a person: a person is on one form). Exporting a form again
replaces its record -- the record before it is copied, whole (its entry and its lines), to pay_closing_archive first (HQ may already
have printed slips from it). Downloading again with the figures unchanged writes nothing: the record stays the first hand-out's (review,
29 Nov 2026: five downloads made five archive rows and moved the time shown). The lines are written first and the row LAST: a line
whose form is not in the row's exports is never read; the new lines are upserted before the form's lines no longer in it are deleted,
so a write that fails halfway never leaves the record before it short of lines (review, 29 Nov 2026).

LOCK: one export at a time (review, 29 Nov 2026: the two forms' downloads pressed together each read the month's row, then each wrote
it back with its own form only -- one record lost). The app is one uvicorn process (Dockerfile), so a process lock is enough; the
export (app/payroll_export.py) holds it from its readiness check to the record, record() takes it again (re-entrant).

FORMS (owner, 29 Nov 2026: "dont forget to แยกสาขา" ... "one sheet only required"): drv / fac are สระบุรี's two, kk แก่งคอย's one.
pay_closing_lines.form takes kk only once schema_v103.sql is in: until then export_status refuses the kk form ("ต้องรัน schema_v103.sql
ก่อน"), and should a record be tried anyway the database's CHECK refuses its lines -- before anything of it is written (the lines go
first, all of the one form) -- and the same words are said. A person has one line a month whichever form key it is under: an export
of kk moves a แก่งคอย person's line recorded under drv before แก่งคอย was counted (held, information only) to kk.

Tables: pay_closings + pay_closing_lines + pay_closing_archive (schema_v99.sql, RLS, backed up) + pay_forms (schema_v103.sql). This module and
payroll_rules are the only writers of pay data; app/payroll.py only reads. Nothing stored carries an account number: the pay page never
reads one.
"""
from __future__ import annotations

import json
import threading
from datetime import datetime, timezone
from typing import Optional

from app import payroll as pw
from app import payroll_money as pm

CHUNK = 200                                       # lines written per request
NEED = f"ยังส่งออกไม่ได้ — ต้องรันไฟล์ {pw.NEEDS_CLOSE} ใน Supabase ก่อน"
CHECK_FAILED = "23514"                            # PostgreSQL: a CHECK refused the row (pay_closing_lines.form without schema_v103.sql)
LOCK = threading.RLock()                          # one export at a time (see above)


def _missing_table(exc: Exception) -> bool:
    return any(x in str(exc) for x in pw.NO_TABLE)


def _plain(x):
    """As JSON the database takes (dates as text)."""
    return json.loads(json.dumps(x, ensure_ascii=False, default=str))


def header(month: str) -> Optional[dict]:
    """The pay_closings row of a month, whole (None: nothing of it exported). Raises PayrollError when schema_v99.sql is not run."""
    from app import supabase
    try:
        rows = supabase.select("pay_closings", {"select": pw.SELECTS["pay_closing_full"], "month": f"eq.{month}", "limit": "1"})
    except supabase.SupabaseError as exc:
        if _missing_table(exc):
            raise pw.PayrollError(NEED)
        raise
    return rows[0] if rows else None


def exports_of(row: Optional[dict]) -> dict:
    """{form: entry} of a pay_closings row (payroll.exported_forms: a row from before the change, without exports, counts for both)."""
    if not row or row.get("status") != "closed" or not row.get("month"):
        return {}
    ex = row["answer"].get("exports") if isinstance(row.get("answer"), dict) else None
    return pw.exported_forms([{**row, "exports": ex}]).get(row["month"], {})


def record(month: str, form: str, out: dict, by: str, now: Optional[datetime] = None) -> dict:
    """Record that this form of the month was exported with the figures of `out` (payroll.build's answer; the caller checked that
    export_status is ready and is what the owner saw). -> the entry kept {at, by, fingerprint, people}. The form's record before it,
    if any, goes to pay_closing_archive first; the very same figures recorded already: that record, nothing written."""
    with LOCK:
        return _record(month, form, out, by, now)


def _record(month: str, form: str, out: dict, by: str, now: Optional[datetime]) -> dict:
    from app import supabase
    st = out["export"][form]
    if not st["ok"] or st["hq"]:
        raise pw.PayrollError(st.get("button") or "ยังส่งออกไม่ได้")
    now = now or datetime.now(timezone.utc)
    had = header(month)                                       # read under the lock: the other form's record is kept as it is now
    exports = exports_of(had)
    old = exports.get(form)
    if old and old.get("fingerprint") == st["fingerprint"]:
        return dict(old)                                      # downloaded again, unchanged: the record of the first hand-out
    people = [p for p in out["people"] if p.get("money") and p["money"]["form"] == form]       # the held ones too: information only
    lines = [_plain(r) for r in pm.closing_lines(month, people)]
    if old:
        # the figures exported before, whole, before anything changes: HQ may already have printed slips from them
        before = supabase.select_all("pay_closing_lines", {"select": pw.SELECTS["pay_closing_archive_lines"], "month": f"eq.{month}",
                                                           "form": f"eq.{form}", "order": "employee_id.asc"})
        supabase.insert("pay_closing_archive", [_plain({
            "month": month, "closed_at": old.get("at"), "closed_by": old.get("by"), "reopened_at": now.isoformat(), "reopened_by": by,
            "reopen_note": f"ส่งออกใหม่ ({pm.FORMS[form]})", "fingerprint": old.get("fingerprint"),
            "totals": {form: ((had or {}).get("totals") or {}).get(form)}, "open_items": {form: []},
            "answer": {"form": form, "export": old}, "lines": before or []})])
    for i in range(0, len(lines), CHUNK):
        # upsert: someone whose form changed since the other form was exported moves to this one (a person is on one form)
        try:
            supabase.insert("pay_closing_lines", lines[i:i + CHUNK], on_conflict="month,employee_id")
        except supabase.SupabaseError as exc:
            if form in pm.NEEDS_V103 and CHECK_FAILED in str(exc):
                raise pw.PayrollError(pw.NEED_KK_WORDS)   # the CHECK of schema_v99 takes drv / fac only: nothing of this record is written
            raise
    # then this form's lines of people no longer on it go (after the new ones are in: a failure halfway leaves no gap)
    keep = sorted({str(r["employee_id"]) for r in lines})
    gone = {"month": f"eq.{month}", "form": f"eq.{form}"}
    if keep:
        gone["employee_id"] = f"not.in.({','.join(keep)})"
    supabase.delete("pay_closing_lines", gone)
    entry = {"at": now.isoformat(), "by": by, "fingerprint": st["fingerprint"], "people": st["people"]}
    totals = {**(((had or {}).get("totals") or {}) if exports else {}), form: out["forms"][form]["totals"]}
    exports = {**exports, form: entry}
    history = list((had or {}).get("history") or []) + ([{"form": form, **old, "replaced_at": now.isoformat(), "replaced_by": by}] if old else [])
    row = {"month": month, "status": "closed", "closed_at": now.isoformat(), "closed_by": by, "reopened_at": None, "reopened_by": None,
           "reopen_note": None, "fingerprint": st["fingerprint"], "totals": _plain(totals), "open_items": {f: [] for f in exports},
           "answer": _plain({"exports": exports}), "history": _plain(history)}
    supabase.insert("pay_closings", [row], on_conflict="month")                                 # last: the commit flag
    pw.forget()                                                # the next month's สะสมยกมา just changed
    return entry
