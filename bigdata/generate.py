"""Generate a SYNTHETIC loan portfolio as partitioned CSV files (each partition holds complete applications).
  python -m bigdata.generate data 200000        -> ~200k applications + ~2.6M bank transactions
Vectorised numpy, so millions of rows take seconds. Not real customer data."""
import os, sys
import numpy as np, pandas as pd

PART = 20000      # applications per partition file


def make_partition(rng, start_id, n):
    ids = np.arange(start_id, start_id + n)
    gross = np.round(rng.integers(25, 150, n) * 1000.0, -2); net = np.round(gross * rng.uniform(0.82, 0.92, n), -1)
    declared = gross.copy(); infl = rng.random(n) < 0.08; declared[infl] = np.round(gross[infl] * rng.uniform(1.4, 2.0, infl.sum()), -2)
    app_date = pd.Timestamp("2026-12-02") - pd.to_timedelta(rng.integers(0, 365, n), unit="D")
    stale = rng.random(n) < 0.07
    back = np.where(stale, rng.integers(4, 10, n), 1)                     # slip month = app month minus `back` months
    slip_month = (app_date.to_period("M") - back).astype(str)
    loan = rng.integers(2, 30, n) * 50000.0; principal = loan.copy(); mm = rng.random(n) < 0.03; principal[mm] = loan[mm] * 1.25
    rate_type = np.where(rng.random(n) < 0.5, "floating", "fixed"); cap = (rate_type == "floating") & (rng.random(n) < 0.4)
    apps = pd.DataFrame({"app_id": ids, "employer_id": rng.integers(0, 400, n), "app_date": app_date.strftime("%Y-%m-%d"), "declared_income": declared, "slip_gross": gross,
                         "slip_net": net, "slip_month": slip_month, "loan_amount": loan, "agreement_principal": principal,
                         "prepay_pct": rng.choice([0, 2, 2, 5, 6], n).astype(float), "late_fee_pct": rng.choice([1, 1.5, 2, 3, 4], n), "rate_type": rate_type, "has_cap": cap})
    credit = net.copy(); off = rng.random(n) < 0.05; credit[off] = np.round(net[off] * rng.uniform(0.4, 0.7, off.sum()), -1)
    rows = []
    for k in range(3):                                                    # 3 salary credits + ~10 other transactions per application
        rows.append(pd.DataFrame({"app_id": ids, "amount": credit, "is_salary": 1}))
    other = rng.integers(8, 13, n)
    rep = np.repeat(ids, other)
    rows.append(pd.DataFrame({"app_id": rep, "amount": rng.integers(1, 40, len(rep)) * -500.0, "is_salary": 0}))
    tx = pd.concat(rows, ignore_index=True).sort_values("app_id", kind="stable")
    return apps, tx


def main(out, n_apps, seed=1):
    os.makedirs(out, exist_ok=True); rng = np.random.default_rng(seed); done = 0; part = 0; rows = 0
    while done < n_apps:
        n = min(PART, n_apps - done); a, t = make_partition(rng, done, n)
        a.to_csv(os.path.join(out, f"applications_{part:04d}.csv"), index=False); t.to_csv(os.path.join(out, f"transactions_{part:04d}.csv"), index=False)
        done += n; part += 1; rows += len(a) + len(t)
    print(f"{n_apps:,} applications, {rows:,} total rows, {part} partitions -> {out}/")


if __name__ == "__main__":
    main(sys.argv[1], int(sys.argv[2]))
