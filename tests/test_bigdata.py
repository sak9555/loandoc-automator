"""The vectorised batch engine must agree with the row-by-row rules in src/validate.py on the same inputs."""
import numpy as np, pandas as pd
from bigdata.generate import make_partition
from bigdata.batch import flag_partition, FLAGS
from src.schemas import Application, SalarySlip, Agreement
from src.validate import validate, validate_agreement


def test_vectorised_rules_match_rowwise_rules():
    apps, tx = make_partition(np.random.default_rng(3), 0, 3000); f = flag_partition(apps, tx); bad = 0
    sal = tx[tx.is_salary == 1].groupby("app_id").amount.apply(list)
    for r in apps.head(1500).itertuples():
        app = Application(applicant_name="A B", employer="X Ltd", declared_monthly_income=r.declared_income, loan_amount=r.loan_amount, application_date=r.app_date)
        slip = SalarySlip(employee_name="A B", employer="X Ltd", pay_month=r.slip_month, gross_salary=r.slip_gross, net_salary=r.slip_net)
        ag = Agreement(borrower="A B", principal=r.agreement_principal, interest_rate_pct=10, tenure_months=12,
              prepayment_penalty_pct=r.prepay_pct, late_fee_pct_per_month=r.late_fee_pct, rate_type=r.rate_type, has_rate_cap=bool(r.has_cap))
        got = {x["code"] for x in validate(app, slip, sal.get(r.app_id, [])) + validate_agreement(app, slip, ag)} & set(FLAGS)
        exp = {k for k in FLAGS if f.loc[r.app_id, k]}
        bad += got != exp
    assert bad == 0


def test_partition_has_complete_applications():
    apps, tx = make_partition(np.random.default_rng(1), 100, 500)
    assert set(tx.app_id) == set(apps.app_id) and apps.app_id.is_unique


def test_memory_measurement_never_crashes_when_resource_module_is_missing(monkeypatch):
    """Windows has no `resource` module; the batch job must still run."""
    import sys
    from bigdata import batch
    monkeypatch.setitem(sys.modules, "resource", None)          # makes `import resource` raise ImportError, like on Windows
    assert batch.peak_memory_mb() is None or batch.peak_memory_mb() > 0
