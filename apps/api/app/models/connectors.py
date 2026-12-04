"""Connected services (WhatsApp, Portuguese invoicing, WordPress/WooCommerce, cloud files),
WhatsApp messages and meetings with local transcription."""

from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import (
    JSON,
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.models.productivity import _created, _updated

CONNECTOR_PROVIDERS = (
    "whatsapp",
    "invoicexpress",
    "moloni",
    "vendus",
    "wordpress",
    "google_drive",
    "onedrive",
    "dropbox",
)


class ConnectorAccount(Base):
    __tablename__ = "connector_accounts"
    __table_args__ = (
        CheckConstraint(
            "provider IN (" + ", ".join(f"'{p}'" for p in CONNECTOR_PROVIDERS) + ")",
            name="ck_connector_account_provider",
        ),
        CheckConstraint("mode IN ('live', 'simulation')", name="ck_connector_account_mode"),
        CheckConstraint(
            "status IN ('connected', 'error', 'disconnected')", name="ck_connector_account_status"
        ),
        UniqueConstraint("workspace_id", "provider", "name", name="uq_connector_account_name"),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    workspace_id: Mapped[UUID] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True
    )
    provider: Mapped[str] = mapped_column(String(24), nullable=False)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    mode: Mapped[str] = mapped_column(String(16), nullable=False, default="simulation")
    base_url: Mapped[str] = mapped_column(String(512), nullable=False, default="")
    external_id: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    settings: Mapped[dict[str, object]] = mapped_column(JSON, nullable=False, default=dict)
    encrypted_credentials: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="connected")
    last_error: Mapped[str | None] = mapped_column(Text)
    last_checked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_by_user_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )
    created_at: Mapped[datetime] = _created()
    updated_at: Mapped[datetime] = _updated()


class WhatsAppMessage(Base):
    __tablename__ = "whatsapp_messages"
    __table_args__ = (
        CheckConstraint(
            "direction IN ('inbound', 'outbound')", name="ck_whatsapp_message_direction"
        ),
        UniqueConstraint("account_id", "provider_message_id", name="uq_whatsapp_message_once"),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    workspace_id: Mapped[UUID] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True
    )
    account_id: Mapped[UUID] = mapped_column(
        ForeignKey("connector_accounts.id", ondelete="CASCADE"), nullable=False, index=True
    )
    direction: Mapped[str] = mapped_column(String(16), nullable=False)
    provider_message_id: Mapped[str] = mapped_column(String(255), nullable=False)
    contact_number: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    contact_name: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    body: Mapped[str] = mapped_column(Text, nullable=False, default="")
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="received")
    simulated: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    ticket_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("support_tickets.id", ondelete="SET NULL")
    )
    command_id: Mapped[UUID | None] = mapped_column(ForeignKey("commands.id", ondelete="SET NULL"))
    created_at: Mapped[datetime] = _created()


class Meeting(Base):
    __tablename__ = "meetings"
    __table_args__ = (
        CheckConstraint(
            "status IN ('uploaded', 'processing', 'completed', 'failed')",
            name="ck_meeting_status",
        ),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    workspace_id: Mapped[UUID] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True
    )
    user_id: Mapped[UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    client_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("crm_clients.id", ondelete="SET NULL"), index=True
    )
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    held_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    audio_path: Mapped[str | None] = mapped_column(String(1024))
    duration_seconds: Mapped[int | None] = mapped_column(Integer)
    language: Mapped[str] = mapped_column(String(8), nullable=False, default="pt")
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="uploaded")
    transcript: Mapped[str] = mapped_column(Text, nullable=False, default="")
    summary: Mapped[str] = mapped_column(Text, nullable=False, default="")
    decisions: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    action_items: Mapped[list[dict[str, object]]] = mapped_column(
        JSON, nullable=False, default=list
    )
    error: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = _created()
    updated_at: Mapped[datetime] = _updated()
