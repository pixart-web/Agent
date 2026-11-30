#!/usr/bin/env bash
# Roll STAGING back to the previously deployed image digests (application only).
# The database is NOT downgraded automatically: roll back the schema only when the migration is
# proven reversible and no newer writes would be lost; otherwise roll forward with a fix or
# restore the pre-deploy backup into a fresh database (docs/infrastructure/KIKO-BACKUP-DISASTER-RECOVERY.md).
set -euo pipefail
cd "$(dirname "$0")"
STATE_DIR="${STAGING_STATE_DIR:-/var/lib/kiko-staging}"
[ -f "$STATE_DIR/previous.env" ] || { echo "no previous release recorded" >&2; exit 2; }
# shellcheck disable=SC1091
set -a; . "$STATE_DIR/previous.env"; set +a
echo "Plan: roll back to $STAGING_API_IMAGE / $STAGING_WEB_IMAGE on $(hostname)"
if [ "${1:-}" != "--confirm-host" ] || [ "${2:-}" != "$(hostname)" ]; then
  echo "Dry run. Re-run with --confirm-host $(hostname) to roll back."
  exit 0
fi
docker compose -f compose.staging.yml pull --quiet
docker compose -f compose.staging.yml up -d --remove-orphans api web worker ai-worker \
  outbox-dispatcher transactional-email-dispatcher automation-scheduler
./smoke.sh "https://$STAGING_DOMAIN"
cp "$STATE_DIR/previous.env" "$STATE_DIR/current.env"
echo "Rolled back."
