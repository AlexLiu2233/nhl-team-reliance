-- One row per team.
CREATE TABLE IF NOT EXISTS teams (
    team_id   TEXT PRIMARY KEY,
    team_name TEXT NOT NULL
);

INSERT INTO teams (team_id, team_name)
SELECT DISTINCT team_id, team_name
FROM raw_skater_season
WHERE team_name IS NOT NULL
ON CONFLICT (team_id) DO UPDATE SET team_name = EXCLUDED.team_name;
