-- schema_v142.sql -- กล่องรับไฟล์ › ใบสรุปจ่ายเช็ค (HQ): the category the owner picked for a row the rules did not know
-- (app/acc_cheques.py save_rule / load_rules, owner 25 Dec 2026). Run AFTER schema_v141. Idempotent.
--
--   acc_cheque_rules   one row a remembered choice. text_key = the row's words lower-cased with digits, spaces and punctuation
--                      dropped (acc_cheques.rule_key), so next month's row with another date is the same row; payee_key = the payee's
--                      name the same way (null for เงินสด / a withdrawal: not a shop). what / payee = the words as HQ typed them
--                      when the choice was made (to read the table by eye). account = the cost category picked.
--                      A row of a later cheque run that the keyword rules do not know is sorted by its words first, then by its
--                      payee. The keyword rules always come first; picking อื่นๆ (7900) deletes the row.
-- New table: row-level security on, no policies (only the server's service key reads it); listed in app/backup.py.
create table if not exists acc_cheque_rules (
    text_key    text primary key,
    payee_key   text,
    what        text,
    payee       text,
    account     text not null references acc_accounts(code),
    updated_by  text,
    updated_at  timestamptz not null default now()
);
create index if not exists acc_cheque_rules_payee_key_idx on acc_cheque_rules (payee_key);
alter table acc_cheque_rules enable row level security;
