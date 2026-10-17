"""Deciding what each input document is.

Deterministic signals run first and cost nothing. Only the documents they cannot
settle go to the model, and those go in a single batched call rather than one
call each. On the three documents in this exercise nothing reaches the model, so
classification costs zero calls.

Same principle as keeping arithmetic out of the model, one stage earlier: if the
answer is deterministic, do not pay a model for it.
"""

from __future__ import annotations

import logging

from .. import config
from ..models import Classification, DocumentType, SourceDocument
from . import signals

logger = logging.getLogger(__name__)


def classify_all(
    documents: list[SourceDocument], allow_llm: bool = True
) -> list[Classification]:
    """Classify every document, asking the model once for whatever is unclear.

    Args:
        documents: Documents read from the input folder.
        allow_llm: False keeps the run entirely offline; unclear documents are
            then left UNKNOWN and routed to needs_review.

    Returns:
        One classification per document, in the order given.
    """
    results: list[Classification] = []
    unclear: list[SourceDocument] = []

    for document in documents:
        verdict = signals.evaluate(document.filename, document.text)
        result = Classification(
            filename=document.filename,
            type=verdict.doc_type,
            confidence=verdict.confidence,
            signals=verdict.evidence,
        )
        if not result.confident:
            unclear.append(document)
        else:
            logger.info(
                "%s -> %s (%.2f, no model call)",
                document.filename,
                verdict.doc_type.value,
                verdict.confidence,
            )
        results.append(result)

    if unclear and allow_llm and config.llm_configured():
        _ask_model(unclear, results)
    elif unclear:
        logger.warning("%d document(s) unclear and no model available", len(unclear))

    return results


def _ask_model(unclear: list[SourceDocument], results: list[Classification]) -> None:
    """Classify the unclear documents in one call and update `results` in place.

    Args:
        unclear: Documents the signals could not settle.
        results: The full classification list, mutated for the unclear entries.
    """
    from ..extraction.client import get_client
    from .prompts import CLASSIFY_SYSTEM, BatchClassification, build_batch_prompt

    logger.info("Asking the model about %d unclear document(s)", len(unclear))
    answer = get_client().complete_json(
        system=CLASSIFY_SYSTEM,
        user=build_batch_prompt(unclear),
        schema=BatchClassification,
    )
    by_name = {item.filename: item for item in answer.documents}

    for result in results:
        verdict = by_name.get(result.filename)
        if verdict is None:
            continue
        result.type = verdict.type
        result.confidence = verdict.confidence
        result.used_llm = True
        result.signals = result.signals + [f"model ({verdict.confidence:.2f}): {verdict.reason}"]
        logger.info("%s -> %s (model)", result.filename, verdict.type.value)


def classify(document: SourceDocument, allow_llm: bool = True) -> Classification:
    """Classify a single document.

    Args:
        document: The file and its text.
        allow_llm: Whether the model may be asked.

    Returns:
        Its classification.
    """
    return classify_all([document], allow_llm=allow_llm)[0]
