"""The real extraction backend.

Haiku is the default because PRD section 3 specifies a small model with
escalation on ambiguity — the cheap default is the architecture under test,
not a cost compromise. `escalate_below` re-runs on Opus 5 when the cheap model
reports low confidence; Task 16 turns it on and measures what it buys.

Output is constrained by a JSON schema via `client.messages.parse`, so a
response either validates into `CandidateList` or is recorded as a parse
failure. There is no fishing for braces in a text block.

Note: never pass `temperature`, `top_p` or `top_k` — sampling parameters were
removed on Claude Opus 5 and return a 400, and the schema constrains the
output far more tightly than a temperature ever did.
"""

from __future__ import annotations

import os
import time
from collections.abc import Sequence

from anthropic import Anthropic
from dotenv import load_dotenv
from pydantic import ValidationError

from business_state.catalogue import Catalogue
from business_state.extract.base import (
    Candidate,
    CandidateList,
    ExtractionResult,
    build_events,
    load_prompt,
)
from business_state.messages import Message

SMALL_MODEL = "claude-haiku-4-5"
LARGE_MODEL = "claude-opus-5"

#: USD per million tokens. Verify against current published pricing before
#: quoting any figure outside this repo.
PRICES = {
    SMALL_MODEL: {"input": 1.00, "output": 5.00},
    LARGE_MODEL: {"input": 5.00, "output": 25.00},
}


class AnthropicExtractor:
    def __init__(
        self,
        version: str = "v0.1",
        model: str = SMALL_MODEL,
        escalate_below: float | None = None,
        client: Anthropic | None = None,
    ) -> None:
        load_dotenv()
        self.version = version
        self.model = model
        self.escalate_below = escalate_below
        if client is None and not os.environ.get("ANTHROPIC_API_KEY"):
            raise RuntimeError("ANTHROPIC_API_KEY is not set. Copy .env.example to .env.")
        self._client = client or Anthropic()
        self._template = load_prompt(version)
        self._emitted = 0

    def _render(self, message: Message, context: Sequence[Message]) -> str:
        lines = [f"  [{m.author.value}] {m.text}" for m in context[-4:]]
        return self._template.format(
            author=message.author.value,
            sent_at=message.sent_at.isoformat(),
            media=message.media,
            context="\n".join(lines) or "  (none)",
            text=message.text,
        )

    def _call(self, prompt: str, model: str) -> tuple[list[Candidate], bool, int, int]:
        """Returns (candidates, parse_failed, input_tokens, output_tokens)."""
        response = self._client.messages.parse(
            model=model,
            max_tokens=2048,
            messages=[{"role": "user", "content": prompt}],
            output_format=CandidateList,
        )
        usage = (response.usage.input_tokens, response.usage.output_tokens)

        parsed = getattr(response, "parsed_output", None)
        if parsed is None:
            return [], True, *usage

        try:
            return [raw.to_candidate() for raw in parsed.candidates], False, *usage
        except (ValidationError, ValueError):
            return [], True, *usage

    def extract(
        self, message: Message, context: Sequence[Message], catalogue: Catalogue
    ) -> ExtractionResult:
        prompt = self._render(message, context)
        started = time.perf_counter()
        model_used = self.model

        candidates, failed, tokens_in, tokens_out = self._call(prompt, model_used)
        tokens_by_model: dict[str, tuple[int, int]] = {model_used: (tokens_in, tokens_out)}

        if (
            self.escalate_below is not None
            and candidates
            and min(c.confidence for c in candidates) < self.escalate_below
        ):
            model_used = LARGE_MODEL
            escalated, failed, more_in, more_out = self._call(prompt, model_used)
            candidates = escalated
            tokens_in += more_in
            tokens_out += more_out
            prior_in, prior_out = tokens_by_model.get(model_used, (0, 0))
            tokens_by_model[model_used] = (prior_in + more_in, prior_out + more_out)

        events = build_events(message, candidates, catalogue, self.version, self._emitted)
        self._emitted += len(events)
        return ExtractionResult(
            message_id=message.message_id,
            events=events,
            model=model_used,
            latency_ms=int((time.perf_counter() - started) * 1000),
            input_tokens=tokens_in,
            output_tokens=tokens_out,
            tokens_by_model=tokens_by_model,
            parse_failed=failed,
        )
