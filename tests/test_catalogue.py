from business_state.catalogue import CATALOGUE, FUZZY_FLOOR, line_key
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


def test_fuzzy_floor_has_not_silently_slid_down():
    # Below 0.50, unrelated product references (e.g. "black jeans", best score
    # 0.50 against "palazzo pants") start matching real SKUs. If this needs to
    # move, move it deliberately and re-check test_near_miss_reference_is_unresolved.
    assert FUZZY_FLOOR >= 0.50


def test_near_miss_reference_is_unresolved():
    # "black jeans" shares vocabulary with the catalogue (best score 0.50
    # against SKU_031's alias "palazzo pants") but this seller doesn't stock
    # jeans. This sits in the band a threshold tweak would actually move
    # through, unlike "mixer grinder" (0.33), which no realistic tuning
    # would ever reach.
    resolution = CATALOGUE.resolve("black jeans", Variant(size="M"))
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
