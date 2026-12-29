"""The shift each day from the shift leaders' LINE group (app/line_shift.py, owner 3 Dec 2026): sessions from post times, the timetable
reading a mapped person's scans around them (app/attendance.py build_month), the day statuses, and the pay page's information line.
Literal rows only -- never the live database."""
import copy
from datetime import date, datetime, timedelta

import pytest

from app import attendance as at
from app import line_shift as ls
from app import payroll

E1 = "11111111-1111-1111-1111-111111111111"
E2 = "22222222-2222-2222-2222-222222222222"


def dt(day, hhmm):
    return datetime.fromisoformat(f"{day}T{hhmm}:00")


def posts(day, *hhmm):
    return [dt(day, x) for x in hhmm]


def night_worker(eid=E1, code="SB-FR009"):
    return {"id": eid, "code": code, "prefix": "นาง", "full_name": f"คน {code}", "position": "หัวหน้างาน", "branch": "สระบุรี", "status": "active",
            "pay_group": "company", "shift_start": "23:00", "shift_end": "08:00"}


def by_date(person):
    return {d["date"]: d for d in person["days"]}


# ------------------------------------------------------------------ sessions
def test_posts_without_a_long_gap_are_one_session_labelled_by_the_shift_it_covers():
    # ปาปี้ 02/12: 07:04 .. 09:33, a 3.5-hour quiet spell, 13:08 .. 16:12 -- one morning shift
    got = ls.sessions(posts("2026-12-02", "07:04", "07:26", "08:00", "09:33", "13:08", "14:41", "16:12") + posts("2026-12-03", "07:08", "08:44", "13:08"))
    assert [(s["start"], s["end"], s["shift"], s["real"]) for s in got] == [
        (dt("2026-12-02", "07:04"), dt("2026-12-02", "16:12"), "เช้า", True), (dt("2026-12-03", "07:08"), dt("2026-12-03", "13:08"), "เช้า", True)]


def test_the_three_shifts_and_a_night_across_midnight():
    assert ls.sessions(posts("2026-12-02", "16:10", "18:07", "20:14", "22:53") + posts("2026-12-03", "00:14"))[0]["shift"] == "บ่าย"   # สำเนา
    assert ls.sessions(posts("2026-12-01", "23:48") + posts("2026-12-02", "02:04", "05:00", "07:54"))[0]["shift"] == "ดึก"           # อุ๊
    assert ls.sessions(posts("2026-12-02", "00:09", "03:52", "08:00"))[0]["shift"] == "ดึก"                                       # khin
    # the first day of the recording (it started at 11:57): ปาปี้'s 12:01 - 16:03 is still the morning shift, which it covers most
    assert ls.sessions(posts("2026-12-01", "12:01", "14:44", "16:03"))[0]["shift"] == "เช้า"


def test_a_few_posts_or_a_short_spell_is_not_a_real_session():
    assert [s["real"] for s in ls.sessions(posts("2026-12-02", "19:33"))] == [False]
    assert [s["real"] for s in ls.sessions(posts("2026-12-02", "10:00", "10:00", "10:40"))] == [False]           # two distinct minutes
    assert [s["real"] for s in ls.sessions(posts("2026-12-02", "10:00", "10:30", "11:00"))] == [False]           # one hour
    assert [s["real"] for s in ls.sessions(posts("2026-12-02", "10:00", "11:00", "12:00"))] == [True]


def test_only_group_messages_of_people_mapped_with_counts_on_are_used():
    people = [{"user_id": "Ua", "employee_id": E1, "counts": True}, {"user_id": "Ub", "employee_id": E2, "counts": False},
              {"user_id": "Uc", "employee_id": None, "counts": False}, {"user_id": "Ud", "employee_id": "E3", "counts": True}]
    row = lambda uid, at_, st="group", ev="message": {"user_id": uid, "event_at": at_, "source_type": st, "event_type": ev}  # noqa: E731
    msgs = [row("Ua", "2026-12-02T00:09:48.065+00:00"), row("Ua", "2026-12-02T03:00:00+00:00"), row("Ua", "2026-12-02T05:00:00Z"),
            row("Ua", "2026-12-02T06:00:00Z", ev="unsend"), row("Ua", "2026-12-02T09:00:00Z", st="user"),
            row("Ub", "2026-12-02T03:00:00Z"), row("Uc", "2026-12-02T03:00:00Z"), row("Ux", "2026-12-02T03:00:00Z")]
    got = ls.people_sessions(people, msgs)
    assert set(got) == {E1, "E3"} and got["E3"] == []                     # mapped, no posts: his days are "ยืนยันไม่ได้"
    assert [(s["start"], s["end"]) for s in got[E1]] == [(datetime(2026, 12, 2, 7, 9, 48, 65000), dt("2026-12-02", "12:00"))]   # Bangkok time


