SELECT substr(dt, 1, 7) AS month,
  COUNT_IF(event_type = 'impression') AS impressions,
  COUNT_IF(event_type = 'click') AS clicks,
  COALESCE(SUM(CASE WHEN event_type = 'purchase' THEN value END), 0) AS revenue
FROM recommendation_events
GROUP BY substr(dt, 1, 7)
ORDER BY month
