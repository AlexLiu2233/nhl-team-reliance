"""
Load, transform, then check, in one command.

Extract is left out on purpose: it calls the live NHL API and takes about a
minute, so it is run by itself (python -m elt.extract) when new data is wanted.
"""

import logging
import os
import sys
from pathlib import Path

from elt.checks import run_checks
from elt.db import connect
from elt.load import load
from elt.transform import transform

logger = logging.getLogger("nhl_pipeline")


def main() -> int:
    logging.basicConfig(level=os.getenv("LOG_LEVEL", "INFO").upper())
    csv_path = Path(os.getenv("OUTPUT_CSV_PATH", "./data/extracted/extracted.csv"))
    with connect() as conn:
        logger.info("Loaded %d rows", load(conn, csv_path))
        logger.info("Transformed: %s", ", ".join(transform(conn)))
        failed = {name: rows for name, rows in run_checks(conn).items() if rows}
    for name, rows in failed.items():
        logger.error("Check failed: %s (%d rows)", name, len(rows))
    if not failed:
        logger.info("All checks passed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
