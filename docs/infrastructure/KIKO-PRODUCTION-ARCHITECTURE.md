# Kiko — Production architecture and deployment scenarios

Status: design for owner decision (0.5.0). Nothing was provisioned, purchased or changed on the
existing Hetzner server. **No infrastructure inventory was available to this work**, so the
current server's CPU, RAM, GPU and load are unknown; scenario A lists what must be measured
before using it. Prices are **estimates** from Hetzner's public pages (EUR, excluding VAT,
checked 2026-11-29) and must be confirmed before ordering.

## 1. Components

| Component         | Role                                                                            | Production choice                                                                                            |
| ----------------- | ------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------ |
| Reverse proxy     | TLS, routing `/api/*`, `/health`, `/ready` to the API, rest to web              | Traefik v3 or Caddy; HSTS; HTTP/2; only 80/443 public                                                        |
| Web               | Next.js 16 standalone (`apps/web/Dockerfile`)                                   | 2 replicas behind the proxy; same-origin API                                                                 |
| API               | FastAPI (`apps/api/Dockerfile`), Python 3.15                                    | 2 replicas; `APP_ENV=production` fail-fast checks                                                            |
| Migration job     | `alembic upgrade head` once per release                                         | Separate one-shot container before replicas start                                                            |
| Workers           | Celery `celery` (tools, outbox side effects) and `ai` (planning, agents) queues | Separate containers; `ai` concurrency = runtime capacity                                                     |
| Dispatchers       | Outbox, transactional email, automation scheduler, maintenance                  | One container each (single leader)                                                                           |
| PostgreSQL 16     | All business data, knowledge (FTS), audit                                       | Dedicated volume, private network only; daily encrypted backups + WAL archiving (scenario C)                 |
| Redis 7           | Celery broker, rate limits, short-lived state                                   | Private, password, `appendonly yes`; not a system of record (see backup doc)                                 |
| Local AI runtime  | Ollama with `gemma4:12b-it-qat`                                                 | GPU host on the private network, behind the Pixart AI gateway (see `architecture/PIXART-SHARED-LOCAL-AI.md`) |
| Knowledge storage | PostgreSQL full-text search (documents stored as text)                          | Same database; no external vector store today                                                                |
| Backups           | `app.scripts.backup_database` (custom dump + SHA-256)                           | Off-site encrypted storage (Hetzner Storage Box or S3-compatible) with a separate deletion role              |
| Monitoring        | `/metrics` (Prometheus, bearer token), structured JSON logs                     | Prometheus + Alertmanager + Grafana + Loki, self-hosted (no mandatory external telemetry)                    |
| Secrets           | Files mounted read-only (`*_FILE`) or a self-hosted vault                       | Never in images, compose files or git                                                                        |
| Firewall          | Host firewall + provider firewall                                               | Public: 80/443 on the proxy host; SSH only from an admin VPN/bastion; everything else private                |
| Admin access      | SSH keys, no passwords, no root login                                           | WireGuard VPN or bastion; per-person keys; access logged                                                     |

## 2. Product isolation (Kiko, Web Content Flow, CyberAudit, Nodera, SearchAnvil)

Each product gets, even when sharing hosts:

- its own **container project**, Docker network and service identities (no shared networks
  except the proxy edge and the AI gateway network);
- its own **PostgreSQL database and role** (separate clusters for CyberAudit, which holds
  security findings), its own Redis (or Redis DB with ACL user), its own volumes;
- its own **secrets** (no shared keys), backup policy and retention;
- **resource limits** (`cpus`, `mem_limit`) so one product cannot starve another;
- its own **deployment lifecycle** (images, tags, migrations, rollback);
- access to the **AI gateway only with its own identity and quota**.

Cross-product calls go only through the documented APIs and signed events
(`architecture/PIXART-ECOSYSTEM-INTEGRATION.md`). Nodera manages hosts but Kiko never gets
Nodera infrastructure scopes.

## 3. Scenarios

### Scenario A — existing Hetzner server only

What can run there **if measurements allow**: proxy, web, API, workers, dispatchers,
PostgreSQL, Redis for Kiko (≈ 4 vCPU, 8 GB RAM, 80 GB SSD for a pilot).

The local AI model is the problem: `gemma4:12b-it-qat` needs about 9–11 GB of memory while
loaded and, without a GPU, answers far too slowly for plans (Kiko's plans take 30–45 s on an
Apple M4 GPU; CPU-only inference on a typical server is several times slower; **not measured
here**). Running it on a server that also hosts Nodera, Web Content Flow and others would compete
for RAM and CPU with every product.

