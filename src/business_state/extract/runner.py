"""Run an extractor across a whole corpus.

Concurrency is bounded because the point is iteration speed, not throughput.
Results are re-sorted by message id so a run is reproducible regardless of
which call finished first. The cache is keyed on (prompt version, message id,
message text) so editing the prompt invalidates exactly what it should.
"""

from __future__ import annotations

import hashlib
import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field

from business_state.catalogue import Catalogue
from business_state.extract.anthropic import LARGE_MODEL, PRICES, SMALL_MODEL
from business_state.extract.base import Extractor
from business_state.log import EventLog
from business_state.messages import Fixture, Message
from business_state.schema import Event


class RunStats(BaseModel):
    model_config = ConfigDict(extra="forbid")
    messages: int = 0
    events: int = 0
    empty_messages: int = 0
    cache_hits: int = 0
    latency_ms_total: int = 0
    parse_failures: int = 0
    escalated: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    #: Tokens spent only on messages that actually produced an event. This is
    #: what extraction would cost behind a perfect gate.
    gated_input_tokens: int = 0
    gated_output_tokens: int = 0
    model: str = SMALL_MODEL

    #: Per-model breakdown of the totals above. `input_tokens`/`output_tokens`
    #: stay as combined totals so nothing downstream that reads them breaks,
    #: but `cost_usd` prices off these dicts whenever they are populated (that
    #: is, whenever the stats came from `run_corpus`, where an escalated
    #: message legitimately adds tokens to two different models' entries).
    #: A `RunStats` built directly without these — as some tests do — falls
    #: back to pricing the totals entirely at `model`, matching the old
    #: single-bucket behaviour.
    input_tokens_by_model: dict[str, int] = Field(default_factory=dict)
    output_tokens_by_model: dict[str, int] = Field(default_factory=dict)
    gated_input_tokens_by_model: dict[str, int] = Field(default_factory=dict)
    gated_output_tokens_by_model: dict[str, int] = Field(default_factory=dict)

    @property
    def empty_share(self) -> float:
        return self.empty_messages / self.messages if self.messages else 0.0

    def _cost(
        self,
        tokens_in_by_model: dict[str, int],
        tokens_out_by_model: dict[str, int],
        fallback_tokens_in: int,
        fallback_tokens_out: int,
    ) -> float:
        if not tokens_in_by_model and not tokens_out_by_model:
            price = PRICES.get(self.model, PRICES[SMALL_MODEL])
            return fallback_tokens_in / 1e6 * price["input"] + fallback_tokens_out / 1e6 * price["output"]
        total = 0.0
        for model_name in set(tokens_in_by_model) | set(tokens_out_by_model):
            price = PRICES.get(model_name, PRICES[SMALL_MODEL])
            total += tokens_in_by_model.get(model_name, 0) / 1e6 * price["input"]
            total += tokens_out_by_model.get(model_name, 0) / 1e6 * price["output"]
        return total

    @property
    def cost_usd(self) -> float:
        return self._cost(
            self.input_tokens_by_model, self.output_tokens_by_model,
            self.input_tokens, self.output_tokens,
        )

    @property
    def gated_cost_usd(self) -> float:
        """What a perfect gate would have cost — the PRD section 3 argument, measured."""
        return self._cost(
            self.gated_input_tokens_by_model, self.gated_output_tokens_by_model,
            self.gated_input_tokens, self.gated_output_tokens,
        )

    def render(self) -> str:
        saved = self.cost_usd - self.gated_cost_usd
        share = (saved / self.cost_usd) if self.cost_usd else 0.0
        return (
            f"{self.messages} messages -> {self.events} events\n"
            f"  no event extracted: {self.empty_messages} ({self.empty_share:.1%})\n"
            f"  parse failures:     {self.parse_failures}\n"
            f"  escalated to large: {self.escalated}\n"
            f"  cache hits:         {self.cache_hits}\n"
            f"  model time:         {self.latency_ms_total / 1000:.1f}s\n"
            f"  tokens:             {self.input_tokens} in / {self.output_tokens} out\n"
            f"\n"
            f"  cost, ungated:      ${self.cost_usd:.4f}\n"
            f"  cost behind a gate: ${self.gated_cost_usd:.4f}  "
            f"({share:.0%} of spend was on messages that carried no state)\n"
            f"\n"
            f"  The gate is not built in V0. This is what one would have saved on this\n"
            f"  corpus, at a 95/5 ratio we chose rather than measured."
        )


