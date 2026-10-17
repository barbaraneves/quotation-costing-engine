"""Deterministic document signals. No model call, no cost.

Most documents announce what they are. An email has From: and Subject: headers.
An operational quotation lists services and carries no prices at all. A rate pack
is a table with Rate, Unit and Validity columns. Paying a model to notice that is
waste, so this runs first and the model is only asked when it comes back unsure.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Callable, Optional

from ..models import DocumentType

MONEY = re.compile(r"\b\d{1,3}(?:,\d{3})*\.\d{2}\b")

MAX_WEIGHT: dict[DocumentType, int] = {}
"""Highest score each type can reach, filled in below. Used to scale confidence."""


@dataclass(frozen=True)
class Signal:
    """One piece of evidence that a document is of a given type.

    Attributes:
        name: Stable identifier, reported in the classification output.
        doc_type: The type this argues for.
        weight: How much it counts. Content beats filename.
        decisive: True if this alone effectively settles the type.
        test: Given filename and text, returns the evidence seen, or None.
    """

    name: str
    doc_type: DocumentType
    weight: int
    test: Callable[[str, str], Optional[str]]
    decisive: bool = False


def _email_headers(filename: str, text: str) -> Optional[str]:
    """Mail headers in the opening lines."""
    head = "\n".join(text.splitlines()[:20])
    if re.search(r"^From:", head, re.M) and re.search(r"^Subject:", head, re.M):
        return "'From:' and 'Subject:' headers in the opening lines"
    return None


def _no_prices(filename: str, text: str) -> Optional[str]:
    """An operational quotation lists what was booked and carries no prices."""
    found = MONEY.findall(text)
    if len(found) < 3:
        return f"only {len(found)} money-shaped values in the whole document"
    return None


def _quotation_header(filename: str, text: str) -> Optional[str]:
    """The document calls itself a quotation."""
    return "the word 'QUOTATION' as a heading" if re.search(r"\bQUOTATION\b", text) else None


def _booking_structure(filename: str, text: str) -> Optional[str]:
    """Booking-system output labels each item by service kind."""
    labels = [w for w in ("Accommodation:", "Transfer:", "Activity:", "Flight:") if w in text]
    return "service labels: " + ", ".join(labels) if len(labels) >= 2 else None


def _rate_table(filename: str, text: str) -> Optional[str]:
    """Rate tables carry Rate, Unit and Validity as column headings."""
    if all(re.search(rf"\b{w}\b", text) for w in ("Rate", "Unit", "Validity")):
        return "'Rate', 'Unit' and 'Validity' column headings"
    return None


def _dense_prices(filename: str, text: str) -> Optional[str]:
    """A rate pack is mostly prices."""
    found = MONEY.findall(text)
    return f"{len(found)} money-shaped values" if len(found) >= 15 else None


def _rate_pack_wording(filename: str, text: str) -> Optional[str]:
    """Contract language specific to a rate sheet."""
    for phrase in ("rate pack", "contracted rate", "tariff", "nett to the operator"):
        if phrase in text.lower():
            return f"the phrase '{phrase}'"
    return None


def _filename_hint(needles: tuple[str, ...]) -> Callable[[str, str], Optional[str]]:
    """Build a weak signal that reads the filename.

    Filenames are a real hint and a bad one to lean on, since in an untidied
    folder they are frequently wrong. Lowest weight, never decisive.
    """

    def test(filename: str, text: str) -> Optional[str]:
        low = filename.lower()
        for needle in needles:
            if needle in low:
                return f"filename contains '{needle}'"
        return None

    return test


SIGNALS: list[Signal] = [
    Signal("email_headers", DocumentType.CORRESPONDENCE, 8, _email_headers, decisive=True),
    Signal("filename_email", DocumentType.CORRESPONDENCE, 2, _filename_hint(("email", "mail", ".eml"))),
    Signal("no_prices", DocumentType.OPERATIONAL_QUOTATION, 4, _no_prices),
    Signal("quotation_header", DocumentType.OPERATIONAL_QUOTATION, 3, _quotation_header),
    Signal("booking_structure", DocumentType.OPERATIONAL_QUOTATION, 3, _booking_structure),
    Signal("filename_quotation", DocumentType.OPERATIONAL_QUOTATION, 2, _filename_hint(("quotation", "quote"))),
    Signal("rate_table", DocumentType.RATE_PACK, 5, _rate_table),
    Signal("dense_prices", DocumentType.RATE_PACK, 4, _dense_prices),
    Signal("rate_pack_wording", DocumentType.RATE_PACK, 3, _rate_pack_wording),
    Signal("filename_rates", DocumentType.RATE_PACK, 2, _filename_hint(("rate", "tariff"))),
]

for _signal in SIGNALS:
    MAX_WEIGHT[_signal.doc_type] = MAX_WEIGHT.get(_signal.doc_type, 0) + _signal.weight


@dataclass
class SignalVerdict:
    """What the deterministic pass concluded about one document.

    Attributes:
        doc_type: Best-supported type, UNKNOWN if nothing fired.
        confidence: 0 to 1. Combines how much evidence there is with how clearly
            it beats the runner-up.
        evidence: Human-readable description of each signal that fired.
    """

    doc_type: DocumentType
    confidence: float
    evidence: list[str]


def evaluate(filename: str, text: str) -> SignalVerdict:
    """Run every signal and score the result.

    Args:
        filename: Name of the input file.
        text: Its extracted text.

    Returns:
        The best-supported type with a confidence score and the evidence for it.
    """
    scores: dict[DocumentType, int] = {}
    decisive: set[DocumentType] = set()
    fired: list[tuple[int, str]] = []

    for signal in SIGNALS:
        seen = signal.test(filename, text)
        if seen is None:
            continue
        scores[signal.doc_type] = scores.get(signal.doc_type, 0) + signal.weight
        fired.append((signal.weight, f"{signal.name}: {seen}"))
        if signal.decisive:
            decisive.add(signal.doc_type)

    fired.sort(key=lambda pair: -pair[0])
    evidence = [description for _, description in fired]

    if not scores:
        return SignalVerdict(DocumentType.UNKNOWN, 0.0, evidence)

    ranked = sorted(scores.items(), key=lambda pair: -pair[1])
    top_type, top = ranked[0]
    runner_up = ranked[1][1] if len(ranked) > 1 else 0

    coverage = top / MAX_WEIGHT[top_type]
    separation = (top - runner_up) / top
    confidence = round(0.5 * coverage + 0.5 * separation, 2)
    if top_type in decisive:
        confidence = max(confidence, 0.95)

    return SignalVerdict(top_type, confidence, evidence)
