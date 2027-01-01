import pytest

from app import tax_invoices as ti, users

CUST = {"P": {"code": "P", "name": "CP ซิลเลอร์", "mode": "kg"}, "07": {"code": "07", "name": "CPF ศูนย์จำหน่าย", "mode": "kg"},
        "02": {"code": "02", "name": "ซันฟู้ด", "mode": "total"}, "18": {"code": "18", "name": "นครหลวงคอนกรีต", "mode": "kg"}}
PRICES = [{"code": "P", "price": 0.45, "from_date": "2025-08-01"}, {"code": "P", "price": 0.51, "from_date": "2026-07-01"},
          {"code": "07", "price": 0.51, "from_date": "2026-07-01"}]


@pytest.mark.parametrize("text, doc_no, kind, code", [
    ("เลขที่   SRI-2569-10001", "SRI-2569-10001", "invoice", "P"),             # five digits after the year: CP ซิลเลอร์
    ("SRI-2569-0710001", "SRI-2569-0710001", "invoice", "07"),
    ("เลขที่   SRI-2569 - 1008009", "SRI-2569-1008009", "invoice", "10"),        # spaces round the dash (typed by hand in the sheet)
    ("เลขที่   SRI-2568-18-06008", "SRI-2568-18-06008", "invoice", "18"),        # the code between dashes
    ("IV-2569-0210", "IV-2569-0210", "invoice", "02"),                            # ซันฟู้ด, one a month
    ("เลขที่   IV-2569-0510001", "IV-2569-0510001", "invoice", "05"),
    ("CN2569/010", "CN2569/010", "credit_note", None),
])
def test_the_number_tells_the_customer(text, doc_no, kind, code):
    p = ti.parse_number(text)
    assert (p["doc_no"], p["kind"], p["code"]) == (doc_no, kind, code)


def test_next_number_keeps_the_width():
    assert ti.next_number("SRI-2569-10009") == "SRI-2569-10010"
    assert ti.next_number("SRI-2569-0710099") == "SRI-2569-0710100"
    assert ti.next_number("CN2569/010") == "CN2569/011"
    assert ti.parse_number("hello") is None


def test_amount_vat_and_total_like_the_sheet():
    assert ti.compute(13800, 0.51) == {"amount": 7038.0, "vat": 492.66, "total": 7530.66}
    assert ti.compute(None, None, 193414.5) == {"amount": 193414.5, "vat": 13539.02, "total": 206953.52}


def test_price_from_its_date():
    assert ti.price_on(PRICES, "P", "2026-06-30") == 0.45
    assert ti.price_on(PRICES, "P", "2026-07-01") == 0.51
    assert ti.price_on(PRICES, "07", "2026-06-01") is None


def test_clean_fills_the_customer_and_price_from_the_number():
    row = ti.clean({"doc_no": "SRI-2569-0711001", "doc_date": "2026-11-03", "kg": "7,800"}, CUST, PRICES)
    assert row["customer_code"] == "07" and row["customer_name"] == "CPF ศูนย์จำหน่าย" and row["month"] == "2026-11"
    assert row["price"] == 0.51 and row["amount"] == 3978.0 and row["vat"] == 278.46 and row["total"] == 4256.46
    sun = ti.clean({"doc_no": "IV-2569-0211", "doc_date": "2026-11-30", "amount": "193414.50", "note": "บด 0.6"}, CUST, PRICES)
    assert sun["kg"] is None and sun["price"] is None and sun["total"] == 206953.52
    cn = ti.clean({"doc_no": "CN2569/011", "doc_date": "2026-11-20", "customer_code": "07", "amount": "826.2"}, CUST, PRICES)
    assert cn["kind"] == "credit_note" and cn["total"] == 884.03


@pytest.mark.parametrize("data, words", [
    ({"doc_no": "ABC", "doc_date": "2026-11-01", "kg": 1}, "เลขที่ไม่ถูกต้อง"),
    ({"doc_no": "SRI-2569-9911001", "doc_date": "2026-11-01", "kg": 1}, "ไม่รู้จักรหัสลูกค้า 99"),
    ({"doc_no": "SRI-2569-10001", "doc_date": "2026-11-01"}, "น้ำหนัก"),
    ({"doc_no": "IV-2569-0211", "doc_date": "2026-11-01"}, "ยอดก่อน VAT"),
    ({"doc_no": "SRI-2568-18-11009", "doc_date": "2026-11-01", "kg": 5}, "ยังไม่มีราคา"),
    ({"doc_no": "SRI-2569-10001", "kg": 5}, "วันที่"),
])
def test_what_is_refused(data, words):
    with pytest.raises(ti.TaxInvoiceError, match=words):
        ti.clean(data, CUST, PRICES)


