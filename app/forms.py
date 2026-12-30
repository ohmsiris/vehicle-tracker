"""
แบบฟอร์ม: the one place to get the company's paper forms (owner, 7 Dec 2026: "I think we're gonna have to have a download page for the
forms we use in this company").

* ใบลงเวลา ผลิต สระบุรี is made here, for a chosen pay month, from IceBox's own list: the active ผลิต staff of สระบุรี on that month --
  timeslip.roster_for(), the very list the slips' roll call counts against, so what is printed and who is expected always agree. Each slip
  has the FULL code (SB-FR024: the reader takes FR024 too, but the full one is never misread as SB-KK / SB-PD) and the period already
  written in (รอบ 26 <month> ถึง 25 <month> พ.ศ. <BE year>), so nobody writes the month by hand. A blank-name version (period still filled)
  is for new hires; an odd list ends with one. เด็กรถ of สระบุรี get the same slip from the round of 26/12/2026 (owner, 25 Dec 2026:
  timeslip.POSITIONS), headed ใบลงเวลา – เด็กรถ and printed after the ผลิต ones. No per-row leader initials column (owner declined, 7 Dec 2026). Days the period does not
  have (31 in a 30-day month) are hatched; the rows stay 26..31, 1..25 as the reader expects.
* Who may print it: whoever may open เวลาทำงาน (its routes live under /api/attendance, behind the same PIN): it prints names, no pay.
* The other printable forms IceBox already makes are listed with a link to where they are made; each keeps its own gate (a menu the person
  does not have is shown greyed with the menu it needs). Nothing that shows pay is listed.

The rules are pure functions (tests/test_forms.py); the one loader (people) goes through app/timeslip.py.
"""
import html
from datetime import date, timedelta
from pathlib import Path
from typing import Optional

from app import timeslip

TEMPLATE = Path(__file__).resolve().parent / "templates" / "timeslip_prod.html"
FIRST_MONTH = timeslip.FIRST_MONTH               # slips were handed out 07/12/2026: no forms for earlier pay months
BACK_MONTHS = 2                                  # the picker goes this many pay months back (a lost slip reprinted) ...
AHEAD_DAYS = 7                                   # ... and opens on the pay month a week from now: slips are printed before the 26th
MAX_BLANK = 10                                   # blank-name sheets in one print
TITLE = "ใบลงเวลา ผลิต สระบุรี"
# a slip's heading and corner tag by the person's position; a blank-name slip keeps the ผลิต heading
BANNERS = {"ผลิต": ("ใบลงเวลา – พนักงานฝ่ายผลิต", "ผลิต"), "เด็กรถ": ("ใบลงเวลา – เด็กรถ", "เด็กรถ")}

