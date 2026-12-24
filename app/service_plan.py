"""
The vehicle maintenance program (แผนซ่อมบำรุงรถ): which service items each truck needs, how often, and when each
truck's next one is due -- shown per truck as an Isuzu-style chart (what the latest event did, what is overdue or
unknown, what comes in the next rounds).

Every item is "whichever comes first": a distance (km) OR a time (months). The km per item depend on the rule set
(รถเล็ก / รถใหญ่: the dealership rules, checked against the Isuzu, Toyota and Hino service guides). The months come
from the truck's GROUP (service_groups): how many months one base step of km is worth for that truck -- e.g. group S2
is "2 months per 10,000 km", so a 40,000 km item is due every 8 months. The owner sets each truck's group from how it
is used (route, factory, CP ...); it can be changed per truck and the months per group can be changed too.

How far a truck has really driven is only used when it is known (odometer readings, mileage on bills, GPS distance
entered for a period); then "km since the last service" can bring a due date forward. Without it the months decide.

When an item was last done comes from what people record (service_records) and from the confirmed repair bills -- a
line such as "กรองเครื่อง" on a bill dated 2026-10-22 counts as that truck's engine filter done that day
(classify_line). Everything that decides something is a pure function (unit-tested); the database calls are thin.
Until schema_v10.sql / schema_v11.sql have been run, reads come back empty and writes say what is missing.
"""
import calendar
import logging
import math
import re
import time
import uuid
from datetime import date, datetime, timedelta, timezone
from typing import Optional

from app import events, fleet, logsource, mgr, supabase
from app.linetext import strip_type_word

logger = logging.getLogger("service_plan")

SMALL, BIG = "รถเล็ก", "รถใหญ่"
RULE_SETS = [SMALL, BIG]
NEEDS_V10 = "ต้องรัน schema_v10.sql และ schema_v11.sql ใน Supabase ก่อน จึงจะใช้แผนซ่อมบำรุงได้"
NEEDS_V13 = "ต้องรัน schema_v13.sql ใน Supabase ก่อน จึงจะเลื่อนเตือนได้"
SOON_DAYS = 10                       # "due soon" = due within this many days (changeable in the settings)
FRESH_READING_DAYS = 30              # an odometer reading this recent is current: never ask for another (drivers read monthly)
DEFAULT_REMIND_ITEMS = None   # which items are reminded about: None = every item (changeable in the settings)
OVERDUE_REPEAT_DAYS = 3              # an overdue item is reminded about again every this many days
MAX_SNOOZE_DAYS = 90
MAX_AS_OF_DAYS = 400                 # how far ahead the "look ahead" slider may go
GPS_WINDOW_DAYS = 120                # GPS periods older than this no longer describe how the truck is used now
ODOMETER_WINDOW_DAYS = 400          # the km per day is measured over about the last year of odometer figures (bills and readings)
MAX_KM_PER_DAY = 1000
MIN_ODOMETER_SPAN = 30               # days between two odometer readings before they beat the GPS figure
# MEASURED KM (owner, 7 Dec 2026: "yes"): a truck whose GPS box reports every night gets its km since the last dashboard reading from
# the box -- the nightly rows app/cartrack.py writes (notes GPS_NIGHTLY_NOTE) -- instead of km per day x days. Every night since the
# reading covered = "measured" (basis "gps"): it can turn red like a real reading and the 17th round does not need that truck; a
# night missing is filled with the km per day and stays an estimate. The box counts its own km, not the dashboard's, so a real
# reading is still asked for after GPS_READING_DAYS.
GPS_NIGHTLY_NOTE = "Cartrack อัตโนมัติ"   # = app/cartrack.KM_NOTE
GPS_NIGHTLY_NOTES = (GPS_NIGHTLY_NOTE, "Universe อัตโนมัติ")   # + app/universe.KM_NOTE: the trucks with Universe's box (22 Dec 2026)
GPS_TRUST_NIGHTS = 14                # this many nightly rows in the last GPS_RATE_DAYS: the km per day is the GPS one
GPS_RATE_DAYS = 30
GPS_READING_DAYS = 180               # measured km only this long after a real dashboard reading
MAX_KM = 3_000_000
DAYS_PER_MONTH = 30.4375
SAME_EVENT_DAYS = 3                  # items done within this many days of the latest one count as part of that event (at least; see build_chart)

THAI_TZ = timezone(timedelta(hours=7))

# KM FIRST (owner, 5 Nov 2026): an item is due when the truck reaches its km. Time is only
#   * a hard limit for what ages sitting still: "6 months per 10,000 km" for the small trucks (S6), "6 months per 20,000 km"
#     for the big ones (B6) -- engine oil 6 months, the 40,000 km items 24 months ... (CAP_STEP_KM below)
#   * a reminder to READ THE ODOMETER when the truck's group time has passed (S2 / S3 ...): state "check", yellow -- not a reason to
#     send it to a shop. An estimate (last reading + km per day) that passes the km is also only "check"; red needs a real reading.
# A truck whose odometer is broken (vehicles.odometer_broken) goes by its group's months as before.
CAP_STEP_KM = {"รถเล็ก": 10_000, "รถใหญ่": 20_000}
CAP_MONTHS_PER_STEP = 6
ANOMALY_FACTOR = 1.8                 # a new reading that ran this many times the usual km per day (and ANOMALY_MIN_KM more) is suspicious
ANOMALY_MIN_KM = 1_500


def today_th() -> date:
    return datetime.now(THAI_TZ).date()


class InvalidPlan(ValueError):
    """User-fixable problem; str() is a Thai message safe to show."""


class NotFound(Exception):
    pass


class NeedsSchema(InvalidPlan):
    """A schema file has not been run yet; str() says which."""


# ----------------------------------------------------------------- the plan
# key -> (label, group). The order here is the order everywhere.
ITEMS = {
    "engine_oil": ("น้ำมันเครื่อง", "เครื่องยนต์"),
    "engine_filter": ("กรองน้ำมันเครื่อง", "เครื่องยนต์"),
    "fuel_filter": ("กรองโซล่า / กรองดักน้ำ", "เครื่องยนต์"),
    "air_filter": ("กรองอากาศ", "เครื่องยนต์"),
    "coolant": ("น้ำยาหล่อเย็น", "เครื่องยนต์"),
    "valve_adjust": ("ปรับตั้งวาล์ว", "เครื่องยนต์"),
    "injector_washers": ("แหวนรองหัวฉีด", "เครื่องยนต์"),
    "intake_manifold": ("ล้างท่อร่วมไอดี", "เครื่องยนต์"),
    "engine_flush": ("ฟลัชชิ่งน้ำมันเครื่อง", "เครื่องยนต์"),
    "gearbox_oil": ("น้ำมันเกียร์", "ช่วงล่าง / ส่งกำลัง"),
    "diff_oil": ("น้ำมันเฟืองท้าย", "ช่วงล่าง / ส่งกำลัง"),
    "brake_clutch_fluid": ("น้ำมันเบรก / คลัตช์", "ช่วงล่าง / ส่งกำลัง"),     # the small trucks: one job
    "brake_fluid": ("น้ำมันเบรก", "ช่วงล่าง / ส่งกำลัง"),                     # the big trucks: two jobs of their own (owner, 11 Dec 2026)
    "clutch_fluid": ("น้ำมันคลัตช์", "ช่วงล่าง / ส่งกำลัง"),
    "air_dryer": ("แอร์ดรายเยอร์", "ช่วงล่าง / ส่งกำลัง"),                   # the air-brake trucks: the dryer of the brake air (owner, 24 Dec 2026)
    "power_steering": ("น้ำมันพาวเวอร์", "ช่วงล่าง / ส่งกำลัง"),
    "wheel_grease": ("อัดจารบีทุกจุด", "ช่วงล่าง / ส่งกำลัง"),
    "wheel_hub_grease": ("เปลี่ยนจารบีล้อ", "ช่วงล่าง / ส่งกำลัง"),       # big trucks: the hubs opened and the bearings' grease changed (owner, 24 Nov 2026)
    "chassis_check": ("เช็คช่วงล่าง", "ช่วงล่าง / ส่งกำลัง"),
}

# An item that became several: the big trucks' brake / clutch fluid (owner, 11 Dec 2026).
SPLIT_ITEMS = {"brake_clutch_fluid": ("brake_fluid", "clutch_fluid")}
ONE_FLUID = {k: old for old, new in SPLIT_ITEMS.items() for k in new}      # counted as one fluid where bill_fluids counts fluids

# Where a rule set calls an item something else. The small trucks (D-Max / Revo) have nowhere to grease "every point": the only grease job is the wheel
# bearings (the mechanic cleans and re-greases them whenever he checks them or changes the wheel seals / bearings), so for them it is "ตรวจเช็คลูกปืนล้อ".
LABEL_FOR = {(SMALL, "wheel_grease"): "ตรวจเช็คลูกปืนล้อ"}

# The category each item gets when it is recorded as a repair (the names of the categories table).
ITEM_CATEGORY = {key: "ไส้กรองและของเหลว" for key in ITEMS}
ITEM_CATEGORY.update(valve_adjust="เครื่องยนต์", injector_washers="เครื่องยนต์", intake_manifold="เครื่องยนต์",
                     chassis_check="ช่วงล่าง", air_dryer="เบรก")

# rule set -> key -> km. The dealership's rules as the owner settled them (see Maintenance_Plan.xlsx):
# small = D-Max / Revo, big = NLR / NMR / NPR, 6- and 10-wheelers. A missing key means no such service for that rule set.
DEFAULT_KM = {
    SMALL: {
        "engine_oil": 10_000,
        "engine_filter": 10_000,           # dealership 20,000; changed with every oil change by choice
        "fuel_filter": 40_000,             # official 50,000; 40,000 groups it with the other 40,000 items
        "air_filter": 40_000,
        "coolant": 40_000,
        "gearbox_oil": 40_000,
        "diff_oil": 40_000,
        "brake_clutch_fluid": 40_000,
        "power_steering": 40_000,
        "wheel_grease": 30_000,
        "valve_adjust": 100_000,           # only the mechanical-valve engines (Isuzu 2.5, see ONLY_FOR), done with the injector washers
        "injector_washers": 100_000,
        "intake_manifold": 100_000,        # cleaned with the injector washers
        "engine_flush": 60_000,            # about once a year in S2
        "chassis_check": 10_000,           # at every oil change
    },
    BIG: {
        "engine_oil": 20_000,
        "engine_filter": 20_000,
        "fuel_filter": 20_000,             # with the water trap
        "air_filter": 80_000,
        "coolant": 40_000,
        "valve_adjust": 80_000,            # the valve-cover gasket + injector seals go with it (owner, 13 Nov 2026: no item of their own)
        "gearbox_oil": 40_000,
        "diff_oil": 40_000,
        "brake_fluid": 40_000,             # brake and clutch are two jobs on the 6- and 10-wheelers (owner, 11 Dec 2026: "เบรก คลัทช์ as different objects")
        "clutch_fluid": 40_000,
        "brake_clutch_fluid": 40_000,      # ... but one on the NLR: the same bottle, one line on the dealer's bills (owner, 11 Dec 2026)
        "air_dryer": 100_000,              # only the full-air brake trucks (#5 แก่งคอย, see ONLY_FOR) (owner, 24 Dec 2026: "every 100,000km แอร์ดรายเยอร์")
        "power_steering": 40_000,
        "wheel_grease": 20_000,            # with every oil change
        "wheel_hub_grease": 60_000,        # every third oil change (owner, 24 Nov 2026) -- on top of the greasing of every point
        "engine_flush": 60_000,            # about once a year in B4
        "chassis_check": 20_000,           # at every oil change
    },
}


def _isuzu_25(vehicle: Optional[dict]) -> bool:
    """The 2.5 litre Isuzu D-Max: its valves are adjusted by hand. The 1.9 and the Revo have hydraulic ones (nothing to adjust)."""
    text = f"{(vehicle or {}).get('make') or ''} {(vehicle or {}).get('model') or ''}".lower()
    return "isuzu" in text and "2.5" in text


def _has_brake_fluid(vehicle: Optional[dict]) -> bool:
    """A full-air brake truck has no brake fluid: the Isuzu FVM (#5 แก่งคอย, owner, 11 Dec 2026: "theres no brake fluid its an air only system").
    Its clutch is still hydraulic, so it keeps น้ำมันคลัตช์. Another such truck: write "เบรกลม" in its model."""
    text = f"{(vehicle or {}).get('make') or ''} {(vehicle or {}).get('model') or ''}".lower()
    return not ("fvm" in text or "เบรกลม" in text or "เบรคลม" in text)


def _is_nlr(vehicle: Optional[dict]) -> bool:
    """The Isuzu NLR: its brake and clutch fluid are one job (the same bottle; the dealer writes "เปลี่ยนน้ำมันเบรกและน้ำมันคลัตช์" on one line)."""
    return "nlr" in f"{(vehicle or {}).get('make') or ''} {(vehicle or {}).get('model') or ''}".lower()


# Items that only SOME trucks of a rule set need: (rule set, item key) -> (what it is for, test on the truck's make/model). A truck
# that fails the test does not get the item at all (no row in its plan, no reminder). The test reads the truck's make and model in the
# roster, so a new 2.5 needs its model written like "D-Max 2.5".
ONLY_FOR = {(SMALL, "valve_adjust"): ("Isuzu 2.5 เท่านั้น", _isuzu_25),
            (BIG, "brake_fluid"): ("รถ 6 / 10 ล้อ (NLR ใช้รายการรวม · รถเบรกลมล้วน FVM ไม่มี)", lambda v: not _is_nlr(v) and _has_brake_fluid(v)),
            (BIG, "clutch_fluid"): ("รถ 6 / 10 ล้อ (NLR ใช้รายการรวม)", lambda v: not _is_nlr(v)),
            (BIG, "brake_clutch_fluid"): ("NLR เท่านั้น", _is_nlr),
            (BIG, "air_dryer"): ("รถเบรกลมล้วน (FVM) เท่านั้น", lambda v: not _has_brake_fluid(v))}

# The groups: how many months one base step of km is worth. months_per_step None -> worked out from km_per_day.
DEFAULT_GROUPS = [
    {"code": "S2", "label": "รถเล็ก - รถสาย", "rule_set": SMALL, "step_km": 10_000, "months_per_step": 2, "km_per_day": None, "sort_order": 1},
    {"code": "S3", "label": "รถเล็ก - รถหน้าโรง", "rule_set": SMALL, "step_km": 10_000, "months_per_step": 3, "km_per_day": None, "sort_order": 2},
    {"code": "S6", "label": "รถเล็ก - นานสุดตามคู่มือ", "rule_set": SMALL, "step_km": 10_000, "months_per_step": 6, "km_per_day": None, "sort_order": 3},
    {"code": "B4", "label": "ใช้กฎรถใหญ่ - NLR", "rule_set": BIG, "step_km": 20_000, "months_per_step": 4, "km_per_day": None, "sort_order": 4},
    {"code": "B5", "label": "รถใหญ่ - รถสาย", "rule_set": BIG, "step_km": 20_000, "months_per_step": 5, "km_per_day": None, "sort_order": 5},
    {"code": "B6", "label": "รถใหญ่ - หน้าโรง / CP", "rule_set": BIG, "step_km": 20_000, "months_per_step": 6, "km_per_day": None, "sort_order": 6},
    {"code": "KK1", "label": "แก่งคอย เบอร์ 1 (บ้านนา) - ตามกม./วันของคันเอง", "rule_set": BIG, "step_km": 20_000, "months_per_step": None, "km_per_day": 242.3, "sort_order": 7},
]
GROUP_CODES = [g["code"] for g in DEFAULT_GROUPS]

# how many rounds (of one base step each) the chart looks ahead
CHART_ROUNDS = {SMALL: 10, BIG: 8}


def item_label(key: str, rule_set: Optional[str] = None) -> str:
    if (rule_set, key) in LABEL_FOR:
        return LABEL_FOR[(rule_set, key)]
    return ITEMS[key][0] if key in ITEMS else key


def group_months(group: dict) -> Optional[float]:
    """Months one base step of km is worth for this group."""
    if group.get("months_per_step"):
        return float(group["months_per_step"])
    if group.get("km_per_day"):
        return round(group["step_km"] / (float(group["km_per_day"]) * 30.4), 1)
    return None


def group_km_per_day(group: dict) -> Optional[float]:
    """The driving the group's months assume (km per day)."""
    months = group_months(group)
    return round(group["step_km"] / (months * 30.4), 1) if months else None


def merge_groups(rows: Optional[list[dict]]) -> dict:
    """code -> group. Saved rows win; a default that has no saved row is still available."""
    out = {g["code"]: dict(g) for g in DEFAULT_GROUPS}
    for r in rows or []:
        out[r["code"]] = {**out.get(r["code"], {}), **r}
    return out


def item_months(km: Optional[int], group: dict) -> Optional[float]:
    """How many months an item of `km` is worth in this group. Same arithmetic everywhere, so chart rounds line up."""
    months = group_months(group)
    if not km or not months:
        return None
    return (km / group["step_km"]) * months


