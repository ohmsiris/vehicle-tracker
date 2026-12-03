"""
บัญชี › เงินเดือน (จากหน้าคำนวณเงินเดือน): the salaries of a pay month from the app's own payroll, from the pay month 2026-11
(26 Oct - 25 Nov 2026) on. Owner, 3 Dec 2026, on the November P&L: "you havent put in the salary like you havent synced the data".

Up to 2026-10 the salaries were booked from the payroll accountant's summary PDFs (app/acc_payroll.py, app/inbox_r_payroll.py,
scripts/import_payroll.py). From 2026-11 the pay is worked out on the pay page and each form is EXPORTED (payroll_close.record keeps
the exported figures in pay_closing_lines). This books exactly those exported figures -- never the live page, which may have changed
since -- one entry per form, under the very key the PDFs used, so the P&L, the checklist (feed hq_salary) and acc_checks read a month
booked here like a month booked from a PDF:

    form drv -> payroll:YYYY-MM:DRV  สระบุรี      form fac -> payroll:YYYY-MM:FAC  สระบุรี      form kk -> payroll:YYYY-MM:KK  แก่งคอย

THE ENTRY (dated the 25th; every figure the sum of the form's lines, the held ones left out -- their pay is not handed out):
  Dr wages      income - refund, per PERSON: 6200 drivers and เด็กรถ, 7100 office, 5400 everyone else (app/wage_account.py, owner
                28 Nov 2026: a wage goes to the account of the person it pays). The PDFs had group totals only (FAC / KK all 5400).
  Dr 2400       refund: savings paid back (it was held for them, not a wage)
  Cr 2400       savings held back this month
  Cr 1500       the mid-month advance (booked from the mid-month papers): cleared, not paid twice
  Cr 1510       a staff loan paid back (loan - loan_card)
  Cr 7120       loan_card: the foreign-worker card / passport the company paid, charged back
  Cr 7400       ส่วนกลาง: staff-housing water / electricity charged back (the bills are in petty cash)
  Cr 4900       fines and equipment charged to staff (penalty + other)
  Cr 7110       the employee's SSO share (the company pays SSO both halves by cheque, 7110)
  Cr 1100       net paid
income = wage + commission + bag + ot + trip + bonus + extra + refund and income - deductions = net hold on every exported line, so the
entry balances to the satang; build() checks it and refuses one that does not.

WHEN: payroll_export calls book_form() right after a form is exported (a failure there never stops the download), and the background
job (mgr_jobs.tick -> auto_book, at most once an hour) books any exported form of a month from FIRST_MONTH on whose entry is missing
or carries other figures. "Other figures" is judged by the entry itself, not the export: the tag in the description is a digest of
the built entry's lines, so a person moved to another form (re-exported there, which moves their pay_closing_lines row) also rebooks
the form they left, though that form's export did not change. after_export books every exported form of the month for the same
reason. Replace, never add (accounting.replace_entries: the source_id is unique, so the new entry goes in under a temporary key, the
old one is deleted, then the new one takes the key; a failure before the old one goes takes the new one back out).
A key booked from HQ's PDF (no MARK in it) is left alone by the job; book_form(force=True) replaces it. The other way round, a PDF of a
month and group booked here is only stored by the drop box, with the difference shown (inbox_r_payroll.app_booked).
"""
from __future__ import annotations

import hashlib
import logging
import threading
import time
from datetime import date
from typing import Optional

from app import supabase
from app.accounting import InvalidEntry, _require, replace_entries
from app.acc_payroll import GROUPS
from app.wage_account import account_of_position

logger = logging.getLogger("vehicle_tracker.acc_app_payroll")

SOURCE = "payroll"
FIRST_MONTH = "2026-11"                       # the first pay month worked out and exported on the pay page
MARK = "จากหน้าคำนวณเงินเดือน"                  # in every description written here: a month booked here, not from HQ's PDF
FORM_GROUP = {"drv": "DRV", "fac": "FAC", "kk": "KK"}
GROUP_FORM = {g: f for f, g in FORM_GROUP.items()}
WAGE_ORDER = ("5400", "6200", "7100")
CHECK_EVERY = 3600.0
LINE_SELECT = "employee_id,form,held,refund,income,savings,advance,loan,loan_card,common,penalty,other,sso,deductions,net"


