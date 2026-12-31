-- A point is a goal or an assist, so the three columns must agree.
SELECT season_id, team_id, player_id, goals, assists, points
FROM player_team_seasons
WHERE points <> goals + assists;
