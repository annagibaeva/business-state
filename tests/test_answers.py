from business_state.answers import answer_availability
from business_state.catalogue import CATALOGUE, line_key
from business_state.clock import ist
from business_state.health import corrupt
from business_state.projection import opening_state

NOW = ist(2026, 8, 14, 19, 45)
KEY = line_key("SKU_014", "M")


def _state():
    return opening_state(CATALOGUE, ist(2026, 8, 14, 9))


def test_grounded_answer_states_the_number_from_state():
    answer = answer_availability(_state(), CATALOGUE, "black cotton kurti", "M", NOW)
    assert answer.grounded is True
    assert answer.hedged is False
    assert "5" in answer.text
    assert answer.sku_id == "SKU_014"


def test_low_health_forces_a_hedge_rather_than_an_assertion():
    state = _state()
    state.evidence[KEY] = corrupt(state.evidence[KEY], NOW)
    answer = answer_availability(state, CATALOGUE, "black cotton kurti", "M", NOW)
    assert answer.hedged is True
    assert "confirm" in answer.text.lower()
    assert "5" not in answer.text


def test_unresolved_reference_hedges_instead_of_guessing():
    answer = answer_availability(_state(), CATALOGUE, "mixer grinder", "M", NOW)
    assert answer.sku_id is None
    assert answer.hedged is True


def test_ambiguous_reference_hedges_and_names_the_ambiguity():
    """"black kurti" fuzzy-matches SKU_014 at 0.76 with SKU_019 reported as
    an alternative (test_catalogue.py). Answering with SKU_014's numbers
    anyway would be a confidently wrong guess — the exact failure mode this
    module's docstring disclaims. Same catalogue call as the projection's
    own fallback resolve() (projection.py's `_resolved_sku_id`), opposite
    policy applied on both sides: refuse rather than guess."""
    answer = answer_availability(_state(), CATALOGUE, "black kurti", "M", NOW)
    assert answer.hedged is True
    assert answer.grounded is True
    assert "5" not in answer.text
    assert "which one" in answer.text.lower()


def test_ambiguous_reference_never_names_a_quantity():
    state = _state()
    state.lines[KEY].reserved = 2  # would otherwise quote "3"
    answer = answer_availability(state, CATALOGUE, "black kurti", "M", NOW)
    assert answer.hedged is True
    for digit in "0123456789":
        assert digit not in answer.text


def test_ungrounded_answer_is_marked_and_cites_no_state():
    answer = answer_availability(_state(), CATALOGUE, "black kurti", "M", NOW, grounded=False)
    assert answer.grounded is False
    assert answer.health is None


def test_read_path_is_measured_and_fast():
    answer = answer_availability(_state(), CATALOGUE, "black cotton kurti", "M", NOW)
    assert answer.read_micros > 0
    assert answer.read_micros < 50_000  # 50ms, the V1 p95 budget


def test_reserved_units_are_excluded_from_the_quoted_number():
    state = _state()
    state.lines[KEY].reserved = 2
    answer = answer_availability(state, CATALOGUE, "black cotton kurti", "M", NOW)
    assert "3" in answer.text
