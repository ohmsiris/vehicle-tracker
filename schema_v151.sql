-- schema_v151.sql -- คำนวณเงินเดือน: ไฟล์โอนธนาคาร, the bank's own transfer file made from the pay page (app/payroll_bank.py, owner 29 Dec 2026:
-- "i need you to be able to have a button for me to export"). Run AFTER schema_v150. Idempotent.
--
--   employee_pay_rules.bank_account_name   the name the ACCOUNT is in, as the bank's file writes it (นาย / MR. and all): not always the
--                                          employee's own name (a wife's account), so the file never guesses it.
--   pay_bank_setup   one row (id 1): the parts of the bank's file that never change (the company's header line, the paying account, the
--                    fixed cells of every line), read from the last file the owner uploaded. No code and no file of the repo holds them.
--   pay_bank_files   one row per file made: month, transfer date, people, total, who and when. Never an account number.
-- New tables: row-level security on, no policies (only the server's service key reads them); listed in app/backup.py.
-- ---------------------------------------------------------------------------
alter table employee_pay_rules add column if not exists bank_account_name text;

create table if not exists pay_bank_setup (
    id         int primary key check (id = 1),
    header     jsonb not null,
    line       jsonb not null,
    file_start text not null default '',
    source     text not null default '',
    saved_at   timestamptz not null default now(),
    saved_by   text not null default ''
);
alter table pay_bank_setup enable row level security;
revoke all on pay_bank_setup from anon, authenticated;

create table if not exists pay_bank_files (
    id          bigint generated always as identity primary key,
    month       text not null check (month ~ '^\d{4}-\d{2}$'),
    pay_date    date not null,
    people      int not null check (people > 0),
    total       numeric(14,2) not null check (total > 0),
    fingerprint text not null default '',
    made_by     text not null default '',
    made_at     timestamptz not null default now()
);
create index if not exists idx_pay_bank_files_month on pay_bank_files (month, id);
alter table pay_bank_files enable row level security;
revoke all on pay_bank_files from anon, authenticated;
