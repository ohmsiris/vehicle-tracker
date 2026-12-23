-- ---------------------------------------------------------------------------
-- schema_v138.sql -- ส่งแก่งคอย: where an 'out' of the store room went (owner, 23 Dec 2026: "most of these items are for kaengkhoi
-- but we dont keep stock there yet" -- วิศวภัณฑ์ A001/408; he chose: receive everything at สระบุรี, then send out).
-- Run AFTER schema_v109. Idempotent.
--
--   stock_moves.to_branch   null = used here (a machine, the weekly paper form). 'แก่งคอย' = an 'out' that left the สระบุรี store room
--                           for the other branch (app/stock.py SEND_BRANCHES): the item's history and the bill's window say
--                           "ส่งแก่งคอย", told apart from what สระบุรี's own machines used. The bill's cost stays where it was booked.
-- No new table.
-- ---------------------------------------------------------------------------
alter table stock_moves add column if not exists to_branch text;
alter table stock_moves drop constraint if exists stock_moves_to_branch_check;
alter table stock_moves add constraint stock_moves_to_branch_check check (to_branch is null or (kind = 'out' and to_branch in ('สระบุรี', 'แก่งคอย')));
create index if not exists stock_moves_to_branch_idx on stock_moves (to_branch) where to_branch is not null;
