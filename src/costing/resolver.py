"""Matching a booked service to the rate that prices it.

This is where a costing engine is most tempted to be helpful and where being
helpful is most expensive. "River Family Room" looks a great deal like "River
Room", and a matcher tuned to always find something will pair them, produce a
tidy number, and hand a rate to a client that nobody ever agreed to.

So similarity alone is not allowed to decide anything. A room type has to match
exactly, a rate charged per person cannot price a service booked per group, and
a transfer is checked against where the vehicle actually goes rather than only
against what the line is called. Below the threshold there is no match at all:
the line comes back unresolved and goes to a human.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from difflib import SequenceMatcher
from typing import Optional, Sequence

from .. import config
from ..extraction.schemas import QuotedService, RateOverride, RateRow

STOPWORDS = {"the", "a", "an", "on", "per", "of", "and", "basis", "x", "with", "to", "from", "in"}

AIRPORT_CODE = re.compile(r"\b[A-Z]{3}\b")

PAX = "pax"
GROUP = "group"
VEHICLE = "vehicle"
UNIT = "unit"


def normalise(text: Optional[str]) -> str:
    """Reduce a description to comparable words.

    Args:
        text: Any service or rate description.

    Returns:
        Lowercased words with punctuation folded and filler dropped.
    """
    if not text:
        return ""
    lowered = text.lower().replace("–", "-").replace("—", "-")
    words = re.sub(r"[^a-z0-9]+", " ", lowered).split()
    return " ".join(word for word in words if word not in STOPWORDS)


def room_type(description: str) -> str:
    """Pull the room type out of a booked accommodation line.

    Strips the leading count and the trailing meal basis, so that
    "2 x Tented Suite on a Fully Inclusive basis" reduces to "Tented Suite".

    Args:
        description: The accommodation line as booked.

    Returns:
        The room type on its own.
    """
    text = re.sub(r"^\s*\d+\s*x\s*", "", description.strip(), flags=re.I)
    text = re.split(r"\s+on\s+an?\s+", text, flags=re.I)[0]
    return text.strip()


def scope_of(*texts: Optional[str]) -> Optional[str]:
    """Work out whether a charge is per person, per group, per vehicle or per unit.

    Reads the unit and the description together, because a quotation often states
    the scope in the line itself ("Entrance Fee per pax") and leaves the unit
    column empty.

    Args:
        *texts: Any strings that might name the scope, strongest first.

    Returns:
        One of the scope constants, or None if nothing says.
    """
    joined = " ".join(text.lower() for text in texts if text)
    if not joined:
        return None
    if "per vehicle" in joined:
        return VEHICLE
    if "per group" in joined:
        return GROUP
    if "per person" in joined or "per pax" in joined:
        return PAX
    if any(word in joined for word in ("per room", "per chalet", "per suite", "per villa", "per unit")):
        return UNIT
    return None


def scopes_compatible(service: QuotedService, rate: RateRow) -> bool:
    """Reject a rate whose scope contradicts how the service was booked.

    A per-person rate cannot price a line booked per group, however well the
    names match. Vehicle and group are treated as the same thing, since a
    per-vehicle charge is a charge on the whole party.

    Args:
        service: The booked service.
        rate: The candidate rate.

    Returns:
        False only when the two are positively in conflict.
    """
    booked = scope_of(service.unit_as_written, service.description)
    candidate = scope_of(rate.unit, rate.item)
    if booked is None or candidate is None:
        return True
    if {booked, candidate} <= {VEHICLE, GROUP}:
        return True
    return booked == candidate


def categories_compatible(service: QuotedService, rate: RateRow) -> bool:
    """Reject a rate from the wrong family of charge.

    A supplement is never charged per room. Without this, a conservation levy
    booked at a lodge outscores its own rate against that lodge's room rates,
    purely because the property name is in both.

    Args:
        service: The booked service.
        rate: The candidate rate.

    Returns:
        False when the rate belongs to a different kind of charge.
    """
    if service.category == "supplement":
        return scope_of(rate.unit, rate.item) != UNIT
    return True


def coverage(rate_text: str, service_text: str) -> float:
    """How alike a rate name and a service description are.

    Both sides carry words the other does not: a quotation line adds counts and
    meal basis, a pack row adds its section wording. So overlap is measured
    against the shorter of the two rather than either one in particular.

    This metric cannot tell "River Room" from "River Family Room", and is not
    asked to. Room types are settled by exact match in :func:`candidates`, and
    the remaining confusions are settled by scope and by routing.

    Args:
        rate_text: The normalised rate name.
        service_text: The normalised service description.

    Returns:
        A score between 0 and 1.
    """
    rate_words = set(rate_text.split())
    service_words = set(service_text.split())
    if not rate_words or not service_words:
        return 0.0
    overlap = len(rate_words & service_words) / min(len(rate_words), len(service_words))
    return max(overlap * 0.95, SequenceMatcher(None, rate_text, service_text).ratio())


def _supplier_bonus(service: QuotedService, rate: RateRow) -> float:
    """Reward a rate filed under the supplier the service was booked with.

    Two properties on the same trip can charge a conservation levy, and the rows
    are named almost identically. What separates them is whose section of the
    pack they sit in, so the section counts as evidence alongside the supplier
    column, which a rate row does not always fill in.

    Args:
        service: The booked service.
        rate: The candidate rate.

    Returns:
        Up to 0.2, proportional to how much of the supplier name is accounted for.
    """
    wanted = set(normalise(service.supplier).split())
    if not wanted:
        return 0.0
    known = set(normalise(f"{rate.supplier or ''} {rate.section or ''} {rate.item}").split())
    return 0.2 * (len(wanted & known) / len(wanted))


def _rare_token_bonus(service: QuotedService, rate: RateRow, rarity: dict[str, int]) -> float:
    """Reward a word the service and the rate share that almost nothing else uses.

    "Baggage trailer for large groups" and "Luggage trailer per vehicle" share one
    word, which is weak by overlap and decisive in fact: `trailer` appears in a single rate in
    the whole pack. A word shared with one rate identifies it; a word shared with
    ten identifies nothing.

    Args:
        service: The booked service.
        rate: The candidate rate.
        rarity: How many rates each token appears in.

    Returns:
        Up to 0.25, and zero when nothing rare is shared.
    """
    shared = set(normalise(rate.item).split()) & set(normalise(service.description).split())
    unique = [w for w in shared if rarity.get(w, 99) == 1 and len(w) > 3]
    return 0.25 if unique else 0.0


def _airport_bonus(service: QuotedService, rate: RateRow) -> float:
    """Reward a transfer rate that names the airport the movement actually uses.

    The line's own description is often the operator's product name and can point
    the wrong way. Where it does, the pick-up and drop-off are the better evidence.
    """
    endpoints = " ".join(filter(None, [service.pickup, service.dropoff]))
    codes = set(AIRPORT_CODE.findall(endpoints))
    if not codes:
        return 0.0
    item_codes = set(AIRPORT_CODE.findall(rate.item))
    return 0.3 if codes & item_codes else 0.0


@dataclass
class Match:
    """A candidate rate for a booked service."""

    rate: RateRow
    score: float


def _rarity(rates: Sequence[RateRow]) -> dict[str, int]:
    """Count how many rates each word appears in, so rare words can carry weight."""
    counts: dict[str, int] = {}
    for rate in rates:
        for word in set(normalise(rate.item).split()):
            counts[word] = counts.get(word, 0) + 1
    return counts


def _score(service: QuotedService, rate: RateRow, rarity: Optional[dict] = None) -> Match:
    """Score one rate against one service.

    Only the names of the things being charged are compared. The supplier is a
    tiebreaker on top, never part of the base score: a lodge's name appears on
    every rate it files, so scoring it would let a room rate outrank a levy for a
    levy line purely on the strength of sharing a property name.

    Args:
        service: The booked service.
        rate: The candidate rate.

    Returns:
        The scored match.
    """
    # Not clamped to 1.0. The score is only ever compared against the threshold
    # and against other candidates, and clamping would flatten the margin that
    # decisive evidence creates, turning a clear winner into a tie.
    described = normalise(service.description)
    # A rate's own note is legitimate matching context. A pack can name a charge
    # one way while the booking system prints it another, and the note is where
    # those two vocabularies meet.
    base = max(
        coverage(normalise(rate.item), described),
        coverage(normalise(f"{rate.item} {rate.notes or ''}"), described),
    )
    score = base + _supplier_bonus(service, rate) + _airport_bonus(service, rate)
    if rarity:
        score += _rare_token_bonus(service, rate, rarity)
    return Match(rate=rate, score=score)


def candidates(service: QuotedService, rates: Sequence[RateRow]) -> list[Match]:
    """Find the rates that could price a service, best first.

    Args:
        service: The booked service.
        rates: Every rate row available, from the pack and from priced notes.

    Returns:
        Qualifying matches, best first. An empty list means the service cannot be
        priced from these rates, which is a finding rather than a failure.
    """
    accommodation = service.category == "accommodation"
    booked_room = normalise(room_type(service.description)) if accommodation else ""
    rarity = _rarity(rates)

    matches: list[Match] = []
    for rate in rates:
        if not scopes_compatible(service, rate) or not categories_compatible(service, rate):
            continue
        if accommodation:
            # A room type either appears in the pack or it does not. We are not
            # claiming "River Family Room" is a different room from "River
            # Room"; we are refusing to claim it is the same one. Which it is,
            # only the supplier knows, and that is a needs_review item.
            if normalise(rate.item) != booked_room:
                continue
            matches.append(Match(rate=rate, score=1.0))
            continue

        match = _score(service, rate, rarity)
        if match.score >= config.MATCH_THRESHOLD:
            matches.append(match)

    matches.sort(key=lambda match: -match.score)
    return matches


TIE = 0.05
"""Scores this close are a tie, not a ranking."""


def is_tied(matches: Sequence[Match]) -> bool:
    """Whether the best two candidates are too close to choose between.

    A tie on two rates that charge different amounts means the documents do not
    say which applies. Taking the first one off the list would turn "I cannot
    tell" into a confident number, which is the failure this whole project is
    built to avoid.

    Args:
        matches: Candidates, best first.

    Returns:
        True when the top two are within the tie band and their amounts differ.
    """
    if len(matches) < 2:
        return False
    if matches[0].score - matches[1].score >= TIE:
        return False
    return matches[0].rate.amount_text != matches[1].rate.amount_text


def closest(service: QuotedService, rates: Sequence[RateRow]) -> Optional[Match]:
    """The nearest rate that was rejected, for reporting a near miss.

    Telling a reviewer that the pack holds a River Room but no River Family Room
    is far more useful than telling them nothing matched.

    Args:
        service: The booked service.
        rates: Every rate row available.

    Returns:
        The best rejected candidate, or None.
    """
    scored = [_score(service, rate) for rate in rates]
    scored = [match for match in scored if match.score > 0.5]
    if not scored:
        return None
    return max(scored, key=lambda match: match.score)


def find_override(
    service: QuotedService, overrides: Sequence[RateOverride]
) -> Optional[RateOverride]:
    """Find supplier correspondence that restates the rate for a service.

    Both supplier and item have to match. An email about one property says
    nothing about another, and matching on room type alone would let a Garden
    Room rate from one hotel price a Garden Room at a different one.

    Args:
        service: The booked service.
        overrides: Rates stated in correspondence.

    Returns:
        The matching override, or None.
    """
    supplier = normalise(service.supplier)
    booked = normalise(
        room_type(service.description)
        if service.category == "accommodation"
        else service.description
    )

    for override in overrides:
        if supplier and coverage(normalise(override.supplier), supplier) < config.MATCH_THRESHOLD:
            continue
        if normalise(override.item) == booked:
            return override
    return None
