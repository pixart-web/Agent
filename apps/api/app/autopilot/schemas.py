from datetime import datetime
from decimal import Decimal
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

Platform = Literal["facebook", "instagram", "linkedin", "tiktok"]
StudioChannel = Literal["instagram", "facebook", "linkedin", "tiktok", "x", "blog", "email"]
ContentFormat = Literal["post", "carousel", "story", "reel", "video", "ad", "article", "email"]
AdObjective = Literal["awareness", "traffic", "engagement", "leads", "sales", "app_promotion"]
_HEX = r"^#[0-9A-Fa-f]{6}$"


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Read(BaseModel):
    model_config = ConfigDict(from_attributes=True)


# --- Brand Intelligence -------------------------------------------------------------------


class BrandInput(Strict):
    name: str = Field(min_length=1, max_length=160)
    client_id: UUID | None = None
    description: str = Field(default="", max_length=5_000)
    industry: str = Field(default="", max_length=160)
    tone_of_voice: str = Field(default="", max_length=2_000)
    target_audience: str = Field(default="", max_length=2_000)
    products_services: str = Field(default="", max_length=5_000)
    business_goals: str = Field(default="", max_length=2_000)
    guidelines: str = Field(default="", max_length=5_000)
    words_to_avoid: str = Field(default="", max_length=1_000)
    default_hashtags: list[str] = Field(default_factory=list, max_length=30)
    colors: list[str] = Field(default_factory=list, max_length=12)
    fonts: list[str] = Field(default_factory=list, max_length=6)
    logo_url: str = Field(default="", max_length=2_048)
    website: str = Field(default="", max_length=2_048)
    language: Literal["pt-PT", "en"] = "pt-PT"

    @field_validator("colors")
    @classmethod
    def hex_colors(cls, value: list[str]) -> list[str]:
        import re

        for item in value:
            if not re.match(_HEX, item):
                raise ValueError("Colours must be hex values such as #FF995F")
        return [item.upper() for item in value]

    @field_validator("default_hashtags")
    @classmethod
    def clean_hashtags(cls, value: list[str]) -> list[str]:
        return [normalise_hashtag(item) for item in value if normalise_hashtag(item)]

    @field_validator("logo_url", "website")
    @classmethod
    def web_url(cls, value: str) -> str:
        if value and not value.startswith(("https://", "http://")):
            raise ValueError("Use an http(s) address")
        return value


class BrandUpdate(BrandInput):
    name: str | None = Field(default=None, min_length=1, max_length=160)  # type: ignore[assignment]
    status: Literal["active", "archived"] | None = None


class BrandAssetInput(Strict):
    name: str = Field(min_length=1, max_length=255)
    kind: Literal["logo", "image", "video", "font", "template", "document", "other"]
    locator: str = Field(min_length=1, max_length=2_048)
    notes: str = Field(default="", max_length=1_000)


class BrandAssetRead(Read):
    id: UUID
    brand_id: UUID
    name: str
    kind: str
    locator: str
    notes: str
    created_at: datetime


class BrandRead(Read):
    id: UUID
    workspace_id: UUID
    client_id: UUID | None
    name: str
    description: str
    industry: str
    tone_of_voice: str
    target_audience: str
    products_services: str
    business_goals: str
    guidelines: str
    words_to_avoid: str
    default_hashtags: list[str]
    colors: list[str]
    fonts: list[str]
    logo_url: str
    website: str
    language: str
    status: str
    created_at: datetime
    updated_at: datetime


class BrandDetail(BrandRead):
    assets: list[BrandAssetRead]
    social_accounts: list["SocialAccountRead"]
    content_count: int
    campaign_count: int


# --- Content Studio -----------------------------------------------------------------------


class GenerationRequest(Strict):
    brand_id: UUID
    campaign_id: UUID | None = None
    brief: str = Field(min_length=10, max_length=4_000)
    mode: Literal["posts", "editorial_calendar"] = "posts"
    channels: list[StudioChannel] = Field(default_factory=lambda: ["instagram"], min_length=1)
    formats: list[ContentFormat] = Field(default_factory=lambda: ["post"], min_length=1)
    variants: int = Field(default=1, ge=1, le=3)
    pieces: int = Field(default=3, ge=1, le=12)
    start_date: datetime | None = None
    days: int = Field(default=14, ge=1, le=60)

    @model_validator(mode="after")
    def calendar_dates(self) -> "GenerationRequest":
        if self.start_date is not None and self.start_date.tzinfo is None:
            raise ValueError("start_date must include a timezone")
        return self


