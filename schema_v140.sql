-- schema_v140.sql -- ร้านสาขา: the register of every chain branch we deliver to (7-11, Big C, Lotus's, CJ) and the pool of
-- 7-Elevens that are about to open (owner, 22-24 Dec 2026). A branch that is on a driver's sheet is still the sheet's own row
-- (sale_route_customers): chain_stores only gives it a chain, a รหัสสาขา and a history, and holds the branches CP ALL has
-- announced ("Pre-Opening Data" mails) until the office puts them on a รถสาย. app/chain_stores.py keeps it in step with the
-- sheets every time the page opens. Run AFTER schema_v139. Idempotent.

create table if not exists chain_stores (
    id            bigint generated always as identity primary key,
    chain         text not null check (chain in ('7-11', 'bigc', 'lotus', 'cj')),
    branch_code   text,                                   -- รหัสสาขา as the chain writes it (7-11: 5 digits); null = the sheet row has none yet
    name          text not null,                          -- the branch's name without the chain and the code
    customer_id   bigint references sale_route_customers (id) on delete set null,   -- its row on a sheet; null = waiting for a รถสาย
    open_date     date,                                   -- as CP's notices now tell it (a postponement moves it)
    prev_open_date date,                                  -- the date before the last postponement
    deliver_date  date,                                   -- วันส่งสินค้าเข้าร้าน
    place         jsonb not null default '{}'::jsonb,     -- address parts from CP's file, the map's type / 24 ชั่วโมง
    map_path      text,                                   -- the map picture CP sent, in the private bucket
    source        text not null default 'sheet' check (source in ('sheet', 'cp', 'manual')),
    seen          jsonb,                                  -- the sheet row as last seen (route, prices, active, name): what changed since is history
    dismissed_at  timestamptz,                            -- ไม่ส่งร้านนี้: out of the pool, kept in the register
    dismissed_by  text,
    dismiss_note  text,
    assigned_at   timestamptz,                            -- put on a sheet from the pool
    assigned_by   text,
    created_at    timestamptz not null default now(),
    created_by    text
);
create unique index if not exists chain_stores_code on chain_stores (chain, branch_code) where branch_code is not null;
create unique index if not exists chain_stores_customer on chain_stores (customer_id) where customer_id is not null;
alter table chain_stores enable row level security;

-- every change to a branch, by whom: onto a sheet, to another รถสาย, เลิกส่ง, a new price, a new name
create table if not exists chain_store_events (
    id        bigint generated always as identity primary key,
    store_id  bigint not null references chain_stores (id) on delete cascade,
    at        timestamptz not null default now(),
    kind      text not null,
    note      text not null,
    who       text
);
create index if not exists chain_store_events_store on chain_store_events (store_id, id);
alter table chain_store_events enable row level security;

-- CP's files as they were read: one row per file (sha256: the same file forwarded twice is read once)
create table if not exists chain_mail_files (
    id          bigint generated always as identity primary key,
    sha256      text not null unique,
    filename    text not null,
    kind        text not null check (kind in ('report', 'map')),
    cp_date     date,                                     -- the report's own date (from its name or the mail's subject)
    source      text not null check (source in ('mail', 'upload')),
    message_id  text,
    subject     text,
    received_at timestamptz not null default now(),
    by_name     text,
    summary     jsonb
);
alter table chain_mail_files enable row level security;

-- one row per thing CP said about a branch (opening, postponed, renovation, closing, corrected); `key` is the content's hash, so a
-- line CP repeats in the next day's file is kept once. Nothing here changes a driver's sheet: the office reads it and decides.
create table if not exists chain_store_notices (
    id          bigint generated always as identity primary key,
    chain       text not null default '7-11',
    branch_code text not null,
    kind        text not null check (kind in ('preopen', 'postpone', 'renovate', 'close', 'edit')),
    name        text,
    data        jsonb not null default '{}'::jsonb,
    cp_date     date,
    key         text not null unique,
    file_id     bigint references chain_mail_files (id) on delete set null,
    seen_at     timestamptz,                              -- รับทราบ
    seen_by     text,
    created_at  timestamptz not null default now()
);
create index if not exists chain_store_notices_code on chain_store_notices (chain, branch_code);
alter table chain_store_notices enable row level security;

-- the key the owner's Gmail script posts with (POST /api/chain-mail/in). Only its sha256 is kept; a new key revokes the old one.
create table if not exists chain_mail_keys (
    id           bigint generated always as identity primary key,
    key_hash     text not null unique,
    created_at   timestamptz not null default now(),
    created_by   text,
    last_used_at timestamptz,
    revoked      boolean not null default false
);
alter table chain_mail_keys enable row level security;
