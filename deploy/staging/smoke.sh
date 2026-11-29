#!/usr/bin/env bash
# Read-only smoke test of a Kiko deployment: health, readiness, security headers, web, and that
# /metrics is not public. Usage: ./smoke.sh https://kiko-staging.example.com
set -euo pipefail
BASE="${1:?usage: smoke.sh <base url>}"
fail() { echo "FAIL $*" >&2; exit 1; }

code=$(curl -s -o /dev/null -w '%{http_code}' "$BASE/health") ; [ "$code" = 200 ] || fail "/health $code"
ready=$(curl -s "$BASE/ready")
echo "$ready" | grep -q '"status":"ready"' || fail "/ready $ready"
headers=$(curl -sI "$BASE/")
echo "$headers" | grep -qi '^strict-transport-security' || fail "missing HSTS"
code=$(curl -s -o /dev/null -w '%{http_code}' "$BASE/") ; [ "$code" = 200 ] || fail "web $code"
code=$(curl -s -o /dev/null -w '%{http_code}' "$BASE/metrics") ; [ "$code" != 200 ] || fail "/metrics is public"
code=$(curl -s -o /dev/null -w '%{http_code}' "$BASE/api/v1/auth/me") ; [ "$code" = 401 ] || fail "auth/me $code"
echo "PASS smoke $BASE"
