"""
เอกสารพนักงาน -- หนังสือเตือน (warning notices) and บันทึกข้อความ (memos), kept as a tracked record per employee (employee_documents, schema_v24.sql).

  draft    the form can still be changed; nothing is numbered
  issued   "ออกเอกสาร": gets its number (SB001/2569 | KK001/2569 = branch + running number + พ.ศ., counted per branch per year) and is FROZEN: `snapshot`
           keeps the employee's name / position, the letterhead, the signer and the loan table as they were that day, so an issued paper never changes
           when the employee record does. A wrong one is cancelled and a new one made (duplicate()).
  signed / refused   the employee's acknowledgement, marked by hand after the paper was printed and signed (refused = would not sign; witnesses)
  cancelled          kept in the history, no longer counted (not in the warning count)

The paper itself (Angsana New 16, title 22) is drawn by static/documents.js and printed from the browser; the owner's signature (a PNG with a clear
background, set once on the documents page) is added only when "ใส่ลายเซ็น" is ticked. Pure rules (clean_document, next_level, number_for ...) are
unit-tested; the database calls are thin. Needs schema_v21 / v23 / v24. Same HR_PIN lock as the rest of พนักงาน.

Papers not about one employee (schema_v108.sql, owner 2 Dec 2026): หนังสือออก ('letter', to a customer / government office / supplier) and
ประกาศ ('announcement'). employee_id is null, the letterhead (branch) is chosen on the paper, and each has ONE company-wide run restarting every
Buddhist year: ที่ สบ. 001/2569 for letters, ประกาศที่ 1/2569 for announcements. Warnings and memos keep their per-branch SB / KK run. Every kind
can also be downloaded as an Excel file in the owner's memo template (app/doc_excel.py) and drafted by AI from a short note (app/doc_ai.py).

The kind of a DRAFT can be changed (change_kind, owner 2 Dec 2026: "let me choose doc type"): only while it is a draft with no number (a number
belongs to its kind's run), in one write filtered on status = draft. What was typed moves with it -- เรื่อง, the date, ใส่ลายเซ็น, the main text
(a memo / letter / announcement's body <-> a warning's ความผิดที่กระทำ) -- and what the new kind has no place for is put aside in
content["kept"][<old kind>] (switch_values), so switching back brings it back: a letter's เรียน / สิ่งที่ส่งมาด้วย, a memo's เรียน / แบบ / ช่องเซ็น
รับทราบ / เงินกู้, a warning's วันที่กระทำผิด / การลงโทษ / ยอดหัก / ระดับ. A loan table and a warning level belong to one person: they come back
only for the same employee. To a warning / memo the employee is required and the letterhead becomes his branch (as when one is made); to a
letter / announcement the employee is cleared (schema_v108's check) and the letterhead stays what it was.
"""
import base64
import re
import time
import uuid
from datetime import date, datetime
from typing import Optional

from app import employees, loans, supabase

COMPANY = "บริษัท สระบุรีวารีเทพ จำกัด"
LETTERHEADS = {
    "สระบุรี": {"prefix": "SB", "name": f"{COMPANY} (สาขาสระบุรี)", "address": "เลขที่ 72/9 หมู่ 8 ตำบลตลิ่งชัน อำเภอเมือง จังหวัดสระบุรี 18000", "phone": "โทร. 080-030-7033"},
    "แก่งคอย": {"prefix": "KK", "name": f"{COMPANY} (สาขาแก่งคอย)", "address": "เลขที่ 150 หมู่ 8 ตำบลบ้านป่า อำเภอแก่งคอย จังหวัดสระบุรี 18110", "phone": "โทร. 080-030-7033"},
}
SIGNER_NAME = "สิริวัชร์ สิริรัตนชัยกุล"
SIGNER_TITLE = {"warning": "ผู้บริหาร", "memo": "รองผู้จัดการ", "letter": "รองผู้จัดการ", "announcement": "รองผู้จัดการ"}   # as on the existing papers
MEMO_TO = "คุณเสาวลักษณ์ เทพพิทักษ์"
WARNING_SUBJECT = "การฝ่าฝืนคำสั่ง ระเบียบ หรือข้อบังคับเกี่ยวกับการทำงาน"
TYPES = {"warning": "หนังสือเตือน", "memo": "บันทึกข้อความ", "letter": "หนังสือออก", "announcement": "ประกาศ"}
EMPLOYEE_TYPES = ("warning", "memo")                     # about one employee: numbered per branch (SB001/2569, KK001/2569)
COMPANY_TYPES = ("letter", "announcement")               # not about one employee: one company-wide run each (schema_v108)
LETTER_PREFIX = "สบ."
ANNOUNCE_END = "จึงประกาศมาเพื่อทราบโดยทั่วกัน"
LEVELS = {0: "ตักเตือนด้วยวาจา (บันทึกไว้)", 1: "เตือนเป็นลายลักษณ์อักษร ครั้งที่ 1", 2: "เตือนเป็นลายลักษณ์อักษร ครั้งที่ 2", 3: "เตือนครั้งสุดท้าย"}
OFFENCES = ["หยุดงานโดยไม่แจ้งล่วงหน้า", "ขาดความรับผิดชอบในหน้าที่", "เล่นโทรศัพท์ขณะทำงาน", "ดื่มสุราในเวลาทำงาน", "ขับรถโดยประมาท", "มาสาย / ออกก่อนเวลา",
            "ทะเลาะวิวาทในที่ทำงาน", "ทำให้ทรัพย์สินของบริษัทเสียหาย"]
