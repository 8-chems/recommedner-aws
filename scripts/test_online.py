"""Online end-to-end tests against the deployed AWS Lambda Function URL (SigV4 + API key).

Works identically on Windows, macOS, and Linux using boto3 credentials.
"""
import argparse
import json
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

import boto3
from botocore.auth import SigV4Auth
from botocore.awsrequest import AWSRequest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from recsys.streaming.schema import new_event  # noqa: E402


def signed_request(
    session: boto3.Session,
    method: str,
    url: str,
    region: str,
    headers: dict[str, str] | None = None,
    body: dict | None = None,
) -> tuple[int, dict]:
    """Send an AWS SigV4-signed HTTP request to a Lambda Function URL."""
    creds = session.get_credentials()
    if creds is None:
        raise RuntimeError("No AWS credentials found. Run 'aws sso login' or configure credentials.")
    frozen = creds.get_frozen_credentials()
    req_headers = {"Content-Type": "application/json", **(headers or {})}
    data = json.dumps(body).encode() if body is not None else None
    aws_req = AWSRequest(method=method, url=url, data=data, headers=req_headers)
    SigV4Auth(frozen, "lambda", region).add_auth(aws_req)
    req = urllib.request.Request(url, data=data, headers=dict(aws_req.headers), method=method)
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            return resp.status, json.loads(resp.read().decode())
    except urllib.error.HTTPError as err:
        raw = err.read().decode()
        try:
            payload = json.loads(raw)
        except json.JSONDecodeError:
            payload = {"raw": raw}
        return err.code, payload


def verify_online(
    base_url: str,
    api_key: str,
    region: str = "eu-west-3",
    user_id: int = 7,
    k: int = 5,
    dynamodb_table: str | None = None,
) -> None:
    """Run health, current model, recommendation, and event ingestion checks."""
    session = boto3.Session(region_name=region)
    base = base_url.rstrip("/")
    auth_headers = {"x-api-key": api_key}

    code, health = signed_request(session, "GET", f"{base}/health", region)
    assert code == 200 and health.get("status") == "ok", f"/health failed ({code}): {health}"
    print(f"[PASS] GET /health -> {health}")

    code, current = signed_request(session, "GET", f"{base}/models/current", region, auth_headers)
    assert code == 200 and current.get("model_version"), f"/models/current failed ({code}): {current}"
    print(f"[PASS] GET /models/current -> version={current['model_version']}")

    code, recs = signed_request(session, "GET", f"{base}/recommendations/{user_id}?k={k}", region,
                                auth_headers)
    assert code == 200 and len(recs.get("items", [])) > 0, f"/recommendations failed ({code}): {recs}"
    first_item = recs["items"][0]["item_id"]
    print(f"[PASS] GET /recommendations/{user_id}?k={k} -> strategy={recs['strategy']}, "
          f"items={len(recs['items'])}, top_item={first_item}")

    event = new_event("click", user_id, first_item, model_version=current["model_version"])
    code, ev_resp = signed_request(session, "POST", f"{base}/events", region, auth_headers, event)
    assert code == 202 and ev_resp.get("accepted") is True, f"POST /events failed ({code}): {ev_resp}"
    print(f"[PASS] POST /events -> {ev_resp}")

    if dynamodb_table:
        from boto3.dynamodb.conditions import Key

        ddb = session.resource("dynamodb").Table(dynamodb_table)
        for _ in range(10):
            resp = ddb.query(KeyConditionExpression=Key("pk").eq(f"USER#{user_id}"))
            if resp.get("Items"):
                print(f"[PASS] DynamoDB {dynamodb_table} -> "
                      f"{len(resp['Items'])} history item(s) for user {user_id}")
                return
            time.sleep(2)
        raise AssertionError(f"No DynamoDB feature rows appeared in {dynamodb_table} for user {user_id}")


def main(argv=None):
    p = argparse.ArgumentParser(description="Run online smoke tests against AWS Lambda Function URL")
    p.add_argument("--url", required=True, help="Lambda Function URL (from terraform output api_url)")
    p.add_argument("--region", default="eu-west-3")
    p.add_argument("--api-key", help="API key value (defaults to reading --api-key-ssm from SSM)")
    p.add_argument("--api-key-ssm", default="/recsys/dev/api-key", help="SSM parameter name for API key")
    p.add_argument("--user-id", type=int, default=7)
    p.add_argument("--k", type=int, default=5)
    p.add_argument("--verify-dynamodb-table", default=None,
                   help="Optional DynamoDB feature table name to verify streaming ingestion")
    a = p.parse_args(argv)
    api_key = a.api_key
    if not api_key:
        ssm = boto3.client("ssm", region_name=a.region)
        api_key = ssm.get_parameter(Name=a.api_key_ssm, WithDecryption=True)["Parameter"]["Value"]
    verify_online(a.url, api_key, a.region, a.user_id, a.k, a.verify_dynamodb_table)


if __name__ == "__main__":
    main()
