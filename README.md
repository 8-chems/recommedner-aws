# Deep Learning Recommendation Platform on AWS

A Two-Tower recommender with baselines, temporal evaluation, a model registry, A/B analysis,
streaming features, an API, analytics, Airflow DAGs and Terraform.

**Status:** the local pipeline runs and is tested. **Nothing has been deployed to AWS.**
Read [docs/STATUS.md](docs/STATUS.md) for what is verified, unverified and missing.

## Architecture
```mermaid
flowchart LR
  subgraph Local["Local (tested)"]
    D[CSV bronze] --> S[Parquet silver] --> G[Gold features] --> T[Training + MLflow]
    T --> R[Registry + gates] --> API[FastAPI: FAISS retrieval + ranking]
    API -- events --> Q[JSONL queue] --> C[Consumer] --> F[(SQLite features)] --> API
    C --> A[Analytics tables + DuckDB SQL]
  end
  subgraph AWS["AWS (Terraform written, not deployed)"]
    K[Kinesis] --> L[Lambda] --> DDB[(DynamoDB)]
    L --> DLQ[SQS DLQ]
    K --> FH[Firehose] --> S3[(S3)] --> GL[Glue job] --> ATH[Athena] --> QS[QuickSight, manual]
    FURL[Lambda function URL] --> DDB
  end
```

## Stack
Python 3.12+, PyTorch, FAISS, FastAPI, MLflow, DuckDB, Airflow 2.10, Terraform, GitHub Actions.

## Layout
`src/recsys/` code (data, features, models, training, evaluation, retrieval, ranking, serving,
registry, experiments, monitoring, analytics, streaming) · `airflow/` · `analytics/` · `configs/` ·
`terraform/` · `scripts/` · `tests/` · `docs/`

## Quick start
Run from the repository root.

Linux / macOS (bash):
```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements-dev.txt
export PYTHONPATH=src
```

Windows (PowerShell):
```powershell
python -m venv .venv; .\.venv\Scripts\Activate.ps1
pip install -r requirements-dev.txt
$env:PYTHONPATH = "src"
```

Run the local pipeline:
```bash
python -m recsys.cli ingest      # data source: configs/base.yaml (synthetic by default)
python -m recsys.cli features
python -m recsys.cli train       # trains 4 models, logs to MLflow, writes artifacts/runs/<id>/
python -m recsys.cli register    # runs promotion gates; prints model_version (e.g. 20261204-150220-141840)
python -m recsys.cli status      # inspect registered versions, stage, and any failed_gates
python -m recsys.cli approve --version <model_version> --by "your name"
python -m recsys.cli promote --version <model_version> --by "your name"
uvicorn recsys.serving.main:app --port 8000 --no-access-log
```

> **If `approve` says `only a VALIDATED version can be approved`:**
> 1. Check `python -m recsys.cli status` and make sure you replace `<model_version>` with the exact `model_version` string (e.g. `20261204-150220-141840`).
> 2. Verify `"stage": "VALIDATED"` in `status`. If `"stage": "REJECTED"`, inspect `"failed_gates"` against `configs/promotion.yaml`. If it is already `"APPROVED"` or `"CHAMPION"`, skip `approve` and run `promote` (or you are already done).
```bash
curl localhost:8000/recommendations/7?k=5
# API documentation: http://localhost:8000/docs
```
Simulated traffic, analytics and monitoring (no server needed):
```bash
python scripts/simulate_traffic.py
python -m recsys.cli analytics && python -m recsys.cli monitor
```
Tests:
```bash
pytest
pytest --cov=src --cov-report=term-missing
```

## Demo shop (Streamlit)
```bash
pip install -r requirements-app.txt
streamlit run app/streamlit_app.py     # http://localhost:8501
```
Pages: **Shop** (recommendations, view, cart, checkout, new-visitor cold start), **Generate data**
(synthetic shopper sessions, CSV export), **Dashboard** (KPIs from the events), **Model** (offline
metrics). On first run it can generate data and train for you. It calls the model in-process (not the
HTTP API, so no A/B assignment) and shares the local queue, feature store and event files with the
rest of the project. Events change recommendations through user history; training does not use them yet.
Product names and prices are invented. Local demo only: no login, do not expose it publicly.

