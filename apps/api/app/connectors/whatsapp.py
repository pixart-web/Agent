"""WhatsApp Business (Cloud API).

- Customers who write become support tickets (one open ticket per number).
- The owner's allow-listed numbers can give Kiko orders ("Kiko, ...") and approve or reject
  pending actions by replying APROVAR <código> / REJEITAR <código> <motivo>. Red actions can
  only be approved in the app.
- Outbound messages are sent only by the Cloud API in live mode; in simulation mode they are
  stored and marked as simulated.
Inbound webhooks are verified with X-Hub-Signature-256 (HMAC-SHA256 with the app secret)."""

import hashlib
import hmac
import json
import re
import uuid
from uuid import UUID

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.autonomy.common import AutopilotConflict, create_command, notify
from app.business.support import SupportService
from app.connectors.accounts import secrets
from app.core.config import get_settings
from app.core.time import utc_now
from app.models.approval_request import ApprovalRequest
from app.models.connectors import ConnectorAccount, WhatsAppMessage
from app.models.workflow_enums import ApprovalStatus, RiskLevel

DECISION = re.compile(
    r"^\s*(APROVAR|REJEITAR)\s+([0-9a-fA-F]{6})\b\s*(.*)$", re.IGNORECASE | re.DOTALL
)
MAX_BODY = 4_096
# Tests replace this with an httpx.MockTransport (activation calls).
TRANSPORT: httpx.BaseTransport | None = None


class WhatsAppError(Exception):
    pass


def normalize(number: str) -> str:
    return re.sub(r"\D", "", number or "")


def code_for(approval_id: UUID) -> str:
    return approval_id.hex[:6].upper()


