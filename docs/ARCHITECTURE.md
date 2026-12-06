# Architecture

## What is deployed where
Your setup: AWS free plan, `eu-north-1`, no streaming. Nothing has yet been verified on a real AWS account.

```mermaid
flowchart LR
  subgraph Local
    D[Data] --> S[Silver] --> G[Gold] --> T[Training + MLflow] --> R[Registry: gates + approval]
    R --> API[Local API]
    SH[Shop / simulator] --> EV[(Event files + SQLite features)]
    EV --> API
    EV --> A[Analytics tables]
  end
  subgraph AWS
    ECR[(ECR)] --> L[Lambda API] --> CW[CloudWatch]
    S3[(S3)] --> ATH[Athena + Glue catalogue] --> QS[QuickSight, optional]
  end
  R -- export bundle, build image --> ECR
  EV -- upload_events.py --> S3
```

## Lifecycle
data → validation → features → training → evaluation → gates → approval → champion → serving →
monitoring → retraining.

- **First model:** there is no champion to compare with, so no experiment.
- **Later models:** optionally run as challenger in an A/B test (local only) before manual promotion.
  The registry still applies its offline gates, whatever the online result.
- **Retraining** is triggered by the drift check in Airflow. Promotion is never automatic.

## Storage layers
| Layer | Local path | S3 prefix | Written on S3 by |
|---|---|---|---|
| Bronze | `data/lake/bronze` | `bronze/events/dt=/event_type=/` | Firehose, **only with streaming** (expires after 90 days) |
| Silver | `data/lake/silver` | none | - |
| Gold features | `data/lake/gold` | `features/ds=/` | Airflow upload task, if `LAKE_BUCKET` is set |
| Analytics | `data/lake/analytics` | `analytics/recommendation_events/dt=/` | `upload_events.py`, or the Glue job |
| Models | `artifacts/` | `models/champion/`, `models/<version>/` | manual `s3 sync`; `register_sagemaker.py` |
| Query results | - | `athena-results/` | Athena (expires after 7 days) |

Airflow in Docker uses separate folders: `data/lake/airflow` and `artifacts/airflow`.

## Serving
1. Take the user's history from the bundle, plus recent events from the feature store.
2. The user tower builds a vector; FAISS retrieves candidates.
3. Rules remove seen and unavailable items and cap items per category.
4. Users with no history, or short lists, are filled with popular items.

## Decisions and trade-offs
| Decision | Why | Cost |
|---|---|---|
| One record per event in the feature store | Retries are harmless | Reads must filter by event type |
| FAISS exact search (`IndexFlatIP`) | Small catalogue, exact results | Time grows with catalogue; consider ANN or OpenSearch (not implemented) |
| File registry for the champion; SageMaker optional | Simple, free | Single machine, no authentication, not synchronised with SageMaker |
| Lambda + function URL, not an endpoint | No always-on compute | Slow cold start with PyTorch |
| Model baked into the image | Alias rollback restores code and model together | A new model needs a new image |
| Training on your machine | No training compute cost | Not scheduled or reproducible in the cloud |

## Two champions
The **local champion** is the registry pointer. The **cloud champion** is whatever image the Lambda
`live` alias points to. Promoting or rolling back one does not change the other.

## Without streaming
- The cloud API uses only the history stored in the model bundle.
- `/events` in the cloud writes to temporary Lambda storage: events are lost.
- Analytics in Athena is as fresh as your last upload.

## Personal data
| Place | User identifier |
|---|---|
| API logs; analytics tables, including those uploaded for Athena | pseudonymised |
| Bronze events, silver, local event files and feature store | **raw** |
| Gold `user_features` and `interaction_features`, **including the S3 `features/` copy** | **raw** |
| Model bundle (`arrays.npz`, `histories.json`), in S3 `models/` and in the image | **raw ids** or histories linked to them |
| DynamoDB (streaming only) | **raw** |

With synthetic or MovieLens data this is harmless. With real users, pseudonymise at ingestion before
any upload, and treat bundles and images as personal data.

## Profiles
| Profile | Settings | State |
|---|---|---|
| Local | no AWS | Tested; Docker images not built |
| AWS Basic (yours) | `enable_streaming = false`, then `api_image_uri` | `validate` and mock `plan` pass; never applied |
| Optional extras | `enable_model_registry`, `enable_quicksight_policy` | Same |
| Streaming | `enable_streaming` | Needs an account with Kinesis |
| Not usable yet | `enable_mwaa` (DAGs need a shared disk; also needs network settings), `enable_redshift` (no tables loaded) | Leave off |

## Known limits
See `STATUS.md`. Main ones: batch pipelines do not run on AWS, no challenger on Lambda, no per-user
authorisation or rate limiting.