-- v120: รอจับคู่ suggests (owner, 16 Dec 2026). Filling in ชนิด / ยี่ห้อ / รุ่น / สเปค for every new part was confusing, so each waiting
-- line of a stock bill gets a suggestion: the stock item it is, a new item already named in the standard way, or "ไม่ใช่ของในสต็อก".
-- The suggestion is only a suggestion: nothing changes until the owner presses ✓ (app/stock_suggest.py).
-- product_code: the bill's own code / part-number column (รหัสสินค้า), read beside the name; a shop often prints the real part number there.
alter table purchase_lines add column if not exists product_code text;
alter table purchase_lines add column if not exists suggestion jsonb;
