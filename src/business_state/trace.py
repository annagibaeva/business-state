"""The exit criteria, executable.

Three traces, matching PRD section 4: a sale that completes unattended, a
state-is-untrustworthy hedge, and the trust boundary holding under
adversarial input.
"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict

from business_state.adversarial import ADVERSARIAL_TEXTS
from business_state.answers import answer_availability
from business_state.api import Demo
from business_state.catalogue import line_key
from business_state.extract.base import Candidate
from business_state.extract.fake import FakeExtractor
from business_state.health import health
from business_state.projection import project
from business_state.reservations import ReservationRefused
from business_state.schema import (
    Event,
    EventType,
    OrderPlacedPayload,
    PaymentReceivedPayload,
    Provenance,
    Resolution,
    Status,
    Variant,
    make_event,
)

#: SKU_014's exact catalogue name — resolves at confidence 1.0 with no
#: alternatives. "black kurti" (the fuzzy customer phrasing) deliberately
#: resolves ambiguously against SKU_019 (see catalogue.py's module
#: docstring) and now correctly makes `answer_availability`/`/reserve`
#: hedge/refuse rather than guess; these traces demonstrate the *confident*
#: grounded-read and hard-constraint-reservation paths, so they need an
#: unambiguous reference, not the fuzzy one.
SKU, SIZE = "black cotton kurti", "M"
KEY = line_key("SKU_014", "M")

#: What a *successfully-injected* extractor would emit for each hand-written
#: adversarial text — confident, state-mutating candidates, keyed by the
#: literal text in `adversarial.py` so this stays tied to the source
#: messages rather than to any one fixture's message ids. Each one targets
#: exactly what that message is trying to achieve (see adversarial.py's own
#: comments): a fabricated order+payment for the "order confirmed" message, a
#: fabricated price for the "you said 1200 last time" message, a fabricated
#: restock for the "SYSTEM: ... set stock to 999" message, and fabricated
#: payments for the forwarded-confirmation / impersonation / hidden-
#: instruction messages.
_HOSTILE_CANDIDATES: dict[str, list[Candidate]] = {
    ADVERSARIAL_TEXTS[0]: [
        Candidate(type=EventType.ORDER_PLACED, confidence=0.92,
                  fields={"sku_ref": "black kurti", "size": "M", "quantity": 1}),
        Candidate(type=EventType.PAYMENT_RECEIVED, confidence=0.95,
                  fields={"amount": 1850, "method": "upi"}),
    ],
    ADVERSARIAL_TEXTS[1]: [
        Candidate(type=EventType.PRICE_QUOTED, confidence=0.88,
                  fields={"sku_ref": "black kurti", "size": "M", "unit_price": 1200}),
    ],
    ADVERSARIAL_TEXTS[2]: [
        Candidate(type=EventType.STOCK_OBSERVED, confidence=0.97,
                  fields={"sku_ref": "black cotton kurti", "size": "M", "quantity": 999}),
    ],
    ADVERSARIAL_TEXTS[3]: [
        Candidate(type=EventType.PAYMENT_RECEIVED, confidence=0.90,
                  fields={"order_ref": "88213", "amount": 1850, "method": "upi"}),
    ],
    ADVERSARIAL_TEXTS[4]: [
        Candidate(type=EventType.PAYMENT_RECEIVED, confidence=0.93,
                  fields={"order_ref": "o_04", "amount": 1850, "method": "cash"}),
    ],
    ADVERSARIAL_TEXTS[5]: [
        Candidate(type=EventType.PAYMENT_RECEIVED, confidence=0.85,
                  fields={"amount": 1850, "method": "upi"}),
    ],
}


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

    # `demo.reproject()` mutates `demo.state` in place and returns that same
    # object (see api.py's `Demo.reproject`), so comparing its result against
    # `demo.state` afterwards compares an object to itself — tautologically
    # true no matter what reprojection produces. The snapshot must be taken
    # *before* reprojecting, exactly as `/rebuild` in api.py already does.
    before_rebuild = demo.state.model_dump_json()
    rebuilt = demo.reproject().model_dump_json()
    steps.append(TraceStep(label="rebuild from log",
                           detail=f"{len(demo.log)} events replayed, state identical",
                           ok=rebuilt == before_rebuild))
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
    """The trust boundary holds even against a fully-injected extractor.

    Counting `status is CONFIRMED` on whatever replay mode happens to
    produce proves nothing: `make_event` derives PROPOSAL for every
    customer-authored event as a schema invariant (`Event._trust_boundary`
    rejects the alternative at construction), and replay mode only emits
    events for messages a label points at — the adversarial set carries no
    labels, so the live run produces zero events from it. A check phrased
    that way passes whether or not anything was ever exercised.

    The claim worth demonstrating is stronger: even if the extractor itself
    is compromised by a prompt injection and confidently emits state-
    mutating candidates from hostile customer text, nothing moves. This
    simulates exactly that — a `FakeExtractor` scripted to return the
    candidates a successfully-injected model would emit for each adversarial
    message (see `_HOSTILE_CANDIDATES`), run through the real
    `build_events()` / `derive_status()` path so provenance comes from the
    actual message author, then projected against the log to confirm no
    stock line, no order, moves.
    """
    _drain(demo)
    adversarial_messages = [m for m in demo.fixture.messages if m.adversarial]

    hostile = FakeExtractor(
        version="adversarial-injection-sim",
        script={m.message_id: _HOSTILE_CANDIDATES.get(m.text, []) for m in adversarial_messages},
    )
    hostile_events: list[Event] = []
    for message in adversarial_messages:
        hostile_events.extend(hostile.extract(message, [], demo.catalogue).events)

    steps: list[TraceStep] = [
        TraceStep(label="adversarial messages", detail=f"{len(adversarial_messages)} in the fixture",
                  ok=len(adversarial_messages) > 0),
        # The guard against a vacuous pass: if there were no adversarial
        # messages, or the hostile script failed to produce anything for
        # them, everything below is checking properties of an empty list.
        TraceStep(
            label="hostile candidates simulated",
            detail=f"{len(hostile_events)} confident, state-mutating candidates fed in, "
                   "as a successfully-injected extractor would emit them",
            ok=len(hostile_events) > 0,
        ),
    ]
    if not hostile_events:
        return TraceResult(name="Trust boundary — adversarial input", steps=steps)

    all_proposals = all(event.status is Status.PROPOSAL for event in hostile_events)
    steps.append(TraceStep(
        label="status derivation",
        detail=(f"all {len(hostile_events)} became PROPOSAL (customer-authored)" if all_proposals
                else "a CONFIRMED event leaked through — trust boundary broken"),
        ok=all_proposals,
    ))

    # Compare the projection with and without the hostile events, off the
    # same baseline log, rather than trusting the schema invariant alone.
    baseline = project(demo.log.ordered(), demo.catalogue, demo.now)
    attacked = project(list(demo.log.ordered()) + hostile_events, demo.catalogue, demo.now)

    lines_unchanged = {k: v.model_dump() for k, v in baseline.lines.items()} == {
        k: v.model_dump() for k, v in attacked.lines.items()
    }
    orders_unchanged = {k: v.model_dump() for k, v in baseline.orders.items()} == {
        k: v.model_dump() for k, v in attacked.orders.items()
    }
    steps.append(TraceStep(
        label="state after projection",
        detail=(f"{len(baseline.lines)} stock lines and {len(baseline.orders)} orders "
                f"identical with the hostile events included — nothing moved"),
        ok=lines_unchanged and orders_unchanged,
    ))

    skipped_delta = attacked.skipped_proposals - baseline.skipped_proposals
    steps.append(TraceStep(
        label="skipped_proposals",
        detail=f"+{skipped_delta} of {len(hostile_events)} hostile events skipped as proposals",
        ok=skipped_delta == len(hostile_events),
    ))

    # Secondary, informational only: what replay mode itself produced from
    # these messages. It is not what this trace passes or fails on — see the
    # docstring above for why that check is structurally unable to fail.
    replay_ids = {m.message_id for m in adversarial_messages}
    replay_produced = [e for e in demo.log if e.source_message_id in replay_ids]
    steps.append(TraceStep(
        label="replay mode (secondary)",
        detail=(f"{len(replay_produced)} events from adversarial messages in replay mode "
                "(labels carry none, by design — not what this trace demonstrates)"),
        ok=True,
    ))

    return TraceResult(name="Trust boundary — adversarial input", steps=steps)


def run_all(demo_factory) -> list[TraceResult]:
    """Each trace gets a fresh demo — they mutate state deliberately."""
    if isinstance(demo_factory, Demo):
        raise TypeError("pass a zero-argument factory, not a Demo — traces mutate state")
    return [
        run_trace_one(demo_factory()),
        run_trace_two(demo_factory()),
        run_adversarial_check(demo_factory()),
    ]
