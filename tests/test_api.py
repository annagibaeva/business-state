import pytest
from fastapi.testclient import TestClient

from business_state.api import Demo, create_app
from business_state.catalogue import CATALOGUE, line_key
from business_state.clock import ist
from business_state.messages import load_fixture, load_labels
from pathlib import Path

FIXTURES = Path(__file__).resolve().parent.parent / "fixtures"
KEY = line_key("SKU_014", "M")


@pytest.fixture
def client():
    demo = Demo(
        fixture=load_fixture(FIXTURES / "slice_12.json"),
        labels=load_labels(FIXTURES / "slice_12_labels.json"),
        catalogue=CATALOGUE,
        now=ist(2026, 8, 15, 15),
    )
    app = create_app(demo)
    app.state.demo = demo  # test-only hook so assertions can inspect demo.corrupted directly
    return TestClient(app)


def test_index_renders(client):
    response = client.get("/")
    assert response.status_code == 200
    assert "Business State" in response.text


def test_state_starts_at_opening_stock(client):
    lines = client.get("/api/state").json()["lines"]
    assert lines[KEY]["on_hand"] == 5


def test_ask_returns_a_grounded_answer_with_a_read_time(client):
    body = client.post("/ask", json={"sku_ref": "black cotton kurti", "variant_key": "M"}).json()
    assert body["grounded"] is True
    assert body["hedged"] is False
    assert body["read_micros"] > 0


def test_ask_hedges_on_an_ambiguous_reference(client):
    """"black kurti" fuzzy-matches SKU_014 with SKU_019 as an alternative
    (test_catalogue.py); answering with SKU_014's numbers anyway would be a
    confidently wrong guess. See answers.py's alternatives check."""
    body = client.post("/ask", json={"sku_ref": "black kurti", "variant_key": "M"}).json()
    assert body["hedged"] is True
    assert body["grounded"] is True


def test_reserve_refuses_an_ambiguous_reference(client):
    refused = client.post("/reserve", json={
        "sku_ref": "black kurti", "variant_key": "M",
        "quantity": 1, "customer_ref": "+919000000042"}).json()
    assert refused["ok"] is False
    assert "ambiguous" in refused["reason"]


def test_reserve_then_pay_decrements_on_hand(client):
    reserved = client.post("/reserve", json={
        "sku_ref": "black cotton kurti", "variant_key": "M",
        "quantity": 1, "customer_ref": "+919000000042"}).json()
    assert reserved["ok"] is True
    assert client.get("/api/state").json()["lines"][KEY]["reserved"] == 1

    paid = client.post("/pay", json={"reservation_id": reserved["reservation_id"]}).json()
    assert paid["ok"] is True
    lines = client.get("/api/state").json()["lines"]
    assert lines[KEY]["on_hand"] == 4
    assert lines[KEY]["reserved"] == 0


def test_scorecard_precision_is_unchanged_by_a_reserve_and_pay_cycle(client):
    """`/pay` appends system events (sys_order_*, sys_pay_*) that were
    never sourced from a fixture message. Scoring them against labels that
    can never mention them would only manufacture false positives — the
    scorecard must filter to real message-sourced events before scoring."""
    before = client.get("/scorecard").json()["report"]
    reserved = client.post("/reserve", json={
        "sku_ref": "black cotton kurti", "variant_key": "M",
        "quantity": 1, "customer_ref": "+919000000042"}).json()
    client.post("/pay", json={"reservation_id": reserved["reservation_id"]})
    after = client.get("/scorecard").json()["report"]
    assert before == after


def test_corrupt_makes_the_agent_hedge_and_refuse_to_reserve(client):
    client.post("/corrupt", json={"sku_id": "SKU_014", "variant_key": "M"})

    answer = client.post("/ask", json={"sku_ref": "black cotton kurti", "variant_key": "M"}).json()
    assert answer["hedged"] is True

    refused = client.post("/reserve", json={
        "sku_ref": "black cotton kurti", "variant_key": "M",
        "quantity": 1, "customer_ref": "+919000000042"}).json()
    assert refused["ok"] is False
    assert "health" in refused["reason"]


def test_corrupt_on_an_unknown_sku_is_refused_not_500(client):
    response = client.post("/corrupt", json={"sku_id": "SKU_999"})
    assert response.status_code == 200
    body = response.json()
    assert body["ok"] is False
    assert "SKU_999" in body["reason"]
    # The part that matters: a refused corrupt must not leave the bogus key
    # sitting in `demo.corrupted`, where `_apply_corruption` would keep
    # reapplying it on every reproject, forever.
    assert client.app.state.demo.corrupted == set()


def test_rebuild_from_log_reproduces_identical_state(client):
    client.post("/reserve", json={
        "sku_ref": "black cotton kurti", "variant_key": "M",
        "quantity": 1, "customer_ref": "+919000000042"})
    before = client.get("/api/state").json()
    body = client.post("/rebuild").json()
    assert body["identical"] is True
    assert client.get("/api/state").json() == before


def test_stepping_ingests_messages_without_a_model_call(client):
    body = client.post("/step").json()
    assert body["message"]["message_id"] == "msg_0001"
    assert body["cursor"] == 1


def test_demo_without_events_runs_in_replay_mode(client):
    assert client.get("/api/state").json()["mode"] == "replay"


def test_demo_with_pre_extracted_events_runs_in_extracted_mode():
    from business_state.extract.base import Candidate, build_events
    from business_state.messages import Message
    from business_state.schema import EventType, Provenance

    fixture = load_fixture(FIXTURES / "slice_12.json")
    source = next(m for m in fixture.messages if m.message_id == "msg_0003")
    events = build_events(source, [Candidate(
        type=EventType.ORDER_PLACED, confidence=0.77,
        fields={"sku_ref": "black kurti", "size": "M", "quantity": 1,
                "customer_ref": "+919000000042"})], CATALOGUE, "v0.1")

    demo = Demo(fixture=fixture, labels=load_labels(FIXTURES / "slice_12_labels.json"),
                catalogue=CATALOGUE, now=ist(2026, 8, 15, 15), events=events)
    app = TestClient(create_app(demo))
    assert app.get("/api/state").json()["mode"] == "extracted"


def test_pre_extracted_events_are_revealed_not_preloaded():
    from business_state.extract.base import Candidate, build_events
    from business_state.schema import EventType

    fixture = load_fixture(FIXTURES / "slice_12.json")
    source = next(m for m in fixture.messages if m.message_id == "msg_0003")
    events = build_events(source, [Candidate(
        type=EventType.ORDER_PLACED, confidence=0.77,
        fields={"sku_ref": "black kurti", "size": "M", "quantity": 1,
                "customer_ref": "+919000000042"})], CATALOGUE, "v0.1")

    demo = Demo(fixture=fixture, labels=load_labels(FIXTURES / "slice_12_labels.json"),
                catalogue=CATALOGUE, now=ist(2026, 8, 15, 15), events=events)
    app = TestClient(create_app(demo))

    assert len(demo.log) == 0, "events must not be in the log before stepping"
    seen = 0
    for _ in range(4):
        seen += len(app.post("/step").json().get("events", []))
    assert seen == 1
