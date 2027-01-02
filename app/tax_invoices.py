"""ใบกำกับภาษี แก่งคอย: every tax invoice and credit note Kaeng Khoi issues, typed by the bookkeeper (owner, 16 Nov 2026) -- the app version
of the Google Sheet "สรุปใบกำกับภาษี แก่งคอย" (one tab per month: number, customer, kg, price per kg, amount, VAT 7%, total).

The customer comes from the invoice number, as the sheet's formula did: SRI-2569-10001 (five digits after the year) is CP ซิลเลอร์;
otherwise the first two digits after the year are the customer's code (SRI-2569-0710001 -> 07 CPF ศูนย์จำหน่าย; IV-2569-0510001 -> 05
ซิลเวอร์ฟาร์ม; SRI-2568-18-06008 -> 18 นครหลวงคอนกรีต; IV-2569-0210 -> 02 ซันฟู้ด). From 2 Jan 2027 (owner: "one number for all cps",
CP allows it) the CP places share ONE run: customers given the same number_format (tax_invoice_customers) draw from one count, so a number
of that shape no longer tells the customer -- the row's customer_code does, and it must be chosen. The price per kg is the customer's price on the
invoice's month (tax_invoice_prices, from a date). ซันฟู้ด is billed as one total a month (done on another website): its amount is typed,
not kg x price. A credit note (ใบลดหนี้, CN2569/010) takes money off a customer's month.

Amounts: amount (before VAT) = kg x price, VAT = 7 % of it, total = amount + VAT -- each to the satang. Credit notes are stored as positive
figures and subtracted in the summaries."""
import re
from collections import defaultdict
from datetime import date, datetime, timezone
from typing import Optional

from app import supabase

BRANCH = "แก่งคอย"
VAT_RATE = 0.07
PRIMARY = "P"              # the code of the invoices with five digits after the year (CP ซิลเลอร์)
MAX_MONEY = 100_000_000


class TaxInvoiceError(Exception):
    pass


# ------------------------------------------------------------------ numbers (pure)
_INV = re.compile(r"(SRI|IV)\s*-\s*(\d{4})\s*-\s*(\d+)(?:\s*-\s*(\d+))?", re.I)
_CN = re.compile(r"CN\s*(\d{4})\s*/\s*(\d+)", re.I)


def parse_number(text: str) -> Optional[dict]:
    """'เลขที่   SRI-2569-0710001' -> {doc_no: 'SRI-2569-0710001', kind: 'invoice', code: '07', series: 'SRI-2569-07', seq: 10001, width: 5}.
    A credit note 'CN2569/010' -> kind 'credit_note' (no code). None when it is neither."""
    t = (text or "").replace("เลขที่", " ").strip()
    m = _CN.search(t)
    if m:
        return {"doc_no": f"CN{m.group(1)}/{m.group(2)}", "kind": "credit_note", "code": None, "series": f"CN{m.group(1)}/",
                "seq": int(m.group(2)), "width": len(m.group(2))}
    m = _INV.search(t)
    if not m:
        return None
    pre, year, a, b = m.group(1).upper(), m.group(2), m.group(3), m.group(4)
    if b is not None:                                  # SRI-2568-18-06008: the code written between dashes
        return {"doc_no": f"{pre}-{year}-{a}-{b}", "kind": "invoice", "code": a[:2], "series": f"{pre}-{year}-{a}-", "seq": int(b), "width": len(b)}
    doc_no = f"{pre}-{year}-{a}"
    if len(a) == 5:
        return {"doc_no": doc_no, "kind": "invoice", "code": PRIMARY, "series": f"{pre}-{year}-", "seq": int(a), "width": 5}
    return {"doc_no": doc_no, "kind": "invoice", "code": a[:2], "series": f"{pre}-{year}-{a[:2]}", "seq": int(a[2:]) if len(a) > 2 else 0,
            "width": max(len(a) - 2, 0)}


def next_number(doc_no: str) -> str:
    """The number after this one, same width: SRI-2569-0710001 -> SRI-2569-0710002, CN2569/010 -> CN2569/011."""
    p = parse_number(doc_no)
    if not p or not p["width"]:
        return ""
    return f"{p['series']}{str(p['seq'] + 1).zfill(p['width'])}"


def run_codes(customers: dict, code: Optional[str]) -> list[str]:
    """The customers that share this customer's number run: every customer with the same number_format (itself included). One code when
    the run is its own. The CP places share SRI-{be}-{mm}{seq:03d} (owner, 2 Jan 2027)."""
    fmt = (customers.get(code) or {}).get("number_format")
    if not fmt:
        return [code] if code in customers else []
    return [c for c, row in customers.items() if row.get("number_format") == fmt]


def money(x) -> float:
    return round(float(x or 0) + 1e-9, 2)


def compute(kg, price, amount=None) -> dict:
    """kg x price (or a typed amount) -> amount, VAT, total, to the satang."""
    if amount is None:
        amount = float(kg or 0) * float(price or 0)
    a = money(amount)
    v = a * VAT_RATE
    # the total as the bill prints it (her Excel adds the unrounded VAT, then shows two decimals): 7,119.60 + 498.372 = 7,617.97
    return {"amount": a, "vat": money(v), "total": money(a + v)}


def price_on(prices: list[dict], code: Optional[str], on: str) -> Optional[float]:
    """The customer's price per kg on a day (ISO): the latest price whose from_date is on or before it."""
    best = None
    for p in prices:
        if p["code"] == code and str(p["from_date"]) <= on and (best is None or str(p["from_date"]) > str(best["from_date"])):
            best = p
    return float(best["price"]) if best else None


def _num(v, label: str, *, allow_none: bool = True) -> Optional[float]:
    if v is None or str(v).strip() == "":
        if allow_none:
            return None
        raise TaxInvoiceError(f"กรุณาใส่{label}")
    try:
        n = float(str(v).replace(",", "").strip())
    except ValueError:
        raise TaxInvoiceError(f"{label}: \"{v}\" ไม่ใช่ตัวเลข")
    if n < 0 or n > MAX_MONEY:
        raise TaxInvoiceError(f"{label}: ตัวเลขไม่ถูกต้อง")
    return n


def clean(data: dict, customers: dict, prices: list[dict]) -> dict:
    """What the page sent -> a row to save. The number decides the kind and (if not chosen) the customer; kg x price unless the customer
    is billed by total (ซันฟู้ด) or the amount was typed (a credit note without kg)."""
    p = parse_number(str(data.get("doc_no") or ""))
    if not p:
        raise TaxInvoiceError("เลขที่ไม่ถูกต้อง — เช่น SRI-2569-10001, IV-2569-0510001 หรือ CN2569/010")
    month = str(data.get("month") or "")
    doc_date = str(data.get("doc_date") or "") or None
    if doc_date:
        try:
            date.fromisoformat(doc_date)
        except ValueError:
            raise TaxInvoiceError("วันที่ไม่ถูกต้อง")
        month = doc_date[:7]
    if not re.fullmatch(r"20\d\d-(0[1-9]|1[0-2])", month):
        raise TaxInvoiceError("กรุณาใส่วันที่ (หรือเดือน) ของใบนี้")
    code = str(data.get("customer_code") or "")
    if not code and p["kind"] == "invoice" and len(run_codes(customers, p["code"])) > 1:
        raise TaxInvoiceError("กรุณาเลือกลูกค้า — เลขที่นี้ใช้ร่วมกันหลายลูกค้า")        # a shared run: the number alone cannot say whose bill it is
    code = code or p["code"]
    if code and code not in customers:
        raise TaxInvoiceError(f"ไม่รู้จักรหัสลูกค้า {code} — เพิ่มลูกค้ารหัสนี้ก่อน (หัวข้อ ลูกค้าและราคา)")
    if p["kind"] == "invoice" and not code:
        raise TaxInvoiceError("กรุณาเลือกลูกค้า")
    cust = customers.get(code) or {}
    kg = _num(data.get("kg"), "น้ำหนัก")
    bags = _num(data.get("bags"), "จำนวนก้อน / กระสอบ")
    if p["kind"] == "invoice" and cust.get("entry") == "bags" and cust.get("kg_per_bag") and bags is not None and kg is None:
        kg = bags * float(cust["kg_per_bag"])                    # ศูนย์จำหน่าย 90 ก้อน x 65 = 5,850 kg; โกลบอล 140 กระสอบ x 25 = 3,500 kg
        # (kg typed off the ใบชั่งน้ำหนัก wins; the ก้อน still go in รายการ)
    price = _num(data.get("price"), "ราคาต่อกิโลกรัม")
    typed = _num(data.get("amount"), "ยอดก่อน VAT")
    by_total = cust.get("mode") == "total"
    if by_total or (p["kind"] == "credit_note" and typed is not None and kg is None):
        if typed is None:
            raise TaxInvoiceError("กรุณาใส่ยอดก่อน VAT")
        sums = compute(None, None, typed)
    else:
        if kg is None:
            raise TaxInvoiceError("กรุณาใส่น้ำหนัก (กก.)")
        if price is None:
            price = price_on(prices, code, doc_date or f"{month}-01")
        if price is None:
            raise TaxInvoiceError(f"ยังไม่มีราคาของ {cust.get('name') or code} — ใส่ราคาต่อกิโลกรัม")
        sums = compute(kg, price)
    return {"branch": BRANCH, "kind": p["kind"], "doc_no": p["doc_no"], "doc_date": doc_date, "month": month, "customer_code": code or None,
            "customer_name": cust.get("name") or str(data.get("customer_name") or "").strip() or None,
            "kg": kg, "price": price if not by_total else None, **sums, "note": (str(data.get("note") or "").strip() or None),
            "item": (item_text(cust, bags if bags is not None else ((kg / float(cust["kg_per_bag"])) if kg and cust.get("kg_per_bag") else None),
                               str(data.get("item") or "").strip()) if p["kind"] == "invoice" else (str(data.get("item") or "").strip() or None)),
            "ticket_no": (str(data.get("ticket_no") or "").strip()[:40] or None)}


def summarize(rows: list[dict], customers: dict) -> dict:
    """A month's figures: tiles, per customer (credit notes taken off), duplicates and gaps in the numbering."""
    by: dict = defaultdict(lambda: {"invoices": 0, "credit_notes": 0, "kg": 0.0, "amount": 0.0, "vat": 0.0, "total": 0.0})
    for r in rows:
        k = r.get("customer_code") or "?"
        s = by[k]
        sign = -1 if r["kind"] == "credit_note" else 1
        s["credit_notes" if sign < 0 else "invoices"] += 1
        s["kg"] += sign * float(r.get("kg") or 0)
        for f in ("amount", "vat", "total"):
            s[f] += sign * float(r.get(f) or 0)
    order = {c: i for i, c in enumerate(customers)}
    per = [{"code": k, "name": (customers.get(k) or {}).get("name") or (next((r["customer_name"] for r in rows if (r.get("customer_code") or "?") == k and r.get("customer_name")), None) or "ไม่ระบุลูกค้า"),
            **{f: (money(v) if isinstance(v, float) else v) for f, v in s.items()}} for k, s in by.items()]
    per.sort(key=lambda x: (order.get(x["code"], 999), x["code"]))
    tot = {f: money(sum(x[f] for x in per)) for f in ("kg", "amount", "vat", "total")}
    tot.update(invoices=sum(x["invoices"] for x in per), credit_notes=sum(x["credit_notes"] for x in per))
    seen, dups = defaultdict(int), []
    series = defaultdict(list)
    for r in rows:
        seen[r["doc_no"]] += 1
        p = parse_number(r["doc_no"])
        if p and p["width"]:
            series[p["series"]].append(p)
    dups = sorted(n for n, c in seen.items() if c > 1)
    gaps = []
    for ser, ps in series.items():
        nums = sorted({p["seq"] for p in ps})
        missing = [n for n in range(nums[0], nums[-1] + 1) if n not in set(nums)] if len(nums) > 1 else []
        if missing and len(missing) <= 30:
            w = ps[0]["width"]
            gaps.append({"series": ser, "missing": [f"{ser}{str(n).zfill(w)}" for n in missing]})
    return {"totals": tot, "customers": per, "duplicates": dups, "gaps": gaps}


# ------------------------------------------------------------------ database
# ------------------------------------------------------------------ the log (owner, 1 Jan 2027)
# December's โรงหมู bill was cancelled and made again twice in one afternoon, a line deleted and another retyped, and its number changed with
# it: nothing said who or what the old values were. Every change on this page now leaves a row in tax_invoice_log (schema_v157): who, when,
# what, the paper concerned, and the old and new values. Rows are only added, never changed; only the owner reads them.
LOG_LINE = ("day", "note_no", "item", "bags", "kg", "price", "amount")
LOG_DOC = ("doc_no", "doc_date", "month", "customer_code", "kg", "price", "amount", "vat", "total", "item", "note", "weighed_kg", "delivery_note")


