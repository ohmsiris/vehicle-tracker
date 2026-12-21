"""
อะไหล่รถ: which truck a car-parts shop's part went on (owner, 21 Dec 2026; mockup Ticketing/6 ตัวอย่างบิลและรูป/บิล 12-2569).

A บิลซื้อของ of type "อะไหล่รถ (ไม่ระบุคัน)" (purchasing, purpose truck_parts -- หจก. ปัญจบวรอะไหล่) names no truck, no mileage and
nobody who took the parts. The company's own mechanic writes what he did in สมุดงานซ่อม (maintenance_events, source manual, done in
the factory). This module ties the two together so a part that was bought and never fitted to anything shows:

  1. the kind of part is the kind of job     กรองเครื่อง <-> เปลี่ยนกรองน้ำมันเครื่อง (PART_TYPES; left / right and front / rear must agree)
  2. the truck is the model the part is for  D-MAX, REVO, NPR in the bill's words against the truck's make and model; no model = any truck
  3. the days are close                      the job is at most AFTER_DAYS after the bill date, or at most BEFORE_DAYS before it
  4. one piece for one job                   2 bought, 1 used: 1 waits for the next job
  5. matched at once, nothing to approve     "เปลี่ยนคัน" corrects it; one switch (truck_part_settings auto) turns the matching off
  6. a piece waiting over OLD_DAYS days      is red, and a line on the OWNER's home page (never anybody else's)

Oil, grease and the like are bought for many trucks (ของใช้รวม): never tied to one truck, never flagged.

Nothing of a match is stored: it is worked out from the bills and the jobs every time (match), oldest bill first, so a job typed a week
late still finds its part. Only what a person decided is stored (truck_part_links, schema_v132):
  truck   this many pieces went on this truck (on this job, when one is picked)
  not     the automatic match of this line with this job is wrong -- never offered again
  shared  the line is ของใช้รวม
  spare   the owner knows it is kept as a spare (out of the waiting count; owner only)
The books are not touched: the bill is already truck repairs (6100) whichever truck it was.
"""
from __future__ import annotations

import re
import time
import uuid
from datetime import date, datetime, timedelta, timezone
from typing import Optional

from app import supabase

AFTER_DAYS = 14                      # a job this long after the bill date can still be what the part was bought for
BEFORE_DAYS = 7                      # the shop bills a few days after the mechanic took the part
OLD_DAYS = 14                        # a piece still waiting after this many days is flagged to the owner
LOOK_BACK_DAYS = 400                 # bills older than this are out of the page
MANY = 50                            # "200 ตัว" of bolts is one lot, not 200 pieces to follow
KINDS = ("truck", "not", "shared", "spare")
NEEDS_V132 = "ต้องรันไฟล์ schema_v132.sql ใน Supabase ก่อน"
IN_HOUSE_WORDS = ("ซ่อมในโรงงาน", "ในโรงงาน", "ช่างเอ๋")
IMPORT_MARK = "ประวัติจากศูนย์บริการ"


class InvalidPart(ValueError):
    pass


class NotFound(Exception):
    pass


# ------------------------------------------------------------------ pure: reading a part / a job line
def norm(text) -> str:
    """One spelling for matching: lower case, no spaces or marks, คลัทช์ / คลัตช์ / คลัช and the like folded together."""
    s = re.sub(r"[\s\-_./\"'()*,:]+", "", str(text or "").lower())
    s = re.sub(r"ค[ลร]ั[ทต]?[ชซ]์?", "คลัช", s)
    s = re.sub(r"โช[๊้็]?[คก]", "โช้ค", s)
    s = re.sub(r"(?:มู่?เล่?ย์?|พู่?ล+เล่?ย์?)", "มู่เล่ย์", s)
    for a, b in (("ไส้กรอง", "กรอง"), ("เบรค", "เบรก"), ("ไดชาร์ท", "ไดชาร์จ"), ("แบ็ต", "แบต"), ("ลูกลอก", "ลูกรอก")):
        s = s.replace(a, b)
    return s


