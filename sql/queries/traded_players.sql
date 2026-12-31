-- Players who appeared for more than one team in the newest season loaded.
SELECT p.player_name,
       COUNT(*)                                  AS teams,
       STRING_AGG(s.team_id, ', ' ORDER BY s.team_id) AS team_ids,
       SUM(s.games_played)                       AS games_played,
       SUM(s.points)                             AS points
FROM player_team_seasons AS s
JOIN players AS p ON p.player_id = s.player_id
WHERE s.season_id = (SELECT MAX(season_id) FROM player_team_seasons)
GROUP BY s.season_id, p.player_id, p.player_name
HAVING COUNT(*) > 1
ORDER BY points DESC, p.player_name;
