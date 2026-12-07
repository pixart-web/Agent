"""Connected services (WhatsApp Business, invoicing, WordPress, cloud files), meetings,
document OCR and the Microsoft 365 connection."""

from datetime import datetime, timedelta
from typing import Annotated, Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from app.api.dependencies.auth import get_current_active_user
from app.api.routes.autopilot import Enqueue, get_autopilot_enqueue
from app.api.routes.kiko import call
from app.api.serialize import row, rows
from app.autonomy.common import actor_for, require_editor, require_manager
from app.connectors.accounts import REQUIREMENTS, ConnectorService
from app.connectors.files import FileImportService
from app.connectors.meetings import MeetingService
from app.connectors.whatsapp import WhatsAppService
from app.core.config import Settings, get_settings
from app.core.time import utc_now
from app.db.session import get_db
from app.ecosystem import speech
from app.ecosystem.ocr import IMAGE_SUFFIXES, queue_ocr
from app.models.user import User
from app.workspaces.security_service import record_audit

router = APIRouter(tags=["connectors"])
DB = Annotated[Session, Depends(get_db)]
CurrentUser = Annotated[User, Depends(get_current_active_user)]
Queue = Annotated[Enqueue, Depends(get_autopilot_enqueue)]
Provider = Literal[
    "whatsapp",
    "invoicexpress",
    "moloni",
    "vendus",
    "wordpress",
    "google_drive",
    "onedrive",
    "dropbox",
]


