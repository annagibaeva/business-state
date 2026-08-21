"""State health — the mechanism that localises uncertainty.

Health is derived from evidence structure, not from a model's self-reported
confidence: how recently someone looked, how many independent observations
agree, whether the seller confirmed it, and how far the projection has drifted
since anyone last looked at the shelf.

Below HEALTH_THRESHOLD the agent hedges instead of asserting, and refuses to
reserve. That is the pessimistic policy: we accept lost conversions to earn
calibration data.
"""

from __future__ import annotations

from datetime import datetime, timedelta

from business_state.clock import hours_between
from business_state.state import Evidence

HEALTH_THRESHOLD = 0.5

RECENCY_HALF_LIFE_HOURS = 48.0
CORROBORATION_TARGET = 3
DRIFT_TOLERANCE = 5

WEIGHTS = {
    "recency": 0.40,
    "corroboration": 0.20,
    "seller_confirmed": 0.20,
    "drift": 0.20,
}


def explain(evidence: Evidence, now: datetime) -> dict[str, float]:
    """Per-term contributions, already weighted. Rendered in the UI."""
    if evidence.last_observed_at is None:
        return {term: 0.0 for term in WEIGHTS}

    elapsed = hours_between(evidence.last_observed_at, now)
    recency = 0.5 ** (elapsed / RECENCY_HALF_LIFE_HOURS)
    corroboration = min(evidence.observation_count, CORROBORATION_TARGET) / CORROBORATION_TARGET
    confirmed = 1.0 if evidence.seller_confirmed else 0.0
    drift = max(0.0, 1.0 - evidence.mutations_since_observation / DRIFT_TOLERANCE)

    raw = {
        "recency": recency,
        "corroboration": corroboration,
        "seller_confirmed": confirmed,
        "drift": drift,
    }
    return {term: round(WEIGHTS[term] * value, 3) for term, value in raw.items()}


def health(evidence: Evidence, now: datetime) -> float:
    return round(sum(explain(evidence, now).values()), 3)


def is_healthy(evidence: Evidence, now: datetime) -> bool:
    return health(evidence, now) >= HEALTH_THRESHOLD


def corrupt(evidence: Evidence, now: datetime) -> Evidence:
    """Degrade evidence the way reality does — age it and add unobserved drift.

    This is what the demo toggle calls. It sets no hedge flag; health falls out
    of the same formula every other line uses.
    """
    return evidence.model_copy(
        update={
            "last_observed_at": now - timedelta(days=6),
            "observation_count": 1,
            "seller_confirmed": False,
            "mutations_since_observation": DRIFT_TOLERANCE,
        }
    )
