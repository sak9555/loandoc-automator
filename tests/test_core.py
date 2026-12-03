import json, os
import numpy as np
from src.synth import make_packet, write_packet
from src.pipeline import process_packet
from src.validate import names_match, employers_match, validate
from src.extract import LLMExtractor, grounded
from src.schemas import Application, SalarySlip


def _case(tmp_path, faults=(), layout="A", seed=3):
    p = make_packet(np.random.default_rng(seed), list(faults)); d = tmp_path / "case"; write_packet(p, str(d), layout); return p, str(d)


def test_clean_packet_passes(tmp_path):
    for layout in "AB":
        _, d = _case(tmp_path / layout, layout=layout); r = process_packet(d)
        assert r["decision"] == "READY_FOR_REVIEW" and not r["findings"] and r["email_draft"] is None


def test_each_fault_is_detected(tmp_path):
    for i, f in enumerate(["name_mismatch", "employer_mismatch", "income_inflated", "salary_not_in_bank", "stale_slip", "pan_mismatch", "missing_salary_slip", "missing_bank_statement"]):
        _, d = _case(tmp_path / str(i), [f]); codes = {x["code"] for x in process_packet(d)["findings"]}
        assert f in codes, f


def test_name_and_employer_variants_do_not_false_alarm():
    assert names_match("Sakshi Kothule", "SAKSHI KOTHULE") and names_match("Sakshi D. Kothule", "Sakshi Kothule") and names_match("Kothule Sakshi", "Sakshi Kothule")
    assert not names_match("Sakshi Kothule", "Rohan Patil")
    assert employers_match("Acme Software Pvt Ltd", "ACME SOFTWARE PRIVATE LIMITED") and not employers_match("Acme Software Pvt Ltd", "Orbit Retail Pvt Ltd")


def test_unreadable_slip_goes_to_a_person_not_silently_through(tmp_path):
    _, d = _case(tmp_path, layout="N"); r = process_packet(d)
    assert r["decision"] == "ESCALATE_TO_OFFICER" and "extraction_incomplete" in {f["code"] for f in r["findings"]}


def test_outputs_written(tmp_path):
    _, d = _case(tmp_path, ["name_mismatch"]); out = tmp_path / "out"; process_packet(d, out_dir=str(out))
    assert any(f.endswith(".xlsx") for f in os.listdir(out)) and any(f.endswith("_email.txt") for f in os.listdir(out))


# ---- LLM path, with a mocked model (no network, no key) ----
def _llm_reading(p, bad=None):
    s = dict(p["salary_slip"]); s.update(bad or {}); return json.dumps(s)


def test_llm_reads_unseen_layout_and_guard_drops_invented_values(tmp_path):
    p, d = _case(tmp_path, layout="N")
    from src.readers import pdf_text
    text = pdf_text(os.path.join(d, "salary_slip.pdf"))
    ex = LLMExtractor(transport=lambda prompt: _llm_reading(p, {"gross_salary": 999999.0}))      # model invents a gross salary
    slip = ex.extract("salary_slip", text)
    assert slip.net_salary == p["salary_slip"]["net_salary"] and slip.gross_salary is None
    assert ("salary_slip", "gross_salary", 999999.0) in ex.dropped


def test_llm_retries_on_invalid_json(tmp_path):
    p, d = _case(tmp_path, layout="A"); calls = []
    from src.readers import pdf_text
    def flaky(prompt):
        calls.append(1); return "not json" if len(calls) == 1 else _llm_reading(p)
    slip = LLMExtractor(transport=flaky).extract("salary_slip", pdf_text(os.path.join(d, "salary_slip.pdf")))
    assert len(calls) == 2 and slip.employee_name == p["salary_slip"]["employee_name"]


def test_llm_that_never_returns_valid_json_gives_empty_not_invented():
    slip = LLMExtractor(transport=lambda prompt: "nope", retries=1).extract("salary_slip", "anything")
    assert slip.model_dump() == SalarySlip().model_dump()


