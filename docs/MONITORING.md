# Monitoring

## Local

- `/health`: requests, errors, p95 of the last 1000 requests.
- `python -m recsys.cli monitor`: drift report. PSI of rating and popularity, unknown user/item rate.
  The PSI threshold 0.2 is a rule of thumb. Drift compares train vs test periods, not live features.
- Concentration of impressed items: in the `analytics_dag` reports.
- Airflow task failures are logged by a callback; connect a notifier for real alerts.

## AWS (current account, streaming off)

Created by the API deployment (deployment guide Step 7.2) and the base stack (Step 4):

| Item | What it gives you |
|---|---|
| Two API alarms | API errors and duration |
| CloudWatch dashboard `recsys-dev` | API metrics (`Recsys/API`, Lambda invocations, errors, duration) |
| SNS topic `recsys-dev-alerts` | E-mail notifications |
| Budget `recsys-dev-monthly` | Warns at 80% of `monthly_budget_usd`; **it does not stop spending** |
| Log group `/aws/lambda/recsys-dev-api` | One JSON line per request (`LOGGING.md`) |

Alarms notify only if `alert_email` is set **and the SNS subscription is confirmed**. No confirmation,
no alerts. Thresholds are examples: tune them.

Quick checks:
```powershell
python scripts/call_api.py "$URL/health"
aws logs tail /aws/lambda/recsys-dev-api --since 15m
```
`/health` needs the AWS signature (IAM) but not the API key. The first call after idle is slow (cold start).

## Only with streaming (Appendix A, not on this account)

Alarms and dashboard panels for processor errors, iterator age, dead-letter depth and Firehose freshness
exist only when `enable_streaming = true`.

## Not covered

Embedding distributions, live feature drift, X-Ray, CPU/memory panels and AWS cost panels
(use Cost Explorer; see `COST.md`).