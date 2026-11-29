from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Response
from sqlalchemy.orm import Session

from app.api.dependencies.auth import get_current_superuser
from app.api.dependencies.origin import require_allowed_origin
from app.db.session import get_db
from app.models.user import User
from app.platform_admin.schemas import (
    PlatformOverview,
    PlatformUser,
    PlatformUserList,
    PlatformWorkspace,
    PlatformWorkspaceList,
    UserStatusUpdate,
    WorkspaceStatusUpdate,
)
from app.platform_admin.service import PlatformAdminService

router = APIRouter(prefix="/platform-admin", tags=["platform-admin"])


@router.get("/overview", response_model=PlatformOverview)
def overview(
    _user: Annotated[User, Depends(get_current_superuser)],
    db: Annotated[Session, Depends(get_db)],
) -> PlatformOverview:
    return PlatformAdminService(db).overview()


@router.get("/workspaces", response_model=PlatformWorkspaceList)
def workspaces(
    _user: Annotated[User, Depends(get_current_superuser)],
    db: Annotated[Session, Depends(get_db)],
) -> PlatformWorkspaceList:
    return PlatformAdminService(db).list_workspaces()


@router.patch(
    "/workspaces/{workspace_id}",
    response_model=PlatformWorkspace,
    dependencies=[Depends(require_allowed_origin)],
)
def update_workspace(
    workspace_id: UUID,
    value: WorkspaceStatusUpdate,
    user: Annotated[User, Depends(get_current_superuser)],
    db: Annotated[Session, Depends(get_db)],
) -> PlatformWorkspace:
    try:
        return PlatformAdminService(db).update_workspace_status(workspace_id, value.status, user.id)
    except LookupError as error:
        raise HTTPException(status_code=404, detail="Workspace not found") from error


@router.get("/users", response_model=PlatformUserList)
def users(
    _user: Annotated[User, Depends(get_current_superuser)],
    db: Annotated[Session, Depends(get_db)],
) -> PlatformUserList:
    return PlatformAdminService(db).list_users()


@router.patch(
    "/users/{user_id}",
    response_model=PlatformUser,
    dependencies=[Depends(require_allowed_origin)],
)
def update_user(
    user_id: UUID,
    value: UserStatusUpdate,
    user: Annotated[User, Depends(get_current_superuser)],
    db: Annotated[Session, Depends(get_db)],
) -> PlatformUser:
    try:
        return PlatformAdminService(db).update_user_status(user_id, value.is_active, user.id)
    except LookupError as error:
        raise HTTPException(status_code=404, detail="User not found") from error
    except ValueError as error:
        raise HTTPException(status_code=409, detail=str(error)) from error


@router.post(
    "/users/{user_id}/mfa-reset",
    status_code=204,
    dependencies=[Depends(require_allowed_origin)],
)
def reset_user_mfa(
    user_id: UUID,
    user: Annotated[User, Depends(get_current_superuser)],
    db: Annotated[Session, Depends(get_db)],
) -> Response:
    """Account recovery after the owner verified the person's identity out of band."""
    from app.core.time import utc_now
    from app.repositories.refresh_token_repository import RefreshTokenRepository
    from app.workspaces.security_service import clear_user_mfa, record_audit

    if user_id == user.id:
        raise HTTPException(
            status_code=409, detail="Use your own recovery codes to recover your account"
        )
    target = db.get(User, user_id)
    if target is None:
        raise HTTPException(status_code=404, detail="User not found")
    if not target.mfa_enabled:
        raise HTTPException(
            status_code=409, detail="This user does not use two-factor authentication"
        )
    clear_user_mfa(target)
    RefreshTokenRepository(db).revoke_all_for_user(target.id, utc_now())
    record_audit(db, user.id, "auth.mfa_reset_by_platform_admin", "user", target.id, {})
    db.commit()
    return Response(status_code=204)
