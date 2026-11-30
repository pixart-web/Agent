"""Email triage, reminders, CRM proposals and follow-ups, workspace teams, Kiko Embedded
requests; Autopilot jobs gain the email_triage and image_generation kinds.

Revision ID: 20261201_0042
Revises: 20261130_0041
Create Date: 2026-11-30 23:00:50.638574
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "20261201_0042"
down_revision: str | None = "20261130_0041"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.drop_constraint("ck_autopilot_job_kind", "autopilot_jobs", type_="check")
    op.create_check_constraint(
        "ck_autopilot_job_kind",
        "autopilot_jobs",
        "kind IN ('content_generation', 'recommendations', 'report', 'email_triage', "
        "'image_generation')",
    )
    op.create_table(
        "reminders",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("workspace_id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("title", sa.String(length=255), nullable=False),
        sa.Column("notes", sa.Text(), nullable=False),
        sa.Column("remind_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("related_type", sa.String(length=32), nullable=True),
        sa.Column("related_id", sa.Uuid(), nullable=True),
        sa.Column("href", sa.String(length=512), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "status IN ('pending', 'notified', 'done', 'dismissed')", name="ck_reminder_status"
        ),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["workspace_id"], ["workspaces.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_reminders_due", "reminders", ["status", "remind_at"], unique=False)
    op.create_index(op.f("ix_reminders_user_id"), "reminders", ["user_id"], unique=False)
    op.create_index(op.f("ix_reminders_workspace_id"), "reminders", ["workspace_id"], unique=False)
    op.create_table(
        "workspace_teams",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("workspace_id", sa.Uuid(), nullable=False),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("lead_user_id", sa.Uuid(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["lead_user_id"], ["users.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["workspace_id"], ["workspaces.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("workspace_id", "name", name="uq_workspace_team_name"),
    )
    op.create_index(
        op.f("ix_workspace_teams_workspace_id"), "workspace_teams", ["workspace_id"], unique=False
    )
    op.create_table(
        "workspace_team_members",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("team_id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["team_id"], ["workspace_teams.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("team_id", "user_id", name="uq_workspace_team_member"),
    )
    op.create_index(
        op.f("ix_workspace_team_members_team_id"),
        "workspace_team_members",
        ["team_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_workspace_team_members_user_id"),
        "workspace_team_members",
        ["user_id"],
        unique=False,
    )
    op.create_table(
        "email_triage",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("workspace_id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("account_id", sa.Uuid(), nullable=False),
        sa.Column("message_id", sa.String(length=255), nullable=False),
        sa.Column("thread_id", sa.String(length=255), nullable=False),
        sa.Column("subject", sa.String(length=500), nullable=False),
        sa.Column("sender", sa.String(length=320), nullable=False),
        sa.Column("received_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("summary", sa.Text(), nullable=False),
        sa.Column("importance", sa.String(length=8), nullable=False),
        sa.Column("category", sa.String(length=24), nullable=False),
        sa.Column("needs_reply", sa.Boolean(), nullable=False),
        sa.Column("suggested_action", sa.Text(), nullable=False),
        sa.Column("handled", sa.Boolean(), nullable=False),
        sa.Column("command_id", sa.Uuid(), nullable=True),
        sa.Column("model", sa.String(length=128), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "category IN ('customer_request', 'sales_lead', 'support', 'invoice', 'meeting', "
            "'newsletter', 'internal', 'personal', 'other')",
            name="ck_email_triage_category",
        ),
        sa.CheckConstraint(
            "importance IN ('high', 'normal', 'low')", name="ck_email_triage_importance"
        ),
        sa.ForeignKeyConstraint(["command_id"], ["commands.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["workspace_id"], ["workspaces.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "workspace_id", "account_id", "message_id", name="uq_email_triage_message"
        ),
    )
    op.create_index(
        op.f("ix_email_triage_command_id"), "email_triage", ["command_id"], unique=False
    )
    op.create_index(
        op.f("ix_email_triage_workspace_id"), "email_triage", ["workspace_id"], unique=False
    )
    op.create_index(
        "ix_email_triage_workspace_reply",
        "email_triage",
        ["workspace_id", "needs_reply"],
        unique=False,
    )
    op.create_table(
        "embedded_requests",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("connection_id", sa.Uuid(), nullable=False),
        sa.Column("request_id", sa.String(length=128), nullable=False),
        sa.Column("objective", sa.Text(), nullable=False),
        sa.Column("command_id", sa.Uuid(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["command_id"], ["commands.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(
            ["connection_id"], ["pixart_app_connections.id"], ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("connection_id", "request_id", name="uq_embedded_request"),
    )
    op.create_index(
        op.f("ix_embedded_requests_command_id"), "embedded_requests", ["command_id"], unique=False
    )
    op.create_index(
        op.f("ix_embedded_requests_connection_id"),
        "embedded_requests",
        ["connection_id"],
        unique=False,
    )
    op.create_table(
        "crm_proposals",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("workspace_id", sa.Uuid(), nullable=False),
        sa.Column("client_id", sa.Uuid(), nullable=False),
        sa.Column("opportunity_id", sa.Uuid(), nullable=True),
        sa.Column("owner_user_id", sa.Uuid(), nullable=False),
        sa.Column("title", sa.String(length=255), nullable=False),
        sa.Column("reference", sa.String(length=64), nullable=False),
        sa.Column("amount", sa.Numeric(precision=14, scale=2), nullable=False),
        sa.Column("currency", sa.String(length=3), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("document_url", sa.String(length=2048), nullable=False),
        sa.Column("notes", sa.Text(), nullable=False),
        sa.Column("sent_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("valid_until", sa.DateTime(timezone=True), nullable=True),
        sa.Column("follow_up_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("decided_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "status IN ('draft', 'sent', 'accepted', 'rejected', 'expired')",
            name="ck_crm_proposal_status",
        ),
        sa.CheckConstraint("amount >= 0", name="ck_crm_proposal_amount"),
        sa.ForeignKeyConstraint(["client_id"], ["crm_clients.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["opportunity_id"], ["crm_opportunities.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["owner_user_id"], ["users.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["workspace_id"], ["workspaces.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        op.f("ix_crm_proposals_client_id"), "crm_proposals", ["client_id"], unique=False
    )
    op.create_index(
        "ix_crm_proposals_follow_up",
        "crm_proposals",
        ["workspace_id", "status", "follow_up_at"],
        unique=False,
    )
    op.create_index(
        op.f("ix_crm_proposals_opportunity_id"), "crm_proposals", ["opportunity_id"], unique=False
    )
    op.create_index(
        op.f("ix_crm_proposals_workspace_id"), "crm_proposals", ["workspace_id"], unique=False
    )
    op.add_column(
        "crm_opportunities",
        sa.Column("next_follow_up_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index(
        op.f("ix_crm_opportunities_next_follow_up_at"),
        "crm_opportunities",
        ["next_follow_up_at"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_constraint("ck_autopilot_job_kind", "autopilot_jobs", type_="check")
    op.create_check_constraint(
        "ck_autopilot_job_kind",
        "autopilot_jobs",
        "kind IN ('content_generation', 'recommendations', 'report')",
    )
    op.drop_index(op.f("ix_crm_opportunities_next_follow_up_at"), table_name="crm_opportunities")
    op.drop_column("crm_opportunities", "next_follow_up_at")
    op.drop_index(op.f("ix_crm_proposals_workspace_id"), table_name="crm_proposals")
    op.drop_index(op.f("ix_crm_proposals_opportunity_id"), table_name="crm_proposals")
    op.drop_index("ix_crm_proposals_follow_up", table_name="crm_proposals")
    op.drop_index(op.f("ix_crm_proposals_client_id"), table_name="crm_proposals")
    op.drop_table("crm_proposals")
    op.drop_index(op.f("ix_embedded_requests_connection_id"), table_name="embedded_requests")
    op.drop_index(op.f("ix_embedded_requests_command_id"), table_name="embedded_requests")
    op.drop_table("embedded_requests")
    op.drop_index("ix_email_triage_workspace_reply", table_name="email_triage")
    op.drop_index(op.f("ix_email_triage_workspace_id"), table_name="email_triage")
    op.drop_index(op.f("ix_email_triage_command_id"), table_name="email_triage")
    op.drop_table("email_triage")
    op.drop_index(op.f("ix_workspace_team_members_user_id"), table_name="workspace_team_members")
    op.drop_index(op.f("ix_workspace_team_members_team_id"), table_name="workspace_team_members")
    op.drop_table("workspace_team_members")
    op.drop_index(op.f("ix_workspace_teams_workspace_id"), table_name="workspace_teams")
    op.drop_table("workspace_teams")
    op.drop_index(op.f("ix_reminders_workspace_id"), table_name="reminders")
    op.drop_index(op.f("ix_reminders_user_id"), table_name="reminders")
    op.drop_index("ix_reminders_due", table_name="reminders")
    op.drop_table("reminders")