## Real data (MovieLens)
```bash
python scripts/download_movielens.py   # then set data.source: movielens in configs/base.yaml
```

## Results on the bundled synthetic data
Test period, seed 42, K=10. **These come from generated data and say nothing about real users.**

| Model | Recall | NDCG | Coverage |
|---|---|---|---|
| Popularity | 0.147 | 0.114 | 0.083 |
| Item-item CF | 0.174 | 0.145 | 0.200 |
| Matrix factorisation | 0.190 | 0.158 | 0.275 |
| Two-Tower | 0.207 | 0.172 | 0.458 |

## Docker
```bash
python scripts/export_champion.py   # copies the champion to ./model_bundle
docker compose up --build
```

## Deploy to AWS (step by step)
Supports **both local training and AWS SageMaker cloud training** — see [docs/AWS_DEPLOYMENT.md](docs/AWS_DEPLOYMENT.md) for the full guide (requirements through online tests) and [docs/STATUS.md](docs/STATUS.md) for current verification status.

### 1. Requirements & AWS login
- Install **AWS CLI v2**, **Terraform >= 1.6**, and **Docker Desktop** (running), plus `.venv` with `PYTHONPATH=src`.
- Sign in (`aws sso login` or `aws configure`) and verify `aws sts get-caller-identity`.

### 2. Create SSM secrets (never in Git)
Linux / macOS (bash):
```bash
aws ssm put-parameter --region eu-west-3 --type SecureString --name /recsys/dev/api-key --value "$(openssl rand -hex 24)"
aws ssm put-parameter --region eu-west-3 --type SecureString --name /recsys/dev/pseudonym-key --value "$(openssl rand -hex 24)"
```

Windows (PowerShell):
```powershell
$apiKey = -join ((1..24) | ForEach-Object { "{0:x2}" -f (Get-Random -Max 256) })
$pseudoKey = -join ((1..24) | ForEach-Object { "{0:x2}" -f (Get-Random -Max 256) })
aws ssm put-parameter --region eu-west-3 --type SecureString --name /recsys/dev/api-key --value $apiKey
aws ssm put-parameter --region eu-west-3 --type SecureString --name /recsys/dev/pseudonym-key --value $pseudoKey
```

### 3. Provision AWS infrastructure
Add `-var enable_streaming=true` (Kinesis + DynamoDB + Firehose + Lambda processor) and `-var enable_model_registry=true` (SageMaker Model Registry + training role) when testing full cloud features:
```bash
cd terraform/environments
terraform init && terraform validate
terraform apply -var-file=dev.tfvars -var alert_email="you@example.com" -var enable_streaming=true -var enable_model_registry=true
cd ../..
```

