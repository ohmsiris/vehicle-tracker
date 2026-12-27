"""What is kept about an employee apart from the staff list: the ID-card number (owner, 27 Dec 2026: "adding it would be a nice to
have"). A table of its own (employee_private, schema_v143.sql), so no `select *` of employees, no export and no list can carry it by
accident: it is read here only, for whoever may open พนักงาน, one person at a time. Never printed, never in the drivers' phone app.

    have(ids)            -> the ids that have a number (None = the table cannot be read: say nothing, offer nothing)
    get(employee_id)     -> the number or None
    put(employee_id, v)  -> stored (13 digits) / cleared (None)
    view(employee_id, show) / save(employee_id, body) -> the person page's row: {"has", "id_card"} -- the number only on แสดง
"""
from __future__ import annotations

import logging
import re
from datetime import datetime, timezone
from typing import Optional

from app import supabase

logger = logging.getLogger(__name__)
TABLE = "employee_private"
ID_RUN_RE = re.compile(r"(?<!\d)\d(?:[\s-]{0,2}\d){12}(?!\d)")        # 13 digits as people write them: 1 2345 67890 12 3, 1-2345-...
HIDDEN = "•••••••••••••"


class InvalidId(ValueError):
    """str() is Thai."""


def digits(v) -> Optional[str]:
    """The 13 digits of an ID-card number however it is written; None when it is not one."""
    d = re.sub(r"\D", "", str(v or ""))
    return d if len(d) == 13 else None


def clean(v) -> Optional[str]:
    if v in (None, "") or not str(v).strip():
        return None
    d = digits(v)
    if not d:
        raise InvalidId("เลขบัตรประชาชนต้องเป็นตัวเลข 13 หลัก")
    return d


def hide(text) -> str:
    """A text with any ID-card number in it blanked (what leaves the server for someone without the staff menu)."""
    return ID_RUN_RE.sub(HIDDEN, str(text or ""))


def have(ids) -> Optional[set]:
    ids = sorted({str(i) for i in ids or [] if i})
    if not ids:
        return set()
    try:
        rows = supabase.select_all(TABLE, {"select": "employee_id,id_card", "employee_id": "in.(" + ",".join(ids) + ")", "order": "employee_id.asc"})
    except supabase.SupabaseError:
        logger.warning("staff_private: %s cannot be read (schema_v143.sql not run yet?)", TABLE)
        return None
    return {str(r["employee_id"]) for r in rows if str(r.get("id_card") or "").strip()}


def get(employee_id: str) -> Optional[str]:
    rows = supabase.select(TABLE, {"select": "employee_id,id_card", "employee_id": f"eq.{employee_id}", "limit": "1"})
    return (str(rows[0].get("id_card") or "").strip() or None) if rows else None


def put(employee_id: str, value) -> Optional[str]:
    v = clean(value)
    supabase.insert(TABLE, [{"employee_id": str(employee_id), "id_card": v, "updated_at": datetime.now(timezone.utc).isoformat()}],
                    on_conflict="employee_id")
    return v


def view(employee_id: str, show: bool = False) -> dict:
    """GET /api/employees/<id>/id-card: whether there is a number; the number itself only when asked (show). A database without the
    table yet says so (unready) instead of failing the page."""
    from app import employees
    emp = employees._get(employee_id)
    try:
        v = get(emp["id"])
    except supabase.SupabaseError:
        logger.warning("staff_private: %s cannot be read (schema_v143.sql not run yet?)", TABLE)
        return {"has": False, "id_card": None, "unready": True}
    return {"has": bool(v), "id_card": v if show else None}


def save(employee_id: str, body) -> dict:
    """PUT /api/employees/<id>/id-card {"id_card": "..."}: 13 digits however written; empty = cleared."""
    from app import employees
    emp = employees._get(employee_id)
    try:
        v = put(emp["id"], (body or {}).get("id_card") if isinstance(body, dict) else None)
    except InvalidId as exc:
        raise employees.InvalidEmployee(str(exc))
    return {"has": bool(v), "id_card": None}
