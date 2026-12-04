"""Ecosystem administration: SSO apps and consent, events, rules and webhooks, the support
widget, client branding and agency reports."""

from datetime import date
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from app.api.dependencies.auth import get_current_active_user
from app.api.routes.kiko import call
from app.api.serialize import row, rows
from app.autonomy.common import actor_for
from app.db.session import get_db
from app.ecosystem.agency import AgencyService
from app.ecosystem.events import EVENT_CATALOG, EventService
from app.ecosystem.sso import SsoError, SsoService, discovery
from app.ecosystem.widget import WidgetService
from app.models.user import User

router = APIRouter(tags=["ecosystem"])
DB = Annotated[Session, Depends(get_db)]
CurrentUser = Annotated[User, Depends(get_current_active_user)]
HEX = r"^#[0-9a-fA-F]{6}$"


class _In(BaseModel):
    model_config = ConfigDict(extra="forbid")


# --- SSO --------------------------------------------------------------------------------


class SsoClientInput(_In):
    name: str = Field(min_length=2, max_length=120)
    redirect_uris: list[str] = Field(min_length=1, max_length=10)


class ActiveInput(_In):
    active: bool


class AuthorizeInput(_In):
    client_id: str = Field(min_length=3, max_length=64)
    redirect_uri: str = Field(min_length=8, max_length=1024)
    scope: str = Field(default="openid profile email", max_length=255)
    state: str | None = Field(default=None, max_length=512)
    nonce: str | None = Field(default=None, max_length=255)
    code_challenge: str | None = Field(default=None, min_length=43, max_length=128)
    code_challenge_method: Literal["S256"] | None = None


def _sso(fn):
    try:
        return call(fn)
    except SsoError as error:
        raise HTTPException(
            status_code=400, detail={"error": error.code, "error_description": error.description}
        ) from error


@router.get("/sso/clients")
def sso_clients(db: DB, user: CurrentUser):
    actor = call(lambda: actor_for(db, user))
    return {
        "clients": rows(SsoService(db).list_clients(actor)),
        "discovery": discovery(),
        "can_manage": actor.manages,
    }


@router.post("/sso/clients", status_code=status.HTTP_201_CREATED)
def create_sso_client(value: SsoClientInput, db: DB, user: CurrentUser):
    actor = call(lambda: actor_for(db, user))
    created = call(lambda: SsoService(db).create_client(actor, value.name, value.redirect_uris))
    return row(created.client, extra={"client_secret": created.client_secret})


@router.post("/sso/clients/{client_id}/rotate")
def rotate_sso_secret(client_id: UUID, db: DB, user: CurrentUser):
    actor = call(lambda: actor_for(db, user))
    created = call(lambda: SsoService(db).rotate_secret(actor, client_id))
    return row(created.client, extra={"client_secret": created.client_secret})


@router.patch("/sso/clients/{client_id}")
def set_sso_client(client_id: UUID, value: ActiveInput, db: DB, user: CurrentUser):
    actor = call(lambda: actor_for(db, user))
    return row(call(lambda: SsoService(db).set_active(actor, client_id, value.active)))


