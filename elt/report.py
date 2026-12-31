"""
Postgres -> one self-contained web page (REPORT ONLY)

Runs sql/queries/team_reliance.sql and writes the result into site/index.html.
The page has no server and no build step: open the file in a browser.
"""

import json
import logging
import os
from datetime import date
from pathlib import Path

import psycopg

from elt.db import connect
from elt.transform import run_query

logger = logging.getLogger("nhl_report")

TEMPLATE = Path(__file__).resolve().parent / "report_template.html"
DEFAULT_OUT = Path(__file__).resolve().parent.parent / "site" / "index.html"


def season_label(season_id: int) -> str:
    """20242025 -> '2024-25'."""
    s = str(season_id)
    return f"{s[:4]}-{s[6:]}"


def collect(conn: psycopg.Connection, today: date | None = None) -> dict:
    """Every season loaded, newest first, each with its teams ranked."""
    today = today or date.today()
    cols, rows = run_query(conn, "team_reliance")
    calendar = dict(conn.execute("SELECT season_id, regular_season_end FROM seasons").fetchall())
    stat_lines = dict(
        conn.execute("SELECT season_id, COUNT(*) FROM player_team_seasons GROUP BY season_id").fetchall()
    )
    seasons: dict[int, dict] = {}
    for row in rows:
        team = dict(zip(cols, row))
        season_id = team.pop("season_id")
        # Postgres NUMERIC arrives as Decimal, which JSON cannot carry.
        team["top_player_share"] = float(team["top_player_share"])
        team["top_three_share"] = float(team["top_three_share"])
        end = calendar.get(season_id)
        seasons.setdefault(
            season_id,
            {
                "id": season_id,
                "label": season_label(season_id),
                # A season missing from the calendar is treated as finished.
                "complete": end is None or end < today,
                "stat_lines": stat_lines.get(season_id, 0),
                "teams": [],
            },
        )["teams"].append(team)
    return {"built": today.isoformat(), "seasons": list(seasons.values())}


def render(data: dict) -> str:
    payload = json.dumps(data, ensure_ascii=False)
    # "</" inside a <script> block could end it early; this keeps a name from doing that.
    payload = payload.replace("</", "<\\/")
    return TEMPLATE.read_text(encoding="utf-8").replace("__DATA__", payload)


def build(conn: psycopg.Connection, out_path: Path = DEFAULT_OUT) -> Path:
    out_path.parent.mkdir(parents=True, exist_ok=True)
    # Written beside the page and then swapped in, so a reader (or the local
    # server) never sees a half-written file.
    tmp = out_path.with_name(out_path.name + ".tmp")
    tmp.write_text(render(collect(conn)), encoding="utf-8", newline="\n")
    os.replace(tmp, out_path)
    return out_path


def main():
    logging.basicConfig(level=os.getenv("LOG_LEVEL", "INFO").upper())
    with connect() as conn:
        path = build(conn)
    logger.info("Wrote %s", path)


if __name__ == "__main__":
    main()