def _same(a, b) -> bool:
    if a is None or b is None:
        return a is None and b is None
    try:
        return abs(float(a) - float(b)) < 1e-9
    except (TypeError, ValueError):
        return str(a) == str(b)


def _facts(row: Optional[dict], keys: tuple) -> dict:
    return {k: row[k] for k in keys if row and row.get(k) is not None}


def _diff(old: dict, new: dict, keys: tuple) -> tuple[dict, dict]:
    changed = [k for k in keys if not _same(old.get(k), new.get(k))]
    return {k: old.get(k) for k in changed}, {k: new.get(k) for k in changed}


def _log(who: str, action: str, *, doc: Optional[dict] = None, line: Optional[dict] = None, old: Optional[dict] = None, new: Optional[dict] = None,
         code: Optional[str] = None) -> None:
    """One row of the log. `doc` = the ใบวางบิล / ใบกำกับภาษี / ใบลดหนี้ concerned, `line` = the delivery line. Never stops the work."""
    row = {"who": who or None, "action": action, "customer_code": code or (doc or {}).get("customer_code") or (line or {}).get("customer_code"),
           "month": (doc or {}).get("month") or (str((line or {}).get("day") or "")[:7] or None), "doc_no": (doc or {}).get("doc_no"),
           "invoice_id": (doc or {}).get("id"), "line_id": (line or {}).get("id"), "line_day": (line or {}).get("day"),
           "line_note": (line or {}).get("note_no"), "old": old or None, "new": new or None}
    try:
        supabase.insert("tax_invoice_log", [row])
    except supabase.SupabaseError:              # the log must not stop the work; the change itself is saved
        pass


def log_view(month: str, to: Optional[str] = None, limit: int = 500) -> dict:
    """The log of the papers of a month (or months), newest first. The owner's alone (the route checks)."""
    for m in (month, to or month):
        if not re.fullmatch(r"20\d\d-(0[1-9]|1[0-2])", m or ""):
            raise TaxInvoiceError("เดือนไม่ถูกต้อง")
    if to and to < month:
        month, to = to, month
    rows = supabase.select("tax_invoice_log", {"select": "*", "month": f"gte.{month}", "and": f"(month.lte.{to or month})", "order": "id.desc",
                                               "limit": str(int(limit))})
    return {"month": month, "to": to or month, "rows": rows, "limit": limit}


def _customers() -> dict:
    return {c["code"]: c for c in supabase.select_all("tax_invoice_customers", {"select": "*", "order": "sort.asc,code.asc"})}


def _prices() -> list[dict]:
    return supabase.select_all("tax_invoice_prices", {"select": "id,code,price,from_date,note", "order": "from_date.asc,id.asc"})


def _rows(month: str, to: Optional[str] = None) -> list[dict]:
    if to and to != month:
        return supabase.select_all("tax_invoices", {"select": "*", "branch": f"eq.{BRANCH}", "month": f"gte.{month}", "and": f"(month.lte.{to})",
                                                    "order": "month.asc,doc_no.asc,id.asc"})
    return supabase.select_all("tax_invoices", {"select": "*", "branch": f"eq.{BRANCH}", "month": f"eq.{month}", "order": "doc_no.asc,id.asc"})


def months() -> list[str]:
    seen = {r["month"] for r in supabase.select_all("tax_invoices", {"select": "month", "branch": f"eq.{BRANCH}", "order": "month.asc"})}
    return sorted(seen)


def monthly_ids(rows: list[dict]) -> list[int]:
    """The ใบวางบิล among these rows that the app can print: a monthly customer's bill (her monthly_<code>.xlsx) made from deliveries. One
    typed by hand or brought in from the old sheet has no deliveries and no file. The list gives these a print box (owner, 25 Dec 2026)."""
    ids = [r["id"] for r in rows if r.get("kind") == "invoice" and r.get("customer_code") and template(r["customer_code"], "monthly")]
    found = set()
    for i in range(0, len(ids), 100):
        found |= {d["invoice_id"] for d in supabase.select_all("tax_invoice_deliveries", {
            "select": "invoice_id", "invoice_id": f"in.({','.join(str(int(x)) for x in ids[i:i + 100])})", "order": "id.asc"})}
    return [i for i in ids if i in found]


def monthly_line_counts(ids: list[int]) -> dict:
    """{ใบวางบิล id: how many delivery lines are on it} -- the list's "27 รายการ" button (owner, 1 Jan 2027)."""
    out: dict = defaultdict(int)
    for i in range(0, len(ids), 100):
        for d in supabase.select_all("tax_invoice_deliveries", {"select": "invoice_id", "invoice_id": f"in.({','.join(str(int(x)) for x in ids[i:i + 100])})",
                                                                "order": "id.asc"}):
            out[d["invoice_id"]] += 1
    return dict(out)


def view(month: str, to: Optional[str] = None) -> dict:
    """A month (or months `month`..`to`) of invoices: the rows, the summary by customer and its checks, the customers and their prices."""
    for m in (month, to or month):
        if not re.fullmatch(r"20\d\d-(0[1-9]|1[0-2])", m or ""):
            raise TaxInvoiceError("เดือนไม่ถูกต้อง")
    if to and to < month:
        month, to = to, month
    customers, prices = _customers(), _prices()
    rows = _rows(month, to)
    summary = summarize(rows, customers)
    elsewhere = defaultdict(list)                       # numbers also in a month outside the view
    if not to or to == month:
        mine = {r["doc_no"] for r in rows}
        for r in supabase.select_all("tax_invoices", {"select": "doc_no,month", "branch": f"eq.{BRANCH}", "month": f"neq.{month}", "order": "id.asc"}):
            if r["doc_no"] in mine:
                elsewhere[r["doc_no"]].append(r["month"])
    summary["other_months"] = [{"doc_no": n, "months": sorted(set(ms))} for n, ms in sorted(elsewhere.items())]
    last = max(rows, key=lambda r: r.get("created_at") or "", default=None)
    m_ids = monthly_ids(rows)
    return {"month": month, "to": to or month, "months": months(), "rows": rows, "summary": summary,
            "customers": list(customers.values()), "prices": prices, "monthly_ids": m_ids,
            "monthly_lines": monthly_line_counts(m_ids) if m_ids else {},
            "templates": {c: {"bill": bool(template(c)), "monthly": bool(template(c, "monthly")), "tax": bool(template(c, "tax"))} for c in customers},
            "last": last and {"doc_no": last["doc_no"], "next": next_number(last["doc_no"]), "doc_date": last.get("doc_date")}}


def add(data: dict, who: str) -> dict:
    row = clean(data, _customers(), _prices())
    row["updated_by"] = who
    if not data.get("allow_duplicate") and supabase.select("tax_invoices", {"select": "id", "branch": f"eq.{BRANCH}", "doc_no": f"eq.{row['doc_no']}"}):
        raise TaxInvoiceError(f"เลขที่ {row['doc_no']} มีอยู่แล้ว")
    made = supabase.insert("tax_invoices", [row])[0]
    _log(who, "doc_add", doc=made, new=_facts(made, LOG_DOC))
    return made


def update(row_id: int, data: dict, who: str) -> dict:
    old = supabase.select("tax_invoices", {"select": "*", "id": f"eq.{int(row_id)}"})
    if not old:
        raise TaxInvoiceError("ไม่พบรายการนี้")
    new = _update(old, data, who)
    was, now = _diff(old[0], new, LOG_DOC)
    if was or now:
        _log(who, "doc_edit", doc={**new, "doc_no": old[0]["doc_no"], "month": old[0]["month"]}, old=was, new=now)
    return new


def _update(old: list, data: dict, who: str) -> dict:
    row_id = old[0]["id"]
    if old[0]["kind"] == "credit_note" and _cn_bills(old[0]["id"]):
        return _update_cn(old[0], data, who)                # made from its bills: only the number, the date and the reason are typed
    if old[0]["kind"] == "invoice" and _monthly_lines(old[0]["id"]):
        return _update_monthly(old[0], data, who)           # made from its deliveries: only the number and the date are typed
    row = clean({**old[0], **data}, _customers(), _prices())
    if row["doc_no"] != old[0]["doc_no"] and supabase.select("tax_invoices", {"select": "id", "branch": f"eq.{BRANCH}", "doc_no": f"eq.{row['doc_no']}"}):
        raise TaxInvoiceError(f"เลขที่ {row['doc_no']} มีอยู่แล้ว")
    if old[0].get("cn_id") and bill_changed(old[0], row):
        raise TaxInvoiceError("บิลนี้อยู่ในใบลดหนี้แล้ว — ยกเลิกใบลดหนี้ก่อนแก้น้ำหนัก ราคา หรือลูกค้า")
    row.update(updated_by=who, updated_at=datetime.now(timezone.utc).isoformat())
    return supabase.update("tax_invoices", {"id": f"eq.{int(row_id)}"}, row)[0]


def delete(row_id: int, who: str = "") -> None:
    old = supabase.select("tax_invoices", {"select": "*", "id": f"eq.{int(row_id)}"})
    if old and old[0].get("cn_id"):
        raise TaxInvoiceError("บิลนี้อยู่ในใบลดหนี้แล้ว — ยกเลิกใบลดหนี้ก่อนลบ")
    lines = _monthly_lines(row_id) if old and old[0].get("kind") == "invoice" else []
    supabase.delete("tax_invoices", {"id": f"eq.{int(row_id)}"})      # a ใบลดหนี้: its bills are free again (cn_id is set null by the database)
    if old:                                                            # a ใบวางบิล: its deliveries are open again (invoice_id set null)
        _log(who, "bill_cancel" if lines else "doc_delete", doc=old[0], old={**_facts(old[0], LOG_DOC), **({"lines": len(lines)} if lines else {})})


def save_customer(data: dict) -> dict:
    code = str(data.get("code") or "").strip().upper()
    if not re.fullmatch(r"P|\d{2}", code):
        raise TaxInvoiceError("รหัสลูกค้า = เลข 2 หลักหลังปีในเลขที่ใบกำกับ (เช่น 07)")
    name = str(data.get("name") or "").strip()
    if not name:
        raise TaxInvoiceError("กรุณาใส่ชื่อลูกค้า")
    mode = "total" if data.get("mode") == "total" else "kg"
    row = {"code": code, "name": name, "mode": mode, "unit": str(data.get("unit") or "กก.").strip()[:20] or "กก.",
           "sort": int(data.get("sort") or 50), "active": data.get("active") is not False}
    return supabase.insert("tax_invoice_customers", [row], on_conflict="code")[0]


def add_price(data: dict, who: str = "") -> dict:
    code = str(data.get("code") or "")
    if code not in _customers():
        raise TaxInvoiceError("ไม่รู้จักลูกค้านี้")
    price = _num(data.get("price"), "ราคา", allow_none=False)
    try:
        frm = date.fromisoformat(str(data.get("from_date") or "")).isoformat()
    except ValueError:
        raise TaxInvoiceError("กรุณาใส่วันที่เริ่มใช้ราคา")
    made = supabase.insert("tax_invoice_prices", [{"code": code, "price": price, "from_date": frm, "note": str(data.get("note") or "").strip() or None}])[0]
    _log(who, "price_add", code=code, doc={"month": str(frm)[:7]}, new={"price": price, "from_date": frm})
    return made


def delete_price(price_id: int, who: str = "") -> None:
    old = supabase.select("tax_invoice_prices", {"select": "*", "id": f"eq.{int(price_id)}"})
    supabase.delete("tax_invoice_prices", {"id": f"eq.{int(price_id)}"})
    if old:
        _log(who, "price_delete", code=old[0].get("code"), doc={"month": str(old[0].get("from_date") or "")[:7] or None},
             old={"price": old[0].get("price"), "from_date": old[0].get("from_date")})


def book() -> dict:
    """{calendar month: {"cp" | "cpf_other": amount before VAT}} -- what acc_cp_invoice.read_book gives from the sheet, from the app."""
    from app.acc_cp_invoice import invoice_channel
    out: dict = defaultdict(lambda: defaultdict(float))
    for r in supabase.select_all("tax_invoices", {"select": "month,kind,customer_name,amount", "branch": f"eq.{BRANCH}", "order": "id.asc"}):
        name = r.get("customer_name") or ""
        ch = invoice_channel(("ใบลดหนี้" + name) if r["kind"] == "credit_note" else name)
        if ch:
            out[r["month"]][ch] += (-1 if r["kind"] == "credit_note" else 1) * float(r["amount"] or 0)
    return {m: dict(v) for m, v in out.items()}


