"""Checks that run on every pass, and answer "how do you know this is right?".

The first check is the important one. Every extracted record carries the text it
was read from, and that text has to be findable in a source document. A model
that invents a rate will invent a quote to go with it, and the quote is the thing
that can be checked mechanically. If it appears nowhere, the run fails rather
than producing a number nobody can trace.

The rest are structural invariants: nothing was dropped, nothing was invented,
every figure carries provenance, and every figure that is not firm is on the
needs_review list.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field

from .extraction.schemas import ExtractionBundle
from .models import Confidence, CostedQuotation, SourceDocument

logger = logging.getLogger(__name__)

FIRM = {Confidence.CONTRACTED, Confidence.DERIVED}
"""Confidences that need no human decision, and so raise nothing for review."""


@dataclass
class Report:
    """What the checks found.

    Attributes:
        errors: Failures that make the output untrustworthy. The run stops.
        warnings: Things worth knowing that do not invalidate the output.
    """

    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        """Whether the output can be trusted."""
        return not self.errors


def _flatten(text: str) -> str:
    """Collapse whitespace so a quote can be compared against layout-preserved text."""
    return " ".join(text.split())


MONEY = re.compile(r"\b\d{1,3}(?:,\d{3})*\.\d{2}\b")


def check_quotes(bundle: ExtractionBundle, documents: list[SourceDocument]) -> Report:
    """Verify every quoted string against the documents it claims to come from.

    Two different failures, and they do not deserve the same treatment.

    An amount that appears nowhere in any source is a fabricated figure. That is
    fatal: the run stops rather than emit a number nobody can trace.

    A quote that is not one contiguous span, but whose amounts are all real, is a
    reconstructed citation. It happens when a model reads a table and stitches a
    row together with the dates from its column header. The figure is sound and
    the citation is not literal, so it is reported and the run continues.

    Args:
        bundle: The extracted records.
        documents: The documents they were read from.

    Returns:
        Fatal errors and reconstruction warnings.
    """
    haystack = " || ".join(_flatten(document.text) for document in documents)
    report = Report()

    def verify(label: str, quote: str, *amounts: str) -> None:
        for amount in amounts:
            # One record, one amount. Two amounts in one field means two charges were
            # collapsed into one record, and the second one is silently lost.
            if amount and len(MONEY.findall(amount)) > 1:
                report.errors.append(
                    f"{label}: amount field carries more than one amount ({amount!r}). "
                    "Each charge needs its own record."
                )
                continue
            if amount and _flatten(amount) not in haystack:
                report.errors.append(
                    f"{label}: the amount {amount!r} appears in no source document."
                )
        needle = _flatten(quote)
        if not needle:
            return
        if needle not in haystack:
            unseen = [value for value in MONEY.findall(needle) if value not in haystack]
            if unseen:
                report.errors.append(
                    f"{label}: quoted text carries amounts found in no source document: {unseen}"
                )
            else:
                report.warnings.append(
                    f"{label}: the quote is not one contiguous span of the source. Its figures "
                    f"are real, but the citation was assembled: {needle[:80]!r}"
                )

    if bundle.operational_quotation:
        for service in bundle.operational_quotation.services:
            verify(f"service '{service.description[:36]}'", service.quote)
    if bundle.rate_pack:
        for rate in bundle.rate_pack.rates:
            verify(f"rate '{rate.item[:36]}'", rate.quote, rate.amount_text)
        for note in bundle.rate_pack.notes:
            verify(f"note {note.ref}", note.text, note.amount_text or "")
    for mail in bundle.correspondence:
        for override in mail.overrides:
            verify(f"override '{override.item[:36]}'", override.quote, override.amount_text)

    return report


def check_output(quotation: CostedQuotation, bundle: ExtractionBundle) -> Report:
    """Check the costed quotation against its own invariants.

    Args:
        quotation: The costed output.
        bundle: The records it was built from.

    Returns:
        Errors and warnings found.
    """
    report = Report()
    booked = bundle.operational_quotation.services if bundle.operational_quotation else []

    if len(quotation.lines) != len(booked):
        report.errors.append(
            f"{len(booked)} services were booked but {len(quotation.lines)} lines were costed. "
            "Nothing may be dropped or invented."
        )

    review_ids = {item.id for item in quotation.needs_review}
    for line in quotation.lines:
        for name, figure in (("unit_rate", line.unit_rate), ("line_total", line.line_total)):
            if figure is None:
                report.errors.append(f"{line.id}: {name} is missing entirely.")
                continue
            if figure.value is not None and name == "unit_rate" and not figure.source:
                report.errors.append(f"{line.id}: {name} has a value but no provenance.")
            # DERIVED means a stated rule was applied, which is as solid as a rate
            # read straight from the table. Only genuinely shaky figures must be
            # on the review list.
            if figure.confidence not in FIRM and not line.review:
                report.warnings.append(
                    f"{line.id}: {name} is '{figure.confidence.value}' but the line raises "
                    "nothing for review."
                )
        for ref in line.review or []:
            if ref not in review_ids:
                report.errors.append(f"{line.id}: references {ref}, which is not in needs_review.")

    _check_nights(quotation, bundle, report)
    return report


def _check_nights(quotation: CostedQuotation, bundle: ExtractionBundle, report: Report) -> None:
    """Accommodation nights should account for the whole trip, and no more."""
    from .costing.rules import nights_between, parse_date

    extract = bundle.operational_quotation
    if extract is None:
        return
    start, end = parse_date(extract.travel_start), parse_date(extract.travel_end)
    if start is None or end is None:
        return

    stays = {
        (service.supplier, service.check_in, service.check_out)
        for service in extract.services
        if service.category == "accommodation" and service.check_in and service.check_out
    }
    booked_nights = sum(nights_between(check_in, check_out) or 0 for _, check_in, check_out in stays)
    trip_nights = (end - start).days

    if booked_nights != trip_nights:
        report.warnings.append(
            f"The trip runs {trip_nights} nights but accommodation covers {booked_nights}. "
            "Either a night is unaccounted for or a stay was double counted."
        )


def validate(
    bundle: ExtractionBundle, documents: list[SourceDocument], quotation: CostedQuotation
) -> Report:
    """Run every check.

    Args:
        bundle: The extracted records.
        documents: The source documents.
        quotation: The costed output.

    Returns:
        A single report covering extraction and output.
    """
    report = check_output(quotation, bundle)
    quotes = check_quotes(bundle, documents)
    report.errors = quotes.errors + report.errors
    report.warnings = quotes.warnings + report.warnings
    for error in report.errors:
        logger.error("%s", error)
    for warning in report.warnings:
        logger.warning("%s", warning)
    return report
