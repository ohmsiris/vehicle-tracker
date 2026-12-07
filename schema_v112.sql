-- schema_v112.sql -- เบิกกลางเดือน: the mid-month pay advance, recorded by the bookkeeper straight away (app/advances.py, owner 7 Dec 2026).
-- Run AFTER schema_v111. Idempotent.
--
--   advance_sheets  one sheet a pay month (26th - 25th, named by the 25th) a branch and a form, like the paper: drv = รายการเบิกกลางเดือน :
--                   พนักงานขับรถ, fac = รายการเบิกกลางเดือน : ช่าง / ออฟฟิศ / ฝ่ายผลิต. Made by the page the first time the month is opened.
--                   FOH: draft -> confirmed (ยืนยันรายการ); only the owner reopens one. Drivers: never confirmed, used as it stands. scans = the uploaded scan's page images (private bucket);
--                   read = the last AI read of them {state idle | reading | done | error, error, pages, unmatched, at}.
--   advance_rows    one person on a sheet. amount null = not drawing. source auto (drivers: 3,000 when the sheet is made), scan (read by
--                   the AI), manual (typed by the bookkeeper). unsure = to check against the scan before confirming. allowed = the owner
--                   let someone draw who has not had a salary yet (the bookkeeper cannot).
-- The drivers' sheet as it stands, and a confirmed FOH sheet, are the source of เบิกล่วงหน้า on the pay page (app/payroll.py, owner 7 Dec 2026).
-- New tables: row-level security on, no policies (only the server's service key reads them); listed in app/backup.py.
-- ---------------------------------------------------------------------------
create table if not exists advance_sheets (
    id            bigserial primary key,
    month         text not null check (month ~ '^[0-9]{4}-[0-9]{2}$'),
    branch        text not null default 'สระบุรี',
    form          text not null check (form in ('drv', 'fac')),
    status        text not null default 'draft' check (status in ('draft', 'confirmed')),
    scans         jsonb not null default '[]'::jsonb,        -- [{path, name, sha256, pages}] the uploaded scan, one entry a file
    read          jsonb,                                      -- the last AI read: {state, error, pages, unmatched, at}
    confirmed_by  text,
    confirmed_at  timestamptz,
    created_at    timestamptz default now(),
    updated_at    timestamptz default now(),
    unique (month, branch, form)
);

create table if not exists advance_rows (
    id           bigserial primary key,
    sheet_id     bigint not null references advance_sheets (id) on delete cascade,
    employee_id  uuid references employees (id) on delete set null,
    code         text,
    name         text,
    dept         text,
    amount       numeric(12, 2),                              -- null = not drawing
    source       text not null default 'manual' check (source in ('auto', 'scan', 'manual')),
    read_text    text,                                        -- what the AI read in the amount cell, as written
    unsure       boolean not null default false,
    allowed      boolean not null default false,              -- the owner's override for someone not eligible yet
    note         text,
    updated_by   text,
    updated_at   timestamptz default now(),
    unique (sheet_id, employee_id)
);
create index if not exists advance_rows_sheet_idx on advance_rows (sheet_id);

alter table advance_sheets enable row level security;
alter table advance_rows enable row level security;
revoke all on advance_sheets from anon, authenticated;
revoke all on advance_rows from anon, authenticated;
comment on table advance_sheets is 'เบิกกลางเดือน: one sheet a pay month, branch and form (drv / fac) -- app/advances.py';
comment on table advance_rows is 'เบิกกลางเดือน: one person on a sheet, amount null = not drawing -- app/advances.py';
