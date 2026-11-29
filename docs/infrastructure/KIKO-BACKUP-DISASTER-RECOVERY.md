# Kiko — Backup and disaster recovery

Status: tooling validated by a real restore rehearsal on the local test environment
(2026-11-29). Not yet rehearsed on staging. Extends `docs/production-readiness.md`
("Backup and recovery").

## 1. What holds state

| Store              | Content                                                                                                                                                                                                              | Recovery                                                                                                                                                                                                                                                                                   |
| ------------------ | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| PostgreSQL         | **Everything durable**: accounts, workspaces, commands, plans, tasks, executions, approvals, CRM, marketing, automations, **knowledge (documents as text + full-text index)**, audit log, outbox, Pixart connections | Custom-format dump + SHA-256 (`backup_database`), restore into an empty database (`restore_database`)                                                                                                                                                                                      |
| Redis              | Celery broker messages, rate-limit counters, short-lived state                                                                                                                                                       | **Not a system of record.** Work is created in PostgreSQL first (transactional outbox); lost broker messages are re-dispatched by the outbox dispatcher and stale runs are failed by `run_maintenance` / `recover_stale_executions`. Persistence (`appendonly yes`) only shortens recovery |
| Configuration      | Env file, secret files, Caddyfile, compose file, image digests                                                                                                                                                       | Env + secrets in the secret store (offline copy held by the owner); compose/Caddyfile in git; digests in `deploy.sh` state (`current.env`, `previous.env`)                                                                                                                                 |
| Local AI models    | Model files on the AI host                                                                                                                                                                                           | Re-download from the Ollama registry or copy from another Pixart host; record digests (`docs/ai/KIKO-LOCAL-MODEL-INVENTORY.md`)                                                                                                                                                            |
| macOS app sessions | Refresh token in each user's Keychain                                                                                                                                                                                | Users sign in again if the server's refresh tokens are older than the restored database                                                                                                                                                                                                    |

## 2. Rehearsal evidence (local, `scripts/local/kiko-local.sh restore-drill`)

| Step                                                                       | Result                                                                                      |
| -------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------- |
| Backup of `kiko_local` (custom format) + SHA-256 sidecar                   | 0.4 s, 0.9 MB (development data: 174 users, 635 tasks, 782 audit rows)                      |
| Restore of a **tampered** copy                                             | refused (checksum mismatch)                                                                 |
| Restore into the isolated database `kiko_restore_test`                     | 0.5 s                                                                                       |
| Integrity: row counts of 14 key tables (incl. knowledge items, audit, CRM) | **identical** to the source                                                                 |
| Schema on the copy                                                         | `alembic current` = `20261129_0040 (head)`; `alembic check` clean (migration compatibility) |
| Second API on the copy (port 8100, separate Redis DB)                      | `/ready` healthy after 2.4 s                                                                |
| Authentication after restore                                               | owner test account signed in; workspace "Pixart Acceptance" with 5 members read back        |
| **Restore start → verified sign-in**                                       | **3.2 s**                                                                                   |

The source database was never written to. Evidence folders are under
`~/.kiko-local/restore-drill/<timestamp>/`. Timings scale with data size: re-measure on staging
with a realistic synthetic volume.

## 3. Objectives

| Item                 | Target                                                                                                              |
| -------------------- | ------------------------------------------------------------------------------------------------------------------- |
| RPO                  | 24 h with daily dumps (pilot); **≤ 15 min** once WAL archiving / point-in-time recovery is enabled (scenario C)     |
| RTO                  | 4 h (incident declared → service verified), unchanged from `production-readiness.md`; the restore itself is minutes |
| Frequency            | Daily full dump at a quiet hour; before every release (`deploy.sh` does it); monthly kept long-term                 |
| Retention            | 30 daily, 12 monthly; deletion only by a separate role                                                              |
| Storage              | Off-site, encrypted (e.g. Storage Box via SFTP with `age` encryption, or S3-compatible with SSE and versioning)     |
| Restore rehearsal    | Quarterly, and after any schema-heavy release; record timings and the row-count comparison                          |
| Responsible operator | **To be named by the owner** (primary + backup person)                                                              |

## 4. Restore procedure

1. Declare the incident; stop workers and dispatchers (no writes during restore).
2. Pick the backup; copy it and its `.sha256` to the operations host.
3. Create an **empty** database (never restore over production without incident-commander
   approval and a fresh backup of the current state).
4. `DATABASE_URL=<target> python -m app.scripts.restore_database <file> --confirm-database <name>`
   (refuses a wrong name or a bad checksum).
5. `alembic current` must equal the release's head; `alembic check` clean.
6. Start the API against the target; `/ready`; sign in with the synthetic operator; compare row
   counts with the backup's report.
7. Switch the application to the restored database (env change + restart), then start workers
   and dispatchers; watch the outbox and stale-run recovery clear any in-flight work.
8. Record timings, RPO actually lost, and follow-ups.

## 5. Failure scenarios

| Scenario                            | Impact                                       | Response                                                                                                        |
| ----------------------------------- | -------------------------------------------- | --------------------------------------------------------------------------------------------------------------- |
| API/web container crash             | Requests fail briefly                        | `restart: unless-stopped` + health checks; investigate logs by request id                                       |
| Worker crash mid-task               | Task stays running                           | `run_maintenance` fails abandoned AI runs after the timeout; stale executions recovered                         |
| Redis loss                          | Queued messages and rate-limit counters lost | Restart Redis; outbox re-dispatches; users may need to retry a click                                            |
| Local AI runtime down               | AI features return "IA local indisponível"   | Non-AI features keep working; restart runtime; no external fallback (by policy)                                 |
| Database corruption / bad migration | Service down or wrong data                   | Restore the pre-release backup into a new database (section 4); roll back images                                |
| Host loss                           | Everything on that host down                 | Provision a new host from compose + secrets; restore latest off-site backup                                     |
| Secret leak                         | Possible unauthorised access                 | Rotate auth key (forces sign-in), DB/Redis passwords, Fernet key (re-encrypt), metrics token, connection tokens |

## 6. Not yet done

- Off-site encrypted storage configuration (needs the owner's choice of target).
- WAL archiving / PITR (scenario C).
- Rehearsal on staging with realistic volume and a named operator.
