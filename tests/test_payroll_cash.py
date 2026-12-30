"""สรุปเงินสด (app/payroll_cash.py, owner 30 Dec 2026): the cash to have ready per branch. The figures are December 2569's own, as his
paper and the booked files have them; no live database."""
from datetime import date
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app import payroll as pw, payroll_cash as pc, supabase

ROOT = Path(__file__).resolve().parent.parent
TODAY = date(2026, 12, 30)
FEED = {"mid": "midmonth", "end": "endmonth"}


def doc(branch, half, kind, written, read=None, status="ok", feed=True):
    return {"branch": branch, "feed": FEED[half] if feed else None, "kind": kind, "written_total": written if written is None else str(written),
            "read_total": str(written if read is None else read), "status": status}


KK, SRB = "แก่งคอย", "สระบุรี"
DOCS = [
    doc(KK, "end", "cover", 118656), doc(KK, "end", "expense", 16156), doc(KK, "end", "fuel", 52500), doc(KK, "end", "fuel", 50000),
    doc(KK, "end", "fuel_table", 102500, 91500, "mismatch", feed=False),                                       # the typed copy: never again
    doc(SRB, "end", "cover", 220916), doc(SRB, "end", "expense", 49658), doc(SRB, "end", "expense", 132016), doc(SRB, "end", "expense", 7538),
    doc(SRB, "end", "fuel", 25242), doc(SRB, "end", "fuel", 6462),
    doc(KK, "mid", "cover", 246111), doc(KK, "mid", "expense", 17911), doc(KK, "mid", "fuel", 54300), doc(KK, "mid", "fuel", 44900),
    doc(KK, "mid", "advance", None, 105000), doc(KK, "mid", "advance", 129000, 24000),
    doc(SRB, "mid", "cover", 444081, status="mismatch"), doc(SRB, "mid", "expense", 107198), doc(SRB, "mid", "expense", 53392), doc(SRB, "mid", "expense", 7827),
    doc(SRB, "mid", "fuel", 25664, 25464, "mismatch"), doc(SRB, "mid", "fuel", 4000),                          # one line misread by 200
    doc(SRB, "mid", "advance", 84000), doc(SRB, "mid", "advance", 138000, 54000, "mismatch"), doc(SRB, "mid", "advance", None, 102000),
    doc(SRB, "mid", "advance", 108000, 6000, "mismatch")]
SHEETS = {"drv": {"people": 37, "total": 109500.0}, "fac": {"people": 46, "total": 138000.0}, "kk": {"people": 43, "total": 129000.0}}


def answer(month="2026-12", ok=True, none=0):
    pay = lambda cash, bank: {"totals": {"pay": {"cash": {"net": cash, "people": 1}, "bank": {"net": bank, "people": 1}, "none": {"net": none, "people": 1 if none else 0}}}}
    return {"ready": True, "month": month, "forms": {"kk": pay(313165, 136310), "fac": pay(411357, 95352), "drv": pay(2700, 333043)},
            "export": {f: {"ok": ok, "n": 0 if ok else 2} for f in ("kk", "fac", "drv")}}


def values(half):
    return {r["key"]: (r["pay"]["value"], r["exp"]["value"]) for r in half["rows"]}


def test_december_is_his_paper_with_the_drivers_cash():
    got = pc.view(answer(), DOCS, [], SHEETS, TODAY)
    assert got["half"] == "end" and (got["end"]["from"], got["end"]["to"]) == ("11/12/2026", "25/12/2026")
    assert values(got["end"]) == {"KK": (313165, 118656), "SRB": (414057, 220916)} and got["end"]["notes"] == []
    assert sum(a + b for a, b in values(got["end"]).values()) == 1066794
    assert [b["value"] for b in got["end"]["bank"]] == [136310, 428395]
    assert got["end"]["rows"][1]["exp"]["parts"] == [["คชจ.", 189212], ["น้ำมัน", 31704]]


def test_mid_month_is_the_papers_covers_and_a_gap_is_said():
    got = pc.view(answer(), DOCS, [], SHEETS, TODAY)["mid"]
    assert values(got) == {"KK": (129000, 117111), "SRB": (246000, 198081)}                    # 246,111 and 444,081: the two covers
    assert (got["from"], got["to"], got["bank"]) == ("26/11/2026", "10/12/2026", None)
    assert got["notes"] == ["SRB: เบิกตามเอกสาร 246,000.00 แต่หน้าเบิกกลางเดือนมี 247,500.00 ต่างกัน 1,500.00"]
    off = [d if d["kind"] != "cover" else {**d, "written_total": "444111"} for d in DOCS if d["branch"] == SRB]
    p = pc.paper(off, SRB, "midmonth")
    assert (p["total"], p["gap"]) == (198081, 30) and "ต่างกัน 30.00" in pc.gap_note("SRB", p)[0]


