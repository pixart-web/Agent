"""Kiko 0.7 ecosystem: OpenID Connect provider (PKCE), events with rules and signed webhooks
(MOCK receiver), the public support widget, agency reports, Microsoft 365 gating and the new
social and ads networks (MOCK APIs)."""

import base64
import hashlib
import hmac
import json
from datetime import date
from urllib.parse import parse_qs, urlparse
from uuid import UUID

import httpx
import jwt
import pytest
from cryptography.fernet import Fernet
from sqlalchemy import select

from app.core.config import get_settings
from app.ecosystem import events, sso
from app.ecosystem.events import EventService, emit
from app.models.business import SupportTicket
from app.models.command import Command
from app.models.ecosystem import WebhookDelivery

from .test_kiko_autonomy import create_client
from .test_marketing_autopilot import team

V1 = "/api/v1"


@pytest.fixture(autouse=True)
def env(monkeypatch, tmp_path):
    monkeypatch.setenv("INTEGRATION_ENCRYPTION_KEY", Fernet.generate_key().decode())
    monkeypatch.setenv("MEDIA_STORAGE_DIR", str(tmp_path / "media"))
    monkeypatch.setenv("SSO_SIGNING_KEY_FILE", str(tmp_path / "sso.pem"))
    monkeypatch.setenv("WEBHOOK_ALLOW_PRIVATE_HOSTS", "true")
    get_settings.cache_clear()
    sso._key_cache.clear()
    yield
    get_settings.cache_clear()
    events.TRANSPORT = None


def pkce():
    verifier = base64.urlsafe_b64encode(b"v" * 40).rstrip(b"=").decode()
    challenge = (
        base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    )
    return verifier, challenge


def test_sign_in_with_kiko_full_oidc_flow(client, db_session) -> None:
    owner, member, _viewer = team(client, db_session, "sso")
    outsider, _m, _v = team(client, db_session, "sso-other")
    body = {"name": "Care4Plan", "redirect_uris": ["https://care4plan.test/callback"]}
    assert client.post(f"{V1}/sso/clients", headers=member, json=body).status_code == 403
    assert (
        client.post(
            f"{V1}/sso/clients",
            headers=owner,
            json={"name": "Bad", "redirect_uris": ["http://evil.example/cb"]},
        ).status_code
        == 409
    )
    created = client.post(f"{V1}/sso/clients", headers=owner, json=body)
    assert created.status_code == 201, created.text
    app_client = created.json()
    secret = app_client["client_secret"]
    assert "client_secret_hash" not in app_client

    discovery = client.get(f"{V1}/sso/.well-known/openid-configuration").json()
    assert discovery["token_endpoint"].endswith("/api/v1/sso/token")
    consent = client.get(
        f"{V1}/sso/consent",
        headers=member,
        params={
            "client_id": app_client["client_id"],
            "redirect_uri": "https://care4plan.test/callback",
        },
    )
    assert consent.json()["name"] == "Care4Plan"
    verifier, challenge = pkce()
    request = {
        "client_id": app_client["client_id"],
        "redirect_uri": "https://care4plan.test/callback",
        "scope": "openid email profile",
        "state": "xyz",
        "nonce": "n-1",
        "code_challenge": challenge,
        "code_challenge_method": "S256",
    }
    denied = client.post(f"{V1}/sso/consent", headers=outsider, json=request)
    assert denied.status_code == 400 and denied.json()["detail"]["error"] == "access_denied"
    redirect = client.post(f"{V1}/sso/consent", headers=member, json=request).json()["redirect_to"]
    query = parse_qs(urlparse(redirect).query)
    assert query["state"] == ["xyz"]
    code = query["code"][0]

    form = {
        "grant_type": "authorization_code",
        "code": code,
        "redirect_uri": "https://care4plan.test/callback",
        "client_id": app_client["client_id"],
        "client_secret": secret,
    }
    assert (
        client.post(f"{V1}/sso/token", data=form | {"code_verifier": "x" * 43}).status_code == 400
    )
    # A failed PKCE check does not burn the code? It must: codes are single-use only once valid.
    tokens = client.post(f"{V1}/sso/token", data=form | {"code_verifier": verifier})
    assert tokens.status_code == 200, tokens.text
    payload = tokens.json()
    keys = client.get(f"{V1}/sso/jwks").json()["keys"]
    public = jwt.algorithms.RSAAlgorithm.from_jwk(json.dumps(keys[0]))
    claims = jwt.decode(
        payload["id_token"], public, algorithms=["RS256"], audience=app_client["client_id"]
    )
    assert claims["email"] == "member-sso@example.com" and claims["nonce"] == "n-1"
    info = client.get(
        f"{V1}/sso/userinfo", headers={"Authorization": f"Bearer {payload['access_token']}"}
    )
    assert info.json()["email"] == "member-sso@example.com"
    replay = client.post(f"{V1}/sso/token", data=form | {"code_verifier": verifier})
    assert replay.status_code == 400 and replay.json()["error"] == "invalid_grant"
    wrong = client.post(f"{V1}/sso/token", data=form | {"client_secret": "nope"})
    assert wrong.status_code == 401


