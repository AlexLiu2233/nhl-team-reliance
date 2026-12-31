-- Goals and points per team in the newest season loaded, highest scoring first.
SELECT t.team_name,
       COUNT(*)      AS skaters,
       SUM(s.goals)  AS goals,
       SUM(s.points) AS points
FROM player_team_seasons AS s
JOIN teams AS t ON t.team_id = s.team_id
WHERE s.season_id = (SELECT MAX(season_id) FROM player_team_seasons)
GROUP BY t.team_name
ORDER BY goals DESC, t.team_name;
