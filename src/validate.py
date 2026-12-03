"""Deterministic cross-document checks. The LLM never decides pass/fail; these rules do. Each finding has a code, severity and evidence."""
import re, difflib, statistics
from datetime import date

SUFFIX = r"\b(pvt|private|ltd|limited|llp|inc|co|company)\b"
INCOME_TOL, BANK_TOL, MAX_SLIP_AGE_DAYS = 0.10, 0.10, 62


def _tokens(name):
    return [t for t in re.sub(r"[^a-z ]", " ", name.lower()).split() if len(t) > 1]     # drops initials like "D."


def names_match(a, b):
    ta, tb = _tokens(a), _tokens(b)
    if not ta or not tb:
        return False
    return all(any(difflib.SequenceMatcher(None, x, y).ratio() >= 0.85 for y in tb) for x in (ta if len(ta) <= len(tb) else tb))   # order-free


def employer_key(e):
    return re.sub(r"\s+", " ", re.sub(SUFFIX, " ", re.sub(r"[^a-z ]", " ", e.lower()))).strip()


def employers_match(a, b):
    return difflib.SequenceMatcher(None, employer_key(a), employer_key(b)).ratio() >= 0.85


def validate(app, slip, bank_credits, today=None):
    F = []
    def add(code, sev, msg, **ev):
        F.append({"code": code, "severity": sev, "message": msg, "evidence": ev})
    if slip is None:
        add("missing_salary_slip", "high", "Salary slip not provided.")
    if bank_credits is None:
        add("missing_bank_statement", "high", "Bank statement not provided.")
    need_app = [k for k in ("applicant_name", "declared_monthly_income") if getattr(app, k) is None]
    need_slip = [k for k in ("employee_name", "gross_salary", "net_salary", "pay_month") if slip is not None and getattr(slip, k) is None]
    if need_app or need_slip:      # never let an unreadable field silently pass a check
        add("extraction_incomplete", "high", "Some required fields could not be read; a person must review the documents.", application_missing=need_app, slip_missing=need_slip)
    if slip is not None:
        if app.applicant_name and slip.employee_name and not names_match(app.applicant_name, slip.employee_name):
            add("name_mismatch", "high", "Applicant name differs between application and salary slip.", application=app.applicant_name, slip=slip.employee_name)
        if app.pan and slip.pan and app.pan != slip.pan:
            add("pan_mismatch", "high", "PAN differs between application and salary slip.", application=app.pan, slip=slip.pan)
        if app.employer and slip.employer and not employers_match(app.employer, slip.employer):
            add("employer_mismatch", "medium", "Employer differs between application and salary slip.", application=app.employer, slip=slip.employer)
        if app.declared_monthly_income and slip.gross_salary and app.declared_monthly_income > slip.gross_salary * (1 + INCOME_TOL):
            add("income_inflated", "high", f"Declared income is more than {INCOME_TOL:.0%} above gross salary on the slip.", declared=app.declared_monthly_income, slip_gross=slip.gross_salary)
        if slip.pay_month:
            y, m = map(int, slip.pay_month.split("-")); ref = today or (date.fromisoformat(app.application_date) if app.application_date else date.today())
            age = (ref - date(y, m, 1)).days
            if age > MAX_SLIP_AGE_DAYS + 31:
                add("stale_slip", "medium", f"Salary slip is for {slip.pay_month}, older than the allowed window.", age_days=age)
        if bank_credits is not None and slip.net_salary:
            if not bank_credits:
                add("salary_not_in_bank", "high", "No salary-like credits found in the bank statement.")
            elif abs(statistics.median(bank_credits) - slip.net_salary) > BANK_TOL * slip.net_salary:
                add("salary_not_in_bank", "high", "Salary credits in the bank statement do not match the net salary on the slip.", bank_median=statistics.median(bank_credits), slip_net=slip.net_salary)
    return F


CLAUSE_FLAGS = {"high_prepayment_penalty", "high_late_fee", "floating_rate_no_cap", "personal_guarantee", "cross_default"}   # for the credit officer, not the customer


def decision(findings):
    sev = {f["severity"] for f in findings}
    if "high" in sev:
        return "ESCALATE_TO_OFFICER"
    if any(f["code"] not in CLAUSE_FLAGS for f in findings):
        return "REQUEST_CLARIFICATION"
    return "READY_FOR_REVIEW_WITH_FLAGS" if findings else "READY_FOR_REVIEW"


PENALTY_LIMIT, LATE_FEE_LIMIT = 4.0, 2.0


def validate_agreement(app, slip, ag):
    """Clause review of the loan agreement, plus consistency with the application. Same rule-decides principle."""
    F = []
    def add(code, sev, msg, **ev):
        F.append({"code": code, "severity": sev, "message": msg, "evidence": ev})
    miss = [k for k in ("borrower", "principal", "interest_rate_pct", "tenure_months") if getattr(ag, k) is None]
    if miss:
        add("agreement_unreadable", "high", "Key agreement terms could not be read; a person must review the agreement.", missing=miss)
    if ag.principal and app.loan_amount and abs(ag.principal - app.loan_amount) > 1:
        add("agreement_principal_mismatch", "high", "Principal in the agreement differs from the amount applied for.", agreement=ag.principal, application=app.loan_amount)
    ref = (slip.employee_name if slip and slip.employee_name else None) or app.applicant_name
    if ag.borrower and ref and not names_match(ag.borrower, ref):
        add("agreement_borrower_mismatch", "high", "Borrower named in the agreement differs from the applicant.", agreement=ag.borrower, applicant=ref)
    if (ag.prepayment_penalty_pct or 0) > PENALTY_LIMIT:
        add("high_prepayment_penalty", "medium", f"Prepayment penalty {ag.prepayment_penalty_pct:g}% is above {PENALTY_LIMIT:g}%.")
    if (ag.late_fee_pct_per_month or 0) > LATE_FEE_LIMIT:
        add("high_late_fee", "medium", f"Late fee {ag.late_fee_pct_per_month:g}% per month is above {LATE_FEE_LIMIT:g}%.")
    if ag.rate_type == "floating" and not ag.has_rate_cap:
        add("floating_rate_no_cap", "medium", "Floating interest rate with no cap clause.")
    if ag.has_personal_guarantee:
        add("personal_guarantee", "low", "Agreement requires a personal guarantee.")
    if ag.has_cross_default:
        add("cross_default", "low", "Agreement contains a cross-default clause.")
    return F
