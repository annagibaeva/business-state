"""Soft reservations with a TTL.

Two rules make this more than a countdown:

1. The availability check is a hard constraint evaluated here, against
   `on_hand - reserved - committed` (`StockLine.available`, state.py). It is
   not an optimistic check that a later write might lose.
2. A reservation is refused outright when the line's state health is below
   threshold. That is the pessimistic policy — we decline to commit when we
   are not sure, and accept the lost conversion to earn calibration data.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta

from business_state.catalogue import line_key
from business_state.health import health, is_healthy
from business_state.ids import event_id, reservation_id
from business_state.schema import (
    Event,
    EventType,
    Provenance,
    ReservationCreatedPayload,
    ReservationReleasedPayload,
    Variant,
    make_event,
)
from business_state.state import State

RESERVATION_TTL_SECONDS = 600


class ReservationRefused(Exception):
    """Raised instead of overselling or committing against untrustworthy state."""


@dataclass
class Reservation:
    reservation_id: str
    sku_id: str
    variant_key: str
    quantity: int
    customer_ref: str
    created_at: datetime
    expires_at: datetime
    released: bool = False


@dataclass
class ReservationBook:
    _reservations: dict[str, Reservation] = field(default_factory=dict)
    _counter: int = 880
    _event_counter: int = 9000

    def _next_event_id(self) -> str:
        self._event_counter += 1
        return event_id(self._event_counter)

    def create(
        self,
        state: State,
        sku_id: str,
        variant_key: str,
        quantity: int,
        customer_ref: str,
        now: datetime,
    ) -> tuple[Reservation, Event]:
        key = line_key(sku_id, variant_key)
        line = state.lines.get(key)
        if line is None:
            raise ReservationRefused(f"{key} is not in the catalogue")

        if not is_healthy(state.evidence[key], now):
            raise ReservationRefused(
                f"state health {health(state.evidence[key], now):.2f} is below threshold; "
                "declining to commit"
            )

        if line.available < quantity:
            raise ReservationRefused(
                f"{quantity} not available: on_hand={line.on_hand}, reserved={line.reserved}"
            )

        self._counter += 1
        reservation = Reservation(
            reservation_id=reservation_id(self._counter),
            sku_id=sku_id,
            variant_key=variant_key,
            quantity=quantity,
            customer_ref=customer_ref,
            created_at=now,
            expires_at=now + timedelta(seconds=RESERVATION_TTL_SECONDS),
        )
        self._reservations[reservation.reservation_id] = reservation

        event = make_event(
            event_id=self._next_event_id(),
            type=EventType.RESERVATION_CREATED,
            source_message_id=f"sys_{reservation.reservation_id}",
            provenance=Provenance.SYSTEM,
            confidence=1.0,
            observed_at=now,
            payload=ReservationCreatedPayload(
                reservation_id=reservation.reservation_id,
                sku_id=sku_id,
                variant=Variant(size=variant_key if variant_key != "-" else None),
                quantity=quantity,
                ttl_seconds=RESERVATION_TTL_SECONDS,
                customer_ref=customer_ref,
            ),
        )
        return reservation, event

    def _release(self, reservation: Reservation, reason: str, now: datetime) -> Event:
        reservation.released = True
        return make_event(
            event_id=self._next_event_id(),
            type=EventType.RESERVATION_RELEASED,
            source_message_id=f"sys_{reservation.reservation_id}",
            provenance=Provenance.SYSTEM,
            confidence=1.0,
            observed_at=now,
            payload=ReservationReleasedPayload(
                reservation_id=reservation.reservation_id, reason=reason
            ),
        )

    def expire_due(self, now: datetime) -> list[Event]:
        return [
            self._release(reservation, "expired", now)
            for reservation in self._reservations.values()
            if not reservation.released and reservation.expires_at <= now
        ]

    def fulfil(self, reservation_ref: str, now: datetime) -> Event:
        reservation = self._reservations[reservation_ref]
        return self._release(reservation, "fulfilled", now)

    def active(self, now: datetime) -> list[Reservation]:
        return [
            reservation
            for reservation in self._reservations.values()
            if not reservation.released and reservation.expires_at > now
        ]
