# Pixart shared local AI — architecture recommendation

Status: recommendation for the owner (0.5.0). Nothing was deployed or migrated. Evidence comes
from Kiko's measurements (`docs/ai/KIKO-LOCAL-AI-PRODUCTION-BENCHMARKS.md`) and a read-only
review of Web Content Flow (`docs/technical/46-ai-gateway-architecture.md`,
`48-local-model-evaluation-macos.md`) and Nodera (`/api/v1/ai/*` in its OpenAPI).

## 1. Facts

- Kiko and Web Content Flow already use the **same reference model**,
  `gemma4:12b-it-qat` (Q4_0, 7.2 GB on disk, about 9–11 GB resident with a 32k context), both
  with native JSON-schema structured output. Both found 3–4 B models invent facts in business
  text, so neither can drop to a small model for its main tasks.
- On the test Mac both already talk to **one shared Ollama** (`127.0.0.1:11434`), which is the
  status quo this document evaluates.
- Nodera ships a Go AI gateway (`/api/v1/ai/chat`, models, providers, profiles, usage, plans).
  It supports chat only (no JSON-schema output, no embeddings) and includes an external
  provider integration (Anthropic), which Kiko must never use.
- Ollama serves requests per loaded model; parallel requests on one model share its compute.
  Kiko measured aggregate throughput rising with 2 and 4 concurrent requests while each
  request slows (see benchmarks).

## 2. Options

| Option                                                   | Isolation                                                                                          | Resource use                                                      | Failure isolation                               | Operations                             | Fit                                           |
| -------------------------------------------------------- | -------------------------------------------------------------------------------------------------- | ----------------------------------------------------------------- | ----------------------------------------------- | -------------------------------------- | --------------------------------------------- |
| A. Runtime per product                                   | Strongest (separate processes, models, logs)                                                       | Worst: one 9–11 GB copy of the same model per product             | Best                                            | N runtimes to patch and monitor        | Only when products run on separate hardware   |
| B. Shared Ollama, direct access                          | Weak: any product can load/unload models, see `/api/ps`, flood the queue; no per-product quota     | Best: one resident copy                                           | Poor: one product's burst delays all            | Simplest                               | Today on one Mac; not for production          |
| **C. Internal Pixart AI Gateway**                        | Per-product service identity, per-product model allowlist, quotas, request logging without content | One resident copy per model; routing decides                      | Good: per-product concurrency limits and queues | One small service plus the runtime     | **Recommended for staging/production**        |
| D. Alternative runtime (vLLM, llama.cpp server) behind C | As C                                                                                               | Better throughput under concurrency on GPUs (continuous batching) | As C                                            | More tuning, separate model management | Later, on a dedicated GPU host (scenario B/C) |

## 3. Recommendation

**Option C: a thin internal gateway in front of one inference runtime**, deployed on Pixart
infrastructure, with these rules:

1. **Inference only.** The gateway stores no prompts, documents, embeddings indexes or
   conversations. Each product keeps its own database, knowledge store and history.
2. **Service identity per product** (mTLS or a scoped token on the private network). The
   runtime port is not reachable by products directly.
3. **Per-product policy**: allowed models, max context, max concurrent requests, queue length
   and timeout; a product over its quota gets `429`, not a slowdown for everyone.
4. **Structured output and embeddings** passed through (JSON schema, `format`, embedding
   endpoints), because Kiko and Web Content Flow depend on them.
5. **No external providers.** The gateway rejects any non-local backend by configuration and in
   code, like Kiko's provider does today.
6. **Telemetry without content**: per-product request counts, latency, tokens, errors, queue
   depth, loaded models and memory; no prompt or output text in logs.
7. **Fail closed and visible**: if the runtime is down, products get a clear "local AI
   unavailable" error (Kiko already handles this) and keep working on non-AI features.

### Why not reuse Nodera's gateway as is

It would need JSON-schema output, embeddings, per-product quotas and the removal/hard-disable
of external providers. It can become the gateway if Nodera's team takes those changes; the
contract in section 5 is what Kiko needs either way. Kiko's own provider already speaks the
Ollama API, so pointing it at a gateway that exposes the same API is a configuration change.

## 4. Sizing guidance

| Load                                    | Runtime                                                          | Notes                                                          |
| --------------------------------------- | ---------------------------------------------------------------- | -------------------------------------------------------------- |
| Pilot (a few users per product)         | 1 × 12B Q4 model on a 32 GB Apple-silicon or 24 GB GPU host      | Plans take 30–45 s; queue background work                      |
| Small production (tens of active users) | 1 GPU host with ≥ 48 GB VRAM (12B with large context + headroom) | Add `num_parallel` 2–4; measure p95 under real load in staging |
| Growth                                  | 2 GPU hosts behind the gateway; vLLM-class runtime               | Route by product priority; keep models identical across hosts  |

CPU-only servers are not suitable for the 12B model at interactive latency; see the
infrastructure scenarios for options and costs.

## 5. Gateway contract Kiko needs

- Ollama-compatible `POST /api/chat` with `format` (JSON schema), `options.num_ctx`,
  `keep_alive`, streaming optional; `GET /api/tags` filtered to the product's allowlist;
  `POST /api/embed` when knowledge embeddings are introduced.
- Authentication header per product; `X-Request-ID` propagated.
- Errors: `401/403` identity, `404` model not allowed or not installed, `429` quota with
  `Retry-After`, `503` runtime unavailable.

## 6. Decisions for the owner

1. Whether production inference runs on a dedicated GPU host (recommended) or on the
   application server (not recommended; see infrastructure scenario A).
2. Whether Nodera's gateway is extended to this contract or a new small gateway is built.
3. Per-product priorities and quotas.
