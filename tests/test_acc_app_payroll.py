"""The salaries booked from the pay page's exported forms (app/acc_app_payroll.py; owner, 3 Dec 2026: "you havent put in the salary")."""
import pytest

from app import acc_app_payroll as ap
from app import accounting as ac

DRV, FAC, OFF, KID = "e-drv", "e-fac", "e-off", "e-kid"
POS = {DRV: "พนักงานขับรถสาย", FAC: "ฝ่ายผลิต", OFF: "เสมียน", KID: "เด็กรถ"}


def line(eid, form="fac", held=False, **kw):
    z = {k: 0 for k in ("refund", "income", "savings", "advance", "loan", "loan_card", "common", "penalty", "other", "sso", "deductions", "net")}
    z.update(kw)
    z["deductions"] = z["savings"] + z["advance"] + z["loan"] + z["common"] + z["penalty"] + z["other"] + z["sso"]
    z["net"] = z["income"] - z["deductions"]
    return {"employee_id": eid, "form": form, "held": held, **z}


FAC_LINES = [line(FAC, income=12000, savings=500, advance=3000, loan=2500, loan_card=1500, common=200, penalty=100, other=50, sso=600),
             line(OFF, income=15000, refund=4000, sso=750),                  # 4,000 of savings paid back inside income
             line(KID, income=9000, advance=2000, sso=450),
             line(DRV, held=True, income=99999)]                             # held: not handed out, not booked


def acc(e):
    out = {}
    for ln in e["lines"]:
        out.setdefault(ln["account"], [0.0, 0.0])
        out[ln["account"]][0] += ln["debit"]
        out[ln["account"]][1] += ln["credit"]
    return {k: tuple(round(x, 2) for x in v) for k, v in out.items()}


def test_an_exported_form_books_wages_by_person_and_every_deduction_to_its_account():
    e = ap.build("2026-11", "fac", FAC_LINES, POS, "abcdef1234567890", "30/11/2569 10:00")
    a = acc(e)
    assert a["5400"] == (12000, 0) and a["7100"] == (11000, 0) and a["6200"] == (9000, 0)       # refund is not a wage; เด็กรถ = 6200
    assert a["2400"] == (4000, 500)                                                              # savings paid back / held back
    assert a["1500"] == (0, 5000) and a["1510"] == (0, 1000) and a["7120"] == (0, 1500) and a["7400"] == (0, 200)
    assert a["4900"] == (0, 150) and a["7110"] == (0, 1800)
    net = sum(x["net"] for x in FAC_LINES if not x["held"])
    assert a["1100"] == (0, net)
    assert round(sum(v[0] for v in a.values()), 2) == round(sum(v[1] for v in a.values()), 2)
    assert e["source_id"] == "payroll:2026-11:FAC" and e["branch"] == "สระบุรี" and e["entry_date"] == "2026-11-25" and e["source"] == "payroll"
    assert ap.MARK in e["description"] and "[abcdef123456]" in e["description"] and "3 คน" in e["description"]


def test_kaeng_khoi_and_drivers_forms_go_to_their_branch_and_key():
    k = ap.build("2026-11", "kk", [line(FAC, form="kk", income=8000, net=8000)], POS)
    d = ap.build("2026-11", "drv", [line(DRV, form="drv", income=20000, advance=3000)], POS)
    assert (k["source_id"], k["branch"]) == ("payroll:2026-11:KK", "แก่งคอย")
    assert (d["source_id"], d["branch"]) == ("payroll:2026-11:DRV", "สระบุรี") and acc(d)["6200"] == (20000, 0)


def test_lines_that_do_not_add_up_or_nothing_to_book_are_refused():
    bad = line(FAC, income=1000)
    bad["net"] = 900
    with pytest.raises(ac.InvalidEntry, match="ไม่ลงตัว"):
        ap.build("2026-11", "fac", [bad], POS)
    with pytest.raises(ac.InvalidEntry, match="ไม่มีรายการ"):
        ap.build("2026-11", "fac", [line(FAC, held=True, income=5)], POS)


class Fake:
    def __init__(self, existing=(), exports=None):
        self.entries = [dict(e) for e in existing]
        self.exports = exports if exports is not None else {"fac": {"at": "2026-11-30T03:00:00+00:00", "by": "owner", "fingerprint": "fp-new-123456789"}}
        self.inserted, self.dropped = [], []

    def install(self, monkeypatch, fail_drop=False):
        monkeypatch.setattr(ap, "_require", lambda: None)
        monkeypatch.setattr(ap, "_exports", lambda month: self.exports)
        monkeypatch.setattr(ap, "_lines", lambda month, form: [x for x in FAC_LINES if x["form"] == form])
        monkeypatch.setattr(ap, "_positions", lambda: POS)
        monkeypatch.setattr(ap, "_existing", lambda month, form: [e for e in self.entries if e["source_id"] == ap.source_id(month, form)])

        def insert(es):
            self.inserted += es
            self.entries += [{"id": e["id"], "source_id": e["source_id"], "description": e["description"]} for e in es]
        monkeypatch.setattr(ap, "_insert_entries", insert)

        def drop(ids):
            if fail_drop and any(i in ("old",) for i in ids):
                raise RuntimeError("down")
            self.dropped += ids
            self.entries = [e for e in self.entries if e["id"] not in ids]
        monkeypatch.setattr(ap, "_drop", drop)


