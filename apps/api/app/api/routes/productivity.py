from collections.abc import Callable
from datetime import datetime
from decimal import Decimal
from typing import Annotated, Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy.orm import Session, sessionmaker

from app.api.dependencies.auth import get_current_active_user
from app.api.routes.autopilot import Enqueue, get_autopilot_enqueue
from app.autopilot.schemas import JobRead
from app.autopilot.service import AutopilotError
from app.core.config import Settings, get_settings
from app.db.session import get_db
from app.execution.context import ExecutionContext
from app.integrations.credentials import EnvironmentCredentialProvider
from app.integrations.email.errors import EmailError
from app.integrations.email.schemas import EmailListInput
from app.integrations.email.service import EmailService
from app.models.user import User
from app.productivity.service import ProductivityService

router = APIRouter(tags=["productivity"])
DB = Annotated[Session, Depends(get_db)]
CurrentUser = Annotated[User, Depends(get_current_active_user)]


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Read(BaseModel):
    model_config = ConfigDict(from_attributes=True)


def _call[T](fn: Callable[[], T]) -> T:
    try:
        return fn()
    except AutopilotError as error:
        raise HTTPException(status_code=error.status_code, detail=str(error)) from error


def _ctx(db: Session, user: User):
    service = ProductivityService(db)
    return service, _call(lambda: service.actor(user))


def _aware(cls, value: datetime | None) -> datetime | None:
    if value is not None and value.tzinfo is None:
        raise ValueError("Dates must include a timezone")
    return value


def aware(*fields: str):
    return field_validator(*fields)(_aware)


# --- today -------------------------------------------------------------------------------------


@router.get("/productivity/today")
def today(db: DB, user: CurrentUser) -> dict[str, object]:
    service, actor = _ctx(db, user)
    return service.today(actor)


# --- reminders ---------------------------------------------------------------------------------


class ReminderInput(Strict):
    title: str = Field(min_length=1, max_length=255)
    notes: str = Field(default="", max_length=4_000)
    remind_at: datetime
    related_type: (
        Literal["task", "client", "opportunity", "proposal", "content", "email"] | None
    ) = None
    related_id: UUID | None = None
    href: str | None = Field(default=None, max_length=512, pattern=r"^/dashboard[\w\-/?=&.%]*$")

    _tz = aware("remind_at")


class ReminderUpdate(Strict):
    title: str | None = Field(default=None, min_length=1, max_length=255)
    notes: str | None = Field(default=None, max_length=4_000)
    remind_at: datetime | None = None
    status: Literal["pending", "done", "dismissed"] | None = None

    _tz = aware("remind_at")


class ReminderRead(Read):
    id: UUID
    title: str
    notes: str
    remind_at: datetime
    status: str
    related_type: str | None
    related_id: UUID | None
    href: str | None
    created_at: datetime


@router.get("/productivity/reminders", response_model=list[ReminderRead])
def list_reminders(db: DB, user: CurrentUser, include_closed: bool = False):
    service, actor = _ctx(db, user)
    return service.list_reminders(actor, include_closed)


@router.post(
    "/productivity/reminders", response_model=ReminderRead, status_code=status.HTTP_201_CREATED
)
def create_reminder(value: ReminderInput, db: DB, user: CurrentUser):
    service, actor = _ctx(db, user)
    return _call(lambda: service.create_reminder(actor, **value.model_dump()))


@router.patch("/productivity/reminders/{reminder_id}", response_model=ReminderRead)
def update_reminder(reminder_id: UUID, value: ReminderUpdate, db: DB, user: CurrentUser):
    service, actor = _ctx(db, user)
    return _call(
        lambda: service.update_reminder(actor, reminder_id, **value.model_dump(exclude_unset=True))
    )


# --- email triage ------------------------------------------------------------------------------


class TriageRequest(Strict):
    account_id: UUID
    limit: int = Field(default=20, ge=1, le=50)


class TriageRead(Read):
    id: UUID
    account_id: UUID
    message_id: str
    thread_id: str
    subject: str
    sender: str
    received_at: datetime | None
    summary: str
    importance: str
    category: str
    needs_reply: bool
    suggested_action: str
    handled: bool
    command_id: UUID | None
    created_at: datetime


class HandledInput(Strict):
    handled: bool = True


