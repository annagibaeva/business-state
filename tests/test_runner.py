from business_state.catalogue import CATALOGUE
from business_state.clock import ist
from business_state.extract.base import Candidate
from business_state.extract.fake import FakeExtractor
from business_state.extract.runner import ExtractionCache, run_corpus
from business_state.messages import Fixture, Message
from business_state.schema import EventType, Provenance


def _fixture(n: int = 20) -> Fixture:
    return Fixture(
        seed=1,
        generated_at=ist(2026, 8, 21, 22),
        messages=[
            Message(message_id=f"msg_{i:04d}", thread_id="t", author=Provenance.CUSTOMER,
                    author_ref="+919000000042", text="black kurti M chahiye 1",
                    sent_at=ist(2026, 8, 14, 10, i % 60))
            for i in range(1, n + 1)
        ],
    )


def _extractor() -> FakeExtractor:
    return FakeExtractor(version="v0.1", script={
        "msg_0001": [Candidate(type=EventType.ORDER_PLACED, confidence=0.9, fields={
            "sku_ref": "black kurti", "size": "M", "quantity": 1,
            "customer_ref": "+919000000042"})]})


def test_run_corpus_visits_every_message():
    log, stats = run_corpus(_fixture(), _extractor(), CATALOGUE, workers=4)
    assert stats.messages == 20
    assert stats.events == 1


def test_results_are_ordered_by_message_id_not_completion():
    log, _ = run_corpus(_fixture(), _extractor(), CATALOGUE, workers=8)
    ids = [e.source_message_id for e in log.events()]
    assert ids == sorted(ids)


def test_cache_prevents_a_second_pass(tmp_path):
    cache = ExtractionCache(tmp_path / "cache.json")
    _, first = run_corpus(_fixture(), _extractor(), CATALOGUE, workers=4, cache=cache)
    _, second = run_corpus(_fixture(), _extractor(), CATALOGUE, workers=4, cache=cache)
    assert first.cache_hits == 0
    assert second.cache_hits == 20
    assert second.events == first.events


def test_stats_report_the_non_bearing_share():
    _, stats = run_corpus(_fixture(), _extractor(), CATALOGUE, workers=4)
    assert stats.empty_messages == 19
    assert 0.9 < stats.empty_share < 1.0


def test_gated_cost_is_never_more_than_ungated_cost():
    _, stats = run_corpus(_fixture(), _extractor(), CATALOGUE, workers=4)
    assert stats.gated_cost_usd <= stats.cost_usd


def test_cost_is_computed_from_tokens_and_price():
    from business_state.extract.anthropic import PRICES, SMALL_MODEL
    from business_state.extract.runner import RunStats

    stats = RunStats(messages=1, input_tokens=1_000_000, output_tokens=1_000_000)
    expected = PRICES[SMALL_MODEL]["input"] + PRICES[SMALL_MODEL]["output"]
    assert abs(stats.cost_usd - expected) < 1e-9


def test_escalated_tokens_cost_more_than_pricing_everything_at_haiku_rates():
    """An escalated message calls both models, and each call's tokens belong
    to that call's own price. Before this, `RunStats` priced every token at
    `self.model` (which `run_corpus` never advances from the small model),
    so an escalated run under-billed Opus tokens at Haiku rates.

    `FakeExtractor` cannot escalate, so this constructs `RunStats` directly
    with a per-model token split, the shape `run_corpus` now produces.
    """
    from business_state.extract.anthropic import LARGE_MODEL, PRICES, SMALL_MODEL
    from business_state.extract.runner import RunStats

    tokens_in, tokens_out = 1000, 1000

    escalated = RunStats(
        messages=1,
        input_tokens=tokens_in * 2,
        output_tokens=tokens_out * 2,
        input_tokens_by_model={SMALL_MODEL: tokens_in, LARGE_MODEL: tokens_in},
        output_tokens_by_model={SMALL_MODEL: tokens_out, LARGE_MODEL: tokens_out},
    )
    haiku_only = RunStats(
        messages=1,
        input_tokens=tokens_in * 2,
        output_tokens=tokens_out * 2,
        model=SMALL_MODEL,
    )

    assert escalated.cost_usd > haiku_only.cost_usd

    expected = (
        tokens_in / 1e6 * PRICES[SMALL_MODEL]["input"]
        + tokens_out / 1e6 * PRICES[SMALL_MODEL]["output"]
        + tokens_in / 1e6 * PRICES[LARGE_MODEL]["input"]
        + tokens_out / 1e6 * PRICES[LARGE_MODEL]["output"]
    )
    assert abs(escalated.cost_usd - expected) < 1e-9


def test_render_reports_both_costs_and_parse_failures():
    _, stats = run_corpus(_fixture(), _extractor(), CATALOGUE, workers=4)
    text = stats.render()
    assert "cost, ungated" in text
    assert "cost behind a gate" in text
    assert "parse failures" in text
