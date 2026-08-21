"""True events -> the messages that would have produced them.

Every message this module emits is recorded against the event it came from, so
the label set is a by-product rather than an annotation job. Surface variety
lives here; corruption lives in `noise.py`.
"""

from __future__ import annotations

import random
from datetime import timedelta

from business_state.catalogue import CATALOGUE
from business_state.ids import message_id as make_message_id
from business_state.messages import LabelledEvent, Message
from business_state.schema import (
    EventType,
    OrderCancelledPayload,
    OrderPlacedPayload,
    PaymentReceivedPayload,
    PriceQuotedPayload,
    Provenance,
    StockObservedPayload,
    StockReceivedPayload,
    Variant,
)
from business_state.truth import SELLER, TrueEvent

ORDER_TEMPLATES = [
    "{ref} {size} size chahiye {qty}",
    "{qty} {ref} {size} bhej do na",
    "hi, {ref} available? {size} size, {qty} piece",
    "mujhe {ref} lena hai {size} me {qty}",
]
QUOTE_TEMPLATES = [
    "{ref} {size} - {price} delivered",
    "haan hai ji. {price} rupees",
    "{price} for you only, {ref} {size}",
]
OBSERVED_TEMPLATES = [
    "stock check kiya - {ref} {size} {qty} piece hai",
    "{ref} {size} me {qty} bacha hai abhi",
    "aaj ka count: {ref} {size} = {qty}",
]
RECEIVED_TEMPLATES = [
    "{qty} piece {ref} aaya hai aaj, {cost} per piece",
    "supplier se {qty} {ref} mila, rate {cost}",
]
CANCEL_TEMPLATES = [
    "order {order} cancel kar do, {reason}",
    "{order} wala cancel please - {reason}",
]
GREETING_PREFIX = ["", "hi ", "hello ji ", "namaste "]


def _variant(event: TrueEvent) -> Variant:
    sku = CATALOGUE.get(event.sku_id)
    colour = "black" if "black" in sku.name else None
    size = event.variant_key if event.variant_key != "-" else None
    return Variant(colour=colour, size=size)


def _ref_text(rng: random.Random, sku_id: str) -> str:
    sku = CATALOGUE.get(sku_id)
    return rng.choice([sku.name, *sku.aliases])


def render_truth(
    truth: list[TrueEvent], rng: random.Random, start_index: int = 0
) -> tuple[list[Message], list[LabelledEvent]]:
    messages: list[Message] = []
    labels: list[LabelledEvent] = []
    counter = start_index

    def emit(author: Provenance, author_ref: str, text: str, at, thread: str, **extra) -> str:
        nonlocal counter
        counter += 1
        mid = make_message_id(counter)
        messages.append(
            Message(
                message_id=mid, thread_id=thread, author=author, author_ref=author_ref,
                text=text, sent_at=at, **extra,
            )
        )
        return mid

    for event in truth:
        thread = f"t_{(event.customer_ref or SUPPLIER_THREAD)[-4:]}"
        sku_ref = _ref_text(rng, event.sku_id) if event.sku_id else None
        size = event.variant_key if event.variant_key not in (None, "-") else ""
        produced: list[str] = []

        if event.type is EventType.ORDER_PLACED:
            if rng.random() < 0.35:
                emit(Provenance.CUSTOMER, event.customer_ref,
                     rng.choice(["hi", "hello ji", "are you there"]),
                     event.at - timedelta(minutes=2), thread)
            text = rng.choice(GREETING_PREFIX) + rng.choice(ORDER_TEMPLATES).format(
                ref=sku_ref, size=size, qty=event.quantity)
            produced.append(emit(Provenance.CUSTOMER, event.customer_ref, text, event.at, thread))
            payload = OrderPlacedPayload(
                sku_ref=sku_ref, variant=_variant(event), quantity=event.quantity,
                unit_price=event.unit_price, customer_ref=event.customer_ref,
                order_ref=event.order_ref)

        elif event.type is EventType.PRICE_QUOTED:
            text = rng.choice(QUOTE_TEMPLATES).format(ref=sku_ref, size=size, price=event.unit_price)
            produced.append(emit(Provenance.SELLER, SELLER, text, event.at, thread))
            payload = PriceQuotedPayload(
                sku_ref=sku_ref, variant=_variant(event), unit_price=event.unit_price,
                customer_ref=event.customer_ref)

        elif event.type is EventType.PAYMENT_RECEIVED:
            text = (f"UPI payment received INR {event.amount} ref {rng.randint(10**11, 10**12 - 1)}"
                    if event.method == "upi"
                    else f"COD confirmed INR {event.amount} for {event.order_ref}")
            produced.append(emit(Provenance.SYSTEM, "payments", text, event.at, thread))
            payload = PaymentReceivedPayload(
                order_ref=event.order_ref, amount=event.amount, method=event.method,
                customer_ref=event.customer_ref)

        elif event.type is EventType.STOCK_OBSERVED:
            text = rng.choice(OBSERVED_TEMPLATES).format(ref=sku_ref, size=size, qty=event.quantity)
            produced.append(emit(Provenance.SELLER, SELLER, text, event.at, "t_seller"))
            payload = StockObservedPayload(
                sku_ref=sku_ref, variant=_variant(event), quantity=event.quantity)

        elif event.type is EventType.STOCK_RECEIVED:
            text = rng.choice(RECEIVED_TEMPLATES).format(
                ref=sku_ref, qty=event.quantity, cost=event.unit_cost)
            produced.append(emit(Provenance.SELLER, SELLER, text, event.at, "t_supplier"))
            payload = StockReceivedPayload(
                sku_ref=sku_ref, variant=_variant(event), quantity=event.quantity,
                unit_cost=event.unit_cost)

        elif event.type is EventType.ORDER_CANCELLED:
            text = rng.choice(CANCEL_TEMPLATES).format(order=event.order_ref, reason=event.reason)
            produced.append(emit(Provenance.CUSTOMER, event.customer_ref, text, event.at, thread))
            payload = OrderCancelledPayload(
                order_ref=event.order_ref, sku_ref=sku_ref, variant=_variant(event),
                quantity=event.quantity, reason=event.reason)
        else:
            continue

        labels.append(
            LabelledEvent(
                event_id=event.ref, type=event.type, payload=payload,
                sku_id=event.sku_id, source_message_ids=produced,
            )
        )

    return messages, labels


SUPPLIER_THREAD = "supplier"
