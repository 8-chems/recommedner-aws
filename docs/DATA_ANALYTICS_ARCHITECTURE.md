# Analytics

Local analytics tables, and the same events in Athena on AWS. See [AWS_DEPLOYMENT.md](AWS_DEPLOYMENT.md), Step 9.

## Local tables

`python -m recsys.cli analytics` writes Parquet tables under `data/lake/analytics/`:
`recommendation_events`, `user_interactions`, `products`, `users`, `model_versions`, `model_metrics`,
`experiments`, `experiment_results`, `infrastructure_metrics` (empty schema).

Local tables are single files. The Streamlit **Dashboard** page shows similar KPIs locally at no AWS cost.

## On AWS

Athena + the Glue catalogue play BigQuery's role; QuickSight plays Looker Studio's.

| Item | Name |
|---|---|
| Athena workgroup | `recsys-dev` (1 GB scan limit per query) |
| Glue database / table | `recsys_dev` / `recommendation_events` |
| Partition | `dt` (`recommendation_events` only) |
| S3 path | `s3://<bucket>/analytics/recommendation_events/` |

Only `recommendation_events` is in Athena. Other tables stay local.

### Produce and upload events

```powershell
python scripts/simulate_traffic.py            # or: streamlit run app/streamlit_app.py
$env:PSEUDONYM_KEY = aws ssm get-parameter --name /recsys/dev/pseudonym-key --with-decryption --query Parameter.Value --output text
python scripts/upload_events.py --bucket $BUCKET
aws s3 ls "s3://$BUCKET/analytics/recommendation_events/" --recursive
```
One Parquet file per day is written; running it again overwrites the same files, so it is safe.
Use the same pseudonym key every time: changing it makes old and new analytics stop joining.

Without streaming, the cloud API's `POST /events` writes to temporary storage and **events are lost**.
Analytics events are produced locally and uploaded in batches.

### Query

Athena console (region **Stockholm**) → workgroup `recsys-dev` → database `recsys_dev`.

| File | Shows |
|---|---|
| `analytics/sql/business_kpis.sql` | Daily recommendations, impressions, CTR, purchases, revenue, conversion |
| `analytics/sql/monthly_trends.sql` | Monthly impressions, clicks, revenue |
| `analytics/sql/streaming_volume.sql` | Event counts per day and type |

`model_comparison.sql` and `experiment_results.sql` use tables that exist **only locally**.
These queries have **not yet been run in Athena**.

## QuickSight and Redshift

QuickSight is optional: check its price, subscribe in `eu-north-1`, attach `recsys-dev-quicksight-read`,
build visuals from `QUICKSIGHT_DASHBOARDS.md`, and **unsubscribe by hand** when finished.
Redshift is optional and unused by the SQL; it is skipped because no tables are loaded into it.