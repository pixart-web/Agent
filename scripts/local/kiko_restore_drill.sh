#!/usr/bin/env bash
# Backup + restore rehearsal on the LOCAL test environment. Non-destructive for the source:
# it dumps kiko_local, restores into a separate database (kiko_restore_test), starts a second
# API on port 8100 against the copy (Redis DB 9, not the live broker DB) and checks schema,
# readiness, sign-in and row counts. Prints the measured timings.
# Usage (via kiko-local.sh): scripts/local/kiko-local.sh restore-drill
set -euo pipefail
: "${REPO:?}" "${H:?}" "${PY:?}" "${PG_BIN:?}" "${PG_PORT:?}"
RUN="$H/run"
OUT="$H/restore-drill/$(date -u +%Y%m%dT%H%M%SZ)"
mkdir -p "$OUT"
log() { printf '%s %s\n' "$(date -u +%T)" "$*" | tee -a "$OUT/drill.log"; }
now() { "$PY" -c 'import time; print(time.time())'; }

set -a; . "$RUN/api.env"; set +a
SRC_URL="$DATABASE_URL"
DST_DB=kiko_restore_test
DST_URL="${SRC_URL%/*}/$DST_DB"
export PATH="$PG_BIN:$PATH"
PGPASSWORD="$("$PY" -c "from sqlalchemy.engine import make_url; import sys; print(make_url(sys.argv[1]).password or '')" "$SRC_URL")"
PGUSER="$("$PY" -c "from sqlalchemy.engine import make_url; import sys; print(make_url(sys.argv[1]).username)" "$SRC_URL")"
export PGPASSWORD PGUSER PGHOST=127.0.0.1 PGPORT="$PG_PORT"

count_rows() { # db -> "table count" lines for the key tables
  for t in users workspaces workspace_members commands plans tasks task_executions approval_requests \
           knowledge_items crm_contacts audit_logs notifications automations pixart_applications; do
    printf '%s %s\n' "$t" "$(psql -d "$1" -Atc "select count(*) from $t" 2>/dev/null || echo n/a)"
  done
}

t0=$(now)
log "1 backup kiko_local -> $OUT/kiko.dump"
(cd "$REPO/apps/api" && DATABASE_URL="$SRC_URL" "$PY" -m app.scripts.backup_database "$OUT/kiko.dump")
t1=$(now)
ls -l "$OUT" | tee -a "$OUT/drill.log"
count_rows kiko_local > "$OUT/source-counts.txt"

log "2 checksum is enforced (a tampered copy must be refused)"
cp "$OUT/kiko.dump" "$OUT/tampered.dump"; printf 'x' >> "$OUT/tampered.dump"
cp "$OUT/kiko.dump.sha256" "$OUT/tampered.dump.sha256"
if (cd "$REPO/apps/api" && DATABASE_URL="$DST_URL" "$PY" -m app.scripts.restore_database "$OUT/tampered.dump" --confirm-database "$DST_DB") >/dev/null 2>&1; then
  log "FAIL tampered backup was restored"; exit 1
fi
log "   tampered backup refused"
rm -f "$OUT/tampered.dump" "$OUT/tampered.dump.sha256"

log "3 create empty isolated database $DST_DB"
if psql -d postgres -Atc "select 1 from pg_database where datname='$DST_DB'" | grep -q 1; then
  log "   $DST_DB already exists from an earlier drill; restoring over it (--clean)"
else
  createdb "$DST_DB"
fi
t2=$(now)
log "4 restore"
(cd "$REPO/apps/api" && DATABASE_URL="$DST_URL" "$PY" -m app.scripts.restore_database "$OUT/kiko.dump" --confirm-database "$DST_DB")
t3=$(now)
count_rows "$DST_DB" > "$OUT/restored-counts.txt"
if diff -u "$OUT/source-counts.txt" "$OUT/restored-counts.txt" > "$OUT/counts.diff"; then
  log "   row counts identical ($(wc -l < "$OUT/source-counts.txt" | tr -d ' ') tables)"
