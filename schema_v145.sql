-- schema_v145.sql -- เงินกู้: a loan taken off the books leaves a line that stays (app/loans.py, owner 29 Dec 2026: "whenever a loan is
-- removed, it writes on the page that a loan has been removed"). Run AFTER schema_v144. Idempotent.
--
--   employee_loan_removals   one line per debt taken off the books, written BEFORE the change and never changed by the app:
--                            how = cancel (ยกเลิกเงินกู้) / delete (ลบเงินกู้: the loan row is gone, the line stays) / writeoff (ปรับยอด
--                            below zero that takes all that was left) / reduce (... part of it) / unadd (a กู้เพิ่ม or a raised
--                            balance deleted) / restore (a write-down deleted: the debt is back -- the one line that is no removal).
--                            amount = the debt that left (restore: that came back); balance_before / balance_after / repaid as they
--                            were. The person (code, employee) and the loan (loan_kind, loan_amount, loan_date) are COPIED in, with no
--                            foreign key: the line outlives the loan, and the person. removed_by = who did it (the owner's access
--                            code = เจ้าของ, a sign-in = that person's name; '' = not known). day = the Bangkok day.
-- Nothing reads this table but the เงินกู้ pages: no balance and no pay figure comes from it.
-- New table: row-level security on, no policies (only the server's service key reads it); listed in app/backup.py.
-- ---------------------------------------------------------------------------
create table if not exists employee_loan_removals (
    id             bigserial primary key,
    loan_id        uuid,
    employee_id    uuid,
    code           text not null default '',
    employee       text not null default '',
    loan_kind      text,
    loan_amount    numeric(12, 2),
    loan_date      date,
    how            text not null check (how in ('cancel', 'delete', 'writeoff', 'reduce', 'unadd', 'restore')),
    amount         numeric(12, 2) not null default 0,
    balance_before numeric(12, 2),
    balance_after  numeric(12, 2),
    repaid         numeric(12, 2),
    note           text,
    removed_by     text not null default '',
    day            date not null default ((now() at time zone 'Asia/Bangkok')::date),
    removed_at     timestamptz not null default now()
);
create index if not exists employee_loan_removals_employee on employee_loan_removals (employee_id);
create index if not exists employee_loan_removals_loan on employee_loan_removals (loan_id);
alter table employee_loan_removals enable row level security;

-- What was taken off before this table existed, read from the loans themselves (only while the table is empty, so a second run adds
-- nothing): every cancelled loan, and every ปรับยอด below zero. Who did it was not recorded then (removed_by '').
with ent as (
    select loan_id,
           coalesce(sum(amount) filter (where kind in ('add', 'adjust')), 0) as moved,
           coalesce(sum(amount) filter (where kind = 'repay'), 0)            as repaid
    from employee_loan_entries group by loan_id
), cancelled as (
    select l.id, l.employee_id, e.code, e.full_name, l.kind, l.amount, l.loan_date, 'cancel'::text as how,
           greatest(l.amount + coalesce(ent.moved, 0) - coalesce(ent.repaid, 0), 0) as cut,
           greatest(l.amount + coalesce(ent.moved, 0) - coalesce(ent.repaid, 0), 0) as before, 0::numeric as after,
           coalesce(ent.repaid, 0) as repaid, l.notes as note,
           coalesce(l.closed_date, (l.updated_at at time zone 'Asia/Bangkok')::date) as day, l.updated_at as at
    from employee_loans l join employees e on e.id = l.employee_id left join ent on ent.loan_id = l.id
    where l.status = 'cancelled'
), cut as (
    select l.id, l.employee_id, e.code, e.full_name, l.kind, l.amount, l.loan_date, x.amount as entry, x.note, x.entry_date, x.created_at,
           l.amount
           + coalesce((select sum(o.amount) from employee_loan_entries o where o.loan_id = l.id and o.kind in ('add', 'adjust')
                       and (o.entry_date, o.created_at) < (x.entry_date, x.created_at)), 0)
           - coalesce((select sum(o.amount) from employee_loan_entries o where o.loan_id = l.id and o.kind = 'repay'
                       and (o.entry_date, o.created_at) < (x.entry_date, x.created_at)), 0) as before,
           coalesce((select sum(o.amount) from employee_loan_entries o where o.loan_id = l.id and o.kind = 'repay'
                     and (o.entry_date, o.created_at) < (x.entry_date, x.created_at)), 0) as repaid
    from employee_loan_entries x join employee_loans l on l.id = x.loan_id join employees e on e.id = l.employee_id
    where x.kind = 'adjust' and x.amount < 0 and l.status <> 'cancelled'
)
insert into employee_loan_removals (loan_id, employee_id, code, employee, loan_kind, loan_amount, loan_date, how, amount, balance_before,
                                    balance_after, repaid, note, removed_by, day, removed_at)
select * from (
    select id, employee_id, code, full_name, kind, amount, loan_date, how, cut, before, after, repaid, note, '' as removed_by, day, at
    from cancelled
    union all
    select id, employee_id, code, full_name, kind, amount, loan_date, case when before + entry <= 0 then 'writeoff' else 'reduce' end,
           -entry, greatest(before, 0), greatest(before + entry, 0), repaid, note, '', entry_date, created_at
    from cut
) old
where not exists (select 1 from employee_loan_removals)
order by at;
