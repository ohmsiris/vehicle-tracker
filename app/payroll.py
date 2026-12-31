"""
คำนวณเงินเดือน (#payroll) -- step one: the CHECKLIST of what the pay calculation needs (owner, 26 Nov 2026).

HQ has always worked out everyone's pay; the owner now wants to do it here, following the workbook "แบบคำนวณเงินเดือน (เสนอ).xlsx".
Before any figure is calculated this page answers one question for a pay month (26th - 25th, named by the 25th): for every input of
the calculation and for every person, does IceBox already have this month's own value (ok), only a stand-in -- the figure on HQ's
latest pay sheet, the driver's days for his helper, a loan instalment on schedule but not yet marked "หักแล้ว" -- (carry), or nothing
to go on (miss)? It WRITES NOTHING: every function here only reads. The money itself (owner, 29 Nov 2026: "i want this page to have full
details") is worked out from these cells by app/payroll_money.py -- each person's ค่าแรง ... รับสุทธิ, HQ's two forms with their totals,
the carried สะสม / ค้าง. Nothing is ever locked: the page always works the month out from the latest data, and each form is exported
(the owner's download, app/payroll_export.py) only once nothing of it is undone (export_status); the export records that form's figures
(app/payroll_close.py), and next month's สะสมยกมา starts from them.

Three things the answer never does: call a missing answer "not needed" (a kind of input whose papers are not in carries a `note`
saying it is not known yet), promise a green tick that no upload can give (a kind IceBox cannot hold yet says so in `later`), or count
as "people to pay" someone who left earlier and only waits for savings (summary.left_before).

The owner's decisions of 27 Nov 2026 are built in: the workbook's written rules are "the primary rules for now" and are shown as they are
(RULES_*, the answer's "rules" and each person's "formula"); เบี้ยขยัน goes to drivers only; groups A, B, C are paid on sales AFTER the truck's
fuel, so their trucks' fuel is an input like ทวาย's; สะสม follows HQ's latest sheet (confirmed, no longer a stand-in) while ปกส. waits for him;
สระบุรี OT is cash and stays out of pay; and แก่งคอย is set aside (HOLD_BRANCHES): its people stay listed, but out of every count.

เบิกล่วงหน้า (27 Nov 2026) is read per person from the month's ใบเบิกกลางเดือน in the accounting drop box (inbox_files: the pages the AI read
as an advance list -- never its petty-cash, fuel or cover pages --, lines of account 1500 with the staff code in their text). A person on
a list has the list's amount; a person on no list has 0 only when every list of his branch adds up to the total written on it, agrees
with the cover page's advance total, and every line found its one person -- otherwise HQ's last sheet goes on standing in, and the note
says why. A person with two lines, or whose code was only guessed, is a stand-in to check. Lines that find nobody on the pay list are
returned as "advance_unmatched".

ส่วนกลาง, ความผิด and อุปกรณ์ / อื่นๆ (owner, 28 Nov 2026) come from the same lists' own columns (advance_rows of the page read, app/inbox_ai.py):
ส่วนกลาง and อุปกรณ์ are the sums of the person's rows; ความผิด joins the ใบเตือน and attendance fines in the penalty cell (the same amount as
one of his ใบเตือน or attendance fines of the period is one fine, counted once). Green only when his branch's lists are complete, booked and every page was
read with these columns; a list read before them must be read again (inbox_ai.reread_pages, อ่านหน้านี้ใหม่ on the check page).

วันทำงาน (28 Nov 2026): สระบุรี's staff who are not route drivers take their days from the attendance page (app/attendance.py build_month over
the same scans, with the owner's decision on every flagged day -- count_attendance has the owner's rule); a เด็กรถ keeps his driver's days
until his own flagged days are decided; someone with a second rate who rides with one driver gets his days split into plant and truck days
(truck_days). Route drivers take theirs from ยอดขายรายวัน, แก่งคอย from its work record. The attendance page's ค่าแรงเต็ม + หักเงิน fines
are deducted for everyone it lists, whatever his days come from; a ไม่จ่าย / ครึ่งวัน there for someone whose days come from elsewhere is
said on his days cell (amber), not taken off (owner's review, 28 Nov 2026).

Who is on the list: company-paid people (employees.pay_group <> 'hq') who worked any day of the period, plus people who left earlier
and still have savings to get back (none once the owner ticked them paid back). Rules per person: employee_pay_rules (schema_v93.sql;
v98: the owner's หักสะสม, his คืนสะสม tick and the วันออกรถ dates, set on this page -- app/payroll_rules.py); the daily rate: employee_rates (app/rates.py).

Privacy: pay data rides on a menu and an API prefix of its own ("payroll", /api/payroll). Every select names its columns (SELECTS) --
never "*" on a people table, never a phone number, a bank account, an ID / passport number, a password, a PIN or a token.

The build functions are pure (plain rows in, the answer out) and unit-tested; the loaders at the bottom only read, side by side, each one
guarded so that a source that fails is named in "failed" instead of blanking the page.
"""
import calendar
import copy
import hashlib
import json
import logging
import re
import threading
import time
from datetime import date, datetime, timedelta, timezone
from difflib import SequenceMatcher
from typing import Callable, Optional

import httpx

from app import attendance as att_rules
from app import loans as loan_rules
from app.accounting import period_bounds, period_of
from app.rates import rate_on

logger = logging.getLogger("payroll")

NEEDS = "schema_v93.sql"
CACHE_SECONDS = 60
RETRY_SECONDS = 10                                # an answer with a failed part is kept only this long
MAX_ROWS = 80                                     # lines listed under one kind of input
FOLD = 6                                          # this many people with the very same line become one line ("107 คน")
LOOK_BACK = 5                                     # HQ sheets this many months back can stand in for the deductions
BRANCHES = ["สระบุรี", "แก่งคอย"]
# A branch set aside: its people stay on the list with "hold": true and their cells as they are, but they are in no count, no total, no
# export, their own files are only information and no decision is asked about them. แก่งคอย was set aside on 27 Nov 2026 (the owner would
# fill its OT in himself later); the owner lifted it on 29 Nov 2026 ("ready to do kk now but can we take the dates and OT from the summary
# not the timetable"): its days, OT and ค่าเที่ยว come from its month-end work table only (WORK_BRANCHES). The mechanism stays for later.
HELPER = "เด็กรถ"                                   # the truck helper position (employees.position)
HOLD_BRANCHES: tuple = ()
# the branches whose days, OT hours and ค่าเที่ยว come ONLY from the month-end scan's papers -- never from the fingerprint timetable (even
# when its scans are in) or the trip tables, which are only compared (owner, 29 Nov 2026): a KK-DRV driver's own trip sheet (ใบลงเวลา,
# trip_records) first with the summary (บันทึกการทำงาน, work_records) as its cross-check; everyone else the summary (kk_row)
WORK_BRANCHES = ("แก่งคอย",)
ROUTE_GROUPS = ("DRV-A", "DRV-B", "DRV-C", "DRV-D", "DRV-E")          # สระบุรี route drivers: days and sales come from ยอดขายรายวัน
NO_COMMISSION_GROUPS = ("DRV-F",)                                   # "ไม่มีค่าคอม" (GROUP_RULES)
NET_OF_FUEL_GROUPS = ("DRV-A", "DRV-B", "DRV-C")                      # commission on sales AFTER the truck's fuel (owner, 27 Nov 2026)
FUEL_GROUPS = NET_OF_FUEL_GROUPS + ("DRV-D",)                         # whose truck's fuel the calculation needs (ทวาย: off his ซอง)
DRIVER_GROUPS = ROUTE_GROUPS + ("DRV-F", "KK-DRV")                    # the only people who get เบี้ยขยัน (owner, 27 Nov 2026)
ROUTE_POSITION = "พนักงานขับรถสาย"                                   # the position ยอดขายรายวัน lists (app/driver_days.py POSITION)
# the workbook's groups (sheet กติกา)
GROUP_LABELS = {
    "DRV-A": "พขร. รถหลอดใหญ่ 120/วัน + 5%", "DRV-B": "พขร. หลอด + ซอง (สะอาด)", "DRV-C": "พขร. หลอด + ซอง (สำเริง)",
    "DRV-D": "พขร. ซอง (ทวาย)", "DRV-E": "พขร. รถปลีก-เล็ก 350/วัน + 2%", "DRV-F": "พขร. หน้าโรง (รายวัน)",
    "KK-DRV": "พขร. แก่งคอย (ค่าเที่ยว)", "KK-PROD": "ผลิต แก่งคอย (+OT)", "FAC-COM": "หน้าโรง / แพ็ค (+% ยอดขาย)",
    "DAY": "รายวัน (ผลิต / ช่าง / ออฟฟิศ / อื่นๆ)",
}
GROUP_ORDER = ["DRV-A", "DRV-B", "DRV-C", "DRV-D", "DRV-E", "DRV-F", "FAC-COM", "DAY", "KK-DRV", "KK-PROD"]      # the order the page lists them in
# ---- THE RULES, as data. Workbook "แบบคำนวณเงินเดือน (เสนอ).xlsx", sheets วิธีใช้ and กติกา; the owner on 27 Nov 2026: "keep the rules you wrote
# on the excel template, that's the primary for now; make sure it's visible and intuitive to see". Nothing here calculates: the texts are
# shown (the answer's "rules", each person's "formula") so the owner reads the very rule the next step will apply.
RULES_SOURCE = "แบบคำนวณเงินเดือน · เจ้าของยืนยัน 27/11/2026"
BONUS_BAHT = 1000                                 # เบี้ยขยัน: days worked >= the days of the period, and not withheld
BAG_PRICE = 140                                   # ทวาย: his truck's fuel / 140 = the ซอง taken off before the baht per ซอง
# one line each; {start} {end} {days} {bonus} {bag_price} {kk_rest} are filled in by build_rules
RULES_GENERAL = [
    "งวดเงินเดือน: วันที่ 26 ของเดือนก่อน ถึง 25 ของเดือนนี้ (งวดนี้ {start} ถึง {end} · {days} วัน)",
    # owner, 29 Nov 2026 (the money columns he listed): คืนสะสม is in รวมรับ; app/payroll_money.py works it out this way
    "รวมรับ = ค่าแรง + ค่าคอม + ค่าซอง + OT + ค่าเที่ยว + เบี้ยขยัน + คืนสะสม (ปัดเป็นบาท) · รวมหัก = สะสม + เบิก + เงินกู้/ทำบัตร + ส่วนกลาง"
    " + เงินขาด/ความผิด + อุปกรณ์/อื่นๆ + ปกส. · รับสุทธิ = รวมรับ − รวมหัก",
    "เบี้ยขยัน {bonus} บาท: เฉพาะพนักงานขับรถ เมื่อมาทำงานครบ {days} วันของงวด และไม่ถูกงด",
    "พขร. กลุ่ม A, B, C: หักค่าน้ำมันรถออกจากยอดขายก่อนคิดค่าคอม · ทวาย: ค่าซองคิดจาก จำนวนซอง − ค่าน้ำมัน ÷ {bag_price}",
    "พนักงานผลิตที่ออกรถด้วย (2 อัตรา): วันออกรถอย่างเดียวจ่ายอัตราที่สอง วันทำงานในโรงงานจ่ายอัตราปกติ"
    " · วันออกรถอย่างเดียว = วันที่คนขับที่เขาออกรถด้วยขับรถสายเอง และเขาทำงานไม่ครบกะ (ออกรถแล้วกลับมาทำงานต่อจนครบกะ = วันทำงานในโรงงาน)",
    "OT สระบุรี จ่ายเป็นเงินสดทุกวันจากเงินสดย่อย ไม่รวมในเงินเดือน",
    # owner, 29 Nov 2026: "take the dates and OT from the summary not the timetable" (WORK_BRANCHES)
    # owner, 29 Nov 2026: "data on the smaller pages are usually the correct one" / "kk is different bc we allow for 4 rest days per month"
    # owner, 29 Dec 2026: "refer to the time cards instead of the summary the summary is copied from the timecard"
    "แก่งคอย: วันทำงาน ชม. OT และค่าเที่ยว ตามใบลงเวลา (ไม่ใช้สแกนนิ้ว) · บันทึกการทำงานคัดลอกจากใบลงเวลา ถ้าไม่ตรงกัน จ่ายตามใบลงเวลา"
    " · คนที่ไม่มีใบลงเวลา หรือช่องที่ใบลงเวลาไม่ได้เขียน ใช้บันทึกการทำงาน · OT ชม. × อัตรา OT"
    " · เบี้ยขยัน พขร. แก่งคอย ตามติ๊ก ได้ / ไม่ได้ ในใบลงเวลา ถ้าไม่ได้ติ๊ก ได้เมื่อหยุดไม่เกิน {kk_rest} วันในงวด",
    "วันที่มาสแกนแต่ไม่ได้ทำงาน ไม่จ่าย",
    "สะสม หักตามใบสรุปเงินเดือน HQ ล่าสุด · คนที่ตั้งยอดหักสะสมไว้ในกติกา หักตามที่ตั้งจนครบยอดที่ตั้ง",
    "คืนสะสม: เจ้าของกด คืนในงวดนี้ = จ่ายยอดสะสมยกมาทั้งหมดในงวดนี้ และงวดนั้นไม่หักสะสม (สะสมยกไป 0)"
    " · ไม่คืน (ต้องใส่เหตุผล) = ไม่จ่าย สะสมยกไป 0 เงินสะสมอยู่กับบริษัท · เดือนที่ลาออก ไม่หักสะสม (ตามใบ HQ)"
    " · สะสมยกมา = สะสมยกไปของงวดที่ส่งออกแล้วล่าสุด ถ้ายังไม่มี ใช้ยอดในใบ HQ ล่าสุด · ค้างยกมา / ค้างยกไป ตามตารางเงินกู้",
    # owner, 28 Nov 2026 (count_attendance)
    "วันทำงาน สระบุรี (ไม่ใช่รถสาย) ตามหน้า เวลาทำงาน: ครบกะ / อนุมัติ / เพิ่มเอง = 1 วัน · ครึ่งวัน = 0.5 · ไม่จ่าย = 0 · ค่าแรงเต็ม + หักเงิน = 1 วัน"
    " (เงินที่หักลงช่อง เงินขาด / ความผิด) · ควบกะ = 2 วัน เฉพาะวันที่เจ้าของกด ควบกะ ในหน้าเวลาทำงาน · วันที่ยังไม่ได้ตัดสิน ยังไม่นับ",
]
# one more line while a branch is set aside. Savings owed to someone of that branch who left are money to pay back, not part of what
# is set aside: they stay counted, and the line says so.
RULE_HOLD = "{hold}: เจ้าของจะใส่ OT เองภายหลัง ยังไม่นับในตัวเลขของหน้านี้ (คืนเงินสะสมของคนที่ลาออกยังนับตามปกติ)"
# a group's rule, part by part (what it pays, how). {rate} {pct} {bag} {ot} take the person's own numbers -- or the group's, when
# everyone in it has the same one. Every rule starts with ค่าแรง = days x the daily rate (wage_words). A part that needs a % is left
# out for a person who has none when the group is in OPTIONAL (แพ็ค: "+ % ถ้ามี").
OT_RULE = "ชม. OT × {ot} บาท"
GROUP_RULES = {
    "DRV-A": [("ค่าคอม", "(ยอดขาย − ค่าน้ำมันรถ) × {pct}")],
    "DRV-B": [("ค่าคอม", "(ยอดขายหลอด − ค่าน้ำมันรถ) × {pct}"), ("ค่าซอง", "จำนวนซอง × {bag} บาท")],
    # the workbook writes "ยอดขาย × 3.5%" for C; his ซอง are paid apart (per ซอง) and HQ worked the % out on the หลอด part, which is what the
    # ยอดขาย cell holds -- so the rule says หลอด, as B's does, and build_decisions asks the owner to confirm it
    "DRV-C": [("ค่าคอม", "(ยอดขายหลอด − ค่าน้ำมันรถ) × {pct}"), ("ค่าซอง", "จำนวนซอง × {bag} บาท")],
    "DRV-D": [("ค่าคอม", "ยอดขายหลอด × {pct}"), ("ค่าซอง", "(จำนวนซอง − ค่าน้ำมัน ÷ " + str(BAG_PRICE) + ") × {bag} บาท")],
    "DRV-E": [("ค่าคอม", "ยอดขาย × {pct}")],
    "DRV-F": [("", "ไม่มีค่าคอม")],
    "KK-DRV": [("ค่าเที่ยว", "กรอกเอง")],
    "KK-PROD": [("OT", OT_RULE)],
    "FAC-COM": [("ค่าคอม", "ยอดขาย × {pct}")],
    "DAY": [],
}
OPTIONAL = {"FAC-COM": "(+ % ของยอดขาย ถ้ามี)"}
# the workbook's own numbers (sheet กติกา), used for a group nobody on the list is in
# หักสะสม a month and the savings it stops at: drivers (DRIVER_GROUPS, both branches) / everyone else. HQ's sheets to 10/2026 and every
# new hire the owner set since; checked on the December 2026 sheets, 31 Dec 2026: 12 drivers save 1,000, 44 others 500 (savings_usual)
SAVINGS_USUAL = {"drivers": (1000, 20000), "others": (500, 10000)}
GROUP_DEFAULTS = {"DRV-A": {"rate": 120, "pct": 5}, "DRV-B": {"rate": 120, "pct": 5, "bag": 10}, "DRV-C": {"rate": 203, "pct": 3.5, "bag": 3},
                  "DRV-D": {"rate": 368, "pct": 2, "bag": 3}, "DRV-E": {"rate": 350, "pct": 2}, "KK-PROD": {"ot": 40}}
# one per input of the calculation, in the workbook's column order (sheet คำนวณ: F วันทำงาน, G ยอดขาย, H ซอง, I น้ำมัน, J OT, K ค่าเที่ยว,
# L งดเบี้ยขยัน ... X สะสม, Y เบิก, Z เงินกู้ + AB ทำบัตร, AA ส่วนกลาง, AC เงินขาด / ความผิด, AD อุปกรณ์ / อื่นๆ, AE ปกส., AH คืนเงินสะสม):
# key, title, short title, where it comes from, where to fix it (link, label), and `later` -- what IceBox cannot hold yet, so no upload
# or button on this page can turn the line green (the next step of this job)
KINDS = [
    ("group", "กลุ่มคิดเงิน", "กลุ่ม", "กติกาคิดเงินรายคน (จากแผ่น อัตรา ของแบบคำนวณ)", None, None, ""),
    ("rate", "อัตรา/วัน", "อัตรา", "ค่าแรงต่อวัน ในหน้า รายชื่อพนักงาน", "#employees", "รายชื่อพนักงาน", ""),
    ("days", "วันทำงาน", "วัน", "รถสาย: ยอดขายรายวัน · สระบุรี คนอื่น: เวลาทำงาน (สแกนนิ้ว + การตัดสินของเจ้าของ) · เด็กรถ: ตามคนขับจนกว่าวันของตัวเองจะตัดสินครบ"
     " · แก่งคอย: ใบลงเวลา (คนที่ไม่มีใบ: บันทึกการทำงาน)", "#attendance", "เวลาทำงาน", ""),
    ("sales", "ยอดขาย", "ยอดขาย", "รถสาย: ยอดขายรายวัน (เงินที่ได้ของวันที่ขับเอง)", "#driver-days", "ยอดขายรายวัน", ""),
    ("bags", "จำนวนซอง", "ซอง", "รถสาย: ยอดขายรายวัน (จำนวนซองของวันที่ขับเอง)", "#driver-days", "ยอดขายรายวัน", ""),
    ("fuel", "ค่าน้ำมัน", "น้ำมัน", "ใบแจ้งหนี้บัตรน้ำมัน + น้ำมันเงินสด ของรถสาย กลุ่ม A, B, C และทวาย", "#accounts-in", "ลงข้อมูล / แนบไฟล์", ""),
    ("ot", "ชม. OT", "OT", "แก่งคอย: ใบลงเวลา (คนที่ไม่มีใบ หรือไม่ได้เขียน: บันทึกการทำงาน)", "#accounts-in", "ลงข้อมูล / แนบไฟล์", ""),
    ("trip", "ค่าเที่ยว", "เที่ยว", "แก่งคอย: ใบลงเวลา (คนที่ไม่มีใบ หรือไม่ได้เขียน: บันทึกการทำงาน)", "#accounts-in", "ลงข้อมูล / แนบไฟล์", ""),
    ("nobonus", "งดเบี้ยขยัน", "งดเบี้ย", "เจ้าของงดรายคน: ติ๊ก งดเบี้ยขยันงวดนี้ ใน แก้กติกาคิดเงินของคนนี้ (คนขับเท่านั้น) · ไม่ติ๊ก = ไม่งด", None, None, ""),
    ("savings", "สะสม", "สะสม", "ใบสรุปเงินเดือน HQ ล่าสุด (เจ้าของยืนยัน 27/11/2026: หักตามใบ HQ) · หรือยอดที่ตั้งไว้ในกติกาของคนนี้", None, None, ""),
    # เบิกล่วงหน้า (owner, 7 Dec 2026): the sheets on หน้าเบิกกลางเดือน first -- สระบุรี's drivers' as it stands, its FOH one once confirmed,
    # แก่งคอย's as it stands (owner, 8 Dec 2026); the drop box's list cross-checks them (and is the source of a form with no such sheet)
    ("advance", "เบิกล่วงหน้า", "เบิก", "หน้าเบิกกลางเดือน ของสระบุรี (ใบคนขับตามที่ติ๊กไว้ · ใบช่าง / ออฟฟิศ / ฝ่ายผลิตเมื่อยืนยันแล้ว) และแก่งคอย"
     " (ตามที่ติ๊กไว้) · ใบเบิกกลางเดือน"
     "ในกล่องรับไฟล์ (อ่านรายคน) ใช้ตรวจเทียบ และใช้แทนเมื่อยังไม่มีใบในหน้าเบิกกลางเดือน · ถ้ายังไม่มีทั้งสองอย่าง ใช้ยอดจากใบ HQ ล่าสุดแทน",
     "#accounts-in", "ลงข้อมูล / แนบไฟล์", ""),
    ("loan", "เงินกู้ / ทำบัตร", "กู้", "เงินกู้ในระบบ (ตารางผ่อนของเดือนนี้)", "#loans", "เงินกู้", ""),
    # ส่วนกลาง / ความผิด / อุปกรณ์ (owner, 28 Nov 2026): the deduction columns of the mid-month list, read per person by the drop box
    ("common", "ส่วนกลาง", "ส่วนกลาง", "ช่องส่วนกลางในใบเบิกกลางเดือน (กล่องรับไฟล์ อ่านรายคน)", "#accounts-in", "ลงข้อมูล / แนบไฟล์", ""),
    ("penalty", "เงินขาด / ความผิด", "ปรับ", "ใบเตือนที่มีค่าปรับ ลงวันที่ในงวด · ช่องความผิดในใบเบิกกลางเดือน (ยอดเดียวกันของคนเดียวกัน นับครั้งเดียว)",
     "#documents", "ใบเตือน / บันทึกข้อความ", "เงินขาดของคนขับ: ยังไม่มีที่ลงในระบบ"),
    ("other", "อุปกรณ์ / อื่นๆ", "อื่นๆ", "ช่องอุปกรณ์ / อื่นๆ ในใบเบิกกลางเดือน (กล่องรับไฟล์ อ่านรายคน)", "#accounts-in", "ลงข้อมูล / แนบไฟล์",
     "ที่เขียนในเอกสารสิ้นเดือน: ยังไม่มีที่ลงในระบบ"),
    ("sso", "ปกส.", "ปกส.", "รายชื่อประกันสังคม (สปส.1-10)", None, None, "ตามรายชื่อ สปส.1-10 ที่เจ้าของส่งมา · คนที่ไม่มีในรายชื่อ ใช้ยอดจากใบ HQ ล่าสุดแทน (รอเจ้าของตรวจ)"),
    ("refund", "คืนเงินสะสม", "คืนสะสม", "ยอดสะสมยกไปในใบ HQ ล่าสุด ของคนที่ลาออก · เจ้าของกด คืนในงวดนี้ / คืนแล้ว / ไม่คืน (ใส่เหตุผล)", None, None, ""),
]
KEYS = [k[0] for k in KINDS]
TITLES = {k[0]: k[1] for k in KINDS}
TITLES_SOURCE = {k[0]: k[3] for k in KINDS}
# key, the code prefix of the people in the file, title, the branch the file is about
SCAN_GROUPS = [("scan_sb_pd", "SB-PD", "ไฟล์สแกนนิ้ว สระบุรี คนขับ (SB-PD)", "สระบุรี"), ("scan_sb_fr", "SB-FR", "ไฟล์สแกนนิ้ว สระบุรี โรงงาน (SB-FR)", "สระบุรี"),
               ("scan_kk", "SB-KK", "ไฟล์สแกนนิ้ว แก่งคอย (SB-KK)", "แก่งคอย")]
STATIONS = {"bangchak": "บางจาก", "pt": "PT"}
# บางจาก comes through the drop box as one file per station (app/inbox_r_fuel.py BC_STATIONS), booked "fuel:bangchak:<month>:<station>:<plate>";
# the older scripts booked both stations as one entry per plate, "fuel:bangchak:<month>:<plate>". An estimate is "...:est-<plate>".
# A Reader workbook may hold several stations (Nov 2026: NM + ห้วยบง in one file): still one key per station, so nothing changes here.
BANGCHAK_STATIONS = ("NM", "ห้วยบง", "แก่งคอย")
BANGCHAK_LEGACY = ("NM", "ห้วยบง")                # what one of the older combined entries stands for
# who waits for each station's statement: a station not named here is waited for by EVERY truck -- Kaeng Khoi's trucks fill at NM
# and ห้วยบง too (Nov 2026: 1ฒบ 6252, 1ฒบ 6248, ...), so a missing NM / ห้วยบง file must hold their fuel cell as well. Only แก่งคอย, which
# only Kaeng Khoi's trucks use, is waited for by แก่งคอย's trucks alone (same as inbox_r_fuel.BC_TRUCKS).
BANGCHAK_BRANCH = {"แก่งคอย": "แก่งคอย"}
BANGCHAK_FROM = {"แก่งคอย": "2026-11"}            # the first month a station has a statement (Kaeng Khoi's trucks moved to บางจาก then)
ESTIMATE = "est-"
# a stand-in's fills (owner, 28 Nov 2026): when someone drives a route in place of its own driver, that day's fuel is free -- it never
# comes off anyone's commission -- but it is still the route's (accounting, กำไรต่อคัน). The drop box books บางจาก's as the plate's own
# second entry "...:<station>:<plate>:sub" (app/inbox_r_fuel.STAND_IN); cash fuel by who took the money and the สำรองขับ days.
STAND_IN = "sub"
HALVES = (1, 2)                                   # cash fuel comes in two halves of the pay month: 26th - 10th, 11th - 25th
WAITING = ("read", "needs_choice", "needs_ai", "ai_running")          # a drop-box file nobody has finished yet (schema_v92.sql)
NO_TABLE = ("PGRST205", "42P01", "HTTP 404")      # what PostgREST says when a table is not there
NO_COLUMN = ("42703", "PGRST204")                 # ... and when a column is not there (a schema file not run yet)

# every column this page reads, table by table (tests check: no "*", nothing private)
SELECTS = {
    # shift_start / shift_end: a worker's own shift time, which the attendance page pairs his scans around (app/attendance.py build_month)
    "employees": "id,code,full_name,nickname,branch,position,status,start_date,end_date,pay_group,probation_end,shift_start,shift_end",
    # savings_* / truck_days (schema_v98, owner 29 Nov 2026): the owner's own สะสม per person, his decision on a leaver's savings, the
    # truck-only dates of someone with a second rate who rides with no one driver
    # paid_by (bank / cash, schema_v96 by migration 28 Nov 2026) and bonus_off (งดเบี้ยขยัน per pay month, schema_v99, owner 29 Nov 2026):
    # the money of the page. The account number itself (bank_account) is NEVER read here: only the owner's export may read it.
    # savings_refund_note (schema_v102, owner 29 Nov 2026): why a leaver's savings are not paid back (savings_refund 'withheld', ไม่คืน)
    "employee_pay_rules": "employee_id,pay_group,commission_pct,bag_rate,ot_rate,ot_auto_hours,bonus,rate2,rides_with,route_until,sso,sso_source,"
                          "savings_amount,savings_cap,savings_refund,savings_refund_month,savings_refund_on,truck_days,paid_by,bonus_off,savings_refund_note,"
                          "no_work,pay_hold",
    # no_work (schema_v147, owner 29 Dec 2026): the pay months he pressed ไม่ได้ทำงานเลยงวดนี้ for; pay_hold (schema_v150, same day): the
    # pay months he pressed ระงับการจ่าย for, with his reason
    "employee_pay_rules_v147": "employee_id,pay_group,commission_pct,bag_rate,ot_rate,ot_auto_hours,bonus,rate2,rides_with,route_until,sso,sso_source,"
                               "savings_amount,savings_cap,savings_refund,savings_refund_month,savings_refund_on,truck_days,paid_by,bonus_off,"
                               "savings_refund_note,no_work",
    "employee_pay_rules_v102": "employee_id,pay_group,commission_pct,bag_rate,ot_rate,ot_auto_hours,bonus,rate2,rides_with,route_until,sso,sso_source,"
                               "savings_amount,savings_cap,savings_refund,savings_refund_month,savings_refund_on,truck_days,paid_by,bonus_off,"
                               "savings_refund_note",
    # the same before schema_v102.sql (no savings_refund_note), before schema_v99.sql (no bonus_off), before paid_by, and before
    # schema_v98.sql: the page keeps working on what is there
    "employee_pay_rules_v99": "employee_id,pay_group,commission_pct,bag_rate,ot_rate,ot_auto_hours,bonus,rate2,rides_with,route_until,sso,sso_source,"
                              "savings_amount,savings_cap,savings_refund,savings_refund_month,savings_refund_on,truck_days,paid_by,bonus_off",
    "employee_pay_rules_v96": "employee_id,pay_group,commission_pct,bag_rate,ot_rate,ot_auto_hours,bonus,rate2,rides_with,route_until,sso,sso_source,"
                              "savings_amount,savings_cap,savings_refund,savings_refund_month,savings_refund_on,truck_days,paid_by",
    "employee_pay_rules_v98": "employee_id,pay_group,commission_pct,bag_rate,ot_rate,ot_auto_hours,bonus,rate2,rides_with,route_until,sso,sso_source,"
                              "savings_amount,savings_cap,savings_refund,savings_refund_month,savings_refund_on,truck_days",
    "employee_pay_rules_v94": "employee_id,pay_group,commission_pct,bag_rate,ot_rate,ot_auto_hours,bonus,rate2,rides_with,route_until,sso,sso_source",
    "employee_rates": "id,employee_id,daily_rate,effective_from,kind,review,review_note",
    # pct: the % HQ paid on sales (แก่งคอย's SB-KK004: 2% of 157,130 = 3,143 in 10/2026), the stand-in for a rule that has none
    # grp: which of HQ's sheets the row is on (drivers / factory / kk) -- the months each sheet covers (savings_bf, SB-KK061)
    "pay_prev": "month,code,employee_id,grp,parts,deductions,refund,flags,sales:details->sales,pct:details->commission_pct,savings_balance:details->savings_balance,"
                "loan_before:details->loan_before,loan_after:details->loan_after",
    # ส่งออกแล้ว (schema_v99.sql's tables, owner 29 Nov 2026): which forms of which months were exported, and those figures' lines
    # (สะสมยกไป carries over)
    "pay_closings": "month,status,closed_at,closed_by,fingerprint,exports:answer->exports",
    "pay_closing_lines": "month,employee_id,code,form,held,savings,refund,save_bf,save_cf",
    "pay_forms": "form",                          # schema_v103: the form keys an export may be recorded under (kk: แก่งคอย's one form)
    # exporting a form again keeps the figures exported before whole (pay_closing_archive); no account number is in either table
    "pay_closing_full": "month,status,closed_at,closed_by,fingerprint,totals,open_items,answer,history",
    "pay_closing_archive_lines": "month,employee_id,code,form,branch,pay_group,held,left_before,state,days,wage,commission,bag,ot,trip,bonus,extra,"
                                 "refund,income,savings,advance,loan,loan_card,common,penalty,other,sso,deductions,net,save_bf,save_cf,owe_bf,owe_cf,paid_by",
    "pay_old": "month,code,employee_id,grp,refund,flags,savings_balance:details->savings_balance,bag:parts->bag,other:parts->other",
    "route_driver_days": "employee_id,day,qty,money,spare,money_parts",
    "route_driver_settings": "employee_id,money_split",
    "attendance_punches": "employee_id,punched_at",
    "attendance_reviews": "employee_id,work_date,decision,deduct_amount,note,manual",
    # the LINE group's post times (app/line_shift.py load): who is who, and when they posted -- never what they wrote
    "line_people": "user_id,employee_id,counts",
    "line_messages": "user_id,event_at,received_at,source_type,event_type",
    "truck_plant": "employee_id,truck_plant",                     # the timetable's ไม่ใช่วันเด็กรถ answers (schema_v101.sql)
    "attendance_uploads": "id,filename,period_start,period_end,unknown_codes,created_at",
    "employee_loans": "id,employee_id,kind,amount,loan_date,reason,repay_mode,repay_amount,repay_months,repay_percent,schedule,first_month,status",
    "employee_loan_entries": "id,loan_id,entry_date,kind,amount,pay_month,created_at",
    "acc_entries": "id,source_id,lines:acc_lines(vehicle_id,credit)",
    "cash_fuel_lines": "id,batch,day,amount,counted,dup_of,vehicle_id,driver_name,page_id,page:cash_fuel_pages(confirmed)",
    "vehicles": "id,vehicle_number,plate_number,vehicle_class,branch,usage,main_driver_id,active",
    "drivers": "id,name",
    "fin_trip_tables": "id,employee_code,written_total,computed_total",
    "acc_docs": "batch,feed,branch,kind,page",
    "inbox_files": "id,kind,status,month,branches",
    # the scans that were read: their pages as the AI read them, for the mid-month advance lists (nothing else of the preview)
    "advance_files": "id,file_name,kind,status,month,branches,uploaded_at,booked_at,half:preview->half,pages:preview->ai_pages,"
                     "row_edits:preview->line_edits->rows,work_edits:preview->line_edits->work,papers:preview->papers",
    # deduct: หักในงวด, the pay round the owner chose for the fine (YYYY-MM; none = the round of the letter's date; 27 Dec 2026)
    "employee_documents": "id,employee_id,doc_date,status,penalty:content->penalty_amount,offence:content->offence_date,"
                          "deduct:content->deduct_month",
    # เบิกกลางเดือน (schema_v112.sql, owner 7 Dec 2026): the sheets of the month and who is on them, with the amount (and whether it is
    # still to be checked) only
    "advance_sheets": "id,branch,form,status,confirmed_by,confirmed_at",
    "advance_rows": "id,sheet_id,employee_id,code,name,amount,unsure,paper_ok",
    "advance_rows_v112": "id,sheet_id,employee_id,code,name,amount,unsure",              # before schema_v148.sql (ได้รับจริง)
}


SSO_BY_OWNER = "เจ้าของแก้ในหน้าคำนวณเงินเดือน"   # sso_source of a ปกส. the owner set on the pay page (app/payroll_rules.py)


class PayrollError(ValueError):
    """Refused, with a message shown as it is."""


class PayrollConflict(PayrollError):
    """Refused with 409: an export of figures the owner did not see (they changed since his page was read), or of a form that is not
    ready. status = the form's export_status as it is now (the page shows its undone list)."""

    def __init__(self, message: str, status: Optional[dict] = None):
        super().__init__(message)
        self.status = status


# the export record (owner, 29 Nov 2026): what the closings read gives when schema_v99.sql has not been run (no table): nothing was
# exported, and the export status says the file is to be run first
ABSENT = "absent"
NEEDS_CLOSE = "schema_v99.sql"
NEEDS_KK = "schema_v103.sql"                      # pay_closing_lines.form takes kk (แก่งคอย's one form) once it is in
NEED_KK_WORDS = f"ต้องรัน {NEEDS_KK} ก่อน — ส่งออกเงินเดือน แก่งคอย ได้หลังรันไฟล์นี้ใน Supabase"


# --------------------------------------------------------------------------------------------- small pure helpers
def _d(v) -> Optional[date]:
    if isinstance(v, date):
        return v
    try:
        return date.fromisoformat(str(v)[:10]) if v else None
    except ValueError:
        return None


def _f(v) -> float:
    try:
        return float(v or 0)
    except (TypeError, ValueError):
        return 0.0


def _amount(v) -> Optional[float]:
    """A baht figure as a paper's reader gives it: a number, or text with commas and spaces ("3,000", " 6 000 ") -- None when there is
    none or it cannot be read as a number (never a silent 0)."""
    if v is None or isinstance(v, bool):
        return None
    if isinstance(v, (int, float)):
        return float(v)
    try:
        return float(re.sub(r"[,\s]", "", str(v)))
    except ValueError:
        return None


def dmy(d: date) -> str:
    return f"{d.day:02d}/{d.month:02d}/{d.year}"


def dm(d: date) -> str:
    return f"{d.day:02d}/{d.month:02d}"


def my(month: str) -> str:
    """ "2026-10" -> "10/2026" """
    return f"{month[5:7]}/{month[:4]}"


def money(n) -> str:
    n = round(_f(n), 2)
    return f"{n:,.0f}" if n == int(n) else f"{n:,.2f}"


def num(n) -> str:
    """A rate, a % or a baht-per-ซอง inside a formula: 5.0 -> "5", 3.5 -> "3.5", 1000 -> "1,000"."""
    n = round(_f(n), 2)
    return f"{n:,.0f}" if n == int(n) else f"{n:,.2f}".rstrip("0")


def held(branch) -> bool:
    return branch in HOLD_BRANCHES


def hold_words() -> str:
    """ "แก่งคอยพักไว้ก่อน" -- how a line about a branch that is set aside starts."""
    return ", ".join(HOLD_BRANCHES) + "พักไว้ก่อน"


def runs(days: list[date]) -> str:
    """Dates in a tight place: three or more in a row become a range -- "22/11-25/11"; fewer are listed -- "24/11, 25/11"."""
    out, days = [], sorted(set(days))
    i = 0
    while i < len(days):
        j = i
        while j + 1 < len(days) and (days[j + 1] - days[j]).days == 1:
            j += 1
        out += [f"{dm(days[i])}-{dm(days[j])}"] if j - i >= 2 else [dm(d) for d in days[i:j + 1]]
        i = j + 1
    return ", ".join(out)


def _norm(name) -> str:
    return re.sub(r"\s+", " ", str(name or "")).strip()


def who(e: dict) -> str:
    """A person as the page writes them: "SB-PD014 ศุภกร ... (ไมค์)" -- the nickname only when it says more than the name."""
    name, nick = _norm(e.get("full_name") or e.get("name")), _norm(e.get("nickname"))
    return f"{e.get('code') or ''} {name}".strip() + (f" ({nick})" if nick and nick != name.split(" ")[0] else "")


def truck_label(v: dict) -> str:
    """ "#27 84-2682 รถใหญ่ สระบุรี" -- the plate once, for a truck whose fleet number IS its plate ("83-2919 รถใหญ่ สระบุรี")."""
    number, plate = _norm(v.get("vehicle_number")), _norm(v.get("plate_number"))
    return " ".join(str(x) for x in (f"#{number}" if number and number != plate else "", plate, v.get("vehicle_class"), v.get("branch")) if x)


def cell(state: str = "na", value=None, text: str = "", note: str = "") -> dict:
    return {"state": state, "value": value, "text": text, "note": note}


NA = cell()


# --------------------------------------------------------------------------------------------- the pay month (pure)
def parse_month(value) -> str:
    m = str(value or "").strip()
    if not re.fullmatch(r"20\d\d-(0[1-9]|1[0-2])", m):
        raise PayrollError("เดือนไม่ถูกต้อง (ใช้ ค.ศ. เช่น 2026-11)")
    return m


def running_month(today: date) -> str:
    return period_of(today)["month"]


def default_month(today: date) -> str:
    """The pay month to open on: the one that contains (today - 6 days) -- for the first days after the 25th that is the month that
    just closed (26/11/2026 -> 2026-11), the one being paid; from the 2nd on, the running one."""
    return period_of(today - timedelta(days=6))["month"]


def add_month(month: str, n: int) -> str:
    t = int(month[:4]) * 12 + int(month[5:7]) - 1 + n
    return f"{t // 12:04d}-{t % 12 + 1:02d}"


def months(today: date, count: int = 12) -> list[str]:
    """The running pay month and the `count` before it, newest first."""
    run = running_month(today)
    return [add_month(run, -i) for i in range(count + 1)]


# --------------------------------------------------------------------------------------------- who is on the list (pure)
def _said_refund(row: dict) -> bool:
    """HQ's sheet reader flagged the row's extra money as savings paid back (it sits in ซอง% / other, not in the refund column)."""
    return any("savings refund" in str(f) or "คืนสะสม" in str(f) or "คืนสะม" in str(f) for f in row.get("flags") or [])


def savings_owed(rows: list[dict]) -> Optional[dict]:
    """From a person's HQ pay rows: the latest savings balance HQ printed, and whether it was paid back on that sheet or a later one.
    {balance, month, refunded, unsure, last, said} -- None when no row carries a balance.
    Paid back = the refund column, or extra money (ซอง% / other) of at least the balance on a row the reader flagged as a savings
    refund (SB-PD046, 08/2026: 12,000 in ซอง% set off against his loan). unsure = a later sheet printed no balance and shows no
    refund either: the amount is then only the last one printed, to be checked, never a firm debt. said = HQ's own note about it."""
    rows = sorted(rows, key=lambda r: str(r.get("month") or ""), reverse=True)
    known = next((r for r in rows if r.get("savings_balance") is not None), None)
    if not known:
        return None
    balance = round(_f(known["savings_balance"]), 2)
    since = [r for r in rows if str(r.get("month") or "") >= str(known["month"])]
    refunded = any(_f(r.get("refund")) > 0 or (balance > 0 and _said_refund(r) and _f(r.get("bag")) + _f(r.get("other")) >= balance) for r in since)
    said = next((re.sub(r"^หมายเหตุในชื่อ:\s*", "", str(f)) for r in since for f in r.get("flags") or [] if str(f).startswith("หมายเหตุในชื่อ") and "สะสม" in str(f)), "")
    return {"balance": balance, "month": known["month"], "refunded": refunded, "unsure": not refunded and rows[0] is not known,
            "last": rows[0].get("month"), "said": said}


REFUND_KINDS = ("pay", "paid", "withheld")       # คืนในงวดนี้ / คืนแล้ว / ไม่คืน (employee_pay_rules.savings_refund)


def refund_decision(rule: Optional[dict], month: str) -> Optional[dict]:
    """The owner's tick on a leaver's savings (owner, 29 Nov 2026: "cant tick คืนสะสม"), as it stands for the pay month `month`:
    {kind: pay | paid | withheld, month, on, late, note} or None. pay = paid back in the payroll of savings_refund_month; once that month
    is behind, it WAS paid then (kind paid, late). paid = paid back outside payroll. withheld = NOT paid back (owner, 29 Nov 2026, on
    SB-FR081: "ไม่คืน โกงน้ำแข็งบริษัท"): the money stays with the company, note = the owner's reason (savings_refund_note, schema_v102);
    once its month is behind (late) he is settled like someone paid back. A decision made for a later month says nothing of an
    earlier one (he was still owed then). on = the day the owner ticked it."""
    rule = rule or {}
    kind, made = rule.get("savings_refund"), str(rule.get("savings_refund_month") or "")
    if kind not in REFUND_KINDS or (made and month < made):
        return None
    late = kind in ("pay", "withheld") and bool(made) and made < month
    out = {"kind": "paid" if late and kind == "pay" else kind, "month": made or month, "on": _d(rule.get("savings_refund_on")), "late": late}
    if kind == "withheld":
        out["note"] = _norm(rule.get("savings_refund_note"))
    return out


def refund_later(rule: Optional[dict], month: str) -> Optional[str]:
    """The later pay month the owner chose to pay a leaver's savings back in, seen from the pay month `month`; None = no such choice
    (29 Dec 2026, SB-FR029: left 25/12, "return 1/2/70" = the pay of 01/2570 -- December waited for a choice already made). Only คืน
    ("pay"): nothing is paid now and the savings are carried on."""
    rule = rule or {}
    made = str(rule.get("savings_refund_month") or "")
    return made if rule.get("savings_refund") == "pay" and made > month else None


def settled(decision: Optional[dict]) -> bool:
    """A leaver who owes nothing any more and is not listed (roster): paid back (now or in an earlier payroll), or not paid back (ไม่คืน)
    -- off the page and every form at once (owner, 29 Nov 2026, on SB-FR081: "remove พลอยวรินทร์ from the sheet completely ... she's been
    gone for a couple months now"); the decision and its reason stay in her pay rule."""
    return bool(decision and decision["kind"] in ("paid", "withheld"))


def withheld_words(decision: dict) -> str:
    """ "ไม่คืน — โกงน้ำแข็งบริษัท" """
    return "ไม่คืน" + (f" — {decision['note']}" if decision.get("note") else "")


def roster(employees: list[dict], start: date, end: date, owed: Optional[dict] = None, settled: Optional[set] = None) -> tuple[list[dict], int]:
    """(the people of this pay month, how many are paid by HQ). Each: the employee row + `first` / `last` (their own days inside the
    period) + `left_before`. owed = {employee id: savings_owed()} decides which earlier leavers still appear (refund only); settled =
    the ones whose savings the owner marked as paid back already (refund_decision): they owe nothing, so they are not listed."""
    owed, settled = owed or {}, settled or set()
    out, hq = [], 0
    for e in employees:
        sd, ed = _d(e.get("start_date")), (_d(e.get("end_date")) if e.get("status") == "resigned" else None)
        active = e.get("status") == "active"
        worked = (active or (ed is not None and ed >= start)) and not (sd and sd > end)
        if (e.get("pay_group") or "company") == "hq":
            hq += 1 if worked else 0
            continue
        if worked:
            out.append({**e, "first": max(start, sd) if sd else start, "last": min(end, ed) if ed else end, "left_before": False})
        elif not active:
            o = owed.get(e["id"])
            if o and o["balance"] > 0 and not o["refunded"] and e["id"] not in settled:
                out.append({**e, "first": None, "last": None, "left_before": True})
    out.sort(key=lambda p: (p["left_before"], BRANCHES.index(p["branch"]) if p.get("branch") in BRANCHES else 9, p.get("code") or ""))
    return out, hq


def status_of(p: dict, start: date, end: date, rate: Optional[dict]) -> dict:
    sd, ed = _d(p.get("start_date")), (_d(p.get("end_date")) if p.get("status") == "resigned" else None)
    if p.get("left_before"):
        return {"key": "left_before", "label": "ลาออกแล้ว", "detail": "รอคืนเงินสะสม" + (f" · วันสุดท้าย {dmy(ed)}" if ed else "")}
    if ed and start <= ed <= end:
        return {"key": "resigned", "label": "ลาออก", "detail": f"วันสุดท้าย {dmy(ed)}"}
    if sd and start <= sd <= end:
        return {"key": "new", "label": "พนักงานใหม่", "detail": f"เริ่ม {dmy(sd)}"}
    pe = _d(p.get("probation_end"))
    if (rate and rate.get("kind") == "probation") or (pe and pe >= start):
        return {"key": "probation", "label": "ทดลองงาน", "detail": f"ถึง {dmy(pe)}" if pe else ""}
    return {"key": "working", "label": "ทำงาน", "detail": f"จะลาออก วันสุดท้าย {dmy(ed)}" if ed else ""}


# --------------------------------------------------------------------------------------------- route drivers' days (pure)
def route_calc(rows: list[dict], first: date, last: date) -> dict:
    """One route driver's days from `first` to `last` (route_driver_days rows of his own): the days he drove (a row with a figure, not
    ticked สำรองขับ), the days the spare drove (a day off for him -- owner, 17 Nov 2026), and the dates with no row at all (not typed
    yet). Money and ซอง are of his own days only."""
    by = {str(r["day"])[:10]: r for r in rows}
    own, spare, missing = [], [], []
    total = lod = 0.0
    zong = 0
    d = first
    while d <= last:
        r = by.get(d.isoformat())
        if r is None or not (r.get("spare") or r.get("qty") or r.get("money") is not None):
            missing.append(d)
        elif r.get("spare"):
            spare.append(d)
        else:
            own.append(d)
            total += _f(r.get("money"))
            lod += _f((r.get("money_parts") or {}).get("lod"))
            zong += (r.get("qty") or {}).get("zong") or 0
        d += timedelta(days=1)
    return {"own": own, "spare": spare, "missing": missing, "money": round(total, 2), "lod": round(lod, 2), "zong": zong}


# --------------------------------------------------------------------------------------------- loans (pure)
CARD_WORDS = ("บัตร", "passport", "พาสปอร์ต")


def loan_kind(loan: dict, prev_card: float = 0, alone: bool = True) -> str:
    """What to call the loan in the note, when the data says so: HQ's ทำบัตร / passport column of last month, an accident. alone = it
    is his one loan that is not an accident; with several, HQ's column cannot say which one it was, so only a loan whose reason names
    บัตร / passport is ทำบัตร (review, 29 Nov 2026: an ordinary loan beside a card loan would all have been printed under ทำบัตร)."""
    if loan.get("kind") != "accident" and prev_card > 0:
        if alone or any(w in str(loan.get("reason") or "").lower() for w in CARD_WORDS):
            return "ทำบัตร / passport"
    if loan.get("kind") == "accident" or "อุบัติเหตุ" in str(loan.get("reason") or ""):
        return "อุบัติเหตุ"
    return ""


def loan_kinds(items: list[dict], prev_card: float = 0) -> list[str]:
    """loan_kind of each of a person's loans of the month (loan_dues items), in their order."""
    alone = sum(1 for i in items if (i.get("loan") or {}).get("kind") != "accident") <= 1
    return [loan_kind(i.get("loan") or {}, prev_card, alone) for i in items]


def loan_dues(loans: list[dict], entries: list[dict], month: str) -> dict[str, list[dict]]:
    """employee id -> what each of their loans asks of this pay month: {state ok|carry|miss, amount, balance, overdue, loan}.
    The same reading as loans.month_deductions (the เงินกู้ page's "หักเดือนนี้"), with the columns named and nothing written:
    ok = this month's instalment is recorded ("หักแล้ว"); carry = due on the schedule, not recorded; miss = a loan with no fixed
    instalment (ผ่อนไม่ตายตัว) that still has a balance."""
    by_loan: dict = {}
    for e in entries:
        by_loan.setdefault(e["loan_id"], []).append(e)
    look = date(int(month[:4]), int(month[5:7]), 28)
    out: dict = {}
    for loan in loans:
        if loan.get("status") not in ("active", "closed"):
            continue
        ents = by_loan.get(loan["id"], [])
        s = loan_rules.summarize(loan, ents, look)
        recorded = loan_rules.baht(sum(loan_rules.cents(e["amount"]) for e in ents if e["kind"] == "repay" and str(e.get("pay_month") or "")[:7] == month))
        row = next((r for r in s["schedule"] if r["month"] == month), None)
        due = loan_rules.baht(loan_rules.cents(row["amount"]) - loan_rules.cents(row["paid"])) if row else 0.0
        overdue = loan_rules.baht(sum(loan_rules.cents(r["amount"]) - loan_rules.cents(r["paid"]) for r in s["schedule"] if r["month"] < month and r["state"] != "paid"))
        if loan.get("status") == "closed" or s["balance"] <= 0:
            state, amount = ("ok", recorded) if recorded > 0 else (None, 0.0)
        elif loan.get("repay_mode") == "flexible":
            state, amount = ("ok", recorded) if recorded > 0 else ("miss", None)
        elif due > 0 and overdue <= 0:
            # on the schedule: the app records it as deducted when the pay month closes (loans.close_month) -- nobody presses หักแล้ว
            # any more (owner, 28 Nov 2026)
            state, amount = "ok", due
        elif due > 0 or overdue > 0:
            state, amount = "carry", due
        else:
            state, amount = ("ok", recorded) if recorded > 0 else (None, 0.0)
        if state:
            out.setdefault(loan["employee_id"], []).append({"state": state, "amount": amount, "balance": s["balance"], "overdue": overdue, "loan": loan,
                                                            "recorded": recorded})
    return out


def loan_cell(items: list[dict], prev_card: float = 0) -> dict:
    if not items:
        return NA
    worst = "miss" if any(i["state"] == "miss" for i in items) else "carry" if any(i["state"] == "carry" for i in items) else "ok"
    notes = []
    for i, kind in zip(items, loan_kinds(items, prev_card)):
        if i["state"] == "miss":
            text = f"ต้องใส่ยอด (ผ่อนไม่ตายตัว) คงเหลือ {money(i['balance'])}"
        elif i["state"] == "carry":                           # this month's instalment and anything older are two facts: never one sum
            text = " · ".join(x for x in (f"{money(i['amount'])} ตามตาราง" if i["amount"] > 0 else "งวดนี้ไม่มีตามตาราง",
                                          f"ค้างจากเดือนก่อน {money(i['overdue'])}" if i["overdue"] > 0 else "") if x) + ' — ยังไม่ได้กด "หักแล้ว"'
        elif i["amount"] and not i.get("recorded"):
            text = f"{money(i['amount'])} ตามตาราง (บันทึกหักให้เองวันที่ 26)"
        else:
            text = f"{money(i['amount'])} หักแล้ว"
        notes.append((f"{kind}: " if kind else "") + text)
    # the figure of the cell is what this month asks; a loan that asks nothing this month but is behind shows what it is behind by
    known = [i["amount"] if i["amount"] > 0 or i["state"] != "carry" else i["overdue"] for i in items if i["amount"] is not None]
    total = round(sum(known), 2) if known else None
    return cell(worst, total, money(total) if total is not None else "", " · ".join(notes))


# --------------------------------------------------------------------------------------------- fuel (pure)
def trucks_by_driver(drivers: list[dict], vehicles: list[dict]) -> dict[tuple, dict]:
    """(branch, driver's name) -> the truck he is the main driver of: the fleet list, matched by full name within the driver's own
    branch, as ยอดขายรายวัน does (driver_days.drivers; both branches have a #6)."""
    names = {d["id"]: _norm(d.get("name")) for d in drivers or []}
    out: dict = {}
    for v in vehicles or []:
        name = names.get(v.get("main_driver_id"))
        key = (v.get("branch"), name)
        if name and v.get("active") is not False and (key not in out or v.get("usage") == "รถสาย"):
            out[key] = v
    return out


def truck_of(p: dict, ctx: dict) -> Optional[dict]:
    return ctx["trucks"].get((p.get("branch") or BRANCHES[0], _norm(p.get("full_name"))))


def card_fuel_view(entries: Optional[list[dict]]) -> dict:
    """Card fuel booked for a month: {by_vehicle: {vehicle id: baht}, stations: {station: {trucks, total}}, lack, lack_by_branch,
    estimated}. by_vehicle counts every station's entries (NM, ห้วยบง, แก่งคอย, PT, the older combined ones) by the truck on the line.
    lack = the statements still absent, by name: "บางจาก" / "PT" when nothing of the station is booked, "บางจาก ห้วยบง" when another
    of บางจาก's station files is in but not this one (a truck that fills there would otherwise read as a false 0). One of the older
    combined entries ("fuel:bangchak:<month>:<plate>") covers NM and ห้วยบง. แก่งคอย is waited for from BANGCHAK_FROM on.
    lack_by_branch = lack as one branch's trucks see it: "บางจาก แก่งคอย" is waited for by Kaeng Khoi's trucks only (BANGCHAK_BRANCH);
    everything else (NM, ห้วยบง, "บางจาก", "PT") by every truck, whichever plant it belongs to. estimated = stations with an estimate among their entries: a figure to go on, not a statement.
    trucks = different trucks, however many entries each has.
    A stand-in's fills (owner, 28 Nov 2026; "...:<plate>:sub") are NOT in by_vehicle -- the driver's commission is never net of them --
    but in stand_in {vehicle id: baht}, for the fuel cell to say so; the stations' totals (the statements) still hold them.
    pt_vehicles = the trucks with PT card fuel: PT's file names no driver, so a stand-in's PT fill cannot be told apart (known gap)."""
    by_vehicle: dict = {}
    stand_in: dict = {}
    pt_vehicles: set = set()
    stations: dict = {}
    seen: dict = {}                                           # station -> the trucks (vehicle id, else the plate in the key) with an entry
    subs: set = set()                                         # บางจาก's station files that are in
    whole = False                                             # ... or one of the older entries for both stations
    estimated: list = []
    months: set = set()
    for e in entries or []:
        parts = str(e.get("source_id") or "").split(":")
        station = parts[1] if len(parts) > 1 else "?"
        if station == "bangchak" and len(parts) > 2 and re.fullmatch(r"\d{4}-\d{2}", parts[2]):
            months.add(parts[2])                              # the month of บางจาก's entries: which of its stations to wait for
        amount = round(sum(_f(x.get("credit")) for x in e.get("lines") or []), 2)
        vid = next((x.get("vehicle_id") for x in e.get("lines") or [] if x.get("vehicle_id")), None)
        sub = len(parts) > 1 and parts[-1] == STAND_IN
        plate = parts[-2] if sub else parts[-1]
        s = stations.setdefault(station, {"trucks": 0, "total": 0.0})
        seen.setdefault(station, set()).add(vid or plate)
        s["trucks"] = len(seen[station])
        s["total"] = round(s["total"] + amount, 2)
        if plate.startswith(ESTIMATE):
            if station not in estimated:
                estimated.append(station)
        elif station == "bangchak":
            if len(parts) >= 5 and parts[3] in BANGCHAK_STATIONS:
                subs.add(parts[3])
            else:
                whole = True
        if vid and sub:
            stand_in[vid] = round(stand_in.get(vid, 0.0) + amount, 2)
        elif vid:
            by_vehicle[vid] = round(by_vehicle.get(vid, 0.0) + amount, 2)
            if station == "pt" and amount > 0:
                pt_vehicles.add(vid)
    month = max(months) if months else ""
    lack: list = []                                           # (name, the branch that waits for it; None = everyone)
    for key, name in STATIONS.items():
        if key not in stations:
            lack.append((name, None))
        elif key == "bangchak" and (whole or subs):          # only estimates: nothing to name, the cell says "ประมาณ"
            lack += [(f"{name} {st}", BANGCHAK_BRANCH.get(st)) for st in BANGCHAK_STATIONS
                     if st not in subs and not (whole and st in BANGCHAK_LEGACY) and month >= BANGCHAK_FROM.get(st, "")]
    return {"by_vehicle": by_vehicle, "stand_in": stand_in, "pt_vehicles": pt_vehicles, "stations": stations, "lack": [n for n, _b in lack],
            "lack_by_branch": {b: [n for n, w in lack if w in (None, b)] for b in BRANCHES},
            "estimated": [STATIONS.get(k, k) for k in estimated]}


def cash_fuel_view(lines: Optional[list[dict]]) -> dict:
    """Cash fuel of a month by half: {halves: {1: {state ok|pending|none, total}, 2: ...}, by_vehicle, lines}. Only what someone has
    confirmed against the photo counts (a confirmed page, or a line typed in); a page still to check makes its half "pending".
    lines = {vehicle id: [{day, amount, driver_name}]} of what is counted: who took the money and when, so a driver's commission
    can leave out a stand-in's fills (owner, 28 Nov 2026; fuel_cell)."""
    halves = {h: {"state": "none", "total": 0.0, "pending": 0} for h in HALVES}
    by_vehicle: dict = {}
    lines_by: dict = {}
    for ln in lines or []:
        h = halves.get(ln.get("batch"))
        if h is None:
            continue
        confirmed = ln.get("page_id") is None or bool((ln.get("page") or {}).get("confirmed"))
        if not confirmed:
            h["pending"] += 1
            continue
        h["state"] = "ok"
        if ln.get("counted") and ln.get("dup_of") is None:
            h["total"] = round(h["total"] + _f(ln.get("amount")), 2)
            if ln.get("vehicle_id"):
                by_vehicle[ln["vehicle_id"]] = round(by_vehicle.get(ln["vehicle_id"], 0.0) + _f(ln.get("amount")), 2)
                lines_by.setdefault(ln["vehicle_id"], []).append({"day": str(ln.get("day") or "")[:10], "amount": _f(ln.get("amount")),
                                                                  "driver_name": ln.get("driver_name")})
    for h in halves.values():
        if h["pending"]:
            h["state"] = "pending"
    return {"halves": halves, "by_vehicle": by_vehicle, "lines": lines_by}


def stand_in_fuel(p: dict, truck: dict, ctx: dict) -> dict:
    """What of a route driver's truck fuel is a stand-in's and comes off nobody's commission (owner, 28 Nov 2026: when someone drives a
    route in place of its own driver, that day's fuel is free; the route still has it for the accounts):
      card  = บางจาก's stand-in fills (the Reader's สลับคนขับ / สลับทั้งคนขับและรถ, booked "...:<plate>:sub");
      other = cash fuel of his truck taken by someone else (a different full name; a line with no name stays his -- like PT, nobody
              can tell);
      spare = cash fuel of his truck on a day he is ticked สำรองขับ (someone else drove).
    {card, other, spare, total} in baht; pt = his truck has PT card fuel (PT's file names no driver: a stand-in's PT fill stays in)."""
    tid, card, cash = truck["id"], ctx.get("card"), ctx.get("cash")
    rc = ctx["route_own"].get(p["id"]) or {}
    spare_days = {d.isoformat() for d in rc.get("spare") or []}
    me = _person_key(p.get("full_name"))
    out = {"card": round(_f(((card or {}).get("stand_in") or {}).get(tid)), 2), "other": 0.0, "spare": 0.0,
           "pt": tid in ((card or {}).get("pt_vehicles") or ())}
    for ln in ((cash or {}).get("lines") or {}).get(tid) or []:
        if ln.get("day") in spare_days:
            out["spare"] = round(out["spare"] + _f(ln.get("amount")), 2)
        elif _person_key(ln.get("driver_name")) and _person_key(ln.get("driver_name")) != me:
            out["other"] = round(out["other"] + _f(ln.get("amount")), 2)
    out["total"] = round(out["card"] + out["other"] + out["spare"], 2)
    # his own cash fill in ANOTHER truck counts to him: he is still selling for his own route ("yes of course, he's selling for his own
    # sake", owner 28 Nov 2026) -- not on a day he is ticked สำรองขับ (he did not drive his route). A ช่าง's fill of his truck stays free
    # (it falls under "other" above; owner, same day: "usually not done but I think it shouldn't").
    out["elsewhere"] = 0.0
    if me:
        for vid, lns in ((cash or {}).get("lines") or {}).items():
            if vid == tid:
                continue
            for ln in lns:
                if _person_key(ln.get("driver_name")) == me and ln.get("day") not in spare_days:
                    out["elsewhere"] = round(out["elsewhere"] + _f(ln.get("amount")), 2)
    return out


def _person_key(name) -> str:
    """Two cash-fuel names are one person when name_key matches with no spaces at all ("นายสมชาย  ใจดี" = "สมชายใจดี"), so a driver's
    own fill is not taken for a stand-in's (owner, 28 Nov 2026)."""
    return name_key(name).replace(" ", "")


def stand_in_words(free: dict, spare_days: int = 0) -> str:
    """The fuel cell's words for stand_in_fuel: "ไม่หัก: คนขับแทน 3,500 บาท (บัตรบางจาก 3,000 + เงินสดที่คนอื่นเบิก 500)", and the PT gap."""
    parts = [f"{label} {money(free[k])}" for k, label in (("card", "บัตรบางจาก"), ("other", "เงินสดที่คนอื่นเบิก"), ("spare", "เงินสดวันสำรองขับ"))
             if free[k] > 0]
    words = [f"ไม่หัก: คนขับแทน {money(free['total'])} บาท ({' + '.join(parts)})"] if parts else []
    if spare_days and free["pt"]:
        words.append("บัตร PT ของวันสำรองขับยังหักอยู่ (ไฟล์ PT ไม่มีชื่อคนขับ แยกไม่ได้)")
    return " · ".join(words)


def half_labels(start: date, end: date) -> dict[int, str]:
    """The two halves of a pay month by their dates: {1: "26/10-10/11", 2: "11/11-25/11"}."""
    return {1: f"{dm(start)}-{dm(end.replace(day=10))}", 2: f"{dm(end.replace(day=11))}-{dm(end)}"}


def cash_fuel_words(view: dict, labels: dict[int, str]) -> str:
    said = {"ok": "{} มีแล้ว", "pending": "{} รอตรวจ", "none": "{} ยังไม่มี"}
    return "น้ำมันเงินสด: " + " · ".join(said[view["halves"][h]["state"]].format(labels[h]) for h in HALVES)


# --------------------------------------------------------------------------------------------- the mid-month advance lists (pure)
ADVANCE_ACCOUNT = "1500"                          # เงินเบิกล่วงหน้าพนักงาน in the drop box's chart (app/inbox_ai.py): what an advance-list line carries
ADVANCE_READ = ("read", "booked")                 # a drop-box file whose pages can be used: read, or read and booked
# ... and, for the work records only, a stored file of papers: the time sheets mailed apart from the month-end file book nothing, so
# they stay "stored" (owner, 27 Dec 2026: "some months they're separate some months they're together"; app/inbox_ai.py is_papers)
WORK_STATUSES = (*ADVANCE_READ, "stored")


def work_file(f: dict) -> bool:
    """May the work records read this file's pages? A read or booked scan, or a stored file of papers -- never another stored scan
    (a month-end file a newer one took the place of is stored too, and its rows are not the month's any more)."""
    if f.get("status") in ADVANCE_READ:
        return True
    preview = f.get("preview") if isinstance(f.get("preview"), dict) else {}
    return f.get("status") == "stored" and bool(f.get("papers") if "papers" in f else preview.get("papers"))
ADVANCE_NAME = "เบิกกลางเดือน"                    # a list whose heading says nothing more
CODE_BRANCH = {prefix[3:]: branch for _key, prefix, _title, branch in SCAN_GROUPS}       # {"PD": "สระบุรี", "FR": "สระบุรี", "KK": "แก่งคอย"}
# "SB-PD001", "sb - kk 073S", "SB-PO022" (a code the reader got wrong): SB, two letters or digits, the number
CODE_RE = re.compile(r"(?<![A-Za-z])SB\s*[-–—_]?\s*([A-Za-z0-9]{2})\s*[-–—_]?\s*(\d{1,4})(?!\d)", re.I)
NAME_TITLE_RE = re.compile(r"^(?:นางสาว|น\.\s*ส\.|นาง|นาย)\s*")
TOTAL_RE = re.compile(r"^\s*(?:ยอด)?รวม|^\s*total", re.I)
_TH_MONTH = (r"(?:มกราคม|กุมภาพันธ์|มีนาคม|เมษายน|พฤษภาคม|มิถุนายน|กรกฎาคม|สิงหาคม|กันยายน|ตุลาคม|พฤศจิกายน|ธันวาคม"
             r"|ม\.ค\.|ก\.พ\.|มี\.ค\.|เม\.ย\.|พ\.ค\.|มิ\.ย\.|ก\.ค\.|ส\.ค\.|ก\.ย\.|ต\.ค\.|พ\.ย\.|ธ\.ค\.)")
TITLE_MONTH_RE = re.compile(r"\s*(?:ประจำ)?เดือน\s*(?:\d{1,2}\s*)?" + _TH_MONTH + r"\s*(?:\d{2,4})?\s*$")


def read_code(text) -> tuple[Optional[str], str, str]:
    """(the staff code, the rest of the text -- the name --, the code as written when it is not a staff code).
    "นายทวาย กำจันทร์ SB-PD001" -> ("SB-PD001", "นายทวาย กำจันทร์", ""); "sb - kk 073S ทศพร" -> ("SB-KK073", "ทศพร", "");
    "นายประสงค์ หลักทรัพย์ SB-PO022" -> (None, "นายประสงค์ หลักทรัพย์", "SB-PO022"); no code at all -> (None, the text, "")."""
    text = str(text or "")
    hits = list(CODE_RE.finditer(text))
    m = next((h for h in hits if h.group(1).upper() in CODE_BRANCH), hits[0] if hits else None)
    if not m:
        return None, _norm(text), ""
    end = m.end()

    def latin(i: int) -> bool:
        return i < len(text) and text[i].isascii() and text[i].isalnum()
    if latin(end) and not latin(end + 1):                    # "SB-KK073S": one stray letter after the number
        end += 1
    name = _norm(re.sub(r"\(\s*\)", " ", f"{text[:m.start()]} {text[end:]}")).strip(" -–—:,")
    prefix = m.group(1).upper()
    if prefix in CODE_BRANCH:
        return f"SB-{prefix}{int(m.group(2)):03d}", name, ""
    return None, name, f"SB-{prefix}{m.group(2)}"


def name_key(name) -> str:
    """A person's name as two papers can share it: no title, no bracket, single spaces ("นายประสงค์  หลักทรัพย์" -> "ประสงค์ หลักทรัพย์")."""
    return NAME_TITLE_RE.sub("", _norm(re.sub(r"\(.*?\)|\(.*$", " ", str(name or "")))).strip().lower()


def short_name(file_name) -> str:
    """A file as a note names it: without its ending, cut when very long."""
    stem = re.sub(r"\.[A-Za-z0-9]{2,5}$", "", _norm(file_name))
    return stem if len(stem) <= 48 else stem[:47] + "…"


def list_name(title) -> str:
    """The part of a page's heading that tells one list from another: "รายการเบิกกลางเดือน : พนักงานขับรถ เดือน ตุลาคม 2569" ->
    "พนักงานขับรถ" (the month is dropped: HQ forgets to change it, and it must not split a list)."""
    t = TITLE_MONTH_RE.sub("", _norm(title))
    if ":" in t:
        t = t.split(":", 1)[1]
    return _norm(t)


def _list_key(name: str) -> str:
    return re.sub(r"[\s:/.,()+\-]", "", name).lower()


def _same_list(a: str, b: str) -> bool:
    """Two headings of one list: the same once spaces and marks are gone, or nearly (the reader spells a heading two ways)."""
    return a == b or (bool(a) and bool(b) and SequenceMatcher(None, a, b).ratio() >= 0.8)


def page_lines(page: dict) -> list[dict]:
    """The advance lines of one read page: account 1500 with a positive amount -- {code, raw, name, amount, unsure, via}. The staff
    code comes from the line's text; a line without one takes it from the page's own list of codes only when that list has exactly
    one staff code per line, in order, and agrees with every line that does carry a code (via = "page": a guess by position, so
    the person is to be checked and nobody of the branch is told "you drew nothing" -- advance_view). A typed total among the
    lines ("รวม 111,000") is not a person. An amount that came as text ("3,000") is read as the number it is."""
    rows = []
    for ln in page.get("lines") or []:
        if not isinstance(ln, dict) or str(ln.get("account") or "").strip() != ADVANCE_ACCOUNT or (_amount(ln.get("amount")) or 0) <= 0:
            continue
        code, name, raw = read_code(ln.get("text"))
        rows.append({"code": code, "raw": raw, "name": name, "amount": round(_amount(ln["amount"]), 2), "unsure": bool(ln.get("unsure")), "via": "text" if code else ""})
    written = _amount(page.get("written_total"))
    for r in [r for r in rows if not r["code"] and not r["raw"] and TOTAL_RE.search(r["name"])]:
        rest = sum(x["amount"] for x in rows if x is not r)
        if abs(r["amount"] - rest) <= 1 or (written is not None and abs(r["amount"] - written) <= 1):
            rows.remove(r)
    listed = [read_code(c)[0] for c in page.get("employee_codes") or []]
    if any(not r["code"] for r in rows) and len(listed) == len(rows) and all(listed) and all(not r["code"] or r["code"] == c for r, c in zip(rows, listed)):
        for r, c in zip(rows, listed):
            if not r["code"]:
                r.update(code=c, raw="", via="page")
    return rows


DEDUCT_COLS = (("common", "ส่วนกลาง"), ("fault", "ความผิด"), ("other", "อุปกรณ์ / อื่นๆ"))


def page_rows(page: dict) -> Optional[list[dict]]:
    """The per-person rows of one advance-list page with its deduction columns (advance_rows, app/inbox_ai.py; owner, 28 Nov 2026:
    ส่วนกลาง, ความผิด and อุปกรณ์ / อื่นๆ are written on the list beside each name). None = the page was read before the reader returned
    them (no advance_rows at all): it must be read again for these columns. Each row {code, raw, name, amount, common, fault, other,
    bad, unsure}: a blank or a dash is 0; bad = the columns whose writing is no number ("3S0") -- unknown, never 0. A typed total
    row (no code, a name like รวม) is nobody's."""
    if "advance_rows" not in page:
        return None
    out = []
    for r in page.get("advance_rows") or []:
        if not isinstance(r, dict):
            continue
        code, _rest, raw = read_code(r.get("code"))
        by_name, name, raw_name = read_code(r.get("name"))
        code, raw = code or by_name, raw or ("" if by_name else raw_name)
        if not code and not raw and TOTAL_RE.search(name):
            continue
        row = {"code": code, "raw": raw, "name": name, "amount": _amount(r.get("amount")), "bad": [], "unsure": bool(r.get("unsure"))}
        for key, _label in DEDUCT_COLS:
            text = str(r.get(key) if r.get(key) is not None else "").strip()
            v = _amount(text) if text.strip("-–— ") else 0.0
            if v is None or v < 0:
                row["bad"].append(key)
                v = 0.0
            row[key] = round(v, 2)
        out.append(row)
    return out


# ------------------------------------------------------------------ the owner's fixes of the per-person table (29 Nov 2026)
# Owner, 29 Nov 2026: "and how do I edit the numbers" -- the per-person table of an advance-list page (advance_rows) is corrected straight
# on ตรวจเอกสารก่อนลงบัญชี against the scan. The fixes live in preview["line_edits"]["rows"] (app/inbox_ai.clean_row_edits):
#   {"<page>": {"edits": {"<row index>": {code?, amount?, common?, fault?, other?, ok?, delete?}},
#               "added": [{"id": "r1", "code", "name", "amount", "common", "fault", "other"}],
#               "drop": [<line index>]}}
# keyed by the row's place in the page read's advance_rows, so they hold while the page read does (a choice, อ่านใหม่) and go when the
# page is read again by the AI. edit_page lays them over a page read; the books (inbox_ai._batch) and this page (advance_lists) both
# read the edited page, so the booked sum, the advances and the deduction columns always say the same. "drop" (review, 29 Nov 2026): a
# booked line no row is (pair_rows: its code and name match no row -- "สมชาย ใจดี" beside the row "SB-FR001 นายสมชาย ใจดีย์") is shown
# under the table and can be taken away, so a person typed into his row is never booked twice.
ROW_FIELDS = ("code", "amount", "common", "fault", "other")


def _row_code(r: dict) -> Optional[str]:
    return read_code(r.get("code"))[0] or read_code(r.get("name"))[0]


def _total_row(r: dict) -> bool:
    """A typed total among the rows ("รวม 19,000"): nobody's."""
    return not _row_code(r) and not str(r.get("code") or "").strip() and bool(TOTAL_RE.search(read_code(r.get("name"))[1]))


def pair_rows(page: dict) -> tuple[list[Optional[int]], list[int]]:
    """Which booked line of an advance page (page["lines"], an amount above 0 -- what inbox_ai._batch adds up) is each row of its
    advance_rows: ([line index or None per row index], the indexes of the lines no row is). By the staff code first, then by the full
    name (a first name and a surname, title dropped); each line is one row's at most; a total row is nobody's. Pure."""
    rows = page.get("advance_rows") or []
    lines = page.get("lines") or []
    live = [j for j, ln in enumerate(lines) if isinstance(ln, dict) and (_amount(ln.get("amount")) or 0) > 0]
    info = {j: read_code(lines[j].get("text")) for j in live}
    out: list = [None] * len(rows)
    used: set = set()
    for i, r in enumerate(rows):
        code = _row_code(r) if isinstance(r, dict) else None
        if not code or _total_row(r):
            continue
        j = next((j for j in live if j not in used and info[j][0] == code), None)
        if j is not None:
            out[i] = j
            used.add(j)
    for i, r in enumerate(rows):
        if out[i] is not None or not isinstance(r, dict) or _total_row(r):
            continue
        key = name_key(read_code(r.get("name"))[1])
        if " " not in key:
            continue
        j = next((j for j in live if j not in used and name_key(info[j][1]) == key), None)
        if j is not None:
            out[i] = j
            used.add(j)
    return out, [j for j in live if j not in used]


def _line_text(code, name) -> str:
    return " ".join(x for x in (str(code or "").strip(), _norm(name)) if x) or "-"


def edit_page(page: dict, pe: Optional[dict]) -> dict:
    """One advance page read with the owner's fixes of its per-person table laid over it (a new dict; the read itself is untouched).
    The rows: a fixed row takes the new values (a blank is "") and loses its อ่านไม่ชัด mark (ถูกแล้ว alone does just that), a deleted
    row leaves, an added row goes to the end. The booked lines follow the fixed rows (owner, 29 Nov 2026: the row he checked against
    the scan is the person's advance): a fixed row's line (pair_rows) takes the row's code, name and amount -- the amount fixed, else
    the row's own, else what the line had --, a row fixed to no amount or deleted takes its line away, an added row with an amount
    gets a line. A row no line is gets one only when its ยอดเบิก itself was fixed (review, 29 Nov 2026: the person's advance may sit in
    a line pair_rows could not match -- a ส่วนกลาง fix or ถูกแล้ว must never book him twice); the lines in "drop" that no row is
    leave. The page comes back with rows_fixed True when its lines changed (inbox_ai._batch: a table fixed to no advance books
    nothing, never the written total). Rows and lines no fix touches stay exactly as read. Lenient: a row number or a line the read
    does not have is left out (the endpoint refused it when it was saved). Pure."""
    if not isinstance(page, dict) or not isinstance(pe, dict) or "advance_rows" not in page:
        return page
    edits = pe.get("edits") if isinstance(pe.get("edits"), dict) else {}
    added = [a for a in pe.get("added") or [] if isinstance(a, dict)]
    pairs, rest = pair_rows(page)
    drop: set = {int(j) for j in pe.get("drop") or [] if isinstance(j, int) and not isinstance(j, bool) and j in rest}
    if not edits and not added and not drop:
        return page
    rows = list(page.get("advance_rows") or [])
    lines = [dict(ln) if isinstance(ln, dict) else ln for ln in page.get("lines") or []]
    new_rows, new_lines = [], []

    def person_line(r: dict, eff: Optional[float], old: Optional[dict]) -> Optional[dict]:
        if eff is None or eff <= 0 or _total_row(r):
            return None
        name = read_code(r.get("name"))[1] or (read_code(old.get("text"))[1] if old else "")
        base = old or {"date": None, "plate": None, "truck_number": None}
        return {**base, "text": _line_text(_row_code(r) or "", name), "amount": round(eff, 2), "account": ADVANCE_ACCOUNT, "unsure": False,
                "edited": True}

    for i, r in enumerate(rows):
        e = edits.get(str(i))
        if not isinstance(r, dict) or not isinstance(e, dict) or not e:
            new_rows.append(r)
            continue
        j = pairs[i] if i < len(pairs) else None
        if e.get("delete"):
            if j is not None:
                drop.add(j)
            continue
        fixed = {**r, **{f: e[f] for f in ROW_FIELDS if f in e}, "unsure": False, "edited": True}
        new_rows.append(fixed)
        if "amount" in e:
            eff = _amount(e["amount"])
        else:
            eff = _amount(r.get("amount"))
            if eff is None and j is not None:
                eff = _amount(lines[j].get("amount"))
        ln = person_line(fixed, eff, lines[j] if j is not None else None)
        if j is not None:
            if ln is None:
                drop.add(j)
            else:
                lines[j] = ln
        elif ln is not None and "amount" in e:         # no line is this row: booked only when its ยอดเบิก was fixed (review)
            new_lines.append(ln)
    for a in added:
        row = {"code": str(a.get("code") or ""), "name": _norm(a.get("name")), **{f: a.get(f, "") for f in ROW_FIELDS[1:]},
               "unsure": False, "added": True, "edited": True}
        new_rows.append(row)
        ln = person_line(row, _amount(a.get("amount")), None)
        if ln is not None:
            new_lines.append(ln)
    out = [ln for j, ln in enumerate(lines) if j not in drop] + new_lines
    return {**page, "advance_rows": new_rows, "lines": out, **({"rows_fixed": True} if out != list(page.get("lines") or []) else {})}


def edited_pages(pages: Optional[list], rows_edits: Optional[dict]) -> list:
    """The page reads of a file with the owner's per-person fixes (line_edits["rows"]) laid over its advance pages (edit_page). Pure."""
    if not isinstance(rows_edits, dict) or not rows_edits:
        return list(pages or [])
    return [edit_page(p, rows_edits.get(str(p.get("n")))) if isinstance(p, dict) and p.get("page_kind") == "advance" else p for p in pages or []]


def page_blanks(page: dict) -> int:
    """How many advance lines of a page (account 1500) carry no amount that can be used: none, 0, or text that is no number."""
    return sum(1 for ln in page.get("lines") or [] if isinstance(ln, dict) and str(ln.get("account") or "").strip() == ADVANCE_ACCOUNT
               and (_amount(ln.get("amount")) or 0) <= 0)


def list_check(pages: list[dict], sums: list[float]) -> tuple[bool, Optional[float], str]:
    """Do the lines read from a list add up to the total written on it (within 1 baht)? (complete, that total, why not).
    pages = the list's read pages in order, sums = what was read from each. HQ's lists write totals two ways, and both are taken:
    a grand (running) total at the foot of the last page (drivers 11/2026: nothing on page 1, 111,000 on page 2), or a total per page
    (factory 11/2026: 84,000 and 57,000 -- and then 144,000, the grand total, on the last). Only a total WRITTEN on the paper counts:
    a figure in the reader's own summary of the page may be its sum of the lines it managed to read, which proves nothing. A list with
    no written total cannot be confirmed. When it does not add up, lines whose amount could not be read are said as well."""
    read = round(sum(sums), 2)
    wrote = [_amount(p.get("written_total")) for p in pages]
    last = wrote[-1] if wrote else None
    if last is not None and abs(last - read) <= 1:
        return True, last, ""
    if wrote and all(w is not None and abs(w - s) <= 1 for w, s in zip(wrote, sums)):
        return True, round(sum(w for w in wrote if w is not None), 2), ""
    blanks = sum(page_blanks(p) for p in pages)
    more = f" · มี {blanks} บรรทัดที่ไม่มียอดหรืออ่านยอดไม่ได้" if blanks else ""
    if last is None:
        return False, None, f"อ่านได้ {money(read)} แต่ไม่มียอดรวมเขียนไว้ให้เทียบ{more}"
    return False, last, f"อ่านได้ {money(read)} เขียนไว้ {money(last)}{more}"


def advance_lists(files: Optional[list[dict]], signed: bool = False) -> list[dict]:
    """The month's mid-month advance lists, from the drop box's rows of the month (inbox_files; the read pages under "pages", or as
    the table has them under preview.ai_pages). Pure. One entry per list -- the pages of one file that share a heading (drivers /
    factory ...): {file, short, file_id, order, status, branch, name, title, pages, lines, total, written, complete, why, named,
    cover, cover_why}; each line {code, raw, name, amount, unsure, via, file, short, branch, page, title, list}. named = every staff
    code the list's pages carry, with an amount or not (HQ prints everyone's name and leaves the amount empty for a person who
    draws nothing). complete = the lines add up to the total written on the list (list_check) and no page of the file failed to read.
    cover = the mid-month advance total on the file's cover page (cover_parts.advance; None without one); cover_why = what to say
    when that is not what the file's lists add up to (a page of a list is missing from the scan, or was read as something else).
    Only the pages that ARE an advance list count (page_kind "advance"): a line of account 1500 on a petty-cash, fuel or cover page
    is not the mid-month list and is nobody's mid-month advance. Only files that were read count (read / booked), and never the
    end-of-month file: it carries the SIGNED copies of the same lists (app/inbox_ai.py books them once, from the mid-month file).
    The same list in two files (uploaded twice) is taken once, from the booked one, else the newest -- and is not complete when
    the two do not say the same."""
    ranked = sorted(files or [], key=lambda f: str(f.get("uploaded_at") or ""), reverse=True)
    ranked.sort(key=lambda f: f.get("status") != "booked")           # stable: booked first, the newest first among equals
    out: list = []
    for order, f in enumerate(ranked):
        preview = f.get("preview") if isinstance(f.get("preview"), dict) else {}
        # the mid-month file holds the lists the advances are taken from; signed=True: the end-of-month file's SIGNED copies instead,
        # which alone carry the handwritten ส่วนกลาง / ความผิด / อุปกรณ์ (owner, 29 Nov 2026: the mid-month copy's columns are blank)
        if f.get("status") not in ADVANCE_READ or ((f.get("half") or preview.get("half")) == "end") != signed:
            continue
        pages = f.get("pages") if f.get("pages") is not None else preview.get("ai_pages")
        # the owner's fixes of the per-person tables (edit_page; owner, 29 Nov 2026): the edited rows are the advances and deductions
        fixes = f.get("row_edits") if "row_edits" in f else (preview.get("line_edits") or {}).get("rows") if isinstance(preview.get("line_edits"), dict) else None
        pages = sorted((p for p in edited_pages(pages, fixes) if isinstance(p, dict)), key=lambda p: _f(p.get("n")))
        groups: list = []                                             # {key, name, title, pages: [(page, its lines)]}
        for p in pages:
            if p.get("page_kind") != "advance":                       # petty cash, fuel, the cover: not the list, whatever account a line has
                continue
            name = list_name(p.get("title"))
            key = _list_key(name)
            g = next((g for g in groups if _same_list(g["key"], key)), None)
            if g is None:
                g = {"key": key, "name": name, "title": _norm(p.get("title")), "pages": []}
                groups.append(g)
            g["pages"].append((p, page_lines(p)))
            g.setdefault("rows", []).append((p, page_rows(p)))
        failed = [p.get("n") for p in pages if p.get("page_kind") == "error"]
        named = [b for b in f.get("branches") or [] if b in BRANCHES]
        # the cover page's own figure for the advances: written apart from the lists, so it shows a list page that is not in the scan
        covers = [a for p in pages if p.get("page_kind") == "cover" and isinstance(p.get("cover_parts"), dict)
                  for a in [_amount(p["cover_parts"].get("advance"))] if a and a > 0]
        read = round(sum(ln["amount"] for g in groups for _p, got in g["pages"] for ln in got), 2)
        cover = next((a for a in covers if abs(a - read) <= 1), covers[0] if covers else None)
        cover_why = f"ใบปกเขียนยอดเบิกกลางเดือน {money(cover)} แต่อ่านจากรายชื่อได้ {money(read)}" if cover is not None and abs(cover - read) > 1 else ""
        for g in groups:
            lines = [ln for _p, got in g["pages"] for ln in got]
            votes = [CODE_BRANCH[ln["code"][3:5]] for ln in lines if ln["code"]]
            branch = named[0] if len(named) == 1 else (max(sorted(set(votes)), key=votes.count) if votes else None)
            name = g["name"] or ADVANCE_NAME
            complete, written, why = list_check([p for p, _got in g["pages"]], [sum(ln["amount"] for ln in got) for _p, got in g["pages"]])
            if failed:
                complete, why = False, "อ่านไม่สำเร็จ หน้า " + ", ".join(str(n) for n in failed)
            twin = next((x for x in out if x["order"] != order and x["branch"] == branch and _same_list(_list_key(x["name"]), _list_key(name))), None)
            if twin:                                                  # the same list, uploaded twice: taken once
                if sorted((ln["code"] or ln["name"], ln["amount"]) for ln in lines) != sorted((ln["code"] or ln["name"], ln["amount"]) for ln in twin["lines"]):
                    twin.update(complete=False, why=f"มีใบเบิกชุดเดียวกัน 2 ไฟล์ที่รายชื่อไม่ตรงกัน ({short_name(f.get('file_name'))})")
                continue
            entry = {"file": _norm(f.get("file_name")), "short": short_name(f.get("file_name")), "file_id": f.get("id"), "order": order, "status": f.get("status"),
                     "branch": branch, "name": name, "title": g["title"], "pages": [p.get("n") for p, _got in g["pages"]],
                     "total": round(sum(ln["amount"] for ln in lines), 2), "written": written, "complete": complete, "why": why,
                     "cover": cover, "cover_why": cover_why,
                     "named": sorted({c for p, _got in g["pages"] for c in (read_code(x)[0] for x in p.get("employee_codes") or []) if c}
                                     | {ln["code"] for ln in lines if ln["code"]})}
            entry["lines"] = [{**ln, "file": entry["file"], "short": entry["short"], "file_id": entry["file_id"], "branch": branch, "page": p.get("n"),
                               "title": _norm(p.get("title")), "list": name} for p, got in g["pages"] for ln in got]
            # the deduction columns (ส่วนกลาง / ความผิด / อุปกรณ์): old = pages read before the reader returned them; empty = pages read
            # with them that gave no row while the page has advance lines (the reader skipped the table)
            entry["rows"] = [{**r, "file": entry["file"], "short": entry["short"], "file_id": entry["file_id"], "branch": branch, "page": p.get("n"), "list": name}
                             for p, got in g["rows"] if got for r in got]
            entry["old_pages"] = [p.get("n") for p, got in g["rows"] if got is None]
            entry["empty_pages"] = [p.get("n") for p, got in g["rows"] if got == [] and page_lines(p)]
            out.append(entry)
    out.sort(key=lambda x: (BRANCHES.index(x["branch"]) if x["branch"] in BRANCHES else 9, x["file"], _f(x["pages"][0] if x["pages"] else 0)))
    return out


WORK_PAGES = ("advance",)                         # the page kinds a work table is on: the summary (บันทึกการทำงาน+เบิกกลางเดือน)
# A driver's own trip sheet (ใบลงเวลา – พนักงานขับรถ: a day-by-day grid of his trips, รวมค่าเที่ยว, จำนวนวันทำงาน, a เบี้ยขยัน tick ได้ /
# ไม่ได้). Owner, 29 Nov 2026: "data on the smaller pages are usually the correct one" -- for แก่งคอย's drivers it is the MAIN source of
# the days and ค่าเที่ยว (and OT when written on it); the summary is the cross-check (kk_row). The reader calls it page_kind trip_sheet
# (app/inbox_ai.py); pages read before that were memos, known by their title.
TRIP_KINDS = ("trip_sheet",)
TRIP_OLD_KINDS = ("memo", "other")
# an old read is a trip sheet by its TITLE only, and only a driver's one (review, 29 Nov 2026: a warning letter "ไม่ส่งใบลงเวลา ... หัก
# 1,000 บาท" or a factory attendance sheet is not): ใบลงเวลา with พนักงานขับรถ / พขร. / คนขับ -- every one of เอกสาร 340's 15 sheets is
# titled "ใบลงเวลา – พนักงานขับรถ"
TRIP_TITLE_RE = re.compile(r"ใบลงเวลา")
TRIP_DRIVER_RE = re.compile(r"พนักงานขับรถ|พ\.?\s*ข\.?\s*ร\.?|คนขับ")
WORK_EDIT_FIELDS = ("code", "name", "days", "ot", "trip", "note", "bonus", "off")
# วันหยุด (owner, 29 Nov 2026 -- SB-KK073: probation 357 to 12/11/2026, 400 from 13/11/2026, off 11, 12, 13): the day numbers of the
# period a แก่งคอย person did not work -- a trip sheet's grid (หยุด / a blank row, read by the reader since 29 Nov 2026), or typed by the
# owner on his trip sheet or summary row (app/inbox_ai.clean_work_edits). With them his worked dates are known (kk_days) and two rates
# of one period can be split. None = not known; [] = no day off.
BONUS_TICKS = ("yes", "no", "")                    # a trip sheet's เบี้ยขยัน box: ได้ / ไม่ได้ / nothing ticked
KK_REST_DAYS = 4                                   # owner, 29 Nov 2026: "kk is different bc we allow for 4 rest days per month"
# the branch a bare staff number on a branch's own paper belongs to ("016" on a แก่งคอย page = SB-KK016): only a branch with one prefix
BRANCH_PREFIX = {b: p for p, b in CODE_BRANCH.items() if list(CODE_BRANCH.values()).count(b) == 1}
_DIGITS_RE = re.compile(r"^\D{0,6}?(\d{1,3})\D{0,3}$")
_PERSON_CODE_RE = re.compile(r"\(\s*(\d{1,3})\s*\)")
_SAID_CODE_RE = re.compile(r"รหัส\s*:?\s*(\d{1,3})(?!\d)")
_DAYS_RE = re.compile(r"(?<![\d.,])(\d{1,2})\s*วัน")
_BAHT_RE = re.compile(r"(\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?\s*บาท")
_EQ_RE = re.compile(r"=\s*(\d{1,3}(?:,\d{3})+|\d+)(?!\s*[x×*])")
_BONUS_NO_RE = re.compile(r"เบี้ยขยัน\s*:?\s*(?:ไม่ได้|ไม่มี|งด)|(?:ไม่ได้|ไม่มี|งด)\s*(?:รับ\s*)?เบี้ยขยัน")
_BONUS_YES_RE = re.compile(r"เบี้ยขยัน\s*:?\s*ได้|(?<!ไม่)ได้\s*(?:รับ\s*)?เบี้ยขยัน")
# the text names the box itself, not a tick ("ช่อง ได้ / ไม่ได้", "ได้ ☐ ไม่ได้ ☑", "ไม่ได้ติ๊ก"): which one is ticked is not said
_BONUS_BOX_RE = re.compile(r"(?<!ไม่)ได้\s*[/☐☑□■✓✔✗✘xX()\[\]\s]*\s*ไม่ได้(?!\s*(?:รับ\s*)?เบี้ยขยัน)|ไม่ได้\s*ติ๊ก|ไม่ติ๊ก|ไม่มีติ๊ก|ไม่ได้เลือก")


def is_trip_sheet(page: dict) -> bool:
    """A driver's trip sheet (ใบลงเวลา): page_kind trip_sheet, or -- read before the reader had that kind -- a memo titled ใบลงเวลา."""
    if not isinstance(page, dict):
        return False
    if page.get("page_kind") in TRIP_KINDS:
        return True
    title = _norm(page.get("title"))
    return page.get("page_kind") in TRIP_OLD_KINDS and bool(TRIP_TITLE_RE.search(title)) and bool(TRIP_DRIVER_RE.search(title))


def is_work_page(page: dict) -> bool:
    """A page whose per-person work rows the check page shows and lets the owner fix: the summary table (บันทึกการทำงาน, an advance page
    read with work_rows) or a trip sheet."""
    return isinstance(page, dict) and (is_trip_sheet(page) or (page.get("page_kind") in WORK_PAGES and bool(page.get("work_rows"))))


def bonus_tick(text) -> str:
    """ "yes" / "no" / "": what a text says of the เบี้ยขยัน box ("เบี้ยขยัน ได้", "ไม่ได้เบี้ยขยัน", "ไม่ได้รับเบี้ยขยัน", "เบี้ยขยันได้").
    "" when it names the box rather than a tick ("ได้ / ไม่ได้ ไม่ได้ติ๊ก", "ได้ ☐ ไม่ได้ ☑") or says both (review, 29 Nov 2026)."""
    t = _norm(text)
    if _BONUS_BOX_RE.search(t):
        return ""
    no, yes = bool(_BONUS_NO_RE.search(t)), bool(_BONUS_YES_RE.search(t))
    return "" if no and yes else "no" if no else "yes" if yes else ""


def _one(found: list) -> Optional[str]:
    vals = list(dict.fromkeys(found))
    return vals[0] if len(vals) == 1 else None


def derive_trip_row(page: dict) -> dict:
    """The row of a trip sheet read before the reader gave one (owner, 29 Nov 2026: "the 7 pages already read" -- no paid re-read): its
    person ("วิน เตีย (022)" -> code 022, name วิน เตีย), its written total as the ค่าเที่ยว (else the one baht figure its summary says),
    the days its summary says (only one figure), the เบี้ยขยัน its summary says. Always unsure (derived): to be checked, or read again."""
    person, summary = _norm(page.get("person")), _norm(page.get("summary"))
    codes = [c for c in (str(x or "").strip() for x in page.get("employee_codes") or []) if c]
    m = _PERSON_CODE_RE.search(person) or _SAID_CODE_RE.search(summary) or _SAID_CODE_RE.search(_norm(page.get("title")))
    code = m.group(1) if m else (codes[0] if len(codes) == 1 else "")
    name = _norm(_PERSON_CODE_RE.sub(" ", person))
    trip = page.get("written_total")
    if _amount(trip) is None:
        trip = _one([x.replace(",", "") for x in _BAHT_RE.findall(summary)]) or _one([x.replace(",", "") for x in _EQ_RE.findall(summary)]) or ""
    days = _one(_DAYS_RE.findall(summary)) or ""
    return {"code": code, "name": name, "days": days, "ot": "", "trip": "" if trip in (None, "") else num(_amount(trip)).replace(",", ""),
            "note": "", "bonus": bonus_tick(summary), "unsure": True, "derived": True}


def work_rows_of(page: dict) -> list[dict]:
    """A work page's rows as read, before any fix: its work_rows; a trip sheet without one gets one row derived from what the reader
    did find (derive_trip_row) -- the owner confirms or fixes it on the check page. A trip sheet read before the reader returned the
    เบี้ยขยัน box: the box from the row's note ("เบี้ยขยัน ได้"), else from the page's summary (then unsure)."""
    rows = [dict(r) for r in page.get("work_rows") or [] if isinstance(r, dict)]
    if not is_trip_sheet(page):
        for r in rows:                                        # the summary has no day-by-day grid: only a วันหยุด the owner typed counts
            r.pop("off", None)
        return rows
    if not rows:
        return [derive_trip_row(page)]
    for r in rows:
        if r.get("bonus") not in BONUS_TICKS:
            b = bonus_tick(r.get("note"))
            if not b and bonus_tick(page.get("summary")):
                b, r["bonus_unsure"] = bonus_tick(page.get("summary")), True
            r["bonus"] = b
    return rows


def edit_work_rows(rows: list[dict], pe: Optional[dict]) -> list[dict]:
    """A work page's rows with the owner's fixes laid over them (line_edits["work"][page], app/inbox_ai.clean_work_edits): a fixed row takes
    the new values and loses its unsure / derived marks (ถูกแล้ว alone does just that), a deleted row leaves, an added row goes to the end. Lenient:
    a row number the page does not have is left out (the endpoint refused it when it was saved). Pure."""
    if not isinstance(pe, dict):
        return rows
    edits = pe.get("edits") if isinstance(pe.get("edits"), dict) else {}
    out = []
    for i, r in enumerate(rows):
        e = edits.get(str(i))
        if not isinstance(e, dict) or not e:
            out.append(r)
            continue
        if e.get("delete"):
            continue
        out.append({**r, **{f: e[f] for f in WORK_EDIT_FIELDS if f in e}, "unsure": False, "bonus_unsure": False, "derived": False, "edited": True,
                    **({"off_typed": True} if "off" in e else {}), **({"days_ok": e["days_ok"]} if e.get("days_ok") else {})})
    for a in pe.get("added") or []:
        if isinstance(a, dict) and (a.get("code") or a.get("name")):
            out.append({**{f: a.get(f, "") for f in WORK_EDIT_FIELDS}, "unsure": False, "added": True, "edited": True, "off_typed": "off" in a})
    return out


def trip_code(raw, branches) -> Optional[str]:
    """The staff code a trip sheet's number is: "SB-KK016" as it is, "016" / "(057)" on a paper of แก่งคอย (the file's one branch) ->
    SB-KK016 / SB-KK057 (owner, 29 Nov 2026). None: no code, or a bare number on a file of no single branch."""
    code = read_code(raw)[0]
    if code:
        return code
    m = _DIGITS_RE.match(str(raw or "").strip())
    named = set(branches or [])
    if not m or len(named) != 1 or next(iter(named)) not in BRANCH_PREFIX or int(m.group(1)) == 0:
        return None
    return f"SB-{BRANCH_PREFIX[next(iter(named))]}{int(m.group(1)):03d}"


def work_code(w: dict, branches) -> Optional[str]:
    """The staff code of a work row, on either paper: its code (trip_code -- "016" on a แก่งคอย file is SB-KK016), else a code written
    in its name. None = no code (a trip sheet's is matched by name later, kk_match; a summary row's is nobody's)."""
    return trip_code(w.get("code"), branches) or read_code(w.get("name"))[0]


def work_branch_file(f: dict) -> bool:
    """A file whose trip sheets are แก่งคอย's: its branches are exactly WORK_BRANCHES (review, 29 Nov 2026 -- a สระบุรี month-end file's
    ใบลงเวลา, or one of no branch yet, is not matched to แก่งคอย's people by name)."""
    return set(f.get("branches") or []) == set(WORK_BRANCHES)


def _work_edits(f: dict) -> dict:
    """The owner's fixes of a file's work rows: the loader's work_edits column, else as the table stores them."""
    if "work_edits" in f:
        return f["work_edits"] if isinstance(f["work_edits"], dict) else {}
    preview = f.get("preview") if isinstance(f.get("preview"), dict) else {}
    le = preview.get("line_edits") if isinstance(preview.get("line_edits"), dict) else {}
    return le.get("work") if isinstance(le.get("work"), dict) else {}


def _work_files(files: Optional[list[dict]]):
    """(file, its pages in order) of the month's end-of-month files that were read -- booked first, the newest first."""
    ranked = sorted(files or [], key=lambda f: str(f.get("uploaded_at") or ""), reverse=True)
    ranked.sort(key=lambda f: f.get("status") != "booked")
    for f in ranked:
        preview = f.get("preview") if isinstance(f.get("preview"), dict) else {}
        if not work_file(f) or (f.get("half") or preview.get("half")) == "mid":
            continue                                          # the mid-month copy has the same columns, still empty
        pages = f.get("pages") if f.get("pages") is not None else preview.get("ai_pages")
        yield f, sorted((x for x in pages or [] if isinstance(x, dict)), key=lambda x: _f(x.get("n")))


def _work_row(w: dict, f: dict, pg: dict, code: Optional[str]) -> dict:
    row = {"code": code, "name": _norm(w.get("name")), "days": _amount(w.get("days")), "ot": _amount(w.get("ot")),
           "trip": _amount(w.get("trip")), "note": _norm(w.get("note")), "unsure": bool(w.get("unsure")),
           "file": _norm(f.get("file_name")), "short": short_name(f.get("file_name")), "file_id": f.get("id"), "page": pg.get("n"), "clash": "",
           "edited": bool(w.get("edited")), "derived": bool(w.get("derived")), "off": off_list(w.get("off")),
           "off_typed": bool(w.get("off_typed")), "days_ok": _norm(w.get("days_ok"))}
    row["blank"] = (row["days"], row["ot"], row["trip"]) == (None, None, None)
    return row


def _merge_files(per_file: list[dict], out: dict) -> None:
    """One file's rows into the month's: the first file (booked, newest) wins; another file's filled row that says other numbers is a
    clash on it; an empty row says nothing against a filled one."""
    for code, row in per_file.items():
        had = out.get(code)
        if had is None or (had["blank"] and not row["blank"]):
            out[code] = row
        elif row["blank"]:
            continue
        elif (had["days"], had["ot"], had["trip"]) != (row["days"], row["ot"], row["trip"]) and not had["clash"]:
            wrote = f"{num(row['days'])} วัน" if row["days"] is not None else "ต่างกัน"
            had["clash"] = f"{row['short']} หน้า {row['page']} เขียน {wrote}"


def work_records(files: Optional[list[dict]]) -> dict[str, dict]:
    """แก่งคอย's work record (บันทึกการทำงาน, the end-of-month copy of the mid-month list with วัน / OT / ค่าเที่ยว filled in): owner,
    28 Nov 2026 -- the source of แก่งคอย's days, OT and ค่าเที่ยว, and since 29 Nov 2026 the cross-check of its drivers' trip sheets
    (trip_records, kk_row). From the drop box's read pages (work_rows, app/inbox_ai.py) with the owner's fixes (line_edits["work"],
    edit_work_rows), booked files first, the newest first. -> {code: {days, ot, trip, note, unsure, file, short, page, clash, blank,
    edited}}; clash = another file of the month says other numbers for the same person. A row without a staff code is not anyone's.
    Only the summary table: a trip sheet is trip_records', a cover nobody's. blank = his row is on the table with nothing written in it
    (SB-KK047, 11/2026): he is named, and his cells say so; another file's filled row wins over it. Pure."""
    out: dict = {}
    for f, pages in _work_files(files):
        fixes = _work_edits(f)
        mine: dict = {}                                       # this file's rows
        for pg in pages:
            if pg.get("page_kind") is not None and pg.get("page_kind") not in WORK_PAGES:
                continue                                      # a trip sheet / cover: not the summary
            for w in edit_work_rows(work_rows_of(pg), fixes.get(str(pg.get("n")))):
                code = work_code(w, f.get("branches"))       # "016" typed on แก่งคอย's summary is SB-KK016 too (review, 29 Nov 2026)
                if not code:
                    continue                                  # nobody's (the check page says so on the row)
                row = _work_row(w, f, pg, code)
                if code in mine:                              # the same code twice in one file: a misread code -- not trusted
                    if row["blank"]:
                        continue
                    if mine[code]["blank"]:
                        mine[code] = row
                        continue
                    mine[code]["clash"] = f"รหัสนี้มี 2 บรรทัดในไฟล์เดียวกัน (หน้า {mine[code]['page']} และ {row['page']}: {row['name']})"
                    continue
                mine[code] = row
        _merge_files(mine, out)
    return out


def trip_records(files: Optional[list[dict]]) -> dict:
    """แก่งคอย's drivers' trip sheets (ใบลงเวลา; owner, 29 Nov 2026: the main source of a driver's days and ค่าเที่ยว), as work_records
    reads the summary, the owner's fixes laid over them: {"by_code": {code: row}, "loose": [rows with no staff code -- matched by name
    later, kk_match]}. A row: work_records' shape + bonus ("yes" / "no" / "": the ได้ / ไม่ได้ box), bonus_unsure, derived (made from an
    old read's person and written total), twin (another sheet of the file read with the very same days and ค่าเที่ยว -- a page read as
    its neighbour). A bare number is the file's branch's code (trip_code: "016" -> SB-KK016). Pure."""
    out: dict = {}
    loose: list = []
    for f, pages in _work_files(files):
        if not work_branch_file(f):
            continue                                          # another branch's paper (or none yet): not แก่งคอย's sheets
        fixes = _work_edits(f)
        mine: dict = {}
        mine_loose: list = []
        for pg in pages:
            if not is_trip_sheet(pg):
                continue
            for w in edit_work_rows(work_rows_of(pg), fixes.get(str(pg.get("n")))):
                code = work_code(w, f.get("branches"))
                row = {**_work_row(w, f, pg, code), "bonus": w.get("bonus") if w.get("bonus") in BONUS_TICKS else "",
                       "bonus_unsure": bool(w.get("bonus_unsure")), "raw_code": _norm(w.get("code")), "twin": ""}
                if not code:
                    if row["name"] and not row["blank"]:
                        mine_loose.append(row)
                    continue
                if code in mine:
                    if row["blank"]:
                        continue
                    if mine[code]["blank"]:
                        mine[code] = row
                        continue
                    mine[code]["clash"] = f"ใบลงเวลาของรหัสนี้มี 2 ใบในไฟล์เดียวกัน (หน้า {mine[code]['page']} และ {row['page']})"
                    continue
                mine[code] = row
        filled = [r for r in [*mine.values(), *mine_loose] if not r["blank"] and r["trip"]]
        for r in filled:                                      # two people's sheets read with the very same numbers: one misread
            if r["edited"]:
                continue                                      # the owner checked this sheet against its scan (ถูกแล้ว / fixed): said once is enough
            same = [x for x in filled if x is not r and (x["days"], x["trip"]) == (r["days"], r["trip"])]
            if same:
                r["twin"] = (f"ใบลงเวลาหน้า {', '.join(str(x['page']) for x in same)} อ่านได้ {num(r['days']) + ' วัน ' if r['days'] is not None else ''}"
                             f"ค่าเที่ยว {money(r['trip'])} เท่ากันทุกช่อง — ตรวจกระดาษ แล้วกด ถูกแล้ว ถ้าตรงกับรูป")
        _merge_files(mine, out)
        have = {name_key(r["name"]) for r in loose}
        for r in mine_loose:                                  # names only: every file's, the first file's (booked, newest) per name
            if name_key(r["name"]) not in have:
                loose.append(r)
                have.add(name_key(r["name"]))
    return {"by_code": out, "loose": loose}


NAME_MATCH = 0.75                                  # how alike a name on a paper must be to be someone's, with no code (kk_match)


def name_like(paper, e: dict) -> float:
    """How alike a name written on a paper is to an employee's name or nickname, 0..1 (titles and brackets off): "เต่าโกอู" and
    เต่งโกอู 0.88, and ต้อม far below. Pure."""
    a = name_key(paper).replace(" ", "")
    return max((SequenceMatcher(None, a, b).ratio() for b in (name_key(e.get("full_name")).replace(" ", ""),
                                                                      name_key(e.get("nickname")).replace(" ", "")) if a and b), default=0.0)


def kk_match(trips: dict, employees: list[dict]) -> dict:
    """The trip sheets with a person each: a sheet with only a name ("เต่าโกอู") is the one แก่งคอย employee whose name or nickname it is
    (name_like >= NAME_MATCH) -- only when exactly one is (owner, 29 Nov 2026); a sheet whose code is nobody's is unmatched too. ->
    {"by_code": {code: row}, "unmatched": [rows]}. Pure."""
    by_code = dict(trips.get("by_code") or {})
    staff = [e for e in employees if e.get("branch") in WORK_BRANCHES]
    codes = {(e.get("code") or "").upper() for e in staff}
    unmatched = [r for c, r in by_code.items() if c not in codes]
    for c in [c for c in by_code if c not in codes]:
        by_code.pop(c)
    for r in trips.get("loose") or []:
        who = [e for e in staff if e.get("status") == "active" and name_like(r["name"], e) >= NAME_MATCH]
        code = (who[0].get("code") or "").upper() if len(who) == 1 else None
        if code and code not in by_code:
            by_code[code] = {**r, "code": code, "by_name": True}
        else:
            unmatched.append(r)
    return {"by_code": by_code, "unmatched": unmatched}


TITLES_SOURCE_WORK = {"days": "วันทำงาน", "ot": "OT ", "trip": "ค่าเที่ยว"}


def _where(r: dict) -> str:
    return f"{r.get('short')} หน้า {r.get('page')}"


def _work_value(field: str, v) -> str:
    return f"{num(v)} วัน" if field == "days" else f"{num(v)} ชม." if field == "ot" else money(v)


def _cross(field: str, sheet: dict, base: dict) -> Optional[str]:
    """The two papers' figures for a field they write differently, else None."""
    mine, theirs = sheet.get(field), base.get(field)
    if mine is None or theirs is None or (mine == theirs if field == "days" else abs(mine - theirs) <= 1):
        return None
    return (f"ใบลงเวลา หน้า {sheet.get('page')}: {_work_value(field, mine)} · "
            f"บันทึกการทำงาน หน้า {base.get('page')}: {_work_value(field, theirs)}")


def _refs(*rows) -> list:
    return [{"to": "check", "file": r.get("file_id"), "n": r.get("page"), "say": say} for r, say in rows if r is not None]


DERIVED_WORDS = "อ่านจากคำอธิบายหน้า (หน้านี้อ่านก่อนมีตารางใบลงเวลา) — ตรวจกับรูป หรืออ่านหน้านี้ใหม่"
NOT_DRIVER = "กลุ่มนี้ไม่ใช่ พขร. (KK-DRV)"


def papers_agree(sheet: Optional[dict], table: Optional[dict]) -> bool:
    """The time card and the summary row of one code say the same days, ค่าเที่ยว and OT (an OT the card does not write is the summary's):
    two papers read apart from each other that give the same figures leave nothing to ask about the reading (owner, 29 Dec 2026: "i
    shouldnt have had to click ถูกแล้ว when you have all the data"). Pure."""
    if not sheet or not table or sheet.get("blank") or table.get("blank") or sheet.get("days") is None:
        return False
    return (sheet["days"] == table.get("days") and abs(_f(sheet.get("trip")) - _f(table.get("trip"))) < 0.005
            and (sheet.get("ot") is None or _f(sheet.get("ot")) == _f(table.get("ot"))))


def kk_row(table: Optional[dict], sheet: Optional[dict], need_sheet: bool = False, driver: bool = True) -> Optional[dict]:
    """A แก่งคอย person's work row. The time card is the source and the summary its copy (owner, 29 Dec 2026: "the summary is copied from
    the timecard so if something doesnt match the copying is the problem not the card"): with a trip sheet, its days, ค่าเที่ยว and OT
    (each, when written there -- else the summary's); a field the summary writes differently is `cross` {field: "ใบลงเวลา หน้า 12:
    7,458 · บันทึกการทำงาน หน้า 7: 4,458"}, a quiet note, never a hold. A sheet and no summary row is fine (said). No sheet: the summary
    row as it is -- for a driver who should have one (need_sheet: KK-DRV on ค่าเที่ยว) amber "ไม่มีใบลงเวลา". driver False (not KK-DRV):
    the same, his group said (until 29 Dec 2026 such a person was paid from the summary). -> work_records' row shape + said, cross,
    extra [(text, amber)], refs, use (the paper paid where they differ), sheet (the trip sheet row or None), table (the summary row
    or None); None = neither. Pure."""
    if sheet is None or sheet.get("blank"):
        if table is None:
            return None
        if not need_sheet:
            return table
        why = f"ใบลงเวลา ({_where(sheet)}) ไม่ได้เขียนวัน / ค่าเที่ยว" if sheet is not None else "ไม่มีใบลงเวลา"
        return {**table, "extra": [(why, True)], "sheet": None, "table": table,
                "refs": [{"to": "check", "file": table.get("file_id"), "n": table.get("page"), "say": "บันทึกการทำงาน"}]}
    base = table if table is not None and not table.get("blank") else None
    w = {**sheet, "sheet": sheet, "table": table, "cross": {}, "extra": [], "src": "trip", "use": "ใบลงเวลา"}
    w["said"] = f"ตามใบลงเวลา ({_where(sheet)})" + (" แก้โดยเจ้าของ" if sheet.get("edited") else "")
    for field in ("days", "ot", "trip"):
        mine, theirs = sheet.get(field), (base or {}).get(field)
        if mine is None and theirs is not None:
            w[field] = theirs
            w["extra"].append((f"{TITLES_SOURCE_WORK[field]}ตามบันทึกการทำงาน ({_where(base)}) — ใบลงเวลาไม่ได้เขียน", False))
        elif base is not None and _cross(field, sheet, base):
            w["cross"][field] = _cross(field, sheet, base)
    w["blank"] = (w["days"], w["ot"], w["trip"]) == (None, None, None)
    w["off_from"] = "trip" if sheet.get("off") is not None else ""
    if sheet.get("off") is None and base is not None and base.get("off") is not None:
        w["off"], w["off_from"], w["off_typed"] = base["off"], "table", True      # typed on his summary row
    if base is None:
        w["extra"].append(("ไม่มีในบันทึกการทำงาน" if table is None else "บันทึกการทำงานมีชื่อแต่ไม่ได้เขียนตัวเลข", False))
    elif not w["cross"]:
        w["extra"].append((f"ตรงกับบันทึกการทำงาน ({_where(base)})", False))
    if sheet.get("derived"):
        w["extra"].append((DERIVED_WORDS, True))
        w["unsure"] = False                                   # said once, as the reason above
    if sheet.get("twin"):
        w["extra"].append((sheet["twin"], True))
    if not driver:
        w["extra"].append((f"{NOT_DRIVER} — ถ้าเป็นคนขับ ตั้งกลุ่มเป็น KK-DRV", False))
    if sheet.get("by_name"):
        w["extra"].append((f"ใบลงเวลาไม่มีรหัส จับคู่จากชื่อ {sheet.get('name')}", False))
    w["refs"] = _refs((sheet, "ใบลงเวลา"), (table, "บันทึกการทำงาน"))
    return w


SLIP_PAPER = "ใบลงเวลา ผลิต"
SLIP_BRANCH = "แก่งคอย"
SLIP_NOT_FOR = ("พนักงานขับรถ", "เด็กรถ")           # they fill a trip sheet, never a ผลิต slip (= timeslip.TRIP_SHEET_POSITIONS)
SLIP_GO = {"to": "slips", "branch": SLIP_BRANCH, "say": "ใบลงเวลา"}      # the ใบลงเวลา card of that branch (static/payroll.js pwGoHref)


def slip_records(source: Optional[dict]) -> dict:
    """แก่งคอย's CHECKED ผลิต time slips (the ใบลงเวลา page, app/timeslip.slips_for(month, "แก่งคอย"); owner, 27 Dec 2026: "Pay from the
    time sheets"), per person in work_records' row shape. source = _read's "kk_slips" ({"got": slips_for}); None = that read failed.
    -> {"by_code": {code: row}, "pending": {codes whose slip is read and not checked yet -- never paid}, "sheet": the month has a
    แก่งคอย slip sheet, "failed"}. A row: days = the slip's own สรุป box (the checker's figure), else the rows counted; ot = the box,
    else the รวม row, else the OT cells added up; counted / ot_rows = what the rows give (a shift pair with a time in it is a shift,
    both pairs on one date = "2 แรง" = 2); box_days / box_ot = the box as written (None: blank or unreadable); dates = [(date,
    worth)] of the shifts. Pure."""
    if source is None:
        return {"by_code": {}, "pending": set(), "sheet": False, "failed": True}
    got = source.get("got") if isinstance(source, dict) else None
    out: dict = {"by_code": {}, "pending": set(), "sheet": False, "failed": False}
    if not isinstance(got, dict) or not got.get("sheet_id"):
        return out
    out["sheet"] = True
    out["pending"] = {str(x.get("code") or "").upper() for x in got.get("pending") or [] if x.get("code")}
    for s in got.get("slips") or []:
        code = str(s.get("code") or "").upper()
        if not code or code in out["by_code"]:
            continue
        dates, ot_rows = [], 0
        for r in s.get("rows") or []:
            d = _d(r.get("date"))
            worth = float(bool(r.get("d_in") or r.get("d_out"))) + float(bool(r.get("n_in") or r.get("n_out")))
            if r.get("status") == "marked":           # a slip marked on the date numbers, the day confirmed มา (timeslip.marks_view)
                worth = 1.0
            if isinstance(r.get("worth"), (int, float)) and not isinstance(r.get("worth"), bool):
                worth = float(r["worth"])             # as the ใบลงเวลา page counts it (timeslip.row_worth: a short second pair is OT time)
            if d and worth:
                dates.append((d, worth))
            ot_rows += r["ot"] if isinstance(r.get("ot"), int) and not isinstance(r.get("ot"), bool) else 0
        box = s.get("summary") or {}
        counted = sum(w for _d0, w in dates)
        counted = int(counted) if counted == int(counted) else counted
        box_days, box_ot, row_ot = box.get("total_days"), box.get("total_ot"), box.get("total_ot_row")
        out["by_code"][code] = {
            "code": code, "name": "", "days": box_days if box_days is not None else counted,
            "ot": box_ot if box_ot is not None else row_ot if row_ot is not None else ot_rows, "trip": None, "note": "", "unsure": False,
            "file": SLIP_PAPER, "short": SLIP_PAPER, "page": s.get("page"), "file_id": None, "clash": "", "blank": False, "edited": False,
            "off": None, "src": "slip", "slip_id": s.get("slip_id"), "pos": s.get("pos"), "counted": counted, "ot_rows": ot_rows,
            "box_days": box_days, "box_ot": box_ot, "row_ot": row_ot, "dates": dates,
            "box_note": str(box.get("remark") or "").strip() if box.get("remark_both") else ""}
    return out


_BAHT = re.compile(r"(\d[\d,]*(?:\.\d+)?)\s*บาท")


def slip_note_line(note: str, trip) -> Optional[tuple]:
    """A note written in a ผลิต slip's สรุป box (SB-KK055, Dec 2026: "ไปเป็นเด็กรถ CP ... 4 เที่ยว 200 บาท") beside the summary's
    ค่าเที่ยว: the slip pays days and OT only, so money the note names reaches pay through the summary, once -- (words, amber); amber
    when the note names baht and the summary's ค่าเที่ยว is none of its figures. None: no note. Pure."""
    if not note:
        return None
    said = f"หมายเหตุในใบลงเวลา: {note}"
    sums = [float(x.replace(",", "")) for x in _BAHT.findall(note)]
    if not sums:
        return said, False
    if not trip:
        return f"{said} — บันทึกการทำงานไม่มีค่าเที่ยว — ตรวจกระดาษ", True
    if any(abs(x - trip) < 0.005 for x in sums):
        return f"{said} — บันทึกการทำงานมีค่าเที่ยว {trip:,.2f} ตรงกับในหมายเหตุ (จ่ายครั้งเดียว ตามบันทึกการทำงาน)", False
    return f"{said} — บันทึกการทำงานมีค่าเที่ยว {trip:,.2f} ไม่ตรงกับในหมายเหตุ — ตรวจกระดาษ", True


def kk_slip_row(table: Optional[dict], slip: dict) -> dict:
    """A แก่งคอย person paid from his checked ผลิต slip (owner, 27 Dec 2026): the slip's days and OT, the summary (บันทึกการทำงาน) only
    compared -- a figure the two write differently is `cross` (both said, quietly: the slip is paid, the summary is its copy; owner,
    29 Dec 2026).
    ค่าเที่ยว and the note column (เบี้ยขยัน) stay the summary's: a slip has neither. The slip's own box against its rows: amber with
    both, never explained (extra). -> kk_row's shape (sheet None: no driver's trip sheet) + only {field:
    [amber words of that cell alone]}. Pure."""
    base = table if table is not None and not table.get("blank") else None
    where = f"หน้า {slip.get('page')}"
    # name "": the slip was matched to him on the ใบลงเวลา page -- the summary's spelling of his name is no doubt here
    w = {**slip, "name": "", "trip": (base or {}).get("trip"), "note": (base or {}).get("note") or "", "sheet": None, "table": table,
         "cross": {}, "extra": [], "only": {}, "use": "ใบลงเวลา", "said": f"ตาม{SLIP_PAPER} ที่ตรวจแล้ว ({where})"}
    for field in ("days", "ot"):
        mine, theirs = slip.get(field), (base or {}).get(field)
        if field == "ot":
            mine, theirs = mine or 0, (theirs or 0) if base is not None else None
        if mine is not None and theirs is not None and mine != theirs:
            w["cross"][field] = (f"ใบลงเวลา {where}: {_work_value(field, mine)} · "
                                 f"บันทึกการทำงาน หน้า {base.get('page')}: {_work_value(field, theirs)}")
    if slip.get("box_days") is None:
        w["only"]["days"] = [f"ช่องสรุปวันทำงานในใบว่างหรืออ่านไม่ได้ — นับจากช่องเวลาได้ {num(slip['counted'])} วัน"]
    elif slip["box_days"] != slip["counted"]:
        w["only"]["days"] = [f"ช่องสรุปในใบเขียน {num(slip['box_days'])} วัน แต่นับจากช่องเวลาได้ {num(slip['counted'])} วัน — ตรวจใบลงเวลา"]
    if slip.get("box_ot") is not None and slip["box_ot"] != slip["ot_rows"]:
        w["only"]["ot"] = [f"ช่องสรุปในใบเขียน OT {num(slip['box_ot'])} ชม. แต่รวมจากช่อง OT ได้ {num(slip['ot_rows'])} ชม. — ตรวจใบลงเวลา"]
    elif slip.get("box_ot") is None and slip.get("row_ot") is not None and slip["row_ot"] != slip["ot_rows"]:
        w["only"]["ot"] = [f"แถวรวมในใบเขียน OT {num(slip['row_ot'])} ชม. แต่รวมจากช่อง OT ได้ {num(slip['ot_rows'])} ชม. — ตรวจใบลงเวลา"]
    if base is None:
        w["extra"].append(("ไม่มีในบันทึกการทำงาน" if table is None else "บันทึกการทำงานมีชื่อแต่ไม่ได้เขียนตัวเลข", False))
    elif not w["cross"]:
        w["extra"].append((f"ตรงกับบันทึกการทำงาน ({_where(base)})", False))
    noted = slip_note_line(slip.get("box_note") or "", w["trip"])
    if noted:
        w["extra"].append(noted)
    w["refs"] = [dict(SLIP_GO), *_refs((table, "บันทึกการทำงาน"))]
    return w


def kk_work(table: Optional[dict], sheet: Optional[dict], slips: Optional[dict], code: str, need_sheet: bool = False,
            driver: bool = True) -> Optional[dict]:
    """A แก่งคอย person's work row, whichever paper pays him: a driver / เด็กรถ from his trip sheet (kk_row); anyone else from his
    checked ผลิต slip when he has one (kk_slip_row), else the summary -- amber once the month has a แก่งคอย slip sheet and his slip is
    missing or not checked yet, or when the slips could not be read. slips = slip_records' answer (None / {}: nobody asked). Pure."""
    slips = slips or {}
    if driver:
        return kk_row(table, sheet, need_sheet=need_sheet, driver=True)
    mine = (slips.get("by_code") or {}).get(code)
    if mine is not None:
        return kk_slip_row(table, mine)
    w = kk_row(table, sheet, need_sheet=need_sheet, driver=False)
    why = (f"โหลด{SLIP_PAPER} ไม่สำเร็จ — ใช้บันทึกการทำงานไปก่อน" if slips.get("failed")
           else f"{SLIP_PAPER} ของคนนี้ยังไม่ได้ตรวจ — ใช้บันทึกการทำงานไปก่อน" if code in (slips.get("pending") or ())
           else f"ไม่มี{SLIP_PAPER} ของคนนี้ — ใช้บันทึกการทำงาน" if slips.get("sheet") else "")
    if w is None or not why:
        return w
    refs = w.get("refs") or check_refs([w], "บันทึกการทำงาน")
    return {**w, "extra": [*(w.get("extra") or []), (why, True)], "refs": [*refs, dict(SLIP_GO)]}


def slips_of(p: dict, slips: Optional[dict]) -> Optional[dict]:
    """slip_records' answer for someone who hands in a ผลิต slip; None for whoever fills a trip sheet by his position (a driver whose
    pay group is not KK-DRV yet is never "missing" a slip he does not fill)."""
    return None if (p.get("position") or "").strip().startswith(SLIP_NOT_FOR) else slips


def slip_days(w: dict, first: date, last: date) -> dict:
    """The worked DATES of someone paid from his ผลิต slip, as kk_days gives them from a วันหยุด: his shifts inside his span, when they
    add up to the days paid -- {"state": "ok" (dated [(date, worth, "slip")]) | "mismatch", "dated", "count", "days"}. Pure."""
    dated = [(d, worth, "slip") for d, worth in w.get("dates") or [] if first <= d <= last]
    count = sum(x[1] for x in dated)
    ok = w.get("days") is not None and abs(count - w["days"]) < 0.005
    return {"state": "ok" if ok else "mismatch", "dated": dated if ok else None, "count": count, "days": w.get("days")}


def slip_days_words(kd: dict) -> str:
    return (f"ใบลงเวลาจ่าย {num(kd['days'])} วัน แต่ช่องเวลาในงวดของเขานับได้ {num(kd['count'])} วัน"
            " — ตรวจใบลงเวลา")


SLIP_CUTS = {"half": "ครึ่งวัน", "unpaid": "ไม่จ่าย"}            # the ตรวจสแกน decisions that take time off a slip's days
SLIP_CUT_LOST = "โหลดการตัดสินหน้าเวลาทำงานไม่สำเร็จ — ยังไม่ได้หักวันตามตรวจสแกน"


def slip_cut(w: dict, reviews: Optional[list], first: date, last: date) -> Optional[dict]:
    """The owner's ตรวจสแกน decisions on the days of someone paid from his checked ผลิต slip (owner, 29 Dec 2026: he checks the slip
    first, the scan table second, and his decision there is the final one -- "a ครึ่งวัน or ไม่จ่าย on the timetable comes off the slip's
    days, on its own line on the pay page"). Only on a date the slip claims, inside his span: ครึ่งวัน takes half a day off, ไม่จ่าย the
    day's whole worth (2 on a "2 แรง" day). Every other decision (อนุมัติ, ควบกะ, ค่าแรงเต็ม + หักเงิน -- its fine is a fine, as before)
    and a day nobody decided leave the slip's days alone; OT is never touched (he changes it on the slip). reviews = his
    attendance_reviews rows. -> None (nothing to take off) | {"slip": the slip's days, "off", "paid", "items": [{date, decision, off}],
    "text"}. Pure."""
    if w.get("days") is None:
        return None
    worth = {d: x for d, x in w.get("dates") or [] if first <= d <= last and x > 0}
    items, seen = [], set()
    for r in sorted(reviews or [], key=lambda r: str(r.get("work_date") or "")):
        day, decision = _d(r.get("work_date")), r.get("decision")
        if day is None or day in seen or day not in worth or decision not in SLIP_CUTS:
            continue
        seen.add(day)
        items.append((day, decision, min(0.5, worth[day]) if decision == "half" else float(worth[day])))
    if not items:
        return None
    off = round(sum(x for _d0, _k, x in items), 2)
    paid = max(round(_f(w["days"]) - off, 2), 0)
    paid = int(paid) if paid == int(paid) else paid
    said = " · ".join(f"{SLIP_CUTS[k]} {d.day:02d}/{d.month:02d} (หัก {num(x)})" for d, k, x in items)
    return {"slip": w["days"], "off": off, "paid": paid, "items": [{"date": d.isoformat(), "decision": k, "off": x} for d, k, x in items],
            "text": f"ใบลงเวลา {num(w['days'])} วัน − ตรวจสแกน {num(off)} วัน = จ่าย {num(paid)} วัน · {said}"}


def cut_dated(dated: Optional[list], cut: dict) -> Optional[list]:
    """His dated days less the cut: each cut date paid its worth less what was taken off (a date left with nothing is dropped). Pure."""
    if dated is None:
        return None
    off = {_d(x["date"]): x["off"] for x in cut["items"]}
    return [(d, round(worth - off.get(d, 0), 2), kind) for d, worth, kind in dated if worth - off.get(d, 0) > 0.005]


def kk_bonus(w: Optional[dict], days, period_days: int) -> dict:
    """เบี้ยขยัน of a แก่งคอย driver (owner, 29 Nov 2026): the ได้ / ไม่ได้ tick on his trip sheet decides; with no tick (or no sheet), the
    แก่งคอย rule -- "we allow for 4 rest days per month": days >= the period's days - KK_REST_DAYS. The summary's own word (เบี้ยขยัน /
    เบี้ยขยัน ไม่ได้), if any, is only compared: amber when it says otherwise. -> {"kk": True, "give": True | False | None (days not
    known), "how", "why", "state", "src", "short" (why not, for the งดเบี้ยขยัน line), "by_days"}. Pure."""
    sheet, table = (w.get("sheet"), w.get("table")) if w is not None and "sheet" in w else (None, w)
    word = work_bonus(table)
    word_give = word["give"] if word else None
    tick = (sheet or {}).get("bonus") or ""
    why: list = []
    state = "ok"
    if tick in ("yes", "no"):
        give = tick == "yes"
        how = f"ใบลงเวลา ({_where(sheet)}) ติ๊ก {'ได้' if give else 'ไม่ได้'}"
        src, short, by_days = "ใบลงเวลา", "" if give else "ใบลงเวลาติ๊ก ไม่ได้", False
        # a pale sheet whose figures the summary repeats, and a tick the days bear out: nothing left to ask
        borne = papers_agree(sheet, table) and not sheet.get("clash") and days is not None and give == (days >= period_days - KK_REST_DAYS)
        if (sheet.get("unsure") or sheet.get("bonus_unsure") or sheet.get("derived") or sheet.get("clash")) and not borne:
            state = "carry"
            why.append("ติ๊กเบี้ยขยันอ่านจากคำอธิบายหน้า — ตรวจกับรูป" if sheet.get("derived") or sheet.get("bonus_unsure") else "ใบลงเวลาอ่านไม่ชัด ดูกระดาษ")
    else:
        if days is None:
            return {"kk": True, "give": None, "how": "", "why": "ยังไม่รู้วันทำงาน", "state": "miss", "src": "วันทำงาน", "short": "", "by_days": True}
        off = period_days - days
        give = days >= period_days - KK_REST_DAYS
        src, by_days = "วันทำงาน", True
        how = (f"ทำงาน {num(days)} จาก {period_days} วัน (แก่งคอยหยุดได้ {KK_REST_DAYS} วัน)"
               + (" · ใบลงเวลาไม่ได้ติ๊กได้ / ไม่ได้" if sheet is not None else " · ไม่มีใบลงเวลา" if w else ""))
        short = "" if give else f"หยุดเกิน {KK_REST_DAYS} วัน (หยุด {num(off)} วัน)"
    if word_give is not None and word_give != give:
        state = "carry" if by_days else state                 # the card's own tick stands; the summary is its copy
        why.append(f"บันทึกการทำงาน ({word['where']}) เขียน “{word['say']}” แต่{'ใบลงเวลาติ๊ก' if not by_days else 'ตามวันทำงาน'} "
                   f"{'ได้' if give else 'ไม่ได้'} — ตรวจกระดาษ")
    return {"kk": True, "give": give, "how": how, "why": " · ".join(why), "state": state, "src": src, "short": short, "by_days": by_days}


WORK_NOBODY = "ไม่มีรหัสพนักงาน — หน้าคำนวณเงินเดือนไม่ใช้แถวนี้ (ใส่รหัส เช่น SB-KK016 หรือ 016)"
WORK_BY_NAME = "ไม่มีรหัส — หน้าคำนวณเงินเดือนจับคู่จากชื่อ (ถ้าชื่อตรงกับพนักงานแก่งคอยคนเดียว)"
WORK_NOT_USED = "ไฟล์นี้ไม่ใช่ของแก่งคอยไฟล์เดียว — หน้าคำนวณเงินเดือนไม่ใช้ใบลงเวลานี้"


def _compare_words(say: str, other: dict, far: bool = False) -> str:
    """far = the other paper is in another file of the month: the file is named (and its money written in full, 7,420.00)."""
    trip = f"{other['trip']:,.2f}" if far and other["trip"] else money(other["trip"])
    bits = [f"{num(other['days'])} วัน" if other["days"] is not None else "", f"ค่าเที่ยว {trip}" if other["trip"] else "",
            f"OT {num(other['ot'])} ชม." if other["ot"] else ""]
    return f"{say}{' ' + other['short'] if far else ''} หน้า {other['page']}: " + (" · ".join(x for x in bits if x) or "ไม่ได้เขียนตัวเลข")


def month_work_files(month: str, skip=None) -> list[dict]:
    """The month's other files whose work rows the pay page reads (the drop box's check page compares a time sheets file with the
    month-end file's summary, and the other way round; 27 Dec 2026): the pay page's own select, without the file opened. A failed
    read gives [] -- the page then compares within the file only."""
    from app import supabase
    if not re.fullmatch(r"20\d\d-(0[1-9]|1[0-2])", str(month or "")):
        return []
    try:
        rows = supabase.select_all("inbox_files", {"select": SELECTS["advance_files"], "month": f"eq.{month}", "kind": "eq.scan",
                                                   "status": f"in.({','.join(WORK_STATUSES)})", "order": "uploaded_at.desc,id.asc"})
    except (supabase.SupabaseError, httpx.HTTPError):
        logger.exception("payroll: the month's work files")
        return []
    return [r for r in rows or [] if isinstance(r, dict) and r.get("id") != skip and work_file(r)]


def work_pages_view(preview: dict, branches=None, half=None, others: Optional[list] = None) -> dict:
    """For the check page (static/inboxcheck.js, GET -- reads only): per work page of a file {"<page>": {"kind": "table" | "trip",
    "rows": [the rows as read -- work_rows_of, never with the fixes, which the page lays over them], "codes": [the staff code each row
    is, WITH its saved fix: "016" -> SB-KK016], "added": {"<added id>": that added row's code}, "compare": {"<row index>" | "+<added
    id>": the other paper's figures for that person in this file, with the owner's saved fixes -- or why the row is nobody's},
    "differ": {same keys: True when they disagree, or the row is nobody's}, "other": {same keys: {"n": the other paper's page, "key":
    that person's row there ("<row index>" | "+<added id>"), "say": "บันทึกการทำงาน" | "ใบลงเวลา"}} -- where the check page copies
    figures across or fixes the other paper in place (owner, 29 Nov 2026: "no place for me to edit total when its a reading error
    like this"), "unused": why the pay page does not use this page ("")}}. Codes and comparisons are of the rows as saved (review,
    29 Nov 2026: a code fixed 028 -> 029 compared the old person). A mid-month file gives nothing: the pay page reads only the
    end-of-month copy. others (month_work_files): the month's other files -- a person whose other paper is not in this file is
    compared with theirs, the file named (27 Dec 2026: the time sheets mailed apart from the summary); nothing is copied across
    files, each is fixed on its own page. Pure."""
    preview = preview or {}
    if (half or preview.get("half")) == "mid":
        return {}
    pages = [p for p in preview.get("ai_pages") or [] if isinstance(p, dict)]
    le = preview.get("line_edits") if isinstance(preview.get("line_edits"), dict) else {}
    fixes = le.get("work") if isinstance(le.get("work"), dict) else {}
    branches = list(branches or []) or ([preview.get("branch")] if preview.get("branch") else [])
    f = {"id": None, "file_name": "", "status": "read", "half": "end", "branches": branches, "pages": pages, "work_edits": fixes}
    used = work_branch_file(f)
    table = work_records([f])
    trips = trip_records([f])["by_code"]
    far_table = work_records(others) if others else {}
    far_trips = trip_records(others)["by_code"] if others and used else {}
    month = str(preview.get("month") or "")
    period = period_bounds(month) if re.fullmatch(r"20\d\d-(0[1-9]|1[0-2])", month) else None
    shown = []                                                # (page, trip?, rows as read, [(key, row as saved, gone, code)])
    for p in pages:
        if not is_work_page(p):
            continue
        rows = work_rows_of(p)
        if period:                                            # the วันหยุด box shows no 31 the period has not (owner, 29 Dec 2026)
            for r in rows:
                if (off := off_list(r.get("off"))) is not None:
                    r["off"] = period_off(off, *period)
        pe = fixes.get(str(p.get("n"))) if isinstance(fixes.get(str(p.get("n"))), dict) else {}
        edits = pe.get("edits") if isinstance(pe.get("edits"), dict) else {}
        keyed = []                                            # (key, the row as saved -- a deleted one too, it keeps its place)
        for i, r in enumerate(rows):
            e = edits.get(str(i)) if isinstance(edits.get(str(i)), dict) else {}
            keyed.append((str(i), {**r, **{k: e[k] for k in WORK_EDIT_FIELDS if k in e}}, bool(e.get("delete"))))
        for a in pe.get("added") or []:
            if isinstance(a, dict) and a.get("id"):
                keyed.append((f"+{a['id']}", a, False))
        shown.append((p, is_trip_sheet(p), rows, [(k, r, gone, work_code(r, branches) or "") for k, r, gone in keyed]))
    where: dict = {}                                          # (trip?, code, page) -> the row key the record is (its first filled row)
    for p, trip, _rows, keyed in shown:
        for key, r, gone, code in keyed:
            if gone or not code:
                continue
            filled = any(_amount(r.get(k)) is not None for k in ("days", "ot", "trip"))
            spot = (trip, code, p.get("n"))
            if spot not in where or (filled and not where[spot][1]):
                where[spot] = (key, filled)
    out: dict = {}
    for p, trip, rows, keyed in shown:
        codes, added, compare, differ, other, copied = [], {}, {}, {}, {}, {}
        for key, r, gone, code in keyed:
            if key.startswith("+"):
                added[key[1:]] = code
            else:
                codes.append(code)
            if gone or (trip and not used):
                continue
            if not code:
                if trip and _norm(r.get("name")):
                    compare[key] = WORK_BY_NAME
                else:
                    compare[key], differ[key] = WORK_NOBODY, True
                continue
            theirs = (table if trip else trips).get(code)
            mine = (trips if trip else table).get(code)
            # the same code on a second sheet / row of the file (a misread code): the pay page takes the first, so this one is not his
            # record -- compared with his record's other paper and given a place to copy to, it would put its own figures there (review,
            # 29 Nov 2026: a second sheet read as 022 offered "ใช้ของใบนี้ ... ที่หน้า 7 ด้วย", and the pay page stayed amber)
            if mine and not (mine.get("page") == p.get("n") and where.get((trip, code, p.get("n")), (None,))[0] == key):
                compare[key] = (f"รหัสนี้มี{'อีกใบ' if trip else 'อีกแถว'}ในไฟล์นี้ (หน้า {mine.get('page')}) — หน้าคำนวณเงินเดือนใช้"
                                f"{'ใบ' if trip else 'แถว'}นั้น ตรวจรหัสกับรูป")
                differ[key] = True
                continue
            far = False
            if not theirs or theirs.get("blank"):
                theirs = (far_table if trip else far_trips).get(code)
                far = True
            if not theirs or theirs.get("blank"):
                if trip:
                    compare[key] = "ไม่มีในบันทึกการทำงาน"
                continue
            say = "บันทึกการทำงาน" if trip else "ใบลงเวลา"
            compare[key] = _compare_words(say, theirs, far)
            spot = None if far else where.get((not trip, code, theirs.get("page")))
            if spot and (not trip or used):
                other[key] = {"n": theirs.get("page"), "key": spot[0], "say": say}
            if mine and not mine.get("blank"):
                differ[key] = any(mine[k] is not None and theirs[k] is not None and (mine[k] != theirs[k] if k == "days" else abs(mine[k] - theirs[k]) > 1)
                                  for k in ("days", "trip", "ot"))
                copied[key] = differ[key]                     # only the copy is off: a quiet note, the card is paid
                if far and not differ[key]:                   # no "open that page" link to say it: the words do
                    compare[key] += " · ตรงกัน"
        out[str(p.get("n"))] = {"kind": "trip" if trip else "table", "rows": rows, "codes": codes, "added": added, "compare": compare,
                                "differ": differ, "copied": copied, "other": other, "unused": WORK_NOT_USED if trip and not used else ""}
    return out


OLD_READ = "อ่านก่อนมีช่องส่วนกลาง / ความผิด"
REREAD = "ต้องกด “อ่านหน้านี้ใหม่” ในหน้าตรวจเอกสาร"


def no_advance(failed: bool = False) -> dict:
    """What advance_view gives for a month with no list at all (failed = the drop box could not be read)."""
    return {"lists": [], "by_person": {}, "branches": {}, "clashed": {}, "deduct": {}, "failed": failed}


def advance_view(files: Optional[list[dict]], employees: list[dict]) -> dict:
    """Who drew what: {lists (advance_lists, each line now with "employee" = an id or None, "how" and "clash"), by_person {employee
    id: his lines}, branches {branch: {lists, people, total, booked, files, why, complete, named, kinds}}, failed}. files = None: the
    drop box could not be read. named = the staff codes the branch's lists carry; kinds = the code prefixes among them ("PD", "FR"):
    a list of the drivers says nothing about the factory's people.
    A line finds its person by the staff code. A line whose code names nobody -- none, one that is no staff code ("SB-PO022"), one
    the staff list does not have -- finds him by his full name instead (first name and surname, title dropped, the only employee of
    that name): how = "name". A code that names one person beside the full name of another goes to the name, with "clash" = that
    code: the two disagree, so it is to be checked -- and the code's own person (clashed {his id: the name on the line}) is not told
    "you drew nothing" either.
    A branch is complete -- so a person of it who is on no list drew nothing -- only when each of its lists is, every line of
    its lists found an employee (a line that found nobody may be any of the people who seem to be on no list), nobody has two lines
    (HQ's list has one line a person: a second one is far more likely another person's line with the code misread), no line got
    its code by position from the page's code list, and the cover page's advance total -- when the file has one -- is what the
    lists add up to. Each failing is a reason in the branch's `why`."""
    if files is None:
        return no_advance(failed=True)
    lists = advance_lists(files)
    signed_copies = advance_lists(files, signed=True)
    by_code: dict = {}
    names: dict = {}
    for e in sorted(employees, key=lambda e: e.get("status") != "active"):       # a code used twice: the one still working
        code = read_code(e.get("code"))[0] or (e.get("code") or "").upper()
        if code:
            by_code.setdefault(code, e)
        key = name_key(e.get("full_name"))
        if " " in key:                                               # a first name and a surname: a nickname alone proves nothing
            names.setdefault(key, []).append(e)
    by_person: dict = {}
    clashed: dict = {}

    def match(ln: dict, mark: bool = True) -> Optional[dict]:
        """The employee a line (or a row of the deduction columns) is: by its code, else by the full name (how, clash set on it).
        mark: a code / name clash also tells the code's own person's advance cell (the lines only: a row never changes the advance)."""
        e = by_code.get(ln["code"]) if ln["code"] else None
        same = names.get(name_key(ln["name"])) or []
        named = same[0] if len(same) == 1 else None
        if named is not None and (e is None or named["id"] != e["id"]):
            ln.update(how="name", clash=(e.get("code") or "") if e else "")
            if e and mark:
                clashed[e["id"]] = ln["name"]
            e = named
        else:
            ln.update(how="code" if e else "", clash="")
        ln["employee"] = e["id"] if e else None
        return e

    deduct: dict = {}                                                 # employee id -> his rows of the deduction columns

    def signed_of(lst: dict) -> Optional[dict]:
        """The signed copy of a mid-month list (end-of-month file, same branch, same list) -- where ส่วนกลาง / ความผิด / อุปกรณ์ are
        written by hand. None: not uploaded yet."""
        return next((x for x in signed_copies if x["branch"] == lst["branch"] and _same_list(_list_key(x["name"]), _list_key(lst["name"]))), None)

    for lst in lists:
        lst["deduct_src"] = signed_of(lst) or lst
        lst["nobody"] = 0
        for ln in lst["lines"]:
            e = match(ln)
            if e:
                by_person.setdefault(e["id"], []).append(ln)
            else:
                lst["nobody"] += 1
        src = lst["deduct_src"]
        src["rows_nobody"] = 0
        for r in src["rows"]:
            e = match(r, mark=False)
            if e:
                deduct.setdefault(e["id"], []).append(r)
            elif r["common"] or r["fault"] or r["other"] or r["bad"]:  # a deduction that is nobody's: someone's is not known
                src["rows_nobody"] += 1
    branches: dict = {}
    for lst in lists:
        if not lst["branch"]:
            continue
        b = branches.setdefault(lst["branch"], {"lists": [], "people": 0, "total": 0.0, "booked": True, "files": [], "why": [], "named": set(),
                                                "deduct_why": [], "old": False})
        b["named"].update(lst["named"])
        b["people"] += len(lst["lines"])
        b["total"] = round(b["total"] + lst["total"], 2)
        b["booked"] = b["booked"] and lst["status"] == "booked"
        if lst["short"] not in b["files"]:
            b["files"].append(lst["short"])
        b["lists"].append(lst)
        if not lst["complete"]:
            b["why"].append(f"{lst['name']}: {lst['why']}")
        if lst["nobody"]:
            b["why"].append(f"{lst['name']}: มี {lst['nobody']} บรรทัดที่จับคู่กับพนักงานไม่ได้")
        guessed = sum(1 for ln in lst["lines"] if ln["via"] == "page")
        if guessed:
            b["why"].append(f"{lst['name']}: มี {guessed} บรรทัดที่ไม่มีรหัส ใช้รหัสตามลำดับในหน้า")
        if lst["cover_why"] and lst["cover_why"] not in b["why"]:
            b["why"].append(lst["cover_why"])
        src = lst["deduct_src"]
        if src["old_pages"]:                                          # read before the reader took the deduction columns
            b["old"] = True
            b["deduct_why"].append(f"{lst['name']}: หน้า {', '.join(str(n) for n in src['old_pages'])} {OLD_READ} — {REREAD} ({src['short']})")
        if src["empty_pages"]:
            b["deduct_why"].append(f"{lst['name']}: หน้า {', '.join(str(n) for n in src['empty_pages'])} อ่านช่องส่วนกลาง / ความผิดรายคนไม่ได้ — {REREAD} ({src['short']})")
        if src["rows_nobody"]:
            b["deduct_why"].append(f"{lst['name']}: มี {src['rows_nobody']} แถวที่มีส่วนกลาง / ความผิด / อุปกรณ์ แต่จับคู่กับพนักงานไม่ได้")
    for b in branches.values():
        seen: dict = {}                                               # a person (else a code that found nobody) -> his lines on the branch's lists
        for lst in b["lists"]:
            for ln in lst["lines"]:
                key = ln["employee"] or ln["code"] or ln["raw"]
                if key:
                    seen.setdefault(key, []).append(ln)
        for got in seen.values():
            if len(got) > 1:
                code = got[0]["code"] or got[0]["raw"]
                b["why"].append((f"รหัส {code}" if code else got[0]["name"]) + f" มี {len(got)} บรรทัด อาจอ่านรหัสผิด")
        b["complete"] = not b["why"]
        b["kinds"] = {c[3:5] for c in b["named"]}
        # ส่วนกลาง / ความผิด / อุปกรณ์ are settled the way the advance is, AND only once the lists are booked and every page of them
        # was read with those columns (the same lists, the same people: deduct_view). A page to read again is said first: only that
        # needs the AI.
        b["deduct_why"] += [f"ใบเบิกยังยืนยันไม่ได้ว่าครบ ({b['why'][0]})"] if b["why"] else []
        b["deduct_why"] += [] if b["booked"] else ["ยังไม่ได้กดลงบัญชีใบเบิกในกล่องรับไฟล์"]
        b["deduct_ok"] = not b["deduct_why"]
    return {"lists": lists, "by_person": by_person, "branches": branches, "clashed": clashed, "deduct": deduct, "failed": False}


def before_words(prev: Optional[dict], month: str) -> tuple[Optional[float], str]:
    """(the advance on the person's latest HQ sheet, how a note says it): (3000.0, "เดือนก่อน 3,000"), (0.0, "เดือนก่อนไม่ได้เบิก"),
    "ใบ HQ 09/2026 3,000" for a sheet older than last month's; (None, "") for someone on no sheet."""
    if not prev:
        return None, ""
    amount = round(_f((prev.get("deductions") or {}).get("advance")), 2)
    if prev.get("month") == add_month(month, -1):
        return amount, f"เดือนก่อน {money(amount)}" if amount > 0 else "เดือนก่อนไม่ได้เบิก"
    return amount, f"ใบ HQ {my(prev['month'])} " + (money(amount) if amount > 0 else "ไม่ได้เบิก")


def advance_cell(p: dict, ctx: dict, prev: Optional[dict]) -> tuple[Optional[dict], str]:
    """(the เบิกล่วงหน้า cell the month's lists give this person, else None; what to say in place of "waiting for the list" when the
    lists are there but cannot settle him).
    On a list: its amount, ok; a stand-in while a line is marked unsure, his code and his name disagree, he has two lines (the sum
    is shown: one of them is probably someone else's, the code misread) or his code was only guessed from the page's code list.
    With no amount on any list while every list of his branch is complete: 0, ok -- the note says whether a list names him
    without an amount or not at all. Not when no list of the branch is about his kind of staff (his code's prefix): a file with the
    drivers' list alone says nothing about the factory. A branch with no list: (None, "") -- nothing changes."""
    adv = ctx["advance"]
    if adv["failed"]:
        return None, "โหลดใบเบิกกลางเดือนไม่สำเร็จ"
    lines = adv["by_person"].get(p["id"]) or []
    was, said = before_words(prev, ctx["month"])
    if lines:
        total = round(sum(ln["amount"] for ln in lines), 2)
        notes = ["ตามใบเบิกกลางเดือน " + ", ".join(dict.fromkeys(ln["short"] for ln in lines))]
        state = "ok"
        if len(lines) > 1:                                    # one line a person on HQ's list: a second is to be checked, never a green sum
            state = "carry"
            notes.append(f"มีชื่อ {len(lines)} บรรทัด ({' + '.join(money(ln['amount']) for ln in lines)}) อาจอ่านรหัสผิด ต้องตรวจกับใบเบิก")
        if any(ln["unsure"] for ln in lines):
            state = "carry"
            notes.append("อ่านไม่ชัด ต้องตรวจกับใบเบิก")
        for ln in lines:
            if ln["clash"]:
                state = "carry"
                notes.append(f"รหัสในใบ ({ln['clash']}) เป็นของคนอื่น จับคู่จากชื่อ ต้องตรวจ")
            elif ln["how"] == "name":
                notes.append(f"จับคู่จากชื่อ (รหัสในใบอ่านเป็น {ln['raw'] or ln['code']})" if ln["raw"] or ln["code"] else "จับคู่จากชื่อ (ในใบไม่มีรหัส)")
            elif ln["via"] == "page":
                state = "carry"
                notes.append("ในบรรทัดไม่มีรหัส ใช้รหัสตามลำดับในหน้า ต้องตรวจกับใบเบิก")
        if was is not None and was != total:
            notes.append(said)
        return cell(state, total, money(total), " · ".join(notes)), ""
    b = adv["branches"].get(p.get("branch"))
    if not b:
        return None, ""
    code = read_code(p.get("code"))[0] or ""
    if p["id"] in adv["clashed"]:
        return None, f"ในใบเบิกกลางเดือนมีรหัส {code or 'ของคนนี้'} แต่ชื่อเป็น {adv['clashed'][p['id']]} — ต้องตรวจว่าใครเบิก"
    if code[3:5] not in b["kinds"]:
        return None, f"ใบเบิกกลางเดือนที่มีอยู่ไม่มีรายชื่อกลุ่มรหัส {code[:5] or 'ของคนนี้'} — ยังยืนยันไม่ได้ว่าไม่ได้เบิก"
    if b["complete"]:
        words = "มีชื่อในใบเบิกกลางเดือน แต่ไม่มียอดเบิก — ไม่ได้เบิก" if code in b["named"] else "ไม่มีชื่อในใบเบิกกลางเดือน — ไม่ได้เบิก"
        return cell("ok", 0, "0", words + (f" · {said}" if was else "")), ""
    more = f" และอีก {len(b['why']) - 1} เรื่อง" if len(b["why"]) > 1 else ""
    return None, f"ไม่มียอดเบิกในใบเบิกกลางเดือน แต่ยังยืนยันไม่ได้ว่าใบเบิกครบ ({b['why'][0]}{more})"


# เบิกกลางเดือน (owner, 7 Dec 2026): the bookkeeper records who draws on her own page (app/advances.py, schema_v112.sql), one sheet per
# pay form: สระบุรี's drv and fac, and แก่งคอย's one kk (owner, 8 Dec 2026, schema_v115.sql). The drivers' and แก่งคอย's sheets count as
# they stand (never confirmed: everyone eligible is ticked for him and she fixes it through the month); the FOH sheet once CONFIRMED
# (counts_for_pay). Such a sheet is that form's source of เบิกล่วงหน้า: on it with an amount = that amount, on it without one = 0
# ไม่ได้เบิก; a row still to check (unsure) is amber. The drop box's list of the person's branch is then only a cross-check (a different
# amount is said, amber -- never added). No such sheet (none yet, a FOH draft, one the owner reopened, the table not there): exactly as
# before. A sheet speaks only for the people of its own branch (SHEET_BRANCHES).
SHEET_FORMS = {"drv": "พนักงานขับรถ", "fac": "ช่าง / ออฟฟิศ / ฝ่ายผลิต", "kk": "แก่งคอย"}
SHEET_BRANCHES = {"drv": "สระบุรี", "fac": "สระบุรี", "kk": "แก่งคอย"}            # the branch of each form's sheet (advance_sheets.branch)
SHEET_AS_IS = ("drv", "kk")                                                     # count as they stand, never confirmed
SHEET_SAID = "ตามหน้าเบิกกลางเดือน"
SHEET_LABEL = "หน้าเบิกกลางเดือน"


def sheet_amounts(heads: Optional[list[dict]], rows: Optional[list[dict]]) -> dict:
    """{form: {id, status, by, at, amounts {employee id: amount or None}, check (employee ids whose row is still to check: unsure, or an
    amount no one could have typed), rows {employee id: (row id, paper_ok)}, people (drawing), total}} from the sheets' rows. Pure. A row whose person was deleted (no
    employee id) is nobody's cell, but its amount is still in the sheet's total."""
    out: dict = {}
    for h in heads or []:
        if h.get("form") in SHEET_FORMS:
            out[h["form"]] = {"id": h.get("id"), "status": h.get("status"), "by": h.get("confirmed_by") or "", "at": h.get("confirmed_at"),
                              "amounts": {}, "check": set(), "rows": {}, "people": 0, "total": 0.0}
    by_id = {s["id"]: s for s in out.values()}
    for r in rows or []:
        s = by_id.get(r.get("sheet_id"))
        if s is None:
            continue
        amount = _amount(r.get("amount"))
        amount = round(amount, 2) if amount else None              # 0 or nothing: not drawing
        if r.get("employee_id"):
            s["amounts"][r["employee_id"]] = amount
            s["rows"][r["employee_id"]] = (r.get("id"), r.get("paper_ok"))
            if r.get("unsure") or (amount and (amount > 50000 or amount != int(amount))):
                s["check"].add(r["employee_id"])
        if amount:
            s["people"] += 1
            s["total"] = round(s["total"] + amount, 2)
    return out


def paper_ok_on(ok, amount: float, paper: float) -> Optional[date]:
    """The day the owner said this amount was really paid although the paper says `paper` (advance_rows.paper_ok, schema_v148.sql), or None:
    never said, or said about other figures (owner, 29 Dec 2026, SB-PD053)."""
    if not isinstance(ok, dict) or ok.get("amount") is None or ok.get("paper") is None:
        return None
    same = abs(_f(ok["amount"]) - amount) <= 0.005 and abs(_f(ok["paper"]) - paper) <= 0.005
    return _d(ok.get("on")) if same else None


def box_amount(p: dict, adv: dict) -> Optional[tuple[float, str]]:
    """(what the drop box's lists say this person drew, their files) -- for the cross-check of a confirmed sheet. None when they say
    nothing sure about him: no list of his branch for his kind of staff, a list not confirmed complete while he is on no line of it,
    his code on another's line, or the drop box could not be read."""
    if adv.get("failed"):
        return None
    lines = adv["by_person"].get(p["id"]) or []
    if lines:
        return round(sum(ln["amount"] for ln in lines), 2), ", ".join(dict.fromkeys(ln["short"] for ln in lines))
    b = adv["branches"].get(p.get("branch"))
    code = read_code(p.get("code"))[0] or ""
    if b and b["complete"] and code[3:5] in b["kinds"] and p["id"] not in adv["clashed"]:
        return 0.0, ", ".join(b["files"])
    return None


def paper_says(month: str, employee_id: str) -> Optional[float]:
    """What the drop box's papers of a pay month say this person drew, as the pay page's cross-check reads them (box_amount); None = nothing
    sure. For เบิกกลางเดือน, where the owner's tick on a typed amount settles a difference (app/advances.py)."""
    from app import supabase
    people = supabase.select_all("employees", {"select": SELECTS["employees"], "order": "code.asc,id.asc"})
    p = next((e for e in people or [] if e["id"] == employee_id), None)
    if p is None:
        return None
    files = supabase.select_all("inbox_files", {"select": SELECTS["advance_files"], "month": f"eq.{month}", "kind": "eq.scan",
                                                "status": f"in.({','.join(WORK_STATUSES)})", "order": "uploaded_at.desc,id.asc"})
    box = box_amount(p, advance_view(files, people))
    return box[0] if box else None


def branch_sheets(p: dict, ctx: dict) -> dict:
    """{form: sheet} of the เบิกกลางเดือน sheets that count of this person's own branch (a sheet never speaks for another branch's people)."""
    return {f: s for f, s in (ctx.get("adv_sheets") or {}).items() if SHEET_BRANCHES.get(f) == p.get("branch")}


def sheet_of(p: dict, ctx: dict, form: str) -> Optional[tuple[str, dict]]:
    """(form, sheet) of the เบิกกลางเดือน sheet of his branch that has this person, else None. His own form's sheet first: someone whose
    form changed while the page's draft was open may still have a row on the other sheet, and his own is the one that counts. The OTHER
    form's sheet counts only when it is confirmed: a row left on the drivers' draft (its 3,000 put there by the page, never checked) is
    not his."""
    sheets = branch_sheets(p, ctx)
    if not sheets:
        return None
    order = sorted(sheets.items(), key=lambda x: x[0] != form)
    return next(((f, s) for f, s in order if p["id"] in s["amounts"] and (f == form or s.get("status") == "confirmed")), None)


def sheet_cell(p: dict, ctx: dict, prev: Optional[dict], form: str) -> tuple[Optional[dict], str]:
    """(the เบิกล่วงหน้า cell a เบิกกลางเดือน sheet that counts gives this person, else None; a note for someone of a form whose sheet
    counts who is on no sheet of it). None, "": no sheet of his branch has anything to say -- the drop box decides as before. A person is
    looked up on his branch's sheets, his own form's first (sheet_of); off = his own form's sheet counts and he is on none (taken on after
    it was built): the drop box still decides, and the note says so."""
    sheets = branch_sheets(p, ctx)
    if not sheets:
        return None, ""
    hit = sheet_of(p, ctx, form)
    if hit is None:
        return None, (f"ไม่มีชื่อใน{SHEET_LABEL} ({SHEET_FORMS[form]})" if form in sheets else "")
    f, s = hit
    amount = s["amounts"][p["id"]] or 0.0
    notes = [f"{SHEET_SAID} ({SHEET_FORMS[f]})" + ("" if amount else " — ไม่ได้เบิก")]
    state, paper = "ok", None
    if p["id"] in s.get("check", ()):                               # read unclear, or an amount no one could have typed: not green
        state = "carry"
        notes.append(f"ยอดนี้ยังต้องตรวจ (อ่านไม่ชัด หรือยอดใช้ไม่ได้) — แก้ใน{SHEET_LABEL}")
    box = box_amount(p, ctx["advance"])
    if box is not None and abs(box[0] - amount) > 0.005:          # the drop box's paper says otherwise: checked, never counted twice
        wrote = f"ใบเบิกในกล่องรับไฟล์ ({box[1]}) เขียน {money(box[0]) if box[0] else 'ไม่ได้เบิก'}"
        row, said_ok = (s.get("rows") or {}).get(p["id"]) or (None, None)
        on = paper_ok_on(said_ok, amount, box[0])
        paper = {"row": row, "amount": amount, "paper": box[0], "ok": bool(on)} if row else None
        if on:                                                    # his own word on these two figures: settled until one of them changes
            notes.append(f"{wrote} · เจ้าของยืนยันว่ายอดนี้ถูก {dmy(on)}")
        else:
            state = "carry"
            notes.append(f"{wrote} ไม่ตรงกัน — ต้องตรวจ")
    was, said = before_words(prev, ctx["month"])
    if was is not None and was != amount:
        notes.append(said)
    return {**cell(state, amount, money(amount), " · ".join(notes)), **({"paper": paper} if paper else {})}, ""


def sheet_source(sheets: Optional[dict]) -> str:
    """The เบิกล่วงหน้า kind's source words for the sheets that count, branch by branch: "" when there are none. A branch with one
    sheet named as the branch (แก่งคอย) is said once."""
    parts = []
    for b in BRANCHES:
        mine = [(f, s) for f, s in sorted((sheets or {}).items(), key=lambda x: list(SHEET_FORMS).index(x[0])) if SHEET_BRANCHES[f] == b]
        said = ", ".join(f"{SHEET_FORMS[f]} {sheet_state(f, s)} {s['people']:,} คน {money(s['total'])}" for f, s in mine)
        if said:
            parts.append(said if len(mine) == 1 and SHEET_FORMS[mine[0][0]] == b else f"{b}: {said}")
    return f"{SHEET_LABEL} — " + " · ".join(parts) if parts else ""


def sheet_state(form: str, sheet: dict) -> str:
    """How a sheet that counts is said, by its form: the drivers' and แก่งคอย's as ticked (never confirmed), the FOH one confirmed (it
    counts only then)."""
    return "(ตามที่ติ๊กไว้)" if form in SHEET_AS_IS else "(ยืนยันแล้ว)"


def deduct_view(p: dict, ctx: dict) -> Optional[dict]:
    """What the month's advance lists say about this person's ส่วนกลาง, ความผิด and อุปกรณ์ / อื่นๆ (owner, 28 Nov 2026: written on the
    list beside his advance). None: they say nothing about him -- no list of his branch, or none of his kind of staff (his code's
    prefix) and no row of his. Else {rows, sums {common, fault, other}, doubt (why the figures cannot be green yet: his branch's
    reasons -- a list not confirmed complete, not booked, read before these columns existed -- then his own: a row marked unsure, two
    rows, a column that is no number, a code that is someone else's), known (a row of his was read with these columns), on_list (his
    name is on the lists at all), files}. The drop box could not be read: doubt says so."""
    adv = ctx["advance"]
    if adv["failed"]:
        return {"rows": [], "sums": {k: 0.0 for k, _ in DEDUCT_COLS}, "doubt": ["โหลดใบเบิกกลางเดือนไม่สำเร็จ"], "known": False, "on_list": False, "files": []}
    b = adv["branches"].get(p.get("branch"))
    rows = adv.get("deduct", {}).get(p["id"]) or []
    code = read_code(p.get("code"))[0] or ""
    if not b or (not rows and code[3:5] not in b["kinds"]):
        return None
    doubt = list(b["deduct_why"])
    if len(rows) > 1:
        doubt.append(f"มีชื่อ {len(rows)} แถวในใบเบิก อาจอ่านรหัสผิด ต้องตรวจกับใบเบิก")
    if any(r["unsure"] for r in rows):
        doubt.append("อ่านไม่ชัด ต้องตรวจกับใบเบิก")
    bad = [label for key, label in DEDUCT_COLS if any(key in r["bad"] for r in rows)]
    if bad:
        doubt.append(f"ช่อง{' / '.join(bad)}อ่านเป็นตัวเลขไม่ได้ ต้องดูกระดาษ")
    if any(r.get("clash") for r in rows):
        doubt.append("รหัสในใบเป็นของคนอื่น จับคู่จากชื่อ ต้องตรวจ")
    on_list = bool(rows) or bool(adv["by_person"].get(p["id"])) or code in b["named"]
    if on_list and not rows and not b["deduct_why"]:         # the lists were read with the columns, yet no row of his came back
        doubt.append("มีชื่อในใบเบิกกลางเดือน แต่อ่านแถวส่วนกลาง / ความผิด / อุปกรณ์ของคนนี้ไม่ได้ ต้องตรวจกับใบเบิก")
    return {"rows": rows, "sums": {k: round(sum(r[k] for r in rows), 2) for k, _ in DEDUCT_COLS}, "doubt": doubt, "known": bool(rows),
            "on_list": on_list, "files": list(dict.fromkeys(r["short"] for r in rows)) or list(b["files"])}


def deduct_words(doubt: list[str]) -> str:
    """The first reason, and how many more."""
    return doubt[0] + (f" และอีก {len(doubt) - 1} เรื่อง" if len(doubt) > 1 else "")


def unknown(dv: Optional[dict], key: str) -> bool:
    """Is his figure of this column not known at all: he is on the lists but no row of his was read with the columns, or his row's
    writing in it is no number?"""
    return bool(dv) and ((dv["on_list"] and not dv["known"]) or any(key in r["bad"] for r in dv["rows"]))


def deduct_cell(key: str, label: str, dv: dict, before: float, prev_month: Optional[str]) -> Optional[dict]:
    """The ส่วนกลาง / อุปกรณ์ cell from the lists (deduct_view), or None = nothing to show (NA). before = what HQ's latest sheet took
    (ส่วนกลาง changes every month: only said, never carried). ok once the lists are settled: his figure, or 0 when the list has none
    for him but HQ took some last time. Not settled: his figure as a stand-in (carry) with the reason; nothing read for him while he
    is on the lists or HQ took some: miss with the reason -- a list read before these columns says it must be read again."""
    v = dv["sums"][key]
    said = f"ตามใบเบิกกลางเดือน {', '.join(dv['files'])} (ช่อง{label})"
    hq = f"ใบ HQ {my(prev_month)} หัก {money(before)}" if before > 0 and prev_month else ""
    if not dv["doubt"]:
        if v > 0:
            return cell("ok", v, money(v), " · ".join(x for x in (said, hq) if x))
        if hq:
            return cell("ok", 0, "0", f"ใบเบิกกลางเดือนไม่มียอด{label}ของคนนี้ — งวดนี้ไม่หัก · {hq}")
        return None
    if v > 0:
        return cell("carry", v, money(v), " · ".join(x for x in (said, deduct_words(dv["doubt"]), hq) if x))
    if hq or unknown(dv, key):
        return cell("miss", note=" · ".join(x for x in (f"ยังไม่รู้ยอด{label}งวดนี้: {deduct_words(dv['doubt'])}", hq) if x))
    return None


ATT_FINE = "เวลาทำงาน (ค่าแรงเต็ม + หักเงิน)"


FINE_BACK_MONTHS = 4                               # how many rounds back a letter may be dated and still name this one (หักในงวด)


def fine_since(start: date) -> date:
    """The earliest letter date the pay month reads: a fine may be moved to a later round (หักในงวด), so the letters of the rounds
    before it are read too and fines_of keeps only those that name this round."""
    return start - timedelta(days=31 * FINE_BACK_MONTHS)


def fine_round(doc: dict) -> Optional[str]:
    """หักในงวด as stored on the letter (content.deduct_month, YYYY-MM), or None when it names none."""
    m = re.fullmatch(r"(20\d\d)-(0[1-9]|1[0-2])(?:-\d\d)?", str(doc.get("deduct") or "").strip())
    return f"{m.group(1)}-{m.group(2)}" if m else None


def fines_of(penalties: Optional[list], month: str, start: date, end: date) -> dict:
    """The ใบเตือน fines of one pay month, per person: a letter that names its round (หักในงวด, owner 27 Dec 2026: "it should show
    before I press confirm ... a dropdown for me to check") is taken in THAT round and in no other; one that names none is taken in
    the round of its own date, as before. moved = it is dated outside the period and is here because the owner chose so (the note
    says it). offence: the day of the offence written on the letter (its doc_date is the day it was issued, often later)."""
    out: dict = {}
    for doc in penalties or []:
        day = _d(doc.get("doc_date"))
        if not day or _f(doc.get("penalty")) <= 0 or doc.get("status") in ("draft", "cancelled"):
            continue
        asked, inside = fine_round(doc), start <= day <= end
        if (asked != month) if asked else not inside:
            continue
        f = {"day": day, "amount": _f(doc["penalty"]), "offence": _d(doc.get("offence")), "id": doc.get("id")}
        if not inside:
            f["moved"] = True
        out.setdefault(doc["employee_id"], []).append(f)
    return out


def fine_words(f: dict) -> str:
    return f"{dmy(f['day'])} {money(f['amount'])}" + (" (เลือกหักในงวดนี้)" if f.get("moved") else "")


def letter_of(att_fines: list[dict], fines: list[dict]) -> tuple[list[dict], list[tuple[dict, dict]]]:
    """(left, same): the attendance page's ค่าแรงเต็ม + หักเงิน fines that are not one of his ใบเตือน of the period, and the pairs
    (attendance fine, letter) that are. The decision is "ค่าแรงเต็ม + ใบเตือน + หักเงิน": the letter follows, often issued a day or more
    later, so its doc_date says nothing -- the same fine is a letter whose own offence date is that day with the same amount, or, a
    letter with no offence date written, the same amount (owner's review, 28 Nov 2026). One letter is one fine."""
    pool, left, same = list(fines), [], []
    for f in att_fines:
        hit = next((x for x in pool if x.get("offence") == f["day"] and abs(x["amount"] - f["amount"]) < 0.01), None)
        hit = hit or next((x for x in pool if not x.get("offence") and abs(x["amount"] - f["amount"]) < 0.01), None)
        if hit:
            pool.remove(hit)
            same.append((f, hit))
        else:
            left.append(f)
    return left, same


def penalty_cell(fines: list[dict], att_fines: list[dict], dv: Optional[dict], att_same: Optional[list] = None) -> Optional[dict]:
    """เงินขาด / ความผิด: the ใบเตือน fines dated in the period, the attendance page's ค่าแรงเต็ม + หักเงิน fines (att_fines: those no
    letter holds; att_same: the (fine, letter) pairs letter_of found, said once), and the ความผิด column of the mid-month list (owner,
    28 Nov 2026) -- the note says which is which. A list's ความผิด of the same amount as one of HIS ใบเตือน or attendance fines of the
    period is the same fine written twice (nothing on the list says which one it is): counted once, and the note says so. ok unless
    the list's figure is not settled (carry, with the reason); no fine anywhere while his row could not be read with the column: miss.
    None = nothing to show."""
    faults = [r["fault"] for r in (dv or {}).get("rows", []) if r["fault"] > 0]
    left = [("ใบเตือน", f) for f in fines] + [(ATT_FINE, f) for f in att_fines]
    same, extra = [], []
    for amount in faults:
        hit = next((x for x in left if abs(x[1]["amount"] - amount) < 0.01), None)
        if hit:
            left.remove(hit)
            same.append((amount, hit))
        else:
            extra.append(amount)
    if not fines and not att_fines and not faults:
        if dv and dv["doubt"] and unknown(dv, "fault"):
            return cell("miss", note=f"ยังไม่รู้ความผิดในใบเบิกกลางเดือน: {deduct_words(dv['doubt'])}")
        return None
    total = round(sum(f["amount"] for f in fines + att_fines) + sum(extra), 2)
    words = [f"{label} " + ", ".join(fine_words(f) for f in got)
             for label, got in (("ใบเตือน", fines), (ATT_FINE, att_fines)) if got]
    for f, letter in att_same or []:
        words.append(f"{ATT_FINE} {dmy(f['day'])} {money(f['amount'])} = ใบเตือน {dmy(letter['day'])} {money(letter['amount'])} (นับครั้งเดียว)")
    if extra:
        words.append("ความผิดในใบเบิกกลางเดือน " + ", ".join(money(a) for a in extra))
    for amount, (label, f) in same:
        words.append(f"ความผิดในใบเบิกกลางเดือน {money(amount)} = {label} {dmy(f['day'])} {money(f['amount'])} (ยอดและคนตรงกัน นับครั้งเดียว)")
    state = "ok"
    if dv and dv["doubt"] and (faults or unknown(dv, "fault")):
        state = "carry"
        words.append(("ความผิดในใบเบิกกลางเดือน: " if faults else "ยังไม่รู้ความผิดในใบเบิกกลางเดือน: ") + deduct_words(dv["doubt"]))
    return cell(state, total, money(total), " · ".join(words))


def advance_unmatched(adv: dict, rows: list[dict], employees: list[dict]) -> list[dict]:
    """The lines of the lists that are nobody's on the pay list: [{who, amount, file, why}] -- no code, a code the staff list does not
    have, someone who left, someone HQ pays. who = what the list itself writes, as "<code> <name>"."""
    paid = {p["id"] for p in rows if p["status"]["key"] != "left_before"}
    waits = {p["id"] for p in rows if p["status"]["key"] == "left_before"}
    by_id = {e["id"]: e for e in employees}
    out = []
    for lst in adv["lists"]:
        for ln in lst["lines"]:
            if ln["employee"] in paid:
                continue
            e = by_id.get(ln["employee"])
            ed = _d(e.get("end_date")) if e else None
            if e is None:
                why = f"รหัส {ln['raw']} ไม่ใช่รหัสพนักงาน" if ln["raw"] else "ไม่มีรหัสนี้ในรายชื่อพนักงาน" if ln["code"] else "ไม่มีรหัสพนักงานในบรรทัด"
            elif e["id"] in waits:
                why = "ลาออกแล้ว รอคืนเงินสะสม"
            elif (e.get("pay_group") or "company") == "hq":
                why = "HQ จ่ายเอง"
            elif e.get("status") == "resigned":
                why = "ลาออกแล้ว" + (f" (วันสุดท้าย {dmy(ed)})" if ed else "")
            else:
                why = "ไม่อยู่ในรายชื่อจ่ายเงินงวดนี้"
            more = []
            if e is not None and name_key(ln["name"]).split(" ")[0] != name_key(e.get("full_name")).split(" ")[0]:
                more.append(f"ในระบบ {e.get('code') or ''} คือ {_norm(e.get('full_name'))}")       # the list and the staff list name two people
            if ln["unsure"]:
                more.append("อ่านไม่ชัด")
            out.append({"who": f"{ln['code'] or ln['raw'] or ''} {ln['name']}".strip(), "amount": ln["amount"], "file": lst["file"], "why": " · ".join([why] + more)})
    return out


def advance_line(adv: dict, pages: Optional[dict], sheets: Optional[dict] = None) -> tuple[str, str]:
    """(state, words) of the "ใบเบิกกลางเดือน" line, branch by branch: booked in the drop box = ok; read but not booked = warn (it
    says so); nothing = bad. A list that cannot be confirmed complete is a warn as well. pages = {branch: pages booked} of the older
    way (the scripts' acc_docs), which still counts for a branch with no file in the drop box. A branch that is set aside is not
    waited for: what it has is said after its "พักไว้ก่อน", and asks for nothing.
    sheets = the เบิกกลางเดือน sheets that count (sheet_amounts; owner, 7 Dec 2026), each said under its own branch: every form of the
    branch there = ok whatever the drop box has (its list is then only a cross-check); some of them = said, and the others are still
    waited for as before. สระบุรี has two forms, แก่งคอย one (owner, 8 Dec 2026)."""
    have, lack, aside, tones = [], [], [], []
    for b in BRANCHES:
        got, n = adv["branches"].get(b), (pages or {}).get(b)
        words, tone = "", "bad"
        if got:
            words = f"{'ลงบัญชีแล้ว' if got['booked'] else 'อ่านแล้ว'} {got['people']:,} คน {money(got['total'])} บาท"
            tone = "ok" if got["booked"] and got["complete"] else "warn"
            if not held(b):
                words += ("" if got["booked"] else " · ยังไม่ได้กดลงบัญชีในกล่องรับไฟล์") + ("" if got["complete"] else f" · ยังยืนยันไม่ได้ว่าครบ ({got['why'][0]})")
        elif n:
            words, tone = f"{n} หน้า", "ok"
        forms = [f for f in SHEET_FORMS if SHEET_BRANCHES[f] == b]
        if any(f in (sheets or {}) for f in forms):
            done = [f"{SHEET_FORMS[f]} {sheet_state(f, sheets[f])} {sheets[f]['people']:,} คน {money(sheets[f]['total'])} บาท" for f in forms if f in sheets]
            left = [SHEET_FORMS[f] for f in forms if f not in sheets]
            said = f"ใช้{SHEET_LABEL}: " + ", ".join(done)
            if not left:                                     # the drop box's list is only a cross-check now
                words, tone = said + (f" · กล่องรับไฟล์{'ลงบัญชีแล้ว' if got['booked'] else 'อ่านแล้ว'} {got['people']:,} คน {money(got['total'])} บาท (ใช้ตรวจเทียบ)"
                                      if got else ""), "ok"
            else:
                words, tone = " · ".join(x for x in (said, f"ยังไม่มีใบที่ใช้ได้ (ใบคนขับยังไม่เปิด / ใบช่างยังไม่ยืนยัน): {', '.join(left)}", words) if x), (tone if words else "warn")
        if held(b):
            aside.append(f"{b}พักไว้ก่อน" + (f" {words}" if words else ""))
        elif words:
            have.append(f"{b} {words}")
            tones.append(tone)
        else:
            lack.append(b)
            tones.append("bad")
    if not have and not any(" " in a for a in aside):
        return "bad", "ยังไม่ได้อัปโหลด"
    state = "bad" if tones and all(t == "bad" for t in tones) else "warn" if any(t != "ok" for t in tones) else "ok"
    return state, " · ".join(have + (["ยังไม่มี: " + ", ".join(lack)] if lack else []) + aside)


def advance_source(adv: dict) -> str:
    """The เบิกล่วงหน้า kind's source line once lists are in: which lists were read, with how many people and how much on each."""
    parts = []
    for b in BRANCHES:
        got = adv["branches"].get(b)
        if got and not held(b) and got["lists"]:
            parts.append(f"{b}: " + ", ".join(f"{x['name']} {len(x['lines']):,} คน {money(x['total'])}" + ("" if x["complete"] else " (ยังยืนยันยอดไม่ได้)") for x in got["lists"]))
    return "ใบเบิกกลางเดือนที่อ่านจากกล่องรับไฟล์ — " + " · ".join(parts) if parts else ""


# --------------------------------------------------------------------------------------------- the cells of one person (pure)
def rate_spans(rates: list[dict], first: date, last: date) -> list[tuple]:
    """The daily rate across a person's days of the period, in order: [(baht or None, from, to)] -- one span, unless a rate starts
    inside (SB-PD011: 350 to 17/11/2026 on his route, 400 from 18/11/2026 at หน้าโรง)."""
    cuts = [first] + sorted({d for r in rates or [] if (d := _d(r.get("effective_from"))) and first < d <= last})
    out: list = []
    for i, a in enumerate(cuts):
        r = rate_on(rates or [], a)
        v = _f(r["daily_rate"]) if r else None
        b = cuts[i + 1] - timedelta(days=1) if i + 1 < len(cuts) else last
        if out and out[-1][0] == v:
            out[-1] = (v, out[-1][1], b)
        else:
            out.append((v, a, b))
    return out


def rate_cell(rates: list[dict], first: date, last: date, rule: Optional[dict]) -> tuple[dict, Optional[dict], list]:
    """(the cell, the rate in force on the last day, rate_spans). Two rates inside the period are both known, each for its own dates:
    that is ok (owner, 27 Nov 2026), not a stand-in. So is the second rate of production staff who also ride a truck (390 / 344, both
    confirmed): what is not known there is how many days go with each, and that gap sits on the days cell."""
    spans = rate_spans(rates or [], first, last)
    r = rate_on(rates or [], last)
    if not r:
        return cell("miss", note="ยังไม่มีอัตราค่าแรง"), None, spans
    value, state, notes = _f(r["daily_rate"]), "ok", []
    text = money(value)
    if len(spans) > 1:
        text = " / ".join(money(v) if v is not None else "–" for v, _a, _b in spans)
        for i, (v, a, b) in enumerate(spans):
            if v is None:                                    # days before his first rate: nothing to pay them at
                state = "carry"
                notes.append(f"ยังไม่มีอัตรา ถึง {dmy(b)}")
            else:
                notes.append(f"{money(v)} ถึง {dmy(b)}" if i == 0 else f"{money(v)} ตั้งแต่ {dmy(a)}")
    rate2 = (rule or {}).get("rate2")
    if rate2:
        text = f"{text} / {money(rate2)}"
        notes.append(f"2 อัตรา: วันออกรถอย่างเดียว {money(rate2)}")
    if r.get("review"):
        state = "carry"
        notes.append("อัตรารอตรวจ" + (f": {r['review_note']}" if r.get("review_note") else ""))
    return cell(state, value, text, " · ".join(notes)), r, spans


def group_numbers(rows: list[dict], ctx: dict) -> dict:
    """{group: {pct, bag, rate}}: a pay group's normal commission %, baht per ซอง and daily wage -- what the rule form fills in when a
    group is chosen, and what a wage is held against (owner, 29 Dec 2026, SB-PD004 moved from DRV-A to DRV-E: "almost made a mistake it
    didnt auto adjust commision for me"). The number more than half of the group's people have, when they are 3 or more (he raised a
    whole group's wage: no code to change), else the workbook's (GROUP_DEFAULTS). None: the group has no normal one (each his own)."""
    out = {}
    for g in GROUP_ORDER:
        like = [p for p in rows if p["group"] == g and p["status"]["key"] != "left_before" and p["id"] not in ctx["off_rule"]]
        out[g] = {}
        for key, of in (("pct", lambda p: (p["rule"] or {}).get("commission_pct")), ("bag", lambda p: (p["rule"] or {}).get("bag_rate")),
                        ("rate", lambda p: ctx["base_rate"].get(p["id"]))):
            normal = GROUP_DEFAULTS.get(g, {}).get(key)
            got = [round(_f(v), 2) if (v := of(p)) not in (None, "") else None for p in like]
            most = max(set(got), key=got.count) if got else None
            if normal is not None and most and len(got) >= 3 and got.count(most) * 2 > len(got):
                normal = most
            out[g][key] = normal
    return out


def savings_usual(rows: list[dict]) -> dict:
    """{drivers | others: {amount, cap}}: the usual หักสะสม a month and the savings it stops at -- what the rule form puts in a new
    person's boxes (owner, 31 Dec 2026: "so you can suggest when new ppl come in as well auto suggest"). The pair more than half of
    the people who have their own amount and stop share, when they are 3 or more (he changed everyone's: no code to change), else
    SAVINGS_USUAL. Someone set to take nothing, or saving with no stop (SB-FR006), says nothing about the usual one."""
    out = {}
    for key, drivers in (("drivers", True), ("others", False)):
        got = [(round(_f(r["savings_amount"]), 2), round(_f(r["savings_cap"]), 2)) for p in rows
               if (p["group"] in DRIVER_GROUPS) == drivers and p["status"]["key"] != "left_before" and (r := p["rule"] or {})
               and r.get("savings_amount") not in (None, "") and _f(r["savings_amount"]) > 0 and r.get("savings_cap") not in (None, "")]
        amount, cap = SAVINGS_USUAL[key]
        most = max(set(got), key=got.count) if got else None
        if most and len(got) >= 3 and got.count(most) * 2 > len(got):
            amount, cap = most
        out[key] = {"amount": _whole(amount), "cap": _whole(cap)}
    return out


def _whole(v: float):
    return int(v) if float(v).is_integer() else v


def wage_facts(p: dict, rule: Optional[dict], rates: list[dict], start: date, end: date, today: date) -> Optional[dict]:
    """What the page needs to say that a wage does not go with the pay group, or starts only after the pay month: {rates: the daily rates of
    this period, from: the date a new one must start on to count for all of it, later: {rate, from, look} | None}. later = the next wage,
    starting after the period's last day; look = worth saying by itself: it has started, and not on the first day of the next pay month
    (owner, 29 Dec 2026: 350 saved as starting 29/12, and 12/2026 still counted 120). None: nothing to hold against -- HQ's month, someone
    who left, a probation wage, a route that ended, a month more than one behind. A notice only: no figure and no export reads it."""
    if (p.get("money") or {}).get("source") == "hq" or p["status"]["key"] == "left_before" or today > period_bounds(_next_month(end))[1]:
        return None
    spans = [s for s in p.get("_spans") or [] if s[0] is not None]
    now = rate_on(rates or [], spans[-1][2]) if spans else None
    if not now or now.get("kind") == "probation" or _d((rule or {}).get("route_until")):
        return None
    after = sorted(((d, r) for r in rates if (d := _d(r.get("effective_from"))) and end < d <= period_bounds(_next_month(end))[1]), key=lambda x: x[0])
    later = next(({"rate": _f(r["daily_rate"]), "from": d.isoformat(), "look": d <= today and d != end + timedelta(days=1)}
                  for d, r in after if _f(r["daily_rate"]) != spans[-1][0]), None)
    if p["status"]["key"] == "resigned":
        later = None
    return {"rates": [s[0] for s in spans], "from": max(start, p.get("_first") or start).isoformat(), "later": later}


def _next_month(end: date) -> str:
    """The pay month after the one that ends on `end` ("2027-01" for 25/12/2026)."""
    return f"{end.year + (end.month == 12)}-{end.month % 12 + 1:02d}"


def plus_months(d: date, n: int) -> date:
    """d moved n months on, the day kept where the month has it (31/10 + 4 -> 28/02)."""
    y, m = divmod(d.month - 1 + n, 12)
    y, m = d.year + y, m + 1
    return date(y, m, min(d.day, calendar.monthrange(y, m)[1]))


PROBATION_STALE_MONTHS = 4                       # a probation rate still the latest after this long, with no end date: to look at


def rates_after_probation(rates: list[dict], pe: date) -> list[dict]:
    """The rates entered for after a probation that ends on pe, the earliest first: every rate starting ON or after pe but his first
    one (review, 29 Nov 2026: the rate dialog saves a raise typed on the probation's last day -- its default date -- as kind
    "probation", from pe itself; that is the rate after probation, not a missing one). Pure."""
    dated = sorted(((d, x) for x in rates or [] if (d := _d(x.get("effective_from")))), key=lambda t: (t[0], str(t[1].get("id") or "")))
    return [x for i, (d, x) in enumerate(dated) if i and d >= pe]


def probation_flag(p: dict, rates: list[dict], end: date) -> Optional[dict]:
    """A rate that was never moved on after probation (owner, 29 Nov 2026 -- SB-KK073 ทศพร: 357 ทดลองงาน to 12/11/2026, 400 agreed in a
    memo but never entered, and the pay page showed a green 357 for all of 11/2026): the rate in force on the period's last day (his
    own, if he leaves) is a probation rate and either his probation ends on or before the period's last day with no rate starting
    after it ("no_after"), or no probation end is known and that rate started more than PROBATION_STALE_MONTHS ago ("stale"). None
    otherwise -- a normal rate is never asked about, and nor is someone who leaves on or before his probation's end. Pure."""
    ed = _d(p.get("end_date")) if p.get("status") == "resigned" else None
    r = rate_on(rates or [], min(end, ed) if ed else end)
    if not r or r.get("kind") != "probation":
        return None
    pe = _d(p.get("probation_end"))
    if pe:
        if pe > end or (ed and ed <= pe):
            return None
        if rates_after_probation(rates, pe):
            return None
        return {"kind": "no_after", "text": f"ทดลองงานถึง {dmy(pe)} — ยังไม่มีอัตราหลังทดลองงาน: ใส่ในหน้าพนักงาน"}
    since = _d(r.get("effective_from"))
    if since and plus_months(since, PROBATION_STALE_MONTHS) < end:
        return {"kind": "stale", "text": f"ใช้อัตราทดลองงานตั้งแต่ {dmy(since)} (เกิน {PROBATION_STALE_MONTHS} เดือน) แต่ไม่มีวันครบทดลองงาน"
                                         " — ใส่วันครบทดลองงานและอัตราหลังทดลองงานในหน้าพนักงาน"}
    return None


# --------------------------------------------------------------------------------------------- the rule in words (pure)
def wage_words(spans: list[tuple], rate2=None) -> str:
    """ค่าแรง of one person: "วัน × 350" -- each rate with its dates when it changed inside the period, and the second rate of someone
    who also rides a truck."""
    known = [(i, v, a, b) for i, (v, a, b) in enumerate(spans) if v is not None]
    if not known:
        return "วัน × (ยังไม่มีอัตรา)"
    if len(spans) == 1:
        v = known[0][1]
        return f"วันทำงานในโรงงาน × {num(v)} + วันออกรถอย่างเดียว × {num(rate2)}" if rate2 else f"วัน × {num(v)}"
    words = " + ".join(f"วัน × {num(v)} (ถึง {dmy(b)})" if i == 0 else f"วัน × {num(v)} (ตั้งแต่ {dmy(a)})" for i, v, a, b in known)
    return words + (f" + วันออกรถอย่างเดียว × {num(rate2)}" if rate2 else "")


# how a number reads in a rule, and what stands in its place when there is not one number: (for a whole group, for one person)
RULE_VALUES = {"pct": ("{}%", "% ของแต่ละคน", "(ยังไม่มี %)"), "bag": ("{}", "อัตราของแต่ละคน", "(ยังไม่มีอัตราต่อซอง)"),
               "ot": ("{}", "อัตรา OT ของแต่ละคน", "(ยังไม่มีอัตรา OT)")}


def formula_words(group: str, wage: str, vals: dict, bonus: str = "", person: bool = False) -> str:
    """A group's rule in the workbook's words with the numbers filled in: "ค่าแรง = วัน × 120 · ค่าคอม = (ยอดขาย − ค่าน้ำมันรถ) × 5% · ...".
    vals = {pct, bag, ot}: a number, or None when there is not one. person = one person's own rule: a part he has no number for is
    named as missing -- or left out where the rule says "ถ้ามี" (OPTIONAL)."""
    parts = [f"ค่าแรง = {wage}"]
    for label, text in GROUP_RULES.get(group, []):
        lack = [k for k in RULE_VALUES if "{" + k + "}" in text and vals.get(k) is None]
        if lack and group in OPTIONAL:
            if not person:
                parts.append(OPTIONAL[group])
            continue
        said = text.format(**{k: (shape.format(num(vals[k])) if vals.get(k) is not None else one if person else many)
                              for k, (shape, many, one) in RULE_VALUES.items()})
        parts.append(f"{label} = {said}" if label else said)
    if bonus:
        parts.append(bonus)
    return " · ".join(parts)


def person_formula(group: str, rule: Optional[dict], spans: list[tuple], days: int, ot: bool = False) -> str:
    """One person's rule with HIS rate, %, baht per ซอง, and whether he can get เบี้ยขยัน. "" for someone with no pay group.
    ot = his OT hours are an input (แก่งคอย, paid OT on HQ's sheet) though his group's rule names none: the workbook's "OT ถ้ามี"."""
    if not group or not rule:
        return ""
    vals = {k: (_f(v) if v not in (None, "") else None) for k, v in (("pct", rule.get("commission_pct")), ("bag", rule.get("bag_rate")), ("ot", rule.get("ot_rate")))}
    said = [f"เบี้ยขยัน {money(BONUS_BAHT)} ถ้ามาครบ {days} วัน" if rule.get("bonus") else "ไม่มีเบี้ยขยัน"]
    if ot and not any(label == "OT" for label, _text in GROUP_RULES.get(group, [])):
        said.insert(0, "OT = " + OT_RULE.format(ot=num(vals["ot"]) if vals["ot"] is not None else RULE_VALUES["ot"][2]))
    return formula_words(group, wage_words(spans, _f(rule.get("rate2")) or None), vals, " · ".join(said), person=True)


def build_rules(rows: list[dict], ctx: dict) -> dict:
    """The rules card: the general rules, one line each, and one line per pay group -- its rule with the group's real numbers where
    everyone in it has the same one, how many people of this period are in it (and how many of those are set aside), and whether
    the group gets เบี้ยขยัน. A group nobody is in still shows, with the workbook's numbers."""
    start, end = ctx["start"], ctx["end"]
    general = [t.format(start=dmy(start), end=dmy(end), days=(end - start).days + 1, bonus=money(BONUS_BAHT), bag_price=BAG_PRICE, kk_rest=KK_REST_DAYS) for t in RULES_GENERAL]
    if HOLD_BRANCHES:
        general.append(RULE_HOLD.format(hold=hold_words()))
    worked = [p for p in rows if p["status"]["key"] != "left_before"]
    groups = []
    for g in GROUP_ORDER + sorted({p["group"] for p in worked if p["group"] and p["group"] not in GROUP_ORDER}):
        mine = [p for p in worked if p["group"] == g]
        # the numbers come from the people the rule still describes: not from someone left in a route group after his route ended
        # (SB-PD011 in 2026-12: 400 at หน้าโรง, and DRV-E's line must go on saying 350)
        like = [p for p in mine if p["id"] not in ctx["off_rule"]]
        rules = [ctx["rules"].get(p["id"]) or {} for p in like]

        def one(key: str, values: list):
            got = {round(_f(v), 2) for v in values if v not in (None, "")}
            return GROUP_DEFAULTS.get(g, {}).get(key) if not like else got.pop() if len(got) == 1 else None
        rate = one("rate", [ctx["base_rate"].get(p["id"]) for p in like])
        vals = {"pct": one("pct", [r.get("commission_pct") for r in rules]), "bag": one("bag", [r.get("bag_rate") for r in rules]),
                "ot": one("ot", [r.get("ot_rate") for r in rules])}
        bonus = any(r.get("bonus") for r in rules) if like else g in DRIVER_GROUPS
        tail = [f"เบี้ยขยัน {money(BONUS_BAHT)}"] if bonus else []
        # the workbook's "OT ถ้ามี": a group whose rule names no OT, with people whose OT hours are asked (แก่งคอย's DAY people)
        with_ot = sorted({p["branch"] for p in mine if p["cells"]["ot"]["state"] != "na"}, key=lambda b: BRANCHES.index(b) if b in BRANCHES else 9)
        if with_ot and not any(label == "OT" for label, _text in GROUP_RULES.get(g, [])):
            tail.insert(0, f"({', '.join(with_ot)}: + OT ถ้ามี)")
        row = {"group": g, "label": GROUP_LABELS.get(g, g), "people": len(mine), "bonus": bonus,
               "formula": formula_words(g, f"วัน × {num(rate)}" if rate is not None else "วัน × อัตราของแต่ละคน", vals, " · ".join(tail))}
        if any(p["hold"] for p in mine):
            row["hold"] = sum(1 for p in mine if p["hold"])
        groups.append(row)
    return {"general": general, "groups": groups, "source": RULES_SOURCE}


# --------------------------------------------------------------------------------------------- working days from เวลาทำงาน (pure)
# Owner, 28 Nov 2026: the working days of สระบุรี's staff who are not route drivers come from the attendance page -- a day counts 1 when
# its shift is complete or the owner approved it (or added it by hand); ค่าแรงครึ่งวัน 0.5; ไม่จ่าย 0; ค่าแรงเต็ม + หักเงิน 1, its amount a
# fine; a ควบกะ day (two shifts) counts 2 at สระบุรี -- only on his press since 2026-12 (attendance.DOUBLE_SINCE).
# A flagged day with no decision yet is not counted, and the cell waits for it.
ATT_BRANCH = "สระบุรี"
ATT_KINDS = [("ok", "ครบกะ"), ("approve", "อนุมัติ"), ("manual", "เพิ่มเอง"), ("full_penalty", "ค่าแรงเต็ม + หักเงิน"), ("half", "ครึ่งวัน"),
             ("unpaid", "ไม่จ่าย"), ("double", "ควบกะ (2 วัน)")]
ATT_SOURCE = "ตามเวลาทำงาน"


def attendance_month(month: str, employees: list[dict], punches: list[dict], reviews: list[dict], line: Optional[dict] = None) -> Optional[dict]:
    """{employee id: his month on the attendance page} -- app/attendance.py's own build_month over the same scans and decisions, so
    the shifts, flags and ควบกะ are exactly the ones the owner decided on (owner, 28 Nov 2026). None when it cannot be worked out."""
    stamps: dict = {}
    for r in punches:
        try:
            stamps.setdefault(r["employee_id"], []).append(datetime.fromisoformat(str(r["punched_at"])[:19]))
        except (KeyError, TypeError, ValueError):
            continue
    try:
        # the LINE sessions too (app/line_shift.py): the timetable reads a mapped person's scans around them, so the pay page must as well
        out = att_rules.build_month(month, {e["id"]: e for e in employees}, stamps, reviews, line)
    except Exception:                                        # a day the attendance rules cannot read must not blank the pay page
        logger.exception("payroll checklist: attendance month")
        return None
    return {x["employee_id"]: x for x in out["people"]}


def count_attendance(person: dict, first: date, last: date) -> Optional[dict]:
    """One person's working days from his attendance month, his own days of the period only (first..last); None when he has none
    there. {total, counts {kind: days}, double (ควบกะ days counted), open [flagged dates not decided], fines [{day, amount}],
    days [{day, worth, double, minutes, flag, kind}] (the days that count), expected (his shift in minutes), not_double (days the page
    marks ควบกะ that are not two shifts: counted once), ask_two [dates as long as two shifts, counted once until he presses ควบกะ:
    attendance.DOUBLE_SINCE]}. Owner, 28 Nov 2026: the decision wins, on a complete day too (a day "came,
    scanned, did not work" is ไม่จ่าย). A ควบกะ day counts 2 only when it really covers about two shifts (two_shifts): the attendance
    page marks any day with two complete scan pairs, a lunch break re-scan among them."""
    total, counts, double, open_days, fines, counted, seen = 0.0, {k: 0 for k, _ in ATT_KINDS}, 0, [], [], [], False
    expected = int(person.get("expected") or att_rules.DEFAULT_SHIFT)
    not_double, ask_two = 0, []
    for d in person.get("days") or []:
        day = _d(d.get("date"))
        if not day or not first <= day <= last:
            continue
        seen = True
        r = d.get("review") or {}
        decision = r.get("decision")
        if decision in att_rules.FRACTION:
            kind = "manual" if d.get("flag") == "manual" and decision == "approve" else decision
            worth = att_rules.FRACTION[decision]
            if decision == "full_penalty" and _f(r.get("deduct_amount")) > 0:
                fines.append({"day": day, "amount": round(_f(r["deduct_amount"]), 2)})
        elif d.get("flag") == "ok":
            kind, worth = "ok", 1.0
        else:                                                # a single scan or a short shift nobody has decided yet
            open_days.append(day)
            continue
        counts[kind] += 1
        # a long day the page reads as ควบกะ counts 2 unless the owner pressed อนุมัติ there, which means ONE day (owner,
        # 29 Nov 2026, SB-FR009 25/11 08:05 -> 23:01: "not ควบกะ its the morning scan from the day before"); his ควบกะ decision means 2
        two = decision == "double" or (decision != "approve" and two_shifts(d, expected))
        if decision == "double":                             # the owner's ควบกะ: already 2 (FRACTION), never doubled again
            double += 1
            total += worth
            counted.append({"day": day, "worth": worth, "double": True, "minutes": int(d.get("minutes") or 0), "flag": d.get("flag"), "kind": kind})
            continue
        if two:                                              # ควบกะ: two days' wage at สระบุรี (owner, 27 Nov 2026)
            worth *= 2
            double += 1 if worth else 0
        elif d.get("ask_two"):
            if not decision:
                ask_two.append(day)
        elif d.get("double") and worth:
            not_double += 1
        total += worth
        counted.append({"day": day, "worth": worth, "double": two, "minutes": int(d.get("minutes") or 0), "flag": d.get("flag"), "kind": kind})
    if not seen:
        return None
    # the LINE check of his days in first..last (app/line_shift.py): counted for the note only, never for the money
    line = None
    if isinstance(person.get("line"), dict):
        line = {k: 0 for k in ("match", "unknown", "mismatch")}
        for x in person["line"].get("days") or []:
            day = _d(x.get("date"))
            if day and first <= day <= last and x.get("status") in line:
                line[x["status"]] += 1
    return {"total": round(total, 2), "counts": counts, "double": double, "open": open_days, "fines": fines, "days": counted,
            "expected": expected, "not_double": not_double, "ask_two": ask_two, **({"line": line} if line is not None else {})}


def two_shifts(d: dict, expected: int) -> bool:
    """Is this attendance day a real ควบกะ (two days' wage)? The page marks it double (two complete scan pairs, or one long day), it is
    not flagged short or a single scan or added by hand, and it is at least one and a half of his shifts long -- attendance's own
    long-day measure (owner, 28 Nov 2026: a normal day with a break scan, 07:00-12:00 / 12:45-19:00, is one day, never two). A driver's
    or เด็กรถ's day of two shifts ("twice") is never one by itself: it waits for the owner, and only his ควบกะ makes it 2 (owner, 30 Nov
    2026, SB-PD051 06/11). Nor is anyone's long day since 2026-12 ("ask_two": attendance.DOUBLE_SINCE; owner, 29 Dec 2026)."""
    return bool(d.get("double")) and not d.get("ask_two") and d.get("flag") not in ("short", "single", "manual", "twice") and int(d.get("minutes") or 0) >= expected * 3 // 2


def _by_person(rows: list[dict]) -> dict:
    out: dict = {}
    for r in rows or []:
        out.setdefault(r.get("employee_id"), []).append(r)
    return out


def attendance_days(p: dict, ctx: dict) -> Optional[dict]:
    person = (ctx.get("attendance") or {}).get(p["id"])
    return count_attendance(person, p["first"], p["last"]) if person else None


def open_words(days: list[date]) -> str:
    return f"เวลาทำงาน: รอตัดสิน {len(days)} วัน ({runs(days)})" if len(days) <= 6 else f"เวลาทำงาน: รอตัดสิน {len(days)} วัน"


def attendance_words(att: dict) -> str:
    """'ตามเวลาทำงาน: ครบกะ 24 · อนุมัติ 2 · ครึ่งวัน 2 (นับ 1) · ไม่จ่าย 1 (นับ 0) · ควบกะ 1 วัน (นับวันละ 2)'."""
    n = att["counts"]
    parts = [f"{label} {n[k]}" + (f" (นับ {num(n[k] * 0.5)})" if k == "half" else " (นับ 0)" if k == "unpaid" else "") for k, label in ATT_KINDS if n[k]]
    if att["double"]:
        parts.append(f"ควบกะ {att['double']} วัน (นับวันละ 2)")
    if att.get("not_double"):
        parts.append(f"สแกน 2 รอบแต่ไม่ถึง 2 กะ {att['not_double']} วัน (นับวันละ 1)")
    if att.get("ask_two"):
        parts.append(f"สแกนยาวเหมือน 2 กะ {len(att['ask_two'])} วัน ({runs(att['ask_two'])}) นับวันละ 1 จนกว่าจะกด ควบกะ")
    return f"{ATT_SOURCE}: " + (" · ".join(parts) if parts else "ไม่มีวันที่นับ")


def truck_dates(att: dict, driver: dict, first: date, last: date) -> list[tuple[date, float]]:
    """The days a production worker with two rates rode the truck only (owner, 26 Nov 2026: out and back, under 12 hours, 344), each with
    its worth: his working days on which the driver he rides with drove his route himself, that are not a full plant shift of his
    (worked less than his shift less the grace -- attendance's own "short" measure) and not ควบกะ. The rest of his days are plant days
    (390), the day he went out on the truck and came back to keep working among them. Only a day with complete scans says how long he
    worked: a single scan the owner approved, or a day added by hand, is a plant day (owner's review, 28 Nov 2026 -- approved = a full
    day). Dated, so ค่าแรง can pay each date at its own rate (app/payroll_money.py)."""
    drove = {d for d in driver["own"] if first <= d <= last}
    full = att["expected"] - att_rules.LATE_GRACE
    return [(x["day"], x["worth"]) for x in att["days"] if x["worth"] > 0 and x["day"] in drove and not x["double"]
            and x.get("flag") not in ("single", "manual") and 0 < x["minutes"] < full]


def truck_days(att: dict, driver: dict, first: date, last: date) -> float:
    """How many truck-only days (truck_dates)."""
    return round(sum(w for _d, w in truck_dates(att, driver, first, last)), 2)


def unknown_length(att: dict, driver: dict, first: date, last: date) -> list[date]:
    """His counted days on which his driver drove whose length the scans do not say (a single scan approved, a day added by hand):
    counted as plant days by truck_days, named in the note."""
    drove = {d for d in driver["own"] if first <= d <= last}
    return sorted(x["day"] for x in att["days"] if x["worth"] > 0 and x["day"] in drove and not x["double"]
                  and (x.get("flag") in ("single", "manual") or not x["minutes"]))


def attendance_cell(att: dict, driver: Optional[dict], first: date, last: date, rate2: Optional[float], slip: str = "") -> dict:
    """The days cell from his attendance month (owner, 28 Nov 2026): ok when every flagged day is decided, carry while some wait (those
    are not counted). A เด็กรถ's line names his driver's own days beside it, as a check. Someone with a second rate who rides with a
    driver gets both numbers: value = all his days, split = {plant, truck} -- ค่าแรง = plant x the rate + truck x rate2. slip = his
    ใบลงเวลา's words (slip_notes): a note only, never the state (owner, 7 Dec 2026: open slip items never hold the export)."""
    notes = [attendance_words(att)]
    if att["open"]:
        notes.append(open_words(att["open"]) + " ยังไม่นับ")
    if att.get("line"):                                      # information only (owner, 3 Dec 2026): never changes the state or the money
        from app import line_shift
        notes.append(line_shift.summary_words(att["line"]))
    if slip:
        notes.append(slip)
    state = "carry" if att["open"] else "ok"
    extra: dict = {}
    if driver and not driver["early"]:
        mine = sum(1 for d in driver["own"] if first <= d <= last)
        notes.append(f"คนขับ {driver['who']} ขับเอง {mine} วัน")
        if rate2:
            truck = truck_days(att, driver, first, last)
            extra = {"split": {"plant": round(att["total"] - truck, 2), "truck": truck}}
            notes.insert(0, f"โรงงาน {num(extra['split']['plant'])} วัน · ออกรถ {num(truck)} วัน ({money(rate2)})")
            blind = unknown_length(att, driver, first, last)
            if blind:
                notes.append(f"{runs(blind)} ไม่รู้ชั่วโมง (สแกนขาเดียว / เพิ่มเอง) นับเป็นวันโรงงาน")
            gaps = [d for d in driver["missing"] if first <= d <= last]
            if gaps:                                         # the truck days may not all be known yet
                state = "carry"
                notes.append(f"คนขับยังไม่ได้ลง {runs(gaps)} (วันออกรถอาจยังไม่ครบ)")
    return {**cell(state, att["total"], f"{num(att['total'])} วัน", " · ".join(notes)), **extra}


def slip_notes(month: str, source, people, employees: list[dict], rules, closings, uploads) -> Optional[dict]:
    """ใบลงเวลา on the pay page (owner, 7 Dec 2026: "note" -- open slip items never hold the export): the timetable's own
    timeslip_check.attach over a copy of the attendance month, read for its words only -- {people: {id: "ใบลงเวลา: ตรวจแล้ว · ไม่ตรง n ·
    รอตัดสิน n"}, open, mismatch, words}. source = _read's "timeslip" ({got: timeslip.slips_for}); None when there is nothing to say
    or it cannot be worked out (logged, never a failure: the money does not use it)."""
    if not isinstance(source, dict) or not isinstance(source.get("got"), dict) or not source["got"].get("sheet_id") or not people:
        return None
    from app import timeslip_check as tc
    try:
        out = {"month": month, "people": copy.deepcopy(list(people.values()))}
        ends = [str(u.get("period_end"))[:10] for u in uploads or [] if u.get("period_end")]
        meta = att_rules.slip_meta(month, employees or [], [r for r in rules or [] if isinstance(r, dict) and r.get("employee_id")], closings,
                                   max(ends) if ends else None, source["got"].get("acks"))
        meta["loaded_to"] = att_rules.slip_loaded_to(out, meta["loaded_to"])
        tc.attach(out, tc.from_store(source["got"]), meta)
    except Exception:                                        # noqa: BLE001 -- a note: never the reason a month cannot be read
        logger.exception("payroll checklist: time slips")
        return None
    words = {}
    for p in out["people"]:
        block = p.get("slip")
        if not block:
            continue
        if block.get("state") != "checked":
            words[p["employee_id"]] = "ใบลงเวลา: ยังไม่ตรวจ"
            continue
        items = block.get("items") or []
        words[p["employee_id"]] = tc.note_words({"slips": 1, "checked": True, "mismatch": sum(1 for i in items if i["status"] != "match"),
                                                 "open": sum(1 for i in items if i["open"])})
    note = out["slip"]["note"]
    return {"people": words, "open": note["open"], "mismatch": note["mismatch"], "words": out["slip"]["note_words"]}


RULE_FORM = "แก้กติกาคิดเงินของคนนี้"             # the pay page's rule form (static/payroll.js pwRuleBox), named in notes that send there
TIMETABLE = "เลือกในหน้าเวลาทำงาน"                 # the timetable's วันเด็กรถ switches (app/attendance_truck.py), the other place to set them
AUTO_FIX = "แก้ได้ที่หน้าเวลาทำงาน"


def truck_auto(p: dict, rule: Optional[dict], ctx: dict) -> Optional[dict]:
    """His เด็กรถ days as the timetable has them (owner, 29 Nov 2026: the days the scans show as rides count by themselves, the owner
    switches any day on or off -- app/attendance_truck.effective): {days, auto, unchecked, off, whole}; None when they cannot be known
    here (not สระบุรี's timetable, his attendance month or the switches not read): the cell then reads the box alone, as before."""
    plant = ctx.get("truck_plant")
    person = (ctx.get("attendance") or {}).get(p["id"])
    if plant is None or not person or p.get("first") is None or p.get("branch") != ATT_BRANCH:
        return None
    from app import attendance_truck                         # it imports this module: taken here, once both are loaded
    return attendance_truck.effective_of(person, {**(rule or {}), "truck_plant": plant.get(p["id"])}, ctx["month"], (p["first"], p["last"]))


def truck_marks(rule: Optional[dict], month: str) -> Optional[list[date]]:
    """The truck-only dates the owner typed for this pay month (employee_pay_rules.truck_days {"YYYY-MM": ["YYYY-MM-DD", ...]}), sorted;
    None when he has not settled the month. An empty list = settled: no truck day."""
    raw = (rule or {}).get("truck_days")
    if not isinstance(raw, dict) or month not in raw:
        return None
    days = raw[month] if isinstance(raw[month], list) else []
    return sorted({d for d in (_d(x) for x in days) if d})


def owner_truck_map(att: dict, marks: list[date], first: date, last: date) -> tuple[list[date], list[date], dict]:
    """(the owner's truck dates that are counted days of his attendance month, those that are not, {date: its truck worth}): a half day
    counts its half, a ควบกะ day one truck day (the rest of it plant)."""
    worth = {x["day"]: x["worth"] for x in att["days"] if x["worth"] > 0 and first <= x["day"] <= last}
    good, bad = [d for d in marks if d in worth], [d for d in marks if d not in worth]
    return good, bad, {d: min(worth[d], 1.0) for d in good}


def unpaid_days(att: dict) -> set[date]:
    """The days of his attendance month decided ไม่จ่าย: a truck date on one of them is paid nothing either way -- not a date to check
    (review, 29 Nov 2026: a day confirmed as เด็กรถ, then decided ไม่จ่าย, kept the cell amber and the export blocked)."""
    return {x["day"] for x in att.get("days") or [] if x.get("kind") == "unpaid"}


def split_dated(dated: list[tuple], truck: dict) -> list[tuple]:
    """His counted dates with the truck-only part of each date taken out as kind "truck" (truck = {date: worth on the truck}); what is
    left of a date (the rest of a ควบกะ) stays as it was."""
    out = []
    for day, worth, kind in dated:
        t = min(worth, truck.get(day, 0.0))
        if t > 0:
            out.append((day, t, "truck"))
        if worth - t > 0:
            out.append((day, round(worth - t, 2), kind))
    return out


def owner_truck_cell(c: dict, att: Optional[dict], marks: Optional[list[date]], first: date, last: date, rate2: float,
                     auto: Optional[dict] = None) -> dict:
    """The days cell of someone with a second rate whose days no driver splits (owner, 29 Nov 2026: SB-FR034, SB-FR076, SB-FR080 ride
    with no one driver -- "ต้องแยกวันออกรถ (344)" stayed amber for ever). His truck-only dates (marks): split = {plant, truck}, truck =
    those of the dates that are counted days of his attendance month (a half day counts its half; a ควบกะ day one truck day, the rest of
    it plant). A date that is no counted day is named and keeps the cell amber; one whose flag is not decided yet says it counts once it is;
    one decided ไม่จ่าย is only said (nothing is paid that day at either rate).
    auto (truck_auto) = the timetable knows his days: marks are its เด็กรถ days -- detected by themselves, switched there -- and the month
    is always known (none detected, none switched = no truck day). The automatic days are named with where to change them; those the owner
    has not looked at yet are said (ยังไม่ได้ตรวจ) but never keep the cell amber: the money is the same (owner, 29 Nov 2026). Without auto,
    the box alone: not typed yet, the reminder stays, and says where to set it."""
    def carry(note: str) -> dict:
        return {**c, "state": "carry" if c["state"] == "ok" else c["state"], "note": " · ".join(x for x in (c["note"], note) if x)}
    if marks is None:
        pick = f" หรือ{TIMETABLE}" if att is not None else ""
        return carry(f"ต้องแยกวันออกรถ ({money(rate2)}) — ใส่วันออกรถได้ที่ {RULE_FORM}{pick}")
    if att is None:                                           # his days are not the attendance page's: the dates cannot be checked
        return carry(f"เจ้าของใส่วันออกรถ {', '.join(dm(d) for d in marks) or 'ไม่มี'} แต่วันทำงานของคนนี้ไม่ได้มาจากหน้า เวลาทำงาน — ยังแยกไม่ได้")
    good, bad, by_day = owner_truck_map(att, marks, first, last)
    truck = round(sum(by_day.values()), 2)
    split = {"plant": round(att["total"] - truck, 2), "truck": truck}
    counted = set(good)
    auto_days = [d for d in (_d(x) for x in (auto or {}).get("auto") or []) if d in counted]
    todo = [d for d in (_d(x) for x in (auto or {}).get("unchecked") or []) if d in counted]
    picked = auto is not None and not auto.get("whole")       # the timetable's switches, not the box's typed list
    if auto_days:
        some = f" ({', '.join(dm(d) for d in auto_days)})" if len(auto_days) < len(good) else ""
        check = "" if not todo else " (ยังไม่ได้ตรวจ)" if len(todo) == len(auto_days) else f" (ยังไม่ได้ตรวจ {len(todo)} วัน)"
        said = f"ออกรถ {', '.join(dm(d) for d in good)} ({money(rate2)}) — ตรวจพบอัตโนมัติ {len(auto_days)} วัน{some}{check} {AUTO_FIX}"
    elif good:
        said = f"ออกรถ {', '.join(dm(d) for d in good)} ({money(rate2)}) ตามที่เจ้าของ" + ("เลือก" if picked else "ใส่")
    elif picked and not marks:
        said = "ไม่มีวันออกรถ" + ("" if (auto or {}).get("off") else f" (ไม่พบวันที่น่าจะเป็นวันเด็กรถ — {AUTO_FIX})")
    else:
        said = "ไม่มีวันออกรถ (เจ้าของยืนยัน)" if not marks else ""
    off = [d for d in (_d(x) for x in (auto or {}).get("off") or []) if d] if picked else []
    if off:                                                   # found by the scans, switched off by the owner: said, so it is seen
        said += f" · ตรวจพบ {', '.join(dm(d) for d in off)} แต่เจ้าของปิดไว้ (ไม่ใช่วันเด็กรถ) — {AUTO_FIX}"
    waits = [d for d in bad if d in set(att.get("open") or [])]      # a flagged day not decided yet: it counts once it is (review, 29 Nov 2026)
    nopay = [d for d in bad if d in unpaid_days(att)]               # decided ไม่จ่าย: nothing to pay at either rate, nothing to check
    lost = [d for d in bad if d not in waits and d not in nopay]
    wrong = f"{', '.join(dm(d) for d in lost)} ไม่ใช่วันทำงานที่นับ — ไม่นับเป็นวันออกรถ ต้องตรวจ" if lost else ""
    wait = f"{', '.join(dm(d) for d in waits)} ยังไม่ได้ตัดสินวันนี้ในหน้าเวลาทำงาน — ตัดสินแล้วจึงนับเป็นวันออกรถ" if waits else ""
    unpaid = f"{', '.join(dm(d) for d in nopay)} ตัดสินไม่จ่าย — ไม่นับเป็นวันออกรถ" if nopay else ""
    notes = [f"โรงงาน {num(split['plant'])} วัน · ออกรถ {num(truck)} วัน ({money(rate2)})", c["note"], said, wrong, wait, unpaid]
    state = "carry" if (lost or waits) and c["state"] == "ok" else c["state"]
    # split_by: the rule form keeps its วันออกรถ box for a split it made itself -- a เด็กรถ whose driver gives no split this month
    # (route ended, early) lost the box once his dates were saved, a driver's split looking the same (review, 29 Nov 2026)
    out = {**cell(state, c["value"], c["text"], " · ".join(x for x in notes if x)), "split": split, "split_by": "owner"}
    if auto is not None:                                      # the box's hint on the pay page: what the timetable counts by itself
        # listed: every เด็กรถ date of the month, counted or not yet -- what the box is filled with, so a day added there keeps the rest
        out["truck_auto"] = {"days": [x.isoformat() for x in good], "auto": [x.isoformat() for x in auto_days], "unchecked": [x.isoformat() for x in todo],
                             "listed": [x.isoformat() for x in marks], "whole": bool(auto.get("whole"))}
    return out


def build_person(p: dict, ctx: dict) -> dict:
    """One row of the per-person table: every column decided. ctx = what build() prepared (the period, the sources by person)."""
    start, end = ctx["start"], ctx["end"]
    rule = ctx["rules"].get(p["id"])
    group = (rule or {}).get("pay_group") or ""
    base = {"id": p["id"], "code": p.get("code") or "", "name": _norm(p.get("full_name")), "nickname": p.get("nickname") or "", "branch": p.get("branch") or "",
            "position": p.get("position") or "", "group": group, "group_label": GROUP_LABELS.get(group, group),
            # set aside with his branch, or his own pay held by the owner (pay_hold): listed and worked out, in no count, no total, no file
            "hold": not p["left_before"] and (held(p.get("branch")) or bool(hold_on(rule, ctx["month"]))),
            "pay_hold": None if p["left_before"] else hold_on(rule, ctx["month"]),
            "rule": {k: rule.get(k) for k in RULE_FIELDS} if rule else None}
    cells = {k: NA for k in KEYS}
    owed = ctx["owed"].get(p["id"])
    decided = ctx.get("refund_by", {}).get(p["id"])
    base["refund_by"] = {**decided, "on": decided["on"].isoformat() if decided["on"] else None} if decided else None
    if p["left_before"]:
        cells["refund"] = refund_cell(owed, decision=decided, later=refund_later(rule, ctx["month"]))
        status = status_of(p, start, end, None)
        # HQ's own sheet paid him after the last day IceBox has (SB-FR101: last day 02/06/2026 here, 27 days x 390 on HQ's 10/2026 sheet;
        # review, 29 Nov 2026): HQ's month shows what HQ paid, never only his savings, and the page says the last day is to be checked
        own, prev = sheet_rows(p, ctx)
        ed = _d(p.get("end_date"))
        late = next((r for r in (own, prev) if r and ed and re.fullmatch(r"20\d\d-(0[1-9]|1[0-2])", str(r.get("month") or ""))
                     and period_bounds(str(r["month"]))[0] > ed and _f((r.get("parts") or {}).get("wage")) > 0), None)
        if late:
            status = {**status, "detail": f"HQ จ่ายค่าแรงงวด {my(late['month'])} หลังวันสุดท้ายในระบบ ({dmy(ed)}) — ตรวจวันลาออกในหน้าพนักงาน"}
        elif decided and decided["kind"] == "withheld":       # the row says the decision and its reason (owner, 29 Nov 2026)
            status = {**status, "detail": f"{withheld_words(decided)} (สะสม {money(owed['balance'])} บาท อยู่กับบริษัท)" if owed else withheld_words(decided)}
        return _finish({**base, "status": status, "rate": None, "rate2": None, "formula": "",
                        "go": {"refund": [{"to": "employee", "emp": p["id"], "part": "pay"}]}, "_dated": [], "_spans": [], "_loan_items": [],
                        "_hq": (own, prev) if own else None}, cells)
    first, last = p["first"], p["last"]
    # his counted days, dated [(date, worth, kind)] -- kind route | plant | truck | driver | scan --, kept for the money (app/payroll_money.py:
    # each date at its own rate, เบี้ยขยัน needs every date). None = his days come as a count only (แก่งคอย's work record). build() takes it
    # off the answer again.
    dated: Optional[list] = []
    att = None                                               # his เวลาทำงาน days, when they are what his days come from
    helper_waits = False                                     # a เด็กรถ whose own days wait: his driver's stand in
    att_after = None                                         # a route that ended: the page gives his days after this one
    own, prev = sheet_rows(p, ctx)                           # HQ's sheet of this very month (HQ already paid it), else the latest one before
    ref = own or prev
    parts, deds = (ref or {}).get("parts") or {}, (ref or {}).get("deductions") or {}

    # ---- group, rate
    cells["group"] = cell("ok", text=group, note=GROUP_LABELS.get(group, "")) if rule else cell("miss", note="ยังไม่ได้ตั้งกลุ่มคิดเงิน")
    if ctx["rates"] is None:
        cells["rate"], rate, spans = cell("miss", note="โหลดอัตราค่าแรงไม่สำเร็จ"), None, []
    else:
        cells["rate"], rate, spans = rate_cell(ctx["rates"].get(p["id"], []), first, last, rule)
        # never green on a rate that was never moved on after probation (owner, 29 Nov 2026: SB-KK073): amber, which holds his export
        flag = probation_flag(p, ctx["rates"].get(p["id"], []), end)
        if flag:
            c = cells["rate"]
            cells["rate"] = {**c, "state": "carry" if c["state"] == "ok" else c["state"], "note": " · ".join(x for x in (c["note"], flag["text"]) if x)}
    rate2 = _f((rule or {}).get("rate2")) or None
    kk = p.get("branch") in WORK_BRANCHES                    # days, OT and ค่าเที่ยว from the work table only (owner, 29 Nov 2026)

    # ---- days, sales, bags
    scans = {d for d in ctx["scans"].get(p["id"], ()) if first <= d <= last}
    until = _d((rule or {}).get("route_until")) if group in ROUTE_GROUPS else None
    route = on_route(p, rule)                                # False as well for a route that ended before his first day of the period
    bags = bool((rule or {}).get("bag_rate"))
    rc = ctx["route_own"].get(p["id"])
    # the rate that goes with the group's rule: of the route, for someone whose route ended inside the period (build_rules)
    ctx["base_rate"][p["id"]] = (spans[0][0] if route and until and until < last else spans[-1][0]) if spans else None
    if group in ROUTE_GROUPS and not route:                  # left in a route group after his route ended: the group's rule is not his any more
        ctx["off_rule"].add(p["id"])
    net = route and group in NET_OF_FUEL_GROUPS              # commission on sales after the truck's fuel: what is typed is before it
    if route and group in FUEL_GROUPS:                       # the truck's fuel: off the sales of A, B, C; off ทวาย's ซอง
        cells["fuel"] = fuel_cell(p, ctx)
    if first > last:                                         # a start date after the last day: nothing can be counted
        cells["days"] = cell("miss", note="วันเริ่มงาน / วันสุดท้ายในระบบไม่ถูกต้อง")
        if route:
            cells["sales"] = cells["days"]
    elif route and rc is None:
        cells["days"] = cells["sales"] = cell("miss", note="โหลดยอดขายรายวันไม่สำเร็จ")
        if bags:
            cells["bags"] = cells["days"]
    elif route and rc["early"]:                              # the first day of the period: nothing is expected before tomorrow
        cells["days"] = cell("carry", 0, "0 วัน", EARLY)
        cells["sales"] = cell("carry", 0, "0", EARLY)
        if bags:
            cells["bags"] = cell("carry", 0, "0 ซอง", EARLY)
    elif route:
        state, notes = "ok", []
        if rc["missing"]:
            state = "miss"
            notes.append("ยังไม่ได้ลง " + runs(rc["missing"]))
        if rc["spare"]:
            notes.append(f"หยุด {len(rc['spare'])} วัน (สำรองขับ)")
        worked = len(rc["own"])
        dated = [(d, 1.0, "route") for d in rc["own"]]
        if until and until < last:                           # the route ended: other work after that -- his scans stand in for those days
            after = [until + timedelta(days=i) for i in range(1, (last - until).days + 1)]
            seen = sorted(d for d in scans if d > until)
            span = f"{dm(after[0])}-{dm(after[-1])}" if len(after) > 1 else dm(after[0])
            person = (ctx.get("attendance") or {}).get(p["id"]) if p.get("branch") == ATT_BRANCH else None
            # สระบุรี: the days after the route come from the attendance page, decided like everyone else's (owner, 29 Nov 2026)
            post = count_attendance(person, until + timedelta(days=1), last) if person else None
            if post:
                att_after = until
                ctx["att_used"].add(p["id"])
                if post["open"]:
                    state = "carry" if state == "ok" else state
                    ctx["att_open"][p["id"]] = post["open"]
                notes += [f"ขับรถสาย {worked} วัน", f"{span} ทำงานอื่น {num(post['total'])} วัน ({attendance_words(post)})"]
                if post["open"]:
                    notes.append(open_words(post["open"]) + " ยังไม่นับ")
                worked = worked + post["total"]
                dated += [(x["day"], x["worth"], "plant") for x in post["days"] if x["worth"] > 0]
            elif seen:
                state = "carry" if state == "ok" else state
                notes += [f"ขับรถสาย {worked} วัน", f"{span} ทำงานอื่น: มีสแกน {len(seen)} วัน ยังไม่ได้สรุป"]
                worked += len(seen)
                dated += [(d, 1.0, "scan") for d in seen]
            else:
                state = "miss"
                notes.append(f"{span} ทำงานอื่น ยังไม่มีข้อมูลวันทำงาน")
        cells["days"] = cell(state, worked, f"{num(worked)} วัน", " · ".join(notes))
        gap =f"ยังขาด {len(rc['missing'])} วัน" if rc["missing"] else ""
        split = p["id"] in ctx["split"]
        sold = rc["lod"] if split else rc["money"]
        # his sales and ซอง are of his own days only; the fuel of a day someone else drove is free (owner, 28 Nov 2026): fuel_cell
        # leaves a stand-in's fuel out and says how much
        fuel = cells["fuel"]
        after = f" · หลังหัก {money(sold - fuel['value'])}" if fuel["state"] == "ok" and not rc["missing"] else ""
        before = "ก่อนหักค่าน้ำมัน" + after if net else ""
        cells["sales"] = cell("miss" if rc["missing"] else "ok", sold, money(sold), " · ".join(x for x in ("เฉพาะยอดหลอด" if split else "", before, gap) if x))
        if bags:
            cells["bags"] = cell("miss" if rc["missing"] else "ok", rc["zong"], f"{rc['zong']:,} ซอง", gap)
    else:
        driver = ctx["route_own"].get((rule or {}).get("rides_with"))
        # สระบุรี: the attendance page's shifts and the owner's decision on each flagged day (owner, 28 Nov 2026). A เด็กรถ who follows
        # his driver keeps the driver's days until every flagged day of his own is decided.
        att = attendance_days(p, ctx) if p.get("branch") == ATT_BRANCH else None
        if att and att["open"]:
            ctx["att_open"][p["id"]] = att["open"]
        helper_waits = bool(att and att["open"] and driver)
        if att and not helper_waits:
            cells["days"] = attendance_cell(att, driver, first, last, rate2, ((ctx.get("slip") or {}).get("people") or {}).get(p["id"], ""))
            ctx["att_used"].add(p["id"])
            dated = [(x["day"], x["worth"], "plant") for x in att["days"] if x["worth"] > 0]
            if "split" in cells["days"]:                     # split by his driver's own days: those dates are paid at rate2
                dated = split_dated(dated, dict(truck_dates(att, driver, first, last)))
            through = ctx.get("att_through")
            if through and through < min(last, ctx["upto"]):      # the fingerprint file stops short: days after it are not known yet
                c = cells["days"]
                cells["days"] = {**c, "state": "carry" if c["state"] == "ok" else c["state"], "note": f"{c['note']} · ไฟล์สแกนนิ้วมีถึง {dmy(through)} เท่านั้น"}
        elif kk:                                             # filled from the work table below, never from his scans or a driver's days
            pass
        elif scans and not helper_waits:
            lost = " · โหลดเวลาทำงานไม่สำเร็จ" if ctx.get("attendance") is None and p.get("branch") == ATT_BRANCH else ""
            cells["days"] = cell("carry", len(scans), f"{len(scans)} วัน", f"มีสแกน {len(scans)} วัน ยังไม่ได้สรุปเป็นวันทำงาน{lost}")
            dated = [(d, 1.0, "scan") for d in sorted(scans)]
        elif driver and driver["early"]:
            cells["days"] = cell("carry", 0, "0 วัน", f"ตามคนขับ {driver['who']} · {EARLY}")
        elif driver:                                         # a เด็กรถ: his driver's own days stand in for his
            n = sum(1 for d in driver["own"] if first <= d <= last)
            dated = [(d, 1.0, "driver") for d in driver["own"] if first <= d <= last]
            gaps = [d for d in driver["missing"] if first <= d <= last]
            cells["days"] = (cell("miss", n, f"{n} วัน", f"ตามคนขับ {driver['who']}: {n} วัน · คนขับยังไม่ได้ลง {runs(gaps)}") if gaps
                             else cell("carry", n, f"{n} วัน", f"ตามคนขับ {driver['who']}: {n} วัน (ยังไม่ยืนยัน)"))
        else:
            cells["days"] = cell("miss", note="ยังไม่มีสแกนนิ้ว / ใบสรุปวันหยุด")
        if helper_waits:                                     # his own days are not settled yet: the driver's stand in, and the wait is said
            c = cells["days"]
            cells["days"] = {**c, "note": f"{c['note']} · {open_words(att['open'])} (ยังใช้วันของคนขับ)"}
        if until:                                            # still in a route group, but the route ended before this period
            c = cells["days"]
            cells["days"] = {**c, "note": f"ขับรถสายถึง {dmy(until)} · {c['note']}"}          # route_until is the last day he drove
        elif group in NO_COMMISSION_GROUPS and not (rule or {}).get("commission_pct") and ctx["sold"] is not None and p["id"] not in ctx["sold"] \
                and (_d((rule or {}).get("route_until")) or date.max) < first:
            pass                                             # off the route before the period, in a group with no ค่าคอม (SB-PD011): HQ's old sales ask nothing
        elif _f((ref or {}).get("sales")) > 0:               # paid a % of sales that IceBox has nowhere to take from (แก่งคอย)
            cells["sales"] = cell("miss", note=f"ยังไม่มีแหล่งข้อมูล (ใบ HQ {my(ref['month'])} คิดจากยอดขาย {money(ref['sales'])})")
        if bags and not until:
            cells["bags"] = cell("miss", note="ยังไม่มีแหล่งข้อมูล")

    # ---- OT hours, trip money (Kaeng Khoi): asked of whoever HQ paid them last; their figures come from the work table (below)
    if group == "KK-PROD" or (kk and _f(parts.get("ot")) > 0):
        cells["ot"] = cell("miss", note="ยังไม่มีชั่วโมง OT (ใบสรุปสิ้นเดือนแก่งคอย)")
    if (group == "KK-DRV" or (kk and _f(parts.get("commission")) > 0)) and cells["sales"]["state"] == "na":      # a % of sales is asked as ยอดขาย, never both
        trips = ctx["trips"]
        if kk:
            cells["trip"] = cell("miss", note="ยังไม่มีค่าเที่ยว (ใบสรุปสิ้นเดือนแก่งคอย)")
        elif not trips:
            cells["trip"] = cell("miss", note="ยังไม่มีตารางเที่ยวงวดนี้" if trips is not None else "โหลดตารางเที่ยวไม่สำเร็จ")
        else:
            mine = [t for t in trips if (t.get("employee_code") or "").upper() == (p.get("code") or "").upper()]
            total = round(sum(_f(t.get("computed_total") if t.get("computed_total") is not None else t.get("written_total")) for t in mine), 2)
            cells["trip"] = (cell("carry", total, money(total), "ตามตารางเที่ยว (ยังไม่ยืนยัน)") if mine
                             else cell("carry", note="มีตารางเที่ยวงวดนี้ แต่ยังไม่มีของคนนี้"))

    # ---- แก่งคอย: days, OT and ค่าเที่ยว from the branch's work record (owner, 28 Nov 2026) -- and from nothing else (owner, 29 Nov 2026:
    # "take the dates and OT from the summary not the timetable"): someone the table does not give is red, with why
    # since 29 Nov 2026 (owner: "data on the smaller pages are usually the correct one"): a driver's own trip sheet first, the summary
    # compared (kk_row)
    code = (p.get("code") or "").upper()
    # a เด็กรถ rides on the truck and carries his own trip sheet (the same as his driver's): paid from it like a driver (owner, 29 Nov
    # 2026: "those are all เด็กรถ that's why the sheets are the same" -- SB-KK011 / 022 / 027 / 028 / 029 / 033)
    sheet_first = group == "KK-DRV" or (p.get("position") or "").strip() == HELPER
    # since 27 Dec 2026 (owner: "Pay from the time sheets"): anyone else from his checked ผลิต slip, the summary compared (kk_work)
    work = kk_work(ctx.get("work", {}).get(code), (ctx.get("trip") or {}).get(code), slips_of(p, ctx.get("kk_slip")), code,
                   need_sheet=group == "KK-DRV" and cells["trip"]["state"] != "na", driver=sheet_first) if kk else None
    undated = ""                                             # why two rates of the period cannot be split (the ค่าแรง line says it)
    if kk:
        dated = None                                         # the work record gives a count, no dates
        if work and not work["blank"]:
            apply_work(cells, work, first, last, ctx, p)
        if not work or work["blank"] or work["days"] is None:
            why = work_missing(work, ctx.get("work") or {})
            cells["days"] = cell("miss", note=why)
            for key in ("ot", "trip"):
                if cells[key]["state"] == "miss" and not (work and not work["blank"] and work.get(key) is not None):
                    cells[key] = cell("miss", note=why)
        else:
            # วันหยุด (owner, 29 Nov 2026): his dates = his days of the period less the days off, when that is the count his paper
            # writes -- then a rate that changes inside the period is split by date (SB-KK073: 16 x 357 + 12 x 400)
            by_slip = work.get("src") == "slip"              # his slip's rows are his dates: no วันหยุด to type
            kd = slip_days(work, first, last) if by_slip else kk_days(work, first, last, start, end)
            change = len(spans) > 1
            c = cells["days"]
            notes = [c["note"]]
            st = c["state"]
            if by_slip:
                if kd["state"] == "ok":
                    dated = kd["dated"]
                    if change:
                        notes.append("แยกค่าแรงตามวันที่ในใบลงเวลา")
                elif change:
                    undated = f"{slip_days_words(kd)} — แยกค่าแรงตามอัตราไม่ได้"
                    st = "carry" if st == "ok" else st
                    notes.append(undated)
            elif kd["state"] == "ok":
                dated = kd["dated"]
                if change:
                    notes.append(f"วันหยุด {kd['said']}: ทำงาน {num(kd['count'])} วัน ตรงกับกระดาษ — แยกค่าแรงตามวันที่")
            elif kd["state"] == "mismatch" and kd["confirmed"] and not change:
                notes.append(f"เจ้าของยืนยัน {num(work['days'])} วัน (วันหยุดในใบ {kd['said']} เหลือ {num(kd['count'])} วัน)")
            elif kd["state"] == "mismatch":
                st = "carry" if st == "ok" else st
                notes.append(kk_days_words(kd))
                if change:
                    undated = f"{kk_days_words(kd)} — แยกค่าแรงตามอัตราไม่ได้"
            elif change and kd["state"] == "over":
                undated = kk_over_words(kd)
                st = "carry" if st == "ok" else st
                notes.append(undated)
            elif change:
                undated = (f"อัตราเปลี่ยนกลางงวด แต่วันทำงานแก่งคอยเป็นจำนวนวัน ({num(work['days'])} วัน) — ใส่ วันหยุด ใน{kk_paper(work)}"
                           " ที่หน้าตรวจเอกสาร แล้วแยกค่าแรงตามวันที่ได้")
                st = "carry" if st == "ok" else st
                notes.append(undated)
            if notes[1:]:
                cells["days"] = {**c, "state": st, "note": " · ".join(x for x in notes if x)}

    # ---- แก่งคอย, paid from his checked slip: his ตรวจสแกน decisions on the slip's dates come off its days (slip_cut) -- said on the
    # cell and kept as "cut" so the page gives it a line of its own
    if kk and work and work.get("src") == "slip" and not work["blank"] and work["days"] is not None and cells["days"]["state"] != "miss":
        asked = ctx.get("att_reviews", {})
        c = cells["days"]
        if asked is None:                                    # not readable: the slip's days stand, amber -- never a cut guessed
            cells["days"] = {**c, "state": "carry" if c["state"] == "ok" else c["state"], "note": " · ".join(x for x in (c["note"], SLIP_CUT_LOST) if x)}
        else:
            cut = slip_cut(work, asked.get(p["id"]), first, last)
            if cut:
                cells["days"] = {**c, "value": cut["paid"], "text": f"{num(cut['paid'])} วัน", "cut": cut,
                                 "note": " · ".join(x for x in (c["note"], cut["text"]) if x)}
                dated = cut_dated(dated, cut)

    # ---- which of his days were truck-only: the dates the owner typed, else not known. After the work record, which rebuilds the
    # days cell: the reminder / the owner's dates are said on the cell that is paid (review, 29 Nov 2026 -- a แก่งคอย person's
    # "เจ้าของใส่วันออกรถ ... ยังแยกไม่ได้" was lost and the cell turned green with no split). Days from the work record cannot be
    # checked against the dates: no attendance month is passed for them.
    if rate2 and "split" not in cells["days"]:
        seen = att if att and not helper_waits and not work else None
        auto = truck_auto(p, rule, ctx) if seen else None    # สระบุรี's timetable: its เด็กรถ days, detected and switched there
        marks = [d for d in (_d(x) for x in auto["days"]) if d] if auto is not None else truck_marks(rule, ctx["month"])
        cells["days"] = owner_truck_cell(cells["days"], seen, marks, first, last, rate2, auto=auto)
        if "split" in cells["days"] and dated is not None:   # the owner's dates are paid at rate2
            dated = split_dated(dated, owner_truck_map(seen, marks, first, last)[2])

    # ---- the attendance page's decisions for someone whose days come from another source (a route driver's sales days, แก่งคอย's
    # work record, ...): its fines are still his (below); a ไม่จ่าย / ครึ่งวัน there is not taken off those days -- said, amber
    seen_att = att if att is not None else attendance_days(p, ctx)
    if att is None and seen_att and cells["days"]["state"] != "na" and not kk:      # แก่งคอย's days never come from that page
        # a route driver whose days after the route came from the page (above): only his route days are from elsewhere
        skipped = [(label, [x["day"] for x in seen_att["days"] if x["kind"] == k and (att_after is None or x["day"] <= att_after)])
                   for k, label in (("unpaid", "ไม่จ่าย"), ("half", "ครึ่งวัน"))]
        skipped = [(label, ds) for label, ds in skipped if ds]
        if skipped:
            c = cells["days"]
            said = " · ".join(f"{label} {len(ds)} วัน ({runs(ds)})" for label, ds in skipped)
            cells["days"] = {**c, "state": "carry" if c["state"] == "ok" else c["state"],
                             "note": " · ".join(x for x in (c["note"], f"หน้าเวลาทำงานตัดสิน {said} — วันทำงานของคนนี้ไม่ได้มาจากหน้านั้น ยังไม่ได้หัก ต้องตรวจ") if x)}

    # ---- ไม่ได้ทำงานเลยงวดนี้ (schema_v147, owner 29 Dec 2026, SB-FR003: "if someone didnt work a single day all month just have a button
    # for me to click saying they didnt work"): offered only when no source has one day of work of his own and the period is over; pressed,
    # what his work would give is 0. A day of work seen anywhere wins over the press -- the days stand, amber, and the note says so.
    pressed = no_work_on(rule, ctx["month"])
    idle = (not own and first <= last and not scans and not any(x["worth"] > 0 for x in (seen_att or {}).get("days") or [])
            and not (seen_att or {}).get("open") and not (work and not work["blank"]) and not (rc and (rc["own"] or rc["early"])))
    if idle and pressed:
        said = NO_WORK + f" (เจ้าของกด {dmy(pressed)})"
        cells["days"] = cell("ok", 0, "0 วัน", said)
        for key in ("sales", "bags", "fuel", "ot", "trip"):
            if cells[key]["state"] != "na":
                cells[key] = cell("ok", 0, "0", said)
        dated, undated = [], ""
    elif pressed and not own:
        c = cells["days"]
        cells["days"] = {**c, "state": "carry" if c["state"] == "ok" else c["state"],
                         "note": " · ".join(x for x in (c["note"], f"เจ้าของกด {NO_WORK} ไว้ แต่มีวันทำงาน — ตรวจ แล้วกด ยกเลิก") if x)}
    base["no_work"] = {"can": bool(rule) and idle and not pressed and cells["days"]["state"] != "ok" and ctx["upto"] >= end,
                       "on": pressed.isoformat() if pressed else None}

    # ---- deductions: HQ's own sheet of the month when there is one, else the latest sheet before it as the stand-in
    fines = ctx["fines"].get(p["id"], [])
    # a ค่าแรงเต็ม + หักเงิน day on the attendance page: the day is paid in full, the amount is a fine (owner, 28 Nov 2026) -- for everyone
    # the page has, whatever his days come from. The fine on its ใบเตือน (the letter's offence date) is the same fine, counted once.
    att_fines, att_same = letter_of((seen_att or {}).get("fines", []), fines)
    # เบิกล่วงหน้า from the month's own lists (never for a month HQ already worked out): the cell, or why the lists cannot settle him
    # ... unless a เบิกกลางเดือน sheet of his branch that counts has him (owner, 7 / 8 Dec 2026): then that sheet, the drop box only cross-checks
    from app import payroll_money as pm                      # (late: payroll_money reads this module)
    my_form = pm.form_of(group, p.get("code"), p.get("position") or "", p.get("branch") or "")
    on_sheet, off_sheet = (None, "") if own else sheet_cell(p, ctx, prev, my_form)
    adv_form = (sheet_of(p, ctx, my_form) or (None,))[0] if on_sheet else None
    drawn, doubt = (on_sheet, "") if on_sheet else (None, "") if own else advance_cell(p, ctx, prev)
    if own:
        said = f"ตามใบ HQ {my(own['month'])} (HQ คิดงวดนี้แล้ว)"
        for key in ("savings", "advance", "common", "other", "sso"):
            if _f(deds.get(key)) > 0:
                cells[key] = cell("ok", _f(deds[key]), money(deds[key]), said)
        if not fines and not att_fines and not att_same and _f(deds.get("shortage")) > 0:
            cells["penalty"] = cell("ok", _f(deds["shortage"]), money(deds["shortage"]), "เงินขาด " + said)
    elif ctx["prev_failed"]:
        cells["advance"] = cells["savings"] = cells["sso"] = cell("miss", note="โหลดใบสรุปเงินเดือน HQ ไม่สำเร็จ")
    elif prev is None:
        cells["advance"] = cells["savings"] = cells["sso"] = cell("miss", note=(
            f"ไม่มีชื่อในใบ HQ {my(ctx['sheet'])} — ยังไม่รู้ว่าต้องหักหรือไม่" if ctx["sheet"] else f"ไม่มีใบ HQ ของ {LOOK_BACK} เดือนล่าสุดให้ใช้เป็นค่าแทน"))
        if ctx["sheet"]:                                     # สะสม follows HQ's latest sheet: not on it = nothing to take (a new hire), said in amber
            cells["savings"] = cell("carry", 0, "0", f"ไม่มีชื่อในใบ HQ {my(ctx['sheet'])}: ไม่หักสะสม — ถ้าจะเริ่มหัก ตั้งยอดได้ที่ {RULE_FORM} (หักสะสม)")
    else:
        latest = prev["month"] == ctx["sheet"]
        said = f"ตามใบ HQ {my(prev['month'])}" + ("" if latest else f" (ไม่มีชื่อในใบ {my(ctx['sheet'])})")
        listed = bool((ctx["advance_in"] or {}).get(p.get("branch")))                 # the branch's mid-month list is booked (as pages, not per person)
        wait = doubt or ("มีใบเบิกแล้ว แต่ระบบยังอ่านรายคนไม่ได้ · " if listed else "") + WAIT_ADVANCE
        if _f(deds.get("advance")) > 0:
            cells["advance"] = cell("carry", _f(deds["advance"]), money(deds["advance"]), f"{said} · {wait}")
        elif doubt or not listed:                            # who draws changes every month: "none last month" is not "none this month"
            cells["advance"] = cell("carry", 0, "0", f"ใบ HQ {my(prev['month'])} ไม่ได้เบิก · {wait}")
        if _f(deds.get("savings")) > 0:                      # owner, 27 Nov 2026: สะสม follows HQ's latest sheet -- confirmed, no stand-in
            cells["savings"] = (cell("ok", _f(deds["savings"]), money(deds["savings"]), f"{said} (เจ้าของยืนยัน)") if latest
                                else cell("carry", _f(deds["savings"]), money(deds["savings"]), said))
        if _f(deds.get("sso")) > 0:
            cells["sso"] = cell("carry", _f(deds["sso"]), money(deds["sso"]), f"{said} · {WAIT_SSO}")
        if _f(deds.get("common")) > 0:
            cells["common"] = cell("miss", note=f"ใบ HQ {my(prev['month'])} หัก {money(deds['common'])} บาท · เปลี่ยนทุกเดือน ต้องใส่ใหม่")
    mine = None if own else savings_rule_cell(rule, ctx.get("save_bf", {}).get(p["id"]), ctx)      # the owner's own สะสม wins over HQ's sheet
    if mine:
        cells["savings"] = mine
    # a new person (owner, 31 Dec 2026): on no HQ sheet, nothing set, nothing saved yet -- the rule form then puts the usual amount
    # and stop in his boxes (savings_usual), his to change or save. A notice for the form: no figure reads it.
    base["savings_new"] = bool(not own and prev is None and not ctx["prev_failed"] and (rule or {}).get("savings_amount") is None
                               and not _f((ctx.get("save_bf", {}).get(p["id"]) or {}).get("value")))
    listed_sso = (rule or {}).get("sso")
    if not own and listed_sso is not None:                   # owner, 27 Nov 2026: the สปส.1-10 list says each person's ปกส. -- it replaces the stand-in
        v = _f(listed_sso)
        cells["sso"] = cell("ok", v, money(v) if v else "0", f"ตาม {rule.get('sso_source') or 'รายชื่อประกันสังคม'}" + ("" if v else " · ไม่หัก"))
    elif not own and ctx.get("sso_list") and cells["sso"]["state"] == "carry":
        cells["sso"] = {**cells["sso"], "note": f"ไม่มีชื่อใน {ctx['sso_list']} · {cells['sso']['note']}"}
    if drawn:                                                # the month's own list says it: on it (the amount), or on none of a complete one (0)
        cells["advance"] = drawn
    elif doubt and not own and (ctx["prev_failed"] or prev is None):
        cells["advance"] = {**cells["advance"], "note": f"{cells['advance']['note']} · {doubt}"}
    if off_sheet and cells["advance"]["state"] != "na":
        cells["advance"] = {**cells["advance"], "note": " · ".join(x for x in (cells["advance"]["note"], off_sheet) if x)}
    card = _f(((prev or own or {}).get("deductions") or {}).get("card"))
    cells["loan"] = loan_cell(ctx["loans"].get(p["id"], []), card)                    # ทำบัตร of the last sheet IS this loan: never both
    # ส่วนกลาง, ความผิด and อุปกรณ์ / อื่นๆ from the deduction columns of the month's own lists (owner, 28 Nov 2026; never for a month
    # HQ already worked out -- HQ's own figures stand, above)
    dv = None if own else deduct_view(p, ctx)
    if dv:
        for key, label in (("common", "ส่วนกลาง"), ("other", "อุปกรณ์ / อื่นๆ")):
            before = _f(deds.get(key)) if key == "common" and prev else 0.0
            got = deduct_cell(key, label, dv, before, (prev or {}).get("month"))
            if got is not None:
                cells[key] = got
    pen = penalty_cell(fines, att_fines, dv, att_same)
    if pen is not None:
        cells["penalty"] = pen
    status = status_of(p, start, end, rate)
    if status["key"] == "resigned" and not own and cells["savings"]["state"] != "na":
        # the month he leaves takes no สะสม: HQ's own sheets, every leaver who had สะสม the month before (SB-FR081 09/2026, FR095, FR111,
        # KK065, KK066 10/2026, PD046 08/2026 -- 6 of 6)
        cells["savings"] = cell("ok", 0, "0", LEAVER_SAVINGS)
    if status["key"] == "resigned" and owed and owed["balance"] > 0 and not owed["refunded"]:
        cells["refund"] = refund_cell(owed, short=True, decision=decided, later=refund_later(rule, ctx["month"]))
    # งดเบี้ยขยัน (schema_v99, owner 29 Nov 2026: HQ withheld SB-PD028 and SB-PD049 in 10/2026 although they worked every day): the
    # owner's tick for this pay month, on a driver who gets เบี้ยขยัน
    off = bonus_off(rule, ctx["month"])
    if off is not None and group in DRIVER_GROUPS and (rule or {}).get("bonus"):
        cells["nobonus"] = cell("ok", text="งด", note="งดเบี้ยขยันงวดนี้ (เจ้าของ)" + (f": {off}" if off else ""))
    go = person_go(p, rule, ctx, route=route, att_used=p["id"] in ctx["att_used"], work=work, fines=fines,
                   att_fined=bool(att_fines or att_same), dv=dv, hq=bool(own or prev), adv_form=adv_form)
    return _finish({**base, "status": status, "rate": cells["rate"]["value"], "rate2": rate2, "go": go,
                    "formula": person_formula(group, rule, spans, (end - start).days + 1, ot=cells["ot"]["state"] != "na"),
                    # for the money (app/payroll_money.py); build() takes them off the answer
                    "_dated": dated, "_spans": spans, "_undated": undated, "_loan_items": ctx["loans"].get(p["id"], []), "_prev_card": card,
                    "_first": first, "_last": last, "_adv_sheet": adv_form,
                    "_hq": (own, prev) if own else None, "_bonus_off": off,
                    # แก่งคอย: เบี้ยขยัน as the work table writes it; the % HQ's last sheet paid on sales, for someone whose rule has none
                    "_work_bonus": kk_bonus(work, _amount(cells["days"].get("value")) if cells["days"]["state"] != "miss" else None,
                                            (end - start).days + 1) if kk else None,
                    "_hq_pct": _amount((ref or {}).get("pct")) if kk else None}, cells)


def bonus_off(rule: Optional[dict], month: str) -> Optional[str]:
    """The owner's งดเบี้ยขยัน for this pay month (employee_pay_rules.bonus_off {"YYYY-MM": "why"}): his reason ("" when none was written),
    or None when not withheld."""
    raw = (rule or {}).get("bonus_off")
    if not isinstance(raw, dict) or month not in raw:
        return None
    return _norm(raw[month]) if isinstance(raw[month], str) else ""


NO_WORK = "ไม่ได้ทำงานเลยงวดนี้"


def no_work_on(rule: Optional[dict], month: str) -> Optional[date]:
    """The day the owner pressed ไม่ได้ทำงานเลยงวดนี้ for this pay month (employee_pay_rules.no_work {"YYYY-MM": "YYYY-MM-DD"}), or None."""
    raw = (rule or {}).get("no_work")
    return _d(raw.get(month)) if isinstance(raw, dict) else None


HOLD_PAY = "ระงับการจ่าย"


def hold_on(rule: Optional[dict], month: str) -> Optional[dict]:
    """The owner's ระงับการจ่าย for this pay month (employee_pay_rules.pay_hold {"YYYY-MM": {"on", "why"}}, schema_v150, owner 29 Dec 2026,
    SB-PD049: "cant pay him at all he wrecked the truck"): {on, why}, or None. His month is worked out in full and stays on the page;
    he is in no total, no slip and no transfer, and the export records his line as held."""
    raw = (rule or {}).get("pay_hold")
    x = raw.get(month) if isinstance(raw, dict) else None
    return {"on": x.get("on"), "why": _norm(x.get("why"))} if isinstance(x, dict) else None


# --------------------------------------------------------------------------------------------- where each value is fixed (pure)
# owner, 29 Nov 2026: "when I want to edit เงินกู้ I have to find the page, find the person, find the field". Each cell of the unfolded
# person names the place its value comes from, already on that person: person["go"] = {cell key: [ref]}, a ref being one of
#   {to: "rules"}                                  the pay rule itself, edited on the pay page (PATCH /api/payroll/rules/<id>)
#   {to: "employee", emp, part: rates|pay}         the employee page: the daily rate / HQ's monthly sheets (สะสม, the stand-ins)
#   {to: "driver-days", emp, say?}                 ยอดขายรายวัน of that driver, this month (a เด็กรถ: his driver's)
#   {to: "attendance", emp}                        เวลาทำงาน of this month, his card open
#   {to: "check", file, n, say}                    the drop-box file's check page, on the page the line was read from
#   {to: "loan", id} / {to: "loans", emp}          one loan / every loan of his
#   {to: "document", id, say} / {to: "documents", emp}   one ใบเตือน / every paper of his
#   {to: "cash-fuel"} / {to: "accounts-in", say?}  the month's cash fuel / the drop box
#   {to: "advances", form}                         หน้าเบิกกลางเดือน of this month, on that form's sheet (drv | fac | kk)
# static/payroll.js pwGoHref turns a ref into the page's hash.
RULE_FIELDS = ("pay_group", "commission_pct", "bag_rate", "bonus", "rate2", "rides_with", "sso", "sso_source",
               "savings_amount", "savings_cap", "savings_refund", "savings_refund_month", "savings_refund_on", "truck_days", "bonus_off",
               "savings_refund_note", "no_work", "pay_hold")
GO_MAX = 4                                        # links of one kind a cell shows at most


def check_refs(rows: list[dict], say: str) -> list[dict]:
    """The drop-box pages some lines / rows were read from: one ref per (file, page), in their order."""
    out, seen = [], set()
    for r in rows:
        fid, n = (r or {}).get("file_id"), (r or {}).get("page")
        if not fid or n is None or (fid, n) in seen:
            continue
        seen.add((fid, n))
        out.append({"to": "check", "file": fid, "n": n, "say": say})
    return out[:GO_MAX]


def person_go(p: dict, rule: Optional[dict], ctx: dict, *, route: bool, att_used: bool, work: Optional[dict], fines: list[dict],
              att_fined: bool, dv: Optional[dict], hq: bool, adv_form: Optional[str] = None) -> dict:
    """{cell key: [ref]}: where each value of this person is fixed (see above). Only places that exist; none twice."""
    pid, rule = p["id"], rule or {}
    go: dict = {}

    def add(key: str, *refs) -> None:
        for r in refs:
            if r and r not in go.setdefault(key, []):
                go[key].append(r)

    rules = {"to": "rules"}
    pay = {"to": "employee", "emp": pid, "part": "pay"}
    drop = {"to": "accounts-in"}
    # แก่งคอย: his days, OT and ค่าเที่ยว are fixed on the work table -- his own row, or (not on it) the table's pages to find him on
    # (review, 29 Nov 2026: a person missing from it had no link at all)
    kk = p.get("branch") in WORK_BRANCHES
    table = (work.get("refs") or check_refs([work], "บันทึกการทำงาน")) if work else check_refs(list((ctx.get("work") or {}).values()), "บันทึกการทำงาน") if kk else []
    add("group", rules)
    add("sso", rules, pay if hq and rule.get("sso") is None else None)
    add("rate", {"to": "employee", "emp": pid, "part": "rates"}, rules if rule.get("rate2") else None)
    if route:
        for key in ("days", "sales", "bags"):
            add(key, {"to": "driver-days", "emp": pid})
        if att_used:                                         # his days after the route ended: the attendance page
            add("days", {"to": "attendance", "emp": pid})
        if kk:
            add("days", *table)
    else:
        add("days", *table)
        if att_used or (ctx["scans"].get(pid) and not kk):
            add("days", {"to": "attendance", "emp": pid})
        if rule.get("rides_with"):
            add("days", {"to": "driver-days", "emp": rule["rides_with"], "say": "ของคนขับ"}, rules)
    if rule.get("rate2"):                                    # his truck days: the rule form, or the timetable's switches
        add("days", rules, {"to": "attendance", "emp": pid} if p.get("branch") == ATT_BRANCH and not route else None)
    add("fuel", {"to": "cash-fuel"}, {"to": "accounts-in", "say": "บัตรน้ำมัน"})
    for key in ("ot", "trip"):
        add(key, *(table or [drop]))
    lines = ctx["advance"]["by_person"].get(pid) or []
    if adv_form:                                             # his เบิกล่วงหน้า came from a sheet that counts: fixed there
        add("advance", {"to": "advances", "form": adv_form})
    add("advance", *(check_refs(lines, "ใบเบิกกลางเดือน") or [drop, pay if hq else None]))
    rows = (dv or {}).get("rows") or []
    for key in ("common", "other"):
        add(key, *(check_refs([r for r in rows if r.get(key)], "ใบเบิก") or check_refs(rows, "ใบเบิก") or [drop]), pay if hq and key == "common" else None)
    add("penalty", *[{"to": "document", "id": f["id"], "say": f"ใบเตือน {dmy(f['day'])}"} for f in fines if f.get("id")][:GO_MAX],
        {"to": "attendance", "emp": pid} if att_fined else None, *check_refs([r for r in rows if r.get("fault")], "ใบเบิก"),
        {"to": "documents", "emp": pid})
    ids = list(dict.fromkeys(i["loan"]["id"] for i in ctx["loans"].get(pid, []) if (i.get("loan") or {}).get("id")))
    add("loan", *([{"to": "loan", "id": ids[0]}] if len(ids) == 1 else []), {"to": "loans", "emp": pid})
    add("savings", rules, pay)                               # หักสะสม is set on the rule form (owner, 29 Nov 2026); HQ's sheet as before
    if rule.get("bonus"):                                    # งดเบี้ยขยัน is ticked on the rule form too (schema_v99)
        add("nobonus", rules)
    add("refund", pay)
    return go


LATIN_RE = re.compile(r"[A-Za-z]{3,}")
NOT_NAMES = {"MR", "MRS", "MISS", "MS"}


def _consonants(name) -> str:
    """The Thai consonants of a name, the titles off (also written twice: "นายนายวิน") and what is in brackets kept apart."""
    text = re.sub(r"\(.*?\)|\s", "", _norm(name))
    while NAME_TITLE_RE.match(text):
        text = NAME_TITLE_RE.sub("", text, count=1)
    return "".join(ch for ch in text if "ก" <= ch <= "ฮ")


def same_person(paper, full_name, nickname="") -> bool:
    """Is the name on the paper this employee's? Loose on purpose -- clerks spell every name their own way (เตี้ยวิน / เตี้ย(วิน),
    แทะมินจอ / แทะบินจอ): a shared English name (KYAW, MIN ...), or the same first consonant with most of the rest. It only has to catch
    a misread staff code, i.e. somebody else entirely. A paper with no Thai and no English name says nothing."""
    words = {w.upper() for w in LATIN_RE.findall(_norm(paper))} - NOT_NAMES
    mine = {w.upper() for x in (full_name, nickname) for w in LATIN_RE.findall(_norm(x))} - NOT_NAMES
    if words & mine:
        return True
    a = _consonants(paper)
    if not a:
        return not words or not mine
    for b in (_consonants(full_name) + _consonants(re.sub(r"[()]", "", _norm(full_name))), _consonants(nickname)):
        if b and a[0] == b[0] and (a[:2] in b or sum(min(a.count(c), b.count(c)) for c in set(a)) >= 0.6 * len(a)):
            return True
    return False


def work_files(work: dict) -> str:
    """ "เอกสาร 340 หน้า 7, 8": the work tables of the month the rows came from (their file and pages)."""
    by: dict = {}
    for w in work.values():
        if w.get("page") is not None:
            by.setdefault(w.get("short") or "", set()).add(w["page"])
    return " · ".join(f"{f} หน้า {', '.join(num(n) for n in sorted(ns, key=_f))}".strip() for f, ns in sorted(by.items()))


def work_missing(w: Optional[dict], work: dict) -> str:
    """Why a แก่งคอย person's days are not known: his days come from the work table only (owner, 29 Nov 2026), never from his scans."""
    paper = "ใบลงเวลา" if w and w.get("src") in ("trip", "slip") else "บันทึกการทำงาน"
    if w and not w.get("blank"):
        return f"ช่องวันทำงานว่างใน{paper} ({w['short']} หน้า {w['page']}) — ดูกระดาษ"
    if w:
        return f"มีชื่อใน{paper} ({w['short']} หน้า {w['page']}) แต่ไม่ได้เขียนวันทำงาน / OT / ค่าเที่ยว — ดูกระดาษ"
    if work:
        return f"ไม่มีใบลงเวลา และไม่มีชื่อในบันทึกการทำงาน ({work_files(work)}) — วันทำงาน / OT / ค่าเที่ยว แก่งคอยมาจากใบลงเวลา"
    return "ยังไม่มีใบลงเวลา / บันทึกการทำงานแก่งคอยของงวดนี้ (เอกสารสิ้นเดือน ในกล่องรับไฟล์) — วันทำงาน / OT / ค่าเที่ยว มาจากใบลงเวลา"


BONUS_WORD = "เบี้ยขยัน"
BONUS_NO = ("ไม่ได้", "ไม่มี", "งด")


def work_bonus(w: Optional[dict]) -> Optional[dict]:
    """เบี้ยขยัน as the work table writes it in the person's note column (SB-KK001 11/2026 "เบี้ยขยัน"; a trip sheet's "เบี้ยขยัน ไม่ได้"):
    {"give": True | False | None, "say", "state"} -- None = the table says nothing (HQ's 10/2026 sheet: KK006 25 of 30 days got it,
    KK001 29 of 30 did not, so the days alone do not decide it for แก่งคอย). state = carry when the row was read unsure."""
    if not w:
        return None
    note = _norm(w.get("note"))
    give = None
    if BONUS_WORD in note:
        give = not any(x in note for x in BONUS_NO)
    state = "carry" if w.get("unsure") or w.get("clash") else "ok"
    return {"give": give, "say": note, "state": state, "where": f"{w.get('short')} หน้า {w.get('page')}"}


WORK_OVER_OK = 2                                   # days over the period a work table may write and stay final (HQ paid 1 over)


# --------------------------------------------------------------------------------------------- วันหยุด: แก่งคอย's dated days (pure)
def day_order(n: int) -> int:
    """Where a day number stands in a pay period (26th - 25th): 26..31 first, then 1..25."""
    return n - 26 if n >= 26 else n + 6


def off_list(v) -> Optional[list[int]]:
    """A วันหยุด as stored -- the reader's list, or the owner's checked fix (app/inbox_ai.clean_work_edits) -- as day numbers 1-31, each
    once, in the period's order (26..31, then 1..25). None = not known: missing, "" (a fix that blanked it) or not a list; [] = no
    day off."""
    if not isinstance(v, (list, tuple)):
        return None
    out = set()
    for x in v:
        if isinstance(x, bool):
            continue
        try:
            f = float(str(x).strip())
        except ValueError:
            continue
        if f == int(f) and 1 <= f <= 31:
            out.add(int(f))
    return sorted(out, key=day_order)


def period_day(n: int, start: date, end: date) -> Optional[date]:
    """The date a day number is inside a pay period (26/10 - 25/11: 26 -> 26/10, 11 -> 11/11); None when the period has no such day
    (29 / 30 / 31 in the 26/02 - 25/03 period of a year whose February is shorter)."""
    for y, m in ((start.year, start.month), (end.year, end.month)):
        try:
            d = date(y, m, int(n))
        except ValueError:
            continue
        if start <= d <= end:
            return d
    return None


# Printed on every ใบลงเวลา, also when the period's first month is shorter: that row is blank then and is read as หยุด. The period has no such
# day, so it is no day off and no doubt (29 Dec 2026: 26/11 - 25/12 has no 31, and "วันหยุด 31" made 11 แก่งคอย people amber).
BLANK_ROWS = (29, 30, 31)


def period_off(off: list[int], start: date, end: date) -> list[int]:
    """Day numbers off less the form's blank rows: a 29 / 30 / 31 the period start..end does not have (BLANK_ROWS). Any other day the
    period has not stays, to be asked about. A 31 the period has (26/12 - 25/01) stays."""
    return [n for n in off if n not in BLANK_ROWS or period_day(n, start, end)]


def off_words(off: list[int]) -> str:
    return ", ".join(str(n) for n in off) if off else "ไม่มี"


def days_asked(days, off: Optional[list[int]]) -> str:
    """ "30|29, 5, 6, 13, 20": the days and the days off one ถูกแล้ว confirmed together (a work row's days_ok, sent by the check page with the
    press while it shows that the two do not agree). Either figure edited later is another text, so the question comes back. Pure."""
    return f"{num(days).replace(',', '')}|{', '.join(str(n) for n in off) if off else '0'}" if days is not None and off is not None else ""


def kk_days(w: Optional[dict], first: date, last: date, start: date, end: date) -> dict:
    """A แก่งคอย person's worked DATES from his วันหยุด (owner, 29 Nov 2026): every day of his span in the period (first..last) less
    the day numbers off -- only when that count is the days his paper writes. -> {"state": "none" (no วันหยุด known) | "ok" (dated:
    [(date, 1.0, "kk")]) | "mismatch" (another count, or a day the period has not) | "over" (more days written than his span has and no
    day off: a day off worked, HQ pays the count -- no dates to give) | "nodays", "dated", "count", "days", "off", "said", "bad"}.
    SB-KK073 11/2026: off 11, 12, 13 -> 28 dates = the sheet's 28 days. A 29 / 30 / 31 the period has not is left out (BLANK_ROWS).
    confirmed: ถูกแล้ว was pressed on this very difference (days_asked), so the days written stand (owner, 29 Dec 2026)."""
    off = (w or {}).get("off")
    if off is not None:
        off = period_off(off, start, end)
    paper = (w or {}).get("days")
    asked = days_asked(paper, off)
    base = {"dated": None, "confirmed": bool(asked) and any((x or {}).get("days_ok") == asked for x in (w, (w or {}).get("table"))), "count": None, "days": paper, "off": off, "said": off_words(off or []), "bad": [], "typed": bool((w or {}).get("off_typed"))}
    if off is None:
        return {**base, "state": "none"}
    if paper is None:
        return {**base, "state": "nodays"}
    bad = [n for n in off if period_day(n, start, end) is None]
    gone = {d for n in off if (d := period_day(n, start, end))}
    span = [first + timedelta(days=i) for i in range((last - first).days + 1)] if first <= last else []
    worked = [d for d in span if d not in gone]
    base = {**base, "count": len(worked), "bad": bad}
    if not bad and abs(len(worked) - paper) < 0.005:
        return {**base, "state": "ok", "dated": [(d, 1.0, "kk") for d in worked]}
    if not bad and not off and paper > len(span):
        return {**base, "state": "over"}
    return {**base, "state": "mismatch"}


def kk_days_words(kd: dict) -> str:
    """Why his วันหยุด does not give his dates, for the days cell (amber): both counts, or the day the period has not."""
    if kd["bad"]:
        return f"วันหยุด {', '.join(str(n) for n in kd['bad'])} ไม่อยู่ในงวดนี้ — แก้วันหยุด"
    # where the days off came from (review, 29 Nov 2026): typed by the owner, or read off the trip sheet's grid
    said = "วันหยุดที่ใส่" if kd.get("typed") else "วันหยุดที่อ่านจากใบลงเวลา"
    return (f"{said} ({kd['said']}) เหลือวันทำงาน {num(kd['count'])} วัน แต่กระดาษเขียน {num(kd['days'])} วัน"
            " — ตรวจวันหยุด / วันทำงานกับกระดาษ")


def kk_over_words(kd: dict) -> str:
    """kk_days "over" while the rate changes (review, 29 Nov 2026 -- "0" typed and the paper writes 32 days in a 31-day period): no
    day off and more days than his span has, so no date is left to give the extra day(s) a rate -- typing วันหยุด cannot settle it."""
    return (f"กระดาษเขียน {num(kd['days'])} วัน มากกว่าวันในงวดของเขา ({num(kd['count'])} วัน) และไม่มีวันหยุด — วันหยุดที่มาทำงาน"
            " ไม่มีวันที่ จึงแยกค่าแรงตามอัตราไม่ได้: ตรวจจำนวนวันกับกระดาษ หรือถาม HQ ว่าวันที่เกินคิดอัตราไหน")


def kk_paper(w: dict) -> str:
    """Where a แก่งคอย person's วันหยุด is typed: the trip sheet he is paid from, else his summary row -- "ใบลงเวลา (เอกสาร 340 หน้า 18)"."""
    return f"{'ใบลงเวลา' if w.get('src') == 'trip' else 'บันทึกการทำงาน'} ({_where(w)})"


def paper_doubts(w: dict, p: Optional[dict] = None) -> list[tuple]:
    """Why a แก่งคอย person's figures from his paper wait to be looked at: [(text, press)], press = ถูกแล้ว (or a fix) on his row of the
    check page settles it. The one test of the pay page's cells (apply_work) and of the check page's page dots and ต้องตรวจก่อนสรุปเงินเดือน
    (paper_waits; owner, 29 Dec 2026: "if I havent pressed ถูกแล้ว since its required for the salary to work then warn me"). Pure."""
    # the name on the paper is not his registered one: a doubt -- until the owner has checked or fixed his row on either paper (owner,
    # 29 Nov 2026: "already fixed but it doesnt update again" -- SB-KK022 "วิน เตีย" = เตี้ย(วิน), SB-KK029 "นส่ายเมี่ยววิน" = หล่ายเมียววิน)
    looked = any(bool((x or {}).get("edited")) for x in (w, w.get("sheet"), w.get("table")))
    other = bool(p and w.get("name") and not w.get("by_name") and not looked
                 and not same_person(w["name"], p.get("full_name"), p.get("nickname")))
    # the summary, a copy made by hand, gives the very same figures: a badly read name or a pale digit is no question any more
    agree = papers_agree(w.get("sheet"), w.get("table"))
    sheet = w.get("sheet") or w                               # a sheet's own marks, said through "extra" (kk_row)
    return [x for x in (("อ่านไม่ชัด ดูกระดาษ" if w["unsure"] and not agree else "", True), (f"ไม่ตรง: {w['clash']}" if w["clash"] else "", False),
                        (f"ชื่อในกระดาษ: {w.get('name')} ไม่ตรงกับชื่อในระบบ {p.get('full_name')} — กด ถูกแล้ว ในหน้าตรวจเอกสาร ถ้าเป็นคนเดียวกัน"
                         if other and not agree else "", True),
                        *((t, press) for t, amber in w.get("extra") or [] if amber
                          for press in [t == sheet.get("twin") or t == DERIVED_WORDS] if not (press and agree))) if x[0]]


def paper_waits(w: Optional[dict], p: dict, rule: Optional[dict], first: date, last: date, start: date, end: date, change: bool) -> Optional[dict]:
    """What a แก่งคอย person's scanned paper still holds his pay for, settled on its page of the check page: ถูกแล้ว not pressed
    (paper_doubts), a วันหยุด that does not give the days written (change: said on the "undated" line instead), a เบี้ยขยัน tick read
    unsure. The summary writing something else is never one of them: it is the copy. -> {"why": [text], "press": ถูกแล้ว settles all of it, "at": {"file", "n"}: the page} or
    None. Someone paid from his checked ผลิต slip: the slip against his summary row and against itself, at = that row's page (None: he
    has none). Pure."""
    if not w or w.get("blank") or w.get("days") is None:
        return None
    at = w
    why = paper_doubts(w, p)
    if w.get("src") == "slip":
        at = w.get("table") or {}
        why += [(t, False) for ts in (w.get("only") or {}).values() for t in ts]
    kd = kk_days(w, first, last, start, end)
    if kd["state"] == "mismatch" and not kd["confirmed"] and not change and w.get("src") != "slip":
        why.append((kk_days_words(kd), True))
    if (rule or {}).get("bonus") and (rule or {}).get("pay_group") == "KK-DRV" and not why:
        b = kk_bonus(w, w["days"], (end - start).days + 1)
        if b["state"] == "carry":
            why.append((b["why"], not b["by_days"]))          # a tick read unsure: ถูกแล้ว settles it
    if not why:
        return None
    return {"why": [t for t, _ in why], "press": all(x for _, x in why), "at": {"file": at.get("file_id"), "n": at.get("page")} if at.get("page") else None}


def slip_beside(code: str, slips: Optional[dict]) -> Optional[dict]:
    """What the ใบลงเวลา ผลิต page has for someone on the summary, shown under his row of the check page (owner, 29 Dec 2026: "have you
    checked the prod ppl against the table cards if yes then why doesnt it show here"): {"state": "checked" (page, days, ot: the figures
    paid; only: the slip's box against its own rows) | "pending" (not checked yet) | "none" | "failed"}; None: the month has no แก่งคอย
    slips. The page compares as kk_slip_row does (days as they are, a blank OT = 0). Pure."""
    slips = slips or {}
    mine = (slips.get("by_code") or {}).get(code)
    if mine is not None:
        return {"state": "checked", "page": mine.get("page"), "days": mine.get("days"), "ot": mine.get("ot") or 0,
                "only": [t for ts in kk_slip_row(None, mine)["only"].values() for t in ts]}
    state = "failed" if slips.get("failed") else "pending" if code in (slips.get("pending") or ()) else "none" if slips.get("sheet") else ""
    return {"state": state} if state else None


def apply_work(cells: dict, w: dict, first: date, last: date, ctx: dict, p: Optional[dict] = None) -> None:
    """The work record's days, OT and ค่าเที่ยว into a แก่งคอย person's cells. ok when read with confidence and it checks out; carry
    (to be looked at) when the reader was unsure, two files or two rows disagree, the name on the paper is not his, the trip table
    could not be compared or says another amount, or a driver's ค่าเที่ยว cell is blank; miss when the days cannot be right (below 0,
    more than twice the period). A day or two more than the period has is how HQ pays แก่งคอย (a day off worked: 31 days in the 30-day
    10/2026 to SB-KK043, KK051, KK052, KK054; 32 in the 31-day 09/2026 to KK028, KK065): said, not a doubt; more than WORK_OVER_OK over
    is carry (review, 29 Nov 2026). A row of kk_row (a driver's trip sheet first, owner 29 Nov 2026) says where it is from (said), the
    fields the summary writes otherwise (cross: that cell amber with both figures) and its other notes (extra: (text, amber))."""
    said = w.get("said") or f"ตามบันทึกการทำงาน ({w['short']} หน้า {w['page']})"
    doubt = [t for t, _press in paper_doubts(w, p)]
    said = " · ".join([said, *(t for t, amber in w.get("extra") or [] if not amber)])
    cross = w.get("cross") or {}

    def mark(field: str, st: str, notes: list) -> tuple:
        """A field the summary writes differently: both figures said, the card's paid, nothing held (the summary is its copy)."""
        own = (w.get("only") or {}).get(field) or []         # this cell's own doubt (a slip's box against its rows)
        if own:
            st, notes = "carry", [*notes, *own]
        return (st, [*notes, f"บันทึกการทำงานคัดลอกไม่ตรง: {cross[field]} — จ่ายตามใบลงเวลา"]) if field in cross else (st, notes)
    state = "carry" if doubt else "ok"
    can = (last - first).days + 1
    if w["days"] is not None:
        days = w["days"]
        bad = days > 2 * can or days < 0
        over = not bad and days > can
        far = over and days > can + WORK_OVER_OK          # more than HQ was seen to pay: a misread "26" -> "62" must not go out green
        extra = ([f"เกิน {can} วันของงวด"] if bad else [f"มากกว่า {can} วันของงวด {num(days - can)} วัน — ตรวจกระดาษ"] if far
                 else [f"มากกว่า {can} วันของงวด (ทำงานวันหยุด — HQ จ่ายตามจำนวนวันที่เขียน)"] if over else [])
        st, notes = mark("days", state, [said, *extra, *([w["note"]] if w["note"] and w["note"] not in ("-", "–") else []), *doubt])
        cells["days"] = cell("miss" if bad else "carry" if far else st, days, f"{num(days)} วัน", " · ".join(notes))      # the rate2 reminder is added after (build_person)
    if w["ot"] is not None and w["ot"] > 0:
        st, notes = mark("ot", state, [said, *doubt])
        cells["ot"] = cell(st, w["ot"], f"{num(w['ot'])} ชม.", " · ".join(notes))
    elif cells["ot"]["state"] != "na" and w["days"] is not None:      # an OT person with his days filled and the OT cell blank: none
        st, notes = mark("ot", state, [said, "ไม่มี OT ในใบลงเวลา" if w.get("src") == "slip" else "ช่อง OT ว่าง", *doubt])
        cells["ot"] = cell(st, 0, "0 ชม.", " · ".join(notes))
    if (w["trip"] is None or w["trip"] <= 0) and cells["trip"]["state"] != "na" and w["days"] is not None and w["days"] > 0:
        # (a month of 0 days has no trips to pay: SB-KK047, 11/2026, left without working -- owner 29 Nov 2026)
        # a driver (or someone HQ paid ค่าเที่ยว last) with the cell blank: 0, to be looked at -- a driver never has a month of no trips
        cells["trip"] = cell("carry", 0, "0", " · ".join([said, "ช่องค่าเที่ยวว่าง — ตรวจกระดาษ", *doubt]))
    elif (w["trip"] is None or w["trip"] <= 0) and cells["trip"]["state"] != "na" and w["days"] == 0:
        cells["trip"] = cell(state, 0, "0", " · ".join([said, "ไม่ได้ทำงานงวดนี้ — ไม่มีค่าเที่ยว", *doubt]))
    if w["trip"] is not None and w["trip"] > 0:
        # a ผลิต slip has no ค่าเที่ยว of its own: the summary's (kk_slip_row)
        st, notes = mark("trip", state, [f"ตามบันทึกการทำงาน ({_where(w['table'])})" if w.get("src") == "slip" and w.get("table") else said, *doubt])
        trips = ctx.get("trips")
        if trips is None:
            st, notes = "carry", [*notes, "โหลดตารางเที่ยวไม่สำเร็จ ยังไม่ได้เทียบ"]
        else:
            mine = [t for t in trips if (t.get("employee_code") or "").upper() == w["code"]]
            table = round(sum(_f(t.get("computed_total") if t.get("computed_total") is not None else t.get("written_total")) for t in mine), 2) if mine else None
            if table is not None and abs(table - w["trip"]) > 1:
                st, notes = "carry", [*notes, f"ตารางเที่ยว {money(table)}"]
            elif table is None and trips:
                notes.append("ไม่มีในตารางเที่ยว")
        cells["trip"] = cell(st, w["trip"], money(w["trip"]), " · ".join(notes))


EARLY = "งวดเพิ่งเริ่ม ยังไม่ถึงวันที่ต้องลง"
LEAVER_SAVINGS = "เดือนที่ลาออก ไม่หักสะสม (ตามใบ HQ: ทุกคนที่ลาออก ไม่หักสะสมในเดือนสุดท้าย)"
WAIT_SSO = "รอเจ้าของตรวจ"                          # owner, 27 Nov 2026: "ปกส. I will check and tell you"
WAIT_ADVANCE = "รอรายชื่อเบิกจากเจ้าของ"            # owner, 27 Nov 2026: "เบิกล่วงหน้า I have to send to you"


def on_route(p: dict, rule: Optional[dict]) -> bool:
    """A route driver in this period: in a สระบุรี route group, or a พนักงานขับรถสาย of the other branch (ยอดขายรายวัน takes route drivers of
    both branches since 26 Nov 2026) -- and the route had not ended before his first day of it."""
    until = _d((rule or {}).get("route_until"))
    route = (rule or {}).get("pay_group") in ROUTE_GROUPS or p.get("position") == ROUTE_POSITION
    return route and not (until and p.get("first") and until < p["first"])


def sheet_rows(p: dict, ctx: dict) -> tuple[Optional[dict], Optional[dict]]:
    """(HQ's pay row of this very month, the latest one before it) for a person: by id, else by code."""
    code = (p.get("code") or "").upper()
    return ctx["own"].get(p["id"]) or ctx["own_code"].get(code), ctx["prev"].get(p["id"]) or ctx["prev_code"].get(code)


def refund_cell(owed: dict, short: bool = False, decision: Optional[dict] = None, later: Optional[str] = None) -> dict:
    """Savings to pay back to someone who left. short = a person leaving in this very period (the balance is last month's, as printed).
    decision = the owner's tick (refund_decision): paid back in this payroll (the amount, money paid out like any refund) or already
    paid back (0) -- either is settled, green. later = the pay month he is to be paid back in, when it is after this one (refund_later):
    0 now, green too."""
    # said: HQ's own note -- or, from an exported month, why its figure is only a stand-in (payroll_money.closed_balance)
    said = (f" · {owed['said']}" if owed.get("from") == "closed" else f" · HQ หมายเหตุ: {owed['said']}") if owed.get("said") else ""
    # the balance: HQ's latest printed one, or an exported month's own สะสมยกไป when that is later (owner, 29 Nov 2026)
    where = f"งวด {my(owed['month'])} ที่ส่งออกแล้ว" if owed.get("from") == "closed" else f"ใบ HQ {my(owed['month'])}"
    if decision:
        by = f"เจ้าของ {dmy(decision['on'])}" if decision.get("on") else "เจ้าของ"
        if decision["kind"] == "withheld":
            return cell("ok", 0, "0", f"{withheld_words(decision)} ({by}) · สะสม {money(owed['balance'])} บาท ตาม{where} ไม่คืน อยู่กับบริษัท{said}")
        if decision["kind"] == "pay":
            return cell("ok", owed["balance"], money(owed["balance"]), f"คืนในงวดนี้ {money(owed['balance'])} บาท ({by}) · ยอดตาม{where}{said}")
        if decision.get("late"):
            return cell("ok", 0, "0", f"คืนแล้วในงวด {my(decision['month'])} ({by})")
        return cell("ok", 0, "0", f"คืนแล้ว ({by})")
    if later:
        return {**cell("ok", 0, "0", f"ตั้งไว้ให้คืนในงวด {my(later)} (เงินเดือนออก {dmy(date(*map(int, add_month(later, 1).split('-')), 1))})"
                       f" — งวดนี้ยังไม่คืน · สะสม {money(owed['balance'])} บาท ตาม{where}{said}"), "later": later}
    if owed.get("unsure"):                                   # a later sheet printed no balance: only the last printed figure, to be checked
        return cell("carry", owed["balance"], money(owed["balance"]),
                    f"ใบ HQ ล่าสุด ({my(owed['last'])}) ไม่ได้พิมพ์ยอดสะสม — ยอดล่าสุดที่พิมพ์ {money(owed['balance'])} บาท ({my(owed['month'])}) ตรวจว่าคืนแล้วหรือยัง{said}")
    words = f"สะสม {money(owed['balance'])} บาท ยังไม่ได้คืน"
    return cell("miss", owed["balance"], money(owed["balance"]), words + ("" if short else f" (ยอดตาม{where})") + said)


def savings_rule_cell(rule: Optional[dict], bf: Optional[dict], ctx: dict) -> Optional[dict]:
    """สะสม as the owner set it for this person (owner, 29 Nov 2026: "no place for me to set หักสะสม how much til it reaches how much";
    SB-FR112, a new hire on no HQ sheet). None when he has not (HQ's sheet goes on deciding). savings_amount baht a pay month, until
    the savings reach savings_cap: what is taken is min(amount, cap - balance), balance = his สะสมยกมา (bf = payroll_money.savings_bf:
    the latest EXPORTED month's สะสมยกไป, else HQ's latest printed balance; 0 when there is neither) -- the very figure the page shows as
    สะสมยกมา (owner, 29 Nov 2026). Never below 0; 0 = set to take nothing. The note names where the balance is from; a balance
    that is only a stand-in (a month in between neither closed nor on an HQ sheet) makes the figure amber."""
    amount = (rule or {}).get("savings_amount")
    if amount is None:
        return None
    amount, cap = round(_f(amount), 2), (rule or {}).get("savings_cap")
    if amount <= 0:
        return cell("ok", 0, "0", "ไม่หักสะสม (ตั้งไว้ในกติกา)")
    per = f"ตั้งไว้ {money(amount)}/เดือน"
    if cap is None:
        return cell("ok", amount, money(amount), f"{per} (ไม่กำหนดยอดครบ)")
    cap = round(_f(cap), 2)
    if ctx["prev_failed"] or ctx.get("tail_failed") or (bf is not None and bf.get("value") is None):
        return cell("miss", note=f"{per} จนครบ {money(cap)} · โหลดใบสรุปเงินเดือน HQ ไม่สำเร็จ: ไม่รู้ยอดสะสม")
    if bf and bf.get("from"):
        where = f"ตามงวด {my(bf['month'])} ที่ส่งออกแล้ว" if bf["from"] == "closed" else f"ตามใบ HQ {my(bf['month'])}"
        balance, have = round(_f(bf["value"]), 2), f"สะสมแล้ว {money(bf['value'])} {where}"
    else:
        balance, have = 0.0, "ยังไม่มียอดสะสมในใบ HQ: นับจาก 0"
    state = "carry" if bf and bf.get("from") and bf.get("state") == "carry" else "ok"
    more = f" · {bf['why']}" if state == "carry" else ""
    left = round(cap - balance, 2)
    if left <= 0:
        return cell(state, 0, "0", f"ครบ {money(cap)} แล้ว ({have}){more}")
    take = min(amount, left)
    return cell(state, take, money(take), f"{per} จนครบ {money(cap)} ({have})" + (f" · งวดนี้หัก {money(take)} ให้ครบพอดี" if take < amount else "") + more)


def fuel_cell(p: dict, ctx: dict) -> dict:
    """The fuel of a route driver's truck over the pay month: the card statements + cash fuel. ok only when all of it is in -- every
    card station's statement booked (บางจาก: both of its station files) and both cash halves confirmed -- and then 0 baht is a real
    answer. A card figure that is an estimate makes it a stand-in. Otherwise missing: the note names what is absent and what is
    already known; the cell itself carries no figure, so a part of the fuel never reads as the truck's fuel.
    A stand-in's fuel (stand_in_fuel, owner 28 Nov 2026) is never in the figure: the note says how much was left out and why."""
    truck = truck_of(p, ctx)
    if not truck:
        return cell("miss", note="ไม่พบรถของคนขับ (ทะเบียนรถไม่มีชื่อคนนี้เป็นคนขับหลัก)")
    card, cash, labels = ctx["card"], ctx["cash"], half_labels(ctx["start"], ctx["end"])
    free = stand_in_fuel(p, truck, ctx)
    free_words = stand_in_words(free, len((ctx["route_own"].get(p["id"]) or {}).get("spare") or []))
    lack, have = [], []                                      # what is absent; what is already known of this truck (shown only when it is money)
    on_card = in_cash = 0.0
    if card is None:
        lack.append("โหลดข้อมูลบัตรน้ำมันไม่สำเร็จ")
    else:
        on_card = card["by_vehicle"].get(truck["id"], 0.0)
        if not card["stations"]:
            lack.append("ยังไม่มีใบแจ้งหนี้บัตรน้ำมัน")
        else:                                                # "บางจาก ห้วยบง": another of บางจาก's station files is in, not this one
            mine = (card.get("lack_by_branch") or {}).get(truck.get("branch") or BRANCHES[0], card["lack"])
            if mine:
                lack.append("ยังไม่มีใบแจ้งหนี้บัตรน้ำมัน " + ", ".join(mine))
        if on_card > 0:
            have.append(f"บัตร {money(on_card)}")
    if cash is None:
        lack.append("โหลดน้ำมันเงินสดไม่สำเร็จ")
    else:
        states = {h: cash["halves"][h]["state"] for h in HALVES}
        lack += [f"น้ำมันเงินสด {labels[h]} " + ("ยังไม่ได้อัปโหลด" if states[h] == "none" else "อัปโหลดแล้ว รอตรวจ") for h in HALVES if states[h] != "ok"]
        in_cash = round(cash["by_vehicle"].get(truck["id"], 0.0) - free["other"] - free["spare"] + free.get("elsewhere", 0.0), 2)
        if in_cash > 0:
            have.append(f"เงินสด {money(in_cash)}")
        if free.get("elsewhere"):
            free_words = " · ".join(x for x in [free_words, f"รวมเงินสดที่เขาเบิกเติมรถคันอื่น {money(free['elsewhere'])}"] if x)
    if not lack:
        total = round(on_card + in_cash, 2)
        rough = (card or {}).get("estimated") or []
        return cell("carry" if rough else "ok", total, money(total), f"รถ {truck_label(truck)} · บัตร {money(on_card)} + เงินสด {money(in_cash)}"
                    + (f" · {free_words}" if free_words else "")
                    + (f" · บัตร {', '.join(rough)} เป็นยอดประมาณ ยังไม่ใช่ใบแจ้งหนี้" if rough else ""))
    return cell("miss", note=" · ".join([f"รถ {truck_label(truck)}"] + lack + (["มีแล้ว: " + " + ".join(have)] if have else [])
                                        + ([free_words] if free_words else [])))


def _finish(person: dict, cells: dict) -> dict:
    states = {c["state"] for c in cells.values()}
    person["state"] = "miss" if "miss" in states else "carry" if "carry" in states else "ok"
    person["missing"] = [TITLES[k] for k in KEYS if cells[k]["state"] == "miss"]
    person["cells"] = cells
    return person


def _who(person: dict) -> str:
    """who() for a row of the answer (its name is under "name")."""
    return who({**person, "full_name": person["name"]})


# --------------------------------------------------------------------------------------------- roll-ups (pure)
def no_bonus_words(rows: list[dict]) -> str:
    """Who of the drivers gets no เบี้ยขยัน this month and why (owner, 29 Nov 2026: "is there somewhere to see who doesnt get
    เบี้ยขยัน"): the owner's งด first, then the days missed -- from each person's money (payroll_money bonus item). แก่งคอย's drivers by
    their own rule (kk_bonus: the trip sheet's ไม่ได้ tick, more than 4 days off), listed apart -- never "มาไม่ครบ". Pure."""
    off, short, kk = [], [], []
    for p in rows:
        if p.get("hold") or p["group"] not in DRIVER_GROUPS or p["status"]["key"] == "left_before":
            continue
        b = ((p.get("money") or {}).get("items") or {}).get("bonus") or {}
        if b.get("state") == "na" or b.get("value"):
            continue
        name = _who(p)
        if p["cells"]["nobonus"]["state"] == "ok" and p["cells"]["nobonus"].get("text") == "งด":
            off.append(name)
        elif b.get("kk"):
            if b.get("state") == "miss":                     # his days are not known yet: not "no เบี้ยขยัน"
                continue
            kk.append(f"{name} ({b['short']})" if b.get("short") else name)
        else:
            why = str(b.get("how") or b.get("why") or "").replace("ไม่ครบ: ", "ขาด ").replace("ไม่ครบ ", "ขาด ")
            short.append(f"{name} ({why})" if why else name)
    parts = ([f"เจ้าของงด {len(off)} คน: " + ", ".join(off)] if off else []) + ([f"มาไม่ครบ {len(short)} คน: " + ", ".join(short)] if short else [])         + ([f"แก่งคอย {len(kk)} คน: " + ", ".join(kk)] if kk else [])
    return ("งวดนี้คนขับที่ไม่ได้เบี้ยขยัน — " + " · ".join(parts)) if parts else ""


def kind_notes(ctx: dict) -> dict[str, str]:
    """What is simply not known yet about a kind of input, whatever its cells say: a grey dash must never read as an all-clear
    while the papers that would carry the answer are not in."""
    if ctx["hq_done"]:
        return {}
    out = {"other": "ยังไม่รู้ว่ามีของใคร"}   # งดเบี้ยขยัน is known: the owner's tick per person (schema_v99), none ticked = none withheld
    papers, advance = ctx["papers_in"], ctx["advance_in"]
    if ctx["advance"]["branches"]:                           # a list read from the drop box is in, booked or not
        advance = {b: (advance or {}).get(b) or (1 if b in ctx["advance"]["branches"] else 0) for b in BRANCHES}
    branches = [b for b in BRANCHES if not held(b)]          # a branch that is set aside is not waited for
    if papers is None or not all(papers.get(b) for b in branches):
        out["penalty"] = "ยังไม่ได้อัปโหลดเอกสารสิ้นเดือนครบ จึงยังไม่รู้ว่ามีใบเตือน / เงินขาดหรือไม่"
        out["other"] = "ยังไม่ได้อัปโหลดเอกสารสิ้นเดือนครบ จึงยังไม่รู้ว่ามีของใคร"
    if advance is None or not all(advance.get(b) for b in branches):
        out["common"] = "ยังไม่ได้อัปโหลดใบเบิกกลางเดือนครบ จึงยังไม่รู้ว่างวดนี้หักของใคร"
        return out
    # the lists are in: read per person with their deduction columns (deduct_view), or booked the older way (pages only)
    read = ctx["advance"]["branches"]
    lack = [b for b in branches if b not in read]
    if lack:
        out["common"] = "มีใบเบิกแล้ว แต่ยังไม่มีที่ลงยอดส่วนกลางรายคน (ใบเบิกของ " + ", ".join(lack) + " ไม่ได้อ่านจากกล่องรับไฟล์)"
        return out
    why = [w for b in branches for w in read[b]["deduct_why"]]
    if why:
        words = deduct_words(why)
        out["common"] = f"มีใบเบิกแล้ว แต่ยังยืนยันยอดส่วนกลางรายคนไม่ได้: {words}"
        out["other"] = f"ยังยืนยันช่องอุปกรณ์ / อื่นๆ ในใบเบิกกลางเดือนไม่ได้: {words}"
        out.setdefault("penalty", f"ยังยืนยันช่องความผิดในใบเบิกกลางเดือนไม่ได้: {words}")
    elif "other" in out and out["other"] == "ยังไม่รู้ว่ามีของใคร":     # the lists say it; only the end-of-month papers would add more
        del out["other"]
    return out


def build_kinds(people: list[dict], notes: Optional[dict] = None, sources: Optional[dict] = None) -> list[dict]:
    """One line per input: how many people need it, how many have it, and who does not: the worst first, a line that says something
    of its own before the lines many people share (those are folded into one -- "107 คน"). People of a branch that is set aside are in
    none of it: only their number is given ("hold", when there are any). sources = a kind's source line, when the data says more."""
    notes, sources = notes or {}, sources or {}
    out = []
    for key, title, _short, source, link, label, later in KINDS:
        source = sources.get(key, source)
        aside = sum(1 for p in people if p.get("hold") and p["cells"][key]["state"] != "na")
        got = [(p, p["cells"][key]) for p in people if not p.get("hold") and p["cells"][key]["state"] != "na"]
        n = {s: sum(1 for _, c in got if c["state"] == s) for s in ("ok", "carry", "miss")}
        same: dict = {}
        for p, c in got:
            if c["state"] != "ok":
                same.setdefault((c["state"], " · ".join(x for x in (c["text"], c["note"]) if x)), []).append(p)
        lines = []                                            # (miss first, shared lines last and the biggest first, code), the line, people in it
        for (state, detail), ps in same.items():
            tone = "bad" if state == "miss" else "warn"
            if len(ps) >= FOLD:
                lines.append(((state != "miss", 1, -len(ps), ""), {"who": f"{len(ps)} คน", "detail": detail, "state": tone, "count": len(ps)}, len(ps)))
            else:
                lines += [((state != "miss", 0, 0, p["code"]), {"who": _who(p), "detail": detail, "state": tone}, 1) for p in ps]
        lines.sort(key=lambda x: x[0])
        note = notes.get(key, "")
        state = "na" if not got else "bad" if n["miss"] else "warn" if n["carry"] else "ok"
        out.append({"key": key, "title": title, "state": "warn" if note and state in ("na", "ok") else state,
                    "need": len(got), **n, "source": source, "rows": [x[1] for x in lines[:MAX_ROWS]], "more": sum(x[2] for x in lines[MAX_ROWS:]),
                    "link": link, "link_label": label, "note": note, "later": later, **({"hold": aside} if aside else {})})
    return out


def _file(key: str, title: str, state: str, summary: str, link: Optional[str] = None, label: Optional[str] = None) -> dict:
    return {"key": key, "title": title, "state": state, "summary": summary, "link": link, "link_label": label}


def _by_branch(found: dict, what: str) -> tuple[str, str]:
    """(state, words) for something each branch hands in: found = {branch: number of pages}. A branch that is set aside is not
    waited for: its papers are named when they are in, and their absence is no gap."""
    have = [b for b in BRANCHES if found.get(b)]
    lack = [b for b in BRANCHES if not found.get(b) and not held(b)]
    aside = [b for b in BRANCHES if not found.get(b) and held(b)]
    if not have:
        return "bad", "ยังไม่ได้อัปโหลด"
    words = " · ".join(f"{b} {found[b]} {what}" for b in have) + (" · ยังไม่มี: " + ", ".join(lack) if lack else "")
    return ("warn" if lack else "ok"), words + "".join(f" · {b}พักไว้ก่อน" for b in aside)


def unknown_codes(uploads: Optional[list[dict]], employees: list[dict], start: date, end: date) -> list[str]:
    """The codes the fingerprint files of this period carry that are not in the staff list -- their scans are counted for nobody.
    From attendance_uploads.unknown_codes ("SB-FR112", or "SB-KK005 name, ..."): the latest upload of each file, and only codes that
    are still not an employee's."""
    latest: dict = {}
    for u in sorted(uploads or [], key=lambda u: str(u.get("created_at") or "")):
        a, b = _d(u.get("period_start")), _d(u.get("period_end"))
        if a and b and a <= end and b >= start:
            latest[u.get("filename") or u.get("id")] = u
    known = {(e.get("code") or "").upper() for e in employees}
    out: dict = {}
    for u in latest.values():
        for token in str(u.get("unknown_codes") or "").split(","):
            token = _norm(token)
            code = token.split(" ")[0].upper()
            if code and code not in known:
                out.setdefault(code, token)
    return [out[c] for c in sorted(out)]


def doc_pages(docs: Optional[list[dict]], what: str) -> Optional[dict]:
    """{branch: pages booked} of the mid-month advance lists ("advance") or the end-of-month papers ("endmonth"); None = not read."""
    if docs is None:
        return None
    return {b: sum(1 for d in docs if d.get("branch") == b and (d.get("kind") == "advance" if what == "advance" else d.get("feed") == "endmonth")) for b in BRANCHES}


_CHECK_ID = re.compile(r"^[A-Za-z0-9-]{1,64}$")     # a drop-box file id fit for a link (static/payroll.js PW_LINK_RE)


def build_files(people: list[dict], src: dict, ctx: dict, month: str) -> list[dict]:
    """The things to upload or press, in the order to do them."""
    start, end, upto = ctx["start"], ctx["end"], ctx["upto"]
    out = []
    aside = hold_words()

    def set_aside(f: dict) -> dict:
        """A line only about a branch that is set aside: information, never a to-do (a read that failed stays what it is)."""
        return f if f["summary"] == "โหลดไม่สำเร็จ" else {**f, "state": "info", "summary": f"{aside} · {f['summary']}"}
    # ---- route sales
    if ctx["route"] is None:
        out.append(_file("route_sales", "ยอดขายรายวัน รถสาย", "bad", "โหลดไม่สำเร็จ", "#driver-days", "ยอดขายรายวัน"))
    elif upto < start:
        out.append(_file("route_sales", "ยอดขายรายวัน รถสาย", "info", EARLY, "#driver-days", "ยอดขายรายวัน"))
    else:
        own = [r for pid, r in ctx["route_own"].items() if pid not in ctx["hold_ids"]]         # a driver of a branch set aside is not chased
        gaps = sorted(((r["who"], r["missing"]) for r in own if r["missing"]), key=lambda x: (-len(x[1]), x[0]))
        days = sum(len(m) for _, m in gaps)
        if gaps and ctx["hq_done"]:                           # a month HQ worked out from its own papers: nothing to type any more
            state, words = "info", f"งวดนี้ HQ คิดแล้ว — ในระบบไม่มียอดขายรายวัน {days:,} วัน ของ {len(gaps)} คน"
        elif gaps:                                            # who and which dates, one person a line: the only people to chase today
            state, words = "bad", "\n".join([f"ยังไม่ได้ลง {days:,} วัน ของ {len(gaps)} คน"] + [f"{w}: {runs(m)}" for w, m in gaps[:6]]
                                            + ([f"และอีก {len(gaps) - 6} คน"] if len(gaps) > 6 else []))
        else:
            state, words = "ok", f"ลงครบ {len(own)} คน ถึง {dmy(upto)}"
        out.append(_file("route_sales", "ยอดขายรายวัน รถสาย", state, words, "#driver-days", "ยอดขายรายวัน"))
    # ---- fingerprint files, by the code prefix of the people who have scans
    code = {e["id"]: (e.get("code") or "").upper() for e in src["employees"]}
    for key, prefix, title, branch in SCAN_GROUPS:
        if src.get("punches") is None:
            out.append(_file(key, title, "bad", "โหลดไม่สำเร็จ", "#attendance", "เวลาทำงาน"))
            continue
        mine = [pid for pid in ctx["scans"] if code.get(pid, "").startswith(prefix)]
        if not mine:
            f = _file(key, title, "bad", "ยังไม่ได้อัปโหลดงวดนี้", "#attendance", "เวลาทำงาน")
        else:
            days = sorted(set().union(*(ctx["scans"][pid] for pid in mine)))
            count = sum(ctx["scan_count"][pid] for pid in mine)
            short = (days[0] - start).days > 2 or (upto - days[-1]).days > 1
            f = _file(key, title, "warn" if short else "ok",
                      (f"มีสแกนแค่ {dmy(days[0])} ถึง {dmy(days[-1])} ({len(mine)} คน)" if short else f"{len(mine)} คน {count:,} สแกน ({dm(days[0])} ถึง {dm(days[-1])})"),
                      "#attendance", "เวลาทำงาน")
        strangers = [c for c in ctx["unknown"] if c.upper().startswith(prefix)]          # in the file, not in the staff list: counted for nobody
        if strangers:
            f = {**f, "state": "bad" if f["state"] == "bad" else "warn", "link": "#employees", "link_label": "รายชื่อพนักงาน",
                 "summary": f["summary"] + "\nมีรหัสที่ไม่อยู่ในรายชื่อพนักงาน: " + ", ".join(strangers[:6])
                            + (f" และอีก {len(strangers) - 6} รหัส" if len(strangers) > 6 else "") + " — เพิ่มพนักงานก่อน ไม่งั้นไม่ถูกนับ"}
        if branch in WORK_BRANCHES and f["summary"] != "โหลดไม่สำเร็จ":
            # its days come from the time cards (owner, 29 Dec 2026): the scans are never waited for, and a file that is all in has its tick
            f = {**f, "state": "ok" if f["state"] == "ok" else "info", "summary": f"{f['summary']} · ไม่ใช้คิดเงิน: วันทำงาน / OT {branch} มาจากใบลงเวลา"}
        out.append(set_aside(f) if held(branch) else f)
    # ---- the owner's decisions on the attendance page: the flagged days of สระบุรี's staff whose days come from it (count_attendance)
    if "attendance_reviews" in src and not held(ATT_BRANCH):
        title = "ตัดสินวันที่สแกนไม่ครบ (เวลาทำงาน สระบุรี)"
        if ctx["attendance"] is None:
            out.append(_file("attendance_review", title, "bad", "โหลดไม่สำเร็จ", "#attendance", "เวลาทำงาน"))
        else:
            used = [p for p in people if p["id"] in ctx["att_used"] and not p["hold"]]
            waits = sorted(((p, ctx["att_open"][p["id"]]) for p in people if p["id"] in ctx["att_open"] and not p["hold"]),
                           key=lambda x: (-len(x[1]), x[0]["code"]))
            n = sum(len(d) for _, d in waits)
            if waits:
                out.append(_file("attendance_review", title, "bad", "\n".join(
                    [f"รอตัดสิน {n:,} วัน ของ {len(waits)} คน (ยังไม่นับเป็นวันทำงาน)"] + [f"{_who(p)}: {runs(d)}" for p, d in waits[:6]]
                    + ([f"และอีก {len(waits) - 6} คน"] if len(waits) > 6 else [])), "#attendance", "เวลาทำงาน"))
            elif used:
                out.append(_file("attendance_review", title, "ok", f"ตัดสินครบแล้ว · วันทำงานของ {len(used)} คน มาจากหน้า เวลาทำงาน", "#attendance", "เวลาทำงาน"))
    # ---- the branch papers (acc_docs: the script's "2026-11-saraburi", the drop box's "docs:2026-11:<branch>:mid|end")
    docs, inbox = src.get("docs"), src.get("inbox") or []
    waiting = sum(1 for f in inbox if f.get("kind") == "scan" and f.get("status") in WAITING)       # a file kept on purpose ("stored") is not waiting
    broken = sum(1 for f in inbox if f.get("kind") == "scan" and f.get("status") == "failed")
    wait_words = (f" · มี {waiting} ไฟล์สแกนในกล่องรับไฟล์ ยังไม่ได้ลง" if waiting else "") + (f" · อ่านไม่สำเร็จ {broken} ไฟล์" if broken else "")
    # the mid-month advance lists: read per person from the drop box (advance_line); the older way's booked pages still count
    adv = ctx["advance"]
    if adv["failed"] or (docs is None and not adv["branches"]):
        out.append(_file("advance_list", "ใบเบิกกลางเดือน", "bad", "โหลดไม่สำเร็จ", "#accounts-in", "ลงข้อมูล / แนบไฟล์"))
    else:
        state, words = advance_line(adv, doc_pages(docs, "advance"), ctx.get("adv_sheets"))
        mine = {x["file_id"] for x in adv["lists"]}           # a list that was read is said by the line itself, not as "a file waiting"
        others = sum(1 for f in inbox if f.get("kind") == "scan" and f.get("status") in WAITING and f.get("id") not in mine)
        tail = (f" · มี {others} ไฟล์สแกนในกล่องรับไฟล์ ยังไม่ได้ลง" if others else "") + (f" · อ่านไม่สำเร็จ {broken} ไฟล์" if broken else "")
        out.append(_file("advance_list", "ใบเบิกกลางเดือน", state, words + (tail if state != "ok" else ""), "#accounts-in", "ลงข้อมูล / แนบไฟล์"))
    if docs is None:
        out.append(_file("month_papers", "เอกสารสิ้นเดือน (ใบสรุปสิ้นเดือน)", "bad", "โหลดไม่สำเร็จ", "#accounts-in", "ลงข้อมูล / แนบไฟล์"))
    else:
        state, words = _by_branch(doc_pages(docs, "endmonth"), "หน้า")
        out.append(_file("month_papers", "เอกสารสิ้นเดือน (ใบสรุปสิ้นเดือน)", state, words + (wait_words if state != "ok" else ""), "#accounts-in", "ลงข้อมูล / แนบไฟล์"))
    # ---- fuel: both lines now carry the pay of every route driver paid after fuel (A, B, C) as well as ทวาย's ซอง
    trucks = fuel_trucks(people)
    used = f"\nใช้คิดเงินของรถสาย {trucks} คัน (กลุ่ม A, B, C หักจากยอดขาย · ทวาย หักจากซอง)" if trucks else ""
    card = ctx["card"]
    if card is None:
        out.append(_file("card_fuel", "ใบแจ้งหนี้บัตรน้ำมัน", "bad", "โหลดไม่สำเร็จ", "#accounts-in", "ลงข้อมูล / แนบไฟล์"))
    elif not card["stations"]:
        out.append(_file("card_fuel", "ใบแจ้งหนี้บัตรน้ำมัน", "bad", "ยังไม่มีใบแจ้งหนี้บัตรน้ำมันงวดนี้ (บางจาก / PT)" + used, "#accounts-in", "ลงข้อมูล / แนบไฟล์"))
    else:
        words = " · ".join(f"{STATIONS.get(k, k)} {v['trucks']} คัน {money(v['total'])} บาท" for k, v in sorted(card["stations"].items()))
        rough = card["estimated"]                            # a figure that is only an estimate
        # a station (or one of บางจาก's) not in yet; one only a branch set aside waits for (บางจาก แก่งคอย) is named, never chased
        by_branch = card.get("lack_by_branch") or {}
        lack = [n for n in card["lack"] if any(n in by_branch.get(b, card["lack"]) for b in BRANCHES if not held(b))]
        later = [n for n in card["lack"] if n not in lack]
        out.append(_file("card_fuel", "ใบแจ้งหนี้บัตรน้ำมัน", "warn" if lack or rough else "ok",
                         words + (" · ยังไม่มี: " + ", ".join(lack) if lack else "") + (" · ยอดประมาณ: " + ", ".join(rough) if rough else "")
                         + (f" · {aside}: ยังไม่มี " + ", ".join(later) if later else "") + used,
                         "#accounts-in", "ลงข้อมูล / แนบไฟล์"))
    cash = ctx["cash"]
    if cash is None:
        out.append(_file("cash_fuel", "น้ำมันเงินสด", "bad", "โหลดไม่สำเร็จ", "#cash-fuel", "น้ำมันเงินสด"))
    else:
        label = half_labels(start, end)                       # a half is named by its dates: "งวด" on this page is the whole pay month
        states = {h: cash["halves"][h]["state"] for h in HALVES}
        done = [h for h in HALVES if states[h] == "ok"]
        words = " · ".join((f"{label[h]} ยืนยันแล้ว {money(cash['halves'][h]['total'])} บาท" if states[h] == "ok"
                            else f"{label[h]} อัปโหลดแล้ว รอตรวจ" if states[h] == "pending" else f"{label[h]} ยังไม่ได้อัปโหลด") for h in HALVES)
        out.append(_file("cash_fuel", "น้ำมันเงินสด", "ok" if len(done) == 2 else "warn" if done else "bad",
                         (words if any(s != "none" for s in states.values()) else f"ยังไม่ได้อัปโหลดทั้ง 2 ช่วง ({label[1]}, {label[2]})") + used,
                         "#cash-fuel", "น้ำมันเงินสด"))
    # ---- Kaeng Khoi's work table (บันทึกการทำงาน) and its drivers' trip sheets (ใบลงเวลา): days, OT and ค่าเที่ยว (owner, 29 Nov 2026)
    for b in WORK_BRANCHES:
        mine = [p for p in people if p.get("branch") == b and p["status"]["key"] != "left_before"]
        if not mine:
            continue
        lost = [p for p in mine if p["cells"]["days"]["state"] == "miss"]
        unsure = [p for p in mine if p["cells"]["days"]["state"] == "carry"]
        title = f"ใบลงเวลา / บันทึกการทำงาน {b} (วันทำงาน / OT / ค่าเที่ยว)"
        if "advance_files" in src and src["advance_files"] is None:
            f = _file("kk_work", title, "bad", "โหลดไม่สำเร็จ", "#accounts-in", "ลงข้อมูล / แนบไฟล์")
        elif not ctx["work"] and not ctx.get("trip") and not ctx.get("trip_unmatched"):
            f = _file("kk_work", title, "bad", "ยังไม่มี — อัปโหลดเอกสารสิ้นเดือนที่มีตารางบันทึกการทำงานในกล่องรับไฟล์" + wait_words, "#accounts-in", "ลงข้อมูล / แนบไฟล์")
        else:
            sheets = list((ctx.get("trip") or {}).values())
            words = [(work_files(ctx["work"]) or "ไม่มีบันทึกการทำงาน")
                     + (f" · ใบลงเวลา พขร. {len(sheets)} ใบ ({work_files({str(i): r for i, r in enumerate(sheets)})})" if sheets else "")
                     + f": {len(mine) - len(lost)} จาก {len(mine)} คน"]
            if lost:
                words.append(f"ยังไม่มีวันทำงาน {len(lost)} คน: " + ", ".join(_who(p) for p in lost[:6]) + (f" และอีก {len(lost) - 6} คน" if len(lost) > 6 else ""))
            # แก่งคอย's ผลิต slips (the ใบลงเวลา page; owner, 27 Dec 2026): how many pay, how many still wait to be checked
            ks = ctx.get("kk_slip") or {}
            if ks.get("failed"):
                words.append(f"โหลด{SLIP_PAPER} ไม่สำเร็จ")
            elif ks.get("sheet"):
                words.append(f"{SLIP_PAPER} ที่ตรวจแล้ว {len(ks['by_code'])} ใบ (หน้าเวลาทำงาน)"
                             + (f" · {SLIP_PAPER} ที่ยังไม่ได้ตรวจ {len(ks['pending'])} ใบ" if ks.get("pending") else ""))
            crossed = [p for p in mine if any("คัดลอกไม่ตรง: ใบลงเวลา" in str(p["cells"][k].get("note") or "") for k in ("days", "trip", "ot"))]
            if crossed:                                      # said, never a hold: the card is the source (owner, 29 Dec 2026)
                words.append(f"บันทึกการทำงานคัดลอกไม่ตรง {len(crossed)} คน (จ่ายตามใบลงเวลา): " + ", ".join(_who(p) for p in crossed[:6])
                             + (f" และอีก {len(crossed) - 6} คน" if len(crossed) > 6 else ""))
            if unsure:
                words.append(f"ต้องตรวจกระดาษ {len(unsure)} คน")
            odd = ctx.get("trip_unmatched") or []
            if odd:                                          # a sheet that is nobody's: its money is nobody's until the owner says whose
                words.append(f"ใบลงเวลาที่ไม่รู้ว่าเป็นของใคร {len(odd)} ใบ: " + ", ".join(
                    " ".join(x for x in (f"หน้า {r.get('page')}", r.get("raw_code") or "", r.get("name") or "") if x) for r in odd[:6])
                    + " — แก้รหัสในหน้าตรวจเอกสาร")
            # the first page to check (review, 29 Nov 2026) -- the same hash as pwGoHref's "check"
            rows = sorted([*ctx["work"].values(), *sheets, *odd], key=lambda w: (_f(w.get("page")), w.get("file_id") or ""))
            first = (check_refs(rows, "") or [None])[0]
            link = f"#accounts-in/check={first['file']}/page={first['n']}" if first and _CHECK_ID.match(str(first["file"])) else "#accounts-in"
            label = ("บันทึกการทำงาน" if first and any(w.get("page") == first["n"] for w in ctx["work"].values()) else "ใบลงเวลา")
            f = _file("kk_work", title, "bad" if lost else "warn" if unsure or odd else "ok", "\n".join(words), link,
                      f"{label} หน้า {first['n']}" if link != "#accounts-in" else "ลงข้อมูล / แนบไฟล์")
        out.append(set_aside(f) if held(b) else f)
    # ---- Kaeng Khoi trip tables (no upload of their own yet: someone has to load them) -- only compared with the work table's ค่าเที่ยว
    trips = ctx["trips"]
    # since 29 Dec 2026 (owner: "ตารางเที่ยว also done"): the row is about the papers his ค่าเที่ยว really comes from, the drivers' own ใบลงเวลา
    kk = [p for p in people if p.get("branch") in WORK_BRANCHES and p["status"]["key"] != "left_before"]
    sheets = {str(c).upper(): r for c, r in (ctx.get("trip") or {}).items()}
    lack = [p for p in kk if p["group"] == "KK-DRV" and p["cells"]["trip"]["state"] != "na" and (p.get("code") or "").upper() not in sheets]
    title = "ใบลงเวลา พขร. แก่งคอย (ค่าเที่ยว)"
    if trips is None:
        f = _file("kk_trips", title, "bad", "โหลดไม่สำเร็จ")
    elif not sheets:
        f = _file("kk_trips", title, "info", "ยังไม่มีใบลงเวลา พขร. ของงวดนี้ — อยู่ในเอกสารสิ้นเดือน (กล่องรับไฟล์)")
    else:
        words = [f"{len(sheets)} ใบ ({work_files(sheets)})" + (f" · เทียบกับตารางเที่ยว {len(trips)} ตาราง" if trips else "")]
        if lack:
            words.append(f"ยังไม่มีใบลงเวลา {len(lack)} คน: " + ", ".join(_who(p) for p in lack[:6]) + (f" และอีก {len(lack) - 6} คน" if len(lack) > 6 else ""))
        f = _file("kk_trips", title, "warn" if lack or ctx.get("trip_unmatched") else "ok", "\n".join(words))
    out.append(set_aside(f) if held("แก่งคอย") else f)
    # ---- loans: "หักแล้ว"
    if src.get("loans") is None or src.get("loan_entries") is None:
        out.append(_file("loans_mark", "เงินกู้: กด \"หักแล้ว\" ของเดือนนี้", "bad", "โหลดไม่สำเร็จ", "#loans", "เงินกู้"))
    else:
        on_list = {p["id"] for p in people if not p["hold"]}                  # the same people the loan kind counts
        items = [i for pid, rows in ctx["loans"].items() if pid in on_list for i in rows]
        held_ids = {p["id"] for p in people if p["hold"]}                     # a branch set aside: said, never part of the to-do
        kept = [i for pid, rows in ctx["loans"].items() if pid in held_ids for i in rows if i["state"] != "ok" or not i.get("recorded", 1)]
        kept_baht = sum(i["amount"] or 0 for i in kept)
        due = [i for i in items if i["state"] == "carry" and i["amount"] > 0]
        late = [i for i in items if i["state"] == "carry" and i["overdue"] > 0]
        auto = [i for i in items if i["state"] == "ok" and i["amount"] and not i.get("recorded", 1)]      # recorded by itself at the close
        done = [i for i in items if i["state"] == "ok" and i not in auto]
        loose = [i for i in items if i["state"] == "miss"]
        tail = ((f" · ค้างจากเดือนก่อน {len(late)} รายการ {money(sum(i['overdue'] for i in late))} บาท" if late else "")
                + (f" · ผ่อนไม่ตายตัว {len(loose)} รายการ ต้องใส่ยอดเอง" if loose else "")
                + (f" · {aside} {len(kept)} รายการ" + (f" {money(kept_baht)} บาท" if kept_baht else "") if kept else ""))
        if due:
            state, words = "warn", f"ต้องดู {len(due)} รายการ {money(sum(i['amount'] for i in due))} บาท" + (f" (บันทึกแล้ว {len(done)})" if done else "")
        elif auto or done:
            state, words = "ok", " · ".join(x for x in (
                f"ตามตาราง {len(auto)} รายการ {money(sum(i['amount'] for i in auto))} บาท — บันทึกว่าหักให้เองวันที่ 26" if auto else "",
                f"บันทึกแล้ว {len(done)} รายการ {money(sum(i['amount'] for i in done))} บาท" if done else "") if x)
        else:
            state, words = "info", "เดือนนี้ไม่มีงวดที่ต้องหัก"
        out.append(_file("loans_mark", "เงินกู้: งวดของเดือนนี้", "warn" if (loose or late) and state != "warn" else state, words + tail, "#loans", "เงินกู้"))
    # ---- HQ's sheets: the one before (the stand-in for เบิก / สะสม / ปกส.) and this month's own (to compare against)
    n = ctx["hq_done"]
    if not n:
        title, want, sheet = "ใบสรุปเงินเดือน HQ เดือนก่อน (สะสมหักตามใบนี้ · ค่าแทนของ เบิก / ปกส.)", add_month(month, -1), ctx["sheet"]
        if ctx["prev_failed"]:
            out.append(_file("prev_sheet", title, "bad", "โหลดไม่สำเร็จ"))
        elif not sheet:
            out.append(_file("prev_sheet", title, "warn", f"ไม่มีใบ HQ ของ {LOOK_BACK} เดือนล่าสุด — สะสม / เบิก / ปกส. ไม่มียอดให้ใช้"))
        elif sheet == want:
            out.append(_file("prev_sheet", title, "ok", f"ใช้ใบ {my(sheet)} ({ctx['sheet_people']} คน)"))
        else:                                                 # HQ's sheet of last month may never come: IceBox is taking the calculation over
            out.append(_file("prev_sheet", title, "info", f"ยังไม่มีใบ {my(want)} — ใช้ใบ {my(sheet)} แทน ({ctx['sheet_people']} คน)"))
    tail_rows = src.get("pay_tail")
    dropped = sum(1 for f in inbox if f.get("kind") == "payroll" and f.get("status") in WAITING)
    out.append(_file("hq_sheet", "ใบสรุปเงินเดือนจาก HQ (ไว้เทียบ)", "ok" if n else "info",
                     f"มีแล้ว {n} คน" if n else ("โหลดไม่สำเร็จ" if tail_rows is None else
                                                 "ยังไม่มี (ใช้เทียบผลเท่านั้น)" + (f" · มี {dropped} ไฟล์ในกล่องรับไฟล์ ยังไม่ได้ลง" if dropped else ""))))
    # ---- a person with no start date can never show as "พนักงานใหม่": he is expected for the whole period
    paid = {p["id"] for p in people if p["status"]["key"] != "left_before" and not p["hold"]}
    blank = sum(1 for e in src["employees"] if e["id"] in paid and not e.get("start_date"))
    if blank:
        out.append(_file("start_dates", "วันเริ่มงานของพนักงาน", "info",
                         f"{blank:,} คนยังไม่มีวันเริ่มงานในระบบ — ถ้ามีคนเข้าใหม่ระหว่างงวด ต้องใส่วันเริ่มงาน ไม่งั้นจะถูกนับเต็มงวด", "#employees", "รายชื่อพนักงาน"))
    return out


def fuel_trucks(people: list[dict]) -> int:
    """How many trucks' fuel the calculation needs: the route drivers of groups A, B, C and ทวาย (not those of a branch set aside)."""
    return sum(1 for p in people if not p["hold"] and p["cells"]["fuel"]["state"] != "na")


def build_decisions(people: list[dict], ctx: dict) -> list[dict]:
    """What still stands between the data and numbers that can be trusted (at most 10), built from the data: the rules the owner has
    yet to settle, then what he said he would send ("wait": true). Settled on 27 Nov 2026 and no longer asked: who gets เบี้ยขยัน
    (drivers only), แก่งคอย's OT (the branch is set aside: nothing about its people is asked), sales before or after fuel (after).
    Settled on 28 Nov 2026: a สำรองขับ day's fuel is free (comes off nobody's commission -- stand_in_fuel)."""
    out = []
    worked = [p for p in people if p["status"]["key"] != "left_before" and not p["hold"]]
    rules, rates = ctx["rules"], ctx["rates"] or {}
    no_rate = [p for p in worked if p["cells"]["rate"]["state"] == "miss" and p["status"]["key"] != "resigned"]
    if no_rate:
        out.append({"title": "ยังไม่มีอัตราค่าแรง: " + ", ".join(_who(p) for p in no_rate[:6]) + (f" และอีก {len(no_rate) - 6} คน" if len(no_rate) > 6 else ""),
                    "detail": "ต้องใส่อัตรา/วันในหน้า รายชื่อพนักงาน ก่อน จึงจะคิดค่าแรงได้"})
    ended = [(p, _d(rules[p["id"]].get("route_until"))) for p in worked if p["group"] in ROUTE_GROUPS and (rules.get(p["id"]) or {}).get("route_until")]
    # a route that ended inside the period: asked only while no rate starts after it (SB-PD011 has 400 from 18/11/2026: settled)
    during = [(p, d) for p, d in ended if d and ctx["start"] <= d < ctx["end"]
              and not any(d < (_d(r.get("effective_from")) or d) <= ctx["end"] for r in rates.get(p["id"], []))]
    before = [(p, d) for p, d in ended if d and d < ctx["start"]]
    if during:
        out.append({"title": "รถสายที่หยุดวิ่งระหว่างงวด: วันหลังจากนั้นคิดอัตราไหน",
                    "detail": " · ".join(f"{_who(p)} ขับรถสายถึง {dmy(d)} หลังจากนั้นทำงานอื่น ยังไม่มีอัตราของช่วงนั้น" for p, d in during[:4])})
    if before:
        out.append({"title": "เลิกขับรถสายแล้ว แต่ยังอยู่กลุ่มรถสาย: ต้องตั้งกลุ่มและอัตราใหม่",
                    "detail": " · ".join(f"{_who(p)} ขับรถสายถึง {dmy(d)} — งวดนี้ไม่มีวันขับรถสาย แต่กติกายังเป็นกลุ่ม {p['group']}" for p, d in before[:4])})
    for p in worked:                                          # HQ pays him a % of sales, but the rules carry no % and IceBox has no sales of his
        ref = next((r for r in sheet_rows(p, ctx) if r), None)
        if len(out) < 6 and p["cells"]["sales"]["state"] == "miss" and p["group"] not in ROUTE_GROUPS and ref and not _f((rules.get(p["id"]) or {}).get("commission_pct")):
            paid, sold = _f((ref.get("parts") or {}).get("commission")), _f(ref.get("sales"))
            pct = f" (ประมาณ {paid / sold * 100:.1f}%)".replace(".0%", "%") if paid > 0 and sold > 0 else ""
            out.append({"title": f"ค่าคอมจากยอดขาย: {_who(p)} ยังไม่มี % ในกติกา",
                        "detail": f"ใบ HQ {my(ref['month'])} จ่ายค่าคอม {money(paid)} จากยอดขาย {money(sold)}{pct} ไม่ใช่ค่าเที่ยว — "
                                  "กติกาของคนนี้ยังไม่มี % และยังไม่มีที่ลงยอดขายของคนนี้ในระบบ"})
    # the workbook writes "ยอดขาย × 3.5%" for C; the page works on the หลอด part (his ซอง are paid apart) -- settled by the owner,
    # 29 Nov 2026: "follow HQ" (HQ's commission is on the หลอด sales only)
    # two rates: settled for whoever rides with one driver (his days split by the driver's own days, attendance_cell); still open for
    # the others (the spare / event riders go out on any truck)
    two = [p for p in worked if p["rate2"] and "split" not in p["cells"]["days"]]
    if two:
        out.append({"title": "พนักงานผลิตที่ออกรถด้วย: ต้องรู้จำนวนวันออกรถอย่างเดียว",
                    "detail": ", ".join(f"{_who(p)} ({money(p['rate'])} / {money(p['rate2'])})" for p in two[:6])
                              + " — วันออกรถอย่างเดียวคิดอัตราที่สอง: แยกวันได้เมื่อตั้งว่าออกรถกับคนขับคนไหน และวันทำงานมาจากหน้า เวลาทำงาน (ตัดสินครบ)"
                              f" หรือใส่วันออกรถของงวดเองที่ {RULE_FORM} หรือ{TIMETABLE}"})
    # ใบลงเวลา (owner, 7 Dec 2026): what the checked slips say that the scans do not, still open -- one line, never a hold on the export
    slip = ctx.get("slip") or {}
    if slip.get("open"):
        out.append({"title": f"ใบลงเวลา: รอคุณดู {slip['open']:,} รายการ",
                    "detail": f"{slip.get('words') or ''} — ไม่ตรงกับสแกน ดูและยืนยันที่หน้าเวลาทำงาน (สแกนเป็นหลัก ไม่กันการส่งออก)".lstrip(" —")})
    # a single scan: settled on 28 Nov 2026 -- the owner decides each flagged day on the attendance page (build_files: attendance_review)
    # what the owner said he would bring: shown while a stand-in is still in its place
    waiting = []
    standing = sum(1 for p in worked if p["cells"]["sso"]["state"] == "carry")
    if standing:
        waiting.append({"title": "ปกส.: เจ้าของกำลังตรวจ", "detail": f"ตอนนี้ใช้ยอดจากใบ HQ ล่าสุดแทน {standing:,} คน — รอเจ้าของตรวจและแจ้งยอดของงวดนี้"})
    # เบิกล่วงหน้า: gone once every counted person's advance is this month's own. Until then: the branch's list is still to come, or it
    # was read and some people cannot be settled from it (an unclear line, a total that does not add up, a list that is not all there)
    adv = ctx["advance"]
    carried = [p for p in worked if p["cells"]["advance"]["state"] == "carry"]
    absent = [p for p in carried if p["branch"] not in adv["branches"] and p["id"] not in adv["by_person"]]
    if carried and len(absent) == len(carried):
        waiting.append({"title": "เบิกล่วงหน้า: รอรายชื่อจากเจ้าของ",
                        "detail": f"ตอนนี้ใช้ยอดจากใบ HQ ล่าสุดแทน {len(carried):,} คน — รอรายชื่อคนเบิกของงวดนี้จากเจ้าของ"})
    elif carried:
        check = [p for p in carried if p not in absent]
        names = ": " + ", ".join(_who(p) for p in check) if len(check) <= 4 else ""
        waiting.append({"title": "เบิกล่วงหน้า: รอเจ้าของตรวจกับใบเบิก",
                        "detail": f"อ่านใบเบิกกลางเดือนแล้ว แต่ยังยืนยันไม่ได้ {len(check):,} คน{names} (อ่านไม่ชัด ยอดรวมไม่ตรง หรือรายชื่อไม่ครบ) — ต้องตรวจกับใบจริง"
                                  + (f" · อีก {len(absent):,} คนยังไม่มีใบเบิกของสาขา ใช้ยอดจากใบ HQ ล่าสุดแทน" if absent else "")})
    return [{**d, "wait": False} for d in out[:10 - len(waiting)]] + [{**d, "wait": True} for d in waiting]


# --------------------------------------------------------------------------------------------- the whole answer (pure)
# --------------------------------------------------------------------------------------------- ต้องตรวจก่อนสรุปเงินเดือน (pure)
# Owner, 29 Nov 2026 ("how can we prevent this in the future when i check the end month sum, i think the window should show" -- SB-KK073's
# 400 after probation was agreed in a memo and never entered): one short list per branch of what changes inside the pay period and
# must be right before the month is summed up, each line a jump to where it is fixed. On the pay page for the month shown, and on the
# drop box's check page for a branch's month-end file (file_watch).
WATCH_KINDS = (("paper", "รอตรวจกระดาษ"), ("probation", "ครบทดลองงาน"), ("rate", "อัตราเปลี่ยนกลางงวด"), ("new", "เริ่มงานใหม่"), ("left", "ลาออก"),
               ("undated", "แยกค่าแรงตามวันที่"))
WATCH_ORDER = [k for k, _t in WATCH_KINDS]


def span_rate(spans: list[tuple], day: date) -> Optional[float]:
    for v, a, b in spans or []:
        if a <= day <= b:
            return v
    return None


def _split_words(dated: list[tuple], spans: list[tuple]) -> str:
    """ "16 วัน × 357 + 12 วัน × 400": his dated days by the rate of each date."""
    by: dict = {}
    for d, w, _k in dated:
        r = span_rate(spans, d)
        by[r] = by.get(r, 0.0) + w
    return " + ".join(f"{num(n)} วัน × {num(r) if r is not None else '?'}" for r, n in by.items())


def month_watch(employees: list[dict], rates: Optional[dict], rules: Optional[dict], start: date, end: date,
                work: Optional[dict] = None, trips: Optional[dict] = None, slips: Optional[dict] = None, owing: Optional[list] = None) -> dict:
    """ต้องตรวจก่อนสรุปเงินเดือน: per branch, the people of the pay period whose pay changes inside it -- probation ending (with the rate
    after it, or amber: probation_flag), a rate that changes (old -> new, from which date), who starts and who leaves (his last day),
    and a แก่งคอย person whose days come as a count while his rate changes (amber until his วันหยุด gives the dates: kk_days). rates =
    {employee id: [employee_rates]} (None: not readable -- the answer says so); rules = {employee id: pay rule}; work / trips = the
    month-end papers' rows (work_records, kk_match(...)["by_code"]). Each line {kind, state, look, id, code, who, text, go: [ref]}:
    state carry (to fix: amber), ok (checked and right: a rate after probation entered, a split that agrees with the paper) or info
    (a notice: a rate change, a leaver, a starter with all he needs -- review, 29 Nov 2026: these were drawn as a green ตรวจแล้ว that
    nobody did); look = a notice to look at (a rate that starts before the probation's end: SB-KK073 11/2026), which opens the panel.
    "paper" (paper_waits) also carries at {"file", "n"} -- the page of the check page that gets the yellow dot -- and press: ถูกแล้ว alone
    settles it. owing = the page's own rows of leavers who will still owe on a loan after this pay (payroll_money.leaver_owes): their
    "left" line says it, as a notice to look at -- never amber, it holds nothing up. go = the refs of person_go plus {"to": "pay-row", "emp"} (his row on the pay page). -> {"start", "end", "failed", "amber", "look",
    "branches": [{"branch", "lines", "counts": {kind: n}, "amber", "look"}]}, branches in BRANCHES order, only those with a line. Pure."""
    out = {"start": start.isoformat(), "end": end.isoformat(), "failed": rates is None, "amber": 0, "look": 0, "branches": []}
    if rates is None:
        return out
    people, _hq = roster(employees, start, end)
    by_branch: dict = {}
    owes = {p["id"]: p for p in owing or []}
    loan_go = lambda o: [{"to": "loan", "id": x["id"]} for x in o["loans"]]
    for pid, p in owes.items():                              # paid the savings back after the month they left: in no other line
        if p["status"]["key"] == "left_before":
            by_branch.setdefault(p.get("branch") or "", []).append(
                {"id": pid, "code": p.get("code") or "", "who": who(p), "kind": "left", "state": "info", "look": True,
                 "text": f"{p['owes']['text']} — {p['owes']['how']}", "go": [*loan_go(p["owes"]), {"to": "pay-row", "emp": pid}]})
    for p in people:
        if p["left_before"] or p["first"] > p["last"]:
            continue
        pid, mine = p["id"], rates.get(p["id"], [])
        first, last = p["first"], p["last"]
        rule = (rules or {}).get(pid)
        sd = _d(p.get("start_date"))
        ed = _d(p.get("end_date")) if p.get("status") == "resigned" else None
        pe = _d(p.get("probation_end"))
        base = {"id": pid, "code": p.get("code") or "", "who": who(p)}
        pay, rates_go, emp_go = {"to": "pay-row", "emp": pid}, {"to": "employee", "emp": pid, "part": "rates"}, {"to": "employee", "emp": pid}
        lines: list = []

        def add(kind: str, state: str, text: str, go: list, look: bool = False, **more) -> None:
            lines.append({**base, "kind": kind, "state": state, "text": text, "go": [g for g in go if g], "look": look, **more})
        # ---- probation
        flag = probation_flag(p, mine, end)
        after_on = None
        if flag:
            add("probation", "carry", flag["text"], [rates_go, pay])
        elif pe and start <= pe <= end and not (ed and ed <= pe):
            after = rates_after_probation(mine, pe)
            r = rate_on(mine, pe - timedelta(days=1)) if after else rate_on(mine, pe)
            if after:
                after_on = _d(after[0]["effective_from"])
                add("probation", "ok", f"ทดลองงานถึง {dmy(pe)} → {money(_f(after[0]['daily_rate']))} ตั้งแต่ {dmy(after_on)}"
                                       + (f" (เดิม {money(_f(r['daily_rate']))})" if r else ""), [rates_go, pay])
            elif r:
                # not a probation rate on his last day of probation: since when -- a rate that started inside the probation is said with
                # its date, to be looked at (SB-KK073 11/2026: the 400 agreed for after 12/11/2026 was entered from 26/10/2026)
                since = _d(r.get("effective_from"))
                early = any(x.get("kind") == "probation" and (d := _d(x.get("effective_from"))) and since and d < since for x in mine)
                add("probation", "info", f"ทดลองงานถึง {dmy(pe)} · {money(_f(r['daily_rate']))} ตั้งแต่ {dmy(since)}"
                                         + (" (เริ่มก่อนครบทดลองงาน — ตรวจวันที่เริ่มอัตรา)" if early else " (ไม่ใช่อัตราทดลองงาน)"), [rates_go, pay],
                    look=early)
            else:
                add("probation", "carry", f"ทดลองงานถึง {dmy(pe)} — ยังไม่มีอัตราค่าแรง: ใส่ในหน้าพนักงาน", [rates_go, pay])
        # ---- a rate that changes inside his days of the period
        spans = rate_spans(mine, first, last)
        for i in range(1, len(spans)):
            v0, v, a = spans[i - 1][0], spans[i][0], spans[i][1]
            if a == after_on:
                continue                                      # said on the probation line
            if v0 is None:
                add("rate", "carry", f"ยังไม่มีอัตรา ถึง {dmy(spans[i - 1][2])} · {money(v)} ตั้งแต่ {dmy(a)}", [rates_go, pay])
            else:
                add("rate", "info", f"{money(v0)} → {money(v) if v is not None else '–'} ตั้งแต่ {dmy(a)}", [rates_go, pay])
        # ---- who starts, who leaves
        if sd and start <= sd <= end:
            r = rate_on(mine, sd)
            bits = [f"เริ่มงาน {dmy(sd)}"]
            if r:
                bits.append(f"{money(_f(r['daily_rate']))}{' (ทดลองงาน)' if r.get('kind') == 'probation' else ''}")
            if pe:
                bits.append(f"ทดลองงานถึง {dmy(pe)}")
            elif r and r.get("kind") == "probation":
                bits.append("ยังไม่ได้ใส่วันครบทดลองงาน")
            lack = [x for x in ("ยังไม่มีอัตราค่าแรง" if not r else "", "ยังไม่ได้ตั้งกลุ่มคิดเงิน" if not rule else "") if x]
            add("new", "carry" if lack else "info", " · ".join(bits + lack), [emp_go, rates_go if not r else None, pay])
        if ed and start <= ed <= end:
            o = (owes.get(pid) or {}).get("owes")
            add("left", "info", f"ลาออก วันสุดท้าย {dmy(ed)}" + (f" · {o['text']} — {o['how']}" if o else ""), [*(loan_go(o) if o else [emp_go]), pay],
                look=bool(o))
        # ---- แก่งคอย: days as a count while the rate changes -- the split needs his dates
        w = None
        if p.get("branch") in WORK_BRANCHES:
            code = (p.get("code") or "").upper()
            group = (rule or {}).get("pay_group") or ""
            w = kk_work((work or {}).get(code), (trips or {}).get(code), slips_of(p, slips), code,
                        driver=group == "KK-DRV" or (p.get("position") or "").strip() == HELPER)
            # ---- his paper still waits for ถูกแล้ว or a fix, and his pay with it (owner, 29 Dec 2026)
            wait = paper_waits(w, p, rule, first, last, start, end, len(spans) > 1)
            if wait:
                at = wait["at"]
                say = "ใบลงเวลา" if w.get("src") == "trip" else "บันทึกการทำงาน"
                press = " · กด ถูกแล้ว ถ้าตรงกับรูป" if wait["press"] and not any("กด ถูกแล้ว" in t for t in wait["why"]) else ""
                add("paper", "carry", " · ".join(wait["why"]) + press, [{"to": "check", **at, "say": say} if at else None,
                                                                                *([dict(SLIP_GO)] if SLIP_GO in (w.get("refs") or []) else []), pay],
                    at=at, press=wait["press"])
        if p.get("branch") in WORK_BRANCHES and len(spans) > 1:
            refs = (w.get("refs") or check_refs([w], "บันทึกการทำงาน")) if w else []
            if not w or w.get("blank") or w.get("days") is None:
                add("undated", "carry", "อัตราเปลี่ยนกลางงวด แต่ยังไม่มีวันทำงานจากเอกสารสิ้นเดือน", [*refs, pay])
            elif w.get("src") == "slip":                     # his checked ผลิต slip: its rows are his dates
                kd = slip_days(w, first, last)
                if kd["state"] == "ok":
                    add("undated", "ok", f"ทำงาน {num(kd['count'])} วัน ตามวันที่ในใบลงเวลา · {_split_words(kd['dated'], spans)}", [*refs, pay])
                else:
                    add("undated", "carry", slip_days_words(kd), [*refs, pay])
            else:
                kd = kk_days(w, first, last, start, end)
                if kd["state"] == "ok":
                    add("undated", "ok", f"วันหยุด {kd['said']} → ทำงาน {num(kd['count'])} วัน ตรงกับกระดาษ · {_split_words(kd['dated'], spans)}",
                        [*refs, pay])
                elif kd["state"] == "mismatch":
                    add("undated", "carry", kk_days_words(kd), [*refs, pay])
                elif kd["state"] == "over":
                    add("undated", "carry", kk_over_words(kd), [*refs, pay])
                else:
                    add("undated", "carry", f"วันทำงานเป็นจำนวน ({num(w['days'])} วัน) — ใส่ วันหยุด ใน{kk_paper(w)}", [*refs, pay])
        if lines:
            by_branch.setdefault(p.get("branch") or "", []).extend(lines)
    for b in sorted(by_branch, key=lambda b: (BRANCHES.index(b) if b in BRANCHES else 9, b)):
        lines = sorted(by_branch[b], key=lambda x: (WATCH_ORDER.index(x["kind"]), 0 if x["state"] == "carry" else 1 if x["look"] else 2, x["code"]))
        counts = {k: sum(1 for x in lines if x["kind"] == k) for k in WATCH_ORDER}
        amber = sum(1 for x in lines if x["state"] == "carry")
        look = sum(1 for x in lines if x["look"] and x["state"] != "carry")
        out["branches"].append({"branch": b, "lines": lines, "counts": counts, "amber": amber, "look": look})
        out["amber"] += amber
        out["look"] += look
    return out


def watch_file(row: dict, preview: dict, work_pages: Optional[dict] = None) -> Optional[tuple]:
    """(month, branches) when the drop box's check page shows ต้องตรวจก่อนสรุปเงินเดือน for this file: a branch's file of a month,
    read or booked, and the month-end half -- or one with per-person work / advance tables (work_pages: app/payroll.py
    work_pages_view's answer). None otherwise. Pure."""
    preview = preview if isinstance(preview, dict) else {}
    month = str(row.get("month") or preview.get("month") or "")
    branches = [b for b in (row.get("branches") or ([preview["branch"]] if preview.get("branch") else [])) if b]
    if not work_file({**row, "preview": preview}) or not re.fullmatch(r"20\d\d-(0[1-9]|1[0-2])", month) or not branches:
        return None
    tables = bool(work_pages) or any(isinstance(x, dict) and x.get("page_kind") in WORK_PAGES and (x.get("advance_rows") or x.get("work_rows"))
                                     for x in preview.get("ai_pages") or [])
    if (row.get("half") or preview.get("half")) != "end" and not tables:
        return None
    return month, branches


def watch_rows(employees: list[dict], rates: dict, rules: dict, start: date, end: date, work: dict, trips: dict, slips: Optional[dict]) -> dict:
    """For the rows of the check page: {code: {"src": the paper that pays him ("trip" | "slip" | "table"), "press": his paper still asks for
    ถูกแล้ว about its reading, "first", "last": his days of the period (his days off are taken from them), "split": his rate changes
    inside it, so ถูกแล้ว cannot stand for the dates}}. Pure."""
    out: dict = {}
    people, _hq = roster(employees, start, end)
    for p in people:
        code = (p.get("code") or "").upper()
        if p.get("branch") not in WORK_BRANCHES or p["left_before"] or p["first"] > p["last"] or (code not in work and code not in trips):
            continue
        group = (rules.get(p["id"]) or {}).get("pay_group") or ""
        w = kk_work(work.get(code), trips.get(code), slips_of(p, slips), code, driver=group == "KK-DRV" or (p.get("position") or "").strip() == HELPER)
        if w:
            split = len(rate_spans(rates.get(p["id"], []), p["first"], p["last"])) > 1
            wait = paper_waits(w, p, rules.get(p["id"]), p["first"], p["last"], start, end, split)
            out[code] = {"src": w.get("src") or "table", "press": bool(wait and wait["press"]), "first": p["first"].isoformat(),
                         "last": p["last"].isoformat(), "split": split}
    return out


def file_watch(row: dict, preview: dict, work_pages: Optional[dict] = None) -> Optional[dict]:
    """GET of the drop box's check page (app/inbox.py get; reads only): ต้องตรวจก่อนสรุปเงินเดือน for the branches of the file opened
    (watch_file), from the people, their rates and pay groups and the month's read scans with their pages and the owner's saved fixes
    (five light reads side by side) -- month_watch over the same papers as the pay page (_read "advance_files"), so a line is the pay
    page's line whichever of the month's files is open (review, 29 Nov 2026: a file's own rows alone kept SB-KK073's "needs dates"
    amber for good on the mid-month list, and on a summary filed apart from the trip sheets). The file opened is among them even
    when its month is only in its preview. Every branch of the file is listed, with no line when nothing changes. None: not such a
    file, or the people / rates could not be read (the check page then shows nothing); the scans unreadable: this file's own."""
    from app import supabase
    got = watch_file(row, preview, work_pages)
    if not got:
        return None
    month, branches = got
    start, end = period_bounds(month)

    def scans():
        try:
            return supabase.select_all("inbox_files", {"select": SELECTS["advance_files"], "month": f"eq.{month}", "kind": "eq.scan",
                                                       "status": f"in.({','.join(WORK_STATUSES)})", "order": "uploaded_at.desc,id.asc"})
        except (supabase.SupabaseError, httpx.HTTPError):
            logger.exception("payroll watch: scans")
            return None

    def slips():                                              # who is paid from a checked ผลิต slip has no paper to wait for here
        try:
            from app import timeslip
            return {"got": timeslip.slips_for(month, SLIP_BRANCH)} if SLIP_BRANCH in branches else {}
        except Exception:                                     # noqa: BLE001 -- as the pay page: said on the row, never the whole panel
            logger.exception("payroll watch: slips")
            return None
    try:
        employees, rate_rows, rule_rows, files, slip_rows = supabase.parallel(
            lambda: supabase.select_all("employees", {"select": SELECTS["employees"], "order": "code.asc,id.asc"}),
            lambda: supabase.select_all("employee_rates", {"select": SELECTS["employee_rates"], "order": "effective_from.desc,id.asc"}),
            lambda: supabase.select_all("employee_pay_rules", {"select": "employee_id,pay_group,bonus", "order": "employee_id.asc"}),
            scans, slips)
    except (supabase.SupabaseError, httpx.HTTPError):
        logger.exception("payroll watch")
        return None
    rates: dict = {}
    for r in rate_rows or []:
        rates.setdefault(r.get("employee_id"), []).append(r)
    rules = {r["employee_id"]: r for r in rule_rows or [] if r.get("employee_id")}
    le = preview.get("line_edits") if isinstance(preview.get("line_edits"), dict) else {}
    f = {"id": row.get("id"), "file_name": row.get("file_name") or "", "status": row.get("status"), "half": row.get("half") or preview.get("half"),
         "branches": branches, "uploaded_at": row.get("uploaded_at"), "pages": [x for x in preview.get("ai_pages") or [] if isinstance(x, dict)],
         "work_edits": le.get("work") if isinstance(le.get("work"), dict) else {}, "papers": bool(preview.get("papers"))}
    papers = [x for x in files or [] if isinstance(x, dict) and x.get("id") != f["id"]] + [f]
    got_slips, work, trips = slip_records(slip_rows), work_records(papers), kk_match(trip_records(papers), employees or [])["by_code"]
    w = month_watch(employees or [], rates, rules, start, end, work, trips, got_slips)
    # the ผลิต slip of everyone on the summary who hands one in (kk_work: not a driver / เด็กรถ), for the line under his row
    w["people"] = watch_rows(employees or [], rates, rules, start, end, work, trips, got_slips)
    w["slips"] = {code: x for e in employees or [] if (code := (e.get("code") or "").upper()) in work
                  and (rules.get(e["id"]) or {}).get("pay_group") != "KK-DRV" and slips_of(e, got_slips) and (x := slip_beside(code, got_slips))}
    have = {b["branch"]: b for b in w["branches"]}
    w["branches"] = [have.get(b) or {"branch": b, "lines": [], "counts": {k: 0 for k in WATCH_ORDER}, "amber": 0, "look": 0} for b in branches]
    w["amber"] = sum(b["amber"] for b in w["branches"])
    w["look"] = sum(b.get("look", 0) for b in w["branches"])
    return {**w, "month": month, "file": f["id"]}


def frame(month: str, today: date) -> dict:
    start, end = period_bounds(month)
    return {"month": month, "start": start.isoformat(), "end": end.isoformat(), "days": (end - start).days + 1, "closed": today > end, "months": months(today)}


def build(src: dict, month: str, today: date) -> dict:
    """The checklist of one pay month from plain rows. src = the tables' rows by name (see _read); a value of None = that source
    could not be read (it is named in src["failed"], and whoever needs it shows as missing)."""
    from app import payroll_money as pm                      # it imports this module: taken here, once both are loaded
    start, end = period_bounds(month)
    upto = min(end, today - timedelta(days=1))               # a running month is only expected up to yesterday (before `start` on its first day)
    employees = src["employees"]
    by_id = {e["id"]: e for e in employees}
    by_code = {(e.get("code") or "").upper(): e["id"] for e in employees}

    tail: dict = {}                                                   # HQ's pay rows per person (by id, else by code)
    for r in src.get("pay_tail") or []:
        pid = r.get("employee_id") or by_code.get((r.get("code") or "").upper())
        if pid:
            tail.setdefault(pid, []).append(r)
    owed = {pid: o for pid, rows in tail.items() if (o := savings_owed(rows))}
    # ส่งออกแล้ว (owner, 29 Nov 2026: "an export button with status telling me to clear undone items first"): the figures of each form
    # as they were exported, months before this one, per person. An exported month's สะสมยกไป is the savings balance from then on -- a
    # leaver's owed savings too, once it is later than HQ's last printed one (someone paid back in an exported month is owed nothing
    # and is not listed again). Only the lines of a form whose export is recorded count (a line is written before its record). The
    # line of someone whose branch was set aside (แก่งคอย) is information only -- it is in no count, no fingerprint -- so it is never
    # read back as a balance: HQ's own sheet keeps those (review, 29 Nov 2026). Someone whose own pay the owner held (pay_hold) is
    # different: his figures were final and nobody else keeps them, so his balance does carry over.
    own_hold = {r["employee_id"]: r for r in src.get("rules") or [] if r.get("pay_hold")}
    closings = src.get("closings", [])
    exports = exported_forms(closings)
    closed_lines: dict = {}
    for r in src.get("closing_lines") or [] if isinstance(src.get("closing_lines"), list) else []:
        pid = r.get("employee_id") or by_code.get((r.get("code") or "").upper())
        done = exports.get(r.get("month")) or {}
        aside = r.get("held") and not hold_on(own_hold.get(pid), str(r["month"]))
        if pid and not aside and (r.get("form") in done or (not r.get("form") and done)) and str(r["month"]) < month:
            closed_lines.setdefault(pid, []).append(r)
    for pid, got in closed_lines.items():
        c = max(got, key=lambda r: str(r["month"]))
        o = owed.get(pid)
        bal, state, why = pm.closed_balance(c)              # a figure not final when the month closed is never a 0 (review, 29 Nov 2026)
        if bal is not None and (o is None or str(c["month"]) >= str(o["month"])):
            owed[pid] = {"balance": bal, "month": c["month"], "refunded": bal <= 0 and _f(c.get("refund")) > 0, "unsure": False, "last": c["month"],
                         "said": "" if state == "ok" else why, "from": "closed"}
    rules = {r["employee_id"]: r for r in src.get("rules") or []}
    refund_by = {pid: d for pid, r in rules.items() if (d := refund_decision(r, month))}       # the owner's ticks on leavers' savings
    people, hq_paid = roster(employees, start, end, owed, {pid for pid, d in refund_by.items() if settled(d)})

    rates = None
    if src.get("rates") is not None:
        rates = {}
        for r in src["rates"]:
            rates.setdefault(r["employee_id"], []).append(r)
    route = None
    if src.get("route") is not None:
        route = {}
        for r in src["route"]:
            route.setdefault(r["employee_id"], []).append(r)
    scans: dict = {}                                                  # person -> the dates of the period with a scan
    scan_count: dict = {}
    for r in src.get("punches") or []:
        d = _d(r.get("punched_at"))
        if d and start <= d <= end:
            scans.setdefault(r["employee_id"], set()).add(d)
            scan_count[r["employee_id"]] = scan_count.get(r["employee_id"], 0) + 1
    fines = fines_of(src.get("penalties"), month, start, end)
    # HQ's sheets: this month's own rows (HQ already worked the month out), and per person the LATEST row before it -- the stand-in.
    # HQ's sheet of the month before may never come (IceBox is taking the calculation over), so an older one is used and named.
    sheets = src.get("pay_prev")
    own, own_code, prev, prev_code = {}, {}, {}, {}
    for r in sorted(sheets or [], key=lambda r: str(r.get("month") or "")):          # oldest first: a later row replaces an earlier one
        m, code = str(r.get("month") or ""), (r.get("code") or "").upper()
        if not m or m > month:
            continue
        by_person, by_its_code = (own, own_code) if m == month else (prev, prev_code)
        if r.get("employee_id"):
            by_person[r["employee_id"]] = r
        by_its_code[code] = r
    before = [str(r["month"]) for r in sheets or [] if r.get("month") and str(r["month"]) < month]
    sheet = max(before) if before else None
    sso_list = next((r.get("sso_source") for r in (rules or {}).values()            # the สปส.1-10 list in use (never the owner's own fix)
                     if r and r.get("sso_source") and not str(r["sso_source"]).startswith(SSO_BY_OWNER)), None)
    ctx = {"month": month, "start": start, "end": end, "upto": upto, "rules": rules, "sso_list": sso_list, "rates": rates, "route": route, "scans": scans, "scan_count": scan_count, "fines": fines, "owed": owed,
           "refund_by": refund_by, "tail_failed": "pay_tail" in src and src["pay_tail"] is None,
           # the mid-month advance lists read from the drop box: who drew what (None = that read failed; a caller that never asked has none)
           "advance": advance_view(src.get("advance_files", []), employees),
           # the เบิกกลางเดือน sheets that count (sheet_amounts; owner, 7 / 8 Dec 2026): {} = none, or schema_v112.sql not run, or a
           # caller that never asked; None = that read failed (named in "failed", which holds the export)
           "adv_sheets": None if "advance_sheets" in src and src["advance_sheets"] is None
                         else src["advance_sheets"] if isinstance(src.get("advance_sheets"), dict) else {},
           "work": work_records(src.get("advance_files")),
           # แก่งคอย's checked ผลิต slips (the ใบลงเวลา page): the days and OT of everyone not on a trip sheet (owner, 27 Dec 2026)
           "kk_slip": slip_records(src["kk_slips"]) if "kk_slips" in src else slip_records({}),
           # the drivers' trip sheets (ใบลงเวลา): the main source of a แก่งคอย driver's days and ค่าเที่ยว (owner, 29 Nov 2026), by person
           **(lambda m: {"trip": m["by_code"], "trip_unmatched": m["unmatched"]})(kk_match(trip_records(src.get("advance_files")), employees)),
           "split": {r["employee_id"] for r in src.get("split") or [] if r.get("money_split")},
           "own": own, "own_code": own_code, "prev": prev, "prev_code": prev_code, "prev_failed": sheets is None,
           "sheet": sheet, "sheet_people": before.count(sheet) if sheet else 0,
           "hq_done": max(len(own_code), sum(1 for r in src.get("pay_tail") or [] if r.get("month") == month)),
           "advance_in": doc_pages(src.get("docs"), "advance"), "papers_in": doc_pages(src.get("docs"), "endmonth"),
           "loans": loan_dues(src["loans"], src["loan_entries"], month) if src.get("loans") is not None and src.get("loan_entries") is not None else {},
           "trips": src.get("trips"), "card": card_fuel_view(src["card_fuel"]) if src.get("card_fuel") is not None else None,
           "cash": cash_fuel_view(src["cash_fuel"]) if src.get("cash_fuel") is not None else None,
           "trucks": trucks_by_driver(src.get("drivers") or [], src.get("vehicles") or []),
           "unknown": unknown_codes(src.get("uploads"), employees, start, end), "base_rate": {}, "off_rule": set(),
           # เวลาทำงาน: the attendance page's own month, worked out once for the run ({} for a caller that never asked, None = not readable)
           "attendance": ({} if "attendance_reviews" not in src else None if src.get("attendance_reviews") is None or src.get("punches") is None
                          else attendance_month(month, employees, src["punches"], src["attendance_reviews"], (src.get("line") or {}).get("sessions") or {})),
           "att_open": {}, "att_used": set(),
           # the ตรวจสแกน decisions as saved, by person: what comes off a แก่งคอย slip's days (slip_cut). {} never asked, None not readable
           "att_reviews": ({} if "attendance_reviews" not in src else None if src.get("attendance_reviews") is None
                           else _by_person(src["attendance_reviews"])),
           # the timetable's เด็กรถ switches by person (truck_auto): no column yet (schema_v101.sql) = every month typed in the box is the
           # box's (as attendance_truck.box_only); None = not read: the วันออกรถ cell reads the box alone
           "truck_plant": ({r["employee_id"]: r.get("truck_plant") for r in src["truck_plant"]} if isinstance(src.get("truck_plant"), list)
                           else {pid: ({m: {"no": [], "box": True} for m in r["truck_days"]} if isinstance(r.get("truck_days"), dict) else None)
                                 for pid, r in rules.items() if r} if src.get("truck_plant") == ABSENT else None),
           "hold_ids": {p["id"] for p in people if not p["left_before"] and (held(p.get("branch")) or hold_on(rules.get(p["id"]), month))}}
    # สะสมยกมา of everyone on the list: one figure for the page, the savings cap and a leaver's คืนสะสม (payroll_money.savings_bf)
    # the months each of HQ's sheets is in (drivers / factory / kk -- review, 29 Nov 2026: by HQ's sheet, not by branch, as สระบุรี has two):
    # a month of HIS sheet without a row of his did not pay him (savings_bf, SB-KK061)
    sheet_months = pm.sheet_months(src.get("pay_tail") or [], by_id, by_code, rules)
    ctx["save_bf"] = {p["id"]: pm.savings_bf(month, closed_lines.get(p["id"], []), tail.get(p["id"], []), p, failed=ctx["tail_failed"] or ctx["prev_failed"],
                                             sheets=sheet_months.get(pm.sheet_of(p, rules.get(p["id"])), set()))
                      for p in people}
    # the last day the สระบุรี scans reach: days from เวลาทำงาน are only whole when the file covers the period up to yesterday
    ctx["att_through"] = max((d for pid, ds in scans.items() if (by_id.get(pid) or {}).get("branch") == ATT_BRANCH for d in ds), default=None)
    # ใบลงเวลา (owner, 7 Dec 2026): a note on the days cell and one decision line, never the money nor the export (slip_notes)
    ctx["slip"] = slip_notes(month, src.get("timeslip"), ctx["attendance"], employees, src.get("rules"), src.get("closings"), src.get("uploads"))
    # every route driver's own days first: a helper's days follow his driver's. early = nothing is expected of him yet.
    ctx["route_own"] = {}
    # whoever has a figure on ยอดขายรายวัน in the period (a สำรองขับ row counts too); None = not loaded, so nobody is let off
    ctx["sold"] = None if route is None else {pid for pid, days in route.items() if any(r.get("spare") or r.get("qty") or r.get("money") is not None
                                                                                       for r in days if start <= (_d(r.get("day")) or date.min) <= end)}
    for p in people:
        rule = rules.get(p["id"]) or {}
        if route is not None and not p["left_before"] and on_route(p, rule) and p["first"] <= p["last"]:
            stop = min(x for x in (p["last"], upto, _d(rule.get("route_until"))) if x)
            ctx["route_own"][p["id"]] = {**route_calc(route.get(p["id"], []), p["first"], stop), "who": who(by_id[p["id"]]), "early": stop < p["first"]}

    rows = [build_person(p, ctx) for p in people]
    # ---- the money (owner, 29 Nov 2026: "i want this page to have full details"): each person's, per form, from the cells just built
    ledger = pm.loan_ledger(src.get("loans"), src.get("loan_entries"), ctx["loans"], month, end)
    for p in rows:
        rule = rules.get(p["id"])
        paid_by = (rule or {}).get("paid_by")
        if p.get("_hq"):                                     # HQ worked this month out itself: what HQ paid, as it is
            p["money"] = pm.hq_money(p, p["_hq"][0], p["_hq"][1], paid_by)
        else:
            owe = None if ledger is None else ledger.get(p["id"], {"bf": 0.0, "cf": 0.0, "state": "ok", "why": ""})
            p["money"] = pm.person_money(p, rule, {"start": start, "end": end, "bf": ctx["save_bf"].get(p["id"]), "owe": owe, "paid_by": paid_by,
                                                   "bonus_off": p.get("_bonus_off")})
        # leaving, and a loan will still be owed after this pay: said, never taken (owner, 29 Dec 2026)
        p["owes"] = pm.leaver_owes(p, src.get("loans"), src.get("loan_entries"), ctx["loans"], month, end)
        p["wage_facts"] = wage_facts(p, rule, rates.get(p["id"], []) if rates else [], start, end, today)
        for k in [k for k in p if k.startswith("_")]:        # what only the money needed: never in the answer
            del p[k]
    paid = [p for p in rows if p["status"]["key"] != "left_before"]              # everyone being paid this month
    worked = [p for p in paid if not p["hold"]]                                  # the headline counts them, less a branch that is set aside
    n = {s: sum(1 for p in worked if p["state"] == s) for s in ("ok", "carry", "miss")}
    trucks = fuel_trucks(rows)
    sources = {"fuel": f"{TITLES_SOURCE['fuel']} ({trucks} คัน)"} if trucks else {}
    said_adv = " · ".join(x for x in (sheet_source(ctx["adv_sheets"]), advance_source(ctx["advance"])) if x)
    if said_adv and not ctx["hq_done"]:
        sources["advance"] = said_adv
    # savings owed to someone who left are money to pay back: counted whatever is set aside, and the line says whose are among them
    for b in HOLD_BRANCHES:
        gone = sum(1 for p in rows if p["branch"] == b and p["cells"]["refund"]["state"] != "na" and not p["hold"])
        if gone:
            sources["refund"] = sources.get("refund", TITLES_SOURCE["refund"]) + f" · รวมคนที่ลาออกของ{b} {gone} คน (เงินที่ต้องคืน ไม่ได้พักไว้)"
    if not ctx["hq_done"] and no_bonus_words(rows):
        sources["nobonus"] = TITLES_SOURCE["nobonus"] + " · " + no_bonus_words(rows)
    hq = hq_months(src, rows)                                  # per form: HQ's months of it (its สะสมยกไป is final)
    return {"ready": True, **frame(month, today), "hq_done": ctx["hq_done"], "hold_branches": list(HOLD_BRANCHES),
            "summary": {"people": len(worked), **n, "hq_paid": hq_paid, "worked": len(worked), "left_before": len(rows) - len(paid), "hold": len(paid) - len(worked)},
            "rules": build_rules(rows, ctx), "group_numbers": group_numbers(rows, ctx), "savings_usual": savings_usual(rows),
            "files": build_files(rows, src, ctx, month), "kinds": build_kinds(rows, kind_notes(ctx), sources),
            "columns": [{"key": k[0], "label": k[1], "short": k[2]} for k in KINDS], "people": rows,
            "advance_unmatched": advance_unmatched(ctx["advance"], rows, employees) if not ctx["hq_done"] else [],
            "decisions": build_decisions(rows, ctx), "failed": list(src.get("failed") or []),
            # ต้องตรวจก่อนสรุปเงินเดือน (owner, 29 Nov 2026): what changes inside the period, per branch
            "watch": month_watch(employees, rates, rules, start, end, ctx["work"], ctx["trip"], ctx["kk_slip"],
                                 [p for p in rows if p["owes"]]),
            # the money: the pay forms (สระบุรี's two, แก่งคอย's one) with their columns and totals, and per form whether it may be
            # exported (export_status)
            "money_columns": pm.columns(), "forms": pm.forms(rows),
            "export": {f: export_status(month, today, f, rows, closings, ctx["hq_done"], hq[f], list(src.get("failed") or []),
                                        v103=has_forms(src.get("pay_forms"), f))
                       for f in pm.FORMS}}


def has_forms(rows, form: str) -> bool:
    """May this form's export be recorded (pay_closing_lines.form takes it)? drv / fac always (schema_v99); kk once schema_v103.sql is
    in -- its pay_forms table lists kk. Not read by the caller (no "pay_forms" in src): taken as there; ABSENT: not there."""
    from app import payroll_money as pm
    if form not in pm.NEEDS_V103 or rows is None:
        return True
    return isinstance(rows, list) and any(isinstance(r, dict) and r.get("form") == form for r in rows)


def hq_months(src: dict, rows: list[dict]) -> dict:
    """{form: the pay months HQ worked out itself for that form} -- a row of its sheets is in for someone on that form (review, 29 Nov
    2026: HQ's drivers' sheet in and its workers' sheet not is NOT a workers' month of HQ's). A row is put on a form by the person it
    is of, as the page has him now (his id, else his code); a row of nobody on the page today is on no form."""
    form_by: dict = {}
    for p in rows:
        f = (p.get("money") or {}).get("form")
        if f:
            form_by[str(p["id"])] = f
            if p.get("code"):
                form_by.setdefault((p.get("code") or "").upper(), f)
    from app import payroll_money as pm
    out: dict = {f: set() for f in pm.FORMS}
    for r in (src.get("pay_tail") or []) + (src.get("pay_prev") or []):
        f = form_by.get(str(r.get("employee_id") or "")) or form_by.get((r.get("code") or "").upper())
        if r.get("month") and f in out:
            out[f].add(str(r["month"]))
    return out


TH = timezone(timedelta(hours=7))


def dmy_hm(at) -> str:
    """An ISO time (UTC or with its offset) as Thai time, DD/MM/YYYY HH:MM ("" when it is not one)."""
    try:
        x = datetime.fromisoformat(str(at).replace("Z", "+00:00"))
    except ValueError:
        return ""
    x = (x if x.tzinfo else x.replace(tzinfo=timezone.utc)).astimezone(TH)
    return f"{x.day:02d}/{x.month:02d}/{x.year} {x.hour:02d}:{x.minute:02d}"


def exported_forms(closings) -> dict:
    """{month: {form: {at, by, fingerprint, people}}}: each form's latest recorded export (pay_closings, app/payroll_close.py). A row
    with status closed is a month with an export; its forms are answer.exports (a row from before 29 Nov 2026's change, without them,
    counts for both forms, with its one fingerprint). Not a list (not read, no table): nothing exported."""
    out: dict = {}
    for h in closings if isinstance(closings, list) else []:
        if not isinstance(h, dict) or h.get("status") != "closed" or not h.get("month"):
            continue
        ex = h.get("exports")
        if isinstance(ex, dict) and ex:
            out[h["month"]] = {f: dict(v) for f, v in ex.items() if isinstance(v, dict)}
        else:
            one = {"at": h.get("closed_at"), "by": h.get("closed_by") or "", "fingerprint": h.get("fingerprint") or ""}
            out[h["month"]] = {f: dict(one) for f in ("drv", "fac")}
    return out


def export_status(month: str, today: date, form: str, rows: list[dict], closings, hq_done: int, hq: set, failed: list, v103: bool = True) -> dict:
    """May the owner download this form of the month as the final file (owner, 29 Nov 2026: "i think it should wait til everything is
    ready? but like i think ปิดงวด sounds like i wont be able to fix anything. I think an export button with status telling me to clear
    undone items first would be more appropriate??")? Pure; the page shows it and POST /api/payroll/export checks the very same answer.
    {form, label, hq, ok, fingerprint, tabs, undone: [...], n, exported, changed, button, say[, need]}; tabs = the workbook's tabs
    (payroll_export.tabs: HQ's papers only for the ways someone of the form is paid).
    undone, in the order to clear them: the month's own blockers -- the period has not ended, a source could not be read, the month
    before is neither exported (this form) nor HQ's (its สะสมยกไป is this month's สะสมยกมา: a stand-in until then) -- then every person
    of the form counted (แก่งคอย, set aside, is in no list, no total and no export) whose figures are not final: รับสุทธิติดลบ, not
    final, a stand-in (a person is final only once his สะสม / ค้าง ยกมา and ยกไป are too: next month starts from them). Ready = nothing
    undone. A form of a month HQ worked out itself (HQ's sheet of THIS form is in: someone of it is paid as HQ's sheet says -- review,
    29 Nov 2026: HQ's drivers' sheet in is not the workers' month too): its figures are HQ's, the download is a copy of HQ's month and
    records nothing (hq True, ok True); anyone of it HQ's sheet does not have and whose figures are not final is in notes (the copy
    says so; nothing to clear: the month is HQ's). hq = the months HQ worked out for this form. exported = the latest recorded export
    of this form (when, by whom, its fingerprint); changed = the figures are not the ones exported any more. v103 = False: the form
    is แก่งคอย's and schema_v103.sql is not in (its export cannot be recorded): undone, need schema_v103.sql.
    The forms are per branch (owner, 29 Nov 2026): an export recorded under drv before แก่งคอย was counted (its people held there) is
    the สระบุรี drivers' form's own record -- its fingerprint is of the people counted in it, so any other set of people or figures
    reads "มีการแก้หลังส่งออก"."""
    from app import payroll_money as pm
    label = pm.FORMS[form]
    every = [p for p in rows if p.get("money") and p["money"]["form"] == form]
    mine = [p for p in every if not p.get("hold")]
    fp = pm.fingerprint(mine)
    from app import payroll_export as px                      # (late: payroll_export reads this module)
    # every tab the download holds (review, 29 Nov 2026: the card listed รับสด for drivers none of whom is paid in cash)
    base = {"form": form, "label": label, "fingerprint": fp, "people": len(mine), "tabs": px.tabs(form, mine)}
    if hq_done and (not every or any(p["money"].get("source") == "hq" for p in every)):
        notes = pm.undone_people([p for p in mine if p["money"].get("source") != "hq"])
        say = f"งวด {my(month)} HQ คิดเงินเดือนแล้ว — ไฟล์เป็นสำเนาตามใบ HQ (ไม่บันทึกการส่งออก)"
        if notes:
            say += f" · {len(notes):,} คนไม่อยู่ในใบ HQ ตัวเลขยังไม่ครบ"
        return {**base, "hq": True, "ok": True, "undone": [], "notes": notes, "n": 0, "exported": None, "changed": False,
                "button": f"ดาวน์โหลด Excel {label}", "say": say}
    undone: list[dict] = []
    need = None
    if closings == ABSENT:
        need = NEEDS_CLOSE
        undone.append({"kind": "schema", "why": f"ต้องรันไฟล์ {NEEDS_CLOSE} ใน Supabase ก่อน"})
    elif not v103:
        need = NEEDS_KK
        undone.append({"kind": "schema", "why": NEED_KK_WORDS})
    end = period_bounds(month)[1]
    if today <= end:
        undone.append({"kind": "period", "why": f"งวดยังไม่จบ (ถึง {dmy(end)})"})
    for f in failed or []:
        undone.append({"kind": "failed", "why": f"โหลดไม่สำเร็จ: {f} — กดโหลดใหม่"})
    exports = exported_forms(closings)
    before = add_month(month, -1)
    if before not in hq and form not in (exports.get(before) or {}):
        undone.append({"kind": "prev", "month": before,                 # the page links "งวด MM/YYYY" itself, then this
                       "why": f"ยังไม่ได้ส่งออก ({label}) — สะสมยกมาของงวดนี้ยังเป็นค่าแทน"})
    undone += pm.undone_people(mine)
    had = (exports.get(month) or {}).get(form)
    exported = None
    if had:
        exported = {"at": had.get("at"), "at_th": dmy_hm(had.get("at")), "by": had.get("by") or "", "fingerprint": had.get("fingerprint") or ""}
    changed = bool(exported and exported["fingerprint"] != fp)
    ok = not undone
    n = len(undone)
    if exported:
        say = f"ส่งออกแล้ว {exported['at_th']}".strip()
        if changed:                                   # "ดาวน์โหลดใหม่" only when the button is on (review, 29 Nov 2026)
            say += " — มีการแก้หลังส่งออก" + (" ดาวน์โหลดใหม่" if ok else "")
        elif exported["by"]:
            say += f" โดย {exported['by']}"
    else:
        say = "พร้อมแล้ว — ยังไม่ได้ส่งออก" if ok else "ยังไม่ได้ส่งออก"     # owner, 29 Nov 2026: "can i get a พร้อมแล้ว status"
    if not ok:
        say += f" · ยังส่งออกไม่ได้ — เคลียร์ {n:,} รายการก่อน"
    out = {**base, "hq": False, "ok": ok, "undone": undone, "notes": [], "n": n, "exported": exported, "changed": changed,
           # leavers who will still owe on a loan after this pay: said beside the button, nothing to clear (owner, 29 Dec 2026)
           "owes": [{"kind": "person", "id": p["id"], "code": p.get("code") or "", "who": who(p), "state": "carry",
                     "why": p["owes"]["text"]} for p in mine if p.get("owes")],
           "button": f"ดาวน์โหลด Excel {label}" if ok else f"ยังส่งออกไม่ได้ — เคลียร์ {n:,} รายการก่อน", "say": say}
    if need:
        out["need"] = need
    return out


# --------------------------------------------------------------------------------------------- the database (reads only)
_probe = {"at": 0.0, "ok": False}


def has_v93() -> bool:
    """Is employee_pay_rules there? Only "no such table" answers False (kept 30 s): any other failure is raised, so a hiccup of the
    database reads as "could not load", never as an instruction to run a schema file that is already in."""
    from app import supabase
    now = time.time()
    if now - _probe["at"] < 30:
        return _probe["ok"]
    try:
        supabase.select("employee_pay_rules", {"select": "employee_id", "limit": "1"})
        ok = True
    except supabase.SupabaseError as exc:
        if not any(x in str(exc) for x in NO_TABLE):
            raise
        ok = False
    _probe.update(at=now, ok=ok)
    return ok


def counts_for_pay(head: dict) -> bool:
    """A เบิกกลางเดือน sheet the pay page uses: the drivers' sheet as it stands -- every driver is ticked for him, the bookkeeper fixes it
    through the month and does not confirm it (owner, 7 Dec 2026: "they dont have to confirm") -- and แก่งคอย's the same way (owner,
    8 Dec 2026); the FOH sheet only once confirmed (its amounts come from a scan she checks first)."""
    return head.get("form") in SHEET_AS_IS or head.get("status") == "confirmed"


def advance_sheets(month: str):
    """The เบิกกลางเดือน sheets the pay page uses for a pay month (counts_for_pay), each of its own form's branch, as sheet_amounts gives
    them ({} = none). A FOH draft, or a FOH sheet the owner reopened, is no source. ABSENT: schema_v112.sql not run yet (no table) --
    nothing changes. Read here, with the columns named, rather than through app/advances.py: the pay page needs the amounts only."""
    from app import supabase
    try:
        heads = supabase.select_all("advance_sheets", {"select": SELECTS["advance_sheets"], "month": f"eq.{month}",
                                                       "branch": f"in.({','.join(dict.fromkeys(SHEET_BRANCHES.values()))})", "order": "id.asc"})
        heads = [h for h in heads or [] if h.get("form") in SHEET_FORMS and h.get("branch") == SHEET_BRANCHES[h["form"]] and counts_for_pay(h)]
        ask = {"sheet_id": f"in.({','.join(str(h['id']) for h in heads)})", "order": "sheet_id.asc,id.asc"}
        try:
            rows = supabase.select_all("advance_rows", {"select": SELECTS["advance_rows"], **ask}) if heads else []
        except supabase.SupabaseError as exc:
            if not any(x in str(exc) for x in NO_COLUMN):
                raise
            rows = supabase.select_all("advance_rows", {"select": SELECTS["advance_rows_v112"], **ask})
    except supabase.SupabaseError as exc:
        if any(x in str(exc) for x in NO_TABLE):
            return ABSENT
        raise
    return sheet_amounts(heads, rows)


def _read(month: str) -> dict:
    """Every source of one pay month, read side by side. Only the people list is required; any other source that fails (an error
    answer or a timeout) is None and named in "failed"."""
    from app import supabase
    start, end = period_bounds(month)
    s, e = start.isoformat(), end.isoformat()
    # the scans in slices of 8 days, over the window the attendance page reads (app/attendance.py _load_month): the earlier weeks teach it
    # each worker's usual start, and a night shift of the 25th ends on the 26th -- the same scans give the same shifts and flags the owner
    # decided on. Only the period's own dates count as scans (build).
    a0, a1 = start - timedelta(days=att_rules.USUAL_DAYS), end + timedelta(days=3)
    cut = [a0 + timedelta(days=i) for i in range(0, (a1 - a0).days, 8)] + [a1]
    back = add_month(month, -LOOK_BACK)                      # HQ's sheets: the last months whole, everything older only for the savings

    def line_rows() -> dict:
        from app import line_shift
        try:
            return {"sessions": line_shift.load(start, end), "error": False}
        except Exception:                                    # noqa: BLE001 -- never the reason a month cannot be read or exported
            logger.exception("payroll checklist: LINE sessions")
            return {"sessions": {}, "error": True}

    def slip_rows() -> dict:
        # the checked ใบลงเวลา (app/timeslip.py): a note only -- it never fails the read (owner, 7 Dec 2026: never holds the export)
        from app import timeslip
        try:
            return {"got": timeslip.slips_for(month)}
        except Exception:                                    # noqa: BLE001
            logger.exception("payroll checklist: time slips")
            return {"error": True}

    def kk_slip_rows() -> dict:
        # แก่งคอย's checked ผลิต slips: their days and OT are PAID (owner, 27 Dec 2026), so unlike the note above a failed read is a
        # failure -- named in "failed", which holds the export
        from app import timeslip
        return {"got": timeslip.slips_for(month, SLIP_BRANCH)}

    def rules_rows() -> list:
        # the newest columns first; a schema file not run yet (v150: pay_hold, v147: no_work, v102: savings_refund_note, v99: bonus_off, v96: paid_by, v98: the owner's
        # settings) falls back to
        # the columns before it, and what it would carry waits
        tiers = ("employee_pay_rules", "employee_pay_rules_v147", "employee_pay_rules_v102", "employee_pay_rules_v99", "employee_pay_rules_v96", "employee_pay_rules_v98", "employee_pay_rules_v94")
        for i, key in enumerate(tiers):
            try:
                return supabase.select_all("employee_pay_rules", {"select": SELECTS[key], "order": "employee_id.asc"})
            except supabase.SupabaseError as exc:
                if i == len(tiers) - 1 or not any(x in str(exc) for x in NO_COLUMN):
                    raise
                logger.warning("payroll checklist: employee_pay_rules lacks the columns of %s", key)
        return []

    def closing_rows(table: str, params: dict) -> Callable[[], object]:
        """The export record's tables (schema_v99.sql): no table yet = ABSENT (nothing exported; the status says to run the file)."""
        def run():
            try:
                return supabase.select_all(table, params)
            except supabase.SupabaseError as exc:
                if any(x in str(exc) for x in NO_TABLE):
                    return ABSENT
                raise
        return run

    def truck_plant_rows():
        try:
            return supabase.select_all("employee_pay_rules", {"select": SELECTS["truck_plant"], "rate2": "not.is.null", "order": "employee_id.asc"})
        except supabase.SupabaseError as exc:
            if any(x in str(exc) for x in NO_COLUMN):
                return ABSENT
            raise

    def scans(a: date, b: date) -> Callable[[], list]:
        return lambda: supabase.select_all("attendance_punches", {"select": SELECTS["attendance_punches"], "punched_at": f"gte.{a.isoformat()}T00:00:00",
                                                                  "and": f"(punched_at.lt.{b.isoformat()}T00:00:00)", "order": "punched_at.asc,id.asc"})

    parts: list[tuple[str, str, Callable[[], list]]] = [
        ("employees", "รายชื่อพนักงาน", lambda: supabase.select_all("employees", {"select": SELECTS["employees"], "order": "code.asc,id.asc"})),
        ("rules", "กลุ่มคิดเงิน", rules_rows),
        ("rates", "อัตราค่าแรง", lambda: supabase.select_all("employee_rates", {"select": SELECTS["employee_rates"], "order": "effective_from.desc,id.asc"})),
        ("pay_prev", "ใบสรุปเงินเดือน HQ", lambda: supabase.select_all("employee_pay_months", {"select": SELECTS["pay_prev"], "month": f"gte.{back}",
                                                                                            "order": "month.desc,id.asc"})),
        ("pay_old", "ยอดสะสมจากใบ HQ", lambda: supabase.select_all("employee_pay_months", {"select": SELECTS["pay_old"], "month": f"lt.{back}",
                                                                                         "order": "month.desc,id.asc"})),
        ("route", "ยอดขายรายวัน", lambda: supabase.select_all("route_driver_days", {"select": SELECTS["route_driver_days"], "day": f"gte.{s}", "and": f"(day.lte.{e})",
                                                                                   "order": "day.asc,id.asc"})),
        ("split", "ยอดขายรายวัน (แยกซอง/หลอด)", lambda: supabase.select_all("route_driver_settings", {"select": SELECTS["route_driver_settings"], "order": "employee_id.asc"})),
        *[(f"punches{i}", "สแกนนิ้ว", scans(cut[i], cut[i + 1])) for i in range(len(cut) - 1)],
        # the owner's decision on each flagged work day (เวลาทำงาน): with the scans, the working days of สระบุรี's staff (attendance_days)
        ("attendance_reviews", "เวลาทำงาน (การตัดสินรายวัน)", lambda: supabase.select_all("attendance_reviews", {
            "select": SELECTS["attendance_reviews"], "work_date": f"gte.{s}", "and": f"(work_date.lte.{e})", "order": "employee_id.asc,work_date.asc"})),
        ("uploads", "ไฟล์สแกนนิ้ว", lambda: supabase.select_all("attendance_uploads", {"select": SELECTS["attendance_uploads"], "period_end": f"gte.{s}",
                                                                                      "and": f"(period_start.lte.{e})", "order": "created_at.asc,id.asc"})),
        ("loans", "เงินกู้", lambda: supabase.select_all("employee_loans", {"select": SELECTS["employee_loans"], "order": "loan_date.desc,id.asc"})),
        ("loan_entries", "เงินกู้", lambda: supabase.select_all("employee_loan_entries", {"select": SELECTS["employee_loan_entries"],
                                                                                        "order": "entry_date.asc,created_at.asc,id.asc"})),
        ("card_fuel", "บัตรน้ำมัน", lambda: supabase.select_all("acc_entries", {"select": SELECTS["acc_entries"], "source": "eq.card_fuel",
                                                                              "source_id": f"like.fuel:*:{month}:*", "order": "id.asc"})),
        ("cash_fuel", "น้ำมันเงินสด", lambda: supabase.select_all("cash_fuel_lines", {"select": SELECTS["cash_fuel_lines"], "month": f"eq.{month}", "order": "id.asc"})),
        ("vehicles", "ทะเบียนรถ", lambda: supabase.select_all("vehicles", {"select": SELECTS["vehicles"], "order": "id.asc"})),
        ("drivers", "ทะเบียนรถ", lambda: supabase.select_all("drivers", {"select": SELECTS["drivers"], "order": "id.asc"})),
        ("trips", "ตารางเที่ยว แก่งคอย", lambda: supabase.select_all("fin_trip_tables", {"select": SELECTS["fin_trip_tables"], "month": f"eq.{month}", "order": "id.asc"})),
        ("docs", "เอกสารเบิก", lambda: supabase.select_all("acc_docs", {"select": SELECTS["acc_docs"], "or": f'(batch.like."{month}-*",batch.like."docs:{month}:*")',
                                                                     "order": "batch.asc,page.asc"})),
        ("inbox", "กล่องรับไฟล์", lambda: supabase.select_all("inbox_files", {"select": SELECTS["inbox_files"], "month": f"eq.{month}", "order": "id.asc"})),
        # the scans of the month that were read, with their pages: the mid-month advance lists are among them (advance_lists)
        ("advance_files", "ใบเบิกกลางเดือน", lambda: supabase.select_all("inbox_files", {"select": SELECTS["advance_files"], "month": f"eq.{month}", "kind": "eq.scan",
                                                                                     "status": f"in.({','.join(WORK_STATUSES)})", "order": "uploaded_at.desc,id.asc"})),
        # the เบิกกลางเดือน sheets that count, สระบุรี's and แก่งคอย's (owner, 7 / 8 Dec 2026): no table yet = ABSENT (as before)
        ("advance_sheets", SHEET_LABEL, lambda: advance_sheets(month)),
        ("penalties", "ใบเตือน", lambda: supabase.select_all("employee_documents", {"select": SELECTS["employee_documents"], "doc_type": "eq.warning", "doc_date": f"gte.{fine_since(start).isoformat()}",
                                                                                   "and": f"(doc_date.lte.{e})", "order": "doc_date.asc,id.asc"})),
        # the export record (owner, 29 Nov 2026): every month's exported forms, and their lines before this one (สะสมยกไป carries over)
        ("closings", "สถานะส่งออกเงินเดือน", closing_rows("pay_closings", {"select": SELECTS["pay_closings"], "order": "month.asc"})),
        # the form keys an export may be recorded under (schema_v103.sql: kk, แก่งคอย's one form); no table yet = ABSENT
        ("pay_forms", "สถานะส่งออกเงินเดือน", closing_rows("pay_forms", {"select": SELECTS["pay_forms"], "order": "form.asc"})),
        ("closing_lines", "สถานะส่งออกเงินเดือน", closing_rows("pay_closing_lines", {"select": SELECTS["pay_closing_lines"], "month": f"lt.{month}",
                                                                           "order": "month.asc,employee_id.asc"})),
        # the owner's เด็กรถ switches on the timetable (schema_v101.sql, app/attendance_truck.py): no column yet = ABSENT, the
        # months typed in the box are then the box's
        ("truck_plant", "วันเด็กรถ (หน้าเวลาทำงาน)", truck_plant_rows),
        # the shift leaders' LINE group (app/line_shift.py): information only -- it never fails the read (a failure is said on the person's
        # LINE line, never in "failed", which holds the export back)
        ("line", "LINE กลุ่มหัวหน้ากะ", line_rows),
        ("timeslip", "ใบลงเวลา", slip_rows),
        ("kk_slips", "ใบลงเวลา แก่งคอย", kk_slip_rows),
    ]

    def guarded(name: str, fn: Callable[[], list]) -> Callable[[], Optional[list]]:
        def run():
            try:
                return fn()
            except (supabase.SupabaseError, httpx.HTTPError):         # an error answer, or no answer at all (a timeout, a dropped connection)
                if name == "employees":
                    raise
                logger.exception("payroll checklist: %s", name)
                return None
        return run

    got = supabase.parallel(*[guarded(name, fn) for name, _label, fn in parts])
    src: dict = {"failed": []}
    for (name, label, _fn), rows in zip(parts, got):
        if rows is None and label not in src["failed"]:
            src["failed"].append(label)
        if rows == ABSENT:                                    # schema_v99.sql not run: not a failure
            src[name] = [] if name == "closing_lines" else ABSENT
            continue
        if name.startswith("punches"):
            src["punches"] = None if rows is None or (name != "punches0" and src.get("punches") is None) else (src.get("punches") or []) + rows
        else:
            src[name] = rows
    # every HQ row, light: for the savings of people who left, and for "is HQ's own sheet of this month in"
    recent, old = src.get("pay_prev"), src.pop("pay_old", None)
    # HQ's last sheet is 10/2026 -- the owner works the pay out himself since (31 Dec 2026: "hq doesnt do saraburi salaries anymore").
    # The newest sheet before the month stays the stand-in however old it gets: read whole when it is older than the LOOK_BACK months,
    # or from the pay month 2027-04 everyone it says 0 for (สะสม of who finished saving, ปกส. of who is not insured) would turn red and
    # hold every form. Its rows leave `old`, so no row is in pay_tail twice. It cannot be read: a failed read, not "no sheet".
    if recent is not None and old and not any(str(r.get("month") or "") < month for r in recent):
        last = max((str(r["month"]) for r in old if r.get("month") and str(r["month"]) < month), default=None)
        if last:
            try:
                recent = recent + supabase.select_all("employee_pay_months", {"select": SELECTS["pay_prev"], "month": f"eq.{last}", "order": "id.asc"})
                old = [r for r in old if str(r.get("month") or "") != last]
            except (supabase.SupabaseError, httpx.HTTPError):
                logger.exception("payroll checklist: the last HQ sheet (%s)", last)
                recent = None
                src["failed"].append("ใบสรุปเงินเดือน HQ")
            src["pay_prev"] = recent
    src["pay_tail"] = None if recent is None or old is None else old + [
        {"month": r.get("month"), "code": r.get("code"), "employee_id": r.get("employee_id"), "grp": r.get("grp"), "refund": r.get("refund"), "flags": r.get("flags"),
         "savings_balance": r.get("savings_balance"), "bag": (r.get("parts") or {}).get("bag"), "other": (r.get("parts") or {}).get("other")} for r in recent]
    return src


_answers: dict = {}                               # (month, today) -> (kept until, the answer)
_locks: dict = {}
_guard = threading.Lock()


def forget() -> None:
    with _guard:
        _answers.clear()


def stamp(out: dict) -> str:
    """16 hex of a whole answer: the page sends back the stamp it shows when it reads again on returning to the tab, and an answer that
    is the same comes back as {"same": true} -- a few bytes, not the 2 MB month, so it may read again on EVERY return (owner, 29 Nov
    2026: "why again?")."""
    body = json.dumps({k: v for k, v in out.items() if k != "stamp"}, ensure_ascii=False, sort_keys=True, default=str)
    return hashlib.sha256(body.encode("utf-8")).hexdigest()[:16]


def same_as(out: dict, have: str) -> Optional[dict]:
    """GET /api/payroll/checklist?have=<stamp>: {"same": true, ...} when the answer is the one the page already shows, else None."""
    if have and isinstance(out, dict) and out.get("stamp") == str(have):
        return {"same": True, "stamp": out["stamp"], "month": out.get("month")}
    return None


def load(month: str, today: date, fresh: bool = False) -> dict:
    """GET /api/payroll/checklist: the checklist of one pay month ("" = the month being paid now). Kept CACHE_SECONDS per month;
    fresh=True reads again."""
    month = parse_month(month) if month else default_month(today)
    offered = months(today)
    if month > offered[0]:
        raise PayrollError("ยังไม่ถึงงวดนี้")
    if month < offered[-1]:
        raise PayrollError(f"ดูย้อนหลังได้ถึงงวด {my(offered[-1])}")
    if not has_v93():
        return {"ready": False, "need": NEEDS, **frame(month, today), "summary": {"people": 0, "ok": 0, "carry": 0, "miss": 0, "hq_paid": 0, "hold": 0},
                "hold_branches": list(HOLD_BRANCHES), "rules": {"general": [], "groups": [], "source": RULES_SOURCE}, "files": [], "kinds": [], "columns": [{"key": k[0], "label": k[1], "short": k[2]} for k in KINDS], "people": [], "advance_unmatched": [], "decisions": [], "failed": []}
    key = (month, today.isoformat())
    seen = _answers.get(key)
    if not fresh and seen and time.time() < seen[0]:
        return seen[1]
    with _guard:
        lock = _locks.setdefault(key, threading.Lock())
    with lock:
        hit = _answers.get(key)
        if hit and time.time() < hit[0] and (not fresh or hit is not seen):          # another request read it while this one waited
            return hit[1]
        src = _read(month)
        out = build(src, month, today)                        # always the latest data: nothing is locked (owner, 29 Nov 2026)
        out["stamp"] = stamp(out)
        with _guard:
            if len(_answers) > 40:
                _answers.clear()
            _answers[key] = (time.time() + (RETRY_SECONDS if out["failed"] else CACHE_SECONDS), out)
        return out
