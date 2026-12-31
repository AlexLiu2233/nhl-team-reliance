-- How much of each team's scoring runs through its top scorer, and its top
-- three, for every season loaded. "Points" are goals plus assists credited to
-- players while on that team. games_played is the most games any one skater
-- has played for the team, which stands in for how far into a season it is.
-- top_three names the three scorers behind top_three_points, best first.
WITH ranked AS (
    SELECT s.season_id,
           s.team_id,
           p.player_name,
           s.points,
           s.games_played,
           ROW_NUMBER() OVER (
               PARTITION BY s.season_id, s.team_id
               ORDER BY s.points DESC, p.player_name
           ) AS team_rank,
           SUM(s.points) OVER (PARTITION BY s.season_id, s.team_id) AS team_points
    FROM player_team_seasons AS s
    JOIN players AS p ON p.player_id = s.player_id
)
SELECT r.season_id,
       t.team_name,
       MAX(r.player_name) FILTER (WHERE r.team_rank = 1)  AS top_player,
       MAX(r.points)      FILTER (WHERE r.team_rank = 1)  AS top_player_points,
       SUM(r.points)      FILTER (WHERE r.team_rank <= 3) AS top_three_points,
       MAX(r.team_points)                                 AS team_points,
       MAX(r.games_played)                                AS games_played,
       ROUND(100.0 * MAX(r.points) FILTER (WHERE r.team_rank = 1)  / NULLIF(MAX(r.team_points), 0), 1) AS top_player_share,
       ROUND(100.0 * SUM(r.points) FILTER (WHERE r.team_rank <= 3) / NULLIF(MAX(r.team_points), 0), 1) AS top_three_share,
       t.team_id,
       JSON_AGG(JSON_BUILD_OBJECT('name', r.player_name, 'points', r.points) ORDER BY r.team_rank)
           FILTER (WHERE r.team_rank <= 3)                AS top_three
FROM ranked AS r
JOIN teams AS t ON t.team_id = r.team_id
GROUP BY r.season_id, t.team_id, t.team_name
HAVING MAX(r.team_points) > 0
ORDER BY r.season_id DESC, top_player_share DESC, t.team_name;
