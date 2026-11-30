#!/usr/bin/env python3
"""Local AI resilience and offline check, through Kiko's real provider (run with the API env
loaded and PYTHONPATH=apps/api). Uses a SECOND Ollama server on 127.0.0.1:11535 (same model
files, read-only) so the shared Ollama service is never stopped or reconfigured.

1. offline: proxies for every external protocol point to a closed port (127.0.0.1:9);
   only loopback is exempt. A real structured call must still succeed.
2. egress: while inferring, the Kiko process and the runtime have no non-loopback TCP sockets.
3. runtime stopped: the call fails fast with "Local AI runtime is not reachable".
4. model missing: "Local AI model '…' is not installed".
5. runtime restarted: the next call succeeds again.
"""

import json
import os
import subprocess
import sys
import threading
import time
import urllib.request

PORT = 11535
BASE = f"http://127.0.0.1:{PORT}"


def wait_up(timeout: float = 30) -> bool:
    started = time.time()
    while time.time() - started < timeout:
        try:
            urllib.request.urlopen(f"{BASE}/api/version", timeout=1)
            return True
        except Exception:
            time.sleep(0.5)
    return False


def start_server() -> subprocess.Popen:
    env = {**os.environ, "OLLAMA_HOST": f"127.0.0.1:{PORT}"}
    process = subprocess.Popen(["ollama", "serve"], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    if not wait_up():
        process.kill()
        raise SystemExit("second Ollama did not start")
    return process


def external_sockets(pids: list[int]) -> list[str]:
    out = subprocess.run(
        ["lsof", "-nP", "-a", "-iTCP", "-p", ",".join(str(pid) for pid in pids)],
        capture_output=True, text=True,
    ).stdout
    bad = []
    for line in out.splitlines()[1:]:
        name = line.split()[-2] if line.split()[-1].startswith("(") else line.split()[-1]
        if "127.0.0.1" not in name and "[::1]" not in name and "localhost" not in name and "*:" not in name:
            bad.append(name)
    return bad


def main() -> int:
    for key in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "http_proxy", "https_proxy", "all_proxy"):
        os.environ[key] = "http://127.0.0.1:9"
    os.environ["NO_PROXY"] = os.environ["no_proxy"] = "127.0.0.1,localhost,::1"
    os.environ["AI_LOCAL_BASE_URL"] = BASE

    from app.ai.exceptions import AIConfigurationError, AIProviderUnavailableError
    from app.ai.prompts.supervisor_plan_v1 import AvailableAgent, build_system_prompt, build_user_prompt
    from app.ai.providers.ollama import OllamaProvider
    from app.core.config import get_settings
    from app.schemas.supervisor import SupervisorPlanProposal

    settings = get_settings()
    agents = [AvailableAgent(id="marketing", name="Marketing", description="Campaigns")]

    def provider(model: str | None = None) -> OllamaProvider:
        return OllamaProvider(
            base_url=BASE, model=model or settings.ai_local_model, timeout_seconds=180,
            max_retries=0, structured_mode=settings.ai_local_structured_mode,
            think=settings.ai_local_think, keep_alive="2m", num_ctx=settings.ai_local_num_ctx,
        )

    def plan(model: str | None = None):
        return provider(model).generate_structured(
            system_prompt=build_system_prompt(agents, max_tasks=2),
            user_prompt=build_user_prompt("Prepara uma publicação curta sobre o horário de Natal da loja."),
            response_model=SupervisorPlanProposal,
        )

    results: dict[str, object] = {}
    server = start_server()
    try:
        # 1 + 2: offline call while sampling sockets.
        sockets: list[str] = []
        stop = threading.Event()

        def sample() -> None:
            ollama_pids = [int(p) for p in subprocess.run(["pgrep", "-f", f"OLLAMA_HOST=127.0.0.1:{PORT}|ollama runner"], capture_output=True, text=True).stdout.split()] + [server.pid]
            while not stop.is_set():
                sockets.extend(external_sockets([os.getpid(), *ollama_pids]))
                time.sleep(1)

        sampler = threading.Thread(target=sample)
        sampler.start()
        started = time.time()
        result = plan()
        stop.set()
        sampler.join()
        results["offline_call"] = {"ok": True, "tasks": len(result.data.tasks), "seconds": round(time.time() - started, 1)}
        results["external_sockets_seen"] = sorted(set(sockets))

        # 3: runtime stopped.
        server.terminate()
        server.wait(timeout=20)
        started = time.time()
        try:
            plan()
            results["runtime_stopped"] = {"ok": False, "detail": "call unexpectedly succeeded"}
        except AIProviderUnavailableError as error:
            results["runtime_stopped"] = {"ok": True, "error": str(error), "seconds": round(time.time() - started, 2)}

        # 5: restart (and 4: missing model, needs a running server).
        server = start_server()
        try:
            plan("kiko-missing-model:latest")
            results["model_missing"] = {"ok": False}
        except AIConfigurationError as error:
            results["model_missing"] = {"ok": True, "error": str(error)}
        started = time.time()
        result = plan()
        results["after_restart"] = {"ok": True, "tasks": len(result.data.tasks), "seconds": round(time.time() - started, 1)}
    finally:
        server.terminate()
        try:
            server.wait(timeout=20)
        except Exception:
            server.kill()
    print(json.dumps(results, indent=2, ensure_ascii=False))
    ok = (
        results["offline_call"]["ok"]
        and not results["external_sockets_seen"]
        and results["runtime_stopped"]["ok"]
        and results["model_missing"]["ok"]
        and results["after_restart"]["ok"]
    )
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
