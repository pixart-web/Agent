"""Workspace security: two-factor policy, compliance, member recovery and security events."""

from uuid import UUID, uuid4

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session, aliased

from app.core.time import utc_now
from app.models.audit_log import AuditLog
from app.models.knowledge import Workspace, WorkspaceMember
from app.models.user import User
from app.models.workflow_enums import ActorType
from app.repositories.refresh_token_repository import RefreshTokenRepository
from app.workspaces.errors import (
    WorkspaceConflictError,
    WorkspaceNotFoundError,
    WorkspacePermissionError,
)
from app.workspaces.mfa_policy import member_compliance
from app.workspaces.schemas import (
    MemberSecurityStatus,
    SecurityEvent,
    WorkspaceSecurityPolicyUpdate,
    WorkspaceSecurityRead,
)

MANAGE_ROLES = frozenset({"owner", "admin"})
WORKSPACE_EVENTS = (
    "workspace.mfa_policy_changed",
    "workspace.member_mfa_reset",
)
USER_EVENTS = (
    "auth.mfa_enabled",
    "auth.mfa_disabled",
    "auth.mfa_recovery_codes_regenerated",
    "auth.mfa_recovery_code_used",
    "auth.mfa_reset_by_platform_admin",
)


def clear_user_mfa(user: User) -> None:
    user.mfa_secret_encrypted = None
    user.mfa_pending_secret_encrypted = None
    user.mfa_enabled_at = None
    user.mfa_last_used_step = None
    user.mfa_recovery_code_hashes = None


def record_audit(
    db: Session,
    actor_id: UUID | None,
    event_type: str,
    resource_type: str,
    resource_id: UUID,
    details: dict[str, object],
) -> None:
    db.add(
        AuditLog(
            actor_type=ActorType.USER,
            actor_id=actor_id,
            event_type=event_type,
            resource_type=resource_type,
            resource_id=resource_id,
            metadata_payload=details,
            correlation_id=uuid4(),
        )
    )


