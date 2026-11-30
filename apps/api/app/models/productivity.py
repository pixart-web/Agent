"""Productivity and commercial follow-up: email triage, reminders, CRM proposals and teams."""

from datetime import datetime
from decimal import Decimal
from uuid import UUID, uuid4

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.core.time import utc_now
from app.db.base import Base


def _created() -> Mapped[datetime]:
    return mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now, server_default=func.now()
    )


def _updated() -> Mapped[datetime]:
    return mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=utc_now,
        server_default=func.now(),
        onupdate=utc_now,
    )


class EmailTriage(Base):
    """The local model's reading of one inbox message: summary, importance, kind of request
    and whether it still needs a reply. Kept per workspace and provider message id."""

    __tablename__ = "email_triage"
    __table_args__ = (
        CheckConstraint(
            "importance IN ('high', 'normal', 'low')", name="ck_email_triage_importance"
        ),
        CheckConstraint(
            "category IN ('customer_request', 'sales_lead', 'support', 'invoice', 'meeting', "
            "'newsletter', 'internal', 'personal', 'other')",
            name="ck_email_triage_category",
        ),
        UniqueConstraint(
            "workspace_id", "account_id", "message_id", name="uq_email_triage_message"
        ),
        Index("ix_email_triage_workspace_reply", "workspace_id", "needs_reply"),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    workspace_id: Mapped[UUID] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True
    )
    user_id: Mapped[UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    account_id: Mapped[UUID] = mapped_column(nullable=False)
    message_id: Mapped[str] = mapped_column(String(255), nullable=False)
    thread_id: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    subject: Mapped[str] = mapped_column(String(500), nullable=False, default="")
    sender: Mapped[str] = mapped_column(String(320), nullable=False, default="")
    received_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    summary: Mapped[str] = mapped_column(Text, nullable=False, default="")
    importance: Mapped[str] = mapped_column(String(8), nullable=False, default="normal")
    category: Mapped[str] = mapped_column(String(24), nullable=False, default="other")
    needs_reply: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    suggested_action: Mapped[str] = mapped_column(Text, nullable=False, default="")
    handled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    command_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("commands.id", ondelete="SET NULL"), index=True
    )
    model: Mapped[str | None] = mapped_column(String(128))
    created_at: Mapped[datetime] = _created()
    updated_at: Mapped[datetime] = _updated()


class Reminder(Base):
    __tablename__ = "reminders"
    __table_args__ = (
        CheckConstraint(
            "status IN ('pending', 'notified', 'done', 'dismissed')", name="ck_reminder_status"
        ),
        Index("ix_reminders_due", "status", "remind_at"),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    workspace_id: Mapped[UUID] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True
    )
    user_id: Mapped[UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    notes: Mapped[str] = mapped_column(Text, nullable=False, default="")
    remind_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="pending")
    related_type: Mapped[str | None] = mapped_column(String(32))
    related_id: Mapped[UUID | None] = mapped_column()
    href: Mapped[str | None] = mapped_column(String(512))
    created_at: Mapped[datetime] = _created()
    updated_at: Mapped[datetime] = _updated()


class CrmProposal(Base):
    __tablename__ = "crm_proposals"
    __table_args__ = (
        CheckConstraint(
            "status IN ('draft', 'sent', 'accepted', 'rejected', 'expired')",
            name="ck_crm_proposal_status",
        ),
        CheckConstraint("amount >= 0", name="ck_crm_proposal_amount"),
        Index("ix_crm_proposals_follow_up", "workspace_id", "status", "follow_up_at"),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    workspace_id: Mapped[UUID] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True
    )
    client_id: Mapped[UUID] = mapped_column(
        ForeignKey("crm_clients.id", ondelete="CASCADE"), nullable=False, index=True
    )
    opportunity_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("crm_opportunities.id", ondelete="SET NULL"), index=True
    )
    owner_user_id: Mapped[UUID] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    reference: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    amount: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False, default=0)
    currency: Mapped[str] = mapped_column(String(3), nullable=False, default="EUR")
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="draft")
    document_url: Mapped[str] = mapped_column(String(2048), nullable=False, default="")
    notes: Mapped[str] = mapped_column(Text, nullable=False, default="")
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    valid_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    follow_up_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = _created()
    updated_at: Mapped[datetime] = _updated()


class WorkspaceTeam(Base):
    __tablename__ = "workspace_teams"
    __table_args__ = (UniqueConstraint("workspace_id", "name", name="uq_workspace_team_name"),)

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    workspace_id: Mapped[UUID] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False, default="")
    lead_user_id: Mapped[UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    created_at: Mapped[datetime] = _created()


class WorkspaceTeamMember(Base):
    __tablename__ = "workspace_team_members"
    __table_args__ = (UniqueConstraint("team_id", "user_id", name="uq_workspace_team_member"),)

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    team_id: Mapped[UUID] = mapped_column(
        ForeignKey("workspace_teams.id", ondelete="CASCADE"), nullable=False, index=True
    )
    user_id: Mapped[UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    created_at: Mapped[datetime] = _created()


class EmbeddedRequest(Base):
    """A signed request from a connected Pixart product asking Kiko to do something
    (Kiko Embedded). It becomes a normal command in the connection's workspace, so the same
    planning, approval and audit rules apply."""

    __tablename__ = "embedded_requests"
    __table_args__ = (UniqueConstraint("connection_id", "request_id", name="uq_embedded_request"),)

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    connection_id: Mapped[UUID] = mapped_column(
        ForeignKey("pixart_app_connections.id", ondelete="CASCADE"), nullable=False, index=True
    )
    request_id: Mapped[str] = mapped_column(String(128), nullable=False)
    objective: Mapped[str] = mapped_column(Text, nullable=False)
    command_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("commands.id", ondelete="SET NULL"), index=True
    )
    created_at: Mapped[datetime] = _created()
