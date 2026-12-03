"""Partitioned batch engine: applies the LoanDoc rules to millions of rows, one partition at a time (constant memory), vectorised with pandas.
  python -m bigdata.batch data reports/portfolio.json
The rules are the same numbers as src/validate.py; tests/test_bigdata.py checks that both implementations agree."""
import glob, json, os, resource, sys, time
import numpy as np, pandas as pd
from src.validate import INCOME_TOL, BANK_TOL, MAX_SLIP_AGE_DAYS, PENALTY_LIMIT, LATE_FEE_LIMIT

FLAGS = ["income_inflated", "stale_slip", "salary_not_in_bank", "agreement_principal_mismatch", "high_prepayment_penalty", "high_late_fee", "floating_rate_no_cap"]


def flag_partition(apps, tx):
    med = tx[tx.is_salary == 1].groupby("app_id").amount.median()
    a = apps.set_index("app_id"); med = med.reindex(a.index)
    slip_start = pd.to_datetime(a.slip_month + "-01"); age = (pd.to_datetime(a.app_date) - slip_start).dt.days
    f = pd.DataFrame(index=a.index)
    f["income_inflated"] = a.declared_income > a.slip_gross * (1 + INCOME_TOL)
    f["stale_slip"] = age > MAX_SLIP_AGE_DAYS + 31
    f["salary_not_in_bank"] = med.isna() | ((med - a.slip_net).abs() > BANK_TOL * a.slip_net)
    f["agreement_principal_mismatch"] = (a.agreement_principal - a.loan_amount).abs() > 1
    f["high_prepayment_penalty"] = a.prepay_pct > PENALTY_LIMIT
    f["high_late_fee"] = a.late_fee_pct > LATE_FEE_LIMIT
    f["floating_rate_no_cap"] = (a.rate_type == "floating") & ~a.has_cap.astype(bool)
    f["employer_id"] = a.employer_id; f["month"] = a.app_date.str[:7]
    return f


def main(data_dir, out_path):
    t0 = time.time(); n_apps = n_rows = 0; tot = {k: 0 for k in FLAGS}; by_emp = {}; by_month = {}; escal = 0
    for ap in sorted(glob.glob(os.path.join(data_dir, "applications_*.csv"))):
        apps = pd.read_csv(ap); tx = pd.read_csv(ap.replace("applications_", "transactions_"))
        f = flag_partition(apps, tx); n_apps += len(apps); n_rows += len(apps) + len(tx)
        high = f[["income_inflated", "salary_not_in_bank", "agreement_principal_mismatch"]].any(axis=1); escal += int(high.sum())
        for k in FLAGS:
            tot[k] += int(f[k].sum())
        for key, grp, store in (("employer_id", f.assign(high=high).groupby("employer_id"), by_emp), ("month", f.assign(high=high).groupby("month"), by_month)):
            for name, g in grp:
                s = store.setdefault(int(name) if key == "employer_id" else name, [0, 0]); s[0] += len(g); s[1] += int(g.high.sum())
    secs = time.time() - t0
    out = {"data": "SYNTHETIC portfolio", "applications": n_apps, "total_rows": n_rows, "seconds": round(secs, 1), "rows_per_second": int(n_rows / secs),
           "peak_memory_mb": round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024), "flag_counts": tot,
           "flag_rates_pct": {k: round(100 * v / n_apps, 2) for k, v in tot.items()}, "escalated_to_officer": escal,
           "monthly_escalation_rate_pct": {m: round(100 * v[1] / v[0], 2) for m, v in sorted(by_month.items())}}
    os.makedirs(os.path.dirname(out_path) or ".", exist_ok=True); json.dump(out, open(out_path, "w"), indent=2); print(json.dumps(out, indent=2))


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
