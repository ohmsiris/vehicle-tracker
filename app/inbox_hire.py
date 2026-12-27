"""ตรวจเอกสาร › ใบสมัครงาน and the licence copy that comes with it (owner, 27 Dec 2026) -- two more kinds of app/inbox_hr.py's items.

hire     an application the company took on. IceBox first looks whether the person is ALREADY on the staff list ("and will you know if
         the driver has been added or not"): a sure name match (loose spelling, nickname + surname) = "มีแล้ว ตรงกัน": the paper beside
         IceBox line by line, nobody new offered, only what is still empty there can be filled. A close name = the closest people are
         named and the owner picks one, or says คนใหม่ (never added on a guess). Nobody = a new person with the next free code, added
         by บันทึก -- and looked for once more at that moment, so a second press or a second drop cannot add twice.
         On the card, all optional: กลุ่มคิดเงิน, รถที่ขับ (pick lists), จ่ายทาง, เลขบัญชี (typed by the owner, written to the pay rules and
         read by the owner's own export alone) and the ID-card number (app/staff_private.py). The account and ID numbers are never
         kept in the item after บันทึก and never said back in a result.
licence  a copy of a driving licence: it goes into the person's own ใบขับขี่ card (app/licences.py, company_docs kind driving) -- made
         when there is none, its picture attached, its number filled; a different expiry is shown in amber and is the owner's call.
"""
from __future__ import annotations

import logging
import re
from datetime import date
from typing import Optional

from app import staff_private, supabase

logger = logging.getLogger(__name__)

KINDS = ("hire", "licence")
KIND_TH = {"hire": "ใบสมัครงาน", "licence": "ใบขับขี่"}
FIELDS = {
    "hire": ("prefix", "full_name", "nickname", "branch", "position", "start_date", "daily_rate", "probation", "phone", "id_card",
             "pay_group", "vehicle_id", "paid_by", "bank_no"),
    "licence": ("licence_no", "issued_on", "expires_on"),
}
FILL = ("pay_group", "paid_by", "bank_no", "id_card")          # what a card may fill on someone already there (only while empty)
FILL_TH = {"pay_group": "กลุ่มคิดเงิน", "paid_by": "จ่ายทาง", "bank_no": "เลขบัญชี", "id_card": "เลขบัตรประชาชน"}
NEED = (("full_name", "ชื่อ - สกุล"), ("branch", "สาขา"), ("position", "ตำแหน่ง"), ("start_date", "วันเริ่มงาน"), ("daily_rate", "ค่าแรง / วัน"),
        ("probation", "ทดลองงาน (มี / ไม่มี)"))
PAID_BY = {"bank": "โอนธนาคาร", "cash": "เงินสด"}
PREFIXES = ("นาย", "นาง", "นางสาว")
NEAR = 0.6                                       # a name this close (and not sure) is named for the owner to decide
NONE = "ยังไม่ระบุ"
SECRET = ("id_card", "bank_no")                  # never left in a recorded item
id_digits = staff_private.digits


def _hr():
    from app import inbox_hr
    return inbox_hr


# ------------------------------------------------------------------ small parts
def code_prefix(branch, position) -> str:
    """The staff-code family (owner, 7 Dec 2026; static/employees.js): แก่งคอย SB-KK; สระบุรี drivers SB-PD, everyone else SB-FR."""
    if branch == "แก่งคอย":
        return "SB-KK"
    return "SB-PD" if re.search(r"ขับ|พขร", str(position or "")) else "SB-FR"


def next_code(prefix: str, people: list[dict]) -> str:
    """The next free code of a family: its highest number + 1, three digits."""
    top = 0
    for p in people or []:
        m = re.fullmatch(re.escape(prefix) + r"(\d{1,4})", str(p.get("code") or "").strip().upper())
        if m:
            top = max(top, int(m.group(1)))
    return f"{prefix}{top + 1:03d}"


def default_group(branch, position) -> Optional[str]:
    """The pay group a position has by itself; None where the owner has to say (a รถสาย driver's group is his truck's)."""
    from app import employees
    pos = str(position or "")
    if branch == "แก่งคอย":
        return "KK-DRV" if employees.is_driver_position(pos) else ("KK-PROD" if pos == "ผลิต" else None)
    return "DRV-F" if pos == "พนักงานขับรถหน้าโรง" else None


def fields_from(kind: str, x: dict) -> dict:
    hr = _hr()
    if kind == "licence":
        return {"licence_no": hr._txt(x.get("licence_no"), 60) or None, "issued_on": hr._iso(x.get("issued_on")), "expires_on": hr._iso(x.get("expires_on"))}
    branch, position = hr._txt(x.get("to_branch"), 40) or None, hr._txt(x.get("to_position"), 60) or None
    prob = x.get("probation") if x.get("probation") in ("yes", "no") else None
    title = hr._txt(x.get("title"), 10)
    return {"prefix": title if title in PREFIXES else None, "full_name": hr._txt(x.get("employee_name"), 120) or None,
            "nickname": hr._txt(x.get("nickname"), 40) or None, "branch": branch, "position": position, "start_date": hr._iso(x.get("start_date")),
            "daily_rate": hr._pos(x.get("daily_rate")), "probation": prob, "phone": hr._txt(x.get("phone"), 30) or None,
            "id_card": id_digits(x.get("id_card")), "pay_group": default_group(branch, position), "vehicle_id": None, "paid_by": None,
            "bank_no": None}


