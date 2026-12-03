import os
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill

TEMPLATES = {
    "missing_salary_slip": "Please share your latest salary slip.",
    "missing_bank_statement": "Please share your last 3 months' bank statement.",
    "name_mismatch": "The name on your application and salary slip differ. Please confirm your full name as per PAN.",
    "pan_mismatch": "The PAN on your application and salary slip differ. Please confirm your PAN.",
    "employer_mismatch": "Please confirm your current employer's name; the application and salary slip differ.",
    "income_inflated": "The monthly income on your application is higher than your salary slip shows. Please confirm or share additional income proof.",
    "extraction_incomplete": "We could not read some details from your documents. Please upload clearer copies.",
    "agreement_unreadable": "We could not read the loan agreement clearly. Please upload a clearer copy.",
    "agreement_principal_mismatch": "The loan amount in the agreement differs from your application. Please confirm the amount.",
    "agreement_borrower_mismatch": "The borrower name in the agreement differs from your application. Please confirm.",
    "stale_slip": "Your salary slip is old. Please share the latest one.",
    "salary_not_in_bank": "Your salary credits in the bank statement do not match your salary slip. Please share the account where salary is credited.",
}


def draft_email(name, findings):
    if not findings:
        return None
    asks = [f for f in findings if f["code"] in TEMPLATES]          # clause-risk flags are for the credit officer, not the customer
    if not asks:
        return None
    lines = "\n".join(f"{i}. {TEMPLATES[f['code']]}" for i, f in enumerate(asks, 1))
    return f"Subject: Documents needed for your loan application\n\nDear {name or 'Applicant'},\n\nWe reviewed your documents and need a few clarifications:\n{lines}\n\nThank you,\nLoan Operations\n"


def write_checklist(path, case_id, app, slip, findings, decision):
    wb = Workbook(); ws = wb.active; ws.title = "Checklist"
    ws.append(["Case", case_id]); ws.append(["Decision", decision]); ws.append([])
    ws.append(["Check", "Severity", "Message"])
    for c in ws[4]:
        c.font = Font(bold=True)
    for f in findings:
        ws.append([f["code"], f["severity"], f["message"]])
        if f["severity"] == "high":
            for c in ws[ws.max_row]:
                c.fill = PatternFill("solid", fgColor="F8CBAD")
    if not findings:
        ws.append(["all checks", "ok", "No issues found"])
    ws.column_dimensions["A"].width = 26; ws.column_dimensions["C"].width = 90
    wb.save(path)
