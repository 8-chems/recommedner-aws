"""Copy the current champion bundle to ./model_bundle for the Lambda image build."""
import argparse
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from recsys import config  # noqa: E402
from recsys.registry.local import Registry  # noqa: E402

p = argparse.ArgumentParser()
p.add_argument("--env", default="dev")
env = p.parse_args().env
champion = Registry(config.artifacts() / "registry.json", env).champion()
if not champion:
    sys.exit(f"no champion in environment {env}")
shutil.rmtree("model_bundle", ignore_errors=True)
shutil.copytree(champion["artifact"], "model_bundle")
print(champion["model_version"])
