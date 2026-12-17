-- schema_v122.sql -- รอบเข้า CP on เส้นทางรถ (app/gps_cp.py, owner 17 Dec 2026): the page's settings. Run AFTER schema_v121. Idempotent.
--
--   gps_cp_settings   key -> value: queue ({"morning": [{"vehicle_id", "time": "04:30"}, ...], "evening": [...]}: ตารางคิว, the truck
--                     due at each time), morning_every_h (a morning truck comes back every N hours, owner: 4), expected ({"morning": 7,
--                     "evening": 4, "saturday_evening": 0}), late_min (minutes after its slot a trip counts late), leave_window
--                     ({"morning": ["03:30", "03:50"], ...}). A key not saved yet uses the code's default (app/gps_cp.DEFAULTS).
-- The trips themselves are never stored: they are worked out from cartrack_tracks.stops on each request.
-- New table: row-level security on, no policies (only the server's service key reads it); listed in app/backup.py.
create table if not exists gps_cp_settings (
    key         text primary key,
    value       jsonb not null,
    updated_by  text,
    updated_at  timestamptz not null default now()
);
alter table gps_cp_settings enable row level security;