class WorkspaceSecurityService:
    def __init__(self, db: Session) -> None:
        self.db = db

    def _active(self, user: User) -> tuple[Workspace, WorkspaceMember]:
        if user.active_workspace_id is None:
            raise WorkspaceNotFoundError
        workspace = self.db.get(Workspace, user.active_workspace_id)
        member = self.db.scalar(
            select(WorkspaceMember).where(
                WorkspaceMember.workspace_id == user.active_workspace_id,
                WorkspaceMember.user_id == user.id,
            )
        )
        if workspace is None or member is None:
            raise WorkspaceNotFoundError
        return workspace, member

    def status(self, user: User) -> WorkspaceSecurityRead:
        workspace, member = self._active(user)
        rows = self.db.execute(
            select(WorkspaceMember, User)
            .join(User, User.id == WorkspaceMember.user_id)
            .where(WorkspaceMember.workspace_id == workspace.id)
            .order_by(WorkspaceMember.created_at, WorkspaceMember.id)
        ).all()
        statuses = [
            (item, item_user, member_compliance(workspace, item, item_user))
            for item, item_user in rows
        ]
        mine = member_compliance(workspace, member, user)
        can_manage = member.role in MANAGE_ROLES
        return WorkspaceSecurityRead(
            workspace_id=workspace.id,
            workspace_name=workspace.name,
            mfa_required=workspace.mfa_required,
            mfa_grace_days=workspace.mfa_grace_days,
            mfa_required_since=workspace.mfa_required_since,
            my_status=mine.status,
            my_deadline=mine.deadline,
            can_manage=can_manage,
            compliant_members=sum(1 for _, item_user, _ in statuses if item_user.mfa_enabled),
            total_members=len(statuses),
            members=(
                [
                    MemberSecurityStatus(
                        member_id=item.id,
                        user_id=item_user.id,
                        email=item_user.email,
                        full_name=item_user.full_name,
                        role=item.role,
                        mfa_enabled=item_user.mfa_enabled,
                        status=verdict.status,
                        deadline=verdict.deadline,
                    )
                    for item, item_user, verdict in statuses
                ]
                if can_manage
                else None
            ),
        )

    def update_policy(
        self, user: User, value: WorkspaceSecurityPolicyUpdate
    ) -> WorkspaceSecurityRead:
        workspace, member = self._active(user)
        if member.role not in MANAGE_ROLES:
            raise WorkspacePermissionError("Insufficient workspace permission")
        # The administrator who requires two-factor must already use it, so the policy can
        # never lock out the person who switched it on.
        if value.mfa_required and not user.mfa_enabled:
            raise WorkspaceConflictError(
                "Enable two-factor authentication on your account before requiring it"
            )
        previous = {
            "mfa_required": workspace.mfa_required,
            "mfa_grace_days": workspace.mfa_grace_days,
        }
        if value.mfa_required and not workspace.mfa_required:
            workspace.mfa_required_since = utc_now()
        if not value.mfa_required:
            workspace.mfa_required_since = None
        workspace.mfa_required = value.mfa_required
        workspace.mfa_grace_days = value.mfa_grace_days
        record_audit(
            self.db,
            user.id,
            "workspace.mfa_policy_changed",
            "workspace",
            workspace.id,
            {"previous": previous, "value": value.model_dump()},
        )
        self.db.commit()
        return self.status(user)

    def reset_member_mfa(self, actor: User, workspace_id: UUID, member_id: UUID) -> None:
        actor_member = self.db.scalar(
            select(WorkspaceMember).where(
                WorkspaceMember.workspace_id == workspace_id,
                WorkspaceMember.user_id == actor.id,
            )
        )
        if actor_member is None:
            raise WorkspaceNotFoundError
        if actor_member.role not in MANAGE_ROLES:
            raise WorkspacePermissionError("Insufficient workspace permission")
        target = self.db.scalar(
            select(WorkspaceMember).where(
                WorkspaceMember.id == member_id, WorkspaceMember.workspace_id == workspace_id
            )
        )
        if target is None:
            raise WorkspaceNotFoundError
        if target.user_id == actor.id:
            raise WorkspaceConflictError("Use your own recovery codes to recover your account")
        if target.role == "owner" or (actor_member.role == "admin" and target.role == "admin"):
            raise WorkspacePermissionError("Owner authority is required")
        # Two-factor protects the whole account. An administrator of this workspace may not
        # weaken it for someone who administers another shared workspace; that recovery is
        # for a platform administrator. (A personal workspace with no other members is fine.
        # Any other workspace that requires two-factor keeps enforcing it after the reset.)
        others = aliased(WorkspaceMember)
        member_count = (
            select(func.count(others.id))
            .where(others.workspace_id == WorkspaceMember.workspace_id)
            .scalar_subquery()
        )
        shared_admin_elsewhere = self.db.scalar(
            select(WorkspaceMember.id)
            .where(
                WorkspaceMember.user_id == target.user_id,
                WorkspaceMember.workspace_id != workspace_id,
                WorkspaceMember.role.in_(MANAGE_ROLES),
                member_count > 1,
            )
            .limit(1)
        )
        if shared_admin_elsewhere is not None:
            raise WorkspaceConflictError(
                "This member administers another workspace; a platform administrator must "
                "reset their two-factor authentication"
            )
        target_user = self.db.get(User, target.user_id)
        if target_user is None or not target_user.mfa_enabled:
            raise WorkspaceConflictError("This member does not use two-factor authentication")
        clear_user_mfa(target_user)
        # Sessions opened with the old factor end now; the member signs in again and enrols.
        RefreshTokenRepository(self.db).revoke_all_for_user(target_user.id, utc_now())
        record_audit(
            self.db,
            actor.id,
            "workspace.member_mfa_reset",
            "workspace",
            workspace_id,
            {"target_user_id": str(target_user.id)},
        )
        self.db.commit()

    def events(self, user: User, limit: int = 50) -> list[SecurityEvent]:
        workspace, member = self._active(user)
        if member.role not in MANAGE_ROLES:
            raise WorkspacePermissionError("Insufficient workspace permission")
        member_ids = list(
            self.db.scalars(
                select(WorkspaceMember.user_id).where(WorkspaceMember.workspace_id == workspace.id)
            )
        )
        logs = list(
            self.db.scalars(
                select(AuditLog)
                .where(
                    or_(
                        (AuditLog.resource_id == workspace.id)
                        & AuditLog.event_type.in_(WORKSPACE_EVENTS),
                        (AuditLog.resource_type == "user")
                        & AuditLog.resource_id.in_(member_ids)
                        & AuditLog.event_type.in_(USER_EVENTS),
                    )
                )
                .order_by(AuditLog.created_at.desc())
                .limit(limit)
            )
        )
        user_ids = (
            {log.actor_id for log in logs if log.actor_id}
            | {
                UUID(str(log.metadata_payload.get("target_user_id")))
                for log in logs
                if log.metadata_payload.get("target_user_id")
            }
            | {log.resource_id for log in logs if log.resource_type == "user"}
        )
        emails = (
            dict(self.db.execute(select(User.id, User.email).where(User.id.in_(user_ids))).all())
            if user_ids
            else {}
        )
        result = []
        for log in logs:
            target_id = log.metadata_payload.get("target_user_id")
            target = (
                emails.get(UUID(str(target_id)))
                if target_id
                else emails.get(log.resource_id)
                if log.resource_type == "user"
                else None
            )
            details = {
                key: value for key, value in log.metadata_payload.items() if key != "target_user_id"
            }
            result.append(
                SecurityEvent(
                    id=log.id,
                    event_type=log.event_type,
                    actor_email=emails.get(log.actor_id) if log.actor_id else None,
                    target_email=target,
                    details=details,
                    created_at=log.created_at,
                )
            )
        return result
