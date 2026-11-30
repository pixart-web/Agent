# Kiko — Operations runbook

Status: 0.5.0. Everything here is self-hosted; no external telemetry service is required.
Complements `docs/production-readiness.md` (SLOs, deployment runbook) and
`KIKO-BACKUP-DISASTER-RECOVERY.md`.

## 1. Signals

| Signal          | Source                                                                                                                                                                                                                                                                                |
| --------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Request ids     | Every response has `X-Request-ID` (validated or generated); it is in the JSON access log and in error bodies                                                                                                                                                                          |
| Structured logs | JSON access log: method, bounded route template, status, duration, request id. No bodies, no query strings with secrets                                                                                                                                                               |
| Log redaction   | `app/observability/redaction.py` on the API, Celery workers and dispatchers: masks bearer tokens, JWTs, Fernet tokens, `password=`/`token=`/`secret=` values, database/Redis URL passwords and email local parts                                                                      |
| API metrics     | `kiko_http_requests_total{method,route,status}`, `kiko_http_request_duration_seconds_sum`                                                                                                                                                                                             |
| Dependencies    | `kiko_database_up`, `kiko_redis_up`                                                                                                                                                                                                                                                   |
| Local AI        | `kiko_ai_runtime_up`, `kiko_ai_model_memory_bytes{model}` (as reported by Ollama; with memory-mapped weights it can exclude the weights; use host RSS for the real figure), `kiko_ai_inference_latency_seconds_1h{quantile}`, `kiko_ai_runs_running{kind}`, `kiko_ai_runs_failed_24h` |
| Queues / work   | `kiko_queue_length{queue="celery"\|"ai"}`, `kiko_outbox_events{status}`, `kiko_task_executions_24h{status}`                                                                                                                                                                           |
| Backups         | `kiko_backup_last_success_timestamp_seconds`, `kiko_backup_last_size_bytes` (set `BACKUP_STATUS_FILE` for the backup job and the API)                                                                                                                                                 |
| Disk            | `kiko_disk_free_ratio` (root filesystem of the API container); hosts via node_exporter                                                                                                                                                                                                |
| Security events | `kiko_security_events_24h{type}`: two-factor policy changes, member/platform resets, recovery codes used, Pixart connections created/rotated/deleted, platform status changes                                                                                                         |

Operational gauges are collected when Prometheus scrapes `/metrics` (bearer token, private
network), cached 15 s, each probe with a short timeout; a slow dependency shows as `0`, it does
not hang the scrape. Verified on the local environment against real PostgreSQL, Redis and
Ollama (all `1`).

## 2. Dashboards and alerts

- `deploy/monitoring/prometheus.yml`: scrape config (one target per API replica, bearer token
  from a secret file; node_exporter on each host).
- `deploy/monitoring/kiko-alerts.yml`: 17 alert rules (API down, database/Redis down, 5xx,
  AI down/slow/backlog/failures, outbox failed/stuck, execution failures, Celery backlog, stale
  or missing backup, low disk, two-factor recovery spike, policy change notice).
- `deploy/monitoring/kiko-grafana-dashboard.json`: "Kiko operations" dashboard (requests,
  5xx ratio, dependencies, AI up/latency, queues, outbox, executions, security events, backup
  age, disk, AI runs running).

## 3. Routine

| When            | Task                                                                                          |
| --------------- | --------------------------------------------------------------------------------------------- |
| Daily           | Check the dashboard; backup age < 26 h; no failed outbox events                               |
| Weekly          | Review security events; review failed executions and AI failures; apply OS updates            |
| Before release  | CI green; backup taken (`deploy.sh` does it); release notes and rollback digests ready        |
| Quarterly       | Restore rehearsal (`restore-drill` procedure on staging); rotate metrics token; review access |
| On staff change | Remove SSH keys and workspace/platform admin rights; rotate shared secrets they knew          |

## 4. Incident response

1. **Declare**: severity (SEV1 data exposure or full outage; SEV2 major feature down; SEV3
   degraded), an incident commander and a scribe. Note the time.
2. **Preserve**: request ids, correlation ids, logs, metrics snapshots; never delete audit
   rows.
3. **Contain** by the smallest reversible change:
   - integration misbehaving → set its `*_ENABLED=false` and restart workers;
   - automation loop → pause automations;
   - suspected cross-workspace access → take knowledge retrieval offline, snapshot the
     database, review `audit_logs`;
   - credential leak → rotate (auth key forces sign-in; DB/Redis passwords; Fernet key with
     re-encryption; metrics token; Pixart connection tokens via rotate);
   - AI runtime misbehaving → stop the `ai-worker` (planning pauses, the rest keeps working).
4. **Recover**: roll back images (`rollback.sh`), or restore into a new database
   (`KIKO-BACKUP-DISASTER-RECOVERY.md`); verify with `smoke.sh` and a synthetic sign-in.
5. **Communicate** verified facts and timestamps to affected workspace owners.
6. **Review** within five working days: blameless write-up, follow-ups with owners.

### Common situations

| Symptom                                          | First checks                                                                                             |
| ------------------------------------------------ | -------------------------------------------------------------------------------------------------------- |
| "IA local indisponível" in the app               | `kiko_ai_runtime_up`; runtime host up; model installed (`/api/tags`); gateway quota                      |
| Plans take minutes                               | `kiko_ai_inference_latency_seconds_1h`, AI queue length, GPU memory on the AI host                       |
| Actions approved but nothing happens             | outbox pending/failed; outbox dispatcher and worker containers; Redis up                                 |
| Users blocked "exige verificação em dois passos" | expected after the grace period; owner can see compliance in Definições; reset only after identity check |
| Sign-in loops on the macOS app                   | API reachable; server clock; refresh tokens revoked by a password change or MFA reset                    |

## 5. Data protection in operations

Never paste prompts, documents, customer data or credentials into tickets or chat. Use
request ids to find log lines. Metrics carry no user identifiers.
