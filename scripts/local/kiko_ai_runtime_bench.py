#!/usr/bin/env python3
"""Runtime benchmark of the local Ollama model Kiko uses (stdlib only).

Measures cold load, time to first token, generation speed, context scaling, concurrency,
memory and short-run stability against a loopback Ollama. Writes a JSON report.

    python3 scripts/local/kiko_ai_runtime_bench.py --model gemma4:12b-it-qat \
        --report ~/.kiko-local/ai-eval/runtime.json
"""

import argparse
import json
import statistics
import subprocess
import threading
import time
import urllib.request
from pathlib import Path

BUSINESS = (
    "A Padaria Aurora tem três lojas em Lisboa e quer aumentar as encomendas para eventos. "
    "Os clientes pedem orçamentos por email e telefone; a equipa responde em dois dias. "
)


def post(base: str, path: str, body: dict, timeout: float = 600) -> dict:
    request = urllib.request.Request(
        base + path,
        data=json.dumps(body).encode(),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return json.loads(response.read())


def stream(base: str, body: dict) -> dict:
    """Streamed generate: wall-clock time to first token plus Ollama's own counters."""
    request = urllib.request.Request(
        base + "/api/generate",
        data=json.dumps({**body, "stream": True}).encode(),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    started = time.perf_counter()
    first = None
    final: dict = {}
    with urllib.request.urlopen(request, timeout=900) as response:
        for line in response:
            chunk = json.loads(line)
            if first is None and chunk.get("response"):
                first = time.perf_counter() - started
            if chunk.get("done"):
                final = chunk
    total = time.perf_counter() - started
    eval_s = final.get("eval_duration", 0) / 1e9
    prompt_s = final.get("prompt_eval_duration", 0) / 1e9
    return {
        "ttft_s": round(first or total, 2),
        "total_s": round(total, 2),
        "load_s": round(final.get("load_duration", 0) / 1e9, 2),
        "prompt_tokens": final.get("prompt_eval_count"),
        "prompt_tok_s": round(final.get("prompt_eval_count", 0) / prompt_s, 1) if prompt_s else None,
        "output_tokens": final.get("eval_count"),
        "output_tok_s": round(final.get("eval_count", 0) / eval_s, 1) if eval_s else None,
    }


def ollama_rss_mb() -> float | None:
    try:
        out = subprocess.run(["ps", "-axo", "rss,comm"], capture_output=True, text=True).stdout
    except OSError:
        return None
    total = sum(int(line.split()[0]) for line in out.splitlines()[1:] if "ollama" in line)
    return round(total / 1024, 1) if total else None


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--base", default="http://127.0.0.1:11434")
    parser.add_argument("--model", required=True)
    parser.add_argument("--report", required=True)
    parser.add_argument("--num-ctx", type=int, default=32768)
    args = parser.parse_args()
    base, model = args.base, args.model
    options = {"num_ctx": args.num_ctx, "temperature": 0}
    report: dict = {"model": model, "base": base, "started": time.strftime("%Y-%m-%dT%H:%M:%S")}

    # Cold load: unload the model, then time the first request.
    post(base, "/api/generate", {"model": model, "keep_alive": 0})
    time.sleep(2)
    cold = stream(base, {"model": model, "prompt": "Responde só: ok", "options": {**options, "num_predict": 8}, "think": False})
    report["cold_start"] = cold
    print("cold", cold, flush=True)

    # Warm: a realistic short business answer.
    warm = [
        stream(
            base,
            {
                "model": model,
                "prompt": BUSINESS + "Resume a situação em três frases e propõe dois próximos passos.",
                "options": {**options, "num_predict": 256},
                "think": False,
            },
        )
        for _ in range(3)
    ]
    report["warm"] = {
        "runs": warm,
        "ttft_p50_s": statistics.median(item["ttft_s"] for item in warm),
        "output_tok_s_p50": statistics.median(item["output_tok_s"] for item in warm),
        "total_p50_s": statistics.median(item["total_s"] for item in warm),
    }
    print("warm", report["warm"]["ttft_p50_s"], report["warm"]["output_tok_s_p50"], flush=True)

    # Context scaling: ~1k, 4k and 16k prompt tokens.
    scaling = []
    for repeats in (12, 48, 190):
        result = stream(
            base,
            {
                "model": model,
                "prompt": BUSINESS * repeats + "\nEm uma frase: quantas lojas tem a Padaria Aurora?",
                "options": {**options, "num_predict": 32},
                "think": False,
            },
        )
        scaling.append(result)
        print("context", result["prompt_tokens"], result["ttft_s"], flush=True)
    report["context_scaling"] = scaling

    # Concurrency: 1, 2 and 4 simultaneous requests (Ollama queues or parallelises them).
    concurrency = {}
    for workers in (1, 2, 4):
        results: list[dict] = []
        lock = threading.Lock()

        def one() -> None:
            outcome = stream(
                base,
                {
                    "model": model,
                    "prompt": BUSINESS + "Escreve um email curto de agradecimento a um cliente.",
                    "options": {**options, "num_predict": 160},
                    "think": False,
                },
            )
            with lock:
                results.append(outcome)

        threads = [threading.Thread(target=one) for _ in range(workers)]
        started = time.perf_counter()
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        wall = time.perf_counter() - started
        tokens = sum(item["output_tokens"] or 0 for item in results)
        concurrency[str(workers)] = {
            "wall_s": round(wall, 2),
            "latency_max_s": max(item["total_s"] for item in results),
            "aggregate_tok_s": round(tokens / wall, 1),
        }
        print("concurrency", workers, concurrency[str(workers)], flush=True)
    report["concurrency"] = concurrency

    # Memory while loaded.
    ps = json.loads(urllib.request.urlopen(base + "/api/ps", timeout=10).read())
    report["memory"] = {
        "loaded": [
            {"name": item["name"], "size_mb": round(item["size"] / 2**20), "vram_mb": round(item.get("size_vram", 0) / 2**20), "context": item.get("context_length")}
            for item in ps.get("models", [])
        ],
        "ollama_rss_mb": ollama_rss_mb(),
    }

    # Stability: 20 short structured (JSON) calls in a row.
    failures = 0
    latencies = []
    for _ in range(20):
        started = time.perf_counter()
        try:
            body = post(
                base,
                "/api/generate",
                {
                    "model": model,
                    "prompt": "Classifica o pedido 'enviar orçamento ao cliente' com risco green, yellow ou red. JSON {\"risk\": ...}",
                    "format": {"type": "object", "properties": {"risk": {"enum": ["green", "yellow", "red"]}}, "required": ["risk"]},
                    "stream": False,
                    "think": False,
                    "options": {**options, "num_predict": 32},
                },
            )
            json.loads(body["response"])["risk"]
        except Exception:
            failures += 1
        latencies.append(time.perf_counter() - started)
    report["stability"] = {
        "calls": 20,
        "failures": failures,
        "latency_p50_s": round(statistics.median(latencies), 2),
        "latency_max_s": round(max(latencies), 2),
    }
    print("stability", report["stability"], flush=True)
    Path(args.report).expanduser().write_text(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
