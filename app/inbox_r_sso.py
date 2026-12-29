"""
กล่องรับไฟล์ › ประกันสังคม สปส.1-10 ส่วนที่ 2 (the list of who is in social security; owner, 29 Dec 2026: "icebox cant read it yet",
"add the feature not the numbers"). Contract: app/inbox_common.py.

The PDF the social security office's site prints has a text layer, so it is read exactly, without AI: the month and the branch from the
FORM (never the day it was dropped), each person's declared wage and contribution, checked against the printed total, the page count
and the 5% rule. Nothing goes to the ledger: the company pays both halves by cheque and that cheque books 7110 (acc_cheques).

What the list is FOR is each person's ปกส. on the pay page (employee_pay_rules.sso / sso_source -- schema_v94.sql). That is pay, so:
* reading writes nothing. The preview keeps the form's own rows (name, wage, contribution);
* view() puts them beside what the pay page deducts now -- worked out on opening, never stored;
* apply() writes, only on the OWNER's button, only the people he left ticked, only the form's own figure (never one the page sends), and
  only when the form adds up. A ปกส. he typed himself, or one from a newer form, starts un-ticked. Someone missing from the form is only
  said -- never set to zero.

The ID-card numbers on the form are never put in the preview, a message or a log.
"""
from __future__ import annotations

import logging
import re
from datetime import datetime, timezone
from difflib import SequenceMatcher
from typing import Optional

from app.inbox_common import THAI_MONTHS, Dropped, empty_preview, fix_thai_text, month_label

logger = logging.getLogger("vehicle_tracker.inbox")

KIND = "sso"
LABEL = "ประกันสังคม (สปส.1-10)"
FEEDS = ()
SOURCE = "สปส.1-10"                       # employee_pay_rules.sso_source = "สปส.1-10 พ.ย. 2569" (the words the lists loaded before used)
RATE_PCT = 5
WAGE_MIN = 1650
WAGE_MAX = ((2575, 23000), (2572, 20000), (2569, 17500), (0, 15000))         # by the พ.ศ. year, as printed on the form
HEAD_OFFICE = "000000"
# the columns, as shares of the page width: ลำดับ | เลขบัตร | ชื่อ | ค่าจ้าง บาท | สต. | เงินสมทบ บาท | สต.
COLS = (("n", 0.0, 0.08), ("id", 0.08, 0.283), ("name", 0.283, 0.62), ("wage", 0.62, 0.752), ("wage_st", 0.752, 0.783),
        ("sso", 0.783, 0.941), ("sso_st", 0.941, 1.0))


class SsoError(ValueError):
    """str() is Thai, safe to show."""


# ------------------------------------------------------------------ the form
def sniff(f: Dropped) -> float:
    text = re.sub(r"\s+", "", f.text or "")
    return 0.97 if f.ext == ".pdf" and "สปส.1-10" in text and "เงินสมทบผู้ประกันตน" in text and "ค่าจ้างที่จ่ายจริง" in text else 0.0


def page_words(data: bytes) -> list[tuple[float, list]]:
    """[(page width, [(x0, y0, x1, y1, word)])] of every page."""
    import pymupdf
    with pymupdf.open(stream=data, filetype="pdf") as doc:
        return [(p.rect.width, [tuple(w[:5]) for w in p.get_text("words")]) for p in doc]


def _lines(words: list) -> list[list]:
    """The words by printed line (same middle, 4 pt either way), each left to right."""
    out: list = []
    for w in sorted(words, key=lambda w: (w[1] + w[3]) / 2):
        mid = (w[1] + w[3]) / 2
        if out and abs(out[-1][0] - mid) <= 4:
            out[-1][1].append(w)
        else:
            out.append([mid, [w]])
    return [sorted(ws, key=lambda w: w[0]) for _, ws in out]


def _money(baht: str, satang: str) -> Optional[float]:
    b, s = re.sub(r"[,\s]", "", baht), re.sub(r"\s", "", satang)
    return round(int(b) + int(s or 0) / 100, 2) if re.fullmatch(r"\d+", b) and re.fullmatch(r"\d{0,2}", s) else None


