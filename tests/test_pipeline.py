"""
Tests for load and transform against a real Postgres.

They run in their own schema, created and dropped here, so they never touch
the tables a real run made. If Postgres is not reachable (start it with
`docker compose up -d`), they are skipped.
"""

import uuid
from pathlib import Path

import pytest

psycopg = pytest.importorskip("psycopg")

from elt.db import connect  # noqa: E402
from elt.extract import COLUMNS  # noqa: E402
from elt.load import load  # noqa: E402
from elt.transform import run_query, transform  # noqa: E402

HEADER = ",".join(COLUMNS)
ROWS = [
    # A traded player: two teams, one season.
    "20242025,AAA,Alpha Aces,1,Pat Traded,C,40,10,10,20,8,2,1995-01-01,Surrey,72,190,test,fixture",
    "20242025,BBB,Beta Bears,1,Pat Traded,C,30,5,10,15,4,-1,1995-01-01,Surrey,72,190,test,fixture",
    "20242025,AAA,Alpha Aces,2,Sam Sniper,L,82,40,30,70,20,10,1996-02-02,Delta,73,200,test,fixture",
    "20242025,AAA,Alpha Aces,3,Dee Defender,D,82,5,25,30,50,15,1997-03-03,Langley,75,210,test,fixture",
    "20242025,AAA,Alpha Aces,4,Fourth Liner,R,60,3,4,7,30,-5,1998-04-04,Burnaby,74,205,test,fixture",
    "20242025,BBB,Beta Bears,5,Bea Scorer,C,82,30,50,80,10,20,1999-05-05,Richmond,71,185,test,fixture",
]


@pytest.fixture()
def conn():
    schema = f"nhl_test_{uuid.uuid4().hex[:8]}"
    try:
        c = connect()
    except psycopg.OperationalError as e:
        pytest.skip(f"Postgres not reachable: {e}")
    c.execute(f'CREATE SCHEMA "{schema}"')
    c.execute(f'SET search_path TO "{schema}"')
    c.commit()
    try:
        yield c
    finally:
        c.rollback()
        c.execute(f'DROP SCHEMA "{schema}" CASCADE')
        c.commit()
        c.close()


@pytest.fixture()
def csv_path(tmp_path: Path) -> Path:
    p = tmp_path / "extracted.csv"
    p.write_text("\n".join([HEADER, *ROWS]) + "\n", encoding="utf-8")
    return p


def count(conn, table: str) -> int:
    return conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]


def test_load_inserts_every_csv_row(conn, csv_path):
    assert load(conn, csv_path) == len(ROWS)
    assert count(conn, "raw_skater_season") == len(ROWS)


def test_load_twice_does_not_duplicate_and_takes_the_new_value(conn, csv_path):
    load(conn, csv_path)
    csv_path.write_text(csv_path.read_text().replace(",82,40,30,70,", ",82,41,30,71,"))
    load(conn, csv_path)
    assert count(conn, "raw_skater_season") == len(ROWS)
    goals = conn.execute(
        "SELECT goals FROM raw_skater_season WHERE player_id = 2"
    ).fetchone()[0]
    assert goals == 41


def test_load_turns_an_empty_cell_into_null(conn, csv_path):
    csv_path.write_text(csv_path.read_text().replace(",Burnaby,", ",,"))
    load(conn, csv_path)
    city = conn.execute(
        "SELECT birth_city FROM raw_skater_season WHERE player_id = 4"
    ).fetchone()[0]
    assert city is None


def test_load_rejects_a_csv_missing_a_column(conn, tmp_path):
    bad = tmp_path / "bad.csv"
    bad.write_text("season_id,team_id\n20242025,AAA\n")
    with pytest.raises(ValueError, match="missing columns"):
        load(conn, bad)


def test_transform_builds_one_row_per_team_player_and_stat_line(conn, csv_path):
    load(conn, csv_path)
    transform(conn)
    assert count(conn, "teams") == 2
    assert count(conn, "players") == 5  # the traded player counts once
    assert count(conn, "player_team_seasons") == len(ROWS)


def test_transform_is_safe_to_run_twice(conn, csv_path):
    load(conn, csv_path)
    transform(conn)
    transform(conn)
    assert count(conn, "player_team_seasons") == len(ROWS)


def test_team_totals_query(conn, csv_path):
    load(conn, csv_path)
    transform(conn)
    cols, rows = run_query(conn, "team_totals")
    assert cols == ["team_name", "skaters", "goals", "points"]
    assert rows == [("Alpha Aces", 4, 58, 127), ("Beta Bears", 2, 35, 95)]


