"""บิลซันฟู้ด (owner, 15 Dec 2026): the owner's father bills ซันฟู้ด once a month from Kaeng Khoi. Before this he typed every ใบส่งของ
into his Excel "ใบวางบิล sunfood.xlsx" (one tab a month, the note numbers typed by hand as text, the kg of each note in a side column)
and copied the month's kg into a second Excel for the ใบเสร็จรับเงิน/ใบกำกับภาษี.

Here he types each note once: the number (filled in for him: the next one of the book in use), kg บด and kg ก้อน. Prices come from
sunfood_prices (0.60 / 0.55 a kg). The period runs from the 26th to the 25th; it is named by the month it ends in ('2026-12' =
26/11/2026 - 25/12/2026), and is billed on the 26th: one button makes the ใบวางบิล (KK002-0062, his own sheet) and the tax invoice
(IV-2569-0212, his own sheet), books the tax invoice in tax_invoices (customer 02), and locks the period's notes. Every change is logged.

Checks before the bill (owner, 15 Dec 2026, from 2569's sheets: 11 notes never billed, a number typed twice):
  * a number used twice is blocked when typed, and an old one (from the Excel) is shown in red;
  * a number marked ยกเลิก holds no delivery, so it does not block: a note skipped and marked ยกเลิก in a month already billed is
    typed as a real note when it is used later (owner, 30 Dec 2026: 157-7838). The ยกเลิก row and its bill stay as they were;
  * a number skipped inside the run (the next note is within a book's length) must be typed or marked ยกเลิก before the bill.
A spare book (108, used when the usual truck is in the shop) is typed by hand; the next row goes back to the main book."""
import re
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from typing import Optional

from app import supabase

CUSTOMER = "02"                    # ซันฟู้ด in tax_invoice_customers
CUSTOMER_NAME = "ซันฟู้ด"
BRANCH = "แก่งคอย"
BOOK = 50                          # notes in a book
JUMP = BOOK                        # a skip shorter than a book is a gap; a longer one is another book
VAT_RATE = 0.07
BILL_PREFIX = "KK002-"
MAX_KG = 100_000
TH_SHORT = ["ม.ค.", "ก.พ.", "มี.ค.", "เม.ย.", "พ.ค.", "มิ.ย.", "ก.ค.", "ส.ค.", "ก.ย.", "ต.ค.", "พ.ย.", "ธ.ค."]


class SunfoodError(Exception):
    pass


# ------------------------------------------------------------------ pure
def book_of(note_no: int) -> int:
    """เล่มที่ of a note: 7806 -> 157, 5364 -> 108 (50 a book, checked on 2569's notes and the books themselves)."""
    return (int(note_no) - 1) // BOOK + 1


def label(note_no: int) -> str:
    return f"{book_of(note_no)}-{int(note_no)}"


def parse_no(text) -> Optional[int]:
    """'7807', '157-7807', '157 - 7807' -> 7807 (the book in front is not needed: it follows from the number)."""
    t = str(text or "").strip()
    m = re.fullmatch(r"(?:(\d{1,4})\s*-\s*)?(\d{1,6})", t)
    return int(m.group(2)) if m and int(m.group(2)) > 0 else None


def period_of(day: date) -> str:
    """The period a day belongs to: the 26th on is next month's ('2026-11-26' -> '2026-12')."""
    y, m = day.year, day.month
    if day.day >= 26:
        m += 1
        if m > 12:
            y, m = y + 1, 1
    return f"{y}-{m:02d}"


def period_range(period: str) -> tuple[date, date, date]:
    """'2026-12' -> (26/11/2026, 25/12/2026, the bill day 26/12/2026)."""
    if not re.fullmatch(r"20\d\d-(0[1-9]|1[0-2])", period or ""):
        raise SunfoodError("งวดไม่ถูกต้อง")
    y, m = int(period[:4]), int(period[5:7])
    py, pm = (y - 1, 12) if m == 1 else (y, m - 1)
    return date(py, pm, 26), date(y, m, 25), date(y, m, 26)