FIRST_SURE = 0.75                                # the first names alone must be this alike ...
START_APART = 45                                 # ... and the start days no further apart than this, for "the same person"


def _first_ok(name, nickname, p: dict) -> bool:
    """The FIRST names alike, or the same nickname: a shared surname is not the same person (brothers apply together, and
    ประสิทธิ์ เกิดมาก scores 0.78 against ประพันธ์ เกิดมาก on the whole name)."""
    from difflib import SequenceMatcher
    hr = _hr()
    plain = lambda v: re.sub(r"\s", "", str(v or ""))          # noqa: E731
    if plain(nickname) and plain(nickname) == plain(p.get("nickname")):
        return True
    a = (str(name or "").split() or [""])[0]
    b = (re.sub(r"\(.*?\)", " ", str(p.get("full_name") or "")).split() or [""])[0]
    if plain(a) and plain(a) == plain(b):
        return True
    ca, cb = hr._cons(a), hr._cons(b)
    return bool(ca and cb) and SequenceMatcher(None, ca, cb).ratio() >= FIRST_SURE


def find(name, nickname, people: list[dict], start=None) -> tuple[Optional[dict], Optional[str]]:
    """Is this person on the staff list? A sure name match (else nickname + surname) whose first name is alike too, and -- when the
    paper has a start day -- who started about then; (None, None) when nobody is sure (the close ones are then named, never chosen)."""
    hr = _hr()
    emp, how = hr.resolve(None, name, people)
    words = str(name or "").split()
    if not emp and nickname and len(words) > 1:
        emp, how = hr.resolve(None, f"{nickname} {words[-1]}", people)
    if not emp or not _first_ok(name, nickname, emp):
        return None, None
    a, b = hr._iso(start), hr._iso(emp.get("start_date"))
    if a and b and abs((date.fromisoformat(a) - date.fromisoformat(b)).days) > START_APART:
        return None, None
    return emp, "name"


def _score(name, nickname, p: dict) -> float:
    hr = _hr()
    words = str(name or "").split()
    return max(hr.name_score(name or "", p), hr.name_score(f"{nickname} {words[-1]}", p) if nickname and len(words) > 1 else 0.0)


def _disp(p: dict) -> str:
    from app import employees
    return f"{employees.display_name(p.get('prefix'), p['full_name'])} ({p['code']})"


def near(f: dict, people: list[dict]) -> list[dict]:
    """The people whose name is close to the paper's, best first (at most 3) -- for the owner to say "the same one" or "new"."""
    scored = sorted(((_score(f.get("full_name"), f.get("nickname"), p), i) for i, p in enumerate(people)), reverse=True)
    out = []
    for s, i in scored[:3]:
        if s < NEAR:
            break
        p = people[i]
        out.append({"code": p["code"], "name": _disp(p), "start_date": p.get("start_date"), "status": p.get("status") or "active",
                    "same_start": bool(f.get("start_date")) and str(p.get("start_date") or "") == f["start_date"] and p.get("branch") == f.get("branch")})
    return out


# ------------------------------------------------------------------ what is there now
def context(items: list[dict], by_code: dict) -> dict:
    """What these two kinds need beyond inbox_hr.context: everyone (the next code, the close names), the free trucks, who has an
    account / an ID number already (yes or no only -- the numbers stay where they are), the licences. A part that cannot be read is
    None and its line says so."""
    hr = _hr()
    out: dict = {"people": None, "vehicles": None, "accounts": None, "private": None, "licences": None}
    mine = [it for it in items if it.get("kind") in KINDS]
    ids = {by_code[c]["id"] for c in (str(it.get("employee_code") or "").upper() for it in mine) if c in by_code}
    if any(it["kind"] == "hire" for it in mine):
        try:
            out["people"] = hr._people()
        except supabase.SupabaseError:
            logger.warning("inbox hire: could not read the staff list")
        try:
            out["vehicles"] = supabase.select_all("vehicles", {"select": "id,vehicle_number,plate_number,branch,main_driver_id", "active": "is.true",
                                                               "order": "vehicle_number.asc"})
        except supabase.SupabaseError:
            logger.warning("inbox hire: could not read the trucks")
        try:
            from app import payroll_export
            out["accounts"] = set(payroll_export.accounts())
        except Exception:                               # noqa: BLE001 -- yes / no only; unknown = the field is not offered
            logger.warning("inbox hire: could not read who has an account")
        out["private"] = staff_private.have(ids)
    if ids and any(it["kind"] == "licence" for it in mine):
        try:
            docs = supabase.select_all("company_docs", {"select": "id,employee_id,doc_no,issued_on,expires_on", "kind": "eq.driving", "active": "is.true",
                                                        "employee_id": hr._in(ids), "order": "id.asc"})
            filed = set()
            if docs:
                filed = {f["doc_id"] for f in supabase.select_all("company_doc_files", {
                    "select": "id,doc_id,current", "doc_id": "in.(" + ",".join(str(d["id"]) for d in docs) + ")", "current": "is.true", "order": "id.asc"})}
            out["licences"] = {}
            for d in docs:
                out["licences"].setdefault(d["employee_id"], []).append({**d, "has_file": d["id"] in filed})
        except supabase.SupabaseError:
            logger.warning("inbox hire: could not read the licences")
    elif any(it["kind"] == "licence" for it in mine):
        out["licences"] = {}
    return out


