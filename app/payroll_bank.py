"""
ไฟล์โอนธนาคาร -- the bank's own bulk transfer file (.xls) of a pay month, made from the pay page (owner, 29 Dec 2026: "i need you to be able
to have a button for me to export"), so nobody types the accounts and amounts in by hand. It makes a file only: it sends no money.

The file, cell for cell as the bank took it for 10/2569 and 11/2569: one sheet, no heading. Row 1 is the company's line (B = H): the
transfer date DDMMYYYY in Q, the number of transfers in T and the total in U, all text. Then a line a transfer (B = D): the running number
in D, the 10-digit account in I, the account's name in J, the date again in R, the baht in AA (a number). Every other cell never changes.
Those cells, the company's and the paying account among them, are not in this code: the owner uploads the last file once and they are kept
in pay_bank_setup (schema_v151.sql). One file for all three forms, แก่งคอย too, as HQ always sent it.

Rules:
  * only when all three forms may be exported (payroll.export_status) and the figures are the ones the owner saw;
  * its people are the pay page's own โอนธนาคาร people: held, cash and 0.00 are out, and the total must equal the page's or no file;
  * someone without a full account stops it, by name;
  * the name is the account's name as the bank's file has it, titles too: the bank may check it, so it is not tidied beyond its spaces;
  * uploading a file fills only accounts that are empty. One that differs is said by name and never written over;
  * a note is only for what is NEW since the last file made (owner, 29 Dec 2026: "why are these still here", "that will be an unnecessary
    button"): two people newly on one account, an own name used for the first time, an account that changed. Making the file is what
    clears them: it keeps, a person, the account's fingerprint and the name (pay_bank_sent, schema_v153.sql). Notes never touch the file.
No answer here carries an account number; only the file does.
"""
from __future__ import annotations

import hashlib
import io
import logging
import re
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from typing import Optional

from app import payroll as pw
from app import payroll_export as px

logger = logging.getLogger(__name__)
XLS = "application/vnd.ms-excel"
SHEET = "Sheet1"
FORM_ORDER = ("fac", "drv", "kk")                  # the order of the bank's own file, each by employee number
SEQ, ACCOUNT, NAME, LINE_DATE, BAHT = 3, 8, 9, 17, 26            # D I J R AA of a transfer's line
HEAD_DATE, HEAD_COUNT, HEAD_TOTAL = 16, 19, 20                   # Q T U of the company's line
WIDTHS = {0: 992, 1: 544, 2: 2336, 3: 1088, 4: 1920, 5: 1504, 6: 5568, 7: 3776, 8: 3700, 9: 8200, 10: 1600, 11: 1184, 12: 1856, 13: 3584,
          14: 3072, 15: 1696, 16: 4032, 17: 2784, 18: 2912, 19: 1184, 20: 2816, 21: 640, 22: 640, 23: 640, 24: 640, 25: 1024, 26: 2600}
MAX_BYTES = 5 * 1024 * 1024
AHEAD_DAYS = 60
NEEDS = "schema_v151.sql"
NEED = f"ต้องรันไฟล์ {NEEDS} ใน Supabase ก่อน"
NOT_THE_FILE = "ไฟล์นี้ไม่ใช่ไฟล์โอนของธนาคาร (.xls แบบที่ส่งธนาคาร)"


class BankError(pw.PayrollError):
    pass


# --------------------------------------------------------------------------------------------- the file, read and written (pure)
def digits(v) -> str:
    """An account cell as its digits: the bank's file holds some as text and some as numbers. A number that lost a leading 0 gets it back
    only from 9 digits up; anything else stays as it is and is refused by good()."""
    if isinstance(v, float) and v.is_integer():
        v = str(int(v)).zfill(10) if v >= 10 ** 8 else str(int(v))
    return re.sub(r"[\s\-]", "", str(v or ""))


def good(account: str) -> bool:
    return bool(re.fullmatch(r"\d{10}", account or ""))


def squeeze(name) -> str:
    return re.sub(r"\s+", " ", str(name or "")).strip()


def key(name) -> str:
    """A name to compare by: no title, no spaces."""
    from app.employees import split_prefix
    return re.sub(r"\s+", "", split_prefix(squeeze(name))[1]).lower()


