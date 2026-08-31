from business_state.clock import ist
from business_state.health import HEALTH_THRESHOLD, corrupt, explain, health, is_healthy
from business_state.state import Evidence

NOW = ist(2026, 8, 20, 9)


def _fresh() -> Evidence:
    return Evidence(
        last_observed_at=ist(2026, 8, 20, 8),
        last_observed_qty=5,
        observation_count=3,
        seller_confirmed=True,
        mutations_since_observation=0,
    )


def test_fresh_seller_confirmed_evidence_is_healthy():
    assert health(_fresh(), NOW) > 0.9
    assert is_healthy(_fresh(), NOW) is True


def test_never_observed_evidence_is_zero():
    assert health(Evidence(), NOW) == 0.0
    assert is_healthy(Evidence(), NOW) is False


def test_staleness_lowers_health_monotonically():
    recent = health(_fresh(), NOW)
    stale = health(_fresh().model_copy(update={"last_observed_at": ist(2026, 8, 14, 8)}), NOW)
    assert stale < recent


def test_drift_lowers_health_monotonically():
    clean = health(_fresh(), NOW)
    drifted = health(_fresh().model_copy(update={"mutations_since_observation": 4}), NOW)
    assert drifted < clean


def test_explain_terms_sum_to_the_score():
    terms = explain(_fresh(), NOW)
    assert round(sum(terms.values()), 3) == health(_fresh(), NOW)
    assert set(terms) == {"recency", "corroboration", "seller_confirmed", "drift"}


def test_corrupt_pushes_evidence_below_threshold():
    corrupted = corrupt(_fresh(), NOW)
    assert health(corrupted, NOW) < HEALTH_THRESHOLD
    assert is_healthy(corrupted, NOW) is False


def test_health_is_bounded():
    assert 0.0 <= health(_fresh(), NOW) <= 1.0
    assert 0.0 <= health(corrupt(_fresh(), NOW), NOW) <= 1.0
