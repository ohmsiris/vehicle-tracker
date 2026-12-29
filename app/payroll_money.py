"""
เงินเดือนรายคน -- the MONEY of the pay page (owner, 29 Nov 2026: "i want this page to have full details (both excels we drafted last
night combined so i know the สะสมคงยกมา ยกไป too)"). The checklist (app/payroll.py) decides every input of a person -- a cell each, ok /
carry / miss / na --; this module turns those cells into the two HQ forms' money: ค่าแรง, ค่าคอม, ค่าซอง, OT, ค่าเที่ยว, เบี้ยขยัน, คืนสะสม,
รวมรับ | สะสม, เบิกล่วงหน้า, เงินกู้ / ทำบัตร, ส่วนกลาง, เงินขาด / ความผิด, อุปกรณ์ / อื่นๆ, ปกส., รวมหัก | รับสุทธิ | สะสมยกมา / ยกไป, ค้างยกมา / ยกไป
| จ่ายโดย -- and says, item by item, whether the figure is final.

The rule that is never broken: a made-up number is never shown as final. An item takes the worst state of the cells it is worked out
from; an input in miss makes it NOT final (its value is None, and the part that is known goes to `partial`, shown grey with the reason);
an input in carry keeps the number, amber, with the cell's note as `why`. รับสุทธิ is final only when every item is; a รับสุทธิ below 0
is not final either ("ต้องลด/เลื่อนรายการหัก" -- HQ trimmed SB-PD011 to 0 in 10/2026; nothing here trims it silently).

The formulas were checked against HQ's own October 2569 sheets (pay month 2026-10, 107 people: ค่าแรง 105/107, ค่าคอม 107/107, รวมหัก
107/107, รับสุทธิ 107/107, ค้างยกไป = ค้างยกมา - เงินยืม - ทำบัตร 107/107; tests/test_payroll_money.py keeps a few of those rows):
  * money is worked in Decimal; ค่าคอม is rounded to whole baht half up, as HQ printed it for 24 of its 30 (SB-PD001 340.80 -> 341,
    PD002 2,581.85 -> 2,582, PD018 1,824.04 -> 1,824; only 6 kept satang, e.g. PD015 1,703.90, and their รวมรับ is the same either
    way -- kept whole on review, 29 Nov 2026), ค่าแรง keeps satang (half days), รวมรับ is rounded to whole baht half up, deductions
    are as typed;
  * ทวาย's ซอง: ROUNDDOWN(ซอง - ค่าน้ำมัน / 140) x บาทต่อซอง, never below 0 (v9's formula);
  * เบี้ยขยัน 1,000 to drivers only (owner, 27 Nov 2026) who worked EVERY date of the period (a ควบกะ counts once, a half day or a
    สำรองขับ day breaks it); งดเบี้ยขยัน is the owner's tick per month (HQ withheld SB-PD028 and SB-PD049 in 10/2026);
  * a month that pays the savings back takes no สะสม, and สะสมยกไป is then 0 (design, owner to confirm).

Carried balances (owner, 29 Nov 2026): สะสมยกมา = the latest EXPORTED month's สะสมยกไป, else HQ's latest printed balance (savings_bf);
ค้างยกมา / ค้างยกไป come from the loans ledger itself, never a stored copy (loan_ledger).

Pure: plain dicts in, plain dicts out, nothing read or written. app/payroll.py build() calls person_money() / hq_money() once a person,
then forms() for the per-form totals; payroll.export_status() takes undone_people() and fingerprint() per form.

The forms are per BRANCH (owner, 29 Nov 2026: "dont forget to แยกสาขา but Kaeng khoi can you use one template for all" ... "one sheet
only required"): สระบุรี keeps HQ's two forms -- drv พนักงานขับรถ, fac ช่าง+ออฟฟิศ+ฝ่ายผลิต -- and แก่งคอย is ONE form, kk, for everyone
there (drivers, production, office), as HQ's own แก่งคอย file is one sheet (employee_pay_months grp kk, "เงินเดือนแก่งคอย <month>.xlsx").
The keys drv / fac are the ones schema_v99 recorded exports under (pay_closing_lines.form); kk needs schema_v103.sql (NEEDS_V103).
"""
from __future__ import annotations

import hashlib
import json
import math
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal
from fractions import Fraction
from typing import Optional

from app import loans as loan_rules
from app import payroll as pw
from app.accounting import period_bounds

Z = Decimal(0)
RANK = {"na": 0, "ok": 1, "carry": 2, "miss": 3}
OT_RATE = 40                                      # baht an OT hour when the rule names none (the workbook's กติกา)
CARD = "ทำบัตร / passport"                         # payroll.loan_kind: the part of the loan the export prints under ทำบัตร
COMMISSION_GROUPS = ("DRV-A", "DRV-B", "DRV-C", "DRV-D", "DRV-E", "FAC-COM")
# the pay forms, in the page's order: สระบุรี's two (HQ's order), then แก่งคอย's one (owner, 29 Nov 2026: "one sheet only required")
FORMS = {"drv": "พนักงานขับรถ สระบุรี", "fac": "ช่าง+ออฟฟิศ+ฝ่ายผลิต สระบุรี", "kk": "แก่งคอย"}
FORM_BRANCH = {"drv": "สระบุรี", "fac": "สระบุรี", "kk": "แก่งคอย"}
KK = "แก่งคอย"
# HQ's sheet of each form (employee_pay_months.grp): its months are the months HQ paid that form's people (sheet_months)
FORM_GRP = {"drv": "drivers", "fac": "factory", "kk": "kk"}
NO_FORM = "สาขา{branch} ยังไม่มีแบบฟอร์มเงินเดือนของตัวเอง (ตอนนี้อยู่ในแบบ {form})"
NEEDS_V103 = ("kk",)                              # a form key pay_closing_lines takes only once schema_v103.sql is in (v99 allows drv / fac)
INCOME = ("wage", "commission", "bag", "ot", "trip", "bonus", "extra", "refund")
DEDUCT = ("savings", "advance", "loan", "common", "penalty", "other", "sso")
ITEMS = INCOME + DEDUCT
BALANCES = ("save_bf", "save_cf", "owe_bf", "owe_cf")
COLUMNS = INCOME + ("income",) + DEDUCT + ("deductions", "net") + BALANCES + ("paid_by",)
ALWAYS = ("income", "deductions", "net") + BALANCES + ("paid_by",)          # columns every form shows
LABELS = {"wage": "ค่าแรง", "commission": "ค่าคอม", "bag": "ค่าซอง", "ot": "OT", "trip": "ค่าเที่ยว", "bonus": "เบี้ยขยัน",
          "extra": "รายได้อื่น", "refund": "คืนสะสม", "income": "รวมรับ",
          "savings": "สะสม", "advance": "เบิกล่วงหน้า", "loan": "เงินกู้ / ทำบัตร", "common": "ส่วนกลาง", "penalty": "เงินขาด / ความผิด",
          "other": "อุปกรณ์ / อื่นๆ", "sso": "ปกส.", "deductions": "รวมหัก", "net": "รับสุทธิ",
          "save_bf": "สะสมยกมา", "save_cf": "สะสมยกไป", "owe_bf": "ค้างยกมา", "owe_cf": "ค้างยกไป", "paid_by": "จ่ายโดย"}
# the page's two-row header: the group each money column sits under
COLUMN_GROUP = {**{k: "รายได้" for k in INCOME + ("income",)}, **{k: "รายการหัก" for k in DEDUCT + ("deductions",)}, "net": "สุทธิ",
                **{k: "ยอดยก" for k in BALANCES}, "paid_by": "จ่าย"}
PAID_BY = {"bank": "ธนาคาร", "cash": "เงินสด"}
NO_PAID_BY = "ยังไม่ระบุ"
# the inputs each form shows beside the money (v9's yellow columns), in v9's order
FORM_INPUTS = {"drv": ("days", "rate", "sales", "bags", "fuel", "pct", "bag_rate"), "fac": ("days", "truck", "rate", "rate2"),
               # แก่งคอย: one template for drivers and the rest -- the columns anyone there needs (HQ's own sheet: วัน, OT ชม. or ยอดขาย)
               "kk": ("days", "rate", "ot", "ot_rate", "sales", "pct", "trip")}
