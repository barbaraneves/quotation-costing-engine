"""Invented unit-test records, independent of the public demonstration documents.

These small fixtures isolate matching and arithmetic. The full demonstration is
checked separately against its source files by the snapshot tests.
"""

from __future__ import annotations

import pytest

from src.models import SourceDocument
from src.extraction.schemas import (
    CorrespondenceExtract,
    ExtractionBundle,
    OperationalQuotationExtract,
    QuotedService,
    RateOverride,
    RatePackExtract,
    RateRow,
    RuleNote,
)


def service(**kwargs) -> QuotedService:
    """Build a booked service, filling in what the test does not care about."""
    kwargs.setdefault("date", "2030-10-03")
    kwargs.setdefault("category", "accommodation")
    kwargs.setdefault("quote", kwargs.get("description", ""))
    return QuotedService(**kwargs)


def rate(**kwargs) -> RateRow:
    """Build a rate row, filling in what the test does not care about."""
    kwargs.setdefault("unit", "per room per night")
    kwargs.setdefault("quote", f"{kwargs.get('item', '')} {kwargs.get('amount_text', '')}")
    return RateRow(**kwargs)


@pytest.fixture
def villas() -> list[RateRow]:
    """The Mozambique villa rates, where one booked room type is not listed."""
    return [
        rate(supplier="Pebble Cove Lodge", item="Lagoon Villa", amount_text="430.00",
             unit="per villa per night"),
        rate(supplier="Pebble Cove Lodge", item="Panoramic Villa", amount_text="670.00",
             unit="per villa per night"),
        rate(supplier="Pebble Cove Lodge", item="Three Bedroom Villa", amount_text="1,280.00",
             unit="per villa per night"),
    ]


@pytest.fixture
def season_rates() -> list[RateRow]:
    """Two season bands that share an endpoint, which is the ambiguity under test."""
    return [
        rate(supplier="Copperleaf Lodge", item="Woodland Chalet", amount_text="390.00",
             unit="per chalet per night", season="Early band",
             validity_start="2030-06-01", validity_end="2030-10-03"),
        rate(supplier="Copperleaf Lodge", item="Woodland Chalet", amount_text="570.00",
             unit="per chalet per night", season="Late band",
             validity_start="2030-10-03", validity_end="2030-12-31"),
    ]


@pytest.fixture
def notes() -> list[RuleNote]:
    """The pack conditions the engine cites."""
    return [
        RuleNote(ref="priority", text="Written correspondence takes precedence when supplier "
                 "rates supersede an entry in this rate pack."),
        RuleNote(ref="missing", text="Ask for a fresh supplier quote whenever a booked service "
                 "has no corresponding tariff."),
        RuleNote(ref="air", text="Airfares are excluded; request each flight price at booking."),
        RuleNote(ref="occupancy", text="Triple occupancy uses the same per-person charge. "
                 "No supplement is charged."),
    ]


@pytest.fixture
def bundle(season_rates, villas, notes) -> ExtractionBundle:
    """A small trip exercising supersession, season overlap, air and a missing room type."""
    return ExtractionBundle(
        operational_quotation=OperationalQuotationExtract(
            reference="TEST-001",
            travel_start="2030-10-03",
            travel_end="2030-10-08",
            travellers=5,
            services=[
                service(supplier="Copperleaf Lodge", description="Woodland Chalet",
                        check_in="2030-10-03", check_out="2030-10-05", count=1),
                service(supplier="Pebble Cove Lodge", description="1 x Lagoon Villa Plus",
                        date="2030-10-05", check_in="2030-10-05", check_out="2030-10-08", count=1),
                service(supplier="Fernbank Reserve", description="2 x Canopy Suite",
                        date="2030-10-05", check_in="2030-10-05", check_out="2030-10-08", count=2),
                service(supplier="Cloudline Air", description="Flight: Cape Town to Johannesburg",
                        date="2030-10-03", category="flight"),
                service(supplier="Orchard Court Hotel", description="1 x Courtyard Suite",
                        date="2030-10-03", check_in="2030-10-03", check_out="2030-10-05", count=1),
            ],
        ),
        rate_pack=RatePackExtract(
            currency="USD",
            compiled_date="2029-11-10",
            rates=season_rates + villas + [
                rate(supplier="Fernbank Reserve", item="Canopy Suite", amount_text="570.00",
                     unit="per person sharing per night"),
                rate(supplier="Orchard Court Hotel", item="Courtyard Suite",
                     amount_text="240.00", unit="per room per night"),
            ],
            notes=notes,
        ),
        correspondence=[
            CorrespondenceExtract(
                supplier="Orchard Court Hotel",
                sent_date="2029-11-08",
                claims_supersedes=True,
                effective_scope="all 2030 arrivals",
                overrides=[
                    RateOverride(supplier="Orchard Court Hotel", item="Courtyard Suite",
                                 amount_text="265.00", unit="per room per night",
                                 quote="Courtyard Suite (B&B) USD 265.00 per room per night"),
                ],
            )
        ],
    )


@pytest.fixture
def documents(bundle) -> list[SourceDocument]:
    """A stand-in source document carrying every quote the fixture bundle claims.

    Provenance is computed by finding a quote in the sources rather than trusting
    what the model said it read, so the costing needs the documents to produce a
    locator at all.
    """
    quotes = []
    if bundle.rate_pack:
        quotes += [row.quote for row in bundle.rate_pack.rates]
        quotes += [note.text for note in bundle.rate_pack.notes]
    if bundle.operational_quotation:
        quotes += [item.quote for item in bundle.operational_quotation.services]
    for mail in bundle.correspondence:
        quotes += [override.quote for override in mail.overrides]
    return [SourceDocument(filename="fixture.pdf", text="\n".join(quotes), pages=quotes)]
