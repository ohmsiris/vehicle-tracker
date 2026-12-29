"""
Accounting (บัญชี) -- Saraburi first. Needs schema_v41.sql (acc_accounts, acc_entries, acc_lines, acc_feed_marks).

The owner's rules (Nov 2026):
* ACCRUAL, standard practice: a cost is booked on the day the goods arrived / the work was done, never on the day it was paid.
  Double entry underneath (expense + input VAT = owed to the shop; a payment clears what is owed); plain words on screen.
* A cost is created ONCE, where the work or goods are recorded (no single inbox): truck repair bills and factory purchase bills
  are already in the app, so their entries are rebuilt from them (source truck_bill / purchase); everything else comes from the
  documents the owner and HQ provide (electricity, water, mid / end-of-month sheets, HQ cheques and salaries, fuel ...).
* The branch that USED it carries the cost (a truck's / machine's own branch); small lending between branches is ignored.
* VAT: with a tax invoice the VAT goes to Input VAT (1400), not the cost; without one the whole amount is the cost.
* The company month runs from the 26th to the 25th and is named after the 25th ("2026-11" = 26 Oct - 25 Nov), cut in two
  halves: 1 = 26th - 10th, 2 = 11th - 25th. Monthly documents (electricity, HQ cheques ...) belong to the second half.

Pure functions (period_of, period_bounds, truck_entry, purchase_entry, manual_entry, pnl_tree, feed_status) are unit-tested.
"""
import logging
import re
import threading
import time
import uuid
from datetime import date, timedelta
from typing import Optional

from app import supabase

logger = logging.getLogger("vehicle_tracker.accounting")

NEEDS_V41 = "ต้องรัน schema_v41.sql ใน Supabase ก่อน จึงจะใช้บัญชีได้"
PROGRAM_SOURCES = ("truck_bill", "purchase")
SECTIONS = [("revenue", "Revenue", "รายได้"), ("cogs", "Cost of goods sold", "ต้นทุนขาย"),
            ("selling", "Selling & delivery expenses", "ค่าใช้จ่ายในการขายและขนส่ง"), ("admin", "Administrative expenses", "ค่าใช้จ่ายในการบริหาร"),
            ("other", "Other income", "รายได้อื่น (ไม่ใช่ยอดขาย: ค่าปรับ / หักพนักงาน / ดอกเบี้ย)"),
            ("finance", "Debt payments (bank loans, hire purchase)", "ภาระหนี้ (เงินกู้ธนาคาร / ผ่อนรถ)")]
# "finance" sits below operating profit: what the business earns from making and selling ice, before paying its debts
PAID_FROM = {"ap": "2100", "cash": "1100", "company": "1110", "mum": "1120", "hq": "1130"}
BRANCHES = ("สระบุรี", "แก่งคอย")
VAT_LINE = re.compile(r"^\s*(?:vat|ภาษีมูลค่าเพิ่ม)", re.I)

# What should come in every half-month (the "still missing" list). from: program = already in the app (automatic) / you / hq.
FEEDS = [
    {"key": "truck_bill", "from": "program", "half": None, "en": "Truck repair bills", "th": "บิลซ่อมรถ", "account": None},
    {"key": "purchase", "from": "program", "half": None, "en": "Factory purchase bills", "th": "บิลซื้อของโรงงาน", "account": None},
    {"key": "midmonth", "from": "you", "half": 1, "en": "Mid-month expense documents", "th": "เอกสารเบิกกลางเดือน", "account": "7900"},
    {"key": "endmonth", "from": "you", "half": 2, "en": "End-of-month expense documents", "th": "เอกสารเบิกสิ้นเดือน", "account": "7900"},
    {"key": "electricity", "from": "you", "half": 2, "en": "Electricity (PEA)", "th": "ค่าไฟฟ้า (PEA)", "account": "5100"},
    {"key": "water_irrigation", "from": "you", "half": 2, "en": "Water - irrigation", "th": "ค่าน้ำชลประทาน", "account": "5200"},
    {"key": "water_city", "from": "you", "half": 2, "en": "Water - waterworks (if used)", "th": "ค่าน้ำประปา (ถ้าใช้)", "account": "5210"},
    {"key": "fuel_card", "from": "you", "half": 2, "en": "Fuel card (Bangchak / PT)", "th": "น้ำมันบัตร (บางจาก / PT)", "account": "6120"},
    {"key": "hq_cheques", "from": "hq", "half": 2, "en": "HQ cheques (salt, chemicals, bags)", "th": "เช็คจาก HQ (เกลือ เคมี ถุง)", "account": "5300"},
    {"key": "hq_salary", "from": "hq", "half": 2, "en": "Salaries (HQ)", "th": "เงินเดือน (HQ)", "account": "5400"},
    {"key": "sales_program", "from": "you", "half": 2, "en": "Front-yard sales (ice program)", "th": "ยอดขายหน้าโรง (โปรแกรมขาย)", "account": "4100"},
    # owner, 3 Dec 2026 ("you havent inserted รถขาย sales have you"): Saraburi's route trucks, booked by the app itself from ยอดขายรายวัน
    # once the month's 25th is typed (app/acc_route_sales.py); "program" but ticked only when the month is booked ("pending" until then)
    {"key": "route_sales", "from": "program", "half": 2, "en": "Route-truck sales (daily sales sheets)", "th": "ยอดขายสายรถ (โปรแกรม)", "account": "4100",
     "branch": "สระบุรี", "booked_only": True},
]
FEED_BY_KEY = {f["key"]: f for f in FEEDS}
# Which acc_entries sources fill each checklist row (owner, 24 Nov 2026: "the checklist becomes an automatic status board"). A row was
# only ever matched to a source of its own name, so the fuel card booked by acc_cardfuel (source "card_fuel") and HQ salaries booked by
# acc_payroll (source "payroll") never ticked their rows. A typed cost ("+ ใส่") keeps the row's own key as its source.
FEED_SOURCES = {"fuel_card": ("fuel_card", "card_fuel"), "hq_salary": ("hq_salary", "payroll"), "route_sales": ("driver_sales",)}


def feed_sources(key: str) -> tuple:
    return FEED_SOURCES.get(key, (key,))


