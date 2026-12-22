-- schema_v135.sql -- ใบลดหนี้ ศูนย์จำหน่าย from the weighed kg (owner 22 Dec 2026). Run AFTER schema_v134. Idempotent.
-- CPF ศูนย์จำหน่าย is billed ก้อน x 65 kg; CP weighs each load and the bookkeeper writes the weighed kg in her book. A bill that weighed
-- less than it was billed for goes on the month's ใบลดหนี้ (น้ำหนักไม่ถึง): short kg x the bill's price. No other customer gets one.
--   tax_invoices.weighed_kg      น้ำหนักจริง: CP's weigh-in of this bill (more or less than kg). Locked while the bill is on a ใบลดหนี้.
--   tax_invoices.delivery_note   เลขที่บิลส่งของ (441/22026), printed on the ใบลดหนี้ beside the bill.
--   tax_invoices.cn_id           the ใบลดหนี้ (a tax_invoices row, kind credit_note) this bill is on. A bill is on one at most, so a short
--                                weight is credited once. The ใบลดหนี้ itself stays ONE row (its amount = the sum of its bills' short kg x
--                                price), which is what the month's summary and the P&L subtract -- as before.
--   tax_invoice_customers.cn_by_weight   the customers whose ใบลดหนี้ is made this way (ศูนย์จำหน่าย).
alter table tax_invoices add column if not exists weighed_kg numeric(14, 2);
alter table tax_invoices add column if not exists delivery_note text;
alter table tax_invoices add column if not exists cn_id bigint references tax_invoices(id) on delete set null;
create index if not exists tax_invoices_cn on tax_invoices (cn_id) where cn_id is not null;
alter table tax_invoice_customers add column if not exists cn_by_weight boolean not null default false;
update tax_invoice_customers set cn_by_weight = true where code = '07';
