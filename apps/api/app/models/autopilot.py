"""Marketing Autopilot: brands, social accounts and their publication queue, ad campaign
proposals and background AI jobs (content generation, recommendations, reports).

Every row belongs to one workspace. Publishing and anything with a financial effect (ad
activation, budget changes) only happens after a human with a managing role approves it.
"""

from datetime import datetime
from decimal import Decimal
from uuid import UUID, uuid4

from sqlalchemy import (
    JSON,
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.core.time import utc_now
from app.db.base import Base

SOCIAL_PLATFORMS = ("facebook", "instagram")
AD_OBJECTIVES = ("awareness", "traffic", "engagement", "leads", "sales", "app_promotion")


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


class MarketingBrand(Base):
    __tablename__ = "marketing_brands"
    __table_args__ = (
        CheckConstraint("status IN ('active', 'archived')", name="ck_marketing_brand_status"),
        UniqueConstraint("workspace_id", "name", name="uq_marketing_brand_name"),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    workspace_id: Mapped[UUID] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True
    )
    client_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("crm_clients.id", ondelete="SET NULL"), index=True
    )
    created_by: Mapped[UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    name: Mapped[str] = mapped_column(String(160), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False, default="")
    industry: Mapped[str] = mapped_column(String(160), nullable=False, default="")
    tone_of_voice: Mapped[str] = mapped_column(Text, nullable=False, default="")
    target_audience: Mapped[str] = mapped_column(Text, nullable=False, default="")
    products_services: Mapped[str] = mapped_column(Text, nullable=False, default="")
    business_goals: Mapped[str] = mapped_column(Text, nullable=False, default="")
    guidelines: Mapped[str] = mapped_column(Text, nullable=False, default="")
    words_to_avoid: Mapped[str] = mapped_column(Text, nullable=False, default="")
    default_hashtags: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    colors: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    fonts: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    logo_url: Mapped[str] = mapped_column(String(2048), nullable=False, default="")
    website: Mapped[str] = mapped_column(String(2048), nullable=False, default="")
    language: Mapped[str] = mapped_column(String(8), nullable=False, default="pt-PT")
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="active")
    created_at: Mapped[datetime] = _created()
    updated_at: Mapped[datetime] = _updated()


