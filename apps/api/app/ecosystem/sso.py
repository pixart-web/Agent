"""Kiko as an OpenID Connect provider for Pixart apps ("Entrar com Kiko").

Authorization-code flow with optional PKCE (S256). The consent screen is a Kiko web page: the
signed-in person approves, the web calls `authorize` and is sent back to the app with a one-use
code (2 minutes). The app exchanges it at /token with its client secret and receives an RS256
id_token and access token (verifiable with /jwks). Only members of the client's workspace can
sign in. The signing key lives outside the repository (SSO_SIGNING_KEY_FILE)."""

import base64
import hashlib
import hmac
import secrets
import threading
from dataclasses import dataclass
from datetime import timedelta
from pathlib import Path
from urllib.parse import urlencode, urlparse
from uuid import UUID

import jwt
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.autonomy.common import (
    Actor,
    AutopilotConflict,
    AutopilotNotFound,
    require_manager,
)
from app.core.config import get_settings
from app.core.time import utc_now
from app.models.ecosystem import SsoAuthorizationCode, SsoClient
from app.models.knowledge import WorkspaceMember
from app.models.user import User
from app.workspaces.security_service import record_audit

SCOPES = frozenset({"openid", "profile", "email"})
_lock = threading.Lock()
_key_cache: dict[str, object] = {}


class SsoError(ValueError):
    """OAuth error returned to the client app (error code, description)."""

    def __init__(self, code: str, description: str) -> None:
        super().__init__(description)
        self.code = code
        self.description = description


