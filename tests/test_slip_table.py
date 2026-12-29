"""The checked ใบลงเวลา laid on the scan table (app/slip_table.py; owner, 29 Dec 2026: "if ive checked it should be integrated into the
table somehow" -- slip first, timetable second, single scans stay his to decide with the slip beside them)."""
from datetime import date, datetime

from app import slip_table as st

DAY = 9 * 60
START, END = date(2026, 11, 26), date(2026, 12, 25)


def row(day, d_in="", d_out="", n_in="", n_out="", ot=0, status="written", worth=None):
    pairs = sum(1 for a in (d_in, n_in) if a)
    return {"date": day, "day": int(day[-2:]), "status": status, "d_in": d_in, "d_out": d_out, "n_in": n_in, "n_out": n_out, "ot": ot,
            "worth": float(pairs if worth is None else worth) if status in ("written", "marked") else 0.0}


def at(text):
    return datetime.strptime("2026-" + text, "%Y-%m-%d %H:%M")


def person(**more):
    return {"employee_id": "e1", "code": "SB-KK001", "name": "ก", "branch": "แก่งคอย", "position": "ผลิต", "expected": DAY, "fixed": True, "free": False,
            "counts": {"days": 0, "open": 0}, "days": [], **more}


def slip(*rows, **more):
    return {"slip_id": 7, "employee_id": "e1", "summary": {"total_days": 3, "total_ot": 6}, "rows": list(rows), **more}


def lay(rows, stamps, reviews=(), **kw):
    p = person()
    st.lay_person(p, slip(*rows), [at(s) for s in stamps], list(reviews), DAY, START, END, kw.get("loaded_to"))
    return p, {d["date"]: d for d in p["days"]}


def test_a_day_the_scans_cover_closes_by_itself_and_says_the_slip_agrees():
    p, days = lay([row("2026-12-08", "08:00", "20:00", ot=3)], ["12-08 07:55", "12-08 19:58"])
    d = days["2026-12-08"]
    assert (d["flag"], d["minutes"], d["need"], d["ot_minutes"], d["review"]) == ("ok", 723, 720, 183, None)
    assert d["shifts"] == [{"in": "07:55", "out": "19:58", "next_day": False, "minutes": 723}]
    assert d["slip"]["status"] == "match" and d["slip"]["facts"]["words"] == "08:00–20:00 OT 3 · ตรงกับสแกน"
    assert p["counts"]["open"] == 0 and p["slipread"]["state"] == "checked"


def test_a_night_is_shown_on_its_own_row_with_the_exit_the_morning_after():
    _, days = lay([row("2026-12-08", n_in="20:00", n_out="08:00", ot=3)], ["12-08 19:46", "12-09 08:02"])
    assert days["2026-12-08"]["shifts"] == [{"in": "19:46", "out": "08:02", "next_day": True, "minutes": 736}]


def test_a_scan_alone_stays_open_with_the_slip_beside_it_and_no_half_day_is_proposed():
    p, days = lay([row("2026-12-02", n_in="20:00", n_out="08:00", ot=3), row("2026-12-06", "08:00", "20:00", ot=3)], ["12-02 19:53", "12-06 20:02"])
    a, b = days["2026-12-02"], days["2026-12-06"]
    assert (a["flag"], a["single_no"], a["suggest"], b["single_no"]) == ("single", 1, None, 2)
    assert a["slip"]["cell"] == "20–08 +3" and "สแกน 19:53 ตรงกับเวลาเข้าในใบ" in a["slip"]["why"] and "ไม่มีสแกนออก" in a["slip"]["why"]
    assert b["shifts"] == [{"in": "20:02", "out": None, "next_day": False, "minutes": 0, "exit": True, "exit_next": False}]
    assert "ตรงกับเวลาออกในใบ" in b["slip"]["why"] and p["counts"]["open"] == 2 and p["counts"]["single"] == 2


def test_a_scan_alone_far_from_the_slips_times_says_how_far():
    _, days = lay([row("2026-12-02", "08:00", "20:00", ot=3)], ["12-02 10:40"])
    assert "ห่างจากเวลาเข้าในใบ 2:40 ชม." in days["2026-12-02"]["slip"]["why"]


