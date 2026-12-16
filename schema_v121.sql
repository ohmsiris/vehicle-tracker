-- v121: a bill's bigger unit (owner, 16 Dec 2026). The shop bills ลวดเชื่อม by the ลัง, the shelf counts แพ็ก: an item keeps
-- {"ลัง": 20} so 1 ลัง on a bill puts 20 แพ็ก on the shelf and its price is compared per แพ็ก. A unit the item does not know yet is
-- asked when the line is linked, never guessed (app/purchasing.unit_factor).
alter table stock_items add column if not exists unit_sizes jsonb not null default '{}'::jsonb;
