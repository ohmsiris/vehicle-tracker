"""
ร่างเอกสารด้วย AI -- the owner types a short note ("ขึ้นค่าแรง ธนวัฒน์ 357 -> 400 ตั้งแต่ 26/12 ทำงานดี ผ่านทดลองงาน") on a บันทึกข้อความ /
หนังสือออก / ประกาศ, and Claude writes เรื่อง + the body in his style (owner, 2 Dec 2026). The answer only goes back into the form to be
read and edited: nothing is saved here and nothing is issued.

Claude's Thai is weak on its own (owner), so the prompt is built from examples: the owner's three real memos and the five style examples he
approved (app/doc_examples.py), plus the facts the app knows -- the employee (name with prefix, code, branch, position, the daily rate in
force today), the kind of paper, today's date in Thai with the Buddhist year, and the letterhead. The answer is strict JSON
{kind, employee_code, subject, to, attachments, body, assumptions} (to / attachments for a letter only), asked for with a JSON schema.

Context (owner, 2 Dec 2026: "ปรับเงินเดือนให้ เสาวคนธ์เป็น 450 บาท" typed on a หนังสือออก came back as a letter TO her, full of "…" --
"i thought you were supposed to understand the context no?"): whatever paper the note was typed on, the people it names are found among the
employees (full name, first name, nickname or code, prefixes and spaces ignored; recently left ones too), and each comes with the facts -- code,
branch, position, the daily rate in force today, start date. Claude chooses the right kind of paper itself (a pay change about one employee is a
memo to คุณเสาวลักษณ์, never a letter to the employee) and says so in the answer ({kind, employee_code}); the page then offers to make that paper
instead. No "…" blanks: what the note does not say gets a stated default (the effective date = the start of the next pay period, 26th - 25th;
"เงินเดือน 450" for a daily-paid worker = 450.00 บาท/วัน; neutral reasons) and every such guess is listed in `assumptions` for the owner to check.

The same client, model and server-side fallback as the bill readers (app/extraction.py). Opus 5.5 always thinks: no budget_tokens, no
assistant prefill; max_tokens is kept modest (the thinking counts in it).
"""
import json
import logging
import re
from datetime import date, timedelta
from typing import Optional

from app import doc_examples, documents, employees, supabase
from app.config import settings

logger = logging.getLogger("vehicle_tracker.doc_ai")

MAX_OUTPUT_TOKENS = 8000
EFFORT = "medium"
MAX_SUMMARY = 1000
AI_KINDS = ("memo", "letter", "announcement")           # the papers whose form has the AI box
ANSWER_KINDS = ("memo", "warning", "letter", "announcement")    # what the answer may say the paper should be
EMPLOYEE_KINDS = ("memo", "warning")
LEFT_DAYS = 180                                                  # people who left within this many days can still be named
MAX_MENTIONS, MAX_CANDIDATES = 6, 6
MAX_ASSUMPTIONS = 8
PLACEHOLDER = re.compile(r"…|\.\.\.|(?<![A-Za-z])XX+(?![A-Za-z])|_{3,}|\(\s*ระบุ\s*\)|\[\s*\]")
BAD_ANSWER = "AI ตอบกลับมาในรูปแบบที่อ่านไม่ได้ — กดให้ร่างอีกครั้ง"

ANSWER_SCHEMA = {
    "type": "object",
    "properties": {
        "kind": {"type": "string", "enum": list(ANSWER_KINDS), "description": "the kind of paper this note should be, whatever paper it was typed on"},
        "employee_code": {"type": "string", "description": "the code of the employee the paper is about, from the facts; empty when not about one employee"},
        "subject": {"type": "string", "description": "เรื่อง: one line, no leading 'เรื่อง'"},
        "to": {"type": "string", "description": "เรียน (a letter only, else empty): who it is addressed to, no leading 'เรียน'"},
        "attachments": {"type": "string", "description": "สิ่งที่ส่งมาด้วย (a letter only, else empty)"},
        "body": {"type": "string", "description": "the body, plain text lines; a blank line between paragraphs and before a heading"},
        "assumptions": {"type": "array", "items": {"type": "string"}, "description": "short Thai lines: everything assumed that the note did not say"},
    },
    "required": ["kind", "employee_code", "subject", "to", "attachments", "body", "assumptions"],
    "additionalProperties": False,
}

