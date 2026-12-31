"""
NHL web API -> CSV, one season (EXTRACT ONLY)

One request per team returns that team's skaters with the stats they earned
on that team, so a traded player's split needs no extra work. Height, weight
and birth details come from the team's roster, and from a per-player lookup
for anyone no longer on it.
"""

import logging
import os
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import pandas as pd
import requests

logger = logging.getLogger("nhl_extract")

WEB_URL = "https://api-web.nhle.com/v1"
STATS_URL = "https://api.nhle.com/stats/rest/en"
SOURCE = "api-web.nhle.com"
DATASET = "club_stats_skaters"
REGULAR_SEASON = 2

COLUMNS = [
    "season_id", "team_id", "team_name", "player_id", "player_name", "position",
    "games_played", "goals", "assists", "points", "pim", "plus_minus",
    "birth_date", "birth_city", "height", "weight", "source", "dataset",
]

TEAMS = {
    "ANA": "Anaheim Ducks", "BOS": "Boston Bruins", "BUF": "Buffalo Sabres",
    "CAR": "Carolina Hurricanes", "CBJ": "Columbus Blue Jackets", "CGY": "Calgary Flames",
    "CHI": "Chicago Blackhawks", "COL": "Colorado Avalanche", "DAL": "Dallas Stars",
    "DET": "Detroit Red Wings", "EDM": "Edmonton Oilers", "FLA": "Florida Panthers",
    "LAK": "Los Angeles Kings", "MIN": "Minnesota Wild", "MTL": "Montreal Canadiens",
    "NJD": "New Jersey Devils", "NSH": "Nashville Predators", "NYI": "New York Islanders",
    "NYR": "New York Rangers", "OTT": "Ottawa Senators", "PHI": "Philadelphia Flyers",
    "PIT": "Pittsburgh Penguins", "SEA": "Seattle Kraken", "SJS": "San Jose Sharks",
    "STL": "St. Louis Blues", "TBL": "Tampa Bay Lightning", "TOR": "Toronto Maple Leafs",
    "UTA": "Utah Mammoth", "VAN": "Vancouver Canucks", "VGK": "Vegas Golden Knights",
    "WPG": "Winnipeg Jets", "WSH": "Washington Capitals",
}


class HttpClient:
    """GET JSON politely: a pause between requests, and a backoff on HTTP 429."""

    def __init__(self, timeout: int = 15, min_interval: float = 0.35):
        self.session = requests.Session()
        self.session.headers.update(
            {"User-Agent": "nhl-team-reliance/1.0 (data engineering project)", "Accept": "application/json"}
        )
        self.timeout = timeout
        self.min_interval = min_interval  # about three requests a second
        self._last_request = 0.0

    def get_json(self, url: str, params: dict[str, Any] | None = None, retries: int = 7) -> dict:
        for attempt in range(retries):
            wait = self.min_interval - (time.time() - self._last_request)
            if wait > 0:
                time.sleep(wait)
            self._last_request = time.time()
            resp = self.session.get(url, params=params or {}, timeout=self.timeout)
            if resp.status_code == 429:
                pause = 2.0 * 2**attempt
                logger.warning("Rate limited; retrying in %.0fs (%d/%d)", pause, attempt + 1, retries)
                time.sleep(pause)
                continue
            resp.raise_for_status()
            return resp.json()
        resp.raise_for_status()
        return {}


def name(value) -> str | None:
    """The web API wraps names as {"default": "..."}."""
    return value.get("default") if isinstance(value, dict) else value


def stat_rows(http: HttpClient, season_id: int, teams: dict[str, str]) -> list[dict]:
    rows = []
    for team_id, team_name in teams.items():
        try:
            payload = http.get_json(f"{WEB_URL}/club-stats/{team_id}/{season_id}/{REGULAR_SEASON}")
        except requests.HTTPError as e:
            # Only a team that did not exist that season (404) may be skipped. Any
            # other failure stops the run: a page missing a team would look complete.
            if e.response is None or e.response.status_code != 404:
                raise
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
        except requests.HTTPError as e:
            logger.warning("No roster for %s in %s (%s)", team_id, season_id, e)
            continue
        for group in ("forwards", "defensemen"):
            for person in roster.get(group, []):
                bios[person["id"]] = bio_from(person)
    return bios


def build_season_df(http: HttpClient, season_id: int, teams: dict[str, str] | None = None) -> pd.DataFrame:
    teams = teams or TEAMS
    rows = stat_rows(http, season_id, teams)
    if not rows:
        raise RuntimeError(f"No skater rows came back for season {season_id}")
    bios = roster_bios(http, season_id, teams)
    missing = sorted({r["player_id"] for r in rows} - set(bios))
    logger.info("Looking up %d players who are on no current roster", len(missing))
    for player_id in missing:
        try:
            bios[player_id] = bio_from(http.get_json(f"{WEB_URL}/player/{player_id}/landing"))
        except requests.HTTPError as e:
            logger.warning("No bio for player %s (%s)", player_id, e)
            bios[player_id] = {}
    for r in rows:
        r.update(bios.get(r["player_id"], {}))
        r["source"] = SOURCE
        r["dataset"] = DATASET
    df = pd.DataFrame(rows).reindex(columns=COLUMNS)
    for col in ("height", "weight"):
        df[col] = pd.to_numeric(df[col], errors="coerce").round(0).astype("Int64")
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