def test_the_cover_picks_between_the_page_total_and_its_lines():
    pages = lambda cover: [doc(KK, "end", "cover", cover), doc(KK, "end", "expense", 100, 130, "mismatch"), doc(KK, "end", "fuel", 50)]
    assert [pc.paper(pages(c), KK, "endmonth")["total"] for c in (150, 180, 999)] == [150, 180, 150]
    assert pc.paper([doc(KK, "end", "expense", None, 70, "checked")], KK, "endmonth") == {"expense": 70, "fuel": 0, "advance": 0, "total": 70, "cover": None, "gap": None}


def test_what_is_not_in_is_missing_never_nought():
    files = [{"status": "read", "branches": [SRB], "half": "mid"}]
    got = pc.view(answer("2027-01"), [], files, {"drv": SHEETS["drv"], "kk": SHEETS["kk"]}, date(2027, 1, 12))
    assert got["half"] == "mid"
    kk, srb = got["mid"]["rows"]
    assert (kk["pay"]["value"], kk["pay"]["state"]) == (129000, "part") and (kk["exp"]["value"], kk["exp"]["why"]) == (None, "ยังไม่มีเอกสาร")
    assert srb["pay"]["value"] is None and "ช่าง" in srb["pay"]["why"] and srb["exp"]["why"] == "มีไฟล์แล้ว ยังไม่ลงบัญชี"
    assert values(got["end"]) == {"KK": (None, None), "SRB": (None, None)} and got["end"]["bank"][0]["why"] == "งวดยังไม่จบ"
    open_ = pc.view(answer(ok=False, none=500), DOCS, [], pw.ABSENT, TODAY)["end"]
    assert open_["rows"][1]["pay"]["state"] == "part" and "ค้าง 4 รายการ" in open_["rows"][1]["pay"]["why"] and "500.00" in open_["notes"][0]


def test_the_owner_only_and_what_is_read(monkeypatch):
    from app import main
    asked = []
    monkeypatch.setattr(pw, "load", lambda month, today, fresh=False: answer(month))
    monkeypatch.setattr(pw, "advance_sheets", lambda month: SHEETS)
    monkeypatch.setattr(supabase, "configured", lambda: True)
    monkeypatch.setattr(supabase, "select_all", lambda t, p, **k: asked.append((t, p)) or (DOCS if t == "acc_docs" else []))
    old = main.settings.app_token
    object.__setattr__(main.settings, "app_token", "owner-secret")
    try:
        c = TestClient(main.app)
        assert c.get("/api/payroll/cash?month=2026-12").status_code in (401, 403)
        got = c.get("/api/payroll/cash?month=2026-12", headers={"X-App-Token": "owner-secret"})
        assert got.status_code == 200 and values(got.json()["end"])["SRB"] == (414057, 220916)
        assert c.get("/api/payroll/cash?month=x", headers={"X-App-Token": "owner-secret"}).status_code == 400
    finally:
        object.__setattr__(main.settings, "app_token", old)
    assert {t for t, _p in asked} == {"acc_docs", "inbox_files"}


def test_the_cards_totals(tmp_path):
    from tests import test_payroll_page as page
    if page.NODE is None:
        pytest.skip("Node is not installed")
    js = (ROOT / "static" / "paycash.js").read_text(encoding="utf-8").split("function pwCashBox")[0]
    see = lambda data, half: page.run(js + f"\npwCashView(DATA, '{half}')", data, tmp_path)
    end = see(pc.view(answer(), DOCS, [], SHEETS, TODAY), "end")
    assert end["total"]["sum"] == {"value": 1066794, "state": "ok"} and end["bank"]["sum"]["value"] == 564705 and end["lacks"] == []
    assert [r["sum"]["value"] for r in end["list"]] == [431821, 634973] and round(end["bars"][1]["pay"] + end["bars"][1]["exp"]) == 100
    lack = see(pc.view(answer("2027-01"), [], [], {"kk": SHEETS["kk"]}, date(2027, 1, 12)), "mid")
    assert lack["total"]["sum"] == {"value": 129000, "state": "miss"} and lack["total"]["exp"]["value"] is None and lack["bank"] is None
    assert [x["state"] for x in lack["lacks"]] == ["carry", "miss", "miss", "miss"]
