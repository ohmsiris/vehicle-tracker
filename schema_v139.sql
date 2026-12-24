-- schema_v139.sql -- GPS Universe: the ignition, the speed and the fuel (owner, 24 Dec 2026: Universe added acc "ON"/"OFF", speed
-- and fuel to the history rows of POST /api/v1/events typeId 2). They are kept with each point the app takes from that history
-- (app/universe.py): a day then knows how long the engine ran at each stop, each trip's top speed and its idling. The snapshot
-- (typeId 1) has none of them, so a point the collector read itself leaves them empty. Run AFTER schema_v138. Idempotent.
alter table universe_points add column if not exists engine_on boolean;   -- acc: true = "ON"
alter table universe_points add column if not exists speed_kmh real;      -- the box's own speed at the report
alter table universe_points add column if not exists fuel      real;      -- as Universe sends it (unit not stated in their guide)
