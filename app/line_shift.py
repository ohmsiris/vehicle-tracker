"""
The shift each day from the shift leaders' LINE group, as a backup check on the fingerprint scans (owner, 3 Dec 2026).

The group is recorded silently since 1 Dec 2026 (app/line_log.py, table line_messages). Only WHEN someone posts is used -- never what
they wrote, no AI, no cost. A person's posts in the group without a long gap between them are one "session": the time they were at work.
Its shift (เช้า / บ่าย / ดึก) is the factory shift it covers most.

  line_people (schema_v110.sql)  who is who: a LINE user_id -> an employee. `counts` false = their posts are never shift evidence (the
                                 owner's own accounts, สุกัญญา the office clerk). Owner-only list on ตั้งค่า (static/settings.js).

What the timetable does with it (app/attendance.py build_month, `line`): for a mapped person, the scans inside a REAL session's window
(several posts over several hours, with a tolerance before the first post and after the last) are one shift, whatever the stored shift
says -- people swap shifts all the time (SB-FR009 22-25/11/2026: a night IN with no OUT then an afternoon read as one 16-hour day). The
scans outside every session are paired exactly as before, each stretch between sessions on its own. No mapping or no posts (everything
before LINE_SINCE) = exactly the old result.

Each paid day of a mapped person gets one status (day_status): match ("LINE ตรงกัน"), mismatch ("LINE ไม่ตรง": the posts show a different
shift, or posts and no scans) or unknown ("LINE ยืนยันไม่ได้": scans, no posts -- neutral, nothing assumed). Information only: it never
changes pay and never blocks the export. Never suggests changing anyone's stored shift (owner: "they always switch around anyways").

Pure functions are unit-tested (tests/test_line_shift.py); the database calls at the bottom are thin.
"""
import logging
from datetime import date, datetime, timedelta
from typing import Callable, Optional
from zoneinfo import ZoneInfo

from app import supabase

logger = logging.getLogger("icebox.line_shift")

BANGKOK = ZoneInfo("Asia/Bangkok")
LINE_SINCE = date(2026, 12, 1)                  # the group has been recorded from 01/12/2026 (11:57): no status for a day before it
SESSION_GAP = timedelta(hours=5)                # a longer silence ends a session (ปาปี้ 02/12: 09:33 -> 13:08 is one morning shift)
REAL_POSTS = 3                                  # a real session: at least this many posts (distinct minutes) ...
REAL_SPAN = timedelta(hours=2)                  # ... over at least this long
BEFORE = timedelta(hours=2)                     # a scan this long before the first post still belongs to the session (scan in, post later)
AFTER = timedelta(hours=2)                      # ... and this long after the last post (last post, then scan out)
LATE_AFTER = timedelta(hours=2)                 # posts this long after one shift should have ended belong to a second one (second_shift)
# the factory's shifts at สระบุรี, as minutes of the day (ดึก runs past midnight): ปาปี้ 07:04-16:12, สำเนา 14:50-22:53, อุ๊ 23:48-07:54
SHIFTS = (("เช้า", 7 * 60, 16 * 60), ("บ่าย", 15 * 60, 24 * 60), ("ดึก", 23 * 60, 32 * 60))
STATUS = {"match": "LINE ตรงกัน", "mismatch": "LINE ไม่ตรง", "unknown": "LINE ยืนยันไม่ได้"}
NEEDS_V110 = "ยังใช้รายชื่อ LINE ไม่ได้ — ต้องรันไฟล์ schema_v110.sql ใน Supabase ก่อน"


class InvalidLinePerson(ValueError):
    """User-fixable problem; str() is a Thai message safe to show."""


# ------------------------------------------------------------------ sessions (pure)
def _overlap(a0: datetime, a1: datetime, b0: datetime, b1: datetime) -> float:
    return max(0.0, (min(a1, b1) - max(a0, b0)).total_seconds())


def shift_of(start: datetime, end: datetime) -> str:
    """เช้า / บ่าย / ดึก: the factory shift the time from start to end covers most (a moment: the one it falls in, the start's shift
    on a tie). The day before and after are tried too, so a ดึก that starts at 23:40 or 00:10 is the same ดึก."""
    end = max(end, start + timedelta(minutes=1))
    best, best_cover = None, -1.0
    for name, a, b in SHIFTS:
        cover = 0.0
        for back in (-1, 0, 1):
            base = datetime.combine(start.date() + timedelta(days=back), datetime.min.time())
            cover += _overlap(start, end, base + timedelta(minutes=a), base + timedelta(minutes=b))
        if cover > best_cover:
            best, best_cover = name, cover
    return best


