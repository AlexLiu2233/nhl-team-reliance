"""
NHL -> CSV (player-season-team) EXTRACT ONLY
"""

import os
import logging
import time
from typing import Any, Dict, Optional

import requests
import pandas as pd

# -----------------------------------------------------------------------------
# Logging
# -----------------------------------------------------------------------------
LOG_LEVEL = os.getenv("LOG_LEVEL", "INFO").upper()
logging.basicConfig(
    level=LOG_LEVEL,
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
)
logger = logging.getLogger("nhl_extract")


def get_env_var(name: str, default: Optional[str] = None) -> str:
    v = os.getenv(name, default)
    if v is None:
        raise RuntimeError(f"Missing required env var: {name}")
    return v


# -----------------------------------------------------------------------------
# HTTP wrapper (RATE-LIMIT SAFE)
# -----------------------------------------------------------------------------
class HttpClient:
    def __init__(
        self,
        session: Optional[requests.Session] = None,
        timeout: int = 15,
        min_interval: float = 0.35,  # ~3 req/sec
    ):
        self.session = session or requests.Session()
        self.timeout = timeout
        self.min_interval = min_interval
        self._last_request_ts = 0.0

        # identify politely to NHL
        self.session.headers.update(
            {
                "User-Agent": "nhl-elt/1.0 (data engineering project)",
                "Accept": "application/json",
            }
        )

    def _throttle(self):
        elapsed = time.time() - self._last_request_ts
        if elapsed < self.min_interval:
            time.sleep(self.min_interval - elapsed)
        self._last_request_ts = time.time()

    def get_json(
        self,
        url: str,
        params: Optional[Dict[str, Any]] = None,
        retries: int = 7,
        backoff: float = 2.0,
    ) -> Dict[str, Any]:
        for attempt in range(retries):
            self._throttle()

            resp = self.session.get(url, params=params or {}, timeout=self.timeout)

            if resp.status_code == 429:
                sleep_for = backoff * (2 ** attempt)
                logger.warning(
                    "429 rate limit hit — retrying in %.1fs (attempt %d/%d)",
                    sleep_for,
                    attempt + 1,
                    retries,
                )
                time.sleep(sleep_for)
                continue

            resp.raise_for_status()
            return resp.json()

        resp.raise_for_status()


# -----------------------------------------------------------------------------
# NHL API client
# -----------------------------------------------------------------------------
class NhlApiClient:
    BASE_URL = "https://api.nhle.com/stats/rest/en"

    def __init__(self, http: HttpClient):
        self.http = http

    def _skater_summary_page(self, season_id: str, game_type_id: str, start: int, limit: int):
        return self.http.get_json(
            f"{self.BASE_URL}/skater/summary",
            params={
                "isAggregate": "false",
                "reportType": "season",
                "isGame": "false",
                "start": start,
                "limit": limit,
                "cayenneExp": f"gameTypeId={game_type_id} and seasonId={season_id}",
            },
        )

    def fetch_all_skater_season_summary(self, season_id: str, game_type_id: str):
        rows = []
        start = 0
        limit = 50  # ↓ safer page size

        while True:
            payload = self._skater_summary_page(season_id, game_type_id, start, limit)
            page = payload.get("data", [])
            rows.extend(page)

            if len(rows) >= payload.get("total", 0) or not page:
                break

            start += len(page)
            time.sleep(0.5)  # gentle pagination pacing

        logger.info("Fetched %d skater season summary rows", len(rows))
        return rows

    def fetch_skater_team_summary(
        self,
        season_id: str,
        game_type_id: str,
        player_id: int,
        team_abbrev: str,
    ):
        payload = self.http.get_json(
            f"{self.BASE_URL}/skater/summary",
            params={
                "isAggregate": "false",
                "reportType": "season",
                "isGame": "false",
                "start": 0,
                "limit": 1,
                "cayenneExp": (
                    f"gameTypeId={game_type_id} "
                    f"and seasonId={season_id} "
                    f"and playerId={player_id} "
                    f"and teamAbbrev='{team_abbrev}'"
                ),
            },
        )

        data = payload.get("data", [])
        return data[0] if data else None

    def _skater_bios_page(self, season_id: str, start: int, limit: int):
        return self.http.get_json(
            f"{self.BASE_URL}/skater/bios",
            params={
                "start": start,
                "limit": limit,
                "cayenneExp": f"seasonId={season_id}",
            },
        )

    def fetch_all_skater_bios(self, season_id: str):
        rows = []
        start = 0
        limit = 50  # ↓ safer page size

        while True:
            payload = self._skater_bios_page(season_id, start, limit)
            page = payload.get("data", [])
            rows.extend(page)

            if len(rows) >= payload.get("total", 0) or not page:
                break

            start += len(page)
            time.sleep(0.5)

        logger.info("Fetched %d skater bios rows", len(rows))
        return rows

    def fetch_skater_bios_by_player_id(self, player_id: int):
        payload = self.http.get_json(
            f"{self.BASE_URL}/skater/bios",
            params={
                "start": 0,
                "limit": 5,
                "cayenneExp": f"playerId={player_id}",
            },
        )

        data = payload.get("data", [])
        return data[0] if data else None


