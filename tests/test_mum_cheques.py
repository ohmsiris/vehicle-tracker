"""scripts/import_mum_cheques.py: what is taken off a cheque-sheet line (owner, 21 Dec 2026: the sheet named month M pays the bills of
M-1, so from 2026-11 a line takes off exactly the bills ticked under its payment on the เจ้าหนี้ร้านค้า page)."""
import importlib.util
import os

_spec = importlib.util.spec_from_file_location(
    "import_mum_cheques", os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts", "import_mum_cheques.py"))
mc = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(mc)

PAYMENTS = [
    {"id": 2, "shop": "บริษัท วิศวภัณฑ์ (1992) จำกัด", "paid_on": "2026-12-11", "method": "cheque", "cheque_no": "10094938"},
    {"id": 3, "shop": "บริษัท วิศวภัณฑ์ (1992) จำกัด", "paid_on": "2026-12-06", "method": "before", "cheque_no": None},
    {"id": 6, "shop": "โชคพัฒนา ปากเพรียว (โชคพัฒนาสระบุรี เซอร์วิส)", "paid_on": "2026-12-11", "method": "cheque", "cheque_no": "10096437"},
    {"id": 7, "shop": "หจก. สระบุรีวิบูลย์เจริญการไฟฟ้า", "paid_on": "2026-12-01", "method": "transfer", "cheque_no": None},
    {"id": 8, "shop": "ร้านอื่น", "paid_on": "2026-12-01", "method": "transfer", "cheque_no": None},
]
LINKS = [{"payment_id": 2, "amount": 20095}, {"payment_id": 2, "amount": 28057}, {"payment_id": 3, "amount": 91021},
         {"payment_id": 6, "amount": 60700}, {"payment_id": 7, "amount": 19627}, {"payment_id": 8, "amount": 500}]


def test_a_cheque_line_takes_off_only_the_bills_ticked_under_that_cheque():
    assert mc.ticked(["10094938"], mc.SHOPS["วิศวภัณฑ์"][0], PAYMENTS, LINKS) == 48152      # not the "before" payment of the same shop
    assert mc.ticked(["10096437"], mc.SHOPS["โชคพัฒนา"][0], PAYMENTS, LINKS) == 60700


def test_a_cheque_with_no_bills_ticked_takes_off_nothing():
    assert mc.ticked(["10096436"], mc.SHOPS["ปัญจบวร"][0], PAYMENTS, LINKS) == 0           # ปัญจบวร: no bills in the app -> all booked


def test_a_transfer_is_found_by_its_day_and_the_shop():
    assert mc.ticked(["โอน 2026-12-01"], mc.SHOPS["วิบูลย์เจริญ"][0], PAYMENTS, LINKS) == 19627   # not the other shop's transfer that day
    assert mc.ticked(["โอน 2026-12-02"], mc.SHOPS["วิบูลย์เจริญ"][0], PAYMENTS, LINKS) == 0


def test_sheet_lines_are_one_per_shop_and_month_and_the_special_lines_exist():
    keys = [(m, b, s) for m, b, s, _, _ in mc.SHEETS]
    assert len(keys) == len(set(keys))                    # source_id mum:<month>:<branch>:<shop> must be unique
    for k in list(mc.REFS) + list(mc.PAID_LATER) + list(mc.NO_VAT):
        assert k in keys
    assert not set(mc.REFS) & mc.PAID_LATER
    assert all(m >= "2026-11" for m, _, _ in mc.REFS)     # the months before stay as they were booked


def test_a_shop_paid_from_her_own_account_never_carries_vat():
    assert mc.SHOPS["วิบูลย์เจริญ"][2] is False            # owner, 24 Dec 2026: "never vat" -> the whole sheet amount is cost
    assert mc.SHOPS["วิศวภัณฑ์"][2] is False
