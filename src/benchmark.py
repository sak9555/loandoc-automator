"""python -m src.benchmark  - measured speed: sequential review vs the parallel orchestrator, on SYNTHETIC packets (this machine only)."""
import asyncio, json, os, shutil, tempfile, time
import numpy as np
from .synth import make_packet, write_packet, make_agreement, write_agreement
from .pipeline import process_packet
from .orchestrator import process_batch


def main(n=80, workers=2):
    rng = np.random.default_rng(31); t = tempfile.mkdtemp(); folders = []
    for i in range(n):
        p = make_packet(rng); d = os.path.join(t, f"c{i}"); write_packet(p, d); write_agreement(make_agreement(rng, p), d); folders.append(d)
    t0 = time.perf_counter(); seq = [process_packet(f) for f in folders]; t_seq = time.perf_counter() - t0
    t0 = time.perf_counter(); par = asyncio.run(process_batch(folders, os.path.join(t, "state"), workers)); t_par = time.perf_counter() - t0
    same = all(a["decision"] == b["decision"] and {x["code"] for x in a["findings"]} == {x["code"] for x in b["findings"]} for a, b in zip(seq, par))
    out = {"data": "SYNTHETIC packets, 4 documents each", "cases": n, "workers": workers, "cpu_cores": os.cpu_count(), "sequential_seconds": round(t_seq, 2),
           "orchestrator_seconds": round(t_par, 2), "speedup": round(t_seq / t_par, 2), "same_decisions_as_sequential": same,
           "note": "speedup depends on core count and on process start-up cost; it is measured on one machine, not a general claim"}
    os.makedirs("reports", exist_ok=True); json.dump(out, open("reports/orchestrator_benchmark.json", "w"), indent=2); print(json.dumps(out, indent=2)); shutil.rmtree(t, ignore_errors=True)


if __name__ == "__main__":
    main()
