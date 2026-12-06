"""Local simulation: a JSONL file as the queue. NOT equivalent to Kinesis (no shards,
no ordering guarantees across writers, no managed retention or scaling)."""

import json
import time
from pathlib import Path

from .schema import InvalidEvent, validate_event


def publish(queue: Path, events: list):
    queue.parent.mkdir(parents=True, exist_ok=True)
    with open(queue, "a") as f:
        for e in events:
            f.write(json.dumps(e) + "\n")


def consume(queue: Path, store, lake: Path, retries=3, backoff=0.1) -> dict:
    """Process lines past the stored offset. Writes bronze events partitioned by date/type."""
    offset_file = queue.with_suffix(".offset")
    offset = int(offset_file.read_text()) if offset_file.exists() else 0
    stats = {"processed": 0, "duplicates": 0, "invalid": 0, "failed": 0}
    if not queue.exists():
        return stats
    with open(queue) as f:
        f.seek(offset)
        while line := f.readline():
            if not line.endswith("\n"):
                break  # partially written line: read it next time
            try:
                e = validate_event(json.loads(line))
            except (InvalidEvent, json.JSONDecodeError) as err:
                _append(queue.with_suffix(".dlq"), {"reason": str(err), "data": line.strip()})
                stats["invalid"] += 1
            else:
                for attempt in range(retries):
                    try:
                        # Archive before marking as seen: a crash can duplicate a line
                        # (removed downstream by event_id) but cannot lose one.
                        day = time.strftime("%Y-%m-%d", time.gmtime(e["timestamp"]))
                        _append(
                            lake
                            / "bronze"
                            / "events"
                            / f"dt={day}"
                            / f"event_type={e['event_type']}"
                            / "events.jsonl",
                            e,
                        )
                        stats["processed" if store.put(e) else "duplicates"] += 1
                        break
                    except Exception as err:
                        if attempt == retries - 1:
                            _append(queue.with_suffix(".dlq"), {"reason": repr(err), "data": e})
                            stats["failed"] += 1
                        else:
                            time.sleep(backoff * 2**attempt)
            offset_file.write_text(str(f.tell()))
    return stats


def _append(path: Path, obj):
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "a") as f:
        f.write(json.dumps(obj) + "\n")
