-- schema_v127.sql -- the LINE group's photos and videos are kept 7 days, then cleaned up (app/line_media.py, owner 18 Dec 2026).
-- Run AFTER schema_v126. Idempotent.
--   Supabase's free plan has 1 GB of file storage and the shift-leader group adds about 50 MB a day. Once a day (in the daytime) the
--   files older than 7 days are removed, EXCEPT what is still needed:
--     * every photo / video of a cleaning record that is still รอตรวจ (pending), and every photo / video of a working day that still has
--       a pending record (the owner's manual picker) -- kept as they are until he has checked them, however late;
--     * the photos of a confirmed / rejected cleaning record: kept as a smaller copy (same path, so every page still shows them).
--   The message rows (text, time, who) are never removed; only the file.
--   line_messages.media_cleanup     null = the file as LINE sent it; 'small' = replaced by a smaller copy; 'gone' = the file was removed
--   line_messages.media_cleanup_at  when
--   line_settings                   key / value: media_cleanup_on (the one off switch; missing = on), media_cleanup_last (the last run)
-- New table: row-level security on, no policies (only the server's service key reads it); listed in app/backup.py.
-- ---------------------------------------------------------------------------
alter table line_messages add column if not exists media_cleanup text check (media_cleanup in ('small', 'gone'));
alter table line_messages add column if not exists media_cleanup_at timestamptz;

create table if not exists line_settings (
    key        text primary key,
    value      jsonb not null default 'null',
    updated_at timestamptz not null default now()
);
alter table line_settings enable row level security;
