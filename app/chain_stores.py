"""
ร้านสาขา: every chain store the route trucks deliver to (7-11, Big C, Lotus's, CJ), and the pool of 7-11 เปิดใหม่ (owner, 22-24 Dec 2026).

* A chain store IS a row of a driver's sheet (sale_route_customers) -- "7-11 ปตท. ตะกุด (รหัสสาขา 11815)", วางบิล, the chain's แพ็ค price.
  chain_stores keeps one record per branch code beside it (chain, code, the chain's own name, CP's dates, the sheet row it is), so the
  office can look a branch up by its code, see which รถสาย has it, and see the ones no รถสาย has yet. The sheet row stays the truth for
  the route, the order, the price: nothing here is typed twice. `sync` reads the sheets and keeps the records in step (a shop added,
  moved to another truck, re-priced or dropped on the sheet shows here by itself, with a line in its history).
* 7-11 เปิดใหม่: CP ALL mails "แจ้งข้อมูลร้านจากระบบ Pre-Opening Data" with รายงานข้อมูล_Supplier DD-MM-YYYY.xls -- five sheets: new stores
  (Pre-Opening), ร้านเลื่อนเปิด, ร้านรีโนเวท, ร้านปิดดำเนินการ, แก้ไขข้อมูลร้าน -- and, for a new store, a map workbook <code>rc_m.xlsx. A new
  store waits in the pool (a chain_stores record with no sheet row) until the office picks its รถสาย; then it is added to that driver's
  sheet with the name, วางบิล and the chain's price already filled, from the pool page or from the sheet's own เพิ่มลูกค้า window.
* The files come in by themselves: a small Google Apps Script in the owner's Gmail posts each new attachment to /api/chain-mail/in with
  a key the owner makes on the page (only its sha256 is kept). A file can also be dropped on the page. A file is read once (by its
  sha256), a notice is kept once (by what it says), so a mail forwarded twice changes nothing.
* CP's notices about a store already on a sheet (renovation, closure, a moved opening day) are SHOWN against the store. Nothing is ever
  taken off a sheet by itself: เลิกส่ง is a button.
* Drivers cannot add a shop or change a price (app/route_sales.py); a branch code is on one sheet only.
* Big C (owner, 24 Dec 2026: "yes go ahead"): its "นำส่ง PO New Store <code>_ICE" mails join the same pool -- the first carries the PO
  as a PDF (the branch, the first delivery day, the address), a second one the branch's name and coordinates in its text. Lotus's sends
  no such mail.
* Where a branch is (owner, 24 Dec 2026, of CP's picture in a popup: "this is bad design ... have a google maps link and latitude long
  should be formatted"): the coordinates are kept as numbers -- Big C's from its mail, 7-11's read once off CP's map picture (they are
  only IN the picture) and waiting for the owner's ยืนยัน, or pasted by the owner -- and the page draws a real map with the trucks whose
  stored routes pass closest (app/gps_near.py).
"""
import hashlib
import io
import json
import re
from collections import Counter
from datetime import date, datetime, timedelta, timezone
from typing import Optional

# key -> what is written on the sheet, the pattern a sheet name starts with, the contract price when no sheet row says otherwise,
# and `fixed`: the price is the chain's, not the shop's (CJ shops have their own prices on today's sheets).
CHAINS = {
    "7-11": {"label": "7-11", "prefix": "7-11", "start": r"7-11", "prices": {"pack": 115}, "fixed": True, "digits": 5},
    "bigc": {"label": "Big C", "prefix": "Big C", "start": r"big\s*c", "prices": {"pack": 119}, "fixed": True, "digits": 0},
    "lotus": {"label": "Lotus's", "prefix": "Lotus's", "start": r"lotus\s*[’'`]?\s*s?", "prices": {"pack": 100}, "fixed": True, "digits": 0},
    "cj": {"label": "CJ", "prefix": "CJx", "start": r"cj\s*x?\.?", "prices": {"pack": 119}, "fixed": False, "digits": 0},
}
_START = {k: re.compile(rf"^\s*{v['start']}(?![a-z0-9])", re.I) for k, v in CHAINS.items()}
_CODE = re.compile(r"(?:รหัส)?สาขา\s*(\d{3,6})")
_CODE_PART = re.compile(r"\(?\s*/?\s*(?:รหัส)?สาขา\s*\d*\s*\)?")
NOTICE_KINDS = ("preopen", "postpone", "renovate", "close", "edit")


class ChainError(ValueError):
    """Refused, with a message shown to the office as it is."""


# ============================================================================================ names (pure)
def chain_of(name: Optional[str]) -> Optional[str]:
    """Which chain a sheet row is: only by how its name STARTS ("อาหารตามสั่ง (ข้าง 7-11)" is not a 7-11)."""
    for key, rx in _START.items():
        if rx.search(name or ""):
            return key
    return None


def code_of(name: Optional[str]) -> Optional[str]:
    m = _CODE.search(name or "")
    return m.group(1) if m else None


def _spaces(s) -> str:
    return re.sub(r"\s+", " ", str(s if s is not None else "")).strip()


def bare_name(name: Optional[str]) -> str:
    """The branch's own name: the sheet name without the chain in front and the (รหัสสาขา ...) part."""
    s = _spaces(name)
    for rx in _START.values():
        s2 = rx.sub("", s, count=1)
        if s2 != s:
            s = s2
            break
    s = _CODE_PART.sub(" ", s)
    return _spaces(s).strip(" /").strip()


def clean_code(code) -> str:
    s = str(code if code is not None else "").strip()
    if not re.fullmatch(r"\d{3,6}", s):
        raise ChainError("รหัสสาขาเป็นตัวเลข 3-6 หลัก")
    return s


def sheet_name(chain: str, code: str, name: str) -> str:
    """How a chain store is written on a driver's sheet -- one way for all of them, so the code can always be read back."""
    if chain not in CHAINS:
        raise ChainError("ไม่รู้จักเครือนี้")
    n = bare_name(name)
    if chain == "7-11":
        n = re.sub(r"^PTTOR\b\s*", "ปตท. ", n, flags=re.I)          # CP writes PTTOR, the sheets write ปตท.
    if not n:
        raise ChainError("ใส่ชื่อสาขา")
    return f"{CHAINS[chain]['prefix']} {n} (รหัสสาขา {clean_code(code)})"[:120]


# ============================================================================================ CP's report (pure)
def cp_date(v) -> Optional[str]:
    """'20/11/2026', '27/10/2026 8:00:00', a พ.ศ. year, an Excel date -> '2026-11-20'. Anything else -> None (never guessed)."""
    if isinstance(v, datetime):
        return v.date().isoformat()
    if isinstance(v, date):
        return v.isoformat()
    m = re.match(r"\s*(\d{1,2})[/-](\d{1,2})[/-](\d{4})", str(v if v is not None else ""))
    if not m:
        return None
    y = int(m.group(3))
    y = y - 543 if y > 2400 else y
    try:
        return date(y, int(m.group(2)), int(m.group(1))).isoformat()
    except ValueError:
        return None


def cp_stamp(v) -> Optional[str]:
    """'27/10/2026 8:00:00' -> '2026-10-27 08:00' (a date with no time stays a date)."""
    d = cp_date(v)
    if not d:
        return None
    if isinstance(v, datetime):
        return f"{d} {v:%H:%M}" if (v.hour or v.minute) else d
    m = re.search(r"\s(\d{1,2}):(\d{2})", str(v))
    return f"{d} {int(m.group(1)):02d}:{m.group(2)}" if m else d


def report_date(filename: Optional[str], subject: Optional[str]) -> Optional[str]:
    """The day CP made the report: in the file's name (รายงานข้อมูล_Supplier 29-10-2026.xls), else in the mail's subject."""
    for text in (filename, subject):
        for m in re.finditer(r"(\d{1,2})[/-](\d{1,2})[/-](\d{4})", text or ""):
            d = cp_date(m.group(0))
            if d:
                return d
    return None


def workbook_rows(data: bytes) -> dict:
    """An .xls or .xlsx as {sheet name: rows of cell values} ('' for an empty cell, dates as datetimes)."""
    if data[:4] == b"PK\x03\x04":
        import openpyxl
        wb = openpyxl.load_workbook(io.BytesIO(data), read_only=True, data_only=True)
        return {ws.title: [["" if c is None else c for c in row] for row in ws.iter_rows(values_only=True)] for ws in wb.worksheets}
    import xlrd
    try:
        wb = xlrd.open_workbook(file_contents=data)
    except Exception as exc:                          # xlrd raises its own and plain errors for a file that is not a workbook
        raise ChainError("เปิดไฟล์ไม่ได้ ไม่ใช่ไฟล์ Excel") from exc
    out = {}
    for sh in wb.sheets():
        rows = []
        for r in range(sh.nrows):
            row = []
            for c in range(sh.ncols):
                cell = sh.cell(r, c)
                if cell.ctype == xlrd.XL_CELL_DATE:
                    try:
                        row.append(xlrd.xldate_as_datetime(cell.value, wb.datemode))
                        continue
                    except Exception:
                        pass
                row.append(cell.value)
            rows.append(row)
        out[sh.name] = rows
    return out


def _cell(v) -> str:
    if isinstance(v, float) and v.is_integer():
        v = int(v)
    if isinstance(v, (datetime, date)):
        return v.strftime("%d/%m/%Y")
    return _spaces(v)


def _cp_code(v) -> str:
    """CP's รหัสสาขา is five digits; Excel may have dropped the zeros in front."""
    s = re.sub(r"\D", "", _cell(v))
    return s.zfill(5) if s else ""


