from pathlib import Path

from business_state.catalogue import CATALOGUE
from business_state.extract.base import Candidate, build_events
from business_state.messages import Message, load_labels
from business_state.schema import EventType, Provenance
from business_state.score import score
from business_state.clock import ist

FIXTURES = Path(__file__).resolve().parent.parent / "fixtures"


def _events_for(mid: str, author: Provenance, candidates: list[Candidate]):
    message = Message(message_id=mid, thread_id="t", author=author,
                      author_ref="+919000000042", text="x", sent_at=ist(2026, 8, 14, 19, 42))
    return build_events(message, candidates, CATALOGUE, "v0.1")


def test_perfect_extraction_scores_one():
    labels = load_labels(FIXTURES / "slice_12_labels.json")
    events = _events_for("msg_0003", Provenance.CUSTOMER, [Candidate(
        type=EventType.ORDER_PLACED, confidence=0.9,
        fields={"sku_ref": "black kurti", "colour": "black", "size": "M",
                "quantity": 1, "customer_ref": "+919000000042"})])
    report = score(events, labels)
    order = report.per_type["order_placed"]
    assert order.true_positives == 1
    assert order.precision == 1.0


def test_phantom_event_is_a_false_positive():
    labels = load_labels(FIXTURES / "slice_12_labels.json")
    events = _events_for("msg_0008", Provenance.CUSTOMER, [Candidate(
        type=EventType.ORDER_PLACED, confidence=0.4,
        fields={"sku_ref": "black kurti", "size": "M", "quantity": 2,
                "customer_ref": "+919000000077"})])
    report = score(events, labels)
    assert report.per_type["order_placed"].false_positives == 1
    assert report.per_type["order_placed"].precision == 0.0


def test_missing_events_are_false_negatives_and_lower_recall():
    labels = load_labels(FIXTURES / "slice_12_labels.json")
    report = score([], labels)
    assert report.state_mutating.recall == 0.0
    assert report.state_mutating.n == 5


def test_wrong_quantity_is_both_a_miss_and_a_phantom():
    labels = load_labels(FIXTURES / "slice_12_labels.json")
    events = _events_for("msg_0003", Provenance.CUSTOMER, [Candidate(
        type=EventType.ORDER_PLACED, confidence=0.9,
        fields={"sku_ref": "black kurti", "colour": "black", "size": "M",
                "quantity": 9, "customer_ref": "+919000000042"})])
    order = score(events, labels).per_type["order_placed"]
    assert order.false_positives == 1
    assert order.false_negatives == 1


def test_render_reports_n_alongside_every_rate():
    report = score([], load_labels(FIXTURES / "slice_12_labels.json"))
    text = report.render()
    assert "precision" in text and "recall" in text and "n" in text
    assert "state-mutating (all)" in text
