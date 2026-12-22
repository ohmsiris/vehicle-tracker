-- schema_v136.sql -- GPS Universe's own history (owner, 22 Dec 2026: Universe said its history calls were fixed and asked us to
-- test again). Until now POST /api/v1/events typeId 2 answered empty, so the app's once-a-minute collector (schema_v133,
-- app/universe.py) was the only record. Now the app also asks that history -- when the server starts and each night -- and adds
-- what it has to universe_points by the same keep rules: the minutes lost to a restart, and the days before the collector existed.
-- Run AFTER schema_v135. Idempotent. No new table: three columns on universe_devices.
--
--   history_to    the newest report Universe's history has given for this box: the next run starts just before it
--   history_at    when the history was last asked
--   history_info  what the last answer looked like (rows, their keys, first / last time, what typeId 3 holds, the error if any):
--                 for checking Universe's side without Universe. It never holds a driver's details.
alter table universe_devices add column if not exists history_to   timestamptz;
alter table universe_devices add column if not exists history_at   timestamptz;
alter table universe_devices add column if not exists history_info jsonb;
