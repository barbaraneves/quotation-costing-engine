"""The matcher's refusals matter more than its matches."""

from __future__ import annotations

from src.costing import resolver
from tests.conftest import rate, service


def test_a_room_type_not_in_the_pack_does_not_match_a_similar_one(villas):
    """The failure this project exists to prevent.

    "Lagoon Villa Plus" shares every word with "Lagoon Villa" and any similarity
    score will pair them. We are not claiming they are different rooms; we are
    refusing to claim they are the same one.
    """
    booked = service(description="1 x Lagoon Villa Plus", supplier="Pebble Cove Lodge")
    assert resolver.candidates(booked, villas) == []


def test_the_same_room_type_does_match(villas):
    booked = service(description="1 x Lagoon Villa on a Fully Inclusive basis",
                     supplier="Pebble Cove Lodge")
    matches = resolver.candidates(booked, villas)
    assert [match.rate.amount_text for match in matches] == ["430.00"]


def test_meal_basis_and_count_do_not_stop_a_match():
    rates = [rate(supplier="Fernbank Reserve", item="Canopy Suite", amount_text="570.00",
                  unit="per person sharing per night")]
    booked = service(supplier="Fernbank Reserve",
                     description="2 x Canopy Suite on a Full Board basis")
    assert len(resolver.candidates(booked, rates)) == 1


def test_a_per_pax_charge_does_not_take_a_per_group_rate():
    """Entrance Fee and Vehicle Entrance Fee differ only in scope."""
    rates = [
        rate(item="Reserve gate charges: Vehicle Entrance Fee", amount_text="40.00",
             unit="per group per entry"),
        rate(item="Reserve gate charges: Entrance Fee", amount_text="25.00",
             unit="per pax per entry"),
    ]
    booked = service(description="Entrance Fee per pax", category="supplement")
    matches = resolver.candidates(booked, rates)
    assert matches and matches[0].rate.amount_text == "25.00"


def test_a_supplement_never_takes_a_room_rate():
    """A levy booked at a lodge must not be priced from that lodge's room rates."""
    rates = [
        rate(supplier="Copperleaf Lodge", item="River Lodge Standard", amount_text="460.00",
             unit="per room per night"),
        rate(item="Copperleaf Reserve Conservation Levy", amount_text="28.00",
             section="COPPERLEAF LODGE / LOCAL CHARGES", unit="per person per night"),
    ]
    booked = service(description="Consv Levy compulsory pax", category="supplement",
                     supplier="Copperleaf Lodge")
    for match in resolver.candidates(booked, rates):
        assert match.rate.item != "River Lodge Standard"


def test_the_section_separates_two_lodges_charging_the_same_kind_of_levy():
    rates = [
        rate(item="Copperleaf Reserve Conservation Levy", amount_text="28.00",
             section="COPPERLEAF LODGE / LOCAL CHARGES", unit="per person per night"),
        rate(item="Fernbank Conservation Levy", amount_text="35.00",
             section="FERNBANK / LOCAL CHARGES",
             unit="per person per night"),
    ]
    booked = service(description="Conservation Levy compulsory pax", category="supplement",
                     supplier="Fernbank Reserve Private Game Reserve")
    matches = resolver.candidates(booked, rates)
    assert matches and matches[0].rate.amount_text == "35.00"


def test_the_drop_off_airport_outweighs_the_line_description():
    """The booked description names the wrong direction; the routing does not."""
    rates = [
        rate(item="HDS to Fernbank lodges", amount_text="165.00", unit="per person one way"),
        rate(item="Fernbank lodges to MQP (Kruger Mpumalanga)", amount_text="190.00",
             unit="per person one way"),
    ]
    booked = service(description="KMIA to Fernbank Lodges", category="transfer",
                     pickup="Fernbank Reserve Private Game Reserve", dropoff="MQP",
                     unit_as_written="Per Person One Way")
    matches = resolver.candidates(booked, rates)
    assert matches[0].rate.amount_text == "190.00"
    assert not resolver.is_tied(matches)


def test_two_equally_good_rates_with_different_amounts_are_a_tie():
    matches = resolver.candidates(
        service(description="Conservation Levy", category="supplement"),
        [
            rate(item="Conservation Levy", amount_text="28.00", unit="per person per night"),
            rate(item="Conservation Levy", amount_text="35.00", unit="per person per night"),
        ],
    )
    assert resolver.is_tied(matches)


def test_room_type_strips_the_count_and_the_basis():
    assert resolver.room_type("2 x Canopy Suite on a Fully Inclusive basis") == "Canopy Suite"
    assert resolver.room_type("Woodland Chalet") == "Woodland Chalet"
