"""Marketing Autopilot service: Brand Intelligence, Content Studio, Social Publisher, Ads
Manager and Performance Intelligence.

Human control (owner's rules): creating, analysing, preparing and planning are automatic;
publishing, activating ads, changing budgets and anything financial require a human with a
managing role (owner, admin, manager). Every such decision is written to the audit log.
"""

import contextlib
import json
import logging
from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import Decimal
from uuid import UUID, uuid4

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.ai.base import LLMProvider
from app.ai.exceptions import AIError
from app.autopilot import ai
from app.autopilot.providers import (
    AdCampaignPayload,
    PostPayload,
    ProviderError,
    ads_provider,
    social_provider,
)
from app.autopilot.schemas import (
    AdCampaignInput,
    AdCampaignUpdate,
    AdDecision,
    BatchApproval,
    BatchApprovalResult,
    BrandAssetInput,
    BrandInput,
    BrandUpdate,
    BudgetChange,
    CampaignPerformance,
    ContentPerformance,
    DecisionResult,
    GenerationRequest,
    MetricTotals,
    PerformanceSummary,
    PostDecision,
    SchedulePostsInput,
    SocialAccountInput,
    normalise_hashtag,
)
from app.core.config import Settings, get_settings
from app.core.time import utc_now
from app.integrations.email.credentials import FernetSecretStore
from app.models.autopilot import (
    AdCampaign,
    AutopilotJob,
    MarketingBrand,
    MarketingBrandAsset,
    SocialAccount,
    SocialPost,
)
from app.models.client_management import CrmClient
from app.models.knowledge import WorkspaceMember
from app.models.marketing import (
    MarketingAsset,
    MarketingCampaign,
    MarketingContent,
    MarketingContentHistory,
    MarketingPerformanceMetric,
    MarketingPublication,
)
from app.models.user import User
from app.workspaces.security_service import record_audit

logger = logging.getLogger(__name__)

MANAGING_ROLES = frozenset({"owner", "admin", "manager"})
METRICS = ("reach", "impressions", "engagement", "clicks", "conversions")
MAX_PUBLISH_ATTEMPTS = 3
CONTENT_TYPE_FOR_FORMAT = {
    "post": "social_post",
    "carousel": "social_post",
    "story": "social_post",
    "reel": "video",
    "video": "video",
    "ad": "social_post",
    "article": "article",
    "email": "email",
}


def _extra_handlers():
    from app.autonomy.jobs import JOB_HANDLERS  # noqa: PLC0415

    return JOB_HANDLERS


class AutopilotError(Exception):
    status_code = 422


class AutopilotNotFound(AutopilotError):
    status_code = 404


class AutopilotConflict(AutopilotError):
    status_code = 409


class AutopilotForbidden(AutopilotError):
    status_code = 403


@dataclass(frozen=True)
class Actor:
    user_id: UUID
    workspace_id: UUID
    role: str

    @property
    def manages(self) -> bool:
        return self.role in MANAGING_ROLES


