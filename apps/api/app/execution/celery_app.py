from celery import Celery
from celery.signals import after_setup_logger, after_setup_task_logger

from app.core.config import get_settings

settings = get_settings()
celery_app = Celery(
    "kiko-execution",
    broker=settings.celery_broker_url,
    backend=settings.celery_result_backend or None,
)
celery_app.conf.update(
    imports=(
        "app.execution.tasks",
        "app.automations.tasks",
        "app.services.supervisor_tasks",
        "app.services.agent_run_tasks",
        "app.autopilot.tasks",
    ),
    task_acks_late=True,
    task_reject_on_worker_lost=True,
    worker_prefetch_multiplier=1,
    task_ignore_result=True,
    broker_connection_retry_on_startup=True,
    task_routes={
        "app.services.supervisor_tasks.complete_supervisor_run": {"queue": settings.ai_task_queue},
        "app.services.agent_run_tasks.complete_agent_run": {"queue": settings.ai_task_queue},
        "app.autopilot.tasks.run_autopilot_job": {"queue": settings.ai_task_queue},
    },
)


@after_setup_logger.connect
@after_setup_task_logger.connect
def _redact_worker_logs(logger, **_kwargs) -> None:
    from app.observability.redaction import RedactingFilter

    for handler in logger.handlers:
        handler.addFilter(RedactingFilter())
