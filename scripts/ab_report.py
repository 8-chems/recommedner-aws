"""Print the experiment report from the local events.

usage: python scripts/ab_report.py [--p95-ms 40] [--error-rate 0.001]
"""
import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from recsys import config  # noqa: E402
from recsys.analytics.build import load_events  # noqa: E402
from recsys.experiments import statistics as st  # noqa: E402
from recsys.experiments.report import analyse  # noqa: E402

parser = argparse.ArgumentParser()
parser.add_argument("--p95-ms", type=float, help="measured p95 latency of the service")
parser.add_argument("--error-rate", type=float, help="measured error rate, e.g. 0.001")
parser.add_argument("--plan", action="store_true", help="only print the required sample size")
args = parser.parse_args()
experiment = config.load("experiment")

if args.plan:
    n = st.sample_size(experiment["baseline_conversion"], experiment["mde_absolute"],
                       experiment["alpha"], experiment["power"])
    smallest = min(experiment["allocation"].values())
    equal = "" if len(set(experiment["allocation"].values())) == 1 else \
        " (formula assumes equal groups: treat as a lower bound)"
    print(f"users per group: {n}{equal}")
    print(f"exposed users needed so the smallest group reaches it: {round(n / smallest)}")
    sys.exit()

events = load_events(config.lake())
guardrails = {"p95_latency_ms": args.p95_ms, "error_rate": args.error_rate}
try:
    report = analyse(events, experiment, guardrails)
except ValueError as error:
    sys.exit(f"cannot analyse: {error}")
text = json.dumps(report, indent=2, default=float)
out = config.artifacts() / "reports" / f"{experiment['id']}.json"
out.parent.mkdir(parents=True, exist_ok=True)
out.write_text(text)
print(text)
print(f"\nDECISION: {report['decision']}\nsaved to {out}")