STATUSES = ("draft", "issued", "signed", "refused", "cancelled")
STATUS_LABELS = {"draft": "ร่าง", "issued": "ออกแล้ว · รอเซ็น", "signed": "เซ็นรับทราบแล้ว", "refused": "ปฏิเสธลงนาม", "cancelled": "ยกเลิก"}
NEEDS_V24 = "ยังใช้เอกสารพนักงานไม่ได้ — ต้องรันไฟล์ schema_v24.sql ใน Supabase ก่อน"
NEEDS_V108 = "ยังออกหนังสือออก / ประกาศไม่ได้ — ต้องรันไฟล์ schema_v108.sql ใน Supabase ก่อน"
MAX_SIGNATURE_BYTES = 400_000

InvalidDocument = type("InvalidDocument", (employees.InvalidEmployee,), {"__doc__": "User-fixable problem; str() is a Thai message safe to show."})
THAI_MONTHS = ["มกราคม", "กุมภาพันธ์", "มีนาคม", "เมษายน", "พฤษภาคม", "มิถุนายน", "กรกฎาคม", "สิงหาคม", "กันยายน", "ตุลาคม", "พฤศจิกายน", "ธันวาคม"]

employees.REFERENCED_BY.append(("employee_documents", "employee_id"))        # an employee with papers on file can only be ลาออก, never deleted


# ------------------------------------------------------------------ pure helpers
def thai_date(iso) -> str:
    """"2026-10-26" -> "26 ตุลาคม 2569"; anything else is returned as it was typed."""
    try:
        d = date.fromisoformat(str(iso)[:10])
    except ValueError:
        return str(iso or "")
    return f"{d.day} {THAI_MONTHS[d.month - 1]} {d.year + 543}"


def number_for(branch: str, year_be: int, seq: int) -> str:
    """SB001/2569 -- the branch's two letters, a three-digit running number, a slash and the Buddhist year."""
    return f"{LETTERHEADS[branch]['prefix']}{seq:03d}/{year_be}"


def number_of(doc_type: str, branch: str, year_be: int, seq: int) -> str:
    """The number of any kind of paper: SB001/2569 (warning / memo, per branch), สบ. 001/2569 (letter), 1/2569 (announcement: ประกาศที่ 1/2569)."""
    if doc_type == "letter":
        return f"{LETTER_PREFIX} {seq:03d}/{year_be}"
    if doc_type == "announcement":
        return f"{seq}/{year_be}"
    return number_for(branch, year_be, seq)


def run_filter(doc_type: str, branch: str, year_be: int) -> dict:
    """The rows sharing a paper's running number: a warning / memo counts with both kinds of its branch, a letter / announcement with its own
    kind across the company. The unique indexes of schema_v108 are the same runs, so two issued at once cannot share a number."""
    if doc_type in COMPANY_TYPES:
        return {"doc_type": f"eq.{doc_type}", "doc_year": f"eq.{year_be}"}
    return {"branch": f"eq.{branch}", "doc_type": f"in.({','.join(EMPLOYEE_TYPES)})", "doc_year": f"eq.{year_be}"}


def next_seq(taken: list[int]) -> int:
    return max(taken, default=0) + 1


def _text(value, limit: int) -> str:
    return re.sub(r"[ \t]+", " ", str(value or "").replace("\r", "")).strip()[:limit]


def _block(value, limit: int) -> str:
    """Several lines kept as lines (a memo's body, an offence written on two lines)."""
    return "\n".join(re.sub(r"[ \t]+", " ", ln).strip() for ln in str(value or "").replace("\r", "").split("\n")).strip()[:limit]


def _money_or_none(value, what: str) -> Optional[float]:
    if value in (None, ""):
        return None
    try:
        n = float(str(value).replace(",", "").strip())
    except ValueError:
        raise InvalidDocument(f"{what}ไม่ถูกต้อง")
    if n < 0 or n > 1_000_000:
        raise InvalidDocument(f"{what}ไม่ถูกต้อง")
    return round(n, 2)


