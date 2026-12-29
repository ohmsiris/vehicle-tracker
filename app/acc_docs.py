"""
บัญชี › เอกสารเบิก: the mid-month / end-of-month expense documents of a branch, read page by page (needs schema_v42: acc_docs and
acc_entries.doc_id).

* Every page is kept as a row of acc_docs (what it is, the total written on it, the total of the lines read, ok / mismatch). A page
  whose lines add up to its written total needs no review; only mismatches come up.
* Every money line becomes one accrual entry (source = the feed, midmonth / endmonth), paid from cash: the expense account (or 1500
  employee advances for the mid-month advance lists, which are not a cost), with the truck on cash-fuel / tyre / repair lines.
* Memos and HR papers are filed with a one-line summary (no money).
* fuel_check: cash fuel per truck for a period against the km it drove (GPS where there is one, else the odometer readings), and
  against the office's typed fuel table.

The documents themselves are transcribed into data/acc_docs/<month>_<branch>.py (BATCH) and loaded with
scripts/import_acc_docs.py. build() is pure and unit-tested.

Two ways in (24 Nov 2026):
* the script: one batch per branch-month ("2026-10-saraburi"), both halves' files in it, page images rendered from the PDFs on disk.
* the drop box (app/inbox_ai.py): ONE dropped file = one half's papers, read by Claude page by page. Its batch key is
  "docs:<month>:<branch>:<mid|end>", so re-dropping that half replaces only that half; its page images come as bytes and are stored
  under the file (store_page_images), and import_batch(images=...) points each page at them. replace_docs lets the drop box take over
  the pages an older import of the same half wrote (the owner chooses that; otherwise the half would be counted twice).
"""
import json
import re
from datetime import date, timedelta
from typing import Optional

from app import supabase

KINDS = ("cover", "expense", "fuel", "fuel_table", "advance", "memo", "other")


class BadBatch(ValueError):
    pass


def norm_plate(s: str) -> str:
    return re.sub(r"[\s\-]", "", s or "")


def line_date(dm: str, month: str) -> date:
    """'26/9' in the batch of company month '2026-10' -> 2026-09-26 (the year of the month, or the year before for a December
    line in a January month)."""
    d, m = (int(x) for x in dm.split("/"))
    y, mm = (int(x) for x in month.split("-"))
    return date(y - 1 if m > mm + 1 else y, m, d)


def _list_name(title: Optional[str]) -> str:
    """A list's title without what changes from one of its pages to the next: its month, "หน้าที่ 2", "(หน้า 2/2)", "(ต่อ)", spaces."""
    t = re.sub(r"เดือน\s*[ก-๙.]+\s*\d{2,4}|\(?หน้า(?:ที่)?\s*\d+(?:\s*/\s*\d+)?\)?|\(ต่อ\)", "", title or "")
    return re.sub(r"\s+", "", t)


def page_totals(pages: list[dict]) -> dict:
    """Each money page's lines against the total written on it: {page: {"page", "kind", "title", "feed", "written", "read", "books",
    "status" ok / mismatch, "with", "books_used"}}. Pure; nothing about what is booked.

    A list over several pages may carry its total FORWARD: the total under a later page is the whole list's so far, whether the pages
    before it have a total of their own or not (owner, 29 Nov 2026: 93,000 + 39,000 = the 132,000 under page 7; 29 Dec 2026: 84,000
    under page 7, then 138,000 under page 8 whose own lines are 54,000). Such a page is right only when it adds up exactly; "with" =
    the earlier pages its total covers, whose own totals are then subtotals (cover_gaps never counts them twice).

    books: the lines with the bookkeeper's checked amount (opt["cf_amount"], น้ำมันเงินสด) where hers wins over a misread one. A page that
    is right only with her amounts is ok and says so ("books_used")."""
    out: dict = {}
    lists: list[dict] = []                                      # {"kind", "name", "pages": [the page records so far]}
    for p in pages:
        lines = p.get("lines") or []
        read = round(sum(round(float(ln[2]), 2) for ln in lines), 2)
        books = round(sum(round(float((ln[5] or {}).get("cf_amount") or ln[2]), 2) for ln in lines), 2)
        w = p.get("written_total")
        rec = {"page": p["page"], "kind": p["kind"], "title": p.get("title"), "feed": p.get("feed"), "written": None if w is None else float(w),
               "read": read, "books": books, "status": "ok", "with": [], "books_used": False}
        name = _list_name(p.get("title"))
        same = lambda a, b: a == b or (len(min(a, b, key=len)) >= 8 and (a.startswith(b) or b.startswith(a)))      # noqa: E731
        lst = next((x for x in reversed(lists) if x["kind"] == p["kind"] and same(x["name"], name)), None)
        if lst is None:
            lst = {"kind": p["kind"], "name": name, "pages": []}
            lists.append(lst)
        if w is not None and abs(read - w) >= 0.5:
            rec["status"] = "mismatch"
            for field in ("read", "books"):                     # as read first; her amounts only when the paper does not add up as read
                before, n = 0.0, None
                if abs(rec[field] - w) < 0.5:
                    n = 0
                else:
                    for i, q in enumerate(reversed(lst["pages"]), 1):
                        before = round(before + q[field], 2)
                        if abs(before + rec[field] - w) < 0.5:
                            n = i
                            break
                if n is not None:
                    rec.update(status="ok", books_used=field == "books", **{"with": [q["page"] for q in lst["pages"][len(lst["pages"]) - n:]]})
                    break
        lst["pages"].append(rec)
        out[p["page"]] = rec
    return out


