"""Cross-platform Lambda deploy: publish version, smoke-test /health, move 'live' alias."""
import argparse
import json
import sys

import boto3


def deploy(function_name: str, image_uri: str, region: str = "eu-west-3") -> str:
    """Update a container Lambda, verify /health on the published version, and update 'live'."""
    lam = boto3.client("lambda", region_name=region)
    resp = lam.update_function_code(FunctionName=function_name, ImageUri=image_uri, Publish=True)
    version = resp["Version"]
    lam.get_waiter("function_updated_v2").wait(FunctionName=function_name, Qualifier=version)
    payload = json.dumps({
        "version": "2.0",
        "routeKey": "$default",
        "rawPath": "/health",
        "rawQueryString": "",
        "headers": {},
        "requestContext": {
            "http": {"method": "GET", "path": "/health", "sourceIp": "127.0.0.1", "protocol": "HTTP/1.1"}
        },
        "isBase64Encoded": False,
    }).encode()
    inv = lam.invoke(FunctionName=function_name, Qualifier=version, Payload=payload)
    body = json.loads(inv["Payload"].read())
    if body.get("statusCode") != 200:
        raise RuntimeError(f"smoke test failed on version {version}: {body}")
    lam.update_alias(FunctionName=function_name, Name="live", FunctionVersion=version)
    print(f"live -> version {version}")
    return version


def main(argv=None):
    p = argparse.ArgumentParser(description="Publish, smoke-test, and alias a Lambda container image")
    p.add_argument("function_name")
    p.add_argument("image_uri")
    p.add_argument("--region", default="eu-west-3")
    a = p.parse_args(argv)
    try:
        deploy(a.function_name, a.image_uri, a.region)
    except Exception as err:
        sys.exit(str(err))


if __name__ == "__main__":
    main()