_SHEETS = {"Pre-Opening": "preopen", "ร้านเลื่อนเปิด": "postpone", "ร้านรีโนเวท": "renovate", "ร้านปิดดำเนินการ": "close", "แก้ไขข้อมูลร้าน": "edit"}
# kind -> {our field: (CP's header, how it is read)}; the place columns are the same on every sheet
_PLACE = {"tambon": ("ตำบล/แขวง", _cell), "amphoe": ("อำเภอ/เขต", _cell), "province": ("จังหวัด", _cell), "zip": ("รหัสไปรษณีย์", _cell), "region": ("ภาค", _cell)}
_FIELDS = {
    "preopen": {"open_date": ("วันที่เปิดร้าน", cp_date), "deliver_date": ("วันส่งสินค้าเข้าร้าน", cp_date)},
    "postpone": {"old_open_date": ("วันที่เปิดร้านเดิม", cp_date), "open_date": ("วันที่เปิดร้านใหม่", cp_date), "deliver_date": ("วันที่รับของสดใหม่", cp_date)},
    "renovate": {"from": ("วันที่เริ่มต้น", cp_date), "to": ("วันที่สิ้นสุด", cp_date), "open_date": ("วันที่เปิดร้าน Renovate", cp_date),
                 "stop_at": ("วันที่งดรับสินค้า", cp_stamp), "resume_at": ("วันที่เริ่มรับสินค้า", cp_stamp)},
    "close": {"close_date": ("วันที่ปิดร้าน", cp_date), "reopen_date": ("วันที่เปิดร้าน (กรณีปิดชั่วคราว)", cp_date), "status": ("สถานะของร้าน", _cell),
              "stop_date": ("วันที่งดรับสินค้าของสด", cp_date), "resume_date": ("วันที่เริ่มรับสินค้าของสด", cp_date)},
    "edit": {"open_date": ("วันที่เปิดร้าน", cp_date), "subject": ("Subject", _cell)},
}


def read_report(sheets: dict) -> dict:
    """CP's report as notices: [{kind, code, name, data}] in the report's own order, and what could not be read (`problems`).
    Columns are found by their header, so a column CP adds or moves does not shift the others."""
    if "Pre-Opening" not in sheets or not any(k in sheets for k in list(_SHEETS)[1:]):
        raise ChainError("ไม่ใช่ไฟล์รายงานข้อมูลร้านของ CP (ไม่มีแผ่น Pre-Opening)")
    notices, problems = [], []
    for sheet, kind in _SHEETS.items():
        rows = sheets.get(sheet) or []
        head_at = next((i for i, r in enumerate(rows) if any(_cell(c) == "รหัสสาขา" for c in r)), None)
        if head_at is None:
            if rows:
                problems.append(f"{sheet}: ไม่พบหัวตาราง")
            continue
        col = {}
        for i, h in enumerate(rows[head_at]):
            col.setdefault(_cell(h), i)                # the first column of a name (a header is never repeated on CP's sheets)
        get = lambda row, h: row[col[h]] if h in col and col[h] < len(row) else ""      # noqa: E731
        for row in rows[head_at + 1:]:
            code = _cp_code(get(row, "รหัสสาขา"))
            if not code:
                continue
            data = {}
            for field, (header, read) in {**_FIELDS[kind], **_PLACE}.items():
                raw = get(row, header)
                val = read(raw)
                data[field] = val if val not in ("",) else None
                if read in (cp_date, cp_stamp) and val is None and _cell(raw):
                    problems.append(f"{sheet} {code}: อ่าน{header}ไม่ได้ ({_cell(raw)})")
            data["address"] = _spaces(f"{_cell(get(row, 'เลขที่'))} {_cell(get(row, 'ซอย'))}") or None
            if kind != "preopen" and kind != "postpone":
                for k in ("zip", "region", "address", "province"):          # a notice about a store we know: the place is the store's
                    data.pop(k, None)
            notices.append({"kind": kind, "code": code, "name": _cell(get(row, "ชื่อสาขา")), "data": data})
    return {"notices": notices, "problems": problems}


def notice_key(n: dict) -> str:
    """One notice = what it says (kind, code, every field): the same row in two reports, or a mail forwarded twice, is one."""
    parts = [n["kind"], n["code"], n.get("name") or "", n["data"]]
    if (n.get("chain") or "7-11") != "7-11":           # 7-11's keys stay what they were before the other chains had notices
        parts.append(n["chain"])
    blob = json.dumps(parts, sort_keys=True, ensure_ascii=False, default=str)
    return hashlib.sha1(blob.encode("utf-8")).hexdigest()


# ============================================================================================ the pool's dates (pure)
_PLACE_KEYS = ("tambon", "amphoe", "province", "zip", "address", "region", "lat", "lng", "po", "po_date")


def replay(notices: list[dict]) -> dict:
    """One branch's notices, in the order CP made them (not the order the mails reached us) -> what the pool shows: the name, the opening
    day (and the day it was before a postponement), the day goods go in, the place. A renovation or a closure is about a store that is
    already open: it changes none of these. Two new-store notices add up (Big C says the delivery day in one mail and the place in the
    next): the later one wins where both speak."""
    out = {"name": None, "open_date": None, "prev_open_date": None, "deliver_date": None, "place": {}}
    for n in sorted(notices, key=lambda n: (n.get("cp_date") or "9999", n.get("id") or 0)):
        d = n.get("data") or {}
        if n["kind"] == "preopen":
            out["name"] = n.get("name") or out["name"]
            out["open_date"], out["deliver_date"] = d.get("open_date") or out["open_date"], d.get("deliver_date") or out["deliver_date"]
            out["place"] = {**out["place"], **{k: d[k] for k in _PLACE_KEYS if d.get(k)}}
        elif n["kind"] == "postpone" and d.get("open_date"):
            before = out["open_date"] or d.get("old_open_date")
            if before and before != d["open_date"]:
                out["prev_open_date"] = before
            out["open_date"], out["deliver_date"] = d["open_date"], d.get("deliver_date")
        elif n["kind"] == "edit" and d.get("open_date") and out["open_date"] and d["open_date"] != out["open_date"]:
            out["prev_open_date"], out["open_date"] = out["open_date"], d["open_date"]
    return out


# ============================================================================================ the register follows the sheets (pure)
TEST_BRANCH = "ทดสอบ"


def _num_text(v) -> str:
    f = float(v)
    return str(int(f)) if f.is_integer() else f"{f:g}"


def _snapshot(c: dict) -> dict:
    return {"route_id": c["route_id"], "prices": {k: float(v) for k, v in (c.get("prices") or {}).items()}, "active": bool(c.get("active", True)), "name": c["name"]}


def _price_note(old: dict, new: dict) -> str:
    from app.route_sales import PRODUCTS
    parts = []
    for key, label in PRODUCTS:
        a, b = old.get(key), new.get(key)
        if a != b:
            parts.append(f"{label} {_num_text(a) if a else 'ไม่มี'} เป็น {_num_text(b) if b else 'ไม่มี'}")
    return "เปลี่ยนราคา " + " · ".join(parts)


def plan_sync(customers: list[dict], stores: list[dict], routes: list[dict]) -> dict:
    """What to write so chain_stores matches the sheets. `ops`: {"op": "insert", "row", "events"} / {"op": "update", "id", "values",
    "events"}; `clashes`: a branch code that is on two sheets at once (kept as the first; the second is reported, never made a store).

      * a linked store whose sheet row changed (price, name, dropped, back) -> the new picture in `seen` and a history line each;
      * an active chain row no store is linked to -> the store of that chain + code if it waits in the pool or its old row was dropped
        (it was added by hand / moved to another truck), else a new store;
      * the test route, and rows dropped before they were ever recorded, are not stores.
    """
    route = {r["id"]: r for r in routes}
    by_id = {c["id"]: c for c in customers}
    truck = lambda c: (route.get(c["route_id"]) or {}).get("truck_no") or "?"      # noqa: E731
    pending: dict = {}                                  # store id -> {"values": {}, "events": []}
    ops, clashes = [], []

    def touch(sid):
        return pending.setdefault(sid, {"values": {}, "events": []})

    linked = set()
    for s in stores:
        c = by_id.get(s.get("customer_id"))
        if not c:
            continue
        linked.add(c["id"])
        snap, seen = _snapshot(c), s.get("seen")
        if seen == snap:
            continue
        p = touch(s["id"])
        p["values"]["seen"] = snap
        if not seen:
            continue                                    # the first look at this row: nothing to compare with
        if seen.get("active", True) and not snap["active"]:
            p["events"].append({"kind": "dropped", "note": f"เลิกส่ง ออกจากใบงาน รถ {truck(c)}"})
        elif not seen.get("active", True) and snap["active"]:
            p["events"].append({"kind": "added", "note": f"กลับเข้าใบงาน รถ {truck(c)} ลำดับ {c['seq']}"})
        if (seen.get("prices") or {}) != snap["prices"]:
            p["events"].append({"kind": "price", "note": _price_note(seen.get("prices") or {}, snap["prices"])})
        if seen.get("name") != snap["name"]:
            p["events"].append({"kind": "renamed", "note": f"เปลี่ยนชื่อในใบงาน เป็น {snap['name']}"})

    by_code = {(s["chain"], s["branch_code"]): s for s in stores if s.get("branch_code")}
    new_by_code: dict = {}                              # (chain, code) -> the customer id a store is being made for in this pass
    for c in sorted(customers, key=lambda c: c["id"]):
        chain = chain_of(c["name"])
        r = route.get(c["route_id"])
        if not chain or c["id"] in linked or not c.get("active", True) or not r or r.get("branch") == TEST_BRANCH:
            continue
        code = code_of(c["name"])
        where = f"รถ {truck(c)} ลำดับ {c['seq']}"
        s = by_code.get((chain, code)) if code else None
        if s:
            cur = by_id.get(pending.get(s["id"], {}).get("values", {}).get("customer_id") or s.get("customer_id"))
            if cur and cur.get("active", True) and cur["id"] != c["id"]:
                clashes.append({"chain": chain, "code": code, "customer_ids": [cur["id"], c["id"]]})
                continue
            p = touch(s["id"])
            p["values"].update({"customer_id": c["id"], "seen": _snapshot(c), "dismissed_at": None})
            p["events"].append({"kind": "moved", "note": f"ย้ายเข้าใบงาน {where}"} if s.get("customer_id")
                               else {"kind": "added", "note": f"เข้าใบงาน {where}"})
        elif code and (chain, code) in new_by_code:
            clashes.append({"chain": chain, "code": code, "customer_ids": [new_by_code[(chain, code)], c["id"]]})
        else:
            if code:
                new_by_code[(chain, code)] = c["id"]
            ops.append({"op": "insert", "row": {"chain": chain, "branch_code": code, "name": bare_name(c["name"]) or c["name"], "customer_id": c["id"],
                                                "source": "sheet", "seen": _snapshot(c)},
                        "events": [{"kind": "found", "note": f"อยู่ในใบงาน {where}"}]})
    ops += [{"op": "update", "id": sid, **p} for sid, p in pending.items()]
    return {"ops": ops, "clashes": clashes}


