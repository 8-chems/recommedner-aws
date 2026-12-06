#!/usr/bin/env bash
# Publish a new version, smoke-test it, and only then move the "live" alias.
set -euo pipefail
fn="$1"; image="$2"
version=$(aws lambda update-function-code --function-name "$fn" --image-uri "$image" --publish \
  --query Version --output text)
aws lambda wait published-version-active --function-name "$fn" --qualifier "$version"
payload='{"version":"2.0","routeKey":"$default","rawPath":"/health","rawQueryString":"","headers":{},"requestContext":{"http":{"method":"GET","path":"/health","sourceIp":"127.0.0.1","protocol":"HTTP/1.1"}},"isBase64Encoded":false}'
out=$(mktemp)
aws lambda invoke --function-name "$fn" --qualifier "$version" --cli-binary-format raw-in-base64-out \
  --payload "$payload" "$out" >/dev/null
python3 -c 'import json,sys; r=json.load(open(sys.argv[1])); sys.exit(0 if r.get("statusCode")==200 else f"smoke test failed: {r}")' "$out"
aws lambda update-alias --function-name "$fn" --name live --function-version "$version"
echo "live -> version $version (rollback: scripts/rollback_lambda.sh $fn <previous-version>)"
