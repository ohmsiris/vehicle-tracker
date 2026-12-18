-- schema_v126.sql -- ยางสำรอง by size AND truck model, and rims waiting for a new tyre (owner 18 Dec 2026). Run AFTER schema_v125. Idempotent.
--   The store counted by size only, so a spare on a Revo rim (5 holes) or #21's floating-axle rim was lumped in with the D-Max ones and
--   could be offered to a truck it does not fit. Now every line is size + fit (the truck model the wheel goes on: D-Max / Revo / NLR /
--   D-Max #21 เพลาลอย), and a wheel can be in one of two states:
--     ready  พร้อมใช้: a tyre on a rim, can go on a truck
--     redo   รอใส่ยางใหม่: a rim whose tyre is finished, waiting for the shop to put a new tyre on (โชคพัฒนา "เอาล้อมา")
--   tyre_stock_moves.fit / .state      the line and state each move belongs to; '' = not known (moves before v126)
--   tyre_stock_moves.purchase_line_id  the tyre-bill line that brought it in (deleted with the line: a bill edited or deleted goes back
--                                      to "บิลยางรอเข้าสต็อก" instead of counting twice)
--   kind 'redo'  = a wheel goes to รอใส่ยางใหม่ (from ready, or a rim that was never counted); 'refit' = the new tyre is on, back to ready
--   tyre_stock_sizes is keyed (size, fit); vehicle_tyre_specs.front_fit / rear_fit = a truck whose wheels differ from its model's
--   (#21's rear); empty = the model's own line.
--   purchase_lines.tyre_skipped        a tyre-bill line that is not a wheel (labour, valves): out of the waiting list
alter table tyre_stock_moves add column if not exists fit text not null default '';
alter table tyre_stock_moves add column if not exists state text not null default 'ready';
alter table tyre_stock_moves drop constraint if exists tyre_stock_moves_state_check;
alter table tyre_stock_moves add constraint tyre_stock_moves_state_check check (state in ('ready', 'redo'));
alter table tyre_stock_moves add column if not exists purchase_line_id uuid references purchase_lines(id) on delete cascade;
create index if not exists tyre_stock_moves_line on tyre_stock_moves (purchase_line_id);
alter table tyre_stock_moves drop constraint if exists tyre_stock_moves_kind_check;
alter table tyre_stock_moves add constraint tyre_stock_moves_kind_check
  check (kind in ('from_truck', 'purchase', 'to_truck', 'scrap', 'count', 'redo', 'refit'));

alter table tyre_stock_sizes add column if not exists fit text not null default '';
alter table tyre_stock_sizes drop constraint if exists tyre_stock_sizes_pkey;
alter table tyre_stock_sizes add constraint tyre_stock_sizes_pkey primary key (size, fit);

alter table vehicle_tyre_specs add column if not exists front_fit text;
alter table vehicle_tyre_specs add column if not exists rear_fit text;

alter table tyres drop constraint if exists tyres_removed_to_check;
alter table tyres add constraint tyres_removed_to_check check (removed_to in ('spare', 'scrap', 'redo'));

alter table purchase_lines add column if not exists tyre_skipped boolean not null default false;

-- the first count (18 Dec 2026) was by size only: 225/75R15 were the NLR's, the rest D-Max (the owner's list)
update tyre_stock_moves set fit = case when size = '225/75R15' then 'NLR' else 'D-Max' end where fit = '';
update tyre_stock_sizes set fit = case when size = '225/75R15' then 'NLR' else 'D-Max' end where fit = '';
-- #21 (1ฒฒ 1987) has a floating rear axle: its rear wheels are its own line (owner 18 Dec 2026)
update vehicle_tyre_specs set rear_fit = 'D-Max #21 เพลาลอย'
 where rear_fit is null and vehicle_id in (select id from vehicles where replace(plate_number, ' ', '') = '1ฒฒ1987');
