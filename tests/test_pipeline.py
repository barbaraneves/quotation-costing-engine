"""Pipeline boundaries: cheap endpoints stay cheap and offline stays offline."""

from __future__ import annotations

import pytest

from src import main as api
from src import run_cli
from src.extraction.extractor import extract
from src.models import Classification, DocumentType, SourceDocument


def test_offline_extraction_refuses_a_cache_miss(tmp_path, monkeypatch):
    """--offline must never leak into a model call when the cache is absent."""
    from src import config

    monkeypatch.setattr(config, "CACHE_DIR", tmp_path)
    document = SourceDocument(filename="quote.txt", text="QUOTATION", pages=["QUOTATION"])
    classification = Classification(
        filename=document.filename,
        type=DocumentType.OPERATIONAL_QUOTATION,
        confidence=1.0,
    )

    with pytest.raises(RuntimeError, match="Offline mode has no cached extraction"):
        extract([document], [classification], allow_llm=False)


def test_classify_endpoint_does_not_run_the_costing_graph(monkeypatch):
    """Classification alone must not trigger extraction or costing."""
    verdict = Classification(
        filename="mail.txt",
        type=DocumentType.CORRESPONDENCE,
        confidence=0.95,
    )
    monkeypatch.setattr(api, "_to_documents", lambda files: [])
    monkeypatch.setattr(api, "classify_all", lambda documents: [verdict])

    def fail_if_called(**kwargs):
        raise AssertionError("the full graph must not run for /classify")

    monkeypatch.setattr(api.graph, "run", fail_if_called)
    assert api.classify([]).documents == [verdict]


def test_cli_reports_pipeline_runtime_errors_cleanly(monkeypatch):
    def fail(**kwargs):
        raise RuntimeError("offline cache miss")

    monkeypatch.setattr(run_cli.graph, "run", fail)
    assert run_cli.main(["documents", "--offline"]) == 1


def test_cli_preserves_previous_output_when_validation_fails(bundle, documents, tmp_path, monkeypatch):
    from src.costing.engine import cost
    from src.graph import State

    failed = State(quotation=cost(bundle, documents), report={"ok": False})
    monkeypatch.setattr(run_cli.graph, "run", lambda **kwargs: failed)
    output = tmp_path / "result.json"
    output.write_text("previous result")
    assert run_cli.main(["documents", "--offline", "--out", str(output)]) == 1
    assert output.read_text() == "previous result"
