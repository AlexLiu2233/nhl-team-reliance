# nhl-team-reliance

**How much does each NHL team lean on one player?** A small data pipeline that
answers that one question for every team, on a page written for someone who
does not follow hockey.

![The page: all 32 teams ranked by the share of points earned by their top scorer](docs/page.png)

It covers the season being played and the two before it. Each bar is a team's
current share; the diamond is where the same team stood the season before, and
the number at the end of the row is the change between them. The thin line
marks the middle team.

The four tiles under the headline give the answer as numbers, and each opens
its team. **Present**, in the bar at the top, walks the whole story in six
steps with the left and right arrow keys (Esc leaves): the question, the
answer, the top three, who changed, the working, and the pipeline with what
each step produced. Every step is an address too (`#tour=3`). The same bar
switches between light and dark.

On the page you can switch season, switch between the top scorer and the top
three, order the teams by share, by change since last season or by name, and
select a team for its three scorers and its rank. Inside a team, **Show the
working** lists every raw row for that team and each step from those rows to
the figure on its bar, then redoes the arithmetic in the browser and compares
it with the SQL result. Lower down, the build log shows what each pipeline
step produced: rows loaded per season, table sizes, each check and its
result, and the query exactly as run. The address records the
view (`#season=2025-26&metric=three&sort=change&team=EDM`), so it can be
bookmarked and survives an update.

## How it works

```
NHL web API ──▶ CSV per season ──▶ Postgres ──▶ SQL checks ──▶ one HTML file
   extract            load          transform                     report
```

| Step | Code | What it does |
|---|---|---|
| Extract | `elt/extract.py` | Calls the NHL's public web API with rate limiting and retries. One row per player, per team, per season, so a traded player's stats stay split by team. |
| Load | `elt/load.py` | Loads a season's CSV into Postgres. Reloading a season replaces it, so a run is safe to repeat. |
| Transform | `sql/transform/*.sql` | Plain SQL builds `teams`, `players` and `player_team_seasons`. |
| Check | `sql/checks/*.sql` | Each file selects the rows that break one rule. If any returns a row, the page is left as it was. |
| Report | `sql/queries/team_reliance.sql`, `elt/report.py` | One query (a window function over each team's scorers) is written into `site/index.html`. Nothing on the page is typed by hand. |

The logic lives in the SQL files; the Python only fetches, runs them, and
writes the page. The page is one self-contained file with no framework and no
build step.

## Run it

Needs Python 3.12+ and Docker.

```bash
cp .env.example .env            # choose a password for the local database
docker compose up -d            # Postgres 16, reachable from this computer only
pip install -r requirements.txt
python -m elt.serve             # open http://127.0.0.1:8765 and press "Update now"
```

**Update now** fetches the season in progress, rebuilds everything, and
reloads the page. It takes about a minute. Nothing runs on a schedule.

The same update without the browser is `python -m elt.update`. The button only
exists on the local address: the page opened as a file, or hosted anywhere
else, cannot run anything and hides it.

## Ask the data something else

```bash
python -m elt.transform traded_players     # or any file name in sql/queries/
docker compose exec postgres psql -U nhluser -d nhldb
```

| Query | Shows |
|---|---|
| `team_reliance` | the page's numbers, every season |
| `team_skaters` | every skater's line, every season: the rows behind the page's working |
| `team_totals` | goals and points per team |
| `top_scorers_by_team` | top three scorers on each team |
| `traded_players` | players with more than one team this season |
| `points_per_game_by_position` | scoring rate by position |

## Tests

```bash
python -m pytest tests
```

24 tests. They run against the real Postgres in a throwaway schema, so they
never touch loaded data, and they are skipped if the database is not running.
The extractor and the local server are tested without the network.

## Good to know

- A goal can award up to three points (the scorer and up to two helpers), so
  the page shows shares of points credited, not shares of goals.
- Early in a season the shares swing widely; a few games are a small sample.
- Goalies are not included.
- If the NHL's service fails for any team during an update, the update stops
  and the page is left as it was, so the page never shows a partial league.
- The league's calendar comes from a second NHL service
  (`api.nhle.com/stats/rest`). Its season-filtered stats requests stopped
  working in December 2026, which is why stats come from the web API.

## Licence

MIT. See `LICENSE`. The statistics come from the NHL's public web API and
remain the NHL's.