def test_top_scorers_query_ranks_within_each_team(conn, csv_path):
    load(conn, csv_path)
    transform(conn)
    _, rows = run_query(conn, "top_scorers_by_team")
    aces = [(name, rank) for team, name, _, rank in rows if team == "Alpha Aces"]
    assert aces == [("Sam Sniper", 1), ("Dee Defender", 2), ("Pat Traded", 3)]


def test_traded_players_query_sums_across_teams(conn, csv_path):
    load(conn, csv_path)
    transform(conn)
    _, rows = run_query(conn, "traded_players")
    assert rows == [("Pat Traded", 2, "AAA, BBB", 70, 35)]


def test_points_per_game_query_groups_by_position(conn, csv_path):
    load(conn, csv_path)
    transform(conn)
    _, rows = run_query(conn, "points_per_game_by_position")
    by_position = {position: (skaters, float(ppg)) for position, skaters, ppg in rows}
    # Centres: (20 + 15 + 80) points over (40 + 30 + 82) games.
    assert by_position["C"] == (2, round(115 / 152, 3))


def test_checks_pass_on_clean_data(conn, csv_path):
    from elt.checks import run_checks

    load(conn, csv_path)
    transform(conn)
    assert all(rows == [] for rows in run_checks(conn).values())


def test_checks_catch_points_that_do_not_add_up(conn, csv_path):
    from elt.checks import run_checks

    # Sam Sniper: 40 goals + 30 assists, but points changed to 99.
    csv_path.write_text(csv_path.read_text().replace(",82,40,30,70,", ",82,40,30,99,"))
    load(conn, csv_path)
    transform(conn)
    results = run_checks(conn)
    assert results["points_equal_goals_plus_assists"] == [(20242025, "AAA", 2, 40, 30, 99)]
    assert results["no_negative_counts"] == []


def test_checks_catch_a_raw_row_the_transform_dropped(conn, csv_path):
    from elt.checks import run_checks

    # No player name, so the players step skips this row and so does the join.
    csv_path.write_text(csv_path.read_text().replace(",Fourth Liner,", ",,"))
    load(conn, csv_path)
    transform(conn)
    assert run_checks(conn)["every_raw_row_was_transformed"] == [(20242025, "AAA", 4)]


NEXT_SEASON_ROWS = [
    # The season after the fixture's: Sam Sniper moved on, so the Aces changed leader.
    "20252026,AAA,Alpha Aces,3,Dee Defender,D,82,10,40,50,40,5,1997-03-03,Langley,75,210,test,fixture",
    "20252026,AAA,Alpha Aces,4,Fourth Liner,R,82,20,10,30,30,1,1998-04-04,Burnaby,74,205,test,fixture",
    "20252026,BBB,Beta Bears,5,Bea Scorer,C,82,40,60,100,10,30,1999-05-05,Richmond,71,185,test,fixture",
    "20252026,BBB,Beta Bears,2,Sam Sniper,L,82,30,20,50,20,5,1996-02-02,Delta,73,200,test,fixture",
]


@pytest.fixture()
def two_season_csv(tmp_path: Path) -> Path:
    p = tmp_path / "two_seasons.csv"
    p.write_text("\n".join([HEADER, *ROWS, *NEXT_SEASON_ROWS]) + "\n", encoding="utf-8")
    return p


def test_team_reliance_query(conn, csv_path):
    load(conn, csv_path)
    transform(conn)
    cols, rows = run_query(conn, "team_reliance")
    by_team = {row[1]: dict(zip(cols, row)) for row in rows}
    aces = by_team["Alpha Aces"]  # 70 + 30 + 20 + 7 = 127 points
    assert (aces["top_player"], aces["top_player_points"], aces["team_points"]) == ("Sam Sniper", 70, 127)
    assert float(aces["top_player_share"]) == round(100 * 70 / 127, 1)
    assert float(aces["top_three_share"]) == round(100 * 120 / 127, 1)
    assert aces["games_played"] == 82
    assert aces["team_id"] == "AAA"
    assert aces["top_three"] == [
        {"name": "Sam Sniper", "points": 70}, {"name": "Dee Defender", "points": 30}, {"name": "Pat Traded", "points": 20},
    ]
    # Highest reliance first: Bea Scorer has 80 of the Bears' 95.
    assert rows[0][1] == "Beta Bears"


def test_team_reliance_keeps_seasons_apart(conn, two_season_csv):
    load(conn, two_season_csv)
    transform(conn)
    cols, rows = run_query(conn, "team_reliance")
    got = {(r[0], r[1]): dict(zip(cols, r)) for r in rows}
    assert rows[0][0] == 20252026  # newest season first
    assert got[(20252026, "Alpha Aces")]["top_player"] == "Dee Defender"
    assert got[(20252026, "Alpha Aces")]["team_points"] == 80
    assert got[(20242025, "Alpha Aces")]["top_player"] == "Sam Sniper"


