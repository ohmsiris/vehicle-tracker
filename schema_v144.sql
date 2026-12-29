-- schema_v144.sql -- ทำความสะอาดหน้าโรง: the photo sorter (app/foh_clean_ai.py, owner 29 Dec 2026: "ice bag photos keep showing up in
-- the cleaning records"). Run AFTER schema_v143. Idempotent.
--
--   foh_clean_photos.ai_kind   what the model saw in a photo the scan attached to a WAITING record: clean / ice / sheet / other / unsure.
--                              ice and sheet (a loading or sales paper) untick the photo (detached = true); the row stays, so the owner
--                              can tick it back (attached_by then becomes owner and the photo is never looked at again). null = not
--                              looked at (a video, an owner's photo, a decided record, the switch off).
--   foh_clean_photos.ai_at     when it was looked at (ตั้งค่า counts the month from it).
--   foh_clean_settings         new keys, no schema change: photo_sort (false = the one off switch; no row = on), and for a trial
--                              photo_sort_check / photo_sort_check_result.
-- No new table. Nothing here confirms a record: the owner still confirms each one.
alter table foh_clean_photos add column if not exists ai_kind text check (ai_kind in ('clean', 'ice', 'sheet', 'other', 'unsure'));
alter table foh_clean_photos add column if not exists ai_at timestamptz;
create index if not exists foh_clean_photos_ai_at on foh_clean_photos (ai_at) where ai_at is not null;
