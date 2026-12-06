# MLflow

Experiment tracking. Training runs **locally**; the Lambda API does not use MLflow.
See [AWS_DEPLOYMENT.md](AWS_DEPLOYMENT.md), Step 5.3.

## Local (default)

Store: `sqlite:///artifacts/mlflow.db`; files in `artifacts/mlartifacts`.
```powershell
mlflow ui --backend-store-uri sqlite:///artifacts/mlflow.db     # http://localhost:5000
```
Each training run also writes `artifacts/runs/<run_id>/` (`comparison.csv`, `comparison.png`).

## Server (optional)

```bash
docker compose up mlflow
export MLFLOW_TRACKING_URI=http://localhost:5000
```
PowerShell: `$env:MLFLOW_TRACKING_URI = "http://localhost:5000"`.

The experiment's artifact location is fixed when it is first created: **use a fresh database for server
use**, and set `MLFLOW_ARTIFACT_ROOT`, for example `s3://<bucket>/mlflow`.

## What is logged

Architecture, parameters, dataset version and source, git commit, Python/torch versions, duration,
per-epoch and val/test metrics, checkpoint and bundle. The run id is stored in the registry record.

## On AWS

No MLflow server is deployed. If you host one, use a managed or self-hosted server **with
authentication**; never expose it publicly. SageMaker training (deployment guide, Appendix B) is not in
the checked project copy.