"""Run the pipeline over a folder and write the costed quotation to a file.

    python -m src.run_cli [folder] [--out FILE] [--refresh] [--offline] [--snapshot FILE]

The default path runs the API's graph. The snapshot path validates saved records
against their sources and runs costing without classification or model extraction.
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
from pathlib import Path

from . import config, graph, snapshot

logger = logging.getLogger(__name__)


def main(argv: list[str] | None = None) -> int:
    """Run the pipeline from the command line.

    Args:
        argv: Arguments, defaulting to sys.argv.

    Returns:
        0 on success, 1 if validation failed.
    """
    parser = argparse.ArgumentParser(description="Cost an operational quotation.")
    parser.add_argument(
        "folder", nargs="?", default=str(config.DOCUMENTS_DIR), help="Folder of input documents."
    )
    parser.add_argument(
        "--out", default=str(config.OUTPUT_DIR / "costed-quotation.json"), help="Where to write."
    )
    parser.add_argument("--refresh", action="store_true", help="Ignore the extraction cache.")
    parser.add_argument("--offline", action="store_true", help="Never call the model.")
    parser.add_argument("--snapshot", type=Path,
                        help="Cost saved records against their source files; never use a model or cache.")
    args = parser.parse_args(argv)
    if args.snapshot and args.refresh:
        parser.error("--snapshot cannot be combined with --refresh")

    try:
        if args.snapshot:
            state = snapshot.run(args.snapshot, Path(args.folder))
        else:
            state = graph.run(
                folder=Path(args.folder), use_cache=not args.refresh, allow_llm=not args.offline
            )
    except (RuntimeError, ValueError, OSError) as error:
        logger.error("%s", error)
        return 1
    if state.quotation is None:
        logger.error("No quotation was produced.")
        return 1

    report = state.report or {}
    if not report.get("ok", True):
        logger.error("Validation failed. No output was written.")
        return 1

    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(state.quotation.to_json_dict(), indent=2), encoding="utf-8")

    totals = state.quotation.totals
    logger.info("Wrote %s", out)
    logger.info(
        "%d lines, %d need review, %d unpriced",
        len(state.quotation.lines),
        len(state.quotation.needs_review),
        totals.unpriced_lines if totals else 0,
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