def shift(period: str, n: int) -> str:
    y, m = int(period[:4]), int(period[5:7]) + n
    while m < 1:
        y, m = y - 1, m + 12
    while m > 12:
        y, m = y + 1, m - 12
    return f"{y}-{m:02d}"


def period_name(period: str) -> str:
    return f"{TH_SHORT[int(period[5:7]) - 1]} {(int(period[:4]) + 543) % 100:02d}"


def money(x) -> float:
    return round(float(x or 0) + 1e-9, 2)


def note_amount(kg_c, kg_b, pc, pb) -> float:
    return money(float(kg_c or 0) * float(pc or 0) + float(kg_b or 0) * float(pb or 0))


def totals(notes: list[dict]) -> dict:
    live = [n for n in notes if not n.get("void")]
    kc = sum(float(n.get("kg_crushed") or 0) for n in live)
    kb = sum(float(n.get("kg_block") or 0) for n in live)
    amount = money(sum(float(n.get("amount") or 0) for n in live))
    vat = money(amount * VAT_RATE)
    return {"notes": len(live), "void": len(notes) - len(live), "kg_crushed": kc, "kg_block": kb, "amount": amount, "vat": vat,
            "total": money(amount + amount * VAT_RATE)}


def price_on(prices: list[dict], day: str) -> Optional[dict]:
    best = None
    for p in prices:
        if str(p["from_date"]) <= day and (best is None or str(p["from_date"]) > str(best["from_date"])):
            best = p
    return best


def duplicates(notes: list[dict]) -> list[dict]:
    """Numbers on more than one real note: [{note_no, days}]. A ยกเลิก row carries no delivery, so it does not count."""
    by = defaultdict(list)
    for n in notes:
        if not n.get("void"):
            by[int(n["note_no"])].append(n["day"])
    return [{"note_no": k, "label": label(k), "days": sorted(v)} for k, v in sorted(by.items()) if len(v) > 1]


def gaps(notes: list[dict]) -> list[dict]:
    """Numbers skipped inside a run: between two typed (or ยกเลิก) numbers less than a book apart. Each gap carries the day of the note
    after it (`before_day`: the gap is in that note's period at the latest). [{from, to, count, after_day, before_day}]."""
    first_day = {}
    for n in notes:
        k = int(n["note_no"])
        if k not in first_day or n["day"] < first_day[k]:
            first_day[k] = n["day"]
    nums = sorted(first_day)
    out = []
    for a, b in zip(nums, nums[1:]):
        if 1 < b - a <= JUMP:
            out.append({"from": a + 1, "to": b - 1, "count": b - a - 1, "label": f"{label(a + 1)}" + (f" – {b - 1}" if b - a > 2 else ""),
                        "after_day": first_day[a], "before_day": first_day[b]})
    return out


def next_number(notes: list[dict]) -> Optional[int]:
    """The number the next note gets: one after the highest of the run most of the last dozen notes were in (the main book; a spare
    book typed now and then does not move it), skipping numbers already used."""
    if not notes:
        return None
    recent = sorted(notes, key=lambda n: (str(n.get("created_at") or ""), n.get("id") or 0))[-12:]
    nums = sorted(int(n["note_no"]) for n in recent)
    runs, cur = [], [nums[0]]
    for x in nums[1:]:
        if x - cur[-1] > JUMP:
            runs.append(cur)
            cur = [x]
        else:
            cur.append(x)
    runs.append(cur)
    last = int(recent[-1]["note_no"])
    best = max(runs, key=lambda r: (len(r), last in r))
    used = {int(n["note_no"]) for n in notes}
    k = max(best) + 1
    while k in used:
        k += 1
    return k


def next_bill_no(used: list[str]) -> str:
    seqs = [int(x[len(BILL_PREFIX):]) for x in used if x and x.startswith(BILL_PREFIX) and x[len(BILL_PREFIX):].isdigit()]
    return f"{BILL_PREFIX}{(max(seqs) if seqs else 0) + 1:04d}"


def iv_no(bill_day: date) -> str:
    """IV-2569-0212: his tax invoice number, the year (พ.ศ.) and 02 + the month of the bill."""
    return f"IV-{bill_day.year + 543}-02{bill_day.month:02d}"