NEGATIVE = "รับสุทธิติดลบ — ต้องลด/เลื่อนรายการหัก"
DAYS_SRC = {"route": "ยอดขายรายวัน", "plant": "เวลาทำงาน", "truck": "เวลาทำงาน + วันออกรถ", "driver": "วันของคนขับที่ตาม", "scan": "สแกนนิ้ว (ยังไม่สรุป)",
            "kk": "เอกสารสิ้นเดือน − วันหยุด", "slip": "ใบลงเวลา ผลิต (ตรวจแล้ว)"}


# --------------------------------------------------------------------------------------------- small pure helpers
def dec(x) -> Decimal:
    if x is None or x == "" or isinstance(x, bool):
        return Z
    return x if isinstance(x, Decimal) else Decimal(str(x))


def r0(x: Decimal) -> Decimal:
    """Whole baht, half up (HQ's รวมรับ, the commission)."""
    return dec(x).quantize(Decimal(1), rounding=ROUND_HALF_UP)


def r2(x: Decimal) -> Decimal:
    return dec(x).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def baht(x: Optional[Decimal]) -> Optional[float]:
    return None if x is None else float(r2(x))


def worst(*states: str) -> str:
    """The worst of some states; na only when every one is na."""
    return max(states, key=lambda s: RANK.get(s, 0)) if states else "na"


def _num(v) -> Optional[float]:
    if v is None or v == "" or isinstance(v, bool):
        return None
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def form_of(group: str, code: str, position: str = "", branch: str = "") -> str:
    """drv | fac | kk: which pay form a person is on. แก่งคอย's people are all on kk, one form (owner, 29 Nov 2026; HQ's own แก่งคอย
    file is one sheet of 45 in 10/2026: พขร., ผลิต, ช่าง, เด็กรถ, ล้างกระสอบ, เสมียน) -- by his branch, else (no branch) an SB-KK code. สระบุรี's are on HQ's two forms (learned from HQ's 10/2026 sheets: all 37 on the drivers' form are SB-PD in a driver
    group -- route drivers and หน้าโรง drivers --, all 70 on the workers' form are SB-FR, เด็กรถ among them). The one rule both the page
    and the export use, so a person is never on two."""
    if branch == KK or (not branch and str(code or "").upper().startswith("SB-KK")):
        return "kk"
    if group in pw.DRIVER_GROUPS:
        return "drv"
    if not group and (str(code or "").upper().startswith("SB-PD") or str(position or "").startswith("พนักงานขับรถ")):
        return "drv"
    return "fac"


def sheet_of(person: dict, rule: Optional[dict] = None) -> str:
    """drivers | factory | kk: the HQ sheet (employee_pay_months.grp) a person of the roster is on -- the one of his pay form today."""
    return FORM_GRP[form_of((rule or {}).get("pay_group") or "", person.get("code"), person.get("position") or "", person.get("branch") or "")]


def sheet_months(rows: list[dict], by_id: dict, by_code: dict, rules: dict) -> dict:
    """{grp: the pay months that HQ sheet has rows in} (review, 29 Nov 2026: by HQ's sheet -- drivers / factory / kk --, not by branch:
    สระบุรี has two sheets, and its drivers' sheet in for a month is no month of its workers'). A row's sheet is its grp; a row without
    one (an older read) is on the sheet of the person it is of, else by its code (SB-KK kk, SB-PD drivers, SB-FR factory)."""
    out: dict = {}
    for r in rows or []:
        g = r.get("grp") if r.get("grp") in FORM_GRP.values() else None
        code = str(r.get("code") or "").upper()
        if g is None:
            e = by_id.get(r.get("employee_id")) or by_id.get(by_code.get(code))
            g = (sheet_of(e, (rules or {}).get(e.get("id"))) if e else
                 "kk" if code.startswith("SB-KK") else "drivers" if code.startswith("SB-PD") else "factory" if code.startswith("SB-FR") else None)
        if g and r.get("month"):
            out.setdefault(g, set()).add(str(r["month"]))
    return out


def _dep(cells: dict, keys) -> tuple[str, str]:
    """(state, why) of the input cells an item is worked out from: the worst of them (na = not asked, ignored); why = the notes of the
    cells in that state, each named."""
    st, why = "ok", []
    for k in keys:
        c = cells.get(k) or pw.NA
        s = c.get("state") or "na"
        if s == "na":
            continue
        if RANK[s] > RANK[st]:
            st, why = s, []
        if s == st and s != "ok":
            why.append(f"{pw.TITLES.get(k, k)}: {c['note']}" if c.get("note") else pw.TITLES.get(k, k))
    return st, " · ".join(why)


def item(state: str, value: Optional[Decimal], how: str = "", why: str = "", src: str = "", **more) -> dict:
    """One money item. state na = not his (value 0). A missing input (miss): the value is not final -- what is known of it moves to
    `partial` (shown grey with the reason), `value` is None. A value that could not be worked out at all is a miss too, never a 0."""
    if state == "na":
        return {"value": 0.0, "state": "na", "why": "", "how": "", "partial": None, "src": "", **more}
    if value is None and state != "miss":
        state, why = "miss", why or "ยังไม่มีตัวเลข"
    final = state != "miss"
    return {"value": baht(value) if final else None, "state": state, "why": "" if state == "ok" else why, "how": how,
            "partial": None if final else baht(value), "src": src, **more}


def _known(it: dict) -> Decimal:
    """An item's figure for a sum that is not final: its value, else its grey partial, else nothing."""
    v = it["value"] if it["value"] is not None else it.get("partial")
    return dec(v)


def _total(items: list[dict], whole: bool) -> dict:
    """รวมรับ (whole = rounded to whole baht) / รวมหัก of some items: final only when each one is."""
    live = [i for i in items if i["state"] != "na"]
    state = worst(*[i["state"] for i in live]) if live else "ok"
    s = sum((_known(i) for i in live), Z)
    s = r0(s) if whole else r2(s)
    final = state != "miss"
    # a grey part only when every item not final has one: a sum with an unknown piece left out would read as a figure
    whole_part = all(i["value"] is not None or i.get("partial") is not None for i in live)
    return {"value": baht(s) if final else None, "state": state, "partial": None if final or not whole_part else baht(s)}


# --------------------------------------------------------------------------------------------- ค่าแรง
def span_rate(spans: list[tuple], day: date) -> Optional[float]:
    for v, a, b in spans or []:
        if a <= day <= b:
            return v
    return None


