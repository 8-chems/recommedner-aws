"""Launch a SageMaker Training Job, wait for completion, and pull the bundle locally.

Example:
    python scripts/train_sagemaker.py --bucket <lake_bucket> --role-arn <sagemaker_role_arn> \
        --image-uri <ecr_url>:train-v1
"""
import argparse
import json
import sys
import tarfile
import tempfile
import time
from pathlib import Path
from urllib.parse import urlparse

import boto3

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from recsys import config  # noqa: E402


def upload_training_data(s3, bucket: str, prefix: str, lake: Path) -> bool:
    """Upload silver/gold training files if present locally; return True if uploaded."""
    files = [*sorted((lake / "gold").glob("*.parquet")),
             *sorted((lake / "silver").glob("*.parquet"))]
    quality = lake / "silver" / "quality_report.json"
    if quality.exists():
        files.append(quality)
    if not files:
        return False
    for path in files:
        rel = path.relative_to(lake).as_posix()
        s3.upload_file(str(path), bucket, f"{prefix}/{rel}")
    return True


def safe_extract_tar(tar_path: Path, dest: Path) -> None:
    """Extract a model.tar.gz safely without path traversal."""
    dest.mkdir(parents=True, exist_ok=True)
    root = dest.resolve()
    with tarfile.open(tar_path, "r:gz") as tar:
        for member in tar.getmembers():
            target = (root / member.name).resolve()
            if not str(target).startswith(str(root)):
                raise ValueError(f"unsafe path in archive: {member.name}")
        tar.extractall(dest, filter="data")


def parse_s3_uri(uri: str) -> tuple[str, str]:
    parsed = urlparse(uri)
    if parsed.scheme != "s3" or not parsed.netloc:
        raise ValueError(f"invalid S3 URI: {uri}")
    return parsed.netloc, parsed.path.lstrip("/")


def run_sagemaker_training(
    bucket: str,
    role_arn: str,
    image_uri: str,
    region: str = "eu-north-1",
    instance_type: str = "ml.m5.large",
    epochs: int | None = None,
) -> Path:
    """Run training on AWS SageMaker and return the downloaded local bundle path."""
    s3 = boto3.client("s3", region_name=region)
    sm = boto3.client("sagemaker", region_name=region)
    job = f"recsys-{time.strftime('%Y%m%d-%H%M%S')}"
    in_prefix = f"training/input/{job}"
    lake = config.lake()
    has_data = upload_training_data(s3, bucket, in_prefix, lake)

    hyperparameters = {"epochs": str(epochs)} if epochs is not None else {}
    req: dict = {
        "TrainingJobName": job,
        "AlgorithmSpecification": {"TrainingImage": image_uri, "TrainingInputMode": "File"},
        "RoleArn": role_arn,
        "OutputDataConfig": {"S3OutputPath": f"s3://{bucket}/training/output/{job}"},
        "ResourceConfig": {"InstanceType": instance_type, "InstanceCount": 1, "VolumeSizeInGB": 20},
        "StoppingCondition": {"MaxRuntimeInSeconds": 3600},
        "HyperParameters": hyperparameters,
    }
    if has_data:
        req["InputDataConfig"] = [{
            "ChannelName": "training",
            "DataSource": {
                "S3DataSource": {
                    "S3DataType": "S3Prefix",
                    "S3Uri": f"s3://{bucket}/{in_prefix}/",
                    "S3DataDistributionType": "FullyReplicated",
                }
            },
        }]

    print(f"Starting SageMaker training job: {job} ({instance_type})")
    sm.create_training_job(**req)
    sm.get_waiter("training_job_completed_or_stopped").wait(TrainingJobName=job)
    desc = sm.describe_training_job(TrainingJobName=job)
    if desc["TrainingJobStatus"] != "Completed":
        raise RuntimeError(f"SageMaker job {job} ended with {desc['TrainingJobStatus']}: "
                           f"{desc.get('FailureReason', 'unknown')}")

    model_s3 = desc["ModelArtifacts"]["S3ModelArtifacts"]
    out_bucket, out_key = parse_s3_uri(model_s3)
    run_dir = config.artifacts() / "runs" / job
    bundle_dir = run_dir / "bundle"
    with tempfile.NamedTemporaryFile(suffix=".tar.gz", delete=False) as tmp:
        tmp_path = Path(tmp.name)
    try:
        s3.download_file(out_bucket, out_key, str(tmp_path))
        safe_extract_tar(tmp_path, bundle_dir)
    finally:
        tmp_path.unlink(missing_ok=True)

    config.artifacts().mkdir(parents=True, exist_ok=True)
    (config.artifacts() / "latest.json").write_text(json.dumps({"run": str(run_dir)}))
    print(f"Downloaded bundle to: {bundle_dir}")
    print("Next: python -m recsys.cli register")
    return bundle_dir


def main(argv=None):
    p = argparse.ArgumentParser(description="Run model training on AWS SageMaker")
    p.add_argument("--bucket", required=True, help="S3 lake bucket name")
    p.add_argument("--role-arn", required=True, help="SageMaker execution IAM role ARN")
    p.add_argument("--image-uri", required=True, help="ECR training image URI")
    p.add_argument("--region", default="eu-west-3")
    p.add_argument("--instance-type", default="ml.m5.large")
    p.add_argument("--epochs", type=int, default=None)
    a = p.parse_args(argv)
    run_sagemaker_training(a.bucket, a.role_arn, a.image_uri, a.region, a.instance_type, a.epochs)


if __name__ == "__main__":
    main()