def effective_plan(group: Optional[dict], overrides: Optional[list[dict]] = None, vehicle: Optional[dict] = None) -> list[dict]:
    """The items one truck needs: its rule set's km (with any saved change) and the months its group makes of them.
    `vehicle` (its make / model) decides the items that are only for some trucks (ONLY_FOR); without it they are left out."""
    if not group:
        return []
    base = DEFAULT_KM.get(group["rule_set"])
    if not base:
        return []
    saved = {o["item_key"]: o for o in (overrides or []) if o.get("vehicle_class") == group["rule_set"] and o.get("interval_km")}
    out = []
    for key, (label, grp) in ITEMS.items():
        if key not in base:
            continue
        only = ONLY_FOR.get((group["rule_set"], key))
        if only and not only[1](vehicle):
            continue
        km = saved[key]["interval_km"] if key in saved else base[key]
        months = item_months(km, group)
        cap = round(km / CAP_STEP_KM[group["rule_set"]] * CAP_MONTHS_PER_STEP, 1) if group["rule_set"] in CAP_STEP_KM else None
        out.append({"key": key, "label": LABEL_FOR.get((group["rule_set"], key), label), "group": grp, "default_km": base[key], "interval_km": km,
                    "interval_months": months, "cap_months": cap, "customised": key in saved})
    return out


def rule_set_items(rule_set: str, overrides: Optional[list[dict]] = None) -> list[dict]:
    """For the settings page: one rule set's items with default and saved km."""
    base = DEFAULT_KM.get(rule_set, {})
    saved = {o["item_key"]: o for o in (overrides or []) if o.get("vehicle_class") == rule_set and o.get("interval_km")}
    return [{"key": key, "label": LABEL_FOR.get((rule_set, key), label), "default_km": base[key], "interval_km": saved[key]["interval_km"] if key in saved else base[key],
             "customised": key in saved, "only_for": (ONLY_FOR.get((rule_set, key)) or (None,))[0]} for key, (label, _g) in ITEMS.items() if key in base]


# ------------------------------------------------- reading bills for history
# Matched at the START of a bill line (after an optional "ถ่าย/เปลี่ยน/เปลี่ยนถ่าย/อัด/ไส้" prefix) so that "สกรูแรงดันน้ำมันเครื่อง",
# "เข็มขัดรัดท่อยางน้ำมันพาวเวอร์" or "เหล็กยึดท่อกรองอากาศ" -- parts, not the service -- are left alone. "เปลี่ยนถ่ายน้ำมันเกียร์" (both words) is
# read too (review, 29 Nov 2026).
_PREFIX = r"^\s*(?:ค่า\s*)?(?:เปลี่ยน\s*ถ่าย|ถ่าย|เปลี่ยน|ล้าง|อัด|ไส้)?\s*"
_LINE_RULES = [
    ("engine_filter", r"กรอง(?:น้ำมัน)?เครื่อง"),
    ("fuel_filter", r"กรอง(?:โซล่า|โซลา|ดีเซล|ดักน้ำ|น้ำมันเชื้อเพลิง|เชื้อเพลิง|น้ำมันโซล่า)"),
    ("air_filter", r"กรองอากาศ"),
    ("engine_oil", r"น้ำมันเครื่อง"),
    ("gearbox_oil", r"น้ำมันเกียร์"),
    ("diff_oil", r"(?:น้ำมัน)?เฟืองท้าย"),
    ("brake_clutch_fluid", r"น้ำมัน\s*(?:เบรก|เบรค|คลัช|คลัทช์|คลัตช์|คลัชท์|ครัช|ครัทช์|คลัส)"),   # the big trucks: split by _split_brake_clutch
    ("power_steering", r"น้ำมัน(?:พวงมาลัย\s*)?(?:พาวเวอร์|เพาเวอร์|พาวเวอ|เพาเวอ)"),    # also the dealer's "เปลี่ยนน้ำมันพวงมาลัยเพาเวอร์"
    ("coolant", r"น้ำยา(?:หล่อเย็น|หม้อน้ำ)"),
    ("wheel_grease", r"จา(?:ร|ระ)บี\s*(?:ลูกปืน)?ล้อ"),
    ("valve_adjust", r"(?:ปรับ)?ตั้งวาล์ว|ปรับวาล์ว|(?:เช็[คก]|ตรวจ(?:เช็[คก]|สอบ)?)\s*(?:ระยะ(?:ห่าง)?\s*)?วาล์ว"
                     r"(?!\s*(?:น้ำ|โซ|ดีเซล|ลม|เบร|หม้อ|อีจี|egr|EGR|แอร์|PCV|pcv|ทางเดียว|กันกลับ|ระบาย|ไฟ|ยาง))"),
]
_COMPILED = [(key, re.compile(_PREFIX + pat)) for key, pat in _LINE_RULES]
# "อัดจารบี" on its own (no "ล้อ"): the mechanic greases everything in one go, so it counts as the wheel-bearing grease.
# Only with อัด -- a bare "จารบี 1 กระป๋อง" is a part, not the service.
_COMPILED.append(("wheel_grease", re.compile(r"^\s*(?:ค่า)?อัด\s*จา(?:ร|ระ)บี")))
# The intake manifold: a line that is the manifold itself ("ท่อร่วมไอดี", also "เปลี่ยน / ล้าง / ทำความสะอาด ท่อร่วมไอดี") counts -- a new one
# is as clean as it gets. "ท่อไอดี" alone is a different part (the intake hose): only when it says ล้าง / ทำความสะอาด. A gasket line starts with
# "ประเก็น" so it is not the manifold.
_COMPILED.append(("intake_manifold", re.compile(r"^\s*(?:ค่า)?(?:\s*(?:ถอด|เปลี่ยน|ล้าง|ทำความสะอาด))*\s*ท่อร่วมไอดี")))
_COMPILED.append(("intake_manifold", re.compile(r"^\s*(?:ค่า)?(?:\s*ถอด)?(?:\s*(?:ล้าง|ทำความสะอาด))+\s*ท่อไอดี")))
# These are found ANYWHERE in the line (the owner's own words): a flush; any suspension work (leaf springs, king pins, arms, shocks) counts
# as the chassis having been looked at.
_ANYWHERE = [
    ("engine_flush", re.compile(r"ฟลั[ชซ](?:ชิ่ง|ชิง|ซิ่ง)?|fl?ushing|flush|ล้างภายในเครื่อง|ล้างระบบหล่อลื่น", re.I)),
    # the injector washers, however a shop writes them: แหวนรองหัวฉีด, แหวนปลายหัวฉีด (ช่างเก่ง), (ปะเก็น)แหวนทองแดงรองหัวฉีด, แหวนรองหน้าหัวฉีด, ซีลแหวนหัวฉีด --
    # also inside the dealer's note ("เปลี่ยน หรือ ถอด-ใส่หัวฉีด... ; 4J** **เปลี่ยนแหวนรองหัวฉีดทั้งหมด**"). "หัวฉีด" must be in it: a bare "แหวนรอง" is any washer
    # (the drain plug's แหวนรองน๊อตถ่าย, the shock's แหวนรองโช้คอัพ).
    ("injector_washers", re.compile(r"แหวน\S{0,12}หัวฉีด|(?:ปะ|ประ)เก็นหัวฉีด")),
    # Isuzu's free "ตรวจเช็ก 8 ระบบสำคัญ" (engine, drive line, steering, electrics, SUSPENSION, brakes, A/C, safety) includes the suspension: wheel-bearing play, ball joints,
    # bushes, shock absorbers, leaf springs, wheel nuts -- so that line counts as the chassis having been looked at.
    ("chassis_check", re.compile(r"แหนบ|สลักคอม้า|ปีกนก|โช้ค|(?:เช็ค|เช็ก|ตรวจสอบ|ตรวจเช็ค|ตรวจเช็ก|ตรวจ)\s*(?:สภาพ\s*)?ช่วงล่าง|ตรวจเช็[คก]\s*(?:รถ)?\s*(?:ฟรี)?\s*[8๘]\s*ระบบ")),
]
_TOP_UP = re.compile(r"เติม")
# The coolant CHANGE written as work: "เปลี่ยนน้ำหล่อเย็นเครื่องยนต์", "เปลี่ยนถ่ายน้ำหม้อน้ำ/เติมน้ำยา" (it says เติม but it is the change: checked before the top-up rule).
# "ปลั๊กถ่ายน้ำหม้อน้ำ" (the drain plug, a part) and "เปลี่ยนหม้อน้ำ" (the radiator) start with something else and are left alone.
_COOLANT_CHANGE = re.compile(r"^\s*(?:ค่า)?\s*(?:เปลี่ยน\s*ถ่าย|เปลี่ยน|ถ่าย)\s*น้ำ(?:หล่อเย็น|หม้อน้ำ)")
# Only for the small trucks (D-Max / Revo): changing the wheel seals / bearings or greasing them IS the wheel-bearing job (the bearings are cleaned and re-greased with it):
# "เปลี่ยนซีลล้อ", "ลูกปืนล้อ" (a part), "ซีลลูกปืนล้อ", the dealer's "เปลี่ยนซีลลูกปืน และ/หรือ จาระบีลูกปืนล้อหน้า". A line that only CHECKS the bearings ("ตรวจเช็คลูกปืนล้อ" with no
# seal, grease or replacement in it) does not count.
_SMALL_ONLY = [("wheel_grease", re.compile(r"(?:ซีล|ลูกปืน)\s*(?:ลูกปืน\s*)?ล้อ"))]
# The air dryer of an air-brake truck, however it is written: the owner's "แอร์ดรายเยอร์", the dealer's part "ชุดซ่อมแอร์ดรายเออร์ (ชุดใหญ่)" and its
# labour line "เปลี่ยน หรือ ถอด-ติดตั้งกรองดักความชื้น" (Isuzu, #5, 22 Dec 2026). Never on a small truck (no brake air there), and the air word comes
# first: "ดรายเออร์แอร์" is the air conditioner's drier, a different part.
_NOT_SMALL = [("air_dryer", re.compile(r"แอร์\s*ดราย\s*(?:เออ|เยอ|เอ้อ)|ดราย\s*(?:เออ|เยอ)ร์?\s*ลม|กรองดักความชื้น|air\s*dr[yi]er", re.I))]
_CHECK_ONLY = re.compile(r"^\s*(?:ตรวจ|เช็ค|เช็ก)")
_REAL_WORK = re.compile(r"เปลี่ยน|ซีล|จา(?:ร|ระ)บี")
# A big truck's WHEEL grease ("เปลี่ยนจารบีล้อ", "จาระบีลูกปืนล้อ", "ล้างจารบีล้อ") is its own item, every 60,000; "อัดจารบี(ล้อ)" -- pumped in at
# the nipples -- stays the greasing of every point. A small truck (or no truck) keeps reading both as its one wheel-grease item.
_HUB_GREASE = re.compile(r"จา(?:ร|ระ)บี\s*(?:ลูกปืน)?\s*ล้อ")
_INJECT = re.compile(r"^\s*(?:ค่า)?\s*อัด")


def _big_wheel(key: str, text: str, rule_set: Optional[str]) -> str:
    if key != "wheel_grease" or _INJECT.match(text):
        return key
    if (rule_set == BIG and _HUB_GREASE.search(text)) or (rule_set != SMALL and text == ITEMS["wheel_hub_grease"][0]):   # the item's own name (a job recorded here)
        return "wheel_hub_grease"
    return key


def classify_line(description: Optional[str], rule_set: Optional[str] = None) -> Optional[str]:
    """Which service item a bill line is, or None. A top-up ("น้ำมันเครื่อง (เติม)") is not a service. `rule_set` (the truck's) adds the
    lines that only count for that kind of truck (_SMALL_ONLY)."""
    text = re.sub(r"\s+", " ", strip_type_word(description)[0]).strip()                 # "อะไหล่ ไส้กรองอากาศ" is the air filter
    if text and _COOLANT_CHANGE.match(text):
        return "coolant"
    if not text or _TOP_UP.search(text):
        return None
    for key, pattern in _COMPILED:
        if pattern.match(text):
            return _big_wheel(key, text, rule_set)
    for key, pattern in _ANYWHERE:
        if pattern.search(text):
            return key
    if rule_set != SMALL:
        for key, pattern in _NOT_SMALL:
            if pattern.search(text):
                return key
    if rule_set == SMALL and not (_CHECK_ONLY.match(text) and not _REAL_WORK.search(text)):
        for key, pattern in _SMALL_ONLY:
            if pattern.search(text):
                return key
    return None


# One bill line can be several jobs: "เปลี่ยนน้ำมันเครื่อง, กรองเครื่อง (พร้อม Fushing Oil)", "น้ำมันเครื่อง+กรองเครื่อง" (owner, 12 Nov 2026).
# The line is cut at "," "+" and "และ" (not "และ/หรือ") and each piece read on its own; the "anywhere" words (a flush ...) are looked for in the whole line.
_SPLIT = re.compile(r"\s*(?:,|\+|และ(?!\s*/))\s*")
# A bare filter next to the oil or the flush is the engine oil filter: "น้ำมันเครื่อง+ไส้กรอง", "ฟลัชชิ่งออยล์ +กรอง" (อู่ช่างเก่ง; owner, 13 Nov 2026).
# On its own ("ไส้กรอง 1 ลูก") it says nothing about which filter, so it stays unread.
_BARE_FILTER = re.compile(r"^\s*(?:ค่า)?\s*(?:เปลี่ยน\s*)?(?:ไส้\s*)?กรอง\s*$")


_BRAKE_W = r"(?:เบรก|เบรค)"
_CLUTCH_W = r"(?:คลัช|คลัทช์|คลัตช์|คลัชท์|ครัช|ครัทช์|คลัส)"
_JOIN = r"\s*(?:[/+,&\-]|และ)?\s*(?:น้ำมัน\s*)?"
_BRAKE_FLUID = re.compile(rf"น้ำมัน\s*{_BRAKE_W}|{_CLUTCH_W}{_JOIN}{_BRAKE_W}")
_CLUTCH_FLUID = re.compile(rf"น้ำมัน\s*{_CLUTCH_W}|{_BRAKE_W}{_JOIN}{_CLUTCH_W}")


def _split_brake_clutch(text: str) -> list[str]:
    """A big truck's brake / clutch fluid line -> which of the two it is: "น้ำมันเบรค" brake, "เปลี่ยนถ่ายน้ำมันคลัตช์" clutch, "น้ำมันเบรค+ครัช",
    "เปลี่ยนน้ำมันเบรกและน้ำมันคลัตช์", "น้ำมันเบรก / คลัตช์" (the old one job, recorded here) both. A clutch word that is a part
    ("แม่ปั๊มคลัทช์") is not the clutch fluid."""
    out = (["brake_fluid"] if _BRAKE_FLUID.search(text) else []) + (["clutch_fluid"] if _CLUTCH_FLUID.search(text) else [])
    return out or ["brake_fluid"]


def classify_items(description: Optional[str], rule_set: Optional[str] = None) -> list[str]:
    """Every service item a bill line is (usually one, sometimes several), in plan order. On a big truck the brake / clutch fluid is
    two items (brake_fluid, clutch_fluid); elsewhere one (brake_clutch_fluid)."""
    text = re.sub(r"\s+", " ", strip_type_word(description)[0]).strip()
    found = []
    first = classify_line(description, rule_set)
    if first:
        found.append(first)
    if text and (_COOLANT_CHANGE.match(text) or not _TOP_UP.search(text)):
        parts = [p for p in _SPLIT.split(text) if p]
        if len(parts) > 1:
            found += [k for k in (classify_line(p, rule_set) for p in parts) if k]
        found += [key for key, pattern in _ANYWHERE if pattern.search(text)]
        if len(parts) > 1 and any(_BARE_FILTER.match(p) for p in parts) and ({"engine_oil", "engine_flush"} & set(found)):
            found.append("engine_filter")
    if rule_set == BIG and "brake_clutch_fluid" in found:
        found = [k for k in found if k != "brake_clutch_fluid"] + _split_brake_clutch(text)
    return [k for k in ITEMS if k in found]


# ------------------------------------------- a fluid: topped up or changed (owner, 29 Nov 2026)
# "how can we know if its a เติม or completely new ... maybe a tick? like เติม/เปลี่ยนใหม่ if its done with an oil change, automatically assume
# เปลี่ยนใหม่ but if its like a small fix like this its a เติม". Every bill line that is one of these items gets เติม / เปลี่ยนใหม่: the owner's own
# choice (bill_line_items.fluid_action, schema_v105.sql) or, while he has not chosen, the guess below (bill_fluids). Only เปลี่ยนใหม่ counts as the
# item done in the plan; a เติม shows in the truck's history as เติม (2+ in 90 days: a leak?) and never resets anything.
FLUID_KEYS = ("engine_oil", "gearbox_oil", "diff_oil", "brake_clutch_fluid", "brake_fluid", "clutch_fluid", "power_steering", "coolant")
FLUID_ACTIONS = ("topup", "change")
FLUID_ACTION_TEXT = {"topup": "เติม", "change": "เปลี่ยนใหม่"}
TOPUP_MAX_LITRES = 4                 # engine oil under this many litres, with no engine-oil filter on the bill, is a top-up (an oil change is 6-9 litres)
FLUID_JOB_COUNT = 3                  # a bill that has this many different oils / fluids (engine oil not counted) is the round's fluid job, not a fix:
                                     # the 40,000 km items are often done on a visit of their own (live bills, Jun-Nov 2026: 5 fluids, 10-20 litres)
