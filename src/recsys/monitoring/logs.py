"""Structured JSON logs and pseudonymous identifiers."""
import hashlib
import hmac
import json
import logging
import os
import time

SENSITIVE = {"user_id", "email", "ip", "authorization", "api_key", "name"}


def pseudonym(user_id) -> str:
    """Keyed hash. Set PSEUDONYM_KEY in every shared environment."""
    key = os.getenv("PSEUDONYM_KEY", "local-development-only").encode()
    return hmac.new(key, str(user_id).encode(), hashlib.sha256).hexdigest()[:16]


class JsonFormatter(logging.Formatter):
    def format(self, record):
        payload = {"timestamp": time.time(), "level": record.levelname, "message": record.getMessage()}
        payload.update({k: ("[redacted]" if k in SENSITIVE else v)
                        for k, v in getattr(record, "fields", {}).items()})
        if record.exc_info:
            payload["error_type"] = record.exc_info[0].__name__
        return json.dumps(payload)


def get_logger(name="recsys.api"):
    logger = logging.getLogger(name)
    if not logger.handlers:
        handler = logging.StreamHandler()
        handler.setFormatter(JsonFormatter())
        logger.addHandler(handler)
        logger.setLevel(logging.INFO)
        logger.propagate = False
    return logger


def emf(namespace: str, metrics: dict, dimensions: dict) -> str:
    """CloudWatch Embedded Metric Format line (metrics extracted from logs)."""
    return json.dumps({"_aws": {"Timestamp": int(time.time() * 1000), "CloudWatchMetrics": [
        {"Namespace": namespace, "Dimensions": [list(dimensions)],
         "Metrics": [{"Name": k} for k in metrics]}]}, **dimensions, **metrics})
