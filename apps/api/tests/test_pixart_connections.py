"""Pixart product connections: least privilege, tenant isolation, encrypted credentials,
signed events, resilient outbound calls. The Nodera service here is a MOCK built from Nodera's
published OpenAPI (Nodera Core API 0.1.0); no real Nodera instance is contacted."""

import hashlib
import hmac
import json
import time
from uuid import UUID

import httpx
import pytest
from cryptography.fernet import Fernet
from sqlalchemy import select

from app.core.config import get_settings
from app.models.audit_log import AuditLog
from app.models.pixart_application import PixartAppConnection
from app.models.user import User
from app.pixart_apps import service as pixart_service
from app.pixart_apps.connections import PixartConnectionService
from app.pixart_apps.connectors import http as connector_http
from app.pixart_apps.connectors.http import (
    BREAKER_FAILURES,
    ConnectorHttpClient,
    ConnectorUnavailableError,
)
from tests.test_execution_engine import register

TOKEN = "nod_test_token_1234567890"
ORG = "11111111-1111-4111-8111-111111111111"


@pytest.fixture(autouse=True)
def settings_env(monkeypatch):
    monkeypatch.setenv("INTEGRATION_ENCRYPTION_KEY", Fernet.generate_key().decode())
    monkeypatch.setenv("PIXART_CONNECTORS_ENABLED", "true")
    monkeypatch.setattr(pixart_service, "_host_is_private", lambda host: False)
    get_settings.cache_clear()
    connector_http.reset_breakers()
    yield
    get_settings.cache_clear()
    connector_http.reset_breakers()


def mock_nodera(status_for: dict[str, int] | None = None, items=None, seen=None):
    """Mock of Nodera's documented endpoints (GET /health, GET /api/v1/applications)."""
    status_for = status_for or {}

    def handler(request: httpx.Request) -> httpx.Response:
        if seen is not None:
            seen.append(request)
        path = request.url.path
        assert request.method == "GET", "Kiko must only read from Nodera"
        if path == "/health":
            return httpx.Response(status_for.get("health", 200))
        if path == "/api/v1/applications":
            code = status_for.get("applications", 200)
            if code != 200:
                return httpx.Response(code, json={"error": "nope"})
            return httpx.Response(
                200,
                json={
                    "items": items
                    if items is not None
                    else [
                        {
                            "id": "22222222-2222-4222-8222-222222222222",
                            "organization_id": ORG,
                            "name": "kiko-api",
                            "kind": "docker",
                            "node_id": None,
                            "environment": "staging",
                            "status": "running",
                            "repository_url": "",
                            "created_at": "2026-11-29T10:00:00Z",
                            "updated_at": "2026-11-29T10:00:00Z",
                        }
                    ],
                    "total": 1,
                    "limit": 1,
                    "offset": 0,
                },
            )
        return httpx.Response(404)

    return httpx.MockTransport(handler)


def setup_workspace(client, db_session):
    admin = register(client, "admin@example.com")
    user = db_session.scalar(select(User).where(User.email == "admin@example.com"))
    user.is_superuser = True
    db_session.commit()
    app = client.post(
        "/api/v1/platform-admin/pixart-apps",
        headers=admin,
        json={"key": "nodera", "name": "Nodera", "base_url": "https://nodera.example.com"},
    ).json()
    client.patch(
        f"/api/v1/platform-admin/pixart-apps/{app['id']}",
        headers=admin,
        json={"api_version": "0.1.0", "docs_url": "https://nodera.example.com/docs"},
    )
    return admin, user, app


def connect(client, headers, app_id, scopes=("applications.read",)):
    return client.post(
        f"/api/v1/pixart-apps/{app_id}/connections",
        headers=headers,
        json={"credential": TOKEN, "scopes": list(scopes), "external_ref": ORG},
    )


def sign(secret: str, body: bytes, timestamp: int | None = None) -> dict[str, str]:
    ts = str(timestamp or int(time.time()))
    digest = hmac.new(secret.encode(), f"{ts}.".encode() + body, hashlib.sha256).hexdigest()
    return {"X-Pixart-Timestamp": ts, "X-Pixart-Signature": f"sha256={digest}"}


def test_least_privilege_and_encrypted_credentials(client, db_session) -> None:
    admin, _user, app = setup_workspace(client, db_session)
    too_wide = connect(client, admin, app["id"], scopes=("applications.read", "deployments.manage"))
    assert too_wide.status_code == 409
    assert "subset" in too_wide.json()["detail"]
    other = client.post(
        "/api/v1/platform-admin/pixart-apps",
        headers=admin,
        json={"key": "searchanvil", "name": "SearchAnvil", "base_url": "https://sa.example.com"},
    ).json()
    assert connect(client, admin, other["id"]).status_code == 409  # no connector, no contract

    created = connect(client, admin, app["id"])
    assert created.status_code == 201, created.text
    secret = created.json()["webhook_secret"]
    row = db_session.scalar(select(PixartAppConnection))
    assert TOKEN not in row.credential_encrypted and secret not in row.webhook_secret_encrypted
    listed = client.get("/api/v1/pixart-apps/connections", headers=admin).json()
    assert listed[0]["status"] == "requires_setup"
    assert listed[0]["capabilities"][0]["key"] == "nodera.applications.list"
    assert TOKEN not in json.dumps(listed) and secret not in json.dumps(listed)
    assert connect(client, admin, app["id"]).status_code == 409  # one connection per workspace
    assert db_session.scalar(
        select(AuditLog).where(AuditLog.event_type == "pixart.connection_created")
    )


