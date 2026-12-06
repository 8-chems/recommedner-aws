"""Kinesis -> Lambda. Invalid events go to SQS; transient failures are retried by Kinesis.

Requires 'ReportBatchItemFailures' on the event source mapping.
"""

import base64
import json
import logging
import os
import time

from .schema import InvalidEvent, validate_event
from .store import DynamoStore

log = logging.getLogger()
log.setLevel(logging.INFO)
_clients = None


def _default_clients():
    global _clients
    if _clients is None:
        import boto3

        table = boto3.resource("dynamodb").Table(os.environ["FEATURE_TABLE"])
        _clients = (DynamoStore(table), boto3.client("sqs"), os.environ["DLQ_URL"])
    return _clients


def handler(event, context=None, clients=None):
    store, sqs, dlq = clients or _default_clients()
    stats = {"processed": 0, "duplicates": 0, "invalid": 0, "failed": 0}
    failures, max_lag = [], 0.0
    for record in event.get("Records", []):
        seq = record["kinesis"]["sequenceNumber"]
        try:
            raw = base64.b64decode(record["kinesis"]["data"])
            try:
                e = validate_event(json.loads(raw))
            except (InvalidEvent, json.JSONDecodeError, UnicodeDecodeError) as err:
                sqs.send_message(
                    QueueUrl=dlq,
                    MessageBody=json.dumps({"reason": str(err)[:200], "data": record["kinesis"]["data"]}),
                )
                stats["invalid"] += 1
                continue
            stats["processed" if store.put(e) else "duplicates"] += 1
            max_lag = max(max_lag, time.time() - e["timestamp"])
        except Exception:
            log.exception("processing failed for sequence %s", seq)
            stats["failed"] += 1
            failures.append({"itemIdentifier": seq})
            break  # Kinesis retries from the first failed record, preserving order
    # CloudWatch Embedded Metric Format
    log.info(
        json.dumps(
            {
                "_aws": {
                    "Timestamp": int(time.time() * 1000),
                    "CloudWatchMetrics": [
                        {
                            "Namespace": "Recsys/Streaming",
                            "Dimensions": [[]],
                            "Metrics": [{"Name": n} for n in [*stats, "max_lag_seconds"]],
                        }
                    ],
                },
                **stats,
                "max_lag_seconds": round(max_lag, 3),
            }
        )
    )
    return {"batchItemFailures": failures}
