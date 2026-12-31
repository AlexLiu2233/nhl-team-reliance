"""
raw_skater_season -> teams, players, player_team_seasons (TRANSFORM ONLY)

Every step is a .sql file in sql/transform, run in file-name order. The
Python here only runs them; the logic is in the SQL.
"""

import logging
import os
import sys

import psycopg

from elt.db import SQL_DIR, connect, run_sql_file

logger = logging.getLogger("nhl_transform")


def transform(conn: psycopg.Connection) -> list[str]:
    ran = []
    for path in sorted((SQL_DIR / "transform").glob("*.sql")):
        run_sql_file(conn, path)
        ran.append(path.name)
    conn.commit()
    return ran


def run_query(conn: psycopg.Connection, name: str):
    """Run one of the report queries in sql/queries and return (columns, rows)."""
    path = SQL_DIR / "queries" / f"{name}.sql"
    cur = conn.execute(path.read_text(encoding="utf-8"))
    return [d.name for d in cur.description], cur.fetchall()


def main():
    logging.basicConfig(level=os.getenv("LOG_LEVEL", "INFO").upper())
    with connect() as conn:
        for name in transform(conn):
            logger.info("Ran %s", name)
        if len(sys.argv) > 1:
            cols, rows = run_query(conn, sys.argv[1])
            print(" | ".join(cols))
            for row in rows[:20]:
                print(" | ".join(str(v) for v in row))


if __name__ == "__main__":
    main()
