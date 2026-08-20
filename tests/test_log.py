from business_state.clock import ist
from business_state.log import EventLog
from business_state.schema import EventType, Provenance, StockObservedPayload, Variant, make_event


def _observation(n: int, quantity: int, hour: int) -> object:
    return make_event(
        event_id=f"evt_{n:04d}",
        type=EventType.STOCK_OBSERVED,
        source_message_id=f"msg_{n:04d}",
        provenance=Provenance.SELLER,
        confidence=1.0,
        observed_at=ist(2026, 8, 14, hour),
        payload=StockObservedPayload(
            sku_ref="black cotton kurti", variant=Variant(size="M"), quantity=quantity
        ),
    )


def test_append_returns_true_for_new_event():
    log = EventLog()
    assert log.append(_observation(1, 5, 9)) is True
    assert len(log) == 1


def test_append_rejects_duplicate_idempotency_key():
    log = EventLog()
    log.append(_observation(1, 5, 9))
    assert log.append(_observation(1, 5, 9)) is False
    assert len(log) == 1


def test_replaying_the_whole_log_is_a_no_op():
    log = EventLog()
    log.extend([_observation(1, 5, 9), _observation(2, 4, 11)])
    added = log.extend(list(log.events()))
    assert added == 0
    assert len(log) == 2


def test_ordered_sorts_by_observed_at_not_arrival():
    log = EventLog()
    log.append(_observation(2, 4, 18))
    log.append(_observation(1, 5, 9))
    assert [e.event_id for e in log.ordered()] == ["evt_0001", "evt_0002"]
    assert [e.event_id for e in log.events()] == ["evt_0002", "evt_0001"]


def test_events_returns_an_immutable_snapshot():
    log = EventLog()
    log.append(_observation(1, 5, 9))
    snapshot = log.events()
    log.append(_observation(2, 4, 11))
    assert len(snapshot) == 1
