"""
บัญชี › กล่องรับไฟล์: the month's papers as a board (owner, 29 Dec 2026, on the mockup: "But i prefer A build it").

One line per paper, สระบุรี and แก่งคอย side by side, each cell one of:
  ok       in the books (entries, total, the dropped file it came from)
  wait     a dropped file is read but not booked yet / the app books it itself, not yet (ยอดขายรถสาย before the 25th is typed)
  bad      not in yet
  half     a Bangchak station file that covers only one half of the month (accounting.half_gap)
  partial  ยอดขายรถสาย booked with a route that has no figure at all
  opt      not in, and only expected "if used" (ค่าน้ำประปา)
  none     the owner said ไม่มีงวดนี้
A paper one branch never has is no cell at all ("–"). Nothing is a combined row any more: น้ำมันบัตร is PT and each Bangchak
station on its own line, เงินเดือน each pay sheet, so a tick is always one paper (the early green tick of ธ.ค. 2569 was PT alone).

เงินเดือน (owner, 29 Dec 2026: "เงินเดือน from hq not needed anymore looks like im the one doing from now on"): from
accounting.PAY_PAGE_FROM the three sheets come from his own pay page (acc_app_payroll books each exported form under the key HQ's
PDF used), so they sit under จากคุณ and nothing waits for a file from HQ. Earlier months stay under จาก HQ.

A cell of the branches' own papers is WHOSE paper it is (accounting.entry_parts), with every line booked under it in the period;
lines of another month's papers dated in this one are in the amount but do not tick the cell (they are said in "stray").
build() is pure: accounting.report hands it the period's figures for BOTH branches, whatever branch the page shows.
"""
from __future__ import annotations

from typing import Optional

from app import accounting as ac

GROUPS = [("you", "จากคุณ"), ("hq", "จาก HQ"), ("program", "โปรแกรมลงเอง")]
SRB = ac.BRANCHES[0]
CASH_FUEL = "cashfuel"                       # the key of the bookkeeper's cash fuel in "prog"


def batch_part(feed: str, key: str, branch: Optional[str]) -> Optional[str]:
    """The paper of its row a dropped file's batch is: "fuel:pt:<month>" -> pt, "fuel:bangchak:<month>:<station>" -> the station,
    "payroll:<month>:<group>" -> the pay sheet; for the branches' own papers the batch's branch."""
    seg = str(key or "").split(":")
    if feed == "fuel_card":
        return "pt" if seg[1:2] == ["pt"] else seg[3] if len(seg) > 3 else None
    if feed == "hq_salary":
        return seg[2] if len(seg) > 2 else None
    return branch


def _spec(month: str, half: Optional[int]) -> list[dict]:
    """The lines of the board, in order. where: "branches" = a cell per branch, "both" = one cell across (nobody told the app
    whose it is), or the one branch that has this paper."""
    pay_group = "you" if month >= ac.PAY_PAGE_FROM else "hq"
    rows = [
        {"group": "you", "feed": "midmonth", "name": "เอกสารเบิกกลางเดือน", "where": "branches"},
        {"group": "you", "feed": "endmonth", "name": "เอกสารเบิกสิ้นเดือน", "where": "branches"},
        {"group": "you", "feed": "electricity", "name": "ค่าไฟฟ้า (PEA)", "where": "branches"},
        {"group": "you", "feed": "water_irrigation", "name": "ค่าน้ำชลประทาน", "where": "both"},
        {"group": "you", "feed": "water_city", "name": "ค่าน้ำประปา", "note": "ถ้าใช้", "where": "both", "optional": True},
        *[{"group": "you", "feed": "fuel_card", "part": k, "name": "น้ำมันบัตร", "sub": label, "where": b}
          for k, label, b, since in ac.FEED_PARTS["fuel_card"] if not (since and month < since)],
        {"group": "you", "feed": "fuel_card", "part": "", "name": "น้ำมันบัตร", "sub": "ใส่เอง", "where": "both", "loose": True},
        {"group": "you", "feed": "sales_program", "name": "ยอดขายหน้าโรง", "note": "โปรแกรมขาย", "where": "branches"},
        {"group": "hq", "feed": "hq_cheques", "name": "เช็คจาก HQ", "note": "เกลือ เคมี ถุง", "where": "branches"},
        *[{"group": pay_group, "feed": "hq_salary", "part": k, "name": "เงินเดือน", "sub": label, "where": b,
           **({"pay_page": True} if pay_group == "you" else {})} for k, label, b, _ in ac.FEED_PARTS["hq_salary"]],
        {"group": pay_group, "feed": "hq_salary", "part": "", "name": "เงินเดือน", "sub": "ใส่เอง", "where": "both", "loose": True},
        {"group": "program", "feed": "truck_bill", "name": "บิลซ่อมรถ", "where": "branches", "prog": "truck_bill"},
        {"group": "program", "feed": "purchase", "name": "บิลซื้อของโรงงาน", "where": "branches", "prog": "purchase"},
        {"group": "program", "feed": "route_sales", "name": "ยอดขายรถสาย", "where": SRB, "prog": "driver_sales"},
        {"group": "program", "feed": None, "name": "น้ำมันเงินสด", "note": "พนักงานบัญชีติ๊กแล้ว", "where": "branches", "prog": CASH_FUEL},
    ]
    return [r for r in rows if not (half and r["feed"] and ac.FEED_BY_KEY[r["feed"]]["half"] and ac.FEED_BY_KEY[r["feed"]]["half"] != half)]


