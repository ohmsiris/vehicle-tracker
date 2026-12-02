-- ---------------------------------------------------------------------------
-- schema_v108.sql -- หนังสือออก and ประกาศ in employee_documents (app/documents.py, owner 2 Dec 2026). Run AFTER schema_v24. Idempotent.
--
--   doc_type      now also 'letter' (หนังสือออก: to a customer / government office / supplier, numbered ที่ สบ. 001/2569) and
--                 'announcement' (ประกาศ: numbered ประกาศที่ 1/2569). Neither is about one employee: employee_id is null for them,
--                 and must be set for a warning / memo exactly as before.
--   branch        for a letter / announcement: the letterhead chosen on the paper (สระบุรี / แก่งคอย); a warning / memo keeps the employee's.
--   recipient     a letter's เรียน (also inside content.to), so the list can show and search who it went to.
--   numbering     three kinds of run, each restarting every Buddhist year (doc_year), made race-safe by unique indexes:
--                   warning + memo   per branch: SB001/2569, KK001/2569 (unchanged)   -> (branch, doc_year, doc_seq)
--                   letter           one company-wide run: สบ. 001/2569               -> (doc_type, doc_year, doc_seq)
--                   announcement     one company-wide run: 1/2569                      -> (doc_type, doc_year, doc_seq)
--                 Two papers issued at the same moment cannot take the same number: the second write fails and the app retries
--                 with the next one (documents.issue_document).
-- The table keeps row-level security on with no policies (only the server's service key reads it) and is already in app/backup.py.
-- ---------------------------------------------------------------------------
alter table employee_documents alter column employee_id drop not null;
alter table employee_documents add column if not exists recipient text;

-- the kinds of paper: drop the old doc_type check (its name was given by Postgres) and put the wider one back under a fixed name
do $$
declare c record;
begin
    for c in select conname from pg_constraint
             where conrelid = 'employee_documents'::regclass and contype = 'c'
               and pg_get_constraintdef(oid) like '%doc_type%' and conname <> 'employee_documents_employee_kind_check'
    loop
        execute format('alter table employee_documents drop constraint %I', c.conname);
    end loop;
end $$;
alter table employee_documents add constraint employee_documents_doc_type_check
    check (doc_type in ('warning', 'memo', 'letter', 'announcement'));

-- a warning / memo is always about one employee; a letter / announcement never is
alter table employee_documents drop constraint if exists employee_documents_employee_kind_check;
alter table employee_documents add constraint employee_documents_employee_kind_check
    check ((doc_type in ('warning', 'memo')) = (employee_id is not null));

-- the numbering runs (the new indexes first, then the old one that counted every kind per branch goes)
create unique index if not exists uq_employee_documents_branch_number on employee_documents (branch, doc_year, doc_seq)
    where doc_seq is not null and doc_type in ('warning', 'memo');
create unique index if not exists uq_employee_documents_company_number on employee_documents (doc_type, doc_year, doc_seq)
    where doc_seq is not null and doc_type in ('letter', 'announcement');
drop index if exists uq_employee_documents_number;

alter table employee_documents enable row level security;
revoke all on employee_documents from anon, authenticated;
