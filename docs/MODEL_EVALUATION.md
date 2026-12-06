# Evaluation

How models are scored. Run as part of `python -m recsys.cli train` (deployment guide, Step 5).

## Method

Temporal split, full-catalogue ranking, consumed items removed (train for validation; train + val for
test). Models compared: popularity, item-item, matrix factorisation, Two-Tower.
Users unseen in training get popularity and are counted in `cold_users`; items outside the catalogue
are ignored.

Metrics at K: recall, precision, NDCG, MAP, hit rate, coverage, diversity (share of item pairs with
different categories), novelty (-log2 popularity).

## Outputs

`artifacts/runs/<run_id>/`: `report.json`, `comparison.csv`, `comparison.png`.
Read them **before** registering or deploying anything. Be suspicious if the Two-Tower does not beat
popularity.

## Link with promotion

The same metrics feed the promotion gates (`configs/promotion.yaml`, see `CHAMPION_CHALLENGER.md`).
Passing a gate is not proof of quality.

## Caveats

- Offline scores measure agreement with past behaviour, not business impact.
- The category cap used by serving is not applied offline, so online lists differ.
- **Synthetic data is only a test of the plumbing.** Its categories come from the same latent factors
  that generate the interactions, which favours models that use them.
- Report several seeds before claiming one model beats another.
- Hyperparameters were not searched.
- Latency in the gates is measured in-process, not through Lambda.