LEAK_DAYS = 90                       # top-ups of one item within this many days ...
LEAK_COUNT = 2                       # ... this many or more: amber (a leak?)
FULL_FILL_LITRES = {"gearbox_oil": 2.5, "diff_oil": 2.5, "coolant": 6}
                                     # a quantity this big of one of these is a full system (drained and filled), not a top-up (review, 29 Nov 2026:
                                     # a gearbox rebuild with "น้ำมันเกียร์ 4 ลิตร", a new radiator with 10 litres of coolant). The dealer's diff change is
                                     # 2.5-3.5 litres; one 5-litre jug of coolant is still a top-up. Brake and power-steering fluid have none: their cans are small.
BULK_LITRES = 18                     # a pack size this big in the text ("209L" drum, "20L" pail) is where it is drawn from: the quantity is the litres
FLUID_RULE = ("เดาอัตโนมัติ (ถ้ายังไม่ได้เลือกเอง): บรรทัดเขียนว่า “เติม” = เติม · เขียนว่า “เปลี่ยน” หรือ “ถ่าย” = เปลี่ยนใหม่ "
              "(บรรทัดอื่นของน้ำมัน/น้ำยาตัวเดียวกันในบิลนั้นด้วย) · น้ำมันเครื่อง = เปลี่ยนใหม่ "
              f"เว้นแต่ไม่มีกรองน้ำมันเครื่องหรือฟลัชชิ่งในบิล และจำนวนไม่ถึง {TOPUP_MAX_LITRES} ลิตร (= เติม) · น้ำมัน/น้ำยาอื่น = เปลี่ยนใหม่เมื่อบิลเดียวกันมีถ่ายน้ำมันเครื่อง "
              f"หรือมีน้ำมัน/น้ำยาอื่นตั้งแต่ {FLUID_JOB_COUNT} อย่าง (งานตามระยะ) หรือจำนวนเต็มระบบ (น้ำมันเกียร์ / เฟืองท้ายตั้งแต่ "
              f"{FULL_FILL_LITRES['gearbox_oil']:g} ลิตร, น้ำยาหล่อเย็นตั้งแต่ {FULL_FILL_LITRES['coolant']:g} ลิตร) ไม่อย่างนั้น = เติม · "
              "บันทึกที่กรอกเอง = เปลี่ยนใหม่ · เฉพาะ “เปลี่ยนใหม่” ที่นับรอบในแผนซ่อมบำรุง")
_CHANGE_WORD = re.compile(r"เปลี่ยน|ถ่าย")
_LITRE_UNIT = re.compile(r"^\s*(?:ลิตร|ลิ|l|lt|ltr)\s*\.?\s*$", re.I)
_BOTTLE_UNIT = re.compile(r"^\s*(?:ขวด|กระป๋อง|กป|ก\s*\.\s*ป)\s*\.?\s*$")          # a bottle / can of oil is a litre
_LITRES_IN_TEXT = re.compile(r"(\d+(?:\.\d+)?)\s*(?:ลิตร|ลิ\.|L(?![a-zA-Z]))")


def fluid_keys(description: Optional[str], rule_set: Optional[str] = None) -> list[str]:
    """The fluid items a bill line is, whether it is a top-up or not ("น้ำมันเครื่อง (เติม)" is still the engine oil)."""
    text = re.sub(r"\s+", " ", strip_type_word(description)[0]).strip()
    if not text:
        return []
    if not _COOLANT_CHANGE.match(text):
        text = re.sub(r"\s+", " ", _TOP_UP.sub(" ", text)).strip()
    return [k for k in classify_items(text, rule_set) if k in FLUID_KEYS]


def _number(value) -> Optional[float]:
    try:
        n = float(value)
    except (TypeError, ValueError):
        return None
    return n if math.isfinite(n) and n > 0 else None


def line_litres(line: dict) -> Optional[float]:
    """How many litres a line is, when it says: a bottle size in the text ("6L", "5 ลิตร") times the quantity, else a quantity in litres /
    bottles / cans. A drum or pail in the text (BULK_LITRES or more: "209L", "(205L)", "20L") is where the oil was drawn from, so the quantity
    is the litres ("น้ำมันเฟืองท้าย 85W-140 GL5 209L" x 2.5 = 2.5 litres; review, 29 Nov 2026). None = not known (a gallon, a set, no quantity)."""
    q = _number(line.get("quantity"))
    m = _LITRES_IN_TEXT.search(strip_type_word(line.get("description"))[0] or "")
    size = _number(m.group(1)) if m else None
    if size and size >= BULK_LITRES:
        return q
    if size:
        return size * (q or 1)
    if q and (_LITRE_UNIT.match(str(line.get("unit") or "")) or _BOTTLE_UNIT.match(str(line.get("unit") or ""))):
        return q
    return None


def _says(text: str) -> Optional[tuple[str, str]]:
    if _COOLANT_CHANGE.match(text):
        return "change", "บรรทัดนี้เขียนว่า “เปลี่ยน/ถ่าย” — เปลี่ยนใหม่"
    if _TOP_UP.search(text):
        return "topup", "บรรทัดนี้เขียนว่า “เติม” — เติม"
    if _CHANGE_WORD.search(text):
        return "change", "บรรทัดนี้เขียนว่า “เปลี่ยน/ถ่าย” — เปลี่ยนใหม่"
    return None


def _litres_text(n: float) -> str:
    return f"{n:g}"


def _labels(keys: list[str]) -> str:
    return " / ".join(ITEMS[k][0] for k in keys)


def _oil_guess(line: dict, text: str, has_filter: bool, manual: bool, said_change: bool) -> tuple[str, str]:
    said = _says(text)
    if said:
        return said
    if manual:
        return "change", "บันทึกที่กรอกเอง — ถือว่าเปลี่ยนใหม่"
    if said_change:
        return "change", "บิลนี้มีบรรทัด “เปลี่ยน/ถ่ายน้ำมันเครื่อง” — เปลี่ยนใหม่"
    if has_filter:
        return "change", "มีกรองน้ำมันเครื่องหรือฟลัชชิ่งในบิลนี้ — ถือว่าถ่ายน้ำมันเครื่อง"
    litres = line_litres(line)
    if litres is not None and litres < TOPUP_MAX_LITRES:
        return "topup", f"น้ำมันเครื่องแค่ {_litres_text(litres)} ลิตร ไม่มีกรองน้ำมันเครื่องในบิลนี้ — เดาว่าเติม"
    if litres is not None:
        return "change", f"น้ำมันเครื่อง {_litres_text(litres)} ลิตร — ถือว่าถ่ายน้ำมันเครื่อง"
    return "change", "ไม่ได้บอกว่ากี่ลิตร — ถือว่าถ่ายน้ำมันเครื่อง"


def _other_guess(line: dict, text: str, keys: list[str], oil_changed: bool, fluids: int, manual: bool, said_change: list[str]) -> tuple[str, str]:
    said = _says(text)
    if said:
        return said
    if manual:
        return "change", "บันทึกที่กรอกเอง — ถือว่าเปลี่ยนใหม่"
    if said_change:
        return "change", f"บิลนี้มีบรรทัด “เปลี่ยน/ถ่าย{_labels(said_change)}” — เปลี่ยนใหม่"
    if oil_changed:
        return "change", "ทำพร้อมถ่ายน้ำมันเครื่องในบิลนี้ — เดาว่าเปลี่ยนใหม่"
    if fluids >= FLUID_JOB_COUNT:
        return "change", f"บิลนี้มีน้ำมัน/น้ำยา {fluids} อย่าง (งานตามระยะ ไม่ใช่ซ่อมเล็ก) — เดาว่าเปลี่ยนใหม่"
    litres = line_litres(line)
    full = [k for k in keys if k in FULL_FILL_LITRES and litres is not None and litres >= FULL_FILL_LITRES[k]]
    if full:
        return "change", f"{_labels(full)} {_litres_text(litres)} ลิตร — เต็มระบบ เดาว่าเปลี่ยนใหม่"
    return "topup", "ไม่มีถ่ายน้ำมันเครื่องในบิลนี้ — เดาว่าเติม"


def bill_fluids(lines: list[dict], source: Optional[str] = None, rule_set: Optional[str] = None) -> list[Optional[dict]]:
    """For each line of ONE bill (description, quantity, unit, fluid_action), None when it is no fluid item, else
    {keys, labels, set: the owner's choice or None, guess, reason, action: what counts (his choice, else the guess)}.
    A line that says เปลี่ยน / ถ่าย for an item makes the bill's other lines of that item a change too (the dealer's labour line
    "เปลี่ยนน้ำมันเกียร์" next to the parts line "น้ำมันเกียร์ 4 ลิตร"). The engine oil is decided next (it changes the guess for the rest of the
    bill); a bill with FLUID_JOB_COUNT different other fluids is their change too (the owner: "if its like a small fix like this its a เติม" --
    five fluids is no small fix), and so is a full system's worth of gearbox / diff oil or coolant (FULL_FILL_LITRES)."""
    keys = [fluid_keys(ln.get("description"), rule_set) for ln in lines]
    texts = [re.sub(r"\s+", " ", strip_type_word(ln.get("description"))[0]).strip() for ln in lines]
    has_filter = any({"engine_filter", "engine_flush"} & set(classify_items(ln.get("description"), rule_set)) for ln in lines)
    said_change = {k for ks, t in zip(keys, texts) if ks and (_says(t) or ("", ""))[0] == "change" for k in ks}
    manual = source == "manual"
    out: list[Optional[dict]] = [None] * len(lines)

    def put(i: int, guess: str, reason: str) -> None:
        chosen = lines[i].get("fluid_action")
        chosen = chosen if chosen in FLUID_ACTIONS else None
        out[i] = {"keys": keys[i], "labels": [ITEMS[k][0] for k in keys[i]], "set": chosen, "guess": guess, "reason": reason,
                  "action": chosen or guess}

    for i, ln in enumerate(lines):
        if "engine_oil" in keys[i]:
            put(i, *_oil_guess(ln, texts[i], has_filter, manual, "engine_oil" in said_change))
    oil_changed = any(o and o["action"] == "change" for o in out)
    # brake + clutch on one line is one fluid here, as before the big trucks' split (review, 11 Dec 2026): a small top-up visit must not
    # become a "fluid job" just because a big truck's brake / clutch line counts as two items
    fluids = len({ONE_FLUID.get(k, k) for ks in keys for k in ks if k != "engine_oil"})
    for i, ln in enumerate(lines):
        if keys[i] and out[i] is None:
            put(i, *_other_guess(ln, texts[i], keys[i], oil_changed, fluids, manual, [k for k in keys[i] if k in said_change]))
    return out


def top_up_counts(top_ups: list[dict], today: date, rule_set: Optional[str] = None) -> list[dict]:
    """Per fluid item topped up in the last LEAK_DAYS days: {key, label, count, last_date, leak: count >= LEAK_COUNT}, most first."""
    since = today - timedelta(days=LEAK_DAYS)
    by: dict = {}
    for t in top_ups:
        d = parse_date(t.get("done_date"))
        if d and since < d <= today:
            by.setdefault(t["item_key"], []).append(d)
    rows = [{"key": k, "label": item_label(k, rule_set), "count": len(ds), "last_date": max(ds).isoformat(), "leak": len(ds) >= LEAK_COUNT}
            for k, ds in by.items()]
    return sorted(rows, key=lambda r: (-r["count"], list(ITEMS).index(r["key"])))


def bill_reads(events: list[dict], rule_sets: Optional[dict] = None) -> tuple[list[dict], list[dict]]:
    """Confirmed events (each {vehicle_id, event_date, mileage, source, bill_line_items: [{description, quantity, unit, fluid_action}]}) ->
    (hits, top_ups). A hit is one (truck, item, day) done: {vehicle_id, item_key, done_date, odometer_km, source: 'bill' or 'manual', event_id}.
    A top-up is the same shape with top_up=True: a fluid line that is เติม (bill_fluids) -- it never counts as the item done, and a day that
    also has the item changed keeps only the change. An event is a bill, or a job recorded by hand (including from this programme).
    `rule_sets` = {vehicle_id: rule set} for the lines that count only for one kind of truck."""
    seen, out, topped, tops = {}, [], {}, []
    for ev in events:
        if not ev.get("vehicle_id") or not ev.get("event_date"):
            continue
        rule_set = (rule_sets or {}).get(ev.get("vehicle_id"))
        lines = ev.get("bill_line_items") or []
        keys, top_keys = [], []
        for line, fluid in zip(lines, bill_fluids(lines, ev.get("source"), rule_set)):
            done = {k for k in classify_items(line.get("description"), rule_set) if k not in FLUID_KEYS}
            if fluid:
                if fluid["action"] == "change":
                    done |= set(fluid["keys"])
                else:
                    top_keys += fluid["keys"]
            keys += [k for k in ITEMS if k in done]
        for key in keys:
            ident = (ev["vehicle_id"], key, ev["event_date"])
            if ident in seen:                          # the same job twice that day (a tick and the shop's bill): keep one, with the km if either has it
                if seen[ident]["odometer_km"] is None and ev.get("mileage") is not None:
                    seen[ident]["odometer_km"] = ev["mileage"]
                continue
            seen[ident] = {"vehicle_id": ev["vehicle_id"], "item_key": key, "done_date": ev["event_date"],
                           "odometer_km": ev.get("mileage"), "source": "manual" if ev.get("source") == "manual" else "bill",
                           "event_id": ev.get("id")}
            out.append(seen[ident])
        for key in top_keys:
            ident = (ev["vehicle_id"], key, ev["event_date"], ev.get("id"))
            if ident not in topped:
                topped[ident] = {"vehicle_id": ev["vehicle_id"], "item_key": key, "done_date": ev["event_date"], "odometer_km": ev.get("mileage"),
                                 "source": "manual" if ev.get("source") == "manual" else "bill", "event_id": ev.get("id"), "top_up": True}
                tops.append(topped[ident])
    return out, [t for t in tops if (t["vehicle_id"], t["item_key"], t["done_date"]) not in seen]


def manual_jobs(events: list[dict], rule_set: Optional[str] = None) -> list[dict]:
    """The jobs recorded by hand (สมุดงานซ่อม, source manual) that are not a plan item -- "ตั้งเบรกมือ", "เปลี่ยนลูกหมากเกียร์" -- as rows for the
    truck's history (owner, 17 Dec 2026: "manual items dont show up here? if its not like PM"). One row per line, the line's own words; they
    never count in the plan. A line that is a plan item or a fluid is already in the history through bill_reads. Bills are left out: their
    parts and labour lines (กาว, ค่าแรง) are not jobs -- and so are the dealer's history reports (saved as manual, notes start with
    history.IMPORT_MARK): every gasket and washer of an Isuzu visit is a line there."""
    from app.history import IMPORT_MARK
    out = []
    for ev in events:
        if ev.get("source") != "manual" or not ev.get("vehicle_id") or not ev.get("event_date"):
            continue
        if str(ev.get("notes") or "").startswith(IMPORT_MARK):
            continue
        for line in ev.get("bill_line_items") or []:
            text = re.sub(r"\s+", " ", strip_type_word(line.get("description"))[0]).strip()
            if not text or classify_items(text, rule_set) or fluid_keys(text, rule_set):
                continue
            out.append({"vehicle_id": ev["vehicle_id"], "item_key": "other", "label": text, "done_date": ev["event_date"],
                        "odometer_km": ev.get("mileage"), "source": "manual", "event_id": ev.get("id"), "other": True})
    return out


def bill_hits(events: list[dict], rule_sets: Optional[dict] = None) -> list[dict]:
    """The items done (bill_reads without the top-ups)."""
    return bill_reads(events, rule_sets)[0]


def bill_odometers(events: list[dict]) -> list[dict]:
    """The mileage written on every confirmed bill / record, as odometer readings -- whether or not any of its lines is a plan item
    (a "check at 160,000 km" bill that matched nothing still says how far the truck had been)."""
    return [{"vehicle_id": ev["vehicle_id"], "kind": "odometer", "end_date": ev["event_date"], "km": ev["mileage"]}
            for ev in events if ev.get("vehicle_id") and ev.get("event_date") and ev.get("mileage")]


def bill_reading_rows(events: list[dict], readings: list[dict]) -> list[dict]:
    """The bills' mileage as rows of the truck page's ข้อมูลระยะทาง list (owner, 17 Dec 2026): one per bill day and km, opened and
    edited on the bill (event_id), never deleted from the list. A figure already typed as a reading that day is not listed twice."""
    typed = {(str(r.get("end_date"))[:10], r.get("km")) for r in readings if r.get("kind") == "odometer"}
    out: dict = {}
    for ev in events:
        if not (ev.get("event_date") and ev.get("mileage")):
            continue
        key = (str(ev["event_date"])[:10], ev["mileage"])
        if key in typed or key in out:
            continue
        manual = ev.get("source") == "manual"
        out[key] = {"kind": "odometer", "end_date": key[0], "start_date": None, "km": ev["mileage"], "event_id": ev.get("id"),
                    "source": "manual" if manual else "bill", "notes": "จากสมุดงานซ่อม" if manual else "จากบิล"}
    return list(out.values())


