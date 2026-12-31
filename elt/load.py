"""
CSV -> Postgres (LOAD ONLY)

Reads a CSV an extract step wrote and loads it into raw_skater_season.
Each season in the file replaces that season in the table, so running it
twice leaves the same rows, and a row the source has since dropped goes too.
"""

import csv
import logging
import os
from pathlib import Path

import psycopg

from elt.db import SQL_DIR, connect, run_sql_file

logger = logging.getLogger("nhl_load")

COLUMNS = [
    "season_id", "team_id", "team_name", "player_id", "player_name", "position",
    "games_played", "goals", "assists", "points", "pim", "plus_minus",
    "birth_date", "birth_city", "height", "weight", "source", "dataset",
]
KEY = ["season_id", "team_id", "player_id"]

UPSERT = """
INSERT INTO raw_skater_season ({cols})
VALUES ({placeholders})
ON CONFLICT (season_id, team_id, player_id) DO UPDATE SET
    {updates},
    loaded_at = now()
""".format(
    cols=", ".join(COLUMNS),
    placeholders=", ".join(["%s"] * len(COLUMNS)),
    updates=",\n    ".join(f"{c} = EXCLUDED.{c}" for c in COLUMNS if c not in KEY),
)


def read_rows(csv_path: Path) -> list[tuple]:
    with csv_path.open(newline="", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        missing = [c for c in COLUMNS if c not in (reader.fieldnames or [])]
        if missing:
            raise ValueError(f"CSV is missing columns: {missing}")
        # An empty CSV cell becomes NULL; Postgres casts the rest by column type.
        return [tuple(row[c] or None for c in COLUMNS) for row in reader]


def load(conn: psycopg.Connection, csv_path: Path) -> int:
    rows = read_rows(csv_path)
    run_sql_file(conn, SQL_DIR / "schema.sql")
    seasons = sorted({int(r[0]) for r in rows})
    with conn.cursor() as cur:
        cur.execute("DELETE FROM raw_skater_season WHERE season_id = ANY(%s)", (seasons,))
        cur.executemany(UPSERT, rows)
    conn.commit()
    return len(rows)


def load_seasons(conn: psycopg.Connection, seasons: list[tuple[int, str, str]]) -> int:
    """Upsert (season_id, start_date, regular_season_end) rows."""
    run_sql_file(conn, SQL_DIR / "schema.sql")
    with conn.cursor() as cur:
        cur.executemany(
            """
            INSERT INTO seasons (season_id, start_date, regular_season_end)
            VALUES (%s, %s, %s)
            ON CONFLICT (season_id) DO UPDATE SET
                start_date = EXCLUDED.start_date,
                regular_season_end = EXCLUDED.regular_season_end
            """,
            seasons,
        )
    conn.commit()
    return len(seasons)


def main():
    logging.basicConfig(level=os.getenv("LOG_LEVEL", "INFO").upper())
    csv_path = Path(os.getenv("OUTPUT_CSV_PATH", "./data/extracted/extracted.csv"))
    with connect() as conn:
        n = load(conn, csv_path)
    logger.info("Loaded %d rows into raw_skater_season", n)


if __name__ == "__main__":
    main()
