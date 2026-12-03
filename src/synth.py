"""Synthetic loan packets WITH ground truth. Not real customer data. Names, PANs and employers are invented."""
import os, random, datetime as dt
import numpy as np
from reportlab.lib.pagesizes import A4
from reportlab.pdfgen import canvas

FIRST = ["Sakshi", "Rohan", "Priya", "Amit", "Neha", "Vikram", "Anjali", "Suresh", "Kavita", "Deepak", "Meera", "Arjun"]
LAST = ["Kothule", "Patil", "Deshmukh", "Joshi", "Kulkarni", "Shinde", "Pawar", "More", "Gaikwad", "Jadhav"]
EMPLOYERS = ["Acme Software Pvt Ltd", "Bright Logistics Private Limited", "Nimbus Analytics Pvt. Ltd.", "Sunrise Textiles Ltd", "Orbit Retail Pvt Ltd", "Zenith Pharma Private Limited"]
AGR_FAULTS = ["agreement_principal_mismatch", "agreement_borrower_mismatch"]
AGR_FLAGS = ["high_prepayment_penalty", "high_late_fee", "floating_rate_no_cap", "personal_guarantee", "cross_default"]
FAULTS = ["name_mismatch", "employer_mismatch", "income_inflated", "salary_not_in_bank", "stale_slip", "pan_mismatch", "missing_salary_slip", "missing_bank_statement"]
APP_DATE = dt.date(2026, 12, 2)


def _pan(rng):
    L = "ABCDEFGHJKLMNPQRSTUVWXYZ"
    return "".join(rng.choice(list(L), 5)) + str(rng.integers(1000, 9999)) + str(rng.choice(list(L)))


def _name_variant(name, rng, style):
    f, l = name.split()
    return [name, name.upper(), f"{f} {chr(65 + int(rng.integers(0, 26)))}. {l}", f"{l} {f}"][style]


def make_packet(rng, faults=()):
    f, l = rng.choice(FIRST), rng.choice(LAST)
    name = f"{f} {l}"
    employer = str(rng.choice(EMPLOYERS))
    gross = float(round(rng.integers(25, 150) * 1000, -2))
    net = float(round(gross * rng.uniform(0.82, 0.92), -1))
    pan = _pan(rng)
    pay_month = (APP_DATE.replace(day=1) - dt.timedelta(days=1)).replace(day=1)          # last month: fresh
    if "stale_slip" in faults:
        pay_month = (APP_DATE - dt.timedelta(days=int(rng.integers(120, 300)))).replace(day=1)
    app = {"applicant_name": _name_variant(name, rng, int(rng.integers(0, 4))), "pan": pan, "employer": employer,
           "declared_monthly_income": gross, "loan_amount": float(rng.integers(2, 30) * 50000), "existing_emi": float(rng.integers(0, 15) * 1000),
           "application_date": APP_DATE.isoformat()}
    slip = {"employee_name": name, "pan": pan, "employer": employer, "pay_month": pay_month.strftime("%Y-%m"), "gross_salary": gross, "net_salary": net}
    if "name_mismatch" in faults:
        app["applicant_name"] = f"{rng.choice([x for x in FIRST if x != f])} {rng.choice([x for x in LAST if x != l])}"
    if "employer_mismatch" in faults:
        app["employer"] = str(rng.choice([e for e in EMPLOYERS if e != employer]))
    if "income_inflated" in faults:
        app["declared_monthly_income"] = float(round(gross * rng.uniform(1.4, 2.0), -2))
    if "pan_mismatch" in faults:
        app["pan"] = _pan(rng)
    bank_credit = net if "salary_not_in_bank" not in faults else float(round(net * rng.uniform(0.4, 0.7), -1))
    bank = []
    bal = float(rng.integers(8, 60) * 1000)
    for k in (3, 2, 1):
        d = (APP_DATE.replace(day=1) - dt.timedelta(days=30 * (k - 1))).replace(day=1) + dt.timedelta(days=int(rng.integers(0, 3)))
        bal += bank_credit; bank.append((d, f"NEFT-{int(rng.integers(10**8, 10**9))}-{employer.split()[0].upper()}-SALARY", 0.0, bank_credit, bal))
        sp = float(rng.integers(5, 30) * 1000); bal -= sp
        bank.append((d + dt.timedelta(days=5), f"UPI/{int(rng.integers(10**11, 10**12))}/DR/SHOP", sp, 0.0, bal))
    return {"application": app, "salary_slip": slip, "bank": bank, "faults": sorted(str(x) for x in faults)}