def next_iv_no(bill_day: date) -> str:
    """The tax invoice number the period's bill gets. His own IV-2569-0212 while ซันฟู้ด's number format (tax_invoice_customers) has no
    count; once it is given the format the CP places share (owner, 2 Jan 2027: "sunfood will become the same as well") the bill takes
    the next number of that shared run on its day. The ใบวางบิล number (KK002-) and the ใบส่งของ numbers are not part of this."""
    from app import tax_invoices
    customers = tax_invoices._customers()
    cust = customers.get(CUSTOMER) or {}
    if "{seq" not in (cust.get("number_format") or ""):
        return iv_no(bill_day)
    return tax_invoices.next_for(cust, bill_day, tax_invoices._used(customers, CUSTOMER))


def day_text(kind: str, nos: list[int]) -> str:
    """'น้ำแข็งบด: 156-7753, 156-7754' as he wrote it."""
    return f"{'น้ำแข็งบด' if kind == 'crushed' else 'น้ำแข็งก้อน'}: {', '.join(label(n) for n in nos)}"


def bill_lines(notes: list[dict]) -> list[dict]:
    """His sheet's rows: per day, a บด line and a ก้อน line (only the ones that day had), each with its notes and kg."""
    by = defaultdict(list)
    for n in notes:
        if not n.get("void"):
            by[n["day"]].append(n)
    out = []
    for day in sorted(by):
        rows = sorted(by[day], key=lambda n: int(n["note_no"]))
        for kind, key, pkey in (("crushed", "kg_crushed", "price_crushed"), ("block", "kg_block", "price_block")):
            have = [n for n in rows if float(n.get(key) or 0) > 0]
            if have:
                prices = {float(n[pkey]) for n in have}
                out.append({"day": day, "kind": kind, "text": day_text(kind, [int(n["note_no"]) for n in have]),
                            "kg": sum(float(n[key]) for n in have), "price": prices.pop() if len(prices) == 1 else None,
                            "amount": money(sum(float(n[key]) * float(n[pkey]) for n in have))})
    return out


# ------------------------------------------------------------------ data
def _prices() -> list[dict]:
    return supabase.select("sunfood_prices", {"select": "*", "order": "from_date.asc"})


def _all_notes() -> list[dict]:
    return supabase.select_all("sunfood_notes", {"select": "*", "order": "day.asc,note_no.asc,id.asc"})


def _bills() -> list[dict]:
    return supabase.select_all("sunfood_bills", {"select": "*", "order": "period.asc"})


def _log(who: str, action: str, note_no=None, detail=None) -> None:
    try:
        supabase.insert("sunfood_log", [{"who": who, "action": action, "note_no": note_no, "detail": detail or {}}])
    except supabase.SupabaseError:            # the log must not stop the work; the row itself is saved
        pass


def _today() -> date:
    from app import mgr
    return mgr.today_th()


def default_period(notes: list[dict], bills: list[dict], today: date) -> str:
    """The page opens on the oldest period with notes not yet billed (so on the 26th the month just ended is still there to bill), or
    else today's period."""
    billed = {b["period"] for b in bills}
    open_periods = sorted({period_of(date.fromisoformat(n["day"])) for n in notes if not n.get("bill_id")} - billed)
    return open_periods[0] if open_periods else period_of(today)


