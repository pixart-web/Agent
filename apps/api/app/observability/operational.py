"""Operational gauges for /metrics, collected at scrape time (cached 15 s, each probe guarded
by a short timeout so a slow dependency cannot hang the scrape).

Only counts, states and durations are exported: no prompts, documents, names, emails or ids.
"""

import json
import shutil
import threading
import time
from datetime import timedelta
from pathlib import Path

import httpx
from sqlalchemy import func, select, text

from app.core.config import get_settings
from app.core.time import utc_now
from app.db.health import database_is_healthy, redis_is_healthy
from app.db.session import SessionLocal
from app.models.agent_run import AgentRun
from app.models.audit_log import AuditLog
from app.models.outbox_event import OutboxEvent
from app.models.supervisor_run import SupervisorRun
from app.models.task_execution import TaskExecution

CACHE_SECONDS = 15.0
SECURITY_EVENTS = (
    "workspace.mfa_policy_changed",
    "workspace.member_mfa_reset",
    "auth.mfa_disabled",
    "auth.mfa_recovery_code_used",
    "auth.mfa_reset_by_platform_admin",
    "pixart.connection_created",
    "pixart.connection_rotated",
    "pixart.connection_deleted",
    "platform.workspace_status_changed",
    "platform.user_status_changed",
)

_cache: dict[str, object] = {"at": 0.0, "lines": []}
_lock = threading.Lock()


def _gauge(name: str, help_text: str, samples: list[tuple[str, float]]) -> list[str]:
    lines = [f"# HELP {name} {help_text}", f"# TYPE {name} gauge"]
    for labels, value in samples:
        lines.append(f"{name}{{{labels}}} {value}" if labels else f"{name} {value}")
    return lines


def _safe(probe, default):
    try:
        return probe()
    except Exception:
        return default


def _ai_runtime() -> tuple[float, list[tuple[str, float]]]:
    settings = get_settings()
    if settings.ai_provider != "ollama":
        return 0.0, []
    base = settings.ai_local_base_url.rstrip("/")
    with httpx.Client(timeout=1.5) as client:
        client.get(f"{base}/api/version").raise_for_status()
        loaded = client.get(f"{base}/api/ps").json().get("models", [])
    memory = [
        (f'model="{item.get("name", "")}"', float(item.get("size", 0)))
        for item in loaded
        if item.get("name") == settings.ai_local_model
    ]
    return 1.0, memory


def _queue_lengths() -> list[tuple[str, float]]:
    import redis

    client = redis.Redis.from_url(get_settings().redis_url, socket_timeout=1)
    return [(f'queue="{name}"', float(client.llen(name))) for name in ("celery", "ai")]


