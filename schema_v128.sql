-- schema_v128.sql -- the truck page's tyre log (owner 18 Dec 2026: a tyre entered by mistake in งานยาง had no way to be taken back).
-- Run AFTER schema_v127. Idempotent.
--   tyre_log   one row per tyre entry cancelled ("ลบ (บันทึกผิด)") on the truck page: what the row was (all its fields), what was put back
--              (a spare returned to ยางสำรอง, the wheel's earlier tyre back on), and when. The tyres row itself is deleted, so the wheel and
--              the store read as if the mistake was never made, and this is the record that it was.
create table if not exists tyre_log (
    id          uuid primary key default gen_random_uuid(),
    vehicle_id  uuid references vehicles(id) on delete cascade,
    action      text not null check (action in ('cancel')),
    tyre        jsonb not null,
    restored    jsonb,
    created_at  timestamptz not null default now()
);
create index if not exists tyre_log_vehicle on tyre_log (vehicle_id, created_at desc);
alter table tyre_log enable row level security;
