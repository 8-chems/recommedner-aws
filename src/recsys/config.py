"""Configuration: YAML files plus environment overrides. No secrets live here."""
import os
import subprocess
from pathlib import Path

import yaml

ROOT = Path(os.getenv("RECSYS_HOME", Path(__file__).resolve().parents[2]))


def load(name: str = "base") -> dict:
    return yaml.safe_load((ROOT / "configs" / f"{name}.yaml").read_text())


def lake(cfg: dict | None = None) -> Path:
    cfg = cfg or load()
    path = Path(os.getenv("RECSYS_DATA_ROOT", cfg["data"]["root"]))
    return path if path.is_absolute() else ROOT / path


def artifacts() -> Path:
    return Path(os.getenv("RECSYS_ARTIFACTS", ROOT / "artifacts"))


def git_commit() -> str:
    try:
        return subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True,
                                       stderr=subprocess.DEVNULL).strip()
    except (OSError, subprocess.CalledProcessError):
        return os.getenv("GIT_COMMIT", "unknown")
