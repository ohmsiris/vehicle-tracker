-- v119: บิลซันฟู้ด (owner, 15 Dec 2026). The owner's father types every ซันฟู้ด ใบส่งของ (note number, kg บด, kg ก้อน) through the month
-- (26th to 25th); on the 26th one button makes the month's ใบวางบิล (KK002-xxxx) and ใบเสร็จรับเงิน/ใบกำกับภาษี (IV-25xx-02mm), the
-- tax invoice is booked in tax_invoices (customer 02), and the month's notes lock. Replaces his Excel "ใบวางบิล sunfood.xlsx". app/sunfood.py
create table if not exists sunfood_prices (
  id bigserial primary key,
  from_date date not null,
  crushed numeric(10, 4) not null,        -- น้ำแข็งบด, baht per kg
  block numeric(10, 4) not null,          -- น้ำแข็งก้อน, baht per kg
  created_at timestamptz not null default now()
);
create table if not exists sunfood_bills (
  id bigserial primary key,
  period text not null unique,            -- 'YYYY-MM': the month the period ends in (26th of the month before to the 25th)
  bill_no text not null unique,           -- ใบวางบิล KK002-0062
  iv_no text not null,                    -- ใบกำกับภาษี IV-2569-0212
  bill_date date not null,                -- the 26th
  notes int not null default 0,
  kg_crushed numeric(14, 2) not null default 0,
  kg_block numeric(14, 2) not null default 0,
  amount numeric(14, 2) not null,         -- before VAT
  vat numeric(14, 2) not null,
  total numeric(14, 2) not null,
  tax_invoice_id bigint references tax_invoices(id) on delete set null,
  source text not null default 'app',     -- 'sheet' = a month billed from his Excel (history, no notes here)
  created_by text,
  created_at timestamptz not null default now()
);
create table if not exists sunfood_notes (
  id bigserial primary key,
  day date not null,
  note_no int not null,                   -- 7806; the book (เล่มที่) is (note_no - 1) / 50 + 1 = 157
  kg_crushed numeric(12, 2),
  kg_block numeric(12, 2),
  price_crushed numeric(10, 4),
  price_block numeric(10, 4),
  amount numeric(14, 2) not null default 0,
  void boolean not null default false,    -- ยกเลิก: a number not used for a delivery (spoilt, torn out)
  remark text,
  bill_id bigint references sunfood_bills(id) on delete set null,
  updated_by text,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);
create index if not exists sunfood_notes_no on sunfood_notes (note_no);
create index if not exists sunfood_notes_day on sunfood_notes (day);
create table if not exists sunfood_log (                     -- every add / change / delete / bill / undo, kept
  id bigserial primary key,
  at timestamptz not null default now(),
  who text,
  action text not null,
  note_no int,
  detail jsonb
);
alter table sunfood_prices enable row level security;
alter table sunfood_bills enable row level security;
alter table sunfood_notes enable row level security;
alter table sunfood_log enable row level security;
insert into sunfood_prices (from_date, crushed, block) select '2021-12-01', 0.60, 0.55 where not exists (select 1 from sunfood_prices);
