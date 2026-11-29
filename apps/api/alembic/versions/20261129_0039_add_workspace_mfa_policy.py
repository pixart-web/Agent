"""Workspace policy: require two-factor authentication, with an enrolment grace period."""

import sqlalchemy as sa

from alembic import op

revision = "20261129_0039"
down_revision = "20261127_0038"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "workspaces",
        sa.Column("mfa_required", sa.Boolean(), server_default=sa.false(), nullable=False),
    )
    op.add_column(
        "workspaces",
        sa.Column("mfa_grace_days", sa.Integer(), server_default="7", nullable=False),
    )
    op.add_column(
        "workspaces", sa.Column("mfa_required_since", sa.DateTime(timezone=True), nullable=True)
    )
    op.create_check_constraint(
        "ck_workspaces_mfa_grace_days", "workspaces", "mfa_grace_days BETWEEN 0 AND 30"
    )


def downgrade() -> None:
    op.drop_constraint("ck_workspaces_mfa_grace_days", "workspaces", type_="check")
    op.drop_column("workspaces", "mfa_required_since")
    op.drop_column("workspaces", "mfa_grace_days")
    op.drop_column("workspaces", "mfa_required")