def clean_document(data: dict, *, existing: Optional[dict] = None, today: Optional[date] = None) -> dict:
    """The fields to write for a new draft (existing=None) or a change to a draft. Raises InvalidDocument in Thai."""
    today = today or employees.today_th()
    creating = existing is None
    values: dict = {}
    if creating:
        doc_type = _text(data.get("doc_type"), 20)
        if doc_type not in TYPES:
            raise InvalidDocument("เลือกประเภทเอกสาร")
        if doc_type in EMPLOYEE_TYPES:
            try:
                values["employee_id"] = str(uuid.UUID(str(data.get("employee_id"))))
            except ValueError:
                raise InvalidDocument("เลือกพนักงานด้วย")
        values["doc_type"] = doc_type
    doc_type = values.get("doc_type") or (existing or {}).get("doc_type")
    company = doc_type in COMPANY_TYPES
    if company and (creating or "branch" in data):
        branch = _text(data.get("branch") or "สระบุรี", 20)
        if branch not in LETTERHEADS:
            raise InvalidDocument("เลือกหัวกระดาษ (สาขา)")
        values["branch"] = branch
    if creating or "doc_date" in data:
        try:
            d = date.fromisoformat(str(data.get("doc_date") or today.isoformat())[:10])
        except ValueError:
            raise InvalidDocument("วันที่ไม่ถูกต้อง")
        if d.year < 1950 or d.year >= 2400:
            raise InvalidDocument("วันที่ไม่ถูกต้อง (ปีต้องเป็น ค.ศ. เช่น 2026)")
        if d > today:
            raise InvalidDocument("วันที่เป็นวันในอนาคต")
        values["doc_date"] = d.isoformat()
    if creating or "subject" in data:
        subject = _text(data.get("subject"), 200)
        if not subject and doc_type == "warning":
            subject = WARNING_SUBJECT
        values["subject"] = subject or None
    if "with_signature" in data or creating:
        values["with_signature"] = bool(data.get("with_signature", True))
    if "notes" in data:
        values["notes"] = _text(data.get("notes"), 500) or None
    if company:
        if creating:
            values["loan_id"] = None                            # a loan table belongs to a memo about one employee
    elif "loan_id" in data or creating:
        try:
            values["loan_id"] = str(uuid.UUID(str(data["loan_id"]))) if data.get("loan_id") else None
        except ValueError:
            raise InvalidDocument("เลือกเงินกู้ไม่ถูกต้อง")
    if doc_type == "warning":
        if creating or "warning_level" in data:
            try:
                level = int(str(data.get("warning_level") if data.get("warning_level") not in (None, "") else 1))
            except ValueError:
                raise InvalidDocument("เลือกระดับการเตือน")
            if level not in LEVELS:
                raise InvalidDocument("เลือกระดับการเตือน")
            values["warning_level"] = level
        if creating or "content" in data:
            c = data.get("content") or {}
            # a draft may be half written: what must be filled in is checked when the paper is issued
            values["content"] = {"offence_date": _text(c.get("offence_date"), 60), "offence": _block(c.get("offence"), 800), "punishment": _block(c.get("punishment"), 400),
                                 "penalty_amount": _money_or_none(c.get("penalty_amount"), "ยอดที่หัก"), "show_witnesses": bool(c.get("show_witnesses"))}
    elif doc_type == "memo":
        if creating or "content" in data:
            c = data.get("content") or {}
            values["content"] = {"to": _text(c.get("to") or MEMO_TO, 100), "body": _block(c.get("body"), 6000), "preset": _text(c.get("preset"), 30),
                                 "show_ack": bool(c.get("show_ack"))}
    elif doc_type == "letter":
        if creating or "content" in data:
            c = data.get("content") or {}
            values["content"] = {"to": _text(c.get("to"), 200), "attachments": _block(c.get("attachments"), 400), "body": _block(c.get("body"), 6000)}
            values["recipient"] = values["content"]["to"] or None
    elif doc_type == "announcement":
        if creating or "content" in data:
            c = data.get("content") or {}
            values["content"] = {"body": _block(c.get("body"), 6000)}
    kept = ((existing or {}).get("content") or {}).get("kept")
    if kept and "content" in values:
        values["content"]["kept"] = kept                       # put aside by change_kind: kept by the server, never taken from the form
    return values


# the main text of each kind (it moves when the kind changes) and what only that kind has (put aside, brought back when the kind returns)
MAIN_TEXT = {"warning": "offence", "memo": "body", "letter": "body", "announcement": "body"}
TEXT_LIMIT = {"warning": 800, "memo": 6000, "letter": 6000, "announcement": 6000}
OWN_FIELDS = {"warning": ("offence_date", "punishment", "penalty_amount", "show_witnesses"), "memo": ("to", "preset", "show_ack"),
              "letter": ("to", "attachments"), "announcement": ()}
KIND_FROZEN = "ออกเอกสารแล้วเปลี่ยนประเภทไม่ได้ — เลขที่เป็นของลำดับเลขของประเภทนั้นแล้ว ให้ยกเลิกแล้วสร้างฉบับใหม่"
CHANGED_ELSEWHERE = "เอกสารนี้ถูกเปลี่ยนประเภทหรือพนักงานจากที่อื่นแล้ว — เปิดเอกสารนี้ใหม่ก่อนแก้ต่อ (ที่พิมพ์ในหน้านี้ยังไม่ได้บันทึก)"