# ------------------------------------------------------------------ the next number, and the Excel bills (16 Nov 2026)
def format_number(fmt: str, day: date, seq: int) -> str:
    """'SRI-{be}-{mm}{seq:03d}' on 16/11/2026, 153 -> 'SRI-2569-11153'."""
    return fmt.format(be=day.year + 543, mm=f"{day.month:02d}", seq=seq)


def next_for(cust: dict, day: date, used: list[str]) -> Optional[str]:
    """The number the next bill of this customer on this day gets: one after the highest of this month's (or, for customers whose count
    runs on through the year, of all of its numbers in that series), skipping none. `used` = the numbers so far of this customer and of
    every customer sharing its run (run_codes)."""
    fmt = cust.get("number_format")
    if not fmt:
        return None
    if "{seq" not in fmt:
        return format_number(fmt, day, 0)
    head = fmt.split("{seq")[0]
    width = int(re.search(r"\{seq:0(\d)d\}", fmt).group(1)) if re.search(r"\{seq:0(\d)d\}", fmt) else 3
    if cust.get("seq_monthly"):
        prefix = format_number(head, day, 0)                       # this month's series: SRI-2569-11
        seqs = [int(n[len(prefix):]) for n in used if n.startswith(prefix) and n[len(prefix):].isdigit() and len(n) - len(prefix) == width]
    else:
        prefix = format_number(head.split("{mm}")[0], day, 0)      # the year's series, whatever the month: SRI-2569-06
        seqs = [int(n[-width:]) for n in used if n.startswith(prefix) and n[-width:].isdigit()]
    return format_number(fmt, day, (max(seqs) if seqs else 0) + 1)


def next_number_for(code: str, day_text: str) -> dict:
    customers = _customers()
    cust = customers.get(code)
    if not cust:
        raise TaxInvoiceError("ไม่รู้จักลูกค้านี้")
    try:
        day = date.fromisoformat(day_text)
    except ValueError:
        raise TaxInvoiceError("วันที่ไม่ถูกต้อง")
    return {"code": code, "doc_no": next_for(cust, day, _used(customers, code))}


def _used(customers: dict, code: str) -> list[str]:
    """Every invoice number already given in this customer's run (its own and those of the customers sharing the run)."""
    codes = run_codes(customers, code) or [code]
    return [r["doc_no"] for r in supabase.select_all("tax_invoices", {"select": "doc_no", "branch": f"eq.{BRANCH}", "customer_code": f"in.({','.join(codes)})",
                                                                     "kind": "eq.invoice", "order": "id.asc"})]


TEMPLATES = __import__("pathlib").Path(__file__).resolve().parent / "templates"
TH_MONTHS = ["มกราคม", "กุมภาพันธ์", "มีนาคม", "เมษายน", "พฤษภาคม", "มิถุนายน", "กรกฎาคม", "สิงหาคม", "กันยายน", "ตุลาคม", "พฤศจิกายน", "ธันวาคม"]
TH_SHORT = ["ม.ค.", "ก.พ.", "มี.ค.", "เม.ย.", "พ.ค.", "มิ.ย.", "ก.ค.", "ส.ค.", "ก.ย.", "ต.ค.", "พ.ย.", "ธ.ค."]


def template(code: str, kind: str = "bill"):
    """Her own Excel for this customer: bill_<code>.xlsx (one bill), monthly_<code>.xlsx (the month's ใบวางบิล) or monthly_tax_<code>.xlsx
    (kind "tax": the one-line ใบเสร็จรับเงิน / ใบกำกับภาษี that goes with a ใบวางบิล); None when there is none (ซันฟู้ด -- done by the owner's
    father -- and the occasional customers are typed only)."""
    f = TEMPLATES / f"{ {'bill': 'bill', 'tax': 'monthly_tax'}.get(kind, 'monthly') }_{code}.xlsx"
    return f if f.exists() else None


def item_text(cust: dict, bags=None, chosen: str = "") -> Optional[str]:
    """What goes in รายการ: the chosen item (CP: 200 / 100 ก้อน), or the customer's wording with the number of bags filled in."""
    if chosen:
        return chosen
    fmt = cust.get("item_format")
    if fmt:
        n = "" if bags is None else (int(float(bags)) if float(bags) == int(float(bags)) else bags)
        return fmt.replace("{bags}", str(n))
    items = cust.get("items") or []
    return items[0] if items else None


def sheet_title(doc_no: str, code: Optional[str] = None) -> str:
    """The tab name the bookkeeper used: SRI-2569-11152 -> CPF01-11152-2026, SRI-2569-0711022 -> CPF0711022-2026. A number of the shared
    run that is another place's bill carries that place's code: SRI-2570-01008 of 07 -> CPF07-01008-2027."""
    m = re.fullmatch(r"SRI-(\d{4})-(\d+)", doc_no)
    if m:
        tail, year = m.group(2), int(m.group(1)) - 543
        if len(tail) == 5:
            return f"CPF{code if code and code != PRIMARY else '01'}-{tail}-{year}"
        return f"CPF{tail}-{year}"
    return re.sub(r"[\\/*?:\[\]]", "-", doc_no)[:31]


def _workbook(path):
    import openpyxl
    wb = openpyxl.load_workbook(path)
    for n in list(wb.defined_names):
        if n.startswith("_xlfn"):
            del wb.defined_names[n]
    return wb, wb.worksheets[0]


_REF = re.compile(r"\$?([A-Z]{1,3})\$?(\d+)")


def _evaluate(ws) -> None:
    """Her sums and VAT written as numbers (16 Nov 2026): a downloaded file opens in Excel's Protected View, which does not calculate --
    the amounts were blank. The formulas are the simple ones of her sheets (=C10*E10, =SUM(I5:I31), =I32*7%); anything else is left."""
    from openpyxl.utils import column_index_from_string
    cache, busy = {}, set()

    def val(coord):
        if coord in cache:
            return cache[coord]
        if coord in busy:
            raise ValueError("loop")
        v = ws[coord].value
        if isinstance(v, str) and v.startswith("="):
            busy.add(coord)
            v = calc(v[1:])
            busy.discard(coord)
        cache[coord] = v
        return v

    def num(v):
        return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else 0.0

    def calc(expr):
        def rng(m):
            c0, r0, c1, r1 = m.group(1), int(m.group(2)), m.group(3), int(m.group(4))
            total = 0.0
            for ci in range(column_index_from_string(c0), column_index_from_string(c1) + 1):
                for r in range(r0, r1 + 1):
                    total += num(val(f"{ws.cell(r, ci).column_letter}{r}"))
            return repr(total)
        e = re.sub(r"SUM\(\$?([A-Z]{1,3})\$?(\d+):\$?([A-Z]{1,3})\$?(\d+)\)", rng, expr.upper())
        e = _REF.sub(lambda m: repr(num(val(f"{m.group(1)}{m.group(2)}"))), e).replace("%", "/100")
        if not re.fullmatch(r"[0-9eE.+\-*/() ]+", e):
            raise ValueError("not a sum")
        return eval(e, {"__builtins__": {}}, {})          # digits and + - * / ( ) only (checked just above)

    from decimal import ROUND_HALF_UP, Decimal
    for row in ws.iter_rows():
        for cell in row:
            if isinstance(cell.value, str) and cell.value.startswith("="):
                try:
                    v = val(cell.coordinate)
                except Exception:                            # noqa: BLE001 -- not one of her simple sums: keep the formula
                    continue
                # to the satang, as it prints (83.47499999 -> 83.48): the stored figure, the printed one and the words agree
                cell.value = float(Decimal(repr(v)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)) if isinstance(v, float) else v


def _excel_safe(data: bytes) -> bytes:
    """Excel (not LibreOffice) calls a file damaged, "repairs" it and drops the column widths, when a cell format points at a style that
    is not there -- her bills, converted from .xls, point at style 15 of 6. Point those at the plain style."""
    import io
    import zipfile
    src = zipfile.ZipFile(io.BytesIO(data))
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for item in src.infolist():
            body = src.read(item.filename)
            if item.filename == "xl/styles.xml":
                xml = body.decode("utf-8")
                parts = {}
                for tag in ("fonts", "fills", "borders", "cellStyleXfs"):
                    m = re.search(rf"<{tag}\b[^>]*>(.*?)</{tag}>", xml, re.S)
                    child = {"fonts": "font", "fills": "fill", "borders": "border", "cellStyleXfs": "xf"}[tag]
                    parts[tag] = len(re.findall(rf"<{child}\b", m.group(1))) if m else 0
                m = re.search(r"(<cellXfs\b[^>]*>)(.*?)(</cellXfs>)", xml, re.S)
                if m:
                    def fix(x):
                        tag = x.group(0)
                        for attr, limit in (("xfId", parts["cellStyleXfs"]), ("fontId", parts["fonts"]), ("fillId", parts["fills"]), ("borderId", parts["borders"])):
                            tag = re.sub(rf'{attr}="(\d+)"', lambda a: f'{attr}="{a.group(1) if int(a.group(1)) < max(limit, 1) else 0}"', tag)
                        return tag
                    xml = xml[:m.start(2)] + re.sub(r"<xf\b[^>]*>", fix, m.group(2)) + xml[m.end(2):]
                body = xml.encode("utf-8")
            z.writestr(item, body)
    return out.getvalue()


def _save(wb) -> bytes:
    import io
    for ws in wb.worksheets:
        _evaluate(ws)
    for v in wb.views:                                         # her workbook had many tabs: "first tab shown" = 1 is past the only one,
        v.firstSheet = 0                                       # which Excel (not LibreOffice) treats as damage
        v.activeTab = 0
    wb.calculation.fullCalcOnLoad = True
    buf = io.BytesIO()
    wb.save(buf)
    return _excel_safe(buf.getvalue())


def _month_end(month: str) -> date:
    import datetime as _dt
    y, m = int(month[:4]), int(month[5:7])
    return date(y + (m == 12), m % 12 + 1, 1) - _dt.timedelta(days=1)


BILL_LAST_COL, BILL_ROWS = "F", 18          # the bill box: A1:F18 (ผู้รับเงิน/ผู้ขาย is row 18)
# The EPSON LQ-310's 9 x 5.5" paper is the driver's paper no. 167 -- what her own bill files carry and what Excel saved when the owner
# picked 9x5.5 (17 Nov 2026). The templates came through LibreOffice as A4 (9); with 167 the file opens on 9 x 5.5 for that printer.
BILL_PAPER = 167


def bills_workbook(rows: list[dict], path) -> bytes:
    """The bills as her Excel file, all on ONE tab (owner, 16 Nov 2026: one print prints them all): her own bill (same page set-up, fonts,
    columns, margins, print area width and centring -- so it lands on the 9 x 5.5" paper exactly where it does now) repeated down the
    sheet, one bill per printed page (a page break after each). Only the number, the date, the item, the kg and the price change -- and
    the amount in words (BAHTTEXT's text)."""
    from copy import copy
    from openpyxl.formula.translate import Translator
    from openpyxl.utils import column_index_from_string
    from openpyxl.worksheet.pagebreak import Break
    from app.bahttext import bahttext
    wb, ws = _workbook(path)
    # The bill is A1:F18. Her print area (A1:M20) is wider and taller than the 9 x 5.5" page: Excel printed each bill plus a blank page
    # (rows 19-20 below it) and a blank page for G-M beside it -- 13 bills gave 52 pages (owner, 17 Nov 2026). So the file prints A-F,
    # 18 rows a bill, a page break after each: one bill = one page.
    last_col, block = BILL_LAST_COL, BILL_ROWS
    ncol = column_index_from_string(last_col)
    snap = {(r, c): (ws.cell(r, c).value, copy(ws.cell(r, c).font), copy(ws.cell(r, c).border), copy(ws.cell(r, c).fill),
                     ws.cell(r, c).number_format, copy(ws.cell(r, c).alignment), copy(ws.cell(r, c).protection))
            for r in range(1, block + 1) for c in range(1, ncol + 1)}
    heights = {r: ws.row_dimensions[r].height for r in range(1, block + 1)}
    merges = [(mg.min_row, mg.min_col, mg.max_row, mg.max_col) for mg in ws.merged_cells.ranges if mg.max_row <= block]
    bills = sorted(rows, key=lambda x: x["doc_no"])
    for k, r in enumerate(bills):
        off = k * block
        if k:                                                    # her bill again, under the last one
            for (rr, c), (v, font, border, fill, fmt, align, prot) in snap.items():
                cell = ws.cell(rr + off, c)
                if isinstance(v, str) and v.startswith("="):
                    v = Translator(v, origin=f"{cell.column_letter}{rr}").translate_formula(f"{cell.column_letter}{rr + off}")
                cell.value = v
                cell.font, cell.border, cell.fill, cell.number_format, cell.alignment, cell.protection = font, border, fill, fmt, align, prot
            for rr, h in heights.items():
                ws.row_dimensions[rr + off].height = h
            for r0, c0, r1, c1 in merges:
                ws.merge_cells(start_row=r0 + off, start_column=c0, end_row=r1 + off, end_column=c1)
            ws.row_breaks.append(Break(id=off))                 # each bill starts a new page
        d = date.fromisoformat(r["doc_date"])
        ws[f"E{6 + off}"] = f"เลขที่   {r['doc_no']}"
        ws[f"E{7 + off}"] = f"วันที่  {d.day:02d}/{d.month:02d}/{d.year + 543}"
        ws[f"B{10 + off}"] = r.get("item") or snap[(10, 2)][0]
        ws[f"C{10 + off}"] = float(r["kg"])
        ws[f"E{10 + off}"] = float(r["price"])
        ws[f"A{15 + off}"] = f"({bahttext(r['total'])})"
        for extra in (11, 12):                                  # her two spare item lines: =C11*E11 of nothing -- left empty, not a 0
            if not ws[f"C{extra + off}"].value:
                ws[f"F{extra + off}"] = None
    first, last = bills[0]["doc_no"], bills[-1]["doc_no"]
    code = bills[0].get("customer_code")
    ws.title = sheet_title(first, code) if len(bills) == 1 else (sheet_title(first, code) + "-" + last[-3:])[:31]
    ws.print_area = f"A1:{last_col}{block * len(bills)}"
    ws.page_setup.paperSize = BILL_PAPER
    return _save(wb)