# ============================================================================================ what a new chain row gets (pure)
def chain_price(chain: str, customers: list[dict]) -> dict:
    """The chain's price = what most of its shops on the sheets pay today; with none on any sheet, the contract price."""
    seen = Counter(json.dumps(c["prices"], sort_keys=True) for c in customers
                   if c.get("active", True) and c.get("prices") and chain_of(c["name"]) == chain)
    if not seen:
        return dict(CHAINS[chain]["prices"])
    return {k: float(v) for k, v in json.loads(seen.most_common(1)[0][0]).items()}


def next_seq(route_customers: list[dict], chain: str) -> int:
    """Where a new chain shop goes on a route: after the route's last shop of the same chain, else after its last chain shop of any
    kind (the chains sit together at the end of the paper sheet), else at the end."""
    live = [c for c in route_customers if c.get("active", True)]
    same = [c["seq"] for c in live if chain_of(c["name"]) == chain]
    any_chain = [c["seq"] for c in live if chain_of(c["name"])]
    if same or any_chain:
        return max(same or any_chain) + 1
    return max([c["seq"] for c in live] or [0]) + 1


# ============================================================================================ what the pages show (pure)
def dmy(iso: Optional[str]) -> str:
    """'2026-12-17' -> '17/12/2026'; '2026-12-17 08:00' -> '17/12/2026 08:00'."""
    m = re.match(r"(\d{4})-(\d{2})-(\d{2})(.*)", iso or "")
    return f"{m.group(3)}/{m.group(2)}/{m.group(1)}{m.group(4)}" if m else ""


def notice_line(n: dict, short: bool = False) -> str:
    """One of CP's notices as a line of text (`short`: the few words beside a store in the register)."""
    d, k = n.get("data") or {}, n["kind"]
    if k == "close":
        head = f"{d.get('status') or 'ปิดร้าน'} {dmy(d.get('close_date'))}".strip()
        if short:
            return head
        return head + (f" เปิดอีกครั้ง {dmy(d['reopen_date'])}" if d.get("reopen_date") else "") + (f" · งดรับสินค้า {dmy(d['stop_date'])}" if d.get("stop_date") else "")
    if k == "renovate":
        if short:
            return f"รีโนเวท เปิด {dmy(d.get('open_date'))}".strip()
        return (f"รีโนเวท ปิด {dmy(d.get('from'))} - {dmy(d.get('to'))}" + (f" · เปิด {dmy(d['open_date'])}" if d.get("open_date") else "")
                + (f" · เริ่มรับสินค้า {dmy(d['resume_at'])}" if d.get("resume_at") else ""))
    if k == "postpone":
        return f"เลื่อนเปิด จาก {dmy(d.get('old_open_date'))} เป็น {dmy(d.get('open_date'))}"
    if k == "edit":
        return f"แก้ไขข้อมูลร้าน: {d.get('subject') or ''}".strip()
    if d.get("open_date"):
        return f"เปิดร้าน {dmy(d['open_date'])}"
    parts = [f"ส่งสินค้าครั้งแรก {dmy(d['deliver_date'])}" if d.get("deliver_date") else "", f"PO {d['po']}" if d.get("po") else "",
             f"พิกัด {ll_text(d['lat'], d['lng'])}" if d.get("lat") is not None and d.get("lng") is not None else ""]
    return " · ".join(x for x in parts if x) or "ร้านเปิดใหม่"                # Big C's new-store mails give no opening day


def _truck_key(truck_no) -> tuple:
    s = str(truck_no or "")
    return (0, int(s), "") if s.isdigit() else (1, 0, s)


_FILE_WORD = {"preopen": "เปิดใหม่", "postpone": "เลื่อนเปิด", "renovate": "รีโนเวท", "close": "ปิด", "edit": "แก้ไข"}


def view(stores: list[dict], customers: list[dict], routes: list[dict], notices: list[dict], files: list[dict], today: date,
         clashes: Optional[list] = None) -> dict:
    """Everything the ร้านสาขา and 7-11 เปิดใหม่ pages draw, from the tables as they are (worked out here, never stored):

      status    waiting (no sheet row yet) / on_sheet / dropped (its sheet row was เลิกส่ง) / dismissed (the owner: we do not deliver it)
      flags     waiting · cp_closed (on a sheet, CP's latest closure notice says ปิดถาวร) · dup (its code is on a second sheet too)
                · no_price · no_code
      changes   CP's notices not yet รับทราบ, one block per branch, newest line first. A waiting store's postponement is on its own
                row (the date changes by itself), so it is not a thing to tick.
    """
    cust = {c["id"]: c for c in customers}
    route = {r["id"]: r for r in routes}
    first = lambda name: (name or "").split(" ")[0]      # noqa: E731
    default = {k: chain_price(k, customers) for k in CHAINS}
    by_code: dict = {}
    for n in sorted(notices, key=lambda n: (n.get("cp_date") or "", n.get("id") or 0), reverse=True):
        by_code.setdefault((n.get("chain") or "7-11", n["branch_code"]), []).append(n)
    dup_of: dict = {}
    for cl in clashes or []:
        dup_of.setdefault(cl["customer_ids"][0], []).extend(cl["customer_ids"][1:])

    def where(c):
        r = route.get(c["route_id"]) or {}
        return f"รถ {r.get('truck_no') or '?'} ลำดับ {c['seq']}"

    out = []
    for s in stores:
        c = cust.get(s.get("customer_id"))
        r = route.get(c["route_id"]) if c else None
        status = ("on_sheet" if c.get("active", True) else "dropped") if c else ("dismissed" if s.get("dismissed_at") else "waiting")
        mine = by_code.get((s["chain"], s.get("branch_code")), []) if s.get("branch_code") else []
        later = [n for n in mine if n["kind"] != "preopen"]
        closes = [n for n in mine if n["kind"] == "close"]
        flags = []
        if status == "waiting":
            flags.append("waiting")
        if status == "on_sheet":
            if closes and "ถาวร" in ((closes[0].get("data") or {}).get("status") or ""):
                flags.append("cp_closed")
            if c["id"] in dup_of:
                flags.append("dup")
            if not c.get("prices"):
                flags.append("no_price")
            if not s.get("branch_code"):
                flags.append("no_code")
        try:
            planned = sheet_name(s["chain"], s["branch_code"], s["name"]) if s.get("branch_code") else s["name"]
        except ChainError:
            planned = s["name"]
        opened = date.fromisoformat(s["open_date"]) if s.get("open_date") else None
        out.append({
            "id": s["id"], "chain": s["chain"], "code": s.get("branch_code"), "name": s["name"], "sheet_name": c["name"] if c else planned,
            "status": status, "seq": c["seq"] if c else None, "billing": c.get("billing") if c else "invoice",
            "route": {"id": r["id"], "truck_no": r["truck_no"], "name": r.get("name"), "driver": first(r.get("driver_name"))} if r else None,
            "customer_id": c["id"] if c else None,
            "prices": (c.get("prices") or {}) if c else default[s["chain"]],
            "open_date": s.get("open_date"), "prev_open_date": s.get("prev_open_date"), "deliver_date": s.get("deliver_date"),
            "days_open": (today - opened).days if opened else None,
            "days_deliver": (today - date.fromisoformat(s["deliver_date"])).days if s.get("deliver_date") else None,
            "place": s.get("place") or {}, "has_map": bool(s.get("map_path")), "has_ll": (s.get("place") or {}).get("lat") is not None,
            "ll_wait": (s.get("place") or {}).get("ll_from") == "cp_map" and not (s.get("place") or {}).get("ll_ok"),
            "source": s.get("source"), "assigned_at": s.get("assigned_at"), "assigned_by": s.get("assigned_by"),
            "cp_note": notice_line(later[0], short=True) if later else None, "flags": flags,
            "dup_on": [where(cust[i]) for i in dup_of.get(c["id"], []) if i in cust] if c else [],
        })

    def order(v):
        rank = {"waiting": 0, "on_sheet": 1, "dropped": 3, "dismissed": 4}[v["status"]]
        if v["status"] == "waiting":
            return (0, 0, v["open_date"] or v["deliver_date"] or "9999", (0, 0, ""), 0, v["id"])
        return (0 if v["flags"] else 1, rank, "", _truck_key(v["route"]["truck_no"]) if v["route"] else (2, 0, ""), v["seq"] or 0, v["id"])
    out.sort(key=order)

    by_store = {(v["chain"], v["code"]): v for v in out if v["code"]}
    changes = []
    for (chain, code), mine in by_code.items():
        v = by_store.get((chain, code))
        fresh = [n for n in mine if not n.get("seen_at") and n["kind"] != "preopen"
                 and not (v and v["status"] == "waiting" and n["kind"] in ("postpone", "edit"))]
        if not fresh:
            continue
        closes = [n for n in mine if n["kind"] == "close"]
        changes.append({"chain": chain, "code": code, "store_id": v["id"] if v else None, "name": v["sheet_name"] if v else (fresh[0].get("name") or code),
                        "status": v["status"] if v else None, "route": v["route"] if v else None, "seq": v["seq"] if v else None,
                        "lines": [notice_line(n) for n in fresh], "notice_ids": [n["id"] for n in fresh], "cp_date": fresh[0].get("cp_date"),
                        "closed": bool(closes and "ถาวร" in ((closes[0].get("data") or {}).get("status") or "")),
                        "can_drop": bool(v and v["status"] == "on_sheet")})
    changes.sort(key=lambda ch: (0 if ch["closed"] and ch["can_drop"] else 1, _invert(ch["cp_date"]), ch["code"]))

    on_sheet = {k: 0 for k in CHAINS}
    per_route: dict = {}
    for v in out:
        if v["status"] == "on_sheet":
            on_sheet[v["chain"]] += 1
            per_route.setdefault(v["route"]["id"], {k: 0 for k in CHAINS})[v["chain"]] += 1
    month_ago = (today - timedelta(days=30)).isoformat()
    reports = sorted([f for f in files if f.get("kind") == "report"], key=lambda f: (f.get("cp_date") or "", f.get("id") or 0), reverse=True)

    cp_reports = [f for f in reports if ((f.get("summary") or {}).get("chain") or "7-11") == "7-11"]
    return {
        "today": today.isoformat(),
        "chains": [{"key": k, "label": c["label"], "fixed": c["fixed"], "prices": default[k]} for k, c in CHAINS.items()],
        "stores": out, "changes": changes,
        "routes": [{"id": r["id"], "truck_no": r["truck_no"], "name": r.get("name"), "driver": first(r.get("driver_name")), "branch": r.get("branch"),
                    "chains": per_route.get(r["id"], {k: 0 for k in CHAINS})}
                   for r in sorted(routes, key=lambda r: _truck_key(r["truck_no"])) if r.get("active", True) and r.get("branch") != TEST_BRANCH],
        "files": [{"id": f["id"], "cp_date": f.get("cp_date"), "filename": f.get("filename"), "source": f.get("source"), "received_at": f.get("received_at"),
                   "text": _summary_text(f.get("summary")),
                   "chain": (f.get("summary") or {}).get("chain") or "7-11"} for f in reports],
        "last_cp_date": cp_reports[0].get("cp_date") if cp_reports else None,
        "counts": {"on_sheet": on_sheet, "waiting": sum(1 for v in out if v["status"] == "waiting"),
                   "attention": sum(1 for v in out if v["flags"]), "changes": len(changes),
                   "added_30d": sum(1 for v in out if v["status"] == "on_sheet" and (v.get("assigned_at") or "")[:10] >= month_ago)},
    }


