-- schema_v149.sql -- km and fuel per truck per pay month (app/truck_km.py, owner 29 Dec 2026: "put the mileage on icebox").
-- Run AFTER schema_v148. Idempotent.
--
--   fuel_fills        one row per card-fuel fill as it really happened: which truck was filled (vehicle_id), whose route it was for
--                     (route_vehicle_id), who drove, litres, price, baht -- and the odometer the driver wrote on the bill, if any.
--                     NOT the books: the money is booked from the station's file (fuel:bangchak:...), never from here, so nothing is
--                     counted twice. read_from = 'bill' (a photo of the bill was read) or 'sheet' (no photo: the station's own list).
--                     odo_state: 'pending' until the owner confirms a figure read from a photo, then 'ok'; 'no' = misread, not used.
--                     ref = the fill's own key (month:station:half:line), so filling a month twice changes rows, never doubles them.
--                     The monthly fuel page (planned) lays this table beside the station's sheet.
--   truck_gps_months  a VIEW over cartrack_trips: a truck's GPS km per pay month (26th to 25th), with the first and last day driven,
--                     and gps_from = the first day the truck has any trip (a box fitted mid-month covers only the rest of it).
--                     security_invoker: read as the caller, so cartrack_trips' row-level security holds.
-- New table: row-level security on, no policies (only the server's service key reads it); listed in app/backup.py.
create table if not exists fuel_fills (
    id               bigint generated always as identity primary key,
    ref              text not null unique,
    month            text not null check (month ~ '^\d{4}-\d{2}$'),
    station          text not null,
    day              date not null,
    seq              integer not null default 0,
    vehicle_id       uuid references vehicles(id) on delete cascade,
    route_vehicle_id uuid references vehicles(id) on delete set null,
    driver_name      text,
    litres           numeric(10,3) check (litres > 0),
    price            numeric(8,2),
    baht             numeric(12,2) not null,
    read_from        text not null default 'sheet' check (read_from in ('bill','sheet')),
    odometer_km      integer check (odometer_km > 0),
    odo_state        text check (odo_state in ('pending','ok','no')),
    note             text,
    created_at       timestamptz not null default now(),
    check ((odometer_km is null) = (odo_state is null))
);
create index if not exists idx_fuel_fills_vehicle on fuel_fills (vehicle_id, month);
create index if not exists idx_fuel_fills_month   on fuel_fills (month, station);
alter table fuel_fills enable row level security;
revoke all on fuel_fills from anon, authenticated;

create or replace view truck_gps_months with (security_invoker = true) as
select t.vehicle_id,
       to_char(t.day + case when extract(day from t.day) >= 26 then 6 else 0 end, 'YYYY-MM') as month,
       round(sum(t.km), 1)::float8        as km,
       count(distinct t.day)::int         as days,
       min(t.day)                         as first_day,
       max(t.day)                         as last_day,
       min(min(t.day)) over (partition by t.vehicle_id) as gps_from
from cartrack_trips t
where t.vehicle_id is not null
group by 1, 2;
revoke all on truck_gps_months from anon, authenticated;
