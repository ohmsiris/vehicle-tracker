-- schema_v114.sql -- เส้นทางรถ (GPS), owner 7 Dec 2026 ("yes" to the live map, each truck's day with its usual route, its stops and a
-- Street View link): every night the app saves each matched truck's Cartrack trips and a slimmed GPS track of the day, and fills in
-- the past as far back as Cartrack keeps it (app/gps_routes.py job()). Run AFTER schema_v113. Idempotent. Until this runs, nothing is
-- saved and the page shows only the live map.
--
--   cartrack_trips   one Cartrack trip (ignition on -> off) of one of our trucks; day = the Thai date the trip started. The driver's
--                    name Cartrack sends with it is not kept. km = Cartrack's trip_distance.
--   cartrack_tracks  one truck's day as an encoded polyline (Google's format, precision 5), points at least 25 m apart: n_raw = the
--                    positions Cartrack sent, n = the ones kept. The usual route is drawn from the last 30 of these.
--   cartrack_days    a Thai date already fetched from Cartrack (even when none of our trucks drove): the backfill goes back from the
--                    oldest of these and stops after 21 days in a row with no trips.
-- New tables: row-level security on, no policies (only the server's service key reads them); listed in app/backup.py.
create table if not exists cartrack_trips (
  trip_id        text        primary key,                -- Cartrack's trip_id
  vehicle_id     uuid        not null references vehicles(id) on delete cascade,
  day            date        not null,                   -- the Thai date of the trip's start
  start_ts       timestamptz,
  end_ts         timestamptz,
  km             numeric,
  start_lat      double precision,
  start_lng      double precision,
  end_lat        double precision,
  end_lng        double precision,
  start_place    text,                                   -- Cartrack's address text
  end_place      text,
  start_geofence text,                                   -- the owner's own Fleetweb geofence, null when none
  end_geofence   text,
  idle_s         int,
  max_speed      int
);
create index if not exists cartrack_trips_vehicle_day on cartrack_trips (vehicle_id, day);
alter table cartrack_trips enable row level security;

create table if not exists cartrack_tracks (
  vehicle_id  uuid        not null references vehicles(id) on delete cascade,
  day         date        not null,
  points      text        not null default '',           -- encoded polyline
  n_raw       int,
  n           int,
  read_at     timestamptz default now(),
  primary key (vehicle_id, day)
);
alter table cartrack_tracks enable row level security;

create table if not exists cartrack_days (
  day         date        primary key,
  trips       int         not null default 0,            -- trips of our trucks that day
  trucks      int         not null default 0,            -- our trucks that drove
  fetched_at  timestamptz not null default now()
);
alter table cartrack_days enable row level security;

-- 7 Dec 2026, the same evening: a delivery truck keeps its engine running at the shops, so Cartrack's trips (ignition on -> off) hide
-- the stops; they are worked out from the box's MOTION_END -> MOTION_START events and kept with the day's track
-- ([{start_ts, end_ts, lat, lng, place, geofence, engine_on_min}], null for a box that sends no motion events).
alter table cartrack_tracks add column if not exists stops jsonb;
