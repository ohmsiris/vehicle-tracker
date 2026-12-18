"""ตำแหน่งร้าน (owner 17-18 Dec 2026): reading the drivers' messages, placing them on the truck's GPS, and a shop's pin state."""
from datetime import datetime, timedelta

from app import shop_pins as sp
from app.cartrack import THAI_TZ

CUST = [{"id": 100 + n, "seq": n, "name": name} for n, name in enumerate(
    ["", "ร้านขายส่ง (ตลาดหนองแค)", "ตลาดหนองแค", "Before Birthday", "ป้าติ๋ม อาหารตามสั่ง", "ลุงจ่อย ลาบก้อย", "Esso",
     "อ้อย แพปลา", "อึ่ง แพปลา", "ก๋วยเตี๋ยวไก่", "ก๋วยเตี๋ยวไก่"], start=0) if n]


def at(hms: str) -> datetime:
    h, m, s = (int(x) for x in hms.split(":"))
    return datetime(2026, 12, 18, h, m, s, tzinfo=THAI_TZ)


# ------------------------------------------------------------------ messages
def test_numbers_single_range_list_and_thai_digits():
    assert sp.numbers_in("54") == [54]
    assert sp.numbers_in("28-37") == list(range(28, 38))
    assert sp.numbers_in("9 10, 11") == [9, 10, 11]
    assert sp.numbers_in("๑๒") == [12]
    assert sp.numbers_in("ร้าน 5") == [5]
    assert sp.numbers_in("5 5") == [5]                          # the same shop twice in one message is once


def test_a_backwards_or_huge_range_is_its_two_ends():
    assert sp.numbers_in("37-28") == [37, 28]
    assert sp.numbers_in("1-500") == [1, 500]


def test_a_number_is_the_shop_with_that_sheet_number():
    assert sp.read_message("4", CUST) == [{"customer_id": 104, "how": "number"}]
    assert [r["customer_id"] for r in sp.read_message("7-8", CUST)] == [107, 108]


def test_a_number_not_on_the_sheet_waits_for_the_owner():
    assert sp.read_message("99", CUST) == [{"customer_id": None, "how": "number"}]
    assert [r["customer_id"] for r in sp.read_message("8-99", CUST)] == [108]          # a range too long: its ends, 99 is not a shop


def test_names_match_one_shop_only():
    assert sp.read_message("ป้าติ๋ม", CUST)[0]["customer_id"] == 104
    assert sp.read_message("before", CUST)[0]["customer_id"] == 103
    assert sp.read_message("แพปลาอ้อย", CUST)[0]["customer_id"] == 107      # word order swapped: closest name
    assert sp.read_message("ก๋วยเตี๋ยวไก่", CUST)[0]["customer_id"] is None    # two shops of that name: the owner picks
    assert sp.read_message("ปิดร้าน", CUST)[0]["customer_id"] is None


# ------------------------------------------------------------------ placing on the GPS
def track(*legs):
    """legs: ("still", start, end, lat, lng) or ("drive", start, end) -> events every 10 s."""
    out = []
    for leg in legs:
        t, end = at(leg[1]), at(leg[2])
        while t < end:
            if leg[0] == "still":
                out.append({"event_ts": t.isoformat(), "latitude": leg[3], "longitude": leg[4], "speed": 0})
            else:
                out.append({"event_ts": t.isoformat(), "latitude": 14.30 + (t - at(leg[1])).seconds * 1e-5, "longitude": 100.80, "speed": 40})
            t += timedelta(seconds=10)
    return out


MARKET = (14.3426, 100.8671)
SHOP = (14.3165, 100.8379)


def test_a_burst_at_one_stop_all_get_that_stop():
    stills = sp.standstills(sp.points_of(track(("drive", "08:00:00", "08:20:00"), ("still", "08:20:00", "08:30:00", *MARKET),
                                                ("drive", "08:30:00", "08:40:00"))))
    for t in ("08:25:26", "08:25:31", "08:25:38", "08:25:45"):
        p = sp.place_at(at(t), stills)
        assert p["place"] == "stood" and (p["lat"], p["lng"]) == MARKET


def test_sent_after_pulling_away_goes_to_the_stop_just_left():
    stills = sp.standstills(sp.points_of(track(("still", "07:40:00", "07:44:00", *SHOP), ("drive", "07:44:00", "08:00:00"))))
    p = sp.place_at(at("07:47:00"), stills)
    assert p["place"] == "before" and (p["lat"], p["lng"]) == SHOP


def test_a_red_light_just_before_is_not_the_shop():
    stills = sp.standstills(sp.points_of(track(("still", "07:40:00", "07:44:00", *SHOP), ("drive", "07:44:00", "07:46:00"),
                                                ("still", "07:46:00", "07:46:10", 14.40, 100.90), ("drive", "07:46:10", "08:00:00"))))
    p = sp.place_at(at("07:47:30"), stills)
    assert (p["lat"], p["lng"]) == SHOP


