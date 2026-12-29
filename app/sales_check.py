"""ยอดขายรายวัน: which typed days look mistyped (owner, 29 Dec 2026: "the program should warn my bk isnt the neatest"). A warning only: it
never blocks a save, never changes a figure, and pay does not read it.

THE CHECK: the money of a day must fit the bags of the same day. What one bag of each product brings this driver is learned from his own
days (each has his own shops and prices), in a way a few wrong days cannot pull off course (least absolute error, not least squares). On the
1,861 days typed from 26/10 to 25/12/2026 a driver's day is usually within 10-50 baht of that, and about 2 days in 100 are flagged. It
catches a slipped digit in the money (339 for 3,390) and in the bags alike. A small or a big day whose bags agree is
not flagged. A day with only one of the two typed is."""
from statistics import median
from typing import Optional

from app.route_sales import KEYS

# what a bag brings roughly, over all drivers: only a gentle pull, for a product he rarely sells and for a driver with few days yet
START = {"zong": 135.0, "kak": 60.0, "lod": 35.0, "lek": 38.0, "pack": 110.0, "mo": 38.0}
PULL = 0.02
ENOUGH = 10                   # days needed before his own prices are trusted
GROSS_LOW, GROSS_HIGH = 0.6, 1.6                      # baht per bag against his middle day: outside this a day teaches nothing
OFF_BAHT, OFF_PART, OFF_USUAL = 300.0, 0.08, 5        # flagged when off by more than ALL of: 300 baht, 8%, 5 times his ordinary difference
OFF_PART_NEW = 0.30           # a driver with few days: only a gross slip


def _qty(row: dict) -> dict:
    out = {}
    for k in KEYS:
        n = float((row.get("qty") or {}).get(k) or 0)
        if n:
            out[k] = n
    return out


def _solve(a: list, b: list) -> list:
    n = len(b)
    m = [r[:] + [v] for r, v in zip(a, b)]
    for i in range(n):
        p = max(range(i, n), key=lambda r: abs(m[r][i]))
        m[i], m[p] = m[p], m[i]
        for r in range(i + 1, n):
            f = m[r][i] / m[i][i]
            if f:
                for c in range(i, n + 1):
                    m[r][c] -= f * m[i][c]
    x = [0.0] * n
    for i in reversed(range(n)):
        x[i] = (m[i][n] - sum(m[i][c] * x[c] for c in range(i + 1, n))) / m[i][i]
    return x


def learn(rows: list[dict]) -> dict:
    """One driver's typed days -> what the check needs: {prices, slack (baht), part}. The
    spare's days are not his and are left out. The page gets the same dict and judges a row as it is typed (driverdays.js ddJudge)."""
    days = [(q, float(r["money"])) for r in rows if not r.get("spare") and r.get("money") and (q := _qty(r))]
    # a gross slip is not learned from at all: ten times the bags on one day would otherwise bend that product's price to fit itself
    ratio = [money / _worth(q, START) for q, money in days]
    middle = median(ratio) if ratio else 1.0
    days = [d for d, x in zip(days, ratio) if GROSS_LOW * middle <= x <= GROSS_HIGH * middle]
    if len(days) < ENOUGH:
        return {"prices": dict(START), "slack": OFF_BAHT, "part": OFF_PART_NEW}
    used = [k for k in KEYS if any(k in q for q, _ in days)]
    x = [START[k] for k in used]
    for _ in range(15):
        a = [[PULL if i == j else 0.0 for j in range(len(used))] for i in range(len(used))]
        b = [PULL * START[k] for k in used]
        for q, money in days:
            w = 1 / max(abs(money - sum(q.get(k, 0) * p for k, p in zip(used, x))), 10.0)
            for i, k in enumerate(used):
                if k in q:
                    b[i] += w * q[k] * money
                    for j, o in enumerate(used):
                        if o in q:
                            a[i][j] += w * q[k] * q[o]
        x = _solve(a, b)
    prices = {**START, **{k: round(p, 4) for k, p in zip(used, x)}}
    ordinary = median(abs(money - _worth(q, prices)) for q, money in days)
    return {"prices": prices, "slack": round(max(OFF_BAHT, OFF_USUAL * ordinary), 2), "part": OFF_PART}


def _worth(qty: dict, prices: dict) -> float:
    return sum(n * prices[k] for k, n in qty.items())


def judge(row: dict, know: dict) -> Optional[dict]:
    """One saved day against what is known of the driver -> None, or {kind, expected, diff}: "off" the money does not fit the bags;
    "no_money" / "no_qty" one of the two was not typed. A spare's day counts for nobody: never flagged."""
    if row.get("spare"):
        return None
    qty, money = _qty(row), row.get("money")
    money = None if money is None else float(money)
    if qty and money is None:
        return {"kind": "no_money", "expected": round(_worth(qty, know["prices"]), 2), "diff": None}
    if qty:
        worth = _worth(qty, know["prices"])
        if abs(money - worth) > max(know["slack"], know["part"] * worth):
            return {"kind": "off", "expected": round(worth, 2), "diff": round(money - worth, 2)}
    if money and not qty:
        return {"kind": "no_qty", "expected": None, "diff": None}
    return None


def same_figures(row: dict, check: dict) -> bool:
    """Does the day still hold the figures somebody said are right?"""
    a, b = row.get("money"), check.get("money")
    return _qty(row) == _qty(check) and (a is None) == (b is None) and (a is None or round(float(a), 2) == round(float(b), 2))


def flags(rows: list[dict], first: str, checks: dict) -> list[dict]:
    """Every driver's typed days (from some weeks before `first`, to learn from) -> the flagged days from `first` on, newest first:
    {employee_id, day, money, qty, kind, expected, diff, checked}. checks = {(employee_id, day): route_day_checks row}."""
    by: dict = {}
    for r in rows:
        by.setdefault(r["employee_id"], []).append(r)
    out = []
    for emp, mine in by.items():
        know = learn(mine)
        for r in mine:
            if r["day"] < first or not (j := judge(r, know)):
                continue
            c = checks.get((emp, r["day"]))
            out.append({"employee_id": emp, "day": r["day"], "money": None if r.get("money") is None else float(r["money"]), "qty": r.get("qty") or {},
                        **j, "checked": {"by": c.get("checked_by") or "", "at": c.get("checked_at")} if c and same_figures(r, c) else None})
    return sorted(out, key=lambda f: (f["day"], abs(f["diff"] or 0)), reverse=True)
