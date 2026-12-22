-- schema_v134.sql -- สแปร์: a driver who stands in for whoever is off (owner 22 Dec 2026: "in the program as well from now use สแปร์ only
-- no need to separate btw small vs big anymore"). Run AFTER schema_v133. Idempotent.
--   employees.spare   ticked on the staff form for a พนักงานขับรถ. A mark beside the position: the position (what pay, hours and the day's
--                     stand-in picker go by) stays as it is. Shown as "สแปร์" on the staff list and on the printed รายชื่อคนขับและรถ.
alter table employees add column if not exists spare boolean not null default false;