def test_a_line_person_is_cleaned_and_bad_ones_are_refused_in_thai():
    ok = ls.clean_person({"user_id": "U34019339faea8277b61bf083e4f2364b", "employee_id": E1, "counts": True, "note": "  ผู้ช่วย  "})
    assert ok == {"user_id": "U34019339faea8277b61bf083e4f2364b", "employee_id": E1, "counts": True, "note": "ผู้ช่วย", "display_name": None}
    assert ls.clean_person({"user_id": "U34019339faea8277b61bf083e4f2364b", "counts": True})["counts"] is False      # nobody's posts count unless they are someone's
    for bad in ({"user_id": "x"}, {"user_id": "U1234567890; drop"}, {"user_id": "U34019339faea8277b61bf083e4f2364b", "employee_id": "nope"}):
        with pytest.raises(ls.InvalidLinePerson):
            ls.clean_person(bad)


def test_the_pay_line_words():
    assert ls.summary_words({"match": 25, "unknown": 2, "mismatch": 0}) == "LINE: ตรงกัน 25 · ยืนยันไม่ได้ 2 · ไม่ตรง 0"


# ------------------------------------------------------------------ the timetable
# SB-FR009's real swap, 22-25/11/2026, moved into December (the LINE group is recorded from 01/12): nights 23:00 - 08:00, then
#   02/12 08:03 out of the 1st's night; 22:54 in for the 2nd's night, its OUT missed
#   03/12 14:50 - 04/12 00:08 an afternoon shift (a swap)
#   05/12 08:05 out of the 4th's night (its IN missed), 23:01 in for the 5th's night
NIGHTS = [dt("2026-11-26", "23:02"), dt("2026-11-27", "08:04"), dt("2026-11-27", "23:05"), dt("2026-11-28", "08:02"), dt("2026-11-28", "23:01"),
          dt("2026-11-29", "08:03"), dt("2026-11-29", "23:04"), dt("2026-11-30", "08:01"), dt("2026-11-30", "23:03"), dt("2026-12-01", "08:02"),
          dt("2026-12-01", "23:00")]
SWAP = NIGHTS + [dt("2026-12-02", "08:03"), dt("2026-12-02", "22:54"), dt("2026-12-03", "14:50"), dt("2026-12-04", "00:08"),
                 dt("2026-12-05", "08:05"), dt("2026-12-05", "23:01"), dt("2026-12-06", "08:04"), dt("2026-12-06", "23:02"), dt("2026-12-07", "08:00")]
SWAP_POSTS = (posts("2026-12-01", "23:48") + posts("2026-12-02", "02:04", "05:00", "07:54")              # the 1st's night
              + posts("2026-12-02", "23:38", "23:52") + posts("2026-12-03", "01:48", "04:52", "07:41")  # the 2nd's night
              + posts("2026-12-03", "15:10", "18:07", "21:03", "23:40")                                # the 3rd: an afternoon
              + posts("2026-12-04", "23:20") + posts("2026-12-05", "02:10", "06:20", "07:58")           # the 4th's night
              + posts("2026-12-05", "23:30") + posts("2026-12-06", "03:00", "07:50"))                   # the 5th's night


def month_of(stamps, line=None, emp=None, reviews=(), others=None):
    e = emp or night_worker()
    emps = {e["id"]: e, **{k: {**night_worker(k, "SB-FR099"), "shift_start": "07:00", "shift_end": "16:00"} for k in (others or {})}}
    got = at.build_month("2026-12", emps, {e["id"]: stamps, **(others or {})}, list(reviews), line)["people"]
    got = [p for p in got if p["employee_id"] == e["id"]]
    return got[0] if got else None


