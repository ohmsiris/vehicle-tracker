"""
กล่องรับไฟล์ › จุดที่ควรตรวจ: what of a dropped file still needs a look, and what has been looked at (owner, 29 Dec 2026: "is there a way
for me to clear the require checking points"; needs schema_v146: inbox_point_clears).

The reader's notes (preview["flags"]) are kept as they are written. Here they are sorted, each time the file is shown, into:
* points  -- something to look at: counted on the list until it is settled (ถูกแล้ว saved on the line, the line fixed) or cleared;
* info    -- nothing to do: fuel the bookkeeper already has on น้ำมันเงินสด (its unsure lines too: they are not booked from the paper),
             a copy of a page that is not booked twice, a page that adds up with her checked amounts.
The points of an AI-read expense paper come from the lines and totals as they stand NOW (preview["acc_docs_batch"]), not from the notes
of the first read, so a line marked ถูกแล้ว and saved is gone from them. build() is pure.

Clearing a point writes one row (what it said, who, when) and changes nothing else: not the preview, not the books, not the pay page.
A point is known by what it says (KEY: the page, the line as read, the two figures), so after a re-read or an edit the same point stays
cleared and only a new or different one comes back. A cleared point stays readable on the file with who cleared it, and can be put back.
"""
import hashlib
import logging
import re
from typing import Optional

from app import acc_docs, supabase

logger = logging.getLogger(__name__)
TABLE = "inbox_point_clears"
UNSURE = "(อ่านไม่ชัด)"
PART_TH = {"expense": "รายการเบิก", "fuel": "น้ำมัน", "advance": "เบิกกลางเดือน"}

# the notes of an expense paper that are worked out again from its lines (their words: app/inbox_ai.py, app/acc_docs.py)
_FROM_LINES = (re.compile(r"^หน้า \d+: อ่านไม่ชัด \d+ บรรทัด$"),
               re.compile(r"^หน้า \d+ \(.*\): อ่านได้ [\d,]+ เขียนไว้ [\d,]+$"),
               re.compile(r"^ปก .*: (?:expense|fuel|advance) (?:หน้าต่างๆ เขียนรวม|อ่านได้) [\d,]+ ปกเขียน [\d,]+"),
               re.compile(r"^น้ำมันเงินสด \d+ รายการ \([\d,.]+ บาท\) อยู่ในหน้าน้ำมันเงินสดแล้ว"))
_TRUCK = re.compile(r"^หน้า (\d+) บรรทัด (\d+): ไม่พบรถ (.+)$")
_COPY = re.compile(r"^หน้า \d+ \(.*\): สำเนาของหน้า [\d, ]+ — \d+ รายการ \([\d,.]+ บาท\) ไม่ลงซ้ำ$")
_PAGE = re.compile(r"^หน้า (\d+)\b")


def _hash(*parts) -> str:
    return hashlib.sha1("|".join(str(p) for p in parts).encode()).hexdigest()[:12]


def _m(n: float) -> str:
    return f"{n:,.2f}"


def _atoms(preview: dict) -> tuple[list[dict], list[str]]:
    """([{"key", "group", "page", ...}] one per thing to look at, [information]). Atoms of one group are shown as one point."""
    batch = preview.get("acc_docs_batch") if isinstance(preview.get("acc_docs_batch"), dict) else None
    atoms, info = [], []
    for text in dict.fromkeys(str(x) for x in preview.get("flags") or []):
        if _COPY.match(text):
            info.append(text)
            continue
        if batch and any(rx.match(text) for rx in _FROM_LINES):
            continue
        t, p = _TRUCK.match(text), _PAGE.match(text)
        if t:                                          # one truck that is not in the register is one point, however many lines name it
            atoms.append({"key": f"truck:{t[3].strip()}", "group": f"truck:{t[3].strip()}", "page": int(t[1]), "plate": t[3].strip(), "line": int(t[2])})
        else:
            key = f"note:{_hash(text)}"
            atoms.append({"key": key, "group": key, "page": int(p[1]) if p else None, "text": text})
    if batch:
        _paper(batch, atoms, info)
    return atoms, info


