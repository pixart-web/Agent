"""Celery side of the Marketing Autopilot: AI jobs run on the `ai` queue with the local model."""

import logging
from uuid import UUID

from app.autopilot.service import AutopilotError, AutopilotService
from app.db.session import SessionLocal
from app.execution.celery_app import celery_app
from app.services.supervisor_tasks import model_budget_seconds, worker_provider

logger = logging.getLogger(__name__)


def run_job(job_id: str) -> None:
    with SessionLocal() as session:
        try:
            AutopilotService(session).run_job(UUID(job_id), worker_provider())
        except AutopilotError:
            logger.info("autopilot_job_skipped", extra={"job_id": job_id})


@celery_app.task(
    name="app.autopilot.tasks.run_autopilot_job",
    soft_time_limit=model_budget_seconds(1) + 60,
    time_limit=model_budget_seconds(1) + 90,
)
def run_autopilot_job(job_id: str) -> None:
    run_job(job_id)