class BatchApproval(Strict):
    content_ids: list[UUID] = Field(min_length=1, max_length=100)
    decision: Literal["approve", "return_to_draft"] = "approve"
    reason: str | None = Field(default=None, max_length=1_000)


class BatchApprovalResult(BaseModel):
    approved: list[UUID]
    returned: list[UUID]
    skipped: dict[str, str]


class StudioContentRead(Read):
    id: UUID
    campaign_id: UUID
    brand_id: UUID | None
    content_type: str
    format: str
    channel: str
    title: str
    body: str
    hashtags: list[str]
    call_to_action: str
    slides: list[str]
    media_brief: str
    variant_group: UUID | None
    variant_label: str | None
    lifecycle_status: str
    scheduled_for: datetime | None
    generated_by_job_id: UUID | None
    created_at: datetime
    updated_at: datetime


class JobRead(Read):
    id: UUID
    brand_id: UUID | None
    kind: str
    status: str
    input_payload: dict[str, object]
    result: dict[str, object] | None
    error: str | None
    model: str | None
    created_at: datetime
    started_at: datetime | None
    completed_at: datetime | None


# --- Social Publisher ---------------------------------------------------------------------


class SocialAccountInput(Strict):
    brand_id: UUID
    platform: Platform
    display_name: str = Field(min_length=1, max_length=255)
    external_id: str = Field(min_length=1, max_length=128, pattern=r"^[A-Za-z0-9_.-]+$")
    provider: Literal["simulation", "meta", "linkedin", "tiktok"] = "simulation"
    access_token: str | None = Field(default=None, min_length=20, max_length=1_000)

    @model_validator(mode="after")
    def token_for_meta(self) -> "SocialAccountInput":
        if self.provider == "meta" and not self.access_token:
            raise ValueError("A page access token is required for Meta accounts")
        if self.provider == "simulation" and self.access_token:
            raise ValueError("Simulation accounts do not take a token")
        return self


class SocialAccountRead(Read):
    id: UUID
    brand_id: UUID
    platform: str
    provider: str
    display_name: str
    external_id: str
    status: str
    last_error: str | None
    created_at: datetime


class SchedulePostsInput(Strict):
    content_id: UUID
    social_account_ids: list[UUID] = Field(min_length=1, max_length=10)
    scheduled_for: datetime
    media_urls: list[str] = Field(default_factory=list, max_length=10)

    @field_validator("scheduled_for")
    @classmethod
    def aware(cls, value: datetime) -> datetime:
        if value.tzinfo is None:
            raise ValueError("scheduled_for must include a timezone")
        return value

    @field_validator("media_urls")
    @classmethod
    def https_media(cls, value: list[str]) -> list[str]:
        for item in value:
            if not item.startswith("https://"):
                raise ValueError("Media must be public https addresses")
        return value


class PostDecision(Strict):
    post_ids: list[UUID] = Field(min_length=1, max_length=100)
    decision: Literal["approve", "reject", "cancel", "retry"]
    reason: str | None = Field(default=None, max_length=1_000)


class SocialPostRead(Read):
    id: UUID
    content_id: UUID
    social_account_id: UUID
    status: str
    scheduled_for: datetime
    approved_by: UUID | None
    approved_at: datetime | None
    attempts: int
    external_post_id: str | None
    permalink: str | None
    error_message: str | None
    published_at: datetime | None
    created_at: datetime
    content_title: str = ""
    channel: str = ""
    platform: str = ""
    account_name: str = ""
    provider: str = ""


class DecisionResult(BaseModel):
    changed: list[UUID]
    skipped: dict[str, str]


# --- Ads Manager --------------------------------------------------------------------------


class Audience(Strict):
    locations: list[str] = Field(default_factory=lambda: ["PT"], max_length=25)
    age_min: int = Field(default=18, ge=13, le=65)
    age_max: int = Field(default=65, ge=13, le=65)
    genders: list[Literal["all", "female", "male"]] = Field(default_factory=lambda: ["all"])
    interests: list[str] = Field(default_factory=list, max_length=25)
    languages: list[str] = Field(default_factory=list, max_length=10)

    @model_validator(mode="after")
    def ages(self) -> "Audience":
        if self.age_min > self.age_max:
            raise ValueError("age_min cannot exceed age_max")
        return self


class Creative(Strict):
    content_id: UUID | None = None
    headline: str = Field(min_length=1, max_length=120)
    primary_text: str = Field(min_length=1, max_length=2_000)
    call_to_action: str = Field(default="LEARN_MORE", max_length=40)
    destination_url: str | None = Field(default=None, max_length=2_048)


