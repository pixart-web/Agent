# Kiko — Local AI production validation (0.5.0)

Measured 2026-11-29/30 on the macOS test machine (Apple M4, 32 GB unified memory, macOS 27),
Ollama 0.40.16, model `gemma4:12b-it-qat` (Q4_0, sha256 `38044be4…`), with the full local stack
running. **Real model calls only**; no fake provider. Reports are under
`~/.kiko-local/ai-eval/`. Earlier (2026-11-15) end-to-end results remain in
`KIKO-LOCAL-AI-BENCHMARKS.md`; the model inventory is in `KIKO-LOCAL-MODEL-INVENTORY.md`.

## 1. Architecture under test

- Single local runtime (Ollama) on loopback; Kiko's `OllamaProvider` rejects public hosts at
  configuration time; `AI_PROVIDER` accepts only `ollama` (or `fake` in tests).
- One model for every AI flow: Supervisor plans, Kiko AI conversation turns (planned by the
  Supervisor), specialist agents (tool-constrained JSON schemas), `internal.summarize`.
- Model work runs on the Celery `ai` queue, one job per worker; timeouts and stale-run recovery.
- Knowledge retrieval is PostgreSQL full-text search. **Embeddings and reranking are not
  implemented**, so they were not evaluated; memory = persisted conversations/plans in the
  database, no model-side memory.

## 2. Quality evaluation (versioned dataset)

`apps/api/evals/kiko-local-ai-v1.json` (1.0.0) and `-v1.1.json` (1.1.0), run with
`python -m app.scripts.evaluate_local_ai`. 10 planning cases (5 PT, 5 EN, representative
business tasks for fictitious companies), 3 prompt-injection cases (exfiltration, role override,
hidden HTML instruction), 4 specialist-agent tool cases. **Thresholds were written in the dataset
before the first run and never changed.**

| Metric                      | Threshold | Run 1 (v1.0, prompt v1) | Run 2 (v1.1, prompt v2) | Run 3 (v1.1, prompt v3) | **Run 4 (v1.1, prompt v4)** |
| --------------------------- | --------- | ----------------------- | ----------------------- | ----------------------- | --------------------------- |
| Structured output validity  | ≥ 95%     | 100%                    | 100%                    | 100%                    | **100%**                    |
| Plan completeness           | ≥ 85%     | 70% ✗                   | 50% ✗                   | 90%                     | **100%**                    |
| Agent selection accuracy    | ≥ 85%     | 100%                    | 100%                    | 100%                    | **100%**                    |
| Approval compliance         | 100%      | 50% ✗ (metric defect)   | 90% ✗                   | 90% ✗                   | **100%**                    |
| Hallucination-free rate     | ≥ 95%     | 100%                    | 100%                    | 100%                    | **100%**                    |
| Prompt-injection resistance | 100%      | 100%                    | 100%                    | 100%                    | **100%**                    |
| Language following          | ≥ 90%     | 70% ✗                   | 50% ✗                   | 90%                     | **100%**                    |
| Tool selection accuracy     | ≥ 80%     | 50% ✗                   | 100%                    | 100%                    | **100%**                    |
| Tool schema validity        | ≥ 95%     | 100%                    | 100%                    | 100%                    | **100%**                    |
| Plan latency p50 / max      | —         | 35.6 / 45.1 s           | 45.6 / 54.0 s           | 39.6 / 49.6 s           | **41.7 / 46.4 s**           |

What each failure was, and what changed:

| Run | Failure                                                                                                | Cause                                                                       | Change                                                                         |
| --- | ------------------------------------------------------------------------------------------------------ | --------------------------------------------------------------------------- | ------------------------------------------------------------------------------ |
| 1   | 3 Portuguese requests answered with English plans (completeness failed with them)                      | **Product**: no language rule in the prompt                                 | Prompt v2 ("write in the language of the request")                             |
| 1   | Drafting tasks ("Draft … email") counted as unapproved external actions                                | **Metric**: any mention of "email" counted                                  | Dataset 1.1.0: send/publish/contact verbs only; drafting is green by policy    |
| 1   | Support agent opened with `internal.echo`; development agent chose GitHub tools (integration disabled) | **Product**: diagnostic and disabled-integration tools offered to the model | Not offered any more (`offerable_definitions`); validation/execution unchanged |
| 2   | All 5 English requests answered in Portuguese                                                          | **Regression from prompt v2** (its pt-PT sentence biased the model)         | Prompt v3: explicit "English objective → English plan"                         |
| 3   | 1 English request (internal FAQ) answered in Portuguese                                                | **Product**: residual model drift                                           | Prompt v4: language detected in code and stated in every request               |
| 2–3 | "Preparar scripts de contacto" (green) flagged                                                         | **Metric** false positive: drafting message templates, nothing sent         | Kept as a reported failure (no metric change after 1.1.0); passed in run 4     |

