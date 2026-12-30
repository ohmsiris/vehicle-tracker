"""
สรุปเงินสด -- how much cash to have ready, per branch, for กลางเดือน and สิ้นเดือน (owner, 30 Dec 2026: "Need a table like this i could
visualize for mid month end month"; the layout is the one he approved). On the pay page, the owner only. Reads only, nothing typed.

  * สิ้นเดือน: รับสุทธิ of everyone paid in cash (the pay page's own totals, so สระบุรี holds its drivers paid in cash too) + the 11-25
    paper's คชจ. and น้ำมัน. Paid by bank is beside it and in no cash total.
  * กลางเดือน: the เบิกกลางเดือน lists + the 26-10 paper's คชจ. and น้ำมัน. The lists as the paper has them once it is booked (that is what
    was handed out: someone paid later is a line of the month-end paper), until then หน้าเบิกกลางเดือน.
  * a figure that is not in is None with the reason, never 0.00; a total with one missing says so.
  * the papers are acc_docs' pages: a page's own lines when they add up to its total, else whichever of the two makes the cover right.
    The typed fuel tables, the copies and the signed lists are other kinds there, so no fuel is counted twice.
  * a gap (cover, หน้าเบิกกลางเดือน) is said, never evened out.
  * แบงค์ย่อยที่ต้องแลก (owner, 30 Dec 2026: "optimise so that every one has like แบงค์ย่อย enough to give out to everyone", "ให้แลกแค่ยอดเดียว
    ก็ได้ คนทำคนเดียวกัน", "Round to closest 100 note counts so its easy", "I told her the 500,100,50,20 only no coins", "I'm actually
    pulling the salary out only", "i can exchange with the company money"): ONE list for both branches, for the pay envelopes alone
    (คชจ. + น้ำมัน is not in it), and what is drawn is the pay itself, to the baht. Every note under 1000 rounded UP to whole hundreds
    (never short), the rest in 1000s with what is under 1000 loose. Then ONE swap with the company's money: the spare small notes and
    the loose baht for the 1000s still missing and the coins, after which every envelope is filled with the fewest notes and nothing
    is left. Coins are not asked of the bank. Counts only: no name, no person's pay leaves here.
"""
from __future__ import annotations

import math
from datetime import date
from typing import Optional

from app import payroll as pw
from app.cash_fuel import period as fuel_period

BRANCHES = (("KK", "แก่งคอย", ("kk",)), ("SRB", "สระบุรี", ("fac", "drv")))
HALVES = {"mid": ("midmonth", 1), "end": ("endmonth", 2)}
DOCS = "batch,feed,branch,kind,page,written_total,read_total,status"
FACES = (1000, 500, 100, 50, 20, 10, 5, 1)          # notes, then coins (no 2 baht coin: 1 baht does it)
NOTES = (1000, 500, 100, 50, 20)                   # what the bank is asked for; the coins come from the office
BUNDLE = 100                                       # the bank's pack: what a note count under 1000 is rounded up to
MID_UNTIL = 20                                     # the page opens on กลางเดือน until this day of the month (the advance is paid on the 15th)


def baht(n) -> str:
    return f"{float(n):,.2f}"


def near(a, b) -> bool:
    return abs(float(a) - float(b)) < 0.005


def cell(value=None, why: str = "", state: str = "", parts: Optional[list] = None) -> dict:
    """state: ok, part (a figure that will still change) or miss (no figure: value None)."""
    return {"value": None if value is None else round(float(value), 2), "state": state or ("miss" if value is None else "ok"), "why": why,
            "parts": [[k, round(float(v), 2)] for k, v in parts or [] if v]}


# --------------------------------------------------------------------------------------------- the papers (pure)
def paper(docs: list[dict], branch: str, feed: str) -> Optional[dict]:
    """One branch's paper of one half: {expense, fuel, advance, total (expense + fuel), cover, gap}. None = not booked. gap = how far the
    cover's total is from the pages (0 = right, None = no cover)."""
    mine = [d for d in docs if d.get("branch") == branch and d.get("feed") == feed]
    pages = [d for d in mine if d.get("kind") in ("expense", "fuel") and (d.get("read_total") is not None or d.get("written_total") is not None)]
    if not pages:
        return None
    num = lambda v: None if v is None else float(v)

    def add(kind: str, trust: str) -> float:
        out = 0.0
        for d in pages:
            if d["kind"] == kind:
                read, written = num(d.get("read_total")), num(d.get("written_total"))
                first, other = (read, written) if d.get("status") == "ok" or trust == "read" else (written, read)
                out += other if first is None else first
        return round(out, 2)

    # an advance list's written total may run on from the page before it: its own lines are the page
    advance = round(sum(num(d.get("read_total")) or 0 for d in mine if d.get("kind") == "advance"), 2)
    covers = [num(d.get("written_total")) for d in mine if d.get("kind") == "cover" and d.get("written_total") is not None]
    cover = round(sum(covers), 2) if covers else None
    ways = [{"expense": add("expense", t), "fuel": add("fuel", t)} for t in ("written", "read")]
    right = [w for w in ways if cover is not None and near(w["expense"] + w["fuel"] + advance, cover)]
    best = (right or ways)[0]
    total = round(best["expense"] + best["fuel"], 2)
    return {**best, "advance": advance, "total": total, "cover": cover, "gap": None if cover is None else round(cover - total - advance, 2)}