def cover_gaps(batch: dict, checked: dict) -> list[dict]:
    """The cover's parts that are not the pages of that kind: [{"page" (the cover's), "kind", "how", "pages", "cover"}]. how "wrote":
    the totals written on the pages do not add up to the part; "read": they do, but a page's lines do not. A subtotal carried into a
    later page's total is counted once."""
    carried = {n for r in checked.values() for n in r["with"]}
    out = []
    for c in batch.get("covers") or []:
        for kind, want in (c.get("parts") or {}).items():
            mine = [r for r in checked.values() if r["feed"] == c.get("feed") and r["kind"] == kind]
            wrote = round(sum(r["written"] or 0 for r in mine if r["page"] not in carried), 2)
            read, books = (round(sum(r[f] for r in mine), 2) for f in ("read", "books"))
            if abs(wrote - want) >= 0.5:
                out.append({"page": c["page"], "kind": kind, "how": "wrote", "pages": wrote, "cover": float(want)})
            elif abs(read - want) >= 0.5 and abs(books - want) >= 0.5:
                out.append({"page": c["page"], "kind": kind, "how": "read", "pages": read, "cover": float(want)})
    return out


def build(batch: dict, vehicles: list[dict]) -> dict:
    """The rows to write for one batch: {docs: [...], entries: [...], problems: [...]}. Each entry carries `doc_page` to link it
    to its doc after insert. A page whose lines do not add up to its written total is a 'mismatch' (kept, flagged)."""
    month, branch, name = batch["month"], batch["branch"], batch["batch"]
    by_id = {v["id"]: v for v in vehicles if v.get("id")}
    by_plate = {norm_plate(v["plate_number"]): v for v in vehicles if v.get("plate_number")}
    by_number = {}
    for v in vehicles:
        if v.get("vehicle_number") and (v["vehicle_number"] not in by_number or v.get("branch") == branch):
            by_number[v["vehicle_number"]] = v
    y, m = (int(x) for x in month.split("-"))
    pm_y, pm = (y - 1, 12) if m == 1 else (y, m - 1)
    month_from, month_to = date(pm_y, pm, 26), date(y, m, 25)
    docs, entries, problems = [], [], []
    seen_pages = set()

    def doc(p: dict, kind: str, **extra) -> dict:
        if p["page"] in seen_pages:
            raise BadBatch(f"page {p['page']} twice")
        seen_pages.add(p["page"])
        if kind not in KINDS:
            raise BadBatch(f"kind {kind}")
        return {"batch": name, "feed": p.get("feed"), "branch": branch, "file_name": batch["files"].get(p.get("file"), p.get("file")),
                "page": p["page"], "kind": kind, "title": p.get("title"), "written_total": p.get("written_total"),
                "note": p.get("note"), "summary": p.get("summary"), "person": p.get("person"), **extra}

    checked = page_totals(batch["pages"])
    for p in batch["pages"]:
        if p["kind"] not in ("expense", "fuel", "advance"):
            raise BadBatch(f"page {p['page']}: kind {p['kind']}")
        total = 0.0
        dates = []
        for i, (dm, text, amount, account, party, opt) in enumerate(p["lines"], 1):
            d = line_date(dm, month)
            dates.append(d)
            amount = round(float(amount), 2)
            if amount <= 0:
                raise BadBatch(f"page {p['page']} line {i}: amount")
            total += amount
            if opt.get("skip"):          # counted in the page total, not booked (e.g. fuel the bookkeeper already has on the cash-fuel page)
                continue
            v = None
            if opt.get("vid"):           # the truck the owner picked on ตรวจเอกสารก่อนลงบัญชี (28 Nov 2026): its id decides
                v = by_id.get(opt["vid"])
            if not v and opt.get("v"):
                v = by_plate.get(norm_plate(opt["v"])) or by_number.get(str(opt["v"]))
                if not v:
                    problems.append(f"หน้า {p['page']} บรรทัด {i}: ไม่พบรถ {opt['v']}")
            line_branch = opt.get("branch") or (v or {}).get("branch") or branch
            credit = "1100"
            entries.append({"doc_page": p["page"], "entry_date": d.isoformat(), "branch": line_branch, "source": p["feed"],
                            "source_id": f"{name}:p{p['page']}:l{i}", "party": party, "description": text + (f" — {opt['note']}" if opt.get("note") else ""),
                            "doc_type": "petty_cash", "doc_no": f"หน้า {p['file_page']}",
                            "lines": [{"account": account, "debit": amount, "credit": 0.0, "branch": line_branch, "vehicle_id": (v or {}).get("id"), "memo": opt.get("note")},
                                      {"account": credit, "debit": 0.0, "credit": amount, "branch": line_branch, "vehicle_id": None, "memo": None}]})
        total = round(total, 2)
        status = checked[p["page"]]["status"]
        if status == "mismatch":
            problems.append(f"หน้า {p['page']} ({p['title']}): อ่านได้ {total:,.0f} เขียนไว้ {p['written_total']:,.0f}")
        docs.append(doc(p, p["kind"], read_total=total, status=status, date_from=min(dates).isoformat(), date_to=max(dates).isoformat()))

    gaps = cover_gaps(batch, checked)
    for c in batch.get("covers", []):
        parts = c.get("parts", {})
        status = "ok" if abs(sum(parts.values()) - c["written_total"]) < 0.5 else "mismatch"
        for g in (g for g in gaps if g["page"] == c["page"]):       # each part must equal the pages of that kind in the same feed
            if g["how"] == "wrote":
                status = "mismatch"
                problems.append(f"ปก {c['title']}: {g['kind']} หน้าต่างๆ เขียนรวม {g['pages']:,.0f} ปกเขียน {g['cover']:,.0f}")
            else:
                problems.append(f"ปก {c['title']}: {g['kind']} อ่านได้ {g['pages']:,.0f} ปกเขียน {g['cover']:,.0f} (มีหน้าที่อ่านไม่ตรง)")
        docs.append(doc(c, "cover", read_total=round(sum(parts.values()), 2), status=status, date_from=c["from"], date_to=c["to"],
                        summary=json.dumps(parts, ensure_ascii=False)))

    ft = batch.get("fuel_table")
    if ft:
        s = sum(ft["by_truck"].values())
        docs.append(doc(ft, "fuel_table", read_total=s, status="ok" if abs(s - ft["written_total"]) < 0.5 else "mismatch",
                        date_from=month_from.isoformat(), date_to=month_to.isoformat(), summary=json.dumps(ft["by_truck"], ensure_ascii=False)))
    for mm in batch.get("memos", []):
        docs.append(doc(mm, mm.get("kind", "memo"), status="ok", date_from=month_from.isoformat(), date_to=month_to.isoformat()))
    return {"docs": docs, "entries": entries, "problems": problems}