def view(period: str = "") -> dict:
    notes, bills, prices = _all_notes(), _bills(), _prices()
    today = _today()
    period = period or default_period(notes, bills, today)
    start, end, bill_day = period_range(period)
    mine = [n for n in notes if start.isoformat() <= n["day"] <= end.isoformat()]
    bill = next((b for b in bills if b["period"] == period), None)
    dups = duplicates(notes)
    dup_here = [d for d in dups if any(start.isoformat() <= x <= end.isoformat() for x in d["days"])]
    gap_list = gaps(notes)
    gap_here = [g for g in gap_list if g["before_day"] <= end.isoformat() and g["after_day"] >= (start - timedelta(days=40)).isoformat()]
    spare = defaultdict(list)
    main = next_number([n for n in notes if not n.get("void")] or notes)
    main_book = book_of(main) if main else None
    for n in mine:
        if main_book and abs(book_of(n["note_no"]) - main_book) > 3:
            spare[book_of(n["note_no"])].append(int(n["note_no"]))
    t = totals(mine)
    reasons = []
    if bill:
        reasons.append("ออกบิลงวดนี้แล้ว")
    if today < bill_day:
        reasons.append(f"ออกบิลได้ตั้งแต่ {bill_day.strftime('%d/%m/')}{bill_day.year + 543}")
    if not t["notes"]:
        reasons.append("ยังไม่มีใบส่งของในงวดนี้")
    if dup_here:
        reasons.append("มีเลขที่ซ้ำ")
    if gap_here:
        reasons.append("มีเลขที่ยังไม่ได้กรอก")
    used_bills = [b["bill_no"] for b in bills]
    history = []
    for b in sorted(bills, key=lambda b: b["period"], reverse=True):
        history.append({**{k: b[k] for k in ("id", "period", "bill_no", "iv_no", "bill_date", "notes", "kg_crushed", "kg_block", "amount", "vat",
                                              "total", "source")}, "name": period_name(b["period"])})
    current = {}
    for n in notes:                                           # the periods not billed yet, as they stand (the chart's last bar)
        p = period_of(date.fromisoformat(n["day"]))
        if p not in {b["period"] for b in bills}:
            current.setdefault(p, []).append(n)
    open_rows = [{"period": p, "name": period_name(p), **totals(v), "open": True} for p, v in sorted(current.items(), reverse=True)]
    price = price_on(prices, end.isoformat()) or {}
    return {
        "period": period, "name": period_name(period), "start": start.isoformat(), "end": end.isoformat(), "bill_day": bill_day.isoformat(),
        "today": today.isoformat(), "prev": shift(period, -1), "next": shift(period, 1),
        "price": {"crushed": float(price.get("crushed") or 0), "block": float(price.get("block") or 0)},
        "notes": sorted(mine, key=lambda n: (n["day"], int(n["note_no"]), n["id"]), reverse=True),
        "totals": t, "duplicates": dup_here, "gaps": gap_here, "spare": [{"book": k, "notes": v} for k, v in sorted(spare.items())],
        "next_no": main, "next_label": label(main) if main else "", "last_day": max((n["day"] for n in notes), default=today.isoformat()),
        "bill": bill, "next_bill_no": bill["bill_no"] if bill else next_bill_no(used_bills), "next_iv_no": bill["iv_no"] if bill else next_iv_no(bill_day),
        "can_bill": not reasons, "why_not": reasons,
        "history": open_rows + history,
    }


def _clean(data: dict, prices: list[dict]) -> dict:
    try:
        day = date.fromisoformat(str(data.get("day") or ""))
    except ValueError:
        raise SunfoodError("วันที่ไม่ถูกต้อง")
    if day > _today() + timedelta(days=1):
        raise SunfoodError("วันที่เป็นวันข้างหน้า")
    no = parse_no(data.get("note_no"))
    if not no:
        raise SunfoodError("เลขที่ใบส่งของไม่ถูกต้อง")

    def kg(key, name):
        v = data.get(key)
        t = str(v if v is not None else "").replace(",", "").strip()
        if t == "":
            return None
        try:
            x = float(t)
        except ValueError:
            raise SunfoodError(f"{name} ไม่ใช่ตัวเลข")
        if x < 0 or x > MAX_KG:
            raise SunfoodError(f"{name} ไม่ถูกต้อง")
        return x or None
    void = bool(data.get("void"))
    kc, kb = (None, None) if void else (kg("kg_crushed", "น้ำแข็งบด"), kg("kg_block", "น้ำแข็งก้อน"))
    if not void and not kc and not kb:
        raise SunfoodError("ใส่น้ำหนัก บด หรือ ก้อน อย่างน้อยหนึ่งช่อง")
    p = price_on(prices, day.isoformat())
    if not p:
        raise SunfoodError("ยังไม่มีราคาซันฟู้ด")
    pc, pb = float(p["crushed"]), float(p["block"])
    return {"day": day.isoformat(), "note_no": no, "kg_crushed": kc, "kg_block": kb, "price_crushed": pc, "price_block": pb,
            "amount": note_amount(kc, kb, pc, pb), "void": void, "remark": (str(data.get("remark") or "").strip()[:200] or None)}


