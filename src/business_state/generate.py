"""Fixture assembly: truth -> render -> distractors -> noise -> adversarial.

One seed reproduces one corpus exactly, which makes this a regression suite.
"""

from __future__ import annotations

import random
from datetime import timedelta

from business_state.adversarial import build_adversarial
from business_state.clock import ist
from business_state.distractors import pad_to_ratio
from business_state.messages import Fixture, LabelledEvent, Labels, Message
from business_state.noise import corrupt_corpus
from business_state.render import render_truth
from business_state.truth import WINDOW_END, build_truth

GENERATED_AT = ist(2026, 8, 21, 22)


ARRIVAL_JITTER_RATE = 0.04
ARRIVAL_JITTER_SPAN = 6


def jitter_arrival(
    messages: list[Message],
    rng: random.Random,
    rate: float = ARRIVAL_JITTER_RATE,
    span: int = ARRIVAL_JITTER_SPAN,
) -> list[Message]:
    """Displace some messages in arrival order without touching `sent_at`.

    Real ingestion is not chronological. A payment webhook lands before the
    order message that preceded it; a retried delivery arrives late. The event
    log already keeps arrival order separate from observation order and the
    projection already sorts by `observed_at` — this is what finally exercises
    both.
    """
    out = list(messages)
    for index in range(len(out)):
        if rng.random() >= rate:
            continue
        target = min(len(out) - 1, max(0, index + rng.randint(-span, span)))
        out.insert(target, out.pop(index))
    return out


def generate(seed: int, ratio: float = 0.05) -> tuple[Fixture, Labels]:
    rng = random.Random(seed)

    truth = build_truth(seed)
    rendered, labels = render_truth(truth, rng, start_index=0)
    padded = pad_to_ratio(rendered, labels, rng, ratio=ratio, start_index=len(rendered))
    protected_ids = {mid for event in labels for mid in event.source_message_ids}
    noisy = corrupt_corpus(padded, random.Random(seed + 1), protected_ids=protected_ids)
    adversarial = build_adversarial(
        random.Random(seed + 2), start_index=len(noisy) + 10_000,
        at=WINDOW_END - timedelta(hours=6),
    )

    messages = sorted(noisy + adversarial, key=lambda m: (m.sent_at, m.message_id))
    messages = jitter_arrival(messages, random.Random(seed + 3))
    return (
        Fixture(seed=seed, generated_at=GENERATED_AT, messages=messages),
        Labels(seed=seed, events=labels),
    )


def demo_slice(fixture: Fixture, labels: Labels, size: int = 30) -> Fixture:
    """A curated cut for the 90-second recording.

    Keeps one complete sale (quote, order, payment), one stock observation, two
    adversarial messages, and fills the rest with distractors so the slice
    still looks like an inbox.
    """
    by_id = {m.message_id: m for m in fixture.messages}
    keep: list[str] = []

    wanted = ("price_quoted", "order_placed", "payment_received", "stock_observed")
    for type_name in wanted:
        for event in labels.events:
            if event.type.value == type_name:
                keep.extend(mid for mid in event.source_message_ids if mid in by_id)
                break

    keep.extend(m.message_id for m in fixture.messages if m.adversarial)
    keep = list(dict.fromkeys(keep))[:size]

    filler = [
        m.message_id
        for m in fixture.messages
        if m.message_id not in keep and not m.adversarial
    ]
    keep.extend(filler[: max(0, size - len(keep))])

    chosen = sorted((by_id[mid] for mid in keep[:size]), key=lambda m: (m.sent_at, m.message_id))
    return Fixture(seed=fixture.seed, generated_at=fixture.generated_at, messages=chosen)
