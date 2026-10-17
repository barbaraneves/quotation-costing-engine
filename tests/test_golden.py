"""A golden file for the whole costed output.

The unit tests each pin one behaviour. This pins all of them at once: cost the
fixture trip, compare the entire JSON to a checked-in copy, and fail on any
difference. A change in wording, a shifted confidence, a total that moves by a
cent all show up as a diff rather than slipping through.

To accept a deliberate change:

    UPDATE_GOLDEN=1 pytest tests/test_golden.py
"""

from __future__ import annotations

import json
import os
from pathlib import Path

from src.costing.engine import cost

GOLDEN = Path(__file__).parent / "golden" / "fixture-quotation.json"


def test_the_costed_output_matches_the_golden_file(bundle, documents):
    produced = cost(bundle, documents).to_json_dict()

    if os.getenv("UPDATE_GOLDEN"):
        GOLDEN.parent.mkdir(parents=True, exist_ok=True)
        GOLDEN.write_text(json.dumps(produced, indent=2) + "\n", encoding="utf-8")

    expected = json.loads(GOLDEN.read_text(encoding="utf-8"))
    assert produced == expected, (
        "The costed output changed. Read the diff before accepting it, then run "
        "UPDATE_GOLDEN=1 pytest tests/test_golden.py"
    )
