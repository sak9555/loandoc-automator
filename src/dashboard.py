"""Local review dashboard (standard library only, no install needed).
  python -m src.dashboard --inbox sample/inbox --state state          then open http://127.0.0.1:8000
Shows the case queue, findings, extracted fields, draft email, audit trail, and lets a reviewer approve / reject / request documents.
Binds to 127.0.0.1 only. The reviewer name is self-declared (no login) - a real deployment needs authentication."""
import argparse, asyncio, json, os, re
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from .orchestrator import process_batch, review_case, load

ID_RE = re.compile(r"^[A-Za-z0-9_\-]+$")
PAGE_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "dashboard.html")


def make_handler(inbox, state, portfolio):
    class H(BaseHTTPRequestHandler):
        def _send(self, code, body, ctype="application/json"):
            data = body if isinstance(body, bytes) else (json.dumps(body) if ctype == "application/json" else body).encode()
            self.send_response(code); self.send_header("Content-Type", ctype + "; charset=utf-8"); self.send_header("Content-Length", str(len(data))); self.end_headers(); self.wfile.write(data)

        def log_message(self, *a):
            pass

        def _cases(self):
            if not os.path.isdir(state):
                return []
            out = []
            for f in sorted(os.listdir(state)):
                if f.endswith(".json"):
                    s = json.load(open(os.path.join(state, f))); sev = {"high": 0, "medium": 0, "low": 0}
                    for x in s["findings"]:
                        sev[x["severity"]] = sev.get(x["severity"], 0) + 1
                    out.append({"case_id": s["case_id"], "status": s["status"], "decision": s["decision"], "findings": [x["code"] for x in s["findings"]], "severity": sev,
                                "updated": s["audit"][-1]["ts"] if s["audit"] else ""})
            return out

        def do_GET(self):
            if self.path == "/":
                return self._send(200, open(PAGE_FILE, encoding="utf-8").read(), "text/html")
            if self.path == "/api/cases":
                return self._send(200, self._cases())
            if self.path == "/api/audit":
                ev = []
                for c in self._cases():
                    for e in load(state, c["case_id"])["audit"]:
                        ev.append({"case_id": c["case_id"], **e})
                return self._send(200, sorted(ev, key=lambda e: e["ts"], reverse=True))
            if self.path == "/api/metrics":
                rd = os.path.dirname(portfolio) or "."; out = {}
                for key, fn in (("evaluation", "metrics.json"), ("benchmark", "orchestrator_benchmark.json")):
                    fp = os.path.join(rd, fn)
                    if os.path.exists(fp):
                        out[key] = json.load(open(fp))
                return self._send(200, out)
            if self.path == "/api/portfolio":
                return self._send(200, json.load(open(portfolio))) if os.path.exists(portfolio) else self._send(404, {"error": "no portfolio report"})
            m = re.fullmatch(r"/api/cases/([^/]+)", self.path)
            if m and ID_RE.match(m.group(1)) and os.path.exists(os.path.join(state, m.group(1) + ".json")):
                s = load(state, m.group(1)); s["extracted"] = s.get("extracted"); return self._send(200, s)
            self._send(404, {"error": "not found"})

        def do_POST(self):
            n = int(self.headers.get("Content-Length") or 0); body = json.loads(self.rfile.read(n) or b"{}") if n else {}
            if self.path == "/api/run":
                done = {c["case_id"] for c in self._cases()}
                todo = [os.path.join(inbox, d) for d in sorted(os.listdir(inbox)) if d not in done and os.path.exists(os.path.join(inbox, d, "application.pdf"))] if os.path.isdir(inbox) else []
                if todo:
                    asyncio.run(process_batch(todo, state, 2, "rules", kind="thread"))
                return self._send(200, {"processed": len(todo)})
            m = re.fullmatch(r"/api/cases/([^/]+)/review", self.path)
            if m and ID_RE.match(m.group(1)) and os.path.exists(os.path.join(state, m.group(1) + ".json")):
                try:
                    st = review_case(state, m.group(1), body.get("action", ""), body.get("reviewer", ""), body.get("note", ""))
                    return self._send(200, {"status": st["status"]})
                except ValueError as e:
                    return self._send(400, {"error": str(e)})
            self._send(404, {"error": "not found"})
    return H


def serve(inbox, state, portfolio="reports/portfolio.json", port=8000):
    srv = ThreadingHTTPServer(("127.0.0.1", port), make_handler(inbox, state, portfolio)); print(f"Dashboard: http://127.0.0.1:{port}  (Ctrl+C to stop)"); srv.serve_forever()


if __name__ == "__main__":
    ap = argparse.ArgumentParser(); ap.add_argument("--inbox", default="sample/inbox"); ap.add_argument("--state", default="state"); ap.add_argument("--port", type=int, default=8000)
    a = ap.parse_args(); serve(a.inbox, a.state, port=a.port)