def wage_item(cells: dict, spans: list[tuple], dated: Optional[list[tuple]], rate2: Optional[float], undated: str = "") -> dict:
    """ค่าแรง = Σ over his counted dates: worth x the rate of that date (rate2 on a truck-only date) -- SB-PD011 (11/2026): his own route
    days to 17/11 x 350 + his attendance days from 18/11 x 400; SB-FR034 (10/2026): 21 x 390 + 5 x 344 = 9,910. Without dates (แก่งคอย's
    work record gives a count) it is days x the one rate; two rates and no dates cannot be split, so it is not final -- undated = what
    to do about it (แก่งคอย: type his วันหยุด, payroll.build_person). With his วันหยุด his dates are known (kind "kk", SB-KK073 11/2026:
    off 11, 12, 13 -> 16 x 357 + 12 x 400 = 10,512)."""
    days_c, rate_c = cells.get("days") or pw.NA, cells.get("rate") or pw.NA
    state, why = _dep(cells, ("days", "rate"))
    days = _num(days_c.get("value"))
    split = days_c.get("split")
    src = "อัตรา/วัน · " + (", ".join(dict.fromkeys(DAYS_SRC.get(k, k) for _d, _w, k in dated)) if dated else work_paper(days_c, "days") if dated is None else "วันทำงาน")
    if days is None:
        return item("miss", None, why=why or "ยังไม่มีวันทำงาน", src=src, parts=[])
    if rate2 and not split:
        return item("miss", None, why=f"ยังไม่ได้แยกวันออกรถ ({pw.money(rate2)}) — ใส่วันออกรถได้ที่ {pw.RULE_FORM}", src=src, parts=[])
    parts: list[dict] = []
    if dated is not None and abs(sum(w for _d, w, _k in dated) - days) < 0.005:
        for day, worth, kind in sorted(dated, key=lambda x: (x[0], x[2] == "truck")):
            if worth <= 0:
                continue
            truck = kind == "truck"
            r = rate2 if truck else span_rate(spans, day)
            if r is None:
                return item("miss", None, why=f"ไม่มีอัตราค่าแรงของวันที่ {pw.dmy(day)}", src=src, parts=[])
            key = ("truck" if truck else "day", float(r))
            p = next((x for x in parts if (x["kind"], x["rate"]) == key), None)
            if p is None:
                parts.append({"kind": key[0], "rate": key[1], "days": 0.0, "from": day.isoformat(), "to": day.isoformat()})
                p = parts[-1]
            p["days"] = round(p["days"] + worth, 2)
            p["to"] = max(p["to"], day.isoformat())
    else:
        known = [v for v, _a, _b in spans or []]
        if len(known) != 1 or known[0] is None:
            return item("miss", None, why=(undated or "อัตราเปลี่ยนกลางงวด แต่วันทำงานไม่มีวันที่ — แยกค่าแรงไม่ได้") if len(known) > 1 else (why or "ยังไม่มีอัตราค่าแรง"),
                        src=src, parts=[])
        truck = _num((split or {}).get("truck")) or 0.0
        if days - truck > 0:
            parts.append({"kind": "day", "rate": float(known[0]), "days": round(days - truck, 2), "from": None, "to": None})
        if truck > 0:
            parts.append({"kind": "truck", "rate": float(rate2), "days": round(truck, 2), "from": None, "to": None})
    parts.sort(key=lambda p: p["kind"] == "truck")             # the plant / route days first, then the truck-only ones (v9's order)
    value = r2(sum((dec(p["days"]) * dec(p["rate"]) for p in parts), Z))
    plain = [p for p in parts if p["kind"] == "day"]

    def words(p: dict) -> str:
        w = f"{pw.num(p['days'])} วัน × {pw.num(p['rate'])}"
        if p["kind"] == "truck":
            return w + " (ออกรถ)"
        if len(plain) > 1 and p["from"]:
            return w + (f" (ถึง {pw.dmy(date.fromisoformat(p['to']))})" if p is plain[0] else f" (ตั้งแต่ {pw.dmy(date.fromisoformat(p['from']))})")
        return w
    how = " + ".join(words(p) for p in parts) or "0 วัน"
    return item(state, value, how=how, why=why, src=src, parts=parts)


# --------------------------------------------------------------------------------------------- ค่าคอม, ค่าซอง, OT, ค่าเที่ยว
def commission_item(group: str, rule: dict, cells: dict, hq_pct: Optional[float] = None) -> dict:
    """ค่าคอม: A, B, C on (sales - the truck's fuel) x %, never below 0 (owner, 27 Nov 2026); ทวาย, E and แพ็ค on sales x %. Whole baht,
    half up. Someone outside those groups whose sales are asked (HQ paid him a %: แก่งคอย's route driver SB-KK004, 2% of his sales on
    HQ's 10/2026 sheet, 157,130 -> 3,143, half up) is paid sales x the % of his rule; with none, the % HQ's last sheet printed stands in
    (hq_pct, amber, to be set in his rule); neither: not final."""
    pct = _num(rule.get("commission_pct"))
    sales = cells.get("sales") or pw.NA
    if group not in COMMISSION_GROUPS:
        if sales["state"] == "na":
            return item("na", None)
        use = pct or hq_pct
        if not use:
            return item("miss", None, why="ได้ % ของยอดขาย แต่กติกายังไม่มี % ค่าคอม · " + (sales.get("note") or ""), src="ยอดขาย")
        state, why = _dep(cells, ("sales",))
        s = _num(sales.get("value"))
        if s is None:
            return item("miss", None, why=why or "ยังไม่มียอดขาย", src="ยอดขายรายวัน")
        if not pct:
            state = worst(state, "carry")
            why = " · ".join(x for x in (why, f"% ค่าคอมตามใบ HQ ล่าสุด ({pw.num(hq_pct)}%) — ตั้ง % ในกติกาของคนนี้") if x)
        return item(state, r0(dec(s) * dec(use) / 100), how=f"{pw.money(s)} × {pw.num(use)}%", why=why, src="ยอดขายรายวัน")
    if not pct:
        return item("na", None) if sales["state"] == "na" else item("miss", None, why="กติกายังไม่มี % ค่าคอม", src="กติกาคิดเงิน")
    if sales["state"] == "na":
        return item("miss", None, why="ยังไม่มีที่ลงยอดขายของคนนี้", src="ยอดขาย") if group == "FAC-COM" else item("na", None)
    net = group in pw.NET_OF_FUEL_GROUPS and (cells.get("fuel") or pw.NA)["state"] != "na"
    state, why = _dep(cells, ("sales", "fuel") if net else ("sales",))
    s, f = _num(sales.get("value")), _num((cells.get("fuel") or {}).get("value")) if net else 0.0
    if s is None or f is None:
        return item("miss", None, why=why or "ยังไม่มียอดขาย / ค่าน้ำมัน", src="ยอดขายรายวัน · ค่าน้ำมัน" if net else "ยอดขายรายวัน")
    base = max(Z, dec(s) - dec(f))
    value = r0(base * dec(pct) / 100)
    how = (f"({pw.money(s)} − น้ำมัน {pw.money(f)}) × {pw.num(pct)}%" if net else f"{pw.money(s)} × {pw.num(pct)}%")
    return item(state, value, how=how, why=why, src="ยอดขายรายวัน · ค่าน้ำมัน" if net else "ยอดขายรายวัน")


def bag_item(group: str, rule: dict, cells: dict) -> dict:
    """ค่าซอง: ทวาย (DRV-D) ROUNDDOWN(ซอง - ค่าน้ำมัน / 140) x บาทต่อซอง (11/2026: floor(1001 - 34000/140) = 758 x 3 = 2,274); everyone
    else with a baht per ซอง (B 10, C 3): ซอง x บาทต่อซอง."""
    rate = _num(rule.get("bag_rate"))
    bags = cells.get("bags") or pw.NA
    if not rate or bags["state"] == "na":
        return item("na", None)
    fuel_too = group == "DRV-D"
    state, why = _dep(cells, ("bags", "fuel") if fuel_too else ("bags",))
    n, f = _num(bags.get("value")), _num((cells.get("fuel") or {}).get("value")) if fuel_too else 0.0
    if n is None or f is None:
        return item("miss", None, why=why or "ยังไม่มีจำนวนซอง / ค่าน้ำมัน", src="ยอดขายรายวัน")
    if fuel_too:
        whole = max(0, math.floor(Fraction(str(n)) - Fraction(str(f)) / pw.BAG_PRICE))
        how = f"({pw.num(n)} − น้ำมัน {pw.money(f)} ÷ {pw.BAG_PRICE} = {whole:,} ซอง) × {pw.num(rate)}"
    else:
        whole = n
        how = f"{pw.num(n)} ซอง × {pw.num(rate)}"
    return item(state, r2(dec(whole) * dec(rate)), how=how, why=why, src="ยอดขายรายวัน (ซอง)" + (" · ค่าน้ำมัน" if fuel_too else ""))


def ot_item(rule: dict, cells: dict) -> dict:
    """OT: hours x the rule's OT rate (40 when none). สระบุรี OT is cash and is never asked (owner, 27 Nov 2026): its cell is na."""
    c = cells.get("ot") or pw.NA
    if c["state"] == "na":
        return item("na", None)
    state, why = _dep(cells, ("ot",))
    hours = _num(c.get("value"))
    rate = _num(rule.get("ot_rate")) or OT_RATE
    if hours is None:
        return item("miss", None, why=why or "ยังไม่มีชั่วโมง OT", src="ใบลงเวลา")
    return item(state, r2(dec(hours) * dec(rate)), how=f"{pw.num(hours)} ชม. × {pw.num(rate)}", why=why, src=work_paper(c, "ot"))


def work_paper(c: dict, field: str) -> str:
    """Which แก่งคอย paper gave this cell, by its own note: his ใบลงเวลา (the source since 29 Dec 2026), or the summary where he has none
    or it does not write the figure (payroll.apply_work's first words)."""
    note = c.get("note") or ""
    return "บันทึกการทำงาน" if note.startswith("ตามบันทึกการทำงาน") or f"{pw.TITLES_SOURCE_WORK[field]}ตามบันทึกการทำงาน (" in note else "ใบลงเวลา"


