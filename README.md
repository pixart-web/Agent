# Kiko — Pixart AI Operating System

Kiko is Pixart's AI operating system. This monorepo provides a Next.js
dashboard, a FastAPI API, PostgreSQL persistence, Redis infrastructure, secure user
authentication, migrations, continuous integration, and an AI-assisted Supervisor.
Authenticated users can turn an operational command into a structured, versioned plan,
review its assigned tasks, approve it, request revisions, and run safe registered internal
tools through an audited Execution Engine. External adapters include governed GitHub,
Codex, and per-user Gmail access with encrypted OAuth credentials and approved writes.

## Architecture

- **Web:** Next.js 16 App Router, React, and TypeScript.
- **API:** FastAPI on Python 3.15 (3.12+ supported for local development).
- **Persistence:** SQLAlchemy 2 with explicit sessions and PostgreSQL.
- **Authentication:** Argon2id passwords, short JWT access tokens, and rotating opaque
  refresh tokens in HttpOnly cookies.
- **Workflow:** owned commands, versioned plans, agent tasks, immutable status history,
  and explicit human approval.
- **AI:** local models only (Ollama on Pixart-controlled hardware; no external inference
  APIs), schema-constrained structured generation, domain validation, audited runs. See
  [docs/ai/KIKO-LOCAL-AI-ARCHITECTURE.md](docs/ai/KIKO-LOCAL-AI-ARCHITECTURE.md).
- **Infrastructure:** Redis for readiness and authentication rate limiting.
- **Migrations:** Alembic configured from application settings.
- **Local environment:** Docker Compose for web, API, PostgreSQL, and Redis.
- **CI:** independent backend and frontend jobs in GitHub Actions.

Domain requests follow:

```text
HTTP route -> service -> repository -> SQLAlchemy session -> PostgreSQL
```

Authentication details are in [docs/authentication.md](docs/authentication.md);
workflow rules are in [docs/workflow.md](docs/workflow.md); Supervisor behavior is in
[docs/supervisor.md](docs/supervisor.md); provider setup is in
[docs/ai-providers.md](docs/ai-providers.md); GitHub setup is in
[docs/github-integration.md](docs/github-integration.md); email setup is in
[docs/email-integration.md](docs/email-integration.md); system boundaries are in
[docs/architecture.md](docs/architecture.md).

## Requirements

With Docker: Docker Engine/Desktop and Compose v2. Make is optional. Without Docker:
Node.js 26 LTS (22+ works locally), pnpm 11+, Python 3.12+ (3.15 in production images and CI),
PostgreSQL 16+, and Redis 7+.

## Installation

```bash
cp .env.example .env
pnpm install --frozen-lockfile
python -m venv .venv
source .venv/bin/activate
python -m pip install -e "apps/api[dev]"
```

On Windows PowerShell, activate Python with `.venv/Scripts/Activate.ps1`. The example
environment uses Docker hostnames `postgres` and `redis`; native development must use
equivalent `localhost` URLs. Replace the example authentication secret outside local
development.

## Run with Docker

```bash
make up
```

The API entrypoint applies migrations, runs the idempotent agent seed, then starts
Uvicorn. Compose waits for healthy PostgreSQL and Redis first.

- Dashboard: <http://localhost:3000>
- API and OpenAPI: <http://localhost:8000>, <http://localhost:8000/docs>
- PostgreSQL: `localhost:5432`
- Redis: `localhost:6379`

Use `make down` and `make logs` to stop or inspect the stack.

## Run without Docker

Start PostgreSQL and Redis, configure `.env`, then:

```bash
make migrate
make seed
cd apps/api && uvicorn app.main:app --reload
```

In another terminal run `pnpm dev`. The login and registration pages still render if
the API is offline and present accessible request errors.

## Authentication endpoints

