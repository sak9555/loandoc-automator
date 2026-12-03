# LoanDoc Automator

*Inspired by bank contract-intelligence systems such as JPMorgan's COiN, which was [reported in 2017](https://www.bloomberg.com/news/articles/2017-02-28/jpmorgan-marshals-an-army-of-developers-to-automate-high-finance) to read commercial loan agreements and save about 360,000 lawyer-hours a year. This is an independent student project with synthetic data; it is not affiliated with or based on any bank's code.*

Automates the first-pass review of a loan file: reads the application form, salary slip, bank statement and **loan agreement**, cross-checks them, extracts and risk-flags the agreement's key clauses, and produces a decision, an Excel checklist and a draft email to the customer. Built to show **GenAI used safely in a fintech workflow**: the LLM reads documents, but plain rules make every decision.

> All data here is **synthetic** (invented names, PANs and employers). No real customer documents were used.
## Screenshots

| Review queue | Portfolio analytics |
|---|---|
| ![Review queue](screenshots/01_review_queue.png) | ![Portfolio](screenshots/02_portfolio.png) |

| System quality | Audit log |
|---|---|
| ![System quality](screenshots/03_system_quality.png) | ![Audit log](screenshots/04_audit_log.png) |

All data shown is synthetic.

## How it works
```
packet folder -> readers -> extractor -> Pydantic schema -> grounding guard -> rule validators -> decision + checklist + email
                          (rules OR LLM)                     (drops invented values)   (LLM never decides)
```

- **Two extractors, one interface.** `RuleExtractor` (regex, offline) and `LLMExtractor` (Gemini / Anthropic / OpenAI over REST; set `LLM_PROVIDER`, `LLM_MODEL`, `LLM_API_KEY`). The LLM must return JSON that validates against a Pydantic schema; invalid answers are retried with the error message.
- **Grounding guard.** Any extracted value that does not literally appear in the document text is dropped, so a model cannot invent a field that reaches the checks.
- **Deterministic checks:** name match (tolerates case, initials, surname-first), PAN match, employer match, declared income vs slip, slip vs bank salary credits, slip freshness, missing documents.
- **Loan-agreement clause review:** extracts principal, rate, rate type, tenure, prepayment penalty, late fee, rate cap, personal guarantee and cross-default, then flags risky terms (prepayment penalty > 4%, late fee > 2%/month, floating rate with no cap, guarantee, cross-default) and checks the principal and borrower against the application. Clause flags go to the credit officer; they do not generate customer emails.
- **Fail-safe:** if a required field cannot be read, the case is escalated to a person (`extraction_incomplete`) instead of silently passing.
- **Automation:** folder watcher (`src/watch.py`), REST API (`api/main.py`), and an **MCP server** (`mcp_server.py`) so an AI assistant can call the checks as tools.

## Results (`python -m src.evaluate`, 300 synthetic packets, offline rule extractor)
| Check | Result |
|---|---|
| Field extraction, 2 slip layouts (13 fields) | 100% (layouts are my own, so this is expected) |
| Detecting each injected issue (8 types, 18-46 cases each) | recall 1.00, 0 false alarms |
| Clean packets wrongly flagged (name variants included) | 0 / 107 |
| **Unseen slip wording** (100 clean packets) | 100 routed to a person, **0 silently passed** |

### Loan agreement review (200 synthetic agreements, 2 wordings)
| Check | Result |
|---|---|
| Term extraction (10 fields) | 100% (wordings are my own, so expected) |
| 5 clause flags + 2 consistency faults (29-86 cases each) | recall 1.00, 0 false alarms |
| **Unseen agreement wording** (100 agreements) | 100 sent to a person, 0 passed silently |

The last row of the first table is the honest one: on wording the regexes were not written for, the rule extractor reads nothing, and the system hands the case to a person. That gap is what the LLM extractor is for.

## Orchestration, human checkpoint and audit trail (`src/orchestrator.py`)
Each case runs as a dependency graph: the four document reads run **in parallel**, `validate` waits for all of them, and the result decides what happens next. Clean cases become `READY`. Anything else pauses as `AWAITING_HUMAN` until a reviewer approves, rejects or requests documents. Case state is saved to JSON after every step, so a waiting case survives a restart, and every event is written to an audit log with a timestamp.
- Approving a case with high-severity findings **requires a written note**, and a decided case cannot be decided twice.
- Rule extraction (CPU-bound) runs in a process pool; LLM calls (network-bound) run in a thread pool.
- Commands: `python -m src.orchestrator run <folder>`, `pending`, `review <case_id> approve --reviewer "Name" --note "why"`. The same actions are MCP tools (`submit_case`, `list_pending_reviews`, `review_case`).

