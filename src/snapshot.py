"""Cost saved extraction records without a model, cache or network access."""

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from . import validation
from .costing.engine import cost
from .extraction.documents import SUPPORTED, read_folder
from .extraction.schemas import ExtractionBundle
from .graph import State


class Snapshot(BaseModel):
    """Records with their origin and hashes of the exact source files."""

    model_config = ConfigDict(extra="forbid")
    version: Literal[1]
    origin: Literal["manual", "model"]
    documents: dict[str, str] = Field(min_length=1)
    extraction: ExtractionBundle


def run(snapshot_path: Path, folder: Path) -> State:
    """Validate the saved records and sources, then run deterministic costing.

    Hashes detect stale or different input files. They do not establish that the
    extraction is complete or correctly associates every fact with a service.
    """
    # Apply the policy to every nested model, not only the outer envelope.
    snapshot = Snapshot.model_validate_json(
        snapshot_path.read_text(encoding="utf-8"), extra="forbid"
    )
    actual = {
        path.name: hashlib.sha256(path.read_bytes()).hexdigest()
        for path in folder.iterdir()
        if path.is_file() and path.suffix.lower() in SUPPORTED
    }
    if actual != snapshot.documents:
        raise ValueError("Snapshot source hashes do not match the input documents.")

    bundle = snapshot.extraction
    if not bundle.operational_quotation or not bundle.operational_quotation.services:
        raise ValueError("Snapshot must contain a quotation with booked services.")
    if not bundle.rate_pack or not bundle.rate_pack.rates:
        raise ValueError("Snapshot must contain a rate pack with rates.")

    quotes = [item.quote for item in bundle.operational_quotation.services]
    quotes += [item.quote for item in bundle.rate_pack.rates]
    quotes += [item.text for item in bundle.rate_pack.notes]
    quotes += [item.quote for mail in bundle.correspondence for item in mail.overrides]
    if any(not quote.strip() for quote in quotes):
        raise ValueError("Every snapshot record must carry a nonempty source quote.")

    documents = read_folder(folder)
    report = validation.check_quotes(bundle, documents)
    if report.errors or report.warnings:
        raise ValueError("Snapshot quotes failed validation: " + "; ".join(
            report.errors + report.warnings
        ))

    quotation = cost(bundle, documents)
    report = validation.validate(bundle, documents, quotation)
    if report.errors or report.warnings:
        raise ValueError("Snapshot output failed validation: " + "; ".join(
            report.errors + report.warnings
        ))
    return State(documents=documents, bundle=bundle, quotation=quotation,
                 allow_llm=False, use_cache=False,
                 report={"ok": report.ok, "errors": report.errors, "warnings": report.warnings})
