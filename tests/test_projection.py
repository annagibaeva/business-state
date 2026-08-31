import pytest

from business_state.catalogue import CATALOGUE, line_key
from business_state.clock import ist
from business_state.log import EventLog
from business_state.projection import _apply_payment, opening_state, project
from business_state.schema import (
    EventType,
    OrderCancelledPayload,
    OrderPlacedPayload,
    PaymentReceivedPayload,
    Provenance,
    ReservationCreatedPayload,
    StockObservedPayload,
    StockReceivedPayload,
    Variant,
    make_event,
)
from business_state.state import OrderRecord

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


def test_order_for_nonexistent_variant_creates_no_order_record():
    """SKU_014 only has S/M/L. An order for a size the catalogue does not
    carry must not become a phantom OrderRecord — that would let a later
    payment mark it paid without ever decrementing a real stock line, which
    is exactly the oversell this projection exists to prevent."""
    event = _event(1, EventType.ORDER_PLACED,
        OrderPlacedPayload(sku_ref="black cotton kurti", variant=Variant(colour="black", size="XL"),
                           quantity=1, unit_price=1850, customer_ref="+91...42"),
        Provenance.SELLER, 19)
    state = project([event], CATALOGUE)
    assert state.orders == {}
    assert state.unresolved == 1


def test_payment_against_unresolvable_line_is_orphaned_not_paid():
    """Direct unit test of the `_apply_payment` backstop: with `ORDER_PLACED`
    now refusing to create an order for a missing line, this branch is
    unreachable through `project()`'s public event-driven path — the same
    reason schema.py's frozen-model bypass needed `object.__setattr__` to
    reach. Building the OrderRecord by hand and calling `_apply_payment`
    directly is the honest way to prove the guard itself works, rather than
    asserting on a scenario the rest of the fix has made impossible to
    reach."""
    state = project([], CATALOGUE)
    order = OrderRecord(
        order_ref="o_bad",
        sku_id="SKU_014",
        variant_key="XL",  # not a real SKU_014 variant
        quantity=1,
        unit_price=1850,
        customer_ref="+91...42",
        placed_at=ist(2026, 8, 14, 19),
    )
    _apply_payment(state, order)
    assert state.orphan_payments == 1
    assert order.paid is False
    assert state.lines[KEY].on_hand == 5


def test_ambiguous_fallback_reference_moves_no_stock():
    """"black kurti" fuzzy-matches SKU_014 at 0.76 with SKU_019 reported as
    an alternative — genuinely ambiguous. The fallback must refuse rather
    than silently mutate SKU_014's line on a guess."""
    event = _event(1, EventType.STOCK_OBSERVED,
        StockObservedPayload(sku_ref="black kurti", variant=M, quantity=3),
        Provenance.SELLER, 9)
    state = project([event], CATALOGUE)
    assert state.lines[KEY].on_hand == 5
    assert state.unresolved == 1


def test_ambiguous_customer_ref_payment_is_refused_not_guessed():
    """Two different customers each have an unpaid order. A payment with no
    order_ref and no customer_ref cannot be safely attributed to either —
    max() on a placed_at tie would otherwise pick one arbitrarily."""
    order_a = _order(1, Provenance.SELLER, hour=19)
    order_b = _event(2, EventType.ORDER_PLACED,
        OrderPlacedPayload(sku_ref="black cotton kurti", variant=M, quantity=1,
                           unit_price=1850, customer_ref="+91...99"),
        Provenance.SELLER, 19)
    payment = _event(3, EventType.PAYMENT_RECEIVED,
        PaymentReceivedPayload(amount=1850, method="upi", customer_ref=None),
        Provenance.SYSTEM, 20)

    state = project([order_a, order_b, payment], CATALOGUE)

    assert state.orphan_payments == 1
    assert all(not order.paid for order in state.orders.values())


def test_confirmed_unpaid_order_reduces_available_but_not_on_hand():
    """A seller-recorded order that hasn't been paid yet still owes the
    units — `committed` is the hard-constraint pool that reflects that,
    separate from `reserved` (which only a UI hold touches)."""
    state = project([_order(1, Provenance.SELLER)], CATALOGUE)
    assert state.lines[KEY].on_hand == 5
    assert state.lines[KEY].committed == 1
    assert state.lines[KEY].available == 4


def test_paying_an_order_does_not_double_decrement_committed():
    """Once paid, `on_hand` itself has dropped by the order's quantity, so
    `committed` must be released — otherwise the same unit would be
    subtracted from `available` twice."""
    state = project([_order(1, Provenance.SELLER), _payment(2)], CATALOGUE)
    assert state.lines[KEY].on_hand == 4
    assert state.lines[KEY].committed == 0
    assert state.lines[KEY].available == 4


def test_payment_with_explicit_order_ref_decrements_once():
    order = _order(1, Provenance.SELLER)
    payment = _event(2, EventType.PAYMENT_RECEIVED,
        PaymentReceivedPayload(order_ref="o_01", amount=1850, method="upi",
                               customer_ref="+91...42"),
        Provenance.SYSTEM, 20)
    state = project([order, payment], CATALOGUE)
    assert state.lines[KEY].on_hand == 4
    assert next(iter(state.orders.values())).paid is True
    assert state.orphan_payments == 0


