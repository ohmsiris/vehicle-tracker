-- schema_v146.sql -- กล่องรับไฟล์: the points to check of a dropped file that have been looked at (app/inbox_points.py, owner 29 Dec 2026:
-- "is there a way for me to clear the require checking points"). Run AFTER schema_v145. Idempotent.
--
--   inbox_point_clears   one row per thing cleared on a file: key = what it is (the page, the line as read, the two figures), text = what
--                        the point said when it was cleared, who and when. เอากลับมา deletes the row; deleting the file deletes them.
-- Nothing reads this table but the list and the check page: not the books, not the pay page.
-- New table: row-level security on, no policies (only the server's service key reads it); listed in app/backup.py.
-- ---------------------------------------------------------------------------
create table if not exists inbox_point_clears (
    id         bigserial primary key,
    file_id    uuid not null references inbox_files (id) on delete cascade,
    key        text not null,
    text       text not null default '',
    cleared_by text not null default '',
    cleared_at timestamptz not null default now(),
    unique (file_id, key)
);
alter table public.inbox_point_clears enable row level security;
revoke all on public.inbox_point_clears from anon, authenticated;