# (key, group, words of the part on a bill, words of the job in สมุดงานซ่อม, front / rear matters). The first that fits a part is its kind.
PART_TYPES: list[tuple[str, str, str, str, bool]] = [
    ("oil_filter", "filter", r"กรอง(?:น้ำมัน)?เครื่อง", r"กรอง(?:น้ำมัน)?เครื่อง", False),
    ("fuel_filter", "filter", r"กรอง(?:โซล่า|ดีเซล|น้ำมันเชื้อเพลิง|เชื้อเพลิง|ดักน้ำ)", r"กรอง(?:โซล่า|ดีเซล|น้ำมันเชื้อเพลิง|เชื้อเพลิง|ดักน้ำ)", False),
    ("air_filter", "filter", r"กรองอากาศ", r"กรองอากาศ", False),
    ("cabin_filter", "filter", r"กรองแอร์", r"กรองแอร์", False),
    ("mirror", "mirror", r"เนื้อกระจก|กระจกมองข้าง|กระจกข้าง", r"เนื้อกระจก|กระจกมองข้าง|กระจกข้าง", False),
    ("clutch_slave", "clutch", r"ปั๊มคลัชล่าง", r"ปั๊มคลัชล่าง", False),
    ("clutch_master", "clutch", r"(?:แม่)?ปั๊มคลัชบน", r"(?:แม่)?ปั๊มคลัชบน", False),
    ("clutch_hose", "clutch", r"สาย(?:อ่อน)?คลัช", r"สาย(?:อ่อน)?คลัช", False),
    ("clutch_bearing", "clutch", r"ลูกปืน(?:กด)?คลัช", r"ลูกปืน(?:กด)?คลัช", False),
    ("clutch_cover", "clutch", r"หวีคลัช|จานกดคลัช", r"หวีคลัช|จานกดคลัช", False),
    ("clutch_disc", "clutch", r"แผ่นคลัช|จานคลัช|ผ้าคลัช", r"แผ่นคลัช|จานคลัช|ผ้าคลัช", False),
    ("belt_tensioner", "belt", r"ตัวตั้งสายพาน|ลูกรอกสายพาน", r"ตัวตั้งสายพาน|ลูกรอกสายพาน", False),
    ("ac_belt", "belt", r"สายพาน(?:คอม)?แอร์", r"สายพาน(?:คอม)?แอร์", False),
    ("fan_belt", "belt", r"สายพาน(?:พัดลม|หน้าเครื่อง|ไดชาร์จ)", r"สายพาน(?:พัดลม|หน้าเครื่อง|ไดชาร์จ)", False),
    ("ac_pulley", "belt", r"มู่เล่ย์คอม", r"มู่เล่ย์คอม", False),
    ("brake_cable", "brake", r"สายเบรกมือ", r"สายเบรกมือ", False),
    ("brake_hose", "brake", r"สายอ่อนเบรก", r"สายอ่อนเบรก", False),
    ("brake_master", "brake", r"แม่ปั๊มเบรก", r"แม่ปั๊มเบรก", False),
    ("brake_cylinder", "brake", r"กระบอกเบรก|ลูกยางเบรก", r"กระบอกเบรก|ลูกยางเบรก", True),
    ("brake_shoe", "brake", r"ก้ามเบรก", r"ก้ามเบรก", True),
    ("brake_pad", "brake", r"ผ้า(?:ดิส(?:ก์)?)?เบรก", r"ผ้า(?:ดิส(?:ก์)?)?เบรก", True),
    ("wheel_bearing", "wheel", r"ลูกปืนล้อ", r"ลูกปืนล้อ", True),
    ("shock", "suspension", r"โช้ค(?:อัพ)?(?!ฝา)", r"โช้ค(?:อัพ)?(?!ฝา)", True),
    ("ball_joint_arm", "suspension", r"ลูกหมากปีกนก", r"ลูกหมากปีกนก", False),
    ("tie_rod", "suspension", r"ลูกหมากคันชัก", r"ลูกหมากคันชัก", False),
    ("rack_end", "suspension", r"ลูกหมากแร็?ค", r"ลูกหมากแร็?ค", False),
    ("stabiliser_link", "suspension", r"ลูกหมากกันโคลง", r"ลูกหมากกันโคลง", False),
    ("gear_joint", "gear", r"ลูกหมาก(?:สาย)?เกียร์", r"ลูกหมาก(?:สาย)?เกียร์", False),
    ("tail_lamp", "lamp", r"ไฟท้าย", r"ไฟท้าย", False),
    ("head_lamp", "lamp", r"ไฟหน้า", r"ไฟหน้า", False),
    ("turn_lamp", "lamp", r"ไฟเลี้ยว", r"ไฟเลี้ยว", False),
    ("bulb", "lamp", r"หลอดไฟ", r"หลอดไฟ", False),
    ("battery", "electric", r"แบตเตอรี่", r"แบต", False),
    ("alternator", "electric", r"ไดชาร์จ", r"ไดชาร์จ", False),
    ("starter", "electric", r"ไดสตาร์ท", r"ไดสตาร์ท", False),
    ("wiper", "body", r"ใบปัดน้ำฝน|ยางปัดน้ำฝน", r"ใบปัดน้ำฝน|ยางปัดน้ำฝน|ที่ปัดน้ำฝน", False),
    ("door_lock", "body", r"กลอนประตู", r"กลอนประตู", False),
    ("water_pump", "cooling", r"ปั๊มน้ำ", r"ปั๊มน้ำ", False),
    ("thermostat", "cooling", r"วาล์วน้ำ", r"วาล์วน้ำ", False),
    ("radiator_hose", "cooling", r"ท่อ(?:ยาง)?(?:หม้อ)?น้ำ", r"ท่อ(?:ยาง)?(?:หม้อ)?น้ำ", False),
    ("radiator", "cooling", r"หม้อน้ำ", r"เปลี่ยนหม้อน้ำ", False),
    ("glow_plug", "engine", r"หัวเผา", r"หัวเผา", False),
    ("injector", "engine", r"หัวฉีด", r"หัวฉีด", False),
    ("engine_mount", "engine", r"แท่นเครื่อง", r"แท่นเครื่อง", False),
    ("u_joint", "driveline", r"ยอย(?:เพลา|กากบาท)|กากบาท", r"ยอย(?:เพลา|กากบาท)|กากบาท", False),
    ("centre_bearing", "driveline", r"(?:ลูกปืน|ยาง)เพลากลาง", r"(?:ลูกปืน|ยาง)เพลากลาง", False),
    ("leaf_bush", "suspension", r"หูแหนบ|บู[ชท]แหนบ|สะดือแหนบ", r"หูแหนบ|บู[ชท]แหนบ|สะดือแหนบ", False),
    ("leaf_spring", "suspension", r"แหนบ", r"เปลี่ยนแหนบ|เสริมแหนบ", True),
    ("horn", "electric", r"แตร", r"แตร", False),
]
_TYPES = [(k, g, re.compile(p), re.compile(j), axle) for k, g, p, j, axle in PART_TYPES]
_AXLE = {k: axle for k, _g, _p, _j, axle in PART_TYPES}
_GROUP = {k: g for k, g, _p, _j, _a in PART_TYPES}
# a job that names the system but not the part ("คลัทช์ยัน ตั้งใหม่"): shown beside a waiting part as a near job, never matched
GROUP_WORDS = {"clutch": r"คลัช", "brake": r"เบรก", "mirror": r"กระจก", "belt": r"สายพาน|มู่เล่ย์", "filter": r"กรอง", "wheel": r"ลูกปืนล้อ|ดุมล้อ",
               "suspension": r"ช่วงล่าง|โช้ค|ลูกหมาก|แหนบ", "lamp": r"ไฟ", "cooling": r"หม้อน้ำ|ความร้อน|น้ำรั่ว", "gear": r"เกียร์",
               "electric": r"แบต|ไดชาร์จ|ไดสตาร์ท|แตร", "driveline": r"เพลา", "engine": r"หัวเผา|หัวฉีด|แท่นเครื่อง", "body": r"ประตู|ปัดน้ำฝน"}
