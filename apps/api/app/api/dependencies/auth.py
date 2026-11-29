from typing import Annotated

from fastapi import Depends, HTTPException, Request, status
from fastapi.security import OAuth2PasswordBearer
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.db.session import get_db
from app.models.user import User
from app.repositories.user_repository import UserRepository
from app.security.access_tokens import AccessTokenError, decode_access_token
from app.workspaces.mfa_policy import (
    MFA_REQUIRED_DETAIL,
    MFA_REQUIRED_HEADER,
    blocking_compliance,
    is_allowed_while_blocked,
)

oauth2_scheme = OAuth2PasswordBearer(
    tokenUrl="/api/v1/auth/login",
    auto_error=False,
)


def _unauthorized() -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Authentication required",
        headers={"WWW-Authenticate": "Bearer"},
    )


def get_current_user(
    token: Annotated[str | None, Depends(oauth2_scheme)],
    db: Annotated[Session, Depends(get_db)],
) -> User:
    if token is None:
        raise _unauthorized()

    try:
        user_id = decode_access_token(token)
    except AccessTokenError as error:
        raise _unauthorized() from error

    user = UserRepository(db).get_by_id(user_id)
    if user is None:
        raise _unauthorized()
    return user


def get_current_active_user(
    request: Request,
    user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
) -> User:
    if not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Inactive user",
        )
    if get_settings().auth_require_email_verification and user.email_verified_at is None:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Email verification required",
        )
    # Workspace two-factor policy, enforced on every request (not only in the UI).
    if not is_allowed_while_blocked(request.url.path) and blocking_compliance(db, user):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=MFA_REQUIRED_DETAIL,
            headers={MFA_REQUIRED_HEADER: "1"},
        )
    return user


def get_current_superuser(
    user: Annotated[User, Depends(get_current_active_user)],
) -> User:
    if not user.is_superuser:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Insufficient permissions",
        )
    return user
