"""Call the IAM-protected Lambda function URL with a signed request.

Uses your AWS CLI credentials; the application key comes from the API_KEY environment variable.
"""
import os
import sys
import urllib.error
import urllib.request

import boto3
from botocore.auth import SigV4Auth
from botocore.awsrequest import AWSRequest

if len(sys.argv) != 2:
    sys.exit("usage: python scripts/call_api.py https://<id>.lambda-url.<region>.on.aws/health")
url = sys.argv[1]
region = url.split(".lambda-url.")[1].split(".")[0]
request = AWSRequest(method="GET", url=url, headers={"x-api-key": os.getenv("API_KEY", "")})
SigV4Auth(boto3.Session().get_credentials(), "lambda", region).add_auth(request)
try:
    with urllib.request.urlopen(urllib.request.Request(url, headers=dict(request.headers)), timeout=60) as r:
        print(r.status, r.read().decode())
except urllib.error.HTTPError as error:
    print(error.code, error.read().decode())
    sys.exit(1)