def parse(pages: list) -> dict:
    """{"month", "account", "branch_no", "pages", "sheets" (pages the form says it has), "rows": [{"n", "name", "wage", "sso"}],
    "total_wage", "total_sso"} -- no ID number leaves here."""
    from app.payroll import NAME_TITLE_RE
    out = {"month": None, "account": None, "branch_no": None, "pages": len(pages), "sheets": None, "rows": [], "total_wage": None, "total_sso": None}
    months = set()
    for width, words in pages:
        top = next((w[1] for w in words if "ลำดับที่" == w[4]), None)                        # the table's heading: above it is the form's head
        head = [w for w in words if top is not None and w[1] < top - 10]
        said = [str(w[4]) for w in head]
        mon = next((i for i, m in enumerate(THAI_MONTHS) if m in said), None)
        year = next((int(t) for t in said if re.fullmatch(r"25\d\d", t)), None)
        if mon is not None and year:
            months.add(f"{year - 543}-{mon + 1:02d}")
        out["account"] = out["account"] or next((t for t in said if re.fullmatch(r"\d{10}", t)), None)
        out["branch_no"] = out["branch_no"] or next((t for t in said if re.fullmatch(r"\d{6}", t)), None)
        right = sorted((w for w in head if re.fullmatch(r"\d{1,3}", str(w[4])) and w[0] > width * 0.6), key=lambda w: w[0])
        if len(right) >= 2:                                                                  # แผ่นที่ 1 ในจำนวน 2 แผ่น
            out["sheets"] = int(right[-1][4])
        for line in _lines([w for w in words if top is not None and w[1] > top]):
            cell = {k: " ".join(str(w[4]) for w in line if lo * width <= w[0] < hi * width) for k, lo, hi in COLS}
            wage, sso = _money(cell["wage"], cell["wage_st"]), _money(cell["sso"], cell["sso_st"])
            if wage is None or sso is None:
                continue
            if "รวม" in cell["name"] + cell["wage"] + cell["id"]:
                out["total_wage"], out["total_sso"] = wage, sso
            elif re.fullmatch(r"\d{1,4}", cell["n"]) and cell["name"]:
                name = re.sub(r"\s+", " ", fix_thai_text(cell["name"])).strip()
                out["rows"].append({"n": int(cell["n"]), "name": NAME_TITLE_RE.sub("", re.sub(r"\d{6,}", "", name)).strip(), "wage": wage, "sso": sso})
    if len(months) == 1:
        out["month"] = months.pop()
    return out


def due(wage: float, month: str) -> int:
    """The contribution the form's own rule gives: 5% of the wage held between 1,650 and the year's cap, 50 satang and up = 1 baht."""
    cap = next(c for y, c in WAGE_MAX if int(month[:4]) + 543 >= y)
    satang = round(min(max(wage, WAGE_MIN), cap) * RATE_PCT)
    return (satang + 50) // 100


def problems(form: dict) -> tuple[list[str], list[str]]:
    """(what makes the list unusable, what is only worth a look). Line numbers only -- no names or pay (the list row counts these)."""
    bad, look = [], []
    rows = form["rows"]
    if not rows:
        return ["อ่านรายชื่อในฟอร์มไม่ได้ (รูปแบบฟอร์มอาจเปลี่ยน)"], []
    if not form["month"]:
        bad.append("อ่านเดือนบนหัวฟอร์มไม่ได้")
    if form["sheets"] and form["sheets"] != form["pages"]:
        bad.append(f"ฟอร์มบอกว่ามี {form['sheets']} แผ่น แต่ไฟล์มี {form['pages']} หน้า")
    if [r["n"] for r in rows] != list(range(1, len(rows) + 1)):
        bad.append("ลำดับที่ในฟอร์มไม่ต่อเนื่อง — อาจอ่านขาดบางแถว")
    if form["total_sso"] is None:
        bad.append("ไม่พบบรรทัดรวมท้ายฟอร์ม")
    else:
        for key, word in (("wage", "ค่าจ้าง"), ("sso", "เงินสมทบ")):
            if abs(sum(r[key] for r in rows) - form[f"total_{key}"]) > 0.005:
                bad.append(f"รวมแถว{word}ไม่เท่ากับยอดรวมในฟอร์ม")
    if form["month"]:
        off = [str(r["n"]) for r in rows if (r["wage"] or r["sso"]) and abs(r["sso"] - due(r["wage"], form["month"])) > 0.005]
        if off:
            look.append(f"ลำดับที่ {', '.join(off)}: เงินสมทบไม่ตรงกับ 5% ของค่าจ้าง")
    return bad, look


