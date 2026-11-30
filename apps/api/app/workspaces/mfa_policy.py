"""Workspace two-factor policy: compliance status and backend enforcement.

When a workspace requires two-factor authentication, a member without it keeps working until
their grace period ends (counted from when the policy was switched on, or from when they joined,
whichever is later). After that, every API request made with that workspace active is refused,
except the ones needed to enrol, sign out or switch to another workspace. The check runs on
every request, so existing sessions are covered the moment the policy changes.
"""

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Literal
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.time import utc_now
from app.models.knowledge import Workspace, WorkspaceMember
from app.models.user import User

MFA_REQUIRED_DETAIL = "Two-factor authentication is required by this workspace"
MFA_REQUIRED_HEADER = "X-Kiko-MFA-Required"

ComplianceStatus = Literal["not_required", "compliant", "grace", "blocked"]

# Paths a non-compliant member can still use: their account (sign-in, enrolment, sessions,
# sign-out), the workspace security status, switching to another workspace and the list used
# by the workspace switcher.
_ALLOWED_PREFIXES = ("/api/v1/auth/",)
_ALLOWED_PATHS = frozenset(
    {
        "/api/v1/workspaces/switch",
        "/api/v1/workspaces/security/status",
        "/api/v1/workspaces/invitations/accept",
        "/api/v1/knowledge/workspaces",
        "/health",
        "/ready",
    }
)


def _as_utc(value: datetime) -> datetime:
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


@dataclass(frozen=True)
class MemberCompliance:
    status: ComplianceStatus
    deadline: datetime | None


def member_compliance(
    workspace: Workspace, member: WorkspaceMember, user: User, now: datetime | None = None
) -> MemberCompliance:
    if not workspace.mfa_required:
        return MemberCompliance("not_required", None)
    if user.mfa_enabled:
        return MemberCompliance("compliant", None)
    since = _as_utc(workspace.mfa_required_since or utc_now())
    joined = _as_utc(member.created_at)
    deadline = max(since, joined) + timedelta(days=workspace.mfa_grace_days)
    current = _as_utc(now or utc_now())
    return MemberCompliance("blocked" if current >= deadline else "grace", deadline)


def is_allowed_while_blocked(path: str) -> bool:
    normalized = path.rstrip("/") or "/"
    return normalized in _ALLOWED_PATHS or normalized.startswith(_ALLOWED_PREFIXES)


def blocking_compliance(db: Session, user: User) -> MemberCompliance | None:
    """The active workspace's verdict when it blocks this user, otherwise None."""
    if user.active_workspace_id is None or user.mfa_enabled:
        return None
    workspace = db.get(Workspace, user.active_workspace_id)
    if workspace is None or not workspace.mfa_required:
        return None
    member = db.scalar(
        select(WorkspaceMember).where(
            WorkspaceMember.workspace_id == workspace.id,
            WorkspaceMember.user_id == user.id,
        )
    )
    if member is None:
        return None
    verdict = member_compliance(workspace, member, user)
    return verdict if verdict.status == "blocked" else None


def workspaces_requiring_mfa(db: Session, user_id: UUID) -> list[Workspace]:
    return list(
        db.scalars(
            select(Workspace)
            .join(WorkspaceMember, WorkspaceMember.workspace_id == Workspace.id)
            .where(WorkspaceMember.user_id == user_id, Workspace.mfa_required.is_(True))
        )
    )
