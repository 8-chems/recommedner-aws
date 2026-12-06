# Troubleshooting

See [AWS_DEPLOYMENT.md](AWS_DEPLOYMENT.md), Step 14 (and 7.1, 8.4, 9.3, 11.5 for the longer explanations). PowerShell syntax is shown first (Windows).

**Red error text is not always an error.** Python, Docker and pip write warnings to the error stream and PowerShell shows them as a long red `NativeCommandError` block. The pip "running as root" and "new release of pip" notices are harmless. Read the last line.

## Local

| Symptom | Fix |
|---|---|
| `No module named recsys` | `$env:PYTHONPATH = "src"` (bash: `export PYTHONPATH=src`); variables last only for the current terminal |
| `No module named 'fcntl'` | Old `registry/local.py` on Windows: use the corrected file |
| PowerShell refuses the activation script | `Set-ExecutionPolicy -Scope Process -ExecutionPolicy RemoteSigned` |
| `/health` returns 503 | register, approve, promote, restart the API; or set `MODEL_BUNDLE` |
| candidate REJECTED | read `failed_gates`; retraining identical data cannot "improve" recall |
| `temporal split produced an empty period` | more data or larger fractions |
| API ignores new clicks | run the consumer; check `artifacts/queue/events.dlq` (local streaming only) |
| Airflow permission errors | `export AIRFLOW_UID=$(id -u)` (Linux/macOS only) |
| `RegistryError: only a VALIDATED version can be approved` | That version is `CHAMPION` or `REJECTED`. Check `python -m recsys.cli status`; if a champion exists, skip approve/promote and run `export_champion.py` (guide Step 6) |
| Long red `NativeCommandError` block | PowerShell formatting of Python's error output; read the last line |

## AWS and Terraform

| Symptom | Fix |
|---|---|
| `Too many command line arguments` | Quote `"-var-file=dev.tfvars"` in PowerShell |
| `Unable to locate credentials` | `aws configure`, then `aws sts get-caller-identity` |
| `SubscriptionRequiredException` | Service not available to your plan: skip it |
| `AccessDenied` | Your user lacks the permission named in the message |
| `ParameterNotFound` during apply | Create the SSM secrets (Step 3), in `eu-north-1` |
| `no matching ECR image` / source image does not exist | Push the image before setting `api_image_uri` |
| Resources vanish after an apply | A `-var` flag or tfvars line was missing: always use the same `dev.tfvars` |
| Plan shows both `recsys-dev` and `recsys-prod`, or unexpected deletions | Wrong tfvars file or Terraform workspace. Stop; run `terraform -chdir=terraform/environments workspace show` (`default` = dev) and compare with the settings file (guide 0.5) |
| `output ...` prints nothing or the wrong environment | You are in another workspace, or that feature was never applied (`deploy_role_arn` needs guide 11.4) |
| A prod stack reads dev secrets | `api_key_ssm_name` and `pseudonym_ssm_name` were not overridden in `prod.tfvars` (their defaults are `/recsys/dev/...`) |
| `BucketNotEmpty` on destroy | Delete all object versions (Step 12, command 1) |

## Docker and image

| Symptom | Fix |
|---|---|
| Docker `error during connect` | Start or unpause Docker Desktop |
| `docker login ... --password-stdin` seems frozen | It waits for a piped password. Ctrl+C, then use the full line: `cmd /c "aws ecr get-login-password --region eu-north-1 \| docker login --username AWS --password-stdin $REGISTRY"` |
| ECR login `400 Bad Request` | PowerShell alters the piped password: run the login line inside `cmd /c "..."` as above, or use `--password $PW` (guide 7.1 A) |
| `docker push` frozen, or ECR lists `[]` after "Pushed" | The push is finished only at the `digest: sha256:...` line. Ctrl+C, restart Docker Desktop, log in again, push from a standalone PowerShell (`docker push --quiet ...`), verify with `aws ecr describe-images --repository-name recsys-dev-api --region eu-north-1 --query "imageDetails[].imageTags"` |
| Push very slow | Check `docker images` CONTENT SIZE (about 370 MB uploaded); a changed dependency layer re-uploads most of it. Test the connection with `Test-NetConnection <account-id>.dkr.ecr.eu-north-1.amazonaws.com -Port 443`; turn off a VPN |
| `model_bundle` not found at build | `python scripts/export_champion.py` |
| `ImageAlreadyExistsException` / tag immutable | Use a new tag (`api-v2`) |
| Lambda rejects the image | Build with `--provenance=false --platform linux/amd64` |

## Live API

| Symptom | Fix |
|---|---|
| `403` | AWS signature or IAM permission problem |
| `401` | `$env:API_KEY` missing or wrong |
| `503` | No model in the image: rebuild after exporting |
| `500` | The app crashed: read `aws logs tail /aws/lambda/recsys-dev-api --since 30m` (guide 8.4) |
| `500` with `get_logger() takes 1 positional argument` in `fastapi/telemetry/_asgi.py` | Incompatible package versions in the image. Pin `opentelemetry-api==1.45.3` and the other versions (guide 7.0), rebuild with a **new tag**, deploy with Step 10.1 (not `terraform apply`) |
| `502` or timeout | `aws logs tail /aws/lambda/recsys-dev-api --since 15m`; retry once after a cold start |
| First call very slow, `INIT_REPORT ... Status: timeout` in the log | Normal cold start (about 10 s init limit); later calls take milliseconds |
| Never print `aws lambda get-function-configuration` without `--query` | The Lambda environment contains the API key |
| Athena returns nothing | Wrong region or workgroup, or events not uploaded |
| Athena **Run** button greyed out | Region **Europe (Stockholm)**, workgroup `recsys-dev` (not `primary`), data source `AwsDataCatalog`, database `recsys_dev`; try Ctrl+Enter (guide 9.3). Or run the query with `aws athena start-query-execution` |
| No alarm e-mails | Confirm the SNS subscription |

## GitHub and CD

| Symptom | Fix |
|---|---|
| Deploy jobs skipped, or values empty | The workflow reads **variables** (`vars.*`), not secrets. Check `Select-String -Path .github/workflows/cd.yml -Pattern "vars\.\|secrets\."` and re-create the values as variables (guide 11.5) |
| `AssumeRoleWithWebIdentity` refused | `github_repository` or `github_environment` in the tfvars file does not match GitHub exactly (`staging`); re-apply Terraform (guide 11.4) |
| `Permission denied` on `deploy_lambda.sh` | `git update-index --chmod=+x scripts/deploy_lambda.sh scripts/rollback_lambda.sh`, then commit; `git ls-files --stage` must show `100755` |
| `git push` asks for a password | GitHub no longer accepts account passwords: use the browser sign-in or a personal access token (never paste it anywhere) |
| `production` job waits or fails | On the free plan there is no production stack: reject it (guide 11.5) |