-- The three highest point scorers on each team in the newest season loaded.
SELECT team_name, player_name, points, team_rank
FROM (
    SELECT t.team_name,
           p.player_name,
           s.points,
           RANK() OVER (PARTITION BY s.team_id ORDER BY s.points DESC) AS team_rank
    FROM player_team_seasons AS s
    JOIN teams   AS t ON t.team_id   = s.team_id
    JOIN players AS p ON p.player_id = s.player_id
    WHERE s.season_id = (SELECT MAX(season_id) FROM player_team_seasons)
) AS ranked
WHERE team_rank <= 3
ORDER BY team_name, team_rank, player_name;