def test_without_line_the_swap_is_misread_and_with_it_each_shift_is_its_own():
    old = by_date(month_of(SWAP))
    # what the owner saw: the night IN and the next afternoon's IN read as one day of 16 hours (ควบกะ)
    assert old["2026-12-02"]["shifts"][0]["in"] == "22:54" and old["2026-12-02"]["shifts"][0]["out"] == "14:50" and old["2026-12-02"]["double"]
    new = by_date(month_of(SWAP, {E1: ls.sessions(SWAP_POSTS)}))
    assert [(s["in"], s["out"]) for s in new["2026-12-02"]["shifts"]] == [("22:54", None)]          # the night: its OUT was missed
    assert new["2026-12-02"]["flag"] == "single" and not new["2026-12-02"]["double"]
    assert [(s["in"], s["out"]) for s in new["2026-12-03"]["shifts"]] == [("14:50", "00:08")]       # the afternoon, one normal day
    assert new["2026-12-03"]["flag"] == "ok" and not new["2026-12-03"]["double"]
    # the 4th's night: only its exit (08:05 on the 5th) -- its own day, never paired with that evening's 23:01
    assert [(s["in"], s["out"]) for s in new["2026-12-04"]["shifts"]] == [("08:05", None)] and new["2026-12-04"]["flag"] == "single"
    assert [(s["in"], s["out"]) for s in new["2026-12-05"]["shifts"]] == [("23:01", "08:04")]
    assert [(s["in"], s["out"]) for s in new["2026-12-01"]["shifts"]] == [("23:00", "08:03")]
    assert [(s["in"], s["out"]) for s in new["2026-11-27"]["shifts"]] == [("23:05", "08:02")]      # before the recording: as before
    assert new["2026-12-02"]["line"] == {"status": "match", "shift": "ดึก", "text": ""}
    assert new["2026-12-03"]["line"] == {"status": "match", "shift": "บ่าย", "text": ""}


def test_scans_outside_every_session_are_paired_as_before_each_stretch_on_its_own():
    # an evening scan with no posts around it, between two sessions, stays alone -- never paired across a session
    stamps = [dt("2026-12-02", "07:00"), dt("2026-12-02", "16:05"), dt("2026-12-02", "21:00"), dt("2026-12-03", "07:01"), dt("2026-12-03", "16:00")]
    line = {E1: ls.sessions(posts("2026-12-02", "07:10", "10:00", "15:50") + posts("2026-12-03", "07:15", "11:00", "15:40"))}
    got = by_date(month_of(stamps, line, {**night_worker(), "shift_start": "07:00", "shift_end": "16:00"}))
    assert [(s["in"], s["out"]) for s in got["2026-12-02"]["shifts"]] == [("07:00", "16:05"), ("21:00", None)]
    assert [(s["in"], s["out"]) for s in got["2026-12-03"]["shifts"]] == [("07:01", "16:00")]


def test_nobody_mapped_or_a_month_before_the_recording_is_exactly_the_old_result():
    e2 = {**night_worker(E2, "SB-FR075"), "shift_start": "00:00"}
    emps = {E1: night_worker(), E2: e2}
    stamps = {E1: SWAP, E2: [dt("2026-12-01", "23:50"), dt("2026-12-02", "08:01"), dt("2026-12-02", "23:42"), dt("2026-12-03", "08:00")]}
    plain = at.build_month("2026-12", emps, stamps, [])
    assert at.build_month("2026-12", emps, stamps, [], {}) == plain
    with_one = at.build_month("2026-12", emps, stamps, [], {E1: ls.sessions(SWAP_POSTS)})
    assert [p for p in with_one["people"] if p["employee_id"] == E2] == [p for p in plain["people"] if p["employee_id"] == E2]
    # November: the same person mapped, his posts in December -- nothing at all changes (no status either)
    nov = {E1: [t - timedelta(days=30) for t in SWAP]}
    assert at.build_month("2026-11", {E1: night_worker()}, nov, [], {E1: ls.sessions(SWAP_POSTS)}) == at.build_month("2026-11", {E1: night_worker()}, nov, [])


