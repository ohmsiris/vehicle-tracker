-- schema_v147.sql -- คำนวณเงินเดือน: ไม่ได้ทำงานเลยงวดนี้ (owner 29 Dec 2026: "if someone didnt work a single day all month just have a
-- button for me to click saying they didnt work"). Run AFTER schema_v146. Idempotent.
--
--   employee_pay_rules.no_work   the pay months he pressed it for: {"2026-12": "2026-12-29"} (month -> the day it was pressed). The pay page
--                                then takes his days as 0. ยกเลิก takes the month out. A day of work found anywhere wins over it.
-- ---------------------------------------------------------------------------
alter table employee_pay_rules add column if not exists no_work jsonb;
