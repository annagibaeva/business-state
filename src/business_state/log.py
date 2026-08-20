"""The append-only event log — the source of truth.

State is never written directly. It is projected from this log, which means a
better extractor can re-derive history rather than inherit this year's
mistakes. Duplicate suppression is by idempotency key, so replaying the whole
log is a no-op.

Arrival order is preserved separately from observation order, because
out-of-order arrival is normal — a payment can be parsed before the order
message that preceded it.
"""

from __future__ import annotations

from collections.abc import Iterable, Iterator

from business_state.schema import Event


class EventLog:
    def __init__(self, events: Iterable[Event] | None = None) -> None:
        self._events: list[Event] = []
        self._keys: set[str] = set()
        if events:
            self.extend(events)

    def append(self, event: Event) -> bool:
        """Append unless already present. Returns True if the log grew."""
        if event.idempotency_key in self._keys:
            return False
        self._keys.add(event.idempotency_key)
        self._events.append(event)
        return True

    def extend(self, events: Iterable[Event]) -> int:
        """Append many. Returns how many were actually added."""
        return sum(1 for event in events if self.append(event))

    def events(self) -> tuple[Event, ...]:
        """Arrival order — an immutable snapshot."""
        return tuple(self._events)

    def ordered(self) -> tuple[Event, ...]:
        """Observation order, stable within identical timestamps."""
        return tuple(sorted(self._events, key=lambda e: (e.observed_at, e.event_id)))

    def __len__(self) -> int:
        return len(self._events)

    def __iter__(self) -> Iterator[Event]:
        return iter(self._events)