def bills_file(ids: list[int]) -> tuple[bytes, str]:
    if not ids:
        raise TaxInvoiceError("ยังไม่ได้เลือกบิล")
    rows = []
    for i in range(0, len(ids), 100):
        rows += supabase.select_all("tax_invoices", {"select": "*", "id": f"in.({','.join(str(int(x)) for x in ids[i:i + 100])})", "order": "id.asc"})
    codes = {r.get("customer_code") for r in rows}
    if len(codes) != 1:
        raise TaxInvoiceError("ทำไฟล์บิลได้ทีละลูกค้า")
    code = codes.pop()
    path = template(code)
    if not path:
        raise TaxInvoiceError("ลูกค้านี้ไม่มีแบบฟอร์มบิลในโปรแกรม")
    bad = [r["doc_no"] for r in rows if r["kind"] != "invoice" or not r.get("doc_date") or r.get("kg") is None or r.get("price") is None]
    if bad:
        raise TaxInvoiceError(f"ทำไฟล์บิลได้เฉพาะใบกำกับที่มีวันที่ น้ำหนัก และราคา — {', '.join(bad[:5])}")
    if len(rows) > 400:
        raise TaxInvoiceError("เลือกได้ครั้งละไม่เกิน 400 บิล")
    name = (_customers().get(code) or {}).get("name") or code
    days = sorted({r["doc_date"] for r in rows})
    return bills_workbook(rows, path), f"บิล {name} {days[0]}" + (f" ถึง {days[-1]}" if len(days) > 1 else "") + ".xlsx"


# ------------------------------------------------------------------ the day's summary for CP (owner, 2 Jan 2027)
# The CP places share one number run, so each place's own numbers jump. Every day each place gets a sheet of its own bills that also says
# which numbers of the day went elsewhere, so CP can see nothing of theirs is missing. Owner: "dont include internal ways we do it like
# GPS or line just tell them the necessary details only" -- the sheet carries what is on the bills and nothing about how we check; the
# other numbers are "issued to other customers", never named (ซันฟู้ด is in the run too). Only a number that really has a bill is
# listed. Format approved on the sample of 2 Jan 2027: A4 upright, Sarabun, white, one tab per place, column heads on every page.
DAILY_COMPANY = "บริษัท สระบุรีวารีเทพ จำกัด สาขาที่ 2 (แก่งคอย)"
DAILY_FONT, DAILY_SIZE = "Sarabun", 13


def qty_text(item) -> str:
    """'น้ำแข็งซอง 200 ก้อน (ไก่ชิ้นส่วน)' -> '200 ก้อน'; 'น้ำแข็งซองบด  จำนวน 90  กระสอบ' -> '90 กระสอบ'; '' when the item names no count."""
    m = re.search(r"(\d[\d,]*)\s*(ก้อน|กระสอบ)", str(item or ""))
    return f"{m.group(1)} {m.group(2)}" if m else ""


def _in_shared_shape(doc_no: str) -> bool:
    p = parse_number(doc_no)
    return bool(p and p["kind"] == "invoice" and p["code"] == PRIMARY)


def _tails(numbers: list[str]) -> str:
    """The numbers that went elsewhere, short: SRI-2570-01088, -01092, -01093 -> '088, 092 ถึง 093' (the whole numbers when they do not
    share the month's head)."""
    if not numbers:
        return ""
    head = numbers[0][:-3]
    if not all(n.startswith(head) and n[len(head):].isdigit() and len(n) == len(head) + 3 for n in numbers):
        return ", ".join(numbers)
    seqs, out, start = sorted(int(n[-3:]) for n in numbers), [], None
    for k, n in enumerate(seqs):
        start = n if start is None else start
        if k + 1 == len(seqs) or seqs[k + 1] != n + 1:
            out.append(f"{start:03d}" if start == n else f"{start:03d} ถึง {n:03d}")
            start = None
    return ", ".join(out)


def daily_sheets(day: str, rows: list[dict], customers: dict) -> list[dict]:
    """One sheet per CP place billed per delivery that has a bill on this day: its bills in number order, the day's first and last number
    of the shared run, and the run's numbers of the day that are on someone else's bill. `rows` = the day's invoices."""
    run = run_codes(customers, PRIMARY) or [PRIMARY]
    mine = [r for r in rows if r.get("kind") == "invoice" and r.get("doc_date") == day and r.get("customer_code") in run]
    shared = sorted(r["doc_no"] for r in mine if _in_shared_shape(r["doc_no"]))
    out = []
    for code in run:
        cust = customers.get(code) or {}
        bills = sorted((r for r in mine if r["customer_code"] == code), key=lambda r: r["doc_no"])
        if not bills or cust.get("billing") != "per_bill":
            continue
        own = {b["doc_no"] for b in bills}
        prices = {float(b["price"]) for b in bills if b.get("price") is not None}
        out.append({"code": code, "name": cust.get("name") or code, "price": prices.pop() if len(prices) == 1 else None,
                    "bills": [{"doc_no": b["doc_no"], "ticket_no": b.get("ticket_no") or "", "qty": qty_text(b.get("item")),
                               "kg": float(b.get("kg") or 0), "amount": float(b.get("amount") or 0), "vat": float(b.get("vat") or 0),
                               "total": float(b.get("total") or 0)} for b in bills],
                    "first": shared[0] if shared else None, "last": shared[-1] if shared else None,
                    "others": [n for n in shared if n not in own]})
    return out


def daily_workbook(day: date, sheets: list[dict]) -> bytes:
    import io
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Border, Font, Side
    from openpyxl.utils import get_column_letter
    from openpyxl.worksheet.page import PageMargins
    thin = Side(style="thin", color="000000")
    box = Border(left=thin, right=thin, top=thin, bottom=thin)
    size = DAILY_SIZE
    font = lambda bold=False, sz=size: Font(name=DAILY_FONT, size=sz, bold=bold, color="000000")  # noqa: E731
    day_text = f"{day.day} {TH_SHORT[day.month - 1]} {day.year + 543}"
    wb = Workbook()
    wb.remove(wb.active)
    for sh in sheets:
        ticket = any(b["ticket_no"] for b in sh["bills"])              # the ใบชั่ง column only when a bill of the day carries one
        cols = [("ลำดับ", 8, "center", None), ("เลขที่ใบกำกับภาษี", 26, "center", None)]
        if ticket:
            cols.append(("เลขที่ใบชั่ง", 18, "center", None))
        cols += [("จำนวน", 18, "center", None), ("น้ำหนัก (กก.)", 18, "right", "#,##0"), ("มูลค่าสินค้า", 19, "right", "#,##0.00"),
                 ("ภาษีมูลค่าเพิ่ม", 19, "right", "#,##0.00"), ("รวมเงิน", 19, "right", "#,##0.00")]
        n = len(cols)
        ws = wb.create_sheet(re.sub(r"[\\/*?:\[\]]", "-", sh["name"])[:31])

        def line(r, text, bold=False, sz=size, h=26):
            ws.merge_cells(start_row=r, start_column=1, end_row=r, end_column=n)
            c = ws.cell(r, 1, text)
            c.font, c.alignment = font(bold, sz), Alignment(horizontal="left", vertical="center", wrap_text=True)
            ws.row_dimensions[r].height = h

        def row(r, values, bold=False):
            for i, v in enumerate(values):
                c = ws.cell(r, i + 1, v)
                c.font, c.border = font(bold), box
                c.alignment = Alignment(horizontal=cols[i][2], vertical="center", indent=1 if cols[i][2] == "right" else 0)
                if cols[i][3] and v != "":
                    c.number_format = cols[i][3]
            ws.row_dimensions[r].height = 26

        for i, (_, width, _, _) in enumerate(cols):
            ws.column_dimensions[get_column_letter(i + 1)].width = width
        line(1, f"{DAILY_COMPANY}     สรุปใบกำกับภาษีประจำวัน", True, 15, 30)
        line(2, f"ลูกค้า {sh['name']}          วันที่ {day_text}" + (f"          ราคา {sh['price']:.2f} บาท/กก." if sh["price"] is not None else ""), True, size, 27)
        for i, (head, _, _, _) in enumerate(cols):
            c = ws.cell(3, i + 1, head)
            c.font, c.border, c.alignment = font(True), box, Alignment(horizontal="center", vertical="center")
        ws.row_dimensions[3].height = 27
        r = 4
        for k, b in enumerate(sh["bills"], 1):
            row(r, [k, b["doc_no"]] + ([b["ticket_no"]] if ticket else []) + [b["qty"], b["kg"], b["amount"], b["vat"], b["total"]])
            r += 1
        lead = n - 4
        row(r, [f"รวม {len(sh['bills'])} ใบ"] + [""] * (lead - 1) + [money(sum(b[f] for b in sh["bills"])) for f in ("kg", "amount", "vat", "total")], bold=True)
        ws.merge_cells(start_row=r, start_column=1, end_row=r, end_column=lead)
        ws.cell(r, 1).alignment = Alignment(horizontal="center", vertical="center")
        r += 2
        if sh["first"]:
            line(r, f"เลขที่ใบกำกับภาษีของวันนี้ทั้งหมด {sh['first']} ถึง {sh['last']}")
            r += 1
        if sh["others"]:
            line(r, f"เลขที่ที่ไม่อยู่ในใบนี้ ออกให้ลูกค้ารายอื่น {len(sh['others'])} เลข: {_tails(sh['others'])}")
            r += 1
        r += 2
        half = n // 2
        for c0, c1, who in ((1, half, "ผู้ส่งเอกสาร"), (n - half + 1, n, "ผู้ตรวจรับ")):
            for rr, text in ((r, "." * 34), (r + 1, who)):
                ws.merge_cells(start_row=rr, start_column=c0, end_row=rr, end_column=c1)
                c = ws.cell(rr, c0, text)
                c.font, c.alignment = font(), Alignment(horizontal="center", vertical="center")
                ws.row_dimensions[rr].height = 26
        ws.page_setup.paperSize, ws.page_setup.orientation = 9, "portrait"          # A4
        ws.page_margins = PageMargins(left=0.25, right=0.25, top=0.3, bottom=0.25, header=0, footer=0)
        ws.print_options.horizontalCentered = True
        ws.print_title_rows = "1:3"                                                 # a long day: the heads again on the next page
        ws.sheet_properties.pageSetUpPr.fitToPage = True
        ws.page_setup.fitToWidth, ws.page_setup.fitToHeight = 1, 0
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def daily_file(day_text: str) -> tuple[bytes, str]:
    """The day's summary for CP as an Excel file: one tab per CP place that has a bill that day."""
    try:
        day = date.fromisoformat(str(day_text or ""))
    except ValueError:
        raise TaxInvoiceError("วันที่ไม่ถูกต้อง")
    rows = supabase.select_all("tax_invoices", {"select": "doc_no,doc_date,kind,customer_code,kg,price,amount,vat,total,item,ticket_no",
                                                "branch": f"eq.{BRANCH}", "kind": "eq.invoice", "doc_date": f"eq.{day.isoformat()}",
                                                "order": "doc_no.asc"})
    sheets = daily_sheets(day.isoformat(), rows, _customers())
    if not sheets:
        raise TaxInvoiceError(f"ไม่มีบิล CP วันที่ {day.day:02d}/{day.month:02d}/{day.year + 543}")
    return daily_workbook(day, sheets), f"สรุปใบกำกับภาษี CP {day.isoformat()}.xlsx"


