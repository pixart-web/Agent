"""Shared helpers: workspace actors, owners, Kiko-created commands and direct notifications."""

import logging
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.autopilot.service import (
    Actor,
    AutopilotConflict,
    AutopilotError,
    AutopilotForbidden,
    AutopilotNotFound,
)
from app.core.config import get_settings
from app.models.command import Command
from app.models.knowledge import WorkspaceMember
from app.models.notification import Notification
from app.models.user import User

logger = logging.getLogger(__name__)

__all__ = [
    "Actor",
    "AutopilotConflict",
    "AutopilotError",
    "AutopilotForbidden",
    "AutopilotNotFound",
    "actor_for",
    "create_command",
    "notify",
    "require_editor",
    "require_manager",
    "workspace_owner",
]


def actor_for(session: Session, user: User) -> Actor:
    if user.active_workspace_id is None:
        raise AutopilotError("An active workspace is required")
    role = session.scalar(
        select(WorkspaceMember.role).where(
            WorkspaceMember.workspace_id == user.active_workspace_id,
            WorkspaceMember.user_id == user.id,
        )
    )
    if role is None:
        raise AutopilotNotFound("Workspace was not found")
    return Actor(user.id, user.active_workspace_id, role)


def require_editor(actor: Actor) -> None:
    if actor.role == "viewer":
        raise AutopilotForbidden("Workspace edit permission is required")


def require_manager(actor: Actor) -> None:
    if not actor.manages:
        raise AutopilotForbidden("Only owners, admins and managers can do this")


def workspace_owner(session: Session, workspace_id: UUID) -> UUID | None:
    return session.scalar(
        select(WorkspaceMember.user_id)
        .where(WorkspaceMember.workspace_id == workspace_id, WorkspaceMember.role == "owner")
        .limit(1)
    )


def create_command(
    session: Session, workspace_id: UUID, user_id: UUID, text: str, *, plan: bool = True
) -> Command:
    """A command written by Kiko. It goes through the same planning, approvals and audit as
    one typed by a person. With AUTONOMY_AUTO_PLAN the Supervisor starts planning at once."""
    command = Command(user_id=user_id, workspace_id=workspace_id, input=text[:20_000])
    session.add(command)
    session.flush()
    if plan and get_settings().autonomy_auto_plan:
        try:
            from app.api.routes.supervisor import enqueue_supervisor_run  # noqa: PLC0415
            from app.services.supervisor_service import SupervisorService  # noqa: PLC0415
            from app.services.supervisor_tasks import worker_provider  # noqa: PLC0415

            session.commit()
            context = SupervisorService(session, worker_provider()).start(command.id, user_id, None)
            enqueue_supervisor_run(
                {**context.to_payload(), "command_id": str(command.id), "user_id": str(user_id)}
            )
        except Exception:  # planning can always be started by hand from the command
            logger.exception("autonomy_auto_plan_failed", extra={"command_id": str(command.id)})
    return command


def notify(
    session: Session,
    workspace_id: UUID,
    user_id: UUID,
    key: str,
    kind: str,
    title: str,
    body: str,
    href: str | None = None,
) -> None:
    """One in-app notification, at most once per key (the caller commits)."""
    exists = session.scalar(
        select(Notification.id).where(
            Notification.user_id == user_id, Notification.event_key == key[:255]
        )
    )
    if exists is None:
        session.add(
            Notification(
                workspace_id=workspace_id,
                user_id=user_id,
                event_key=key[:255],
                kind=kind,
                title=title[:255],
                body=body[:4_000],
                href=href,
            )
        )
        session.flush()
