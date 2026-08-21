import random

from business_state.distractors import pad_to_ratio
from business_state.render import render_truth
from business_state.truth import build_truth


def _corpus(seed=7, ratio=0.05):
    rng = random.Random(seed)
    rendered, labels = render_truth(build_truth(seed), rng, 0)
    return pad_to_ratio(rendered, labels, rng, ratio=ratio, start_index=len(rendered)), labels


def test_state_bearing_share_is_close_to_the_target_ratio():
    corpus, labels = _corpus()
    bearing = {mid for label in labels for mid in label.source_message_ids}
    share = len(bearing) / len(corpus)
    assert 0.03 <= share <= 0.07, share


def test_corpus_is_several_hundred_messages():
    corpus, _ = _corpus()
    assert 400 <= len(corpus) <= 1200, len(corpus)


def test_messages_stay_in_chronological_order():
    corpus, _ = _corpus()
    assert [m.sent_at for m in corpus] == sorted(m.sent_at for m in corpus)


def test_message_ids_remain_unique():
    corpus, _ = _corpus()
    assert len({m.message_id for m in corpus}) == len(corpus)


def test_padding_is_deterministic():
    assert [m.text for m in _corpus()[0]] == [m.text for m in _corpus()[0]]


def test_courier_notifications_are_system_authored():
    from business_state.schema import Provenance

    corpus, _ = _corpus()
    courier = [m for m in corpus if m.author_ref == "courier"]
    assert courier, "no courier notifications generated"
    assert all(m.author is Provenance.SYSTEM for m in courier)


def test_courier_notifications_are_a_small_but_real_share():
    corpus, _ = _corpus()
    share = len([m for m in corpus if m.author_ref == "courier"]) / len(corpus)
    assert 0.01 <= share <= 0.06, share


def test_courier_notifications_carry_an_awb_and_no_state():
    corpus, labels = _corpus()
    bearing = {mid for label in labels for mid in label.source_message_ids}
    for message in corpus:
        if message.author_ref == "courier":
            assert "AWB" in message.text
            assert message.message_id not in bearing