def waiting(files: list[dict], branch: str, half: str) -> bool:
    """A scan of this branch's half is in the drop box and nobody has booked it yet."""
    return any(branch in (f.get("branches") or []) and f.get("half") == half for f in files)


def paper_cell(p: Optional[dict], wait: bool) -> dict:
    if p is None:
        return cell(why="มีไฟล์แล้ว ยังไม่ลงบัญชี" if wait else "ยังไม่มีเอกสาร")
    return cell(p["total"], parts=[("คชจ.", p["expense"]), ("น้ำมัน", p["fuel"])])


# --------------------------------------------------------------------------------------------- แบงค์ย่อย (pure)
def fewest(amount) -> dict:
    """One hand-out in the fewest notes and coins: {face: how many}. Whole baht only (a satang is no note)."""
    left, out = int(float(amount) + 1e-6), {}
    for f in FACES:
        out[f], left = divmod(left, f)
    return out


def bills(parts: list[dict]) -> Optional[dict]:
    """The notes to ask the bank for. parts: one a branch {key, people: every person's cash, None = not known person by person}.
    -> {rows: [{face, coin, need (fewest notes), by: [[branch, n]], ask}], people, sum (their money = what is drawn), loose (the baht
    under 1000 of what is drawn), swap: {give: [[face, n]], take: [[face, n]], sum} (with the company's money; None = nothing to swap),
    part: [branches without their people]}. A coin is never asked for. None: no person's money is known yet."""
    if not any(p["people"] for p in parts):
        return None
    need = {f: {p["key"]: 0 for p in parts} for f in FACES}
    for p in parts:
        for amount in p["people"] or []:
            for f, n in fewest(amount).items():
                need[f][p["key"]] += n
    count = {f: sum(need[f].values()) for f in FACES}
    total = sum(f * count[f] for f in FACES)
    ask = {f: math.ceil(count[f] / BUNDLE) * BUNDLE for f in NOTES[1:]}
    if sum(f * n for f, n in ask.items()) > total:             # a pay too small for whole packs: the notes as they are needed
        ask = {f: count[f] for f in NOTES[1:]}
    ask[1000], loose = divmod(total - sum(f * n for f, n in ask.items()), 1000)
    give = [[f, ask[f] - count[f]] for f in NOTES[1:] if ask[f] > count[f]]
    take = [[f, count[f] - ask.get(f, 0)] for f in FACES if count[f] > ask.get(f, 0)]
    return {"rows": [{"face": f, "coin": f not in NOTES, "need": count[f], "by": [[k, n] for k, n in need[f].items()], "ask": ask.get(f, 0)} for f in FACES],
            "people": sum(len(p["people"] or []) for p in parts), "sum": float(total), "loose": float(loose),
            "swap": {"give": give, "take": take, "sum": float(sum(f * n for f, n in take))} if take else None,
            "part": [p["key"] for p in parts if not p["people"]]}


def with_bills(half: dict, people: dict) -> dict:
    """The half with its note list: people = {branch key: [each person's cash] or None (not known person by person)}."""
    return {**half, "bills": bills([{"key": r["key"], "people": [a for a in people.get(r["key"]) or [] if a and a > 0] or None} for r in half["rows"]])}


def cash_people(answer: dict, forms: tuple) -> list[float]:
    """รับสุทธิ of everyone of these forms paid in cash, as the pay page counts them (nobody set aside; a figure not final is left out)."""
    out = []
    for p in answer.get("people") or []:
        m = p.get("money")
        if m and m.get("form") in forms and not p.get("hold") and m.get("paid_by") == "cash" and m["net"].get("value") is not None:
            out.append(float(m["net"]["value"]))
    return out


def sheet_people(sheets, forms: tuple) -> list[float]:
    """Each person's เบิก on หน้าเบิกกลางเดือน's lists of a branch."""
    return [float(a) for f in forms if isinstance(sheets, dict) and f in sheets for a in (sheets[f].get("amounts") or {}).values() if a]


# --------------------------------------------------------------------------------------------- the two halves (pure)
def sheets_cell(sheets, forms: tuple) -> dict:
    """The advances as หน้าเบิกกลางเดือน has them: every list of the branch must be there (the FOH one confirmed), else no figure."""
    got = {f: sheets[f] for f in forms if isinstance(sheets, dict) and f in sheets}
    lack = [pw.SHEET_FORMS[f] for f in forms if f not in got or not got[f]["people"]]
    parts = [(pw.SHEET_FORMS[f], got[f]["total"]) for f in forms if f in got]
    if lack:
        return cell(why="ยังไม่มีใบเบิก" + (f" {', '.join(lack)}" if len(forms) > 1 else ""))
    return cell(sum(v for _k, v in parts), "ตามหน้าเบิกกลางเดือน ยังไม่ใช่ยอดจากเอกสาร", "part", parts)


