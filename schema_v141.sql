-- schema_v141.sql -- ความเร็ว · ติดเครื่อง on เส้นทางรถ (app/gps_speed.py, owner 24 Dec 2026). Run AFTER schema_v140. Idempotent.
--
--   gps_speed_days       a VIEW over cartrack_trips, one row a truck a day: what the board needs of a day without reading every
--                        trip of the year. speeds = the top speeds of the day's trips from 70 km/h up (the fastest first), so the
--                        speed lines (รถเล็ก 100, รถใหญ่ 90 by default) are a setting and never part of the view; a top speed over
--                        160 is a GPS glitch and is left out. km_speed / speed_trips = the km and trips that carry a top speed
--                        (a GPS Universe day before it sent speed has none). run_s = the time of the trips whose idling is known,
--                        idle_s = their idling. universe = a GPS Universe day (trip_id starts with "u").
--                        The two GPS suppliers cut a day differently. A Cartrack trip runs from ignition on to ignition off, so
--                        a morning of shops with the engine left running is inside the trips and Cartrack's own idling figure
--                        covers it. A Universe trip is only the driving between two stops (app/universe.trips_of): the engine
--                        left running at a shop is on the STOP (cartrack_tracks.stops[].engine_on_min). So for a Universe day
--                        the stops' engine-on time is added to both idle_s and run_s (stop_idle_s = that part), or its trucks
--                        would look as if they never idled. The two figures are still not the same measure: IceBox counts
--                        every minute of a stop, Cartrack reports less for the same day (its own rule) -- the board says so.
--                        security_invoker: the view reads cartrack_trips as the caller, so its row-level security holds (only the
--                        server's service key reads it).
--   gps_speed_settings   key -> value (a number): line_small, line_big, over_more, idle_red, idle_amber, lph_small, lph_big,
--                        fuel_price. A key not saved yet uses the code's default (app/gps_speed.DEFAULTS).
-- New table: row-level security on, no policies (only the server's service key reads it); listed in app/backup.py.
create or replace view gps_speed_days with (security_invoker = true) as
with d as (
    select vehicle_id,
           day,
           count(*)::int                                                                                   as trips,
           coalesce(sum(km), 0)::float8                                                                    as km,
           coalesce(sum(km) filter (where max_speed is not null), 0)::float8                               as km_speed,
           count(max_speed)::int                                                                           as speed_trips,
           max(max_speed) filter (where max_speed <= 160)                                                  as top,
           coalesce(array_agg(max_speed order by max_speed desc) filter (where max_speed between 70 and 160), '{}'::int[]) as speeds,
           coalesce(sum(idle_s), 0)::int                                                                   as idle_s,
           coalesce(sum(greatest(extract(epoch from end_ts - start_ts), 0)) filter (where idle_s is not null), 0)::int as run_s,
           bool_or(trip_id like 'u%')                                                                      as universe
    from cartrack_trips
    group by vehicle_id, day)
select d.vehicle_id, d.day, d.trips, d.km, d.km_speed, d.speed_trips, d.top, d.speeds,
       d.idle_s + coalesce(s.on_s, 0)  as idle_s,
       d.run_s + coalesce(s.on_s, 0)   as run_s,
       d.universe,
       coalesce(s.on_s, 0)             as stop_idle_s
from d
left join lateral (
    select (sum((x ->> 'engine_on_min')::numeric) * 60)::int as on_s
    from cartrack_tracks k
    cross join lateral jsonb_array_elements(case when jsonb_typeof(k.stops) = 'array' then k.stops else '[]'::jsonb end) x
    where d.universe and d.run_s > 0 and k.vehicle_id = d.vehicle_id and k.day = d.day) s on true;
revoke all on gps_speed_days from anon, authenticated;

create table if not exists gps_speed_settings (
    key         text primary key,
    value       jsonb not null,
    updated_by  text,
    updated_at  timestamptz not null default now()
);
alter table gps_speed_settings enable row level security;
