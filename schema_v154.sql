-- ---------------------------------------------------------------------------
-- schema_v154.sql -- a machine's overhaul round set by hand. Run after schema_v33. Safe to run twice.
--
--   machines.overhaul_plan   {"rounds": 3, "hours": 12000, "from": "2026-12-30", "meter": 0} = "overhaul in 3 oil changes", counted from the
--                            oil change of that day (its meter figure). For a compressor that WAS overhauled but nobody wrote the date
--                            (owner, 30 Dec 2026: the MYCOM pond machine). null = the plan counts from the last overhaul report as before.
--                            Cleared when an overhaul is logged on or after "from".
-- ---------------------------------------------------------------------------
alter table machines add column if not exists overhaul_plan jsonb;