def test_a_slip_that_claims_more_than_the_scans_is_short_by_the_claim_not_by_nine_hours():
    _, days = lay([row("2026-12-08", "08:00", "20:00", ot=3)], ["12-08 08:00", "12-08 17:02"])
    d = days["2026-12-08"]
    assert (d["flag"], d["need"], d["minutes"]) == ("short", 720, 542)
    assert d["slip"]["status"] == "differ" and d["slip"]["cell"] == "08–20 +3"
    assert d["slip"]["why"] == "ใบลงเวลา 08:00–20:00 OT 3 = 12 ชม. — สแกนได้ 9:02 ชม. ขาด 2:58"


def test_a_day_on_the_slip_with_no_scan_is_a_day_to_decide():
    p, days = lay([row("2026-12-04", "08:00", "20:00", ot=3)], [])
    d = days["2026-12-04"]
    assert (d["flag"], d["shifts"], d["minutes"], d["need"]) == ("noscan", [], 0, 720)
    assert d["slip"]["why"] == "ใบลงเวลาว่ามา 08:00–20:00 OT 3 — ไม่มีสแกนเลย" and p["counts"]["open"] == 1 and p["counts"]["noscan"] == 1


def test_scans_on_a_day_the_slip_calls_off_are_said_and_not_asked():
    p, days = lay([row("2026-12-19", status="off")], ["12-19 07:50", "12-19 19:59"])
    d = days["2026-12-19"]
    assert (d["flag"], d["slip"]["status"], d["slip"]["cell"]) == ("ok", "differ", "หยุด") and p["counts"]["open"] == 0


def test_two_shifts_on_the_slip_show_as_two():
    _, days = lay([row("2026-12-01", "08:00", "17:00", "17:00", "08:00")], ["12-01 07:55", "12-01 17:01", "12-01 22:52", "12-02 08:00"])
    d = days["2026-12-01"]
    assert (d["flag"], d["double"], d["need"], len(d["shifts"])) == ("ok", True, 1080, 2)
    assert d["slip"]["facts"]["words"].startswith("08:00–17:00 + 17:00–08:00 (2 แรง)")


def test_a_decision_stays_on_its_date_and_a_day_the_reading_no_longer_has_drops_out():
    reviews = [{"employee_id": "e1", "work_date": "2026-12-02", "decision": "half", "deduct_amount": 0, "note": "", "manual": False},
               {"employee_id": "e1", "work_date": "2026-12-04", "decision": "unpaid", "deduct_amount": 0, "note": "", "manual": True},
               {"employee_id": "e1", "work_date": "2026-12-10", "decision": "approve", "deduct_amount": 0, "note": "", "manual": False}]
    p, days = lay([row("2026-12-02", n_in="20:00", n_out="08:00", ot=3), row("2026-12-04", "08:00", "20:00", ot=3)], ["12-02 19:53"], reviews)
    assert days["2026-12-02"]["review"]["decision"] == "half" and days["2026-12-04"]["review"]["decision"] == "unpaid"
    assert "2026-12-10" not in days and (p["counts"]["open"], p["counts"]["decided"]) == (0, 2)


def test_a_day_added_by_hand_on_a_date_the_slip_is_silent_about_is_kept():
    reviews = [{"employee_id": "e1", "work_date": "2026-12-10", "decision": "approve", "deduct_amount": 0, "note": "", "manual": True}]
    _, days = lay([row("2026-12-02", "08:00", "17:00")], ["12-02 08:00", "12-02 17:00"], reviews)
    assert (days["2026-12-10"]["flag"], days["2026-12-10"]["shifts"]) == ("manual", [])


def test_the_last_night_of_the_file_waits_for_the_next_one():
    p, days = lay([row("2026-12-25", n_in="20:00", n_out="08:00", ot=3)], ["12-25 19:49"], loaded_to=at("12-25 22:39"))
    d = days["2026-12-25"]
    assert (d["flag"], d["slip"]["status"], d["slip"]["cell"]) == ("ok", "info", "รอสแกนออก") and p["counts"]["open"] == 0


def test_the_person_carries_the_days_on_both_sides():
    p, _ = lay([row("2026-12-01", "08:00", "17:00", "17:00", "08:00"), row("2026-12-03", "08:00", "20:00", ot=3), row("2026-12-04", "08:00", "20:00", ot=3),
                row("2026-12-05", status="off")],
               ["12-01 07:55", "12-01 17:01", "12-01 22:52", "12-02 08:00", "12-03 08:00", "12-03 20:00", "12-05 08:00", "12-05 17:00"])
    assert p["slipread"] == {"state": "checked", "slip_id": 7, "box_days": 3, "box_ot": 6,
                             "totals": {"slip_dates": 3, "slip_days": 3.0 + 1, "scan_dates": 3, "both": 2, "slip_only": 1, "scan_only": 1, "single": 0, "less": 0}}


