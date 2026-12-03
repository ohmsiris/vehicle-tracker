-- ---------------------------------------------------------------------------
-- schema_v109.sql -- the stock section redesign (owner, 3 Dec 2026; spec Ticketing/stock-redesign-spec.md). Run AFTER schema_v16.
-- Idempotent.
--
--   purchase_lines.not_stock   a stock bill's line that is NOT a shelf part (a pipe fitting, a valve, a tool, cable ties ...): the owner
--                              said so on บิลซื้อของ (รอจับคู่ › ไม่ใช่ของในสต็อก), so it no longer waits to be matched. Undo on the bill.
--   stock_items.price_only     "เทียบราคาเท่านั้น (ไม่เก็บสต็อก)": the item keeps its prices (a bill line links to it) but is never put
--                              on the shelf by a bill, has no on-hand, is not on the weekly paper form and never on ต้องสั่ง.
--                              Replaces the earlier stand-in: active = false + the remark "ไม่เก็บสต็อก — ใช้เทียบราคาเท่านั้น".
--   stock_sheets               one keyed weekly paper form (ใบเบิกอะไหล่ประจำสัปดาห์): its week and the mechanic. Its moves (the ticks
--                              = 'out', the เหลือ boxes = 'count', all dated week_to) point to it with stock_moves.sheet_id, so keying the
--                              same week again replaces the old sheet's moves in one go (on delete cascade).
--   purchase_bills.receive_stock  the bill was saved with "รับของเข้าสต็อกด้วย" ticked (null = a bill from before the column: decided below
--                              from what it put on the shelf). A line matched later in รอจับคู่ goes on the shelf only when this is not false.
-- New table: row-level security on, no policies (only the server's service key reads it); listed in app/backup.py.
-- ---------------------------------------------------------------------------
alter table purchase_lines add column if not exists not_stock boolean not null default false;
alter table stock_items add column if not exists price_only boolean not null default false;

create table if not exists stock_sheets (
    id          uuid primary key default gen_random_uuid(),
    week_from   date not null,
    week_to     date not null,
    mechanic    text,
    notes       text,
    created_at  timestamptz not null default now(),
    constraint stock_sheets_week_check check (week_from <= week_to)
);
create index if not exists stock_sheets_week_idx on stock_sheets (week_to);

alter table stock_moves add column if not exists sheet_id uuid references stock_sheets (id) on delete cascade;
create index if not exists stock_moves_sheet_idx on stock_moves (sheet_id);

alter table purchase_bills add column if not exists receive_stock boolean;
-- bills saved before: received if any line put something on the shelf; not received if a line was matched to a stocked item with a
-- quantity and still nothing went on the shelf (saved unticked); otherwise (every line unmatched) left null = received when matched.
update purchase_bills b set receive_stock = true
 where b.receive_stock is null
   and exists (select 1 from purchase_lines l join stock_moves m on m.purchase_line_id = l.id where l.bill_id = b.id);
update purchase_bills b set receive_stock = false
 where b.receive_stock is null and coalesce(b.purpose, 'stock') = 'stock'
   and exists (select 1 from purchase_lines l join stock_items i on i.id = l.item_id where l.bill_id = b.id and l.quantity > 0 and i.active);
update purchase_bills b set receive_stock = false where b.receive_stock is null and coalesce(b.purpose, 'stock') <> 'stock';

-- the price-only items made before the flag existed: active again, on the real flag (their remark is tidied by the app's data step)
update stock_items set price_only = true, active = true
 where price_only = false and remark like '%ไม่เก็บสต็อก — ใช้เทียบราคาเท่านั้น%';

alter table stock_sheets enable row level security;
revoke all on stock_sheets from anon, authenticated;
