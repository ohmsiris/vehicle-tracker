-- v118: ใบอนุญาต · เอกสาร by address (owner, 15 Dec 2026). A ไม่ต้องมี mark: a company_docs row that only says this address does not
-- need this kind of document, so its empty cell stops counting as ยังไม่มี. place now holds the address key (72/9 / 72 / 150), the old
-- names moved over here (app/licences.py also reads the old names).
alter table company_docs add column if not exists not_needed boolean not null default false;

update company_docs set place = case place when 'สำนักงานใหญ่' then '72/9' when 'สาขา 1' then '72' when 'สาขา 2' then '150' end
 where place in ('สำนักงานใหญ่', 'สาขา 1', 'สาขา 2');
