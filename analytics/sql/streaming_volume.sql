SELECT dt, event_type, COUNT(*) AS events, MAX(timestamp) AS latest_event_ts
FROM recommendation_events
GROUP BY dt, event_type
ORDER BY dt, event_type