def _invert(iso: Optional[str]) -> int:
    """A sort key that puts the newest date first."""
    return -int((iso or "0000-00-00").replace("-", "")[:8] or 0)


# ============================================================================================ Big C's new-store mails (pure)
_THAI_MARK_GAP = re.compile(r" (?=[\u0e31\u0e34-\u0e3a\u0e47-\u0e4e])")
BIGC_NOT_NEW = "ไม่ใช่ใบสั่งซื้อร้านเปิดใหม่ของ Big C"


def bigc_thai(text: str) -> str:
    """Big C's PO report prints Thai in a font with no Unicode table, so the PDF's text layer gives each Thai letter back as a Latin
    one a fixed step away (ก = û ... ฺ = Ĵ, ฿ = ĵ ... ๛ = ő, and a second set of tone marks ŕ-ř placed higher). Latin letters and
    digits are as they are; a gap the PDF leaves before a vowel or tone mark is closed."""
    out = []
    for ch in text or "":
        o = ord(ch)
        if 0xFB <= o <= 0x134:
            ch = chr(o + 0xD06)
        elif 0x135 <= o <= 0x151:
            ch = chr(o + 0xD0A)
        elif 0x155 <= o <= 0x159:
            ch = chr(0xE48 + o - 0x155)
        elif o == 3:
            ch = " "
        out.append(ch)
    return _THAI_MARK_GAP.sub("", "".join(out))


def bigc_name(raw: Optional[str]) -> str:
    """Big C's own name of a branch as the sheets write one: no "บิ๊กซี" (the sheet name starts with Big C already), มินิ / BCM = Mini."""
    s = _spaces(str(raw or "").replace("\xa0", " "))
    s = re.sub(r"^(?:บิ๊กซี|บิ๊ก\s*ซี|big\s*c)\s*", "", s, flags=re.I)
    s = re.sub(r"^(?:มินิ|bcm|mini)(?![a-z])\s*", "Mini ", s, flags=re.I)
    return _spaces(s)


def _bigc_day(dd: str, mm: str, yy: str) -> Optional[str]:
    year = 2000 + int(yy)
    if int(yy) >= 60:                                   # a Buddhist year (69 = 2569)
        year = 2500 + int(yy) - 543
    try:
        return date(year, int(mm), int(dd)).isoformat()
    except ValueError:
        return None


def bigc_po_from_text(text: str) -> dict:
    """The text layer of Big C's ใบสั่งซื้อ for a new store -> {code, name, po, po_date, deliver_date, address}. Its Comment says
    NEWSTORE_<type> <name>; an ordinary PO (no NEWSTORE) is refused: only a new branch belongs in the pool."""
    t = bigc_thai(text)
    if not re.search(r"BIGC|bigc\.co\.th", t, re.I) or "NEWSTORE" not in t.upper():
        raise ChainError(BIGC_NOT_NEW)
    lines = [_spaces(x) for x in t.splitlines() if _spaces(x)]
    at = next((i for i, x in enumerate(lines) if re.match(r"^\d{4,6}\s+[A-Z]{4,10}\b", x)), None)
    if at is None:
        raise ChainError("อ่านรหัสสาขาในใบสั่งซื้อของ Big C ไม่ได้")
    m = re.match(r"^(\d{4,6})\s+[A-Z]{4,10}\b\s*(.*)$", lines[at])
    code = m.group(1)
    days = [_bigc_day(*d) for d in re.findall(r"\b(\d{2})/(\d{2})/(\d{2})\s+\d{2}:\d{2}\b", t)]
    po = next((x for x in lines if re.fullmatch(r"\d{8}", x)), None)
    address = lines[at + 1] if at + 1 < len(lines) and not re.fullmatch(r"[\d.,/ ]+", lines[at + 1]) else None
    said = re.search(r"NEWSTORE[_ ]*([^\n]*)", t, re.I)
    name = bigc_name(said.group(1)) if said and _spaces(said.group(1)) else ""
    if not name:
        inside = re.search(r"\(([^()]+)\)", m.group(2))
        name = bigc_name(inside.group(1)) if inside else ""
    return {"code": code, "name": name or None, "po": po, "po_date": days[0] if days else None,
            "deliver_date": days[1] if len(days) > 1 else None, "address": address}


def read_bigc_po(data: bytes) -> dict:
    """Big C's PO as the PDF it is mailed as -> what bigc_po_from_text reads. A PDF that cannot be opened, or is another paper, is refused."""
    try:
        import pymupdf
        with pymupdf.open(stream=data, filetype="pdf") as doc:
            text = "\n".join(page.get_text() for page in list(doc)[:3])
    except Exception as exc:                            # a broken or locked PDF
        raise ChainError("เปิดไฟล์ PDF ไม่ได้") from exc
    return bigc_po_from_text(text)


_LL_LINE = re.compile(r"(-?\d{1,3}\.\d{3,})\s*,\s*(-?\d{1,3}\.\d{3,})")


def read_bigc_mail(subject: Optional[str], text: Optional[str]) -> list[dict]:
    """Big C's "นำส่ง PO New Store 31139_ICE" mail (also as a forward) -> [{code, name, lat, lng}]. Its second mail gives a table
    รหัสสาขา / ชื่อสาขา / พิกัด in the text, one cell a line; a mail with no table still names the branch in its subject. Any other mail: []."""
    m = re.search(r"New\s*Store\s*(\d{4,6})?", subject or "", re.I)
    if not m:
        return []
    lines = [_spaces(re.sub(r"^[>\s|]+", "", x)) for x in str(text or "").replace("\xa0", " ").splitlines()]
    lines = [x for x in lines if x]
    out = []
    for i, line in enumerate(lines):
        one = re.fullmatch(r"(\d{4,6})\s+(.+?)\s+" + _LL_LINE.pattern, line)             # the whole row on one line
        if one:
            out.append({"code": one.group(1), "name": bigc_name(one.group(2)), "lat": float(one.group(3)), "lng": float(one.group(4))})
        elif re.fullmatch(r"\d{4,6}", line) and i + 2 < len(lines) and _LL_LINE.fullmatch(lines[i + 2]):
            ll = _LL_LINE.fullmatch(lines[i + 2])
            out.append({"code": line, "name": bigc_name(lines[i + 1]), "lat": float(ll.group(1)), "lng": float(ll.group(2))})
    if not out and m.group(1):
        out.append({"code": m.group(1), "name": None, "lat": None, "lng": None})
    return out


# ============================================================================================ coordinates (pure)
def ll_text(lat, lng) -> str:
    """Coordinates the one way the page writes them: "14.575894, 100.792270"."""
    try:
        return f"{float(lat):.6f}, {float(lng):.6f}"
    except (TypeError, ValueError):
        return ""


def ll_from_answer(text: Optional[str]) -> Optional[tuple]:
    """What was read off CP's map picture ("Latitude ที่ ... 14.575894 ... Longitude ที่ ... 100.792270") -> (lat, lng) in Thailand, or None."""
    from app import gps_near
    nums = re.findall(r"-?\d{1,3}\.\d+", str(text or ""))
    return gps_near._pair(nums[0], nums[1]) if len(nums) >= 2 else None


