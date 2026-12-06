"""Event schema v1. Standard library only."""

import time
import uuid

EVENT_TYPES = {
    "impression",
    "click",
    "add_to_cart",
    "purchase",
    "recommendation_generated",
    "recommendation_dismissed",
}
PROFILE_TYPES = {"click", "add_to_cart", "purchase"}  # these update the user's recent history
OPTIONAL: dict[str, type | tuple[type, ...]] = {
    "item_id": int,
    "value": (int, float),
    "experiment_id": str,
    "group": str,
    "model_version": str,
}


class InvalidEvent(ValueError):
    pass


def validate_event(e: dict, now: float | None = None) -> dict:
    if not isinstance(e, dict):
        raise InvalidEvent("event must be an object")
    if e.get("schema_version") != 1:
        raise InvalidEvent("unsupported schema_version")
    try:
        uuid.UUID(str(e["event_id"]))
    except (KeyError, ValueError):
        raise InvalidEvent("event_id must be a UUID") from None
    if e.get("event_type") not in EVENT_TYPES:
        raise InvalidEvent("unknown event_type")
    if not isinstance(e.get("user_id"), int) or isinstance(e["user_id"], bool):
        raise InvalidEvent("user_id must be an integer")
    ts = e.get("timestamp")
    if not isinstance(ts, (int, float)) or not 0 < ts <= (now or time.time()) + 300:
        raise InvalidEvent("timestamp missing, invalid or in the future")
    for key, kind in OPTIONAL.items():
        if e.get(key) is not None and not isinstance(e[key], kind):
            raise InvalidEvent(f"{key} has the wrong type")
    if e["event_type"] != "recommendation_generated" and e.get("item_id") is None:
        raise InvalidEvent("item_id is required for this event_type")
    unknown = set(e) - {"schema_version", "event_id", "event_type", "user_id", "timestamp", *OPTIONAL}
    if unknown:
        raise InvalidEvent(f"unknown fields: {sorted(unknown)}")
    return e


def new_event(event_type, user_id, item_id=None, **extra) -> dict:
    return {
        "schema_version": 1,
        "event_id": str(uuid.uuid4()),
        "event_type": event_type,
        "user_id": user_id,
        "item_id": item_id,
        "timestamp": time.time(),
        **extra,
    }