| Endpoint                     | Purpose                                     |
| ---------------------------- | ------------------------------------------- |
| `POST /api/v1/auth/register` | Create a user and authenticated session     |
| `POST /api/v1/auth/login`    | Verify credentials and create a session     |
| `POST /api/v1/auth/refresh`  | Rotate the refresh token and issue access   |
| `POST /api/v1/auth/logout`   | Revoke the current refresh token and cookie |
| `GET /api/v1/auth/me`        | Return the Bearer-authenticated active user |

The dashboard stores the access token in module memory only. The opaque refresh token
is stored only as a SHA-256 hash in PostgreSQL and sent as an HttpOnly cookie scoped to
`/api/v1/auth`. See the authentication document for rotation and reuse handling.

## Command workflow

All workflow endpoints require a valid Bearer access token. The backend resolves
ownership at every level; a foreign command, plan, or task is returned as not found.

| Endpoint                                 | Purpose                             |
| ---------------------------------------- | ----------------------------------- |
| `POST /api/v1/commands`                  | Create an owned pending command     |
| `GET /api/v1/commands`                   | List commands with safe pagination  |
| `GET /api/v1/commands/{id}`              | Read an owned command               |
| `POST /api/v1/commands/{id}/cancel`      | Cancel a non-terminal command       |
| `POST`, `GET /api/v1/commands/{id}/plan` | Create or read the command plan     |
| `POST`, `GET /api/v1/plans/{id}/tasks`   | Add or list ordered tasks           |
| `GET`, `PATCH /api/v1/tasks/{id}`        | Read or edit non-status task fields |
| `POST /api/v1/tasks/{id}/transition`     | Apply a validated transition        |

The authenticated UI is available at `/dashboard/commands`, with creation at
`/dashboard/commands/new` and detail at `/dashboard/commands/{id}`. Command detail can
generate a Supervisor proposal, show tasks and usage metadata, approve the plan, request
changes, and inspect prior versions. No task is executed.

## Supervisor planning

`POST /api/v1/commands/{id}/generate-plan` creates a draft plan through the configured
provider. `POST /api/v1/commands/{id}/regenerate-plan` supersedes a current draft using
bounded feedback. Approval moves the plan and tasks to `ready`; rejection keeps the
historical version and returns the command to `pending`. Runs and plan versions are
available through `GET /commands/{id}/supervisor-runs`, `GET /commands/{id}/plans`, and
`GET /plans/{id}`.

AI runs on a local model served by Ollama (`AI_PROVIDER=ollama`, `AI_LOCAL_BASE_URL`,
`AI_LOCAL_MODEL`, default `gemma4:12b-it-qat`). The base URL must be loopback or a private
network host; external inference providers are rejected at start-up. FastAPI starts and
`/health` stays healthy without the runtime; an AI request then fails safely with HTTP 503
("Local AI runtime is not reachable"). CI uses an injected fake and makes no AI call.

## Migrations and maintenance

Alembic reads `DATABASE_URL` from application settings.

```bash
cd apps/api
alembic upgrade head
alembic downgrade -1
alembic revision --autogenerate -m "description"
python -m app.scripts.seed_agents
python -m app.scripts.cleanup_refresh_tokens
python -m app.scripts.test_supervisor_provider  # optional, needs the local Ollama runtime
```

The cleanup command deletes expired tokens and tokens revoked longer than
`AUTH_CLEANUP_RETENTION_DAYS`; it is explicit and has no scheduler.

## Health endpoints

- `GET /health` is process liveness and does not contact dependencies.
- `GET /ready` checks PostgreSQL and Redis, returning HTTP 503 with per-service status
  if either is unavailable.

Neither response exposes connection strings, credentials, or stack traces.

## Main commands

