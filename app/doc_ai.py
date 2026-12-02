"""
ร่างเอกสารด้วย AI -- the owner types a short note ("ขึ้นค่าแรง ธนวัฒน์ 357 -> 400 ตั้งแต่ 26/12 ทำงานดี ผ่านทดลองงาน") on a บันทึกข้อความ /
หนังสือออก / ประกาศ, and Claude writes เรื่อง + the body in his style (owner, 2 Dec 2026). The answer only goes back into the form to be
read and edited: nothing is saved here and nothing is issued.

Claude's Thai is weak on its own (owner), so the prompt is built from examples: the owner's three real memos and the five style examples he
approved (app/doc_examples.py), plus the facts the app knows -- the employee (name with prefix, code, branch, position, the daily rate in
force today), the kind of paper, today's date in Thai with the Buddhist year, and the letterhead. The answer is strict JSON
{subject, to, attachments, body} (to / attachments for a letter only), asked for with a JSON schema.

The same client, model and server-side fallback as the bill readers (app/extraction.py). Opus 5.5 always thinks: no budget_tokens, no
assistant prefill; max_tokens is kept modest (the thinking counts in it).
"""
import json
import logging
import re
from datetime import date
from typing import Optional

from app import doc_examples, documents, employees, supabase
from app.config import settings

logger = logging.getLogger("vehicle_tracker.doc_ai")

MAX_OUTPUT_TOKENS = 8000
EFFORT = "medium"
MAX_SUMMARY = 1000
AI_KINDS = ("memo", "letter", "announcement")
BAD_ANSWER = "AI ตอบกลับมาในรูปแบบที่อ่านไม่ได้ — กดให้ร่างอีกครั้ง"

ANSWER_SCHEMA = {
    "type": "object",
    "properties": {
        "subject": {"type": "string", "description": "เรื่อง: one line, no leading 'เรื่อง'"},
        "to": {"type": "string", "description": "เรียน (a letter only, else empty): who it is addressed to, no leading 'เรียน'"},
        "attachments": {"type": "string", "description": "สิ่งที่ส่งมาด้วย (a letter only, else empty)"},
        "body": {"type": "string", "description": "the body, plain text lines; a blank line between paragraphs and before a heading"},
    },
    "required": ["subject", "to", "attachments", "body"],
    "additionalProperties": False,
}