# ------------------------------------------------------------------ the monthly customers: deliveries, and the month's ใบวางบิล
def clean_delivery(data: dict, cust: dict, prices: list[dict]) -> dict:
    try:
        day = date.fromisoformat(str(data.get("day") or ""))
    except ValueError:
        raise TaxInvoiceError("วันที่ไม่ถูกต้อง")
    bags = _num(data.get("bags"), "จำนวนกระสอบ")
    kg = _num(data.get("kg"), "น้ำหนัก")
    if cust.get("entry") == "bags" and cust.get("kg_per_bag"):
        if bags is None:
            raise TaxInvoiceError("กรุณาใส่จำนวนกระสอบ")
        kg = bags * float(cust["kg_per_bag"])
    if not kg:
        raise TaxInvoiceError("กรุณาใส่น้ำหนัก (กก.)")
    price = _num(data.get("price"), "ราคา") or price_on(prices, cust["code"], day.isoformat())
    if price is None:
        raise TaxInvoiceError(f"ยังไม่มีราคาของ {cust['name']}")
    return {"customer_code": cust["code"], "day": day.isoformat(), "note_no": (str(data.get("note_no") or "").strip()[:40] or None),
            "item": item_text(cust, bags, str(data.get("item") or "").strip()), "bags": bags, "kg": kg, "price": price,
            "amount": money(kg * price)}


def next_note(notes: list) -> str:
    """The delivery note after the last one: 4733/236628 -> 4733/236629."""
    for n in reversed(notes):
        m = re.fullmatch(r"(.*?)(\d+)", n or "")
        if m:
            return f"{m.group(1)}{str(int(m.group(2)) + 1).zfill(len(m.group(2)))}"
    return ""


def deliveries(code: str, month: str) -> dict:
    """A monthly customer's deliveries not yet on a ใบวางบิล (any month) and those on this month's, with the next delivery-note number."""
    cust = _customers().get(code)
    if not cust or cust.get("billing") != "monthly":
        raise TaxInvoiceError("ลูกค้านี้ไม่ได้วางบิลรายเดือน")
    if not re.fullmatch(r"20\d\d-(0[1-9]|1[0-2])", month or ""):
        raise TaxInvoiceError("เดือนไม่ถูกต้อง")
    rows = supabase.select_all("tax_invoice_deliveries", {"select": "*", "customer_code": f"eq.{code}", "order": "day.asc,id.asc"})
    bill = supabase.select("tax_invoices", {"select": "id,doc_no,doc_date,kg,amount,vat,total", "customer_code": f"eq.{code}", "month": f"eq.{month}",
                                            "kind": "eq.invoice", "order": "id.asc"})
    bill_ids = {b["id"] for b in bill}
    return {"code": code, "month": month, "open": [r for r in rows if not r.get("invoice_id")],
            "billed": [r for r in rows if r.get("invoice_id") in bill_ids], "bill": bill[0] if bill else None,
            "next_note": next_note([r.get("note_no") for r in rows])}


def add_delivery(data: dict, who: str) -> dict:
    cust = _customers().get(str(data.get("customer_code") or ""))
    if not cust or cust.get("billing") != "monthly":
        raise TaxInvoiceError("ลูกค้านี้ไม่ได้วางบิลรายเดือน")
    row = clean_delivery(data, cust, _prices())
    row["updated_by"] = who
    made = supabase.insert("tax_invoice_deliveries", [row])[0]
    _log(who, "line_add", line=made, new=_facts(made, LOG_LINE))
    return made


def update_delivery(row_id: int, data: dict, who: str) -> dict:
    old = supabase.select("tax_invoice_deliveries", {"select": "*", "id": f"eq.{int(row_id)}"})
    if not old:
        raise TaxInvoiceError("ไม่พบรายการนี้")
    if old[0].get("invoice_id"):
        raise TaxInvoiceError("รายการนี้อยู่ในใบวางบิลแล้ว — ยกเลิกใบวางบิลก่อนแก้")
    cust = _customers()[old[0]["customer_code"]]
    row = clean_delivery({**old[0], **data}, cust, _prices())
    row["updated_by"] = who
    new = supabase.update("tax_invoice_deliveries", {"id": f"eq.{int(row_id)}"}, row)[0]
    was, now = _diff(old[0], new, LOG_LINE)
    if was or now:
        _log(who, "line_edit", line=old[0], old=was, new=now)
    return new


def delete_delivery(row_id: int, who: str = "") -> None:
    old = supabase.select("tax_invoice_deliveries", {"select": "*", "id": f"eq.{int(row_id)}"})
    if old and old[0].get("invoice_id"):
        raise TaxInvoiceError("รายการนี้อยู่ในใบวางบิลแล้ว — ยกเลิกใบวางบิลก่อนลบ")
    supabase.delete("tax_invoice_deliveries", {"id": f"eq.{int(row_id)}"})
    if old:
        _log(who, "line_delete", line=old[0], old=_facts(old[0], LOG_LINE))


def make_monthly(code: str, month: str, delivery_ids: list, who: str) -> dict:
    """The month's ใบวางบิล: one tax invoice (the next number) for these deliveries, which are then on it."""
    customers = _customers()
    cust = customers.get(code)
    if not cust or cust.get("billing") != "monthly":
        raise TaxInvoiceError("ลูกค้านี้ไม่ได้วางบิลรายเดือน")
    if not re.fullmatch(r"20\d\d-(0[1-9]|1[0-2])", month or ""):
        raise TaxInvoiceError("เดือนไม่ถูกต้อง")
    if supabase.select("tax_invoices", {"select": "id", "customer_code": f"eq.{code}", "month": f"eq.{month}", "kind": "eq.invoice"}):
        raise TaxInvoiceError("เดือนนี้มีใบวางบิลแล้ว")
    ids = [int(x) for x in delivery_ids or []]
    if not ids:
        raise TaxInvoiceError("ยังไม่ได้เลือกรายการส่งของ")
    rows = supabase.select_all("tax_invoice_deliveries", {"select": "*", "id": f"in.({','.join(map(str, ids))})", "order": "day.asc,id.asc"})
    if len(rows) != len(set(ids)) or any(r["customer_code"] != code or r.get("invoice_id") for r in rows):
        raise TaxInvoiceError("มีรายการที่อยู่ในใบวางบิลอื่นแล้ว หรือไม่ใช่ของลูกค้านี้ — โหลดหน้าใหม่แล้วลองอีกครั้ง")
    last = _month_end(month)
    doc_no = next_for(cust, last, _used(customers, code))
    inv = supabase.insert("tax_invoices", [{"branch": BRANCH, "kind": "invoice", "doc_no": doc_no, "doc_date": last.isoformat(), "month": month,
                                             "customer_code": code, "customer_name": cust["name"], **monthly_sums(rows),
                                             "item": cust.get("item_format"), "source": "app", "updated_by": who}])[0]
    supabase.update("tax_invoice_deliveries", {"id": f"in.({','.join(map(str, ids))})"}, {"invoice_id": inv["id"]})
    _log(who, "bill_make", doc=inv, new={**_facts(inv, LOG_DOC), "lines": len(rows)})
    return inv


def undo_monthly(invoice_id: int, who: str = "") -> None:
    """Take a ใบวางบิล back (its deliveries become open again) -- to fix a delivery and make it again."""
    old = supabase.select("tax_invoices", {"select": "*", "id": f"eq.{int(invoice_id)}"})
    lines = _monthly_lines(invoice_id)
    supabase.update("tax_invoice_deliveries", {"invoice_id": f"eq.{int(invoice_id)}"}, {"invoice_id": None})
    supabase.delete("tax_invoices", {"id": f"eq.{int(invoice_id)}"})
    if old:
        _log(who, "bill_cancel", doc=old[0], old={**_facts(old[0], LOG_DOC), "lines": len(lines)})


def shift_formula(f, data_end_old: int, data_end_new: int, block_from: int, delta: int):
    """A totals-row formula of her sheet, moved: the data range ends on the new last row; a cell of the totals block moves with it.
    '=SUM(E5:E31)' -> '=SUM(E5:E20)'; '=J32*7%' (J32 in the block) -> '=J21*7%'."""
    if not isinstance(f, str) or not f.startswith("="):
        return f
    f = re.sub(rf"(:\$?[A-Z]+\$?){data_end_old}(?!\d)", lambda m: f"{m.group(1)}{data_end_new}", f)
    return re.sub(r"(?<![A-Z$])(\$?[A-Z]{1,2}\$?)(\d+)(?!\d)",
                  lambda m: f"{m.group(1)}{int(m.group(2)) + delta}" if int(m.group(2)) >= block_from else m.group(0), f)


def monthly_workbook(inv: dict, rows: list[dict], path) -> bytes:
    """The month's ใบวางบิล in her own sheet: the heading and number, then one row per delivery (her row 5's look and formulas), then her
    totals / VAT / net rows and the signatures, moved to sit right under the last delivery. Dates are written as she types them (year 25xx)."""
    import datetime as _dt
    from copy import copy
    from openpyxl.formula.translate import Translator
    wb, ws = _workbook(path)
    first = 5
    end_old = max(r for r in range(first, ws.max_row + 1) if hasattr(ws.cell(r, 2).value, "year"))
    max_col = max(ws.max_column, 10)
    style = lambda c: (copy(c.font), copy(c.border), copy(c.fill), c.number_format, copy(c.alignment))  # noqa: E731
    proto = [(ws.cell(first, c).value, style(ws.cell(first, c))) for c in range(1, max_col + 1)]
    proto_last = [style(ws.cell(end_old, c)) for c in range(1, max_col + 1)]       # her last row closes the table (its bottom line)
    proto_h = ws.row_dimensions[first].height
    tail_from, tail_to = end_old + 1, ws.max_row
    tail = {(r - tail_from, c): (ws.cell(r, c).value, style(ws.cell(r, c))) for r in range(tail_from, tail_to + 1) for c in range(1, max_col + 1)}
    tail_h = {r - tail_from: ws.row_dimensions[r].height for r in range(tail_from, tail_to + 1)}
    tail_merges = [(m.min_row, m.min_col, m.max_row, m.max_col) for m in list(ws.merged_cells.ranges) if m.min_row >= tail_from]
    for m in list(ws.merged_cells.ranges):
        if m.min_row >= first:
            ws.unmerge_cells(str(m))
    for r in range(first, tail_to + 1):
        for c in range(1, max_col + 1):
            ws.cell(r, c).value = None
    end_new = first + len(rows) - 1
    delta = end_new - end_old

    def put(cell, st):
        cell.font, cell.border, cell.fill, cell.number_format, cell.alignment = st
    for i, d in enumerate(rows):
        r = first + i
        day = date.fromisoformat(d["day"])
        vals = {1: i + 1, 2: _dt.datetime(day.year + 543, day.month, day.day), 3: d.get("note_no"), 4: d.get("item"),
                5: float(d["bags"]) if d.get("bags") is not None else None, 6: float(d["kg"]), 8: float(d["price"])}
        for c in range(1, max_col + 1):
            v0, st = proto[c - 1]
            cell = ws.cell(r, c)
            put(cell, proto_last[c - 1] if i == len(rows) - 1 else st)
            col = cell.column_letter
            if isinstance(v0, str) and v0.startswith("="):             # her formulas: kg = bags x 20, amount = kg x price
                cell.value = Translator(v0, origin=f"{col}{first}").translate_formula(f"{col}{r}")
            elif c in vals:
                cell.value = vals[c]
            else:
                cell.value = v0 if c == 7 else None                     # the unit (Kg)
        ws.row_dimensions[r].height = proto_h
    for (dr, c), (v, st) in tail.items():
        cell = ws.cell(end_new + 1 + dr, c)
        cell.value = shift_formula(v, end_old, end_new, tail_from, delta)
        put(cell, st)
    for dr, h in tail_h.items():
        ws.row_dimensions[end_new + 1 + dr].height = h
    for r0, c0, r1, c1 in tail_merges:
        ws.merge_cells(start_row=r0 + delta, start_column=c0, end_row=r1 + delta, end_column=c1)
    for r in range(end_new + 1 + (tail_to - tail_from) + 1, ws.max_row + 1):
        for c in range(1, max_col + 1):
            ws.cell(r, c).value = None
    last = _month_end(inv["month"])
    y, mo = last.year, last.month
    ws["B2"] = f"ใบวางบิล การจัดส่ง-น้ำแข็ง  วันที่ 1-{last.day} {TH_MONTHS[mo - 1]}  {y + 543}"
    if ws["H2"].value:
        ws["H2"] = f"เลขที่ใบวางบิล : {inv['doc_no']}"
    area = (ws.print_area or "").split("!")[-1].replace("$", "")
    m = re.fullmatch(r"([A-Z]+)1:([A-Z]+)(\d+)", area)
    ws.title = f"1-{last.day} {TH_SHORT[mo - 1]}{y + 543}"
    ws.print_area = f"A1:{m.group(2)}{int(m.group(3)) + delta}" if m else None
    return _save(wb)