_GROUPS = {g: re.compile(p) for g, p in GROUP_WORDS.items()}

# ของใช้รวม: bought by the bottle or drum for many trucks. (words on the bill, the job that uses it)
SHARED = [
    (r"^(?:น้ำมันเครื่อง|นมค)|\d{1,2}w\d{2}", r"(?<!กรอง)น้ำมันเครื่อง", "ถ่ายน้ำมันเครื่อง"),     # ปัญจบวร writes "นมค. VAL ... 10W30"
    (r"^น้ำมันเกียร์", r"(?<!กรอง)น้ำมันเกียร์", "ถ่ายน้ำมันเกียร์"),
    (r"^น้ำมันเฟืองท้าย", r"น้ำมันเฟืองท้าย", "ถ่ายน้ำมันเฟืองท้าย"),
    (r"^น้ำมันเบรก", r"น้ำมันเบรก", "เปลี่ยนน้ำมันเบรก"),
    (r"^น้ำยา(?:หม้อน้ำ|หล่อเย็น)|^คูลแลนท์|^coolant", r"น้ำยา(?:หม้อน้ำ|หล่อเย็น)|คูลแลนท์", "เปลี่ยนน้ำยาหม้อน้ำ"),
    (r"^น้ำมัน|^นม[กบฟ]|^จาระบี|^น้ำยา|^น้ำกลั่น|^กาว|^สเปรย์|^ซิลิโคน|^ผ้าเช็ด|^ทินเนอร์", None, None),
]
_SHARED = [(re.compile(p), re.compile(j) if j else None, label) for p, j, label in SHARED]

# the truck a part is for, in the bill's own words. (label shown, words, family)
MODEL_WORDS = [
    ("D-Max", r"D[\s\-]?MAX|ดีแม็?[กค]ซ์?", "dmax"), ("Vigo", r"VIGO|วีโก้", "vigo"), ("Revo", r"REVO|รีโว่", "revo"),
    ("NPR", r"NPR", "isuzu_n"), ("NLR", r"NLR", "isuzu_n"), ("NQR", r"NQR", "isuzu_n"), ("NKR", r"NKR", "isuzu_n"), ("NMR", r"NMR", "isuzu_n"),
    ("ELF", r"ELF", "isuzu_n"), ("FTR", r"FTR|DECA", "isuzu_f"), ("FVM", r"FVM", "isuzu_f"),
    ("Dutro", r"DUTRO|ดูโทร", "hino_dutro"), ("Mega", r"MEGA|เมก้า", "hino_mega"), ("Hino", r"HINO|ฮีโน่", "hino"),
    ("Triton", r"TRITON|ไทรทัน", "other"), ("Navara", r"NAVARA|นาวาร่า", "other"), ("Ranger", r"RANGER", "other"), ("Fuso", r"FUSO|ฟูโซ่", "other"),
]
_MODELS = [(label, re.compile(rf"(?<![A-Za-z])(?:{p})(?![A-Za-z])", re.I), fam) for label, p, fam in MODEL_WORDS]


def part_type(description) -> Optional[str]:
    s = norm(description)
    return next((k for k, _g, p, _j, _a in _TYPES if p.search(s)), None)


def job_types(description) -> set:
    s = norm(description)
    return {k for k, _g, _p, j, _a in _TYPES if j.search(s)}


def job_groups(description) -> set:
    s = norm(description)
    return {g for g, p in _GROUPS.items() if p.search(s)}


def side_of(description) -> Optional[str]:
    """'R' / 'L' when the words name one side (RH, LH, ขวา, ซ้าย); None for both or neither."""
    t = str(description or "")
    r = bool(re.search(r"(?<![A-Za-z])R/?H(?![A-Za-z])|ขวา", t, re.I))
    left = bool(re.search(r"(?<![A-Za-z])L/?H(?![A-Za-z])|ซ้าย", t, re.I))
    return "R" if r and not left else "L" if left and not r else None


def axle_of(description) -> Optional[str]:
    """'F' / 'B' when the words name the front or the rear (หน้า, หลัง, FR, RR); None for both or neither."""
    t = str(description or "")
    f = bool(re.search(r"หน้า|(?<![A-Za-z])(?:FR|FRONT)(?![A-Za-z])", t, re.I))
    b = bool(re.search(r"หลัง|(?<![A-Za-z])(?:RR|REAR)(?![A-Za-z])", t, re.I))
    return "F" if f and not b else "B" if b and not f else None


