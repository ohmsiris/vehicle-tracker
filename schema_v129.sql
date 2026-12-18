-- schema_v129.sql -- the name of a worker's กะ (owner 18 Dec 2026: "กะ / เวลาทำงาน should be a selection ... it should choose for me").
-- Run AFTER schema_v128. Idempotent.
--   employees.shift_name   the named shift picked on the staff form: กะกลางวัน / กะกลางคืน / กะโรงซอง (Saraburi ผลิต), กะเช้า / กะบ่าย / กะดึก
--                          (หัวหน้างาน, ผู้ช่วยหัวหน้างาน), or a Kaeng Khoi ผลิต team, กะอาเล / กะขนม, whose day and night swap on the 1st
--                          and the 16th (so a team keeps no shift_start / shift_end). Empty = times set by hand, or none.
alter table employees add column if not exists shift_name text;
