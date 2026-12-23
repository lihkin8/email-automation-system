#!/usr/bin/env bash
# Checks a running container from outside: smoke.sh [base URL]
# It needs no account and changes no data.
set -euo pipefail

base="${1:-http://127.0.0.1:8080}"
body=$(mktemp)
headers=$(mktemp)
trap 'rm -f "$body" "$headers"' EXIT

fail() {
  echo "FAIL: $*" >&2
  cat "$headers" "$body" >&2
  exit 1
}

# expect <path> <status> [text in the headers or body]...
expect() {
  local path=$1 status=$2 got text
  shift 2
  got=$(curl -sS --max-time 10 -o "$body" -D "$headers" -w '%{http_code}' "$base$path")
  [ "$got" = "$status" ] || fail "$path answered $got, not $status"
  for text in "$@"; do
    grep -aqi -- "$text" "$headers" "$body" || fail "$path lacks: $text"
  done
  echo "ok   $status $path"
}

curl -sS --retry 30 --retry-delay 1 --retry-all-errors --max-time 10 -o /dev/null "$base/health"

expect /health 200 '{"status":"ok"}'
expect / 200 'id="root"' 'cache-control: no-cache' 'content-security-policy:'
asset=$(grep -o '/assets/[^"]*\.js' "$body" | head -n 1)
[ -n "$asset" ] || fail "the page names no script"
expect "$asset" 200 'immutable' 'x-content-type-options: nosniff'
expect /campaigns 200 'id="root"'
expect /assets/missing.js 404
expect /api/nothing-here 404 'application/json' '"detail"'
expect /api/users/settings 401 'application/json'
expect /track/1/00000000-0000-0000-0000-000000000000.gif 200 'content-type: image/gif'
