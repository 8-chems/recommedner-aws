# Athena SQL guide (Windows, eu-north-1, no streaming)

> **Fix:** `business_kpis.sql` used `1.0 * count / count`. In Athena this is decimal arithmetic and keeps
> **one decimal place** (a 7% CTR would show as 0.1). DuckDB does not behave that way, so local runs
> looked right. Replace `analytics\sql\business_kpis.sql` with the new file.
>
> The queries run in DuckDB. **They have still not been executed in Athena.**

## 1. The queries
| File | One row per | Local | Athena |
|---|---|---|---|
| `business_kpis.sql` | day | yes | yes |
| `monthly_trends.sql` | month | yes | yes |
| `streaming_volume.sql` | day and event type (works for uploaded events too) | yes | yes |
| `model_comparison.sql` | model and metric | yes | no: table is local only |
| `experiment_results.sql` | experiment, group, event type | yes | no: table is local only |

## 2. Run locally first
```powershell
$env:PYTHONPATH = "src"
python scripts/simulate_traffic.py        # needs a champion; synthetic events
python -m recsys.cli analytics            # builds the tables
python scripts/run_sql.py business_kpis
```
Run `analytics` again after new events. `experiment_results` is empty unless events carry experiment tags.

## 3. Send the events to AWS
Needs the base infrastructure from `AWS_DEPLOYMENT.md`. No Glue job is needed without streaming.
```powershell
$env:AWS_DEFAULT_REGION = "eu-north-1"
$BUCKET = terraform -chdir=terraform/environments output -raw lake_bucket
$env:PSEUDONYM_KEY = aws ssm get-parameter --name /recsys/dev/pseudonym-key --with-decryption --query Parameter.Value --output text
python scripts/upload_events.py --bucket $BUCKET
```
This uploads the events in `data\lake\` (not Airflow's). Each day's file is overwritten, so keep your
local events: uploading from an emptied folder or another computer replaces that day's data.
The `/recsys/dev/pseudonym-key` parameter exists only if you did step 3 of the deployment guide.

## 4. Query in the console
1. Athena, region **Stockholm**.
2. Workgroup `recsys-dev` (top right). It already sets where results go.
3. Data source `AwsDataCatalog`, database `recsys_dev`.
4. Check the data arrived:
```sql
SELECT dt, COUNT(*) AS events
FROM recommendation_events
GROUP BY dt
ORDER BY dt;
```
5. Paste the content of a query file and run it.

No partition loading (`MSCK REPAIR`) is needed: the table computes partitions from the date.
It only looks at dates from **2026-01-01** to today (UTC).

## 5. Or run from PowerShell
```powershell
function Invoke-Athena($file) {
  $id = aws athena start-query-execution --work-group recsys-dev --query-execution-context Database=recsys_dev --query-string "file://$file" --query QueryExecutionId --output text
  do {
    Start-Sleep -Seconds 2
    $state = aws athena get-query-execution --query-execution-id $id --query QueryExecution.Status.State --output text
  } while ($state -in "QUEUED", "RUNNING")
  if ($state -ne "SUCCEEDED") {
    aws athena get-query-execution --query-execution-id $id --query QueryExecution.Status.StateChangeReason --output text
    return
  }
  aws athena get-query-results --query-execution-id $id --output text
}
Invoke-Athena "analytics/sql/business_kpis.sql"
```

## 6. Reading `business_kpis`
| Column | Definition | Watch out |
|---|---|---|
| `recommendations` | `recommendation_generated` events | requests, not items |
| `ctr` | clicks / impressions | events, not users |
| `purchases` | purchase events | one per item bought |
| `revenue` | sum of purchase values | invented in simulated data |
| `average_order_value` | mean purchase value | per **item line**, not per basket |
| `user_conversion_rate` | users who purchased / users with an impression, that day | a purchase on a later day than the impression distorts it |
| `add_to_cart_rate` | add-to-cart events / impressions | events, not users |

Do not use these to judge an A/B test: use `ab_report.py`, which works per user.

## 7. Keep it cheap
Athena charges by data scanned. Filter on the partition column:
```sql
SELECT event_type, COUNT(*) FROM recommendation_events
WHERE dt BETWEEN '2026-12-01' AND '2026-12-07'
GROUP BY event_type;
```
In a query file, add the `WHERE` line between `FROM` and `GROUP BY`. The workgroup cancels queries that
scan more than 1 GB. Results in `athena-results/` are deleted after 7 days.

## 8. Troubleshooting
| Symptom | Fix |
|---|---|
| Database or table not found | wrong region, or Terraform not applied |
| Zero rows | events not uploaded, or dates before 2026 |
| CTR shows only 0.0 or 0.1 | old `business_kpis.sql` |
| Column type mismatch (`HIVE_BAD_DATA`) | upload with `upload_events.py`, not the local Parquet file |
| `group` syntax error | write `"group"` with double quotes |