### 4. Train (locally OR on AWS SageMaker) and promote a champion
- **Local training:** `python -m recsys.cli ingest && python -m recsys.cli features && python -m recsys.cli train`
- **Cloud training (SageMaker):** build/push `--target train` to ECR and run `scripts/train_sagemaker.py` (see [docs/AWS_DEPLOYMENT.md](docs/AWS_DEPLOYMENT.md#4-train-a-model-choose-local-or-cloud)).
- Then register, approve, promote, and export `./model_bundle`:
```bash
python -m recsys.cli register && python -m recsys.cli status
python -m recsys.cli approve --version <model_version> --by "your name"
python -m recsys.cli promote --version <model_version> --by "your name"
python scripts/export_champion.py
```

### 5. Build & push Lambda image, deploy API, and sync S3
Linux / macOS (bash):
```bash
REPO=$(terraform -chdir=terraform/environments output -raw ecr_repository_url)
BUCKET=$(terraform -chdir=terraform/environments output -raw lake_bucket)
aws ecr get-login-password --region eu-west-3 | docker login --username AWS --password-stdin "${REPO%/*}"
docker build --provenance=false --platform linux/amd64 --target lambda -t "$REPO:api-v1" .
docker push "$REPO:api-v1"
terraform -chdir=terraform/environments apply -var-file=dev.tfvars -var alert_email="you@example.com" -var enable_streaming=true -var enable_model_registry=true -var api_image_uri="$REPO:api-v1"
aws s3 sync model_bundle "s3://$BUCKET/models/champion/"
```

Windows (PowerShell):
```powershell
$REPO = terraform -chdir=terraform/environments output -raw ecr_repository_url
$REGISTRY = $REPO.Split('/')[0]
$BUCKET = terraform -chdir=terraform/environments output -raw lake_bucket
aws ecr get-login-password --region eu-west-3 | docker login --username AWS --password-stdin $REGISTRY
docker build --provenance=false --platform linux/amd64 --target lambda -t "${REPO}:api-v1" .
docker push "${REPO}:api-v1"
terraform -chdir=terraform/environments apply -var-file=dev.tfvars -var alert_email="you@example.com" -var enable_streaming=true -var enable_model_registry=true -var api_image_uri="${REPO}:api-v1"
aws s3 sync model_bundle "s3://$BUCKET/models/champion/"
```

### 6. Run online tests against AWS
`scripts/test_online.py` signs requests with AWS SigV4, reads `/recsys/dev/api-key` from SSM, and tests `/health`, `/models/current`, `/recommendations/7?k=5`, `POST /events`, and DynamoDB feature updates:
```bash
API_URL=$(terraform -chdir=terraform/environments output -raw api_url)
TABLE=$(terraform -chdir=terraform/environments output -raw feature_table)
python scripts/test_online.py --url "$API_URL" --region eu-west-3 --api-key-ssm /recsys/dev/api-key --verify-dynamodb-table "$TABLE"
```

### 7. Updates, rollbacks, and teardown
- **Update Lambda image:** `python scripts/deploy_lambda.py <api_function_name> <ecr_image_uri>` (or `scripts/deploy_lambda.sh` / `.github/workflows/cd.yml`).
- **Destroy when done:** empty the S3 lake bucket (all versions) and ECR repository, then run `terraform -chdir=terraform/environments destroy -var-file=dev.tfvars -var alert_email="you@example.com" -var enable_streaming=true -var enable_model_registry=true`.

## Guides
[Step by step](docs/STEP_BY_STEP.md) · [Architecture](docs/ARCHITECTURE.md) ·
[AWS for beginners](docs/AWS_FOR_BEGINNERS.md) · [AWS deployment](docs/AWS_DEPLOYMENT.md) ·
[Data engineering](docs/DATA_ENGINEERING.md) · [Streaming](docs/STREAMING_PIPELINE.md) ·
[Airflow](docs/AIRFLOW_GUIDE.md) · [Analytics](docs/DATA_ANALYTICS_ARCHITECTURE.md) ·
[Athena SQL](docs/ATHENA_SQL_GUIDE.md) · [QuickSight](docs/QUICKSIGHT_DASHBOARDS.md) ·
[Training](docs/MODEL_TRAINING.md) · [Evaluation](docs/MODEL_EVALUATION.md) ·
[MLflow](docs/MLFLOW_GUIDE.md) · [Registry](docs/MODEL_REGISTRY.md) ·
[Champion/Challenger](docs/CHAMPION_CHALLENGER.md) · [A/B testing](docs/AB_TESTING.md) ·
[Online validation](docs/ONLINE_VALIDATION.md) · [Monitoring](docs/MONITORING.md) ·
[Logging](docs/LOGGING.md) · [CI/CD](docs/CI_CD.md) · [Security](docs/SECURITY.md) ·
[Costs](docs/COST_MANAGEMENT.md) · [Troubleshooting](docs/TROUBLESHOOTING.md)
