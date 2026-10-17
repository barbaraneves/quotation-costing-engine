"""Classifying documents on their content, with no model call."""

from __future__ import annotations

from src.classification.classifier import classify_all
from src.classification.signals import evaluate
from src.models import DocumentType, SourceDocument

QUOTATION = """FICTIONAL TEST BOOKING
QUOTATION
REF: DEMO-2030-118
Travel Date: 03 Oct 30 to 08 Oct 30
Accommodation: Orchard Court Hotel
Transfer: Shuttle to the hotel
Activity: Forest walk
Flight: Cloudline Air
"""

RATE_PACK = """CONTRACTED RATE PACK / FICTIONAL TEST INPUT
Property Room type Rate Unit Validity
Orchard Courtyard Suite 240.00 per room per night 01 Jan 30
Orchard Garden Studio 160.00 per room per night 01 Jan 30
""" + "\n".join(f"Item {n} {n}00.00 per unit" for n in range(1, 20))

EMAIL = """From: Rates desk <rates@orchard.example>
To: Bookings <bookings@demo.example>
Subject: Updated room tariffs for 2030

Please use this revised room price for the new season.
  Courtyard Suite USD 265.00 per room per night
"""


def document(name: str, text: str) -> SourceDocument:
    return SourceDocument(filename=name, text=text, pages=[text])


def test_the_three_kinds_are_told_apart_with_no_model_call():
    documents = [
        document("a.pdf", QUOTATION),
        document("b.pdf", RATE_PACK),
        document("c.txt", EMAIL),
    ]
    results = classify_all(documents, allow_llm=False)
    assert [item.type for item in results] == [
        DocumentType.OPERATIONAL_QUOTATION,
        DocumentType.RATE_PACK,
        DocumentType.CORRESPONDENCE,
    ]
    assert all(item.confident and not item.used_llm for item in results)


def test_filenames_are_ignored_when_they_lie():
    """An untidied folder has wrong filenames, so content has to win."""
    result = classify_all([document("rate-pack-final-v3.pdf", EMAIL)], allow_llm=False)[0]
    assert result.type is DocumentType.CORRESPONDENCE


def test_the_evidence_behind_a_decision_is_reported():
    verdict = evaluate("a.pdf", QUOTATION)
    assert any("money-shaped" in item for item in verdict.evidence)


def test_an_unrecognisable_document_is_not_guessed_at():
    result = classify_all([document("x.txt", "Dear team, see you on Tuesday.")], allow_llm=False)[0]
    assert not result.confident
