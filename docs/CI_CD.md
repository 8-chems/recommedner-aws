# CI/CD

Continuous integration and delivery with GitHub Actions. This file complements the
[AWS Deployment Guide](docs/AWS_DEPLOYMENT.md) (Steps 7, 10, 11 and 12).

- **Region:** `eu-north-1`
- **Account:** AWS free plan, so there is **one** AWS stack (`dev`), used as the *staging* target.
  There is no production stack.
- **Status:** the workflows have **never run**, although Steps 1 to 8 of the deployment guide have been run on
  the real account. Everything below describes what the workflows should do. Expect to fix small problems on
  the first run.

---

## 1. What the pipelines do

| Workflow | Trigger | Does | Does not do |
|---|---|---|---|
| `.github/workflows/ci.yml` | Every push / pull request | ruff, format check (streaming), mypy, tests, Airflow DAG import, Docker build, Terraform `fmt` / `validate` | Touch AWS |
| `.github/workflows/cd.yml` | After CI passes | Download the champion bundle from S3, build and push the image, publish a Lambda version, smoke-test `/health`, then move the alias `live` | Run Terraform, train a model, create infrastructure |

CD **only deploys once the repository variable `AWS_REGION` is set**. Until then the deploy jobs are skipped.
The `production` job needs an approval and, on the free plan, must be **rejected** (see 4.4).

Because CD never runs Terraform, the infrastructure (Steps 3, 4 and 7.2 of the deployment guide) and the
first API deployment must exist **before** the first CD run.

### 1.1 Dev, staging and production: what deploys where

Four different things are called "environment" (full explanation: deployment guide, section 0.5):

| Word | In this project |
|---|---|
| Terraform environment | `dev` (the only AWS stack on the free plan): resources are named `recsys-dev-...` |
| GitHub environment | `staging` deploys to that `dev` stack; `production` is only a safeguard and its job is rejected |
| Git branch | feature branches and `main` |
| Local | your computer, never touched by CD |

Recommended flow (check that `on:` in `ci.yml` and `cd.yml` matches; the command is in 4.5):

| You do | Result |
|---|---|
| Push a **feature branch** | Nothing deploys. Open a **pull request**: CI runs |
| **Merge into `main`** | CI, then CD to **staging** (`recsys-dev-api`), if `AWS_REGION` is set |
| CD reaches **`production`** | Waits for the required reviewer; on the free plan, **reject** |

| | staging (today) | production (later, paid account) |
|---|---|---|
| Settings file | `dev.tfvars` | `prod.tfvars` |
| Function | `recsys-dev-api` | `recsys-prod-api` |
| GitHub environment variables | in `staging` | their own values in `production` |
| `github_environment` | `"staging"` | `"production"` |
| Approval | none | required reviewer, deployment branch `main` only |

---

## 2. Prerequisites

Done by hand, once:

1. Infrastructure applied (deployment guide Step 4): bucket, ECR repository, Glue, Athena, SNS, budget.
2. SSM secrets created (Step 3).
3. API deployed once by hand (Step 7): the Lambda `recsys-dev-api` and its `live` alias must exist.
   CD updates the function; it does not create it.
4. The champion bundle uploaded to S3 and **kept current**:
   ```powershell
   python scripts/export_champion.py
   aws s3 sync model_bundle "s3://$BUCKET/models/champion/"
   ```
   CD downloads `s3://<bucket>/models/champion/`. Changing it does not change the running API until
   CD (or Step 10.1) builds a new image.

---

## 3. Prepare the repository

The Git repository root must be `recommender-aws/`.

```powershell
git init                                   # if needed
git add .
git update-index --chmod=+x scripts/deploy_lambda.sh scripts/rollback_lambda.sh
git status                                 # must NOT list .env, *.tfstate, artifacts/ or model_bundle/
```

The `chmod` step matters: without the executable bit the shell scripts fail on the Linux runner.
Check it, then commit and push (deployment guide Step 11.2 has the full walkthrough, including creating the
empty GitHub repository and signing in):
```powershell
git ls-files --stage scripts/deploy_lambda.sh scripts/rollback_lambda.sh      # must show 100755
git ls-files | Select-String -Pattern "\.env|tfstate|model_bundle|artifacts/" # must print nothing
git commit -m "Initial commit"
git branch -M main
git remote add origin https://github.com/<owner>/<repo>.git
git push -u origin main
```
Nothing runs on GitHub until this push has happened.