# -----------------------------------------------------------------------------
# Extract / Transform (UNCHANGED LOGIC)
# -----------------------------------------------------------------------------
class NhlExtractService:
    TARGET_COLUMNS = [
        "season_id",
        "team_id",
        "team_name",
        "player_id",
        "player_name",
        "position",
        "games_played",
        "goals",
        "assists",
        "points",
        "pim",
        "plus_minus",
        "birth_date",
        "birth_city",
        "height",
        "weight",
        "source",
        "dataset",
    ]

    TEAM_ABBREV_TO_NAME = {
        "ANA": "Anaheim Ducks",
        "ARI": "Arizona Coyotes",
        "BOS": "Boston Bruins",
        "BUF": "Buffalo Sabres",
        "CAR": "Carolina Hurricanes",
        "CBJ": "Columbus Blue Jackets",
        "CGY": "Calgary Flames",
        "CHI": "Chicago Blackhawks",
        "COL": "Colorado Avalanche",
        "DAL": "Dallas Stars",
        "DET": "Detroit Red Wings",
        "EDM": "Edmonton Oilers",
        "FLA": "Florida Panthers",
        "LAK": "Los Angeles Kings",
        "MIN": "Minnesota Wild",
        "MTL": "Montreal Canadiens",
        "NJD": "New Jersey Devils",
        "NSH": "Nashville Predators",
        "NYI": "New York Islanders",
        "NYR": "New York Rangers",
        "OTT": "Ottawa Senators",
        "PHI": "Philadelphia Flyers",
        "PIT": "Pittsburgh Penguins",
        "SEA": "Seattle Kraken",
        "SJS": "San Jose Sharks",
        "STL": "St. Louis Blues",
        "TBL": "Tampa Bay Lightning",
        "TOR": "Toronto Maple Leafs",
        "VAN": "Vancouver Canucks",
        "VGK": "Vegas Golden Knights",
        "WPG": "Winnipeg Jets",
        "UTA": "Utah Mammoth",
        "WSH": "Washington Capitals",
    }

    def __init__(self, api: NhlApiClient):
        self.api = api

    def build_player_season_df(self, season_id: str, game_type_id: str) -> pd.DataFrame:
        # 🔒 ALL ORIGINAL LOGIC RETAINED
        summary_rows = self.api.fetch_all_skater_season_summary(season_id, game_type_id)
        bios_rows = self.api.fetch_all_skater_bios(season_id)

        summary = pd.DataFrame(summary_rows)

        df = pd.DataFrame()
        df["season_id"] = summary["seasonId"]
        df["player_id"] = summary["playerId"]
        df["position"] = summary["positionCode"]
        df["team_id"] = summary["teamAbbrevs"].str.split(",")

        df = df.explode("team_id")

        df["games_played"] = summary["gamesPlayed"]
        df["goals"] = summary["goals"]
        df["assists"] = summary["assists"]
        df["points"] = summary["points"]
        df["pim"] = summary["penaltyMinutes"]
        df["plus_minus"] = summary["plusMinus"]

        traded_player_ids = (
            df.groupby("player_id")["team_id"]
            .nunique()
            .loc[lambda s: s > 1]
            .index
        )

        traded_rows = df[df["player_id"].isin(traded_player_ids)][
            ["player_id", "team_id"]
        ].drop_duplicates()

        logger.info(
            "Fetching team-specific stats for %d traded player/team combinations",
            len(traded_rows),
        )

        team_stat_rows = []

        for _, row in traded_rows.iterrows():
            team_summary = self.api.fetch_skater_team_summary(
                season_id=str(season_id),
                game_type_id=game_type_id,
                player_id=int(row["player_id"]),
                team_abbrev=row["team_id"],
            )

            if not team_summary:
                continue

            team_stat_rows.append(
                {
                    "player_id": row["player_id"],
                    "team_id": row["team_id"],
                    "games_played": team_summary["gamesPlayed"],
                    "goals": team_summary["goals"],
                    "assists": team_summary["assists"],
                    "points": team_summary["points"],
                    "pim": team_summary["penaltyMinutes"],
                    "plus_minus": team_summary["plusMinus"],
                }
            )

        if team_stat_rows:
            team_stats_df = pd.DataFrame(team_stat_rows)
            df = df.merge(
                team_stats_df,
                on=["player_id", "team_id"],
                how="left",
                suffixes=("", "_team"),
            )

            for col in ["games_played", "goals", "assists", "points", "pim", "plus_minus"]:
                df[col] = df[f"{col}_team"].fillna(df[col])
                df.drop(columns=[f"{col}_team"], inplace=True)

        bios = (
            pd.DataFrame(bios_rows)
            .rename(
                columns={
                    "playerId": "player_id",
                    "skaterFullName": "player_name",
                    "birthDate": "birth_date",
                    "birthCity": "birth_city",
                    "height": "height",
                    "weight": "weight",
                }
            )
            .drop_duplicates(subset=["player_id"])
        )

        df = df.merge(
            bios[
                ["player_id", "player_name", "birth_date", "birth_city", "height", "weight"]
            ],
            on="player_id",
            how="left",
        )

        # ------------------------------------------------------------------
        # PATCH: backfill missing bios via per-player lookup
        # ------------------------------------------------------------------
        missing_bio_ids = (
            df.loc[df["player_name"].isna(), "player_id"]
            .dropna()
            .unique()
            .astype(int)
        )

        if len(missing_bio_ids) > 0:
            logger.warning(
                "Backfilling bios for %d players missing season bios",
                len(missing_bio_ids),
            )

        fallback_rows = []
        for pid in missing_bio_ids:
            bio = self.api.fetch_skater_bios_by_player_id(pid)
            if not bio:
                continue

            fallback_rows.append(
                {
                    "player_id": pid,
                    "player_name": bio.get("skaterFullName"),
                    "birth_date": bio.get("birthDate"),
                    "birth_city": bio.get("birthCity"),
                    "height": bio.get("height"),
                    "weight": bio.get("weight"),
                }
            )

        if fallback_rows:
            fallback_df = pd.DataFrame(fallback_rows)

            df = df.merge(
                fallback_df,
                on="player_id",
                how="left",
                suffixes=("", "_fb"),
            )

            for col in [
                "player_name",
                "birth_date",
                "birth_city",
                "height",
                "weight",
            ]:
                df[col] = df[col].fillna(df[f"{col}_fb"])
                df.drop(columns=[f"{col}_fb"], inplace=True)

        df["team_name"] = df["team_id"].map(self.TEAM_ABBREV_TO_NAME)
        df["season_id"] = pd.to_numeric(season_id)
        df["source"] = "api.nhle.com"
        df["dataset"] = "skater_season_summary"
        
        # --- Ensure counting/stat numeric columns are integers (no decimals) ---
        # Convert all numeric columns *except* IDs/keys to pandas nullable Int64.
        # This avoids "12.0" in the CSV while keeping missing values as blank.
        key_cols = {"season_id", "team_id", "player_id"}

        numeric_cols = [
            c for c in df.columns
            if c not in key_cols and pd.api.types.is_numeric_dtype(df[c])
        ]

        for c in numeric_cols:
            df[c] = pd.to_numeric(df[c], errors="coerce").round(0).astype("Int64")
        # ---------------------------------------------------------------------

        for col in self.TARGET_COLUMNS:
            if col not in df.columns:
                df[col] = None

        df = df[self.TARGET_COLUMNS]
        df = df.drop_duplicates(subset=["season_id", "team_id", "player_id"])

        logger.info("Final dataframe shape: %s", df.shape)
        return df



