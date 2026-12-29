-- schema_v152.sql -- ยอดขายรายวัน: "ถูกแล้ว" on a day the program thinks was mistyped (owner 29 Dec 2026: "the program should warn my bk isnt
-- the neatest"). Run AFTER schema_v151. Idempotent.
--
--   route_day_checks   one row per driver and day somebody looked at against the paper and said is right: the figures as they stood then
--                      (money, qty), who and when. The warning stays quiet only while the day still holds those figures; a later change
--                      warns again. A table of its own: ยอดขายรายวัน replaces its rows on every save, and pay never reads this.
-- ---------------------------------------------------------------------------
create table if not exists route_day_checks (
    employee_id  uuid not null references employees(id) on delete cascade,
    day          date not null,
    money        numeric(12,2),
    qty          jsonb not null default '{}'::jsonb,
    checked_by   text not null default '',
    checked_at   timestamptz not null default now(),
    primary key (employee_id, day)
);
alter table route_day_checks enable row level security;
revoke all on route_day_checks from anon, authenticated;