def image_path(batch: str, page: int) -> str:
    return f"accdocs/{batch}/p{page}.jpg"


def import_batch(batch: dict, force: bool = False, images: Optional[dict] = None, replace_docs: Optional[list] = None) -> dict:
    """Write one batch, replacing what an earlier import of the same batch wrote (its docs cascade to their entries). Refuses when
    someone already fixed lines on the review screen (they would be lost) unless force.

    images: {page: storage path} of page images already stored (the drop box stores them from bytes, store_page_images); without
    it every page points at image_path(batch, page), where the script's --images puts them.
    replace_docs: [{"batch": "2026-10-saraburi", "pages": [1, 2, ...]}] -- pages of OTHER batches this one takes over (the same half
    imported earlier by the script). They are removed with their entries before the insert, so the half is never in the books twice."""
    from app.accounting import _insert_entries, _require
    _require()
    if not force and supabase.select("acc_docs", {"select": "page", "batch": f"eq.{batch['batch']}", "edited_at": "not.is.null", "limit": "1"}):
        raise BadBatch("มีหน้าที่แก้บนหน้าตรวจแล้ว — นำเข้าใหม่จะทับที่แก้ (ใช้ --force ถ้าตั้งใจ)")
    vehicles = supabase.select_all("vehicles", {"select": "id,vehicle_number,plate_number,branch", "order": "id.asc"})
    out = build(batch, vehicles)
    paths = {int(k): v for k, v in images.items()} if images is not None else None       # keys come back as text from jsonb
    for d in out["docs"]:
        d["image_path"] = paths.get(d["page"]) if paths is not None else image_path(batch["batch"], d["page"])
    for old in replace_docs or []:
        remove_pages(old["batch"], old.get("pages"))
    remove_batch(batch["batch"])
    cols = sorted({k for d in out["docs"] for k in d})
    rows = supabase.insert("acc_docs", [{k: d.get(k) for k in cols} for d in out["docs"]])
    ids = {r["page"]: r["id"] for r in rows}
    for e in out["entries"]:
        e["doc_id"] = ids[e.pop("doc_page")]
    _insert_entries(out["entries"])
    hr = 0
    if batch.get("hr"):
        from app import hr_suggest
        try:
            hr = hr_suggest.sync_batch(batch["batch"], batch["hr"])
        except supabase.SupabaseError:          # schema_v52 not applied yet: the books still import
            pass
    return {"docs": len(rows), "entries": len(out["entries"]), "problems": out["problems"], "hr_suggestions": hr}