# --------------------------------------------------------------- the maths
def parse_date(value) -> Optional[date]:
    if isinstance(value, date):
        return value
    try:
        return date.fromisoformat(str(value)[:10])
    except ValueError:
        return None


def add_months(d: date, months: int) -> date:
    y, m = divmod(d.month - 1 + months, 12)
    year, month = d.year + y, m + 1
    return date(year, month, min(d.day, calendar.monthrange(year, month)[1]))


def add_months_f(d: date, months: float) -> date:
    """Calendar months, plus the fraction of a month in days (2.7 months = 2 months and 21 days)."""
    whole = int(months)
    return add_months(d, whole) + timedelta(days=round((months - whole) * DAYS_PER_MONTH))


def odometer_points(readings: list[dict], hits: Optional[list[dict]] = None) -> list[dict]:
    """Every odometer figure we have for a truck, oldest first, as {end_date, km}: the readings typed on the plan page AND the
    mileage written on its bills / records (the same bill can come up once per item it covered: counted once)."""
    seen: dict = {}
    for r in readings:
        if r.get("kind") == "odometer" and parse_date(r.get("end_date")) and r.get("km") is not None:
            seen[(parse_date(r["end_date"]), r["km"])] = None
    for h in hits or []:
        if h.get("odometer_km") and parse_date(h.get("done_date")):
            seen[(parse_date(h["done_date"]), h["odometer_km"])] = None
    return [{"end_date": d.isoformat(), "km": km} for d, km in sorted(seen)]


def estimate_km_per_day(readings: list[dict], today: date, default: Optional[float] = None, hits: Optional[list[dict]] = None) -> dict:
    """{value, source, note}: source is 'odometer', 'gps' (measured) or 'default' (what the truck's group assumes).
    `hits` = the truck's records / bill hits: their mileage counts as odometer readings too. Of the figures, the newest one and the
    oldest one within ODOMETER_WINDOW_DAYS before it (a truck's use changes over the years) give the rate."""
    odo = odometer_points(readings, hits)
    if len(odo) >= 2:
        newest = parse_date(odo[-1]["end_date"])
        recent = [p for p in odo if (newest - parse_date(p["end_date"])).days <= ODOMETER_WINDOW_DAYS]
        if len(recent) >= 2:
            odo = recent
    span = (parse_date(odo[-1]["end_date"]) - parse_date(odo[0]["end_date"])).days if len(odo) >= 2 else 0
    odo_value = (odo[-1]["km"] - odo[0]["km"]) / span if span > 0 and odo[-1]["km"] >= odo[0]["km"] else None
    if odo_value is not None and not 0 < odo_value <= MAX_KM_PER_DAY:          # equal or mistyped mileages: not a rate to trust
        odo_value = None
    since = today - timedelta(days=GPS_WINDOW_DAYS)
    km = days = 0
    for r in readings:
        if r.get("kind") != "gps":
            continue
        s, e = parse_date(r.get("start_date")), parse_date(r.get("end_date"))
        if s and e and e >= since:
            km += r["km"]
            days += (e - s).days + 1
    gps_value = km / days if days else None
    nightly = nightly_rate(readings, today)
    if nightly and nightly["value"] > 0:                # a truck parked a month (or rows of 0 from a stuck box) keeps its odometer rate
        return {"value": nightly["value"], "source": "gps", "note": f"จาก GPS วัดจริง {nightly['nights']} คืนล่าสุด"}
    if odo_value is not None and (span >= MIN_ODOMETER_SPAN or gps_value is None):
        return {"value": round(odo_value, 1), "source": "odometer", "note": f"จากเลขไมล์ {len(odo)} ครั้ง ห่างกัน {span} วัน"}
    if gps_value is not None:
        return {"value": round(gps_value, 1), "source": "gps", "note": f"จาก GPS {days} วันล่าสุด"}
    return {"value": default, "source": "default" if default else "none",
            "note": "ตามที่กลุ่มของรถคันนี้กำหนด (ยังไม่มีข้อมูลระยะทางจริง)" if default else "ยังไม่มีข้อมูลระยะทาง"}


def _nightly_rows(readings: list[dict]) -> list[tuple[date, date, float]]:
    out = []
    for r in readings:
        s, e = parse_date(r.get("start_date")), parse_date(r.get("end_date"))
        if r.get("kind") == "gps" and r.get("notes") in GPS_NIGHTLY_NOTES and s and e and e >= s and r.get("km") is not None:
            out.append((s, e, float(r["km"])))
    return out


def nightly_rate(readings: list[dict], today: date) -> Optional[dict]:
    """{value, nights}: km per day over the GPS box's nightly rows of the last GPS_RATE_DAYS, once there are GPS_TRUST_NIGHTS of
    them -- how the truck is driven now, measured. None before that."""
    since = today - timedelta(days=GPS_RATE_DAYS)
    rows = [(s, e, km) for s, e, km in _nightly_rows(readings) if s > since]
    days = sum((e - s).days + 1 for s, e, _ in rows)
    if days < GPS_TRUST_NIGHTS:
        return None
    return {"value": round(sum(km for _, _, km in rows) / days, 1), "nights": days}


def gps_km_after(readings: list[dict], start: date, today: date) -> Optional[dict]:
    """The km the GPS box measured on the days after `start` (the day of a dashboard reading) up to its last night: {km, through,
    missing} -- `missing` = days in between with no nightly row (a silent box, a night the job did not run, a jump left out).
    None when the box has no night after `start`."""
    rows = _nightly_rows(readings)
    through = max((e for _, e, _ in rows), default=None)
    if not through or through <= start or (today - start).days > GPS_READING_DAYS:
        return None
    km, covered = 0.0, set()
    for s, e, k in rows:
        if e < start:
            continue
        span = (e - s).days + 1
        days = [s + timedelta(days=i) for i in range(span) if s + timedelta(days=i) > start]
        share = len(days) + (0.5 if s <= start <= e else 0)   # the reading day itself: the part driven after the reading, about half
        km += k * share / span                           # a row reaching back over the reading day: only its share after it
        covered.update(days)
    return {"km": round(km), "through": through, "missing": (through - start).days - len(covered)}


def latest_odometer(readings: list[dict], hits: list[dict]) -> Optional[dict]:
    """The most recent odometer figure for a truck: a reading, or the mileage on a bill / record."""
    points = [(parse_date(r["end_date"]), r["km"]) for r in readings if r.get("kind") == "odometer" and parse_date(r.get("end_date"))]
    points += [(parse_date(h["done_date"]), h["odometer_km"]) for h in hits if h.get("odometer_km") and parse_date(h.get("done_date"))]
    points = [p for p in points if p[0] and p[1] is not None]
    if not points:
        return None
    d, km = max(points)
    return {"date": d, "km": km}


def last_done(item_key: str, records: list[dict]) -> Optional[dict]:
    """The most recent time an item was done, from saved records and bill hits mixed. Ties favour a typed record."""
    best = None
    for r in records:
        if r.get("item_key") != item_key:
            continue
        d = parse_date(r.get("done_date"))
        if not d:
            continue
        rank = (d, 0 if r.get("source") == "bill" else 1)
        if best is None or rank > best[0]:
            best = (rank, {"date": d, "odometer_km": r.get("odometer_km"), "source": r.get("source") or "manual", "id": r.get("id"), "event_id": r.get("event_id")})
    if best and best[1]["odometer_km"] is None:        # a tick without km and the bill of the same day: the bill's odometer, not a guess from km per day
        same_day = [r.get("odometer_km") for r in records if r.get("item_key") == item_key and parse_date(r.get("done_date")) == best[1]["date"] and r.get("odometer_km") is not None]
        if same_day:
            best[1]["odometer_km"] = max(same_day)
    return best[1] if best else None


def item_status(item: dict, last: Optional[dict], kmpd: Optional[float], odo_now: Optional[dict], today: date,
                soon_days: int = SOON_DAYS, est_kmpd: Optional[float] = None, *, km_first: bool = True, km_trusted: bool = True,
                gps_after: Optional[dict] = None) -> dict:
    """One item of one truck. KM FIRST (see CAP_STEP_KM): states 'overdue' (a real odometer reading is past the km, or the hard
    time limit has passed) / 'check' (time to read the odometer: the group's months have passed, or only the ESTIMATE is past the km)
    / 'soon' / 'ok' / 'unknown'. `check_reason` says which. A truck with a broken odometer (km_first False) keeps the old rule:
    km or the group's months, whichever comes first."""
    if not km_first or not item.get("cap_months"):
        return item_status_by_time(item, last, kmpd, odo_now, today, soon_days, est_kmpd)
    out = _blank_status(item)
    if last is None:
        return out
    done = last["date"]
    days = max((today - done).days, 0)
    out.update(last_date=done.isoformat(), last_source=last["source"], last_odometer_km=last.get("odometer_km"))
    if last.get("odometer_km") is not None and item.get("interval_km"):
        out["due_km"] = last["odometer_km"] + item["interval_km"]
    read_left = None                                   # what a REAL reading says is left (no estimate in it)
    km_since = basis = None
    if odo_now and last.get("odometer_km") is not None and odo_now["date"] >= done and odo_now["km"] >= last["odometer_km"]:
        read_left = item["interval_km"] - (odo_now["km"] - last["odometer_km"])
        km_since, basis = odo_now["km"] - last["odometer_km"], "odometer"
        if gps_after:                                  # the box's km since the reading (MEASURED KM); a night it did not report: km per day
            gap = gps_after["missing"] + max((today - gps_after["through"]).days - 1, 0)
            km_since += gps_after["km"] + (kmpd or 0) * gap
            basis = "gps" if gap == 0 else "estimate"
        elif kmpd:
            km_since += kmpd * max((today - odo_now["date"]).days, 0)
        elif est_kmpd and odo_now["date"] < today:     # an old reading and nothing measured since: NOT "nothing driven since" --
            gone = est_kmpd * (today - odo_now["date"]).days       # the group's km per day for the days after it, shown as "about"
            out["est_km_since"] = round(km_since + gone)
            out["est_km_left"] = round(item["interval_km"] - km_since - gone)
            km_since = basis = None
    elif kmpd:
        km_since, basis = kmpd * days, "estimate"
    out["read_km_left"] = read_left
    used, candidates = [], []
    cap_date = add_months_f(done, item["cap_months"])
    candidates.append((cap_date, "months"))
    used.append(days / (item["cap_months"] * DAYS_PER_MONTH))
    if km_since is not None:
        out.update(km_since=round(km_since), km_basis=basis, km_left=round(item["interval_km"] - km_since))
        used.append(km_since / item["interval_km"])
        if kmpd:
            candidates.append((today + timedelta(days=math.ceil(out["km_left"] / kmpd)), "km"))
    elif est_kmpd and out["est_km_left"] is None:
        out["est_km_since"] = round(est_kmpd * days)
        out["est_km_left"] = round(item["interval_km"] - est_kmpd * days)
    out["progress"] = round(max(used), 3)
    due, by = min(candidates)
    left = (due - today).days
    check_at = add_months_f(done, item["interval_months"]) if item.get("interval_months") else None
    # a reading of the last FRESH_READING_DAYS is current (owner, 19 Nov 2026: the drivers read the odometer once a month at most): the
    # plan never asks for another one then, it goes by that reading plus the km per day -- past the km = "ครบระยะ (ประมาณ)", due now
    fresh = bool(odo_now and (today - odo_now["date"]).days <= FRESH_READING_DAYS)
    measured = basis == "gps"                          # the GPS counted every night since the reading: as good as reading it now
    if cap_date < today:
        state, by = "overdue", "months"
    elif measured and out["km_left"] <= 0 and km_trusted:
        state, by = "overdue", "km"
        due = today - timedelta(days=math.ceil(-out["km_left"] / kmpd)) if kmpd else today
        left = (due - today).days
    elif read_left is not None and read_left <= 0 and not km_trusted:
        state, out["check_reason"] = "check", "anomaly"          # the km data of this truck looks wrong: check the odometer, not the shop
    elif read_left is not None and read_left <= 0:
        state, by = "overdue", "km"
        # how late: the day the reading says the km were passed (from the km per day), not the time limit still ahead
        due = odo_now["date"] - timedelta(days=math.ceil(-read_left / kmpd)) if kmpd else odo_now["date"]
        left = (due - today).days
    elif out["km_left"] is not None and out["km_left"] <= 0 and fresh:
        state, out["est_due"] = "soon", True                     # read lately, and the km since then reach it: due now (still not red)
        due, left = today, 0
    elif out["km_left"] is not None and out["km_left"] <= 0:
        state, out["check_reason"] = "check", "estimate"         # only the estimate says it is due: read the odometer first
    elif check_at and check_at <= today and not fresh and not measured and not (odo_now and odo_now["date"] >= check_at and read_left is not None):
        state, out["check_reason"] = "check", "months"           # the group's months have passed and nobody has read the odometer since
    elif left <= soon_days:
        state = "soon"
    else:
        state = "ok"
    if state == "check" and left < 0:                  # "check" is about reading the odometer now, not a number of days late
        due, left = today, 0
    out.update(due_date=due.isoformat(), due_by=by, days_left=left, state=state)
    return out


def gps_now(odo: Optional[dict], gps_after: Optional[dict], kmpd: Optional[float], today: date) -> Optional[dict]:
    """What the truck's odometer reads about now by the GPS: the last reading + the box's km since ({km, measured, through, gps_km}).
    measured = every night since the reading is in (then the 17th round can skip this truck)."""
    if not odo or not gps_after:
        return None
    gap = gps_after["missing"] + max((today - gps_after["through"]).days - 1, 0)
    return {"km": round(odo["km"] + gps_after["km"] + (kmpd or 0) * gap), "measured": gap == 0, "through": gps_after["through"].isoformat(),
            "gps_km": gps_after["km"], "missing": gap}


def _blank_status(item: dict) -> dict:
    return {"key": item["key"], "label": item["label"], "group": item["group"], "interval_km": item.get("interval_km"),
            "interval_months": item.get("interval_months"), "cap_months": item.get("cap_months"), "customised": item.get("customised", False),
            "last_date": None, "last_source": None, "last_odometer_km": None, "km_since": None, "km_basis": None,
            "due_date": None, "due_by": None, "days_left": None, "km_left": None, "state": "unknown", "check_reason": None,
            "progress": None, "est_km_since": None, "est_km_left": None, "due_km": None, "read_km_left": None}


def gps_rate(readings: list[dict], today: date) -> Optional[float]:
    """km per day from the GPS periods of the last GPS_WINDOW_DAYS (None when there are none)."""
    since = today - timedelta(days=GPS_WINDOW_DAYS)
    km = days = 0
    for r in readings:
        s, e = parse_date(r.get("start_date")), parse_date(r.get("end_date"))
        if r.get("kind") == "gps" and s and e and e >= since:
            km += r["km"]
            days += (e - s).days + 1
    return km / days if days else None


def odometer_anomaly(points: list[dict], kmpd: Optional[float], gps: Optional[float] = None) -> Optional[dict]:
    """Does the latest odometer figure fit the truck's usual driving? A reading LOWER than the one before, or one that ran far more
    than usual since the previous (often: the truck was away a long time and nothing was recorded in between) means the km data is
    incomplete -- the estimates should not be trusted until someone checks. `points` = odometer_points(); `kmpd` = the usual rate."""
    if len(points) < 2:
        return None
    a, b = points[-2], points[-1]
    da, db = parse_date(a["end_date"]), parse_date(b["end_date"])
    gap = (db - da).days if da and db else 0
    if b["km"] < a["km"]:
        return {"kind": "lower", "text": f"เลขไมล์ล่าสุด ({b['km']:,} กม.) น้อยกว่าครั้งก่อน ({a['km']:,} กม.) — ตรวจว่าพิมพ์ผิดหรือไม่"}
    if gap <= 0:
        return None
    run, rate = b["km"] - a["km"], (b["km"] - a["km"]) / gap
    if rate > MAX_KM_PER_DAY:
        return {"kind": "impossible", "text": f"เลขไมล์ {a['km']:,} → {b['km']:,} กม. ใน {gap} วัน ({rate:,.0f} กม./วัน) เป็นไปไม่ได้ — น่าจะพิมพ์ผิดตัวใดตัวหนึ่ง"}
    base = None
    if len(points) >= 3:                                # the usual rate BEFORE the latest step
        first, prev = points[0], points[-2]
        span = (parse_date(prev["end_date"]) - parse_date(first["end_date"])).days
        if span > 0 and prev["km"] >= first["km"]:
            base = (prev["km"] - first["km"]) / span
    base = base or kmpd
    if gps and abs(rate - gps) <= gps * 0.35:          # the GPS says the truck really drives this much now: its use changed, the data is fine
        return None
    if base and rate > base * ANOMALY_FACTOR and run - base * gap >= ANOMALY_MIN_KM:
        return {"kind": "jump", "text": f"ช่วง {gap} วันล่าสุดวิ่ง {run:,} กม. ({rate:.0f} กม./วัน) มากกว่าปกติ (~{base:.0f} กม./วัน) — ข้อมูลไมล์อาจไม่ครบ"}
    return None


