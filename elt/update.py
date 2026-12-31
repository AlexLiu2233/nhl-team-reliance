"""
The daily update: fetch what changed, rebuild everything, rewrite the page.

    python -m elt.update

Seasons covered: the one being played now (if it has started), and the two
finished ones before it. A finished season is fetched once and kept as a CSV;
the season in progress is fetched again on every run.
"""

import logging
import os
import sys
from datetime import datetime, timezone

from elt.checks import run_checks
from elt.db import connect
from elt.extract import HttpClient
from elt.extract_web import STATS_URL, extract_season, season_csv_path
from elt.load import load, load_seasons
from elt.report import build
from elt.transform import transform

logger = logging.getLogger("nhl_update")

SEASONS_TO_KEEP = 3


def season_calendar(http: HttpClient) -> list[dict]:
    """Every season the league lists, as {id, start, end} with aware datetimes."""
    out = []
    for s in http.get_json(f"{STATS_URL}/season").get("data", []):
        if not (s.get("startDate") and s.get("regularSeasonEndDate")):
            continue
        out.append(
            {
                "id": s["id"],
                "start": datetime.fromisoformat(s["startDate"]).replace(tzinfo=timezone.utc),
                "end": datetime.fromisoformat(s["regularSeasonEndDate"]).replace(tzinfo=timezone.utc),
            }
        )
    return sorted(out, key=lambda s: s["id"])


def seasons_to_cover(calendar: list[dict], now: datetime, keep: int = SEASONS_TO_KEEP) -> list[dict]:
    """The newest `keep` seasons that have started, each marked complete or not."""
    started = [s for s in calendar if s["start"] <= now]
    return [{**s, "complete": s["end"] < now} for s in started[-keep:]]


def run() -> tuple[int, str]:
    """Do one update. Returns (exit code, one line saying what happened)."""
    http = HttpClient()
    now = datetime.now(timezone.utc)
    seasons = seasons_to_cover(season_calendar(http), now)
    if not seasons:
        return 1, "The league's season list named no season that has started"

    for s in seasons:
        path = season_csv_path(s["id"])
        if s["complete"] and path.exists():
            logger.info("Season %s is finished and already on disk", s["id"])
        else:
            logger.info("Fetching season %s (%s)", s["id"], "finished" if s["complete"] else "in progress")
            extract_season(s["id"], http)

    with connect() as conn:
        load_seasons(conn, [(s["id"], s["start"].date(), s["end"].date()) for s in seasons])
        for s in seasons:
            logger.info("Loaded %d rows for season %s", load(conn, season_csv_path(s["id"])), s["id"])
        transform(conn)
        failed = {name: rows for name, rows in run_checks(conn).items() if rows}
        for name, rows in failed.items():
            logger.error("Check failed: %s (%d rows), e.g. %s", name, len(rows), rows[:3])
        if failed:
            # A page built on numbers that failed their checks is worse than a stale one.
            return 1, "Page not rebuilt: failed checks: " + ", ".join(sorted(failed))
        path = build(conn)
    live = [s["id"] for s in seasons if not s["complete"]]
    return 0, f"Wrote {path.name} from {len(seasons)} seasons" + (f"; {live[0]} is in progress" if live else "")


def main() -> int:
    logging.basicConfig(level=os.getenv("LOG_LEVEL", "INFO").upper())
    code, message = run()
    (logger.error if code else logger.info)(message)
    return code


if __name__ == "__main__":
    sys.exit(main())
