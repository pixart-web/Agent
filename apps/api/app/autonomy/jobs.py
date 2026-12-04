"""Background AI jobs added by the autonomy and business modules. They reuse the Autopilot job
table, Celery task (`ai` queue) and the web's job polling."""

from collections.abc import Callable

from sqlalchemy.orm import Session

from app.ai.base import LLMProvider
from app.models.autopilot import AutopilotJob

JobHandler = Callable[[Session, AutopilotJob, LLMProvider], dict[str, object]]


def _goal_planning(session, job, provider):
    from app.autonomy.service import AutonomyService  # noqa: PLC0415

    return AutonomyService(session).run_goal_planning(job, provider)


def _goal_review(session, job, provider):
    from app.autonomy.service import AutonomyService  # noqa: PLC0415

    return AutonomyService(session).run_goal_review(job, provider)


def _ticket_reply(session, job, provider):
    from app.business.support import SupportService  # noqa: PLC0415

    return SupportService(session).run_suggestion(job, provider)


def _project_report(session, job, provider):
    from app.business.projects import ProjectsService  # noqa: PLC0415

    return ProjectsService(session).run_ai_report(job, provider)


def _meeting_minutes(session, job, provider):
    from app.connectors.meetings import MeetingService  # noqa: PLC0415

    return MeetingService(session).run_minutes(job, provider)


def _document_ocr(session, job, provider):
    from app.ecosystem.ocr import run_ocr  # noqa: PLC0415

    return run_ocr(session, job)


JOB_HANDLERS: dict[str, JobHandler] = {
    "goal_planning": _goal_planning,
    "goal_review": _goal_review,
    "ticket_reply": _ticket_reply,
    "project_report": _project_report,
    "meeting_minutes": _meeting_minutes,
    "document_ocr": _document_ocr,
}
