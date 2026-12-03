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
    e = ap.build("2026-11", "fac", FAC_LINES, POS, "30/11/2569 10:00")
    a = acc(e)
    assert a["5400"] == (12000, 0) and a["7100"] == (11000, 0) and a["6200"] == (9000, 0)       # refund is not a wage; เด็กรถ = 6200
    assert a["2400"] == (4000, 500)                                                              # savings paid back / held back
    assert a["1500"] == (0, 5000) and a["1510"] == (0, 1000) and a["7120"] == (0, 1500) and a["7400"] == (0, 200)
    assert a["4900"] == (0, 150) and a["7110"] == (0, 1800)
    net = sum(x["net"] for x in FAC_LINES if not x["held"])
    assert a["1100"] == (0, net)
    assert round(sum(v[0] for v in a.values()), 2) == round(sum(v[1] for v in a.values()), 2)
    assert e["source_id"] == "payroll:2026-11:FAC" and e["branch"] == "สระบุรี" and e["entry_date"] == "2026-11-25" and e["source"] == "payroll"
    assert ap.MARK in e["description"] and e["description"].endswith(f"[{e['digest'][:12]}]") and "3 คน" in e["description"]
    assert "(ส่งออก 30/11/2569 10:00)" in e["description"]
    assert ap.build("2026-11", "fac", FAC_LINES, POS, "01/12/2569 09:00")["digest"] == e["digest"]           # same figures, same digest
    assert ap.build("2026-11", "fac", FAC_LINES[1:], POS)["digest"] != e["digest"]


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
    """acc_entries with the live table's UNIQUE (source, source_id): an insert of a key already there fails like Postgres (23505)."""

    def __init__(self, existing=(), exports=None, lines=None):
        self.entries = [{"source": "payroll", **e} for e in existing]
        self.exports = exports if exports is not None else {"fac": {"at": "2026-11-30T03:00:00+00:00", "by": "owner", "fingerprint": "fp1"}}
        self.lines = list(lines if lines is not None else FAC_LINES)
        self.inserted, self.dropped = [], []
        self.fail_drop = False

    def install(self, monkeypatch):
        monkeypatch.setattr(ap, "_require", lambda: None)
        monkeypatch.setattr(ap, "_exports", lambda month: self.exports)
        monkeypatch.setattr(ap, "_lines", lambda month, form: [x for x in self.lines if x["form"] == form])
        monkeypatch.setattr(ap, "_positions", lambda: POS)
        monkeypatch.setattr(ap, "_existing", lambda month, form: [e for e in self.entries if e["source_id"] == ap.source_id(month, form)])
        monkeypatch.setattr(ac, "_insert_entries", self.insert)
        monkeypatch.setattr(ac.supabase, "delete", self.delete)
        monkeypatch.setattr(ac.supabase, "update", self.update)
        return self

    def keys(self):
        return sorted(e["source_id"] for e in self.entries)

    def insert(self, es):
        for e in es:
            if any((x["source"], x["source_id"]) == (e["source"], e["source_id"]) for x in self.entries):
                raise RuntimeError("23505 duplicate key value violates unique constraint acc_entries_source_source_id_key")
            self.inserted.append(e)
            self.entries.append({"id": e["id"], "source": e["source"], "source_id": e["source_id"], "description": e["description"]})

    def delete(self, table, match):
        assert table == "acc_entries"
        if "id" in match:
            ids = set(match["id"][4:-1].split(","))
            if self.fail_drop and "old" in ids:
                raise RuntimeError("down")
            self.dropped += sorted(ids)
            self.entries = [e for e in self.entries if e["id"] not in ids]
        else:
            self.entries = [e for e in self.entries if (e["source"], e["source_id"]) != (match["source"][3:], match["source_id"][3:])]

    def update(self, table, match, values):
        assert table == "acc_entries" and set(values) == {"source_id"}
        for e in self.entries:
            if e["id"] == match["id"][3:]:
                if any(x is not e and (x["source"], x["source_id"]) == (e["source"], values["source_id"]) for x in self.entries):
                    raise RuntimeError("23505 duplicate key")
                e["source_id"] = values["source_id"]


OLD = {"id": "old", "source_id": "payroll:2026-11:FAC", "description": f"... {ap.MARK} [deadbeef0000]"}


