#!/usr/bin/env bash
# Deploy Kiko to an isolated STAGING host (run ON the staging host, from deploy/staging).
#
#   STAGING_API_IMAGE=registry/kiko-api@sha256:... STAGING_WEB_IMAGE=registry/kiko-web@sha256:... \
#   STAGING_ENV_FILE=/secure/kiko-staging.env STAGING_SECRETS_DIR=/secure/kiko-staging-secrets \
#   STAGING_DOMAIN=kiko-staging.example.com ACME_EMAIL=ops@example.com STAGING_REDIS_PASSWORD=... \
#   ./deploy.sh --confirm-host "$(hostname)"
#
# Without --confirm-host matching this machine's hostname it only prints the plan (dry run).
# Steps: validate env -> backup current DB (if any) -> pull pinned images -> migrate -> start
# -> wait for /ready -> smoke test -> record the deployed digests for rollback.
set -euo pipefail
cd "$(dirname "$0")"

CONFIRM=""
[ "${1:-}" = "--confirm-host" ] && CONFIRM="${2:-}"
STATE_DIR="${STAGING_STATE_DIR:-/var/lib/kiko-staging}"
COMPOSE=(docker compose -f compose.staging.yml)

for var in STAGING_API_IMAGE STAGING_WEB_IMAGE STAGING_ENV_FILE STAGING_SECRETS_DIR STAGING_DOMAIN; do
  [ -n "${!var:-}" ] || { echo "missing $var" >&2; exit 2; }
done
case "$STAGING_API_IMAGE$STAGING_WEB_IMAGE" in
  *@sha256:*@sha256:*) ;;
  *) echo "images must be pinned by digest (@sha256:)" >&2; exit 2 ;;
esac
case "$STAGING_DOMAIN" in
  *staging*) ;;
  *) echo "refusing: STAGING_DOMAIN does not look like a staging host" >&2; exit 2 ;;
esac

echo "Plan: deploy $STAGING_API_IMAGE / $STAGING_WEB_IMAGE to $STAGING_DOMAIN on $(hostname)"
if [ "$CONFIRM" != "$(hostname)" ]; then
  echo "Dry run. Re-run with --confirm-host $(hostname) to deploy."
  exit 0
fi

echo "1/6 validate environment"
docker run --rm --env-file /dev/null -v "$STAGING_ENV_FILE:/env:ro" --entrypoint python \
  "$STAGING_API_IMAGE" -m app.scripts.validate_environment --env-file /env

mkdir -p "$STATE_DIR"
if "${COMPOSE[@]}" ps --status running --services 2>/dev/null | grep -q '^postgres$'; then
  echo "2/6 backup current database"
  "${COMPOSE[@]}" --profile ops run --rm backup
else
  echo "2/6 no running database (first deploy): skipping backup"
fi

echo "3/6 pull pinned images"
"${COMPOSE[@]}" pull --quiet

echo "4/6 migrate (single job)"
"${COMPOSE[@]}" up -d postgres redis mailpit
"${COMPOSE[@]}" run --rm migrate

echo "5/6 start services and wait for readiness"
"${COMPOSE[@]}" up -d --remove-orphans
for _ in $(seq 1 60); do
  "${COMPOSE[@]}" exec -T api python -c "import urllib.request; urllib.request.urlopen('http://localhost:8000/ready')" \
    >/dev/null 2>&1 && break
  sleep 5
done

echo "6/6 smoke test"
./smoke.sh "https://$STAGING_DOMAIN"

# Keep the previous release for rollback, then record this one.
[ -f "$STATE_DIR/current.env" ] && cp "$STATE_DIR/current.env" "$STATE_DIR/previous.env"
printf 'STAGING_API_IMAGE=%s\nSTAGING_WEB_IMAGE=%s\nDEPLOYED_AT=%s\n' \
  "$STAGING_API_IMAGE" "$STAGING_WEB_IMAGE" "$(date -u +%FT%TZ)" > "$STATE_DIR/current.env"
echo "Deployed. Rollback: ./rollback.sh --confirm-host $(hostname)"
