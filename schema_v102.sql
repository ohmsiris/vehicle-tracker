-- v102: ไม่คืน -- a third answer on a leaver's savings (owner, 29 Nov 2026, on SB-FR081, 4,000 baht of savings: "ไม่คืน โกงน้ำแข็งบริษัท").
-- employee_pay_rules.savings_refund (schema_v98.sql) was 'pay' (คืนในงวดนี้) or 'paid' (คืนแล้ว); it may now be 'withheld' (ไม่คืน): nothing is
-- paid back, the savings stay with the company, สะสมยกไป is 0, and the person is settled (no longer blocks the export, drops off the
-- months after). The reason is required:
--   savings_refund_note = why the savings are not paid back (only with 'withheld'; cleared by the other answers), at most 200 letters
-- Written by app/payroll_rules.py (the owner's PATCH /api/payroll/rules/<id>), read by app/payroll.py. Until this runs the pay page
-- reads the columns before it and the rule form refuses ไม่คืน (NEED_V102); คืนในงวดนี้ / คืนแล้ว keep working.
-- A column of employee_pay_rules: that table already has row level security with no policy for anon / authenticated (schema_v93.sql)
-- and is backed up whole by app/backup.py (select *). Idempotent: safe to run again.

alter table employee_pay_rules add column if not exists savings_refund_note text;

-- the CHECK on savings_refund (v98 made it inline, named by Postgres, normally employee_pay_rules_savings_refund_check): every CHECK that
-- names the column savings_refund itself (not savings_refund_month / _on / _note) is dropped, then the ones below are made again
do $$
declare c record;
begin
  for c in select conname from pg_constraint
            where conrelid = 'public.employee_pay_rules'::regclass and contype = 'c'
              and pg_get_constraintdef(oid) ~ '\msavings_refund\M'
  loop
    execute format('alter table public.employee_pay_rules drop constraint %I', c.conname);
  end loop;
end $$;

alter table employee_pay_rules drop constraint if exists employee_pay_rules_savings_refund_kind;
alter table employee_pay_rules add constraint employee_pay_rules_savings_refund_kind
  check (savings_refund in ('pay', 'paid', 'withheld'));

alter table employee_pay_rules drop constraint if exists employee_pay_rules_savings_refund_note_len;
alter table employee_pay_rules add constraint employee_pay_rules_savings_refund_note_len
  check (savings_refund_note is null or char_length(savings_refund_note) between 1 and 200);

-- ไม่คืน always says why
alter table employee_pay_rules drop constraint if exists employee_pay_rules_withheld_note;
alter table employee_pay_rules add constraint employee_pay_rules_withheld_note
  check (savings_refund is distinct from 'withheld' or (savings_refund_note is not null and btrim(savings_refund_note) <> ''));

alter table employee_pay_rules enable row level security;
revoke all on public.employee_pay_rules from anon, authenticated;
notify pgrst, 'reload schema';
