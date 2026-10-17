"""The classification fallback: one batched call for whatever the signals missed.

Nothing here runs on the documents in this exercise. It exists because the real
input is a folder of PDFs and Word documents nobody has tidied up, where the
signals will sometimes be genuinely unclear.
"""

from __future__ import annotations

from pydantic import BaseModel, Field

from ..models import DocumentType, SourceDocument

HEAD_CHARS = 2500
"""How much of a document is enough to tell what kind of document it is."""


class DocumentVerdict(BaseModel):
    """The model's answer for one document."""

    filename: str = Field(description="Exactly as given in the prompt.")
    type: DocumentType = Field(description="The kind of document this is.")
    confidence: float = Field(description="0 to 1. How sure you are.", ge=0.0, le=1.0)
    reason: str = Field(description="One sentence, citing what in the text decided it.")


class BatchClassification(BaseModel):
    """One verdict per document sent."""

    documents: list[DocumentVerdict]


CLASSIFY_SYSTEM = """You classify travel-industry documents. Answer only from the text given.

The kinds:
- operational_quotation: lists services that were booked (dates, room types, quantities).
  Carries no prices.
- rate_pack: contracted prices from a supplier. Tables of rates with units and validity dates.
- correspondence: an email or letter, usually about rates.
- unknown: the text does not clearly fit any of the above.

Return one entry per document, using the filename exactly as given.

Answer unknown, with a low confidence, rather than guessing. A wrong classification sends a
document down the wrong extraction path and corrupts everything after it, which is worse than
admitting uncertainty."""


def build_batch_prompt(documents: list[SourceDocument]) -> str:
    """Build the user prompt for one batched classification call.

    Args:
        documents: The documents the signals could not settle.

    Returns:
        The prompt, carrying each filename and the opening of its text.
    """
    blocks = [
        f"### Document: {document.filename}\n{document.text[:HEAD_CHARS]}"
        for document in documents
    ]
    return (
        "Classify each document below. Filenames may be wrong or meaningless; "
        "weigh the text more heavily.\n\n" + "\n\n".join(blocks)
    )
