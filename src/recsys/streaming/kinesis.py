"""Publish validated events to Kinesis, retrying only the records that failed."""

import json
import time

from .schema import validate_event


def publish_kinesis(client, stream: str, events: list, retries=4):
    records = [
        {"Data": (json.dumps(validate_event(e)) + "\n").encode(), "PartitionKey": str(e["user_id"])}
        for e in events
    ]
    for start in range(0, len(records), 500):
        batch = records[start : start + 500]
        for attempt in range(retries):
            resp = client.put_records(StreamName=stream, Records=batch)
            batch = [r for r, res in zip(batch, resp["Records"]) if "ErrorCode" in res]
            if not batch:
                break
            time.sleep(0.2 * 2**attempt)
        if batch:
            raise RuntimeError(f"{len(batch)} records not delivered")