# The forms page's list. `menu`/`api` = the gate the form already has (the person needs that menu; the owner has all); `kind`: timeslip
# (made on this page), check (the drivers' ใบตรวจก่อนรับเงินเบิก, made on this page for a pay month from the เบิกกลางเดือน sheets:
# app/advance_check.py), signin (the ใบลงชื่อ kept for the day the finger scanner fails, a file a group for a pay month:
# app/signin_sheet.py, owner 30 Dec 2026), xlsx (downloaded straight from `url`), page (made on its own page, `hash`). รายชื่อคนขับและรถ (app/driver_list.py,
# owner 22 Dec 2026) is the page's own: names, phone numbers and plates as IceBox has them the moment it is downloaded -- no pay.
FORMS = [
    {"key": "timeslip", "title": TITLE, "kind": "timeslip", "menu": "attendance", "api": "/api/attendance",
     "what": "ผลิต และเด็กรถ · ใบละคน ชื่อและรหัสพิมพ์ไว้ เขียนรอบเดือนให้แล้ว · A4 หนึ่งแผ่นได้ 2 ใบ ตัดตามเส้นประ · มีใบเปล่าสำหรับคนใหม่"},
    {"key": "advance_check", "title": "ใบตรวจก่อนรับเงินเบิก (พนักงานขับรถ)", "kind": "check", "menu": "advances", "api": "/api/advances",
     "url": "/api/advances/check-sheet.xlsx", "file": "ใบตรวจก่อนรับเงินเบิก.xlsx",
     "what": "Excel แท็บละสาขา · เฉพาะคนขับที่เบิกในงวดนั้น เรียงตามรถ · ล้างรถ และเลือกช่อง น้ำกลั่น / เลขไมล์ / ใบขับขี่"},
    {"key": "signin", "title": "ใบลงชื่อ สระบุรี", "kind": "signin", "menu": "forms", "api": "/api/forms",
     "url": "/api/forms/signin.xlsx", "groups": [{"key": "drivers", "label": "พนักงานขับรถ"}, {"key": "front", "label": "ช่าง / ออฟฟิศ / ฝ่ายผลิต"}],
     "what": "Excel สำรองไว้ใช้ตอนเครื่องสแกนนิ้วใช้ไม่ได้ · A4 แนวนอน แผ่นละ 5 วัน · รายชื่อเฉพาะคนที่ยังทำงานในงวดนั้น"},
    {"key": "driver_list", "title": "รายชื่อคนขับและรถ", "kind": "xlsx", "menu": "forms", "api": "/api/forms",
     "url": "/api/forms/driver-list.xlsx", "file": "รายชื่อคนขับและรถ.xlsx",
     "what": "Excel สำหรับติดหน้าโรง · พนักงานขับรถหน้าโรง / รถสายสระบุรี / รถหน้าโรงสระบุรี / รถแก่งคอย · ชื่อ เบอร์โทร ทะเบียนรถ ตามข้อมูลล่าสุด"},
    {"key": "route_sheet", "title": "ใบงานคนขับ (รถสาย)", "kind": "xlsx", "menu": "sales_sheets", "api": "/api/sales-routes",
     "url": "/api/sales-routes/all/sheet.xlsx", "hash": "#sales-sheets", "file": "ใบงานคนขับ ทุกสาย ใบเปล่า.xlsx",
     "what": "Excel ใบเปล่า ทุกสาย (สายละแท็บ) · ใบของวันใดวันหนึ่งพิมพ์จากหน้าใบขายรถสาย"},
    {"key": "advance", "title": "ใบเบิกกลางเดือน", "kind": "page", "menu": "advances", "api": "/api/advances", "hash": "#advances",
     "what": "ช่าง / ออฟฟิศ / ฝ่ายผลิต: พิมพ์ใบเปล่าให้เขียนยอด · พนักงานขับรถ: พิมพ์ให้ลงชื่อ"},
    {"key": "documents", "title": "หนังสือเตือน / บันทึกข้อความ", "kind": "page", "menu": "documents", "api": "/api/documents", "hash": "#documents",
     "what": "ทำทีละฉบับในหน้าใบเตือน แล้วดาวน์โหลด Excel ไปพิมพ์ให้เซ็น"},
    {"key": "stock_sheet", "title": "ใบเบิกอะไหล่ประจำสัปดาห์", "kind": "page", "menu": "stock", "api": "/api/stock", "hash": "#stock-sheet",
     "what": "เลือกรายการแล้วพิมพ์เป็น Excel"},
    {"key": "pm_plan", "title": "แผน PM เครื่องจักร", "kind": "page", "menu": "machinery", "api": "/api/machine-files", "hash": "#machinery",
     "what": "Excel รายการ PM ของปี แยกสาขา จากหน้าเครื่องจักร"},
    {"key": "ice_orders", "title": "ยอดสั่งน้ำแข็ง", "kind": "page", "menu": "orders", "api": "/api/ice-orders", "hash": "#ice-orders",
     "what": "ยอดสั่งของแต่ละวัน พิมพ์จากหน้ายอดสั่งน้ำแข็ง"},
]


class FormError(ValueError):
    """Refused, with a message shown as it is (HTTP 400)."""


# --------------------------------------------------------------------------------------------- the list (pure)
def catalogue(menus: Optional[list], today: date) -> dict:
    """The forms page: every form, with `can` (may this person use it -- None menus = the owner) and the menu it needs; and the pay months
    the ใบลงเวลา can be printed for."""
    from app import users
    out = []
    for f in FORMS:
        can = menus is None or users.allowed(menus, f["api"])
        out.append({**f, "can": can, "needs": None if can else users.MENUS[f["menu"]]["label"]})
    return {"forms": out, "months": months(today), "month": default_month(today)}


# --------------------------------------------------------------------------------------------- the pay month (pure)
def default_month(today: date) -> str:
    """The pay month a week from now (on the 20th the next month's slips are the ones to print), never before the first."""
    return max(timeslip.month_of(today + timedelta(days=AHEAD_DAYS)), FIRST_MONTH)