def read(f: Dropped) -> dict:
    form = parse(page_words(f.data))
    bad, look = problems(form)
    p = empty_preview(KIND, LABEL)
    head = form["branch_no"] == HEAD_OFFICE
    place = "สำนักงานใหญ่" if head else f"ลำดับที่สาขา {form['branch_no']}" if form["branch_no"] else ""
    p.update(store_only=True, month=form["month"], pages=form["pages"], flags=bad + look, sso={**form, "bad": bad})
    if form["month"]:
        p["signals"].append({"what": "month", "source": "หัวฟอร์ม", "value": form["month"]})
    if head:                                                 # สำนักงานใหญ่ = สระบุรี; what another number means, nobody has said
        p["branch"] = "สระบุรี"
        p["signals"].append({"what": "branch", "source": "ลำดับที่สาขา 000000 (สำนักงานใหญ่)", "value": "สระบุรี"})
    n = len(form["rows"])
    p["note"] = " · ".join(x for x in (f"ค่าจ้างเดือน {month_label(form['month'])}" if form["month"] else "", place, f"{n} คน",
                                       f"เงินสมทบผู้ประกันตน {sum(r['sso'] for r in form['rows']):,.2f} บาท",
                                       "ไม่ลงบัญชี (ค่าประกันสังคมลงจากรอบจ่ายเช็ค)") if x)
    return p


def book(preview: dict, file_id: str) -> dict:
    raise ValueError("ฟอร์มประกันสังคมไม่ลงบัญชี")


# ------------------------------------------------------------------ whose line is it
def _latin(s) -> str:
    return re.sub(r"[^a-z]", "", str(s or "").lower())


def score(name: str, person: dict) -> float:
    """The form writes foreigners in English capitals; the staff list keeps that name in ชื่อเล่น."""
    a = _latin(name)
    if len(a) >= 4:
        return max((SequenceMatcher(None, a, b).ratio() for b in (_latin(person.get("nickname")), _latin(person.get("full_name"))) if b), default=0.0)
    from app.inbox_hr import name_score
    return name_score(name, person)


def match(rows: list[dict], people: list[dict], rules: dict, learned: dict) -> dict:
    """{n: (person, note)}. learned: {name on the form: employee id} of forms used before. Two people of one name: the one ปกส. is taken
    from already, said in the note; still two, or two lines for one person: nobody (the owner picks)."""
    from app.inbox_hr import NAME_MARGIN, NAME_SURE
    by_id = {str(p["id"]): p for p in people}
    out: dict = {}
    for r in rows:
        if learned.get(r["name"]) in by_id:
            out[r["n"]] = (by_id[learned[r["name"]]], "")
            continue
        scored = sorted(((score(r["name"], p), p) for p in people), key=lambda x: -x[0])
        near = [p for s, p in scored if s >= NAME_SURE and s > scored[0][0] - NAME_MARGIN]
        if len(near) == 1:
            out[r["n"]] = (near[0], "")
        elif near:
            paying = [p for p in near if float((rules.get(str(p["id"])) or {}).get("sso") or 0) > 0]
            if len(paying) == 1:
                others = ", ".join(str(p.get("code")) for p in near if p is not paying[0])
                out[r["n"]] = (paying[0], f"ชื่อคล้ายกับ {others} — เลือกคนที่หัก ปกส. อยู่แล้ว")
    seen: dict = {}
    for n, (p, _) in out.items():
        seen.setdefault(str(p["id"]), []).append(n)
    for ns in seen.values():
        if len(ns) > 1:
            for n in ns:
                out.pop(n)
    return out


