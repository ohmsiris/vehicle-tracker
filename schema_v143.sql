-- schema_v143.sql -- พนักงาน: the ID-card number, kept apart from the staff list (app/staff_private.py, owner 27 Dec 2026: read from
-- an ใบสมัครงาน on ตรวจเอกสาร, "nice to have"). Run AFTER schema_v142. Idempotent.
--
--   employee_private   one row a person: id_card = 13 digits, no spaces. A table of its own ON PURPOSE: no `select *` of employees, no
--                      staff list, print or export can carry the number by accident. Read by app/staff_private.py alone, one person
--                      at a time, for whoever may open พนักงาน (hidden on the page until แสดง). Never printed, never in the drivers'
--                      phone app. Goes with the employee when a row added by mistake is deleted.
-- New table: row-level security on, no policies (only the server's service key reads it); listed in app/backup.py.
create table if not exists employee_private (
    employee_id uuid primary key references employees (id) on delete cascade,
    id_card     text check (id_card is null or id_card ~ '^[0-9]{13}$'),
    updated_at  timestamptz not null default now()
);
alter table employee_private enable row level security;
