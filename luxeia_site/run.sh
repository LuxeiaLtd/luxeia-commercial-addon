#!/usr/bin/env bash
# Starts the Luxeia site controller (docs/site-bus.md). The bus option holds
# a password, so it's exported, never put on a command line.
set -euo pipefail

APP="${LUXEIA_APP:-/opt/luxeia}"
DATA="${LUXEIA_DATA:-/data}"
OPTIONS="${LUXEIA_OPTIONS:-$DATA/options.json}"

log() { echo "[luxeia site] $*"; }
# The Supervisor's token, from s6's files (as the floor controller), for phone alerts
S6_ENV="${LUXEIA_S6_ENV:-/run/s6/container_environment}"
for name in SUPERVISOR_TOKEN HASSIO_TOKEN; do
  [ -n "${SUPERVISOR_TOKEN:-}" ] && break
  [ -r "$S6_ENV/$name" ] && SUPERVISOR_TOKEN="$(cat "$S6_ENV/$name")"
done
[ -n "${SUPERVISOR_TOKEN:-}" ] && export SUPERVISOR_TOKEN
export LUXEIA_HA_URL="${LUXEIA_HA_URL:-ws://supervisor/core/websocket}"

option() { python3 -c 'import json,sys; print(json.load(open(sys.argv[1])).get(sys.argv[2]) or "")' "$OPTIONS" "$1"; }

LUXEIA_BUS="$(option bus)"
LUXEIA_CODE="$(option luxeia_code)"
LUXEIA_FIRST_CODE="$(option first_account_code)"
LUXEIA_TENANT_URL="$(option tenant_url)"
export LUXEIA_BUS LUXEIA_CODE LUXEIA_FIRST_CODE LUXEIA_TENANT_URL
LUXEIA_VERSION="$(sed -n 's/^version: *"\{0,1\}\([^"]*\)"\{0,1\} *$/\1/p' "$APP/config.yaml" 2>/dev/null | head -n1 || true)"
export LUXEIA_VERSION
export LUXEIA_DATA="$DATA"
export LUXEIA_SITE="${LUXEIA_SITE:-/config/site.json}"
export PYTHONPATH="$APP"

if [ ! -f "$LUXEIA_SITE" ]; then
  log "Put the building's site file in this add-on's config folder as site.json, then start it again"
  exit 1
fi
log "Starting"
if [ -n "${LUXEIA_DRY:-}" ]; then
  echo "site=$LUXEIA_SITE bus=${#LUXEIA_BUS} code=${#LUXEIA_CODE} version=$LUXEIA_VERSION"
  exit 0
fi
exec python3 -m luxeia_sitectl