def trip_item(cells: dict) -> dict:
    c = cells.get("trip") or pw.NA
    if c["state"] == "na":
        return item("na", None)
    state, why = _dep(cells, ("trip",))
    v = _num(c.get("value"))
    work = "บันทึกการทำงาน" in (c.get("note") or "") or "ใบลงเวลา" in (c.get("note") or "")          # แก่งคอย's papers; else the trip table
    paper = work_paper(c, "trip") if work else "ตารางเที่ยว"
    return item(state, None if v is None else r2(dec(v)), how=f"ตาม{paper}", why=why or "ยังไม่มีค่าเที่ยว",
                src=paper)


# --------------------------------------------------------------------------------------------- เบี้ยขยัน
def full_days(dated: Optional[list[tuple]], days: Optional[float], start: date, end: date, first: Optional[date],
              last: Optional[date]) -> tuple[bool, str]:
    """(worked every date of the period, why not). A person who starts or leaves inside the period never is; every date start..end must
    be a counted date worth 1 or more (a ควบกะ counts once; a half day, a ไม่จ่าย day, a สำรองขับ day breaks it). Without dates (a count
    only): days >= the period's days."""
    if first != start or last != end:
        return False, "เริ่มงาน / ออกระหว่างงวด"
    n = (end - start).days + 1
    if dated is None:
        return (days or 0) >= n, f"มา {pw.num(days or 0)} จาก {n} วัน"
    worth: dict = {}
    for d, w, _k in dated:
        worth[d] = worth.get(d, 0.0) + w
    short = [start + timedelta(days=i) for i in range(n) if worth.get(start + timedelta(days=i), 0.0) < 1]
    return not short, (f"ไม่ครบ: {pw.runs(short)}" if len(short) <= 6 else f"ไม่ครบ {len(short)} วัน")


def bonus_item(group: str, rule: dict, cells: dict, dated: Optional[list[tuple]], start: date, end: date, first, last,
               off: Optional[str], work: Optional[dict] = None) -> dict:
    """เบี้ยขยัน 1,000: drivers only (owner, 27 Nov 2026) whose rule gives it, when they worked every date of the period, and not withheld
    by the owner (งดเบี้ยขยัน -- off = his reason). แก่งคอย (work = payroll.kk_bonus; owner, 29 Nov 2026): the ได้ / ไม่ได้ tick on the
    driver's trip sheet, else "we allow for 4 rest days per month" -- the summary's word only compared (amber when it says otherwise).
    kk / short ride along for the งดเบี้ยขยัน line (payroll.no_bonus_words)."""
    if group not in pw.DRIVER_GROUPS or not rule.get("bonus"):
        return item("na", None)
    if off is not None:
        return item("ok", Z, how="งดเบี้ยขยัน" + (f": {off}" if off else ""), src="เจ้าของ")
    if work and work.get("kk"):
        if work.get("give") is None:
            return item("miss", None, why=work.get("why") or "ยังไม่รู้วันทำงาน", src=work.get("src") or "วันทำงาน", kk=True, short="")
        state, why = work.get("state") or "ok", work.get("why") or ""
        if work.get("by_days"):                              # the days decide: as sure as the days cell is
            dstate, dwhy = _dep(cells, ("days",))
            state, why = worst(state, dstate), " · ".join(x for x in (dwhy, why) if x)
        return item(state, dec(pw.BONUS_BAHT) if work["give"] else Z, how=work.get("how") or "", why=why, src=work.get("src") or "",
                    kk=True, short=work.get("short") or "")
    state, why = _dep(cells, ("days",))
    if state == "miss":
        return item("miss", None, why=why or "ยังไม่รู้วันทำงาน", src="วันทำงาน")
    full, said = full_days(dated, _num((cells.get("days") or {}).get("value")), start, end, first, last)
    return item(state, dec(pw.BONUS_BAHT) if full else Z, how=f"มาครบ {(end - start).days + 1} วัน" if full else said, why=why, src="วันทำงาน")


# --------------------------------------------------------------------------------------------- คืนสะสม and the deductions
def refund_item(cells: dict, decision: Optional[dict], bf: dict) -> dict:
    """คืนสะสม: the owner ticked คืนในงวดนี้ -> สะสมยกมา (the same balance as the page shows; for a leaver, after a closed month's own)
    is paid out in this payroll; คืนแล้ว (outside payroll) -> 0; a later pay month chosen -> 0 now, the savings carried on. Owed and
    not ticked: not final, the balance shown grey."""
    c = cells.get("refund") or pw.NA
    if c["state"] == "na":
        return item("na", None)
    if decision and decision.get("kind") == "withheld":
        # ไม่คืน (owner, 29 Nov 2026, SB-FR081: "ไม่คืน โกงน้ำแข็งบริษัท"): nothing is paid, the savings stay with the company -- settled,
        # สะสมยกไป 0 with the reason
        return item("ok", Z, how=pw.withheld_words(decision), src="เจ้าของ", outside=True, withheld=pw.withheld_words(decision))
    if decision and decision.get("kind") == "pay":
        v = bf.get("value")
        state = worst(c["state"], bf.get("state") or "ok")
        return item(state, None if v is None else dec(v), how=f"คืนสะสมทั้งหมด {pw.money(v)}" if v is not None else "", why=bf.get("why", "") if state != "ok" else "",
                    src="สะสมยกมา")
    if decision and decision.get("late"):                    # paid back in an earlier payroll: that month's own figures carry it
        return item("ok", Z, how=f"คืนแล้วในงวด {pw.my(decision.get('month') or '')}", src="เจ้าของ")
    if decision:
        # paid back outside payroll: the balance is settled -- สะสมยกไป 0, not ยกมา + this month's สะสม (review, 29 Nov 2026)
        return item("ok", Z, how="คืนแล้ว (ไม่ได้จ่ายในเงินเดือน)", src="เจ้าของ", outside=True)
    if c.get("later"):                                       # to be paid back in a later pay month the owner chose: สะสม is carried on
        return item("ok", Z, how=f"คืนในงวด {pw.my(c['later'])}", src="เจ้าของ")
    v = _num(c.get("value"))
    return item("miss", None if v is None else dec(v), why="รอเจ้าของกด คืนในงวดนี้ / คืนแล้ว / ไม่คืน", src="สะสมยกมา")


def deduct_item(key: str, cells: dict) -> dict:
    c = cells.get(key) or pw.NA
    if c["state"] == "na":
        return item("na", None)
    state, why = _dep(cells, (key,))
    v = _num(c.get("value"))
    return item(state, None if v is None else r2(dec(v)), how=c.get("note") or "", why=why or "ยังไม่มีตัวเลข", src=pw.TITLES_SOURCE.get(key, ""))


def taken(i: dict) -> Optional[Decimal]:
    """What one loan takes from this month's pay: what is recorded for this pay month, else what the schedule asks (payroll.loan_dues
    amount; None = ผ่อนไม่ตายตัว, to be typed). The recorded figure first: once the export / the 26th job has recorded the instalment, a loan
    that is behind reads 0 still due -- the deduction is the recorded one, the same figure as before it was recorded."""
    if dec(i.get("recorded")) > 0:
        return dec(i["recorded"])
    return None if i.get("amount") is None else dec(i["amount"])


def loan_item(cells: dict, items: list[dict], prev_card: float = 0) -> dict:
    """เงินกู้ / ทำบัตร: this month's instalment of each loan, recorded or on the schedule -- NOT what is overdue (the cell shows that when
    nothing is due; the money must not take it). card = the part that is ทำบัตร / passport (HQ's own column, kept for the export)."""
    c = cells.get("loan") or pw.NA
    if c["state"] == "na" or not items:
        return item("na", None, card=0.0)
    state, why = _dep(cells, ("loan",))
    if any(taken(i) is None for i in items):
        return item("miss", None, why=why or "เงินกู้ผ่อนไม่ตายตัว ต้องใส่ยอด", src="เงินกู้", card=None)
    total = sum((taken(i) for i in items), Z)
    kinds = pw.loan_kinds(items, prev_card)
    card = sum((taken(i) for i, k in zip(items, kinds) if k == CARD), Z)
    how = " + ".join(f"{pw.money(taken(i))}" + (f" ({k})" if k else "") for i, k in zip(items, kinds) if taken(i))
    return item(state, r2(total), how=how or "งวดนี้ไม่มีงวดหัก", why=why, src="ตารางผ่อนเงินกู้", card=baht(card))