# ============================================================================================ the map CP sends with a new store (pure)
def read_map(data: bytes, filename: str = "") -> dict:
    """<code>rc_m.xlsx: one sheet with the branch's code, type and hours in cells and the map as a picture (the pin and the
    latitude / longitude are IN the picture). -> {code, name, type, open24, image (PNG bytes of the biggest picture, or None)}."""
    import zipfile
    if data[:4] != b"PK\x03\x04":
        raise ChainError("ไม่ใช่ไฟล์แผนที่สาขาของ CP")
    blank = lambda v: _spaces(str(v).replace("\xa0", " ")) if v is not None else ""      # noqa: E731
    found = {"code": "", "name": "", "type": "", "open24": False}
    is_map = False
    for rows in workbook_rows(data).values():
        for row in rows:
            cells = [blank(_cell(c)) for c in row]
            after = lambda i: next((c for c in cells[i + 1:] if c), "")                 # noqa: E731
            for i, c in enumerate(cells):
                if c == "แผนที่สาขา":
                    is_map, found["name"] = True, found["name"] or after(i)
                elif c == "รหัสร้าน":
                    found["code"] = found["code"] or re.sub(r"\D", "", after(i))
                elif c == "Type":
                    found["type"] = found["type"] or after(i)
                elif "24 ชั่วโมง" in c:
                    found["open24"] = True
    m = re.match(r"\s*(\d{3,6})\s*rc_m", filename or "", re.I)
    code = found["code"] or (m.group(1) if m else "")
    if not code or not (is_map or m):
        raise ChainError("ไม่ใช่ไฟล์แผนที่สาขาของ CP")
    image = None
    try:
        from PIL import Image
        best = 0
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            for name in z.namelist():
                if not name.startswith("xl/media/"):
                    continue
                try:
                    im = Image.open(io.BytesIO(z.read(name)))
                    im.load()
                except Exception:
                    continue                           # an .emf or a broken picture: not the map
                if im.width * im.height > best:
                    best = im.width * im.height
                    im.thumbnail((1600, 1600))
                    buf = io.BytesIO()
                    im.convert("RGB").save(buf, "PNG")
                    image = buf.getvalue()
    except zipfile.BadZipFile as exc:
        raise ChainError("เปิดไฟล์ไม่ได้") from exc
    return {"code": code.zfill(5), "name": found["name"], "type": found["type"], "open24": found["open24"], "image": image}


# ============================================================================================ with the tables
BANGKOK_OFFSET = timedelta(hours=7)
MAX_FILE_BYTES, MAX_FILES = 8 * 1024 * 1024, 12
MAX_MAIL_TEXT = 20000         # of a Big C mail's own text: the table is in the first screen
SYSTEM = "ระบบ"


class BadKey(Exception):
    """The mail script's key is missing, wrong or was replaced."""


def today() -> date:
    return (datetime.now(timezone.utc) + BANGKOK_OFFSET).date()


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _event(store_id: int, kind: str, note: str, who: str) -> None:
    from app import supabase
    supabase.insert("chain_store_events", [{"store_id": store_id, "kind": kind, "note": note, "who": who}])


def _sheets() -> tuple[list, list]:
    from app import supabase
    return (supabase.select_all("sale_route_customers", {"select": "id,route_id,seq,name,prices,billing,active", "order": "id.asc"}),
            supabase.select_all("sale_routes", {"select": "id,branch,truck_no,name,driver_name,active", "order": "id.asc"}))


def _stores() -> list:
    from app import supabase
    return supabase.select_all("chain_stores", {"select": "*", "order": "id.asc"})


def sync(who: str = SYSTEM) -> tuple[list, list, list, list]:
    """Bring chain_stores in step with the sheets (plan_sync) -> (customers, routes, stores as they now are, clashes). Writes only what
    changed; two people opening the page at once cannot make a store twice (the tables' unique rules refuse the second)."""
    from app import supabase
    customers, routes = _sheets()
    stores = _stores()
    plan = plan_sync(customers, stores, routes)
    events: list[dict] = []
    new = [op for op in plan["ops"] if op["op"] == "insert"]
    try:                                               # the first look writes every chain shop of the sheets: one call, not one each
        made = supabase.insert("chain_stores", [{**op["row"], "created_by": who} for op in new]) if new else []
        by_customer = {m.get("customer_id"): m["id"] for m in made}
        for op in new:
            sid = by_customer.get(op["row"].get("customer_id"))
            events += [{"store_id": sid, "kind": e["kind"], "note": e["note"], "who": who} for e in op["events"] if sid]
    except supabase.SupabaseError:
        for op in new:                                 # one of them was made by another request a moment ago: the rest one by one
            try:
                made = supabase.insert("chain_stores", [{**op["row"], "created_by": who}])
            except supabase.SupabaseError:
                continue
            events += [{"store_id": made[0]["id"], "kind": e["kind"], "note": e["note"], "who": who} for e in op["events"] if made]
    for op in plan["ops"]:
        if op["op"] != "update":
            continue
        try:
            supabase.update("chain_stores", {"id": f"eq.{op['id']}"}, op["values"])
        except supabase.SupabaseError:
            continue
        events += [{"store_id": op["id"], "kind": e["kind"], "note": e["note"], "who": who} for e in op["events"]]
    if events:
        supabase.insert("chain_store_events", events)
    return customers, routes, (_stores() if plan["ops"] else stores), plan["clashes"]


def overview() -> dict:
    from app import supabase
    customers, routes, stores, clashes = sync()
    notices = supabase.select_all("chain_store_notices", {"select": "*", "order": "id.asc"})
    files = supabase.select("chain_mail_files", {"select": "id,kind,cp_date,filename,source,received_at,summary", "order": "id.desc", "limit": "300"})
    return {**view(stores, customers, routes, notices, files, today(), clashes), "mail": mail_status()}


# ------------------------------------------------------------------ CP's files come in
def _summary_text(summary: Optional[dict]) -> str:
    parts = []
    for n in (summary or {}).get("notices") or []:
        word = n.get("status") if n["kind"] == "close" and n.get("status") else _FILE_WORD.get(n["kind"], n["kind"])
        parts.append(f"{word} {n['code']}" + (f" {n['name']}" if n["kind"] == "preopen" and n.get("name") else ""))
    chain = (summary or {}).get("chain") or "7-11"
    return (f"{CHAINS[chain]['label']} " if chain != "7-11" and parts else "") + (" · ".join(parts) or "ไม่มีรายการ")


def _attach_map(code: str) -> None:
    """The newest map read for this branch goes with its store (whichever of the two files came first)."""
    from app import supabase
    s = supabase.select("chain_stores", {"select": "id,place,map_path", "chain": "eq.7-11", "branch_code": f"eq.{code}", "limit": "1"})
    maps = [f for f in supabase.select_all("chain_mail_files", {"select": "id,summary", "kind": "eq.map", "order": "id.desc"})
            if (f.get("summary") or {}).get("code") == code]
    if not s or not maps:
        return
    m = maps[0]["summary"]
    place = {**(s[0].get("place") or {}), **{k: m[k] for k in ("type", "open24") if m.get(k) not in (None, "")}}
    path = m.get("path") or s[0].get("map_path")
    supabase.update("chain_stores", {"id": f"eq.{s[0]['id']}"}, {"place": place, "map_path": path})
    _locate({"id": s[0]["id"], "place": place, "map_path": path})


MAP_LL_PROMPT = ("This is a map picture from a store-opening notice. A line of text on it gives the store's coordinates, like "
                 "'Latitude ... 14.575894 ... Longitude ... 100.792270'. Reply with only the two numbers as 'latitude, longitude' "
                 "exactly as printed. If the picture shows no coordinates, reply 'none'.")


def read_map_ll(image: bytes) -> Optional[tuple]:
    """The latitude / longitude printed on CP's map picture, read by the AI reader the bills use (the numbers are nowhere else in
    the file). -> (lat, lng), or None when the picture shows none. Raises when the reader cannot be asked (no key, no answer): that
    is not "the picture has none", so it is asked again another time."""
    import base64
    from app.config import settings
    from app.extraction import MODEL, get_client
    if not settings.anthropic_api_key:
        raise RuntimeError("no AI key")
    r = get_client().with_options(timeout=30.0, max_retries=1).messages.create(model=MODEL, max_tokens=60, messages=[{"role": "user", "content": [
        {"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": base64.standard_b64encode(image).decode("ascii")}},
        {"type": "text", "text": MAP_LL_PROMPT}]}])
    return ll_from_answer("".join(getattr(b, "text", "") or "" for b in r.content))


def _locate(s: dict) -> dict:
    """A store with CP's map picture and no coordinates yet: the picture is read once. What is read is NOT confirmed (an AI read it:
    the owner presses ยืนยัน beside the picture); a picture with no coordinates is not read again. -> the store's place."""
    import logging
    from app import supabase
    place = dict(s.get("place") or {})
    if place.get("lat") is not None or place.get("ll_tried") or not s.get("map_path"):
        return place
    try:
        got = read_map_ll(supabase.storage_download(s["map_path"], bucket=supabase.PRIVATE_BUCKET))
    except Exception as exc:                            # the reader is down or has no key: the map still shows, and it is tried again
        logging.getLogger(__name__).warning("chain stores: map picture of store %s not read: %r", s.get("id"), exc)
        return place
    place.update({"lat": got[0], "lng": got[1], "ll_from": "cp_map", "ll_ok": False} if got else {"ll_tried": True})
    supabase.update("chain_stores", {"id": f"eq.{s['id']}"}, {"place": place})
    return place


