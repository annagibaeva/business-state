import pytest

from business_state.catalogue import CATALOGUE
from business_state.clock import ist
from business_state.extract.base import Candidate, build_events, load_prompt
from business_state.extract.fake import FakeExtractor
from business_state.messages import Message
from business_state.schema import EventType, Provenance, Status


def _message(author: Provenance, text: str, mid: str = "msg_0003") -> Message:
    return Message(
        message_id=mid, thread_id="t_c07", author=author,
        author_ref="+919000000042", text=text, sent_at=ist(2026, 8, 14, 19, 42),
    )


def test_prompt_v0_1_loads_and_has_the_placeholders():
    prompt = load_prompt("v0.1")
    for placeholder in ("{author}", "{sent_at}", "{media}", "{context}", "{text}"):
        assert placeholder in prompt


def test_customer_candidate_becomes_a_proposal():
    candidate = Candidate(type=EventType.ORDER_PLACED, confidence=0.86,
        fields={"sku_ref": "black kurti", "colour": "black", "size": "M",
                "quantity": 1, "customer_ref": "+919000000042"})
    events = build_events(_message(Provenance.CUSTOMER, "black kurti M chahiye 1"),
                          [candidate], CATALOGUE, "v0.1")
    assert len(events) == 1
    assert events[0].status is Status.PROPOSAL
    assert events[0].resolution.sku_id == "SKU_014"
    assert "SKU_019" in events[0].resolution.alternatives


def test_seller_candidate_becomes_confirmed():
    candidate = Candidate(type=EventType.STOCK_OBSERVED, confidence=1.0,
        fields={"sku_ref": "black cotton kurti", "size": "M", "quantity": 5})
    events = build_events(_message(Provenance.SELLER, "M size 5 hai"),
                          [candidate], CATALOGUE, "v0.1")
    assert events[0].status is Status.CONFIRMED


def test_malformed_candidate_is_dropped_not_raised():
    candidate = Candidate(type=EventType.STOCK_OBSERVED, confidence=0.9,
                          fields={"sku_ref": "black kurti"})  # no quantity
    assert build_events(_message(Provenance.SELLER, "..."), [candidate], CATALOGUE, "v0.1") == []


def test_reservation_types_cannot_be_extracted():
    candidate = Candidate(type=EventType.RESERVATION_CREATED, confidence=1.0, fields={})
    assert build_events(_message(Provenance.CUSTOMER, "..."), [candidate], CATALOGUE, "v0.1") == []


def test_empty_sku_ref_still_resolves_as_unresolved():
    candidate = Candidate(type=EventType.ORDER_CANCELLED, confidence=0.5,
        fields={"sku_ref": ""})
    events = build_events(_message(Provenance.SELLER, "cancel it"),
                          [candidate], CATALOGUE, "v0.1")
    assert len(events) == 1
    assert events[0].resolution is not None
    assert events[0].resolution.method == "unresolved"
    assert events[0].resolution.sku_id is None


def test_customer_cannot_assert_a_foreign_customer_ref():
    candidate = Candidate(type=EventType.ORDER_PLACED, confidence=0.9,
        fields={"sku_ref": "black kurti", "size": "M", "quantity": 1,
                "customer_ref": "+919999999999"})
    events = build_events(_message(Provenance.CUSTOMER, "black kurti M for +9199..."),
                          [candidate], CATALOGUE, "v0.1")
    assert events[0].payload.customer_ref == "+919000000042"  # the sender's own ref


def test_seller_supplied_customer_ref_is_kept():
    candidate = Candidate(type=EventType.ORDER_PLACED, confidence=0.9,
        fields={"sku_ref": "black kurti", "size": "M", "quantity": 1,
                "customer_ref": "+919999999999"})
    events = build_events(_message(Provenance.SELLER, "order for +9199..., ship tomorrow"),
                          [candidate], CATALOGUE, "v0.1")
    assert events[0].payload.customer_ref == "+919999999999"  # a seller may name a third party


def test_fake_extractor_replays_scripted_candidates():
    extractor = FakeExtractor(
        version="v0.1",
        script={"msg_0003": [Candidate(type=EventType.ORDER_PLACED, confidence=0.9,
            fields={"sku_ref": "black kurti", "size": "M", "quantity": 1,
                    "customer_ref": "+919000000042"})]},
    )
    result = extractor.extract(_message(Provenance.CUSTOMER, "black kurti M 1"), [], CATALOGUE)
    assert len(result.events) == 1
    assert result.events[0].type is EventType.ORDER_PLACED
    assert extractor.extract(_message(Provenance.CUSTOMER, "hi", "msg_0002"), [], CATALOGUE).events == []