def remove_batch(name: str) -> None:
    """Everything one batch wrote: its docs (their entries cascade) and any entry of the batch left without a doc."""
    supabase.delete("acc_docs", {"batch": f"eq.{name}"})
    supabase.delete("acc_entries", {"source_id": f"like.{name}:*"})


def remove_pages(name: str, pages: Optional[list] = None) -> None:
    """Some pages of a batch (all of it when pages is None) with their entries."""
    if pages is None:
        remove_batch(name)
        return
    for i in range(0, len(pages), 100):
        chunk = [int(p) for p in pages[i:i + 100]]
        supabase.delete("acc_docs", {"batch": f"eq.{name}", "page": f"in.({','.join(str(p) for p in chunk)})"})
        for p in chunk:
            supabase.delete("acc_entries", {"source_id": f"like.{name}:p{p}:*"})


def store_page_images(prefix: str, images: dict) -> dict:
    """Page images given as BYTES ({page: jpeg}) -> stored in the private bucket under accdocs/<prefix>/p<page>.jpg, where the review
    screen finds them once import_batch(images=...) points the pages there. Returns {page: path}. (The script renders its pages from
    PDFs on disk instead: upload_images.)"""
    out = {}
    for page, jpeg in sorted(images.items()):
        path = f"accdocs/{prefix}/p{int(page)}.jpg"
        supabase.storage_upload(path, jpeg, "image/jpeg", upsert=True, bucket=supabase.PRIVATE_BUCKET)
        out[int(page)] = path
    return out


