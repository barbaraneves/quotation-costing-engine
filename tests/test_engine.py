"""End-to-end costing, on records built in the fixtures rather than read from PDFs."""

from __future__ import annotations

from decimal import Decimal

import pytest

from src.costing.engine import cost
from src.models import Confidence


@pytest.fixture
def priced(bundle, documents):
    """Cost the fixture trip once and index the lines."""
    quotation = cost(bundle, documents)
    return {line.service: line for line in quotation.lines}, quotation


def test_supplier_correspondence_beats_the_rate_pack(priced):
    """The pack says 240.00, a supplier email says 265.00, and the pack says the email wins."""
    lines, _ = priced
    line = lines["Orchard Court Hotel - 1 x Courtyard Suite"]
    assert line.unit_rate.value == Decimal("265.00")
    assert line.unit_rate.confidence is Confidence.SUPERSEDED
    assert line.line_total.value == Decimal("530.00")


def test_the_supersession_review_states_which_document_is_stale(bundle, documents):
    """Both orderings of pack and email occur, and they are not the same finding.

    The fixture email predates the pack, so the pack was compiled after a change
    it already had. Move the email to after the pack and the problem becomes an
    ordinary stale pack. Reporting either as the other misdirects the person who
    has to chase it.
    """
    before = next(
        item for item in cost(bundle, documents).needs_review if "compiled on" in item.issue
    )
    assert "before that" in before.issue
    assert "compiled afterwards" in before.issue

    bundle.correspondence[0].sent_date = "2029-11-20"
    after = next(
        item for item in cost(bundle, documents).needs_review if "compiled on" in item.issue
    )
    assert "after it" in after.issue
    assert "has not been reissued" in after.issue
    assert "before that" not in after.issue


def test_a_room_type_missing_from_the_pack_is_never_priced(priced):
    lines, _ = priced
    line = lines["Pebble Cove Lodge - 1 x Lagoon Villa Plus"]
    assert line.unit_rate.confidence is Confidence.UNRESOLVED
    assert line.unit_rate.value is None
    assert line.line_total.value is None


@pytest.mark.parametrize("sent,compiled,expected", [
    ("2029-01-02", "2029-01-02", "same date"),
    (None, "2029-01-02", "missing or unreadable"),
    ("not a date", "2029-01-02", "missing or unreadable"),
    ("2029-01-02", None, "missing or unreadable"),
])
def test_override_review_does_not_invent_date_order(bundle, documents, sent, compiled, expected):
    bundle.correspondence[0].sent_date = sent
    bundle.rate_pack.compiled_date = compiled
    issues = [item.issue for item in cost(bundle, documents).needs_review]
    issue = next(item for item in issues if "pack and supplier email" in item)
    assert expected in issue
    assert "before that" not in issue and "after it" not in issue


def test_the_missing_room_type_review_names_what_the_pack_does_hold(priced):
    """A reviewer has to be able to act on the item without opening the PDF."""
    _, quotation = priced
    item = next(r for r in quotation.needs_review if "Lagoon Villa Plus" in r.issue)
    assert item.severity == "blocking"
    for expected in ("Lagoon Villa at 430.00", "Panoramic Villa at 670.00"):
        assert expected in item.issue


def test_overlapping_season_bands_produce_a_range_not_a_number(priced):
    lines, _ = priced
    line = lines["Copperleaf Lodge - Woodland Chalet"]
    assert line.unit_rate.confidence is Confidence.AMBIGUOUS
    assert line.unit_rate.value is None
    assert {option.value for option in line.unit_rate.options} == {
        Decimal("390.00"),
        Decimal("570.00"),
    }
    assert {option.value for option in line.line_total.options} == {
        Decimal("960.00"),
        Decimal("1140.00"),
    }


def test_the_season_ambiguity_is_costed_as_money_at_stake(priced):
    _, quotation = priced
    item = next(r for r in quotation.needs_review if "season bands overlap" in r.issue)
    assert item.exposure == Decimal("180.00")


def test_a_per_person_sharing_suite_charges_travellers_not_rooms(priced):
    """Two suites, five travellers, three nights. 15 person-nights, not 6 room-nights."""
    lines, _ = priced
    line = lines["Fernbank Reserve - 2 x Canopy Suite"]
    assert line.quantity == Decimal(15)
    assert line.line_total.value == Decimal("8550.00")


def test_air_is_never_priced_from_the_pack(priced):
    lines, quotation = priced
    line = lines["Cloudline Air - Flight: Cape Town to Johannesburg"]
    assert line.unit_rate.confidence is Confidence.UNRESOLVED
    assert any(item.severity == "blocking" for item in quotation.needs_review if line.id in item.lines)


def test_every_priced_figure_carries_provenance(priced):
    _, quotation = priced
    for line in quotation.lines:
        if line.unit_rate and line.unit_rate.value:
            assert line.unit_rate.source, f"{line.id} has a rate with no source"


def test_totals_refuse_to_present_one_headline_number(priced):
    _, quotation = priced
    totals = quotation.totals
    assert totals.unpriced_lines == 2
    assert totals.low < totals.high
    assert "Not a sendable total" in totals.statement
    assert totals.resolved == Decimal("8550.00")
    assert "not a bound on the eventual total" in totals.statement
    assert "1 depends on a question" in totals.statement


def test_nothing_is_dropped_and_nothing_is_invented(bundle, documents):
    quotation = cost(bundle, documents)
    assert len(quotation.lines) == len(bundle.operational_quotation.services)


def test_whole_quantities_are_integers_at_the_json_boundary(priced):
    """Counts stay easy to read instead of becoming 15.0 in the output file."""
    _, quotation = priced
    quantities = [
        line["quantity"]
        for line in quotation.to_json_dict()["lines"]
        if "quantity" in line
    ]
    assert quantities
    assert all(isinstance(quantity, int) for quantity in quantities)
