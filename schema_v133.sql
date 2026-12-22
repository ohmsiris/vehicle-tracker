-- schema_v133.sql -- GPS Universe (owner, 22 Dec 2026: "can we keep track ourselves and keep backend data"): the three trial trucks
-- (#3, #30, #38) carry Universe's box, not Cartrack's, and Universe's API gives only "where is it now" -- its history answers empty.
-- So the app asks that snapshot for every Universe truck once a minute and keeps the points itself (app/universe.py). Run AFTER
-- schema_v132. Idempotent. Until this runs nothing is asked and nothing is saved. Cartrack's side is not touched.
--
--   universe_devices  one row per Universe box whose plate is a truck here: which truck, the province Universe wants with every
--                     call, and the box's LATEST report (asked every minute, so the live map reads the database, not Universe).
--                     speed_kmh is worked out from the last two reports (Universe sends none); there is no ignition.
--   universe_points   the reports kept: one when the truck has moved 25 m or its odometer 50 m, one every 10 minutes while it
--                     stands, and the last report before it moved off. Nothing is ever deleted. Each night the day is turned into
--                     the same rows a Cartrack day makes (cartrack_trips with a trip_id that starts with "u", cartrack_tracks),
--                     so the day view, the usual route, the stop flags and the search read one place.
-- New tables: row-level security on, no policies (only the server's service key reads them); listed in app/backup.py.
create table if not exists universe_devices (
  device_id    bigint      primary key,                  -- Universe's deviceId
  vehicle_id   uuid        not null references vehicles(id) on delete cascade,
  plate        text        not null default '',          -- vehiclLicense as Universe writes it ("84-3954 สระบุรี")
  province     text        not null default '',          -- sent with every call
  gps_brand    text,
  gps_type     text,
  expires      text,                                     -- expiration_date as sent
  gps_ts       timestamptz,                              -- the latest report
  lat          double precision,
  lng          double precision,
  odometer_km  double precision,                         -- the box's own count, km
  address      text,
  gps_status   text,
  speed_kmh    real,
  read_at      timestamptz,                              -- when the app last asked and got an answer
  updated_at   timestamptz not null default now()
);
create index if not exists universe_devices_vehicle on universe_devices (vehicle_id);
alter table universe_devices enable row level security;

create table if not exists universe_points (
  id           bigserial   primary key,
  vehicle_id   uuid        not null references vehicles(id) on delete cascade,
  device_id    bigint,
  gps_ts       timestamptz not null,                     -- the box's own time of the report
  lat          double precision not null,
  lng          double precision not null,
  odometer_km  double precision,
  address      text,
  gps_status   text,
  read_at      timestamptz not null default now(),
  unique (vehicle_id, gps_ts)
);
alter table universe_points enable row level security;
