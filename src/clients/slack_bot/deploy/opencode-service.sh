#!/bin/sh
set -eu

if [ -n "${CREDENTIALS_DIRECTORY:-}" ]; then
  if [ -f "$CREDENTIALS_DIRECTORY/github-token" ]; then
    export GH_TOKEN="$(cat "$CREDENTIALS_DIRECTORY/github-token")"
  fi
  if [ -f "$CREDENTIALS_DIRECTORY/opencode-password" ]; then
    export OPENCODE_SERVER_PASSWORD="$(cat "$CREDENTIALS_DIRECTORY/opencode-password")"
  fi
fi

OPENCODE_BIN="${OPENCODE_BIN:-/home/foo/.opencode/bin/opencode}"
exec "$OPENCODE_BIN" serve --service