def _aware(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    return value if value.tzinfo else value.replace(tzinfo=utc_now().tzinfo)


class AutopilotService:
    def __init__(self, session: Session, settings: Settings | None = None) -> None:
        self.session = session
        self.settings = settings or get_settings()

    # --- access -------------------------------------------------------------------------

    def actor(self, user: User) -> Actor:
        if user.active_workspace_id is None:
            raise AutopilotError("An active workspace is required")
        role = self.session.scalar(
            select(WorkspaceMember.role).where(
                WorkspaceMember.workspace_id == user.active_workspace_id,
                WorkspaceMember.user_id == user.id,
            )
        )
        if role is None:
            raise AutopilotNotFound("Workspace was not found")
        return Actor(user.id, user.active_workspace_id, role)

    @staticmethod
    def _require_manager(actor: Actor, what: str) -> None:
        if not actor.manages:
            raise AutopilotForbidden(f"Only an owner, admin or manager can {what}")

    @staticmethod
    def _require_editor(actor: Actor) -> None:
        if actor.role == "viewer":
            raise AutopilotForbidden("Workspace edit permission is required")

    def _audit(self, actor: Actor, event: str, kind: str, resource: UUID, **details) -> None:
        record_audit(
            self.session,
            actor.user_id,
            event,
            kind,
            resource,
            {"workspace_id": str(actor.workspace_id), **details},
        )

    # --- Brand Intelligence -------------------------------------------------------------

    def brand(self, actor: Actor, brand_id: UUID) -> MarketingBrand:
        brand = self.session.scalar(
            select(MarketingBrand).where(
                MarketingBrand.id == brand_id, MarketingBrand.workspace_id == actor.workspace_id
            )
        )
        if brand is None:
            raise AutopilotNotFound("Brand was not found")
        return brand

    def list_brands(self, actor: Actor, include_archived: bool = False) -> list[MarketingBrand]:
        query = select(MarketingBrand).where(MarketingBrand.workspace_id == actor.workspace_id)
        if not include_archived:
            query = query.where(MarketingBrand.status == "active")
        return list(self.session.scalars(query.order_by(MarketingBrand.name)))

    def _check_client(self, actor: Actor, client_id: UUID | None) -> None:
        if client_id is None:
            return
        found = self.session.scalar(
            select(CrmClient.id).where(
                CrmClient.id == client_id, CrmClient.workspace_id == actor.workspace_id
            )
        )
        if found is None:
            raise AutopilotNotFound("Client was not found")

    def create_brand(self, actor: Actor, value: BrandInput) -> MarketingBrand:
        self._require_editor(actor)
        self._check_client(actor, value.client_id)
        if self.session.scalar(
            select(MarketingBrand.id).where(
                MarketingBrand.workspace_id == actor.workspace_id,
                func.lower(MarketingBrand.name) == value.name.strip().lower(),
            )
        ):
            raise AutopilotConflict("A brand with this name already exists")
        brand = MarketingBrand(
            workspace_id=actor.workspace_id,
            created_by=actor.user_id,
            **{**value.model_dump(), "name": value.name.strip()},
        )
        self.session.add(brand)
        self.session.flush()
        self._audit(actor, "autopilot.brand_created", "marketing_brand", brand.id, name=brand.name)
        self.session.commit()
        return brand

    def update_brand(self, actor: Actor, brand_id: UUID, value: BrandUpdate) -> MarketingBrand:
        self._require_editor(actor)
        brand = self.brand(actor, brand_id)
        changes = value.model_dump(exclude_unset=True)
        if "client_id" in changes:
            self._check_client(actor, changes["client_id"])
        if changes.get("name"):
            changes["name"] = changes["name"].strip()
            clash = self.session.scalar(
                select(MarketingBrand.id).where(
                    MarketingBrand.workspace_id == actor.workspace_id,
                    func.lower(MarketingBrand.name) == changes["name"].lower(),
                    MarketingBrand.id != brand.id,
                )
            )
            if clash:
                raise AutopilotConflict("A brand with this name already exists")
        elif "name" in changes:
            changes.pop("name")
        for key, item in changes.items():
            setattr(brand, key, item)
        self._audit(
            actor, "autopilot.brand_updated", "marketing_brand", brand.id, fields=sorted(changes)
        )
        self.session.commit()
        return brand

    def brand_counts(self, brand: MarketingBrand) -> tuple[int, int]:
        contents = self.session.scalar(
            select(func.count(MarketingContent.id)).where(MarketingContent.brand_id == brand.id)
        )
        campaigns = self.session.scalar(
            select(func.count(MarketingCampaign.id)).where(MarketingCampaign.brand_id == brand.id)
        )
        return int(contents or 0), int(campaigns or 0)

    def brand_assets(self, brand: MarketingBrand) -> list[MarketingBrandAsset]:
        return list(
            self.session.scalars(
                select(MarketingBrandAsset)
                .where(MarketingBrandAsset.brand_id == brand.id)
                .order_by(MarketingBrandAsset.created_at)
            )
        )

    def add_asset(
        self, actor: Actor, brand_id: UUID, value: BrandAssetInput
    ) -> MarketingBrandAsset:
        self._require_editor(actor)
        brand = self.brand(actor, brand_id)
        if value.locator.startswith(("javascript:", "data:", "file:")):
            raise AutopilotError("Use an http(s) address or a shared-drive path")
        asset = MarketingBrandAsset(brand_id=brand.id, **value.model_dump())
        self.session.add(asset)
        self.session.commit()
        return asset

    def delete_asset(self, actor: Actor, brand_id: UUID, asset_id: UUID) -> None:
        self._require_editor(actor)
        brand = self.brand(actor, brand_id)
        asset = self.session.scalar(
            select(MarketingBrandAsset).where(
                MarketingBrandAsset.id == asset_id, MarketingBrandAsset.brand_id == brand.id
            )
        )
        if asset is None:
            raise AutopilotNotFound("Asset was not found")
        self.session.delete(asset)
        self.session.commit()

    # --- Content Studio -----------------------------------------------------------------

    def _campaign(self, actor: Actor, campaign_id: UUID) -> MarketingCampaign:
        campaign = self.session.scalar(
            select(MarketingCampaign).where(
                MarketingCampaign.id == campaign_id,
                MarketingCampaign.workspace_id == actor.workspace_id,
            )
        )
        if campaign is None:
            raise AutopilotNotFound("Campaign was not found")
        return campaign

    def _content(self, actor: Actor, content_id: UUID, *, lock: bool = False) -> MarketingContent:
        query = (
            select(MarketingContent)
            .join(MarketingCampaign, MarketingCampaign.id == MarketingContent.campaign_id)
            .where(
                MarketingContent.id == content_id,
                MarketingCampaign.workspace_id == actor.workspace_id,
            )
        )
        if lock:
            query = query.with_for_update()
        content = self.session.scalar(query)
        if content is None:
            raise AutopilotNotFound("Content was not found")
        return content

    def start_job(
        self, actor: Actor, kind: str, brand_id: UUID, payload: dict[str, object]
    ) -> AutopilotJob:
        self._require_editor(actor)
        self.brand(actor, brand_id)
        running = self.session.scalar(
            select(func.count(AutopilotJob.id)).where(
                AutopilotJob.workspace_id == actor.workspace_id,
                AutopilotJob.status.in_(("queued", "running")),
            )
        )
        if (running or 0) >= 3:
            raise AutopilotConflict("Three AI jobs are already running; wait for one to finish")
        job = AutopilotJob(
            workspace_id=actor.workspace_id,
            user_id=actor.user_id,
            brand_id=brand_id,
            kind=kind,
            status="queued",
            input_payload=json.loads(json.dumps(payload, default=str)),
        )
        self.session.add(job)
        self.session.commit()
        return job

    def start_image_job(
        self, actor: Actor, content_id: UUID, payload: dict[str, object]
    ) -> AutopilotJob:
        self._require_editor(actor)
        content = self._content(actor, content_id)
        if not self.settings.ai_image_model:
            raise AutopilotConflict("Local image generation is not configured")
        running = self.session.scalar(
            select(func.count(AutopilotJob.id)).where(
                AutopilotJob.workspace_id == actor.workspace_id,
                AutopilotJob.kind == "image_generation",
                AutopilotJob.status.in_(("queued", "running")),
            )
        )
        if running:
            raise AutopilotConflict("An image is already being generated; wait for it to finish")
        job = AutopilotJob(
            workspace_id=actor.workspace_id,
            user_id=actor.user_id,
            brand_id=content.brand_id,
            kind="image_generation",
            status="queued",
            input_payload={**payload, "content_id": str(content.id)},
        )
        self.session.add(job)
        self.session.commit()
        return job

    def content_assets(self, actor: Actor, content_id: UUID) -> list[MarketingAsset]:
        content = self._content(actor, content_id)
        return list(
            self.session.scalars(
                select(MarketingAsset)
                .where(MarketingAsset.content_id == content.id)
                .order_by(MarketingAsset.created_at.desc())
            )
        )

    def asset(self, actor: Actor, asset_id: UUID) -> MarketingAsset:
        asset = self.session.scalar(
            select(MarketingAsset)
            .join(MarketingContent, MarketingContent.id == MarketingAsset.content_id)
            .join(MarketingCampaign, MarketingCampaign.id == MarketingContent.campaign_id)
            .where(
                MarketingAsset.id == asset_id,
                MarketingCampaign.workspace_id == actor.workspace_id,
            )
        )
        if asset is None:
            raise AutopilotNotFound("Asset was not found")
        return asset

    def start_generation(self, actor: Actor, value: GenerationRequest) -> AutopilotJob:
        if value.campaign_id is not None:
            self._campaign(actor, value.campaign_id)
        return self.start_job(actor, "content_generation", value.brand_id, value.model_dump())

    def job(self, actor: Actor, job_id: UUID) -> AutopilotJob:
        job = self.session.scalar(
            select(AutopilotJob).where(
                AutopilotJob.id == job_id, AutopilotJob.workspace_id == actor.workspace_id
            )
        )
        if job is None:
            raise AutopilotNotFound("Job was not found")
        return job

    def list_jobs(self, actor: Actor, limit: int = 20) -> list[AutopilotJob]:
        return list(
            self.session.scalars(
                select(AutopilotJob)
                .where(AutopilotJob.workspace_id == actor.workspace_id)
                .order_by(AutopilotJob.created_at.desc())
                .limit(limit)
            )
        )

    def run_job(self, job_id: UUID, provider: LLMProvider) -> AutopilotJob:
        """Worker side. Marks the job running, calls the local model, stores the result."""
        job = self.session.scalar(
            select(AutopilotJob).where(AutopilotJob.id == job_id).with_for_update()
        )
        if job is None or job.status not in ("queued", "running"):
            raise AutopilotNotFound("Job was not found or already finished")
        job.status = "running"
        job.started_at = utc_now()
        self.session.commit()
        try:
            if job.kind == "content_generation":
                result = self._generate(job, provider)
            elif job.kind == "recommendations":
                result = self._recommend(job, provider)
            elif job.kind == "email_triage":
                from app.productivity.service import ProductivityService  # noqa: PLC0415

                result = ProductivityService(self.session).run_triage(job, provider)
            elif job.kind == "image_generation":
                from app.autopilot.images import generate_images  # noqa: PLC0415

                result = generate_images(self, job)
            elif job.kind in _extra_handlers():
                result = _extra_handlers()[job.kind](self.session, job, provider)
            else:
                result = self._report(job, provider)
        except (AIError, AutopilotError, ValueError, OSError) as error:
            self.session.rollback()
            job = self.session.get(AutopilotJob, job_id)
            job.status = "failed"
            job.error = str(error)[:1_000] or error.__class__.__name__
            job.completed_at = utc_now()
            self.session.commit()
            logger.info("autopilot_job_failed", extra={"job_id": str(job_id), "kind": job.kind})
            return job
        job.status = "completed"
        job.result = result
        job.model = getattr(provider, "model_name", None)
        job.completed_at = utc_now()
        self.session.commit()
        return job

    def _job_actor(self, job: AutopilotJob) -> Actor:
        role = self.session.scalar(
            select(WorkspaceMember.role).where(
                WorkspaceMember.workspace_id == job.workspace_id,
                WorkspaceMember.user_id == job.user_id,
            )
        )
        if role is None:
            raise AutopilotForbidden("The requester is no longer a workspace member")
        return Actor(job.user_id, job.workspace_id, role)

    def _generate(self, job: AutopilotJob, provider: LLMProvider) -> dict[str, object]:
        request = GenerationRequest.model_validate(job.input_payload)
        actor = self._job_actor(job)
        brand = self.brand(actor, request.brand_id)
        system, user = ai.studio_prompt(
            brand,
            request.brief,
            mode=request.mode,
            channels=list(request.channels),
            formats=list(request.formats),
            variants=request.variants,
            pieces=request.pieces,
            days=request.days,
        )
        output = provider.generate_structured(
            system_prompt=system, user_prompt=user, response_model=ai.GeneratedContent
        ).data
        if request.campaign_id is not None:
            campaign = self._campaign(actor, request.campaign_id)
        else:
            campaign = MarketingCampaign(
                workspace_id=actor.workspace_id,
                user_id=actor.user_id,
                owner_user_id=actor.user_id,
                brand_id=brand.id,
                client_id=brand.client_id,
                name=f"{brand.name} — Content Studio {utc_now():%d/%m/%Y}",
                objective=request.brief[:2_000],
                status="idea",
            )
            self.session.add(campaign)
            self.session.flush()
        start = _aware(request.start_date) or utc_now().replace(
            hour=10, minute=0, second=0, microsecond=0
        ) + timedelta(days=1)
        groups: dict[str, UUID] = {}
        created: list[str] = []
        allowed_channels, allowed_formats = set(request.channels), set(request.formats)
        for piece in output.pieces:
            channel = piece.channel if piece.channel in allowed_channels else request.channels[0]
            fmt = piece.format if piece.format in allowed_formats else request.formats[0]
            base_title = piece.title.rsplit(" — ", 1)[0].strip()
            label = None
            if " — " in piece.title and request.mode == "posts" and request.variants > 1:
                label = piece.title.rsplit(" — ", 1)[1].strip()[:32] or None
            group = groups.setdefault(base_title.lower(), uuid4()) if request.variants > 1 else None
            hashtags = list(
                dict.fromkeys(
                    [*brand.default_hashtags]
                    + [h for h in (normalise_hashtag(x) for x in piece.hashtags) if h]
                )
            )
            if channel in ("email", "blog"):
                hashtags = []
            content = MarketingContent(
                user_id=actor.user_id,
                campaign_id=campaign.id,
                brand_id=brand.id,
                content_type=CONTENT_TYPE_FOR_FORMAT[fmt],
                format=fmt,
                channel=channel,
                title=piece.title[:255],
                body=piece.body,
                hashtags=hashtags[:15],
                call_to_action=piece.call_to_action[:255],
                slides=piece.slides if fmt == "carousel" else [],
                media_brief=piece.media_brief,
                variant_group=group,
                variant_label=label,
                lifecycle_status="draft",
                scheduled_for=(
                    start + timedelta(days=piece.day_offset)
                    if request.mode == "editorial_calendar"
                    else None
                ),
                generated_by_job_id=job.id,
            )
            self.session.add(content)
            self.session.flush()
            self.session.add(
                MarketingContentHistory(
                    user_id=actor.user_id,
                    content_id=content.id,
                    from_status=None,
                    to_status="draft",
                    reason="Generated by Content Studio (local AI)",
                )
            )
            created.append(str(content.id))
        self.session.flush()
        return {
            "campaign_id": str(campaign.id),
            "content_ids": created,
            "strategy_summary": output.strategy_summary,
            "prompt_version": ai.PROMPT_VERSION,
        }

    def list_studio_content(
        self,
        actor: Actor,
        brand_id: UUID | None = None,
        status: str | None = None,
        limit: int = 100,
    ) -> list[MarketingContent]:
        query = (
            select(MarketingContent)
            .join(MarketingCampaign, MarketingCampaign.id == MarketingContent.campaign_id)
            .where(MarketingCampaign.workspace_id == actor.workspace_id)
        )
        if brand_id is not None:
            query = query.where(MarketingContent.brand_id == brand_id)
        if status is not None:
            query = query.where(MarketingContent.lifecycle_status == status)
        return list(
            self.session.scalars(query.order_by(MarketingContent.created_at.desc()).limit(limit))
        )

    def _transition(
        self, actor: Actor, content: MarketingContent, target: str, reason: str | None
    ) -> None:
        self.session.add(
            MarketingContentHistory(
                user_id=actor.user_id,
                content_id=content.id,
                from_status=content.lifecycle_status,
                to_status=target,
                reason=reason,
            )
        )
        content.lifecycle_status = target

    def batch_approve(self, actor: Actor, value: BatchApproval) -> BatchApprovalResult:
        self._require_manager(actor, "approve content")
        approved: list[UUID] = []
        returned: list[UUID] = []
        skipped: dict[str, str] = {}
        for content_id in dict.fromkeys(value.content_ids):
            try:
                content = self._content(actor, content_id, lock=True)
            except AutopilotNotFound:
                skipped[str(content_id)] = "not found"
                continue
            status = content.lifecycle_status
            if value.decision == "approve":
                if status == "approved":
                    skipped[str(content_id)] = "already approved"
                    continue
                if status not in ("idea", "draft", "review"):
                    skipped[str(content_id)] = f"cannot approve from {status}"
                    continue
                if status in ("idea", "draft"):
                    self._transition(actor, content, "review", value.reason)
                self._transition(actor, content, "approved", value.reason or "Approved in batch")
                approved.append(content_id)
            else:
                if status not in ("review", "approved"):
                    skipped[str(content_id)] = f"cannot return from {status}"
                    continue
                self._transition(actor, content, "draft", value.reason or "Returned for changes")
                returned.append(content_id)
        if approved or returned:
            self._audit(
                actor,
                "autopilot.content_batch_decision",
                "marketing_content",
                (approved or returned)[0],
                decision=value.decision,
                count=len(approved) + len(returned),
            )
        self.session.commit()
        return BatchApprovalResult(approved=approved, returned=returned, skipped=skipped)

    # --- Social Publisher ---------------------------------------------------------------

    def _store(self) -> FernetSecretStore:
        key = self.settings.integration_encryption_key
        if key is None:
            raise AutopilotConflict("Integration encryption key is not configured")
        return FernetSecretStore(key.get_secret_value())

    def list_accounts(self, actor: Actor, brand_id: UUID | None = None) -> list[SocialAccount]:
        query = select(SocialAccount).where(SocialAccount.workspace_id == actor.workspace_id)
        if brand_id is not None:
            query = query.where(SocialAccount.brand_id == brand_id)
        return list(self.session.scalars(query.order_by(SocialAccount.display_name)))

    def _account(self, actor: Actor, account_id: UUID) -> SocialAccount:
        account = self.session.scalar(
            select(SocialAccount).where(
                SocialAccount.id == account_id, SocialAccount.workspace_id == actor.workspace_id
            )
        )
        if account is None:
            raise AutopilotNotFound("Social account was not found")
        return account

    def connect_account(self, actor: Actor, value: SocialAccountInput) -> SocialAccount:
        self._require_manager(actor, "connect social accounts")
        self.brand(actor, value.brand_id)
        if value.provider == "meta" and not self.settings.meta_integration_enabled:
            raise AutopilotConflict("The Meta integration is disabled on this installation")
        expected = {
            "facebook": "meta",
            "instagram": "meta",
            "linkedin": "linkedin",
            "tiktok": "tiktok",
        }
        if value.provider != "simulation" and expected[value.platform] != value.provider:
            raise AutopilotConflict("This provider does not publish to that network")
        enabled = {
            "linkedin": self.settings.linkedin_integration_enabled,
            "tiktok": self.settings.tiktok_integration_enabled,
        }
        if value.provider in enabled and not enabled[value.provider]:
            raise AutopilotConflict(
                f"The {value.provider} integration is disabled on this installation"
            )
        existing = self.session.scalar(
            select(SocialAccount).where(
                SocialAccount.workspace_id == actor.workspace_id,
                SocialAccount.platform == value.platform,
                SocialAccount.external_id == value.external_id,
            )
        )
        if existing is not None and existing.status == "connected":
            raise AutopilotConflict("This page is already connected")
        account = existing or SocialAccount(workspace_id=actor.workspace_id)
        account.brand_id = value.brand_id
        account.platform = value.platform
        account.provider = value.provider
        account.display_name = value.display_name
        account.external_id = value.external_id
        account.encrypted_token = (
            self._store().encrypt({"access_token": value.access_token})
            if value.access_token
            else None
        )
        account.status = "connected"
        account.last_error = None
        self.session.add(account)
        self.session.flush()
        self._audit(
            actor,
            "autopilot.social_account_connected",
            "social_account",
            account.id,
            platform=account.platform,
            provider=account.provider,
        )
        self.session.commit()
        return account

    def disconnect_account(self, actor: Actor, account_id: UUID) -> SocialAccount:
        self._require_manager(actor, "disconnect social accounts")
        account = self._account(actor, account_id)
        account.status = "disconnected"
        account.encrypted_token = None
        for post in self.session.scalars(
            select(SocialPost).where(
                SocialPost.social_account_id == account.id,
                SocialPost.status.in_(("pending_approval", "approved")),
            )
        ):
            post.status = "cancelled"
            post.error_message = "The account was disconnected"
        self._audit(actor, "autopilot.social_account_disconnected", "social_account", account.id)
        self.session.commit()
        return account

    def schedule_posts(self, actor: Actor, value: SchedulePostsInput) -> list[SocialPost]:
        self._require_editor(actor)
        content = self._content(actor, value.content_id, lock=True)
        if content.lifecycle_status not in ("approved", "scheduled"):
            raise AutopilotConflict("Only approved content can be scheduled for publication")
        posts: list[SocialPost] = []
        for account_id in dict.fromkeys(value.social_account_ids):
            account = self._account(actor, account_id)
            if account.status != "connected":
                raise AutopilotConflict(f"{account.display_name} is not connected")
            if content.brand_id and account.brand_id != content.brand_id:
                raise AutopilotConflict(f"{account.display_name} belongs to another brand")
            if account.platform == "instagram" and not value.media_urls:
                raise AutopilotConflict("Instagram posts need at least one image or video")
            existing = self.session.scalar(
                select(SocialPost).where(
                    SocialPost.content_id == content.id,
                    SocialPost.social_account_id == account.id,
                )
            )
            if existing is not None and existing.status not in ("rejected", "cancelled", "failed"):
                raise AutopilotConflict(f"Already queued for {account.display_name}")
            post = existing or SocialPost(
                workspace_id=actor.workspace_id,
                content_id=content.id,
                social_account_id=account.id,
            )
            post.status = "pending_approval"
            post.scheduled_for = value.scheduled_for
            post.media_urls = list(value.media_urls)
            post.requested_by = actor.user_id
            post.approved_by = None
            post.approved_at = None
            post.error_message = None
            post.attempts = 0
            self.session.add(post)
            posts.append(post)
        self.session.flush()
        self.session.commit()
        return posts

    def list_posts(
        self, actor: Actor, status: str | None = None, brand_id: UUID | None = None
    ) -> list[tuple[SocialPost, MarketingContent, SocialAccount]]:
        query = (
            select(SocialPost, MarketingContent, SocialAccount)
            .join(MarketingContent, MarketingContent.id == SocialPost.content_id)
            .join(SocialAccount, SocialAccount.id == SocialPost.social_account_id)
            .where(SocialPost.workspace_id == actor.workspace_id)
        )
        if status:
            query = query.where(SocialPost.status == status)
        if brand_id:
            query = query.where(SocialAccount.brand_id == brand_id)
        return list(self.session.execute(query.order_by(SocialPost.scheduled_for.desc())).all())

    def decide_posts(self, actor: Actor, value: PostDecision) -> DecisionResult:
        self._require_manager(actor, "approve publications")
        allowed = {
            "approve": ("pending_approval",),
            "reject": ("pending_approval",),
            "cancel": ("pending_approval", "approved"),
            "retry": ("failed",),
        }[value.decision]
        target = {
            "approve": "approved",
            "reject": "rejected",
            "cancel": "cancelled",
            "retry": "approved",
        }[value.decision]
        changed: list[UUID] = []
        skipped: dict[str, str] = {}
        for post_id in dict.fromkeys(value.post_ids):
            post = self.session.scalar(
                select(SocialPost)
                .where(SocialPost.id == post_id, SocialPost.workspace_id == actor.workspace_id)
                .with_for_update()
            )
            if post is None:
                skipped[str(post_id)] = "not found"
                continue
            if post.status not in allowed:
                skipped[str(post_id)] = f"cannot {value.decision} from {post.status}"
                continue
            post.status = target
            if target == "approved":
                post.approved_by = actor.user_id
                post.approved_at = utc_now()
                post.error_message = None
                if value.decision == "retry":
                    post.attempts = 0
                    post.scheduled_for = max(_aware(post.scheduled_for), utc_now())
                content = self.session.get(MarketingContent, post.content_id)
                if content and content.lifecycle_status == "approved":
                    self._transition(actor, content, "scheduled", "Publication approved")
            elif value.reason:
                post.error_message = value.reason
            changed.append(post_id)
            self._audit(
                actor,
                f"autopilot.post_{value.decision}",
                "social_post",
                post.id,
                scheduled_for=_aware(post.scheduled_for).isoformat(),
            )
        self.session.commit()
        return DecisionResult(changed=changed, skipped=skipped)

    def _token(self, account: SocialAccount) -> str | None:
        if not account.encrypted_token:
            return None
        return str(self._store().decrypt(account.encrypted_token).get("access_token") or "")

    def publish_due(self, now: datetime | None = None, transport=None) -> dict[str, int]:
        """Scheduler side: publish approved posts whose time has come."""
        now = now or utc_now()
        ids = list(
            self.session.scalars(
                select(SocialPost.id)
                .where(SocialPost.status == "approved", SocialPost.scheduled_for <= now)
                .order_by(SocialPost.scheduled_for)
                .limit(self.settings.autopilot_publish_batch_size)
            )
        )
        stats = {"published": 0, "failed": 0, "retrying": 0}
        for post_id in ids:
            post = self.session.scalar(
                select(SocialPost).where(SocialPost.id == post_id).with_for_update(skip_locked=True)
            )
            if post is None or post.status != "approved":
                continue
            post.status = "publishing"
            post.attempts += 1
            self.session.commit()
            account = self.session.get(SocialAccount, post.social_account_id)
            content = self.session.get(MarketingContent, post.content_id)
            outcome = self._publish_one(post, account, content, transport)
            stats[outcome] += 1
        return stats

    def _publish_one(self, post, account, content, transport) -> str:
        text = content.body
        if content.call_to_action:
            text = f"{text}\n\n{content.call_to_action}"
        if content.hashtags:
            text = f"{text}\n\n{' '.join(content.hashtags)}"
        try:
            if account is None or account.status != "connected":
                raise ProviderError("The account is not connected")
            provider = social_provider(account.provider, self.settings, transport)
            result = provider.publish(
                PostPayload(
                    platform=account.platform,
                    account_external_id=account.external_id,
                    text=text,
                    media_urls=tuple(post.media_urls or ()),
                ),
                self._token(account),
            )
        except ProviderError as error:
            transient = "could not be reached" in str(error)
            if transient and post.attempts < MAX_PUBLISH_ATTEMPTS:
                post.status = "approved"
                post.scheduled_for = utc_now() + timedelta(minutes=5 * post.attempts)
                post.error_message = str(error)
                self.session.commit()
                return "retrying"
            post.status = "failed"
            post.error_message = str(error)
            if account is not None and "token" in str(error).lower():
                account.status = "error"
                account.last_error = str(error)
            self.session.commit()
            logger.info("autopilot_post_failed", extra={"post_id": str(post.id)})
            return "failed"
        post.status = "published"
        post.external_post_id = result.external_id
        post.permalink = result.permalink
        post.published_at = utc_now()
        post.error_message = None
        self.session.add(
            MarketingPublication(
                user_id=post.approved_by or content.user_id,
                content_id=content.id,
                channel=account.platform,
                external_reference=result.permalink or result.external_id,
                published_at=post.published_at,
            )
        )
        pending = self.session.scalar(
            select(func.count(SocialPost.id)).where(
                SocialPost.content_id == content.id,
                SocialPost.id != post.id,
                SocialPost.status.in_(("pending_approval", "approved", "publishing")),
            )
        )
        if not pending and content.lifecycle_status in ("approved", "scheduled"):
            if content.lifecycle_status == "approved":
                content.lifecycle_status = "scheduled"
            self.session.add(
                MarketingContentHistory(
                    user_id=content.user_id,
                    content_id=content.id,
                    from_status=content.lifecycle_status,
                    to_status="published",
                    reason=f"Published on {account.platform} ({account.provider})",
                )
            )
            content.lifecycle_status = "published"
        self.session.commit()
        return "published"

    def collect_metrics(self, now: datetime | None = None, transport=None) -> int:
        """Scheduler side: snapshot metrics of recent publications and active ads."""
        now = now or utc_now()
        stale = now - timedelta(minutes=self.settings.autopilot_metrics_interval_minutes)
        recent = now - timedelta(days=30)
        count = 0
        posts = self.session.scalars(
            select(SocialPost).where(
                SocialPost.status == "published",
                SocialPost.published_at >= recent,
                (SocialPost.metrics_collected_at.is_(None))
                | (SocialPost.metrics_collected_at <= stale),
            )
        ).all()
        for post in posts:
            account = self.session.get(SocialAccount, post.social_account_id)
            content = self.session.get(MarketingContent, post.content_id)
            if account is None or content is None or not post.external_post_id:
                continue
            try:
                provider = social_provider(account.provider, self.settings, transport)
                values = provider.metrics(
                    account.platform,
                    post.external_post_id,
                    _aware(post.published_at),
                    self._token(account),
                )
            except ProviderError as error:
                account.last_error = str(error)
                continue
            for name, value in values.items():
                self.session.add(
                    MarketingPerformanceMetric(
                        user_id=content.user_id,
                        campaign_id=content.campaign_id,
                        content_id=content.id,
                        metric_name=name,
                        value=Decimal(str(value)),
                        source=account.provider,
                        measured_at=now,
                        metadata_payload={
                            "social_post_id": str(post.id),
                            "platform": account.platform,
                        },
                    )
                )
            post.metrics_collected_at = now
            count += 1
        ads = self.session.scalars(
            select(AdCampaign).where(
                AdCampaign.status.in_(("active", "paused")),
                AdCampaign.external_id.is_not(None),
                (AdCampaign.metrics_collected_at.is_(None))
                | (AdCampaign.metrics_collected_at <= stale),
            )
        ).all()
        for ad in ads:
            try:
                provider = ads_provider(ad.provider, self.settings, transport)
                started = _aware(ad.approved_at) or _aware(ad.created_at)
                values = provider.insights(ad.external_id, ad.daily_budget, started)
            except ProviderError:
                continue
            if ad.status == "paused" and ad.latest_metrics:
                values = {**values, "spend": ad.latest_metrics.get("spend", 0.0)}
            ad.latest_metrics = {key: float(item) for key, item in values.items()}
            ad.spend = Decimal(str(round(values.get("spend", 0.0), 2)))
            ad.metrics_collected_at = now
            count += 1
            if ad.total_budget and ad.spend >= ad.total_budget and ad.status == "active":
                ad.status = "paused"
                ad.decision_note = "Paused automatically: total budget reached"
                with contextlib.suppress(ProviderError):
                    provider.set_status(ad.external_id, active=False)
        self.session.commit()
        return count

    # --- Ads Manager --------------------------------------------------------------------

    def ad(self, actor: Actor, ad_id: UUID, *, lock: bool = False) -> AdCampaign:
        query = select(AdCampaign).where(
            AdCampaign.id == ad_id, AdCampaign.workspace_id == actor.workspace_id
        )
        if lock:
            query = query.with_for_update()
        ad = self.session.scalar(query)
        if ad is None:
            raise AutopilotNotFound("Ad campaign was not found")
        return ad

    def list_ads(self, actor: Actor, brand_id: UUID | None = None) -> list[AdCampaign]:
        query = select(AdCampaign).where(AdCampaign.workspace_id == actor.workspace_id)
        if brand_id:
            query = query.where(AdCampaign.brand_id == brand_id)
        return list(self.session.scalars(query.order_by(AdCampaign.created_at.desc())))

    def _check_creatives(self, actor: Actor, creatives) -> list[dict[str, object]]:
        values = []
        for creative in creatives:
            if creative.content_id is not None:
                self._content(actor, creative.content_id)
            values.append(creative.model_dump(mode="json"))
        return values

    def create_ad(self, actor: Actor, value: AdCampaignInput) -> AdCampaign:
        self._require_editor(actor)
        self.brand(actor, value.brand_id)
        if value.marketing_campaign_id:
            self._campaign(actor, value.marketing_campaign_id)
        if value.provider == "meta" and not self.settings.meta_integration_enabled:
            raise AutopilotConflict("The Meta integration is disabled on this installation")
        expected = {
            "facebook": "meta",
            "instagram": "meta",
            "linkedin": "linkedin",
            "tiktok": "tiktok",
        }
        if value.provider != "simulation" and expected[value.platform] != value.provider:
            raise AutopilotConflict("This provider does not publish to that network")
        enabled = {
            "linkedin": self.settings.linkedin_integration_enabled,
            "tiktok": self.settings.tiktok_integration_enabled,
        }
        if value.provider in enabled and not enabled[value.provider]:
            raise AutopilotConflict(
                f"The {value.provider} integration is disabled on this installation"
            )
        ad = AdCampaign(
            workspace_id=actor.workspace_id,
            created_by=actor.user_id,
            brand_id=value.brand_id,
            marketing_campaign_id=value.marketing_campaign_id,
            name=value.name,
            objective=value.objective,
            provider=value.provider,
            currency=value.currency,
            daily_budget=value.daily_budget,
            total_budget=value.total_budget,
            starts_at=value.starts_at,
            ends_at=value.ends_at,
            audience=value.audience.model_dump(),
            placements=list(value.placements),
            creatives=self._check_creatives(actor, value.creatives),
            rationale=value.rationale,
            status="draft",
        )
        self.session.add(ad)
        self.session.flush()
        self._audit(
            actor,
            "autopilot.ad_drafted",
            "ad_campaign",
            ad.id,
            daily_budget=str(ad.daily_budget),
            currency=ad.currency,
        )
        self.session.commit()
        return ad

    def update_ad(self, actor: Actor, ad_id: UUID, value: AdCampaignUpdate) -> AdCampaign:
        self._require_editor(actor)
        ad = self.ad(actor, ad_id, lock=True)
        if ad.status not in ("draft", "rejected"):
            raise AutopilotConflict("Only draft or rejected proposals can be edited")
        changes = value.model_dump(exclude_unset=True)
        if "creatives" in changes:
            ad.creatives = self._check_creatives(actor, value.creatives or [])
            changes.pop("creatives")
        if "audience" in changes and value.audience is not None:
            ad.audience = value.audience.model_dump()
            changes.pop("audience")
        for key, item in changes.items():
            if item is not None:
                setattr(ad, key, item)
        if ad.status == "rejected":
            ad.status = "draft"
        self.session.commit()
        return ad

    def decide_ad(self, actor: Actor, ad_id: UUID, value: AdDecision) -> AdCampaign:
        ad = self.ad(actor, ad_id, lock=True)
        transitions = {
            "submit": (("draft", "rejected"), "pending_approval", False),
            "approve": (("pending_approval",), "approved", True),
            "reject": (("pending_approval",), "rejected", True),
            "activate": (("approved", "paused"), "active", True),
            "pause": (("active",), "paused", True),
            "complete": (("active", "paused", "approved"), "completed", True),
        }
        sources, target, needs_manager = transitions[value.action]
        if needs_manager:
            self._require_manager(actor, f"{value.action} ad campaigns")
        else:
            self._require_editor(actor)
        if ad.status not in sources:
            raise AutopilotConflict(f"Cannot {value.action} a campaign that is {ad.status}")
        if value.action == "submit" and not ad.creatives:
            raise AutopilotConflict("Add at least one creative before submitting")
        try:
            provider = ads_provider(ad.provider, self.settings)
            if value.action == "approve":
                ad.external_id = provider.create_campaign(
                    AdCampaignPayload(ad.name, ad.objective, ad.daily_budget, ad.currency)
                )
                ad.approved_by = actor.user_id
                ad.approved_at = utc_now()
            elif value.action == "activate":
                provider.set_status(ad.external_id, active=True)
            elif value.action in ("pause", "complete") and ad.external_id:
                provider.set_status(ad.external_id, active=False)
        except ProviderError as error:
            self.session.rollback()
            raise AutopilotConflict(str(error)) from error
        previous = ad.status
        ad.status = target
        ad.decision_note = value.note
        self._audit(
            actor,
            f"autopilot.ad_{value.action}",
            "ad_campaign",
            ad.id,
            previous=previous,
            daily_budget=str(ad.daily_budget),
            provider=ad.provider,
            financial=value.action in ("approve", "activate"),
        )
        self.session.commit()
        return ad

    def change_budget(self, actor: Actor, ad_id: UUID, value: BudgetChange) -> AdCampaign:
        self._require_manager(actor, "change ad budgets")
        ad = self.ad(actor, ad_id, lock=True)
        if ad.status in ("completed",):
            raise AutopilotConflict("The campaign is completed")
        previous = str(ad.daily_budget)
        if ad.external_id:
            try:
                ads_provider(ad.provider, self.settings).set_daily_budget(
                    ad.external_id, value.daily_budget
                )
            except ProviderError as error:
                raise AutopilotConflict(str(error)) from error
        ad.daily_budget = value.daily_budget
        if value.total_budget is not None:
            ad.total_budget = value.total_budget
        ad.decision_note = value.note
        self._audit(
            actor,
            "autopilot.ad_budget_changed",
            "ad_campaign",
            ad.id,
            previous_daily_budget=previous,
            daily_budget=str(ad.daily_budget),
            note=value.note,
            financial=True,
        )
        self.session.commit()
        return ad

    # --- Performance Intelligence -------------------------------------------------------

    @staticmethod
    def _rates(totals: MetricTotals) -> MetricTotals:
        if totals.reach:
            totals.engagement_rate = round(totals.engagement / totals.reach * 100, 2)
        if totals.impressions:
            totals.ctr = round(totals.clicks / totals.impressions * 100, 2)
            if totals.spend:
                totals.cpm = round(totals.spend / totals.impressions * 1000, 2)
        if totals.clicks and totals.spend:
            totals.cpc = round(totals.spend / totals.clicks, 2)
        if totals.conversions and totals.spend:
            totals.cost_per_conversion = round(totals.spend / totals.conversions, 2)
        return totals

    @staticmethod
    def _add(target: MetricTotals, values: dict[str, float]) -> None:
        for key in (*METRICS, "spend"):
            if key in values:
                setattr(target, key, getattr(target, key) + float(values[key]))

    def performance(
        self,
        actor: Actor,
        brand_id: UUID | None = None,
        start: datetime | None = None,
        end: datetime | None = None,
    ) -> PerformanceSummary:
        end = _aware(end) or utc_now()
        start = _aware(start) or end - timedelta(days=30)
        if brand_id is not None:
            self.brand(actor, brand_id)
        # latest snapshot per (social post or content, metric)
        rows = self.session.execute(
            select(MarketingPerformanceMetric, MarketingContent, MarketingCampaign)
            .join(MarketingContent, MarketingContent.id == MarketingPerformanceMetric.content_id)
            .join(MarketingCampaign, MarketingCampaign.id == MarketingContent.campaign_id)
            .where(
                MarketingCampaign.workspace_id == actor.workspace_id,
                MarketingPerformanceMetric.measured_at <= end,
                *([MarketingContent.brand_id == brand_id] if brand_id is not None else []),
            )
            .order_by(MarketingPerformanceMetric.measured_at)
        ).all()
        latest: dict[tuple[str, str], tuple[float, MarketingContent, MarketingCampaign, str]] = {}
        for metric, content, campaign in rows:
            key = str((metric.metadata_payload or {}).get("social_post_id") or content.id)
            latest[(key, metric.metric_name)] = (
                float(metric.value),
                content,
                campaign,
                metric.source,
            )
        published_in_period = {
            str(post_id)
            for post_id in self.session.scalars(
                select(SocialPost.id).where(
                    SocialPost.workspace_id == actor.workspace_id,
                    SocialPost.published_at >= start,
                    SocialPost.published_at <= end,
                )
            )
        }
        totals = MetricTotals()
        by_campaign: dict[UUID, tuple[str, MetricTotals]] = {}
        by_content: dict[UUID, tuple[MarketingContent, MetricTotals]] = {}
        simulated = False
        for (post_key, name), (value, content, campaign, source) in latest.items():
            if name not in METRICS:
                continue
            if post_key in published_in_period or (
                post_key == str(content.id) and _aware(content.updated_at) >= start
            ):
                simulated = simulated or source == "simulation"
                setattr(totals, name, getattr(totals, name) + value)
                camp = by_campaign.setdefault(campaign.id, (campaign.name, MetricTotals()))[1]
                setattr(camp, name, getattr(camp, name) + value)
                cont = by_content.setdefault(content.id, (content, MetricTotals()))[1]
                setattr(cont, name, getattr(cont, name) + value)
        campaigns = [
            CampaignPerformance(campaign_id=key, name=name, kind="organic", totals=self._rates(t))
            for key, (name, t) in by_campaign.items()
        ]
        ads = self.session.scalars(
            select(AdCampaign).where(
                AdCampaign.workspace_id == actor.workspace_id,
                AdCampaign.status.in_(("active", "paused", "completed")),
                *([AdCampaign.brand_id == brand_id] if brand_id is not None else []),
            )
        ).all()
        active_ads = 0
        for ad in ads:
            active_ads += ad.status == "active"
            if not ad.latest_metrics:
                continue
            simulated = simulated or ad.provider == "simulation"
            ad_totals = MetricTotals()
            self._add(ad_totals, ad.latest_metrics)
            self._add(totals, ad.latest_metrics)
            campaigns.append(
                CampaignPerformance(
                    campaign_id=ad.id, name=ad.name, kind="paid", totals=self._rates(ad_totals)
                )
            )
        top = sorted(
            by_content.values(),
            key=lambda item: (item[1].engagement, item[1].reach),
            reverse=True,
        )[:5]
        post_counts = dict(
            self.session.execute(
                select(SocialPost.status, func.count(SocialPost.id))
                .where(
                    SocialPost.workspace_id == actor.workspace_id,
                    SocialPost.updated_at >= start,
                )
                .group_by(SocialPost.status)
            ).all()
        )
        return PerformanceSummary(
            brand_id=brand_id,
            period_start=start,
            period_end=end,
            totals=self._rates(totals),
            campaigns=sorted(campaigns, key=lambda c: c.totals.engagement, reverse=True),
            top_content=[
                ContentPerformance(
                    content_id=content.id,
                    title=content.title,
                    channel=content.channel,
                    format=content.format,
                    totals=self._rates(t),
                )
                for content, t in top
            ],
            published_posts=int(post_counts.get("published", 0)),
            failed_posts=int(post_counts.get("failed", 0)),
            active_ads=active_ads,
            simulated=simulated,
        )

    def _period(self, job: AutopilotJob) -> tuple[datetime | None, datetime | None]:
        payload = job.input_payload or {}

        def parse(value: object) -> datetime | None:
            return datetime.fromisoformat(str(value)) if value else None

        return parse(payload.get("period_start")), parse(payload.get("period_end"))

    def _recommend(self, job: AutopilotJob, provider: LLMProvider) -> dict[str, object]:
        actor = self._job_actor(job)
        brand = self.brand(actor, job.brand_id)
        start, end = self._period(job)
        summary = self.performance(actor, brand.id, start, end)
        system, user = ai.recommendation_prompt(brand, summary.model_dump_json())
        output = provider.generate_structured(
            system_prompt=system, user_prompt=user, response_model=ai.Recommendations
        ).data
        return {
            "summary": output.summary,
            "recommendations": [item.model_dump() for item in output.recommendations],
            "simulated": summary.simulated,
        }

    def _report(self, job: AutopilotJob, provider: LLMProvider) -> dict[str, object]:
        actor = self._job_actor(job)
        brand = self.brand(actor, job.brand_id)
        start, end = self._period(job)
        summary = self.performance(actor, brand.id, start, end)
        system, user = ai.report_prompt(brand, summary.model_dump_json(), summary.simulated)
        narrative = provider.generate_structured(
            system_prompt=system, user_prompt=user, response_model=ai.ReportNarrative
        ).data
        return {
            "brand": brand.name,
            "period_start": summary.period_start.isoformat(),
            "period_end": summary.period_end.isoformat(),
            "figures": json.loads(summary.model_dump_json()),
            "narrative": narrative.model_dump(),
            "simulated": summary.simulated,
        }
