"""Reading input files into text, before anything has been decided about them.

Layout is preserved: a rate pack is a table, and flattening it into one column of
words loses the link between a room type and its price.

Poppler's pdftotext is a system binary rather than a pip package, and it is the
only requirement. A pure-Python reader was tried and merged two rows of this rate
pack, hiding a rate inside the service name above it. A missing binary raises
rather than falling back, so the same input cannot produce different numbers on
different machines.
"""

from __future__ import annotations

import logging
import re
import shutil
import subprocess
from pathlib import Path

from ..models import SourceDocument

logger = logging.getLogger(__name__)

SUPPORTED = {".pdf", ".txt", ".md", ".eml"}


def read_document(path: Path) -> SourceDocument:
    """Read one input file into text.

    Args:
        path: Path to a PDF or a plain-text file.

    Returns:
        The document text, plus per-page text used later to build source locators.

    Raises:
        ValueError: If the file extension is not supported.
        RuntimeError: If a PDF is given and pdftotext is not installed.
    """
    suffix = path.suffix.lower()
    if suffix not in SUPPORTED:
        raise ValueError(f"Unsupported document type: {path.name}")

    pages = _read_pdf(path) if suffix == ".pdf" else [
        path.read_text(encoding="utf-8", errors="replace")
    ]
    logger.info("Read %s (%d page(s))", path.name, len(pages))
    return SourceDocument(filename=path.name, text="\n".join(pages), pages=pages)


def _read_pdf(path: Path) -> list[str]:
    """Extract page text with pdftotext, preserving column layout.

    Args:
        path: The PDF.

    Returns:
        One string per page.

    Raises:
        RuntimeError: If pdftotext is not on PATH or fails.
    """
    if not shutil.which("pdftotext"):
        raise RuntimeError(
            "pdftotext is required to read PDFs. Install poppler-utils "
            "(Debian/Ubuntu: apt install poppler-utils, macOS: brew install poppler)."
        )
    try:
        result = subprocess.run(
            ["pdftotext", "-layout", str(path), "-"],
            capture_output=True,
            check=True,
            timeout=60,
        )
    except (subprocess.SubprocessError, OSError) as error:
        raise RuntimeError(f"pdftotext failed on {path.name}: {error}") from error

    text = result.stdout.decode("utf-8", errors="replace")
    return text.split("\f")[:-1] or [text]


def read_folder(folder: Path) -> list[SourceDocument]:
    """Read every supported file in a folder.

    The folder is the unit of input on purpose. Nothing here knows or cares what
    the files are; that is the classifier's job.

    Args:
        folder: Directory holding the input documents.

    Returns:
        One document per readable file, in filename order.
    """
    return [
        read_document(path)
        for path in sorted(folder.iterdir())
        if path.is_file() and path.suffix.lower() in SUPPORTED
    ]


def locate(document: SourceDocument, quote: str) -> str:
    """Describe where a quoted string sits in a document.

    Args:
        document: The document the quote is claimed to come from.
        quote: Text copied from it.

    Returns:
        A locator such as "pack.pdf - page 2, line 14", or the filename alone if
        the quote cannot be placed.
    """
    needle = " ".join(quote.split())
    if not needle:
        return document.filename
    for index, page in enumerate(document.pages, start=1):
        lines = page.splitlines()
        normalised_page = " ".join(page.split())
        if needle not in normalised_page:
            continue

        # A layout-preserved table often splits the item and its amount across
        # adjacent lines. In that case the full quote identifies the page, and
        # the amount is the most useful anchor for the exact line.
        amounts = re.findall(r"\b\d{1,3}(?:,\d{3})*\.\d{2}\b", needle)
        anchors = amounts + [" ".join(needle.split()[:6])]
        for anchor in anchors:
            for line_no, line in enumerate(lines, start=1):
                if anchor and anchor in " ".join(line.split()):
                    if len(document.pages) == 1:
                        return f"{document.filename} - line {line_no}"
                    return f"{document.filename} - page {index}, line {line_no}"

        if len(document.pages) > 1:
            return f"{document.filename} - page {index}"
    return document.filename
