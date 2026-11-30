# Kiko 0.5.0 — Final QA report

Branch `feature/kiko-0.5.0-production-readiness` (PR pixart-web/Agent#74), baseline
`a9374e5` (0.4.1). Test machine: Apple M4, 32 GB, macOS 27; local stack (PostgreSQL 16, Redis 7,
Celery, Ollama 0.40.16 with `gemma4:12b-it-qat`). Results below were observed, not inferred.

## 1. Results

| Area                         | Evidence                                                                                                                                                                                                                                                           | Result              |
| ---------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ | ------------------- |
| Backend                      | 352 tests (SQLite) incl. new: workspace MFA (8), Pixart connections (5), registry (4), execution graph, observability, redaction                                                                                                                                   | pass                |
| PostgreSQL + Redis + Alembic | CI integration job; `alembic check` clean at `20261129_0040`; local DB upgraded 0037→0040                                                                                                                                                                          | pass                |
| Frontend                     | Vitest 112 tests, `tsc`, ESLint 9 (0 errors), Prettier, Next.js 16 production build (CI)                                                                                                                                                                           | pass                |
| Rust / native shell          | `cargo test` 24 + concurrency test (session renewal race), clippy `-D warnings`                                                                                                                                                                                    | pass                |
| Accessibility                | CI quality sweep: every dashboard screen, desktop + mobile, axe WCAG 2 A/AA serious/critical = 0 (after fixing D-05)                                                                                                                                               | pass                |
| Containers                   | CI production image build (API Python 3.15, web Node 26) (after fixing D-01/D-04)                                                                                                                                                                                  | pass                |
| Workspace isolation          | IDOR sweep 98 operations with ids across two tenants: 0 violations; role matrix: viewer 82 writes refused, member/manager 11 admin ops refused; connection/event isolation tests                                                                                   | pass                |
| Mandatory MFA                | Backend tests (admins, members, grace, enforcement on reads/writes, allowed paths, existing sessions, multiple workspaces, invitations, disable refused, recovery, cross-tenant, platform recovery); browser check with acceptance accounts; desktop journey steps | pass                |
| Session renewal concurrency  | `tests/refresh_race.rs` (fails on 0.4.0 code, passes now); three consecutive app restarts restoring the session in the desktop journey                                                                                                                             | pass                |
| Real desktop journey         | 12 phases, 51 steps, real local AI, two-factor policy, restarts, password reset (see section 3)                                                                                                                                                                    | pass                |
| Local AI                     | Versioned evaluation run 4: all 9 thresholds met; runtime benchmark; offline/no-egress; stop/missing model/restart (`docs/ai/KIKO-LOCAL-AI-PRODUCTION-BENCHMARKS.md`)                                                                                              | pass                |
| Integration contracts        | Nodera connector vs mock of the published OpenAPI; signed events (signature, replay, size, duplicates); breaker/retries                                                                                                                                            | pass (mock only)    |
| Backup and restore           | `restore-drill`: tampered backup refused, restore into isolated DB, identical row counts (14 tables), schema head, sign-in on the copy; 3.2 s restore → verified sign-in                                                                                           | pass                |
| Staging configuration        | `docker compose config` valid; env validator PASS/FAIL cases; deploy guards (dry run, digests, staging domain)                                                                                                                                                     | pass (not deployed) |
| Observability                | Live `/metrics` with real dependencies (all up); redaction tests                                                                                                                                                                                                   | pass                |
| Performance                  | Local AI runtime figures; app cold start on the RC (section 4)                                                                                                                                                                                                     | recorded            |

## 2. Defects found and fixed in 0.5.0

| Id   | Severity | Defect                                                                                                        | Root cause                                                       | Fix / regression coverage                                           |
| ---- | -------- | ------------------------------------------------------------------------------------------------------------- | ---------------------------------------------------------------- | ------------------------------------------------------------------- |
| D-01 | High     | Production web image built with Node 22 while the rest used Node 26                                           | The Node 26 change (#62) only updated the development Dockerfile | `Dockerfile.production` on Node 26; CI container job                |
| D-02 | Medium   | Portuguese requests produced English plans                                                                    | Supervisor prompt had no language rule                           | Prompt v4 with code-detected language; unit test; evaluation metric |
| D-03 | Medium   | (introduced and fixed here) prompt v2 made English requests produce Portuguese plans                          | Wording biased toward pt-PT                                      | Prompt v3/v4; evaluation run 4 language 100%                        |
| D-04 | High     | Web images failed to build on Node 26                                                                         | `node:26-alpine` no longer ships corepack                        | Install pinned pnpm with npm; CI container job                      |
| D-05 | Medium   | New compliance table not keyboard-reachable when scrolling (axe serious)                                      | Scroll container without focus                                   | Named focusable region; CI quality sweep                            |
| D-06 | Low      | Agents offered `internal.echo` and tools of disabled integrations                                             | All registered tools were offered                                | `offerable_definitions`; evaluation tool selection 100%             |
| D-07 | Low      | (introduced and fixed here) log redaction masked Celery node names and broke the local worker readiness check | Email pattern matched `name@host.local`                          | Machine domains kept; regression test                               |
| D-08 | Low      | Enabling GitHub/Codex with the default allowlist silently allowed `pixart-web/Agent`                          | Non-empty default                                                | Empty default; production check refuses an empty list when enabled  |
| D-09 | Low      | Blocked members saw "Não foi possível carregar as definições do workspace" and "Ativa-a abaixo" (wrong place) | Errors caused by the block were shown; wording                   | Errors hidden, top notice, scroll to the two-factor panel           |

Test-only issues fixed: the desktop journey filled the wrong "Palavra-passe atual" field, and
re-opened an already open form; the evaluation dataset referenced non-existent tool names and
its v1.0 approval metric counted drafting as sending (corrected in 1.1.0, both kept).

No confirmed critical or high defect is open. The CyberAudit/SearchAnvil/WCF connectors do not
exist (their products have no service API yet); this is a documented external dependency, not a
defect.

## 3. Desktop journey (debug build of the release code)

Phases: register · verify-and-onboard · local-ai (real plan from the local model) · modules
(Marketing, Automations, Knowledge, two-factor enrolment, workspace two-factor policy) ·
governed-work · restart ×3 (session and last screen restored each time) · persistence-and-logout
· after-logout (second factor at sign-in, disable refused while required, policy off, disable)
· reset-request · reset-confirm.

Final run on 2026-11-30 (debug build of the release code, real local model, fresh API and
workers): **ALL PHASES PASSED — 12 phases, 51 steps, 0 failures**, including three consecutive
restarts that restored the session and the last screen.

## 4. Release candidate checks

- `hdiutil verify`: checksum VALID; `shasum -a 256 -c`: OK
  (`f84661a06a1b957d4b6d2526e72092b37d8106178e25d2421511987d90772a92`).
- `codesign --verify --deep --strict`: valid (ad-hoc, hardened runtime, `network.client` only).
  **Not Developer ID signed, not notarised.**
- Provenance JSON parses and records revision `8ceb48d`, Node 26.9.0, rustc 1.100.0, Tauri CLI
  2.12.4.
- Cold start of the RC bundle run from a scratch copy (the owner's 0.4.1 was not overwritten):
  window 193 ms, page 295 ms, first screen 325 ms median (p95 416 ms).

## 5. Not covered

- Real Nodera/CyberAudit/SearchAnvil/WCF connections (no authorised environment / no API).
- Remote staging and production (not authorised).
- Notarised build (no Apple Developer account).
- Human accessibility review (screen reader, keyboard-only), Intel Macs.
- Containers running together on a Docker host (the shared Colima VM was not used).