# ------------------------------------------------------------------ the statuses
def test_each_day_gets_one_status_and_only_the_mismatches_are_listed():
    stamps = SWAP + [dt("2026-12-08", "14:55"), dt("2026-12-08", "23:58"), dt("2026-12-10", "23:00"), dt("2026-12-11", "08:00")]
    others = {E2: [dt("2026-12-15", "07:00"), dt("2026-12-15", "16:00")]}              # someone else's scans: the file runs to the 15th
    line = ls.sessions(SWAP_POSTS
                       + posts("2026-12-09", "00:20", "03:00", "07:45")              # the 8th's night in LINE, but the scans are an afternoon
                       + posts("2026-12-13", "23:10") + posts("2026-12-14", "03:00", "07:40"))   # posts, no scans
    p = month_of(stamps, {E1: line}, others=others)
    days = by_date(p)
    assert days["2026-11-27"].get("line") is None                                     # before 01/12: no status
    assert days["2026-12-01"]["line"]["status"] == "match"
    assert days["2026-12-06"]["line"]["status"] == "unknown" and days["2026-12-06"]["line"]["shift"] is None    # the 6th's night: no posts
    # the night's posts start at 00:20: their tolerance never takes the afternoon's own 23:58 OUT away from its 14:55 IN
    assert [(s["in"], s["out"]) for s in days["2026-12-08"]["shifts"]] == [("14:55", "23:58")] and days["2026-12-08"]["flag"] == "ok"
    assert days["2026-12-08"]["line"] == {"status": "mismatch", "shift": "ดึก", "text": "LINE เป็นกะดึก แต่สแกนเป็นกะบ่าย"}
    assert p["line"]["mismatch"] == [{"date": "2026-12-08", "shift": "ดึก", "text": "LINE เป็นกะดึก แต่สแกนเป็นกะบ่าย", "scans": True},
                                     {"date": "2026-12-13", "shift": "ดึก", "text": "มีโพสต์ใน LINE กะดึก แต่ไม่มีสแกน", "scans": False}]
    assert "2026-12-13" not in days                                                  # the timetable gains no day: the owner decides
    assert p["line"]["counts"] == {"match": 5, "unknown": 2, "mismatch": 2}           # 01-05 / 06, 10 / 08, 13
    assert p["line"]["words"] == "LINE: ตรงกัน 5 · ยืนยันไม่ได้ 2 · ไม่ตรง 2"


def test_a_mapped_person_with_no_posts_is_unknown_every_day_and_a_day_added_by_hand_with_posts_matches():
    p = month_of(SWAP, {E1: []})
    assert {d["line"]["status"] for d in p["days"] if d["date"] >= "2026-12-01"} == {"unknown"}
    assert p["line"]["counts"]["mismatch"] == 0 and p["line"]["counts"]["match"] == 0
    review = {"employee_id": E1, "work_date": "2026-12-13", "decision": "approve", "deduct_amount": 0, "note": "", "manual": True}
    q = month_of(SWAP, {E1: ls.sessions(posts("2026-12-13", "23:10") + posts("2026-12-14", "03:00", "07:40"))}, reviews=[review],
                 others={E2: [dt("2026-12-15", "07:00"), dt("2026-12-15", "16:00")]})
    assert by_date(q)["2026-12-13"]["line"]["status"] == "match" and q["line"]["counts"]["mismatch"] == 0