def switch_values(doc: dict, new_type: str, employee_id: Optional[str]) -> dict:
    """The row's new fields when a draft becomes `new_type` (of `employee_id`; None for a letter / announcement). Pure. warning_level is None
    when it has to be worked out for the person (create_document's rule); the branch is the caller's (the employee's, or the paper's own)."""
    old = doc["doc_type"]
    content = dict(doc.get("content") or {})
    kept = {k: dict(v) for k, v in (content.pop("kept", None) or {}).items() if isinstance(v, dict)}
    text = str(content.get(MAIN_TEXT.get(old, "body")) or "")
    mine = {k: content[k] for k in OWN_FIELDS.get(old, ()) if k in content}
    if old == "warning":
        mine["warning_level"] = doc.get("warning_level")
    if old == "memo":
        mine["loan_id"] = doc.get("loan_id")
    if old in EMPLOYEE_TYPES:
        mine["employee_id"] = doc.get("employee_id")
    if old != new_type:
        kept[old] = mine
        back = kept.pop(new_type, {})
    else:                                                       # the same kind for someone else: the fields stay, what was the other person's does not
        back = mine
    same_person = bool(employee_id) and back.get("employee_id") == employee_id
    subject = doc.get("subject") or ""
    if old == "warning" and new_type != "warning" and subject == WARNING_SUBJECT:
        subject = ""                                            # the standard warning subject is no memo's / letter's เรื่อง (it comes back on return)
    if new_type == "warning" and not subject:
        subject = WARNING_SUBJECT
    values = {"doc_type": new_type, "employee_id": employee_id if new_type in EMPLOYEE_TYPES else None, "subject": subject or None,
              "warning_level": None, "loan_id": None}
    if old == "letter":
        values["recipient"] = None                              # recipient is a schema_v108 column: written only when a letter is involved
    text = text[:TEXT_LIMIT[new_type]]
    if new_type == "warning":
        values["content"] = {"offence_date": back.get("offence_date") or "", "offence": text, "punishment": back.get("punishment") or "",
                             "penalty_amount": back.get("penalty_amount"), "show_witnesses": bool(back.get("show_witnesses"))}
        if same_person and back.get("warning_level") in LEVELS:
            values["warning_level"] = back["warning_level"]
    elif new_type == "memo":
        values["content"] = {"to": back.get("to") or MEMO_TO, "body": text, "preset": back.get("preset") or "", "show_ack": bool(back.get("show_ack"))}
        if same_person and back.get("loan_id"):
            values["loan_id"] = back["loan_id"]
    elif new_type == "letter":
        values["content"] = {"to": back.get("to") or "", "attachments": back.get("attachments") or "", "body": text}
        values["recipient"] = values["content"]["to"] or None
    else:
        values["content"] = {"body": text}
    kept = {k: v for k, v in kept.items() if any(x not in (None, "", False) for x in v.values())}
    if kept:
        values["content"]["kept"] = kept
    return values


def next_level(history: list[dict]) -> int:
    """The warning level to suggest for someone: one more than the highest written warning (1 -> 2 -> 3) still counting (not cancelled)."""
    done = [d["warning_level"] for d in history if d.get("doc_type") == "warning" and d.get("status") in ("issued", "signed", "refused") and d.get("warning_level")]
    return min(max(done, default=0) + 1, 3)


def valid_signature(data_uri: str) -> str:
    """The owner's signature: a PNG as a data URI, not bigger than MAX_SIGNATURE_BYTES. Returns it cleaned."""
    m = re.match(r"^data:image/png;base64,([A-Za-z0-9+/=]+)$", str(data_uri or "").strip())
    if not m:
        raise InvalidDocument("ลายเซ็นต้องเป็นไฟล์ภาพ PNG")
    try:
        raw = base64.b64decode(m.group(1), validate=True)
    except ValueError:
        raise InvalidDocument("ไฟล์ลายเซ็นเสีย")
    if not raw.startswith(b"\x89PNG\r\n\x1a\n"):
        raise InvalidDocument("ไฟล์ลายเซ็นไม่ใช่ภาพ PNG")
    if len(raw) > MAX_SIGNATURE_BYTES:
        raise InvalidDocument(f"ไฟล์ลายเซ็นใหญ่เกินไป (ไม่เกิน {MAX_SIGNATURE_BYTES // 1000} KB)")
    return f"data:image/png;base64,{m.group(1)}"


# ------------------------------------------------------------------ the database
_probe = {"at": 0.0, "ok": False}


def has_v24() -> bool:
    now = time.time()
    if now - _probe["at"] < 30:
        return _probe["ok"]
    try:
        supabase.select("employee_documents", {"select": "id", "limit": "1"})
        supabase.select("hr_settings", {"select": "key", "limit": "1"})
        ok = True
    except supabase.SupabaseError:
        ok = False
    _probe.update(at=now, ok=ok)
    return ok


_probe108 = {"at": 0.0, "ok": False}


def has_v108() -> bool:
    """schema_v108 (letters / announcements): the recipient column is there."""
    now = time.time()
    if now - _probe108["at"] < 30:
        return _probe108["ok"]
    try:
        supabase.select("employee_documents", {"select": "recipient", "limit": "1"})
        ok = True
    except supabase.SupabaseError:
        ok = False
    _probe108.update(at=now, ok=ok)
    return ok


def _require() -> None:
    if not (employees.has_v21() and loans.has_v23() and has_v24()):
        raise InvalidDocument(NEEDS_V24)


def _get(doc_id: str) -> dict:
    try:
        did = str(uuid.UUID(str(doc_id)))
    except ValueError:
        raise employees.NotFound()
    rows = supabase.select("employee_documents", {"select": "*", "id": f"eq.{did}", "limit": "1"})
    if not rows:
        raise employees.NotFound()
    return rows[0]


def _all_docs(employee_id: str = "") -> list[dict]:
    params = {"select": "*", "order": "doc_date.desc,created_at.desc,id.asc"}
    if employee_id:
        params["employee_id"] = f"eq.{employee_id}"
    return supabase.select_all("employee_documents", params)


