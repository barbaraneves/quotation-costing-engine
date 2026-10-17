# OpenAPI Client

`api/openapi.json` is the only client artifact. It is generated from the FastAPI routes and
Pydantic models; request names, descriptions and response schemas stay aligned with the
service.

## What an Import Creates

| Type | Name | Method and path | Group |
|---|---|---|---|
| Collection | **Quotation Costing Engine** | N/A | N/A |
| Request | **Check Health** | `GET /health` | System |
| Request | **Classify Documents** | `POST /classify` | Documents |
| Request | **Cost Quotation** | `POST /cost-quotation` | Documents |

The schema includes the local server `http://localhost:8000`, multipart upload bodies,
response descriptions, confidence values and the complete typed output: `Figure`,
`CostedLine`, `NeedsReviewItem`, `Totals` and validation.

## Import It

| Tool | Action |
|---|---|
| Postman | Import → select `api/openapi.json` |
| Insomnia | Import → From File → select `api/openapi.json` |
| Hoppscotch | Import → OpenAPI → select `api/openapi.json` |

Start the service before sending a request:

```bash
python -m uvicorn src.main:app --reload
```

Upload the three files in [samples/documents/](../samples/documents/) without relying on
filenames or order. See the [sample notes](../samples/README.md) for their verification and
verification details. You can also upload your own documents.

The samples classify without a model call. Costing requires configured model credentials
unless a matching extraction is already cached. The included manual snapshot is separate from this cache and is only used by the
CLI's `--snapshot` option. For a fresh model extraction, use the CLI with `--refresh`
as shown in the root README. No live model extraction has been evaluated on this sample.

## Regenerate It

After changing a route, response model or API description:

```bash
python -m src.export_openapi
```

Commit the regenerated JSON with the code change to keep imported collections aligned
with the API that serves them.
