"""log -> state. A pure reduce, with no I/O and no model in the loop.

Only `confirmed` events are applied. Proposals are counted and ignored, which
is what makes adversarial customer text harmless.
"""

from __future__ import annotations

from collections.abc import Iterable
from datetime import datetime

from business_state.catalogue import Catalogue, line_key
from business_state.clock import IST
from business_state.schema import Event, EventType, Provenance, Status, Variant
from business_state.state import Evidence, OrderRecord, State, StockLine


def _seed_lines(catalogue: Catalogue) -> dict[str, StockLine]:
    """The opening `on_hand`/`list_price` for every catalogue line, with no
    claim about what evidence backs it. Shared by `opening_state()` (which
    treats the catalogue baseline as a trusted observation) and `project()`
    (which does not — evidence must come from the log, not be assumed)."""
    lines: dict[str, StockLine] = {}
    for sku in catalogue.skus.values():
        for variant_key, variant in sku.variants.items():
            key = line_key(sku.sku_id, variant_key)
            lines[key] = StockLine(
                sku_id=sku.sku_id,
                variant_key=variant_key,
                on_hand=variant.opening_qty,
                list_price=variant.price,
            )
    return lines


def opening_state(catalogue: Catalogue, as_of: datetime) -> State:
    lines = _seed_lines(catalogue)
    evidence: dict[str, Evidence] = {
        key: Evidence(
            last_observed_at=as_of,
            last_observed_qty=line.on_hand,
            observation_count=1,
            seller_confirmed=True,
        )
        for key, line in lines.items()
    }
    return State(lines=lines, evidence=evidence, as_of=as_of)


def _resolved_sku_id(event: Event, catalogue: Catalogue) -> str | None:
    """The sku_id for this event: the carried resolution if present, else a
    fallback resolve() against the payload's sku_ref.

    An event can reach the projection unresolved for legitimate reasons —
    extraction can fail to resolve, and system-authored events legitimately
    carry no resolution at all. Silently treating every such event as
    unresolved (and thus dropped) would be a worse bug than not falling back.
    Not every payload has a `sku_ref` (reservation payloads carry `sku_id`
    directly; `payment_received` has neither), so this never assumes the
    field exists.

    The fallback resolve() can itself be ambiguous (a non-empty
    `alternatives` list — e.g. "black kurti" landing on SKU_014 at 0.76 with
    SKU_019 as an alternative). Guessing the top candidate anyway would
    silently mutate the wrong stock line, which is worse than refusing. This
    check applies only to our own fallback call: a resolution the event
    already carries came from the extractor, which has already made that
    judgment call, and second-guessing it here would double-penalise it.
    """
    sku_id = event.resolution.sku_id if event.resolution else None
    if sku_id is not None:
        return sku_id
    sku_ref = getattr(event.payload, "sku_ref", None)
    if sku_ref is None:
        return None
    variant = getattr(event.payload, "variant", None)
    fallback = catalogue.resolve(sku_ref, variant)
    if fallback.alternatives:
        return None
    return fallback.sku_id


def _key_for(event: Event, variant: Variant | None, catalogue: Catalogue) -> str | None:
    sku_id = _resolved_sku_id(event, catalogue)
    if sku_id is None:
        return None
    return line_key(sku_id, variant.key() if variant else "-")


def _record_mutation(state: State, key: str) -> None:
    state.evidence[key].mutations_since_observation += 1


def _link_payment(state: State, customer_ref: str | None) -> OrderRecord | None:
    candidates = [
        order
        for order in state.orders.values()
        if not order.paid and not order.cancelled
        and (customer_ref is None or order.customer_ref == customer_ref)
    ]
    if not candidates:
        return None
    if customer_ref is None and len(candidates) > 1:
        # No customer_ref to disambiguate and more than one unpaid order in
        # flight: max() on a placed_at tie would fall back to insertion
        # order and silently attribute the payment to an arbitrary
        # customer. Refuse rather than guess — a single unpaid order is
        # still unambiguous and safe to link.
        return None
    return max(candidates, key=lambda order: order.placed_at)


def _apply_payment(state: State, order: OrderRecord) -> None:
    """Mark `order` paid and decrement its stock line — but only if that
    line still exists. Marking an order paid while failing to decrement
    stock is the specific inconsistency this guards against: it must not be
    possible for `paid=True` to exist without a matching decrement having
    happened. With `ORDER_PLACED` now refusing to create an order for a
    line that doesn't exist, this branch should be unreachable in practice —
    it is kept as a backstop, the same posture as the provenance guard
    above, and is not meant to depend on that upstream invariant holding.

    `committed` is released here, not before: while the order was unpaid it
    held a claim on `available` alongside `on_hand`; once paid, `on_hand`
    itself has dropped by the same quantity, so continuing to count it under
    `committed` too would double-charge the same unit against availability.

    An already-paid order must not decrement again. `_link_payment` (the
    no-`order_ref` path) already filters `not order.paid` out of its
    candidates, but a payment that names its `order_ref` explicitly reaches
    here directly, bypassing that filter — so the check has to live here,
    not just upstream, or a second payment on the same order (an advance
    then the balance; a duplicate extraction) decrements stock a second
    time for units that were never ordered again.
    """
    if order.paid:
        state.orphan_payments += 1
        return
    order_key = line_key(order.sku_id, order.variant_key)
    if order_key not in state.lines:
        state.orphan_payments += 1
        return
    if order.quantity > state.lines[order_key].on_hand:
        # The line cannot supply what the order asks for — decrementing
        # anyway would take `on_hand` negative, the exact oversell this
        # projection exists to prevent. Refuse rather than guess at a
        # partial fulfilment: leave the order unpaid and count it the same
        # way as the other paths that could not apply a payment.
        state.orphan_payments += 1
        return
    order.paid = True
    state.lines[order_key].on_hand -= order.quantity
    state.lines[order_key].committed = max(0, state.lines[order_key].committed - order.quantity)
    _record_mutation(state, order_key)


