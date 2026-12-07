"""Re-book the wages of HQ's payroll months (before 11/2569) to each person's account (owner, 7 Dec 2026: "yes we should split it,
COGS goes to production only, no distribution").

    python scripts/resplit_payroll_wages.py            # dry run: before / after per month and account
    python scripts/resplit_payroll_wages.py --write    # replace the wage lines of those entries

For every entry payroll:<month>:FAC / :KK booked from HQ's PDF (not the pay page's own months), the wage total stays exactly what it
is; it is split by the people on HQ's sheet that month (employee_pay_months: gross and HQ's department), with
acc_payroll.dept_account / split_wages -- the same rule the drop box now books new sheets by. Only the wage lines (5400 / 6200 / 7100)
of those entries change; deductions, net, dates and the entries themselves stay. Re-running gives the same lines.
"""
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
for line in open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "..", "vehicle-tracker", ".env"), encoding="utf-8"):
    m = re.match(r"\s*([A-Z0-9_]+)\s*=\s*(.*)\s*$", line)
    if m:
        os.environ.setdefault(m.group(1), m.group(2).strip().strip('"').strip("'"))

from app import acc_app_payroll, acc_payroll, supabase  # noqa: E402

WAGES = ("5400", "6200", "7100")
GRP = {"FAC": "factory", "KK": "kk"}


def main(write: bool) -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    entries = supabase.select_all("acc_entries", {"select": "id,source_id,description,acc_lines(id,account,debit,credit,branch)", "source": "eq.payroll",
                                                  "order": "source_id.asc"})
    pos = {e["id"]: e.get("position") for e in supabase.select_all("employees", {"select": "id,position", "order": "id.asc"})}
    totals: dict = {}
    for e in entries:
        _, month, grp = e["source_id"].split(":")
        if grp not in GRP or acc_app_payroll.MARK in (e.get("description") or ""):
            continue
        wage_lines = [ln for ln in e["acc_lines"] if ln["account"] in WAGES and float(ln["debit"]) > 0]
        total = round(sum(float(ln["debit"]) for ln in wage_lines), 2)
        people = supabase.select_all("employee_pay_months", {"select": "employee_id,dept,gross", "month": f"eq.{month}", "grp": f"eq.{GRP[grp]}",
                                                             "order": "id.asc"})
        split = acc_payroll.split_wages(total, [(acc_payroll.dept_account(p.get("dept"), pos.get(p.get("employee_id"))), p["gross"]) for p in people])
        before = {a: round(sum(float(ln["debit"]) for ln in wage_lines if ln["account"] == a), 2) for a in WAGES}
        after = {a: dict(split).get(a, 0.0) for a in WAGES}
        print(f"{month} {grp:3} total {total:>12,.2f}  " + "  ".join(f"{a}: {before[a]:>11,.2f} -> {after[a]:>11,.2f}" for a in WAGES))
        for a in WAGES:
            t = totals.setdefault((grp, a), [0.0, 0.0])
            t[0] += before[a]
            t[1] += after[a]
        if not split or abs(sum(v for _, v in split) - total) > 0.01:
            print("   ! no people to split by -- left as it is")
            continue
        if write and before != after:
            branch = wage_lines[0]["branch"] if wage_lines else None
            supabase.insert("acc_lines", [{"entry_id": e["id"], "account": a, "debit": v, "credit": 0, "branch": branch, "vehicle_id": None,
                                           "machine_id": None, "memo": None} for a, v in split])
            supabase.delete("acc_lines", {"id": f"in.({','.join(ln['id'] for ln in wage_lines)})"})
    print("\nTotals:")
    for (grp, a), (b, af) in sorted(totals.items()):
        print(f"  {grp:3} {a}: {b:>14,.2f} -> {af:>14,.2f}")
    print("WRITTEN" if write else "dry run -- nothing written (add --write)")


if __name__ == "__main__":
    main("--write" in sys.argv)
