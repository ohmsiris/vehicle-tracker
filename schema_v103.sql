-- v103: the pay forms per branch (owner, 29 Nov 2026: "dont forget to แยกสาขา but Kaeng khoi can you use one template for all" ...
-- "one sheet only required"). สระบุรี keeps HQ's two forms -- drv พนักงานขับรถ, fac ช่าง+ออฟฟิศ+ฝ่ายผลิต (the keys schema_v99 recorded
-- exports under) -- and แก่งคอย is ONE form, kk, for everyone there. pay_closing_lines.form took only drv / fac: this lets it take kk.
-- Until this file is run the pay page says "ต้องรัน schema_v103.sql ก่อน" on แก่งคอย's form and its export is refused (app/payroll.py
-- has_forms / export_status, app/payroll_close.py); สระบุรี's two forms work either way. Safe to run again.

-- pay_forms: the form keys an export may be recorded under, with their names -- the app reads it to know kk may be recorded. Read by
-- app/payroll.py only, backed up by app/backup.py; no personal data.
create table if not exists pay_forms (
    form    text primary key,
    label   text not null,
    branch  text not null
);
alter table pay_forms enable row level security;
revoke all on public.pay_forms from anon, authenticated;
insert into pay_forms (form, label, branch) values
    ('drv', 'พนักงานขับรถ สระบุรี', 'สระบุรี'),
    ('fac', 'ช่าง+ออฟฟิศ+ฝ่ายผลิต สระบุรี', 'สระบุรี'),
    ('kk', 'แก่งคอย', 'แก่งคอย')
on conflict (form) do update set label = excluded.label, branch = excluded.branch;

-- the lines of an exported form: kk too (schema_v99's inline CHECK is named pay_closing_lines_form_check by PostgreSQL)
alter table pay_closing_lines drop constraint if exists pay_closing_lines_form_check;
alter table pay_closing_lines add constraint pay_closing_lines_form_check check (form in ('drv', 'fac', 'kk'));
