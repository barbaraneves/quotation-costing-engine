"""Collecting everything a human has to resolve.

The needs_review list is the actual product. Any engine can produce numbers; the
useful thing is a system that says which of its numbers are shaky and why.

Items are keyed on supplier, field and issue rather than on the line, so a single
problem affecting several lines is reported once with every line it touches,
instead of the same finding repeated four times.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal
from typing import Optional

from ..models import NeedsReviewItem

BLOCKING = "blocking"
"""The quotation cannot go to a client at all until this is answered."""

MATERIAL = "material"
"""It can be priced, but real money turns on the answer."""

ADVISORY = "advisory"
"""Worth a look. Small or no financial consequence."""


@dataclass
class ReviewSeed:
    """One finding, before it has been given an id and merged with its siblings."""

    severity: str
    field: str
    issue: str
    resolution: str
    supplier: Optional[str] = None
    exposure: Optional[Decimal] = None


@dataclass
class ReviewLog:
    """Accumulates findings across the run and numbers them at the end."""

    _seen: dict[tuple, str] = field(default_factory=dict)
    _items: dict[str, NeedsReviewItem] = field(default_factory=dict)

    def add(self, line_id: str, seed: ReviewSeed) -> str:
        """Record a finding against a line.

        Args:
            line_id: The costed line raising it.
            seed: The finding.

        Returns:
            The id of the needs_review item, new or existing, so the line can
            reference it.
        """
        key = (seed.supplier, seed.field, seed.issue)
        if key in self._seen:
            item_id = self._seen[key]
            item = self._items[item_id]
            if line_id not in item.lines:
                item.lines.append(line_id)
            if seed.exposure is not None:
                item.exposure = (item.exposure or Decimal(0)) + seed.exposure
            return item_id

        item_id = f"R-{len(self._items) + 1:03d}"
        self._seen[key] = item_id
        self._items[item_id] = NeedsReviewItem(
            id=item_id,
            severity=seed.severity,
            lines=[line_id],
            supplier=seed.supplier,
            field=seed.field,
            issue=seed.issue,
            resolution=seed.resolution,
            exposure=seed.exposure,
        )
        return item_id

    def items(self) -> list[NeedsReviewItem]:
        """Return the findings, most serious first.

        Returns:
            Blocking items, then material, then advisory, each group in the order
            it was found.
        """
        order = {BLOCKING: 0, MATERIAL: 1, ADVISORY: 2}
        return sorted(self._items.values(), key=lambda item: order.get(item.severity, 3))