def monthly_file(invoice_id: int) -> tuple[bytes, str]:
    inv = supabase.select("tax_invoices", {"select": "*", "id": f"eq.{int(invoice_id)}"})
    if not inv:
        raise TaxInvoiceError("ไม่พบใบวางบิล")
    inv = inv[0]
    path = template(inv["customer_code"], "monthly")
    if not path:
        raise TaxInvoiceError("ลูกค้านี้ไม่มีแบบฟอร์มใบวางบิลในโปรแกรม")
    rows = supabase.select_all("tax_invoice_deliveries", {"select": "*", "invoice_id": f"eq.{inv['id']}", "order": "day.asc,id.asc"})
    if not rows:
        raise TaxInvoiceError("ใบวางบิลนี้ไม่มีรายการส่งของ")
    return monthly_workbook(inv, rows, path), f"ใบวางบิล {inv.get('customer_name') or ''} {inv['month']}.xlsx"


# ------------------------------------------------------------------ a ใบวางบิล's lines, edited one by one in the list (owner, 1 Jan 2027)
# The owner opened December's โรงหมู bill in the list and found one row with no way to see or fix its 27 deliveries short of ยกเลิกใบวางบิล
# (which gives the bill a new number). Now the row opens: each line has its own แก้ไข, stays on the same ใบวางบิล and number, and the bill's
# kg and money follow. A changed line makes the printed paper out of date, so the bill's พิมพ์แล้ว is cleared.
def _monthly_lines(invoice_id: int) -> list[dict]:
    return supabase.select_all("tax_invoice_deliveries", {"select": "*", "invoice_id": f"eq.{int(invoice_id)}", "order": "day.asc,id.asc"})


def _monthly_invoice(invoice_id: int) -> dict:
    inv = supabase.select("tax_invoices", {"select": "*", "id": f"eq.{int(invoice_id)}"})
    if not inv or inv[0].get("kind") != "invoice":
        raise TaxInvoiceError("ไม่พบใบวางบิล")
    return inv[0]


def monthly_sums(rows: list[dict]) -> dict:
    """What a ใบวางบิล carries, from its lines: kg, the price (None when the lines differ), money, and the note with the count."""
    prices = {float(r["price"]) for r in rows}
    return {"kg": sum(float(r["kg"]) for r in rows), "price": prices.pop() if len(prices) == 1 else None,
            **compute(None, None, sum(float(r["amount"]) for r in rows)), "note": f"ใบวางบิล {len(rows)} รายการส่งของ"}


def monthly_lines(invoice_id: int) -> dict:
    inv = _monthly_invoice(invoice_id)
    return {"invoice": inv, "lines": _monthly_lines(inv["id"])}


def _resum_monthly(invoice_id: int, who: str) -> dict:
    rows = _monthly_lines(invoice_id)
    inv = supabase.update("tax_invoices", {"id": f"eq.{int(invoice_id)}"},
                          {**monthly_sums(rows), "printed_at": None, "updated_by": who, "updated_at": datetime.now(timezone.utc).isoformat()})[0]
    return {"invoice": inv, "lines": rows}


def _billed_line(row_id: int) -> dict:
    old = supabase.select("tax_invoice_deliveries", {"select": "*", "id": f"eq.{int(row_id)}"})
    if not old:
        raise TaxInvoiceError("ไม่พบรายการนี้")
    if not old[0].get("invoice_id"):
        raise TaxInvoiceError("รายการนี้ยังไม่อยู่ในใบวางบิล — แก้ที่ช่องออกบิลด้านบน")
    return old[0]


def update_monthly_line(row_id: int, data: dict, who: str) -> dict:
    """One line of a ใบวางบิล changed (day, เลขที่บิลส่งของ, กระสอบ / kg, price); the bill's sums follow. -> {invoice, lines}."""
    old = _billed_line(row_id)
    inv = _monthly_invoice(old["invoice_id"])
    if inv.get("cn_id"):
        raise TaxInvoiceError("บิลนี้อยู่ในใบลดหนี้แล้ว — ยกเลิกใบลดหนี้ก่อนแก้")
    cust = _customers()[old["customer_code"]]
    keep = {k: old.get(k) for k in ("day", "note_no", "item", "bags", "kg", "price")}
    row = clean_delivery({**keep, **{k: v for k, v in (data or {}).items() if k in keep}}, cust, _prices())
    row["updated_by"] = who
    supabase.update("tax_invoice_deliveries", {"id": f"eq.{int(row_id)}"}, row)
    was, now = _diff(old, row, LOG_LINE)
    if was or now:
        _log(who, "line_edit", doc=inv, line=old, old=was, new=now)
    return _resum_monthly(inv["id"], who)


def delete_monthly_line(row_id: int, who: str) -> dict:
    """One line taken off a ใบวางบิล and deleted (typed twice); the bill's sums follow. The last line cannot go: that is ยกเลิกใบวางบิล."""
    old = _billed_line(row_id)
    inv = _monthly_invoice(old["invoice_id"])
    if inv.get("cn_id"):
        raise TaxInvoiceError("บิลนี้อยู่ในใบลดหนี้แล้ว — ยกเลิกใบลดหนี้ก่อนลบ")
    if len(_monthly_lines(inv["id"])) <= 1:
        raise TaxInvoiceError("ใบวางบิลต้องมีอย่างน้อย 1 รายการ — ถ้าไม่ใช้ใบนี้แล้วให้กด ยกเลิกใบวางบิล")
    supabase.delete("tax_invoice_deliveries", {"id": f"eq.{int(row_id)}"})
    _log(who, "line_delete", doc=inv, line=old, old=_facts(old, LOG_LINE))
    return _resum_monthly(inv["id"], who)


def _update_monthly(old: dict, data: dict, who: str) -> dict:
    """A ใบวางบิล made from deliveries, edited in the list: its number and date. Its kg and money stay what its lines give; its month stays
    the month it was made for."""
    p = parse_number(str(data.get("doc_no") or old["doc_no"]))
    if not p or p["kind"] != "invoice":
        raise TaxInvoiceError("เลขที่ไม่ถูกต้อง — เช่น SRI-2569-1012012")
    doc_date = str(data.get("doc_date") or old.get("doc_date") or "")
    try:
        date.fromisoformat(doc_date)
    except ValueError:
        raise TaxInvoiceError("วันที่ไม่ถูกต้อง")
    if p["doc_no"] != old["doc_no"] and supabase.select("tax_invoices", {"select": "id", "branch": f"eq.{BRANCH}", "doc_no": f"eq.{p['doc_no']}"}):
        raise TaxInvoiceError(f"เลขที่ {p['doc_no']} มีอยู่แล้ว")
    changed = p["doc_no"] != old["doc_no"] or doc_date != (old.get("doc_date") or "")
    return supabase.update("tax_invoices", {"id": f"eq.{int(old['id'])}"},
                           {"doc_no": p["doc_no"], "doc_date": doc_date, **({"printed_at": None} if changed else {}),
                            "updated_by": who, "updated_at": datetime.now(timezone.utc).isoformat()})[0]


# ------------------------------------------------------------------ the one-line ใบเสร็จรับเงิน / ใบกำกับภาษี of a ใบวางบิล (โรงหมู; owner, 1 Jan 2027)
# โรงหมู gets two papers a month: the ใบวางบิล (a row per delivery) and a tax invoice with ONE line for the month, same number, dated the
# month's last day. The office typed the second by hand (November's: SRI-2569-1011011, "น้ำแข็งหลอดบด จำนวน 14850 กระสอบ", 297,000 Kg x 0.65).
# monthly_tax_<code>.xlsx is that paper (bill_03's form with โรงหมู's name, on A4 as the office prints it).
TAX_PAPER = 9                                   # A4


def _bags_text(n: float) -> str:
    return str(int(n)) if float(n) == int(n) else f"{n:g}"


def monthly_tax_workbook(inv: dict, rows: list[dict], path, cust: Optional[dict] = None) -> bytes:
    from app.bahttext import bahttext
    sums = monthly_sums(rows)
    if sums["price"] is None:
        raise TaxInvoiceError("รายการส่งของในใบวางบิลนี้ราคาไม่เท่ากัน — ทำใบกำกับภาษีบรรทัดเดียวไม่ได้")
    wb, ws = _workbook(path)
    d = date.fromisoformat(inv["doc_date"])
    item = (cust or {}).get("item_format") or inv.get("item") or rows[0].get("item") or ""
    if all(r.get("bags") is not None for r in rows):
        item = f"{item} จำนวน {_bags_text(sum(float(r['bags']) for r in rows))} กระสอบ"
    ws["E6"] = f"เลขที่   {inv['doc_no']}"
    ws["E7"] = f"วันที่ {d.day:02d}/{d.month:02d}/{d.year + 543}"
    ws["B10"] = item
    ws["C10"] = sums["kg"]
    ws["E10"] = sums["price"]
    ws["F10"] = ws["F13"] = sums["amount"]                  # as the list and the ใบวางบิล carry them, not worked out again
    ws["F14"], ws["F15"] = sums["vat"], sums["total"]
    ws["F11"] = ws["F12"] = None
    ws["A15"] = f"({bahttext(sums['total'])})"
    ws.title = sheet_title(inv["doc_no"])
    ws.print_area = f"A1:{BILL_LAST_COL}{BILL_ROWS}"
    ws.page_setup.paperSize = TAX_PAPER
    return _save(wb)


def monthly_tax_file(invoice_id: int) -> tuple[bytes, str]:
    inv = _monthly_invoice(invoice_id)
    path = template(inv.get("customer_code") or "", "tax")
    if not path:
        raise TaxInvoiceError("ลูกค้านี้ไม่มีแบบฟอร์มใบกำกับภาษีรายเดือนในโปรแกรม")
    if not inv.get("doc_date"):
        raise TaxInvoiceError("ใบวางบิลนี้ยังไม่มีวันที่")
    rows = _monthly_lines(inv["id"])
    if not rows:
        raise TaxInvoiceError("ใบวางบิลนี้ไม่มีรายการส่งของ")
    return (monthly_tax_workbook(inv, rows, path, _customers().get(inv["customer_code"])),
            f"ใบกำกับภาษี {inv.get('customer_name') or ''} {inv['month']}.xlsx")


# ------------------------------------------------------------------ ใบลดหนี้ from the weighed kg (ศูนย์จำหน่าย; owner, 22 Dec 2026)
# The customer is billed ก้อน x 65 kg. CP weighs each load; the bookkeeper types the weighed kg of every bill (her book). A bill that
# weighed LESS than billed goes on the month's ใบลดหนี้: short kg x the bill's price. A bill that weighed more is shown (เกิน) and is not
# billed. The ใบลดหนี้ is one tax_invoices row (kind credit_note) whose amount is the sum of its bills -- the bills point at it (cn_id),
# one ใบลดหนี้ at most each, so nothing is taken off twice.
CN_REASONS = ["น้ำหนักไม่ถึง"]
CN_MAX_OFF = 0.5            # a weighed kg more than half away from the billed kg is a slip of the finger (580 for 5,800), not a weight


def cn_number(month: str) -> str:
    """The ใบลดหนี้ of a month carries the month's number: 2026-11 -> CN2569/011 (as CN2569/010 was October's)."""
    return f"CN{int(month[:4]) + 543}/{int(month[5:7]):03d}"


