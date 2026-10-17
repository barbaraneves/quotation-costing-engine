"""Write the OpenAPI schema to api/openapi.json.

    python -m src.export_openapi

The schema is the only client artefact. Postman, Insomnia and Hoppscotch import
it, so collection names, request names and response documentation stay in code.
"""

from __future__ import annotations

import json

from . import config
from .main import app


def main() -> None:
    """Write the schema, formatted so its diffs are readable."""
    target = config.ROOT / "api" / "openapi.json"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(app.openapi(), indent=2) + "\n", encoding="utf-8")
    print(f"Wrote {target}")


if __name__ == "__main__":
    main()