def _trucks(h: dict, branch) -> list[list[str]]:
    """The trucks a new driver can be made the main driver of: his branch's, with nobody on them yet (a truck that has its driver is
    changed on ทะเบียนรถ, never from a card). The plate beside the number -- numbers repeat between รถเล็ก and รถใหญ่."""
    return [["", NONE]] + [[str(v["id"]), f"#{v.get('vehicle_number')} · {v.get('plate_number') or 'ไม่มีทะเบียน'}"]
                           for v in h.get("vehicles") or [] if not v.get("main_driver_id") and (not branch or v.get("branch") == branch)]


def _hire_picks(h: dict, f: dict, keys=FIELDS["hire"]) -> dict:
    from app import payroll, rates
    hr = _hr()
    end = rates.default_probation_end(date.fromisoformat(f["start_date"])) if f.get("start_date") else None
    picks = {"prefix": [["", "—"], *[[p, p] for p in PREFIXES]],
             "probation": [["", "เลือก"], ["yes", "มี 3 เดือน" + (f" (ถึง {hr.dmy(end.isoformat())})" if end else "")], ["no", "ไม่มี"]],
             "pay_group": [["", NONE], *[[g, payroll.GROUP_LABELS[g]] for g in payroll.GROUP_ORDER]],
             "vehicle_id": _trucks(h, f.get("branch")),
             "paid_by": [["", NONE], *[[k, v] for k, v in PAID_BY.items()]]}
    return {k: v for k, v in picks.items() if k in keys}


def _state_new(it: dict, ctx: dict, h: dict) -> dict:
    hr = _hr()
    f = it.get("fields") or {}
    out = {"employee": None, "level": None, "block": None, "new_code": None, "near": [], "compare": None, "empty": None,
           "name_unsure": bool((it.get("read") or {}).get("name_unsure")), "picks": _hire_picks(h, f), "notes": []}
    people = h.get("people")
    if people is None:
        return {**out, "now": "อ่านรายชื่อพนักงานไม่สำเร็จ — ลองเปิดใหม่", "dest": "พนักงาน · เพิ่มคนใหม่", "block": "อ่านข้อมูลในระบบไม่สำเร็จ", "hard": True}
    chosen = it.get("match") == "new"                        # the owner said so: a close name is no longer a question
    sure, _how = find(f.get("full_name"), f.get("nickname"), people, f.get("start_date")) if f.get("full_name") else (None, None)
    out["near"] = near(f, people) if f.get("full_name") else []
    same_day = [p for p in people if f.get("start_date") and str(p.get("start_date") or "") == f["start_date"] and p.get("branch") == f.get("branch")
                and p.get("status") != "resigned" and p["code"] not in {n["code"] for n in out["near"]}]
    if f.get("branch"):
        out["new_code"] = next_code(code_prefix(f.get("branch"), f.get("position")), people)
    if out["near"]:
        said = "; ".join(n["name"] + (f" เริ่ม {hr.dmy(n['start_date'])}" if n.get("start_date") else "") + (" · เริ่มงานวันเดียวกัน" if n["same_start"] else "")
                         + (" · ลาออกแล้ว" if n["status"] == "resigned" else "") for n in out["near"])
        now = (f"เจ้าของเลือก: คนใหม่ · ชื่อใกล้เคียง: {said}" if chosen else f"ไม่แน่ใจว่ามีในระบบแล้วหรือยัง — ใกล้เคียง: {said}")
    else:
        now = "ไม่พบในรายชื่อพนักงาน: ไม่มีชื่อ / ชื่อเล่น+นามสกุล ที่ใกล้เคียง"
    if f.get("start_date") and f.get("branch"):
        now += (" · เริ่มงานวันเดียวกันที่" + f["branch"] + ": " + ", ".join(_disp(p) for p in same_day[:4])) if same_day else (
            "" if any(n["same_start"] for n in out["near"]) else f" · ไม่มีคนเริ่มงานวันที่ {hr.dmy(f['start_date'])} ที่{f['branch']}")
    missing = [label for key, label in NEED if not f.get(key)]
    if sure and not chosen:                                  # hard: typing in a field does not answer "the same person or a new one"
        out.update(block=f"มีคนนี้ในรายชื่อพนักงานแล้ว: {_disp(sure)} — เลือกคนเดิม หรือกด “คนใหม่”", hard=True)
    elif out["near"] and not chosen:
        out.update(block="มีคนชื่อใกล้เคียงในระบบ — เลือกคนเดิม หรือกด “คนใหม่” ก่อน", hard=True)
    elif missing:
        out["block"] = "ใส่ " + ", ".join(missing) + " ก่อน"
    dest = "พนักงาน · เพิ่มคนใหม่" + (f" รหัส {out['new_code']} (รหัสถัดไป)" if out["new_code"] else "")
    if f.get("daily_rate") and f.get("start_date"):
        dest += f" · ค่าแรง {hr.baht(f['daily_rate'])} ตั้งแต่ {hr.dmy(f['start_date'])}"
    return {**out, "now": now, "dest": dest}