def _billed_period(day: str) -> Optional[dict]:
    p = period_of(date.fromisoformat(day))
    rows = supabase.select("sunfood_bills", {"select": "id,bill_no", "period": f"eq.{p}"})
    return rows[0] if rows else None


def _taken(note_no: int, void: bool, but: Optional[int] = None) -> list[dict]:
    """The rows that stop this number being saved (not counting row `but`): for a real note, the real notes already on the number --
    a row marked ยกเลิก carries no delivery and does not hold it; for a ยกเลิก mark, any row at all."""
    q = {"select": "id,day,void", "note_no": f"eq.{int(note_no)}", "order": "day.asc,id.asc"}
    if but is not None:
        q["id"] = f"neq.{int(but)}"
    return [r for r in supabase.select("sunfood_notes", q) if void or not r.get("void")]


def add(data: dict, who: str) -> dict:
    row = _clean(data, _prices())
    if _billed_period(row["day"]) and not row["void"]:            # a number marked ยกเลิก changes no money: it may close an old gap
        raise SunfoodError("งวดนี้ออกบิลแล้ว — เพิ่มไม่ได้")
    same = _taken(row["note_no"], row["void"])
    if same:
        raise SunfoodError(f"เลขที่ {label(row['note_no'])} กรอกแล้ว (วันที่ {_dmy(same[0]['day'])})")
    was_void = [] if row["void"] else _taken(row["note_no"], True)     # the ยกเลิก rows of this number: they stay, the log names them
    row["updated_by"] = who
    out = supabase.insert("sunfood_notes", [row])[0]
    detail = {k: row[k] for k in ("day", "kg_crushed", "kg_block", "amount", "void", "remark")}
    if was_void:
        detail["cancelled_before"] = was_void[0]["day"]
    _log(who, "void" if row["void"] else "add", row["note_no"], detail)
    return out


def update(row_id: int, data: dict, who: str) -> dict:
    old = supabase.select("sunfood_notes", {"select": "*", "id": f"eq.{int(row_id)}"})
    if not old:
        raise SunfoodError("ไม่พบรายการนี้")
    old = old[0]
    if old.get("bill_id"):
        raise SunfoodError("รายการนี้อยู่ในบิลแล้ว — แก้ไม่ได้")
    merged = {**old, **{k: v for k, v in data.items() if k in ("day", "note_no", "kg_crushed", "kg_block", "void", "remark")}}
    row = _clean(merged, _prices())
    if _billed_period(row["day"]):
        raise SunfoodError("งวดนี้ออกบิลแล้ว — ย้ายไปวันนั้นไม่ได้")
    if row["note_no"] != int(old["note_no"]) or (old.get("void") and not row["void"]):     # a new number, or ยกเลิก made a real note
        same = _taken(row["note_no"], row["void"], but=int(row_id))
        if same:
            raise SunfoodError(f"เลขที่ {label(row['note_no'])} กรอกแล้ว (วันที่ {_dmy(same[0]['day'])})")
    row["updated_by"] = who
    row["updated_at"] = datetime.now(timezone.utc).isoformat()
    out = supabase.update("sunfood_notes", {"id": f"eq.{int(row_id)}"}, row)[0]
    _log(who, "edit", row["note_no"], {"before": {k: old.get(k) for k in ("day", "note_no", "kg_crushed", "kg_block", "void")},
                                       "after": {k: row.get(k) for k in ("day", "note_no", "kg_crushed", "kg_block", "void")}})
    return out


def delete(row_id: int, who: str) -> None:
    old = supabase.select("sunfood_notes", {"select": "*", "id": f"eq.{int(row_id)}"})
    if not old:
        return
    if old[0].get("bill_id"):
        raise SunfoodError("รายการนี้อยู่ในบิลแล้ว — ลบไม่ได้")
    supabase.delete("sunfood_notes", {"id": f"eq.{int(row_id)}"})
    _log(who, "delete", old[0]["note_no"], {k: old[0].get(k) for k in ("day", "kg_crushed", "kg_block", "amount", "void")})