def months(today: date) -> list[dict]:
    """[{month, label, period}] the picker offers: a couple back (reprints), up to the month after this one."""
    last = timeslip.add_month(timeslip.month_of(today), 1)
    first = max(timeslip.add_month(timeslip.month_of(today), -BACK_MONTHS), FIRST_MONTH)
    out, m = [], first
    while m <= last:
        out.append({"month": m, "label": timeslip.label(m), "period": timeslip.period_label(m)})
        m = timeslip.add_month(m, 1)
    return out


def check_month(month, today: date) -> str:
    month = str(month or "").strip() or default_month(today)
    if not timeslip.valid_month(month):
        raise FormError("เดือนไม่ถูกต้อง (ใช้ ค.ศ. เช่น 2026-12)")
    if month < FIRST_MONTH:
        raise FormError(f"ใบลงเวลาเริ่มที่งวด {timeslip.label(FIRST_MONTH)}")
    if month > timeslip.add_month(timeslip.month_of(today), 1):
        raise FormError("ยังพิมพ์ล่วงหน้าเกินหนึ่งงวดไม่ได้")
    return month


def period_parts(month: str) -> tuple[str, str, int]:
    """'2026-12' -> ('พฤศจิกายน', 'ธันวาคม', 2569): the three blanks of the slip's รอบ line; the year is the 25th's, as period_label."""
    start, end = timeslip.period_bounds(month)
    return timeslip.TH_MONTHS[start.month], timeslip.TH_MONTHS[end.month], end.year + 543


def slip_rows(month: str) -> list[dict]:
    """The 31 printed rows, 26..31 then 1..25: [{day, off}] -- off = a day this period does not have (hatched, still printed)."""
    return [{"day": d, "off": timeslip.row_date(d, month) is None} for d in timeslip.DAY_ORDER]


# --------------------------------------------------------------------------------------------- the paper (pure)
def _esc(v) -> str:
    return html.escape(str(v or ""), quote=True)


def slip_html(month: str, person: Optional[dict]) -> str:
    """One slip: the printed code and name (blank for a new hire), the period filled in, 31 rows, the รวม row and the bookkeeper's สรุป."""
    first, last, year = period_parts(month)
    p = person or {}
    banner, tag = BANNERS.get(p.get("position") or "", BANNERS[timeslip.POSITION])
    head = (f'<div class="banner outline"><span>{banner}</span><small>{tag}</small></div>'
            f'<div class="fld id"><div class="code"><small>รหัสพนักงาน</small><span class="v">{_esc(p.get("code"))}</span></div>'
            f'<div class="grow"><small>ชื่อ – สกุล</small><span class="v">{_esc(p.get("name"))}</span></div></div>'
            f'<div class="fld per"><div class="grow"><small>รอบวันที่ 26 เดือน</small><span class="v">{first}</span></div>'
            f'<div class="grow"><small>ถึงวันที่ 25 เดือน</small><span class="v">{last}</span></div>'
            f'<div style="width:20mm"><small>พ.ศ.</small><span class="v">{year}</span></div></div>')
    cols = ('<tr><th rowspan="2" style="width:9mm">วันที่</th><th colspan="2">กลางวัน</th><th colspan="2">กลางคืน</th>'
            '<th rowspan="2" style="width:11mm">OT<br>(ชม.)</th><th rowspan="2" style="width:17mm">หมายเหตุ</th></tr>'
            '<tr><th style="width:13mm">เข้า</th><th style="width:13mm">ออก</th><th style="width:13mm">เข้า</th><th style="width:13mm">ออก</th></tr>')
    body = []
    for i, r in enumerate(slip_rows(month)):
        cls = " ".join(c for c in ("sep" if i == 6 else "", "off" if r["off"] else "") if c)
        body.append(f'<tr class="{cls}"><td class="day">{r["day"]}</td>' + "<td></td>" * 6 + "</tr>")
    body.append('<tr class="total"><td>รวม</td><td colspan="4"></td><td></td><td></td></tr>')
    summary = ('<div class="sum"><div class="title">สรุป</div>'
               '<div class="row big"><span class="u">จำนวนวันทำงาน</span><span class="w"></span><span class="u">วัน</span></div>'
               '<div class="row big"><span class="u">รวมชั่วโมง OT</span><span class="w"></span><span class="u">ชั่วโมง</span></div>'
               '<div class="row notes"><span class="u">หมายเหตุ</span></div></div>')
    return f'<div class="slip">{head}<table>{cols}{"".join(body)}</table>{summary}</div>'