# --------------------------------------------------------------------------------------------- the carried balances (pure)
def worked_in(person: dict, month: str) -> bool:
    """Did he work any day of that pay month (by his start date and, once resigned, his last day)?"""
    a, b = period_bounds(month)
    sd, ed = pw._d(person.get("start_date")), pw._d(person.get("end_date"))
    if sd and sd > b:
        return False
    if person.get("status") == "active":
        return True
    return bool(ed and ed >= a)


def closed_balance(line: dict) -> tuple[Optional[float], str, str]:
    """An exported month's สะสมยกไป for one person (pay_closing_lines, "closed" in the code): (value, state, why). Stored = final. A form
    is exported only once all its figures are final (payroll.export_status); a month closed before that rule (29 Nov 2026) may have been closed with
    people not final (the owner sees them in the confirm), and their สะสมยกไป is then stored empty -- a leaver still waiting for the
    คืนสะสม tick, a สะสม not known. That is never a 0 (review, 29 Nov 2026: 6 leavers' 23,000 baht would have read 0, final, and they
    would have dropped off the page): what came in that month (save_bf) + its สะสม - its คืนสะสม where known (an unticked refund was
    not paid in that payroll), amber, to be checked; nothing known: None, miss."""
    m = str(line.get("month") or "")
    said = f"ตามงวด {pw.my(m)} ที่ส่งออกแล้ว"
    v = _num(line.get("save_cf"))
    if v is not None:
        return round(v, 2), "ok", said
    bf = _num(line.get("save_bf"))
    if bf is None:
        return None, "miss", f"งวด {pw.my(m)} ส่งออกตอนยอดสะสมยังไม่ครบ — ไม่รู้ยอดสะสม"
    v = round(bf + (_num(line.get("savings")) or 0.0) - (_num(line.get("refund")) or 0.0), 2)
    return v, "carry", f"งวด {pw.my(m)} ส่งออกตอนยอดสะสมยกไปยังไม่ครบ — ใช้ยอดยกมาของงวดนั้น {pw.money(bf)} บวกสะสม หักคืนที่รู้แล้ว ต้องตรวจ"


def savings_bf(month: str, closed: list[dict], hq: list[dict], person: dict, failed: bool = False, sheets: Optional[set] = None) -> dict:
    """สะสมยกมา of a pay month (owner, 29 Nov 2026): the latest EXPORTED month before it (its สะสมยกไป), else HQ's latest printed balance
    before it (สะสมยกไป on HQ's sheet); on the same month the closed one. {value, state, from closed|hq|None, month, why}.
    ok when that month is the one just before; carry when a month in between, in which he worked, is neither closed nor on an HQ sheet
    (the balance may be short of that month's สะสม), or a later HQ sheet printed no balance for him. Neither: 0, ok -- HQ's sheets
    are the record of every saving before IceBox, and he is on none of them (a new hire). The same value is the page's สะสมยกมา, the
    savings cap's balance and a leaver's คืนสะสม. failed = HQ's sheets could not be read: not known.
    sheets = the pay months HQ's sheet of HIS form is in (sheet_months / sheet_of) (owner, 29 Nov 2026, SB-KK061 เค้ก: home for a month, back, no HQ row for
    10/2026): a month in between that HQ's sheets of his branch cover and that has no row of his at all did not pay him -- nothing was
    taken, so the balance carries over unchanged and is final ("ไม่ได้รับเงินเดือนงวด 10/2026 — ยอดเท่าเดิม"). A month that did pay him
    (a row of his with no balance printed), or one no sheet and no export covers, still leaves it amber."""
    if failed:
        return {"value": None, "state": "miss", "from": None, "month": None, "why": "โหลดใบสรุปเงินเดือน HQ ไม่สำเร็จ: ไม่รู้ยอดสะสม"}
    c = max((r for r in closed or [] if str(r.get("month") or "") < month), key=lambda r: str(r["month"]), default=None)
    h = max((r for r in hq or [] if str(r.get("month") or "") < month and r.get("savings_balance") is not None),
            key=lambda r: str(r["month"]), default=None)
    if c is None and h is None:
        # on an HQ sheet with no savings printed (SB-PD050 / PD051, 10/2026) is not the same as on none (review, 29 Nov 2026)
        return {"value": 0.0, "state": "ok", "from": None, "month": None,
                "why": "ใบ HQ ไม่ได้พิมพ์ยอดสะสมของคนนี้ (ถือว่า 0)" if hq else "ยังไม่มียอดสะสม (ไม่มีชื่อในใบ HQ)"}
    state = "ok"
    if c is not None and (h is None or str(c["month"]) >= str(h["month"])):
        src, m = "closed", str(c["month"])
        v, state, said = closed_balance(c)
        if v is None:
            return {"value": None, "state": "miss", "from": src, "month": m, "why": said}
    else:
        src, m, v = "hq", str(h["month"]), round(_num(h.get("savings_balance")) or 0.0, 2)
        said = f"ตามใบ HQ {pw.my(m)}"
    why = said
    his = {str(r.get("month") or "") for r in hq or []}
    gap, unpaid, g = [], [], pw.add_month(m, 1)
    while g < month:
        if g in (sheets or ()) and g not in his:
            unpaid.append(g)                                  # HQ paid his branch that month and not him: nothing was taken
        elif worked_in(person, g):
            gap.append(g)
        g = pw.add_month(g, 1)
    if unpaid and not gap:
        why = f"ไม่ได้รับเงินเดือนงวด {', '.join(pw.my(x) for x in unpaid)} — ยอดเท่าเดิม {said}"
    if gap:
        state, why = "carry", f"งวด {', '.join(pw.my(x) for x in gap)} ยังไม่มียอดสะสมของคนนี้ (ยังไม่ได้ส่งออก หรือสาขาพักไว้) — ยอดยกมา{said}"
    elif src == "hq":
        blank = sorted(str(r["month"]) for r in hq or [] if m < str(r.get("month") or "") < month and r.get("savings_balance") is None)
        if blank:
            state, why = "carry", f"ใบ HQ {pw.my(blank[-1])} ไม่ได้พิมพ์ยอดสะสม — ยอดล่าสุดที่พิมพ์ {pw.money(v)} {said}"
    return {"value": v, "state": state, "from": src, "month": m, "why": why, **({"unpaid": unpaid} if unpaid else {})}


def loan_ledger(loans: Optional[list[dict]], entries: Optional[list[dict]], dues: dict, month: str, end: date) -> Optional[dict]:
    """ค้างยกมา / ค้างยกไป per person, from the loans ledger itself (never a stored copy: a loan edited later shows): {employee id: {bf,
    cf, state, why}}. Per loan (active or closed, taken on or before the period's last day): what is owed at the end of the period =
    principal + adds / adjusts up to then - the repayments of this pay month and before (by pay month; a repayment with none, e.g. cash,
    by its date), less this month's instalment if it is not recorded yet (taken); bf = cf + this month's instalment -- so ค้างยกไป = ค้างยกมา -
    เงินกู้/ทำบัตร, as HQ's own owe - repay = owe_cf (107 / 107 in 10/2026). A loan taken inside the period is in bf (SB-PD011, 10/2026:
    3,000 lent and taken back). dues = payroll.loan_dues of the month. None: the loans could not be read."""
    if loans is None or entries is None:
        return None
    by_loan: dict = {}
    for e in entries:
        by_loan.setdefault(e.get("loan_id"), []).append(e)
    out: dict = {}
    for loan in loans:
        if loan.get("status") not in ("active", "closed") or (pw._d(loan.get("loan_date")) or end) > end:
            continue
        ents = by_loan.get(loan.get("id"), [])
        total = loan_rules.cents(loan.get("amount") or 0) + sum(loan_rules.cents(e["amount"]) for e in ents
                                                                 if e.get("kind") in ("add", "adjust") and (pw._d(e.get("entry_date")) or end) <= end)
        repaid = 0
        for e in ents:
            if e.get("kind") != "repay":
                continue
            pm = str(e.get("pay_month") or "")[:7]
            if (pm and pm <= month) or (not pm and (pw._d(e.get("entry_date")) or end) <= end):
                repaid += loan_rules.cents(e["amount"])
        pid = loan.get("employee_id")
        due = next((i for i in dues.get(pid, []) if (i.get("loan") or {}).get("id") == loan.get("id")), None)
        row = out.setdefault(pid, {"bf": 0, "cf": 0, "state": "ok", "why": []})
        t = taken(due) if due is not None else Z
        if t is None:
            row.update(bf=None, cf=None, state="miss")
            row["why"].append("เงินกู้ผ่อนไม่ตายตัว ยังไม่มียอดหักงวดนี้")
            continue
        take = loan_rules.cents(t)
        unrecorded = 0 if due is None or dec(due.get("recorded")) > 0 else take
        cf = total - repaid - unrecorded
        if row["cf"] is not None:
            row["cf"] += cf
            row["bf"] += cf + take
        if due is not None and due.get("state") == "carry" and row["state"] == "ok":
            row["state"] = "carry"
            row["why"].append("มีงวดค้างจากเดือนก่อน")
    return {pid: {"bf": None if r["bf"] is None else loan_rules.baht(r["bf"]), "cf": None if r["cf"] is None else loan_rules.baht(r["cf"]),
                  "state": r["state"], "why": " · ".join(r["why"])} for pid, r in out.items()}


