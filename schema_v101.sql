-- v101: วันเด็กรถ on the timetable (owner, 29 Nov 2026: "when i confirm timetable I should be able to see which days they work as
-- เด็กรถ too, if it isnt a full day you should suggest possible เด็กรถ days too so i can decide straight away").
-- The timetable (#attendance) suggests the days a second-rate worker (employee_pay_rules.rate2, 390 / 344) probably only rode a truck;
-- the owner answers each one. ใช่ goes into employee_pay_rules.truck_days (schema_v98.sql, the same field as the pay page's box);
-- ไม่ใช่ is kept here so the day is not suggested again:
--   truck_plant  {"YYYY-MM": {"no": ["YYYY-MM-DD", ...], "box": true}}
--                "no"  the dates the owner said are plant days (ไม่ใช่ on the timetable);
--                "box" he settled the month in the pay page's box, where the dates typed are the whole list (every other day is a plant
--                      day). Kept apart from "no", so typing in the box and clearing it again never loses a timetable answer.
--                A month is written as soon as it is answered on either page (an empty "no" too).
-- Written by app/attendance_truck.py and app/payroll_rules.py (the owner's endpoints in app/main.py); read by app/payroll.py.
-- A column of employee_pay_rules: that table already has row level security with no policy for anon / authenticated (schema_v93.sql)
-- and is backed up whole by app/backup.py (select *). Idempotent: safe to run again.
alter table employee_pay_rules add column if not exists truck_plant jsonb;

-- Months typed in the pay page's box before this file was run (the app already read truck_days but had nowhere to mark them): each is
-- a month settled in the box. Only rows never answered since (truck_plant still empty): running this again changes nothing.
update employee_pay_rules r
   set truck_plant = (select jsonb_object_agg(k, '{"no": [], "box": true}'::jsonb) from jsonb_object_keys(r.truck_days) k)
 where r.truck_plant is null
   and jsonb_typeof(r.truck_days) = 'object'
   and r.truck_days <> '{}'::jsonb;

alter table employee_pay_rules enable row level security;
revoke all on public.employee_pay_rules from anon, authenticated;
notify pgrst, 'reload schema';
