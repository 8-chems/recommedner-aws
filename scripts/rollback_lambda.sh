#!/usr/bin/env bash
set -euo pipefail
aws lambda update-alias --function-name "$1" --name live --function-version "$2"
