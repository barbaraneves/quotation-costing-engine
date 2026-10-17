"""What the model returns from the extraction call.

Every money value comes back as a verbatim string, never a number. The model
copies "1,245.00" out of the document and code turns it into a Decimal. A model
transcribing is doing what it is good at; a model normalising arithmetic is doing
what code does perfectly.

Every record carries a `quote`: the text it was read from, copied character for
character. Provenance is then computed rather than claimed, by finding that quote
in the source documents. A quote that appears in no document is a hallucination
and the run fails on it.
"""

from __future__ import annotations

from decimal import Decimal, InvalidOperation
from typing import Optional

from pydantic import BaseModel, Field


def parse_money(text: Optional[str]) -> Optional[Decimal]:
    """Turn a transcribed amount into a Decimal.

    Args:
        text: An amount as written, e.g. "1,245.00" or "USD 375.00".

    Returns:
        The amount, or None if it cannot be parsed.
    """
    if not text:
        return None
    cleaned = "".join(ch for ch in text if ch.isdigit() or ch in ".,").replace(",", "")
    try:
        return Decimal(cleaned)
    except (InvalidOperation, ValueError):
        return None


class QuotedService(BaseModel):
    """One booked thing that has to be priced.

    An accommodation block naming two room types is two services. An "Included:"
    sub-item is its own service, because a levy or a supplement is a charge in
    its own right.
    """

    date: str = Field(description="Service date, YYYY-MM-DD. Stay start date for accommodation.")
    category: str = Field(
        description="accommodation, transfer, activity, day_tour, flight, meet_and_greet "
        "or supplement."
    )
    location: Optional[str] = Field(
        default=None, description="Section heading the service sits under, e.g. 'Johannesburg'."
    )
    supplier: Optional[str] = Field(default=None, description="Property or operator name.")
    description: str = Field(description="The service as booked, including room type.")
    basis: Optional[str] = Field(default=None, description="Meal basis, e.g. 'Bed and Breakfast'.")
    unit_as_written: Optional[str] = Field(
        default=None, description="Unit the quotation printed, e.g. 'Per Vehicle One Way'."
    )
    count: Optional[int] = Field(
        default=None, description="How many, e.g. 2 for '2 x Tented Suite'."
    )
    check_in: Optional[str] = Field(default=None, description="YYYY-MM-DD, accommodation only.")
    check_out: Optional[str] = Field(default=None, description="YYYY-MM-DD, accommodation only.")
    pickup: Optional[str] = Field(default=None, description="Transfers only.")
    dropoff: Optional[str] = Field(default=None, description="Transfers only.")
    quote: str = Field(description="The text this was read from, copied exactly.")


class OperationalQuotationExtract(BaseModel):
    """What the operational quotation says was booked."""

    reference: Optional[str] = Field(default=None, description="Quotation reference.")
    travel_start: Optional[str] = Field(default=None, description="YYYY-MM-DD.")
    travel_end: Optional[str] = Field(default=None, description="YYYY-MM-DD.")
    travellers: Optional[int] = Field(default=None, description="Number of travellers.")
    services: list[QuotedService] = Field(default_factory=list, description="In document order.")


class RateRow(BaseModel):
    """One priced row of the rate pack."""

    section: Optional[str] = Field(default=None, description="Section heading above the row.")
    supplier: Optional[str] = Field(default=None, description="Property or operator.")
    item: str = Field(description="Room type, routing or service the rate is for.")
    basis: Optional[str] = Field(default=None, description="Meal or inclusion basis.")
    season: Optional[str] = Field(default=None, description="Season band name, where seasonal.")
    amount_text: str = Field(description="The rate exactly as printed, e.g. '1,245.00'.")
    unit: str = Field(description="What one unit is, e.g. 'per person sharing per night'.")
    validity_start: Optional[str] = Field(default=None, description="YYYY-MM-DD.")
    validity_end: Optional[str] = Field(default=None, description="YYYY-MM-DD.")
    notes: Optional[str] = Field(default=None, description="Any note attached to the row.")
    quote: str = Field(description="The text this row was read from, copied exactly.")


class RuleNote(BaseModel):
    """A note or general condition that changes how a rate is applied.

    These matter as much as the rates: the note saying a triple is charged at the
    standard per-person rate, and the condition saying correspondence overrides
    the pack, are each the difference between a right and a wrong number.
    """

    ref: str = Field(description="The note's reference, e.g. '2a', '4a', 'section 9'.")
    text: str = Field(description="What the note says, copied exactly.")
    applies_to: Optional[str] = Field(default=None, description="What it governs.")
    amount_text: Optional[str] = Field(default=None, description="Amount it names, as printed.")
    unit: Optional[str] = Field(default=None, description="Unit for that amount.")


class RatePackExtract(BaseModel):
    """The rate pack: its rates and the rules around them."""

    pack_ref: Optional[str] = Field(default=None, description="Pack reference.")
    compiled_date: Optional[str] = Field(default=None, description="YYYY-MM-DD.")
    currency: Optional[str] = Field(default=None, description="Currency of the rates.")
    rates: list[RateRow] = Field(default_factory=list)
    notes: list[RuleNote] = Field(default_factory=list)


class RateOverride(BaseModel):
    """A rate stated in correspondence, which may replace one in the pack."""

    supplier: str = Field(description="Which supplier the rate is for.")
    item: str = Field(description="Room type or service.")
    basis: Optional[str] = Field(default=None, description="Meal or inclusion basis.")
    amount_text: str = Field(description="The rate exactly as written.")
    unit: str = Field(description="What one unit is.")
    quote: str = Field(description="The line this was read from, copied exactly.")


class CorrespondenceExtract(BaseModel):
    """A supplier email, and what it claims about rates."""

    sender: Optional[str] = Field(default=None, description="Who sent it.")
    supplier: Optional[str] = Field(default=None, description="Supplier the mail is about.")
    sent_date: Optional[str] = Field(default=None, description="YYYY-MM-DD.")
    subject: Optional[str] = Field(default=None, description="Subject line.")
    claims_supersedes: bool = Field(
        default=False, description="True if it says these rates replace what is on file."
    )
    effective_scope: Optional[str] = Field(
        default=None, description="What the new rates apply to, e.g. 'all 2027 arrivals'."
    )
    overrides: list[RateOverride] = Field(default_factory=list)


class ExtractionBundle(BaseModel):
    """Everything extracted from the folder, in one call."""

    operational_quotation: Optional[OperationalQuotationExtract] = None
    rate_pack: Optional[RatePackExtract] = None
    correspondence: list[CorrespondenceExtract] = Field(default_factory=list)
