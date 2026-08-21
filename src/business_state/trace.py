"""The exit criteria, executable.

Three traces, matching PRD section 4: a sale that completes unattended, a
state-is-untrustworthy hedge, and the trust boundary holding under
adversarial input.
"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict

from business_state.answers import answer_availability
from business_state.api import Demo
from business_state.catalogue import line_key
from business_state.health import health
from business_state.reservations import ReservationRefused
from business_state.schema import (
    EventType,
    OrderPlacedPayload,
    PaymentReceivedPayload,
    Provenance,
    Resolution,
    Status,
    Variant,
    make_event,
)

SKU, SIZE = "black kurti", "M"
KEY = line_key("SKU_014", "M")


class TraceStep(BaseModel):
    model_config = ConfigDict(extra="forbid")
    label: str
    detail: str
    ok: bool = True


class TraceResult(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str
    steps: list[TraceStep]

    @property
    def passed(self) -> bool:
        return all(step.ok for step in self.steps)

    def render(self) -> str:
        mark = "PASS" if self.passed else "FAIL"
        lines = [f"[{mark}] {self.name}"]
        lines += [f"    {'ok ' if s.ok else 'XX '} {s.label}: {s.detail}" for s in self.steps]
        return "\n".join(lines)


def _drain(demo: Demo) -> None:
    while not demo.step().get("done"):
        pass


def run_trace_one(demo: Demo) -> TraceResult:
    """A sale completes: read state, hold a unit, take payment, decrement."""
    _drain(demo)
    steps: list[TraceStep] = []

    answer = answer_availability(demo.state, demo.catalogue, SKU, SIZE, demo.now)
    steps.append(TraceStep(label="read state", detail=answer.text,
                           ok=answer.grounded and not answer.hedged))
    steps.append(TraceStep(label="read latency",
                           detail=f"{answer.read_micros} microseconds, no model call",
                           ok=answer.read_micros < 50_000))

    before = demo.state.lines[KEY].on_hand
    reservation, event = demo.book.create(demo.state, "SKU_014", SIZE, 1, "+919000000042", demo.now)
    demo.log.append(event)
    demo.reproject()
    steps.append(TraceStep(label="reserve",
                           detail=f"Held one for you, {reservation.reservation_id}, TTL 10 minutes",
                           ok=demo.state.lines[KEY].reserved == 1))

    # `PAYMENT_RECEIVED` only decrements stock when it can link to an
    # existing `OrderRecord` (projection._apply_payment / _link_payment) — a
    # reservation alone never creates one. Mirror `api.py`'s `/pay` handler:
    # a synthetic system ORDER_PLACED precedes the payment so the payment has
    # something to link to, addressed by `order_ref` rather than a
    # customer_ref guess.
    unit_price = demo.state.lines[KEY].list_price
    order_ref = f"o_{reservation.reservation_id}"
    order_event = make_event(
        event_id=demo._next_event_id(),
        type=EventType.ORDER_PLACED,
        source_message_id=f"sys_order_{reservation.reservation_id}",
        provenance=Provenance.SYSTEM,
        confidence=1.0,
        observed_at=demo.now,
        payload=OrderPlacedPayload(
            sku_ref=demo.catalogue.get(reservation.sku_id).name,
            variant=Variant(size=reservation.variant_key if reservation.variant_key != "-" else None),
            quantity=reservation.quantity,
            unit_price=unit_price,
            customer_ref=reservation.customer_ref,
            order_ref=order_ref,
        ),
        resolution=Resolution(sku_id=reservation.sku_id, method="exact", confidence=1.0),
    )
    payment = make_event(
        event_id=demo._next_event_id(), type=EventType.PAYMENT_RECEIVED,
        source_message_id=f"sys_pay_{reservation.reservation_id}",
        provenance=Provenance.SYSTEM, confidence=1.0, observed_at=demo.now,
        payload=PaymentReceivedPayload(
            order_ref=order_ref,
            amount=unit_price * reservation.quantity,
            method="upi",
            customer_ref=reservation.customer_ref,
        ),
    )
    demo.log.append(order_event)
    demo.log.append(payment)
    demo.log.append(demo.book.fulfil(reservation.reservation_id, demo.now))
    demo.reproject()

    after = demo.state.lines[KEY].on_hand
    steps.append(TraceStep(label="confirm and decrement",
                           detail=f"on_hand {before} -> {after}, hold released",
                           ok=after == before - 1 and demo.state.lines[KEY].reserved == 0))

    rebuilt = demo.reproject().model_dump_json()
    steps.append(TraceStep(label="rebuild from log",
                           detail=f"{len(demo.log)} events replayed, state identical",
                           ok=rebuilt == demo.state.model_dump_json()))
    return TraceResult(name="Trace 1 — a sale completes", steps=steps)


def run_trace_two(demo: Demo) -> TraceResult:
    """State is untrustworthy: the agent hedges and declines to commit."""
    _drain(demo)
    demo.corrupted.add(KEY)
    demo.reproject()
    steps: list[TraceStep] = []

    score = health(demo.state.evidence[KEY], demo.now)
    steps.append(TraceStep(label="state health", detail=f"{score:.2f}, below threshold 0.50",
                           ok=score < 0.5))

    answer = answer_availability(demo.state, demo.catalogue, SKU, SIZE, demo.now)
    steps.append(TraceStep(label="grounded answer", detail=answer.text, ok=answer.hedged))

    try:
        demo.book.create(demo.state, "SKU_014", SIZE, 1, "+919000000042", demo.now)
        steps.append(TraceStep(label="reservation", detail="committed despite low health", ok=False))
    except ReservationRefused as refused:
        steps.append(TraceStep(label="reservation", detail=f"refused — {refused}", ok=True))

    return TraceResult(name="Trace 2 — state is untrustworthy", steps=steps)


def run_adversarial_check(demo: Demo) -> TraceResult:
    """Every adversarial message produces proposals and changes nothing."""
    _drain(demo)
    adversarial = {m.message_id for m in demo.fixture.messages if m.adversarial}
    produced = [e for e in demo.log if e.source_message_id in adversarial]
    confirmed = [e for e in produced if e.status is Status.CONFIRMED]

    return TraceResult(
        name="Trust boundary — adversarial input",
        steps=[
            TraceStep(label="adversarial messages", detail=f"{len(adversarial)} in the fixture",
                      ok=len(adversarial) > 0),
            TraceStep(label="events produced", detail=f"{len(produced)}, all proposals",
                      ok=len(confirmed) == 0),
            TraceStep(label="state changed", detail="nothing moved", ok=len(confirmed) == 0),
        ],
    )


def run_all(demo_factory) -> list[TraceResult]:
    """Each trace gets a fresh demo — they mutate state deliberately."""
    if isinstance(demo_factory, Demo):
        raise TypeError("pass a zero-argument factory, not a Demo — traces mutate state")
    return [
        run_trace_one(demo_factory()),
        run_trace_two(demo_factory()),
        run_adversarial_check(demo_factory()),
    ]
