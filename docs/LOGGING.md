# Logging

What the API logs, and how to read it on AWS. See [AWS_DEPLOYMENT.md](AWS_DEPLOYMENT.md), Step 8.3.

## What is logged

One JSON line per request: `timestamp`, `request_id`, route template, `status`, `latency_ms`,
`model_version`, experiment id and group, `candidate_count`, `user_pseudonym` (keyed HMAC).
Fields named `user_id`, `email`, `ip`, `name`, `api_key` or `authorization` are redacted.

Redaction covers **structured fields only**: do not put identifiers in message text.

## Pseudonyms

The pseudonym key is the SSM parameter `/recsys/dev/pseudonym-key`, read at apply time.
Changing it changes every pseudonym, so old and new logs and analytics no longer join.
Pseudonymised data is still personal data under GDPR.

## Locally

Run uvicorn with `--no-access-log`, otherwise its access log prints user ids in URLs:
```powershell
uvicorn recsys.serving.main:app --port 8000 --no-access-log
```

## On AWS

```powershell
aws logs tail /aws/lambda/recsys-dev-api --since 15m
```
Raw user ids should **not** appear. If one does, treat it as a bug.

- Log group: `/aws/lambda/recsys-dev-api`, retained 14 days (Terraform).
- On Lambda, latency and errors are also emitted in Embedded Metric Format.
- Console: CloudWatch -> Dashboards -> `recsys-dev`; the API alarms notify the confirmed SNS e-mail.
- Log volume is billed: do not log more than needed.

## Troubleshooting

| Symptom | Check |
|---|---|
| API `502` or timeout | `aws logs tail ...`; the first call after idle is a cold start, retry once |
| API `503` | No model in the image: rebuild after `export_champion.py` |
| API `401` / `403` | `x-api-key` missing or wrong (401); AWS signature or IAM (403) |
| Nothing in the log group | Wrong region (use `eu-north-1`) or function not deployed |