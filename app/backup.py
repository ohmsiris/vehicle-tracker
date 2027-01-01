"""
A full, self-contained backup of the vehicle tracker's data -- the thing
Supabase's own backups do NOT cover for photos, and do not exist at all on the
Free plan.

What it writes (under backups/ -- gitignored, it is business data):

    backups/files/<event_id>/<attachment_id>.jpg   every bill photo / PDF (repair bills AND purchase bills), shared by all backups
    backups/<YYYY-MM-DD_HHMM>/data/<table>.json    every table, one JSON file each
    backups/<YYYY-MM-DD_HHMM>/MANIFEST.json        row counts, file counts, problems found

Files are named by random ids and never change, so each run only downloads
files it doesn't already have: the second backup takes seconds and adds almost
nothing to the disk. Tables are small, so every run saves a complete copy.

Each run is CHECKED: row counts are read back, and every downloaded file's size
is compared with the size recorded in the database. A backup that doesn't check
out is reported as such, not trusted.

Read-only against Supabase. Views are not backed up (they are derived from the
tables); neither is the `generated` column bill_line_items.was_low_confidence
(the database recomputes it).
"""
import json
import logging
from datetime import datetime
from pathlib import Path
from typing import Callable, Optional
from zoneinfo import ZoneInfo

logger = logging.getLogger("vehicle_tracker.backup")