def _cells(sh, r: int, skip: tuple) -> list[list]:
    out = []
    for c in range(sh.row_len(r)):
        v = sh.cell_value(r, c)
        if c not in skip and v != "" and sh.cell_type(r, c) in (1, 2):
            out.append([c, v])
    return out


def read(data: bytes, file_name: str = "") -> dict:
    """The bank's file -> {header, line, file_start, rows: [{account, name, baht}], date}. Refused unless its own count and total are
    right and the fixed cells are the same on every line: anything else is not the file this module knows how to write."""
    import xlrd
    if data[:4] != b"\xd0\xcf\x11\xe0":
        raise BankError(NOT_THE_FILE)
    try:
        sh = xlrd.open_workbook(file_contents=data, ragged_rows=True).sheet_by_index(0)
        val = lambda r, c: sh.cell_value(r, c) if c < sh.row_len(r) else ""
        lines = [r for r in range(1, sh.nrows) if any(str(x).strip() for x in sh.row_values(r))]
        if val(0, 1) != "H" or not lines or any(val(r, 1) != "D" for r in lines):
            raise BankError(NOT_THE_FILE)
        rows = [{"account": digits(val(r, ACCOUNT)), "name": squeeze(val(r, NAME)), "baht": Decimal(str(val(r, BAHT)))} for r in lines]
        said = (int(float(val(0, HEAD_COUNT))), Decimal(str(val(0, HEAD_TOTAL))))
    except BankError:
        raise
    except Exception:
        raise BankError(NOT_THE_FILE) from None                  # never the reader's own words: they may quote a cell
    if said != (len(rows), sum(r["baht"] for r in rows)):
        raise BankError("จำนวนคนหรือยอดรวมบนหัวไฟล์ไม่ตรงกับรายการในไฟล์ — ตรวจไฟล์ก่อน")
    fixed = [_cells(sh, r, (SEQ, ACCOUNT, NAME, LINE_DATE, BAHT)) for r in lines]
    if any(f != fixed[0] for f in fixed):
        raise BankError("ช่องคงที่ในไฟล์ไม่เหมือนกันทุกแถว — ใช้เป็นแบบไม่ได้")
    m = re.match(r"(.+?)\d{8}\D*(?:\(\d+\)\s*)?\.xls$", file_name or "", re.I)
    return {"header": _cells(sh, 0, (HEAD_DATE, HEAD_COUNT, HEAD_TOTAL)), "line": fixed[0], "file_start": m.group(1) if m else "", "rows": rows,
            "date": str(val(0, HEAD_DATE))}


def plain(total: Decimal) -> str:
    """The total as the bank's file writes it: no comma, no decimals when whole (577297), else two."""
    return str(int(total)) if total == int(total) else f"{total:.2f}"


def write(setup: dict, rows: list[dict], day: date) -> bytes:
    """The bank's file: rows = [{account, name, baht}] in order. One font and size, every account as text."""
    import xlwt
    font = "font: name Browallia New, height 320;"
    text = xlwt.easyxf(font, num_format_str="@")
    wb = xlwt.Workbook(encoding="cp874")
    sh = wb.add_sheet(SHEET)
    for c, w in WIDTHS.items():
        sh.col(c).width = w
        sh.col(c).set_style(text)
    on = day.strftime("%d%m%Y")
    total = sum((Decimal(str(r["baht"])) for r in rows), Decimal(0))
    head = [*setup["header"], [HEAD_DATE, on], [HEAD_COUNT, str(len(rows))], [HEAD_TOTAL, plain(total)]]
    for c, v in head:
        sh.write(0, c, v, text)
    for i, r in enumerate(rows, 1):
        for c, v in [*setup["line"], [SEQ, str(i)], [ACCOUNT, r["account"]], [NAME, r["name"]], [LINE_DATE, on], [BAHT, float(r["baht"])]]:
            sh.write(i, c, v, text)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


# --------------------------------------------------------------------------------------------- the month's people (pure)
def who(p: dict) -> str:
    return " ".join(x for x in (p.get("code"), p.get("name")) if x)


def bank_people(answer: dict) -> list[dict]:
    """The pay page's โอนธนาคาร people in the file's order. 0.00 is out; someone whose รับสุทธิ is not known yet stays (his form is not
    ready then, so no file is made without him)."""
    out = [p for p in answer.get("people") or [] if p.get("money") and p["money"]["paid_by"] == "bank" and not p.get("hold")]
    out = [p for p in out if (p["money"]["net"] or {}).get("value") is None or abs(p["money"]["net"]["value"]) >= 0.005]
    return sorted(out, key=lambda p: (FORM_ORDER.index(p["money"]["form"]), p.get("code") or ""))


