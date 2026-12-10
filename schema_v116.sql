-- schema_v116.sql -- ส่วนลด: a bill category of its own for discount / coupon lines (owner, 10 Dec 2026: "an auto detected discount
-- section ... so it prevents the actual readings from being negative just in case AI model messes up"). A ส่วนลด line is the ONLY
-- line whose amount is negative (app/events.py _line_money; app/batch.py discount_line turns a line worded as a discount into one and
-- makes its amount negative, and any other negative read positive + marked to check). Run AFTER schema_v115. Idempotent.
-- ---------------------------------------------------------------------------
insert into categories (name, name_en, sort_order) values ('ส่วนลด', 'Discount', 17)
on conflict (name) do nothing;
