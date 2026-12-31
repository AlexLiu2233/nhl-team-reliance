-- A raw row with no matching stat line means the transform dropped it,
-- usually because its team or player name was missing.
SELECT r.season_id, r.team_id, r.player_id
FROM raw_skater_season AS r
LEFT JOIN player_team_seasons AS s
       ON s.season_id = r.season_id
      AND s.team_id   = r.team_id
      AND s.player_id = r.player_id
WHERE s.player_id IS NULL;