# A row that is SEVERAL papers in one (owner, 29 Dec 2026: "you should wait before green tick bangchak isnt in yet" -- น้ำมันบัตร of
# ธ.ค. 2569 was ticked with only PT's file booked). Such a row ticks only when every paper it stands for is in the books; until then
# it is "partial" and says what is in and what is still missing. (part key, label on the page, the branch whose page waits for it,
# first company month it exists). The fuel stations are inbox_r_fuel.BC_STATIONS (a test keeps the two lists the same); the pay
# sheets are acc_payroll.GROUPS.
FEED_PARTS = {
    "fuel_card": [("pt", "PT", "สระบุรี", ""), ("NM", "บางจาก NM", "สระบุรี", ""), ("ห้วยบง", "บางจาก ห้วยบง", "สระบุรี", ""),
                  ("แก่งคอย", "บางจาก แก่งคอย", "แก่งคอย", "2026-11")],
    "hq_salary": [("FAC", "ช่าง / ออฟฟิศ / ฝ่ายผลิต สระบุรี", "สระบุรี", ""), ("DRV", "พนักงานขับรถ สระบุรี", "สระบุรี", ""),
                  ("KK", "พนักงานแก่งคอย", "แก่งคอย", "")],
}
# เงินเดือน (owner, 29 Dec 2026: "เงินเดือน from hq not needed anymore looks like im the one doing from now on"): from this pay month
# the three sheets come from his own pay page (acc_app_payroll books each exported form), not from a file of HQ's. The row still
# waits for all three; it is his, not HQ's. (HQ goes on paying two people itself: they are on no sheet of ours.)
PAY_PAGE_FROM = "2026-12"
# rows each branch hands in its own papers for (every month since May 2026 has both): on the page of both branches they wait for both
BRANCH_FEEDS = ("midmonth", "endmonth", "electricity", "hq_cheques", "sales_program")
_FUEL_KEY = re.compile(r"^fuel:(pt|bangchak):\d{4}-\d{2}:(.*)$")
_PAY_KEY = re.compile(r"^payroll:\d{4}-\d{2}:([A-Z]+)")
_BRANCH_IN_KEY = re.compile(r"สระบุรี|แก่งคอย|saraburi|kaengkhoi")
_BRANCH_NAME = {"saraburi": "สระบุรี", "kaengkhoi": "แก่งคอย"}


def feed_parts(key: str, month: str = "", branch: str = "") -> list[tuple]:
    """[(part key, label)] the row waits for in a company month, on one branch's page or (branch "") the page of both."""
    if key in FEED_PARTS:
        return [(k, label) for k, label, b, since in FEED_PARTS[key] if (not branch or b == branch) and not (since and month and month < since)]
    if key in BRANCH_FEEDS:
        return [(b, b) for b in BRANCHES if not branch or b == branch]
    return []


def entry_parts(key: str, entry: dict, month: str = "") -> list[str]:
    """Which paper(s) of its row an entry is. Card fuel and pay: from the key it was booked under (the scripts' old Bangchak entries,
    "fuel:bangchak:<month>:<plate>", are both Saraburi stations in one). The branches' own papers: WHOSE paper it is -- the branch
    named in its key ("docs:<month>:<branch>:end...", "cheque-<month>-<branch>", "sales:<branch>:...") -- not who carries the cost: a
    line of Saraburi's papers charged to Kaeng Khoi is still Saraburi's paper. No key (typed with "+ ใส่"): the entry's branch; for
    card fuel and pay nobody knows which bill it was, so it fills none. A line of ANOTHER month's mid / end-of-month papers that is
    dated in this one (ธ.ค. 2569 held three advance sheets of พ.ย.'s mid-month papers, dated 30/11) is not this month's papers."""
    sid = str(entry.get("source_id") or "")
    if key == "fuel_card":
        m = _FUEL_KEY.match(sid)
        if not m:
            return []
        if m.group(1) == "pt":
            return ["pt"]
        first = m.group(2).split(":")[0]
        stations = [k for k, *_ in FEED_PARTS["fuel_card"] if k != "pt"]
        return [first] if first in stations else ["NM", "ห้วยบง"]
    if key == "hq_salary":
        m = _PAY_KEY.match(sid)
        return [m.group(1)] if m else []
    if key in BRANCH_FEEDS:
        if key in ("midmonth", "endmonth") and month:
            km = re.search(r"\d{4}-\d{2}", sid)
            if km and km.group(0) != month:
                return []
        m = _BRANCH_IN_KEY.search(sid)
        own = _BRANCH_NAME.get(m.group(0), m.group(0)) if m else entry.get("branch")
        return [own] if own in BRANCHES else []
    return []


def part_counts(per_entry, month: str = "") -> dict:
    """{feed: {part: (entries, total)}} from [(entry, the cost / revenue it books)]. An entry that is two papers in one (the old
    combined Bangchak entries) is counted under the first and only marks the second as there. The bookkeeper's cash fuel (booked
    under the half's papers) is not the papers."""
    src_feed = {src: f["key"] for f in FEEDS for src in feed_sources(f["key"])}
    out: dict = {}
    for e, total in per_entry:
        key = src_feed.get(e.get("source"))
        if not key or str(e.get("source_id") or "").startswith(CASH_FUEL_PREFIX):
            continue
        for i, part in enumerate(entry_parts(key, e, month)):
            n, t = out.setdefault(key, {}).get(part, (0, 0.0))
            out[key][part] = (n + 1, round(t + total, 2)) if i == 0 else (n, t)
    return out


def half_gap(month: str, lo: str, hi: str) -> Optional[str]:
    """A station file whose fills start after the 10th or stop by the 10th is one half of the month (the stations bill 26-10 and
    11-25): what to say on the checklist, or None when it reaches into both halves."""
    try:
        a, b = date.fromisoformat(str(lo)[:10]), date.fromisoformat(str(hi)[:10])
    except ValueError:
        return None
    mid = date(int(month[:4]), int(month[5:7]), 10)
    if a > mid:
        return f"มีแค่ {a:%d/%m}–{b:%d/%m} ยังขาดครึ่งแรก (26–10)"
    if b <= mid:
        return f"มีแค่ {a:%d/%m}–{b:%d/%m} ยังขาดครึ่งหลัง (11–25)"
    return None
_probe = {"at": 0.0, "ok": False}


class InvalidEntry(ValueError):
    """User-fixable problem; str() is a Thai message safe to show."""


def has_v41() -> bool:
    now = time.time()
    if now - _probe["at"] < 30:
        return _probe["ok"]
    try:
        supabase.select("acc_accounts", {"select": "code", "limit": "1"})
        ok = True
    except supabase.SupabaseError:
        ok = False
    _probe.update(at=now, ok=ok)
    return ok


def _require() -> None:
    if not has_v41():
        raise InvalidEntry(NEEDS_V41)


# ------------------------------------------------------------------ periods
def _add_month(y: int, m: int, n: int) -> tuple[int, int]:
    t = y * 12 + (m - 1) + n
    return t // 12, t % 12 + 1