def _paper(batch: dict, atoms: list, info: list) -> None:
    checked = acc_docs.page_totals(batch.get("pages") or [])
    done, only, quiet = [], [], 0
    for p in batch.get("pages") or []:
        for i, ln in enumerate(p.get("lines") or [], 1):
            text, amount, opt = ln[1] or "", float(ln[2]), ln[5] or {}
            if opt.get("skip"):
                done += [float(opt.get("cf_amount") or amount)] if not opt.get("copy_of") else []
                quiet += UNSURE in text
                continue
            if UNSURE in text:
                atoms.append({"key": f"unsure:{p['page']}:{_hash(opt.get('key') or i, text, amount)}", "group": f"unsure:{p['page']}", "page": p["page"]})
            if ln[3] == "6130":
                only.append({"key": f"fuel:{p['page']}:{_hash(opt.get('key') or i, text, amount)}", "group": "fuel", "page": p["page"], "amount": amount})
    if done:
        info.append(f"น้ำมันเงินสด {len(done)} รายการ {_m(sum(done))} บาท อยู่ในหน้าน้ำมันเงินสดแล้ว — ไม่ลงซ้ำจากเอกสารนี้"
                    + (f" (อ่านไม่ชัด {quiet} บรรทัด ไม่ต้องตรวจที่นี่)" if quiet else ""))
        atoms += only                                  # she has this half's fuel, but not these: in the books from the paper only
    for r in checked.values():
        if r["status"] == "mismatch":
            atoms.append({"key": f"page:{r['page']}:{r['read']}:{r['written']}", "group": f"page:{r['page']}", "page": r["page"],
                          "text": f"หน้า {r['page']}: บรรทัดที่อ่านรวม {_m(r['read'])} แต่บนกระดาษเขียน {_m(r['written'])} (ต่าง {_m(abs(r['read'] - r['written']))})"})
        elif r["books_used"]:
            info.append(f"หน้า {r['page']}: อ่านได้ {_m(r['read'])} ต่างจากกระดาษ {_m(abs(r['read'] - r['books']))} — ตรงเมื่อใช้ยอดในหน้าน้ำมันเงินสด")
    for g in acc_docs.cover_gaps(batch, checked):
        if g["how"] == "wrote":                        # "read": the gap of a page that is a point of its own already
            atoms.append({"key": f"cover:{g['page']}:{g['kind']}:{g['pages']}:{g['cover']}", "group": f"cover:{g['page']}:{g['kind']}", "page": g["page"],
                          "text": f"ปกเขียน{PART_TH.get(g['kind'], g['kind'])} {_m(g['cover'])} แต่หน้าต่างๆ เขียนรวม {_m(g['pages'])} (ต่าง {_m(abs(g['cover'] - g['pages']))})"})


def _text(atoms: list[dict]) -> str:
    a = atoms[0]
    if a.get("text"):
        return a["text"]
    if a["group"].startswith("truck:"):
        pages = ", ".join(str(n) for n in sorted({x["page"] for x in atoms}))
        return f"ไม่พบรถ {a['plate']} ในทะเบียนรถ (หน้า {pages} · {len(atoms)} บรรทัด)"
    if a["group"] == "fuel":
        pages = ", ".join(str(n) for n in sorted({x["page"] for x in atoms}))
        return f"น้ำมันเงินสด {len(atoms)} รายการ {_m(sum(x['amount'] for x in atoms))} บาท (หน้า {pages}) ไม่มีในหน้าน้ำมันเงินสด — ลงจากเอกสารนี้"
    return f"หน้า {a['page']}: อ่านไม่ชัด {len(atoms)} บรรทัด"


def _point(atoms: list[dict]) -> dict:
    return {"id": _hash(*sorted({a["key"] for a in atoms})), "text": _text(atoms), "page": atoms[0]["page"],
            "pages": sorted({a["page"] for a in atoms if a["page"]}), "keys": sorted({a["key"] for a in atoms})}