def item_status_by_time(item: dict, last: Optional[dict], kmpd: Optional[float], odo_now: Optional[dict], today: date,
                        soon_days: int = SOON_DAYS, est_kmpd: Optional[float] = None) -> dict:
    """One item of one truck: state ('overdue' / 'soon' / 'ok' / 'unknown'), when it falls due and by which limit.
    `kmpd` is the MEASURED km per day (None when nothing is measured: then only the months decide); `est_kmpd` (what the
    truck's group assumes) is only used for the "about N km left" shown beside the real figures.
    `progress` is how much of the interval is used up (0 = just done, 1 = due, above 1 = overdue)."""
    out = _blank_status(item)
    if last is None:
        return out
    done = last["date"]
    days = max((today - done).days, 0)
    out.update(last_date=done.isoformat(), last_source=last["source"], last_odometer_km=last.get("odometer_km"))
    km_since = basis = None
    if odo_now and last.get("odometer_km") is not None and odo_now["date"] >= done and odo_now["km"] >= last["odometer_km"]:
        km_since, basis = odo_now["km"] - last["odometer_km"], "odometer"
        if kmpd:                                       # the reading may be a few days old: carry the distance forward
            km_since += kmpd * max((today - odo_now["date"]).days, 0)
        elif est_kmpd and item.get("interval_km") and odo_now["date"] < today:    # old reading, nothing measured: "about"
            gone = est_kmpd * (today - odo_now["date"]).days
            out["est_km_since"] = round(km_since + gone)
            out["est_km_left"] = round(item["interval_km"] - km_since - gone)
            km_since = basis = None
    elif kmpd:
        km_since, basis = kmpd * days, "estimate"
    candidates, used = [], []
    if item.get("interval_months"):
        candidates.append((add_months_f(done, item["interval_months"]), "months"))
        used.append(days / (item["interval_months"] * DAYS_PER_MONTH))
    if item.get("interval_km") and km_since is not None:
        out["km_since"] = round(km_since)
        out["km_basis"] = basis
        out["km_left"] = round(item["interval_km"] - km_since)
        used.append(km_since / item["interval_km"])
        if kmpd:
            candidates.append((today + timedelta(days=math.ceil(out["km_left"] / kmpd)), "km"))
        elif out["km_left"] <= 0:
            candidates.append((today, "km"))
    elif item.get("interval_km") and est_kmpd and out["est_km_left"] is None:       # no real distance: "about", from what the group assumes
        out["est_km_since"] = round(est_kmpd * days)
        out["est_km_left"] = round(item["interval_km"] - est_kmpd * days)
    if used:
        out["progress"] = round(max(used), 3)
    if not candidates:
        out["state"] = "ok"
        return out
    due, by = min(candidates)
    out.update(due_date=due.isoformat(), due_by=by, days_left=(due - today).days)
    out["state"] = "overdue" if out["days_left"] < 0 else "soon" if out["days_left"] <= soon_days else "ok"
    return out


STATE_ORDER = {"overdue": 0, "check": 1, "soon": 2, "ok": 3, "unknown": 4}


def _km_months(km: Optional[float], kmpd: Optional[float], cap: Optional[float]) -> Optional[float]:
    """How many months `km` takes at this truck's real pace, never more than the time limit `cap`."""
    if not km or not kmpd:
        return None
    m = km / kmpd / DAYS_PER_MONTH
    return min(m, cap) if cap else m


def chart_start(statuses: list[dict]) -> Optional[date]:
    """Where the chart counts from: the last oil change when it is known (every visit is an oil change -- owner, 13 Nov 2026),
    else the latest thing done."""
    oil = next((s for s in statuses if s["key"] == "engine_oil"), None)
    if oil and oil.get("last_date") and oil.get("due_date"):
        return parse_date(oil["last_date"])
    dated = [parse_date(s["last_date"]) for s in statuses if s["last_date"]]
    return max(dated) if dated else None


def build_chart(group: dict, plan: list[dict], statuses: list[dict], anchor_odometer: Optional[int], today: date,
                kmpd: Optional[float] = None) -> Optional[dict]:
    """The Isuzu-style chart for one truck. Columns: the latest event (what it did), then the next rounds, one base
    step of km / months apart. Rows: the items, with a cell per column: 'done' (done at the latest event), 'due' (falls
    due by that round), 'overdue' (already past due -- shown in the first round), 'unknown' (never recorded).
    A truck with no history still gets its chart: counting starts today, every item of the first column is '?' (nobody
    knows when it was last done) and the next rounds show what falls due when -- so what to do for the truck is on the page.
    KM FIRST (owner, 13 Nov 2026): when the truck's km per day is known from real readings (`kmpd`), the due dates come from km, so the
    rounds do too -- one base step of km at the truck's pace (10,000 km at 118 km/day = every 85 days, not every 2 months), never longer than
    the time limit -- and each item repeats every its-own km at that pace. Without it (no readings, broken odometer) the group's months.
    An item falls in the first round that reaches its due date, with a few days' grace (a quarter of a round).
    EVERY ROUND IS AN OIL CHANGE (owner, 13 Nov 2026): when the oil change is known, the rounds are its due date and every step after it, so
    nothing stands on its own -- an item that falls due between two oil changes goes with the next one; if that makes it late it is a red
    dot ('overdue': late, done with that oil change -- better late than a trip to the shop for one item). The oil date is never moved for
    it. After it is done at a round the item counts again from that round."""
    start = chart_start(statuses)
    no_history = start is None
    t0 = start or today
    oil = next((s for s in statuses if s["key"] == "engine_oil"), None)
    oil_due = parse_date(oil["due_date"]) if oil and oil.get("last_date") and oil.get("due_date") else None
    step_cap = (group["step_km"] / CAP_STEP_KM[group["rule_set"]] * CAP_MONTHS_PER_STEP) if group.get("rule_set") in CAP_STEP_KM and group.get("step_km") else None
    km_months = _km_months(group.get("step_km"), kmpd, step_cap)
    months = km_months or group_months(group)
    same_round = max(SAME_EVENT_DAYS, int(months * DAYS_PER_MONTH / 4))      # a round is a few weeks of work (oil on the 22nd, gear oil on the 28th): a quarter of the step counts as one
    rounds = CHART_ROUNDS.get(group["rule_set"], 8)
    if oil_due:
        first = max(oil_due, today)                       # an oil change already late is the next round, today
        shift = first - add_months_f(t0, months)          # the steps as before, moved so the first round is the oil change itself
        visits = [add_months_f(t0, n * months) + shift for n in range(1, rounds + 1)]
    else:
        visits = [add_months_f(t0, n * months) for n in range(1, rounds + 1)]
    columns = [{"n": 0, "label": "ตอนนี้ (ไม่ทราบประวัติ)" if no_history else "ครั้งล่าสุด", "date": t0.isoformat(), "km": anchor_odometer}]
    for n, v in enumerate(visits, 1):
        columns.append({"n": n, "label": "ครั้งถัดไป" if n == 1 else f"{n} ครั้งถัดไป", "date": v.isoformat(),
                        "km": anchor_odometer + n * group["step_km"] if anchor_odometer is not None else None})
    rows = []
    for item, s in zip(plan, statuses):
        cells: list[Optional[str]] = [None] * (rounds + 1)
        last = parse_date(s["last_date"]) if s["last_date"] else None
        if last and (t0 - last).days <= same_round:
            cells[0] = "done"
        if no_history:
            cells[0] = "unknown"
            if item.get("interval_months"):
                due = add_months_f(t0, item["interval_months"])         # counting from today, as if it were all done now
                while due <= visits[-1]:
                    n = next(i for i, v in enumerate(visits, 1) if v >= due)
                    if cells[n] is None:
                        cells[n] = "due"
                    due = add_months_f(due, item["interval_months"])
        elif s["state"] == "unknown":
            cells[1] = "unknown"
        elif s["due_date"] and item.get("interval_months"):
            every = (_km_months(item.get("interval_km"), kmpd, item.get("cap_months")) if km_months else None) or item["interval_months"]
            due, first = parse_date(s["due_date"]), True
            grace = timedelta(days=same_round)
            while due - grace <= visits[-1]:
                n = next(i for i, v in enumerate(visits, 1) if v >= due - grace)
                late = due < today or (oil_due is not None and due < visits[n - 1] - grace)      # waits for the oil change: late
                if cells[n] is None:
                    cells[n] = "overdue" if late else "due"
                due, first = add_months_f(visits[n - 1] if oil_due else due, every), False        # done at that oil change: counts from it
        rows.append({"key": s["key"], "label": s["label"], "last_date": s["last_date"], "last_source": s["last_source"], "state": s["state"],
                     "due_date": s["due_date"], "interval_km": s["interval_km"], "interval_months": s["interval_months"], "cells": cells})
    return {"columns": columns, "rows": rows, "no_history": no_history}


def vehicle_plan(vehicle: dict, *, group: Optional[dict], records: list[dict], readings: list[dict], overrides: list[dict],
                 today: date, with_chart: bool = False, soon_days: int = SOON_DAYS, snoozes: Optional[dict] = None) -> dict:
    """The whole programme for one truck. `records` = saved records + bill hits for THIS truck; `group` = its group;
    `snoozes` = this truck's snoozed reminders {item_key: {until, for_due}}."""
    plan = effective_plan(group, overrides, vehicle)
    if any(it["key"] in SPLIT_ITEMS for it in plan):         # an NLR: its bills, read as a big truck's (brake / clutch), are its one item
        records = [{**r, "item_key": ONE_FLUID[r["item_key"]]} if r.get("item_key") in ONE_FLUID else r for r in records]
    default_kmpd = group_km_per_day(group) if group else None
    est = estimate_km_per_day(readings, today, default_kmpd, records)
    odo = latest_odometer(readings, records)
    measured = est["value"] if est["source"] in ("gps", "odometer") else None
    km_first = not vehicle.get("odometer_broken")
    anomaly = odometer_anomaly(odometer_points(readings, records), measured, gps_rate(readings, today)) if km_first else None
    gps_after = gps_km_after(readings, odo["date"], today) if odo and km_first else None
    statuses = [item_status(it, last_done(it["key"], records), measured, odo, today, soon_days, default_kmpd, km_first=km_first, km_trusted=not anomaly,
                            gps_after=gps_after)
                for it in plan]
    for s in statuses:                                  # a snooze counts only for the due date it was made for
        s["snoozed_until"] = s["snooze_ended"] = None
        sn = (snoozes or {}).get(s["key"])
        until = parse_date(sn.get("until")) if sn else None
        if until and s["due_date"] and sn.get("for_due") == s["due_date"]:
            s["snoozed_until" if until > today else "snooze_ended"] = until.isoformat()
    items = sorted(statuses, key=lambda i: (STATE_ORDER[i["state"]], i["days_left"] if i["days_left"] is not None else 10**6))
    counts = {s: sum(1 for i in items if i["state"] == s) for s in ("overdue", "check", "soon", "ok", "unknown")}
    worst = next((s for s in ("overdue", "check", "soon", "ok", "unknown") if counts[s]), None)
    out = {"vehicle_id": vehicle["id"], "group": ({**group, "months": group_months(group)} if group else None), "km_per_day": est,
           "odometer": ({"date": odo["date"].isoformat(), "km": odo["km"]} if odo else None), "km_first": km_first, "odometer_anomaly": anomaly,
           "gps_now": gps_now(odo, gps_after, measured, today),
           "items": items, "counts": counts, "worst": worst, "has_plan": bool(plan), "soon_days": soon_days}
    anchor = None
    if statuses:
        t0 = chart_start(statuses)
        if t0:
            anchor = next((r["odometer_km"] for r in records if r.get("odometer_km") is not None and parse_date(r.get("done_date")) == t0), None)
        elif odo:
            anchor = odo["km"]                          # no history: the km columns count up from the latest reading
    chart = build_chart(group, plan, statuses, anchor, today, measured if km_first else None) if plan else None
    # the next oil change and what goes with it (the message to the shop starts with these ticked -- never a trip for one item)
    out["next_visit"] = [r["key"] for r in chart["rows"] if r["cells"][1] in ("due", "overdue")] if chart and not chart["no_history"] else []
    out["next_visit_date"] = chart["columns"][1]["date"] if chart and len(chart["columns"]) > 1 else None
    if with_chart:
        out["chart"] = chart
    return out


# --------------------------------------------------------------- validation
def _int(value, what: str, *, maximum: int = MAX_KM, allow_blank: bool = True) -> Optional[int]:
    if value in (None, ""):
        if allow_blank:
            return None
        raise InvalidPlan(f"กรอก{what}ด้วย")
    try:
        n = float(str(value).replace(",", ""))
    except ValueError:
        raise InvalidPlan(f"{what}ต้องเป็นตัวเลข")
    if n < 0 or n > maximum or n != int(n):
        raise InvalidPlan(f"{what}ไม่ถูกต้อง")
    return int(n)


def _positive(value, what: str, *, maximum: float) -> Optional[float]:
    if value in (None, ""):
        return None
    try:
        n = float(str(value).replace(",", ""))
    except ValueError:
        raise InvalidPlan(f"{what}ต้องเป็นตัวเลข")
    if n <= 0 or n > maximum:
        raise InvalidPlan(f"{what}ไม่ถูกต้อง")
    return int(n) if n == int(n) else round(n, 2)


def _date(value, what: str, *, today: date) -> date:
    d = None
    if isinstance(value, str) and re.match(r"^\d{4}-\d{2}-\d{2}$", value.strip()):
        try:
            d = date.fromisoformat(value.strip())
        except ValueError:
            d = None
    if d is None:
        raise InvalidPlan(f"{what}ไม่ถูกต้อง")
    if d.year >= 2400:
        raise InvalidPlan(f"{what}เป็นปี พ.ศ. — ใส่เป็น ค.ศ. (หรือเลือกจากปฏิทิน)")
    if d.year < 2000:
        raise InvalidPlan(f"{what}ไม่ถูกต้อง")
    if d > today:
        raise InvalidPlan(f"{what}ยังไม่ถึง")
    return d


def _uuid(value, what: str) -> str:
    try:
        return str(uuid.UUID(str(value)))
    except ValueError:
        raise InvalidPlan(f"{what}ไม่ถูกต้อง")


def _note(value) -> Optional[str]:
    text = re.sub(r"\s+", " ", str(value or "")).strip()[:300]
    return text or None


def clean_records(data: dict, *, today: date) -> list[dict]:
    """One request ("these items were done on this day") -> one row per item."""
    vehicle_id = _uuid(data.get("vehicle_id"), "รถ")
    keys = data.get("items")
    if not isinstance(keys, list) or not keys:
        raise InvalidPlan("เลือกรายการที่ทำอย่างน้อย 1 อย่าง")
    unknown = [k for k in keys if k not in ITEMS]
    if unknown:
        raise InvalidPlan(f"ไม่รู้จักรายการ: {', '.join(map(str, unknown))}")
    done = _date(data.get("done_date"), "วันที่ทำ", today=today)
    source = "baseline" if data.get("source") == "baseline" else "manual"
    odo = _int(data.get("odometer_km"), "เลขไมล์", maximum=MAX_KM)
    note = _note(data.get("notes"))
    return [{"vehicle_id": vehicle_id, "item_key": k, "done_date": done.isoformat(), "odometer_km": odo, "source": source, "notes": note}
            for k in dict.fromkeys(keys)]


def clean_service(data: dict, *, today: date) -> dict:
    """"These items were done on this day" -> what the repair record needs. Items come out in plan order."""
    vehicle_id = _uuid(data.get("vehicle_id"), "รถ")
    keys = data.get("items")
    if not isinstance(keys, list) or not keys:
        raise InvalidPlan("เลือกรายการที่ทำอย่างน้อย 1 อย่าง")
    unknown = [k for k in keys if k not in ITEMS]
    if unknown:
        raise InvalidPlan(f"ไม่รู้จักรายการ: {', '.join(map(str, unknown))}")
    done = _date(data.get("done_date"), "วันที่ทำ", today=today)
    return {"vehicle_id": vehicle_id, "items": [k for k in ITEMS if k in keys], "done_date": done,
            "odometer_km": _int(data.get("odometer_km"), "เลขไมล์", maximum=MAX_KM),
            "performed_by": _note(data.get("performed_by")), "notes": _note(data.get("notes"))}


def drop_done_already(keys: list[str], vehicle_id: str, done: date, hits: list[dict]) -> list[str]:
    """Items already recorded for this truck on this day (a bill, an earlier click) are not recorded twice."""
    have = {h["item_key"] for h in hits if h.get("vehicle_id") == vehicle_id and parse_date(h.get("done_date")) == done}
    return [k for k in keys if k not in have]


