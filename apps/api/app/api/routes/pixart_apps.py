from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from sqlalchemy.orm import Session

from app.api.dependencies.auth import get_current_active_user, get_current_superuser
from app.api.dependencies.origin import require_allowed_origin
from app.db.session import get_db
from app.models.user import User
from app.pixart_apps.connections import (
    ConnectionError_,
    ConnectionNotFoundError,
    ConnectionPermissionError,
    EventRejectedError,
    PixartConnectionService,
)
from app.pixart_apps.schemas import (
    PixartApplicationCreate,
    PixartApplicationRead,
    PixartApplicationUpdate,
    PixartConnectionCreate,
    PixartConnectionRead,
    PixartConnectionRotate,
    PixartConnectionSecret,
)
from app.pixart_apps.service import (
    HealthChecksDisabledError,
    PixartAppConflictError,
    PixartAppContractError,
    PixartAppService,
    UnsafeHealthTargetError,
)

router = APIRouter(tags=["pixart-apps"])


@router.get("/pixart-apps", response_model=list[PixartApplicationRead])
def list_pixart_apps(
    _user: Annotated[User, Depends(get_current_active_user)],
    db: Annotated[Session, Depends(get_db)],
) -> list[PixartApplicationRead]:
    return [PixartApplicationRead.model_validate(app) for app in PixartAppService(db).list()]


@router.post(
    "/platform-admin/pixart-apps",
    response_model=PixartApplicationRead,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(require_allowed_origin)],
)
def register_pixart_app(
    data: PixartApplicationCreate,
    user: Annotated[User, Depends(get_current_superuser)],
    db: Annotated[Session, Depends(get_db)],
) -> PixartApplicationRead:
    try:
        app = PixartAppService(db).create(data, user.id)
    except PixartAppConflictError as error:
        raise HTTPException(
            status.HTTP_409_CONFLICT, detail="A Pixart product with this key already exists"
        ) from error
    return PixartApplicationRead.model_validate(app)


@router.patch(
    "/platform-admin/pixart-apps/{app_id}",
    response_model=PixartApplicationRead,
    dependencies=[Depends(require_allowed_origin)],
)
def update_pixart_app(
    app_id: UUID,
    data: PixartApplicationUpdate,
    user: Annotated[User, Depends(get_current_superuser)],
    db: Annotated[Session, Depends(get_db)],
) -> PixartApplicationRead:
    try:
        app = PixartAppService(db).update(app_id, data, user.id)
    except LookupError as error:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="Pixart product not found") from error
    except PixartAppContractError as error:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            detail="Record the API address, version and documentation before marking it available",
        ) from error
    return PixartApplicationRead.model_validate(app)


@router.post(
    "/platform-admin/pixart-apps/{app_id}/health",
    response_model=PixartApplicationRead,
    dependencies=[Depends(require_allowed_origin)],
)
def check_pixart_app_health(
    app_id: UUID,
    user: Annotated[User, Depends(get_current_superuser)],
    db: Annotated[Session, Depends(get_db)],
) -> PixartApplicationRead:
    try:
        app = PixartAppService(db).check_health(app_id, user.id)
    except LookupError as error:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="Pixart product not found") from error
    except HealthChecksDisabledError as error:
        raise HTTPException(
            status.HTTP_409_CONFLICT, detail="Health checks of Pixart products are disabled"
        ) from error
    except UnsafeHealthTargetError as error:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail=str(error)) from error
    return PixartApplicationRead.model_validate(app)


def _connection_error(error: Exception) -> HTTPException:
    if isinstance(error, ConnectionNotFoundError):
        return HTTPException(status.HTTP_404_NOT_FOUND, detail="Resource not found")
    if isinstance(error, ConnectionPermissionError):
        return HTTPException(status.HTTP_403_FORBIDDEN, detail=str(error))
    return HTTPException(status.HTTP_409_CONFLICT, detail=str(error))


def _secret(connection_id: UUID, secret: str) -> PixartConnectionSecret:
    return PixartConnectionSecret(
        connection_id=connection_id,
        webhook_url_path=f"/api/v1/pixart-events/{connection_id}",
        webhook_secret=secret,
    )


@router.get("/pixart-apps/connections", response_model=list[PixartConnectionRead])
def list_connections(
    user: Annotated[User, Depends(get_current_active_user)],
    db: Annotated[Session, Depends(get_db)],
) -> list[PixartConnectionRead]:
    try:
        return [
            PixartConnectionRead(**row)
            for row in PixartConnectionService(db).list_for_workspace(user)
        ]
    except ConnectionError_ as error:
        raise _connection_error(error) from error


