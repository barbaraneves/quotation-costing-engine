"""The pipeline as a LangGraph.

    read -> classify -> [route] -> extract -> cost -> validate

The graph earns its place by making one boundary visible. `classify` and
`extract` are the only nodes that may call a model. Everything from `cost`
onwards is ordinary Python, and no model is anywhere near the arithmetic.

The conditional edge out of `classify` is the pipeline-level version of the same
honesty the output has line by line: a document nothing could identify does not
get guessed at and pushed through extraction, it stops.
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Optional

from langgraph.graph import END, StateGraph
from pydantic import BaseModel, Field

from . import validation
from .classification.classifier import classify_all
from .costing.engine import cost as cost_quotation
from .extraction.documents import read_folder
from .extraction.extractor import extract as extract_records
from .extraction.schemas import ExtractionBundle
from .models import Classification, CostedQuotation, SourceDocument

logger = logging.getLogger(__name__)


class State(BaseModel):
    """What flows through the graph."""

    folder: Optional[Path] = None
    documents: list[SourceDocument] = Field(default_factory=list)
    classifications: list[Classification] = Field(default_factory=list)
    bundle: ExtractionBundle = Field(default_factory=ExtractionBundle)
    quotation: Optional[CostedQuotation] = None
    report: Optional[dict] = None
    use_cache: bool = True
    allow_llm: bool = True

    model_config = {"arbitrary_types_allowed": True}


def read_node(state: State) -> dict:
    """Read every supported file in the input folder."""
    documents = read_folder(state.folder) if state.folder else state.documents
    return {"documents": documents}


def classify_node(state: State) -> dict:
    """Decide what each document is, using the model only where needed."""
    return {"classifications": classify_all(state.documents, allow_llm=state.allow_llm)}


def route(state: State) -> str:
    """Send unidentifiable input to the end rather than guessing at it."""
    if any(item.confident for item in state.classifications):
        return "extract"
    logger.warning("No document could be identified; stopping before extraction")
    return "cost"


def extract_node(state: State) -> dict:
    """Transcribe the documents into records. The last node that may call a model."""
    return {
        "bundle": extract_records(
            state.documents,
            state.classifications,
            use_cache=state.use_cache,
            allow_llm=state.allow_llm,
        )
    }


def cost_node(state: State) -> dict:
    """Price the quotation. Deterministic from here on."""
    return {"quotation": cost_quotation(state.bundle, state.documents)}


def validate_node(state: State) -> dict:
    """Check the quotes against the documents and the output against itself."""
    if state.quotation is None:
        return {}
    report = validation.validate(state.bundle, state.documents, state.quotation)
    return {"report": {"ok": report.ok, "errors": report.errors, "warnings": report.warnings}}


def build() -> StateGraph:
    """Assemble the pipeline.

    Returns:
        The compiled graph, ready to invoke.
    """
    graph = StateGraph(State)
    graph.add_node("read", read_node)
    graph.add_node("classify", classify_node)
    graph.add_node("extract", extract_node)
    graph.add_node("cost", cost_node)
    graph.add_node("validate", validate_node)

    graph.set_entry_point("read")
    graph.add_edge("read", "classify")
    graph.add_conditional_edges("classify", route, {"extract": "extract", "cost": "cost"})
    graph.add_edge("extract", "cost")
    graph.add_edge("cost", "validate")
    graph.add_edge("validate", END)
    return graph.compile()


_pipeline = None


def run(
    folder: Optional[Path] = None,
    documents: Optional[list[SourceDocument]] = None,
    use_cache: bool = True,
    allow_llm: bool = True,
) -> State:
    """Run the pipeline over a folder or a list of already-read documents.

    Args:
        folder: Directory of input documents.
        documents: Documents already in memory, for uploads.
        use_cache: Whether a cached extraction may be reused.
        allow_llm: False keeps the run offline.

    Returns:
        The final state, carrying the costed quotation and the validation report.
    """
    global _pipeline
    if _pipeline is None:
        _pipeline = build()
    result = _pipeline.invoke(
        State(
            folder=folder,
            documents=documents or [],
            use_cache=use_cache,
            allow_llm=allow_llm,
        )
    )
    return State.model_validate(result)