PROMPT = """You draft formal Thai business papers for บริษัท สระบุรีวารีเทพ จำกัด, an ice factory in Saraburi with two branches (สาขาสระบุรี and
สาขาแก่งคอย). The owner gives a short note; you understand what he wants done, choose the right kind of paper, and write เรื่อง (the subject)
and the body of the paper, in HIS style, copying the wording, structure and phrases of the examples below as closely as the facts allow. Thai is
written the way these examples write it -- do not invent your own phrasing when an example already has one for the same purpose.

Choose the kind from what the note is about, NOT from the paper the owner happened to start on (the facts say which one that is):
- memo (บันทึกข้อความ): anything about one employee -- a raise or any pay change, a change of position, a deduction, a loan, a transfer --
  is an internal memo to คุณเสาวลักษณ์ เทพพิทักษ์ (HR / payroll) about that employee. Never a letter addressed to the employee. Structure like
  the examples: an opening paragraph ("บริษัท สระบุรีวารีเทพ จำกัด (สาขาสระบุรี) ขอเสนอพิจารณา" with the employee's own branch, or "ตามที่"),
  the heading รายชื่อพนักงาน with a numbered line for the person (name with prefix and code in brackets, the old and new rate "จากอัตรา
  357.00 บาท/วัน เป็น 400.00 บาท/วัน"), the heading เหตุผลประกอบการพิจารณา with numbered reasons, then the sentence
  "ทั้งนี้ ขอให้มีผลการปรับอัตราค่าจ้างตั้งแต่วันที่" + the effective date in full Thai + "เป็นต้นไป" (the note's date, else the next pay period
  start the facts give -- never a date copied from these instructions or the examples) -- or for a request "จึงเรียนมาเพื่อโปรดพิจารณา" / "จึงเรียนมาเพื่อโปรดพิจารณาอนุมัติ" /
  "จึงเรียนมาเพื่อโปรดทราบและดำเนินการ". to and attachments are "".
- warning (หนังสือเตือน): misconduct of one employee. The warning form writes the paper itself: subject "", to "", attachments "", and body =
  only the offence (ความผิดที่กระทำ) in one or two plain lines, e.g. "หยุดงานโดยไม่แจ้งล่วงหน้า" with the date of the offence when the
  note gives it.
- letter (หนังสือออก): to someone outside the company -- a customer, a government office, a supplier. to = whom it is addressed to (a title or
  position, e.g. "ผู้จัดการร้านตัวอย่างการค้า", "ผู้อำนวยการสำนักงานประกันสังคมจังหวัดสระบุรี"), attachments = สิ่งที่ส่งมาด้วย if something is
  enclosed, else "". The body ends with "จึงเรียนมาเพื่อโปรดทราบ" / "จึงเรียนมาเพื่อโปรดพิจารณา" / "จึงเรียนมาเพื่อโปรดทราบ และดำเนินการต่อไป".
- announcement (ประกาศ): to all employees. No เรียน (to = "", attachments = ""). The body does NOT end with "จึงประกาศมาเพื่อทราบโดยทั่วกัน"
  or "ประกาศ ณ วันที่": the paper adds both itself.
kind = the kind you chose. employee_code = the code of the employee the paper is about, exactly as the facts give it ("" when the paper is
not about one employee, or when no employee in the facts fits).

The people in the note: the facts list every employee the note names, found by name, nickname or code, each with code, branch, position, the
daily rate in force today and the start date. Use them: the name with its prefix and the code exactly as given, the old rate = the current
daily rate, the employee's own branch in the opening paragraph. When one name has several candidates, choose the one the note fits and say
in assumptions which one and why; if nothing in the note tells them apart, choose none (employee_code "") and say in assumptions that the
owner must pick. When the facts say nobody was found and the paper has no employee of its own, say so in assumptions. In every case
never make up a code, a position or a rate. When you set employee_code "", the paper names no employee.

Rules:
- Formal business Thai. The company calls itself บริษัทฯ after the first full name. Employees by prefix + name (นายธนวัฒน์ บุตรดี) and
  their code in brackets where the examples put it.
- Money as in the examples: daily rates with two decimals "357.00 บาท/วัน", other amounts "4,500 บาท". Dates in full Thai with the Buddhist
  year: "5 มกราคม 2570" (a note's "26/12" is the coming 26 December unless it is clearly another; "-> 400" means the new figure is 400).
- Plain text only: no markdown, no asterisks, no bullets other than "1." / "2." and "-" at the start of a line. Put a blank line between
  paragraphs and before each heading (รายชื่อพนักงาน, เหตุผลประกอบการพิจารณา). Do not indent; do not repeat เรื่อง or เรียน in the body;
  no greeting and no signature (the paper prints ขอแสดงความนับถือ and the signer).
- NO PLACEHOLDERS. Never write "…", "...", "XX", "___", "(ระบุ)", "[ ]" or any blank to fill in, anywhere in subject, to or body: every
  sentence is complete and ready to sign. (The "XX" in two examples stand for real figures; they are never to be copied.)
- What the note does not say gets the sensible default, and every default you use is listed in assumptions:
  - the effective date: the start of the next pay period, given in the facts (pay periods run from the 26th to the 25th), unless the note
    gives a date;
  - pay: the company pays every employee a DAILY rate. "เงินเดือน" / "ค่าแรง" / "ค่าจ้าง" with a daily-sized figure (under 1,000) means the
    daily rate: "เงินเดือน 450 บาท" = 450.00 บาท/วัน -- say in assumptions that it was read as the daily rate;
  - the old rate, the position and the branch: from the facts;
  - reasons: when the note gives none, write one or two short neutral reasons in the examples' phrasing (e.g. "ผลการปฏิบัติงานเป็นที่น่าพอใจ",
    "มีความรับผิดชอบต่องานที่ได้รับมอบหมาย") and say in assumptions that the reasons were assumed; when it gives the idea ("ทำงานดี",
    "ผ่านทดลองงาน"), phrase it like the examples' reasons.
- Never invent money figures, dates, names or prices that neither the note, the facts nor the defaults above support. If the paper needs
  one, leave that sentence out when the paper still reads complete, and ask for it in assumptions (e.g. "ไม่ทราบราคาใหม่ — เติมก่อนออกเอกสาร").
- assumptions: short Thai lines, one per item, at most 6: every default used, the reading of the note, the person chosen among several, a
  person not found, anything the owner must check or fill in. [] when nothing was assumed.
- subject: one line, the way the examples write เรื่อง (e.g. "ขอปรับขึ้นค่าแรงรายวัน นายธนวัฒน์ บุตรดี (SB-KK062)"), without the word เรื่อง.

Answer with the JSON object only, with the keys kind, employee_code, subject, to, attachments, body and assumptions (a list of strings).

THE OWNER'S REAL MEMOS:
{real}

STYLE EXAMPLES THE OWNER APPROVED:
{style}
"""