def sessions(posts: list[datetime]) -> list[dict]:
    """[{start, end, posts, shift, real, times}] from one person's post times (Bangkok, naive): a run of posts with no gap over
    SESSION_GAP. real = at least REAL_POSTS distinct minutes over at least REAL_SPAN -- only a real session decides how the scans are
    read. times: the distinct minutes he posted in (second_shift reads them)."""
    out: list[dict] = []
    for t in sorted(posts):
        if out and t - out[-1]["end"] <= SESSION_GAP:
            out[-1]["end"] = t
            out[-1]["minutes"].add(t.replace(second=0, microsecond=0))
        else:
            out.append({"start": t, "end": t, "minutes": {t.replace(second=0, microsecond=0)}})
    for s in out:
        times = sorted(s.pop("minutes"))
        n = len(times)
        s.update(posts=n, shift=shift_of(s["start"], s["end"]), real=n >= REAL_POSTS and s["end"] - s["start"] >= REAL_SPAN, times=times)
    return out


def window(s: dict) -> tuple[datetime, datetime]:
    return s["start"] - BEFORE, s["end"] + AFTER


def to_bangkok(value) -> Optional[datetime]:
    """line_messages.event_at (ISO, with its zone) -> Bangkok time without a zone, as the scans are stored. None when unreadable."""
    try:
        t = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None
    return t.astimezone(BANGKOK).replace(tzinfo=None) if t.tzinfo else t


def people_sessions(people: list[dict], messages: list[dict]) -> dict[str, list[dict]]:
    """{employee id: his sessions} for everyone mapped with counts on -- a mapped person with no posts gets [] (his days are then
    "ยืนยันไม่ได้"). Only group messages count: a 1:1 chat with the bot, an unsend, a join are not someone at work."""
    owner: dict[str, str] = {}
    out: dict[str, list[dict]] = {}
    for p in people or []:
        if p.get("employee_id") and p.get("counts", True) and p.get("user_id"):
            owner[p["user_id"]] = p["employee_id"]
            out.setdefault(p["employee_id"], [])
    posts: dict[str, list[datetime]] = {}
    for m in messages or []:
        eid = owner.get(m.get("user_id") or "")
        if not eid or m.get("source_type") != "group" or m.get("event_type") != "message":
            continue
        t = to_bangkok(m.get("event_at") or m.get("received_at"))
        if t:
            posts.setdefault(eid, []).append(t)
    for eid, ts in posts.items():
        out[eid] = sessions(ts)
    return out


# ------------------------------------------------------------------ reading the scans around the sessions (pure)
def read_scans(punches: list[datetime], line: list[dict], pair: Callable[[list[datetime]], list[dict]], day_of: Callable[[datetime], date],
               dup_gap: timedelta) -> tuple[list[dict], list[list[dict]]]:
    """(shifts read from the real sessions, [the shifts of each stretch of scans between them]).

    A session's scans (inside its window, see window()) are ONE shift: in = the first, out = the last (a lone scan: in with no out --
    still that session's day, so a night IN whose OUT is missing never pairs with the next afternoon's scans). Each shift carries
    "line_day", the work day of its session (day_of the earlier of its first scan and the session's first post). The other scans are
    cut into stretches at every real session and each stretch is paired by `pair` as before -- so the evening scan of a night worker never
    pairs across a session with that morning's exit."""
    real = sorted((s for s in line if s.get("real")), key=lambda s: s["start"])
    kept: list[datetime] = []
    for p in sorted(set(punches)):
        if not kept or p - kept[-1] >= dup_gap:
            kept.append(p)
    taken: list[dict] = []
    stretches: list[list[datetime]] = [[]]
    i = 0
    for n, s in enumerate(real):
        lo, hi = window(s)
        while i < len(kept) and kept[i] < lo:
            stretches[-1].append(kept[i])
            i += 1
        before, during, after = [], [], []
        while i < len(kept) and kept[i] <= hi:
            (before if kept[i] < s["start"] else during if kept[i] <= s["end"] else after).append(kept[i])
            i += 1
        # the tolerance is for a scan in before the first post / out after the last one -- never another shift's own partner: an
        # afternoon's 23:58 OUT stays with its 14:55 IN though a night's posts start at 00:20. Only when the session has no scan of its
        # own besides: one with an OUT keeps its IN (a stray 21:00 the evening before never takes the 07:01 IN of a morning session)
        if before and not during and not after:
            for x in pair(stretches[-1] + before):
                if x.get("out") in before and x["in"] not in before:
                    stretches[-1] += [t for t in before if t <= x["out"]]
                    before = [t for t in before if t > x["out"]]
        if after and not before and not during:
            nxt_lo = window(real[n + 1])[0] if n + 1 < len(real) else None
            nxt = [t for t in kept[i:] if nxt_lo is None or t < nxt_lo]
            for x in pair(after + nxt):
                if x["in"] in after and x.get("out") and x["out"] not in after:
                    i -= len([t for t in after if t >= x["in"]])
                    after = [t for t in after if t < x["in"]]
                    break
        mine = before + during + after
        stretches.append([])
        if not mine:
            continue
        day = day_of(min(mine[0], s["start"]))
        shift = {"in": mine[0], "out": mine[-1] if len(mine) > 1 else None, "line_day": day, "line_shift": s["shift"]}
        if len(mine) > 2:
            shift["extra"] = mine[1]
        taken.append(shift)
    stretches[-1].extend(kept[i:])
    return taken, [pair(x) if x else [] for x in stretches]