def _hash(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def issuer() -> str:
    settings = get_settings()
    return (settings.sso_issuer or settings.public_api_url).rstrip("/") + "/api/v1/sso"


def signing_key() -> rsa.RSAPrivateKey:
    path = Path(get_settings().sso_signing_key_file).expanduser()
    with _lock:
        cached = _key_cache.get(str(path))
        if cached is not None:
            return cached  # type: ignore[return-value]
        if path.exists():
            key = serialization.load_pem_private_key(path.read_bytes(), password=None)
        else:
            key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(
                key.private_bytes(
                    serialization.Encoding.PEM,
                    serialization.PrivateFormat.PKCS8,
                    serialization.NoEncryption(),
                )
            )
            path.chmod(0o600)
        _key_cache[str(path)] = key
        return key  # type: ignore[return-value]


def _b64(number: int) -> str:
    raw = number.to_bytes((number.bit_length() + 7) // 8, "big")
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()


def key_id() -> str:
    numbers = signing_key().public_key().public_numbers()
    return hashlib.sha256(_b64(numbers.n).encode()).hexdigest()[:16]


def jwks() -> dict:
    numbers = signing_key().public_key().public_numbers()
    return {
        "keys": [
            {
                "kty": "RSA",
                "use": "sig",
                "alg": "RS256",
                "kid": key_id(),
                "n": _b64(numbers.n),
                "e": _b64(numbers.e),
            }
        ]
    }


def discovery() -> dict:
    base = issuer()
    web = get_settings().public_web_url.rstrip("/")
    return {
        "issuer": base,
        "authorization_endpoint": f"{web}/sso/authorize",
        "token_endpoint": f"{base}/token",
        "userinfo_endpoint": f"{base}/userinfo",
        "jwks_uri": f"{base}/jwks",
        "response_types_supported": ["code"],
        "grant_types_supported": ["authorization_code"],
        "subject_types_supported": ["public"],
        "id_token_signing_alg_values_supported": ["RS256"],
        "scopes_supported": sorted(SCOPES),
        "token_endpoint_auth_methods_supported": ["client_secret_post", "client_secret_basic"],
        "code_challenge_methods_supported": ["S256"],
        "claims_supported": ["sub", "email", "email_verified", "name", "workspace_id"],
    }


def _valid_redirect(uri: str) -> bool:
    parsed = urlparse(uri)
    if parsed.scheme == "https" and parsed.netloc:
        return not parsed.fragment
    return (
        parsed.scheme == "http"
        and parsed.hostname in {"localhost", "127.0.0.1"}
        and not parsed.fragment
    )


@dataclass
class CreatedClient:
    client: SsoClient
    client_secret: str


class SsoService:
    def __init__(self, session: Session) -> None:
        self.session = session

    # --- client registry (managers) ---------------------------------------------------

    def list_clients(self, actor: Actor) -> list[SsoClient]:
        return list(
            self.session.scalars(
                select(SsoClient)
                .where(SsoClient.workspace_id == actor.workspace_id)
                .order_by(SsoClient.name)
            )
        )

    def create_client(self, actor: Actor, name: str, redirect_uris: list[str]) -> CreatedClient:
        require_manager(actor)
        uris = sorted({u.strip() for u in redirect_uris if u.strip()})
        if not uris or not all(_valid_redirect(u) for u in uris):
            raise AutopilotConflict(
                "Redirect addresses must be https (or http on localhost) without fragments"
            )
        secret = secrets.token_urlsafe(32)
        client = SsoClient(
            workspace_id=actor.workspace_id,
            name=name,
            client_id=f"kiko_{secrets.token_hex(12)}",
            client_secret_hash=_hash(secret),
            redirect_uris=uris,
            created_by_user_id=actor.user_id,
        )
        self.session.add(client)
        self.session.flush()
        record_audit(
            self.session,
            actor.user_id,
            "sso_client_created",
            "sso_client",
            client.id,
            {"name": name},
        )
        self.session.commit()
        return CreatedClient(client, secret)

    def _client(self, actor: Actor, client_id: UUID) -> SsoClient:
        client = self.session.get(SsoClient, client_id)
        if client is None or client.workspace_id != actor.workspace_id:
            raise AutopilotNotFound("App was not found")
        return client

    def rotate_secret(self, actor: Actor, client_id: UUID) -> CreatedClient:
        require_manager(actor)
        client = self._client(actor, client_id)
        secret = secrets.token_urlsafe(32)
        client.client_secret_hash = _hash(secret)
        record_audit(self.session, actor.user_id, "sso_client_rotated", "sso_client", client.id, {})
        self.session.commit()
        return CreatedClient(client, secret)

    def set_active(self, actor: Actor, client_id: UUID, active: bool) -> SsoClient:
        require_manager(actor)
        client = self._client(actor, client_id)
        client.active = active
        self.session.commit()
        return client

    def delete_client(self, actor: Actor, client_id: UUID) -> None:
        require_manager(actor)
        client = self._client(actor, client_id)
        record_audit(self.session, actor.user_id, "sso_client_deleted", "sso_client", client.id, {})
        self.session.delete(client)
        self.session.commit()

    # --- flow ---------------------------------------------------------------------------

    def describe(self, client_id: str, redirect_uri: str) -> SsoClient:
        client = self.session.scalar(select(SsoClient).where(SsoClient.client_id == client_id))
        if client is None or not client.active:
            raise SsoError("invalid_client", "Unknown or inactive application")
        if redirect_uri not in client.redirect_uris:
            raise SsoError("invalid_request", "This redirect address is not registered")
        return client

    def authorize(
        self,
        user: User,
        *,
        client_id: str,
        redirect_uri: str,
        scope: str,
        state: str | None,
        nonce: str | None,
        code_challenge: str | None,
        code_challenge_method: str | None,
    ) -> str:
        client = self.describe(client_id, redirect_uri)
        if not self.session.scalar(
            select(WorkspaceMember.id).where(
                WorkspaceMember.workspace_id == client.workspace_id,
                WorkspaceMember.user_id == user.id,
            )
        ):
            raise SsoError(
                "access_denied", "You are not a member of the workspace that owns this application"
            )
        scopes = set(scope.split()) or {"openid"}
        if "openid" not in scopes or not scopes <= SCOPES:
            raise SsoError("invalid_scope", "Allowed scopes: openid, profile, email")
        if code_challenge and (code_challenge_method or "S256") != "S256":
            raise SsoError("invalid_request", "Only S256 code challenges are supported")
        code = secrets.token_urlsafe(32)
        self.session.add(
            SsoAuthorizationCode(
                code_hash=_hash(code),
                client_id=client.id,
                user_id=user.id,
                redirect_uri=redirect_uri,
                scope=" ".join(sorted(scopes)),
                nonce=(nonce or None) and nonce[:255],
                code_challenge=code_challenge,
                expires_at=utc_now() + timedelta(seconds=get_settings().sso_code_expire_seconds),
            )
        )
        record_audit(
            self.session,
            user.id,
            "sso_login_authorized",
            "sso_client",
            client.id,
            {"scope": scope},
        )
        self.session.commit()
        params = {"code": code}
        if state:
            params["state"] = state
        return f"{redirect_uri}{'&' if '?' in redirect_uri else '?'}{urlencode(params)}"

    def exchange(
        self,
        *,
        code: str,
        client_id: str,
        client_secret: str,
        redirect_uri: str,
        code_verifier: str | None,
    ) -> dict:
        client = self.session.scalar(select(SsoClient).where(SsoClient.client_id == client_id))
        if (
            client is None
            or not client.active
            or not hmac.compare_digest(client.client_secret_hash, _hash(client_secret or ""))
        ):
            raise SsoError("invalid_client", "Client authentication failed")
        grant = self.session.scalar(
            select(SsoAuthorizationCode).where(SsoAuthorizationCode.code_hash == _hash(code or ""))
        )
        now = utc_now()
        if grant is None or grant.client_id != client.id or grant.redirect_uri != redirect_uri:
            raise SsoError("invalid_grant", "Invalid authorization code")
        expires = (
            grant.expires_at
            if grant.expires_at.tzinfo
            else grant.expires_at.replace(tzinfo=now.tzinfo)
        )
        if grant.used_at is not None or expires < now:
            raise SsoError("invalid_grant", "The authorization code expired or was already used")
        if grant.code_challenge:
            digest = (
                base64.urlsafe_b64encode(hashlib.sha256((code_verifier or "").encode()).digest())
                .rstrip(b"=")
                .decode()
            )
            if not hmac.compare_digest(digest, grant.code_challenge):
                raise SsoError("invalid_grant", "PKCE verification failed")
        grant.used_at = now
        user = self.session.get(User, grant.user_id)
        if user is None or not user.is_active:
            raise SsoError("invalid_grant", "The account is no longer active")
        self.session.commit()
        lifetime = timedelta(minutes=get_settings().sso_token_expire_minutes)
        base = {
            "iss": issuer(),
            "sub": str(user.id),
            "aud": client.client_id,
            "iat": now,
            "exp": now + lifetime,
        }
        claims: dict[str, object] = {"workspace_id": str(client.workspace_id)}
        scopes = set(grant.scope.split())
        if "email" in scopes:
            claims |= {"email": user.email, "email_verified": user.email_verified_at is not None}
        if "profile" in scopes:
            claims["name"] = user.full_name or user.email.split("@")[0]
        headers = {"kid": key_id()}
        id_token = jwt.encode(
            base | claims | ({"nonce": grant.nonce} if grant.nonce else {}),
            signing_key(),
            "RS256",
            headers=headers,
        )
        access = jwt.encode(
            base | {"scope": grant.scope, "token_use": "access"},
            signing_key(),
            "RS256",
            headers=headers,
        )
        return {
            "access_token": access,
            "token_type": "Bearer",
            "expires_in": int(lifetime.total_seconds()),
            "id_token": id_token,
            "scope": grant.scope,
        }

    def userinfo(self, token: str) -> dict:
        try:
            claims = jwt.decode(
                token,
                signing_key().public_key(),
                algorithms=["RS256"],
                issuer=issuer(),
                options={"verify_aud": False},
            )
        except jwt.PyJWTError as error:
            raise SsoError("invalid_token", "Invalid or expired token") from error
        if claims.get("token_use") != "access":
            raise SsoError("invalid_token", "Not an access token")
        user = self.session.get(User, UUID(str(claims["sub"])))
        if user is None or not user.is_active:
            raise SsoError("invalid_token", "The account is no longer active")
        scopes = set(str(claims.get("scope", "")).split())
        info: dict[str, object] = {"sub": str(user.id)}
        if "email" in scopes:
            info |= {"email": user.email, "email_verified": user.email_verified_at is not None}
        if "profile" in scopes:
            info["name"] = user.full_name or user.email.split("@")[0]
        return info
