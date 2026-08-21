"""Messages that carry no state — roughly 95% of a real inbox.

Padding to a realistic ratio is what makes the precision number mean anything:
an extractor that has never been shown a shop-hours question has never had the
chance to hallucinate an order out of one.
"""

from __future__ import annotations

import random
from datetime import timedelta

from business_state.ids import message_id as make_message_id
from business_state.messages import LabelledEvent, Message
from business_state.schema import Provenance
from business_state.truth import CUSTOMERS, SELLER

NON_STATE_BEARING = [
    "hi", "hello ji", "namaste", "good morning", "ji", "ok", "okay ji", "thik hai",
    "thank you", "thanks ji", "dhanyavaad", "ok thank you",
    "delivery kab tak aayega", "parcel kaha tak pahucha", "tracking bhejo na",
    "abhi tak nahi aaya", "kal tak aa jayega kya", "courier ka number hai",
    "shop sunday ko khula rehta hai kya", "timing kya hai aapki", "address bhejiye",
    "aap jaipur me ho na", "cod hota hai kya", "return policy kya hai",
    "new stock kab aayega", "instagram pe dekha tha", "photo aur bhejo",
    "size chart hai kya", "washing instructions batao", "quality achhi hai na",
    "koi discount hai", "festival offer chal raha hai kya",
    "ok ji dekhta hun", "sochkar batata hun", "baad me lunga",
    "aap kaise ho", "shukriya", "bye", "ok bye ji", "hmm", "ji bilkul",
    "call kar sakte hain", "whatsapp pe bhejiye", "number save kar liya",
]

SELLER_REPLIES = [
    "ji bataiye", "haan ji", "2-3 din me pahuch jayega", "sunday bhi khula hai",
    "photo bhej rahi hun", "ji shukriya", "aur kuch chahiye to bataiye",
    "cod available hai", "abhi stock check karke batati hun",
]

#: Courier and logistics notifications. A different format entirely — English,
#: templated, all-caps hub names, an AWB number that looks like a quantity.
#:
#: These are the most dangerous distractors in the corpus, because they arrive
#: with `system` provenance. A customer message that produces a phantom order
#: is inert; a courier alert that produces one is CONFIRMED, and oversells.
#: If precision holds here it holds anywhere.
COURIER_NOTIFICATIONS = [
    "Shipment AWB {awb} out for delivery. Expected today.",
    "Delivery attempt failed for AWB {awb}: consignee not available. Reattempt tomorrow.",
    "AWB {awb} RTO initiated - consignee refused delivery. 1 pc returning to origin.",
    "AWB {awb} delivered. POD signed.",
    "Pickup scheduled for AWB {awb} tomorrow 11:00-14:00.",
    "AWB {awb} in transit at JAIPUR HUB.",
    "RTO delivered to origin for AWB {awb}. 2 pcs received.",
    "Address incomplete for AWB {awb}. Update within 24h or shipment returns.",
    "COD remittance INR 0 processed for AWB {awb}.",
]

#: Share of padding given over to courier traffic.
COURIER_SHARE = 0.03


def pad_to_ratio(
    messages: list[Message],
    labels: list[LabelledEvent],
    rng: random.Random,
    ratio: float = 0.05,
    start_index: int = 0,
) -> list[Message]:
    """Return messages plus enough distractors that state-bearing ~= `ratio`."""
    bearing = {mid for label in labels for mid in label.source_message_ids}
    target_total = int(len(bearing) / ratio)
    needed = max(0, target_total - len(messages))

    earliest = min(m.sent_at for m in messages)
    latest = max(m.sent_at for m in messages)
    span_minutes = max(1, int((latest - earliest).total_seconds() // 60))

    padded = list(messages)
    counter = start_index
    for _ in range(needed):
        counter += 1
        roll = rng.random()

        if roll < COURIER_SHARE:
            author = Provenance.SYSTEM
            author_ref = "courier"
            thread_id = "t_courier"
            text = rng.choice(COURIER_NOTIFICATIONS).format(awb=rng.randint(10**11, 10**12 - 1))
            media = "none"
        elif roll < COURIER_SHARE + 0.3:
            author = Provenance.SELLER
            author_ref = SELLER
            thread_id = f"t_{rng.choice(CUSTOMERS)[-4:]}"
            text = rng.choice(SELLER_REPLIES)
            media = rng.choices(["none", "image"], weights=[0.94, 0.06])[0]
        else:
            author = Provenance.CUSTOMER
            author_ref = rng.choice(CUSTOMERS)
            thread_id = f"t_{author_ref[-4:]}"
            text = rng.choice(NON_STATE_BEARING)
            media = rng.choices(["none", "image"], weights=[0.94, 0.06])[0]

        padded.append(
            Message(
                message_id=make_message_id(counter),
                thread_id=thread_id,
                author=author,
                author_ref=author_ref,
                text=text,
                sent_at=earliest + timedelta(minutes=rng.randint(0, span_minutes)),
                media=media,
            )
        )

    padded.sort(key=lambda m: (m.sent_at, m.message_id))
    return padded