def period_of(d: date) -> dict:
    """The company period a day falls in: month named after the 25th, half 1 (26th - 10th) or 2 (11th - 25th)."""
    if d.day >= 26:
        y, m = _add_month(d.year, d.month, 1)
        half = 1
    else:
        y, m = d.year, d.month
        half = 1 if d.day <= 10 else 2
    return {"month": f"{y}-{m:02d}", "half": half}


def period_bounds(month: str, half: Optional[int] = None) -> tuple[date, date]:
    """First and last day of a company month ("2026-11" = 26 Oct - 25 Nov) or of one of its halves."""
    y, m = int(month[:4]), int(month[5:7])
    py, pm = _add_month(y, m, -1)
    start, end = date(py, pm, 26), date(y, m, 25)
    if half == 1:
        return start, date(y, m, 10)
    if half == 2:
        return date(y, m, 11), end
    return start, end


# ------------------------------------------------------------------ entries from the app (pure)
def _money(x) -> float:
    try:
        return round(float(x or 0), 2)
    except (TypeError, ValueError):
        return 0.0


def _line(account: str, debit: float = 0.0, credit: float = 0.0, **extra) -> dict:
    return {"account": account, "debit": round(debit, 2), "credit": round(credit, 2), **extra}


def truck_entry(event: dict, lines: list[dict], vehicle: Optional[dict]) -> Optional[dict]:
    """A saved truck repair bill -> one entry: repairs (6100) and tyres (6110) for the truck's own branch, the VAT lines to Input VAT,
    owed to the shop (2100). None when the bill has no amount (an old dealer-history visit, for example)."""
    from app.tyres import is_tyre_line
    vat = sum(_money(ln.get("line_total")) for ln in lines if VAT_LINE.search(str(ln.get("description") or "")))
    rest = [ln for ln in lines if not VAT_LINE.search(str(ln.get("description") or ""))]
    tyres = sum(_money(ln.get("line_total")) for ln in rest if is_tyre_line(ln.get("description")))
    total = _money(event.get("total_cost")) or round(sum(_money(ln.get("line_total")) for ln in rest) + vat, 2)
    if total <= 0:
        return None
    vat = min(vat, total)
    tyres = min(tyres, total - vat)
    other = round(total - vat - tyres, 2)
    branch = (vehicle or {}).get("branch") or event.get("branch")
    vid = (vehicle or {}).get("id") or event.get("vehicle_id")
    out_lines = []
    if other:
        out_lines.append(_line("6100", other, branch=branch, vehicle_id=vid))
    if tyres:
        out_lines.append(_line("6110", tyres, branch=branch, vehicle_id=vid))
    if vat:
        out_lines.append(_line("1400", vat, branch=branch, vehicle_id=vid))
    out_lines.append(_line("2100", credit=total, branch=branch, vehicle_id=vid))
    label = " · ".join(x for x in (f"#{vehicle['vehicle_number']}" if vehicle and vehicle.get("vehicle_number") else "", (vehicle or {}).get("plate_number") or "") if x)
    return {"entry_date": str(event["event_date"])[:10], "branch": branch, "source": "truck_bill", "source_id": event["id"],
            "party": event.get("vendor") or event.get("performed_by") or "ซ่อมเอง", "description": f"ซ่อมรถ {label}".strip() + (f" — {event['summary']}" if event.get("summary") else ""),
            "doc_type": "tax_invoice" if vat else "bill", "lines": out_lines}


def purchase_entry(bill: dict) -> Optional[dict]:
    """A factory purchase bill -> one entry: machine repair (5500) or parts & supplies (5510), VAT to Input VAT, owed to the shop.
    Bought for the trucks with no truck named: spare tyres -> truck tyres (6110), a parts shop's invoice (อะไหล่รถ) -> truck repairs (6100).
    A reference-only bill (a price list, no money) makes no entry."""
    if bill.get("purpose") == "reference":
        return None
    total = _money(bill.get("total"))
    if total <= 0:
        return None
    vat = _money(bill.get("vat_amount")) if bill.get("vat_mode") in ("excluded", "included") else 0.0
    vat = min(vat, total)
    purpose = bill.get("purpose")
    account = {"repair": "5500", "tyres": "6110", "truck_parts": "6100"}.get(purpose or "", "5510")        # for the trucks (no truck named): never factory parts
    branch = bill.get("branch")
    lines = [_line(account, round(total - vat, 2), branch=branch, machine_id=bill.get("machine_id"))]
    if vat:
        lines.append(_line("1400", vat, branch=branch))
    lines.append(_line("2100", credit=total, branch=branch))
    return {"entry_date": str(bill["bill_date"])[:10], "branch": branch, "source": "purchase", "source_id": bill["id"], "party": bill.get("vendor_name"),
            "description": {"repair": "ซ่อมเครื่องจักร", "tyres": "ยางรถ / ยางสำรอง", "truck_parts": "อะไหล่รถ (ไม่ระบุคัน)"}.get(purpose or "", "ซื้ออะไหล่ / วัสดุโรงงาน"), "doc_type": "tax_invoice" if vat else "bill",
            "doc_no": bill.get("bill_no"), "lines": lines}


def manual_entry(data: dict, *, accounts: dict, today: date) -> dict:
    """A cost typed in (electricity, water, a document that is not in the app yet ...): amount, VAT if there is a tax invoice, and
    where it was paid from (or still owed)."""
    try:
        d = date.fromisoformat(str(data.get("entry_date") or "")[:10])
    except ValueError:
        raise InvalidEntry("ใส่วันที่ (วันที่ของมาถึง / วันที่ใช้)")
    if d.year >= 2400:
        raise InvalidEntry("วันที่: ใส่ปี ค.ศ.")
    if d > today + timedelta(days=31):
        raise InvalidEntry("วันที่อยู่ไกลในอนาคตเกินไป")
    acc = str(data.get("account") or "")
    if acc not in accounts or accounts[acc]["kind"] not in ("cogs", "expense", "income"):
        raise InvalidEntry("เลือกหมวดบัญชี")
    branch = data.get("branch")
    if branch not in BRANCHES:
        raise InvalidEntry("เลือกสาขา")
    try:
        amount = round(float(str(data.get("amount") or "").replace(",", "")), 2)
        vat = round(float(str(data.get("vat") or 0).replace(",", "") or 0), 2)
    except ValueError:
        raise InvalidEntry("จำนวนเงินต้องเป็นตัวเลข")
    if amount <= 0:
        raise InvalidEntry("ใส่จำนวนเงิน (ก่อน VAT)")
    if vat < 0 or vat > amount:
        raise InvalidEntry("VAT ไม่ถูกต้อง")
    paid = data.get("paid_from") or "ap"
    if paid not in PAID_FROM:
        raise InvalidEntry("เลือกว่าจ่ายจากไหน")
    feed = data.get("feed") if data.get("feed") in FEED_BY_KEY else "manual"
    income = accounts[acc]["kind"] == "income"
    total = round(amount + vat, 2)
    if income:
        lines = [_line(PAID_FROM[paid] if paid != "ap" else "1100", total, branch=branch), _line(acc, credit=total, branch=branch)]
    else:
        lines = [_line(acc, amount, branch=branch)] + ([_line("1400", vat, branch=branch)] if vat else []) + [_line(PAID_FROM[paid], credit=total, branch=branch)]
    return {"entry_date": d.isoformat(), "branch": branch, "source": feed, "source_id": str(uuid.uuid4()), "party": (str(data.get("party") or "").strip()[:100] or None),
            "description": (str(data.get("description") or "").strip()[:300] or None), "doc_type": data.get("doc_type") or ("tax_invoice" if vat else "receipt"),
            "doc_no": (str(data.get("doc_no") or "").strip()[:60] or None), "lines": lines}