class DocAIError(documents.InvalidDocument):
    """Shown to the owner as it is (Thai)."""


def system_prompt() -> str:
    return (PROMPT.replace("{real}", "\n\n".join(doc_examples.render(x) for x in doc_examples.REAL_MEMOS))
            .replace("{style}", "\n\n".join(doc_examples.render(x) for x in doc_examples.STYLE_EXAMPLES)))


def _client():
    from app.extraction import _client_lazy
    return _client_lazy()


def rate_today(employee_id: str, today: date) -> Optional[float]:
    """The daily rate in force today (employee_rates, app/rates.py), or None (no table / no rate)."""
    return rates_today([employee_id], today).get(str(employee_id))


def rates_today(employee_ids: list, today: date) -> dict:
    """employee id -> the daily rate in force today, for several people in one call ({} without the table)."""
    from app import rates
    ids = sorted({str(i) for i in employee_ids if i})
    if not ids:
        return {}
    try:
        rows = supabase.select_all("employee_rates", {"select": "employee_id,daily_rate,effective_from", "employee_id": f"in.({','.join(ids)})",
                                                      "order": "effective_from.desc"})
    except supabase.SupabaseError:
        return {}
    by: dict = {}
    for r in rows:
        by.setdefault(str(r["employee_id"]), []).append(r)
    out = {}
    for eid, rs in by.items():
        r = rates.rate_on(rs, today)
        if r:
            out[eid] = float(r["daily_rate"])
    return out