def test_summary_takes_credit_notes_off_and_finds_doubles_and_gaps():
    rows = [{"kind": "invoice", "doc_no": "SRI-2569-0710001", "customer_code": "07", "customer_name": "x", "kg": 1000, "amount": 510, "vat": 35.7, "total": 545.7},
            {"kind": "invoice", "doc_no": "SRI-2569-0710003", "customer_code": "07", "customer_name": "x", "kg": 1000, "amount": 510, "vat": 35.7, "total": 545.7},
            {"kind": "invoice", "doc_no": "SRI-2569-0710003", "customer_code": "07", "customer_name": "x", "kg": 1000, "amount": 510, "vat": 35.7, "total": 545.7},
            {"kind": "credit_note", "doc_no": "CN2569/010", "customer_code": "07", "customer_name": "x", "kg": 100, "amount": 51, "vat": 3.57, "total": 54.57}]
    s = ti.summarize(rows, CUST)
    c = s["customers"][0]
    assert c["invoices"] == 3 and c["credit_notes"] == 1 and c["kg"] == 2900 and c["total"] == 1582.53
    assert s["duplicates"] == ["SRI-2569-0710003"]
    assert s["gaps"] == [{"series": "SRI-2569-07", "missing": ["SRI-2569-0710002"]}]


def test_the_page_is_a_menu_of_its_own():
    assert users.MENUS["tax_invoices"]["group"] == "บัญชี"
    assert users.allowed(["tax_invoices"], "/api/tax-invoices-setup/prices") and not users.allowed(["payables"], "/api/tax-invoices")


# ------------------------------------------------------------------ ใบลดหนี้ from the weighed kg (ศูนย์จำหน่าย; owner, 22 Dec 2026)
def _bill(i, no, kg, weighed=None, **kw):
    return {"id": i, "kind": "invoice", "doc_no": f"SRI-2569-0711{no:03d}", "doc_date": "2026-11-02", "month": "2026-11", "customer_code": "07", "kg": kg,
            "price": 0.51, "amount": round(kg * 0.51, 2), "weighed_kg": weighed, "delivery_note": None, "cn_id": None, **kw}


# CN2569/011 as the bookkeeper issued it on paper: the bill, its kg, the kg that was short
PAPER = [(2, 7800, 30), (3, 3900, 120), (5, 7800, 670), (6, 5850, 130), (10, 3900, 130), (12, 5850, 60), (13, 7800, 440), (14, 7800, 650), (23, 5850, 100),
         (26, 7800, 280), (27, 5850, 80), (31, 5850, 180)]


def test_the_credit_note_of_a_month_carries_the_month():
    assert ti.cn_number("2026-11") == "CN2569/011" and ti.cn_number("2027-01") == "CN2570/001"


def test_short_bills_make_the_credit_note_like_the_paper_one():
    bills = [_bill(no, no, kg, kg - short) for no, kg, short in PAPER]
    bills += [_bill(1, 1, 3900, 4240), _bill(4, 4, 3900, 3900), _bill(7, 7, 7800)]          # over, exact, not weighed yet: not on it
    lines = ti.cn_lines(bills)
    assert [ln["doc_no"][-3:] for ln in lines] == [f"{no:03d}" for no, _, _ in PAPER]
    assert lines[0]["amount"] == 15.3 and lines[2] == {"invoice_id": 5, "doc_no": "SRI-2569-0711005", "doc_date": "2026-11-02", "delivery_note": None,
                                                       "kg": 670.0, "price": 0.51, "amount": 341.7}
    assert ti.cn_sums(lines) == {"bills": 12, "kg": 2870.0, "price": 0.51, "amount": 1463.7, "vat": 102.46, "total": 1566.16}
    assert ti.cn_draft(bills)["sums"]["words"] == "หนึ่งพันห้าร้อยหกสิบหกบาทสิบหกสตางค์"


def test_the_month_against_the_scale_counts_what_was_over_too():
    s = ti.weigh_stats([_bill(1, 1, 5850, 6180), _bill(2, 2, 7800, 7720), _bill(3, 3, 3900), _bill(4, 4, 5850, 5850)])
    assert (s["bills"], s["weighed"], s["short_bills"], s["short_kg"], s["over_bills"], s["over_kg"], s["over_amount"]) == (4, 3, 1, 80.0, 1, 330.0, 168.3)
    assert s["billed_kg"] == 23400.0


@pytest.mark.parametrize("bill, data, words", [
    (_bill(1, 1, 5850), {"weighed_kg": "580"}, "มากเกินไป"),                      # a digit dropped
    (_bill(1, 1, 5850), {"weighed_kg": "58500"}, "มากเกินไป"),
    (_bill(1, 1, 5850), {"weighed_kg": "abc"}, "ไม่ใช่ตัวเลข"),
    (_bill(1, 1, 5850, 5800, cn_id=9), {"weighed_kg": "5700"}, "อยู่ในใบลดหนี้แล้ว"),     # on a ใบลดหนี้: its weight is locked
    (_bill(1, 1, 5850, 5800, cn_id=9), {"weighed_kg": ""}, "อยู่ในใบลดหนี้แล้ว"),
])
def test_a_weighed_kg_that_is_refused(bill, data, words):
    with pytest.raises(ti.TaxInvoiceError, match=words):
        ti.clean_weighed(bill, data)