| Item                   | Value                                                                                   |
| ---------------------- | --------------------------------------------------------------------------------------- |
| Hardware               | Existing (unknown). Needs ≥ 8 free cores, ≥ 32 GB free RAM, NVMe, to even try CPU AI    |
| Estimated monthly cost | €0 extra                                                                                |
| Complexity             | Low                                                                                     |
| Performance            | App fine; AI likely unacceptable without GPU (to be measured)                           |
| Scalability            | None; noisy neighbours                                                                  |
| Security               | Weakest isolation: all products on one host                                             |
| Verdict                | **Staging for application features only**, with AI on a separate machine (e.g. the Mac) |

Must measure first (read-only): `nproc`, `free -g`, `lsblk`, GPU (`lspci`), current load and
memory of running services, free disk, kernel and Docker versions.

### Scenario B — dedicated AI inference host (recommended start)

- **App host**: existing server or a new dedicated server (e.g. Hetzner AX-line, 8 cores,
  64 GB, NVMe). Runs Kiko (and other products, isolated as in section 2).
- **AI host**: Hetzner **GEX44** (RTX 4000 SFF Ada, 20 GB VRAM; public price €184/month at
  launch, a 2026 price table shows €232.30/month plus setup) running the runtime + gateway on a
  private vSwitch. 20 GB VRAM holds the 12B Q4 model with a moderate context.
- Backups to a Storage Box; monitoring on the app host.

| Item                   | Value                                                                                                 |
| ---------------------- | ----------------------------------------------------------------------------------------------------- |
| Hardware               | App: 8C/64 GB/2×NVMe; AI: GEX44                                                                       |
| Estimated monthly cost | AI ≈ €184–232 + app ≈ €40–90 (dedicated) + Storage Box ≈ €4–20 → **≈ €230–340** (estimate)            |
| Complexity             | Medium (two hosts, private network, gateway)                                                          |
| Performance            | GPU inference for all products; expect plan latency similar to or better than the M4 (to be measured) |
| Scalability            | Vertical (bigger GPU) or add a second AI host                                                         |
| Security               | App and AI separated; AI host has no public ports                                                     |
| Limitations            | One AI host is a single point of failure for AI features (apps keep working)                          |

### Scenario C — scalable Pixart ecosystem

- **Edge**: 2 small proxy/web nodes behind a load balancer (Hetzner LB ≈ €5–10/month).
- **App nodes**: 2+ dedicated servers; products isolated per section 2; or a small Kubernetes
  (k3s) cluster if the team will operate it.
- **Data**: PostgreSQL primary + streaming replica (separate hosts), WAL archiving to object
  storage, point-in-time recovery; Redis with persistence per product.
- **AI**: 2 GPU hosts (e.g. GEX130, RTX 6000 Ada 48 GB, about €838/month each per public pages)
  behind the gateway, vLLM-class runtime for concurrency; per-product quotas.
- **Observability**: dedicated monitoring node (Prometheus, Loki, Grafana, Alertmanager).

| Item                   | Value                                                                                    |
| ---------------------- | ---------------------------------------------------------------------------------------- |
| Estimated monthly cost | GPUs ≈ €1,700 + app/data/edge ≈ €250–450 + storage ≈ €30 → **≈ €2,000–2,200** (estimate) |
| Complexity             | High; needs an on-call owner                                                             |
| Performance            | Concurrent AI for several products; database failover                                    |
| Scalability            | Horizontal for apps and AI                                                               |
| Security               | Strong isolation, no single shared host                                                  |
| Limitations            | Cost and operating effort; justified only with real demand                               |

## 4. Recommendation

Start with **scenario B** for staging and the first production pilot, with Kiko on the app host
and the 12B model on a GEX44 behind the gateway. Use scenario A only for application-only
staging if the inventory shows room. Move to C when measured demand (concurrent AI requests,
p95 latency, number of active workspaces) exceeds what one GPU sustains.

## 5. Assumptions and unknowns (to verify)

- Current Hetzner server specification and load: **unknown**.
- GPU inference latency on GEX44/GEX130: **not measured** (only Apple M4 measured).
- Prices: public list prices on 2026-11-29, excluding VAT and setup fees; may change.
- Expected users and concurrency: not provided; sizing above is for pilot scale.
