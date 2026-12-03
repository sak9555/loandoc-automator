import io, re
import pandas as pd


def pdf_text(path):
    import pdfplumber
    with pdfplumber.open(path) as pdf:
        return "\n".join((pg.extract_text() or "") for pg in pdf.pages)


def bank_salary_credits(path):
    """Returns list of credit amounts whose narration looks like salary."""
    raw = pd.read_csv(path, dtype=str, keep_default_na=False)
    cols = {c.lower(): c for c in raw.columns}
    narr = next(c for k, c in cols.items() if "narr" in k or "desc" in k)
    dep = next(c for k, c in cols.items() if "deposit" in k or "credit" in k)
    out = []
    for n, d in zip(raw[narr], raw[dep]):
        d = d.replace(",", "").strip()
        if d and re.fullmatch(r"\d+(\.\d+)?", d) and re.search(r"SALARY|SAL\b|PAYROLL", n.upper()):
            out.append(float(d))
    return out
