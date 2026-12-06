SELECT v.model_version, v.stage, m.metric, m.value
FROM model_versions v JOIN model_metrics m ON v.model_version = m.model_version
ORDER BY m.metric, v.model_version
