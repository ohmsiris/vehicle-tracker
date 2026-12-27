"""กล่องรับไฟล์ › the ผลิต time slips of a file of papers, handed to เวลาทำงาน › ใบลงเวลา (owner, 27 Dec 2026: "this applies to both
the timetable sheet as well ... some months they're separate some months they're together" -- December 2026: the bookkeeper mailed
แก่งคอย's slips apart from the month-end summary).

A slip page (two ผลิต slips a page, the reader's memo titled "ใบลงเวลา – พนักงานฝ่ายผลิต") is never read here: app/timeslip.py reads
each slip, matches its person, and the pay page pays from the CHECKED ones. This module only carries the pages over:

  * after_read: at the end of a paid อ่านด้วย AI of a file of papers (app/inbox.py _ai_job), when its month and branch are known, the
    slip pages go to that branch's sheet of the month -- the whole file when every page is a slip, else a PDF of those pages only
    (the drivers' trip sheets and HR papers stay here). Never fails the read: a refusal becomes a flag and the card's button.
  * send: the card's button (the branch not known, a hand-over that failed, a file read before this page).
  * what was handed over is written in the preview (slips_sent: branch, month, sheet_id, pages, at, by) and carried through every
    rebuild (app/inbox_ai.py carry), so nothing is sent twice; the slip page itself refuses a file it already read (sha256).

Only a file of papers hands its slips over: a month-end file that holds them keeps them (they are in its own scan, as before).
The slip page's read is its own: it starts when the pages arrive, and every slip stays unchecked until someone checks it there."""
from __future__ import annotations

import logging
import re
from datetime import date, datetime, timezone
from typing import Optional

logger = logging.getLogger(__name__)

KEY = "slips_sent"
SLIP_KINDS = ("memo", "other")
SLIP_TITLE_RE = re.compile(r"ใบลงเวลา")
AUTO_WHO = "กล่องรับไฟล์"
MONTH_RE = re.compile(r"20\d\d-(0[1-9]|1[0-2])")


def today() -> date:
    from app import employees
    return employees.today_th()


def is_slip(page) -> bool:
    """A page of ผลิต time slips: titled ใบลงเวลา and not a driver's trip sheet (that one is the pay page's, app/payroll.py)."""
    from app import payroll
    return (isinstance(page, dict) and page.get("page_kind") in SLIP_KINDS and bool(SLIP_TITLE_RE.search(str(page.get("title") or "")))
            and not payroll.is_trip_sheet(page))


def slip_pages(preview: dict) -> list[int]:
    return sorted(int(p["n"]) for p in (preview or {}).get("ai_pages") or [] if is_slip(p) and str(p.get("n") or "").isdigit())


def _papers(preview: dict) -> bool:
    return bool(preview.get("papers")) and bool(preview.get("store_only")) and not preview.get("acc_docs_batch")


def _spans(pages: list[int]) -> str:
    """[1, 2, 3, 7] -> "1-3, 7"."""
    out, start, prev = [], None, None
    for n in pages:
        if start is None:
            start = prev = n
        elif n == prev + 1:
            prev = n
        else:
            out.append(f"{start}-{prev}" if prev != start else str(start))
            start = prev = n
    if start is not None:
        out.append(f"{start}-{prev}" if prev != start else str(start))
    return ", ".join(out)


def pdf_of(data: bytes, pages: list[int]) -> bytes:
    """A PDF of only these pages (1-based) of a PDF."""
    import pymupdf
    with pymupdf.open(stream=data, filetype="pdf") as doc:
        keep = [n - 1 for n in pages if 0 < n <= doc.page_count]
        if not keep:
            raise ValueError("ไม่พบหน้าใบลงเวลาในไฟล์")
        doc.select(keep)
        return doc.tobytes(garbage=3, deflate=True)


def _file_for(name: str, data: bytes, pages: list[int], total: int) -> tuple[str, bytes]:
    """What goes to the slip page: the file itself when every page of it is a slip (the same bytes -- the slip page knows a file it
    already has), else a PDF of the slip pages alone."""
    if len(pages) >= total or b"%PDF-" not in data[:1024]:
        if len(pages) < total:
            raise ValueError("ไฟล์นี้ไม่ใช่ PDF — ส่งเฉพาะหน้าใบลงเวลาไม่ได้ อัปโหลดที่หน้าใบลงเวลาเอง")
        return name, data
    return f"{name} (ใบลงเวลา หน้า {_spans(pages)}).pdf", pdf_of(data, pages)


def _hand(name: str, data: bytes, preview: dict, branch: str, who: str) -> dict:
    """The slip pages of this read -> the branch's sheet of the file's month. Raises (TimeslipError / ValueError, Thai) when refused."""
    from app import timeslip
    pages = slip_pages(preview)
    if not pages:
        raise ValueError("ไฟล์นี้ไม่มีหน้าใบลงเวลา ผลิต")
    month = str(preview.get("month") or "")
    if not MONTH_RE.fullmatch(month):
        raise ValueError("ยังไม่รู้ว่าไฟล์นี้เป็นของเดือนไหน — เลือกเดือนก่อน")
    place = timeslip.site(branch)
    month = timeslip.check_month(month, today())
    if month < place["first"]:
        raise ValueError(f"ใบลงเวลา {branch} เริ่มที่งวด {timeslip.label(place['first'])}")
    sheet = timeslip._ensure_sheet(month, branch)
    timeslip.add_scan(sheet["id"], [_file_for(name, data, pages, len(preview.get("ai_pages") or []))], who)
    return {"branch": branch, "month": month, "sheet_id": sheet["id"], "pages": pages, "by": who,
            "at": datetime.now(timezone.utc).isoformat(timespec="seconds")}