def page_total(answer: dict) -> Decimal:
    """The page's own โอนธนาคาร total over the three forms."""
    return sum((Decimal(str(answer["forms"][f]["totals"]["pay"]["bank"]["net"])) for f in FORM_ORDER), Decimal(0))


def seen(answer: dict) -> str:
    return "-".join(answer["export"][f]["fingerprint"] for f in FORM_ORDER)


def first_date(month: str, today: date) -> date:
    """The transfer date offered: the 1st after the period, as HQ's files (01/12/2026 for 11/2026), never a day already gone."""
    y, m = map(int, pw.add_month(month, 1).split("-"))
    return max(date(y, m, 1), today)


def mark(account) -> str:
    """An account as a fingerprint, to tell later that it is the same one without keeping the number again."""
    return hashlib.sha256(digits(account).encode()).hexdigest()


def status(answer: dict, accounts: dict, setup: Optional[dict], files: list[dict], today: date, sent: Optional[dict] = None) -> dict:
    """What the card says, and what export() checks: ok, or everything that stops the file. No account number in it.
    sent = {employee id: {account_mark, name}} as the last file made had him: what is still so is not said again."""
    month = answer["month"]
    exp = answer["export"]
    if any(exp[f]["hq"] for f in FORM_ORDER):
        return {"show": False}
    people = bank_people(answer)
    waits = [{"label": exp[f]["label"], "n": exp[f]["n"]} for f in FORM_ORDER if not exp[f]["ok"]]
    acc = lambda p: (accounts.get(str(p["id"])) or {})
    missing = [{"id": str(p["id"]), "who": who(p)} for p in people if not good(digits(acc(p).get("account")))]
    before = lambda p: (sent or {}).get(str(p["id"])) or {}
    same = lambda p: before(p).get("account_mark") == mark(acc(p).get("account"))
    by_account: dict = {}
    for p in people:
        a = digits(acc(p).get("account"))
        if good(a):
            by_account.setdefault(a, []).append(p)
    shared = [{"who": [who(p) for p in ps], "holder": next((acc(p)["holder"] for p in ps if acc(p).get("holder")), "")}
              for ps in by_account.values() if len(ps) > 1 and not all(same(p) for p in ps)]
    unnamed = [who(p) for p in people if good(digits(acc(p).get("account"))) and not acc(p).get("holder")
               and not (same(p) and before(p).get("name") == squeeze(p.get("name")))]
    moved = [who(p) for p in people if good(digits(acc(p).get("account"))) and before(p) and not same(p)]
    unknown = [who(p) for p in answer.get("people") or [] if p.get("money") and not p.get("hold") and p["money"]["paid_by"] not in ("bank", "cash")
               and abs((p["money"]["net"] or {}).get("value") or 0) >= 0.005]
    total = page_total(answer)
    fp = seen(answer)
    made = [{"at_th": pw.dmy_hm(f.get("made_at")), "by": f.get("made_by") or "", "people": f["people"], "total": float(f["total"]),
             "pay_date": str(f["pay_date"]), "changed": f.get("fingerprint") != fp} for f in files]
    return {"show": True, "month": month, "ok": bool(setup and people and not waits and not missing), "setup": bool(setup), "waits": waits,
            "missing": missing, "shared": shared, "unnamed": unnamed, "moved": moved, "unknown": unknown, "people": len(people), "total": float(total),
            "fingerprint": fp, "date": first_date(month, today).isoformat(), "made": made}


def file_rows(answer: dict, accounts: dict, names: dict) -> list[dict]:
    """The file's lines. names = {employee id: his own name with its title}, for an account whose name is not on file."""
    out = []
    for p in bank_people(answer):
        a = accounts.get(str(p["id"])) or {}
        baht = Decimal(str(p["money"]["net"]["value"]))
        if baht <= 0:
            raise BankError(f"รับสุทธิไม่ถูกต้อง: {who(p)}")
        out.append({"account": digits(a.get("account")), "name": a.get("holder") or names.get(str(p["id"])) or squeeze(p.get("name")), "baht": baht})
    if sum((r["baht"] for r in out), Decimal(0)) != page_total(answer):
        raise BankError("ยอดรวมของไฟล์ไม่ตรงกับยอดโอนธนาคารบนหน้านี้ — ยังไม่ทำไฟล์ กดโหลดใหม่แล้วลองอีกครั้ง")
    return out