def test_driving_with_no_stop_just_before_is_unplaced():
    stills = sp.standstills(sp.points_of(track(("still", "07:00:00", "07:05:00", *SHOP), ("drive", "07:05:00", "08:00:00"))))
    assert sp.place_at(at("07:30:00"), stills)["place"] == "none"


def test_no_positions_that_day():
    rows = sp.place_rows([{"id": 1, "sent_at": at("08:00:00").isoformat()}], [])
    assert rows[0]["place"] == "nogps"


# ------------------------------------------------------------------ a shop over the days
def chk(day, ll, sent="08:00"):
    return {"day": day, "lat": ll[0], "lng": ll[1], "sent_at": f"{day}T{sent}:00+07:00"}


NEAR = (SHOP[0] + 0.0002, SHOP[1])                  # ~22 m away: the same spot
FAR = (SHOP[0] + 0.01, SHOP[1])                     # ~1.1 km away


def test_three_days_at_one_spot_is_ready():
    st = sp.shop_state([chk("2026-12-16", SHOP), chk("2026-12-17", NEAR), chk("2026-12-18", SHOP)], None)
    assert st["status"] == "ready" and st["cand"] == {"lat": SHOP[0], "lng": SHOP[1]} and st["spread_m"] <= 30


def test_fewer_days_wait():
    assert sp.shop_state([chk("2026-12-17", SHOP), chk("2026-12-18", NEAR)], None)["status"] == "few"
    assert sp.shop_state([chk("2026-12-18", SHOP), chk("2026-12-18", NEAR, "09:00")], None)["status"] == "few"   # one day, twice


def test_different_spots_on_different_days_clash():
    assert sp.shop_state([chk("2026-12-17", SHOP), chk("2026-12-18", FAR)], None)["status"] == "clash"


def test_a_clear_majority_spot_is_still_ready():
    st = sp.shop_state([chk("2026-12-15", SHOP), chk("2026-12-16", SHOP), chk("2026-12-17", NEAR), chk("2026-12-18", FAR)], None)
    assert st["status"] == "ready" and st["cand"]["lat"] == SHOP[0]


def test_a_confirmed_pin_wins_and_says_how_far_the_newest_check_in_is():
    st = sp.shop_state([chk("2026-12-17", SHOP), chk("2026-12-18", FAR)], SHOP)
    assert st["status"] == "pin" and st["far_m"] > 1000


def test_never_sent():
    assert sp.shop_state([], None)["status"] == "none"


def test_sent_but_never_placed_is_few():
    assert sp.shop_state([{"day": "2026-12-18", "lat": None, "lng": None}], None)["status"] == "few"


# ------------------------------------------------------------------ the page is the owner's alone
def test_the_endpoints_are_owner_only(monkeypatch):
    from fastapi.testclient import TestClient
    from app import main
    object.__setattr__(main.settings, "app_token", "secret")
    monkeypatch.setattr(main.supabase, "configured", lambda: True)
    c = TestClient(main.app)
    assert c.get("/api/gps/shops").status_code == 403
    assert c.get("/api/gps/shops", headers={"x-app-token": "nope"}).status_code == 403
    assert c.post("/api/gps/shops/confirm", json={"customer_ids": [1]}, headers={"x-app-token": "nope"}).status_code == 403
    assert c.put("/api/gps/shops/pin", json={"customer_id": 1}, headers={"x-app-token": "nope"}).status_code == 403
    assert c.put("/api/gps/shops/driver", json={}, headers={"x-app-token": "nope"}).status_code == 403


def test_an_account_marked_not_a_driver_is_hidden_and_never_read(monkeypatch):
    rows = {"shop_checkin_drivers": [{"user_id": "Uaaa", "route_id": 14, "not_driver": False},
                                     {"user_id": "Uohm", "route_id": None, "not_driver": True}],
            "line_messages": [{"user_id": "Uohm", "display_name": "Ohm", "event_at": "2026-12-18T01:00:00+00:00"},
                              {"user_id": "Unew", "display_name": "สมชาย", "event_at": "2026-12-18T01:00:00+00:00"},
                              {"user_id": "Uaaa", "display_name": "ปรีชา", "event_at": "2026-12-18T01:00:00+00:00"}]}
    monkeypatch.setattr(sp.supabase, "select", lambda table, params=None: list(rows.get(table, [])))
    monkeypatch.setattr(sp.supabase, "select_all", lambda table, params, page=1000: list(rows.get(table, [])))
    assert [d["user_id"] for d in sp.linked(fresh=True)] == ["Uaaa"]
    assert [s["user_id"] for s in sp.senders([])] == ["Unew"]
    sp._linked.update(rows=None, at=0.0)
