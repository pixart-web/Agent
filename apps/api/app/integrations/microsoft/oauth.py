"""Microsoft identity platform (v2.0) OAuth for Outlook mail and calendar."""

from datetime import UTC, datetime, timedelta
from urllib.parse import urlencode
from uuid import UUID, uuid4

import httpx

from app.core.config import Settings
from app.integrations.email.errors import EmailAuthenticationError, EmailTransientError
from app.integrations.oauth_state import (
    IntegrationOAuthStateCodec,
    InvalidOAuthStateError,
    OAuthStateClaims,
)

LOGIN = "https://login.microsoftonline.com"
OAUTH_PROVIDER = "microsoft"
OAUTH_PURPOSE = "microsoft_oauth"


class MicrosoftOAuthClient:
    def __init__(self, settings: Settings, transport: httpx.BaseTransport | None = None) -> None:
        self.settings = settings
        self.transport = transport

    @property
    def scopes(self) -> list[str]:
        values = ["offline_access", "User.Read", "Mail.Read", "Calendars.ReadWrite"]
        if self.settings.email_send_enabled:
            values.append("Mail.Send")
        if self.settings.email_mark_read_enabled:
            values.append("Mail.ReadWrite")
        return values

    def _url(self, path: str) -> str:
        return f"{LOGIN}/{self.settings.microsoft_tenant}/oauth2/v2.0/{path}"

    def issue_state(self, user_id: UUID, *, state_id: UUID, expires_at: datetime) -> str:
        now = datetime.now(UTC)
        return IntegrationOAuthStateCodec(self.settings, OAUTH_PURPOSE).issue(
            user_id, state_id or uuid4(), now, expires_at or now + timedelta(minutes=10)
        )

    def decode_state(self, state: str) -> OAuthStateClaims:
        try:
            return IntegrationOAuthStateCodec(self.settings, OAUTH_PURPOSE).decode(state)
        except InvalidOAuthStateError as error:
            raise EmailAuthenticationError("OAuth authorization could not be validated") from error

    def authorization_url(self, state: str) -> str:
        params = {
            "client_id": self.settings.microsoft_client_id,
            "redirect_uri": self.settings.microsoft_redirect_uri,
            "response_type": "code",
            "response_mode": "query",
            "scope": " ".join(self.scopes),
            "prompt": "select_account",
            "state": state,
        }
        return f"{self._url('authorize')}?{urlencode(params)}"

    def exchange_code(self, code: str) -> dict[str, object]:
        return self._token(
            {
                "code": code,
                "grant_type": "authorization_code",
                "redirect_uri": self.settings.microsoft_redirect_uri,
                "scope": " ".join(self.scopes),
            }
        )

    def refresh(self, refresh_token: str) -> str:
        payload = self._token(
            {
                "refresh_token": refresh_token,
                "grant_type": "refresh_token",
                "scope": " ".join(self.scopes),
            }
        )
        token = payload.get("access_token")
        if not isinstance(token, str):
            raise EmailAuthenticationError("Microsoft token response has no access token")
        return token

    def _token(self, data: dict[str, object]) -> dict[str, object]:
        if not self.settings.microsoft_client_id or self.settings.microsoft_client_secret is None:
            raise EmailAuthenticationError("Microsoft 365 is not configured on this installation")
        data = {
            **data,
            "client_id": self.settings.microsoft_client_id,
            "client_secret": self.settings.microsoft_client_secret.get_secret_value(),
        }
        try:
            with httpx.Client(timeout=30, transport=self.transport) as client:
                response = client.post(self._url("token"), data=data)
        except httpx.HTTPError as error:
            raise EmailTransientError("Microsoft sign-in is unavailable") from error
        if response.status_code >= 400:
            raise EmailAuthenticationError("Microsoft refused the authorization")
        body = response.json()
        return body if isinstance(body, dict) else {}