def part_models(description) -> list[tuple[str, str]]:
    """[(label, family)] the bill's words name, in the order written; [] = the part fits any truck."""
    t = str(description or "")
    hits = sorted(((m.start(), label, fam) for label, rx, fam in _MODELS for m in [rx.search(t)] if m), key=lambda h: h[0])
    out = [(label, fam) for _at, label, fam in hits]
    if any(fam.startswith("hino_") for _l, fam in out):                    # "HINO DUTRO" is a Dutro's part, not every Hino's
        out = [(label, fam) for label, fam in out if fam != "hino"]
    return out


def model_text(description) -> str:
    return " / ".join(label for label, _f in part_models(description)) or "ทุกรุ่น"


def vehicle_families(v: Optional[dict]) -> set:
    v = v or {}
    make, model = str(v.get("make") or "").lower(), str(v.get("model") or "").lower()
    out = set()
    if re.search(r"d[\s\-]?max", model):
        out.add("dmax")
    if "revo" in model:
        out.add("revo")
    if "vigo" in model:
        out.add("vigo")
    if re.search(r"\bn[lmpqk]r\b|\belf\b", model):
        out.add("isuzu_n")
    if re.search(r"ftr|fvm|deca", model):
        out.add("isuzu_f")
    if "hino" in make:
        out.add("hino")
        if "dutro" in model:
            out.add("hino_dutro")
        if "mega" in model:
            out.add("hino_mega")
    return out


def model_short(v: Optional[dict]) -> str:
    """The truck's model in a word for a chip: D-Max, Revo, NLR, Dutro."""
    v = v or {}
    model = str(v.get("model") or "")
    for word, rx in (("D-Max", r"d[\s\-]?max"), ("Revo", r"revo"), ("Vigo", r"vigo")):
        if re.search(rx, model, re.I):
            return word
    first = model.split()[0] if model.split() else ""
    return first or str(v.get("make") or "").title()


def fits(models: list[tuple[str, str]], v: Optional[dict]) -> bool:
    """Is the part for this truck's model? A part that names no model fits every truck; ISUZU's N trucks share their parts' names
    (a shop writes NPR on a part an NLR takes too)."""
    return not models or bool({fam for _l, fam in models} & vehicle_families(v))


def shared_kind(description) -> Optional[int]:
    """Index into SHARED when the line is oil, grease, glue ... (bought for many trucks); None for a part."""
    s = norm(description)
    return next((i for i, (p, _j, _l) in enumerate(_SHARED) if p.search(s)), None)


def pieces_of(line: dict) -> int:
    """How many pieces to follow: the quantity when it is a small whole number, else 1 (1.5 m of hose, 200 bolts = one lot)."""
    try:
        q = float(line.get("quantity"))
    except (TypeError, ValueError):
        return 1
    return int(round(q)) if 1 <= q <= MANY and abs(q - round(q)) < 1e-9 else 1


def line_cost(line: dict) -> float:
    """What the line cost in all, VAT in and the shop's discount off (unit_cost is purchasing.line_costs)."""
    try:
        if line.get("unit_cost") is not None and line.get("quantity"):
            return round(float(line["unit_cost"]) * float(line["quantity"]), 2)
        return round(float(line.get("line_total") or 0), 2)
    except (TypeError, ValueError):
        return 0.0


def as_day(value) -> Optional[date]:
    try:
        return date.fromisoformat(str(value)[:10])
    except ValueError:
        return None


def in_house(ev: dict) -> bool:
    """A สมุดงานซ่อม record of work done in the factory: typed by hand, not a dealer's history, and no outside shop named."""
    if ev.get("source") != "manual" or str(ev.get("notes") or "").startswith(IMPORT_MARK):
        return False
    who = re.sub(r"\s+", "", str(ev.get("performed_by") or ev.get("vendor") or ""))
    return not who or any(w in who for w in IN_HOUSE_WORDS)


def truck_tag(v: Optional[dict]) -> str:
    v = v or {}
    num = str(v.get("vehicle_number") or "").strip()
    head = f"#{num}" if num else " ".join(str(v.get("plate_number") or "").split()) or "รถ"
    return " ".join(x for x in (head, model_short(v)) if x)


def plate_of(v: Optional[dict]) -> str:
    """Truck numbers repeat between the branches and between big and small trucks: the plate goes with every truck named."""
    return " ".join(str((v or {}).get("plate_number") or "").split())


def job_lines(events: list[dict], vehicles: dict) -> list[dict]:
    """Every line of every in-house job, as something a part can go on."""
    out = []
    for ev in events:
        day = as_day(ev.get("event_date"))
        if not day or not ev.get("vehicle_id") or not in_house(ev):
            continue
        for i, ln in enumerate(sorted(ev.get("bill_line_items") or [], key=lambda x: x.get("line_number") or 0)):
            text = re.sub(r"\s+", " ", str(ln.get("description") or "")).strip()
            if not text:
                continue
            out.append({"event_id": ev["id"], "vehicle_id": ev["vehicle_id"], "vehicle": vehicles.get(ev["vehicle_id"]), "day": day, "no": i,
                        "text": text, "norm": norm(text), "types": job_types(text), "groups": job_groups(text), "side": side_of(text),
                        "axle": axle_of(text), "taken": False})
    return out


def _agrees(a, b) -> bool:
    return a is None or b is None or a == b


def _in_window(job_day: date, bill_day: date) -> bool:
    return -BEFORE_DAYS <= (job_day - bill_day).days <= AFTER_DAYS