# --------------------------------------------------------------------------------------------- a leaver who will still owe
def payoff_plan(loan: dict, entries: list[dict], month: str) -> Optional[dict]:
    """The กำหนดเองทีละเดือน plan that takes all that is left of a loan from the pay month `month`: {amounts, first}. amounts = what was
    really paid back in each month since the first, then everything left; first = the month to start from when the plan starts only
    after this month (None: the first month stays). None when it cannot be typed so: a month with nothing paid back, a repayment of no
    pay month (cash), more borrowed since. Raising ยอดหักต่อเดือน instead takes nothing: the new, bigger instalments are laid over
    the past months too, what was paid no longer fills them, and the rest reads as ค้างจากเดือนก่อน with nothing due this month."""
    total = loan_rules.cents(loan.get("amount") or 0) + sum(loan_rules.cents(e["amount"]) for e in entries if e.get("kind") in ("add", "adjust"))
    first = str(loan.get("first_month") or "")[:7]
    late = not first or first > month
    by_month: dict = {}
    for e in entries:
        if e.get("kind") == "repay":
            m = str(e.get("pay_month") or "")[:7]
            by_month[m] = by_month.get(m, 0) + loan_rules.cents(e["amount"])
    past, m = [], month if late else first
    while m < month:
        past.append(by_month.pop(m, 0))
        m = loan_rules.add_month(m, 1)
    by_month.pop(month, None)
    left = total - sum(past)
    if by_month or any(c <= 0 for c in past) or left <= 0 or total > loan_rules.cents(loan.get("amount") or 0):
        return None
    return {"amounts": [loan_rules.baht(c) for c in [*past, left]], "first": month if late else None}


def leaver_owes(p: dict, loans: Optional[list[dict]], entries: Optional[list[dict]], dues: dict, month: str, end: date) -> Optional[dict]:
    """Someone in the month they leave (or paid their savings back after it) who will still owe on a loan once this pay is out (owner,
    29 Dec 2026, SB-FR053: 11,000 savings paid back, 1,500 of the loan left owed -- "should warn"): {amount, loans: [{id, amount}],
    text, how}; None when nothing is left. p = the built person with his money. A notice only: it is read by no figure and no export
    status. Per loan the balance is loan_ledger's ค้างยกไป; nothing is taken from someone who left before the period or whose pay is
    held, so then no instalment counts as taken. A loan ผ่อนไม่ตายตัว with no figure yet is not in it: its own cell is red."""
    m = p.get("money") or {}
    gone = p["status"]["key"] == "left_before"
    if not (gone or p["status"]["key"] == "resigned") or m.get("source") == "hq" or loans is None or entries is None:
        return None
    unpaid = gone or bool(p.get("hold"))
    rows, plans = [], []
    for loan in loans:
        if loan.get("employee_id") != p["id"]:
            continue
        left = ((loan_ledger([loan], entries, {} if unpaid else dues, month, end) or {}).get(p["id"]) or {}).get("cf")
        if left and left > 0:
            rows.append({"id": loan["id"], "amount": left})
            plans.append((loan, payoff_plan(loan, [e for e in entries if e.get("loan_id") == loan["id"]], month)))
    if not rows:
        return None
    b2 = lambda x: f"{float(x):,.2f}"
    typed = lambda x: f"{x:.2f}".removesuffix(".00")            # no thousands comma: the box splits the months at commas
    amount = loan_rules.baht(sum(loan_rules.cents(r["amount"]) for r in rows))
    refund, net = m["items"]["refund"]["value"], None if p.get("hold") else m["net"]["value"]
    text = " · ".join(x for x in (f"หลังจ่ายงวดนี้ยังค้างเงินกู้ {b2(amount)} บาท", f"งวดนี้คืนสะสม {b2(refund)} บาท" if refund else "",
                                  f"รับสุทธิ {b2(net)} บาท" if net is not None else "") if x)
    if gone:
        how = "ลาออกก่อนงวดนี้ ระบบไม่หักเงินกู้จากเงินที่คืน"
    elif p.get("hold"):
        how = "งวดนี้ไม่ได้จ่าย จึงไม่มีการหักเงินกู้"
    elif net is not None and net < amount:
        how = "รับสุทธิไม่พอหักทั้งหมด"
    elif all(plan for _l, plan in plans):
        say = [(f"(เงินกู้ {b2(loan['amount'])}) " if len(plans) > 1 else "") + "ใส่ " + ", ".join(typed(a) for a in plan["amounts"])
               + (f" เดือนที่เริ่มหัก {pw.my(plan['first'])}" if plan["first"] else "") for loan, plan in plans]
        how = ("ถ้าจะหักให้หมดงวดนี้: แก้เงินกู้ วิธีคืน กำหนดเองทีละเดือน " + " · ".join(say)
               + (f" (รับสุทธิจะเหลือ {b2(net - amount)} บาท)" if net is not None else ""))
    else:
        how = "ถ้าจะหักให้หมดงวดนี้: แก้แผนการคืนที่หน้าเงินกู้"
    return {"amount": amount, "loans": rows, "text": text, "how": how}


def _balance(value, state: str, why: str = "", **more) -> dict:
    return {"value": None if value is None or state == "miss" else baht(dec(value)), "state": state if value is not None else "miss",
            "why": why, **more}


# --------------------------------------------------------------------------------------------- one person
def _finish(p: dict, form: str, items: dict, bf: dict, owe: Optional[dict], paid_by, source: str, inputs: dict, wage_parts: list) -> dict:
    """The person's money from his items: รวมรับ, รวมหัก, รับสุทธิ, the balances, what is not final."""
    income = _total([items[k] for k in INCOME], whole=True)
    deductions = _total([items[k] for k in DEDUCT], whole=False)
    net_state = worst(income["state"], deductions["state"])
    a = income["value"] if income["value"] is not None else income["partial"]
    b = deductions["value"] if deductions["value"] is not None else deductions["partial"]
    n = None if a is None or b is None else dec(a) - dec(b)
    why = ""
    if net_state != "miss" and n is not None and n < 0:
        net_state, why = "miss", NEGATIVE
    net = {"value": baht(n) if net_state != "miss" else None, "state": net_state, "partial": None if net_state != "miss" else baht(n), "why": why}
    # สะสมยกไป = ยกมา + หักเดือนนี้ - คืน: final when the balance and the month's สะสม are
    sv, rf = items["savings"], items["refund"]
    cf_state = worst(bf["state"] if bf.get("value") is not None else "miss", sv["state"] if sv["state"] != "na" else "ok",
                     rf["state"] if rf["state"] != "na" else "ok")
    cf_value = None if bf.get("value") is None or sv["value"] is None or rf["value"] is None else dec(bf["value"]) + dec(sv["value"]) - dec(rf["value"])
    if rf.get("outside") and sv["value"] is not None:          # คืนแล้ว outside payroll: nothing is left, whatever came in
        cf_value, cf_state = dec(sv["value"]), sv["state"] if sv["state"] != "na" else "ok"
    save_bf = _balance(bf.get("value"), bf.get("state", "ok"), bf.get("why", ""), **{"from": bf.get("from"), "month": bf.get("month")})
    save_cf = _balance(cf_value, cf_state if cf_value is not None else "miss",
                       "" if cf_state == "ok" else " · ".join(x for x in (bf.get("why") if bf.get("state") != "ok" else "", sv["why"], rf["why"]) if x))
    if rf.get("withheld"):                                     # the savings not paid back: why the balance went to 0
        save_cf["note"] = rf["withheld"]
    if owe is None:
        owe_bf = owe_cf = {"value": None, "state": "miss", "why": "โหลดเงินกู้ไม่สำเร็จ"}
    else:
        owe_bf = _balance(owe.get("bf"), owe.get("state", "ok"), owe.get("why", ""))
        owe_cf = _balance(owe.get("cf"), owe.get("state", "ok"), owe.get("why", ""))
    missing = [f"{LABELS[k]} ({items[k]['why']})" for k in ITEMS if items[k]["state"] == "miss"]
    if why:
        missing.append(f"{LABELS['net']} ({why})")
    lines = [{"key": k, "label": LABELS[k], "how": items[k]["how"], "value": items[k]["value"], "partial": items[k]["partial"], "state": items[k]["state"],
              "why": items[k]["why"], "src": items[k]["src"]} for k in ITEMS if items[k]["state"] != "na"]
    return {"form": form, "source": source, "items": items, "income": income, "deductions": deductions, "net": net,
            "save_bf": save_bf, "save_cf": save_cf, "owe_bf": owe_bf, "owe_cf": owe_cf, "paid_by": paid_by if paid_by in PAID_BY else None,
            "wage_parts": wage_parts, "inputs": inputs, "lines": lines, "state": net_state, "missing": missing}