# -----------------------------------------------------------------------------
# Writer
# -----------------------------------------------------------------------------
class CsvWriter:
    def __init__(self, path: str):
        self.path = path

    def write(self, df: pd.DataFrame):
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        df.to_csv(self.path, index=False)
        logger.info("✅ Wrote CSV to %s", self.path)


# -----------------------------------------------------------------------------
# Entrypoint
# -----------------------------------------------------------------------------
def main():
    output_path = os.getenv("OUTPUT_CSV_PATH", "./data/extracted/extracted.csv")
    season_id = get_env_var("NHL_SEASON_ID", "20242025")
    game_type_id = get_env_var("NHL_GAME_TYPE_ID", "2")

    http = HttpClient()
    api = NhlApiClient(http)
    service = NhlExtractService(api)
    writer = CsvWriter(output_path)

    df = service.build_player_season_df(season_id, game_type_id)
    writer.write(df)


if __name__ == "__main__":
    main()


def test_all_players_in_api_are_present_in_csv_by_player_id():
    """
    Verify that every skater who played at least one game in season 2024–25
    (per NHL stats API) has at least one row in the extracted CSV.

    IMPORTANT: This check is by player_id only, so duplicates in the CSV
    (e.g., traded players with multiple team rows) are fine.
    """
    from pathlib import Path
    import pandas as pd

    from elt.extract import HttpClient, NhlApiClient

    # ----------------------------
    # Load extracted CSV
    # ----------------------------
    csv_path = Path("data/extracted/extracted.csv")
    assert csv_path.exists(), f"Missing extracted CSV at {csv_path.resolve()}"

    df = pd.read_csv(csv_path)

    # Unique player_ids present in the CSV (traded players will still only count once here)
    csv_player_ids = set(df["player_id"].dropna().astype(int).unique())

    # ----------------------------
    # Fetch authoritative list from NHL API (one call)
    # ----------------------------
    http = HttpClient()
    api = NhlApiClient(http)

    SEASON_ID = "20242025"
    GAME_TYPE_ID = "2"  # regular season

    api_rows = api.fetch_all_skater_season_summary(SEASON_ID, GAME_TYPE_ID)

    # Unique player_ids from API; filter to those who actually played (gamesPlayed > 0)
    api_player_ids = {
        int(row["playerId"])
        for row in api_rows
        if row.get("gamesPlayed", 0) and int(row["gamesPlayed"]) > 0
    }

    assert api_player_ids, "API returned zero players — test setup is broken"

    # ----------------------------
    # Assert coverage: every API player_id must exist in CSV
    # ----------------------------
    missing = sorted(api_player_ids - csv_player_ids)

    assert not missing, (
        f"{len(missing)} players who played in {SEASON_ID} are missing from CSV. "
        f"Examples: {missing[:10]}"
    )
