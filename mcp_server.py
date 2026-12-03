"""MCP server: lets an AI assistant (Claude Desktop, etc.) call the loan-document checks as tools.
  python mcp_server.py                      (stdio transport)
Tools read local packet folders only; nothing is uploaded anywhere by this server."""
from mcp.server.mcpserver import MCPServer
from src.pipeline import process_packet
from src.validate import validate, decision
from src.schemas import Application, SalarySlip

mcp = MCPServer("loandoc-automator")


@mcp.tool()
def review_packet(folder: str, out_dir: str = "") -> dict:
    """Review a loan packet folder (application.pdf, salary_slip.pdf, bank_statement.csv). Returns decision, findings and a draft customer email."""
    return process_packet(folder, out_dir=out_dir or None)


@mcp.tool()
def check_fields(application: dict, salary_slip: dict, bank_salary_credits: list[float]) -> dict:
    """Run only the cross-document rules on already-extracted fields."""
    f = validate(Application(**application), SalarySlip(**salary_slip), bank_salary_credits)
    return {"decision": decision(f), "findings": f}


@mcp.tool()
def submit_case(folder: str, state_dir: str = "state") -> dict:
    """Run the parallel review of a packet folder and save its case state. Risky cases pause as AWAITING_HUMAN."""
    import asyncio
    from src.orchestrator import process_batch
    st = asyncio.run(process_batch([folder], state_dir, 1))[0]
    return {"case_id": st["case_id"], "status": st["status"], "decision": st["decision"], "findings": [f["code"] for f in st["findings"]]}


@mcp.tool()
def list_pending_reviews(state_dir: str = "state") -> list[dict]:
    """Cases waiting for a human reviewer."""
    from src.orchestrator import pending
    return [{"case_id": s["case_id"], "decision": s["decision"], "findings": [f["code"] for f in s["findings"]]} for s in pending(state_dir)]


@mcp.tool()
def review_case(case_id: str, action: str, reviewer: str, note: str = "", state_dir: str = "state") -> dict:
    """Record a human decision (approve | reject | request_documents). Approving a case with high-severity findings needs a written note. Use only on the reviewer's explicit instruction."""
    from src.orchestrator import review_case as rc
    st = rc(state_dir, case_id, action, reviewer, note)
    return {"case_id": case_id, "status": st["status"]}


if __name__ == "__main__":
    mcp.run()
