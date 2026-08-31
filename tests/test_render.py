import random

from business_state.render import render_truth
from business_state.schema import EventType, Provenance
from business_state.truth import build_truth


def _render(seed=7):
    return render_truth(build_truth(seed), random.Random(seed), start_index=0)


def test_every_true_event_produces_at_least_one_message():
    messages, labels = _render()
    assert len(labels) == len(build_truth(7))
    assert len(messages) >= len(labels)


def test_labels_point_only_at_messages_that_exist():
    messages, labels = _render()
    known = {m.message_id for m in messages}
    for label in labels:
        assert label.source_message_ids
        assert set(label.source_message_ids) <= known


def test_orders_are_authored_by_customers_and_observations_by_the_seller():
    messages, labels = _render()
    index = {m.message_id: m for m in messages}
    for label in labels:
        author = index[label.source_message_ids[0]].author
        if label.type is EventType.ORDER_PLACED:
            assert author is Provenance.CUSTOMER
        if label.type in (EventType.STOCK_OBSERVED, EventType.STOCK_RECEIVED):
            assert author is Provenance.SELLER
        if label.type is EventType.PAYMENT_RECEIVED:
            assert author is Provenance.SYSTEM


def test_rendering_is_deterministic():
    assert [m.model_dump_json() for m in _render()[0]] == [m.model_dump_json() for m in _render()[0]]


def test_message_ids_are_unique():
    messages, _ = _render()
    ids = [m.message_id for m in messages]
    assert len(ids) == len(set(ids))