def person_money(p: dict, rule: Optional[dict], ctx: dict) -> dict:
    """One built person's money (app/payroll.py build_person's answer, with its private _dated / _spans / _loan_items / _prev_card).
    ctx = {start, end, bf (savings_bf), owe (loan_ledger row or None = not readable, {} = no loan), paid_by, bonus_off}."""
    rule = rule or {}
    cells, group = p["cells"], p.get("group") or ""
    start, end = ctx["start"], ctx["end"]
    form = form_of(group, p.get("code"), p.get("position"), p.get("branch") or "")
    bf = ctx.get("bf") or {"value": 0.0, "state": "ok", "from": None, "month": None, "why": ""}
    owe = ctx.get("owe")
    decision = p.get("refund_by")
    items = {k: item("na", None) for k in ITEMS}
    items["loan"]["card"] = 0.0
    if p["status"]["key"] == "left_before":                   # someone who left earlier: only his savings to pay back
        items["refund"] = refund_item(cells, decision, bf)
        # loans not readable: ค้างยกมา / ยกไป not known, never a 0 shown as final (review, 29 Nov 2026)
        return _finish(p, form, items, bf, owe, ctx.get("paid_by"), "icebox", {}, [])
    dated, spans = p.get("_dated"), p.get("_spans") or []
    rate2 = _num(p.get("rate2"))
    items["wage"] = wage_item(cells, spans, dated, rate2, p.get("_undated") or "")
    items["commission"] = commission_item(group, rule, cells, _num(p.get("_hq_pct")))
    items["bag"] = bag_item(group, rule, cells)
    items["ot"] = ot_item(rule, cells)
    items["trip"] = trip_item(cells)
    items["bonus"] = bonus_item(group, rule, cells, dated, start, end, p.get("_first"), p.get("_last"), ctx.get("bonus_off"), p.get("_work_bonus"))
    items["refund"] = refund_item(cells, decision, bf)
    for key in ("advance", "common", "penalty", "other", "sso"):
        items[key] = deduct_item(key, cells)
    if p.get("_adv_sheet") and items["advance"]["state"] != "na":      # from a sheet on หน้าเบิกกลางเดือน, not the drop box (owner, 7 / 8 Dec 2026)
        items["advance"]["src"] = f"{pw.SHEET_LABEL} ({ {'drv': 'ใบคนขับ', 'kk': 'ใบแก่งคอย'}.get(p['_adv_sheet'], 'ยืนยันแล้ว') })"
    items["savings"] = deduct_item("savings", cells)
    if decision and not decision.get("late") and items["refund"]["state"] != "na":
        # a month that pays the savings back -- in this payroll or outside it (คืนแล้ว) -- takes none (design 29 Nov 2026; owner to
        # confirm; คืนแล้ว too: review, 29 Nov 2026): สะสมยกไป is then 0
        items["savings"] = item("ok", Z, how="ไม่คืนสะสม — เดือนนี้ไม่หักสะสม" if decision.get("kind") == "withheld" else "เดือนที่คืนสะสม ไม่หักสะสม",
                                src="เจ้าของ")
    items["loan"] = loan_item(cells, p.get("_loan_items") or [], p.get("_prev_card") or 0)
    days_c = cells.get("days") or {}
    pct = _num(rule.get("commission_pct"))
    if not pct and group not in COMMISSION_GROUPS and items["commission"]["state"] != "na":
        pct = _num(p.get("_hq_pct"))                          # the % the commission was worked with (HQ's last sheet's, amber)
    inputs = {"days": _num(days_c.get("value")), "truck": _num((days_c.get("split") or {}).get("truck")), "rate": _num(p.get("rate")), "rate2": rate2,
              "pct": pct, "bag_rate": _num(rule.get("bag_rate")), "sales": _num((cells.get("sales") or {}).get("value")),
              "bags": _num((cells.get("bags") or {}).get("value")), "fuel": _num((cells.get("fuel") or {}).get("value")),
              "ot": _num((cells.get("ot") or {}).get("value")), "trip": _num((cells.get("trip") or {}).get("value")),
              # OT's baht an hour, only for someone whose OT is asked (แก่งคอย)
              "ot_rate": (_num(rule.get("ot_rate")) or OT_RATE) if items["ot"]["state"] != "na" else None}
    return _finish(p, form, items, bf, owe if owe is not None else None, ctx.get("paid_by"), "icebox", inputs, items["wage"].get("parts") or [])


def hq_money(p: dict, own: dict, prev: Optional[dict], paid_by) -> dict:
    """A month HQ worked out itself (e.g. 2026-10): HQ's own row is what was paid -- shown as it is, never recomputed, every item ok.
    parts -> wage, commission, bag, bonus, ot, other (รายได้อื่น); deductions -> savings, advance, loan + card, common, shortage (เงินขาด /
    ความผิด), other, sso; the balances from its details (ค้างเงิน / ค้างย/ป, สะสมยกไป)."""
    parts, deds = own.get("parts") or {}, own.get("deductions") or {}
    said = f"ตามใบ HQ {pw.my(own.get('month') or '')}"

    def hq(v) -> dict:
        v = _num(v) or 0.0
        return item("ok", dec(v), how=said, src="ใบสรุปเงินเดือน HQ") if v else item("na", None)
    items = {k: item("na", None) for k in ITEMS}
    for key, part in (("wage", "wage"), ("commission", "commission"), ("bag", "bag"), ("bonus", "bonus"), ("ot", "ot"), ("extra", "other")):
        items[key] = hq(parts.get(part))
    items["refund"] = hq(own.get("refund"))
    for key, d in (("savings", "savings"), ("advance", "advance"), ("common", "common"), ("penalty", "shortage"), ("other", "other"), ("sso", "sso")):
        items[key] = hq(deds.get(d))
    loan, card = (_num(deds.get("loan")) or 0.0), (_num(deds.get("card")) or 0.0)
    items["loan"] = {**hq(loan + card), "card": card}
    cf = _num(own.get("savings_balance"))
    if prev is not None and _num(prev.get("savings_balance")) is not None:
        bf_v, bf_m = _num(prev["savings_balance"]), prev.get("month")
    elif cf is not None:
        bf_v, bf_m = cf - (_num(deds.get("savings")) or 0.0) + (_num(own.get("refund")) or 0.0), None
    else:
        bf_v, bf_m = None, None
    bf = {"value": bf_v, "state": "ok" if bf_v is not None else "miss", "from": "hq", "month": bf_m, "why": said if bf_v is not None else "ใบ HQ ไม่ได้พิมพ์ยอดสะสม"}
    owe = {"bf": _num(own.get("loan_before")) or 0.0, "cf": _num(own.get("loan_after")) or 0.0, "state": "ok", "why": ""}
    out = _finish(p, form_of(p.get("group") or "", p.get("code"), p.get("position"), p.get("branch") or ""), items, bf, owe, paid_by, "hq",
                  {"days": _num((p["cells"].get("days") or {}).get("value"))}, [])
    if cf is not None:                                        # HQ's own printed สะสมยกไป, not ours
        out["save_cf"] = {"value": cf, "state": "ok", "why": said}
    return out