def _state_old(it: dict, emp: dict, ctx: dict, h: dict) -> dict:
    """Someone already there: the paper beside IceBox, and what is still empty there. Nothing of the person's own record is ever
    changed from here -- a different start day or wage is shown and fixed on the พนักงาน page."""
    from app import employees
    from app.rates import rate_on
    hr = _hr()
    f = it.get("fields") or {}
    name = employees.display_name(emp.get("prefix"), emp["full_name"])
    who = {"code": emp["code"], "name": name, "nickname": emp.get("nickname") or "", "position": emp.get("position") or "",
           "branch": emp.get("branch"), "status": emp.get("status") or "active"}
    rates_of = (ctx.get("rates") or {}).get(emp["id"], [])
    day = f.get("start_date") or str(emp.get("start_date") or "")[:10]
    rate = (rate_on(rates_of, date.fromisoformat(day)) if day else None) or (min(rates_of, key=lambda r: str(r["effective_from"])) if rates_of else None)
    rows = [("ชื่อ - สกุล", f.get("full_name"), f"{emp['full_name']} ({emp['code']})",
             not f.get("full_name") or (_score(f.get("full_name"), f.get("nickname"), emp) >= hr.NAME_SURE and _first_ok(f.get("full_name"), f.get("nickname"), emp))),
            ("วันเริ่มงาน", hr.dmy(f["start_date"]) if f.get("start_date") else None, hr.dmy(emp["start_date"]) if emp.get("start_date") else "ยังไม่ใส่",
             not f.get("start_date") or str(emp.get("start_date") or "")[:10] == f["start_date"]),
            ("ค่าแรง / วัน", hr.baht(f["daily_rate"]) if f.get("daily_rate") else None,
             "อ่านไม่สำเร็จ" if ctx.get("rates") is None else (hr.baht(rate["daily_rate"]) if rate else "ยังไม่มี"),
             not f.get("daily_rate") or ctx.get("rates") is None or bool(rate and abs(float(rate["daily_rate"]) - float(f["daily_rate"])) < 0.005)),
            ("ตำแหน่ง", f.get("position"), emp.get("position") or "ยังไม่ระบุ", not f.get("position") or emp.get("position") == f["position"])]
    compare = [{"label": a, "paper": b or "ไม่ได้อ่าน", "system": c, "same": bool(d)} for a, b, c, d in rows]
    diffs = [c["label"] for c in compare if not c["same"]]
    rules = ctx.get("rules")
    rule = ((rules or {}).get(emp["id"]) or [None])[0]
    empty = []
    if rules is not None and not (rule and rule.get("pay_group")):
        empty.append("pay_group")
    if rules is not None and not (rule and rule.get("paid_by")):
        empty.append("paid_by")
    if h.get("accounts") is not None and str(emp["id"]) not in h["accounts"]:
        empty.append("bank_no")
    if h.get("private") is not None and str(emp["id"]) not in h["private"]:
        empty.append("id_card")
    fill = [k for k in empty if f.get(k)]
    gone = emp.get("status") == "resigned"
    now = "มีแล้ว ตรงกัน" if not diffs else f"มีแล้ว แต่ไม่ตรงกับกระดาษ: {', '.join(diffs)} — แก้ที่หน้าพนักงาน (หน้านี้ไม่แก้ให้)"
    if gone:
        now = f"ลาออกแล้ว (วันสุดท้าย {hr.dmy(emp.get('end_date')) or 'ไม่ได้ใส่'}) · " + now
    if empty:
        now += " · ยังว่างในระบบ: " + ", ".join(FILL_TH[k] for k in empty)
    notes = [{"text": f"{c['label']}: ในกระดาษ {c['paper']} · ในระบบ {c['system']} — ไม่ตรงกัน", "warn": True} for c in compare if not c["same"]]
    if gone:
        block = "คนนี้ลาออกแล้ว — ถ้ากลับมาทำงาน กด “กลับเข้าทำงาน” ที่หน้าพนักงาน หรือกด “คนใหม่”"
    elif fill:
        block = None
    elif diffs:
        block = f"มีแล้ว แต่ไม่ตรงกับกระดาษ ({', '.join(diffs)}) — แก้ที่หน้าพนักงาน"
    else:
        block = "มีแล้ว ตรงกัน — เติมช่องที่ยังว่างก่อนถ้าจะบันทึก" if empty else "มีแล้ว ตรงกัน — ไม่มีอะไรต้องบันทึก"
    dest = f"พนักงาน · {name} ({emp['code']}) · ไม่เพิ่มคนใหม่" + (" · เติม: " + ", ".join(FILL_TH[k] for k in fill) if fill else "")
    return {"employee": who, "level": None, "block": block, "hard": gone, "now": now, "dest": dest, "new_code": None, "near": [], "compare": compare,
            "empty": empty, "name_unsure": False, "picks": _hire_picks(h, f, ("pay_group", "paid_by")), "notes": notes}


