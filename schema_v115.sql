-- schema_v115.sql -- เบิกกลางเดือน of แก่งคอย: advance_sheets.form also takes 'kk' (app/advances.py, owner 8 Dec 2026: "ใบเบิกกลางเดือน can
-- you set one up for kaeng khoi where everyone is forced to เบิก unless theyre ineligible"). Run AFTER schema_v114. Idempotent.
--
--   advance_sheets.form  drv | fac (สระบุรี, schema_v112) | kk = รายการเบิกกลางเดือน : แก่งคอย, every แก่งคอย person on one list (the one
--                        pay form of แก่งคอย). Like the drivers' sheet: everyone eligible starts ticked at 3,000, never confirmed, used for
--                        pay as it stands. Its rows are ordinary advance_rows.
-- Until this runs the page makes no แก่งคอย sheet (the tab says to run this file) and สระบุรี's two sheets work as before.
-- No new table: row-level security and app/backup.py as in schema_v112.
-- ---------------------------------------------------------------------------
-- the check on form had no name of its own in schema_v112 (postgres calls it advance_sheets_form_check): every check on advance_sheets
-- that names the form column is dropped, whatever it is called, then the one check is made again
do $$
declare
    c record;
begin
    for c in
        select con.conname
        from pg_constraint con
        where con.conrelid = 'public.advance_sheets'::regclass
          and con.contype = 'c'
          and pg_get_constraintdef(con.oid) ~ '\mform\M'
    loop
        execute format('alter table public.advance_sheets drop constraint %I', c.conname);
    end loop;
end
$$;

alter table public.advance_sheets add constraint advance_sheets_form_check check (form in ('drv', 'fac', 'kk'));

comment on table advance_sheets is 'เบิกกลางเดือน: one sheet a pay month, branch and form (drv / fac of สระบุรี, kk of แก่งคอย) -- app/advances.py';
