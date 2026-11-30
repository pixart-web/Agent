# Kiko 0.5.0 — release candidate notes

**Status:** internal release candidate for owner review and controlled staging. Ad-hoc signed,
hardened runtime; **not Developer ID signed, not notarised**.
**Built:** see the artifact section (exact revision recorded in the provenance file).

## What is new since 0.4.1

**Security**

- Workspaces can **require two-factor authentication** with a 0–30 day grace period. Owners
  and administrators see each member's compliance, can reset a member's factor (sessions end)
  and review security events. Enforcement is in the API, per request; blocked members are taken
  to Definições to enrol. Nobody can disable two-factor while a workspace requires it.
- Platform administrators can recover an account's two-factor after an identity check.
- GitHub and Codex no longer default to an allowed repository.

**Local AI**

- Plans are written in the language of the request (Portuguese requests in European
  Portuguese, English in English); agents are no longer offered diagnostic tools or tools of
  disabled integrations. Supervisor prompt `supervisor-plan-v4`.
- Versioned evaluation with fixed thresholds: all nine thresholds met on the final run.

**Pixart ecosystem**

- Workspace connections to Pixart products with scoped, encrypted service credentials, a
  read-only Nodera connector (tested against a mock of Nodera's published API, not a real
  Nodera), signed product events, and their real status in Integrações. Off by default.

**Operations**

- `/metrics` adds database, Redis, local AI, queues, outbox, executions, AI latency, backup
  age, disk and security events; logs mask credentials and email addresses.
- Staging configuration (`deploy/staging`), monitoring rules and dashboard
  (`deploy/monitoring`), restore rehearsal command, release script with provenance.

**Fixes**

- The production web image built from Node 22 while everything else used Node 26; Node 26
  images no longer ship corepack (pnpm is now installed with npm).
- The member-compliance table was not reachable by keyboard when it scrolls.

## Migration

- Database: Alembic `20261129_0039` (workspace two-factor policy) and `20261129_0040` (Pixart
  connections and events). Both are additive. Run `alembic upgrade head` once, before starting
  the new services (staging: `deploy.sh` does it).
- Configuration (all optional, default off): `PIXART_CONNECTORS_ENABLED`,
  `PIXART_APPS_HEALTH_CHECKS_ENABLED`, `PIXART_APPS_ALLOW_PRIVATE_HOSTS`, `BACKUP_STATUS_FILE`.
  `GITHUB_ALLOWED_REPOSITORIES` / `CODEX_ALLOWED_REPOSITORIES` must now be set explicitly if
  those integrations are enabled.
- Existing two-factor enrolments, sessions and data are unchanged; no workspace requires
  two-factor until an administrator turns it on.

## Rollback

- macOS app: reinstall the 0.4.1 DMG (`~/Documents/Kiko_0.4.1_aarch64.dmg`).
- Server: redeploy the previous image digests (`deploy/staging/rollback.sh`). The two
  migrations can be downgraded (`alembic downgrade 20261127_0038`) only if losing workspace
  two-factor policies and Pixart connections is acceptable; otherwise roll forward.
