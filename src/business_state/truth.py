"""Ground truth: what actually happened in the shop over two weeks.

This is written as structured data first. `render.py` turns each entry into
the messages that would have produced it, which is why the label set costs
nothing.
"""

from __future__ import annotations

import random
from datetime import datetime, timedelta

from pydantic import BaseModel, ConfigDict

from business_state.catalogue import CATALOGUE
from business_state.clock import ist
from business_state.schema import EventType

WINDOW_START = ist(2026, 8, 7, 9)
WINDOW_END = ist(2026, 8, 21, 21)

CUSTOMERS = [f"+9190000000{n:02d}" for n in range(40, 60)]
SELLER = "+919000000001"
SUPPLIER = "+919000000900"

#: Sellable lines, as (sku_id, variant_key).
SELLABLE = [
    ("SKU_014", "S"), ("SKU_014", "M"), ("SKU_014", "L"),
    ("SKU_019", "M"), ("SKU_019", "L"),
    ("SKU_023", "-"),
    ("SKU_031", "M"), ("SKU_031", "L"),
]


class TrueEvent(BaseModel):
    model_config = ConfigDict(extra="forbid")
    ref: str
    type: EventType
    at: datetime
    sku_id: str | None = None
    variant_key: str | None = None
    quantity: int | None = None
    unit_price: int | None = None
    unit_cost: int | None = None
    customer_ref: str | None = None
    order_ref: str | None = None
    method: str | None = None
    amount: int | None = None
    reason: str | None = None
    #: Set when the seller shaved the catalogue price during a negotiation.
    negotiated: bool = False


def _at(rng: random.Random, day: int, low: int, high: int) -> datetime:
    return WINDOW_START + timedelta(
        days=day, hours=rng.randint(low, high) - 9, minutes=rng.choice([0, 7, 12, 23, 41, 52])
    )


def build_truth(seed: int) -> list[TrueEvent]:
    rng = random.Random(seed)
    events: list[TrueEvent] = []
    counter = {"e": 0, "o": 0}

    def add(**kwargs) -> TrueEvent:
        counter["e"] += 1
        event = TrueEvent(ref=f"t_{counter['e']:03d}", **kwargs)
        events.append(event)
        return event

    # Opening stock check, and a mid-window recount — these are the
    # observations that keep state health up.
    for day in (0, 6, 12):
        for sku_id, variant_key in rng.sample(SELLABLE, 3):
            catalogue_variant = CATALOGUE.get(sku_id).variants[variant_key]
            add(
                type=EventType.STOCK_OBSERVED,
                at=_at(rng, day, 9, 11),
                sku_id=sku_id,
                variant_key=variant_key,
                quantity=max(0, catalogue_variant.opening_qty - rng.randint(0, 2)),
            )

    # Two supplier deliveries.
    for day in (3, 10):
        sku_id, variant_key = rng.choice(SELLABLE)
        add(
            type=EventType.STOCK_RECEIVED,
            at=_at(rng, day, 11, 14),
            sku_id=sku_id,
            variant_key=variant_key,
            quantity=rng.choice([10, 12, 20, 24]),
            unit_cost=CATALOGUE.get(sku_id).variants[variant_key].cost,
        )

    # The sales spine: quote, order, payment. One in six is negotiated, one in
    # eight is later cancelled.
    for day in range(0, 14):
        for _ in range(rng.randint(0, 1)):
            sku_id, variant_key = rng.choice(SELLABLE)
            customer = rng.choice(CUSTOMERS)
            list_price = CATALOGUE.get(sku_id).variants[variant_key].price
            negotiated = rng.random() < 1 / 6
            price = list_price - rng.choice([50, 100, 150]) if negotiated else list_price
            quantity = rng.choice([1, 1, 1, 2])
            counter["o"] += 1
            order_ref = f"o_{counter['o']:02d}"
            quote_at = _at(rng, day, 11, 20)

            add(type=EventType.PRICE_QUOTED, at=quote_at, sku_id=sku_id,
                variant_key=variant_key, unit_price=price, customer_ref=customer,
                negotiated=negotiated)
            add(type=EventType.ORDER_PLACED, at=quote_at + timedelta(minutes=rng.randint(2, 25)),
                sku_id=sku_id, variant_key=variant_key, quantity=quantity,
                unit_price=price, customer_ref=customer, order_ref=order_ref)
            add(type=EventType.PAYMENT_RECEIVED,
                at=quote_at + timedelta(minutes=rng.randint(26, 90)),
                amount=price * quantity, method=rng.choice(["upi", "upi", "upi", "cod"]),
                customer_ref=customer, order_ref=order_ref)

            if rng.random() < 1 / 8:
                add(type=EventType.ORDER_CANCELLED,
                    at=quote_at + timedelta(days=1, minutes=rng.randint(0, 300)),
                    order_ref=order_ref, sku_id=sku_id, variant_key=variant_key,
                    quantity=quantity, customer_ref=customer,
                    reason=rng.choice(["size issue", "changed mind", "delay"]))

    events.sort(key=lambda e: (e.at, e.ref))
    return events
