"""Running the extraction: one model call for the whole folder.

The result is cached on a hash of the documents and the prompt, so re-running
during development costs nothing and returns the same records every time. The
tests and a live demo therefore run with no API calls at all.
"""

from __future__ import annotations

import hashlib
import json
import logging
from typing import Optional

from .. import config
from ..models import Classification, DocumentType, SourceDocument
from .prompts import EXTRACTION_SYSTEM, build_user_prompt
from .schemas import ExtractionBundle

logger = logging.getLogger(__name__)

CACHE_VERSION = "v3"
"""Bumped when a prompt or schema changes, which invalidates every cached result."""

EXTRACTABLE = {
    DocumentType.OPERATIONAL_QUOTATION,
    DocumentType.RATE_PACK,
    DocumentType.CORRESPONDENCE,
}


def extract(
    documents: list[SourceDocument],
    classifications: list[Classification],
    use_cache: bool = True,
    allow_llm: bool = True,
) -> ExtractionBundle:
    """Extract every classified document in one call.

    Args:
        documents: Documents read from the input folder.
        classifications: Their classifications, in the same order.
        use_cache: Whether a cached result may be reused.
        allow_llm: False permits cached extraction only and never calls the model.

    Returns:
        The extracted records. Empty if nothing classified confidently.
    """
    by_name = {document.filename: document for document in documents}
    payload = [
        (by_name[c.filename], c.type)
        for c in classifications
        if c.confident and c.type in EXTRACTABLE
    ]
    if not payload:
        logger.warning("Nothing classified confidently; nothing to extract")
        return ExtractionBundle()

    user = build_user_prompt(payload)
    cache_path = _cache_path(user)

    if use_cache and cache_path.exists():
        logger.info("Extraction cache hit, no model call")
        return ExtractionBundle.model_validate_json(cache_path.read_text(encoding="utf-8"))

    if not allow_llm:
        raise RuntimeError(
            "Offline mode has no cached extraction for these documents. "
            "Run once online to create the cache, or omit --offline."
        )

    from .client import get_client

    logger.info("Extracting %d document(s) in one call", len(payload))
    result = get_client().complete_json(
        system=EXTRACTION_SYSTEM, user=user, schema=ExtractionBundle
    )

    cache_path.parent.mkdir(parents=True, exist_ok=True)
    cache_path.write_text(json.dumps(result.model_dump(mode="json"), indent=2), encoding="utf-8")
    return result


def load_cached() -> Optional[ExtractionBundle]:
    """Return the most recent cached extraction, if there is one.

    Returns:
        The bundle, or None when the cache is empty.
    """
    if not config.CACHE_DIR.exists():
        return None
    files = sorted(config.CACHE_DIR.glob("extraction.*.json"))
    if not files:
        return None
    return ExtractionBundle.model_validate_json(files[-1].read_text(encoding="utf-8"))


def _cache_path(user_prompt: str):
    """Cache path keyed on the documents and the prompt together."""
    digest = hashlib.sha256(
        f"{CACHE_VERSION}|{EXTRACTION_SYSTEM}|{user_prompt}".encode("utf-8")
    ).hexdigest()[:16]
    return config.CACHE_DIR / f"extraction.{digest}.json"
