-- v97: Cartrack GPS, step 1 (owner, 29 Nov 2026): every night the app saves each matched truck's Cartrack odometer (metres, the GPS
-- box's own count -- KK #6 read 54,053,700 m while its dashboard says 220,189 km), and the difference from the previous night becomes a
-- 'gps' km reading the maintenance plan already uses (app/cartrack.py nightly()). Until this runs, nothing is saved.
create table if not exists cartrack_odometer (
  vehicle_id   uuid        not null references vehicles(id) on delete cascade,
  day          date        not null,                 -- the Thai date of the reading
  odometer_m   bigint      not null,                 -- Cartrack "odometer" (metres)
  engine_s     bigint,                               -- Cartrack "clock" as sent (engine time, not used yet)
  cartrack_ts  timestamptz,                          -- Cartrack "event_ts": when the box last reported
  read_at      timestamptz not null default now(),
  primary key (vehicle_id, day)
);
alter table cartrack_odometer enable row level security;