def test_grounding():
    assert grounded(54000.0, "Gross Salary: Rs 54,000.00") and not grounded(55000.0, "Gross Salary: Rs 54,000.00")
    assert grounded("2026-11", "Pay Month: November 2026")


def test_mcp_tools_registered():
    import asyncio, mcp_server
    names = {t.name for t in asyncio.run(mcp_server.mcp.list_tools())}
    assert {"review_packet", "check_fields"} <= names


# ---- loan agreement clause review ----
def _agr(tmp_path, faults=(), style="A", seed=8):
    from src.synth import make_agreement, write_agreement
    rng = np.random.default_rng(seed); p = make_packet(rng); ag = make_agreement(rng, p, list(faults)); d = tmp_path / "ag"
    write_packet(p, str(d)); write_agreement(ag, str(d), style); return ag, str(d)


def test_agreement_terms_and_flags_match_truth(tmp_path):
    for style in "AB":
        for seed in range(6):
            ag, d = _agr(tmp_path / f"{style}{seed}", style=style, seed=seed); r = process_packet(d)
            assert {f["code"] for f in r["findings"]} == set(ag["flags"]), (style, seed)
            assert r["extracted"]["agreement"]["principal"] == ag["terms"]["principal"]


def test_agreement_faults_escalate(tmp_path):
    for f in ("agreement_principal_mismatch", "agreement_borrower_mismatch"):
        _, d = _agr(tmp_path / f, [f]); r = process_packet(d)
        assert f in {x["code"] for x in r["findings"]} and r["decision"] == "ESCALATE_TO_OFFICER"


def test_unseen_agreement_wording_goes_to_a_person(tmp_path):
    _, d = _agr(tmp_path, style="N"); r = process_packet(d)
    assert "agreement_unreadable" in {x["code"] for x in r["findings"]} and r["decision"] == "ESCALATE_TO_OFFICER"


def test_clause_flags_alone_do_not_trigger_customer_email(tmp_path):
    from src.validate import decision
    assert decision([{"code": "personal_guarantee", "severity": "low"}]) == "READY_FOR_REVIEW_WITH_FLAGS"


def test_llm_cannot_invent_a_guarantee_clause():
    from src.extract import grounded
    assert not grounded(True, "Loan of Rs 5,000 at 10% per annum.", "has_personal_guarantee")
    assert grounded(True, "The Borrower shall furnish a personal guarantee.", "has_personal_guarantee")


# ---- orchestrator: graph, human checkpoint, audit trail ----
def test_graph_runs_independent_steps_in_parallel_and_respects_dependencies():
    import asyncio, time
    from concurrent.futures import ThreadPoolExecutor
    from src.orchestrator import run_graph
    def slow(x):
        time.sleep(0.25); return x
    nodes = {"a": (slow, [], lambda r: (1,)), "b": (slow, [], lambda r: (2,)), "c": (lambda a, b: a + b, ["a", "b"], lambda r: (r["a"], r["b"]))}
    with ThreadPoolExecutor(4) as pool:
        t0 = time.perf_counter(); res, trace = asyncio.run(run_graph(nodes, pool)); took = time.perf_counter() - t0
    assert res["c"] == 3 and took < 0.45                           # two 0.25 s steps overlapped
    assert trace["c"]["start"] >= max(trace["a"]["end"], trace["b"]["end"])


def _run(tmp_path, faults=(), seed=2):
    import asyncio
    from src.orchestrator import process_batch
    rng = np.random.default_rng(seed); p = make_packet(rng, list(faults)); d = tmp_path / "case"; write_packet(p, str(d))
    return asyncio.run(process_batch([str(d)], str(tmp_path / "state"), 1))[0], str(tmp_path / "state")


