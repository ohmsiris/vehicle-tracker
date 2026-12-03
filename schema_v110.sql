-- schema_v110.sql -- who is who in the shift leaders' LINE group (app/line_shift.py, owner 3 Dec 2026). Run AFTER schema_v107. Idempotent.
--
--   line_people   a LINE user_id (line_messages.user_id) -> an employee. counts = their group posts are shift evidence: the timetable reads
--                 their scans around the times they post (เช้า / บ่าย / ดึก), and each paid day gets LINE ตรงกัน / ไม่ตรง / ยืนยันไม่ได้.
--                 counts false = never evidence (the owner's own accounts, สุกัญญา the office clerk). Changed by the owner on ตั้งค่า.
-- Seeded with the six names the owner confirmed (3 Dec 2026), looked up in line_messages by display_name; a name not in the log yet is
-- simply not seeded (the owner names it on ตั้งค่า once it has posted).
-- New table: row-level security on, no policies (only the server's service key reads it); listed in app/backup.py.
-- ---------------------------------------------------------------------------
create table if not exists line_people (
    user_id      text primary key,
    employee_id  uuid references employees (id) on delete set null,
    counts       boolean not null default true,
    display_name text,
    note         text,
    updated_at   timestamptz not null default now()
);
create index if not exists line_people_employee_idx on line_people (employee_id);

alter table line_people enable row level security;
revoke all on line_people from anon, authenticated;
comment on table line_people is 'LINE group poster -> employee; counts = their post times are shift evidence (app/line_shift.py)';

insert into line_people (user_id, employee_id, counts, display_name, note)
select m.user_id, e.id, s.counts, m.display_name, s.note
  from (values ('ปาปี้', 'SB-FR014', true, null),
               ('สำเนา 😊', 'SB-FR008', true, null),
               ('อุ๊', 'SB-FR009', true, null),
               ('khin', 'SB-FR075', true, null),
               ('Thu Zar', 'SB-FR017', true, 'ผู้ช่วยหัวหน้างาน'),
               ('หนึ่ง สุกัญญา', 'SB-FR007', false, 'เสมียนออฟฟิศ ไม่ใช่กะ')) as s (line_name, code, counts, note)
  join employees e on upper(e.code) = s.code
  join (select distinct on (user_id) user_id, display_name from line_messages
         where user_id is not null and source_type = 'group' and display_name is not null
         order by user_id, id desc) m on m.display_name = s.line_name
on conflict (user_id) do nothing;

-- the owner's own accounts (the ones that set the bot up on 01/12/2026 in a 1:1 chat): never shift evidence, and not asked about
insert into line_people (user_id, employee_id, counts, display_name, note)
select distinct on (user_id) user_id, null::uuid, false, display_name, 'เจ้าของ'
  from line_messages
 where user_id is not null and source_type = 'user' and display_name in ('Ohm', 'ohm')
 order by user_id, id desc
on conflict (user_id) do nothing;
