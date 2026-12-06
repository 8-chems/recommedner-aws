# Training

Training runs **on your computer** (deployment guide Step 5). Nothing is trained in AWS in the current
setup; the Lambda API only serves an exported bundle.

Models: popularity, item-item cosine, BPR matrix factorisation, Two-Tower. Settings: `configs/base.yaml`.

```powershell
$env:PYTHONPATH = "src"
python -m recsys.cli ingest      # bronze CSV -> validated silver Parquet
python -m recsys.cli features    # temporal split and gold features
python -m recsys.cli train       # all four models
```
Outputs: `artifacts/runs/<run_id>/` (`comparison.csv`, `comparison.png`, `report.json`) and a bundle path.
Read the comparison before going further; be suspicious if the Two-Tower does not beat popularity.
Experiments can be browsed in MLflow (`MLFLOW.md`).

## Two-Tower

- **User** = id embedding + mean of the last 20 item embeddings + history length.
- **Item** = id + category + popularity.
- Outputs are L2-normalised.
- **Loss:** in-batch sampled softmax with logQ correction (popularity-proportional estimate). Known
  training positives are masked out of the negatives; items the user would like but never saw can still
  act as negatives.
- 10% user-id dropout helps unknown users.

## Training details

Each training example only sees history preceding it. Popularity features are computed over the whole
training period. Seeds, Adam, LR reduction on plateau, gradient clipping, early stopping on validation
NDCG, best checkpoint saved.

GPU is used if present (**untested**; serving loads on CPU).

## Data

`data.source: synthetic` (default) tests the plumbing only; results are meaningless. For MovieLens, run
`python scripts/download_movielens.py` first (see `DATA_ENGINEERING.md`).

## After training

Register, approve, promote and export (`REGISTRY.md`), then deploy (deployment guide Steps 6 and 7).
SageMaker training jobs (deployment guide, Appendix B) depend on files that are not in the checked
project copy: use local training.