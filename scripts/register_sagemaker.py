"""Upload a bundle to S3 and register it in SageMaker Model Registry (needs AWS credentials).
Governance record only: the image does not implement SageMaker's /ping + /invocations contract."""
import argparse
import json
import sys
import tarfile
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
import boto3  # noqa: E402

from recsys.registry.sagemaker import SageMakerRegistry  # noqa: E402

p = argparse.ArgumentParser()
for name in ("bundle", "bucket", "group", "image-uri"):
    p.add_argument(f"--{name}", required=True)
a = p.parse_args()
meta = json.loads((Path(a.bundle) / "meta.json").read_text())
key = f"models/{meta['model_version']}/model.tar.gz"
with tempfile.NamedTemporaryFile(suffix=".tar.gz") as tmp:
    with tarfile.open(tmp.name, "w:gz") as tar:
        for f in Path(a.bundle).iterdir():
            tar.add(f, arcname=f.name)
    boto3.client("s3").upload_file(tmp.name, a.bucket, key)
print(SageMakerRegistry(a.group).register(meta, a.image_uri, f"s3://{a.bucket}/{key}"))
