import os, json
from .readers import pdf_text, bank_salary_credits
from .extract import RuleExtractor
from .validate import validate, validate_agreement, decision
from .outputs import draft_email, write_checklist


def process_packet(folder, extractor=None, out_dir=None):
    ex = extractor or RuleExtractor()
    p = lambda f: os.path.join(folder, f)
    app = ex.extract("application", pdf_text(p("application.pdf")))
    slip = ex.extract("salary_slip", pdf_text(p("salary_slip.pdf"))) if os.path.exists(p("salary_slip.pdf")) else None
    bank = bank_salary_credits(p("bank_statement.csv")) if os.path.exists(p("bank_statement.csv")) else None
    findings = validate(app, slip, bank)
    ag = ex.extract("agreement", pdf_text(p("loan_agreement.pdf"))) if os.path.exists(p("loan_agreement.pdf")) else None
    if ag is not None:
        findings += validate_agreement(app, slip, ag)
    dec = decision(findings); case = os.path.basename(os.path.normpath(folder))
    result = {"case_id": case, "decision": dec, "findings": findings, "extracted": {"application": app.model_dump(), "salary_slip": slip.model_dump() if slip else None, "agreement": ag.model_dump() if ag else None},
              "extractor": ex.name, "email_draft": draft_email(app.applicant_name, findings)}
    if out_dir:
        os.makedirs(out_dir, exist_ok=True)
        write_checklist(os.path.join(out_dir, f"{case}_checklist.xlsx"), case, app, slip, findings, dec)
        json.dump(result, open(os.path.join(out_dir, f"{case}_result.json"), "w"), indent=2)
        if result["email_draft"]:
            open(os.path.join(out_dir, f"{case}_email.txt"), "w").write(result["email_draft"])
    return result