def test_events_rules_and_signed_webhook_delivery(client, db_session) -> None:
    owner, member, _viewer = team(client, db_session, "events")
    received = []

    def receiver(request: httpx.Request) -> httpx.Response:
        received.append(request)
        return httpx.Response(500 if len(received) == 1 else 200)

    events.TRANSPORT = httpx.MockTransport(receiver)
    rule = {
        "name": "Fatura paga",
        "event_type": "invoice.*",
        "action": "create_command",
        "instruction": "Agradecer ao cliente o pagamento por email",
    }
    assert client.post(f"{V1}/event-rules", headers=member, json=rule).status_code == 403
    assert client.post(f"{V1}/event-rules", headers=owner, json=rule).status_code == 201
    hook = client.post(
        f"{V1}/webhooks",
        headers=owner,
        json={
            "name": "Nodera",
            "url": "http://nodera.local/hooks/kiko",
            "event_types": ["invoice.paid"],
        },
    )
    assert hook.status_code == 201, hook.text
    signing_secret = hook.json()["signing_secret"]
    assert "secret_encrypted" not in hook.json()

    fired = client.post(f"{V1}/events/test", headers=owner, json={"event_type": "invoice.paid"})
    assert fired.status_code == 201
    assert any("[Regra «Fatura paga»" in c.input for c in db_session.scalars(select(Command)))
    service = EventService(db_session)
    assert service.deliver_due() == 0  # receiver answered 500: retried later
    delivery = db_session.scalars(select(WebhookDelivery)).one()
    assert (
        delivery.status == "pending"
        and delivery.attempts == 1
        and delivery.last_error == "HTTP 500"
    )
    delivery.next_attempt_at = delivery.created_at
    db_session.commit()
    assert service.deliver_due() == 1
    request = received[-1]
    expected = (
        "sha256="
        + hmac.new(
            signing_secret.encode(),
            f"{request.headers['X-Kiko-Timestamp']}.".encode() + request.content,
            hashlib.sha256,
        ).hexdigest()
    )
    assert request.headers["X-Kiko-Signature"] == expected
    assert json.loads(request.content)["type"] == "invoice.paid"
    listing = client.get(f"{V1}/events", headers=owner).json()
    assert listing["rules"][0]["times_triggered"] == 1


def test_webhooks_refuse_private_targets_in_production(client, db_session, monkeypatch) -> None:
    owner, _m, _v = team(client, db_session, "events-ssrf")
    monkeypatch.setenv("WEBHOOK_ALLOW_PRIVATE_HOSTS", "false")
    get_settings.cache_clear()
    for url in ("http://example.com/x", "https://127.0.0.1/x", "https://localhost/x"):
        response = client.post(
            f"{V1}/webhooks",
            headers=owner,
            json={"name": "Hook", "url": url, "event_types": ["invoice.paid"]},
        )
        assert response.status_code == 409, url


def test_public_widget_checks_origin_and_opens_ticket(client, db_session) -> None:
    owner, member, _v = team(client, db_session, "widget")
    body = {"name": "Site ACME", "allowed_origins": ["https://acme.pt/"], "color": "#ff9900"}
    assert client.post(f"{V1}/widgets", headers=member, json=body).status_code == 403
    widget = client.post(f"{V1}/widgets", headers=owner, json=body).json()
    assert widget["allowed_origins"] == ["https://acme.pt"]
    key = widget["public_key"]
    snippet = client.get(f"{V1}/widgets", headers=owner).json()["widgets"][0]["snippet"]
    assert key in snippet and "widget.js" in snippet
    assert (
        client.get(f"{V1}/widget/widget.js")
        .headers["content-type"]
        .startswith("application/javascript")
    )
    assert (
        client.get(f"{V1}/widget/{key}/config", headers={"Origin": "https://evil.pt"}).status_code
        == 404
    )
    config = client.get(f"{V1}/widget/{key}/config", headers={"Origin": "https://acme.pt"})
    assert config.json()["color"] == "#ff9900"
    assert config.headers["access-control-allow-origin"] == "https://acme.pt"
    message = json.dumps(
        {
            "name": "Rui",
            "email": "rui@cliente.pt",
            "message": "Quero um orçamento",
            "page": "https://acme.pt/",
        }
    )
    blocked = client.post(
        f"{V1}/widget/{key}/messages",
        content=message,
        headers={"Origin": "https://evil.pt", "Content-Type": "text/plain"},
    )
    assert blocked.status_code == 404
    sent = client.post(
        f"{V1}/widget/{key}/messages",
        content=message,
        headers={"Origin": "https://acme.pt", "Content-Type": "text/plain"},
    )
    assert sent.status_code == 201, sent.text
    ticket = db_session.scalars(select(SupportTicket)).one()
    assert ticket.channel == "embedded" and ticket.requester == "rui@cliente.pt"


