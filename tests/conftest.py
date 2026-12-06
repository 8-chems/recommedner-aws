import json

import pytest

from recsys import config


@pytest.fixture(scope="session")
def workspace(tmp_path_factory):
    """Small end-to-end run shared by integration tests; never touches the real data/artifacts."""
    mp = pytest.MonkeyPatch()
    root = tmp_path_factory.mktemp("ws")
    mp.setenv("RECSYS_DATA_ROOT", str(root / "lake"))
    mp.setenv("RECSYS_ARTIFACTS", str(root / "artifacts"))
    mp.delenv("MLFLOW_TRACKING_URI", raising=False)
    cfg = config.load()
    cfg["synthetic"] = {"users": 80, "items": 100, "interactions": 3000}
    for name in ("mf", "two_tower"):
        cfg[name].update(epochs=2, batch_size=256)
    from recsys.data.ingest import ingest
    from recsys.features.build import build
    from recsys.training.pipeline import run
    ingest(config.lake(cfg), cfg)
    build(config.lake(cfg), cfg)
    report = run(cfg, track=True)
    yield {"root": root, "cfg": cfg, "report": json.loads(json.dumps(report))}
    mp.undo()