def service_payload(clean: dict, keys: list[str]) -> dict:
    """The body events.save_event() takes for a job recorded by hand: one line per item, so it appears in the repair
    log like any other record and the plan reads it back (the line text is the item's own name)."""
    return {"vehicle_id": clean["vehicle_id"], "source": "manual", "attachments": [], "fixes_request_ids": [],
            "event": {"event_date": clean["done_date"].isoformat(), "mileage": clean["odometer_km"], "performed_by": clean["performed_by"],
                      "notes": clean["notes"], "summary": "บันทึกจากแผนซ่อมบำรุง: " + ", ".join(item_label(k) for k in keys)},
            "line_items": [{"description": item_label(k), "category": ITEM_CATEGORY[k]} for k in keys]}


def clean_reading(data: dict, *, today: date) -> dict:
    vehicle_id = _uuid(data.get("vehicle_id"), "รถ")
    kind = data.get("kind")
    if kind not in ("gps", "odometer"):
        raise InvalidPlan("ชนิดข้อมูลต้องเป็น GPS หรือเลขไมล์")
    end = _date(data.get("end_date"), "วันที่สิ้นสุด" if kind == "gps" else "วันที่อ่านเลขไมล์", today=today)
    km = _int(data.get("km"), "ระยะทาง" if kind == "gps" else "เลขไมล์", allow_blank=False)
    row = {"vehicle_id": vehicle_id, "kind": kind, "end_date": end.isoformat(), "km": km, "notes": _note(data.get("notes")), "start_date": None}
    if kind == "gps":
        start = _date(data.get("start_date"), "วันที่เริ่ม", today=today)
        if start > end:
            raise InvalidPlan("วันที่เริ่มต้องไม่หลังวันที่สิ้นสุด")
        if (end - start).days > 400:
            raise InvalidPlan("ช่วงเวลายาวเกินไป (ไม่เกิน 400 วัน)")
        row["start_date"] = start.isoformat()
    return row


def clean_interval(data: dict) -> dict:
    """A change to the km of one item for a rule set (the months follow from each truck's group)."""
    rule_set = data.get("vehicle_class")
    key = data.get("item_key")
    if rule_set not in RULE_SETS:
        raise InvalidPlan("ชุดกฎต้องเป็นรถเล็กหรือรถใหญ่")
    if DEFAULT_KM[rule_set].get(key) is None:
        raise InvalidPlan("รายการนี้ไม่ได้อยู่ในแผนของรถกลุ่มนี้")
    km = _int(data.get("interval_km"), "ระยะทาง", maximum=1_000_000, allow_blank=False)
    if not km:
        raise InvalidPlan("ระยะทางต้องมากกว่า 0")
    return {"vehicle_class": rule_set, "item_key": key, "interval_km": km, "interval_months": None}


def clean_group(data: dict, *, known: dict) -> dict:
    """A change to a group: the months one base step is worth (or, for a group worked out from driving, the km/day)."""
    code = data.get("code")
    if code not in known:
        raise InvalidPlan("ไม่พบกลุ่มนี้")
    months = _positive(data.get("months_per_step"), "จำนวนเดือน", maximum=60)
    kmpd = _positive(data.get("km_per_day"), "กม./วัน", maximum=2000)
    if months is None and kmpd is None:
        raise InvalidPlan("ใส่จำนวนเดือน หรือกม./วัน อย่างใดอย่างหนึ่ง")
    return {"code": code, "months_per_step": months, "km_per_day": kmpd}


def default_group(code: str) -> Optional[dict]:
    return next((g for g in DEFAULT_GROUPS if g["code"] == code), None)


def group_customised(group: dict) -> bool:
    """True when the months / km per day differ from the built-in values (the settings page offers "ค่าเริ่มต้น")."""
    base = default_group(group["code"])
    if not base:
        return False
    num = lambda x: None if x in (None, "") else float(x)
    return num(group.get("months_per_step")) != num(base["months_per_step"]) or num(group.get("km_per_day")) != num(base["km_per_day"])


def clean_vehicle_groups(data: dict, *, known: dict) -> list[tuple[str, Optional[str]]]:
    """Several trucks moved to other groups at once (the settings page): [(vehicle_id, code or None)]."""
    changes = data.get("changes")
    if not isinstance(changes, list) or not changes:
        raise InvalidPlan("ยังไม่ได้เปลี่ยนกลุ่มของรถคันไหน")
    if len(changes) > 500:
        raise InvalidPlan("เปลี่ยนได้ครั้งละไม่เกิน 500 คัน")
    out = {}
    for c in changes:
        vehicle_id, code = clean_vehicle_group(c if isinstance(c, dict) else {}, known=known)
        out[vehicle_id] = code
    return list(out.items())


def clean_vehicle_group(data: dict, *, known: dict) -> tuple[str, Optional[str]]:
    vehicle_id = _uuid(data.get("vehicle_id"), "รถ")
    code = str(data.get("group_code") or "").strip()
    if code and code not in known:
        raise InvalidPlan("ไม่พบกลุ่มนี้")
    return vehicle_id, (code or None)


# ----------------------------------------------------------------- database
_probe = {"at": 0.0, "ok": False}


def has_v10() -> bool:
    """True once schema_v10.sql AND schema_v11.sql have been run (probed, cached 30 s)."""
    now = time.time()
    if now - _probe["at"] < 30:
        return _probe["ok"]
    try:
        for table, col in (("service_records", "vehicle_id"), ("km_readings", "vehicle_id"), ("service_intervals", "item_key"),
                           ("service_groups", "code"), ("vehicle_plans", "vehicle_id")):
            supabase.select(table, {"select": col, "limit": "1"})
        ok = True
    except supabase.SupabaseError:
        ok = False
    _probe.update(at=now, ok=ok)
    return ok


def _require() -> None:
    if not has_v10():
        raise InvalidPlan(NEEDS_V10)


def options() -> dict:
    return {"ready": has_v10(), "rule_sets": RULE_SETS, "soon_days": _plan_settings()["soon_days"],
            "items": [{"key": k, "label": v[0], "group": v[1]} for k, v in ITEMS.items()]}


_v105 = {"at": 0.0, "ok": False}
_NO_COLUMN = ("42703", "PGRST204", "does not exist")          # PostgREST / Postgres: the column is not there (the schema file not run yet)


def has_v105() -> bool:
    """True once schema_v105.sql has been run: bill_line_items.fluid_action (the owner's เติม / เปลี่ยนใหม่) exists. Probed, a no kept 30 s;
    until then every fluid line goes by the guess and the switch on the bill page cannot be saved.
    Once seen it stays True (a column does not go away). Only "no such column" is a no; any other failure (a 5xx, a time-out) is raised and
    not kept -- read as "not run", it would hide the owner's choices and a bill edited then would send them back empty (review, 29 Nov 2026)."""
    if _v105["ok"]:
        return True
    now = time.time()
    if now - _v105["at"] < 30:
        return False
    try:
        supabase.select("bill_line_items", {"select": "fluid_action", "limit": "1"})
    except supabase.SupabaseError as exc:
        if not any(code in str(exc) for code in _NO_COLUMN):
            raise
        _v105.update(at=now, ok=False)
        return False
    _v105.update(at=now, ok=True)
    return True


def event_select() -> str:
    """The maintenance_events select the plan reads bills with: each line's text, and what tells a top-up from a change."""
    return "id,vehicle_id,event_date,mileage,source,notes,bill_line_items(description,quantity,unit" + (",fluid_action" if has_v105() else "") + ")"


def _bill_events() -> list[dict]:
    return supabase.select_all("maintenance_events", {"select": event_select(), "status": "eq.confirmed", "order": "id.asc"})


def _group(rows: list[dict]) -> dict:
    out: dict = {}
    for r in rows:
        out.setdefault(r["vehicle_id"], []).append(r)
    return out


def _groups() -> dict:
    rows = supabase.select_all("service_groups", {"select": "*", "order": "code.asc"}) if has_v10() else []
    return merge_groups(rows)


def _vehicle_groups() -> dict:
    rows = supabase.select_all("vehicle_plans", {"select": "vehicle_id,group_code", "order": "vehicle_id.asc"}) if has_v10() else []
    return {r["vehicle_id"]: r["group_code"] for r in rows}


def _vehicles(branch: str = "", vehicle_class: str = "", only: Optional[str] = None) -> list[dict]:
    params = {"select": "id,plate_number,vehicle_number,nickname,branch,vehicle_class,make,model,usage,active,odometer_broken" + (",history_current_on" if fleet.has_v32() else ""), "order": "id.asc"}
    if only:
        params["id"] = f"eq.{only}"
    else:
        params["active"] = "eq.true"
    if branch:
        params["branch"] = f"eq.{branch}"
    if vehicle_class:
        params["vehicle_class"] = f"eq.{vehicle_class}"
    return supabase.select_all("vehicles", params)


OIL_KEYS = ("engine_oil",)             # engine oil alone decides (owner, 19 Nov 2026): a late filter on its own (#13) is not an oil change
URGENT_ORDER = {"overdue": 0, "due_est": 1, "check": 2, "soon": 3}


def _urgency(i: dict) -> int:
    return URGENT_ORDER["due_est" if i.get("est_due") else i["state"]]


def priority(r: dict) -> tuple:
    """How urgent a truck is (owner, 19 Nov 2026): engine oil first -- overdue, then due now by the estimate from a fresh reading, then
    read-the-odometer, then soon, the most overdue on top -- then trucks where only other items are due, then the rest. Snoozed items do
    not count, nor do the ones a job that is back did and whose bill is still to come (mark_waiting_bill). (tier, days left)"""
    live = [i for i in r.get("items") or [] if i.get("state") in URGENT_ORDER and not i.get("snoozed_until") and not i.get("waiting_bill")]
    oil = [i for i in live if i["key"] in OIL_KEYS]
    pick = oil or live
    if not pick:
        known = sum((r.get("counts") or {}).get(s, 0) for s in ("overdue", "check", "soon", "ok"))
        return (8 if known else 9, 0)
    worst = min(pick, key=lambda i: (_urgency(i), i.get("days_left") if i.get("days_left") is not None else 0))
    days = worst.get("days_left") if worst.get("days_left") is not None else 0
    return ((0 if oil else 4) + _urgency(worst), days)


def overview(branch: str = "", vehicle_class: str = "", *, today: Optional[date] = None) -> dict:
    """Every active truck with its programme, the trucks that need attention first. `today` is the day to look from
    (the "look ahead" slider passes a later one: nothing is saved, it only shows what would be due then)."""
    real_today = today_th()
    today = today or real_today
    ready = has_v10()
    soon_days, snoozes = _plan_settings()["soon_days"], _snoozes()
    vehicles = _vehicles(branch, vehicle_class)
    records = _group(supabase.select_all("service_records", {"select": "*", "order": "id.asc"})) if ready else {}
    readings = _group(supabase.select_all("km_readings", {"select": "*", "order": "id.asc"})) if ready else {}
    overrides = supabase.select_all("service_intervals", {"select": "*", "order": "item_key.asc"}) if ready else []
    groups, assigned = _groups(), _vehicle_groups()
    events = _bill_events()
    hits, odos = _group(bill_hits(events, _rule_sets(vehicles, groups, assigned))), _group(bill_odometers(events))
    at_shop, in_queue, awaiting = _at_shop(), _in_queue(), _awaiting_bill()
    rows = []
    for v in vehicles:
        group = groups.get(assigned.get(v["id"]))
        plan = vehicle_plan(v, group=group, records=records.get(v["id"], []) + hits.get(v["id"], []), readings=readings.get(v["id"], []) + odos.get(v["id"], []),
                            overrides=overrides, today=today, soon_days=soon_days, snoozes=snoozes.get(v["id"]))
        waiting = mark_waiting_bill(plan, awaiting.get(v["id"]))
        rows.append({**{k: v.get(k) for k in ("id", "plate_number", "vehicle_number", "nickname", "branch", "vehicle_class", "make", "model", "usage", "history_current_on", "odometer_broken")}, **plan,
                     "at_shop": at_shop.get(v["id"]), "in_queue": in_queue.get(v["id"]), "awaiting_bill": waiting})

    def rank(r):
        return (1 if r.get("at_shop") else 0, *priority(r), str(r.get("branch")), _numkey(r.get("vehicle_number")))      # at a shop: last

    for r in rows:
        r["priority"] = list(priority(r))
    rows.sort(key=rank)
    totals = {s: sum(r["counts"][s] for r in rows) for s in ("overdue", "check", "soon", "ok", "unknown")}
    for r in rows:                                      # what waits for its bill is not in the tiles' "N รายการ"
        for i in r["items"]:
            if i.get("waiting_bill"):
                totals[i["state"]] -= 1
    return {"as_of": today.isoformat(), "simulated": today != real_today, "soon_days": soon_days, "ready": ready, "vehicles": rows, "totals": totals,
            "trucks": {"overdue": sum(1 for r in rows if r["counts"]["overdue"]),
                       "check": sum(1 for r in rows if not r["counts"]["overdue"] and r["counts"]["check"]),
                       "soon": sum(1 for r in rows if not r["counts"]["overdue"] and not r["counts"]["check"] and r["counts"]["soon"]),
                       "anomaly": sum(1 for r in rows if r.get("odometer_anomaly")),
                       "no_history": sum(1 for r in rows if r["has_plan"] and r["counts"]["unknown"] == len(r["items"])),
                       "no_group": sum(1 for r in rows if not r["has_plan"])}}


DUE_PREFIX = "ถึงรอบบำรุง:"                # how the job the plan page / the board makes for what is due starts (static/board.js)
WAITING_STATES = ("overdue", "check", "soon", "unknown")


def _squash(text) -> str:
    return re.sub(r"\s+", "", str(text or ""))


def job_item_keys(problems: list, items: list[dict]) -> set:
    """The plan items a job's own words name ("ถึงรอบบำรุง: น้ำมันเครื่อง, กรองน้ำมันเครื่อง") -- piece by piece, and a piece must BE
    one of the truck's item labels (`items`: its plan rows, {key, label}), as "เข้าคิวซ่อม" and the job card's "+ เพิ่ม" write them.
    So "กรองน้ำมันเครื่อง" alone is not an oil change, and neither is a complaint in the driver's words ("น้ำมันเครื่องรั่ว" is a
    leak, not a change): free text is never guessed at."""
    by_label = {_squash(i["label"]): i["key"] for i in items}
    out: set = set()
    for problem in problems:
        for piece in re.split(r"[,\n;]", str(problem or "").replace(DUE_PREFIX, " ")):
            if _squash(piece) in by_label:
                out.add(by_label[_squash(piece)])
    return out


def mark_waiting_bill(plan: dict, job: Optional[dict]) -> Optional[dict]:
    """A truck that is back from its repair but whose bill has not come (the board's "กลับมา": awaiting_bill) -- owner, 22 Dec 2026:
    #48 came back from its oil change and the plan still said "น้ำมันเครื่อง · เลย 185 วัน". Each item that is due and that the job
    names gets waiting_bill=True: shown as "ทำแล้ว รอบิล", not urgent, not reminded. Nothing is recorded as done and no date moves --
    the bill does that when it is saved, and an item the bill does not have is red again; so is everything when the job is closed
    with no bill or cancelled. `job` = {since, by, problems} (_awaiting_bill). -> {since, by, items: [keys]} for the page, or None."""
    items = plan.get("items") or []
    keys = job_item_keys(job["problems"], items) if job else set()
    for i in items:
        i["waiting_bill"] = i["key"] in keys and i.get("state") in WAITING_STATES
    if not job:
        return None
    return {"since": job.get("since"), "by": job.get("by"), "items": [i["key"] for i in items if i["waiting_bill"]]}


def _awaiting_bill(vehicle_id: Optional[str] = None) -> dict:
    """vehicle id -> {since, by, problems} for the trucks with a job that is back and waits for its bill (several jobs: one entry,
    the latest day)."""
    params = {"select": "vehicle_id,problem,fixed_by,fixed_date", "status": "eq.awaiting_bill", "order": "id.asc"}
    if vehicle_id:
        params["vehicle_id"] = f"eq.{vehicle_id}"
    try:
        rows = supabase.select_all("repair_requests", params)
    except supabase.SupabaseError:
        return {}
    out: dict = {}
    for r in rows:
        if not r.get("vehicle_id"):
            continue
        job = out.setdefault(r["vehicle_id"], {"since": None, "by": None, "problems": []})
        job["problems"].append(r.get("problem"))
        if r.get("fixed_date") and (not job["since"] or str(r["fixed_date"]) >= str(job["since"])):
            job["since"], job["by"] = r["fixed_date"], r.get("fixed_by")
    return out


def _at_shop() -> dict:
    """vehicle id -> {shop, since} for the trucks the repair board has at a shop now: their plan can wait until they are back."""
    try:
        rows = supabase.select_all("repair_requests", {"select": "vehicle_id,shop,sent_date", "status": "eq.at_shop", "order": "id.asc"})
    except supabase.SupabaseError:
        return {}
    out: dict = {}
    for r in rows:
        if r.get("vehicle_id") and r["vehicle_id"] not in out:
            out[r["vehicle_id"]] = {"shop": r.get("shop"), "since": r.get("sent_date")}
    return out


