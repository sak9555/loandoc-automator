"""Automation: watch an inbox folder; every new packet sub-folder is processed and results land in the outbox.
  python -m src.watch inbox outbox        (runs until Ctrl+C)
  python -m src.watch inbox outbox --once (process what is there now and exit; use this from cron / Task Scheduler)"""
import os, sys, time
from .pipeline import process_packet


def process_inbox(inbox, outbox, done=None):
    done = set() if done is None else done; results = []
    for name in sorted(os.listdir(inbox)):
        d = os.path.join(inbox, name)
        if os.path.isdir(d) and name not in done and os.path.exists(os.path.join(d, "application.pdf")):
            results.append(process_packet(d, out_dir=outbox)); done.add(name)
    return results


def main(argv):
    inbox, outbox = argv[0], argv[1]; once = "--once" in argv; done = set()
    while True:
        for r in process_inbox(inbox, outbox, done):
            print(f"{r['case_id']}: {r['decision']} ({len(r['findings'])} finding(s))")
        if once:
            return
        time.sleep(3)


if __name__ == "__main__":
    main(sys.argv[1:])