def _pdf(path, lines):
    c = canvas.Canvas(path, pagesize=A4); y = 800
    for ln in lines:
        c.setFont("Helvetica-Bold" if ln.isupper() else "Helvetica", 11); c.drawString(50, y, ln); y -= 20
    c.save()


def write_packet(p, folder, slip_layout="A"):
    os.makedirs(folder, exist_ok=True); a = p["application"]; s = p["salary_slip"]
    _pdf(os.path.join(folder, "application.pdf"), ["LOAN APPLICATION FORM", f"Applicant Name: {a['applicant_name']}", f"PAN: {a['pan']}", f"Employer: {a['employer']}",
         f"Monthly Income (declared): Rs {a['declared_monthly_income']:,.0f}", f"Loan Amount Requested: Rs {a['loan_amount']:,.0f}",
         f"Existing EMI: Rs {a['existing_emi']:,.0f}", f"Application Date: {a['application_date']}"])
    if "missing_salary_slip" not in p["faults"]:
        mon = dt.datetime.strptime(s["pay_month"], "%Y-%m").strftime("%B %Y")
        if slip_layout == "A":
            lines = ["SALARY SLIP", f"Employer: {s['employer']}", f"Employee Name: {s['employee_name']}", f"PAN: {s['pan']}", f"Pay Month: {mon}",
                     f"Gross Salary: Rs {s['gross_salary']:,.2f}", f"Net Salary: Rs {s['net_salary']:,.2f}"]
        elif slip_layout == "N":   # unfamiliar wording the rule extractor was NOT written for
            lines = ["PAY STATEMENT", f"Name of Employee : {s['employee_name']}", f"Organisation : {s['employer']}", f"Permanent Account No. : {s['pan']}", f"Period : {mon}",
                     f"Total Earnings : INR {s['gross_salary']:,.2f}", f"Take Home : INR {s['net_salary']:,.2f}"]
        else:
            lines = [s["employer"].upper(), "PAYSLIP", f"Emp. Name  {s['employee_name']}", f"PAN No  {s['pan']}", f"Salary for the month of {mon}",
                     f"Gross Earnings  {s['gross_salary']:,.2f}", f"Net Pay  {s['net_salary']:,.2f}"]
        _pdf(os.path.join(folder, "salary_slip.pdf"), lines)
    if "missing_bank_statement" not in p["faults"]:
        with open(os.path.join(folder, "bank_statement.csv"), "w") as fh:
            fh.write("Date,Narration,Withdrawal Amt.,Deposit Amt.,Closing Balance\n")
            for d, n, w, c, b in p["bank"]:
                fh.write(f"{d.strftime('%d/%m/%Y')},{n},{w or ''},{c or ''},{b:.2f}\n")


def make_dataset(n, seed, fault_rate=0.6):
    rng = np.random.default_rng(seed); out = []
    for i in range(n):
        k = 0 if rng.random() > fault_rate else int(rng.integers(1, 3))
        fl = list(rng.choice(FAULTS, size=k, replace=False)) if k else []
        out.append(make_packet(rng, fl))
    return out


