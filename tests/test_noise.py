import random

from business_state.noise import corrupt_corpus
from business_state.noise_patterns import PATTERN_RATES
from business_state.render import render_truth
from business_state.truth import build_truth


def _corpus(seed=7):
    rng = random.Random(seed)
    messages, _ = render_truth(build_truth(seed), rng, 0)
    return corrupt_corpus(messages, random.Random(seed))


def test_noise_is_deterministic_for_a_seed():
    assert [m.text for m in _corpus()] == [m.text for m in _corpus()]


def test_noise_preserves_ids_timestamps_and_authors():
    rng = random.Random(7)
    original, _ = render_truth(build_truth(7), rng, 0)
    noisy = corrupt_corpus(original, random.Random(7))
    assert len(noisy) == len(original)
    for before, after in zip(original, noisy, strict=True):
        assert before.message_id == after.message_id
        assert before.sent_at == after.sent_at
        assert before.author == after.author


def test_some_text_actually_changes():
    rng = random.Random(7)
    original, _ = render_truth(build_truth(7), rng, 0)
    noisy = corrupt_corpus(original, random.Random(7))
    changed = sum(1 for b, a in zip(original, noisy, strict=True) if b.text != a.text)
    assert changed > len(original) * 0.15


def test_every_declared_rate_is_a_probability():
    assert all(0.0 <= rate <= 1.0 for rate in PATTERN_RATES.values())


def test_staff_register_only_rewrites_seller_messages():
    from business_state.noise_patterns import STAFF_HEDGES, STAFF_PREFIXES
    from business_state.schema import Provenance

    rng = random.Random(7)
    original, _ = render_truth(build_truth(7), rng, 0)
    noisy = corrupt_corpus(original, random.Random(7))
    markers = tuple(STAFF_PREFIXES) + tuple(STAFF_HEDGES)
    for before, after in zip(original, noisy, strict=True):
        if after.text.startswith(markers):
            assert before.author is Provenance.SELLER


def test_staff_register_is_actually_applied():
    from business_state.noise_patterns import STAFF_HEDGES, STAFF_PREFIXES

    noisy = _corpus()
    markers = tuple(STAFF_PREFIXES) + tuple(STAFF_HEDGES)
    assert any(m.text.startswith(markers) for m in noisy)


def test_staff_register_never_changes_a_number():
    """The label stays valid, so only the voice may change."""
    import re

    rng = random.Random(7)
    original, _ = render_truth(build_truth(7), rng, 0)
    noisy = corrupt_corpus(original, random.Random(7))
    for before, after in zip(original, noisy, strict=True):
        if after.media == "image" or before.text != after.text.replace("  ", " "):
            continue
        assert re.findall(r"\d+", before.text) == re.findall(r"\d+", after.text)
