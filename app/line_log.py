"""
The LINE group chat, recorded silently (owner, 1 Dec 2026: "start collecting data from the line group chat for a couple days ... then
we can analyse and see what we can do with the data"; "download not needed could just store for now ... a small log").

The NongTick LINE channel's webhook points here (POST /api/line/webhook). Every event is stored in line_messages (schema_v107.sql);
photos / files / voice / video are downloaded at once (LINE keeps their content only for a while) into the PRIVATE storage bucket
under line/<YYYY-MM-DD>/. Nothing is ever sent back to LINE: no reply, no push.

Since 17 Dec 2026 (owner: "yes, record silently") the route drivers also write to NongTick one-to-one: the sheet number of each shop
as they reach it. Those are stored here like the rest (still nothing is sent), and a linked driver's message is handed to
app/shop_pins.py (ตำแหน่งร้าน) as it comes in.

Railway variables: LINE_CHANNEL_SECRET (checks that a call really comes from LINE) and LINE_CHANNEL_ACCESS_TOKEN (sender names, photo
download). LINE_LOG=0 stops the recording (LINE still gets its 200).
"""
import base64
import hashlib
import hmac
import logging
import os
from datetime import datetime, timezone
from typing import Optional

import httpx

from app import supabase

logger = logging.getLogger("icebox.line_log")

MEDIA = {"image": (".jpg", "image/jpeg"), "video": (".mp4", "video/mp4"), "audio": (".m4a", "audio/mp4"), "file": ("", "application/octet-stream")}
MAX_MEDIA = 25 * 1024 * 1024
_names: dict = {}


def secret() -> str:
    return os.environ.get("LINE_CHANNEL_SECRET", "").strip()


def access_token() -> str:
    return os.environ.get("LINE_CHANNEL_ACCESS_TOKEN", "").strip()


def enabled() -> bool:
    return os.environ.get("LINE_LOG", "1").strip() != "0"


def signature_ok(body: bytes, signature: str, key: Optional[str] = None) -> bool:
    """LINE signs the raw body with the channel secret (HMAC-SHA256, base64). No secret configured = refused."""
    key = secret() if key is None else key
    if not key:
        return False
    expected = base64.b64encode(hmac.new(key.encode(), body, hashlib.sha256).digest()).decode()
    return hmac.compare_digest(expected, signature or "")


def _iso_ms(ms) -> Optional[str]:
    try:
        return datetime.fromtimestamp(int(ms) / 1000, tz=timezone.utc).isoformat()
    except (TypeError, ValueError):
        return None


def _line_get(url: str) -> httpx.Response:
    return httpx.get(url, headers={"Authorization": f"Bearer {access_token()}"}, timeout=30)


def display_name(source: dict) -> Optional[str]:
    """The sender's LINE name (group / room member profile, else the 1:1 profile); cached. Never raises."""
    uid = source.get("userId")
    if not uid or not access_token():
        return None
    gid = source.get("groupId") or source.get("roomId")
    if (gid, uid) in _names:
        return _names[(gid, uid)]
    name = None
    try:
        if source.get("groupId"):
            url = f"https://api.line.me/v2/bot/group/{source['groupId']}/member/{uid}"
        elif source.get("roomId"):
            url = f"https://api.line.me/v2/bot/room/{source['roomId']}/member/{uid}"
        else:
            url = f"https://api.line.me/v2/bot/profile/{uid}"
        r = _line_get(url)
        if r.status_code == 200:
            name = r.json().get("displayName")
    except Exception:  # noqa: BLE001 -- a missing name never loses the message
        logger.exception("line_log: profile lookup failed")
    _names[(gid, uid)] = name
    return name


