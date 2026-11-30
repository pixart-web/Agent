# Kiko 0.5.0 — Release readiness

Date: 2026-11-30. Branch `feature/kiko-0.5.0-production-readiness`, PR pixart-web/Agent#74
(not merged; merge and deployment need the owner's authorisation). Baseline 0.4.1 `a9374e5`.

## 1. Assessment

**READY WITH DOCUMENTED OWNER DECISIONS.**

Every internal gate that can be tested in this repository and on the test Mac passed. Staging is
prepared and validated locally but **not deployed**, so production readiness is not claimed.
Moving to staging needs the decisions in section 6.

## 2. Release candidate

| Item           | Value                                                                                            |
| -------------- | ------------------------------------------------------------------------------------------------ |
| Version        | 0.5.0 (versioning convention: minor bump for new capabilities, like 0.4.0)                       |
| Build revision | `8ceb48df31a1c85f932297c3f80aa9e1a72a24fb` (later commits change only scripts/docs)              |
| DMG            | `~/Documents/Kiko_0.5.0_aarch64.dmg`, 5,341,016 bytes                                            |
| SHA-256        | `f84661a06a1b957d4b6d2526e72092b37d8106178e25d2421511987d90772a92` (`.sha256` beside the DMG)    |
| Provenance     | `Kiko_0.5.0_aarch64.dmg.provenance.json` (toolchain, revision, signing state)                    |
| Signing        | ad-hoc, hardened runtime, entitlement `network.client` only; **not Developer ID, not notarised** |
| Installed?     | **No.** The owner's `/Applications/Kiko.app` stays 0.4.1 until authorised                        |
| Release notes  | `KIKO-MACOS-0.5.0-RELEASE-NOTES.md` (migration and rollback)                                     |
| Dependencies   | `KIKO-0.5.0-DEPENDENCIES.md`                                                                     |

## 3. Release gates

| Gate                                                    | Status         | Evidence                                                                                     |
| ------------------------------------------------------- | -------------- | -------------------------------------------------------------------------------------------- |
| No unresolved confirmed release-blocking defects        | met            | `docs/qa/KIKO-0.5.0-FINAL-QA-REPORT.md` §2 (9 defects found, all fixed)                      |
| No unresolved critical/high security defects            | met            | IDOR sweep 0/98, role matrix, MFA bypass tests, connection isolation tests                   |
| Mandatory workspace MFA implemented and tested          | met            | `docs/security/KIKO-WORKSPACE-MFA.md`; backend, browser and desktop evidence                 |
| Real local AI validated against measurable requirements | met (test Mac) | `docs/ai/KIKO-LOCAL-AI-PRODUCTION-BENCHMARKS.md`: 9/9 thresholds, runtime, offline           |
| No external AI inference dependency                     | met            | Provider and config refuse public hosts; offline run with no external sockets; Codex refused |
| Verified workspace isolation                            | met            | IDOR sweep, tests                                                                            |
| Verified session persistence                            | met            | Three consecutive restarts in the desktop journey; renewal race test                         |
| Validated migrations                                    | met            | 0039/0040 applied locally, `alembic check` clean, CI PostgreSQL job, restore drill at head   |
| Successful isolated backup and restore                  | met            | `KIKO-BACKUP-DISASTER-RECOVERY.md` §2                                                        |
| Passing CI                                              | met            | PR #74: 6/6 jobs                                                                             |
| Passing real macOS desktop journey                      | met            | QA report §3: 12 phases, 51 steps, 0 failures (2026-11-30)                                   |
| Documented integration contracts                        | met            | `architecture/PIXART-ECOSYSTEM-INTEGRATION.md`                                               |
| Prepared staging configuration                          | met            | `infrastructure/KIKO-STAGING-DEPLOYMENT.md`, `deploy/staging`                                |
| Prepared production infrastructure plan                 | met            | `infrastructure/KIKO-PRODUCTION-ARCHITECTURE.md`                                             |
| Documented external dependencies                        | met            | section 5                                                                                    |
| Documented operational and security procedures          | met            | `KIKO-OPERATIONS-RUNBOOK.md`, `KIKO-BACKUP-DISASTER-RECOVERY.md`, `KIKO-WORKSPACE-MFA.md`    |

## 4. Readiness by area

| Area                    | Ready for                                  | Remaining blockers                                                                               |
| ----------------------- | ------------------------------------------ | ------------------------------------------------------------------------------------------------ |
| Application             | Controlled staging                         | None internal                                                                                    |
| Local AI                | Pilot on a GPU host                        | Bigger labelled dataset; GPU-host latency not measured; one runtime serves one request at a time |
| Integrations            | Contract-tested Nodera read-only connector | Real Nodera test environment + token; CyberAudit/SearchAnvil/WCF need service APIs               |
| Staging                 | Deployment once decisions are made         | Section 6 decisions; images pushed to a registry                                                 |
| Production              | **Not ready**                              | Staging validation, infrastructure, monitoring owner, legal/privacy review                       |
| Commercial distribution | **Not ready** (internal RC only)           | Apple Developer account, notarisation, pricing, billing provider                                 |

## 5. External dependencies (not in this repository)

Apple Developer Program; staging/production hosts and GPU; domain and DNS; container registry;
secret custody; off-site backup storage; SMTP relay; monitoring host and alert routing; Nodera
test environment and service token; service APIs in CyberAudit, SearchAnvil and Web Content
Flow; legal/privacy approval; billing provider.

## 6. Decisions for the owner

1. Merge PR #74 (and later install 0.5.0 on this Mac).
2. Staging host scenario (A existing server, app only; or **B app host + GEX44 GPU**,
   ≈ €230–340/month estimated).
3. Staging domain, registry, secret custody, backup target, SSH/VPN access, monitoring owner.
4. Apple Developer Program for signed/notarised builds.
5. Whether Nodera's AI gateway is extended or a new Pixart AI gateway is built.
6. Which product teams provide service APIs (CyberAudit, SearchAnvil, WCF) and a Nodera test
   environment.
7. Review of the 9 newer Dependabot PRs (#65–#73) opened after this programme started (not
   merged: automatic merge is not authorised; ESLint 10 is still unsupported by Next's plugins).
