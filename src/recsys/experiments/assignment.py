"""Deterministic, stateless A/B assignment."""
import hashlib
from datetime import datetime, timezone


def assign(user_id, experiment: dict, now: datetime | None = None) -> str | None:
    """Return the group name, or None if the user is not in the experiment."""
    now = now or datetime.now(timezone.utc)
    if not experiment.get("enabled"):
        return None
    if not datetime.fromisoformat(experiment["start"]) <= now < datetime.fromisoformat(experiment["end"]):
        return None
    if user_id in experiment.get("excluded_users", []):
        return None
    allocation = experiment["allocation"]
    if abs(sum(allocation.values()) - 1) > 1e-9:
        raise ValueError("allocation must sum to 1")
    digest = hashlib.sha256(f"{experiment['id']}:{user_id}".encode()).digest()
    point = int.from_bytes(digest[:8], "big") / 2**64
    cumulative = 0.0
    for group, share in allocation.items():
        cumulative += share
        if point < cumulative:
            return group
    return list(allocation)[-1]