def _apply(code: str, who: str, chain: str = "7-11") -> None:
    """After a report or a mail: the branch `code` as its chain's notices now tell it. A new-store notice for a branch no record has
    makes the waiting store; any other notice alone makes nothing (it is shown as a notice about a branch we do not have)."""
    from app import supabase
    notices = supabase.select_all("chain_store_notices", {"select": "*", "chain": f"eq.{chain}", "branch_code": f"eq.{code}", "order": "id.asc"})
    got = replay(notices)
    s = supabase.select("chain_stores", {"select": "*", "chain": f"eq.{chain}", "branch_code": f"eq.{code}", "limit": "1"})
    dates = {"open_date": got["open_date"], "prev_open_date": got["prev_open_date"], "deliver_date": got["deliver_date"]}
    if s:
        told = {k: v for k, v in got["place"].items() if not (k in ("lat", "lng") and (s[0].get("place") or {}).get("ll_from") == "typed")}
        values = {**dates, "place": {**(s[0].get("place") or {}), **told}}
        if s[0].get("source") == "cp" and not s[0].get("customer_id") and got["name"]:
            values["name"] = got["name"]
        if any(s[0].get(k) != v for k, v in values.items()):
            supabase.update("chain_stores", {"id": f"eq.{s[0]['id']}"}, values)
    elif any(n["kind"] == "preopen" for n in notices):
        made = supabase.insert("chain_stores", [{"chain": chain, "branch_code": code, "name": got["name"] or code, "source": "cp", **dates,
                                                 "place": got["place"], "created_by": who}])
        if made:
            _event(made[0]["id"], "created", f"CP แจ้งร้านเปิดใหม่ เปิด {dmy(got['open_date']) or 'ยังไม่ระบุวัน'}" if chain == "7-11"
                   else f"{CHAINS[chain]['label']} แจ้งร้านเปิดใหม่ ส่งสินค้าครั้งแรก {dmy(got['deliver_date']) or 'ยังไม่ระบุวัน'}", who)
    if chain == "7-11":
        _attach_map(code)


