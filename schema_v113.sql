-- schema_v113.sql -- ใบลงเวลา: the paper time slips of ผลิต สระบุรี, read by Claude and checked by the bookkeeper (app/timeslip.py, owner 7 Dec 2026).
-- Run AFTER schema_v112. Idempotent.
--
--   timeslip_sheets  one sheet a pay month (26th - 25th, named by the 25th) a branch and a form (prod = ใบลงเวลา ผลิต; drv kept for the
--                    drivers' slip later). Made by the page the first time the month is opened. draft -> checked (ตรวจใบลงเวลาครบ, the
--                    bookkeeper); a new upload puts it back to draft. scans = the uploaded photos / PDF pages (private bucket, full size);
--                    read = the last AI read {state idle | reading | done | error, error, pages, usage, at}; acks = the owner's ดูแล้ว on
--                    information items {"<employee id>:<YYYY-MM-DD>:<kind>": {by, at}}.
--   timeslip_slips   one paper slip found on a page (page, pos = its place on the page, box = where it is). rows = the two reads of
--                    every written day (a, b) -- what is sure is worked out from them on each load; edits = the bookkeeper's fixes
--                    {"<day>.<field>": value}, which win over both reads and survive a re-read. state read | checked | twin (the same
--                    slip twice, kept once) | clash (two different slips of one person) | held (not this form / month) | replaced
--                    (a new photo took its place). match: how the person was found (code, name = a suggestion only, picked, none).
-- The slips never change pay by themselves: the owner's decisions go to attendance_reviews as before (owner, 7 Dec 2026).
-- New tables: row-level security on, no policies (only the server's service key reads them); listed in app/backup.py.
-- ---------------------------------------------------------------------------
create table if not exists timeslip_sheets (
    id          bigserial primary key,
    month       text not null check (month ~ '^[0-9]{4}-[0-9]{2}$'),
    branch      text not null default 'สระบุรี',
    form        text not null default 'prod' check (form in ('prod', 'drv')),
    status      text not null default 'draft' check (status in ('draft', 'checked')),
    scans       jsonb not null default '[]'::jsonb,           -- [{path, name, sha256, pages, by, at, replace}] one entry a file
    read        jsonb,                                         -- the last AI read: {state, error, pages, usage, at}
    acks        jsonb not null default '{}'::jsonb,            -- the owner's ดูแล้ว on information items
    checked_by  text,
    checked_at  timestamptz,
    created_at  timestamptz default now(),
    updated_at  timestamptz default now(),
    unique (month, branch, form)
);

create table if not exists timeslip_slips (
    id           bigserial primary key,
    sheet_id     bigint not null references timeslip_sheets (id) on delete cascade,
    page         int not null,                                 -- the scan page it was found on (numbered across the sheet's files)
    pos          int not null default 0,                       -- its place on that page (0 = first)
    box          jsonb,                                        -- {x0, y0, x1, y1 (0-1000 of the page), rotation}
    employee_id  uuid references employees (id) on delete set null,
    match        text not null default 'none' check (match in ('code', 'name', 'picked', 'none')),
    code_read    text,
    name_read    text,
    period_text  text,
    variant      text,                                         -- day_night (กลางวัน / กลางคืน) | shift12 (กะที่ 1 / กะที่ 2 ต่อกะ) | unknown
    summary      jsonb not null default '{}'::jsonb,           -- the สรุป box as read, quality, unread days, why held ...
    rows         jsonb not null default '[]'::jsonb,           -- [{day, date, a, b}] the two reads of each written day
    edits        jsonb not null default '{}'::jsonb,           -- the bookkeeper's fixes, which win over the reads
    state        text not null default 'read' check (state in ('read', 'checked', 'twin', 'clash', 'held', 'replaced')),
    uniform      boolean not null default false,               -- every written row the same to the minute
    updated_by   text,
    updated_at   timestamptz default now(),
    created_at   timestamptz default now(),
    unique (sheet_id, page, pos)
);
create index if not exists timeslip_slips_sheet_emp_idx on timeslip_slips (sheet_id, employee_id);

alter table timeslip_sheets enable row level security;
alter table timeslip_slips enable row level security;
revoke all on timeslip_sheets from anon, authenticated;
revoke all on timeslip_slips from anon, authenticated;
comment on table timeslip_sheets is 'ใบลงเวลา: one sheet a pay month, branch and form (prod / drv) -- app/timeslip.py';
comment on table timeslip_slips is 'ใบลงเวลา: one paper slip read twice, with the bookkeeper''s fixes -- app/timeslip.py';
