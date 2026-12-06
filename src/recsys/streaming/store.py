"""Online feature stores. One record per event, so writes are naturally idempotent."""

import sqlite3
import time
from decimal import Decimal
from pathlib import Path

from .schema import PROFILE_TYPES


class SQLiteStore:
    def __init__(self, path):
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.path = str(path)
        with self._db() as db:
            db.execute(
                "CREATE TABLE IF NOT EXISTS events(event_id TEXT PRIMARY KEY, user_id INT,"
                " item_id INT, event_type TEXT, ts REAL)"
            )
            db.execute("CREATE INDEX IF NOT EXISTS by_user ON events(user_id, ts)")

    def _db(self):
        return sqlite3.connect(self.path, timeout=10)

    def put(self, e) -> bool:
        """False if this event_id was already stored."""
        with self._db() as db:
            cur = db.execute(
                "INSERT OR IGNORE INTO events VALUES(?,?,?,?,?)",
                (e["event_id"], e["user_id"], e.get("item_id"), e["event_type"], e["timestamp"]),
            )
            return cur.rowcount == 1

    def recent_items(self, user_id, n=20) -> list:
        marks = ",".join("?" * len(PROFILE_TYPES))
        with self._db() as db:
            rows = db.execute(
                f"SELECT item_id FROM events WHERE user_id=? AND event_type IN ({marks})"
                " ORDER BY ts DESC LIMIT ?",
                (user_id, *PROFILE_TYPES, n),
            ).fetchall()
        return [r[0] for r in reversed(rows)]


class DynamoStore:
    """Table keys: pk (user, string), sk (timestamp#event_id, string). TTL attribute: expires."""

    def __init__(self, table, ttl_days=30):
        self.table, self.ttl = table, ttl_days * 86400

    def put(self, e) -> bool:
        # Retries carry the same timestamp and id, hence the same key.
        item = {
            "pk": str(e["user_id"]),
            "sk": f"{e['timestamp']:017.6f}#{e['event_id']}",
            "event_type": e["event_type"],
            "expires": int(time.time()) + self.ttl,
            "ts": Decimal(str(e["timestamp"])),
        }
        if e.get("item_id") is not None:
            item["item_id"] = e["item_id"]
        try:
            self.table.put_item(Item=item, ConditionExpression="attribute_not_exists(pk)")
            return True
        except self.table.meta.client.exceptions.ConditionalCheckFailedException:
            return False

    def recent_items(self, user_id, n=20) -> list:
        from boto3.dynamodb.conditions import Key

        rows = self.table.query(
            KeyConditionExpression=Key("pk").eq(str(user_id)), ScanIndexForward=False, Limit=n * 5
        )["Items"]
        items = [int(r["item_id"]) for r in rows if r["event_type"] in PROFILE_TYPES]
        return list(reversed(items[:n]))
