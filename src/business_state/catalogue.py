"""The seller's catalogue, and the resolution step that maps a free-text
reference like "black kurti" onto a SKU id.

SKU_014 and SKU_019 are deliberately confusable. Resolution returning
`unresolved` is a correct outcome, and preferable to a confident wrong guess.
"""

from __future__ import annotations

from difflib import SequenceMatcher

from pydantic import BaseModel, ConfigDict, Field

from business_state.schema import Resolution, Variant

#: Below this similarity we refuse to guess.
FUZZY_FLOOR = 0.55
#: Gap below which a second candidate is reported as an alternative.
ALTERNATIVE_GAP = 0.20


def line_key(sku_id: str, variant_key: str) -> str:
    """The state's per-variant key, e.g. 'SKU_014/M'."""
    return f"{sku_id}/{variant_key}"


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class SkuVariant(_Strict):
    opening_qty: int = Field(ge=0)
    cost: int = Field(ge=0)
    price: int = Field(ge=0)


class Sku(_Strict):
    sku_id: str
    name: str
    aliases: list[str] = Field(default_factory=list)
    variants: dict[str, SkuVariant]


class Catalogue(_Strict):
    skus: dict[str, Sku]

    def line_keys(self) -> list[str]:
        return [
            line_key(sku.sku_id, variant_key)
            for sku in self.skus.values()
            for variant_key in sku.variants
        ]

    def get(self, sku_id: str) -> Sku:
        return self.skus[sku_id]

    def resolve(self, sku_ref: str, variant: Variant | None = None) -> Resolution:
        needle = sku_ref.strip().lower()
        if not needle:
            return Resolution(sku_id=None, method="unresolved", confidence=0.0)

        scored: list[tuple[float, str, str]] = []
        for sku in self.skus.values():
            for candidate, method in [(sku.name, "exact")] + [(a, "alias") for a in sku.aliases]:
                score = SequenceMatcher(None, needle, candidate.lower()).ratio()
                if needle == candidate.lower():
                    score = 1.0
                scored.append((score, sku.sku_id, method))

        scored.sort(key=lambda row: (-row[0], row[1]))
        best_score, best_sku, best_method = scored[0]

        if best_score < FUZZY_FLOOR:
            return Resolution(sku_id=None, method="unresolved", confidence=0.0)

        alternatives = sorted(
            {
                sku_id
                for score, sku_id, _ in scored
                if sku_id != best_sku and best_score - score <= ALTERNATIVE_GAP
            }
        )

        if best_score == 1.0:
            method = best_method
        else:
            method = "fuzzy_match"

        return Resolution(
            sku_id=best_sku,
            method=method,
            confidence=round(best_score, 2),
            alternatives=alternatives,
        )


CATALOGUE = Catalogue(
    skus={
        "SKU_014": Sku(
            sku_id="SKU_014",
            name="black cotton kurti",
            aliases=["kurti black", "cotton kurti"],
            variants={
                "S": SkuVariant(opening_qty=6, cost=720, price=1850),
                "M": SkuVariant(opening_qty=5, cost=720, price=1850),
                "L": SkuVariant(opening_qty=4, cost=720, price=1850),
            },
        ),
        "SKU_019": Sku(
            sku_id="SKU_019",
            name="black embroidered kurti",
            aliases=["embroidered kurti", "work kurti"],
            variants={
                "M": SkuVariant(opening_qty=2, cost=980, price=2400),
                "L": SkuVariant(opening_qty=3, cost=980, price=2400),
            },
        ),
        "SKU_023": Sku(
            sku_id="SKU_023",
            name="blue saree",
            aliases=["blue silk saree", "saree blue"],
            variants={
                "-": SkuVariant(opening_qty=9, cost=1400, price=3200),
            },
        ),
        "SKU_031": Sku(
            sku_id="SKU_031",
            name="cotton palazzo",
            aliases=["palazzo", "palazzo pants"],
            variants={
                "M": SkuVariant(opening_qty=12, cost=320, price=890),
                "L": SkuVariant(opening_qty=8, cost=320, price=890),
            },
        ),
    }
)