def _context(user_id: UUID) -> ExecutionContext:
    identifier = uuid4()
    return ExecutionContext(
        user_id=user_id,
        command_id=identifier,
        task_id=identifier,
        action_id=identifier,
        execution_id=identifier,
        correlation_id=identifier,
        credentials=EnvironmentCredentialProvider(),
    )


def fetch_inbox(
    db: Session, settings: Settings, user: User, account_id: UUID, limit: int
) -> list[dict[str, object]]:
    service = EmailService(
        settings=settings, session_factory=sessionmaker(bind=db.get_bind(), expire_on_commit=False)
    )
    page = service.list_messages(
        _context(user.id), EmailListInput(account_id=account_id, limit=limit)
    )
    return [
        {
            "id": message.id,
            "thread_id": message.thread_id,
            "subject": message.subject,
            "sender": (
                f"{message.sender.name} <{message.sender.address}>"
                if message.sender.name
                else str(message.sender.address)
            ),
            "received_at": message.sent_at.isoformat() if message.sent_at else None,
            "snippet": message.snippet,
        }
        for message in page.messages
    ]


InboxFetcher = Callable[[Session, Settings, User, UUID, int], list[dict[str, object]]]


def get_inbox_fetcher() -> InboxFetcher:
    return fetch_inbox


@router.post("/email/triage", response_model=JobRead, status_code=status.HTTP_202_ACCEPTED)
def start_triage(
    value: TriageRequest,
    db: DB,
    user: CurrentUser,
    settings: Annotated[Settings, Depends(get_settings)],
    enqueue: Annotated[Enqueue, Depends(get_autopilot_enqueue)],
    fetch: Annotated[InboxFetcher, Depends(get_inbox_fetcher)],
):
    service, actor = _ctx(db, user)
    try:
        messages = fetch(db, settings, user, value.account_id, value.limit)
    except EmailError as error:
        raise HTTPException(status_code=409, detail=str(error)) from error
    job = _call(lambda: service.start_triage(actor, value.account_id, messages))
    if job.status == "queued":
        enqueue(str(job.id))
    return job


@router.get("/email/triage", response_model=list[TriageRead])
def list_triage(
    db: DB,
    user: CurrentUser,
    needs_reply: bool | None = None,
    include_handled: bool = False,
):
    service, actor = _ctx(db, user)
    return service.list_triage(actor, needs_reply, include_handled)


@router.post("/email/triage/{triage_id}/handled", response_model=TriageRead)
def mark_handled(triage_id: UUID, value: HandledInput, db: DB, user: CurrentUser):
    service, actor = _ctx(db, user)
    return _call(lambda: service.mark_handled(actor, triage_id, value.handled))


@router.post("/email/triage/{triage_id}/command", status_code=status.HTTP_201_CREATED)
def command_from_email(triage_id: UUID, db: DB, user: CurrentUser) -> dict[str, str]:
    service, actor = _ctx(db, user)
    command = _call(lambda: service.command_from_email(actor, triage_id))
    return {"command_id": str(command.id)}


# --- CRM proposals and commercial report -------------------------------------------------------


class ProposalInput(Strict):
    client_id: UUID
    opportunity_id: UUID | None = None
    title: str = Field(min_length=1, max_length=255)
    reference: str = Field(default="", max_length=64)
    amount: Decimal = Field(ge=0, le=Decimal("999999999999"), decimal_places=2)
    currency: str = Field(default="EUR", pattern=r"^[A-Z]{3}$")
    document_url: str = Field(default="", max_length=2_048)
    notes: str = Field(default="", max_length=5_000)
    valid_until: datetime | None = None
    follow_up_at: datetime | None = None

    @field_validator("document_url")
    @classmethod
    def https(cls, value: str) -> str:
        if value and not value.startswith(("https://", "http://")):
            raise ValueError("Use an http(s) address")
        return value

    _tz = aware("valid_until", "follow_up_at")


class ProposalUpdate(Strict):
    title: str | None = Field(default=None, min_length=1, max_length=255)
    amount: Decimal | None = Field(default=None, ge=0, decimal_places=2)
    notes: str | None = Field(default=None, max_length=5_000)
    document_url: str | None = Field(default=None, max_length=2_048)
    valid_until: datetime | None = None
    follow_up_at: datetime | None = None
    status: Literal["draft", "sent", "accepted", "rejected", "expired"] | None = None

    _tz = aware("valid_until", "follow_up_at")