# ------------------------------------------------------------------ the status of each day (pure)
def _span(shifts: list[dict]) -> Optional[tuple[datetime, datetime]]:
    times = [t for s in shifts for t in (s["in"], s.get("out")) if t]
    return (min(times), max(times)) if times else None


def day_status(days: dict[date, list[dict]], line: list[dict], day_of: Callable[[datetime], date], first: date, last: date) -> list[dict]:
    """[{date, status, shift, text, scans}] for one mapped person, from max(first, LINE_SINCE) to last:
      every day with scans: match when a session's window overlaps them (shift = that session's), mismatch when the day has a session
        elsewhere and none on the scans ("LINE เป็นกะดึก แต่สแกนเป็นกะบ่าย"), unknown when he did not post that day;
      a day added by hand (no scans) with a session: match -- the owner already counted it; without one: unknown;
      every session's day with no scans and no day added: mismatch ("มีโพสต์ใน LINE กะดึก แต่ไม่มีสแกน").
    scans False marks a day the timetable does not have."""
    lo = max(first, LINE_SINCE)
    if last < lo:
        return []
    by_day: dict[date, list[dict]] = {}
    for s in line:
        by_day.setdefault(day_of(s["start"]), []).append(s)
    out = []
    for d in sorted(set(days) | set(by_day)):
        if not lo <= d <= last:
            continue
        shifts, mine = days.get(d), by_day.get(d, [])
        if shifts is None:
            s = max(mine, key=lambda x: x["end"] - x["start"])
            out.append({"date": d, "status": "mismatch", "shift": s["shift"], "text": f"มีโพสต์ใน LINE กะ{s['shift']} แต่ไม่มีสแกน", "scans": False})
            continue
        span = _span(shifts)
        if span is None:
            out.append({"date": d, "status": "match" if mine else "unknown", "shift": mine[0]["shift"] if mine else None, "text": "", "scans": True})
            continue
        from_line = [x for x in shifts if x.get("line_shift")]
        if from_line:                                       # the scans were read from a session: it covers them
            out.append({"date": d, "status": "match", "shift": from_line[0]["line_shift"], "text": "", "scans": True})
            continue
        # otherwise a session that runs while he was scanned in (the posts themselves, not the tolerance); a lone scan has no length,
        # so there the tolerance counts
        lone = span[0] == span[1]
        cover = lambda x: _overlap(*(window(x) if lone else (x["start"], x["end"] + timedelta(seconds=1))), span[0], span[1] + timedelta(seconds=1))  # noqa: E731
        hit = [s for s in line if cover(s) > 0]
        if hit:
            s = max(hit, key=cover)
            out.append({"date": d, "status": "match", "shift": s["shift"], "text": "", "scans": True})
        elif mine:
            s = max(mine, key=lambda x: x["end"] - x["start"])
            scanned = shift_of(span[0], span[1])
            out.append({"date": d, "status": "mismatch", "shift": s["shift"], "scans": True,
                        "text": f"LINE เป็นกะ{s['shift']} แต่สแกนเป็นกะ{scanned}" if scanned != s["shift"] else f"LINE กะ{s['shift']} ไม่ตรงกับเวลาสแกน"})
        else:
            out.append({"date": d, "status": "unknown", "shift": None, "text": "", "scans": True})
    return out