class AdCampaignInput(Strict):
    brand_id: UUID
    marketing_campaign_id: UUID | None = None
    name: str = Field(min_length=1, max_length=255)
    objective: AdObjective
    daily_budget: Decimal = Field(ge=0, le=100_000, decimal_places=2)
    total_budget: Decimal = Field(default=Decimal("0"), ge=0, le=10_000_000, decimal_places=2)
    currency: str = Field(default="EUR", pattern=r"^[A-Z]{3}$")
    starts_at: datetime | None = None
    ends_at: datetime | None = None
    audience: Audience = Field(default_factory=Audience)
    placements: list[Literal["facebook_feed", "instagram_feed", "stories", "reels"]] = Field(
        default_factory=lambda: ["facebook_feed", "instagram_feed"]
    )
    creatives: list[Creative] = Field(default_factory=list, max_length=10)
    rationale: str = Field(default="", max_length=4_000)
    provider: Literal["simulation", "meta", "google_ads"] = "simulation"

    @model_validator(mode="after")
    def dates(self) -> "AdCampaignInput":
        for item in (self.starts_at, self.ends_at):
            if item is not None and item.tzinfo is None:
                raise ValueError("Campaign dates must include a timezone")
        if self.starts_at and self.ends_at and self.ends_at <= self.starts_at:
            raise ValueError("ends_at must be after starts_at")
        return self


class AdCampaignUpdate(Strict):
    """Edits allowed while the proposal is a draft or was rejected."""

    name: str | None = Field(default=None, min_length=1, max_length=255)
    objective: AdObjective | None = None
    starts_at: datetime | None = None
    ends_at: datetime | None = None
    audience: Audience | None = None
    placements: list[Literal["facebook_feed", "instagram_feed", "stories", "reels"]] | None = None
    creatives: list[Creative] | None = None
    rationale: str | None = Field(default=None, max_length=4_000)
    daily_budget: Decimal | None = Field(default=None, ge=0, le=100_000, decimal_places=2)
    total_budget: Decimal | None = Field(default=None, ge=0, le=10_000_000, decimal_places=2)


class AdDecision(Strict):
    action: Literal["submit", "approve", "reject", "activate", "pause", "complete"]
    note: str | None = Field(default=None, max_length=1_000)


class BudgetChange(Strict):
    daily_budget: Decimal = Field(ge=0, le=100_000, decimal_places=2)
    total_budget: Decimal | None = Field(default=None, ge=0, le=10_000_000, decimal_places=2)
    note: str = Field(min_length=3, max_length=1_000)


class AdCampaignRead(Read):
    id: UUID
    brand_id: UUID
    marketing_campaign_id: UUID | None
    name: str
    objective: str
    status: str
    provider: str
    currency: str
    daily_budget: Decimal
    total_budget: Decimal
    starts_at: datetime | None
    ends_at: datetime | None
    audience: dict[str, object]
    placements: list[str]
    creatives: list[dict[str, object]]
    rationale: str
    external_id: str | None
    spend: Decimal
    approved_by: UUID | None
    approved_at: datetime | None
    decision_note: str | None
    created_at: datetime
    updated_at: datetime


# --- Performance Intelligence -------------------------------------------------------------


class MetricTotals(BaseModel):
    reach: float = 0
    impressions: float = 0
    engagement: float = 0
    clicks: float = 0
    conversions: float = 0
    spend: float = 0
    engagement_rate: float | None = None
    ctr: float | None = None
    cpc: float | None = None
    cpm: float | None = None
    cost_per_conversion: float | None = None


class CampaignPerformance(BaseModel):
    campaign_id: UUID
    name: str
    kind: Literal["organic", "paid"]
    totals: MetricTotals


class ContentPerformance(BaseModel):
    content_id: UUID
    title: str
    channel: str
    format: str
    totals: MetricTotals


class PerformanceSummary(BaseModel):
    brand_id: UUID | None
    period_start: datetime
    period_end: datetime
    totals: MetricTotals
    campaigns: list[CampaignPerformance]
    top_content: list[ContentPerformance]
    published_posts: int
    failed_posts: int
    active_ads: int
    simulated: bool


class InsightRequest(Strict):
    brand_id: UUID
    period_start: datetime | None = None
    period_end: datetime | None = None


def normalise_hashtag(value: str) -> str:
    cleaned = "".join(ch for ch in value.strip().lstrip("#") if ch.isalnum() or ch == "_")
    return f"#{cleaned[:60]}" if cleaned else ""


BrandDetail.model_rebuild()