---

## 4. One-time setup of CD

### 4.1 OIDC provider (once per AWS account)

GitHub gets short-lived credentials through OIDC, so **no AWS access key is stored in GitHub**.

```powershell
aws iam create-open-id-connect-provider --url https://token.actions.githubusercontent.com --client-id-list sts.amazonaws.com
```
Copy the returned ARN. If it already exists, reuse its ARN.

### 4.2 Deployment role

On the free plan, `dev` plays the role of staging. Add to `terraform/environments/dev.tfvars`
(keep the earlier lines, including `api_image_uri`):

```hcl
github_repository        = "<owner>/<repo>"
github_environment       = "staging"
github_oidc_provider_arn = "arn:aws:iam::<account-id>:oidc-provider/token.actions.githubusercontent.com"
```
```powershell
terraform -chdir=terraform/environments apply "-var-file=dev.tfvars"
terraform -chdir=terraform/environments output -raw deploy_role_arn
```
Always apply with the same `dev.tfvars`: a missing variable makes Terraform remove what it controlled.

`github_environment` must equal the GitHub environment name **exactly** (`staging`), and `github_repository` must be
exactly `<owner>/<repo>`: the role only trusts that repository and environment. `output deploy_role_arn` prints
nothing until this apply has run. Before applying, check `terraform -chdir=terraform/environments workspace show`
(`default` = dev).

### 4.3 GitHub variables

Repository → Settings → Secrets and variables → Actions (and Settings → Environments).

| Scope | Variable | Value |
|---|---|---|
| Repository | `AWS_REGION` | `eu-north-1` |
| Environment `staging` | `DEPLOY_ROLE_ARN` | output `deploy_role_arn` |
| Environment `staging` | `ECR_REPOSITORY_URL` | output `ecr_repository_url` |
| Environment `staging` | `FUNCTION_NAME` | `recsys-dev-api` |
| Environment `staging` | `LAKE_BUCKET` | output `lake_bucket` |

Check the exact variable names against `cd.yml` before saving them.

**Use Variables, not Secrets.** A workflow reads variables as `${{ vars.NAME }}` and secrets as
`${{ secrets.NAME }}`; a value in the wrong place arrives empty, and a secret named `AWS_REGION` makes the deploy
jobs skip silently. These values are identifiers, not credentials. Check what the workflow reads:
```powershell
Select-String -Path .github/workflows/cd.yml -Pattern "vars\.|secrets\."
```
`AWS_REGION` goes under Settings → Secrets and variables → Actions → **Variables**; the other four under Settings →
Environments → `staging` → **Environment variables**.

Where the values come from (repository root):
| Variable | Source |
|---|---|
| `DEPLOY_ROLE_ARN` | `terraform -chdir=terraform/environments output -raw deploy_role_arn` (after 4.2) |
| `ECR_REPOSITORY_URL` | `terraform -chdir=terraform/environments output -raw ecr_repository_url` (no tag) |
| `FUNCTION_NAME` | `recsys-dev-api` |
| `LAKE_BUCKET` | `terraform -chdir=terraform/environments output -raw lake_bucket` (no `s3://`) |

### 4.4 Protect `production`

Create the `production` environment with yourself as **required reviewer**. When the job waits for
approval (Actions run → **Review deployments** → Reject), **reject** it: there is no production stack, and an
unprotected job would start and fail. In the environment settings, also restrict **Deployment branches** to `main`.

### 4.5 Check the workflow triggers

Which branches start CI and CD is written in the workflow files:
```powershell
Select-String -Path .github/workflows/ci.yml, .github/workflows/cd.yml -Pattern "branches|on:|environment"
```
Make sure it matches the flow in 1.1.

### 4.6 A real production environment (summary)

See deployment guide section 11.6 and 0.5. In short: `prod.tfvars` with `environment = "prod"`, its own SSM names
(`api_key_ssm_name`, `pseudonym_ssm_name`), `github_environment = "production"` and `extra_pull_ecr_arns`; a separate
Terraform workspace (or a separate AWS account); an OIDC provider in that account; and the four environment
variables with **production** values stored in the `production` GitHub environment. Always check
`terraform workspace show` and the resource names in the plan (`recsys-prod-...`) before applying.

---

## 5. Normal use

1. Push to a branch: CI runs.
2. Merge to the deployment branch: CD runs after CI passes.
3. CD builds the image with `--platform linux/amd64 --provenance=false`, pushes it, publishes a new
   Lambda version and calls `/health` on it.