# ------------------------------------------------------------------ beside the pay page (read only)
def _source_month(source) -> Optional[str]:
    from app.inbox_common import thai_month_in
    return thai_month_in(str(source)) if str(source or "").startswith(SOURCE) else None


def _load() -> tuple[list, dict]:
    from app import supabase
    people = supabase.select_all("employees", {"select": "id,code,full_name,nickname,branch,status,end_date", "order": "code.asc"})
    rules = supabase.select_all("employee_pay_rules", {"select": "employee_id,pay_group,sso,sso_source", "order": "employee_id.asc"})
    return people, {str(r["employee_id"]): r for r in rules}


def _learned() -> dict:
    from app import supabase
    rows = supabase.select_all("inbox_files", {"select": "id,done:preview->sso_done", "kind": f"eq.{KIND}", "order": "uploaded_at.asc"})
    out: dict = {}
    for r in rows:
        out.update((r.get("done") or {}).get("names") or {} if isinstance(r.get("done"), dict) else {})
    return out


def state_of(row: dict, month: Optional[str], person: Optional[dict], rule: Optional[dict]) -> tuple[str, bool, str]:
    """(state, ticked to begin with?, why) of one line of the form against what the pay page deducts now."""
    if person is None:
        return "unknown", False, "ไม่แน่ใจว่าเป็นใคร — เลือกชื่อ"
    if not rule or not rule.get("pay_group"):
        return "no_rule", False, "ยังไม่มีกติกาคิดเงิน — ตั้งกลุ่มคิดเงินก่อน"
    left = f"ลาออกแล้ว{' ' + _dmy(person['end_date']) if person.get('end_date') else ''} แต่ยังอยู่ในฟอร์ม" if person.get("status") == "resigned" else ""
    now, src = rule.get("sso"), str(rule.get("sso_source") or "")
    was = _source_month(src)
    if was and month and was > month:
        return "newer", False, f"ใช้ฟอร์ม {month_label(was)} อยู่ (ใหม่กว่าฟอร์มนี้)"
    if now is not None and not was:                         # typed by the owner, or told by him: his figure stands until he ticks it
        return "owner", False, src or "ตั้งไว้เอง"
    if now is None:
        return "new", not left, left or "ยังไม่มียอดในหน้าเงินเดือน"
    if abs(float(now) - row["sso"]) <= 0.005:
        return ("done" if was == month else "same"), was != month and not left, left
    return "change", not left, left


def _dmy(iso) -> str:
    m = re.match(r"(\d{4})-(\d\d)-(\d\d)", str(iso or ""))
    return f"{m.group(3)}/{m.group(2)}/{m.group(1)}" if m else ""


def _who(p: dict) -> dict:
    return {"id": str(p["id"]), "code": p.get("code"), "name": p.get("full_name"), "nickname": p.get("nickname"), "branch": p.get("branch")}


