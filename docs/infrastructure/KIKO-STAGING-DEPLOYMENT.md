# Kiko — Isolated staging deployment

Status: configuration prepared and validated locally (0.5.0). **No remote staging was
deployed.** Staging uses synthetic data only and never shares credentials or databases with
production or with other Pixart products.

## 1. Files (`deploy/staging/`)

| File                                           | Purpose                                                                                                                                    |
| ---------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------ |
| `compose.staging.yml`                          | Full stack: Caddy proxy, web, API, migration job, workers (`celery`, `ai`), dispatchers, PostgreSQL 16, Redis 7, Mailpit, on-demand backup |
| `Caddyfile`                                    | TLS (ACME), HSTS, `/api/*` `/health` `/ready` → API, everything else → web, `/metrics` not public                                          |
| `staging.env.example`                          | Environment template (`APP_ENV=production` rules, local AI, integrations off)                                                              |
| `deploy.sh`                                    | Validate env → backup → pull pinned images → migrate once → start → wait `/ready` → smoke → record digests                                 |
| `rollback.sh`                                  | Return to the previous image digests (application only; no automatic schema downgrade)                                                     |
| `smoke.sh`                                     | Read-only checks: health, readiness, HSTS, web, `/metrics` not public, auth required                                                       |
| `apps/api/app/scripts/validate_environment.py` | Runs the app's own fail-fast checks on an env file without starting anything                                                               |

## 2. Isolation

- Networks: `edge` (proxy ↔ web/API), `app` (**internal**: services, PostgreSQL, Redis,
  Mailpit; no internet egress), `ai` (external network to the Pixart AI gateway only). Only
  the proxy publishes ports (80/443).
- Every container: pinned image digest, `read_only` root, `no-new-privileges`, CPU/memory
  limits, health checks; database and Redis passwords from secret files, never in compose.
- Mail is captured by Mailpit inside staging; business integrations and Pixart connectors are
  off (`*_ENABLED=false`).
- Staging data is synthetic (the synthetic demo workspace or the acceptance-accounts script).

## 3. Local validation done (evidence)

| Check                                                                   | Result                                                                                                                                    |
| ----------------------------------------------------------------------- | ----------------------------------------------------------------------------------------------------------------------------------------- |
| `docker-compose -f compose.staging.yml config --quiet` with test values | valid; refuses to render when an image digest, env file, domain or secret dir is missing                                                  |
| `validate_environment` on the template                                  | refused (placeholders), as intended                                                                                                       |
| `validate_environment` on the template filled with generated values     | **PASS** with `APP_ENV=production` checks (HTTPS origins, secure cookies, fail-closed rate limit, trusted hosts, metrics token, local AI) |
| `validate_environment` with a public AI URL                             | refused: "AI_LOCAL_BASE_URL must point to loopback or a private network host"                                                             |
| `deploy.sh` without `--confirm-host`                                    | dry run only; refuses non-digest images and non-staging domains                                                                           |
| Shell syntax of the three scripts                                       | `bash -n` clean                                                                                                                           |
| Images                                                                  | built by CI's "Production container build" job on every PR (API Python 3.15, web Node 26)                                                 |

Not validated locally: running the stack in containers. The Docker daemon on this Mac is a
shared Colima VM used by other projects, which this work must not modify; the application
services themselves run daily in the native local environment and the CI integration job.

## 4. Deployment procedure

1. Provision the host(s) per the chosen scenario
   (`KIKO-PRODUCTION-ARCHITECTURE.md`); create the `pixart-ai` Docker network to the AI host.
2. Build and push images from the release commit to the chosen registry; record digests.
3. Create the protected env file and secret files outside the repo (`chmod 600`):
   `postgres_password`, `redis.conf` (`requirepass …`, `appendonly yes`).
4. `python -m app.scripts.validate_environment --env-file …` (or let `deploy.sh` run it).
5. `./deploy.sh` (dry run), then `./deploy.sh --confirm-host <host>`.
6. Seed synthetic data; run the desktop journey against the staging URL with a test account.
7. Rehearse backup + restore into a scratch database (`KIKO-BACKUP-DISASTER-RECOVERY.md`).
8. Run `load_smoke --allow-remote` against staging only, with the owner's authorisation.

## 5. Owner decisions required before provisioning remote staging

1. **Host**: existing Hetzner server (scenario A, app only) or new app host + GEX44 AI host
   (scenario B).
2. **AI for staging**: GPU host, or temporarily a Mac on the private network (not suitable for
   load tests).
3. **Domain** for staging (e.g. `kiko-staging.<domain>`) and who manages its DNS record.
4. **Container registry** (GHCR private, Hetzner, or self-hosted) and who can push.
5. **Secret custody**: where the env file, database password and Fernet key live (and who
   holds the offline copy).
6. **Backup target**: Storage Box or S3-compatible bucket, retention, and the deletion role.
7. **Access**: who gets SSH (keys), VPN or bastion choice.
8. **Monitoring owner** and where alerts go (email/Matrix/phone; self-hosted only).
9. **Budget approval** for any new server (estimates in the architecture document).