def bill_changed(old: dict, new: dict) -> bool:
    """Would this edit change what a ใบลดหนี้ was worked out from: the kg, the price or the customer of the bill."""
    same = lambda a, b: round(float(a or 0), 4) == round(float(b or 0), 4)                                  # noqa: E731
    return not (same(old.get("kg"), new.get("kg")) and same(old.get("price"), new.get("price"))
                and (old.get("customer_code") or None) == (new.get("customer_code") or None))


def cn_lines(bills: list[dict]) -> list[dict]:
    """The bills that weighed less than they were billed for -> the lines of the ใบลดหนี้ (in the order of their numbers)."""
    out = []
    for b in sorted(bills, key=lambda x: x["doc_no"]):
        if b.get("weighed_kg") is None or b.get("kg") is None or b.get("price") is None:
            continue
        short = round(float(b["kg"]) - float(b["weighed_kg"]), 2)
        if short > 0:
            out.append({"invoice_id": b.get("id"), "doc_no": b["doc_no"], "doc_date": b.get("doc_date"), "delivery_note": b.get("delivery_note"),
                        "kg": short, "price": float(b["price"]), "amount": money(short * float(b["price"]))})
    return out


def cn_sums(lines: list[dict]) -> dict:
    """The foot of the ใบลดหนี้: the short kg, ผลต่าง (the sum of the lines), VAT 7 % and the total."""
    prices = {ln["price"] for ln in lines}
    return {"bills": len(lines), "kg": round(sum(ln["kg"] for ln in lines), 2), "price": prices.pop() if len(prices) == 1 else None,
            **compute(None, None, sum(ln["amount"] for ln in lines))}


def weigh_stats(bills: list[dict]) -> dict:
    """The month's bills against CP's scale: how many are weighed, how much was short (credited) and how much was over (not billed)."""
    s = {"bills": len(bills), "weighed": 0, "billed_kg": 0.0, "billed_amount": 0.0, "short_bills": 0, "short_kg": 0.0, "over_bills": 0, "over_kg": 0.0,
         "over_amount": 0.0}
    for b in bills:
        kg, price = float(b.get("kg") or 0), float(b.get("price") or 0)
        s["billed_kg"] += kg
        s["billed_amount"] += float(b.get("amount") or 0)
        if b.get("weighed_kg") is None:
            continue
        s["weighed"] += 1
        d = round(float(b["weighed_kg"]) - kg, 2)
        if d < 0:
            s["short_bills"] += 1
            s["short_kg"] += -d
        elif d > 0:
            s["over_bills"] += 1
            s["over_kg"] += d
            s["over_amount"] += d * price
    return {k: (money(v) if isinstance(v, float) else v) for k, v in s.items()}


def clean_weighed(bill: dict, data: dict) -> dict:
    """What the ใบลดหนี้ grid sent for one bill -> the fields to save: น้ำหนักจริง (empty = not weighed yet) and เลขที่บิลส่งของ."""
    out = {}
    if "weighed_kg" in data:
        w = _num(data.get("weighed_kg"), "น้ำหนักจริง")
        if w is not None:
            kg = float(bill.get("kg") or 0)
            if not kg or bill.get("price") is None:
                raise TaxInvoiceError(f"บิล {bill['doc_no']} ไม่มีน้ำหนักหรือราคา — แก้บิลก่อน")
            if w <= 0 or abs(w - kg) > kg * CN_MAX_OFF:
                raise TaxInvoiceError(f"น้ำหนักจริง {w:,.0f} กก. ต่างจากบิล {bill['doc_no']} ({kg:,.0f} กก.) มากเกินไป — ตรวจตัวเลข")
        same = (w is None and bill.get("weighed_kg") is None) or (w is not None and bill.get("weighed_kg") is not None and float(bill["weighed_kg"]) == w)
        if bill.get("cn_id") and not same:
            raise TaxInvoiceError("บิลนี้อยู่ในใบลดหนี้แล้ว — ยกเลิกใบลดหนี้ก่อนแก้น้ำหนักจริง")
        out["weighed_kg"] = w
    if "delivery_note" in data:                          # open also on a bill that is on a ใบลดหนี้: it changes no money
        out["delivery_note"] = str(data.get("delivery_note") or "").strip()[:40] or None
    return out


def _cn_customer(code: str) -> dict:
    cust = _customers().get(str(code or ""))
    if not cust or not cust.get("cn_by_weight"):
        raise TaxInvoiceError("ลูกค้านี้ไม่ได้ออกใบลดหนี้จากน้ำหนักจริง")
    return cust


def _cn_month(month: str) -> str:
    if not re.fullmatch(r"20\d\d-(0[1-9]|1[0-2])", month or ""):
        raise TaxInvoiceError("เดือนไม่ถูกต้อง")
    return month


def _cn_bills(cn_id: int) -> list[dict]:
    return supabase.select_all("tax_invoices", {"select": "*", "cn_id": f"eq.{int(cn_id)}", "order": "doc_no.asc,id.asc"})


def _month_bills(code: str, month: str) -> list[dict]:
    return supabase.select_all("tax_invoices", {"select": "*", "branch": f"eq.{BRANCH}", "kind": "eq.invoice", "customer_code": f"eq.{code}",
                                                "month": f"eq.{month}", "order": "doc_no.asc,id.asc"})


def _month_cns(month: str) -> list[dict]:
    return supabase.select_all("tax_invoices", {"select": "*", "branch": f"eq.{BRANCH}", "kind": "eq.credit_note", "month": f"eq.{month}", "order": "id.asc"})


def cn_draft(bills: list[dict]) -> dict:
    """The ใบลดหนี้ of these bills (a month's): its lines, its foot (with the amount in words) and the month against the scale. Once the
    month's ใบลดหนี้ is made its lines are the bills on it; until then, every bill that weighed short."""
    from app.bahttext import bahttext
    on_it = [b for b in bills if b.get("cn_id")]
    lines = cn_lines(on_it or bills)
    sums = cn_sums(lines)
    return {"lines": lines, "sums": {**sums, "words": bahttext(sums["total"]) if lines else ""}, "stats": weigh_stats(bills)}


def cn_trend(code: str, month: str, months: int = 12) -> list[dict]:
    """The last months to `month`: the customer's billing before VAT and the month's ใบลดหนี้ (ศูนย์จำหน่าย is the only customer with one,
    so the sheet's old ใบลดหนี้ rows without a customer count too)."""
    y, m = int(month[:4]), int(month[5:7])
    keys = []
    for _ in range(months):
        keys.append(f"{y}-{m:02d}")
        y, m = (y - 1, 12) if m == 1 else (y, m - 1)
    keys.reverse()
    rows = supabase.select_all("tax_invoices", {"select": "month,kind,amount,customer_code", "branch": f"eq.{BRANCH}", "month": f"gte.{keys[0]}",
                                                "and": f"(month.lte.{keys[-1]})", "or": f"(customer_code.eq.{code},kind.eq.credit_note)", "order": "id.asc"})
    out = {k: {"month": k, "invoiced": 0.0, "credit": 0.0, "credit_notes": 0} for k in keys}
    for r in rows:
        o = out.get(r["month"])
        if not o:
            continue
        if r["kind"] == "credit_note":
            if (r.get("customer_code") or code) == code:
                o["credit"] += float(r["amount"] or 0)
                o["credit_notes"] += 1
        else:
            o["invoiced"] += float(r["amount"] or 0)
    return [{**o, "invoiced": money(o["invoiced"]), "credit": money(o["credit"])} for o in out.values()]


def cn_view(code: str, month: str) -> dict:
    """The ใบลดหนี้ box of a month: the customer's bills with their weighed kg, the month's ใบลดหนี้ if it is made (and any typed by hand),
    the ใบลดหนี้ as it would be, and the last twelve months."""
    cust, month = _cn_customer(code), _cn_month(month)
    bills = _month_bills(code, month)
    cns = _month_cns(month)
    made = next((c for c in cns if any(b.get("cn_id") == c["id"] for b in bills)), None)
    return {"code": code, "name": cust["name"], "month": month, "bills": bills, "cn": made,
            "typed": [c for c in cns if not made or c["id"] != made["id"]],        # ใบลดหนี้ of this month not made here: to look at before making one
            "draft": cn_draft(bills), "reasons": CN_REASONS, "next_no": cn_number(month),
            "next_date": _month_end(month).isoformat(), "trend": cn_trend(code, month)}


def set_weighed(row_id: int, data: dict, who: str) -> dict:
    """น้ำหนักจริง / เลขที่บิลส่งของ of one bill, typed in the ใบลดหนี้ grid; back comes the bill and the ใบลดหนี้ as it now stands."""
    old = supabase.select("tax_invoices", {"select": "*", "id": f"eq.{int(row_id)}"})
    if not old or old[0]["kind"] != "invoice":
        raise TaxInvoiceError("ไม่พบบิลนี้")
    bill = old[0]
    _cn_customer(bill.get("customer_code"))
    values = clean_weighed(bill, data)
    if values:
        values.update(updated_by=who, updated_at=datetime.now(timezone.utc).isoformat())
        bill = supabase.update("tax_invoices", {"id": f"eq.{int(row_id)}"}, values)[0]
        was, now = _diff(old[0], bill, LOG_DOC)
        if was or now:
            _log(who, "doc_edit", doc=old[0], old=was, new=now)
    return {"bill": bill, "draft": cn_draft(_month_bills(bill["customer_code"], bill["month"]))}


def make_cn(code: str, month: str, data: dict, who: str) -> dict:
    """The month's ใบลดหนี้: one credit note for every bill of the month that weighed less than billed; those bills are then on it."""
    cust, month = _cn_customer(code), _cn_month(month)
    p = parse_number(str(data.get("doc_no") or ""))
    if not p or p["kind"] != "credit_note":
        raise TaxInvoiceError("เลขที่ใบลดหนี้ไม่ถูกต้อง — เช่น CN2569/011")
    try:
        doc_date = date.fromisoformat(str(data.get("doc_date") or "")).isoformat()
    except ValueError:
        raise TaxInvoiceError("กรุณาใส่วันที่ใบลดหนี้")
    reason = str(data.get("reason") or CN_REASONS[0]).strip()
    if reason not in CN_REASONS:
        raise TaxInvoiceError("กรุณาเลือกเหตุผล")
    others = _month_cns(month)
    if others:                                            # never two for a month: the short weight would be taken off twice
        raise TaxInvoiceError(f"เดือนนี้มีใบลดหนี้แล้ว ({', '.join(c['doc_no'] for c in others)}) — ยกเลิกหรือลบใบนั้นก่อน")
    if supabase.select("tax_invoices", {"select": "id", "branch": f"eq.{BRANCH}", "doc_no": f"eq.{p['doc_no']}"}):
        raise TaxInvoiceError(f"เลขที่ {p['doc_no']} มีอยู่แล้ว")
    bills = [b for b in _month_bills(code, month) if not b.get("cn_id")]
    lines = cn_lines(bills)
    if not lines:
        raise TaxInvoiceError("ยังไม่มีบิลที่น้ำหนักจริงน้อยกว่าบิล — ใส่น้ำหนักจริงก่อน")
    sums = cn_sums(lines)
    cn = supabase.insert("tax_invoices", [{"branch": BRANCH, "kind": "credit_note", "doc_no": p["doc_no"], "doc_date": doc_date, "month": month,
                                            "customer_code": code, "customer_name": cust["name"], "kg": sums["kg"], "price": sums["price"],
                                            "amount": sums["amount"], "vat": sums["vat"], "total": sums["total"], "note": reason,
                                            "source": "app", "updated_by": who}])[0]
    ids = [ln["invoice_id"] for ln in lines]
    supabase.update("tax_invoices", {"id": f"in.({','.join(str(int(i)) for i in ids)})"}, {"cn_id": cn["id"]})
    _log(who, "cn_make", doc=cn, new={**_facts(cn, LOG_DOC), "bills": len(ids)})
    return cn


def _update_cn(old: dict, data: dict, who: str) -> dict:
    """A ใบลดหนี้ made from its bills, edited in the list: its number, date and reason. The sums stay what its bills give; the month stays
    the month of its bills."""
    p = parse_number(str(data.get("doc_no") or old["doc_no"]))
    if not p or p["kind"] != "credit_note":
        raise TaxInvoiceError("เลขที่ใบลดหนี้ไม่ถูกต้อง — เช่น CN2569/011")
    doc_date = str(data.get("doc_date") or old.get("doc_date") or "")
    try:
        date.fromisoformat(doc_date)
    except ValueError:
        raise TaxInvoiceError("วันที่ไม่ถูกต้อง")
    if p["doc_no"] != old["doc_no"] and supabase.select("tax_invoices", {"select": "id", "branch": f"eq.{BRANCH}", "doc_no": f"eq.{p['doc_no']}"}):
        raise TaxInvoiceError(f"เลขที่ {p['doc_no']} มีอยู่แล้ว")
    return supabase.update("tax_invoices", {"id": f"eq.{int(old['id'])}"},
                           {"doc_no": p["doc_no"], "doc_date": doc_date, "updated_by": who, "updated_at": datetime.now(timezone.utc).isoformat()})[0]