def test_weighed_kg_and_delivery_note_as_typed():
    assert ti.clean_weighed(_bill(1, 1, 5850), {"weighed_kg": "6,180"}) == {"weighed_kg": 6180.0}                # more than billed is a weight too
    assert ti.clean_weighed(_bill(1, 1, 5850, 6180), {"weighed_kg": ""}) == {"weighed_kg": None}                 # taken out again
    # the delivery-note number stays open on a bill that is on a ใบลดหนี้ (it changes no money); the same weight sent again is not a change
    assert ti.clean_weighed(_bill(1, 1, 5850, 5800, cn_id=9), {"delivery_note": " 441/22026 ", "weighed_kg": "5800"}) == {"weighed_kg": 5800.0, "delivery_note": "441/22026"}
    assert ti.bill_changed({"kg": "5850.00", "price": "0.5100", "customer_code": "07"}, {"kg": 5850, "price": 0.51, "customer_code": "07"}) is False
    assert ti.bill_changed({"kg": "5850.00", "price": "0.5100", "customer_code": "07"}, {"kg": 5800, "price": 0.51, "customer_code": "07"}) is True


class _FakeDb:
    """tax_invoices and its customers in memory, with the few PostgREST filters these functions use."""

    def __init__(self, rows):
        self.rows, self.next_id, self.log = rows, 100, []

    def _hit(self, r, params):
        for k, v in params.items():
            if k in ("select", "order"):
                continue
            op, _, arg = v.partition(".")
            val = r.get(k)
            if op == "eq" and str(val) != arg:
                return False
            if op == "in" and str(val) not in arg.strip("()").split(","):
                return False
        return True

    def select(self, table, params=None):
        if table == "tax_invoice_customers":
            return [{"code": "07", "name": "CPF ศูนย์จำหน่าย", "mode": "kg", "cn_by_weight": True}, {"code": "P", "name": "CP ซิลเลอร์", "mode": "kg"}]
        if table in ("tax_invoice_prices", "tax_invoice_deliveries"):
            return []
        return [dict(r) for r in self.rows if self._hit(r, params or {})]

    def insert(self, table, rows, **kw):
        if table == "tax_invoice_log":                        # the page's log (schema_v157): kept apart
            self.log += rows
            return rows
        out = []
        for r in rows:
            self.next_id += 1
            row = {"id": self.next_id, "cn_id": None, "weighed_kg": None, "delivery_note": None, **r}
            self.rows.append(row)
            out.append(dict(row))
        return out

    def update(self, table, match, values):
        hit = [r for r in self.rows if self._hit(r, match)]
        for r in hit:
            r.update(values)
        return [dict(r) for r in hit]

    def delete(self, table, match):
        gone = [r["id"] for r in self.rows if self._hit(r, match)]
        self.rows[:] = [r for r in self.rows if r["id"] not in gone]
        for r in self.rows:                                   # the foreign key: on delete set null
            if r.get("cn_id") in gone:
                r["cn_id"] = None


@pytest.fixture
def db(monkeypatch):
    rows = [{**_bill(no, no, kg, kg - short), "branch": ti.BRANCH} for no, kg, short in PAPER]
    rows += [{**_bill(1, 1, 3900, 4240), "branch": ti.BRANCH}, {**_bill(7, 7, 7800), "branch": ti.BRANCH}]
    fake = _FakeDb(rows)
    monkeypatch.setattr(ti.supabase, "select", fake.select)
    monkeypatch.setattr(ti.supabase, "select_all", lambda table, params, page=1000: fake.select(table, params))
    monkeypatch.setattr(ti.supabase, "insert", fake.insert)
    monkeypatch.setattr(ti.supabase, "update", fake.update)
    monkeypatch.setattr(ti.supabase, "delete", fake.delete)
    return fake


def test_the_credit_note_is_one_row_and_a_bill_is_on_one_only(db):
    cn = ti.make_cn("07", "2026-11", {"doc_no": "CN2569/011", "doc_date": "2026-11-30", "reason": "น้ำหนักไม่ถึง"}, "tester")
    assert (cn["kind"], cn["month"], cn["customer_code"], cn["kg"], cn["amount"], cn["vat"], cn["total"], cn["note"]) == \
        ("credit_note", "2026-11", "07", 2870.0, 1463.7, 102.46, 1566.16, "น้ำหนักไม่ถึง")
    on_it = [r for r in db.rows if r.get("cn_id") == cn["id"]]
    assert len(on_it) == 12 and not any(r["doc_no"].endswith(("001", "007")) for r in on_it)            # the over one and the unweighed one are free
    # the month's summary takes it off once: 14 bills less the one credit note
    s = ti.summarize(db.rows, {"07": {"code": "07", "name": "x"}})["customers"][0]
    assert s["credit_notes"] == 1 and s["amount"] == round(sum(r["amount"] for r in db.rows if r["kind"] == "invoice") - 1463.7, 2)
    with pytest.raises(ti.TaxInvoiceError, match="เดือนนี้มีใบลดหนี้แล้ว"):                              # never a second one for the month
        ti.make_cn("07", "2026-11", {"doc_no": "CN2569/099", "doc_date": "2026-11-30"}, "tester")
    with pytest.raises(ti.TaxInvoiceError, match="อยู่ในใบลดหนี้แล้ว"):                                   # its bills: weight, kg and the bill itself are locked
        ti.set_weighed(5, {"weighed_kg": "7000"}, "tester")
    with pytest.raises(ti.TaxInvoiceError, match="อยู่ในใบลดหนี้แล้ว"):
        ti.update(5, {"kg": 7000}, "tester")
    with pytest.raises(ti.TaxInvoiceError, match="อยู่ในใบลดหนี้แล้ว"):
        ti.delete(5)
    assert ti.set_weighed(5, {"delivery_note": "441/22029"}, "tester")["bill"]["delivery_note"] == "441/22029"
    # edited in the list: the number and date change, the sums and the month stay what the bills give
    moved = ti.update(cn["id"], {"doc_no": "CN2569/011", "doc_date": "2026-12-02", "amount": "5", "kg": "1"}, "tester")
    assert (moved["doc_date"], moved["month"], moved["amount"], moved["kg"]) == ("2026-12-02", "2026-11", 1463.7, 2870.0)
    ti.undo_cn(cn["id"])
    assert not any(r.get("cn_id") for r in db.rows) and not any(r["kind"] == "credit_note" for r in db.rows)
    assert ti.set_weighed(5, {"weighed_kg": "7800"}, "tester")["draft"]["sums"]["bills"] == 11             # free again: corrected, one bill fewer


