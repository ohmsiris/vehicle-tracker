"""Bins as records (app/bins.py)."""
import pytest

from app import bins as bn


def test_parse_keeps_the_letter_and_the_unnumbered():
    found, rest = bn.parse("V200-1805, S200-0412, 500L, T800")
    assert [(b["model"], b["size"], b["num"], b["number"]) for b in found] == [("V", 200, 1805, "1805"), ("S", 200, 412, "0412")]
    assert rest == "500L, T800"
    assert bn.code(found[1]) == "S200-0412"


def test_clean_and_text():
    assert bn.clean({"model": "v", "size": "200", "number": "0412"}) == {"model": "V", "size": 200, "num": 412, "number": "0412"}
    with pytest.raises(bn.BinError):
        bn.clean({"model": "V", "size": "", "number": "1"})
    assert bn.text_for([{"model": "V", "size": 450, "num": 3, "number": "3"}, {"model": "S", "size": 200, "num": 9, "number": "9"}], "500L") \
        == "S200-9, V450-3, 500L"


def test_a_bin_on_two_sheets_is_a_clash_on_the_second():
    custs = [{"id": 1, "bins_legacy": "V200-1787"}, {"id": 2, "bins_legacy": "V200-1787, C200-5"}]
    have = {1: [{"model": "V", "size": 200, "num": 1787}], 2: [{"model": "C", "size": 200, "num": 5}]}
    assert bn.clashes_for(custs, have) == {2: ["V200-1787"]}


class _FakeDb:
    def __init__(self, bins, custs):
        self.bins, self.custs, self.moves = bins, custs, []

    def select(self, table, params):
        if table == "bins":
            return [dict(b) for b in self.bins if f"eq.{b['id']}" == params.get("id")]
        if table == "sale_route_customers":
            return [{"bins_other": c.get("bins_other")} for c in self.custs if f"eq.{c['id']}" == params.get("id")]
        return []

    def select_all(self, table, params):
        if table == "bins":
            ids = params["customer_id"][4:-1].split(",")
            return [dict(b) for b in self.bins if str(b["customer_id"]) in ids]
        if table == "sale_route_customers":
            want = params["active"] == "eq.true"
            return [c for c in self.custs if c["active"] == want and f"eq.{c['route_id']}" == params["route_id"]]
        return []

    def update(self, table, where, values):
        rows = self.bins if table == "bins" else self.custs
        for r in rows:
            if f"eq.{r['id']}" == where["id"]:
                r.update(values)

    def insert(self, table, rows):
        self.moves += rows
        return rows


def test_return_bin_takes_it_off_the_shop_and_keeps_the_move(monkeypatch):
    from app import supabase
    db = _FakeDb([{"id": 7, "model": "V", "size": 200, "num": 2082, "number": "2082", "customer_id": 171, "since": "2026-05-27"}],
                 [{"id": 171, "route_id": 3, "name": "ร้าน", "active": False, "bins": "V200-2082"}])
    for name in ("select", "select_all", "update", "insert"):
        monkeypatch.setattr(supabase, name, getattr(db, name))
    out = bn.return_bin(7, "เจ้าของ", "2026-12-17")
    assert out["code"] == "V200-2082"
    assert db.bins[0]["customer_id"] is None and db.bins[0]["since"] == "2026-12-17"
    assert db.moves == [{"bin_id": 7, "from_customer": 171, "to_customer": None, "at": db.moves[0]["at"], "who": "เจ้าของ", "note": "เก็บคืน"}]
    assert db.custs[0]["bins"] is None
    with pytest.raises(bn.BinError):
        bn.return_bin(7)


def test_dates_are_kept_in_ce():
    from datetime import date
    from app.customers import be_date, ce_iso
    assert ce_iso("2569-05-27") == "2026-05-27"
    assert ce_iso("2026-05-27") == "2026-05-27"
    assert ce_iso("") is None and ce_iso("27/05/2569") is None
    assert be_date(date(2569, 5, 27)) == "2026-05-27"
    assert be_date("27/05/2569") == "2026-05-27"