def build(month: str, half: Optional[int], papers: dict, strays: dict, loose: dict, prog: dict, files: list[dict], marks: dict,
          route: Optional[dict] = None, missing_amount: int = 0) -> dict:
    """papers = accounting.part_counts of both branches' entries: {feed: {part or branch: (entries, total)}} (this month's papers);
    strays = the same for lines of ANOTHER month's mid / end-of-month papers dated in this period; loose = {feed: (entries, total)}
    of entries that are none of their row's papers (typed with "+ ใส่" for card fuel / pay; every entry of the water rows);
    prog = {(source or "cashfuel", branch): (entries, total)} by the branch that carries the cost; files = inbox.file_batches();
    marks = {(feed or "feed:part", branch or "all"): status}; route = acc_route_sales.checklist().
    -> {counts: {ok, wait, bad}, groups: [{key, th, rows: [{name, sub, note, feed, cells: {สระบุรี, แก่งคอย} | both}]}]}."""
    route = route or {}
    counts = {"ok": 0, "wait": 0, "bad": 0}

    def cell(row: dict, branch: Optional[str]) -> Optional[dict]:
        feed, part = row["feed"], row.get("part")
        if row.get("prog"):                                   # the app books it itself, by the branch that carries the cost
            n, total = prog.get((row["prog"], branch), (0, 0.0))
            if feed == "route_sales":
                state = ("partial" if route.get("partial") else "ok") if n else "wait"
                return {"state": state, "entries": n, "total": round(total, 2), "note": route.get("note"), "rebook": bool(route.get("rebook")),
                        "pending": not n}
            return {"state": "ok", "entries": n, "total": round(total, 2)} if n else None
        f = ac.FEED_BY_KEY[feed]
        if row.get("loose"):
            n, total = loose.get(feed, (0, 0.0))
            return {"state": "ok", "entries": n, "total": round(total, 2)} if n else None
        key = part if part is not None else branch            # the paper: a part of the row, else the branch's own paper
        mark_feed, mark_branch = (f"{feed}:{part}" if part else feed), (branch or "all")
        if row["where"] == "both":
            n, total = loose.get(feed, (0, 0.0))
            sn = 0
            mine = [x for x in files if x["feed"] == feed]
        else:
            n, total = papers.get(feed, {}).get(key, (0, 0.0))
            sn, st = strays.get(feed, {}).get(key, (0, 0.0))
            total += st
            mine = [x for x in files if x["feed"] == feed and batch_part(feed, x["key"], x.get("branch")) == key]
        there = (key in papers.get(feed, {})) if row["where"] != "both" else bool(n)
        gap = None
        if feed == "fuel_card" and part and part != "pt" and there:
            span = next(((x["lo"], x["hi"]) for x in mine if x["booked"] and x.get("lo") and x.get("hi")), None)
            gap = ac.half_gap(month, *span) if span else None
        mark = marks.get((mark_feed, mark_branch))
        booked = [x for x in mine if x["booked"]]
        state = ("half" if gap else "ok") if there else "none" if mark == "none" \
            else "wait" if any(not x["booked"] for x in mine) else "opt" if row.get("optional") else "bad"
        shown: list = []
        for x in (mine if state != "ok" else booked or mine):
            if not any(s["id"] == x["id"] for s in shown):
                shown.append({"id": x["id"], "file_name": x["file_name"], "booked": x["booked"]})
        return {"state": state, "entries": n + sn, "total": round(total, 2), "note": gap, "stray": sn, "files": shown,
                "waiting": sum(1 for x in mine if not x["booked"]) if state == "ok" else 0,
                "mark_feed": mark_feed, "mark_branch": mark_branch, "account": f["account"],
                "add": None if row.get("pay_page") else feed, "pay_page": bool(row.get("pay_page"))}

    groups = {k: {"key": k, "th": th, "rows": []} for k, th in GROUPS}
    for row in _spec(month, half):
        out = {"name": row["name"], "sub": row.get("sub"), "note": row.get("note"), "feed": row["feed"]}
        if row["feed"] == "truck_bill" and missing_amount:
            out["note"] = f"บิล {missing_amount} ใบไม่มียอดเงิน ไม่ได้นับ"
        if row["where"] == "both":
            c = cell(row, None)
            if c is None and row.get("loose"):
                continue
            out["both"] = c
            cells = [c]
        else:
            cells = [cell(row, b) if row["where"] in ("branches", b) else None for b in ac.BRANCHES]
            if row.get("prog") == CASH_FUEL and not any(cells):
                continue
            out["cells"] = dict(zip(ac.BRANCHES, cells))
        for c in cells:
            if c:
                k = {"ok": "ok", "wait": "wait", "bad": "bad", "half": "bad", "partial": "bad"}.get(c["state"])
                if k:
                    counts[k] += 1
        groups[row["group"]]["rows"].append(out)
    return {"month": month, "counts": counts, "groups": [g for g in groups.values() if g["rows"]]}
