#!/bin/sh
set -eu

CREDENTIAL_FILE="${MARKETS_GH_CREDENTIAL_FILE:-/run/credentials/opencode.service/github-token}"
if [ -z "${GH_TOKEN:-}" ] && [ -r "$CREDENTIAL_FILE" ]; then
  GH_TOKEN="$(cat "$CREDENTIAL_FILE")"
  export GH_TOKEN
fi

REAL_GH="${MARKETS_REAL_GH:-/usr/bin/gh}"
exec "$REAL_GH" "$@"