def get_signature() -> Optional[str]:
    rows = supabase.select("hr_settings", {"select": "value", "key": "eq.signature", "limit": "1"})
    return (rows[0]["value"] or {}).get("data_uri") if rows else None


def set_signature(data_uri: str) -> dict:
    _require()
    supabase.insert("hr_settings", [{"key": "signature", "value": {"data_uri": valid_signature(data_uri)}}], on_conflict="key")
    return {"has_signature": True}


def clear_signature() -> dict:
    _require()
    supabase.delete("hr_settings", {"key": "signature"})
    return {"has_signature": False}


def _snapshot(doc: dict, emp: Optional[dict], loan: Optional[dict]) -> dict:
    """What the paper says, as of now: written into the row at issue, and used (live) while it is still a draft. A letter / announcement has no
    employee (None) and uses the letterhead chosen on the paper."""
    head = LETTERHEADS.get(emp.get("branch") or doc.get("branch") if emp else doc.get("branch")) or LETTERHEADS["สระบุรี"]
    snap = {"employee": {"id": emp["id"], "code": emp["code"], "prefix": emp.get("prefix") or "", "gender": emp.get("gender") or "", "full_name": emp["full_name"],
                         "display_name": employees.display_name(emp.get("prefix"), emp["full_name"], emp.get("nickname")), "position": emp.get("position") or "", "branch": emp["branch"]} if emp else None,
            "letterhead": {k: head[k] for k in ("name", "address", "phone")}, "signer": {"name": SIGNER_NAME, "title": SIGNER_TITLE.get(doc["doc_type"], "")},
            "loan": None}
    if loan:
        s = loans.summarize(loan, [], employees.today_th())
        snap["loan"] = {"id": loan["id"], "kind_label": loans.KINDS.get(loan["kind"], ""), "amount": float(loan["amount"]), "plan": loans.describe(loan),
                        "first_month": str(loan.get("first_month") or "")[:7], "schedule": [{"month": r["month"], "amount": r["amount"]} for r in s["schedule"]]}
    return snap


def _card(doc: dict, emp_by_id: dict, loan_by_id: Optional[dict] = None) -> dict:
    company = doc["doc_type"] in COMPANY_TYPES
    emp = {} if company else (emp_by_id.get(doc.get("employee_id")) or {})
    if company:
        live = doc.get("snapshot") or _snapshot(doc, None, None)
    else:
        live = doc.get("snapshot") or _snapshot(doc, emp, (loan_by_id or {}).get(doc.get("loan_id"))) if emp else (doc.get("snapshot") or {})
    c = doc.get("content") or {}
    if doc["doc_type"] == "letter":
        who = c.get("to") or ""
    elif company:
        who = "พนักงานทุกคน"
    else:
        who = employees.display_name(emp.get("prefix"), emp.get("full_name") or "?", emp.get("nickname"))
    return {"id": doc["id"], "doc_type": doc["doc_type"], "type_label": TYPES.get(doc["doc_type"], ""), "employee_id": doc.get("employee_id"), "code": emp.get("code") or "",
            "employee": who, "company": company, "branch": doc["branch"], "doc_date": doc["doc_date"], "date_text": thai_date(doc["doc_date"]),
            "subject": doc.get("subject") or "", "warning_level": doc.get("warning_level"), "level_label": LEVELS.get(doc.get("warning_level"), ""), "content": c, "loan_id": doc.get("loan_id"),
            "with_signature": bool(doc.get("with_signature")), "status": doc["status"], "status_label": "ออกแล้ว" if company and doc["status"] == "issued" else STATUS_LABELS.get(doc["status"], doc["status"]), "number": doc.get("doc_number") or "",
            "issued_at": doc.get("issued_at"), "acknowledged_date": doc.get("acknowledged_date"), "witnesses": doc.get("witnesses") or "", "notes": doc.get("notes") or "",
            "render": live, "frozen": bool(doc.get("snapshot"))}


def options() -> dict:
    from app.config import settings
    ready = employees.has_v21() and loans.has_v23() and has_v24()
    return {"ready": ready, "types": TYPES, "levels": {str(k): v for k, v in LEVELS.items()}, "offences": OFFENCES,
            "statuses": STATUS_LABELS, "memo_to": MEMO_TO, "warning_subject": WARNING_SUBJECT, "company_ready": bool(ready and has_v108()),
            "company_types": list(COMPANY_TYPES), "branches": list(LETTERHEADS), "ai": bool(settings.anthropic_api_key)}


def list_documents(employee_id: str = "", doc_type: str = "") -> dict:
    if not (employees.has_v21() and loans.has_v23() and has_v24()):
        return {"ready": False, "documents": [], "has_signature": False}
    emps = {e["id"]: e for e in employees._all()}
    docs = [d for d in _all_docs(employee_id) if not doc_type or d["doc_type"] == doc_type]
    cards = [_card(d, emps) for d in docs]
    for c in cards:
        c.pop("render", None)                                   # the list does not need the whole paper
    return {"ready": True, "documents": cards, "has_signature": bool(get_signature())}


