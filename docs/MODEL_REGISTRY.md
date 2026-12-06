# Registry

Local model registry: `artifacts/registry.json`, one entry per `recommender/<env>`.
See [AWS_DEPLOYMENT.md](AWS_DEPLOYMENT.md), Step 6, and `CHAMPION_CHALLENGER.md`.

## Lifecycle

`CANDIDATE` is the training output before registration. Registration moves it to `VALIDATED` or
`REJECTED`; then `approve` -> `APPROVED`, `promote` -> `CHAMPION`, and the replaced champion -> `ARCHIVED`.

```powershell
python -m recsys.cli register
python -m recsys.cli status                     # copy model_version; stage must be VALIDATED
python -m recsys.cli approve --version <model_version> --by "your name"
python -m recsys.cli promote --version <model_version> --by "your name"
python scripts/export_champion.py               # writes model_bundle/
python -m recsys.cli rollback --by "your name"  # back to the previous champion
```
Every command accepts `--env`. `--by` records a name; it is **not** authentication.

Records hold version, architecture, dataset version, git commit, parameters, MLflow run id, artefact
path, container image (`unbuilt` locally), metrics, timestamps, approval and deployment status.

The local API reads the champion **at start-up**: restart it after a promotion or rollback.

## Local registry vs cloud

The registry is local. Promoting does not change the cloud API: export the bundle, build and push a new
image, and move the Lambda alias `live` (deployment guide, Step 10.1). Rolling back the registry and
rolling back the Lambda alias (Step 10.2) are **separate** operations.

## SageMaker Model Registry (optional)

Needs `enable_model_registry = true` in `dev.tfvars` and an apply (Step 10.3).
```powershell
$GROUP = terraform -chdir=terraform/environments output -raw model_package_group
python scripts/register_sagemaker.py --bundle model_bundle --bucket $BUCKET --group $GROUP --image-uri "${REPO}:api-v1"
```
Bash: `PYTHONPATH=src python scripts/register_sagemaker.py --bundle model_bundle --bucket <bucket> --group recsys-dev-two-tower --image-uri <ecr image uri>`.

Creates a `PendingManualApproval` package. It is governance only: **do not create an endpoint**, because
the image does not implement SageMaker's serving interface. The two registries are **not synchronised**.
Delete the packages before `terraform destroy` (Step 12).