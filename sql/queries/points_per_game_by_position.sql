-- Scoring rate by position in the newest season loaded, skaters with 20+ games.
SELECT p.position,
       COUNT(DISTINCT p.player_id)                                   AS skaters,
       ROUND(SUM(s.points)::NUMERIC / NULLIF(SUM(s.games_played), 0), 3) AS points_per_game
FROM player_team_seasons AS s
JOIN players AS p ON p.player_id = s.player_id
WHERE s.games_played >= 20
  AND s.season_id = (SELECT MAX(season_id) FROM player_team_seasons)
GROUP BY p.position
ORDER BY points_per_game DESC;
