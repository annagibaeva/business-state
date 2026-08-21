import pytest

from business_state.catalogue import CATALOGUE, line_key
from business_state.clock import ist
from business_state.health import corrupt
from business_state.projection import opening_state, project
from business_state.reservations import (
    RESERVATION_TTL_SECONDS,
    ReservationBook,
    ReservationRefused,
)

NOW = ist(2026, 8, 14, 19, 45)
KEY = line_key("SKU_014", "M")


def _state():
    return opening_state(CATALOGUE, ist(2026, 8, 14, 9))


def test_reservation_holds_a_unit_and_emits_an_event():
    state, book = _state(), ReservationBook()
    reservation, event = book.create(state, "SKU_014", "M", 1, "+91...42", NOW)
    assert reservation.quantity == 1
    assert event.provenance.value == "system"
    assert (reservation.expires_at - reservation.created_at).total_seconds() == RESERVATION_TTL_SECONDS


def test_reservation_is_refused_when_no_units_are_available():
    state, book = _state(), ReservationBook()
    state.lines[KEY].on_hand = 0
    with pytest.raises(ReservationRefused, match="not available"):
        book.create(state, "SKU_014", "M", 1, "+91...42", NOW)


def test_reservation_is_refused_when_state_health_is_low():
    state, book = _state(), ReservationBook()
    state.evidence[KEY] = corrupt(state.evidence[KEY], NOW)
    with pytest.raises(ReservationRefused, match="health"):
        book.create(state, "SKU_014", "M", 1, "+91...42", NOW)


def test_the_hard_constraint_prevents_a_second_hold_on_the_last_unit():
    state, book = _state(), ReservationBook()
    state.lines[KEY].on_hand = 1
    _, event = book.create(state, "SKU_014", "M", 1, "+91...42", NOW)
    state = project([event], CATALOGUE, state.as_of)
    state.lines[KEY].on_hand = 1
    state.lines[KEY].reserved = 1
    with pytest.raises(ReservationRefused):
        book.create(state, "SKU_014", "M", 1, "+91...99", NOW)


def test_expiry_emits_a_release_event_and_clears_the_hold():
    from datetime import timedelta

    state, book = _state(), ReservationBook()
    reservation, _ = book.create(state, "SKU_014", "M", 1, "+91...42", NOW)
    assert book.expire_due(NOW) == []
    released = book.expire_due(NOW + timedelta(seconds=RESERVATION_TTL_SECONDS + 1))
    assert len(released) == 1
    assert released[0].payload.reason == "expired"
    assert book.active(NOW) == []


def test_reserved_units_reduce_available_but_not_on_hand():
    state, book = _state(), ReservationBook()
    _, event = book.create(state, "SKU_014", "M", 1, "+91...42", NOW)
    projected = project([event], CATALOGUE, state.as_of)
    assert projected.lines[KEY].on_hand == 5
    assert projected.lines[KEY].available == 4