class HqMonth(InvalidEntry):
    """The key was booked from HQ's payroll PDF: replacing it needs the owner's confirm (force)."""


class NothingToBook(InvalidEntry):
    """The form has no paid lines (everyone moved to another form or held): its entry, if any, must go."""


def _f(v) -> float:
    try:
        return float(v or 0)
    except (TypeError, ValueError):
        return 0.0


def source_id(month: str, form: str) -> str:
    return f"payroll:{month}:{FORM_GROUP[form]}"


def digest(source: str, rows: list, people: int) -> str:
    """What the entry books: its key, people and (account, debit, credit) lines -- the same figures give the same digest."""
    body = source + f"|{people}|" + "|".join(f"{a}:{d:.2f}:{c:.2f}" for a, d, c in sorted((r[0], r[1], r[2]) for r in rows))
    return hashlib.sha1(body.encode("utf-8")).hexdigest()


def tag(dig: str) -> str:
    """The short digest written at the end of the description."""
    return f"[{dig[:12]}]"


def build(month: str, form: str, lines: list[dict], positions: dict, at: str = "") -> dict:
    """The entry of one exported form. lines: its pay_closing_lines; positions: {employee id: position}. Raises InvalidEntry when the
    lines do not add up (income - deductions != net) or there is nothing to book."""
    branch, _, label = GROUPS[FORM_GROUP[form]]
    paid = [ln for ln in lines if ln.get("form") == form and not ln.get("held")]
    if not paid:
        raise NothingToBook(f"{label}: ไม่มีรายการเงินเดือนที่ส่งออก")
    s = {k: 0.0 for k in ("refund", "income", "savings", "advance", "loan", "loan_card", "common", "penalty", "other", "sso", "deductions", "net")}
    wages: dict = {}
    for ln in paid:
        for k in s:
            s[k] += _f(ln.get(k))
        acc = account_of_position(positions.get(str(ln.get("employee_id"))))
        wages[acc] = wages.get(acc, 0.0) + _f(ln.get("income")) - _f(ln.get("refund"))
    s = {k: round(v, 2) for k, v in s.items()}
    parts = round(s["savings"] + s["advance"] + s["loan"] + s["common"] + s["penalty"] + s["other"] + s["sso"], 2)
    if abs(s["income"] - s["deductions"] - s["net"]) > 0.01 or abs(parts - s["deductions"]) > 0.01:
        raise InvalidEntry(f"{label}: ยอดไม่ลงตัว (รับ {s['income']:,.2f} − หัก {s['deductions']:,.2f} ≠ สุทธิ {s['net']:,.2f}) — ตรวจหน้าคำนวณเงินเดือน")
    y, m = (int(x) for x in month.split("-"))
    rows = [(acc, round(wages[acc], 2), 0.0, None) for acc in WAGE_ORDER if round(wages.get(acc, 0.0), 2)]
    rows += [("2400", s["refund"], 0.0, "คืนเงินสะสม"),
             ("2400", 0.0, s["savings"], "หัก สะสม"),
             ("1500", 0.0, s["advance"], "หัก เบิกล่วงหน้า"),
             ("1510", 0.0, round(s["loan"] - s["loan_card"], 2), "หัก คืนเงินกู้"),
             ("7120", 0.0, s["loan_card"], "หัก ค่าบัตร / passport"),
             ("7400", 0.0, s["common"], "หัก ส่วนกลาง"),
             ("4900", 0.0, round(s["penalty"] + s["other"], 2), "หัก ความผิด / อุปกรณ์ / อื่นๆ"),
             ("7110", 0.0, s["sso"], "หัก ปกส. (ส่วนลูกจ้าง)"),
             ("1100", 0.0, s["net"], "จ่ายสุทธิ (เงินสด + โอน)")]
    rows = [r for r in rows if r[1] or r[2]]
    dr, cr = round(sum(r[1] for r in rows), 2), round(sum(r[2] for r in rows), 2)
    if abs(dr - cr) > 0.01:
        raise InvalidEntry(f"{label}: รายการไม่สมดุล (เดบิต {dr:,.2f} เครดิต {cr:,.2f})")
    wage_total = round(sum(wages.values()), 2)
    dig = digest(source_id(month, form), rows, len(paid))
    return {"digest": dig, "entry_date": date(y, m, 25).isoformat(), "branch": branch, "source": SOURCE, "source_id": source_id(month, form),
            "party": f"เงินเดือน {label}", "doc_type": "payroll", "doc_no": None,
            "description": (f"เงินเดือน {label} {m:02d}/{y + 543} · ค่าจ้าง {wage_total:,.0f} · หัก {s['deductions']:,.0f} · สุทธิ {s['net']:,.0f}"
                            + (f" · คืนสะสม {s['refund']:,.0f}" if s["refund"] else "") + f" · {len(paid)} คน · {MARK}"
                            + (f" (ส่งออก {at})" if at else "") + f" {tag(dig)}"),
            "lines": [{"account": a, "debit": d, "credit": c, "branch": branch, "vehicle_id": None, "machine_id": None, "memo": memo}
                      for a, d, c, memo in rows]}