| Measured (`python -m src.benchmark`, synthetic, 2 CPU cores) | Result |
|---|---|
| 80 cases, sequential vs orchestrator | 1.10 s vs 0.74 s (**1.48x**), identical decisions |

Limits: the reviewer name is self-declared (a real system needs login and roles); the speedup is for this machine only.

## Review dashboard (`src/dashboard.py` + `src/dashboard.html`, no install needed)
```
python -m src.dashboard --inbox sample\inbox --state state
```
Open http://127.0.0.1:8000 and press **Process inbox**. Four tabs:
- **Review queue**: KPI tiles, search and status filters, severity-tagged findings, a timeline showing the parallel processing steps, extracted fields, the draft customer email, the audit trail, and approve / reject / request-documents. Approving a case with high-severity findings is blocked until a note is written.
- **Portfolio analytics**: results of the 200k-application batch run as a ranked bar chart and a monthly escalation line chart (hover for values, "Table view" for the numbers).
- **System quality**: detection rates, false alarms, the unseen-wording safety net, orchestrator speed-up and the honest limits, read from `reports/*.json`.
- **Audit log**: every event across all cases, newest first, filterable.

Light and dark themes (follows your system, with a toggle). Standard library only; listens on 127.0.0.1 only. The reviewer name is self-declared (no login), so this demonstrates the workflow and is not a production system. An end-to-end test drives it over real HTTP.

## Portfolio scale (`bigdata/`)
A batch engine applies the same rules to a whole loan portfolio, one partition at a time (each partition holds complete applications), so memory stays flat as data grows.
```
python -m bigdata.generate data 200000      # synthetic: 200k applications + ~2.8M bank transactions, partitioned CSV
python -m bigdata.batch data reports/portfolio.json
```
| Measured here (synthetic data, 2 CPU cores) | Result |
|---|---|
| 200k applications, 2.8M rows | 1.1 s, 148 MB peak memory |
| 2M applications, **28M rows (626 MB CSV)** | 10 s, 163 MB peak memory (about 2.8M rows/s) |
| Vectorised rules vs row-by-row `src/validate.py` | identical flags on 1,500 applications (`tests/test_bigdata.py`) |

`bigdata/spark_job.py` is the same job in PySpark. **I have not run it** (no Spark in my environment); run it on your machine, compare its counts with `bigdata.batch`, and only then call it tested. Honest scale note: 28M rows is large for a laptop, not "big data" in the cluster sense. The partitioned design is what makes the move to Spark straightforward.

## Honest limits
- Not yet verified by me: **(1)** `bigdata/spark_job.py` has not been run; **(2)** the live LLM call has not been run with a real key. Both are mocked or untested and are labelled as such everywhere.
- Synthetic, self-designed layouts. Real salary slips and scanned/image PDFs are far messier; **no OCR** is included.
- The LLM extractor is tested with **mocked model responses only** (retry, invalid JSON, invented value dropped). I have not measured live-model accuracy, so none is claimed.
- Risk thresholds are my judgement calls, not legal advice; real agreements are long, scanned and clause-ordered very differently. Not a legal review.
- Name matching covers case, initials and order, not transliteration or spelling errors.
- Thresholds (10% income tolerance, 62-day slip window) are judgement calls.
- This is a document-consistency screen, not a credit decision. Decisions are `READY_FOR_REVIEW`, `READY_FOR_REVIEW_WITH_FLAGS`, `REQUEST_CLARIFICATION` or `ESCALATE_TO_OFFICER`; a human decides.

## Run on Windows (VS Code terminal)
```
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
python -m pytest -q tests
python -m src.evaluate
python -m src.watch sample\inbox sample\outbox --once
uvicorn api.main:app --reload
python mcp_server.py
```
Packet folder = `application.pdf`, `salary_slip.pdf`, `bank_statement.csv`, optional `loan_agreement.pdf`. Results appear in the outbox: `*_checklist.xlsx`, `*_result.json`, `*_email.txt`.

To use a live model: `set LLM_PROVIDER=gemini`, `set LLM_MODEL=<model name>`, `set LLM_API_KEY=<your key>` (never commit the key), then run the API.

## Folder
`bigdata/` generate, batch, spark_job · `src/` dashboard, orchestrator, benchmark, schemas, synth, readers, extract, validate, outputs, pipeline, watch, evaluate · `api/main.py` · `mcp_server.py` · `tests/` · `sample/` · `reports/` · `Dockerfile` · `.github/workflows/ci.yml`