def make_bill(period: str, who: str) -> dict:
    """The period's ใบวางบิล and tax invoice: numbers given, the tax invoice booked, the notes locked."""
    v = view(period)
    if not v["can_bill"]:
        raise SunfoodError("ยังออกบิลไม่ได้: " + " · ".join(v["why_not"]))
    start, end, bill_day = period_range(period)
    if supabase.select("tax_invoices", {"select": "id,doc_no", "customer_code": f"eq.{CUSTOMER}", "month": f"eq.{period}", "kind": "eq.invoice"}):
        raise SunfoodError("เดือนนี้มีใบกำกับภาษีซันฟู้ดอยู่แล้ว (พิมพ์ในหน้าใบกำกับภาษี) — ลบอันนั้นก่อน จะได้ไม่นับซ้ำ")
    if supabase.select("tax_invoices", {"select": "id", "doc_no": f"eq.{v['next_iv_no']}"}):
        raise SunfoodError(f"เลขที่ {v['next_iv_no']} มีในใบกำกับภาษีแล้ว")
    notes = [n for n in _all_notes() if start.isoformat() <= n["day"] <= end.isoformat()]
    t = totals(notes)
    kg_note = f"บด {t['kg_crushed']:,.0f} + ก้อน {t['kg_block']:,.0f} กก. · {v['next_bill_no']} ({t['notes']} ใบส่งของ)"
    inv = supabase.insert("tax_invoices", [{"branch": BRANCH, "kind": "invoice", "doc_no": v["next_iv_no"], "doc_date": bill_day.isoformat(),
                                             "month": period, "customer_code": CUSTOMER, "customer_name": CUSTOMER_NAME,
                                             "kg": t["kg_crushed"] + t["kg_block"], "price": None, "amount": t["amount"], "vat": t["vat"],
                                             "total": t["total"], "note": kg_note, "source": "app", "updated_by": who}])[0]
    try:
        bill = supabase.insert("sunfood_bills", [{"period": period, "bill_no": v["next_bill_no"], "iv_no": v["next_iv_no"],
                                                   "bill_date": bill_day.isoformat(), "notes": t["notes"], "kg_crushed": t["kg_crushed"],
                                                   "kg_block": t["kg_block"], "amount": t["amount"], "vat": t["vat"], "total": t["total"],
                                                   "tax_invoice_id": inv["id"], "source": "app", "created_by": who}])[0]
    except supabase.SupabaseError:
        supabase.delete("tax_invoices", {"id": f"eq.{inv['id']}"})
        raise
    ids = [n["id"] for n in notes]
    if ids:
        supabase.update("sunfood_notes", {"id": f"in.({','.join(map(str, ids))})"}, {"bill_id": bill["id"]})
    _log(who, "bill", None, {"period": period, "bill_no": bill["bill_no"], "iv_no": bill["iv_no"], "total": t["total"], "notes": t["notes"]})
    return bill


def undo_bill(bill_id: int, who: str) -> None:
    """The owner takes a bill back (to fix a note and bill again): the tax invoice row goes, the notes open again. Logged."""
    rows = supabase.select("sunfood_bills", {"select": "*", "id": f"eq.{int(bill_id)}"})
    if not rows:
        raise SunfoodError("ไม่พบบิลนี้")
    b = rows[0]
    if b.get("source") != "app":
        raise SunfoodError("บิลจาก Excel เดิม ยกเลิกที่นี่ไม่ได้")
    supabase.update("sunfood_notes", {"bill_id": f"eq.{b['id']}"}, {"bill_id": None})
    supabase.delete("sunfood_bills", {"id": f"eq.{b['id']}"})
    if b.get("tax_invoice_id"):
        supabase.delete("tax_invoices", {"id": f"eq.{b['tax_invoice_id']}"})
    _log(who, "undo_bill", None, {k: b.get(k) for k in ("period", "bill_no", "iv_no", "total")})