def test_a_credit_note_typed_by_hand_blocks_one_from_the_weights(db):
    db.rows.append({"id": 50, "branch": ti.BRANCH, "kind": "credit_note", "doc_no": "CN2569/011", "month": "2026-11", "customer_code": None, "amount": 1463.7, "cn_id": None})
    with pytest.raises(ti.TaxInvoiceError, match=r"เดือนนี้มีใบลดหนี้แล้ว \(CN2569/011\)"):
        ti.make_cn("07", "2026-11", {"doc_no": "CN2569/011", "doc_date": "2026-11-30"}, "tester")
    with pytest.raises(ti.TaxInvoiceError, match="ไม่ได้ออกใบลดหนี้จากน้ำหนักจริง"):                      # only the customers marked for it
        ti.make_cn("P", "2026-11", {"doc_no": "CN2569/011", "doc_date": "2026-11-30"}, "tester")


# ---- the ใบลดหนี้ as an Excel file (format approved by the owner, 22 Dec 2026) ----

def _cn_sheet(body):
    import io
    import openpyxl
    return openpyxl.load_workbook(io.BytesIO(body)).worksheets[0]


def test_the_customer_on_the_credit_note_is_read_from_her_own_bill():
    assert ti.cn_party("07") == {"name": "บมจ.ซีพีเอฟ (ประเทศไทย) สาขาที่ 00111",
                                 "address": "150  หมู่ 7  ถนนมิตรภาพ  ตำบลตาลเดี่ยว อำเภอแก่งคอย  จังหวัด สระบุรี 18110", "tax_id": "0107555000023"}
    assert ti.cn_party("no-such", "ลูกค้า") == {"name": "ลูกค้า", "address": "", "tax_id": ""}
    assert ti.cn_day("2026-11-02") == "2 พ.ย. 69" and ti.cn_day("2027-01-31") == "31 ม.ค. 70"


def test_the_credit_note_file_is_the_paper_one(db):
    for r in db.rows:
        if r["id"] == 2:
            r["delivery_note"] = "441/22026"
    cn = ti.make_cn("07", "2026-11", {"doc_no": "CN2569/011", "doc_date": "2026-11-30", "reason": "น้ำหนักไม่ถึง"}, "tester")
    body, name = ti.cn_file(cn["id"])
    assert name == "ใบลดหนี้ CN2569-011.xlsx"
    ws = _cn_sheet(body)
    assert ws.title == "CN2569-011" and ws["A4"].value == "ใบลดหนี้ (CREDIT NOTE)" and ws.row_dimensions[3].height == 12      # air under the long line
    assert (ws["F4"].value, ws["F5"].value, ws["F6"].value) == ("CN2569/011", "30 พ.ย. 69", "น้ำหนักไม่ถึง")
    assert ws["B5"].value == "บมจ.ซีพีเอฟ (ประเทศไทย) สาขาที่ 00111" and ws["B7"].value == "เลขประจำตัวผู้เสียภาษี : 0107555000023"
    assert [ws.cell(8, c).value for c in range(1, 7)] == list(ti.CN_HEAD)
    # one row per short bill, in the order of the bill numbers; the short kg, the price, the money -- as numbers
    assert [ws.cell(9, c).value for c in range(1, 7)] == ["2 พ.ย. 69", "441/22026", "SRI-2569-0711002", 30, 0.51, 15.3]
    assert [ws.cell(r, 3).value[-3:] for r in range(9, 21)] == [f"{no:03d}" for no, _, _ in PAPER]
    assert sum(ws.cell(r, 4).value for r in range(9, 21)) == 2870 and ws["C21"].value is None
    # the foot: every bill of the customer in the month before VAT (the two bills not on it count), then her five rows and the words
    original = round(sum(r["amount"] for r in db.rows if r["kind"] == "invoice"), 2)
    assert [(ws.cell(r, 4).value, ws.cell(r, 6).value) for r in range(22, 27)] == [
        ("มูลค่าตามใบกำกับภาษีเดิม", original), ("มูลค่าที่ถูกต้อง", round(original - 1463.7, 2)), ("ผลต่าง", 1463.7), ("ภาษีมูลค่าเพิ่ม", 102.46),
        ("จำนวนเงินทั้งสิ้น", 1566.16)]
    assert ws["A26"].value == "(หนึ่งพันห้าร้อยหกสิบหกบาทสิบหกสตางค์)" and ws["B22"].value == "น้ำหนักน้ำแข็งน้อยกว่าใบสั่งซื้อ"
    # each position is centred in the same cells as its signature line, pushed right by the width of "ลงชื่อ "
    assert ws["A29"].value.startswith("ลงชื่อ ....") and ws["A30"].value == ti.CN_SIGN_PAD + "ผู้จัดทำ/ผู้ตรวจสอบ" and ws["D30"].value == ti.CN_SIGN_PAD + "ผู้มีอำนาจอนุมัติ"
    assert {"A29:B29", "A30:B30", "D29:E29", "D30:E30"} <= {str(m) for m in ws.merged_cells.ranges}
    assert ws["A29"].alignment.horizontal == ws["A30"].alignment.horizontal == "center"
    # a customer document: her font everywhere, A4 upright, one page wide, nothing in the page header or footer, no fills, no formulas
    cells = [c for row in ws.iter_rows() for c in row if c.value is not None]
    assert {(c.font.name, c.font.sz) for c in cells} == {("Cordia New", 14)}
    assert not any(isinstance(c.value, str) and c.value.startswith("=") for c in cells) and not any(c.fill.fill_type for c in cells)
    assert (ws.page_setup.paperSize, ws.page_setup.orientation, ws.page_setup.fitToWidth, ws.page_setup.fitToHeight) == (9, "portrait", 1, 0)
    assert ws.print_area == "'CN2569-011'!$A$1:$F$30" and ws.print_title_rows == "$8:$8" and not ws.oddFooter.center.text and not ws.oddHeader.center.text