def test_report_queries_use_only_the_newest_season(conn, two_season_csv):
    load(conn, two_season_csv)
    transform(conn)
    _, rows = run_query(conn, "team_totals")
    assert rows == [("Beta Bears", 2, 70, 150), ("Alpha Aces", 2, 30, 80)]
    _, traded = run_query(conn, "traded_players")
    assert traded == []  # the only traded player was in the older season


def test_reloading_a_season_drops_rows_the_source_no_longer_has(conn, csv_path):
    load(conn, csv_path)
    transform(conn)
    # The source corrects itself: Fourth Liner never played for the Aces.
    lines = [line for line in csv_path.read_text().splitlines() if ",Fourth Liner," not in line]
    csv_path.write_text("\n".join(lines) + "\n")
    load(conn, csv_path)
    transform(conn)
    assert count(conn, "raw_skater_season") == len(ROWS) - 1
    assert count(conn, "player_team_seasons") == len(ROWS) - 1


def test_report_page_carries_the_query_result(conn, two_season_csv, tmp_path):
    import json
    import re
    from datetime import date

    from elt.load import load_seasons
    from elt.report import build, collect

    load(conn, two_season_csv)
    load_seasons(conn, [(20242025, "2024-10-04", "2025-04-17"), (20252026, "2025-10-07", "2026-04-17")])
    transform(conn)

    # Read on a day inside the newer season, it is still in progress.
    mid = collect(conn, today=date(2026, 1, 15))
    assert [(s["label"], s["complete"]) for s in mid["seasons"]] == [("2025-26", False), ("2024-25", True)]

    html = build(conn, tmp_path / "index.html").read_text(encoding="utf-8")
    payload = re.search(r'<script id="data" type="application/json">(.*?)</script>', html, re.S).group(1)
    data = json.loads(payload)
    newest = data["seasons"][0]
    assert newest["label"] == "2025-26"
    assert newest["stat_lines"] == len(NEXT_SEASON_ROWS)
    assert [t["team_name"] for t in newest["teams"]] == ["Beta Bears", "Alpha Aces"]
    assert "__DATA__" not in html
    # The working: each team carries its raw rows, best scorer first, and they
    # add up to the figures the query returned.
    for team in newest["teams"]:
        points = [line[5] for line in team["skaters"]]
        assert points == sorted(points, reverse=True)
        assert sum(points) == team["team_points"] and points[0] == team["top_player_points"]
        assert team["skaters"][0][0] == team["top_player"]
    assert newest["raw_rows"] == len(NEXT_SEASON_ROWS) and newest["loaded_at"]
    assert "/club-stats/{team}/20252026/" in newest["source_url"]
    # The build log: row counts, the checks with their rules, and the query as run.
    log = data["log"]
    assert log["tables"]["raw_skater_season"] == len(ROWS) + len(NEXT_SEASON_ROWS)
    assert [c["failed"] for c in log["checks"]] == [0, 0, 0] and all(c["rule"] for c in log["checks"])
    assert "ROW_NUMBER()" in log["query"]["sql"]


def test_seasons_to_cover_picks_started_seasons_and_marks_the_live_one():
    from datetime import datetime, timezone

    from elt.update import seasons_to_cover

    def d(y, m, day):
        return datetime(y, m, day, tzinfo=timezone.utc)

    calendar = [
        {"id": 20232024, "start": d(2023, 10, 10), "end": d(2024, 4, 18)},
        {"id": 20242025, "start": d(2024, 10, 4), "end": d(2025, 4, 17)},
        {"id": 20252026, "start": d(2025, 10, 7), "end": d(2026, 4, 17)},
        {"id": 20262027, "start": d(2026, 9, 29), "end": d(2027, 4, 10)},
        {"id": 20272028, "start": d(2027, 10, 5), "end": d(2028, 4, 15)},
    ]
    got = seasons_to_cover(calendar, now=d(2026, 12, 30))
    assert [(s["id"], s["complete"]) for s in got] == [
        (20242025, True), (20252026, True), (20262027, False),
    ]
    # In the summer, nothing is in progress and the newest finished season leads.
    summer = seasons_to_cover(calendar, now=d(2026, 7, 1))
    assert [(s["id"], s["complete"]) for s in summer][-1] == (20252026, True)


