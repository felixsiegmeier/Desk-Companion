#!/usr/bin/env bash
# Copies the service to the Pi and restarts it.
#
# Runtime state stays on the Pi: learned memory, tone notes, turn logs, the
# session files and .env are never sent. Wiping them from the laptop by accident
# would be the expensive mistake, so they are excluded, not just ignored.
#
# Usage: ./deploy.sh <user@host>

set -euo pipefail

HOST="${1:-}"
if [ -z "$HOST" ]; then
  echo "usage: $0 <user@host>" >&2
  exit 2
fi
DEST="~/desk-companion-service/"
HERE="$(cd "$(dirname "$0")" && pwd)"

rsync -az --delete \
  --exclude '.env' \
  --exclude 'logs/' \
  --exclude 'media/' \
  --exclude 'state/' \
  --exclude 'memory/' \
  --exclude 'style/' \
  --exclude '__pycache__/' \
  --exclude 'systemd/' \
  "$HERE/" "$HOST:$DEST"

ssh "$HOST" 'mkdir -p ~/desk-companion-service/{logs,state,memory,style} && sudo systemctl restart desk-companion.service && curl --retry 10 --retry-delay 1 --retry-connrefused -fsS http://127.0.0.1:8080/health'
echo