def project(
    events: Iterable[Event], catalogue: Catalogue, as_of: datetime | None = None
) -> State:
    ordered = sorted(events, key=lambda e: (e.observed_at, e.event_id))
    start = as_of or (ordered[0].observed_at if ordered else datetime.min.replace(tzinfo=IST))
    lines = _seed_lines(catalogue)
    evidence = {key: Evidence() for key in lines}
    state = State(lines=lines, evidence=evidence, as_of=start)
    order_counter = 0

    for event in ordered:
        state.as_of = max(state.as_of, event.observed_at)

        # Backstop: schema.Event already makes a confirmed customer-authored
        # event impossible to construct. The projection is the last line of
        # defence and must not depend on that invariant holding elsewhere.
        if event.provenance is Provenance.CUSTOMER:
            state.skipped_proposals += 1
            continue

        if event.status is not Status.CONFIRMED:
            state.skipped_proposals += 1
            continue

        payload = event.payload
        variant = getattr(payload, "variant", None)
        key = _key_for(event, variant, catalogue)

        if event.type in {EventType.RESERVATION_CREATED, EventType.RESERVATION_RELEASED}:
            key = None  # reservation payloads carry sku_id directly

        if event.type is EventType.STOCK_OBSERVED:
            if key is None or key not in state.lines:
                state.unresolved += 1
                continue
            state.lines[key].on_hand = payload.quantity
            evidence = state.evidence[key]
            evidence.last_observed_at = event.observed_at
            evidence.last_observed_qty = payload.quantity
            evidence.observation_count += 1
            evidence.seller_confirmed = True
            evidence.mutations_since_observation = 0

        elif event.type is EventType.STOCK_RECEIVED:
            if key is None or key not in state.lines:
                state.unresolved += 1
                continue
            state.lines[key].on_hand += payload.quantity
            _record_mutation(state, key)

        elif event.type is EventType.ORDER_PLACED:
            if key is None or key not in state.lines:
                # A phantom order is worse than a missing one: creating it
                # anyway would let a later payment mark it paid without ever
                # being able to decrement a real stock line — the exact
                # oversell this projection exists to prevent.
                state.unresolved += 1
                continue
            order_counter += 1
            order_ref = payload.order_ref or f"o_{order_counter:02d}"
            state.orders[order_ref] = OrderRecord(
                order_ref=order_ref,
                sku_id=state.lines[key].sku_id,
                variant_key=state.lines[key].variant_key,
                quantity=payload.quantity,
                unit_price=payload.unit_price,
                customer_ref=payload.customer_ref,
                placed_at=event.observed_at,
            )
            # A confirmed order owes these units even before payment — the
            # same hard-constraint pool a reservation draws from. Without
            # this, an order and a reservation for the same last unit could
            # both be approved, and both later paid/fulfilled, taking
            # `on_hand` negative.
            state.lines[key].committed += payload.quantity

        elif event.type is EventType.PAYMENT_RECEIVED:
            order = (
                state.orders.get(payload.order_ref)
                if payload.order_ref
                else _link_payment(state, payload.customer_ref)
            )
            if order is None or order.sku_id is None:
                state.orphan_payments += 1
                continue
            _apply_payment(state, order)

        elif event.type is EventType.ORDER_CANCELLED:
            order = state.orders.get(payload.order_ref) if payload.order_ref else None
            if order is None or order.cancelled:
                continue
            order.cancelled = True
            if order.sku_id:
                order_key = line_key(order.sku_id, order.variant_key)
                if order_key in state.lines:
                    if order.paid:
                        # Already paid: on_hand was decremented and
                        # committed already released at payment time
                        # (_apply_payment). Cancelling now is a refund —
                        # restock on_hand, not committed.
                        state.lines[order_key].on_hand += order.quantity
                        _record_mutation(state, order_key)
                    else:
                        # Never paid: the order no longer owes these units,
                        # so release the committed claim on availability.
                        state.lines[order_key].committed = max(
                            0, state.lines[order_key].committed - order.quantity
                        )

        elif event.type is EventType.PRICE_QUOTED:
            if key is None or key not in state.lines:
                state.unresolved += 1
                continue
            state.lines[key].last_quoted_price = payload.unit_price

        elif event.type is EventType.RESERVATION_CREATED:
            reservation_key = line_key(payload.sku_id, payload.variant.key())
            if reservation_key in state.lines:
                state.lines[reservation_key].reserved += payload.quantity
                state.holds[payload.reservation_id] = (reservation_key, payload.quantity)

        elif event.type is EventType.RESERVATION_RELEASED:
            held = state.holds.pop(payload.reservation_id, None)
            if held is not None and held[0] in state.lines:
                state.lines[held[0]].reserved = max(0, state.lines[held[0]].reserved - held[1])

        state.applied += 1

    return state