def test_booking_a_form_replaces_the_apps_older_entry_under_the_unique_key(monkeypatch):
    fake = Fake([OLD]).install(monkeypatch)
    out = ap.book_form("2026-11", "fac")
    assert out["written"] and out["replaces"] == 1 and fake.dropped == ["old"]
    assert fake.keys() == ["payroll:2026-11:FAC"] and fake.entries[0]["id"] != "old"
    assert "digest" not in fake.inserted[0] and fake.entries[0]["description"].endswith(ap.tag(out["entry"]["digest"]))
    again = ap.book_form("2026-11", "fac")                                      # the same figures again: nothing written
    assert again["skipped"] == "same" and not again["written"] and len(fake.inserted) == 1
    fake.exports["fac"]["fingerprint"] = "fp2"                                  # re-exported, same figures: still nothing
    assert ap.book_form("2026-11", "fac")["skipped"] == "same"


def test_a_person_moved_to_another_form_leaves_the_old_forms_entry(monkeypatch):
    fake = Fake(exports={"fac": {"fingerprint": "f"}, "drv": {"fingerprint": "d"}},
                lines=FAC_LINES + [line(DRV, form="drv", income=20000, sso=750)]).install(monkeypatch)
    ap.book_form("2026-11", "fac")
    ap.book_form("2026-11", "drv")
    fac_before = next(e for e in fake.entries if e["source_id"] == "payroll:2026-11:FAC")["description"]
    assert "3 คน" in fac_before
    fake.lines = [dict(x, form="drv") if x["employee_id"] == KID else x for x in fake.lines]   # เด็กรถ moved to the drivers' form,
    ap.after_export("2026-11", "drv")                                           # only drv re-exported; FAC's export is unchanged
    fac = next(e for e in fake.entries if e["source_id"] == "payroll:2026-11:FAC")["description"]
    drv = next(e for e in fake.entries if e["source_id"] == "payroll:2026-11:DRV")["description"]
    assert "2 คน" in fac and "2 คน" in drv and fake.keys() == ["payroll:2026-11:DRV", "payroll:2026-11:FAC"]


def test_a_form_everyone_left_loses_its_entry(monkeypatch):
    fake = Fake(exports={"kk": {"fingerprint": "k"}, "drv": {"fingerprint": "d"}}, lines=[line(KID, form="kk", income=9000, sso=450)]).install(monkeypatch)
    ap.book_form("2026-11", "kk")
    assert fake.keys() == ["payroll:2026-11:KK"]
    fake.lines = [dict(fake.lines[0], form="drv")]                              # the only person moved to the drivers' form
    ap.after_export("2026-11", "drv")
    assert fake.keys() == ["payroll:2026-11:DRV"]                               # KK's old entry is gone, not double-counted
    assert ap.book_form("2026-11", "kk") == {"written": False, "skipped": "empty", "entry": None, "replaces": 0}
    hq = Fake([{"id": "hq", "source_id": "payroll:2026-11:KK", "description": "จาก HQ"}], exports={"kk": {"fingerprint": "k"}}, lines=[]).install(monkeypatch)
    with pytest.raises(ap.HqMonth):
        ap.book_form("2026-11", "kk")
    assert hq.keys() == ["payroll:2026-11:KK"]


def test_a_key_taken_while_renaming_takes_the_new_entry_back_out(monkeypatch):
    fake = Fake([OLD]).install(monkeypatch)
    real = fake.update

    def race(table, match, values):                                             # HQ's file booked the key meanwhile
        fake.entries.append({"id": "hq", "source": "payroll", "source_id": values["source_id"], "description": "จาก HQ"})
        real(table, match, values)
    monkeypatch.setattr(ac.supabase, "update", race)
    with pytest.raises(RuntimeError, match="23505"):
        ap.book_form("2026-11", "fac")
    assert [e["id"] for e in fake.entries] == ["hq"]                            # one entry under the key, no ~new left over


def test_a_month_booked_from_hqs_pdf_needs_force(monkeypatch):
    fake = Fake([{"id": "hq", "source_id": "payroll:2026-11:FAC", "description": "เงินเดือน ... 11/2569 · ค่าจ้าง 1 · หัก 0 · สุทธิ 1"}]).install(monkeypatch)
    with pytest.raises(ap.HqMonth):
        ap.book_form("2026-11", "fac")
    assert fake.inserted == []
    assert ap.book_form("2026-11", "fac", force=True)["written"] and fake.dropped == ["hq"] and fake.keys() == ["payroll:2026-11:FAC"]


