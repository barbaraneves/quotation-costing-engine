"""The rules the pack states, and the arithmetic they drive."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

from src.costing import rules
from tests.conftest import rate


def test_a_per_person_sharing_rate_multiplies_by_travellers_not_rooms():
    """Room counts must not replace traveller counts for per-person rates."""
    quantity = rules.quantity_for(rules.PER_PERSON_PER_NIGHT, travellers=5, nights=3, count=2)
    assert quantity.value == Decimal(15)


def test_a_per_unit_rate_multiplies_by_rooms_not_travellers():
    quantity = rules.quantity_for(rules.PER_UNIT_PER_NIGHT, travellers=5, nights=4, count=1)
    assert quantity.value == Decimal(4)


def test_a_per_group_rate_is_charged_once():
    assert rules.quantity_for(rules.PER_GROUP, travellers=5, nights=None, count=1).value == 1


def test_an_uninterpretable_unit_produces_no_quantity():
    quantity = rules.quantity_for(rules.UNKNOWN_UNIT, travellers=5, nights=2, count=1)
    assert quantity.value is None and not quantity.certain


def test_unit_kind_reads_the_unit_rather_than_guessing_from_the_service():
    assert rules.unit_kind("per person sharing per night") == rules.PER_PERSON_PER_NIGHT
    assert rules.unit_kind("per chalet per night") == rules.PER_UNIT_PER_NIGHT
    assert rules.unit_kind("per vehicle one way") == rules.PER_VEHICLE
    assert rules.unit_kind("per person per movement") == rules.PER_PERSON


def test_an_expired_validity_is_reported_as_not_covering():
    expired = rate(item="Helicopter transfer", amount_text="395.00",
                   validity_start="2028-01-01", validity_end="2029-12-31")
    assert rules.validity_covers(expired, date(2030, 7, 14)) is False


def test_a_rate_with_no_stated_validity_is_neither_covered_nor_expired():
    assert rules.validity_covers(rate(item="x", amount_text="1.00"), date(2030, 7, 14)) is None


def test_overlapping_season_bands_both_match_the_shared_date(season_rates):
    """The two bands include the same boundary date."""
    boundary = date(2030, 10, 3)
    assert [row.amount_text for row in season_rates if rules.season_matches(row, boundary)] == [
        "390.00",
        "570.00",
    ]


def test_the_night_after_the_boundary_has_only_one_rate(season_rates):
    later = date(2030, 10, 4)
    assert [row.amount_text for row in season_rates if rules.season_matches(row, later)] == [
        "570.00"
    ]


def test_nights_are_counted_between_check_in_and_check_out():
    assert rules.nights_between("2030-09-29", "2030-10-03") == 4
    assert rules.nights_between("2030-10-03", "2030-10-03") is None


def test_a_note_naming_a_price_becomes_a_matchable_rate(notes):
    from src.extraction.schemas import RuleNote

    priced = rules.notes_as_rates(
        notes + [RuleNote(ref="gear", text="A luggage cart costs 72.00 per group when at least "
                          "8 pax travel together.", amount_text="72.00", unit="per group")]
    )
    assert [row.amount_text for row in priced] == ["72.00"]