| Command                     | Purpose                                      |
| --------------------------- | -------------------------------------------- |
| `make up`, `down`, `logs`   | Operate the Docker Compose stack             |
| `make migrate`              | Apply pending Alembic migrations             |
| `make migration name="..."` | Generate an Alembic migration                |
| `make seed`                 | Seed the five initial agents idempotently    |
| `make cleanup-auth`         | Remove expired and old revoked refresh data  |
| `make test-ai`              | Run the optional real provider smoke test    |
| `make test`                 | Run frontend and backend tests               |
| `make lint`, `format`       | Lint or format all project code              |
| `make typecheck`            | Run TypeScript checks                        |
| `make ci`                   | Run the principal local CI-equivalent checks |

## Continuous integration

GitHub Actions runs on pushes and pull requests to `main`. Backend CI installs Python
3.12, runs Ruff, validates Alembic upgrade and the newest downgrade offline, and runs
Pytest with explicitly fake AI and GitHub providers. Frontend CI installs Node.js 22
and pnpm, then runs ESLint, TypeScript, Vitest, and the Next.js production build. A
separate PostgreSQL 16 and Redis 7 job applies real migrations and exercises integration
behavior. No job requires a GitHub integration token or repository secret.

## Repository structure

```text
.
|-- .github/workflows/ci.yml
|-- apps
|   |-- api
|   |   |-- alembic
|   |   |-- app
|   |   |   |-- ai
|   |   |   |-- api
|   |   |   |-- core
|   |   |   |-- db
|   |   |   |-- models
|   |   |   |-- repositories
|   |   |   |-- schemas
|   |   |   |-- scripts
|   |   |   |-- security
|   |   |   `-- services
|   |   `-- tests
|   `-- web
|       |-- app
|       |-- lib
|       `-- tests
|-- packages/shared
|-- docs
|-- docker-compose.yml
|-- Makefile
`-- README.md
```

## Current limitations

- No social login, password recovery, organizations, or advanced permissions.
- No automatic refresh-token cleanup scheduler.
- Fixed-window rate limiting is intentionally simple.
- AI quality depends on the local model; plans and external actions always need human
  approval. Normal tests never call a model; `scripts/local/kiko-local.sh ai-eval` does.
- Prompt injection has defense in depth, not a claim of complete prevention.
- No background work or real multi-agent task execution.
- A real PostgreSQL/Redis container flow requires Docker and cannot be proven by static

## Execution Engine

Phase 3C adds registered, schema-bound internal tools, effective-risk enforcement,
fingerprinted approvals, immutable execution attempts, controlled retries, task
dependencies, audit events, automatic workflow progression, and best-effort cancellation.
PostgreSQL remains authoritative; a transactional outbox bridges commits to Celery over
Redis. The worker and outbox dispatcher run as separate Docker Compose services.

Authenticated execution endpoints cover Task Actions, dispatch/cancel, attempts,
approvals, dependencies, progress, and Command activity. The dashboard exposes
`/dashboard/executions` and `/dashboard/approvals`. See
[execution engine](docs/execution-engine.md), [tools](docs/tools.md), and
[approvals](docs/approvals.md).

Phase 5A adds allowlisted GitHub tools through the same engine. Green reads auto-dispatch
to workers; yellow writes stop at approval. CI uses an in-memory GitHub client and needs
no token.

## Specialized Agents

Phase 4 adds operational Marketing, Sales, Support, and Development agents. Specialists
receive bounded, untrusted Task context and produce schema-validated action proposals;
they never call tools. Per-agent allowlists, tool schemas and the existing risk policy are
revalidated server-side before version-pinned TaskActions are stored.

The dashboard exposes agent metrics and capabilities, while Task detail shows run model,
tokens, latency, summary and proposed actions. See [specialized agents](docs/agents.md).
GitHub capabilities are exclusive to Development Agent v2 and remain behind the
Execution Engine.

## GitHub integration

Set the `GITHUB_*` environment values to enable GitHub. The Development Agent can
propose repository metadata, branches, UTF-8 files, pull requests, and issues as green
reads. Issue, comment, branch, file, and pull-request writes are yellow and require a
separate approval for every TaskAction. Direct writes to `main` are rejected.

Credentials are resolved only inside workers. They are absent from tool schemas, action
payloads, logs, audits, API responses, and the browser. The dashboard status pages are
`/dashboard/integrations` and `/dashboard/integrations/github`; the API status endpoint
returns booleans and allowlisted repository names only.

For an optional real read-only smoke test, run from `apps/api`:

```bash
python -m app.scripts.test_github_integration
```

See [external integrations](docs/integrations.md) and
[GitHub integration](docs/github-integration.md) for security boundaries, tool catalog,
GitHub App production guidance, retries, idempotency, and unsupported operations.

### Codex development execution

Phase 5A.2 adds governed Codex CLI execution for the Development Agent. It supports approved
implementation/fix actions and internal read-only PR reviews through isolated workspaces,
fixed repository validation profiles, protected-branch/path/diff limits, persistent safe run
metadata, audit events, and `/dashboard/codex`. Codex is disabled by default and CI uses a fake
runner. Configure a dedicated worker using `.env.example`; never commit `CODEX_API_KEY` or
`GITHUB_TOKEN`. Operational details are in [Codex integration](docs/codex-integration.md).

## Email integration

Phase 5B adds provider-neutral email with Gmail OAuth. Support and Sales can read mail on
demand; sending, replying, and mark-read are yellow actions that require a fingerprinted
approval. Credentials are encrypted server-side, HTML is converted to inert text,
attachments are metadata-only, and ambiguous writes are never retried automatically.
Configure the disabled-by-default values in .env.example and see
[Email integration](docs/email-integration.md).

## Calendar integration

Kiko provides provider-neutral, read-first Google Calendar access with one-shot OAuth,
encrypted per-user credentials and approval-gated, fingerprinted event writes. Calendar
content is untrusted and ambiguous delivery is never blindly retried. See
[Calendar integration](docs/calendar-integration.md).

## CRM foundation

Kiko maintains governed organizations, contacts, contact methods, notes and activity links.
Identity is explicitly owned, ambiguous matches are never auto-merged, and Email/Calendar
associations retain references rather than copying external content. See
[CRM foundation](docs/crm-foundation.md).

## Client management and Client 360

Phase 6 adds operational client profiles, projects, pipelines, opportunities, linked Kiko
tasks and append-only record history on top of the CRM identity foundation. The authenticated
Client 360 dashboard separates verified CRM facts from model-generated summaries and aggregates
only owned contacts, provider references, notes and activity. See
[Client management](docs/client-management.md).

## Marketing and content operations

Phase 7 adds governed campaigns, content lifecycle, proposed schedule slots, asset metadata,
publication confirmations and performance metadata. Kiko has no external publishing tool;
all mutations require exact-payload approval. See
[Marketing operations](docs/marketing-operations.md).

## Governed automations

Phase 8 adds typed schedules, integration events, manual/webhook triggers, declarative conditions,
persistent deduplication, loop/cost guardrails, pause/resume, bounded recovery and an authenticated
dashboard. A successful trigger atomically creates a Command and outbox request for the Supervisor;
it never bypasses plan or action approval. Run schedules with
`python -m app.scripts.run_due_automations`. See `docs/automations.md`.

## Workspaces and business knowledge

Phase 9 adds explicit workspace membership, least-privilege roles, approved business knowledge,
revision provenance and tenant-safe PostgreSQL full-text retrieval. Specialized agents receive a
read-only `knowledge.search` tool; retrieved records remain untrusted reference data. The
synthetic Sporting CP Demo dataset is clearly disclaimed and available only through an explicit
seed command. See [workspaces and business knowledge](docs/business-knowledge.md).

## Production readiness

Phase 10 adds request-correlated observability, authenticated metrics, production configuration
guards, checksummed PostgreSQL backup/restore helpers, bounded load and policy evaluations,
hardened container artifacts, SLOs and deployment/incident runbooks. These are staging and
operations artifacts only; no production infrastructure is created or changed. See
[production readiness](docs/production-readiness.md).