# ------------------------------------------------------------------ reports (pure)
def pnl_tree(rows: list[dict], accounts: dict) -> dict:
    """The P&L as a tree you can open level by level: section -> account -> party (shop) -> each entry (bill).
    `rows` = acc_lines joined with their entry: {account, debit, credit, entry: {...}}. Expense = debit - credit; income = credit - debit."""
    sections: dict = {}
    for r in rows:
        a = accounts.get(r["account"])
        if not a or a["kind"] not in ("income", "cogs", "expense"):
            continue
        amt = (_money(r["credit"]) - _money(r["debit"])) if a["kind"] == "income" else (_money(r["debit"]) - _money(r["credit"]))
        sec = sections.setdefault(a["section"], {"total": 0.0, "accounts": {}})
        acc = sec["accounts"].setdefault(a["code"], {"code": a["code"], "en": a["name_en"], "th": a["name_th"], "total": 0.0, "parties": {}})
        e = r["entry"]
        party = e.get("party") or "(ไม่ระบุ)"
        p = acc["parties"].setdefault(party, {"party": party, "total": 0.0, "entries": []})
        p["entries"].append({"id": e["id"], "date": e["entry_date"], "source": e["source"], "source_id": e.get("source_id"), "description": e.get("description"),
                             "doc_type": e.get("doc_type"), "doc_no": e.get("doc_no"), "branch": r.get("branch") or e.get("branch"), "amount": round(amt, 2)})
        for x in (sec, acc, p):
            x["total"] = round(x["total"] + amt, 2)
    out = []
    for key, en, th in SECTIONS:
        s = sections.get(key, {"total": 0.0, "accounts": {}})
        accs = sorted(s["accounts"].values(), key=lambda a: accounts[a["code"]]["sort_order"])
        for a in accs:
            a["parties"] = sorted(a["parties"].values(), key=lambda p: -abs(p["total"]))
            for p in a["parties"]:
                p["entries"].sort(key=lambda x: (x["date"], x["description"] or ""))
        out.append({"key": key, "en": en, "th": th, "total": round(s["total"], 2), "accounts": accs})
    tot = {s["key"]: s["total"] for s in out}
    gross = round(tot["revenue"] - tot["cogs"], 2)
    # "other" (account 4900: fines / equipment charged to staff, deposit interest) is kept out of Revenue so the Revenue tile = sales only
    operating = round(gross - tot["selling"] - tot["admin"] + tot["other"], 2)
    return {"sections": out, "revenue": tot["revenue"], "cogs": tot["cogs"], "gross_profit": gross, "other_income": tot["other"],
            "expenses": round(tot["selling"] + tot["admin"], 2), "operating_profit": operating, "finance": tot["finance"],
            "net_profit": round(operating - tot["finance"], 2)}


def feed_status(half: Optional[int], counts: dict, marks: dict, missing_amount: int = 0, files: Optional[dict] = None,
                dropped: Optional[dict] = None, branch: str = "", route: Optional[dict] = None, parts: Optional[dict] = None,
                month: str = "") -> list[dict]:
    """The checklist: for each expected feed, whether this period has it. counts = {source: (entries, total)} (summed over the feed's
    sources, FEED_SOURCES); marks = {feed: status}; files = {feed: number of files attached the old way (แนบไฟล์)}; dropped = {feed:
    [{id, file_name, status, booked}]} from the drop box (inbox.feed_files). A row turns done by itself from booked data -- entries of
    its sources, or a dropped file that booked it -- and says which file(s) it came from. Files but nothing booked = "received".
    A row of one branch (route_sales: Saraburi) is left out when the page shows the other branch; a "booked_only" program row is
    "auto" once it has entries and "pending" (the app books it itself, not yet) until then.
    route = acc_route_sales.checklist() for the route_sales row: {note (what is not typed / changed since booking), partial (a route
    with no figure at all: booked but not complete -> state "partial"), rebook (the owner's ลงยอดใหม่ applies to this month)}.
    parts = part_counts() of the period, month = the company month: a row of several papers (feed_parts) is "done" only when each
    of them is in (and no Bangchak station file is half a month, from the dropped files' "spans"); with some in it is "partial" and
    carries "parts": [{key, label, entries, total, state done / missing / half, note}]. mark "done" (ครบแล้ว) ticks it anyway.
    parts None = the caller did not count them: every row as a row of one paper."""
    files, dropped, route = files or {}, dropped or {}, route or {}
    out = []
    for f in FEEDS:
        if half and f["half"] and f["half"] != half:
            continue
        if branch and f.get("branch") and f["branch"] != branch:
            continue
        if f["key"] == "hq_salary" and month and month >= PAY_PAGE_FROM:
            f = {**f, "from": "you", "en": "Salaries (pay page)", "th": "เงินเดือน (หน้าคำนวณเงินเดือน)"}
        n, total = 0, 0.0
        for src in feed_sources(f["key"]):
            a, b = counts.get(src, (0, 0.0))
            n, total = n + a, total + b
        mark = marks.get(f["key"])
        drops = dropped.get(f["key"], [])
        booked = [d for d in drops if d.get("booked")]
        state = (("auto" if n or not f.get("booked_only") else "pending") if f["from"] == "program"
                 else "done" if n or booked or mark == "done" else "none" if mark == "none"
                 else "received" if files.get(f["key"]) or drops else "missing")
        plist = None
        expected = feed_parts(f["key"], month, branch) if parts is not None and f["from"] != "program" else []
        if expected:
            got = parts.get(f["key"], {})
            plist = []
            for pk, label in expected:
                pn, pt = got.get(pk, (0, 0.0))
                gap = None
                if f["key"] == "fuel_card" and pk != "pt" and pk in got and month:
                    span = next((d["spans"][k] for d in drops for k in [f"fuel:bangchak:{month}:{pk}"] if d.get("booked") and k in (d.get("spans") or {})), None)
                    gap = half_gap(month, *span) if span else None
                plist.append({"key": pk, "label": label, "entries": pn, "total": round(pt, 2),
                              "state": "missing" if pk not in got else "half" if gap else "done", "note": gap})
            if state == "done" and mark != "done" and any(p["state"] != "done" for p in plist):
                state = "partial"
        extra = None
        if f["key"] == "route_sales":
            extra = route.get("note")
            if state == "auto" and route.get("partial"):
                state = "partial"
        note = (f"บิล {missing_amount} ใบไม่มียอดเงิน — ไม่ได้นับ" if f["key"] == "truck_bill" and missing_amount
                else "ลงให้อัตโนมัติเมื่อยอดขายรายวันลงครบถึงวันที่ 25" if state == "pending" else None)
        note = " · ".join(x for x in (note, extra) if x) or None
        cf_n, cf_total = counts.get(CASH_FUEL_PREFIX + f["key"], (0, 0.0))     # owner, 27 Nov 2026: the row said booked when only her fuel was
        out.append({**f, "entries": n, "total": round(total, 2), "state": state, "mark": mark, "files": files.get(f["key"], 0), "dropped": drops,
                    "cash_fuel": {"entries": cf_n, "total": round(cf_total, 2)} if cf_n else None, "note": note,
                    **({"rebook": bool(route.get("rebook"))} if f["key"] == "route_sales" else {}), **({"parts": plist} if plist else {})})
    return out