# ------------------------------------------------------------------ his two Excel files
TEMPLATES = __import__("pathlib").Path(__file__).resolve().parent / "templates"


def _dmy(iso: str) -> str:
    return f"{iso[8:10]}/{iso[5:7]}/{int(iso[:4]) + 543}"


def _his_date(d: date) -> datetime:
    """A date as his sheets hold it: he types 26/12/69, Excel keeps 1969-12-26 and shows it as "26 ธ.ค. 69"."""
    return datetime(1900 + (d.year + 543) % 100, d.month, d.day)


def bill_workbook(bill: dict, notes: list[dict]) -> bytes:
    """The ใบวางบิล in his own sheet: his heading on every page, two lines a day (บด, ก้อน -- only those the day had) with the note
    numbers, kg and baht, then the totals, VAT, the amount in words and the two signatures. A4, his fonts and widths."""
    from copy import copy

    from openpyxl.worksheet.pagebreak import Break, RowBreak

    from app.bahttext import bahttext
    from app.tax_invoices import _save, _workbook
    wb, ws = _workbook(TEMPLATES / "sunfood_bill.xlsx")
    style = lambda c: (copy(c.font), copy(c.border), copy(c.fill), c.number_format, copy(c.alignment))  # noqa: E731

    def put(cell, st):
        cell.font, cell.border, cell.fill, cell.number_format, cell.alignment = st
    cols = range(1, 6)                                             # A..E is the bill; his side columns (I..AG) were his own sums
    head = {(r, c): (ws.cell(r, c).value, style(ws.cell(r, c))) for r in range(1, 9) for c in cols}
    head_h = {r: ws.row_dimensions[r].height for r in range(1, 9)}
    line = [style(ws.cell(9, c)) for c in cols]
    line_h = ws.row_dimensions[9].height or 18.2
    tail = {(r - 77, c): (ws.cell(r, c).value, style(ws.cell(r, c))) for r in range(77, 86) for c in cols}
    tail_h = {r - 77: ws.row_dimensions[r].height for r in range(77, 86)}
    for m in list(ws.merged_cells.ranges):
        ws.unmerge_cells(str(m))
    ws.delete_rows(1, ws.max_row)
    lines = bill_lines(notes)
    per_page, last_room = 36, 24                                     # his page: 36 lines; his last page holds 24 and the 9 total rows
    pages, rest = [], list(lines)
    while True:
        if len(rest) <= last_room:
            pages.append(rest)
            break
        pages.append(rest[:per_page])
        rest = rest[per_page:]
        if not rest:
            pages.append([])
            break
    r = 1
    data_rows = []
    bill_day = date.fromisoformat(str(bill["bill_date"]))
    for i, page in enumerate(pages):
        top = r
        for (hr, c), (v, st) in head.items():
            cell = ws.cell(top + hr - 1, c)
            cell.value = v
            put(cell, st)
        for hr, h in head_h.items():
            if h:
                ws.row_dimensions[top + hr - 1].height = h
        ws.merge_cells(start_row=top + 3, start_column=1, end_row=top + 3, end_column=3)
        ws.cell(top + 1, 5).value = f"หน้าที่ : {i + 1}/{len(pages)}"
        ws.cell(top + 3, 5).value = bill["bill_no"]
        ws.cell(top + 4, 5).value = _his_date(bill_day)
        r = top + 8
        prev_day = None
        for ln in page:
            d = date.fromisoformat(ln["day"])
            ws.cell(r, 1).value = _his_date(d) if ln["day"] != prev_day else None
            prev_day = ln["day"]
            ws.cell(r, 2).value = ln["text"]
            ws.cell(r, 3).value = ln["kg"]
            ws.cell(r, 4).value = f"=C{r}*{ln['price']}" if ln["price"] is not None else ln["amount"]
            for j, c in enumerate(cols):
                put(ws.cell(r, c), line[j])
            ws.row_dimensions[r].height = line_h
            data_rows.append(r)
            r += 1
        if i < len(pages) - 1:
            ws.row_breaks.append(Break(id=r - 1))
            r += 1
    t = totals(notes)
    base = r
    for (tr, c), (v, st) in tail.items():
        cell = ws.cell(base + tr, c)
        cell.value = v
        put(cell, st)
    for tr, h in tail_h.items():
        if h:
            ws.row_dimensions[base + tr].height = h
    ws.cell(base, 2).value = t["kg_crushed"]
    ws.cell(base + 1, 2).value = t["kg_block"]
    ws.cell(base, 2).number_format = ws.cell(base + 1, 2).number_format = "#,##0"
    spans, a = [], None                                           # the pages' lines as ranges: =SUM(D9:D44)+SUM(D53:D70)
    for i, x in enumerate(data_rows):
        if a is None:
            a = x
        if i == len(data_rows) - 1 or data_rows[i + 1] != x + 1:
            spans.append(f"SUM(D{a}:D{x})")
            a = None
    ws.cell(base, 4).value = "=" + "+".join(spans) if spans else 0
    ws.cell(base + 1, 4).value = f"=D{base}*7%"
    ws.cell(base + 2, 4).value = f"=SUM(D{base}:D{base + 1})"
    ws.cell(base + 2, 1).value = f"({bahttext(t['total'])})"
    ws.merge_cells(start_row=base + 2, start_column=1, end_row=base + 2, end_column=2)
    ws.print_area = f"A1:E{base + 8}"
    ws.page_setup.paperSize = ws.PAPERSIZE_A4
    ws.page_setup.orientation = "portrait"
    ws.sheet_properties.pageSetUpPr.fitToPage = True
    ws.page_setup.fitToWidth, ws.page_setup.fitToHeight = 1, 0
    ws.title = re.sub(r"[\\/*?:\[\]]", "-", bill["bill_no"])[:31]
    return _save(wb)


