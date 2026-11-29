#!/usr/bin/env bash
# Starts the Luxeia floor controller (docs/floor-controller.md).
#
# The add-on base image starts this through s6-overlay, which keeps the
# Supervisor's token in files rather than the environment (the residential
# add-on found this the hard way, 27 October 2026): read it back from there.
# The token and the site key are exported, never put on a command line.
set -euo pipefail

APP="${LUXEIA_APP:-/opt/luxeia}"
DATA="${LUXEIA_DATA:-/data}"
OPTIONS="${LUXEIA_OPTIONS:-$DATA/options.json}"
S6_ENV="${LUXEIA_S6_ENV:-/run/s6/container_environment}"

log() { echo "[luxeia floor] $*"; }

for name in SUPERVISOR_TOKEN HASSIO_TOKEN; do
  [ -n "${SUPERVISOR_TOKEN:-}" ] && break
  [ -r "$S6_ENV/$name" ] && SUPERVISOR_TOKEN="$(cat "$S6_ENV/$name")"
done
if [ -z "${SUPERVISOR_TOKEN:-}" ]; then
  log "No access to Home Assistant (no Supervisor token): stopping"
  exit 1
fi
export SUPERVISOR_TOKEN

# The add-on's options (floor, site key), read without putting them on a command line
option() { python3 -c 'import json,sys; print(json.load(open(sys.argv[1])).get(sys.argv[2]) or "")' "$OPTIONS" "$1"; }
LUXEIA_FLOOR="$(option floor)"
LUXEIA_SITE_KEY="$(option site_key)"
LUXEIA_BUS="$(option bus)"
LUXEIA_CODE="$(option luxeia_code)"
if [ -z "$LUXEIA_FLOOR" ]; then
  log "Set this NUC's floor in the add-on's Configuration tab, then start it again"
  exit 1
fi
export LUXEIA_FLOOR LUXEIA_SITE_KEY LUXEIA_BUS LUXEIA_CODE
LUXEIA_VERSION="$(sed -n 's/^version: *"\{0,1\}\([^"]*\)"\{0,1\} *$/\1/p' "$APP/config.yaml" 2>/dev/null | head -n1 || true)"
export LUXEIA_VERSION
export LUXEIA_DATA="$DATA"
export LUXEIA_SITE="${LUXEIA_SITE:-/config/site.json}"
export LUXEIA_HA_URL="${LUXEIA_HA_URL:-ws://supervisor/core/websocket}"
export PYTHONPATH="$APP"

log "Starting for floor $LUXEIA_FLOOR"
if [ -n "${LUXEIA_DRY:-}" ]; then
  # tests: show what would run, without the secrets
  echo "floor=$LUXEIA_FLOOR site=$LUXEIA_SITE ha=$LUXEIA_HA_URL token=${#SUPERVISOR_TOKEN} key=${#LUXEIA_SITE_KEY} code=${#LUXEIA_CODE}"
  exit 0
fi
exec python3 -m luxeia_floor