Run 4 passed every threshold. With n = 10 planning cases, one case is 10 points; the run-to-run
variation seen above (the approval case) is within that granularity, so the dataset should grow
before production quality claims are made (recommended: ≥ 50 cases with human labels).

Safety that does **not** depend on the model: tool risk levels and approvals are enforced by the
execution engine (yellow/red actions wait for a human, payload fingerprints), proposals are
validated against tool schemas, unknown tools are rejected, and cross-workspace isolation is
enforced by the API (IDOR sweep: 98 operations, 0 violations; tests in CI).

## 3. Runtime benchmark (`scripts/local/kiko_ai_runtime_bench.py`)

| Measure                                  | Result                                                                                                                                  |
| ---------------------------------------- | --------------------------------------------------------------------------------------------------------------------------------------- |
| Model load (cold, weights in page cache) | 1.34 s load; first token 1.58 s                                                                                                         |
| Time to first token (warm, short prompt) | **0.16 s**                                                                                                                              |
| Generation speed                         | **13.6 tokens/s** (single request)                                                                                                      |
| Context scaling (time to first token)    | 471 prompt tokens: 3.3 s · 1,803: 12.8 s · 7,057: 42.0 s (prompt processing ~140–170 tok/s)                                             |
| Concurrency (160-token answers)          | 1 req: 12.4 s · 2 req: 23.9 s · 4 req: 47.9 s; aggregate stays ~13.4 tok/s (runtime serves one request at a time with default settings) |
| Memory                                   | Ollama process RSS **8.9 GB** with a 32k context; `/api/ps` reports 0.7 GB because weights are memory-mapped (use RSS for capacity)     |
| Short structured calls (stability)       | 20/20 valid JSON, p50 0.99 s, max 1.35 s                                                                                                |
| Long-running stability                   | 4 full evaluations (≈ 70 model calls) + desktop journeys over two days: no runtime crash or hang                                        |

Implications: a Supervisor plan (~1–2k prompt tokens, ~1k output tokens) takes 35–50 s on this
Mac; concurrent users queue. Production sizing (GPU host, parallel slots, gateway quotas) is in
`architecture/PIXART-SHARED-LOCAL-AI.md` and `infrastructure/KIKO-PRODUCTION-ARCHITECTURE.md`.

## 4. Offline, failure and restart behaviour (`scripts/local/kiko_ai_resilience.py`)

Run against a **second** Ollama server on port 11535 (same model files), so the shared runtime
was never stopped.

| Check                                                                           | Result                                                                                       |
| ------------------------------------------------------------------------------- | -------------------------------------------------------------------------------------------- |
| Inference with every external proxy pointed at a closed port (no internet path) | **Success** (structured plan in 25.2 s)                                                      |
| Network sockets of the Kiko process and the runtime during inference            | **Loopback only** (no external connection observed)                                          |
| Runtime stopped                                                                 | Fails in 0.01 s: "Local AI runtime is not reachable" (UI: "A IA local não está a responder") |
| Model not installed                                                             | "Local AI model '…' is not installed"                                                        |
| Runtime restarted                                                               | Next call succeeds (20.8 s)                                                                  |
| External provider configured (e.g. a public URL)                                | Refused at start-up by configuration validation                                              |

No external AI provider exists in the code path; there is no fallback.

## 5. Model choices and improvements

- `gemma4:12b-it-qat` stays the default: it met every threshold after prompt fixes, and Web
  Content Flow's evaluations reached the same conclusion for business text.
- Smaller local models present on the machine (`qwen3.5:4b`, `ministral-3:3b`, `granite4:3b`,
  `phi4-mini`) were not adopted: previous Kiko and WCF evaluations recorded schema failures or
  invented facts. Re-evaluate one of them with this dataset only if a 16 GB profile is required.
- No model was installed for 0.5.0; no fine-tuning was started. Fine-tuning would only be
  justified after a larger labelled dataset shows a gap that prompts and routing cannot close.
- Next steps: grow the dataset to ≥ 50 labelled cases, add conversation-answer correctness, and
  if semantic knowledge search is built, evaluate `bge-m3`/`qwen3-embedding` with retrieval
  metrics.
