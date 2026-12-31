-- Counting stats can never be negative (plus_minus can, so it is not here).
SELECT season_id, team_id, player_id
FROM player_team_seasons
WHERE games_played < 0 OR goals < 0 OR assists < 0 OR points < 0 OR pim < 0;
