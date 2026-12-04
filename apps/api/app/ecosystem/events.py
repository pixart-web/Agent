"""Shared events between Kiko and the Pixart apps.

`emit(session, workspace_id, event_type, summary, payload)` records a PlatformEvent, runs the
workspace's rules (create a Kiko command or notify the team) and queues signed webhook
deliveries for subscribers. Events from connected Pixart apps arrive through the existing
signed endpoint and are re-emitted as `pixart.<app>.<type>`. Deliveries are retried with
exponential back-off by the scheduler; each request is signed with HMAC-SHA256 over
"<timestamp>." + body (header X-Kiko-Signature: sha256=…)."""

import hashlib
import hmac
import ipaddress
import json
import logging
import secrets
import socket
import time
from datetime import timedelta
from fnmatch import fnmatchcase
from urllib.parse import urlparse
from uuid import UUID

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.autonomy.common import (
    Actor,
    AutopilotConflict,
    AutopilotNotFound,
    create_command,
    notify,
    require_manager,
)
from app.connectors.accounts import store as _store
from app.core.config import get_settings
from app.core.time import utc_now
from app.models.ecosystem import EventRule, PlatformEvent, WebhookDelivery, WebhookSubscription
from app.models.knowledge import WorkspaceMember
from app.workspaces.security_service import record_audit

logger = logging.getLogger(__name__)
TRANSPORT: httpx.BaseTransport | None = None
EVENT_CATALOG = {
    "invoice.issued": "Fatura emitida",
    "invoice.paid": "Fatura paga",
    "invoice.overdue": "Fatura em atraso",
    "ticket.created": "Novo pedido de suporte",
    "ticket.resolved": "Pedido de suporte resolvido",
    "opportunity.won": "Oportunidade ganha",
    "incident.opened": "Incidente aberto",
    "incident.resolved": "Incidente resolvido",
    "goal.completed": "Objetivo atingido",
    "meeting.completed": "Ata de reunião pronta",
    "project.report": "Relatório de projeto criado",
    "pixart.*": "Qualquer evento de uma app Pixart ligada",
}
MANAGE_ROLES = ("owner", "admin", "manager")


def matches(pattern: str, event_type: str) -> bool:
    return fnmatchcase(event_type, pattern)


def emit(
    session: Session,
    workspace_id: UUID,
    event_type: str,
    summary: str,
    payload: dict | None = None,
    source: str = "kiko",
) -> PlatformEvent:
    """Record an event and react to it. Flushes; the caller commits."""
    event = PlatformEvent(
        workspace_id=workspace_id,
        event_type=event_type[:128],
        source=source[:64],
        summary=summary[:500],
        payload=payload or {},
    )
    session.add(event)
    session.flush()
    for rule in session.scalars(
        select(EventRule).where(EventRule.workspace_id == workspace_id, EventRule.active.is_(True))
    ):
        if matches(rule.event_type, event.event_type):
            _apply_rule(session, rule, event)
    for subscription in session.scalars(
        select(WebhookSubscription).where(
            WebhookSubscription.workspace_id == workspace_id, WebhookSubscription.active.is_(True)
        )
    ):
        if any(matches(p, event.event_type) for p in subscription.event_types):
            session.add(
                WebhookDelivery(
                    subscription_id=subscription.id, event_id=event.id, next_attempt_at=utc_now()
                )
            )
    session.flush()
    return event


def _apply_rule(session: Session, rule: EventRule, event: PlatformEvent) -> None:
    rule.times_triggered += 1
    rule.last_triggered_at = utc_now()
    owner = rule.created_by_user_id
    if rule.action == "create_command" and owner:
        create_command(
            session,
            event.workspace_id,
            owner,
            f"[Regra «{rule.name}» — evento {event.event_type}] {rule.instruction}\n"
            f"Contexto do evento: {event.summary}\n"
            f"{json.dumps(event.payload, ensure_ascii=False, default=str)[:2_000]}",
        )
    elif rule.action == "notify":
        members = session.scalars(
            select(WorkspaceMember.user_id).where(
                WorkspaceMember.workspace_id == event.workspace_id,
                WorkspaceMember.role.in_(MANAGE_ROLES),
            )
        ).all()
        for user_id in members:
            notify(
                session,
                event.workspace_id,
                user_id,
                f"event-rule:{rule.id}:{event.id}",
                "event_rule",
                rule.name,
                rule.instruction or event.summary,
                "/dashboard/kiko",
            )


