-- Every skater's stat line, for every team and season loaded: the rows the
-- reliance figures are worked out from. The order within a team is the one
-- team_reliance.sql ranks by (points, then name), so row 1 is the top scorer.
SELECT s.season_id,
       s.team_id,
       p.player_name,
       p.position,
       s.games_played,
       s.goals,
       s.assists,
       s.points
FROM player_team_seasons AS s
JOIN players AS p ON p.player_id = s.player_id
ORDER BY s.season_id DESC, s.team_id, s.points DESC, p.player_name;
