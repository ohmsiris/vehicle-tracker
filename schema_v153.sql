-- schema_v153.sql -- ไฟล์โอนธนาคาร: what each person's line was in the last file made (app/payroll_bank.py, owner 29 Dec 2026: "why are these
-- still here"). Run AFTER schema_v152. Idempotent.
--
--   pay_bank_sent   one row a person, written over by every file made: a fingerprint (sha256) of the account, never the number, and the
--                   name on the pay page. The card notes only what differs from it: a newly shared account, a changed account, an own name
--                   used for the first time. Nothing in the file is ever read from here.
-- New table: row-level security on, no policies (only the server's service key reads it); listed in app/backup.py.
-- ---------------------------------------------------------------------------
create table if not exists pay_bank_sent (
    employee_id  uuid primary key references employees(id) on delete cascade,
    account_mark text not null,
    name         text not null default '',
    month        text not null check (month ~ '^\d{4}-\d{2}$'),
    sent_at      timestamptz not null default now()
);
alter table pay_bank_sent enable row level security;
revoke all on pay_bank_sent from anon, authenticated;