# table -> stable ordering column (needed for safe paging): its primary key. EVERY table of the app is here, in the order
# schema_v2 .. v17 made them; a table added later must be added here too (tests/test_backup.py checks this against the schema files).
TABLES: dict[str, str] = {
    "categories": "name.asc",
    "vehicles": "id.asc",
    "maintenance_events": "id.asc",
    "event_attachments": "id.asc",
    "bill_line_items": "id.asc",
    "repair_requests": "id.asc",
    "repair_request_updates": "id.asc",
    "drivers": "id.asc",
    "machines": "id.asc",
    "machine_parts": "id.asc",
    "machine_events": "id.asc",
    "machine_readings": "id.asc",
    "machine_programs": "code.asc",
    "machine_mechanics": "id.asc",
    "vehicle_tyre_specs": "vehicle_id.asc",
    "tyres": "id.asc",
    "tyre_stock_moves": "id.asc",
    "tyre_log": "id.asc",                                  # tyres cancelled as entered by mistake (schema_v128, owner 18 Dec 2026)
    "acc_accounts": "code.asc",
    "acc_entries": "id.asc",
    "acc_lines": "id.asc",
    "acc_feed_marks": "feed.asc",
    "acc_docs": "batch.asc",
    "acc_files": "uploaded_at.asc",
    "acc_cheque_rules": "text_key.asc",                    # เช็คจาก HQ: the category the owner picked for a row the rules did not know (schema_v142, owner 25 Dec 2026)
    "hr_suggestions": "created_at.asc",
    "sales_lines": "id.asc",
    "driver_sales_monthly": "id.asc",
    "tyre_stock_sizes": "size.asc,fit.asc",
    "truck_part_links": "id.asc",                          # อะไหล่รถ: what a person decided about a part (schema_v132, owner 21 Dec 2026)
    "truck_part_settings": "key.asc",
    "service_groups": "code.asc",
    "vehicle_plans": "vehicle_id.asc",
    "service_records": "id.asc",
    "km_readings": "id.asc",
    "fuel_fills": "id.asc",                                # card-fuel fills as they happened + the odometer on the bill (schema_v149, owner 29 Dec 2026)
    "cartrack_odometer": "day.asc",
    "cartrack_trips": "trip_id.asc",                       # เส้นทางรถ (GPS): trips, tracks and the days fetched (schema_v114, owner 7 Dec 2026)
    "cartrack_tracks": "vehicle_id.asc,day.asc",
    "cartrack_days": "day.asc",
    "universe_devices": "device_id.asc",                   # GPS Universe: the boxes and the points the app collects itself (schema_v133, owner 22 Dec 2026)
    "universe_points": "id.asc",
    "service_intervals": "vehicle_class.asc,item_key.asc",
    "service_snoozes": "vehicle_id.asc,item_key.asc",
    "mgr_types": "key.asc",
    "mgr_places": "id.asc",
    "mgr_recurring": "id.asc",
    "mgr_tickets": "id.asc",
    "mgr_settings": "key.asc",
    "mgr_notifications": "key.asc",
    "shops": "id.asc",
    "shop_aliases": "id.asc",
    "shop_contacts": "id.asc",
    "purchase_bills": "id.asc",
    "purchase_lines": "id.asc",
    "purchase_attachments": "id.asc",
    "stock_items": "id.asc",
    "stock_item_aliases": "id.asc",
    "stock_sheets": "id.asc",              # schema_v109: a keyed weekly paper form (before its moves)
    "stock_moves": "id.asc",
    "employees": "id.asc",
    "employee_role_changes": "id.asc",
    "inbox_files": "uploaded_at.asc",
    "inbox_point_clears": "id.asc",       # schema_v146: the points to check the owner has cleared, who and when
    "employee_loans": "id.asc",
    "employee_loan_entries": "id.asc",
    "employee_loan_removals": "id.asc",    # schema_v145: the lasting line of every loan taken off the books
    "employee_documents": "id.asc",
    "employee_rates": "id.asc",
    "attendance_punches": "id.asc",
    "attendance_reviews": "id.asc",
    "attendance_uploads": "id.asc",
    "hr_settings": "key.asc",
    "elec_amr_readings": "id.asc",
    "elec_amr_daily": "ca_no.asc,day.asc",
    "fin_trip_tables": "id.asc",
    "fin_trip_days": "id.asc",
    "sale_routes": "id.asc",
    "sale_route_customers": "id.asc",
    "sale_drivers": "id.asc",
    "sale_driver_devices": "created_at.asc",
    "sale_days": "id.asc",
    "sale_lines": "id.asc",
    "app_users": "id.asc",
    "app_sessions": "id.asc",
    "customer_register": "cust_no.asc",
    "customer_photos": "id.asc",
    "bins": "id.asc",
    "bin_moves": "id.asc",
    "sale_orders": "id.asc",
    "cash_fuel_pages": "id.asc",
    "cash_fuel_lines": "id.asc",
    "company_docs": "id.asc",
    "company_doc_files": "id.asc",
    "shop_payments": "id.asc",
    "shop_payment_bills": "id.asc",
    "shop_pay_settings": "shop.asc",
    "employee_pay_months": "id.asc",
    "employee_pay_rules": "employee_id.asc",
    "employee_private": "employee_id.asc",
    "route_driver_days": "id.asc",
    "route_driver_settings": "employee_id.asc",
    "route_day_checks": "day.asc,employee_id.asc",         # ยอดขายรายวัน: days checked against the paper (schema_v152)
    "tax_invoice_customers": "code.asc",
    "tax_invoice_prices": "id.asc",
    "tax_invoices": "id.asc",
    "tax_invoice_deliveries": "id.asc",
    "tax_invoice_log": "id.asc",                           # who changed / deleted / cancelled what, with the old values (schema_v157)
    "sunfood_prices": "id.asc",                            # บิลซันฟู้ด (schema_v119, owner 15 Dec 2026)
    "sunfood_bills": "id.asc",
    "sunfood_notes": "id.asc",
    "sunfood_log": "id.asc",
    "elec_bills": "id.asc",
    "foh_devices": "token_hash.asc",
    "foh_entries": "id.asc",
    "foh_photos": "id.asc",
    "foh_points": "key.asc",
    "foh_staff": "id.asc",
    "pay_closings": "month.asc",                          # the pay forms exported (schema_v99, owner 29 Nov 2026)
    "pay_closing_lines": "month.asc,employee_id.asc",
    "pay_closing_archive": "id.asc",                       # a form's exported figures as they were, kept when it is exported again
    "pay_bank_setup": "id.asc",                            # the fixed parts of the bank's transfer file (schema_v151, owner 29 Dec 2026)
    "pay_bank_files": "id.asc",                            # each transfer file made: month, date, people, total
    "pay_bank_sent": "employee_id.asc",                    # each person's account (a fingerprint) and name in the last file (schema_v153)
    "line_messages": "id.asc",                             # the LINE group chat, stored silently (schema_v107, owner 1 Dec 2026)
    "line_settings": "key.asc",                            # the LINE photos' 7-day clean-up: off switch, last run (schema_v127, owner 18 Dec 2026)
    "elec_settings": "key.asc",                            # the morning AMR robot: off switch, last run, gaps (schema_v131, owner 21 Dec 2026)
    "line_people": "user_id.asc",                          # who is who in the LINE group: poster -> employee (schema_v110, owner 3 Dec 2026)
    "pay_forms": "form.asc",                               # the form keys an export is recorded under (schema_v103: แก่งคอย's kk)
    "advance_sheets": "id.asc",                            # เบิกกลางเดือน: one sheet a pay month and form (schema_v112, owner 7 Dec 2026)
    "advance_rows": "id.asc",
    "timeslip_sheets": "id.asc",                           # ใบลงเวลา: one sheet a pay month and form (schema_v113, owner 7 Dec 2026)
    "timeslip_slips": "id.asc",
    "foh_clean_tasks": "no.asc",                           # ทำความสะอาดหน้าโรง from the LINE captions (schema_v117, owner 14 Dec 2026)
    "foh_clean_task_rules": "id.asc",                      # (schema_v117, owner 14 Dec 2026)
    "foh_clean": "id.asc",                                 # (schema_v117, owner 14 Dec 2026)
    "foh_clean_photos": "id.asc",                          # (schema_v117, owner 14 Dec 2026)
    "foh_clean_misses": "id.asc",                          # (schema_v117, owner 14 Dec 2026)
    "foh_clean_settings": "key.asc",                       # (schema_v117, owner 14 Dec 2026)
    "gps_cp_settings": "key.asc",                          # รอบเข้า CP: ตารางคิว and the trips expected (schema_v122, owner 17 Dec 2026)
    "gps_speed_settings": "key.asc",                       # ความเร็ว · ติดเครื่อง: the speed lines and idling levels (schema_v141, owner 24 Dec 2026)
    "oa_settings": "key.asc",                              # แชทลูกค้า: the วารีเทพ LINE OA (schema_v123, owner 17 Dec 2026)
    "oa_customers": "user_id.asc",
    "oa_messages": "id.asc",
    "oa_kb": "id.asc",
    "oa_asks": "id.asc",
    "oa_log": "id.asc",
    "shop_checkin_drivers": "user_id.asc",                 # ตำแหน่งร้าน: drivers' LINE accounts -> route (schema_v124, owner 18 Dec 2026)
    "shop_checkins": "id.asc",                             # ตำแหน่งร้าน: the drivers' shop check-ins, placed on the GPS (schema_v124)
    "chain_stores": "id.asc",                              # ร้านสาขา: 7-11 / Big C / Lotus's / CJ branches + the 7-11 เปิดใหม่ pool (schema_v140, owner 24 Dec 2026)
    "chain_store_events": "id.asc",
    "chain_mail_files": "id.asc",
    "chain_store_notices": "id.asc",
    "chain_mail_keys": "id.asc",
}
# the tables whose rows point at a file in Storage (storage_path, byte_size): bill photos and purchase-bill photos
FILE_TABLES = ("event_attachments", "purchase_attachments")
BANGKOK = ZoneInfo("Asia/Bangkok")