# ------------------------------------------------------------------ database
def _accounts() -> dict:
    return {a["code"]: a for a in supabase.select_all("acc_accounts", {"select": "*", "order": "sort_order.asc"})}


def _insert_entries(entries: list[dict]) -> list[str]:
    """Insert entries with their lines. An entry may bring its own "id" (acc_route_sales inserts the new month before it deletes the
    old one, and must know the new ids to take them back out if anything fails). -> the ids written."""
    if not entries:
        return []
    heads, lines = [], []
    for e in entries:
        eid = str(e.get("id") or uuid.uuid4())
        heads.append({k: e.get(k) for k in ("entry_date", "branch", "source", "source_id", "party", "description", "doc_type", "doc_no")} | {"id": eid}
                     | ({"doc_id": e["doc_id"]} if e.get("doc_id") else {}))
        for ln in e["lines"]:
            lines.append({"entry_id": eid, "account": ln["account"], "debit": ln["debit"], "credit": ln["credit"], "branch": ln.get("branch"),
                          "vehicle_id": ln.get("vehicle_id"), "machine_id": ln.get("machine_id"), "memo": ln.get("memo")})
    for i in range(0, len(heads), 200):
        supabase.insert("acc_entries", heads[i:i + 200])
    for i in range(0, len(lines), 400):
        supabase.insert("acc_lines", lines[i:i + 400])
    return [h["id"] for h in heads]


SWAP = "~new"                    # suffix of the temporary key a replacing entry is written under (replace_entries)


def replace_entries(old_ids: list[str], entries: list[dict]) -> list[str]:
    """Replace entries by new ones that carry the SAME (source, source_id) keys -- keys acc_entries holds once each (UNIQUE index
    acc_entries_source_source_id_key), so the new one cannot simply go in beside the old one (review, 3 Dec 2026: every re-book of a
    month failed with 23505). The new entries go in under "<key>~new" first; then the old ones are deleted by id; then the new ones
    take their real keys. A failure before the old ones are gone takes the new ones back out (the old figures stay, never none,
    never both). A failure while renaming takes the entries not yet renamed back out (the caller's next run books them again);
    should even that fail, the next replace clears such "~new" leftovers first. -> the ids written."""
    if not entries:
        if old_ids:
            _drop_entries(old_ids)
        return []
    fresh = [{**e, "id": str(uuid.uuid4()), "source_id": f"{e['source_id']}{SWAP}"} for e in entries]
    for e in fresh:                                      # a half-done earlier swap
        supabase.delete("acc_entries", {"source": f"eq.{e['source']}", "source_id": f"eq.{e['source_id']}"})
    new = [e["id"] for e in fresh]
    try:
        _insert_entries(fresh)
        _drop_entries([i for i in old_ids if i not in set(new)])
    except Exception:
        try:
            _drop_entries(new)
        except Exception:
            logger.exception("replace_entries: could not take back the new entries")
        raise
    for i, e in enumerate(fresh):
        try:
            supabase.update("acc_entries", {"id": f"eq.{e['id']}"}, {"source_id": e["source_id"][:-len(SWAP)]})
        except Exception:
            # the key was taken meanwhile (another writer booked it: review, 3 Dec 2026) or the network failed. The old entries are
            # gone, so keeping both this one and the other writer's would double the figures: take the ones not yet renamed back
            # out -- the caller's next run books them again.
            try:
                _drop_entries([x["id"] for x in fresh[i:]])
            except Exception:
                logger.exception("replace_entries: could not take back the entries left under %s", SWAP)
            raise
    return new


def _drop_entries(ids: list[str]) -> None:
    for i in range(0, len(ids), 100):
        supabase.delete("acc_entries", {"id": f"in.({','.join(ids[i:i + 100])})"})       # the lines go with their entry


SYNC_FRESH_SECONDS = 20.0
_sync_lock = threading.Lock()
_sync_done: dict = {}                     # (from, to) -> (time.monotonic() it finished, entries written)


def sync_program(start: date, end: date, force: bool = False) -> int:
    """Rebuild the entries of the bills already in the app (truck repairs, factory purchases) for these days -- so the books always
    match the app, edits and deletes included. Typed / imported entries are not touched.
    It is delete-then-insert, so two runs at once would both insert (every drop-box action reloads the report): runs are serialized
    by a process lock, and a run for the same days finished less than SYNC_FRESH_SECONDS ago is not repeated (force=True repeats it)."""
    _require()
    lo, hi = start.isoformat(), end.isoformat()
    with _sync_lock:
        hit = _sync_done.get((lo, hi))
        if hit and not force and time.monotonic() - hit[0] < SYNC_FRESH_SECONDS:
            return hit[1]
        n = _sync_program(lo, hi)
        if len(_sync_done) > 200:
            _sync_done.clear()
        _sync_done[(lo, hi)] = (time.monotonic(), n)
        return n


