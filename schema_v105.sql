-- v105: เติม / เปลี่ยนใหม่ on a bill's oil / fluid lines (owner, 29 Nov 2026: "how can we know if its a เติม or completely new ... maybe a
-- tick? like เติม/เปลี่ยนใหม่ if its done with an oil change, automatically assume เปลี่ยนใหม่ but if its like a small fix like this its a เติม").
-- bill_line_items.fluid_action: the owner's choice for a line that is engine oil, gearbox oil, diff oil, brake / clutch fluid, power steering
-- oil or coolant -- 'topup' (เติม) or 'change' (เปลี่ยนใหม่); NULL = not chosen, the app guesses (app/service_plan.py bill_fluids). Only a
-- change resets the item in the maintenance plan. Set from the bill page (PATCH /api/events/{id}/lines/{line id}/fluid).
-- update_maintenance_event() (schema_v4.sql) deletes and re-inserts a bill's lines on every edit: it is made again here so the choice goes
-- with the line through an edit (the page sends it back). Same function otherwise; the search path of schema_v89.sql is kept.
-- Until this file is run the app reads every fluid line by the guess and the switch on the bill page says this file is needed.
-- bill_line_items keeps its row level security (schema.sql); it is backed up whole by app/backup.py (select *). Safe to run again.

alter table bill_line_items add column if not exists fluid_action text;
alter table bill_line_items drop constraint if exists bill_line_items_fluid_action_check;
alter table bill_line_items add constraint bill_line_items_fluid_action_check check (fluid_action is null or fluid_action in ('topup', 'change'));
alter table bill_line_items enable row level security;

create or replace function update_maintenance_event(p jsonb) returns uuid
language plpgsql
set search_path = public, pg_temp
as $$
declare
    v_id uuid := (p->>'event_id')::uuid;
    l    jsonb;
    n    integer := 0;
begin
    update maintenance_events
       set vehicle_id           = coalesce(nullif(p->>'vehicle_id', '')::uuid, vehicle_id),
           event_date           = (p->>'event_date')::date,
           mileage              = nullif(p->>'mileage', '')::integer,
           next_service_mileage = nullif(p->>'next_service_mileage', '')::integer,
           total_cost           = nullif(p->>'total_cost', '')::numeric,
           vendor               = nullif(p->>'vendor', ''),
           performed_by         = nullif(p->>'performed_by', ''),
           branch               = nullif(p->>'branch', ''),
           notes                = nullif(p->>'notes', ''),
           summary              = nullif(p->>'summary', '')
     where id = v_id and status = 'confirmed';
    if not found then
        raise exception 'event % not found or not confirmed', v_id using errcode = 'P0002';
    end if;

    delete from bill_line_items where event_id = v_id;

    for l in select * from jsonb_array_elements(coalesce(p->'line_items', '[]'::jsonb)) loop
        n := n + 1;
        insert into bill_line_items (
            event_id, attachment_id, line_number, description, category,
            quantity, unit, unit_cost, line_total, low_confidence_fields, fluid_action
        ) values (
            v_id,
            (select a.id from event_attachments a
              where a.id = nullif(l->>'attachment_id', '')::uuid and a.event_id = v_id),
            n,
            l->>'description',
            nullif(l->>'category', ''),
            nullif(l->>'quantity', '')::numeric,
            nullif(l->>'unit', ''),
            nullif(l->>'unit_cost', '')::numeric,
            nullif(l->>'line_total', '')::numeric,
            coalesce(array(select jsonb_array_elements_text(coalesce(l->'low_confidence_fields', '[]'::jsonb))), '{}'),
            case when l->>'fluid_action' in ('topup', 'change') then l->>'fluid_action' end
        );
    end loop;

    return v_id;
end;
$$;

-- only the backend (service role) may call it, as before
revoke execute on function update_maintenance_event(jsonb) from public, anon, authenticated;