def get_document(doc_id: str) -> dict:
    _require()
    doc = _get(doc_id)
    emps = {e["id"]: e for e in employees._all()}
    loan = None
    if doc.get("loan_id"):
        rows = supabase.select("employee_loans", {"select": "*", "id": f"eq.{doc['loan_id']}", "limit": "1"})
        loan = rows[0] if rows else None
    card = _card(doc, emps, {doc["loan_id"]: loan} if loan else {})
    if not doc.get("employee_id"):                              # a letter / announcement: no one's warning history
        card["history"], card["suggest_level"] = [], None
        return card
    mine = _all_docs(doc["employee_id"])
    card["history"] = [{"id": d["id"], "number": d.get("doc_number") or "", "date_text": thai_date(d["doc_date"]), "level": d.get("warning_level"), "status": d["status"],
                        "subject": d.get("subject") or ""} for d in mine if d["id"] != doc["id"] and d["doc_type"] == "warning"]
    card["suggest_level"] = next_level([d for d in mine if d["id"] != doc["id"]])
    return card


def suggest(employee_id: str) -> dict:
    """For the new-warning form: the level to suggest and the earlier written warnings of this person."""
    _require()
    emp = employees._get(employee_id)
    hist = [d for d in _all_docs(emp["id"])]
    return {"next_level": next_level(hist), "warnings": [{"number": d.get("doc_number") or "", "date_text": thai_date(d["doc_date"]), "level": d.get("warning_level"), "status": d["status"]}
                                                          for d in hist if d["doc_type"] == "warning"]}


def _require_company(doc_type: str) -> None:
    if doc_type in COMPANY_TYPES and not has_v108():
        raise InvalidDocument(NEEDS_V108)


def create_document(data: dict) -> dict:
    _require()
    values = clean_document(data)
    _require_company(values["doc_type"])
    if values["doc_type"] in COMPANY_TYPES:
        values.setdefault("content", {})
        row = supabase.insert("employee_documents", [values])[0]
        return get_document(row["id"])
    emp = employees._get(values["employee_id"])
    if emp.get("status") == "resigned":
        raise InvalidDocument("คนนี้ลาออกแล้ว — ออกเอกสารใหม่ไม่ได้")
    values["branch"] = emp["branch"]
    if values["doc_type"] == "warning" and data.get("warning_level") in (None, ""):
        values["warning_level"] = next_level(_all_docs(emp["id"]))            # not chosen: one more than the last written warning
    values.setdefault("content", {})
    if values.get("loan_id"):
        _check_loan(values["loan_id"], emp["id"])
    row = supabase.insert("employee_documents", [values])[0]
    return get_document(row["id"])


def _check_loan(loan_id: str, employee_id: str) -> None:
    rows = supabase.select("employee_loans", {"select": "employee_id", "id": f"eq.{loan_id}", "limit": "1"})
    if not rows or rows[0]["employee_id"] != employee_id:
        raise InvalidDocument("เงินกู้ที่เลือกไม่ใช่ของพนักงานคนนี้")


def _eq_or_null(value) -> str:
    return f"eq.{value}" if value not in (None, "") else "is.null"


def update_document(doc_id: str, data: dict) -> dict:
    """บันทึกร่าง. The form says which kind / employee it was drawn for (doc_type, employee_id): a form of the kind before a change of kind
    (another tab, a save sent before the change) is refused instead of being cleaned as the new kind (that would wipe what moved there)."""
    _require()
    doc = _get(doc_id)
    if doc["status"] != "draft":
        raise InvalidDocument("ออกเอกสารแล้วแก้ไม่ได้ — ยกเลิกแล้วสร้างฉบับใหม่")
    if ("doc_type" in data and data.get("doc_type") != doc["doc_type"]) or ("employee_id" in data and (data.get("employee_id") or None) != (doc.get("employee_id") or None)):
        raise InvalidDocument(CHANGED_ELSEWHERE)
    values = clean_document(data, existing=doc)
    if values.get("loan_id") and doc.get("employee_id"):
        _check_loan(values["loan_id"], doc["employee_id"])
    if values:
        # only onto the draft it was cleaned for: a change of kind or an issue landing between the read and this write -> nothing is written
        match = {"id": f"eq.{doc['id']}", "status": "eq.draft", "doc_type": f"eq.{doc['doc_type']}", "employee_id": _eq_or_null(doc.get("employee_id"))}
        if not supabase.update("employee_documents", match, values):
            if _get(doc["id"])["status"] != "draft":
                raise InvalidDocument("ออกเอกสารแล้วแก้ไม่ได้ — ยกเลิกแล้วสร้างฉบับใหม่")
            raise InvalidDocument(CHANGED_ELSEWHERE)
    return get_document(doc["id"])


