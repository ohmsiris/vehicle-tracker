"""The scans read along a checked ใบลงเวลา (app/slip_scans.py; owner, 29 Dec 2026: "it should check if they really worked 9 hours or 12
hours that day" / "and the days they come and dont come as well" / "so that I can check if they worked full that day and basically if
the single scan is worth doing half day for")."""
from datetime import datetime

from app import slip_scans as ss

DAY = 9 * 60


def row(date, d_in="", d_out="", n_in="", n_out="", ot=0, status="written", worth=None):
    pairs = sum(1 for a in (d_in, n_in) if a)
    return {"date": date, "day": int(date[-2:]), "status": status, "d_in": d_in, "d_out": d_out, "n_in": n_in, "n_out": n_out, "ot": ot,
            "worth": float(pairs if worth is None else worth) if status in ("written", "marked") else 0.0}


def at(text):
    return datetime.strptime("2026-" + text, "%Y-%m-%d %H:%M")


def read(rows, *stamps):
    return {r["date"]: r for r in ss.read_along(rows, [at(s) for s in stamps], DAY)}


def test_a_twelve_hour_day_with_ot_three_is_held_against_twelve_hours():
    got = read([row("2026-12-08", "08:00", "20:00", ot=3)], "12-08 07:55", "12-08 19:58")["2026-12-08"]
    assert (got["verdict"], got["need"], got["minutes"]) == ("ok", 720, 723)
    assert [(s["in"], s["out"]) for s in got["shifts"]] == [(at("12-08 07:55"), at("12-08 19:58"))]


def test_a_slip_that_claims_twelve_hours_on_nine_scanned_is_less():
    got = read([row("2026-12-08", "08:00", "20:00", ot=3)], "12-08 08:00", "12-08 17:02")["2026-12-08"]
    assert (got["verdict"], got["short"]) == ("less", 720 - 542)


def test_a_plain_day_is_held_against_the_days_hours_not_the_handwriting():
    # 05:00 to 15:00 with no OT claims a day: 9 hours scanned is that day (SB-KK038, in at 05:30 every day)
    got = read([row("2026-12-02", "05:00", "15:00")], "12-02 05:30", "12-02 14:34")["2026-12-02"]
    assert (got["verdict"], got["need"]) == ("ok", 540)


def test_half_an_hour_under_is_the_same():
    assert read([row("2026-12-08", "08:00", "20:00", ot=3)], "12-08 08:10", "12-08 19:42")["2026-12-08"]["verdict"] == "ok"      # 11:32
    assert read([row("2026-12-08", "08:00", "20:00", ot=3)], "12-08 08:10", "12-08 19:39")["2026-12-08"]["verdict"] == "less"    # 11:29


def test_nights_are_read_on_the_row_they_are_written_on():
    # SB-KK067: the page paired 08:45 with 19:46 as a day shift; the slip says nights
    rows = [row("2026-12-07", n_in="20:00", n_out="08:00", ot=3), row("2026-12-08", n_in="20:00", n_out="08:00", ot=3)]
    got = read(rows, "12-07 19:47", "12-08 08:45", "12-08 19:46", "12-09 08:02")
    assert [(got[d]["verdict"], got[d]["minutes"]) for d in ("2026-12-07", "2026-12-08")] == [("ok", 778), ("ok", 736)]
    assert got["2026-12-08"]["shifts"][0]["out"] == at("12-09 08:02")


def test_two_shifts_with_a_rest_between_are_two_days_worked():
    # 2 แรง written 08:00-17:00 + 17:00-08:00; he went home and came back at 22:52: two shifts of nine hours
    got = read([row("2026-12-01", "08:00", "17:00", "17:00", "08:00"), row("2026-12-02", n_in="20:00", n_out="08:00", ot=3)],
               "12-01 07:55", "12-01 17:01", "12-01 22:52", "12-02 08:00", "12-02 19:52", "12-03 07:59")
    a = got["2026-12-01"]
    assert (a["verdict"], a["need"], a["minutes"], len(a["shifts"])) == ("ok", 1080, 546 + 548, 2)
    assert got["2026-12-02"]["verdict"] == "ok"


def test_a_scan_alone_stays_single_and_says_which_end_it_fits():
    rows = [row("2026-12-02", n_in="20:00", n_out="08:00", ot=3), row("2026-12-03", n_in="20:00", n_out="08:00", ot=3)]
    got = read(rows, "12-02 19:53", "12-03 19:51", "12-04 08:01")
    a = got["2026-12-02"]
    assert (a["verdict"], a["minutes"]) == ("single", 0)
    assert [(x["at"], x["end"], x["gap"]) for x in a["lone"]] == [(at("12-02 19:53"), "in", 7)]
    assert got["2026-12-03"]["verdict"] == "ok"


def test_a_lone_exit_is_the_exit():
    got = read([row("2026-12-10", "08:00", "20:00", ot=3)], "12-10 20:04")["2026-12-10"]
    assert got["verdict"] == "single" and got["lone"][0]["end"] == "out" and got["shifts"] == [{"in": at("12-10 20:04"), "out": None, "exit": True}]


def test_a_day_on_the_slip_with_no_scan_at_all():
    got = read([row("2026-12-04", "08:00", "20:00", ot=3)])["2026-12-04"]
    assert (got["verdict"], got["shifts"], got["minutes"]) == ("none", [], 0)


