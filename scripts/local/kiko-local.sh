#!/usr/bin/env bash
# Kiko local test environment (macOS, native services, no Docker).
#
# Everything runs on this Mac only, bound to 127.0.0.1, with Kiko-only data:
#   postgres  dedicated PostgreSQL 16 cluster   127.0.0.1:55432  (db/user kiko_local)
#   redis     dedicated Redis                   127.0.0.1:56379  (password protected)
#   mailpit   email capture (nothing leaves)    SMTP 127.0.0.1:56025, UI http://127.0.0.1:58025
#   api       FastAPI (uvicorn)                 http://localhost:8000
#   worker    Celery worker: actions and automations (queue celery)
#   aiworker  Celery worker: model work, plans and agent runs (queue ai, one at a time)
#   outbox    outbox dispatcher
#   mailer    transactional email dispatcher -> Mailpit
#   scheduler runs scheduled automations when they fall due
#   web       Next.js web client (email links)  http://localhost:3000
#   (AI)      local models via the Ollama service  http://127.0.0.1:11434 (not managed here)
#   tunnel    OPTIONAL, only with `start tunnel`: public https address (Cloudflare quick tunnel)
#             in front of a webhooks-only app on 127.0.0.1:8010, for WhatsApp messages
#
# Data, secrets and logs live in $KIKO_LOCAL_HOME (default ~/.kiko-local) and survive
# stop/restart. This script never deletes that directory.
#
# Usage: scripts/local/kiko-local.sh <command> [service...]
#   start [svc...]    start all services (or the ones named); runs migrations first
#   stop [svc...]     stop services gracefully (data is kept)
#   restart [svc...]  stop then start
#   status            show each service and the API health
#   logs [svc] [-f]   show (or follow) a service log; no service = list log files
#   migrate           apply Alembic migrations and seed the built-in agents
#   test              run the backend smoke test (fictitious data) against the running stack
#   test-persisted    after a restart: sign in again with the account the last test created
#   desktop-e2e       run the real macOS app journey (debug build) against this backend
#   ai-eval           evaluate every AI flow with the real local model (slow, minutes)
#   idor-sweep        cross-tenant authorization sweep over every API operation with an id
#   perf              bounded latency/concurrency probe of the main API endpoints
#   restore-drill     backup kiko_local, restore into kiko_restore_test, verify on a second API (:8100)
#   startup [runs]    cold-start the installed /Applications/Kiko.app N times (default 5); median/p95
#   open-link <url>   open an emailed http://localhost:3000/... link in the Kiko macOS app
#   accounts          create temporary acceptance accounts (owner + every role) -> ~/.kiko-local/test-accounts.txt
#   role-matrix       role permission sweep (viewer read-only, members cannot administer)
#   workflows         end-to-end: projects with linked tasks, scheduled automations (needs scheduler)
#   psql              open psql on the Kiko local database
#   env               print the non-secret configuration
set -euo pipefail

REPO="$(cd "$(dirname "$0")/../.." && pwd)"
API_DIR="$REPO/apps/api"
WEB_DIR="$REPO/apps/web"
H="${KIKO_LOCAL_HOME:-$HOME/.kiko-local}"
# Data kept in a disk image next to the checkout (e.g. on an external exFAT disk, where
# PostgreSQL needs an APFS volume): attach it when the data folder is not reachable yet.
DATA_IMAGE="${KIKO_LOCAL_DATA_IMAGE:-$REPO/../KikoData.sparsebundle}"
if [ ! -d "$H" ] && [ -d "$DATA_IMAGE" ]; then
  hdiutil attach -quiet "$DATA_IMAGE" || true
fi
# Persistent port choices (e.g. KIKO_LOCAL_PG_PORT=55433 when another project uses 55432).
# shellcheck disable=SC1091
[ -f "$H/ports.env" ] && { set -a; . "$H/ports.env"; set +a; }
PG_BIN="${KIKO_LOCAL_PG_BIN:-/opt/homebrew/opt/postgresql@16/bin}"
PY="${KIKO_LOCAL_PYTHON:-$REPO/.venv/bin/python}"
PG_PORT="${KIKO_LOCAL_PG_PORT:-55432}"
REDIS_PORT="${KIKO_LOCAL_REDIS_PORT:-56379}"
SMTP_PORT="${KIKO_LOCAL_SMTP_PORT:-56025}"
MAIL_UI_PORT="${KIKO_LOCAL_MAIL_UI_PORT:-58025}"
# Second, Kiko-only Ollama for image models: Ollama removed image generation in 0.32.6, so
# the last official build with it (0.32.5) is unpacked in $H/ollama-image/current and reads
# the same model store. The shared Homebrew Ollama is not touched.
IMAGE_PORT="${KIKO_LOCAL_IMAGE_PORT:-11435}"
API_PORT="${KIKO_LOCAL_API_PORT:-8000}"
# Webhooks-only app behind the optional Cloudflare tunnel (start tunnel).
HOOKS_PORT="${KIKO_LOCAL_HOOKS_PORT:-8010}"
WEB_PORT="${KIKO_LOCAL_WEB_PORT:-3000}"
ALL_SERVICES=(postgres redis mailpit imagegen api worker aiworker outbox mailer scheduler web)