class _In(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ConnectorInput(_In):
    provider: Provider
    name: str = Field(min_length=2, max_length=120)
    mode: Literal["live", "simulation"] = "simulation"
    base_url: str = Field(default="", max_length=1024)
    settings: dict[str, object] = Field(default_factory=dict)
    credentials: dict[str, str] = Field(default_factory=dict)


class ConnectorUpdate(_In):
    name: str | None = Field(default=None, min_length=2, max_length=120)
    mode: Literal["live", "simulation"] | None = None
    base_url: str | None = Field(default=None, max_length=1024)
    settings: dict[str, object] | None = None
    credentials: dict[str, str] | None = None


class SendInput(_In):
    to: str = Field(min_length=8, max_length=32)
    body: str = Field(min_length=1, max_length=4_000)


class ImportInput(_In):
    file_id: str = Field(min_length=1, max_length=1024)
    name: str = Field(min_length=1, max_length=255)
    category: str = Field(default="procedure", max_length=32)
    sensitivity: Literal["internal", "confidential", "restricted"] = "internal"


class TasksInput(_In):
    indexes: list[int] = Field(min_length=1, max_length=25)


@router.get("/connectors")
def list_connectors(db: DB, user: CurrentUser):
    actor = call(lambda: actor_for(db, user))
    return {
        "accounts": rows(ConnectorService(db).list(actor)),
        "requirements": {
            k: {"credentials": list(v["credentials"]), "settings": list(v["settings"])}
            for k, v in REQUIREMENTS.items()
        },
        "can_manage": actor.manages,
        "public_api_url": get_settings().public_api_url,
        "webhook_base_url": webhook_base_url(get_settings()),
    }


def webhook_base_url(settings: Settings) -> str:
    """Where Meta reaches Kiko: the tunnel address written by kiko-local.sh, if running."""
    if settings.webhook_public_url_file:
        from pathlib import Path  # noqa: PLC0415

        path = Path(settings.webhook_public_url_file).expanduser()
        try:
            value = path.read_text(encoding="utf-8").strip()
        except OSError:
            value = ""
        if value.startswith("https://"):
            return value.rstrip("/")
    return (settings.webhook_public_url or settings.public_api_url).rstrip("/")


@router.post("/connectors", status_code=status.HTTP_201_CREATED)
def create_connector(value: ConnectorInput, db: DB, user: CurrentUser):
    actor = call(lambda: actor_for(db, user))
    return row(call(lambda: ConnectorService(db).create(actor, value.model_dump())))


@router.patch("/connectors/{account_id}")
def update_connector(account_id: UUID, value: ConnectorUpdate, db: DB, user: CurrentUser):
    actor = call(lambda: actor_for(db, user))
    return row(
        call(
            lambda: ConnectorService(db).update(
                actor, account_id, value.model_dump(exclude_unset=True)
            )
        )
    )


@router.delete("/connectors/{account_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_connector(account_id: UUID, db: DB, user: CurrentUser):
    actor = call(lambda: actor_for(db, user))
    call(lambda: ConnectorService(db).delete(actor, account_id))


# --- WhatsApp -----------------------------------------------------------------------------


@router.get("/connectors/{account_id}/whatsapp")
def whatsapp_conversations(account_id: UUID, db: DB, user: CurrentUser, number: str | None = None):
    from sqlalchemy import func, select  # noqa: PLC0415

    from app.models.connectors import WhatsAppMessage  # noqa: PLC0415

    actor = call(lambda: actor_for(db, user))
    account = call(lambda: ConnectorService(db).get(actor, account_id))
    if number:
        return rows(WhatsAppService(db).conversation(account, number))
    latest = db.execute(
        select(WhatsAppMessage.contact_number, func.max(WhatsAppMessage.created_at), func.count())
        .where(WhatsAppMessage.account_id == account.id)
        .group_by(WhatsAppMessage.contact_number)
        .order_by(func.max(WhatsAppMessage.created_at).desc())
        .limit(100)
    ).all()
    return [
        {"number": n, "last_at": t.isoformat() if t else None, "messages": c} for n, t, c in latest
    ]


@router.post("/connectors/{account_id}/whatsapp/send", status_code=status.HTTP_201_CREATED)
def whatsapp_send(account_id: UUID, value: SendInput, db: DB, user: CurrentUser):
    actor = call(lambda: actor_for(db, user))
    call(lambda: require_editor(actor))
    account = call(lambda: ConnectorService(db).get(actor, account_id))
    record = call(lambda: WhatsAppService(db).send(account, value.to, value.body))
    db.commit()
    return row(record)


class ActivateInput(_In):
    pin: str = Field(pattern=r"^\d{6}$")
    business_account_id: str | None = Field(default=None, pattern=r"^\d{5,32}$")


@router.post("/connectors/{account_id}/whatsapp/activate")
def whatsapp_activate(account_id: UUID, value: ActivateInput, db: DB, user: CurrentUser):
    """Register the number on the Cloud API and subscribe the app to its business account.
    The PIN becomes the number's two-step verification PIN; it is not stored."""
    actor = call(lambda: actor_for(db, user))
    call(lambda: require_manager(actor))
    account = call(lambda: ConnectorService(db).get(actor, account_id))
    if account.provider != "whatsapp":
        raise HTTPException(status_code=404, detail="Not found")
    result = call(
        lambda: WhatsAppService(db).activate(account, value.pin, value.business_account_id)
    )
    record_audit(
        db,
        actor.user_id,
        "whatsapp_number_activated",
        "connector_account",
        account.id,
        {"workspace_id": str(actor.workspace_id), "number": result.get("display_phone_number")},
    )
    db.commit()
    return result


@router.post(
    "/connectors/{account_id}/whatsapp/simulate-inbound", status_code=status.HTTP_201_CREATED
)
def whatsapp_simulate(account_id: UUID, value: SendInput, db: DB, user: CurrentUser):
    """Simulation-mode accounts only: inject an inbound message to test the flow locally."""
    actor = call(lambda: actor_for(db, user))
    call(lambda: require_manager(actor))
    account = call(lambda: ConnectorService(db).get(actor, account_id))
    if account.mode != "simulation":
        raise HTTPException(
            status_code=409, detail="Only simulation accounts accept simulated messages"
        )
    payload = {
        "entry": [
            {
                "changes": [
                    {
                        "value": {
                            "contacts": [{"wa_id": value.to, "profile": {"name": "Teste"}}],
                            "messages": [
                                {
                                    "id": f"sim-{uuid4().hex}",
                                    "from": value.to,
                                    "type": "text",
                                    "text": {"body": value.body},
                                }
                            ],
                        }
                    }
                ]
            }
        ]
    }
    return {"handled": WhatsAppService(db).receive(account, payload)}


# --- cloud files --------------------------------------------------------------------------


@router.get("/connectors/{account_id}/files")
def browse_files(account_id: UUID, db: DB, user: CurrentUser, folder: str | None = None):
    actor = call(lambda: actor_for(db, user))
    return call(lambda: FileImportService(db).browse(actor, account_id, folder))


@router.post("/connectors/{account_id}/files/import", status_code=status.HTTP_201_CREATED)
def import_file(account_id: UUID, value: ImportInput, db: DB, user: CurrentUser, enqueue: Queue):
    actor = call(lambda: actor_for(db, user))
    result = call(
        lambda: FileImportService(db).import_file(
            actor, account_id, value.file_id, value.name, value.category, value.sensitivity
        )
    )
    if "ocr_job_id" in result:
        enqueue(str(result["ocr_job_id"]))
    return result


# --- OCR ----------------------------------------------------------------------------------


@router.post("/knowledge-ocr", status_code=status.HTTP_202_ACCEPTED)
async def upload_for_ocr(
    db: DB,
    user: CurrentUser,
    enqueue: Queue,
    file: Annotated[UploadFile, File()],
    category: Annotated[str, Form(max_length=32)] = "procedure",
    sensitivity: Annotated[Literal["internal", "confidential", "restricted"], Form()] = "internal",
):
    actor = call(lambda: actor_for(db, user))
    call(lambda: require_editor(actor))
    name = file.filename or "documento.pdf"
    suffix = "." + name.rsplit(".", 1)[-1].lower() if "." in name else ""
    if suffix not in IMAGE_SUFFIXES | {".pdf"}:
        raise HTTPException(status_code=422, detail="Use a PDF or an image (PNG, JPG, WEBP)")
    content = await file.read(25_000_001)
    if not content or len(content) > 25_000_000:
        raise HTTPException(status_code=413, detail="Documents are limited to 25 MB")
    job = queue_ocr(db, actor.workspace_id, actor.user_id, name, content, category, sensitivity)
    enqueue(str(job.id))
    return {"job_id": str(job.id)}


# --- meetings -----------------------------------------------------------------------------


@router.get("/meetings")
def list_meetings(db: DB, user: CurrentUser):
    actor = call(lambda: actor_for(db, user))
    return rows(MeetingService(db).list_meetings(actor), hide=frozenset({"transcript"}))


@router.post("/meetings", status_code=status.HTTP_202_ACCEPTED)
async def upload_meeting(
    db: DB,
    user: CurrentUser,
    enqueue: Queue,
    audio: Annotated[UploadFile, File()],
    title: Annotated[str, Form(min_length=3, max_length=255)],
    client_id: Annotated[UUID | None, Form()] = None,
    held_at: Annotated[datetime | None, Form()] = None,
    language: Annotated[str, Form(max_length=8)] = "pt",
):
    actor = call(lambda: actor_for(db, user))
    content = await audio.read(speech.MAX_AUDIO_BYTES + 1)
    meeting, job = call(
        lambda: MeetingService(db).upload(
            actor,
            title=title,
            filename=audio.filename or "reuniao.m4a",
            content=content,
            client_id=client_id,
            held_at=held_at,
            language=language,
        )
    )
    enqueue(str(job.id))
    return {"meeting": row(meeting), "job_id": str(job.id)}


@router.get("/meetings/{meeting_id}")
def get_meeting(meeting_id: UUID, db: DB, user: CurrentUser):
    actor = call(lambda: actor_for(db, user))
    return row(call(lambda: MeetingService(db).get(actor, meeting_id)))


@router.post("/meetings/{meeting_id}/tasks", status_code=status.HTTP_201_CREATED)
def meeting_tasks(meeting_id: UUID, value: TasksInput, db: DB, user: CurrentUser):
    actor = call(lambda: actor_for(db, user))
    return {
        "command_ids": call(
            lambda: MeetingService(db).create_tasks(actor, meeting_id, value.indexes)
        )
    }


@router.delete("/meetings/{meeting_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_meeting(meeting_id: UUID, db: DB, user: CurrentUser):
    from pathlib import Path  # noqa: PLC0415

    actor = call(lambda: actor_for(db, user))
    call(lambda: require_editor(actor))
    meeting = call(lambda: MeetingService(db).get(actor, meeting_id))
    if meeting.audio_path:
        Path(meeting.audio_path).unlink(missing_ok=True)
    db.delete(meeting)
    db.commit()


# --- Microsoft 365 --------------------------------------------------------------------------


@router.post("/integrations/microsoft/connect")
def microsoft_connect(
    db: DB, user: CurrentUser, settings: Annotated[Settings, Depends(get_settings)]
):
    from app.integrations.microsoft.oauth import (  # noqa: PLC0415
        OAUTH_PROVIDER,
        OAUTH_PURPOSE,
        MicrosoftOAuthClient,
    )
    from app.models.integration_oauth_state import IntegrationOAuthState  # noqa: PLC0415

    if (
        not settings.microsoft_integration_enabled
        or not settings.microsoft_client_id
        or not settings.microsoft_redirect_uri
    ):
        raise HTTPException(
            status_code=409, detail="Microsoft 365 is not configured on this installation"
        )
    if settings.integration_encryption_key is None:
        raise HTTPException(status_code=409, detail="Integration encryption key is not configured")
    oauth = MicrosoftOAuthClient(settings)
    state = IntegrationOAuthState(
        user_id=user.id,
        workspace_id=user.active_workspace_id,
        provider=OAUTH_PROVIDER,
        purpose=OAUTH_PURPOSE,
        expires_at=utc_now() + timedelta(minutes=settings.email_oauth_state_expire_minutes),
    )
    db.add(state)
    db.flush()
    token = oauth.issue_state(user.id, state_id=state.id, expires_at=state.expires_at)
    db.commit()
    return {"authorization_url": oauth.authorization_url(token)}


def microsoft_status(settings: Settings) -> dict[str, object]:
    return {
        "enabled": settings.microsoft_integration_enabled and bool(settings.microsoft_client_id),
        "tenant": settings.microsoft_tenant,
    }


@router.get("/integrations/microsoft/status")
def microsoft_status_route(user: CurrentUser, settings: Annotated[Settings, Depends(get_settings)]):
    return microsoft_status(settings)
