from pathlib import Path

import pandas as pd

from recsys.data.ingest import validate

SAMPLE = Path(__file__).resolve().parents[2] / "data" / "sample"


def test_sample_dataset_is_valid():
    assert validate(pd.read_csv(SAMPLE / "ratings.csv"))[1]["passed"]