def store_media(message: dict, day: str) -> Optional[str]:
    """Download a photo / file / voice / video and keep it in the private bucket; its path, or None."""
    kind = message.get("type")
    if kind not in MEDIA or not message.get("id") or not access_token():
        return None
    if kind in ("video", "audio"):
        # LINE converts a video / voice message first; until that has "succeeded" the content is not there yet (2 Dec 2026: all 13
        # videos of the first night were missed this way). Not ready = None, and retry_media() picks it up later.
        t = _line_get(f"https://api-data.line.me/v2/bot/message/{message['id']}/content/transcoding")
        if t.status_code != 200 or (t.json() or {}).get("status") != "succeeded":
            return None
    r = _line_get(f"https://api-data.line.me/v2/bot/message/{message['id']}/content")
    r.raise_for_status()
    data = r.content
    if r.status_code != 200 or not data:
        return None
    if len(data) > MAX_MEDIA:
        logger.warning("line_log: media %s too large (%s bytes), not kept", message["id"], len(data))
        return None
    ext, ctype = MEDIA[kind]
    if kind == "file":
        name = str(message.get("fileName") or "")
        ext = os.path.splitext(name)[1][:10]
    path = f"line/{day}/{message['id']}{ext}"
    supabase.storage_upload(path, data, r.headers.get("content-type") or ctype, upsert=True, bucket=supabase.PRIVATE_BUCKET)
    return path


RETRY_DAYS = 6            # LINE keeps a message's content for a limited time; give up after this


def retry_media(limit: int = 40) -> int:
    """Download the photos / videos / files not stored yet (a video still being converted when it arrived). Run by the background
    loop every few minutes; never raises. Returns how many were stored."""
    if not enabled() or not access_token():
        return 0
    done = 0
    try:
        since = datetime.now(timezone.utc).timestamp() - RETRY_DAYS * 86400
        rows = supabase.select("line_messages", {"select": "id,event_at,raw", "media_path": "is.null",
                                                 "message_type": "in.(image,video,audio,file)",
                                                 "received_at": f"gte.{datetime.fromtimestamp(since, tz=timezone.utc).isoformat()}",
                                                 "order": "id.asc", "limit": str(limit)})
    except Exception:  # noqa: BLE001
        logger.exception("line_log: retry list failed")
        return 0
    for row in rows:
        try:
            day = (row.get("event_at") or datetime.now(timezone.utc).isoformat())[:10]
            path = store_media((row.get("raw") or {}).get("message") or {}, day)
            if path:
                supabase.update("line_messages", {"id": f"eq.{row['id']}"}, {"media_path": path})
                done += 1
        except Exception:  # noqa: BLE001
            logger.exception("line_log: retry failed for %s", row.get("id"))
    return done


def row_of(ev: dict) -> dict:
    src = ev.get("source") or {}
    msg = ev.get("message") or {}
    return {"event_at": _iso_ms(ev.get("timestamp")), "event_type": str(ev.get("type") or "?")[:40],
            "source_type": src.get("type"), "group_id": src.get("groupId") or src.get("roomId"), "user_id": src.get("userId"),
            "message_type": msg.get("type"), "message_id": msg.get("id"), "text": msg.get("text"), "file_name": msg.get("fileName"),
            "raw": ev}


def record(events: list) -> int:
    """Store every event, then its sender's name and media. Runs after LINE has had its 200 (background task). Never raises."""
    if not enabled():
        return 0
    n = 0
    for ev in events or []:
        try:
            row = row_of(ev)
            saved = supabase.insert("line_messages", [row])
            n += 1
            rid = saved[0]["id"] if saved else None
            extra = {}
            name = display_name(ev.get("source") or {})
            if name:
                extra["display_name"] = name
            try:
                day = (row["event_at"] or datetime.now(timezone.utc).isoformat())[:10]
                path = store_media(ev.get("message") or {}, day)
                if path:
                    extra["media_path"] = path
            except Exception:  # noqa: BLE001
                logger.exception("line_log: media download failed")
            if rid is not None and extra:
                supabase.update("line_messages", {"id": f"eq.{rid}"}, extra)
            if row.get("source_type") == "user":
                from app import shop_pins
                shop_pins.on_line_message(row)              # ตำแหน่งร้าน: a route driver's shop check-in (never raises)
        except Exception:  # noqa: BLE001 -- one bad event never stops the rest
            logger.exception("line_log: could not store an event")
    return n


def recent(limit: int = 100) -> dict:
    """The small log: the latest messages, newest first, and how many there are."""
    limit = max(1, min(int(limit or 100), 500))
    rows = supabase.select("line_messages", {"select": "id,received_at,event_at,event_type,source_type,group_id,display_name,user_id,"
                                                       "message_type,text,file_name,media_path",
                                             "order": "id.desc", "limit": str(limit)})
    return {"on": enabled(), "ready": bool(secret()), "rows": rows}
