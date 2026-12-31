"""
NHL web API -> CSV, one season (EXTRACT ONLY)

extract.py reads api.nhle.com/stats/rest, which on 2026-12-30 answered every
season-filtered request with 400 "Unsupported request (SEASON)". This module
reads the NHL's other public service, api-web.nhle.com, and writes the same
columns, so load and transform do not change.

One request per team returns that team's skaters with the stats they earned
on that team, so a traded player's split needs no extra work. Height, weight
and birth details come from the team's roster, and from a per-player lookup
for anyone no longer on it.
"""

import logging
import os
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

from elt.extract import HttpClient, NhlExtractService

logger = logging.getLogger("nhl_extract_web")

WEB_URL = "https://api-web.nhle.com/v1"
STATS_URL = "https://api.nhle.com/stats/rest/en"
SOURCE = "api-web.nhle.com"
DATASET = "club_stats_skaters"
REGULAR_SEASON = 2


def name(value) -> str | None:
    """The web API wraps names as {"default": "..."}."""
    return value.get("default") if isinstance(value, dict) else value


def latest_complete_season(http: HttpClient, today: datetime | None = None) -> int:
    """The newest season whose regular season has already ended."""
    today = today or datetime.now(timezone.utc)
    seasons = http.get_json(f"{STATS_URL}/season").get("data", [])
    done = [
        s["id"]
        for s in seasons
        if s.get("regularSeasonEndDate")
        and datetime.fromisoformat(s["regularSeasonEndDate"]).replace(tzinfo=timezone.utc) < today
    ]
    if not done:
        raise RuntimeError("The season list named no finished regular season")
    return max(done)


def stat_rows(http: HttpClient, season_id: int, teams: dict[str, str]) -> list[dict]:
    rows = []
    for team_id, team_name in teams.items():
        try:
            payload = http.get_json(f"{WEB_URL}/club-stats/{team_id}/{season_id}/{REGULAR_SEASON}")
        except Exception as e:  # a team that did not exist that season answers 404
            logger.warning("No club stats for %s in %s (%s)", team_id, season_id, e)
            continue
        for s in payload.get("skaters", []):
            rows.append(
                {
                    "season_id": season_id,
                    "team_id": team_id,
                    "team_name": team_name,
                    "player_id": s["playerId"],
                    "player_name": f"{name(s['firstName'])} {name(s['lastName'])}",
                    "position": s["positionCode"],
                    "games_played": s["gamesPlayed"],
                    "goals": s["goals"],
                    "assists": s["assists"],
                    "points": s["points"],
                    "pim": s["penaltyMinutes"],
                    "plus_minus": s["plusMinus"],
                }
            )
    return rows


def bio_from(person: dict) -> dict:
    return {
        "birth_date": person.get("birthDate"),
        "birth_city": name(person.get("birthCity")),
        "height": person.get("heightInInches"),
        "weight": person.get("weightInPounds"),
    }


def roster_bios(http: HttpClient, season_id: int, teams: dict[str, str]) -> dict[int, dict]:
    bios = {}
    for team_id in teams:
        try:
            roster = http.get_json(f"{WEB_URL}/roster/{team_id}/{season_id}")
        except Exception as e:
            logger.warning("No roster for %s in %s (%s)", team_id, season_id, e)
            continue
        for group in ("forwards", "defensemen"):
            for person in roster.get(group, []):
                bios[person["id"]] = bio_from(person)
    return bios


def player_bio(http: HttpClient, player_id: int) -> dict:
    return bio_from(http.get_json(f"{WEB_URL}/player/{player_id}/landing"))


def build_season_df(http: HttpClient, season_id: int, teams: dict[str, str] | None = None) -> pd.DataFrame:
    teams = teams or NhlExtractService.TEAM_ABBREV_TO_NAME
    rows = stat_rows(http, season_id, teams)
    if not rows:
        raise RuntimeError(f"No skater rows came back for season {season_id}")
    bios = roster_bios(http, season_id, teams)
    missing = sorted({r["player_id"] for r in rows} - set(bios))
    logger.info("Looking up %d players who are on no current roster", len(missing))
    for player_id in missing:
        try:
            bios[player_id] = player_bio(http, player_id)
        except Exception as e:
            logger.warning("No bio for player %s (%s)", player_id, e)
            bios[player_id] = {}
    for r in rows:
        r.update(bios.get(r["player_id"], {}))
        r["source"] = SOURCE
        r["dataset"] = DATASET
    df = pd.DataFrame(rows)
    for col in NhlExtractService.TARGET_COLUMNS:
        if col not in df.columns:
            df[col] = None
    for col in ("height", "weight"):
        df[col] = pd.to_numeric(df[col], errors="coerce").round(0).astype("Int64")
    df = df[NhlExtractService.TARGET_COLUMNS]
    return df.drop_duplicates(subset=["season_id", "team_id", "player_id"])


def season_csv_path(season_id: int) -> Path:
    return Path(os.getenv("NHL_DATA_DIR", "./data/extracted")) / f"skaters_{season_id}.csv"


def extract_season(season_id: int, http: HttpClient | None = None) -> Path:
    http = http or HttpClient()
    df = build_season_df(http, season_id)
    path = season_csv_path(season_id)
    path.parent.mkdir(parents=True, exist_ok=True)
    df.to_csv(path, index=False)
    logger.info("Wrote %d rows to %s", len(df), path)
    return path


def main():
    logging.basicConfig(level=os.getenv("LOG_LEVEL", "INFO").upper())
    http = HttpClient()
    season_id = int(os.getenv("NHL_SEASON_ID") or latest_complete_season(http))
    extract_season(season_id, http)


if __name__ == "__main__":
    main()
