"""Explainable timeline: one chronological view of what Kiko did and why — suggestions and
their decisions, autonomous actions, approvals, executed tools and their verification,
hand-offs between agents and platform events."""

from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.autonomy.common import Actor
from app.autonomy.service import AGENT_NAMES
from app.core.time import utc_now
from app.models.approval_request import ApprovalRequest
from app.models.autonomy import ActionVerification, AgentHandoff, Suggestion
from app.models.command import Command
from app.models.ecosystem import PlatformEvent
from app.models.plan import Plan
from app.models.task import Task
from app.models.task_execution import TaskExecution

SUGGESTION_STATUS = {
    "pending": "à espera de decisão",
    "accepted": "aceite",
    "dismissed": "dispensada",
    "auto_executed": "executada sozinho (confiança)",
    "expired": "expirou",
    "failed": "falhou",
}


def _aware(moment: object) -> datetime:
    if not isinstance(moment, datetime):
        return datetime.min.replace(tzinfo=UTC)
    return moment if moment.tzinfo else moment.replace(tzinfo=UTC)


def _value(item: object) -> str:
    return str(getattr(item, "value", item))


# The timeline is read by people: status words in European Portuguese.
STATUS_PT = {
    "pending": "pendente",
    "approved": "aprovada",
    "rejected": "recusada",
    "expired": "expirou",
    "cancelled": "cancelada",
    "queued": "na fila",
    "running": "em curso",
    "succeeded": "concluída",
    "completed": "concluída",
    "failed": "falhou",
    "verified": "confirmada",
    "skipped": "não verificada",
    "green": "baixo",
    "yellow": "médio",
    "red": "alto",
}


def _pt(item: object) -> str:
    value = _value(item)
    return STATUS_PT.get(value, value)


class TimelineService:
    def __init__(self, session: Session) -> None:
        self.session = session

    def entries(self, actor: Actor, days: int = 7, limit: int = 200) -> list[dict[str, object]]:
        since: datetime = utc_now() - timedelta(days=max(1, min(days, 90)))
        ws = actor.workspace_id
        items: list[dict[str, object]] = []

        for s in self.session.scalars(
            select(Suggestion).where(Suggestion.workspace_id == ws, Suggestion.created_at >= since)
        ):
            items.append(
                {
                    "at": s.created_at,
                    "kind": "auto" if s.status == "auto_executed" else "suggestion",
                    "title": s.title,
                    "why": s.rationale,
                    "outcome": SUGGESTION_STATUS.get(s.status, s.status)
                    + (f" — «{s.decision_note}»" if s.decision_note else ""),
                    "href": s.href,
                }
            )
        for h in self.session.scalars(
            select(AgentHandoff).where(
                AgentHandoff.workspace_id == ws, AgentHandoff.created_at >= since
            )
        ):
            items.append(
                {
                    "at": h.created_at,
                    "kind": "handoff",
                    "title": (
                        f"{AGENT_NAMES.get(h.source_agent, h.source_agent)} → "
                        f"{AGENT_NAMES.get(h.target_agent, h.target_agent)}"
                    ),
                    "why": h.summary,
                    "outcome": "pedido criado" if h.command_id else "registado",
                    "href": f"/dashboard/commands/{h.command_id}" if h.command_id else None,
                }
            )
        task_scope = (
            select(Task.id)
            .join(Plan, Plan.id == Task.plan_id)
            .join(Command, Command.id == Plan.command_id)
            .where(Command.workspace_id == ws)
        )
        for a in self.session.scalars(
            select(ApprovalRequest).where(
                ApprovalRequest.task_id.in_(task_scope), ApprovalRequest.requested_at >= since
            )
        ):
            items.append(
                {
                    "at": a.requested_at,
                    "kind": "approval",
                    "title": a.title,
                    "why": a.description[:600],
                    "outcome": f"{_pt(a.status)} · risco {_pt(a.risk_level)}"
                    + (f" — «{a.decision_reason}»" if a.decision_reason else ""),
                    "href": "/dashboard/approvals",
                }
            )
        verifications = {
            v.execution_id: v
            for v in self.session.scalars(
                select(ActionVerification).where(ActionVerification.created_at >= since)
            )
        }
        for e in self.session.scalars(
            select(TaskExecution).where(
                TaskExecution.task_id.in_(task_scope), TaskExecution.created_at >= since
            )
        ):
            check = verifications.get(e.id)
            items.append(
                {
                    "at": e.completed_at or e.created_at,
                    "kind": "execution",
                    "title": f"Ferramenta {e.tool_name}",
                    "why": e.error_message or "",
                    "outcome": _pt(e.status)
                    + (f" · verificação: {_pt(check.status)} — {check.detail}" if check else ""),
                    "href": None,
                }
            )
        for ev in self.session.scalars(
            select(PlatformEvent).where(
                PlatformEvent.workspace_id == ws, PlatformEvent.occurred_at >= since
            )
        ):
            items.append(
                {
                    "at": ev.occurred_at,
                    "kind": "event",
                    "title": ev.summary or ev.event_type,
                    "why": f"Evento {ev.event_type} ({ev.source})",
                    "outcome": "",
                    "href": None,
                }
            )
        items.sort(key=lambda item: _aware(item["at"]), reverse=True)
        return items[:limit]
