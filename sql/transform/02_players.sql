-- One row per player. A player has a raw row for each team and each season;
-- DISTINCT ON keeps the one from the newest season.
CREATE TABLE IF NOT EXISTS players (
    player_id   INTEGER PRIMARY KEY,
    player_name TEXT NOT NULL,
    position    TEXT,
    birth_date  DATE,
    birth_city  TEXT,
    height      INTEGER,
    weight      INTEGER
);

INSERT INTO players (player_id, player_name, position, birth_date, birth_city, height, weight)
SELECT DISTINCT ON (player_id)
       player_id, player_name, position, birth_date, birth_city, height, weight
FROM raw_skater_season
WHERE player_name IS NOT NULL
ORDER BY player_id, season_id DESC, games_played DESC
ON CONFLICT (player_id) DO UPDATE SET
    player_name = EXCLUDED.player_name,
    position    = EXCLUDED.position,
    birth_date  = EXCLUDED.birth_date,
    birth_city  = EXCLUDED.birth_city,
    height      = EXCLUDED.height,
    weight      = EXCLUDED.weight;