def change_kind(doc_id: str, data: dict) -> dict:
    """เปลี่ยนประเภทเอกสาร of a DRAFT: {doc_type, employee_id (a warning / memo)}. The same checks as a new paper of that kind; the paper keeps its
    id, date and what was typed (switch_values). An issued paper refuses: its number is in its kind's run (cancel it and make a new one)."""
    _require()
    doc = _get(doc_id)
    if doc["status"] != "draft" or doc.get("doc_seq") or doc.get("doc_number"):
        raise InvalidDocument(KIND_FROZEN)
    new_type = _text(data.get("doc_type"), 20)
    if new_type not in TYPES:
        raise InvalidDocument("เลือกประเภทเอกสาร")
    _require_company(new_type)
    emp = None
    if new_type in EMPLOYEE_TYPES:
        try:
            emp = employees._get(str(uuid.UUID(str(data.get("employee_id")))))
        except ValueError:
            raise InvalidDocument("เลือกพนักงานด้วย")
        if emp.get("status") == "resigned":
            raise InvalidDocument("คนนี้ลาออกแล้ว — ออกเอกสารใหม่ไม่ได้")
    if new_type == doc["doc_type"] and (emp or {}).get("id") == doc.get("employee_id"):
        return get_document(doc["id"])                          # nothing to change
    values = switch_values(doc, new_type, emp["id"] if emp else None)
    values["branch"] = emp["branch"] if emp else doc["branch"]  # a warning / memo: the employee's letterhead; a letter / announcement keeps its own
    if new_type == "warning" and values["warning_level"] is None:
        values["warning_level"] = next_level([d for d in _all_docs(emp["id"]) if d["id"] != doc["id"]])
    if values.get("loan_id"):
        try:
            _check_loan(values["loan_id"], emp["id"])
        except InvalidDocument:
            values["loan_id"] = None
    # one write, only while it is still the draft it was read as: issued meanwhile (another tab) or changed meanwhile -> nothing is written
    match = {"id": f"eq.{doc['id']}", "status": "eq.draft", "doc_seq": "is.null", "doc_type": f"eq.{doc['doc_type']}"}
    if doc.get("updated_at"):
        match["updated_at"] = f"eq.{doc['updated_at']}"
    if not supabase.update("employee_documents", match, values):
        now = _get(doc["id"])
        if now["status"] != "draft" or now.get("doc_seq"):
            raise InvalidDocument(KIND_FROZEN)
        raise InvalidDocument("เอกสารนี้ถูกแก้จากที่อื่นพร้อมกัน — เปิดใหม่แล้วลองอีกครั้ง")
    return get_document(doc["id"])


def set_print_options(doc_id: str, data: dict) -> dict:
    """Whether the owner's signature is printed on this paper: a print choice, so it may be changed after the paper is issued."""
    _require()
    doc = _get(doc_id)
    values: dict = {}
    if "with_signature" in data:
        values["with_signature"] = bool(data["with_signature"])
    if "show_witnesses" in data and doc["doc_type"] == "warning" and doc["status"] != "cancelled":
        values["content"] = {**(doc.get("content") or {}), "show_witnesses": bool(data["show_witnesses"])}
    if values:
        supabase.update("employee_documents", {"id": f"eq.{doc['id']}"}, values)
    return get_document(doc["id"])


def issue_document(doc_id: str) -> dict:
    """ออกเอกสาร: the number is given and the paper frozen."""
    _require()
    doc = _get(doc_id)
    if doc["status"] != "draft":
        raise InvalidDocument("ออกเอกสารไปแล้ว")
    content = doc.get("content") or {}
    if doc["doc_type"] == "warning" and not content.get("offence"):
        raise InvalidDocument("ใส่ความผิดที่กระทำก่อนออกเอกสาร")
    if doc["doc_type"] == "warning" and not content.get("punishment"):
        raise InvalidDocument("ใส่การลงโทษก่อนออกเอกสาร (เช่น ตักเตือนเป็นลายลักษณ์อักษร หรือ หักเงิน 500 บาท)")
    if doc["doc_type"] == "memo" and not content.get("body"):
        raise InvalidDocument("ใส่เนื้อหาของบันทึกข้อความก่อนออกเอกสาร")
    if doc["doc_type"] in COMPANY_TYPES:
        _require_company(doc["doc_type"])
        if not (doc.get("subject") or "").strip():
            raise InvalidDocument("ใส่เรื่องก่อนออกเอกสาร")
        if doc["doc_type"] == "letter" and not content.get("to"):
            raise InvalidDocument("ใส่ เรียน (ถึงใคร) ก่อนออกเอกสาร")
        if not content.get("body"):
            raise InvalidDocument(f"ใส่เนื้อหาของ{TYPES[doc['doc_type']]}ก่อนออกเอกสาร")
    emp = None if doc["doc_type"] in COMPANY_TYPES else employees._get(doc["employee_id"])
    loan = None
    if doc.get("loan_id") and emp:
        rows = supabase.select("employee_loans", {"select": "*", "id": f"eq.{doc['loan_id']}", "limit": "1"})
        loan = rows[0] if rows else None
    year = date.fromisoformat(str(doc["doc_date"])[:10]).year + 543
    # only while it is still the draft the number and the snapshot were worked out from: two clicks on ออกเอกสาร (two tabs, a retried request)
    # must not number the same paper twice, and a change of kind / employee / letterhead / date meanwhile (another tab) must not get the
    # number of the run it was read in (a duplicate SB001 on a letter) or someone else's snapshot
    match = {"id": f"eq.{doc['id']}", "status": "eq.draft", "doc_seq": "is.null", "doc_type": f"eq.{doc['doc_type']}", "branch": f"eq.{doc['branch']}",
             "doc_date": f"eq.{str(doc['doc_date'])[:10]}", "employee_id": _eq_or_null(doc.get("employee_id")), "loan_id": _eq_or_null(doc.get("loan_id"))}
    for attempt in range(3):
        params = {"select": "doc_seq", **run_filter(doc["doc_type"], doc["branch"], year), "order": "id.asc"}
        taken = [d["doc_seq"] for d in supabase.select_all("employee_documents", params) if d.get("doc_seq")]
        seq = next_seq(taken)
        try:
            done = supabase.update("employee_documents", match,
                                   {"status": "issued", "doc_year": year, "doc_seq": seq, "doc_number": number_of(doc["doc_type"], doc["branch"], year, seq),
                                    "snapshot": _snapshot(doc, emp, loan), "issued_at": datetime.now(employees.BANGKOK).isoformat()})
        except supabase.SupabaseError:                          # two issued at the same moment: the number was taken, try the next
            if attempt == 2:
                raise
            continue
        if not done:
            if _get(doc["id"])["status"] != "draft":
                raise InvalidDocument("ออกเอกสารไปแล้ว")
            raise InvalidDocument("เอกสารนี้ถูกแก้จากที่อื่นระหว่างออกเลขที่ (ประเภท / พนักงาน / หัวกระดาษ / วันที่) — ยังไม่ได้ออก เปิดใหม่ ตรวจแล้วกดออกเอกสารอีกครั้ง")
        break
    return get_document(doc["id"])