def test_booking_a_form_replaces_the_apps_older_entry_new_first(monkeypatch):
    fake = Fake([{"id": "old", "source_id": "payroll:2026-11:FAC", "description": f"... {ap.MARK} [fp-old]"}])
    fake.install(monkeypatch)
    out = ap.book_form("2026-11", "fac")
    assert out["written"] and out["replaces"] == 1 and fake.dropped == ["old"]
    assert [e["source_id"] for e in fake.entries] == ["payroll:2026-11:FAC"] and "[fp-new-12345]" in fake.entries[0]["description"]
    again = ap.book_form("2026-11", "fac")                                      # the same export again: nothing written
    assert again["skipped"] == "same" and not again["written"] and len(fake.inserted) == 1


def test_a_month_booked_from_hqs_pdf_needs_force(monkeypatch):
    fake = Fake([{"id": "hq", "source_id": "payroll:2026-11:FAC", "description": "เงินเดือน ... 11/2569 · ค่าจ้าง 1 · หัก 0 · สุทธิ 1"}])
    fake.install(monkeypatch)
    with pytest.raises(ap.HqMonth):
        ap.book_form("2026-11", "fac")
    assert fake.inserted == []
    assert ap.book_form("2026-11", "fac", force=True)["written"] and fake.dropped == ["hq"]


def test_a_failed_delete_takes_the_new_entry_back_out(monkeypatch):
    fake = Fake([{"id": "old", "source_id": "payroll:2026-11:FAC", "description": f"{ap.MARK} [x]"}])
    fake.install(monkeypatch, fail_drop=True)
    with pytest.raises(RuntimeError):
        ap.book_form("2026-11", "fac")
    assert [e["id"] for e in fake.entries] == ["old"]


def test_refused_before_the_first_app_month_or_for_a_form_not_exported(monkeypatch):
    Fake(exports={}).install(monkeypatch)
    with pytest.raises(ac.InvalidEntry, match="ก่อน 11/2569"):
        ap.book_form("2026-10", "fac")
    with pytest.raises(ac.InvalidEntry, match="ยังไม่ได้ส่งออก"):
        ap.book_form("2026-11", "fac")


def test_after_export_never_raises(monkeypatch):
    monkeypatch.setattr(ap, "book_form", lambda month, form: 1 / 0)
    ap.after_export("2026-11", "fac")
    calls = []
    monkeypatch.setattr(ap, "book_form", lambda month, form: calls.append((month, form)))
    ap.after_export("2026-10", "fac")                                           # an HQ month: not even tried
    ap.after_export("2026-11", "kk")
    assert calls == [("2026-11", "kk")]


def test_the_job_books_every_exported_form_and_leaves_hq_keys_alone(monkeypatch):
    monkeypatch.setattr(ac, "has_v41", lambda: True)
    monkeypatch.setattr(ap, "_months_to_check", lambda: ["2026-11"])
    monkeypatch.setattr(ap, "_exports", lambda m: {"drv": {}, "fac": {}, "kk": {}})

    def book(month, form):
        if form == "drv":
            raise ap.HqMonth("hq")
        return {"written": form == "fac"}
    monkeypatch.setattr(ap, "book_form", book)
    ap._auto["at"] = 0.0
    assert ap.auto_book() == ["payroll:2026-11:FAC"]
    assert ap.auto_book() == []                                                 # at most once an hour


def test_app_booked_only_from_the_first_month_and_for_an_exported_form(monkeypatch):
    monkeypatch.setattr(ap, "_exports", lambda m: {"fac": {}, "kk": {}})
    assert ap.app_booked("2026-11", "FAC") and ap.app_booked("2026-11", "KK") and not ap.app_booked("2026-11", "DRV")
    assert not ap.app_booked("2026-10", "FAC")
    monkeypatch.setattr(ap, "_exports", lambda m: 1 / 0)
    assert not ap.app_booked("2026-11", "FAC")


def test_the_drop_box_only_stores_hqs_pdf_of_a_month_the_pay_page_booked(monkeypatch):
    from app import inbox_r_payroll as rp
    monkeypatch.setattr(rp, "_app_booked", lambda month, grp: True)
    monkeypatch.setattr(ap, "booked_figures", lambda month, grp: {"wages": 1000.0, "net": 800.0})
    note = rp._app_note("2026-11", "FAC", {"gross": 1100.0, "net": 900.0, "reimburse": [100.0]})
    assert "ไม่ลงบัญชีซ้ำ" in note and "ตรงกัน" in note
    note = rp._app_note("2026-11", "FAC", {"gross": 1300.0, "net": 900.0, "reimburse": []})
    assert "ต่าง ค่าจ้าง +300" in note
