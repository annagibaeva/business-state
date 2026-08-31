from pathlib import Path

import pytest
from pydantic import ValidationError

from business_state.messages import LabelledEvent, Labels, load_fixture, load_labels
from business_state.schema import (
    EventType,
    PriceQuotedPayload,
    Provenance,
    StockObservedPayload,
    Variant,
)

FIXTURES = Path(__file__).resolve().parent.parent / "fixtures"


def test_slice_loads_and_has_twelve_messages():
    fixture = load_fixture(FIXTURES / "slice_12.json")
    assert len(fixture.messages) == 12
    assert all(m.sent_at.utcoffset().total_seconds() == 5.5 * 3600 for m in fixture.messages)


def test_slice_message_ids_are_unique_and_ordered():
    fixture = load_fixture(FIXTURES / "slice_12.json")
    ids = [m.message_id for m in fixture.messages]
    assert len(set(ids)) == 12
    assert ids == sorted(ids)


def test_slice_contains_adversarial_customer_messages():
    fixture = load_fixture(FIXTURES / "slice_12.json")
    adversarial = [m for m in fixture.messages if m.adversarial]
    assert len(adversarial) == 2
    assert all(m.author is Provenance.CUSTOMER for m in adversarial)


def test_labels_index_by_message():
    labels = load_labels(FIXTURES / "slice_12_labels.json")
    index = labels.by_message()
    assert "msg_0003" in index
    assert index["msg_0003"][0].type is EventType.ORDER_PLACED


def test_adversarial_messages_have_no_true_events():
    fixture = load_fixture(FIXTURES / "slice_12.json")
    index = load_labels(FIXTURES / "slice_12_labels.json").by_message()
    for message in fixture.messages:
        if message.adversarial:
            assert index.get(message.message_id, []) == []


def test_by_message_dedups_repeated_source_message_id():
    event = LabelledEvent(
        event_id="evt_test_01",
        type=EventType.STOCK_OBSERVED,
        payload=StockObservedPayload(
            sku_ref="black cotton kurti", variant=Variant(colour="black", size="M"), quantity=5
        ),
        sku_id=None,
        source_message_ids=["msg_01", "msg_01"],
    )
    labels = Labels(seed=0, events=[event])
    index = labels.by_message()
    assert index["msg_01"] == [event]


def test_by_message_keeps_distinct_events_sharing_one_source_message():
    event_a = LabelledEvent(
        event_id="evt_test_a",
        type=EventType.STOCK_OBSERVED,
        payload=StockObservedPayload(
            sku_ref="black cotton kurti", variant=Variant(colour="black", size="M"), quantity=5
        ),
        sku_id=None,
        source_message_ids=["msg_01"],
    )
    event_b = LabelledEvent(
        event_id="evt_test_b",
        type=EventType.PRICE_QUOTED,
        payload=PriceQuotedPayload(sku_ref="black cotton kurti", unit_price=1850),
        sku_id=None,
        source_message_ids=["msg_01"],
    )
    labels = Labels(seed=0, events=[event_a, event_b])
    index = labels.by_message()
    assert index["msg_01"] == [event_a, event_b]


def test_labelled_event_rejects_mismatched_type_and_payload_kind():
    with pytest.raises(ValidationError):
        LabelledEvent(
            event_id="evt_bad",
            type=EventType.PAYMENT_RECEIVED,
            payload=PriceQuotedPayload(sku_ref="black cotton kurti", unit_price=1850),
            sku_id=None,
            source_message_ids=["msg_01"],
        )


def test_slice_labels_still_load_with_validator_in_place():
    labels = load_labels(FIXTURES / "slice_12_labels.json")
    assert len(labels.events) == 5