RUN="$H/run"
LOGS="$H/logs"
SECRETS="$H/secrets.env"
OVERRIDES="$H/overrides.env"

say() { printf '%s\n' "$*"; }
die() { printf 'kiko-local: %s\n' "$*" >&2; exit 1; }

port_busy() { lsof -nP -iTCP:"$1" -sTCP:LISTEN >/dev/null 2>&1; }

wait_port() { # port seconds
  local i
  for ((i = 0; i < $2 * 4; i++)); do port_busy "$1" && return 0; sleep 0.25; done
  return 1
}

pid_of() { local f="$RUN/$1.pid"; [ -f "$f" ] && cat "$f" || true; }

alive() { local p; p="$(pid_of "$1")"; [ -n "$p" ] && kill -0 "$p" 2>/dev/null; }

# After a restart of the Mac the old pid files can name unrelated processes, and a service
# would look "already running". Forget the ones written before this boot.
forget_old_pids() {
  local boot f
  boot="$(/usr/sbin/sysctl -n kern.boottime | sed -E 's/^\{ sec = ([0-9]+).*/\1/')"
  for f in "$RUN"/*.pid "$H/postgres/postmaster.pid"; do
    [ -f "$f" ] && [ "$(/usr/bin/stat -f %m "$f")" -lt "$boot" ] || continue
    if [ "$f" = "$H/postgres/postmaster.pid" ] && port_busy "$PG_PORT"; then continue; fi
    rm -f "$f"
  done
}

# Tell the Kiko app on this Mac where this script is, so it can start the services itself.
register_engine() {
  local dir="$HOME/Library/Application Support/pt.pixart.kiko"
  mkdir -p "$dir"
  "$PY" -c 'import json, sys; json.dump({"script": sys.argv[1]}, open(sys.argv[2], "w"))' \
    "$REPO/scripts/local/kiko-local.sh" "$dir/local-engine.json"
}

kill_tree() { # pid signal
  local child
  for child in $(pgrep -P "$1" 2>/dev/null || true); do kill_tree "$child" "$2"; done
  kill "-$2" "$1" 2>/dev/null || true
}

ensure_tools() {
  [ -x "$PG_BIN/initdb" ] || die "PostgreSQL 16 not found at $PG_BIN (brew install postgresql@16)"
  command -v redis-server >/dev/null || die "redis-server not found (brew install redis)"
  command -v mailpit >/dev/null || die "mailpit not found (brew install mailpit)"
  [ -x "$PY" ] || die "Python venv not found at $PY (see docs/desktop/KIKO-LOCAL-TEST-ENVIRONMENT.md)"
}

# --- one-time initialisation (idempotent) ---------------------------------------------
init_home() {
  mkdir -p "$H" "$RUN" "$LOGS" "$H/redis" "$H/mailpit" "$H/smoke"
  chmod 700 "$H"
  if [ ! -f "$SECRETS" ]; then
    umask 077
    {
      echo "# Generated by kiko-local.sh for this Mac only. Not used anywhere else."
      echo "KIKO_LOCAL_PG_PASSWORD=$(openssl rand -hex 24)"
      echo "KIKO_LOCAL_REDIS_PASSWORD=$(openssl rand -hex 24)"
      echo "AUTH_SECRET_KEY=$(openssl rand -hex 32)"
    } > "$SECRETS"
    umask 022
  fi
  if [ ! -f "$OVERRIDES" ]; then
    cat > "$OVERRIDES" <<'EOF'
# Local overrides for the Kiko local test environment (read after the defaults).
# Restart the API/worker after editing: scripts/local/kiko-local.sh restart api worker outbox
#
# Local AI (Ollama on this Mac). Kiko never calls external inference APIs.
# AI_LOCAL_MODEL=gemma4:12b-it-qat
# AI_LOCAL_STRUCTURED_MODE=native_schema   # use "prompted" for models without schema support
# AI_REQUEST_TIMEOUT_SECONDS=180
EOF
    chmod 600 "$OVERRIDES"
  fi
}

load_secrets() {
  # shellcheck disable=SC1090
  set -a; . "$SECRETS"; set +a
}

# Fernet key for connector credentials and webhook secrets (0.7). Added once to existing
# installs; never printed.
ensure_integration_key() {
  grep -q '^INTEGRATION_ENCRYPTION_KEY=' "$SECRETS" && return 0
  umask 077
  echo "INTEGRATION_ENCRYPTION_KEY=$(openssl rand 32 | base64 | tr '+/' '-_')" >> "$SECRETS"
  umask 022
}

# Environment shared by the API and background processes.
write_api_env() {
  ensure_integration_key
  load_secrets
  umask 077
  # Written to a temporary file and renamed: background services source api.env while the
  # next service is being started, so the file must never be seen half-written.
  local tmp="$RUN/api.env.$$"
  cat > "$tmp" <<EOF
APP_NAME="Kiko API (local)"
APP_ENV=development
API_PORT=$API_PORT
WEB_ORIGINS=http://localhost:$WEB_PORT,http://127.0.0.1:$WEB_PORT
TRUSTED_HOSTS=localhost,127.0.0.1
DATABASE_URL=postgresql+psycopg://kiko_local:$KIKO_LOCAL_PG_PASSWORD@127.0.0.1:$PG_PORT/kiko_local
REDIS_URL=redis://:$KIKO_LOCAL_REDIS_PASSWORD@127.0.0.1:$REDIS_PORT/0
CELERY_BROKER_URL=redis://:$KIKO_LOCAL_REDIS_PASSWORD@127.0.0.1:$REDIS_PORT/1
AUTH_SECRET_KEY=$AUTH_SECRET_KEY
AUTH_COOKIE_SECURE=false
AUTH_COOKIE_SAMESITE=lax
AUTH_REQUIRE_EMAIL_VERIFICATION=true
AUTH_RATE_LIMIT_ENABLED=true
# Production keeps 10 per minute; one person on this Mac running the test suites back to
# back needs more. The limit stays on, so the 429 path is still exercised.
AUTH_RATE_LIMIT_REQUESTS=${KIKO_LOCAL_AUTH_RATE_LIMIT:-60}
PUBLIC_WEB_URL=http://localhost:$WEB_PORT
TRANSACTIONAL_EMAIL_ENABLED=true
TRANSACTIONAL_EMAIL_FROM=kiko-local@example.com
SMTP_HOST=127.0.0.1
SMTP_PORT=$SMTP_PORT
SMTP_STARTTLS=false
SMTP_USERNAME=
SMTP_PASSWORD=
AI_PROVIDER=ollama
AI_LOCAL_BASE_URL=http://127.0.0.1:${KIKO_LOCAL_OLLAMA_PORT:-11434}
AI_LOCAL_MODEL=${KIKO_LOCAL_AI_MODEL:-gemma4:12b-it-qat}
AI_LOCAL_STRUCTURED_MODE=native_schema
AI_REQUEST_TIMEOUT_SECONDS=180
AI_IMAGE_MODEL=${KIKO_LOCAL_AI_IMAGE_MODEL:-x/flux2-klein}
AI_IMAGE_BASE_URL=http://127.0.0.1:$IMAGE_PORT
MEDIA_STORAGE_DIR=$H/media
EMAIL_INTEGRATION_ENABLED=false
CALENDAR_INTEGRATION_ENABLED=false
GITHUB_INTEGRATION_ENABLED=false
CODEX_INTEGRATION_ENABLED=false
OUTBOX_POLL_INTERVAL_SECONDS=2
INTEGRATION_ENCRYPTION_KEY=$INTEGRATION_ENCRYPTION_KEY
# Kiko 0.7: autonomy, local speech (Whisper), ecosystem. Everything stays on this Mac.
AUTONOMY_AUTO_PLAN=true
PUBLIC_API_URL=http://localhost:$API_PORT
SPEECH_MODEL_DIR=$H/models/whisper
SSO_SIGNING_KEY_FILE=$H/sso-signing-key.pem
# Local only: lets webhooks be tested against a receiver on this Mac (http://127.0.0.1:...).
WEBHOOK_ALLOW_PRIVATE_HOSTS=true
DESKTOP_UPDATE_MANIFEST=$H/updates/latest.json
WEBHOOK_PUBLIC_URL_FILE=$RUN/tunnel.url
EOF
  grep -E '^[A-Z_]+=' "$OVERRIDES" >> "$tmp" || true
  mv -f "$tmp" "$RUN/api.env"
  umask 022
}

# Run a command with the API environment loaded, from apps/api.
with_api_env() {
  (set -a; . "$RUN/api.env"; set +a; cd "$API_DIR"; "$@")
}

pg_env() { load_secrets; export PGPASSWORD="$KIKO_LOCAL_PG_PASSWORD"; }

init_postgres() {
  [ -f "$H/postgres/PG_VERSION" ] && return 0
  say "initialising dedicated PostgreSQL cluster in $H/postgres"
  load_secrets
  local pw; pw="$(mktemp)"
  printf '%s\n' "$KIKO_LOCAL_PG_PASSWORD" > "$pw"
  LC_ALL=C LANG=C "$PG_BIN/initdb" -D "$H/postgres" -U kiko_local --pwfile="$pw" \
    --auth=scram-sha-256 -E UTF8 --locale=C > "$LOGS/postgres-initdb.log"
  rm -f "$pw"
  cat >> "$H/postgres/postgresql.conf" <<EOF

# kiko-local
port = $PG_PORT
listen_addresses = '127.0.0.1'
unix_socket_directories = '$RUN'
EOF
}

# --- services --------------------------------------------------------------------------
start_bg() { # name logfile command...
  local name="$1" log="$2"; shift 2
  (exec nohup "$@" >> "$log" 2>&1 < /dev/null) &
  echo $! > "$RUN/$name.pid"
}

start_postgres() {
  init_postgres
  if "$PG_BIN/pg_ctl" -D "$H/postgres" status >/dev/null 2>&1; then tune_postgres; say "postgres: already running"; return; fi
  port_busy "$PG_PORT" && die "port $PG_PORT is used by another process; choose another with KIKO_LOCAL_PG_PORT=<port> in $H/ports.env"
  # -p overrides the port written into postgresql.conf when the cluster was created.
  LC_ALL=C LANG=C "$PG_BIN/pg_ctl" -D "$H/postgres" -l "$LOGS/postgres.log" -o "-p $PG_PORT" -w -t 30 start > /dev/null
  pg_env
  if ! "$PG_BIN/psql" -h 127.0.0.1 -p "$PG_PORT" -U kiko_local -d postgres -tAc \
      "select 1 from pg_database where datname='kiko_local'" | grep -q 1; then
    "$PG_BIN/createdb" -h 127.0.0.1 -p "$PG_PORT" -U kiko_local kiko_local
  fi
  tune_postgres
  say "postgres: running on 127.0.0.1:$PG_PORT"
}

# KIKO_LOCAL_SLOW_DISK=1 in $H/ports.env (data on a mechanical disk, where one flush takes
# hundreds of ms): commits do not wait for the disk, so a power cut can lose about the last
# second of changes but never corrupts the database, and tables are read into memory in the
# background so the first visit to a screen is fast. Without it the defaults are restored.
tune_postgres() {
  pg_env
  local psql=("$PG_BIN/psql" -qAt -h 127.0.0.1 -p "$PG_PORT" -U kiko_local -d kiko_local)
  if [ "${KIKO_LOCAL_SLOW_DISK:-0}" != 1 ]; then
    "${psql[@]}" -c "alter system reset synchronous_commit" -c "select pg_reload_conf()" > /dev/null
    return
  fi
  "${psql[@]}" -c "alter system set synchronous_commit = off" -c "select pg_reload_conf()" > /dev/null
  ("${psql[@]}" -c "set client_min_messages = error; create extension if not exists pg_prewarm" \
    -c "select count(pg_prewarm(c.oid::regclass)) from pg_class c
        where c.relnamespace = 'public'::regnamespace and c.relkind in ('r', 'i', 'm')" \
    >> "$LOGS/prewarm.log" 2>&1 < /dev/null || true) &
}

stop_postgres() {
  if "$PG_BIN/pg_ctl" -D "$H/postgres" status >/dev/null 2>&1; then
    "$PG_BIN/pg_ctl" -D "$H/postgres" -m fast -w stop > /dev/null && say "postgres: stopped"
  else
    say "postgres: not running"
  fi
}

redis_cli() { load_secrets; REDISCLI_AUTH="$KIKO_LOCAL_REDIS_PASSWORD" redis-cli -h 127.0.0.1 -p "$REDIS_PORT" "$@"; }

start_redis() {
  if redis_cli ping 2>/dev/null | grep -q PONG; then say "redis: already running"; return; fi
  port_busy "$REDIS_PORT" && die "port $REDIS_PORT is used by another process; set KIKO_LOCAL_REDIS_PORT"
  load_secrets
  umask 077
  cat > "$RUN/redis.conf" <<EOF
bind 127.0.0.1
port $REDIS_PORT
protected-mode yes
requirepass $KIKO_LOCAL_REDIS_PASSWORD
dir $H/redis
appendonly yes
appendfsync everysec
save 60 1
daemonize yes
pidfile $RUN/redis.pid
logfile $LOGS/redis.log
EOF
  umask 022
  redis-server "$RUN/redis.conf"
  wait_port "$REDIS_PORT" 10 || die "redis did not start (see $LOGS/redis.log)"
  say "redis: running on 127.0.0.1:$REDIS_PORT"
}

stop_redis() {
  if redis_cli ping 2>/dev/null | grep -q PONG; then
    redis_cli shutdown >/dev/null 2>&1 || true
    say "redis: stopped (data saved)"
  else
    say "redis: not running"
  fi
}

image_runtime() { echo "$H/ollama-image/current/ollama"; }

start_imagegen() {
  local bin; bin="$(image_runtime)"
  if [ ! -x "$bin" ]; then say "imagegen: not installed (images disabled)"; return; fi
  if alive imagegen; then say "imagegen: already running"; return; fi
  port_busy "$IMAGE_PORT" && die "port $IMAGE_PORT is busy; set KIKO_LOCAL_IMAGE_PORT"
  OLLAMA_HOST="127.0.0.1:$IMAGE_PORT" OLLAMA_MODELS="$HOME/.ollama/models" \
    OLLAMA_KEEP_ALIVE=5m OLLAMA_MAX_LOADED_MODELS=1 \
    start_bg imagegen "$LOGS/imagegen.log" "$bin" serve
  wait_port "$IMAGE_PORT" 20 || die "imagegen did not start (see $LOGS/imagegen.log)"
  say "imagegen: http://127.0.0.1:$IMAGE_PORT ($("$bin" --version 2>/dev/null | tail -1))"
}

start_mailpit() {
  if alive mailpit; then say "mailpit: already running"; return; fi
  port_busy "$SMTP_PORT" && die "port $SMTP_PORT is busy; set KIKO_LOCAL_SMTP_PORT"
  port_busy "$MAIL_UI_PORT" && die "port $MAIL_UI_PORT is busy; set KIKO_LOCAL_MAIL_UI_PORT"
  start_bg mailpit "$LOGS/mailpit.log" mailpit --database "$H/mailpit/mailpit.db" \
    --smtp "127.0.0.1:$SMTP_PORT" --listen "127.0.0.1:$MAIL_UI_PORT" --max 2000
  wait_port "$MAIL_UI_PORT" 10 || die "mailpit did not start (see $LOGS/mailpit.log)"
  say "mailpit: SMTP 127.0.0.1:$SMTP_PORT, inbox http://127.0.0.1:$MAIL_UI_PORT"
}

migrate() {
  write_api_env
  say "migrations: alembic upgrade head"
  with_api_env "$PY" -m alembic upgrade head >> "$LOGS/migrate.log" 2>&1 \
    || die "migration failed (see $LOGS/migrate.log)"
  with_api_env "$PY" -m app.scripts.seed_agents >> "$LOGS/migrate.log" 2>&1 \
    || die "agent seed failed (see $LOGS/migrate.log)"
  say "migrations: at $(with_api_env "$PY" -m alembic current 2>/dev/null | tail -1)"
}

start_api() {
  if alive api; then say "api: already running"; return; fi
  port_busy "$API_PORT" && die "port $API_PORT is used by another process"
  write_api_env
  start_bg api "$LOGS/api.log" bash -c "set -a; . '$RUN/api.env'; set +a; cd '$API_DIR'; \
    exec '$PY' -m uvicorn app.main:app --host 127.0.0.1 --port $API_PORT"
  local i
  for ((i = 0; i < 60; i++)); do
    curl -fsS "http://127.0.0.1:$API_PORT/health" >/dev/null 2>&1 && break
    alive api || die "api exited (see $LOGS/api.log)"
    sleep 0.5
  done
  curl -fsS "http://127.0.0.1:$API_PORT/health" >/dev/null || die "api not healthy (see $LOGS/api.log)"
  say "api: http://localhost:$API_PORT"
}

# One Celery worker per queue: `worker` runs actions and automations (queue "celery",
# 3 processes); `aiworker` runs model work (queue "ai": plans, agent runs) one at a time.
# prefork (not solo): task time limits are enforced. On macOS the pool starts with spawn and
# a forked process must not touch the system proxy settings: FORKED_BY_MULTIPROCESSING,
# OBJC_DISABLE_INITIALIZE_FORK_SAFETY and NO_PROXY=* (every local service is on 127.0.0.1).
start_celery() {
  local name="$1" queue="$2" concurrency="$3" host="$4"
  if alive "$name"; then say "$name: already running"; return; fi
  write_api_env
  start_bg "$name" "$LOGS/$name.log" bash -c "set -a; . '$RUN/api.env'; set +a; cd '$API_DIR'; \
    OBJC_DISABLE_INITIALIZE_FORK_SAFETY=YES NO_PROXY='*' no_proxy='*' FORKED_BY_MULTIPROCESSING=1 exec '$PY' -m celery -A app.execution.celery_app:celery_app worker \
      --loglevel=INFO --pool=prefork --concurrency=$concurrency -Q $queue \
      --hostname=$host@%h"
  local i log_start
  log_start=$(wc -l < "$LOGS/$name.log" 2>/dev/null || echo 0)
  for ((i = 0; i < 60; i++)); do
    if tail -n +"$((log_start + 1))" "$LOGS/$name.log" | grep -q "$host@.* ready"; then
      say "$name: ready (queue $queue)"; return
    fi
    if tail -n +"$((log_start + 1))" "$LOGS/$name.log" | grep -q "Cannot connect to"; then
      die "$name cannot reach its broker (see $LOGS/$name.log)"
    fi
    alive "$name" || die "$name exited (see $LOGS/$name.log)"
    sleep 0.5
  done
  die "$name did not become ready (see $LOGS/$name.log)"
}

start_worker() { start_celery worker celery "${KIKO_LOCAL_WORKER_CONCURRENCY:-3}" kiko-local; }
start_aiworker() { start_celery aiworker ai 1 kiko-local-ai; }

start_outbox() {
  if alive outbox; then say "outbox: already running"; return; fi
  write_api_env
  start_bg outbox "$LOGS/outbox.log" bash -c "set -a; . '$RUN/api.env'; set +a; cd '$API_DIR'; \
    exec '$PY' -m app.scripts.run_outbox_dispatcher"
  say "outbox: started"
}

start_mailer() {
  if alive mailer; then say "mailer: already running"; return; fi
  write_api_env
  start_bg mailer "$LOGS/mailer.log" bash -c "set -a; . '$RUN/api.env'; set +a; cd '$API_DIR'; \
    exec '$PY' -m app.scripts.run_transactional_email_dispatcher"
  say "mailer: started"
}

start_scheduler() {
  if alive scheduler; then say "scheduler: already running"; return; fi
  write_api_env
  start_bg scheduler "$LOGS/scheduler.log" bash -c "set -a; . '$RUN/api.env'; set +a; cd '$API_DIR'; \
    exec '$PY' -m app.scripts.run_automation_scheduler"
  say "scheduler: started"
}

start_web() {
  if alive web; then say "web: already running"; return; fi
  port_busy "$WEB_PORT" && die "port $WEB_PORT is used by another process; set KIKO_LOCAL_WEB_PORT"
  [ -x "$WEB_DIR/node_modules/.bin/next" ] || die "web dependencies missing (run pnpm install)"
  # exFAT disks: macOS `._*` companion files make the Next.js cache unreadable.
  [ ! -d "$WEB_DIR/.next-dev" ] || find "$WEB_DIR/.next-dev" -name '._*' -delete
  start_bg web "$LOGS/web.log" bash -c "cd '$WEB_DIR'; \
    NEXT_DIST_DIR=.next-dev NEXT_PUBLIC_API_URL=http://localhost:$API_PORT exec ./node_modules/.bin/next dev \
      --hostname 127.0.0.1 --port $WEB_PORT"
  wait_port "$WEB_PORT" 60 || die "web did not start (see $LOGS/web.log)"
  say "web: http://localhost:$WEB_PORT"
}

# Optional, never started by `start` alone: a temporary public https address (Cloudflare quick
# tunnel, *.trycloudflare.com) in front of a webhooks-only app (app.hooks_main), so Meta can
# deliver WhatsApp messages to this Mac. Nothing else of Kiko is reachable through it. The
# address changes every time the tunnel starts; the Conectores screen shows the current one.
start_hooks() {
  if alive hooks; then say "hooks: already running"; return; fi
  port_busy "$HOOKS_PORT" && die "port $HOOKS_PORT is busy; set KIKO_LOCAL_HOOKS_PORT"
  write_api_env
  start_bg hooks "$LOGS/hooks.log" bash -c "set -a; . '$RUN/api.env'; set +a; cd '$API_DIR'; \
    exec '$PY' -m uvicorn app.hooks_main:app --host 127.0.0.1 --port $HOOKS_PORT --no-server-header"
  local i
  for ((i = 0; i < 40; i++)); do
    curl -fsS "http://127.0.0.1:$HOOKS_PORT/health" >/dev/null 2>&1 && break
    alive hooks || die "hooks exited (see $LOGS/hooks.log)"
    sleep 0.5
  done
  say "hooks: http://127.0.0.1:$HOOKS_PORT (webhooks only)"
}

start_tunnel() {
  command -v cloudflared >/dev/null || die "cloudflared not found (brew install cloudflared)"
  start_hooks
  if alive tunnel; then say "tunnel: already running $(cat "$RUN/tunnel.url" 2>/dev/null)"; return; fi
  rm -f "$RUN/tunnel.url"
  : > "$LOGS/tunnel.log"
  start_bg tunnel "$LOGS/tunnel.log" cloudflared tunnel --no-autoupdate \
    --url "http://127.0.0.1:$HOOKS_PORT"
  local i url=""
  for ((i = 0; i < 60; i++)); do
    url="$(grep -oE 'https://[a-z0-9-]+\.trycloudflare\.com' "$LOGS/tunnel.log" | head -1 || true)"
    [ -n "$url" ] && break
    alive tunnel || die "tunnel exited (see $LOGS/tunnel.log)"
    sleep 0.5
  done
  [ -n "$url" ] || die "the tunnel did not report its address (see $LOGS/tunnel.log)"
  umask 077; echo "$url" > "$RUN/tunnel.url"; umask 022
  say "tunnel: $url  (webhooks: $url/api/v1/hooks/whatsapp/<connector id>)"
}

stop_tunnel() {
  stop_process tunnel 5
  rm -f "$RUN/tunnel.url"
  stop_process hooks 5
}

stop_process() { # name grace-seconds
  local name="$1" grace="$2" p i
  if ! alive "$name"; then say "$name: not running"; rm -f "$RUN/$name.pid"; return; fi
  p="$(pid_of "$name")"
  kill_tree "$p" TERM
  for ((i = 0; i < grace * 4; i++)); do kill -0 "$p" 2>/dev/null || break; sleep 0.25; done
  if kill -0 "$p" 2>/dev/null; then kill_tree "$p" KILL; fi
  rm -f "$RUN/$name.pid"
  say "$name: stopped"
}

start_one() {
  case "$1" in
    postgres) start_postgres ;; redis) start_redis ;; mailpit) start_mailpit ;;
    imagegen) start_imagegen ;;
    api) start_api ;; worker) start_worker ;; aiworker) start_aiworker ;; outbox) start_outbox ;;
    mailer) start_mailer ;; scheduler) start_scheduler ;; web) start_web ;;
    hooks) start_hooks ;; tunnel) start_tunnel ;;
    *) die "unknown service: $1 (one of: ${ALL_SERVICES[*]} tunnel)" ;;
  esac
}

stop_one() {
  case "$1" in
    postgres) stop_postgres ;; redis) stop_redis ;;
    mailpit) stop_process mailpit 5 ;; api) stop_process api 15 ;;
    imagegen) stop_process imagegen 10 ;;
    worker) stop_process worker 30 ;; aiworker) stop_process aiworker 30 ;;
    outbox) stop_process outbox 15 ;;
    mailer) stop_process mailer 15 ;; scheduler) stop_process scheduler 15 ;;
    web) stop_process web 10 ;;
    hooks) stop_process hooks 5 ;; tunnel) stop_tunnel ;;
    *) die "unknown service: $1 (one of: ${ALL_SERVICES[*]} tunnel)" ;;
  esac
}

cmd_start() {
  ensure_tools; init_home; forget_old_pids; register_engine
  local services=("$@")
  if [ ${#services[@]} -eq 0 ]; then
    start_postgres; start_redis; start_mailpit; start_imagegen; migrate
    start_api; start_worker; start_aiworker; start_outbox; start_mailer; start_scheduler; start_web
    say ""; say "Kiko local API: http://localhost:$API_PORT   (Kiko → Server Connection…)"
    say "Email inbox:    http://127.0.0.1:$MAIL_UI_PORT"
  else
    local s; for s in "${services[@]}"; do start_one "$s"; done
  fi
}

cmd_stop() {
  init_home
  local services=("$@") i
  if [ ${#services[@]} -eq 0 ]; then
    # reverse order: clients first, data stores last
    if alive tunnel || alive hooks; then stop_tunnel; fi
    for ((i = ${#ALL_SERVICES[@]} - 1; i >= 0; i--)); do stop_one "${ALL_SERVICES[$i]}"; done
  else
    local s; for s in "${services[@]}"; do stop_one "$s"; done
  fi
}

cmd_status() {
  init_home
  local s state
  for s in "${ALL_SERVICES[@]}"; do
    case "$s" in
      postgres) "$PG_BIN/pg_ctl" -D "$H/postgres" status >/dev/null 2>&1 && state="running :$PG_PORT" || state="stopped" ;;
      redis) redis_cli ping 2>/dev/null | grep -q PONG && state="running :$REDIS_PORT" || state="stopped" ;;
      *) alive "$s" && state="running (pid $(pid_of "$s"))" || state="stopped" ;;
    esac
    printf '  %-9s %s\n' "$s" "$state"
  done
  if alive tunnel; then
    printf '  %-9s %s\n' "tunnel" "running $(cat "$RUN/tunnel.url" 2>/dev/null) (webhooks only)"
  else
    printf '  %-9s %s\n' "tunnel" "off (start tunnel: public address for WhatsApp webhooks)"
  fi
  printf '  %-9s %s\n' "health" "$(curl -fsS "http://127.0.0.1:$API_PORT/health" 2>/dev/null || echo unreachable)"
  printf '  %-9s %s\n' "ready" "$(curl -sS "http://127.0.0.1:$API_PORT/ready" 2>/dev/null || echo unreachable)"
}

cmd_logs() {
  init_home
  if [ $# -eq 0 ]; then ls -1 "$LOGS"; return; fi
  local f="$LOGS/$1.log"; [ -f "$f" ] || die "no log for $1 (have: $(ls "$LOGS" | tr '\n' ' '))"
  if [ "${2:-}" = "-f" ]; then tail -n 50 -f "$f"; else tail -n 100 "$f"; fi
}

cmd_test() {
  init_home; write_api_env
  with_api_env "$PY" "$REPO/scripts/local/kiko_local_smoke.py" \
    --api "http://127.0.0.1:$API_PORT" --mailpit "http://127.0.0.1:$MAIL_UI_PORT" \
    --state "$H/smoke" --pg-bin "$PG_BIN" "$@"
}

cmd_accounts() {
  init_home; write_api_env
  with_api_env "$PY" "$REPO/scripts/local/kiko_local_accounts.py" \
    --api "http://127.0.0.1:$API_PORT" --mailpit "http://127.0.0.1:$MAIL_UI_PORT" --state "$H" --pg-bin "$PG_BIN"
}

cmd_role_matrix() {
  init_home; write_api_env
  [ -f "$H/test-accounts.txt" ] || die "create the accounts first: $0 accounts"
  with_api_env "$PY" "$REPO/scripts/local/kiko_local_role_matrix.py" \
    --api "http://127.0.0.1:$API_PORT" --accounts "$H/test-accounts.txt" --state "$H/security"
}

cmd_workflows() {
  init_home; write_api_env
  [ -f "$H/test-accounts.txt" ] || die "create the accounts first: $0 accounts"
  alive scheduler || die "the automation scheduler is not running: $0 start scheduler"
  "$PY" "$REPO/scripts/local/kiko_local_workflows.py" \
    --api "http://127.0.0.1:$API_PORT" --accounts "$H/test-accounts.txt"
}

cmd_ai_eval() {
  init_home; write_api_env
  local pids
  pids="$(pid_of api),$(pid_of worker),$(pgrep -x ollama | paste -sd, -)"
  with_api_env "$PY" "$REPO/scripts/local/kiko_local_ai_eval.py" \
    --api "http://127.0.0.1:$API_PORT" --mailpit "http://127.0.0.1:$MAIL_UI_PORT" \
    --state "$H/ai-eval" --pids "$pids" --model "$(grep '^AI_LOCAL_MODEL=' "$RUN/api.env" | cut -d= -f2)"
}

cmd_idor_sweep() {
  init_home; write_api_env
  with_api_env "$PY" "$REPO/scripts/local/kiko_local_idor_sweep.py" \
    --api "http://127.0.0.1:$API_PORT" --mailpit "http://127.0.0.1:$MAIL_UI_PORT" --state "$H/security"
}

cmd_perf() {
  init_home; write_api_env
  with_api_env "$PY" "$REPO/scripts/local/kiko_local_perf.py" \
    --api "http://127.0.0.1:$API_PORT" --mailpit "http://127.0.0.1:$MAIL_UI_PORT" --state "$H/perf"
}

cmd_desktop_e2e() {
  init_home; write_api_env
  local bin="$REPO/apps/desktop/src-tauri/target/debug/kiko-desktop"
  [ -x "$bin" ] || die "debug build missing: cd apps/desktop && pnpm tauri build --debug --no-bundle"
  # Single-instance app: a running Kiko would receive the launch instead of the test binary.
  pgrep -f "/kiko-desktop" >/dev/null && die "quit the Kiko app first (the journey launches its own copy)"
  # 127.0.0.1 (not localhost) keeps the test's Keychain item apart from your own session.
  local ai=unavailable
  grep -q '^AI_PROVIDER=ollama' "$RUN/api.env" && ai=local
  (set -a; . "$RUN/api.env"; set +a; PYTHONPATH="$API_DIR" KIKO_API_URL="http://127.0.0.1:$API_PORT" KIKO_E2E_AI="$ai" \
    API_PYTHON="$PY" "$REPO/apps/desktop/e2e/run-journey.sh")
}

cmd_startup() {
  local runs="${1:-5}" app="${KIKO_APP:-/Applications/Kiko.app}" log="$HOME/Library/Logs/pt.pixart.kiko/startup.jsonl"
  [ -d "$app" ] || die "Kiko app bundle not found: $app"
  # Never touch a Kiko the owner is using: the benchmark quits the app between runs.
  # Any Kiko (same bundle id) would receive the launches instead of $app.
  pgrep -f "/Contents/MacOS/kiko-desktop" >/dev/null && die "quit every Kiko app first (the benchmark opens and quits it)"
  local before=0 i
  [ -f "$log" ] && before=$(wc -l <"$log" | tr -d ' ')
  for i in $(seq 1 "$runs"); do
    open -a "$app"
    # Wait for this launch's line (the UI reports when the first usable screen is shown).
    local waited=0
    until [ -f "$log" ] && [ "$(wc -l <"$log" | tr -d ' ')" -gt "$((before + i - 1))" ]; do
      sleep 1; waited=$((waited + 1))
      [ "$waited" -lt 60 ] || die "run $i: no startup report after 60 s"
    done
    osascript -e 'quit app "Kiko"' >/dev/null 2>&1 || true
    waited=0
    while pgrep -f "$app/Contents/MacOS/kiko-desktop" >/dev/null; do
      sleep 1; waited=$((waited + 1)); [ "$waited" -lt 30 ] || die "Kiko did not quit"
    done
    sleep 2
  done
  tail -n "$runs" "$log" | "$PY" -c '
import json, statistics, sys
rows = [json.loads(line) for line in sys.stdin if line.strip()]
def stats(key):
    values = sorted(r[key] for r in rows if r.get(key) is not None)
    if not values:
        return "n/a"
    p95 = values[min(len(values) - 1, round(0.95 * (len(values) - 1)))]
    return f"median {statistics.median(values):.0f} ms, p95 {p95} ms"
print(f"Kiko {rows[-1]["version"]}: {len(rows)} cold starts, first screen {rows[-1]["screen"]}")
print("  window created :", stats("window_ms"))
print("  page loaded    :", stats("page_loaded_ms"))
print("  first screen   :", stats("ui_ready_ms"))
'
}

cmd_open_link() {
  local url="${1:?usage: open-link <emailed link>}" path
  path="${url#http://localhost:$WEB_PORT/}"
  [ "$path" != "$url" ] || path="${url#http://127.0.0.1:$WEB_PORT/}"
  [ "$path" != "$url" ] || die "expected a link starting with http://localhost:$WEB_PORT/"
  case "$path" in
    verify-email\?token=*|reset-password\?token=*|invite\?token=*) open "kiko://$path" ;;
    *) die "only verify-email, reset-password and invite links can be opened in the app" ;;
  esac
}

cmd_env() {
  cat <<EOF
KIKO_LOCAL_HOME=$H
API            http://localhost:$API_PORT
Web            http://localhost:$WEB_PORT
Mailpit UI     http://127.0.0.1:$MAIL_UI_PORT  (SMTP 127.0.0.1:$SMTP_PORT)
PostgreSQL     127.0.0.1:$PG_PORT db=kiko_local user=kiko_local (password in $SECRETS)
Redis          127.0.0.1:$REDIS_PORT (password in $SECRETS)
Python         $PY
EOF
}

case "${1:-}" in
  start) shift; cmd_start "$@" ;;
  stop) shift; cmd_stop "$@" ;;
  restart) shift; cmd_stop "$@"; cmd_start "$@" ;;
  status) cmd_status ;;
  logs) shift; cmd_logs "$@" ;;
  migrate) ensure_tools; init_home; migrate ;;
  test) shift; cmd_test "$@" ;;
  test-persisted) shift; cmd_test --persisted "$@" ;;
  desktop-e2e) cmd_desktop_e2e ;;
  accounts) cmd_accounts ;;
  role-matrix) cmd_role_matrix ;;
  workflows) cmd_workflows ;;
  ai-eval) cmd_ai_eval ;;
  idor-sweep) cmd_idor_sweep ;;
  perf) cmd_perf ;;
  restore-drill) init_home; REPO="$REPO" H="$H" PY="$PY" PG_BIN="$PG_BIN" PG_PORT="$PG_PORT" "$REPO/scripts/local/kiko_restore_drill.sh" ;;
  startup) shift; cmd_startup "$@" ;;
  open-link) shift; cmd_open_link "$@" ;;
  psql) init_home; pg_env; exec "$PG_BIN/psql" -h 127.0.0.1 -p "$PG_PORT" -U kiko_local kiko_local ;;
  env) cmd_env ;;
  *) sed -n '2,35p' "$0" | sed 's/^# \{0,1\}//'; exit 2 ;;
esac
