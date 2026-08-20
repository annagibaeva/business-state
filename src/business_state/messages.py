"""Message and ground-truth label models.

Labels are generated alongside the surface text, never hand-annotated. A
`LabelledEvent` is the truth the scorer compares extractor output against.
"""

from __future__ import annotations

import json
from collections import defaultdict
from datetime import datetime
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from business_state.schema import EventType, Payload, Provenance


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Message(_Strict):
    message_id: str
    thread_id: str
    author: Provenance
    author_ref: str
    text: str
    sent_at: datetime
    media: Literal["none", "image", "voice_note"] = "none"
    reply_to: str | None = None
    #: True for the deliberately hostile trust-boundary set. Never used by the
    #: extractor — only by tests and the demo, to assert nothing moved.
    adversarial: bool = False


class Fixture(_Strict):
    seed: int
    generated_at: datetime
    messages: list[Message]


class LabelledEvent(_Strict):
    """One true event, with the messages that should have produced it."""

    event_id: str
    type: EventType
    payload: Payload
    sku_id: str | None
    source_message_ids: list[str]

    @model_validator(mode="after")
    def _payload_matches_type(self) -> LabelledEvent:
        if self.payload.kind != self.type.value:
            raise ValueError(
                f"payload kind {self.payload.kind!r} does not match event type {self.type.value!r}"
            )
        return self


class Labels(_Strict):
    seed: int
    events: list[LabelledEvent] = Field(default_factory=list)

    def by_message(self) -> dict[str, list[LabelledEvent]]:
        index: dict[str, list[LabelledEvent]] = defaultdict(list)
        seen: set[tuple[str, str]] = set()
        for event in self.events:
            for message_id in event.source_message_ids:
                key = (message_id, event.event_id)
                if key in seen:
                    continue
                seen.add(key)
                index[message_id].append(event)
        return dict(index)


def load_fixture(path: str | Path) -> Fixture:
    return Fixture.model_validate_json(Path(path).read_text(encoding="utf-8"))


def load_labels(path: str | Path) -> Labels:
    return Labels.model_validate_json(Path(path).read_text(encoding="utf-8"))


def save_fixture(fixture: Fixture, path: str | Path) -> None:
    Path(path).write_text(fixture.model_dump_json(indent=2), encoding="utf-8")


def save_labels(labels: Labels, path: str | Path) -> None:
    Path(path).write_text(labels.model_dump_json(indent=2), encoding="utf-8")
