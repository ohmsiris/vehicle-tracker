-- ---------------------------------------------------------------------------
-- schema_v157.sql -- ใบกำกับภาษี แก่งคอย: the log of every change. Run after schema_v81. Safe to run twice.
--
--   Owner, 1 Jan 2027: December's โรงหมู ใบวางบิล was cancelled and made again twice in one afternoon, a delivery line deleted and another
--   typed again, and its number changed with it. Nothing said who, or what the old values were. "Do you want IceBox to keep a log of who
--   deletes or changes a line, with the old values?" -- "yes".
--   tax_invoice_log   one row per change on the page (app/tax_invoices.py _log): a delivery line added / edited / deleted, a ใบวางบิล made /
--                     cancelled, a row of the list added / edited / deleted, a ใบลดหนี้ made / cancelled, a price added / deleted.
--                     month = the paper's month (the bill's, or the delivery day's). invoice_id / line_id carry no foreign key: the row
--                     they name may be gone, which is what the log is for. old / new = the values before and after (only what changed
--                     on an edit). Rows are only ever added. Read by the owner alone (GET /api/tax-invoices/log).
-- New table: row-level security on, no policies (only the server's service key reads it); listed in app/backup.py.
-- ---------------------------------------------------------------------------
create table if not exists tax_invoice_log (
  id bigserial primary key,
  at timestamptz not null default now(),
  who text,
  action text not null,
  customer_code text,
  month text,
  doc_no text,
  invoice_id bigint,
  line_id bigint,
  line_day date,
  line_note text,
  old jsonb,
  new jsonb
);
create index if not exists tax_invoice_log_month on tax_invoice_log (month, id desc);
alter table tax_invoice_log enable row level security;
