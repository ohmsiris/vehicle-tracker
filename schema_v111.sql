-- ---------------------------------------------------------------------------
-- schema_v111.sql -- a purchase bill can be TRUCK TYRES with no truck (owner, 6 Dec 2026): spare tyres bought from a tyre shop
-- (โชคพัฒนา "เอาล้อมา"), still unused, so no truck's history -- "if the tires are just for spare and it requires trucks assigned to
-- it then it's wrong". The money is owed to the shop (payables) and booked to truck tyres (6110), never to factory parts.
-- Safe to run twice.
--
--   purchase_bills.purpose   + tyres = ยางสำรอง / ยางรถ (ไม่ระบุคัน)
-- ---------------------------------------------------------------------------
alter table purchase_bills drop constraint if exists purchase_bills_purpose_check;
alter table purchase_bills add constraint purchase_bills_purpose_check check (purpose in ('stock', 'repair', 'reference', 'tyres'));