def is_hq(existing: list[dict]) -> bool:
    """The key holds an entry booked from HQ's PDF (written without MARK)."""
    return any(MARK not in str(e.get("description") or "") for e in existing)


def same(existing: list[dict], e: dict) -> bool:
    """Booked already, once, with these very figures (the digest of the entry just built)."""
    d = str(existing[0].get("description") or "") if len(existing) == 1 else ""
    return MARK in d and d.endswith(tag(e["digest"]))


# ------------------------------------------------------------------ database
_lock = threading.Lock()


def _existing(month: str, form: str) -> list[dict]:
    return supabase.select_all("acc_entries", {"select": "id,source_id,description", "source": f"eq.{SOURCE}",
                                               "source_id": f"eq.{source_id(month, form)}", "order": "id.asc"})


def _exports(month: str) -> dict:
    from app import payroll_close
    return payroll_close.exports_of(payroll_close.header(month))


def _lines(month: str, form: str) -> list[dict]:
    return supabase.select_all("pay_closing_lines", {"select": LINE_SELECT, "month": f"eq.{month}", "form": f"eq.{form}", "order": "employee_id.asc"})


def _positions() -> dict:
    return {str(e["id"]): e.get("position") for e in supabase.select_all("employees", {"select": "id,position", "order": "id.asc"})}


def _write(old: list[dict], e: dict) -> None:
    """Replace the key's entries with e (never none, never two)."""
    replace_entries([x["id"] for x in old], [{k: v for k, v in e.items() if k != "digest"}])


def app_booked(month: str, group: str, *, strict: bool = False) -> bool:
    """This month and group (FAC / DRV / KK) is the app's: from FIRST_MONTH on and the form exported on the pay page. The drop box
    then only stores HQ's PDF of it. When the database cannot say: False (reading a file), or -- strict, at booking -- the error is
    raised, so a file is never booked over the app's entry on a guess."""
    if month < FIRST_MONTH or group not in GROUP_FORM:
        return False
    try:
        return GROUP_FORM[group] in _exports(month)
    except Exception:
        if strict:
            raise
        return False


def booked_figures(month: str, group: str) -> Optional[dict]:
    """{wages, deductions, net} of the entry in the books for this key (None: none) -- what a late HQ PDF is compared with."""
    rows = supabase.select_all("acc_entries", {"select": "acc_lines(account,debit,credit)", "source": f"eq.{SOURCE}",
                                               "source_id": f"eq.payroll:{month}:{group}", "order": "id.asc"})
    if not rows:
        return None
    ls = [ln for r in rows for ln in r.get("acc_lines") or []]
    wages = sum(_f(ln.get("debit")) for ln in ls if ln.get("account") in WAGE_ORDER)
    net = sum(_f(ln.get("credit")) for ln in ls if ln.get("account") == "1100")
    return {"wages": round(wages, 2), "net": round(net, 2)}


