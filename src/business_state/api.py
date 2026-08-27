"""The demo server.

Everything lives in memory. State is never mutated in place by a handler —
every write appends to the log and calls `_reproject()`, which is the whole
architectural claim rendered as a code path you can read.

Extraction does not happen here — a grounded read that waits on a model is a
design failure, not a slow demo. Instead the demo runs in one of two modes:

- **Extracted (preferred).** `bs extract --save out/events.json` writes real
  extractor output offline; `bs serve --events out/events.json` reveals those
  events as their source messages are stepped through. The UI then shows what
  the model actually produced, mistakes included — a wrong resolution, a
  missed order, a low-confidence proposal.
- **Replay (fallback).** With no `--events` file, the demo replays the
  committed ground-truth labels. This keeps the Phase 0 slice and the whole
  test suite runnable with no API key, but it is *not* a demonstration of
  extraction, and the UI says so.

Never let the replay mode be presented as extractor output. It is a fixture
playing itself back.
"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.templating import Jinja2Templates
from pydantic import BaseModel, ConfigDict
from starlette.requests import Request

from business_state.answers import answer_availability
from business_state.catalogue import Catalogue, line_key
from business_state.extract.base import build_events
from business_state.health import corrupt, health
from business_state.ids import event_id
from business_state.log import EventLog
from business_state.messages import Fixture, Labels
from business_state.projection import opening_state, project
from business_state.reservations import ReservationBook, ReservationRefused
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
from business_state.score import score
from business_state.state import State

TEMPLATES = Jinja2Templates(directory=str(Path(__file__).resolve().parent / "templates"))


class AskBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    sku_ref: str
    variant_key: str = "M"
    grounded: bool = True


class ReserveBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    sku_ref: str
    variant_key: str = "M"
    quantity: int = 1
    customer_ref: str = "+919000000042"


class PayBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    reservation_id: str


class CorruptBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    sku_id: str
    variant_key: str = "M"


class Demo:
    """One in-memory session: a log, a projection, and a reservation book."""

    def __init__(
        self,
        fixture: Fixture,
        labels: Labels,
        catalogue: Catalogue,
        now: datetime,
        events: list | None = None,
    ) -> None:
        self.fixture = fixture
        self.labels = labels
        self.catalogue = catalogue
        self.now = now
        self.cursor = 0
        self.book = ReservationBook()
        self.corrupted: set[str] = set()
        self._event_counter = 5000

        # Pre-extracted events are held back and revealed as their source
        # message is stepped through — the log starts empty either way, so
        # state always begins at opening stock.
        self._pending: dict[str, list[Event]] = {}
        for event in events or []:
            self._pending.setdefault(event.source_message_id, []).append(event)
        self.mode = "extracted" if self._pending else "replay"

        self.log = EventLog()
        self.state: State = self._project()
        self._apply_corruption()

    def _next_event_id(self) -> str:
        self._event_counter += 1
        return event_id(self._event_counter)

    def _project(self) -> State:
        """Project the log onto the catalogue's opening evidence, not a
        blank slate.

        `project()` always seeds every line's evidence at `Evidence()` —
        untouched, health 0 — because it has no way to know, from the log
        alone, whether "no STOCK_OBSERVED event yet" means "nobody has
        looked" or "the catalogue's own opening count already is the
        observation." For a fresh demo session it is the latter: the
        catalogue's opening quantities came from the seller, so a session
        that has stepped no messages should start every line healthy, not
        hedging on everything.

        `opening_state()` already encodes that baseline (seller-confirmed,
        observed "now"). This replays the log's effect on top of it: any
        line the log has not re-observed (STOCK_OBSERVED never ran against
        it, so `observation_count` is still 0) keeps the opening evidence,
        carrying forward whatever drift the log's other mutations (stock
        received, payments, cancellations) already accumulated against the
        blank start `project()` used. A line the log *has* re-observed keeps
        its log-derived evidence untouched — that observation supersedes the
        opening one.
        """
        projected = project(self.log.ordered(), self.catalogue, self.now)
        opening = opening_state(self.catalogue, self.now)
        for key, evidence in projected.evidence.items():
            if evidence.observation_count == 0 and key in opening.evidence:
                projected.evidence[key] = opening.evidence[key].model_copy(
                    update={"mutations_since_observation": evidence.mutations_since_observation}
                )
        return projected

    def _apply_corruption(self) -> None:
        for key in self.corrupted:
            if key in self.state.evidence:
                self.state.evidence[key] = corrupt(self.state.evidence[key], self.now)

    def reproject(self) -> State:
        self.state = self._project()
        self._apply_corruption()
        return self.state

    def step(self) -> dict:
        if self.cursor >= len(self.fixture.messages):
            return {"done": True, "cursor": self.cursor}
        message = self.fixture.messages[self.cursor]
        self.cursor += 1
        added: list[Event] = []

        if self.mode == "extracted":
            # Real extractor output, produced offline. No model in the read path.
            added = [e for e in self._pending.get(message.message_id, []) if self.log.append(e)]
        else:
            # Fallback: replay the labelled truth. Not a demonstration of
            # extraction, and the UI is required to label it as such.
            for labelled in self.labels.by_message().get(message.message_id, []):
                event = make_event(
                    event_id=self._next_event_id(),
                    type=labelled.type,
                    source_message_id=message.message_id,
                    provenance=message.author,
                    confidence=0.9,
                    observed_at=message.sent_at,
                    payload=labelled.payload,
                    resolution=self.catalogue.resolve(
                        getattr(labelled.payload, "sku_ref", "") or "",
                        getattr(labelled.payload, "variant", None),
                    ),
                )
                if self.log.append(event):
                    added.append(event)

        if added:
            self.reproject()
        return {
            "done": False,
            "cursor": self.cursor,
            "mode": self.mode,
            "message": message.model_dump(mode="json"),
            "events": [e.model_dump(mode="json") for e in added],
        }


def create_app(demo: Demo) -> FastAPI:
    app = FastAPI(title="Business State V0")

    def _state_payload() -> dict:
        return {
            "as_of": demo.state.as_of.isoformat(),
            "mode": demo.mode,
            "applied": demo.state.applied,
            "skipped_proposals": demo.state.skipped_proposals,
            "lines": {
                key: {
                    **line.model_dump(mode="json"),
                    "available": line.available,
                    "health": health(demo.state.evidence[key], demo.now),
                }
                for key, line in demo.state.lines.items()
            },
        }

    @app.get("/", response_class=HTMLResponse)
    def index(request: Request):
        return TEMPLATES.TemplateResponse(request, "index.html", {"state": _state_payload()})

    @app.get("/api/state")
    def api_state():
        return _state_payload()

    @app.post("/step")
    def step():
        return demo.step()

    @app.post("/ask")
    def ask(body: AskBody):
        answer = answer_availability(
            demo.state, demo.catalogue, body.sku_ref, body.variant_key, demo.now, body.grounded
        )
        return answer.model_dump(mode="json")

    @app.post("/reserve")
    def reserve(body: ReserveBody):
        resolution = demo.catalogue.resolve(body.sku_ref)
        if resolution.sku_id is None:
            return {"ok": False, "reason": "could not resolve that product"}
        if resolution.alternatives:
            # Same policy as answer_availability's ambiguity hedge: a
            # non-empty `alternatives` list means the top match is not
            # confidently unique. Holding a unit against the wrong stock
            # line is worse than declining — this is a distinct failure
            # mode from "unavailable" (stock check) and "untrustworthy"
            # (health check) below, so it gets its own reason string rather
            # than falling through to either.
            return {
                "ok": False,
                "reason": (
                    f"ambiguous product reference: could be {resolution.sku_id} "
                    f"or {', '.join(resolution.alternatives)} — refusing to guess"
                ),
            }
        try:
            reservation, event = demo.book.create(
                demo.state, resolution.sku_id, body.variant_key,
                body.quantity, body.customer_ref, demo.now,
            )
        except ReservationRefused as refused:
            return {"ok": False, "reason": str(refused)}
        demo.log.append(event)
        demo.reproject()
        return {
            "ok": True,
            "reservation_id": reservation.reservation_id,
            "expires_at": reservation.expires_at.isoformat(),
            "ttl_seconds": int((reservation.expires_at - demo.now).total_seconds()),
        }

    @app.post("/pay")
    def pay(body: PayBody):
        active = {r.reservation_id: r for r in demo.book.active(demo.now)}
        reservation = active.get(body.reservation_id)
        if reservation is None:
            return {"ok": False, "reason": "no active reservation with that id"}

        key = line_key(reservation.sku_id, reservation.variant_key)
        unit_price = demo.state.lines[key].list_price
        order_ref = f"o_{reservation.reservation_id}"

        # Paying a reservation must become a real order in the log, not a
        # bare payment: `PAYMENT_RECEIVED` only decrements stock when it can
        # link to an existing `OrderRecord` (see projection._apply_payment
        # / _link_payment) — a reservation alone never creates one. The
        # order is system-confirmed and carries its own exact resolution
        # (`resolution.sku_id` is set directly), so it never touches the
        # fallback-ambiguity guard in `_resolved_sku_id`, and its
        # `order_ref` lets the payment link deterministically rather than
        # via a customer_ref guess.
        order_event = make_event(
            event_id=demo._next_event_id(),
            type=EventType.ORDER_PLACED,
            source_message_id=f"sys_order_{reservation.reservation_id}",
            provenance=Provenance.SYSTEM,
            confidence=1.0,
            observed_at=demo.now,
            payload=OrderPlacedPayload(
                sku_ref=demo.catalogue.get(reservation.sku_id).name,
                variant=Variant(
                    size=reservation.variant_key if reservation.variant_key != "-" else None
                ),
                quantity=reservation.quantity,
                unit_price=unit_price,
                customer_ref=reservation.customer_ref,
                order_ref=order_ref,
            ),
            resolution=Resolution(sku_id=reservation.sku_id, method="exact", confidence=1.0),
        )

        # The payment rail confirms, not the customer. Provenance is `system`.
        payment = make_event(
            event_id=demo._next_event_id(),
            type=EventType.PAYMENT_RECEIVED,
            source_message_id=f"sys_pay_{reservation.reservation_id}",
            provenance=Provenance.SYSTEM,
            confidence=1.0,
            observed_at=demo.now,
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
        return {"ok": True, "sku_id": reservation.sku_id}

    @app.post("/corrupt")
    def corrupt_line(body: CorruptBody):
        key = line_key(body.sku_id, body.variant_key)
        if key not in demo.state.evidence:
            # Unknown line: refuse before touching `demo.corrupted`. Adding
            # the key first and failing afterwards would leave it stuck
            # there — reapplied by `_apply_corruption` on every reproject,
            # forever, with no way to toggle it back off.
            return {"ok": False, "reason": f"unknown line: {key}"}
        if key in demo.corrupted:
            demo.corrupted.discard(key)
        else:
            demo.corrupted.add(key)
        demo.reproject()
        return {"corrupted": sorted(demo.corrupted), "health": health(demo.state.evidence[key], demo.now)}

    @app.post("/rebuild")
    def rebuild():
        before = demo.state.model_dump_json()
        after = demo.reproject().model_dump_json()
        return {
            "identical": before == after,
            "events_replayed": len(demo.log),
            "applied": demo.state.applied,
            "skipped_proposals": demo.state.skipped_proposals,
        }

    @app.get("/scorecard")
    def scorecard():
        # The scorecard measures extraction *from messages*. `/reserve` and
        # `/pay` append system events (source_message_id "sys_...") that
        # were never sourced from a fixture message at all — scoring them
        # against labels that can never mention them would only ever
        # manufacture false positives, degrading the on-screen precision
        # every time someone completes a demo purchase. Filtering by
        # provenance instead would be wrong: the payment rail is
        # legitimately system-provenance *and* legitimately labelled
        # (msg_0006 in the slice), so a provenance filter would silently
        # drop a real labelled event.
        message_ids = {message.message_id for message in demo.fixture.messages}
        from_messages = [e for e in demo.log.events() if e.source_message_id in message_ids]
        return JSONResponse({"report": score(from_messages, demo.labels).render()})

    return app
