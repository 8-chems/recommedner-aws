import numpy as np
import pandas as pd
import pytest
import torch

from recsys.data.ingest import DataQualityError, synthetic, validate
from recsys.evaluation import metrics
from recsys.evaluation.offline import top_k
from recsys.features.build import interaction_features, temporal_split, user_features
from recsys.models.neural import TwoTower, false_negative_mask, sampled_softmax_loss
from recsys.ranking.rules import rank
from recsys.training.trainers import pad, sample_negatives


def frame(rows):
    return pd.DataFrame(rows, columns=["user_id", "item_id", "rating", "timestamp"])


def test_validate_removes_duplicates_keeping_latest():
    out, report = validate(frame([(1, 1, 3, 10), (1, 1, 5, 20), (2, 1, 4, 5)]))
    assert report["duplicates_removed"] == 1 and out[out.user_id == 1].rating.item() == 5


def test_validate_fails_on_bad_data_and_missing_columns():
    with pytest.raises(DataQualityError):
        validate(frame([(1, 1, 99, 10), (1, 2, 4, 10)]))
    with pytest.raises(DataQualityError):
        validate(pd.DataFrame({"user_id": [1]}))


def test_temporal_split_has_no_leakage():
    ratings, _ = synthetic(50, 60, 800)
    train, val, test = temporal_split(ratings)
    assert train.timestamp.max() < val.timestamp.min() <= val.timestamp.max() < test.timestamp.min()


def test_features():
    df = frame([(1, 1, 4, 0), (1, 2, 2, 86400)])
    assert user_features(df).mean_rating.item() == 3
    assert interaction_features(df).user_prior_count.tolist() == [0, 1]


def test_metrics_known_values():
    m = metrics.ranking_metrics([1, 2, 3], {1, 3, 9}, 3)
    assert m["recall"] == pytest.approx(2 / 3)
    assert m["precision"] == pytest.approx(2 / 3)
    assert m["map"] == pytest.approx((1 + 2 / 3) / 3)
    assert m["ndcg"] == pytest.approx((1 + 0.5) / (1 + 1 / np.log2(3) + 0.5))
    assert m["hit_rate"] == 1
    assert metrics.coverage([[1, 2], [2]], 4) == 0.5
    assert metrics.diversity([[1, 2]], {1: 0, 2: 0}) == 0
    assert metrics.novelty([[1]], [0, 0], 2) > 0


def test_top_k_excludes_padding_and_seen():
    assert top_k(np.array([9.0, 3.0, 2.0, 1.0]), {1}, 5) == [2, 3]


def test_two_tower_forward_is_normalised():
    model = TwoTower(5, 7, 3, dim=8)
    u = model.user_tower(torch.tensor([1, 0]), torch.tensor([[1, 2, 0], [0, 0, 0]]))
    v = model.item_tower(torch.tensor([1, 2]), torch.tensor([0, 1]), torch.tensor([3.0, 0.0]))
    assert torch.allclose(u.norm(dim=1), torch.ones(2)) and torch.allclose(v.norm(dim=1), torch.ones(2))


def test_known_positives_are_not_negatives():
    positives = torch.zeros(3, 4, dtype=torch.bool)
    positives[1, 1] = positives[1, 2] = positives[2, 3] = True
    mask = false_negative_mask(torch.tensor([1, 2]), torch.tensor([1, 2]), positives)
    assert mask.tolist() == [[False, True], [False, False]]
    u = torch.eye(2)
    assert torch.isfinite(sampled_softmax_loss(u, u, torch.zeros(2), mask, 0.1))


def test_negative_sampling_and_padding():
    positives = torch.zeros(2, 50, dtype=torch.bool)
    positives[1, 1:25] = True
    neg = sample_negatives(torch.ones(500, dtype=torch.long), positives, torch.Generator().manual_seed(0))
    assert (neg >= 25).all()
    assert pad([1, 2, 3], 2) == [2, 3] and pad([1], 3) == [1, 0, 0]


def test_ranking_rules():
    out = rank([(1, 0.9), (2, 0.8), (2, 0.1), (3, 0.7), (4, 0.6), (5, 0.5)], 3,
               seen=[1], unavailable=[3], category={2: 0, 4: 0, 5: 1}, max_per_category=1)
    assert [i for i, _ in out] == [2, 5]
