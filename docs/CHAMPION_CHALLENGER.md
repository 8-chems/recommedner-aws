# Champion / Challenger

How a trained model becomes the model in service, and how a candidate is compared with the current one.
This file complements the [AWS Deployment Guide](docs/AWS_DEPLOYMENT.md) (Steps 5, 6, 7, 10 and 13).

- **Champion:** the one approved model currently in service for an environment.
- **Challenger:** a candidate compared with the champion.
- **Where it happens:** registry, gates, approval, promotion and rollback run **locally**. The cloud only
  serves a bundle that you export and deploy.

---

## 1. Lifecycle

```
VALIDATED -> APPROVED -> CHAMPION -> ARCHIVED
        \-> REJECTED
```

| Stage | Meaning |
|---|---|
| `VALIDATED` | Registered and passed the gates |
| `APPROVED` | A person approved it |
| `CHAMPION` | Promoted: the model in service |
| `ARCHIVED` | Replaced by a newer champion |
| `REJECTED` | Failed a gate |

A failed candidate **never replaces** the champion. The first model has no champion to beat.

---

## 2. Commands

Run from the repository root, after `python -m recsys.cli train` (deployment guide Step 5).

```powershell
python -m recsys.cli register
python -m recsys.cli status       # copy model_version; stage must be VALIDATED
python -m recsys.cli approve --version <model_version> --by "your name"
python -m recsys.cli promote --version <model_version> --by "your name"
python scripts/export_champion.py
Get-ChildItem model_bundle
```

`model_bundle/` must contain `model.pt`, `arrays.npz`, `meta.json` and `histories.json`.
If you already have a champion you do not need a new one: go straight to `export_champion.py`.

Local rollback to the previous champion:
```powershell
python -m recsys.cli rollback --by "your name"
```

---

## 3. Promotion gates

Defined in `configs/promotion.yaml`. The thresholds are **illustrative, not calibrated**: tune them
before relying on them.

| Gate | Rule |
|---|---|
| Recall | Must exceed the champion's |
| NDCG | May not drop beyond a tolerance |
| Coverage | Minimum number of distinct items recommended |
| p95 latency | Must stay under a threshold |
| Error rate | Must stay under a threshold |
| Data quality | The input data must have passed validation |

How the comparison is made:
- If the data changed, the champion is **re-scored on the new validation set first**, using the history
  stored in its bundle, so both models are judged on the same data.
- Latency is measured **in-process, without HTTP**. It does not include Lambda cold starts or network time.
- `error_rate` is **0 unless supplied**, so that gate passes trivially by default.

### Why a model may be rejected (`failed_gates`)

| Message | Meaning |
|---|---|
| recall does not improve over champion | Normal when you retrain on identical data |
| ndcg regressed beyond tolerance | Ranking got worse |
| coverage below minimum | Too few distinct items recommended |
| p95 latency above threshold | Scoring too slow on this machine |
| data quality did not pass | Fix the input data |

---

## 4. From champion to the cloud API

Promotion does **not** change the cloud API. The model is baked into the Lambda image:

1. Promote locally (section 2) and run `python scripts/export_champion.py`.
2. Build and push a new image with a new tag (tags are immutable), then move the `live` alias
   (deployment guide Step 10.1), or let CD do it (see `CI_CD.md`).
3. Keep `s3://<bucket>/models/champion/` in sync (`aws s3 sync model_bundle ...`): CD downloads it.
4. Check which model is served: `python scripts/call_api.py "$URL/models/current"`.

Roll back the cloud API by moving the alias to a previous Lambda version (deployment guide Step 10.2).
The local registry and the cloud alias are **rolled back separately**.

The SageMaker Model Registry (optional, Step 10.3) holds a governance record with status
`PendingManualApproval`. It is **not synchronised** with the local registry, and it is not used to serve.

---

## 5. Running a challenger

### Locally (A/B test)

1. Export or copy the challenger's bundle to a second folder.
2. Set `CHALLENGER_BUNDLE` to that bundle.
3. Set `enabled: true` in `configs/experiment.yaml`.
4. Restart the API: it reads the champion and the experiment definition **at start-up**.
5. Check the definition: `http://localhost:8000/experiments/exp-001`.

See `AB_TESTING.md` for the analysis.

### In the cloud

Not supported at the moment. The deployed API serves the single bundle inside its image and
`/experiments/exp-001` returns `"enabled": false`. Without streaming, new clicks do not change what is
served either. Compare challengers locally, and deploy only the one you promote.

---

## 6. Limitations

- Gate thresholds are illustrative and have not been calibrated on real traffic.
- Latency is in-process and `error_rate` defaults to 0, so two of the gates are weak checks.
- Promotion on synthetic data is only a test of the plumbing, not evidence about model quality.
- Nothing here has been applied to a real AWS account yet; the local pipeline and tests have been run.