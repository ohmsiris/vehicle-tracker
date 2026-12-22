-- schema_v137.sql -- GPS Universe: the history's "odometer" is not the snapshot's (found 22 Dec 2026, the first time Universe's
-- history answered). The snapshot (typeId 1) gives the box's total, e.g. 12,871 km; the history (typeId 2) gives the km driven
-- since Thai midnight -- 0 at 00:01, 149 by night. universe_points.odometer_km stays the total; the day's count gets its own
-- column, so the two are never subtracted from each other (app/universe.py, day_scale). Run AFTER schema_v136. Idempotent.
alter table universe_points add column if not exists day_km double precision;   -- km since Thai midnight, from Universe's history

-- The first history run (22 Dec 2026 17:45, 18,061 rows in one write) put the day's count in odometer_km: moved here. A write
-- of that size is always a history run -- the collector writes at most a few rows a minute -- and no total is under 1,000 km.
update universe_points set day_km = odometer_km, odometer_km = null
 where day_km is null and odometer_km is not null and odometer_km < 1000
   and read_at in (select read_at from universe_points group by read_at having count(*) > 50);