def test_a_typed_credit_note_has_no_file(db):
    db.rows.append({"id": 50, "kind": "credit_note", "doc_no": "CN2569/010", "doc_date": "2026-10-31", "month": "2026-10", "branch": ti.BRANCH,
                    "customer_code": None, "amount": 900.0, "cn_id": None})
    with pytest.raises(ti.TaxInvoiceError, match="ไม่ได้ออกจากน้ำหนักจริง"):
        ti.cn_file(50)
    with pytest.raises(ti.TaxInvoiceError, match="ไม่พบ"):
        ti.cn_file(2)                                       # a bill, not a ใบลดหนี้


# ---- the list's print box on a monthly ใบวางบิล (owner, 25 Dec 2026: หนองโดน's December bill had no box to tick) ----

def test_the_view_names_the_monthly_bills_that_can_be_printed(monkeypatch):
    rows = [{"id": 7024, "kind": "invoice", "doc_no": "SRI-2569-0612035", "doc_date": "2026-12-31", "month": "2026-12", "customer_code": "06",
             "kg": 4790, "price": 0.53, "amount": 2538.7, "vat": 177.71, "total": 2716.41, "created_at": "2026-12-25"},
            {"id": 359, "kind": "invoice", "doc_no": "SRI-2569-0610034", "doc_date": None, "month": "2026-12", "customer_code": "06",   # typed, no deliveries
             "kg": 58440, "price": 0.53, "amount": 30973.2, "vat": 2168.12, "total": 33141.32, "created_at": "2026-11-16"},
            {"id": 12, "kind": "invoice", "doc_no": "SRI-2569-12001", "doc_date": "2026-12-01", "month": "2026-12", "customer_code": "P",
             "kg": 7000, "price": 0.51, "amount": 3570, "vat": 249.9, "total": 3819.9, "created_at": "2026-12-01"}]
    asked = []

    def select_all(table, params, page=1000):
        asked.append((table, params.get("invoice_id")))
        if table == "tax_invoice_deliveries":
            return [{"invoice_id": 7024}, {"invoice_id": 7024}]
        return []
    monkeypatch.setattr(ti, "_customers", lambda: {"06": {"code": "06", "name": "CPF หนองโดน", "billing": "monthly"}, "P": {"code": "P", "name": "CP ซิลเลอร์"}})
    monkeypatch.setattr(ti, "_prices", lambda: [])
    monkeypatch.setattr(ti, "_rows", lambda month, to=None: rows)
    monkeypatch.setattr(ti, "months", lambda: ["2026-12"])
    monkeypatch.setattr(ti.supabase, "select_all", select_all)
    v = ti.view("2026-12")
    assert v["monthly_ids"] == [7024]                                                    # the one made from deliveries; not the typed one
    assert ("tax_invoice_deliveries", "in.(7024,359)") in asked                         # only the monthly customers' bills are looked up
    assert v["templates"]["06"] == {"bill": False, "monthly": True, "tax": False}
    assert v["monthly_lines"] == {7024: 2}                                               # the row's "2 รายการ" button


# ---- a ใบวางบิล's lines edited one by one under it (owner, 1 Jan 2027: December's โรงหมู bill was one row, 27 deliveries behind it) ----