def from_pixart(
    session: Session, workspace_id: UUID, app_key: str, event_type: str, payload: dict
) -> None:
    emit(
        session,
        workspace_id,
        f"pixart.{app_key}.{event_type}",
        f"{app_key}: {event_type}",
        payload,
        f"pixart:{app_key}",
    )


def _public_target(url: str) -> None:
    parsed = urlparse(url)
    if parsed.scheme not in ("https", "http") or not parsed.hostname:
        raise AutopilotConflict("Use a full http(s) address")
    if get_settings().webhook_allow_private_hosts:
        return
    if parsed.scheme != "https":
        raise AutopilotConflict("Webhooks must use https")
    try:
        addresses = {info[4][0] for info in socket.getaddrinfo(parsed.hostname, None)}
    except socket.gaierror as error:
        raise AutopilotConflict("The webhook host does not resolve") from error
    for address in addresses:
        ip = ipaddress.ip_address(address)
        if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved or ip.is_multicast:
            raise AutopilotConflict("Webhooks cannot target private or local addresses")


def sign(secret: str, timestamp: str, body: bytes) -> str:
    return (
        "sha256="
        + hmac.new(secret.encode(), f"{timestamp}.".encode() + body, hashlib.sha256).hexdigest()
    )


class EventService:
    def __init__(self, session: Session) -> None:
        self.session = session

    # --- events and rules ---------------------------------------------------------------

    def events(self, actor: Actor, limit: int = 100) -> list[PlatformEvent]:
        return list(
            self.session.scalars(
                select(PlatformEvent)
                .where(PlatformEvent.workspace_id == actor.workspace_id)
                .order_by(PlatformEvent.occurred_at.desc())
                .limit(min(limit, 500))
            )
        )

    def rules(self, actor: Actor) -> list[EventRule]:
        return list(
            self.session.scalars(
                select(EventRule)
                .where(EventRule.workspace_id == actor.workspace_id)
                .order_by(EventRule.created_at)
            )
        )

    def create_rule(
        self, actor: Actor, name: str, event_type: str, action: str, instruction: str
    ) -> EventRule:
        require_manager(actor)
        if action == "create_command" and len(instruction.strip()) < 10:
            raise AutopilotConflict("Describe what Kiko should do (at least 10 characters)")
        rule = EventRule(
            workspace_id=actor.workspace_id,
            name=name,
            event_type=event_type.strip(),
            action=action,
            instruction=instruction.strip(),
            created_by_user_id=actor.user_id,
        )
        self.session.add(rule)
        self.session.flush()
        record_audit(
            self.session,
            actor.user_id,
            "event_rule_created",
            "event_rule",
            rule.id,
            {"event": event_type},
        )
        self.session.commit()
        return rule

    def _rule(self, actor: Actor, rule_id: UUID) -> EventRule:
        rule = self.session.get(EventRule, rule_id)
        if rule is None or rule.workspace_id != actor.workspace_id:
            raise AutopilotNotFound("Rule was not found")
        return rule

    def set_rule_active(self, actor: Actor, rule_id: UUID, active: bool) -> EventRule:
        require_manager(actor)
        rule = self._rule(actor, rule_id)
        rule.active = active
        self.session.commit()
        return rule

    def delete_rule(self, actor: Actor, rule_id: UUID) -> None:
        require_manager(actor)
        self.session.delete(self._rule(actor, rule_id))
        self.session.commit()

    def test_event(self, actor: Actor, event_type: str) -> PlatformEvent:
        require_manager(actor)
        event = emit(
            self.session,
            actor.workspace_id,
            event_type,
            "Evento de teste",
            {"test": True},
            "kiko:test",
        )
        self.session.commit()
        return event

    # --- webhooks -----------------------------------------------------------------------

    def subscriptions(self, actor: Actor) -> list[WebhookSubscription]:
        return list(
            self.session.scalars(
                select(WebhookSubscription)
                .where(WebhookSubscription.workspace_id == actor.workspace_id)
                .order_by(WebhookSubscription.created_at)
            )
        )

    def subscribe(
        self, actor: Actor, name: str, url: str, event_types: list[str]
    ) -> tuple[WebhookSubscription, str]:
        require_manager(actor)
        _public_target(url)
        types = sorted({t.strip() for t in event_types if t.strip()})
        if not types:
            raise AutopilotConflict("Choose at least one event")
        secret = secrets.token_urlsafe(32)
        subscription = WebhookSubscription(
            workspace_id=actor.workspace_id,
            name=name,
            url=url,
            event_types=types,
            secret_encrypted=_store().encrypt({"secret": secret}),
            created_by_user_id=actor.user_id,
        )
        self.session.add(subscription)
        self.session.flush()
        record_audit(
            self.session,
            actor.user_id,
            "webhook_created",
            "webhook",
            subscription.id,
            {"url": url},
        )
        self.session.commit()
        return subscription, secret

    def _subscription(self, actor: Actor, subscription_id: UUID) -> WebhookSubscription:
        item = self.session.get(WebhookSubscription, subscription_id)
        if item is None or item.workspace_id != actor.workspace_id:
            raise AutopilotNotFound("Webhook was not found")
        return item

    def set_subscription_active(
        self, actor: Actor, subscription_id: UUID, active: bool
    ) -> WebhookSubscription:
        require_manager(actor)
        item = self._subscription(actor, subscription_id)
        item.active = active
        self.session.commit()
        return item

    def unsubscribe(self, actor: Actor, subscription_id: UUID) -> None:
        require_manager(actor)
        item = self._subscription(actor, subscription_id)
        record_audit(self.session, actor.user_id, "webhook_deleted", "webhook", item.id, {})
        self.session.delete(item)
        self.session.commit()

    def deliveries(self, actor: Actor, subscription_id: UUID) -> list[WebhookDelivery]:
        self._subscription(actor, subscription_id)
        return list(
            self.session.scalars(
                select(WebhookDelivery)
                .where(WebhookDelivery.subscription_id == subscription_id)
                .order_by(WebhookDelivery.created_at.desc())
                .limit(100)
            )
        )

    def deliver_due(self, limit: int = 50) -> int:
        now = utc_now()
        due = self.session.scalars(
            select(WebhookDelivery)
            .where(WebhookDelivery.status == "pending", WebhookDelivery.next_attempt_at <= now)
            .order_by(WebhookDelivery.next_attempt_at)
            .limit(limit)
        ).all()
        delivered = 0
        for delivery in due:
            if self._deliver(delivery):
                delivered += 1
            self.session.commit()
        return delivered

    def _deliver(self, delivery: WebhookDelivery) -> bool:
        subscription = self.session.get(WebhookSubscription, delivery.subscription_id)
        event = self.session.get(PlatformEvent, delivery.event_id)
        if subscription is None or event is None or not subscription.active:
            delivery.status = "failed"
            delivery.last_error = "Subscription inactive or event missing"
            return False
        body = json.dumps(
            {
                "id": str(event.id),
                "type": event.event_type,
                "source": event.source,
                "summary": event.summary,
                "occurred_at": event.occurred_at.isoformat(),
                "workspace_id": str(event.workspace_id),
                "data": event.payload,
            },
            ensure_ascii=False,
            default=str,
        ).encode()
        timestamp = str(int(time.time()))
        delivery.attempts += 1
        try:
            _public_target(subscription.url)
            secret = str(_store().decrypt(subscription.secret_encrypted)["secret"])
            with httpx.Client(timeout=10, transport=TRANSPORT, follow_redirects=False) as client:
                response = client.post(
                    subscription.url,
                    content=body,
                    headers={
                        "Content-Type": "application/json",
                        "User-Agent": "Kiko-Webhooks/1.0",
                        "X-Kiko-Event": event.event_type,
                        "X-Kiko-Delivery": str(delivery.id),
                        "X-Kiko-Timestamp": timestamp,
                        "X-Kiko-Signature": sign(secret, timestamp, body),
                    },
                )
            delivery.response_status = response.status_code
            if 200 <= response.status_code < 300:
                delivery.status = "delivered"
                delivery.last_error = None
                return True
            delivery.last_error = f"HTTP {response.status_code}"
        except (httpx.HTTPError, AutopilotConflict) as error:
            delivery.last_error = str(error)[:500] or error.__class__.__name__
        if delivery.attempts >= get_settings().webhook_max_attempts:
            delivery.status = "failed"
        else:
            delivery.next_attempt_at = utc_now() + timedelta(
                minutes=2 ** min(delivery.attempts, 10)
            )
        return False