def _state_licence(it: dict, emp: Optional[dict], h: dict) -> dict:
    from app import employees
    hr = _hr()
    f = it.get("fields") or {}
    out = {"employee": None, "level": None, "block": None, "picks": {}, "notes": []}
    if not emp:
        read = it.get("employee_name_read")
        return {**out, "now": "ยังไม่รู้ว่าเป็นใบขับขี่ของใคร — เลือกคนก่อน" + (f" (ในสำเนา: {read})" if read else ""),
                "dest": "ใบขับขี่ · ยังไม่ได้เลือกคน" + (f" (ในสำเนา: {read})" if read else ""), "block": "เลือกพนักงานก่อน"}
    name = employees.display_name(emp.get("prefix"), emp["full_name"])
    out["employee"] = {"code": emp["code"], "name": name, "nickname": emp.get("nickname") or "", "position": emp.get("position") or "",
                       "branch": emp.get("branch"), "status": emp.get("status") or "active"}
    head = f"ใบขับขี่ · {name} ({emp['code']})"
    pic = f"รูปหน้า {it['page']}"
    if h.get("licences") is None:
        return {**out, "now": "อ่านใบขับขี่ในระบบไม่สำเร็จ — ลองเปิดใหม่", "dest": head, "block": "อ่านข้อมูลในระบบไม่สำเร็จ"}
    mine = h["licences"].get(emp["id"], [])
    if not mine:
        return {**out, "now": "ยังไม่มีใบขับขี่ในระบบ",
                "dest": f"{head} · เพิ่ม" + (f" หมดอายุ {hr.dmy(f['expires_on'])}" if f.get("expires_on") else " (ยังไม่มีวันหมดอายุ)") + f" + {pic}"}
    doc = mine[-1]
    have, want = str(doc.get("expires_on") or "")[:10] or None, f.get("expires_on")
    differs = bool(want and have and want != have)
    todo = []
    if not doc.get("has_file") or differs:
        todo.append(f"แนบ{pic}")
    if f.get("licence_no") and not doc.get("doc_no"):
        todo.append("เติมเลขที่")
    if want and want != have:
        todo.append(f"{'แก้' if have else 'เติม'}วันหมดอายุเป็น {hr.dmy(want)}")
    now = "ในระบบมีแล้ว: " + (f"หมดอายุ {hr.dmy(have)}" if have else "ยังไม่มีวันหมดอายุ") + (" · มีรูปแล้ว" if doc.get("has_file") else " · ยังไม่มีรูป")
    if differs:
        now += f" — ไม่ตรงกับสำเนา (สำเนา: หมดอายุ {hr.dmy(want)})"
        out["notes"] = [{"text": f"วันหมดอายุในระบบ {hr.dmy(have)} ไม่ตรงกับสำเนา {hr.dmy(want)} — บันทึก = แก้ในระบบเป็นวันที่ในช่อง ตรวจกับรูปก่อน", "warn": True}]
    elif want:
        now += " — ตรงกับสำเนา"
    if not todo:
        out["block"] = "มีแล้ว ตรงกัน — ไม่มีอะไรต้องบันทึก"
    return {**out, "now": now, "dest": head + (" · " + " · ".join(todo) if todo else ""), "doc_id": doc["id"]}


def state(it: dict, ctx: dict, today: Optional[date] = None) -> dict:
    h = ctx.get("hire") or {}
    emp = ctx["by_code"].get(str(it.get("employee_code") or "").upper()) if it.get("employee_code") else None
    if it["kind"] == "licence":
        return _state_licence(it, emp, h)
    return _state_old(it, emp, ctx, h) if emp else _state_new(it, ctx, h)


# ------------------------------------------------------------------ checking what the owner sends
def _pick(v, allowed, msg: str):
    v = str(v or "").strip() or None
    if v is not None and v not in allowed:
        raise _hr()._err(msg)
    return v


def _extras(data: dict, position=None, has_rule: bool = False) -> dict:
    """The optional part, checked: pay group, paid-by, account number, ID number (and the truck of a new driver)."""
    from app import employees, payroll
    hr = _hr()
    out = {"pay_group": _pick(data.get("pay_group"), payroll.GROUP_LABELS, "กลุ่มคิดเงินไม่ถูกต้อง — เลือกจากรายการ"),
           "paid_by": _pick(data.get("paid_by"), PAID_BY, "จ่ายทาง: เลือก โอนธนาคาร หรือ เงินสด")}
    bank = re.sub(r"\s+", " ", str(data.get("bank_no") or "")).strip() or None
    if bank and not re.fullmatch(r"\d[\d -]{5,24}", bank):
        raise hr._err("เลขบัญชีไม่ถูกต้อง (ตัวเลขและขีดเท่านั้น)")
    out["bank_no"] = bank
    try:
        out["id_card"] = staff_private.clean(data.get("id_card"))
    except staff_private.InvalidId as exc:
        raise hr._err(str(exc))
    if (out["paid_by"] or bank) and not (out["pay_group"] or has_rule):
        raise hr._err("เลือกกลุ่มคิดเงินก่อน — จ่ายทาง / เลขบัญชี เก็บในกติกาเงินเดือนของคนนี้")
    out["vehicle_id"] = str(data.get("vehicle_id") or "").strip() or None
    if out["vehicle_id"] and not employees.is_driver_position(position):
        raise hr._err("รถที่ขับ: เลือกได้เฉพาะตำแหน่งพนักงานขับรถ")
    return out