def _in_queue() -> dict:
    """vehicle id -> {problem, since} for the trucks waiting on the repair board (รอซ่อม): the plan page shows it instead of a second
    "เข้าคิวซ่อม" (owner, 24 Nov 2026)."""
    try:
        rows = supabase.select_all("repair_requests", {"select": "vehicle_id,problem,request_date", "status": "eq.open", "order": "id.asc"})
    except supabase.SupabaseError:
        return {}
    out: dict = {}
    for r in rows:
        if r.get("vehicle_id") and r["vehicle_id"] not in out:
            out[r["vehicle_id"]] = {"problem": r.get("problem"), "since": r.get("request_date")}
    return out


def _rule_sets(vehicles: list[dict], groups: dict, assigned: dict) -> dict:
    """vehicle id -> its rule set (from its group, else the vehicle class in the roster)."""
    return {v["id"]: (groups.get(assigned.get(v["id"])) or {}).get("rule_set") or v.get("vehicle_class") for v in vehicles}


def _numkey(value) -> tuple:
    m = re.match(r"^\s*(\d+)", str(value or ""))
    return (0, int(m.group(1)), str(value)) if m else (1, 0, str(value or ""))


def set_odometer_broken(vehicle_id: str, broken) -> dict:
    """"ไมล์เสีย": the truck's odometer does not work -- its plan goes by its group's months instead of km."""
    _uuid(vehicle_id, "รถ")
    rows = supabase.update("vehicles", {"id": f"eq.{vehicle_id}"}, {"odometer_broken": bool(broken)})
    if not rows:
        raise NotFound()
    return {"odometer_broken": bool(rows[0].get("odometer_broken"))}


def vehicle_detail(vehicle_id: str, *, today: Optional[date] = None) -> dict:
    real_today = today_th()
    today = today or real_today
    _uuid(vehicle_id, "รถ")
    rows = _vehicles(only=vehicle_id)
    if not rows:
        raise NotFound()
    v = rows[0]
    ready = has_v10()
    records = supabase.select_all("service_records", {"select": "*", "vehicle_id": f"eq.{vehicle_id}", "order": "done_date.desc,id.asc"}) if ready else []
    readings = supabase.select_all("km_readings", {"select": "*", "vehicle_id": f"eq.{vehicle_id}", "order": "end_date.desc,id.asc"}) if ready else []
    overrides = supabase.select_all("service_intervals", {"select": "*", "order": "item_key.asc"}) if ready else []
    events = supabase.select_all("maintenance_events", {"select": event_select(),
                                                        "status": "eq.confirmed", "vehicle_id": f"eq.{vehicle_id}", "order": "id.asc"})
    groups = _groups()
    code = _vehicle_groups().get(vehicle_id)
    rule_set = (groups.get(code) or {}).get("rule_set") or v.get("vehicle_class")
    hits, top_ups = bill_reads(events, {vehicle_id: rule_set})
    plan = vehicle_plan(v, group=groups.get(code), records=records + hits, readings=readings + bill_odometers(events), overrides=overrides, today=today, with_chart=True,
                        soon_days=_plan_settings()["soon_days"], snoozes=_snoozes().get(vehicle_id))
    waiting = mark_waiting_bill(plan, _awaiting_bill(vehicle_id).get(vehicle_id))
    history = [{**r, "label": item_label(r["item_key"], rule_set)} for r in records + hits + top_ups]      # a top-up shows as "เติม", never resets the item
    history += manual_jobs(events, rule_set)                                                                # other jobs done by hand (not plan items)
    try:                                               # the tyre changes too (ยาง section), so the history shows everything done to the truck
        from app import tyres
        if tyres.has_v36():
            history += tyres.history_rows(supabase.select_all("tyres", {"select": "*", "vehicle_id": f"eq.{vehicle_id}", "order": "id.asc"}))
    except supabase.SupabaseError:
        pass
    history = sorted(history, key=lambda r: (str(r["done_date"]), r["item_key"]), reverse=True)
    choices = [{**g, "months": group_months(g)} for g in sorted(groups.values(), key=lambda g: g.get("sort_order", 99))]
    return {"as_of": today.isoformat(), "simulated": today != real_today, "ready": ready, "vehicle": {k: v.get(k) for k in ("id", "plate_number", "vehicle_number", "nickname", "branch", "vehicle_class", "make", "model", "odometer_broken",
                                                                                                       "history_current_on")},
            **plan, "awaiting_bill": waiting, "group_code": code, "groups": choices, "history": history,
            "readings": sorted(readings + bill_reading_rows(events, readings), key=lambda r: str(r.get("end_date")), reverse=True),
            "top_ups": top_up_counts(top_ups, today, rule_set), "leak_days": LEAK_DAYS, "leak_count": LEAK_COUNT}


# ------------------------------------------------- เติม / เปลี่ยนใหม่ on the bill page
NEEDS_V105 = "ต้องรัน schema_v105.sql ใน Supabase ก่อน จึงจะเลือก เติม / เปลี่ยนใหม่ เองได้ (ตอนนี้ใช้การเดาอัตโนมัติ)"


def vehicle_rule_set(vehicle_id: Optional[str]) -> Optional[str]:
    """One truck's rule set (its group's, else its class) -- so a bill page reads its lines as the plan does (a big truck's brake and
    clutch fluid are two items). None when it cannot be told."""
    if not vehicle_id:
        return None
    try:
        rows = supabase.select("vehicles", {"select": "id,vehicle_class", "id": f"eq.{vehicle_id}", "limit": "1"})
        return _rule_sets(rows, _groups(), _vehicle_groups()).get(rows[0]["id"]) if rows else None
    except supabase.SupabaseError:
        logger.exception("service_plan: the rule set of %s", vehicle_id)
        return None


def event_fluids(lines: list[dict], source: Optional[str], *, ready: bool, rule_set: Optional[str] = None) -> dict:
    """What the bill page shows next to each fluid line: {ready, rule, lines: {line id: bill_fluids row}}. `ready` = schema_v105 is in
    (the switch can be saved); `rule_set` = the truck's (vehicle_rule_set), the same reading bill_reads gives the plan."""
    rows = bill_fluids(lines, source, rule_set)
    return {"ready": ready, "rule": FLUID_RULE, "text": FLUID_ACTION_TEXT,
            "lines": {ln["id"]: row for ln, row in zip(lines, rows) if row and ln.get("id")}}


def clean_fluid_action(value) -> Optional[str]:
    if value in (None, "", "auto"):
        return None
    if value not in FLUID_ACTIONS:
        raise InvalidPlan("เลือกได้แค่ เติม หรือ เปลี่ยนใหม่ (หรือให้ระบบเดา)")
    return value


def set_fluid_action(event_id: str, line_id: str, value) -> dict:
    """The owner's เติม / เปลี่ยนใหม่ for one fluid line of a saved bill (None = back to the guess). Returns the bill's fluid lines again
    (one choice can change the guess of the others: an engine oil that becomes a change makes the rest of the bill a change too)."""
    action = clean_fluid_action(value)
    event_id, line_id = _uuid(event_id, "บิล"), _uuid(line_id, "รายการ")
    if not has_v105():
        raise NeedsSchema(NEEDS_V105)
    ev = supabase.select("maintenance_events", {"select": "id,source,vehicle_id", "id": f"eq.{event_id}", "status": "eq.confirmed", "limit": "1"})
    if not ev:
        raise NotFound()
    params = {"select": "id,line_number,description,quantity,unit,fluid_action", "event_id": f"eq.{event_id}", "order": "line_number.asc"}
    lines = supabase.select_all("bill_line_items", params)
    line = next((ln for ln in lines if ln["id"] == line_id), None)
    if not line:
        raise NotFound()
    rule_set = vehicle_rule_set(ev[0].get("vehicle_id"))
    if not fluid_keys(line.get("description"), rule_set):
        raise InvalidPlan("รายการนี้ไม่ใช่น้ำมัน / น้ำยา — ไม่มี เติม / เปลี่ยนใหม่")
    if not supabase.update("bill_line_items", {"id": f"eq.{line_id}", "event_id": f"eq.{event_id}"}, {"fluid_action": action}):
        raise NotFound()
    line["fluid_action"] = action
    return event_fluids(lines, ev[0].get("source"), ready=True, rule_set=rule_set)


def _save_vehicle_group(vehicle_id: str, code: Optional[str]) -> None:
    if code is None:
        supabase.delete("vehicle_plans", {"vehicle_id": f"eq.{vehicle_id}"})
    else:
        supabase.insert("vehicle_plans", [{"vehicle_id": vehicle_id, "group_code": code, "updated_at": datetime.now(timezone.utc).isoformat()}],
                        on_conflict="vehicle_id")


def set_vehicle_group(data: dict) -> dict:
    _require()
    vehicle_id, code = clean_vehicle_group(data, known=_groups())
    if not _vehicles(only=vehicle_id):
        raise InvalidPlan("ไม่พบรถคันนี้")
    _save_vehicle_group(vehicle_id, code)
    return vehicle_detail(vehicle_id)


def set_vehicle_groups(data: dict) -> dict:
    """The settings page: which truck follows which group, several trucks in one save."""
    _require()
    changes = clean_vehicle_groups(data, known=_groups())
    ids = {v["id"] for v in _vehicles()}
    unknown = [vid for vid, _c in changes if vid not in ids]
    if unknown:
        raise InvalidPlan("ไม่พบรถบางคัน (อาจถูกปิดใช้งานไปแล้ว) — โหลดหน้าใหม่แล้วลองอีกครั้ง")
    for vehicle_id, code in changes:
        _save_vehicle_group(vehicle_id, code)
    return settings()


def record_service(data: dict) -> dict:
    """"บันทึกว่าทำแล้ว": saves the items as a repair record done by hand (source 'manual'), the same kind of record as a
    mechanic's own work -- it shows in สมุดงานซ่อม and can be edited or deleted there, and the plan reads it back."""
    clean = clean_service(data, today=today_th())
    if not _vehicles(only=clean["vehicle_id"]):
        raise InvalidPlan("ไม่พบรถคันนี้")
    existing = supabase.select_all("maintenance_events", {"select": event_select(),
                                                          "status": "eq.confirmed", "vehicle_id": f"eq.{clean['vehicle_id']}",
                                                          "event_date": f"eq.{clean['done_date'].isoformat()}", "order": "id.asc"})
    group = _groups().get(_vehicle_groups().get(clean["vehicle_id"])) or {}
    rule_set = group.get("rule_set") or _vehicles(only=clean["vehicle_id"])[0].get("vehicle_class")
    keys = drop_done_already(clean["items"], clean["vehicle_id"], clean["done_date"], bill_hits(existing, {clean["vehicle_id"]: rule_set}))
    if not keys:
        raise InvalidPlan("รายการเหล่านี้ถูกบันทึกไว้แล้วในวันนั้น (ดูในสมุดงานซ่อม)")
    try:
        saved = events.save_event(service_payload(clean, keys), [])
    except events.InvalidEvent as exc:
        raise InvalidPlan(str(exc))
    logsource.invalidate()
    return {"event_id": saved["event_id"], "items": keys}


def add_records(data: dict) -> list[dict]:
    _require()
    rows = clean_records(data, today=today_th())
    if not _vehicles(only=rows[0]["vehicle_id"]):
        raise InvalidPlan("ไม่พบรถคันนี้")
    existing = supabase.select("service_records", {"select": "item_key,done_date", "vehicle_id": f"eq.{rows[0]['vehicle_id']}", "done_date": f"eq.{rows[0]['done_date']}"})
    have = {r["item_key"] for r in existing}
    fresh = [r for r in rows if r["item_key"] not in have]        # a double click must not record the same thing twice
    return supabase.insert("service_records", fresh) if fresh else []


def delete_record(record_id: str) -> None:
    _require()
    _uuid(record_id, "รายการ")
    supabase.delete("service_records", {"id": f"eq.{record_id}"})


def add_reading(data: dict) -> dict:
    _require()
    row = clean_reading(data, today=today_th())
    found = _vehicles(only=row["vehicle_id"])
    if not found:
        raise InvalidPlan("ไม่พบรถคันนี้")
    if row["kind"] == "odometer":                     # the same check as the monthly sheet: lower than the last = a typo or the wrong truck
        day = date.fromisoformat(row["end_date"])      # (owner, 19 Nov 2026: #52's 366,876 landed on #9, read at 608,485 that day)
        prev = supabase.select("km_readings", {"select": "km,end_date", "vehicle_id": f"eq.{row['vehicle_id']}", "kind": "eq.odometer",
                                               "end_date": f"lte.{row['end_date']}", "order": "km.desc", "limit": "1"})
        last = {row["vehicle_id"]: {"date": date.fromisoformat(prev[0]["end_date"]), "km": prev[0]["km"], "label": _truck_label(found[0])}} if prev else {}
        errors = check_bulk_readings([{"vehicle_id": row["vehicle_id"], "km": row["km"]}], last, day)
        if errors:
            raise InvalidPlan(f"{errors[0]} — ใช่รถคันนี้แน่ไหม?")
    return supabase.insert("km_readings", [row])[0]


# ------------------------------------------- "จดเลขไมล์": every truck's odometer typed in one go (monthly, around the 16th)
def check_bulk_readings(rows: list[dict], last: dict, day: date) -> list[str]:
    """The readings typed for many trucks at once, checked against each truck's latest figure {vehicle_id: {date, km, label}}:
    a figure LOWER than the last one is refused (a typo, or the wrong truck). Pure."""
    errors = []
    for r in rows:
        prev = last.get(r["vehicle_id"])
        if prev and prev["date"] <= day and r["km"] < prev["km"]:
            errors.append(f"{prev['label']}: {r['km']:,} น้อยกว่าเลขไมล์ล่าสุด {prev['km']:,} ({prev['date'].isoformat()})")
    return errors


def odometer_sheet() -> dict:
    """Every active truck with its latest odometer figure and what it should read about now (for the page that takes them all)."""
    today = today_th()
    rows = overview(today=today)["vehicles"]
    out = []
    for r in rows:
        odo, kmpd, gps = r.get("odometer"), (r.get("km_per_day") or {}).get("value"), r.get("gps_now")
        expected = None
        if gps:
            expected = gps["km"]
        elif odo and kmpd:
            expected = round(odo["km"] + kmpd * max((today - date.fromisoformat(odo["date"])).days, 0))
        out.append({"id": r["id"], "label": _truck_label(r), "branch": r.get("branch"), "vehicle_class": r.get("vehicle_class"), "usage": r.get("usage"),
                    "odometer": odo, "km_per_day": kmpd, "expected": expected, "odometer_broken": bool(r.get("odometer_broken")), "number": r.get("vehicle_number"),
                    "gps": gps})
    out.sort(key=lambda x: (str(x["branch"] or ""), _numkey(x["number"])))
    return {"today": today.isoformat(), "trucks": out}


def add_readings(data: dict) -> dict:
    """Save many odometer readings at once (all or nothing): {date, readings: [{vehicle_id, km}]}."""
    _require()
    today = today_th()
    day = _date(data.get("date"), "วันที่อ่านเลขไมล์", today=today)
    rows = []
    for r in data.get("readings") or []:
        if r.get("km") in (None, ""):
            continue
        rows.append({"vehicle_id": _uuid(r.get("vehicle_id"), "รถ"), "km": _int(r.get("km"), "เลขไมล์", allow_blank=False)})
    if not rows:
        raise InvalidPlan("ยังไม่ได้ใส่เลขไมล์ของรถคันไหนเลย")
    sheet = {t["id"]: t for t in odometer_sheet()["trucks"]}
    unknown = [r for r in rows if r["vehicle_id"] not in sheet]
    if unknown:
        raise InvalidPlan("มีรถที่ไม่พบในระบบ")
    last = {vid: {"date": date.fromisoformat(t["odometer"]["date"]), "km": t["odometer"]["km"], "label": t["label"]} for vid, t in sheet.items() if t.get("odometer")}
    errors = check_bulk_readings(rows, last, day)
    if errors:
        raise InvalidPlan(" · ".join(errors))
    supabase.insert("km_readings", [{"vehicle_id": r["vehicle_id"], "kind": "odometer", "end_date": day.isoformat(), "km": r["km"], "notes": "จดเลขไมล์ประจำเดือน", "start_date": None}
                                    for r in rows])
    return {"saved": len(rows), **odometer_sheet()}


def delete_reading(reading_id: str) -> None:
    _require()
    _uuid(reading_id, "รายการ")
    supabase.delete("km_readings", {"id": f"eq.{reading_id}"})


def oil_km_for(rule_set: Optional[str], overrides: Optional[list[dict]] = None) -> Optional[int]:
    """Km between two engine-oil changes for a rule set: what the settings page saved, else the default (10,000 small / 20,000 big)."""
    saved = next((o["interval_km"] for o in overrides or [] if o.get("vehicle_class") == rule_set and o.get("item_key") == "engine_oil" and o.get("interval_km")), None)
    return saved or DEFAULT_KM.get(rule_set, {}).get("engine_oil")


_oil_cache: dict = {"at": 0.0, "value": {}}


