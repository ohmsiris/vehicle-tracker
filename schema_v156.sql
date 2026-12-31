-- ---------------------------------------------------------------------------
-- schema_v156.sql -- the freezer's spec, on the machine's own row. Run after schema_v9. Safe to run twice.
--
--   Owner, 31 Dec 2026: "I need the freezer spec as well". A tube machine has one freezer, so its spec sits on the machine
--   (เครื่องจักร > the machine's page > ฟรีซเซอร์). Nothing is filled in here: an empty box shows as ไม่ทราบ.
--   machines.freezer_make            who built the freezer
--   machines.freezer_year            the year it was installed (common era)
--   machines.freezer_tubes           tubes in the tube plate, all of them
--   machines.freezer_plugged         of those, how many are plugged (welded shut or blanked) and make no ice
--   machines.freezer_tube_size       as written on the paper, e.g. 1 1/2"
--   machines.freezer_tube_length     as written, e.g. 3.6 ม.
--   machines.freezer_tube_material   e.g. สเตนเลส 304
--   machines.condenser               คูลลิ่งทาวเวอร์ or Evaporative (empty = not said). The system picture on a machine's page has a
--                                    cooling tower, so it is not drawn for a machine with an evaporative condenser.
-- ---------------------------------------------------------------------------
alter table machines add column if not exists freezer_make text;
alter table machines add column if not exists freezer_year integer;
alter table machines add column if not exists freezer_tubes integer;
alter table machines add column if not exists freezer_plugged integer;
alter table machines add column if not exists freezer_tube_size text;
alter table machines add column if not exists freezer_tube_length text;
alter table machines add column if not exists freezer_tube_material text;
alter table machines add column if not exists condenser text;
