"""Regression checks for the human-facing API contract."""

from src.main import app


def test_openapi_uses_direct_title_case_request_names() -> None:
    schema = app.openapi()

    assert schema["info"]["title"] == "Quotation Costing Engine"
    assert schema["servers"] == [
        {
            "url": "http://localhost:8000",
            "description": "Local Development",
        }
    ]

    expected = {
        ("/health", "get"): ("Check Health", "checkHealth"),
        ("/classify", "post"): ("Classify Documents", "classifyDocuments"),
        ("/cost-quotation", "post"): ("Cost Quotation", "costQuotation"),
    }

    for (path, method), (summary, operation_id) in expected.items():
        operation = schema["paths"][path][method]
        assert operation["summary"] == summary
        assert operation["operationId"] == operation_id


def test_openapi_groups_requests_for_client_imports() -> None:
    schema = app.openapi()

    assert schema["paths"]["/health"]["get"]["tags"] == ["System"]
    assert schema["paths"]["/classify"]["post"]["tags"] == ["Documents"]
    assert schema["paths"]["/cost-quotation"]["post"]["tags"] == [
        "Documents"
    ]
