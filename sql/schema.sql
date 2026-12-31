-- Raw landing table: one row per player, per team, per season, exactly as
-- extract.py writes it to CSV. Safe to run more than once.
CREATE TABLE IF NOT EXISTS raw_skater_season (
    season_id     INTEGER     NOT NULL,
    team_id       TEXT        NOT NULL,
    team_name     TEXT,
    player_id     INTEGER     NOT NULL,
    player_name   TEXT,
    position      TEXT,
    games_played  INTEGER,
    goals         INTEGER,
    assists       INTEGER,
    points        INTEGER,
    pim           INTEGER,
    plus_minus    INTEGER,
    birth_date    DATE,
    birth_city    TEXT,
    height        INTEGER,
    weight        INTEGER,
    source        TEXT,
    dataset       TEXT,
    loaded_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (season_id, team_id, player_id)
);

-- The league's calendar, so a report can tell a finished season from one
-- still being played.
CREATE TABLE IF NOT EXISTS seasons (
    season_id          INTEGER PRIMARY KEY,
    start_date         DATE NOT NULL,
    regular_season_end DATE NOT NULL
);