def test_escalated_case_waits_for_a_human_and_survives_restart(tmp_path):
    from src.orchestrator import load, pending
    st, state = _run(tmp_path, ["name_mismatch"])
    assert st["status"] == "AWAITING_HUMAN" and [s["case_id"] for s in pending(state)] == ["case"]
    assert load(state, "case")["status"] == "AWAITING_HUMAN"          # reloaded from disk


def test_clean_case_is_ready_without_a_human(tmp_path):
    st, _ = _run(tmp_path); assert st["status"] == "READY"


def test_approving_high_severity_needs_a_note_and_everything_is_audited(tmp_path):
    import pytest
    from src.orchestrator import review_case
    _, state = _run(tmp_path, ["income_inflated"])
    with pytest.raises(ValueError):
        review_case(state, "case", "approve", "Asha")
    st = review_case(state, "case", "approve", "Asha", "Income proof checked by phone with employer")
    events = [e["event"] for e in st["audit"]]
    assert st["status"] == "APPROVED" and events == ["received", "checks_complete", "paused_for_human", "human_review"]
    with pytest.raises(ValueError):
        review_case(state, "case", "reject", "Asha", "")               # already decided


def test_mcp_review_tools_registered():
    import asyncio, mcp_server
    names = {t.name for t in asyncio.run(mcp_server.mcp.list_tools())}
    assert {"submit_case", "list_pending_reviews", "review_case"} <= names


# ---- dashboard server (standard library; tested over real HTTP) ----
def test_dashboard_end_to_end(tmp_path):
    import http.client, json, threading
    from http.server import ThreadingHTTPServer
    from src.dashboard import make_handler
    from src.synth import make_agreement, write_agreement
    inbox = tmp_path / "inbox"; rng = np.random.default_rng(6)
    for i, f in enumerate([[], ["income_inflated"]]):
        p = make_packet(rng, f); write_packet(p, str(inbox / f"c{i}")); write_agreement(make_agreement(rng, p), str(inbox / f"c{i}"))
    srv = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(str(inbox), str(tmp_path / "state"), str(tmp_path / "none.json"))); port = srv.server_address[1]
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    def call(method, path, body=None):
        c = http.client.HTTPConnection("127.0.0.1", port, timeout=20); c.request(method, path, json.dumps(body) if body is not None else None, {"Content-Type": "application/json"})
        r = c.getresponse(); return r.status, r.read().decode()
    try:
        assert call("GET", "/")[0] == 200 and "LoanDoc Review" in call("GET", "/")[1]
        assert json.loads(call("POST", "/api/run")[1])["processed"] == 2
        cases = json.loads(call("GET", "/api/cases")[1]); risky = next(c for c in cases if "income_inflated" in c["findings"])["case_id"]
        assert call("POST", f"/api/cases/{risky}/review", {"action": "approve", "reviewer": "Asha", "note": ""})[0] == 400      # note required
        code, body = call("POST", f"/api/cases/{risky}/review", {"action": "approve", "reviewer": "Asha", "note": "Verified income proof by phone"})
        assert code == 200 and json.loads(body)["status"] == "APPROVED"
        detail = json.loads(call("GET", f"/api/cases/{risky}")[1]); assert detail["extracted"]["application"]["applicant_name"]            # reviewer can see what was read
        audit = json.loads(call("GET", "/api/audit")[1]); assert any(e["event"] == "human_review" and e["reviewer"] == "Asha" for e in audit) and audit == sorted(audit, key=lambda e: e["ts"], reverse=True)
        summary = next(c for c in json.loads(call("GET", "/api/cases")[1]) if c["case_id"] == risky); assert summary["severity"]["high"] >= 1
        assert call("GET", "/api/metrics")[0] == 200
        assert call("GET", "/api/cases/..%2F..%2Fetc")[0] == 404 and call("GET", "/api/portfolio")[0] == 404
        assert json.loads(call("POST", "/api/run")[1])["processed"] == 0                                                          # nothing reprocessed
    finally:
        srv.shutdown()