# --------------------------------------------------------------------------------------------- per form (pure)
SUMS = ITEMS + ("income", "deductions", "net") + BALANCES


def _value(m: dict, key: str) -> dict:
    return m["items"][key] if key in m["items"] else m[key]


def _sum(people: list[dict]) -> tuple[dict, dict]:
    """(Σ per column, how many values in each Σ are not final). A value not final is summed by its grey part, and counted."""
    sums, partial = {}, {}
    for k in SUMS:
        total, n = Z, 0
        for p in people:
            v = _value(p["money"], k)
            if v["value"] is None:
                n += 1
                total += dec(v.get("partial"))
            else:
                total += dec(v["value"])
        sums[k] = baht(total)
        if n:
            partial[k] = n
    return sums, partial


def forms(people: list[dict]) -> dict:
    """{drv: {...}, fac: {...}, kk: {...}}: each pay form -- its label, its branch, the money columns that apply (one someone counted in it has; the
    balances and totals always), the input columns, the totals of the people counted (a branch set aside is summed apart under
    "hold", information only) with the bank / cash split, and how many are final."""
    out = {}
    for f, label in FORMS.items():
        mine = [p for p in people if p.get("money") and p["money"]["form"] == f]
        counted = [p for p in mine if not p.get("hold")]
        held = [p for p in mine if p.get("hold")]
        base = counted or mine
        cols = [k for k in COLUMNS if k in ALWAYS or any(p["money"]["items"][k]["state"] != "na" for p in base)]
        ins = [k for k in FORM_INPUTS[f] if any(p["money"]["inputs"].get(k) not in (None, 0, 0.0) for p in base)] if base else list(FORM_INPUTS[f])
        if "days" not in ins:
            ins.insert(0, "days")
        sums, partial = _sum(counted)
        pay = {}
        for key in ("bank", "cash", "none"):
            ps = [p for p in counted if (p["money"]["paid_by"] or "none") == key]
            s, part = _sum(ps) if ps else ({"net": 0.0}, {})
            pay[key] = {"label": PAID_BY.get(key, NO_PAID_BY), "people": len(ps), "net": s["net"], "partial": part.get("net", 0)}
        n = {s: sum(1 for p in counted if p["money"]["state"] == s) for s in ("ok", "carry", "miss")}
        hs, hp = _sum(held)
        out[f] = {"label": label, "branch": FORM_BRANCH[f], "columns": cols, "inputs": ins,
                  "totals": {"people": len(counted), **n, "left_before": sum(1 for p in counted if p["status"]["key"] == "left_before"),
                             "sums": sums, "partial": partial, "pay": pay},
                  "hold": {"people": len(held), "sums": hs, "partial": hp}}
    return out


def columns() -> list[dict]:
    """Every money column, in the page's order, with its label and the header group it sits under."""
    return [{"key": k, "label": LABELS[k], "group": COLUMN_GROUP[k]} for k in COLUMNS]


def _reasons(m: dict, state: str) -> str:
    if state == "miss":
        return " · ".join(m["missing"])
    return " · ".join(m["items"][k]["why"] or LABELS[k] for k in ITEMS if m["items"][k]["state"] == "carry")       # each why names its input


def undone_people(people: list[dict]) -> list[dict]:
    """The people of a form whose figures are not final yet, as the export's status lists them (payroll.export_status): red first
    (รับสุทธิติดลบ, then not final), then amber (a stand-in), each by code. [{kind: person, id, code, who, state: negative|miss|carry,
    why}]. A branch set aside (แก่งคอย) is in no list: the caller leaves it out.
    A person whose รับสุทธิ is final is still undone while a balance of his (สะสม / ค้าง ยกมา, ยกไป) is a stand-in or not known (review,
    29 Nov 2026: an exported สะสมยกไป is next month's final สะสมยกมา -- a stand-in exported would become final with no amber anywhere).
    Each balance's reason once (สะสมยกไป's often repeats สะสมยกมา's or an item's).
    A person of a branch that has no form of its own (only สระบุรี's and แก่งคอย's exist; form_of puts anyone else on สระบุรี's) is
    not final either (review, 29 Nov 2026): a third branch is never paid silently on สระบุรี's form."""
    rank = {"negative": 0, "miss": 1, "carry": 2}
    out = []
    for p in people:
        m = p.get("money")
        if not m or p.get("hold"):
            continue
        bal = [k for k in BALANCES if (m.get(k) or {}).get("state", "ok") not in ("ok", "na")]
        stray = bool(p.get("branch")) and p["branch"] != FORM_BRANCH.get(m.get("form"), p["branch"])
        if m["state"] == "ok" and not bal and not stray:
            continue
        worst_bal = "miss" if any(m[k]["state"] == "miss" for k in bal) else "carry" if bal else "ok"
        if m["net"].get("why") == NEGATIVE:
            state = "negative"
        else:
            state = "miss" if stray or "miss" in (m["state"], worst_bal) else "carry"
        whys = [NEGATIVE if state == "negative" else _reasons(m, m["state"]) if m["state"] != "ok" else ""]
        if stray:
            whys.insert(0, NO_FORM.format(branch=p["branch"], form=FORMS.get(m.get("form"), "")))
        for k in bal:
            w = (m[k].get("why") or "").strip()
            if not w or not any(w in x for x in whys if x):
                whys.append(f"{LABELS[k]} ({w})" if w else LABELS[k])
        why = " · ".join(x for x in whys if x)
        out.append({"kind": "person", "id": p["id"], "code": p.get("code") or "", "who": f"{p.get('code') or ''} {p.get('name') or ''}".strip(),
                    "state": state, "why": why or ("ยังไม่ครบ" if state == "miss" else "ใช้ค่าแทน")})
    return sorted(out, key=lambda r: (rank[r["state"]], r["code"], str(r["id"])))


def fingerprint(people: list[dict]) -> str:
    """16 hex of the figures as the page shows them (every person counted: his form, each money value and state), of one form's people
    for its export: only the figures the owner saw are exported and recorded -- a figure that changed after his page was read is
    refused (409), and a recorded export whose fingerprint is not today's says the figures changed since."""
    rows = []
    for p in sorted((x for x in people if x.get("money") and not x.get("hold")), key=lambda x: str(x["id"])):
        m = p["money"]
        rows.append([str(p["id"]), m["form"], m["state"], m["paid_by"],
                     [[k, m["items"][k]["value"], m["items"][k]["partial"], m["items"][k]["state"]] for k in ITEMS],
                     [[k, _value(m, k)["value"], _value(m, k).get("partial"), _value(m, k)["state"]] for k in ("income", "deductions", "net") + BALANCES]])
    return hashlib.sha256(json.dumps(rows, ensure_ascii=False, sort_keys=True).encode("utf-8")).hexdigest()[:16]


LINE_KEYS = ITEMS + ("income", "deductions", "net") + BALANCES


def closing_lines(month: str, people: list[dict]) -> list[dict]:
    """The rows of pay_closing_lines (schema_v99.sql) of the people of a form being exported: one a person, every money figure (None where not final),
    his form, whether he was set aside or had left before. No account number: the answer never carries one."""
    out = []
    for p in people:
        m = p.get("money")
        if not m:
            continue
        row = {"month": month, "employee_id": p["id"], "code": p.get("code") or "", "form": m["form"], "branch": p.get("branch") or None,
               "pay_group": p.get("group") or None, "held": bool(p.get("hold")), "left_before": p["status"]["key"] == "left_before",
               "state": m["state"] if m["state"] in ("ok", "carry", "miss") else "ok", "days": m["inputs"].get("days"),
               "loan_card": m["items"]["loan"].get("card"), "paid_by": m["paid_by"]}
        for k in LINE_KEYS:
            row[k] = _value(m, k)["value"]
        for k in BALANCES:                 # a balance not final is stored empty: next month never reads a stand-in as final (closed_balance)
            if (m.get(k) or {}).get("state") != "ok":
                row[k] = None
        out.append(row)
    return out
