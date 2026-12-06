-- Daily business KPIs. Portable between Athena and DuckDB.
-- Rates cast to DOUBLE: in Athena, 1.0 is a DECIMAL and the division would keep one decimal place.
SELECT dt,
  COUNT_IF(event_type = 'recommendation_generated') AS recommendations,
  COUNT_IF(event_type = 'impression') AS impressions,
  CAST(COUNT_IF(event_type = 'click') AS DOUBLE) / NULLIF(COUNT_IF(event_type = 'impression'), 0) AS ctr,
  COUNT_IF(event_type = 'purchase') AS purchases,
  COALESCE(SUM(CASE WHEN event_type = 'purchase' THEN value END), 0) AS revenue,
  AVG(CASE WHEN event_type = 'purchase' THEN value END) AS average_order_value,
  CAST(COUNT(DISTINCT CASE WHEN event_type = 'purchase' THEN user_pseudonym END) AS DOUBLE)
      / NULLIF(COUNT(DISTINCT CASE WHEN event_type = 'impression' THEN user_pseudonym END), 0)
      AS user_conversion_rate,
  CAST(COUNT_IF(event_type = 'add_to_cart') AS DOUBLE)
      / NULLIF(COUNT_IF(event_type = 'impression'), 0) AS add_to_cart_rate
FROM recommendation_events
GROUP BY dt
ORDER BY dt