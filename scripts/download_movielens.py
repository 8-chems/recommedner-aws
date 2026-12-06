"""Download MovieLens latest-small from GroupLens. Read their README/licence first."""
import io
import sys
import urllib.request
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from recsys import config  # noqa: E402

URL = "https://files.grouplens.org/datasets/movielens/ml-latest-small.zip"
dest = config.lake() / "external"
dest.mkdir(parents=True, exist_ok=True)
with urllib.request.urlopen(URL, timeout=60) as response:
    zipfile.ZipFile(io.BytesIO(response.read())).extractall(dest)
print(f"extracted to {dest}; now set data.source: movielens in configs/base.yaml")
