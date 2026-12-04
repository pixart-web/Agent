"""Kiko autonomy: goals, suggestions, trust policies, preference memory, hand-offs, the
explainable timeline and voice commands."""

import tempfile
from collections.abc import Callable
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from app.api.dependencies.auth import get_current_active_user
from app.api.routes.autopilot import Enqueue, get_autopilot_enqueue
from app.api.serialize import row, rows
from app.autonomy.common import Actor, AutopilotError, actor_for, create_command, require_editor
from app.autonomy.service import (
    AGENT_NAMES,
    AUTO_ALLOWED,
    CATEGORY_LABELS,
    KIND_LABELS,
    AutonomyService,
)
from app.db.session import get_db
from app.ecosystem import speech
from app.ecosystem.timeline import TimelineService
from app.models.user import User

router = APIRouter(prefix="/kiko", tags=["kiko-autonomy"])
DB = Annotated[Session, Depends(get_db)]
CurrentUser = Annotated[User, Depends(get_current_active_user)]
Queue = Annotated[Enqueue, Depends(get_autopilot_enqueue)]


def call[T](fn: Callable[[], T]) -> T:
    try:
        return fn()
    except AutopilotError as error:
        raise HTTPException(status_code=error.status_code, detail=str(error)) from error


def ctx(db: Session, user: User) -> tuple[AutonomyService, Actor]:
    return AutonomyService(db), call(lambda: actor_for(db, user))


class _In(BaseModel):
    model_config = ConfigDict(extra="forbid")


class GoalInput(_In):
    title: str = Field(min_length=3, max_length=255)
    objective: str = Field(min_length=10, max_length=4_000)
    metric: str = Field(default="", max_length=255)
    unit: str = Field(default="", max_length=32)
    baseline: Decimal | None = None
    target: Decimal | None = None
    due_on: date | None = None
    review_every_days: int = Field(default=7, ge=1, le=90)


class GoalUpdate(_In):
    title: str | None = Field(default=None, min_length=3, max_length=255)
    objective: str | None = Field(default=None, min_length=10, max_length=4_000)
    target: Decimal | None = None
    due_on: date | None = None
    review_every_days: int | None = Field(default=None, ge=1, le=90)
    status: Literal["active", "paused", "completed", "cancelled"] | None = None


class CheckInInput(_In):
    value: Decimal | None = None
    note: str = Field(default="", max_length=2_000)


class DecisionInput(_In):
    accept: bool
    note: str = Field(default="", max_length=1_000)


class PolicyInput(_In):
    mode: Literal["ask", "auto"]
    max_per_day: int = Field(default=10, ge=1, le=200)
    active_from_hour: int = Field(default=8, ge=0, le=23)
    active_to_hour: int = Field(default=20, ge=1, le=24)
    max_amount: Decimal | None = Field(default=None, ge=0)


class PreferenceInput(_In):
    category: Literal["writing_style", "client", "dislike", "decision", "process", "other"]
    content: str = Field(min_length=5, max_length=1_000)
    subject: str = Field(default="", max_length=255)


class PreferenceUpdate(_In):
    content: str | None = Field(default=None, min_length=5, max_length=1_000)
    subject: str | None = Field(default=None, max_length=255)
    active: bool | None = None


class CommandInput(_In):
    text: str = Field(min_length=3, max_length=4_000)


def _goal(service: AutonomyService, goal) -> dict[str, object]:
    return row(
        goal,
        extra={
            "steps": rows(service.steps(goal.id)),
            "check_ins": rows(service.check_ins(goal.id)[:10]),
        },
    )


@router.get("/overview")
def overview(db: DB, user: CurrentUser) -> dict[str, object]:
    service, actor = ctx(db, user)
    return {
        "suggestions": rows(service.list_suggestions(actor, "pending")),
        "goals": [
            _goal(service, g)
            for g in service.list_goals(actor)
            if g.status in ("planning", "active")
        ],
        "kinds": KIND_LABELS,
        "auto_allowed": sorted(AUTO_ALLOWED),
        "categories": CATEGORY_LABELS,
        "agents": AGENT_NAMES,
        "can_manage": actor.manages,
    }


# --- goals ------------------------------------------------------------------------------


@router.get("/goals")
def list_goals(db: DB, user: CurrentUser):
    service, actor = ctx(db, user)
    return [_goal(service, g) for g in service.list_goals(actor)]


@router.post("/goals", status_code=status.HTTP_201_CREATED)
def create_goal(value: GoalInput, db: DB, user: CurrentUser, enqueue: Queue):
    service, actor = ctx(db, user)
    goal, job = call(lambda: service.create_goal(actor, value.model_dump()))
    enqueue(str(job.id))
    return {"goal": _goal(service, goal), "job_id": str(job.id)}


@router.get("/goals/{goal_id}")
def get_goal(goal_id: UUID, db: DB, user: CurrentUser):
    service, actor = ctx(db, user)
    return _goal(service, call(lambda: service.goal(actor, goal_id)))


@router.patch("/goals/{goal_id}")
def update_goal(goal_id: UUID, value: GoalUpdate, db: DB, user: CurrentUser):
    service, actor = ctx(db, user)
    goal = call(lambda: service.update_goal(actor, goal_id, value.model_dump(exclude_unset=True)))
    return _goal(service, goal)


@router.post("/goals/{goal_id}/check-ins")
def goal_check_in(goal_id: UUID, value: CheckInInput, db: DB, user: CurrentUser):
    service, actor = ctx(db, user)
    return _goal(service, call(lambda: service.check_in(actor, goal_id, value.value, value.note)))


