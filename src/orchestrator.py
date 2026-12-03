"""Orchestrator: runs the review of a loan case as a dependency graph, with a human-in-the-loop checkpoint and an audit trail.

 graph per case:   read_application ┐
                   read_salary_slip ├─(run in parallel)─> validate ─> decision
                   read_bank        │                                   │
                   read_agreement   ┘                       READY  or  AWAITING_HUMAN  --review-->  APPROVED / REJECTED / DOCS_REQUESTED

- Independent steps run concurrently (process pool for CPU-bound rule extraction, thread pool for network-bound LLM calls).
- Case state is saved as JSON after every change, so a case waiting for a reviewer survives a restart.
- Every event is appended to the case's audit log with a timestamp. Approving an escalated case REQUIRES a written note.
  python -m src.orchestrator run <packet_folder> --state state
  python -m src.orchestrator pending --state state
  python -m src.orchestrator review <case_id> approve --reviewer "Name" --note "why" --state state
"""
import argparse, asyncio, json, os, sys, time
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor
from datetime import datetime, timezone
from .readers import pdf_text, bank_salary_credits
from .extract import RuleExtractor, LLMExtractor
from .schemas import Application, SalarySlip, Agreement
from .validate import validate, validate_agreement, decision as decide
from .outputs import draft_email


# ---------- task functions (top-level so a process pool can run them) ----------
def t_extract(doc_type, path, mode):
    ex = LLMExtractor() if mode == "llm" else RuleExtractor()
    return ex.extract(doc_type, pdf_text(path)).model_dump()


def t_bank(path):
    return bank_salary_credits(path)


def t_validate(app, slip, bank, ag):
    app_m = Application(**app); slip_m = SalarySlip(**slip) if slip is not None else None
    f = validate(app_m, slip_m, bank)
    if ag is not None:
        f += validate_agreement(app_m, slip_m, Agreement(**ag))
    return f


# ---------- generic graph runner ----------
async def run_graph(nodes, pool):
    """nodes: {name: (fn, deps, build_args)}; build_args(results) -> args tuple. Returns (results, trace)."""
    loop = asyncio.get_running_loop(); results, trace, t0 = {}, {}, time.perf_counter(); tasks = {}

    async def run(name):
        fn, deps, build = nodes[name]
        await asyncio.gather(*(tasks[d] for d in deps))
        trace[name] = {"start": round(time.perf_counter() - t0, 4)}
        results[name] = await loop.run_in_executor(pool, fn, *build(results))
        trace[name]["end"] = round(time.perf_counter() - t0, 4)

    for n in nodes:
        tasks[n] = asyncio.ensure_future(run(n))
    await asyncio.gather(*tasks.values())
    return results, trace


def case_graph(folder, mode="rules"):
    p = lambda f: os.path.join(folder, f); has = lambda f: os.path.exists(p(f)); g = {}
    g["read_application"] = (t_extract, [], lambda r: ("application", p("application.pdf"), mode))
    if has("salary_slip.pdf"):
        g["read_salary_slip"] = (t_extract, [], lambda r: ("salary_slip", p("salary_slip.pdf"), mode))
    if has("bank_statement.csv"):
        g["read_bank"] = (t_bank, [], lambda r: (p("bank_statement.csv"),))
    if has("loan_agreement.pdf"):
        g["read_agreement"] = (t_extract, [], lambda r: ("agreement", p("loan_agreement.pdf"), mode))
    deps = list(g)
    g["validate"] = (t_validate, deps, lambda r: (r["read_application"], r.get("read_salary_slip"), r.get("read_bank"), r.get("read_agreement")))
    return g


# ---------- case state, audit trail, human checkpoint ----------
def _now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _path(state_dir, case_id):
    return os.path.join(state_dir, f"{case_id}.json")


def save(state_dir, st):
    os.makedirs(state_dir, exist_ok=True); tmp = _path(state_dir, st["case_id"]) + ".tmp"
    json.dump(st, open(tmp, "w"), indent=2); os.replace(tmp, _path(state_dir, st["case_id"]))


