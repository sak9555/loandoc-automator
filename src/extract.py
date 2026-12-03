"""Field extraction. Two interchangeable extractors:
  RuleExtractor  - regex on the PDF text. Offline, deterministic, no key needed.
  LLMExtractor   - asks a hosted LLM (Gemini / Anthropic / OpenAI over plain REST) for JSON, validates it against the
                   Pydantic schema (retrying with the validation error), then DROPS every value that is not literally present in
                   the document text ("grounding guard"), so an invented field can never reach the validators.
The LLM transport is injectable so tests run with no network or key."""
import json, os, re
from datetime import datetime
from pydantic import ValidationError
from .schemas import DOC_MODELS


def _num(s):
    return float(s.replace(",", ""))


def _month(s):
    for fmt in ("%B %Y", "%b %Y"):
        try:
            return datetime.strptime(s.strip(), fmt).strftime("%Y-%m")
        except ValueError:
            pass
    return None


PATTERNS = {
    "application": {
        "applicant_name": r"Applicant Name\s*[:\-]?\s*(.+)", "pan": r"PAN\s*[:\-]?\s*([A-Z]{5}\d{4}[A-Z])", "employer": r"Employer\s*[:\-]?\s*(.+)",
        "declared_monthly_income": r"Monthly Income[^:\n]*[:\-]?\s*(?:Rs\.?|INR)?\s*([\d,]+(?:\.\d+)?)", "loan_amount": r"Loan Amount[^:\n]*[:\-]?\s*(?:Rs\.?|INR)?\s*([\d,]+(?:\.\d+)?)",
        "existing_emi": r"Existing EMI\s*[:\-]?\s*(?:Rs\.?|INR)?\s*([\d,]+(?:\.\d+)?)", "application_date": r"Application Date\s*[:\-]?\s*(\d{4}-\d{2}-\d{2})"},
    "salary_slip": {
        "employee_name": r"(?:Employee Name|Emp\.? Name)\s*[:\-]?\s*(.+)", "pan": r"PAN(?: No)?\s*[:\-]?\s*([A-Z]{5}\d{4}[A-Z])", "employer": r"Employer\s*[:\-]?\s*(.+)",
        "pay_month": r"(?:Pay Month\s*[:\-]?|Salary for the month of)\s*([A-Za-z]+ \d{4})",
        "gross_salary": r"(?:Gross Salary|Gross Earnings)\s*[:\-]?\s*(?:Rs\.?|INR)?\s*([\d,]+(?:\.\d+)?)", "net_salary": r"(?:Net Salary|Net Pay)\s*[:\-]?\s*(?:Rs\.?|INR)?\s*([\d,]+(?:\.\d+)?)"},
}
PATTERNS["agreement"] = {
    "borrower": r"(?:Borrower\s*:\s*(.+)|Between the Lender and (.+?) \(the Borrower\))",
    "principal": r"(?:Principal Amount|Facility amount)\s*[:\-]?\s*(?:Rs\.?|INR)?\s*([\d,]+(?:\.\d+)?)",
    "interest_rate_pct": r"(\d+(?:\.\d+)?)\s*%\s*(?:per annum|p\.a\.)",
    "rate_type": r"\b(fixed|floating)\b", "tenure_months": r"(\d+)\s*months",
    "prepayment_penalty_pct": r"(?:Prepayment Penalty|Prepayment charge)\s*[:\-]?\s*(\d+(?:\.\d+)?)\s*%",
    "late_fee_pct_per_month": r"(?:Late Payment Fee|Delayed payment charge)\s*[:\-]?\s*(\d+(?:\.\d+)?)\s*%"}
NUMERIC = {"principal", "interest_rate_pct", "tenure_months", "prepayment_penalty_pct", "late_fee_pct_per_month","declared_monthly_income", "loan_amount", "existing_emi", "gross_salary", "net_salary"}


class RuleExtractor:
    name = "rules"

    def extract(self, doc_type, text):
        out = {}
        for field, pat in PATTERNS[doc_type].items():
            m = re.search(pat, text, flags=re.I if field not in ("pan",) else 0)
            if not m:
                continue
            v = next(g for g in m.groups() if g).strip()
            out[field] = (int(_num(v)) if field == "tenure_months" else _num(v)) if field in NUMERIC else (_month(v) if field == "pay_month" else v.lower() if field == "rate_type" else v)
        if doc_type == "agreement":
            low = text.lower()
            out["has_personal_guarantee"] = bool(re.search(r"shall furnish a personal guarantee", low))
            out["has_cross_default"] = "cross-default" in low
            out["has_rate_cap"] = "cap of" in low
        # layout B puts the employer as the first line (no "Employer:" label)
        if doc_type == "salary_slip" and "employer" not in out:
            first = text.strip().splitlines()[0].strip() if text.strip() else ""
            if first and first.upper() == first and "PAYSLIP" not in first:
                out["employer"] = first.title()
        return DOC_MODELS[doc_type](**{k: v for k, v in out.items() if v is not None})


