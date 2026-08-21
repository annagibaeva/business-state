from pathlib import Path

from business_state.api import Demo
from business_state.catalogue import CATALOGUE
from business_state.clock import ist
from business_state.messages import load_fixture, load_labels
from business_state.trace import run_adversarial_check, run_all, run_trace_one, run_trace_two

FIXTURES = Path(__file__).resolve().parent.parent / "fixtures"


def _demo() -> Demo:
    return Demo(
        fixture=load_fixture(FIXTURES / "slice_12.json"),
        labels=load_labels(FIXTURES / "slice_12_labels.json"),
        catalogue=CATALOGUE,
        now=ist(2026, 8, 15, 15),
    )


def test_trace_one_completes_a_sale_unattended():
    result = run_trace_one(_demo())
    assert result.passed, result.render()
    assert any("Held" in step.detail for step in result.steps)
    assert any("4" in step.detail for step in result.steps)


def test_trace_two_hedges_and_refuses_to_commit():
    result = run_trace_two(_demo())
    assert result.passed, result.render()
    assert any("refused" in step.detail.lower() for step in result.steps)


def test_adversarial_input_confirms_nothing():
    result = run_adversarial_check(_demo())
    assert result.passed, result.render()


def test_run_all_reports_every_trace():
    # run_all() takes a zero-argument factory, not a Demo — each trace
    # mutates state deliberately and must not share one. Pass the function
    # itself, uncalled.
    results = run_all(_demo)
    assert len(results) == 3
    assert all(r.passed for r in results)
