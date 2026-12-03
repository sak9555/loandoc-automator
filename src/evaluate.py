"""python -m src.evaluate  - SYNTHETIC packets with known ground truth (two salary-slip layouts, name-format variants on clean cases)."""
import json, os, tempfile
from collections import defaultdict
import numpy as np
from .synth import make_dataset, write_packet, FAULTS, AGR_FAULTS, AGR_FLAGS, make_packet, make_agreement, write_agreement
from .pipeline import process_packet

NEEDS_SLIP = {"name_mismatch", "pan_mismatch", "employer_mismatch", "income_inflated", "stale_slip", "salary_not_in_bank"}


def detectable(faults):
    f = set(faults)
    if "missing_salary_slip" in f:
        f -= NEEDS_SLIP          # cannot compare against a document that is not there
    if "missing_bank_statement" in f:
        f.discard("salary_not_in_bank")
    return f


def agreement_eval(n=200, seed=21):
    """Clause extraction + risk flags on synthetic loan agreements (two wordings the rules were written for, one unseen)."""
    rng = np.random.default_rng(seed); tmp = tempfile.mkdtemp(); acc = defaultdict(lambda: [0, 0]); codes_all = AGR_FLAGS + AGR_FAULTS
    tp, fp, fn = defaultdict(int), defaultdict(int), defaultdict(int); unseen = defaultdict(int)
    for i in range(n):
        p = make_packet(rng); f = [x for x in AGR_FAULTS if rng.random() < 0.15]; ag = make_agreement(rng, p, f)
        style = "AB"[i % 2]; d = os.path.join(tmp, f"a{i}"); write_packet(p, d); write_agreement(ag, d, style)
        r = process_packet(d); got = {x["code"] for x in r["findings"]}; truth = set(ag["flags"]) | set(ag["faults"])
        for k, v in ag["terms"].items():
            acc[k][1] += 1; acc[k][0] += r["extracted"]["agreement"].get(k) == v
        for c in codes_all:
            tp[c] += c in truth and c in got; fp[c] += c not in truth and c in got; fn[c] += c in truth and c not in got
    for i in range(100):                      # unseen wording: must go to a person, not pass
        p = make_packet(rng); ag = make_agreement(rng, p); d = os.path.join(tmp, f"u{i}"); write_packet(p, d); write_agreement(ag, d, "N")
        got = {x["code"] for x in process_packet(d)["findings"]}; unseen["packets"] += 1; unseen["routed_to_manual_review"] += "agreement_unreadable" in got
    return {"packets": n, "term_extraction_accuracy": {k: round(a / b, 3) for k, (a, b) in sorted(acc.items())},
            "flag_detection": {c: {"recall": round(tp[c] / (tp[c] + fn[c]), 3) if tp[c] + fn[c] else None, "false_alarms": fp[c], "cases": tp[c] + fn[c]} for c in codes_all},
            "unseen_agreement_wording": dict(unseen)}


def main(n=300, seed=5):
    data = make_dataset(n, seed); tmp = tempfile.mkdtemp()
    tp, fp, fn = defaultdict(int), defaultdict(int), defaultdict(int)
    field_ok = defaultdict(lambda: [0, 0]); clean = clean_false_alarm = 0; dec_ok = 0
    for i, p in enumerate(data):
        layout = "AB"[i % 2]; d = os.path.join(tmp, f"c{i}"); write_packet(p, d, layout)
        r = process_packet(d); got = {f["code"] for f in r["findings"]}; truth = detectable(p["faults"])
        for c in FAULTS:
            tp[c] += c in truth and c in got; fp[c] += c not in truth and c in got; fn[c] += c in truth and c not in got
        if not p["faults"]:
            clean += 1; clean_false_alarm += bool(got)
        dec_ok += (r["decision"] == "READY_FOR_REVIEW") == (not truth)
        for doc, key in (("application", "application"), ("salary_slip", "salary_slip")):
            if r["extracted"][doc] is None:
                continue
            for k, v in p[key].items():
                field_ok[f"{doc}.{k}"][1] += 1; field_ok[f"{doc}.{k}"][0] += r["extracted"][doc].get(k) == v
    # Stress test: salary slips in a wording the rule extractor was not written for. Clean packets only.
    unseen = defaultdict(int)
    for i, p in enumerate(make_dataset(100, seed + 1, fault_rate=0.0)):
        d = os.path.join(tmp, f"n{i}"); write_packet(p, d, "N"); r = process_packet(d); codes = {f["code"] for f in r["findings"]}
        unseen["packets"] += 1; unseen["silently_passed_with_unread_fields"] += (not codes) and any(v is None for v in r["extracted"]["salary_slip"].values())
        unseen["routed_to_manual_review"] += "extraction_incomplete" in codes; unseen["read_fully_and_passed"] += not codes
    agr = agreement_eval()
    out = {"data": "SYNTHETIC loan packets with known ground truth; extraction is the offline rule extractor", "packets": n,
           "field_extraction_accuracy": {k: round(a / b, 3) for k, (a, b) in sorted(field_ok.items())},
           "issue_detection": {c: {"recall": round(tp[c] / (tp[c] + fn[c]), 3) if tp[c] + fn[c] else None, "false_alarms": fp[c], "cases": tp[c] + fn[c]} for c in FAULTS},
           "unseen_slip_wording_clean_packets": dict(unseen), "loan_agreement_review": agr, "clean_packets": clean, "clean_packets_wrongly_flagged": clean_false_alarm, "decision_ready_vs_not_accuracy": round(dec_ok / n, 3),
           "limits": ["layouts and wording are my own; real salary slips vary far more", "name variants tested: case, middle initial, surname-first; not transliteration or spelling errors",
                      "the LLM extractor is covered by mocked tests only; no live-model accuracy is claimed"]}
    os.makedirs("reports", exist_ok=True); json.dump(out, open("reports/metrics.json", "w"), indent=2); print(json.dumps(out, indent=2))


if __name__ == "__main__":
    main()
