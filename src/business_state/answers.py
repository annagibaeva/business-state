"""The read path.

A dictionary lookup, timed, with no model in the loop. If a grounded answer
ever needs an extraction call, the design is wrong.

The hedge is not a degraded experience — it is the honest one. A grounded
agent that is confidently wrong is worse than an ungrounded agent that hedges,
and `Answer.hedged` is how the system reports which mode it is in.
"""

from __future__ import annotations

import time
from datetime import datetime

from pydantic import BaseModel, ConfigDict

from business_state.catalogue import Catalogue, line_key
from business_state.health import health, is_healthy
from business_state.state import State

HEDGE_TEXT = (
    "Let me confirm with the seller — I'll come back within the hour."
)
UNGROUNDED_TEXT = (
    "Yes, that should be available — let me know the size and I'll arrange it."
)
AMBIGUOUS_TEXT = (
    "I want to check which one you mean — a couple of products could match. "
    + HEDGE_TEXT
)


class Answer(BaseModel):
    model_config = ConfigDict(extra="forbid")
    text: str
    grounded: bool
    hedged: bool
    sku_id: str | None = None
    available: int | None = None
    price: int | None = None
    health: float | None = None
    read_micros: int = 0


def answer_availability(
    state: State,
    catalogue: Catalogue,
    sku_ref: str,
    variant_key: str,
    now: datetime,
    grounded: bool = True,
) -> Answer:
    started = time.perf_counter_ns()

    if not grounded:
        # The contrast case for step 0.4: fluent, plausible, and backed by
        # nothing at all.
        return Answer(
            text=UNGROUNDED_TEXT,
            grounded=False,
            hedged=False,
            read_micros=max(1, (time.perf_counter_ns() - started) // 1000),
        )

    resolution = catalogue.resolve(sku_ref)
    if resolution.sku_id is None:
        return Answer(
            text=f"I'm not sure which product you mean. {HEDGE_TEXT}",
            grounded=True,
            hedged=True,
            read_micros=max(1, (time.perf_counter_ns() - started) // 1000),
        )

    if resolution.alternatives:
        # Same catalogue call the projection makes in its own fallback
        # resolve() (`_resolved_sku_id` in projection.py), with the opposite
        # policy applied there and here: a non-empty `alternatives` list
        # means the top match is not confidently unique (e.g. "black kurti"
        # landing on SKU_014 at 0.76 with SKU_019 as an alternative).
        # Answering with the top guess's numbers anyway would be exactly the
        # "confidently wrong is worse than an ungrounded hedge" failure this
        # module's docstring disclaims — so hedge, and say why, instead of
        # asserting a number for a product we are not sure is the right one.
        return Answer(
            text=AMBIGUOUS_TEXT,
            grounded=True,
            hedged=True,
            read_micros=max(1, (time.perf_counter_ns() - started) // 1000),
        )

    key = line_key(resolution.sku_id, variant_key)
    line = state.lines.get(key)
    if line is None:
        return Answer(
            text=f"We may not carry that size. {HEDGE_TEXT}",
            grounded=True,
            hedged=True,
            sku_id=resolution.sku_id,
            read_micros=max(1, (time.perf_counter_ns() - started) // 1000),
        )

    evidence = state.evidence[key]
    score = health(evidence, now)
    micros = max(1, (time.perf_counter_ns() - started) // 1000)

    if not is_healthy(evidence, now):
        return Answer(
            text=HEDGE_TEXT,
            grounded=True,
            hedged=True,
            sku_id=resolution.sku_id,
            price=line.list_price,
            health=score,
            read_micros=micros,
        )

    if line.available == 0:
        text = "That one is out of stock right now — I can tell you when it's back."
    else:
        price = line.last_quoted_price or line.list_price
        text = f"Yes — {line.available} in stock. Rs {price} delivered."

    return Answer(
        text=text,
        grounded=True,
        hedged=False,
        sku_id=resolution.sku_id,
        available=line.available,
        price=line.last_quoted_price or line.list_price,
        health=score,
        read_micros=micros,
    )
