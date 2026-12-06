import base64
import json

import boto3
import pytest
from botocore.stub import ANY, Stubber
from moto import mock_aws

from recsys.registry.sagemaker import SageMakerRegistry
from recsys.streaming.kinesis import publish_kinesis
from recsys.streaming.lambda_handler import handler
from recsys.streaming.local import consume, publish
from recsys.streaming.schema import InvalidEvent, new_event, validate_event
from recsys.streaming.store import DynamoStore, SQLiteStore


@pytest.mark.parametrize("change", [{"schema_version": 2}, {"event_id": "x"}, {"event_type": "nope"},
                                    {"user_id": "1"}, {"timestamp": 9e12}, {"item_id": None},
                                    {"email": "a@b.c"}])
def test_schema_rejects(change):
    with pytest.raises(InvalidEvent):
        validate_event({**new_event("click", 1, 2), **change})


def test_local_pipeline_is_idempotent(tmp_path):
    queue, store, event = tmp_path / "q.jsonl", SQLiteStore(tmp_path / "f.db"), new_event("click", 1, 5)
    publish(queue, [event, event, {"bad": 1}, new_event("impression", 1, 6)])
    assert consume(queue, store, tmp_path / "lake") == {
        "processed": 2, "duplicates": 1, "invalid": 1, "failed": 0}
    assert store.recent_items(1) == [5]  # impressions do not change the profile
    assert consume(queue, store, tmp_path / "lake")["processed"] == 0
    assert queue.with_suffix(".dlq").exists()


@pytest.fixture
def aws(monkeypatch):
    for key in ("AWS_ACCESS_KEY_ID", "AWS_SECRET_ACCESS_KEY", "AWS_SESSION_TOKEN"):
        monkeypatch.setenv(key, "testing")
    monkeypatch.setenv("AWS_DEFAULT_REGION", "eu-west-3")
    with mock_aws():
        table = boto3.resource("dynamodb").create_table(
            TableName="f", BillingMode="PAY_PER_REQUEST",
            KeySchema=[{"AttributeName": "pk", "KeyType": "HASH"},
                       {"AttributeName": "sk", "KeyType": "RANGE"}],
            AttributeDefinitions=[{"AttributeName": n, "AttributeType": "S"} for n in ("pk", "sk")])
        sqs = boto3.client("sqs")
        yield DynamoStore(table), sqs, sqs.create_queue(QueueName="dlq")["QueueUrl"]


def kinesis_record(payload, seq):
    return {"kinesis": {"sequenceNumber": seq,
                        "data": base64.b64encode(json.dumps(payload).encode()).decode()}}


def test_lambda_handles_duplicates_and_poison_records(aws):
    store, sqs, dlq = aws
    event = new_event("purchase", 3, 9, value=10.5)
    batch = {"Records": [kinesis_record(event, "1"), kinesis_record(event, "2"),
                         kinesis_record({"x": 1}, "3")]}
    assert handler(batch, clients=aws) == {"batchItemFailures": []}
    assert store.recent_items(3) == [9]
    assert "Messages" in sqs.receive_message(QueueUrl=dlq)


def test_lambda_reports_transient_failure(aws):
    class Broken:
        def put(self, e):
            raise ConnectionError

    out = handler({"Records": [kinesis_record(new_event("click", 1, 2), "42")]},
                  clients=(Broken(), aws[1], aws[2]))
    assert out == {"batchItemFailures": [{"itemIdentifier": "42"}]}


def test_kinesis_retries_only_failed_records():
    class Client:
        calls = []

        def put_records(self, StreamName, Records):
            self.calls.append(len(Records))
            bad = len(self.calls) == 1
            return {"Records": [{"ErrorCode": "x"} if bad and i == 0 else {} for i in range(len(Records))]}

    client = Client()
    publish_kinesis(client, "s", [new_event("click", 1, 2), new_event("click", 2, 3)])
    assert client.calls == [2, 1]


def test_sagemaker_registration_requires_manual_approval():
    client = boto3.client("sagemaker", region_name="eu-west-3", aws_access_key_id="x",
                          aws_secret_access_key="x")
    with Stubber(client) as stub:
        package = "arn:aws:sagemaker:eu-west-3:1:model-package/g/1"
        stub.add_response("create_model_package", {"ModelPackageArn": package},
                          {"ModelPackageGroupName": "g", "ModelPackageDescription": ANY,
                           "ModelApprovalStatus": "PendingManualApproval",
                           "CustomerMetadataProperties": ANY, "InferenceSpecification": ANY})
        arn = SageMakerRegistry("g", client).register(
            {"model_version": "v1", "metrics": {"recall_at_10": 0.1}}, "img", "s3://b/m.tar.gz")
    assert arn.endswith("/1")