def next_period_start(today: date) -> date:
    """The first day of the next pay period (periods run 26th - 25th, app/attendance.py): on 2 Dec 2026 -> 26 Dec 2026, on 26 Dec -> 26 Jan."""
    from app.attendance import month_range, pay_month_of
    return month_range(pay_month_of(today))[1] + timedelta(days=1)


# ------------------------------------------------------------------ who the note names
PREFIXES = ("นางสาว", "น.ส.", "นาง", "นาย", "คุณ", "พี่", "น้อง", "ด.ช.", "ด.ญ.", "เด็กชาย", "เด็กหญิง", "mr.", "mrs.", "ms.", "miss")
KIN_PREFIXES = ("พี่", "น้อง")
KIN = ("ชาย", "สาว", "ใหญ่", "เล็ก", "เขย", "สะใภ้")        # "พี่ชาย" / "น้องสาว" / "พี่ใหญ่" are family words, not พี่ + a name
SHORT = 5                       # a first name shorter than this (เม, รวม, ชาย, ใหญ่) and every nickname count only after a prefix (พี่ต้น, นายชาย)
# live first names / nicknames that are everyday words (review of the live list, 2 Dec 2026: "ความสะอาด", "จำนวนหนึ่งชุด", "มีความประสงค์",
# "ระเบียบวินัย"...): like a short name, they count only after a prefix (นายวินัย, คุณหนึ่ง) -- or by the full name or the code
COMMON = ("หนึ่ง", "สำเนา", "ประสงค์", "ชำนาญ", "สะอาด", "สอาด", "วินัย", "ตีห้า", "อำนาจ", "ปริญญา", "กระต่าย", "ตุ๊กตา", "ชมพู่", "องุ่น", "แตงโม",
          "มะเมีย", "มะเส็ง", "ดวงใจ", "ประดิษฐ์", "ยอดชาย", "สำเริง", "จำเริญ", "สำรวย", "สายัณห์", "สมบัติ", "สมควร", "ทองคำ", "บุญมี", "ประเสริฐ",
          "สมหวัง", "สุขใจ", "มั่นคง", "ปลอดภัย", "ราคา", "สินค้า")
_COMMON = None
# a name standing on its own: after the start, a space / punctuation or one of these words ("ให้เสาวคนธ์"), and before the end, a space /
# punctuation / a figure or one of the _FOLLOW words ("เสาวคนธ์เป็น 450"). "." is part of a word: "เม.ย." is April, not เม.
_LEAD = ("ให้", "ของ", "กับ", "แก่", "และ", "ถึง", "เตือน", "ค่าแรง", "ค่าจ้าง", "เงินเดือน", "ชื่อ", "ย้าย", "หัก", "จ่าย", "ปรับ", "ขึ้น")
_FOLLOW = ("เป็น", "ได้", "ให้", "จาก", "ที่", "กับ", "และ", "ขึ้น", "ลด", "ค่า", "เงิน", "ตำแหน่ง", "ทำ", "มา", "ไป", "ซึ่ง", "ว่า", "ด้วย", "รหัส",
           "สาขา", "ลา", "หัก", "ย้าย", "ขาด", "หยุด", "เข้า", "ออก", "ผ่าน", "ครับ", "ค่ะ", "นะ")
# a code: letters and the number written together or joined by "-" (SB-FR009, FR009, fr9, sb-fr-9); "KK 2 คน" is two people of แก่งคอย
_CODE = re.compile(r"(?<![A-Za-z0-9])([A-Za-z]{2,6}(?:-[A-Za-z]{2,4})?)(?:\s*-\s*)?(\d{1,4})(?![0-9])")
_LETTER = "฀-๿A-Za-z"                        # what a name is glued to when it is part of a longer word (Thai, Latin, the "." of an abbreviation)
_EDGE = f"[^{_LETTER}.]"