def acknowledge(doc_id: str, data: dict) -> dict:
    """The employee signed (kind 'signed') or would not (kind 'refused', with the witnesses' names); 'issued' puts it back to waiting."""
    _require()
    doc = _get(doc_id)
    if doc["doc_type"] in COMPANY_TYPES:
        raise InvalidDocument("หนังสือออก / ประกาศ ไม่มีการเซ็นรับทราบของพนักงาน")
    if doc["status"] in ("draft", "cancelled"):
        raise InvalidDocument("ต้องออกเอกสารก่อน (หรือเอกสารถูกยกเลิกแล้ว)")
    kind = _text(data.get("kind"), 10)
    if kind not in ("signed", "refused", "issued"):
        raise InvalidDocument("เลือกผลการรับทราบ")
    today = employees.today_th()
    when = None
    if kind != "issued":
        try:
            when = date.fromisoformat(str(data.get("date") or today.isoformat())[:10])
        except ValueError:
            raise InvalidDocument("วันที่ไม่ถูกต้อง")
        if when > today or when < date.fromisoformat(str(doc["doc_date"])[:10]):
            raise InvalidDocument("วันที่ต้องไม่ก่อนวันที่ในเอกสาร และไม่เป็นวันในอนาคต")
    witnesses = _text(data.get("witnesses"), 200) if kind == "refused" else None
    if kind == "refused" and not witnesses:
        raise InvalidDocument("ใส่ชื่อพยานที่รับรู้การปฏิเสธลงนาม")
    supabase.update("employee_documents", {"id": f"eq.{doc['id']}"}, {"status": kind, "acknowledged_date": when.isoformat() if when else None, "witnesses": witnesses})
    return get_document(doc["id"])


def cancel_document(doc_id: str, data: dict) -> dict:
    _require()
    doc = _get(doc_id)
    if doc["status"] in ("draft", "cancelled"):
        raise InvalidDocument("ร่างให้ลบแทน / ยกเลิกไปแล้ว")
    note = _text(data.get("note"), 300)
    supabase.update("employee_documents", {"id": f"eq.{doc['id']}"}, {"status": "cancelled", "notes": " · ".join(x for x in (doc.get("notes"), f"ยกเลิก: {note}" if note else "ยกเลิก") if x)[:500]})
    return get_document(doc["id"])


def delete_document(doc_id: str) -> None:
    """Only a draft (nothing numbered): an issued paper is cancelled, never removed."""
    _require()
    doc = _get(doc_id)
    if doc["status"] != "draft":
        raise InvalidDocument("ลบได้เฉพาะร่าง — ที่ออกแล้วให้ยกเลิก (เก็บไว้ในประวัติ)")
    supabase.delete("employee_documents", {"id": f"eq.{doc['id']}"})


def duplicate_document(doc_id: str) -> dict:
    """A new draft with the same content (to correct a cancelled paper, or write the next warning)."""
    _require()
    doc = _get(doc_id)
    if doc["doc_type"] in COMPANY_TYPES:
        _require_company(doc["doc_type"])
        row = supabase.insert("employee_documents", [{"doc_type": doc["doc_type"], "employee_id": None, "branch": doc["branch"], "doc_date": employees.today_th().isoformat(),
                                                       "subject": doc.get("subject"), "content": doc.get("content") or {}, "recipient": doc.get("recipient"),
                                                       "loan_id": None, "with_signature": doc.get("with_signature", True)}])[0]
        return get_document(row["id"])
    emp = employees._get(doc["employee_id"])
    if emp.get("status") == "resigned":
        raise InvalidDocument("คนนี้ลาออกแล้ว")
    row = supabase.insert("employee_documents", [{"doc_type": doc["doc_type"], "employee_id": doc["employee_id"], "branch": emp["branch"], "doc_date": employees.today_th().isoformat(),
                                                   "subject": doc.get("subject"), "warning_level": doc.get("warning_level"), "content": doc.get("content") or {},
                                                   "loan_id": doc.get("loan_id"), "with_signature": doc.get("with_signature", True)}])[0]
    return get_document(row["id"])
