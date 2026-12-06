"""SYNTHETIC traffic: calls the real API in-process, invents user reactions, runs the
local stream consumer. The resulting KPIs say nothing about real users."""
import argparse
import json
import random
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from fastapi.testclient import TestClient  # noqa: E402

from recsys import pipelines  # noqa: E402
from recsys.serving.app import create_app  # noqa: E402
from recsys.streaming.schema import new_event  # noqa: E402

p = argparse.ArgumentParser()
p.add_argument("--users", type=int, default=200)
p.add_argument("--seed", type=int, default=1)
args = p.parse_args()
rng = random.Random(args.seed)
client = TestClient(create_app())
sent = 0
for user in range(1, args.users + 1):
    reply = client.get(f"/recommendations/{user}")
    reply.raise_for_status()
    rec = reply.json()
    tags = {k: rec[k] for k in ("experiment_id", "group", "model_version") if rec[k]}
    events = [new_event("recommendation_generated", user, **tags)]
    for item in rec["items"]:
        events.append(new_event("impression", user, item["item_id"], **tags))
        if rng.random() < 0.08:
            events.append(new_event("click", user, item["item_id"], **tags))
            if rng.random() < 0.3:
                events.append(new_event("add_to_cart", user, item["item_id"], **tags))
                if rng.random() < 0.5:
                    events.append(new_event("purchase", user, item["item_id"],
                                            value=round(rng.uniform(5, 80), 2), **tags))
    for e in events:
        client.post("/events", json=e).raise_for_status()
    sent += len(events)
print(json.dumps({"synthetic_events_sent": sent, "consumed": pipelines.consume_events()}))