# ------------------------------------------------------------------ the pay page: information only
def test_the_pay_page_counts_the_statuses_of_the_period_and_never_the_money():
    p = month_of(SWAP + [dt("2026-12-08", "14:55"), dt("2026-12-08", "23:58")],
                 {E1: ls.sessions(SWAP_POSTS + posts("2026-12-09", "00:20", "03:00", "07:45"))}, others={E2: [dt("2026-12-15", "07:00"), dt("2026-12-15", "16:00")]})
    with_line = payroll.count_attendance(p, date(2026, 11, 26), date(2026, 12, 25))
    bare = copy.deepcopy(p)
    bare.pop("line")
    for d in bare["days"]:
        d.pop("line", None)
    without = payroll.count_attendance(bare, date(2026, 11, 26), date(2026, 12, 25))
    assert with_line["line"] == {"match": 5, "unknown": 1, "mismatch": 1}
    assert {k: v for k, v in with_line.items() if k != "line"} == without and "line" not in without
    cell = payroll.attendance_cell(with_line, None, date(2026, 11, 26), date(2026, 12, 25), None)
    assert "LINE: ตรงกัน 5 · ยืนยันไม่ได้ 1 · ไม่ตรง 1" in cell["note"]
    plain = payroll.attendance_cell(without, None, date(2026, 11, 26), date(2026, 12, 25), None)
    assert {k: v for k, v in cell.items() if k != "note"} == {k: v for k, v in plain.items() if k != "note"}
    # a person's own period (joined on the 3rd): only his days count
    assert payroll.count_attendance(p, date(2026, 12, 3), date(2026, 12, 25))["line"] == {"match": 3, "unknown": 1, "mismatch": 1}       # 03-05 / 06 / 08


def test_the_pay_page_reads_the_same_columns_it_names():
    assert all(payroll.SELECTS[k] == v for k, v in ls.LOAD_SELECTS.items())


def test_a_month_with_no_session_in_it_is_exactly_as_before_to_its_last_scan():
    # the comparison on the live November month (3 Dec 2026) caught it: SB-FR009's last scans of the file (08:05, 23:01 on the 25th) are
    # read by split_last_start as before, though his sessions (all in December) are no part of the month
    nov = [t - timedelta(days=10) for t in SWAP if t < datetime(2026, 12, 5, 12)] + [dt("2026-11-25", "08:05"), dt("2026-11-25", "23:01")]
    e = {E1: night_worker()}
    assert at.build_month("2026-11", e, {E1: nov}, [], {E1: ls.sessions(SWAP_POSTS)}) == at.build_month("2026-11", e, {E1: nov}, [])


def test_days_after_the_last_scan_loaded_get_no_status():
    # the December file is not in yet: posts on those days are not "posts but no scans"
    p = month_of(SWAP[:12], {E1: ls.sessions(SWAP_POSTS)})          # scans to 02/12 08:03; the 2nd's night posts start after it
    assert [x["date"] for x in p["line"]["days"]] == ["2026-12-01"] and p["line"]["counts"] == {"match": 1, "unknown": 0, "mismatch": 0}
    assert month_of(NIGHTS[:5], {E1: ls.sessions(SWAP_POSTS)}).get("line") is None                     # nothing loaded from 01/12


# ------------------------------------------------------------------ only the shift leaders' group (the bot is in other groups since 26 Dec 2026)
def test_only_the_shift_leaders_group_is_shift_evidence(monkeypatch):
    from app import line_media, supabase
    asked = {}

    def select_all(table, params, **kw):
        asked[table] = params
        return [{"user_id": "Ua", "employee_id": E1, "counts": True}] if table == "line_people" else []
    monkeypatch.setattr(supabase, "select_all", select_all)
    monkeypatch.setattr(line_media, "main_group", lambda: "Cleaders")
    assert ls.load(date(2026, 12, 1), date(2026, 12, 25)) == {E1: []}
    assert asked["line_messages"]["group_id"] == "eq.Cleaders" and asked["line_messages"]["source_type"] == "eq.group"
    monkeypatch.setattr(line_media, "main_group", lambda: None)             # the group is not known: every group, as before
    ls.load(date(2026, 12, 1), date(2026, 12, 25))
    assert "group_id" not in asked["line_messages"]