def _norm(text) -> str:
    """Lower case, no spaces / zero-width marks, sara am written as one character -- the form names are compared in."""
    t = str(text or "").lower().replace("ํา", "ำ")
    return re.sub(r"[\s​‌‍]+", "", t)


def _code_key(code) -> Optional[tuple]:
    m = re.fullmatch(r"([a-z]+)(\d+)", re.sub(r"[^a-z0-9]", "", str(code or "").lower()))
    return (m.group(1), int(m.group(2))) if m else None


def _code_fits(said_key: Optional[tuple], emp_key: Optional[tuple]) -> bool:
    """FR009 / fr9 / SB-FR009 -> SB-FR009: the same number, and the letters are the code's or its end."""
    return bool(said_key and emp_key and emp_key[1] == said_key[1] and (emp_key[0] == said_key[0] or emp_key[0].endswith(said_key[0])))


def _names(emp: dict) -> list:
    """(how, normalized name, the name as written) an employee can be called by: the full name, the first name, the nickname."""
    full = re.sub(r"\([^)]*\)", " ", str(emp.get("full_name") or ""))
    full = employees.split_prefix(full)[1] if full.strip() else ""
    parts = full.split()
    out = []
    if len(parts) > 1:
        out.append(("full name", _norm(full), " ".join(parts)))
    if parts:
        out.append(("first name", _norm(parts[0]), parts[0]))
    for nick in re.split(r"[,/]", str(emp.get("nickname") or "")):
        if _norm(nick):
            out.append(("nickname", _norm(nick), nick.strip()))
    return [x for x in out if len(x[1]) >= 2]


def _weak(how: str, key: str) -> bool:
    """A nickname, a short first name or one that is an everyday word: it must follow a prefix to count."""
    global _COMMON
    if _COMMON is None:
        _COMMON = {_norm(w) for w in COMMON}
    return how == "nickname" or len(key) < SHORT or key in _COMMON


def _after_prefix(note: str, name: str) -> bool:
    """พี่ต้น, นายวินัย, คุณ ดี -- the prefix right before the name, and the name ending there ("คุณสมบัติ" is not คุณ + สม)."""
    pres = [p for p in PREFIXES if not (name in KIN and p in KIN_PREFIXES)]
    pre = "|".join(re.escape(p) for p in pres)
    fol = "|".join(re.escape(w) for w in _FOLLOW)
    return bool(re.search(rf"(?:{pre})\s*{re.escape(name)}(?=$|{_EDGE}|{fol})", note.lower()))


def _stands_alone(note: str, name: str) -> bool:
    """The name as a word of its own: start / space / punctuation / a lead word before it, end / space / punctuation / a figure / a common next
    word after it. "ความสะอาด", "ระเบียบวินัย", "หลอดใหญ่", "เม.ย." are not names."""
    lead = "|".join(re.escape(w) for w in _LEAD)
    fol = "|".join(re.escape(w) for w in _FOLLOW)
    return bool(re.search(rf"(?:^|{_EDGE}|{lead}){re.escape(name)}(?=$|{_EDGE}|{fol})", note.lower()))


def _spans(flat: str, key: str) -> list:
    out, i = [], flat.find(key)
    while i >= 0:
        out.append((i, i + len(key)))
        i = flat.find(key, i + 1)
    return out


