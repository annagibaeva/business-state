from business_state.catalogue import CATALOGUE, line_key
from business_state.schema import Variant


def test_exact_name_resolves_exactly():
    resolution = CATALOGUE.resolve("black cotton kurti", Variant(size="M"))
    assert resolution.sku_id == "SKU_014"
    assert resolution.method == "exact"
    assert resolution.confidence == 1.0


def test_ambiguous_reference_resolves_with_alternatives():
    resolution = CATALOGUE.resolve("black kurti", Variant(size="M"))
    assert resolution.sku_id == "SKU_014"
    assert resolution.method == "fuzzy_match"
    assert "SKU_019" in resolution.alternatives
    assert resolution.confidence < 1.0


def test_typo_still_resolves_via_fuzzy_match():
    for typo in ("black kurthi", "black kurtii", "black kurta"):
        resolution = CATALOGUE.resolve(typo, Variant(size="M"))
        assert resolution.sku_id in {"SKU_014", "SKU_019"}, typo


def test_unknown_reference_is_unresolved_not_guessed():
    resolution = CATALOGUE.resolve("mixer grinder", Variant(size="M"))
    assert resolution.sku_id is None
    assert resolution.method == "unresolved"
    assert resolution.confidence == 0.0


def test_alias_resolution_beats_fuzzy():
    resolution = CATALOGUE.resolve("blue saree", None)
    assert resolution.sku_id == "SKU_023"
    assert resolution.method in {"exact", "alias"}


def test_line_keys_cover_every_variant():
    keys = CATALOGUE.line_keys()
    assert line_key("SKU_014", "M") in keys
    assert len(keys) == len(set(keys))