class ProposalRead(Read):
    id: UUID
    client_id: UUID
    opportunity_id: UUID | None
    title: str
    reference: str
    amount: Decimal
    currency: str
    status: str
    document_url: str
    notes: str
    sent_at: datetime | None
    valid_until: datetime | None
    follow_up_at: datetime | None
    decided_at: datetime | None
    created_at: datetime


class FollowUpInput(Strict):
    next_follow_up_at: datetime | None

    _tz = aware("next_follow_up_at")


@router.get("/crm/proposals", response_model=list[ProposalRead])
def list_proposals(
    db: DB,
    user: CurrentUser,
    client_id: UUID | None = None,
    proposal_status: Annotated[str | None, Query(alias="status", max_length=16)] = None,
):
    service, actor = _ctx(db, user)
    return service.list_proposals(actor, client_id, proposal_status)


@router.post("/crm/proposals", response_model=ProposalRead, status_code=status.HTTP_201_CREATED)
def create_proposal(value: ProposalInput, db: DB, user: CurrentUser):
    service, actor = _ctx(db, user)
    return _call(lambda: service.create_proposal(actor, value.model_dump()))


@router.patch("/crm/proposals/{proposal_id}", response_model=ProposalRead)
def update_proposal(proposal_id: UUID, value: ProposalUpdate, db: DB, user: CurrentUser):
    service, actor = _ctx(db, user)
    return _call(
        lambda: service.update_proposal(actor, proposal_id, value.model_dump(exclude_unset=True))
    )


@router.put("/crm/opportunities/{opportunity_id}/follow-up")
def set_follow_up(
    opportunity_id: UUID, value: FollowUpInput, db: DB, user: CurrentUser
) -> dict[str, object]:
    service, actor = _ctx(db, user)
    opportunity = _call(
        lambda: service.set_follow_up(actor, opportunity_id, value.next_follow_up_at)
    )
    return {
        "id": str(opportunity.id),
        "next_follow_up_at": (
            opportunity.next_follow_up_at.isoformat() if opportunity.next_follow_up_at else None
        ),
    }


@router.get("/crm/reports/commercial")
def commercial_report(
    db: DB, user: CurrentUser, days: Annotated[int, Query(ge=1, le=365)] = 30
) -> dict[str, object]:
    service, actor = _ctx(db, user)
    return service.commercial_report(actor, days)


# --- teams -------------------------------------------------------------------------------------


class TeamInput(Strict):
    name: str = Field(min_length=1, max_length=120)
    description: str = Field(default="", max_length=2_000)
    lead_user_id: UUID | None = None


class TeamMemberInput(Strict):
    user_id: UUID


@router.get("/workspaces/teams")
def list_teams(db: DB, user: CurrentUser) -> list[dict[str, object]]:
    service, actor = _ctx(db, user)
    return [
        {
            "id": str(team.id),
            "name": team.name,
            "description": team.description,
            "lead_user_id": str(team.lead_user_id) if team.lead_user_id else None,
            "members": [
                {"user_id": str(m.id), "email": m.email, "full_name": m.full_name} for m in members
            ],
        }
        for team, members in service.list_teams(actor)
    ]


@router.post("/workspaces/teams", status_code=status.HTTP_201_CREATED)
def create_team(value: TeamInput, db: DB, user: CurrentUser) -> dict[str, str]:
    service, actor = _ctx(db, user)
    team = _call(
        lambda: service.create_team(actor, value.name, value.description, value.lead_user_id)
    )
    return {"id": str(team.id), "name": team.name}


@router.post("/workspaces/teams/{team_id}/members", status_code=status.HTTP_204_NO_CONTENT)
def add_team_member(team_id: UUID, value: TeamMemberInput, db: DB, user: CurrentUser) -> Response:
    service, actor = _ctx(db, user)
    _call(lambda: service.add_team_member(actor, team_id, value.user_id))
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.delete("/workspaces/teams/{team_id}/members/{user_id}", status_code=204)
def remove_team_member(team_id: UUID, user_id: UUID, db: DB, user: CurrentUser) -> Response:
    service, actor = _ctx(db, user)
    _call(lambda: service.remove_team_member(actor, team_id, user_id))
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.delete("/workspaces/teams/{team_id}", status_code=204)
def delete_team(team_id: UUID, db: DB, user: CurrentUser) -> Response:
    service, actor = _ctx(db, user)
    _call(lambda: service.delete_team(actor, team_id))
    return Response(status_code=status.HTTP_204_NO_CONTENT)
