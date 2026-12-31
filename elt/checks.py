"""
Data checks, written as SQL (CHECK ONLY)

Each file in sql/checks selects the rows that break one rule, so a check
passes when its query returns nothing.
"""

import psycopg

from elt.db import SQL_DIR

def run_checks(conn: psycopg.Connection) -> dict[str, list[tuple]]:
    """Return {check name: offending rows}; an empty list means it passed."""
    results = {}
    for path in sorted((SQL_DIR / "checks").glob("*.sql")):
        results[path.stem] = conn.execute(path.read_text(encoding="utf-8")).fetchall()
    return results