# --------------------------------------------------------------------------------------------- last month's file against IceBox (pure)
def compare(rows: list[dict], staff: list[dict]) -> dict:
    """The uploaded file's lines against the people paid by bank. staff = [{id, code, name, account, holder}].
    fill: no account on file, one line of the file with his very name; names: the account's name to keep; differs: his name is in the file
    with another account (said, never written); unknown: lines nobody has; none: still without an account."""
    by_account = {r["account"]: r["name"] for r in rows}
    by_name: dict = {}
    for r in rows:
        by_name.setdefault(key(r["name"]), set()).add(r["account"])
    same_name: dict = {}
    for s in staff:
        same_name.setdefault(key(s["name"]), []).append(s)
    fill, names, differs, none, used = [], [], [], [], set()
    for s in staff:
        mine = digits(s.get("account"))
        there = by_name.get(key(s["name"])) or set()
        one = next(iter(there)) if len(there) == 1 and len(same_name[key(s["name"])]) == 1 else ""
        if mine:
            if mine in by_account:
                used.add(mine)
                if by_account[mine] != (s.get("holder") or ""):
                    names.append({"id": s["id"], "who": who(s), "holder": by_account[mine]})
            elif there:
                used |= there
                differs.append({"id": s["id"], "who": who(s)})
        elif good(one):
            used.add(one)
            fill.append({"id": s["id"], "who": who(s), "holder": by_account[one], "account": one})
        else:
            none.append({"id": s["id"], "who": who(s)})
    unknown = [r["name"] for r in rows if r["account"] not in used]
    return {"fill": fill, "names": names, "differs": differs, "none": none, "unknown": unknown}


# --------------------------------------------------------------------------------------------- the database
def _tables(fn):
    from app import supabase
    try:
        return fn()
    except supabase.SupabaseError as exc:
        if any(x in str(exc) for x in pw.NO_TABLE + pw.NO_COLUMN):
            raise BankError(NEED) from None
        raise


def _setup() -> Optional[dict]:
    from app import supabase
    got = supabase.select("pay_bank_setup", {"select": "header,line,file_start", "id": "eq.1"})
    return got[0] if got else None


def _files(month: str) -> list[dict]:
    from app import supabase
    return supabase.select("pay_bank_files", {"select": "pay_date,people,total,fingerprint,made_by,made_at", "month": f"eq.{month}", "order": "id.desc", "limit": "5"})


def _sent() -> dict:
    """{employee id: {account_mark, name}}. Not readable = nothing is known, so every note shows; the file itself never waits for it."""
    from app import supabase
    try:
        rows = supabase.select_all("pay_bank_sent", {"select": "employee_id,account_mark,name", "order": "employee_id.asc"})
    except supabase.SupabaseError as exc:
        logger.warning("bank file: what was sent before could not be read (%s)", type(exc).__name__)
        return {}
    return {str(r["employee_id"]): r for r in rows}


def _keep_sent(answer: dict, accounts: dict) -> None:
    from app import supabase
    now = datetime.now(timezone.utc).isoformat()
    try:
        supabase.insert("pay_bank_sent", [{"employee_id": str(p["id"]), "account_mark": mark(accounts[str(p["id"])]["account"]), "name": squeeze(p.get("name")),
                                           "month": answer["month"], "sent_at": now} for p in bank_people(answer)], on_conflict="employee_id")
    except supabase.SupabaseError as exc:                         # the file is made and right: its notes only stay a while longer
        logger.warning("bank file: what was sent could not be kept (%s)", type(exc).__name__)


def _answer(month, today: date, fresh: bool) -> dict:
    answer = pw.load(pw.parse_month(month), today, fresh=fresh)
    if not answer.get("ready"):
        raise BankError("หน้าคิดเงินยังไม่พร้อม")
    return answer


def look(month, today: date) -> dict:
    """GET /api/payroll/bank (the owner only)."""
    answer = _answer(month, today, False)
    return _tables(lambda: status(answer, px.bank_rows(), _setup(), _files(answer["month"]), today, _sent()))