def match_people(note: str, people: list) -> list:
    """The employees a note names. Pure. -> [{said, how, candidates: [employee rows]}], one entry per thing said; several candidates when a
    name is shared (the answer must say which). Codes: SB-FR009 / FR009 / fr9. Names: full name, first name or nickname, spaces and
    prefixes (นาย / นาง / นางสาว / คุณ / พี่ / น้อง) ignored; a name inside a longer name that was also matched does not count on its own."""
    note = re.sub(r"\s+", " ", str(note or "")).replace("ํา", "ำ")
    flat = _norm(note)
    found: dict = {}                                        # (how, key) -> {said, how, spans, candidates}
    by_code = [(e, _code_key(e.get("code"))) for e in people]
    for m in _CODE.finditer(note):
        said_key = (re.sub(r"[^a-z]", "", m.group(1).lower()), int(m.group(2)))
        hits = [e for e, k in by_code if _code_fits(said_key, k)]
        if hits:
            said = m.group(0).strip()
            found[("code", said.lower())] = {"said": said, "how": "code", "spans": [], "candidates": hits}
    for e in people:
        for how, key, written in _names(e):
            spans = _spans(flat, key)
            if not spans:
                continue
            if how != "full name" and not (_after_prefix(note, key) or (not _weak(how, key) and _stands_alone(note, key))):
                continue
            entry = found.setdefault(("full" if how == "full name" else "name", key), {"said": written, "how": how, "key": key, "spans": spans, "candidates": []})
            if all(c is not e for c in entry["candidates"]):
                entry["candidates"].append(e)
            if how == "first name" and entry["how"] == "nickname":
                entry["how"] = "first name"
    names = [v for k, v in found.items() if k[0] != "code"]
    # "เสาวคนธ์" inside "เสาวคนธ์ วังกิ่ง", "สม" inside "สมชาย": the shorter one is not a separate person
    keep = [v for v in names if not any(o is not v and len(o["key"]) > len(v["key"]) and
                                         all(any(a >= oa and b <= ob for oa, ob in o["spans"]) for a, b in v["spans"]) for o in names)]
    merged: list = []
    for v in [v for k, v in found.items() if k[0] == "code"] + keep:          # the same person by his code and by his name: once
        ids = sorted(str(c.get("id")) for c in v["candidates"])
        if any(sorted(str(c.get("id")) for c in w["candidates"]) == ids for w in merged):
            continue
        merged.append(v)

    def order(e):
        return (e.get("status") == "resigned", str(e.get("code") or ""))
    return [{"said": v["said"], "how": v["how"], "candidates": sorted(v["candidates"], key=order)[:MAX_CANDIDATES]} for v in merged[:MAX_MENTIONS]]


def load_people(today: date) -> list:
    """Everyone still working, and those who left in the last LEFT_DAYS days. Only the columns the facts use."""
    try:
        rows = employees._all()
    except supabase.SupabaseError:
        return []
    cut = (today - timedelta(days=LEFT_DAYS)).isoformat()
    cols = ("id", "code", "prefix", "full_name", "nickname", "branch", "position", "status", "start_date", "end_date", "pay_group", "probation_end")
    return [{k: r.get(k) for k in cols} for r in rows if r.get("status") != "resigned" or str(r.get("end_date") or "") >= cut]


def person_line(emp: dict, rate: Optional[float], today: date) -> str:
    """One employee as the facts show them. Pure."""
    bits = [f"{employees.display_name(emp.get('prefix'), emp.get('full_name') or '')} ({emp.get('code') or 'no code'})",
            f"branch สาขา{emp.get('branch') or ''}", f"position {emp.get('position') or '(not recorded)'}",
            f"current daily rate {f'{rate:,.2f} บาท/วัน' if rate is not None else '(not recorded)'}"]
    if emp.get("nickname"):
        bits.append(f"nickname {emp['nickname']}")
    if emp.get("start_date"):
        bits.append(f"started {documents.thai_date(str(emp['start_date'])[:10])}")
    if emp.get("probation_end") and str(emp["probation_end"])[:10] >= today.isoformat():
        bits.append(f"on probation until {documents.thai_date(str(emp['probation_end'])[:10])}")
    if (emp.get("pay_group") or "company") != "company":
        bits.append(f"pay group {emp['pay_group']}")
    if emp.get("status") == "resigned":
        bits.append("LEFT the company" + (f" on {documents.thai_date(str(emp['end_date'])[:10])}" if emp.get("end_date") else ""))
    return ", ".join(bits)


