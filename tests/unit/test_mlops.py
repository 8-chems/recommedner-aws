import json
from collections import Counter
from datetime import datetime, timezone

import numpy as np
import pandas as pd
import pytest

from recsys import config
from recsys.experiments import statistics as st
from recsys.experiments.assignment import assign
from recsys.experiments.report import analyse
from recsys.monitoring.drift import psi
from recsys.monitoring.logs import pseudonym
from recsys.registry.local import Registry, RegistryError, check_gates

GATES = config.load("promotion")
NOW = datetime(2026, 6, 1, tzinfo=timezone.utc)


def record(version="v1", recall=0.2, **kw):
    base = {"model_version": version, "model_name": "two_tower", "dataset_version": "d",
            "metrics": {"recall_at_10": recall, "ndcg_at_10": 0.2, "coverage": 0.3},
            "p95_latency_ms": 5, "data_quality_passed": True, "created_at": 0}
    return {**base, **kw}


def bundle(tmp_path, rec):
    path = tmp_path / rec["model_version"]
    path.mkdir()
    for f in ("model.pt", "arrays.npz", "histories.json"):
        (path / f).write_text("x")
    (path / "meta.json").write_text(json.dumps(rec))
    return path


@pytest.mark.parametrize("candidate", [
    record(recall=0.2), record(recall=0.3, p95_latency_ms=None),
    record(recall=0.3, data_quality_passed=False), record(recall=0.3, dataset_version="other"),
    record(recall=0.3, error_rate=0.5), {"metrics": {}}])
def test_gates_reject(candidate):
    assert check_gates(candidate, record(), GATES)


def test_lifecycle_promotion_and_rollback(tmp_path):
    reg = Registry(tmp_path / "r.json")
    for rec in (record("v1", 0.2), record("v2", 0.3)):
        reg.evaluate_and_register(bundle(tmp_path, rec), GATES)
        with pytest.raises(RegistryError):
            reg.promote(rec["model_version"], "a")  # not approved yet
        reg.approve(rec["model_version"], "a")
        reg.promote(rec["model_version"], "a")
    assert reg.state()["champion"] == "v2" and reg.state()["versions"]["v1"]["stage"] == "ARCHIVED"
    bad = reg.evaluate_and_register(bundle(tmp_path, record("v3", 0.1)), GATES)
    assert bad["stage"] == "REJECTED" and reg.state()["champion"] == "v2"
    reg.rollback("a")
    assert reg.state()["champion"] == "v1"
    assert [h["event"] for h in reg.state()["history"]][-1] == "rollback"
    assert Registry(tmp_path / "r.json", env="prod").champion() is None


def experiment(**kw):
    return {**config.load("experiment"), "enabled": True, **kw}


def test_assignment_is_stable_and_follows_allocation():
    exp = experiment(allocation={"control": 0.9, "treatment": 0.1}, excluded_users=[7])
    groups = [assign(u, exp, NOW) for u in range(10000, 20000)]
    assert groups == [assign(u, exp, NOW) for u in range(10000, 20000)]
    assert 800 < Counter(groups)["treatment"] < 1200
    assert assign(7, exp, NOW) is None
    assert assign(1, experiment(enabled=False), NOW) is None
    assert assign(1, exp, datetime(2030, 1, 1, tzinfo=timezone.utc)) is None


def test_statistics():
    assert 8000 < st.sample_size(0.05, 0.01) < 8300
    assert st.two_proportions(50, 1000, 50, 1000)["p_value"] == pytest.approx(1)
    assert st.two_proportions(50, 1000, 100, 1000)["p_value"] < 0.001
    assert st.srm({"control": 600, "treatment": 400}, {"control": 0.5, "treatment": 0.5})["mismatch"]
    assert st.minimum_detectable_effect(0.05, 10000) < st.minimum_detectable_effect(0.05, 1000)
    assert st.bootstrap_diff(np.zeros(100), np.ones(100))["ci"] == [1.0, 1.0]


def test_report_refuses_to_pick_a_winner_early():
    rows = []
    for u in range(200):
        group = "control" if u % 2 else "treatment"
        for kind in ["impression"] + (["purchase"] if group == "treatment" else []):
            rows.append({"event_id": f"{u}{kind}", "experiment_id": "exp-001", "group": group,
                         "user_pseudonym": str(u), "event_type": kind, "item_id": 1,
                         "value": 10.0, "timestamp": u})
    out = analyse(pd.DataFrame(rows), experiment())
    assert out["decision"].startswith("continue")
    done = analyse(pd.DataFrame(rows), experiment(baseline_conversion=0.5, mde_absolute=0.45, min_days=0))
    assert done["decision"].startswith("eligible")


def test_pseudonym_and_psi():
    assert pseudonym(1) == pseudonym(1) != pseudonym(2)
    ref = np.random.default_rng(0).normal(size=2000)
    assert psi(ref, ref) < 1e-6 < 0.2 < psi(ref, ref + 2)


def test_sagemaker_entrypoint_runs_standalone(tmp_path, monkeypatch):
    from recsys.training.sagemaker_entry import run_job

    data_dir = tmp_path / "input"
    model_dir = tmp_path / "model"
    output_dir = tmp_path / "output"
    monkeypatch.setenv("RECSYS_DATA_ROOT", str(data_dir))
    monkeypatch.setenv("RECSYS_ARTIFACTS", str(output_dir / "artifacts"))
    report = run_job(data_dir, model_dir, output_dir, epochs=1)
    assert report["bundle"] is not None
    for required in ("model.pt", "arrays.npz", "meta.json", "histories.json"):
        assert (model_dir / required).exists()
    assert (output_dir / "report.json").exists()