def test_one_persons_posts_are_read_alone_and_nobody_elses(monkeypatch):
    """One person read again after a day added by hand (app/attendance.py load_person; owner, 29 Dec 2026: the button was slow): only
    the posts of his own LINE accounts are asked for, and for somebody who is not mapped none at all."""
    from app import line_media, supabase
    asked = []

    def select_all(table, params, **kw):
        asked.append((table, params))
        return [{"user_id": "Ua", "employee_id": E1, "counts": True}, {"user_id": "Ub", "employee_id": E2, "counts": True},
                {"user_id": "Uc", "employee_id": E1, "counts": True}] if table == "line_people" else []
    monkeypatch.setattr(supabase, "select_all", select_all)
    monkeypatch.setattr(line_media, "main_group", lambda: None)
    assert ls.load(date(2026, 12, 1), date(2026, 12, 25), only=E1) == {E1: []}
    assert [params["user_id"] for table, params in asked if table == "line_messages"] == ["in.(Ua,Uc)"]
    del asked[:]
    assert ls.load(date(2026, 12, 1), date(2026, 12, 25), only="33333333-3333-3333-3333-333333333333") == {}
    assert [table for table, _ in asked] == ["line_people"]
    assert set(ls.load(date(2026, 12, 1), date(2026, 12, 25))) == {E1, E2}                      # the timetable: everyone, as before


def test_a_person_read_alone_stops_at_the_last_scan_of_everyone():
    """The LINE check stops at the last scan loaded -- of anyone. Read alone, he is told that time (loaded_to): his own last scan is
    not the end of the file."""
    line = {E1: ls.sessions(SWAP_POSTS)}
    later = {E2: [dt("2026-12-06", "07:00"), dt("2026-12-06", "16:00")]}
    whole = month_of(SWAP[:12], line, others=later)
    alone = at.build_month("2026-12", {E1: night_worker()}, {E1: SWAP[:12]}, [], line, loaded_to=dt("2026-12-06", "16:00"))["people"][0]
    assert alone == whole and [x["date"] for x in alone["line"]["days"]] != [x["date"] for x in month_of(SWAP[:12], line)["line"]["days"]]


def test_the_people_list_counts_posts_in_the_shift_leaders_group_only(monkeypatch):
    from app import line_media, supabase
    msg = lambda uid, st, gid=None: {"user_id": uid, "display_name": uid, "source_type": st, "group_id": gid, "received_at": "2026-12-26T06:00:00Z"}  # noqa: E731
    t = {"line_people": [], "employees": [],
         "line_messages": [msg("Ua", "group", "Cleaders"), msg("Ua", "group", "Cleaders"), msg("Ua", "group", "Cbills"),
                           msg("Ub", "group", "Cbills"), msg("Uc", "user")]}
    monkeypatch.setattr(supabase, "select_all", lambda table, params, **kw: t[table])
    monkeypatch.setattr(line_media, "main_group", lambda: "Cleaders")
    got = {p["user_id"]: (p["posts"], p["group_posts"]) for p in ls.list_people()["people"]}
    assert got == {"Ua": (3, 2), "Ub": (1, 0), "Uc": (1, 0)}


# ------------------------------------------------------------------ a second shift only the posts show (information only)
MORNING = {"id": E1, "code": "SB-FR014", "prefix": "นางสาว", "full_name": "คน SB-FR014", "position": "หัวหน้างาน", "branch": "สระบุรี", "status": "active",
           "pay_group": "company", "shift_start": "07:00", "shift_end": "16:00"}
# her posts of 21 and 22/12/2026 as the group recorded them
POSTS_21 = posts("2026-12-21", "07:04", "07:35", "08:36", "10:15", "11:27", "11:55", "14:10", "14:52", "16:15", "16:22", "16:59", "17:25", "17:47", "19:23",
                 "20:17", "21:06", "21:27", "22:11")
POSTS_22 = posts("2026-12-22", "08:01", "08:21", "10:45", "11:29", "12:26", "13:19", "14:25", "16:19", "16:41", "17:40", "17:55", "19:02", "19:45", "20:22",
                 "21:23", "22:15", "22:31")


def _fr014(line_posts, reviews=()):
    scans = [dt("2026-12-20", "06:54"), dt("2026-12-20", "16:06"), dt("2026-12-21", "06:56"), dt("2026-12-21", "16:15"), dt("2026-12-22", "06:57"),
             dt("2026-12-23", "07:00"), dt("2026-12-23", "16:27")]
    data = at.build_month("2026-12", {E1: MORNING}, {E1: scans}, list(reviews), {E1: ls.sessions(line_posts)})
    return data["people"][0]