def _use(part: dict, jl: Optional[dict], pieces: int, by: str, *, vehicle: Optional[dict] = None, vehicle_id=None, event_id=None, day=None,
         link_id=None) -> dict:
    day = jl["day"] if jl else day
    v = jl["vehicle"] if jl else vehicle
    return {"vehicle_id": jl["vehicle_id"] if jl else vehicle_id, "truck": truck_tag(v), "plate": plate_of(v),
            "event_id": jl["event_id"] if jl else event_id, "date": day.isoformat() if day else None, "job": jl["text"] if jl else "",
            "pieces": pieces, "cost": round(part["piece_cost"] * pieces, 2), "by": by, "link_id": link_id,
            "days": (day - part["day"]).days if day else None}


def match(lines: list[dict], events: list[dict], links: list[dict], vehicles: dict, today: date, auto: bool = True) -> list[dict]:
    """Every truck-parts bill line with where its pieces went. lines carry bill_date; events carry bill_line_items. Oldest bill first
    takes a job first; what a person decided (links) comes before anything automatic. Pure."""
    jobs = job_lines(events, vehicles)
    by_event: dict = {}
    for jl in jobs:
        by_event.setdefault(jl["event_id"], []).append(jl)
    event_meta = {ev["id"]: ev for ev in events}
    by_line: dict = {}
    for lk in links:
        by_line.setdefault(lk.get("purchase_line_id"), []).append(lk)

    parts = []
    for ln in lines:
        day = as_day(ln.get("bill_date"))
        if not day:
            continue
        mine = by_line.get(ln["id"], [])
        pieces = pieces_of(ln)
        cost = line_cost(ln)
        hand_truck = [lk for lk in mine if lk.get("kind") == "truck"]
        sk = shared_kind(ln.get("description"))
        p = {**ln, "day": day, "pieces": pieces, "cost": cost, "piece_cost": round(cost / pieces, 2), "type": part_type(ln.get("description")),
             "models": part_models(ln.get("description")), "model_text": model_text(ln.get("description")), "side": side_of(ln.get("description")),
             "axle": axle_of(ln.get("description")), "uses": [], "left": pieces, "hint": None, "shared_jobs": [],
             "shared": not hand_truck and (any(lk.get("kind") == "shared" for lk in mine) or sk is not None), "shared_kind": sk,
             "spare": any(lk.get("kind") == "spare" for lk in mine), "rejected": {lk.get("event_id") for lk in mine if lk.get("kind") == "not"}}
        parts.append(p)
        for lk in sorted(hand_truck, key=lambda x: str(x.get("created_at") or "")):               # what a person decided
            n = min(p["left"], max(1, int(lk.get("pieces") or 1)))
            if n <= 0:
                break
            jl = None
            if lk.get("event_id"):
                free = [j for j in by_event.get(lk["event_id"], []) if not j["taken"]]
                jl = next((j for j in free if p["type"] and p["type"] in j["types"]), None) or next(iter(free), None) \
                    or next(iter(by_event.get(lk["event_id"], [])), None)
            if jl:
                if p["type"] and p["type"] in jl["types"]:
                    jl["taken"] = True
                p["uses"].append(_use(p, jl, n, "hand", link_id=lk.get("id")))
            else:
                ev = event_meta.get(lk.get("event_id")) or {}
                p["uses"].append(_use(p, None, n, "hand", vehicle=vehicles.get(lk.get("vehicle_id")), vehicle_id=lk.get("vehicle_id"),
                                      event_id=lk.get("event_id") if ev else None, day=as_day(ev.get("event_date")) or as_day(lk.get("used_on")),
                                      link_id=lk.get("id")))
            p["left"] -= n

    parts.sort(key=lambda p: (p["day"], str(p.get("bill_id") or ""), p.get("line_number") or 0))
    for p in parts:                                                                                # the automatic matches, oldest bill first
        if not auto or p["shared"] or p["spare"] or not p["type"] or p["left"] <= 0:
            continue
        used_events = {u["event_id"] for u in p["uses"] if u.get("event_id")}
        found = [j for j in jobs if p["type"] in j["types"] and not j["taken"] and j["event_id"] not in p["rejected"]
                 and _in_window(j["day"], p["day"]) and fits(p["models"], j["vehicle"]) and _agrees(p["side"], j["side"])
                 and (not _AXLE[p["type"]] or _agrees(p["axle"], j["axle"]))]
        found.sort(key=lambda j: (abs((j["day"] - p["day"]).days), j["day"], str(j["event_id"]), j["no"]))
        for j in found:
            if p["left"] <= 0:
                break
            if j["event_id"] in used_events:                    # one piece for one job
                continue
            j["taken"] = True
            used_events.add(j["event_id"])
            p["uses"].append(_use(p, j, 1, "auto"))
            p["left"] -= 1

    for p in parts:
        p["waiting"] = 0 if p["shared"] or p["spare"] else p["left"]
        p["wait_days"] = (today - p["day"]).days if p["waiting"] else None
        p["old"] = bool(p["waiting"]) and p["wait_days"] > OLD_DAYS
        if p["shared"] and p["shared_kind"] is not None and _SHARED[p["shared_kind"]][1] is not None:
            rx = _SHARED[p["shared_kind"]][1]
            seen, rows = set(), []
            for j in sorted(jobs, key=lambda j: (j["day"], str(j["event_id"]))):
                if j["event_id"] in seen or not (0 <= (j["day"] - p["day"]).days <= AFTER_DAYS) or not rx.search(j["norm"]):
                    continue
                seen.add(j["event_id"])
                rows.append({"truck": truck_tag(j["vehicle"]), "plate": plate_of(j["vehicle"]), "date": j["day"].isoformat(), "event_id": j["event_id"]})
            p["shared_jobs"] = {"label": _SHARED[p["shared_kind"]][2], "jobs": rows[:8]}
        if p["waiting"] and not p["uses"] and p["type"]:                                           # a near job that names the system only
            group = _GROUP[p["type"]]
            near = [j for j in jobs if group in j["groups"] and not j["types"] and _in_window(j["day"], p["day"])
                    and fits(p["models"], j["vehicle"]) and j["event_id"] not in p["rejected"] and p["models"]]
            near.sort(key=lambda j: (abs((j["day"] - p["day"]).days), j["day"]))
            if near:
                j = near[0]
                p["hint"] = {"truck": truck_tag(j["vehicle"]), "plate": plate_of(j["vehicle"]), "date": j["day"].isoformat(), "job": j["text"], "event_id": j["event_id"],
                             "vehicle_id": j["vehicle_id"]}
    return parts


