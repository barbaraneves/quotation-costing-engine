"""Pricing the quotation. No model runs here or anywhere downstream.

Every decision in this module is one a document already made explicitly, so the
work is arithmetic and rule application, which code does exactly right every
time and a language model does approximately right most of the time. The engine's
job is to be honest about which of the two kinds of number it is producing.
"""

from __future__ import annotations

import logging
import re
from decimal import Decimal
from typing import Optional

from .. import config
from ..extraction.documents import locate
from ..extraction.schemas import (
    CorrespondenceExtract,
    ExtractionBundle,
    QuotedService,
    RateRow,
    parse_money,
)
from ..models import (
    Confidence,
    CostedLine,
    CostedQuotation,
    Figure,
    Option,
    SourceDocument,
    Totals,
)
from . import resolver, rules
from .review import ADVISORY, BLOCKING, MATERIAL, ReviewLog, ReviewSeed

logger = logging.getLogger(__name__)


class CostingEngine:
    """Turns extracted records into a costed quotation."""

    def __init__(self, bundle: ExtractionBundle, documents: Optional[list[SourceDocument]] = None):
        """
        Args:
            bundle: Records extracted from the input folder.
            documents: Source documents, used to turn a quote into a page and
                line reference. Provenance without them is document-level only.
        """
        self.bundle = bundle
        self.documents = documents or []
        self.quotation = bundle.operational_quotation
        self.pack = bundle.rate_pack
        self.notes = self.pack.notes if self.pack else []
        self.rates: list[RateRow] = (self.pack.rates if self.pack else []) + rules.notes_as_rates(
            self.notes
        )
        self.travellers = (self.quotation.travellers if self.quotation else None) or 1
        self.review = ReviewLog()
        self._attach_suppliers()

    def _attach_suppliers(self) -> None:
        """Give each included sub-item the supplier of the block it belongs to.

        In the quotation an "Included:" line sits under a service and belongs to
        it. Extraction flattens them into a list, which loses that link, and a
        conservation levy with no supplier cannot be told from another property's
        levy by name alone. Document order restores it: a supplement inherits the
        supplier of the nearest service above it on the same date.
        """
        if self.quotation is None:
            return
        carried: Optional[str] = None
        carried_date: Optional[str] = None
        for service in self.quotation.services:
            if service.supplier:
                carried, carried_date = service.supplier, service.date
            elif service.category == "supplement" and service.date == carried_date:
                service.supplier = carried

    # -- provenance --------------------------------------------------------- #

    def _source(self, quote: Optional[str]) -> Optional[str]:
        """Find which document a quote came from, and where in it.

        Provenance is computed rather than taken on trust: the quote is searched
        for in the source text. A quote found nowhere is a hallucination, and
        :mod:`src.validation` fails the run on it.
        """
        if not quote:
            return None
        needle = " ".join(quote.split())[:120]
        for document in self.documents:
            if needle and needle in " ".join(document.text.split()):
                return locate(document, needle)
        return None

    # -- rate selection ----------------------------------------------------- #

    def _override_for(self, service: QuotedService) -> Optional[tuple]:
        """Find supplier correspondence that replaces the pack rate for a service."""
        precedence = rules.correspondence_wins(self.notes)
        for mail in self.bundle.correspondence:
            if not mail.claims_supersedes:
                continue
            found = resolver.find_override(service, mail.overrides)
            if found:
                return found, mail, precedence
        return None

    def _override_exposure(self, service: QuotedService, applied: Decimal) -> Optional[Decimal]:
        """How much the correspondence rate differs from the pack rate over the line.

        Args:
            service: The booked service.
            applied: The rate actually used, from the correspondence.

        Returns:
            The difference across the whole line, or None if the pack has no
            competing rate to compare against.
        """
        matches = resolver.candidates(service, self.rates)
        if not matches:
            return None
        pack_amount = parse_money(matches[0].rate.amount_text)
        if pack_amount is None:
            return None
        nights = rules.nights_between(service.check_in, service.check_out) or 1
        return abs(applied - pack_amount) * nights * (service.count or 1)

    def _seasonal_rows(self, matches: list[resolver.Match]) -> list[RateRow]:
        """Return the season variants of the best-matching item, if it is seasonal."""
        best = matches[0].rate
        if not best.season:
            return []
        key = resolver.normalise(f"{best.supplier or ''} {best.item}")
        return [
            match.rate
            for match in matches
            if match.rate.season
            and resolver.normalise(f"{match.rate.supplier or ''} {match.rate.item}") == key
        ]

    # -- line building ------------------------------------------------------ #

    def run(self) -> CostedQuotation:
        """Price every service in the operational quotation.

        Returns:
            The costed quotation, with a needs_review list and honest totals.
        """
        if self.quotation is None:
            return CostedQuotation(
                currency=config.CURRENCY,
                totals=Totals(
                    unpriced_lines=0,
                    statement="No operational quotation was found in the input folder.",
                ),
            )

        lines = [
            self._cost(index, service)
            for index, service in enumerate(self.quotation.services, start=1)
        ]
        return CostedQuotation(
            quotation_ref=self.quotation.reference,
            currency=(self.pack.currency if self.pack else None) or config.CURRENCY,
            travellers=self.quotation.travellers,
            lines=lines,
            needs_review=self.review.items(),
            totals=self._totals(lines),
        )

    def _cost(self, index: int, service: QuotedService) -> CostedLine:
        """Price one service."""
        line_id = f"L{index:02d}"
        label = f"{service.supplier + ' - ' if service.supplier else ''}{service.description}"
        line = CostedLine(id=line_id, date=service.date, service=" ".join(label.split()))

        for handler in (
            self._as_flight,
            self._as_complimentary,
            self._as_triple,
            self._as_override,
            self._as_pack_rate,
        ):
            if handler(line, service):
                return line

        self._unresolved(line, service, "no rate for this service appears in the pack")
        return line

    # -- handlers, tried in order ------------------------------------------- #

    def _as_flight(self, line: CostedLine, service: QuotedService) -> bool:
        """Air is quoted live and is not carried in the pack."""
        if service.category != "flight":
            return False
        note = rules.air_not_carried(self.notes)
        why = rules.cite(note, "Airfares are not carried in the rate pack.")
        line.unit_rate = Figure(
            confidence=Confidence.UNRESOLVED,
            why=why,
            source=self._source(note.text if note else None),
            quote=note.text if note else None,
        )
        line.line_total = Figure(confidence=Confidence.UNRESOLVED, why=why)
        line.review = [
            self.review.add(
                line.id,
                ReviewSeed(
                    severity=BLOCKING,
                    supplier=service.supplier,
                    field="unit_rate",
                    issue="A current airfare is needed for this booking. "
                    + rules.cite(note, "This engine does not price flights from saved tariffs."),
                    resolution="Get a live fare from the airline or consolidator for this "
                    "sector and the travel date, then re-cost.",
                ),
            )
        ]
        return True

    def _as_complimentary(self, line: CostedLine, service: QuotedService) -> bool:
        """A transfer the pack includes free when a condition is met."""
        if "complimentary" not in service.description.lower():
            return False
        note = rules.complimentary_transfer(self.notes)
        nights = self._nights_near(service)
        why = rules.cite(note, "The pack includes this transfer at no charge.")
        if nights is not None:
            why = f"{why} The stay is {nights} nights."
        figure = Figure(
            value=Decimal(0),
            confidence=Confidence.DERIVED,
            why=why,
            source=self._source(note.text if note else None),
            quote=note.text if note else None,
        )
        line.quantity = Decimal(1)
        line.unit = "included"
        line.unit_rate = figure
        line.line_total = figure.model_copy(update={"why": "No charge."})
        return True

    def _as_triple(self, line: CostedLine, service: QuotedService) -> bool:
        """A third guest sharing a room, where the pack says no supplement applies."""
        if "triple" not in service.description.lower():
            return False
        note = rules.triple_occupancy(self.notes)
        if note is None or "no supplement" not in note.text.lower():
            return False
        figure = Figure(
            value=Decimal(0),
            confidence=Confidence.DERIVED,
            why=rules.cite(note, "No supplement applies to triple occupancy."),
            source=self._source(note.text),
            quote=note.text,
        )
        line.quantity = Decimal(1)
        line.unit = "per group"
        line.unit_rate = figure
        line.line_total = figure.model_copy(
            update={"why": "No charge. The third guest pays the standard per-person rate, "
            "which is already carried on the accommodation line."}
        )
        return True

    def _as_override(self, line: CostedLine, service: QuotedService) -> bool:
        """A rate restated in supplier correspondence, which the pack says wins."""
        found = self._override_for(service)
        if found is None:
            return False
        override, mail, precedence = found
        amount = parse_money(override.amount_text)
        if amount is None:
            return False

        why = (
            f"{rules.cite(precedence, 'Supplier correspondence overrides the pack.')} "
            f"The email of {mail.sent_date} restates this rate for {mail.effective_scope}."
        )
        self._apply(line, service, amount, override.unit, Confidence.SUPERSEDED, why, override.quote)

        seeds = [
            ReviewSeed(
                severity=MATERIAL,
                supplier=override.supplier,
                field="unit_rate",
                issue=self._override_issue(mail),
                resolution="Confirm with the supplier that the emailed rates stand, and have "
                "the rate pack reissued so the two agree.",
                exposure=self._override_exposure(service, amount),
            )
        ]
        line.review = [self.review.add(line.id, seed) for seed in seeds]
        return True

    def _override_issue(self, mail: CorrespondenceExtract) -> str:
        """State which of the pack and the email is the stale document.

        Both orderings happen and they are not the same problem. An email that
        post-dates the pack leaves the pack simply out of date. An email the pack
        was compiled after, and still does not carry, means the compilation
        missed a change it had in hand, which is the worse of the two.
        """
        compiled = rules.parse_date(self.pack.compiled_date)
        sent = rules.parse_date(mail.sent_date)
        opening = (
            f"The pack was compiled on {self.pack.compiled_date} and still shows the older rate"
        )
        if compiled and sent and sent < compiled:
            return (
                f"{opening}, although the email restating it is dated {mail.sent_date}, before "
                "that. The pack's own conditions say correspondence wins, so the email rate is "
                "used, but the pack having been compiled afterwards and not carrying the change "
                "means one of the two documents is out of step."
            )
        if not compiled or not sent or compiled == sent:
            chronology = (
                "The pack and email have the same date, so their order within that day is unknown."
                if compiled and sent else
                "At least one document date is missing or unreadable, so their order is unknown."
            )
            return (
                f"The pack and supplier email state different rates. {chronology} "
                "The pack's written precedence rule supports using the email rate; "
                "confirm that the documents refer to the same booking conditions."
            )
        return (
            f"{opening}, and the email restating it is dated {mail.sent_date}, after it. The "
            "pack's own conditions say correspondence wins, so the email rate is used, but the "
            "pack has not been reissued to carry the change and anyone reading it alone would "
            "quote the superseded figure."
        )

    def _as_pack_rate(self, line: CostedLine, service: QuotedService) -> bool:
        """The ordinary path: a rate from the pack."""
        matches = resolver.candidates(service, self.rates)
        if not matches:
            return False

        seasonal = self._seasonal_rows(matches)
        if seasonal:
            return self._as_seasonal(line, service, seasonal)

        if resolver.is_tied(matches):
            return self._as_tied(line, service, matches)

        rate = matches[0].rate
        amount = parse_money(rate.amount_text)
        if amount is None:
            return False

        confidence = Confidence.CONTRACTED
        reasons = [f"Rate pack, {rate.section or 'rate table'}: {rate.item} at {rate.amount_text} "
                   f"{rate.unit}."]
        seeds: list[ReviewSeed] = []

        found = [
            self._check_validity(rate, service, reasons, seeds),
            self._check_location(rate, service, reasons, seeds),
            self._check_routing(rate, service, reasons, seeds),
            self._check_condition(rate, service, reasons, seeds),
        ]
        # The weakest finding wins. An expired rate that also needed an assumption
        # is still expired, whichever check happened to run last.
        confidence = Confidence.weakest([c for c in found if c] or [confidence])

        self._apply(line, service, amount, rate.unit, confidence, " ".join(reasons), rate.quote)

        levy_seed = self._check_levy_basis(line, service, rate, amount)
        if levy_seed:
            seeds.append(levy_seed)
        if seeds:
            line.review = [self.review.add(line.id, seed) for seed in seeds]
        return True

    def _as_tied(self, line: CostedLine, service: QuotedService, matches) -> bool:
        """Two rates fit equally well and charge different amounts, so neither is used."""
        tied = [
            match.rate
            for match in matches
            if matches[0].score - match.score < resolver.TIE
        ]
        options = [
            Option(
                value=parse_money(rate.amount_text),
                why=f"{rate.section or 'rate table'}: {rate.item}",
                source=self._source(rate.quote),
            )
            for rate in tied
        ]
        named = " and ".join(f"'{rate.item}' at {rate.amount_text}" for rate in tied)
        why = (
            f"{len(tied)} rates fit this line equally well and charge different amounts: "
            f"{named}. Nothing in the documents says which one this booking is under."
        )
        line.unit = tied[0].unit
        line.unit_rate = Figure(confidence=Confidence.AMBIGUOUS, why=why, options=options)
        line.line_total = Figure(
            confidence=Confidence.AMBIGUOUS,
            why="No line total, because the rate it would be built on is not settled.",
        )
        line.review = [
            self.review.add(
                line.id,
                ReviewSeed(
                    severity=BLOCKING,
                    supplier=service.supplier,
                    field="unit_rate",
                    issue=f"This line matches {named} with nothing to choose between them. "
                    "Picking either would present a guess as a contracted rate.",
                    resolution="Confirm with the supplier which rate this booking falls under.",
                    exposure=max(option.value for option in options if option.value)
                    - min(option.value for option in options if option.value),
                ),
            )
        ]
        return True

    def _as_seasonal(
        self, line: CostedLine, service: QuotedService, seasonal: list[RateRow]
    ) -> bool:
        """Price a stay night by night, where the pack's season bands may overlap."""
        nights = rules.nights_of_stay(service.check_in, service.check_out)
        if not nights:
            return False

        per_night: list[list[RateRow]] = []
        for night in nights:
            covering = [row for row in seasonal if rules.season_matches(row, night)]
            per_night.append(covering or seasonal)

        ambiguous_nights = [
            night for night, covering in zip(nights, per_night) if len(covering) > 1
        ]
        units = service.count or 1

        def total(pick) -> Decimal:
            return sum(
                (pick(parse_money(row.amount_text) or Decimal(0) for row in covering)
                 for covering in per_night),
                Decimal(0),
            ) * units

        low, high = total(min), total(max)
        line.quantity = Decimal(len(nights) * units)
        line.unit = seasonal[0].unit

        if not ambiguous_nights:
            rate = per_night[0][0]
            amount = parse_money(rate.amount_text)
            line.unit_rate = Figure(
                value=amount,
                confidence=Confidence.CONTRACTED,
                why=f"Rate pack, {rate.season}: {rate.item} at {rate.amount_text} {rate.unit}.",
                source=self._source(rate.quote),
                quote=rate.quote,
            )
            line.line_total = Figure(
                value=high,
                confidence=Confidence.CONTRACTED,
                why=f"{line.quantity} x {rate.amount_text}.",
            )
            return True

        options = [
            Option(
                value=parse_money(row.amount_text),
                why=f"{row.season} ({row.validity_start} to {row.validity_end})",
                source=self._source(row.quote),
            )
            for row in seasonal
        ]
        dates = ", ".join(night.isoformat() for night in ambiguous_nights)
        why = (
            f"The pack's season bands both cover {dates}, so the rate for "
            f"{'that night' if len(ambiguous_nights) == 1 else 'those nights'} is not settled."
        )
        line.unit_rate = Figure(
            confidence=Confidence.AMBIGUOUS,
            why=why,
            source=self._source(seasonal[0].quote),
            quote=seasonal[0].quote,
            options=options,
        )
        line.line_total = Figure(
            confidence=Confidence.AMBIGUOUS,
            why=f"Between {low} and {high} depending on which band applies.",
            options=[
                Option(value=low, why="every ambiguous night at the lower season rate"),
                Option(value=high, why="every ambiguous night at the higher season rate"),
            ],
        )
        line.review = [
            self.review.add(
                line.id,
                ReviewSeed(
                    severity=MATERIAL,
                    supplier=service.supplier,
                    field="unit_rate",
                    issue=f"The pack's season bands overlap: one ends and the next begins on the "
                    f"same date, and {dates} falls on that boundary. The pack does not say "
                    "which band applies to that night of the stay.",
                    resolution="Ask the property which season band applies to the night on "
                    "the boundary date, and have the pack reissued with bands that do not "
                    "share an endpoint.",
                    exposure=high - low,
                ),
            )
        ]
        return True

    # -- checks that weaken a figure ---------------------------------------- #

    def _check_validity(self, rate, service, reasons, seeds) -> Optional[Confidence]:
        """The rate exists but its validity may not reach the travel date."""
        if rules.validity_covers(rate, rules.parse_date(service.date)) is not False:
            return None
        note = rules.reconfirm_required(self.notes)
        reasons.append(
            f"The stated validity, {rate.validity_start} to {rate.validity_end}, "
            f"does not cover the service date of {service.date}."
        )
        if note:
            reasons.append(f"Pack note {note.ref}: {note.text.strip()}")
        seeds.append(
            ReviewSeed(
                severity=BLOCKING,
                supplier=service.supplier,
                field="unit_rate",
                issue=f"The selected rate is valid from {rate.validity_start} to "
                f"{rate.validity_end}, outside the service date of {service.date}. "
                + rules.cite(note, "Confirm a valid rate with the supplier before quoting."),
                resolution="Ask the operator for the current tariff for the travel date and "
                "re-cost. Do not send the figure as it stands.",
            )
        )
        return Confidence.EXPIRED

    def _check_location(self, rate, service, reasons, seeds) -> Optional[Confidence]:
        """The rate is filed under a different place than the service happens in."""
        mismatch = rules.location_mismatch(rate.section, service.location)
        if not mismatch:
            return None
        reasons.append(f"Applied on the assumption that the same rate holds, although {mismatch}.")
        seeds.append(
            ReviewSeed(
                severity=MATERIAL,
                supplier=service.supplier,
                field="unit_rate",
                issue=f"The service is in {service.location}, and the pack has no section for "
                f"{service.location}. The rate used is the equivalent one filed under a "
                "different city, which the pack does not say applies there.",
                resolution=f"Get a rate for {service.location} from the supplier, or confirm "
                "the same charge applies.",
            )
        )
        return Confidence.ASSUMED

    def _check_routing(self, rate, service, reasons, seeds) -> Optional[Confidence]:
        """A transfer rate whose route does not match where the vehicle goes."""
        mismatch = rules.routing_mismatch(rate.item, service.pickup, service.dropoff)
        if not mismatch:
            return None
        reasons.append(f"Applied on the assumption that the rate still holds, although {mismatch}.")
        seeds.append(
            ReviewSeed(
                severity=MATERIAL,
                supplier=service.supplier,
                field="unit_rate",
                issue=f"The quotation books this as '{service.description}' but the movement "
                f"actually runs {service.pickup} to {service.dropoff}. The selected tariff "
                f"describes '{rate.item}', which does not establish a price for the booked route.",
                resolution="Ask the transfer operator to confirm the price for the booked "
                "pickup and destination.",
            )
        )
        return Confidence.ASSUMED

    def _check_condition(self, rate, service, reasons, seeds) -> Optional[Confidence]:
        """A supplement charged although the condition the pack states is not met.

        The condition can sit on the rate row or in a numbered note. A note counts
        when it names a distinctive word of the rate, which is how "Trailer
        supplement" finds the note about trailers for groups of six and above.
        """
        condition = rate.notes or ""
        text = condition.lower()
        if "pax" not in text:
            # The note has to name the charge, not merely share a word with it.
            # A condition must identify this supplement; sharing a generic
            # charging unit such as "group" does not establish that link.
            item = rate.item.lower().strip()
            for note in self.notes:
                low = note.text.lower()
                if item and item in low and "pax" in low:
                    condition = note.text
                    text = low
                    break

        threshold = re.search(r"(\d+)\s*pax and above", text)
        if not threshold or self.travellers >= int(threshold.group(1)):
            return None

        needed = int(threshold.group(1))
        reasons.append(
            f"The party has {self.travellers} travelers, below the stated threshold of "
            f"{needed} pax. Confirm whether this charge applies under the documented condition: {condition}"
        )
        seeds.append(
            ReviewSeed(
                severity=ADVISORY,
                supplier=service.supplier,
                field="quantity",
                issue=f"The quotation books this supplement for a party of {self.travellers}, "
                f"below the {needed} pax threshold. The source condition is: {condition}",
                resolution="Ask the operator whether the documented condition applies to "
                "this party and confirm or remove the charge.",
            )
        )
        return Confidence.ASSUMED

    def _check_levy_basis(self, line, service, rate, amount) -> Optional[ReviewSeed]:
        """A compulsory per-person charge booked for fewer people than are travelling."""
        if service.category != "supplement" or "levy" not in service.description.lower():
            return None
        if not service.count or service.count >= self.travellers:
            return None
        if "compulsory" not in (rate.notes or rate.quote or "").lower():
            return None

        nights = self._nights_near(service) or 1
        quoted = amount * service.count * nights
        full = amount * self.travellers * nights
        line.unit_rate = line.unit_rate.model_copy(
            update={
                "confidence": Confidence.AMBIGUOUS,
                "why": line.unit_rate.why
                + f" The quotation books it for {service.count} pax, while the pack calls it "
                f"compulsory per person and the party is {self.travellers}.",
                "options": [
                    Option(value=quoted, why=f"as booked, {service.count} pax x {nights} nights"),
                    Option(value=full, why=f"as the pack states, {self.travellers} pax x {nights} nights"),
                ],
            }
        )
        line.line_total = line.line_total.model_copy(
            update={
                "confidence": Confidence.AMBIGUOUS,
                "why": f"Between {quoted} and {full}, depending on how many travellers the "
                "levy is charged for.",
                "options": [
                    Option(value=quoted, why="as booked"),
                    Option(value=full, why="as the pack states"),
                ],
            }
        )
        return ReviewSeed(
            severity=MATERIAL,
            supplier=service.supplier or rate.supplier,
            field="quantity",
            issue=f"The pack calls this levy compulsory at {rate.amount_text} {rate.unit}, and "
            f"there are {self.travellers} travellers, but the quotation books it for "
            f"{service.count}. Either the quotation is short by "
            f"{self.travellers - service.count} pax or an exemption applies that these "
            "documents do not record.",
            resolution="Confirm with the property how many of the party the levy is charged "
            "for, and correct the booking or the pack.",
            exposure=full - quoted,
        )

    # -- shared mechanics --------------------------------------------------- #

    def _apply(
        self,
        line: CostedLine,
        service: QuotedService,
        amount: Decimal,
        unit: str,
        confidence: Confidence,
        why: str,
        quote: Optional[str],
    ) -> None:
        """Set the rate, quantity and line total from a chosen rate."""
        kind = rules.unit_kind(unit)
        nights = rules.nights_between(service.check_in, service.check_out)
        if nights is None and kind in (rules.PER_PERSON_PER_NIGHT, rules.PER_UNIT_PER_NIGHT):
            nights = self._nights_near(service)

        quantity = rules.quantity_for(kind, self.travellers, nights, service.count)
        line.unit = unit
        line.quantity = quantity.value
        line.unit_rate = Figure(
            value=amount,
            confidence=confidence,
            why=why,
            source=self._source(quote),
            quote=quote,
        )

        if quantity.value is None:
            line.line_total = Figure(
                confidence=Confidence.UNRESOLVED,
                why=f"The rate is known but the quantity is not: {quantity.why}.",
            )
            return

        total_confidence = confidence
        if kind == rules.PER_PERSON_PER_NIGHT and (service.count or 0) > 1:
            total_confidence = Confidence.weakest([confidence, Confidence.DERIVED])

        line.line_total = Figure(
            value=amount * quantity.value,
            confidence=total_confidence,
            why=f"{quantity.why}, at {amount} {unit}.",
        )

    def _unresolved(self, line: CostedLine, service: QuotedService, reason: str) -> None:
        """Record a service that cannot be priced at all.

        The nearest rejected rate is reported alongside. Telling a reviewer that
        the pack holds a Garden Studio at 123.00 but nothing called Garden Studio
        Plus is far more useful than telling them nothing matched.
        """
        note = rules.missing_rate_must_be_requoted(self.notes)
        why = f"{reason.capitalize()}. {rules.cite(note, 'The service has to be re-quoted.')}"
        near = self._near_misses(service)
        line.unit_rate = Figure(
            confidence=Confidence.UNRESOLVED,
            why=why,
            source=self._source(note.text if note else None),
            quote=note.text if note else None,
        )
        line.line_total = Figure(confidence=Confidence.UNRESOLVED, why=why)
        line.review = [
            self.review.add(
                line.id,
                ReviewSeed(
                    severity=BLOCKING,
                    supplier=service.supplier,
                    field="unit_rate",
                    issue=f"'{service.description}' has no matching rate in the pack. "
                    f"{near} The pack's conditions require a service with no rate to be "
                    "re-quoted before the quotation is issued. Pricing it from a "
                    "similarly named rate would be a guess, and the difference between "
                    "the candidates is real money.",
                    resolution="Ask the supplier which of these the booking is, or to "
                    "quote the item for the travel date.",
                ),
            )
        ]

    def _near_misses(self, service: QuotedService) -> str:
        """Describe what the pack does hold for this supplier, for the review.

        Args:
            service: The service that could not be priced.

        Returns:
            A sentence naming the nearby rates, or a note that there are none.
        """
        if service.supplier:
            same = [
                rate
                for rate in self.rates
                if rate.supplier
                and resolver.coverage(
                    resolver.normalise(rate.supplier), resolver.normalise(service.supplier)
                )
                > 0.8
            ]
            if same:
                listed = "; ".join(f"{rate.item} at {rate.amount_text} {rate.unit}" for rate in same)
                return f"What the pack does hold for this supplier is: {listed}."
        near = resolver.closest(service, self.rates)
        if near:
            return (
                f"The closest thing in the pack is '{near.rate.item}' at "
                f"{near.rate.amount_text} {near.rate.unit}, which is not the same item."
            )
        return "Nothing in the pack comes close to it."

    def _nights_near(self, service: QuotedService) -> Optional[int]:
        """Find the stay a supplement or transfer belongs to, and its length.

        Levies and included extras are charged per night but carry no dates of
        their own, so the stay they sit inside has to be located.
        """
        if not self.quotation:
            return None
        target = rules.parse_date(service.date)
        if target is None:
            return None
        for other in self.quotation.services:
            if other.category != "accommodation":
                continue
            start = rules.parse_date(other.check_in)
            end = rules.parse_date(other.check_out)
            if start is None or end is None or not (start <= target < end):
                continue
            same_place = (
                (service.supplier and other.supplier and service.supplier == other.supplier)
                or (service.location and other.location and service.location == other.location)
            )
            if same_place or service.location is None:
                return (end - start).days
        return None

    # -- totals ------------------------------------------------------------- #

    def _totals(self, lines: list[CostedLine]) -> Totals:
        """Add up what can be added up, and say plainly what is missing.

        There is no single headline number, because the documents do not support
        one. Firm lines are summed; ambiguous lines widen a range; unpriced lines
        are counted and left out of both.
        """
        resolved = Decimal(0)
        low = Decimal(0)
        high = Decimal(0)
        unpriced = 0
        ambiguous = 0

        for line in lines:
            figure = line.line_total
            if figure is None or figure.confidence is Confidence.UNRESOLVED:
                unpriced += 1
                continue
            if figure.confidence is Confidence.AMBIGUOUS and figure.options:
                values = [option.value for option in figure.options if option.value is not None]
                if values:
                    ambiguous += 1
                    low += min(values)
                    high += max(values)
                    continue
            if figure.value is not None:
                low += figure.value
                high += figure.value
                if not line.review and figure.confidence in {
                    Confidence.CONTRACTED,
                    Confidence.DERIVED,
                }:
                    resolved += figure.value

        priced = len(lines) - unpriced
        depends = "depends" if ambiguous == 1 else "depend"
        statement = (
            f"Not a sendable total. {priced} of {len(lines)} lines priced, "
            f"{unpriced} could not be priced at all, and {ambiguous} {depends} on a question "
            f"nobody has answered yet. The range covers only priced lines and brackets only "
            f"explicit ambiguities. It excludes unpriced lines and does not predict how "
            f"reviewed point estimates may change, so it is not a bound on the eventual total."
        )
        return Totals(
            resolved=resolved,
            low=low,
            high=high,
            unpriced_lines=unpriced,
            statement=statement,
        )


def cost(bundle: ExtractionBundle, documents: Optional[list[SourceDocument]] = None):
    """Price an extracted bundle.

    Args:
        bundle: Records extracted from the input folder.
        documents: Source documents, for page and line level provenance.

    Returns:
        The costed quotation.
    """
    return CostingEngine(bundle, documents).run()
