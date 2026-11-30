from collections.abc import Callable
from datetime import datetime
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from fastapi.responses import FileResponse
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from app.api.dependencies.auth import get_current_active_user
from app.autopilot.schemas import (
    AdCampaignInput,
    AdCampaignRead,
    AdCampaignUpdate,
    AdDecision,
    BatchApproval,
    BatchApprovalResult,
    BrandAssetInput,
    BrandAssetRead,
    BrandDetail,
    BrandInput,
    BrandRead,
    BrandUpdate,
    BudgetChange,
    DecisionResult,
    GenerationRequest,
    InsightRequest,
    JobRead,
    PerformanceSummary,
    PostDecision,
    SchedulePostsInput,
    SocialAccountInput,
    SocialAccountRead,
    SocialPostRead,
    StudioContentRead,
)
from app.autopilot.service import Actor, AutopilotError, AutopilotService
from app.core.config import get_settings
from app.db.session import get_db
from app.models.user import User

router = APIRouter(prefix="/autopilot", tags=["marketing-autopilot"])

Enqueue = Callable[[str], None]
DB = Annotated[Session, Depends(get_db)]
CurrentUser = Annotated[User, Depends(get_current_active_user)]


def enqueue_job(job_id: str) -> None:
    from app.autopilot.tasks import run_autopilot_job  # noqa: PLC0415

    run_autopilot_job.delay(job_id)


def get_autopilot_enqueue() -> Enqueue:
    return enqueue_job


def _call[T](fn: Callable[[], T]) -> T:
    try:
        return fn()
    except AutopilotError as error:
        raise HTTPException(status_code=error.status_code, detail=str(error)) from error


def _ctx(db: Session, user: User) -> tuple[AutopilotService, Actor]:
    service = AutopilotService(db)
    return service, _call(lambda: service.actor(user))


@router.get("/status")
def autopilot_status(db: DB, user: CurrentUser) -> dict[str, object]:
    _ctx(db, user)
    settings = get_settings()
    return {
        "meta_integration_enabled": settings.meta_integration_enabled,
        "providers": ["simulation", "meta"]
        if settings.meta_integration_enabled
        else ["simulation"],
        "image_generation": bool(settings.ai_image_model),
        "approval_roles": ["owner", "admin", "manager"],
    }


# --- brands ---------------------------------------------------------------------------------


@router.get("/brands", response_model=list[BrandRead])
def list_brands(db: DB, user: CurrentUser, include_archived: bool = False):
    service, actor = _ctx(db, user)
    return service.list_brands(actor, include_archived)


@router.post("/brands", response_model=BrandRead, status_code=status.HTTP_201_CREATED)
def create_brand(value: BrandInput, db: DB, user: CurrentUser):
    service, actor = _ctx(db, user)
    return _call(lambda: service.create_brand(actor, value))


def _detail(service: AutopilotService, actor: Actor, brand_id: UUID) -> BrandDetail:
    brand = service.brand(actor, brand_id)
    contents, campaigns = service.brand_counts(brand)
    return BrandDetail.model_validate(
        {
            **BrandRead.model_validate(brand).model_dump(),
            "assets": [BrandAssetRead.model_validate(a) for a in service.brand_assets(brand)],
            "social_accounts": [
                SocialAccountRead.model_validate(a) for a in service.list_accounts(actor, brand.id)
            ],
            "content_count": contents,
            "campaign_count": campaigns,
        }
    )


@router.get("/brands/{brand_id}", response_model=BrandDetail)
def get_brand(brand_id: UUID, db: DB, user: CurrentUser):
    service, actor = _ctx(db, user)
    return _call(lambda: _detail(service, actor, brand_id))


@router.patch("/brands/{brand_id}", response_model=BrandRead)
def update_brand(brand_id: UUID, value: BrandUpdate, db: DB, user: CurrentUser):
    service, actor = _ctx(db, user)
    return _call(lambda: service.update_brand(actor, brand_id, value))


@router.post(
    "/brands/{brand_id}/assets", response_model=BrandAssetRead, status_code=status.HTTP_201_CREATED
)
def add_asset(brand_id: UUID, value: BrandAssetInput, db: DB, user: CurrentUser):
    service, actor = _ctx(db, user)
    return _call(lambda: service.add_asset(actor, brand_id, value))