def after_read(row: dict, data: bytes, preview: dict) -> None:
    """The end of a paid read (IN PLACE on the new preview): what an earlier read of this file handed over is kept; else the slip
    pages are handed over now when the branch is known. Never raises."""
    try:
        if not _papers(preview):
            return
        old = (row.get("preview") or {}).get(KEY) if isinstance(row.get("preview"), dict) else None
        if isinstance(old, dict) and old.get("sheet_id"):
            preview[KEY] = old
            return
        pages = slip_pages(preview)
        if not pages or not preview.get("branch"):
            return                                         # no branch voted: the card asks which branch's slips they are
        try:
            preview[KEY] = _hand(row.get("file_name") or "ใบลงเวลา.pdf", data, preview, preview["branch"], AUTO_WHO)
        except ValueError as exc:                          # TimeslipError is one: a read still running there, a month not open yet ...
            preview.setdefault("flags", []).append(f"ใบลงเวลา ผลิต {len(pages)} หน้า ยังไม่ได้ส่งไปหน้าใบลงเวลา ({exc}) — กดส่งที่หน้าตรวจ")
    except Exception:                                      # noqa: BLE001 -- the read is saved whatever happens to the hand-over
        logger.exception("inbox slips: hand-over after the read of %s", row.get("id"))


def link_of(month: str, branch: str) -> str:
    return f"#attendance/{month}" + ("/slips=kk" if branch == "แก่งคอย" else "")


def state_of(month: str, branch: str) -> Optional[str]:
    """One line on how the slip page stands for that month and branch now (None: not readable -- the card then shows the link alone)."""
    from app import timeslip
    try:
        sheet = timeslip._find_sheet(month, branch)
        if not sheet:
            return None
        pub = timeslip.public_sheet(sheet, timeslip._slips(sheet["id"]), timeslip._employees())
        read = (pub.get("read") or {}).get("state")
        c = pub["counts"]
        bits = [pub["roll"]["text"]]
        if read == "reading":
            bits.append("กำลังอ่านใบลงเวลา…")
        elif read == "error":
            bits.append("อ่านไม่สำเร็จ — กดอ่านใหม่ที่หน้าใบลงเวลา")
        if c["slips"]:
            bits.append("ตรวจครบแล้ว" if c["checked"] == c["slips"] else f"ตรวจแล้ว {c['checked']} จาก {c['slips']} ใบ")
        return " · ".join(bits)
    except Exception:                                      # noqa: BLE001 -- a status line, not the page
        logger.exception("inbox slips: state of %s %s", month, branch)
        return None


def view(row: dict, preview: dict) -> Optional[dict]:
    """The card of the check page (inbox.get "slips"): None when the file is not papers or holds no slip page."""
    from app import timeslip
    if not _papers(preview):
        return None
    pages = slip_pages(preview)
    if not pages:
        return None
    sent = preview.get(KEY) if isinstance(preview.get(KEY), dict) and preview[KEY].get("sheet_id") else None
    branch = (sent or {}).get("branch") or preview.get("branch") or None
    month = (sent or {}).get("month") or preview.get("month") or row.get("month") or None
    return {"pages": pages, "branch": branch, "month": month, "sent": sent, "state": state_of(month, branch) if sent else None,
            "link": link_of(month, branch) if month and branch else None, "branches": list(timeslip.SITES)}


def send(file_id: str, body: dict, who: str, see_pay: bool = True, hr: str = "none") -> dict:
    """The card's button: hand the slip pages over now ({"branch": the branch when the file does not say}). Returns what get() does."""
    from app import inbox, timeslip
    with inbox._busy(file_id):
        row = inbox._get(file_id)
        inbox._refuse_running(row)
        preview = inbox.base_preview(row)
        if not _papers(preview):
            raise inbox.InboxError("ไฟล์นี้ไม่ใช่ไฟล์ใบลงเวลาที่ส่งแยก — ใบลงเวลาในเอกสารสิ้นเดือนอัปโหลดที่หน้าใบลงเวลา")
        if isinstance(preview.get(KEY), dict) and preview[KEY].get("sheet_id"):
            raise inbox.InboxError("ใบลงเวลาของไฟล์นี้ส่งไปแล้ว — เปิดหน้าใบลงเวลา")
        branch = str((body or {}).get("branch") or preview.get("branch") or "").strip()
        if branch not in timeslip.SITES:
            raise inbox.InboxError("เลือกสาขาของใบลงเวลาก่อน (" + " / ".join(timeslip.SITES) + ")")
        try:
            sent = _hand(row.get("file_name") or "ใบลงเวลา.pdf", inbox._download(row), preview, branch, who)
        except ValueError as exc:
            raise inbox.InboxError(str(exc))
        stored = dict(row.get("preview") or {})
        stored[KEY] = sent
        inbox._save(file_id, {"preview": stored})
    return inbox.get(file_id, see_pay, hr)