def _sync_program(lo: str, hi: str) -> int:
    events = supabase.select_all("maintenance_events", {"select": "id,vehicle_id,event_date,vendor,performed_by,branch,total_cost,summary",
                                                        "status": "eq.confirmed", "event_date": f"gte.{lo}", "and": f"(event_date.lte.{hi})", "order": "id.asc"})
    lines_by: dict = {}
    if events:
        for i in range(0, len(events), 100):
            ids = ",".join(e["id"] for e in events[i:i + 100])
            for ln in supabase.select_all("bill_line_items", {"select": "event_id,description,line_total", "event_id": f"in.({ids})", "order": "id.asc"}):
                lines_by.setdefault(ln["event_id"], []).append(ln)
    vehicles = {v["id"]: v for v in supabase.select_all("vehicles", {"select": "id,branch,vehicle_number,plate_number", "order": "id.asc"})}
    bills = supabase.select_all("purchase_bills", {"select": "id,vendor_name,bill_date,bill_no,branch,vat_mode,vat_amount,total,purpose,machine_id",
                                                   "bill_date": f"gte.{lo}", "and": f"(bill_date.lte.{hi})", "order": "id.asc"})
    entries = [x for x in (truck_entry(e, lines_by.get(e["id"], []), vehicles.get(e["vehicle_id"])) for e in events) if x]
    entries += [x for x in (purchase_entry(b) for b in bills) if x]
    supabase.delete("acc_entries", {"source": f"in.({','.join(PROGRAM_SOURCES)})", "entry_date": f"gte.{lo}", "and": f"(entry_date.lte.{hi})"})
    _insert_entries(entries)
    return len(entries) + _sync_cash_fuel(lo, hi, vehicles)


# ---- น้ำมันเงินสด (owner, 26 Nov 2026: "cash fuel is already done by the bookkeeper"): the bookkeeper's checked lines on the cash-fuel
# page ARE the cash fuel in the books -- one entry per fill, Dr 6130 (the truck) / Cr 1100, booked under the half's papers (midmonth /
# endmonth) so the petty-cash check still sees them. Duplicates (dup_of) and lines not checked yet are left out. A dropped mid / end-of-month
# paper does not book its fuel lines for a branch and half the bookkeeper has done (inbox_ai: "อยู่ในน้ำมันเงินสดแล้ว").
CASH_FUEL_PREFIX = "cashfuel:"


def cash_fuel_entry(ln: dict, vehicle: Optional[dict]) -> Optional[dict]:
    amount = round(float(ln.get("amount") or 0), 2)
    if amount <= 0 or not ln.get("day") or not ln.get("checked") or ln.get("dup_of"):
        return None
    truck = (f"#{vehicle['vehicle_number']} " if vehicle and vehicle.get("vehicle_number") else "") + ((vehicle or {}).get("plate_number") or ln.get("plate_read") or "")
    branch = ln.get("branch") or (vehicle or {}).get("branch") or BRANCHES[0]
    who = f" · {ln['driver_name']}" if ln.get("driver_name") else ""
    return {"entry_date": str(ln["day"])[:10], "branch": branch, "source": "midmonth" if int(ln.get("batch") or 1) == 1 else "endmonth",
            "source_id": f"{CASH_FUEL_PREFIX}{ln.get('month')}:{branch}:{ln['id']}", "party": "น้ำมันเงินสด",
            "description": f"{truck.strip() or 'ไม่ระบุรถ'} · เติมน้ำมันเงินสด{who} (หน้าน้ำมันเงินสด)", "doc_type": "petty_cash", "doc_no": None,
            "lines": [{"account": "6130", "debit": amount, "credit": 0.0, "branch": branch, "vehicle_id": ln.get("vehicle_id"), "machine_id": None, "memo": None},
                      {"account": "1100", "debit": 0.0, "credit": amount, "branch": branch, "vehicle_id": None, "machine_id": None, "memo": None}]}


def half_key(entry: dict) -> tuple:
    p = period_of(date.fromisoformat(str(entry["entry_date"])[:10]))
    return entry.get("branch"), p["month"], p["half"]


def cash_fuel_covered_by_papers(entries: list[dict], cash_totals: Optional[dict] = None) -> set:
    """(branch, month, half) whose mid / end papers booked 6130 fuel themselves (not the cash-fuel page's own entries).
    With cash_totals ({half_key: the cash-fuel page's total}): only a half where the papers booked at least half as much fuel as her
    page holds -- the papers were booked before she did it, with all their fuel. A paper read after she did it books only the few fuel
    lines she does not have (inbox_ai.skip_cash_fuel); those must not push her whole page out of the books (owner, 28 Nov 2026: the
    mid-November papers' 1,300 left 49,127 of her fuel out)."""
    papers = [e for e in entries if not str(e.get("source_id") or "").startswith(CASH_FUEL_PREFIX)]
    if cash_totals is None:
        return {half_key(e) for e in papers}
    booked: dict = {}
    for e in papers:
        k = half_key(e)
        booked[k] = booked.get(k, 0.0) + sum(float(l.get("debit") or 0) for l in e.get("acc_lines") or [] if l.get("account") == "6130")
    return {k for k, amt in booked.items() if amt >= 0.5 * float(cash_totals.get(k) or 0)}


def _sync_cash_fuel(lo: str, hi: str, vehicles: dict) -> int:
    try:
        rows = supabase.select_all("cash_fuel_lines", {"select": "id,branch,month,batch,day,amount,vehicle_id,driver_name,plate_read,checked,dup_of",
                                                       "day": f"gte.{lo}", "and": f"(day.lte.{hi})", "order": "id.asc"})
    except supabase.SupabaseError:
        return 0                                           # the cash-fuel tables are not there: nothing to book
    # a branch and half whose PAPERS already booked their fuel (booked before the bookkeeper did that half) keeps the papers' fuel: never both
    paper_fuel = supabase.select_all("acc_entries", {"select": "branch,entry_date,source_id,acc_lines!inner(account,debit)", "acc_lines.account": "eq.6130",
                                                     "source": "in.(midmonth,endmonth)", "entry_date": f"gte.{lo}", "and": f"(entry_date.lte.{hi})",
                                                     "order": "id.asc"})
    mine = [x for x in (cash_fuel_entry(r, vehicles.get(r.get("vehicle_id"))) for r in rows) if x]
    totals: dict = {}
    for x in mine:
        totals[half_key(x)] = totals.get(half_key(x), 0.0) + x["lines"][0]["debit"]
    covered = cash_fuel_covered_by_papers(paper_fuel, totals)
    entries = [x for x in mine if half_key(x) not in covered]
    supabase.delete("acc_entries", {"source_id": f"like.{CASH_FUEL_PREFIX}*", "entry_date": f"gte.{lo}", "and": f"(entry_date.lte.{hi})"})
    _insert_entries(entries)
    return len(entries)