PIG = {"code": "10", "name": "CPF โรงหมู", "billing": "monthly", "entry": "bags", "kg_per_bag": 20, "item_format": "น้ำแข็งหลอดบด"}


class _TwoTables:
    """tax_invoices + tax_invoice_deliveries, with the few PostgREST filters the code uses (eq., in.)."""

    def __init__(self, invoices, deliveries):
        self.t = {"tax_invoices": invoices, "tax_invoice_deliveries": deliveries, "tax_invoice_log": [], "tax_invoice_prices": []}

    def insert(self, table, rows, **kw):
        out = [{"id": 900 + len(self.t[table]) + i, **r} for i, r in enumerate(rows)]
        self.t[table] += out
        return [dict(r) for r in out]

    def _match(self, row, params):
        for k, v in params.items():
            if k in ("select", "order"):
                continue
            if v.startswith("eq."):
                if str(row.get(k)) != v[3:]:
                    return False
            elif v.startswith("in.("):
                if str(row.get(k)) not in v[4:-1].split(","):
                    return False
        return True

    def select(self, table, params=None, page=1000):
        rows = [dict(r) for r in self.t[table] if self._match(r, params or {})]
        return sorted(rows, key=lambda r: (str(r.get("day") or ""), r["id"]))

    def update(self, table, match, values):
        hit = [r for r in self.t[table] if self._match(r, match)]
        for r in hit:
            r.update(values)
        return [dict(r) for r in hit]

    def delete(self, table, match):
        self.t[table][:] = [r for r in self.t[table] if not self._match(r, match)]


@pytest.fixture
def pig(monkeypatch):
    line = lambda i, day, bags, inv=7129: {"id": i, "customer_code": "10", "day": day, "note_no": f"4790/23949{i}", "item": "น้ำแข็งหลอดบด",   # noqa: E731
                                           "bags": bags, "kg": bags * 20, "price": 0.65, "amount": round(bags * 20 * 0.65, 2), "invoice_id": inv}
    fake = _TwoTables(
        [{"id": 7129, "branch": ti.BRANCH, "kind": "invoice", "doc_no": "SRI-2569-1012012", "doc_date": "2026-12-31", "month": "2026-12", "customer_code": "10",
          "customer_name": "CPF โรงหมู", "kg": 36000, "price": 0.65, "amount": 23400.0, "vat": 1638.0, "total": 25038.0, "printed_at": "2027-01-01T07:55:00+00:00",
          "note": "ใบวางบิล 3 รายการส่งของ", "cn_id": None},
         {"id": 12, "branch": ti.BRANCH, "kind": "invoice", "doc_no": "SRI-2569-12001", "doc_date": "2026-12-01", "month": "2026-12", "customer_code": "P",
          "kg": 7000, "price": 0.51, "amount": 3570.0, "vat": 249.9, "total": 3819.9, "printed_at": None, "cn_id": None}],
        [line(1, "2026-12-06", 600), line(2, "2026-12-06", 600), line(3, "2026-12-07", 600), line(4, "2027-01-02", 500, None)])
    monkeypatch.setattr(ti.supabase, "select", fake.select)
    monkeypatch.setattr(ti.supabase, "select_all", fake.select)
    monkeypatch.setattr(ti.supabase, "update", fake.update)
    monkeypatch.setattr(ti.supabase, "delete", fake.delete)
    monkeypatch.setattr(ti.supabase, "insert", fake.insert)
    monkeypatch.setattr(ti, "_customers", lambda: {"10": PIG, "P": {"code": "P", "name": "CP ซิลเลอร์"}})
    monkeypatch.setattr(ti, "_prices", lambda: [{"code": "10", "price": 0.65, "from_date": "2026-07-01"}])
    return fake


def test_the_lines_of_a_monthly_bill(pig):
    got = ti.monthly_lines(7129)
    assert got["invoice"]["doc_no"] == "SRI-2569-1012012" and [ln["id"] for ln in got["lines"]] == [1, 2, 3]       # not the one still open
    with pytest.raises(ti.TaxInvoiceError, match="ไม่พบใบวางบิล"):
        ti.monthly_lines(999)


def test_one_line_is_changed_and_the_bill_follows(pig):
    got = ti.update_monthly_line(3, {"bags": "500", "note_no": "4790/239500"}, "owner")
    line = next(ln for ln in got["lines"] if ln["id"] == 3)
    assert (line["bags"], line["kg"], line["amount"], line["note_no"], line["updated_by"], line["invoice_id"]) == (500, 10000, 6500.0, "4790/239500", "owner", 7129)
    inv = got["invoice"]                                       # the same ใบวางบิล, the same number: 1,700 กระสอบ x 20 x 0.65
    assert (inv["doc_no"], inv["kg"], inv["price"], inv["amount"], inv["vat"], inv["total"]) == ("SRI-2569-1012012", 34000, 0.65, 22100.0, 1547.0, 23647.0)
    assert inv["printed_at"] is None and inv["updated_by"] == "owner"      # the printed paper no longer matches: พิมพ์แล้ว is cleared
    assert inv["note"] == "ใบวางบิล 3 รายการส่งของ"
    kept = ti.update_monthly_line(1, {"day": "2026-12-05"}, "owner")["lines"][0]          # only what was sent changes
    assert (kept["day"], kept["bags"], kept["price"], kept["amount"]) == ("2026-12-05", 600, 0.65, 7800.0)
    priced = ti.update_monthly_line(1, {"price": "0.6"}, "owner")["invoice"]              # two prices on one bill: no single price on the row
    assert priced["price"] is None and priced["amount"] == 21500.0
    with pytest.raises(ti.TaxInvoiceError, match="ยังไม่อยู่ในใบวางบิล"):                    # an open delivery is edited in the ออกบิล box
        ti.update_monthly_line(4, {"bags": 1}, "owner")
    with pytest.raises(ti.TaxInvoiceError, match="กรุณาใส่จำนวนกระสอบ"):
        ti.update_monthly_line(2, {"bags": ""}, "owner")