@router.post("/goals/{goal_id}/review", status_code=status.HTTP_202_ACCEPTED)
def review_goal(goal_id: UUID, db: DB, user: CurrentUser, enqueue: Queue):
    service, actor = ctx(db, user)
    job = call(lambda: service.review_now(actor, goal_id))
    enqueue(str(job.id))
    return {"job_id": str(job.id)}


@router.post("/goal-steps/{step_id}/start")
def start_step(step_id: UUID, db: DB, user: CurrentUser):
    service, actor = ctx(db, user)
    return row(call(lambda: service.start_step(actor, step_id)))


# --- suggestions --------------------------------------------------------------------------


@router.get("/suggestions")
def list_suggestions(db: DB, user: CurrentUser, state: str | None = "pending"):
    service, actor = ctx(db, user)
    return rows(service.list_suggestions(actor, None if state == "all" else state))


@router.post("/suggestions/{suggestion_id}/decision")
def decide(suggestion_id: UUID, value: DecisionInput, db: DB, user: CurrentUser):
    service, actor = ctx(db, user)
    return row(call(lambda: service.decide(actor, suggestion_id, value.accept, value.note)))


@router.post("/scan", status_code=status.HTTP_202_ACCEPTED)
def scan_now(db: DB, user: CurrentUser):
    from app.autonomy.proactive import ProactiveScanner  # noqa: PLC0415

    _, actor = ctx(db, user)
    call(lambda: require_editor(actor))
    found = ProactiveScanner(db).scan(actor.workspace_id)
    return {"new_suggestions": found}


# --- trust ----------------------------------------------------------------------------


@router.get("/policies")
def list_policies(db: DB, user: CurrentUser):
    service, actor = ctx(db, user)
    return rows(service.list_policies(actor))


@router.put("/policies/{kind}")
def set_policy(kind: str, value: PolicyInput, db: DB, user: CurrentUser):
    service, actor = ctx(db, user)
    return row(call(lambda: service.set_policy(actor, kind[:64], value.model_dump())))


# --- memory ---------------------------------------------------------------------------


@router.get("/preferences")
def list_preferences(db: DB, user: CurrentUser):
    service, actor = ctx(db, user)
    return rows(service.list_preferences(actor))


@router.post("/preferences", status_code=status.HTTP_201_CREATED)
def add_preference(value: PreferenceInput, db: DB, user: CurrentUser):
    service, actor = ctx(db, user)
    call(lambda: require_editor(actor))
    item = service.remember(actor.workspace_id, None, **value.model_dump())
    db.commit()
    return row(item)


@router.patch("/preferences/{item_id}")
def update_preference(item_id: UUID, value: PreferenceUpdate, db: DB, user: CurrentUser):
    service, actor = ctx(db, user)
    return row(
        call(
            lambda: service.update_preference(actor, item_id, value.model_dump(exclude_unset=True))
        )
    )


@router.delete("/preferences/{item_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_preference(item_id: UUID, db: DB, user: CurrentUser):
    service, actor = ctx(db, user)
    call(lambda: service.delete_preference(actor, item_id))


# --- hand-offs and timeline -----------------------------------------------------------


@router.get("/handoffs")
def list_handoffs(db: DB, user: CurrentUser):
    service, actor = ctx(db, user)
    return rows(service.list_handoffs(actor))


@router.get("/timeline")
def timeline(db: DB, user: CurrentUser, days: int = 7):
    _, actor = ctx(db, user)
    return [
        {**e, "at": e["at"].isoformat() if hasattr(e["at"], "isoformat") else e["at"]}
        for e in TimelineService(db).entries(actor, days)
    ]


# --- voice ----------------------------------------------------------------------------


@router.post("/voice")
async def voice_command(
    db: DB,
    user: CurrentUser,
    audio: Annotated[UploadFile, File()],
    create: Annotated[bool, Form()] = False,
    language: Annotated[str, Form(max_length=8)] = "pt",
) -> dict[str, object]:
    """Transcribe a short spoken instruction locally. With `create`, it becomes a command."""
    _, actor = ctx(db, user)
    call(lambda: require_editor(actor))
    content = await audio.read(speech.MAX_AUDIO_BYTES // 20 + 1)
    if not content or len(content) > speech.MAX_AUDIO_BYTES // 20:
        raise HTTPException(status_code=413, detail="Voice notes are limited to 10 MB")
    suffix = Path(audio.filename or "voz.webm").suffix.lower() or ".webm"
    with tempfile.NamedTemporaryFile(suffix=suffix) as handle:
        handle.write(content)
        handle.flush()
        text, duration = call(lambda: speech.TRANSCRIBER(Path(handle.name), language))
    if not text:
        raise HTTPException(status_code=422, detail="No speech was recognised")
    result: dict[str, object] = {"text": text, "duration_seconds": duration}
    if create:
        command = create_command(
            db, actor.workspace_id, actor.user_id, f"[Pedido por voz] {text[:4_000]}"
        )
        db.commit()
        result["command_id"] = str(command.id)
    return result


@router.post("/commands", status_code=status.HTTP_201_CREATED)
def quick_command(value: CommandInput, db: DB, user: CurrentUser):
    _, actor = ctx(db, user)
    call(lambda: require_editor(actor))
    command = create_command(db, actor.workspace_id, actor.user_id, value.text)
    db.commit()
    return {"command_id": str(command.id)}
