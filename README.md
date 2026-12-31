# nhl-team-reliance

Built on `nhl-elt-v2`, whose extract step this repo's load, transform, checks and page were added to.

A small extract, load, transform pipeline for NHL skater stats, with a page
that answers one question from them and updates daily.

1. **Extract** (`elt/extract_web.py`): calls the NHL's public web API over
   HTTP, with rate limiting and retries, and writes one row per player, per
   team, per season to `data/extracted/skaters_<season>.csv`. A traded player
   gets one row for each team.
2. **Load** (`elt/load.py`): loads a CSV into Postgres as `raw_skater_season`.
   Each season in the file replaces that season in the table.
3. **Transform** (`elt/transform.py`): runs the SQL files in `sql/transform/`
   in order, building `teams`, `players`, and `player_team_seasons`.
4. **Check** (`elt/checks.py`): SQL rules the data must pass.
5. **Report** (`elt/report.py`): writes one query's result into
   `site/index.html`.

`python -m elt.update` runs all five for the season being played and the two
before it. A finished season is fetched once and kept; the one in progress is
fetched again each run. `.github/workflows/daily.yml` runs it once a day and
commits what changed.

`elt/extract.py` is the original extractor. It reads a different NHL service
(`api.nhle.com/stats/rest`), which on 2026-12-30 answered every season request
with 400 "Unsupported request (SEASON)". It is kept because the web extractor
reuses its HTTP client, and `data/extracted/extracted.csv` is its last output.

The logic of steps 2 and 3 is plain SQL in `sql/`. The Python only runs it.

## Run it

Postgres 16 runs in Docker. Copy `.env.example` to `.env` and choose a password;
Docker Compose reads it from there, and git ignores the file.

```bash
cp .env.example .env          # then edit the password
docker compose up -d postgres
pip install -r requirements.txt

python -m elt.update                          # everything, about a minute
python -m elt.transform top_scorers_by_team   # print one of the reports
```

`python -m elt.update` exits non-zero, and leaves the page as it was, if a data
check fails. `python -m elt.pipeline` does load, transform and check only, on
the original extractor's CSV.

Connection settings are the standard Postgres variables (`PGHOST`, `PGPORT`,
`PGUSER`, `PGPASSWORD`, `PGDATABASE`); the defaults match the compose file, and
the password is read from `.env` when `PGPASSWORD` is not set.

To look at the data yourself:

```bash
docker exec -it nhl_postgres psql -U nhluser -d nhldb
```

## Tables

| Table | One row per | Key |
|---|---|---|
| `raw_skater_season` | CSV row, as extracted | season, team, player |
| `teams` | team | `team_id` |
| `players` | player | `player_id` |
| `player_team_seasons` | player on a team in a season | season, team, player |

## Report queries

Each is a file in `sql/queries/`; pass its name to `python -m elt.transform`.

| Query | What it shows | SQL it uses |
|---|---|---|
| `team_totals` | goals and points per team | `JOIN`, `GROUP BY` |
| `top_scorers_by_team` | top three scorers on each team | `RANK() OVER (PARTITION BY ...)` |
| `traded_players` | players with more than one team, summed | `HAVING`, `STRING_AGG` |
| `points_per_game_by_position` | scoring rate by position | filtered aggregate |

Sample, from the 2024-25 regular season (`traded_players`, first rows):

```
player_name | teams | team_ids | games_played | points
Mikko Rantanen | 3 | CAR, COL, DAL | 82 | 88
Martin Necas | 2 | CAR, COL | 79 | 83
J.T. Miller | 2 | NYR, VAN | 72 | 70
```

## The page

`site/index.html` asks one question ("How much does each team lean on one
player?") and answers it for every team, for a reader who does not follow
hockey. It shows the season in progress first, marks where each team stood the
season before, and can switch to either finished season. The file is
self-contained, so it opens straight from disk with no server. Its numbers
come from `sql/queries/team_reliance.sql` and nothing in it is typed by hand.

### Updating it by hand

```bash
python -m elt.serve      # then open http://127.0.0.1:8765
```

Served this way, the page shows an **Update now** button that runs the same
update and reloads. The button exists only on this local address: opened as a
file, or hosted anywhere else, the page has no way to run anything and the
button stays hidden. The server listens on this computer only.

## Data checks

Each file in `sql/checks/` selects the rows that break one rule, so a check
passes when its query returns nothing. Run them with `python -m elt.checks`.

| Check | Rule |
|---|---|
| `no_negative_counts` | games, goals, assists, points and penalty minutes are never negative |
| `points_equal_goals_plus_assists` | points = goals + assists on every stat line |
| `every_raw_row_was_transformed` | no raw row is missing from `player_team_seasons` |

## Tests

```bash
pytest tests/load_transform_test.py   # needs Postgres up
pytest tests/extract_test.py          # some of these call the live NHL API
```

The load and transform tests create their own schema and drop it, so they
never touch the tables a real run made. Without a reachable Postgres they are
skipped, not failed.

`.github/workflows/ci.yml` runs the load and transform tests against a
Postgres service container on every push.

## Licence

MIT. See `LICENSE`. The statistics come from the NHL's public web API and remain the NHL's.