def test_a_line_typed_twice_is_taken_off_but_never_the_last(pig):
    got = ti.delete_monthly_line(2, "owner")
    assert [ln["id"] for ln in got["lines"]] == [1, 3] and not any(d["id"] == 2 for d in pig.t["tax_invoice_deliveries"])
    assert (got["invoice"]["kg"], got["invoice"]["amount"], got["invoice"]["total"], got["invoice"]["note"]) == (24000, 15600.0, 16692.0, "ใบวางบิล 2 รายการส่งของ")
    assert got["invoice"]["printed_at"] is None
    ti.delete_monthly_line(3, "owner")
    with pytest.raises(ti.TaxInvoiceError, match="อย่างน้อย 1 รายการ"):
        ti.delete_monthly_line(1, "owner")
    assert len(pig.t["tax_invoice_deliveries"]) == 2                                      # line 1 and the open one


def test_the_list_edits_only_the_number_and_date_of_a_monthly_bill(pig):
    got = ti.update(7129, {"doc_no": "SRI-2569-1012013", "doc_date": "2026-12-31", "kg": "1", "price": "9", "customer_code": "P"}, "owner")
    assert (got["doc_no"], got["kg"], got["price"], got["amount"], got["total"], got["customer_code"], got["month"]) == \
        ("SRI-2569-1012013", 36000, 0.65, 23400.0, 25038.0, "10", "2026-12")             # its sums are its lines', whatever was sent
    assert got["printed_at"] is None                                                     # a new number: the paper is printed again
    same = ti.update(7129, {"doc_no": "SRI-2569-1012013", "doc_date": "2026-12-31"}, "owner")
    pig.t["tax_invoices"][0]["printed_at"] = "x"
    assert ti.update(7129, {"doc_no": "SRI-2569-1012013"}, "owner")["printed_at"] == "x" and same["doc_no"] == "SRI-2569-1012013"   # nothing changed: the tick stays
    with pytest.raises(ti.TaxInvoiceError, match="มีอยู่แล้ว"):
        ti.update(7129, {"doc_no": "SRI-2569-12001"}, "owner")
    with pytest.raises(ti.TaxInvoiceError, match="เลขที่ไม่ถูกต้อง"):
        ti.update(7129, {"doc_no": "CN2569/011"}, "owner")


def test_the_tax_invoice_file_of_a_monthly_bill(pig, monkeypatch):
    body, name = ti.monthly_tax_file(7129)
    assert name == "ใบกำกับภาษี CPF โรงหมู 2026-12.xlsx" and body[:2] == b"PK"
    with pytest.raises(ti.TaxInvoiceError, match="ไม่มีแบบฟอร์มใบกำกับภาษีรายเดือน"):
        ti.monthly_tax_file(12)                                                          # CP ซิลเลอร์ has its own bill per delivery


# ---- the log (owner, 1 Jan 2027: the bill was cancelled and made again twice, a line deleted, nothing said who or the old values) ----