def _thai_day(stamp: Optional[str]) -> Optional[str]:
    """The Thai day of a moment the Gmail script sent ("2026-08-20T02:29:18.000Z"), or None."""
    try:
        at = datetime.fromisoformat(str(stamp or "").strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    if at.tzinfo is None:
        at = at.replace(tzinfo=timezone.utc)
    return at.astimezone(timezone(timedelta(hours=7))).date().isoformat()


def _keep_bigc(base: dict, cp: Optional[str], rows: list[dict], who: str) -> Optional[str]:
    """Big C's new-store notices of one file (its PO, or a mail's text): the file once, a notice per branch, each branch brought up
    to date. -> what the file said, or None when this very file was read before."""
    from app import supabase
    summary = {"chain": "bigc", "notices": [{"kind": "preopen", "code": r["code"], "name": r.get("name")} for r in rows], "problems": []}
    made = supabase.insert("chain_mail_files", [{**base, "kind": "report", "cp_date": cp, "summary": summary}], on_conflict="sha256", ignore_duplicates=True)
    if not made:
        return None
    for r in rows:
        n = {"chain": "bigc", "kind": "preopen", "code": r["code"], "name": r.get("name"),
             "data": {k: r[k] for k in ("deliver_date", "po", "po_date", "address", "lat", "lng") if r.get(k) is not None}}
        supabase.insert("chain_store_notices", [{"chain": "bigc", "branch_code": n["code"], "kind": "preopen", "name": n["name"], "data": n["data"],
                                                 "cp_date": r.get("po_date") or cp, "key": notice_key(n), "file_id": made[0]["id"]}],
                        on_conflict="key", ignore_duplicates=True)
    for code in dict.fromkeys(r["code"] for r in rows):
        _apply(code, who, "bigc")
    return _summary_text(summary)


def ingest(files: list[tuple], source: str, who: str, message_id: Optional[str] = None, subject: Optional[str] = None,
           body: Optional[str] = None, mail_date: Optional[str] = None) -> dict:
    """Read a chain's files -- [(name, bytes)] from a mail or dropped on the page -- and, for Big C's New Store mail, the mail's own
    text. Each is read once (sha256); anything that is not CP's report or map or Big C's new-store PO is refused and not kept.
    -> {"files": [{name, result: read / seen / refused, text, problems}]} in the order given (a mail's text last, when it said something)."""
    from app import supabase
    out = []
    told = read_bigc_mail(subject, body) if source == "mail" else []
    if not files and not told:
        return {"files": out}
    day = _thai_day(mail_date) or today().isoformat()
    po_codes = set()
    sync(who if source == "upload" else SYSTEM)           # the stores of the sheets first: a notice about one of them is not a new store
    for name, data in files:
        name = (name or "file").split("/")[-1].split("\\")[-1][:200]
        res = {"name": name, "result": "refused", "text": "", "problems": []}
        out.append(res)
        if data is None or len(data) > MAX_FILE_BYTES:
            res["text"] = "ไฟล์ใหญ่เกินไป"
            continue
        sha = hashlib.sha256(data).hexdigest()
        if supabase.select("chain_mail_files", {"select": "id", "sha256": f"eq.{sha}", "limit": "1"}):
            res.update(result="seen", text="อ่านไฟล์นี้แล้ว")
            continue
        base = {"sha256": sha, "filename": name, "source": source, "message_id": message_id, "subject": (subject or "")[:300] or None, "by_name": who}
        try:
            if data[:5] == b"%PDF-":
                po = read_bigc_po(data)
                text = _keep_bigc(base, day if source == "mail" else po.get("po_date"), [po], who)
                po_codes.add(po["code"])
                res.update(result="read" if text else "seen", text=text or "อ่านไฟล์นี้แล้ว")
                continue
            sheets = workbook_rows(data)
            if "Pre-Opening" in sheets:
                rep = read_report(sheets)
                summary = {"notices": [{"kind": n["kind"], "code": n["code"], "name": n["name"], "status": n["data"].get("status")} for n in rep["notices"]],
                           "problems": rep["problems"]}
                cp = report_date(name, subject)
                made = supabase.insert("chain_mail_files", [{**base, "kind": "report", "cp_date": cp, "summary": summary}], on_conflict="sha256", ignore_duplicates=True)
                if not made:
                    res.update(result="seen", text="อ่านไฟล์นี้แล้ว")
                    continue
                for n in rep["notices"]:
                    supabase.insert("chain_store_notices", [{"chain": "7-11", "branch_code": n["code"], "kind": n["kind"], "name": n["name"], "data": n["data"],
                                                             "cp_date": cp, "key": notice_key(n), "file_id": made[0]["id"]}],
                                    on_conflict="key", ignore_duplicates=True)
                for code in dict.fromkeys(n["code"] for n in rep["notices"]):
                    _apply(code, who)
                res.update(result="read", text=_summary_text(summary), problems=rep["problems"])
            else:
                m = read_map(data, name)
                path = None
                if m["image"]:
                    path = f"chain-stores/maps/7-11-{m['code']}.png"
                    supabase.storage_upload(path, m["image"], "image/png", upsert=True, bucket=supabase.PRIVATE_BUCKET)
                made = supabase.insert("chain_mail_files", [{**base, "kind": "map", "cp_date": None,
                                                             "summary": {"code": m["code"], "name": m["name"], "type": m["type"], "open24": m["open24"], "path": path}}],
                                       on_conflict="sha256", ignore_duplicates=True)
                if made:
                    _attach_map(m["code"])
                res.update(result="read" if made else "seen", text=f"แผนที่สาขา {m['code']}")
        except ChainError as exc:
            res["text"] = str(exc)
    # the mail's own text: the table of the second mail, or -- when no PO in this mail was read -- at least the branch its subject names
    rows = [r for r in told if r.get("lat") is not None or r["code"] not in po_codes]
    if rows:
        text = (subject or "") + "\n" + (body or "")
        base = {"sha256": hashlib.sha256(("bigc-mail\n" + text).encode("utf-8")).hexdigest(), "filename": ("อีเมล " + (subject or ""))[:200],
                "source": source, "message_id": message_id, "subject": (subject or "")[:300] or None, "by_name": who}
        said = _keep_bigc(base, day, rows, who)
        out.append({"name": base["filename"], "result": "read" if said else "seen", "text": said or "อ่านอีเมลนี้แล้ว", "problems": []})
    return {"files": out}


# ------------------------------------------------------------------ onto a driver's sheet
def _on_sheet(chain: str, code: str, customers: list, routes: list) -> Optional[tuple]:
    """(the sheet row, its route) if an active row of a real route carries this chain + code."""
    route = {r["id"]: r for r in routes}
    for c in customers:
        r = route.get(c["route_id"])
        if c.get("active", True) and r and r.get("branch") != TEST_BRANCH and chain_of(c["name"]) == chain and code_of(c["name"]) == code:
            return c, r
    return None


def check_code(chain: str, code: str) -> dict:
    """For the window, as the code is typed: is this branch already on a sheet?"""
    if chain not in CHAINS:
        raise ChainError("ไม่รู้จักเครือนี้")
    code = clean_code(code)
    hit = _on_sheet(chain, code, *_sheets())
    if hit:
        return {"ok": False, "text": f"รหัสสาขา {code} อยู่ในใบงาน รถ {hit[1]['truck_no']} แล้ว ({hit[0]['name']})"}
    return {"ok": True, "text": f"รหัสสาขา {code} ยังไม่อยู่ในใบงานของรถสายใด"}


def assign(store_id: int, route_id: int, who: str, seq=None, name: Optional[str] = None, pack=None) -> dict:
    """A store that no sheet has -> a row on this route's sheet: the standard name, วางบิล, the chain's price, after the route's other
    shops of the chain (the office may change the name's words and the place in line -- never the chain or the code)."""
    from app import route_sales, supabase
    customers, routes, stores, _ = sync(who)
    s = next((x for x in stores if x["id"] == int(store_id)), None)
    if not s:
        raise ChainError("ไม่พบร้านนี้")
    chain, code = s["chain"], s.get("branch_code")
    if not code:
        raise ChainError("ร้านนี้ยังไม่มีรหัสสาขา")
    hit = _on_sheet(chain, code, customers, routes)
    if hit:
        raise ChainError(f"ร้านนี้อยู่ในใบงาน รถ {hit[1]['truck_no']} แล้ว")
    route = next((r for r in routes if r["id"] == int(route_id)), None)
    if not route:
        raise ChainError("ไม่พบรถสายนี้")
    final = sheet_name(chain, code, s["name"])
    if name and _spaces(name) != final:
        final = _spaces(name)[:120]
        if chain_of(final) != chain or code_of(final) != code:
            raise ChainError(f"ชื่อในใบงานต้องขึ้นต้นด้วย {CHAINS[chain]['prefix']} และมี (รหัสสาขา {code})")
    on_route = [c for c in customers if c["route_id"] == route["id"]]
    want = int(route_sales._num(seq)) if seq not in (None, "") else next_seq(on_route, chain)
    prices = chain_price(chain, customers)
    if not CHAINS[chain]["fixed"] and route_sales._num(pack) > 0:          # CJ: each shop has its own price, the office types it
        prices = {"pack": float(route_sales._num(pack))}
    try:
        made = route_sales.add_customer(route["id"], {"name": final, "seq": want, "prices": prices, "billing": "invoice", "_who": who})
    except route_sales.RouteSalesError as exc:
        raise ChainError(str(exc)) from exc
    row = supabase.select("sale_route_customers", {"select": "id,route_id,seq,name,prices,billing,active", "id": f"eq.{made['id']}", "limit": "1"})
    supabase.update("chain_stores", {"id": f"eq.{s['id']}"}, {"customer_id": made["id"], "assigned_at": _now(), "assigned_by": who, "dismissed_at": None,
                                                              "seen": _snapshot(row[0]) if row else None})
    _event(s["id"], "moved" if s.get("customer_id") else "added", f"เข้าใบงาน รถ {route['truck_no']} ลำดับ {made['seq']}", who)
    return {"customer_id": made["id"], "seq": made["seq"], "name": final, "truck_no": route["truck_no"]}


def add_store(chain: str, code: str, name: str, who: str, route_id=None, seq=None, open_date: Optional[str] = None, sheet: Optional[str] = None, pack=None) -> dict:
    """A branch typed by the office (Big C, Lotus's, CJ send no mail; a 7-11 CP has not mailed yet): with a route it goes onto that sheet
    at once, without one it waits in the pool. A code that is on a sheet is refused, naming the truck."""
    from app import supabase
    if chain not in CHAINS:
        raise ChainError("เลือกเครือ")
    code = clean_code(code)
    branch = bare_name(name)
    if not branch:
        raise ChainError("ใส่ชื่อสาขา")
    if open_date:
        try:
            open_date = date.fromisoformat(str(open_date)[:10]).isoformat()
        except ValueError:
            raise ChainError("วันที่เปิดร้านไม่ถูกต้อง")
    customers, routes, stores, _ = sync(who)
    hit = _on_sheet(chain, code, customers, routes)
    if hit:
        raise ChainError(f"รหัสสาขา {code} อยู่ในใบงาน รถ {hit[1]['truck_no']} แล้ว")
    s = next((x for x in stores if x["chain"] == chain and x.get("branch_code") == code), None)
    if s and not route_id:
        if not s.get("customer_id") and not s.get("dismissed_at"):
            raise ChainError(f"รหัสสาขา {code} รออยู่ในรายการแล้ว")
        supabase.update("chain_stores", {"id": f"eq.{s['id']}"}, {"customer_id": None, "dismissed_at": None, "seen": None, "open_date": open_date or s.get("open_date")})
        _event(s["id"], "created", "กลับเข้ารายการรอจัดรถสาย", who)
        return {"store_id": s["id"]}
    if not s:
        s = supabase.insert("chain_stores", [{"chain": chain, "branch_code": code, "name": branch, "source": "manual", "open_date": open_date or None,
                                              "place": {}, "created_by": who}])[0]
        _event(s["id"], "created", "เพิ่มสาขาเอง" + ("" if route_id else " รอจัดรถสาย"), who)
    if not route_id:
        return {"store_id": s["id"]}
    return {"store_id": s["id"], **assign(s["id"], int(route_id), who, seq=seq, name=sheet, pack=pack)}


# ------------------------------------------------------------------ notices, เลิกส่ง, ไม่ส่ง, history
def ack(notice_ids: list, who: str) -> dict:
    """รับทราบ: these notices leave the list (they stay in the store's history)."""
    from app import supabase
    ids = sorted({int(i) for i in notice_ids or []})
    if ids:
        supabase.update("chain_store_notices", {"id": f"in.({','.join(map(str, ids))})", "seen_at": "is.null"}, {"seen_at": _now(), "seen_by": who})
    return {"ok": True}


def drop(store_id: int, who: str) -> dict:
    """เลิกส่งร้านนี้, from a closure notice: the same as the button on the driver's sheet (the row leaves the route, its sales history
    and the store's record stay, its bins come back), and the branch's notices are รับทราบ."""
    from app import route_sales, supabase
    s = supabase.select("chain_stores", {"select": "*", "id": f"eq.{int(store_id)}", "limit": "1"})
    c = supabase.select("sale_route_customers", {"select": "id,active", "id": f"eq.{s[0]['customer_id']}", "limit": "1"}) if s and s[0].get("customer_id") else []
    if not c or not c[0].get("active", True):
        raise ChainError("ร้านนี้ไม่อยู่ในใบงานแล้ว")
    try:
        route_sales.update_customer(c[0]["id"], {"active": False, "_who": who})
    except route_sales.RouteSalesError as exc:
        raise ChainError(str(exc)) from exc
    if s[0].get("branch_code"):
        open_ = supabase.select_all("chain_store_notices", {"select": "id", "chain": f"eq.{s[0]['chain']}", "branch_code": f"eq.{s[0]['branch_code']}",
                                                            "seen_at": "is.null", "order": "id.asc"})
        ack([n["id"] for n in open_], who)
    sync(who)
    return {"ok": True}


def dismiss(store_id: int, on: bool, who: str, note: Optional[str] = None) -> dict:
    """ไม่ส่งร้านนี้: a waiting store we will not deliver leaves the pool (kept in the register, and it can be brought back)."""
    from app import supabase
    s = supabase.select("chain_stores", {"select": "*", "id": f"eq.{int(store_id)}", "limit": "1"})
    if not s:
        raise ChainError("ไม่พบร้านนี้")
    c = supabase.select("sale_route_customers", {"select": "id,active", "id": f"eq.{s[0]['customer_id']}", "limit": "1"}) if s[0].get("customer_id") else []
    if c and c[0].get("active", True):
        raise ChainError("ร้านนี้อยู่ในใบงาน ถ้าไม่ส่งแล้วให้กด เลิกส่งร้านนี้")
    note = _spaces(note)[:200] or None
    supabase.update("chain_stores", {"id": f"eq.{s[0]['id']}"}, {"dismissed_at": _now() if on else None, "dismissed_by": who if on else None,
                                                                 "dismiss_note": note if on else None})
    _event(s[0]["id"], "dismissed" if on else "created", ("ไม่ส่งร้านนี้" + (f": {note}" if note else "")) if on else "กลับเข้ารายการรอจัดรถสาย", who)
    return {"ok": True}


def history(store_id: int) -> dict:
    """One store: as the register shows it, and every line of its story -- what happened on the sheets and what CP said -- newest first."""
    from app import supabase
    v = overview()
    s = next((x for x in v["stores"] if x["id"] == int(store_id)), None)
    if not s:
        raise ChainError("ไม่พบร้านนี้")
    lines = [{"at": e.get("at") or "", "kind": e["kind"], "text": e["note"], "who": e.get("who")}
             for e in supabase.select_all("chain_store_events", {"select": "*", "store_id": f"eq.{s['id']}", "order": "id.asc"})]
    if s["code"]:
        for n in supabase.select_all("chain_store_notices", {"select": "*", "chain": f"eq.{s['chain']}", "branch_code": f"eq.{s['code']}", "order": "id.asc"}):
            said_by = "CP" if s["chain"] == "7-11" else CHAINS[s["chain"]]["label"]
            lines.append({"at": n.get("cp_date") or (n.get("created_at") or "")[:10], "kind": n["kind"], "text": f"{said_by} แจ้ง: {notice_line(n)}" if n["kind"] == "preopen"
                          else notice_line(n), "who": "CP ALL" if s["chain"] == "7-11" else said_by, "seen_by": n.get("seen_by")})
    lines.sort(key=lambda x: x["at"] or "", reverse=True)
    return {"store": s, "lines": lines, "routes": v["routes"]}


def map_image(store_id: int) -> tuple[bytes, str]:
    from app import supabase
    s = supabase.select("chain_stores", {"select": "map_path", "id": f"eq.{int(store_id)}", "limit": "1"})
    if not s or not s[0].get("map_path"):
        raise ChainError("ร้านนี้ยังไม่มีแผนที่")
    return supabase.storage_download(s[0]["map_path"], bucket=supabase.PRIVATE_BUCKET), "image/png"


# ------------------------------------------------------------------ where a branch is
NEAR_DAYS = 30                # the trucks that pass closest: over this many stored days ...
NEAR_RADIUS = 500             # ... "passes" = its route comes within this many metres


def _store(store_id) -> dict:
    from app import supabase
    s = supabase.select("chain_stores", {"select": "*", "id": f"eq.{int(store_id)}", "limit": "1"})
    if not s:
        raise ChainError("ไม่พบร้านนี้")
    return s[0]


def _place_view(s: dict, place: dict) -> dict:
    lat, lng = place.get("lat"), place.get("lng")
    have = lat is not None and lng is not None
    if have:
        lat, lng = round(float(lat), 6), round(float(lng), 6)
    src = (place.get("ll_from") or "mail") if have else None
    return {"id": s["id"], "chain": s["chain"], "code": s.get("branch_code"), "name": s["name"],
            "lat": lat if have else None, "lng": lng if have else None, "text": ll_text(lat, lng) if have else "",
            "from": src, "confirmed": bool(have and (src != "cp_map" or place.get("ll_ok"))), "has_map": bool(s.get("map_path")),
            "maps_url": f"https://www.google.com/maps/search/?api=1&query={lat:.6f},{lng:.6f}" if have else None,
            # CP's own "address" is only the house-number cell (often just "โฉนดเลขที่"): the district says more
            "address": " ".join(x for x in (place.get("tambon") and f"ต.{place['tambon']}", place.get("amphoe") and f"อ.{place['amphoe']}",
                                            place.get("province") and f"จ.{place['province']}") if x) or place.get("address") or None}


def place(store_id) -> dict:
    """GET .../{id}/place: where the branch is, for the map popup -- {lat, lng, text "14.575894, 100.792270", from: mail / cp_map / typed,
    confirmed, maps_url, has_map (CP's own picture can be opened)}. A store whose picture was never read is read now, once."""
    s = _store(store_id)
    return _place_view(s, _locate(s))


def set_place(store_id, body: dict, who: str) -> dict:
    """POST .../{id}/place, the owner's: {"confirm": true} -- the point read off CP's picture is right; or {"point": coordinates or a
    Google Maps link} -- the point is here. Both are a line in the branch's history."""
    from app import gps_near, supabase
    s = _store(store_id)
    place_now = dict(s.get("place") or {})
    if (body or {}).get("point"):
        text = str(body["point"]).strip()[:2000]
        try:
            p = gps_near.parse_point(text)
            if not p and gps_near._is_url(text):
                p = gps_near.parse_point(gps_near._follow(text))
        except gps_near.NearError as exc:
            raise ChainError(str(exc)) from exc
        if not p:
            raise ChainError("อ่านพิกัดไม่ได้ วางพิกัด เช่น 14.575894, 100.792270 หรือลิงก์ Google Maps ที่มีพิกัด")
        place_now.update({"lat": p[0], "lng": p[1], "ll_from": "typed", "ll_ok": True})
        note = f"ตั้งพิกัด {ll_text(*p)}"
    elif (body or {}).get("confirm"):
        if place_now.get("lat") is None:
            raise ChainError("ร้านนี้ยังไม่มีพิกัด")
        place_now["ll_ok"] = True
        note = ("ยืนยันพิกัดที่อ่านจากรูปแผนที่ของ CP " if place_now.get("ll_from") == "cp_map" else "ยืนยันพิกัด ") + ll_text(place_now["lat"], place_now["lng"])
    else:
        raise ChainError("ไม่มีพิกัดให้บันทึก")
    place_now.pop("ll_tried", None)
    supabase.update("chain_stores", {"id": f"eq.{s['id']}"}, {"place": place_now})
    _event(s["id"], "place", note, who)
    return _place_view(s, place_now)


def near(store_id) -> dict:
    """GET .../{id}/near, the owner's: the trucks whose stored routes pass closest to the branch (app/gps_near.py: on how many of the
    last 30 days, how close, about when, the detour by road), each with the รถสาย sheet that truck drives -- those first."""
    from app import gps_near, supabase
    p = place(store_id)
    if p["lat"] is None:
        raise ChainError("ร้านนี้ยังไม่มีพิกัด")
    try:
        out = gps_near.near(p["lat"], p["lng"], NEAR_DAYS, NEAR_RADIUS)
    except gps_near.NearError as exc:
        raise ChainError(str(exc)) from exc
    first = lambda name: (name or "").split(" ")[0]      # noqa: E731
    by_vehicle: dict = {}
    for r in supabase.select_all("sale_routes", {"select": "id,branch,truck_no,name,driver_name,active,vehicle_id", "order": "id.asc"}):
        if r.get("vehicle_id") and r.get("active", True) and r.get("branch") != TEST_BRANCH:
            by_vehicle.setdefault(r["vehicle_id"], {"id": r["id"], "truck_no": r["truck_no"], "name": r.get("name"), "driver": first(r.get("driver_name"))})
    trucks = [{**t, "route": by_vehicle.get(t.get("vehicle_id"))} for t in out.get("trucks") or []]
    trucks.sort(key=lambda t: t["route"] is None)        # stable: gps_near's own order (days passed, then how close) within each half
    return {**out, "trucks": trucks, "place": p}


# ------------------------------------------------------------------ the mailbox: a key for the Gmail script
def _key_hash(key: str) -> str:
    return hashlib.sha256((key or "").encode("utf-8")).hexdigest()


def new_mail_key(who: str) -> dict:
    """A new key for the Gmail script, shown once (only its sha256 is kept). The key before it stops working."""
    import secrets
    from app import supabase
    key = secrets.token_urlsafe(32)
    supabase.update("chain_mail_keys", {"revoked": "eq.false"}, {"revoked": True})
    supabase.insert("chain_mail_keys", [{"key_hash": _key_hash(key), "created_by": who, "revoked": False, "created_at": _now()}])
    return {"key": key}


def mail_status() -> dict:
    from app import supabase
    k = supabase.select("chain_mail_keys", {"select": "created_at,last_used_at", "revoked": "eq.false", "order": "id.desc", "limit": "1"})
    return {"key_set": bool(k), "created_at": k[0].get("created_at") if k else None, "last_used_at": k[0].get("last_used_at") if k else None}


def mail_in(body: dict) -> dict:
    """What the Gmail script posts: {key, message_id, subject, date, body (the text of a Big C New Store mail only), files: [{name, data (base64)}]}."""
    import base64
    from app import supabase
    key = str((body or {}).get("key") or "")
    if len(key) < 20 or not supabase.select("chain_mail_keys", {"select": "id", "key_hash": f"eq.{_key_hash(key)}", "revoked": "eq.false", "limit": "1"}):
        raise BadKey()
    supabase.update("chain_mail_keys", {"key_hash": f"eq.{_key_hash(key)}"}, {"last_used_at": _now()})
    files = []
    for f in ((body or {}).get("files") or [])[:MAX_FILES]:
        try:
            files.append((str(f.get("name") or "file"), base64.b64decode(str(f.get("data") or ""), validate=False)))
        except (ValueError, TypeError, AttributeError):
            continue
    return ingest(files, source="mail", who="อีเมล", message_id=str(body.get("message_id") or "")[:100] or None, subject=str(body.get("subject") or "") or None,
                  body=str(body.get("body") or "")[:MAX_MAIL_TEXT] or None, mail_date=str(body.get("date") or "") or None)


def apps_script(base_url: str, key: str) -> str:
    """The script the owner pastes into script.google.com of the Gmail that gets the chains' mails (as forwards): every hour it posts
    the Excel files of each CP "Pre-Opening Data" mail, and the PDF and the text of each Big C "PO New Store" mail, it has not sent
    yet. The search is fixed here, in the script he can read: the server cannot ask it for any other mail. It changes nothing in the mailbox."""
    url = base_url.rstrip("/") + "/api/chain-mail/in"
    return f"""// IceBox: ส่งอีเมลร้านเปิดใหม่จาก Gmail นี้เข้า IceBox ทุกชั่วโมง
//   CP ALL  หัวข้อ "Pre-Opening Data"  ส่งเฉพาะไฟล์ Excel ที่แนบ
//   Big C   หัวข้อ "PO New Store"      ส่งไฟล์ PDF ใบสั่งซื้อ และข้อความในอีเมล (ชื่อสาขา พิกัด)
// อีเมลอื่นไม่ถูกอ่านและไม่ถูกส่ง สคริปต์นี้ไม่แก้ไขหรือลบอะไรในกล่องจดหมาย
// วิธีติดตั้ง: วางทั้งหมดนี้ใน script.google.com > โปรเจ็กต์ใหม่ > เลือกฟังก์ชัน install > กด Run > กดอนุญาต
const ICEBOX_URL = '{url}';
const ICEBOX_KEY = '{key}';
const SEARCH = '{{subject:"Pre-Opening Data" subject:"PO New Store"}} newer_than:200d';

function sendToIceBox() {{
  const props = PropertiesService.getUserProperties();
  const sent = new Set(JSON.parse(props.getProperty('sent') || '[]'));
  GmailApp.search(SEARCH, 0, 100).forEach(function (thread) {{
    thread.getMessages().forEach(function (mail) {{
      const id = mail.getId();
      if (sent.has(id)) return;
      const subject = mail.getSubject();
      const bigc = /New\\s*Store/i.test(subject);
      const wanted = bigc ? /\\.pdf$/i : /\\.(xls|xlsx)$/i;
      const files = mail.getAttachments({{ includeInlineImages: false }})
        .filter(function (a) {{ return wanted.test(a.getName()); }})
        .map(function (a) {{ return {{ name: a.getName(), data: Utilities.base64Encode(a.getBytes()) }}; }});
      if (!files.length && !bigc) {{ sent.add(id); return; }}
      const payload = {{ key: ICEBOX_KEY, message_id: id, subject: subject, date: mail.getDate().toISOString(), files: files }};
      if (bigc) payload.body = mail.getPlainBody().slice(0, 20000);
      const res = UrlFetchApp.fetch(ICEBOX_URL, {{
        method: 'post', contentType: 'application/json', muteHttpExceptions: true, payload: JSON.stringify(payload),
      }});
      if (res.getResponseCode() === 200) sent.add(id);
      else console.log('IceBox ' + res.getResponseCode() + ' ' + res.getContentText().slice(0, 200));
    }});
  }});
  props.setProperty('sent', JSON.stringify(Array.from(sent).slice(-400)));   // a property holds 9 KB
}}

function install() {{
  ScriptApp.getProjectTriggers().forEach(function (t) {{ ScriptApp.deleteTrigger(t); }});
  ScriptApp.newTrigger('sendToIceBox').timeBased().everyHours(1).create();
  sendToIceBox();
}}
"""