PROMPT = """You draft formal Thai business papers for บริษัท สระบุรีวารีเทพ จำกัด, an ice factory in Saraburi with two branches (สาขาสระบุรี and
สาขาแก่งคอย). The owner gives a short note; you write เรื่อง (the subject) and the body of the paper, in HIS style, copying the wording,
structure and phrases of the examples below as closely as the facts allow. Thai is written the way these examples write it -- do not invent
your own phrasing when an example already has one for the same purpose.

Kinds of paper:
- memo (บันทึกข้อความ): an internal memo to คุณเสาวลักษณ์ เทพพิทักษ์ (HR / payroll) about one employee: a raise, a change of position,
  a deduction, a loan. Structure like the examples: an opening paragraph ("บริษัท สระบุรีวารีเทพ จำกัด (สาขา...) ขอเสนอพิจารณา..." or
  "ตามที่ ..."), the heading รายชื่อพนักงาน with a numbered line for the person (name with prefix and code in brackets, the old and new
  rate "จากอัตรา 357.00 บาท/วัน เป็น 400.00 บาท/วัน"), the heading เหตุผลประกอบการพิจารณา with numbered reasons, then "ทั้งนี้ ขอให้มีผล...
  ตั้งแต่วันที่ ... เป็นต้นไป" -- or for a request "จึงเรียนมาเพื่อโปรดพิจารณา" / "จึงเรียนมาเพื่อโปรดพิจารณาอนุมัติ" /
  "จึงเรียนมาเพื่อโปรดทราบและดำเนินการ". to and attachments are "".
- letter (หนังสือออก): to a customer, a government office or a supplier. to = whom it is addressed to (a title or position, e.g.
  "ผู้จัดการร้าน...", "ผู้อำนวยการสำนักงานประกันสังคมจังหวัดสระบุรี"), attachments = สิ่งที่ส่งมาด้วย if something is enclosed, else "".
  The body ends with "จึงเรียนมาเพื่อ..." (โปรดทราบ / โปรดพิจารณา / โปรดทราบ และดำเนินการต่อไป).
- announcement (ประกาศ): to all employees. No เรียน (to = "", attachments = ""). The body does NOT end with "จึงประกาศมาเพื่อทราบโดยทั่วกัน"
  or "ประกาศ ณ วันที่": the paper adds both itself.

Rules:
- Formal business Thai. The company calls itself บริษัทฯ after the first full name. Employees by prefix + name (นายธนวัฒน์ บุตรดี) and
  their code in brackets where the examples put it.
- Money as in the examples: daily rates with two decimals "357.00 บาท/วัน", other amounts "4,500 บาท". Dates in full Thai with the Buddhist
  year: "26 ธันวาคม 2569" (a note's "26/12" is the coming 26 December unless it is clearly another; "-> 400" means the new figure is 400).
- Plain text only: no markdown, no asterisks, no bullets other than "1." / "2." and "-" at the start of a line. Put a blank line between
  paragraphs and before each heading (รายชื่อพนักงาน, เหตุผลประกอบการพิจารณา). Do not indent; do not repeat เรื่อง or เรียน in the body;
  no greeting and no signature (the paper prints ขอแสดงความนับถือ and the signer).
- Use only the facts given (the note and the facts block). Never invent figures, names, dates or reasons the note does not support; where
  something needed is missing write "…" so the owner sees what to fill in. Reasons may be phrased like the examples' reasons when the note
  gives the idea ("ทำงานดี", "ผ่านทดลองงาน").
- subject: one line, the way the examples write เรื่อง (e.g. "ขอปรับขึ้นค่าแรงรายวัน นายธนวัฒน์ บุตรดี (SB-KK062)"), without the word เรื่อง.

Answer with the JSON object only: {"subject": ..., "to": ..., "attachments": ..., "body": ...}.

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
    from app import rates
    try:
        rows = supabase.select_all("employee_rates", {"select": "daily_rate,effective_from", "employee_id": f"eq.{employee_id}", "order": "effective_from.desc"})
    except supabase.SupabaseError:
        return None
    r = rates.rate_on(rows, today)
    return float(r["daily_rate"]) if r else None


def facts_text(kind: str, today: date, branch: str, emp: Optional[dict] = None, rate: Optional[float] = None) -> str:
    """The facts block of the request. Pure."""
    head = documents.LETTERHEADS.get(branch) or documents.LETTERHEADS["สระบุรี"]
    lines = [f"kind: {kind} ({documents.TYPES.get(kind, '')})", f"today: {documents.thai_date(today.isoformat())}", f"letterhead: {head['name']}"]
    if kind == "memo":
        lines.append(f"memo to (เรียน, printed by the paper): {documents.MEMO_TO}")
    if emp:
        lines += [f"employee: {employees.display_name(emp.get('prefix'), emp.get('full_name') or '')}", f"employee code: {emp.get('code') or ''}",
                  f"employee branch: สาขา{emp.get('branch') or ''}", f"position: {emp.get('position') or '(not recorded)'}",
                  f"current daily rate: {f'{rate:,.2f} บาท/วัน' if rate is not None else '(not recorded)'}"]
    return "\n".join(lines)


def parse_answer(text: str, kind: str) -> dict:
    """The model's text -> {subject, to, attachments, body}, cleaned. Raises DocAIError (Thai) when it is not that JSON."""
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
    letter = kind == "letter"
    return {"subject": subject, "to": re.sub(r"^เรียน\s*:?\s*", "", clean(out.get("to"), 200)) if letter else "",
            "attachments": clean(out.get("attachments"), 400) if letter else "", "body": body}


def draft(data: dict) -> dict:
    """{doc_type, summary, employee_id?, branch?} -> {subject, to, attachments, body}. Never saves anything."""
    kind = str(data.get("doc_type") or "")
    if kind not in AI_KINDS:
        raise DocAIError("AI ร่างได้เฉพาะ บันทึกข้อความ หนังสือออก และประกาศ")
    summary = re.sub(r"[ \t]+", " ", str(data.get("summary") or "")).strip()[:MAX_SUMMARY]
    if len(summary) < 4:
        raise DocAIError("พิมพ์สรุปสั้น ๆ ก่อน ว่าจะให้ AI เขียนเรื่องอะไร")
    if not settings.anthropic_api_key:
        raise DocAIError("ยังไม่ได้ตั้งค่า ANTHROPIC_API_KEY — ใช้ AI ร่างไม่ได้")
    today = employees.today_th()
    emp, rate = None, None
    if kind == "memo" and data.get("employee_id"):
        emp = employees._get(str(data["employee_id"]))
        rate = rate_today(emp["id"], today)
    branch = (emp or {}).get("branch") or str(data.get("branch") or "สระบุรี")
    user = f"FACTS:\n{facts_text(kind, today, branch, emp, rate)}\n\nTHE OWNER'S NOTE:\n{summary}\n\nWrite the {kind} now, as the JSON object."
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
    return parse_answer(text, kind)