def undo_cn(cn_id: int, who: str = "") -> None:
    """Take a ใบลดหนี้ back: its bills are free again (their weighed kg can be corrected) and it can be made again."""
    old = supabase.select("tax_invoices", {"select": "*", "id": f"eq.{int(cn_id)}"})
    if not old or old[0]["kind"] != "credit_note":
        raise TaxInvoiceError("ไม่พบใบลดหนี้นี้")
    supabase.update("tax_invoices", {"cn_id": f"eq.{int(cn_id)}"}, {"cn_id": None})
    supabase.delete("tax_invoices", {"id": f"eq.{int(cn_id)}"})
    _log(who, "cn_cancel", doc=old[0], old=_facts(old[0], LOG_DOC))


# ---- the ใบลดหนี้ as an Excel file ----
# The format is the bookkeeper's own paper (scan of CN2569/011), approved by the owner on 22 Dec 2026. It goes to the customer, so it keeps
# HER font -- Cordia New 14 for everything -- not the Sarabun of the internal prints. A4 upright, one page wide, white, black lines.
CN_FONT, CN_SIZE = "Cordia New", 14
CN_SELLER = ("บริษัท สระบุรีวารีเทพ จำกัด (สาขาที่ 2 แก่งคอย)  เลขประจำตัวผู้เสียภาษี 0255557001245",
             "150 หมู่ 8  ต.บ้านป่า  อ.แก่งคอย  จ.สระบุรี 18110  โทร. 081-423-4778, 098-084-5551, 098-084-5552")
CN_REASON_LONG = {"น้ำหนักไม่ถึง": "น้ำหนักน้ำแข็งน้อยกว่าใบสั่งซื้อ"}     # the reason box under the lines, as her paper words it
CN_COLS = (13, 22.5, 23.5, 12.5, 13.5, 16.5)            # her paper's column proportions
CN_HEAD = ("วันที่ใบส่งของ", "เลขที่บิลส่งของ", "เลขที่ใบกำกับภาษี", "น้ำหนัก (ก.ก.)", "ราคาต่อหน่วย", "จำนวนเงิน(บาท)")
CN_SIGN = "ลงชื่อ "
CN_SIGN_PAD = " " * 9       # nine spaces of Cordia New are as wide as "ลงชื่อ " (22.95 against 23.47 pt at 14 pt): see sign() in cn_workbook


def cn_day(iso: str) -> str:
    """2026-11-02 -> "2 พ.ย. 69", as her paper writes its dates."""
    d = date.fromisoformat(str(iso)[:10])
    return f"{d.day} {TH_SHORT[d.month - 1]} {(d.year + 543) % 100}"


def cn_party(code: str, name: str = "") -> dict:
    """The customer's name, address and tax number for the head of the ใบลดหนี้: read from her own bill of that customer (bill_<code>.xlsx:
    นาม / ที่อยู่ / เลขประจำตัวผู้เสียภาษี), so the two papers always say the same."""
    out = {"name": name or "", "address": "", "tax_id": ""}
    path = template(code)
    if not path:
        return out
    _, ws = _workbook(path)
    text = lambda ref: str(ws[ref].value or "").strip()      # noqa: E731  (her own spacing is kept: the address is typed with wide gaps)
    out["name"], out["address"] = text("B6") or out["name"], text("B7")
    m = re.search(r"\d{13}", text("A8"))
    out["tax_id"] = m.group(0) if m else ""
    return out


def cn_workbook(cn: dict, lines: list[dict], original: float, party: dict) -> bytes:
    """One ใบลดหนี้: her head, one row per bill that weighed short, then the reason box beside the five foot rows (the customer's bills of
    the month before VAT, what they should have been, the difference, VAT, the total -- with the total in words) and the two signatures.
    Numbers are written as numbers, not formulas: a downloaded file opens in Protected View, which does not calculate."""
    import io
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Border, Font, Side
    from openpyxl.worksheet.page import PageMargins
    from app.bahttext import bahttext
    wb = Workbook()
    ws = wb.active
    ws.title = re.sub(r"[\\/*?:\[\]]", "-", cn["doc_no"])[:31]
    thin, med = Side(style="thin"), Side(style="medium")
    box = Border(left=thin, right=thin, top=thin, bottom=thin)
    for col, w in zip("ABCDEF", CN_COLS):
        ws.column_dimensions[col].width = w
    heights = {}

    def put(ref, v, bold=False, h="left", border=None, fmt=None, indent=0):
        c = ws[ref]
        c.value, c.font, c.alignment = v, Font(name=CN_FONT, size=CN_SIZE, bold=bold), Alignment(horizontal=h, vertical="center", indent=indent)
        if border:
            c.border = border
        if fmt:
            c.number_format = fmt

    put("A1", CN_SELLER[0], True)
    put("A2", CN_SELLER[1])
    for col in "ABCDEF":
        ws[f"{col}2"].border = Border(bottom=med)
    heights[3] = 12                                      # air between the long line and the title (owner, 22 Dec 2026)
    ws.merge_cells("A4:D4")
    put("A4", "ใบลดหนี้ (CREDIT NOTE)", True, "center")
    put("E4", "เลขที่ :", True)
    put("F4", cn["doc_no"])
    put("A5", "ลูกค้า:")
    ws.merge_cells("B5:D5")
    put("B5", party.get("name") or cn.get("customer_name") or "")
    put("E5", "วันที่วางบิล :", True)
    put("F5", cn_day(cn["doc_date"]))
    put("A6", "ที่อยู่ :")
    ws.merge_cells("B6:D6")
    put("B6", party.get("address") or "")
    put("E6", "เหตุผลลดหนี้ :", True)
    put("F6", cn.get("note") or CN_REASONS[0], True)
    ws.merge_cells("B7:D7")
    put("B7", f"เลขประจำตัวผู้เสียภาษี : {party.get('tax_id') or ''}")
    head = 8
    heights[head] = 23
    for col, t in zip("ABCDEF", CN_HEAD):
        put(f"{col}{head}", t, True, "center", box)
    r = head
    for ln in lines:
        r += 1
        put(f"A{r}", cn_day(ln["doc_date"]) if ln.get("doc_date") else "", h="center", border=box)
        put(f"B{r}", ln.get("delivery_note") or "", h="center", border=box)
        put(f"C{r}", ln["doc_no"], h="center", border=box)
        put(f"D{r}", ln["kg"], h="center", border=box, fmt="#,##0.00")
        put(f"E{r}", ln["price"], h="right", border=box, fmt="0.00##", indent=1)
        put(f"F{r}", ln["amount"], h="center", border=box, fmt="#,##0.00")
    r += 1                                               # her empty row that closes the lines
    for col in "ABCDEF":
        ws[f"{col}{r}"].border = box
    ws.merge_cells(f"A{r}:C{r}")
    sums = cn_sums(lines)
    foot = [("มูลค่าตามใบกำกับภาษีเดิม", money(original)), ("มูลค่าที่ถูกต้อง", money(original - sums["amount"])), ("ผลต่าง", sums["amount"]),
            ("ภาษีมูลค่าเพิ่ม", sums["vat"]), ("จำนวนเงินทั้งสิ้น", sums["total"])]
    f0 = r + 1
    for i, (label, v) in enumerate(foot):
        rr = f0 + i
        heights[rr] = 22
        ws.merge_cells(f"D{rr}:E{rr}")
        put(f"D{rr}", label, i < 3, "center", box)
        ws[f"E{rr}"].border = box
        put(f"F{rr}", v, i < 3, "right", box, "#,##0.00", indent=1)
    reason = cn.get("note") or CN_REASONS[0]
    put(f"A{f0}", "เหตุผล", True, "center")
    ws.merge_cells(f"B{f0}:C{f0}")
    put(f"B{f0}", CN_REASON_LONG.get(reason, reason), True, "center")
    last = f0 + len(foot) - 1
    ws.merge_cells(f"A{last}:C{last}")
    put(f"A{last}", f"({bahttext(sums['total'])})", True)
    for rr in range(f0, last + 1):                      # the outer lines of the reason box
        top, bottom = (thin if rr in (f0, last) else None), (thin if rr == last else None)
        ws[f"A{rr}"].border = Border(left=thin, top=top, bottom=bottom)
        ws[f"B{rr}"].border = Border(top=top, bottom=bottom)
        ws[f"C{rr}"].border = Border(right=thin, top=top, bottom=bottom)
    s = last + 3

    # Each position sits centred under its OWN dotted signature line (owner, 22 Dec 2026): the line and the position are both centred in
    # the same merged cells, and the position starts with spaces as wide as "ลงชื่อ " so it centres on the dots, not on the whole line.
    def sign(c0, c1, c2, dots, date_dots, position):
        ws.merge_cells(f"{c0}{s}:{c1}{s}")
        put(f"{c0}{s}", CN_SIGN + "." * dots, h="center")
        put(f"{c2}{s}", "วันที่ " + "." * date_dots)
        ws.merge_cells(f"{c0}{s + 1}:{c1}{s + 1}")
        put(f"{c0}{s + 1}", CN_SIGN_PAD + position, h="center")

    sign("A", "B", "C", 62, 34, "ผู้จัดทำ/ผู้ตรวจสอบ")
    sign("D", "E", "F", 43, 24, "ผู้มีอำนาจอนุมัติ")
    for rr in range(last + 1, s + 2):                   # the signature box
        bottom = thin if rr == s + 1 else None
        ws[f"A{rr}"].border = Border(left=thin, bottom=bottom)
        ws[f"F{rr}"].border = Border(right=thin, bottom=bottom)
        for col in "BCDE":
            ws[f"{col}{rr}"].border = Border(bottom=bottom)
    for rr in range(1, s + 2):
        ws.row_dimensions[rr].height = heights.get(rr, 20)
    ws.page_setup.paperSize, ws.page_setup.orientation = 9, "portrait"          # A4
    ws.page_margins = PageMargins(left=0.3, right=0.3, top=0.35, bottom=0.3, header=0, footer=0)
    ws.print_options.horizontalCentered = True
    ws.print_area = f"A1:F{s + 1}"
    ws.print_title_rows = f"{head}:{head}"               # a long month: the column heads again on the next page
    ws.sheet_properties.pageSetUpPr.fitToPage = True
    ws.page_setup.fitToWidth, ws.page_setup.fitToHeight = 1, 0
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def cn_file(cn_id: int) -> tuple[bytes, str]:
    """The Excel of a ใบลดหนี้ made from its bills (the ใบลดหนี้ mode): its lines are the bills on it; มูลค่าตามใบกำกับภาษีเดิม is every bill
    of that customer in the month, before VAT."""
    got = supabase.select("tax_invoices", {"select": "*", "id": f"eq.{int(cn_id)}"})
    if not got or got[0]["kind"] != "credit_note":
        raise TaxInvoiceError("ไม่พบใบลดหนี้นี้")
    cn = got[0]
    lines = cn_lines(_cn_bills(cn["id"]))
    if not lines or not cn.get("customer_code"):
        raise TaxInvoiceError("ใบลดหนี้นี้พิมพ์จากโปรแกรมไม่ได้ — ไม่ได้ออกจากน้ำหนักจริงของบิล")
    if not cn.get("doc_date"):
        raise TaxInvoiceError("ใบลดหนี้นี้ยังไม่มีวันที่")
    code = cn["customer_code"]
    original = weigh_stats(_month_bills(code, cn["month"]))["billed_amount"]
    party = cn_party(code, cn.get("customer_name") or (_customers().get(code) or {}).get("name") or "")
    return cn_workbook(cn, lines, original, party), f"ใบลดหนี้ {cn['doc_no'].replace('/', '-')}.xlsx"


def set_printed(ids: list, printed: bool) -> dict:
    """Tick (or untick) "พิมพ์แล้ว" on these bills."""
    from datetime import datetime as _dt, timezone as _tz
    ids = [int(x) for x in ids or []]
    if not ids:
        raise TaxInvoiceError("ยังไม่ได้เลือกบิล")
    when = _dt.now(_tz.utc).isoformat() if printed else None
    for i in range(0, len(ids), 200):
        supabase.update("tax_invoices", {"id": f"in.({','.join(map(str, ids[i:i + 200]))})"}, {"printed_at": when})
    return {"ids": ids, "printed_at": when}
