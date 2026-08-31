from collections import Counter

from business_state.truth import WINDOW_END, WINDOW_START, build_truth
from business_state.schema import EventType


def test_truth_is_deterministic_for_a_seed():
    assert [e.model_dump_json() for e in build_truth(7)] == [
        e.model_dump_json() for e in build_truth(7)
    ]


def test_different_seeds_produce_different_truth():
    assert build_truth(7) != build_truth(8)


def test_truth_has_roughly_forty_events():
    assert 35 <= len(build_truth(7)) <= 50


def test_truth_spans_the_two_week_window_in_order():
    events = build_truth(7)
    times = [e.at for e in events]
    assert times == sorted(times)
    assert WINDOW_START <= times[0] and times[-1] <= WINDOW_END


def test_every_state_mutating_type_appears():
    kinds = Counter(e.type for e in build_truth(7))
    for required in (
        EventType.ORDER_PLACED,
        EventType.PAYMENT_RECEIVED,
        EventType.STOCK_OBSERVED,
        EventType.STOCK_RECEIVED,
        EventType.PRICE_QUOTED,
        EventType.ORDER_CANCELLED,
    ):
        assert kinds[required] >= 1, required


def test_every_order_resolves_to_a_real_catalogue_sku():
    from business_state.catalogue import CATALOGUE

    for event in build_truth(7):
        if event.sku_id is not None:
            assert event.sku_id in CATALOGUE.skus
