"""Local review dashboard (standard library only, no install needed).
  python -m src.dashboard --inbox sample/inbox --state state          then open http://127.0.0.1:8000
Shows the case queue, findings, extracted fields, draft email, audit trail, and lets a reviewer approve / reject / request documents.
Binds to 127.0.0.1 only. The reviewer name is self-declared (no login) - a real deployment needs authentication."""
import argparse, asyncio, json, os, re
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from .orchestrator import process_batch, review_case, load

ID_RE = re.compile(r"^[A-Za-z0-9_\-]+$")
PAGE = r"""<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>LoanDoc Review</title>
<style>:root{--bg:#0f1420;--card:#171e2e;--ink:#e8ecf5;--mute:#93a0b8;--line:#26304a;--ok:#3ecf8e;--warn:#f5b942;--bad:#ff6b6b;--accent:#6aa9ff}
@media (prefers-color-scheme:light){:root{--bg:#f4f6fb;--card:#fff;--ink:#16203a;--mute:#5b6784;--line:#dde3f0}}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--ink);font:14px/1.45 system-ui,Segoe UI,sans-serif}
header{padding:16px 20px;border-bottom:1px solid var(--line);display:flex;gap:12px;align-items:center;flex-wrap:wrap}h1{font-size:18px;margin:0;flex:1}
button{background:var(--accent);color:#06101f;border:0;border-radius:8px;padding:8px 12px;font-weight:600;cursor:pointer}button.sec{background:transparent;color:var(--ink);border:1px solid var(--line)}button.bad{background:var(--bad)}button.ok{background:var(--ok)}
.stats{display:flex;gap:10px;padding:14px 20px;flex-wrap:wrap}.stat{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:10px 14px;min-width:120px}.stat b{font-size:22px;display:block}
main{display:grid;grid-template-columns:minmax(260px,360px) 1fr;gap:14px;padding:0 20px 24px}@media(max-width:800px){main{grid-template-columns:1fr}}
.card{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:14px}h2{font-size:14px;margin:0 0 10px;color:var(--mute);text-transform:uppercase;letter-spacing:.04em}
.row{padding:10px;border-radius:8px;cursor:pointer;border:1px solid transparent}.row:hover,.row.sel{border-color:var(--accent)}.row small{color:var(--mute)}
.pill{display:inline-block;padding:2px 8px;border-radius:99px;font-size:12px;font-weight:600}.AWAITING_HUMAN{background:#5a2a2a;color:var(--bad)}.READY,.APPROVED{background:#16402f;color:var(--ok)}.REJECTED{background:#5a2a2a;color:var(--bad)}.DOCS_REQUESTED{background:#51411a;color:var(--warn)}
.sev-high{color:var(--bad)}.sev-medium{color:var(--warn)}.sev-low{color:var(--mute)}table{width:100%;border-collapse:collapse}td,th{padding:6px 8px;border-bottom:1px solid var(--line);text-align:left;vertical-align:top}
textarea,input{width:100%;background:transparent;color:var(--ink);border:1px solid var(--line);border-radius:8px;padding:8px;font:inherit}pre{white-space:pre-wrap;background:var(--bg);padding:10px;border-radius:8px;margin:0}
.bar{height:8px;background:var(--line);border-radius:4px;overflow:hidden}.bar i{display:block;height:100%;background:var(--accent)}.err{color:var(--bad);margin-top:6px}.grid{display:grid;gap:14px}</style></head><body>
<header><h1>LoanDoc Review Dashboard <small style="color:var(--mute);font-weight:400">(synthetic data)</small></h1><button onclick="runInbox()">Process inbox</button><button class="sec" onclick="refresh()">Refresh</button></header>
<div class="stats" id="stats"></div>
<main><div class="grid"><div class="card"><h2>Cases</h2><div id="list">Loading…</div></div><div class="card" id="portfolio"></div></div><div class="card" id="detail"><h2>Case</h2><p style="color:var(--mute)">Pick a case on the left. Press <b>Process inbox</b> first if the list is empty.</p></div></main>
<script>
const $=id=>document.getElementById(id);const esc=s=>String(s??'').replace(/[&<>"]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]));let sel=null;
async function api(p,o){const r=await fetch(p,o);const j=await r.json();if(!r.ok)throw new Error(j.error||r.status);return j}
async function refresh(){const cs=await api('/api/cases');const c={};cs.forEach(x=>c[x.status]=(c[x.status]||0)+1);
 $('stats').innerHTML=[['Cases',cs.length],['Awaiting human',c.AWAITING_HUMAN||0],['Ready',c.READY||0],['Approved',c.APPROVED||0],['Rejected / docs requested',(c.REJECTED||0)+(c.DOCS_REQUESTED||0)]].map(([a,b])=>`<div class="stat"><b>${b}</b>${a}</div>`).join('');
 $('list').innerHTML=cs.map(x=>`<div class="row ${x.case_id===sel?'sel':''}" onclick="show('${esc(x.case_id)}')"><b>${esc(x.case_id)}</b> <span class="pill ${x.status}">${x.status.replace('_',' ')}</span><br><small>${esc(x.decision)} · ${x.findings.length} finding(s)</small></div>`).join('')||'<small>No cases yet.</small>';
 try{const p=await api('/api/portfolio');$('portfolio').innerHTML='<h2>Portfolio (batch run)</h2><small>'+p.applications.toLocaleString()+' applications, '+p.total_rows.toLocaleString()+' rows, '+p.seconds+' s'+(p.peak_memory_mb!=null?', '+p.peak_memory_mb+' MB peak':'')+'. Synthetic.</small>'+Object.entries(p.flag_rates_pct).map(([k,v])=>`<div style="margin-top:8px"><small>${k.replace(/_/g,' ')} — ${v}%</small><div class="bar"><i style="width:${Math.min(100,v)}%"></i></div></div>`).join('')}catch(e){$('portfolio').innerHTML='<h2>Portfolio</h2><small>Run <code>python -m bigdata.batch</code> to see portfolio stats here.</small>'}}
async function show(id){sel=id;const s=await api('/api/cases/'+id);const f=s.findings.map(x=>`<tr><td class="sev-${x.severity}">${x.severity}</td><td><b>${esc(x.code)}</b><br>${esc(x.message)}</td></tr>`).join('')||'<tr><td colspan=2>No findings.</td></tr>';
 const ex=s.extracted||{};const fields=Object.entries(ex).filter(([k,v])=>v).map(([d,o])=>`<b>${d}</b><pre>${esc(JSON.stringify(o,null,1))}</pre>`).join('');
 const act=s.status==='AWAITING_HUMAN'?`<h2 style="margin-top:14px">Your decision</h2><input id="who" placeholder="Reviewer name"><br><br><textarea id="note" rows="2" placeholder="Note (required to approve a case with high-severity findings)"></textarea><br><br><button class="ok" onclick="act('approve')">Approve</button> <button class="bad" onclick="act('reject')">Reject</button> <button class="sec" onclick="act('request_documents')">Request documents</button><div class="err" id="err"></div>`:'';
 $('detail').innerHTML=`<h2>${esc(s.case_id)} <span class="pill ${s.status}">${s.status.replace('_',' ')}</span></h2><p>System decision: <b>${esc(s.decision)}</b></p><table>${f}</table>${act}<h2 style="margin-top:14px">Extracted fields</h2>${fields||'<small>—</small>'}${s.email_draft?`<h2 style="margin-top:14px">Draft email to customer</h2><pre>${esc(s.email_draft)}</pre>`:''}<h2 style="margin-top:14px">Audit trail</h2><table>${s.audit.map(a=>`<tr><td>${esc(a.ts.replace('T',' ').slice(0,19))}</td><td><b>${esc(a.event)}</b> ${esc(a.action||'')} ${esc(a.reviewer||'')} ${esc(a.note||'')} ${a.findings?esc(a.findings.join(', ')):''}</td></tr>`).join('')}</table>`;refresh()}
async function act(a){try{await api('/api/cases/'+sel+'/review',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({action:a,reviewer:$('who').value,note:$('note').value})});show(sel)}catch(e){$('err').textContent=e.message}}
async function runInbox(){const r=await api('/api/run',{method:'POST'});await refresh();if(!r.processed)alert('No new cases in the inbox.')}
refresh();
</script></body></html>"""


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
                    s = json.load(open(os.path.join(state, f))); out.append({"case_id": s["case_id"], "status": s["status"], "decision": s["decision"], "findings": [x["code"] for x in s["findings"]]})
            return out

        def do_GET(self):
            if self.path == "/":
                return self._send(200, PAGE, "text/html")
            if self.path == "/api/cases":
                return self._send(200, self._cases())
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