def test_agency_report_uses_branding_and_records(client, db_session) -> None:
    owner, member, _v = team(client, db_session, "agency")
    client_id = create_client(client, owner, "ACME Lda")
    branding = client.put(
        f"{V1}/agency/brandings",
        headers=owner,
        json={
            "display_name": "Pixart Studio",
            "accent_color": "#ff3366",
            "footer": "Pixart — Leiria",
        },
    )
    assert branding.status_code == 200, branding.text
    assert (
        client.put(f"{V1}/agency/brandings", headers=member, json={"display_name": "X"}).status_code
        == 403
    )
    assert (
        client.put(
            f"{V1}/agency/brandings",
            headers=owner,
            json={"display_name": "X", "logo_url": "javascript:alert(1)"},
        ).status_code
        == 409
    )
    invoice = client.post(
        f"{V1}/finance/invoices",
        headers=owner,
        json={
            "client_id": client_id,
            "description": "Site",
            "amount": "1500",
            "provider": "simulation",
        },
    ).json()
    client.post(f"{V1}/finance/invoices/{invoice['id']}/issue", headers=owner)
    today = date.today()
    report = client.post(
        f"{V1}/agency/reports",
        headers=member,
        json={
            "client_id": client_id,
            "period_start": str(today.replace(day=1)),
            "period_end": str(today),
            "notes": "<b>Ótimo mês</b>",
        },
    )
    assert report.status_code == 201, report.text
    assert "html" not in report.json()
    page = client.get(f"{V1}/agency/reports/{report.json()['id']}/html", headers=owner)
    assert (
        page.status_code == 200 and "default-src 'none'" in page.headers["content-security-policy"]
    )
    html = page.text
    assert (
        "Pixart Studio" in html
        and "#ff3366" in html
        and "ACME Lda" in html
        and "1 500,00 €" in html
    )
    assert "&lt;b&gt;Ótimo mês&lt;/b&gt;" in html  # notes are escaped


def test_microsoft_365_needs_configuration(client, db_session) -> None:
    owner, _m, _v = team(client, db_session, "ms")
    assert client.post(f"{V1}/integrations/microsoft/connect", headers=owner).status_code == 409
    assert (
        client.get(f"{V1}/integrations/microsoft/status", headers=owner).json()["enabled"] is False
    )


def test_pixart_events_are_re_emitted(client, db_session) -> None:
    owner, _m, _v = team(client, db_session, "pixart-events")
    workspace_id = UUID(client.get(f"{V1}/auth/me", headers=owner).json()["active_workspace_id"])
    events.from_pixart(db_session, workspace_id, "care4plan", "patient.created", {"id": 1})
    emit(db_session, workspace_id, "ticket.created", "x")
    db_session.commit()
    kinds = [e["event_type"] for e in client.get(f"{V1}/events", headers=owner).json()["events"]]
    assert "pixart.care4plan.patient.created" in kinds


def test_linkedin_and_google_ads_providers_call_official_apis(monkeypatch) -> None:
    from decimal import Decimal  # noqa: PLC0415

    from app.autopilot import networks  # noqa: PLC0415
    from app.autopilot.providers import AdCampaignPayload, PostPayload  # noqa: PLC0415

    seen = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append((request.method, request.url.path, json.loads(request.content or b"{}")))
        if request.url.path == "/rest/posts":
            assert (
                request.headers["LinkedIn-Version"]
                and request.headers["Authorization"] == "Bearer li"
            )
            return httpx.Response(201, headers={"x-restli-id": "urn:li:share:1"})
        if request.url.path.endswith("campaignBudgets:mutate"):
            return httpx.Response(
                200, json={"results": [{"resourceName": "customers/1/campaignBudgets/9"}]}
            )
        if request.url.path.endswith("campaigns:mutate"):
            return httpx.Response(
                200, json={"results": [{"resourceName": "customers/1/campaigns/5"}]}
            )
        return httpx.Response(404)

    transport = httpx.MockTransport(handler)
    linkedin = networks.LinkedInSocialProvider(get_settings(), transport)
    result = linkedin.publish(PostPayload("linkedin", "123", "Novidades Pixart", ()), "li")
    assert result.external_id == "urn:li:share:1"
    assert seen[0][2]["author"] == "urn:li:organization:123"

    monkeypatch.setenv("GOOGLE_ADS_CUSTOMER_ID", "123-456-7890")
    monkeypatch.setenv("GOOGLE_ADS_DEVELOPER_TOKEN", "dev")
    monkeypatch.setenv("GOOGLE_ADS_ACCESS_TOKEN", "ads")
    get_settings.cache_clear()
    ads = networks.GoogleAdsProvider(get_settings(), transport)
    name = ads.create_campaign(AdCampaignPayload("Natal", "traffic", Decimal("12.5"), "EUR"))
    assert name == "customers/1/campaigns/5"
    budget, campaign = seen[1], seen[2]
    assert budget[1] == "/v21/customers/1234567890/campaignBudgets:mutate"
    assert budget[2]["operations"][0]["create"]["amountMicros"] == "12500000"
    assert campaign[2]["operations"][0]["create"]["status"] == "PAUSED"