def test_every_change_to_a_line_or_a_bill_leaves_who_and_the_old_values(pig):
    log = pig.t["tax_invoice_log"]
    ti.update_monthly_line(3, {"bags": "500"}, "ปิยะวรรณ")
    assert [(r["who"], r["action"], r["doc_no"], r["month"], r["line_id"], r["line_day"], r["line_note"], r["old"], r["new"]) for r in log] == \
        [("ปิยะวรรณ", "line_edit", "SRI-2569-1012012", "2026-12", 3, "2026-12-07", "4790/239493",
          {"bags": 600, "kg": 12000, "amount": 7800.0}, {"bags": 500.0, "kg": 10000.0, "amount": 6500.0})]       # only what changed
    ti.update_monthly_line(3, {"bags": "500"}, "ปิยะวรรณ")
    assert len(log) == 1                                                             # saved with nothing changed: no row
    ti.delete_monthly_line(2, "ปิยะวรรณ")
    assert (log[-1]["action"], log[-1]["line_id"], log[-1]["old"]["bags"], log[-1]["old"]["note_no"], log[-1]["doc_no"]) == \
        ("line_delete", 2, 600, "4790/239492", "SRI-2569-1012012")                   # the whole deleted line is kept
    ti.update(7129, {"doc_no": "SRI-2569-1012011"}, "ปิยะวรรณ")
    assert (log[-1]["action"], log[-1]["doc_no"], log[-1]["old"], log[-1]["new"]) == ("doc_edit", "SRI-2569-1012012", {"doc_no": "SRI-2569-1012012"}, {"doc_no": "SRI-2569-1012011"})
    ti.undo_monthly(7129, "ปิยะวรรณ")
    assert (log[-1]["action"], log[-1]["who"], log[-1]["doc_no"], log[-1]["old"]["lines"], log[-1]["old"]["total"]) == ("bill_cancel", "ปิยะวรรณ", "SRI-2569-1012011", 2, 15301.0)       # 14,300.00 + 1,001.00
    open_ids = [d["id"] for d in pig.t["tax_invoice_deliveries"] if not d["invoice_id"] and d["day"].startswith("2026-12")]
    inv = ti.make_monthly("10", "2026-12", open_ids, "ปิยะวรรณ")
    assert (log[-1]["action"], log[-1]["doc_no"], log[-1]["new"]["lines"], log[-1]["invoice_id"]) == ("bill_make", inv["doc_no"], 2, inv["id"])
    ti.delete_delivery(4, "เจ้าของ")                                                 # a delivery not yet on a bill
    assert (log[-1]["action"], log[-1]["who"], log[-1]["doc_no"], log[-1]["month"], log[-1]["old"]["bags"]) == ("line_delete", "เจ้าของ", None, "2027-01", 500)
    made = ti.add_delivery({"customer_code": "10", "day": "2027-01-03", "note_no": "4815/240720", "bags": "300"}, "เจ้าของ")
    assert (log[-1]["action"], log[-1]["line_id"], log[-1]["new"]["amount"]) == ("line_add", made["id"], 3900.0)
    ti.delete(12, "เจ้าของ")                                                         # a typed row of the list
    assert (log[-1]["action"], log[-1]["doc_no"], log[-1]["old"]["total"]) == ("doc_delete", "SRI-2569-12001", 3819.9)
    assert all(r["who"] for r in log) and len(log) == 8


def test_the_log_is_read_newest_first_by_the_papers_month(monkeypatch):
    asked = {}
    monkeypatch.setattr(ti.supabase, "select", lambda table, params=None: asked.update(table=table, **params) or [{"id": 2}, {"id": 1}])
    got = ti.log_view("2026-12")
    assert (asked["table"], asked["month"], asked["and"], asked["order"], asked["limit"]) == ("tax_invoice_log", "gte.2026-12", "(month.lte.2026-12)", "id.desc", "500")
    assert [r["id"] for r in got["rows"]] == [2, 1]
    with pytest.raises(ti.TaxInvoiceError, match="เดือนไม่ถูกต้อง"):
        ti.log_view("2026-13")


def test_the_log_never_stops_the_work(pig, monkeypatch):
    def broken(table, rows, **kw):
        raise ti.supabase.SupabaseError("no such table")
    monkeypatch.setattr(ti.supabase, "insert", broken)
    assert ti.update_monthly_line(3, {"bags": "500"}, "x")["invoice"]["kg"] == 34000       # saved all the same


def test_only_the_owner_reads_the_log_and_a_delete_carries_the_persons_name(monkeypatch):
    from fastapi.testclient import TestClient

    from app import main
    from app.config import settings
    object.__setattr__(settings, "app_token", "owner-code")
    object.__setattr__(settings, "supabase_url", "http://x")
    object.__setattr__(settings, "supabase_service_key", "k")
    menu = next(k for k, m in main.users.MENUS.items() if any(a.startswith("/api/tax-invoices") for a in m.get("api", [])))
    monkeypatch.setattr(main.users, "session_user", lambda tok: {"name": "ปิยะวรรณ", "role": "staff", "menus": [menu]} if tok == "u_book" else None)
    seen = {}
    monkeypatch.setattr(ti, "log_view", lambda month, to=None: {"month": month, "to": to, "rows": []})
    monkeypatch.setattr(ti, "undo_monthly", lambda invoice_id, who="": seen.update(undo=(invoice_id, who)))
    monkeypatch.setattr(ti, "delete_delivery", lambda row_id, who="": seen.update(line=(row_id, who)))
    c = TestClient(main.app)
    assert c.get("/api/tax-invoices/log?month=2026-12", headers={"X-App-Token": "owner-code"}).json() == {"month": "2026-12", "to": None, "rows": []}
    r = c.get("/api/tax-invoices/log?month=2026-12", headers={"X-App-Token": "u_book"})          # the bookkeeper has the page, not its log
    assert r.status_code == 403 and r.json()["detail"] == "เฉพาะเจ้าของ"
    routes = {r.path: sorted(r.methods) for r in main.app.routes if getattr(r, "path", "").startswith("/api/tax-invoices") and "DELETE" in getattr(r, "methods", ())}
    undo = next(p for p in routes if "monthly" in p and "lines" not in p)
    line = next(p for p in routes if "deliveries" in p)
    assert c.delete(undo.replace("{invoice_id}", "7129"), headers={"X-App-Token": "u_book"}).status_code == 200 and seen["undo"] == (7129, "ปิยะวรรณ")
    assert c.delete(line.replace("{row_id}", "4"), headers={"X-App-Token": "owner-code"}).status_code == 200 and seen["line"] == (4, "เจ้าของ")
