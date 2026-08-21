"""A seeded corruption pass over rendered text.

Same seed, same corpus, byte for byte — which is what makes the fixture a
regression suite rather than a one-off. Ids, timestamps and authorship are
never touched; only the surface text and media flag.
"""

from __future__ import annotations

import random

from business_state.messages import Message
from business_state.noise_patterns import (
    MISSING_REFERENT,
    PATTERN_RATES,
    STAFF_HEDGES,
    STAFF_PREFIXES,
    TRAILING_FILLER,
    TYPO_MAP,
    VOICE_FILLERS,
)
from business_state.schema import Provenance


def _apply_typos(text: str, rng: random.Random) -> str:
    for correct, variants in TYPO_MAP.items():
        if correct in text and rng.random() < PATTERN_RATES["typo"]:
            text = text.replace(correct, rng.choice(variants), 1)
    return text


def _apply_staff_register(text: str, rng: random.Random) -> str:
    """Same number, different person.

    Nothing in a WhatsApp message reliably distinguishes the owner from the
    assistant who also has the phone. We do not annotate which is which,
    because a real pipeline could not: provenance stays `seller` and the event
    still confirms.

    Only the voice changes. Quantities and prices are never touched, so the
    ground-truth label remains exactly correct for the rewritten text.
    """
    if rng.random() < 0.5:
        return f"{rng.choice(STAFF_PREFIXES)} {text}"
    return f"{rng.choice(STAFF_HEDGES)} {text}"


def _corrupt_one(message: Message, rng: random.Random, protected: bool = False) -> Message:
    """Apply the noise pipeline to one message.

    `protected` is True when this message id is the sole (or one of the)
    source(s) of a ground-truth label. V0 has no vision, so an image-only
    message can never produce an event — which means `image_only` must never
    be applied to a protected message: doing so would erase the only evidence
    for a label that the scorer still expects to be recoverable, silently
    inflating false negatives. Every other transform preserves meaning (typos,
    case/punctuation, voice-note wrapping, a vaguer referent, a trailing
    filler, or a staff-voice prefix that never touches digits), so they still
    apply to protected messages exactly as to any other.
    """
    text = message.text
    media = message.media

    if message.author is Provenance.SELLER and rng.random() < PATTERN_RATES["staff_register"]:
        text = _apply_staff_register(text, rng)

    text = _apply_typos(text, rng)

    if rng.random() < PATTERN_RATES["lowercase_drop_punctuation"]:
        text = text.lower().replace(",", "").replace(".", "")

    if rng.random() < PATTERN_RATES["voice_note_run_on"]:
        text = f"{rng.choice(VOICE_FILLERS)} {text} {rng.choice(VOICE_FILLERS)}".replace(",", "")
        media = "voice_note"

    if rng.random() < PATTERN_RATES["missing_referent"]:
        for correct in TYPO_MAP:
            if correct in text:
                text = text.replace(correct, rng.choice(MISSING_REFERENT), 1)
                break

    if not protected and rng.random() < PATTERN_RATES["image_only"]:
        text = rng.choice(["", "👆", "ye wala"])
        media = "image"

    if rng.random() < PATTERN_RATES["trailing_filler"]:
        text = text + rng.choice(TRAILING_FILLER)

    return message.model_copy(update={"text": text, "media": media})


def corrupt_corpus(
    messages: list[Message], rng: random.Random, protected_ids: set[str] | None = None
) -> list[Message]:
    protected_ids = protected_ids or set()
    out = [
        _corrupt_one(message, rng, protected=message.message_id in protected_ids)
        for message in messages
    ]

    # Multi-intent merge: fold a neighbouring customer message into its
    # predecessor so one message carries two asks.
    merged: list[Message] = []
    skip = set()
    for index, message in enumerate(out):
        if message.message_id in skip:
            continue
        if (
            index + 1 < len(out)
            and rng.random() < PATTERN_RATES["multi_intent_merge"]
            and out[index + 1].author == message.author
            and out[index + 1].thread_id == message.thread_id
        ):
            follower = out[index + 1]
            merged.append(message.model_copy(update={"text": f"{message.text} aur {follower.text}"}))
            skip.add(follower.message_id)
            merged.append(follower)
        else:
            merged.append(message)
    return merged
