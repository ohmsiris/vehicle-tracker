"""หักในงวด (owner, 27 Dec 2026: "it should show before I press confirm ... a dropdown for me to check"): a ใบเตือน may say which pay
round its fine is taken in (employee_documents.content.deduct_month); the pay page takes it in that round, and only there. A letter
that says nothing is taken in the round of its own date, as before. Pure: made-up rows, no database."""
from app import payroll as pw
from tests.test_payroll import MONTH, TODAY, emp, one, rule, src        # MONTH = 2026-11 (26 Oct - 25 Nov)


def letter(i, day, amount=500, **kw):
    return {"id": i, "employee_id": "A", "doc_date": day, "status": "signed", "penalty": amount, **kw}


def cell(docs, month=MONTH):
    out = pw.build(src(employees=[emp("A")], rules=[rule("A")], penalties=docs), month, TODAY)
    return one(out, "A")["cells"]["penalty"]


def test_a_letter_that_names_a_later_round_is_not_taken_in_its_own():
    assert cell([letter(1, "2026-11-03", deduct="2026-12")])["state"] == "na"


def test_a_letter_dated_before_the_period_is_taken_in_the_round_it_names():
    c = cell([letter(1, "2026-10-20", 2000, deduct="2026-11")])
    assert (c["state"], c["value"]) == ("ok", 2000)
    assert c["note"] == "ใบเตือน 20/10/2026 2,000 (เลือกหักในงวดนี้)"


def test_a_letter_that_names_its_own_round_reads_as_before():
    assert cell([letter(1, "2026-11-03", deduct="2026-11")])["note"] == "ใบเตือน 03/11/2026 500"


def test_an_older_letter_with_no_round_named_stays_in_its_own_round():
    assert cell([letter(1, "2026-10-20")])["state"] == "na"
    assert cell([letter(1, "2026-10-20", deduct="bad")])["state"] == "na"        # a value that is no month names nothing


def test_the_letters_are_read_far_enough_back_to_find_a_fine_moved_here():
    start, _ = pw.period_bounds(MONTH)
    assert (start - pw.fine_since(start)).days >= 3 * 31 and "deduct:content->deduct_month" in pw.SELECTS["employee_documents"]
