"""Public endpoints (no Kiko session): WhatsApp webhook (signed by Meta), the support widget
(origin-checked), the OpenID Connect endpoints used by Pixart apps and the Microsoft OAuth
callback (state-checked)."""

import json
from base64 import b64decode
from typing import Annotated
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, Form, Header, HTTPException, Query, Request, status
from fastapi.responses import JSONResponse, PlainTextResponse, RedirectResponse, Response
from pydantic import BaseModel, EmailStr, Field, ValidationError
from sqlalchemy.orm import Session

from app.autonomy.common import AutopilotError
from app.connectors.whatsapp import WhatsAppError, WhatsAppService, parse_body
from app.core.config import Settings, get_settings
from app.db.session import get_db
from app.ecosystem.sso import SsoError, SsoService, discovery, jwks
from app.ecosystem.widget import WIDGET_JS, WidgetService
from app.models.connectors import ConnectorAccount

router = APIRouter(tags=["public"])
DB = Annotated[Session, Depends(get_db)]
MAX_WEBHOOK_BYTES = 1_000_000


# --- WhatsApp -----------------------------------------------------------------------------


def _whatsapp_account(db: Session, account_id: UUID) -> ConnectorAccount:
    account = db.get(ConnectorAccount, account_id)
    if account is None or account.provider != "whatsapp" or account.mode != "live":
        raise HTTPException(status_code=404, detail="Not found")
    return account


@router.get("/hooks/whatsapp/{account_id}", response_class=PlainTextResponse)
def whatsapp_verify(
    account_id: UUID,
    db: DB,
    mode: Annotated[str | None, Query(alias="hub.mode")] = None,
    token: Annotated[str | None, Query(alias="hub.verify_token")] = None,
    challenge: Annotated[str | None, Query(alias="hub.challenge", max_length=200)] = None,
):
    account = _whatsapp_account(db, account_id)
    try:
        return WhatsAppService.verify_subscription(account, mode, token, challenge)
    except WhatsAppError as error:
        raise HTTPException(status_code=403, detail="Verification failed") from error


@router.post("/hooks/whatsapp/{account_id}")
async def whatsapp_webhook(
    account_id: UUID,
    request: Request,
    db: DB,
    signature: Annotated[str | None, Header(alias="X-Hub-Signature-256")] = None,
):
    body = await request.body()
    if len(body) > MAX_WEBHOOK_BYTES:
        raise HTTPException(status_code=413, detail="Payload too large")
    account = _whatsapp_account(db, account_id)
    try:
        WhatsAppService.verify_signature(account, signature, body)
        handled = WhatsAppService(db).receive(account, parse_body(body))
    except WhatsAppError as error:
        raise HTTPException(status_code=403, detail=str(error)) from error
    return {"handled": handled}


# --- widget -------------------------------------------------------------------------------