4. Only if the smoke test passes, the alias `live` moves to the new version.

Things to remember:
- **ECR tags are immutable.** Each run needs a unique image tag (for example the commit SHA).
  Check that `cd.yml` does this; re-pushing an existing tag fails with `ImageAlreadyExistsException`.
- Terraform ignores later image and alias changes, so a later `terraform apply` will not undo a CD deployment.
- Each stored image consumes credits. ECR keeps the 10 most recent.
- **CD rebuilds the image from the `Dockerfile` on every deployment.** Unpinned dependencies can change between builds
  and break the API (this happened with `opentelemetry-api`; deployment guide 7.0). Pin them. The `/health` smoke test
  runs before the alias `live` moves, so a broken image is not served, but the run fails.
- CD deploys the model found in `models/champion/`. Retrain, approve and promote locally
  (Steps 5 and 6) and re-sync it to S3 first.

---

## 6. Rollback

Cloud API (versions are listed first, then the alias is moved):
```powershell
aws lambda list-versions-by-function --function-name recsys-dev-api --query "Versions[].[Version,LastModified]" --output table
scripts/rollback_lambda.sh recsys-dev-api <version>
# or, without the script:
aws lambda update-alias --function-name recsys-dev-api --name live --function-version <version>
```
For a production stack use `recsys-prod-api` instead (check you are in the production account: `aws sts get-caller-identity`).
This only rolls back the **cloud** API. The local registry is separate:
`python -m recsys.cli rollback --by "your name"`.

---

## 7. Troubleshooting

| Symptom | Likely cause and fix |
|---|---|
| Deploy jobs skipped | `AWS_REGION` is not set at repository level |
| `Not authorized to perform sts:AssumeRoleWithWebIdentity` | Wrong `github_repository` or `github_environment` in `dev.tfvars`, wrong OIDC ARN, or job not running in the `staging` environment. Re-apply Terraform after fixing |
| `AccessDenied` on ECR / Lambda / S3 | The deployment role lacks a permission named in the message |
| `NoSuchKey` or empty bundle download | `models/champion/` is missing or empty: run `aws s3 sync` (Step 7.2) |
| `ImageAlreadyExistsException` / tag immutable | Image tag reused: use a unique tag |
| Lambda: image manifest not supported | Build with `--provenance=false --platform linux/amd64` |
| `Permission denied` on `deploy_lambda.sh` | Run the `git update-index --chmod=+x` step and commit; `git ls-files --stage` must show `100755` |
| Variables are empty in the run, or deploy jobs skipped | Values were saved as **secrets**; create them as **variables** (4.3) |
| `output deploy_role_arn` prints nothing | Step 4.2 was not applied yet (GitHub settings missing from `dev.tfvars`) |
| Smoke test fails with a `500` after a CD build | The rebuilt image has incompatible dependency versions: pin them (deployment guide 7.0, 8.4) |
| Nothing runs after a push | Wrong branch for the `on:` trigger (4.5), or the push never reached GitHub (`git remote -v`, `git push`) |
| Smoke test on `/health` fails | Function URL needs an AWS signature (IAM); check the smoke test signs its request. Read `aws logs tail /aws/lambda/recsys-dev-api --since 15m` and allow for a cold start |
| `production` job fails | Expected on the free plan: reject its approval (4.4) |
| `ResourceNotFoundException` for the function | The API was never deployed by hand (Step 7) |

---

## 8. Clean-up

When you destroy the stack (deployment guide Step 12), also remove by hand:
- the GitHub OIDC provider, if no other project uses it;
- the GitHub environment variables, so CD does not try to deploy to a deleted stack
  (or unset `AWS_REGION` to skip the deploy jobs);
- your CLI access key.

---

## 9. Security checklist

- [ ] No AWS keys in GitHub: access is through OIDC only
- [ ] No `.env`, `terraform.tfstate`, `artifacts/` or `model_bundle/` committed
- [ ] `production` environment has a required reviewer and deployment branches restricted to `main`
- [ ] Staging and production use different variables, secrets (`/recsys/dev/...` vs `/recsys/prod/...`) and, ideally, different AWS accounts
- [ ] Dependencies are pinned, so CD builds the image you tested
- [ ] The deployment role is limited to what CD needs (ECR push, Lambda update, S3 read of `models/champion/`)
- [ ] `github_repository` is set to your exact `<owner>/<repo>`