def view(preview: dict, can_apply: bool = False) -> Optional[dict]:
    """The form beside the pay page, for whoever may see pay: {"month", "total_wage", "total_sso", "bad", "rows", "missing", "people",
    "done", "can_apply"}. people: the pick list, only when someone is not known."""
    form = preview.get("sso")
    if not isinstance(form, dict):
        return None
    people, rules = _load()
    who = match(form["rows"], people, rules, _learned())
    rows, there = [], set()
    for r in form["rows"]:
        p, note = who.get(r["n"], (None, ""))
        rule = rules.get(str(p["id"])) if p else None
        state, tick, why = state_of(r, form["month"], p, rule)
        if p:
            there.add(str(p["id"]))
        rows.append({**r, "who": _who(p) if p else None, "now": (rule or {}).get("sso"), "state": state, "tick": tick,
                     "why": " · ".join(x for x in (why, note) if x)})
    missing = [{**_who(p), "now": rules[str(p["id"])]["sso"], "source": rules[str(p["id"])].get("sso_source")} for p in people
               if p.get("status") == "active" and str(p["id"]) not in there and float((rules.get(str(p["id"])) or {}).get("sso") or 0) > 0]
    unknown = any(r["state"] == "unknown" for r in rows)
    return {"month": form["month"], "total_wage": form["total_wage"], "total_sso": form["total_sso"], "bad": form.get("bad") or [], "rows": rows,
            "missing": missing, "done": {k: v for k, v in (preview.get("sso_done") or {}).items() if k != "names"} or None, "can_apply": can_apply,
            "people": [{**_who(p), "now": (rules.get(str(p["id"])) or {}).get("sso")} for p in people
                       if p.get("status") == "active" and str(p["id"]) not in there] if unknown else []}


# ------------------------------------------------------------------ the owner's button
def apply(preview: dict, picks, who: str = "") -> dict:
    """Write the ticked people's ปกส. picks: [{"n": line on the form, "employee_id", "seen": the ปกส. the page showed him}]. Everything is
    checked before anything is written; the figure is the form's. -> preview["sso_done"]."""
    from app import payroll, supabase
    form = preview.get("sso")
    if not isinstance(form, dict):
        raise SsoError("ไฟล์นี้ไม่ใช่ฟอร์ม สปส.1-10 — กดอ่านใหม่ก่อน")
    if form.get("bad") or not form.get("month"):
        raise SsoError("ใช้ยอดจากฟอร์มนี้ไม่ได้: " + " · ".join(form.get("bad") or ["ไม่รู้เดือน"]))
    if not isinstance(picks, list) or not picks or not all(isinstance(x, dict) for x in picks):
        raise SsoError("ยังไม่ได้เลือกใคร")
    people, rules = _load()
    by_id, by_n = {str(p["id"]): p for p in people}, {r["n"]: r for r in form["rows"]}
    todo, lines, ids = [], set(), set()
    for x in picks:
        r, p = by_n.get(x.get("n")) if isinstance(x.get("n"), int) else None, by_id.get(str(x.get("employee_id")))
        if r is None or p is None:
            raise SsoError("รายการที่เลือกไม่ถูกต้อง — เปิดไฟล์ใหม่แล้วลองอีกครั้ง")
        if r["n"] in lines or str(p["id"]) in ids:
            raise SsoError(f"เลือก {p.get('code')} ซ้ำ")
        lines.add(r["n"]), ids.add(str(p["id"]))
        rule = rules.get(str(p["id"]))
        if not rule or not rule.get("pay_group"):
            raise SsoError(f"{p.get('code')} {p.get('full_name')} ยังไม่มีกติกาคิดเงิน — ตั้งกลุ่มคิดเงินก่อน")
        now, seen = rule.get("sso"), x.get("seen")
        if (now is None) != (seen is None) or (now is not None and abs(float(now) - float(seen)) > 0.005):
            raise SsoError(f"ปกส. ของ {p.get('code')} เปลี่ยนไปแล้วหลังเปิดหน้านี้ — เปิดไฟล์ใหม่แล้วลองอีกครั้ง")
        todo.append((r, p))
    at = datetime.now(timezone.utc).isoformat()
    try:
        for r, p in todo:
            supabase.update("employee_pay_rules", {"employee_id": f"eq.{p['id']}"},
                            {"sso": r["sso"], "sso_source": f"{SOURCE} {month_label(form['month'])}", "updated_at": at})
    finally:
        payroll.forget()                                    # the pay page's kept answers, even when it stopped half way
    old = preview.get("sso_done") or {}
    return {"on": at, "by": who, "n": len({*(old.get("lines") or []), *lines}), "lines": sorted({*(old.get("lines") or []), *lines}),
            "names": {**(old.get("names") or {}), **{r["name"]: str(p["id"]) for r, p in todo}}}