def test_a_day_the_slip_calls_off_with_scans_is_said_and_one_without_is_not_listed():
    rows = [row("2026-12-19", status="off"), row("2026-12-20", status="off"), row("2026-12-21", status="blank")]
    got = read(rows, "12-20 08:02", "12-20 19:52", "12-21 08:03")
    assert "2026-12-19" not in got
    assert (got["2026-12-20"]["verdict"], got["2026-12-20"]["minutes"]) == ("extra", 710)
    assert got["2026-12-21"]["verdict"] == "extra" and got["2026-12-21"]["shifts"][0]["out"] is None


def test_ot_time_written_in_the_second_pair_must_be_scanned_too():
    r = row("2026-12-03", "08:00", "17:00", "21:00", "23:00", ot=2, worth=1)
    less = read([r], "12-03 07:54", "12-03 17:02")["2026-12-03"]
    assert (less["verdict"], less["need"], less["short"]) == ("less", 660, 660 - 548)
    assert read([r], "12-03 07:54", "12-03 17:02", "12-03 20:58", "12-03 23:05")["2026-12-03"]["verdict"] == "ok"


def test_scans_at_other_hours_than_the_slips_are_still_one_shift():
    # he typed 08:00-17:00 for a day the scans put at 16:00-23:36 (SB-KK055, 07/12)
    got = read([row("2026-12-07", "08:00", "17:00")], "12-07 16:00", "12-07 23:36")["2026-12-07"]
    assert (got["verdict"], got["minutes"], got["short"], len(got["shifts"])) == ("less", 456, 84, 1)


def test_a_finger_pressed_twice_is_one_scan():
    got = read([row("2026-12-08", "08:00", "20:00", ot=3)], "12-08 07:55", "12-08 07:56", "12-08 19:58", "12-08 20:10")["2026-12-08"]
    assert (got["verdict"], len(got["shifts"])) == ("ok", 1)


def test_a_day_only_marked_on_the_slip_is_checked_for_coming_alone():
    rows = [row("2026-12-08", status="marked"), row("2026-12-09", status="marked")]
    got = read(rows, "12-08 08:55", "12-08 16:58")
    assert (got["2026-12-08"]["verdict"], got["2026-12-09"]["verdict"]) == ("ok", "none")


def test_totals_count_days_on_both_sides():
    rows = [row("2026-12-01", "08:00", "17:00", "17:00", "08:00"), row("2026-12-03", "08:00", "20:00", ot=3), row("2026-12-04", "08:00", "20:00", ot=3),
            row("2026-12-05", status="off"), row("2026-12-06", "08:00", "17:00")]
    reads = ss.read_along(rows, [at(s) for s in ("12-01 07:55", "12-01 17:01", "12-01 22:52", "12-02 08:00", "12-03 08:00", "12-05 08:00", "12-05 17:00", "12-06 08:01")], DAY)
    assert ss.totals(reads) == {"slip_dates": 4, "slip_days": 5.0, "scan_dates": 4, "both": 3, "slip_only": 1, "scan_only": 1, "single": 2, "less": 0}


def test_a_night_that_runs_into_a_day_shares_the_scan_at_the_join():
    # SB-KK052: 30/11 20:00-08:00 then 01/12 08:00-20:00 -- the 08:00 scan ends the night and opens the day
    rows = [row("2026-11-30", n_in="20:00", n_out="08:00", ot=3), row("2026-12-01", "08:00", "20:00", ot=3)]
    got = read(rows, "11-30 19:53", "12-01 08:00", "12-01 19:58")
    assert [(got[d]["verdict"], got[d]["minutes"]) for d in ("2026-11-30", "2026-12-01")] == [("ok", 727), ("ok", 718)]


def test_the_exit_of_the_night_before_the_period_is_not_a_scan_on_a_day_off():
    rows = [row("2026-11-26", status="off"), row("2026-11-27", "08:00", "20:00", ot=3)]
    stamps = [at("11-26 08:12"), at("11-27 07:58"), at("11-27 20:00")]
    assert [r["date"] for r in ss.read_along(rows, stamps, DAY, first=datetime(2026, 11, 26).date())] == ["2026-11-27"]
    assert [r["date"] for r in ss.read_along(rows, stamps, DAY)] == ["2026-11-26", "2026-11-27"]


def test_a_shift_that_ends_after_the_last_scan_loaded_waits_for_the_next_file():
    rows = [row("2026-12-24", n_in="20:00", n_out="08:00", ot=3), row("2026-12-25", n_in="20:00", n_out="08:00", ot=3)]
    stamps = [at("12-24 19:50"), at("12-25 08:01"), at("12-25 19:49")]
    got = {r["date"]: r["verdict"] for r in ss.read_along(rows, stamps, DAY, loaded_to=at("12-25 22:39"))}
    assert got == {"2026-12-24": "ok", "2026-12-25": "wait"}
    # ... and a day wholly after it is not "no scan"
    assert [r["verdict"] for r in ss.read_along([row("2026-12-26", "08:00", "20:00")], [], DAY, loaded_to=at("12-25 22:39"))] == ["wait"]
    assert [r["verdict"] for r in ss.read_along(rows, stamps, DAY)] == ["ok", "single"]
