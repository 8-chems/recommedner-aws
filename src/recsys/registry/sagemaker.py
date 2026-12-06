"""SageMaker Model Registry adapter. Needs AWS credentials; tests use botocore Stubber."""
import boto3


class SageMakerRegistry:
    def __init__(self, group: str, client=None, region="eu-west-3"):
        self.group = group
        self.client = client or boto3.client("sagemaker", region_name=region)

    def register(self, record: dict, image_uri: str, model_data_url: str) -> str:
        """Create a model package awaiting manual approval. The group is made by Terraform."""
        meta = {k: str(record[k])[:256] for k in
                ("model_version", "dataset_version", "git_commit", "mlflow_run_id", "architecture")
                if record.get(k) is not None}
        meta.update({k: str(v) for k, v in record["metrics"].items()
                     if k.startswith(("recall", "ndcg", "coverage"))})
        resp = self.client.create_model_package(
            ModelPackageGroupName=self.group,
            ModelPackageDescription=f"two_tower {record['model_version']}",
            ModelApprovalStatus="PendingManualApproval",
            CustomerMetadataProperties=meta,
            InferenceSpecification={
                "Containers": [{"Image": image_uri, "ModelDataUrl": model_data_url}],
                "SupportedContentTypes": ["application/json"],
                "SupportedResponseMIMETypes": ["application/json"]})
        return resp["ModelPackageArn"]

    def set_approval(self, arn: str, approved: bool, reason: str):
        self.client.update_model_package(
            ModelPackageArn=arn, ApprovalDescription=reason,
            ModelApprovalStatus="Approved" if approved else "Rejected")