def mid_half(docs: list[dict], files: list[dict], sheets, month: str) -> dict:
    rows, notes = [], []
    for key, branch, forms in BRANCHES:
        p = paper(docs, branch, "midmonth")
        page = sheets_cell(sheets, forms)
        pay = cell(p["advance"]) if p and p["advance"] else page
        if p and p["advance"] and page["value"] is not None and not near(page["value"], p["advance"]):
            notes.append(f"{key}: เบิกตามเอกสาร {baht(p['advance'])} แต่หน้าเบิกกลางเดือนมี {baht(page['value'])} ต่างกัน {baht(abs(page['value'] - p['advance']))}")
        rows.append({"key": key, "pay": pay, "exp": paper_cell(p, waiting(files, branch, "mid"))})
        notes += gap_note(key, p)
    return with_bills({"rows": rows, "notes": notes, "bank": None, **dates(month, "mid")}, {key: sheet_people(sheets, forms) for key, _b, forms in BRANCHES})


def end_half(answer: dict, docs: list[dict], files: list[dict], month: str, today: date) -> dict:
    rows, notes, bank = [], [], []
    over = today > pw.period_bounds(month)[1]
    for key, branch, forms in BRANCHES:
        pays = {f: answer["forms"][f]["totals"]["pay"] for f in forms}
        exp = [answer["export"][f] for f in forms]
        parts = {way: [(pw.SHEET_FORMS[f], pays[f][way]["net"]) for f in forms] for way in ("cash", "bank")}
        open_ = sum(e["n"] for e in exp if not e["ok"])
        why = "" if all(e["ok"] for e in exp) else f"ยังไม่ครบ ค้าง {open_:,} รายการ"
        make = lambda way: cell(why="งวดยังไม่จบ") if not over else cell(sum(v for _f, v in parts[way]), why, "part" if why else "ok", parts[way])
        p = paper(docs, branch, "endmonth")
        rows.append({"key": key, "pay": make("cash"), "exp": paper_cell(p, waiting(files, branch, "end"))})
        bank.append({"key": key, **make("bank")})
        n, net = (sum(pays[f]["none"][k] for f in forms) for k in ("people", "net"))
        if over and abs(net) >= 0.005:
            notes.append(f"{key}: {n:,} คน {baht(net)} ยังไม่ระบุว่าจ่ายเงินสดหรือโอน ไม่อยู่ในตาราง")
        if p and p["advance"]:
            notes.append(f"{key}: เอกสารสิ้นเดือนมีใบเบิกล่วงหน้า {baht(p['advance'])} ไม่อยู่ในตาราง")
        notes += gap_note(key, p)
    return with_bills({"rows": rows, "notes": notes, "bank": bank, **dates(month, "end")},
                      {key: cash_people(answer, forms) if over else None for key, _b, forms in BRANCHES})


def gap_note(key: str, p: Optional[dict]) -> list[str]:
    if not p or not p["gap"] or near(p["gap"], 0):
        return []
    return [f"{key}: ใบสรุปหน้าแรกเขียน {baht(p['cover'])} แต่รวมทุกหน้าได้ {baht(p['cover'] - p['gap'])} ต่างกัน {baht(abs(p['gap']))}"]


def dates(month: str, half: str) -> dict:
    a, b = fuel_period(month, HALVES[half][1])
    return {"from": pw.dmy(a), "to": pw.dmy(b)}


def view(answer: dict, docs: list[dict], files: list[dict], sheets, today: date) -> dict:
    month = answer["month"]
    y, m = map(int, month.split("-"))
    return {"month": month, "half": "mid" if today <= date(y, m, MID_UNTIL) else "end",
            "mid": mid_half(docs, files, sheets, month), "end": end_half(answer, docs, files, month, today)}


# --------------------------------------------------------------------------------------------- the database
def look(month, today: date) -> dict:
    """GET /api/payroll/cash (the owner only)."""
    from app import supabase
    answer = pw.load(pw.parse_month(month), today)
    if not answer.get("ready"):
        raise pw.PayrollError("หน้าคิดเงินยังไม่พร้อม")
    month = answer["month"]
    docs, files, sheets = supabase.parallel(
        lambda: supabase.select_all("acc_docs", {"select": DOCS, "or": f'(batch.like."{month}-*",batch.like."docs:{month}:*")', "order": "batch.asc,page.asc"}),
        lambda: supabase.select_all("inbox_files", {"select": "id,status,branches,half:preview->>half", "month": f"eq.{month}", "kind": "eq.scan",
                                                    "status": f"in.({','.join(pw.WAITING)})", "order": "id.asc"}),
        lambda: pw.advance_sheets(month))
    return view(answer, docs, files, sheets, today)
