-- The stats themselves, keyed to the two tables above.
CREATE TABLE IF NOT EXISTS player_team_seasons (
    season_id    INTEGER NOT NULL,
    team_id      TEXT    NOT NULL REFERENCES teams (team_id),
    player_id    INTEGER NOT NULL REFERENCES players (player_id),
    games_played INTEGER NOT NULL,
    goals        INTEGER NOT NULL,
    assists      INTEGER NOT NULL,
    points       INTEGER NOT NULL,
    pim          INTEGER NOT NULL,
    plus_minus   INTEGER NOT NULL,
    PRIMARY KEY (season_id, team_id, player_id)
);

-- A stat line whose raw row is gone (the source corrected it away) goes too.
DELETE FROM player_team_seasons AS s
WHERE NOT EXISTS (
    SELECT 1 FROM raw_skater_season AS r
    WHERE r.season_id = s.season_id AND r.team_id = s.team_id AND r.player_id = s.player_id
);

INSERT INTO player_team_seasons
    (season_id, team_id, player_id, games_played, goals, assists, points, pim, plus_minus)
SELECT r.season_id, r.team_id, r.player_id,
       r.games_played, r.goals, r.assists, r.points, r.pim, r.plus_minus
FROM raw_skater_season AS r
JOIN teams   AS t ON t.team_id   = r.team_id
JOIN players AS p ON p.player_id = r.player_id
ON CONFLICT (season_id, team_id, player_id) DO UPDATE SET
    games_played = EXCLUDED.games_played,
    goals        = EXCLUDED.goals,
    assists      = EXCLUDED.assists,
    points       = EXCLUDED.points,
    pim          = EXCLUDED.pim,
    plus_minus   = EXCLUDED.plus_minus;