def build(preview: Optional[dict], cleared: Optional[dict] = None) -> dict:
    """{"open": [{id, text, page, pages, keys}], "cleared": [... + by, at], "info": [text]} of one file. cleared: {key: {"by", "at"}} (clears).
    Lines of one group that were cleared and new ones are two points: the new ones are asked about on their own."""
    cleared = cleared or {}
    atoms, info = _atoms(preview or {})
    groups: dict = {}
    for a in atoms:
        groups.setdefault((a["group"], a["key"] in cleared), []).append(a)
    out = {"open": [], "cleared": [], "info": info}
    for (_, is_cleared), mine in groups.items():
        p = _point(mine)
        if is_cleared:
            last = max((cleared[k] for k in p["keys"]), key=lambda c: str(c.get("at") or ""))
            out["cleared"].append({**p, "by": last.get("by") or "", "at": last.get("at")})
        else:
            out["open"].append(p)
    for k in ("open", "cleared"):
        out[k].sort(key=lambda p: p["page"] or 0)
    return out


def shown(points: dict) -> dict:
    """What the page gets: without the keys (the server works them out again when a point is cleared)."""
    return {**points, **{k: [{f: v for f, v in p.items() if f != "keys"} for p in points[k]] for k in ("open", "cleared")}}


def with_checks(preview: dict) -> dict:
    """The preview with its pages' ok / mismatch as the totals are judged now (page_checks[].status): a file read before a rule changed
    shows the same marks as one read today. A copy for showing; nothing is stored."""
    batch = preview.get("acc_docs_batch")
    if not isinstance(batch, dict) or not preview.get("page_checks"):
        return preview
    checked = acc_docs.page_totals(batch.get("pages") or [])
    bad = {g["page"] for g in acc_docs.cover_gaps(batch, checked) if g["how"] == "wrote"}
    parts = {c["page"]: abs(sum((c.get("parts") or {}).values()) - c["written_total"]) < 0.5 for c in batch.get("covers") or []}

    def status(c: dict):
        n = c.get("page")
        if n in checked:
            return checked[n]["status"]
        return ("ok" if parts[n] and n not in bad else "mismatch") if n in parts else c.get("status")
    return {**preview, "page_checks": [{**c, "status": status(c)} for c in preview["page_checks"]]}


# ------------------------------------------------------------------ database
def clears(file_ids: list) -> dict:
    """{file id: {key: {"by", "at"}}}. Nothing cleared when the table is not there or cannot be read: the points then all show."""
    out: dict = {}
    ids = [str(i) for i in file_ids if i]
    try:
        for i in range(0, len(ids), 100):
            for r in supabase.select_all(TABLE, {"select": "file_id,key,cleared_by,cleared_at", "file_id": f"in.({','.join(ids[i:i + 100])})", "order": "id.asc"}):
                out.setdefault(str(r["file_id"]), {})[r["key"]] = {"by": r.get("cleared_by") or "", "at": r.get("cleared_at")}
    except supabase.SupabaseError:
        logger.exception("inbox: cleared points")
    return out


def set_cleared(file_id: str, preview: dict, ids: list, clear: bool, who: str) -> dict:
    """Clear (or put back) the points with these ids; an id that is no longer one of the file's points is left alone. -> build()."""
    now = build(preview, clears([file_id]).get(str(file_id)))
    want = {str(i) for i in ids or []}
    mine = [p for p in now["open" if clear else "cleared"] if p["id"] in want]
    if mine and clear:                                 # cleared twice at once: the first one's name and time stay
        rows = {k: {"file_id": str(file_id), "key": k, "text": p["text"][:500], "cleared_by": (who or "")[:80]} for p in mine for k in p["keys"]}
        supabase.insert(TABLE, list(rows.values()), on_conflict="file_id,key", ignore_duplicates=True)
    elif mine:
        for k in [k for p in mine for k in p["keys"]]:
            supabase.delete(TABLE, {"file_id": f"eq.{file_id}", "key": f"eq.{k}"})
    return build(preview, clears([file_id]).get(str(file_id))) if mine else now
