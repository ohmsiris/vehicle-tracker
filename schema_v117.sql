-- schema_v117.sql -- ทำความสะอาดหน้าโรง: the FOH cleaning record from the LINE shift-leader group's captions (app/foh_clean.py, owner 14 Dec 2026;
-- design Ticketing/FOH-design-2026-12-14.md). Run AFTER schema_v116 (needs line_messages of schema_v107 and employees). Idempotent.
--
--   foh_clean_tasks       the 40 items of the owner's list (FOH-cleaning-items-2026-12-14.xlsx) + #41 ฝาบ่อ. Nothing is ever removed.
--   foh_clean_task_rules  each item's status (now / later / not_tracked / mechanic / elsewhere) and rule, as a dated history: on working
--                         day D the row with the latest from_day <= D is in force. A change adds a row from a date; it never reaches back.
--                         rule = the mgr_recurring rule shape; daily {"every":1,"unit":"day"}, "within 7 days" {"every":7,"unit":"day"}.
--                         need_area false = a caption that names no area ticks every point (owner rule 14 Dec 2026).
--   foh_clean             one record per (caption row, item matched): pending until the OWNER confirms or rejects it. line_row_id is
--                         line_messages.id (IceBox's row id -- never LINE's message_id). match_key = what the scan matched, fixed at insert
--                         ('?' = no item named); the owner may change task_key / areas, and a rescan never brings the original back.
--                         day = the working day of done_at (Bangkok, the day changes at 04:00). source: line / owner (เจ้าของติ๊กเอง) /
--                         photo_ai (phase 2). no_photo = แจ้งไม่มีรูป. flags: caption_unsent, photo_unsent (phase 2: old_photo);
--                         รับทราบ keeps a flag as <flag>_seen (shown no more, never raised again by the next scan).
--   foh_clean_photos      the group's photos / videos attached to a record (attached_by auto / owner; detached = the owner unticked it,
--                         or it was unsent while the record waited -- kept for the record). thumb_path = customer-files/foh-clean/thumbs/
--                         <message_id>.jpg, made on first view.
--   foh_clean_misses      the owner's note on a missed cell (cause / fix -> the printed problem table) and excused ("ไม่ต้องทำวันนี้":
--                         no home warning, still X on paper). Missed cells themselves are worked out, never stored.
--   foh_clean_settings    count_from (เริ่มนับ: misses, X and warnings start that day; owner: 02/12/2026), group_id (the shift-leader group;
--                         only its posts are read). Phase 2 adds ai_daily_cap_thb / ai_month_cap_thb.
--   foh_clean_last        view: the last day each point was done, with no date window (home warnings, a weekly point's clock).
-- No rounds (owner 14 Dec 2026: ล้างกรอง is two daily points, บ่อ 1 and ถังน้ำดี). เติมคลอรีน is the foot bath / sack tub job (no item of its own).
-- New tables: row-level security on, no policies (only the server's service key reads them); listed in app/backup.py.
-- The parked foh_* tables of schema_v88 (the November phone page) are not touched.
-- ---------------------------------------------------------------------------
create table if not exists foh_clean_tasks (
    key        text primary key,
    no         int not null unique,
    name       text not null,
    sheet_freq text not null default '',
    sort       int not null default 0
);

create table if not exists foh_clean_task_rules (
    id         bigserial primary key,
    task_key   text not null references foh_clean_tasks (key) on delete cascade,
    from_day   date not null,
    status     text not null check (status in ('now', 'later', 'not_tracked', 'mechanic', 'elsewhere')),
    rule       jsonb not null default '{"every": 1, "unit": "day"}',
    need_area  boolean not null default false,
    set_by     text not null default '',
    set_at     timestamptz not null default now(),
    unique (task_key, from_day)
);

create table if not exists foh_clean (
    id           bigserial primary key,
    line_row_id  bigint references line_messages (id),
    match_key    text not null default '?',
    task_key     text references foh_clean_tasks (key),
    areas        text[] not null default '{}',
    area_named   boolean not null default false,
    area_unknown boolean not null default false,
    day          date,
    done_at      timestamptz,
    done_at_from text not null default 'post' check (done_at_from in ('post', 'owner', 'ai')),
    ai_done_at   timestamptz,
    source       text not null check (source in ('line', 'owner', 'photo_ai')),
    status       text not null default 'pending' check (status in ('pending', 'confirmed', 'rejected', 'void', 'dismissed')),
    no_photo     boolean not null default false,
    line_user_id text,
    poster       text,
    worker_id    uuid references employees (id) on delete set null,
    caption      text not null default '',
    note         text not null default '',
    reason       text not null default '',
    fix          text not null default '',
    flags        text[] not null default '{}',
    decided_at   timestamptz,
    decided_by   text,
    ai           jsonb,
    created_at   timestamptz not null default now(),
    updated_at   timestamptz not null default now(),
    unique (line_row_id, match_key)
);
create index if not exists foh_clean_day on foh_clean (day, task_key);
create index if not exists foh_clean_status on foh_clean (status) where status = 'pending';

create table if not exists foh_clean_photos (
    id          bigserial primary key,
    clean_id    bigint not null references foh_clean (id) on delete cascade,
    line_row_id bigint not null references line_messages (id),
    kind        text not null default 'image',
    thumb_path  text,
    attached_by text not null default 'auto' check (attached_by in ('auto', 'owner')),
    detached    boolean not null default false,
    unsent      boolean not null default false,
    unique (clean_id, line_row_id)
);
create index if not exists foh_clean_photos_line on foh_clean_photos (line_row_id);

create table if not exists foh_clean_misses (
    id        bigserial primary key,
    task_key  text not null references foh_clean_tasks (key),
    area      text not null default '',
    day       date not null,
    cause     text not null default '',
    fix       text not null default '',
    excused   boolean not null default false,
    noted_by  text not null default '',
    noted_at  timestamptz not null default now(),
    unique (task_key, area, day)
);

create table if not exists foh_clean_settings (
    key        text primary key,
    value      jsonb not null,
    updated_at timestamptz not null default now()
);

-- the last day each point was done, with no date window. "done" = confirmed (the owner's ticks too), or waiting from a caption (an
-- AI-only record never counts until confirmed). last_confirmed_day is the printed sheet's clock.
create or replace view foh_clean_last with (security_invoker = true) as
select c.task_key, a.area,
       max(c.day) as last_day,
       max(c.day) filter (where c.status = 'confirmed') as last_confirmed_day
  from foh_clean c
 cross join lateral unnest(case when cardinality(c.areas) = 0 then array[''] else c.areas end) as a (area)
 where c.task_key is not null and c.day is not null and not c.area_unknown
   and (c.status = 'confirmed' or (c.status = 'pending' and c.source <> 'photo_ai'))
 group by c.task_key, a.area;

-- line_shift.load and the cleaning scan read line_messages by event_at
create index if not exists line_messages_event_at on line_messages (event_at);

alter table foh_clean_tasks enable row level security;
alter table foh_clean_task_rules enable row level security;
alter table foh_clean enable row level security;
alter table foh_clean_photos enable row level security;
alter table foh_clean_misses enable row level security;
alter table foh_clean_settings enable row level security;
revoke all on foh_clean_tasks from anon, authenticated;
revoke all on foh_clean_task_rules from anon, authenticated;
revoke all on foh_clean from anon, authenticated;
revoke all on foh_clean_photos from anon, authenticated;
revoke all on foh_clean_misses from anon, authenticated;
revoke all on foh_clean_settings from anon, authenticated;
revoke all on foh_clean_last from anon, authenticated;
comment on table foh_clean_tasks is 'FOH cleaning items (the owner''s list of 40 + ฝาบ่อ) -- app/foh_clean.py';
comment on table foh_clean_task_rules is 'FOH cleaning: each item''s status and rule from a date (dated history, never changed in place) -- app/foh_clean.py';
comment on table foh_clean is 'FOH cleaning records from LINE captions, pending until the owner confirms -- app/foh_clean.py';
comment on table foh_clean_photos is 'FOH cleaning: the group''s photos attached to a record -- app/foh_clean.py';
comment on table foh_clean_misses is 'FOH cleaning: the owner''s note / excuse on a missed cell -- app/foh_clean.py';
comment on table foh_clean_settings is 'FOH cleaning settings: count_from (เริ่มนับ), group_id -- app/foh_clean.py';
comment on view foh_clean_last is 'FOH cleaning: last day each point was done (no date window) -- app/foh_clean.py';

-- seed: the 41 items (app/foh_clean.py TASKS; tests/test_foh_clean.py checks they agree)
insert into foh_clean_tasks (no, key, name, sheet_freq, sort) values
  (6, 'toilet', 'ห้องน้ำพนักงาน', 'ทุกวัน', 10),
  (8, 'footbath', 'อ่างล้างเท้า (เปลี่ยนน้ำ + คลอรีน)', 'ทุกวัน', 20),
  (9, 'sackbath', 'อ่างล้างกระสอบ', 'ทุกวัน', 30),
  (1, 'yard', 'พื้นลานด้านหน้า', 'ทุกวัน', 40),
  (4, 'mroom_floor', 'พื้นห้องเครื่อง', 'ทุกวัน', 50),
  (37, 'filter', 'ล้างกรอง (backwash)', '-', 60),
  (38, 'water_test', 'ตรวจน้ำ (pH / TDS)', '-', 70),
  (18, 'curtain', 'ม่าน', 'สัปดาห์ละครั้ง', 80),
  (22, 'dip_tank', 'บ่อจุ่มซอง', 'สัปดาห์ละครั้ง', 90),
  (41, 'tank_lid', 'ฝาบ่อ', 'สัปดาห์ละครั้ง', 100),
  (26, 'cold_top', 'ห้องเย็นตู้บน', 'สัปดาห์ละครั้ง', 110),
  (27, 'cold_bottom', 'ห้องเย็นตู้ล่าง', 'สัปดาห์ละครั้ง', 120),
  (28, 'cold_pack', 'ห้องเย็นเก็บน้ำแข็งแพ็ค', 'สัปดาห์ละครั้ง', 130),
  (2, 'line_floor', 'พื้นไลน์ผลิต', 'ทุกวัน', 140),
  (3, 'settling_floor', 'พื้น บ่อตกตะกอน', 'ทุกวัน', 150),
  (10, 'chlorine_ppm', 'วัดคลอรีน ppm (อ่างเท้า 100, อ่างกระสอบ 800)', 'ทุกวัน', 160),
  (19, 'walls', 'ผนัง', 'สัปดาห์ละครั้ง', 170),
  (20, 'lights', 'หลอดไฟ', 'สัปดาห์ละครั้ง', 180),
  (21, 'ceiling', 'เพดาน', 'สัปดาห์ละครั้ง', 190),
  (23, 'crane', 'เครน', 'สัปดาห์ละครั้ง', 200),
  (24, 'sack_rack', 'ราว / ชั้นวางกระสอบ', 'สัปดาห์ละครั้ง', 210),
  (31, 'bug_lamp', 'หลอดไฟดักแมลง', 'เดือนละครั้ง', 220),
  (35, 'extinguisher', 'ถังดับเพลิง (7 ถัง)', 'เดือนละครั้ง', 230),
  (5, 'trash_bins', 'ถังขยะ', 'ทุกวัน', 240),
  (7, 'hand_basin', 'อ่างล้างมือ', 'ทุกวัน', 250),
  (11, 'chlorine_tank', 'ถังน้ำคลอรีน', 'ทุกวัน', 260),
  (12, 'crusher', 'เครื่องโม่น้ำแข็ง', 'ทุกวัน', 270),
  (13, 'block_cutter', 'เครื่องตัดก้อน', 'ทุกวัน', 280),
  (14, 'splitter', 'เครื่องผ่ากั๊ก', 'ทุกวัน', 290),
  (15, 'hand_saw', 'เครื่องซอยมือ', 'ทุกวัน', 300),
  (16, 'grinder', 'เครื่องบดน้ำแข็ง', 'ทุกวัน', 310),
  (17, 'screw', 'สกรูเหยียบน้ำแข็ง', 'ทุกวัน', 320),
  (25, 'locker_room', 'ห้องแต่งตัว', 'สัปดาห์ละครั้ง', 330),
  (30, 'water_tub', 'อ่างน้ำ', 'สัปดาห์ละครั้ง', 340),
  (32, 'ice_stand', 'แท่นรองน้ำแข็งซอง', 'เดือนละครั้ง', 350),
  (33, 'tarp', 'ผ้าใบคลุมบ่อ', 'เดือนละครั้ง', 360),
  (40, 'rental_bins', 'ล้างถังน้ำแข็งเช่า', '-', 370),
  (29, 'oil_tub', 'อ่างน้ำมัน', 'สัปดาห์ละครั้ง', 380),
  (34, 'elec_cabinet', 'ตู้ไฟ', 'เดือนละครั้ง', 390),
  (36, 'freeze_cooling', 'ล้างฟรีซ / คูลลิ่ง', 'เดือนละครั้ง', 400),
  (39, 'truck', 'ล้างรถ', '-', 410)
on conflict (key) do nothing;

-- one rule row each from 01/12/2026: status and days
insert into foh_clean_task_rules (task_key, from_day, status, rule, need_area, set_by)
select s.task_key, date '2026-12-01', s.status, jsonb_build_object('every', s.every, 'unit', 'day'), false, 'schema_v117'
  from (values
  ('toilet', 'now', 1),
  ('footbath', 'now', 1),
  ('sackbath', 'now', 1),
  ('yard', 'now', 1),
  ('mroom_floor', 'now', 1),
  ('filter', 'now', 1),
  ('water_test', 'now', 1),
  ('curtain', 'now', 7),
  ('dip_tank', 'now', 7),
  ('tank_lid', 'now', 7),
  ('cold_top', 'now', 7),
  ('cold_bottom', 'now', 7),
  ('cold_pack', 'now', 7),
  ('line_floor', 'later', 1),
  ('settling_floor', 'later', 1),
  ('chlorine_ppm', 'later', 1),
  ('walls', 'later', 7),
  ('lights', 'later', 7),
  ('ceiling', 'later', 7),
  ('crane', 'later', 7),
  ('sack_rack', 'later', 7),
  ('bug_lamp', 'later', 30),
  ('extinguisher', 'later', 30),
  ('trash_bins', 'not_tracked', 1),
  ('hand_basin', 'not_tracked', 1),
  ('chlorine_tank', 'not_tracked', 1),
  ('crusher', 'not_tracked', 1),
  ('block_cutter', 'not_tracked', 1),
  ('splitter', 'not_tracked', 1),
  ('hand_saw', 'not_tracked', 1),
  ('grinder', 'not_tracked', 1),
  ('screw', 'not_tracked', 1),
  ('locker_room', 'not_tracked', 7),
  ('water_tub', 'not_tracked', 7),
  ('ice_stand', 'not_tracked', 30),
  ('tarp', 'not_tracked', 30),
  ('rental_bins', 'not_tracked', 1),
  ('oil_tub', 'mechanic', 7),
  ('elec_cabinet', 'mechanic', 30),
  ('freeze_cooling', 'mechanic', 30),
  ('truck', 'elsewhere', 1)
       ) as s (task_key, status, every)
on conflict (task_key, from_day) do nothing;

-- เริ่มนับ: 02/12/2026 (owner, 14 Dec 2026: misses and warnings for the owner only; the staff notice comes later)
insert into foh_clean_settings (key, value) values ('count_from', '"2026-12-02"') on conflict (key) do nothing;

-- the shift-leader group: the single group the bot has recorded (nothing is seeded if there are several -- the owner picks)
insert into foh_clean_settings (key, value)
select 'group_id', to_jsonb(min(group_id))
  from line_messages
 where source_type = 'group' and group_id is not null
having count(distinct group_id) = 1
on conflict (key) do nothing;
