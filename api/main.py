"""FastAPI service: POST a packet (application.pdf, salary_slip.pdf, bank_statement.csv) -> decision + findings. Files are processed in a temp folder and deleted."""
import os, shutil, tempfile
from typing import Optional
from fastapi import FastAPI, File, UploadFile
from src.pipeline import process_packet
from src.extract import LLMExtractor, RuleExtractor

app = FastAPI(title="LoanDoc Automator", version="1.0")


@app.get("/health")
def health():
    return {"status": "ok", "extractor": "llm" if os.getenv("LLM_API_KEY") else "rules"}


@app.post("/review")
async def review(application: UploadFile = File(...), salary_slip: Optional[UploadFile] = File(None), bank_statement: Optional[UploadFile] = File(None)):
    tmp = tempfile.mkdtemp()
    try:
        for up, name in ((application, "application.pdf"), (salary_slip, "salary_slip.pdf"), (bank_statement, "bank_statement.csv")):
            if up is not None:
                with open(os.path.join(tmp, name), "wb") as fh:
                    shutil.copyfileobj(up.file, fh)
        ex = LLMExtractor() if os.getenv("LLM_API_KEY") else RuleExtractor()
        return process_packet(tmp, extractor=ex)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