def _json_bytes(rows: list[dict]) -> bytes:
    return json.dumps(rows, ensure_ascii=False, indent=1, default=str).encode("utf-8")


def run_backup(
    select_all: Callable[[str, dict], list[dict]],
    download: Callable[[str], bytes],
    root: Path,
    *,
    now: Optional[datetime] = None,
    buckets: tuple = (),
    list_bucket: Optional[Callable[[str], list[dict]]] = None,
    download_from: Optional[Callable[[str, str], bytes]] = None,
) -> dict:
    """
    select_all(table, params) -> every row; download(storage_path) -> file bytes.
    Returns the manifest (also written to disk). manifest["ok"] is False if
    anything didn't check out.
    """
    now = now or datetime.now(BANGKOK)
    run_dir = root / now.strftime("%Y-%m-%d_%H%M")
    data_dir = run_dir / "data"
    files_dir = root / "files"
    data_dir.mkdir(parents=True, exist_ok=True)
    files_dir.mkdir(parents=True, exist_ok=True)

    problems: list[str] = []
    counts: dict[str, int] = {}
    tables: dict[str, list[dict]] = {}
    missing_tables: list[str] = []
    for table, order in TABLES.items():
        try:
            rows = select_all(table, {"select": "*", "order": order})
        except Exception as exc:
            if "HTTP 404" in str(exc):                 # the table is not in this database yet (a schema file not run): nothing to save, not a failure
                missing_tables.append(table)
                rows = []
            else:
                raise
        # was_low_confidence is a GENERATED column: it can't be written back, so it isn't saved
        if table == "bill_line_items":
            rows = [{k: v for k, v in r.items() if k != "was_low_confidence"} for r in rows]
        (data_dir / f"{table}.json").write_bytes(_json_bytes(rows))
        counts[table] = len(rows)
        tables[table] = rows

    downloaded = already = 0
    total_bytes = 0
    attachments = [att for table in FILE_TABLES for att in tables[table]]
    for att in attachments:
        rel = att["storage_path"]
        # the path comes from our own database, but never let it write outside the backup folder
        target = (files_dir / rel).resolve()
        if files_dir.resolve() not in target.parents:
            problems.append(f"unsafe storage path skipped: {rel!r}")
            continue
        if target.exists() and target.stat().st_size == att.get("byte_size"):
            already += 1
            total_bytes += target.stat().st_size
            continue
        try:
            blob = download(rel)
        except Exception as exc:
            problems.append(f"could not download {rel}: {exc}")
            continue
        if att.get("byte_size") is not None and len(blob) != att["byte_size"]:
            problems.append(f"size mismatch for {rel}: database says {att['byte_size']} bytes, downloaded {len(blob)}")
            continue
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(blob)
        downloaded += 1
        total_bytes += len(blob)

    # every file in Storage, whichever table points at it (owner, 19 Nov 2026: ID cards, cash-fuel pages, employee papers, the accounts'
    # source files were in no backup). buckets = ((bucket, folder under backups/), ...); a file already there with the same size is kept.
    storage: dict = {}
    for bucket, folder in buckets:
        dest = root / folder
        dest.mkdir(parents=True, exist_ok=True)
        got = had = size = 0
        try:
            objects = list_bucket(bucket)
        except Exception as exc:
            problems.append(f"could not list the files of {bucket}: {exc}")
            continue
        for obj in objects:
            target = (dest / obj["path"]).resolve()
            if dest.resolve() not in target.parents:
                problems.append(f"unsafe storage path skipped: {bucket}/{obj['path']!r}")
                continue
            if target.exists() and (obj.get("size") is None or target.stat().st_size == obj["size"]):
                had += 1
                size += target.stat().st_size
                continue
            try:
                blob = download_from(obj["path"], bucket)
            except Exception as exc:
                problems.append(f"could not download {bucket}/{obj['path']}: {exc}")
                continue
            if obj.get("size") is not None and len(blob) != obj["size"]:
                problems.append(f"size mismatch for {bucket}/{obj['path']}: storage says {obj['size']} bytes, downloaded {len(blob)}")
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(blob)
            got += 1
            size += len(blob)
        storage[bucket] = {"expected": len(objects), "downloaded_now": got, "already_had": had, "bytes": size, "folder": folder}

    # read the tables back from disk: what is on disk is what counts
    for table, n in counts.items():
        on_disk = len(json.loads((data_dir / f"{table}.json").read_text(encoding="utf-8")))
        if on_disk != n:
            problems.append(f"{table}: wrote {n} rows but read back {on_disk}")

    manifest = {
        "taken_at": now.isoformat(),
        "ok": not problems,
        "rows": counts,
        "files": {"expected": len(attachments), "downloaded_now": downloaded, "already_had": already, "bytes": total_bytes},
        "storage": storage,
        "tables_not_in_this_database": missing_tables,
        "problems": problems,
    }
    (run_dir / "MANIFEST.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=1), encoding="utf-8")
    return manifest
