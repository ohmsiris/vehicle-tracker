-- ---------------------------------------------------------------------------
-- schema_v130.sql -- a purchase bill can be TRUCK PARTS with no truck (owner, 21 Dec 2026: he starts collecting หจก. ปัญจบวรอะไหล่'s
-- invoices). A car-parts shop's invoice names no truck and no mileage -- the in-house mechanic fits the parts -- so it is no truck's
-- repair bill. The money is owed to the shop (payables) and booked to truck repairs (6100), never to factory parts, and nothing goes
-- into the factory store room. Safe to run twice.
--
--   purchase_bills.purpose       + truck_parts = อะไหล่รถ (ไม่ระบุคัน)
--   purchase_bills.due_date      ครบกำหนดจ่าย as printed on a credit invoice (optional)
--   purchase_lines.discount_pct  the shop's own discount on the line in % (ราคาต่อหน่วย, ส่วนลด 20%, ราคาสุทธิ); unit_price stays the price
--                                before it, line_total the amount after it
-- ---------------------------------------------------------------------------
alter table purchase_bills drop constraint if exists purchase_bills_purpose_check;
alter table purchase_bills add constraint purchase_bills_purpose_check check (purpose in ('stock', 'repair', 'reference', 'tyres', 'truck_parts'));
alter table purchase_bills add column if not exists due_date date;
alter table purchase_lines add column if not exists discount_pct numeric;
alter table purchase_lines drop constraint if exists purchase_lines_discount_pct_check;
alter table purchase_lines add constraint purchase_lines_discount_pct_check check (discount_pct is null or (discount_pct >= 0 and discount_pct <= 100));