def test_second_payment_on_the_same_order_ref_does_not_decrement_again():
    """The critical-severity fix: an advance then the balance ('500
    advance', 'baaki de diya'), or any extractor emitting two payment
    events for one order, must not decrement stock twice for a single
    order's quantity. `_link_payment` (the no-order_ref path) already
    filters `not order.paid`; the explicit-order_ref path bypassed it."""
    order = _order(1, Provenance.SELLER, qty=2)
    payment_a = _event(2, EventType.PAYMENT_RECEIVED,
        PaymentReceivedPayload(order_ref="o_01", amount=500, method="upi",
                               customer_ref="+91...42"),
        Provenance.SYSTEM, 20)
    payment_b = _event(3, EventType.PAYMENT_RECEIVED,
        PaymentReceivedPayload(order_ref="o_01", amount=1350, method="upi",
                               customer_ref="+91...42"),
        Provenance.SYSTEM, 21)
    state = project([order, payment_a, payment_b], CATALOGUE)
    assert state.lines[KEY].on_hand == 3  # decremented once, for qty=2, not twice
    assert state.orphan_payments == 1
    assert next(iter(state.orders.values())).paid is True


def test_on_hand_never_goes_negative_from_repeated_payments_on_one_order():
    order = _order(1, Provenance.SELLER, qty=2)
    payments = [
        _event(n, EventType.PAYMENT_RECEIVED,
            PaymentReceivedPayload(order_ref="o_01", amount=925, method="upi",
                                   customer_ref="+91...42"),
            Provenance.SYSTEM, 19 + (n - 2))
        for n in range(2, 6)
    ]
    state = project([order, *payments], CATALOGUE)
    assert state.lines[KEY].on_hand == 3
    assert state.lines[KEY].on_hand >= 0
    assert state.orphan_payments == 3


def test_payment_for_more_than_on_hand_is_refused_not_oversold():
    """qty=9 against 5 on hand: applying the decrement anyway would drive
    on_hand to -4, the exact oversell this projection exists to prevent.
    Refuse rather than guess at a partial fulfilment — leave the order
    unpaid, on_hand untouched, and count it as a payment we could not
    apply."""
    order = _order(1, Provenance.SELLER, qty=9)
    payment = _payment(2)
    state = project([order, payment], CATALOGUE)
    assert state.lines[KEY].on_hand == 5
    assert state.lines[KEY].on_hand >= 0
    assert next(iter(state.orders.values())).paid is False
    assert state.orphan_payments == 1


def test_payment_within_stock_still_decrements_exactly_once():
    order = _order(1, Provenance.SELLER, qty=3)
    payment = _payment(2)
    state = project([order, payment], CATALOGUE)
    assert state.lines[KEY].on_hand == 2
    assert next(iter(state.orders.values())).paid is True
    assert state.orphan_payments == 0


def test_cancelling_an_unpaid_order_restores_availability():
    order = _order(1, Provenance.SELLER)
    cancel = _event(2, EventType.ORDER_CANCELLED,
        OrderCancelledPayload(order_ref="o_01"), Provenance.SELLER, 20)
    state = project([order, cancel], CATALOGUE)
    assert state.lines[KEY].on_hand == 5
    assert state.lines[KEY].committed == 0
    assert state.lines[KEY].available == 5


def test_cancelling_a_paid_order_refunds_on_hand_without_touching_committed_again():
    order = _order(1, Provenance.SELLER)
    payment = _payment(2)
    cancel = _event(3, EventType.ORDER_CANCELLED,
        OrderCancelledPayload(order_ref="o_01"), Provenance.SELLER, 21)
    state = project([order, payment, cancel], CATALOGUE)
    assert state.lines[KEY].on_hand == 5  # decremented on payment, refunded on cancel
    assert state.lines[KEY].committed == 0  # released on payment, not touched again
    assert state.lines[KEY].available == 5


def test_order_for_the_last_unit_blocks_a_reservation_for_that_same_unit():
    """The original oversell this fix closes: a confirmed order for the
    last unit must make a reservation for that unit impossible, not merely
    unlikely — `available` is the single number both paths check against."""
    from business_state.reservations import ReservationBook, ReservationRefused

    observed = _event(1, EventType.STOCK_OBSERVED,
        StockObservedPayload(sku_ref="black cotton kurti", variant=M, quantity=1),
        Provenance.SELLER, 9)
    order = _order(2, Provenance.SELLER, hour=10)
    now = ist(2026, 8, 14, 19, 45)
    state = project([observed, order], CATALOGUE, now)

    assert state.lines[KEY].on_hand == 1
    assert state.lines[KEY].committed == 1
    assert state.lines[KEY].available == 0

    book = ReservationBook()
    with pytest.raises(ReservationRefused):
        book.create(state, "SKU_014", "M", 1, "+91...99", now)
