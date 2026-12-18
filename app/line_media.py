"""
The LINE group's photos and videos are kept 7 days (owner, 18 Dec 2026; schema_v127.sql).

Supabase's free plan holds 1 GB of files and the shift-leader group adds about 50 MB a day (app/line_log.py stores every photo / video
under line/<day>/ in the private bucket). Once a day, in the daytime (from RUN_HOUR, Bangkok), the files older than KEEP_DAYS are cleaned
up. Only the FILE goes: the line_messages row (text, time, who posted) is never touched, so the shift timetable, the pay forms and the
shop check-ins (which read only times and text) are unchanged.

What is still needed is never removed (decide(), unit-tested in tests/test_line_media.py):
  * keep   -- a photo / video of a cleaning record (ทำความสะอาดหน้าโรง) that is still รอตรวจ, and every photo / video of a working day
             that still has a รอตรวจ record (the owner's manual picker shows that day's photos). Kept as they are, however late he
             checks them; the next run after he has checked them deals with them.
  * small  -- a photo of a confirmed / rejected cleaning record: replaced by a smaller JPEG at the same path (every page still shows it).
  * gone   -- everything else: removed from Storage, line_messages.media_cleanup = 'gone' (pages say "ลบแล้ว", not "ยังไม่มา").
If the cleaning records cannot be read, nothing is removed that run.

The one off switch: line_settings.media_cleanup_on (missing = on), on the ตั้งค่า page. Nothing is ever sent anywhere; the last run's
counts are shown beside the switch. The loading-photo check (an artifact built on the owner's PC from these photos) has no flag here:
its photos older than KEEP_DAYS are not kept.
"""
import logging
import threading
from datetime import date, datetime, timedelta, timezone
from io import BytesIO
from typing import Iterable, Optional
from zoneinfo import ZoneInfo

from app import supabase

logger = logging.getLogger("icebox.line_media")

BANGKOK = ZoneInfo("Asia/Bangkok")
KEEP_DAYS = 7
RUN_HOUR = 10                 # once a day, from 10:00 Bangkok (never at night)
DAY_CUT_HOUR = 4              # the cleaning record's working day changes at 04:00 (app/foh_clean.py working_day)
SMALL_PX = 1280               # the smaller copy of a checked cleaning photo: long side, JPEG quality SMALL_Q
SMALL_Q = 70
BATCH = 100
NEEDS_V127 = "ต้องรัน schema_v127.sql ใน Supabase ก่อน"


def now_bkk() -> datetime:
    return datetime.now(BANGKOK).replace(tzinfo=None)


def to_bkk(value) -> Optional[datetime]:
    if not value:
        return None
    t = value if isinstance(value, datetime) else datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    return t.astimezone(BANGKOK).replace(tzinfo=None) if t.tzinfo else t


def working_day(t: datetime) -> date:
    return (t - timedelta(hours=DAY_CUT_HOUR)).date()


# ------------------------------------------------------------------ the decision (pure)
def decide(row: dict, statuses: Iterable[str], pending_days: set) -> str:
    """'keep' / 'small' / 'gone' for one old line_messages media row. statuses = the statuses of the cleaning records this file is
    attached to (detached ones left out); pending_days = the working days that still have a รอตรวจ record."""
    statuses = set(statuses)
    at = to_bkk(row.get("event_at"))
    if "pending" in statuses or at is None or working_day(at) in pending_days:
        return "keep"
    if statuses & {"confirmed", "rejected"} and row.get("message_type") == "image":
        return "small"
    return "gone"


def shrink(data: bytes) -> Optional[bytes]:
    """A smaller JPEG of a photo (turned the right way up), or None when it would not be smaller or is not a picture."""
    try:
        from PIL import Image, ImageOps
        im = ImageOps.exif_transpose(Image.open(BytesIO(data)))
        if im.mode not in ("RGB", "L"):
            im = im.convert("RGB")
        im.thumbnail((SMALL_PX, SMALL_PX))
        buf = BytesIO()
        im.save(buf, "JPEG", quality=SMALL_Q, optimize=True)
    except Exception:                                              # noqa: BLE001 -- not a picture Pillow can read: kept as it is
        return None
    out = buf.getvalue()
    return out if len(out) < len(data) else None


# ------------------------------------------------------------------ settings
_probe = {"ok": None}


def ready() -> bool:
    if _probe["ok"]:
        return True
    try:
        supabase.select("line_settings", {"select": "key", "limit": "1"})
        supabase.select("line_messages", {"select": "media_cleanup", "limit": "1"})
        _probe["ok"] = True
    except supabase.SupabaseError:
        return False
    return True


def _settings() -> dict:
    return {r["key"]: r.get("value") for r in supabase.select("line_settings", {"select": "key,value"})}


def _put(key: str, value) -> None:
    supabase.insert("line_settings", [{"key": key, "value": value, "updated_at": datetime.now(timezone.utc).isoformat()}],
                    on_conflict="key")


def view() -> dict:
    """GET /api/line/media-cleanup: the switch and the last run (owner only)."""
    if not ready():
        return {"ready": False, "message": NEEDS_V127}
    s = _settings()
    return {"ready": True, "on": s.get("media_cleanup_on") is not False, "keep_days": KEEP_DAYS, "run_hour": RUN_HOUR,
            "last": s.get("media_cleanup_last"), "running": _lock.locked()}