def public_line(p: dict, owner: bool) -> dict:
    """A matched line as the page gets it. The red of a long wait is the owner's to see: anybody else gets it as a plain wait."""
    return {"id": p["id"], "bill_id": p.get("bill_id"), "line_number": p.get("line_number"), "description": p.get("description") or "",
            "product_code": p.get("product_code") or "", "discount_pct": p.get("discount_pct"), "unit": p.get("unit") or "",
            "quantity": p.get("quantity"), "pieces": p["pieces"], "piece_cost": p["piece_cost"], "cost": p["cost"], "model_text": p["model_text"],
            "uses": p["uses"], "left": p["left"], "waiting": p["waiting"], "wait_days": p["wait_days"], "old": bool(owner and p["old"]),
            "shared": p["shared"], "shared_jobs": p["shared_jobs"] or None, "spare": p["spare"], "hint": p["hint"]}


def totals(parts: list[dict], today: date, month_bounds: tuple[date, date], owner: bool) -> dict:
    """The page's five tiles. The first three are the month's buying (company month, 26th - 25th); the waiting ones are every bill's."""
    start, end = month_bounds
    month = [p for p in parts if start <= p["day"] <= end]
    known = [(p, u) for p in month for u in p["uses"]]
    shared = [p for p in month if p["shared"]]
    waiting = [p for p in parts if p["waiting"]]
    old = [p for p in waiting if p["old"]]
    money = lambda rows: round(sum(rows), 2)                                                       # noqa: E731
    trucks = list(dict.fromkeys(u["truck"].split(" ")[0] for _p, u in sorted(known, key=lambda k: k[1].get("date") or "", reverse=True) if u.get("truck")))
    out = {
        "month": {"total": money(p["cost"] for p in month), "bills": len({p.get("bill_id") for p in month}), "lines": len(month),
                  "pieces": sum(p["pieces"] for p in month)},
        "known": {"baht": money(u["cost"] for _p, u in known), "pieces": sum(u["pieces"] for _p, u in known), "trucks": trucks},
        "shared": {"baht": money(p["cost"] for p in shared), "lines": len(shared)},
        "month_waiting": money(p["piece_cost"] * p["waiting"] for p in month),
        "waiting": {"baht": money(p["piece_cost"] * p["waiting"] for p in waiting), "pieces": sum(p["waiting"] for p in waiting),
                    "oldest_days": max((p["wait_days"] for p in waiting), default=None)},
        "old": None,
    }
    if owner:
        out["old"] = {"pieces": sum(p["waiting"] for p in old), "baht": money(p["piece_cost"] * p["waiting"] for p in old),
                      "oldest": min((p["day"] for p in old), default=None)}
        if out["old"]["oldest"]:
            out["old"]["oldest"] = out["old"]["oldest"].isoformat()
    return out


def clean_link(data: dict, part: dict, *, owner: bool, vehicles: dict, events: dict) -> dict:
    """What a person decided about one line -> a truck_part_links row (without the line id). `part` is the line as match() gave it."""
    kind = str((data or {}).get("action") or "").strip()
    if kind not in KINDS:
        raise InvalidPart("ไม่รู้จักคำสั่งนี้")
    if kind == "spare" and not owner:
        raise InvalidPart("เฉพาะเจ้าของเท่านั้นที่กดรับทราบว่าเก็บเป็นอะไหล่สำรองได้")
    row = {"kind": kind, "vehicle_id": None, "event_id": None, "pieces": None, "used_on": None}
    if kind in ("shared", "spare"):
        return row
    event_id = str(data.get("event_id") or "").strip() or None
    if event_id and event_id not in events:
        raise InvalidPart("ไม่พบงานซ่อมนี้")
    if kind == "not":
        if not event_id:
            raise InvalidPart("ต้องระบุงานซ่อมที่ไม่ใช่")
        return {**row, "event_id": event_id}
    vehicle_id = str(data.get("vehicle_id") or "").strip() or (events[event_id].get("vehicle_id") if event_id else None)
    if not vehicle_id or vehicle_id not in vehicles:
        raise InvalidPart("เลือกรถก่อน")
    if event_id and events[event_id].get("vehicle_id") != vehicle_id:
        raise InvalidPart("งานซ่อมนี้ไม่ใช่ของรถคันที่เลือก")
    try:
        pieces = int(data.get("pieces") or 1)
    except (TypeError, ValueError):
        raise InvalidPart("จำนวนชิ้นต้องเป็นตัวเลข")
    hand = sum(u["pieces"] for u in part["uses"] if u["by"] == "hand")
    if pieces < 1 or pieces > part["pieces"] - hand:
        raise InvalidPart(f"บรรทัดนี้เหลือให้เลือกได้อีก {max(0, part['pieces'] - hand)} ชิ้น")
    used_on = None
    if not event_id and data.get("used_on"):
        day = as_day(data.get("used_on"))
        if not day or day.year > 2400:
            raise InvalidPart("วันที่ใช้ไม่ถูกต้อง (ใช้ปี ค.ศ.)")
        used_on = day.isoformat()
    return {**row, "vehicle_id": vehicle_id, "event_id": event_id, "pieces": pieces, "used_on": used_on}


