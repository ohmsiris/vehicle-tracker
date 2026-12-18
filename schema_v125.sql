-- schema_v125.sql -- ตำแหน่งร้าน: ไม่ใช่คนขับ (owner 18 Dec 2026: his own LINE accounts were listed as drivers to link). Run AFTER
-- schema_v124. Idempotent.
--   shop_checkin_drivers.not_driver  true = this LINE account is not a route driver (hidden from the link box, its messages never read
--                                    as check-ins); route_id is then empty.
alter table shop_checkin_drivers alter column route_id drop not null;
alter table shop_checkin_drivers add column if not exists not_driver boolean not null default false;
