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

Groups kept longer (owner, 26 Dec 2026: "keep for max 1 month then"): the bot was added to the three groups where the แก่งคอย fuel
station posts its bill photos, to be checked later against the station's ใบกำกับภาษี sheet. The groups ticked on the ตั้งค่า page
(line_settings.media_long_groups, a list of group ids) keep their files LONG_KEEP_DAYS instead of KEEP_DAYS, then they are cleaned
up like the rest. The shift-leader group (foh_clean_settings.group_id, about 50 MB a day) can never be ticked: it would fill the plan.
The bot only records in those groups too: nothing is sent.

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

import httpx

from app import supabase

logger = logging.getLogger("icebox.line_media")

BANGKOK = ZoneInfo("Asia/Bangkok")
KEEP_DAYS = 7
LONG_KEEP_DAYS = 30           # the groups ticked on the ตั้งค่า page (the fuel station's bill photos): a month, then cleaned up as usual
RUN_HOUR = 10                 # once a day, from 10:00 Bangkok (never at night)
DAY_CUT_HOUR = 4              # the cleaning record's working day changes at 04:00 (app/foh_clean.py working_day)
SMALL_PX = 1280               # the smaller copy of a checked cleaning photo: long side, JPEG quality SMALL_Q
SMALL_Q = 70
BATCH = 100
NAME_TIMEOUT = 5              # seconds for LINE to say a group's name (the ตั้งค่า page never waits longer per group)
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


def kept_long(row: dict, long_groups: Iterable[str], now: datetime) -> bool:
    """True for a file of a group that keeps its files LONG_KEEP_DAYS, while it is not that old yet (now = Bangkok time)."""
    at = to_bkk(row.get("event_at"))
    return bool(row.get("group_id")) and row["group_id"] in set(long_groups) and at is not None and at >= now - timedelta(days=LONG_KEEP_DAYS)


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
    return {"ready": True, "on": s.get("media_cleanup_on") is not False, "keep_days": KEEP_DAYS, "long_days": LONG_KEEP_DAYS,
            "run_hour": RUN_HOUR, "last": s.get("media_cleanup_last"), "running": _lock.locked(), "groups": groups(s)}


def set_on(on: bool) -> dict:
    """PUT /api/line/media-cleanup {"on": bool}: the one off switch."""
    if not ready():
        raise supabase.SupabaseError(NEEDS_V127)
    _put("media_cleanup_on", bool(on))
    return view()


# ------------------------------------------------------------------ the groups kept a month
class InvalidGroups(ValueError):
    pass


_group_names: dict = {}


def long_groups(s: Optional[dict] = None) -> set:
    """The ids of the groups whose files are kept LONG_KEEP_DAYS (line_settings.media_long_groups)."""
    got = (_settings() if s is None else s).get("media_long_groups")
    return {str(g) for g in got if g} if isinstance(got, list) else set()


def main_group() -> Optional[str]:
    """The shift-leader group (the cleaning records' group): always KEEP_DAYS. None when it cannot be read."""
    try:
        rows = supabase.select("foh_clean_settings", {"select": "key,value", "key": "eq.group_id"})
        return str(rows[0]["value"]) if rows and rows[0].get("value") else None
    except Exception:                                              # noqa: BLE001 -- the timetable and the pay page ask too: never their failure
        return None


def group_name(gid: str) -> Optional[str]:
    """The group's name as LINE shows it (a read of LINE's group summary; nothing is sent to the group). Cached once known."""
    if gid in _group_names:
        return _group_names[gid]
    try:
        from app import line_log
        if not line_log.access_token():
            return None
        r = httpx.get(f"https://api.line.me/v2/bot/group/{gid}/summary", headers={"Authorization": f"Bearer {line_log.access_token()}"},
                      timeout=NAME_TIMEOUT)
        name = (r.json().get("groupName") or "").strip() if r.status_code == 200 else ""
    except Exception:                                              # noqa: BLE001 -- no name: the page shows the day the bot joined
        logger.exception("line_media: group name lookup failed")
        return None
    if name:
        _group_names[gid] = name
    return name or None


def groups(s: Optional[dict] = None) -> list[dict]:
    """The groups the bot is in, the newest first: [{group_id, name, joined (the Bangkok day), main, long, files}]. `main` = the shift-leader group
    (never kept longer); `long` = ticked; `files` = the photos / videos of the group still stored (not counted for the main group)."""
    keep = long_groups(s)
    main = main_group()
    joined: dict = {}
    inside: dict = {}
    for r in supabase.select_all("line_messages", {"select": "group_id,event_type,event_at", "source_type": "eq.group",
                                                   "event_type": "in.(join,leave)", "order": "id.asc"}):
        gid = r.get("group_id")
        if gid:
            inside[gid] = r.get("event_type") == "join"
            if inside[gid]:
                joined[gid] = r.get("event_at")
    ids = {g for g, here in inside.items() if here} | keep | ({main} if main else set())
    others = sorted(ids - {main})
    files: dict = {}
    if others:
        for r in supabase.select_all("line_messages", {"select": "group_id", "group_id": _in(others), "media_path": "like.line/*",
                                                       "media_cleanup": "is.null", "order": "id.asc"}):
            files[r["group_id"]] = files.get(r["group_id"], 0) + 1
    def day(g):                                                    # the Bangkok day the bot joined, "YYYY-MM-DD"
        t = to_bkk(joined.get(g))
        return t.date().isoformat() if t else None
    order = sorted(ids, key=lambda g: str(joined.get(g) or ""), reverse=True)      # the newest first ...
    order.sort(key=lambda g: g == main)                                            # ... and the shift-leader group last
    return [{"group_id": g, "name": group_name(g), "joined": day(g), "main": g == main, "long": g in keep and g != main,
             "files": None if g == main else files.get(g, 0)} for g in order]


def set_long_groups(ids) -> dict:
    """PUT /api/line/media-cleanup {"long_groups": [group id, ...]}: exactly these groups keep their files LONG_KEEP_DAYS. Only a
    group the bot is in, never the shift-leader group."""
    if not ready():
        raise supabase.SupabaseError(NEEDS_V127)
    if not isinstance(ids, list) or not all(isinstance(g, str) for g in ids):
        raise InvalidGroups("รายการกลุ่มไม่ถูกต้อง")
    known = {g["group_id"] for g in groups() if not g["main"]}
    want = sorted(set(ids))
    if any(g not in known for g in want):
        raise InvalidGroups("เลือกได้เฉพาะกลุ่มที่บอทอยู่ และไม่ใช่กลุ่มหัวหน้ากะ")
    _put("media_long_groups", want)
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
    keep_long = long_groups() - {main_group()}
    rows = supabase.select_all("line_messages", {"select": "id,event_at,message_type,media_path,group_id", "media_path": "like.line/*",
                                                 "media_cleanup": "is.null", "event_at": f"lt.{cutoff}", "order": "id.asc"})
    plan = {"keep": [], "small": [], "gone": [], "long": []}
    for r in rows:
        plan["long" if kept_long(r, keep_long, now) else decide(r, attached.get(r["id"], ()), pending_days)].append(r)
    stamp = datetime.now(timezone.utc).isoformat()
    out = {"at": now.isoformat(timespec="minutes"), "kept_waiting": len(plan["keep"]), "kept_long": len(plan["long"]), "removed": 0, "made_small": 0,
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