# ------------------------------------------------------------------ reading and writing
_probe = {"at": 0.0, "ok": False}


def has_v132() -> bool:
    now = time.time()
    if now - _probe["at"] < 30:
        return _probe["ok"]
    try:
        supabase.select("truck_part_links", {"select": "id", "limit": "1"})
        supabase.select("truck_part_settings", {"select": "key", "limit": "1"})
        ok = True
    except supabase.SupabaseError:
        ok = False
    _probe.update(at=now, ok=ok)
    return ok


def auto_on() -> bool:
    rows = supabase.select("truck_part_settings", {"select": "value", "key": "eq.auto", "limit": "1"})
    return not rows or rows[0].get("value") is not False


def set_auto(on: bool) -> dict:
    if not has_v132():
        raise InvalidPart(NEEDS_V132)
    supabase.insert("truck_part_settings", [{"key": "auto", "value": bool(on), "updated_at": datetime.now(timezone.utc).isoformat()}],
                    on_conflict="key")
    return {"auto": bool(on)}


def _vendor_names() -> dict:
    return {s["id"]: s["name"] for s in supabase.select_all("shops", {"select": "id,name", "order": "name.asc"})}


def _load(today: date) -> dict:
    """The truck-parts bills of the last LOOK_BACK_DAYS days with their lines, the in-house jobs around them, the trucks and what people
    decided. Five small reads."""
    since = (today - timedelta(days=LOOK_BACK_DAYS)).isoformat()
    bills = supabase.select_all("purchase_bills", {
        "select": "id,bill_date,bill_no,vendor_id,vendor_name,total,due_date", "purpose": "eq.truck_parts", "bill_date": f"gte.{since}",
        "order": "bill_date.desc,created_at.desc"})
    lines, links, events = [], [], []
    if bills:
        ids = ",".join(b["id"] for b in bills)
        lines = supabase.select_all("purchase_lines", {
            "select": "id,bill_id,line_number,description,product_code,quantity,unit,unit_price,line_total,unit_cost,discount_pct",
            "bill_id": f"in.({ids})", "order": "bill_id.asc,line_number.asc"})
        links = supabase.select_all("truck_part_links", {
            "select": "id,purchase_line_id,kind,vehicle_id,event_id,pieces,used_on,created_at,created_by", "order": "created_at.asc"})
        first = min(as_day(b["bill_date"]) for b in bills) - timedelta(days=BEFORE_DAYS)
        events = supabase.select_all("maintenance_events", {
            "select": "id,vehicle_id,event_date,performed_by,vendor,notes,source,bill_line_items(line_number,description,quantity)",
            "source": "eq.manual", "status": "eq.confirmed", "event_date": f"gte.{first.isoformat()}", "order": "event_date.asc,id.asc"})
    vehicles = {v["id"]: v for v in supabase.select_all("vehicles", {
        "select": "id,vehicle_number,plate_number,make,model,vehicle_class,branch,active", "order": "id.asc"})}
    by_bill = {b["id"]: b for b in bills}
    for ln in lines:
        ln["bill_date"] = by_bill[ln["bill_id"]]["bill_date"]
    line_ids = {ln["id"] for ln in lines}
    return {"bills": bills, "lines": lines, "links": [lk for lk in links if lk.get("purchase_line_id") in line_ids], "events": events,
            "vehicles": vehicles}


def _matched(today: date) -> tuple[dict, list[dict], bool]:
    data = _load(today)
    auto = auto_on()
    return data, match(data["lines"], data["events"], data["links"], data["vehicles"], today, auto), auto


def view(today: date, owner: bool) -> dict:
    """บิลซื้อของ › อะไหล่รถ: the tiles and every part, newest bill first."""
    from app import accounting
    if not has_v132():
        return {"ready": False, "needs": NEEDS_V132}
    data, parts, auto = _matched(today)
    month = accounting.period_of(today)["month"]
    names = _vendor_names() if data["bills"] else {}
    by_bill: dict = {}
    for p in parts:
        by_bill.setdefault(p["bill_id"], []).append(public_line(p, owner))
    bills = [{"id": b["id"], "bill_date": b["bill_date"], "bill_no": b.get("bill_no") or "", "total": b.get("total"), "due_date": b.get("due_date"),
              "vendor": names.get(b.get("vendor_id")) or b.get("vendor_name") or "",
              "lines": sorted(by_bill.get(b["id"], []), key=lambda x: x.get("line_number") or 0)} for b in data["bills"]]
    return {"ready": True, "auto": auto, "owner": bool(owner), "month": month, "today": today.isoformat(),
            "totals": totals(parts, today, accounting.period_bounds(month), owner), "bills": [b for b in bills if b["lines"]],
            "rules": {"after_days": AFTER_DAYS, "before_days": BEFORE_DAYS, "old_days": OLD_DAYS}}