def test_web_extract_builds_the_csv_columns_without_the_network():
    from elt.extract import build_season_df

    class FakeHttp:
        def get_json(self, url, params=None, **_):
            if "/club-stats/AAA/" in url:
                return {"skaters": [
                    {"playerId": 1, "firstName": {"default": "Pat"}, "lastName": {"default": "Traded"},
                     "positionCode": "C", "gamesPlayed": 40, "goals": 10, "assists": 10, "points": 20,
                     "plusMinus": 2, "penaltyMinutes": 8},
                    {"playerId": 2, "firstName": {"default": "Sam"}, "lastName": {"default": "Sniper"},
                     "positionCode": "L", "gamesPlayed": 82, "goals": 40, "assists": 30, "points": 70,
                     "plusMinus": 10, "penaltyMinutes": 20},
                ]}
            if "/roster/AAA/" in url:
                return {"forwards": [{"id": 2, "birthDate": "1996-02-02", "birthCity": {"default": "Delta"},
                                      "heightInInches": 73, "weightInPounds": 200}], "defensemen": []}
            if url.endswith("/player/1/landing"):  # no longer on the roster
                return {"birthDate": "1995-01-01", "birthCity": {"default": "Surrey"},
                        "heightInInches": 72, "weightInPounds": 190}
            raise AssertionError(f"unexpected request: {url}")

    df = build_season_df(FakeHttp(), 20242025, teams={"AAA": "Alpha Aces"})
    assert list(df.columns) == COLUMNS
    rows = df.set_index("player_id")
    assert rows.loc[1, "player_name"] == "Pat Traded" and rows.loc[1, "birth_city"] == "Surrey"
    assert rows.loc[2, "height"] == 73 and rows.loc[2, "team_name"] == "Alpha Aces"
    assert not df.isna().any().any()


def test_extract_skips_a_missing_team_but_stops_on_a_server_error():
    import requests

    from elt.extract import stat_rows

    def http_failing_with(status):
        class FakeHttp:
            def get_json(self, url, params=None, **_):
                if "/club-stats/AAA/" in url:
                    return {"skaters": []}
                response = requests.Response()
                response.status_code = status
                raise requests.HTTPError(f"{status} for {url}", response=response)
        return FakeHttp()

    teams = {"AAA": "Alpha Aces", "BBB": "Beta Bears"}
    # 404: the team did not exist that season, so the rest of the league still loads.
    assert stat_rows(http_failing_with(404), 20242025, teams) == []
    # Anything else would leave a team off the page without saying so.
    with pytest.raises(requests.HTTPError):
        stat_rows(http_failing_with(500), 20242025, teams)


def test_report_page_is_replaced_whole(conn, two_season_csv, tmp_path):
    from elt.load import load_seasons
    from elt.report import build

    load(conn, two_season_csv)
    load_seasons(conn, [(20252026, "2025-10-07", "2026-04-17")])
    transform(conn)
    out = tmp_path / "index.html"
    out.write_text("old page", encoding="utf-8")
    build(conn, out)
    assert "old page" not in out.read_text(encoding="utf-8")
    assert [p.name for p in tmp_path.iterdir() if p.suffix == ".tmp"] == []


def test_password_is_read_from_the_env_file(tmp_path):
    from elt.db import password_from_env_file

    env = tmp_path / ".env"
    env.write_text("# local only\nOTHER=1\nPOSTGRES_PASSWORD='s3cret'\n", encoding="utf-8")
    assert password_from_env_file(env) == "s3cret"
    assert password_from_env_file(tmp_path / "missing.env") is None


def test_local_server_serves_the_page_and_guards_the_update(tmp_path):
    import json
    import threading
    import urllib.error
    import urllib.request
    from http.server import ThreadingHTTPServer

    from elt.serve import make_handler

    page = tmp_path / "index.html"
    page.write_text("<!DOCTYPE html><title>t</title>", encoding="utf-8")
    calls = []

    def fake_update():
        calls.append(1)
        return 0, "Wrote index.html from 3 seasons"

    server = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(page, fake_update))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{server.server_address[1]}"
    try:
        assert urllib.request.urlopen(base + "/", timeout=5).read().startswith(b"<!DOCTYPE html>")
        assert json.load(urllib.request.urlopen(base + "/status", timeout=5))["can_update"] is True

        # Without the page's header the update is refused and never runs.
        with pytest.raises(urllib.error.HTTPError) as refused:
            urllib.request.urlopen(urllib.request.Request(base + "/update", method="POST"), timeout=5)
        assert refused.value.code == 403 and calls == []

        ok = urllib.request.Request(base + "/update", method="POST", headers={"X-Requested-By": "nhl-page"})
        assert json.load(urllib.request.urlopen(ok, timeout=5)) == {
            "ok": True, "message": "Wrote index.html from 3 seasons",
        }
        assert calls == [1]
    finally:
        server.shutdown()