def facts_text(kind: str, today: date, branch: str, emp: Optional[dict] = None, rate: Optional[float] = None,
               mentions: Optional[list] = None, rates: Optional[dict] = None) -> str:
    """The facts block of the request. Pure. `emp` is the employee of the paper the owner is on (a memo's), `mentions` who the note names."""
    head = documents.LETTERHEADS.get(branch) or documents.LETTERHEADS["สระบุรี"]
    rates = rates or {}
    lines = [f"paper the owner started on: {kind} ({documents.TYPES.get(kind, '')}) -- choose the right kind yourself",
             f"today: {documents.thai_date(today.isoformat())}",
             f"next pay period starts (the default effective date): {documents.thai_date(next_period_start(today).isoformat())}"
             " (pay periods run from the 26th to the 25th)",
             f"letterhead of this paper: {head['name']}", f"a memo is addressed to (เรียน, printed by the memo): {documents.MEMO_TO}"]
    if emp:
        lines.append(f"employee of this paper: {person_line(emp, rate if rate is not None else rates.get(str(emp.get('id'))), today)}")
    if mentions is not None:
        if not mentions and emp:
            lines.append("employees the note names: nobody else by name, nickname or code -- the paper is about its own employee above")
        elif not mentions:
            lines.append("employees the note names: none found among the employees by name, nickname or code")
        else:
            lines.append("employees the note names:")
            for m in mentions:
                c = m["candidates"]
                lines.append(f'- "{m["said"]}" ({m["how"]}): ' + ("1 match" if len(c) == 1 else f"{len(c)} candidates -- say in assumptions which one"))
                lines += [f"  {person_line(e, rates.get(str(e.get('id'))), today)}" for e in c]
    return "\n".join(lines)


def _who(e: dict) -> dict:
    return {"id": e["id"], "code": e.get("code") or "", "display_name": employees.display_name(e.get("prefix"), e.get("full_name") or ""),
            "branch": e.get("branch") or "", "left": e.get("status") == "resigned"}


def parse_answer(text: str, kind: str, people: Optional[list] = None, own: Optional[dict] = None) -> dict:
    """The model's text -> {kind, employee_code, employee, employee_unsure, subject, to, attachments, body, assumptions}, cleaned. `kind` is the
    paper the owner is on (used when the answer names no valid kind); `people` the employees the note names, `own` the paper's own employee
    (a memo's): employee_code must be one of theirs (FR009 / fr9 read as SB-FR009). When the answer gives no code, the person is the one whose
    code the paper itself writes, else the paper's own employee when the note names nobody else -- never a guess among the people named (the
    AI's "" may be deliberate: several candidates, or nobody fits). employee_unsure: the paper should be about one employee, but which is not
    settled. Raises DocAIError (Thai) when it is not that JSON."""
    raw = str(text or "").strip()
    raw = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw)
    try:
        out = json.loads(raw)
    except ValueError:
        m = re.search(r"\{.*\}", raw, re.S)
        try:
            out = json.loads(m.group(0)) if m else None
        except ValueError:
            out = None
    if not isinstance(out, dict) or not isinstance(out.get("subject"), str) or not isinstance(out.get("body"), str) or not out.get("body").strip():
        raise DocAIError(BAD_ANSWER)
    clean = lambda v, n: str(v or "").replace("\r", "").strip()[:n]                     # noqa: E731
    subject = re.sub(r"^เรื่อง\s*:?\s*", "", clean(out.get("subject"), 200))
    body = re.sub(r"\n{3,}", "\n\n", "\n".join(ln.rstrip() for ln in clean(out.get("body"), 6000).split("\n")))
    body = body.replace("**", "")
    got = str(out.get("kind") or "").strip()
    answer_kind = got if got in ANSWER_KINDS else kind
    raw_notes = out.get("assumptions")
    if isinstance(raw_notes, str):
        raw_notes = raw_notes.split("\n")
    notes = [re.sub(r"^\s*(?:[-•*]|\d+[.)])\s*", "", clean(n, 300)) for n in (raw_notes if isinstance(raw_notes, list) else [])
             if isinstance(n, (str, int, float)) and not isinstance(n, bool)]
    notes = [n for n in notes if n][:MAX_ASSUMPTIONS]
    code = clean(out.get("employee_code"), 20).upper()
    pool = {str(e.get("id")): e for e in list(people or []) + ([own] if own else [])}
    who = None
    if answer_kind in EMPLOYEE_KINDS:
        if code:
            who = next((e for e in pool.values() if str(e.get("code") or "").upper() == code), None)
            if who is None:
                loose = [e for e in pool.values() if _code_fits(_code_key(code), _code_key(e.get("code")))]
                who = loose[0] if len(loose) == 1 else None
            if who is None:
                notes.append(f"AI ระบุรหัสพนักงาน {code} ซึ่งไม่ตรงกับคนที่พบในสรุป — ตรวจชื่อพนักงานอีกครั้ง")
        else:
            written = "\n".join((subject, body)).upper()
            coded = [e for e in pool.values() if e.get("code") and str(e["code"]).upper() in written]
            if len(coded) == 1:
                who = coded[0]
            elif not coded and own and answer_kind == kind and all(str(e.get("id")) == str(own.get("id")) for e in (people or [])):
                who = own
    letter = answer_kind == "letter"
    to = re.sub(r"^เรียน\s*:?\s*", "", clean(out.get("to"), 200)) if letter else ""
    if PLACEHOLDER.search("\n".join((subject, to, body))):
        notes.append("เนื้อหายังมีช่องว่างให้เติม (… / XX) — เติมให้ครบก่อนออกเอกสาร")
    return {"kind": answer_kind, "employee_code": (who.get("code") or "") if who else "", "employee": _who(who) if who else None,
            "employee_unsure": answer_kind in EMPLOYEE_KINDS and who is None, "subject": subject, "to": to, "attachments": clean(out.get("attachments"), 400) if letter else "", "body": body, "assumptions": notes}


