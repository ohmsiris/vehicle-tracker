-- schema_v131.sql -- the morning AMR robot: PEA's 15-minute meter readings fetched by IceBox itself (app/amr_pull.py, owner 21 Dec 2026).
-- Run AFTER schema_v130. Idempotent.
--   PEA has no API for its AMR system; once a day from 06:00 IceBox signs in to the AMR web site with each meter's own login (Railway
--   variables AMR_USER_n / AMR_PASS_n, never stored here) and saves the monthly kWh report into elec_amr_readings, the table the hand
--   exports went to.
--   elec_settings      key / value: amr_pull_on (the one off switch; missing = on), amr_pull_last (the last run, per meter),
--                      amr_pull_gaps ({ca: {month: slots}}: months the site itself did not have in full -- flagged, not asked again),
--                      amr_pull_reach (with no login set: can the server open the site's login page)
--   amr_month_slots()  how many 15-minute slots each meter has per month (Bangkok time), so the robot knows which months are not
--                      complete. One jsonb value, like amr_days().
-- New table: row-level security on, no policies (only the server's service key reads it); listed in app/backup.py.
-- ---------------------------------------------------------------------------
create table if not exists elec_settings (
    key        text primary key,
    value      jsonb not null default 'null',
    updated_at timestamptz not null default now()
);
alter table elec_settings enable row level security;

create or replace function amr_month_slots(p_from date default '2000-01-01')
returns jsonb language sql stable as $$
  select coalesce(jsonb_agg(jsonb_build_object('ca', ca_no, 'month', m, 'slots', n) order by ca_no, m), '[]'::jsonb) from (
    select ca_no, to_char(slot_start at time zone 'Asia/Bangkok', 'YYYY-MM') m, count(*) n
    from elec_amr_readings
    where slot_start >= (p_from::timestamp at time zone 'Asia/Bangkok')
    group by 1, 2
  ) x
$$;
alter function public.amr_month_slots(date) set search_path = public, pg_temp;
revoke all on function public.amr_month_slots(date) from public, anon, authenticated;
