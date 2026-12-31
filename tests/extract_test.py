import os
import pandas as pd
import pytest
from pathlib import Path

from elt.extract import (
    NhlExtractService,
    CsvWriter,
)


EXPECTED_COLUMNS = [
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


class FakeApiClient:
    """
    Deterministic fake API client so tests do not call the real NHL API.
    """

    def fetch_all_skater_season_summary(self, season_id, game_type_id):
        return [
            {
                "seasonId": int(season_id),
                "playerId": 8478402,
                "positionCode": "C",
                "teamAbbrevs": "EDM",
                "gamesPlayed": 82,
                "goals": 32,
                "assists": 54,
                "points": 86,
                "penaltyMinutes": 22,
                "plusMinus": 15,
            }
        ]

    def fetch_all_skater_bios(self, season_id):
        return [
            {
                "playerId": 8478402,
                "currentTeamAbbrev": "EDM",
                "currentTeamName": "Edmonton Oilers",
                "skaterFullName": "Connor McDavid",
                "birthDate": "1997-01-13",
                "birthCity": "Richmond Hill",
                "height": "6'1\"",
                "weight": 193,
            }
        ]


def test_extract_creates_csv_with_expected_columns(tmp_path, monkeypatch):
    """
    End-to-end extract test:
    - build dataframe
    - write CSV
    - assert file exists
    - assert column schema matches EXPECTED_COLUMNS exactly
    """

    output_csv = tmp_path / "extracted.csv"

    monkeypatch.setenv("OUTPUT_CSV_PATH", str(output_csv))
    monkeypatch.setenv("NHL_SEASON_ID", "20242025")
    monkeypatch.setenv("NHL_GAME_TYPE_ID", "2")

    api = FakeApiClient()
    service = NhlExtractService(api)
    writer = CsvWriter(str(output_csv))

    df = service.build_player_season_df(
        season_id="20242025",
        game_type_id="2",
    )
    writer.write(df)

    assert output_csv.exists(), "extract.py did not create extracted.csv"

    extracted = pd.read_csv(output_csv)

    assert list(extracted.columns) == EXPECTED_COLUMNS
    

def test_extracted_csv_has_expected_202425_team_rows():
    """
    Truth test:
    Read the already-extracted CSV and verify these player_id rows match
    expected (team_name, player_name).
    """

    # Adjust this path to wherever your real extracted.csv lives in-repo.
    # Common pattern based on your extract.py default:
    csv_path = Path("data/extracted/extracted.csv")

    assert csv_path.exists(), f"Expected extracted.csv at {csv_path.resolve()}"

    df = pd.read_csv(csv_path)

    expected = [
        (8478483, "Toronto Maple Leafs", "Mitch Marner"),
        (8477940, "Winnipeg Jets", "Nikolaj Ehlers"),
        (8481533, "Anaheim Ducks", "Trevor Zegras"),
    ]

    for player_id, expected_team, expected_name in expected:
        rows = df[
            (df["player_id"] == player_id) &
            (df["team_name"] == expected_team)
        ]

        assert len(rows) == 1, (
            f"Expected exactly 1 row for player_id={player_id} on team='{expected_team}', "
            f"found {len(rows)}"
        )

        row = rows.iloc[0]
        assert row["player_name"] == expected_name

import random
import pandas as pd
from pathlib import Path

from elt.extract import HttpClient, NhlApiClient


def test_traded_players_team_stats_sum_to_season_totals():
    """
    For players traded mid-season (same player_id, multiple teams),
    verify that summing team-level stats equals the season-level totals
    returned by the NHL stats API.
    """

    csv_path = Path("data/extracted/extracted.csv")
    assert csv_path.exists(), f"Missing extracted CSV at {csv_path.resolve()}"

    df = pd.read_csv(csv_path)

    # find traded players (same player_id, >1 team)
    traded = (
        df.groupby("player_id")["team_id"]
        .nunique()
        .loc[lambda s: s > 1]
        .index
        .tolist()
    )

    assert traded, "No traded players found in CSV to test against"

    # sample 8–10 traded players
    sample_player_ids = random.sample(traded, min(10, len(traded)))

    http = HttpClient()
    api = NhlApiClient(http)

    SEASON_ID = str(int(df["season_id"].iloc[0]))
    GAME_TYPE_ID = "2"

    season_summary = {
        row["playerId"]: row
        for row in api.fetch_all_skater_season_summary(SEASON_ID, GAME_TYPE_ID)
    }

    for player_id in sample_player_ids:
        rows = df[df["player_id"] == player_id]

        assert player_id in season_summary, f"Player {player_id} not in API summary"

        api_row = season_summary[player_id]

        # sum team-level stats from CSV
        assert rows["games_played"].sum() == api_row["gamesPlayed"]
        assert rows["goals"].sum() == api_row["goals"]
        assert rows["assists"].sum() == api_row["assists"]
        assert rows["points"].sum() == api_row["points"]
        assert rows["pim"].sum() == api_row["penaltyMinutes"]
        assert rows["plus_minus"].sum() == api_row["plusMinus"]


def test_extracted_csv_has_no_empty_cells():
    """
    Truth test: ensure the checked-in extracted.csv contains no empty cells.

    If any empties are found, fail with a helpful indicator (player_id + columns).
    """
    csv_path = Path("data/extracted/extracted.csv")
    assert csv_path.exists(), f"Expected extracted.csv at {csv_path.resolve()}"

    df = pd.read_csv(csv_path)

    # pandas parses empty CSV fields as NaN, but also catch "" / whitespace-only strings.
    na_mask = df.isna()
    empty_str_mask = df.applymap(lambda v: isinstance(v, str) and v.strip() == "")

    bad_cell_mask = na_mask | empty_str_mask
    bad_rows = bad_cell_mask.any(axis=1)

    if bad_rows.any():
        bad = df.loc[bad_rows, ["player_id"]].copy()
        bad["empty_columns"] = (
            bad_cell_mask.loc[bad_rows]
            .apply(lambda r: sorted(r.index[r].tolist()), axis=1)
        )

        examples = (
            bad.head(10)
            .apply(lambda r: f"player_id={r['player_id']} empty={r['empty_columns']}", axis=1)
            .tolist()
        )

        pytest.fail(
            "Found empty cell(s) in extracted.csv. Examples:\n" + "\n".join(examples)
        )