def _missing_amount(start: date, end: date) -> int:
    rows = supabase.select_all("maintenance_events", {"select": "id,total_cost", "status": "eq.confirmed", "event_date": f"gte.{start.isoformat()}",
                                                      "and": f"(event_date.lte.{end.isoformat()})", "order": "id.asc"})
    return sum(1 for r in rows if not r.get("total_cost"))


INTERNAL = ("4150", "5060")


def _per_entry(rows: list[dict], accounts: dict) -> dict:
    """entry id -> (entry, the cost it books, or for a sales entry the revenue)."""
    per: dict = {}
    for r in rows:
        kind = accounts.get(r["account"], {}).get("kind")
        e, total = per.get(r["entry"]["id"], (r["entry"], 0.0))
        if kind in ("cogs", "expense"):
            total += _money(r["debit"])
        elif kind == "income":
            total += _money(r["credit"]) - _money(r["debit"])
        per[e["id"]] = (e, total)
    return per


def board_figures(rows: list[dict], accounts: dict, month: str) -> dict:
    """What acc_board.build needs from the period's lines of BOTH branches (pure): papers (this month's papers, part_counts), strays
    (lines of another month's mid / end-of-month papers dated here, by whose paper), loose (entries that are none of their row's
    papers: typed card fuel / pay, and every entry of a row that is one paper) and prog ((source | "cashfuel", branch that carries
    the cost) -> (entries, total)) for the rows the app books itself."""
    per = list(_per_entry(rows, accounts).values())
    src_feed = {src: f["key"] for f in FEEDS for src in feed_sources(f["key"])}
    strays: dict = {}
    loose: dict = {}
    for e, total in per:
        key = src_feed.get(e.get("source"))
        if not key or str(e.get("source_id") or "").startswith(CASH_FUEL_PREFIX) or entry_parts(key, e, month):
            continue
        owner = entry_parts(key, e)                       # another month's paper of a branch, or nobody's
        if owner and key in BRANCH_FEEDS:
            n, t = strays.setdefault(key, {}).get(owner[0], (0, 0.0))
            strays[key][owner[0]] = (n + 1, round(t + total, 2))
        else:
            n, t = loose.get(key, (0, 0.0))
            loose[key] = (n + 1, round(t + total, 2))
    prog: dict = {}
    for r in rows:
        e = r["entry"]
        k = "cashfuel" if str(e.get("source_id") or "").startswith(CASH_FUEL_PREFIX) else e.get("source")
        kind = accounts.get(r["account"], {}).get("kind")
        amount = _money(r["debit"]) if kind in ("cogs", "expense") else _money(r["credit"]) - _money(r["debit"]) if kind == "income" else None
        if amount is None:
            continue
        ids, t = prog.setdefault((k, r.get("branch")), (set(), 0.0))
        ids.add(e["id"])
        prog[(k, r.get("branch"))] = (ids, t + amount)
    return {"papers": part_counts(per, month), "strays": strays, "loose": loose,
            "prog": {k: (len(ids), round(t, 2)) for k, (ids, t) in prog.items()}}


def _board(month: str, half: Optional[int], company: list[dict], accounts: dict, missing_amount: int, route: Optional[dict],
           inbox_rows: list[dict]) -> dict:
    from app import acc_board, inbox
    fig = board_figures(company, accounts, month)
    files = inbox.file_batches(inbox_rows)
    marks = {(m["feed"], m["branch"]): m["status"] for m in supabase.select_all("acc_feed_marks", {
        "select": "feed,branch,status", "period": f"eq.{month}-0", "order": "feed.asc"})}
    return acc_board.build(month, half, fig["papers"], fig["strays"], fig["loose"], fig["prog"], files, marks, route, missing_amount)


def report(month: str, half: Optional[int] = None, branch: str = "") -> dict:
    """The page: the checklist and the P&L for a company month (or one half), one branch or both."""
    _require()
    if not re.fullmatch(r"\d{4}-\d{2}", month or ""):
        raise InvalidEntry("เดือนไม่ถูกต้อง")
    if half not in (None, 1, 2):
        raise InvalidEntry("งวดไม่ถูกต้อง")
    start, end = period_bounds(month, half)
    sync_program(start, end)
    accounts = _accounts()
    entries = {e["id"]: e for e in supabase.select_all("acc_entries", {"select": "id,entry_date,branch,source,source_id,party,description,doc_type,doc_no",
                                                                       "entry_date": f"gte.{start.isoformat()}", "and": f"(entry_date.lte.{end.isoformat()})", "order": "id.asc"})}
    ids = list(entries)
    every = []                    # the lines of both branches: the board of papers shows both, whatever branch the page is on
    for i in range(0, len(ids), 100):
        params = {"select": "entry_id,account,debit,credit,branch", "entry_id": f"in.({','.join(ids[i:i + 100])})", "order": "id.asc"}
        every += [{**r, "entry": entries[r["entry_id"]]} for r in supabase.select_all("acc_lines", params)]
    # both branches together: ice one branch sold the other is not a sale of the company (5060 / 4150)
    company = [r for r in every if r["account"] not in INTERNAL]
    rows = [r for r in every if r.get("branch") == branch] if branch else company
    counts: dict = {}
    per_entry = _per_entry(rows, accounts)
    for e, total in per_entry.values():
        key = e["source"]
        if str(e.get("source_id") or "").startswith(CASH_FUEL_PREFIX):
            key = CASH_FUEL_PREFIX + key          # the bookkeeper's cash fuel, booked under the half's papers: not the papers themselves
        n, t = counts.get(key, (0, 0.0))
        counts[key] = (n + 1, t + total)
    period_key = f"{month}-{half or 0}"
    marks = {m["feed"]: m["status"] for m in supabase.select_all("acc_feed_marks", {"select": "feed,status", "period": f"eq.{period_key}", "branch": f"eq.{branch or 'all'}", "order": "feed.asc"})}
    docs, fuel, files, elec = [], None, [], []
    try:
        from app import electricity
        elec = electricity.summary(branch)
    except supabase.SupabaseError:          # schema_v46 not applied yet
        pass
    try:
        from app import acc_files
        files = acc_files.for_month(month, branch)
    except supabase.SupabaseError:          # schema_v45 not applied yet
        pass
    file_counts: dict = {}
    for fl in files:
        if not half or int(fl["period"][-1]) in (half, 0):
            file_counts[fl["feed"]] = file_counts.get(fl["feed"], 0) + 1
    dropped: dict = {}
    inbox_rows: list = []
    try:
        from app import inbox
        inbox_rows = inbox.feed_file_rows(month)
        dropped = inbox.files_by_feed(inbox_rows, branch)
    except supabase.SupabaseError:          # schema_v92 (inbox_files) not applied yet
        pass
    try:
        from app import acc_docs
        docs = acc_docs.docs_for(start, end, branch)
        fuel = acc_docs.fuel_check(start, end, branch)
    except supabase.SupabaseError:          # schema_v42 not applied yet: the page works without the documents
        pass
    route = None
    if not half or half == 2:
        try:                                  # ยอดขายสายรถ (โปรแกรม): what is not typed / changed since booking, and whether ลงยอดใหม่ applies
            from app import acc_route_sales
            route = acc_route_sales.checklist(month)
        except Exception:                     # the checklist note is a help, never a reason for the page to fail
            route = None
    board = None
    try:
        board = _board(month, half, company, accounts, _missing_amount(start, end), route, inbox_rows)
    except Exception:                         # the board is one card of the page: the P&L must not fail with it
        logger.exception("accounting: the board of papers")
    if branch == "แก่งคอย":
        route = None
    return {"board": board, "month": month, "half": half, "branch": branch, "start": start.isoformat(), "end": end.isoformat(), "docs": docs, "fuel": fuel, "files": files, "electricity": elec,
            "pnl": pnl_tree(rows, accounts), "feeds": feed_status(half, counts, marks, _missing_amount(start, end), file_counts, dropped, branch, route,
                                                                    part_counts(per_entry.values(), month), month),
            "accounts": [{"code": a["code"], "en": a["name_en"], "th": a["name_th"], "kind": a["kind"], "section": a["section"]} for a in accounts.values() if a["active"]],
            "branches": list(BRANCHES)}


