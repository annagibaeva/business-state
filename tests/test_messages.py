from pathlib import Path

from business_state.messages import load_fixture, load_labels
from business_state.schema import EventType, Provenance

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
