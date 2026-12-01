#!/usr/bin/env bash
# Starts the Luxeia building controller (luxeia_building), which becomes the
# facilities controller or a floor's, as its set-up code says.
#
# The add-on base image starts this through s6-overlay, which keeps the
# Supervisor's token in files rather than the environment: read it back from
# there. The options hold codes, so they're exported, never put on a command line.
set -euo pipefail

APP="${LUXEIA_APP:-/opt/luxeia}"
DATA="${LUXEIA_DATA:-/data}"
OPTIONS="${LUXEIA_OPTIONS:-$DATA/options.json}"
S6_ENV="${LUXEIA_S6_ENV:-/run/s6/container_environment}"

log() { echo "[luxeia] $*"; }

for name in SUPERVISOR_TOKEN HASSIO_TOKEN; do
  [ -n "${SUPERVISOR_TOKEN:-}" ] && break
  [ -r "$S6_ENV/$name" ] && SUPERVISOR_TOKEN="$(cat "$S6_ENV/$name")"
done
if [ -z "${SUPERVISOR_TOKEN:-}" ]; then
  log "No access to Home Assistant (no Supervisor token): stopping"
  exit 1
fi
export SUPERVISOR_TOKEN
export LUXEIA_HA_URL="${LUXEIA_HA_URL:-ws://supervisor/core/websocket}"

option() { python3 -c 'import json,sys; print(json.load(open(sys.argv[1])).get(sys.argv[2]) or "")' "$OPTIONS" "$1"; }
LUXEIA_CODE="$(option luxeia_code)"
LUXEIA_TENANT_URL="$(option tenant_url)"
LUXEIA_FIRST_CODE="$(option first_account_code)"
export LUXEIA_CODE LUXEIA_TENANT_URL LUXEIA_FIRST_CODE
LUXEIA_VERSION="$(sed -n 's/^version: *"\{0,1\}\([^"]*\)"\{0,1\} *$/\1/p' "$APP/config.yaml" 2>/dev/null | head -n1 || true)"
export LUXEIA_VERSION
export LUXEIA_DATA="$DATA"
# Only if an engineer gives one by hand: normally the building's layout comes from Luxeia's admin page
export LUXEIA_SITE="${LUXEIA_SITE:-/config/site.json}"
export LUXEIA_WATCHDOG_PORT=8765
export PYTHONPATH="$APP"

log "Starting"
if [ -n "${LUXEIA_DRY:-}" ]; then
  # tests: show what would run, without the secrets
  echo "token=${#SUPERVISOR_TOKEN} code=${#LUXEIA_CODE} version=$LUXEIA_VERSION"
  exit 0
fi
exec python3 -m luxeia_building