@router.delete("/sso/clients/{client_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_sso_client(client_id: UUID, db: DB, user: CurrentUser):
    actor = call(lambda: actor_for(db, user))
    call(lambda: SsoService(db).delete_client(actor, client_id))


@router.get("/sso/consent")
def sso_consent(client_id: str, redirect_uri: str, db: DB, user: CurrentUser):
    client = _sso(lambda: SsoService(db).describe(client_id, redirect_uri))
    return {"name": client.name, "client_id": client.client_id, "email": user.email}


@router.post("/sso/consent")
def sso_authorize(value: AuthorizeInput, db: DB, user: CurrentUser):
    url = _sso(lambda: SsoService(db).authorize(user, **value.model_dump()))
    return {"redirect_to": url}


# --- events, rules and webhooks -----------------------------------------------------------


class RuleInput(_In):
    name: str = Field(min_length=2, max_length=120)
    event_type: str = Field(min_length=3, max_length=128, pattern=r"^[a-z0-9_.*-]+$")
    action: Literal["create_command", "notify"]
    instruction: str = Field(default="", max_length=2_000)


class WebhookInput(_In):
    name: str = Field(min_length=2, max_length=120)
    url: str = Field(min_length=10, max_length=1024)
    event_types: list[str] = Field(min_length=1, max_length=20)


class TestEventInput(_In):
    event_type: str = Field(min_length=3, max_length=128, pattern=r"^[a-z0-9_.-]+$")


@router.get("/events")
def events(db: DB, user: CurrentUser, limit: int = 100):
    actor = call(lambda: actor_for(db, user))
    service = EventService(db)
    return {
        "events": rows(service.events(actor, limit)),
        "rules": rows(service.rules(actor)),
        "webhooks": rows(service.subscriptions(actor)),
        "catalog": EVENT_CATALOG,
        "can_manage": actor.manages,
    }


@router.post("/events/test", status_code=status.HTTP_201_CREATED)
def test_event(value: TestEventInput, db: DB, user: CurrentUser):
    actor = call(lambda: actor_for(db, user))
    return row(call(lambda: EventService(db).test_event(actor, value.event_type)))


@router.post("/event-rules", status_code=status.HTTP_201_CREATED)
def create_rule(value: RuleInput, db: DB, user: CurrentUser):
    actor = call(lambda: actor_for(db, user))
    return row(call(lambda: EventService(db).create_rule(actor, **value.model_dump())))


@router.patch("/event-rules/{rule_id}")
def set_rule(rule_id: UUID, value: ActiveInput, db: DB, user: CurrentUser):
    actor = call(lambda: actor_for(db, user))
    return row(call(lambda: EventService(db).set_rule_active(actor, rule_id, value.active)))


@router.delete("/event-rules/{rule_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_rule(rule_id: UUID, db: DB, user: CurrentUser):
    actor = call(lambda: actor_for(db, user))
    call(lambda: EventService(db).delete_rule(actor, rule_id))


@router.post("/webhooks", status_code=status.HTTP_201_CREATED)
def create_webhook(value: WebhookInput, db: DB, user: CurrentUser):
    actor = call(lambda: actor_for(db, user))
    item, secret = call(
        lambda: EventService(db).subscribe(actor, value.name, value.url, value.event_types)
    )
    return row(item, extra={"signing_secret": secret})


@router.patch("/webhooks/{subscription_id}")
def set_webhook(subscription_id: UUID, value: ActiveInput, db: DB, user: CurrentUser):
    actor = call(lambda: actor_for(db, user))
    return row(
        call(lambda: EventService(db).set_subscription_active(actor, subscription_id, value.active))
    )


@router.delete("/webhooks/{subscription_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_webhook(subscription_id: UUID, db: DB, user: CurrentUser):
    actor = call(lambda: actor_for(db, user))
    call(lambda: EventService(db).unsubscribe(actor, subscription_id))


@router.get("/webhooks/{subscription_id}/deliveries")
def webhook_deliveries(subscription_id: UUID, db: DB, user: CurrentUser):
    actor = call(lambda: actor_for(db, user))
    return rows(call(lambda: EventService(db).deliveries(actor, subscription_id)))


# --- widget -------------------------------------------------------------------------------


class WidgetInput(_In):
    name: str = Field(min_length=2, max_length=120)
    allowed_origins: list[str] = Field(min_length=1, max_length=10)
    greeting: str = Field(default="", max_length=500)
    color: str = Field(default="#1f6feb", pattern=HEX)


class WidgetUpdate(_In):
    name: str | None = Field(default=None, min_length=2, max_length=120)
    allowed_origins: list[str] | None = Field(default=None, min_length=1, max_length=10)
    greeting: str | None = Field(default=None, max_length=500)
    color: str | None = Field(default=None, pattern=HEX)
    active: bool | None = None


@router.get("/widgets")
def list_widgets(db: DB, user: CurrentUser):
    from app.core.config import get_settings  # noqa: PLC0415

    actor = call(lambda: actor_for(db, user))
    base = get_settings().public_api_url.rstrip("/") + "/api/v1/widget"
    return {
        "widgets": [
            row(
                w,
                extra={
                    "snippet": f'<script src="{base}/widget.js" '
                    f'data-key="{w.public_key}" defer></script>'
                },
            )
            for w in WidgetService(db).list_widgets(actor)
        ],
        "can_manage": actor.manages,
    }


@router.post("/widgets", status_code=status.HTTP_201_CREATED)
def create_widget(value: WidgetInput, db: DB, user: CurrentUser):
    actor = call(lambda: actor_for(db, user))
    return row(
        call(
            lambda: WidgetService(db).create(
                actor, value.name, value.allowed_origins, value.greeting, value.color
            )
        )
    )


@router.patch("/widgets/{widget_id}")
def update_widget(widget_id: UUID, value: WidgetUpdate, db: DB, user: CurrentUser):
    actor = call(lambda: actor_for(db, user))
    return row(
        call(
            lambda: WidgetService(db).update(actor, widget_id, value.model_dump(exclude_unset=True))
        )
    )


@router.delete("/widgets/{widget_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_widget(widget_id: UUID, db: DB, user: CurrentUser):
    actor = call(lambda: actor_for(db, user))
    call(lambda: WidgetService(db).delete(actor, widget_id))


# --- agency -------------------------------------------------------------------------------


class BrandingInput(_In):
    client_id: UUID | None = None
    display_name: str = Field(min_length=1, max_length=160)
    logo_url: str = Field(default="", max_length=200_000)
    primary_color: str = Field(default="#111827", pattern=HEX)
    accent_color: str = Field(default="#2563eb", pattern=HEX)
    footer: str = Field(default="", max_length=500)


class ReportInput(_In):
    client_id: UUID
    period_start: date
    period_end: date
    notes: str = Field(default="", max_length=4_000)


@router.get("/agency")
def agency(db: DB, user: CurrentUser, client_id: UUID | None = None):
    actor = call(lambda: actor_for(db, user))
    service = AgencyService(db)
    return {
        "brandings": rows(service.brandings(actor)),
        "reports": rows(service.reports(actor, client_id), hide=frozenset({"html"})),
        "can_manage": actor.manages,
    }


@router.put("/agency/brandings")
def save_branding(value: BrandingInput, db: DB, user: CurrentUser):
    actor = call(lambda: actor_for(db, user))
    values = value.model_dump(exclude={"client_id"})
    return row(call(lambda: AgencyService(db).save_branding(actor, value.client_id, values)))


@router.post("/agency/reports", status_code=status.HTTP_201_CREATED)
def create_report(value: ReportInput, db: DB, user: CurrentUser):
    actor = call(lambda: actor_for(db, user))
    report = call(
        lambda: AgencyService(db).create_report(
            actor, value.client_id, value.period_start, value.period_end, value.notes
        )
    )
    return row(report, hide=frozenset({"html"}))


@router.get("/agency/reports/{report_id}/html", response_class=HTMLResponse)
def report_html(report_id: UUID, db: DB, user: CurrentUser):
    actor = call(lambda: actor_for(db, user))
    report = call(lambda: AgencyService(db).report(actor, report_id))
    return HTMLResponse(
        report.html,
        headers={
            "Content-Security-Policy": (
                "default-src 'none'; img-src https: data:; style-src 'unsafe-inline'"
            )
        },
    )


@router.delete("/agency/reports/{report_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_report(report_id: UUID, db: DB, user: CurrentUser):
    actor = call(lambda: actor_for(db, user))
    call(lambda: AgencyService(db).delete_report(actor, report_id))
