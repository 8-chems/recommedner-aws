# AWS Deployment Guide (Local & Cloud)

This guide takes the recommender from an empty machine to a running API on AWS, while keeping local
execution working side by side. Every step says **where** to do it (browser console or PowerShell),
**what it does**, **what you should see**, and **what to do if it fails**.

- **Region:** `eu-north-1` (Europe, Stockholm)
- **Account:** AWS free plan
- **Streaming:** off (Kinesis is not available to this account). See [Appendix A](#appendix-a--streaming-later-not-on-the-current-account).
- **System:** Windows, with the PowerShell terminal inside Antigravity (the prompt starts with `PS`).

> **Before you apply anything:** read every `terraform plan`, check that your budget e-mail is right,
> and tear everything down ([Step 12](#12-destroy-clean-up-aws-resources)) when you finish testing.

> **Verification status.** The local pipeline and tests have been run. `terraform validate` passes and
> `terraform plan` succeeds against a local AWS mock (OpenTofu 1.9, AWS provider 5.100). Steps 1 to 8 have
> since been run on a **real AWS account** (`eu-north-1`, free plan, December 2026): the base stack and the
> API were applied, the image was built and pushed, and the Lambda answered. The first image returned
> HTTP 500 on every request because of a dependency mismatch (Steps 7.0 and 8.4); the pin that fixes it was
> confirmed in a test container, and the redeployed image is **pending confirmation**. **Not yet run on a
> real account:** Athena queries (Step 9), GitHub CI and CD (Step 11), QuickSight, the SageMaker registry,
> the destroy step, and any production stack. "Expected" output below describes what the code should
> produce. If a real run differs, trust the real error message and the Troubleshooting table
> ([Step 14](#14-troubleshooting)).

---

## How to read this guide

| Convention | Meaning |
|---|---|
| **Console** | The AWS website in your browser (`https://console.aws.amazon.com/`) |
| **PowerShell** | The terminal inside Antigravity. Prompt starts with `PS` |
| `powershell` code block | Commands you type or paste, one block at a time |
| `# comment` inside a block | An explanation or a prompt shown to you. **Do not type it** |
| `<something>` | A placeholder: replace it, including the angle brackets, with your real value |
| "Repository root" | The folder `recommender-aws/`. Unless a step says otherwise, run commands from there |
| "Expected" | What the code should print. Small differences (ids, dates, timings) are normal |

Three habits that prevent most problems:
1. **Variables last only for the current terminal.** After opening a new terminal, set `PYTHONPATH`,
   `AWS_REGION` and any `$BUCKET`, `$REPO`, `$URL` variable again (Steps 1.3, 2.3, 4.5).
2. **Always use the same `dev.tfvars`** with Terraform (Step 4.1).
3. **Never paste secrets** (access keys, API key, pseudonym key) into a chat, a file in Git, or `.env`.

### Start of every session (new terminal)
Variables and the activated environment disappear when a terminal closes. At the start of every session
run this block (adjust the path; `$URL` and `$env:API_KEY` only work after Step 7.2):
```powershell
cd "G:\git projects\deep-learning-recommender-aws-v2\recommender-aws"
.\.venv\Scripts\Activate.ps1
$env:PYTHONPATH = "src"
$env:AWS_REGION = "eu-north-1"
$env:AWS_DEFAULT_REGION = "eu-north-1"
terraform -chdir=terraform/environments workspace show     # must print: default (= dev). See 0.5
$REPO     = terraform -chdir=terraform/environments output -raw ecr_repository_url
$REGISTRY = $REPO.Split('/')[0]
$BUCKET   = terraform -chdir=terraform/environments output -raw lake_bucket
$URL      = (terraform -chdir=terraform/environments output -raw api_url).TrimEnd("/")
$env:API_KEY = aws ssm get-parameter --name /recsys/dev/api-key --with-decryption --query Parameter.Value --output text
```
`terraform output` answers for the **current workspace**, so the `workspace show` line also tells you
which environment the variables point to.

**Red error text is not always an error.** Python, Docker and pip write warnings to the error stream, and
PowerShell shows them as a long red `NativeCommandError` block. The pip "running as root" warning and the
"new release of pip is available" notice are harmless. Read the **last line** for the real message.

### Known first-run pitfalls (read once)
| Symptom | Cause | Where |
|---|---|---|
| `docker login ... --password-stdin` seems frozen | It is waiting for a password that nobody pipes in | 7.1 |
| ECR login `400 Bad Request` | PowerShell alters the piped password | 7.1 |
| `docker push` looks frozen, or ECR still lists nothing | Slow upload or a stalled push; the image is not in ECR until the digest line appears | 7.1 |
| API returns `500`, log shows `get_logger() takes 1 positional argument` | Unpinned dependencies picked incompatible versions | 7.0, 8.4 |
| First API call is slow or times out | Cold start (about 10 s init limit) | 8.2 |
| `only a VALIDATED version can be approved` | The version is already `CHAMPION` or was `REJECTED` | 6 |
| Athena **Run** button is greyed out | Wrong region, workgroup or database | 9.3 |
| GitHub values added as secrets do not work | The workflow reads **variables** | 11.5 |
| `output deploy_role_arn` prints nothing | Step 11.4 was not applied yet | 11.4 |
| Resources from `dev` and `prod` get mixed up | Wrong tfvars file or Terraform workspace | 0.5 |


---

## Contents
0. [Overview](#0-overview)
1. [Requirements & prerequisites](#1-requirements--prerequisites)
2. [AWS account setup & login](#2-aws-account-setup--login)
3. [Secrets](#3-create-secrets-in-ssm-parameter-store)
4. [Base infrastructure](#4-provision-the-base-infrastructure-with-terraform)
5. [Train locally](#5-train-a-model)
6. [Register, approve, promote, export](#6-register-approve-promote-and-export-the-champion)
7. [Deploy the API](#7-build-push-and-deploy-the-api)
8. [Test the live API](#8-online-tests-against-live-aws)
9. [Analytics: Athena and QuickSight](#9-analytics-athena-and-quicksight)
10. [Updates, rollback, SageMaker governance](#10-updates-rollback-and-sagemaker-governance)
11. [GitHub Actions CD](#11-github-actions-cd-optional)
12. [Destroy](#12-destroy-clean-up-aws-resources)
13. [Daily routine and local execution](#13-daily-routine-and-running-locally-side-by-side)
14. [Troubleshooting](#14-troubleshooting)
15. [Reference](#15-reference)
- [Appendix A: Streaming](#appendix-a--streaming-later-not-on-the-current-account)
- [Appendix B: SageMaker training and helper scripts](#appendix-b--sagemaker-training-and-python-helper-scripts-files-to-check)

---

## 0. Overview

### 0.1 What runs where

```mermaid
flowchart LR
  subgraph PC["Your computer"]
    D[Data: synthetic or MovieLens] --> F[Features] --> T[Training + MLflow]
    T --> R[Local registry: gates, approval, champion] --> B[model_bundle/]
    SH[Streamlit shop / traffic simulator] --> EV[Local event files]
  end
  subgraph AWS["AWS eu-north-1"]
    ECR[(ECR image)] --> L[Lambda API + function URL]
    S3[(S3 lake)] --> ATH[Athena + Glue catalogue] --> QS[QuickSight, optional]
    L --> CW[CloudWatch logs, alarms, budget]
    SSM[SSM secrets] -. read at apply time .-> L
  end
  B -- docker build/push --> ECR
  B -- s3 sync --> S3
  EV -- upload_events.py --> S3
```

In one sentence: **you train and approve a model on your computer, package it into a Docker image, and
AWS runs that image as a small web API.**

| Functionality | Where | Step |
|---|---|---|
| Ingestion, features, training, evaluation, MLflow | Local | 5 |
| Champion registry, promotion gates, rollback | Local | 6 |
| Recommendation API | AWS Lambda (and local uvicorn) | 7, 8 |
| Data lake, image registry | AWS S3, ECR | 4 |
| KPI queries | AWS Athena | 9 |
| Dashboards | Streamlit local; QuickSight optional | 9, 13 |
| Alarms and budget | AWS CloudWatch, Budgets | 4 |
| Model governance record | SageMaker Model Registry, optional | 10 |
| Continuous delivery | GitHub Actions, optional | 11 |
| Airflow, A/B analysis, drift report | Local | 13 |
| Streaming (Kinesis, Firehose, processor, DynamoDB, SQS) | Not deployed | Appendix A |
| MWAA | Not possible yet: DAG tasks share a local disk | - |
| Redshift | Skipped: no tables are loaded into it | - |

### 0.2 The path at a glance

| Step | Where | What you do | Creates something in AWS? |
|---|---|---|---|
| 1 | PowerShell | Install tools, create the Python environment, run tests | No |
| 2 | Console + PowerShell | Secure the account, create a working user and key, configure the CLI | A user and a key |
| 3 | PowerShell | Store two secrets | Two SSM parameters |
| 4 | PowerShell | Terraform creates bucket, image registry, Athena, alerts, budget | Yes (about 14 resources) |
| 5-6 | PowerShell | Train, approve and export a model | No |
| 7 | PowerShell | Build and push the image, deploy the API | Image, Lambda, alarms, dashboard |
| 8 | PowerShell | Call the live API | No |
| 9 | PowerShell + Console | Upload events, query in Athena | Objects in S3 |
| 10-11 | PowerShell + GitHub | Updates, rollback, optional CD | Optional |
| 12 | PowerShell + Console | **Delete everything** | Removes resources |

### 0.3 What you lose without streaming
- The cloud API recommends from the **history stored in the model bundle**. New clicks do not change it.
- `POST /events` in the cloud writes to temporary Lambda storage, so **events are lost**. Do not use it there.
- Analytics events are produced locally and uploaded in batches (Step 9).

### 0.4 Words used in this guide
| Word | Meaning |
|---|---|
| Bundle | Folder with the model and what is needed to serve it: `model.pt`, `arrays.npz`, `meta.json`, `histories.json` |
| Champion | The one approved model currently in service for an environment |
| Challenger | A candidate compared with the champion |
| Environment | `dev`, `staging` or `prod`; AWS names start with `recsys-<env>` |
| Terraform | A tool that creates AWS resources from text files, so they can be listed, changed and deleted together |
| Terraform plan / apply | `plan` shows what would change and changes nothing; `apply` does it |
| Terraform state | Terraform's record of what it created. Losing it means cleaning up by hand |
| ARN | The full identifier of an AWS resource |
| IAM | AWS's users and permissions service. **Root** is the all-powerful sign-up account; an **IAM user** is a normal account you create |
| Access key | An id + secret pair that lets a program (the CLI) act as an IAM user |
| S3 / ECR | File storage / Docker image storage |
| Lambda | Runs your code on demand without a server. Here it runs the API from a Docker image |
| Function URL / alias | The web address of the Lambda / a movable pointer (`live`) to one Lambda version |
| SSM Parameter Store | AWS's place for small secrets |
| Athena / Glue | SQL queries over files in S3 / the table definitions Athena uses |
| SNS | AWS's notification service (sends the alarm e-mails) |
| Cold start | The slow first call while Lambda loads the model |

### 0.5 Environments: local, dev, staging, production

Four different things are called "environment". Keep them apart:

| Word | What it is | Where it is set |
|---|---|---|
| **Local** | Your computer: `data/lake/`, `artifacts/`, the local registry. No AWS | Nothing to set |
| **Terraform environment** | The name suffix of every AWS resource: `environment = "dev"` gives `recsys-dev-...` | `environment` in the tfvars file |
| **Git branch** | A line of code history (`main`, `feature/...`) | Git |
| **GitHub environment** | A named deployment target in GitHub with its own variables and approval rules (`staging`, `production`) | GitHub → Settings → Environments |

**On your free plan there is exactly one AWS stack: the Terraform environment `dev`.** The GitHub
environment `staging` deploys to it. A GitHub environment `production` exists only as a safeguard, and
its job must be rejected (Step 11.5), because no production stack exists.

#### Dev now, production later

| | **dev** (this account today) | **prod** (a later, paid setup) |
|---|---|---|
| Terraform settings file | `dev.tfvars` | `prod.tfvars` |
| `environment` in the file | `"dev"` | `"prod"` |
| Terraform state | The `default` workspace (`terraform.tfstate`) | Its own workspace `prod`, or a separate AWS account (see below) |
| AWS names | `recsys-dev-api` (Lambda and ECR), `recsys-dev-lake-<account-id>`, `recsys-dev-alerts` | `recsys-prod-api`, `recsys-prod-lake-<account-id>`, `recsys-prod-alerts` |
| Secrets in SSM | `/recsys/dev/api-key`, `/recsys/dev/pseudonym-key` | `/recsys/prod/...`, **and** set `api_key_ssm_name` / `pseudonym_ssm_name` in `prod.tfvars` |
| GitHub environment | `staging` | `production` |
| GitHub variables | Stored in the `staging` environment | Own values, stored in the `production` environment |
| Who may deploy | Any push that passes CI, once `AWS_REGION` is set | Only after a required reviewer approves |
| Local registry commands | `--env dev` (the default) | `--env prod` |
| Model bundle in S3 | `s3://recsys-dev-lake-.../models/champion/` | Its own bucket, its own `models/champion/` |
| Rollback | `scripts/rollback_lambda.sh recsys-dev-api <version>` | `scripts/rollback_lambda.sh recsys-prod-api <version>` |
| Budget | `monthly_budget_usd = 5` | A higher amount you choose |

#### Terraform rules (these prevent the expensive mistakes)
1. **One settings file per environment, and always pass it** with `"-var-file=..."`. A missing line or flag
   makes Terraform delete what it controlled.
2. **Before every `plan`, `apply` or `destroy`, check where you are:**
   ```powershell
   terraform -chdir=terraform/environments workspace show
   ```
   Then read the plan: every resource name must say `recsys-dev` (or `recsys-prod`, never a mix).
3. **Never apply `dev.tfvars` in the `prod` workspace, or the reverse.** Switch deliberately:
   ```powershell
   terraform -chdir=terraform/environments workspace list
   terraform -chdir=terraform/environments workspace new prod        # once
   terraform -chdir=terraform/environments workspace select prod
   terraform -chdir=terraform/environments workspace select default  # back to dev
   ```
   With the default local state, extra workspaces keep their own state files beside the default one
   (in a `terraform.tfstate.d` folder). They contain secrets: never commit them.
4. **Secrets are per environment.** The defaults of `api_key_ssm_name` and `pseudonym_ssm_name` point to
   `/recsys/dev/...`. A prod stack that forgets to override them would read the dev secrets.
5. **Create the GitHub OIDC provider once per AWS account**, not once per environment (Step 11.3).
6. **Best practice: production in a separate AWS account.** It isolates cost, permissions and mistakes.
   Creating an AWS Organization upgrades you to the paid plan (Step 2.1). Use a CLI profile per account:
   ```powershell
   aws configure --profile prod                 # key of a user in the prod account
   $env:AWS_PROFILE = "prod"                    # this terminal now acts in the prod account
   aws sts get-caller-identity                  # the Account must be the prod account
   Remove-Item Env:AWS_PROFILE                  # back to the default (dev) account
   ```

#### Git and GitHub rules
1. **Recommended branch model** (check that your workflows match it: `Select-String -Path .github/workflows/*.yml -Pattern "branches|on:"`):
   - Work on a **feature branch** and open a **pull request**: CI runs and must pass.
   - **Merging into `main`** triggers CD to **staging** (your `dev` stack).
   - **Production** deploys only after the required reviewer approves the run.
2. **GitHub variables belong to an environment.** `DEPLOY_ROLE_ARN`, `ECR_REPOSITORY_URL`,
   `FUNCTION_NAME` and `LAKE_BUCKET` have different values in `staging` and `production`. They are
   **variables**, not secrets (Step 11.5).
3. **`github_environment` in the tfvars file must equal the GitHub environment name exactly**
   (`staging` or `production`). The deployment role is built for that repository and environment, so a
   typo means `AssumeRoleWithWebIdentity` is refused.
4. **Protect `production`:** required reviewers, and in the environment settings restrict
   **Deployment branches** to `main`.
5. **Never put an environment's secrets in the repository** (`.env`, state files, keys).

#### Before you run anything: five checks
| Check | Command or place |
|---|---|
| Which AWS account? | `aws sts get-caller-identity` |
| Which region? | `$env:AWS_REGION` must be `eu-north-1` |
| Which Terraform environment? | `terraform -chdir=terraform/environments workspace show` |
| Which settings file? | You typed `"-var-file=dev.tfvars"` (or `prod.tfvars`) |
| Do the names in the plan match? | `recsys-dev-...` or `recsys-prod-...`, never both |

---

## 1. Requirements & prerequisites

Nothing in this step touches AWS. Fix every problem here first: local failures are free to debug, cloud
failures are not.

### 1.1 Install the tools

**Where:** PowerShell. If you do not have a terminal open, open the integrated terminal of Antigravity
(usually the Terminal menu, or the keyboard shortcut Ctrl+`). If the prompt does not start with `PS`,
open a **PowerShell** terminal (not Command Prompt or Git Bash).

```powershell
winget install Python.Python.3.11       # skip if you already have Python 3.11 or newer
winget install Amazon.AWSCLI            # the "aws" command
winget install Hashicorp.Terraform      # the "terraform" command
winget install Docker.DockerDesktop     # needs WSL 2; may ask to restart Windows
winget install Git.Git                  # only needed for Step 11
```
Accept any prompts (agreements, administrator permission). Docker Desktop may need a Windows restart:
do it, then start Docker Desktop and make sure it is **running and not paused** (whale icon in the tray).

**Close Antigravity completely and reopen it** so its terminal sees the new `PATH`; a new terminal tab
may not be enough.

Without `winget`, download the installers:
- AWS CLI v2: `https://awscli.amazonaws.com/AWSCLIV2.msi`
- Terraform: `https://developer.hashicorp.com/terraform/install`
- Docker Desktop: `https://www.docker.com/products/docker-desktop/`

### 1.2 Check every tool
```powershell
python --version       # 3.11 or newer
aws --version          # aws-cli/2.x
terraform --version    # 1.6 or newer
docker info            # must print server details, not a connection error
```
Each command must print a version. `... is not recognized as a command` means that tool is not on the
`PATH`: close and reopen Antigravity, then retry. `docker info` printing an error about connecting means
Docker Desktop is not running.

### 1.3 Python environment
**Where:** PowerShell, from the repository root (`recommender-aws/`). Quote paths that contain spaces.

```powershell
cd "G:\git projects\deep-learning-recommender-aws-v2\recommender-aws"   # use your own path
python -m venv .venv                 # creates a private Python environment; skip if .venv exists
.\.venv\Scripts\Activate.ps1         # activates it: the prompt now starts with (.venv)
pip install -r requirements-dev.txt  # installs the project dependencies (slow the first time: PyTorch)
$env:PYTHONPATH = "src"              # lets Python find the "recsys" package
```
If PowerShell refuses to run the activation script:
`Set-ExecutionPolicy -Scope Process -ExecutionPolicy RemoteSigned` (it applies only to this terminal), then
run the activation line again.

**In every new terminal** repeat the `cd`, the activation line and the `$env:PYTHONPATH` line.

### 1.4 Check the project before touching AWS
```powershell
pytest
```
All tests should pass; the Airflow DAG test is skipped when Airflow is not installed. If something fails,
fix it now.

### 1.5 Project map
| Path | Content |
|---|---|
| `src/recsys/` | Application code |
| `configs/base.yaml` | Data source, model settings, serving rules |
| `configs/promotion.yaml` | Promotion gates (illustrative thresholds) |
| `configs/experiment.yaml` | A/B test definition |
| `scripts/` | Export, upload, API call, simulation, deploy |
| `app/streamlit_app.py` | Demo shop |
| `terraform/environments/` | What you run `terraform` on |
| `terraform/modules/` | Reusable building blocks |
| `Dockerfile` | Targets `api` (local) and `lambda` (cloud) |
| `.github/workflows/` | CI and CD |

---

## 2. AWS account setup & login

### 2.1 Free plan rules to know
- The free plan ends **after six months or when the credits are used**, whichever comes first. The
  account then closes; AWS keeps the content 90 days so you can upgrade.
- **Joining or creating an AWS Organization upgrades you to the paid plan automatically.** Organisation-level
  IAM Identity Center (SSO) needs one, so this guide does not use `aws sso login`.
- Some services are not available. If you see `SubscriptionRequiredException` or a free-plan message,
  skip that optional step.
- Usage consumes credits. "Free plan" does not mean every action costs nothing.

Source: `https://docs.aws.amazon.com/awsaccountbilling/latest/aboutv2/free-tier-plans.html`

### 2.2 Create a working user (AWS web console)

**Goal:** stop using the *root* account and do all work as a normal *IAM user*. The root account is the
e-mail and password you signed up with: it can do anything, including closing the account. You secure it
once, then stop using it. You then create an *access key* for the IAM user; the terminal uses it in 2.3.

#### A. Sign in as root and secure it
1. Open **https://console.aws.amazon.com/** in your browser.
2. Choose **Root user** (not "IAM user"), enter the **e-mail you used to create the AWS account**, click
   **Next**, solve the captcha if shown, then enter the password and click **Sign in**.
   - Forgot the password: click **Forgot password?** on the password screen; AWS e-mails a reset link.
   - Not sure which e-mail: search your inbox for the "Welcome to Amazon Web Services" message.
   - If the page asks for an "Account ID or alias" and a user name, you are on the IAM-user login: go back
     and pick **Root user**.
3. Check the **region** selector (top right, next to your account name). Choose **Europe (Stockholm)
   eu-north-1**. Do this again in every console session: many pages show only the selected region.
4. Click your account name (top right) → **Security credentials**.
5. Under **Multi-factor authentication (MFA)** choose **Assign MFA device**, pick an authenticator app,
   scan the QR code and enter two consecutive codes.
6. Note your **12-digit account ID** (shown in the same menu). You need it for the user sign-in URL.

Do **not** create access keys for root.

#### B. Create the IAM user
1. Open the **IAM** service (search "IAM" in the top search bar) → **Users** → **Create user**.
2. User name: `recsys-admin` (or any name).
3. Tick **Provide user access to the AWS Management Console** → **I want to create an IAM user** → set a
   password. Console access is needed later for Athena, CloudWatch and QuickSight.
4. Permissions: **Attach policies directly** → tick `AdministratorAccess`. This is acceptable only for a
   personal learning account. A narrower setup needs rights on S3, ECR, IAM, SSM, Lambda, CloudWatch,
   Logs, SNS, Budgets, Glue and Athena (plus SageMaker or QuickSight if you use them).
5. Create the user, then open it → **Security credentials** → **Assign MFA device** and repeat the
   authenticator-app setup.
6. From now on, sign in to the console **as this user** with the account sign-in URL
   `https://<your-12-digit-account-id>.signin.aws.amazon.com/console` (choose "IAM user"), not as root.

> **Billing pages.** By default an IAM user cannot see Billing, which Steps 12 and 15.5 ask you to check.
> If the Billing console is denied, sign in as root once: account name → **Account** → **IAM user and
> role access to Billing information** → **Edit** → **Activate**.

#### C. Create the access key for the terminal
1. Signed in as the IAM user: IAM → Users → your user → **Security credentials** → **Create access key**.
2. Use case: **Command Line Interface (CLI)**; tick the confirmation box and continue.
3. Copy the **Access key ID** (starts with `AKIA`) and the **Secret access key**. The secret is shown
   **only once**.

Never commit the key, paste it in a chat or store it in `.env`. Delete it when you finish (Step 12).

If you already have a paid account with SSO configured, `aws configure sso` then `aws sso login` is
preferable to long-lived keys.

### 2.3 Configure the CLI (PowerShell)

**Goal:** give the terminal the user's key so that `aws`, `terraform` and the Python scripts act as that
user, in the right region.

#### A. Save the credentials (once; stored in `C:\Users\<you>\.aws\`)
Run `aws configure` and answer the four prompts. The comments below are the prompts, not commands:

```powershell
aws configure
# AWS Access Key ID:     <the AKIA... value from 2.2 C>
# AWS Secret Access Key: <the secret from 2.2 C>
# Default region name:   eu-north-1
# Default output format: json
```

#### B. Set the region for Python scripts (every new terminal)
```powershell
$env:AWS_REGION = "eu-north-1"
$env:AWS_DEFAULT_REGION = "eu-north-1"
```

#### C. Check who you are
```powershell
aws sts get-caller-identity
```
Expected: JSON with `UserId`, `Account` (your 12-digit ID) and `Arn`.

| Result | Meaning and fix |
|---|---|
| `Arn` ends in `user/<your user name>` | Correct, continue |
| `Arn` ends in `:root` | You used root keys. Delete them in the console and redo 2.2 C with the IAM user |
| `Unable to locate credentials` | Run `aws configure` again |
| `InvalidClientTokenId` / `SignatureDoesNotMatch` | Copy-paste error in the key or secret (extra space, missing character): run `aws configure` again |

To remove the credentials from your computer when you finish: delete the access key in the console and
delete `C:\Users\<you>\.aws\credentials`.

---

## 3. Create secrets in SSM Parameter Store

**What this does:** generates two random secrets and stores them encrypted in AWS (SSM Parameter Store).
You never see or type them. Terraform reads them **at apply time** in Step 7, so create them first.

| Parameter | Used for |
|---|---|
| `/recsys/dev/api-key` | Value clients send in the `x-api-key` header |
| `/recsys/dev/pseudonym-key` | Keyed hash that replaces user ids in logs and analytics |

**Where:** PowerShell, venv active, region set (Steps 1.3 and 2.3).
```powershell
foreach ($n in "api-key","pseudonym-key") {
  $v = python -c "import secrets; print(secrets.token_hex(24))"       # random 48-character value
  aws ssm put-parameter --type SecureString --name "/recsys/dev/$n" --value $v
}
```
Expected: for each parameter, JSON containing `"Version": 1`.

Check that both exist (this prints names only, not values):
```powershell
aws ssm describe-parameters --query "Parameters[?starts_with(Name,'/recsys/')].Name"
```
Expected: a list with `/recsys/dev/api-key` and `/recsys/dev/pseudonym-key`.

- `ParameterAlreadyExists` means it is already there. Replace it deliberately with `--overwrite`.
- Changing the pseudonym key changes every pseudonym, so old and new analytics no longer join.
- You can also see them in the console: Systems Manager → Parameter Store (region Stockholm).

---

## 4. Provision the base infrastructure with Terraform

**What this does:** creates the always-there parts: an S3 bucket, an image registry (ECR), the Athena and
Glue setup, e-mail alerts and a budget. The API itself comes in Step 7.

### 4.1 Settings file
**Where:** open `terraform/environments/dev.tfvars` in the editor and replace its whole content with:
```hcl
environment        = "dev"
region             = "eu-north-1"
alert_email        = "you@example.com"   # CHANGE to your real e-mail
monthly_budget_usd = 5
enable_streaming   = false
```
| Line | Meaning |
|---|---|
| `environment` | Name suffix: AWS resources become `recsys-dev-...` |
| `region` | Stockholm |
| `alert_email` | Where alarms and budget warnings are sent (you must confirm it, see 4.4) |
| `monthly_budget_usd` | Budget amount in USD; warns at 80% |
| `enable_streaming` | Keep `false`: Kinesis is unavailable on this account |

Putting settings in the file avoids repeating `-var` flags. A flag you forget on a later apply makes
Terraform **delete** the resources it controlled. Never put secrets in this file.

`dev.tfvars` is for the `dev` stack only. A production stack gets its own `prod.tfvars` and its own
Terraform workspace: see 0.5 and Step 11.6. Before every `plan` or `apply`, check
`terraform -chdir=terraform/environments workspace show` (it must say `default` for dev).

### 4.2 Remote state (optional)
By default the state is a local file, `terraform/environments/terraform.tfstate`. After Step 7 it
contains the API key. Do not commit or share it. To store it remotely, create a versioned, encrypted
S3 bucket yourself, copy `backend.tf.example` to `backend.tf`, set the bucket name and region, then
run `terraform init -migrate-state`. Skip this when you are only testing.

### 4.3 Init, plan, apply
**Where:** PowerShell. **Keep the quotes around `-var-file=...`**, otherwise PowerShell splits it at the dot.
```powershell
cd terraform/environments
terraform init                          # downloads the AWS provider
terraform validate                      # checks the files are consistent
terraform plan "-var-file=dev.tfvars"   # shows what WOULD be created; changes nothing
terraform apply "-var-file=dev.tfvars"  # creates it; type yes when asked
cd ../..                                # back to the repository root
```
What to expect:
- `init` ends with "Terraform has been successfully initialized".
- `validate` prints "Success! The configuration is valid".
- `plan` ends with a line like `Plan: 14 to add, 0 to change, 0 to destroy.` (about 14).
- `apply` shows the plan again and asks `Enter a value:`. Type `yes` and press Enter. It ends with
  "Apply complete!".

**Read the plan before typing yes.** Check that:
- there is nothing named Kinesis, Firehose, MWAA or Redshift;
- the region is `eu-north-1`;
- the summary adds about 14 resources and destroys none.

### 4.4 What gets created
| Resource | Name | Purpose |
|---|---|---|
| S3 bucket | `recsys-dev-lake-<account-id>` | Data and model files; encrypted, private, TLS only |
| ECR repository | `recsys-dev-api` | API images; immutable tags, 10 kept |
| Glue database / table | `recsys_dev` / `recommendation_events` | Table definition for Athena |
| Athena workgroup | `recsys-dev` | Query settings; 1 GB scan limit per query |
| SNS topic + e-mail | `recsys-dev-alerts` | Alarm notifications |
| Budget | `recsys-dev-monthly` | Warns at 80% of the monthly amount |

API alarms and the CloudWatch dashboard appear in Step 7.

**Confirm the SNS e-mail.** AWS sends "AWS Notification - Subscription Confirmation" to `alert_email`.
Open it and click **Confirm subscription**, or no alarm will ever reach you (check the spam folder).
The budget counts usage even when credits pay for it. It warns; it does **not** stop spending.

### 4.5 Keep the outputs
**Where:** PowerShell, repository root. Save the names Terraform created into variables:
```powershell
$BUCKET = terraform -chdir=terraform/environments output -raw lake_bucket
$REPO   = terraform -chdir=terraform/environments output -raw ecr_repository_url
$BUCKET; $REPO
aws s3 ls "s3://$BUCKET/"          # empty, and no error
```
`-chdir=...` tells Terraform to work in that folder without you changing directory. The last command
lists the bucket: **no output and no error** is the correct result for a new bucket.
These variables disappear when the terminal closes: run the first two lines again in a new terminal.

---

## 5. Train a model

**What this does:** trains four models on your computer and compares them. It uses no AWS resources.
(For SageMaker training see [Appendix B](#appendix-b--sagemaker-training-and-python-helper-scripts-files-to-check).)

### 5.1 Choose the data
`configs/base.yaml` → `data.source`:
- `synthetic` (default): generated data. Good for testing the plumbing, meaningless as a result.
- `movielens`: run `python scripts/download_movielens.py` first and read the dataset licence.

### 5.2 Run the pipeline
**Where:** PowerShell, repository root, venv active, `$env:PYTHONPATH = "src"` set.
```powershell
python -m recsys.cli ingest      # bronze CSV -> validated silver Parquet
python -m recsys.cli features    # temporal split and gold features
python -m recsys.cli train       # popularity, item-item, matrix factorisation, Two-Tower
```
| Command | Look for | Files |
|---|---|---|
| `ingest` | `"passed": true`, a `dataset_version` | `data/lake/silver/` |
| `features` | non-zero `train`, `val`, `test` | `data/lake/gold/` |
| `train` | a `run_id`, a `bundle` path, test metrics | `artifacts/runs/<run_id>/` |

Training can take a while. Run the three commands in this order; each needs the previous one.

### 5.3 Check the results before going further
Open `artifacts/runs/<run_id>/comparison.csv` and `comparison.png`. To browse experiments:
```powershell
mlflow ui --backend-store-uri sqlite:///artifacts/mlflow.db     # then open http://localhost:5000
```
Stop it with Ctrl+C. Be suspicious if the Two-Tower does not beat popularity.

---

## 6. Register, approve, promote, and export the champion

**What this does:** runs the local approval process and produces `model_bundle/`, the folder that goes
into the Docker image. Nothing is sent to AWS yet.

**Where:** PowerShell, repository root.
```powershell
python -m recsys.cli register                 # tests the new model against the gates
python -m recsys.cli status                   # copy model_version; stage must be VALIDATED
python -m recsys.cli approve --version <model_version> --by "your name"
python -m recsys.cli promote --version <model_version> --by "your name"
python scripts/export_champion.py             # writes model_bundle/
Get-ChildItem model_bundle                    # lists the exported files
```
Replace `<model_version>` with the value printed by `status`. `--by` only records a name (it is not a
login): type a real label such as `--by "your-name"`, not a placeholder you copied.

#### Which version do I use?
`status` prints every registered version with a `stage`. Look at the `"stage"` line of each:

| `stage` | Meaning | What to do |
|---|---|---|
| `VALIDATED` | Passed the gates, waiting for you | **This is the one to approve and promote.** Copy its `model_version` (format like `20261204-150220-141840`) |
| `CHAMPION` | Already approved and in service | Nothing to approve. Go straight to `export_champion.py` |
| `REJECTED` | Failed a gate (see `failed_gates`) | Cannot be approved. See below |
| `ARCHIVED` | Replaced by a newer champion | Ignore |

The top-level `"champion"` field at the end of the output names the current champion.

#### "only a VALIDATED version can be approved"
```
recsys.registry.local.RegistryError: only a VALIDATED version can be approved
```
This means the version you passed is **not** in stage `VALIDATED`. It is not a typing or quoting problem:
adding quotes or retyping the version changes nothing. Check its `stage` in `status`:

- **`CHAMPION`:** you already approved and promoted it earlier. Skip `approve` and `promote`.
- **`REJECTED`:** the model failed a gate. The usual cause is `recall does not improve over champion`,
  which is **normal when you retrain on identical data**: the new model scores exactly like the
  champion, so it can never beat it. A new champion needs a model that really improves, for example a
  different data source (`movielens`) or different settings in `configs/base.yaml`.
- **No `VALIDATED` entry at all:** run `python -m recsys.cli train`, then `register` again.

In PowerShell the error is wrapped in a long red `NativeCommandError` block. That is only how PowerShell
displays Python's output: the real message is the last line, starting with `recsys.registry.local.RegistryError`.

#### If you already have a champion
You do not need a new model. Skip `approve` and `promote` and run:
```powershell
python scripts/export_champion.py
Get-ChildItem model_bundle
```
Then continue with Step 7.

`model_bundle/` must contain `model.pt`, `arrays.npz`, `meta.json`, `histories.json`.

**Lifecycle:** `VALIDATED` → `APPROVED` → `CHAMPION` → `ARCHIVED`, or `REJECTED`.

**Why a model may be rejected** (`failed_gates`):
| Message | Meaning |
|---|---|
| recall does not improve over champion | Normal when you retrain on identical data |
| ndcg regressed beyond tolerance | Ranking got worse |
| coverage below minimum | Too few distinct items recommended |
| p95 latency above threshold | Scoring too slow on this machine |
| data quality did not pass | Fix the input data |

Roll the local champion back with `python -m recsys.cli rollback --by "your name"`.

---

## 7. Build, push and deploy the API

**What this does:** packages the app and the model into a Docker image, uploads it to ECR, and tells
Terraform to create the Lambda function that runs it. The model is **inside the image**.

**Before you start:** Docker Desktop is running, `model_bundle/` exists (Step 6), and the SSM secrets
exist (Step 3).

### 7.0 Pin the Python dependencies (before the first build)
**Lesson from the first real deployment.** The image was built with the newest version of every package.
`fastapi 0.165.1` pulled `opentelemetry-api 1.46.0`, and every API request then crashed with HTTP 500
(`TypeError: get_logger() takes 1 positional argument ...`). Local tests had passed because the local
machine had `opentelemetry-api 1.45.3`. Tags are immutable and a push is slow, so a bad image costs a
new tag and a new upload. Pin the versions first.

1. Find the file that the `lambda` target installs from:
   ```powershell
   Select-String -Path Dockerfile -Pattern "FROM|AS |pip|requirements"
   ```
2. Read the versions that work on your machine:
   ```powershell
   pip list | Select-String -Pattern "fastapi|starlette|pydantic|opentelemetry|mangum|numpy|torch"
   ```
3. In that file, pin them with `==`. Versions that worked together on 6 December 2026:
   ```
   fastapi==0.165.1
   starlette==1.10.0
   pydantic==2.14.4
   opentelemetry-api==1.45.3
   ```
   Pin whatever `pip list` shows on your machine; keep the packages the file already lists.
4. After a build, compare the image with your machine:
   ```powershell
   docker run --rm --entrypoint python "${REPO}:api-v1" -m pip list
   ```
   (use the tag you just built). Any difference in the packages above is the first suspect if the API
   fails. Step 8.4 shows how to test a fix in a throwaway container before pushing.

### 7.1 Build and push
**Where:** PowerShell, repository root. Docker Desktop must show "running".

**A. Log in to ECR.** This lets Docker upload to your private registry (valid about 12 hours).
```powershell
$REPO     = terraform -chdir=terraform/environments output -raw ecr_repository_url
$REGISTRY = $REPO.Split('/')[0]          # the registry host name, before the first "/"
$BUCKET   = terraform -chdir=terraform/environments output -raw lake_bucket

cmd /c "aws ecr get-login-password --region eu-north-1 | docker login --username AWS --password-stdin $REGISTRY"
```
Expected: `Login Succeeded` (a warning about unencrypted credentials is normal).
- The `|` is what feeds the password to `docker login`. Running `docker login ... --password-stdin` on its
  own **waits forever**, which looks like a frozen terminal: press Ctrl+C.
- A plain PowerShell pipe gives `400 Bad Request` because PowerShell alters the password text. Running the
  pipe inside `cmd /c` avoids it. PowerShell expands `$REGISTRY` before `cmd` runs, so the variable must be set.
- Fallback if `cmd /c` also fails:
  ```powershell
  $PW = aws ecr get-login-password --region eu-north-1
  docker login --username AWS --password $PW $REGISTRY
  Remove-Variable PW
  ```
  Never paste or share the token.

**B. Build.** Use a **new tag every time** (`api-v1`, `api-v2`, ...): tags are immutable.
```powershell
docker build --provenance=false --platform linux/amd64 --target lambda -t "${REPO}:api-v1" .
docker images                            # your "${REPO}" line with the tag must be listed
```
- `--platform linux/amd64` matches the Lambda function; `--provenance=false` avoids a manifest Lambda rejects.
- `${REPO}:api-v1` needs the braces in PowerShell. The final `.` is the current folder.
- `docker images` shows two sizes. **CONTENT SIZE** (about 370 MB for this project) is what gets
  uploaded; **DISK USAGE** is the larger unpacked size.

**C. Push.**
```powershell
docker push "${REPO}:api-v1"
```
**A push is finished only when you see `api-v1: digest: sha256:... size: ...` and the prompt returns.**
Seeing `Pushed` on some layers is not enough: the image is not in ECR until the last step stores the tag.
- Allow 10 to 20 minutes for the first push on a slow connection; later pushes only upload changed layers.
  Changing the dependency install step re-uploads most of the image.
- Progress lines should move from `Waiting`/`Preparing` to `Pushing` to `Pushed`. A number that does not
  change for 5 minutes means it is stalled.
- Do not run other commands in that terminal while it works.

**D. Verify from a second terminal (not the one that is pushing):**
```powershell
aws ecr describe-images --repository-name recsys-dev-api --region eu-north-1 --query "imageDetails[].imageTags"
```
Expected: a list containing `api-v1`. **`[]` means the push did not complete**; the image is not in ECR.

**E. If the push freezes or ECR still lists nothing**
1. Press Ctrl+C (layers already uploaded are kept; nothing is lost).
2. Restart Docker Desktop (tray whale icon → Restart); `docker info` must print server details.
3. Log in again (step A).
4. Push again from a **standalone PowerShell window** (Start menu) instead of Antigravity's terminal, with
   `$REPO` set. `docker push --quiet "${REPO}:api-v1"` hides the progress bars and prints only the result.
5. Check the network: `Test-NetConnection <account-id>.dkr.ecr.eu-north-1.amazonaws.com -Port 443`
   must show `TcpTestSucceeded : True`. Turn off a VPN, or try a phone hotspot.

Check the image in ECR as in D, then continue with 7.2.

### 7.2 Deploy with Terraform
1. Print the exact image address, so that you can copy it:
   ```powershell
   Write-Output "${REPO}:api-v1"
   ```
2. Add this line to `terraform/environments/dev.tfvars` (use the address printed above) and **keep it
   there**:
   ```hcl
   api_image_uri = "<account-id>.dkr.ecr.eu-north-1.amazonaws.com/recsys-dev-api:api-v1"
   ```
3. Plan, apply, and copy the model bundle to S3:
   ```powershell
   terraform -chdir=terraform/environments plan "-var-file=dev.tfvars"
   terraform -chdir=terraform/environments apply "-var-file=dev.tfvars"
   aws s3 sync model_bundle "s3://$BUCKET/models/champion/"
   ```
   In the plan you should see new resources only (the Lambda function and related items), nothing
   destroyed. Type `yes` to apply.

This adds the Lambda function `recsys-dev-api` (2048 MB, 30 s), its role and log group, the `live`
alias, an IAM-protected function URL, two alarms and the CloudWatch dashboard `recsys-dev`.

The model is **inside the image**. The S3 copy is used by CD (Step 11); changing it does not change the
running API.

---

## 8. Online tests against live AWS

**What this does:** calls your deployed API to prove it works. The function URL requires two things: an
**AWS signature** (IAM; `call_api.py` adds it for you using your CLI credentials) and the **`x-api-key`**
header (the secret from Step 3).

### 8.1 Run the checks
**Where:** PowerShell, repository root, venv active.
```powershell
$URL = (terraform -chdir=terraform/environments output -raw api_url).TrimEnd("/")
$env:API_KEY = aws ssm get-parameter --name /recsys/dev/api-key --with-decryption --query Parameter.Value --output text

python scripts/call_api.py "$URL/health"
python scripts/call_api.py "$URL/models/current"
python scripts/call_api.py "$URL/recommendations/7?k=5"
python scripts/call_api.py "$URL/experiments/exp-001"
```
The first two lines store the API address and the key in variables (they are not printed). Do not paste
the key anywhere.

### 8.2 What you should see
Each line starts with the HTTP status.

| Call | Expected |
|---|---|
| `/health` | `200`, `"status": "ok"` |
| `/models/current` | `200`, your `model_version`, `dataset_version`, metrics |
| `/recommendations/7?k=5` | `200`, five `items`, `"strategy": "two_tower"` (`popularity_fallback` for users without history) |
| `/experiments/exp-001` | `200`, experiment definition (`"enabled": false`) |

`call_api.py` sends GET requests only. The **first call is slow** and may time out while the model
loads (cold start): wait a few seconds and run it again.

**Cold start in the logs.** A line such as `INIT_REPORT Init Duration: 9999.91 ms Status: timeout` means
Lambda's start-up phase (about 10 seconds) was too short to load PyTorch and the model, so Lambda
retried the start-up inside the first request. That first request is therefore slow (about 10 s); later
ones take milliseconds. It is not an error by itself.

If a call fails, see the API rows of the Troubleshooting table (Step 14): `403` is a signature or IAM
problem, `401` is a missing or wrong `$env:API_KEY`, `503` means no model in the image. `500` means the app crashed inside Lambda: see 8.4.

### 8.3 Logs and metrics
```powershell
aws logs tail /aws/lambda/recsys-dev-api --since 15m
```
Each request is one JSON line with `request_id`, `route`, `status`, `latency_ms`, `model_version` and a
pseudonym. Raw user ids should not appear. In the console (region Stockholm): CloudWatch → Dashboards →
`recsys-dev`.

### 8.4 If the API returns 500 (or any other error)
A `500` means the Lambda started and the app crashed. The cause is always in the logs:
```powershell
aws logs tail /aws/lambda/recsys-dev-api --since 30m
```
Find a block starting with `Traceback`, or lines with `ERROR`, `Runtime.` or `Task timed out`. The last
line of the traceback is the real problem.

| Log shows | Meaning and fix |
|---|---|
| `TypeError: get_logger() takes 1 positional argument ...` in `fastapi/telemetry/_asgi.py` | Incompatible package versions in the image (see below) |
| `No module named ...` or `Runtime.ImportModuleError` | A dependency or the `recsys` package is missing from the image: fix the `Dockerfile`, rebuild with a new tag |
| `FileNotFoundError` for `model.pt`, `arrays.npz`, `meta.json` or `histories.json` | The bundle was not in the image: `python scripts/export_champion.py`, check `model_bundle`, rebuild with a new tag |
| `Task timed out after 30.00 seconds` | The cold start was too slow: retry once; if it repeats, the image must load less at start-up |
| `Max Memory Used` at or near `Memory Size` | Out of memory (2048 MB configured): lighter model load or more memory in Terraform |
| `INIT_REPORT ... Status: timeout` only | Normal cold start, see 8.2 |

Check the function state **without printing secrets**. The Lambda environment holds the API key, so never
run `get-function-configuration` without `--query`:
```powershell
aws lambda get-function-configuration --function-name recsys-dev-api --query "{State:State,LastUpdateStatus:LastUpdateStatus,Memory:MemorySize,Timeout:Timeout}"
```
`State` must be `Active` and `LastUpdateStatus` must be `Successful`.

#### Case study: the `get_logger` error
Cause: the image installed `opentelemetry-api 1.46.0`, which `fastapi 0.165.1` (it contains built-in
OpenTelemetry) does not handle, while the local machine used `1.45.3`. Test the fix in a throwaway
container, **without** building or pushing anything:
```powershell
@'
from fastapi import FastAPI
from fastapi.testclient import TestClient
app = FastAPI()
@app.get("/h")
def h():
    return {"ok": True}
print(TestClient(app).get("/h").status_code)
'@ | Set-Content -Encoding ascii t.py

# 1. reproduce the bug with the deployed image: prints the same TypeError
docker run --rm -v "${PWD}\t.py:/t.py" --entrypoint sh "${REPO}:api-v1" -c "pip install -q httpx && python /t.py"
# 2. test the pin: prints 200
docker run --rm -v "${PWD}\t.py:/t.py" --entrypoint sh "${REPO}:api-v1" -c "pip install -q httpx opentelemetry-api==1.45.3 && python /t.py"
Remove-Item t.py
```
(Use the tag that is currently deployed.) If step 1 prints `200`, the cause is something else: go back to
the log. When step 2 prints `200`, put the pin in the requirements file (Step 7.0), rebuild as the next
tag, push, and deploy with Step 10.1. **Do not run `terraform apply` for this**: Terraform ignores later
image changes. Then call `/health` again.

---

## 9. Analytics: Athena and QuickSight

**What this does:** creates fake shop traffic on your computer, uploads it to S3, and lets you query it
with SQL in Athena.

### 9.1 Produce events
```powershell
python scripts/simulate_traffic.py        # synthetic sessions (plumbing test only)
# or interactively:
streamlit run app/streamlit_app.py        # then open http://localhost:8501
```

**Both commands run only on your computer.** There is no cloud version of this step: the deployed Lambda
API serves recommendations but cannot record events (`POST /events` loses them without streaming, see
0.3), and the demo shop is not hosted anywhere (no Docker target or Terraform for it). The cloud part
starts at 9.2, which uploads the local events to S3:
```
simulate_traffic.py / Streamlit  ->  local event files  ->  upload_events.py  ->  S3  ->  Athena
```
Hosting the shop would need a long-running container service and signed calls to the IAM-protected API;
it is outside this project.

### 9.2 Upload them
```powershell
$env:PSEUDONYM_KEY = aws ssm get-parameter --name /recsys/dev/pseudonym-key --with-decryption --query Parameter.Value --output text
python scripts/upload_events.py --bucket $BUCKET
aws s3 ls "s3://$BUCKET/analytics/recommendation_events/" --recursive
```
The first line loads the pseudonym key so that user ids are replaced by pseudonyms before upload. One
Parquet file per day is written. Running it again overwrites the same files, so it is safe. The last
command should list one or more files.

### 9.3 Query
**Where:** Console, signed in as your IAM user (2.2 B step 6).
1. Region selector: **Europe (Stockholm)**.
2. Search for **Athena** → **Query editor**.
3. Choose workgroup `recsys-dev` (top right of the editor) and database `recsys_dev` (left panel).
   If the editor asks you to set a query result location, you are probably not in the `recsys-dev`
   workgroup: switch to it.
4. Paste and run:
```sql
SELECT event_type, COUNT(*) AS events
FROM recommendation_events
GROUP BY event_type;
```
Expected: one row per event type with a count. No rows means the wrong region or workgroup, or the events
were not uploaded.

**If the Run button is greyed out,** the editor is not fully set up. Check, in this order:
1. **Region** (top right): **Europe (Stockholm) eu-north-1**.
2. **Workgroup**: `recsys-dev`, not `primary` (`primary` has no query result location unless you set one).
   Check under Athena → **Workgroups** → `recsys-dev` → **Query result configuration**: it should name
   an S3 location.
3. **Data source** `AwsDataCatalog`, **Database** `recsys_dev`. If `recsys_dev` is missing from the list,
   the region is wrong or `terraform apply` (Step 4) did not finish.
4. Click inside the query text and press **Ctrl+Enter**; reload the page if needed.
5. You are signed in as the IAM user with `AdministratorAccess` (Step 2.2 B).

**Run the same query from PowerShell** (bypasses the console):
```powershell
$QID = aws athena start-query-execution --work-group recsys-dev --query-execution-context Database=recsys_dev --query-string "SELECT event_type, COUNT(*) AS events FROM recommendation_events GROUP BY event_type" --query QueryExecutionId --output text
Start-Sleep -Seconds 5
aws athena get-query-execution --query-execution-id $QID --query "QueryExecution.Status.[State,StateChangeReason]"
aws athena get-query-results --query-execution-id $QID --query "ResultSet.Rows[].Data[].VarCharValue" --output text
```
`State` must be `SUCCEEDED`; `FAILED` shows the reason.

Then run the content of:
| File | Shows |
|---|---|
| `analytics/sql/business_kpis.sql` | Daily recommendations, impressions, CTR, purchases, revenue, conversion |
| `analytics/sql/monthly_trends.sql` | Monthly impressions, clicks, revenue |
| `analytics/sql/streaming_volume.sql` | Event counts per day and type |

`model_comparison.sql` and `experiment_results.sql` use tables that exist only locally. Add
`WHERE dt >= '2026-12-01'` to scan less (Athena is billed by data scanned). These queries have not yet
been run in Athena.

### 9.4 QuickSight (optional; check its price first)
QuickSight is billed while the subscription exists and may be refused on the free plan.
1. Add `enable_quicksight_policy = true` to `dev.tfvars` and apply (same command as in 7.2).
2. Subscribe in the console, region `eu-north-1`, smallest option offered. Skip if refused.
3. Attach `recsys-dev-quicksight-read` to the QuickSight service role.
4. New dataset → Athena → workgroup `recsys-dev` → table or custom SQL.
5. Build visuals as listed in `QUICKSIGHT_DASHBOARDS.md`.
6. **Unsubscribe by hand** when finished.

The Streamlit **Dashboard** page shows similar KPIs locally at no AWS cost.

---

## 10. Updates, rollback and SageMaker governance

### 10.1 Deploy a new model or code version
**What this does:** builds a new image, publishes it as a new Lambda **version**, and moves the `live`
alias to it. Terraform is not involved.

Retrain and promote if needed (Steps 5 and 6), then:
```powershell
python scripts/export_champion.py
docker build --provenance=false --platform linux/amd64 --target lambda -t "${REPO}:api-v2" .
docker push "${REPO}:api-v2"

$V = aws lambda update-function-code --function-name recsys-dev-api --image-uri "${REPO}:api-v2" --publish --query Version --output text
aws lambda wait published-version-active --function-name recsys-dev-api --qualifier $V
aws lambda update-alias --function-name recsys-dev-api --name live --function-version $V
python scripts/call_api.py "$URL/models/current"
```
Use a **new tag every time** (`api-v3`, ...). The last command should show the new `model_version`.
Terraform ignores later image and alias changes, so an apply will not undo this.
CI uses `scripts/deploy_lambda.sh`, which smoke-tests `/health` **before** moving `live`. The commands
above do not smoke-test first.

### 10.2 Roll back
**What this does:** points `live` back at an older Lambda version.
```powershell
aws lambda list-versions-by-function --function-name recsys-dev-api --query "Versions[].[Version,LastModified]" --output table
aws lambda update-alias --function-name recsys-dev-api --name live --function-version <previous-version>
```
The first command lists version numbers; use the one before the problem. This rolls back the cloud API
only; roll back the local registry separately (Step 6).

### 10.3 SageMaker Model Registry (optional)
**What this does:** stores a governance record of the model in AWS. It does not serve anything.

Add `enable_model_registry = true` to `dev.tfvars` and apply, then:
```powershell
$GROUP = terraform -chdir=terraform/environments output -raw model_package_group
python scripts/register_sagemaker.py --bundle model_bundle --bucket $BUCKET --group $GROUP --image-uri "${REPO}:api-v1"
```
This stores a record with status `PendingManualApproval`. It is governance only: **do not create an
endpoint**, because the image does not implement SageMaker's serving interface. The local and SageMaker
registries are not synchronised. You must delete the packages before destroying (Step 12, command 3).

---

## 11. GitHub Actions CD (optional)

**What this does:** after you push to GitHub, a robot runs tests (CI) and, if configured, deploys a new
image (CD). See also `CI_CD.md`. Pushing runs CI (`.github/workflows/ci.yml`): lint, types, tests, DAG
import, Docker build, Terraform checks. CD (`cd.yml`) deploys only once `AWS_REGION` is set. It never runs
Terraform or training, so Steps 4 and 7 must already be done.

### 11.1 Prepare the repository
The Git repository root must be `recommender-aws/`.
```powershell
git init                                   # if needed
git add .
git update-index --chmod=+x scripts/deploy_lambda.sh scripts/rollback_lambda.sh
git status                                 # no .env, tfstate, artifacts or model_bundle
```
The `chmod` line marks the shell scripts executable for the Linux runner. If `git status` lists `.env`,
`*.tfstate`, `artifacts/` or `model_bundle/`, **stop** and fix `.gitignore` before committing.

### 11.2 Commit and push to GitHub
**What this does:** sends your code to a repository on github.com. GitHub Actions only runs when it
receives a push, so nothing in this step works until the code is there. (`git add` in 11.1 only stages
files on your computer; nothing has left your machine yet.)

#### A. Create an empty repository on GitHub
1. Sign in to github.com → **+** (top right) → **New repository**.
2. Name it (for example `recommender-aws`). Choose **Private**.
3. Leave **Add a README**, **.gitignore** and **license** all **unticked**, so the repository is empty.
4. Click **Create repository** and copy its address, which looks like
   `https://github.com/<owner>/<repo>.git`. `<owner>/<repo>` is the value used for
   `github_repository` in Step 11.4.

#### B. Check what you are about to publish
**Where:** PowerShell, repository root (the folder with `.git`).
```powershell
git status
git ls-files | Select-String -Pattern "\.env|tfstate|model_bundle|artifacts/"
git ls-files --stage scripts/deploy_lambda.sh scripts/rollback_lambda.sh
```
- The second command must print **nothing**. If it lists `.env`, `*.tfstate`, `model_bundle/` or
  `artifacts/`, **stop**: fix `.gitignore`, then run `git rm -r --cached <path>` for each file listed,
  and check again. `terraform.tfstate` contains your API key.
- The third command must show `100755` for both scripts (11.1). If it shows `100644`, repeat the
  `git update-index --chmod=+x ...` line from 11.1.

#### C. Commit and push
```powershell
git config user.name "Your Name"            # only if Git has never been configured on this computer
git config user.email "you@example.com"
git add .
git commit -m "Initial commit"
git branch -M main                          # names the branch "main"
git remote add origin https://github.com/<owner>/<repo>.git
git push -u origin main
```
| Command | What it does |
|---|---|
| `git commit` | Saves a snapshot of the staged files in your local history |
| `git branch -M main` | Renames the current branch to `main` |
| `git remote add origin ...` | Tells Git where the GitHub repository is (once; an error "remote origin already exists" means it is already set) |
| `git push -u origin main` | Uploads the commit; later you only need `git push` |

**Signing in:** the first push opens a browser window or a sign-in dialog from Git Credential Manager
(installed with Git for Windows). Sign in to GitHub and approve. If you are asked for a password in the
terminal, GitHub no longer accepts your account password: use a personal access token, created in
GitHub → Settings → Developer settings. **Never paste a token into a chat or a file in the repository.**

**Expected:** `git push` ends with `Branch 'main' set up to track 'origin/main'`. Reload the repository
page on github.com: your files appear.

#### D. Watch CI run
Repository → **Actions** tab. A workflow run named after `ci.yml` should start. CI has **never run** (see
the verification status), so a failure on the first run is possible: open the run, then the failing step,
and read its log. CD stays skipped until you set `AWS_REGION` (11.5).

Which branch triggers CI and CD is set in the `on:` section of `.github/workflows/ci.yml` and `cd.yml`.
Check that it matches `main`:
```powershell
Select-String -Path .github/workflows/ci.yml, .github/workflows/cd.yml -Pattern "branches|on:"
```

**Later updates:** after changing files, `git add .`, `git commit -m "message"`, `git push`. Each push
runs CI again; once CD is configured, a push to the deployment branch can also deploy.

#### E. Branches: how pushes reach dev and production
CI and CD start on pushes and pull requests, and **which branches trigger them is written in the `on:`
section of the two workflow files.** Check, then work with this model (see 0.5 for dev vs production):
```powershell
Select-String -Path .github/workflows/ci.yml, .github/workflows/cd.yml -Pattern "branches|on:|environment"
```
| Action | What happens |
|---|---|
| Push to a **feature branch** (`git switch -c feature/<name>`, then `git push -u origin feature/<name>`) | Nothing deploys. Open a **pull request** on github.com: CI runs |
| **Merge the pull request into `main`** | CI runs, then CD deploys to **staging** (your `dev` stack), if `AWS_REGION` is set |
| The CD run reaches **`production`** | It waits for the required reviewer. On the free plan: **reject** it (11.5) |

CD deploys the image and the model bundle found in `s3://<bucket>/models/champion/`. Terraform changes
(new resources, new settings) are never deployed by CD: run them yourself (Steps 4 and 7.2).

### 11.3 OIDC provider (once per account)
**What this does:** lets GitHub obtain short-lived AWS credentials, so **no AWS key is stored in GitHub**.
```powershell
aws iam create-open-id-connect-provider --url https://token.actions.githubusercontent.com --client-id-list sts.amazonaws.com
```
Copy the returned ARN. If it says the provider already exists, reuse that ARN.

### 11.4 Deployment role
On the free plan, use your `dev` stack as the staging target. Add to `dev.tfvars`:
```hcl
github_repository        = "<owner>/<repo>"
github_environment       = "staging"
github_oidc_provider_arn = "arn:aws:iam::<account-id>:oidc-provider/token.actions.githubusercontent.com"
```
```powershell
terraform -chdir=terraform/environments apply "-var-file=dev.tfvars"
terraform -chdir=terraform/environments output -raw deploy_role_arn
```
`<owner>/<repo>` is exactly what appears in the GitHub URL (for example `alice/recommender-aws`).
The last command prints the role ARN used below.

**`output deploy_role_arn` printing nothing or an error means this role does not exist yet.** It is created
only when `github_repository`, `github_environment` and `github_oidc_provider_arn` are in `dev.tfvars`
and `apply` has run. `github_environment` must equal the GitHub environment name exactly (`staging`).

### 11.5 GitHub variables
**Where:** your repository on github.com.
- Repository variable: Settings → Secrets and variables → Actions → **Variables** tab → New repository variable.
- Environment variables: Settings → Environments → **New environment** → name it `staging` → add the
  environment variables there.

| Scope | Variable | Value |
|---|---|---|
| Repository | `AWS_REGION` | `eu-north-1` |
| Environment `staging` | `DEPLOY_ROLE_ARN` | output `deploy_role_arn` |
| | `ECR_REPOSITORY_URL` | output `ecr_repository_url` |
| | `FUNCTION_NAME` | `recsys-dev-api` |
| | `LAKE_BUCKET` | output `lake_bucket` |

Create the `production` environment with yourself as **required reviewer** (its settings page → Required
reviewers) and **reject** its job when it waits for approval (Actions run → Review deployments → Reject):
there is no production stack. Without that protection the job would start and fail.

CD downloads `s3://<bucket>/models/champion/`, so keep it current (Step 7.2).

**Use Variables, not Secrets.** A workflow reads variables as `${{ vars.NAME }}` and secrets as
`${{ secrets.NAME }}`; a value stored in the wrong place arrives empty. These five values are identifiers,
not credentials. Because the deploy jobs only run when `AWS_REGION` is set, a secret named `AWS_REGION`
makes them **skip silently**. Check what your workflow reads:
```powershell
Select-String -Path .github/workflows/cd.yml -Pattern "vars\.|secrets\."
```
Where to enter them: `AWS_REGION` under Settings → Secrets and variables → Actions → **Variables**
tab; the other four under Settings → Environments → `staging` → **Environment variables** (not
Environment secrets).

**Where each value comes from:**
| Variable | Command (repository root) | Your value looks like |
|---|---|---|
| `AWS_REGION` | none | `eu-north-1` |
| `DEPLOY_ROLE_ARN` | `terraform -chdir=terraform/environments output -raw deploy_role_arn` (only after 11.4) | `arn:aws:iam::<account-id>:role/...` |
| `ECR_REPOSITORY_URL` | `terraform -chdir=terraform/environments output -raw ecr_repository_url` | `<account-id>.dkr.ecr.eu-north-1.amazonaws.com/recsys-dev-api` (no tag) |
| `FUNCTION_NAME` | none | `recsys-dev-api` |
| `LAKE_BUCKET` | `terraform -chdir=terraform/environments output -raw lake_bucket` | `recsys-dev-lake-<account-id>` (no `s3://`) |

Check that the model is in place: `aws s3 ls "s3://$BUCKET/models/champion/"` must list `model.pt`,
`arrays.npz`, `meta.json` and `histories.json`.

### 11.6 A real production environment (paid account)
Not used on the free plan. Read 0.5 first (dev vs prod table and rules). Preferred: a **separate AWS
account** for production (an AWS Organization upgrades you to the paid plan, Step 2.1).

1. **Settings file `prod.tfvars`** (never reuse `dev.tfvars`):
   ```hcl
   environment              = "prod"
   region                   = "eu-north-1"
   alert_email              = "you@example.com"
   monthly_budget_usd       = 20
   enable_streaming         = false
   api_key_ssm_name         = "/recsys/prod/api-key"
   pseudonym_ssm_name       = "/recsys/prod/pseudonym-key"
   github_repository        = "<owner>/<repo>"
   github_environment       = "production"
   github_oidc_provider_arn = "arn:aws:iam::<prod-account-id>:oidc-provider/token.actions.githubusercontent.com"
   extra_pull_ecr_arns      = ["arn:aws:ecr:eu-north-1:<staging-account-id>:repository/recsys-dev-api"]
   ```
   `extra_pull_ecr_arns` lets production pull the image that was tested in staging; check the variable's
   type in the Terraform variables file (the plural name suggests a list) and how `cd.yml` promotes the
   image. Production's `api_image_uri` is set the same way as in Step 7.2.
2. **Secrets**: create `/recsys/prod/api-key` and `/recsys/prod/pseudonym-key` in the production account and
   region (the commands of Step 3 with the prod names).
3. **Terraform**: a separate workspace (or the production account's own state), then plan and read it:
   ```powershell
   terraform -chdir=terraform/environments workspace new prod
   terraform -chdir=terraform/environments workspace show          # must print: prod
   terraform -chdir=terraform/environments plan "-var-file=prod.tfvars"
   ```
   Every resource name must say `recsys-prod`. Apply only then. Return to dev with
   `workspace select default`.
4. **OIDC provider**: create it once in the production account (Step 11.3).
5. **GitHub**: in the `production` environment set required reviewers, restrict **Deployment branches** to
   `main`, and add the four environment variables with the **production** values (`DEPLOY_ROLE_ARN` from
   the prod workspace's output, `FUNCTION_NAME` = `recsys-prod-api`, `LAKE_BUCKET`, `ECR_REPOSITORY_URL`).
6. **Model**: promote with `python -m recsys.cli ... --env prod` and put the bundle in the production
   bucket's `models/champion/` before CD runs.
7. **Rollback**: `scripts/rollback_lambda.sh recsys-prod-api <version>`; list versions with
   `aws lambda list-versions-by-function --function-name recsys-prod-api`.

---

## 12. Destroy (clean up AWS resources)

**What this does:** deletes everything this guide created, so nothing keeps consuming credits.
AWS refuses to delete a non-empty bucket or repository, so the first commands empty them.
**The commands below permanently delete the data in them.** Check `$BUCKET` first: it must be your
`recsys-dev-lake-...` bucket.

**Check which environment you are destroying** (0.5): `terraform -chdir=terraform/environments workspace show`
must match the settings file you pass (`default` with `dev.tfvars`, `prod` with `prod.tfvars`). Read the
list that `destroy` prints before you type `yes`.

**Where:** PowerShell, repository root, venv active (command 1 uses Python and boto3).
```powershell
$BUCKET = terraform -chdir=terraform/environments output -raw lake_bucket
$BUCKET

# 1. all object versions in the bucket
python -c "import boto3,sys; boto3.resource('s3').Bucket(sys.argv[1]).object_versions.delete()" $BUCKET
# 2. the image repository
aws ecr delete-repository --repository-name recsys-dev-api --force --region eu-north-1
# 3. only if you used 10.3
aws sagemaker list-model-packages --model-package-group-name recsys-dev-two-tower
aws sagemaker delete-model-package --model-package-name <arn>      # once per package
# 4. everything Terraform manages (same tfvars as apply)
terraform -chdir=terraform/environments destroy "-var-file=dev.tfvars"
# 5. secrets
aws ssm delete-parameter --name /recsys/dev/api-key
aws ssm delete-parameter --name /recsys/dev/pseudonym-key
```
Command 4 shows what will be destroyed and asks for `yes`. Read the list: it should be your `recsys-dev`
resources only.

Remove by hand if present: remote state bucket, GitHub OIDC provider, extra CloudWatch log groups,
Glue jobs, QuickSight subscription, **your CLI access key** (IAM → Users → your user → Security
credentials → Delete) and `C:\Users\<you>\.aws\credentials`.

Verify:
```powershell
aws resourcegroupstaggingapi get-resources --tag-filters Key=Project,Values=recsys --query "ResourceTagMappingList[].ResourceARN"
```
Expected: an empty list `[]`. This list can lag and does not cover every resource type. Also check the
Billing console the next day.

---

## 13. Daily routine and running locally side by side

Local and cloud do not interfere: local runs use `data/lake/` and `artifacts/`.

| Task | Command |
|---|---|
| Local API | `uvicorn recsys.serving.main:app --port 8000 --no-access-log` then `http://localhost:8000/docs` |
| Demo shop | `streamlit run app/streamlit_app.py` (`http://localhost:8501`) |
| Simulated traffic | `python scripts/simulate_traffic.py` |
| Analytics tables | `python -m recsys.cli analytics` |
| Drift report | `python -m recsys.cli monitor` |
| MLflow | `mlflow ui --backend-store-uri sqlite:///artifacts/mlflow.db` |
| Tests with coverage | `pytest --cov=src --cov-report=term-missing` |

Stop any of the servers with Ctrl+C. The local API picks up the champion when it **starts**: restart it
after a promotion.

**Docker locally** (after `export_champion.py`): `docker compose up --build`.

**Airflow locally** (image not yet tested):
```powershell
docker compose -f airflow/docker-compose.yaml up --build     # http://localhost:8080, password in the logs
```
See `AIRFLOW_GUIDE.md`.

**A/B testing locally:** set `CHALLENGER_BUNDLE` to a second bundle and `enabled: true` in
`configs/experiment.yaml`, then restart the API. See `AB_TESTING.md`.

**Ending a session:** nothing in this setup runs servers continuously, but stored images, objects and
logs still consume credits. Destroy if you will be away for long.

---

## 14. Troubleshooting

| Symptom | Likely cause and fix |
|---|---|
| `... is not recognized` for `aws`, `terraform`, `docker` | Tool not on `PATH`: close and reopen Antigravity |
| `No module named recsys` | `$env:PYTHONPATH = "src"` |
| `No module named 'fcntl'` | Old `registry/local.py` on Windows: use the corrected file |
| PowerShell refuses the activation script | `Set-ExecutionPolicy -Scope Process -ExecutionPolicy RemoteSigned` |
| `Too many command line arguments` | Quote `"-var-file=dev.tfvars"` in PowerShell |
| `Unable to locate credentials` | `aws configure`, then `aws sts get-caller-identity` |
| `InvalidClientTokenId` / `SignatureDoesNotMatch` | Wrong or mistyped key or secret: `aws configure` again |
| `get-caller-identity` shows `:root` | Root keys in use: delete them, redo Step 2.2 C |
| `SubscriptionRequiredException` | Service not available to your plan: skip it |
| `AccessDenied` | Your user lacks a permission named in the message |
| Billing console denied | Root must activate IAM access to Billing (Step 2.2 B note) |
| `ParameterNotFound` during apply | Do Step 3, in `eu-north-1` |
| `no matching ECR image` / source image does not exist | Push the image before setting `api_image_uri` |
| Docker `error during connect` | Start or unpause Docker Desktop |
| ECR login `400 Bad Request` | Run the login line inside `cmd /c "..."` (Step 7.1 A) |
| `docker login ... --password-stdin` seems frozen | It waits for a piped password: Ctrl+C, then use the full `aws ecr get-login-password ... \| docker login ...` line (7.1 A) |
| `docker push` frozen, or ECR lists `[]` after "Pushed" | The push never reached the digest line: restart Docker Desktop, log in again, push from a standalone PowerShell, verify with `describe-images` (7.1 E) |
| API `500`, log has `get_logger() takes 1 positional argument` | Incompatible package versions in the image: pin `opentelemetry-api==1.45.3` and the other versions (7.0, 8.4), rebuild with a new tag, deploy with Step 10.1 |
| First API call very slow or `Init Duration ... timeout` in the log | Normal cold start (8.2); retry once |
| Athena **Run** button disabled | Region, workgroup `recsys-dev`, database `recsys_dev` (9.3) |
| GitHub values added as secrets, CD skipped or empty values | Use **Variables** (11.5) |
| `output deploy_role_arn` prints nothing | Do Step 11.4 (GitHub settings in `dev.tfvars`, then apply) |
| `AssumeRoleWithWebIdentity` refused in CD | `github_repository` or `github_environment` in tfvars does not match GitHub exactly (11.4) |
| Plan shows both `recsys-dev` and `recsys-prod`, or unexpected deletions | Wrong tfvars file or workspace: stop, check `workspace show` (0.5) |
| Long red `NativeCommandError` block | PowerShell formatting of stderr: read the last line (Start of every session) |
| `model_bundle` not found at build | `python scripts/export_champion.py` |
| `RegistryError: only a VALIDATED version can be approved` | That version is `CHAMPION` or `REJECTED`, not `VALIDATED`. Check `python -m recsys.cli status` and see Step 6 ("Which version do I use?") |
| Candidate `REJECTED`: `recall does not improve over champion` | Normal after retraining identical data. Keep the champion and run `export_champion.py` |
| Long red `NativeCommandError` block from a `python -m recsys.cli ...` command | PowerShell formatting of Python's error. Read the last line for the real message |
| `ImageAlreadyExistsException` / tag immutable | Use a new tag |
| Lambda: image manifest not supported | Build with `--provenance=false --platform linux/amd64` |
| Resources vanish after an apply | A `tfvars` line or `-var` flag was missing: always use the same `dev.tfvars` |
| API `403` | AWS signature or IAM permission problem |
| API `401` | `$env:API_KEY` missing or wrong |
| API `503` | No model in the image: rebuild after exporting |
| API `502` or timeout | Read `aws logs tail`; retry after cold start |
| Athena returns nothing | Wrong region or workgroup, or events not uploaded |
| No alarm e-mails | Confirm the SNS subscription |
| `BucketNotEmpty` on destroy | Run Step 12, command 1 |

---

## 15. Reference

### 15.1 Terraform variables
| Variable | Default | Meaning |
|---|---|---|
| `environment` | `dev` | Name suffix |
| `region` | `eu-north-1` (set it in tfvars) | AWS region |
| `alert_email` | empty | Enables e-mail alerts and budget |
| `monthly_budget_usd` | `10` | Budget amount |
| `api_image_uri` | empty | Empty means no API |
| `api_key_ssm_name`, `pseudonym_ssm_name` | `/recsys/dev/...` | Secret names |
| `enable_streaming` | `false` | Appendix A |
| `enable_model_registry` | `false` | Step 10.3 |
| `enable_quicksight_policy` | `false` | Step 9.4 |
| `enable_mwaa`, `enable_redshift` | `false` | Leave off |
| `github_repository`, `github_environment`, `github_oidc_provider_arn`, `extra_pull_ecr_arns` | | Step 11 |

### 15.2 Terraform outputs
`lake_bucket`, `ecr_repository_url`, `athena_workgroup`, `glue_database`, `api_url`, `api_function`,
`deploy_role_arn`, `model_package_group`, `event_stream`, `feature_table`.
Outputs of disabled features are empty. Read one with
`terraform -chdir=terraform/environments output -raw <name>`.

### 15.3 API
| Method and path | Auth | Purpose |
|---|---|---|
| `GET /health` | IAM | Status, request and error counts, p95 |
| `GET /recommendations/{user_id}?k=10` | IAM + key | Recommendations, `k` from 1 to 100 |
| `POST /recommendations` | IAM + key | Body: `user_id`, `k`, `unavailable_items` |
| `GET /models/current` | IAM + key | Served model |
| `GET /experiments/{id}` | IAM + key | Experiment definition |
| `POST /events` | IAM + key | Local use only without streaming |

### 15.4 Security checklist
- [ ] MFA on root and on your user
- [ ] No keys, `.env` or `terraform.tfstate` in Git
- [ ] Budget e-mail set and SNS confirmed
- [ ] Access key deleted when finished
- [ ] Remember: anyone with the key and IAM access can request any user's recommendations
- [ ] Pseudonymised data is still personal data under GDPR

### 15.5 Cost drivers
ECR image storage, S3 objects and versions, Lambda time at 2048 MB, CloudWatch logs and alarms, Athena
data scanned, QuickSight subscription. Check current prices; watch Billing → Credits.

---

## Appendix A — Streaming (later, not on the current account)

Only for an account where Kinesis is available. Kinesis is billed while it exists, even when idle.

1. Set `enable_streaming = true` in `dev.tfvars`, then plan and apply.
2. Creates: stream `recsys-dev-events`, DynamoDB table `recsys-dev-features`, Lambda
   `recsys-dev-processor`, Firehose `recsys-dev-archive`, queue `recsys-dev-events-dlq`.
3. The API now receives `FEATURE_TABLE` and `EVENT_STREAM`: `POST /events` goes to Kinesis and new
   clicks change recommendations. Model weights still change only by retraining.
4. Check:
```powershell
aws logs tail /aws/lambda/recsys-dev-processor --since 15m
aws s3 ls "s3://$BUCKET/bronze/events/" --recursive          # after about 5 minutes
$Q = aws sqs get-queue-url --queue-name recsys-dev-events-dlq --query QueueUrl --output text
aws sqs get-queue-attributes --queue-url $Q --attribute-names ApproximateNumberOfMessages
```
   The queue count should stay at `0`; a higher number means invalid or failed events.
5. Firehose writes **raw** events to `bronze/`. To get them into Athena, run
   `analytics/etl/glue_events_job.py` as a Glue job (untested).
6. Set it back to `false` and apply when you are done.

---

## Appendix B — SageMaker training and Python helper scripts (files to check)

An earlier version of this guide used the items below. **They are not in the project copy this guide was
checked against.** If you added them yourself, check that they exist before using the commands:

```powershell
Test-Path scripts/train_sagemaker.py, scripts/test_online.py, scripts/deploy_lambda.py
Select-String -Path Dockerfile -Pattern "AS train"
Select-String -Path terraform/environments/outputs.tf -Pattern "sagemaker_role_arn"
```
Any `False` or empty result means that part will not work. Use the alternative.

| Item | Intended use | Alternative available now |
|---|---|---|
| `train` Docker target, `train_sagemaker.py`, output `sagemaker_role_arn` | Train in a SageMaker job | Local training (Step 5) |
| `test_online.py` | Automated signed smoke test | `call_api.py` (Step 8) |
| `deploy_lambda.py` | Safe deploy from PowerShell | Step 10.1 |

If all exist, the commands were:
```powershell
# training (needs enable_model_registry = true; SageMaker jobs are billed and may not be available)
$SM_ROLE = terraform -chdir=terraform/environments output -raw sagemaker_role_arn
docker build --provenance=false --platform linux/amd64 --target train -t "${REPO}:train-v1" .
docker push "${REPO}:train-v1"
python scripts/train_sagemaker.py --bucket $BUCKET --role-arn $SM_ROLE --image-uri "${REPO}:train-v1" --region eu-north-1

# smoke test (add --verify-dynamodb-table <table> only with streaming; it also posts an event)
python scripts/test_online.py --url $URL --region eu-north-1 --api-key-ssm /recsys/dev/api-key

# deploy
python scripts/deploy_lambda.py recsys-dev-api "${REPO}:api-v2" --region eu-north-1
```