else
  log "   row counts differ (writes during the drill?):"; cat "$OUT/counts.diff" | tee -a "$OUT/drill.log"
fi

log "5 schema on the copy"
(cd "$REPO/apps/api" && DATABASE_URL="$DST_URL" "$PY" -m alembic current 2>/dev/null | tail -1 | tee -a "$OUT/drill.log")
(cd "$REPO/apps/api" && DATABASE_URL="$DST_URL" "$PY" -m alembic check 2>&1 | tail -1 | tee -a "$OUT/drill.log")

# The venv's python is a launcher that re-executes Homebrew's Python.app, so the PID written by
# `$!` is not the server: stop the copy by the PID file *and* by whoever listens on :8100.
stop_copy() {
  [ -f "$OUT/api-copy.pid" ] && kill "$(cat "$OUT/api-copy.pid")" 2>/dev/null || true
  for pid in $(lsof -nP -ti tcp:8100 -sTCP:LISTEN 2>/dev/null); do kill "$pid" 2>/dev/null || true; done
}
trap stop_copy EXIT

log "6 second API on :8100 against the copy"
REDIS_COPY="${REDIS_URL%/*}/9"
(cd "$REPO/apps/api" && DATABASE_URL="$DST_URL" REDIS_URL="$REDIS_COPY" \
  "$PY" -m uvicorn app.main:app --host 127.0.0.1 --port 8100 > "$OUT/api-copy.log" 2>&1 & echo $! > "$OUT/api-copy.pid")
for _ in $(seq 1 60); do curl -sf http://127.0.0.1:8100/ready > /dev/null && break; sleep 0.5; done
t4=$(now)
curl -s http://127.0.0.1:8100/ready | tee -a "$OUT/drill.log"; echo
EMAIL=$(awk '$1=="owner"{print $2}' "$H/test-accounts.txt")
PASSWORD=$(awk '$1=="owner"{print $3}' "$H/test-accounts.txt")
LOGIN=$(curl -s -H 'Content-Type: application/json' -H "Origin: http://localhost:3000" \
  -d "{\"email\":\"$EMAIL\",\"password\":\"$PASSWORD\"}" http://127.0.0.1:8100/api/v1/auth/login)
TOKEN=$("$PY" -c 'import json,sys; print(json.loads(sys.argv[1]).get("access_token",""))' "$LOGIN")
[ -n "$TOKEN" ] || { log "FAIL sign-in on the restored copy"; exit 1; }
ME=$(curl -s -H "Authorization: Bearer $TOKEN" http://127.0.0.1:8100/api/v1/auth/me)
WS=$(curl -s -H "Authorization: Bearer $TOKEN" http://127.0.0.1:8100/api/v1/workspaces/settings)
"$PY" - "$ME" "$WS" <<'PYEOF' | tee -a "$OUT/drill.log"
import json, sys
me, ws = json.loads(sys.argv[1]), json.loads(sys.argv[2])
print(f"   signed in on the copy as the owner test account; workspace '{ws.get('name')}' with {len(ws.get('members', []))} members")
PYEOF
t5=$(now)
stop_copy

"$PY" - "$t0" "$t1" "$t2" "$t3" "$t4" "$t5" "$OUT/kiko.dump" <<'PYEOF' | tee -a "$OUT/drill.log"
import os, sys
t0, t1, t2, t3, t4, t5 = map(float, sys.argv[1:7])
print(f"TIMINGS backup {t1-t0:.1f} s | restore {t3-t2:.1f} s | API ready on copy {t4-t3:.1f} s | "
      f"restore-to-verified-sign-in {t5-t2:.1f} s | dump {os.path.getsize(sys.argv[7])/2**20:.1f} MB")
PYEOF
log "Evidence: $OUT (the copy database $DST_DB is kept for inspection; drop it with: $PG_BIN/dropdb -h 127.0.0.1 -p $PG_PORT $DST_DB)"
