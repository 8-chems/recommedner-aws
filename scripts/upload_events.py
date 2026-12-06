"""Publish locally collected events to the Athena table without streaming or Glue jobs.

Writes analytics/recommendation_events/dt=YYYY-MM-DD/events.parquet. Re-running overwrites the same
objects, so it is safe to repeat. Set PSEUDONYM_KEY first if you want non-default pseudonyms.
"""
import argparse
import io
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
import pyarrow as pa  # noqa: E402
import pyarrow.parquet as pq  # noqa: E402

from recsys import config  # noqa: E402
from recsys.analytics.build import load_events  # noqa: E402

# Must match the Glue table in terraform/modules/analytics (dt is the partition, not a column).
SCHEMA = pa.schema([("event_id", pa.string()), ("event_type", pa.string()),
                    ("user_pseudonym", pa.string()), ("item_id", pa.int64()),
                    ("timestamp", pa.float64()), ("value", pa.float64()),
                    ("experiment_id", pa.string()), ("group", pa.string()),
                    ("model_version", pa.string())])


def partitions(events):
    """Yield (object key, parquet bytes) per day."""
    for day, frame in events.groupby("dt"):
        table = pa.Table.from_pandas(frame[SCHEMA.names], schema=SCHEMA, preserve_index=False)
        buffer = io.BytesIO()
        pq.write_table(table, buffer)
        yield f"analytics/recommendation_events/dt={day}/events.parquet", buffer.getvalue()


def upload(events, bucket: str, client) -> int:
    count = 0
    for key, body in partitions(events):
        client.put_object(Bucket=bucket, Key=key, Body=body)
        count += 1
    return count


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--bucket", required=True)
    args = parser.parse_args()
    events = load_events(config.lake())
    if events.empty:
        sys.exit("no local events: run the shop or scripts/simulate_traffic.py first")
    import boto3

    days = upload(events, args.bucket, boto3.client("s3"))
    print(f"uploaded {len(events)} events in {days} daily partitions")
