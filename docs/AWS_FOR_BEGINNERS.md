# AWS for beginners
An AWS **account** holds resources in **regions** (this project: `eu-west-3`, Paris). Install the AWS
CLI, sign in with `aws configure sso` then `aws sso login`, and check with
`aws sts get-caller-identity`. Do not use the root user for daily work. Pricing changes: check each
service's pricing page. Nothing here should be assumed free.

All resources are configured and deployed by Terraform (see AWS_DEPLOYMENT.md). "Clean up" is
`terraform destroy` unless noted. Names start with `recsys-<env>`.

## IAM (mandatory)
1. **What:** who may do what, through users, roles and policies.
2. **Why:** each component gets only the permissions it needs.
3. **Interacts:** every service call is authorised by IAM.
4. **Mandatory.**
5. **Configure:** roles are in `terraform/modules/*`.
6. **Deploy:** with Terraform.
7. **Test:** `aws sts get-caller-identity`; `aws iam list-roles --query "Roles[?starts_with(RoleName,'recsys')].RoleName"`.
8. **Monitor:** CloudTrail event history.
9. **Clean up:** destroy; remove the GitHub OIDC provider by hand.
10. **Cost:** IAM itself is not billed.

## S3 (mandatory)
1. **What:** object storage, files in "buckets". 2. **Why:** the data lake. 3. **Interacts:** Firehose
writes, Glue and Athena read. 4. **Mandatory.** 5. **Configure:** `modules/storage` (encryption, no
public access, TLS only, lifecycle). 6. **Deploy:** default. 7. **Test:** `aws s3 ls s3://<bucket>/`.
8. **Monitor:** storage metrics in CloudWatch. 9. **Clean up:** versioned buckets must be emptied of
all versions (console "Empty") before destroy. 10. **Cost:** storage, requests, transfer.

## ECR (needed for the cloud API)
1. **What:** Docker image registry. 2. **Why:** Lambda runs our image. 3. **Interacts:** CI pushes,
Lambda pulls. 4. **Optional** unless deploying the API. 5. **Configure:** `modules/ecr` (immutable
tags, keep 10). 6. **Deploy:** default. 7. **Test:** `aws ecr describe-images --repository-name recsys-dev-api`.
8. **Monitor:** scan findings. 9. **Clean up:** delete images, then destroy. 10. **Cost:** stored GB.

## Kinesis Data Streams (optional)
1. **What:** an ordered, replayable event stream. 2. **Why:** real-time interactions. 3. **Interacts:**
API writes; Lambda and Firehose read. 4. **Optional**, `enable_streaming`. 5. **Configure:** shard count
in `modules/streaming`. 6. **Deploy:** `-var enable_streaming=true`. 7. **Test:** STREAMING_PIPELINE.md.
8. **Monitor:** iterator age. 9. **Clean up:** apply with `false`. 10. **Cost:** charged while it exists,
even with no traffic.

## Lambda (optional)
1. **What:** runs code on demand. 2. **Why:** event processor and API. 3. **Interacts:** Kinesis,
DynamoDB, SQS, ECR. 4. **Optional.** 5. **Configure:** memory/timeout in modules. 6. **Deploy:**
streaming flag, or `api_image_uri`. 7. **Test:** `aws lambda list-functions`; CD smoke test.
8. **Monitor:** errors, duration, CloudWatch logs. 9. **Clean up:** destroy. 10. **Cost:** requests and
compute time.

## Amazon Data Firehose (optional)
1. **What:** managed delivery of a stream to storage. 2. **Why:** archive every event to S3.
3. **Interacts:** Kinesis → S3. 4. **Optional** with streaming. 5. **Configure:** partitioning and
buffering in `modules/streaming`. 6. **Deploy:** streaming flag. 7. **Test:** send events, wait over
5 minutes, list `bronze/events/`. 8. **Monitor:** data freshness. 9. **Clean up:** destroy.
10. **Cost:** data volume, plus dynamic partitioning charges.

## DynamoDB and SQS (optional)
1. **What:** key-value database; message queue. 2. **Why:** recent user history; failed events.
3. **Interacts:** processor writes, API reads. 4. With streaming. 5. **Configure:** `modules/streaming`.
6. Streaming flag. 7. **Test:** `aws dynamodb scan --table-name recsys-dev-features --max-items 5`.
8. **Monitor:** throttles; dead-letter queue depth. 9. Destroy. 10. **Cost:** requests and storage.

## Glue (optional)
1. **What:** a table catalogue and managed Spark jobs. 2. **Why:** Athena needs table definitions; the
job cleans events. 3. **Interacts:** reads/writes S3. 4. Catalogue is created by default; the job is
manual. 5. `modules/analytics`, `analytics/etl/`. 6. See DATA_ENGINEERING.md. 7. Run the job once.
8. Job run history. 9. Delete the job by hand. 10. **Cost:** job compute time; catalogue requests.

## Athena (recommended)
1. **What:** SQL over files in S3. 2. **Why:** KPIs without a database server. 3. Glue catalogue + S3.
4. Optional but central to analytics. 5. Workgroup with a 1 GB scan limit. 6. Default.
7. `SELECT 1` in the workgroup. 8. Query history. 9. Destroy; delete saved queries.
10. **Cost:** data scanned.

## Redshift (optional, off)
1. **What:** data warehouse. 2. Only if Athena is not enough. 3. Loads from S3. 4. Optional.
5. `modules/redshift`. 6. `-var enable_redshift=true`. 7. Query editor v2. 8. RPU usage.
9. Apply `false`; check snapshots. 10. **Cost:** compute while active, storage. No tables are loaded
by this project.

## QuickSight (optional, manual)
1. **What:** dashboards. 2. Business views. 3. Reads Athena. 4. Optional. 5. QUICKSIGHT_DASHBOARDS.md.
6. Subscribe in the console. 7. Preview a dataset. 8. SPICE usage. 9. **Unsubscribe by hand**; Terraform
cannot. 10. **Cost:** per user subscription and capacity.

## SageMaker Model Registry (optional)
1. **What:** versioned model records with approval status. 2. Governance. 3. Artefacts in S3, image in
ECR. 4. Optional. 5. `modules/mlops`. 6. `-var enable_model_registry=true`.
7. `scripts/register_sagemaker.py`. 8. Console. 9. Delete model packages, then destroy. 10. **Cost:**
mainly S3 storage; endpoints (not used here) are billed while running.

## MWAA (optional, off)
1. **What:** managed Airflow. 2. Hosted orchestration. 3. DAGs in S3. 4. Optional. 5. Needs VPC subnets,
security group and execution role you provide. 6. `-var enable_mwaa=true`. 7. Airflow UI. 8. CloudWatch.
9. Apply `false`. 10. **Cost:** significant, charged while it exists. See limitations in STATUS.md.

## CloudWatch (recommended)
1. **What:** logs, metrics, alarms, dashboards. 2. Observability. 3. All services publish to it.
4. Automatic for logs. 5. `modules/monitoring`, `alert_email`. 6. Default. 7. `aws logs tail /aws/lambda/recsys-dev-api`.
8. It is the monitor. 9. Destroy; check leftover log groups. 10. **Cost:** log volume, metrics, alarms.

## Terraform (tool, not a service)
1. **What:** infrastructure described as files. 2. Reproducibility. 3. Calls AWS APIs. 4. Required for
cloud. 5. `terraform/environments/*.tfvars`. 6. `init`, `plan`, `apply`. 7. `validate`. 8. `plan` shows
drift. 9. `destroy`. 10. The tool is not an AWS charge; what it creates is.