def test_posts_that_run_on_to_the_night_mark_the_day_as_maybe_a_second_shift_and_change_no_pay():
    """The owner, 29 Dec 2026 ("check again she worked two shifts", SB-FR014): 21/12 scanned 06:56 -> 16:15 and 22/12 only 06:57, while her
    posts ran to 22:11 and 22:31 -- the page called the 21st a normal day."""
    normal = posts("2026-12-20", "07:03", "07:28", "10:09", "12:30", "14:10", "16:00") + posts("2026-12-23", "07:11", "08:40", "11:03", "13:35", "16:22")
    p = _fr014(normal + POSTS_21 + POSTS_22)
    days = by_date(p)
    assert days["2026-12-21"]["flag"] == "ok" and days["2026-12-21"]["double"] is False                     # the scans still read one shift
    assert days["2026-12-21"]["line"] == {"status": "match", "shift": "เช้า", "text": "", "second": {"until": "22:11", "next_day": False}}
    assert days["2026-12-22"]["flag"] == "single" and days["2026-12-22"]["line"]["second"] == {"until": "22:31", "next_day": False}
    assert "second" not in days["2026-12-20"]["line"] and "second" not in days["2026-12-23"]["line"]         # a shift's own posts
    first, last = date(2026, 11, 26), date(2026, 12, 25)
    pay = payroll.count_attendance(p, first, last)
    assert pay["total"] == 3.0 and pay["double"] == 0 and pay["open"] == [date(2026, 12, 22)]                # nothing counted by itself
    # his ควบกะ on both days: 2 each (the decision wins on a complete day too)
    marks = [{"employee_id": E1, "work_date": d, "decision": "double", "deduct_amount": 0, "note": "", "manual": False} for d in ("2026-12-21", "2026-12-22")]
    q = _fr014(normal + POSTS_21 + POSTS_22, marks)
    pay = payroll.count_attendance(q, first, last)
    assert pay["total"] == 6.0 and pay["double"] == 2 and pay["open"] == []
    assert by_date(q)["2026-12-21"]["line"]["second"]["until"] == "22:11"                                   # still said: the page shows it decided


def test_a_stray_late_message_or_a_long_shift_is_not_a_second_shift():
    morning = posts("2026-12-21", "07:04", "08:36", "11:27", "14:10", "16:15")
    assert "second" not in by_date(_fr014(morning + posts("2026-12-21", "20:30", "20:31")))["2026-12-21"]["line"]         # two messages from home
    assert "second" not in by_date(_fr014(morning + posts("2026-12-21", "17:58", "18:30", "19:10")))["2026-12-21"]["line"]   # 12 hours, not a shift and a half
    assert by_date(_fr014(morning + posts("2026-12-21", "18:30", "19:40", "20:31")))["2026-12-21"]["line"]["second"]["until"] == "20:31"
    # the pure rule: a shift and a half from the first scan or post, with three posts two hours past the shift's end
    day = date(2026, 12, 21)
    one = [{"in": dt("2026-12-21", "06:56"), "out": dt("2026-12-21", "16:15")}]
    assert ls.second_shift({day: one}, ls.sessions(POSTS_21), lambda t: t.date(), 540) == {day: dt("2026-12-21", "22:11")}
    assert ls.second_shift({day: one}, ls.sessions(morning), lambda t: t.date(), 540) == {}
    assert ls.second_shift({day: one}, [{"start": dt("2026-12-21", "07:04"), "end": dt("2026-12-21", "22:11"), "posts": 20, "shift": "เช้า", "real": True}],
                           lambda t: t.date(), 540) == {}                                                   # sessions with no post times: nothing said


def test_a_day_the_scans_read_as_two_shifts_shows_what_line_says_since_it_needs_his_press():
    scans = [dt("2026-12-21", "06:56"), dt("2026-12-21", "22:20")]
    p = at.build_month("2026-12", {E1: MORNING}, {E1: scans}, [], {E1: ls.sessions(POSTS_21)})["people"][0]
    d = by_date(p)["2026-12-21"]
    assert d["ask_two"] is True and d["line"]["second"]["until"] == "22:11"      # owner, 29 Dec 2026: he presses ควบกะ by LINE