class ExtractionCache:
    def __init__(self, path: Path) -> None:
        self.path = Path(path)
        self._data: dict[str, list[dict]] = {}
        if self.path.exists():
            self._data = json.loads(self.path.read_text(encoding="utf-8"))

    @staticmethod
    def key(version: str, message: Message) -> str:
        digest = hashlib.sha256(f"{version}|{message.message_id}|{message.text}".encode()).hexdigest()
        return digest[:20]

    def get(self, key: str) -> list[Event] | None:
        raw = self._data.get(key)
        return [Event.model_validate(item) for item in raw] if raw is not None else None

    def put(self, key: str, events: list[Event]) -> None:
        self._data[key] = [event.model_dump(mode="json") for event in events]

    def flush(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps(self._data), encoding="utf-8")


def run_corpus(
    fixture: Fixture,
    extractor: Extractor,
    catalogue: Catalogue,
    workers: int = 8,
    cache: ExtractionCache | None = None,
) -> tuple[EventLog, RunStats]:
    stats = RunStats(messages=len(fixture.messages))
    by_thread: dict[str, list[Message]] = {}
    for message in fixture.messages:
        by_thread.setdefault(message.thread_id, []).append(message)

    def one(message: Message):
        if cache is not None:
            hit = cache.get(ExtractionCache.key(extractor.version, message))
            if hit is not None:
                return message.message_id, hit, None

        thread = by_thread[message.thread_id]
        position = thread.index(message)
        result = extractor.extract(message, thread[:position], catalogue)
        if cache is not None:
            cache.put(ExtractionCache.key(extractor.version, message), result.events)
        return message.message_id, result.events, result

    with ThreadPoolExecutor(max_workers=workers) as pool:
        collected = list(pool.map(one, fixture.messages))

    log = EventLog()
    for _, events, result in sorted(collected, key=lambda row: row[0]):
        if result is None:
            stats.cache_hits += 1
        else:
            stats.latency_ms_total += result.latency_ms
            stats.input_tokens += result.input_tokens
            stats.output_tokens += result.output_tokens
            stats.parse_failures += int(result.parse_failed)
            stats.escalated += int(result.model == LARGE_MODEL)

            # `tokens_by_model` is empty for extractors that never made a
            # priced call (e.g. FakeExtractor) — attribute the (zero) total
            # to the reported model so the dicts stay consistent either way.
            by_model = result.tokens_by_model or {result.model: (result.input_tokens, result.output_tokens)}
            for model_name, (tin, tout) in by_model.items():
                stats.input_tokens_by_model[model_name] = stats.input_tokens_by_model.get(model_name, 0) + tin
                stats.output_tokens_by_model[model_name] = stats.output_tokens_by_model.get(model_name, 0) + tout

            if events:
                # Tokens a perfect gate would still have had to spend.
                stats.gated_input_tokens += result.input_tokens
                stats.gated_output_tokens += result.output_tokens
                for model_name, (tin, tout) in by_model.items():
                    stats.gated_input_tokens_by_model[model_name] = (
                        stats.gated_input_tokens_by_model.get(model_name, 0) + tin
                    )
                    stats.gated_output_tokens_by_model[model_name] = (
                        stats.gated_output_tokens_by_model.get(model_name, 0) + tout
                    )
        if not events:
            stats.empty_messages += 1
        log.extend(events)

    stats.events = len(log)
    if cache is not None:
        cache.flush()
    return log, stats
