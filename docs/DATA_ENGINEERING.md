# Data engineering

How data goes from raw files to model inputs. Commands are run in the deployment guide, Step 5.

```powershell
python -m recsys.cli ingest      # bronze CSV -> validated silver Parquet
python -m recsys.cli features    # temporal split and gold features
```

| Command | Look for | Files |
|---|---|---|
| `ingest` | `"passed": true`, a `dataset_version` | `data/lake/silver/`, `quality_report.json` |
| `features` | non-zero `train`, `val`, `test` | `data/lake/gold/` |

## Ingest

`ingest` writes bronze CSV, then validated silver Parquet and `quality_report.json`.
Validation (`data/ingest.py`): required columns, numeric types and ranges. It **fails** if more than 5% of
rows are invalid or the input is empty. It keeps the latest rating per (user, item). Missing categories
become `unknown`. Timestamps are Unix seconds, UTC. `dataset_version` is a content hash.

## Features

`features` (`features/build.py`): positives are ratings >= `positive_rating`; global time split (80/10/10);
user, item and interaction features use data up to the training cut-off only (no leakage).
These feature tables support analysis; the Two-Tower derives history, activity and popularity itself.

## Dataset

Set in `configs/base.yaml` -> `data.source`.

- **`synthetic`** (default): latent-factor data. Good for testing the plumbing, **meaningless as a result**.
- **`movielens`**: `ml-latest-small` from https://grouplens.org/datasets/movielens/ .
  Run `python scripts/download_movielens.py` first. Format: `ratings.csv`, `movies.csv`.
  Read the README in the archive for licence terms (research use; redistribution and commercial use are
  restricted), so it is not bundled.

Limitations: explicit ratings, not impressions or purchases; no exposure information; rating time is not
consumption time.

## On AWS

The S3 lake bucket (`recsys-dev-lake-<account-id>`) holds model files and `analytics/`. The pipeline above
runs locally on `data/lake/`; nothing here uploads bronze/silver/gold.

## Glue (streaming only)

Only relevant if streaming is enabled (deployment guide, Appendix A). Firehose writes **raw** events to
`bronze/`; to get them into Athena, upload `analytics/etl/glue_events_job.py`, create a Spark job with
parameters `--BUCKET` and `--PSEUDONYM_KEY_SSM`, and a role that can read `bronze/`, write `analytics/`
and read that SSM parameter. **Untested.** Glue job time is billed.