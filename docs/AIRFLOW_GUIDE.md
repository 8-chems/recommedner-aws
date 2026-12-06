# Airflow guide (Windows, Antigravity PowerShell)

Run the pipelines on a schedule, locally, in Docker.

> **Fix first.** In the earlier project copy every pipeline task failed with
> `TypeError: ... unexpected keyword argument 'conf'`. Replace `airflow\dags\recsys_dags.py`,
> `airflow\docker-compose.yaml` and `airflow\Dockerfile` with the new files.
>
> **Tested:** all six DAGs succeed with `airflow dags test` under Airflow 2.10.5, outside Docker.
> **Not tested:** the Docker image, the web UI, the scheduler and the PowerShell commands.

## 1. What each DAG does
| DAG | Default schedule | Tasks |
|---|---|---|
| `data_ingestion_dag` | daily | detect data → consume events → ingest, validate, de-duplicate |
| `feature_engineering_dag` | 01:30 | validate → build features → upload to S3 if `LAKE_BUCKET` |
| `model_training_dag` | weekly | validate dataset → train → trigger evaluation |
| `model_evaluation_dag` | only when triggered | promotion gates → register |
| `analytics_dag` | daily | consume events → tables, KPI reports, experiment report |
| `model_monitoring_dag` | daily | drift check → trigger training only if needed |

Retries 2 (2 minutes apart), timeout 45 minutes per task, one active run per DAG.
Schedules do **not** guarantee order between DAGs. Promotion is never automatic.

## 2. Airflow has its own data
| | Your terminal | Airflow |
|---|---|---|
| Data | `data\lake\` | `data\lake\airflow\` |
| Models, registry, MLflow, events | `artifacts\` | `artifacts\airflow\` |

They are separate because the registry and MLflow store full file paths, which differ between Windows
and the Linux container. **A champion promoted on one side is unknown to the other**, and events from
your Streamlit shop are not seen by Airflow.

## 3. Start
Start Docker Desktop (give it at least 4 GB of memory), then from `recommender-aws\`:
```powershell
docker compose -f airflow/docker-compose.yaml up --build -d
docker compose -f airflow/docker-compose.yaml logs -f airflow     # Ctrl+C stops following only
```
`export AIRFLOW_UID=...` is a Linux step: skip it on Windows. The first build is long (PyTorch).

Get the password (user `admin`):
```powershell
docker compose -f airflow/docker-compose.yaml exec airflow cat /opt/airflow/standalone_admin_password.txt
```
Open `http://localhost:8080`.

Define a short helper for this terminal:
```powershell
function af { docker compose -f airflow/docker-compose.yaml exec airflow airflow @args }
af dags list                 # six DAGs
af dags list-import-errors   # should report nothing
```

## 4. First run, in order
New DAGs are **paused**. Unpausing a scheduled DAG starts one run at once, so unpause one at a time and
**wait for green** in the UI before the next. You do not need to trigger them as well.
```powershell
af dags unpause data_ingestion_dag
af dags unpause feature_engineering_dag
af dags unpause model_evaluation_dag      # before training: it receives the trigger
af dags unpause model_training_dag
af dags unpause analytics_dag
af dags unpause model_monitoring_dag
```
Check a DAG's runs:
```powershell
af dags list-runs -d model_training_dag
```
Run one again later with `af dags trigger <dag_id>`.

| After | You should see |
|---|---|
| ingestion | `data\lake\airflow\silver\interactions.parquet` |
| features | `data\lake\airflow\gold\train.parquet` |
| training | a new folder in `artifacts\airflow\runs\` |
| evaluation | a version in `artifacts\airflow\registry.json` |
| analytics, monitoring | files in `artifacts\airflow\reports\ds=<date>\` |

On the first monitoring run with synthetic data, drift was low, so `trigger_retraining` was **skipped**.
Skipped is normal.

## 5. Promote the model Airflow trained
```powershell
function rs { docker compose -f airflow/docker-compose.yaml exec -w /opt/recsys airflow python @args }
rs -m recsys.cli status
rs -m recsys.cli approve --version <model_version> --by "your name"
rs -m recsys.cli promote --version <model_version> --by "your name"
```
Optional:
```powershell
rs scripts/simulate_traffic.py     # synthetic events inside Airflow's folders
af dags trigger analytics_dag
rs scripts/export_champion.py      # writes .\model_bundle for the AWS deployment (overwrites it)
```
Later training runs on identical data are `REJECTED` ("recall does not improve"). That is expected.

## 6. Day-to-day
**Change a schedule** (Airflow Variable `schedule_<dag_id>`; an empty value means manual only):
```powershell
af variables set schedule_analytics_dag "0 */6 * * *"
```
**Backfill:**
```powershell
af dags backfill analytics_dag -s 2026-12-01 -e 2026-12-03
```
A report folder is written per date and overwritten on re-run. Data steps rebuild from the **full**
source, so a backfill does not recreate what was known on that date.

**Read a task log:** UI → DAG → Grid → click the square → Logs.

**Edit code:** the repository is mounted into the container, so DAG and `src` changes are picked up
without rebuilding. Rebuild after changing requirements.

**Stop:**
```powershell
docker compose -f airflow/docker-compose.yaml down
```
Project data stays in the folders above. Airflow's own history and password are lost with the
container. This setup (SQLite, one task at a time) is for learning, not production.

## 7. Optional: upload features to S3
Only the `upload_to_s3` task uses AWS. Without `LAKE_BUCKET` it uploads nothing and succeeds.
1. In `airflow\docker-compose.yaml` add under `volumes` (as a list item):
   `- ${USERPROFILE}/.aws:/home/airflow/.aws:ro`
2. Add under `environment`: `AWS_DEFAULT_REGION: eu-north-1`
3. Then:
```powershell
$env:LAKE_BUCKET = terraform -chdir=terraform/environments output -raw lake_bucket
docker compose -f airflow/docker-compose.yaml up -d
```
This hands your AWS key to the container. Use it only on your own machine, and do not give admin keys
to a shared Airflow.

## 8. MWAA
Do not enable it. Terraform would only create an empty, billed environment: the DAGs pass data through a
shared local disk and would need S3-based input/output and a packaged `recsys`.

## 9. Troubleshooting
| Symptom | Fix |
|---|---|
| `unexpected keyword argument 'conf'` | old `recsys_dags.py` |
| Run stays `queued` | the DAG is paused |
| `port is already allocated` | something else uses 8080: change to `"127.0.0.1:8081:8080"` |
| DAG missing | `af dags list-import-errors` |
| Training task killed | give Docker Desktop more memory |
| `No such file ... train.parquet` | run ingestion and features first |
| `Permission denied` under `artifacts` | check Docker Desktop file sharing for that drive |