def upload(data: bytes, file_name: str, save: bool, by: str) -> dict:
    """POST /api/payroll/bank/template (the owner only): what the last file holds that IceBox does not, by name; save = keep it. Worked out
    afresh on save, so nothing is written that was not in the file sent with the press."""
    from app import supabase
    if len(data) > MAX_BYTES:
        raise BankError("ไฟล์ใหญ่เกินไป")
    got = read(data, file_name)
    have = _tables(px.bank_rows)
    staff = [{"id": str(e["id"]), "code": e.get("code"), "name": e.get("full_name"), **{k: have[str(e["id"])][k] for k in ("account", "holder")}}
             for e in supabase.select_all("employees", {"select": "id,code,full_name", "order": "code.asc"})
             if (have.get(str(e["id"])) or {}).get("paid_by") == "bank"]
    out = compare(got["rows"], staff)
    if save:
        for f in out["fill"]:
            px.fill_bank(f["id"], f["account"], f["holder"])
        for n in out["names"]:
            px.fill_bank(n["id"], None, n["holder"])
        _tables(lambda: supabase.insert("pay_bank_setup", [{"id": 1, "header": got["header"], "line": got["line"], "file_start": got["file_start"],
                                                            "source": squeeze(file_name)[:200], "saved_by": by or "",
                                                            "saved_at": datetime.now(timezone.utc).isoformat()}], on_conflict="id"))
    out["fill"] = [{k: v for k, v in f.items() if k != "account"} for f in out["fill"]]
    return {**out, "saved": save, "people": len(got["rows"]), "total": float(sum(r["baht"] for r in got["rows"])),
            "date": got["date"]}


def export(month, day, fingerprint, by: str, today: date) -> tuple[bytes, str]:
    """POST /api/payroll/bank/export (the owner only): (the file, its name). Everything status() asks for, read afresh."""
    from app import supabase
    try:
        on = date.fromisoformat(str(day or ""))
    except ValueError:
        raise BankError("เลือกวันที่โอนก่อน") from None
    if not today <= on <= today + timedelta(days=AHEAD_DAYS):
        raise BankError("วันที่โอนต้องเป็นวันนี้หรือหลังจากนี้ ไม่เกิน 60 วัน")
    answer = _answer(month, today, True)
    accounts, setup = _tables(px.bank_rows), _tables(_setup)
    st = status(answer, accounts, setup, [], today)
    if not st["show"]:
        raise BankError("งวดนี้ HQ คิดและจ่ายแล้ว")
    if not st["setup"]:
        raise BankError("ยังไม่มีแบบไฟล์ของธนาคาร — อัปโหลดไฟล์โอนครั้งก่อนก่อน")
    if st["waits"]:
        raise pw.PayrollConflict("ยังทำไฟล์ไม่ได้ — " + " · ".join(f"{w['label']} ค้าง {w['n']:,} รายการ" for w in st["waits"]))
    if st["missing"]:
        raise BankError("ยังไม่มีเลขบัญชี: " + ", ".join(m["who"] for m in st["missing"]))
    if not st["people"]:
        raise BankError("งวดนี้ไม่มีคนที่จ่ายทางโอนธนาคาร")
    if not fingerprint or fingerprint != st["fingerprint"]:
        raise pw.PayrollConflict(px.CHANGED)
    names = {str(e["id"]): squeeze(f"{e.get('prefix') or ''}{e.get('full_name') or ''}")
             for e in supabase.select_all("employees", {"select": "id,prefix,full_name", "order": "id.asc"})}
    rows = file_rows(answer, accounts, names)
    data = write(setup, rows, on)
    back = read(data, "")                                        # read again as the bank will: the very people, accounts and baht
    if [(r["account"], r["name"], r["baht"]) for r in back["rows"]] != [(r["account"], r["name"], r["baht"]) for r in rows]:
        raise BankError("ไฟล์ที่ทำอ่านกลับไม่ตรง — ยังไม่ดาวน์โหลด")
    supabase.insert("pay_bank_files", [{"month": answer["month"], "pay_date": on.isoformat(), "people": len(rows), "total": float(sum(r["baht"] for r in rows)),
                                        "fingerprint": st["fingerprint"], "made_by": by or ""}])
    _keep_sent(answer, accounts)
    return data, f"{setup.get('file_start') or 'bank-transfer-'}{on.strftime('%d%m%Y')}.xls"