# ------------------------------------------------------------------ fuel per truck against km
def km_rate(readings: list[dict], start: date, end: date) -> tuple[Optional[float], Optional[str]]:
    """km a day for one truck around [start, end]: GPS periods that overlap it first, else the odometer readings nearest to it."""
    km = days = 0
    for r in readings:
        if r.get("kind") != "gps" or not r.get("start_date") or not r.get("end_date"):
            continue
        s, e = date.fromisoformat(r["start_date"]), date.fromisoformat(r["end_date"])
        if e >= start - timedelta(days=30) and s <= end + timedelta(days=30):
            km += r["km"]
            days += (e - s).days + 1
    if days >= 7:
        return km / days, "GPS"
    pts = sorted((date.fromisoformat(r["end_date"]), r["km"]) for r in readings if r.get("kind") == "odometer" and r.get("end_date") and r.get("km"))
    near = [p for p in pts if start - timedelta(days=150) <= p[0] <= end + timedelta(days=60)]
    if len(near) >= 2 and (near[-1][0] - near[0][0]).days >= 14 and near[-1][1] > near[0][1]:
        return (near[-1][1] - near[0][1]) / (near[-1][0] - near[0][0]).days, "เลขไมล์"
    return None, None


def fuel_check(start: date, end: date, branch: str = "") -> dict:
    """Cash fuel (6130) per truck in [start, end], baht per km, and the office's typed table beside the handwritten lists."""
    entries = {e["id"]: e for e in supabase.select_all("acc_entries", {"select": "id,entry_date,source_id", "entry_date": f"gte.{start.isoformat()}",
                                                                        "and": f"(entry_date.lte.{end.isoformat()})", "order": "id.asc"})}
    ids = list(entries)
    lines = []
    for i in range(0, len(ids), 100):
        params = {"select": "entry_id,account,debit,vehicle_id,branch", "account": "in.(6120,6130)", "entry_id": f"in.({','.join(ids[i:i + 100])})", "order": "id.asc"}
        if branch:
            params["branch"] = f"eq.{branch}"
        lines += supabase.select_all("acc_lines", params)
    if not lines:
        return {"trucks": [], "no_truck": 0, "table": None}
    vehicles = {v["id"]: v for v in supabase.select_all("vehicles", {"select": "id,vehicle_number,plate_number,branch", "order": "id.asc"})}
    per: dict = {}
    no_truck = 0.0
    for ln in lines:
        if not ln.get("vehicle_id"):
            no_truck += float(ln["debit"])
            continue
        t = per.setdefault(ln["vehicle_id"], {"baht": 0.0, "cash": 0.0, "card": 0.0, "fills": 0})
        t["baht"] += float(ln["debit"])
        t["card" if ln["account"] == "6120" else "cash"] += float(ln["debit"])
        t["fills"] += ln["account"] == "6130"
    has_card = any(t["card"] for t in per.values())
    readings = supabase.select_all("km_readings", {"select": "vehicle_id,kind,start_date,end_date,km", "vehicle_id": f"in.({','.join(per)})", "order": "id.asc"})
    days = (end - start).days + 1
    out = []
    for vid, t in per.items():
        v = vehicles.get(vid, {})
        rate, src = km_rate([r for r in readings if r["vehicle_id"] == vid], start, end)
        km = round(rate * days) if rate else None
        out.append({"vehicle_id": vid, "number": v.get("vehicle_number"), "plate": v.get("plate_number"), "branch": v.get("branch"),
                    "baht": round(t["baht"], 2), "cash": round(t["cash"], 2), "card": round(t["card"], 2), "fills": t["fills"], "km": km, "km_source": src, "baht_per_km": round(t["baht"] / km, 2) if km else None})
    known = sorted(x["baht_per_km"] for x in out if x["baht_per_km"])
    median = known[len(known) // 2] if known else None
    for x in out:
        x["high"] = bool(has_card and median and x["baht_per_km"] and x["baht_per_km"] > median * 2)
    out.sort(key=lambda x: -x["baht"])
    table = None
    docs = supabase.select_all("acc_docs", {"select": "summary,written_total,title", "kind": "eq.fuel_table", "date_from": f"lte.{end.isoformat()}",
                                            "date_to": f"gte.{start.isoformat()}", "order": "page.asc"})
    if docs:
        typed = json.loads(docs[0]["summary"] or "{}")
        table = {"title": docs[0]["title"], "total": docs[0]["written_total"], "by_truck": typed}
        for x in out:
            x["typed"] = typed.get(str(x["number"]))
            x["typed_diff"] = round(x["cash"] - (x["typed"] or 0), 2)
    return {"trucks": out, "no_truck": round(no_truck, 2), "median_baht_per_km": median, "has_card": has_card, "table": table, "days": days}


def docs_for(start: date, end: date, branch: str = "") -> list[dict]:
    params = {"select": "id,batch,feed,branch,file_name,page,kind,title,date_from,date_to,written_total,read_total,status,note,summary,person",
              "date_from": f"lte.{end.isoformat()}", "date_to": f"gte.{start.isoformat()}", "order": "batch.asc,page.asc"}
    if branch:
        params["branch"] = f"eq.{branch}"
    return supabase.select_all("acc_docs", params)


def mark_checked(doc_id: str) -> None:
    supabase.update("acc_docs", {"id": f"eq.{doc_id}"}, {"status": "checked"})


# ------------------------------------------------------------------ the review screen: scan beside the lines read from it
def upload_images(batch: dict, pdfs: dict, dpi: int = 140) -> int:
    """Render every page the batch uses from its PDFs ({file key: path}) and store it (JPEG) where the review screen finds it."""
    import pymupdf
    opened = {k: pymupdf.open(p) for k, p in pdfs.items()}
    items = list(batch.get("covers", [])) + list(batch["pages"]) + list(batch.get("memos", [])) + ([batch["fuel_table"]] if batch.get("fuel_table") else [])
    n = 0
    for it in items:
        doc = opened.get(it.get("file"))
        if not doc or not it.get("file_page"):
            continue
        pix = doc[it["file_page"] - 1].get_pixmap(dpi=dpi)
        supabase.storage_upload(image_path(batch["batch"], it["page"]), pix.tobytes("jpeg", jpg_quality=72), "image/jpeg", upsert=True,
                                bucket=supabase.PRIVATE_BUCKET)          # never the public bucket: these names can be guessed
        n += 1
    return n


def _doc(doc_id: str) -> dict:
    rows = supabase.select("acc_docs", {"select": "*", "id": f"eq.{doc_id}", "limit": "1"})
    if not rows:
        raise BadBatch("ไม่พบเอกสารนี้")
    return rows[0]


def doc_image(doc_id: str) -> bytes:
    d = _doc(doc_id)
    if not d.get("image_path"):
        raise BadBatch("เอกสารนี้ไม่มีรูป")
    return supabase.storage_download_private(d["image_path"])


def _line_no(source_id: str) -> int:
    m = re.search(r":l(\d+)$", source_id or "")
    return int(m.group(1)) if m else 10_000


def doc_detail(doc_id: str) -> dict:
    """One page for the review screen: what it says on paper, the lines read from it (editable), the accounts and trucks to pick."""
    d = _doc(doc_id)
    entries = supabase.select_all("acc_entries", {"select": "id,entry_date,branch,party,description,source_id", "doc_id": f"eq.{doc_id}", "order": "id.asc"})
    by_entry: dict = {}
    if entries:
        for ln in supabase.select_all("acc_lines", {"select": "entry_id,account,debit,vehicle_id", "entry_id": f"in.({','.join(e['id'] for e in entries)})", "order": "id.asc"}):
            if float(ln["debit"] or 0) > 0:
                by_entry[ln["entry_id"]] = ln
    out = []
    for e in sorted(entries, key=lambda e: (_line_no(e.get("source_id")), e.get("source_id") or "")):
        c = by_entry.get(e["id"], {})
        out.append({"id": e["id"], "date": e["entry_date"], "description": e["description"], "party": e["party"], "branch": e["branch"],
                    "account": c.get("account"), "amount": float(c.get("debit") or 0), "vehicle_id": c.get("vehicle_id")})
    accounts = supabase.select_all("acc_accounts", {"select": "code,name_th,kind", "active": "eq.true", "order": "sort_order.asc"})
    vehicles = supabase.select_all("vehicles", {"select": "id,vehicle_number,plate_number,branch", "order": "vehicle_number.asc"})
    keep = ("id", "batch", "page", "kind", "title", "file_name", "written_total", "read_total", "status", "note", "summary", "person")
    return {"doc": {k: d.get(k) for k in keep} | {"has_image": bool(d.get("image_path"))},
            "lines": out, "accounts": [a for a in accounts if a["kind"] in ("cogs", "expense", "income") or a["code"] == "1500"],
            "vehicles": vehicles}


def _recount(doc_id: str) -> dict:
    d = _doc(doc_id)
    entries = supabase.select_all("acc_entries", {"select": "id", "doc_id": f"eq.{doc_id}", "order": "id.asc"})
    total = 0.0
    if entries:
        for ln in supabase.select_all("acc_lines", {"select": "debit", "entry_id": f"in.({','.join(e['id'] for e in entries)})", "order": "id.asc"}):
            total += float(ln["debit"] or 0)
    total = round(total, 2)
    ok = d.get("written_total") is None or abs(total - float(d["written_total"])) < 0.5
    values = {"read_total": total, "status": "ok" if ok else "mismatch", "edited_at": date.today().isoformat()}
    supabase.update("acc_docs", {"id": f"eq.{doc_id}"}, values)
    return values


def clean_change(ch: dict, accounts: dict, vehicles: dict, doc_branch: str) -> dict:
    """One fixed / new line from the review screen -> {date, description, amount, account, vehicle_id, branch, lines}."""
    try:
        amount = round(float(str(ch.get("amount") or "").replace(",", "")), 2)
        when = date.fromisoformat(str(ch.get("date") or "")[:10])
    except ValueError:
        raise BadBatch("ใส่วันที่และจำนวนเงินให้ถูก")
    if amount <= 0:
        raise BadBatch("จำนวนเงินต้องมากกว่า 0")
    acc = str(ch.get("account") or "")
    if acc not in accounts or (accounts[acc]["kind"] not in ("cogs", "expense", "income") and acc != "1500"):
        raise BadBatch("เลือกหมวดบัญชี")
    vid = ch.get("vehicle_id") or None
    if vid and vid not in vehicles:
        raise BadBatch("ไม่พบรถ")
    branch = (vehicles.get(vid) or {}).get("branch") or ch.get("branch") or doc_branch
    return {"date": when.isoformat(), "description": (str(ch.get("description") or "").strip() or "—")[:300], "branch": branch,
            "lines": [{"account": acc, "debit": amount, "credit": 0.0, "branch": branch, "vehicle_id": vid, "memo": None},
                      {"account": "1100", "debit": 0.0, "credit": amount, "branch": branch, "vehicle_id": None, "memo": None}]}


def save_lines(doc_id: str, changes: list) -> dict:
    """The owner's fixes from the review screen: each {id?, date, description, amount, account, vehicle_id, delete?}. A line without
    id is new. Lines are rewritten as cash-paid entries like the import; the page total is re-checked."""
    import uuid
    from app.accounting import _insert_entries
    d = _doc(doc_id)
    accounts = {a["code"]: a for a in supabase.select_all("acc_accounts", {"select": "code,kind", "order": "code.asc"})}
    vehicles = {v["id"]: v for v in supabase.select_all("vehicles", {"select": "id,branch", "order": "id.asc"})}
    for ch in changes:
        if ch.get("delete"):
            if ch.get("id"):
                supabase.delete("acc_entries", {"id": f"eq.{ch['id']}", "doc_id": f"eq.{doc_id}"})
            continue
        c = clean_change(ch, accounts, vehicles, d.get("branch"))
        if ch.get("id"):
            if not supabase.select("acc_entries", {"select": "id", "id": f"eq.{ch['id']}", "doc_id": f"eq.{doc_id}", "limit": "1"}):
                raise BadBatch("ไม่พบบรรทัดนี้")
            supabase.update("acc_entries", {"id": f"eq.{ch['id']}"}, {"entry_date": c["date"], "branch": c["branch"], "description": c["description"]})
            supabase.delete("acc_lines", {"entry_id": f"eq.{ch['id']}"})
            supabase.insert("acc_lines", [{**ln, "entry_id": ch["id"], "machine_id": None} for ln in c["lines"]])
        else:
            _insert_entries([{"entry_date": c["date"], "branch": c["branch"], "source": d.get("feed") or "manual",
                              "source_id": f"{d['batch']}:p{d['page']}:x{uuid.uuid4().hex[:8]}", "party": "เพิ่มตอนตรวจ",
                              "description": c["description"], "doc_type": "petty_cash", "doc_no": None, "doc_id": doc_id, "lines": c["lines"]}])
    return _recount(doc_id)