@router.post(
    "/pixart-apps/{app_id}/connections",
    response_model=PixartConnectionSecret,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(require_allowed_origin)],
)
def create_connection(
    app_id: UUID,
    data: PixartConnectionCreate,
    user: Annotated[User, Depends(get_current_active_user)],
    db: Annotated[Session, Depends(get_db)],
) -> PixartConnectionSecret:
    try:
        created = PixartConnectionService(db).create(
            user, app_id, data.credential, data.scopes, data.external_ref
        )
    except ConnectionError_ as error:
        raise _connection_error(error) from error
    return _secret(created.connection.id, created.webhook_secret)


@router.post(
    "/pixart-apps/connections/{connection_id}/check",
    response_model=list[PixartConnectionRead],
    dependencies=[Depends(require_allowed_origin)],
)
def check_connection(
    connection_id: UUID,
    user: Annotated[User, Depends(get_current_active_user)],
    db: Annotated[Session, Depends(get_db)],
) -> list[PixartConnectionRead]:
    service = PixartConnectionService(db)
    try:
        service.check(user, connection_id)
        return [PixartConnectionRead(**row) for row in service.list_for_workspace(user)]
    except ConnectionError_ as error:
        raise _connection_error(error) from error


@router.post(
    "/pixart-apps/connections/{connection_id}/rotate",
    response_model=PixartConnectionSecret,
    dependencies=[Depends(require_allowed_origin)],
)
def rotate_connection(
    connection_id: UUID,
    data: PixartConnectionRotate,
    user: Annotated[User, Depends(get_current_active_user)],
    db: Annotated[Session, Depends(get_db)],
) -> PixartConnectionSecret:
    try:
        connection, secret = PixartConnectionService(db).rotate(
            user, connection_id, data.credential
        )
    except ConnectionError_ as error:
        raise _connection_error(error) from error
    return _secret(connection.id, secret)


@router.delete(
    "/pixart-apps/connections/{connection_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    dependencies=[Depends(require_allowed_origin)],
)
def delete_connection(
    connection_id: UUID,
    user: Annotated[User, Depends(get_current_active_user)],
    db: Annotated[Session, Depends(get_db)],
) -> Response:
    try:
        PixartConnectionService(db).delete(user, connection_id)
    except ConnectionError_ as error:
        raise _connection_error(error) from error
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/pixart-events/{connection_id}", status_code=status.HTTP_202_ACCEPTED)
async def receive_pixart_event(
    connection_id: UUID,
    request: Request,
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, bool]:
    """Product → Kiko events. Authenticated by the per-connection HMAC signature, not by a
    user session."""
    body = await request.body()
    try:
        stored = PixartConnectionService(db).receive_event(
            connection_id,
            request.headers.get("X-Pixart-Timestamp"),
            request.headers.get("X-Pixart-Signature"),
            body,
        )
    except EventRejectedError as error:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, detail=str(error)) from error
    except ConnectionError_ as error:
        raise _connection_error(error) from error
    return {"stored": stored, "duplicate": not stored}


@router.post("/pixart-embedded/{connection_id}/requests", status_code=status.HTTP_202_ACCEPTED)
async def embedded_request(
    connection_id: UUID,
    request: Request,
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, object]:
    """Kiko Embedded: a connected Pixart product asks Kiko to do something. Signed like
    events (X-Pixart-Timestamp, X-Pixart-Signature); idempotent on `request_id`."""
    body = await request.body()
    try:
        item, created = PixartConnectionService(db).embedded_request(
            connection_id,
            request.headers.get("X-Pixart-Timestamp"),
            request.headers.get("X-Pixart-Signature"),
            body,
        )
    except EventRejectedError as error:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, detail=str(error)) from error
    except ConnectionError_ as error:
        raise _connection_error(error) from error
    return {
        "request_id": item.request_id,
        "command_id": str(item.command_id) if item.command_id else None,
        "duplicate": not created,
    }


@router.get("/pixart-embedded/{connection_id}/requests/{request_id}")
def embedded_request_status(
    connection_id: UUID,
    request_id: str,
    request: Request,
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, object]:
    """Status of an embedded request. The signature covers the request id as the body."""
    try:
        return PixartConnectionService(db).embedded_status(
            connection_id,
            request_id[:128],
            request.headers.get("X-Pixart-Timestamp"),
            request.headers.get("X-Pixart-Signature"),
        )
    except EventRejectedError as error:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, detail=str(error)) from error