def book_form(month: str, form: str, *, force: bool = False, dry_run: bool = False) -> dict:
    """Book (dry_run: only show) one exported form of a pay month. -> {written, skipped, entry}. Refuses a month before FIRST_MONTH, a
    form not exported, and -- unless force -- a key booked from HQ's PDF."""
    if form not in FORM_GROUP:
        raise InvalidEntry(f"ไม่รู้จักแบบฟอร์ม {form}")
    if month < FIRST_MONTH:
        raise InvalidEntry("เงินเดือนก่อน 11/2569 ลงจากใบสรุปของ HQ แล้ว")
    _require()
    with _lock:
        ex = _exports(month).get(form)
        if not ex:
            raise InvalidEntry("แบบฟอร์มนี้ยังไม่ได้ส่งออกจากหน้าคำนวณเงินเดือน")
        from app import payroll as pw
        old = _existing(month, form)
        try:
            e = build(month, form, _lines(month, form), _positions(), pw.dmy_hm(ex["at"]) if ex.get("at") else "")
        except NothingToBook:
            # everyone on the form moved to another form or is held: the form books nothing, so its old entry must go too
            # (review, 3 Dec 2026: left in place it double-counts the pay now booked on the other form)
            if dry_run or not old:
                return {"written": False, "skipped": "empty", "entry": None, "replaces": len(old)}
            if is_hq(old) and not force:
                raise HqMonth(f"เงินเดือน {GROUPS[FORM_GROUP[form]][2]} เดือนนี้ลงจากใบสรุปของ HQ แล้ว — ลบออกหรือไม่?")
            replace_entries([x["id"] for x in old], [])
            logger.info("payroll %s: nothing left on the form, its entry removed", source_id(month, form))
            return {"written": True, "skipped": None, "entry": None, "replaces": len(old)}
        if dry_run:
            return {"written": False, "skipped": None, "entry": e, "replaces": len(old)}
        if old and is_hq(old) and not force:
            raise HqMonth(f"เงินเดือน {GROUPS[FORM_GROUP[form]][2]} เดือนนี้ลงจากใบสรุปของ HQ แล้ว — แทนด้วยยอดจากหน้าคำนวณเงินเดือนหรือไม่?")
        if same(old, e):
            return {"written": False, "skipped": "same", "entry": e, "replaces": 0}
        _write(old, e)
        logger.info("payroll %s booked from the pay page (%d lines)", e["source_id"], len(e["lines"]))
        return {"written": True, "skipped": None, "entry": e, "replaces": len(old)}


def after_export(month: str, form: str) -> None:
    """payroll_export, right after a form is recorded: book every exported form of the month -- an export can move a person from
    another form, whose entry must then lose them. A form whose figures did not change is skipped. Never raises (the download goes
    ahead)."""
    if month < FIRST_MONTH:
        return
    try:
        forms = [f for f in _exports(month) if f in FORM_GROUP]
    except Exception:
        logger.exception("payroll %s: could not read the exports after exporting %s", month, form)
        forms = [form]
    for f in sorted(set(forms) | {form}):
        try:
            book_form(month, f)
        except HqMonth:
            logger.info("payroll %s %s: booked from HQ's PDF, left alone", month, f)
        except Exception:
            logger.exception("payroll %s %s: booking after the export failed", month, f)


_auto = {"at": 0.0}


def _months_to_check() -> list[str]:
    rows = supabase.select_all("pay_closings", {"select": "month", "status": "eq.closed", "month": f"gte.{FIRST_MONTH}", "order": "month.asc"})
    return [r["month"] for r in rows if r.get("month")]


def auto_book() -> list[str]:
    """The background job (mgr_jobs.tick, at most once an hour): every exported form of a month from FIRST_MONTH on whose entry is
    missing or from another export gets booked. A key booked from HQ's PDF is left alone. -> the source_ids written. Never raises."""
    if _auto["at"] and time.monotonic() - _auto["at"] < CHECK_EVERY:
        return []
    _auto["at"] = time.monotonic()
    done = []
    try:
        from app.accounting import has_v41
        if not has_v41():
            return []
        for month in _months_to_check():
            for form in _exports(month):
                if form not in FORM_GROUP:
                    continue
                try:
                    if book_form(month, form)["written"]:
                        done.append(source_id(month, form))
                except HqMonth:
                    continue
                except Exception:
                    logger.exception("payroll %s %s: auto-book failed", month, form)
    except Exception:
        logger.exception("payroll auto-book failed")
    return done
