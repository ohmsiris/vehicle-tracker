-- schema_v132.sql -- อะไหล่รถ: which truck a car-parts shop's part went on (app/truck_parts.py, owner 21 Dec 2026). Run AFTER schema_v131. Idempotent.
--   A บิลซื้อของ of type "อะไหล่รถ (ไม่ระบุคัน)" names no truck. IceBox works out, every time the page is opened, which in-house job of
--   สมุดงานซ่อม each piece went on (kind of part, the truck's model, close days) -- none of that is stored. Only what a person decided is:
--   truck_part_links     one decision about one bill line (deleted with the line: a bill edited or deleted starts again)
--                          truck   `pieces` of the line went on vehicle_id (on the job event_id when one was picked, else on used_on)
--                          not     the automatic match of this line with the job event_id is wrong: never offered again
--                          shared  the line is ของใช้รวม (oil, grease): tied to no truck, never flagged
--                          spare   the owner knows it is kept as a spare: out of the waiting count
--   truck_part_settings  key 'auto' = false turns the automatic matching off (the one switch on the page)
-- New tables: row-level security on, no policies (only the server's service key reads them); listed in app/backup.py.
create table if not exists truck_part_links (
    id               uuid primary key default gen_random_uuid(),
    purchase_line_id uuid not null references purchase_lines (id) on delete cascade,
    kind             text not null check (kind in ('truck', 'not', 'shared', 'spare')),
    vehicle_id       uuid references vehicles (id) on delete cascade,
    event_id         uuid references maintenance_events (id) on delete cascade,
    pieces           int check (pieces is null or pieces between 1 and 50),
    used_on          date,
    created_by       text not null default '',
    created_at       timestamptz not null default now(),
    check (kind <> 'truck' or vehicle_id is not null),
    check (kind <> 'not' or event_id is not null)
);
create index if not exists truck_part_links_line on truck_part_links (purchase_line_id);
create index if not exists truck_part_links_event on truck_part_links (event_id);

create table if not exists truck_part_settings (
    key        text primary key,
    value      jsonb not null,
    updated_at timestamptz not null default now()
);

alter table truck_part_links enable row level security;
alter table truck_part_settings enable row level security;
