"""A scripted extractor. No network, fully deterministic — used by every test
that is not specifically testing the model call.
"""

from __future__ import annotations

from collections.abc import Sequence

from business_state.catalogue import Catalogue
from business_state.extract.base import Candidate, ExtractionResult, build_events
from business_state.messages import Message


class FakeExtractor:
    def __init__(self, version: str, script: dict[str, list[Candidate]]) -> None:
        self.version = version
        self._script = script
        self._emitted = 0

    def extract(
        self, message: Message, context: Sequence[Message], catalogue: Catalogue
    ) -> ExtractionResult:
        candidates = self._script.get(message.message_id, [])
        events = build_events(message, candidates, catalogue, self.version, self._emitted)
        self._emitted += len(events)
        return ExtractionResult(message_id=message.message_id, events=events)
