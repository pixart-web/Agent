"""Marketing Autopilot: brands, social accounts and publication queue, ad campaign proposals,
background AI jobs, and Content Studio fields on marketing content.

Revision ID: 20261130_0041
Revises: 20261129_0040
Create Date: 2026-11-30 21:12:48.482519
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "20261130_0041"
down_revision: str | None = "20261129_0040"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "marketing_brands",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("workspace_id", sa.Uuid(), nullable=False),
        sa.Column("client_id", sa.Uuid(), nullable=True),
        sa.Column("created_by", sa.Uuid(), nullable=True),
        sa.Column("name", sa.String(length=160), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("industry", sa.String(length=160), nullable=False),
        sa.Column("tone_of_voice", sa.Text(), nullable=False),
        sa.Column("target_audience", sa.Text(), nullable=False),
        sa.Column("products_services", sa.Text(), nullable=False),
        sa.Column("business_goals", sa.Text(), nullable=False),
        sa.Column("guidelines", sa.Text(), nullable=False),
        sa.Column("words_to_avoid", sa.Text(), nullable=False),
        sa.Column("default_hashtags", sa.JSON(), nullable=False),
        sa.Column("colors", sa.JSON(), nullable=False),
        sa.Column("fonts", sa.JSON(), nullable=False),
        sa.Column("logo_url", sa.String(length=2048), nullable=False),
        sa.Column("website", sa.String(length=2048), nullable=False),
        sa.Column("language", sa.String(length=8), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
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
        sa.CheckConstraint("status IN ('active', 'archived')", name="ck_marketing_brand_status"),
        sa.ForeignKeyConstraint(["client_id"], ["crm_clients.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["created_by"], ["users.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["workspace_id"], ["workspaces.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("workspace_id", "name", name="uq_marketing_brand_name"),
    )
    op.create_index(
        op.f("ix_marketing_brands_client_id"), "marketing_brands", ["client_id"], unique=False
    )
    op.create_index(
        op.f("ix_marketing_brands_workspace_id"), "marketing_brands", ["workspace_id"], unique=False
    )
    op.create_table(
        "autopilot_jobs",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("workspace_id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("brand_id", sa.Uuid(), nullable=True),
        sa.Column("kind", sa.String(length=32), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("input", sa.JSON(), nullable=False),
        sa.Column("result", sa.JSON(), nullable=True),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column("model", sa.String(length=128), nullable=True),
        sa.Column("seen", sa.Boolean(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "kind IN ('content_generation', 'recommendations', 'report')",
            name="ck_autopilot_job_kind",
        ),
        sa.CheckConstraint(
            "status IN ('queued', 'running', 'completed', 'failed')", name="ck_autopilot_job_status"
        ),
        sa.ForeignKeyConstraint(["brand_id"], ["marketing_brands.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["workspace_id"], ["workspaces.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        op.f("ix_autopilot_jobs_brand_id"), "autopilot_jobs", ["brand_id"], unique=False
    )
    op.create_index(op.f("ix_autopilot_jobs_user_id"), "autopilot_jobs", ["user_id"], unique=False)
    op.create_index(
        "ix_autopilot_jobs_workspace_created",
        "autopilot_jobs",
        ["workspace_id", "created_at"],
        unique=False,
    )
    op.create_index(
        op.f("ix_autopilot_jobs_workspace_id"), "autopilot_jobs", ["workspace_id"], unique=False
    )
    op.create_table(
        "marketing_brand_assets",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("brand_id", sa.Uuid(), nullable=False),
        sa.Column("name", sa.String(length=255), nullable=False),
        sa.Column("kind", sa.String(length=16), nullable=False),
        sa.Column("locator", sa.String(length=2048), nullable=False),
        sa.Column("notes", sa.Text(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "kind IN ('logo', 'image', 'video', 'font', 'template', 'document', 'other')",
            name="ck_marketing_brand_asset_kind",
        ),
        sa.ForeignKeyConstraint(["brand_id"], ["marketing_brands.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        op.f("ix_marketing_brand_assets_brand_id"),
        "marketing_brand_assets",
        ["brand_id"],
        unique=False,
    )
    op.create_table(
        "social_accounts",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("workspace_id", sa.Uuid(), nullable=False),
        sa.Column("brand_id", sa.Uuid(), nullable=False),
        sa.Column("platform", sa.String(length=16), nullable=False),
        sa.Column("provider", sa.String(length=16), nullable=False),
        sa.Column("display_name", sa.String(length=255), nullable=False),
        sa.Column("external_id", sa.String(length=128), nullable=False),
        sa.Column("encrypted_token", sa.Text(), nullable=True),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("last_error", sa.Text(), nullable=True),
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
        sa.CheckConstraint("platform IN ('facebook', 'instagram')", name="ck_social_platform"),
        sa.CheckConstraint("provider IN ('simulation', 'meta')", name="ck_social_provider"),
        sa.CheckConstraint(
            "status IN ('connected', 'disconnected', 'error')", name="ck_social_status"
        ),
        sa.ForeignKeyConstraint(["brand_id"], ["marketing_brands.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["workspace_id"], ["workspaces.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "workspace_id", "platform", "external_id", name="uq_social_account_external"
        ),
    )
    op.create_index(
        op.f("ix_social_accounts_brand_id"), "social_accounts", ["brand_id"], unique=False
    )
    op.create_index(
        op.f("ix_social_accounts_workspace_id"), "social_accounts", ["workspace_id"], unique=False
    )
    op.create_table(
        "ad_campaigns",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("workspace_id", sa.Uuid(), nullable=False),
        sa.Column("brand_id", sa.Uuid(), nullable=False),
        sa.Column("marketing_campaign_id", sa.Uuid(), nullable=True),
        sa.Column("created_by", sa.Uuid(), nullable=True),
        sa.Column("name", sa.String(length=255), nullable=False),
        sa.Column("objective", sa.String(length=24), nullable=False),
        sa.Column("status", sa.String(length=24), nullable=False),
        sa.Column("provider", sa.String(length=16), nullable=False),
        sa.Column("currency", sa.String(length=3), nullable=False),
        sa.Column("daily_budget", sa.Numeric(precision=12, scale=2), nullable=False),
        sa.Column("total_budget", sa.Numeric(precision=12, scale=2), nullable=False),
        sa.Column("starts_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("ends_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("audience", sa.JSON(), nullable=False),
        sa.Column("placements", sa.JSON(), nullable=False),
        sa.Column("creatives", sa.JSON(), nullable=False),
        sa.Column("rationale", sa.Text(), nullable=False),
        sa.Column("external_id", sa.String(length=255), nullable=True),
        sa.Column("spend", sa.Numeric(precision=12, scale=2), nullable=False),
        sa.Column("latest_metrics", sa.JSON(), nullable=False),
        sa.Column("approved_by", sa.Uuid(), nullable=True),
        sa.Column("approved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("decision_note", sa.Text(), nullable=True),
        sa.Column("metrics_collected_at", sa.DateTime(timezone=True), nullable=True),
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
            "objective IN ('awareness', 'traffic', 'engagement', 'leads', 'sales', "
            "'app_promotion')",
            name="ck_ad_campaign_objective",
        ),
        sa.CheckConstraint("provider IN ('simulation', 'meta')", name="ck_ad_campaign_provider"),
        sa.CheckConstraint(
            "status IN ('draft', 'pending_approval', 'approved', 'active', 'paused', "
            "'completed', 'rejected')",
            name="ck_ad_campaign_status",
        ),
        sa.CheckConstraint("daily_budget >= 0 AND total_budget >= 0", name="ck_ad_campaign_budget"),
        sa.ForeignKeyConstraint(["approved_by"], ["users.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["brand_id"], ["marketing_brands.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["created_by"], ["users.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(
            ["marketing_campaign_id"], ["marketing_campaigns.id"], ondelete="SET NULL"
        ),
        sa.ForeignKeyConstraint(["workspace_id"], ["workspaces.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_ad_campaigns_brand_id"), "ad_campaigns", ["brand_id"], unique=False)
    op.create_index(
        op.f("ix_ad_campaigns_marketing_campaign_id"),
        "ad_campaigns",
        ["marketing_campaign_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_ad_campaigns_workspace_id"), "ad_campaigns", ["workspace_id"], unique=False
    )
    op.create_table(
        "social_posts",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("workspace_id", sa.Uuid(), nullable=False),
        sa.Column("content_id", sa.Uuid(), nullable=False),
        sa.Column("social_account_id", sa.Uuid(), nullable=False),
        sa.Column("status", sa.String(length=24), nullable=False),
        sa.Column("scheduled_for", sa.DateTime(timezone=True), nullable=False),
        sa.Column("media_urls", sa.JSON(), nullable=False),
        sa.Column("requested_by", sa.Uuid(), nullable=True),
        sa.Column("approved_by", sa.Uuid(), nullable=True),
        sa.Column("approved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("attempts", sa.Integer(), nullable=False),
        sa.Column("external_post_id", sa.String(length=255), nullable=True),
        sa.Column("permalink", sa.String(length=2048), nullable=True),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("published_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("metrics_collected_at", sa.DateTime(timezone=True), nullable=True),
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
            "status IN ('pending_approval', 'approved', 'publishing', 'published', 'failed', "
            "'rejected', 'cancelled')",
            name="ck_social_post_status",
        ),
        sa.ForeignKeyConstraint(["approved_by"], ["users.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["content_id"], ["marketing_content.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["requested_by"], ["users.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["social_account_id"], ["social_accounts.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["workspace_id"], ["workspaces.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("content_id", "social_account_id", name="uq_social_post_target"),
    )
    op.create_index(
        op.f("ix_social_posts_content_id"), "social_posts", ["content_id"], unique=False
    )
    op.create_index(
        "ix_social_posts_due", "social_posts", ["status", "scheduled_for"], unique=False
    )
    op.create_index(
        op.f("ix_social_posts_social_account_id"),
        "social_posts",
        ["social_account_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_social_posts_workspace_id"), "social_posts", ["workspace_id"], unique=False
    )
    op.add_column("marketing_campaigns", sa.Column("brand_id", sa.Uuid(), nullable=True))
    op.create_index(
        op.f("ix_marketing_campaigns_brand_id"), "marketing_campaigns", ["brand_id"], unique=False
    )
    op.create_foreign_key(
        "fk_marketing_campaigns_brand",
        "marketing_campaigns",
        "marketing_brands",
        ["brand_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.add_column("marketing_content", sa.Column("brand_id", sa.Uuid(), nullable=True))
    op.add_column(
        "marketing_content",
        sa.Column("format", sa.String(length=16), server_default="post", nullable=False),
    )
    op.add_column(
        "marketing_content", sa.Column("hashtags", sa.JSON(), server_default="[]", nullable=False)
    )
    op.add_column(
        "marketing_content",
        sa.Column("call_to_action", sa.String(length=255), server_default="", nullable=False),
    )
    op.add_column(
        "marketing_content", sa.Column("slides", sa.JSON(), server_default="[]", nullable=False)
    )
    op.add_column(
        "marketing_content", sa.Column("media_brief", sa.Text(), server_default="", nullable=False)
    )
    op.add_column("marketing_content", sa.Column("variant_group", sa.Uuid(), nullable=True))
    op.add_column(
        "marketing_content", sa.Column("variant_label", sa.String(length=32), nullable=True)
    )
    op.add_column("marketing_content", sa.Column("generated_by_job_id", sa.Uuid(), nullable=True))
    op.create_index(
        op.f("ix_marketing_content_brand_id"), "marketing_content", ["brand_id"], unique=False
    )
    op.create_index(
        op.f("ix_marketing_content_generated_by_job_id"),
        "marketing_content",
        ["generated_by_job_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_marketing_content_variant_group"),
        "marketing_content",
        ["variant_group"],
        unique=False,
    )
    op.create_foreign_key(
        "fk_marketing_content_brand",
        "marketing_content",
        "marketing_brands",
        ["brand_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_foreign_key(
        "fk_marketing_content_job",
        "marketing_content",
        "autopilot_jobs",
        ["generated_by_job_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_check_constraint(
        "ck_marketing_content_format",
        "marketing_content",
        "format IN ('post', 'carousel', 'story', 'reel', 'video', 'ad', 'article', 'email')",
    )


def downgrade() -> None:
    op.drop_constraint("ck_marketing_content_format", "marketing_content", type_="check")
    # WARNING: constraint name is None; this directive will fail as
    # rendered.  Add a name, or use a naming convention; see
    # https://alembic.sqlalchemy.org/en/latest/naming.html
    op.drop_constraint("fk_marketing_content_job", "marketing_content", type_="foreignkey")
    # WARNING: constraint name is None; this directive will fail as
    # rendered.  Add a name, or use a naming convention; see
    # https://alembic.sqlalchemy.org/en/latest/naming.html
    op.drop_constraint("fk_marketing_content_brand", "marketing_content", type_="foreignkey")
    op.drop_index(op.f("ix_marketing_content_variant_group"), table_name="marketing_content")
    op.drop_index(op.f("ix_marketing_content_generated_by_job_id"), table_name="marketing_content")
    op.drop_index(op.f("ix_marketing_content_brand_id"), table_name="marketing_content")
    op.drop_column("marketing_content", "generated_by_job_id")
    op.drop_column("marketing_content", "variant_label")
    op.drop_column("marketing_content", "variant_group")
    op.drop_column("marketing_content", "media_brief")
    op.drop_column("marketing_content", "slides")
    op.drop_column("marketing_content", "call_to_action")
    op.drop_column("marketing_content", "hashtags")
    op.drop_column("marketing_content", "format")
    op.drop_column("marketing_content", "brand_id")
    # WARNING: constraint name is None; this directive will fail as
    # rendered.  Add a name, or use a naming convention; see
    # https://alembic.sqlalchemy.org/en/latest/naming.html
    op.drop_constraint("fk_marketing_campaigns_brand", "marketing_campaigns", type_="foreignkey")
    op.drop_index(op.f("ix_marketing_campaigns_brand_id"), table_name="marketing_campaigns")
    op.drop_column("marketing_campaigns", "brand_id")
    op.drop_index(op.f("ix_social_posts_workspace_id"), table_name="social_posts")
    op.drop_index(op.f("ix_social_posts_social_account_id"), table_name="social_posts")
    op.drop_index("ix_social_posts_due", table_name="social_posts")
    op.drop_index(op.f("ix_social_posts_content_id"), table_name="social_posts")
    op.drop_table("social_posts")
    op.drop_index(op.f("ix_ad_campaigns_workspace_id"), table_name="ad_campaigns")
    op.drop_index(op.f("ix_ad_campaigns_marketing_campaign_id"), table_name="ad_campaigns")
    op.drop_index(op.f("ix_ad_campaigns_brand_id"), table_name="ad_campaigns")
    op.drop_table("ad_campaigns")
    op.drop_index(op.f("ix_social_accounts_workspace_id"), table_name="social_accounts")
    op.drop_index(op.f("ix_social_accounts_brand_id"), table_name="social_accounts")
    op.drop_table("social_accounts")
    op.drop_index(op.f("ix_marketing_brand_assets_brand_id"), table_name="marketing_brand_assets")
    op.drop_table("marketing_brand_assets")
    op.drop_index(op.f("ix_autopilot_jobs_workspace_id"), table_name="autopilot_jobs")
    op.drop_index("ix_autopilot_jobs_workspace_created", table_name="autopilot_jobs")
    op.drop_index(op.f("ix_autopilot_jobs_user_id"), table_name="autopilot_jobs")
    op.drop_index(op.f("ix_autopilot_jobs_brand_id"), table_name="autopilot_jobs")
    op.drop_table("autopilot_jobs")
    op.drop_index(op.f("ix_marketing_brands_workspace_id"), table_name="marketing_brands")
    op.drop_index(op.f("ix_marketing_brands_client_id"), table_name="marketing_brands")
    op.drop_table("marketing_brands")
