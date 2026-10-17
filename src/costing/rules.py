"""The rules the rate pack states, applied in code.

No model runs in this module or in anything downstream of it. Every decision
here is one a document already made explicitly, and reading a stated rule and
applying it is not a job that needs a language model. It is a job that needs to
be right every time.

Each rule reaches for the note that justifies it in the *extracted* pack notes
rather than carrying its own hard-coded wording, so the citation attached to a
figure is the supplier's own text and not our paraphrase of it.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Iterable, Optional

from ..extraction.schemas import RateRow, RuleNote

# --------------------------------------------------------------------------- #
# Unit semantics
# --------------------------------------------------------------------------- #

PER_PERSON_PER_NIGHT = "per_person_per_night"
PER_UNIT_PER_NIGHT = "per_unit_per_night"
PER_PERSON_PER_NIGHT_LEVY = "per_person_per_night_levy"
PER_PERSON = "per_person"
PER_VEHICLE = "per_vehicle"
PER_GROUP = "per_group"
UNKNOWN_UNIT = "unknown"


def unit_kind(unit: Optional[str]) -> str:
    """Work out how a rate's unit multiplies.

    This is the quietest place a costing engine goes wrong. A suite quoted "per
    person sharing per night" charges five travellers, not two rooms, and getting
    it backwards produces a four-figure error with no symptom at all. So the unit
    is classified explicitly rather than assumed from the kind of service.

    Args:
        unit: The unit string as printed in the rate source.

    Returns:
        One of the module's unit-kind constants.
    """
    if not unit:
        return UNKNOWN_UNIT
    text = unit.lower()

    if "per person" in text and "per night" in text:
        return PER_PERSON_PER_NIGHT
    if "per night" in text:
        return PER_UNIT_PER_NIGHT
    if "per vehicle" in text:
        return PER_VEHICLE
    if "per group" in text:
        return PER_GROUP
    if "per person" in text or "per pax" in text:
        return PER_PERSON
    return UNKNOWN_UNIT


@dataclass(frozen=True)
class Quantity:
    """How many units are charged, and the reasoning that produced it."""

    value: Optional[Decimal]
    why: str
    certain: bool = True


def quantity_for(
    kind: str,
    travellers: int,
    nights: Optional[int],
    count: Optional[int],
) -> Quantity:
    """Decide how many units of a rate are charged.

    Args:
        kind: A unit kind from :func:`unit_kind`.
        travellers: Number of travellers on the booking.
        nights: Nights of stay, where the service is a stay.
        count: How many of the item the quotation booked, e.g. 2 suites.

    Returns:
        The quantity and a plain-English explanation of how it was reached.
    """
    units = count or 1

    if kind == PER_PERSON_PER_NIGHT:
        if nights is None:
            return Quantity(None, "rate is per person per night but no stay length is known", False)
        return Quantity(
            Decimal(travellers * nights),
            f"{travellers} travellers x {nights} nights, the rate being per person",
        )

    if kind == PER_UNIT_PER_NIGHT:
        if nights is None:
            return Quantity(None, "rate is per unit per night but no stay length is known", False)
        return Quantity(
            Decimal(units * nights),
            f"{units} unit(s) x {nights} nights, the rate covering the whole unit",
        )

    if kind == PER_PERSON:
        return Quantity(Decimal(travellers * units), f"{travellers} travellers")

    if kind in (PER_VEHICLE, PER_GROUP):
        return Quantity(Decimal(units), f"{units} charge(s), the rate being for the whole group")

    return Quantity(None, "the unit could not be interpreted", False)


# --------------------------------------------------------------------------- #
# Named rules
# --------------------------------------------------------------------------- #


def find_note(notes: Iterable[RuleNote], *keywords: str) -> Optional[RuleNote]:
    """Find the extracted pack note that governs a situation.

    Args:
        notes: Notes extracted from the rate pack.
        *keywords: Lowercase fragments that must all appear in the note's text.

    Returns:
        The first matching note, or None.
    """
    for note in notes:
        text = note.text.lower()
        if all(keyword in text for keyword in keywords):
            return note
    return None


def cite(note: Optional[RuleNote], fallback: str) -> str:
    """Render a note as a citation, falling back to our own wording.

    Args:
        note: The governing note, if one was found in the pack.
        fallback: Wording to use when the pack did not state the rule.

    Returns:
        A citation string for a figure's ``why``.
    """
    if note is None:
        return fallback
    return f"Rate pack note {note.ref}: {note.text.strip()}"


def correspondence_wins(notes: Iterable[RuleNote]) -> Optional[RuleNote]:
    """R_CORRESPONDENCE_PRECEDENCE. Written supplier mail overrides the pack."""
    return find_note(notes, "correspondence", "precedence") or find_note(
        notes, "superseded", "correspondence"
    )


def missing_rate_must_be_requoted(notes: Iterable[RuleNote]) -> Optional[RuleNote]:
    """R_NO_RATE_REQUOTE. A service with no rate in the pack cannot be priced."""
    return find_note(notes, "no corresponding rate") or find_note(notes, "re-quoted")


def air_not_carried(notes: Iterable[RuleNote]) -> Optional[RuleNote]:
    """R_AIR_NOT_CARRIED. Airfares are quoted live and are not in the pack."""
    return find_note(notes, "airfares") or find_note(notes, "air is quoted live")


# --------------------------------------------------------------------------- #
# Validity and seasons
# --------------------------------------------------------------------------- #


def parse_date(value: Optional[str]) -> Optional[date]:
    """Parse an ISO date, tolerating a missing or malformed value."""
    if not value:
        return None
    match = re.match(r"(\d{4})-(\d{2})-(\d{2})", value.strip())
    if not match:
        return None
    year, month, day = (int(part) for part in match.groups())
    try:
        return date(year, month, day)
    except ValueError:
        return None


def validity_covers(rate: RateRow, service_date: Optional[date]) -> Optional[bool]:
    """R_VALIDITY_WINDOW. Is this rate still good for the date of travel?

    Args:
        rate: The rate row being considered.
        service_date: The date the service is delivered.

    Returns:
        True if the validity period covers the date, False if it does not, and
        None if the rate states no validity period at all.
    """
    start = parse_date(rate.validity_start)
    end = parse_date(rate.validity_end)
    if service_date is None or (start is None and end is None):
        return None
    if start and service_date < start:
        return False
    if end and service_date > end:
        return False
    return True


def season_matches(rate: RateRow, night: date) -> bool:
    """Whether a seasonal rate row covers a given night.

    Season bands are treated as inclusive at both ends, because that is how the
    pack prints them. Where two bands share a boundary date, both will match, and
    that is a genuine ambiguity rather than something to quietly resolve.
    """
    start = parse_date(rate.validity_start)
    end = parse_date(rate.validity_end)
    if start is None or end is None:
        return True
    return start <= night <= end


def nights_between(check_in: Optional[str], check_out: Optional[str]) -> Optional[int]:
    """Count nights of a stay.

    Args:
        check_in: Arrival date, ISO.
        check_out: Departure date, ISO.

    Returns:
        The number of nights, or None if either date is missing or unusable.
    """
    start, end = parse_date(check_in), parse_date(check_out)
    if start is None or end is None or end <= start:
        return None
    return (end - start).days


def nights_of_stay(check_in: Optional[str], check_out: Optional[str]) -> list[date]:
    """List the individual nights of a stay, for night-by-night season pricing."""
    start, end = parse_date(check_in), parse_date(check_out)
    if start is None or end is None or end <= start:
        return []
    return [date.fromordinal(start.toordinal() + offset) for offset in range((end - start).days)]


def triple_occupancy(notes: Iterable[RuleNote]) -> Optional[RuleNote]:
    """R_TRIPLE_OCCUPANCY. A third guest in a shared room, and what it costs."""
    return find_note(notes, "triple occupancy")


def complimentary_transfer(notes: Iterable[RuleNote]) -> Optional[RuleNote]:
    """R_COMPLIMENTARY. A transfer included free when a condition is met."""
    return find_note(notes, "complimentary")


def reconfirm_required(notes: Iterable[RuleNote]) -> Optional[RuleNote]:
    """R_RECONFIRM. A tariff the pack says must be re-checked before quoting."""
    return find_note(notes, "reconfirm")


def trailer_supplement(notes: Iterable[RuleNote]) -> Optional[RuleNote]:
    """R_TRAILER_SUPPLEMENT. Charged for large groups or excess luggage."""
    return find_note(notes, "trailer supplement")


def per_group_extra(notes: Iterable[RuleNote]) -> Optional[RuleNote]:
    """R_PER_GROUP_EXTRA. A fixed per-group charge attached to a named tour."""
    return find_note(notes, "per group extra")


def notes_as_rates(notes: Iterable[RuleNote]) -> list[RateRow]:
    """Turn notes that name a price into rate rows, so they can be matched.

    Supplements such as the trailer and the per-group extra are stated in prose
    rather than in a table, but they are rates and the quotation books them.

    Args:
        notes: Notes extracted from the rate pack.

    Returns:
        One rate row per note that names an amount.
    """
    rows = []
    for note in notes:
        if not note.amount_text:
            continue
        rows.append(
            RateRow(
                section=f"note {note.ref}",
                # The whole note is the name. A note is prose, and its opening
                # phrase is often the service it governs rather than the charge
                # itself, so matching against the full text is more reliable.
                item=note.text,
                amount_text=note.amount_text,
                unit=note.unit or "per group",
                notes=note.text,
                quote=note.text,
            )
        )
    return rows


# A fixed list, not a gazetteer. Location checks only fire when both the rate's
# section and the service's place heading name one of these, so a trip anywhere
# else gets no location check at all (the bundled sample included). Widening it
# means adding names here; nothing is inferred from the documents.
CITY_WORDS = ("cape town", "johannesburg", "hoedspruit", "nelspruit", "benguerra", "vilanculos")


def location_mismatch(section: Optional[str], location: Optional[str]) -> Optional[str]:
    """R_LOCATION. Whether a rate's section is for a different place than the service.

    Args:
        section: The rate's section heading, e.g. "2. CAPE TOWN - TOURING".
        location: The service's place heading, e.g. "Johannesburg".

    Returns:
        A description of the mismatch, or None when there is none to see.
    """
    if not section or not location:
        return None
    section_low, location_low = section.lower(), location.lower()
    section_city = next((c for c in CITY_WORDS if c in section_low), None)
    service_city = next((c for c in CITY_WORDS if c in location_low), None)
    if section_city and service_city and section_city != service_city:
        return f"the rate sits under '{section.strip()}' but the service is in {location}"
    return None


def routing_mismatch(item: str, pickup: Optional[str], dropoff: Optional[str]) -> Optional[str]:
    """R_ROUTING. Whether a transfer rate's route matches where the vehicle actually goes.

    Args:
        item: The rate's routing, e.g. "WDH airport to Etosha lodges".
        pickup: Where the quotation collects from.
        dropoff: Where it drops off.

    Returns:
        A description of the mismatch, or None.
    """
    if " to " not in item.lower() or not pickup:
        return None
    origin = item.lower().split(" to ")[0]
    tokens = {word for word in re.split(r"[^a-z0-9]+", origin) if len(word) > 2}
    pickup_words = set(re.split(r"[^a-z0-9]+", pickup.lower()))
    if tokens and not (tokens & pickup_words):
        return f"the rate is for '{item.strip()}' but the pick-up is {pickup}"
    return None
