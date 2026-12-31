"""
Postgres -> one self-contained web page (REPORT ONLY)

Runs sql/queries/team_reliance.sql and writes the result into site/index.html.
The page has no server and no build step: open the file in a browser.
"""

import json
import logging
import os
from datetime import date, datetime, timezone
from pathlib import Path

import psycopg

from elt.checks import run_checks
from elt.db import SQL_DIR, connect
from elt.extract import REGULAR_SEASON, WEB_URL
from elt.transform import run_query

logger = logging.getLogger("nhl_report")

TEMPLATE = Path(__file__).resolve().parent / "report_template.html"
DEFAULT_OUT = Path(__file__).resolve().parent.parent / "site" / "index.html"


def season_label(season_id: int) -> str:
    """20242025 -> '2024-25'."""
    s = str(season_id)
    return f"{s[:4]}-{s[6:]}"


def leading_comment(sql_path: Path) -> str:
    """The comment at the top of a .sql file, as one line of plain text."""
    lines = []
    for line in sql_path.read_text(encoding="utf-8").splitlines():
        if not line.startswith("--"):
            break
        lines.append(line.lstrip("-").strip())
    return " ".join(lines)


def build_log(conn: psycopg.Connection) -> dict:
    """What each step of the pipeline produced, for the page's build log."""
    tables = {
        t: conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
        for t in ("raw_skater_season", "teams", "players", "player_team_seasons")
    }
    failed = run_checks(conn)
    checks = [
        {"name": name, "rule": leading_comment(SQL_DIR / "checks" / f"{name}.sql"), "failed": len(rows)}
        for name, rows in failed.items()
    ]
    query = SQL_DIR / "queries" / "team_reliance.sql"
    return {
        "built_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "tables": tables,
        "checks": checks,
        "query": {"file": f"sql/queries/{query.name}", "sql": query.read_text(encoding="utf-8")},
    }


def collect(conn: psycopg.Connection, today: date | None = None) -> dict:
    """Every season loaded, newest first, each with its teams ranked.

    Each team also carries the skater rows its figures were worked out from,
    so the page can show the working and recompute it.
    """
    today = today or date.today()
    raw = {
        season_id: {"raw_rows": n, "loaded_at": loaded_at.isoformat(timespec="seconds"), "source": source, "dataset": dataset}
        for season_id, n, loaded_at, source, dataset in conn.execute(
            "SELECT season_id, COUNT(*), MAX(loaded_at), MIN(source), MIN(dataset) FROM raw_skater_season GROUP BY season_id"
        ).fetchall()
    }
    skaters: dict[tuple[int, str], list] = {}
    for season_id, team_id, *line in run_query(conn, "team_skaters")[1]:
        # [name, position, games, goals, assists, points], best scorer first
        skaters.setdefault((season_id, team_id), []).append(line)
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
        team["skaters"] = skaters.get((season_id, team["team_id"]), [])
        end = calendar.get(season_id)
        seasons.setdefault(
            season_id,
            {
                "id": season_id,
                "label": season_label(season_id),
                # A season missing from the calendar is treated as finished.
                "complete": end is None or end < today,
                "stat_lines": stat_lines.get(season_id, 0),
                **raw.get(season_id, {}),
                # Where one team's raw rows can be read; the page fills in {team}.
                "source_url": f"{WEB_URL}/club-stats/{{team}}/{season_id}/{REGULAR_SEASON}",
                "teams": [],
            },
        )["teams"].append(team)
    return {"built": today.isoformat(), "seasons": list(seasons.values()), "log": build_log(conn)}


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
