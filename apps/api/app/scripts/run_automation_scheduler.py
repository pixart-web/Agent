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


def run_pass(service: AutomationService) -> None:
    run_once(service)
    maintain()
    try:
        autopilot()
    except Exception:  # one failing provider must not stop automations
        logger.exception("autopilot_pass_failed")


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