def make_agreement(rng, packet, faults=()):
    """Terms are drawn independently so each risk flag has a known ground truth."""
    a, sl = packet["application"], packet["salary_slip"]
    t = {"borrower": sl["employee_name"], "principal": a["loan_amount"], "interest_rate_pct": round(float(rng.uniform(8.5, 18)), 2),
         "rate_type": str(rng.choice(["fixed", "floating"])), "tenure_months": int(rng.choice([12, 24, 36, 48, 60])),
         "prepayment_penalty_pct": float(rng.choice([0, 2, 2, 5, 6])), "late_fee_pct_per_month": float(rng.choice([1, 1.5, 2, 3, 4])),
         "has_rate_cap": bool(rng.random() < 0.4), "has_personal_guarantee": bool(rng.random() < 0.3), "has_cross_default": bool(rng.random() < 0.4)}
    if t["rate_type"] == "fixed":
        t["has_rate_cap"] = False
    if "agreement_principal_mismatch" in faults:
        t["principal"] = float(round(a["loan_amount"] * rng.choice([0.8, 1.25, 1.5]), -3))
    if "agreement_borrower_mismatch" in faults:
        t["borrower"] = f"{rng.choice(FIRST)} {rng.choice([x for x in LAST if x not in sl['employee_name']])}"
    flags = set()
    if t["prepayment_penalty_pct"] > 4: flags.add("high_prepayment_penalty")
    if t["late_fee_pct_per_month"] > 2: flags.add("high_late_fee")
    if t["rate_type"] == "floating" and not t["has_rate_cap"]: flags.add("floating_rate_no_cap")
    if t["has_personal_guarantee"]: flags.add("personal_guarantee")
    if t["has_cross_default"]: flags.add("cross_default")
    return {"terms": t, "flags": sorted(flags), "faults": sorted(faults)}


def write_agreement(ag, folder, style="A"):
    t = ag["terms"]; os.makedirs(folder, exist_ok=True)
    cap = "The rate shall not exceed a cap of 3 percentage points above the initial rate." if t["has_rate_cap"] else ""
    pg = "The Borrower shall furnish a personal guarantee in favour of the Lender." if t["has_personal_guarantee"] else "No personal guarantee is required."
    cd = "An event of default under any other loan of the Borrower shall constitute a cross-default under this Agreement." if t["has_cross_default"] else ""
    pen = f"{t['prepayment_penalty_pct']:g}%"; late = f"{t['late_fee_pct_per_month']:g}%"
    if style == "A":
        lines = ["LOAN AGREEMENT", f"Borrower: {t['borrower']}", f"1. Principal Amount: Rs {t['principal']:,.0f}", f"2. Interest: {t['interest_rate_pct']}% per annum, {t['rate_type']} rate. {cap}",
                 f"3. Tenure: {t['tenure_months']} months.", f"4. Prepayment Penalty: {pen} of the amount prepaid.", f"5. Late Payment Fee: {late} per month on overdue amounts.", f"6. {pg}", f"7. {cd}"]
    elif style == "B":
        lines = ["TERM LOAN FACILITY AGREEMENT", f"Between the Lender and {t['borrower']} (the Borrower).", f"Facility amount: INR {t['principal']:,.0f}.",
                 f"The loan carries a {t['rate_type']} interest rate of {t['interest_rate_pct']}% p.a. {cap}", f"Repayment period: {t['tenure_months']} months.",
                 f"Prepayment charge: {pen}.", f"Delayed payment charge: {late} per month.", pg, cd]
    else:   # "N": wording neither rule set was written for
        lines = ["FACILITY LETTER", f"Obligor : {t['borrower']}", f"Sanctioned sum : INR {t['principal']:,.0f}", f"ROI {t['interest_rate_pct']}% ({t['rate_type']}). {cap}",
                 f"Term of facility : {t['tenure_months']} months", f"Foreclosure fee {pen}", f"Penal interest on arrears {late} monthly", pg, cd]
    _pdf(os.path.join(folder, "loan_agreement.pdf"), [x for x in lines if x])
