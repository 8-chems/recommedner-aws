# Security

See [AWS_DEPLOYMENT.md](AWS_DEPLOYMENT.md), Steps 2, 3 and 15.4.

## Checklist

- [x] No credentials in code; `.env` ignored
- [x] S3 encrypted, private, TLS only
- [x] Secrets are SSM SecureStrings (`/recsys/dev/api-key`, `/recsys/dev/pseudonym-key`)
- [x] Scoped IAM roles (not reviewed by an IAM analyser); GitHub OIDC instead of access keys
- [x] Function URL requires IAM; API key enforced when set, mandatory in prod
- [x] Pseudonymous ids in logs and analytics
- [x] Model weights loaded with `weights_only=True`
- [x] DynamoDB, SQS, Kinesis encrypted (only exist if streaming is enabled)
- [ ] Per-caller authorisation: any key holder with IAM access can request any user's recommendations
- [ ] Rate limiting: put API Gateway usage plans or CloudFront + WAF in front
- [ ] Secrets Manager at run time: Lambda env vars currently hold the keys (also in Terraform state)
- [ ] Restrict access to raw ids in `bronze/` and local `silver/`
- [ ] Separate AWS accounts for dev and prod; CloudTrail review; dependency scanning

## Your account

- Enable **MFA** on root and on your working user. Do not use root for daily work.
- `AdministratorAccess` on the working user is acceptable only for a personal learning account.
- Never commit, paste in a chat or store in `.env` your access key. **Delete it when you finish.**
  With SSO configured on a paid account, prefer `aws sso login`.
- **`terraform.tfstate` contains the API key after Step 7.** Do not commit or share it. A remote state
  bucket must be versioned and encrypted.
- Check `git status` before committing: no `.env`, `*.tfstate`, `artifacts/` or `model_bundle/`.

## Data

- Pseudonymised data is still personal data under GDPR.
- Changing the pseudonym key changes every pseudonym; old and new analytics no longer join.
- `/events` trusts the caller's user id. In the cloud without streaming, `POST /events` writes to
  temporary Lambda storage: do not use it there.
- Redaction in logs covers structured fields only (`LOGGING.md`).