def clean_new(data: dict, today: date) -> dict:
    from app import employees
    hr = _hr()
    name = hr._txt(data.get("full_name"), 120)
    if not name:
        raise hr._err("ใส่ชื่อ - สกุลด้วย")
    branch = _pick(data.get("branch"), employees.BRANCHES, "เลือกสาขาให้ถูกต้อง")
    if not branch:
        raise hr._err("เลือกสาขาด้วย")
    position = _pick(data.get("position"), employees.POSITION_PRESETS, "เลือกตำแหน่งจากรายการ")
    if not position:
        raise hr._err("เลือกตำแหน่งด้วย")
    start = hr._date_in(data.get("start_date"), "วันเริ่มงาน", today, ahead=31)
    rate = hr._money_in(data.get("daily_rate"), "ค่าแรง / วัน", hr.MAX_RATE)
    prob = _pick(data.get("probation"), ("yes", "no"), "ทดลองงาน: เลือก มี หรือ ไม่มี")
    if not prob:
        raise hr._err("ทดลองงาน: เลือก มี หรือ ไม่มี")
    phone = hr._txt(data.get("phone"), 30) or None
    if phone and not re.fullmatch(r"[\d+][\d -]{5,28}", phone):
        raise hr._err("เบอร์โทรไม่ถูกต้อง")
    return {"prefix": _pick(data.get("prefix"), PREFIXES, "คำนำหน้าต้องเป็น นาย / นาง / นางสาว"), "full_name": name,
            "nickname": hr._txt(data.get("nickname"), 40) or None, "branch": branch, "position": position, "start_date": start,
            "daily_rate": rate, "probation": prob, "phone": phone, **_extras(data, position)}


def clean_licence(data: dict, today: date) -> dict:
    hr = _hr()
    issued = hr._date_in(data.get("issued_on"), "วันออกใบขับขี่", today, need=False)
    raw = data.get("expires_on")
    expires = None
    if raw not in (None, ""):
        expires = hr._iso(raw)
        if not expires:
            raise hr._err("วันหมดอายุไม่ถูกต้อง (ปีต้องเป็น ค.ศ. เช่น 2029)")
        if issued and expires <= issued:
            raise hr._err("วันหมดอายุต้องหลังวันออกใบขับขี่")
    return {"licence_no": hr._txt(data.get("licence_no"), 60) or None, "issued_on": issued, "expires_on": expires}


# ------------------------------------------------------------------ บันทึก
def _write_extras(emp_id: str, f: dict, today: date, said: list, failed: list, labels_only: bool = False) -> None:
    """Pay group, paid-by, account, ID number: each on its own, and one that fails is SAID (the person is already there: the card must
    still end up recorded, or a second press would be asked to add him again). The numbers are never put in the line."""
    from app import payroll, payroll_export, payroll_rules
    hr = _hr()
    touched = False
    if f.get("pay_group"):
        try:
            payroll_rules.save(emp_id, {"pay_group": f["pay_group"]}, today)
            said.append(FILL_TH["pay_group"] if labels_only else f"กลุ่มคิดเงิน {f['pay_group']}")
        except (payroll_rules.RuleError, payroll.PayrollError, supabase.SupabaseError) as exc:
            failed.append(f"กลุ่มคิดเงิน ({exc})")
    if f.get("paid_by"):
        try:
            rows = supabase.update("employee_pay_rules", {"employee_id": f"eq.{emp_id}"},
                                   {"paid_by": f["paid_by"], "paid_by_source": f"ใบสมัครงาน (หน้าตรวจเอกสาร) {hr.dmy(today.isoformat())}"})
            if not rows:
                raise supabase.SupabaseError("ยังไม่มีกติกาเงินเดือนของคนนี้")
            touched = True
            said.append(FILL_TH["paid_by"] if labels_only else f"จ่ายทาง {PAID_BY[f['paid_by']]}")
        except supabase.SupabaseError as exc:
            failed.append(f"จ่ายทาง ({exc})")
    if f.get("bank_no"):
        try:
            if not payroll_export.set_account(emp_id, f["bank_no"]):
                raise supabase.SupabaseError("ยังไม่มีกติกาเงินเดือนของคนนี้")
            touched = True
            said.append(FILL_TH["bank_no"] if labels_only else "เลขบัญชี บันทึกแล้ว")
        except supabase.SupabaseError:
            failed.append("เลขบัญชี")
    if f.get("id_card"):
        try:
            staff_private.put(emp_id, f["id_card"])
            said.append(FILL_TH["id_card"] if labels_only else "เลขบัตรประชาชน บันทึกแล้ว")
        except supabase.SupabaseError:
            failed.append("เลขบัตรประชาชน")
    if touched:
        payroll.forget()


def _fail_words(failed: list) -> str:
    return (" · ยังไม่ได้บันทึก: " + ", ".join(failed) + " — ใส่ที่หน้าพนักงาน / คำนวณเงินเดือน") if failed else ""


def _sent(it: dict, body: dict) -> dict:
    hr = _hr()
    sent = body.get("fields")
    if sent is not None and not isinstance(sent, dict):
        raise hr._err("ข้อมูลไม่ถูกต้อง")
    extra = [k for k in sent or {} if k not in FIELDS[it["kind"]]]
    if extra:
        raise hr._err(f"แก้ช่อง {extra[0]} ไม่ได้")
    return {k: v for k, v in {**(it.get("fields") or {}), **(sent or {})}.items() if k in FIELDS[it["kind"]]}


