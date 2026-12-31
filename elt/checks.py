"""
Data checks, written as SQL (CHECK ONLY)

Each file in sql/checks selects the rows that break one rule, so a check
passes when its query returns nothing.
"""

import logging
import os
import sys

import psycopg

from elt.db import SQL_DIR, connect

logger = logging.getLogger("nhl_checks")


def run_checks(conn: psycopg.Connection) -> dict[str, list[tuple]]:
    """Return {check name: offending rows}; an empty list means it passed."""
    results = {}
    for path in sorted((SQL_DIR / "checks").glob("*.sql")):
        results[path.stem] = conn.execute(path.read_text(encoding="utf-8")).fetchall()
    return results


def main() -> int:
    logging.basicConfig(level=os.getenv("LOG_LEVEL", "INFO").upper())
    with connect() as conn:
        results = run_checks(conn)
    failed = 0
    for name, rows in results.items():
        if rows:
            failed += 1
            logger.error("FAIL %s: %d row(s), e.g. %s", name, len(rows), rows[:3])
        else:
            logger.info("ok   %s", name)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
