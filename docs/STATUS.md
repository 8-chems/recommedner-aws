# Status

Last aligned with the AWS deployment guide on 6 December 2026 (region `eu-north-1`, free plan, streaming off).

## Verified (executed during development)

- Ingestion, features, training of 4 models, MLflow logging, evaluation reports and plot; `pytest` passes.
- Registry: gates, approval, promotion, rejection, rollback. Champion re-scored on new data.
- API (in-process and a real uvicorn server), local streaming, DLQ, idempotency.
- Lambda handler and DynamoDB store against `moto` mocks; SageMaker calls against a botocore stub.
- Analytics tables and KPI SQL in DuckDB.
- **`terraform validate` passes and `terraform plan` succeeds against a local AWS mock** (OpenTofu 1.9,
  AWS provider 5.100).
- The 6 DAGs import under Airflow 2.10.5 (they were **not executed** by a scheduler).
- Docker Compose files parse.

## Real AWS account (first run, December 2026)

Steps 1 to 8 of the deployment guide were run on a real account (`eu-north-1`, free plan):
- Base stack (S3, ECR, Glue, Athena, SNS, budget) and the API stack (Lambda, function URL, alarms,
  dashboard) were applied with Terraform.
- Secrets created in SSM; the local registry, a rejected retrain and the champion export behaved as
  documented (`REJECTED`: `recall does not improve over champion`, which is expected on identical data).
- The Docker image (`lambda` target) was built and pushed to ECR as `api-v1` (about 370 MB uploaded; the
  first push was slow).
- The first deployment answered **HTTP 500** on every request: the unpinned image combined `fastapi 0.165.1`
  with `opentelemetry-api 1.46.0`. The error was reproduced in a throwaway container, and
  `opentelemetry-api==1.45.3` made it return `200`.
- **Pending confirmation:** redeploying the pinned image as `api-v2` (Step 10.1) and a `200` from `/health`.

## Written but NOT verified

- A **production** stack (`prod.tfvars`, a `prod` workspace or a second account): never applied.
- Docker targets other than `lambda` (`api`, `train`, the Airflow image) have not been built on this machine.
- GitHub Actions workflows and deploy scripts have **never run**; the commit-and-push steps (guide 11.2) are untested.
- Glue job, QuickSight steps, Athena execution of the SQL (the query editor's Run button was disabled; see guide 9.3), SageMaker registration on real AWS.
- Live API calls other than the failing first attempt (`call_api.py` on `/models/current`, `/recommendations`, `/experiments`) until `api-v2` is confirmed.
- MovieLens path (download blocked; only synthetic data was used).
- GPU execution.
- Appendix B items (`train_sagemaker.py`, `test_online.py`, `deploy_lambda.py`, `train` Docker target) are
  **not in the checked project copy**.

## Known issues and follow-ups

- **Dependencies are not pinned** in the `lambda` image. Pin at least `fastapi`, `starlette`, `pydantic` and
  `opentelemetry-api==1.45.3` in the requirements file that the `lambda` target installs (guide 7.0).
  CD rebuilds the image on every deployment, so unpinned versions can change between builds.
- **Cold start:** the log showed a 10-second init timeout (`INIT_REPORT ... Status: timeout`) while loading
  PyTorch and the model. Lambda retries inside the first request, so that request takes about 10 s.
- **Slow pushes:** a change to the dependency install step re-uploads most of the image. Putting PyTorch in
  its own early `Dockerfile` layer would avoid that (the `Dockerfile` has not been reviewed).
- The deployment guide's `Select-String` and tfvars examples for `prod` are templates, not tested.

## Not implemented

- NeuMF, SASRec, BERT4Rec, LightGCN (optional extensions: add a trainer returning an object with
  `score(users)`; serving additionally needs a user/item tower).
- **Streaming on this account:** Kinesis is not available, so Kinesis, Firehose, the processor, DynamoDB
  and SQS are not deployed (Appendix A of the deployment guide). The cloud API recommends from the history
  in its bundle; new clicks do not change it.
- **Batch pipelines on AWS.** Airflow tasks share a local disk. Only gold features can be uploaded to S3.
  MWAA needs S3-backed I/O and packaging of `recsys`.
- SageMaker endpoint. The registry entry is governance only; the cloud API runs on Lambda.
- Challenger serving on Lambda (`CHALLENGER_BUNDLE` works locally; Terraform does not set it).
- A production AWS stack (free plan: `dev` is the staging target; the `production` CD job is rejected).
- Rate limiting, per-user auth, WAF, X-Ray, VPC isolation.
- Monitoring of embedding distributions and live feature drift (drift compares train vs test periods).
- Guardrails for availability, diversity, abandonment. Sequential testing (fixed horizon only).
- `infrastructure_metrics` table is an empty schema; CPU, memory and AWS cost panels are manual.
- Only `recommendation_events` has an Athena table; other analytical tables are local Parquet.
- Dashboards in QuickSight are instructions, not provisioned assets.
- Terraform modules group some services (streaming = Kinesis, Firehose, Lambda, DynamoDB, SQS, IAM;
  analytics = Glue catalog, Athena) instead of one module per service.
- No formatting enforcement outside `src/recsys/streaming`; mypy skips untyped function bodies.

## Needs AWS credentials

Terraform apply, CD, SageMaker script, Glue, Athena, QuickSight, S3 upload, `call_api.py`.

## Optional and off by default

Streaming, API (needs an image), model registry, MWAA, Redshift, QuickSight policy.