def oil_km_by_vehicle(vehicles: list[dict]) -> dict:
    """vehicle id -> km to the next oil change, for "the mileage of the next time" on a bill (mileage + this). It is the truck's
    plan group's rule set (so an NLR in a big-truck group gets 20,000 whatever its class says); a truck with no group goes by
    its รถเล็ก / รถใหญ่. Cached 30 s; {} when the plan tables are not there (the page then simply does not suggest)."""
    now = time.time()
    if now - _oil_cache["at"] > 30 or not _oil_cache["value"]:
        try:
            ready = has_v10()
            overrides = supabase.select_all("service_intervals", {"select": "*", "order": "item_key.asc"}) if ready else []
            groups = _groups() if ready else merge_groups(None)
            plans = _vehicle_groups() if ready else {}
        except Exception:
            logger.exception("could not work out the oil intervals")
            return {}
        _oil_cache.update(at=now, value={"overrides": overrides, "groups": groups, "plans": plans})
    cached = _oil_cache["value"]
    out = {}
    for v in vehicles:
        group = cached["groups"].get(cached["plans"].get(v.get("id")))
        rule_set = group["rule_set"] if group else v.get("vehicle_class")
        km = oil_km_for(rule_set, cached["overrides"]) if rule_set in RULE_SETS else None
        if km and v.get("id"):
            out[v["id"]] = km
    return out


def settings() -> dict:
    """The settings page: the groups (months per step, how many trucks) and the km per item for each rule set."""
    ready = has_v10()
    overrides = supabase.select_all("service_intervals", {"select": "*", "order": "item_key.asc"}) if ready else []
    counts: dict = {}
    for code in _vehicle_groups().values():
        counts[code] = counts.get(code, 0) + 1
    def oil_of(g):                                       # the group's engine-oil round: the km (as set for its rule set) and what that is in months
        km = oil_km_for(g["rule_set"], overrides)
        return {"oil_km": km, "oil_months": item_months(km, g) if km else None}

    groups = [{**g, **oil_of(g), "months": group_months(g), "implied_km_per_day": group_km_per_day(g), "trucks": counts.get(g["code"], 0),
               "customised": group_customised(g), "default": {k: (default_group(g["code"]) or {}).get(k) for k in ("months_per_step", "km_per_day")}}
              for g in sorted(_groups().values(), key=lambda g: g.get("sort_order", 99))]
    plans = _vehicle_groups()
    vehicles = [{"id": v["id"], "plate_number": v.get("plate_number"), "vehicle_number": v.get("vehicle_number"), "nickname": v.get("nickname"),
                 "branch": v.get("branch"), "vehicle_class": v.get("vehicle_class"), "group_code": plans.get(v["id"])}
                for v in sorted(_vehicles(), key=lambda v: (v.get("branch") or "", _numkey(v.get("vehicle_number")), v.get("plate_number") or ""))] if ready else []
    return {"ready": ready, "groups": groups, "rule_sets": {r: rule_set_items(r, overrides) for r in RULE_SETS}, "vehicles": vehicles}


def set_interval(data: dict) -> dict:
    _require()
    row = clean_interval(data)
    row["updated_at"] = datetime.now(timezone.utc).isoformat()
    supabase.insert("service_intervals", [row], on_conflict="vehicle_class,item_key")
    return settings()


def reset_interval(vehicle_class: str, item_key: str) -> dict:
    _require()
    supabase.delete("service_intervals", {"vehicle_class": f"eq.{vehicle_class}", "item_key": f"eq.{item_key}"})
    return settings()


def reset_group(code: str) -> dict:
    """Back to the built-in months / km per day of a group."""
    base = default_group(code)
    if not base:
        raise InvalidPlan("ไม่พบกลุ่มนี้")
    return set_group({"code": code, "months_per_step": base["months_per_step"], "km_per_day": base["km_per_day"]})


def set_group(data: dict) -> dict:
    _require()
    row = clean_group(data, known=_groups())
    row["updated_at"] = datetime.now(timezone.utc).isoformat()
    base = _groups()[row["code"]]
    full = {"code": base["code"], "label": base["label"], "rule_set": base["rule_set"], "step_km": base["step_km"],
            "sort_order": base.get("sort_order", 99), **row}
    supabase.insert("service_groups", [full], on_conflict="code")
    return settings()


# ------------------------------------------------------- reminder settings
def _plan_settings() -> dict:
    """soon_days (how many days ahead "coming close" starts), enabled, items (which items are reminded about)."""
    saved: dict = {}
    try:
        saved = mgr.get_settings() if mgr.has_v12() else {}
    except supabase.SupabaseError:
        saved = {}
    try:
        soon = int(saved.get("plan_soon_days", SOON_DAYS))
    except (TypeError, ValueError):
        soon = SOON_DAYS
    items = saved.get("plan_remind_items")
    return {"soon_days": max(1, min(60, soon)), "enabled": bool(saved.get("plan_reminders", True)),
            "items": [k for k in (items if isinstance(items, list) else (DEFAULT_REMIND_ITEMS or list(ITEMS))) if k in ITEMS]}


def reminder_settings() -> dict:
    return {**_plan_settings(), "ready": mgr.has_v12() if supabase.configured() else False,
            "all_items": [{"key": k, "label": v[0]} for k, v in ITEMS.items()]}


def clean_reminder_settings(data: dict) -> dict:
    out: dict = {}
    if "soon_days" in data:
        out["plan_soon_days"] = _positive_int(data["soon_days"], "จำนวนวันที่เริ่มเตือน", 1, 60)
    if "enabled" in data:
        out["plan_reminders"] = bool(data["enabled"])
    if "items" in data:
        items = data["items"]
        if not isinstance(items, list) or any(k not in ITEMS for k in items):
            raise InvalidPlan("รายการที่เตือนไม่ถูกต้อง")
        out["plan_remind_items"] = list(dict.fromkeys(items))
    return out


def _positive_int(value, what: str, low: int, high: int) -> int:
    try:
        n = int(value)
    except (TypeError, ValueError):
        raise InvalidPlan(f"{what}ต้องเป็นตัวเลข")
    if not low <= n <= high:
        raise InvalidPlan(f"{what}ต้องอยู่ระหว่าง {low}-{high}")
    return n


def save_reminder_settings(data: dict) -> dict:
    values = clean_reminder_settings(data)
    try:
        if values:
            mgr.save_settings(values)
    except mgr.InvalidTicket as exc:
        raise InvalidPlan(str(exc))
    return reminder_settings()


def parse_as_of(value, *, today: Optional[date] = None) -> Optional[date]:
    """The day the "look ahead" slider asks about, or None for today. Only the future, a limited way."""
    if value in (None, ""):
        return None
    d = parse_date(value)
    today = today or today_th()
    if d is None or not today <= d <= today + timedelta(days=MAX_AS_OF_DAYS):
        raise InvalidPlan(f"ดูล่วงหน้าได้ไม่เกิน {MAX_AS_OF_DAYS} วัน")
    return None if d == today else d


# --------------------------------------------------------------- snoozing
_probe13 = {"at": 0.0, "ok": False}


def has_v13() -> bool:
    now = time.time()
    if now - _probe13["at"] < 30:
        return _probe13["ok"]
    try:
        supabase.select("service_snoozes", {"select": "vehicle_id", "limit": "1"})
        ok = True
    except supabase.SupabaseError:
        ok = False
    _probe13.update(at=now, ok=ok)
    return ok


def _snoozes() -> dict:
    """vehicle_id -> {item_key -> row}."""
    if not has_v13():
        return {}
    out: dict = {}
    for r in supabase.select_all("service_snoozes", {"select": "*", "order": "vehicle_id.asc,item_key.asc"}):
        out.setdefault(r["vehicle_id"], {})[r["item_key"]] = r
    return out


def clean_snooze(data: dict, *, today: date) -> dict:
    vehicle_id = _uuid(data.get("vehicle_id"), "รถ")
    key = data.get("item_key")
    if key not in ITEMS:
        raise InvalidPlan("ไม่รู้จักรายการ")
    days = _positive_int(data.get("days"), "จำนวนวันที่เลื่อน", 1, MAX_SNOOZE_DAYS)
    return {"vehicle_id": vehicle_id, "item_key": key, "until": (today + timedelta(days=days)).isoformat()}


def snooze(data: dict) -> dict:
    """Do not remind about this item of this truck for the next N days. Applies to its current due date only."""
    if not has_v13():
        raise InvalidPlan(NEEDS_V13)
    row = clean_snooze(data, today=today_th())
    detail = vehicle_detail(row["vehicle_id"])
    item = next((i for i in detail["items"] if i["key"] == row["item_key"]), None)
    if item is None or not item["due_date"]:
        raise InvalidPlan("รายการนี้ยังไม่มีวันครบกำหนด จึงไม่มีอะไรให้เลื่อนเตือน")
    supabase.insert("service_snoozes", [{**row, "for_due": item["due_date"]}], on_conflict="vehicle_id,item_key")
    return vehicle_detail(row["vehicle_id"])


def clear_snooze(vehicle_id: str, item_key: str) -> dict:
    if not has_v13():
        raise InvalidPlan(NEEDS_V13)
    _uuid(vehicle_id, "รถ")
    supabase.delete("service_snoozes", {"vehicle_id": f"eq.{vehicle_id}", "item_key": f"eq.{item_key}"})
    return vehicle_detail(vehicle_id)


# --------------------------------------------------------------- reminders
def _truck_label(r: dict) -> str:
    return " ".join(x for x in (f"#{r['vehicle_number']}" if r.get("vehicle_number") else "", r.get("plate_number") or "") if x) or "รถ"


def collect_reminders(rows: list[dict], today: date, soon_days: int, items: list[str]) -> list[dict]:
    """The items to remind about, from the overview rows. Stages: 'soon' (within `soon_days`), 'due' (today), 'overdue'
    (repeated every OVERDUE_REPEAT_DAYS days). Snoozed items are left out. Each carries a `key` that is unique for that
    stage of that due date (and for the end of a snooze), so a push can be claimed once. An item whose job is back and waits for
    its bill stays in the list with waiting_bill=True -- the repair board's job card lists it -- but it is not counted or reminded
    (live_reminders)."""
    out = []
    for r in rows:
        if not r.get("has_plan"):
            continue
        for it in r["items"]:
            dl = it.get("days_left")
            if it["key"] not in items or it["state"] == "unknown" or dl is None or dl > soon_days or it.get("snoozed_until"):
                continue
            check = it["state"] == "check"
            stage = "soon" if check else "overdue" if dl < 0 else "due" if dl == 0 else "soon"
            suffix = f":s{it['snooze_ended']}" if it.get("snooze_ended") else ""
            tail = f"over{(-dl) // OVERDUE_REPEAT_DAYS}" if stage == "overdue" else stage
            km = it["km_left"] if it.get("km_left") is not None else it.get("est_km_left")
            out.append({"key": f"plan:{r['id']}:{it['key']}:{it['due_date']}:{tail}{suffix}", "stage": stage, "vehicle_id": r["id"], "truck": _truck_label(r),
                        "branch": r.get("branch"), "item_key": it["key"], "label": it["label"], "days_left": dl, "due_date": it["due_date"],
                        "km_left": km, "km_real": it.get("km_left") is not None, "check": check, "waiting_bill": bool(it.get("waiting_bill"))})
    out += _with_the_oil_change(rows, today, soon_days, items, out)
    order = {"overdue": 0, "due": 1, "soon": 2}
    return sorted(out, key=lambda x: (order[x["stage"]], x["days_left"], x["truck"]))


def _with_the_oil_change(rows: list[dict], today: date, soon_days: int, items: list[str], found: list[dict]) -> list[dict]:
    """The goal is that the scheduled items get done WITH an oil change, not on a day of their own. So when a truck's oil change is
    coming up (it is in the reminders), every other item of that truck that would fall due before the NEXT oil change is added to
    its reminders too, marked `together`: do it in the same visit instead of coming back for it. Items already reminded, snoozed
    ones and ones with no starting date are left alone."""
    out = []
    for r in rows:
        if not r.get("has_plan") or "engine_oil" not in items:
            continue
        oil = next((i for i in r["items"] if i["key"] == "engine_oil"), None)
        if not oil or oil["state"] == "unknown" or oil.get("snoozed_until") or oil.get("waiting_bill") or oil.get("days_left") is None or oil["days_left"] > soon_days:
            continue
        kmpd = (r.get("km_per_day") or {}).get("value")
        every = min(oil["interval_km"] / kmpd, (oil.get("cap_months") or 6) * DAYS_PER_MONTH) if r.get("km_first", True) and kmpd and oil.get("interval_km")             else (oil.get("interval_months") or 2) * DAYS_PER_MONTH
        horizon = oil["days_left"] + every                     # the day of the next oil change after this one
        have = {x["item_key"] for x in found if x["vehicle_id"] == r["id"]}
        for it in r["items"]:
            dl = it.get("days_left")
            if it["key"] in have or it["key"] not in items or it["state"] == "unknown" or it.get("snoozed_until") or dl is None or dl <= soon_days or dl > horizon:
                continue
            km = it["km_left"] if it.get("km_left") is not None else it.get("est_km_left")
            out.append({"key": f"plan:{r['id']}:{it['key']}:{it['due_date']}:with-oil", "stage": "soon", "vehicle_id": r["id"], "truck": _truck_label(r),
                        "branch": r.get("branch"), "item_key": it["key"], "label": it["label"], "days_left": dl, "due_date": it["due_date"],
                        "km_left": km, "km_real": it.get("km_left") is not None, "together": True})
    return out


def live_reminders(reminders: list[dict]) -> list[dict]:
    """The reminders that still ask for something: not the items whose job is back and waits for its bill."""
    return [x for x in reminders if not x.get("waiting_bill")]


def _km_text(x: dict) -> str:
    if x["km_left"] is None:
        return ""
    sign = "≈ " if not x["km_real"] else ""
    return f" · เหลือ {sign}{abs(x['km_left']):,} กม." if x["km_left"] >= 0 else f" · เกิน {sign}{abs(x['km_left']):,} กม."


def reminder_text(reminders: list[dict], today: date, soon_days: int) -> str:
    """The reminders as plain text (what the preview under the look-ahead slider shows)."""
    months = ["ม.ค.", "ก.พ.", "มี.ค.", "เม.ย.", "พ.ค.", "มิ.ย.", "ก.ค.", "ส.ค.", "ก.ย.", "ต.ค.", "พ.ย.", "ธ.ค."]
    lines = [f"เตือนรอบซ่อมบำรุงรถ · {today.day} {months[today.month - 1]} {today.year + 543}", ""]
    reminders = live_reminders(reminders)
    for stage, title, phrase in (("due", "ครบกำหนดวันนี้", lambda x: ""), ("overdue", "เลยกำหนดแล้ว", lambda x: f" · เลย {-x['days_left']} วัน"),
                                 ("soon", f"ใกล้ถึงรอบ (ภายใน {soon_days} วัน)", lambda x: f" · อีก {x['days_left']} วัน")):
        rows = [x for x in reminders if x["stage"] == stage]
        if rows:
            lines += [f"{title} ({len(rows)})"] + [f"• {x['truck']} — {x['label']}{' · ถึงเวลาเช็คเลขไมล์' if x.get('check') else phrase(x)}{_km_text(x)}{' · ทำพร้อมน้ำมันเครื่อง' if x.get('together') else ''}" for x in rows] + [""]
    return "\n".join(lines).strip()


def reminder_preview(*, today: Optional[date] = None) -> dict:
    """What the reminders would say for `today` (the look-ahead slider's day): every item in the window, snoozed ones left out."""
    today = today or today_th()
    cfg = _plan_settings()
    rows = overview(today=today)["vehicles"]
    found = collect_reminders(rows, today, cfg["soon_days"], cfg["items"])
    snoozed = [{"truck": _truck_label(r), "label": it["label"], "until": it["snoozed_until"]} for r in rows for it in r["items"]
               if it.get("snoozed_until") and it["key"] in cfg["items"]]
    return {"as_of": today.isoformat(), "soon_days": cfg["soon_days"], "enabled": cfg["enabled"], "items": found, "snoozed": snoozed,
            "never": never_done(rows, cfg["items"]), "text": reminder_text(found, today, cfg["soon_days"]) if live_reminders(found) else ""}


def never_done(rows: list[dict], items: list[str]) -> list[dict]:
    """The items a truck has no record of. `sure` is True on the trucks whose history is complete (the green tick): there, "no record"
    means it was never done, not that the bill is missing. Shown grey beside the reminders; not counted in them. The unsure ones only
    go into a job card's "ถึงรอบบำรุง" dialog (owner, 10 Dec 2026: #6 1ฒถ 2090 had no tick, so its never-recorded items were missing).
    `no_oil` marks a truck with no engine-oil change on record: the rounds start from the oil change, so it often has nothing due and
    the job board showed nothing for it (owner, 17 Dec 2026: #37 81-4648 has bills for its clutch and radiator but no service; he made
    a เช็คระยะ job for it and its card had no list to add from)."""
    return [{"vehicle_id": r["id"], "item_key": it["key"], "label": it["label"], "sure": bool(r.get("history_current_on")),
             "no_oil": all(i["state"] == "unknown" for i in r["items"] if i["key"] == "engine_oil"), "truck": _truck_label(r), "branch": r.get("branch")} for r in rows
            if r.get("has_plan") for it in r["items"] if it["state"] == "unknown" and it["key"] in items]
