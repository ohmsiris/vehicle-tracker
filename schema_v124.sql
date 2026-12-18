-- schema_v124.sql -- ตำแหน่งร้าน on เส้นทางรถ (app/shop_pins.py, owner 17-18 Dec 2026): route drivers send NongTick (the LINE channel
-- of app/line_log.py, which never sends) the sheet number or name of each shop as they reach it; the time of the message is matched to
-- the truck's GPS, and once a shop has been sent from the same spot on several days the owner confirms its pin. Run AFTER schema_v123.
-- Idempotent.
--
--   shop_checkin_drivers  a driver's LINE account (their 1:1 chat with NongTick) -> the route (sale_routes) whose sheet numbers they
--                         send. Set by the owner on the page.
--   shop_checkins         one row per shop named in a driver's message (a message "28-37" is ten rows, part 0..9); a message that names
--                         no shop of the route is one row with customer_id null, for the owner to pick the shop or set aside. Copied
--                         out of line_messages (a short backup) so the check-ins stay. place: pending (GPS not read yet) / stood (the
--                         truck stood there at that time) / before (it had just left: where it last stood, within 5 min) / none (it was
--                         driving, no stop just before) / nogps (no positions that day). ignored = set aside by the owner or unsent by
--                         the driver.
--   sale_route_customers  pin_lat / pin_lng: the shop's place, only ever written by the owner (ยืนยัน / ย้ายหมุด on the page).
-- New tables: row-level security on, no policies (only the server's service key reads them); listed in app/backup.py.
create table if not exists shop_checkin_drivers (
    user_id      text primary key,
    route_id     bigint not null references sale_routes (id) on delete cascade,
    display_name text,
    created_by   text,
    created_at   timestamptz not null default now()
);
alter table shop_checkin_drivers enable row level security;

create table if not exists shop_checkins (
    id           bigserial primary key,
    line_id      bigint not null,                  -- line_messages.id (no foreign key: the LINE log is a short backup)
    message_id   text,                             -- LINE's own id of the message (an unsend names it)
    part         int not null default 0,           -- which shop of the message
    user_id      text not null,
    route_id     bigint not null references sale_routes (id) on delete cascade,
    vehicle_id   uuid,
    day          date not null,                    -- Thai day of the message
    sent_at      timestamptz not null,
    text         text not null,
    customer_id  bigint references sale_route_customers (id) on delete set null,
    how          text not null default 'none' check (how in ('number', 'name', 'manual', 'none')),
    place        text not null default 'pending' check (place in ('pending', 'stood', 'before', 'none', 'nogps')),
    lat          double precision,
    lng          double precision,
    still_start  timestamptz,
    still_end    timestamptz,
    ignored      boolean not null default false,
    note         text,
    placed_at    timestamptz,
    edited_by    text,
    edited_at    timestamptz,
    created_at   timestamptz not null default now(),
    unique (line_id, part)
);
create index if not exists shop_checkins_route_day on shop_checkins (route_id, day);
create index if not exists shop_checkins_customer on shop_checkins (customer_id);
alter table shop_checkins enable row level security;

alter table sale_route_customers add column if not exists pin_lat double precision;
alter table sale_route_customers add column if not exists pin_lng double precision;
alter table sale_route_customers add column if not exists pin_at timestamptz;
alter table sale_route_customers add column if not exists pin_by text;
