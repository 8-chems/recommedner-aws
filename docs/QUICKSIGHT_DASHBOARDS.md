# QuickSight (manual; optional; no dashboard is provisioned)

Check QuickSight's price first: it is billed while the subscription exists and may be refused on the free
plan (skip it if so). The Streamlit **Dashboard** page shows similar KPIs locally at no AWS cost.

## Setup (deployment guide Step 9.4)

1. Add `enable_quicksight_policy = true` to `terraform/environments/dev.tfvars` and apply with
   `"-var-file=dev.tfvars"`. Keep it in the file: a flag forgotten on a later apply makes Terraform
   delete what it controlled.
2. Subscribe to QuickSight in `eu-north-1`, smallest option offered. The person doing setup needs
   QuickSight author/admin rights.
3. Attach `recsys-dev-quicksight-read` to the QuickSight service role.
4. New dataset -> Athena -> workgroup `recsys-dev` -> table `recommendation_events` or custom SQL from
   `analytics/sql/`.
5. New analysis -> add visuals -> publish.
6. **Unsubscribe by hand** when finished.

## Dashboards

Only `recommendation_events` is in Athena. Other sources must be uploaded as CSV.

| Dashboard | Source | Visuals |
|---|---|---|
| 1 Business | `business_kpis.sql`, `monthly_trends.sql` (Athena) | KPI tiles: recommendations, impressions, CTR, conversion, purchases, revenue, AOV, add-to-cart; daily/monthly lines |
| 2 Quality | `artifacts/runs/<id>/comparison.csv` (upload) | Recall, Precision, NDCG, MAP, Hit Rate, coverage, diversity, novelty by model |
| 3 Champion/Challenger | local `model_versions`, `model_metrics` Parquet exported to CSV; `experiment.json`; registry history | Versions table, metric bars, history |
| 4 Operations | **CloudWatch**, not QuickSight | Lambda invocations, errors, duration percentiles, `Recsys/API` (dashboard `recsys-dev`); costs in Cost Explorer |
| 5 Streaming | CloudWatch + `streaming_volume.sql` | Not available on this account (no streaming) |

Local CSV/Parquet for upload is copied to `artifacts/reports/ds=<date>/quicksight/` by the analytics step.
The Athena queries have not yet been run.