def timeslip_html(month: str, people: list[dict], blank: int = 0) -> str:
    """The whole print: two slips a sheet, in the list's order; an odd list ends with a blank-name slip. blank = that many sheets of
    blank-name slips instead (new hires)."""
    slots = [None] * (2 * blank) if blank else list(people)
    if len(slots) % 2:
        slots.append(None)
    sheets = [f'<section class="sheet">{slip_html(month, slots[i])}{slip_html(month, slots[i + 1])}</section>' for i in range(0, len(slots), 2)]
    who = f"ใบเปล่า (ไม่มีชื่อ) {blank} แผ่น" if blank else f"{len(people)} คน ({len(sheets)} แผ่น)"
    bar = (f"{TITLE} · {timeslip.period_label(month)} · {who} · A4 แนวตั้ง 1 แผ่น = 2 ใบ ตัดตามเส้นประ · "
           "ตั้งค่าเครื่องพิมพ์: ขนาด 100% / ไม่ย่อ")
    page = TEMPLATE.read_text(encoding="utf-8")
    return (page.replace("{{TITLE}}", _esc(f"{TITLE} {timeslip.label(month)}")).replace("{{BAR}}", _esc(bar))
            .replace("{{SHEETS}}", "\n".join(sheets)))


def file_name(month: str, blank: int, only: bool) -> str:
    what = " ใบเปล่า" if blank else (" (เลือกคน)" if only else "")
    return f"{TITLE}{what} {timeslip.label(month)}.html"


def people_view(month: str, people: list[dict], today: date) -> dict:
    """The ใบลงเวลา card: who gets a slip (names and codes only -- no pay; position = said only when it is not ผลิต), how many of each
    position when there are two, and the months to choose from."""
    groups = [(pos, sum(1 for p in people if p.get("position") == pos)) for pos in timeslip.POSITIONS]
    return {"month": month, "label": timeslip.label(month), "period_text": timeslip.period_label(month), "months": months(today),
            "count": len(people), "sheets": (len(people) + 1) // 2,
            "groups_text": " · ".join(f"{pos} {n} คน" for pos, n in groups if n) if sum(1 for _pos, n in groups if n) > 1 else None,
            "people": [{"employee_id": p["employee_id"], "code": p["code"], "name": p["name"],
                        "position": p.get("position") if p.get("position") != timeslip.POSITION else None,
                        "leaving_text": f"ลาออก {timeslip.dmy(p.get('leaving'))}" if p.get("leaving") else None,
                        "start_text": f"เริ่ม {timeslip.dmy(p.get('start'))}" if p.get("start") and p["start"] >= timeslip.period_bounds(month)[0] else None}
                       for p in people]}


def pick(people: list[dict], only) -> list[dict]:
    """The people chosen (ids, comma-separated or a list) in the list's own order; none chosen = everyone."""
    ids = [x.strip() for x in (only.split(",") if isinstance(only, str) else only or []) if str(x).strip()]
    if not ids:
        return people
    got = [p for p in people if str(p["employee_id"]) in set(ids)]
    if not got:
        raise FormError("ไม่พบคนที่เลือกในรายชื่อเดือนนี้")
    return got


# --------------------------------------------------------------------------------------------- with the database
def timeslip_people(month, today: date) -> dict:
    month = check_month(month, today)
    return people_view(month, timeslip.roster_for(month), today)


def timeslip_form(month, today: date, blank=0, only="") -> tuple[str, str]:
    """(html, file name) of the ใบลงเวลา print."""
    month = check_month(month, today)
    try:
        blank = int(blank or 0)
    except (TypeError, ValueError):
        raise FormError("จำนวนใบเปล่าไม่ถูกต้อง")
    if not 0 <= blank <= MAX_BLANK:
        raise FormError(f"ใบเปล่าได้ครั้งละ 1 – {MAX_BLANK} แผ่น")
    people = [] if blank else pick(timeslip.roster_for(month), only)
    if not blank and not people:
        raise FormError("ไม่มีพนักงานผลิต / เด็กรถ สระบุรี ในเดือนนี้ — พิมพ์ใบเปล่าแทน")
    return timeslip_html(month, people, blank), file_name(month, blank, bool(str(only or "").strip()))