def draft(data: dict) -> dict:
    """{doc_type, summary, employee_id?, branch?} -> {kind, employee_code, employee, employee_unsure, subject, to, attachments, body, assumptions}.
    Never saves anything."""
    kind = str(data.get("doc_type") or "")
    if kind not in AI_KINDS:
        raise DocAIError("AI ร่างได้เฉพาะ บันทึกข้อความ หนังสือออก และประกาศ")
    summary = re.sub(r"[ \t]+", " ", str(data.get("summary") or "")).strip()[:MAX_SUMMARY]
    if len(summary) < 4:
        raise DocAIError("พิมพ์สรุปสั้น ๆ ก่อน ว่าจะให้ AI เขียนเรื่องอะไร")
    if not settings.anthropic_api_key:
        raise DocAIError("ยังไม่ได้ตั้งค่า ANTHROPIC_API_KEY — ใช้ AI ร่างไม่ได้")
    today = employees.today_th()
    emp = employees._get(str(data["employee_id"])) if data.get("employee_id") else None
    mentions = match_people(summary, load_people(today))
    named = [e for m in mentions for e in m["candidates"]]
    rates = rates_today([e["id"] for e in named] + ([emp["id"]] if emp else []), today)
    branch = (emp or {}).get("branch") or str(data.get("branch") or "สระบุรี")
    user = (f"FACTS:\n{facts_text(kind, today, branch, emp, None, mentions, rates)}\n\nTHE OWNER'S NOTE:\n{summary}\n\n"
            "Choose the kind of paper and write it now, as the JSON object.")
    from app.extraction import FALLBACK, MODEL
    try:
        r = _client().beta.messages.create(
            model=MODEL, max_tokens=MAX_OUTPUT_TOKENS, **FALLBACK,
            system=[{"type": "text", "text": system_prompt(), "cache_control": {"type": "ephemeral"}}],
            messages=[{"role": "user", "content": [{"type": "text", "text": user}]}],
            output_config={"effort": EFFORT, "format": {"type": "json_schema", "schema": ANSWER_SCHEMA}})
    except Exception as exc:                               # noqa: BLE001 -- the SDK already retried; say so in Thai
        logger.warning("doc AI draft failed: %r", exc)
        raise DocAIError("เรียก AI ไม่สำเร็จ ลองอีกครั้ง") from exc
    if getattr(r, "stop_reason", None) == "refusal":
        raise DocAIError("AI ไม่ร่างเรื่องนี้ — เขียนเองหรือปรับสรุปแล้วลองใหม่")
    if getattr(r, "stop_reason", None) == "max_tokens":
        raise DocAIError("AI เขียนยาวเกินไปจนถูกตัด — ลองสรุปให้สั้นลง")
    text = next((b.text for b in (r.content or []) if getattr(b, "type", "") == "text"), "")
    return parse_answer(text, kind, named, emp)
