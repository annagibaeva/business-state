from business_state.catalogue import CATALOGUE, line_key
from business_state.clock import ist
from business_state.log import EventLog
from business_state.projection import opening_state, project
from business_state.schema import (
    EventType,
    OrderPlacedPayload,
    PaymentReceivedPayload,
    Provenance,
    ReservationCreatedPayload,
    StockObservedPayload,
    StockReceivedPayload,
    Variant,
    make_event,
)

M = Variant(colour="black", size="M")
KEY = line_key("SKU_014", "M")


def _event(n, type_, payload, provenance, hour):
    return make_event(
        event_id=f"evt_{n:04d}",
        type=type_,
        source_message_id=f"msg_{n:04d}",
        provenance=provenance,
        confidence=1.0,
        observed_at=ist(2026, 8, 14, hour),
        payload=payload,
    )


def _order(n, provenance, hour=19, qty=1):
    return _event(n, EventType.ORDER_PLACED,
        OrderPlacedPayload(sku_ref="black cotton kurti", variant=M, quantity=qty,
                           unit_price=1850, customer_ref="+91...42"), provenance, hour)


def _payment(n, hour=20, amount=1850):
    return _event(n, EventType.PAYMENT_RECEIVED,
        PaymentReceivedPayload(amount=amount, method="upi", customer_ref="+91...42"),
        Provenance.SYSTEM, hour)


def test_opening_state_matches_the_catalogue():
    state = opening_state(CATALOGUE, ist(2026, 8, 14, 9))
    assert state.lines[KEY].on_hand == 5
    assert state.lines[KEY].list_price == 1850


def test_customer_order_is_a_proposal_and_moves_nothing():
    state = project([_order(1, Provenance.CUSTOMER)], CATALOGUE)
    assert state.lines[KEY].on_hand == 5
    assert state.skipped_proposals == 1
    assert state.orders == {}


def test_seller_observation_sets_on_hand_absolutely():
    event = _event(1, EventType.STOCK_OBSERVED,
        StockObservedPayload(sku_ref="black cotton kurti", variant=M, quantity=3),
        Provenance.SELLER, 9)
    state = project([event], CATALOGUE)
    assert state.lines[KEY].on_hand == 3
    assert state.evidence[KEY].observation_count == 1
    assert state.evidence[KEY].seller_confirmed is True


def test_payment_decrements_stock_and_marks_the_order_paid():
    state = project([_order(1, Provenance.SELLER), _payment(2)], CATALOGUE)
    assert state.lines[KEY].on_hand == 4
    assert len(state.orders) == 1
    assert next(iter(state.orders.values())).paid is True


def test_stock_received_increments_and_counts_as_drift():
    event = _event(1, EventType.STOCK_RECEIVED,
        StockReceivedPayload(sku_ref="black cotton kurti", variant=M, quantity=20, unit_cost=720),
        Provenance.SELLER, 12)
    state = project([event], CATALOGUE)
    assert state.lines[KEY].on_hand == 25
    assert state.evidence[KEY].mutations_since_observation == 1


def test_reservation_reduces_available_but_not_on_hand():
    event = _event(1, EventType.RESERVATION_CREATED,
        ReservationCreatedPayload(reservation_id="R-882", sku_id="SKU_014", variant=M,
                                  quantity=1, ttl_seconds=600, customer_ref="+91...42"),
        Provenance.SYSTEM, 19)
    state = project([event], CATALOGUE)
    assert state.lines[KEY].on_hand == 5
    assert state.lines[KEY].reserved == 1
    assert state.lines[KEY].available == 4


def test_projection_is_order_independent_within_the_log():
    events = [_order(1, Provenance.SELLER), _payment(2)]
    log_forward = EventLog(events)
    log_backward = EventLog(list(reversed(events)))
    assert project(log_forward.ordered(), CATALOGUE) == project(log_backward.ordered(), CATALOGUE)


def test_rebuilding_from_the_log_reproduces_identical_state():
    log = EventLog([_order(1, Provenance.SELLER), _payment(2)])
    first = project(log.ordered(), CATALOGUE)
    rebuilt = project(log.ordered(), CATALOGUE)
    assert first == rebuilt
    assert first.model_dump_json() == rebuilt.model_dump_json()


def test_customer_provenance_is_refused_even_if_status_were_confirmed():
    """schema.Event already makes a confirmed customer-authored event
    impossible to construct through any exposed route (see schema.py's
    _trust_boundary validator, and the overridden model_construct/model_copy).
    This test proves the projection does not *rely* on that invariant: it
    reaches past the frozen model with object.__setattr__ (the one route
    that still works — direct assignment raises ValidationError on a frozen
    model, and model_copy(update=...) is itself blocked) to force a
    genuinely confirmed, customer-provenance event into existence, and
    checks the projection's own backstop refuses it independently.
    """
    event = _event(1, EventType.STOCK_OBSERVED,
        StockObservedPayload(sku_ref="black cotton kurti", variant=M, quantity=3),
        Provenance.SELLER, 9)
    assert event.status.value == "confirmed"
    object.__setattr__(event, "provenance", Provenance.CUSTOMER)
    assert event.provenance is Provenance.CUSTOMER
    assert event.status.value == "confirmed"

    state = project([event], CATALOGUE)
    assert state.lines[KEY].on_hand == 5
    assert state.skipped_proposals == 1