class MarketingBrandAsset(Base):
    __tablename__ = "marketing_brand_assets"
    __table_args__ = (
        CheckConstraint(
            "kind IN ('logo', 'image', 'video', 'font', 'template', 'document', 'other')",
            name="ck_marketing_brand_asset_kind",
        ),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    brand_id: Mapped[UUID] = mapped_column(
        ForeignKey("marketing_brands.id", ondelete="CASCADE"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    kind: Mapped[str] = mapped_column(String(16), nullable=False)
    locator: Mapped[str] = mapped_column(String(2048), nullable=False)
    notes: Mapped[str] = mapped_column(Text, nullable=False, default="")
    created_at: Mapped[datetime] = _created()


class SocialAccount(Base):
    """A business page/profile Kiko may publish to. `provider` is `simulation` (local, nothing
    leaves the machine) or `meta` (Graph API, only when META_INTEGRATION_ENABLED and a token
    exists). The page token is stored encrypted."""

    __tablename__ = "social_accounts"
    __table_args__ = (
        CheckConstraint(
            "platform IN ('facebook', 'instagram', 'linkedin', 'tiktok')",
            name="ck_social_platform",
        ),
        CheckConstraint(
            "provider IN ('simulation', 'meta', 'linkedin', 'tiktok')", name="ck_social_provider"
        ),
        CheckConstraint(
            "status IN ('connected', 'disconnected', 'error')", name="ck_social_status"
        ),
        UniqueConstraint(
            "workspace_id", "platform", "external_id", name="uq_social_account_external"
        ),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    workspace_id: Mapped[UUID] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True
    )
    brand_id: Mapped[UUID] = mapped_column(
        ForeignKey("marketing_brands.id", ondelete="CASCADE"), nullable=False, index=True
    )
    platform: Mapped[str] = mapped_column(String(16), nullable=False)
    provider: Mapped[str] = mapped_column(String(16), nullable=False, default="simulation")
    display_name: Mapped[str] = mapped_column(String(255), nullable=False)
    external_id: Mapped[str] = mapped_column(String(128), nullable=False)
    encrypted_token: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="connected")
    last_error: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = _created()
    updated_at: Mapped[datetime] = _updated()


class SocialPost(Base):
    """One piece of content queued for one account. Lifecycle:
    pending_approval -> approved -> (publishing) -> published | failed; or rejected/cancelled.
    Only `approved` posts whose time has come are published by the scheduler."""

    __tablename__ = "social_posts"
    __table_args__ = (
        CheckConstraint(
            "status IN ('pending_approval', 'approved', 'publishing', 'published', 'failed', "
            "'rejected', 'cancelled')",
            name="ck_social_post_status",
        ),
        UniqueConstraint("content_id", "social_account_id", name="uq_social_post_target"),
        Index("ix_social_posts_due", "status", "scheduled_for"),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    workspace_id: Mapped[UUID] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True
    )
    content_id: Mapped[UUID] = mapped_column(
        ForeignKey("marketing_content.id", ondelete="CASCADE"), nullable=False, index=True
    )
    social_account_id: Mapped[UUID] = mapped_column(
        ForeignKey("social_accounts.id", ondelete="CASCADE"), nullable=False, index=True
    )
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="pending_approval")
    scheduled_for: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    media_urls: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    requested_by: Mapped[UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    approved_by: Mapped[UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    external_post_id: Mapped[str | None] = mapped_column(String(255))
    permalink: Mapped[str | None] = mapped_column(String(2048))
    error_message: Mapped[str | None] = mapped_column(Text)
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    metrics_collected_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = _created()
    updated_at: Mapped[datetime] = _updated()


class AdCampaign(Base):
    """A paid campaign proposal. Kiko may draft it; submitting, activating, pausing and any
    budget change are human decisions recorded in the audit log."""

    __tablename__ = "ad_campaigns"
    __table_args__ = (
        CheckConstraint(
            "status IN ('draft', 'pending_approval', 'approved', 'active', 'paused', "
            "'completed', 'rejected')",
            name="ck_ad_campaign_status",
        ),
        CheckConstraint(
            "objective IN ('awareness', 'traffic', 'engagement', 'leads', 'sales', "
            "'app_promotion')",
            name="ck_ad_campaign_objective",
        ),
        CheckConstraint(
            "provider IN ('simulation', 'meta', 'google_ads')", name="ck_ad_campaign_provider"
        ),
        CheckConstraint("daily_budget >= 0 AND total_budget >= 0", name="ck_ad_campaign_budget"),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    workspace_id: Mapped[UUID] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True
    )
    brand_id: Mapped[UUID] = mapped_column(
        ForeignKey("marketing_brands.id", ondelete="CASCADE"), nullable=False, index=True
    )
    marketing_campaign_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("marketing_campaigns.id", ondelete="SET NULL"), index=True
    )
    created_by: Mapped[UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    objective: Mapped[str] = mapped_column(String(24), nullable=False)
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="draft")
    provider: Mapped[str] = mapped_column(String(16), nullable=False, default="simulation")
    currency: Mapped[str] = mapped_column(String(3), nullable=False, default="EUR")
    daily_budget: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False, default=0)
    total_budget: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False, default=0)
    starts_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    ends_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    audience: Mapped[dict[str, object]] = mapped_column(JSON, nullable=False, default=dict)
    placements: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    creatives: Mapped[list[dict[str, object]]] = mapped_column(JSON, nullable=False, default=list)
    rationale: Mapped[str] = mapped_column(Text, nullable=False, default="")
    external_id: Mapped[str | None] = mapped_column(String(255))
    spend: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False, default=0)
    latest_metrics: Mapped[dict[str, float]] = mapped_column(JSON, nullable=False, default=dict)
    approved_by: Mapped[UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    decision_note: Mapped[str | None] = mapped_column(Text)
    metrics_collected_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = _created()
    updated_at: Mapped[datetime] = _updated()


class AutopilotJob(Base):
    """Background work for the local model: content generation, recommendations, reports."""

    __tablename__ = "autopilot_jobs"
    __table_args__ = (
        CheckConstraint(
            "kind IN ('content_generation', 'recommendations', 'report', 'email_triage', "
            "'image_generation', 'goal_planning', 'goal_review', 'ticket_reply', "
            "'project_report', 'meeting_minutes', 'document_ocr')",
            name="ck_autopilot_job_kind",
        ),
        CheckConstraint(
            "status IN ('queued', 'running', 'completed', 'failed')",
            name="ck_autopilot_job_status",
        ),
        Index("ix_autopilot_jobs_workspace_created", "workspace_id", "created_at"),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    workspace_id: Mapped[UUID] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True
    )
    user_id: Mapped[UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    brand_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("marketing_brands.id", ondelete="CASCADE"), index=True
    )
    kind: Mapped[str] = mapped_column(String(32), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="queued")
    input_payload: Mapped[dict[str, object]] = mapped_column(
        "input", JSON, nullable=False, default=dict
    )
    result: Mapped[dict[str, object] | None] = mapped_column(JSON)
    error: Mapped[str | None] = mapped_column(Text)
    model: Mapped[str | None] = mapped_column(String(128))
    seen: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    created_at: Mapped[datetime] = _created()
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
