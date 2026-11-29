-- v98: three things the owner sets per person on the pay page (owner, 29 Nov 2026), in employee_pay_rules (RLS'd in v93, backed up whole
-- by app/backup.py). Until this runs the pay page reads the older columns and the rule form refuses these fields (app/payroll_rules.py).
--
-- หักสะสม: "no place for me to set หักสะสม how much til it reaches how much" (SB-FR112, a new hire on no HQ sheet).
--   savings_amount = baht taken each pay month (0 = set to take nothing; null = HQ's latest sheet decides, as before)
--   savings_cap    = stop when the savings reach this (null = no end); the balance is HQ's latest printed one
alter table employee_pay_rules add column if not exists savings_amount numeric check (savings_amount >= 0);
alter table employee_pay_rules add column if not exists savings_cap numeric check (savings_cap >= 0);
--
-- คืนสะสม: "cant tick คืนสะสม" (SB-FR061 left with 10,000 owed).
--   savings_refund       = 'pay' (paid back in the payroll of savings_refund_month) or 'paid' (paid back outside payroll); null = owed
--   savings_refund_month = the pay month ('YYYY-MM') the tick was made for
--   savings_refund_on    = the day the owner ticked it (shown as "คืนแล้ว (เจ้าของ dd/mm/yyyy)")
alter table employee_pay_rules add column if not exists savings_refund text check (savings_refund in ('pay', 'paid'));
alter table employee_pay_rules add column if not exists savings_refund_month text check (savings_refund_month ~ '^20[0-9]{2}-(0[1-9]|1[0-2])$');
alter table employee_pay_rules add column if not exists savings_refund_on date;
--
-- วันออกรถ (344): production workers with a second rate who ride with no one driver (SB-FR034, SB-FR076, SB-FR080).
--   truck_days = {"YYYY-MM": ["YYYY-MM-DD", ...]}: the pay month -> its truck-only dates. The month written (even with []) = settled.
alter table employee_pay_rules add column if not exists truck_days jsonb;