def second_shift(days: dict[date, list[dict]], line: list[dict], day_of: Callable[[datetime], date], shift_minutes: int) -> dict[date, datetime]:
    """{day: its last post} for the days whose LINE posts say a SECOND shift (owner, 29 Dec 2026, SB-FR014 21-22/12: she scanned
    07:00 -> 16:15 and worked on to midnight -- "she worked two shifts"; the posts ran to 22:11). A day counts when he still posted
    LATE_AFTER and more past the end of one shift (at least REAL_POSTS posts there: one late message is not a shift) and from the
    day's first scan or post to its last post is a shift and a half -- the measure of a ควบกะ the scans themselves show (app/attendance.py).
    Information only: the day is shown as "maybe ควบกะ" for the owner to decide, never counted by itself."""
    posts: dict[date, list[datetime]] = {}
    for s in line:
        posts.setdefault(day_of(s["start"]), []).extend(s.get("times") or [])
    out = {}
    for d, shifts in days.items():
        mine = sorted(posts.get(d, []))
        if not mine:
            continue
        begin = min([mine[0]] + [t for s in shifts for t in (s["in"], s.get("out")) if t])
        late = [t for t in mine if t >= begin + timedelta(minutes=shift_minutes) + LATE_AFTER]
        if len(late) >= REAL_POSTS and late[-1] - begin >= timedelta(minutes=shift_minutes * 3 // 2):
            out[d] = late[-1]
    return out


def counts_of(days: list[dict]) -> dict:
    return {k: sum(1 for d in days if d["status"] == k) for k in STATUS}


def summary_words(counts: dict) -> str:
    """The pay page's line: "LINE: ตรงกัน 25 · ยืนยันไม่ได้ 2 · ไม่ตรง 0"."""
    return f"LINE: ตรงกัน {counts.get('match', 0)} · ยืนยันไม่ได้ {counts.get('unknown', 0)} · ไม่ตรง {counts.get('mismatch', 0)}"


# ------------------------------------------------------------------ the database
def _missing_table(exc: Exception) -> bool:
    text = str(exc)
    return "line_people" in text and any(x in text for x in ("does not exist", "PGRST205", "Could not find", "42P01"))


LOAD_SELECTS = {"line_people": "user_id,employee_id,counts", "line_messages": "user_id,event_at,received_at,source_type,event_type"}   # the same as payroll.SELECTS (its test)


def load(start: date, end: date, only: Optional[str] = None) -> dict[str, list[dict]]:
    """{employee id: sessions} for the posts from the day before `start` to two days after `end` (a ดึก of the last day ends the next
    morning). {} when the table is not there yet (schema_v110.sql not run): the timetable is then exactly as before.
    only (an employee id): that person's accounts and posts alone -- one person read again never waits for everyone's posts (about
    7,000 rows a month, seven reads; owner, 29 Dec 2026: "why เพิ่ม เต็มวัน button is so slow")."""
    try:
        people = supabase.select_all("line_people", {"select": LOAD_SELECTS["line_people"], "order": "user_id.asc"})
    except supabase.SupabaseError as exc:
        if _missing_table(exc):
            return {}
        raise
    if only is not None:
        people = [p for p in people if p.get("employee_id") == only]
    if not any(p.get("employee_id") and p.get("counts", True) for p in people):
        return {}
    lo = datetime.combine(start - timedelta(days=1), datetime.min.time(), BANGKOK).isoformat()
    hi = datetime.combine(end + timedelta(days=2), datetime.min.time(), BANGKOK).isoformat()
    users = ",".join(sorted({p["user_id"] for p in people if p.get("employee_id") and p.get("counts", True)}))
    params = {"select": LOAD_SELECTS["line_messages"], "source_type": "eq.group", "event_type": "eq.message", "user_id": f"in.({users})",
              "and": f"(event_at.gte.{lo},event_at.lt.{hi})", "order": "id.asc"}
    gid = leader_group()
    if gid:                                     # only the shift leaders' group: a post in another group the bot is in (the fuel
        params["group_id"] = f"eq.{gid}"        # station's bill groups, 26 Dec 2026) is never shift evidence
    messages = supabase.select_all("line_messages", params)
    return people_sessions(people, messages)


def leader_group() -> Optional[str]:
    """The shift leaders' group (foh_clean_settings.group_id); None when it is not known -- then every group counts, as before."""
    from app import line_media
    return line_media.main_group()


def list_people() -> dict:
    """The owner's list: every LINE poster in the group (mapped or not), and the employees to pick from."""
    try:
        mapped = supabase.select_all("line_people", {"select": "*", "order": "user_id.asc"})
    except supabase.SupabaseError as exc:
        if _missing_table(exc):
            return {"ready": False, "message": NEEDS_V110, "people": [], "employees": []}
        raise
    msgs = supabase.select_all("line_messages", {"select": "user_id,display_name,source_type,group_id,received_at", "user_id": "not.is.null", "order": "id.asc"})
    gid = leader_group()                        # "โพสต์ในกลุ่ม" counts the shift leaders' group only, not the other groups the bot is in
    emps = supabase.select_all("employees", {"select": "id,code,prefix,full_name,position,status", "order": "code.asc"})
    seen: dict[str, dict] = {}
    for m in msgs:
        x = seen.setdefault(m["user_id"], {"posts": 0, "group_posts": 0, "name": None, "last": None})
        x["posts"] += 1
        x["group_posts"] += m.get("source_type") == "group" and (not gid or m.get("group_id") == gid)
        x["name"] = m.get("display_name") or x["name"]
        x["last"] = m.get("received_at") or x["last"]
    by_uid = {r["user_id"]: r for r in mapped}
    from app import employees
    names = {e["id"]: f"{e['code']} {employees.display_name(e.get('prefix'), e['full_name'])}" for e in emps}
    rows = []
    for uid in sorted(set(seen) | set(by_uid)):
        m, s = by_uid.get(uid), seen.get(uid) or {"posts": 0, "group_posts": 0, "name": None, "last": None}
        rows.append({"user_id": uid, "line_name": s["name"] or (m or {}).get("display_name") or "", "posts": s["posts"], "group_posts": s["group_posts"],
                     "last": s["last"], "mapped": m is not None, "employee_id": (m or {}).get("employee_id"),
                     "employee": names.get((m or {}).get("employee_id") or "", ""), "counts": bool((m or {}).get("counts", False)),
                     "note": (m or {}).get("note") or ""})
    rows.sort(key=lambda r: (r["mapped"], -r["group_posts"], r["line_name"]))
    return {"ready": True, "people": rows,
            "employees": [{"id": e["id"], "label": names[e["id"]]} for e in emps if (e.get("status") or "active") == "active"]}


def clean_person(data: dict) -> dict:
    """{user_id, employee_id|None, counts, note, display_name}. Raises InvalidLinePerson."""
    import uuid
    uid = str(data.get("user_id") or "").strip()
    if not uid.startswith("U") or not 10 <= len(uid) <= 64 or not uid.isalnum():
        raise InvalidLinePerson("รหัสผู้ใช้ LINE ไม่ถูกต้อง")
    eid = str(data.get("employee_id") or "").strip() or None
    if eid:
        try:
            eid = str(uuid.UUID(eid))
        except ValueError:
            raise InvalidLinePerson("ไม่พบพนักงาน")
    counts = bool(data.get("counts")) and eid is not None          # nobody's posts count unless they are someone's
    note = " ".join(str(data.get("note") or "").split())[:200] or None
    name = " ".join(str(data.get("display_name") or "").split())[:100] or None
    return {"user_id": uid, "employee_id": eid, "counts": counts, "note": note, "display_name": name}


def set_person(data: dict) -> dict:
    """Name one LINE poster (an employee, or nobody: "not shift evidence"), owner only. delete=true forgets the mapping."""
    values = clean_person(data)
    if data.get("delete"):
        supabase.delete("line_people", {"user_id": f"eq.{values['user_id']}"})
        return {"user_id": values["user_id"], "deleted": True}
    if values["employee_id"] and not supabase.select("employees", {"select": "id", "id": f"eq.{values['employee_id']}", "limit": "1"}):
        raise InvalidLinePerson("ไม่พบพนักงาน")
    row = {**values, "updated_at": datetime.now(BANGKOK).isoformat()}
    try:
        supabase.insert("line_people", [row], on_conflict="user_id")
    except supabase.SupabaseError as exc:
        if _missing_table(exc):
            raise InvalidLinePerson(NEEDS_V110)
        raise
    return row
