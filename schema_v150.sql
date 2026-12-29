-- schema_v150.sql -- คำนวณเงินเดือน: ระงับการจ่ายของคนหนึ่งในงวดหนึ่ง (owner 29 Dec 2026, SB-PD049: "cant pay him at all he wrecked the truck").
-- Run AFTER schema_v149. Idempotent.
--
--   employee_pay_rules.pay_hold   {"2026-12": {"on": "2026-12-29", "why": "..."}}: pay month -> the day the owner pressed ระงับการจ่าย and his
--                                 reason. The month is still worked out in full and kept on the export record as held; it is in no total, no
--                                 slip and no transfer. ยกเลิก takes the month out: he is counted again.
-- ---------------------------------------------------------------------------
alter table employee_pay_rules add column if not exists pay_hold jsonb;
