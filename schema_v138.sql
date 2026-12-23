-- ---------------------------------------------------------------------------
-- schema_v138.sql -- a bill line's own branch (owner, 23 Dec 2026: "most of these items are for kaengkhoi but we dont keep stock
-- there yet" -- วิศวภัณฑ์ A001/408, a สระบุรี bill of 22 lines, most of them bought for แก่งคอย). Run AFTER schema_v130. Idempotent.
--
--   purchase_lines.branch   where this line's things went when it is NOT the bill's own branch (null = the bill's). A line bought for
--                           a branch with no store room (แก่งคอย today, app/purchasing.py STOCK_BRANCHES) keeps its item for the
--                           prices but never goes on the shelf, and the bill's cost is shared between the branches by its lines'
--                           amounts (app/accounting.py purchase_entry). The VAT and the debt to the shop stay at the bill's branch.
-- No new table.
-- ---------------------------------------------------------------------------
alter table purchase_lines add column if not exists branch text;
alter table purchase_lines drop constraint if exists purchase_lines_branch_check;
alter table purchase_lines add constraint purchase_lines_branch_check check (branch is null or branch in ('สระบุรี', 'แก่งคอย'));
create index if not exists purchase_lines_branch_idx on purchase_lines (branch) where branch is not null;
