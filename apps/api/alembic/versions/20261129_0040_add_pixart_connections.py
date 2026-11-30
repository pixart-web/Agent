"""Workspace connections to Pixart products and the inbound event log.

A connection binds one Kiko workspace to one product organisation with scoped, encrypted
service credentials. Events from products are stored once per (application, event id).
"""

import sqlalchemy as sa

from alembic import op

revision = "20261129_0040"
down_revision = "20261129_0039"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "pixart_app_connections",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("application_id", sa.Uuid(), nullable=False),
        sa.Column("workspace_id", sa.Uuid(), nullable=False),
        sa.Column("external_ref", sa.String(length=200), nullable=True),
        sa.Column("scopes", sa.JSON(), nullable=False),
        sa.Column("credential_encrypted", sa.Text(), nullable=False),
        sa.Column("webhook_secret_encrypted", sa.Text(), nullable=False),
        sa.Column("status", sa.String(length=32), server_default="requires_setup", nullable=False),
        sa.Column("last_error", sa.String(length=500), nullable=True),
        sa.Column("last_checked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("credential_rotated_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_by_user_id", sa.Uuid(), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.ForeignKeyConstraint(["application_id"], ["pixart_applications.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["workspace_id"], ["workspaces.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["created_by_user_id"], ["users.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("application_id", "workspace_id", name="uq_pixart_connection_app_ws"),
    )
    op.create_index(
        "ix_pixart_app_connections_workspace_id", "pixart_app_connections", ["workspace_id"]
    )
    op.create_table(
        "pixart_app_events",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("connection_id", sa.Uuid(), nullable=False),
        sa.Column("event_id", sa.String(length=128), nullable=False),
        sa.Column("event_type", sa.String(length=128), nullable=False),
        sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "received_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column("payload", sa.JSON(), nullable=False),
        sa.ForeignKeyConstraint(
            ["connection_id"], ["pixart_app_connections.id"], ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("connection_id", "event_id", name="uq_pixart_event_once"),
    )
    op.create_index("ix_pixart_app_events_connection_id", "pixart_app_events", ["connection_id"])


def downgrade() -> None:
    op.drop_index("ix_pixart_app_events_connection_id", table_name="pixart_app_events")
    op.drop_table("pixart_app_events")
    op.drop_index("ix_pixart_app_connections_workspace_id", table_name="pixart_app_connections")
    op.drop_table("pixart_app_connections")