def _database_gauges() -> list[str]:
    since = utc_now() - timedelta(hours=24)
    hour = utc_now() - timedelta(hours=1)
    with SessionLocal() as db:
        db.execute(
            text("SET LOCAL statement_timeout = 2000")
        ) if db.bind.dialect.name == "postgresql" else None
        outbox = dict(
            db.execute(select(OutboxEvent.status, func.count()).group_by(OutboxEvent.status)).all()
        )
        executions = dict(
            db.execute(
                select(TaskExecution.status, func.count())
                .where(TaskExecution.created_at >= since)
                .group_by(TaskExecution.status)
            ).all()
        )
        agent_running = db.scalar(
            select(func.count()).select_from(AgentRun).where(AgentRun.status == "running")
        )
        supervisor_running = db.scalar(
            select(func.count()).select_from(SupervisorRun).where(SupervisorRun.status == "running")
        )
        latencies = [
            value
            for value in db.scalars(
                select(SupervisorRun.latency_ms).where(
                    SupervisorRun.created_at >= hour, SupervisorRun.latency_ms.is_not(None)
                )
            )
        ] + [
            value
            for value in db.scalars(
                select(AgentRun.latency_ms).where(
                    AgentRun.created_at >= hour, AgentRun.latency_ms.is_not(None)
                )
            )
        ]
        failed_ai = db.scalar(
            select(func.count())
            .select_from(AgentRun)
            .where(AgentRun.created_at >= since, AgentRun.status == "failed")
        )
        security = dict(
            db.execute(
                select(AuditLog.event_type, func.count())
                .where(AuditLog.created_at >= since, AuditLog.event_type.in_(SECURITY_EVENTS))
                .group_by(AuditLog.event_type)
            ).all()
        )
    lines: list[str] = []
    lines += _gauge(
        "kiko_outbox_events",
        "Outbox events by status.",
        [(f'status="{getattr(k, "value", k)}"', float(v)) for k, v in outbox.items()],
    )
    lines += _gauge(
        "kiko_task_executions_24h",
        "Tool executions created in the last 24 h by status.",
        [(f'status="{getattr(k, "value", k)}"', float(v)) for k, v in executions.items()],
    )
    lines += _gauge(
        "kiko_ai_runs_running",
        "AI runs currently running.",
        [
            ('kind="agent"', float(agent_running or 0)),
            ('kind="supervisor"', float(supervisor_running or 0)),
        ],
    )
    lines += _gauge(
        "kiko_ai_runs_failed_24h",
        "Agent runs failed in the last 24 h.",
        [("", float(failed_ai or 0))],
    )
    if latencies:
        ordered = sorted(latencies)
        p95 = ordered[min(len(ordered) - 1, int(0.95 * (len(ordered) - 1) + 0.5))]
        lines += _gauge(
            "kiko_ai_inference_latency_seconds_1h",
            "AI run latency over the last hour.",
            [
                ('quantile="0.5"', ordered[len(ordered) // 2] / 1000),
                ('quantile="0.95"', p95 / 1000),
            ],
        )
    lines += _gauge(
        "kiko_security_events_24h",
        "Security-relevant audit events in the last 24 h.",
        [(f'type="{k}"', float(v)) for k, v in security.items()],
    )
    return lines


def _backup_status() -> list[str]:
    path = get_settings().backup_status_file
    if not path or not Path(path).is_file():
        return []
    status = json.loads(Path(path).read_text())
    return _gauge(
        "kiko_backup_last_success_timestamp_seconds",
        "Unix time of the last successful backup.",
        [("", float(status["completed_at"]))],
    ) + _gauge(
        "kiko_backup_last_size_bytes", "Size of the last backup.", [("", float(status["size"]))]
    )


def collect() -> list[str]:
    with _lock:
        if time.monotonic() - float(_cache["at"]) < CACHE_SECONDS:
            return list(_cache["lines"])  # type: ignore[arg-type]
    lines: list[str] = []
    lines += _gauge(
        "kiko_database_up",
        "PostgreSQL reachable.",
        [("", 1.0 if _safe(database_is_healthy, False) else 0.0)],
    )
    lines += _gauge(
        "kiko_redis_up", "Redis reachable.", [("", 1.0 if _safe(redis_is_healthy, False) else 0.0)]
    )
    ai_up, memory = _safe(_ai_runtime, (0.0, []))
    lines += _gauge("kiko_ai_runtime_up", "Local AI runtime reachable.", [("", ai_up)])
    lines += _gauge("kiko_ai_model_memory_bytes", "Memory used by the loaded Kiko model.", memory)
    lines += _gauge("kiko_queue_length", "Celery queue length.", _safe(_queue_lengths, []))
    lines += _safe(_database_gauges, [])
    lines += _safe(_backup_status, [])
    usage = _safe(lambda: shutil.disk_usage("/"), None)
    if usage is not None:
        lines += _gauge(
            "kiko_disk_free_ratio",
            "Free fraction of the root filesystem.",
            [("", usage.free / usage.total)],
        )
    with _lock:
        _cache["at"] = time.monotonic()
        _cache["lines"] = lines
    return lines
