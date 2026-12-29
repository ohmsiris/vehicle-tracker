-- schema_v148.sql -- เบิกกลางเดือน: ได้รับจริง (owner 29 Dec 2026, SB-PD053: he drew 1,500 that the signed paper does not have, and there was
-- no way to say so on the page). Run AFTER schema_v147. Idempotent.
--
--   advance_rows.paper_ok   the owner's word that the row's amount is what was really paid although the drop box's paper says otherwise:
--                           {"amount": 1500, "paper": 0, "by": "...", "on": "2026-12-29"}. It holds only while both figures stay the
--                           same (app/payroll.py sheet_cell); either one changing brings the question back.
-- ---------------------------------------------------------------------------
alter table advance_rows add column if not exists paper_ok jsonb;