@router.delete("/brands/{brand_id}/assets/{asset_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_asset(brand_id: UUID, asset_id: UUID, db: DB, user: CurrentUser) -> Response:
    service, actor = _ctx(db, user)
    _call(lambda: service.delete_asset(actor, brand_id, asset_id))
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# --- content studio ---------------------------------------------------------------------------


@router.post("/studio/generate", response_model=JobRead, status_code=status.HTTP_202_ACCEPTED)
def generate_content(
    value: GenerationRequest,
    db: DB,
    user: CurrentUser,
    enqueue: Annotated[Enqueue, Depends(get_autopilot_enqueue)],
):
    service, actor = _ctx(db, user)
    job = _call(lambda: service.start_generation(actor, value))
    enqueue(str(job.id))
    return job


@router.get("/studio/content", response_model=list[StudioContentRead])
def list_studio_content(
    db: DB,
    user: CurrentUser,
    brand_id: UUID | None = None,
    lifecycle_status: Annotated[str | None, Query(alias="status", max_length=32)] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 100,
):
    service, actor = _ctx(db, user)
    return service.list_studio_content(actor, brand_id, lifecycle_status, limit)


@router.post("/studio/approvals", response_model=BatchApprovalResult)
def batch_approve(value: BatchApproval, db: DB, user: CurrentUser):
    service, actor = _ctx(db, user)
    return _call(lambda: service.batch_approve(actor, value))


@router.get("/jobs", response_model=list[JobRead])
def list_jobs(db: DB, user: CurrentUser, limit: Annotated[int, Query(ge=1, le=100)] = 20):
    service, actor = _ctx(db, user)
    return service.list_jobs(actor, limit)


@router.get("/jobs/{job_id}", response_model=JobRead)
def get_job(job_id: UUID, db: DB, user: CurrentUser):
    service, actor = _ctx(db, user)
    return _call(lambda: service.job(actor, job_id))


# --- social publisher ---------------------------------------------------------------------------


@router.get("/social/accounts", response_model=list[SocialAccountRead])
def list_accounts(db: DB, user: CurrentUser, brand_id: UUID | None = None):
    service, actor = _ctx(db, user)
    return service.list_accounts(actor, brand_id)


@router.post(
    "/social/accounts", response_model=SocialAccountRead, status_code=status.HTTP_201_CREATED
)
def connect_account(value: SocialAccountInput, db: DB, user: CurrentUser):
    service, actor = _ctx(db, user)
    return _call(lambda: service.connect_account(actor, value))


@router.post("/social/accounts/{account_id}/disconnect", response_model=SocialAccountRead)
def disconnect_account(account_id: UUID, db: DB, user: CurrentUser):
    service, actor = _ctx(db, user)
    return _call(lambda: service.disconnect_account(actor, account_id))


def _post_read(post, content, account) -> SocialPostRead:
    return SocialPostRead.model_validate(
        {
            **{c: getattr(post, c) for c in SocialPostRead.model_fields if hasattr(post, c)},
            "content_title": content.title,
            "channel": content.channel,
            "platform": account.platform,
            "account_name": account.display_name,
            "provider": account.provider,
        }
    )


@router.get("/social/posts", response_model=list[SocialPostRead])
def list_posts(
    db: DB,
    user: CurrentUser,
    post_status: Annotated[str | None, Query(alias="status", max_length=32)] = None,
    brand_id: UUID | None = None,
):
    service, actor = _ctx(db, user)
    return [_post_read(*row) for row in service.list_posts(actor, post_status, brand_id)]


@router.post(
    "/social/posts", response_model=list[SocialPostRead], status_code=status.HTTP_201_CREATED
)
def schedule_posts(value: SchedulePostsInput, db: DB, user: CurrentUser):
    service, actor = _ctx(db, user)
    posts = _call(lambda: service.schedule_posts(actor, value))
    ids = {post.id for post in posts}
    return [_post_read(*row) for row in service.list_posts(actor) if row[0].id in ids]


@router.post("/social/posts/decisions", response_model=DecisionResult)
def decide_posts(value: PostDecision, db: DB, user: CurrentUser):
    service, actor = _ctx(db, user)
    return _call(lambda: service.decide_posts(actor, value))


# --- ads manager --------------------------------------------------------------------------------


@router.get("/ads", response_model=list[AdCampaignRead])
def list_ads(db: DB, user: CurrentUser, brand_id: UUID | None = None):
    service, actor = _ctx(db, user)
    return service.list_ads(actor, brand_id)


@router.post("/ads", response_model=AdCampaignRead, status_code=status.HTTP_201_CREATED)
def create_ad(value: AdCampaignInput, db: DB, user: CurrentUser):
    service, actor = _ctx(db, user)
    return _call(lambda: service.create_ad(actor, value))


@router.get("/ads/{ad_id}", response_model=AdCampaignRead)
def get_ad(ad_id: UUID, db: DB, user: CurrentUser):
    service, actor = _ctx(db, user)
    return _call(lambda: service.ad(actor, ad_id))


@router.patch("/ads/{ad_id}", response_model=AdCampaignRead)
def update_ad(ad_id: UUID, value: AdCampaignUpdate, db: DB, user: CurrentUser):
    service, actor = _ctx(db, user)
    return _call(lambda: service.update_ad(actor, ad_id, value))


@router.post("/ads/{ad_id}/decision", response_model=AdCampaignRead)
def decide_ad(ad_id: UUID, value: AdDecision, db: DB, user: CurrentUser):
    service, actor = _ctx(db, user)
    return _call(lambda: service.decide_ad(actor, ad_id, value))


@router.post("/ads/{ad_id}/budget", response_model=AdCampaignRead)
def change_budget(ad_id: UUID, value: BudgetChange, db: DB, user: CurrentUser):
    service, actor = _ctx(db, user)
    return _call(lambda: service.change_budget(actor, ad_id, value))


# --- performance intelligence -------------------------------------------------------------------


@router.get("/performance", response_model=PerformanceSummary)
def performance(
    db: DB,
    user: CurrentUser,
    brand_id: UUID | None = None,
    period_start: datetime | None = None,
    period_end: datetime | None = None,
):
    service, actor = _ctx(db, user)
    return _call(lambda: service.performance(actor, brand_id, period_start, period_end))


def _insight_job(kind: str, value: InsightRequest, db: Session, user: User, enqueue: Enqueue):
    service, actor = _ctx(db, user)
    job = _call(
        lambda: service.start_job(actor, kind, value.brand_id, value.model_dump(mode="json"))
    )
    enqueue(str(job.id))
    return job


@router.post(
    "/performance/recommendations", response_model=JobRead, status_code=status.HTTP_202_ACCEPTED
)
def recommendations(
    value: InsightRequest,
    db: DB,
    user: CurrentUser,
    enqueue: Annotated[Enqueue, Depends(get_autopilot_enqueue)],
):
    return _insight_job("recommendations", value, db, user, enqueue)


@router.post("/reports", response_model=JobRead, status_code=status.HTTP_202_ACCEPTED)
def report(
    value: InsightRequest,
    db: DB,
    user: CurrentUser,
    enqueue: Annotated[Enqueue, Depends(get_autopilot_enqueue)],
):
    return _insight_job("report", value, db, user, enqueue)


# --- local image generation ---------------------------------------------------------------------


class ImageRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    prompt: str | None = Field(default=None, min_length=5, max_length=1_200)
    size: str = Field(default="square", pattern=r"^(square|portrait|story|landscape)$")
    count: int = Field(default=1, ge=1, le=2)


class AssetRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    content_id: UUID | None
    name: str
    media_type: str
    locator: str
    metadata_payload: dict[str, object]
    created_at: datetime


@router.post(
    "/studio/content/{content_id}/images",
    response_model=JobRead,
    status_code=status.HTTP_202_ACCEPTED,
)
def generate_image(
    content_id: UUID,
    value: ImageRequest,
    db: DB,
    user: CurrentUser,
    enqueue: Annotated[Enqueue, Depends(get_autopilot_enqueue)],
):
    service, actor = _ctx(db, user)
    job = _call(lambda: service.start_image_job(actor, content_id, value.model_dump()))
    enqueue(str(job.id))
    return job


@router.get("/studio/content/{content_id}/assets", response_model=list[AssetRead])
def content_assets(content_id: UUID, db: DB, user: CurrentUser):
    service, actor = _ctx(db, user)
    return _call(lambda: service.content_assets(actor, content_id))


@router.get("/media/{asset_id}")
def media(asset_id: UUID, db: DB, user: CurrentUser) -> FileResponse:
    from app.autopilot.images import ImageGenerationError, asset_file  # noqa: PLC0415

    service, actor = _ctx(db, user)
    asset = _call(lambda: service.asset(actor, asset_id))
    try:
        path = asset_file(service.settings, asset, actor.workspace_id)
    except ImageGenerationError as error:
        raise HTTPException(status_code=404, detail=str(error)) from error
    return FileResponse(path, media_type="image/png", headers={"Cache-Control": "private"})