def test_only_workspace_admins_connect_and_tenants_are_isolated(client, db_session) -> None:
    admin, _user, app = setup_workspace(client, db_session)
    connection_id = connect(client, admin, app["id"]).json()["connection_id"]
    stranger = register(client, "stranger@example.com")
    assert client.get("/api/v1/pixart-apps/connections", headers=stranger).json() == []
    for method, path in [
        ("post", f"/api/v1/pixart-apps/connections/{connection_id}/check"),
        ("post", f"/api/v1/pixart-apps/connections/{connection_id}/rotate"),
        ("delete", f"/api/v1/pixart-apps/connections/{connection_id}"),
    ]:
        response = (
            client.post(path, headers=stranger, json={})
            if method == "post"
            else client.delete(path, headers=stranger)
        )
        assert response.status_code == 404, path


def test_check_against_mock_nodera(client, db_session, monkeypatch) -> None:
    admin, user, app = setup_workspace(client, db_session)
    connection_id = UUID(connect(client, admin, app["id"]).json()["connection_id"])
    service = PixartConnectionService(db_session)
    seen: list[httpx.Request] = []

    connection = service.check(user, connection_id, transport=mock_nodera(seen=seen))
    assert connection.status == "connected" and connection.last_error is None
    assert seen[1].headers["Authorization"] == f"Bearer {TOKEN}"
    assert seen[1].headers["X-Nodera-Org"] == ORG
    assert seen[1].headers["X-Request-ID"]

    rejected = service.check(user, connection_id, transport=mock_nodera({"applications": 403}))
    assert rejected.status == "requires_setup"
    assert "credential rejected" in rejected.last_error

    connector_http.reset_breakers()
    broken = service.check(
        user, connection_id, transport=mock_nodera(items=[{"status": "exploded"}])
    )
    assert broken.status == "unavailable" and "Contract" in broken.last_error

    connector_http.reset_breakers()
    down = service.check(user, connection_id, transport=mock_nodera({"health": 503}))
    assert down.status == "unavailable"

    monkeypatch.setenv("PIXART_CONNECTORS_ENABLED", "false")
    get_settings.cache_clear()
    disabled = client.post(f"/api/v1/pixart-apps/connections/{connection_id}/check", headers=admin)
    assert disabled.status_code == 409


def test_circuit_breaker_and_safe_retries() -> None:
    calls = {"n": 0}

    def failing(request):
        calls["n"] += 1
        return httpx.Response(503)

    client = ConnectorHttpClient(
        "https://down.example.com",
        TOKEN,
        transport=httpx.MockTransport(failing),
        sleep=lambda s: None,
    )
    for _ in range(BREAKER_FAILURES):
        with pytest.raises(ConnectorUnavailableError):
            client.request("GET", "/health")
    assert calls["n"] == BREAKER_FAILURES * 3  # GET retried twice each time
    with pytest.raises(ConnectorUnavailableError, match="circuit open"):
        client.request("GET", "/health")
    assert calls["n"] == BREAKER_FAILURES * 3  # open breaker: no call made

    writes = {"n": 0, "keys": []}

    def failing_write(request):
        writes["n"] += 1
        writes["keys"].append(request.headers.get("Idempotency-Key"))
        return httpx.Response(500)

    other = ConnectorHttpClient(
        "https://writes.example.com",
        TOKEN,
        transport=httpx.MockTransport(failing_write),
        sleep=lambda s: None,
    )
    with pytest.raises(ConnectorUnavailableError):
        other.request("POST", "/tasks", json={}, idempotency_key="abc")
    assert writes == {"n": 1, "keys": ["abc"]}  # writes are never retried blindly


def test_signed_events_with_replay_protection(client, db_session) -> None:
    admin, _user, app = setup_workspace(client, db_session)
    created = connect(client, admin, app["id"]).json()
    path = f"/api/v1/pixart-events/{created['connection_id']}"
    secret = created["webhook_secret"]
    event = json.dumps(
        {
            "id": "evt-1",
            "type": "application.status_changed",
            "occurred_at": "2026-11-29T10:00:00Z",
            "data": {"application": "kiko-api", "status": "degraded"},
        }
    ).encode()

    ok = client.post(path, content=event, headers=sign(secret, event))
    assert ok.status_code == 202 and ok.json() == {"stored": True, "duplicate": False}
    again = client.post(path, content=event, headers=sign(secret, event))
    assert again.json() == {"stored": False, "duplicate": True}  # idempotent
    assert client.post(path, content=event, headers=sign("wrong", event)).status_code == 401
    stale = client.post(path, content=event, headers=sign(secret, event, int(time.time()) - 900))
    assert stale.status_code == 401
    assert client.post(path, content=event).status_code == 401
    big = json.dumps(
        {"id": "x", "type": "t", "occurred_at": "2026-11-29T10:00:00Z", "data": {"p": "a" * 70000}}
    ).encode()
    assert client.post(path, content=big, headers=sign(secret, big)).status_code == 401
    malformed = b'{"type": "no id"}'
    assert client.post(path, content=malformed, headers=sign(secret, malformed)).status_code == 401

    listed = client.get("/api/v1/pixart-apps/connections", headers=admin).json()[0]
    assert listed["events_total"] == 1
    assert listed["recent_events"][0]["event_type"] == "application.status_changed"

    rotated = client.post(
        f"/api/v1/pixart-apps/connections/{created['connection_id']}/rotate",
        headers=admin,
        json={"credential": "nod_rotated_token_000"},
    )
    assert rotated.status_code == 200
    event2 = event.replace(b"evt-1", b"evt-2")
    assert client.post(path, content=event2, headers=sign(secret, event2)).status_code == 401
    new_secret = rotated.json()["webhook_secret"]
    assert client.post(path, content=event2, headers=sign(new_secret, event2)).status_code == 202
    assert db_session.scalar(
        select(AuditLog).where(AuditLog.event_type == "pixart.connection_rotated")
    )
