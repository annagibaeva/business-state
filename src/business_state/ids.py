"""Deterministic identifier and idempotency-key generation.

The idempotency key is a stable hash of (source message, event type, payload).
Re-extracting the same message with the same result produces the same key, so
the log can reject the duplicate and a replay is safe.
"""

import hashlib
import json
from typing import Any


def idempotency_key(source_message_id: str, event_type: str, payload: dict[str, Any]) -> str:
    canonical = json.dumps(
        {"m": source_message_id, "t": event_type, "p": payload},
        sort_keys=True,
        separators=(",", ":"),
        default=str,
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:16]


def event_id(n: int) -> str:
    return f"evt_{n:04d}"


def message_id(n: int) -> str:
    return f"msg_{n:04d}"


def reservation_id(n: int) -> str:
    return f"R-{n}"
