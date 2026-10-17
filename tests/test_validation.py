"""The checks that answer "how do you know the extraction is right?"."""

from __future__ import annotations

from src.costing.engine import cost
from src.extraction.documents import locate
from src.models import SourceDocument
from src.validation import check_quotes, validate
from tests.conftest import rate
from src.extraction.schemas import ExtractionBundle, RatePackExtract


def document(text: str) -> SourceDocument:
    return SourceDocument(filename="pack.pdf", text=text, pages=[text])


def test_a_fabricated_amount_is_a_fatal_error():
    """A rate that appears in no source document stops the run."""
    bundle = ExtractionBundle(
        rate_pack=RatePackExtract(
            rates=[rate(item="Lagoon Villa", amount_text="999.00", quote="Lagoon Villa 999.00")]
        )
    )
    report = check_quotes(bundle, [document("Lagoon Villa 430.00 per villa per night")])
    assert not report.ok
    assert "999.00" in report.errors[0]


def test_a_real_amount_quoted_verbatim_passes():
    bundle = ExtractionBundle(
        rate_pack=RatePackExtract(
            rates=[rate(item="Lagoon Villa", amount_text="430.00",
                        quote="Lagoon Villa 430.00 per villa per night")]
        )
    )
    report = check_quotes(bundle, [document("Lagoon Villa 430.00 per villa per night")])
    assert report.ok and not report.warnings


def test_a_reconstructed_citation_warns_but_does_not_fail():
    """A model stitching a table row to its column header keeps the figures real."""
    source = (
        "Early band 01 Jun 30 - 03 Oct 30 Late band 03 Oct 30 - 31 Dec 30\n"
        "Woodland Chalet 390.00 570.00 per chalet per night"
    )
    bundle = ExtractionBundle(
        rate_pack=RatePackExtract(
            rates=[rate(item="Woodland Chalet", amount_text="390.00",
                        quote="Woodland Chalet 390.00 570.00 per chalet per night "
                              "01 Jun 30 - 03 Oct 30")]
        )
    )
    report = check_quotes(bundle, [document(source)])
    assert report.ok
    assert "not one contiguous span" in report.warnings[0]


def test_whitespace_in_a_layout_pdf_does_not_break_verification():
    source = "Lagoon Villa            430.00        per villa per night"
    bundle = ExtractionBundle(
        rate_pack=RatePackExtract(
            rates=[rate(item="Lagoon Villa", amount_text="430.00",
                        quote="Lagoon Villa 430.00 per villa per night")]
        )
    )
    assert check_quotes(bundle, [document(source)]).ok


def test_the_full_pass_reports_a_short_trip(bundle, documents):
    """Accommodation should account for the whole trip, and here it does not."""
    quotation = cost(bundle, documents)
    report = validate(bundle, documents, quotation)
    assert any("accommodation covers" in warning for warning in report.warnings)


def test_a_multiline_table_quote_still_gets_an_exact_locator():
    page = (
        "Moss Path Guides - Forest walk\n"
        "                         95.00 per person  Half day"
    )
    source = SourceDocument(filename="pack.pdf", text=page, pages=[page])
    quote = "Moss Path Guides - Forest walk 95.00 per person Half day"
    assert locate(source, quote) == "pack.pdf - line 2"
