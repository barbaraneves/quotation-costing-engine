"""Domain models for the costed quotation.

Two ideas carry the file. A commercial number is never bare: it is a `Figure`,
which holds the value together with where it came from and how far it can be
trusted, so provenance cannot be separated from the number by accident. And
confidence is a label with a reason rather than a score, because "expired
tariff" and "I assumed the transfer runs both ways" are different problems and
0.6 does not say which is which.

Money is Decimal throughout and only becomes a float at the JSON boundary.
"""

from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal
from enum import Enum
from typing import Annotated, Optional

from pydantic import BaseModel, Field, PlainSerializer


def _serialize_money(value: Optional[Decimal]) -> Optional[float]:
    """Render an amount as a two-decimal JSON number."""
    if value is None:
        return None
    return float(value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


Money = Annotated[
    Optional[Decimal],
    PlainSerializer(_serialize_money, return_type=Optional[float], when_used="json"),
]


def _serialize_count(value: Optional[Decimal]) -> int | float | None:
    """Render a quantity as a JSON number, whole where it is whole."""
    if value is None:
        return None
    return int(value) if value == value.to_integral_value() else float(value)


Count = Annotated[
    Optional[Decimal],
    PlainSerializer(_serialize_count, return_type=int | float | None, when_used="json"),
]


class Confidence(str, Enum):
    """How a figure was arrived at. Ordered strongest to weakest."""

    CONTRACTED = "contracted"
    """Read from a current signed rate whose unit matches the booked service."""

    SUPERSEDED = "superseded"
    """The rate pack was overridden by later supplier correspondence."""

    DERIVED = "derived"
    """A documented rule was applied rather than a rate read directly."""

    ASSUMED = "assumed"
    """An assumption was needed. It is stated in `why`."""

    EXPIRED = "expired"
    """The rate exists but its validity does not cover the travel date."""

    AMBIGUOUS = "ambiguous"
    """The documents support more than one value. Both are in `options`."""

    UNRESOLVED = "unresolved"
    """No rate could be established. The figure carries no value."""

    @classmethod
    def weakest(cls, values: "list[Confidence]") -> "Confidence":
        """The least trustworthy confidence in `values`, for rolling up totals."""
        order = list(cls)
        return max(values, key=order.index) if values else cls.CONTRACTED


class Option(BaseModel):
    """One reading the documents allow, on an ambiguous figure.

    The readings are listed rather than one being picked, because picking one and
    presenting it as settled is the failure this project exists to avoid.
    """

    value: Money = None
    why: str = Field(description="Which reading of the documents gives this value.")
    source: Optional[str] = Field(default=None, description="Document and location.")


class Figure(BaseModel):
    """A commercial number with its provenance and its confidence."""

    value: Money = Field(default=None, description="The amount. Null when unresolved.")
    confidence: Confidence
    why: str = Field(description="Why this value, and why this confidence.")
    source: Optional[str] = Field(
        default=None, description="Document and where in it, e.g. 'pack.pdf - page 2, line 14'."
    )
    quote: Optional[str] = Field(
        default=None, description="Text copied from the source, checked against the raw document."
    )
    options: Optional[list[Option]] = Field(
        default=None, description="Set only when confidence is 'ambiguous'."
    )


class CostedLine(BaseModel):
    """One service from the operational quotation, priced.

    `quantity` and `unit` are what pricing was actually done on, which is not
    always what the quotation printed. A suite quoted per person sharing is
    multiplied by travellers, not by rooms.
    """

    id: str = Field(description="Stable line reference, e.g. 'L03'.")
    date: Optional[str] = Field(default=None, description="Service date, ISO 8601.")
    service: str = Field(description="Supplier and service as booked.")
    quantity: Count = Field(default=None, description="How many units are charged.")
    unit: Optional[str] = Field(default=None, description="What one unit is, from the rate source.")
    unit_rate: Optional[Figure] = None
    line_total: Optional[Figure] = None
    review: Optional[list[str]] = Field(
        default=None, description="Ids of needs_review items this line raised."
    )


class NeedsReviewItem(BaseModel):
    """Something a human has to resolve before this quotation could be sent.

    `supplier` and `field` are separate keys because the next thing a system like
    this does is act on the item: write to the supplier, read the reply, update
    the field. Prose cannot be routed.
    """

    id: str = Field(description="Stable reference, e.g. 'R-002'.")
    severity: str = Field(description="'blocking', 'material' or 'advisory'.")
    lines: list[str] = Field(description="Costed line ids this affects.")
    supplier: Optional[str] = Field(default=None, description="Who has to be asked.")
    field: str = Field(description="Which field is in doubt, e.g. 'unit_rate'.")
    issue: str = Field(description="What is wrong, and why it cannot be settled here.")
    resolution: str = Field(description="What a human should do about it.")
    exposure: Money = Field(default=None, description="Money at stake between the readings.")


class Totals(BaseModel):
    """The totals, stated honestly given what could be resolved.

    There is deliberately no single headline number.
    """

    resolved: Money = Field(default=None, description="Sum of lines that priced with no doubt.")
    low: Money = Field(default=None, description="Total if every ambiguity resolves cheapest.")
    high: Money = Field(default=None, description="Total if every ambiguity resolves dearest.")
    unpriced_lines: int = Field(description="Lines carrying no rate at all.")
    statement: str = Field(description="Plain-English statement of what these totals are.")


class CostedQuotation(BaseModel):
    """The complete output document."""

    quotation_ref: Optional[str] = None
    currency: str = Field(default="USD", description="Currency of every figure in the file.")
    travellers: Optional[int] = None
    lines: list[CostedLine] = Field(default_factory=list)
    needs_review: list[NeedsReviewItem] = Field(default_factory=list)
    totals: Optional[Totals] = None

    def to_json_dict(self) -> dict:
        """Render for the output file, dropping keys that carry no information."""
        return self.model_dump(mode="json", exclude_none=True)


class DocumentType(str, Enum):
    """What kind of document an input file turned out to be."""

    OPERATIONAL_QUOTATION = "operational_quotation"
    RATE_PACK = "rate_pack"
    CORRESPONDENCE = "correspondence"
    UNKNOWN = "unknown"


class SourceDocument(BaseModel):
    """An input file and its text, before anything has been decided about it."""

    filename: str
    text: str = Field(description="Extracted text, with layout preserved where possible.")
    pages: list[str] = Field(default_factory=list, description="Text per page, for source locators.")


class Classification(BaseModel):
    """What a document is, how sure we are, and on what evidence."""

    filename: str
    type: DocumentType
    confidence: float = Field(description="0 to 1. Below the threshold the model is asked.")
    signals: list[str] = Field(
        default_factory=list, description="Evidence behind the decision, strongest first."
    )
    used_llm: bool = Field(default=False, description="Whether the model was needed.")

    @property
    def confident(self) -> bool:
        """Whether this classification can be acted on."""
        from . import config

        return self.type is not DocumentType.UNKNOWN and self.confidence >= config.CLASSIFY_THRESHOLD


class ValidationReport(BaseModel):
    """The outcome of the checks in :mod:`src.validation`."""

    ok: bool = Field(description="False means the output should not be trusted.")
    errors: list[str] = Field(
        default_factory=list,
        description="Fatal: a fabricated amount, a dropped line, a figure with no provenance.",
    )
    warnings: list[str] = Field(
        default_factory=list,
        description="Non-fatal: an assembled citation, nights that do not add up.",
    )


class ClassifyResponse(BaseModel):
    """What POST /classify returns."""

    documents: list[Classification] = Field(description="One verdict per uploaded file.")


class CostResponse(BaseModel):
    """What POST /cost-quotation returns."""

    classifications: list[Classification] = Field(
        description="What each uploaded file was found to be."
    )
    validation: Optional[ValidationReport] = None
    quotation: Optional[CostedQuotation] = None


class HealthResponse(BaseModel):
    """What GET /health returns."""

    status: str = Field(description="'ok' when the service is running.")