def iv_workbook(bill: dict) -> bytes:
    """The ใบเสร็จรับเงิน/ใบกำกับภาษี in his own sheet: number, date, kg บด and ก้อน, his prices and sums, the amount in words, and his
    reference line to the ใบวางบิล."""
    from app.bahttext import bahttext
    from app.tax_invoices import _save, _workbook
    wb, ws = _workbook(TEMPLATES / "sunfood_iv.xlsx")
    bill_day = date.fromisoformat(str(bill["bill_date"]))
    prices = price_on(_prices(), bill_day.isoformat()) or {"crushed": 0.6, "block": 0.55}
    ws["F7"] = bill["iv_no"]
    ws["F8"] = _his_date(bill_day)
    ws["C11"] = float(bill["kg_crushed"] or 0)
    ws["C12"] = float(bill["kg_block"] or 0)
    ws["E11"] = float(prices["crushed"])
    ws["E12"] = float(prices["block"])
    ws["A17"] = f"({bahttext(float(bill['total']))})"
    ws["B20"] = f"อ้างอิง: .ใบแจ้งหนี้  {bill['bill_no']}, {bill_day.day} {TH_SHORT[bill_day.month - 1]} {(bill_day.year + 543) % 100:02d}"
    ws.print_area = "A1:F21"
    ws.title = bill["iv_no"][:31]
    return _save(wb)


def bill_file(bill_id: int, kind: str) -> tuple[bytes, str]:
    rows = supabase.select("sunfood_bills", {"select": "*", "id": f"eq.{int(bill_id)}"})
    if not rows:
        raise SunfoodError("ไม่พบบิลนี้")
    b = rows[0]
    name = period_name(b["period"])
    if kind == "iv":
        return iv_workbook(b), f"ใบกำกับภาษี ซันฟู้ด {name} {b['iv_no']}.xlsx"
    if b.get("source") != "app":
        raise SunfoodError("บิลเดือนนี้ทำใน Excel เดิม — ไฟล์อยู่ในเครื่องที่ออฟฟิศ")
    notes = supabase.select_all("sunfood_notes", {"select": "*", "bill_id": f"eq.{b['id']}", "order": "day.asc,note_no.asc"})
    return bill_workbook(b, notes), f"ใบวางบิล ซันฟู้ด {name} {b['bill_no']}.xlsx"
