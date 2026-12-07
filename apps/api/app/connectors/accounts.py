"""Connected service accounts. Credentials are encrypted with the integration key and never
returned. `simulation` mode keeps everything on this computer (nothing is sent)."""

from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.autonomy.common import (
    Actor,
    AutopilotConflict,
    AutopilotNotFound,
    require_manager,
)
from app.core.config import get_settings
from app.core.time import utc_now
from app.integrations.email.credentials import FernetSecretStore
from app.models.connectors import ConnectorAccount
from app.workspaces.security_service import record_audit

# What each provider needs to run live (credential keys and settings keys).
REQUIREMENTS: dict[str, dict[str, tuple[str, ...]]] = {
    "whatsapp": {
        "credentials": ("access_token", "app_secret", "verify_token"),
        "settings": ("phone_number_id",),
    },
    "invoicexpress": {"credentials": ("api_key",), "settings": ("account_name",)},
    "moloni": {
        "credentials": ("client_id", "client_secret", "username", "password"),
        "settings": ("company_id", "document_set_id", "product_id"),
    },
    "vendus": {"credentials": ("api_key",), "settings": ()},
    "wordpress": {"credentials": ("username", "application_password"), "settings": ()},
    "google_drive": {"credentials": ("access_token",), "settings": ()},
    "onedrive": {"credentials": ("access_token",), "settings": ()},
    "dropbox": {"credentials": ("access_token",), "settings": ()},
}


def store() -> FernetSecretStore:
    key = get_settings().integration_encryption_key
    if key is None:
        raise AutopilotConflict("Integration encryption key is not configured")
    return FernetSecretStore(key.get_secret_value())


def secrets(account: ConnectorAccount) -> dict[str, object]:
    if not account.encrypted_credentials:
        return {}
    return store().decrypt(account.encrypted_credentials)


class ConnectorService:
    def __init__(self, session: Session) -> None:
        self.session = session

    def list(self, actor: Actor, provider: str | None = None) -> list[ConnectorAccount]:
        query = select(ConnectorAccount).where(ConnectorAccount.workspace_id == actor.workspace_id)
        if provider:
            query = query.where(ConnectorAccount.provider == provider)
        return list(
            self.session.scalars(query.order_by(ConnectorAccount.provider, ConnectorAccount.name))
        )

    def get(self, actor: Actor, account_id: UUID) -> ConnectorAccount:
        item = self.session.scalar(
            select(ConnectorAccount).where(
                ConnectorAccount.id == account_id,
                ConnectorAccount.workspace_id == actor.workspace_id,
            )
        )
        if item is None:
            raise AutopilotNotFound("Connected account was not found")
        return item

    def first(self, workspace_id: UUID, provider: str) -> ConnectorAccount | None:
        return self.session.scalar(
            select(ConnectorAccount)
            .where(
                ConnectorAccount.workspace_id == workspace_id,
                ConnectorAccount.provider == provider,
                ConnectorAccount.status == "connected",
            )
            .order_by(ConnectorAccount.created_at)
            .limit(1)
        )

    @staticmethod
    def _check(provider: str, mode: str, credentials: dict, settings: dict) -> None:
        if mode != "live":
            return
        needs = REQUIREMENTS[provider]
        missing = [k for k in needs["credentials"] if not credentials.get(k)] + [
            k for k in needs["settings"] if not settings.get(k)
        ]
        if missing:
            raise AutopilotConflict("Missing for live mode: " + ", ".join(missing))

    def create(self, actor: Actor, values: dict[str, object]) -> ConnectorAccount:
        require_manager(actor)
        credentials = dict(values.pop("credentials", None) or {})
        settings = dict(values.get("settings") or {})
        self._check(
            str(values["provider"]), str(values.get("mode", "simulation")), credentials, settings
        )
        if (
            values.get("mode") == "live"
            and values["provider"] in ("wordpress",)
            and not values.get("base_url")
        ):
            raise AutopilotConflict("The site address is required")
        taken = self.session.scalar(
            select(ConnectorAccount.id).where(
                ConnectorAccount.workspace_id == actor.workspace_id,
                ConnectorAccount.provider == values["provider"],
                ConnectorAccount.name == values["name"],
            )
        )
        if taken is not None:
            raise AutopilotConflict("A connector with this name already exists")
        item = ConnectorAccount(
            workspace_id=actor.workspace_id,
            created_by_user_id=actor.user_id,
            encrypted_credentials=store().encrypt(credentials) if credentials else None,
            **values,
        )
        self.session.add(item)
        self.session.flush()
        record_audit(
            self.session,
            actor.user_id,
            "connector_connected",
            "connector_account",
            item.id,
            {"provider": item.provider, "mode": item.mode, "workspace_id": str(actor.workspace_id)},
        )
        self.session.commit()
        return item

    def update(self, actor: Actor, account_id: UUID, values: dict[str, object]) -> ConnectorAccount:
        require_manager(actor)
        item = self.get(actor, account_id)
        credentials = values.pop("credentials", None)
        merged = {**secrets(item), **(credentials or {})}
        settings = dict(values.get("settings") or item.settings or {})
        self._check(item.provider, str(values.get("mode", item.mode)), merged, settings)
        for key, value in values.items():
            setattr(item, key, value)
        if credentials:
            item.encrypted_credentials = store().encrypt(merged)
        item.status = "connected"
        item.last_error = None
        self.session.commit()
        return item

    def delete(self, actor: Actor, account_id: UUID) -> None:
        require_manager(actor)
        item = self.get(actor, account_id)
        record_audit(
            self.session,
            actor.user_id,
            "connector_removed",
            "connector_account",
            item.id,
            {"provider": item.provider, "workspace_id": str(actor.workspace_id)},
        )
        self.session.delete(item)
        self.session.commit()

    def mark(self, item: ConnectorAccount, error: str | None) -> None:
        item.last_checked_at = utc_now()
        item.status = "error" if error else "connected"
        item.last_error = error[:1_000] if error else None