def test_a_failed_delete_takes_the_new_entry_back_out(monkeypatch):
    fake = Fake([OLD]).install(monkeypatch)
    fake.fail_drop = True
    with pytest.raises(RuntimeError):
        ap.book_form("2026-11", "fac")
    assert [e["id"] for e in fake.entries] == ["old"]


def test_a_failed_insert_leaves_the_old_entry_and_a_half_done_swap_is_cleared_next_time(monkeypatch):
    fake = Fake([OLD, {"id": "stale", "source_id": "payroll:2026-11:FAC~new", "description": "left by a crash"}]).install(monkeypatch)
    real = fake.insert

    def boom(es):
        raise RuntimeError("502")
    monkeypatch.setattr(ac, "_insert_entries", boom)
    with pytest.raises(RuntimeError):
        ap.book_form("2026-11", "fac")
    assert [e["id"] for e in fake.entries] == ["old"]                           # the stale ~new is gone, the old entry stays
    monkeypatch.setattr(ac, "_insert_entries", real)
    assert ap.book_form("2026-11", "fac")["written"] and fake.keys() == ["payroll:2026-11:FAC"]


def test_refused_before_the_first_app_month_or_for_a_form_not_exported(monkeypatch):
    Fake(exports={}).install(monkeypatch)
    with pytest.raises(ac.InvalidEntry, match="ก่อน 11/2569"):
        ap.book_form("2026-10", "fac")
    with pytest.raises(ac.InvalidEntry, match="ยังไม่ได้ส่งออก"):
        ap.book_form("2026-11", "fac")


def test_after_export_never_raises_and_books_every_exported_form(monkeypatch):
    monkeypatch.setattr(ap, "_exports", lambda m: {"fac": {}, "kk": {}})
    monkeypatch.setattr(ap, "book_form", lambda month, form: 1 / 0)
    ap.after_export("2026-11", "fac")
    calls = []
    monkeypatch.setattr(ap, "book_form", lambda month, form: calls.append((month, form)))
    ap.after_export("2026-10", "fac")                                           # an HQ month: not even tried
    ap.after_export("2026-11", "kk")
    assert calls == [("2026-11", "fac"), ("2026-11", "kk")]
    monkeypatch.setattr(ap, "_exports", lambda m: 1 / 0)                        # cannot read the exports: at least the one just made
    calls.clear()
    ap.after_export("2026-11", "drv")
    assert calls == [("2026-11", "drv")]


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
    with pytest.raises(ZeroDivisionError):                                      # at booking time: fail closed
        ap.app_booked("2026-11", "FAC", strict=True)


def test_the_drop_box_only_stores_hqs_pdf_of_a_month_the_pay_page_booked(monkeypatch):
    from app import inbox_r_payroll as rp
    monkeypatch.setattr(rp, "_app_booked", lambda month, grp: True)
    monkeypatch.setattr(ap, "booked_figures", lambda month, grp: {"wages": 1000.0, "net": 800.0})
    note = rp._app_note("2026-11", "FAC", {"gross": 1100.0, "net": 900.0, "reimburse": [100.0]})
    assert "ไม่ลงบัญชีซ้ำ" in note and "ตรงกัน" in note
    note = rp._app_note("2026-11", "FAC", {"gross": 1300.0, "net": 900.0, "reimburse": []})
    assert "ต่าง ค่าจ้าง +300" in note


def test_the_drop_box_never_books_hqs_file_over_the_pay_pages_entry(monkeypatch):
    from app import inbox_r_payroll as rp
    monkeypatch.setattr(ac, "_require", lambda: None)
    done = []
    monkeypatch.setattr(rp, "unbook", lambda p: done.append("unbook"))
    monkeypatch.setattr(ac, "_insert_entries", lambda es: done.append("insert"))
    preview = {"batches": [{"key": "payroll:2026-11:FAC", "entries": []}]}
    monkeypatch.setattr(ap, "_exports", lambda m: {"fac": {}})
    with pytest.raises(ac.InvalidEntry, match="ลงบัญชีจากหน้าคำนวณเงินเดือนแล้ว"):
        rp.book(preview, "f1")
    monkeypatch.setattr(ap, "_exports", lambda m: 1 / 0)                        # the database cannot say: refused too
    with pytest.raises(ZeroDivisionError):
        rp.book(preview, "f1")
    assert done == []
    monkeypatch.setattr(ap, "_exports", lambda m: {"fac": {}})
    rp.book({"batches": [{"key": "payroll:2026-10:FAC", "entries": []}]}, "f2")   # an HQ month books as before
    assert done == ["unbook", "insert"]
