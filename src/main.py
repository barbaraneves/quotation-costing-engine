"""FastAPI wrapper around the same pipeline the CLI runs.

Files go in unlabelled. The service identifies them and returns a costed quotation
as typed JSON. Those response models also generate the portable OpenAPI artefact,
so client names, descriptions and schemas stay in the code.
"""

from __future__ import annotations

import logging
import tempfile
from pathlib import Path

from fastapi import FastAPI, File, UploadFile

from . import graph
from .classification.classifier import classify_all
from .extraction.documents import SUPPORTED, read_document
from .models import (
    ClassifyResponse,
    CostResponse,
    HealthResponse,
    SourceDocument,
    ValidationReport,
)

logger = logging.getLogger(__name__)

app = FastAPI(
    title="Quotation Costing Engine",
    version="0.1.0",
    summary="Join booked services with supplier rates without hiding uncertainty.",
    description=(
        "Upload an operational quotation, supplier rate pack and supplier correspondence "
        "**unlabelled and in any order**. The service identifies each document, extracts "
        "typed records, matches every booked service to a defensible rate and returns an "
        "auditable costed quotation.\n\n"
        "Document-read unit rates carry confidence, reasoning and source provenance. "
        "Calculated totals state their formula. Ambiguous or unsupported values remain "
        "visible in needs_review instead of being silently guessed.\n\n"
        "The model transcribes messy documents. Matching, written-rule application, "
        "arithmetic, confidence and validation are deterministic."
    ),
    servers=[{"url": "http://localhost:8000", "description": "Local Development"}],
    openapi_tags=[
        {"name": "System", "description": "Check whether the service is available."},
        {
            "name": "Documents",
            "description": "Classify source documents or run the complete costing pipeline.",
        },
    ],
)


def _to_documents(files: list[UploadFile]) -> list[SourceDocument]:
    """Read uploaded files into documents, skipping unsupported types.

    Args:
        files: The uploads.

    Returns:
        One document per readable file.
    """
    documents = []
    for upload in files:
        suffix = Path(upload.filename or "").suffix.lower()
        if suffix not in SUPPORTED:
            logger.warning("Skipping unsupported file %s", upload.filename)
            continue
        with tempfile.NamedTemporaryFile(suffix=suffix, delete=False) as handle:
            handle.write(upload.file.read())
            path = Path(handle.name)
        try:
            document = read_document(path)
            document.filename = upload.filename or path.name
            documents.append(document)
        finally:
            path.unlink(missing_ok=True)
    return documents


@app.get(
    "/health",
    response_model=HealthResponse,
    summary="Check Health",
    operation_id="checkHealth",
    tags=["System"],
    response_description="The service is available.",
)
def health() -> HealthResponse:
    """Confirm the service is up before uploading several megabytes of PDF."""
    return HealthResponse(status="ok")


@app.post(
    "/classify",
    response_model=ClassifyResponse,
    response_model_exclude_none=True,
    summary="Classify Documents",
    operation_id="classifyDocuments",
    tags=["Documents"],
    response_description="Each document with its type, confidence and classification evidence.",
)
def classify(files: list[UploadFile] = File(...)) -> ClassifyResponse:
    """Identify each document and report the evidence behind the decision.

    This is the pipeline's first stage on its own, and the quickest way to see
    where the model is and is not used. A confidence below 0.70 sends a document
    to the model; above it, no model call is made at all.

    Args:
        files: The documents, in any order and with any names.

    Returns:
        One verdict per document, with its type, a confidence score, the signals
        that fired, and whether the model was needed.
    """
    documents = _to_documents(files)
    return ClassifyResponse(documents=classify_all(documents))


@app.post(
    "/cost-quotation",
    response_model=CostResponse,
    response_model_exclude_none=True,
    summary="Cost Quotation",
    operation_id="costQuotation",
    tags=["Documents"],
    response_description="The document classifications, validation report and costed quotation.",
)
def cost_quotation(files: list[UploadFile] = File(...)) -> CostResponse:
    """Run the whole pipeline: classify, extract, cost, then check the result.

    Extraction sends the classified documents in one batch. Classification fallback
    and extraction retries may make additional model calls. Runtime depends on the
    inputs and deployment. Extraction records are cached by document text and prompt;
    classification is still evaluated on each request.

    Args:
        files: The operational quotation, the rate pack and any correspondence.

    Returns:
        The costed quotation, what each input was found to be, and the validation
        report. A `validation.ok` of false means the output should not be trusted.
    """
    state = graph.run(documents=_to_documents(files))
    return CostResponse(
        classifications=state.classifications,
        validation=ValidationReport(**state.report) if state.report else None,
        quotation=state.quotation,
    )