def add_entry(data: dict) -> dict:
    from app.service_plan import today_th
    _require()
    e = manual_entry(data, accounts=_accounts(), today=today_th())
    _insert_entries([e])
    return {"ok": True, "entry_date": e["entry_date"]}


def delete_entry(entry_id: str) -> None:
    _require()
    rows = supabase.select("acc_entries", {"select": "id,source", "id": f"eq.{entry_id}", "limit": "1"})
    if not rows:
        raise InvalidEntry("ไม่พบรายการนี้")
    if rows[0]["source"] in PROGRAM_SOURCES:
        raise InvalidEntry("รายการนี้มาจากบิลในโปรแกรม — แก้ที่บิลนั้นแทน")
    supabase.delete("acc_entries", {"id": f"eq.{entry_id}"})


def mark_feed(data: dict) -> dict:
    """"ไม่มีงวดนี้" / "ใส่ครบแล้ว" for a feed in a period (or undo)."""
    _require()
    feed, period, branch, status = data.get("feed"), str(data.get("period") or ""), data.get("branch") or "all", data.get("status")
    base, _, part = str(feed or "").partition(":")      # the board marks one paper of a row: "fuel_card:NM", "hq_salary:KK"
    if (base not in FEED_BY_KEY or (part and part not in [k for k, *_ in FEED_PARTS.get(base, [])]) or branch not in ("all", *BRANCHES)
            or not re.fullmatch(r"\d{4}-\d{2}-[012]", period)):
        raise InvalidEntry("ข้อมูลไม่ถูกต้อง")
    if status in (None, ""):
        supabase.delete("acc_feed_marks", {"feed": f"eq.{feed}", "period": f"eq.{period}", "branch": f"eq.{branch}"})
    elif status in ("none", "done"):
        supabase.insert("acc_feed_marks", [{"feed": feed, "period": period, "branch": branch, "status": status}], on_conflict="feed,period,branch")
    else:
        raise InvalidEntry("สถานะไม่ถูกต้อง")
    return {"ok": True}


# ------------------------------------------------------------------ the year at a glance (pure + reader)
def year_rows(lines: list[dict], accounts: dict, months: list[str], branch: str = "") -> dict:
    """Big lines only, month by month: revenue, cogs, gross profit, selling, admin, other income, net profit -- and the year's top
    accounts. lines = [{account, debit, credit, date}] (date = entry date, ISO)."""
    def cm(d: str) -> str:
        y, m, dd = int(d[:4]), int(d[5:7]), int(d[8:10])
        if dd >= 26:
            y, m = _add_month(y, m, 1)
        return f"{y}-{m:02d}"
    per = {m: {k: 0.0 for k, _, _ in SECTIONS} for m in months}
    acc_tot: dict = {}
    for ln in lines:
        if not branch and ln["account"] in INTERNAL:
            continue
        a = accounts.get(ln["account"])
        m = cm(ln["date"])
        if not a or a["kind"] not in ("income", "cogs", "expense") or m not in per:
            continue
        amt = (_money(ln["credit"]) - _money(ln["debit"])) if a["kind"] == "income" else (_money(ln["debit"]) - _money(ln["credit"]))
        per[m][a["section"]] += amt
        acc_tot[a["code"]] = acc_tot.get(a["code"], 0.0) + amt
    out = []
    for m in months:
        s = {k: round(v, 2) for k, v in per[m].items()}
        gross = round(s["revenue"] - s["cogs"], 2)
        operating = round(gross - s["selling"] - s["admin"] + s["other"], 2)
        out.append({"month": m, **s, "gross_profit": gross, "expenses": round(s["selling"] + s["admin"], 2), "operating_profit": operating,
                    "net_profit": round(operating - s["finance"], 2)})
    top = sorted(({"code": c, "en": accounts[c]["name_en"], "th": accounts[c]["name_th"], "section": accounts[c]["section"], "total": round(t, 2)}
                  for c, t in acc_tot.items() if abs(t) >= 1), key=lambda x: -abs(x["total"]))
    return {"months": out, "accounts": top}


def year(branch: str = "", count: int = 12) -> dict:
    """The last `count` company months up to this one (only months that have anything booked)."""
    _require()
    t = date.today()
    y, m = (t.year, t.month) if t.day <= 25 else _add_month(t.year, t.month, 1)
    months = []
    for _ in range(count):
        months.insert(0, f"{y}-{m:02d}")
        y, m = _add_month(y, m, -1)
    start, end = period_bounds(months[0])[0], period_bounds(months[-1])[1]
    entries = {e["id"]: e["entry_date"] for e in supabase.select_all("acc_entries", {"select": "id,entry_date", "entry_date": f"gte.{start.isoformat()}",
                                                                                    "and": f"(entry_date.lte.{end.isoformat()})", "order": "id.asc"})}
    params = {"select": "entry_id,account,debit,credit", "order": "id.asc"}
    if branch:
        params["branch"] = f"eq.{branch}"
    lines = [{**ln, "date": entries[ln["entry_id"]]} for ln in supabase.select_all("acc_lines", params) if ln["entry_id"] in entries]
    out = year_rows(lines, _accounts(), months, branch)
    out["months"] = [x for x in out["months"] if x["revenue"]]      # a month with costs but no sales booked yet would read as a loss
    return out