def set_on(on: bool) -> dict:
    """PUT /api/line/media-cleanup {"on": bool}: the one off switch."""
    if not ready():
        raise supabase.SupabaseError(NEEDS_V127)
    _put("media_cleanup_on", bool(on))
    return view()


# ------------------------------------------------------------------ the run
def _chunks(xs: list, n: int = BATCH):
    for i in range(0, len(xs), n):
        yield xs[i:i + n]


def _in(values) -> str:
    return f"in.({','.join(str(v) for v in values)})"


def _needed() -> tuple[dict, set]:
    """{line_row_id: {statuses}} of the cleaning records' live photos, and the working days with a รอตรวจ record. Raises when they
    cannot be read (then nothing is removed that run)."""
    recs = supabase.select_all("foh_clean", {"select": "id,status,day", "order": "id.asc"})
    status = {r["id"]: r.get("status") for r in recs}
    pending_days = {date.fromisoformat(str(r["day"])[:10]) for r in recs if r.get("status") == "pending" and r.get("day")}
    attached: dict = {}
    for p in supabase.select_all("foh_clean_photos", {"select": "clean_id,line_row_id,detached", "order": "id.asc"}):
        if not p.get("detached") and p.get("clean_id") in status:
            attached.setdefault(p["line_row_id"], set()).add(status[p["clean_id"]])
    return attached, pending_days


def run(now: Optional[datetime] = None) -> dict:
    """One clean-up. Returns the counts (also stored as media_cleanup_last). Raises on a failure before anything is removed."""
    now = now or now_bkk()
    cutoff = (now - timedelta(days=KEEP_DAYS)).replace(tzinfo=BANGKOK).isoformat()
    attached, pending_days = _needed()
    rows = supabase.select_all("line_messages", {"select": "id,event_at,message_type,media_path", "media_path": "like.line/*",
                                                 "media_cleanup": "is.null", "event_at": f"lt.{cutoff}", "order": "id.asc"})
    plan = {"keep": [], "small": [], "gone": []}
    for r in rows:
        plan[decide(r, attached.get(r["id"], ()), pending_days)].append(r)
    stamp = datetime.now(timezone.utc).isoformat()
    out = {"at": now.isoformat(timespec="minutes"), "kept_waiting": len(plan["keep"]), "removed": 0, "made_small": 0,
           "bytes_before": 0, "bytes_after": 0, "errors": 0}
    for part in _chunks(plan["gone"]):
        try:
            supabase.storage_remove([r["media_path"] for r in part], bucket=supabase.PRIVATE_BUCKET)
            supabase.update("line_messages", {"id": _in([r["id"] for r in part])}, {"media_cleanup": "gone", "media_cleanup_at": stamp})
            out["removed"] += len(part)
        except supabase.SupabaseError:
            logger.exception("line_media: removing %d file(s) failed", len(part))
            out["errors"] += 1
    for r in plan["small"]:
        try:
            data = supabase.storage_download(r["media_path"], bucket=supabase.PRIVATE_BUCKET)
            small = shrink(data)
            if small:
                supabase.storage_upload(r["media_path"], small, "image/jpeg", upsert=True, bucket=supabase.PRIVATE_BUCKET)
            supabase.update("line_messages", {"id": f"eq.{r['id']}"}, {"media_cleanup": "small", "media_cleanup_at": stamp})
            out["made_small"] += 1
            out["bytes_before"] += len(data)
            out["bytes_after"] += len(small or data)
        except supabase.SupabaseError:
            logger.exception("line_media: making a small copy of %s failed", r.get("media_path"))
            out["errors"] += 1
    return out


# ------------------------------------------------------------------ once a day, in its own thread
_lock = threading.Lock()


def due(now: datetime, last: Optional[dict]) -> bool:
    """From RUN_HOUR, once a Bangkok day."""
    if now.hour < RUN_HOUR:
        return False
    if not last or str(last.get("at") or "")[:10] != now.date().isoformat():
        return True
    try:                                                           # a failed run is tried again an hour later, the same day
        return bool(last.get("failed")) and now - datetime.fromisoformat(str(last["at"])) >= timedelta(hours=1)
    except ValueError:
        return False


def _run_and_store() -> None:
    try:
        res = run()
        _put("media_cleanup_last", res)
        logger.info("line_media: %s", res)
    except Exception as exc:                                       # noqa: BLE001 -- tried again on the next tick
        logger.exception("line_media: run failed")
        try:
            _put("media_cleanup_last", {"at": now_bkk().isoformat(timespec="minutes"), "failed": str(exc)[:300]})
        except Exception:                                          # noqa: BLE001
            pass
    finally:
        _lock.release()


def start() -> bool:
    """Starts a run in its own thread; False when one is going. Also POST /api/line/media-cleanup/run (the owner's ล้างตอนนี้)."""
    if not _lock.acquire(blocking=False):
        return False
    try:
        threading.Thread(target=_run_and_store, name="line-media", daemon=True).start()
    except BaseException:
        _lock.release()
        raise
    return True


def job(now: Optional[datetime] = None) -> bool:
    """Called by the once-a-minute loop (app/mgr_jobs.py). Starts the day's run when it is due and switched on. Never raises."""
    try:
        now = now or now_bkk()
        if now.hour < RUN_HOUR or not ready():
            return False
        s = _settings()
        if s.get("media_cleanup_on") is False or not due(now, s.get("media_cleanup_last")):
            return False
        return start()
    except Exception:                                              # noqa: BLE001
        logger.exception("line_media: job check failed")
        return False