def load(state_dir, case_id):
    return json.load(open(_path(state_dir, case_id)))


def _event(st, event, **detail):
    st["audit"].append({"ts": _now(), "event": event, **detail})


async def process_case(folder, state_dir, pool, mode="rules"):
    case_id = os.path.basename(os.path.normpath(folder)); st = {"case_id": case_id, "status": "PROCESSING", "audit": []}; _event(st, "received", folder=folder)
    results, trace = await run_graph(case_graph(folder, mode), pool)
    findings = results["validate"]; dec = decide(findings)
    st.update(decision=decision_label(dec), findings=findings, trace=trace,
              extracted={"application": results["read_application"], "salary_slip": results.get("read_salary_slip"), "agreement": results.get("read_agreement"), "bank_salary_credits": results.get("read_bank")}, email_draft=draft_email(results["read_application"].get("applicant_name"), findings))
    st["status"] = "READY" if dec == "READY_FOR_REVIEW" else "AWAITING_HUMAN"
    _event(st, "checks_complete", decision=dec, findings=[f["code"] for f in findings]); _event(st, "paused_for_human" if st["status"] == "AWAITING_HUMAN" else "auto_ready")
    save(state_dir, st); return st


def decision_label(d):
    return d


ACTIONS = {"approve": "APPROVED", "reject": "REJECTED", "request_documents": "DOCS_REQUESTED"}


def review_case(state_dir, case_id, action, reviewer, note=""):
    st = load(state_dir, case_id)
    if st["status"] != "AWAITING_HUMAN":
        raise ValueError(f"case {case_id} is {st['status']}, not awaiting review")
    if action not in ACTIONS:
        raise ValueError(f"action must be one of {sorted(ACTIONS)}")
    if not reviewer.strip():
        raise ValueError("reviewer name is required")
    if action == "approve" and any(f["severity"] == "high" for f in st["findings"]) and len(note.strip()) < 10:
        raise ValueError("approving a case with high-severity findings needs a written note (10+ characters)")
    st["status"] = ACTIONS[action]; _event(st, "human_review", action=action, reviewer=reviewer, note=note); save(state_dir, st); return st


def pending(state_dir):
    if not os.path.isdir(state_dir):
        return []
    out = [json.load(open(os.path.join(state_dir, f))) for f in sorted(os.listdir(state_dir)) if f.endswith(".json")]
    return [s for s in out if s["status"] == "AWAITING_HUMAN"]


async def process_batch(folders, state_dir, workers=2, mode="rules", kind=None):
    Pool = ThreadPoolExecutor if (kind == "thread" or mode == "llm") else ProcessPoolExecutor      # network-bound -> threads, CPU-bound -> processes
    with Pool(max_workers=workers) as pool:
        return await asyncio.gather(*(process_case(f, state_dir, pool, mode) for f in folders))


def main(argv=None):
    ap = argparse.ArgumentParser(); sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run"); r.add_argument("folder"); r.add_argument("--state", default="state"); r.add_argument("--mode", default="rules")
    sub.add_parser("pending").add_argument("--state", default="state")
    v = sub.add_parser("review"); v.add_argument("case_id"); v.add_argument("action"); v.add_argument("--reviewer", required=True); v.add_argument("--note", default=""); v.add_argument("--state", default="state")
    a = ap.parse_args(argv)
    if a.cmd == "run":
        st = asyncio.run(process_batch([a.folder], a.state, 1, a.mode))[0]; print(st["case_id"], st["status"], st["decision"], [f["code"] for f in st["findings"]])
    elif a.cmd == "pending":
        for s in pending(a.state):
            print(s["case_id"], s["decision"], [f["code"] for f in s["findings"]])
    else:
        print(review_case(a.state, a.case_id, a.action, a.reviewer, a.note)["status"])


if __name__ == "__main__":
    main()