BOOL_KEYWORDS = {"has_personal_guarantee": "personal guarantee", "has_cross_default": "cross-default", "has_rate_cap": "cap"}


def grounded(value, text, field=None):
    """True if the value literally appears in the source text (numbers: any common formatting)."""
    t = re.sub(r"\s+", " ", text).lower()
    if isinstance(value, bool):          # True must be backed by a keyword in the text; False needs nothing
        return (not value) or BOOL_KEYWORDS.get(field, "\0") in t
    if isinstance(value, (int, float)):
        cands = {f"{value:,.2f}", f"{value:,.0f}", f"{value:.2f}", f"{value:.0f}", f"{value:,}"}
        return any(c.lower() in t for c in cands)
    v = str(value).strip().lower()
    if re.fullmatch(r"\d{4}-\d{2}", v):  # pay_month normalised from "October 2026"
        d = datetime.strptime(v, "%Y-%m"); return d.strftime("%B %Y").lower() in t or d.strftime("%b %Y").lower() in t
    return re.sub(r"\s+", " ", v) in t


PROMPT = """You extract fields from a {doc_type} for a loan file. Return ONLY a JSON object with these keys (use null if the document does not state it):
{keys}
Numbers must be plain numbers in rupees (no commas). pay_month must be YYYY-MM. Never guess or infer a value that is not written in the document.

DOCUMENT:
{text}"""


def http_transport(provider, model, key):
    import requests
    def call(prompt):
        if provider == "gemini":
            r = requests.post(f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent", params={"key": key}, timeout=60,
                              json={"contents": [{"parts": [{"text": prompt}]}], "generationConfig": {"responseMimeType": "application/json", "temperature": 0}})
            r.raise_for_status(); return r.json()["candidates"][0]["content"]["parts"][0]["text"]
        if provider == "anthropic":
            r = requests.post("https://api.anthropic.com/v1/messages", timeout=60, headers={"x-api-key": key, "anthropic-version": "2023-06-01"},
                              json={"model": model, "max_tokens": 1024, "temperature": 0, "messages": [{"role": "user", "content": prompt}]})
            r.raise_for_status(); return r.json()["content"][0]["text"]
        if provider == "openai":
            r = requests.post("https://api.openai.com/v1/chat/completions", timeout=60, headers={"Authorization": f"Bearer {key}"},
                              json={"model": model, "temperature": 0, "response_format": {"type": "json_object"}, "messages": [{"role": "user", "content": prompt}]})
            r.raise_for_status(); return r.json()["choices"][0]["message"]["content"]
        raise ValueError(f"unknown provider {provider}")
    return call


class LLMExtractor:
    name = "llm"

    def __init__(self, transport=None, retries=2):
        if transport is None:
            provider, model, key = os.getenv("LLM_PROVIDER"), os.getenv("LLM_MODEL"), os.getenv("LLM_API_KEY")
            if not (provider and model and key):
                raise RuntimeError("Set LLM_PROVIDER (gemini|anthropic|openai), LLM_MODEL and LLM_API_KEY, or use the rule extractor.")
            transport = http_transport(provider, model, key)
        self.transport, self.retries, self.dropped = transport, retries, []

    def extract(self, doc_type, text):
        model_cls = DOC_MODELS[doc_type]
        prompt = PROMPT.format(doc_type=doc_type, keys=", ".join(model_cls.model_fields), text=text)
        err = ""
        for _ in range(self.retries + 1):
            raw = self.transport(prompt + (f"\n\nYour previous answer was invalid: {err}\nReturn corrected JSON only." if err else ""))
            try:
                data = json.loads(re.sub(r"^```(?:json)?|```$", "", raw.strip(), flags=re.M).strip())
                obj = model_cls(**data)
                break
            except (json.JSONDecodeError, ValidationError, TypeError) as e:
                err = str(e)[:300]
        else:
            return model_cls()                      # give up: empty fields are flagged downstream, never invented
        clean = {}
        for k, v in obj.model_dump().items():
            if v is None:
                continue
            if grounded(v, text, k):
                clean[k] = v
            else:
                self.dropped.append((doc_type, k, v))
        return model_cls(**clean)