def event_parts(event_id: str, today: date) -> dict:
    """The parts whose pieces went on one job, for the job's own page: {"parts": [...], "total": baht}. Empty before schema_v132."""
    if not has_v132():
        return {"parts": [], "total": 0}
    data, parts, _auto = _matched(today)
    bills = {b["id"]: b for b in data["bills"]}
    names = _vendor_names() if parts else {}
    rows = []
    for p in parts:
        for u in p["uses"]:
            if u.get("event_id") != event_id:
                continue
            b = bills.get(p["bill_id"]) or {}
            rows.append({"line_id": p["id"], "bill_id": p["bill_id"], "description": p.get("description") or "", "job": u["job"], "pieces": u["pieces"],
                         "cost": u["cost"], "by": u["by"], "bill_no": b.get("bill_no") or "", "bill_date": b.get("bill_date"),
                         "vendor": names.get(b.get("vendor_id")) or b.get("vendor_name") or ""})
    return {"parts": rows, "total": round(sum(r["cost"] for r in rows), 2)}


def _uuid(value, what: str) -> str:
    try:
        return str(uuid.UUID(str(value)))
    except (ValueError, TypeError, AttributeError):
        raise InvalidPart(f"{what}ไม่ถูกต้อง")


def _part(parts: list[dict], line_id: str) -> dict:
    p = next((x for x in parts if x["id"] == line_id), None)
    if not p:
        raise NotFound()
    return p


def line_choices(line_id: str, today: date, owner: bool) -> dict:
    """One line for the "เลือกคัน / เปลี่ยนคัน" box: where its pieces are now, the in-house jobs it could be for (the model's trucks
    first, nearest day first) and every truck."""
    if not has_v132():
        raise InvalidPart(NEEDS_V132)
    lid = _uuid(line_id, "บรรทัด")
    data, parts, _auto = _matched(today)
    p = _part(parts, lid)
    jobs: dict = {}
    for j in job_lines(data["events"], data["vehicles"]):
        gap = (j["day"] - p["day"]).days
        if not (-BEFORE_DAYS * 3 <= gap <= AFTER_DAYS * 3):
            continue
        row = jobs.setdefault(j["event_id"], {"event_id": j["event_id"], "vehicle_id": j["vehicle_id"], "truck": truck_tag(j["vehicle"]), "plate": plate_of(j["vehicle"]),
                                              "date": j["day"].isoformat(), "days": gap, "lines": [], "fits": fits(p["models"], j["vehicle"]),
                                              "same_kind": False, "in_window": _in_window(j["day"], p["day"])})
        row["lines"].append(j["text"])
        row["same_kind"] = row["same_kind"] or bool(p["type"] and p["type"] in j["types"])
    order = sorted(jobs.values(), key=lambda r: (not (r["fits"] and r["same_kind"]), not r["fits"], abs(r["days"]), r["date"]))
    trucks = sorted(({"id": v["id"], "label": " · ".join(x for x in (truck_tag(v), " ".join(str(v.get("plate_number") or "").split()),
                                                                     str(v.get("branch") or "")) if x), "fits": fits(p["models"], v)}
                     for v in data["vehicles"].values() if v.get("active")), key=lambda t: (not t["fits"], t["label"]))
    return {"line": public_line(p, owner), "bill_date": p["day"].isoformat(), "jobs": order[:40], "trucks": trucks, "owner": bool(owner)}


def decide(line_id: str, body: dict, who: str, today: date, owner: bool) -> dict:
    """Save what a person decided about a line. action: truck / not / shared / spare (clean_link); "auto" forgets everything decided
    about the line (the matching takes over again); "remove" takes one decision back (link_id)."""
    if not has_v132():
        raise InvalidPart(NEEDS_V132)
    lid = _uuid(line_id, "บรรทัด")
    data, parts, _auto = _matched(today)
    p = _part(parts, lid)
    action = str((body or {}).get("action") or "").strip()
    if action == "auto":
        supabase.delete("truck_part_links", {"purchase_line_id": f"eq.{lid}"})
    elif action == "remove":
        link_id = _uuid(body.get("link_id"), "รายการ")
        mine = [lk for lk in data["links"] if lk["id"] == link_id and lk["purchase_line_id"] == lid]
        if not mine:
            raise NotFound()
        if mine[0]["kind"] == "spare" and not owner:
            raise InvalidPart("เฉพาะเจ้าของเท่านั้นที่ยกเลิกการรับทราบได้")
        supabase.delete("truck_part_links", {"id": f"eq.{link_id}"})
    else:
        row = clean_link(body, p, owner=owner, vehicles=data["vehicles"], events={e["id"]: e for e in data["events"] if in_house(e)})
        if row["kind"] in ("shared", "spare"):                         # one of each is enough
            supabase.delete("truck_part_links", {"purchase_line_id": f"eq.{lid}", "kind": f"eq.{row['kind']}"})
        supabase.insert("truck_part_links", [{**row, "purchase_line_id": lid, "created_by": str(who or "")[:80]}])
    return line_choices(lid, today, owner)


def home_data(today: date) -> dict:
    """For the owner's home page: the pieces bought over OLD_DAYS days ago that no job has used ({"ready": False} before schema_v132)."""
    if not has_v132():
        return {"ready": False}
    _data, parts, _auto = _matched(today)
    old = [p for p in parts if p["old"]]
    return {"ready": True, "pieces": sum(p["waiting"] for p in old), "baht": round(sum(p["piece_cost"] * p["waiting"] for p in old), 2),
            "oldest": min((p["day"].isoformat() for p in old), default=None), "lines": len(old)}