def record(row: dict, it: dict, items: list, body: dict, who: str = "") -> dict:
    """บันทึก on a hire / licence card -> what the item becomes ({fields, employee_code, match, result, dest}). Raises InboxError
    before anything is written when it cannot be recorded."""
    from app import employees
    hr = _hr()
    today = employees.today_th()
    merged = _sent(it, body)
    code = body["employee_code"] if "employee_code" in body else it.get("employee_code")
    code = re.sub(r"\s+", "", str(code or "")).upper() or None
    ref = f"{row.get('file_name') or 'เอกสาร'} หน้า {it['page']}"
    try:
        if it["kind"] == "licence":
            return _record_licence(row, it, merged, code, today, who)
        if code:
            return _record_fill(it, merged, code, today)
        return _record_new(it, items, merged, body, today, ref)
    except employees.InvalidEmployee as exc:
        raise hr._err(str(exc))


def _record_fill(it: dict, merged: dict, code: str, today: date) -> dict:
    hr = _hr()
    emp = hr._person(code)
    trial = {**it, "fields": merged, "employee_code": emp["code"]}
    ctx = hr.context([trial], people=[emp])
    st = state(trial, ctx, today)
    if st.get("block"):
        raise hr._err(st["block"])
    rule = ((ctx.get("rules") or {}).get(emp["id"]) or [None])[0]
    f = _extras({k: merged.get(k) for k in st["empty"]}, has_rule=bool(rule))
    said, failed = [], []
    _write_extras(emp["id"], f, today, said, failed, labels_only=True)
    result = f"{_disp(emp)} · มีอยู่แล้ว ไม่เพิ่มคนใหม่" + (" · เติม: " + ", ".join(said) if said else "") + _fail_words(failed)
    return {"fields": {**merged, **dict.fromkeys(SECRET)}, "employee_code": emp["code"],
            "match": it.get("match") if emp["code"] == it.get("employee_code") else "picked", "result": result, "dest": st.get("dest")}


def _record_new(it: dict, items: list, merged: dict, body: dict, today: date, ref: str) -> dict:
    from app import employees, rates
    hr = _hr()
    f = clean_new(merged, today)
    read = it.get("read") or {}
    if read.get("name_unsure") and body.get("name_ok") is not True and f["full_name"] == (it.get("fields") or {}).get("full_name"):
        raise hr._err("ชื่ออ่านไม่ชัด — ตรวจชื่อ - สกุลกับรูปก่อน แล้วแก้ หรือติ๊ก “ชื่อถูกแล้ว”")
    trial = {**it, "fields": f, "employee_code": None}
    ctx = hr.context([trial], people=[])
    h = ctx.get("hire") or {}
    st = state(trial, ctx, today)
    if st.get("block"):                                    # someone with this name is there now, a close name not decided, a field missing
        raise hr._err(st["block"])
    truck = None
    if f.get("vehicle_id"):
        truck = next((v for v in h.get("vehicles") or [] if str(v["id"]) == f["vehicle_id"] and not v.get("main_driver_id")), None)
        if not truck:
            raise hr._err("ไม่พบรถคันนี้ หรือรถมีคนขับหลักแล้ว — เลือกใหม่ หรือเว้นว่างแล้วตั้งที่ทะเบียนรถ")
    start = date.fromisoformat(f["start_date"])
    trial_end = rates.default_probation_end(start) if f["probation"] == "yes" else None
    data = {"code": st["new_code"], "full_name": f["full_name"], "nickname": f.get("nickname") or "", "branch": f["branch"], "position": f["position"],
            "phone": f.get("phone") or "", "notes": f"เพิ่มจากใบสมัครงาน ({ref})"[:500], "start_date": f["start_date"]}
    if f.get("prefix"):
        data["prefix"] = f["prefix"]
    if trial_end:
        data["probation_end"] = trial_end.isoformat()
    made = employees.create_employee(data)                 # the one write that decides: after it the card always ends up recorded
    said = [f"เพิ่มพนักงานใหม่ เริ่ม {hr.dmy(f['start_date'])}"]
    failed: list = []
    try:
        rates.add_rate(made["id"], {"daily_rate": f["daily_rate"], "effective_from": f["start_date"], "kind": "probation" if trial_end else "normal",
                                    "reason": "เริ่มงาน (ใบสมัครงาน)", "memo_ref": ref[:100]})
        said.append(f"ค่าแรง {hr.baht(f['daily_rate'])}/วัน" + (f" (ทดลองงานถึง {hr.dmy(trial_end.isoformat())})" if trial_end else ""))
    except (rates.InvalidRate, employees.InvalidEmployee, employees.NotFound, supabase.SupabaseError) as exc:
        logger.warning("inbox hire: rate not written for %s: %r", made.get("code"), exc)
        failed.append("ค่าแรง")
    _write_extras(made["id"], f, today, said, failed)
    if truck:
        try:
            if not made.get("driver_id") or not supabase.update("vehicles", {"id": f"eq.{truck['id']}", "main_driver_id": "is.null"},
                                                                {"main_driver_id": made["driver_id"]}):
                raise supabase.SupabaseError("no driver row / truck taken")
            said.append(f"รถ #{truck.get('vehicle_number')} ({truck.get('plate_number') or 'ไม่มีทะเบียน'})")
            from app import fleet
            fleet._changed()
        except Exception as exc:                           # noqa: BLE001 -- said, never undoes the person
            logger.warning("inbox hire: truck not set for %s: %r", made.get("code"), exc)
            failed.append("รถที่ขับ")
    person = {"code": made["code"], "prefix": made.get("prefix"), "full_name": made["full_name"], "nickname": made.get("nickname")}
    for other in items:                                    # the licence copy that came with the application now knows whose it is
        if (other is not it and other.get("kind") == "licence" and other.get("status") == "pending" and not other.get("employee_code")
                and other.get("employee_name_read") and hr.name_score(other["employee_name_read"], person) >= hr.NAME_SURE):
            other.update(employee_code=made["code"], match="name")
    return {"fields": {**f, **dict.fromkeys(SECRET)}, "employee_code": made["code"], "match": "new",
            "result": f"{_disp(person)} · " + " · ".join(said) + _fail_words(failed), "dest": st.get("dest")}


