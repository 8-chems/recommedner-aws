# Cost

Stay local while learning. Local runs cost nothing; everything in AWS is usage-billed.
This file complements [AWS_DEPLOYMENT.md](AWS_DEPLOYMENT.md) (Steps 2, 4 and 12).

- **Region:** `eu-north-1`
- **Account:** AWS free plan

## Free plan rules

- The plan ends **after six months or when the credits are used**, whichever comes first. The account
  then closes; AWS keeps the content 90 days so you can upgrade.
- "Free plan" does not mean every action costs nothing: **usage consumes credits**.
- **Joining or creating an AWS Organization upgrades you to the paid plan automatically.**
- Some services are unavailable (Kinesis, for example). `SubscriptionRequiredException` means: skip that step.
- Check current prices and free-tier conditions before use.

## What costs money

| When | Services |
|---|---|
| Usage-billed (what this setup deploys) | S3, ECR, Lambda (2048 MB), CloudWatch logs and alarms, Athena, Glue catalogue |
| Billed while they exist | Kinesis (Appendix A), MWAA, Redshift when active, QuickSight subscription, SageMaker endpoints (**none are created here**) |
| Other drivers | Athena data scanned, Glue job time, log volume, stored images, object versions |

The stored Lambda image (PyTorch) consumes credits even when the API is idle. Idle Lambda itself costs
nothing, but images, objects, versions and logs keep accruing.

## Controls

| Control | Where | Note |
|---|---|---|
| Budget alert | `alert_email` + `monthly_budget_usd` (`dev.tfvars`) | Warns at 80%. **It does not stop spending.** It counts usage even when credits pay for it |
| Confirm the SNS e-mail | Step 4.4 | Without it no alert reaches you |
| Athena scan cap | Terraform | 1 GB per query; add `WHERE dt >= '...'` to scan less |
| ECR image limit | Terraform | 10 images kept; tags are immutable |
| Log retention | Terraform | 14 days |
| S3 lifecycle | Terraform | Expires old data |
| Cost Explorer by tag | Billing | Filter by `Project=recsys` (**activate the tag** in Billing first) |
| Credits | Billing → Credits | Watch the remaining balance |

## When you are done

1. Turn streaming off when idle (`enable_streaming = false`, then apply).
2. Run the full clean-up (AWS_DEPLOYMENT.md, Step 12). AWS will not delete a non-empty bucket or
   repository; the Step 12 commands **permanently delete** the data in them.
3. Remove by hand: remote state bucket, GitHub OIDC provider, extra CloudWatch log groups, Glue jobs,
   the QuickSight subscription and your CLI access key.
4. Verify:
   ```powershell
   aws resourcegroupstaggingapi get-resources --tag-filters Key=Project,Values=recsys --query "ResourceTagMappingList[].ResourceARN"
   ```
   The list can lag and does not cover every resource type. **Check the Billing console the next day.**