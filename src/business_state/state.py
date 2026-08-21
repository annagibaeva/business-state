"""The projected state. Never written directly — only produced by `projection.project`."""

from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Evidence(_Strict):
    """What we know about how much to trust one stock line.

    `mutations_since_observation` is the drift term: how many quantity changes
    have been inferred since anyone last looked at the shelf.
    """

    last_observed_at: datetime | None = None
    last_observed_qty: int | None = None
    observation_count: int = 0
    seller_confirmed: bool = False
    mutations_since_observation: int = 0


class StockLine(_Strict):
    sku_id: str
    variant_key: str
    on_hand: int
    reserved: int = 0
    #: Units owed by orders that are confirmed, unpaid and uncancelled.
    #: `reserved` and `committed` are two separate hard-constraint pools —
    #: a UI hold and a seller-recorded order both draw against the same
    #: `on_hand`, and both must be subtracted from `available` or the two
    #: paths can independently approve the same last unit.
    committed: int = 0
    list_price: int
    last_quoted_price: int | None = None

    @property
    def available(self) -> int:
        return max(0, self.on_hand - self.reserved - self.committed)


class OrderRecord(_Strict):
    order_ref: str
    sku_id: str | None
    variant_key: str
    quantity: int
    unit_price: int | None
    customer_ref: str
    placed_at: datetime
    paid: bool = False
    cancelled: bool = False


class State(_Strict):
    lines: dict[str, StockLine] = Field(default_factory=dict)
    evidence: dict[str, Evidence] = Field(default_factory=dict)
    orders: dict[str, OrderRecord] = Field(default_factory=dict)
    #: reservation_id -> (line_key, quantity), so a release can find and
    #: undo the exact hold it created rather than guessing which line to
    #: decrement.
    holds: dict[str, tuple[str, int]] = Field(default_factory=dict)
    as_of: datetime
    applied: int = 0
    skipped_proposals: int = 0
    orphan_payments: int = 0
    unresolved: int = 0
