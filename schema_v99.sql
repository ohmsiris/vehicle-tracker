-- v99: ปิดงวด on the pay page (owner, 29 Nov 2026: "i want this page to have full details (both excels we drafted last night combined
-- so i know the สะสมคงยกมา ยกไป too)"). When the owner finishes a pay month he presses ปิดงวด: the month's figures are stored here and
-- the page shows them from then on, with a "ปิดงวดแล้ว" banner; the owner may reopen it. The next month's สะสมยกมา is this month's
-- สะสมยกไป (app/payroll_money.py savings_bf); ค้างยกมา / ยกไป always come from the loans ledger, never from these rows.
-- Written only by app/payroll_close.py (the owner's endpoints in app/main.py); app/payroll.py only reads. Backed up by app/backup.py.
--
-- pay_closings: one row a pay month. status closed = the month's figures are these; reopened = they were, and are not any more (the
-- row and its lines are kept until the month is closed again, history holds the earlier close / reopen pairs, and pay_closing_archive
-- keeps each earlier close's figures whole). Only a 'closed' row counts: it is written LAST, after the lines, so lines without a closed
-- row are never read.
create table if not exists pay_closings (
    month        text primary key check (month ~ '^20[0-9]{2}-(0[1-9]|1[0-2])$'),
    status       text not null check (status in ('closed', 'reopened')),
    closed_at    timestamptz not null default now(),
    closed_by    text not null,                 -- "เจ้าของ" or the owner-role user's name (main.py _who)
    reopened_at  timestamptz,
    reopened_by  text,
    reopen_note  text,
    fingerprint  text not null,                 -- the figures the owner confirmed (payroll_money.fingerprint)
    totals       jsonb not null,                -- per form: people, sums, bank / cash
    open_items   jsonb not null,                -- what was yellow / red when he closed it (the confirm's list)
    answer       jsonb not null,                -- the page's whole answer at closing (no account numbers: the pay page never reads them)
    history      jsonb not null default '[]'::jsonb   -- earlier close / reopen pairs
);
alter table pay_closings enable row level security;
revoke all on public.pay_closings from anon, authenticated;

-- pay_closing_lines: one row a person of a closed month, every money figure (null = not final when it was closed). No foreign key to
-- pay_closings on purpose: the lines are written first and the closed row last (the commit flag).
create table if not exists pay_closing_lines (
    month        text not null check (month ~ '^20[0-9]{2}-(0[1-9]|1[0-2])$'),
    employee_id  uuid not null references employees(id) on delete restrict,   -- someone with a closed month can only be ลาออก, never deleted
    code         text not null,
    form         text not null check (form in ('drv', 'fac')),                  -- พนักงานขับรถ / ช่าง+ออฟฟิศ+ฝ่ายผลิต
    branch       text,
    pay_group    text,
    held         boolean not null default false,                                -- a branch set aside (แก่งคอย): information only, never read back as a balance
    left_before  boolean not null default false,                                -- left earlier, only savings paid back
    state        text not null check (state in ('ok', 'carry', 'miss')),
    days numeric, wage numeric, commission numeric, bag numeric, ot numeric, trip numeric, bonus numeric, extra numeric, refund numeric,
    income numeric,
    savings numeric, advance numeric, loan numeric, loan_card numeric, common numeric, penalty numeric, other numeric, sso numeric,
    deductions numeric, net numeric,
    save_bf numeric, save_cf numeric, owe_bf numeric, owe_cf numeric,
    paid_by      text check (paid_by in ('bank', 'cash')),
    primary key (month, employee_id)
);
alter table pay_closing_lines enable row level security;
revoke all on public.pay_closing_lines from anon, authenticated;

-- pay_closing_archive: a closed month's figures exactly as they were closed, copied when the owner reopens it (review, 29 Nov 2026: HQ
-- may already have printed slips from them, and closing the month again replaces its pay_closings row and its lines). One row a
-- reopening: the closed row's answer / totals / open items and every line (as JSON). Written only by app/payroll_close.py reopen(),
-- read by nobody but the backup (app/backup.py). No account number: neither source table has one.
create table if not exists pay_closing_archive (
    id           bigint generated always as identity primary key,
    month        text not null check (month ~ '^20[0-9]{2}-(0[1-9]|1[0-2])$'),
    closed_at    timestamptz,
    closed_by    text,
    reopened_at  timestamptz not null default now(),
    reopened_by  text,
    reopen_note  text,
    fingerprint  text,
    totals       jsonb,
    open_items   jsonb,
    answer       jsonb,
    lines        jsonb not null default '[]'::jsonb
);
create index if not exists pay_closing_archive_month on pay_closing_archive (month);
alter table pay_closing_archive enable row level security;
revoke all on public.pay_closing_archive from anon, authenticated;

-- งดเบี้ยขยัน (HQ withheld SB-PD028 and SB-PD049 in 10/2026 although they worked every day): {"YYYY-MM": "the reason"}, set on the pay
-- page's rule form (app/payroll_rules.py)
alter table employee_pay_rules add column if not exists bonus_off jsonb;
-- จ่ายโดย: applied by migration on 28 Nov 2026 (schema_v96, its file never reached the repo) -- the same columns, harmless when there.
-- bank_account is read by the owner's export alone, never by the pay page.
alter table employee_pay_rules add column if not exists paid_by text check (paid_by in ('bank', 'cash'));
alter table employee_pay_rules add column if not exists paid_by_source text;
alter table employee_pay_rules add column if not exists bank_account text;
