from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator

AppStatus = Literal["unsupported", "requires_setup", "available", "unavailable"]


class PixartApplicationRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    key: str
    name: str
    description: str | None
    base_url: str | None
    api_version: str | None
    docs_url: str | None
    status: AppStatus
    last_health_status: str | None
    last_health_at: datetime | None


class PixartApplicationCreate(BaseModel):
    key: str = Field(min_length=2, max_length=64, pattern=r"^[a-z0-9][a-z0-9-]*$")
    name: str = Field(min_length=2, max_length=120)
    description: str | None = Field(default=None, max_length=500)
    base_url: str | None = Field(default=None, max_length=500)
    api_version: str | None = Field(default=None, max_length=32)
    docs_url: str | None = Field(default=None, max_length=500)

    @field_validator("base_url", "docs_url")
    @classmethod
    def _http_url(cls, value: str | None) -> str | None:
        if value is None or value == "":
            return None
        if not value.startswith(("https://", "http://")):
            raise ValueError("Use a full http(s) address")
        return value.rstrip("/")


class PixartApplicationUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=120)
    description: str | None = Field(default=None, max_length=500)
    base_url: str | None = Field(default=None, max_length=500)
    api_version: str | None = Field(default=None, max_length=32)
    docs_url: str | None = Field(default=None, max_length=500)
    status: AppStatus | None = None

    _http_url = field_validator("base_url", "docs_url")(PixartApplicationCreate._http_url.__func__)


class PixartConnectionCreate(BaseModel):
    credential: str = Field(min_length=8, max_length=4096)
    scopes: list[str] = Field(min_length=1, max_length=20)
    external_ref: str | None = Field(default=None, max_length=200)


class PixartConnectionRotate(BaseModel):
    credential: str | None = Field(default=None, min_length=8, max_length=4096)


class PixartCapabilityRead(BaseModel):
    key: str
    description: str
    writes: bool
    requires_approval: bool


class PixartEventRead(BaseModel):
    event_id: str
    event_type: str
    occurred_at: datetime


class PixartConnectionRead(BaseModel):
    id: UUID
    application_key: str
    application_name: str
    status: str
    scopes: list[str]
    capabilities: list[PixartCapabilityRead]
    last_error: str | None
    last_checked_at: datetime | None
    credential_rotated_at: datetime | None
    events_total: int
    recent_events: list[PixartEventRead]


class PixartConnectionSecret(BaseModel):
    """Returned once when a connection is created or rotated; never again."""

    connection_id: UUID
    webhook_url_path: str
    webhook_secret: str