class WidgetMessage(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    email: EmailStr
    message: str = Field(min_length=2, max_length=4_000)
    page: str = Field(default="", max_length=1_000)


def _cors(origin: str | None, payload: object, code: int = 200) -> JSONResponse:
    return JSONResponse(
        payload,
        status_code=code,
        headers={"Access-Control-Allow-Origin": origin or "null", "Vary": "Origin"},
    )


@router.get("/widget/widget.js")
def widget_script() -> Response:
    return Response(
        WIDGET_JS,
        media_type="application/javascript",
        headers={"Cache-Control": "public, max-age=3600", "Access-Control-Allow-Origin": "*"},
    )


@router.get("/widget/{public_key}/config")
def widget_config(public_key: str, db: DB, origin: Annotated[str | None, Header()] = None):
    try:
        widget = WidgetService(db).public(public_key[:64], origin)
    except AutopilotError:
        return _cors(origin, {"detail": "Not found"}, 404)
    return _cors(origin, {"greeting": widget.greeting, "color": widget.color})


@router.post("/widget/{public_key}/messages")
async def widget_message(
    public_key: str, request: Request, db: DB, origin: Annotated[str | None, Header()] = None
):
    body = await request.body()
    if len(body) > 20_000:
        return _cors(origin, {"detail": "Too large"}, 413)
    try:
        value = WidgetMessage.model_validate(json.loads(body or b"{}"))
    except (ValueError, ValidationError):
        return _cors(origin, {"detail": "Invalid message"}, 422)
    try:
        number = WidgetService(db).receive(
            public_key[:64], origin, value.name, str(value.email), value.message, value.page
        )
    except AutopilotError:
        return _cors(origin, {"detail": "Not found"}, 404)
    return _cors(origin, {"received": True, "ticket": number}, 201)


# --- OpenID Connect -----------------------------------------------------------------------


def _oauth_error(error: SsoError, code: int = 400) -> JSONResponse:
    return JSONResponse(
        {"error": error.code, "error_description": error.description},
        status_code=401 if error.code in ("invalid_client", "invalid_token") else code,
        headers={"Cache-Control": "no-store"},
    )


@router.get("/sso/.well-known/openid-configuration")
def sso_discovery():
    return discovery()


@router.get("/sso/jwks")
def sso_jwks():
    return jwks()


@router.post("/sso/token")
def sso_token(
    db: DB,
    grant_type: Annotated[str, Form()],
    code: Annotated[str, Form(max_length=256)],
    redirect_uri: Annotated[str, Form(max_length=1024)],
    client_id: Annotated[str | None, Form(max_length=64)] = None,
    client_secret: Annotated[str | None, Form(max_length=256)] = None,
    code_verifier: Annotated[str | None, Form(min_length=43, max_length=128)] = None,
    authorization: Annotated[str | None, Header()] = None,
):
    if grant_type != "authorization_code":
        return _oauth_error(
            SsoError("unsupported_grant_type", "Only authorization_code is supported")
        )
    if authorization and authorization.lower().startswith("basic "):
        try:
            client_id, client_secret = b64decode(authorization[6:]).decode().split(":", 1)
        except (ValueError, UnicodeDecodeError):
            return _oauth_error(SsoError("invalid_client", "Client authentication failed"))
    try:
        tokens = SsoService(db).exchange(
            code=code,
            client_id=client_id or "",
            client_secret=client_secret or "",
            redirect_uri=redirect_uri,
            code_verifier=code_verifier,
        )
    except SsoError as error:
        return _oauth_error(error)
    return JSONResponse(tokens, headers={"Cache-Control": "no-store", "Pragma": "no-cache"})


@router.get("/sso/userinfo")
def sso_userinfo(db: DB, authorization: Annotated[str | None, Header()] = None):
    if not authorization or not authorization.lower().startswith("bearer "):
        return _oauth_error(SsoError("invalid_token", "Bearer token required"))
    try:
        return SsoService(db).userinfo(authorization[7:])
    except SsoError as error:
        return _oauth_error(error)


# --- Microsoft OAuth callback ---------------------------------------------------------------


@router.get("/integrations/microsoft/callback")
def microsoft_callback(
    code: Annotated[str, Query(min_length=1)],
    state_token: Annotated[str, Query(alias="state", min_length=1)],
    db: DB,
    settings: Annotated[Settings, Depends(get_settings)],
):
    from app.core.time import utc_now  # noqa: PLC0415
    from app.integrations.email.credentials import FernetSecretStore  # noqa: PLC0415
    from app.integrations.email.errors import EmailAuthenticationError  # noqa: PLC0415
    from app.integrations.microsoft.graph import GraphMailProvider  # noqa: PLC0415
    from app.integrations.microsoft.oauth import (  # noqa: PLC0415
        OAUTH_PROVIDER,
        OAUTH_PURPOSE,
        MicrosoftOAuthClient,
    )
    from app.models.integration_account import IntegrationAccount  # noqa: PLC0415
    from app.models.workflow_enums import (  # noqa: PLC0415
        ActorType,
        IntegrationAccountStatus,
        IntegrationAccountType,
    )
    from app.repositories.integration_account_repository import IntegrationAccountRepository  # noqa: PLC0415
    from app.repositories.integration_oauth_state_repository import (  # noqa: PLC0415
        IntegrationOAuthStateRepository,
    )
    from app.services.audit_service import AuditService  # noqa: PLC0415

    if not settings.microsoft_integration_enabled or settings.integration_encryption_key is None:
        raise HTTPException(status_code=409, detail="Microsoft 365 is not configured")
    oauth = MicrosoftOAuthClient(settings)
    try:
        claims = oauth.decode_state(state_token)
        workspace_id = IntegrationOAuthStateRepository(db).consume(
            claims.state_id, claims.user_id, OAUTH_PROVIDER, OAUTH_PURPOSE, utc_now()
        )
        if workspace_id is None:
            raise EmailAuthenticationError("OAuth authorization could not be validated")
        db.commit()
        tokens = oauth.exchange_code(code)
        refresh_token, access_token = tokens.get("refresh_token"), tokens.get("access_token")
        if not isinstance(refresh_token, str) or not isinstance(access_token, str):
            raise EmailAuthenticationError("Microsoft did not return an offline refresh token")
        provider = GraphMailProvider(
            access_token, settings.email_api_timeout_seconds, settings.email_max_body_chars
        )
        try:
            profile = provider.profile()
        finally:
            provider.close()
    except EmailAuthenticationError as error:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(error)) from error
    address = str(profile.get("mail") or profile.get("userPrincipalName") or "").lower()
    if not address:
        raise HTTPException(status_code=400, detail="Microsoft did not return an email address")
    repository = IntegrationAccountRepository(db)
    account = repository.get_by_external(claims.user_id, "microsoft", address)
    encrypted = FernetSecretStore(settings.integration_encryption_key.get_secret_value()).encrypt(
        {"refresh_token": refresh_token}
    )
    if account is None:
        account = repository.add(
            IntegrationAccount(
                user_id=claims.user_id,
                workspace_id=workspace_id,
                provider="microsoft",
                account_type=IntegrationAccountType.PERSONAL,
                external_account_id=address,
                email_address=address,
                status=IntegrationAccountStatus.CONNECTED,
                scopes=oauth.scopes,
                encrypted_credentials=encrypted,
            )
        )
    else:
        account.status = IntegrationAccountStatus.CONNECTED
        account.scopes = oauth.scopes
        account.encrypted_credentials = encrypted
    db.flush()
    AuditService(db).record(
        actor_type=ActorType.USER,
        actor_id=claims.user_id,
        event_type="microsoft_account_connected",
        resource_type="integration_account",
        resource_id=account.id,
        metadata={"provider": "microsoft"},
        correlation_id=uuid4(),
    )
    db.commit()
    return RedirectResponse(
        url=f"{settings.web_origin_list[0]}/dashboard/connectors?microsoft=connected",
        status_code=status.HTTP_303_SEE_OTHER,
    )
