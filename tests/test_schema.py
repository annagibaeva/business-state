import pytest
from pydantic import ValidationError

from business_state.clock import ist
from business_state.schema import (
    EXTRACTABLE,
    STATE_MUTATING,
    Event,
    EventType,
    OrderPlacedPayload,
    Provenance,
    Resolution,
    Status,
    StockObservedPayload,
    Variant,
    make_event,
    status_for,
)


def _order_payload() -> OrderPlacedPayload:
    return OrderPlacedPayload(
        sku_ref="black kurti",
        variant=Variant(colour="black", size="M"),
        quantity=1,
        unit_price=1850,
        customer_ref="+91XXXXXXXX42",
    )


def test_customer_provenance_forces_proposal_status():
    assert status_for(Provenance.CUSTOMER) is Status.PROPOSAL
    assert status_for(Provenance.SELLER) is Status.CONFIRMED
    assert status_for(Provenance.SYSTEM) is Status.CONFIRMED


def test_confirmed_customer_event_cannot_be_constructed():
    with pytest.raises(ValidationError, match="customer-authored"):
        Event(
            event_id="evt_0001",
            type=EventType.ORDER_PLACED,
            source_message_id="msg_0001",
            provenance=Provenance.CUSTOMER,
            status=Status.CONFIRMED,
            extractor_version="v0.1",
            confidence=0.9,
            observed_at=ist(2026, 8, 14, 19, 42),
            idempotency_key="deadbeefdeadbeef",
            payload=_order_payload(),
        )


def test_payload_kind_must_match_event_type():
    with pytest.raises(ValidationError, match="does not match"):
        make_event(
            event_id="evt_0001",
            type=EventType.STOCK_OBSERVED,
            source_message_id="msg_0001",
            provenance=Provenance.SELLER,
            confidence=0.9,
            observed_at=ist(2026, 8, 14, 19, 42),
            payload=_order_payload(),
        )


def test_make_event_derives_status_and_idempotency_key():
    event = make_event(
        event_id="evt_0001",
        type=EventType.ORDER_PLACED,
        source_message_id="msg_0117",
        provenance=Provenance.CUSTOMER,
        confidence=0.86,
        observed_at=ist(2026, 8, 14, 19, 42),
        payload=_order_payload(),
        resolution=Resolution(sku_id="SKU_014", method="fuzzy_match", confidence=0.71, alternatives=["SKU_019"]),
    )
    assert event.status is Status.PROPOSAL
    assert len(event.idempotency_key) == 16
    assert event.resolution.alternatives == ["SKU_019"]


def test_make_event_is_idempotent_for_identical_input():
    kwargs = dict(
        event_id="evt_0001",
        type=EventType.ORDER_PLACED,
        source_message_id="msg_0117",
        provenance=Provenance.CUSTOMER,
        confidence=0.86,
        observed_at=ist(2026, 8, 14, 19, 42),
        payload=_order_payload(),
    )
    assert make_event(**kwargs).idempotency_key == make_event(**{**kwargs, "event_id": "evt_0002"}).idempotency_key


def test_unknown_fields_are_rejected():
    with pytest.raises(ValidationError):
        Variant(colour="black", size="M", fabric="cotton")


def test_negative_quantity_is_rejected():
    with pytest.raises(ValidationError):
        StockObservedPayload(sku_ref="black kurti", variant=Variant(size="M"), quantity=-1)


def test_event_type_sets_are_coherent():
    assert EventType.PRICE_QUOTED in EXTRACTABLE
    assert EventType.RESERVATION_CREATED not in EXTRACTABLE
    assert EXTRACTABLE <= STATE_MUTATING


def _confirmed_seller_event() -> Event:
    return make_event(
        event_id="evt_0001",
        type=EventType.ORDER_PLACED,
        source_message_id="msg_0001",
        provenance=Provenance.SELLER,
        confidence=0.95,
        observed_at=ist(2026, 8, 14, 19, 42),
        payload=_order_payload(),
    )


def test_model_construct_bypass_is_blocked():
    with pytest.raises(TypeError, match="make_event"):
        Event.model_construct(
            event_id="evt_0001",
            type=EventType.ORDER_PLACED,
            source_message_id="msg_0001",
            provenance=Provenance.CUSTOMER,
            status=Status.CONFIRMED,
            extractor_version="v0.1",
            confidence=0.9,
            observed_at=ist(2026, 8, 14, 19, 42),
            idempotency_key="deadbeefdeadbeef",
            payload=_order_payload(),
        )


def test_model_copy_with_update_bypass_is_blocked():
    event = _confirmed_seller_event()
    with pytest.raises(TypeError, match="make_event"):
        event.model_copy(update={"provenance": Provenance.CUSTOMER})


def test_attribute_assignment_bypass_is_blocked():
    event = _confirmed_seller_event()
    with pytest.raises(ValidationError, match="frozen"):
        event.provenance = Provenance.CUSTOMER


def test_model_copy_without_update_still_works():
    event = _confirmed_seller_event()
    copy = event.model_copy()
    assert copy == event