class WhatsAppService:
    def __init__(self, session: Session, transport: httpx.BaseTransport | None = None) -> None:
        self.session = session
        self.transport = transport

    # --- webhook -----------------------------------------------------------------------

    @staticmethod
    def verify_subscription(
        account: ConnectorAccount, mode: str | None, token: str | None, challenge: str | None
    ) -> str:
        expected = str(secrets(account).get("verify_token") or "")
        if mode != "subscribe" or not expected or not hmac.compare_digest(expected, token or ""):
            raise WhatsAppError("Verification failed")
        return challenge or ""

    @staticmethod
    def verify_signature(account: ConnectorAccount, signature: str | None, body: bytes) -> None:
        secret = str(secrets(account).get("app_secret") or "")
        if not secret or not signature:
            raise WhatsAppError("Invalid signature")
        expected = "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
        if not hmac.compare_digest(expected, signature):
            raise WhatsAppError("Invalid signature")

    def receive(self, account: ConnectorAccount, payload: dict) -> int:
        handled = 0
        for entry in payload.get("entry") or []:
            for change in entry.get("changes") or []:
                value = change.get("value") or {}
                names = {
                    c.get("wa_id"): (c.get("profile") or {}).get("name", "")
                    for c in value.get("contacts") or []
                }
                for message in value.get("messages") or []:
                    if message.get("type") != "text":
                        text = (
                            f"[{message.get('type', 'mensagem')} recebida — abra o WhatsApp "
                            "para ver]"
                        )
                    else:
                        text = str((message.get("text") or {}).get("body") or "")
                    sender = normalize(str(message.get("from") or ""))
                    if self._store_inbound(
                        account,
                        str(message.get("id") or ""),
                        sender,
                        names.get(message.get("from"), ""),
                        text,
                    ):
                        handled += 1
        self.session.commit()
        return handled

    def _store_inbound(
        self, account: ConnectorAccount, message_id: str, sender: str, name: str, text: str
    ) -> bool:
        if not message_id or not sender:
            return False
        if self.session.scalar(
            select(WhatsAppMessage.id).where(
                WhatsAppMessage.account_id == account.id,
                WhatsAppMessage.provider_message_id == message_id,
            )
        ):
            return False
        record = WhatsAppMessage(
            workspace_id=account.workspace_id,
            account_id=account.id,
            direction="inbound",
            provider_message_id=message_id[:255],
            contact_number=sender[:32],
            contact_name=name[:255],
            body=text[:MAX_BODY],
        )
        self.session.add(record)
        self.session.flush()
        owners = {normalize(k): v for k, v in (account.settings.get("owner_numbers") or {}).items()}
        if sender in owners:
            self._owner_message(account, record, UUID(str(owners[sender])))
        else:
            ticket = SupportService(self.session).open_ticket(
                account.workspace_id,
                subject=f"WhatsApp de {name or '+' + sender}",
                body=text,
                channel="whatsapp",
                requester=f"+{sender}",
                external_ref=f"wa:{sender}",
            )
            record.ticket_id = ticket.id
        return True

    def _owner_message(
        self, account: ConnectorAccount, record: WhatsAppMessage, user_id: UUID
    ) -> None:
        match = DECISION.match(record.body)
        if match:
            record.status = "decision"
            reply = self._decide(
                user_id, match.group(1).upper(), match.group(2).upper(), match.group(3).strip()
            )
        else:
            command = create_command(
                self.session,
                account.workspace_id,
                user_id,
                f"[Pedido por WhatsApp] {record.body[:4_000]}",
            )
            record.command_id = command.id
            record.status = "command"
            reply = "Recebido. Criei o pedido no Kiko e aviso-te quando houver algo para aprovar."
        self.send(account, record.contact_number, reply)

    def _decide(self, user_id: UUID, verb: str, code: str, reason: str) -> str:
        from app.schemas.execution import ApprovalDecision  # noqa: PLC0415
        from app.services.approval_service import ApprovalService  # noqa: PLC0415

        pending = self.session.scalars(
            select(ApprovalRequest).where(
                ApprovalRequest.user_id == user_id, ApprovalRequest.status == ApprovalStatus.PENDING
            )
        ).all()
        approval = next((a for a in pending if code_for(a.id) == code), None)
        if approval is None:
            return f"Não encontrei nenhuma aprovação pendente com o código {code}."
        if approval.risk_level == RiskLevel.RED:
            return "Esta ação é de risco vermelho: só pode ser aprovada na app do Kiko."
        service = ApprovalService(self.session)
        try:
            if verb == "APROVAR":
                service.approve(
                    approval.id, user_id, ApprovalDecision(reason="Aprovado por WhatsApp")
                )
                return f"Aprovado ({code}). O Kiko vai avançar."
            service.reject(
                approval.id, user_id, ApprovalDecision(reason=reason or "Rejeitado por WhatsApp")
            )
            return f"Rejeitado ({code})."
        except Exception as error:  # already decided, expired or changed
            return f"Não foi possível decidir {code}: {str(error)[:120]}"

    # --- outbound ----------------------------------------------------------------------

    def send(self, account: ConnectorAccount, to: str, body: str) -> WhatsAppMessage:
        number = normalize(to)
        if not number:
            raise AutopilotConflict("A phone number is required")
        record = WhatsAppMessage(
            workspace_id=account.workspace_id,
            account_id=account.id,
            direction="outbound",
            provider_message_id=f"local-{uuid.uuid4().hex}",
            contact_number=number,
            body=body[:MAX_BODY],
            status="queued",
            simulated=account.mode != "live",
        )
        self.session.add(record)
        if account.mode != "live":
            record.status = "simulated"
            self.session.flush()
            return record
        credentials = secrets(account)
        settings = get_settings()
        url = (
            f"{settings.whatsapp_graph_base_url.rstrip('/')}/{settings.meta_graph_version}/"
            f"{account.settings['phone_number_id']}/messages"
        )
        try:
            with httpx.Client(timeout=20, transport=self.transport) as client:
                response = client.post(
                    url,
                    headers={"Authorization": f"Bearer {credentials['access_token']}"},
                    json={
                        "messaging_product": "whatsapp",
                        "recipient_type": "individual",
                        "to": number,
                        "type": "text",
                        "text": {"preview_url": False, "body": body[:MAX_BODY]},
                    },
                )
            data = response.json() if response.content else {}
            if response.status_code >= 400:
                raise WhatsAppError(
                    str((data.get("error") or {}).get("message", response.status_code))[:200]
                )
            record.provider_message_id = str(
                (data.get("messages") or [{}])[0].get("id") or record.provider_message_id
            )
            record.status = "sent"
        except (httpx.HTTPError, WhatsAppError, ValueError) as error:
            record.status = "failed"
            account.last_error = f"Envio falhou: {error}"[:1_000]
        self.session.flush()
        return record

    # --- activation ----------------------------------------------------------------------

    def _graph(self, client: httpx.Client, method: str, path: str, **kwargs) -> dict:
        settings = get_settings()
        url = f"{settings.whatsapp_graph_base_url.rstrip('/')}/{settings.meta_graph_version}/{path}"
        response = client.request(method, url, **kwargs)
        try:
            data = response.json() if response.content else {}
        except ValueError:
            data = {}
        if response.status_code >= 400:
            message = (data.get("error") or {}).get("message") or f"HTTP {response.status_code}"
            raise WhatsAppError(str(message)[:300])
        return data

    def _business_account_id(self, client: httpx.Client, token: str) -> str:
        """The WhatsApp Business Account the token can manage (when only one)."""
        data = self._graph(
            client,
            "GET",
            "debug_token",
            params={"input_token": token, "access_token": token},
        )
        targets: set[str] = set()
        for scope in (data.get("data") or {}).get("granular_scopes") or []:
            if scope.get("scope") == "whatsapp_business_management":
                targets.update(str(t) for t in scope.get("target_ids") or [])
        if len(targets) != 1:
            raise WhatsAppError(
                "Could not find a single WhatsApp Business Account for this token; "
                "fill in the WhatsApp Business Account ID"
            )
        return targets.pop()

    def activate(
        self, account: ConnectorAccount, pin: str, business_account_id: str | None = None
    ) -> dict[str, object]:
        """Register the number on the Cloud API (two-step PIN) and subscribe this app to the
        WhatsApp Business Account so Meta delivers its messages to the webhook."""
        if account.mode != "live":
            raise AutopilotConflict("Only production WhatsApp connectors can be activated")
        if not re.fullmatch(r"\d{6}", pin or ""):
            raise AutopilotConflict("The PIN must have 6 digits")
        credentials = secrets(account)
        token = str(credentials.get("access_token") or "")
        number_id = str((account.settings or {}).get("phone_number_id") or "")
        if not token or not number_id:
            raise AutopilotConflict("The access token and the phone number ID are required")
        auth = {"Authorization": f"Bearer {token}"}
        try:
            with httpx.Client(timeout=20, transport=self.transport or TRANSPORT) as client:
                waba = (business_account_id or "").strip() or str(
                    (account.settings or {}).get("business_account_id") or ""
                )
                if not waba:
                    waba = self._business_account_id(client, token)
                self._graph(
                    client,
                    "POST",
                    f"{number_id}/register",
                    headers=auth,
                    json={"messaging_product": "whatsapp", "pin": pin},
                )
                self._graph(client, "POST", f"{waba}/subscribed_apps", headers=auth)
                info = self._graph(
                    client,
                    "GET",
                    number_id,
                    headers=auth,
                    params={
                        "fields": "display_phone_number,verified_name,quality_rating,"
                        "code_verification_status,name_status"
                    },
                )
        except (httpx.HTTPError, WhatsAppError) as error:
            account.status = "error"
            account.last_error = f"Ativação falhou: {error}"[:1_000]
            self.session.commit()
            raise AutopilotConflict(f"Activation failed: {error}") from error
        account.settings = {
            **(account.settings or {}),
            "business_account_id": waba,
            "display_phone_number": str(info.get("display_phone_number") or ""),
            "verified_name": str(info.get("verified_name") or ""),
            "activated_at": utc_now().isoformat(),
        }
        account.status = "connected"
        account.last_error = None
        self.session.commit()
        return {
            "business_account_id": waba,
            "display_phone_number": info.get("display_phone_number"),
            "verified_name": info.get("verified_name"),
            "quality_rating": info.get("quality_rating"),
            "name_status": info.get("name_status"),
        }

    def notify_pending_approvals(self) -> int:
        """Send each pending approval once to the owner's WhatsApp, with its decision code."""
        sent = 0
        accounts = self.session.scalars(
            select(ConnectorAccount).where(
                ConnectorAccount.provider == "whatsapp", ConnectorAccount.status == "connected"
            )
        ).all()
        for account in accounts:
            if not account.settings.get("approval_alerts"):
                continue
            owners = {
                normalize(k): UUID(str(v))
                for k, v in (account.settings.get("owner_numbers") or {}).items()
            }
            for number, user_id in owners.items():
                pending = self.session.scalars(
                    select(ApprovalRequest).where(
                        ApprovalRequest.user_id == user_id,
                        ApprovalRequest.status == ApprovalStatus.PENDING,
                    )
                ).all()
                for approval in pending:
                    key = f"wa-approval:{approval.id}"
                    from app.models.notification import Notification  # noqa: PLC0415

                    if self.session.scalar(
                        select(Notification.id).where(
                            Notification.user_id == user_id, Notification.event_key == key
                        )
                    ):
                        continue
                    red = approval.risk_level == RiskLevel.RED
                    text = (
                        f"Kiko — aprovação pendente ({code_for(approval.id)}):\n{approval.title}\n"
                        + (
                            "Risco vermelho: decide na app."
                            if red
                            else (
                                f"Responde APROVAR {code_for(approval.id)} ou REJEITAR "
                                f"{code_for(approval.id)} motivo."
                            )
                        )
                    )
                    self.send(account, number, text)
                    notify(
                        self.session,
                        account.workspace_id,
                        user_id,
                        key,
                        "whatsapp_alert",
                        "Aprovação enviada para o WhatsApp",
                        approval.title,
                    )
                    sent += 1
        self.session.commit()
        return sent

    def conversation(self, account: ConnectorAccount, number: str) -> list[WhatsAppMessage]:
        return list(
            self.session.scalars(
                select(WhatsAppMessage)
                .where(
                    WhatsAppMessage.account_id == account.id,
                    WhatsAppMessage.contact_number == normalize(number),
                )
                .order_by(WhatsAppMessage.created_at)
                .limit(200)
            )
        )


def parse_body(body: bytes) -> dict:
    try:
        data = json.loads(body)
    except ValueError as error:
        raise WhatsAppError("Invalid payload") from error
    if not isinstance(data, dict):
        raise WhatsAppError("Invalid payload")
    return data


_ = utc_now
