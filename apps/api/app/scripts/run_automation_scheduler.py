"""Continuously runs scheduled automations when they fall due, and fails AI runs that a dead
worker abandoned (`app.services.run_maintenance`).

Each iteration calls `AutomationService.run_due_schedules`, which advances the next due time
under the automation lock and deduplicates runs, so several schedulers (or a manual
`run_due_automations`) can never create the same command twice.
"""

import logging

from app.automations.service import AutomationService
from app.core.config import get_settings
from app.db.session import SessionLocal
from app.scripts._loop import StopFlag, run_forever
from app.services.run_maintenance import fail_abandoned_runs

logger = logging.getLogger(__name__)


def run_once(service: AutomationService) -> int:
    runs = service.run_due_schedules()
    if runs:
        logger.info(
            "automation_schedules_processed",
            extra={
                "processed": len(runs),
                "completed": sum(item.status == "completed" for item in runs),
                "skipped": sum(item.status == "skipped" for item in runs),
            },
        )
    return len(runs)


def maintain() -> dict[str, int]:
    with SessionLocal() as session:
        return fail_abandoned_runs(session)


def autopilot() -> dict[str, int]:
    """Publish approved social posts that are due and refresh marketing metrics."""
    from app.autopilot.service import AutopilotService  # noqa: PLC0415

    with SessionLocal() as session:
        service = AutopilotService(session)
        stats = service.publish_due()
        stats["metrics"] = service.collect_metrics()
    if stats["published"] or stats["failed"]:
        logger.info("autopilot_publications_processed", extra=stats)
    return stats


_last_scan: dict[str, float] = {}


def _due(name: str, every_seconds: float) -> bool:
    import time  # noqa: PLC0415

    now = time.monotonic()
    if now - _last_scan.get(name, -1e12) < every_seconds:
        return False
    _last_scan[name] = now
    return True


def kiko(enqueue=None) -> dict[str, int]:
    """Kiko 0.7 background work: monitors, webhooks, WhatsApp approval alerts, proactive
    scan, goal reviews and the Monday project reports. Each part is isolated."""
    from datetime import date  # noqa: PLC0415

    from app.autonomy.proactive import ProactiveScanner  # noqa: PLC0415
    from app.autonomy.service import AutonomyService  # noqa: PLC0415
    from app.business.operations import OperationsService  # noqa: PLC0415
    from app.business.projects import ProjectsService  # noqa: PLC0415
    from app.connectors.whatsapp import WhatsAppService  # noqa: PLC0415
    from app.ecosystem.events import EventService  # noqa: PLC0415

    if enqueue is None:
        from app.api.routes.autopilot import enqueue_job as enqueue  # noqa: PLC0415

    stats: dict[str, int] = {}
    settings = get_settings()
    steps = [
        ("monitors", lambda s: OperationsService(s).run_due(), 0),
        ("webhooks", lambda s: EventService(s).deliver_due(), 0),
        ("whatsapp_alerts", lambda s: WhatsAppService(s).notify_pending_approvals(), 0),
        (
            "suggestions",
            lambda s: ProactiveScanner(s).scan_all()["suggestions"],
            settings.autonomy_scan_interval_minutes * 60,
        ),
        (
            "goal_reviews",
            lambda s: [enqueue(str(j.id)) for j in AutonomyService(s).due_reviews()].__len__(),
            3600,
        ),
        (
            "project_reports",
            lambda s: ProjectsService(s).weekly_reports() if date.today().weekday() == 0 else 0,
            6 * 3600,
        ),
    ]
    for name, step, every in steps:
        if every and not _due(name, every):
            continue
        try:
            with SessionLocal() as session:
                stats[name] = int(step(session) or 0)
        except Exception:  # noqa: BLE001 - one failing part must not stop the others
            logger.exception("kiko_pass_failed", extra={"part": name})
    if any(stats.values()):
        logger.info("kiko_pass", extra=stats)
    return stats


def run_pass(service: AutomationService) -> None:
    run_once(service)
    maintain()
    try:
        autopilot()
    except Exception:  # one failing provider must not stop automations
        logger.exception("autopilot_pass_failed")
    kiko()


def main() -> None:
    logging.basicConfig(level=logging.INFO)
    from app.observability.redaction import install as install_log_redaction

    install_log_redaction()
    settings = get_settings()
    stop = StopFlag().install()
    service = AutomationService()
    run_forever(
        lambda: run_pass(service),
        name="automation_scheduler",
        interval_seconds=settings.automation_scheduler_interval_seconds,
        should_stop=lambda: stop.stopping,
    )


if __name__ == "__main__":
    main()
