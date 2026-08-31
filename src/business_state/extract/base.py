"""Extraction: the boundary between language and the ledger.

The model returns `Candidate` objects — a type, a confidence, and loose
fields. It never sees a SKU id, never sets provenance, and never sets status.
`build_events` does resolution against the catalogue and derives status from
the message author, so no output the model can produce will confirm anything.
"""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path
from typing import Any, Literal, Protocol

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from business_state.catalogue import Catalogue
from business_state.ids import event_id
from business_state.messages import Message
from business_state.schema import (
    EXTRACTABLE,
    Event,
    EventType,
    OrderCancelledPayload,
    OrderPlacedPayload,
    PaymentReceivedPayload,
    PriceQuotedPayload,
    Provenance,
    StockObservedPayload,
    StockReceivedPayload,
    Variant,
    make_event,
)

PROMPT_DIR = Path(__file__).resolve().parents[3] / "prompts"

_PAYLOAD_FOR = {
    EventType.STOCK_OBSERVED: StockObservedPayload,
    EventType.ORDER_PLACED: OrderPlacedPayload,
    EventType.PAYMENT_RECEIVED: PaymentReceivedPayload,
    EventType.ORDER_CANCELLED: OrderCancelledPayload,
    EventType.STOCK_RECEIVED: StockReceivedPayload,
    EventType.PRICE_QUOTED: PriceQuotedPayload,
}


class Candidate(BaseModel):
    """The internal candidate shape. `FakeExtractor` and every test build these."""

    model_config = ConfigDict(extra="forbid")
    type: EventType
    confidence: float = Field(ge=0.0, le=1.0)
    fields: dict[str, Any] = Field(default_factory=dict)


class RawCandidate(BaseModel):
    """The wire shape, handed to the API as a JSON schema.

    Every field is explicit and nullable rather than a free-form dict, because
    a strict JSON schema cannot express "an object with arbitrary keys". This
    is what makes the extractor's output structurally valid on arrival instead
    of parsed hopefully out of a text block.
    """

    model_config = ConfigDict(extra="forbid")
    type: Literal[
        "stock_observed", "order_placed", "payment_received",
        "order_cancelled", "stock_received", "price_quoted",
    ]
    confidence: float = Field(ge=0.0, le=1.0)
    sku_ref: str | None = None
    colour: str | None = None
    size: str | None = None
    quantity: int | None = None
    unit_price: int | None = None
    unit_cost: int | None = None
    amount: int | None = None
    method: Literal["upi", "cash", "card", "cod"] | None = None
    order_ref: str | None = None
    customer_ref: str | None = None
    reason: str | None = None

    def to_candidate(self) -> Candidate:
        skip = {"type", "confidence"}
        return Candidate(
            type=EventType(self.type),
            confidence=self.confidence,
            fields={
                name: value
                for name, value in self.model_dump().items()
                if name not in skip and value is not None
            },
        )


class CandidateList(BaseModel):
    """The single top-level object the model is constrained to return."""

    model_config = ConfigDict(extra="forbid")
    candidates: list[RawCandidate] = Field(default_factory=list)


class ExtractionResult(BaseModel):
    model_config = ConfigDict(extra="forbid")
    message_id: str
    events: list[Event] = Field(default_factory=list)
    model: str = "fake"
    latency_ms: int = 0
    raw: str | None = None
    input_tokens: int = 0
    output_tokens: int = 0
    #: Per-model breakdown of the totals above, keyed by model id, valued
    #: (input_tokens, output_tokens) for that model's own call(s). An
    #: escalated message calls both the small and the large model, so this
    #: can legitimately have two entries even though `model` names only the
    #: final one. Empty when the caller (e.g. `FakeExtractor`) never made a
    #: priced call at all.
    tokens_by_model: dict[str, tuple[int, int]] = Field(default_factory=dict)
    #: True when the response could not be validated into `CandidateList`.
    #: Counted separately, because "returned nothing" and "returned junk" look
    #: identical downstream and only one of them is a bug.
    parse_failed: bool = False


class Extractor(Protocol):
    version: str

    def extract(
        self, message: Message, context: Sequence[Message], catalogue: Catalogue
    ) -> ExtractionResult: ...


def load_prompt(version: str) -> str:
    return (PROMPT_DIR / f"{version}.md").read_text(encoding="utf-8")


def build_events(
    message: Message,
    candidates: Sequence[Candidate],
    catalogue: Catalogue,
    extractor_version: str,
    start_index: int = 0,
) -> list[Event]:
    events: list[Event] = []
    for offset, candidate in enumerate(candidates):
        if candidate.type not in EXTRACTABLE:
            continue

        raw = dict(candidate.fields)
        variant = Variant(colour=raw.pop("colour", None), size=raw.pop("size", None))
        sku_ref = raw.get("sku_ref")

        payload_cls = _PAYLOAD_FOR[candidate.type]
        kwargs = {k: v for k, v in raw.items() if k in payload_cls.model_fields}
        if "variant" in payload_cls.model_fields:
            kwargs["variant"] = variant
        # Identity is trust territory, not language, so the two provenances are
        # handled asymmetrically. A customer cannot speak for anyone else: a
        # customer-authored candidate's customer_ref is always overwritten with
        # the sender's own ref, discarding any model-supplied value outright.
        # A seller is trusted to name a third party ("order for +9199...,
        # ship tomorrow"), so a seller/system-authored candidate keeps its
        # supplied value and only falls back to author_ref when absent.
        if candidate.type in (EventType.ORDER_PLACED, EventType.PAYMENT_RECEIVED):
            if message.author is Provenance.CUSTOMER:
                kwargs["customer_ref"] = message.author_ref
            elif not kwargs.get("customer_ref"):
                kwargs["customer_ref"] = message.author_ref

        try:
            payload = payload_cls(**kwargs)
        except ValidationError:
            continue  # a malformed candidate is dropped, never patched

        # Branch on presence, not truthiness: sku_ref="" is a candidate that
        # named no SKU legibly, and catalogue.resolve("") correctly reports
        # that as unresolved rather than silently omitting a Resolution.
        # Only a payload with no sku_ref field at all (e.g. payment_received)
        # legitimately carries resolution=None.
        resolution = catalogue.resolve(sku_ref, variant) if sku_ref is not None else None

        events.append(
            make_event(
                event_id=event_id(start_index + offset + 1),
                type=candidate.type,
                source_message_id=message.message_id,
                provenance=message.author,
                confidence=candidate.confidence,
                observed_at=message.sent_at,
                payload=payload,
                resolution=resolution,
                extractor_version=extractor_version,
            )
        )
    return events