def _record_licence(row: dict, it: dict, merged: dict, code: Optional[str], today: date, who: str) -> dict:
    from app import licences
    hr = _hr()
    f = clean_licence(merged, today)
    emp = hr._person(code)
    trial = {**it, "fields": f, "employee_code": emp["code"]}
    ctx = hr.context([trial], people=[emp])
    st = state(trial, ctx, today)
    if st.get("block"):
        raise hr._err(st["block"])
    said, failed = [], []
    try:
        if st.get("doc_id") is None:
            doc = licences.create({"kind": "driving", "employee_id": emp["id"], "doc_no": f.get("licence_no") or "", "issued_on": f.get("issued_on"),
                                   "expires_on": f.get("expires_on")})
            said.append("เพิ่มใบขับขี่" + (f" หมดอายุ {hr.dmy(f['expires_on'])}" if f.get("expires_on") else ""))
            attach = True
        else:
            doc = next(d for d in ctx["hire"]["licences"][emp["id"]] if d["id"] == st["doc_id"])
            have = str(doc.get("expires_on") or "")[:10] or None
            change = {}
            if f.get("licence_no") and not doc.get("doc_no"):
                change["doc_no"] = f["licence_no"]
            if f.get("issued_on") and not doc.get("issued_on"):
                change["issued_on"] = f["issued_on"]
            if f.get("expires_on") and f["expires_on"] != have:
                change["expires_on"] = f["expires_on"]
                said.append(f"{'แก้' if have else 'เติม'}วันหมดอายุเป็น {hr.dmy(f['expires_on'])}")
            if "doc_no" in change:
                said.append("เติมเลขที่")
            if change:
                licences.update(doc["id"], change)
            attach = not doc.get("has_file") or "expires_on" in change
    except licences.LicenceError as exc:
        raise hr._err(str(exc))
    if attach:
        try:
            data = hr._inbox().page_image(row["id"], int(it["page"]))
            licences.add_file(doc["id"], f"{row.get('file_name') or 'เอกสาร'} หน้า {it['page']}.jpg", data, who or "", read=False)
            said.append(f"แนบรูปหน้า {it['page']}")
        except Exception as exc:                           # noqa: BLE001 -- the dates are in; the picture can be added on the card
            logger.warning("inbox hire: licence picture not attached (%s p%s): %r", row.get("id"), it.get("page"), exc)
            failed.append("รูปสำเนา (แนบเองที่การ์ดใบขับขี่)")
    return {"fields": f, "employee_code": emp["code"], "match": it.get("match") if emp["code"] == it.get("employee_code") else "picked",
            "result": f"{_disp(emp)} · ใบขับขี่: " + " · ".join(said or ["ไม่มีอะไรเปลี่ยน"]) + (" · ยังไม่ได้แนบ: " + ", ".join(failed) if failed else ""),
            "dest": st.get("dest")}


# ------------------------------------------------------------------ what leaves the server
def scrub(out: dict, hr_access: str) -> dict:
    """inbox.get's answer, made safe to send: the page reads' `details` (the facts as written, for the server's own HR call) and the
    preview's copy of the items never leave; for someone without the staff menu the ID-card number is cut from the items and from the
    text of the staff pages. The stored row is not touched."""
    def pages(p):
        if not isinstance(p, dict):
            return p
        p = {k: v for k, v in p.items() if k != "hr_items"}
        if isinstance(p.get("ai_pages"), list):
            reads = []
            for r in p["ai_pages"]:
                if isinstance(r, dict):
                    r = {k: v for k, v in r.items() if k != "details"}
                    if hr_access != "ok" and r.get("page_kind") in ("memo", "other"):
                        r = {k: (staff_private.hide(v) if isinstance(v, str) else v) for k, v in r.items()}
                reads.append(r)
            p["ai_pages"] = reads
        return p
    out["preview"] = pages(out.get("preview"))
    if out.get("pending_preview"):
        out["pending_preview"] = pages(out["pending_preview"])
    if hr_access != "ok" and isinstance(out.get("hr"), dict):
        items = []
        for it in out["hr"].get("items") or []:
            it = {k: (staff_private.hide(v) if isinstance(v, str) else v) for k, v in it.items()}
            if isinstance(it.get("fields"), dict):
                it["fields"] = {k: (None if k in SECRET else v) for k, v in it["fields"].items()}
            if isinstance(it.get("read"), dict):
                it["read"] = {k: (staff_private.hide(v) if isinstance(v, str) else v) for k, v in it["read"].items()}
            items.append(it)
        out["hr"] = {**out["hr"], "items": items}
    return out
