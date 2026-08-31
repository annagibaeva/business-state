"""Precision and recall against generated ground truth.

Exact match, never an LLM judge — extraction has verifiable labels, and a
judge here would only launder our own assumptions. Precision and recall are
kept separate because they are asymmetric: a phantom order corrupts state and
causes an oversell, while a missed order under-counts and reconciles later.
`n` is reported beside every rate because a 0.88 precision over five examples
means almost nothing, and saying so is a credibility signal rather than a
weakness.
"""

from __future__ import annotations

from collections.abc import Iterable

from pydantic import BaseModel, ConfigDict

from business_state.messages import Labels
from business_state.schema import EXTRACTABLE, STATE_MUTATING, Event, EventType

Key = tuple


def _salient(payload) -> tuple:
    match payload.kind:
        case "stock_observed" | "stock_received" | "order_placed":
            return (payload.variant.key(), payload.quantity)
        case "payment_received":
            return (payload.amount, payload.method)
        case "order_cancelled":
            return (payload.quantity,)
        case "price_quoted":
            return (payload.unit_price,)
        case _:
            return ()


def match_key(event: Event) -> Key:
    sku_id = event.resolution.sku_id if event.resolution else None
    return (event.source_message_id, event.type.value, sku_id, _salient(event.payload))


def label_keys(labels: Labels) -> list[Key]:
    keys: list[Key] = []
    for labelled in labels.events:
        for message_id in labelled.source_message_ids:
            keys.append(
                (message_id, labelled.type.value, labelled.sku_id, _salient(labelled.payload))
            )
    return keys


class TypeScore(BaseModel):
    model_config = ConfigDict(extra="forbid")
    event_type: str
    true_positives: int = 0
    false_positives: int = 0
    false_negatives: int = 0

    @property
    def precision(self) -> float:
        denominator = self.true_positives + self.false_positives
        return round(self.true_positives / denominator, 2) if denominator else 0.0

    @property
    def recall(self) -> float:
        denominator = self.true_positives + self.false_negatives
        return round(self.true_positives / denominator, 2) if denominator else 0.0

    @property
    def n(self) -> int:
        """Ground-truth count for this type."""
        return self.true_positives + self.false_negatives


class ScoreReport(BaseModel):
    model_config = ConfigDict(extra="forbid")
    per_type: dict[str, TypeScore]
    state_mutating: TypeScore

    def render(self) -> str:
        header = f"{'':<24}{'precision':>10}{'recall':>9}{'n':>6}"
        rows = [header, "-" * len(header)]
        for name in sorted(self.per_type):
            s = self.per_type[name]
            rows.append(f"{name:<24}{s.precision:>10.2f}{s.recall:>9.2f}{s.n:>6}")
        rows.append("-" * len(header))
        s = self.state_mutating
        rows.append(f"{'state-mutating (all)':<24}{s.precision:>10.2f}{s.recall:>9.2f}{s.n:>6}")
        rows.append("")
        rows.append("Synthetic fixtures. These numbers show the pipeline runs, not that")
        rows.append("extraction is accurate. Precision claims wait for a real-data audit in V1.")
        return "\n".join(rows)


def score(events: Iterable[Event], labels: Labels) -> ScoreReport:
    predicted = [event for event in events if event.type in EXTRACTABLE]
    remaining = list(label_keys(labels))
    per_type = {t.value: TypeScore(event_type=t.value) for t in sorted(EXTRACTABLE)}

    for event in predicted:
        bucket = per_type[event.type.value]
        key = match_key(event)
        if key in remaining:
            remaining.remove(key)
            bucket.true_positives += 1
        else:
            bucket.false_positives += 1

    for message_id, type_name, sku_id, salient in remaining:
        per_type[type_name].false_negatives += 1

    roll_up = TypeScore(event_type="state-mutating (all)")
    for name, bucket in per_type.items():
        if EventType(name) in STATE_MUTATING:
            roll_up.true_positives += bucket.true_positives
            roll_up.false_positives += bucket.false_positives
            roll_up.false_negatives += bucket.false_negatives

    return ScoreReport(per_type=per_type, state_mutating=roll_up)