def test_lay_touches_only_people_of_a_site_with_the_rule_and_a_checked_slip():
    a, b, c, d = (person(employee_id=x, branch=br, days=[{"date": "2026-12-02", "flag": "single", "review": None, "shifts": [{"in": "08:00", "out": None}]}])
                  for x, br in (("e1", "แก่งคอย"), ("e2", "แก่งคอย"), ("e3", "สระบุรี"), ("e4", "แก่งคอย")))
    out = {"start": "2026-11-26", "end": "2026-12-25", "people": [a, b, c, d], "totals": {}}
    sites = {"แก่งคอย": {"day_minutes": DAY, "slips": [slip(row("2026-12-02", "08:00", "20:00", ot=3))], "pending": [{"employee_id": "e2", "state": "read"}],
                        "open_marks": []}}
    st.lay(out, {"e1": [at("12-02 08:00"), at("12-02 20:00")]}, [], sites)
    assert a["days"][0]["flag"] == "ok" and a["slipread"]["state"] == "checked"
    # a slip read but not checked yet: said, and the day is not asked until it is (slip first, timetable second)
    assert b["slipread"] == {"state": "pending"} and b["days"][0]["held"] == "slip" and b["days"][0]["slip"]["status"] == "pending"
    assert "slipread" not in c and "held" not in c["days"][0] and "slipread" not in d
    assert out["totals"]["open"] == 0 and out["slipread"] == {"people": 1, "pending": 1}


# ------------------------------------------------------------------ on the page's month (app/attendance.py lay_slip_reads)
def _kk_month(monkeypatch, slips_for):
    from app import attendance as A, timeslip
    emp = {"id": "e1", "code": "SB-KK067", "prefix": "", "full_name": "จอ", "nickname": "", "position": "ผลิต", "branch": "แก่งคอย", "status": "active",
           "pay_group": "company", "shift_start": None, "shift_end": None}
    punches = {"e1": [at("12-07 19:47"), at("12-08 08:45"), at("12-08 19:46"), at("12-09 08:02")]}
    monkeypatch.setattr(timeslip, "slips_for", slips_for)
    A._RAW.set(("2026-12", punches, []))
    return A, A.build_month("2026-12", {"e1": emp}, punches, [])


def test_the_pages_month_reads_a_rotating_night_along_the_checked_slip(monkeypatch):
    rows = [row("2026-12-07", n_in="20:00", n_out="08:00", ot=3), row("2026-12-08", n_in="20:00", n_out="08:00", ot=3)]
    asked = []

    def slips_for(month, branch):
        asked.append(branch)
        return {"sheet_id": 1, "slips": [slip(*rows)], "pending": []}
    A, out = _kk_month(monkeypatch, slips_for)
    assert not any("slip" in d for d in out["people"][0]["days"])
    A.lay_slip_reads(out)
    p = out["people"][0]
    assert p["slipread"]["state"] == "checked" and all(d["slip"]["status"] == "match" and d["need"] == 720 for d in p["days"])
    assert [(d["date"], d["shifts"][0]["in"], d["shifts"][0]["out"], d["flag"]) for d in p["days"]] == [("2026-12-07", "19:47", "08:45", "ok"), ("2026-12-08", "19:46", "08:02", "ok")]
    assert asked == ["แก่งคอย"] and out["slipread"] == {"people": 1, "pending": 0} and "slip_error" not in out     # สระบุรี has no hours rule: not asked
    assert A._RAW.get() is None


def test_a_month_before_the_first_slip_month_or_loaded_by_someone_else_is_left_alone(monkeypatch):
    A, out = _kk_month(monkeypatch, lambda month, branch: 1 / 0)
    A._RAW.set(("2026-11", {}, []))
    same = [dict(d) for d in out["people"][0]["days"]]
    assert A.lay_slip_reads(out)["people"][0]["days"] == same and "slip_error" not in out


def test_slips_that_cannot_be_read_never_blank_the_timetable(monkeypatch):
    A, out = _kk_month(monkeypatch, lambda month, branch: 1 / 0)
    same = [dict(d) for d in out["people"][0]["days"]]
    A.lay_slip_reads(out)
    assert out["people"][0]["days"] == same and out["slip_error"] == A.SLIP_ERROR
